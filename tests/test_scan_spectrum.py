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

LOW, HIGH, POINTS = 7_000_000, 7_200_000, 475
HZ_PER_POINT = (HIGH - LOW) / (POINTS - 1)


def index(hz: float) -> int:
    return round((hz - LOW) / HZ_PER_POINT)


def sweep(rng: random.Random, voices=(), carriers=(), wide=(), duty=0.6) -> list[int]:
    """Bruit de 20 ± 3 ; voix BLU (2,4 kHz sous la porteuse supprimée en LSB) présente `duty` du temps ; porteuse sur un
    point ; QRM large bande."""
    pts = [20 + rng.randint(-3, 3) for _ in range(POINTS)]
    for top in voices:                                   # LSB : de top - 2 700 Hz à top - 300 Hz
        if rng.random() < duty:
            for i in range(index(top - 2700), index(top - 300) + 1):
                pts[i] = 60 + rng.randint(-5, 5)
    for hz in carriers:
        pts[index(hz)] = 90
    for a, b in wide:
        for i in range(index(a), index(b) + 1):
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
    def __init__(self, points):
        self.mode, self.f1_hz, self.f2_hz, self.points = 1, LOW, HIGH, points


class FakeSpectrum:
    def __init__(self):
        self.listeners, self.state = [], "ok"

    def snapshot(self):
        return {"state": self.state}

    def add_listener(self, cb):
        self.listeners.append(cb)

    def remove_listener(self, cb):
        self.listeners.remove(cb)

    async def feed(self, fake, voices=(), seconds=30.0):
        r, loop = random.Random(3), asyncio.get_running_loop()
        end = loop.time() + seconds
        while loop.time() < end:
            if fake.levels.get("SPECTRUM_MODE") == SCOPE_FIXED:       # le poste n'envoie ces bornes qu'en mode fixe
                for cb in list(self.listeners):
                    cb(FakeSweep(sweep(r, voices=voices)))
            await asyncio.sleep(0.03)


class Memories:
    def list(self):
        return []


def prepare(fake):
    fake.freq, fake.mode, fake.passband = 7_100_000, "LSB", 2400
    fake.funcs["TUNER"] = 0
    fake.levels.update({"AGC": 3, "SPECTRUM_MODE": SCOPE_CENTER, "SPECTRUM_EDGE_LOW": 7_000_000,
                        "SPECTRUM_EDGE_HIGH": 7_050_000})
    fake.writable_levels |= {"SPECTRUM_MODE", "SPECTRUM_EDGE_LOW", "SPECTRUM_EDGE_HIGH"}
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
                                                "spectrum": True})
            assert info["spectrum"] is True
            await until(lambda: fake.levels["SPECTRUM_MODE"] == SCOPE_FIXED, 3)
            assert (fake.levels["SPECTRUM_EDGE_LOW"], fake.levels["SPECTRUM_EDGE_HIGH"]) == (LOW, HIGH)
            origin = json.loads((tmp_path / FILE_NAME).read_text(encoding="utf-8"))
            assert origin["scope_mode"] == SCOPE_CENTER and origin["edge_high"] == 7_050_000
            visited = set()
            for _ in range(80):
                visited.add(fake.freq)
                await asyncio.sleep(0.03)
            await runner.stop("user")
            feeder.cancel()
            visited.discard(7_100_000)
            assert visited and all(abs(f - 7_123_000) <= 600 or abs(f - 7_160_500) <= 600 for f in visited), visited
            assert (fake.levels["SPECTRUM_MODE"], fake.levels["SPECTRUM_EDGE_LOW"],
                    fake.levels["SPECTRUM_EDGE_HIGH"]) == (SCOPE_CENTER, 7_000_000, 7_050_000)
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
            await runner.start("phone", {"source": "range", "spectrum": True, "dwell_ms": 100})
            await until(lambda: any(m.get("phase") == "watching" for m in messages), 5)
            await asyncio.sleep(1.0)
            assert fake.freq == 7_100_000                                  # aucun QSY, aucun relais
            await runner.stop("user")
            feeder.cancel()
    run(scenario)


def test_silent_spectrum_falls_back_to_the_step_scan(tmp_path):
    async def scenario(fake):
        prepare(fake)
        async with station(fake, limits=fast_limits()) as (ctrl, link, gate):
            runner, messages = make(ctrl, tmp_path, FakeSpectrum())          # aucun balayage ne vient
            runner_mod = __import__("trxstation.scan.runner", fromlist=["x"])
            old, runner_mod.SPECTRUM_STALE_S = runner_mod.SPECTRUM_STALE_S, 0.5
            try:
                await runner.start("phone", {"source": "range", "spectrum": True, "dwell_ms": 100})
                await until(lambda: fake.freq != 7_100_000, 5)             # retour au scan avec un pas
                assert any(m.get("spectrum") is False for m in messages)
                await runner.stop("user")
            finally:
                runner_mod.SPECTRUM_STALE_S = old
            assert fake.levels["SPECTRUM_MODE"] == SCOPE_CENTER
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
