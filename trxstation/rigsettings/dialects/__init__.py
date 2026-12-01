# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Dialectes des réglages de menu, un par FAMILLE DE PROTOCOLE (jamais par modèle) : seul endroit de `rigsettings/` où
apparaissent des octets de trame. Lot 1 : `civ_menu` (Icom). À venir : `ascii_ex` (Yaesu, Kenwood `EX…;`), `hamlib`."""
from __future__ import annotations

from . import civ_menu

DIALECTS = {civ_menu.NAME: civ_menu}
