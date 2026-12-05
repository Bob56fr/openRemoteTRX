# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Destinations du journal (lot J6) : fiches de journal.key, ADIF par UDP (vraie socket locale), Wavelog / Cloudlog
par un faux urlopen (aucun accès à Internet), file d'envoi du module, menu 5.7 de la console."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import urllib.error
import urllib.parse

import pytest

from trxstation.journal import destinations as dm, keyfile
from trxstation.journal.service import JournalService

from test_journal_lookup import Resp
from test_journal_module import Clock, FakeBus, _cfg


def _udp_server():
    srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    srv.bind(("127.0.0.1", 0))
    srv.settimeout(3.0)
    return srv, srv.getsockname()[1]


def _closed_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class FakeWavelog:
    """Faux urlopen d'un Wavelog : `rights` de la clé, réponse de api/qso ; garde chaque requête."""

    def __init__(self, rights="rw", qso=(201, {"status": "created"}), stations=None) -> None:
        self.rights, self.qso, self.calls = rights, qso, []
        self.stations = stations if stations is not None else [
            {"station_id": "3", "station_profile_name": "Maison", "station_callsign": "F4XYZ",
             "station_gridsquare": "IN87", "station_active": "1"}]

    def __call__(self, req, timeout=None):
        path = urllib.parse.urlsplit(req.full_url).path
        body = json.loads(req.data) if req.data else None
        self.calls.append((req.get_method(), path, body))
        if "/api/auth/" in path:
            if self.rights is None:
                return Resp(b"<auth><status>Key Invalid - either not found or disabled</status></auth>")
            return Resp(f"<auth><status>Valid</status><rights>{self.rights}</rights></auth>".encode())
        if "/api/station_info/" in path:
            return Resp(json.dumps(self.stations).encode())
        code, answer = self.qso
        if code >= 400:
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, Resp(json.dumps(answer).encode()))
        return Resp(json.dumps(answer).encode())


UDP = {"id": "log4om-1", "software": "log4om", "activity": "ra", "enabled": True, "host": "127.0.0.1", "port": 2240}
WL = {"id": "wavelog-1", "software": "wavelog", "activity": "ra", "enabled": True, "url": "https://log.example.org/",
      "key": "wl123", "station_id": 3}


def test_destinations_are_checked_and_kept_in_journal_key_next_to_the_accounts(tmp_path):
    ds = dm.parse([UDP, WL])
    assert ds[0].kind == "adif_udp" and ds[0].label == "Log4OM (127.0.0.1:2240)"
    assert ds[1].url == "https://log.example.org" and ds[1].label == "Wavelog (https://log.example.org)"
    assert "wl123" not in ds[1].label
    assert dm.clean_url("log.example.org/index.php/") == "https://log.example.org"
    for bad in ([{**UDP, "port": 0}], [{**UDP, "host": "pc maison"}], [{**WL, "activity": "cb"}],
                [{**WL, "key": ""}], [{**WL, "station_id": 0}], [{**WL, "url": "ftp://x"}], [UDP, UDP],
                [{**UDP, "mot": 1}], [{**UDP, "software": "n1mm"}], [UDP] * 9, {"id": "x"}):
        with pytest.raises(dm.DestError):
            dm.parse(bad)
    assert dm.new_id("log4om", ["log4om-1"]) == "log4om-2" and dm.new_id("adif_udp", []) == "adif-udp-1"
    p = tmp_path / "journal.key"
    acc = {"hamqth": {"user": "F4XYZ", "password": "s"}}
    p.write_text(keyfile.dumps(acc, ds), encoding="utf-8")
    if os.name == "posix":
        os.chmod(p, 0o600)
    assert keyfile.read_all(p) == (acc, ds) and keyfile.read(p) == acc
    p.write_text(json.dumps({"destinations": [{**UDP, "port": "x"}]}), encoding="utf-8")
    with pytest.raises(keyfile.KeyFileError):
        keyfile.read_all(p)
    assert keyfile.read_all(tmp_path / "absent.key") == ({}, [])


