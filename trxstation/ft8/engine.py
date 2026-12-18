# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Moteur de décodage FT8 d'UNE source (docs/ft8-cahier-des-charges.md § 5 et § 5.1 ; lot W1b).

- `SlotAssembler` : trames d'un canal du bus (12 kHz, `utc_ns` = heure à l'antenne, retard de capture déjà retranché)
  -> créneaux UTC de 15 s. Un créneau est rendu dès que le son atteint `READY_S` (14 s) après son début ; il est
  JETÉ s'il a reçu une trame `tx` (la source ne décode pas pendant sa propre émission, décision 18) ou s'il lui
  manque trop de son (trous, carte absente).
- `DepthControl` : profondeur de jt9 (seconde passe) tenue dans `second_pass_budget_s` : redescend d'un cran dès
  qu'un créneau dépasse, remonte d'un cran au plus toutes les 5 minutes quand le 90e percentile des 8 derniers
  créneaux laisse la place.
- `decode_slot` (appelé dans un fil à part : jamais dans la boucle de la passerelle) : première passe ft8_lib,
  SNR estimé par la station ; `second_pass` : jt9 sur le MÊME son, messages nouveaux seulement.
Réception seule : rien ici ne parle au poste ni au PTT.
"""
from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import decoders
from .signal import RATE, SLOT_S, SLOT_SAMPLES, estimate_snr, write_wav

READY_S = 14.0                     # le signal le plus tardif (DT +1 s) finit vers 14,1 s : on décode à 14 s
MIN_COVER = 0.90                   # part du son des 14 premières secondes exigée pour décoder
SLOT_NS = int(SLOT_S * 1e9)
_READY_SAMPLES = int(READY_S * RATE)


@dataclass
class Slot:
    start_ns: int                  # début UTC du créneau (multiple de 15 s)
    samples: np.ndarray            # 15 s à 12 kHz (float32, silence là où le son manquait)
    cover: float                   # part des 14 premières secondes reçue
    tx: bool                       # une trame `tx` est tombée dans le créneau
    freq_hz: int | None            # fréquence affichée du poste pendant le créneau (dernière lue)
    mode: str | None

    @property
    def start_s(self) -> float:
        return self.start_ns / 1e9

    @property
    def parity(self) -> int:
        return int(self.start_ns // SLOT_NS) % 2

    @property
    def usable(self) -> bool:
        return not self.tx and self.cover >= MIN_COVER


class SlotAssembler:
    def __init__(self) -> None:
        self._start: int | None = None
        self._buf = np.zeros(SLOT_SAMPLES, dtype=np.float32)
        self._filled = np.zeros(SLOT_SAMPLES, dtype=bool)
        self._tx = False
        self._done = False             # créneau en cours déjà rendu (on attend le suivant)
        self._freq: int | None = None
        self._mode: str | None = None

    def _new(self, start_ns: int) -> None:
        self._start = start_ns
        self._buf = np.zeros(SLOT_SAMPLES, dtype=np.float32)
        self._filled = np.zeros(SLOT_SAMPLES, dtype=bool)
        self._tx = False
        self._done = False

    def _close(self) -> Slot:
        cover = float(self._filled[:_READY_SAMPLES].mean())
        self._done = True
        return Slot(self._start or 0, self._buf.copy(), cover, self._tx, self._freq, self._mode)

    def feed(self, frame) -> list[Slot]:
        """Une trame -> créneaux prêts (0, 1, rarement 2 après un long trou : le plus ancien est rendu incomplet)."""
        if frame.format == "f32":
            x = np.frombuffer(frame.samples, dtype="<f4")
        else:
            x = np.frombuffer(frame.samples, dtype="<i2").astype(np.float32) / 32768.0
        if frame.rate != RATE or not len(x):
            return []
        if frame.freq_hz:
            self._freq = int(frame.freq_hz)
        if frame.mode:
            self._mode = frame.mode
        out: list[Slot] = []
        t0 = int(frame.utc_ns)
        pos = 0
        while pos < len(x):
            t = t0 + int(pos * 1e9 / RATE)
            start = (t // SLOT_NS) * SLOT_NS
            if self._start is None or start > self._start:
                if self._start is not None and not self._done:
                    out.append(self._close())          # créneau précédent jamais arrivé à 14 s (trou) : rendu tel quel
                self._new(start)
            elif start < self._start:                  # heure revenue en arrière (horloge corrigée) : trame ignorée
                return out
            offset = int(round((t - start) * RATE / 1e9))
            room = SLOT_SAMPLES - offset
            if room <= 0:                              # arrondi au bord du créneau
                pos += 1
                continue
            n = min(room, len(x) - pos)
            self._buf[offset:offset + n] = x[pos:pos + n]
            self._filled[offset:offset + n] = True
            if frame.tx:
                self._tx = True
            pos += n
            if not self._done and offset + n >= _READY_SAMPLES:
                out.append(self._close())
        return out


class DepthControl:
    """Profondeur de jt9 (1 à 3). `fixed` (1 à 3) : imposée par `[ft8] jt9_depth` ; 0 : choisie ici."""

    UP_EVERY_S = 300.0
    KEEP = 8

    def __init__(self, budget_s: float, fixed: int = 0, clock=time.monotonic):
        self.budget_s, self.fixed, self.clock = budget_s, fixed, clock
        self.depth = fixed or 1
        self.times: deque[float] = deque(maxlen=self.KEEP)
        self._changed = clock()

    def p90(self) -> float | None:
        if not self.times:
            return None
        ordered = sorted(self.times)
        return ordered[min(len(ordered) - 1, math.ceil(0.9 * len(ordered)) - 1)]

    def record(self, wall_s: float, timed_out: bool = False) -> None:
        if self.fixed:
            return
        self.times.append(wall_s)
        now = self.clock()
        if (timed_out or wall_s > self.budget_s) and self.depth > 1:
            self.depth -= 1
            self.times.clear()
            self._changed = now
            return
        p90 = self.p90()
        if (self.depth < 3 and len(self.times) >= self.KEEP and p90 is not None and p90 <= self.budget_s / 2
                and now - self._changed >= self.UP_EVERY_S):
            self.depth += 1
            self.times.clear()
            self._changed = now


@dataclass
class PassResult:
    decodes: list[decoders.Decode] = field(default_factory=list)
    error: str = ""
    wall_s: float = 0.0
    depth: int = 0


def write_slot(slot: Slot, path: Path) -> None:
    write_wav(path, slot.samples)


def first_pass(program: tuple[str, ...], slot: Slot, workdir: Path) -> PassResult:
    """ft8_lib sur le créneau ; SNR estimé par la station (ft8_lib n'en donne pas de vrai : § 16.1)."""
    wav = workdir / "creneau.wav"
    try:
        write_slot(slot, wav)
    except OSError:
        return PassResult(error="wav")
    run = decoders.run(decoders.FT8LIB, program, wav, workdir, timeout_s=10.0)
    out = []
    for d in run.decodes:
        try:
            snr = estimate_snr(slot.samples, d.freq_hz, d.dt_s)
        except Exception:                                  # noqa: BLE001 : un SNR manquant n'empêche rien
            snr = None
        out.append(decoders.Decode(d.message, d.freq_hz, d.dt_s, snr, d.decoder, d.flag))
    return PassResult(out, run.error, run.wall_s)


def second_pass(program: tuple[str, ...], slot_wav: Path, workdir: Path, depth: int,
                timeout_s: float) -> PassResult:
    """jt9 sur le son de la première passe (même fichier), dans son propre dossier (il y écrit ses fichiers)."""
    run = decoders.run(decoders.JT9, program, slot_wav, workdir, timeout_s=timeout_s, depth=depth)
    return PassResult(run.decodes, run.error, run.wall_s, depth)
