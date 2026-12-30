# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Plage et canaux d'un scan (docs/scan-cahier-des-charges.md § 4) : calculs PURS, sans réseau ni poste.

Plage = la plus PETITE plage d'usage qui contient la fréquence F du poste au lancement, coupée aux bornes du SEGMENT
DE RELAIS du poste qui contient F (fiche technique `rigspec/models/<n°>.toml`, rubrique `[scan] segments_khz`). Un
scan lancé sur 40 m reste sur 40 m : jamais de changement de bande, jamais de relais du PA ou du coupleur qui commute.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from functools import lru_cache

from ..rigspec import FOLDER

MIN_STEP_HZ, MAX_STEP_HZ = 500, 100_000
MAX_CHANNELS = 4000
STEPS_HZ = (500, 1_000, 2_500, 5_000, 10_000, 12_500, 25_000)


class ScanPlanError(ValueError):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code


@dataclass(frozen=True)
class Range:
    name: str
    kind: str              # amateur, cb, broadcast, other
    low_hz: int
    high_hz: int

    @property
    def width(self) -> int:
        return self.high_hz - self.low_hz

    def contains(self, hz: int) -> bool:
        return self.low_hz <= hz <= self.high_hz


def _r(name: str, kind: str, low_khz: float, high_khz: float) -> Range:
    return Range(name, kind, int(round(low_khz * 1000)), int(round(high_khz * 1000)))


# Plages d'usage (décision de l'utilisateur du 2026-12-01, § 4) : bandes amateur (Région 1) et plages de l'utilisateur.
# La plus petite qui contient F l'emporte (sur 3,7 MHz : 80 m, pas 2000-5000).
USAGE_RANGES: tuple[Range, ...] = (
    _r("160m", "amateur", 1810, 2000), _r("80m", "amateur", 3500, 3800), _r("60m", "amateur", 5351.5, 5366.5),
    _r("40m", "amateur", 7000, 7200), _r("30m", "amateur", 10100, 10150), _r("20m", "amateur", 14000, 14350),
    _r("17m", "amateur", 18068, 18168), _r("15m", "amateur", 21000, 21450), _r("12m", "amateur", 24890, 24990),
    _r("10m", "amateur", 28000, 29700), _r("6m", "amateur", 50000, 52000), _r("4m", "amateur", 70000, 70500),
    _r("CB", "cb", 27150, 27970), _r("6125-6846 kHz", "other", 6125, 6846),
    _r("2000-5000 kHz", "other", 2000, 5000), _r("1600-2000 kHz", "other", 1600, 2000),
)

def usage_ranges(extra: object = ()) -> tuple[Range, ...]:
    """Plages fixes + plages ajoutées par la station (`[scan] ranges` de station.toml, lot SC6a, « Nom: bas-haut » en
    kHz, déjà validées par la configuration ; une entrée illisible est ignorée ici)."""
    from ..config import scan_range_parts
    added = []
    for entry in extra if isinstance(extra, (list, tuple)) else ():
        parts = scan_range_parts(entry)
        if parts is not None:
            added.append(_r(parts[0], "station", parts[1], parts[2]))
    return USAGE_RANGES + tuple(added)


# Zones d'une plage (demande de l'utilisateur du 2026-12-02 : « Zone DX » du 27 MHz) : identifiant -> (plage, bas,
# haut en kHz). Annoncées aux clients dans `hello.scan_zones` (bouton proposé quand le poste est dans la plage) ;
# `scan_start` `zone` restreint la plage du scan, mémoires comprises.
ZONES_KHZ: dict[str, tuple[str, float, float]] = {
    "dx": ("CB", 27400, 27800),
}


