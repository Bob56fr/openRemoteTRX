# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Emplacement du dernier fichier de capture de l'analyse (`last.orxa` et `last.json`, lots AN4a et AN4b).

Écrit par le module SDR, lu par le module « diffusion » qui l'envoie au serveur de diffusion. Sans numpy : le module
« diffusion » l'importe. Raspberry Pi : en MÉMOIRE (`/dev/shm`, perdue au redémarrage), jamais sur la carte SD
(cahier de l'analyse du signal § 13.1).
"""
from __future__ import annotations

import json
import re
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


# ------------------------------------------------------------------ captures sauvegardées (lot AN4c, cahier § 13.5)
SAVED_DIR = "saved"
KEEP_S = {"1d": 86400, "7d": 7 * 86400, "30d": 30 * 86400, "always": None}   # durées proposées à l'opérateur
SAVED_ID = re.compile(r"^capture-[0-9]{8}-[0-9]{6}-[0-9]{1,7}kHz-[A-Z]{2,4}(?:-r[0-9]{6})?$")   # -rHHMMSS : refaite (AN4e)
MAX_SAVED = 100                            # captures sauvegardées au plus (en plus du plafond d'espace)
PI_MAX_MB = 100                            # Raspberry Pi : en mémoire, plafond d'espace borné à 100 Mo


def saved_dir(folder: Path) -> Path:
    return folder / SAVED_DIR


def saved_id(name: str) -> str | None:
    """Identifiant d'une capture sauvegardée = nom du fichier sans `.orxa` (format fixé par capture.file_name)."""
    stem = name[:-5] if isinstance(name, str) and name.endswith(".orxa") else name
    return stem if isinstance(stem, str) and SAVED_ID.match(stem) else None


def list_saved(folder: Path) -> list[dict]:
    """Captures sauvegardées (les plus récentes d'abord) ; une fiche incohérente avec son fichier est ignorée."""
    out = []
    d = saved_dir(folder)
    try:
        names = sorted(d.glob("*.json"))
    except OSError:
        return out
    for p in names:
        cid = p.stem
        if not SAVED_ID.match(cid):
            continue
        try:
            info = json.loads(p.read_text(encoding="utf-8"))
            size = (d / (cid + ".orxa")).stat().st_size
        except (OSError, ValueError):
            continue
        if not isinstance(info, dict) or info.get("size") != size or not 0 < size <= MAX_FILE_BYTES:
            continue
        until = info.get("until")
        if until is not None and (isinstance(until, bool) or not isinstance(until, int)):
            continue
        out.append({"id": cid, **{k: info[k] for k in ("name", "size", "duration_s", "freq_hz", "mode", "t", "saved_t",
                                                       "until") if k in info}})
    out.sort(key=lambda x: x.get("t") or 0, reverse=True)
    return out


def saved_bytes(folder: Path) -> int:
    return sum(int(x.get("size") or 0) for x in list_saved(folder))


def purge_expired(folder: Path, now: float) -> list[str]:
    """Efface les captures dont l'échéance est passée ; rend leurs identifiants."""
    gone = []
    for x in list_saved(folder):
        if x.get("until") is not None and x["until"] <= now:
            forget(folder, x["id"])
            gone.append(x["id"])
    return gone


def forget(folder: Path, cid: str) -> bool:
    if not SAVED_ID.match(cid or ""):
        return False
    found = False
    for ext in (".orxa", ".json"):
        try:
            (saved_dir(folder) / (cid + ext)).unlink()
            found = True
        except OSError:
            pass
    return found
