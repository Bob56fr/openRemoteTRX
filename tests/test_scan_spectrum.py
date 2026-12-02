# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Scan guidé par le waterfall (docs/scan-cahier-des-charges.md § 8, lot SC3) : repérage des stations dans les
balayages du poste (calculs purs) et moteur sur le faux rigctld avec un faux service du spectre. Le waterfall est un
OUTIL DE DÉTECTION : sur une bande silencieuse, le scan ne fait aucun QSY."""
from __future__ import annotations

import asyncio
import json
import random

from test_safety import fast_limits, refusal, run, station, until

from trxstation.scan import detect, plan
from trxstation.scan.runner import FILE_NAME, SCOPE_CENTER, SCOPE_FIXED, ScanRunner
from trxstation.setup_wizard import dummy_config

from pathlib import Path

import pytest

import trxstation.scan.runner as runner_mod


@pytest.fixture(autouse=True)
def _short_cycle(monkeypatch):
    """Cycle du scan guidé raccourci pour les tests : acquisition et présentation d'une seconde."""
    monkeypatch.setattr(runner_mod, "MIN_ACQUIRE_S", 1)
    monkeypatch.setattr(runner_mod, "MIN_PRESENT_S", 1)


FAST = {"acquire_s": 1, "present_s": 1}

LOW, HIGH, POINTS = 7_000_000, 7_200_000, 475
HZ_PER_POINT = (HIGH - LOW) / (POINTS - 1)


def index(hz: float, lo: int = LOW, hi: int = HIGH) -> int:
    return round((hz - lo) / ((hi - lo) / (POINTS - 1)))


def sweep(rng: random.Random, voices=(), carriers=(), wide=(), duty=0.6, base=20, lo=LOW, hi=HIGH) -> list[int]:
    """Bruit de 20 ± 3 ; voix BLU (2,4 kHz sous la porteuse supprimée en LSB) présente `duty` du temps ; porteuse sur un
    point ; QRM large bande."""
    pts = [base + rng.randint(-3, 3) for _ in range(POINTS)]
    for top in voices:                                   # LSB : de top - 2 700 Hz à top - 300 Hz
        if rng.random() < duty:
            for i in range(max(0, index(top - 2700, lo, hi)), min(POINTS, index(top - 300, lo, hi) + 1)):
                pts[i] = 60 + rng.randint(-5, 5)
    for hz in carriers:
        pts[index(hz, lo, hi)] = 90
    for a, b in wide:
        for i in range(index(a, lo, hi), index(b, lo, hi) + 1):
            pts[i] = 55
    return pts


def sweeps(n=16, seed=1, **kw) -> list[list[int]]:
    r = random.Random(seed)
    return [sweep(r, **kw) for _ in range(n)]


def test_voices_are_found_carriers_and_wide_qrm_are_not():
    found = detect.find_stations(sweeps(voices=(7_123_000, 7_160_500), carriers=(7_140_000,),
                                        wide=((7_180_000, 7_195_000),)), LOW, HIGH, "LSB")
    assert [abs(s.hz - want) <= 500 for s, want in zip(found, (7_123_000, 7_160_500))] == [True, True]
    assert len(found) == 2                                # ni la porteuse ni le QRM de 15 kHz


def test_dial_is_the_upper_edge_in_lsb_and_the_lower_edge_in_usb():
    lsb = detect.find_stations(sweeps(voices=(7_123_000,)), LOW, HIGH, "LSB")[0]
    usb = detect.find_stations(sweeps(voices=(7_123_000,)), LOW, HIGH, "USB")[0]
    assert abs(lsb.hz - 7_123_000) <= 600 and abs(usb.hz - 7_120_300) <= 600 and usb.hz < lsb.hz


def test_a_silent_band_and_too_few_sweeps_give_nothing():
    assert detect.find_stations(sweeps(), LOW, HIGH, "LSB") == []
    assert detect.find_stations(sweeps(n=3, voices=(7_123_000,)), LOW, HIGH, "LSB") == []


def test_digital_windows_are_never_proposed():
    found = detect.find_stations(sweeps(voices=(7_076_500,)), LOW, HIGH, "USB")      # FT8 : 7 074 ± 3 kHz
    assert found == []


def test_window_keeps_only_fixed_sweeps_on_the_scan_edges():
    w = detect.SweepWindow(LOW, HIGH)
    pts = [20] * POINTS
    assert not w.add(0, 7_100_000, 100_000, pts, 1.0)    # mode centré : ignoré
    assert not w.add(1, 7_000_000, 7_050_000, pts, 1.0)  # bornes d'avant : ignoré
    assert w.add(1, LOW, HIGH, pts, 2.0) and w.last_at == 2.0


def test_visit_order_starts_above_f():
    stations = [detect.Station(hz, hz - 2000, hz, 10, 0.5) for hz in (7_050_000, 7_120_000, 7_180_000)]
    assert detect.visit_order(stations, 7_100_000) == [7_120_000, 7_180_000, 7_050_000]


# ---------------------------------------------------------------- moteur (faux rigctld, faux spectre)

