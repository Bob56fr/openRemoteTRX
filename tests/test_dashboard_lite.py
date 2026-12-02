# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Écran USB LITE (étape 450) : chiffres 12 h / 24 h de l'historique et image dessinée dans chaque état."""
from __future__ import annotations

import pytest

pytest.importorskip("PIL")

from trxstation.dashboard import demo, render, render_lite, view  # noqa: E402
from trxstation.dashboard.history import History  # noqa: E402

NOW = 1_700_000_000.0


def history_with(samples: list[tuple[float, float, float, float, int]]) -> History:
    h = History(None, clock=lambda: NOW)
    for ago, cpu, mem, temp, net in samples:
        h.samples.append({"t": NOW - ago, "cpu": cpu, "mem": mem, "temp": temp, "net": net})
    return h


def test_median_for_cpu_and_memory_max_for_temperature():
    h = history_with([(60, 10, 40, 50, 1), (120, 30, 42, 80, 1), (180, 90, 44, 55, 1),
                      (20 * 3600, 70, 60, 95, 0)])        # mesure de -20 h : seulement dans les 24 h
    st = h.stats()
    assert st["cpu"] == {"12h": 30, "24h": 50}
    assert st["mem"] == {"12h": 42, "24h": 43}
    assert st["temp"] == {"12h": 80, "24h": 95}         # pointe de chauffe gardée (maximum, pas médiane)
    assert st["net"] == {"12h": 100, "24h": 75}


def test_missing_values_stay_unknown():
    h = history_with([(60, 20, None, None, None)])      # premier démarrage : chauffe du superviseur sans mémoire
    st = h.stats()
    assert st["cpu"]["12h"] == 20 and st["mem"]["24h"] is None
    assert st["temp"]["12h"] is None and st["net"]["24h"] is None
    assert History(None, clock=lambda: NOW).stats()["cpu"] == {"12h": None, "24h": None}


def test_alerts_are_counted_per_window():
    h = History(None, clock=lambda: NOW)
    h.add_alert("a", "warn", "x", NOW - 60)
    h.add_alert("b", "crit", "x", NOW - 3 * 3600)
    h.add_alert("c", "warn", "x", NOW - 20 * 3600)
    st = h.stats()["alerts"]
    assert st == {"15m": [1, 0], "12h": [1, 1], "24h": [2, 1]}
    assert "stats" in h.view()


def build(phase: int) -> tuple[dict, dict]:
    h = History(None)
    demo.fill_history(h)
    v = view.merge(view.vitals_template(), demo.vitals(1_700_000_040 + phase))
    aw, ac = h.alert_counts()
    s = view.build_state(v, {"internet_pct": h.internet_pct(), "alerts_warn": aw, "alerts_crit": ac},
                         {"station_name": "station", "accounts": demo.ACCOUNTS, "version": "x"})
    return s, view.history_view(h.view())


def test_rows_follow_the_thresholds():
    s, hv = build(5)
    rows = {r["label"]: r["cells"] for r in render_lite.rows(s, hv["stats"])}
    assert list(rows) == ["CPU", "Mémoire", "Temp. max", "Internet", "Alertes"]
    assert rows["Internet"][0] == ("OK", "ok")
    assert rows["Internet"][2][1] == "warn"             # deux coupures de la démonstration en 24 h
    hot = render_lite.rows(s, {"temp": {"12h": 88.0, "24h": 88.0}})
    assert hot[2]["cells"][1] == ("88", "crit")
    assert render_lite.rows(s, None)[0]["cells"][1] == ("—", "ok")


def test_lite_image_in_every_state():
    for phase in (5, 35, 50):                           # réception, émission, mise en sécurité
        s, hv = build(phase)
        assert render_lite.draw_lite(s, hv).size == (960, 480)
    muted = view.build_state(view.vitals_template(), {}, {})
    assert render_lite.draw_lite(muted, None).size == (960, 480)
    assert render_lite.draw_lite(None).size == (960, 480)
    assert render.to_jpeg(render_lite.draw_lite(None), (960, 480), rotate=180).startswith(b"\xff\xd8")


def test_only_the_tuner_function_is_kept():
    s, hv = build(5)
    assert any(f["label"] == "NR" for f in s["rig"]["functions"])
    drawn = []

    class Spy(render.Canvas):
        def text(self, x, y, text, *a, **k):
            drawn.append(text)
            return super().text(x, y, text, *a, **k)
    canvas = render_lite.Canvas
    render_lite.Canvas = Spy
    try:
        render_lite.draw_lite(s, hv)
    finally:
        render_lite.Canvas = canvas
    assert "TUNER" in drawn and not {"NR", "NB", "AGC", "RIT", "ATT", "SPLIT"} & set(drawn)
