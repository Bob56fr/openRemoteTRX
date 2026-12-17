# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Localisation des outils Hamlib (rigctl, rigctld) : réglage, variable d'environnement, PATH,
puis dossiers d'installation habituels sous Windows."""
from __future__ import annotations

import glob
import os
import shutil
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from .config import Config, spectrum_rigctld_conf

WINDOWS_PATTERNS = (r"C:\Program Files\hamlib*", r"C:\Program Files (x86)\hamlib*", r"C:\hamlib*",
                    r"C:\Hamlib*")


def bundled_dir() -> Path:
    """Hamlib livré avec l'installateur EXE (lot E4a) : dossier `hamlib` à côté du Python embarqué
    (`…\\openRemoteTRX\\python` -> `…\\openRemoteTRX\\hamlib\\bin\\rigctld.exe`), version figée à la fabrication."""
    return Path(sys.prefix).parent / "hamlib"


def find_tool(name: str, hamlib_dir: str = "", *, env: Mapping[str, str] | None = None,
              which: Callable[[str], str | None] = shutil.which,
              globber: Callable[[str], list[str]] = glob.glob, platform: str | None = None,
              bundled: Path | None = None) -> str | None:
    """Réglage [tools] hamlib_dir, TRX_HAMLIB_DIR, Hamlib livré avec l'installateur, PATH, puis dossiers habituels."""
    plat = platform or sys.platform
    env = os.environ if env is None else env
    exe = name + (".exe" if plat == "win32" else "")
    directories = [d for d in (hamlib_dir, env.get("TRX_HAMLIB_DIR", "")) if d]
    if plat == "win32":
        directories.append(str(bundled if bundled is not None else bundled_dir()))
    for directory in directories:
        for candidate in (Path(directory) / "bin" / exe, Path(directory) / exe):
            if candidate.is_file():
                return str(candidate)
    if found := which(name):
        return found
    if plat == "win32":
        for pattern in WINDOWS_PATTERNS:
            for directory in sorted(globber(pattern), reverse=True):   # version la plus récente d'abord
                candidate = Path(directory) / "bin" / exe
                if candidate.is_file():
                    return str(candidate)
    return None


def rigctld_command(cfg: Config, **find_kwargs) -> list[str]:
    """Commande complète de rigctld avec son chemin résolu (FileNotFoundError si Hamlib est absent)."""
    args = cfg.rig.rigctld_args(cfg.network.rigctld_host, cfg.network.rigctld_port) + spectrum_rigctld_conf(cfg)
    exe = find_tool("rigctld", cfg.tools.hamlib_dir, **find_kwargs)
    if exe is None:
        raise FileNotFoundError("rigctld introuvable : installe Hamlib ou renseigne [tools] hamlib_dir "
                                "dans station.toml")
    return [exe, *args[1:]]
