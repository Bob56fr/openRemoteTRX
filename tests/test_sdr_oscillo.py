# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Oscilloscope de l'enveloppe RF (étape 528) et détecteurs de la BLU (étape 529,
docs/analyseur-signal-cahier-des-charges.md § 35 et § 36) : trace linéaire autour de la crête de chaque période ;
plafond des crêtes (limiteur qui travaille, information) ; saturation de l'amplificateur (remontée hors canal qui croît
plus vite que le niveau, alerte) distinguée d'un audio large ; surmodulation de l'AM ; format compact."""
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


def _band(x: np.ndarray, lo: float, hi: float) -> np.ndarray:
    f = np.fft.fftfreq(len(x), 1 / FS)
    spec = np.fft.fft(x)
    spec[(f < lo) | (f > hi)] = 0
    return np.fft.ifft(spec)


def _voice(seconds: float, lo: float = 300.0, hi: float = 2700.0, seed: int = 5) -> np.ndarray:
    """BLU (USB) à modulation syllabique : a les statistiques d'enveloppe d'une voix (facteur de crête élevé, crêtes
    de hauteurs différentes), crête à 0,05."""
    rng = np.random.default_rng(seed)
    n = int(seconds * FS)
    t = np.arange(n) / FS
    x = _band(rng.normal(size=n) + 1j * rng.normal(size=n), lo, hi)
    syl = np.clip(np.sin(2 * np.pi * 4 * t) + 0.3 * np.sin(2 * np.pi * 0.7 * t), 0, None) ** 1.5
    x = x * (0.05 + np.convolve(syl, np.ones(480) / 480, mode="same"))
    return 0.05 * x / np.abs(x).max()


def _processor(x: np.ndarray, k: float) -> np.ndarray:
    """Processeur de parole d'un poste récent : enveloppe écrêtée à 1/k de la crête PUIS filtre de bande latérale
    (comme le filtre d'émission) : crêtes ramenées au même niveau, sans remontée hors canal (chaîne linéaire après)."""
    a = np.abs(x)
    y = x / np.maximum(a, 1e-15) * np.minimum(a, a.max() / k)
    y = _band(y, 300.0, 2700.0)
    return 0.05 * y / np.abs(y).max()


def _saturate(x: np.ndarray, drive: float) -> np.ndarray:
    """Amplificateur poussé au-delà de sa linéarité (compression douce de l'enveloppe, modèle de Rapp p = 2)."""
    a = np.abs(x) / np.abs(x).max() * drive
    g = a / (1 + a ** 4) ** 0.25
    return 0.05 * x / np.maximum(np.abs(x), 1e-15) * g / g.max()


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


def _ok(results: list[dict]) -> list[dict]:
    return [r for r in results if r.get("state") == "ok"]


def _last(results: list[dict], key: str):
    vals = [r["ind"].get(key) for r in _ok(results)]
    return vals[-1] if vals else None


def test_each_period_carries_a_linear_trace_centred_on_its_peak() -> None:
    results = _run("USB", _two_tones(int(1.0 * FS), 700.0, 1900.0) + _noise(FS))
    ok = _ok(results)
    assert ok
    sc = ok[-1]["scope"]
    assert len(sc["max"]) == len(sc["min"]) == analyse.SCOPE_POINTS
    assert abs(sc["ms"] - analyse.SCOPE_MS) < 0.5 and 0 <= sc["t0"] < analyse.PERIOD_S
    assert max(sc["max"]) == 255 and all(lo <= hi for lo, hi in zip(sc["min"], sc["max"]))
    assert min(sc["min"]) < 30                               # deux tons : l'enveloppe redescend près de zéro
    assert all(r["envelope"]["plateau_ms"] < analyse.PLATEAU_MS for r in ok)
    # deux tons propres : crêtes toutes égales mais facteur de crête de 3 dB : ni limitation, ni saturation
    assert not _events(results, "limitation") and not _events(results, "saturation")


def test_a_steady_tone_is_neither_limitation_nor_saturation() -> None:
    n = int(2.0 * FS)
    results = _run("USB", 0.05 * np.exp(2j * np.pi * 1000 * np.arange(n) / FS) + _noise(n))
    assert _ok(results) and _ok(results)[-1]["envelope"]["plateau_ms"] > analyse.PLATEAU_MS   # plateau montré…
    assert not _events(results, "limitation") and not _events(results, "saturation")       # … sans événement
    assert not _events(results, "ecretage")                    # l'ancien détecteur du plateau n'existe plus


def test_clean_voice_has_scattered_peaks_and_no_saturation() -> None:
    results = _run("USB", _voice(6.0) + _noise(int(6.0 * FS), 3e-6))
    sd = _last(results, "peak_sd_db")
    assert sd is not None and sd > analyse.CEIL_OFF_DB
    ex = _last(results, "sat_excess_db")
    assert ex is None or ex < analyse.SAT_OFF_DB
    assert not _events(results, "limitation") and not _events(results, "saturation")


def test_a_speech_processor_is_limitation_not_saturation() -> None:
    """Limiteur qui travaille (processeur, ALC bien réglée) : information ; un limiteur TRÈS rapide qui module le
    signal crée, lui, une vraie remontée hors canal (saturation signalée à juste titre)."""
    results = _run("USB", _processor(_voice(6.0), 3.0) + _noise(int(6.0 * FS), 3e-6))
    ev = _events(results, "limitation")
    assert ev and all(e["level"] == "info" and e["sd_db"] <= analyse.CEIL_ON_DB for e in ev)
    assert len(ev) <= 3                                        # au DÉBUT d'un épisode, pas à chaque période
    assert not _events(results, "saturation")


def test_wide_audio_is_not_saturation() -> None:
    """Un OM qui module large (100 à 3 500 Hz) déborde du canal, mais proportionnellement : pas de saturation."""
    results = _run("USB", _voice(6.0, 100.0, 3500.0) + _noise(int(6.0 * FS), 3e-6))
    ex = _last(results, "sat_excess_db")
    assert ex is None or ex < analyse.SAT_OFF_DB
    assert not _events(results, "saturation")


def test_a_saturated_amplifier_is_an_alert_with_its_excess() -> None:
    results = _run("USB", _saturate(_voice(6.0), 3.0) + _noise(int(6.0 * FS), 3e-6))
    ex = _last(results, "sat_excess_db")
    assert ex is not None and ex >= analyse.SAT_ON_DB and _ok(results)[-1]["ind"]["sat_measurable"] is True
    ev = _events(results, "saturation")
    assert len(ev) == 1 and ev[0]["level"] == "alerte" and ev[0]["excess_db"] >= analyse.SAT_ON_DB


def test_lsb_measures_on_the_mirrored_bands() -> None:
    v = np.conj(_saturate(_voice(6.0), 3.0))                    # même signal en bande inférieure
    results = _run("LSB", v + _noise(int(6.0 * FS), 3e-6))
    assert _events(results, "saturation")
    clean = _run("LSB", np.conj(_voice(6.0)) + _noise(int(6.0 * FS), 3e-6))
    assert not _events(clean, "saturation")


def test_am_overmodulation_is_an_event_and_normal_modulation_is_not() -> None:
    assert not _events(_run("AM", _am(1.0, 0.8)), "surmodulation")
    over = _run("AM", _am(1.0, 1.4))
    ev = _events(over, "surmodulation")
    assert len(ev) == 1 and ev[0]["level"] == "alerte"
    sc = _ok(over)[-1]["scope"]
    assert min(sc["min"]) < 10                              # la trace touche zéro


def test_the_compact_result_carries_the_trace_and_the_indicators_and_still_fits() -> None:
    results = _run("USB", _saturate(_voice(4.0), 3.0) + _noise(int(4.0 * FS), 3e-6))
    ok = _ok(results)
    c = p.compact_result(ok[-1], with_hold=True)
    hi, lo = base64.b64decode(c["scope"]["max"]), base64.b64decode(c["scope"]["min"])
    assert list(hi) == ok[-1]["scope"]["max"] and list(lo) == ok[-1]["scope"]["min"]
    assert c["scope"]["ms"] == ok[-1]["scope"]["ms"] and "plateau_ms" in c["env"]
    assert {"peak_sd_db", "sat_excess_db", "sat_measurable"} <= set(c["ind"])
    two = [p.compact_result(r, with_hold=(i == 0)) for i, r in enumerate(ok[-2:])]
    body = p.analyse_body("bob56fr", 1, "public", "B", two, p.mask_descriptions(MASKS), ok[-1]["audio"]["f_hz"])
    assert len(body) < p.MAX_ANALYSIS_BODY
