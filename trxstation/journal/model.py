# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Modèle d'un QSO : activité (RA / CB), bande et mode ADIF, indicatif, report par défaut, doublons.

Règles du contrat docs/protocole-journal.md § 3 ; mêmes résultats attendus de l'application et de la page
(tests/protocol/journal_vectors.json).
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from ..cluster import bandplan

ACTIVITIES = ("ra", "cb")

# Bandes ADIF 3.1 (énumération Band, MHz bornes comprises). Le 11 m n'y figure PAS : un QSO CB part sans BAND,
# sa bande est gardée dans APP_OPENREMOTETRX_BAND.
ADIF_BANDS: tuple[tuple[str, float, float], ...] = (
    ("2190m", 0.1357, 0.1378), ("630m", 0.472, 0.479), ("560m", 0.501, 0.504), ("160m", 1.8, 2.0),
    ("80m", 3.5, 4.0), ("60m", 5.06, 5.45), ("40m", 7.0, 7.3), ("30m", 10.1, 10.15), ("20m", 14.0, 14.35),
    ("17m", 18.068, 18.168), ("15m", 21.0, 21.45), ("12m", 24.89, 24.99), ("10m", 28.0, 29.7),
    ("8m", 40.0, 45.0), ("6m", 50.0, 54.0), ("5m", 54.000001, 69.9), ("4m", 70.0, 71.0), ("2m", 144.0, 148.0),
    ("1.25m", 222.0, 225.0), ("70cm", 420.0, 450.0), ("33cm", 902.0, 928.0), ("23cm", 1240.0, 1300.0),
)

# Bandes amateur par défaut (plan IARU Région 1 du Cluster DX, sans le 11 m) : en dehors, un QSO relève de la CB
# (cahier § 3). Réglables plus tard dans la console (lot J6).
DEFAULT_AMATEUR_KHZ: tuple[tuple[float, float], ...] = tuple(
    (lo, hi) for name, lo, hi in bandplan.BANDS if name != "11m")


def adif_band(freq_hz: int) -> str | None:
    mhz = freq_hz / 1e6
    for name, lo, hi in ADIF_BANDS:
        if lo <= mhz <= hi:
            return name
    return None


def cb_band(freq_hz: int) -> str | None:
    """Bande d'usage d'une fréquence CB (« 11m », « 45m », « 85m ») pour APP_OPENREMOTETRX_BAND ; None sinon."""
    khz = freq_hz / 1e3
    if 25615.0 <= khz <= 27995.0:
        return "11m"
    if 6200.0 <= khz <= 6800.0:
        return "45m"
    if 3200.0 <= khz <= 3500.0:
        return "85m"
    return None


def activity_of(freq_hz: int, amateur_khz: Iterable[tuple[float, float]] = DEFAULT_AMATEUR_KHZ) -> str:
    """« ra » dans une bande amateur, « cb » partout ailleurs (le module travaille en fréquence, jamais en canaux)."""
    khz = freq_hz / 1e3
    return "ra" if any(lo <= khz <= hi for lo, hi in amateur_khz) else "cb"


# Mode Hamlib du poste -> (MODE, SUBMODE) ADIF. Les modes PKT* servent à la PHONIE par l'USB sur cette station
# (Icom : seuls modulés par l'USB) : ils comptent comme la phonie correspondante, sauf mode numérique donné par
# un décodeur.
_HAMLIB = {
    "USB": ("SSB", "USB"), "LSB": ("SSB", "LSB"), "PKTUSB": ("SSB", "USB"), "PKTLSB": ("SSB", "LSB"),
    "AM": ("AM", None), "AMS": ("AM", None), "PKTAM": ("AM", None), "SAM": ("AM", None),
    "FM": ("FM", None), "WFM": ("FM", None), "PKTFM": ("FM", None), "FMN": ("FM", None),
    "CW": ("CW", None), "CWR": ("CW", None), "RTTY": ("RTTY", None), "RTTYR": ("RTTY", None),
}
# Modes donnés par un décodeur (projet des modems, cahier § 17) ou par l'opérateur.
_DIGITAL = {
    "FT8": ("FT8", None), "FT4": ("MFSK", "FT4"), "JS8": ("MFSK", "JS8"), "PSK31": ("PSK", "PSK31"),
    "PSK63": ("PSK", "PSK63"), "RTTY": ("RTTY", None), "OLIVIA": ("OLIVIA", None),
    "FREEDV": ("DIGITALVOICE", "FREEDV"),
}


