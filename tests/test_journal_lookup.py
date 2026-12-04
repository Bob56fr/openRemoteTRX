# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Annuaires du journal (lot J4) : HamQTH et QRZ.com par un faux urlopen (aucun accès à Internet), journal.key, cache."""
from __future__ import annotations

import asyncio
import io
import json
import os
import urllib.parse

import pytest

from trxstation.journal import keyfile, lookup
from trxstation.journal.service import JournalService

from test_journal_module import Clock, FakeBus, _cfg

HQ = "https://www.hamqth.com"
HQ_LOGIN = f'<?xml version="1.0"?><HamQTH version="2.8" xmlns="{HQ}"><session><session_id>SID1</session_id></session></HamQTH>'
HQ_BADLOGIN = f'<?xml version="1.0"?><HamQTH xmlns="{HQ}"><session><error>Wrong user name or password</error></session></HamQTH>'
HQ_EXPIRED = f'<?xml version="1.0"?><HamQTH xmlns="{HQ}"><session><error>Session does not exist or expired</error></session></HamQTH>'
HQ_NOTFOUND = f'<?xml version="1.0"?><HamQTH xmlns="{HQ}"><session><error>Callsign not found</error></session></HamQTH>'
HQ_FOUND = (f'<?xml version="1.0"?><HamQTH xmlns="{HQ}"><search><callsign>ea8xyz</callsign><nick>Juan</nick>'
            '<qth>Santa Cruz</qth><country>Canary Islands</country><adif>29</adif><itu>36</itu><cq>33</cq>'
            '<grid>il18</grid><adr_name>Juan Perez</adr_name><adr_street1>Calle 1</adr_street1><lotw>Y</lotw>'
            '<eqsl>N</eqsl><email>juan@example.org</email><utc_offset>0</utc_offset></search></HamQTH>')
QZ = "http://xmldata.qrz.com"
QZ_LOGIN = f'<?xml version="1.0"?><QRZDatabase xmlns="{QZ}"><Session><Key>K1</Key><SubExp>non-subscriber</SubExp></Session></QRZDatabase>'
QZ_BADLOGIN = f'<?xml version="1.0"?><QRZDatabase xmlns="{QZ}"><Session><Error>Username/password incorrect</Error></Session></QRZDatabase>'
QZ_FOUND = (f'<?xml version="1.0"?><QRZDatabase xmlns="{QZ}"><Callsign><call>EA8XYZ</call><fname>Juan Carlos</fname>'
            '<name>Perez</name><addr1>Calle 1</addr1><addr2>La Laguna</addr2><country>Canary Islands</country>'
            '<grid>IL18rk</grid><qslmgr>via bureau</qslmgr><lotw>1</lotw><eqsl>1</eqsl></Callsign>'
            '<Session><Key>K1</Key></Session></QRZDatabase>')
QZ_NOTFOUND = f'<?xml version="1.0"?><QRZDatabase xmlns="{QZ}"><Session><Key>K1</Key><Error>Not found: ZZ9ZZ</Error></Session></QRZDatabase>'


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeNet:
    """Faux urlopen : `answers(host, params)` donne le texte XML ; garde chaque requête (sans jamais l'afficher)."""

    def __init__(self, answers) -> None:
        self.answers, self.calls = answers, []

    def __call__(self, req, timeout=None):
        url = urllib.parse.urlsplit(req.full_url)
        params = dict(urllib.parse.parse_qsl(url.query))
        self.calls.append((url.netloc, params))
        text = self.answers(url.netloc, params)
        if isinstance(text, Exception):
            raise text
        return Resp(text.encode("utf-8"))


