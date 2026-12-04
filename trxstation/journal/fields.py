# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Champs d'un QSO envoyés par un client : liste FERMÉE, chaque valeur revérifiée (contrat § 3).

Un champ inconnu, une valeur du mauvais type ou trop longue = refus `journal_field` avec le nom du champ ; rien
n'est enregistré à moitié.
"""
from __future__ import annotations

import re

from . import geo, model

MIN_HZ, MAX_HZ = 100_000, 10_000_000_000
MIN_MS, MAX_MS = 946_684_800_000, 4_102_444_800_000        # 2000-01-01 .. 2100-01-01
TEXT_MAX, LONG_MAX = 100, 2000
APP_MAX = 20

TEXT = ("station_callsign", "operator", "my_rig", "my_antenna", "name", "qth", "rig", "qsl_via", "sig", "sig_info",
        "pota_ref", "sota_ref", "iota", "wwff_ref")
LONG = ("comment", "notes")
LOCATORS = ("gridsquare", "my_gridsquare")
QSL = ("qsl_sent", "qsl_rcvd")                       # Y, N, R, Q, I (énumération ADIF)
POWERS = ("tx_pwr_w", "rx_pwr_w")
TIMES = ("time_on_ms", "time_off_ms")
FREQS = ("freq_hz", "freq_rx_hz")
ALL = frozenset(TEXT + LONG + LOCATORS + QSL + POWERS + TIMES + FREQS
                + ("call", "mode", "submode", "rst_sent", "rst_rcvd", "app"))

_MODE = re.compile(r"^[A-Z0-9]{1,16}$")
_RST = re.compile(r"^[+-]?[0-9A-Za-z]{1,6}$")
_APP_KEY = re.compile(r"^(AMP_W|AMP|ANTENNA|ANTENNA_HEIGHT_M|F_[A-Z0-9_]{1,24})$")


class FieldError(ValueError):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


def _text(name: str, v, limit: int) -> str | None:
    if v is None:
        return None
    if not isinstance(v, str) or len(v) > limit or any(ord(c) < 32 and c not in "\n\t" for c in v):
        raise FieldError(name, f"{name} : texte de {limit} caractères au plus")
    v = v.strip()
    return v or None


def _int(name: str, v, lo: int, hi: int) -> int | None:
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise FieldError(name, f"{name} : entier entre {lo} et {hi}")
    return v


def clean(fields: dict, activity: str) -> dict:
    """Champs validés (None = effacer le champ). FieldError au premier défaut."""
    if not isinstance(fields, dict):
        raise FieldError("fields", "fields : objet attendu")
    unknown = set(fields) - ALL
    if unknown:
        raise FieldError(sorted(unknown)[0], f"champ inconnu : {sorted(unknown)[0]}")
    out: dict = {}
    for k, v in fields.items():
        if k == "call":
            if v in (None, ""):
                out[k] = None
                continue
            call = model.normalize_call(v, activity) if isinstance(v, str) else None
            if call is None:
                raise FieldError(k, "indicatif refusé (caractères ou longueur)")
            out[k] = call
        elif k in TEXT:
            out[k] = _text(k, v, TEXT_MAX)
        elif k in LONG:
            out[k] = _text(k, v, LONG_MAX)
        elif k in LOCATORS:
            t = _text(k, v, 8)
            if t is not None and not geo.valid_locator(t):
                raise FieldError(k, f"{k} : locator Maidenhead (AA00, AA00aa)")
            out[k] = geo.normalize_locator(t) if t else None
        elif k in QSL:
            if v not in (None, "Y", "N", "R", "Q", "I"):
                raise FieldError(k, f"{k} : Y, N, R, Q ou I")
            out[k] = v
        elif k in POWERS:
            if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 100_000):
                raise FieldError(k, f"{k} : puissance en W (0 à 100 000)")
            out[k] = v
        elif k in TIMES:
            out[k] = _int(k, v, MIN_MS, MAX_MS)
        elif k in FREQS:
            out[k] = _int(k, v, MIN_HZ, MAX_HZ)
        elif k in ("mode", "submode"):
            if v is not None and (not isinstance(v, str) or not _MODE.match(v)):
                raise FieldError(k, f"{k} : mode ADIF en majuscules")
            out[k] = v
        elif k in ("rst_sent", "rst_rcvd"):
            if v is not None and (not isinstance(v, str) or not _RST.match(v)):
                raise FieldError(k, f"{k} : report (59, 599, -12…)")
            out[k] = v
        elif k == "app":
            if not isinstance(v, dict) or len(v) > APP_MAX:
                raise FieldError(k, f"app : objet de {APP_MAX} champs au plus")
            app = {}
            for ak, av in v.items():
                if not isinstance(ak, str) or not _APP_KEY.match(ak):
                    raise FieldError(k, f"app : nom de champ refusé ({ak})")
                app[ak] = _text(f"app.{ak}", av, TEXT_MAX)
            out[k] = {a: b for a, b in app.items() if b is not None}
    if out.get("mode") is None and "mode" in fields:
        raise FieldError("mode", "mode : obligatoire")
    if "freq_hz" in fields and out.get("freq_hz") is None:
        raise FieldError("freq_hz", "freq_hz : obligatoire")
    if "time_on_ms" in fields and out.get("time_on_ms") is None:
        raise FieldError("time_on_ms", "time_on_ms : obligatoire")
    return out
