# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Source `sdr` du bus de canaux : canaux de fond du SDR (docs/canaux-cahier-des-charges.md § 3, § 17 ; lot MC2a).

- Source `tuned` : la bande couverte est celle du SDR en ce moment (centre ± demi-largeur utile), lue dans l'état du
  module SDR, relu toutes les `POLL_S` secondes (`POLL_IDLE_S` sans canal).
- Ouvrir un canal = action `channel` {op: open} vers le module (qui le passe à sdr-core : « chan open ») ; le
  fermer = {op: close}. L'état publié par le module fait foi : un canal absent de son état est redemandé (module ou
  sdr-core relancé), un canal hors de la bande passe `suspendu` (`hors_plage`), le module muet = `source_absente`.
- Trames : le module envoie des trames `ORS2` (son int16 à 48 kHz, heure à l'antenne calculée par sdr-core) en UDP
  sur 127.0.0.1, précédées de « ORSC » et du jeton du son du SDR (reçues par `SdrAudio`, gateway/audio/sdr_audio.py). Un saut de
  `sample_index` = trou (`gap_samples`).
- Réception seule : rien ici ne règle le centre du SDR (lot MC2c) ni ne touche au PTT.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

import numpy as np

from ..errors import codes
from ..errors.emit import emit_event
from . import bus as B
from .frames import FLAG_CLIP, FLAG_GAP, FLAG_OVERLOAD, FLAG_RESUMED, Frame

log = logging.getLogger(__name__)

MODES = ("usb", "lsb", "cw", "am", "nfm")
BW_MIN, BW_MAX = 100, 15000
RANGE = 0.95                     # part de la bande où un canal reste propre (= CHAN_RANGE de sdr-core)
POLL_S, POLL_IDLE_S = 1.0, 5.0
RATE = 48000
CHAN_COST_PCT, CHAN_ADMIT = 3.0, 0.8   # = sdr/service.py (admission, lot MC2b) : refus `charge` avant de demander


class SdrSource:
    id = "sdr"

    def __init__(self, call: Callable[[dict], Awaitable[dict]], clock: Callable[[], float] = time.monotonic):
        self._call, self._clock = call, clock
        self.state: dict = {}                            # dernier état publié par le module (action « state »)
        self.ok = False                                  # module joignable et sdr-core en marche
        self._chans: dict[int, B.Channel] = {}           # numéro du canal (côté module) -> canal du bus
        self._next: dict[int, int] = {}                  # sample_index attendu de la prochaine trame
        self._tasks: set[asyncio.Task] = set()
        self.frames = self.refused = 0
        self._pending = 0                                # canaux demandés depuis le dernier état lu (admission)
        self._usage: dict[tuple, str] = {}

    # ------------------------------------------------------------------ bande couverte
    def window(self) -> tuple[int, int] | None:
        s = self.state
        center, fs = s.get("center"), s.get("fs")
        if not self.ok or not isinstance(center, int) or not isinstance(fs, int) or isinstance(center, bool) or fs <= 0:
            return None
        half = int(fs / 2 * RANGE)
        return center - half, center + half

    # ------------------------------------------------------------------ contrat d'une source (bus.py)
    def descriptor(self) -> dict:
        w = self.window()
        return {"id": self.id, "type": "tuned", "ranges": [list(w)] if w else [],
                "sample_rate": self.state.get("fs") if w else None, "sample_kind": "complex", "bits": 16,
                "modes": list(MODES), "platforms": ["linux", "windows"], "clock": "system",
                "state": "ok" if w else "absente"}

    def covers(self, freq_hz: int) -> bool:
        w = self.window()
        return w is not None and w[0] <= freq_hz <= w[1]

    def refusal(self, req: B.ChannelRequest) -> str:
        if req.out_format == "iq32" or (req.mode or "").lower() not in MODES:
            return B.R_MODE                              # IQ des canaux : lot MC2b
        if req.bw_hz is None or not BW_MIN <= req.bw_hz <= BW_MAX:
            return B.R_WIDTH
        if req.freq_hz is None:
            return B.R_RANGE
        cpu, cap = self.state.get("cpu_total"), self.state.get("max_cpu_pct")
        if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (cpu, cap)) \
                and cpu + CHAN_COST_PCT * (1 + self._pending) > CHAN_ADMIT * cap:
            return B.R_LOAD                              # même règle que le module (admission, lot MC2b)
        return ""

    def channel_key(self, req: B.ChannelRequest) -> tuple:
        key = (int(req.freq_hz), (req.mode or "").lower(), int(req.bw_hz), req.agc, bool(req.retune))
        self._usage[key] = req.usage                     # nom du premier usage : dit dans un refus de déplacement
        return key

    def channel_id(self, key: tuple, number: int) -> str:
        return f"sdr:{number}"

    def open(self, channel: B.Channel) -> None:
        freq, mode, bw, _agc, _retune = channel.key
        channel.set_tuning(freq, mode, bw)
        n = int(channel.id.split(":")[1])
        self._chans[n] = channel
        self._next.pop(n, None)
        self._pending += 1
        if not self.covers(freq):
            channel.suspend(B.R_RANGE if self.window() else B.R_ABSENT)
        self._spawn(self._open(n, channel))

    def close(self, channel: B.Channel) -> None:
        n = int(channel.id.split(":")[1])
        if self._chans.pop(n, None) is not None:
            self._next.pop(n, None)
            self._spawn(self._send({"op": "close", "id": n}))

    # ------------------------------------------------------------------ module
    async def _open(self, n: int, channel: B.Channel) -> None:
        freq, mode, bw, agc, retune = channel.key
        usage = "".join(ch for ch in self._usage.get(channel.key, "").lower() if ch.isascii() and (ch.isalnum() or ch in "_:-"))[:32]
        try:
            await self._call({"action": "channel", "args": {"op": "open", "id": n, "freq_hz": freq, "mode": mode,
                                                            "bw_hz": bw, "agc": agc, "usage": usage,
                                                            "retune": retune}})
        except Exception as exc:                         # noqa: BLE001 : refus du module (charge) ou module absent
            if getattr(exc, "code", "") == "sdr_load" and self._chans.get(n) is channel:
                channel.suspend(B.R_LOAD)                # redemandé à chaque état lu, repris quand la charge baisse
            else:
                log.info("canal du SDR (open) : %s", exc)

    async def _send(self, args: dict) -> dict | None:
        try:
            return await self._call({"action": "channel", "args": args})
        except Exception as exc:                         # noqa: BLE001 : module absent ou refus : l'état le dira
            log.info("canal du SDR (%s) : %s", args.get("op"), exc)
            return None

    def _spawn(self, coro) -> None:
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:                             # pas de boucle (essais synchrones) : rien à envoyer
            coro.close()
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def update(self, snap: dict | None) -> None:
        """État du module relu : bande, canaux suspendus ou repris, canaux oubliés redemandés."""
        self.state = snap if isinstance(snap, dict) else {}
        self._pending = 0
        self.ok = self.state.get("state") == "running"
        known = {}
        for c in self.state.get("channels") or []:
            if isinstance(c, dict) and isinstance(c.get("id"), int):
                known[c["id"]] = c
        for n, channel in tuple(self._chans.items()):
            info = known.get(n)
            if not self.ok:
                channel.suspend(B.R_ABSENT)
            elif info is None:
                self._spawn(self._open(n, channel))    # module ou sdr-core relancé : canal redemandé
            elif info.get("state") == "suspendu":
                reason = info.get("reason")
                channel.suspend({"hors_plage": B.R_RANGE, "charge": B.R_LOAD,
                                 "source_reservee": B.R_RESERVED}.get(reason, B.R_ABSENT))
            else:
                channel.resume()

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                snap = await self._call({"action": "state"})
            except Exception:                            # noqa: BLE001 : module absent
                snap = None
            self.update(snap)
            try:
                await asyncio.wait_for(stop.wait(), POLL_S if self._chans else POLL_IDLE_S)
            except asyncio.TimeoutError:
                pass

    # ------------------------------------------------------------------ trames du module
    def on_frame(self, frame: Frame) -> None:
        """Trame `ORS2` reçue (jeton déjà vérifié). Ne lève jamais."""
        try:
            n = int(frame.channel.split(":")[1]) if frame.channel.startswith("sdr:") else -1
            channel = self._chans.get(n)
            if channel is None or frame.format != "pcm16" or frame.rate != RATE:
                self.refused += 1
                return
            self.frames += 1
            if channel.state != B.ACTIVE:
                if channel.reason == B.R_ABSENT:
                    channel.resume()                     # trames revenues : le module est là
                else:
                    return
            expected = self._next.get(n)
            gap = frame.sample_index - expected if expected is not None and frame.sample_index > expected else 0
            self._next[n] = frame.sample_index + frame.count
            x = np.frombuffer(frame.samples, dtype="<i2").astype(np.float32) / 32768.0
            channel.push(x, frame.utc_ns, gap_samples=gap,
                         flags=frame.flags & (FLAG_GAP | FLAG_OVERLOAD | FLAG_CLIP | FLAG_RESUMED))
        except Exception:                                # noqa: BLE001 : une trame fautive n'arrête pas la réception
            emit_event(codes.ORT_3007, logger=log, trace=True, erreur="canal du SDR : trame ignorée")
