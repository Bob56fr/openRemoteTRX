# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Traceur CAT, lot T1 (docs/trace-cat-cahier-des-charges.md) : décodage, récepteurs, anomalies, traces figées, et
surtout : la capture ne change JAMAIS le comportement du client rigctld (modèle factice, jamais un vrai poste)."""
import asyncio
import json
import tomllib
from pathlib import Path

import pytest

from trxstation.cattrace import CatTracer, origin
from trxstation.cattrace.decode import (TABLES, decode_cat_ascii, decode_civ, decode_command, reply_values,
                                        table)
from trxstation.devtools.fake_rigctld import FakeRigctld
from trxstation.gateway.cat import CatConnectionError, CatProtocolError, RigctldClient, RigError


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


def run(coro_fn):
    async def wrapper():
        fake = FakeRigctld()
        await fake.start()
        try:
            await asyncio.wait_for(coro_fn(fake), 10)
        finally:
            await fake.stop()
    asyncio.run(wrapper())


# ---------------------------------------------------------------------- tables

def test_tables_are_complete_and_consistent():
    rig = table("rigctld")
    for key, spec in rig["commands"].items():
        assert spec["op"] in ("read", "write", "raw", "meta"), key
        assert spec["target"] in ("rx", "common", "arg", "cat"), key
        assert spec["fr"] and spec["en"], key
    for kind in ("levels", "funcs"):
        for key, spec in rig[kind].items():
            assert spec["target"] in ("rx", "common") and spec["fr"] and spec["en"], key
    yaesu = table("yaesu_newcat")["codes"]
    assert len(yaesu) == 101                     # les 101 commandes de la notice CAT du FTDX101D (1904-A)
    for key, spec in yaesu.items():
        assert len(key) == 2 and key.isupper(), key
        assert spec["rx"] in ("p1", "main", "sub", "common", "combined", "both"), key
    for key, spec in table("icom_civ")["codes"].items():
        assert spec["rx"] in ("common", "select"), key


def test_every_command_the_client_sends_is_in_the_table():
    """Toute commande du client rigctld est connue du traceur (sinon elle serait affichée « inconnue »)."""
    src = (Path(__file__).parents[1] / "trxstation/gateway/cat/client.py").read_text(encoding="utf-8")
    import re
    heads = set()
    for raw in re.findall(r'_command\(f?"([^"]*)"', src):
        head = raw.split()[0] if raw.split() else raw
        if head.startswith("{"):
            continue                                 # « {letter} {hz} » : J / Z, vérifiés ci-dessous
        heads.add(head.replace("\\\\", "\\"))
    heads |= {"J", "Z", "j", "z", "w", "W"}
    missing = heads - set(table("rigctld")["commands"])
    assert not missing, missing
    from trxstation.gateway.cat.client import WRITABLE_FUNCS, WRITABLE_LEVELS
    from trxstation.gateway.cat.link import EXTRA_FUNCTIONS, EXTRA_LEVELS, POWER_METER, TX_METERS
    levels = set(WRITABLE_LEVELS) | set(EXTRA_LEVELS) | set(TX_METERS) | {POWER_METER, "STRENGTH"}
    assert levels <= set(table("rigctld")["levels"]), levels - set(table("rigctld")["levels"])
    funcs = set(WRITABLE_FUNCS) | set(EXTRA_FUNCTIONS)
    assert funcs <= set(table("rigctld")["funcs"]), funcs - set(table("rigctld")["funcs"])


def test_tables_are_shipped_with_the_package():
    data = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    assert "tables/*.toml" in data["tool"]["setuptools"]["package-data"]["trxstation.cattrace"]
    assert sorted(p.name for p in TABLES.glob("*.toml")) == ["icom_civ.toml", "panel.toml", "rigctld.toml",
                                                         "yaesu_newcat.toml"]


# ---------------------------------------------------------------------- décodage

def test_decode_rigctld_commands_levels_and_vfo_tokens():
    d = decode_command("l STRENGTH")
    assert (d["name"], d["op"], d["target"], d["arg"], d["known"]) == ("get_level", "read", "rx", "STRENGTH", True)
    assert "S-mètre" in d["fr"]
    d = decode_command("L Sub AF 0.5")                     # mode VFO de rigctld : le VFO vient d'abord
    assert (d["vfo"], d["arg"], d["target"]) == ("Sub", "AF", "rx")
    assert decode_command("L RFPOWER 0.250")["target"] == "common"
    assert decode_command("\\get_powerstat")["name"] == "get_powerstat"
    assert decode_command("l MYSTERY")["known"] is False
    assert decode_command("Q")["known"] is False


def test_decode_yaesu_cat_with_main_and_sub():
    frames = decode_cat_ascii("NB01;")
    assert (frames[0]["code"], frames[0]["rx"], frames[0]["name"]) == ("NB", "main", "NOISE BLANKER")
    assert decode_cat_ascii("MD1C;")[0]["rx"] == "sub"
    assert decode_cat_ascii("FB007074000;")[0]["rx"] == "sub"
    assert decode_cat_ascii("SQ0050;")[0]["rx"] == "common"       # squelch commun sur le FTDX101D
    assert decode_cat_ascii("BY10;")[0]["rx"] == "both"
    assert decode_cat_ascii("FA014250000;BY10;")[1]["code"] == "BY"
    assert decode_cat_ascii("ZZ1;")[0]["known"] is False
    assert decode_cat_ascii("?;")[-1]["code"] == "?"


def test_decode_civ_frames():
    text = "\\0xFE\\0xFE\\0x94\\0xE0\\0x1A\\0x05\\0x01\\0x71\\0xFD"
    f = decode_civ(text)[0]
    assert (f["to"], f["frm"], f["cmd"], f["sub"], f["data"], f["name"]) == ("94", "E0", "1A", "05", "01 71", "MENU SETTING")
    ng = decode_civ("\\0xFE\\0xFE\\0xE0\\0x94\\0xFA\\0xFD")[0]
    assert ng["name"] == "NG"
    assert decode_civ("\\0xFE\\0xFE\\0xE0\\0x94\\0x25\\0x01\\0x00\\0xFD")[0]["rx"] == "unselected"
    assert decode_civ("\\0xFE\\0xFE\\0xE0\\0x94\\0x5B\\0xFD")[0]["known"] is False


def test_reply_values_with_and_without_labels():
    assert reply_values(["get_freq:", "Frequency: 7074000", "RPRT 0"]) == {"Frequency": "7074000"}
    assert reply_values(["7074000", "RPRT 0"]) == {"#1": "7074000"}


# ---------------------------------------------------------------------- récepteurs

def test_single_receiver_everything_is_main_or_common():
    tr, clock = tracer(receivers=1)
    assert rec(tr, clock, "l NB", ["Level Value: 5"])["rx"] == "main"
    assert rec(tr, clock, "L RFPOWER 0.250", [])["rx"] == "common"
    assert rec(tr, clock, "w MD1;", ["Reply: MD1C;"])["rx"] == "main"


def test_two_receivers_attribution_never_guesses_main():
    tr, clock = tracer(receivers=2)
    assert rec(tr, clock, "u NB", ["Func Status: 1"])["rx"] == "?"          # aucun VFO connu : incertain
    assert rec(tr, clock, "u Sub NB", ["Func Status: 1"])["rx"] == "sub"     # jeton de VFO
    assert rec(tr, clock, "w NB1;", ["Reply: NB11;"])["rx"] == "sub"        # paramètre P1 de la commande CAT
    rec(tr, clock, "v", ["VFO: Main"])
    assert rec(tr, clock, "l AF", ["Level Value: 0.4"])["rx"] == "main"      # VFO actif lu récemment
    clock.now += 11
    assert rec(tr, clock, "l AF", ["Level Value: 0.4"])["rx"] == "?"         # lecture du VFO trop ancienne
    rec(tr, clock, "v", ["VFO: VFOB"])
    assert rec(tr, clock, "l AF", ["Level Value: 0.4"])["rx"] == "?"         # VFOA / VFOB : sans fiche, inconnu
    assert rec(tr, clock, "L RFPOWER 0.5", [])["rx"] == "common"


# ---------------------------------------------------------------------- anomalies

def test_refusals_errors_and_slow_replies():
    tr, clock = tracer()
    assert rec(tr, clock, "l TEMP_METER", [], rprt=-11)["state"] == "refused"
    e = rec(tr, clock, "T 0", [], rprt=-5)
    assert (e["state"], e["anomalies"], e["origin"]) == ("error", ["rprt"], "ptt")
    assert rec(tr, clock, "f", [], rprt=None, error="timeout")["anomalies"] == ["timeout"]
    assert rec(tr, clock, "u COMP", ["Func Status: 0"], ms=2500)["state"] == "slow"
    assert rec(tr, clock, "l MYSTERY", ["Level Value: 1"])["state"] == "unknown"


def test_frequency_jump_by_a_power_of_ten_is_an_anomaly():
    tr, clock = tracer()
    rec(tr, clock, "f", ["Frequency: 7074000"])
    e = rec(tr, clock, "f", ["Frequency: 70740"])
    assert e["anomalies"] == ["freq_jump"] and e["expected"] == 7074000
    assert rec(tr, clock, "f", ["Frequency: 7074000"])["anomalies"] == ["freq_jump"]   # retour : aussi suspect
    assert rec(tr, clock, "f", ["Frequency: 14074000"])["anomalies"] == []            # changement de bande normal
    rec(tr, clock, "F 1407400", [])                                                    # commandé : pas une anomalie
    assert rec(tr, clock, "f", ["Frequency: 1407400"])["anomalies"] == []


def test_ptt_read_back_different_from_the_command():
    tr, clock = tracer()
    rec(tr, clock, "T 0", [])
    e = rec(tr, clock, "t", ["PTT: 1"])
    assert e["anomalies"] == ["ptt_mismatch"] and e["expected"] == 0
    rec(tr, clock, "T 1", [])
    assert rec(tr, clock, "t", ["PTT: 1"])["anomalies"] == []
    rec(tr, clock, "T 0", [])
    clock.now += 3
    assert rec(tr, clock, "t", ["PTT: 1"])["anomalies"] == []      # trop tard : l'opérateur a pu émettre lui-même


def test_cat_reply_with_another_code_is_an_anomaly():
    tr, clock = tracer()
    assert rec(tr, clock, "w FT;", ["Reply: FA014250000;"])["anomalies"] == ["reply_mismatch"]
    assert rec(tr, clock, "w FT;", ["Reply: FT0;"])["anomalies"] == []
    e = rec(tr, clock, "w ZZ;", ["Reply: ?;"])                      # code inconnu, refusé par le poste
    assert e["anomalies"] == ["unknown_cmd", "reply_mismatch"]


def test_protocol_mark_and_origin():
    tr, clock = tracer()
    rec(tr, clock, "l STRENGTH", ["RPRT 0"])
    tr.mark_protocol("l STRENGTH")
    assert tr.entries()[-1]["anomalies"] == ["protocol"]
    with origin("scan"):
        assert rec(tr, clock, "F 7074000", [])["origin"] == "scan"
    assert rec(tr, clock, "f", ["Frequency: 7074000"])["origin"] == "commande"


# ---------------------------------------------------------------------- vue

def test_view_collapses_unchanged_reads_and_filters():
    tr, clock = tracer()
    for _ in range(50):
        rec(tr, clock, "f", ["Frequency: 7074000"])
    rec(tr, clock, "f", ["Frequency: 7075000"])
    rec(tr, clock, "T 0", [], rprt=-5)
    view = tr.view()
    assert [v.get("repeat", 1) for v in view] == [50, 1, 1]
    assert len(tr.view(collapse=False)) == 52
    assert [v["cmd"] for v in tr.view(show="errors")] == ["T 0"]
    assert [v["cmd"] for v in tr.view(show="ptt")] == ["T 0"]
    assert len(tr.view(show="anomalies")) == 3                   # premier relevé, changement, erreur
    assert tr.summary()["errors"] == 1


def test_buffer_is_bounded():
    tr, clock = tracer(capacity=100)
    for i in range(500):
        rec(tr, clock, "f", [f"Frequency: {7000000 + i}"])
    assert len(tr.entries()) == 100 and tr.entries()[-1]["seq"] == 500


# ---------------------------------------------------------------------- traces figées

def test_trigger_freezes_window_once_per_cooldown_and_prunes(tmp_path):
    tr, clock = tracer(trace_dir=tmp_path, pre_s=5, post_s=2, cooldown_s=60, max_files=2, model=1040, version="0.363.0")
    rec(tr, clock, "f", ["Frequency: 7074000"])          # trop ancien : hors fenêtre
    clock.now += 10
    rec(tr, clock, "f", ["Frequency: 7074000"])
    rec(tr, clock, "T 0", [], rprt=-5)                   # déclencheur
    rec(tr, clock, "T 0", [], rprt=-5)                   # même rafale : pas de seconde trace
    clock.now += 3
    rec(tr, clock, "t", ["PTT: 0"])                      # hors fenêtre « après » : termine la trace
    files = sorted(tmp_path.glob("trace-*.jsonl"))
    assert len(files) == 1 and files[0].name.endswith("-rprt.jsonl")
    lines = files[0].read_text(encoding="utf-8").splitlines()
    head = json.loads(lines[0])
    assert (head["format"], head["reason"], head["model"], head["station"], head["entries"]) == \
        ("openremotetrx-cattrace", "rprt", 1040, "0.363.0", 3)
    assert [json.loads(x)["cmd"] for x in lines[1:]] == ["f", "T 0", "T 0"]
    assert "mono" not in json.loads(lines[1])
    for _ in range(3):                                   # trois autres traces : seules les 2 dernières restent
        clock.now += 61
        assert tr.freeze("Figer maintenant!")
        clock.now += 3
        tr.flush()
    files = sorted(tmp_path.glob("trace-*.jsonl"))
    assert len(files) == 2 and all("figer_maintenant_" in f.name for f in files)


def test_freeze_without_trace_dir_or_too_soon_does_nothing(tmp_path):
    tr, _ = tracer()
    assert tr.freeze() is False
    tr, clock = tracer(trace_dir=tmp_path, cooldown_s=60)
    assert tr.freeze() is True and tr.freeze() is False


def test_tracer_failure_never_reaches_the_command():
    tr, clock = tracer()
    tr._record = None                                    # n'importe quelle erreur interne
    tr.record("f", clock.now, [], 0, None)
    tr.mark_protocol("f")
    assert tr.internal_errors == 1


# ---------------------------------------------------------------------- client rigctld réel (faux rigctld)

def test_client_records_every_exchange_and_behaves_the_same():
    async def scenario(fake):
        c = RigctldClient("127.0.0.1", fake.port, timeout=0.3)
        c.tracer, clock = CatTracer(), None
        await c.connect()
        assert await c.get_frequency() == 14_200_000
        fake.errors["l"] = -11
        with pytest.raises(RigError):
            await c.get_strength()
        del fake.errors["l"]
        fake.broken_strength = True
        with pytest.raises(CatProtocolError):
            await c.get_strength()
        fake.delay_s = 1.0
        with pytest.raises(CatConnectionError):
            await c.get_frequency()
        assert not c.connected
        entries = c.tracer.entries()
        assert [e["cmd"] for e in entries] == ["f", "l STRENGTH", "l STRENGTH", "f"]
        assert entries[0]["reply"][-1] == "RPRT 0" and entries[0]["rprt"] == 0
        assert entries[1]["state"] == "refused"
        assert entries[2]["anomalies"] == ["protocol"]
        assert entries[3]["anomalies"] == ["timeout"]
    run(scenario)


def test_client_with_a_broken_tracer_still_works():
    async def scenario(fake):
        class Broken:
            def record(self, *a):
                raise RuntimeError("panne du traceur")
        c = RigctldClient("127.0.0.1", fake.port)
        c.tracer = CatTracer()
        c.tracer._record = Broken().record               # record() avale l'erreur
        await c.connect()
        assert await c.get_frequency() == 14_200_000
        assert c.tracer.internal_errors == 1
        await c.close()
    run(scenario)


def test_dropped_connection_is_recorded_as_link():
    async def scenario(fake):
        c = RigctldClient("127.0.0.1", fake.port)
        c.tracer = CatTracer()
        await c.connect()
        fake.drop_connections()
        await asyncio.sleep(0.05)
        with pytest.raises(CatConnectionError):
            await c.get_frequency()
        assert c.tracer.entries()[-1]["anomalies"] == ["link"]
    run(scenario)


def test_tracer_never_sends_anything():
    """Lecture seule : le traceur n'a aucun moyen de parler à rigctld (ni client, ni socket)."""
    src = "\n".join(p.read_text(encoding="utf-8")
                    for p in (Path(__file__).parents[1] / "trxstation/cattrace").glob("*.py"))
    for forbidden in ("._command(", "open_connection", "socket", "write_ptt", "RigctldClient", "send_raw"):
        assert forbidden not in src, forbidden


