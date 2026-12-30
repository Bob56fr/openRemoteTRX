# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Traceur CAT, couche B (lot T4) : journal de rigctld en mode diagnostic, décodage des octets, rattachement aux
échanges de la couche A, marques ≈ et ⇄, demande du mode et relance par le superviseur.

Les journaux de tests/data/cattrace/ viennent d'un VRAI rigctld (Hamlib 5.0.0, « -vvvvv -Z », relevés le 2026-12-07)
branché sur un faux poste (pseudo-terminal) : le format est celui de Hamlib, les réponses du poste sont simulées."""
from __future__ import annotations

import asyncio
import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from trxstation.cattrace import CatTracer, diag
from trxstation.cattrace.decode import civ_value, decode_hex
from trxstation.cattrace.hamlog import HamlogParser, keep, timestamp
from trxstation.cattrace.layerb import LayerBReader
from trxstation.cattrace.panel import Panel, from_trace
from trxstation.gateway.api.protocol import ProtocolError, parse_command

DATA = Path(__file__).parent / "data" / "cattrace"
LOGS = {"ic7300": "rigctld5-ic7300.log", "ftdx101d": "rigctld5-ftdx101d.log", "ic7100": "rigctld5-ic7100-vfo.log"}


def lines_of(name: str) -> list[str]:
    return (DATA / LOGS[name]).read_text(encoding="utf-8").splitlines()


def parse(lines: list[str]) -> list[dict]:
    p = HamlogParser()
    out = []
    for line in lines:
        out += p.feed(line)
    return out + p.flush()


# ------------------------------------------------------------------ journal de rigctld

def test_timestamp_of_hamlib_lines():
    utc = datetime(2026, 12, 7, 15, 58, 26, 432723, tzinfo=timezone.utc).timestamp()
    assert timestamp("2026-12-07T15:58:26.432723-0000") == pytest.approx(utc)
    assert timestamp("2026-12-07T16:58:26.432723+0100") == pytest.approx(utc)
    assert timestamp("hier") is None


def test_every_timestamped_frame_of_the_real_logs_is_read_once():
    for name in LOGS:
        lines = lines_of(name)
        headers = [l for l in lines if re.match(r"^\d{4}-\S+: \w+\(\): (TX|RX) \d+", l)]
        p = HamlogParser()
        blocks = [b for line in lines for b in p.feed(line)] + p.flush()
        assert p.frames == len(headers), name                 # les copies sans heure d'un message d'erreur : ignorées
        assert sum(len(b["frames"]) for b in blocks) == len(headers), name


def test_commands_of_a_client_and_frames_of_hamlib_itself():
    blocks = parse(lines_of("ftdx101d"))
    client = [(b["func"], b["rprt"]) for b in blocks if b["source"] == "client"]
    assert client == [("get_freq", 0), ("get_mode", 0), ("get_level", 0), ("get_func", 0), ("set_level", 0),
                      ("get_level", 0), ("set_freq", 0), ("send_cmd", 0)]
    own = [b for b in blocks if b["source"] == "hamlib"]
    assert own and all(b["func"] is None for b in own)        # ouverture du poste, interrogation périodique
    set_freq = next(b for b in blocks if b["func"] == "set_freq")
    sent = [bytes(int(h, 16) for h in f["hex"].split()).decode() for f in set_freq["frames"] if f["dir"] == "tx"]
    assert sent == ["IF;", "FA;", "FA014075000;", "FA;"]          # ce que Hamlib fait VRAIMENT pour « F 14075000 »
    info = next(f for f in set_freq["frames"] if f["dir"] == "rx")
    assert len(info["hex"].split()) == 28                       # vidage sur deux lignes (« 0000 », « 0010 »)


def test_filter_keeps_exactly_what_the_parser_needs():
    raw = lines_of("ic7300")
    noise = [l for l in raw if not keep(l)]
    assert noise and all("cache miss" in l or "rig error" in l or not re.match(r"^\d{4}-", l) for l in noise)
    assert parse([l for l in raw if keep(l)]) == parse(raw)
    assert keep("2026-12-07T15:58:26.431581-0000: rigctl_parse: cmd=+(2b) handle=5") is False
    assert keep("2026-12-07T15:58:26.431564-0000: rigctl_parse: called, interactive=1") is True


def test_unfinished_dump_and_unknown_lines_never_break_the_parser():
    p = HamlogParser()
    assert p.feed("2026-12-07T15:58:26.000000-0000: rigctl_parse: called, interactive=1") == []
    assert p.feed("2026-12-07T15:58:26.000100-0000: rigctl_parse.c(1):rigctl_get_freq entered") == []
    assert p.feed("2026-12-07T15:58:26.000200-0000: write_block(): TX 6 bytes") == []
    assert p.feed("2026-12-07T15:58:26.000300-0000: 0000    fe fe 94 e0") == []    # vidage incomplet
    assert p.feed("n'importe quoi") == []
    done = p.feed("2026-12-07T15:58:26.000400-0000: rigctl_parse: return#3 RPRT -5")
    assert done[0]["func"] == "get_freq" and done[0]["rprt"] == -5 and done[0]["frames"][0]["hex"] == "fe fe 94 e0"


# ------------------------------------------------------------------ décodage des octets

def test_civ_frames_are_named_and_their_values_read():
    proto, f = decode_hex("fe fe e0 94 03 00 40 07 07 00 fd")
    assert proto == "icom_civ" and f[0]["name"] == "READ FREQUENCY" and f[0]["value"] == "7074000 Hz"
    assert decode_hex("fe fe e0 94 15 02 01 20 fd")[1][0]["value"] == "120"
    assert decode_hex("fe fe e0 94 16 22 01 fd")[1][0]["value"] == "ON"
    assert decode_hex("fe fe e0 94 1c 00 01 fd")[1][0]["value"] == "TX"
    assert decode_hex("fe fe e0 94 04 01 02 fd")[1][0]["value"] == "USB FIL2"
    sel = decode_hex("fe fe e0 94 25 01 00 50 07 07 00 fd")[1][0]
    assert (sel["rx"], sel["value"]) == ("unselected", "7075000 Hz")
    assert decode_hex("fe fe 94 e0 07 00 fd")[1][0]["vfo_switch"] is True
    assert "vfo_switch" not in decode_hex("fe fe 94 e0 07 d2 fd")[1][0]       # lecture du récepteur actif
    assert civ_value("offset", [0x50, 0x01, 0x01]) == "-150 Hz"
    assert decode_hex("fe fe 94 e0 5b fd")[1][0]["known"] is False


def test_yaesu_ascii_and_unknown_bytes():
    proto, f = decode_hex("46 41 3b")
    assert proto == "yaesu_newcat" and f[0]["code"] == "FA"
    assert decode_hex("56 53 31 3b")[1][0]["vfo_switch"] is True             # « VS1; » : change le récepteur actif
    assert "vfo_switch" not in decode_hex("56 53 3b")[1][0]                  # « VS; » : simple lecture
    assert decode_hex("00 ff") == ("bytes", [])
    assert decode_hex("zz") == ("bytes", [])


# ------------------------------------------------------------------ couche B dans le traceur

def replay(name: str, commands: list[str], receivers: int = 1):
    """Couche A rejouée d'après les blocs du journal (même instant, même durée), puis couche B."""
    blocks = parse(lines_of(name))
    client = [b for b in blocks if b["source"] == "client"]
    wall = [0.0]
    tr = CatTracer(receivers=receivers, wall=lambda: wall[0])
    for block, line in zip(client, commands):
        wall[0] = block["end"] + 0.0005
        tr.record(line, tr.clock() - (block["end"] - block["t"]) - 0.001, [f"RPRT {block['rprt']}"], block["rprt"], None)
    tr.record_blocks(blocks)
    return tr


