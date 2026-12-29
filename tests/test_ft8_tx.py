# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""FT8, lot W2 : émission manuelle (gateway/ft8_tx.py), tests de panne du cahier § 13 sur le poste simulé.

Créneaux raccourcis (slot_s) et joueur factice : la forme d'onde vient de l'encodeur, la durée de lecture est courte.
"""
from __future__ import annotations

import asyncio
import time

import numpy as np
import pytest

from trxstation.gateway.digital_cal import DigitalRefused
from trxstation.gateway.ft8_tx import Ft8Transmitter
from trxstation.gateway.safety.ptt import Refused

from test_digital_cal import make, run
from test_safety import fast_limits, until
from test_selcall_tx import station

SLOT = 2.0


class FakeService:
    """Ce que l'émission lit du service FT8 (ft8/service.py)."""

    def __init__(self):
        self.on, self.reason, self.engine, self.digital_mode = True, "", "ok", "PKTUSB"
        self.clock = {"offset_s": 0.1, "level": "green"}
        self.changes = 0

    def clock_state(self):
        return dict(self.clock)

    def _changed(self):
        self.changes += 1


class Ft8Tail:
    """Joueur factice : note le PTT du faux poste et le niveau à chaque émission ; `stop` comme le vrai."""

    def __init__(self, fake, seconds=0.3):
        self.fake, self.seconds = fake, seconds
        self.played, self.stopped, self.armed = [], 0, 0
        self._stopped = False

    def wanted(self, kind):
        return False

    def max_wait(self, kind):
        return 1.0

    def arm(self):
        self.armed += 1
        self._stopped = False

    async def play_samples(self, samples, level):
        assert isinstance(samples, np.ndarray) and len(samples) == 79 * 7680
        self.played.append({"ptt": self.fake.ptt, "level": level, "at": time.time()})
        end = time.monotonic() + self.seconds
        while time.monotonic() < end and not self._stopped:
            await asyncio.sleep(0.02)

    def stop(self):
        self.stopped += 1
        self._stopped = True


async def _calibrated(cal, level=-14.0):
    sig = await cal.signature("PKTUSB")
    cal.store.save(cal.key(), {"level_dbfs": level, "knee_dbfs": level + 3, "power_pct": 50, "signature": sig,
                               "date": "2026-12-28T18:11:43+0000", "account": "phone"})


async def _prepare(ctrl, fake, *, calls="F4AAA"):
    cfg = ctrl.config
    cfg.ft8.tx_enabled = True
    cfg.journal.callsign = calls
    fake.levels["RFPOWER"] = 0.5
    await ctrl.set_frequency(14_074_000)                       # commande de la station : pas une action sur place


async def _make(ctrl, fake, tail, tmp_path, *, offset=None, calibrate=True, seconds=None):
    await _prepare(ctrl, fake)
    await until(lambda: ctrl.link.state.frequency_hz == 14_074_000 and ctrl.link.state.mode == "PKTUSB")
    cal = make(ctrl, tail, tmp_path)
    if calibrate:
        await _calibrated(cal)
    svc = FakeService()
    shift = offset if offset is not None else [0.0]
    tx = Ft8Transmitter(ctrl, ctrl.config, svc, cal, tail, clock=lambda: time.time() + shift[0], slot_s=SLOT)
    return tx, svc, cal


async def _beat(ctrl, tx, client="phone", every=0.1):
    while True:
        ctrl.heartbeat(client)
        tx.heartbeat(client)
        await asyncio.sleep(every)


def scenario_with(test):
    def body(tmp_path):
        async def scenario(fake):
            tail = Ft8Tail(fake)
            async with station(fake, tail, limits=fast_limits(tot_s=30, heartbeat_timeout_s=1.0)) as (ctrl, gate):
                await test(fake, tail, ctrl, gate, tmp_path)
        run(scenario)
    return body


# ------------------------------------------------------------------ armement : refus, jamais d'émission


