# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Dialecte « civ_menu » : réglages de menu des postes CI-V (commande « 1A 05 <menu> »), pour une FAMILLE DE PROTOCOLE,
jamais pour un modèle (docs/bascule-distant-cahier-des-charges.md § 4.1). Les numéros de menu et l'adresse du poste
viennent de la fiche `rigspec/models/<n°>.toml` ; ce module fabrique les trames et décode les réponses, rien d'autre.

LECTURE SEULE pour l'instant (lot 1, réorganisation neutre) : aucune trame d'écriture n'est fabriquée ici."""
from __future__ import annotations

import re

NAME = "civ_menu"
CONTROLLER = 0xE0                     # adresse CI-V des commandes passées par rigctld
_HEX = re.compile(r"\\0x([0-9A-Fa-f]{2})")
_MENU = re.compile(r"[0-9A-Fa-f]{2}( [0-9A-Fa-f]{2}){0,2}")


def parse_menu(text: str) -> bytes | None:
    """« 00 85 » -> b"\\x00\\x85" (1 à 3 octets) ; None si mal écrit."""
    if not isinstance(text, str) or not _MENU.fullmatch(text):
        return None
    return bytes.fromhex(text)


def decode_reply(menu: bytes, payload: bytes) -> int | None:
    """Valeur d'une réponse « 1A 05 <menu> <valeur> » reçue par le second port ; None si la trame ne répond pas à ce
    menu."""
    head = b"\x1a\x05" + menu
    if not payload.startswith(head) or len(payload) != len(head) + 1:
        return None
    return payload[-1]


def raw_read_command(address: int, menu: bytes) -> str:
    """Commande rigctld « W » (port A) : trame de lecture et nombre d'octets attendus (écho CI-V + réponse)."""
    frame = bytes([0xFE, 0xFE, address, CONTROLLER, 0x1A, 0x05]) + menu + b"\xFD"
    reply_len = len(frame) + len(frame) + 1          # écho (même trame) + réponse (une donnée de plus)
    return "W " + "".join(f"\\0x{b:02X}" for b in frame) + f" {reply_len}"


def parse_raw_reply(address: int, menu: bytes, text: str) -> int | None:
    """Valeur lue dans la réponse de rigctld (octets « \\0xFE… ») : seulement la trame ADRESSÉE AU CONTRÔLEUR par le
    poste (l'écho de la demande vient d'abord) ; None si absente, mal formée ou deux réponses différentes."""
    data = [int(h, 16) for h in _HEX.findall(text or "")]
    head = [0xFE, 0xFE, CONTROLLER, address, 0x1A, 0x05, *menu]
    n = len(head)
    found = None
    for i in range(len(data) - n - 1):
        if data[i:i + n] == head and data[i + n + 1] == 0xFD:
            if found is not None and found != data[i + n]:
                return None
            found = data[i + n]
    return found