def test_each_layer_b_block_is_linked_to_its_layer_a_exchange_and_vfo_switch_is_marked():
    tr = replay("ic7100", ["f VFOA", "f VFOB", "m VFOB", "l VFOA STRENGTH", "F VFOB 7100000", "v"])
    a = [e for e in tr.entries() if e["layer"] == "A"]
    b = {e["seq"]: e for e in tr.entries() if e["layer"] == "B"}
    for entry in a:
        assert len(entry["b_seq"]) == 1 and b[entry["b_seq"][0]]["a_seq"] == entry["seq"]
        assert b[entry["b_seq"][0]]["name"] == entry["name"]
    assert b[a[0]["b_seq"][0]]["cmd"] == "FE FE 88 E0 25 00 FD"             # VFO A : sélectionné
    assert b[a[1]["b_seq"][0]]["cmd"] == "FE FE 88 E0 25 01 FD"             # VFO B : l'autre
    strength = a[3]
    assert strength["swap"] is True and b[strength["b_seq"][0]]["swap"] is True   # « 07 00 » avant « 15 02 »
    assert not any(e.get("swap") for e in a if e is not strength)
    own = [e for e in tr.entries() if e["layer"] == "B" and e["origin"] == "hamlib"]
    assert own and all("a_seq" not in e and e["name"] == "hamlib" for e in own)
    echo = b[strength["b_seq"][0]]["frames"][1]
    assert echo["echo"] is True and echo["hex"] == b[strength["b_seq"][0]]["frames"][0]["hex"]
    assert tr.internal_errors == 0 and tr.summary()["layer_b"] == len(b)


