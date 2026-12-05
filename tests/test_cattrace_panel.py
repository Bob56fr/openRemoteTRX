# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Traceur CAT, lot T3 (docs/trace-cat-cahier-des-charges.md § 4 et § 7) : section [trace] des fiches de poste,
façade reconstituée (1 ou 2 récepteurs, MAIN / COMMUN / SUB), « jamais vu » distinct de « arrêt », changé sur le
poste, récepteur incertain, inconnues, trace figée et curseur de temps. Lecture seule : rien n'est envoyé au poste."""
import asyncio
import json

import pytest

from trxstation import rigspec
from trxstation.cattrace import CatTracer
from trxstation.cattrace.decode import table
from trxstation.cattrace.panel import Panel, display, entry_key, from_trace, layout, overrides_of, table_target
from trxstation.rigspec import RigSpecError


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def tracer(**kw):
    clock = kw.pop("clock", Clock())
    return CatTracer(clock=clock, wall=lambda: 1_765_000_000.0 + clock.now, **kw), clock


def rec(tr, clock, line, reply, rprt=0, error=None, ms=5.0):
    started = clock.now
    clock.now += ms / 1000
    tr.record(line, started, reply, rprt, error)
    return tr.entries()[-1]


def control(panel, column, ident):
    for group in panel["columns"][column]:
        for c in group["controls"]:
            if c["id"] == ident:
                return c
    return None


def ftdx101():
    spec = rigspec.load(1040)
    return {"receivers": 2, "overrides": overrides_of(spec),
            "vfo_map": {"VFOA": spec.trace.vfo_a, "VFOB": spec.trace.vfo_b}}


# ---------------------------------------------------------------------- fiche du poste

def test_trace_section_of_the_rig_specs():
    spec = rigspec.load(1040)
    assert (spec.trace.vfo_a, spec.trace.vfo_b) == ("main", "sub")
    assert set(spec.trace.common) == {"level SQL", "level NB"}
    assert "trace" not in spec.to_dict()                     # propre au traceur : jamais dans hello.rig_spec
    assert rigspec.load(3094).trace == rigspec.Trace()        # IC-7300MK2 : rien à corriger
    for key in (*spec.trace.common, *spec.trace.per_receiver):  # clés connues de la table rigctld
        kind, name = key.split(" ", 1)
        assert name in table("rigctld")["levels" if kind == "level" else "funcs"]


@pytest.mark.parametrize("extra, words", [
    ('[trace]\nvfo_a = "left"\n', "vfo_a"),
    ('[trace]\nvfo_a = "main"\nvfo_b = "sub"\n', "receivers = 2"),
    ('[trace]\ncommon = ["SQL"]\n', "level NOM"),
    ('[trace]\ncommon = ["level SQL"]\nper_receiver = ["level SQL"]\n', "à la fois"),
    ('[trace]\nfoo = 1\n', "inconnu"),
])
def test_a_wrong_trace_section_is_refused(extra, words):
    text = 'format = 1\nmodel = 9\nname = "x"\nreceivers = 1\nverified = false\n' + extra
    with pytest.raises(RigSpecError, match=words):
        rigspec.parse(text)


def test_every_panel_control_is_known_of_the_rigctld_table():
    names = {spec["name"] for spec in table("rigctld")["commands"].values()}
    ids = []
    for group in layout():
        for c in group["controls"]:
            ids.append(c["id"])
            key = c["key"]
            if key.startswith(("level ", "func ")):
                kind, name = key.split(" ", 1)
                assert name in table("rigctld")["levels" if kind == "level" else "funcs"], key
            else:
                assert f"get_{key}" in names or f"set_{key}" in names, key
            assert c["fmt"] in ("onoff", "db", "pct", "agc", "hz", "width", "offset", "text", "ptt", "strength", "meter")
    assert len(ids) == len(set(ids))


