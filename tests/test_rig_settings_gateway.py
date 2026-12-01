# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Réglages de menu du poste pour le distant, côté passerelle (docs/bascule-distant-cahier-des-charges.md, lot 2) :
bascule, fichier des valeurs d'origine, remise en état, refus `rig_mod_mic`, protocole et tests de panne (§ 13).

Fiche d'ESSAI à écriture prouvée (aucune fiche livrée n'a encore `verified_write = true`) : la liste fermée des
commandes brutes est élargie à cette fiche le temps du test, jamais autrement."""
from __future__ import annotations

import asyncio
import json

import pytest
from test_api import Client, run, station, until

from trxstation import rigsettings
from trxstation.errors import codes
from trxstation.gateway.rig_settings import FILE_NAME, RigSettingsManager
from trxstation.gateway.safety.ptt import Refused

ADDRESS = 0xB6
SHEET = rigsettings.parse({"dialect": "civ_menu", "address": ADDRESS, "menus": {
    "data_mod": {"role": "modulation_source", "menu": "00 85", "label": "DATA MOD",
                 "values": {"0": ["MIC", "local_mic"], "1": ["USB", "remote_ok"], "3": ["MIC,USB", "local_mic"]},
                 "remote": 1, "modes": ["PKTUSB", "PKTLSB"], "verified_read": True, "verified_write": True},
    "tuner_switch": {"role": "tuner_auto", "menu": "00 37", "label": "[TUNER] Switch",
                     "values": {"0": ["Manual", "other"], "1": ["Auto", "remote_ok"]}, "remote": 1,
                     "verified_read": True, "verified_write": True},
    "ptt_start": {"role": "tuner_ptt_start", "menu": "00 38", "label": "PTT Start",
                  "values": {"0": ["OFF", "other"], "1": ["ON", "remote_ok"]}, "remote": 1, "verified_read": True},
}}, "essai")


def frame(menu: bytes) -> bytes:
    return bytes([0xFE, 0xFE, ADDRESS, 0xE0, 0x1A, 0x05]) + menu + b"\xFD"


DATA_MOD, TUNER, PTT_START = frame(b"\x00\x85"), frame(b"\x00\x37"), frame(b"\x00\x38")


@pytest.fixture(autouse=True)
def _test_sheet_commands(monkeypatch):
    """Commandes de la fiche d'essai ajoutées à la liste fermée (send_raw la relit à chaque appel)."""
    extra = set()
    for s in SHEET.settings:
        extra.add(SHEET.codec.read_command(ADDRESS, s))
        if s.verified_write:
            extra.update(SHEET.codec.write_command(ADDRESS, s, v) for v in s.values)
    real = rigsettings.allowed_commands
    monkeypatch.setattr(rigsettings, "allowed_commands", lambda: real() | extra)


def manager(st, tmp_path, mode="auto", operators=lambda: 1, sheet=SHEET) -> RigSettingsManager:
    mgr = RigSettingsManager(1, mode, st.link, st.ctrl, tmp_path, operators=operators)
    mgr.known = sheet
    mgr.saved = mgr._load()
    st.ctrl.tx_precheck = mgr.tx_refusal
    return mgr


def menus(fake, data_mod=0, tuner=0, ptt_start=0):
    fake.funcs["VOX"] = 0
    fake.civ_menus.update({DATA_MOD: data_mod, TUNER: tuner, PTT_START: ptt_start})


async def operator(st, mgr, client_id="phone"):
    client = Client(st, client_id)
    client.session.rig_settings = mgr
    st.clients.append(client)
    await client.session.start()
    await until(lambda: client.of_type("rig_settings"), 4)
    return client


def writes(fake) -> list[tuple[bytes, int]]:
    return [(w[6:-2], w[-2]) for w in fake.civ_writes]


def saved_file(tmp_path) -> dict:
    return json.loads((tmp_path / FILE_NAME).read_text(encoding="utf-8"))["settings"]


