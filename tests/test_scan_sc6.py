# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Lot SC6a du scan (docs/scan-cahier-des-charges.md § 28) : plages de la station `[scan] ranges`, état du scan sur le
bus (trx-monitor) et menu 5.9 de la console. Réception seule : rien ici ne lance un scan ni n'émet."""
from __future__ import annotations

import json
from types import SimpleNamespace

from trxstation import config as cfgmod
from trxstation.i18n import Translator
from trxstation.monitor.model import _scan_row
from trxstation.scan import plan
from trxstation.status import GatewayStatus, read_status, write_status


def test_station_ranges_are_parsed_and_checked():
    assert cfgmod.scan_range_parts("Marine: 2170-2194") == ("Marine", 2170.0, 2194.0)
    assert cfgmod.scan_range_parts("  Aviation HF :8815.5 - 9040 ") == ("Aviation HF", 8815.5, 9040.0)
    for bad in ("Marine 2170-2194", ": 2170-2194", "Marine: 2194-2170", "Marine: 2170-2175", "Marine: 50-500",
                "Marine: 2170-480000", "x" * 25 + ": 2170-2194", 12, None):
        assert cfgmod.scan_range_parts(bad) is None, bad
    cfg = cfgmod.Config()
    assert cfgmod._scan_problems(cfg.scan) == []
    cfg.scan.ranges = ["Marine: 2170-2194", "marine: 3000-3100", "faux"]
    problems = cfgmod._scan_problems(cfg.scan)
    assert len(problems) == 2 and "marine: 3000-3100" in problems[0] and "faux" in problems[1]
    cfg.scan.ranges = [f"P{i}: {1000 + i * 20}-{1010 + i * 20}" for i in range(21)]
    assert cfgmod._scan_problems(cfg.scan) == [cfgmod._t("out_of_range", where="[scan]", name="ranges")]


def test_station_ranges_are_written_and_read_back(tmp_path):
    from test_console_tools import write_config
    path = write_config(tmp_path)
    cfg = cfgmod.load(path)
    assert cfg.scan.ranges == []
    cfg.scan.ranges = ["Marine: 2170-2194"]
    path.write_text(cfgmod.render_toml(cfg), encoding="utf-8")
    assert cfgmod.load(path).scan.ranges == ["Marine: 2170-2194"]
    path.write_text(path.read_text(encoding="utf-8").replace('"Marine: 2170-2194"', '"Marine: 2194-2170"'), encoding="utf-8")
    try:
        cfgmod.load(path)
    except cfgmod.ConfigError as exc:
        assert "[scan]" in str(exc)
    else:
        raise AssertionError("plage à l'envers acceptée")


def test_station_range_wins_when_it_is_the_smallest_and_never_crosses_a_rig_segment():
    ranges = plan.usage_ranges(["Marine: 2170-2194", "Large: 1700-4900", "faux"])
    assert [r.name for r in ranges[-2:]] == ["Marine", "Large"] and ranges[-1].kind == "station"
    spec = plan.ScanSpec(segments=())
    assert plan.scan_range(2_182_000, spec, ranges).name == "Marine"        # plus petite que 2000-5000
    assert plan.scan_range(3_700_000, spec, ranges).name == "80m"           # la bande amateur reste plus petite
    assert plan.scan_range(2_182_000, spec).name == "2000-5000 kHz"         # sans plage de la station
    seg = plan.ScanSpec(segments=((1_600_000, 1_999_999), (2_000_000, 4_999_999)))
    r = plan.scan_range(1_850_000, seg, plan.usage_ranges(["Large: 1700-4900"]))
    assert r.name == "160m"                                                # la bande amateur l'emporte encore
    r = plan.scan_range(1_750_000, seg, plan.usage_ranges(["Large: 1700-4900"]))
    assert (r.name, r.low_hz, r.high_hz) == ("1600-2000 kHz", 1_600_000, 1_999_999)
    assert plan.custom_range(2_175_000, 2_190_000, spec, ranges).name == "Marine"
    assert plan.usage_ranges(None) == plan.USAGE_RANGES