def test_arming_refusals_never_key(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path, calibrate=False)
        calls = fake.ptt_set_calls

        async def refused(reason, params=None):
            with pytest.raises(Refused) as exc:
                await tx.arm("phone", params or {}, lambda m: None)
            assert exc.value.reason == reason, (reason, exc.value)
            assert not tx.armed

        with pytest.raises(DigitalRefused) as none:            # pas d'étalonnage (N3) : refus
            await tx.arm("phone", {}, lambda m: None)
        assert none.value.reason == "digital_uncalibrated"
        await _calibrated(cal)
        ctrl.config.ft8.tx_enabled = False
        await refused("ft8_tx_off")
        ctrl.config.ft8.tx_enabled = True
        svc.on = False
        await refused("ft8_not_on")
        svc.on, svc.engine = True, "panne"
        await refused("ft8_engine")
        svc.engine, svc.clock = "ok", {"offset_s": 1.4, "level": "red"}
        await refused("ft8_clock")
        svc.clock = {"offset_s": 0.1, "level": "green"}
        ctrl.config.journal.callsign = ""
        await refused("ft8_callsign")
        ctrl.config.journal.callsign = "PJ4/K1ABC"
        await refused("ft8_callsign")
        ctrl.config.journal.callsign = "F4AAA"
        await refused("ft8_offset", {"tx_hz": 150})
        await refused("ft8_offset", {"tx_hz": 3000})
        fake.mode = "USB"
        await refused("ft8_mode")
        fake.mode = "PKTUSB"
        fake.freq = 14_349_000                                 # porteuse 14,3505 MHz : hors de la bande des 20 m
        await refused("out_of_band", {"tx_hz": 1500})
        fake.freq = 14_074_000
        assert fake.ptt_set_calls == calls and fake.ptt == 0 and tail.played == []
        assert ctrl.snapshot().state == "RX"
        status = await tx.arm("phone", {"tx_hz": 1200}, lambda m: None)
        assert status["armed"] and status["tx_hz"] == 1200 and status["level_dbfs"] == -14.0
        with pytest.raises(Refused) as busy:                   # verrou : un seul opérateur
            await tx.arm("car", {}, lambda m: None)
        assert busy.value.reason == "ft8_armed"
        with pytest.raises(Refused) as other:
            tx.send_message("car", {"message": "CQ F4AAA JN18"})
        assert other.value.reason == "ft8_not_armed"
        await asyncio.sleep(0.5)
        assert fake.ptt_set_calls == calls and tail.played == []   # armer n'émet rien
        await tx.stop("phone")
        assert not tx.armed
    scenario_with(test)(tmp_path)