def test_answer_without_asking_the_radio_is_marked_cache():
    tr = CatTracer(receivers=1, wall=lambda: 100.0)
    tr.record("l AF", tr.clock() - 0.002, ["get_level: AF", "0.5", "RPRT 0"], 0, None)
    tr.record_blocks([{"t": 99.999, "end": 99.9995, "func": "get_level", "source": "client", "rprt": 0, "frames": []}])
    a, b = tr.entries()
    assert a["cache"] is True and b["cache"] is True and b["cmd"] == "—"
    control = next(c for g in tr.panel_view()["columns"]["main"] for c in g["controls"] if c["id"] == "AF")
    assert control["cache"] is True and control["display"]
    # refus d'un « get » (RPRT négatif) sans octet : pas « cache »
    tr.record_blocks([{"t": 99.9, "end": 99.9, "func": "get_vfo", "source": "client", "rprt": -11, "frames": []}])
    assert "cache" not in tr.entries()[-1]


def test_views_roles_and_frozen_trace_with_layer_b(tmp_path):
    tr = replay("ic7100", ["f VFOA", "f VFOB", "m VFOB", "l VFOA STRENGTH", "F VFOB 7100000", "v"])
    only_b = tr.view(show="layer_b", collapse=False, lang="fr")
    assert only_b and all(e["layer"] == "B" for e in only_b)
    assert all(e["layer"] == "A" for e in tr.view(show="layer_a", collapse=False))
    level = next(e for e in only_b if e["name"] == "get_level")
    assert level["role"] == "Choix du VFO (00 A, 01 B, D0 MAIN, D1 SUB)"
    assert level["frames"][-1]["dec"][0]["role"] == "S-mètre" and level["frames"][-1]["dec"][0]["value"] == "120"
    assert "fr" not in level["frames"][-1]["dec"][0]                       # une seule langue envoyée
    kept = next(e for e in tr.entries() if e["layer"] == "B" and e["name"] == "get_level")
    assert "fr" not in kept["frames"][0]["dec"][0]                         # rien de traduit gardé en mémoire
    # façade d'une trace figée : la couche B n'y est pas rejouée, ses marques passent par la couche A
    lines = [json.dumps({"format": "openremotetrx-cattrace", "receivers": 1})]
    lines += [json.dumps({k: v for k, v in e.items() if k != "mono"}) for e in tr.entries()]
    panel = from_trace(lines)["panel"]
    s = next(c for g in panel["columns"]["main"] for c in g["controls"] if c["id"] == "S")
    assert s["swap"] is True


