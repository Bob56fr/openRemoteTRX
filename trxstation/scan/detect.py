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
CW, numérique étroit) ou trop large (QRM large bande) est écartée. Fréquence d'écoute, arrondie au PAS du scan (lot
SC3b, décisions de l'utilisateur du 2026-12-02) : plage à canaux (CB) = CENTRE du groupe (un canal, quel que soit le
mode) ; bande amateur = bord HAUT du groupe en LSB (porteuse supprimée au-dessus de la voix), bord BAS en USB.

Zoom (lot SC3b) : spectre en mode CENTRÉ sur la station, quelques centaines de balayages fins (~40 Hz par point) ;
`classify` reconnaît AM (porteuse fine au centre et bandes latérales des deux côtés), LSB / USB (énergie d'un seul côté,
sans porteuse), FM (bande large à niveau presque constant), « narrow » (CW, numérique étroit : jamais d'arrêt) ;
None = forme ambiguë. `ZoomWindow.present` dit si la station est encore là (pause et reprise jugées sur le waterfall
seul en mode guidé, plus sur le squelch).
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
        self.received = 0                               # balayages reçus du poste (gardés ou non)
        self.refused: str = ""                          # en-tête du dernier balayage refusé (diagnostic)

    def add(self, mode: int | None, f1_hz: int | None, f2_hz: int | None, points: list[int], at: float) -> bool:
        """Ajoute un balayage s'il est en mode fixe sur les bornes du scan ; True s'il a été gardé."""
        self.received += 1
        if (mode != 1 or f1_hz is None or f2_hz is None or len(points) < 20
                or abs(f1_hz - self.low_hz) > EDGE_TOLERANCE_HZ or abs(f2_hz - self.high_hz) > EDGE_TOLERANCE_HZ):
            self.refused = f"mode {mode}, bornes {f1_hz}-{f2_hz} Hz, {len(points)} points"
            return False
        if self.sweeps and len(points) != len(self.sweeps[0]):
            self.sweeps.clear()                         # autre résolution : on repart de zéro
        self.sweeps.append(list(points))
        self.last_at = at
        return True

    def stations(self, mode: str | None, step_hz: int = ROUND_HZ, channels: bool = False,
                 occupancy: float = OCCUPANCY) -> list[Station]:
        return find_stations(list(self.sweeps), self.low_hz, self.high_hz, mode, step_hz, channels, occupancy)

    def clear(self) -> None:
        self.sweeps.clear()
        self.last_at = None

    def floor(self) -> float | None:
        """Plancher du bruit (20 % des points les plus bas) des balayages gardés ; None si trop peu."""
        values = sorted(v for s in self.sweeps for v in s)
        if len(self.sweeps) < 3 or not values:
            return None
        return statistics.median(values[: max(1, len(values) // 5)])


def find_stations(sweeps: list[list[int]], low_hz: int, high_hz: int, mode: str | None,
                  step_hz: int = ROUND_HZ, channels: bool = False, occupancy: float = OCCUPANCY) -> list[Station]:
    """Stations repérées (triées par fréquence) dans des balayages de même longueur couvrant [low_hz, high_hz] ;
    fréquence d'écoute arrondie au pas `step_hz` (centre du groupe si `channels`, sinon bord selon la BLU)."""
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
        busy = i < n and hot[i][0] >= occupancy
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
        if channels:
            dial = (g_low + g_high) / 2
        elif mode in ("LSB", "PKTLSB"):
            dial = g_high
        elif mode in ("USB", "PKTUSB"):
            dial = g_low
        else:
            dial = (g_low + g_high) / 2
        step = max(ROUND_HZ, int(step_hz or ROUND_HZ))
        dial = int(round(dial / step) * step)
        if dial < low_hz:
            dial += step
        if dial > high_hz:
            dial -= step
        if excluded(dial):
            continue
        cols = hot[a:b + 1]
        out.append(Station(dial, int(g_low), int(g_high), round(max(c[1] for c in cols), 1),
                           round(max(c[0] for c in cols), 2)))
    return sorted(out, key=lambda s: s.hz)


# ------------------------------------------------------------------ zoom : mode du signal et présence

ZOOM_SPAN_HZ = 20_000            # SPECTRUM_SPAN de Hamlib (largeur totale, ± 10 kHz) : assez pour une FM
ZOOM_MIN_SWEEPS = 6
CARRIER_HZ = 150                 # porteuse AM : raie dans ± 150 Hz du centre
VOICE_LOW_HZ, VOICE_HIGH_HZ = 300, 3_000
FM_MIN_WIDTH_HZ = 5_000
NARROW_MAX_HZ = 500
QRM_MIN_WIDTH_HZ = 11_500        # presque toute la zone d'analyse occupée : QRM large bande (essai du 2026-12-02)
ANALYSIS_HZ = 6_000              # zone d'analyse : ± 6 kHz autour du cadran (sur une bande chargée, les QSO voisins
                                 # du zoom de ± 10 kHz faisaient conclure « QRM » : essai du 2026-12-02 sur 20 m)
STEADY_CV = 0.15                 # chaque point de la bande presque constant d'un balayage à l'autre : numérique
                                 # (une voix, même sans pause, fait fluctuer chaque fréquence : syllabes, formants)
SIDE_RATIO = 3.0                 # BLU : un côté au moins 3 fois plus chargé que l'autre
CARRIER_MARGIN = 10              # porteuse AM : au-dessus des bandes latérales (unités du poste)


ZOOM_CENTER_TOLERANCE_HZ = 5_000  # Icom : le centre du mode centré est le MILIEU DU FILTRE (+1,5 kHz en USB), pas le
                                  # cadran (essai du 2026-12-02 : 27 431 500 Hz pour 27 430 000 en USB)


class ZoomWindow:
    """Derniers balayages en mode CENTRÉ autour de la station écoutée (`center_hz` = fréquence du cadran, largeur totale
    `span_hz`) ; `offset_hz` = cadran - centre des balayages, pour placer la porteuse au bon point."""

    def __init__(self, center_hz: int, span_hz: int = ZOOM_SPAN_HZ, maxlen: int = 40):
        self.center_hz, self.span_hz = center_hz, span_hz
        self.offset_hz = 0
        self.sweeps: deque[tuple[float, list[int]]] = deque(maxlen=maxlen)

    def add(self, mode: int | None, f1_hz: int | None, points: list[int], at: float) -> bool:
        if (mode != 0 or f1_hz is None or abs(f1_hz - self.center_hz) > ZOOM_CENTER_TOLERANCE_HZ
                or len(points) < 50):
            return False
        if self.sweeps and len(points) != len(self.sweeps[0][1]):
            self.sweeps.clear()
        self.offset_hz = self.center_hz - f1_hz
        self.sweeps.append((at, list(points)))
        return True

    def recent(self, since: float | None = None) -> list[list[int]]:
        return [s for t, s in self.sweeps if since is None or t >= since]

    def classify(self, channels: bool) -> str | None:
        return classify(self.recent(), self.span_hz, channels, self.offset_hz)

    def refine(self, kind: str, step_hz: int) -> int | None:
        return refine_dial(self.recent(), self.span_hz, kind, self.offset_hz, step_hz)

    def present(self, since: float, wide: bool = False) -> bool:
        """Station encore là : énergie dans la bande de la voix (± 3 kHz, ± 8 kHz pour une FM) depuis `since`."""
        return signal_present(self.recent(since), self.span_hz, wide, self.offset_hz)


def _profile(sweeps: list[list[int]]) -> tuple[list[float], list[float], float, float] | None:
    """(moyenne au-dessus du plancher, part du temps occupée, plancher, seuil) par point ; None si trop peu."""
    if len(sweeps) < 2:
        return None
    n = len(sweeps[0])
    if any(len(s) != n for s in sweeps):
        return None
    values = sorted(v for s in sweeps for v in s)
    low = values[: max(1, len(values) // 5)]               # 20 % les plus bas : le bruit, même si le signal est large
    floor = statistics.median(low)
    mad = statistics.median(abs(v - floor) for v in low) or 1.0
    margin = max(MIN_MARGIN, MAD_FACTOR * mad)
    mean = [statistics.fmean(s[i] for s in sweeps) - floor for i in range(n)]
    occ = [sum(s[i] > floor + margin for s in sweeps) / len(sweeps) for i in range(n)]
    return mean, occ, floor, margin


def _band(n: int, span_hz: int, low: float, high: float, offset: float = 0.0) -> range:
    """Indices des points entre `low` et `high` Hz autour du CADRAN (négatif = dessous) ; `offset` = cadran - centre
    des balayages."""
    per = span_hz / (n - 1)
    c = (n - 1) / 2
    return range(max(0, round(c + (offset + low) / per)), min(n, round(c + (offset + high) / per) + 1))


def _steady(sweeps: list[list[int]], idx: range, floor: float) -> bool:
    """Mode numérique : les points OCCUPÉS de la bande `idx` restent presque constants d'un balayage à l'autre
    (écart-type relatif médian sous STEADY_CV). Une voix fait fluctuer chaque fréquence, même quand l'énergie totale
    de la bande reste constante (personne qui parle sans pause : essai du 2026-12-02 sur 14,250 et 14,225 MHz)."""
    cvs = []
    for i in idx:
        column = [max(0.0, s[i] - floor) for s in sweeps]
        mean = statistics.fmean(column)
        if mean >= MIN_MARGIN:
            cvs.append(statistics.pstdev(column) / mean)
    return len(cvs) >= 3 and statistics.median(cvs) < STEADY_CV


def classify(sweeps: list[list[int]], span_hz: int, channels: bool = False, offset: float = 0.0) -> str | None:
    """« AM », « FM », « LSB », « USB » ; écartés : « narrow » (CW, numérique étroit, PORTEUSE SEULE), « digital »
    (bande latérale à énergie constante), « qrm » (plus large que QRM_MIN_WIDTH_HZ) ; None = forme ambiguë (écartée
    aussi par le scan : essai du 2026-12-02, beaucoup d'arrêts sur du QRM, des porteuses et du numérique)."""
    if len(sweeps) < ZOOM_MIN_SWEEPS:
        return None
    prof = _profile(sweeps)
    if prof is None:
        return None
    mean, occ, floor, margin = prof
    n = len(mean)
    per = span_hz / (n - 1)
    busy = [i for i in _band(n, span_hz, -ANALYSIS_HZ, ANALYSIS_HZ, offset) if occ[i] >= OCCUPANCY]
    if not busy:
        return None
    width = (max(busy) - min(busy) + 1) * per
    carrier = max((mean[i] for i in _band(n, span_hz, -CARRIER_HZ, CARRIER_HZ, offset)), default=0.0)
    near = [mean[i] for i in list(_band(n, span_hz, -700, -300, offset)) + list(_band(n, span_hz, 300, 700, offset))]
    peak = carrier - (statistics.median(near) if near else 0.0)          # raie fine au-dessus de ses voisines
    carrier_steady = (max((occ[i] for i in _band(n, span_hz, -CARRIER_HZ, CARRIER_HZ, offset)), default=0.0) >= 0.8
                      and peak >= CARRIER_MARGIN)
    below = sum(max(0.0, mean[i]) for i in _band(n, span_hz, -VOICE_HIGH_HZ, -VOICE_LOW_HZ, offset))
    above = sum(max(0.0, mean[i]) for i in _band(n, span_hz, VOICE_LOW_HZ, VOICE_HIGH_HZ, offset))
    side_level = max((mean[i] for i in _band(n, span_hz, -VOICE_HIGH_HZ, -VOICE_LOW_HZ, offset)), default=0.0)
    side_level = max(side_level, max((mean[i] for i in _band(n, span_hz, VOICE_LOW_HZ, VOICE_HIGH_HZ, offset)), default=0.0))
    if width <= NARROW_MAX_HZ:
        return "narrow"                                     # porteuse seule, CW : jamais présentée
    if width >= QRM_MIN_WIDTH_HZ:
        return "qrm"
    if width >= FM_MIN_WIDTH_HZ and not carrier_steady:
        levels = [mean[i] for i in busy]
        if statistics.pstdev(levels) <= 0.35 * max(1.0, statistics.fmean(levels)):
            return "FM"
    low_band = _band(n, span_hz, -VOICE_HIGH_HZ, -VOICE_LOW_HZ, offset)
    high_band = _band(n, span_hz, VOICE_LOW_HZ, VOICE_HIGH_HZ, offset)
    if carrier_steady and carrier >= side_level + CARRIER_MARGIN and below > 0 and above > 0:
        if max(below, above) / max(1e-9, min(below, above)) < SIDE_RATIO:
            return "digital" if _steady(sweeps, high_band, floor) and _steady(sweeps, low_band, floor) else "AM"
    if below >= SIDE_RATIO * max(above, 1e-9) and below > margin:
        return "digital" if _steady(sweeps, low_band, floor) else "LSB"
    if above >= SIDE_RATIO * max(below, 1e-9) and above > margin:
        return "digital" if _steady(sweeps, high_band, floor) else "USB"
    return None


def refine_dial(sweeps: list[list[int]], span_hz: int, kind: str, offset: float, step_hz: int) -> int | None:
    """Décalage (Hz) à ajouter au cadran pour tomber sur la porteuse d'une BLU, d'après le zoom (~40 Hz par point) :
    la voix commence 300 Hz AU-DESSUS de la porteuse en USB et finit 300 Hz AU-DESSOUS en LSB ; arrondi au pas.
    Le waterfall large ne voit qu'à ~700 Hz près (essai du 2026-12-02 : 14,249 pour un QSO sur 14,250). None = rien à
    corriger (AM, FM, bord illisible)."""
    if kind not in ("USB", "LSB"):
        return None
    prof = _profile(sweeps)
    if prof is None:
        return None
    mean, occ, _, margin = prof
    n = len(mean)
    per = span_hz / (n - 1)
    c = (n - 1) / 2
    area = _band(n, span_hz, -4_000, 4_000, offset)
    busy = [i for i in area if occ[i] >= OCCUPANCY and mean[i] >= margin / 2]
    if len(busy) < 3:
        return None
    rel = [(i - c) * per - offset for i in busy]           # Hz par rapport au cadran
    carrier = (min(rel) - VOICE_LOW_HZ) if kind == "USB" else (max(rel) + VOICE_LOW_HZ)
    step = max(ROUND_HZ, int(step_hz or ROUND_HZ))
    shift = int(round(carrier / step) * step)
    return shift or None


def signal_present(sweeps: list[list[int]], span_hz: int, wide: bool = False, offset: float = 0.0) -> bool:
    prof = _profile(sweeps) if len(sweeps) >= 2 else None
    if prof is None:
        return False
    _, occ, _, _ = prof
    reach = 8_000 if wide else VOICE_HIGH_HZ
    return any(occ[i] > 0 for i in _band(len(occ), span_hz, -reach, reach, offset))


def visit_order(stations: list[Station], freq_hz: int) -> list[int]:
    """Fréquences à visiter : d'abord au-dessus de F, puis du bas (comme le scan avec un pas)."""
    hz = [s.hz for s in stations]
    return [f for f in hz if f > freq_hz] + [f for f in hz if f <= freq_hz]
