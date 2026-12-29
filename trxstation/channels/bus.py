# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Bus de canaux de la passerelle (docs/canaux-cahier-des-charges.md § 4, § 5.2, § 7 ; lot MC1).

- Un usage appelle `subscribe(ChannelRequest)` et reçoit un `Subscription` : une file BORNÉE de trames qui jette la
  plus ancienne (un usage lent ne ralentit jamais la capture ; la perte se voit au saut de `seq`).
- Un CANAL = source + fréquence + mode + largeur ; il existe tant qu'un abonnement y est branché. La cadence et le
  format de sortie appartiennent à l'abonnement : deux usages du même canal à 12 et 48 kHz partagent le canal, chacun
  avec sa conversion. `sample_index` compte depuis l'ouverture du canal, à la cadence de la trame.
- Une SOURCE pousse des blocs (son flottant à sa cadence, heure UTC du premier échantillon À L'ANTENNE, trou
  éventuel) par `Channel.push` ; le bus convertit, numérote, ajoute le drapeau `tx` et distribue.
- Le drapeau `tx` vient de la passerelle (source de vérité du PTT) : émission en cours ou finie depuis moins de
  `TX_HOLD_S`. Le bus ne coupe AUCUN canal pour une émission (décision 3) et ne touche jamais au PTT.
- Une erreur d'un usage ou d'une conversion n'arrête jamais la source ni les autres usages.
"""
from __future__ import annotations

import asyncio
import itertools
import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from ..errors import codes
from ..errors.emit import emit_event
from .frames import FLAG_GAP, FLAG_RESUMED, FLAG_TX, FORMATS, Frame
from .resample import IN_RATE, OUT_RATES, Decimator

log = logging.getLogger(__name__)

TX_HOLD_S = 1.0               # trames encore marquées `tx` après le retour en réception (décision 18 du cahier FT8)
QUEUE_FRAMES = 100            # 2 s de trames de 20 ms en attente par abonnement
CATEGORIES = ("operateur", "poste", "veille", "enregistrement", "diffusion", "exclusif")
AGC = ("on", "off", "slow")

# états (§ 4.5)
ACTIVE, WAITING, SUSPENDED, REFUSED, CLOSED = "actif", "en_attente", "suspendu", "refuse", "ferme"
# motifs
R_MODE, R_WIDTH, R_RANGE, R_NO_SOURCE, R_LOAD, R_RIGHTS = "mode", "largeur", "hors_plage", "aucune_source", "charge", "droits"
R_ABSENT, R_RESERVED = "source_absente", "source_reservee"


@dataclass(frozen=True)
class ChannelRequest:
    usage: str                        # nom de l'usage : "ft8", "sstv", "listen:<opérateur>"…
    category: str = "veille"          # § 8
    source: str = "rig"               # id d'une source, ou "auto"
    freq_hz: int | None = None        # fréquence ABSOLUE (ignorée pour `rig` : celle du poste)
    mode: str | None = None
    bw_hz: int | None = None
    out_rate: int = 12000
    out_format: str = "pcm16"         # pcm16 ou f32 (iq32 : sources SDR, lot MC2)
    agc: str = "slow"
    retune: bool = False              # lot MC2c (décision 11) : une veille peut recaler une source `tuned` libre

    def check(self) -> None:
        """Erreur de programmation d'un usage (pas une entrée externe) : ValueError."""
        if not self.usage:
            raise ValueError("usage sans nom")
        if self.category not in CATEGORIES:
            raise ValueError(f"catégorie inconnue : {self.category}")
        if self.out_rate not in OUT_RATES:
            raise ValueError(f"cadence de sortie non prise en charge : {self.out_rate}")
        if self.out_format not in FORMATS:
            raise ValueError(f"format inconnu : {self.out_format}")
        if self.agc not in AGC:
            raise ValueError(f"AGC inconnu : {self.agc}")
        if self.freq_hz is not None and self.freq_hz <= 0:
            raise ValueError("fréquence négative ou nulle")