class FakeSweep:
    def __init__(self, points, mode=1, f1=LOW, f2=HIGH):
        self.mode, self.f1_hz, self.f2_hz, self.points = mode, f1, f2, points


class FakeSpectrum:
    def __init__(self, ref0: float = 0.0):
        self.listeners, self.state, self.ref0 = [], "ok", ref0
        self.speed, self.speeds = "mid", []

    def snapshot(self):
        return {"state": self.state, "settings": {"speed": self.speed}}

    async def set_setting(self, name, value):
        assert name == "speed"
        self.speed = value
        self.speeds.append(value)
        return True, ""

    def add_listener(self, cb):
        self.listeners.append(cb)

    def remove_listener(self, cb):
        self.listeners.remove(cb)

    async def feed(self, fake, voices=(), seconds=30.0, kind="LSB"):
        """Mode FIXE : balayages de toute la plage ; mode CENTRÉ (zoom) : signal `kind` si le poste est sur une voix."""
        r, loop = random.Random(3), asyncio.get_running_loop()
        end = loop.time() + seconds
        while loop.time() < end:
            if fake.levels.get("SPECTRUM_MODE") == SCOPE_FIXED:       # le poste n'envoie ces bornes qu'en mode fixe
                base = int(20 + 2 * (fake.levels.get("SPECTRUM_REF", 0.0) - self.ref0))   # la REF déplace le bruit
                lo, hi = int(fake.levels["SPECTRUM_EDGE_LOW"]), int(fake.levels["SPECTRUM_EDGE_HIGH"])
                inside = tuple(v for v in voices if lo + 3000 <= v <= hi)
                for cb in list(self.listeners):
                    cb(FakeSweep(sweep(r, voices=inside, base=base, lo=lo, hi=hi), 1, lo, hi))
            elif fake.levels.get("SPECTRUM_MODE") == SCOPE_CENTER:
                on_voice = any(abs(fake.freq - v) <= 600 for v in voices)
                for cb in list(self.listeners):
                    cb(FakeSweep(zoom_sweep(r, kind if on_voice else "none", shift=-1500), 0, fake.freq + 1500, 10_000))
            await asyncio.sleep(0.03)


class Memories:
    def list(self):
        return []


def prepare(fake):
    fake.freq, fake.mode, fake.passband = 7_100_000, "LSB", 2400
    fake.funcs["TUNER"] = 0
    fake.levels.update({"AGC": 3, "SPECTRUM_MODE": SCOPE_CENTER, "SPECTRUM_EDGE_LOW": 7_000_000,
                        "SPECTRUM_EDGE_HIGH": 7_050_000, "SPECTRUM_SPAN": 50_000, "SPECTRUM_REF": 0.0})
    fake.writable_levels |= {"SPECTRUM_MODE", "SPECTRUM_EDGE_LOW", "SPECTRUM_EDGE_HIGH", "SPECTRUM_SPAN", "SPECTRUM_REF"}
    fake.dcd = False


def make(ctrl, tmp_path, spectrum):
    cfg = dummy_config()
    runner = ScanRunner(ctrl, cfg, Memories(), tmp_path, spectrum=spectrum)
    runner.spec = plan.spec_for(3094)
    messages = []
    runner.add_listener(messages.append)
    return runner, messages


def test_guided_scan_visits_only_the_stations_of_the_waterfall_then_restores_the_scope(tmp_path):
    async def scenario(fake):
        prepare(fake)
        async with station(fake, limits=fast_limits()) as (ctrl, link, gate):
            spectrum = FakeSpectrum()
            runner, messages = make(ctrl, tmp_path, spectrum)
            feeder = asyncio.create_task(spectrum.feed(fake, voices=(7_123_000, 7_160_500)))
            info = await runner.start("phone", {"source": "range", "step_hz": 1000, "dwell_ms": 100,
                                                "spectrum": True, **FAST})
            assert info["spectrum"] is True
            await until(lambda: fake.levels["SPECTRUM_MODE"] == SCOPE_FIXED, 3)
            assert (fake.levels["SPECTRUM_EDGE_LOW"], fake.levels["SPECTRUM_EDGE_HIGH"]) == (LOW, HIGH)
            origin = json.loads((tmp_path / FILE_NAME).read_text(encoding="utf-8"))
            assert origin["scope_mode"] == SCOPE_CENTER and origin["edge_high"] == 7_050_000
            visited = set()
            for _ in range(250):
                visited.add(fake.freq)
                await asyncio.sleep(0.03)
            await runner.stop("user")
            feeder.cancel()
            visited.discard(7_100_000)
            assert visited and visited <= {7_123_000, 7_160_000, 7_161_000}, visited        # kHz ronds
            assert (fake.levels["SPECTRUM_MODE"], fake.levels["SPECTRUM_EDGE_LOW"], fake.levels["SPECTRUM_EDGE_HIGH"],
                    fake.levels["SPECTRUM_SPAN"]) == (SCOPE_CENTER, 7_000_000, 7_050_000, 50_000)
            assert not (tmp_path / FILE_NAME).exists() and messages[-1]["differences"] == []
            assert any(m.get("candidates") == 2 for m in messages)
    run(scenario)