def zones() -> list[dict]:
    """Zones pour `hello.scan_zones` : identifiant, plage parente et ses bornes, bornes de la zone (Hz)."""
    out = []
    for zid, (name, low, high) in ZONES_KHZ.items():
        parent = next(r for r in USAGE_RANGES if r.name == name)
        out.append({"id": zid, "range": name, "range_low_hz": parent.low_hz, "range_high_hz": parent.high_hz,
                    "low_hz": int(low * 1000), "high_hz": int(high * 1000)})
    return out


MIN_CUSTOM_HZ = 5_000


def custom_range(low_hz: int, high_hz: int, spec: ScanSpec, ranges: tuple[Range, ...] | None = None) -> Range:
    """Plage choisie par l'opérateur (modèle de scan) : toujours DANS une seule plage d'usage et un seul segment de
    relais du poste (jamais de changement de bande) ; ScanPlanError « scan_range » sinon."""
    if high_hz - low_hz < MIN_CUSTOM_HZ:
        raise ScanPlanError("scan_range", f"plage de {MIN_CUSTOM_HZ // 1000} kHz au moins")
    rng = scan_range(low_hz, spec, USAGE_RANGES if ranges is None else ranges)
    if not rng.contains(high_hz):
        raise ScanPlanError("scan_range", f"{low_hz / 1e6:.4f}–{high_hz / 1e6:.4f} MHz : à cheval sur deux plages "
                                          f"(ou deux segments du poste)")
    return Range(rng.name, rng.kind, low_hz, high_hz)


def apply_zone(rng: Range, zone: str | None) -> Range:
    """Plage restreinte à la zone ; ScanPlanError « scan_range » si la zone n'existe pas pour cette plage."""
    if not zone:
        return rng
    found = ZONES_KHZ.get(zone)
    if found is None or found[0] != rng.name:
        raise ScanPlanError("scan_range", f"zone « {zone} » inconnue pour la plage {rng.name}")
    low, high = max(rng.low_hz, int(found[1] * 1000)), min(rng.high_hz, int(found[2] * 1000))
    if low >= high:
        raise ScanPlanError("scan_range", f"zone « {zone} » hors du segment du poste")
    return Range(rng.name, rng.kind, low, high)


# Fréquences jamais visitées (modes numériques et balises : jamais de la voix ; § 4) : (centre kHz, demi-largeur kHz)
EXCLUDED_KHZ: tuple[tuple[float, float], ...] = (
    (1840, 3), (3573, 3), (5357, 3), (7047.5, 2), (7074, 3), (10136, 3), (14074, 3), (14080, 2), (14100, 1),
    (18100, 3), (18110, 1), (21074, 3), (21140, 2), (21150, 1), (24915, 3), (24930, 1), (28074, 3), (28180, 2),
    (28200, 1), (50313, 3), (50318, 2),
)

# Portions de PHONIE des bandes amateur HF (demande de l'utilisateur du 2026-12-02) : plan de bandes IARU Région 1,
# HF, en vigueur depuis le 16 octobre 2020 (édité par DF5JL) ; CW, modes étroits, numériques, balises, satellites et
# canal de garde retirés ; plus bas réglage LSB 1843 / 3603 / 7053 kHz, plus haut réglage USB 5363 kHz sur 60 m, voix
# 3 kHz sous le haut de bande de 20 à 10 m (notes du plan). Bande absente = pas de restriction (CB, 6 m, 4 m) ; liste
# vide = aucune phonie (30 m).
PHONE_KHZ: dict[str, tuple[tuple[float, float], ...]] = {
    "160m": ((1843, 2000),), "80m": ((3603, 3800),), "60m": ((5354, 5363),), "40m": ((7053, 7200),),
    "30m": (), "20m": ((14112, 14347),), "17m": ((18120, 18165),), "15m": ((21151, 21447),),
    "12m": ((24940, 24987),), "10m": ((28320, 29200), (29520, 29697)),
}


