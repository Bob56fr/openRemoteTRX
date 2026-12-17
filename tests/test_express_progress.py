# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Installation express, lot E3 (étape 562 ; cahier § 6.4, § 6.5) : première émission, trois défis de sécurité notés
par la STATION, liste de fin, message et commande « express » (docs/protocole.md § 29)."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
from pathlib import Path

import pytest
from test_api import connect, run, station, until

from trxstation.express import progress, reminder
from trxstation.gateway.api.protocol import EXPRESS_ITEMS, ProtocolError, parse_command
from trxstation.setup_wizard import dummy_config

DAY = dt.date(2026, 12, 17)
EXAMPLE = json.loads((Path(__file__).parent / "protocol" / "messages.json").read_text(encoding="utf-8"))["express"]


def _installed(tmp_path: Path, category: str = "qualifie") -> Path:
    assert reminder.record_install(tmp_path, 3094, "Icom IC-7300MK2", category, DAY)
    return tmp_path


def test_view_of_a_fresh_installation_matches_the_protocol_example(tmp_path):
    cfg = dummy_config()
    cfg.rig.tx_modes = ["PKTUSB", "PKTLSB"]
    v = progress.view(_installed(tmp_path), cfg)
    assert set(v) == set(EXAMPLE) - {"_note"}
    assert v["first_tx"] is False and v["challenges"] == {"stop": False, "close": False, "band": False}
    assert [i["id"] for i in v["items"]] == ["bands", "callsign", "rig_tot", "challenges", "alerts", "app", "remote"]
    assert v["suggest"] == {"hz": 28_500_000, "mode": "PKTUSB"} and v["outside_hz"] == 10_000_000
    assert v["bands"] == len(cfg.bands)


def test_no_view_without_an_express_installation(tmp_path):
    assert progress.view(tmp_path, dummy_config()) is None
    assert progress.record(tmp_path, "stop", dummy_config()) is False
    assert progress.ack(tmp_path, "bands", dummy_config()) is False


def test_compatible_rig_has_its_item_and_ackable_items_match_the_protocol(tmp_path):
    v = progress.view(_installed(tmp_path, "compatible"), dummy_config())
    assert [i["id"] for i in v["items"]][1] == "compatible"
    assert set(EXPRESS_ITEMS) == set(progress.ACKABLE)


def test_suggestion_stays_in_the_band_list(tmp_path):
    cfg = dummy_config()
    cfg.bands = [b for b in cfg.bands if b.name == "40m"]
    assert progress.suggest(cfg) == {"hz": 7_150_000, "mode": "USB"}
    cfg.bands = []
    assert progress.suggest(cfg) is None
    assert progress.outside(cfg) == 10_000_000


def test_callsign_and_alerts_count_when_already_set(tmp_path):
    cfg = dummy_config()
    cfg.journal.callsign, cfg.supervisor.notify_url = "F4ABC", "https://ntfy.example/abc"
    done = {i["id"]: i["done"] for i in progress.view(_installed(tmp_path), cfg)["items"]}
    assert done["callsign"] and done["alerts"] and not done["bands"]


def test_challenges_are_recorded_once_and_cannot_be_acked(tmp_path):
    cfg = dummy_config()
    _installed(tmp_path)
    assert progress.record(tmp_path, "stop", cfg, DAY) is True
    assert progress.record(tmp_path, "stop", cfg, DAY) is False
    assert progress.record(tmp_path, "nimporte", cfg, DAY) is False
    assert progress.ack(tmp_path, "challenges", cfg, DAY) is False
    assert progress.view(tmp_path, cfg)["challenges"]["stop"] is True


def test_list_finishes_when_everything_is_done_then_nothing_is_shown(tmp_path):
    cfg = dummy_config()
    _installed(tmp_path)
    for item in ("bands", "callsign", "rig_tot", "alerts", "app", "remote"):
        assert progress.ack(tmp_path, item, cfg, DAY)
    assert progress.view(tmp_path, cfg) is not None              # défis pas faits : la liste reste
    for kind in ("first_tx", "stop", "close", "band"):
        progress.record(tmp_path, kind, cfg, DAY)
    assert progress.view(tmp_path, cfg) is None
    assert reminder.read(tmp_path)["finished"] == DAY.isoformat()
    assert progress.ack(tmp_path, "bands", cfg, DAY) is True     # sans effet, sans erreur


