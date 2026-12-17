# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Source `rig` du bus de canaux : le son reçu du poste (docs/canaux-cahier-des-charges.md § 3.1, § 6 ; lot MC1).

- Alimentée par une copie du son de `RxHub` (après gain et limiteur, AVANT FreeDV et SELCALL : le son tel que le
  poste le rend), trames de 20 ms à 48 kHz. Elle ne fait rien tant qu'aucun usage n'a ouvert le canal `rig`.
- UN canal, `rig` : fréquence, mode et largeur sont ceux du poste, LUS dans l'état de la passerelle (jamais
  changés : un usage ne règle pas le poste par le bus).
- Heure des échantillons (§ 6) : la carte son livre les trames en retard d'un délai variable, jamais en avance.
  Pour l'échantillon n, `arrivée - retard de capture - (n + 960) / 48 000` vaut donc l'origine VRAIE plus ce délai ;
  le minimum sur une fenêtre glissante (`WINDOW_S`) donne l'origine, et suit la lente dérive entre l'horloge de la
  carte et celle du système. L'heure ainsi calculée est celle d'arrivée à l'antenne, retard de capture retranché.
- Trous : trames jetées par la file de la carte (`overruns`, nombre connu) = saut de `sample_index` et drapeau
  `gap` ; décrochage de PortAudio (`xruns`, nombre inconnu) = drapeau `gap` seul, l'heure se recale d'elle-même.
- Carte absente (RigCard) : canal `suspendu` (`source_absente`) ; retour : `resumed` + `gap`, origine recalculée.
"""
from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Callable

import numpy as np

from ..errors import codes
from ..errors.emit import emit_event
from . import bus as B

log = logging.getLogger(__name__)

RATE = 48000
FRAME = 960
WINDOW_S = 10.0                    # fenêtre du minimum : assez pour voir passer une trame à l'heure
WINDOW_FRAMES = int(WINDOW_S * RATE / FRAME)


class RigSource:
    id = "rig"

    def __init__(self, rig_state: Callable[[], object], *, available: Callable[[], bool] = lambda: True,
                 latency_s: Callable[[], float] = lambda: 0.0, overruns: Callable[[], int] = lambda: 0,
                 xruns: Callable[[], int] = lambda: 0, clock: Callable[[], float] = time.time):
        self._rig_state, self._available, self._latency = rig_state, available, latency_s
        self._overruns, self._xruns, self._clock = overruns, xruns, clock
        self.channel: B.Channel | None = None
        self._n = 0                                     # index (48 kHz) du prochain échantillon depuis l'origine
        self._mins: deque[tuple[int, float]] = deque()  # (numéro de trame, candidat) : minimum glissant
        self._k = 0
        self._last_over = self._last_xrun = None
        self._failed = False

    # ------------------------------------------------------------------ contrat d'une source (bus.py)

    def descriptor(self) -> dict:
        state = "ok" if self._safe(self._available, True) else "absente"
        rig = self._safe(self._rig_state, None)
        freq = getattr(rig, "frequency_hz", None)
        return {"id": self.id, "type": "rig", "ranges": [[freq, freq]] if freq else [], "sample_rate": RATE,
                "sample_kind": "real", "bits": 16, "modes": [], "platforms": ["linux", "windows"],
                "clock": "system", "state": state}

    def covers(self, freq_hz: int) -> bool:
        rig = self._safe(self._rig_state, None)
        freq, bw = getattr(rig, "frequency_hz", None), getattr(rig, "passband_hz", None) or 3000
        return bool(freq) and abs(freq_hz - freq) <= bw

    def refusal(self, req: B.ChannelRequest) -> str:
        if req.out_format == "iq32":
            return B.R_MODE                             # le poste ne rend que du son
        return ""

    def channel_key(self, req: B.ChannelRequest) -> tuple:
        return ("rig",)

    def channel_id(self, key: tuple, number: int) -> str:
        return "rig"

    def open(self, channel: B.Channel) -> None:
        self.channel = channel
        self._restart()
        if not self._safe(self._available, True):
            channel.suspend(B.R_ABSENT)

    def close(self, channel: B.Channel) -> None:
        if self.channel is channel:
            self.channel = None

    # ------------------------------------------------------------------ son du poste (copie de RxHub)

    def feed(self, pcm: bytes) -> None:
        """Copie d'une trame reçue (int16, 48 kHz). Ne lève jamais : RxHub retirerait la copie."""
        channel = self.channel
        if channel is None:
            return
        try:
            self._feed(channel, pcm)
        except Exception:                               # noqa: BLE001
            if not self._failed:
                emit_event(codes.ORT_3007, logger=log, trace=True, erreur="canal rig : trame ignorée")
            self._failed = True

    def _feed(self, channel: B.Channel, pcm: bytes) -> None:
        arrival = self._clock()
        if not self._safe(self._available, True):
            channel.suspend(B.R_ABSENT)
            self._restart()
            return
        if channel.state != B.ACTIVE:
            channel.resume()                            # `resumed` et `gap` déjà posés par suspend()
        x = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        gap = flags = 0
        over, xrun = self._safe(self._overruns, 0), self._safe(self._xruns, 0)
        if self._last_over is not None and over > self._last_over:
            gap = (over - self._last_over) * FRAME
        if self._last_xrun is not None and xrun > self._last_xrun:
            flags |= B.FLAG_GAP
        self._last_over, self._last_xrun = over, xrun
        self._n += gap
        candidate = arrival - self._safe(self._latency, 0.0) - (self._n + len(x)) / RATE
        while self._mins and self._mins[-1][1] >= candidate:
            self._mins.pop()
        self._mins.append((self._k, candidate))
        while self._mins[0][0] <= self._k - WINDOW_FRAMES:
            self._mins.popleft()
        self._k += 1
        origin = self._mins[0][1]
        utc_ns = int(round((origin + self._n / RATE) * 1e9))
        rig = self._safe(self._rig_state, None)
        channel.set_tuning(getattr(rig, "frequency_hz", None), getattr(rig, "mode", None),
                           getattr(rig, "passband_hz", None))
        channel.push(x, utc_ns, gap_samples=gap, flags=flags)
        self._n += len(x)

    def _restart(self) -> None:
        self._n = self._k = 0
        self._mins.clear()
        self._last_over = self._last_xrun = None

    @staticmethod
    def _safe(fn, default):
        try:
            return fn()
        except Exception:                               # noqa: BLE001 : lecture d'état, jamais bloquante
            return default
