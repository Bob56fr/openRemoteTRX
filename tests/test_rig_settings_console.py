# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Réglages de menu du poste pour le distant, lot 5 (docs/bascule-distant-cahier-des-charges.md § 9) : menu 2.11 de la
console (niveau Expert, trois choix explicites, pour toute la station), ligne de trx-monitor et du tableau de bord 1.3,
champ du fichier d'état."""
from __future__ import annotations

from types import SimpleNamespace

from trxstation import config as cfgmod
from trxstation.i18n import Translator
from trxstation.monitor.model import _rig_settings_row
from trxstation.status import GatewayStatus, read_status, write_status


def _config(tmp_path, model=3094):
    from test_console_tools import write_config
    path = write_config(tmp_path)
    cfg, _ = cfgmod.load_unchecked(path)
    cfg.rig.model = model
    if model != cfgmod.DUMMY_MODEL:
        cfg.rig.port = "/dev/ttyUSB0"
    path.write_text(cfgmod.render_toml(cfg), encoding="utf-8")
    return path


def test_menu_2_11_is_expert_at_the_end_of_theme_2():
    from trxstation.console import EXPERT_MENUS, menu_level, menu_number
    assert menu_number("rig_settings") == "2.11"
    assert "rig_settings" in EXPERT_MENUS and menu_level("rig_settings") == "expert"


def test_menu_2_11_shows_the_settings_and_writes_the_explicit_choice(tmp_path, monkeypatch):
    from test_console_tools import make
    from trxstation.console import Console
    path = _config(tmp_path)
    status = SimpleNamespace(rig_settings={"mode": "auto", "items": [
        {"id": "data_mod", "label": "DATA MOD", "current": "MIC", "state": "read_only"}]})
    monkeypatch.setattr(Console, "_gateway_status", lambda self: status)
    con, fake, out = make(tmp_path, answers=["2", "o"])
    con.rig_settings()
    text = "\n".join(out)
    assert "Choix actuel : 3 — régler automatiquement" in text             # défaut : automatique
    assert "DATA MOD : MIC (pour le distant : USB)" in text and "la station peut le changer" in text   # qualifié
    assert "1 — Ne jamais toucher aux réglages du poste" in text
    assert "3 — Régler automatiquement le poste à chaque connexion d'un opérateur" in text
    assert cfgmod.load(path).rig_settings.mode == "ask"


def test_menu_2_11_enter_changes_nothing_and_a_rig_without_sheet_says_so(tmp_path, monkeypatch):
    from test_console_tools import make
    from trxstation.console import Console
    path = _config(tmp_path, model=1)
    monkeypatch.setattr(Console, "_gateway_status", lambda self: None)
    con, fake, out = make(tmp_path, answers=[""])
    con.rig_settings()
    text = "\n".join(out)
    assert "ne connaît encore aucun réglage" in text and fake.admin_commands() == []
    assert cfgmod.load(path).rig_settings.mode == "auto"


def test_status_file_carries_the_rig_settings(tmp_path):
    path = tmp_path / "s.json"
    summary = {"mode": "auto", "items": [], "pending_restore": True, "switched": 0}
    write_status(path, GatewayStatus(pid=1, seq=1, written_at=0.0, ptt={"state": "RX"}, rig={}, rig_settings=summary))
    assert read_status(path).rig_settings == summary


def test_monitor_row_for_mic_switched_and_pending():
    t = Translator("fr", "monitor")
    mic = {"items": [{"label": "DATA MOD", "current": "MIC", "current_class": "local_mic", "verified": True,
                      "state": "read_only"}], "switched": 0}
    row = _rig_settings_row(mic, t)
    assert row.level == "bad" and "émission refusée" in row.text and "DATA MOD = MIC" in row.text
    unconfirmed = {"items": [dict(mic["items"][0], verified=False)], "switched": 0}
    assert _rig_settings_row(unconfirmed, t) is None                       # jamais confirmé : aucun avis
    assert _rig_settings_row({"items": [], "switched": 2}, t).level == "info"
    assert _rig_settings_row({"items": [], "switched": 0, "pending_restore": True}, t).level == "warn"
    assert _rig_settings_row({}, t) is None