def test_entry_keys_and_targets():
    assert entry_key("get_level", "AF") == "level AF"
    assert entry_key("set_func", "NB") == "func NB"
    assert entry_key("get_freq", None) == "freq"
    assert entry_key("get_powerstat", None) == "powerstat"
    assert table_target("level SQL") == "rx" and table_target("level RFPOWER") == "common"
    assert table_target("freq") == "rx" and table_target("ptt") == "common"


def test_displayed_values():
    assert display("7074000.000000", "hz") == "7 074 000"
    assert display("0.42", "pct") == "42 %"
    assert display("0", "db") == "OFF" and display("12", "db") == "12 dB"
    assert display("2", "agc") == "FAST"
    assert display("-18", "strength") == "S6" and display("10", "strength") == "S9+10"
    assert display("120", "offset") == "+120 Hz" and display("0", "offset") == "OFF"
    assert display("1", "ptt") == "TX" and display(None, "onoff") == "—"
    assert display("2400", "width") == "2400 Hz"


# ---------------------------------------------------------------------- façade en direct

def test_single_receiver_panel_never_seen_is_not_off():
    tr, clock = tracer(receivers=1)
    rec(tr, clock, "f", ["get_freq:", "Frequency: 7074000", "RPRT 0"])
    rec(tr, clock, "m", ["Mode: PKTUSB", "Passband: 3000"])
    rec(tr, clock, "u NB", ["Func Status: 0"])
    rec(tr, clock, "l PREAMP", ["Level Value: 10"])
    rec(tr, clock, "L RFPOWER 0.25", [])
    rec(tr, clock, "t", ["PTT: 0"])
    p = tr.panel_view()
    assert set(p["columns"]) == {"main", "common"} and p["receivers"] == 1
    assert control(p, "main", "FREQ")["display"] == "7 074 000"
    assert (control(p, "main", "MODE")["display"], control(p, "main", "FIL")["display"]) == ("PKTUSB", "3000 Hz")
    assert control(p, "main", "NB")["state"] == "off"
    assert control(p, "main", "PREAMP")["state"] == "on"
    assert control(p, "main", "NR")["state"] == "never" and control(p, "main", "NR")["display"] == "—"
    assert control(p, "common", "RFPOWER")["display"] == "25 %"
    assert control(p, "common", "PTT")["display"] == "RX"
    assert control(p, "main", "FREQB")["state"] == "never"
    assert len(json.dumps(p)) < 20_000                       # tient dans un message du canal de données


def test_value_changed_on_the_rig_is_marked_and_a_station_command_is_not():
    tr, clock = tracer(receivers=1)
    rec(tr, clock, "l AF", ["Level Value: 0.400000"])
    rec(tr, clock, "L AF 0.5", [])                           # ordre de la station
    rec(tr, clock, "l AF", ["Level Value: 0.500000"])
    assert not control(tr.panel_view(), "main", "AF").get("local")
    rec(tr, clock, "l AF", ["Level Value: 0.200000"])        # bouton tourné sur le poste
    c = control(tr.panel_view(), "main", "AF")
    assert c["local"] and c["display"] == "20 %" and c["n"] == 4 and c["src"] == "read"
    rec(tr, clock, "l AF", ["Level Value: 0.200000"])
    assert control(tr.panel_view(), "main", "AF")["local"]   # reste la dernière origine du changement


def test_refused_and_failed_reads_keep_the_last_value():
    tr, clock = tracer(receivers=1)
    rec(tr, clock, "l TEMP_METER", [], rprt=-11)
    assert control(tr.panel_view(), "common", "TEMP")["state"] == "refused"
    rec(tr, clock, "u NB", ["Func Status: 1"])
    rec(tr, clock, "u NB", [], error="timeout")
    c = control(tr.panel_view(), "main", "NB")
    assert c["state"] == "on" and c["errors"] == 1 and c["n"] == 2