def test_panel_mark_only_touches_the_control_of_that_exchange():
    p = Panel(1)
    first = {"seq": 1, "t": 1.0, "layer": "A", "cmd": "l AF", "key": "level AF", "rx": "main", "rprt": 0,
             "reply": ["get_level: AF", "0.4", "RPRT 0"]}
    second = {**first, "seq": 2, "t": 2.0, "reply": ["get_level: AF", "0.5", "RPRT 0"]}
    p.feed(first)
    p.feed(second)
    p.mark({**first, "cache": True})                 # échange plus ancien : la case montre déjà le n° 2
    af = next(c for g in p.snapshot()["columns"]["main"] for c in g["controls"] if c["id"] == "AF")
    assert "cache" not in af
    p.mark({**second, "cache": True, "swap": False})
    af = next(c for g in p.snapshot()["columns"]["main"] for c in g["controls"] if c["id"] == "AF")
    assert af["cache"] is True and af["cache_t"] == 2.0 and "swap" not in af
    p.feed({"seq": 3, "layer": "B", "cmd": "x"})     # couche B ignorée par la façade
    assert p.seq == 2


def test_layer_b_never_raises_and_counts_internal_errors():
    tr = CatTracer(receivers=2)
    tr.record_blocks([{"t": "bad"}, {"t": 1.0, "frames": [{"dir": "tx", "t": 1.0, "hex": "fe fe"}],
                                     "func": None, "source": "hamlib", "rprt": None}])
    assert tr.internal_errors == 1 and tr.entries()[-1]["layer"] == "B"


def test_link_lost_while_the_supervisor_restarts_rigctld_for_diagnostic_mode_is_planned(tmp_path):
    """Étape 498 : la perte de liaison qui suit une relance voulue par le mode diagnostic n'est ni une erreur ni une
    anomalie et ne fige pas de trace ; sans marqueur (ou hors de la fenêtre), elle reste une erreur."""
    wall = [5000.0]
    tr = CatTracer(receivers=1, wall=lambda: wall[0])
    LayerBReader(tmp_path, tr)
    tr.record("l STRENGTH", tr.clock(), ["get_level: STRENGTH"], None, "link")
    assert tr.entries()[-1]["state"] == "error" and tr.summary()["errors"] == 1
    diag.mark_restarting(tmp_path, "abcd1234", now=5010.0)       # le superviseur relance rigctld
    wall[0] = 5011.5
    tr.record("l STRENGTH", tr.clock(), ["get_level: STRENGTH"], None, "link")
    tr.record("f", tr.clock(), [], None, "timeout")
    planned = tr.entries()[-2:]
    assert [e["state"] for e in planned] == ["planned", "planned"]
    assert all(e["anomalies"] == [] and e["events"] == ["diag_restart"] for e in planned)
    s = tr.summary()
    assert s["errors"] == 1 and s["anomalies"] == 1                # seule la vraie erreur compte
    assert [e["seq"] for e in tr.view(show="errors", collapse=False)] == [tr.entries()[0]["seq"]]
    wall[0] = 5010.0 + diag.PLANNED_WINDOW_S + 1                   # hors de la fenêtre : vraie erreur
    tr.record("l STRENGTH", tr.clock(), ["get_level: STRENGTH"], None, "link")
    assert tr.entries()[-1]["state"] == "error"
    tr.record("l AF", tr.clock(), ["get_level: AF", "0.5", "RPRT -9"], -9, None)   # pas une perte de liaison
    assert tr.entries()[-1]["state"] == "error"


