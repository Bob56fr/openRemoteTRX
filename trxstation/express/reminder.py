# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Rappel des postes potentiellement compatibles (installation express, lot E1b, étape 560 ; cahier § 4.2).

L'installation express d'un poste COMPATIBLE (pas encore qualifié) laisse dans le dossier d'état la date
d'installation et le poste. Tant que l'opérateur n'a pas dit avoir envoyé son rapport, que le poste n'est pas devenu
qualifié dans la dernière liste connue et que les 3 mois après l'installation ne sont pas passés, un rappel est dû
UNE FOIS PAR SEMAINE à chaque destinataire : chaque compte opérateur à sa connexion (page, application), l'alerte du
téléphone (vérification quotidienne des mises à jour), la console (son propre fichier de préférences). Jamais pendant
une émission (vérifié par l'appelant). Pas de « Ne plus me rappeler » (décision 20). Ne lève jamais : un fichier
illisible = pas de rappel.
"""
from __future__ import annotations

import calendar
import datetime as dt
import json
import os
from dataclasses import dataclass
from pathlib import Path

from . import RigList

FILE_NAME = "express-installation.json"
FORMAT = 1
MONTHS = 3
EVERY_DAYS = 7
ALERT = "@alerte"                      # destinataire « alerte du téléphone » (un compte ne commence jamais par @)


@dataclass(frozen=True)
class Status:
    model: int
    name: str
    until: dt.date                     # dernier jour du rappel
    last: bool                         # plus de rappel la semaine suivante


def add_months(day: dt.date, months: int) -> dt.date:
    year, month = divmod(day.month - 1 + months, 12)
    year, month = day.year + year, month + 1
    return dt.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _date(text: object) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(text))
    except ValueError:
        return None


def read(state_dir: Path) -> dict | None:
    try:
        data = json.loads((Path(state_dir) / FILE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("format") != FORMAT or _date(data.get("installed")) is None:
        return None
    if not isinstance(data.get("model"), int) or not isinstance(data.get("shown", {}), dict):
        return None
    return data


def dumps(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1) + "\n"


def _write(state_dir: Path, data: dict) -> bool:
    try:
        Path(state_dir).mkdir(parents=True, exist_ok=True)
        tmp = Path(state_dir) / (FILE_NAME + ".tmp")
        tmp.write_text(dumps(data), encoding="utf-8")
        os.chmod(tmp, 0o644)                              # lu par la console (compte de l'opérateur, groupe trx)
        if hasattr(os, "geteuid") and os.geteuid() == 0:  # installation lancée en root : fichier rendu au compte de
            folder = os.stat(state_dir)                   # la station, qui note les rappels montrés
            os.chown(tmp, folder.st_uid, folder.st_gid)
        os.replace(tmp, Path(state_dir) / FILE_NAME)
        return True
    except OSError:
        return False


def record_install(state_dir: Path, model: int, name: str, category: str, today: dt.date) -> bool:
    """Écrit par `trx-setup --express` après la configuration ; une installation refaite repart de ce jour."""
    return _write(state_dir, {"format": FORMAT, "installed": today.isoformat(), "model": int(model), "name": name,
                              "category": category, "report_sent": "", "shown": {}})


def report_sent_text(state_dir: Path, today: dt.date) -> str | None:
    """Contenu du fichier une fois le rapport déclaré envoyé ; None sans installation express. La console l'écrit
    avec les droits d'administration (dossier d'état du compte de la station)."""
    data = read(state_dir)
    if data is None:
        return None
    return dumps({**data, "report_sent": today.isoformat()})


def mark_report_sent(state_dir: Path, today: dt.date) -> bool:
    """L'opérateur a envoyé son rapport (menu 6.3) : plus aucun rappel."""
    data = read(state_dir)
    if data is None:
        return False
    data["report_sent"] = today.isoformat()
    return _write(state_dir, data)


def status(state_dir: Path, today: dt.date, rig_list: RigList | None = None) -> Status | None:
    """Rappel en cours (quel que soit le destinataire) ; None si aucun. `rig_list` : dernière liste connue, où le
    poste a pu devenir qualifié (rapport d'un autre opérateur)."""
    data = read(state_dir)
    if data is None or data.get("category") != "compatible" or data.get("report_sent"):
        return None
    installed = _date(data["installed"])
    until = add_months(installed, MONTHS) - dt.timedelta(days=1)
    if not installed <= today <= until:
        return None
    if rig_list is not None:
        listed = rig_list.find(data["model"])
        if listed is not None and listed.category == "qualifie":
            return None
    return Status(data["model"], str(data.get("name", "")), until, today + dt.timedelta(days=EVERY_DAYS) > until)


def due(state_dir: Path, who: str, today: dt.date) -> bool:
    """Le rappel de la semaine n'a pas encore été montré à `who` (compte, ou ALERT)."""
    data = read(state_dir)
    if data is None:
        return False
    last = _date(data["shown"].get(who, ""))
    return last is None or (today - last).days >= EVERY_DAYS


def shown(state_dir: Path, who: str, today: dt.date) -> bool:
    data = read(state_dir)
    if data is None:
        return False
    data["shown"] = {**data["shown"], who: today.isoformat()}
    return _write(state_dir, data)


def console_due(last_shown: str, today: dt.date) -> bool:
    """Même règle pour la console, dont la date vient de ses préférences."""
    last = _date(last_shown) if last_shown else None
    return last is None or (today - last).days >= EVERY_DAYS


def kept_list(state_dir: Path) -> RigList | None:
    """Dernière liste connue SANS réseau (copie livrée ou liste gardée par la vérification quotidienne)."""
    from .fetch import current
    try:
        return current(Path(state_dir), download=False).rig_list
    except Exception:                                     # copie livrée illisible : on ne bloque pas le rappel
        return None


def take(state_dir: Path, who: str, today: dt.date) -> Status | None:
    """Rappel de la semaine pour `who`, noté comme montré ; None si rien à montrer. La liste (vérification de sa
    signature) n'est relue que si le rappel est dû."""
    if status(state_dir, today) is None or not due(state_dir, who, today):
        return None
    result = status(state_dir, today, kept_list(state_dir))
    if result is None or not shown(state_dir, who, today):
        return None                                       # date non notée : rien plutôt qu'un rappel à chaque fois
    return result


def code_of(result: Status) -> str:
    """Code du catalogue : rappel de la semaine, ou dernier rappel."""
    from ..errors import codes
    return codes.ORT_9025 if result.last else codes.ORT_9024


def alert_once_a_week(cfg, today: dt.date, *, transmitting: bool, notifier=None) -> bool:
    """Alerte du téléphone (vérification quotidienne) : seulement si les alertes sont réglées, jamais pendant une
    émission, une fois par semaine. Vrai si elle est partie."""
    if not cfg.supervisor.notify_url or transmitting:
        return False
    result = take(Path(cfg.supervisor.state_dir), ALERT, today)
    if result is None:
        return False
    if notifier is None:
        from ..supervisor.notify import Notifier
        notifier = Notifier(cfg.supervisor.notify_url, lang=cfg.supervisor.notify_lang, threaded=False,
                            min_interval_s=0)
    return bool(notifier.alert(code_of(result), poste=result.name or str(result.model), fin=result.until.isoformat()))