def test_silent_band_no_qsy_at_all(tmp_path):
    async def scenario(fake):
        prepare(fake)
        async with station(fake, limits=fast_limits()) as (ctrl, link, gate):
            spectrum = FakeSpectrum()
            runner, messages = make(ctrl, tmp_path, spectrum)
            feeder = asyncio.create_task(spectrum.feed(fake))
            await runner.start("phone", {"source": "range", "spectrum": True, "dwell_ms": 100, **FAST})
            await until(lambda: any(m.get("phase") == "acquiring" for m in messages), 5)
            await asyncio.sleep(1.0)
            assert fake.freq == 7_100_000                                  # aucun QSY, aucun relais
            await runner.stop("user")
            feeder.cancel()
    run(scenario)


def test_silent_spectrum_stops_the_guided_scan_with_its_reason(tmp_path):
    async def scenario(fake):
        prepare(fake)
        async with station(fake, limits=fast_limits()) as (ctrl, link, gate):
            runner, messages = make(ctrl, tmp_path, FakeSpectrum())          # aucun balayage ne vient
            old, runner_mod.NO_SWEEP_S = runner_mod.NO_SWEEP_S, 0.5
            try:
                await runner.start("phone", {"source": "range", "spectrum": True, "dwell_ms": 100, **FAST})
                await until(lambda: not runner.busy, 8)
            finally:
                runner_mod.NO_SWEEP_S = old
            assert messages[-1]["reason"] == "scan_spectrum"                # arrêt expliqué, jamais à l'aveugle
            assert fake.freq == 7_100_000                                    # aucun balayage avec un pas
            assert fake.levels["SPECTRUM_MODE"] == SCOPE_CENTER
    run(scenario)


def test_ref_is_tuned_to_put_the_noise_low_then_restored(tmp_path):
    async def scenario(fake):
        prepare(fake)
        fake.levels["SPECTRUM_REF"] = 20.0                                   # REF au maximum : bruit haut (60)
        async with station(fake, limits=fast_limits()) as (ctrl, link, gate):
            spectrum = FakeSpectrum()
            runner, messages = make(ctrl, tmp_path, spectrum)
            feeder = asyncio.create_task(spectrum.feed(fake, voices=(7_123_000,)))
            await runner.start("phone", {"source": "range", "spectrum": True, "dwell_ms": 100, **FAST})
            await until(lambda: fake.levels["SPECTRUM_REF"] < 20.0, 8)
            await until(lambda: any(m.get("candidates") for m in messages), 8)
            tuned = fake.levels["SPECTRUM_REF"]
            assert -10.0 <= tuned <= 15.0, tuned
            await runner.stop("user")
            feeder.cancel()
            assert fake.levels["SPECTRUM_REF"] == 20.0                       # REF d'origine remise
    run(scenario)


def test_guided_scan_refused_without_spectrum(tmp_path):
    async def scenario(fake):
        prepare(fake)
        async with station(fake, limits=fast_limits()) as (ctrl, link, gate):
            spectrum = FakeSpectrum()
            spectrum.state = "off"
            runner, _ = make(ctrl, tmp_path, spectrum)
            assert not runner.spectrum_available()
            assert await refusal(runner.start("phone", {"source": "range", "spectrum": True})) == "scan_spectrum"
            runner2, _ = make(ctrl, tmp_path, None)
            assert await refusal(runner2.start("phone", {"source": "range", "spectrum": True})) == "scan_spectrum"
    run(scenario)


# ---------------------------------------------------------------- lot SC3b : pas, mode d'après la forme, présence

ZN, ZSPAN = 475, detect.ZOOM_SPAN_HZ


def zidx(offset_hz: float) -> int:
    return round((ZN - 1) / 2 + offset_hz / (ZSPAN / (ZN - 1)))


def zoom_sweep(r: random.Random, kind: str, duty: float = 0.6, shift: float = 0.0) -> list[int]:
    pts = [20 + r.randint(-3, 3) for _ in range(ZN)]
    talking = r.random() < duty

    def fill(a, b, level):
        for i in range(zidx(a + shift), zidx(b + shift) + 1):
            pts[i] = level + r.randint(-6, 6)
    if kind == "LSB" and talking:
        fill(-2700, -300, 60)
    elif kind == "USB" and talking:
        fill(300, 2700, 60)
    elif kind == "AM":
        pts[zidx(shift)] = 95                              # porteuse toujours là
        if talking:
            fill(-2700, -300, 50)
            fill(300, 2700, 50)
    elif kind == "FM":
        for i in range(zidx(-5000 + shift), zidx(5000 + shift) + 1):        # enveloppe constante
            pts[i] = 60 + r.randint(-2, 2)
    elif kind == "CW" and talking:
        pts[zidx(700 + shift)] = 90
    return pts


def zoom_sweeps(kind: str, n: int = 20, seed: int = 5) -> list[list[int]]:
    r = random.Random(seed)
    return [zoom_sweep(r, kind) for _ in range(n)]


