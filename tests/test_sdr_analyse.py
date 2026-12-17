# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Analyse du signal au fil de l'eau (lot AN3a) : moteur numpy, gabarits, contrôle de validité, IQ de sdr-core 1.3."""
from __future__ import annotations

import struct

import numpy as np
import pytest

from trxstation.devtools import fake_sdr_core
from trxstation.sdr import analyse, frames, masks

FS = analyse.FS


def tone(f: float, amp: float, n: int, n0: int = 0) -> np.ndarray:
    t = (n0 + np.arange(n)) / FS
    return amp * np.exp(2j * np.pi * f * t)


def noise(n: int, db: float, seed: int = 1) -> np.ndarray:
    g = np.random.default_rng(seed)
    return 10 ** (db / 20) * (g.standard_normal(n) + 1j * g.standard_normal(n)) / np.sqrt(2)


def run(x: np.ndarray, **kw) -> list[dict]:
    st = analyse.Settings(**kw)
    a = analyse.LiveAnalyser(st)
    a.feed_iq(x)
    return a.poll()


def two_tone(n: int, level_db: float = -30.0, imd_dbc: float | None = None, splatter: float | None = None,
             floor: bool = True) -> np.ndarray:
    a = 10 ** (level_db / 20) / 2
    x = tone(1100, a, n) + tone(1700, a, n)
    if imd_dbc is not None:
        x += tone(500, a * 10 ** (imd_dbc / 20), n) + tone(2300, a * 10 ** (imd_dbc / 20), n)
    if splatter is not None:                       # raie à 4 kHz du centre de l'émission (palier de 31 dB)
        x += tone(1500 + 6000, 2 * a * 10 ** (splatter / 20), n)
    return x + noise(n, -110) if floor else x


ALL = masks.load_all()


def test_mask_files_load_with_sources():
    assert set(ALL) == {"uit_sm1541_amateur", "iaru_r1_largeur", "audio_blu_station"}
    sm = ALL["uit_sm1541_amateur"]
    hf = sm.band_for(7.1e6)
    assert hf.reference == "pep" and hf.b_l_hz == 4000
    assert [(s.start_pct, s.end_pct, s.att_db, s.rbw_hz) for s in hf.steps] == [
        (50, 120, 10, 100), (120, 225, 31, 100), (225, 250, 38, 1000)]
    vhf = sm.band_for(145e6)
    assert vhf.reference == "moyenne" and vhf.steps[1].attenuation(1000) == 58 and vhf.steps[1].attenuation(10) == 41
    assert ALL["iaru_r1_largeur"].widths == {"USB": 2700, "LSB": 2700, "NFM": 6000}
    for m in ALL.values():
        assert "20" in m.source and all(m.name(lang) for lang in masks.LANGS)


@pytest.mark.parametrize("bad", [
    {"type": "rf"},
    {"id": "x", "type": "rf", "source": "court", "nom": {"fr": "a", "en": "a", "de": "a", "es": "a"}, "bandes": []},
    {"id": "x", "type": "rf", "source": "une source assez longue", "nom": {"fr": "a", "en": "a", "de": "a", "es": "a"},
     "bandes": [{"min_hz": 1, "max_hz": 2}]},   # sans pt (étape 580) : refusé
    {"id": "x", "type": "largeur", "source": "une source assez longue", "nom": {"fr": "a"}, "largeur_hz": {"USB": 1}},
    {"id": "x", "type": "rf", "source": "une source assez longue", "nom": {k: "a" for k in masks.LANGS},
     "bandes": [{"f_max_hz": 3e7, "b_l_hz": 4000, "reference": "pep", "paliers": [[50, 120, 10, 100], [130, 225, 31, 100]]}]},
    {"id": "x", "type": "audio", "source": "une source assez longue", "nom": {k: "a" for k in masks.LANGS},
     "modes": ["USB"], "bas_hz": 3000, "haut_hz": 300, "seuil_db": 20},
])
def test_bad_mask_refused(bad):
    with pytest.raises(masks.MaskError):
        masks.parse(bad)


def test_necessary_bandwidth_and_centres():
    assert masks.necessary_bw("USB") == 3000 and masks.necessary_bw("AM") == 6000 and masks.necessary_bw("NFM") == 11000
    assert analyse.centre("USB") == 1500 and analyse.centre("LSB") == -1500 and analyse.centre("CW") == 700