def phone_parts(rng: Range) -> list[tuple[int, int]]:
    """Portions de la plage où la phonie est permise (Hz) ; toute la plage hors des bandes amateur HF."""
    parts = PHONE_KHZ.get(rng.name) if rng.kind == "amateur" else None
    if parts is None:
        return [(rng.low_hz, rng.high_hz)]
    out = []
    for low_khz, high_khz in parts:
        low, high = max(rng.low_hz, int(low_khz * 1000)), min(rng.high_hz, int(high_khz * 1000))
        if low < high:
            out.append((low, high))
    return out


def voice_ok(rng: Range, hz: int) -> bool:
    return any(low <= hz <= high for low, high in phone_parts(rng))


# Bande latérale d'usage en BLU : LSB sous 10 MHz, sauf 60 m (USB), USB au-dessus (bandes amateur seulement)
SIDEBAND_SPLIT_HZ = 10_000_000
USB_EXCEPTIONS = ("60m",)


@dataclass(frozen=True)
class ScanSpec:
    """Rubrique `[scan]` de la fiche technique du poste : segments où aucun relais ne commute (kHz, bornes comprises)."""
    segments: tuple[tuple[int, int], ...] = ()


def parse_spec(text: str, where: str = "fiche") -> ScanSpec:
    data = tomllib.loads(text).get("scan")
    if data is None:
        return ScanSpec()
    if not isinstance(data, dict) or set(data) - {"segments_khz"}:
        raise ScanPlanError("scan_spec", f"{where} [scan] : seul « segments_khz » est permis")
    segs = data.get("segments_khz", [])
    out = []
    for seg in segs if isinstance(segs, list) else [None]:
        if (not isinstance(seg, list) or len(seg) != 2 or not all(isinstance(v, int) and not isinstance(v, bool)
                                                                  for v in seg) or not 0 < seg[0] < seg[1]):
            raise ScanPlanError("scan_spec", f"{where} [scan] segments_khz : paires [bas, haut] en kHz entiers")
        out.append((seg[0] * 1000, seg[1] * 1000 + 999))       # « 1999 » = jusqu'à 1 999,999 kHz
    out.sort()
    for (_, high), (low, _) in zip(out, out[1:]):
        if low <= high:
            raise ScanPlanError("scan_spec", f"{where} [scan] segments_khz : segments qui se chevauchent")
    return ScanSpec(tuple(out))


@lru_cache(maxsize=None)
def spec_for(model: int) -> ScanSpec:
    path = FOLDER / "models" / f"{int(model)}.toml"
    if not path.is_file():
        return ScanSpec()
    return parse_spec(path.read_text(encoding="utf-8"), path.name)


def scan_range(freq_hz: int, spec: ScanSpec, ranges: tuple[Range, ...] = USAGE_RANGES) -> Range:
    """Plage du scan pour un poste sur `freq_hz`. ScanPlanError « scan_range » si F n'est dans aucune plage d'usage ou
    si le poste a des segments et que F n'en fait partie d'aucun."""
    inside = [r for r in ranges if r.contains(freq_hz)]
    if not inside:
        raise ScanPlanError("scan_range", f"{freq_hz / 1e6:.4f} MHz n'est dans aucune plage de scan")
    best = min(inside, key=lambda r: r.width)
    if not spec.segments:
        return best
    seg = next((s for s in spec.segments if s[0] <= freq_hz <= s[1]), None)
    if seg is None:
        raise ScanPlanError("scan_range", f"{freq_hz / 1e6:.4f} MHz hors des segments connus du poste")
    return Range(best.name, best.kind, max(best.low_hz, seg[0]), min(best.high_hz, seg[1]))


def excluded(hz: int) -> bool:
    return any(abs(hz - c * 1000) <= w * 1000 for c, w in EXCLUDED_KHZ)


def default_step(rng: Range) -> int:
    return 5_000 if rng.kind == "cb" else 1_000