class Subscription:
    """Abonnement d'un usage : trames dans l'ordre, les plus anciennes jetées si l'usage ne suit pas."""

    def __init__(self, bus: "ChannelBus", request: ChannelRequest, maxlen: int = QUEUE_FRAMES):
        self.bus, self.request = bus, request
        self.channel: Channel | None = None
        self._state, self._reason = WAITING, ""
        self._frames: deque[Frame] = deque(maxlen=maxlen)
        self._event = asyncio.Event()
        self.dropped = 0                       # trames jetées faute de lecture assez rapide
        self.output: _Output | None = None

    @property
    def channel_id(self) -> str | None:
        return self.channel.id if self.channel is not None else None

    @property
    def state(self) -> str:
        if self._state in (REFUSED, CLOSED) or self.channel is None:
            return self._state
        return self.channel.state

    @property
    def reason(self) -> str:
        if self._state in (REFUSED, CLOSED) or self.channel is None:
            return self._reason
        return self.channel.reason

    def _refuse(self, reason: str) -> None:
        self._state, self._reason = REFUSED, reason
        self._event.set()

    def _offer(self, frame: Frame) -> None:
        if len(self._frames) == self._frames.maxlen:
            self.dropped += 1
        self._frames.append(frame)
        self._event.set()

    def get_nowait(self) -> Frame | None:
        return self._frames.popleft() if self._frames else None

    async def get(self, timeout: float | None = None) -> Frame | None:
        """Trame suivante ; None si l'abonnement est fermé ou refusé, ou au bout de `timeout`."""
        while not self._frames:
            if self._state in (REFUSED, CLOSED):
                return None
            self._event.clear()
            try:
                await asyncio.wait_for(self._event.wait(), timeout)
            except asyncio.TimeoutError:
                return None
        return self._frames.popleft()

    def close(self) -> None:
        if self._state != CLOSED:
            self.bus._unsubscribe(self)
            self._state, self._reason = CLOSED, ""
            self._event.set()


class _Output:
    """Une cadence et un format de sortie d'un canal : conversion, numérotation, abonnés."""

    def __init__(self, rate: int, fmt: str):
        self.rate, self.format = rate, fmt
        self.decimator = Decimator(rate)
        self.seq = 0
        self.index = 0                         # sample_index de la prochaine trame
        self.subscribers: list[Subscription] = []

    def build(self, ch: "Channel", x: np.ndarray, utc_ns: int, flags: int, gap_in: int) -> Frame | None:
        if gap_in:
            self.index += int(round(gap_in / self.decimator.factor))
            self.decimator.reset()
        phase = self.decimator._phase
        y = self.decimator.process(x)
        if len(y) == 0:
            return None
        # heure du premier échantillon rendu : celui d'entrée qu'il représente, moins le retard du filtre
        first = utc_ns + int(round((phase / IN_RATE - self.decimator.delay_s) * 1e9))
        if self.format == "pcm16":
            data = (np.clip(y, -1.0, 32767 / 32768) * 32768).astype("<i2").tobytes()
        else:
            data = y.astype("<f4").tobytes()
        frame = Frame(channel=ch.id, seq=self.seq, sample_index=self.index, utc_ns=first, rate=self.rate,
                      format=self.format, freq_hz=ch.freq_hz, mode=ch.mode, bw_hz=ch.bw_hz, flags=flags,
                      samples=data)
        self.seq = (self.seq + 1) & 0xFFFFFFFF
        self.index += len(y)
        return frame


class Channel:
    """Un canal ouvert : son identité, son état, ses sorties. Seul le bus et sa source le modifient."""

    def __init__(self, bus: "ChannelBus", source, cid: str, key: tuple):
        self.bus, self.source, self.id, self.key = bus, source, cid, key
        self.state, self.reason = ACTIVE, ""
        self.freq_hz: int | None = None
        self.mode: str | None = None
        self.bw_hz: int | None = None
        self.outputs: dict[tuple[int, str], _Output] = {}
        self._pending_flags = 0
        self.frames = 0

    def subscriptions(self) -> list[Subscription]:
        return [s for out in self.outputs.values() for s in out.subscribers]

    # ------------------------------------------------------------------ côté source

    def set_tuning(self, freq_hz: int | None, mode: str | None, bw_hz: int | None) -> None:
        """Valeurs EN VIGUEUR, recopiées dans chaque trame qui suit."""
        self.freq_hz, self.mode, self.bw_hz = freq_hz, mode, bw_hz

    def suspend(self, reason: str) -> None:
        if self.state != SUSPENDED or self.reason != reason:
            self.state, self.reason = SUSPENDED, reason
            self._pending_flags |= FLAG_RESUMED | FLAG_GAP
            for out in self.outputs.values():
                out.decimator.reset()

    def resume(self) -> None:
        if self.state != ACTIVE:
            self.state, self.reason = ACTIVE, ""

    def push(self, samples: np.ndarray, utc_ns: int, *, gap_samples: int = 0, flags: int = 0) -> None:
        """Bloc de son flottant (-1..1) à 48 kHz ; `utc_ns` = heure du premier échantillon À L'ANTENNE ;
        `gap_samples` = échantillons perdus juste avant (0 = continu)."""
        if self.state != ACTIVE:
            return
        flags |= self._pending_flags
        self._pending_flags = 0
        if gap_samples:
            flags |= FLAG_GAP
        if self.bus.transmitting():
            flags |= FLAG_TX
        self.frames += 1
        for out in tuple(self.outputs.values()):
            try:
                frame = out.build(self, samples, utc_ns, flags, gap_samples)
            except Exception:                  # noqa: BLE001 : une conversion fautive ne coupe jamais la source
                emit_event(codes.ORT_3007, logger=log, trace=True,
                           erreur=f"canal {self.id} : conversion à {out.rate} Hz en erreur, sortie retirée")
                for sub in tuple(out.subscribers):
                    sub._refuse(R_LOAD)
                self.outputs.pop((out.rate, out.format), None)
                continue
            if frame is not None:
                for sub in out.subscribers:
                    sub._offer(frame)

    def snapshot(self) -> dict:
        return {"id": self.id, "source": self.source.id, "state": self.state, "reason": self.reason,
                "freq_hz": self.freq_hz, "mode": self.mode, "bw_hz": self.bw_hz, "frames": self.frames,
                "outputs": [{"rate": o.rate, "format": o.format, "subscribers": len(o.subscribers)}
                            for o in self.outputs.values()],
                "usages": sorted({s.request.usage for s in self.subscriptions()})}


