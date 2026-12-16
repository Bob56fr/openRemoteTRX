# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Lot AN5c : essai deux tons et porteuse pure (trxstation/sdr/tones.py ; cahier de l'analyse du signal § 40)."""
from __future__ import annotations

import json
import re

import numpy as np
import pytest

from trxstation.diffusion import protocol
from trxstation.sdr import analyse, capture
from trxstation.sdr.tones import ToneMeter

FS = 48000
N = 12000
KEY = re.compile(r"^[a-z][a-z0-9_]{0,31}$")          # clés acceptées par le serveur (orx_meta.CLE_DONNEE)


def _t(n: int) -> np.ndarray:
    return np.arange(n) / FS


def _noise(n: int, level: float, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return level * (rng.standard_normal(n) + 1j * rng.standard_normal(n))


def _rapp(x: np.ndarray, sat: float, p: float = 2.0) -> np.ndarray:
    """Ampli de puissance à compression douce (modèle de Rapp) : fabrique de l'intermodulation impaire."""
    a = np.abs(x)
    return x / (1 + (a / sat) ** (2 * p)) ** (1 / (2 * p))


def _two(n: int, f1: float = 1100.0, f2: float = 1700.0, amp: float = 0.3) -> np.ndarray:
    t = _t(n)
    return amp * (np.exp(2j * np.pi * f1 * t) + np.exp(2j * np.pi * f2 * t))


def _run(x: np.ndarray, mode: str = "USB", lo: float = 0.0, hi: float = 3000.0) -> dict | None:
    m = ToneMeter()
    r = None
    for k in range(len(x) // N):
        r = m.measure(x[k * N:(k + 1) * N], mode, lo, hi)
    return r


def _imd(r: dict) -> dict[int, dict]:
    return {i["n"]: i for i in r["imd"]}


def test_clean_two_tone_is_recognised_and_its_products_are_below_the_noise():
    x = _two(N * 6) + _noise(N * 6, 1e-5)
    r = _run(x)
    assert r["kind"] == "deux_tons"
    assert r["f_hz"] == [pytest.approx(1100, abs=0.5), pytest.approx(1700, abs=0.5)]
    assert r["share_pct"] > 99 and r["diff_db"] < 0.2 and r["spacing_hz"] == pytest.approx(600, abs=1)
    assert r["dbfs"][0] == pytest.approx(20 * np.log10(0.3), abs=0.2)          # un ton d'amplitude A : A² sur le canal
    for i in r["imd"]:
        assert i["db_tone"] < -100                                               # aucun produit fabriqué par la mesure
    assert sum(1 for i in r["imd"] if i["below"]) >= 3


def test_amplifier_compression_gives_the_expected_imd_in_dbc_pep():
    x = _rapp(_two(N * 6), 0.7) + _noise(N * 6, 1e-5)
    r = _run(x)
    imd = _imd(r)
    assert r["kind"] == "deux_tons"
    assert -33 < imd[3]["db_tone"] < -26 and not imd[3]["below"]
    assert imd[3]["dbc_pep"] == pytest.approx(imd[3]["db_tone"] - 6.02, abs=0.11)   # PEP de deux tons = un ton + 6 dB
    assert imd[5]["db_tone"] < imd[3]["db_tone"] - 10                             # ordres décroissants
    # ampli plus dur : IMD3 plus fort
    harder = _imd(_run(_rapp(_two(N * 6), 0.5, 1.0) + _noise(N * 6, 1e-5)))
    assert harder[3]["db_tone"] > imd[3]["db_tone"] + 5


def test_imd_is_the_worse_side_and_matches_a_known_third_order_product():
    t = _t(N * 6)
    x = _two(N * 6) + 0.3 * 10 ** (-30 / 20) * np.exp(2j * np.pi * 2300 * t) \
        + 0.3 * 10 ** (-40 / 20) * np.exp(2j * np.pi * 500 * t) + _noise(N * 6, 1e-6)
    i3 = _imd(_run(x))[3]
    assert i3["hi"] == pytest.approx(-30, abs=0.3) and i3["lo"] == pytest.approx(-40, abs=0.3)
    assert i3["db_tone"] == pytest.approx(-30, abs=0.3)


def test_lsb_two_tone_and_arrl_frequencies():
    r = _run(_two(N * 4, -700.0, -1900.0) + _noise(N * 4, 1e-5), "LSB", -3000.0, 0.0)
    assert r["kind"] == "deux_tons" and r["f_hz"] == [pytest.approx(-1900, abs=0.5), pytest.approx(-700, abs=0.5)]


def test_pure_carrier_gives_the_noise_on_both_sides_in_dbc_per_hz():
    n = N * 8
    t = _t(n)
    rng = np.random.default_rng(3)
    c = 0.5 * np.exp(1j * (2 * np.pi * 1000 * t + np.cumsum(2e-3 * rng.standard_normal(n))))
    # bruit blanc connu : densité = σ² / FS par Hz (σ² = 2 × niveau²), rapportée à la porteuse (0,25)
    level = 1e-4
    r = _run(c * 0 + 0.5 * np.exp(2j * np.pi * 1000 * t) + _noise(n, level))
    assert r["kind"] == "porteuse" and r["f_hz"][0] == pytest.approx(1000, abs=0.2)
    expected = 10 * np.log10(2 * level ** 2 / FS) - 10 * np.log10(0.25)
    assert r["floor_dbc_hz"] == pytest.approx(expected, abs=1.0)
    for off, lo, hi, at_floor in r["pn"]:
        for v in (lo, hi):
            assert v is None or v == pytest.approx(expected, abs=1.5)
        assert at_floor is True                                                    # bruit blanc = plancher partout
    # bruit de phase en marche aléatoire : jupes en 1/f², au-dessus du plancher, qui baissent avec l'écart
    pn = _run(c + _noise(n, 1e-6))["pn"]
    worst = [max(v for v in row[1:3] if v is not None) for row in pn]
    assert worst == sorted(worst, reverse=True) and worst[0] - worst[3] > 15
    assert pn[0][3] is False
    assert pn[-1][2] is None                                                       # 1 kHz + 20 kHz : hors des ±21,6 kHz


def test_voice_noise_and_unequal_tones_are_not_a_test():
    rng = np.random.default_rng(2)
    t = _t(N * 3)
    voice = sum(0.1 * np.exp(2j * np.pi * (f * t + rng.random())) for f in (300, 700, 1200, 1900, 2500))
    assert _run(voice) is None
    assert _run(_noise(N * 3, 0.01)) is None
    unequal = 0.3 * np.exp(2j * np.pi * 1100 * t) + 0.1 * np.exp(2j * np.pi * 1700 * t)   # 9,5 dB d'écart
    assert _run(unequal) is None
    close = _two(N * 3, 1100.0, 1150.0)                                          # 50 Hz : trop près
    assert _run(close) is None


def test_two_tones_are_a_ssb_test_only():
    x = _two(N * 3, 500.0, 900.0) + _noise(N * 3, 1e-5)
    assert _run(x, "AM", -3000.0, 3000.0) is None
    assert _run(x[: N * 3] * 0 + 0.5 * np.exp(2j * np.pi * 700 * _t(N * 3)), "CW", 650.0, 750.0)["kind"] == "porteuse"


def test_the_average_restarts_when_the_test_changes():
    m = ToneMeter()
    a = _two(N * 3) + _noise(N * 3, 1e-5)
    for k in range(3):
        r = m.measure(a[k * N:(k + 1) * N], "USB", 0, 3000)
    assert r["periods"] == 3
    b = _two(N, 700.0, 1900.0) + _noise(N, 1e-5)
    r = m.measure(b, "USB", 0, 3000)
    assert r["periods"] == 1 and r["f_hz"][0] == pytest.approx(700, abs=0.5)
    assert m.measure(_noise(N, 0.01), "USB", 0, 3000) is None
    assert m.measure(b, "USB", 0, 3000)["periods"] == 1


def _keys_ok(v) -> bool:
    if isinstance(v, dict):
        return all(KEY.match(k) and _keys_ok(x) for k, x in v.items())
    if isinstance(v, list):
        return all(_keys_ok(x) for x in v)
    return True


def test_live_engine_adds_the_test_to_the_result_and_sends_it_to_the_server():
    x = _rapp(_two(N * 8, amp=0.05), 0.12) + _noise(N * 8, 1e-6)
    a = analyse.LiveAnalyser(analyse.Settings(mode="USB"))
    a.feed_iq(x)
    res = a.poll()
    assert len(res) == 8 and all(r["state"] == "ok" for r in res)
    last = res[-1]
    assert last["tones"]["kind"] == "deux_tons" and last["tones"]["periods"] == 8
    assert "tones" not in protocol.compact_result(last, with_hold=False)       # une fois par seconde (taille du corps)
    out = protocol.compact_result(last, with_hold=True)
    assert out["tones"] == last["tones"]
    assert _keys_ok(out["tones"]) and json.loads(json.dumps(out["tones"])) == out["tones"]
    assert len(json.dumps(out["tones"])) < 1200
    # parole (bruit dans le canal) : pas d'essai
    b = analyse.LiveAnalyser(analyse.Settings(mode="USB"))
    v = np.fft.ifft(np.where((np.fft.fftfreq(N * 4, 1 / FS) > 300) & (np.fft.fftfreq(N * 4, 1 / FS) < 2700),
                             np.fft.fft(_noise(N * 4, 0.05, 7)), 0))
    b.feed_iq(v + _noise(N * 4, 1e-6))
    assert all("tones" not in r for r in b.poll())


def test_a_failure_of_the_tone_meter_never_stops_the_analysis(monkeypatch):
    a = analyse.LiveAnalyser(analyse.Settings(mode="USB"))

    def boom(*args, **kwargs):
        raise RuntimeError("panne")
    monkeypatch.setattr(a.tones, "measure", boom)
    a.feed_iq(_two(N * 2, amp=0.05) + _noise(N * 2, 1e-6))
    res = a.poll()
    assert len(res) == 2 and all(r["state"] == "ok" and "tones" not in r and "spectrum" in r for r in res)


def test_capture_summary_keeps_the_median_of_the_test():
    results = [{"tones": {"kind": "deux_tons", "f_hz": [1100.0, 1700.0],
                          "imd": [{"n": 3, "dbc_pep": v, "below": False}, {"n": 5, "dbc_pep": -60.0, "below": True}]}}
               for v in (-36.0, -35.0, -34.0)]
    results += [{"tones": {"kind": "porteuse", "f_hz": [1000.0], "pn": []}}, {"state": "ok"}]
    s = capture.tones_summary(results)
    assert s["kind"] == "deux_tons" and s["periods"] == 3 and s["f_hz"] == [1100.0, 1700.0]
    assert s["imd"] == [{"n": 3, "dbc_pep": -35.0, "below": False}, {"n": 5, "dbc_pep": -60.0, "below": True}]
    pn = [{"tones": {"kind": "porteuse", "f_hz": [1000.0],
                     "pn": [[1000.0, -80.0, -82.0, False], [2000.0, -90.0, None, False], [5000.0, None, None, False],
                            [10000.0, -100.0, -101.0, True], [20000.0, -105.0, None, True]]}}]
    s = capture.tones_summary(pn)
    assert s["kind"] == "porteuse" and s["pn"][0] == [1000.0, -80.0, False] and s["pn"][2] == [5000.0, None, False]
    assert s["pn"][3][2] is True
    assert capture.tones_summary([{"state": "ok"}]) is None
