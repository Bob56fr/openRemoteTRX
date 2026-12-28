# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""FT8, lot W1b (docs/ft8-cahier-des-charges.md § 4, § 5, § 8, § 11) : créneaux tirés du canal du poste, deux
passes, lecture des messages, mode FT8 de la station (poste mis dans le mode numérique et sur la fréquence FT8),
sortie du mode, PTT de phonie refusé (tests de panne, modèle factice Hamlib), session, protocole, réglages."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from trxstation.channels import ChannelBus
from trxstation.channels.frames import FLAG_TX, Frame
from trxstation.channels.rig import RigSource
from trxstation.ft8 import engine as E
from trxstation.ft8 import service as S
from trxstation.ft8.decoders import Decode
from trxstation.ft8.messages import Enricher, base_call, parse
from trxstation.ft8.signal import RATE, SLOT_SAMPLES
from trxstation.gateway.api.access import LISTENER_COMMANDS
from trxstation.gateway.api.protocol import COMMANDS, OPTIONAL_FEATURES, ProtocolError, parse_command

T0 = 1_797_590_100          # multiple de 15 s (début d'un créneau pair)


def _frame(utc_s: float, n: int, *, value: float = 0.0, tx: bool = False, freq: int = 14_074_000,
           x: np.ndarray | None = None) -> Frame:
    data = (np.full(n, value, dtype="<f4") if x is None else x.astype("<f4")).tobytes()
    return Frame("rig", 0, 0, int(round(utc_s * 1e9)), RATE, "f32", freq, "PKTUSB", None,
                 FLAG_TX if tx else 0, data)