def test_planned_restart_marker_and_unreadable_file(tmp_path):
    assert diag.planned_restart(tmp_path, 100.0) is False
    diag.mark_restarting(tmp_path, "normal", now=100.0)
    assert diag.planned_restart(tmp_path, 99.5) and diag.planned_restart(tmp_path, 125.0)
    assert not diag.planned_restart(tmp_path, 98.0) and not diag.planned_restart(tmp_path, 131.0)
    (diag.folder(tmp_path) / diag.RESTART).write_text("{abîmé", encoding="utf-8")
    assert diag.planned_restart(tmp_path, 100.0) is False


# ------------------------------------------------------------------ demande du mode diagnostic

def test_request_expiry_cancel_and_what_rigctld_applies(tmp_path):
    assert diag.wanted(tmp_path) is None and diag.needs_restart(tmp_path, 1000.0) == (False, "normal")
    req = diag.request(tmp_path, 99, "PC", now=1000.0)
    assert req["minutes"] == 30 and req["until"] == 2800.0 and req["by"] == "PC"
    assert diag.needs_restart(tmp_path, 1001.0) == (True, req["id"])
    diag.mark_applied(tmp_path, req, 42, now=1002.0)
    assert diag.applied(tmp_path)["active"] is True and diag.needs_restart(tmp_path, 1003.0) == (False, req["id"])
    assert diag.needs_restart(tmp_path, 2801.0) == (True, "normal")         # échue : retour au mode normal
    again = diag.request(tmp_path, 0, now=1004.0)                          # nouvelle demande = nouvelle cible
    assert again["minutes"] == 1 and diag.needs_restart(tmp_path, 1005.0) == (True, again["id"])
    assert diag.cancel(tmp_path) is True and diag.cancel(tmp_path) is False
    assert diag.needs_restart(tmp_path, 1006.0) == (True, "normal")
    diag.mark_applied(tmp_path, None, 43)
    assert diag.needs_restart(tmp_path, 1007.0) == (False, "normal")
    assert diag.command_for(["rigctld", "-m", "1"], None) == ["rigctld", "-m", "1"]
    assert diag.command_for(["rigctld", "-m", "1"], req)[-2:] == ["-vvvvv", "-Z"]
    (diag.folder(tmp_path) / diag.REQUEST).write_text("{pas du json", encoding="utf-8")
    assert diag.wanted(tmp_path) is None


class _Lines(io.BytesIO):
    """Sortie d'erreur de rigctld simulée ; `fail` : lectures en erreur avant la suite."""

    def __init__(self, data: bytes, fail: int = 0):
        super().__init__(data)
        self.fail = fail

    def readline(self, *args):
        if self.fail:
            self.fail -= 1
            raise OSError("tuyau")
        return super().readline(*args)


def test_windows_hamlib_4_7_2_log_gives_every_client_command():
    """Essai sous Windows (étape 647) : vrai rigctld Hamlib 4.7.2 pour Windows (« -vvvvv -Z »), poste factice
    (modèle 1), dix commandes de la passerelle cinq fois ; journal filtré par diag.Pump. Même format que Hamlib 5.0.0 :
    chaque commande du client est un bloc, avec son code de retour ; aucune trame (le poste factice n'en échange pas)."""
    lines = (DATA / "rigctld472-windows-dummy.log").read_text(encoding="utf-8").splitlines()
    blocks = parse(lines)
    funcs = ["get_freq", "set_freq", "get_freq", "get_mode", "set_mode", "get_ptt", "set_ptt", "get_level", "get_vfo",
             "get_split_vfo"] * 5
    assert [b["func"] for b in blocks if b["source"] == "client"] == funcs
    assert all(b["rprt"] == 0 and b["frames"] == [] for b in blocks)


