# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Tableau des stations suivies (monitoring, lot 2 de « l'aidant de plusieurs stations », étape 643).

Une ligne par station AIDÉE (liaison `receiver` de ce côté) : état de la liaison, âge des dernières nouvelles, code
le plus grave des 24 dernières heures, assistance en cours, suivi du rapport de dépannage. Calcul pur, sans réseau
ni fichier : il lit la vue du moteur (`Engine.view()`, recopiée dans `monlink/status.json`) et sert à la fois au
menu 6.5 de la console (version texte) et à la page dédiée de la console web. Lecture seule : rien ici ne commande
une station.
"""
from __future__ import annotations

from .profiles import SEVERITIES

WORST_WINDOW_S = 24 * 3600            # « code le plus grave » : événements reçus pendant les 24 dernières heures
WORST_DEPTH = 200                     # événements relus au plus par station pour le trouver
# Niveau d'une ligne (couleur dans la page, ordre du tableau) : le plus grave d'abord.
LEVELS = ("bad", "warn", "ok", "idle")
SEVERITY_LEVEL = {"critique": "bad", "erreur": "bad", "avertissement": "warn", "info": "ok"}
REPORT_LEVEL = {"failed": "warn", "expired": "warn", "refused": "warn"}


def severity_rank(gravite: object) -> int:
    """Rang d'une gravité (info = 0 … critique = 3) ; inconnue = -1 (jamais retenue comme la plus grave)."""
    return SEVERITIES.index(gravite) if gravite in SEVERITIES else -1


def worst_event(rows: list[dict], now: float, window_s: float = WORST_WINDOW_S) -> dict | None:
    """Événement le plus grave reçu depuis `window_s` (lignes `store.recent`, du plus récent au plus ancien) ; à
    gravité égale, le plus récent. None = rien de connu dans la fenêtre."""
    best: dict | None = None
    best_rank = -1
    for row in rows:
        at = row.get("at")
        content = row.get("content") if isinstance(row.get("content"), dict) else {}
        if not isinstance(at, (int, float)) or now - at > window_s:
            continue
        rank = severity_rank(content.get("gravite"))
        if rank > best_rank:
            best_rank = rank
            best = {"code": str(content.get("code") or "?")[:16], "gravite": content["gravite"],
                    "titre": str(content.get("titre") or content.get("message") or "")[:120], "age_s": max(0, int(now - at))}
    return best


def row_level(link: dict) -> str:
    """Couleur d'une station suivie : rouge = muette ou code grave, orange = avertissement ou rapport à refaire,
    gris = pas encore confirmée ou en pause, vert sinon."""
    if link.get("silent"):
        return "bad"
    if link.get("state") != "active" or link.get("paused"):
        return "idle"
    worst = link.get("worst") if isinstance(link.get("worst"), dict) else None
    level = SEVERITY_LEVEL.get(worst.get("gravite"), "ok") if worst else "ok"
    job = link.get("report_job") if isinstance(link.get("report_job"), dict) else None
    if level == "ok" and job and job.get("state") in REPORT_LEVEL:
        level = REPORT_LEVEL[job["state"]]
    return level


def board(status: dict | None) -> list[dict]:
    """Lignes du tableau, les stations qui vont le plus mal d'abord, puis par pseudo. Chaque ligne : `peer`,
    `pseudo`, `state` (confirm / active), `paused`, `silent`, `age_s` (None = jamais de nouvelles), `worst`
    (dict ou None), `assist_left_s` (0 = pas d'assistance en cours), `report` (suivi `report_job` ou None),
    `reports` (rapports reçus gardés) et `level` (bad / warn / ok / idle)."""
    links = (status or {}).get("links") if isinstance((status or {}).get("links"), list) else []
    rows = []
    for link in links:
        if not isinstance(link, dict) or link.get("role") != "receiver":
            continue
        age = link.get("last_rx_age")
        worst = link.get("worst") if isinstance(link.get("worst"), dict) else None
        job = link.get("report_job") if isinstance(link.get("report_job"), dict) else None
        rows.append({"peer": str(link.get("peer") or ""), "pseudo": str(link.get("pseudo") or "?"),
                     "state": link.get("state"), "paused": bool(link.get("paused")),
                     "silent": bool(link.get("silent")), "age_s": int(age) if isinstance(age, (int, float)) else None,
                     "worst": worst, "assist_left_s": max(0, int(link.get("assist_left_s") or 0)),
                     "report": job, "reports": int(link.get("reports") or 0), "level": row_level(link)})
    rows.sort(key=lambda r: (LEVELS.index(r["level"]),
                             -severity_rank((r["worst"] or {}).get("gravite")), r["pseudo"].lower()))
    return rows
