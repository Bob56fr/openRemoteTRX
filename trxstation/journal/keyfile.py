# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Secrets du journal de trafic : `journal.key` à côté de station.toml, JAMAIS dedans (cahier § 2.5, décision v2).

Contenu JSON : {"hamqth": {"user": "...", "password": "..."}, "qrz": {"user": "...", "password": "..."}} (lot J4 ;
d'autres services s'ajouteront à côté). Écrit par openRemoteTRX Console (menu « Journal de trafic »), droits de la
configuration (root:trx 0640 sous Linux) ; un fichier lisible par tous les comptes est REFUSÉ. Jamais un secret dans
un message, un journal, un rapport ni une réponse à un client.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .lookup import SOURCES

FILE = "journal.key"
MAX_BYTES = 16_384


class KeyFileError(ValueError):
    pass


def key_path(config_path: str | Path) -> Path:
    return Path(config_path).parent / FILE


def parse(text: str) -> dict[str, dict[str, str]]:
    """Comptes des annuaires ; KeyFileError si le contenu est mal formé."""
    try:
        data = json.loads(text) if text.strip() else {}
    except ValueError:
        raise KeyFileError("journal.key : JSON illisible") from None
    if not isinstance(data, dict):
        raise KeyFileError("journal.key : objet JSON attendu")
    out: dict[str, dict[str, str]] = {}
    for src in SOURCES:
        acc = data.get(src)
        if acc is None:
            continue
        if (not isinstance(acc, dict) or not isinstance(acc.get("user"), str) or not isinstance(acc.get("password"), str)
                or not acc["user"].strip() or not acc["password"] or len(acc["user"]) > 64 or len(acc["password"]) > 128):
            raise KeyFileError(f"journal.key : compte {src} mal formé (user et password attendus)")
        out[src] = {"user": acc["user"].strip(), "password": acc["password"]}
    return out


def read(path: str | Path) -> dict[str, dict[str, str]]:
    """Comptes enregistrés ; {} si le fichier n'existe pas ; KeyFileError s'il est illisible ou trop ouvert."""
    path = Path(path)
    try:
        st = path.stat()
        if st.st_size > MAX_BYTES:
            raise KeyFileError("journal.key trop gros")
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise KeyFileError(f"journal.key illisible ({exc.strerror or type(exc).__name__})") from None
    if os.name == "posix" and st.st_mode & 0o007:
        raise KeyFileError("journal.key est lisible par tous les comptes : droits 0640 ou 0600 attendus")
    return parse(text)


def dumps(accounts: dict[str, dict[str, str]]) -> str:
    return json.dumps({k: accounts[k] for k in SOURCES if k in accounts}, ensure_ascii=False, indent=2) + "\n"