def test_pump_keeps_useful_lines_rotates_and_stops_writing_after_the_deadline(tmp_path):
    raw = "\n".join(lines_of("ic7300")).encode() + b"\n"
    path = tmp_path / "b.log"
    pump = diag.Pump(_Lines(raw, fail=3), path, until=1e12, max_bytes=2000).start()
    pump.join(10)
    assert pump.errors == 3 and pump.lines == len(lines_of("ic7300"))
    kept = path.read_text(encoding="utf-8").splitlines() + (tmp_path / "b.log.1").read_text(encoding="utf-8").splitlines()
    assert kept and all(keep(l) for l in kept) and pump.kept >= len(kept)
    late = tmp_path / "late.log"
    pump = diag.Pump(_Lines(raw), late, until=0.0, grace_s=0.0).start()
    pump.join(10)
    assert pump.lines == len(lines_of("ic7300")) and (not late.exists() or late.stat().st_size == 0)


def test_pump_keeps_writing_when_windows_refuses_the_rotation(tmp_path, monkeypatch):
    """Essai sous Windows (étape 647, Hamlib 4.7.2) : renommer rigctld-b.log pendant que la passerelle le lit est
    refusé (WinError 32). La pompe garde le même fichier, réessaie au lot suivant et n'arrête jamais d'écrire."""
    real = diag.os.replace
    refused = {"n": 0}

    def replace(src, dst):
        if refused["n"] < 2:
            refused["n"] += 1
            raise PermissionError(32, "fichier utilisé par un autre processus")
        return real(src, dst)
    monkeypatch.setattr(diag.os, "replace", replace)
    raw = "\n".join(lines_of("ic7300")).encode() + b"\n"
    path = tmp_path / "b.log"
    pump = diag.Pump(_Lines(raw), path, until=1e12, max_bytes=2000).start()
    pump.join(10)
    assert pump.rotate_failed == refused["n"] >= 1
    old = tmp_path / "b.log.1"
    kept = path.read_text(encoding="utf-8").splitlines() + (old.read_text(encoding="utf-8").splitlines() if old.exists() else [])
    assert kept and [l for l in lines_of("ic7300") if keep(l)][-1] in kept            # écrit jusqu'au bout


def test_pump_survives_an_unwritable_destination(tmp_path):
    blocker = tmp_path / "fichier"
    blocker.write_text("x", encoding="utf-8")
    pump = diag.Pump(_Lines(b"a\nb\n"), blocker / "sous" / "b.log", until=1e12).start()
    pump.join(10)
    assert pump.lines == 2 and pump.errors >= 1                            # tout lu quand même : rigctld jamais bloqué


# ------------------------------------------------------------------ lecteur de la passerelle

def test_reader_starts_at_the_end_follows_the_file_and_its_rotation(tmp_path):
    folder = diag.folder(tmp_path)
    folder.mkdir(parents=True)
    path = folder / diag.LOGFILE
    lines = lines_of("ftdx101d")
    cut = next(i for i, line in enumerate(lines) if "Connection opened" in line)
    path.write_text("\n".join(lines[:cut]) + "\n", encoding="utf-8")      # ancien contenu : pas rejoué
    tr = CatTracer(receivers=2)
    reader = LayerBReader(tmp_path, tr, clock=lambda: 0.0)
    assert tr.layer_b is reader and reader.read_new() == []
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines[cut:]))                                   # dernière ligne pas finie
    blocks = reader.read_new()
    assert blocks and [b["func"] for b in blocks if b["source"] == "client"][0] == "get_freq"
    path.replace(folder / (diag.LOGFILE + ".1"))                          # renommé par diag.Pump
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert len([b for b in reader.read_new() if b["source"] == "client"]) == 8
    st = reader.status()
    assert st["requested"] is False and st["active"] is False and st["frames"] > 0


