# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Rampe de l'étalonnage numérique (cahier § 5.3, reprise de l'essai E4 de l'Autotest) : calcul SEUL, sans poste.

Une tonalité de 1 500 Hz monte par paliers de 1 dB de -30 à -1 dBFS (0,5 s par palier) ; à chaque palier, la
puissance mesurée (Po, Hamlib RFPOWER_METER, 0 à 1) et l'ALC (0 à 1) sont lues. Le COUDE est le premier palier où :
- l'ALC quitte son niveau de départ (montée de `ALC_RISE` au moins), OU
- la Po cesse de croître comme le son (en zone linéaire, +1 dB de son = Po × 1,26 ; arrêt = moins de × `GROWTH_MIN`).
Niveau retenu = coude - 3 dB (QN4), jamais au-dessus de -1 dBFS.

Fail-safe : une mesure illisible, une Po qui retombe, aucune puissance, aucun coude = pas d'étalonnage enregistré.
Seuils à ajuster après l'essai réel sur charge fictive (comme ceux du réglage SELCALL).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

TONE_HZ = 1500.0                         # milieu de la bande FT8 (cahier § 5.3)
STEPS_DBFS = tuple(float(v) for v in range(-30, 0))     # -30, -29, ..., -1
DWELL_S = 0.5                            # par palier
READ_AT = 0.6                            # lecture de Po et ALC à 60 % du palier (la tonalité continue pendant ce temps)
ALC_RISE = 0.1                           # l'ALC décolle de son niveau de départ
GROWTH_MIN = 1.10                        # Po × 1,10 au moins par dB tant que la zone est linéaire
PO_FLOOR = 0.05                          # en dessous, la Po est trop faible pour juger sa croissance (bruit du mesureur)
PO_MIN = 0.02                            # Po la plus forte en dessous : aucune puissance (DATA MOD, USB MOD à 0…)
PO_DROP = 0.7                            # Po qui retombe sous 70 % du palier d'avant : mesure incohérente
MARGIN_DB = 3.0                          # QN4
LEVEL_MAX = -1.0
ADVICE_RANGE = (-24.0, -6.0)             # coude hors de cette plage : avis sur le niveau du poste (QN1)
POWER_PCT = 50                           # QN2 : puissance pendant l'étalonnage
SETTLE_S = 0.4                           # après la prise du PTT, avant le premier palier (poste stabilisé)
FIRST_RETRIES = 1                        # premier palier douteux refait UNE fois (pointe au passage en émission)


@dataclass(frozen=True)
class Sample:
    dbfs: float
    po: float | None
    alc: float | None


@dataclass(frozen=True)
class Outcome:
    """`ok` : étalonnage à enregistrer ; sinon `reason` dit pourquoi (code des textes des clients)."""
    ok: bool
    reason: str                          # "" si ok ; cal_unreadable, cal_no_power, cal_incoherent, cal_no_knee, cal_too_strong
    knee_dbfs: float | None = None
    level_dbfs: float | None = None
    po_knee: float | None = None
    advice: str = ""                     # "" ; mod_level_high (coude trop tôt) ; mod_level_low (coude trop tard ou absent)

    def to_dict(self) -> dict:
        return asdict(self)


def duration_s(steps=STEPS_DBFS, dwell: float = DWELL_S) -> float:
    return len(steps) * dwell


def _alc_rose(samples: list[Sample], i: int) -> bool:
    base = samples[0].alc
    alc = samples[i].alc
    return base is not None and alc is not None and alc - base >= ALC_RISE


def _growth_stopped(samples: list[Sample], i: int) -> bool:
    if i == 0:
        return False
    prev, cur = samples[i - 1].po, samples[i].po
    if prev is None or cur is None or prev < PO_FLOOR:
        return False
    step = samples[i].dbfs - samples[i - 1].dbfs
    return cur < prev * (GROWTH_MIN ** step)


def problem(samples: list[Sample]) -> str:
    """Défaut qui arrête la rampe tout de suite : "" si aucun."""
    if not samples:
        return ""
    last = samples[-1]
    if last.po is None:
        return "cal_unreadable"
    if samples[0].alc is not None and last.alc is None:
        return "cal_unreadable"          # l'ALC se lisait, elle ne se lit plus
    if len(samples) >= 2:
        prev = samples[-2].po
        if prev is not None and prev >= PO_FLOOR and last.po < prev * PO_DROP:
            return "cal_incoherent"
    return ""


def knee_index(samples: list[Sample]) -> int | None:
    for i in range(len(samples)):
        if _alc_rose(samples, i) or _growth_stopped(samples, i):
            return i
    return None


def first_suspect(sample: Sample) -> bool:
    """Premier palier (-30 dBFS) qui mesure déjà de l'ALC ou une puissance nette : pointe au passage en émission
    (relevé du 2026-12-28, IC-7300MK2 : Po 0,107 et ALC 0,575 à 0,3 s, 0 et 0 dix secondes plus tard). Refait une
    fois avant de conclure « trop fort » ; un poste vraiment trop fort le redonne et l'étalonnage échoue."""
    return (sample.alc is not None and sample.alc >= ALC_RISE) or (sample.po is not None and sample.po >= PO_FLOOR)


def stop_here(samples: list[Sample]) -> bool:
    """La rampe s'arrête : coude trouvé, ALC déjà active au premier palier, ou défaut (moins d'émission)."""
    first = samples[0].alc if samples else None
    return (bool(problem(samples)) or knee_index(samples) is not None
            or (first is not None and first >= ALC_RISE))


def decide(samples: list[Sample], steps=STEPS_DBFS) -> Outcome:
    if not samples:
        return Outcome(False, "cal_unreadable")
    why = problem(samples)
    if why:
        return Outcome(False, why)
    if max(s.po or 0.0 for s in samples) < PO_MIN:
        return Outcome(False, "cal_no_power", advice="mod_level_low")
    if samples[0].alc is not None and samples[0].alc >= ALC_RISE:
        return Outcome(False, "cal_too_strong", knee_dbfs=samples[0].dbfs, advice="mod_level_high")   # ALC dès -30 dBFS
    k = knee_index(samples)
    if k is None:
        if samples[-1].dbfs < steps[-1]:
            return Outcome(False, "cal_unreadable")      # rampe interrompue sans coude
        return Outcome(False, "cal_no_knee", advice="mod_level_low")
    if k == 0:
        return Outcome(False, "cal_too_strong", knee_dbfs=samples[0].dbfs, advice="mod_level_high")
    knee = samples[k].dbfs
    level = min(LEVEL_MAX, knee - MARGIN_DB)
    advice = "mod_level_high" if knee < ADVICE_RANGE[0] else "mod_level_low" if knee > ADVICE_RANGE[1] else ""
    return Outcome(True, "", knee, level, samples[k].po, advice)