def test_adif_udp_reaches_the_pc_and_a_closed_port_is_seen():
    srv, port = _udp_server()
    try:
        d = dm.check(dm.Destination("log4om-1", "log4om", host="127.0.0.1", port=port))
        q = {**dm.test_qso(1_700_000_000_000, callsign="F4XYZ", locator="IN87kq"), "id": "a" * 32}
        assert dm.send(d, q, wait_s=0.3) == "sent"
        data = srv.recv(4096).decode("utf-8")
        assert data.startswith("<CALL:4>TEST ") and data.endswith("<EOR>") and "<STATION_CALLSIGN:5>F4XYZ" in data
        assert "<FREQ:4>14.2" in data and "<APP_OPENREMOTETRX_QSO_ID:32>" + "a" * 32 in data
    finally:
        srv.close()
    with pytest.raises(dm.DeliveryFailed) as exc:
        dm.send_udp("127.0.0.1", _closed_port(), b"<EOR>", wait_s=1.0)
    assert exc.value.kind == "network"
    with pytest.raises(dm.DeliveryFailed):
        dm.send_udp("nom-qui-n-existe-pas.invalid", 2240, b"<EOR>", wait_s=0.2)


def test_wavelog_key_rights_station_profiles_and_answers():
    url = "https://log.example.org"
    net = FakeWavelog()
    assert dm.wavelog_auth(url, "k", net) == "rw"
    assert net.calls[0][1] == "/index.php/api/auth/k"
    assert dm.wavelog_stations(url, "k", net) == [{"id": 3, "name": "Maison", "callsign": "F4XYZ",
                                                   "gridsquare": "IN87", "active": True}]
    for rights, msg in (("r", "readonly"), (None, "clé refusée")):
        with pytest.raises(dm.DeliveryFailed) as exc:
            dm.wavelog_auth(url, "k", FakeWavelog(rights=rights))
        assert exc.value.kind == "auth" and str(exc.value) == msg
    d = dm.parse([WL])[0]
    q = {**dm.test_qso(1_700_000_000_000, callsign="F4XYZ"), "id": "b" * 32}
    net = FakeWavelog()
    assert dm.send(d, q, opener=net) == "created"
    method, path, body = net.calls[-1]
    assert (method, path) == ("POST", "/index.php/api/qso")
    assert body["key"] == "wl123" and body["station_profile_id"] == "3" and body["type"] == "adif"
    assert body["string"].startswith("<CALL:4>TEST") and "STATION_CALLSIGN" not in body["string"]
    assert dm.send(d, q, opener=FakeWavelog(qso=(201, {"status": "abort", "reason": "Duplicate QSO"}))) == "duplicate"
    for answer, kind in (((400, {"status": "failed", "reason": "wrong mode"}), "rejected"),
                         ((401, {"status": "failed", "reason": "missing api key"}), "auth"),
                         ((500, {}), "network")):
        with pytest.raises(dm.DeliveryFailed) as exc:
            dm.send(d, q, opener=FakeWavelog(qso=answer))
        assert exc.value.kind == kind


def _svc(tmp_path, dests, net=None):
    cfg = _cfg(tmp_path)
    cfg.journal.cb = True
    key = tmp_path / "journal.key"
    key.write_text(keyfile.dumps({}, dm.parse(dests)), encoding="utf-8")
    if os.name == "posix":
        os.chmod(key, 0o600)
    clock, bus = Clock(), FakeBus()
    svc = JournalService(cfg, bus, clock=clock, key_file=key, opener=net)
    svc.open_stores()
    svc.freq, svc.mode = 14_200_000, "USB"
    return svc, clock


async def _save(svc, call, activity="ra", validate=True):
    r = await svc.on_call({"action": "save", "client": "phone", "operator": "BOB",
                           "args": {"activity": activity, "fields": {"call": call}, "validate": validate}})
    return r["qso"]


async def _drain(svc):
    while svc._send_task is not None and not svc._send_task.done():
        await svc._send_task