def test_hamqth_card_keeps_only_qso_fields_and_renews_an_expired_session():
    state = {"expired": True}

    def answers(host, p):
        if "u" in p:
            return HQ_LOGIN
        if state["expired"]:
            state["expired"] = False
            return HQ_EXPIRED
        return HQ_FOUND if p["callsign"] == "EA8XYZ" else HQ_NOTFOUND

    net = FakeNet(answers)
    d = lookup.HamQth("F4XYZ", "secret", net)
    card = d.fetch("EA8XYZ")
    assert card == {"name": "Juan Perez", "qth": "Santa Cruz", "gridsquare": "il18", "country": "Canary Islands",
                    "dxcc": "29", "cqz": "33", "ituz": "36", "utc_offset": "0", "lotw": "Y", "eqsl": "N"}
    assert "email" not in json.dumps(card) and "Calle" not in json.dumps(card)     # ni courriel ni adresse
    assert [p.get("u") for _, p in net.calls].count("F4XYZ") == 2                  # session renouvelée une fois
    assert d.fetch("ZZ9ZZ") is None
    with pytest.raises(lookup.LookupFailed) as e:
        lookup.HamQth("F4XYZ", "faux", FakeNet(lambda h, p: HQ_BADLOGIN)).fetch("EA8XYZ")
    assert e.value.kind == "auth" and "faux" not in str(e.value)
    with pytest.raises(lookup.LookupFailed) as e:
        lookup.HamQth("F4XYZ", "x", FakeNet(lambda h, p: OSError("réseau"))).fetch("EA8XYZ")
    assert e.value.kind == "network"
    with pytest.raises(lookup.LookupFailed) as e:
        lookup.HamQth("F4XYZ", "x", FakeNet(lambda h, p: "<pas du xml")).fetch("EA8XYZ")
    assert e.value.kind == "format"


def test_qrz_card_and_the_merge_follows_the_priority():
    def answers(host, p):
        if "username" in p:
            return QZ_LOGIN
        return QZ_FOUND if p["callsign"] == "EA8XYZ" else QZ_NOTFOUND

    q = lookup.Qrz("F4XYZ", "secret", FakeNet(answers))
    card = q.fetch("EA8XYZ")
    assert card == {"name": "Juan Carlos Perez", "qth": "La Laguna", "gridsquare": "IL18rk", "country": "Canary Islands",
                    "qsl_via": "via bureau", "lotw": "Y", "eqsl": "Y"}
    assert q.fetch("ZZ9ZZ") is None
    with pytest.raises(lookup.LookupFailed) as e:
        lookup.Qrz("F4XYZ", "x", FakeNet(lambda h, p: QZ_BADLOGIN)).fetch("EA8XYZ")
    assert e.value.kind == "auth"
    fields, origin = lookup.merge(["hamqth", "qrz"], {"hamqth": {"name": "A", "qth": ""}, "qrz": {"name": "B", "qth": "Q"}})
    assert fields == {"name": "A", "qth": "Q"} and origin == {"name": "hamqth", "qth": "qrz"}


def test_journal_key_is_a_closed_json_and_never_world_readable(tmp_path):
    p = tmp_path / "journal.key"
    assert keyfile.read(p) == {}
    p.write_text(keyfile.dumps({"hamqth": {"user": " F4XYZ ", "password": "s3cret"}}), encoding="utf-8")
    if os.name == "posix":
        os.chmod(p, 0o640)
    assert keyfile.read(p) == {"hamqth": {"user": "F4XYZ", "password": "s3cret"}}
    for bad in ('[]', '{"qrz": {"user": "F4XYZ"}}', '{"qrz": {"user": "", "password": "x"}}', "{"):
        with pytest.raises(keyfile.KeyFileError):
            keyfile.parse(bad)
    assert keyfile.parse('{"autre": 1}') == {}
    if os.name == "posix":
        os.chmod(p, 0o644)
        with pytest.raises(keyfile.KeyFileError):
            keyfile.read(p)
    assert keyfile.key_path(tmp_path / "station.toml") == p


def _svc(tmp_path, answers, *, accounts=None, lookup_order=("hamqth", "qrz")):
    cfg = _cfg(tmp_path)
    cfg.journal.lookup = list(lookup_order)
    key = tmp_path / "journal.key"
    if accounts is not None:
        key.write_text(keyfile.dumps(accounts), encoding="utf-8")
        if os.name == "posix":
            os.chmod(key, 0o600)
    clock, bus, net = Clock(), FakeBus(), FakeNet(answers)
    svc = JournalService(cfg, bus, clock=clock, key_file=key, opener=net)
    svc.open_stores()
    return svc, clock, bus, net


async def _lookup(svc, args, wait=True):
    r = await svc.on_call({"action": "lookup", "args": args, "client": "phone", "operator": "BOB"})
    if wait:
        while svc._lookup_tasks:
            await asyncio.gather(*list(svc._lookup_tasks))
    return r