def test_mode_is_recognised_from_the_shape_of_the_signal():
    for kind in ("LSB", "USB", "AM", "FM"):
        assert detect.classify(zoom_sweeps(kind), ZSPAN, channels=True) == kind, kind
    assert detect.classify(zoom_sweeps("CW"), ZSPAN) == "narrow"
    assert detect.classify(zoom_sweeps("none"), ZSPAN) is None
    assert detect.classify(zoom_sweeps("LSB", n=3), ZSPAN) is None          # trop peu de balayages


def test_presence_follows_the_signal_in_the_zoom():
    assert detect.signal_present(zoom_sweeps("LSB", n=6), ZSPAN)
    assert not detect.signal_present(zoom_sweeps("none", n=6), ZSPAN)


def test_cb_stops_on_the_5_khz_channel_whatever_the_sideband():
    lo, hi, n = 27_150_000, 27_970_000, 475
    per = (hi - lo) / (n - 1)
    r = random.Random(2)

    def cb_sweep(top_or_bottom):
        pts = [20 + r.randint(-3, 3) for _ in range(n)]
        a, b = top_or_bottom
        if r.random() < 0.7:
            for i in range(round((a - lo) / per), round((b - lo) / per) + 1):
                pts[i] = 60
        return pts
    for band in ((27_552_300, 27_554_700), (27_555_300, 27_557_700)):        # LSB puis USB sur le canal 27,555
        found = detect.find_stations([cb_sweep(band) for _ in range(16)], lo, hi, "USB", 5_000, channels=True)
        assert [s.hz for s in found] == [27_555_000], (band, found)


def test_amateur_stops_on_the_khz_of_the_suppressed_carrier():
    found = detect.find_stations(sweeps(voices=(7_123_000,)), LOW, HIGH, "LSB", 1_000)
    assert [s.hz for s in found] == [7_123_000]
    assert plan.usual_mode(plan.scan_range(7_100_000, plan.spec_for(3094)), 7_100_000) == "LSB"
    assert plan.usual_mode(plan.scan_range(14_200_000, plan.spec_for(3094)), 14_200_000) == "USB"
    assert plan.usual_mode(plan.scan_range(27_400_000, plan.spec_for(3094)), 27_400_000) is None


def test_guided_scan_zooms_sets_the_recognised_mode_and_holds_on_the_waterfall(tmp_path):
    async def scenario(fake):
        prepare(fake)
        fake.mode = "USB"                                   # 40 m en USB : la BLU d'usage (LSB) d'abord
        fake.dcd = True                                    # squelch ouvert en permanence : ne doit RIEN changer
        async with station(fake, limits=fast_limits()) as (ctrl, link, gate):
            spectrum = FakeSpectrum()
            runner, messages = make(ctrl, tmp_path, spectrum)
            feeder = asyncio.create_task(spectrum.feed(fake, voices=(7_123_000,), kind="AM"))
            await runner.start("phone", {"source": "range", "spectrum": True, "resume": "stop", **FAST})
            await until(lambda: not runner.busy, 12)                        # « rester sur la première station »
            feeder.cancel()
            assert any(m.get("signal_mode") == "AM" for m in messages)
            assert fake.mode == "AM" and fake.freq == 7_123_000            # mode reconnu réglé sur le poste
            records = [json.loads(l) for l in (tmp_path / runner_mod.ZOOM_LOG).read_text().splitlines()]
            assert records[-1]["kind"] == "AM" and records[-1]["hz"] == 7_123_000 and len(records[-1]["sweeps"]) >= 6
            assert messages[-1]["reason"] == "found"
            assert any(m.get("phase") == "identifying" for m in messages)
    run(scenario)


def test_cw_seen_in_the_zoom_is_skipped(tmp_path):
    async def scenario(fake):
        prepare(fake)
        async with station(fake, limits=fast_limits()) as (ctrl, link, gate):
            spectrum = FakeSpectrum()
            runner, messages = make(ctrl, tmp_path, spectrum)
            feeder = asyncio.create_task(spectrum.feed(fake, voices=(7_123_000,), kind="CW"))
            await runner.start("phone", {"source": "range", "spectrum": True, "resume": "stop", **FAST})
            await until(lambda: sum(m.get("phase") == "identifying" for m in messages) >= 2, 15)
            assert not any(m.get("phase") == "listening" for m in messages)   # jamais d'arrêt sur la CW
            await runner.stop("user")
            feeder.cancel()
    run(scenario)


def test_zoom_centred_on_the_filter_middle_like_the_icom():
    """IC-7300MK2 en USB : centre du zoom = cadran + 1,5 kHz (essai du 2026-12-02) ; le mode reste reconnu."""
    r = random.Random(9)
    for kind in ("LSB", "USB", "AM", "FM"):
        z = detect.ZoomWindow(27_430_000)
        for i in range(20):
            assert z.add(0, 27_431_500, zoom_sweep(r, kind, shift=-1500), float(i))
        assert z.offset_hz == -1500 and z.classify(channels=True) == kind, kind
    far = detect.ZoomWindow(27_430_000)
    assert not far.add(0, 27_440_000, zoom_sweep(r, "LSB"), 0.0)          # autre station : refusé


