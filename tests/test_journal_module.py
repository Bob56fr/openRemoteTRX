# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Journal de trafic, lot J1 : base SQLite, module « journal » du bus, commande « journal » de la passerelle."""
from __future__ import annotations

import asyncio
import base64
import json
import time
from types import SimpleNamespace

import pytest

from trxstation.journal import adif, fields
from trxstation.journal.service import JournalService
from trxstation.journal.store import JournalStore, StoreRefused
from trxstation.modules.bus import CommandRefused
from trxstation.modules.client import CallRefused

T0 = 1_788_000_000.0


class Clock:
    def __init__(self) -> None:
        self.t = T0

    def __call__(self) -> float:
        return self.t


class FakeBus:
    def __init__(self) -> None:
        self.messages: list[dict] = []

    async def client_message(self, **m) -> None:
        self.messages.append(m)


def _cfg(tmp_path, *, enabled=True, cb=False):
    from trxstation.setup_wizard import dummy_config
    cfg = dummy_config()
    cfg.supervisor.state_dir = str(tmp_path / "etat")
    cfg.journal.enabled, cfg.journal.cb = enabled, cb
    cfg.journal.callsign, cfg.journal.cb_callsign, cfg.journal.locator = "F4XYZ", "14 XY 001", "IN87kq"
    cfg.modules.run = ["journal"]
    return cfg


def _service(tmp_path, **kw):
    clock, bus = Clock(), FakeBus()
    svc = JournalService(_cfg(tmp_path, **kw), bus, clock=clock)
    svc.open_stores()
    return svc, clock, bus


def call(svc, action, args=None, who="BOB"):
    return asyncio.run(svc.on_call({"action": action, "args": args or {}, "client": "phone", "operator": who}))


def refused(svc, action, args=None) -> str:
    with pytest.raises(CallRefused) as exc:
        call(svc, action, args)
    return exc.value.code


# ------------------------------------------------------------------ base
def test_store_traces_every_change_and_refuses_a_stale_revision(tmp_path):
    s = JournalStore(tmp_path / "j.sqlite", "ra")
    q = s.create("manual", {"time_on_ms": 1, "freq_hz": 14195000, "mode": "SSB", "submode": "USB"}, by="BOB",
                 now_ms=10)
    assert q["status"] == "draft" and q["revision"] == 1 and q["operator"] == "BOB"
    with pytest.raises(StoreRefused) as e:
        s.validate(q["id"], 1, by="BOB", now_ms=11)
    assert e.value.code == "journal_call"
    q = s.update(q["id"], 1, {"call": "EA8XYZ", "name": "Juan"}, by="BOB", now_ms=12)
    q = s.validate(q["id"], 2, by="BOB", now_ms=13)
    assert q["status"] == "valid" and q["name"] == "Juan" and q["revision"] == 3
    with pytest.raises(StoreRefused) as e:
        s.update(q["id"], 2, {"name": "X"}, by="ALICE", now_ms=14)
    assert e.value.code == "journal_conflict"
    q = s.delete(q["id"], 3, by="BOB", now_ms=15)
    assert q["status"] == "deleted" and s.list()[0] == []
    q = s.restore(q["id"], 4, by="BOB", now_ms=16)
    assert q["status"] == "valid"
    assert [r["action"] for r in s.revisions(q["id"])] == ["update", "validate", "delete", "restore"]
    q = s.update(q["id"], 5, {"name": None}, by="BOB", now_ms=17)
    assert "name" not in q


def test_history_groups_portable_calls_and_keeps_the_permanent_note(tmp_path):
    s = JournalStore(tmp_path / "j.sqlite", "ra")
    for i, call_ in enumerate(("EA8XYZ", "EA8XYZ/P", "F/EA8XYZ")):
        q = s.create("manual", {"call": call_, "time_on_ms": 1000 * i, "freq_hz": 14195000, "mode": "SSB"},
                     by="BOB", now_ms=1)
        s.validate(q["id"], 1, by="BOB", now_ms=2)
    s.set_note("EA8XYZ/P", "Juan, passionné d'antennes", now_ms=3)
    h = s.history("EA8XYZ")
    assert h["count"] == 3 and h["last"]["call"] == "F/EA8XYZ" and h["note"] == "Juan, passionné d'antennes"