# ---------------------------------------------------------------------- lot T2 : réglages, déclencheurs, fichiers

def test_configuration_section_and_its_checks():
    from trxstation import config
    cfg = config.from_dict({"rig": {"model": 1}})
    assert cfg.cattrace.enabled is True and cfg.cattrace.triggers == config.CATTRACE_DEFAULT_TRIGGERS
    assert set(config.CATTRACE_DEFAULT_TRIGGERS) <= set(config.CATTRACE_TRIGGERS)
    with pytest.raises(config.ConfigError) as exc:
        config.from_dict({"rig": {"model": 1}, "cattrace": {"triggers": ["rprt", "rprt"], "post_s": 500,
                                                           "commands": ["T 1\nT 1"], "ort_codes": ["2005"]}})
    text = " ".join(exc.value.args[0]) if isinstance(exc.value.args[0], list) else str(exc.value)
    for name in ("triggers", "post_s", "commands", "ort_codes"):
        assert name in text, name
    text = config.render_toml(cfg)
    assert "[cattrace]" in text and "max_file_kb = 2048" in text
    import tomllib
    again = config.from_dict(tomllib.loads(text))
    assert again.cattrace == cfg.cattrace


def test_every_trigger_the_tracer_can_raise_is_a_known_setting():
    from trxstation import config
    from trxstation.cattrace import tracer as module
    assert module.TRIGGERS <= set(config.CATTRACE_TRIGGERS)


