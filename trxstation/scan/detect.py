# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Repérage des stations dans le waterfall du poste (docs/scan-cahier-des-charges.md § 8, lot SC3) : calculs PURS.

Le spectre du poste est mis en mode FIXE sur la plage du scan ; ses balayages (points de 0 à 160) servent d'OUTIL DE
DÉTECTION au moteur du scan : sur une bande peu occupée, il ne visite que les fréquences où une station apparaît, au
lieu de balayer au hasard des centaines de canaux silencieux (précision de l'utilisateur du 2026-12-01). Ce n'est pas
un affichage pour l'opérateur.

Méthode : plancher de bruit = médiane de tous les points des derniers balayages ; un point est « occupé » quand il
dépasse le plancher d'un seuil (écart absolu médian, jamais moins de MIN_MARGIN) dans au moins OCCUPANCY des
balayages (une voix BLU est intermittente) ; points occupés voisins = une station. Une raie trop étroite (porteuse,
CW, numérique étroit) ou trop large (QRM large bande) est écartée. Fréquence d'écoute : bord HAUT du groupe en LSB
(porteuse supprimée au-dessus de la voix), bord BAS en USB, centre sinon.
"""
from __future__ import annotations

import statistics
from collections import deque
from dataclasses import dataclass

from .plan import excluded

MAX_SWEEPS = 24                  # balayages gardés (quelques secondes)
MIN_SWEEPS = 4                   # en dessous : pas d'avis (rien de repéré)
MIN_MARGIN = 8                   # seuil minimal au-dessus du plancher (unités du poste, 0 à 160)
MAD_FACTOR = 4.0
OCCUPANCY = 0.2                  # part des balayages où le point est occupé
MIN_WIDTH_HZ, MAX_WIDTH_HZ = 800, 8000
ROUND_HZ = 100
EDGE_TOLERANCE_HZ = 2_000        # balayage dont les bornes ne sont pas celles du scan : ignoré


@dataclass(frozen=True)
class Station:
    hz: int                      # fréquence d'écoute proposée
    low_hz: int
    high_hz: int
    strength: float              # moyenne au-dessus du plancher (unités du poste)
    occupancy: float


class SweepWindow:
    """Derniers balayages en mode FIXE dont les bornes sont celles de la plage du scan."""

    def __init__(self, low_hz: int, high_hz: int, maxlen: int = MAX_SWEEPS):
        self.low_hz, self.high_hz = low_hz, high_hz
        self.sweeps: deque[list[int]] = deque(maxlen=maxlen)
        self.last_at: float | None = None

    def add(self, mode: int | None, f1_hz: int | None, f2_hz: int | None, points: list[int], at: float) -> bool:
        """Ajoute un balayage s'il est en mode fixe sur les bornes du scan ; True s'il a été gardé."""
        if (mode != 1 or f1_hz is None or f2_hz is None or len(points) < 20
                or abs(f1_hz - self.low_hz) > EDGE_TOLERANCE_HZ or abs(f2_hz - self.high_hz) > EDGE_TOLERANCE_HZ):
            return False
        if self.sweeps and len(points) != len(self.sweeps[0]):
            self.sweeps.clear()                         # autre résolution : on repart de zéro
        self.sweeps.append(list(points))
        self.last_at = at
        return True

    def stations(self, mode: str | None) -> list[Station]:
        return find_stations(list(self.sweeps), self.low_hz, self.high_hz, mode)


def find_stations(sweeps: list[list[int]], low_hz: int, high_hz: int, mode: str | None) -> list[Station]:
    """Stations repérées (triées par fréquence) dans des balayages de même longueur couvrant [low_hz, high_hz]."""
    if len(sweeps) < MIN_SWEEPS or high_hz <= low_hz:
        return []
    n = len(sweeps[0])
    if n < 20 or any(len(s) != n for s in sweeps):
        return []
    values = [v for s in sweeps for v in s]
    floor = statistics.median(values)
    mad = statistics.median(abs(v - floor) for v in values) or 1.0
    margin = max(MIN_MARGIN, MAD_FACTOR * mad)
    hz_per_point = (high_hz - low_hz) / (n - 1)
    hot: list[tuple[float, float]] = []                 # (occupation, moyenne au-dessus du plancher)
    for i in range(n):
        column = [s[i] for s in sweeps]
        occ = sum(v > floor + margin for v in column) / len(column)
        hot.append((occ, statistics.fmean(column) - floor))
    groups: list[tuple[int, int]] = []
    start = None
    for i in range(n + 1):
        busy = i < n and hot[i][0] >= OCCUPANCY
        if busy and start is None:
            start = i
        elif not busy and start is not None:
            groups.append((start, i - 1))
            start = None
    out = []
    for a, b in groups:
        width = (b - a + 1) * hz_per_point
        narrow_ok = hz_per_point >= MIN_WIDTH_HZ and b - a + 1 <= 4     # résolution grossière : 1 à 4 points
        if not (MIN_WIDTH_HZ <= width <= MAX_WIDTH_HZ or narrow_ok):
            continue
        g_low = low_hz + a * hz_per_point - hz_per_point / 2
        g_high = low_hz + b * hz_per_point + hz_per_point / 2
        if mode in ("LSB", "PKTLSB"):
            dial = g_high
        elif mode in ("USB", "PKTUSB"):
            dial = g_low
        else:
            dial = (g_low + g_high) / 2
        dial = int(round(dial / ROUND_HZ) * ROUND_HZ)
        dial = min(max(dial, low_hz), high_hz)
        if excluded(dial):
            continue
        cols = hot[a:b + 1]
        out.append(Station(dial, int(g_low), int(g_high), round(max(c[1] for c in cols), 1),
                           round(max(c[0] for c in cols), 2)))
    return sorted(out, key=lambda s: s.hz)


def visit_order(stations: list[Station], freq_hz: int) -> list[int]:
    """Fréquences à visiter : d'abord au-dessus de F, puis du bas (comme le scan avec un pas)."""
    hz = [s.hz for s in stations]
    return [f for f in hz if f > freq_hz] + [f for f in hz if f <= freq_hz]