def test_auto_switches_only_proven_settings_saves_origins_first_and_restores_at_the_end(tmp_path):
    seen = {}

    async def scenario(fake):
        menus(fake, data_mod=0, tuner=0, ptt_start=0)
        async with station(fake) as st:
            mgr = manager(st, tmp_path)
            phone = await operator(st, mgr)
            await until(lambda: phone.of_type("rig_settings")[-1]["items"][0]["state"] == "switched", 4)
            seen["file"] = saved_file(tmp_path)
            seen["states"] = {i["id"]: i["state"] for i in phone.of_type("rig_settings")[-1]["items"]}
            seen["after_switch"] = (fake.civ_menus[DATA_MOD], fake.civ_menus[TUNER], fake.civ_menus[PTT_START])
            assert await mgr.restore("last_operator")
            seen["restored"] = (fake.civ_menus[DATA_MOD], fake.civ_menus[TUNER])
            seen["file_left"] = (tmp_path / FILE_NAME).exists()
            seen["writes"] = writes(fake)
    run(scenario)
    assert seen["file"] == {"data_mod": {"origin": 0, "written": 1}, "tuner_switch": {"origin": 0, "written": 1}}
    assert seen["states"] == {"data_mod": "switched", "tuner_switch": "switched", "ptt_start": "read_only"}
    assert seen["after_switch"] == (1, 1, 0)                      # PTT Start : écriture non prouvée, jamais écrite
    assert seen["restored"] == (0, 0) and not seen["file_left"]
    assert all(menu != b"\x00\x38" for menu, _ in seen["writes"])


def test_ask_writes_nothing_until_the_operator_accepts(tmp_path):
    seen = {}

    async def scenario(fake):
        menus(fake)
        async with station(fake) as st:
            mgr = manager(st, tmp_path, mode="ask")
            phone = await operator(st, mgr)
            seen["first"] = phone.of_type("rig_settings")[-1]
            seen["writes_before"] = len(fake.civ_writes)
            await phone.say(cmd="rig_settings_apply", id=5, ids=["data_mod"])
            seen["result"] = phone.result(5)
            seen["data_mod"] = fake.civ_menus[DATA_MOD]
            seen["tuner"] = fake.civ_menus[TUNER]
    run(scenario)
    assert seen["first"]["mode"] == "ask" and seen["writes_before"] == 0
    assert {i["id"]: i["state"] for i in seen["first"]["items"]}["data_mod"] == "to_change"
    assert seen["result"]["ok"] and seen["result"]["switched"] == ["data_mod"]
    assert seen["data_mod"] == 1 and seen["tuner"] == 0             # seulement ce qui a été accepté


def test_never_reads_and_refuses_any_write(tmp_path):
    seen = {}

    async def scenario(fake):
        menus(fake)
        async with station(fake) as st:
            mgr = manager(st, tmp_path, mode="never")
            phone = await operator(st, mgr)
            await phone.say(cmd="rig_settings_apply", id=6, ids=["data_mod"])
            seen["result"], seen["writes"] = phone.result(6), list(fake.civ_writes)
            seen["states"] = {i["id"]: i["state"] for i in phone.of_type("rig_settings")[-1]["items"]}
    run(scenario)
    assert seen["result"]["ok"] is False and seen["result"]["reason"] == "rig_settings_never"
    assert seen["writes"] == [] and seen["states"]["data_mod"] == "read_only"


def test_wrong_readback_puts_the_origin_back_and_reports(tmp_path, caplog):
    seen = {}

    async def scenario(fake):
        menus(fake)
        fake.civ_write_ignored = True                     # acquitté, mais la relecture ne change pas
        async with station(fake) as st:
            mgr = manager(st, tmp_path)
            phone = await operator(st, mgr)
            await until(lambda: any(i["state"] == "failed" for i in phone.of_type("rig_settings")[-1]["items"]), 4)
            seen["file"] = (tmp_path / FILE_NAME).exists()
    with caplog.at_level("WARNING"):
        run(scenario)
    assert not seen["file"]                               # rien n'a changé : rien à remettre
    assert codes.ORT_5047 in caplog.text