def range_channels(rng: Range, freq_hz: int, step_hz: int) -> list[int]:
    """Canaux de la plage, alignés sur le pas, du premier au-dessus de F jusqu'en haut puis du bas jusqu'à F (F en
    dernier). Fréquences exclues retirées."""
    if isinstance(step_hz, bool) or not isinstance(step_hz, int) or not MIN_STEP_HZ <= step_hz <= MAX_STEP_HZ:
        raise ScanPlanError("scan_step", f"pas de {MIN_STEP_HZ} à {MAX_STEP_HZ} Hz")
    first = -(-rng.low_hz // step_hz) * step_hz
    grid = list(range(first, rng.high_hz + 1, step_hz))
    if len(grid) > MAX_CHANNELS:
        raise ScanPlanError("scan_too_many", f"{len(grid)} canaux : pas plus grand nécessaire ({MAX_CHANNELS} au plus)")
    above = [f for f in grid if f > freq_hz]
    below = [f for f in grid if f <= freq_hz]
    return [f for f in above + below if not excluded(f) and voice_ok(rng, f)]       # portions de phonie seulement


def memory_channels(memories: list[dict], rng: Range, favorites_only: bool) -> list[dict]:
    """Mémoires de la plage (favorites seulement si demandé), rangées par mode puis fréquence (moins de changements
    de mode)."""
    picked = [m for m in memories if rng.contains(int(m["hz"])) and (m.get("favorite") or not favorites_only)]
    return sorted(picked, key=lambda m: (m["mode"], int(m["hz"])))


def usual_mode(rng: Range, freq_hz: int) -> str | None:
    """Mode habituel de la phonie sur une bande amateur (LSB sous 10 MHz sauf 60 m, USB au-dessus) ; None ailleurs."""
    if rng.kind != "amateur":
        return None
    return "USB" if freq_hz >= SIDEBAND_SPLIT_HZ or rng.name in USB_EXCEPTIONS else "LSB"


MAX_WINDOW_HZ = 500_000          # acquisition : fenêtre fixe de 500 kHz au plus (~1 kHz par point du poste)


def scan_windows(rng: Range, max_width: int = MAX_WINDOW_HZ) -> list[tuple[int, int]]:
    """Fenêtres d'acquisition du scan guidé : les portions de phonie de la plage, chacune découpée en fenêtres de
    `max_width` au plus (40 m : 7053-7200 ; 10 m : 28320-29200 en 2 fenêtres et 29520-29697)."""
    out = []
    for low, high in phone_parts(rng):
        out += sub_windows(Range(rng.name, rng.kind, low, high), max_width)
    return out


def sub_windows(rng: Range, max_width: int = MAX_WINDOW_HZ) -> list[tuple[int, int]]:
    """Fenêtres d'acquisition de même largeur couvrant la plage (CB : 2 fenêtres, 40 m : une seule)."""
    low = -(-rng.low_hz // 1000) * 1000              # bornes au kHz : le poste les arrondit (14 349 999 -> 14 349 000)
    high = rng.high_hz // 1000 * 1000
    width = high - low
    n = max(1, -(-width // max_width))
    step = width / n
    return [(int(round((low + i * step) / 1000)) * 1000, int(round((low + (i + 1) * step) / 1000)) * 1000)
            for i in range(n)]


def channelized(rng: Range) -> bool:
    """Plage à canaux (CB) : stations sur des multiples du pas, quel que soit le mode."""
    return rng.kind == "cb"


def sideband_warning(rng: Range, freq_hz: int, mode: str | None) -> str | None:
    """Bande latérale d'usage attendue (« LSB » / « USB ») si le mode BLU du poste n'est pas celle-là, sinon None.
    Seulement sur une bande amateur ; le scan garde le mode du poste (simple avertissement)."""
    if rng.kind != "amateur" or mode not in ("USB", "LSB"):
        return None
    usual = "USB" if freq_hz >= SIDEBAND_SPLIT_HZ or rng.name in USB_EXCEPTIONS else "LSB"
    return usual if mode != usual else None