def test_two_receivers_ftdx101_columns_vfo_map_and_common_squelch():
    tr, clock = tracer(**ftdx101())
    rec(tr, clock, "f VFOA", ["Frequency: 7074000"])        # VFOA = MAIN sur ce poste (fiche)
    rec(tr, clock, "f VFOB", ["Frequency: 7160000"])        # VFOB = SUB
    assert tr.entries()[-1]["rx"] == "sub"
    rec(tr, clock, "u Sub NB", ["Func Status: 1"])
    rec(tr, clock, "u Main NB", ["Func Status: 0"])
    rec(tr, clock, "l SQL", ["Level Value: 0.35"])           # commun sur le FTDX101D (SQ, P1 fixé à 0)
    rec(tr, clock, "l NB", ["Level Value: 0.5"])             # niveau du NB commun (NL)
    rec(tr, clock, "u NR", ["Func Status: 1"])               # sans VFO, VFO actif inconnu : incertain
    rec(tr, clock, "w FT;", ["Reply: FT0;"])                 # trame brute commune
    rec(tr, clock, "w AG0128;", ["RPRT 0"])                  # trame brute du MAIN (P1 = 0)
    p = tr.panel_view()
    assert set(p["columns"]) == {"main", "common", "sub"}
    assert control(p, "main", "FREQ")["display"] == "7 074 000"
    assert control(p, "sub", "FREQ")["display"] == "7 160 000" and control(p, "sub", "FREQ")["via"] == "vfo"
    assert (control(p, "main", "NB")["state"], control(p, "sub", "NB")["state"]) == ("off", "on")
    assert control(p, "main", "SQL") is None and control(p, "common", "SQL")["display"] == "35 %"
    assert control(p, "common", "NBL")["display"] == "50 %" and control(p, "main", "NBL") is None
    assert control(p, "main", "NR")["state"] == "uncertain" and control(p, "sub", "NR")["state"] == "uncertain"
    raw = {c["id"]: c for g in p["columns"]["common"] if g["id"] == "raw" for c in g["controls"]}
    assert raw["cat FT"]["display"] == "0"
    raw_main = {c["id"]: c for g in p["columns"]["main"] if g["id"] == "raw" for c in g["controls"]}
    assert raw_main["cat AG"]["display"] == "0128"


def test_active_vfo_read_attributes_and_vfo_b_frequency():
    tr, clock = tracer(**ftdx101())
    rec(tr, clock, "v", ["VFO: VFOB"])
    rec(tr, clock, "l AF", ["Level Value: 0.3"])             # VFO actif lu récemment : SUB
    assert tr.entries()[-1]["rx"] == "sub"
    assert control(tr.panel_view(), "sub", "AF")["via"] == "active"
    tr1, clock1 = tracer(receivers=1)
    rec(tr1, clock1, "v", ["VFO: VFOB"])
    rec(tr1, clock1, "f", ["Frequency: 14074000"])           # VFO B actif : la fréquence lue est celle du VFO B
    p = tr1.panel_view()
    assert control(p, "main", "FREQB")["display"] == "14 074 000" and control(p, "main", "FREQ")["state"] == "never"


def test_unknown_commands_and_frames_are_listed_apart():
    tr, clock = tracer(receivers=1)
    rec(tr, clock, "l FOO", ["Level Value: 3"])
    rec(tr, clock, "w ZZ1;", ["Reply: ZZ1;"])
    rec(tr, clock, "\\get_foo", ["RPRT -4"], rprt=-4)
    ids = [u["id"] for u in tr.panel_view()["unknown"]]
    assert set(ids) == {"l FOO", "cat ZZ", "\\get_foo"}


# ---------------------------------------------------------------------- trace figée et curseur de temps