def test_refused_write_is_a_failure_not_a_switch(tmp_path):
    seen = {}

    async def scenario(fake):
        menus(fake)
        fake.civ_write_refused = True
        async with station(fake) as st:
            mgr = manager(st, tmp_path)
            phone = await operator(st, mgr)
            await until(lambda: any(i["state"] == "failed" for i in phone.of_type("rig_settings")[-1]["items"]), 4)
            seen["data_mod"] = fake.civ_menus[DATA_MOD]
    run(scenario)
    assert seen["data_mod"] == 0


def test_setting_changed_on_the_rig_during_the_session_is_left(tmp_path, caplog):
    seen = {}

    async def scenario(fake):
        menus(fake)
        async with station(fake) as st:
            mgr = manager(st, tmp_path)
            await operator(st, mgr)
            await until(lambda: fake.civ_menus[DATA_MOD] == 1, 4)
            fake.civ_menus[DATA_MOD] = 3                  # quelqu'un tourne le menu au poste : MIC,USB
            assert await mgr.restore("last_operator")
            seen["data_mod"], seen["tuner"] = fake.civ_menus[DATA_MOD], fake.civ_menus[TUNER]
    with caplog.at_level("INFO"):
        run(scenario)
    assert seen["data_mod"] == 3 and seen["tuner"] == 0
    assert codes.ORT_5045 in caplog.text


def test_crash_leaves_the_file_and_the_next_start_restores(tmp_path):
    """Plantage de la passerelle entre la bascule et la fin, ou coupure de courant : fichier présent au démarrage."""
    (tmp_path / FILE_NAME).write_text(json.dumps({"settings": {"data_mod": {"origin": 0, "written": 1}}}),
                                      encoding="utf-8")
    seen = {}

    async def scenario(fake):
        menus(fake, data_mod=1)
        async with station(fake) as st:
            mgr = manager(st, tmp_path, operators=lambda: 0)
            assert mgr.pending_restore
            stop = asyncio.Event()
            task = asyncio.create_task(mgr.run(stop))
            await until(lambda: not mgr.pending_restore, 4)
            stop.set()
            await asyncio.wait_for(task, 3)
            seen["data_mod"], seen["file"] = fake.civ_menus[DATA_MOD], (tmp_path / FILE_NAME).exists()
    run(scenario)
    assert seen["data_mod"] == 0 and not seen["file"]


def test_silent_rig_keeps_the_file_and_says_it_once(tmp_path, caplog):
    seen = {}

    async def scenario(fake):
        menus(fake)
        async with station(fake) as st:
            mgr = manager(st, tmp_path)
            await operator(st, mgr)
            await until(lambda: fake.civ_menus[DATA_MOD] == 1, 4)
            del fake.civ_menus[DATA_MOD]                  # poste muet pour ce menu (débranché, éteint)
            assert not await mgr.restore("last_operator")
            assert not await mgr.restore("last_operator")
            seen["file"] = saved_file(tmp_path)
    with caplog.at_level("WARNING"):
        run(scenario)
    assert "data_mod" in seen["file"]
    assert caplog.text.count(codes.ORT_5046) == 1         # jamais d'alerte en boucle


def test_no_switch_nor_restore_during_a_transmission(tmp_path):
    seen = {}

    async def scenario(fake):
        menus(fake, data_mod=1)
        async with station(fake) as st:
            mgr = manager(st, tmp_path, mode="ask")
            phone = await operator(st, mgr)
            await phone.say(cmd="toggle", id=1)
            await until(lambda: st.ctrl.snapshot().state == "TX")
            fake.civ_menus[TUNER] = 0
            await phone.say(cmd="rig_settings_apply", id=2, ids=["tuner_switch"])
            seen["result"] = phone.result(2)
            await phone.say(cmd="toggle", id=3)
            await until(lambda: st.ctrl.snapshot().state == "RX")
    run(scenario)
    assert seen["result"]["ok"] is False and seen["result"]["reason"] == "tx_active"