def test_messages_must_be_encodable_and_sent_under_the_station_callsign(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        await tx.arm("phone", {}, lambda m: None)
        for message in ("CQ K1ABC FN42", "F4BBB K1ABC -10", "MESSAGE BEAUCOUP TROP LONG", "CAFÉ"):
            with pytest.raises(Refused) as exc:
                tx.send_message("phone", {"message": message})
            assert exc.value.reason == "ft8_message", message
        assert tx.send_message("phone", {"message": "cq f4aaa jn18"})["next"]["message"] == "CQ F4AAA JN18"
        assert tx.send_message("phone", {"message": "TNX 73 GL"})["next"]["message"] == "TNX 73 GL"   # texte libre
        await tx.stop("phone")
    scenario_with(test)(tmp_path)


# ------------------------------------------------------------------ une émission par appui


def test_one_press_is_one_transmission_at_the_calibrated_level_then_receive(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        beat = asyncio.ensure_future(_beat(ctrl, tx))
        msgs = []
        await tx.arm("phone", {"tx_hz": 1500}, msgs.append)
        status = tx.send_message("phone", {"message": "CQ F4AAA JN18", "parity": 1})
        assert status["next"]["parity"] == 1
        await until(lambda: tx.sent == 1, timeout=8)
        await until(lambda: ctrl.snapshot().state == "RX" and fake.ptt == 0, timeout=3)
        assert len(tail.played) == 1
        play = tail.played[0]
        assert play["ptt"] == 1 and play["level"] == -14.0
        slot_pos = play["at"] % SLOT
        assert 0.4 <= slot_pos <= 1.0                         # son parti 0,5 s après le début du créneau
        assert int(round((play["at"] - slot_pos) / SLOT)) % 2 == 1   # créneau de la parité demandée
        assert not any(open_ for open_, _ in gate)            # micro du client JAMAIS ouvert
        assert ctrl.last_cut_request == "ft8_sent"
        assert any(m["type"] == "ft8_tx_sent" for m in msgs)
        await asyncio.sleep(2 * SLOT)
        assert len(tail.played) == 1 and tx.armed and fake.ptt == 0   # un appui = UNE émission, FT8 reste armé
        await tx.stop("phone")
        beat.cancel()
    scenario_with(test)(tmp_path)


def test_stop_after_lets_the_slot_finish_then_disarms(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tail.seconds = 0.6
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        beat = asyncio.ensure_future(_beat(ctrl, tx))
        await tx.arm("phone", {}, lambda m: None)
        tx.send_message("phone", {"message": "CQ F4AAA JN18"})
        await until(lambda: tail.played, timeout=8)
        await tx.stop("phone", after=True)
        assert tx.armed and tx.stop_after
        await until(lambda: not tx.armed, timeout=4)
        assert tx.last_reason == "ft8_stop_after" and tx.sent == 1 and tail.stopped == 0
        assert fake.ptt == 0 and ctrl.snapshot().state == "RX"
        beat.cancel()
    scenario_with(test)(tmp_path)


# ------------------------------------------------------------------ coupures (cahier § 13)


def test_stop_in_the_middle_of_a_transmission_cuts_and_never_retakes(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tail.seconds = 5.0
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        beat = asyncio.ensure_future(_beat(ctrl, tx))
        await tx.arm("phone", {}, lambda m: None)
        tx.send_message("phone", {"message": "CQ F4AAA JN18"})
        await until(lambda: tail.played, timeout=8)
        await ctrl.force_rx("stop", by="phone")                # STOP de n'importe quel client
        await until(lambda: not tx.armed, timeout=3)
        assert tail.stopped >= 1 and fake.ptt == 0 and tx.last_reason == "stop"
        tx_calls = fake.ptt_set_calls
        await asyncio.sleep(2 * SLOT)
        assert fake.ptt_set_calls == tx_calls and len(tail.played) == 1   # jamais de reprise après une coupure
        beat.cancel()
    scenario_with(test)(tmp_path)


def test_heartbeats_lost_between_slots_disarm_and_nothing_is_sent(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        # milieu d'un créneau : la parité « suivant + 1 » tombe deux créneaux plus loin (3 s et plus), jamais dans
        # le créneau en cours (son encore à l'heure dans ses premières 0,15 s : essai instable avant le 2026-12-29)
        await until(lambda: 0.4 < time.time() % SLOT < 0.9, timeout=3)
        await tx.arm("phone", {}, lambda m: None)
        tx.send_message("phone", {"message": "CQ F4AAA JN18", "parity": tx._next_parity() ^ 1})
        # aucun battement : désarmé avant le créneau suivant (1 s), le message n'est jamais émis
        await until(lambda: not tx.armed, timeout=3)
        assert tx.last_reason == "heartbeat" and tail.played == [] and fake.ptt == 0
    scenario_with(test)(tmp_path)


def test_heartbeats_lost_during_a_transmission_cut_it_and_disarm(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tail.seconds = 5.0
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        beat = asyncio.ensure_future(_beat(ctrl, tx))
        await tx.arm("phone", {}, lambda m: None)
        tx.send_message("phone", {"message": "CQ F4AAA JN18"})
        await until(lambda: tail.played, timeout=8)
        beat.cancel()
        await until(lambda: not tx.armed, timeout=4)
        assert fake.ptt == 0 and tail.stopped >= 1 and tx.sent == 0
    scenario_with(test)(tmp_path)


def test_connection_closed_between_slots_sends_nothing_more(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        beat = asyncio.ensure_future(_beat(ctrl, tx))
        await tx.arm("phone", {}, lambda m: None)
        tx.send_message("phone", {"message": "CQ F4AAA JN18", "parity": tx._next_parity() ^ 1})
        tx.forget("phone")                                       # session fermée (gateway/api/session.close)
        await ctrl.disconnect_client("phone")
        beat.cancel()
        await asyncio.sleep(2 * SLOT + 0.5)
        assert not tx.armed and tail.played == [] and fake.ptt == 0
    scenario_with(test)(tmp_path)


def test_leaving_ft8_mode_or_qsy_disarms_and_cuts_a_transmission(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tail.seconds = 5.0
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        beat = asyncio.ensure_future(_beat(ctrl, tx))
        await tx.arm("phone", {}, lambda m: None)
        svc.on, svc.reason = False, "mode_left"                 # poste sorti du mode numérique
        await until(lambda: not tx.armed, timeout=2)
        assert tx.last_reason == "ft8_mode_left"
        svc.on, svc.reason = True, ""
        await tx.arm("phone", {}, lambda m: None)
        fake.freq = 14_075_000                                   # QSY au poste pendant l'armement
        await until(lambda: not tx.armed, timeout=2)
        assert tx.last_reason == "ft8_qsy"
        ctrl.release_local("phone")                              # « reprendre la main » après le QSY sur place
        await ctrl.set_frequency(14_074_000)
        await until(lambda: ctrl.link.state.frequency_hz == 14_074_000, timeout=2)
        await tx.arm("phone", {}, lambda m: None)
        tx.send_message("phone", {"message": "CQ F4AAA JN18"})
        await until(lambda: tail.played, timeout=8)
        svc.on, svc.reason = False, "operator"                  # mode FT8 quitté PENDANT l'émission : coupure
        await until(lambda: not tx.armed and fake.ptt == 0, timeout=3)
        assert ctrl.last_cut_request == "ft8_off" and tail.stopped >= 1
        beat.cancel()
    scenario_with(test)(tmp_path)


def test_a_setting_changed_before_the_slot_refuses_the_retake_and_disarms(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        beat = asyncio.ensure_future(_beat(ctrl, tx))
        msgs = []
        await tx.arm("phone", {}, msgs.append)
        svc.clock = {"offset_s": 1.6, "level": "red"}           # horloge qui saute pendant l'armement
        tx.send_message("phone", {"message": "CQ F4AAA JN18"})
        await until(lambda: not tx.armed, timeout=6)
        assert tx.last_reason == "ft8_retake_refused" and tail.played == [] and fake.ptt == 0
        refused = [m for m in msgs if m["type"] == "ft8_tx_refused"]
        assert refused and refused[0]["reason"] == "ft8_clock"
        beat.cancel()
    scenario_with(test)(tmp_path)


def test_a_late_signal_skips_the_slot_and_three_in_a_row_disarm(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        offset = [0.0]
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path, offset=offset)
        beat = asyncio.ensure_future(_beat(ctrl, tx))
        await tx.arm("phone", {}, lambda m: None)
        real_sleep = tx.sleep

        async def slow_sleep(seconds):                        # machine chargée : chaque attente déborde de 1,5 s
            await real_sleep(seconds)
            if tx.sending is None and tx.queued is not None and seconds > 0.15:
                offset[0] += 1.5
        tx.sleep = slow_sleep
        tx.send_message("phone", {"message": "CQ F4AAA JN18"})
        await until(lambda: not tx.armed, timeout=20)
        assert tx.last_reason == "ft8_late" and tx.skipped == 3
        assert tail.played == [] and fake.ptt == 0              # jamais d'émission en retard
        beat.cancel()
    scenario_with(test)(tmp_path)


def test_idle_disarm_without_activity(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        ctrl.config.ft8.idle_disarm_s = 0.5
        beat = asyncio.ensure_future(_beat(ctrl, tx))
        await tx.arm("phone", {}, lambda m: None)
        await until(lambda: not tx.armed, timeout=3)
        assert tx.last_reason == "ft8_idle" and fake.ptt == 0
        beat.cancel()
    scenario_with(test)(tmp_path)


def test_a_transmission_longer_than_the_tot_is_refused_at_arming(tmp_path):
    def body(tmp_path):
        async def scenario(fake):
            tail = Ft8Tail(fake)
            async with station(fake, tail, limits=fast_limits(tot_s=10, heartbeat_timeout_s=1.0)) as (ctrl, gate):
                tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
                beat = asyncio.ensure_future(_beat(ctrl, tx))
                with pytest.raises(Refused) as exc:                 # 12,64 s + marges : pas dans un TOT de 10 s
                    await tx.arm("phone", {}, lambda m: None)
                assert exc.value.reason == "ft8_too_long" and not tx.armed
                assert tail.played == [] and fake.ptt == 0
                beat.cancel()
        run(scenario)
    body(tmp_path)


def test_phone_ptt_stays_refused_in_ft8_mode_while_armed(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        ctrl.voice_block = lambda: "ft8_on"
        await tx.arm("phone", {}, lambda m: None)
        for client in ("phone", "car"):
            with pytest.raises(Refused) as exc:
                await ctrl.toggle(client)
            assert exc.value.reason == "ft8_on"
        assert fake.ptt == 0
        await tx.stop("phone")
    scenario_with(test)(tmp_path)


def test_status_matches_the_shared_example():
    import json
    from pathlib import Path
    examples = json.loads((Path(__file__).parent / "protocol" / "messages.json").read_text(encoding="utf-8"))
    tx = Ft8Transmitter(None, None, FakeService(), None, None)
    assert set(examples["ft8_tx_status"]["tx"]) == set(tx.status())
    assert set(examples["ft8_arm_result"]["tx"]) == set(tx.status())


def test_identity_gives_the_callsign_and_grid_only_when_transmission_is_allowed():
    """`hello.ft8.callsign` / `locator` : les messages proposés par l'application (lot W2b) ; la station revérifie
    tout message reçu."""
    from types import SimpleNamespace
    cfg = SimpleNamespace(ft8=SimpleNamespace(tx_enabled=False), journal=SimpleNamespace(callsign="f4aaa", locator="jn18eu"))
    tx = Ft8Transmitter(None, cfg, FakeService(), None, None)
    assert tx.identity() == {"callsign": "", "locator": ""}              # émission non permise : rien
    cfg.ft8.tx_enabled = True
    assert tx.identity() == {"callsign": "F4AAA", "locator": "JN18"}
    cfg.journal.locator = "ZZ99"
    assert tx.identity() == {"callsign": "F4AAA", "locator": ""}         # locator impossible : CQ sans locator
    cfg.journal.callsign = "PJ4/K1ABC"
    assert tx.identity() == {"callsign": "", "locator": ""}              # indicatif non standard : pas d'émission


def test_a_second_press_during_a_transmission_gives_exactly_one_more(tmp_path):
    """Essai réel du 2026-12-29 : deux appuis sur « Appeler CQ » (le second pendant l'émission) ont donné TROIS
    émissions ; deux appuis = deux émissions, jamais plus."""
    async def test(fake, tail, ctrl, gate, tmp_path):
        tail.seconds = 1.6                                     # émission presque aussi longue que le créneau (12,64 / 15 s)
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        beat = asyncio.ensure_future(_beat(ctrl, tx))
        await tx.arm("phone", {"tx_hz": 1500}, lambda m: None)
        tx.send_message("phone", {"message": "CQ F4AAA JN18", "parity": 0})
        await until(lambda: tx.sending is not None, timeout=8)
        await asyncio.sleep(0.3)
        tx.send_message("phone", {"message": "CQ F4AAA JN18", "parity": 0})   # second appui pendant l'émission
        await asyncio.sleep(6 * SLOT)
        assert len(tail.played) == 2, [p["at"] % 60 for p in tail.played]
        assert tx.sent == 2 and tx.queued is None and fake.ptt == 0
        await tx.stop("phone")
        beat.cancel()
    scenario_with(test)(tmp_path)
