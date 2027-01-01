# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Surveillance des journaux Certificate Transparency par la station (lot R5, cahier § 3 et § 12).

Celui qui tient le DNS de `acces.rf-diy.com` (le VPS) peut faire émettre un certificat valide pour le nom d'une
station, et donc intercepter la page. Un tel certificat est forcément publié dans les journaux publics : une fois
par jour, la station demande à Cert Spotter (SSLMate, `api.certspotter.com`, sans compte) les certificats non expirés
de SON nom, jokers `*.acces.rf-diy.com` compris, et compare l'empreinte de leur clé publique (`pubkey_sha256`,
SHA-256 de la SubjectPublicKeyInfo DER, la même que le `pk` du QR code) à ses propres clés. Une clé inconnue =
alerte et tunnel FERMÉ (fail-safe), jusqu'à ce que l'opérateur ait vérifié et rouvert l'accès au menu 4.7.

Ce qui part vers Cert Spotter : le nom de la station (déjà public dans ces journaux) et l'adresse IP de la station.
Le service injoignable ne ferme rien : nouvel essai dans l'heure, alerte d'information après 3 jours sans vérification.
Aucun accès au poste ni au PTT.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

CT_API = "https://api.certspotter.com/v1/issuances"
CHECK_EVERY_S = 86400.0       # une vérification par jour (§ 12)
FIRST_CHECK_S = 120.0         # première vérification 2 min après le démarrage (certificat déjà là)
RETRY_S = 3600.0              # service injoignable ou réponse illisible : nouvel essai dans l'heure
STALE_S = 3 * 86400.0         # 3 jours sans vérification réussie : alerte d'information (ORT-4612)
TIMEOUT_S = 30.0
MAX_PAGES = 20                # un nom de station n'a que quelques certificats non expirés
WATCH_FILE = "ct.json"        # dans remote_access/ : clés connues, dernière vérification, certificats étrangers
ACCEPT_REQUEST = "remote_access-ct-accepte"   # dans le dossier d'état : posé par la console (menu 4.7)
_HEX64 = re.compile(r"[0-9a-f]{64}")

Fetch = Callable[[str], list]


def normalize_pin(pin: object) -> str:
    """« AB:CD:… » ou « abcd… » -> 64 chiffres hexadécimaux en minuscules ; vide si ce n'est pas une empreinte."""
    if not isinstance(pin, str):
        return ""
    text = pin.replace(":", "").strip().lower()
    return text if _HEX64.fullmatch(text) else ""


def pretty_pin(pin: str) -> str:
    return ":".join(pin[i:i + 2] for i in range(0, len(pin), 2)).upper()


def covers(dns_name: object, name: str) -> bool:
    """Le nom du certificat vaut-il pour `name` ? Nom exact, ou joker d'un seul niveau (`*.acces.rf-diy.com`)."""
    if not isinstance(dns_name, str):
        return False
    dns_name, name = dns_name.strip().lower().rstrip("."), name.lower()
    if dns_name == name:
        return True
    return dns_name.startswith("*.") and "." in name and name.split(".", 1)[1] == dns_name[2:]


def foreign_certificates(issuances: list, name: str, known: set[str]) -> list[dict]:
    """Certificats de `name` dont la clé n'est pas une clé connue de la station. ValueError si la réponse est
    illisible ou si un certificat de ce nom n'a pas d'empreinte lisible (vérification ratée, rien n'est fermé)."""
    if not isinstance(issuances, list):
        raise ValueError("réponse qui n'est pas une liste")
    found = []
    for item in issuances:
        if not isinstance(item, dict):
            raise ValueError("élément illisible")
        names = item.get("dns_names")
        if not isinstance(names, list):
            raise ValueError("dns_names absent")
        if not any(covers(n, name) for n in names):
            continue
        pin = normalize_pin(item.get("pubkey_sha256"))
        if not pin:
            raise ValueError("empreinte de clé absente")
        if pin not in known:
            found.append({"id": str(item.get("id", ""))[:40], "empreinte": pretty_pin(pin),
                          "debut": str(item.get("not_before", ""))[:25], "fin": str(item.get("not_after", ""))[:25],
                          "noms": [str(n)[:80] for n in names[:5]]})
    return found


