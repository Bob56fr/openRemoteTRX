# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Première émission et liste de fin de l'installation express (lot E3, étape 562 ; cahier § 6.4, § 6.5).

Gardé par la station dans le fichier de l'installation express (`express-installation.json`, reminder.py) :
- `first_tx` : date de la première émission confirmée d'un client à distance ;
- `challenges` : les trois défis de sécurité, notés AUTOMATIQUEMENT par la passerelle quand ils arrivent vraiment
  (STOP pendant SA propre émission ; connexion fermée pendant SA propre émission ; émission refusée hors des bandes).
  Jamais cochés à la main : ils seront exigés avant l'utilisation hors de la maison (§ 9.1) ;
- `acks` : les points de la liste de fin que l'opérateur a lus (« C'est noté ») ;
- `finished` : date où toute la liste est faite ; plus rien n'est montré ensuite.

Rien ici n'agit sur le poste. Ne lève jamais : un fichier illisible = rien à montrer. Seulement pour une station
installée par l'installation express (fichier présent).
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from . import reminder

CHALLENGES = ("stop", "close", "band")
# Ordre de la liste de fin (§ 6.5). « compatible » seulement pour un poste potentiellement compatible.
ITEMS = ("bands", "compatible", "callsign", "rig_tot", "challenges", "alerts", "app", "remote")
ACKABLE = frozenset(ITEMS) - {"challenges"}           # les défis se font, ils ne se cochent pas
# Fréquences proposées pour la première émission, dans l'ordre : la première permise par la liste des bandes.
SUGGESTED_HZ = (28_500_000, 14_250_000, 7_150_000, 3_700_000, 145_500_000)
# Fréquences proposées pour le défi « hors bande » : la première qui n'est PAS dans la liste (refus attendu).
OUTSIDE_HZ = (10_000_000, 5_000_000, 15_000_000, 20_000_000)


def _today(today: dt.date | None) -> str:
    return (today or dt.date.today()).isoformat()


def _items(data: dict) -> tuple[str, ...]:
    return tuple(i for i in ITEMS if i != "compatible" or data.get("category") == "compatible")


def _challenges(data: dict) -> dict:
    raw = data.get("challenges")
    return raw if isinstance(raw, dict) else {}


def _acks(data: dict) -> dict:
    raw = data.get("acks")
    return raw if isinstance(raw, dict) else {}


def done_items(data: dict, cfg) -> dict[str, bool]:
    """Chaque point de la liste : fait ou non. Indicatif et alertes comptent aussi s'ils sont réglés."""
    acks, challenges = _acks(data), _challenges(data)
    out = {}
    for item in _items(data):
        if item == "challenges":
            out[item] = all(challenges.get(c) for c in CHALLENGES)
        elif item == "callsign":
            out[item] = bool(acks.get(item) or getattr(getattr(cfg, "journal", None), "callsign", ""))
        elif item == "alerts":
            out[item] = bool(acks.get(item) or getattr(getattr(cfg, "supervisor", None), "notify_url", ""))
        else:
            out[item] = bool(acks.get(item))
    return out


def suggest(cfg) -> dict | None:
    """Fréquence et mode proposés pour la première émission : une fréquence permise par la liste, le premier mode
    d'émission imposé par la station (mode données d'un Icom) sinon la BLU haute. None si aucune ne convient."""
    hz = next((f for f in SUGGESTED_HZ if cfg.tx_allowed(f)), None)
    if hz is None:
        return None
    modes = list(getattr(cfg.rig, "tx_modes", None) or [])
    return {"hz": hz, "mode": modes[0] if modes else ("FM" if hz > 100_000_000 else "USB")}


def outside(cfg) -> int | None:
    """Fréquence hors de la liste des bandes pour le défi « hors bande » ; None si toutes sont permises."""
    return next((f for f in OUTSIDE_HZ if not cfg.tx_allowed(f)), None)


def view(state_dir: Path, cfg) -> dict | None:
    """Message « express » envoyé à un opérateur ; None sans installation express ou liste finie."""
    data = reminder.read(Path(state_dir))
    if data is None or data.get("finished"):
        return None
    challenges = _challenges(data)
    done = done_items(data, cfg)
    return {"type": "express", "category": str(data.get("category", "")), "model": data["model"],
            "name": str(data.get("name", "")), "first_tx": bool(data.get("first_tx")),
            "challenges": {c: bool(challenges.get(c)) for c in CHALLENGES},
            "items": [{"id": i, "done": done[i]} for i in done], "suggest": suggest(cfg), "outside_hz": outside(cfg),
            "bands": len(cfg.bands), "finished": False}


def _finish_if_done(data: dict, cfg, today: dt.date | None) -> None:
    if all(done_items(data, cfg).values()):
        data["finished"] = _today(today)


def record(state_dir: Path, kind: str, cfg, today: dt.date | None = None) -> bool:
    """Note la première émission (`first_tx`) ou un défi réussi ; vrai si le fichier a changé."""
    data = reminder.read(Path(state_dir))
    if data is None or data.get("finished"):
        return False
    if kind == "first_tx":
        if data.get("first_tx"):
            return False
        data["first_tx"] = _today(today)
    elif kind in CHALLENGES:
        challenges = _challenges(data)
        if challenges.get(kind):
            return False
        data["challenges"] = {**challenges, kind: _today(today)}
    else:
        return False
    _finish_if_done(data, cfg, today)
    return reminder._write(Path(state_dir), data)


def ack(state_dir: Path, item: str, cfg, today: dt.date | None = None) -> bool:
    """L'opérateur a lu un point de la liste ; faux si le point n'existe pas ou ne se coche pas."""
    data = reminder.read(Path(state_dir))
    if data is None or item not in ACKABLE or item not in _items(data):
        return False
    if data.get("finished") or _acks(data).get(item):
        return True
    data["acks"] = {**_acks(data), item: _today(today)}
    _finish_if_done(data, cfg, today)
    return reminder._write(Path(state_dir), data)