def test_reader_status_says_when_this_rigctld_writes_no_bytes(tmp_path):
    tr = CatTracer()
    reader = LayerBReader(tmp_path, tr, clock=lambda: 1000.0)
    req = reader.request(5, "PC")
    diag.mark_applied(tmp_path, req, 1)
    path = diag.folder(tmp_path) / diag.LOGFILE
    block = ["2026-12-07T15:58:26.0-0000: rigctl_parse: called, interactive=1",
             "2026-12-07T15:58:26.1-0000: rigctl_parse.c(2508):rigctl_get_freq entered",
             "2026-12-07T15:58:26.2-0000: rigctl_parse: return#3 RPRT 0"]
    path.write_text("\n".join(block * 45) + "\n", encoding="utf-8")
    reader.read_new()
    st = reader.status()
    assert st["requested"] and st["active"] and st["no_bytes"] and st["minutes"] == 5
    assert reader.cancel() is True and reader.status()["requested"] is False


def test_reader_task_feeds_the_tracer_and_stops(tmp_path):
    folder = diag.folder(tmp_path)
    folder.mkdir(parents=True)
    tr = CatTracer()
    reader = LayerBReader(tmp_path, tr, interval=0.01)
    (folder / diag.LOGFILE).write_text("\n".join(lines_of("ic7300")) + "\n", encoding="utf-8")

    async def go():
        stop = asyncio.Event()
        task = asyncio.create_task(reader.run(stop))
        for _ in range(200):
            await asyncio.sleep(0.01)
            if tr.b_entries:
                break
        stop.set()
        await asyncio.wait_for(task, 2)

    asyncio.run(go())
    assert tr.b_entries > 0 and reader.errors == 0


# ------------------------------------------------------------------ protocole

def test_protocol_diag_actions_and_layer_views():
    def cmd(action, args=None):
        body = {"cmd": "cattrace", "id": 1, "action": action}
        if args is not None:
            body["args"] = args
        return parse_command(json.dumps(body)).params

    assert cmd("diag_start")["args"] == {"minutes": 5}
    assert cmd("diag_start", {"minutes": 30})["args"] == {"minutes": 30}
    assert cmd("diag_stop")["args"] == {}
    assert cmd("view", {"show": "layer_b"})["args"]["show"] == "layer_b"
    for bad in ({"minutes": 0}, {"minutes": 31}, {"minutes": True}, {"x": 1}):
        with pytest.raises(ProtocolError):
            cmd("diag_start", bad)
    with pytest.raises(ProtocolError):
        cmd("diag_stop", {"minutes": 5})


def test_session_diag_start_and_stop_for_an_administrator(tmp_path):
    from types import SimpleNamespace
    from trxstation.gateway.api.session import ControlSession
    tr = CatTracer()
    LayerBReader(tmp_path, tr)
    results = []
    s = SimpleNamespace(cattrace=tr, listener=False, client_id="PC", lang="fr",
                        ctrl=SimpleNamespace(config=SimpleNamespace(clients=[SimpleNamespace(id="PC", admin=True)])),
                        _result=lambda cid, ok, **kw: results.append((ok, kw)))
    s._cattrace_admin = lambda: ControlSession._cattrace_admin(s)
    s._cattrace_diag = lambda cid, action, args: ControlSession._cattrace_diag(s, cid, action, args)
    start = parse_command(json.dumps({"cmd": "cattrace", "id": 1, "action": "diag_start", "args": {"minutes": 2}}))
    asyncio.run(ControlSession._cattrace(s, start))
    assert results[-1][0] is True and results[-1][1]["data"]["diag"]["minutes"] == 2
    assert diag.wanted(tmp_path)["by"] == "PC"
    stop = parse_command(json.dumps({"cmd": "cattrace", "id": 2, "action": "diag_stop"}))
    asyncio.run(ControlSession._cattrace(s, stop))
    assert results[-1][1]["data"]["diag"] == {"requested": False, "stopped": True} and diag.wanted(tmp_path) is None
    s.cattrace = CatTracer()                                                # sans lecteur : indisponible
    asyncio.run(ControlSession._cattrace(s, start))
    assert results[-1] == (False, {"reason": "cattrace_unavailable", "detail": "mode diagnostic indisponible"})
