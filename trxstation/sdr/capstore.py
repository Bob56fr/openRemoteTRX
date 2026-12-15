# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Emplacement du dernier fichier de capture de l'analyse (`last.orxa` et `last.json`, lots AN4a et AN4b).

Écrit par le module SDR, lu par le module « diffusion » qui l'envoie au serveur de diffusion. Sans numpy : le module
« diffusion » l'importe. Raspberry Pi : en MÉMOIRE (`/dev/shm`, perdue au redémarrage), jamais sur la carte SD
(cahier de l'analyse du signal § 13.1).
"""
from __future__ import annotations

import json
from pathlib import Path

SHM_DIR = Path("/dev/shm/openremotetrx-sdr")
LAST_FILE = "last.orxa"
LAST_INFO = "last.json"
MAX_FILE_BYTES = 16 * 1024 * 1024          # 60 s d'IQ (11,5 Mo) et les résultats


def is_raspberry_pi(model_file: Path = Path("/proc/device-tree/model")) -> bool:
    try:
        return "raspberry pi" in model_file.read_bytes().decode("utf-8", "replace").lower()
    except OSError:
        return False


def capture_dir(state_dir: Path | str, memory_only: bool | None = None) -> Path:
    """Dossier du dernier fichier : `state_dir/sdr/captures`, ou `/dev/shm/…` sur un Raspberry Pi."""
    if memory_only is None:
        memory_only = is_raspberry_pi()
    return SHM_DIR if memory_only else Path(state_dir) / "sdr" / "captures"


def read_last_info(folder: Path) -> dict | None:
    """Description du dernier fichier (nom, taille, durée, fréquence, mode, début), ou None ; taille vérifiée."""
    try:
        info = json.loads((folder / LAST_INFO).read_text(encoding="utf-8"))
        size = (folder / LAST_FILE).stat().st_size
    except (OSError, ValueError):
        return None
    if not isinstance(info, dict) or info.get("size") != size or not 0 < size <= MAX_FILE_BYTES:
        return None
    if not isinstance(info.get("name"), str) or not isinstance(info.get("t"), int):
        return None
    return info
