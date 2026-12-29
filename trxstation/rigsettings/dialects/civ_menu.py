# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Dialecte « civ_menu » : réglages de menu des postes CI-V (commande « 1A 05 <menu> »), pour une FAMILLE DE PROTOCOLE,
jamais pour un modèle (docs/bascule-distant-cahier-des-charges.md § 4.1). Les numéros de menu et l'adresse du poste
viennent de la fiche `rigspec/models/<n°>.toml` ; ce module fabrique les trames et décode les réponses, rien d'autre.

Valeurs en BCD (convention CI-V : 10 s'écrit 0x10) ; une donnée par menu (0 à 99) pour les réglages à liste, deux
pour un niveau (0000-0255 : USB MOD Level, profil numérique, lot N2 ; écrit seulement à la valeur conseillée, sur
demande de l'opérateur, `raw_write_command`).
Interface commune des dialectes : `read_command`, `parse_read`, `write_command`, `parse_write` (commandes rigctld
fabriquées d'après une entrée de la fiche et une valeur de sa liste, jamais un texte venu d'un client)."""
from __future__ import annotations

import re

NAME = "civ_menu"
CAN_WRITE = True
CONTROLLER = 0xE0                     # adresse CI-V des commandes passées par rigctld
OK, NG = 0xFB, 0xFA                   # acquittement / refus du poste
_HEX = re.compile(r"\\0x([0-9A-Fa-f]{2})")
_MENU = re.compile(r"[0-9A-Fa-f]{2}( [0-9A-Fa-f]{2}){0,2}")


def parse_menu(text: str) -> bytes | None:
    """« 00 85 » -> b"\\x00\\x85" (1 à 3 octets) ; None si mal écrit."""
    if not isinstance(text, str) or not _MENU.fullmatch(text):
        return None
    return bytes.fromhex(text)


def digits_ok(digits: int, highest: int) -> bool:
    """Une donnée BCD : pas de nombre de chiffres à donner, valeurs jusqu'à 99."""
    return digits == 0 and highest <= 99


def to_bcd(value: int) -> int:
    return (value // 10) * 16 + value % 10


def from_bcd(byte: int) -> int | None:
    high, low = byte >> 4, byte & 0x0F
    return high * 10 + low if high <= 9 and low <= 9 else None


def decode_reply(menu: bytes, payload: bytes) -> int | None:
    """Valeur d'une réponse « 1A 05 <menu> <valeur> » reçue par le second port ; None si la trame ne répond pas à ce
    menu."""
    head = b"\x1a\x05" + menu
    if not payload.startswith(head) or len(payload) != len(head) + 1:
        return None
    return from_bcd(payload[-1])


def _frame(address: int, body: bytes) -> bytes:
    return bytes([0xFE, 0xFE, address, CONTROLLER]) + body + b"\xFD"


def _w(frame: bytes, answer_len: int) -> str:
    """Commande rigctld « W » : trame et nombre d'octets attendus (écho CI-V + réponse du poste)."""
    return "W " + "".join(f"\\0x{b:02X}" for b in frame) + f" {len(frame) + answer_len}"


def _bytes(text: str) -> list[int]:
    return [int(h, 16) for h in _HEX.findall(text or "")]


def raw_read_command(address: int, menu: bytes, size: int = 1) -> str:
    """Lecture d'un menu ; `size` = nombre d'octets BCD de la valeur (1, ou 2 pour un niveau 0000-0255 comme USB MOD
    Level). Le nombre d'octets attendus DOIT être exact : un rigctld qui attend plus se bloque (piège du 2026-12-28)."""
    if size not in (1, 2):
        raise ValueError("une ou deux données BCD")
    frame = _frame(address, b"\x1a\x05" + menu)
    return _w(frame, len(frame) + size)              # réponse = même trame plus la donnée


def from_bcd_bytes(data: list[int] | bytes) -> int | None:
    """Plusieurs octets BCD (« 01 28 » -> 128) ; None si un chiffre n'est pas décimal."""
    value = 0
    for byte in data:
        two = from_bcd(byte)
        if two is None:
            return None
        value = value * 100 + two
    return value


def parse_raw_reply(address: int, menu: bytes, text: str, size: int = 1) -> int | None:
    """Valeur lue dans la réponse de rigctld (octets « \\0xFE… ») : seulement la trame ADRESSÉE AU CONTRÔLEUR par le
    poste (l'écho de la demande vient d'abord) ; None si absente, mal formée ou deux réponses différentes."""
    data = _bytes(text)
    head = [0xFE, 0xFE, CONTROLLER, address, 0x1A, 0x05, *menu]
    n = len(head)
    found = None
    for i in range(len(data) - n - size):
        if data[i:i + n] == head and data[i + n + size] == 0xFD:
            value = data[i + n:i + n + size]
            if found is not None and found != value:
                return None
            found = value
    return from_bcd_bytes(found) if found is not None else None


def to_bcd_bytes(value: int, size: int) -> bytes:
    """128 sur deux octets -> b"\\x01\\x28" ; ValueError hors de 0 … 10**(2*size) - 1."""
    if size not in (1, 2) or isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 100 ** size:
        raise ValueError("valeur BCD hors limites")
    return bytes(to_bcd((value // 100 ** i) % 100) for i in reversed(range(size)))


def raw_write_command(address: int, menu: bytes, value: int, size: int = 2) -> str:
    """Écriture « 1A 05 <menu> <valeur BCD> » d'un niveau ; réponse attendue : écho + « FE FE E0 <poste> FB FD »."""
    return _w(_frame(address, b"\x1a\x05" + menu + to_bcd_bytes(value, size)), 6)


def parse_ack(address: int, text: str) -> bool | None:
    """True = acquitté (FB), False = refusé (FA), None = pas de réponse du poste lisible."""
    data = _bytes(text)
    for i in range(len(data) - 5):
        if data[i:i + 4] == [0xFE, 0xFE, CONTROLLER, address] and data[i + 5] == 0xFD and data[i + 4] in (OK, NG):
            return data[i + 4] == OK
    return None


def read_command(address: int, setting) -> str:
    return raw_read_command(address, setting.menu)


def parse_read(address: int, setting, text: str) -> int | None:
    return parse_raw_reply(address, setting.menu, text)


def write_command(address: int, setting, value: int) -> str:
    """Écriture « 1A 05 <menu> <valeur> » ; la valeur DOIT être une de la fiche (vérifié ici aussi)."""
    if value not in setting.values:
        raise ValueError("valeur hors de la fiche")
    return _w(_frame(address, b"\x1a\x05" + setting.menu + bytes([to_bcd(value)])), 6)   # FE FE E0 <poste> FB FD


def parse_write(address: int, setting, text: str) -> bool | None:
    """True = acquitté (FB), False = refusé (FA), None = pas de réponse du poste lisible."""
    return parse_ack(address, text)