def test_two_operators_one_switch_restored_when_the_last_leaves(tmp_path):
    seen = {}
    count = {"n": 2}

    async def scenario(fake):
        menus(fake)
        async with station(fake) as st:
            mgr = manager(st, tmp_path, operators=lambda: count["n"])
            await operator(st, mgr, "phone")
            await until(lambda: fake.civ_menus[DATA_MOD] == 1, 4)
            await operator(st, mgr, "pc")
            seen["writes"] = len(fake.civ_writes)                  # second opérateur : déjà basculé, rien d'écrit
            stop = asyncio.Event()
            task = asyncio.create_task(mgr.run(stop))
            await asyncio.sleep(0.3)
            seen["still"] = fake.civ_menus[DATA_MOD]               # un opérateur reste : pas de remise en état
            count["n"] = 0
            mgr.wake()
            await until(lambda: fake.civ_menus[DATA_MOD] == 0, 4)
            stop.set()
            await asyncio.wait_for(task, 3)
    run(scenario)
    assert seen["writes"] == 2 and seen["still"] == 1


def test_mic_modulation_source_refuses_every_kind_of_transmission(tmp_path):
    seen = {}

    async def scenario(fake):
        menus(fake, data_mod=0)
        fake.mode = "PKTUSB"
        async with station(fake) as st:
            mgr = manager(st, tmp_path, mode="never")
            phone = await operator(st, mgr)
            await phone.say(cmd="toggle", id=1)
            seen["toggle"] = phone.result(1)
            for kind in ("toggle", "selcall", "key"):
                try:
                    if kind == "toggle":
                        await st.ctrl.toggle("phone")
                    elif kind == "selcall":
                        await st.ctrl.send_selcall("phone", [1, 2, 3], 1.0)
                    else:
                        await st.ctrl.key_without_audio("phone")
                    seen["ctrl_" + kind] = "keyed"
                except Refused as exc:
                    seen["ctrl_" + kind] = exc.reason
            fake.civ_menus[DATA_MOD] = 3                  # MIC,USB : micro du shack ouvert aussi
            await phone.say(cmd="toggle", id=2)
            seen["mic_usb"] = phone.result(2)["reason"]
            fake.mode = "USB"                             # DATA MOD ne vaut qu'en mode données
            await phone.say(cmd="toggle", id=3)
            seen["usb"] = phone.result(3)["ok"]
            await phone.say(cmd="toggle", id=4)
            await until(lambda: st.ctrl.snapshot().state == "RX")
    run(scenario)
    assert seen["toggle"]["ok"] is False and seen["toggle"]["reason"] == "rig_mod_mic"
    assert seen["toggle"]["ort"] == codes.ORT_5119 and "DATA MOD = MIC" in seen["toggle"]["detail"]
    assert seen["ctrl_toggle"] == seen["ctrl_key"] == "rig_mod_mic"
    assert seen["ctrl_selcall"] in ("rig_mod_mic", "selcall_too_long")
    assert seen["mic_usb"] == "rig_mod_mic" and seen["usb"] is True


def test_unreadable_or_unconfirmed_source_never_refuses(tmp_path):
    seen = {}
    unconfirmed = rigsettings.parse({"dialect": "civ_menu", "address": ADDRESS, "menus": {"data_mod": {
        "role": "modulation_source", "menu": "00 85", "label": "DATA MOD",
        "values": {"0": ["MIC", "local_mic"], "1": ["USB", "remote_ok"]}, "remote": 1}}}, "essai")

    async def scenario(fake):
        fake.funcs["VOX"] = 0
        fake.mode = "PKTUSB"
        async with station(fake) as st:
            mgr = manager(st, tmp_path, mode="never")       # DATA MOD absent du faux poste : illisible
            phone = await operator(st, mgr)
            await phone.say(cmd="toggle", id=1)
            seen["unreadable"] = phone.result(1)["ok"]
            await phone.say(cmd="toggle", id=2)
            await until(lambda: st.ctrl.snapshot().state == "RX")
            fake.civ_menus[DATA_MOD] = 0
            mgr.known = unconfirmed                          # lecture jamais confirmée à l'afficheur
            await asyncio.sleep(0.6)                         # anti-rebond de la prise
            await phone.say(cmd="toggle", id=3)
            seen["unconfirmed"] = phone.result(3)["ok"]
            await phone.say(cmd="toggle", id=4)
            await until(lambda: st.ctrl.snapshot().state == "RX")
    run(scenario)
    assert seen["unreadable"] is True and seen["unconfirmed"] is True