def test_clean_two_tone_inside_every_mask():
    res = run(two_tone(FS), mode="USB", freq_hz=7.1e6, masks=list(ALL.values()))
    assert len(res) == 4
    r = res[-1]
    assert r["state"] == "ok" and not r["marks"]
    assert r["pep_dbfs"] == pytest.approx(-30, abs=0.5)
    assert r["ind"]["crest_db"] == pytest.approx(3.0, abs=0.5)       # deux tons égaux : PEP / moyenne = 3 dB
    assert r["ind"]["opposite_db"] < -60 and r["ind"]["carrier_dbc"] < -60
    assert 550 <= r["occupied_hz"] <= 700
    verdicts = {m["id"]: m["verdict"] for m in r["masks"]}
    assert verdicts == {"uit_sm1541_amateur": "dans", "iaru_r1_largeur": "dans"}
    sm = next(m for m in r["masks"] if m["id"] == "uit_sm1541_amateur")
    assert sm["b_hz"] == 4000 and sm["reference"] == "pep" and sm["margin_db"] > 20
    assert r["audio"]["masks"][0]["verdict"] == "dans"
    assert 1000 <= r["audio"]["low_hz"] <= 1100 and 1700 <= r["audio"]["high_hz"] <= 1800
    assert not any(e["what"] == "hors_gabarit" for x in res for e in x["events"])
    assert len(r["wf"]) == 2 and len(r["wf"][0]) == analyse.WF_POINTS
    assert len(r["spectrum"]["peak_dbc"]) == analyse.SPEC_POINTS and len(r["envelope"]["max_dbc"]) == analyse.ENV_POINTS