def _feed_seconds(asm: E.SlotAssembler, start_s: float, seconds: float, step: int = 240, **kw) -> list[E.Slot]:
    out = []
    for k in range(int(seconds * RATE) // step):
        out += asm.feed(_frame(start_s + k * step / RATE, step, **kw))
    return out


# --------------------------------------------------------------------------- créneaux

def test_slot_is_ready_at_14_s_aligned_on_utc():
    asm = E.SlotAssembler()
    assert _feed_seconds(asm, T0, 13.9) == []
    x = np.zeros(RATE, dtype=np.float32)
    x[600] = 1.0                                         # clic à T0 + 13,95 s
    slots = asm.feed(_frame(T0 + 13.9, RATE, x=x))
    assert len(slots) == 1
    slot = slots[0]
    assert slot.start_ns == T0 * 10**9 and slot.parity == 0 and slot.usable and slot.freq_hz == 14_074_000
    assert int(np.argmax(slot.samples)) == int(13.95 * RATE) and slot.samples.shape == (SLOT_SAMPLES,)
    assert _feed_seconds(asm, T0 + 14.9, 0.1) == []      # même créneau : rendu une seule fois
    later = _feed_seconds(asm, T0 + 15, 14.5)
    assert len(later) == 1 and later[0].parity == 1


def test_slot_with_transmission_or_missing_sound_is_not_usable():
    asm = E.SlotAssembler()
    slots = _feed_seconds(asm, T0, 5) + _feed_seconds(asm, T0 + 5, 1, tx=True) + _feed_seconds(asm, T0 + 6, 8.5)
    assert len(slots) == 1 and slots[0].tx and not slots[0].usable
    asm = E.SlotAssembler()
    slots = _feed_seconds(asm, T0 + 15, 3) + _feed_seconds(asm, T0 + 25, 4.5)     # trou de 7 s
    assert len(slots) == 1 and slots[0].cover < E.MIN_COVER and not slots[0].usable


def test_a_long_gap_returns_the_unfinished_slot_and_restarts():
    asm = E.SlotAssembler()
    first = _feed_seconds(asm, T0, 10)
    assert first == []
    slots = _feed_seconds(asm, T0 + 31, 0.2)              # deux créneaux plus loin
    assert len(slots) == 1 and slots[0].start_ns == T0 * 10**9 and not slots[0].usable


def test_clock_going_back_is_ignored():
    asm = E.SlotAssembler()
    _feed_seconds(asm, T0 + 15, 2)
    assert asm.feed(_frame(T0 + 1, 240)) == []


def test_jt9_depth_goes_down_at_once_and_up_slowly():
    t = {"now": 0.0}
    d = E.DepthControl(2.0, clock=lambda: t["now"])
    assert d.depth == 1
    for _ in range(8):
        d.record(0.5)
    assert d.depth == 1                                  # 5 minutes pas écoulées
    t["now"] = 400
    d.record(0.5)
    assert d.depth == 2
    d.record(2.5)
    assert d.depth == 1                                  # un créneau trop long : un cran de moins
    fixed = E.DepthControl(2.0, fixed=3)
    fixed.record(9.0, timed_out=True)
    assert fixed.depth == 3


# --------------------------------------------------------------------------- messages

@pytest.mark.parametrize("text,calls,sender,to,grid,cq,report", [
    ("CQ F4ABC JN18", ["F4ABC"], "F4ABC", "", "JN18", "", ""),
    ("CQ DX K1ABC FN42", ["K1ABC"], "K1ABC", "", "FN42", "DX", ""),
    ("CQ POTA EA3XYZ JN11", ["EA3XYZ"], "EA3XYZ", "", "JN11", "POTA", ""),
    ("F4ABC K1ABC -12", ["F4ABC", "K1ABC"], "K1ABC", "F4ABC", "", None, "-12"),
    ("K1ABC F4ABC R-05", ["K1ABC", "F4ABC"], "F4ABC", "K1ABC", "", None, "R-05"),
    ("F4ABC K1ABC RR73", ["F4ABC", "K1ABC"], "K1ABC", "F4ABC", "", None, "RR73"),
    ("F4ABC K1ABC R FN42", ["F4ABC", "K1ABC"], "K1ABC", "F4ABC", "FN42", None, ""),
    ("<...> F4ABC 73", ["F4ABC"], "F4ABC", "", "", None, "73"),
    ("TNX BOB 73 GL", [], "", "", "", None, ""),
])
def test_messages_are_read(text, calls, sender, to, grid, cq, report):
    p = parse(text)
    assert (list(p.calls), p.sender, p.to, p.grid, p.cq, p.report) == (calls, sender, to, grid, cq, report)


def test_enricher_marks_messages_for_me_distance_and_country():
    cty = SimpleNamespace(lookup=lambda call: SimpleNamespace(entity=SimpleNamespace(name="United States"))
                          if call.startswith("K") else None)
    e = Enricher("f4abc/p", "IN88", cty)
    assert base_call("F/EA3ABC/P") == "EA3ABC"
    item = e.item("F4ABC K1ABC FN42", db=-3.4, dt=0.12, hz=1201.6, decoder="ft8_lib", pass_no=1)
    assert item["to_me"] and item["country"] == "United States" and item["km"] == 5165 and item["az"] == 289
    assert (item["db"], item["dt"], item["hz"], item["pass"]) == (-3, 0.1, 1202, 1)
    assert not e.item("CQ F4ABC IN88", db=None, dt=0, hz=500, decoder="jt9", pass_no=2)["to_me"]   # mon propre CQ
    assert not e.item("K1ABC F4ABC -10", db=0, dt=0, hz=500, decoder="jt9", pass_no=2)["to_me"]    # envoyé par moi
    assert Enricher().item("CQ K1ABC FN42", db=0, dt=0, hz=1, decoder="jt9", pass_no=1)["km"] is None


def test_ft8_frequency_only_inside_amateur_bands():
    freqs = [7_074_000, 14_074_000, 28_074_000]
    assert S.ft8_frequency_for(14_230_000, freqs) == 14_074_000
    assert S.ft8_frequency_for(7_150_000, freqs) == 7_074_000
    assert S.ft8_frequency_for(27_555_000, freqs) is None          # CB : l'opérateur choisit (décision 6)
    assert S.ft8_frequency_for(10_136_000, freqs) is None          # bande sans fréquence FT8 dans la liste
    assert S.ft8_frequency_for(None, freqs) is None


# --------------------------------------------------------------------------- service

def _ft8cfg(**kw):
    base = dict(enabled=True, ft8lib_path="trx-ft8-decode", second_pass="auto", jt9_path="jt9", jt9_depth=0,
                second_pass_budget_s=2.0, frequencies=[7_074_000, 14_074_000], clock_max_s=1.0)
    base.update(kw)
    return SimpleNamespace(**base)


class FakeCtrl:
    def __init__(self, state):
        self.state, self.calls = state, []

    async def set_mode(self, mode, passband=0):
        self.calls.append(("mode", mode, passband))
        self.state.mode = mode

    async def set_frequency(self, hz):
        self.calls.append(("freq", hz))
        self.state.frequency_hz = hz


def _service(tmp_path, *, mode="USB", freq=14_230_000, cfg=None, resolve=lambda p: f"/bin/{p}", tx=None,
             callsign="F4ABC"):
    state = SimpleNamespace(frequency_hz=freq, mode=mode, passband_hz=3000)
    rig = RigSource(lambda: state)
    bus = ChannelBus(tx_active=(lambda: tx["on"]) if tx is not None else (lambda: False))
    bus.add_source(rig)
    ctrl = FakeCtrl(state)
    svc = S.Ft8Service(cfg or _ft8cfg(), "PKTUSB", bus, SimpleNamespace(state=state), ctrl, tmp_path / "ft8",
                       enricher=Enricher(callsign, "JN18"), resolve=resolve)
    return svc, ctrl, state, rig


def test_choosing_ft8_sets_digital_mode_and_ft8_frequency(tmp_path):
    async def scenario():
        svc, ctrl, state, _ = _service(tmp_path)
        await svc.set_on(True, by="PC")
        assert ctrl.calls == [("mode", "PKTUSB", 0), ("freq", 14_074_000)]
        assert svc.on and svc.snapshot()["on"] and svc.snapshot()["mode"] == "PKTUSB"
        await svc.set_on(True)                               # déjà en mode FT8 : rien de plus
        assert len(ctrl.calls) == 2
        await svc.set_on(False, by="PC")
        assert not svc.on and svc.reason == "operator" and state.mode == "PKTUSB"   # le poste n'est pas changé
    asyncio.run(scenario())


def test_outside_amateur_bands_the_frequency_is_left_alone(tmp_path):
    async def scenario():
        svc, ctrl, _, _ = _service(tmp_path, mode="PKTUSB", freq=27_555_000)
        await svc.set_on(True)
        assert ctrl.calls == []                               # déjà en mode numérique, CB : fréquence inchangée
        await svc.set_on(False)
    asyncio.run(scenario())


def test_missing_decoder_refuses_the_mode(tmp_path):
    async def scenario():
        svc, ctrl, _, _ = _service(tmp_path, resolve=lambda p: None)
        with pytest.raises(S.Ft8Error) as err:
            await svc.set_on(True)
        assert err.value.reason == "ft8_engine" and ctrl.calls == [] and not svc.on
        assert svc.hello()["available"] is False
    asyncio.run(scenario())


def test_second_pass_absent_or_off(tmp_path):
    async def scenario():
        svc, _, _, _ = _service(tmp_path, resolve=lambda p: "/bin/x" if p == "trx-ft8-decode" else None)
        await svc.set_on(True)
        assert svc.snapshot()["second_pass"] == {"state": "absent", "depth": None}
        await svc.set_on(False)
        svc, _, _, _ = _service(tmp_path, cfg=_ft8cfg(second_pass="off"))
        await svc.set_on(True)
        assert svc.snapshot()["second_pass"]["state"] == "off"
        await svc.set_on(False)
    asyncio.run(scenario())


def test_rig_leaving_the_digital_mode_leaves_ft8(tmp_path):
    async def scenario():
        svc, _, state, _ = _service(tmp_path)
        await svc.set_on(True)
        await svc.check_mode()
        assert svc.on
        state.frequency_hz = 7_074_000                        # QSY : on reste en FT8
        await svc.check_mode()
        assert svc.on
        state.mode = None                                     # mode illisible un instant : on attend
        await svc.check_mode()
        assert svc.on
        state.mode = "USB"                                    # face avant, ou un autre mode choisi par un client
        await svc.check_mode()
        assert not svc.on and svc.reason == "mode_left"
    asyncio.run(scenario())


def test_grace_before_the_rig_reports_the_digital_mode(tmp_path):
    async def scenario():
        t = {"now": 100.0}
        svc, ctrl, state, _ = _service(tmp_path)
        svc.monotonic = lambda: t["now"]

        async def slow_mode(mode, passband=0):                # le poste ne relit pas encore le nouveau mode
            ctrl.calls.append(("mode", mode, passband))
        ctrl.set_mode = slow_mode
        await svc.set_on(True)
        await svc.check_mode()
        assert svc.on                                         # délai de grâce
        t["now"] += S.MODE_GRACE_S + 1
        await svc.check_mode()
        assert not svc.on and svc.reason == "mode_left"
    asyncio.run(scenario())


def _patch_passes(monkeypatch, first, second=None):
    monkeypatch.setattr(S, "first_pass", first)
    if second is not None:
        monkeypatch.setattr(S, "second_pass", second)


async def _play_slots(rig: RigSource, seconds: float, start: float = T0 - 1.0, tx=None, tx_window=None):
    """Silence à 48 kHz donné au canal `rig` par trames de 20 ms, heure de la carte simulée."""
    clock = {"t": start}
    rig._clock = lambda: clock["t"]
    block = np.zeros(960, dtype="<i2").tobytes()
    for k in range(int(seconds / 0.02)):
        clock["t"] += 0.02
        if tx is not None:
            was = tx["on"]
            tx["on"] = tx_window is not None and tx_window[0] <= clock["t"] - T0 < tx_window[1]
            if was and not tx["on"]:
                await asyncio.sleep(1.2)                  # le bus garde le drapeau `tx` 1 s (temps réel) après
        rig.feed(block)
        if k % 10 == 0:
            await asyncio.sleep(0)
    for _ in range(30):
        await asyncio.sleep(0.01)


def test_two_passes_reach_the_clients_and_feed_the_clock(tmp_path, monkeypatch):
    seen_slots = []

    def first(program, slot, workdir):
        seen_slots.append(slot.start_ns)
        return E.PassResult([Decode("CQ K1ABC FN42", 1200, 0.1, -10, "ft8_lib"),
                             Decode("F4ABC EA3XYZ JN11", 800, 0.2, -5, "ft8_lib"),
                             Decode("CQ DL1AAA JO62", 600, 0.1, -12, "ft8_lib")], "", 0.03)

    def second(program, wav, workdir, depth, timeout_s):
        assert depth == 1 and timeout_s == S.JT9_TIMEOUT_S
        return E.PassResult([Decode("CQ K1ABC FN42", 1200, 0.1, -14, "jt9"),
                             Decode("CQ JA1ZZZ PM95", 2000, 0.0, -20, "jt9"),
                             Decode("G4XXX F5YYY IO91", 1500, 0.2, -18, "jt9")], "", 1.2, depth)

    _patch_passes(monkeypatch, first, second)

    async def scenario():
        svc, _, _, rig = _service(tmp_path)
        got = []
        svc.add_listener(got.append)
        await svc.set_on(True)
        await asyncio.sleep(0)
        await _play_slots(rig, 16.0)
        assert seen_slots == [T0 * 10**9]
        p1 = [m for m in got if m["pass"] == 1]
        p2 = [m for m in got if m["pass"] == 2]
        assert len(p1) == 1 and len(p2) == 1
        assert p1[0]["type"] == "ft8_decodes" and p1[0]["source"] == "trx"
        assert p1[0]["cycle"] == {"start_ms": T0 * 1000, "parity": 0, "freq_hz": 14_074_000}
        assert [i["msg"] for i in p1[0]["items"]] == ["CQ K1ABC FN42", "F4ABC EA3XYZ JN11", "CQ DL1AAA JO62"]
        assert p1[0]["items"][1]["to_me"]
        assert [i["msg"] for i in p2[0]["items"]] == ["CQ JA1ZZZ PM95", "G4XXX F5YYY IO91"]
        assert p2[0]["updates"] == [{"msg": "CQ K1ABC FN42", "db": -14}]
        assert svc.clock_offset() == 0.1 and svc.clock_state()["level"] == "green"
        assert list(svc.recent) == got and svc.snapshot()["count"] == 5
        await svc.set_on(False)
    asyncio.run(scenario())


def test_own_transmission_slot_is_not_decoded(tmp_path, monkeypatch):
    calls = []
    _patch_passes(monkeypatch, lambda program, slot, workdir: calls.append(slot) or E.PassResult())

    async def scenario():
        tx = {"on": False}
        svc, _, _, rig = _service(tmp_path, tx=tx)
        await svc.set_on(True)
        await asyncio.sleep(0)
        await _play_slots(rig, 31.0, tx=tx, tx_window=(2.0, 4.0))
        assert svc.counts["skipped_tx"] == 1
        assert [s.start_ns for s in calls] == [(T0 + 15) * 10**9]
        await svc.set_on(False)
    asyncio.run(scenario())


def test_decoder_failing_four_slots_is_reported_once(tmp_path, monkeypatch):
    _patch_passes(monkeypatch, lambda program, slot, workdir: E.PassResult(error="code 3"))
    events = []
    monkeypatch.setattr(S, "emit_event", lambda code, **kw: events.append((code, kw.get("module"))))

    async def scenario():
        svc, _, _, rig = _service(tmp_path, cfg=_ft8cfg(second_pass="off"))
        await svc.set_on(True)
        await asyncio.sleep(0)
        await _play_slots(rig, 15 * 5)
        assert svc.engine == "panne" and svc.snapshot()["engine"] == "panne"
        assert events.count((S.codes.ORT_6501, "FT8 (ft8_lib)")) == 1
        await svc.set_on(False)
    asyncio.run(scenario())


def test_second_pass_failing_stops_it_but_not_the_first(tmp_path, monkeypatch):
    firsts = []
    _patch_passes(monkeypatch, lambda program, slot, workdir: firsts.append(1) or E.PassResult(),
                  lambda program, wav, workdir, depth, timeout_s: E.PassResult(error="code 1", depth=depth))

    async def scenario():
        svc, _, _, rig = _service(tmp_path)
        await svc.set_on(True)
        await asyncio.sleep(0)
        await _play_slots(rig, 15 * 6)
        assert svc.second == "panne" and svc.engine == "ok" and len(firsts) >= 5
        await svc.set_on(False)
    asyncio.run(scenario())


def test_clock_needs_five_messages_and_turns_red_beyond_the_limit(tmp_path):
    svc, _, _, _ = _service(tmp_path)
    svc._clock_note([0.6, 0.7])
    assert svc.clock_state() == {"offset_s": None, "level": "unknown", "max_s": 1.0,
                                 "system": {"synced": None, "offset_s": None, "tool": ""}}
    svc._clock_note([0.7, 0.8, 0.7])
    assert svc.clock_state()["level"] == "orange"
    for _ in range(4):
        svc._clock_note([1.4] * 3)
    assert svc.clock_state()["level"] == "red"


# --------------------------------------------------------------------------- PTT de phonie (tests de panne)

def test_voice_ptt_is_refused_in_ft8_mode_but_cuts_always_work():
    from test_safety import run, station, until
    from trxstation.gateway.safety.ptt import Refused

    async def scenario(fake):
        async with station(fake) as (ctrl, link, gate):
            mode = {"on": True}
            ctrl.voice_block = lambda: "ft8_on" if mode["on"] else None
            with pytest.raises(Refused) as err:
                await ctrl.toggle("phone")
            assert err.value.reason == "ft8_on" and not fake.ptt and ctrl.snapshot().state == "RX"
            with pytest.raises(Refused) as err:
                await ctrl.send_selcall("phone", lambda: asyncio.sleep(0), 0.5)
            assert err.value.reason == "ft8_on" and not fake.ptt
            await ctrl.force_rx("stop", by="phone")           # une coupure n'est jamais refusée
            ctrl.voice_block = lambda: 1 / 0                  # erreur de lecture : en cas de doute, ne pas émettre
            with pytest.raises(Refused):
                await ctrl.toggle("phone")
            mode["on"] = False
            ctrl.voice_block = lambda: "ft8_on" if mode["on"] else None
            await ctrl.toggle("phone")                        # mode FT8 quitté : la phonie revient
            await until(lambda: fake.ptt)
            await ctrl.toggle("phone")
            await until(lambda: not fake.ptt)
    run(scenario)


def test_voice_ptt_is_refused_in_sstv_mode_too():
    """Q11 (décision de l'utilisateur, 2026-12-28) : la phonie seulement en mode phonie ; un opérateur en mode SSTV
    bloque le PTT de phonie (`sstv_on`), la veille SSTV seule ne bloque rien ; une coupure n'est jamais refusée."""
    from test_safety import run, station, until
    from trxstation.gateway.main import voice_block
    from trxstation.gateway.safety.ptt import Refused

    class Sstv:
        viewers = {"phone": None}
        def active(self):
            return bool(self.viewers)

    class Ft8:
        on = False

    ft8, sstv = Ft8(), Sstv()
    why = voice_block(ft8, sstv)
    assert why() == "sstv_on"
    ft8.on = True
    assert why() == "ft8_on"
    ft8.on = False
    assert voice_block(None, None)() is None and voice_block(ft8, None)() is None

    async def scenario(fake):
        async with station(fake) as (ctrl, link, gate):
            ctrl.voice_block = voice_block(None, sstv)
            with pytest.raises(Refused) as err:
                await ctrl.toggle("phone")
            assert err.value.reason == "sstv_on" and not fake.ptt and ctrl.snapshot().state == "RX"
            with pytest.raises(Refused) as err:
                await ctrl.send_selcall("phone", lambda: asyncio.sleep(0), 0.5)
            assert err.value.reason == "sstv_on" and not fake.ptt
            await ctrl.force_rx("stop", by="phone")
            sstv.viewers = {}                                 # opérateur sorti du mode SSTV : la phonie revient
            await ctrl.toggle("phone")
            await until(lambda: fake.ptt)
            await ctrl.toggle("phone")
            await until(lambda: not fake.ptt)
    run(scenario)


def test_ft8_mode_through_the_fake_rig():
    """Mode FT8 choisi avec le modèle factice Hamlib : mode numérique et fréquence par les commandes ordinaires."""
    from test_safety import run, station, until

    async def scenario(fake):
        async with station(fake) as (ctrl, link, gate):
            await ctrl.set_frequency(14_230_000)
            await until(lambda: link.state.frequency_hz == 14_230_000)
            bus = ChannelBus(tx_active=lambda: False)
            bus.add_source(RigSource(lambda: link.state))
            svc = S.Ft8Service(_ft8cfg(), "PKTUSB", bus, link, ctrl, Path("."), resolve=lambda p: "/bin/x")
            ctrl.voice_block = lambda: "ft8_on" if svc.on else None
            await svc.set_on(True, by="phone")
            await until(lambda: link.state.mode == "PKTUSB" and link.state.frequency_hz == 14_074_000)
            await svc.check_mode()
            assert svc.on
            from trxstation.gateway.safety.ptt import Refused
            with pytest.raises(Refused):
                await ctrl.toggle("phone")
            await ctrl.set_mode("USB", 0)                     # autre mode choisi : FT8 quitté, phonie rendue
            await until(lambda: link.state.mode == "USB")
            await svc.check_mode()
            assert not svc.on and svc.reason == "mode_left"
            await ctrl.toggle("phone")
            await until(lambda: fake.ptt)
            await ctrl.force_rx("stop")
            await until(lambda: not fake.ptt)
    run(scenario)


# --------------------------------------------------------------------------- session, protocole, réglages

def test_command_is_known_operator_only_and_announced():
    assert "ft8_set" in COMMANDS and "ft8" in OPTIONAL_FEATURES and "ft8_set" not in LISTENER_COMMANDS
    assert parse_command(json.dumps({"cmd": "ft8_set", "id": 1, "on": True})).params == {"on": True}
    for bad in ({}, {"on": 1}, {"on": True, "freq": 14074000}):
        with pytest.raises(ProtocolError):
            parse_command(json.dumps({"cmd": "ft8_set", **bad}))


def _session(ft8, *, listener=False, ptt="RX", cw_owner=None, freedv_on=False, results=None):
    from trxstation.gateway.api.session import ControlSession
    s = SimpleNamespace(ft8=ft8, listener=listener, client_id="PC",
                        ctrl=SimpleNamespace(snapshot=lambda: SimpleNamespace(state=ptt)),
                        link=SimpleNamespace(state=SimpleNamespace(ptt=False)),
                        cw=SimpleNamespace(owner=cw_owner), freedv=SimpleNamespace(on=freedv_on),
                        _result=lambda cid, ok, **kw: results.append((ok, kw)))
    return s, ControlSession


def test_session_refusals_and_success(tmp_path):
    async def scenario():
        svc, ctrl, _, _ = _service(tmp_path)
        on = parse_command(json.dumps({"cmd": "ft8_set", "id": 1, "on": True}))
        results: list = []
        for kw, reason in (({"listener": True}, "ft8_unavailable"), ({"ptt": "TX"}, "ft8_tx"),
                           ({"cw_owner": "car"}, "ft8_busy"), ({"freedv_on": True}, "ft8_busy")):
            s, CS = _session(svc, results=results, **kw)
            await CS._ft8_set(s, on)
            assert results[-1][0] is False and results[-1][1]["reason"] == reason, kw
        s, CS = _session(None, results=results)
        await CS._ft8_set(s, on)
        assert results[-1][1]["reason"] == "ft8_unavailable"
        assert ctrl.calls == []
        s, CS = _session(svc, results=results)
        await CS._ft8_set(s, on)
        assert results[-1][0] is True and results[-1][1]["ft8"]["on"] is True
        await CS._ft8_set(s, parse_command(json.dumps({"cmd": "ft8_set", "id": 2, "on": False})))
        assert results[-1][1]["ft8"]["on"] is False
    asyncio.run(scenario())


def test_refusal_texts_exist_in_the_five_languages():
    folder = Path(__file__).resolve().parents[1] / "trxstation" / "i18n"
    for lang in ("fr", "en", "de", "es", "pt"):
        data = json.loads((folder / f"client.{lang}.json").read_text(encoding="utf-8"))
        for code in ("ft8_unavailable", "ft8_tx", "ft8_busy", "ft8_on", "ft8_engine", "sstv_on"):
            assert data.get(f"refus.{code}"), (lang, code)


def test_settings_are_validated():
    from trxstation.config import Config, Digital, Ft8, Rig, _digital_problems, _ft8_problems, digital_mode
    assert _ft8_problems(Ft8()) == [] and _digital_problems(Digital(), Rig()) == []
    assert digital_mode(Config()) == "PKTUSB"
    assert digital_mode(Config(digital=Digital(mode="usb"))) == "USB"
    assert len(_ft8_problems(Ft8(second_pass="toujours", jt9_depth=4, clock_max_s=3.0, frequencies=[],
                                 jt9_path=""))) == 5
    assert _digital_problems(Digital(mode="PKT USB"), Rig())
    assert _digital_problems(Digital(mode="USB"), Rig(tx_modes=["PKTUSB"]))
    assert _digital_problems(Digital(), Rig(tx_modes=["USB"]))        # défaut PKTUSB absent de tx_modes : bloquant
    assert not _digital_problems(Digital(), Rig(tx_modes=["USB"]), used=False)   # FT8 hors service : pas confronté
    assert not _digital_problems(Digital(mode="USB"), Rig(tx_modes=["USB", "LSB"]))


def test_shared_examples_match_what_the_station_sends(tmp_path):
    examples = json.loads((Path(__file__).parent / "protocol" / "messages.json").read_text(encoding="utf-8"))
    svc, _, _, _ = _service(tmp_path)
    assert set(examples["state_ft8"]["ft8"]) == set(svc.snapshot())
    assert set(examples["hello_ft8"]["ft8"]) == set(svc.hello())
    item = Enricher("F4ABC", "JN18").item("CQ K1ABC FN42", db=-1, dt=0, hz=1, decoder="ft8_lib", pass_no=1)
    for message in examples["ft8_decodes"]:
        assert all(set(i) == set(item) for i in message["items"])
    assert set(examples["ft8_set_result"]["ft8"]) == set(svc.snapshot())
