# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Surveillance des journaux Certificate Transparency par la station (lot R5) : un certificat du nom de la station
pour une autre clé ferme le tunnel jusqu'au menu 4.7 ; le service injoignable ne ferme rien. Jamais le vrai service."""
from __future__ import annotations

import asyncio
import io
import json
import sys
import urllib.parse
from pathlib import Path

import pytest

pytest.importorskip("cryptography")
sys.path.insert(0, str(Path(__file__).parent))

from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

from test_remoteaccess import IDENT, NOW, _console_ready, identity_in, sign_for  # noqa: E402
from trxstation.errors import codes  # noqa: E402
from trxstation.remoteaccess import ctwatch  # noqa: E402
from trxstation.remoteaccess import protocol as p  # noqa: E402
from trxstation.remoteaccess import tunnel  # noqa: E402
from trxstation.remoteaccess.tunnel import RemoteAccess  # noqa: E402

NAME = f"{IDENT}.acces.rf-diy.com"
OTHER = "b" * 64


def issuance(pin: str, names=(NAME,), ident="1"):
    return {"id": ident, "dns_names": list(names), "pubkey_sha256": pin, "not_before": "2026-12-31T10:00:00Z",
            "not_after": "2027-03-31T10:00:00Z", "revoked": False}


def own_pin(identity) -> str:
    return ctwatch.normalize_pin(identity.tls_key_pin())


def registered(tmp_path):
    identity = identity_in(tmp_path)
    identity.save_certificate(sign_for(identity, NAME), IDENT)
    return identity


class Clock:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


def remote(identity, fetch, clock=None, alerts=None):
    r = RemoteAccess(identity, relay="essai.invalid", version="0.517.0", clock=clock or (lambda: NOW), ct_fetch=fetch,
                     alert=(lambda code, **f: alerts.append((code, f))) if alerts is not None else None)
    r.ident = IDENT
    return r


# ---------------------------------------------------------------- calculs purs

def test_names_pins_and_foreign_certificates():
    assert ctwatch.normalize_pin("AB:" * 31 + "AB") == "ab" * 32 and ctwatch.normalize_pin("xyz") == ""
    assert ctwatch.covers(NAME, NAME) and ctwatch.covers("*.acces.rf-diy.com", NAME)
    assert not ctwatch.covers("*.rf-diy.com", NAME) and not ctwatch.covers("autre.acces.rf-diy.com", NAME)
    known = {"a" * 64}
    found = ctwatch.foreign_certificates([issuance("a" * 64), issuance(OTHER, ident="2"),
                                          issuance(OTHER, names=("tunnel.acces.rf-diy.com",), ident="3"),
                                          issuance(OTHER, names=("*.acces.rf-diy.com",), ident="4")], NAME, known)
    assert [f["id"] for f in found] == ["2", "4"]                    # joker compris, autre nom ignoré
    assert found[0]["empreinte"] == ":".join(["BB"] * 32) and found[0]["debut"].startswith("2026-12-31")
    for bad in ({"not": "a list"}, [issuance("")], [{"id": "1"}]):
        with pytest.raises(ValueError):
            ctwatch.foreign_certificates(bad, NAME, known)          # illisible : vérification ratée, rien de fermé


def test_issuances_are_read_page_by_page():
    pages = [[issuance("a" * 64, ident="10"), issuance("a" * 64, ident="11")], [issuance("a" * 64, ident="12")], []]
    seen = []

    def opener(request, timeout):
        seen.append(urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query))
        assert request.get_header("User-agent").startswith("openRemoteTRX/0.517.0") and timeout == ctwatch.TIMEOUT_S
        return io.BytesIO(json.dumps(pages[len(seen) - 1]).encode())
    got = ctwatch.fetch_issuances(NAME, version="0.517.0", opener=opener)
    assert [i["id"] for i in got] == ["10", "11", "12"]
    assert seen[0] == {"domain": [NAME], "match_wildcards": ["true"], "expand": ["dns_names"]}
    assert seen[1]["after"] == ["11"] and seen[2]["after"] == ["12"]
    with pytest.raises(ValueError):
        ctwatch.fetch_issuances(NAME, opener=lambda r, timeout: io.BytesIO(b'{"code": "rate_limited"}'))


# ---------------------------------------------------------------- station

