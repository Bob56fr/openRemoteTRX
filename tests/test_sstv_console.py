# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Menu 5.10 « SSTV » de la console (étape 673) : réglages de `[sstv]` de station.toml, galerie, gabarits et
étalonnage numérique LUS dans le dossier d'état. La console n'émet jamais."""
from __future__ import annotations

import json

from trxstation import config as cfgmod


def _console(tmp_path, monkeypatch, answers):
    from test_console_tools import make, write_config
    from trxstation.console import Console
    path = write_config(tmp_path)
    cfg = cfgmod.load(path)
    state = tmp_path / "state"
    (state / "sstv" / "galerie").mkdir(parents=True)
    (state / "sstv" / "gabarits").mkdir(parents=True)
    cfg.supervisor.state_dir = str(state)
    path.write_text(cfgmod.render_toml(cfg), encoding="utf-8")
    (state / "sstv" / "galerie" / "index.json").write_text(json.dumps({"images": [
        {"id": "a", "keep": True}, {"id": "b", "keep": False}, {"id": "c"}, "x"]}), encoding="utf-8")
    (state / "sstv" / "gabarits" / "index.json").write_text(json.dumps({"templates": [{"id": "t1"}]}), encoding="utf-8")
    monkeypatch.setattr(Console, "_gateway_status", lambda self: None)
    con, fake, out = make(tmp_path, answers=answers)
    return path, con, fake, out


def test_menu_5_10_shows_the_sstv_state_without_touching_anything(tmp_path, monkeypatch):
    from trxstation.console import menu_level, menu_number
    assert menu_number("sstv") == "5.10" and menu_level("sstv") == "normal"
    path, con, fake, out = _console(tmp_path, monkeypatch, [""])
    before = path.read_bytes()
    con.sstv()
    text = "\n".join(out)
    assert "Galerie de la station : 3 image(s), dont 1 gardée(s) ; 100 au plus." in text
    assert "Gabarits sur la station : 1 ; 50 au plus" in text
    assert "Pas d'étalonnage numérique" in text
    assert "Martin M1" in text                      # 115 s + 5 s = 120 s : sous le plafond par défaut
    assert path.read_bytes() == before and fake.admin_commands() == []


def test_menu_5_10_changes_each_sstv_setting(tmp_path, monkeypatch):
    answers = ["1", "o", "o",                     # veille
               "2", "both", "o",                  # source
               "3", "7,171", "o",                 # fréquence du SDR
               "4", "o", "o",                     # recalage
               "5", "200", "o",                   # galerie
               "6", "n", "o",                     # images incomplètes gardées
               "7", "50", "o",                    # seuil
               "8", "o", "o",                     # émission
               "9", "10", "o",                    # marge du TOT
               "10", "20", "o", ""]               # gabarits
    path, con, fake, out = _console(tmp_path, monkeypatch, answers)
    con.sstv()
    s = cfgmod.load(path).sstv
    assert (s.rx_watch, s.rx_source, s.sdr_freq, s.sdr_retune) == (True, "both", 7_171_000, True), "\n".join(out)
    assert (s.gallery_max, s.discard_partial, s.partial_min_pct) == (200, False, 50)
    assert (s.tx_enabled, s.tot_margin_s, s.templates_max) == (True, 10, 20)
    text = "\n".join(out)
    assert "le SDR n'est pas en service" in text     # source sdr / both sans SDR : averti


def test_menu_5_10_refuses_bad_values(tmp_path, monkeypatch):
    path, con, fake, out = _console(tmp_path, monkeypatch, ["2", "antenne", "3", "5000", "9", "3", "", ""])
    con.sstv()
    s = cfgmod.load(path).sstv
    assert (s.rx_source, s.sdr_freq, s.tot_margin_s) == ("rig", 14_230_000, 5)
    text = "\n".join(out)
    assert "Source refusée" in text and "Fréquence refusée" in text
