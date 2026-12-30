# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Tout fichier non Python de trxstation est livré par le paquet (étape 652).

La page modèle B de la console web (static/b/) manquait dans [tool.setuptools.package-data] :
installée, la station répondait 404 à /b/ alors que tous les tests passaient depuis le dépôt.
"""
from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).parents[1]

# Fichiers pris dans les sources par l'installation, pas par le paquet Python.
NOT_SHIPPED = {
    "trxstation/sdr/core/sdr_core.c",          # compilé par debian/install.sh depuis $RELEASE/app
}


def _package_of(path: Path) -> Path:
    p = path.parent
    while not (p / "__init__.py").exists():
        p = p.parent
    return p


def test_every_data_file_is_in_package_data():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    package_data = data["tool"]["setuptools"]["package-data"]
    missing = []
    for f in (ROOT / "trxstation").rglob("*"):
        if f.is_dir() or f.suffix in (".py", ".pyc") or "__pycache__" in f.parts:
            continue
        rel = f.relative_to(ROOT).as_posix()
        if rel in NOT_SHIPPED:
            continue
        pkg = _package_of(f)
        name = ".".join(pkg.relative_to(ROOT).parts)
        globs = package_data.get(name, []) + package_data.get("*", [])
        if not any(f in set(pkg.glob(g)) for g in globs):
            missing.append(rel)
    assert not missing, f"absents de [tool.setuptools.package-data] : {missing}"


def test_not_shipped_files_still_exist():
    for rel in NOT_SHIPPED:
        assert (ROOT / rel).is_file(), rel
