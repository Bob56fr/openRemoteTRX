# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Table des modes SSTV (docs/sstv-cahier-des-charges.md § 3) : DONNÉES seulement.

Chaque mode décrit un MOTIF qui se répète (`unit`) : une ligne (Martin, Scottie, Robot 72, Wraase) ou deux lignes qui
partagent leur couleur (Robot 36, PD). Une partie du motif est :
  - `("tone", durée_ms, Hz)` : fréquence fixe (synchronisation 1 200 Hz, palier, séparateur) ;
  - `("scan", durée_ms, canal)` : une ligne de pixels, de 1 500 Hz (0) à 2 300 Hz (255).
Canaux : `R`, `G`, `B` (couleur directe), `Y` (luminance de la ligne), `Y0` / `Y1` (luminance de la 1re / 2e ligne du
motif), `U` (B-Y) et `V` (R-Y), partagés par les lignes du motif.
`prefix` : parties émises une seule fois avant la première ligne (Scottie commence par une synchronisation).
`syncs` : position (ms, depuis le début du motif) de chaque synchronisation du motif, pour suivre la cadence.

Valeurs d'après les spécifications publiées des modes (durées de ligne, de pixel, codes VIS), vérifiées par les
vecteurs d'essai (durée totale, VIS) de tests/test_sstv_ss1a.py ; une valeur fausse se verra au premier essai réel.
Ajouter un mode = une entrée ici et ses essais ; jamais de `if mode ==` ailleurs.
"""
from __future__ import annotations

from dataclasses import dataclass

BLACK_HZ, WHITE_HZ, SYNC_HZ = 1500.0, 2300.0, 1200.0
VIS_ONE_HZ, VIS_ZERO_HZ, LEADER_HZ = 1100.0, 1300.0, 1900.0
# En-tête VIS : (durée_ms, Hz) ; les bits et la parité sont insérés entre le bit de départ et le bit d'arrêt
VIS_LEADER = ((300.0, LEADER_HZ), (10.0, SYNC_HZ), (300.0, LEADER_HZ), (30.0, SYNC_HZ))
VIS_BIT_MS = 30.0
VIS_STOP = (30.0, SYNC_HZ)


@dataclass(frozen=True)
class Mode:
    name: str            # nom court (fichiers, protocole) : "robot36", "martin1"…
    label: str           # nom montré
    vis: int
    width: int
    height: int
    unit: tuple          # parties du motif
    lines_per_unit: int
    syncs: tuple         # positions des synchronisations dans le motif (ms)
    prefix: tuple = ()
    tx: bool = False     # proposé à l'émission (décision 1 du cahier)

    @property
    def unit_ms(self) -> float:
        return sum(p[1] for p in self.unit)

    @property
    def units(self) -> int:
        return self.height // self.lines_per_unit

    @property
    def prefix_ms(self) -> float:
        return sum(p[1] for p in self.prefix)

    @property
    def image_s(self) -> float:
        """Durée de l'image sans l'en-tête VIS."""
        return (self.prefix_ms + self.units * self.unit_ms) / 1000

    @property
    def total_s(self) -> float:
        """Durée de l'émission complète, en-tête VIS compris."""
        return header_ms() / 1000 + self.image_s

    @property
    def sync_ms(self) -> float:
        """Durée de la synchronisation de ligne (la première du motif)."""
        t = 0.0
        for kind, dur, what in self.unit:
            if kind == "tone" and what == SYNC_HZ and abs(t - self.syncs[0]) < 1e-6:
                return dur
            t += dur
        return 0.0


def header_ms() -> float:
    return sum(d for d, _ in VIS_LEADER) + 8 * VIS_BIT_MS + VIS_STOP[0]


def _t(ms, hz):
    return ("tone", ms, hz)


def _s(ms, ch):
    return ("scan", ms, ch)