def adif_mode(rig_mode: str, digital: str | None = None) -> tuple[str, str | None] | None:
    """(MODE, SUBMODE) ADIF ; `digital` (mode décodé) l'emporte sur le mode du poste ; None si inconnu."""
    if digital:
        return _DIGITAL.get(str(digital).strip().upper())
    return _HAMLIB.get(str(rig_mode or "").strip().upper())


def default_rst(mode: str) -> str | None:
    """Report par défaut selon le MODE ADIF (cahier § 7) ; None = rempli par le décodeur ou par l'opérateur (dB)."""
    if mode in ("SSB", "AM", "FM"):
        return "59"
    if mode in ("CW", "RTTY", "PSK", "OLIVIA"):
        return "599"
    return None


# --- indicatifs ---------------------------------------------------------------------------------------------

RA_MAX, CB_MAX = 20, 64
_RA_CHARS = re.compile(r"^[A-Z0-9/]+$")
_CB_CHARS = re.compile(r"^[A-Za-z0-9/\- ]+$")
# préfixe facultatif, indicatif (1 à 3 caractères, un chiffre, 0 à 4 caractères, une lettre), suffixe facultatif
_RA_SHAPE = re.compile(r"^(?:[A-Z0-9]{1,4}/)?[A-Z0-9]{1,3}[0-9][A-Z0-9]{0,4}[A-Z](?:/[A-Z0-9]{1,4})?$")
QUICK_SUFFIXES = ("/P", "/M", "/MM", "/QRP")


def normalize_call(text: str, activity: str) -> str | None:
    """Indicatif tel qu'enregistré ; None s'il est refusé (vide, trop long, caractère interdit).

    RA : majuscules, sans espace, lettres / chiffres / « / », 20 caractères au plus.
    CB : saisie libre ASCII (lettres, chiffres, « / », « - », espace), espaces regroupés, majuscules, 64 au plus
    (cahier : 25 au moins).
    """
    t = str(text or "")
    if activity == "ra":
        t = re.sub(r"\s+", "", t).upper()
        return t if 0 < len(t) <= RA_MAX and _RA_CHARS.match(t) else None
    if activity == "cb":
        t = re.sub(r"\s+", " ", t).strip().upper()
        return t if 0 < len(t) <= CB_MAX and _CB_CHARS.match(t) else None
    raise ValueError(f"activité inconnue : {activity!r}")


def ra_call_looks_valid(call: str) -> bool:
    """Forme d'un indicatif radioamateur (analyse de l'indicatif, coupée par « Indicatif spécial »)."""
    return bool(_RA_SHAPE.match(call or ""))


def base_call(call: str, activity: str) -> str:
    """Indicatif sans préfixe ni suffixe portable (F/EA8XYZ/P -> EA8XYZ) : regroupe l'historique d'un correspondant.

    CB : l'identifiant entier, sans espace (« 14 AT 123 » et « 14AT123 » sont le même correspondant).
    """
    if activity == "cb":
        return call.replace(" ", "")
    parts = [p for p in call.split("/") if p]
    with_digit = [p for p in parts if any(c.isdigit() for c in p) and any(c.isalpha() for c in p)]
    pool = with_digit or parts or [call]
    return max(pool, key=len)


# --- doublons -----------------------------------------------------------------------------------------------

DUP_WINDOW_S = 300
DUP_FREQ_HZ = 10_000


def same_qso(a: Mapping, b: Mapping, window_s: int = DUP_WINDOW_S) -> bool:
    """Même indicatif (de base), même bande (ou fréquences à 10 kHz près hors bande ADIF), même MODE ADIF, heures
    de début à `window_s` près : doublon écarté avant tout envoi (cahier § 9)."""
    act_a, act_b = a.get("activity", "ra"), b.get("activity", "ra")
    if act_a != act_b or base_call(a["call"], act_a) != base_call(b["call"], act_b):
        return False
    if a.get("mode") != b.get("mode"):
        return False
    if abs(int(a["time_on_ms"]) - int(b["time_on_ms"])) > window_s * 1000:
        return False
    ba, bb = adif_band(int(a["freq_hz"])), adif_band(int(b["freq_hz"]))
    if ba or bb:
        return ba == bb
    return abs(int(a["freq_hz"]) - int(b["freq_hz"])) <= DUP_FREQ_HZ