def voice_levels(x: np.ndarray, seed: int = 3) -> np.ndarray:
    """Niveau qui change toutes les 250 ms (de 0 à -12 dB), comme une voix : une raie produite par l'émetteur le suit."""
    g = np.random.default_rng(seed)
    per = analyse.FS // 4
    steps = 10 ** (-g.uniform(0, 12, len(x) // per + 1) / 20)
    return x * np.repeat(steps, per)[:len(x)]


def test_splatter_detected_with_margin_and_event():
    # raie parasite séparée du canal par du bruit : elle suit le niveau de l'émission, donc « hors » (pas un voisin)
    n = 4 * FS
    x = voice_levels(two_tone(n, splatter=-25.0, floor=False)) + noise(n, -110)
    res = run(x, mode="USB", freq_hz=7.1e6, masks=[ALL["uit_sm1541_amateur"]])
    r = res[-1]
    sm = r["masks"][0]
    assert sm["verdict"] == "hors" and sm["margin_db"] == pytest.approx(-6, abs=1.0)
    assert sm["at_hz"] == pytest.approx(7500, abs=30)
    ev = [e for x in res for e in x["events"] if e["what"] == "hors_gabarit"]
    assert len(ev) == 1 and ev[0]["mask"] == "uit_sm1541_amateur"       # un événement par passage hors gabarit


def test_wide_ssb_outside_iaru_width_and_audio_band():
    n = FS
    x = sum(tone(f, 0.003, n) for f in range(200, 3400, 100)) + noise(n, -110)
    r = run(x, mode="USB", freq_hz=14.2e6, masks=list(ALL.values()))[-1]
    v = {m["id"]: m for m in r["masks"]}
    assert v["iaru_r1_largeur"]["verdict"] == "hors" and v["iaru_r1_largeur"]["occupied_hz"] > 2700
    audio = r["audio"]["masks"][0]
    assert audio["verdict"] == "hors" and audio["low_hz"] < 300 and audio["high_hz"] > 2700


def test_lsb_opposite_sideband_and_mirror():
    x = tone(-1200, 0.02, FS) + tone(1200, 0.0002, FS) + noise(FS, -110)
    r = run(x, mode="LSB", masks=[])[-1]
    assert r["ind"]["opposite_db"] == pytest.approx(-40, abs=1)


def test_no_signal_and_low_snr():
    r = run(noise(FS, -90), mode="USB")[-1]
    assert r["state"] == "pas_de_signal" and "spectrum" not in r and "wf" in r
    weak = run(tone(1500, 10 ** (-80 / 20), FS) + noise(FS, -80), mode="USB", masks=[ALL["uit_sm1541_amateur"]])[-1]
    assert weak["state"] == "non_significatif"
    assert weak["masks"][0]["verdict"] == "non_mesurable"


def test_mask_below_floor_not_measurable():
    # ton fort mais bruit haut : la limite de 38 dB (RBW 1 kHz) tombe sous le plancher
    x = tone(1500, 0.03, FS) + noise(FS, -45)
    r = run(x, mode="USB", masks=[ALL["uit_sm1541_amateur"]])[-1]
    segs = r["masks"][0]["segments"]
    assert any(s["verdict"] == "non_mesurable" and s["why"] == "plancher" for s in segs)


def test_am_depth_and_zero_crossing():
    n = FS
    t = np.arange(n) / FS
    for m, zero in ((0.5, False), (1.2, True)):
        env = 1 + m * np.sin(2 * np.pi * 1000 * t)
        x = 0.05 * np.abs(env) * np.exp(0j) * np.where(env >= 0, 1, -1) + noise(n, -110)
        r = run(x, mode="AM")[-1]
        assert r["ind"]["am_zero"] is zero
        if not zero:
            assert r["ind"]["am_depth_pct"] == pytest.approx(50, abs=3)


def test_fm_deviation_and_drift():
    n = FS
    t = np.arange(n) / FS
    ph = 2 * np.pi * 200 * t + (2500 / 1000) * np.sin(2 * np.pi * 1000 * t)     # porteuse à +200 Hz, ±2,5 kHz
    r = run(0.05 * np.exp(1j * ph) + noise(n, -110), mode="NFM")[-1]
    assert r["ind"]["fm_dev_hz"] == pytest.approx(2500, rel=0.05)
    assert r["ind"]["carrier_hz"] == pytest.approx(200, abs=5)


def test_cw_carrier_and_drift():
    a = analyse.LiveAnalyser(analyse.Settings(mode="CW"))
    a.feed_iq(tone(700, 0.05, FS // 2) + noise(FS // 2, -110))
    a.feed_iq(tone(705, 0.05, FS // 2, FS // 2) + noise(FS // 2, -110, 2))
    res = a.poll()
    assert res[0]["ind"]["carrier_hz"] == pytest.approx(700, abs=1)
    assert res[-1]["ind"]["drift_hz"] == pytest.approx(5, abs=1)


def test_hum_detected_in_ssb_audio():
    x = tone(100, 0.002, FS) + tone(1000, 0.02, FS) + tone(1800, 0.02, FS) + noise(FS, -110)
    r = run(x, mode="USB")[-1]
    assert [h["hz"] for h in r["audio"]["hum"]] == [100.0]


def test_overload_marked_then_interrupted_after_3s():
    a = analyse.LiveAnalyser(analyse.Settings(mode="USB"))
    a.feed_iq(two_tone(FS // 2))
    a.feed_status(overload=True)
    a.feed_iq(two_tone(FS))
    res = a.poll()
    assert "saturation" not in res[0]["marks"] and "saturation" in res[-1]["marks"] and res[-1]["state"] == "ok"
    a.feed_iq(two_tone(4 * FS))
    res = a.poll()
    assert res[-1]["state"] == "interrompu" and res[-1]["cause"] == "saturation"
    a.feed_iq(two_tone(FS))
    assert a.poll() == []                          # interrompue : plus rien n'est calculé


def test_overload_cleared_resets_timer():
    a = analyse.LiveAnalyser(analyse.Settings(mode="USB"))
    for _ in range(5):
        a.feed_status(overload=True)
        a.feed_iq(two_tone(FS))
        a.feed_status(overload=False)
        a.feed_iq(two_tone(FS // 4))
    assert all(r["state"] == "ok" for r in a.poll())


def test_gaps_marked_then_interrupted_when_repeated():
    a = analyse.LiveAnalyser(analyse.Settings(mode="USB"))
    a.feed_status(gaps=1)
    a.feed_iq(two_tone(FS // 4))
    r = a.poll()[-1]
    assert "trous" in r["marks"] and r["state"] == "ok"
    a.feed_iq(two_tone(FS // 4))
    assert "trous" not in a.poll()[-1]["marks"]
    for g in range(2, 7):
        a.feed_status(gaps=g)
        a.feed_iq(two_tone(FS // 4))
    assert a.poll()[-1]["state"] == "interrompu"


def test_bytes_input_matches_sdr_core_frames():
    x = two_tone(analyse.FS // 2).astype(np.complex64)
    raw = np.empty(2 * len(x), dtype="<f4")
    raw[0::2], raw[1::2] = x.real, x.imag
    reader = frames.FrameReader()
    data = b"".join(frames.encode_frame(frames.TYPE_IQ, raw[k:k + 2 * frames.AUDIO_BLOCK].tobytes())
                    for k in range(0, len(raw) - 2 * frames.AUDIO_BLOCK + 1, 2 * frames.AUDIO_BLOCK))
    got = reader.feed(data)
    assert all(isinstance(f, frames.Iq) for f in got) and len(got) == 25
    a = analyse.LiveAnalyser(analyse.Settings(mode="USB"))
    for f in got:
        a.feed_iq(f.data)
    assert [r["state"] for r in a.poll()] == ["ok", "ok"]


def test_iq_frame_size_checked():
    with pytest.raises(frames.FrameError):
        frames.parse_payload(frames.TYPE_IQ, b"\0" * 100)


def test_fake_core_iq_block_is_two_tone_with_imd():
    import random
    raw = b"".join(fake_sdr_core.iq_block(k * 960, -30.0, random.Random(k)) for k in range(50))
    a = analyse.LiveAnalyser(analyse.Settings(mode="USB", masks=[ALL["uit_sm1541_amateur"]]))
    a.feed_iq(raw)
    r = a.poll()[-1]
    assert r["pep_dbfs"] == pytest.approx(-30, abs=0.5) and r["masks"][0]["verdict"] == "dans"
    assert struct.calcsize("<f") * 2 * 960 == len(fake_sdr_core.iq_block(0, -30.0, random.Random(0)))


def test_unknown_mode_refused():
    with pytest.raises(ValueError):
        analyse.LiveAnalyser(analyse.Settings(mode="DRM"))


def test_neighbour_station_outside_occupied_bandwidth():
    # émission AM et une voisine à 18 kHz : la largeur occupée ne compte que ±250 % de B (15 kHz) autour de l'émission
    n = FS
    t = np.arange(n) / FS
    x = 0.05 * (1 + 0.5 * np.sin(2 * np.pi * 1000 * t)) + tone(18000, 0.05, n) + noise(n, -110)
    r = run(x, mode="AM")[-1]
    assert 1900 <= r["occupied_hz"] <= 2200


def test_state_hysteresis_against_fading():
    a = analyse.LiveAnalyser(analyse.Settings(mode="USB"))
    res = []
    for k, level in enumerate((-60, -91, -87, -88, -87, -86, -60)):
        a.feed_iq(tone(1500, 10 ** (level / 20), FS // 4, k * FS // 4) + noise(FS // 4, -95, k))
        res += a.poll()
    states = [r["state"] for r in res]
    assert states[0] == "ok" and states[1] == "non_significatif" and states[-1] == "ok"
    held = [r for r in res[2:-1] if analyse.SNR_MIN_DB <= r["snr_db"] < analyse.SNR_MIN_DB + analyse.HYST_DB]
    assert held and all(r["state"] == "non_significatif" for r in held)    # remonté sous le seuil + 3 dB : on attend
    for prev, cur in zip(res, res[1:]):
        if prev["state"] == "ok" and cur["state"] == "non_significatif":
            assert cur["snr_db"] < analyse.SNR_MIN_DB
        if prev["state"] == "non_significatif" and cur["state"] == "ok":
            assert cur["snr_db"] >= analyse.SNR_MIN_DB + analyse.HYST_DB


def test_engine_cost_is_small():
    import time
    a = analyse.LiveAnalyser(analyse.Settings(mode="USB", masks=list(ALL.values())))
    x = two_tone(4 * FS)
    t0 = time.process_time()
    a.feed_iq(x)
    assert len(a.poll()) == 16
    assert (time.process_time() - t0) / 16 < 0.05        # large : la tour radio est rapide, minix-bzh mesuré à part