def test_validated_qsos_go_to_each_destination_once_and_wait_while_the_pc_is_off(tmp_path, monkeypatch):
    monkeypatch.setattr(dm, "UDP_FIRST_WAIT_S", 0.5)
    monkeypatch.setattr(dm, "UDP_NEXT_WAIT_S", 0.1)
    srv, port = _udp_server()
    net = FakeWavelog()
    svc, clock = _svc(tmp_path, [{**UDP, "port": port}, WL, {**UDP, "id": "cb-1", "activity": "cb", "port": port,
                                                             "enabled": False}], net)

    async def scenario():
        q1 = await _save(svc, "EA8XYZ")
        draft = await _save(svc, "DL1ABC", validate=False)            # brouillon : rien n'est envoyé
        await _drain(svc)
        got = srv.recv(4096).decode("utf-8")
        assert "<CALL:6>EA8XYZ" in got and q1["id"] in got
        assert [c[1] for c in net.calls] == ["/index.php/api/qso"] and q1["id"] in net.calls[0][2]["string"]
        s = svc.stores["ra"]
        assert s.outbox_counts() == {"log4om-1": {"sent": 1}, "wavelog-1": {"sent": 1}}
        assert draft["id"] not in json.dumps(s.outbox_counts())
        # correction après l'envoi : pas de second envoi
        await svc.on_call({"action": "save", "client": "phone", "operator": "BOB",
                           "args": {"activity": "ra", "id": q1["id"], "revision": q1["revision"] + 0,
                                    "fields": {"name": "Juan"}}})
        await _drain(svc)
        assert len(net.calls) == 1
        # QSO CB : la destination CB est désactivée, rien en file ; le Wavelog ne reçoit jamais de CB
        svc.freq = 27_430_000
        await _save(svc, "14AT001", activity="cb")
        await _drain(svc)
        assert svc.stores["cb"].outbox_counts() == {} and len(net.calls) == 1
        svc.freq = 14_200_000
        # PC éteint (port fermé) : le QSO attend, l'état le dit, il repart plus tard
        srv.close()
        q2 = await _save(svc, "G4AAA")
        await _drain(svc)
        status = json.loads((svc.folder / "destinations.json").read_text(encoding="utf-8"))["destinations"]
        assert status["log4om-1"]["pending"] == 1 and status["log4om-1"]["last_error"] == "network"
        assert status["wavelog-1"]["sent"] == 2 and "wl123" not in json.dumps(status)
        row = svc.stores["ra"].conn.execute("SELECT tries, next_try_ms FROM outbox WHERE qso_id = ? AND "
                                            "destination = 'log4om-1'", (q2["id"],)).fetchone()
        assert row["tries"] == 1 and row["next_try_ms"] == int((clock.t + 30) * 1000)
        srv2 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        srv2.bind(("127.0.0.1", port))
        srv2.settimeout(3.0)
        try:
            await svc.send_pending()                                      # pas encore l'heure : rien
            assert svc.stores["ra"].outbox_counts()["log4om-1"] == {"sent": 1, "pending": 1}
            clock.t += 31
            await svc.send_pending()
            assert "<CALL:5>G4AAA" in srv2.recv(4096).decode("utf-8")
            assert svc.stores["ra"].outbox_counts()["log4om-1"] == {"sent": 2}
        finally:
            srv2.close()

    asyncio.run(scenario())


def test_a_qso_refused_by_the_service_is_not_retried_and_a_deleted_one_is_skipped(tmp_path):
    net = FakeWavelog(qso=(400, {"status": "failed", "reason": "wrong mode"}))
    svc, clock = _svc(tmp_path, [WL], net)

    async def scenario():
        await _save(svc, "EA8XYZ")
        await _drain(svc)
        assert svc.stores["ra"].outbox_counts() == {"wavelog-1": {"failed": 1}}
        clock.t += 3600
        await svc.send_pending()
        assert len(net.calls) == 1
        net.qso = (500, {})
        q = await _save(svc, "G4AAA")
        await _drain(svc)
        await svc.on_call({"action": "delete", "client": "phone", "operator": "BOB",
                           "args": {"activity": "ra", "id": q["id"], "revision": q["revision"]}})
        clock.t += 3600
        await svc.send_pending()
        assert svc.stores["ra"].outbox_counts()["wavelog-1"] == {"failed": 1, "skipped": 1}

    asyncio.run(scenario())


# --------------------------------------------------------------------------- console, menu 5.7 choix 7

