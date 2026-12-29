# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Lecture d'un message FT8 décodé (docs/ft8-cahier-des-charges.md § 5, lot W1b) : indicatifs, locator, appel
général, « pour moi », distance, azimut et pays.

Messages standards de la V1 : « CQ [modificateur] INDICATIF [LOCATOR] » et « DESTINATAIRE ÉMETTEUR [LOCATOR |
report | R-report | RRR | RR73 | 73] » ; un indicatif dont le décodeur n'a que le hachage s'écrit « <...> » ou
« <F4XYZ> ». Un texte libre (13 caractères au plus) n'a ni indicatif ni locator. Rien ici ne parle au poste.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..journal import geo

_CALL = re.compile(r"^<?([A-Z0-9]{1,3}/)?([0-9]?[A-Z]{1,2}[0-9]{1,4}[A-Z]{1,4})(/[A-Z0-9]{1,4})?>?$")
_HASHED = re.compile(r"^<[^>]*>$")
_GRID4 = re.compile(r"^[A-R]{2}[0-9]{2}$")
_REPORT = re.compile(r"^R?[+-][0-9]{2}$")
_CQ_MODIFIER = re.compile(r"^([A-Z]{1,4}|[0-9]{3})$")     # CQ DX, CQ POTA, CQ NA, CQ 290…
ENDINGS = ("RRR", "RR73", "73")


@dataclass(frozen=True)
class Parsed:
    calls: tuple[str, ...]          # indicatifs lisibles, dans l'ordre du message (destinataire puis émetteur)
    sender: str                     # émetteur ("" : inconnu ou haché)
    to: str                         # destinataire ("" pour un CQ)
    grid: str                       # locator à 4 caractères envoyé par l'émetteur ("" sinon)
    cq: str | None                  # None : pas un appel général ; "" : CQ ; sinon son modificateur (DX, POTA…)
    report: str                     # "-12", "R+05", "RR73"… ("" sinon)


def _is_call(token: str) -> bool:
    if _HASHED.match(token):
        return True
    if token in ENDINGS or _GRID4.match(token) or _REPORT.match(token):
        return False
    return bool(_CALL.match(token))


def _clean_call(token: str) -> str:
    """« <F4XYZ> » -> « F4XYZ » ; « <...> » -> "" (indicatif inconnu)."""
    t = token.strip("<>")
    return "" if not t or t == "..." else t


def parse(message: str) -> Parsed:
    words = str(message or "").upper().split()
    if not words:
        return Parsed((), "", "", "", None, "")
    if words[0] == "CQ":
        rest = words[1:]
        modifier = ""
        if len(rest) >= 2 and _CQ_MODIFIER.match(rest[0]) and _is_call(rest[1]) and not _is_call(rest[0]):
            modifier, rest = rest[0], rest[1:]
        if not rest or not _is_call(rest[0]):
            return Parsed((), "", "", "", None, "")
        sender = _clean_call(rest[0])
        grid = rest[1] if len(rest) >= 2 and _GRID4.match(rest[1]) else ""
        return Parsed((sender,) if sender else (), sender, "", grid, modifier, "")
    if len(words) == 4 and words[2] == "R" and _GRID4.match(words[3]):
        words = words[:2] + [words[3]]                     # « A B R JN18 » : locator avec accusé de réception
    if len(words) >= 2 and _is_call(words[0]) and _is_call(words[1]) and len(words) <= 3:
        to, sender = _clean_call(words[0]), _clean_call(words[1])
        grid = report = ""
        if len(words) == 3:
            last = words[2]
            if last in ENDINGS or _REPORT.match(last):
                report = last
            elif _GRID4.match(last):
                grid = last
        calls = tuple(c for c in (to, sender) if c)
        return Parsed(calls, sender, to, grid, None, report)
    return Parsed((), "", "", "", None, "")                # texte libre, télémétrie…


def base_call(call: str) -> str:
    """« F/EA3ABC/P » -> « EA3ABC » : la partie la plus longue qui ressemble à un indicatif (pour « pour moi »)."""
    m = _CALL.match(call.upper())
    return m.group(2) if m else call.upper()


class Enricher:
    """Ajoute à chaque message décodé ce que la station sait : `[journal] callsign` et `locator`, cty.dat."""

    def __init__(self, callsign: str = "", locator: str = "", cty=None, worked=None):
        self.callsign = base_call(callsign.strip()) if callsign.strip() else ""
        self.locator = geo.normalize_locator(locator)
        self.cty = cty
        self.worked = worked                    # ft8.worked.Worked : « Nouveaux » d'après le journal (lot W3c)
        self.freq_hz: int | None = None         # fréquence du créneau décodé (activité du journal)

    def refresh(self, freq_hz: int | None) -> None:
        """Relit le journal s'il a changé (hors du chemin du décodage : dans un fil, après l'envoi du créneau)."""
        if self.worked is not None:
            self.worked.refresh(freq_hz)

    def _country(self, call: str) -> str | None:
        if not call or self.cty is None:
            return None
        try:
            match = self.cty.lookup(call)
        except Exception:                                  # noqa: BLE001 : un pays inconnu n'empêche rien
            return None
        return match.entity.name if match is not None else None

    def item(self, message: str, *, db, dt: float, hz: float, decoder: str, pass_no: int) -> dict:
        p = parse(message)
        to_me = bool(self.callsign) and any(base_call(c) == self.callsign for c in p.calls if c != p.sender) \
            if p.cq is None else False
        km = az = None
        if p.grid and self.locator:
            km, az = geo.distance_km(self.locator, p.grid), geo.azimuth_deg(self.locator, p.grid)
        return {"db": None if db is None else int(round(db)), "dt": round(float(dt), 1), "hz": int(round(hz)),
                "msg": message, "calls": list(p.calls), "from": p.sender, "to": p.to, "grid": p.grid,
                "cq": p.cq, "report": p.report, "to_me": to_me, "country": self._country(p.sender),
                "km": km, "az": az, "new": self._new(p.sender), "decoder": decoder, "pass": pass_no}

    def _new(self, sender: str):
        if self.worked is None or not sender:
            return None
        try:
            return self.worked.new(sender, self._country(sender), self.freq_hz, self.callsign)
        except Exception:                                  # noqa: BLE001 : « Nouveaux » n'empêche jamais un décodage
            return None