def test_frozen_trace_keeps_the_panel_known_before_the_window_and_the_cursor_moves(tmp_path):
    tr, clock = tracer(receivers=1, trace_dir=tmp_path, pre_s=5, post_s=2)
    rec(tr, clock, "u NB", ["Func Status: 1"])               # bien avant la fenêtre
    rec(tr, clock, "l AF", ["Level Value: 0.4"])
    clock.now += 20
    rec(tr, clock, "f", ["Frequency: 7074000"])
    first = rec(tr, clock, "l AF", ["Level Value: 0.6"])["seq"]   # changé sur le poste, dans la fenêtre
    rec(tr, clock, "T 0", [], rprt=-5)                       # déclencheur
    clock.now += 3
    rec(tr, clock, "t", ["PTT: 0"])
    name = tr.files()[0]["name"]
    head = json.loads((tmp_path / name).read_text(encoding="utf-8").splitlines()[0])
    assert head["panel_initial"]["slots"]["NB|main"]["value"] == "1"
    whole = tr.file_panel(name)
    assert control(whole["panel"], "main", "NB")["state"] == "on"          # connu AVANT la fenêtre
    assert control(whole["panel"], "main", "AF")["local"]
    assert whole["range"]["initial"] and whole["range"]["trigger_seq"] == first + 1
    assert any(m["bad"] for m in whole["marks"])
    before = tr.file_panel(name, first - 1)
    assert control(before["panel"], "main", "AF")["display"] == "40 %" and before["upto"] == first - 1
    with pytest.raises(ValueError):
        tr.file_panel("../x")


def test_old_frozen_trace_without_initial_state_still_opens():
    lines = [json.dumps({"format": "openremotetrx-cattrace", "receivers": 1, "trigger_seq": 2}),
             json.dumps({"seq": 1, "t": 1.0, "cmd": "u NB", "reply": ["Func Status: 1"], "rprt": 0, "rx": "main"}),
             "pas du json"]
    data = from_trace(lines)
    assert not data["range"]["initial"] and control(data["panel"], "main", "NB")["state"] == "on"


def test_panel_failure_never_reaches_the_capture():
    tr, clock = tracer(receivers=1)

    class Broken(Panel):
        def feed(self, entry):
            raise RuntimeError("panne")
    tr.panel = Broken()
    entry = rec(tr, clock, "f", ["Frequency: 7074000"])
    assert entry["cmd"] == "f" and tr.internal_errors == 1


# ---------------------------------------------------------------------- commande « cattrace panel »

def test_protocol_and_session_panel_action(tmp_path):
    from types import SimpleNamespace
    from trxstation.gateway.api.protocol import ProtocolError, parse_command
    from trxstation.gateway.api.session import ControlSession
    tr, clock = tracer(receivers=1, trace_dir=tmp_path)
    rec(tr, clock, "u NB", ["Func Status: 1"])
    results = []
    s = SimpleNamespace(cattrace=tr, listener=False, client_id="PC", lang="fr",
                        ctrl=SimpleNamespace(config=SimpleNamespace(clients=[SimpleNamespace(id="PC", admin=True)])),
                        _result=lambda cid, ok, **kw: results.append((ok, kw)))
    s._cattrace_admin = lambda: ControlSession._cattrace_admin(s)
    asyncio.run(ControlSession._cattrace(s, parse_command('{"cmd": "cattrace", "id": 1, "action": "panel"}')))
    assert results[0][0] and control(results[0][1]["data"]["panel"], "main", "NB")["state"] == "on"
    results.clear()
    cmd = parse_command('{"cmd": "cattrace", "id": 2, "action": "panel", "args": {"name": "trace-20261205-143209-rprt.jsonl", "upto": 3}}')
    asyncio.run(ControlSession._cattrace(s, cmd))
    assert results[0] == (False, {"reason": "cattrace_file", "detail": "trace absente"})
    for bad in ('{"upto": 3}', '{"name": 3}', '{"name": "x", "upto": -1}', '{"since": 1}'):
        with pytest.raises(ProtocolError):
            parse_command('{"cmd": "cattrace", "id": 3, "action": "panel", "args": ' + bad + '}')
