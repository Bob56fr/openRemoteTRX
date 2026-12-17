# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Gabarits de l'analyse du signal (docs/analyseur-signal-cahier-des-charges.md § 10.4, lot AN3).

Fichiers de DONNÉES dans `trxstation/sdr/gabarits/*.toml`, source citée dans chacun (aucune valeur inventée) ; un fichier
incohérent est REFUSÉ (MaskError), jamais lu à moitié. Trois types :
- « rf » : paliers d'atténuation en fonction de l'écart au centre de l'émission, en % de B = max(B_N, B_L) ;
- « largeur » : largeur occupée à 99 % au plus, par mode ;
- « audio » : bande de la voix démodulée (bas, haut, seuil des coupures).
Largeur nécessaire B_N par mode (Règlement des radiocommunications, appendice 1 : J3E B_N = M, A3E B_N = 2M,
F3E B_N = 2M + 2DK avec K = 1) : M = 3 000 Hz et D = 2 500 Hz par défaut (désignations usuelles 3K00J3E, 6K00A3E,
11K0F3E) ; CW : 100 Hz (A1A, B_N = BK, 20 bauds, K = 5).
"""
from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

FOLDER = Path(__file__).with_name("gabarits")
LANGS = ("fr", "en", "de", "es", "pt")
MODES = ("USB", "LSB", "AM", "NFM", "CW")
AUDIO_M_HZ, FM_DEV_HZ, CW_BN_HZ = 3000.0, 2500.0, 100.0


class MaskError(ValueError):
    """Fichier de gabarit incohérent (refusé en entier)."""


def necessary_bw(mode: str) -> float:
    """Largeur nécessaire B_N (Hz) du mode (RR appendice 1)."""
    if mode in ("USB", "LSB"):
        return AUDIO_M_HZ
    if mode == "AM":
        return 2 * AUDIO_M_HZ
    if mode == "NFM":
        return 2 * AUDIO_M_HZ + 2 * FM_DEV_HZ
    return CW_BN_HZ


@dataclass(frozen=True)
class Step:
    start_pct: float
    end_pct: float
    att_db: float
    rbw_hz: float
    plus_10logp: bool = False
    cap_db: float | None = None

    def attenuation(self, power_w: float | None) -> float:
        if not self.plus_10logp:
            return self.att_db
        att = self.att_db + 10 * math.log10(max(1.0, power_w or 1.0))
        return min(att, self.cap_db) if self.cap_db is not None else att


@dataclass(frozen=True)
class Band:
    f_max_hz: float
    b_l_hz: float
    reference: str            # « pep » ou « moyenne »
    steps: tuple[Step, ...]


@dataclass(frozen=True)
class Mask:
    id: str
    type: str
    source: str
    names: dict
    bands: tuple[Band, ...] = ()
    widths: dict = field(default_factory=dict)     # « largeur » : mode -> Hz
    modes: tuple[str, ...] = ()                    # « audio »
    low_hz: float = 0.0
    high_hz: float = 0.0
    threshold_db: float = 0.0

    def band_for(self, freq_hz: float) -> Band | None:
        for b in self.bands:
            if freq_hz <= b.f_max_hz:
                return b
        return None

    def name(self, lang: str = "fr") -> str:
        return self.names.get(lang) or self.names["fr" if lang == "fr" else "en"]   # langue inconnue : anglais ; pt à l'étape 580


def _num(v, what: str, lo: float = 0.0, hi: float = 1e12) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise MaskError(f"{what} : nombre attendu entre {lo} et {hi}")
    return float(v)


def parse(data: dict, origin: str = "?") -> Mask:
    try:
        mid, kind, source, names = data["id"], data["type"], data["source"], data["nom"]
    except KeyError as exc:
        raise MaskError(f"{origin} : champ {exc} manquant") from None
    if not isinstance(mid, str) or not mid.replace("_", "").isalnum():
        raise MaskError(f"{origin} : identifiant invalide")
    if not isinstance(source, str) or len(source) < 10:
        raise MaskError(f"{origin} : source absente (aucune valeur sans source)")
    if not isinstance(names, dict) or any(not isinstance(names.get(k), str) or not names[k] for k in LANGS):
        raise MaskError(f"{origin} : nom dans les {len(LANGS)} langues attendu")
    if kind == "rf":
        bands = []
        raw = data.get("bandes")
        if not isinstance(raw, list) or not raw:
            raise MaskError(f"{origin} : bandes absentes")
        last = 0.0
        for b in raw:
            fmax = _num(b.get("f_max_hz"), f"{origin} f_max_hz", 1.0, 1e12)
            if fmax <= last:
                raise MaskError(f"{origin} : bandes dans l'ordre croissant attendues")
            last = fmax
            ref = b.get("reference")
            if ref not in ("pep", "moyenne"):
                raise MaskError(f"{origin} : référence pep ou moyenne attendue")
            steps_raw = b.get("paliers")
            if not isinstance(steps_raw, list) or not steps_raw:
                raise MaskError(f"{origin} : paliers absents")
            plus = b.get("plus_10logp", [False] * len(steps_raw))
            caps = b.get("plafond_db", [None] * len(steps_raw))
            if len(plus) != len(steps_raw) or len(caps) != len(steps_raw):
                raise MaskError(f"{origin} : plus_10logp / plafond_db : un par palier")
            steps, prev_end = [], None
            for i, s in enumerate(steps_raw):
                if not isinstance(s, list) or len(s) != 4:
                    raise MaskError(f"{origin} : palier [début, fin, dB, RBW] attendu")
                a = _num(s[0], "début", 0, 1000)
                e = _num(s[1], "fin", 0, 1000)
                if e <= a or (prev_end is not None and abs(a - prev_end) > 1e-9):
                    raise MaskError(f"{origin} : paliers contigus et croissants attendus")
                prev_end = e
                steps.append(Step(a, e, _num(s[2], "atténuation", 0, 200), _num(s[3], "RBW", 1, 1e6), bool(plus[i]),
                                  None if caps[i] is None else _num(caps[i], "plafond", 0, 200)))
            bands.append(Band(fmax, _num(b.get("b_l_hz"), "b_l_hz", 1, 1e9), ref, tuple(steps)))
        return Mask(mid, kind, source, dict(names), bands=tuple(bands))
    if kind == "largeur":
        w = data.get("largeur_hz")
        if not isinstance(w, dict) or not w or any(m not in MODES for m in w):
            raise MaskError(f"{origin} : largeur_hz par mode ({', '.join(MODES)}) attendue")
        return Mask(mid, kind, source, dict(names), widths={m: _num(v, m, 100, 1e6) for m, v in w.items()})
    if kind == "audio":
        modes = data.get("modes")
        if not isinstance(modes, list) or not modes or any(m not in MODES for m in modes):
            raise MaskError(f"{origin} : modes attendus")
        lo, hi = _num(data.get("bas_hz"), "bas_hz", 0, 24000), _num(data.get("haut_hz"), "haut_hz", 0, 24000)
        if hi <= lo:
            raise MaskError(f"{origin} : haut_hz > bas_hz attendu")
        return Mask(mid, kind, source, dict(names), modes=tuple(modes), low_hz=lo, high_hz=hi,
                    threshold_db=_num(data.get("seuil_db"), "seuil_db", 1, 80))
    raise MaskError(f"{origin} : type rf, largeur ou audio attendu")


def load_all(folder: Path = FOLDER) -> dict[str, Mask]:
    """Tous les gabarits du dossier ; un fichier refusé fait échouer le chargement (données du dépôt : test)."""
    out: dict[str, Mask] = {}
    for path in sorted(Path(folder).glob("*.toml")):
        with open(path, "rb") as fh:
            m = parse(tomllib.load(fh), path.name)
        if m.id in out or m.id != path.stem:
            raise MaskError(f"{path.name} : identifiant en double ou différent du nom du fichier")
        out[m.id] = m
    return out
