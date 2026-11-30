# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Arrêt ou redémarrage de l'ORDINATEUR de la station (openRemoteTRX Console, menus 1.5 et 1.6, étape 417).

La console pose les questions, montre le décompte de 5 s (annulable), puis lance CE programme DÉTACHÉ d'elle :
Debian / Pi par `systemd-run` (service à part, survit à l'arrêt de la station et de la console web), Windows par un
processus détaché (la console web y est un enfant du superviseur, arrêté en route). Il :

  1. relit l'état publié par la passerelle : émission en cours (station ou micro du poste) = abandon, rien n'est
     arrêté (la station ne coupe jamais un opérateur sur place) ;
  2. dépose la demande `host-shutdown.json` : la passerelle prévient chaque terminal connecté (`bye host_poweroff` /
     `host_reboot`) avant de fermer sa connexion ;
  3. arrête la station comme le menu 1.2 (retour en réception, arrêt PROPRE : pas d'alerte ORT-8030 au démarrage) ;
  4. éteint le TRX si demandé (`[power]` en service, menu 2.8 ; même commande que l'essai du menu 2.8, station
     arrêtée) : un échec n'empêche pas l'arrêt de l'ordinateur (poste laissé allumé, en réception) et est dit dans
     l'alerte ;
  5. envoie l'alerte ntfy ORT-8032 (arrêt) ou ORT-8033 (redémarrage) ;
  6. arrête ou redémarre le système sans tenir compte des inhibiteurs de la session de bureau
     (`systemctl poweroff|reboot --check-inhibitors=no`), sous Windows `shutdown /s|/r /f` (applications fermées
     sans attendre).
Il ne peut jamais déclencher une émission : il ne fait que couper.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from . import config as cfgmod
from .crashguard import guarded
from .errors import codes

IS_WINDOWS = sys.platform == "win32"
ACTIONS = ("poweroff", "reboot")
REQUEST_FILE = "host-shutdown.json"        # lu par la passerelle (gateway/access_watch.py)
BYE_WAIT_S = 2.5                           # le temps que la passerelle prévienne les terminaux (relue chaque seconde)
STATUS_FRESH_S = 10.0
WINDOWS_SAFETY_S = 90                      # Windows : arrêt programmé d'avance, au cas où ce programme serait tué
TARGET = "trx-remote.target"


def request_bytes(action: str, now: float | None = None) -> bytes:
    return json.dumps({"id": action, "at": time.time() if now is None else now}).encode("utf-8")


def transmitting(cfg: cfgmod.Config, *, clock: Callable[[], float] = time.time) -> bool:
    """Émission en cours d'après l'état de la passerelle (station ou micro du poste) ; état illisible = oui."""
    path = Path(cfg.supervisor.status_path)
    try:
        if not path.exists() or clock() - path.stat().st_mtime > STATUS_FRESH_S:
            return False                              # passerelle arrêtée : pas d'émission de la station
        status = json.loads(path.read_text(encoding="utf-8"))
        state, keyed = status.get("ptt", {}).get("state", "RX"), status.get("rig", {}).get("ptt")
    except (OSError, ValueError, AttributeError):
        return True
    return state != "RX" or keyed is True


def system_command(action: str, windows: bool = IS_WINDOWS, delay_s: int = 0) -> list[str]:
    if windows:
        return ["shutdown", "/s" if action == "poweroff" else "/r", "/f", "/t", str(delay_s),
                "/c", "openRemoteTRX Console"]
    return ["systemctl", action, "--check-inhibitors=no"]


def station_stop_command(config: Path, python: str, windows: bool = IS_WINDOWS) -> list[str]:
    if windows:
        return [python, "-m", "trxstation.supervisor.main", "--config", str(config), "--stop"]
    return ["systemctl", "stop", TARGET]


class HostPower:
    def __init__(self, config: Path, action: str, *, rig_off: bool = False, origin: str = "",
                 run: Callable[[list[str]], int] | None = None, sleep: Callable[[float], None] = time.sleep,
                 say: Callable[[str], None] = print, windows: bool = IS_WINDOWS, python: str | None = None,
                 alert: Callable[[cfgmod.Config, str, dict], None] | None = None,
                 switch_off_rig: Callable[[cfgmod.Config], str] | None = None, from_app: bool = False) -> None:
        if action not in ACTIONS:
            raise ValueError(action)
        self.config, self.action, self.rig_off, self.origin = config, action, rig_off, origin or "openRemoteTRX Console"
        self.run_ = run or (lambda cmd: subprocess.call(cmd))
        self.sleep, self.say, self.windows = sleep, say, windows
        if python is None:
            from .packaging import python_executable
            python = python_executable(windowed=False)
        self.python = python
        self.alert_ = alert or send_alert
        self.switch_off_rig = switch_off_rig or rig_switch_off
        self.from_app = from_app                       # demandé depuis l'application (étape 429) : alerte ORT-8034

    def run(self) -> int:
        cfg = None
        try:
            cfg = cfgmod.load(self.config) if self.config.exists() else None
        except (OSError, cfgmod.ConfigError) as exc:
            self.say(f"station.toml illisible ({exc}) : arrêt de l'ordinateur sans les étapes de la station")
        if cfg is not None and transmitting(cfg):
            self.say("Émission en cours : arrêt de l'ordinateur ABANDONNÉ, rien n'a été arrêté")
            return 1
        if self.windows:                                 # filet : l'arrêt aura lieu même si ce programme est tué
            self.run_(system_command(self.action, True, WINDOWS_SAFETY_S))
        rig = "laissé allumé (extinction non demandée)"
        if cfg is not None:
            state_dir = Path(cfg.supervisor.state_dir)
            from . import screen_notice                  # écran d'état USB : message d'arrêt (étape 431)
            screen_notice.write(state_dir, self.action, origin=self.origin)
            try:
                state_dir.mkdir(parents=True, exist_ok=True)
                (state_dir / REQUEST_FILE).write_bytes(request_bytes(self.action))
                self.sleep(BYE_WAIT_S)
            except OSError as exc:
                self.say(f"terminaux non prévenus ({exc})")
            if transmitting(cfg):                       # prise d'émission au micro du poste pendant l'attente
                self.say("Émission en cours : arrêt de l'ordinateur ABANDONNÉ, rien n'a été arrêté")
                if self.windows:
                    self.run_(["shutdown", "/a"])
                self._forget_request(cfg)
                return 1
            code = self.run_(station_stop_command(self.config, self.python, self.windows))
            self.say("station arrêtée" if code == 0 else f"arrêt de la station : code {code}")
            self._forget_request(cfg)
            if self.rig_off:
                rig = self.switch_off_rig(cfg)
            try:
                self.alert_(cfg, "app_poweroff" if self.from_app and self.action == "poweroff" else self.action,
                            {"origine": self.origin, "poste": rig})
            except Exception as exc:                    # pas de réseau : l'arrêt continue
                self.say(f"alerte non envoyée ({exc})")
        if self.windows:
            self.run_(["shutdown", "/a"])
        return self.run_(system_command(self.action, self.windows))

    def _forget_request(self, cfg: cfgmod.Config) -> None:
        try:
            (Path(cfg.supervisor.state_dir) / REQUEST_FILE).unlink(missing_ok=True)
        except OSError:
            pass


def rig_switch_off(cfg: cfgmod.Config) -> str:
    """Extinction du TRX, station arrêtée (port libre) : `power_trial.switch_off` (retour en réception d'abord)."""
    from .power_trial import switch_off
    return switch_off(cfg)


def send_alert(cfg: cfgmod.Config, action: str, fields: dict) -> None:
    from .supervisor import notify
    if not cfg.supervisor.notify_url:
        return
    sender = notify.Notifier(cfg.supervisor.notify_url, threaded=False, min_interval_s=0,
                             lang=cfg.supervisor.notify_lang)
    code = {"poweroff": codes.ORT_8032, "app_poweroff": codes.ORT_8034}.get(action, codes.ORT_8033)
    sender.alert(code, **fields)


@guarded("trx-host-power")
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="trx-host-power")
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--action", choices=ACTIONS, required=True)
    ap.add_argument("--eteindre-trx", action="store_true")
    ap.add_argument("--origine", default="")
    ap.add_argument("--depuis-application", action="store_true")
    args = ap.parse_args(argv)
    return HostPower(args.config, args.action, rig_off=args.eteindre_trx, origin=args.origine[:80],
                     from_app=args.depuis_application).run()


if __name__ == "__main__":
    raise SystemExit(main())
