# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Avis donnés à la connexion d'un opérateur d'après les réglages de menu LUS (ex-`spectrum/menus.py`, lot 1 neutre) :
par RÔLE, jamais par modèle. La station ne les écrit pas (lot 1).

Coupleur d'antenne (décision de l'utilisateur, 2026-11-19) : à distance, l'accord doit partir tout seul à la prise
d'émission sur une nouvelle fréquence (rôles `tuner_auto` et `tuner_ptt_start`). Source de la modulation
(`modulation_source`) : la voix de la station ne module en mode données que sur la valeur pour le distant."""
from __future__ import annotations

from . import load

TUNER_ROLES = ("tuner_auto", "tuner_ptt_start")


def tuner_check(model: int, values: dict | None) -> tuple[str, dict]:
    """(« » si les réglages sont bons, « tuner_settings » avec la liste à revoir, « tuner_unverified » avec la raison).
    `values` : identifiant du réglage -> valeur lue (None = illisible)."""
    known = load(model)
    settings = [known.by_role(role) for role in TUNER_ROLES]
    if not all(s is not None and s.remote is not None for s in settings):
        return "tuner_unverified", {"raison": "réglages de ce modèle pas encore relevés"}
    if not values:
        return "tuner_unverified", {"raison": "second port CI-V non réglé ou pas encore ouvert"}
    wrong = []
    for s in settings:
        value = values.get(s.id)
        if value is None:
            return "tuner_unverified", {"raison": f"{s.label} illisible"}
        if value != s.remote:
            wrong.append(f"{s.label} à mettre sur {s.name_of(s.remote)}")
    return ("tuner_settings", {"reglages": ", ".join(wrong)}) if wrong else ("", {})


def data_mod_check(model: int, values: dict | None) -> tuple[str, dict]:
    """(« data_mod » avec la valeur lue si la source de modulation n'est pas sur la valeur pour le distant, sinon « ») ;
    rien à dire si le modèle n'a pas ce réglage ou s'il n'a pas pu être lu (pas d'avis à chaque connexion sans port B)."""
    s = load(model).by_role("modulation_source")
    value = (values or {}).get(s.id) if s is not None else None
    if s is None or s.remote is None or value is None or value == s.remote:
        return "", {}
    return "data_mod", {"valeur": s.name_of(value), "attendu": s.name_of(s.remote)}


def has_modulation_source(model: int) -> bool:
    return load(model).by_role("modulation_source") is not None