def test_scan_state_goes_through_the_status_bus(tmp_path):
    run = {"active": True, "owner": "PC", "range": {"name": "CB", "low_hz": 27150000, "high_hz": 27970000},
           "phase": "searching", "hz": 27455000, "index": 3, "total": 55, "reason": None, "source": "range",
           "spectrum": True, "candidates": 4}
    path = tmp_path / "status.json"
    write_status(path, GatewayStatus(pid=1, seq=1, written_at=0.0, ptt={"state": "RX"}, rig={}, scan=run))
    assert read_status(path).scan == run
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("scan")
    path.write_text(json.dumps(data), encoding="utf-8")
    assert read_status(path).scan == {}                                    # passerelle d'avant : champ absent


def test_publisher_reads_the_scan_status_and_never_fails():
    from trxstation.gateway.status.publisher import StatusPublisher
    pub = StatusPublisher.__new__(StatusPublisher)
    pub.scan_status = None
    assert pub._scan() == {}
    pub.scan_status = lambda: {"active": False}
    assert pub._scan() == {"active": False}
    pub.scan_status = lambda: 1 / 0
    assert pub._scan() == {}


def test_monitor_row_only_while_a_scan_runs():
    t = Translator("fr", "monitor")
    assert _scan_row({}, t) is None and _scan_row({"active": False}, t) is None
    row = _scan_row({"active": True, "owner": "PC", "range": {"name": "CB"}, "phase": "listening", "hz": 27455000}, t)
    assert row.label == "Scan" and "CB" in row.text and "signal" in row.text and "(PC)" in row.text
    en = _scan_row({"active": True, "owner": "PC", "range": None, "phase": "bizarre", "hz": True}, Translator("en", "monitor"))
    assert "bizarre" in en.text and "--" in en.text


def _console(tmp_path, monkeypatch, answers, status=None):
    from test_console_tools import make, write_config
    from trxstation.console import Console
    path = write_config(tmp_path)
    cfg = cfgmod.load(path)
    state = tmp_path / "state"
    state.mkdir()
    cfg.supervisor.state_dir = str(state)
    path.write_text(cfgmod.render_toml(cfg), encoding="utf-8")
    (state / "scan-sauts.json").write_text(json.dumps({"items": [{"hz": 27430000, "mode": "LSB"}, {"hz": "x", "mode": 1}]}),
                                           encoding="utf-8")
    (state / "scan-modeles.json").write_text(json.dumps({"items": [{"name": "CB DX haut"}, {"name": "alpha"}]}), encoding="utf-8")
    monkeypatch.setattr(Console, "_gateway_status", lambda self: status)
    con, fake, out = make(tmp_path, answers=answers)
    return path, con, fake, out


def test_menu_5_9_shows_the_scan_ranges_skips_and_templates(tmp_path, monkeypatch):
    from trxstation.console import menu_number
    assert menu_number("scan") == "5.9"
    status = SimpleNamespace(scan={"active": True, "owner": "PC", "range": {"name": "CB"}, "phase": "searching", "hz": 27455000})
    _, con, fake, out = _console(tmp_path, monkeypatch, [""], status)
    con.scan()
    text = "\n".join(out)
    assert "Scan en cours : CB, 27455.0 kHz, searching (lancé par PC)." in text
    assert "CB               27150-27970 kHz" in text
    assert "Aucune plage ajoutée par la station." in text
    assert "Fréquences sautées par le scan : 1" in text and "27430.0 kHz  LSB" in text
    assert "Modèles de scan : 2" in text and text.index("alpha") < text.index("CB DX haut")
    assert fake.admin_commands() == []


def test_menu_5_9_adds_and_removes_a_station_range(tmp_path, monkeypatch):
    path, con, fake, out = _console(tmp_path, monkeypatch, ["1", "Marine:2170-2194", "o", ""])
    con.scan()
    assert cfgmod.load(path).scan.ranges == ["Marine: 2170-2194"], "\n".join(out)
    (tmp_path / "b").mkdir()
    path, con, fake, out = _console(tmp_path / "b", monkeypatch, ["1", "Marine: 2194-2170", "1", "", ""])
    con.scan()
    assert cfgmod.load(path).scan.ranges == [] and "Plage refusée" in "\n".join(out)
    cfg = cfgmod.load(path)
    cfg.scan.ranges = ["Marine: 2170-2194", "Aviation: 8815-9040"]
    path.write_text(cfgmod.render_toml(cfg), encoding="utf-8")
    from test_console_tools import make
    con, fake, out = make(tmp_path / "b", answers=["2", "1", "o", ""])
    con.scan()
    assert cfgmod.load(path).scan.ranges == ["Aviation: 8815-9040"], "\n".join(out)