def test_cycle_acquires_then_presents_each_station_for_the_chosen_time(tmp_path):
    async def scenario(fake):
        prepare(fake)
        async with station(fake, limits=fast_limits()) as (ctrl, link, gate):
            spectrum = FakeSpectrum()
            runner, messages = make(ctrl, tmp_path, spectrum)
            feeder = asyncio.create_task(spectrum.feed(fake, voices=(7_123_000, 7_160_500)))
            info = await runner.start("phone", {"source": "range", "spectrum": True, **FAST})
            assert info["acquire_s"] == 1 and info["present_s"] == 1 and info["windows"] == 1
            await until(lambda: sum(m.get("phase") == "listening" for m in messages) >= 2, 15)
            phases = [m.get("phase") for m in messages]
            assert phases.index("acquiring") < phases.index("identifying") < phases.index("listening")
            await until(lambda: phases.count("acquiring") > 0 and
                        [m.get("phase") for m in messages][-1] in ("acquiring", "identifying", "listening"), 5)
            heard = next(m["heard"] for m in reversed(messages) if m.get("heard"))
            assert {h["hz"] for h in heard} <= {7_123_000, 7_160_500} and heard[0]["mode"] == "LSB"
            assert all(h["fresh"] and h["seen"] >= 1 and 0 <= h["stars"] <= 3 for h in heard)
            await runner.stop("user")
            feeder.cancel()
            assert messages[-1]["reason"] == "user"
    run(scenario)


def test_excluded_stations_are_never_presented_and_the_list_is_kept_on_disk(tmp_path):
    async def scenario(fake):
        prepare(fake)
        async with station(fake, limits=fast_limits()) as (ctrl, link, gate):
            spectrum = FakeSpectrum()
            runner, messages = make(ctrl, tmp_path, spectrum)
            assert runner.exclude_add(7_123_000, "LSB") == [{"hz": 7_123_000, "mode": "LSB"}]
            assert runner.exclude_add(7_123_400, "LSB") == [{"hz": 7_123_000, "mode": "LSB"}]   # même station
            assert messages[-1]["excludes"] == [{"hz": 7_123_000, "mode": "LSB"}]
            feeder = asyncio.create_task(spectrum.feed(fake, voices=(7_123_000, 7_160_500)))
            await runner.start("phone", {"source": "range", "spectrum": True, **FAST})
            await until(lambda: sum(m.get("phase") == "listening" for m in messages) >= 2, 20)
            presented = {m["hz"] for m in messages if m.get("phase") == "listening" and m.get("hz")}
            assert presented and all(abs(hz - 7_123_000) >= 1_000 for hz in presented)
            await runner.stop("user")
            feeder.cancel()
            again = ScanRunner(ctrl, dummy_config(), Memories(), tmp_path, spectrum=spectrum)    # relue au redémarrage
            assert again.excludes() == [{"hz": 7_123_000, "mode": "LSB"}] and again.excluded(7_123_000, "LSB")
            assert not again.excluded(7_123_000, "USB")
            assert again.exclude_remove(7_123_000, "LSB") == []
            assert ScanRunner(ctrl, dummy_config(), Memories(), tmp_path, spectrum=spectrum).excludes() == []
    run(scenario)


def test_scan_templates_are_saved_updated_deleted_and_kept_on_disk(tmp_path):
    from trxstation.scan.templates import TemplateError, TemplateStore
    store = TemplateStore(tmp_path)
    cb = {"name": "CB DX haut", "low_hz": 27_500_000, "high_hz": 27_700_000, "modes": ["LSB", "USB"]}
    items = store.save(cb, replace=False)
    assert items == [{"name": "CB DX haut", "low_hz": 27_500_000, "high_hz": 27_700_000, "modes": ["USB", "LSB"],
                      "acquire_s": 20, "present_s": 10, "resume": "resume", "silence": True}]
    with pytest.raises(TemplateError) as err:
        store.save({**cb, "name": "cb dx HAUT"}, replace=False)                   # « Enregistrer sous » : nom pris
    assert err.value.code == "scan_template_exists"
    store.save({**cb, "modes": ["AM"], "present_s": 30}, replace=True)            # « Mettre à jour »
    store.save({"name": "20 m"}, replace=False)                                   # toute la bande, tous les modes
    again = TemplateStore(tmp_path)
    assert [t["name"] for t in again.list()] == ["20 m", "CB DX haut"]
    assert again.list()[1]["modes"] == ["AM"] and again.list()[1]["present_s"] == 30
    assert again.list()[0]["modes"] == ["USB", "LSB", "AM", "FM"] and "low_hz" not in again.list()[0]
    assert [t["name"] for t in again.delete("CB DX HAUT")] == ["20 m"]
    for bad in ({"name": ""}, {"name": "x", "modes": []}, {"name": "x", "low_hz": 27_500_000},
                {"name": "x", "acquire_s": 5}, {"name": "x" * 41}):
        with pytest.raises(TemplateError):
            store.save(bad, replace=True)
    (tmp_path / "scan-modeles.json").write_text("pas du json", encoding="utf-8")
    assert TemplateStore(tmp_path).list() == []                                    # fichier abîmé : ignoré