def test_events_freq_change_ptt_change_and_watched_commands(tmp_path):
    tr, clock = tracer(trace_dir=tmp_path, triggers={"freq_change"}, commands=["L RFPOWER"], cooldown_s=10, post_s=1)
    rec(tr, clock, "f", ["Frequency: 7074000"])
    e = rec(tr, clock, "f", ["Frequency: 7075000"])          # bouton du poste
    assert e["events"] == ["freq_change"] and e["anomalies"] == []
    assert tr._pending["reason"] == "freq_change"
    rec(tr, clock, "t", ["PTT: 0"])
    assert rec(tr, clock, "t", ["PTT: 1"])["events"] == ["ptt_change"]   # émission locale : changement d'état
    clock.now += 11
    tr.flush()
    assert rec(tr, clock, "L RFPOWER 0.250", [])["events"] == ["command"]
    assert tr._pending["reason"] == "command"


def test_safety_cut_and_chosen_ort_codes_freeze_but_normal_releases_do_not(tmp_path):
    from types import SimpleNamespace
    tr, clock = tracer(trace_dir=tmp_path, ort_codes={"ORT-2005"})
    tr.on_event(SimpleNamespace(code="ORT-5031", contexte={"raison": "toggle"}))
    rec(tr, clock, "t", ["PTT: 0"])
    assert tr._pending is None                                # relâchement ordinaire
    tr.on_event(SimpleNamespace(code="ORT-5031", contexte={"raison": "heartbeat_lost"}))
    rec(tr, clock, "t", ["PTT: 0"])
    assert tr._pending["reason"] == "safety_cut"
    tr2, clock2 = tracer(trace_dir=tmp_path, ort_codes={"ORT-2005"})
    tr2.on_event(SimpleNamespace(code="ORT-2005", contexte={}))
    rec(tr2, clock2, "f", ["Frequency: 7074000"])
    assert tr2._pending["reason"] == "ort_2005"
    tr2.on_event(None)                                        # jamais d'exception vers l'émetteur


