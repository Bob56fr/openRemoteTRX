# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Dialectes des réglages de menu, un par FAMILLE DE PROTOCOLE (jamais par modèle) : seul endroit de `rigsettings/` où
apparaissent des octets de trame. `civ_menu` (CI-V « 1A 05 », lecture et écriture), `ascii_ex` (CAT ASCII
« EX…; », lecture seule). À venir : `hamlib` (réglage déjà exposé par Hamlib)."""
from __future__ import annotations

from . import ascii_ex, civ_menu

DIALECTS = {civ_menu.NAME: civ_menu, ascii_ex.NAME: ascii_ex}
