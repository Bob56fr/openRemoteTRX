# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Monitoring, lot 2 de « l'aidant de plusieurs stations » (étape 643) : tableau des stations suivies, une ligne par
station (liaison, âge des nouvelles, code le plus grave des 24 h, assistance, rapport), dans le menu 6.5 (version
texte) et dans la page dédiée de la console web (tuile 6.5, lecture seule)."""
from __future__ import annotations

import json

from trxstation.monlink import board as bd
from trxstation.monlink.engine import _assist_left

from test_console_web import login, scenario
from test_monlink_console import NOW, Clock, FakeMonRelay, Station


def ev(code, gravite, at, titre="t"):
    return {"kind": "ev", "at": at, "content": {"code": code, "gravite": gravite, "titre": titre}}


def test_worst_event_of_the_last_24_hours_most_recent_on_a_tie():
    rows = [ev("ORT-3", "avertissement", NOW - 60), ev("ORT-2", "erreur", NOW - 3600),
            ev("ORT-1", "erreur", NOW - 7200), ev("ORT-0", "critique", NOW - 90000)]   # critique trop ancien
    worst = bd.worst_event(rows, NOW)
    assert worst["code"] == "ORT-2" and worst["gravite"] == "erreur" and worst["age_s"] == 3600
    assert bd.worst_event([ev("X", "inconnue", NOW)], NOW) is None
    assert bd.worst_event([], NOW) is None


def test_assistance_left_ignores_refusals_reports_and_the_past():
    assert _assist_left({"accepted": True, "until": NOW + 600}, NOW) == 600
    assert _assist_left({"accepted": True, "until": NOW - 1}, NOW) == 0
    assert _assist_left({"accepted": False}, NOW) == 0
    assert _assist_left({"accepted": True, "snapshot": True}, NOW) == 0
    assert _assist_left(None, NOW) == 0


def link(pseudo, **kw):
    return {"peer": pseudo.lower(), "pseudo": pseudo, "role": "receiver", "state": "active", "last_rx_age": 120, **kw}


def test_board_puts_the_station_in_most_trouble_first_and_skips_the_other_side():
    status = {"links": [
        link("Alpha"),
        link("Bravo", worst={"code": "ORT-1", "gravite": "avertissement", "titre": "", "age_s": 10}),
        link("Charlie", silent=True, last_rx_age=4000),
        link("Delta", worst={"code": "ORT-2", "gravite": "critique", "titre": "", "age_s": 10}),
        link("Echo", state="confirm", last_rx_age=None),
        link("Fox", report_job={"state": "failed", "age_s": 60}),
        {"peer": "x", "pseudo": "Moi-aidé", "role": "emitter", "state": "active"}]}
    rows = bd.board(status)
    assert [r["pseudo"] for r in rows] == ["Delta", "Charlie", "Bravo", "Fox", "Alpha", "Echo"]
    assert [r["level"] for r in rows] == ["bad", "bad", "warn", "warn", "ok", "idle"]
    assert rows[-1]["age_s"] is None
    assert bd.board(None) == [] and bd.board({"links": "abîmé"}) == []


def test_menu_6_5_shows_one_line_per_followed_station_with_the_worst_code(tmp_path):
    clock = Clock()
    relay = FakeMonRelay(clock=clock)
    helper, aided = Station(tmp_path, "helper", relay, clock), Station(tmp_path, "aided", relay, clock)
    code = __import__("re").search(r"\b([0-9A-Z]{5}-[0-9A-Z]{5})\b", helper.menu("1", "8", "Dev 56", "2")).group(1)
    aided.menu("2", "8", "F4XYZ", "2", code.lower(), "oui", "2", "non")
    helper.cycle()
    text = helper.menu("1")
    assert "Stations suivies" in text and "F4XYZ — empreinte à comparer" in text
    helper.menu("3", "oui")
    clock.t += 61
    aided.cycle()
    helper.cycle()
    helper.menu("4", "1")                                   # assistance, 1 heure
    clock.t += 61
    aided.cycle()
    aided.menu("4", "oui")
    clock.t += 61
    aided.cycle()
    helper.cycle()
    peer = next(iter(helper.service.store.links))
    helper.service.store.keep(peer, "ev", {"code": "ORT-1203", "gravite": "erreur", "titre": "CAT muet"},
                              clock() - 7200)
    helper.service.store.keep(peer, "ev", {"code": "ORT-9", "gravite": "info", "titre": "rien"}, clock() - 60)
    helper.service.write_status()
    text = helper.menu()
    row = next(l for l in text.splitlines() if "F4XYZ — " in l and "AIDEZ" not in l)
    assert row.startswith("  !! F4XYZ — active")
    assert "le plus grave en 24 h : ORT-1203 (erreur, il y a 2 h) CAT muet" in row
    assert "assistance encore" in row and "aucun rapport" in row
    assert "Vous AIDEZ : F4XYZ" in text


def test_console_web_tile_6_5_opens_the_read_only_board(tmp_path):
    async def body(wc, client):
        assert (await client.get("/api/monitoring")).status == 403               # sans session
        await login(wc, client)
        state = await (await client.get("/api/state")).json()
        item = next(i for th in state["themes"] for i in th["items"] if i["key"] == "6.5")
        assert item["mode"] == "monitoring" and "web.mon.open" in state["ui"]
        off = await (await client.get("/api/monitoring")).json()
        assert off["ok"] is False and "Monitoring désactivé" in off["message"]
        folder = tmp_path / "etat" / "monlink"
        folder.mkdir(parents=True)
        (folder / "status.json").write_text(json.dumps({"enabled": True, "pseudo": "Dev 56", "links": [
            link("F4XYZ", assist_left_s=600, worst={"code": "ORT-1203", "gravite": "critique", "titre": "CAT",
                                                    "age_s": 3600}),
            link("F5ABC", reports=2)]}), encoding="utf-8")
        data = await (await client.get("/api/monitoring")).json()
        assert data["ok"] is True and "F4XYZ, F5ABC" in data["situation"]
        first, second = data["rows"]
        assert first["pseudo"] == "F4XYZ" and first["level"] == "bad" and "ORT-1203 (CRITIQUE" in first["worst"]
        assert first["assist"] == "assistance encore 10 min" and second["report"].startswith("2 rapport(s)")
        assert (await client.get("/static/mon.js")).status == 200
    scenario(tmp_path, body)