def test_a_custom_range_stays_inside_one_band_and_one_relay_segment():
    spec = plan.spec_for(3094)
    rng = plan.custom_range(27_500_000, 27_700_000, spec)
    assert (rng.name, rng.low_hz, rng.high_hz) == ("CB", 27_500_000, 27_700_000)
    for low, high in ((27_500_000, 27_502_000), (14_300_000, 14_400_000), (26_000_000, 26_100_000)):
        with pytest.raises(plan.ScanPlanError) as err:
            plan.custom_range(low, high, spec)
        assert err.value.code == "scan_range"


def test_stations_of_a_mode_not_searched_are_never_presented(tmp_path):
    async def scenario(fake):
        prepare(fake)
        async with station(fake, limits=fast_limits()) as (ctrl, link, gate):
            spectrum = FakeSpectrum()
            runner, messages = make(ctrl, tmp_path, spectrum)
            feeder = asyncio.create_task(spectrum.feed(fake, voices=(7_123_000, 7_160_500)))
            info = await runner.start("phone", {"source": "range", "spectrum": True, "modes": ["USB", "AM"],
                                                "low_hz": 7_100_000, "high_hz": 7_190_000, **FAST})
            assert info["range"] == {"name": "40m", "low_hz": 7_100_000, "high_hz": 7_190_000}
            await until(lambda: sum(m.get("phase") == "identifying" for m in messages) >= 3, 20)
            assert not any(m.get("phase") == "listening" for m in messages)      # voix LSB : jamais présentées
            await runner.stop("user")
            feeder.cancel()
    run(scenario)


def test_heard_stations_get_stars_and_old_ones_go_down():
    runner = ScanRunner.__new__(ScanRunner)
    runner._heard, runner._heard_seq = {}, 0
    for _ in range(6):
        runner._note_acquisition(27_400_000, 27_800_000, [27_555_000, 27_455_000])
    runner._note_presented(27_555_000, 27_555_000, "USB", -6.0)
    runner._note_presented(27_455_000, 27_455_000, "USB", 4.0)
    runner._note_acquisition(27_400_000, 27_800_000, [27_555_000, 27_600_000])     # 27 455 n'y est plus
    heard = runner.heard_list()
    assert [h["hz"] for h in heard] == [27_555_000, 27_455_000]                    # l'ancienne descend
    assert heard[0] == {"hz": 27_555_000, "mode": "USB", "s_db": -6.0, "seen": 7, "stars": 3, "fresh": True}
    assert heard[1]["fresh"] is False and heard[1]["stars"] == 3
    runner._note_acquisition(27_400_000, 27_800_000, [27_600_000])
    runner._note_presented(27_600_000, 27_600_000, "AM", None)
    assert [(h["hz"], h["stars"]) for h in runner.heard_list()] == [(27_600_000, 1), (27_455_000, 3), (27_555_000, 3)]   # anciennes : la plus récente d'abord


def test_cb_is_acquired_in_two_windows_of_at_most_500_khz():
    rng = plan.scan_range(27_400_000, plan.spec_for(3094))
    windows = plan.sub_windows(rng)
    assert len(windows) == 2 and windows[0][0] == rng.low_hz and windows[-1][1] == rng.high_hz
    assert all(b - a <= plan.MAX_WINDOW_HZ for a, b in windows)
    assert len(plan.sub_windows(plan.scan_range(7_100_000, plan.spec_for(3094)))) == 1


def test_carriers_steady_digital_and_wide_qrm_are_never_presented():
    r = random.Random(4)

    def custom(fill_fn, n=20):
        out = []
        for _ in range(n):
            pts = [20 + r.randint(-3, 3) for _ in range(ZN)]
            fill_fn(pts)
            out.append(pts)
        return out

    def carrier(pts):
        pts[zidx(0)] = 95                                              # porteuse seule, même en CB
    def digital(pts):
        for i in range(zidx(500), zidx(2500) + 1):                     # bande latérale à énergie constante
            pts[i] = 60 + r.randint(-1, 1)
    def qrm(pts):
        for i in range(zidx(-9500), zidx(9500) + 1):                   # bruit large bande
            pts[i] = 45 + r.randint(-8, 8)
    assert detect.classify(custom(carrier), ZSPAN, channels=True) == "narrow"
    assert detect.classify(custom(digital), ZSPAN, channels=True) == "digital"
    assert detect.classify(custom(qrm), ZSPAN, channels=True) in ("qrm", None)    # zoom tout pris : ambigu, jamais présenté
    assert detect.classify(zoom_sweeps("USB"), ZSPAN, channels=True) == "USB"      # une voix reste une voix


