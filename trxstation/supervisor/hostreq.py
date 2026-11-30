# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Demande d'arrêt du PC déposée par la passerelle (étape 429, arrêt depuis l'application, administrateurs seulement).

La passerelle (compte `trx`) a vérifié : administrateur, aucune émission, TRX éteint ou absent, carte filaire avec
Wake-on-LAN armé ; elle dépose `host-poweroff-request.json` dans le dossier d'état. Le superviseur (root sous Debian)
la lit à chaque tour, l'efface, refuse une demande trop ancienne ou mal formée, puis lance l'arrêt du menu 1.5
(`trxstation/host_power.py`, DÉTACHÉ : il arrête la station, donc ce superviseur) qui revérifie l'émission.
Ce canal ne peut qu'éteindre l'ordinateur : jamais une émission.
"""
from __future__ import annotations

import json
import logging
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)
REQUEST_FILE = "host-poweroff-request.json"     # même nom que gateway/host_shutdown.py (test)
MAX_AGE_S = 30.0
RIG_TEXT = {"off": "éteint", "absent": "absent de l'USB", "switched_off": "éteint par la station"}


def command(config: Path, python: str, by: str, rig: str, windows: bool = sys.platform == "win32") -> list[str]:
    cmd = [python, "-m", "trxstation.host_power", "--config", str(config), "--action", "poweroff",
           "--origine", f"l'application ({by})"[:80], "--depuis-application"]
    if windows:
        return cmd
    return ["systemd-run", "--quiet", "--collect", f"--unit=trx-host-power-{int(time.time())}", *cmd]


def take(path: Path, now: float) -> dict | None:
    """Demande lue puis effacée ; None si absente, illisible ou trop ancienne."""
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    try:
        path.unlink()
    except OSError:
        pass
    try:
        data = json.loads(raw)
        at, by, rig = float(data["at"]), str(data["by"]), str(data["rig"])
    except (ValueError, KeyError, TypeError):
        log.info("demande d'arrêt du PC mal formée : ignorée")
        return None
    if abs(now - at) > MAX_AGE_S or rig not in RIG_TEXT:
        log.info("demande d'arrêt du PC trop ancienne ou invalide : ignorée")
        return None
    return {"by": by[:40], "rig": rig}


class HostRequests:
    def __init__(self, cfg, config_path: Path, *, launch: Callable[[list[str]], bool] | None = None,
                 wall: Callable[[], float] = time.time) -> None:
        self.path = Path(cfg.supervisor.state_dir) / REQUEST_FILE
        self.config_path, self.wall = Path(config_path), wall
        self.launch = launch or _launch
        self.launched = False

    def check(self) -> bool:
        """Vrai si l'arrêt vient d'être lancé. Jamais d'exception."""
        try:
            if self.launched or not self.path.exists():
                return False
            request = take(self.path, self.wall())
            if request is None:
                return False
            from ..packaging import python_executable
            ok = self.launch(command(self.config_path, python_executable(windowed=False), request["by"], request["rig"]))
            self.launched = ok
            log.info("arrêt du PC demandé depuis l'application par %s : %s", request["by"], "lancé" if ok else "ÉCHEC")
            return ok
        except Exception:
            log.debug("demande d'arrêt du PC : erreur", exc_info=True)
            return False


def _launch(cmd: list[str]) -> bool:
    if sys.platform == "win32":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        for extra in (getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0), 0):
            try:
                subprocess.Popen(cmd, creationflags=flags | extra, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, close_fds=True)
                return True
            except OSError:
                continue
        return False
    try:
        return subprocess.call(cmd, timeout=30) == 0
    except (OSError, subprocess.SubprocessError):
        return False