def test_own_certificates_pass_and_the_check_is_in_the_state_file(tmp_path):
    identity = registered(tmp_path)
    r = remote(identity, lambda name: [issuance(own_pin(identity))])
    assert asyncio.run(r.check_ct()) == "ok"
    state = identity.read_state()
    assert state["ct_surveillance"] is True and state["ct_verifie"].startswith("2027-01-15") and state["ct_etrangers"] == []
    assert r.ct.due_in(NOW) == ctwatch.CHECK_EVERY_S                    # prochaine vérification demain


def test_former_key_of_the_station_is_never_foreign(tmp_path):
    identity = registered(tmp_path)
    old = ctwatch.CtWatch(identity.folder)
    old.remember("c" * 64)                                             # clé d'une CSR précédente
    r = remote(identity, lambda name: [issuance("c" * 64), issuance(own_pin(identity), ident="2")])
    assert asyncio.run(r.check_ct()) == "ok"


def test_foreign_key_closes_the_tunnel_until_the_operator_reopens_it(tmp_path):
    identity = registered(tmp_path)
    alerts, connections = [], []
    r = remote(identity, lambda name: [issuance(own_pin(identity)), issuance(OTHER, ident="9")], alerts=alerts)

    async def connect(relay):
        connections.append(relay)
        raise OSError("relais d'essai")
    r.connect = connect

    async def scenario():
        data_task = asyncio.ensure_future(asyncio.sleep(60))          # un client relayé en cours
        r._data_tasks.add(data_task)
        assert await r.check_ct() == "etranger"
        await asyncio.sleep(0)
        assert data_task.cancelled() and r._halt.is_set()
        stop = asyncio.Event()
        loop = asyncio.ensure_future(r._run(stop, 0.01))
        await asyncio.sleep(0.3)
        assert connections == [] and identity.read_state()["etat"] == "bloque_ct"   # aucune connexion au relais
        assert ctwatch.CtWatch(identity.folder).blocked()                             # gardé après un redémarrage
        (identity.folder.parent / ctwatch.ACCEPT_REQUEST).write_text("vérifié\n", encoding="utf-8")
        for _ in range(40):
            await asyncio.sleep(0.1)
            if connections:
                break
        stop.set()
        await asyncio.wait_for(loop, 5)
    asyncio.run(scenario())
    assert alerts[0][0] == codes.ORT_4611 and alerts[0][1]["nombre"] == 1 and alerts[0][1]["nom"] == NAME
    assert connections and not (identity.folder.parent / ctwatch.ACCEPT_REQUEST).exists()
    assert OTHER in ctwatch.CtWatch(identity.folder).known()           # clé acceptée : plus d'alerte pour elle


def test_relay_is_told_before_the_tunnel_closes(tmp_path):
    identity = registered(tmp_path)
    r = remote(identity, lambda name: [issuance(OTHER, ident="9")], alerts=[])
    sent = []

    class Control:
        async def send(self, message):
            sent.append(message)

    class Stuck:
        async def send(self, message):
            await asyncio.sleep(60)

    async def scenario():
        r._control = Control()
        assert await r.check_ct() == "etranger"
        r._halt.clear()
        r._control = Stuck()                                           # relais qui ne lit plus : 5 s au plus
        tunnel.REPORT_S = 0.05
        assert await r.check_ct() == "etranger" and r._halt.is_set()
    saved = tunnel.REPORT_S
    try:
        asyncio.run(scenario())
    finally:
        tunnel.REPORT_S = saved
    assert sent == [{"t": "alerte_ct", "nombre": 1, "empreintes": [ctwatch.normalize_pin(OTHER)],
                     "debut": sent[0]["debut"]}]
    assert p.decode(p.encode(sent[0])) == sent[0]


def test_unregistering_while_closed_is_still_possible(tmp_path):
    from trxstation.remoteaccess.identity import UNREGISTER_REQUEST
    identity = registered(tmp_path)
    r = remote(identity, lambda name: [issuance(OTHER)])

    async def scenario():
        assert await r.check_ct() == "etranger"
        (identity.folder.parent / UNREGISTER_REQUEST).write_text("desinscription\n", encoding="utf-8")
        await asyncio.wait_for(r._blocked(asyncio.Event()), 3)
    asyncio.run(scenario())
    assert not r.ct.blocked() and not r._halt.is_set()