def test_frozen_file_size_limit_files_list_and_pages(tmp_path):
    tr, clock = tracer(trace_dir=tmp_path, max_file_kb=64, pre_s=100, post_s=1)
    for i in range(600):
        rec(tr, clock, "l STRENGTH", [f"Level Value: {i % 50}", "x" * 150])
    assert tr.freeze("manual")
    clock.now += 2
    tr.flush()
    files = tr.files()
    assert len(files) == 1 and files[0]["size"] <= 64 * 1024 + 2048
    page = tr.read_file(files[0]["name"])
    head = json.loads(page["lines"][0])
    assert head["dropped"] > 0 and head["entries"] + head["dropped"] == 600
    assert page["total"] == head["entries"] + 1 and len(page["lines"]) <= 400
    second = tr.read_file(files[0]["name"], offset=400)
    assert second["offset"] == 400 and second["lines"] ==         (tmp_path / files[0]["name"]).read_text(encoding="utf-8").splitlines()[400:800]
    for bad in ("../station.toml", "trace-1.jsonl", "trace-20261205-143209-rprt.jsonl"):
        with pytest.raises(ValueError):
            tr.read_file(bad)


def test_view_since_and_roles_in_the_client_language():
    tr, clock = tracer()
    rec(tr, clock, "l STRENGTH", ["Level Value: -54"])
    rec(tr, clock, "w FT;", ["Reply: FT0;"])
    assert [e["seq"] for e in tr.view(since=1, collapse=False)] == [2]
    de = tr.view(lang="de", collapse=False)
    assert de[0]["role"] == "Pegel lesen: S-Meter" and "mono" not in de[0]
    assert de[1]["cat"]["frames"][0]["role"].startswith("Sendeseite") and "fr" not in de[1]["cat"]["frames"][0]
    assert tr.view(lang="xx", collapse=False)[0]["role"].startswith("Read level")
    assert "fr" in tr.entries()[1]["cat"]["frames"][0]       # le tampon garde toutes les langues
    pt = tr.view(lang="pt", collapse=False)                  # portugais du Brésil (étape 580)
    assert pt[0]["role"] and pt[0]["role"] != tr.view(lang="en", collapse=False)[0]["role"]


