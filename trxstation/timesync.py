# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Synchronisation de l'heure du système (docs/ft8-cahier-des-charges.md § 8, lot W1b-2) : la station dit si
l'ordinateur se dit synchronisé, et l'écart qu'il annonce quand l'outil le donne. LECTURE seule, jamais un réglage.

- Linux : `chronyc tracking` (écart « System time », synchronisé si « Leap status : Normal ») ; sinon
  `timedatectl show -p NTPSynchronized --value` (oui / non, sans écart).
- Windows : `w32tm /query /source` (source « Local CMOS Clock » ou « Free-running System Clock » = non synchronisé ;
  service arrêté = non synchronisé) ; pas d'écart (sortie de `/status` traduite dans la langue de Windows).

L'écart mesuré par la station elle-même (DT médian des messages FT8) reste le seul indice qui peut refuser une
émission ; celui-ci n'est qu'une alerte orange (beaucoup de PC Windows se disent synchronisés à peu près).
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from collections.abc import Callable

TIMEOUT_S = 5.0
WINDOWS_FREE_RUNNING = ("local cmos clock", "free-running system clock", "horloge cmos locale",
                        "horloge système à exécution libre")
CHRONY_OFFSET_RE = re.compile(r"^System time\s*:\s*([0-9.]+)\s+seconds\s+(fast|slow)", re.M)
CHRONY_LEAP_RE = re.compile(r"^Leap status\s*:\s*(.+)$", re.M)

Runner = Callable[[list[str]], "subprocess.CompletedProcess[str]"]


def _run(args: list[str]) -> "subprocess.CompletedProcess[str]":
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    return subprocess.run(args, capture_output=True, text=True, timeout=TIMEOUT_S, creationflags=flags,
                          env=None, errors="replace")


def unknown() -> dict:
    return {"synced": None, "offset_s": None, "tool": ""}


def system_sync(*, platform: str = sys.platform, run: Runner = _run,
                which: Callable[[str], str | None] = shutil.which) -> dict:
    """`{synced, offset_s, tool}` : synced True / False / None (inconnu), offset_s en secondes (positif = horloge
    en avance) ou None, tool = outil lu. Ne lève jamais d'exception."""
    try:
        if platform == "win32":
            return _windows(run)
        if which("chronyc"):
            got = _chrony(run)
            if got["synced"] is not None:
                return got
        if which("timedatectl"):
            return _timedatectl(run)
    except Exception:                                   # noqa: BLE001 : outil absent, bloqué ou réponse inattendue
        pass
    return unknown()


def _chrony(run: Runner) -> dict:
    out = run(["chronyc", "-n", "tracking"])
    if out.returncode != 0:
        return unknown()
    leap = CHRONY_LEAP_RE.search(out.stdout or "")
    offset = CHRONY_OFFSET_RE.search(out.stdout or "")
    if leap is None:
        return unknown()
    value = None
    if offset is not None:
        value = float(offset.group(1)) * (1 if offset.group(2) == "fast" else -1)
        value = round(value, 3)
    return {"synced": leap.group(1).strip().lower() == "normal", "offset_s": value, "tool": "chronyc"}


def _timedatectl(run: Runner) -> dict:
    out = run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"])
    answer = (out.stdout or "").strip().lower()
    if out.returncode != 0 or answer not in ("yes", "no"):
        return unknown()
    return {"synced": answer == "yes", "offset_s": None, "tool": "timedatectl"}


def _windows(run: Runner) -> dict:
    out = run(["w32tm", "/query", "/source"])
    source = (out.stdout or "").strip()
    if out.returncode != 0 or not source:
        return {"synced": False, "offset_s": None, "tool": "w32tm"}     # service de temps arrêté
    synced = not any(word in source.lower() for word in WINDOWS_FREE_RUNNING)
    return {"synced": synced, "offset_s": None, "tool": "w32tm"}
