# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Scan de fréquences (docs/scan-cahier-des-charges.md, lot SC1) : calculs de la plage et tests de PANNE du moteur
sur le faux rigctld (aucun matériel). Le scan est RÉCEPTION SEULE : aucun de ces scénarios ne doit jamais émettre."""
from __future__ import annotations

import asyncio
import json

import pytest

from test_safety import fast_limits, refusal, run, station, until

from trxstation.gateway.api.protocol import ProtocolError, parse_command
from trxstation.gateway.safety import Refused
from trxstation.scan import plan
from trxstation.scan.runner import AGC_FAST, FILE_NAME, ScanRunner
from trxstation.setup_wizard import dummy_config

IC7300MK2 = 3094


# ---------------------------------------------------------------- plage et canaux (calculs purs)

def test_the_ic7300mk2_segments_come_from_its_technical_sheet():
    spec = plan.spec_for(IC7300MK2)
    assert (5_000_000, 7_299_999) in spec.segments and (7_300_000, 14_349_999) in spec.segments
    assert plan.spec_for(1).segments == ()                       # poste factice : aucune fiche, aucun segment


@pytest.mark.parametrize("freq,name,low,high", [
    (7_109_500, "40m", 7_000_000, 7_200_000),
    (3_700_000, "80m", 3_500_000, 3_800_000),                    # la plus petite plage l'emporte sur 2000-5000
    (4_500_000, "2000-5000 kHz", 2_000_000, 4_999_999),          # coupée au segment 2000-4999
    (1_850_000, "160m", 1_810_000, 1_999_999),                   # coupée au segment 1600-1999
    (27_500_000, "CB", 27_150_000, 27_970_000),
    (6_700_000, "6125-6846 kHz", 6_125_000, 6_846_000),
])
def test_scan_range_is_the_smallest_usage_range_cut_to_the_relay_segment(freq, name, low, high):
    rng = plan.scan_range(freq, plan.spec_for(IC7300MK2))
    assert (rng.name, rng.low_hz, rng.high_hz) == (name, low, high)


def test_a_frequency_outside_every_range_is_refused():
    with pytest.raises(plan.ScanPlanError) as exc:
        plan.scan_range(9_000_000, plan.spec_for(IC7300MK2))
    assert exc.value.code == "scan_range"


def test_range_channels_start_above_f_wrap_and_skip_digital_windows():
    rng = plan.scan_range(7_109_500, plan.spec_for(IC7300MK2))
    channels = plan.range_channels(rng, 7_109_500, 1000)
    assert channels[0] == 7_110_000 and channels[-1] == 7_109_000
    assert 7_074_000 not in channels and 7_071_000 not in channels and 7_078_000 in channels
    assert all(rng.low_hz <= f <= rng.high_hz for f in channels)
    assert plan.default_step(plan.scan_range(27_400_000, plan.spec_for(IC7300MK2))) == 5000


def test_memory_channels_stay_in_the_range_and_honour_favorites():
    rng = plan.scan_range(7_100_000, plan.spec_for(IC7300MK2))
    memories = [{"hz": 7_150_000, "mode": "LSB", "favorite": True, "name": "a"},
                {"hz": 7_090_000, "mode": "LSB", "favorite": False, "name": "b"},
                {"hz": 14_200_000, "mode": "USB", "favorite": True, "name": "20 m"}]
    assert [m["name"] for m in plan.memory_channels(memories, rng, False)] == ["b", "a"]
    assert [m["name"] for m in plan.memory_channels(memories, rng, True)] == ["a"]


def test_the_dx_zone_narrows_the_cb_range_and_is_refused_elsewhere():
    spec = plan.spec_for(IC7300MK2)
    cb = plan.scan_range(27_205_000, spec)
    dx = plan.apply_zone(cb, "dx")
    assert (dx.name, dx.low_hz, dx.high_hz) == ("CB", 27_400_000, 27_800_000)
    assert plan.apply_zone(cb, None) == cb
    channels = plan.range_channels(dx, 27_205_000, 5_000)
    assert channels and all(27_400_000 <= f <= 27_800_000 for f in channels) and len(channels) == 81
    with pytest.raises(plan.ScanPlanError) as err:
        plan.apply_zone(plan.scan_range(14_200_000, spec), "dx")          # pas de zone DX sur 20 m
    assert err.value.code == "scan_range"
    with pytest.raises(plan.ScanPlanError):
        plan.apply_zone(cb, "nord")
    zones = plan.zones()
    assert zones == [{"id": "dx", "range": "CB", "range_low_hz": 27_150_000, "range_high_hz": 27_970_000,
                      "low_hz": 27_400_000, "high_hz": 27_800_000}]


def test_protocol_accepts_a_zone_identifier_only():
    assert parse_command(json.dumps({"cmd": "scan_start", "source": "range", "zone": "dx"})).params["zone"] == "dx"
    for bad in ("", "../dx", 3, "a" * 17):
        with pytest.raises(ProtocolError):
            parse_command(json.dumps({"cmd": "scan_start", "source": "range", "zone": bad}))


def test_sideband_warning_lsb_below_10_mhz_usb_above_and_on_60_m():
    spec = plan.spec_for(IC7300MK2)
    assert plan.sideband_warning(plan.scan_range(7_100_000, spec), 7_100_000, "USB") == "LSB"
    assert plan.sideband_warning(plan.scan_range(7_100_000, spec), 7_100_000, "LSB") is None
    assert plan.sideband_warning(plan.scan_range(14_200_000, spec), 14_200_000, "LSB") == "USB"
    assert plan.sideband_warning(plan.scan_range(5_360_000, spec), 5_360_000, "USB") is None
    assert plan.sideband_warning(plan.scan_range(27_400_000, spec), 27_400_000, "USB") is None   # CB : pas d'avis


def test_protocol_checks_scan_commands():
    cmd = parse_command(json.dumps({"cmd": "scan_start", "source": "range", "step_hz": 5000, "resume": "stop"}))
    assert cmd.params["step_hz"] == 5000 and cmd.params["resume"] == "stop" and cmd.params["hang_s"] == 5.0
    for bad in ({"cmd": "scan_start", "step_hz": 100}, {"cmd": "scan_start", "source": "x"},
                {"cmd": "scan_stop", "x": 1}):
        with pytest.raises(ProtocolError):
            parse_command(json.dumps(bad))


# ---------------------------------------------------------------- moteur (faux rigctld)

class Memories:
    def __init__(self, items):
        self.items = items

    def list(self):
        return self.items


def config():
    cfg = dummy_config()
    cfg.rig.model = 1
    return cfg


def prepare(fake, *, tuner=True, agc=3):
    fake.freq, fake.mode, fake.passband = 7_109_500, "LSB", 2400
    fake.funcs["TUNER"] = 1 if tuner else 0
    fake.levels["AGC"] = agc
    fake.dcd = False


def make(ctrl, cfg, tmp_path, memories=()):
    runner = ScanRunner(ctrl, cfg, Memories(list(memories)), tmp_path)
    runner.spec = plan.spec_for(IC7300MK2)          # segments de l'IC-7300MK2 sur le poste factice
    messages = []
    runner.add_listener(messages.append)
    return runner, messages


async def started(runner, messages, params):
    info = await runner.start("phone", params)
    await until(lambda: any(m.get("phase") == "searching" for m in messages), 5)
    return info


def test_scan_cuts_the_tuner_sets_agc_fast_then_restores_both_on_stop(tmp_path):
    async def scenario(fake):
        prepare(fake)
        cfg = config()
        async with station(fake, cfg=cfg, limits=fast_limits()) as (ctrl, link, gate):
            runner, messages = make(ctrl, cfg, tmp_path)
            info = await started(runner, messages, {"source": "range", "step_hz": 1000, "dwell_ms": 100})
            assert info["range"]["name"] == "40m" and info["sideband"] is None and info["total"] > 100
            assert fake.funcs["TUNER"] == 0 and fake.levels["AGC"] == AGC_FAST
            origin = json.loads((tmp_path / FILE_NAME).read_text(encoding="utf-8"))
            assert origin["tuner"] is True and origin["agc"] == 3          # origines sur disque pendant le scan
            await until(lambda: fake.freq != 7_109_500, 3)
            assert 7_000_000 <= fake.freq <= 7_200_000
            await runner.stop("user", by="phone")
            assert not runner.busy and fake.funcs["TUNER"] == 1 and fake.levels["AGC"] == 3
            assert not (tmp_path / FILE_NAME).exists()
            assert messages[-1]["phase"] == "stopped" and messages[-1]["reason"] == "user"
            assert messages[-1]["differences"] == []
            assert fake.ptt == 0
            assert not any(opened for opened, _ in gate)                   # porte audio jamais ouverte
    run(scenario)


def test_a_dx_zone_scan_stays_between_27400_and_27800(tmp_path):
    async def scenario(fake):
        prepare(fake, tuner=False)
        fake.freq, fake.mode = 27_205_000, "AM"
        cfg = config()
        async with station(fake, cfg=cfg, limits=fast_limits()) as (ctrl, link, gate):
            runner, messages = make(ctrl, cfg, tmp_path)
            info = await started(runner, messages, {"source": "range", "step_hz": 5000, "dwell_ms": 100, "zone": "dx"})
            assert info["range"] == {"name": "CB", "low_hz": 27_400_000, "high_hz": 27_800_000}
            assert info["zone"] == "dx" and info["total"] == 81
            seen = set()
            for _ in range(30):
                await asyncio.sleep(0.03)
                seen.add(fake.freq)
            await runner.stop("user", by="phone")
            assert all(27_400_000 <= f <= 27_800_000 for f in seen - {27_205_000})
            assert fake.ptt == 0
    run(scenario)


def test_scan_never_leaves_its_range(tmp_path):
    async def scenario(fake):
        prepare(fake, tuner=False)
        fake.freq = 7_195_000
        cfg = config()
        async with station(fake, cfg=cfg, limits=fast_limits()) as (ctrl, link, gate):
            runner, messages = make(ctrl, cfg, tmp_path)
            await started(runner, messages, {"source": "range", "step_hz": 1000, "dwell_ms": 100})
            seen = set()
            for _ in range(40):
                seen.add(fake.freq)
                await asyncio.sleep(0.05)
            await runner.stop("user")
            assert seen and all(7_000_000 <= f <= 7_200_000 for f in seen), seen
            assert min(seen) < 7_100_000                                   # repassé par le bas de la bande
    run(scenario)


def test_ptt_from_any_client_stops_the_scan_and_never_transmits_on_that_press(tmp_path):
    from trxstation.gateway.api import session as sessmod
    async def scenario(fake):
        prepare(fake)
        cfg = config()
        async with station(fake, cfg=cfg, limits=fast_limits()) as (ctrl, link, gate):
            runner, messages = make(ctrl, cfg, tmp_path)
            await started(runner, messages, {"source": "range", "step_hz": 1000, "dwell_ms": 100})
            sent = []
            sess = sessmod.ControlSession("car", ctrl, link, None, None, sent.append)
            sess.scan = runner
            await sess.on_message(json.dumps({"cmd": "toggle", "id": 7}))
            result = next(m for m in sent if m.get("id") == 7)
            assert result["ok"] is False and result["reason"] == "scan_stopped"
            assert not runner.busy and fake.ptt == 0 and fake.funcs["TUNER"] == 1   # coupleur remis AVANT la réponse
            assert ctrl.snapshot().state == "RX"
            assert messages[-1]["reason"] == "ptt"
    run(scenario)


def test_stop_and_any_cut_stop_the_scan(tmp_path):
    async def scenario(fake):
        prepare(fake)
        cfg = config()
        async with station(fake, cfg=cfg, limits=fast_limits()) as (ctrl, link, gate):
            runner, messages = make(ctrl, cfg, tmp_path)
            await started(runner, messages, {"source": "range", "step_hz": 1000, "dwell_ms": 100})
            await ctrl.force_rx("stop", by="car")                          # STOP d'un autre client (epoch)
            await until(lambda: not runner.busy, 5)
            assert messages[-1]["reason"] == "cut" and fake.funcs["TUNER"] == 1 and fake.levels["AGC"] == 3
    run(scenario)


def test_owner_disconnect_stops_the_scan(tmp_path):
    from trxstation.gateway.api import session as sessmod
    async def scenario(fake):
        prepare(fake)
        cfg = config()
        async with station(fake, cfg=cfg, limits=fast_limits()) as (ctrl, link, gate):
            runner, messages = make(ctrl, cfg, tmp_path)
            sess = sessmod.ControlSession("phone", ctrl, link, None, None, lambda m: None)
            sess.scan = runner
            await started(runner, messages, {"source": "range", "step_hz": 1000, "dwell_ms": 100})
            await sess.close()
            assert not runner.busy and messages[-1]["reason"] == "owner_left" and fake.funcs["TUNER"] == 1
    run(scenario)


def test_a_qsy_from_another_operator_stops_the_scan_then_is_done(tmp_path):
    from trxstation.gateway.api import session as sessmod
    async def scenario(fake):
        prepare(fake)
        cfg = config()
        async with station(fake, cfg=cfg, limits=fast_limits()) as (ctrl, link, gate):
            runner, messages = make(ctrl, cfg, tmp_path)
            await started(runner, messages, {"source": "range", "step_hz": 1000, "dwell_ms": 100})
            sent = []
            sess = sessmod.ControlSession("car", ctrl, link, None, None, sent.append)
            sess.scan = runner
            await sess.on_message(json.dumps({"cmd": "set_frequency", "id": 3, "hz": 7_150_000}))
            assert not runner.busy and messages[-1]["reason"] == "qsy"
            assert next(m for m in sent if m.get("id") == 3)["ok"] is True and fake.freq == 7_150_000
    run(scenario)


def test_a_hand_action_on_the_rig_stops_the_scan(tmp_path):
    async def scenario(fake):
        prepare(fake)
        cfg = config()
        async with station(fake, cfg=cfg, limits=fast_limits()) as (ctrl, link, gate):
            runner, messages = make(ctrl, cfg, tmp_path)
            await started(runner, messages, {"source": "range", "step_hz": 1000, "dwell_ms": 100})
            ctrl.local._mark("frequency", ctrl.local.clock())               # bouton tourné au poste
            await until(lambda: not runner.busy, 5)
            assert messages[-1]["reason"] == "local" and fake.funcs["TUNER"] == 1
    run(scenario)


def test_signal_holds_the_scan_then_resume_or_stop_as_chosen(tmp_path):
    async def scenario(fake):
        prepare(fake, tuner=False)
        cfg = config()
        async with station(fake, cfg=cfg, limits=fast_limits()) as (ctrl, link, gate):
            ctrl.spec = type(ctrl.spec)(**{**ctrl.spec.__dict__,
                                         "squelch": type(ctrl.spec.squelch)(source="dcd")})
            runner, messages = make(ctrl, cfg, tmp_path)
            await started(runner, messages, {"source": "range", "step_hz": 1000, "dwell_ms": 100, "hang_s": 0.3,
                                             "resume": "stop"})
            fake.dcd = True                                                 # une voix ouvre le squelch
            await until(lambda: any(m.get("phase") == "listening" for m in messages), 5)
            held = fake.freq
            await asyncio.sleep(0.4)
            assert fake.freq == held                                        # on reste sur le signal
            fake.dcd = False
            await until(lambda: not runner.busy, 5)
            assert messages[-1]["reason"] == "found" and fake.freq == held  # « rester sur la voix »
    run(scenario)


def test_scan_refused_while_transmitting_and_outside_ranges(tmp_path):
    async def scenario(fake):
        prepare(fake)
        cfg = config()
        async with station(fake, cfg=cfg, limits=fast_limits()) as (ctrl, link, gate):
            runner, _ = make(ctrl, cfg, tmp_path)
            fake.freq = 9_000_000
            assert await refusal(runner.start("phone", {"source": "range"})) == "scan_range"
            fake.freq = 7_100_000
            assert await refusal(runner.start("phone", {"source": "memories"})) == "scan_no_channels"
            assert fake.funcs["TUNER"] == 1 and not (tmp_path / FILE_NAME).exists()   # rien touché
    run(scenario)


def test_origins_left_by_a_crash_are_restored_at_start(tmp_path):
    async def scenario(fake):
        prepare(fake, tuner=False, agc=AGC_FAST)                           # état laissé par un scan planté
        (tmp_path / FILE_NAME).write_text(json.dumps({"tuner": True, "agc": 3}), encoding="utf-8")
        cfg = config()
        async with station(fake, cfg=cfg, limits=fast_limits()) as (ctrl, link, gate):
            runner, _ = make(ctrl, cfg, tmp_path)
            assert runner.pending_restore
            stop = asyncio.Event()
            task = asyncio.create_task(runner.run(stop))
            await until(lambda: not (tmp_path / FILE_NAME).exists(), 5)
            stop.set()
            await task
            assert fake.funcs["TUNER"] == 1 and fake.levels["AGC"] == 3
    run(scenario)


def test_tuner_not_restored_blocks_transmitting(tmp_path):
    async def scenario(fake):
        prepare(fake)
        cfg = config()
        async with station(fake, cfg=cfg, limits=fast_limits()) as (ctrl, link, gate):
            runner, messages = make(ctrl, cfg, tmp_path)
            ctrl.tx_precheck = runner.tx_refusal
            await started(runner, messages, {"source": "range", "step_hz": 1000, "dwell_ms": 100})
            real = ctrl.set_function

            async def refuse(name, on):                                    # le poste refuse de rallumer le coupleur
                if name == "TUNER" and on:
                    raise Refused("rig_error", "refusé")
                await real(name, on)
            ctrl.set_function = refuse
            await runner.stop("user")
            assert fake.funcs["TUNER"] == 0 and "coupleur" in " ".join(messages[-1]["differences"])
            assert await refusal(ctrl.toggle("phone")) == "scan_tuner"     # émission refusée
            assert fake.ptt == 0
            ctrl.set_function = real
            stop = asyncio.Event()
            task = asyncio.create_task(runner.run(stop))                   # remise réessayée : coupleur rallumé
            await until(lambda: fake.funcs["TUNER"] == 1, 15)
            stop.set()
            await task
            assert await runner.tx_refusal("LSB") is None
    run(scenario)
