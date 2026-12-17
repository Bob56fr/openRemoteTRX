# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Premier démarrage de l'image Raspberry Pi (installation express, lot E5a, étape 568 ; cahier § 7.2).

    python -m trxstation.express.firstboot boot     trx-firstboot.service (root, une fois) : droits du compte créé
                                                    par Raspberry Pi Imager, puis mise à jour signée de la station
    python -m trxstation.express.firstboot finish   ExecStopPost de trx-express.service (root) : la configuration
                                                    écrite par la page d'installation passe dans /etc/trx-remote,
                                                    puis la station démarre

Aucune émission possible pendant le premier démarrage : sans station.toml, aucun service de la station ne tourne
(ConditionPathExists de leurs units) ; la mise à jour est refusée dès qu'une configuration existe. Une image ancienne
reste ainsi utilisable longtemps : elle installe d'abord la dernière version signée. Rien ne bloque le démarrage :
une étape qui échoue est notée et le démarrage continue (réseau absent = nouvel essai au démarrage suivant).
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from .. import __version__

CONF = Path("/etc/trx-remote/station.toml")
STATE_DIR = Path("/var/lib/trx-remote")
DONE_MARK = STATE_DIR / "premier-demarrage.fait"
EXPRESS_OUTPUT = STATE_DIR / "express" / "station.toml"    # écrite par la page (compte trx), voir trx-express.service
SERVICE_GROUP = "trx"
OPERATOR_GROUPS = ("trx", "dialout", "audio", "plugdev", "systemd-journal")   # comme install.sh (TARGET_USER)
TARGET = "trx-remote.target"
PASSWD = Path("/etc/passwd")
Run = Callable[[list[str]], int]

# Résultats de la mise à jour
CONFIGURED, OFFLINE, LATEST, UPDATED, FAILED = "configured", "offline", "latest", "updated", "failed"


def _run(cmd: list[str]) -> int:
    try:
        return subprocess.run(cmd, timeout=1800, check=False).returncode
    except (OSError, subprocess.SubprocessError):
        return 127


def operator_accounts(passwd: str) -> list[str]:
    """Comptes de personnes (uid 1000 à 59999, vrai shell, dossier dans /home) : celui créé par Raspberry Pi Imager."""
    users = []
    for line in passwd.splitlines():
        parts = line.split(":")
        if len(parts) < 7:
            continue
        name, uid, home, shell = parts[0], parts[2], parts[5], parts[6]
        if (uid.isdigit() and 1000 <= int(uid) < 60000 and home.startswith("/home/")
                and not shell.endswith(("nologin", "false"))):
            users.append(name)
    return users


def add_groups(users: list[str], run: Run = _run, *, group_exists: Callable[[str], bool] | None = None) -> list[str]:
    """Ajoute chaque compte aux groupes de la station (ports série, son, configuration, journaux). Rend les comptes
    réglés."""
    def exists(name: str) -> bool:
        try:
            import grp                                    # Linux seulement
            grp.getgrnam(name)
            return True
        except (ImportError, KeyError):
            return False
    present = [g for g in OPERATOR_GROUPS if (group_exists or exists)(g)]
    done = []
    for user in users:
        if present and run(["usermod", "-aG", ",".join(present), user]) == 0:
            done.append(user)
    return done


def self_update(*, conf: Path = CONF, run: Run = _run, check=None, installed: str = __version__,
                python: str = sys.executable) -> str:
    """Dernière version signée installée avant la première configuration. Jamais avec une configuration en place."""
    if conf.exists():
        return CONFIGURED
    if check is None:
        from ..update import check as chk
        check = chk.check
    state = check(installed=installed, allow_prerelease=False)
    if not state.ok:
        return OFFLINE
    if state.release is None:
        return LATEST
    code = run([python, "-m", "trxstation.update.apply", "--premier-demarrage", "install",
                "--version", state.release.version])
    return UPDATED if code == 0 else FAILED


def boot(*, passwd: Path = PASSWD, conf: Path = CONF, mark: Path = DONE_MARK, run: Run = _run, check=None,
         say: Callable[[str], None] = print, group_exists: Callable[[str], bool] | None = None) -> int:
    users = add_groups(operator_accounts(passwd.read_text(encoding="utf-8", errors="replace")), run,
                       group_exists=group_exists)
    say(f"comptes réglés pour la station : {', '.join(users) or 'aucun'}")
    try:
        result = self_update(conf=conf, run=run, check=check)
    except Exception as exc:                              # noqa: BLE001  (le démarrage ne s'arrête jamais ici)
        say(f"mise à jour du premier démarrage impossible : {exc}")
        result = FAILED
    say(f"mise à jour du premier démarrage : {result}")
    if result in (CONFIGURED, LATEST, UPDATED):          # réseau absent ou échec : nouvel essai au prochain démarrage
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(f"{result}\n", encoding="utf-8")
    return 0


def finish(*, source: Path = EXPRESS_OUTPUT, conf: Path = CONF, run: Run = _run, group: str = SERVICE_GROUP,
           say: Callable[[str], None] = print) -> int:
    """Configuration écrite par la page : copiée dans /etc/trx-remote (root:trx, 0640), retirée de l'état, puis
    station démarrée. Rien si la page s'est arrêtée sans l'écrire ou si une configuration existe déjà."""
    if not source.is_file():
        say("page d'installation arrêtée sans configuration : rien à faire")
        return 0
    if conf.exists():
        say(f"{conf} existe déjà : configuration de la page laissée dans {source}")
        return 0
    conf.parent.mkdir(parents=True, exist_ok=True)
    tmp = conf.with_name(conf.name + ".nouveau")
    shutil.copyfile(source, tmp)
    try:
        import grp
        os.chown(tmp, 0, grp.getgrnam(group).gr_gid)
    except (ImportError, AttributeError, KeyError, PermissionError):
        pass                                              # essai hors image (tests) : droits laissés tels quels
    os.chmod(tmp, 0o640)
    os.replace(tmp, conf)
    source.unlink()
    say(f"configuration installée : {conf}")
    if run(["systemctl", "start", "--no-block", TARGET]) != 0:
        say(f"démarrage de {TARGET} impossible : openRemoteTRX Console, menu 1.1")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="trx-firstboot", description="Premier démarrage de l'image Raspberry Pi")
    ap.add_argument("action", choices=("boot", "finish"))
    args = ap.parse_args(argv)
    if not sys.platform.startswith("linux") or os.geteuid() != 0:
        print("Premier démarrage : Linux, en administrateur seulement.", file=sys.stderr)
        return 2
    return boot() if args.action == "boot" else finish()


if __name__ == "__main__":
    raise SystemExit(main())