def test_moving_up_to_the_next_window_sets_the_high_edge_first(tmp_path):
    async def scenario(fake):
        prepare(fake)
        fake.freq = 27_400_000
        fake.levels.update({"SPECTRUM_EDGE_LOW": 27_150_000, "SPECTRUM_EDGE_HIGH": 27_560_000})
        async with station(fake, limits=fast_limits()) as (ctrl, link, gate):
            runner, _ = make(ctrl, tmp_path, FakeSpectrum())
            order = []
            real = ctrl.set_scope_level

            async def watch(name, value):
                if name.startswith("SPECTRUM_EDGE"):
                    order.append(name)
                    low, high = fake.levels["SPECTRUM_EDGE_LOW"], fake.levels["SPECTRUM_EDGE_HIGH"]
                    if name.endswith("LOW") and value >= high or name.endswith("HIGH") and value <= low:
                        raise AssertionError(f"borne refusée par le poste : {name} {value}")
                await real(name, value)
            ctrl.set_scope_level = watch
            await runner._set_edges(27_560_000, 27_970_000)                  # fenêtre 2/2 de la CB
            assert order == ["SPECTRUM_EDGE_HIGH", "SPECTRUM_EDGE_LOW"]
            order.clear()
            await runner._set_edges(27_150_000, 27_560_000)                  # retour vers le bas
            assert order == ["SPECTRUM_EDGE_LOW", "SPECTRUM_EDGE_HIGH"]
    run(scenario)


def test_waterfall_speed_is_fast_during_the_scan_then_restored(tmp_path):
    async def scenario(fake):
        prepare(fake)
        async with station(fake, limits=fast_limits()) as (ctrl, link, gate):
            spectrum = FakeSpectrum()
            runner, messages = make(ctrl, tmp_path, spectrum)
            feeder = asyncio.create_task(spectrum.feed(fake))
            await runner.start("phone", {"source": "range", "spectrum": True, **FAST})
            await until(lambda: spectrum.speed == "fast", 5)
            await runner.stop("user")
            feeder.cancel()
            assert spectrum.speeds == ["fast", "mid"] and spectrum.speed == "mid"
    run(scenario)


def test_20_m_edges_are_rounded_to_the_khz_like_the_rig(tmp_path):
    """Essai du 2026-12-02 : le haut du 20 m (segment 14 349 999 Hz) relu 14 349 000 par le poste = scan arrêté."""
    async def scenario(fake):
        prepare(fake)
        fake.freq, fake.mode = 14_200_000, "USB"
        async with station(fake, limits=fast_limits()) as (ctrl, link, gate):
            real = ctrl.set_scope_level

            async def rounding(name, value):                     # le poste arrondit les bornes au kHz
                if name.startswith("SPECTRUM_EDGE"):
                    value = int(value) // 1000 * 1000
                await real(name, value)
            ctrl.set_scope_level = rounding
            spectrum = FakeSpectrum()
            runner, messages = make(ctrl, tmp_path, spectrum)
            feeder = asyncio.create_task(spectrum.feed(fake))
            await runner.start("phone", {"source": "range", "spectrum": True, **FAST})
            await until(lambda: any(m.get("phase") == "acquiring" for m in messages), 5)
            assert runner.busy and fake.levels["SPECTRUM_EDGE_HIGH"] == 14_347_000         # phonie IARU : 3 kHz sous le haut
            await runner.stop("user")
            feeder.cancel()
    run(scenario)


def test_agc_is_restored_quietly_once_the_rig_leaves_fm(tmp_path):
    from trxstation.gateway.cat import RigError

    async def scenario(fake):
        prepare(fake)
        async with station(fake, limits=fast_limits()) as (ctrl, link, gate):
            real = ctrl.set_level

            async def no_agc_in_fm(name, value):                 # IC-7300 : pas de CAG en FM (RPRT -9)
                if name == "AGC" and fake.mode == "FM":
                    raise RigError(-9, "commande rejetée par le poste")
                await real(name, value)
            ctrl.set_level = no_agc_in_fm
            runner, messages = make(ctrl, tmp_path, None)
            await runner.start("phone", {"source": "range", "step_hz": 1000, "dwell_ms": 100})
            await until(lambda: fake.levels["AGC"] == 2, 5)
            fake.mode = "FM"                                      # station FM présentée, puis arrêt
            await runner.stop("user")
            assert messages[-1]["differences"] == [] and fake.levels["AGC"] == 2 and runner.pending_restore
            fake.mode = "USB"                                     # l'opérateur repasse en BLU
            stop = asyncio.Event()
            task = asyncio.create_task(runner.run(stop))
            await until(lambda: fake.levels["AGC"] == 3, 15)
            stop.set()
            await task
            assert not runner.pending_restore
    run(scenario)


def test_a_voice_talking_without_pause_is_not_taken_for_digital():
    """Essai du 2026-12-02 (14,250 et 14,225 MHz) : voix continue = énergie totale constante, mais chaque fréquence
    fluctue ; un mode numérique garde des raies stables."""
    r = random.Random(11)
    voice, digital = [], []
    for _ in range(16):
        v = [20 + r.randint(-3, 3) for _ in range(ZN)]
        d = list(v)
        for i in range(zidx(300), zidx(2700) + 1):
            v[i] = 20 + r.randint(10, 60)                       # formants qui bougent, sans aucune pause
            d[i] = 60 + r.randint(-2, 2)
        voice.append(v)
        digital.append(d)
    assert detect.classify(voice, ZSPAN) == "USB"
    assert detect.classify(digital, ZSPAN) == "digital"


