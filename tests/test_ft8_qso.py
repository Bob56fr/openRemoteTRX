# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Enchaînement d'UN QSO FT8 (docs/ft8-cahier-des-charges.md § 7, § 13, lot W3a) : logique du séquenceur, puis
émissions sur le faux poste (chaque émission = prise normale, fin = désarmement, coupures, fiche du journal)."""
from __future__ import annotations

import asyncio
import time

import pytest

from trxstation.ft8 import qso as qsomod
from trxstation.ft8.messages import Enricher
from trxstation.gateway.safety.ptt import Refused

from test_ft8_tx import SLOT, Ft8Tail, _beat, _make, scenario_with
from test_safety import until

ME, GRID, HIM = "F4AAA", "JN18", "EA3XYZ"
EN = Enricher(ME, GRID)


def item(msg, db=-12):
    return EN.item(msg, db=db, dt=0.1, hz=1200, decoder="ft8_lib", pass_no=1)


# ------------------------------------------------------------------ logique seule


def test_report_format_is_clamped():
    assert qsomod.report_of(-7.4) == "-07" and qsomod.report_of(5) == "+05" and qsomod.report_of(-40) == "-30"
    assert qsomod.report_of(60) == "+49" and qsomod.report_of(None) == "-10"


def test_cq_then_first_answer_then_report_exchange_ends_with_rr73():
    q = qsomod.Qso.cq(ME, GRID, 0)
    assert q.message_for_slot() == "CQ F4AAA JN18"
    q.on_sent("CQ F4AAA JN18", 0)
    q.on_decodes([item("F4AAA EA3XYZ JN11", db=-9), item("F4AAA DL1ABC JO62")], 1, 15_000)
    assert q.their == HIM and q.others == ["DL1ABC"] and q.their_grid == "JN11"
    assert q.message_for_slot() == "EA3XYZ F4AAA -09"
    q.on_sent("EA3XYZ F4AAA -09", 30_000)
    q.on_decodes([item("F4AAA EA3XYZ R-15")], 1, 45_000)
    assert q.message_for_slot() == "EA3XYZ F4AAA RR73" and q.complete
    q.on_sent("EA3XYZ F4AAA RR73", 60_000)
    assert q.done and q.reason == qsomod.END_OK
    rec = q.record(14_075_500, "phone")
    assert rec == {"call": HIM, "mode": "FT8", "freq_hz": 14_075_500, "rst_sent": "-09", "rst_rcvd": "-15",
                   "time_on_ms": 15_000, "time_off_ms": 73_000, "gridsquare": "JN11", "operator": "phone"}


def test_reply_to_a_cq_goes_grid_r_report_73():
    cq = item("CQ EA3XYZ JN11", db=-3)
    q = qsomod.Qso.reply(ME, GRID, cq, 1, start_ms=15_000)
    assert q.parity == 0 and q.message_for_slot() == "EA3XYZ F4AAA JN18"
    q.on_sent("EA3XYZ F4AAA JN18", 30_000)
    q.on_decodes([item("F4AAA EA3XYZ -11", db=-4)], 1, 45_000)
    assert q.message_for_slot() == "EA3XYZ F4AAA R-04" and q.rst_rcvd == "-11"
    q.on_sent("EA3XYZ F4AAA R-04", 60_000)
    q.on_decodes([item("F4AAA EA3XYZ RR73")], 1, 75_000)
    assert q.message_for_slot() == "EA3XYZ F4AAA 73" and q.complete
    q.on_sent("EA3XYZ F4AAA 73", 90_000)
    assert q.done and q.reason == qsomod.END_OK and q.record(14_075_500, None)["rst_sent"] == "-04"


def test_seventy_three_received_after_reports_ends_without_sending():
    q = qsomod.Qso.reply(ME, GRID, item("CQ EA3XYZ JN11"), 1, start_ms=0)
    q.on_decodes([item("F4AAA EA3XYZ -11")], 1, 15_000)
    q.on_sent(q.message_for_slot(), 30_000)
    q.on_decodes([item("F4AAA EA3XYZ 73")], 1, 45_000)
    assert q.done and q.complete and q.message_for_slot() == ""


def test_other_stations_and_our_own_parity_are_ignored():
    q = qsomod.Qso.reply(ME, GRID, item("CQ EA3XYZ JN11"), 1, start_ms=0)
    first = q.message_for_slot()
    assert not q.on_decodes([item("F4AAA DL1ABC -05"), item("G4XYZ EA3XYZ -08")], 1, 15_000)   # pas de LUI à MOI
    assert not q.on_decodes([item("F4AAA EA3XYZ -11")], 0, 30_000)       # notre parité : jamais lu
    assert q.message_for_slot() == first


def test_limits_cq_max_retries_and_max_tx():
    q = qsomod.Qso.cq(ME, GRID, 0, cq_max=2)
    for t in (0, 30_000):
        q.on_sent(q.message_for_slot(), t)
    assert q.message_for_slot() == "" and q.done and q.reason == qsomod.NO_ANSWER and not q.complete
    r = qsomod.Qso.reply(ME, GRID, item("CQ EA3XYZ JN11"), 1, start_ms=0, retries=3)
    for t in range(3):
        r.on_sent(r.message_for_slot(), t * 30_000)
    assert r.message_for_slot() == "" and r.reason == qsomod.NO_ANSWER and r.record(1, None) is None
    m = qsomod.Qso.cq(ME, GRID, 0, cq_max=10, max_tx=3)
    for t in range(3):
        m.on_sent(m.message_for_slot(), t * 30_000)
    assert m.message_for_slot() == "" and m.reason == qsomod.MAX_TX


def test_progress_resets_the_repeat_count():
    q = qsomod.Qso.reply(ME, GRID, item("CQ EA3XYZ JN11"), 1, start_ms=0, retries=2)
    q.on_sent(q.message_for_slot(), 0)
    q.on_sent(q.message_for_slot(), 30_000)                    # deux fois sans réponse
    q.on_decodes([item("F4AAA EA3XYZ -11")], 1, 45_000)        # il répond enfin : message suivant permis
    assert q.message_for_slot() == "EA3XYZ F4AAA R-12" and not q.done


# ------------------------------------------------------------------ émissions sur le faux poste


class Him:
    """Correspondant simulé : répond dans SES créneaux à ce que la station vient d'émettre."""

    def __init__(self, tx, script, svc, parity_of_him):
        self.tx, self.script, self.svc, self.parity = tx, dict(script), svc, parity_of_him
        self.done_slots: set[int] = set()
        self.heard: list[str] = []

    async def run(self):
        while True:
            now = time.time()
            start = (now // SLOT) * SLOT
            if int(round(start / SLOT)) % 2 == self.parity and now - start > 1.2 and start not in self.done_slots:
                self.done_slots.add(start)
                q = self.tx.qso
                last = q.last_sent if q is not None else ""
                answer = self.script.get(last)
                items = [item(answer)] if answer else []
                if answer:
                    self.heard.append(answer)
                message = {"type": "ft8_decodes", "source": "trx", "pass": 1, "items": items,
                           "cycle": {"start_ms": int(round(start * 1000)), "parity": self.parity}}
                self.svc.recent.append(message)
                self.tx._on_decodes(message)
            await asyncio.sleep(0.05)


def _svc_ready(svc, tx=None):
    svc.recent = []
    return svc


def test_cq_qso_runs_to_rr73_each_slot_a_normal_take_then_disarms_and_logs(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        ctrl.config.journal.locator = GRID
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        _svc_ready(svc)
        events, msgs = [], []
        tx.on_qso = events.append
        beat = asyncio.ensure_future(_beat(ctrl, tx))
        await tx.arm("phone", {"tx_hz": 1500}, msgs.append)
        tx.start_qso("phone", {"cq": "", "parity": 0})
        him = Him(tx, {"CQ F4AAA JN18": "F4AAA EA3XYZ JN11", "EA3XYZ F4AAA -12": "F4AAA EA3XYZ R-08"}, svc, 1)
        talk = asyncio.ensure_future(him.run())
        try:
            await until(lambda: not tx.armed, timeout=20)
        finally:
            talk.cancel()
            beat.cancel()
        sent = [m["message"] for m in msgs if m["type"] == "ft8_tx_sent"]
        assert sent == ["CQ F4AAA JN18", "EA3XYZ F4AAA -12", "EA3XYZ F4AAA RR73"]
        assert tx.last_reason == qsomod.END_OK and fake.ptt == 0 and ctrl.snapshot().state == "RX"
        assert fake.ptt_commands.count(1) == 3 and len(tail.played) == 3       # une prise par émission
        assert not any(open_ for open_, _ in gate)                           # micro jamais ouvert
        assert events[0]["active"] is True
        rec = events[-1]["record"]
        assert rec["call"] == HIM and rec["rst_sent"] == "-12" and rec["rst_rcvd"] == "-08" and rec["mode"] == "FT8"
        assert rec["freq_hz"] == 14_074_000 + 1500 and rec["gridsquare"] == "JN11"
        done = [m for m in msgs if m["type"] == "ft8_qso"]
        assert done and done[-1]["state"] == "done"
        await asyncio.sleep(2 * SLOT)
        assert len(tail.played) == 3                                         # jamais de CQ relancé
    scenario_with(test)(tmp_path)


def test_cq_without_answer_stops_after_cq_max_and_never_calls_again(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        ctrl.config.ft8.cq_max = 2
        ctrl.config.journal.locator = GRID
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        _svc_ready(svc)
        events = []
        tx.on_qso = events.append
        beat = asyncio.ensure_future(_beat(ctrl, tx))
        await tx.arm("phone", {}, lambda m: None)
        tx.start_qso("phone", {"cq": "DX"})
        talk = asyncio.ensure_future(Him(tx, {}, svc, 1 - tx.qso.parity).run())
        try:
            await until(lambda: not tx.armed, timeout=20)
        finally:
            talk.cancel()
            beat.cancel()
        assert tx.last_reason == qsomod.NO_ANSWER and len(tail.played) == 2 and fake.ptt == 0
        assert events[-1]["record"] is None
        await asyncio.sleep(2 * SLOT)
        assert len(tail.played) == 2
    scenario_with(test)(tmp_path)


def test_heartbeats_lost_during_a_qso_stop_it_with_no_more_transmission(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        ctrl.config.journal.locator = GRID
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        _svc_ready(svc)
        events = []
        tx.on_qso = events.append
        beat = asyncio.ensure_future(_beat(ctrl, tx))
        await tx.arm("phone", {}, lambda m: None)
        tx.start_qso("phone", {"cq": "", "parity": 0})
        him = Him(tx, {"CQ F4AAA JN18": "F4AAA EA3XYZ JN11"}, svc, 1)
        talk = asyncio.ensure_future(him.run())
        await until(lambda: tx.qso is not None and tx.qso.their == HIM, timeout=12)
        beat.cancel()                                           # le téléphone se tait
        try:
            await until(lambda: not tx.armed, timeout=8)
        finally:
            talk.cancel()
        played = len(tail.played)
        assert tx.last_reason == "heartbeat" and fake.ptt == 0 and events[-1]["record"] is None
        await asyncio.sleep(2 * SLOT)
        assert len(tail.played) == played
    scenario_with(test)(tmp_path)


def test_stop_during_a_qso_cuts_and_disarms(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tail.seconds = 0.8
        ctrl.config.journal.locator = GRID
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        _svc_ready(svc)
        beat = asyncio.ensure_future(_beat(ctrl, tx))
        await tx.arm("phone", {}, lambda m: None)
        tx.start_qso("phone", {"cq": ""})
        await until(lambda: tail.played, timeout=8)
        await tx.stop("phone")
        beat.cancel()
        assert not tx.armed and tx.qso is None and fake.ptt == 0 and tail.stopped >= 1
        assert tx.status()["qso"]["reason"] == "ft8_stop"
    scenario_with(test)(tmp_path)


def test_reply_to_needs_a_message_really_decoded_on_the_rig(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        ctrl.config.journal.locator = GRID
        tx, svc, cal = await _make(ctrl, fake, tail, tmp_path)
        _svc_ready(svc)
        msgs = []
        beat = asyncio.ensure_future(_beat(ctrl, tx))
        with pytest.raises(Refused) as not_armed:
            tx.start_qso("phone", {"cq": ""})
        assert not_armed.value.reason == "ft8_not_armed"
        await tx.arm("phone", {}, msgs.append)
        with pytest.raises(Refused) as unknown:
            tx.start_qso("phone", {"reply_to": {"start_ms": 0, "msg": "CQ EA3XYZ JN11"}})
        assert unknown.value.reason == "ft8_qso_unknown"
        now = time.time()
        their = (now // SLOT) * SLOT
        parity = int(round(their / SLOT)) % 2
        svc.recent.append({"type": "ft8_decodes", "source": "sdr:1", "pass": 1, "items": [item("CQ EA3XYZ JN11")],
                           "cycle": {"start_ms": int(round(their * 1000)), "parity": parity}})
        with pytest.raises(Refused):                            # vu sur le SDR seulement : jamais (décision 17)
            tx.start_qso("phone", {"reply_to": {"start_ms": int(round(their * 1000)), "msg": "CQ EA3XYZ JN11"}})
        svc.recent.append({"type": "ft8_decodes", "source": "trx", "pass": 1, "items": [item("CQ EA3XYZ JN11")],
                           "cycle": {"start_ms": int(round(their * 1000)), "parity": parity}})
        status = tx.start_qso("phone", {"reply_to": {"start_ms": int(round(their * 1000)), "msg": "CQ EA3XYZ JN11"}})
        assert status["qso"]["call"] == HIM and status["qso"]["next"] == "EA3XYZ F4AAA JN18"
        with pytest.raises(Refused) as busy:
            tx.start_qso("phone", {"cq": ""})
        assert busy.value.reason == "ft8_qso_busy"
        await until(lambda: tail.played, timeout=8)
        at = tail.played[0]["at"]
        assert int(round((at - at % SLOT) / SLOT)) % 2 == 1 - parity          # parité opposée à la sienne
        tx.send_message("phone", {"message": "CQ F4AAA JN18"})                # message à la main : enchaînement fini
        assert tx.qso is None and tx.status()["qso"]["reason"] == "ft8_qso_manual"
        await tx.stop("phone")
        beat.cancel()
    scenario_with(test)(tmp_path)