def fetch_issuances(name: str, *, version: str = "", opener=urllib.request.urlopen) -> list:
    """Tous les certificats non expirés de `name` (jokers compris), page après page. OSError / ValueError si le
    service ne répond pas ou répond mal (limite de requêtes comprise)."""
    result: list = []
    after = ""
    for _ in range(MAX_PAGES):
        query = [("domain", name), ("match_wildcards", "true"), ("expand", "dns_names")]
        if after:
            query.append(("after", after))
        request = urllib.request.Request(CT_API + "?" + urllib.parse.urlencode(query), headers={
            "User-Agent": f"openRemoteTRX/{version or '0'} (+https://github.com/Bob56fr/openRemoteTRX)",
            "Accept": "application/json"})
        with opener(request, timeout=TIMEOUT_S) as answer:
            page = json.loads(answer.read(2_000_000).decode("utf-8"))
        if not isinstance(page, list):
            raise ValueError("réponse qui n'est pas une liste")
        if not page:
            return result
        result.extend(page)
        last = page[-1].get("id") if isinstance(page[-1], dict) else None
        if not isinstance(last, str) or not last or last == after:
            raise ValueError("pagination illisible")
        after = last
    raise ValueError("trop de pages")


class CtWatch:
    """État de la surveillance, gardé dans remote_access/ct.json (écrit par la passerelle seule)."""

    def __init__(self, folder: str | Path, clock: Callable[[], float] = time.time):
        self.folder = Path(folder)
        self.clock = clock
        self.data = self._load()

    def _load(self) -> dict:
        try:
            data = json.loads((self.folder / WATCH_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        known = data.get("connues")
        data["connues"] = sorted({normalize_pin(k) for k in known if normalize_pin(k)}) if isinstance(known, list) else []
        foreign = data.get("etrangers")
        data["etrangers"] = [f for f in foreign if isinstance(f, dict)][:20] if isinstance(foreign, list) else []
        for key in ("verifie", "essai", "depuis"):
            data[key] = float(data[key]) if isinstance(data.get(key), (int, float)) else 0.0
        data["stale_alerte"] = bool(data.get("stale_alerte"))
        return data

    def save(self) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = self.folder / (WATCH_FILE + ".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.folder / WATCH_FILE)
        except OSError:
            pass

    # ------------------------------------------------------------------ clés de la station
    def known(self) -> set[str]:
        return set(self.data["connues"])

    def remember(self, pin: str) -> None:
        """Clé dont la station a demandé un certificat : ses certificats ne seront jamais « étrangers »."""
        pin = normalize_pin(pin)
        if pin and pin not in self.data["connues"]:
            self.data["connues"] = sorted(set(self.data["connues"]) | {pin})
            self.save()

    # ------------------------------------------------------------------ blocage
    def blocked(self) -> bool:
        return bool(self.data["etrangers"])

    def block(self, foreign: list[dict]) -> None:
        self.data["etrangers"] = foreign[:20]
        self.data["depuis"] = self.clock()
        self.data["verifie"] = self.data["essai"] = self.clock()
        self.save()

    def accept_requested(self) -> bool:
        return (self.folder.parent / ACCEPT_REQUEST).exists()

    def accept(self) -> list[str]:
        """L'opérateur a vérifié (menu 4.7) : les clés signalées deviennent connues, le tunnel peut rouvrir."""
        pins = [normalize_pin(f.get("empreinte")) for f in self.data["etrangers"]]
        self.data["connues"] = sorted(set(self.data["connues"]) | {p for p in pins if p})
        self.data["etrangers"], self.data["depuis"] = [], 0.0
        self.save()
        try:
            (self.folder.parent / ACCEPT_REQUEST).unlink()
        except OSError:
            pass
        return [p for p in pins if p]

    # ------------------------------------------------------------------ vérifications
    def due_in(self, started: float) -> float:
        """Secondes avant la prochaine vérification."""
        now = self.clock()
        if self.data["essai"] > self.data["verifie"]:          # dernier essai raté : nouvel essai dans l'heure
            return max(0.0, self.data["essai"] + RETRY_S - now)
        if self.data["verifie"] <= 0:
            return max(0.0, started + FIRST_CHECK_S - now)
        return max(0.0, self.data["verifie"] + CHECK_EVERY_S - now)

    def succeeded(self) -> None:
        self.data["verifie"] = self.data["essai"] = self.clock()
        self.data["stale_alerte"] = False
        self.save()

    def failed(self) -> bool:
        """Essai raté ; True la première fois que la station reste 3 jours sans vérification réussie."""
        now = self.clock()
        self.data["essai"] = now
        reference = self.data["verifie"] or self.data.setdefault("premier_essai", now)
        alert = not self.data["stale_alerte"] and now - reference >= STALE_S
        if alert:
            self.data["stale_alerte"] = True
        self.save()
        return alert

    def summary(self) -> dict:
        """Pour etat.json (menu 4.7)."""
        fmt = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)) if t else ""   # noqa: E731
        return {"ct_verifie": fmt(self.data["verifie"]), "ct_etrangers": self.data["etrangers"],
                "ct_depuis": fmt(self.data["depuis"])}
