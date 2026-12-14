# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Étalonnage du SDR, lot AN2a (docs/analyseur-signal-cahier-des-charges.md § 17) : calculs (trxstation/sdr/calib.py)
et épreuves du module contre le faux sdr-core 1.1 (porteuse simulée qui suit le gain et l'entrée)."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from trxstation import config as cfgmod
from trxstation.devtools import fake_sdr_core as fake
from trxstation.sdr import calib
from trxstation.sdr.service import SdrService

FAKE = [sys.executable, "-m", "trxstation.devtools.fake_sdr_core"]


def _frames(level_of, marks=(), n=200, blk=4096, fs=2e6, foff=7.5):
    rows = [(i * blk, level_of(i * blk), level_of(i * blk) - 60, level_of(i * blk) + 3) for i in range(n)]
    out = [{"t": "event", "name": "mark", "what": w, "at": at} for w, at in marks]
    for k in range(0, n, 20):
        part = rows[k:k + 20]
        out.append({"t": "meas", "at": part[0][0], "blk": blk, "fs": fs, "db": [r[1] for r in part],
                    "ndb": [r[2] for r in part], "pk": [r[3] for r in part]})
    out.append({"t": "meas_end", "foff_hz": foff, "blocks": n, "overload": 0})
    return out


def test_collect_ignores_malformed_frames_and_keeps_order() -> None:
    frames = _frames(lambda s: -30.0, n=40)
    frames.insert(0, {"t": "meas", "at": "x"})
    frames.append({"t": "meas", "at": 0, "blk": 4096, "fs": 2e6, "db": [float("nan")], "ndb": [0.0], "pk": [0.0]})
    frames.append({"t": "event", "name": "refused", "detail": "entrée d'antenne non réglable sur ce SDR"})
    cap = calib.collect(frames)
    assert len(cap.blocks) == 40 and cap.foff_hz == 7.5 and cap.refused and abs(cap.blk_ms - 2.048) < 1e-6
    assert calib.whole(cap)["carrier_dbfs"] == pytest.approx(-30.0, abs=0.1)


def test_delays_are_measured_from_each_mark() -> None:
    fs, blk = 2e6, 4096
    change_at, effect = 100 * blk, 100 * blk + int(0.040 * fs)       # effet 40 ms après la commande
    cap = calib.collect(_frames(lambda s: -30.0 if s < effect else -50.0, marks=[("gain", change_at)], n=400, foff=0))
    row = calib.delays(cap)[0]
    assert row["what"] == "gain" and row["before_dbfs"] == -30.0 and row["after_dbfs"] == -50.0
    assert 40 <= row["delay_ms"] <= 40 + 2 * cap.blk_ms
    flat = calib.collect(_frames(lambda s: -30.0, marks=[("ant", change_at)], n=400))
    assert calib.delays(flat)[0]["delay_ms"] is None                  # rien ne bouge : rien d'affirmé
    assert calib.guard_ms([4.0, 24.1, 61.0]) == 130 and calib.guard_ms([]) == 150 and calib.guard_ms([10]) == 100


def test_level_correction_frequency_and_choice() -> None:
    assert calib.scallop_db(0, 4096, 2e6) == 0.0
    assert calib.scallop_db(150, 4096, 2e6) == pytest.approx(1.40, abs=0.05)   # vu sur le vrai sdr-core (-1,4 dB)
    assert calib.scallop_db(5000, 4096, 2e6) == 0.0
    assert calib.ppm(-15.0, 29_540_000) == pytest.approx(-0.508, abs=0.001)    # essai AN0
    levels = [{"ant": "A", "lna": 2, "gr": 30, "carrier_dbfs": -2.0, "noise_dbfs": -70.0, "peak_dbfs": 0.0, "overload": True},
              {"ant": "A", "lna": 4, "gr": 40, "carrier_dbfs": -22.0, "noise_dbfs": -90.0, "peak_dbfs": -19.0, "overload": False},
              {"ant": "A", "lna": 8, "gr": 59, "carrier_dbfs": -43.0, "noise_dbfs": -110.0, "peak_dbfs": -40.0, "overload": False},
              {"ant": "B", "lna": 4, "gr": 40, "carrier_dbfs": -67.0, "noise_dbfs": -95.0, "peak_dbfs": -60.0, "overload": False}]
    assert calib.choose_tx_gain(levels) == {"ant": "A", "lna": 4, "gr": 40, "carrier_dbfs": -22.0}
    assert calib.choose_tx_gain(levels[:1]) is None                   # que de la saturation : aucun cran conseillé
    assert calib.choose_tx_gain([levels[2]])["gr"] == 59              # trop faible partout : le plus fort quand même
    assert calib.isolation(levels) == 45.0
    assert calib.floor_db(levels, calib.choose_tx_gain(levels)) == 68.0


def test_sheet_is_kept_per_serial_and_montage(tmp_path: Path) -> None:
    sheet = calib.summarize("170502E910", "bascule_b", 29_540_000, 5.0,
                            [{"ant": "A", "lna": 4, "gr": 40, "carrier_dbfs": -22.0, "noise_dbfs": -90.0,
                              "peak_dbfs": -19.0, "overload": False}],
                            [{"what": "gain", "delay_ms": 24.1}, {"what": "ant", "delay_ms": 16.9},
                             {"what": "gain", "delay_ms": None}], -15.0, now=1_797_000_000)
    assert sheet["ppm"] == pytest.approx(-0.508, abs=0.001) and sheet["delays_ms"] == {"gain": 24.1, "ant": 16.9}
    assert sheet["guard_ms"] == 100 and sheet["tx_gain"]["lna"] == 4 and sheet["floor_db"] == 68.0
    path = calib.save(tmp_path, sheet)
    assert path.name == "170502E910-bascule_b.json"
    assert calib.load(tmp_path, "170502E910", "bascule_b") == sheet
    assert calib.load(tmp_path, "AUTRE", "bascule_b") is None          # autre SDR : étalonnage à refaire
    assert calib.load(tmp_path, "170502E910", "coupleur") is None
    with pytest.raises(calib.CalibError):
        calib.summarize("X", "n_importe", 7_000_000, None, [], [], None)
    with pytest.raises(calib.CalibError):
        calib.calib_path(tmp_path, "X", "../etc")


class _Bus:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.on_call = self.on_connect = None

    async def run_forever(self) -> None:
        await asyncio.Event().wait()

    async def send(self, message: dict) -> None:
        self.sent.append(message)

    async def publish(self, *a, **k) -> None:
        pass


def test_module_calibration_against_the_fake_core(tmp_path: Path) -> None:
    async def scenario():
        sd = cfgmod.Sdr(enabled=True, serial="TEST1234", lines_per_s=10, driver="sdrplay")
        svc = SdrService(sd, tmp_path, None, core_prefix=FAKE, emit=lambda code, **kw: None)
        svc.note_use(True)
        task = asyncio.ensure_future(svc.run())
        try:
            carrier = 29_540_000
            lv = await svc.calibrate({"test": "levels", "carrier_hz": carrier,
                                      "steps": [["A", 4, 40], ["A", 8, 59], ["B", 4, 40], ["A", 0, 20]]})
            got = {(r["ant"], r["lna"], r["gr"]): r for r in lv["levels"]}
            for key in got:
                expected = fake.cal_level(key[1], key[2], key[0])
                assert got[key]["carrier_dbfs"] == pytest.approx(expected + calib.scallop_db(7.5, 4096, 2e6), abs=0.2)
            assert got[("A", 0, 20)]["overload"] is True and got[("A", 4, 40)]["overload"] is False
            dl = await svc.calibrate({"test": "delays", "carrier_hz": carrier, "steps": [["A", 4, 40], ["A", 8, 59]]})
            measured = {r["what"]: r["delay_ms"] for r in dl["delays"] if r["delay_ms"] is not None}
            assert set(measured) == {"gain", "ant"}
            assert all(fake.CAL_DELAY_S * 1000 <= d <= fake.CAL_DELAY_S * 1000 + 15 for d in measured.values())
            fr = await svc.calibrate({"test": "frequency", "carrier_hz": carrier})
            assert fr["foff_hz"] == 7.5 and fr["ppm"] == pytest.approx(0.254, abs=0.001)
            saved = await svc.calibrate({"test": "save", "montage": "bascule_b", "carrier_hz": carrier, "power_w": 5,
                                         "levels": lv["levels"], "delays": dl["delays"], "foff_hz": fr["foff_hz"]})
            sheet = saved["sheet"]
            assert sheet["isolation_db"] == pytest.approx(fake.CAL_ISOL, abs=0.1)
            assert sheet["tx_gain"]["ant"] == "A" and sheet["serial"] == "TEST1234"
            assert (await svc.calibrate({"test": "get", "montage": "bascule_b"}))["sheet"] == sheet
            with pytest.raises(calib.CalibError):
                await svc.calibrate({"test": "levels", "carrier_hz": carrier, "steps": [["C", 4, 40]]})
            with pytest.raises(calib.CalibError):
                await svc.calibrate({"test": "frequency", "carrier_hz": "29 MHz"})
            assert svc.calibrating is False
        finally:
            svc.stop()
            await asyncio.wait_for(task, 10)
    asyncio.run(scenario())


def test_calibration_refuses_when_the_core_is_not_running(tmp_path: Path) -> None:
    sd = cfgmod.Sdr(enabled=True, serial="TEST1234")
    svc = SdrService(sd, tmp_path, None, core_prefix=FAKE, emit=lambda code, **kw: None)
    with pytest.raises(calib.CalibError):
        asyncio.run(svc.measure(300))
