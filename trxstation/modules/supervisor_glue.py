# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Lancement des modules par le superviseur (Windows, Linux, Raspberry Pi).

Les modules sont des processus enfants du superviseur, sur toutes les
plateformes : priorité basse, relance avec délai croissant, désactivation
après trop de plantages, alerte ntfy à chaque incident. Sous Debian, le
superviseur est root : les modules sont lancés sous le compte `run_as`
(par défaut « trx »), jamais en root.

Le superviseur ne crée jamais la clé des modules : il attend que la
passerelle l'ait créée, puis lance les modules.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from .keys import key_path, module_secrets, read_key
from .launcher import ModuleLauncher, RestartPolicy
from .registry import selected_manifests

from ..errors import codes
from ..errors.emit import emit_event
from ..i18n.text import Text
log = logging.getLogger(__name__)


MODULE_NAMES = ("cluster", "diffusion", "freedv_activity", "monlink", "presence", "sdr", "demo")


def module_label(name: str):
    """Nom d'un module dit à l'opérateur (« Cluster DX », « Présence de groupe »), traduit ; module tiers = son nom."""
    return Text(f"station.module.{name}") if name in MODULE_NAMES else name


def build_launcher(cfg, *, alert: Callable[..., object] | None = None,
                   policy: RestartPolicy | None = None, config_path: Path | None = None,
                   **kwargs) -> ModuleLauncher | None:
    """Lanceur des modules de [modules] run, ou None s'il n'y en a aucun.

    `config_path` : station.toml du superviseur, transmise aux modules (TRX_CONFIG_PATH, chemin absolu).
    """
    if not cfg.modules.enabled:
        return None
    manifests, problems = selected_manifests(cfg.modules)
    for problem in problems:
        emit_event(codes.ORT_6511, logger=log, module="[modules] run", probleme=problem)
    if not manifests:
        return None
    names = [m.name for m in manifests]
    kpath = key_path(cfg.supervisor.state_dir)

    def secrets() -> dict[str, str] | None:
        key = read_key(kpath)
        return module_secrets(key, names) if key is not None else None

    def notify(module: str, state: str, message: str, code: str, **contexte) -> None:
        if alert is not None:      # étape 419 : message du catalogue, nom lisible ; `message` remplit {detail} ou va au journal
            alert(code, message, key=module, module=module_label(module), **contexte)

    cwd = Path(cfg.supervisor.state_dir)
    return ModuleLauncher(manifests, secrets, bus_port=cfg.modules.bus_port,
                          cwd=cwd if cwd.is_dir() else None, policy=policy,
                          notify=notify, run_as=cfg.modules.run_as,
                          extra_env={"TRX_CONFIG_PATH": str(Path(config_path).resolve())} if config_path else None,
                          **kwargs)


def start_modules(launcher: ModuleLauncher | None) -> None:
    """Lance tous les modules choisis (ceux qui attendent la clé partiront ensuite)."""
    if launcher is None:
        return
    for name in launcher.modules:
        try:
            launcher.start(name)
        except Exception:
            emit_event(codes.ORT_6501, logger=log, trace=True, module=name, detail="lancement en erreur (voir la trace)")


def make_tick(maintain: Callable[[], None], launcher: ModuleLauncher | None) -> Callable[[], None]:
    """Passage de supervision : processus de la station, puis modules.

    Une erreur côté modules est journalisée et n'interrompt JAMAIS la
    surveillance de l'émission.
    """
    if launcher is None:
        return maintain

    def tick() -> None:
        maintain()
        try:
            launcher.check()
        except Exception:
            emit_event(codes.ORT_6527, logger=log, trace=True, contexte="surveillance des modules", detail="voir la trace")
    return tick