def test_the_weekly_reminder_keeps_working_with_the_new_fields(tmp_path):
    cfg = dummy_config()
    _installed(tmp_path, "compatible")
    progress.record(tmp_path, "first_tx", cfg, DAY)
    assert reminder.status(tmp_path, DAY) is not None


@pytest.mark.parametrize("message", [{"cmd": "express", "action": "ack", "item": "challenges"},
                                     {"cmd": "express", "action": "ack"},
                                     {"cmd": "express", "action": "view", "item": "bands"},
                                     {"cmd": "express", "action": "toggle"}])
def test_command_is_a_closed_list(message):
    with pytest.raises(ProtocolError):
        parse_command(json.dumps(message))


# ---------------------------------------------------------------------------- dans la passerelle

def _express(client):
    return [m for m in client.messages if m.get("type") == "express"]


def test_operator_session_records_first_tx_and_the_three_challenges(tmp_path):
    async def scenario(fake):
        async with station(fake) as st:
            st.ctrl.config.supervisor.state_dir = str(_installed(tmp_path))
            phone = await connect(st, "phone")
            await until(lambda: _express(phone))
            assert _express(phone)[-1]["first_tx"] is False
            fake.freq = 14_200_000
            await phone.say(cmd="toggle", id=1)
            assert phone.result(1)["ok"]
            await until(lambda: _express(phone)[-1]["first_tx"])
            await phone.say(cmd="stop", id=2)                     # défi 1 : STOP pendant SA propre émission
            await until(lambda: _express(phone)[-1]["challenges"]["stop"])
            assert fake.ptt == 0
            fake.freq = 10_000_000
            await phone.say(cmd="toggle", id=3)                   # défi 3 : refus hors des bandes
            assert phone.result(3)["reason"] == "out_of_band" and fake.ptt == 0
            await until(lambda: _express(phone)[-1]["challenges"]["band"])
            fake.freq = 14_200_000
            await phone.say(cmd="toggle", id=4)
            await until(lambda: st.ctrl.snapshot().state == "TX")
            await phone.session.close()                           # défi 2 : connexion fermée pendant SON émission
            await until(lambda: fake.ptt == 0)
            await until(lambda: reminder.read(tmp_path)["challenges"].get("close"))
            again = await connect(st, "phone")
            await until(lambda: _express(again))
            assert _express(again)[-1]["challenges"] == {"stop": True, "close": True, "band": True}
            done = {i["id"]: i["done"] for i in _express(again)[-1]["items"]}
            assert done["challenges"] is True
            await again.say(cmd="express", id=5, action="ack", item="bands")
            assert again.result(5)["ok"] and again.result(5)["express"]["items"][0]["done"] is True
    run(scenario)


def test_stop_without_own_transmission_is_not_a_challenge(tmp_path):
    async def scenario(fake):
        async with station(fake) as st:
            st.ctrl.config.supervisor.state_dir = str(_installed(tmp_path))
            phone = await connect(st, "phone")
            await until(lambda: _express(phone))
            await phone.say(cmd="stop", id=1)
            assert phone.result(1)["ok"]
            await asyncio.sleep(0.1)
            assert not reminder.read(tmp_path).get("challenges")
    run(scenario)


def test_nothing_without_an_express_installation(tmp_path):
    async def scenario(fake):
        async with station(fake) as st:
            st.ctrl.config.supervisor.state_dir = str(tmp_path / "vide")
            phone = await connect(st, "phone")
            await phone.say(cmd="express", id=1, action="view")
            assert phone.result(1)["ok"] and phone.result(1)["express"] is None
            await phone.say(cmd="express", id=2, action="ack", item="bands")
            assert phone.result(2)["reason"] == "express_unavailable"
            await asyncio.sleep(0.3)
            assert _express(phone) == []
    run(scenario)


def test_nothing_for_a_visitor(tmp_path):
    async def scenario(fake):
        async with station(fake) as st:
            st.ctrl.config.supervisor.state_dir = str(_installed(tmp_path))
            visitor = await connect(st, "guest", role="listener")
            await visitor.say(cmd="express", id=3, action="view")
            await asyncio.sleep(0.3)
            assert _express(visitor) == [] and not visitor.result(3)["ok"]
    run(scenario)
