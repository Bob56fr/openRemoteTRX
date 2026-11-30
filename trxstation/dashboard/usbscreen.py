# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Écran d'état USB de la station (étape 427) : petit écran série « Hongtai » (USB 33C3, port série CDC, sans pilote).

L'écran de minix-bzh (2026-11-30) : `TXW818-ST7701S-5.5inch-hor`, 960×480, micrologiciel 4.1. Protocole relevé par le
client libre serial-lcd-panel-client (MIT) et une capture USB publiée (infopanel-1 #4), vérifié sur ce vrai écran :
  - port série à 2 000 000 bauds ;
  - commande : 55 AA | longueur totale u16 LE | clé | données | somme u16 LE de tous les octets précédents ;
  - 0x06 = infos (réponse JSON : width, height, model, version…), LECTURE SEULE ;
  - 0x11 = mise en marche du flux d'images (réponse 55 AA 08 00 11 00 18 01) ;
  - image (micrologiciel > 2.8) : longueur u32 LE | JPEG | somme u16 LE (longueur + JPEG) ; l'écran ne répond rien.
Liste FERMÉE : seules les clés 0x06 et 0x11 et des images sont envoyées ; JAMAIS 0x01 (redémarrage), 0x03 (luminosité),
0x0C (mise à jour du micrologiciel) ni les autres. Un port n'est ouvert que s'il porte l'identité USB 33C3 : rien n'est
jamais écrit sur le port du poste ni sur un autre périphérique série.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from .. import ports as portsmod, usbports

VENDOR = "33C3"
BAUD = 2_000_000
KEY_INFO = 0x06
KEY_STREAM = 0x11
ALLOWED_KEYS = frozenset({KEY_INFO, KEY_STREAM})
STREAM_EVERY = 45            # 0x11 renvoyée régulièrement, comme le logiciel du fabricant (capture publiée)


class ScreenError(Exception):
    pass


def command(key: int, payload: bytes = b"") -> bytes:
    if key not in ALLOWED_KEYS:
        raise ScreenError(f"commande 0x{key:02X} refusée (liste fermée)")
    body = bytes([0x55, 0xAA]) + (len(payload) + 7).to_bytes(2, "little") + bytes([key]) + payload
    return body + (sum(body) & 0xFFFF).to_bytes(2, "little")


def image_frame(jpeg: bytes) -> bytes:
    if not jpeg.startswith(b"\xff\xd8"):
        raise ScreenError("image JPEG attendue")
    head = len(jpeg).to_bytes(4, "little")
    return head + jpeg + ((sum(head) + sum(jpeg)) & 0xFFFF).to_bytes(2, "little")


def parse_info(data: bytes) -> dict | None:
    """Réponse à 0x06 -> dictionnaire `data` (width, height, model, version…), ou None si illisible."""
    start = data.find(b"\x55\xaa")
    if start < 0 or len(data) - start < 8:
        return None
    frame = data[start:]
    size = int.from_bytes(frame[2:4], "little")
    if size < 8 or len(frame) < size or frame[4] != KEY_INFO:
        return None
    body = frame[:size]
    if (sum(body[:-2]) & 0xFFFF) != int.from_bytes(body[-2:], "little"):
        return None
    try:
        msg = json.loads(body[5:-2].decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    info = msg.get("data") if isinstance(msg, dict) else None
    if not isinstance(info, dict) or not isinstance(info.get("width"), int) or not isinstance(info.get("height"), int):
        return None
    return info


def find_ports(list_ports=portsmod.list_serial_ports, identity=usbports.identity) -> list[str]:
    """Ports série dont l'identité USB est celle d'un écran d'état (fabricant 33C3) ; lecture seule."""
    out = []
    for port in list_ports():
        ident = identity(port)
        if ident is not None and ident.vid.upper() == VENDOR:
            out.append(port)
    return out


def is_screen_port(port: str, identity=usbports.identity) -> bool:
    """Vrai si `port` est un écran d'état : à écarter des ports proposés pour le poste (assistant)."""
    ident = identity(port)
    return ident is not None and ident.vid.upper() == VENDOR


STREAM_ACK = bytes.fromhex("55aa08001100")     # accusé du démarrage du flux (55 AA 08 00 11 00 18 01)


def _int(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


@dataclass
class Screen:
    """Liaison avec un écran ; bloquante (appelée dans un fil par le tableau de bord)."""
    port: str
    opener: object = None            # fabrique de port série (essais) ; défaut : serial.Serial
    info: dict | None = None
    _link: object = None
    _sent: int = 0

    def open(self, known: dict | None = None) -> dict:
        """`known` = identité déjà lue pour cet écran (taille, modèle) : on ne la redemande PAS (étape 433). Un écran déjà
        en flux d'images (tableau de bord relancé sans débrancher l'écran) prend l'en-tête de la demande d'identité
        `55 AA 07 00` pour la longueur d'une image d'environ 500 Ko et n'écoute plus rien jusqu'à son débranchement ;
        il accepte en revanche le démarrage du flux (0x11), renvoyé de toute façon toutes les 45 images. Accusé exigé ;
        sans accusé, demande d'identité en secours (écran neuf qui voudrait d'abord la sienne)."""
        if self.opener is None:
            import serial                                   # pyserial : modules de la station
            self.opener = serial.Serial
        self._link = self.opener(self.port, BAUD, timeout=0.3, write_timeout=5)
        try:
            self._link.reset_input_buffer()
            if known and _int(known.get("width")) and _int(known.get("height")):
                self._link.write(command(KEY_STREAM))
                if STREAM_ACK in self._read_until(STREAM_ACK, 1.5):
                    self.info, self._sent = dict(known), 0
                    return self.info
            self._link.write(command(KEY_INFO))
            data = self._read_reply(2.0)
            self.info = parse_info(data)
            if self.info is None:
                raise ScreenError("l'écran ne répond pas à la demande d'identité")
            self._start_stream()
        except Exception:
            self.close()
            raise
        return self.info

    def _read_reply(self, wait_s: float) -> bytes:
        import time
        data, end = b"", time.monotonic() + wait_s
        while time.monotonic() < end:
            chunk = self._link.read(4096)
            if chunk:
                data += chunk
                if parse_info(data) is not None:
                    break
        return data

    def _read_until(self, marker: bytes, wait_s: float) -> bytes:
        import time
        data, end = b"", time.monotonic() + wait_s
        while time.monotonic() < end and marker not in data:
            data += self._link.read(64) or b""
        return data

    def _start_stream(self) -> None:
        self._link.write(command(KEY_STREAM))
        self._link.read(64)                                  # accusé 55 AA 08 00 11 00 18 01 (ignoré s'il manque)
        self._sent = 0

    @property
    def size(self) -> tuple[int, int]:
        info = self.info or {}
        return int(info.get("width") or 960), int(info.get("height") or 480)

    def show(self, jpeg: bytes) -> None:
        if self._link is None:
            raise ScreenError("écran fermé")
        if self._sent and self._sent % STREAM_EVERY == 0:
            self._start_stream()
        self._link.write(image_frame(jpeg))
        self._link.flush()
        self._sent += 1

    def close(self) -> None:
        link, self._link = self._link, None
        if link is not None:
            try:
                link.close()
            except Exception:
                pass