def _martin(name, label, vis, scan, tx):
    unit = (_t(4.862, SYNC_HZ), _t(0.572, BLACK_HZ), _s(scan, "G"), _t(0.572, BLACK_HZ), _s(scan, "B"),
            _t(0.572, BLACK_HZ), _s(scan, "R"), _t(0.572, BLACK_HZ))
    return Mode(name, label, vis, 320, 256, unit, 1, (0.0,), tx=tx)


def _scottie(name, label, vis, scan, tx):
    unit = (_t(1.5, BLACK_HZ), _s(scan, "G"), _t(1.5, BLACK_HZ), _s(scan, "B"), _t(9.0, SYNC_HZ),
            _t(1.5, BLACK_HZ), _s(scan, "R"))
    return Mode(name, label, vis, 320, 256, unit, 1, (1.5 + scan + 1.5 + scan,), prefix=(_t(9.0, SYNC_HZ),), tx=tx)


def _pd(name, label, vis, width, height, pixel_ms, tx):
    scan = pixel_ms * width
    unit = (_t(20.0, SYNC_HZ), _t(2.08, BLACK_HZ), _s(scan, "Y0"), _s(scan, "V"), _s(scan, "U"), _s(scan, "Y1"))
    return Mode(name, label, vis, width, height, unit, 2, (0.0,), tx=tx)


ROBOT36 = Mode("robot36", "Robot 36", 8, 320, 240,
               (_t(9.0, SYNC_HZ), _t(3.0, BLACK_HZ), _s(88.0, "Y0"), _t(4.5, BLACK_HZ), _t(1.5, LEADER_HZ),
                _s(44.0, "V"),
                _t(9.0, SYNC_HZ), _t(3.0, BLACK_HZ), _s(88.0, "Y1"), _t(4.5, WHITE_HZ), _t(1.5, LEADER_HZ),
                _s(44.0, "U")),
               2, (0.0, 150.0), tx=True)
ROBOT72 = Mode("robot72", "Robot 72", 12, 320, 240,
               (_t(9.0, SYNC_HZ), _t(3.0, BLACK_HZ), _s(138.0, "Y"), _t(4.5, BLACK_HZ), _t(1.5, LEADER_HZ),
                _s(69.0, "V"), _t(4.5, WHITE_HZ), _t(1.5, LEADER_HZ), _s(69.0, "U")),
               1, (0.0,))
WRAASE_SC2_180 = Mode("sc2_180", "Wraase SC2-180", 55, 320, 256,
                      (_t(5.5225, SYNC_HZ), _t(0.5, BLACK_HZ), _s(235.0, "R"), _s(235.0, "G"), _s(235.0, "B")),
                      1, (0.0,))

MODES: tuple[Mode, ...] = (
    ROBOT36,
    ROBOT72,
    _martin("martin1", "Martin M1", 44, 146.432, True),
    _martin("martin2", "Martin M2", 40, 73.216, True),
    _scottie("scottie1", "Scottie S1", 60, 138.24, True),
    _scottie("scottie2", "Scottie S2", 56, 88.064, True),
    _scottie("scottiedx", "Scottie DX", 76, 345.6, False),
    _pd("pd50", "PD 50", 93, 320, 256, 0.286, True),
    _pd("pd90", "PD 90", 99, 320, 256, 0.532, True),
    _pd("pd120", "PD 120", 95, 640, 496, 0.19, False),
    _pd("pd160", "PD 160", 98, 512, 400, 0.382, False),
    _pd("pd180", "PD 180", 96, 640, 496, 0.286, False),
    _pd("pd240", "PD 240", 97, 640, 496, 0.382, False),
    _pd("pd290", "PD 290", 94, 800, 616, 0.286, False),
    WRAASE_SC2_180,
)
BY_VIS = {m.vis: m for m in MODES}
BY_NAME = {m.name: m for m in MODES}
TX_MODES = tuple(m for m in MODES if m.tx)


def vis_bits(code: int) -> list[int]:
    """7 bits de données (poids faible d'abord) puis la parité PAIRE."""
    bits = [(code >> i) & 1 for i in range(7)]
    return bits + [sum(bits) % 2]