def test_a_hundred_thousand_qsos_stay_fast(tmp_path):
    """Cahier § 12 : au moins 100 000 QSO sans ralentissement de la page QSO (liste, historique, brouillons)."""
    s = JournalStore(tmp_path / "j.sqlite", "ra")
    rows = [(f"{i:032x}", "valid", "manual", f"F{i % 9}ABC{i % 500}", f"F{i % 9}ABC{i % 500}", 1_700_000_000_000 + i * 60_000,
             14_000_000 + (i % 350) * 1000, "SSB", "{}", 0, 0) for i in range(100_000)]
    s.conn.execute("BEGIN")
    s.conn.executemany("INSERT INTO qso (id, status, origin, call, call_key, time_on_ms, freq_hz, mode, fields_json,"
                       " created_ms, updated_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    s.conn.execute("COMMIT")
    t = time.perf_counter()
    qsos, more = s.list(limit=50)
    h = s.history("F3ABC3")
    d = s.drafts()
    sug = s.suggest("F3ABC3")
    took = time.perf_counter() - t
    expected = sum(1 for i in range(100_000) if i % 9 == 3 and i % 500 == 3)
    assert len(qsos) == 50 and more and h["count"] == expected and d == []
    assert sug and all("F3ABC3" in c for c in sug)
    assert took < 0.5, f"{took:.3f} s"


def test_fields_from_a_client_are_a_closed_list():
    assert fields.clean({"call": " f4abc ", "gridsquare": "in88gs", "app": {"AMP_W": "500"}}, "ra") == {
        "call": "F4ABC", "gridsquare": "IN88gs", "app": {"AMP_W": "500"}}
    for bad in ({"password": "x"}, {"call": "F4 AB!"}, {"gridsquare": "ZZ99"}, {"tx_pwr_w": -1},
                {"comment": "x" * 2001}, {"app": {"SHELL": "x"}}, {"mode": "ssb"}, {"freq_hz": 5}):
        with pytest.raises(fields.FieldError):
            fields.clean(bad, "ra")


# ------------------------------------------------------------------ module
def test_two_passes_on_the_same_frequency_open_a_probable_draft_and_log_every_transmission(tmp_path):
    svc, clock, bus = _service(tmp_path)

    async def run():
        await svc.on_event("freq_mode", {"freq": 14195000, "mode": "PKTUSB"})
        for start, end in ((0, 20), (60, 90)):
            clock.t = T0 + start
            await svc.on_event("ptt", {"active": True, "owner": "phone"})
            clock.t = T0 + end
            await svc.on_event("ptt", {"active": False, "owner": None, "reason": "toggle"})
    asyncio.run(run())
    drafts = call(svc, "list", {"activity": "ra", "status": "draft"})["qsos"]
    assert len(drafts) == 1
    d = drafts[0]
    assert d["origin"] == "probable" and d["mode"] == "SSB" and d["submode"] == "USB" and d["rst_sent"] == "59"
    assert d["time_on_ms"] == int(T0 * 1000) and d["time_off_ms"] == int((T0 + 90) * 1000)
    assert d["station_callsign"] == "F4XYZ" and d["operator"] == "phone" and d["my_gridsquare"] == "IN87kq"
    assert svc.stores["ra"].conn.execute("SELECT COUNT(*) FROM tx_log").fetchone()[0] == 2
    assert bus.messages[-1]["kind"] == "journal" and bus.messages[-1]["scope"] == "operators"
    assert bus.messages[-1]["drafts"][0]["id"] == d["id"]


def test_an_ft8_qso_of_the_gateway_becomes_one_valid_decoded_qso_without_a_probable_draft(tmp_path):
    svc, clock, bus = _service(tmp_path)
    record = {"call": "EA3XYZ", "mode": "FT8", "freq_hz": 14075500, "rst_sent": "-12", "rst_rcvd": "-08",
              "time_on_ms": int(T0 * 1000), "time_off_ms": int((T0 + 58) * 1000), "gridsquare": "JN11",
              "operator": "phone"}

    async def run():
        await svc.on_event("freq_mode", {"freq": 14074000, "mode": "PKTUSB"})
        await svc.on_event("ft8_qso", {"active": True, "kind": "cq", "call": "", "owner": "phone"})
        for start, end in ((0, 13), (30, 43), (60, 73)):      # trois émissions du QSO
            clock.t = T0 + start
            await svc.on_event("ptt", {"active": True, "owner": "phone"})
            clock.t = T0 + end
            await svc.on_event("ptt", {"active": False, "owner": None, "reason": "ft8_sent"})
        await svc.on_event("ft8_qso", {"active": False, "reason": "ft8_qso_done", "record": record})
        await svc.on_event("ft8_qso", {"active": False, "reason": "ft8_no_answer", "record": None})   # incomplet : rien
    asyncio.run(run())
    assert call(svc, "list", {"activity": "ra", "status": "draft"})["qsos"] == []       # pas de doublon probable
    valid = call(svc, "list", {"activity": "ra", "status": "valid"})["qsos"]
    assert len(valid) == 1
    q = valid[0]
    assert q["origin"] == "decoded" and q["call"] == "EA3XYZ" and q["mode"] == "FT8" and q["rst_rcvd"] == "-08"
    assert q["freq_hz"] == 14075500 and q["station_callsign"] == "F4XYZ" and q["operator"] == "phone"
    assert svc.stores["ra"].conn.execute("SELECT COUNT(*) FROM tx_log").fetchone()[0] == 3   # émissions notées
    assert svc.ft8_active is False


def test_cb_transmissions_make_no_draft_unless_the_cb_activity_is_kept(tmp_path):
    for cb, expected in ((False, 0), (True, 1)):
        svc, clock, _ = _service(tmp_path / str(cb), cb=cb)

        async def run():
            await svc.on_event("freq_mode", {"freq": 27555000, "mode": "USB"})
            for start, end in ((0, 10), (30, 40)):
                clock.t = T0 + start
                await svc.on_event("ptt", {"active": True})
                clock.t = T0 + end
                await svc.on_event("ptt", {"active": False})
        asyncio.run(run())
        assert sum(len(s.drafts()) for s in svc.stores.values()) == expected
        if cb:
            assert svc.stores["cb"].drafts()[0]["station_callsign"] == "14 XY 001"
            assert svc.stores["ra"].drafts() == []


def test_operator_commands_mark_save_validate_conflict_and_export(tmp_path):
    svc, clock, _ = _service(tmp_path)
    assert refused(svc, "mark") == "journal_rig"
    asyncio.run(svc.on_event("freq_mode", {"freq": 7100000, "mode": "LSB"}))
    q = call(svc, "mark")["qso"]
    assert q["origin"] == "mark" and q["freq_hz"] == 7100000 and q["submode"] == "LSB" and q["operator"] == "BOB"
    q = call(svc, "save", {"activity": "ra", "id": q["id"], "revision": q["revision"],
                           "fields": {"call": "ea8xyz", "rst_rcvd": "57"}, "validate": True})["qso"]
    assert q["status"] == "valid" and q["call"] == "EA8XYZ"
    assert refused(svc, "save", {"activity": "ra", "id": q["id"], "revision": 1, "fields": {"name": "X"}}) == \
        "journal_conflict"
    assert refused(svc, "save", {"activity": "ra", "fields": {"rig": 3}}) == "journal_field"
    assert refused(svc, "list", {"activity": "cb"}) == "journal_cb_off"
    assert refused(svc, "list", {"activity": "xx"}) == "journal_activity"
    asyncio.run(svc.on_event("freq_mode", {"freq": 27430000, "mode": "USB"}))     # 11 m, journal CB pas activé
    assert refused(svc, "mark") == "journal_cb_off"
    asyncio.run(svc.on_event("freq_mode", {"freq": 7100000, "mode": "LSB"}))
    assert refused(svc, "get", {"activity": "ra", "id": "0" * 32}) == "journal_unknown"
    manual = call(svc, "save", {"activity": "ra", "fields": {"call": "JA1ABC", "freq_hz": 14075500, "mode": "FT8",
                                                             "rst_sent": "-12"}, "validate": True})["qso"]
    assert manual["origin"] == "manual" and manual["status"] == "valid" and manual["submode"] == "LSB"
    h = call(svc, "history", {"activity": "ra", "call": "EA8XYZ/P"})
    assert h["count"] == 1
    part = call(svc, "export", {"activity": "ra"})
    assert part["parts"] == 1 and part["name"] == "journal-ra.adi"
    _, recs = adif.parse(base64.b64decode(part["data"]))
    assert {r["CALL"] for r in recs} == {"EA8XYZ", "JA1ABC"}


def test_suggest_gives_logged_calls_and_the_country_while_typing(tmp_path):
    """Grand clavier (lot J3) : indicatifs du journal (commençant par le texte d'abord), pays d'après cty.dat."""
    svc, clock, _ = _service(tmp_path)
    for i, c in enumerate(("EA8XYZ", "F4ABC", "F4ABD", "XF4ABZ", "F4ABE")):
        clock.t += 60
        call(svc, "save", {"activity": "ra", "fields": {"call": c, "freq_hz": 14195000, "mode": "SSB"},
                               "validate": i != 4})
    r = call(svc, "suggest", {"activity": "ra", "text": "f4ab"})
    assert r["text"] == "F4AB" and r["calls"][:2] == ["F4ABD", "F4ABC"] and r["calls"][2] == "XF4ABZ"
    assert r["country"] is None                                   # pas encore de cty.dat
    assert call(svc, "suggest", {"activity": "ra", "text": "%"})["calls"] == []   # joker pris à la lettre
    cty_dir = tmp_path / "etat" / "cluster"
    cty_dir.mkdir(parents=True)
    from trxstation.cluster import cty as ctymod
    ent = "".join(f"Pays {n}:  14:  27:  EU:  46.00:  -2.00:  -1.0:  Q{n}:\n    Q{n};\n" for n in range(300))
    (cty_dir / "cty.dat").write_text("France:  14:  27:  EU:  46.00:  -2.00:  -1.0:  F:\n    F,TM;\n" + ent,
                                     encoding="latin-1")
    assert len(ctymod.Cty.load(cty_dir / "cty.dat")) >= 300
    clock.t += 61
    r = call(svc, "suggest", {"activity": "ra", "text": "F4AB"})
    assert r["country"] == "France" and r["continent"] == "EU"
    assert refused(svc, "suggest", {"activity": "ra", "text": " "}) == "journal_args"


def test_settings_change_the_probable_thresholds_and_are_kept(tmp_path):
    svc, _, _ = _service(tmp_path)
    r = call(svc, "settings", {"probable": {"min_passes": 1, "enabled": False}})
    assert r["probable"]["min_passes"] == 1 and r["probable"]["enabled"] is False
    assert refused(svc, "settings", {"probable": {"min_passes": 0}}) == "journal_args"
    assert refused(svc, "settings", {"probable": {"secret": 1}}) == "journal_args"
    again, _, _ = _service(tmp_path)
    assert again.thresholds_dict()["min_passes"] == 1


def test_a_disabled_journal_answers_info_and_refuses_the_rest(tmp_path):
    svc, _, _ = _service(tmp_path, enabled=False)
    assert call(svc, "info")["enabled"] is False
    assert refused(svc, "list", {"activity": "ra"}) == "journal_off"


def test_a_large_export_comes_in_parts_that_glue_back(tmp_path):
    svc, _, _ = _service(tmp_path)
    s = svc.stores["ra"]
    for i in range(400):
        q = s.create("manual", {"call": f"F4A{i:03d}", "time_on_ms": 1_788_000_000_000 + i * 60_000,
                                "freq_hz": 14195000, "mode": "SSB", "comment": "x" * 100}, by="BOB", now_ms=1)
        s.validate(q["id"], 1, by="BOB", now_ms=2)
    first = call(svc, "export", {"activity": "ra"})
    assert first["parts"] > 1
    data = b"".join(base64.b64decode(call(svc, "export", {"activity": "ra", "part": n})["data"])
                    for n in range(first["parts"]))
    assert len(data) == first["size"] and len(adif.parse(data)[1]) == 400


# ------------------------------------------------------------------ passerelle
def _session(sent, *, role="operator", journal=None):
    from trxstation.gateway.api.session import ControlSession
    ctrl = SimpleNamespace(snapshot=lambda: SimpleNamespace(state="RX"), heartbeat=lambda cid: None,
                           config=SimpleNamespace(rig=SimpleNamespace(), safety=SimpleNamespace(allow_replay=False)))
    s = ControlSession("phone", ctrl, SimpleNamespace(), None, None, sent.append, role=role)
    s.journal_call = journal
    return s


def test_journal_command_is_relayed_for_an_operator_only_with_the_station_naming_the_operator():
    calls, sent = [], []

    async def journal(data):
        calls.append(data)
        if data["action"] == "validate":
            raise CommandRefused("journal_call", "indicatif obligatoire")
        return {"qsos": []}

    s = _session(sent, journal=journal)
    assert "journal" in s.features()
    asyncio.run(s.on_message(json.dumps({"cmd": "journal", "id": 1, "action": "list", "args": {"operator": "X"}})))
    assert sent[-1] == {"type": "result", "id": 1, "ok": True, "action": "list", "data": {"qsos": []}}
    assert calls[-1]["operator"] == "phone" and calls[-1]["client"] == "phone"
    asyncio.run(s.on_message(json.dumps({"cmd": "journal", "id": 2, "action": "validate", "args": {}})))
    assert sent[-1]["ok"] is False and sent[-1]["reason"] == "journal_call"
    asyncio.run(s.on_message(json.dumps({"cmd": "journal", "id": 3, "action": "drop"})))
    assert sent[-1]["type"] == "error" and sent[-1]["code"] == "invalid_params"
    bare = _session(sent)
    assert "journal" not in bare.features()
    asyncio.run(bare.on_message(json.dumps({"cmd": "journal", "id": 4, "action": "info"})))
    assert sent[-1]["reason"] == "journal_unavailable"
    visitor_sent = []
    visitor = _session(visitor_sent, role="listener", journal=journal)
    assert "journal" not in visitor.features()
    before = len(calls)
    asyncio.run(visitor.on_message(json.dumps({"cmd": "journal", "id": 5, "action": "list"})))
    assert len(calls) == before and visitor_sent[-1].get("ok") is not True


def test_ptt_event_names_the_operator_for_the_modules():
    from trxstation.modules.gateway_bridge import ModuleBridge
    published = []
    bridge = ModuleBridge.__new__(ModuleBridge)
    bridge.bus = SimpleNamespace(publish=lambda name, data: published.append((name, data)))
    bridge._last_ptt = "RX"
    bridge._on_ptt(SimpleNamespace(state="TX", owner="phone", last_cut_reason=""))
    bridge._on_ptt(SimpleNamespace(state="RX", owner=None, last_cut_reason="tot"))
    assert published == [("ptt", {"active": True, "state": "TX", "owner": "phone", "reason": None}),
                         ("ptt", {"active": False, "state": "RX", "owner": None, "reason": "tot"})]
