# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Verrou anti-veille du superviseur (étape 421, décision de l'utilisateur du 2026-11-30) : tant que la station tourne,
l'ordinateur ne se met pas en veille de lui-même.

- Linux : `systemd-inhibit --what=sleep:idle:handle-lid-switch --mode=block` tenu par un petit processus enfant qui
  s'arrête seul quand le superviseur disparaît (boucle `kill -0` sur son numéro) : jamais de verrou orphelin ;
- Windows : `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` sur le fil du superviseur (veille sur
  inactivité empêchée ; une mise en veille demandée à la main reste possible).

Ne touche ni au poste ni à l'émission ; ne lève JAMAIS d'exception vers le superviseur (pas d'outil = pas de verrou).
Témoin `<state_dir>/anti-veille.json` (`since`, `seen` rafraîchi chaque minute, `how`) lu par `hostcheck` : la ligne
« Démarrage et veille » du tableau de bord dit alors « veille bloquée par la station ».
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from ..hostcheck import ANTISLEEP_FILE

log = logging.getLogger("trx.supervisor.antisleep")

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
REFRESH_S = 60.0
RETRY_S = 300.0


class AntiSleep:
    def __init__(self, state_dir: str | Path, *, platform: str = sys.platform, popen=subprocess.Popen,
                 which=shutil.which, clock=time.time, set_state=None, pid: int | None = None) -> None:
        self.marker = Path(state_dir) / ANTISLEEP_FILE
        self.platform, self.popen, self.which, self.clock = platform, popen, which, clock
        self.set_state = set_state                  # Windows : SetThreadExecutionState (remplacé dans les tests)
        self.pid = pid or os.getpid()
        self.proc = None
        self.how = ""
        self.since = 0.0
        self._refreshed = -1e18
        self._tried = -1e18

    # ------------------------------------------------------------ verrou
    def _take(self) -> bool:
        self._tried = self.clock()
        if self.platform.startswith("linux"):
            tool = self.which("systemd-inhibit")
            if tool is None:
                return False
            watch = f"while kill -0 {self.pid} 2>/dev/null; do sleep 20; done"
            self.proc = self.popen([tool, "--what=sleep:idle:handle-lid-switch", "--who=openRemoteTRX",
                                    "--why=station en service", "--mode=block", "sh", "-c", watch],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.how = "systemd-inhibit"
            return True
        if self.platform == "win32":
            setter = self.set_state
            if setter is None:
                import ctypes
                setter = ctypes.windll.kernel32.SetThreadExecutionState
            if not setter(ES_CONTINUOUS | ES_SYSTEM_REQUIRED):
                return False
            self.set_state = setter
            self.how = "SetThreadExecutionState"
            return True
        return False

    def held(self) -> bool:
        if self.how == "systemd-inhibit":
            return self.proc is not None and self.proc.poll() is None
        return bool(self.how)

    def start(self) -> None:
        try:
            if self._take():
                self.since = self.clock()
                self._write()
                log.info("verrou anti-veille pris (%s)", self.how)
            else:
                log.info("verrou anti-veille indisponible sur ce système : veille possible")
        except Exception as exc:                     # jamais de panne du superviseur pour ce verrou
            log.info("verrou anti-veille non pris (%s : %s)", type(exc).__name__, exc)
            self.how, self.proc = "", None

    def maintain(self) -> None:
        """À chaque tour : témoin rafraîchi chaque minute ; verrou repris (5 min au plus tôt) si l'outil s'est arrêté."""
        try:
            now = self.clock()
            if self.held():
                if now - self._refreshed >= REFRESH_S:
                    self._write()
                return
            if self.how:
                log.info("verrou anti-veille perdu : nouvel essai")
                self.how, self.proc = "", None
                self._remove()
            if now - self._tried >= RETRY_S and self._take():
                self.since = now
                self._write()
        except Exception as exc:
            log.info("verrou anti-veille : %s", exc)

    def stop(self) -> None:
        try:
            if self.proc is not None and self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(5)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            if self.how == "SetThreadExecutionState" and self.set_state is not None:
                self.set_state(ES_CONTINUOUS)        # veille de nouveau permise
        except Exception as exc:
            log.info("verrou anti-veille non rendu proprement : %s", exc)
        self.how, self.proc = "", None
        self._remove()

    # ------------------------------------------------------------ témoin
    def _write(self) -> None:
        self._refreshed = self.clock()
        try:
            self.marker.parent.mkdir(parents=True, exist_ok=True)
            self.marker.write_text(json.dumps({"since": int(self.since), "seen": int(self._refreshed),
                                               "how": self.how}), encoding="utf-8")
            os.chmod(self.marker, 0o644)             # lu par le compte de la console
        except OSError:
            pass

    def _remove(self) -> None:
        try:
            self.marker.unlink()
        except OSError:
            pass
