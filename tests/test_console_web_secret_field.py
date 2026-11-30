# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Console web (étape 434) : le mot de passe sudo et ceux des menus ne sont plus des champs « type=password » avec
autocomplete de connexion : Chrome proposait d'enregistrer un identifiant à chaque saisie. La page de connexion garde
son vrai champ (mémorisation utile)."""
from __future__ import annotations

from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "trxstation" / "console_web" / "static"


def test_secret_fields_do_not_invite_chrome_to_save_a_login():
    js = (STATIC / "flow.js").read_text(encoding="utf-8")
    assert "current-password" not in js and "new-password" not in js
    assert "function secretField()" in js and 'input.autocomplete = "off"' in js
    assert js.count("secretField()") >= 3                     # définition, sudo, questions de mot de passe
    assert "-webkit-text-security" in (STATIC / "app.css").read_text(encoding="utf-8")


def test_the_login_page_keeps_its_real_password_field():
    html = (STATIC / "login.html").read_text(encoding="utf-8")
    assert 'type="password" autocomplete="current-password"' in html