def test_every_role_of_the_tables_exists_in_every_language():
    """Étape 580 : un rôle de commande sans traduction ferait planter le décodage (spec[lang])."""
    from trxstation.cattrace.decode import LANGS
    assert LANGS == ("fr", "en", "de", "es", "pt")
    for name in ("rigctld", "icom_civ", "yaesu_newcat"):
        data = tomllib.loads((TABLES / f"{name}.toml").read_text(encoding="utf-8"))
        specs = list(data.get("commands", {}).values()) + list(data.get("codes", {}).values())
        for section in ("levels", "funcs", "parms"):
            specs += [v for v in data.get(section, {}).values() if isinstance(v, dict)]
        assert specs, name
        for spec in specs:
            if "fr" in spec:
                assert all(isinstance(spec.get(lang), str) and spec[lang] for lang in LANGS), (name, spec.get("name"))


def test_session_serves_administrators_only_and_never_a_listener():
    from types import SimpleNamespace
    from trxstation.gateway.api.protocol import parse_command
    from trxstation.gateway.api.session import ControlSession
    tr, clock = tracer()
    rec(tr, clock, "f", ["Frequency: 7074000"])
    results = []

    def session(client_id, admin, listener=False):
        s = SimpleNamespace(cattrace=tr, listener=listener, client_id=client_id, lang="en",
                            ctrl=SimpleNamespace(config=SimpleNamespace(clients=[SimpleNamespace(id="PC", admin=True),
                                                                               SimpleNamespace(id="bob", admin=False)])),
                            _result=lambda cid, ok, **kw: results.append((ok, kw)))
        s._cattrace_admin = lambda: ControlSession._cattrace_admin(s)
        return s

    for who, listener, ok in (("PC", False, True), ("bob", False, False), ("PC", True, False)):
        results.clear()
        cmd = parse_command(json.dumps({"cmd": "cattrace", "id": 1, "action": "view", "args": {"limit": 5}}))
        asyncio.run(ControlSession._cattrace(session(who, None, listener), cmd))
        assert results[0][0] is ok, who
        if ok:
            assert results[0][1]["data"]["entries"][0]["role"] == "Read frequency"
        else:
            assert results[0][1]["reason"] == "cattrace_unavailable"
    results.clear()
    cmd = parse_command(json.dumps({"cmd": "cattrace", "id": 2, "action": "file", "args": {"name": "../x"}}))
    asyncio.run(ControlSession._cattrace(session("PC", True), cmd))
    assert results[0] == (False, {"reason": "cattrace_file", "detail": "nom de trace refusé"})


def test_troubleshooting_report_contains_the_latest_frozen_traces(tmp_path, monkeypatch):
    import zipfile
    from trxstation import crashguard, report
    traces = tmp_path / "etat" / "traces"
    traces.mkdir(parents=True)
    names = [f"trace-202612{d:02d}-101010-rprt.jsonl" for d in range(1, 8)]
    for n in names:
        (traces / n).write_text('{"format": "openremotetrx-cattrace"}\n', encoding="utf-8")
    (traces / "autre.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(crashguard, "crash_dirs", lambda: [])
    monkeypatch.setattr(report, "_state_dir", lambda sysm, path: tmp_path / "etat")
    path = report.make_report(tmp_path, config_path=tmp_path / "absent.toml")
    with zipfile.ZipFile(path) as z:
        got = sorted(n for n in z.namelist() if n.startswith("traces-cat/"))
    assert got == [f"traces-cat/{n}" for n in names[-report.MAX_CAT_TRACES:]]
