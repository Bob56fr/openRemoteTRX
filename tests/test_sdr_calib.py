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
    choice = calib.choose_tx_gain(levels)
    assert calib.floor_db(None, choice) is None                         # sans « bruit » sans émission : pas de plancher
    quiet = [{"ant": "A", "lna": 4, "gr": 40, "noise_dbfs": -118.0}]
    assert calib.floor_db(quiet, choice) == 96.0
    assert calib.tx_noise_dbc(levels, choice) == -68.0                  # bruit de l'émetteur 5 kHz à côté


def test_missing_carrier_is_flagged_and_ignored() -> None:
    # essai du 2026-12-15 : porteuse lancée après le début de l'épreuve, trois crans mesurés sans elle
    levels = [{"ant": "A", "lna": 8, "gr": 59, "carrier_dbfs": -106.2, "noise_dbfs": -106.3, "peak_dbfs": -53.8, "overload": False},
              {"ant": "A", "lna": 4, "gr": 40, "carrier_dbfs": -91.6, "noise_dbfs": -92.4, "peak_dbfs": -37.2, "overload": False},
              {"ant": "B", "lna": 8, "gr": 59, "carrier_dbfs": -84.9, "noise_dbfs": -105.4, "peak_dbfs": -53.0, "overload": False},
              {"ant": "B", "lna": 4, "gr": 40, "carrier_dbfs": -26.6, "noise_dbfs": -59.2, "peak_dbfs": -25.2, "overload": False}]
    assert [calib.carrier_ok(r) for r in levels] == [False, False, True, True]
    assert calib.choose_tx_gain(levels)["ant"] == "B"
    assert calib.isolation(levels) is None                              # rien de valable sur l'entrée A
    sheet = calib.summarize("S", "bascule_b", 27_430_000, 25.0, levels, [], -4.6, now=0)
    assert sheet["missing"] == 2 and sheet["floor_db"] is None


def test_isolation_extrapolated_with_the_real_gain() -> None:
    # entrée A au gain minimal, entrée B au gain moyen (A saturerait au même cran) : écart ramené au gain réel
    levels = [{"ant": "A", "lna": 8, "gr": 59, "carrier_dbfs": -42.8, "noise_dbfs": -110.0, "peak_dbfs": -40.0,
               "overload": False, "gain_db": -4.95},
              {"ant": "B", "lna": 4, "gr": 40, "carrier_dbfs": -34.4, "noise_dbfs": -95.0, "peak_dbfs": -33.0,
               "overload": False, "gain_db": 54.71}]
    assert calib.isolation(levels) == pytest.approx((-42.8 + 4.95) - (-34.4 - 54.71), abs=0.1)   # ≈ 51 dB (AN0 : ≈ 50)


def test_sheet_is_kept_per_serial_and_montage(tmp_path: Path) -> None:
    sheet = calib.summarize("170502E910", "bascule_b", 29_540_000, 5.0,
                            [{"ant": "A", "lna": 4, "gr": 40, "carrier_dbfs": -22.0, "noise_dbfs": -90.0,
                              "peak_dbfs": -19.0, "overload": False}],
                            [{"what": "gain", "delay_ms": 24.1}, {"what": "ant", "delay_ms": 16.9},
                             {"what": "gain", "delay_ms": None}], -15.0, now=1_797_000_000)
    assert sheet["ppm"] == pytest.approx(-0.508, abs=0.001) and sheet["delays_ms"] == {"gain": 24.1, "ant": 16.9}
    assert sheet["guard_ms"] == 100 and sheet["tx_gain"]["lna"] == 4 and sheet["floor_db"] is None
    assert sheet["tx_noise_dbc"] == -68.0 and sheet["missing"] == 0 and sheet["format"] == 2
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


