# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Oscilloscope de l'enveloppe RF (étape 528, docs/analyseur-signal-cahier-des-charges.md § 35) : trace linéaire autour
de la crête de chaque période, plus long plateau de l'enveloppe, événements « écrêtage probable » (BLU) et
« surmodulation » (AM), format compact envoyé au serveur de diffusion."""
from __future__ import annotations

import base64

import numpy as np

from trxstation.diffusion import protocol as p
from trxstation.sdr import analyse, masks

FS = 48000
MASKS = ["uit_sm1541_amateur", "iaru_r1_largeur"]


def _noise(n: int, level: float = 1e-5, seed: int = 3) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return (rng.normal(size=n) + 1j * rng.normal(size=n)) * level


def _two_tones(n: int, f1: float, f2: float, amp: float = 0.05) -> np.ndarray:
    t = np.arange(n) / FS
    return amp * (np.exp(2j * np.pi * f1 * t) + np.exp(2j * np.pi * f2 * t))


def _clipped_bursts(seconds: float = 2.0) -> np.ndarray:
    """BLU « surmodulée » : deux tons proches (battement lent) écrêtés à 40 % de leur crête, par salves de 100 ms
    séparées de 150 ms de signal faible (la voix a des creux : facteur de crête élevé malgré l'écrêtage)."""
    n = int(seconds * FS)
    x = _two_tones(n, 1000.0, 1100.0)
    amp = np.abs(x)
    limit = 0.4 * amp.max()
    x = np.where(amp > limit, x * limit / np.maximum(amp, 1e-12), x)
    t = np.arange(n) / FS
    x = x * np.where((t % 0.25) < 0.1, 1.0, 0.05)
    return x + _noise(n)


def _am(seconds: float, depth: float) -> np.ndarray:
    n = int(seconds * FS)
    t = np.arange(n) / FS
    env = np.maximum(0.0, 1.0 + depth * np.sin(2 * np.pi * 800 * t))
    return 0.05 * env.astype(complex) + _noise(n)


def _run(mode: str, x: np.ndarray) -> list[dict]:
    known = masks.load_all()
    a = analyse.LiveAnalyser(analyse.Settings(mode=mode, freq_hz=7_100_000.0, masks=[known[m] for m in MASKS]))
    a.feed_iq(x)
    return a.poll()


def _events(results: list[dict], what: str) -> list[dict]:
    return [e for r in results for e in r.get("events", []) if e.get("what") == what]


def test_each_period_carries_a_linear_trace_centred_on_its_peak() -> None:
    results = _run("USB", _two_tones(int(1.0 * FS), 700.0, 1900.0) + _noise(FS))
    ok = [r for r in results if r.get("state") == "ok"]
    assert ok
    sc = ok[-1]["scope"]
    assert len(sc["max"]) == len(sc["min"]) == analyse.SCOPE_POINTS
    assert abs(sc["ms"] - analyse.SCOPE_MS) < 0.5 and 0 <= sc["t0"] < analyse.PERIOD_S
    assert max(sc["max"]) == 255 and all(lo <= hi for lo, hi in zip(sc["min"], sc["max"]))
    assert min(sc["min"]) < 30                               # deux tons : l'enveloppe redescend près de zéro
    assert all(r["envelope"]["plateau_ms"] < analyse.PLATEAU_MS for r in ok)
    assert not _events(results, "ecretage")                  # deux tons propres : pas d'écrêtage


def test_a_steady_tone_is_not_called_clipping() -> None:
    n = int(1.0 * FS)
    results = _run("USB", 0.05 * np.exp(2j * np.pi * 1000 * np.arange(n) / FS) + _noise(n))
    ok = [r for r in results if r.get("state") == "ok"]
    assert ok and ok[-1]["envelope"]["plateau_ms"] > analyse.PLATEAU_MS          # porteuse : plateau continu…
    assert not _events(results, "ecretage")                                   # … mais facteur de crête nul


def test_clipped_ssb_gives_one_event_per_clipping_episode() -> None:
    results = _run("USB", _clipped_bursts(2.0))
    ok = [r for r in results if r.get("state") == "ok"]
    assert ok and max(r["envelope"]["plateau_ms"] for r in ok) >= analyse.PLATEAU_MS
    ev = _events(results, "ecretage")
    assert ev and all(e["level"] == "alerte" and e["plateau_ms"] >= analyse.PLATEAU_MS for e in ev)
    assert len(ev) <= len(ok)                               # au DÉBUT d'un épisode, jamais à chaque période


def test_am_overmodulation_is_an_event_and_normal_modulation_is_not() -> None:
    assert not _events(_run("AM", _am(1.0, 0.8)), "surmodulation")
    over = _run("AM", _am(1.0, 1.4))
    ev = _events(over, "surmodulation")
    assert len(ev) == 1 and ev[0]["level"] == "alerte"
    sc = [r for r in over if r.get("state") == "ok"][-1]["scope"]
    assert min(sc["min"]) < 10                              # la trace touche zéro


def test_the_compact_result_carries_the_trace_as_bytes_and_still_fits() -> None:
    results = _run("USB", _clipped_bursts(1.0))
    ok = [r for r in results if r.get("state") == "ok"]
    c = p.compact_result(ok[-1], with_hold=True)
    hi, lo = base64.b64decode(c["scope"]["max"]), base64.b64decode(c["scope"]["min"])
    assert list(hi) == ok[-1]["scope"]["max"] and list(lo) == ok[-1]["scope"]["min"]
    assert c["scope"]["ms"] == ok[-1]["scope"]["ms"] and "plateau_ms" in c["env"]
    two = [p.compact_result(r, with_hold=(i == 0)) for i, r in enumerate(ok[-2:])]
    body = p.analyse_body("bob56fr", 1, "public", "B", two, p.mask_descriptions(MASKS), ok[-1]["audio"]["f_hz"])
    assert len(body) < p.MAX_ANALYSIS_BODY
