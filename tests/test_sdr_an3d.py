# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Analyse du signal, lot AN3d (station 0.379.0) : zone de l'émission (voisins écartés de la largeur occupée et du
verdict « hors »), raie de l'émetteur reconnue parce qu'elle suit son niveau, spectre et waterfall fins pour le zoom."""
from __future__ import annotations

import base64

import numpy as np
import pytest

from test_sdr_analyse import ALL, FS, noise, run, tone, two_tone, voice_levels
from trxstation.diffusion import protocol as p
from trxstation.sdr import analyse

SM = "uit_sm1541_amateur"


def _with(neighbour: np.ndarray, n: int) -> list[dict]:
    x = voice_levels(two_tone(n, floor=False)) + neighbour + noise(n, -110)
    return run(x, mode="USB", freq_hz=7.1e6, masks=list(ALL.values()))


def test_steady_neighbour_is_reported_apart_never_out() -> None:
    n = 4 * FS
    a = 10 ** (-30 / 20) / 2
    res = _with(tone(7500, 2 * a * 10 ** (-25 / 20), n), n)
    r = res[-1]
    sm = next(m for m in r["masks"] if m["id"] == SM)
    assert sm["verdict"] == "voisin" and sm["voisin"]["at_hz"] == pytest.approx(7500, abs=30)
    assert sm["margin_db"] > 0                                   # l'émission elle-même est dans le gabarit
    assert any("voisin" in sg for sg in sm["segments"])
    assert not any(e["what"] == "hors_gabarit" for x in res for e in x["events"])
    assert 550 <= r["occupied_hz"] <= 800                         # le voisin n'élargit pas la largeur occupée
    z0, z1 = r["zone_hz"]
    assert z0 <= 0 and 2700 <= z1 < 7000


def test_neighbour_with_its_own_fading_is_not_taken_for_a_spur() -> None:
    n = 4 * FS
    a = 10 ** (-30 / 20) / 2
    other = voice_levels(tone(-7000, 2 * a * 10 ** (-20 / 20), n), seed=11)     # varie, mais pas comme l'émission
    sm = next(m for m in _with(other, n)[-1]["masks"] if m["id"] == SM)
    assert sm["verdict"] == "voisin" and sm["voisin"]["at_hz"] == pytest.approx(-7000, abs=600)   # palier à 1 kHz de résolution


def test_continuous_splatter_stays_inside_the_zone_and_out_of_the_mask() -> None:
    # bruit large collé au canal (débordement continu, sans creux) : compté comme l'émission, donc « hors »
    n = 2 * FS
    g = np.random.default_rng(5)
    wide = (g.standard_normal(n) + 1j * g.standard_normal(n)) * 10 ** (-28 / 20) / np.sqrt(2)   # palier 120-225 % : -31 dBc
    f = np.fft.fftfreq(n, 1 / FS)
    W = np.fft.fft(wide)
    W[(f < -6000) | (f > 9000)] = 0
    x = two_tone(n, floor=False) + np.fft.ifft(W) + noise(n, -110)
    r = run(x, mode="USB", freq_hz=7.1e6, masks=[ALL[SM]])[-1]
    assert r["masks"][0]["verdict"] == "hors" and "voisin" not in r["masks"][0]
    assert r["zone_hz"][0] < -5000 and r["zone_hz"][1] > 8000


def test_fine_spectrum_and_waterfall_around_the_channel() -> None:
    r = run(two_tone(FS), mode="USB", freq_hz=7.1e6, masks=[ALL[SM]])[-1]
    fine = r["spectrum"]["fine"]
    fc = analyse.centre("USB")
    assert fine["f0_hz"] == pytest.approx(fc - analyse.FINE_HALF_HZ, abs=30)
    assert fine["f1_hz"] == pytest.approx(fc + analyse.FINE_HALF_HZ, abs=30)
    assert len(fine["avg_dbc"]) == len(fine["peak_dbc"])
    step = (fine["f1_hz"] - fine["f0_hz"]) / (len(fine["peak_dbc"]) - 1)
    assert step == pytest.approx(analyse.FS / analyse.NFFT * analyse.FINE_POOL, rel=0.01)    # 23,4 Hz
    k = int(round((1100 - fine["f0_hz"]) / step))
    assert max(fine["peak_dbc"][k - 1:k + 2]) > -10                                            # le ton à 1100 Hz
    wff = r["wf_fine"]
    assert len(wff["lines"]) == 2                                                               # ± 10 kHz (étape 522)
    assert wff["f0_hz"] == pytest.approx(fc - analyse.FINE_WF_HALF_HZ, abs=30)
    assert wff["f1_hz"] == pytest.approx(fc + analyse.FINE_WF_HALF_HZ, abs=30)
    wstep = (wff["f1_hz"] - wff["f0_hz"]) / (len(wff["lines"][0]) - 1)
    assert wstep == pytest.approx(analyse.FS / analyse.NFFT * analyse.FINE_WF_POOL, rel=0.01)  # 23,4 Hz


def test_compacted_fine_data_and_three_results_fit_the_body() -> None:
    # la station en envoie deux (une demi-seconde) ; serveur lent : au plus quatre gardés, les plus anciens retirés d'abord
    res = run(two_tone(2 * FS), mode="USB", freq_hz=7.1e6, masks=list(ALL.values()))
    compact = [p.compact_result(r, with_hold=(i == 0)) for i, r in enumerate(res[-3:])]
    c = compact[-1]
    assert len(base64.b64decode(c["spec"]["fin"]["peak"])) == len(res[-1]["spectrum"]["fine"]["peak_dbc"])
    assert len(c["wf_fin"]["l"]) == 2 and c["zone_hz"] == res[-1]["zone_hz"]
    body = p.analyse_body("bob56fr", 1_000, "public", "B", compact, p.mask_descriptions(list(ALL)),
                          res[-1]["audio"]["f_hz"])
    assert len(body) < p.MAX_ANALYSIS_BODY


def test_analysis_page_address() -> None:
    assert p.analysis_page("diffusion.example.org", "f4abc") == "https://diffusion.example.org/analyse/f4abc"


def test_peak_hold_forgets_after_ten_seconds_and_keeps_its_own_reference() -> None:
    # un craquement large bande, puis 12 s de deux tons plus faibles : la crête maintenue ne reste ni en haut ni figée
    n_burst, n = FS // 4, 12 * FS
    g = np.random.default_rng(9)
    crack = np.fft.fft((g.standard_normal(n_burst) + 1j * g.standard_normal(n_burst)) * 0.1)
    crack[np.fft.fftfreq(n_burst, 1 / FS) < 5000] = 0                 # d'un côté : le bruit estimé reste bas
    burst = two_tone(n_burst, floor=False) + np.fft.ifft(crack)
    quiet = two_tone(n, level_db=-40.0)
    a = analyse.LiveAnalyser(analyse.Settings(mode="USB", masks=[ALL[SM]]))
    a.feed_iq(np.concatenate((burst + noise(n_burst, -110), quiet)))
    res = [r for r in a.poll() if r.get("spectrum")]
    early = res[2]["spectrum"]["hold_dbc"]
    assert res[0]["t"] == 0 and max(early) <= 0.5                                       # jamais au-dessus de sa propre crête
    assert np.median(early[-200:]) > -50                                  # le craquement est encore là (fenêtre de 10 s)
    late = res[-1]["spectrum"]["hold_dbc"]
    assert np.median(late[-200:]) < -60                                   # 10 s après : seul le plancher reste