def test_module_calibration_against_the_fake_core(tmp_path: Path, monkeypatch) -> None:
    tx = tmp_path / "tx"                                               # fichier témoin : la porteuse existe s'il est là
    monkeypatch.setenv("FAKE_SDR_TX", str(tx))

    async def scenario():
        sd = cfgmod.Sdr(enabled=True, serial="TEST1234", lines_per_s=10, driver="sdrplay")
        svc = SdrService(sd, tmp_path, None, core_prefix=FAKE, emit=lambda code, **kw: None)
        svc.note_use(True)
        task = asyncio.ensure_future(svc.run())
        try:
            carrier = 29_540_000
            steps = [["A", 4, 40], ["A", 8, 59], ["B", 4, 40], ["A", 0, 20]]
            quiet = await svc.calibrate({"test": "noise", "carrier_hz": carrier, "steps": steps})   # sans émission
            assert all(r["carrier_ok"] is False for r in quiet["levels"])
            tx.write_text("1")
            lv = await svc.calibrate({"test": "levels", "carrier_hz": carrier,
                                      "steps": [["A", 4, 40], ["A", 8, 59], ["B", 4, 40], ["A", 0, 20]]})
            got = {(r["ant"], r["lna"], r["gr"]): r for r in lv["levels"]}
            for key in got:
                expected = fake.cal_level(key[1], key[2], key[0])
                assert got[key]["carrier_dbfs"] == pytest.approx(expected + calib.scallop_db(7.5, 4096, 2e6), abs=0.2)
            assert got[("A", 0, 20)]["overload"] is True and got[("A", 4, 40)]["overload"] is False
            assert lv["missing"] == 0 and all(isinstance(r["gain_db"], float) for r in lv["levels"])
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
            assert sheet["floor_db"] == pytest.approx(90.0, abs=0.5)        # porteuse - bruit du SDR sans émission
            assert sheet["tx_noise_dbc"] == pytest.approx(-60.0, abs=0.5)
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


# ------------------------------------------------------------------ page et passerelle (lot AN2b)


