# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Liste des postes à utiliser (installation express, lot E1a, étape 558 ; cahier § 4.1).

La plus récente des listes VALIDES : copie de secours livrée avec la station, liste gardée d'un téléchargement
précédent (revérifiée à chaque lecture), liste publiée téléchargée maintenant. Une liste téléchargée n'est retenue que
si sa signature (clé des mises à jour) est bonne et que son numéro dépasse celui des autres ; elle est alors gardée
dans le dossier d'état. Sans Internet ou à la moindre anomalie : la meilleure liste déjà connue, jamais une erreur.
"""
from __future__ import annotations

import os
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import LIST_NAME, MAX_LIST_BYTES, ExpressError, RigList, choose, shipped_list, verify_list

URL = "https://bob56fr.github.io/openRemoteTRX/express/postes.json"
KEPT = "express-postes.json"
TIMEOUT_S = 15.0


@dataclass(frozen=True)
class Source:
    rig_list: RigList
    origin: str          # livree | gardee | telechargee
    note: str = ""       # pourquoi le téléchargement n'a pas servi (texte technique, pour le journal)


def _download(url: str, opener: Callable, timeout: float) -> bytes:
    with opener(url, timeout=timeout) as response:
        data = response.read(MAX_LIST_BYTES + 1)
    if len(data) > MAX_LIST_BYTES:
        raise ExpressError("liste téléchargée trop grande")
    return data


def _kept(state_dir: Path | None, keys) -> RigList | None:
    if state_dir is None:
        return None
    data_path = state_dir / KEPT
    sig_path = state_dir / (KEPT + ".sig")
    if not (data_path.is_file() and sig_path.is_file()):
        return None
    try:
        return verify_list(data_path.read_bytes(), sig_path.read_text(encoding="utf-8"), keys)
    except (OSError, ExpressError):
        return None


def _keep(state_dir: Path, data: bytes, sig: str) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    for name, content in ((KEPT, data), (KEPT + ".sig", sig.encode("utf-8"))):
        tmp = state_dir / (name + ".tmp")
        tmp.write_bytes(content)
        os.replace(tmp, state_dir / name)


def current(state_dir: Path | None = None, *, download: bool = True, url: str = URL,
            opener: Callable = urllib.request.urlopen, timeout: float = TIMEOUT_S,
            public_keys: tuple[str, ...] | None = None, shipped: Callable[[], RigList] = shipped_list) -> Source:
    """Meilleure liste connue ; ExpressError seulement si la copie livrée elle-même est illisible (défaut du paquet)."""
    best = Source(shipped(), "livree")
    kept = _kept(state_dir, public_keys)
    if kept is not None and choose(best.rig_list, kept) is kept:
        best = Source(kept, "gardee")
    if not download:
        return best
    try:
        data = _download(url, opener, timeout)
        sig = _download(url + ".sig", opener, timeout).decode("utf-8")
        fresh = verify_list(data, sig, public_keys)
    except (OSError, ValueError, ExpressError) as exc:
        return Source(best.rig_list, best.origin, f"{LIST_NAME} non téléchargée : {exc}")
    if choose(best.rig_list, fresh) is not fresh:
        return best
    if state_dir is not None:
        try:
            _keep(state_dir, data, sig)
        except OSError as exc:
            return Source(fresh, "telechargee", f"liste non gardée : {exc}")
    return Source(fresh, "telechargee")
