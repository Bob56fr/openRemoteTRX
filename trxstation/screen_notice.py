# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Messages de l'écran d'état USB (étape 431, demande de l'utilisateur du 2026-11-30) : avancement d'une mise à jour et
« Station TRX et ordinateur arrêtés » à l'arrêt, au lieu d'un état figé.

Un seul fichier, `<state_dir>/screen-notice.json`, écrit par ceux qui savent ce qui se passe :
  * `debian/install.sh` (root) à chaque étape « N/8 … » (`update`), à la fin (`update_done`), en cas d'abandon
    (`update_failed`) ;
  * `trxstation/host_power.py` (menus 1.5 / 1.6, arrêt depuis l'application) : `poweroff` / `reboot`.
Le tableau de bord (`trx-dashboard`) le lit : pendant une mise à jour il montre l'étape en cours ; à son propre arrêt,
il laisse le message d'arrêt (fichier, sinon l'arrêt du système vu par systemd). Bibliothèque standard seulement.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

NOTICE_FILE = "screen-notice.json"
KINDS = ("update", "update_done", "update_failed", "poweroff", "reboot")
# Montrés pendant que le tableau de bord tourne ; les messages d'arrêt ne servent qu'à l'image d'adieu (étape 432 :
# après un redémarrage, « Station TRX et ordinateur arrêtés » revenait 10 min à la place de l'état)
LIVE_KINDS = ("update", "update_done", "update_failed")
# « Mise à jour terminée » : 10 s, le temps de le lire (90 s faisait croire à un écran en retard sur la page, étape 436)
MAX_AGE_S = {"update": 1800.0, "update_done": 10.0, "update_failed": 900.0, "poweroff": 600.0, "reboot": 600.0}
STEP_RE = re.compile(r"^\s*(\d+)\s*/\s*(\d+)\s+(.*)$")


def path(state_dir) -> Path:
    return Path(state_dir) / NOTICE_FILE


def write(state_dir, kind: str, now: float | None = None, **fields) -> bool:
    """Écrit le message (remplace le précédent) ; faux si impossible. Jamais d'exception."""
    if kind not in KINDS:
        return False
    data = {"kind": kind, "at": time.time() if now is None else now,
            **{k: str(v)[:120] for k, v in fields.items() if v not in (None, "")}}
    target = path(state_dir)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, target)
        try:
            os.chmod(target, 0o644)           # écrit par root (installation, arrêt), lu par le compte du tableau de bord
        except OSError:
            pass
        return True
    except OSError:
        return False


def read(state_dir, now: float | None = None) -> dict | None:
    """Message encore valable (selon son âge et sa nature) ; None sinon."""
    try:
        data = json.loads(path(state_dir).read_text(encoding="utf-8"))
        kind, at = data["kind"], float(data["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    now = time.time() if now is None else now
    if kind not in KINDS or not (-60 <= now - at <= MAX_AGE_S[kind]):
        return None
    return {k: v for k, v in data.items() if isinstance(v, (str, int, float))}


def live(state_dir, now: float | None = None) -> dict | None:
    """Message à montrer à la place de l'état, tableau de bord en marche : mise à jour seulement."""
    notice = read(state_dir, now)
    return notice if notice is not None and notice["kind"] in LIVE_KINDS else None


def clear_shutdown(state_dir) -> bool:
    """Au démarrage du tableau de bord : un message d'arrêt est périmé (l'ordinateur a redémarré) ; vrai si effacé."""
    try:
        data = json.loads(path(state_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or data.get("kind") not in ("poweroff", "reboot"):
        return False
    try:
        path(state_dir).unlink()
        return True
    except OSError:
        return False


def system_stopping(run=subprocess.run) -> str:
    """« poweroff » / « reboot » si systemd arrête l'ordinateur (bouton, `poweroff`, menu 1.5…), sinon ""."""
    if not sys.platform.startswith("linux"):
        return ""
    try:
        state = run(["systemctl", "is-system-running"], capture_output=True, text=True, timeout=2).stdout.strip()
        if state != "stopping":
            return ""
        jobs = run(["systemctl", "list-jobs", "--no-legend"], capture_output=True, text=True, timeout=2).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    return "reboot" if "reboot.target" in jobs else "poweroff"


def final(state_dir, now: float | None = None, run=subprocess.run) -> dict | None:
    """Message à laisser sur l'écran quand le tableau de bord s'arrête : arrêt de l'ordinateur ou mise à jour."""
    notice = read(state_dir, now)
    if notice is not None and notice["kind"] in ("poweroff", "reboot", "update", "update_failed"):
        return notice
    stopping = system_stopping(run)
    if stopping:
        return {"kind": stopping, "at": time.time() if now is None else now}
    return None


def card(notice: dict) -> dict:
    """Textes de l'écran (français, comme le reste de l'écran) : title, lines, tone, progress (n, total) ou None."""
    kind = notice.get("kind")
    version = str(notice.get("version") or "")
    if kind == "update":
        m = STEP_RE.match(str(notice.get("text") or ""))
        step, total, text = (int(m.group(1)), int(m.group(2)), m.group(3)) if m else (0, 0, str(notice.get("text") or ""))
        lines = [f"openRemoteTRX {version}".strip()] if version else []
        lines.append(f"Étape {step}/{total}" if total else "En cours")
        if text:
            lines.append(text)
        lines.append("Ne pas éteindre l'ordinateur.")
        return {"title": "Mise à jour en cours", "lines": lines, "tone": "info",
                "progress": (step, total) if total else None}
    if kind == "update_done":
        return {"title": "Mise à jour terminée", "lines": [f"openRemoteTRX {version}".strip(), "La station redémarre."],
                "tone": "ok", "progress": (1, 1)}
    if kind == "update_failed":
        lines = ["La version précédente reste active."]
        if notice.get("text"):
            lines.insert(0, f"Étape : {notice['text']}")
        lines.append("Détails : openRemoteTRX Console, menu 6.2.")
        return {"title": "Mise à jour interrompue", "lines": lines, "tone": "warn", "progress": None}
    if kind == "reboot":
        return {"title": "Redémarrage de l'ordinateur", "lines": ["La station repart seule dans une minute environ."],
                "tone": "info", "progress": None}
    lines = []
    if notice.get("origin"):
        lines.append(f"Demandé par {notice['origin']}")
    lines.append("Rallumer : Wake-on-LAN (application, « Réveiller… ») ou bouton de l'ordinateur.")
    return {"title": "Station TRX et ordinateur arrêtés", "lines": lines, "tone": "off", "progress": None}