def test_lookup_answers_at_once_then_pushes_the_card_and_serves_it_from_the_cache(tmp_path):
    def answers(host, p):
        if "hamqth" in host:
            return HQ_LOGIN if "u" in p else HQ_FOUND
        return QZ_LOGIN if "username" in p else QZ_FOUND

    svc, clock, bus, net = _svc(tmp_path, answers, accounts={"hamqth": {"user": "F4XYZ", "password": "a"},
                                                             "qrz": {"user": "F4XYZ", "password": "b"}})

    async def scenario():
        first = await _lookup(svc, {"activity": "ra", "call": "ea8xyz/p"})
        assert first["pending"] is True and first["found"] is False and first["call_key"] == "EA8XYZ"
        pushed = [m for m in bus.messages if m["kind"] == "lookup"]
        assert len(pushed) == 1 and pushed[0]["scope"] == "operators"
        card = pushed[0]["card"]
        assert card["fields"]["name"] == "Juan Perez" and card["sources"]["name"] == "hamqth"
        assert card["fields"]["qsl_via"] == "via bureau" and card["sources"]["qsl_via"] == "qrz"
        assert "a" not in json.dumps(card["problems"]) and card["problems"] == []
        n = len(net.calls)
        again = await _lookup(svc, {"activity": "ra", "call": "EA8XYZ"})
        assert again["pending"] is False and again["found"] and len(net.calls) == n       # cache
        clock.t += 31 * 24 * 3600                                                         # cache périmé : relu
        stale = await _lookup(svc, {"activity": "ra", "call": "EA8XYZ"})
        assert stale["pending"] is True and stale["found"] and len(net.calls) > n
        await svc.tick()                                                                  # purge des vieilles fiches
        assert svc.stores["ra"].lookup_get("EA8XYZ", "hamqth") is not None
    asyncio.run(scenario())


def test_lookup_without_accounts_or_with_refused_ones_says_why_and_pauses(tmp_path):
    svc, clock, bus, net = _svc(tmp_path, lambda h, p: HQ_BADLOGIN)

    async def scenario():
        r = await _lookup(svc, {"activity": "ra", "call": "EA8XYZ"})
        assert r["problems"] == [{"source": "*", "kind": "nokey"}] and r["pending"] is False and net.calls == []
        svc.key_file.write_text(keyfile.dumps({"hamqth": {"user": "F4XYZ", "password": "faux"}}), encoding="utf-8")
        if os.name == "posix":
            os.chmod(svc.key_file, 0o600)
        clock.t += 31
        await _lookup(svc, {"activity": "ra", "call": "EA8XYZ"})
        r = await _lookup(svc, {"activity": "ra", "call": "EA8XYZ"})
        assert r["problems"] == [{"source": "hamqth", "kind": "auth"}] and r["pending"] is False
        assert len(net.calls) == 1                                                         # en pause : rien de plus
        svc.key_file.write_text("{", encoding="utf-8")
        clock.t += 31
        r = await _lookup(svc, {"activity": "ra", "call": "EA8XYZ"})
        assert r["problems"] == [{"source": "*", "kind": "keyfile"}]
    asyncio.run(scenario())


def test_lookup_not_found_is_kept_a_day_and_cb_never_asks(tmp_path):
    def answers(host, p):
        return HQ_LOGIN if "u" in p else HQ_NOTFOUND

    svc, clock, bus, net = _svc(tmp_path, answers, accounts={"hamqth": {"user": "F4XYZ", "password": "a"}},
                                lookup_order=("hamqth",))
    svc.jc.cb = True
    svc.stores.clear()
    svc.open_stores()

    async def scenario():
        await _lookup(svc, {"activity": "ra", "call": "ZZ9ZZ"})
        n = len(net.calls)
        r = await _lookup(svc, {"activity": "ra", "call": "ZZ9ZZ"})
        assert r["found"] is False and r["pending"] is False and len(net.calls) == n
        clock.t += 25 * 3600
        r = await _lookup(svc, {"activity": "ra", "call": "ZZ9ZZ"})
        assert r["pending"] is True
        cb = await _lookup(svc, {"activity": "cb", "call": "14 XY 001"})
        assert cb["found"] is False and cb["pending"] is False
    asyncio.run(scenario())