def test_dial_is_corrected_from_the_zoom_to_the_khz_of_the_carrier():
    r = random.Random(12)

    def talking(lo, hi, shift):                                # voix sans pause, formants qui bougent
        pts = [20 + r.randint(-3, 3) for _ in range(ZN)]
        for i in range(zidx(lo + shift), zidx(hi + shift) + 1):
            pts[i] = 20 + r.randint(10, 60)
        return pts
    z = detect.ZoomWindow(14_249_000)                          # repéré 1 kHz trop bas dans le waterfall large
    for i in range(16):                                        # QSO sur 14,250 : voix de +1 300 à +3 700 Hz du cadran
        assert z.add(0, 14_250_500, talking(300, 2700, 1000 - 1500), float(i))
    assert z.classify(False) == "USB"
    assert z.refine("USB", 1000) == 1000                       # porteuse du QSO : 14,250 MHz
    lsb = detect.ZoomWindow(7_123_000)
    for i in range(16):
        lsb.add(0, 7_121_500, talking(-2700, -300, 1500), float(i))
    assert lsb.refine("LSB", 1000) is None                     # déjà sur la porteuse : rien à corriger


def test_amateur_bands_scan_only_their_iaru_phone_portions():
    """Plan de bandes IARU Région 1 (HF, 16 octobre 2020) : CW, numérique, balises et satellites jamais scannés."""
    spec = plan.spec_for(3094)
    forty = plan.scan_range(7_100_000, spec)
    assert plan.scan_windows(forty) == [(7_053_000, 7_200_000)]
    channels = plan.range_channels(forty, 7_100_000, 1000)
    assert min(channels) == 7_053_000 and 7_040_000 not in channels
    twenty = plan.scan_range(14_200_000, spec)
    assert plan.scan_windows(twenty) == [(14_112_000, 14_347_000)]
    ten = plan.scan_range(28_500_000, spec)
    assert plan.phone_parts(ten) == [(28_320_000, 29_200_000), (29_520_000, 29_697_000)]
    assert not plan.voice_ok(ten, 29_400_000)                     # satellites
    thirty = plan.scan_range(10_120_000, spec)
    assert plan.phone_parts(thirty) == [] and plan.range_channels(thirty, 10_120_000, 1000) == []
    cb = plan.scan_range(27_400_000, spec)
    assert plan.phone_parts(cb) == [(cb.low_hz, cb.high_hz)]      # CB : aucune restriction


def test_a_voice_with_neighbouring_qsos_in_the_zoom_is_still_recognised():
    """Essai du 2026-12-02 sur 20 m (QSO sur 14 178, 14 186, 14 192…) : les voisins du zoom faisaient conclure « QRM »."""
    r = random.Random(13)
    sweeps_ = []
    for _ in range(16):
        pts = [20 + r.randint(-3, 3) for _ in range(ZN)]
        for lo, hi in ((300, 2700), (6300, 8700), (-8700, -6300)):     # la station et deux QSO voisins (USB)
            for i in range(zidx(lo), zidx(hi) + 1):
                pts[i] = 20 + r.randint(10, 60)
        sweeps_.append(pts)
    assert detect.classify(sweeps_, ZSPAN) == "USB"

def test_real_20m_zooms_are_recognised_and_put_on_the_right_khz():
    """Zooms relevés sur minix-bzh le 2026-12-02 (IC-7300MK2, 20 m chargé) avec les QSO notés par l'opérateur :
    voix reconnue en USB, cadran recalé sur le kHz de la porteuse (147 -> 148, 278 -> 279), bruit écarté."""
    import json
    path = Path(__file__).parent / "data" / "scan_zooms_20m.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        kind = detect.classify(r["sweeps"], r["span_hz"], r.get("channels", False), r["offset_hz"])
        if r["qso_hz"] is None:
            assert kind not in ("USB", "LSB", "AM", "FM"), r["hz"]
            continue
        assert kind == "USB", r["hz"]
        shift = detect.refine_dial(r["sweeps"], r["span_hz"], kind, r["offset_hz"], 1000) or 0
        assert r["hz"] + shift == r["qso_hz"], (r["hz"], shift)


def test_an_amateur_ssb_always_takes_the_usual_sideband():
    assert runner_mod.amateur_side("LSB", False, "USB") == "USB"          # 20 m : voix vue en LSB = USB
    assert runner_mod.amateur_side("USB", False, "LSB") == "LSB"          # 40 m
    assert runner_mod.amateur_side("LSB", True, "USB") == "LSB"           # CB : côté lu sur le zoom
    assert runner_mod.amateur_side("AM", False, "USB") == "AM"
    assert runner_mod.amateur_side("FM", False, "USB") == "FM"

