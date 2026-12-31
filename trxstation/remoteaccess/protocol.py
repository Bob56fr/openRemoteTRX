# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Protocole station <-> relais d'accès, version 1 (docs/protocole-acces.md) : fonctions pures, sans réseau."""
from __future__ import annotations

import base64
import ipaddress
import json
import re

VERSION = 1
DOMAIN = "acces.rf-diy.com"               # zone des adresses des stations : https://<id>.acces.rf-diy.com/
MAX_LINE = 8 * 1024                       # 8 Kio au plus par ligne (§ 1)
ID_RE = re.compile(r"^[a-z2-7]{26}$")     # identifiant tiré au hasard par le relais (§ 2)
ETATS = ("inscrit", "attente", "inconnu", "suspendu", "valide", "refuse")
INSCRIPTIONS = ("ouvert", "validation", "complet")


class ProtocolError(ValueError):
    """Message du relais illisible ou inattendu : la connexion est fermée puis reprise plus tard."""


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def de_b64u(text: str) -> bytes:
    if not isinstance(text, str) or not re.fullmatch(r"[A-Za-z0-9_-]*", text):
        raise ProtocolError("base64url attendu")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def challenge_text(nonce: str, relay: str) -> bytes:
    """Texte signé par la station (§ 3) : orx-acces/1|defi|<nonce>|<relais>."""
    return f"orx-acces/{VERSION}|defi|{nonce}|{relay}".encode("ascii")


def sign_challenge(private_key, nonce: str, relay: str) -> str:
    """Signature Ed25519 du défi, en base64url (clé `cryptography` Ed25519PrivateKey)."""
    return b64u(private_key.sign(challenge_text(nonce, relay)))


def station_name(ident: str) -> str:
    if not valid_id(ident):
        raise ProtocolError("identifiant invalide")
    return f"{ident}.{DOMAIN}"


def valid_id(ident: object) -> bool:
    return isinstance(ident, str) and bool(ID_RE.fullmatch(ident))


def encode(message: dict) -> bytes:
    line = json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode("utf-8") + b"\n"
    if len(line) > MAX_LINE:
        raise ProtocolError("ligne trop longue")
    return line


def decode(line: bytes) -> dict:
    """Une ligne reçue du relais : objet JSON avec un champ `t` texte (§ 1), sinon ProtocolError."""
    if not line.endswith(b"\n"):
        raise ProtocolError("connexion fermée")
    if len(line) > MAX_LINE:
        raise ProtocolError("ligne trop longue")
    try:
        message = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ProtocolError("ligne illisible") from exc
    if not isinstance(message, dict) or not isinstance(message.get("t"), str):
        raise ProtocolError("message sans type")
    return message


def client_ip(message: dict) -> str:
    """Adresse réelle du client annoncée par le relais (§ 6) ; ProtocolError si ce n'est pas une adresse IP."""
    try:
        return str(ipaddress.ip_address(str(message.get("ip", ""))))
    except ValueError as exc:
        raise ProtocolError("adresse du client invalide") from exc


def hello(public_key: str, version: str, lang: str) -> dict:
    return {"t": "hello", "v": VERSION, "pub": public_key, "version": version[:32], "lang": lang[:8]}


LOCATOR_RE = re.compile(r"^[A-Ra-r]{2}[0-9]{2}([A-Xa-x]{2}([0-9]{2})?)?$")
CALLSIGN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/-]{1,19}$")


def request_fields(form: dict) -> dict:
    """Formulaire du menu 4.7 (§ 10) : ce que le relais attend, borné comme lui ; ProtocolError si un champ obligatoire
    manque (la console le vérifie déjà : ceci protège d'un fichier de demande abîmé)."""
    def text(name: str, size: int, lines: bool = False) -> str:
        s = "".join(c for c in str(form.get(name) or "") if c.isprintable() or (lines and c == "\n"))
        return s.strip()[:size]
    fields = {"t": "demande", "contact": text("contact", 254), "indicatif": text("indicatif", 20).upper(),
              "locator": text("locator", 8), "modele": text("modele", 60),
              "commentaire": text("commentaire", 500, lines=True)}
    if "@" not in fields["contact"] or not CALLSIGN_RE.fullmatch(fields["indicatif"]):
        raise ProtocolError("formulaire incomplet")
    if fields["locator"] and not LOCATOR_RE.fullmatch(fields["locator"]):
        fields["locator"] = ""
    return fields


def stun_from_turn(urls: list[str]) -> str | None:
    """STUN du même serveur que le TURN (coturn répond aux deux) : « stun:<hôte>:3478 »."""
    for url in urls:
        m = re.fullmatch(r"turn:([a-z0-9.-]+):(\d{1,5})(\?transport=udp)?", url)
        if m:
            return f"stun:{m.group(1)}:{m.group(2)}"
    return None


def turn_credentials(message: dict) -> dict | None:
    """Identifiants TURN reçus (§ 8), vérifiés : {urls, username, credential, ttl} ou None."""
    urls = message.get("urls")
    username, credential, ttl = message.get("username"), message.get("credential"), message.get("ttl")
    if (not isinstance(urls, list) or not urls or len(urls) > 8
            or not all(isinstance(u, str) and re.fullmatch(r"turns?:[a-z0-9.-]+:\d{1,5}(\?transport=(udp|tcp))?", u)
                       for u in urls)):
        return None
    if not isinstance(username, str) or not re.fullmatch(r"\d{1,12}:[a-z2-7]{26}", username):
        return None
    if not isinstance(credential, str) or not 8 <= len(credential) <= 128:
        return None
    if not isinstance(ttl, int) or isinstance(ttl, bool) or not 60 <= ttl <= 7 * 86400:
        return None
    return {"urls": list(urls), "username": username, "credential": credential, "ttl": ttl}
