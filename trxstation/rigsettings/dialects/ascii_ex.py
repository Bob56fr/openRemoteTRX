# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Dialecte « ascii_ex » : menus des postes à CAT ASCII (« EX<menu><valeur>; »), pour une FAMILLE DE PROTOCOLE,
jamais pour un modèle (docs/bascule-distant-cahier-des-charges.md § 4.1). Menu de la fiche écrit « 01 01 13 »
(groupe, sous-groupe, numéro), valeur sur `digits` chiffres.

LECTURE SEULE (lot 2) : `CAN_WRITE = False`, aucune trame d'écriture (une fiche qui demanderait une écriture est
refusée). Lecture par la commande « w » de rigctld : « w EX010113; » -> « EX0101131; »."""
from __future__ import annotations

import re

NAME = "ascii_ex"
CAN_WRITE = False
_MENU = re.compile(r"\d{2}( \d{2}){1,2}")


def parse_menu(text: str) -> bytes | None:
    """« 01 01 13 » -> b"010113" ; None si mal écrit."""
    if not isinstance(text, str) or not _MENU.fullmatch(text):
        return None
    return text.replace(" ", "").encode("ascii")


def digits_ok(digits: int, highest: int) -> bool:
    return 1 <= digits <= 4 and highest < 10 ** digits


def read_command(address: int, setting) -> str:
    return f"w EX{setting.menu.decode('ascii')};"


def parse_read(address: int, setting, text: str) -> int | None:
    """Valeur de la réponse « EX<menu><valeur>; » ; None si absente, refusée (« ?; ») ou mal formée."""
    menu = setting.menu.decode("ascii")
    found = re.findall(rf"EX{menu}(\d{{{setting.digits}}});", text or "")
    if len(set(found)) != 1:
        return None
    return int(found[0])


def write_command(address: int, setting, value: int) -> str:
    raise ValueError("dialecte en lecture seule")


def parse_write(address: int, setting, text: str) -> bool | None:
    return None
