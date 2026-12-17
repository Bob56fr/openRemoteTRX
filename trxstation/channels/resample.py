# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Passage du son à 48 kHz aux cadences de sortie d'un canal (docs/canaux-cahier-des-charges.md § 4.1).

Décimation entière (48 000 / cadence = 1, 2, 3, 4 ou 6) par un filtre passe-bas à phase linéaire (sinus cardinal
fenêtré de Blackman), avec mémoire d'une trame à l'autre : la sortie est CONTINUE, sans clic aux bords des trames.
Retard du filtre (`delay_s`) : connu, retranché de l'heure des trames par la source.
"""
from __future__ import annotations

import numpy as np

IN_RATE = 48000
OUT_RATES = (8000, 12000, 16000, 24000, 48000)
TAPS_PER_FACTOR = 32          # 6 : 193 coefficients ; affaiblissement > 70 dB au-delà de la nouvelle demi-cadence


def design(factor: int) -> np.ndarray:
    n = TAPS_PER_FACTOR * factor + 1
    cutoff = 0.45 / factor                         # en fraction de la cadence d'entrée (0,5 = Nyquist)
    k = np.arange(n) - (n - 1) / 2
    h = 2 * cutoff * np.sinc(2 * cutoff * k) * np.blackman(n)
    return h / h.sum()


class Decimator:
    """Son mono float (-1..1) à 48 kHz -> son mono float à `out_rate`, trame par trame."""

    def __init__(self, out_rate: int):
        if out_rate not in OUT_RATES:
            raise ValueError(f"cadence de sortie non prise en charge : {out_rate}")
        self.out_rate = out_rate
        self.factor = IN_RATE // out_rate
        self.taps = design(self.factor) if self.factor > 1 else None
        self._hist = np.zeros(len(self.taps) - 1 if self.taps is not None else 0)
        self._phase = 0                            # index (dans le bloc courant) du prochain échantillon gardé

    @property
    def delay_s(self) -> float:
        return 0.0 if self.taps is None else (len(self.taps) - 1) / 2 / IN_RATE

    def reset(self) -> None:
        self._hist[:] = 0
        self._phase = 0

    def process(self, x: np.ndarray) -> np.ndarray:
        if self.taps is None:
            return x
        buf = np.concatenate((self._hist, x))
        full = np.convolve(buf, self.taps, mode="valid")      # len(x) sorties, alignées sur x
        out = full[self._phase::self.factor]
        self._phase = (self._phase - len(x)) % self.factor
        self._hist = buf[len(buf) - len(self._hist):]
        return out
