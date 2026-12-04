# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Annuaires d'indicatifs du journal (lot J4, cahier § 8) : HamQTH et QRZ.com (XML), interrogés PAR LA STATION.

Les identifiants viennent de `journal.key` (keyfile.py), jamais d'un client ; aucune fiche ne quitte la station
autrement que vers les opérateurs connectés (pas d'export, pas de rapport : conditions des annuaires et RGPD). On ne
garde que les champs utiles au QSO (ni adresse postale, ni courriel, ni coordonnées précises).

Erreurs : `LookupFailed(kind)` avec kind = "auth" (identifiants refusés, abonnement), "network" (injoignable, délai),
"format" (réponse illisible). Un indicatif absent de l'annuaire n'est pas une erreur : `fetch` rend None.
"""
from __future__ import annotations

import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable

AGENT = "openRemoteTRX"
TIMEOUT_S = 6.0
MAX_BYTES = 65_536
SOURCES = ("hamqth", "qrz")
NAMES = {"hamqth": "HamQTH", "qrz": "QRZ.com"}
# Champs d'une fiche (tous en texte) ; l'ordre est celui de l'affichage
FIELDS = ("name", "qth", "gridsquare", "state", "country", "dxcc", "cqz", "ituz", "utc_offset", "qsl_via", "lotw",
          "eqsl")
MAX_FIELD = 100

Opener = Callable[..., object]


class LookupFailed(Exception):
    def __init__(self, kind: str, message: str = "") -> None:
        super().__init__(message or kind)
        self.kind = kind


def _get(opener: Opener, url: str, params: dict[str, str]) -> ET.Element:
    full = url + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(full, headers={"User-Agent": AGENT})
    try:
        with opener(req, timeout=TIMEOUT_S) as resp:
            data = resp.read(MAX_BYTES + 1)
    except OSError as exc:                        # URLError, délai, refus : jamais l'adresse (elle contient le mot de passe)
        raise LookupFailed("network", type(exc).__name__) from None
    if len(data) > MAX_BYTES:
        raise LookupFailed("format", "réponse trop longue")
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        raise LookupFailed("format", "XML illisible") from None
    for el in root.iter():                        # espaces de noms retirés : <{ns}search> -> <search>
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    return root


def _text(el: ET.Element | None, name: str) -> str:
    if el is None:
        return ""
    child = el.find(name)
    return " ".join((child.text or "").split())[:MAX_FIELD] if child is not None and child.text else ""


def _clean(card: dict[str, str]) -> dict[str, str]:
    return {k: v for k in FIELDS if (v := card.get(k, "")) not in ("", None)}


def _yes(value: str, yes: tuple[str, ...]) -> str:
    v = value.strip().upper()
    return "Y" if v in yes else ("N" if v in ("N", "0", "NO") else "")


class HamQth:
    """https://www.hamqth.com/developers.php : session (1 h) puis recherche ; compte gratuit."""
    name = "hamqth"
    URL = "https://www.hamqth.com/xml.php"

    def __init__(self, user: str, password: str, opener: Opener = urllib.request.urlopen) -> None:
        self.user, self.password, self.opener = user, password, opener
        self.session = ""

    def login(self) -> None:
        root = _get(self.opener, self.URL, {"u": self.user, "p": self.password})
        s = root.find("session")
        sid = _text(s, "session_id")
        if not sid:
            raise LookupFailed("auth", _text(s, "error") or "session refusée")
        self.session = sid

    def fetch(self, call: str) -> dict[str, str] | None:
        for attempt in (0, 1):
            if not self.session:
                self.login()
            root = _get(self.opener, self.URL, {"id": self.session, "callsign": call, "prg": AGENT})
            err = _text(root.find("session"), "error")
            if err:
                if "not found" in err.lower():
                    return None
                if "session" in err.lower() and attempt == 0:      # session expirée : une nouvelle, une fois
                    self.session = ""
                    continue
                raise LookupFailed("auth" if "session" in err.lower() else "format", err)
            s = root.find("search")
            if s is None:
                raise LookupFailed("format", "réponse sans fiche")
            qsl = _text(s, "qsl_via")
            return _clean({
                "name": _text(s, "adr_name") or _text(s, "nick"),
                "qth": _text(s, "qth") or _text(s, "adr_city"),
                "gridsquare": _text(s, "grid"),
                "state": _text(s, "us_state"),
                "country": _text(s, "country"),
                "dxcc": _text(s, "adif"),
                "cqz": _text(s, "cq"),
                "ituz": _text(s, "itu"),
                "utc_offset": _text(s, "utc_offset"),
                "qsl_via": qsl,
                "lotw": _yes(_text(s, "lotw"), ("Y",)),
                "eqsl": _yes(_text(s, "eqsl"), ("Y",)),
            })
        raise LookupFailed("auth", "session refusée")


class Qrz:
    """https://www.qrz.com/XML/current_spec.html : clé de session puis recherche ; fiche complète avec abonnement XML."""
    name = "qrz"
    URL = "https://xmldata.qrz.com/xml/current/"

    def __init__(self, user: str, password: str, opener: Opener = urllib.request.urlopen) -> None:
        self.user, self.password, self.opener = user, password, opener
        self.key = ""

    def login(self) -> None:
        root = _get(self.opener, self.URL, {"username": self.user, "password": self.password, "agent": AGENT})
        s = root.find("Session")
        key = _text(s, "Key")
        if not key:
            raise LookupFailed("auth", _text(s, "Error") or "session refusée")
        self.key = key

    def fetch(self, call: str) -> dict[str, str] | None:
        for attempt in (0, 1):
            if not self.key:
                self.login()
            root = _get(self.opener, self.URL, {"s": self.key, "callsign": call, "agent": AGENT})
            s = root.find("Session")
            err = _text(s, "Error")
            c = root.find("Callsign")
            if c is None:
                low = err.lower()
                if "not found" in low:
                    return None
                if ("session" in low or "invalid" in low) and attempt == 0:
                    self.key = ""
                    continue
                raise LookupFailed("auth" if err else "format", err or "réponse sans fiche")
            name = " ".join(x for x in (_text(c, "fname"), _text(c, "name")) if x)
            return _clean({
                "name": name or _text(c, "nickname"),
                "qth": _text(c, "addr2"),
                "gridsquare": _text(c, "grid"),
                "state": _text(c, "state"),
                "country": _text(c, "country"),
                "dxcc": _text(c, "dxcc"),
                "cqz": _text(c, "cqzone"),
                "ituz": _text(c, "ituzone"),
                "utc_offset": _text(c, "GMTOffset"),
                "qsl_via": _text(c, "qslmgr"),
                "lotw": _yes(_text(c, "lotw"), ("1",)),
                "eqsl": _yes(_text(c, "eqsl"), ("1",)),
            })
        raise LookupFailed("auth", "session refusée")


def make(source: str, user: str, password: str, opener: Opener = urllib.request.urlopen):
    if source == "hamqth":
        return HamQth(user, password, opener)
    if source == "qrz":
        return Qrz(user, password, opener)
    raise ValueError(source)


def merge(order: list[str], cards: dict[str, dict | None]) -> tuple[dict[str, str], dict[str, str]]:
    """Fiche fusionnée : pour chaque champ, la source la plus prioritaire qui le donne (cahier § 8) ; (champs, source
    de chaque champ)."""
    fields: dict[str, str] = {}
    origin: dict[str, str] = {}
    for src in order:
        for k, v in (cards.get(src) or {}).items():
            if k in FIELDS and k not in fields and v:
                fields[k], origin[k] = v, src
    return fields, origin
