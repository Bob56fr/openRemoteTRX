# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Renvoi de HTTP vers HTTPS sur le MÊME port (étape 415, demande de l'utilisateur du 2026-11-28).

Avant : `http://<station>:8444` tombait sur un port qui ne parle que TLS ; la poignée échouait et le navigateur montrait
« réponse vide » sans rien expliquer. Maintenant, chaque connexion est reconnue à son premier octet, LU SANS ÊTRE
CONSOMMÉ (MSG_PEEK) : une poignée TLS commence toujours par 0x16 (« handshake ») ; une requête HTTP par une lettre.
- 0x16 : la connexion est remise TELLE QUELLE à asyncio (`connect_accepted_socket` avec TLS), donc au serveur aiohttp ;
  rien d'autre ne change (adresse du client, délais, fermeture).
- autre chose : réponse « 302 » vers `https://<même nom>:<même port><même chemin>`, puis fermeture. Rien n'est servi
  en clair : ni page, ni API, ni mot de passe. 302 + `no-store` plutôt que 301 : un navigateur ne retient pas le renvoi
  (une station repassée sans certificat ne resterait pas injoignable).
- rien pendant SNIFF_S : connexion fermée.

Pourquoi un fil qui accepte les connexions : sous Windows, la boucle asyncio (Proactor) ne sait ni lire un octet sans le
consommer ni surveiller une prise (add_reader) ; un fil avec `select` marche partout (`https_site.py`).

Ce fichier : calculs et version bloquante, BIBLIOTHÈQUE STANDARD SEULEMENT (lu par la page de secours du superviseur,
`fallback_page.py`). `https_site.py` : le site aiohttp de la page de pilotage (8443), de la console web sur le réseau
(8444) et du tableau de bord (8450).
"""
from __future__ import annotations

import re
import socket
import time

TLS_HANDSHAKE = 0x16
SNIFF_S = 10.0                 # premier octet attendu au plus tant
MAX_PENDING = 64               # connexions muettes gardées en même temps (au-delà : refusées)
MAX_HEAD = 8192                # en-tête HTTP lu au plus pour construire le renvoi

_HOSTNAME = re.compile(r"^(?:[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?|\[[0-9A-Fa-f:.]{2,45}\])$")
_PATH_CHARS = re.compile(r"^/[\x21-\x7e]{0,2047}$")


# ---------------------------------------------------------------------------------------------- réponse (calcul pur)

def _host_part(host_header: str) -> str | None:
    """Nom ou adresse de l'en-tête Host, SANS son port ; None s'il est absent ou suspect (on prend alors l'adresse
    locale de la connexion : jamais un nom fabriqué par l'en-tête dans la réponse)."""
    value = host_header.strip()
    if value.startswith("["):
        end = value.find("]")
        name = value[:end + 1] if end > 0 else ""
    else:
        name = value.rsplit(":", 1)[0] if value.count(":") == 1 else value
    return name if name and _HOSTNAME.match(name) else None


def _format_local(address: str) -> str:
    return f"[{address.split('%', 1)[0]}]" if ":" in address else address


def location(head: bytes, port: int, local_address: str) -> str:
    """Adresse HTTPS du renvoi d'après la requête reçue : même nom (Host), port de CE serveur, même chemin."""
    text = head.decode("latin-1", "replace")
    lines = text.split("\r\n") if "\r\n" in text else text.split("\n")
    parts = lines[0].split(" ") if lines else []
    path = parts[1] if len(parts) >= 2 and _PATH_CHARS.match(parts[1]) else "/"
    host = None
    for line in lines[1:]:
        if not line:
            break
        name, sep, value = line.partition(":")
        if sep and name.strip().lower() == "host":
            host = _host_part(value)
            break
    return f"https://{host or _format_local(local_address)}:{port}{path}"


def redirect_response(head: bytes, port: int, local_address: str) -> bytes:
    url = location(head, port, local_address)
    body = (f"Cette page est en HTTPS : {url}\nThis page uses HTTPS: {url}\n").encode("utf-8")
    return (f"HTTP/1.1 302 Found\r\nLocation: {url}\r\nContent-Type: text/plain; charset=utf-8\r\n"
            f"Content-Length: {len(body)}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n").encode("ascii") + body


def head_complete(buffer: bytes) -> bool:
    return b"\r\n\r\n" in buffer or b"\n\n" in buffer or len(buffer) >= MAX_HEAD


# ------------------------------------------------------------------------------------- version bloquante (fils)

def sniff_blocking(sock: socket.socket, timeout: float = SNIFF_S) -> bool | None:
    """Vrai = TLS, Faux = autre chose, None = rien reçu (fermée ou muette). La prise reste intacte."""
    try:
        sock.settimeout(timeout)
        first = sock.recv(1, socket.MSG_PEEK)
    except OSError:
        return None
    if not first:
        return None
    return first[0] == TLS_HANDSHAKE


def answer_plain_blocking(sock: socket.socket, port: int, timeout: float = SNIFF_S) -> None:
    """Lit l'en-tête (borné en taille et en temps) puis envoie le renvoi. N'importe quelle erreur : on abandonne."""
    buffer = b""
    deadline = time.monotonic() + timeout
    try:
        while not head_complete(buffer):
            left = deadline - time.monotonic()
            if left <= 0:
                return
            sock.settimeout(left)
            chunk = sock.recv(MAX_HEAD - len(buffer))
            if not chunk:
                break
            buffer += chunk
        sock.sendall(redirect_response(buffer, port, sock.getsockname()[0]))
    except OSError:
        return