def test_raw_writes_outside_the_proven_sheets_are_impossible():
    from trxstation.gateway.cat.client import RigctldClient
    unproven = rigsettings.load(3085).by_id("tot")                # IC-705 : écriture jamais prouvée (ni ici, ni dans la fiche)
    write = rigsettings.load(3085).codec.write_command(0xA4, unproven, 1)
    client = RigctldClient()
    for bad in (write, "w EX0101131;", "W \\0xFE\\0xFE\\0xB6\\0xE0\\0x1C\\0x00\\0x01\\0xFD 12"):
        with pytest.raises(ValueError):
            asyncio.run(client.send_raw(bad))


def test_visitor_never_gets_the_settings_nor_the_command(tmp_path):
    seen = {}

    async def scenario(fake):
        menus(fake)
        async with station(fake) as st:
            mgr = manager(st, tmp_path, mode="ask")
            visitor = Client(st, "ecoute", role="listener")
            visitor.session.rig_settings = mgr
            st.clients.append(visitor)
            await visitor.session.start()
            await asyncio.sleep(0.5)
            await visitor.say(cmd="rig_settings_apply", id=9, ids=["data_mod"])
            seen["messages"] = visitor.of_type("rig_settings")
            seen["result"] = [m for m in visitor.messages if m.get("id") == 9]
            seen["writes"] = list(fake.civ_writes)
            seen["features"] = visitor.of_type("hello")[0]["features"]
    run(scenario)
    assert seen["messages"] == [] and seen["writes"] == [] and "rig_settings" not in seen["features"]


def test_ic7300mk2_proven_settings_tuner_only_when_the_station_uses_it(tmp_path):
    """Fiche 3094 qualifiée le 2026-12-01 : les 4 menus sont écrivables ; sans `[rig] tuner`, ceux du coupleur jamais."""
    with_tuner = RigSettingsManager(3094, "auto", None, None, tmp_path, tuner_used=True)
    without = RigSettingsManager(3094, "auto", None, None, tmp_path, tuner_used=False)
    assert all(with_tuner.writable(s) for s in with_tuner.known.settings)
    assert {s.id for s in without.known.settings if without.writable(s)} == {"data_mod", "tot"}
    assert with_tuner.handles("rig_tot") and without.handles("rig_tot")
    never = RigSettingsManager(3094, "never", None, None, tmp_path)
    assert not never.handles("rig_tot") and not any(never.writable(s) for s in never.known.settings)


def test_old_tot_window_is_not_sent_when_the_station_can_set_the_tot(tmp_path):
    """Une seule fenêtre (cahier § 6) : TOT qualifié en écriture = ligne de la fenêtre des réglages du poste."""
    from trxstation.rigsettings.tot import RigTotStore
    seen = {}

    async def scenario(fake):
        fake.funcs["VOX"] = 0
        fake.civ_menus[frame(b"\x00\x32")] = 0                      # TOT du poste sur OFF
        async with station(fake) as st:
            st.ctrl.config.rig.model, st.ctrl.config.rig.ptt_type = 3094, "RIG"
            client = Client(st, "phone")
            client.session.rig_tot = RigTotStore(tmp_path / "rig_tot.json")
            client.session.rig_settings = RigSettingsManager(3094, "ask", st.link, st.ctrl, tmp_path)
            st.clients.append(client)
            await client.session._rig_tot_check(__import__("trxstation.errors.emit", fromlist=["render"]).render)
            seen["notices"] = [m for m in client.messages if m.get("type") == "rig_notice"]
    run(scenario)
    assert seen["notices"] == []