def test_console_adds_tests_disables_and_deletes_destinations(tmp_path, monkeypatch):
    from test_console_tools import make, write_config
    write_config(tmp_path)
    key = tmp_path / "etc" / "journal.key"
    key.write_text(keyfile.dumps({"qrz": {"user": "F4XYZ", "password": "p"}}), encoding="utf-8")
    if os.name == "posix":
        os.chmod(key, 0o600)

    def install(con):
        def fake(draft, path, **kw):
            shutil.copyfile(draft, path)
            return 0
        con._install_file = fake

    srv, port = _udp_server()
    monkeypatch.setattr(dm, "UDP_FIRST_WAIT_S", 0.3)
    try:
        con, _, out = make(tmp_path, answers=["7", "1", "1", "127.0.0.1", str(port), "o", "", ""])
        install(con)
        con.logbook()
        assert "<CALL:4>TEST" in srv.recv(4096).decode("utf-8")
    finally:
        srv.close()
    text = "\n".join(out)
    assert "ADIF_MESSAGE" in text and f"port {port}" in text and "QSO TEST" in text
    acc, ds = keyfile.read_all(key)
    assert acc == {"qrz": {"user": "F4XYZ", "password": "p"}}                 # comptes gardés
    assert [(d.id, d.software, d.host, d.port) for d in ds] == [("log4om-1", "log4om", "127.0.0.1", port)]

    net = FakeWavelog()
    real_auth, real_st = dm.wavelog_auth, dm.wavelog_stations
    monkeypatch.setattr(dm, "wavelog_auth", lambda url, k: real_auth(url, k, net))
    monkeypatch.setattr(dm, "wavelog_stations", lambda url, k: real_st(url, k, net))
    con, _, out = make(tmp_path, answers=["7", "1", "3", "log.example.org", "cle-secrete", "n", "", ""])
    install(con)
    con.logbook()
    assert "cle-secrete" not in "\n".join(out)
    ds = keyfile.read_all(key)[1]
    assert [(d.id, d.url, d.key, d.station_id) for d in ds][1] == ("wavelog-1", "https://log.example.org",
                                                                   "cle-secrete", 3)
    monkeypatch.setattr(dm, "wavelog_auth", lambda url, k: real_auth(url, k, FakeWavelog(rights="r")))
    con, _, out = make(tmp_path, answers=["7", "1", "4", "cl.example.org", "k2", "", ""])
    install(con)
    con.logbook()
    assert any("lecture seule" in line for line in out) and len(keyfile.read_all(key)[1]) == 2

    con, _, out = make(tmp_path, answers=["7", "3", "1", "", ""])           # désactiver Log4OM
    install(con)
    con.logbook()
    assert keyfile.read_all(key)[1][0].enabled is False
    con, _, out = make(tmp_path, answers=["7", "5", "1", "192.168.0.50", "", "n", "", ""])   # modifier Log4OM
    install(con)
    con.logbook()
    d0 = keyfile.read_all(key)[1][0]
    assert (d0.id, d0.host, d0.port, d0.enabled) == ("log4om-1", "192.168.0.50", port, False)   # port et état gardés
    assert any("modifiée" in line for line in out)
    con, _, out = make(tmp_path, answers=["7", "5", "2", "", "", "n", "", ""])          # Wavelog : tout gardé
    install(con)
    con.logbook()
    d1 = keyfile.read_all(key)[1][1]
    assert (d1.id, d1.url, d1.key, d1.station_id) == ("wavelog-1", "https://log.example.org", "cle-secrete", 3)
    con, _, out = make(tmp_path, answers=["7", "4", "2", "o", "", ""])      # supprimer Wavelog
    install(con)
    con.logbook()
    assert [d.id for d in keyfile.read_all(key)[1]] == ["log4om-1"]
    assert any("Log4OM (192.168.0.50:" in line and "désactivée" in line for line in out)
    con, _, out = make(tmp_path, answers=["4", "1", ""])                    # compte effacé : destinations gardées
    install(con)
    con.logbook()
    assert keyfile.read_all(key) == ({}, keyfile.read_all(key)[1]) and [d.id for d in keyfile.read_all(key)[1]] == [
        "log4om-1"]