class ChannelBus:
    """Sources, canaux et abonnements de la passerelle. Tout se passe dans la boucle asyncio de la passerelle."""

    def __init__(self, tx_active: Callable[[], bool] = lambda: False, clock: Callable[[], float] = time.monotonic):
        self._tx_active, self._clock = tx_active, clock
        self._tx_until = 0.0
        self.sources: dict[str, object] = {}
        self.channels: dict[str, Channel] = {}
        self._waiting: list[Subscription] = []
        self._numbers = itertools.count(1)

    # ------------------------------------------------------------------ émission (lecture seule du PTT)

    def transmitting(self) -> bool:
        now = self._clock()
        try:
            tx = bool(self._tx_active())
        except Exception:                      # noqa: BLE001 : état illisible = on marque (prudence des usages)
            tx = True
        if tx:
            self._tx_until = now + TX_HOLD_S
            return True
        return now < self._tx_until

    # ------------------------------------------------------------------ sources

    def add_source(self, source) -> None:
        if source.id in self.sources:
            raise ValueError(f"source déjà déclarée : {source.id}")
        self.sources[source.id] = source
        for sub in tuple(self._waiting):       # demandes en attente qui trouvent enfin leur source
            self._waiting.remove(sub)
            self._attach(sub)

    def descriptors(self) -> list[dict]:
        return [s.descriptor() for s in self.sources.values()]

    def _pick(self, req: ChannelRequest):
        if req.source != "auto":
            return self.sources.get(req.source)
        found = [s for s in self.sources.values() if req.freq_hz is not None and s.covers(req.freq_hz)]
        if not found:
            return None
        found.sort(key=lambda s: (s.id != "rig", len([c for c in self.channels.values() if c.source is s])))
        return found[0]

    # ------------------------------------------------------------------ abonnements

    def subscribe(self, request: ChannelRequest, maxlen: int = QUEUE_FRAMES) -> Subscription:
        request.check()
        sub = Subscription(self, request, maxlen)
        self._attach(sub)
        return sub

    def _attach(self, sub: Subscription) -> None:
        req = sub.request
        source = self._pick(req)
        if source is None:
            if req.source == "auto" and req.freq_hz is None:
                sub._refuse(R_NO_SOURCE)
            else:
                self._waiting.append(sub)      # § 4.3 : la demande attend sa source
            return
        refusal = source.refusal(req)
        if refusal:
            sub._refuse(refusal)
            return
        key = source.channel_key(req)
        channel = next((c for c in self.channels.values() if c.source is source and c.key == key), None)
        if channel is None:
            cid = source.channel_id(key, next(self._numbers))
            channel = Channel(self, source, cid, key)
            self.channels[cid] = channel
            source.open(channel)
        out = channel.outputs.get((req.out_rate, req.out_format))
        if out is None:
            out = channel.outputs[(req.out_rate, req.out_format)] = _Output(req.out_rate, req.out_format)
        out.subscribers.append(sub)
        sub.channel, sub.output = channel, out
        sub._state = ACTIVE

    def _unsubscribe(self, sub: Subscription) -> None:
        if sub in self._waiting:
            self._waiting.remove(sub)
        channel, out = sub.channel, sub.output
        if channel is None or out is None:
            return
        if sub in out.subscribers:
            out.subscribers.remove(sub)
        if not out.subscribers:
            channel.outputs.pop((out.rate, out.format), None)
        if not channel.outputs:                # plus aucun usage : le canal disparaît
            self.channels.pop(channel.id, None)
            try:
                channel.source.close(channel)
            except Exception:                  # noqa: BLE001
                emit_event(codes.ORT_3007, logger=log, trace=True, erreur=f"canal {channel.id} : fermeture en erreur")

    def snapshot(self) -> dict:
        return {"sources": self.descriptors(), "channels": [c.snapshot() for c in self.channels.values()],
                "waiting": [s.request.usage for s in self._waiting]}