def test_page_calibration_code_runs_under_node() -> None:
    import shutil
    import subprocess
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node absent")
    root = Path(__file__).resolve().parents[1]
    done = subprocess.run([node, str(root / "tests" / "js" / "sdrcalib_test.js")], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def _gw_session(sent, arbiter, calls, cid="phone", role="operator"):
    import json
    from types import SimpleNamespace
    from trxstation.gateway.api.session import ControlSession
    async def disconnect_client(client_id):
        return None
    ptt = {"state": "TX"}
    ctrl = SimpleNamespace(snapshot=lambda: SimpleNamespace(state=ptt["state"]), heartbeat=lambda c: None,
                           disconnect_client=disconnect_client,
                           config=SimpleNamespace(rig=SimpleNamespace(), safety=SimpleNamespace(allow_replay=False)))
    s = ControlSession(cid, ctrl, SimpleNamespace(state=SimpleNamespace(frequency_hz=29_540_000, mode="FM")), None,
                       None, sent.append, role=role)

    async def sdr_call(data):
        calls.append(data)
        return {"test": data["args"].get("test")}
    s.sdr_call, s.sdr_arbiter, s.on_sdr_view = sdr_call, arbiter, (lambda sess, on: None)
    s.cmd = lambda **m: asyncio.run(s.on_message(json.dumps(m)))
    s.ptt = ptt
    return s


def test_gateway_takes_the_sdr_for_calibration_and_gives_it_back() -> None:
    from trxstation.gateway.sdr_owner import PURPOSE_CALIB, SdrArbiter
    now = [1000.0]
    sessions = []
    arb = SdrArbiter(lambda: sessions, clock=lambda: now[0])
    sent, calls = [], []
    s = _gw_session(sent, arb, calls)
    sessions.append(s)
    s.cmd(cmd="sdr", id=1, action="calibrate", args={"test": "get", "montage": "bascule_b"})
    assert sent[-1]["ok"] is True and not arb.held                   # lire la fiche ne prend pas le SDR
    s.cmd(cmd="sdr", id=2, action="calibrate", args={"test": "levels", "carrier_hz": 29_540_000,
                                                     "steps": [["A", 4, 40]], "client": "pirate"})
    assert sent[-1]["ok"] is True and arb.owned_by("phone") and arb.owner["purpose"] == PURPOSE_CALIB
    assert calls[-1]["args"] == {"test": "levels", "carrier_hz": 29_540_000, "steps": [["A", 4, 40]]}
    other_sent = []
    other = _gw_session(other_sent, arb, calls, cid="tablet")
    sessions.append(other)
    other.cmd(cmd="sdr", id=3, action="calibrate", args={"test": "levels", "carrier_hz": 7_000_000, "steps": [["A", 4, 40]]})
    assert other_sent[-1]["reason"] == "sdr_busy" and other_sent[-1]["what"] == PURPOSE_CALIB
    other.cmd(cmd="sdr", id=4, action="watch", args={"on": True})
    assert other_sent[-1]["reason"] == "sdr_busy"
    assert arb.release_if_idle() is False and arb.held                 # la fin d'une diffusion ne la rend pas
    s.cmd(cmd="sdr", id=5, action="calibrate", args={"test": "end"})
    assert sent[-1]["data"] == {"released": True} and not arb.held
    # bail : rendu de lui-même après 10 min sans épreuve, prolongé à chaque épreuve
    s.cmd(cmd="sdr", id=6, action="calibrate", args={"test": "frequency", "carrier_hz": 29_540_000})
    now[0] += 500
    s.cmd(cmd="sdr", id=7, action="calibrate", args={"test": "frequency", "carrier_hz": 29_540_000})
    now[0] += 500
    assert arb.expire() is False and arb.held
    now[0] += 200
    assert arb.expire() is True and not arb.held
    # connexion fermée pendant l'étalonnage : SDR rendu
    s.cmd(cmd="sdr", id=8, action="calibrate", args={"test": "frequency", "carrier_hz": 29_540_000})
    assert arb.held
    asyncio.run(s.close())
    assert not arb.held


def test_calibration_refused_to_visitors_and_during_own_broadcast() -> None:
    from trxstation.gateway.sdr_owner import SdrArbiter
    sessions = []
    arb = SdrArbiter(lambda: sessions)
    sent, calls = [], []
    v = _gw_session(sent, arb, calls, role="listener")
    v.cmd(cmd="sdr", id=1, action="calibrate", args={"test": "frequency", "carrier_hz": 29_540_000})
    assert sent[-1].get("ok") is not True and not arb.held and calls == []
    s = _gw_session(sent, arb, calls)
    sessions.append(s)
    arb.take("phone")                                                  # sa propre diffusion depuis le SDR
    s.cmd(cmd="sdr", id=2, action="calibrate", args={"test": "frequency", "carrier_hz": 29_540_000})
    assert sent[-1]["reason"] == "sdr_busy" and arb.owner["purpose"] == "diffusion" and calls == []


def test_gateway_requires_the_carrier_and_flags_a_transmission_that_stops() -> None:
    from trxstation.gateway.sdr_owner import SdrArbiter
    sessions = []
    arb = SdrArbiter(lambda: sessions)
    sent, calls = [], []
    s = _gw_session(sent, arb, calls)
    sessions.append(s)
    s.ptt["state"] = "RX"
    s.cmd(cmd="sdr", id=1, action="calibrate", args={"test": "levels", "carrier_hz": 29_540_000, "steps": [["A", 4, 40]]})
    assert sent[-1]["reason"] == "sdr_calib_no_tx" and not arb.held and calls == []   # rien pris, rien mesuré
    s.cmd(cmd="sdr", id=2, action="calibrate", args={"test": "noise", "carrier_hz": 29_540_000, "steps": [["A", 4, 40]]})
    assert sent[-1]["ok"] is True and arb.held
    s.ptt["state"] = "TX"
    s.cmd(cmd="sdr", id=3, action="calibrate", args={"test": "noise", "carrier_hz": 29_540_000, "steps": [["A", 4, 40]]})
    assert sent[-1]["reason"] == "sdr_calib_tx"

    async def stops_during(data):                                      # l'émission s'arrête pendant la mesure
        calls.append(data)
        s.ptt["state"] = "RX"
        return {"test": data["args"]["test"]}
    s.sdr_call = stops_during
    s.cmd(cmd="sdr", id=4, action="calibrate", args={"test": "frequency", "carrier_hz": 29_540_000})
    assert sent[-1]["ok"] is True and sent[-1]["data"]["tx_dropped"] is True