def test_unreachable_service_closes_nothing_and_warns_after_three_days(tmp_path):
    identity = registered(tmp_path)
    clock, alerts = Clock(), []

    def down(name):
        raise OSError("service injoignable")
    r = remote(identity, down, clock=clock, alerts=alerts)
    assert asyncio.run(r.check_ct()) == "echec" and not r.ct.blocked() and alerts == []
    assert r.ct.due_in(NOW) == ctwatch.RETRY_S
    clock.now += ctwatch.STALE_S
    assert asyncio.run(r.check_ct()) == "echec" and [a[0] for a in alerts] == [codes.ORT_4612]
    clock.now += 3600
    asyncio.run(r.check_ct())
    assert len(alerts) == 1                                             # une seule alerte, pas une par heure


def test_no_check_before_the_station_has_a_name_and_a_certificate(tmp_path):
    identity = identity_in(tmp_path)
    called = []
    r = remote(identity, lambda name: called.append(name) or [])
    assert asyncio.run(r.check_ct()) == "attente" and called == []


def test_csr_remembers_the_station_key(tmp_path):
    identity = identity_in(tmp_path)
    r = remote(identity, lambda name: [])
    sent = []

    class Control:
        async def send(self, m):
            sent.append(m)
            r._cert_answer.put_nowait(("pem", sign_for(identity, NAME)))

    async def scenario():
        task = asyncio.ensure_future(r._keep_certificate(Control()))
        for _ in range(50):
            await asyncio.sleep(0.02)
            if sent:
                break
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    asyncio.run(scenario())
    assert sent and own_pin(identity) in ctwatch.CtWatch(identity.folder).known()


def test_other_key_of_the_same_name_is_a_real_key_not_the_station_one(tmp_path):
    """Contrôle du calcul : l'empreinte comparée est bien celle de la SubjectPublicKeyInfo (comme Cert Spotter)."""
    import hashlib

    from cryptography.hazmat.primitives import serialization
    identity = registered(tmp_path)
    der = identity.tls_key().public_key().public_bytes(serialization.Encoding.DER,
                                                       serialization.PublicFormat.SubjectPublicKeyInfo)
    assert own_pin(identity) == hashlib.sha256(der).hexdigest()
    other = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    r = remote(identity, lambda name: [issuance(hashlib.sha256(other).hexdigest())])
    assert asyncio.run(r.check_ct()) == "etranger"


# ---------------------------------------------------------------- console (menu 4.7)

def test_console_shows_the_alert_and_reopens_after_confirmation(tmp_path, monkeypatch):
    import trxstation.console as console
    monkeypatch.setattr(console, "IS_WINDOWS", False)
    folder = tmp_path / "etat" / "remote_access"
    folder.mkdir(parents=True)
    state = folder / "etat.json"
    foreign = [{"id": "9", "empreinte": ":".join(["BB"] * 32), "debut": "2026-12-31T10:00:00Z",
                "fin": "2027-03-31T10:00:00Z", "noms": [NAME]}]
    state.write_text(json.dumps({"etat": "bloque_ct", "id": IDENT, "adresse": f"https://{NAME}/",
                                 "ct_surveillance": True, "ct_etrangers": foreign}), "utf-8")
    dropped = []

    def sleep(_s):                                                     # la passerelle prend la demande
        request = tmp_path / "etat" / ctwatch.ACCEPT_REQUEST
        if request.exists():
            dropped.append(request.read_text(encoding="utf-8"))
            request.unlink()
            state.write_text(json.dumps({"etat": "connexion", "id": IDENT, "ct_etrangers": []}), "utf-8")
    monkeypatch.setattr(console.time, "sleep", sleep)
    con, path, out, _ = _console_ready(tmp_path, ["7", "o"])
    con.remote_access()
    text = "\n".join(out)
    assert "ALERTE" in text and "BB:BB:BB" in text and "2027-03-31" in text and "7) J'ai vérifié" in text
    assert "FERMÉ" in text and dropped and "Accès rouvert" in text
    state.write_text(json.dumps({"etat": "inscrit", "id": IDENT, "adresse": f"https://{NAME}/",
                                 "certificat_fin": "2027-03-31T10:00:00Z", "ct_surveillance": True,
                                 "ct_verifie": "2027-01-15T08:00:00Z", "ct_etrangers": []}), "utf-8")
    con, path, out, _ = _console_ready(tmp_path, ["7"])
    con.remote_access()
    text = "\n".join(out)
    assert "vérifiés le 2027-01-15 08:00 UTC" in text and "7) J'ai vérifié" not in text
