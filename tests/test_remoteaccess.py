# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Accès par Internet, côté station (lot R1b) : protocole (vecteurs partagés avec le relais), identité et certificat,
client du tunnel face à un faux relais (inscription, attente, complet, suspension, relais gelé, client relayé avec
son adresse réelle), site du tunnel (X-Forwarded-For ignoré, visiteurs refusés, STUN), configuration ICE."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
from pathlib import Path

import pytest

pytest.importorskip("cryptography")

from cryptography import x509                                                    # noqa: E402
from cryptography.hazmat.primitives import hashes                                # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec, ed25519               # noqa: E402
from cryptography.x509.oid import NameOID                                       # noqa: E402

from trxstation.remoteaccess import protocol as p                                # noqa: E402
from trxstation.remoteaccess import tunnel as tunnelmod                          # noqa: E402
from trxstation.remoteaccess.identity import Identity                            # noqa: E402
from trxstation.remoteaccess.tunnel import LONG_WAIT_S, RemoteAccess             # noqa: E402

VECTORS = json.loads((Path(__file__).parent / "protocol" / "acces_vectors.json").read_text(encoding="utf-8"))
IDENT = "abcdefghijklmnopqrstuvwxyz"
JETON = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
NOW = 1_800_000_000.0


# ---------------------------------------------------------------- protocole

def test_signature_of_the_challenge_matches_the_shared_vector():
    v = VECTORS["preuve"]
    key = ed25519.Ed25519PrivateKey.from_private_bytes(bytes.fromhex(v["graine_hex"]))
    assert p.challenge_text(v["nonce"], v["relais"]).decode() == v["texte"]
    assert p.sign_challenge(key, v["nonce"], v["relais"]) == v["sig"]
    from cryptography.hazmat.primitives import serialization
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    assert p.b64u(pub) == v["pub"]


def test_identifiers_follow_the_shared_vectors():
    assert all(p.valid_id(i) for i in VECTORS["identifiant"]["valides"])
    assert not any(p.valid_id(i) for i in VECTORS["identifiant"]["invalides"])
    with pytest.raises(p.ProtocolError):
        p.station_name("tunnel")


def test_example_messages_are_read_back():
    for message in VECTORS["messages"]:
        assert p.decode(p.encode(message)) == message


@pytest.mark.parametrize("line", [b"", b'{"t":"ping"}', b"pas du json\n", b"[1]\n", b'{"x":1}\n',
                                  b'{"t":' + b'"a' * 5000 + b'"}\n'])
def test_bad_lines_are_refused(line):
    with pytest.raises(p.ProtocolError):
        p.decode(line)


def test_client_address_must_be_an_ip():
    assert p.client_ip({"ip": "203.0.113.7"}) == "203.0.113.7"
    assert p.client_ip({"ip": "2001:db8::1"}) == "2001:db8::1"
    for bad in ("", "127.0.0.1, 8.8.8.8", "localhost", None):
        with pytest.raises(p.ProtocolError):
            p.client_ip({"ip": bad})


def test_turn_credentials_are_checked():
    good = [m for m in VECTORS["messages"] if m["t"] == "turn"][0]
    creds = p.turn_credentials(good)
    assert creds["username"] == VECTORS["turn"]["username"] and creds["ttl"] == 86400
    assert p.stun_from_turn(creds["urls"]) == "stun:turn.acces.rf-diy.com:3478"
    for change in ({"urls": ["http://x:1"]}, {"username": "x"}, {"credential": ""}, {"ttl": True}, {"ttl": 10}):
        assert p.turn_credentials({**good, **change}) is None


# ---------------------------------------------------------------- identité, certificat

def sign_for(identity: Identity, name: str, *, key=None, days: int = 90, start_offset: float = -60.0) -> str:
    """Faux Let's Encrypt : certificat du nom `name` pour la clé TLS de la station (ou `key`)."""
    ca_key = ec.generate_private_key(ec.SECP256R1())
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Autorite d'essai")])
    start = dt.datetime.fromtimestamp(NOW + start_offset, dt.timezone.utc)
    public = (key or identity.tls_key()).public_key()
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
            .issuer_name(issuer).public_key(public).serial_number(x509.random_serial_number())
            .not_valid_before(start).not_valid_after(start + dt.timedelta(days=days))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    from cryptography.hazmat.primitives import serialization
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def identity_in(tmp_path) -> Identity:
    ident = Identity(tmp_path / "remote_access", clock=lambda: NOW)
    ident.ensure()
    return ident


def test_keys_are_created_once_and_private(tmp_path):
    identity = identity_in(tmp_path)
    pub = identity.public_key()
    again = Identity(tmp_path / "remote_access", clock=lambda: NOW)
    assert again.public_key() == pub
    if os.name == "posix":
        for name in ("station.key", "tls.key"):
            assert (identity.folder / name).stat().st_mode & 0o077 == 0


def test_csr_names_only_the_station(tmp_path):
    identity = identity_in(tmp_path)
    csr = x509.load_der_x509_csr(identity.csr(IDENT))
    name = f"{IDENT}.acces.rf-diy.com"
    assert csr.is_signature_valid
    assert csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(
        x509.DNSName) == [name]
    assert csr.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value == name


def test_only_a_certificate_for_this_station_is_kept(tmp_path):
    identity = identity_in(tmp_path)
    name = f"{IDENT}.acces.rf-diy.com"
    for bad in (sign_for(identity, "autre.acces.rf-diy.com"),
                sign_for(identity, name, key=ec.generate_private_key(ec.SECP256R1())),
                sign_for(identity, name, days=1, start_offset=-3 * 86400),
                "pas un certificat"):
        with pytest.raises(ValueError):
            identity.save_certificate(bad, IDENT)
        assert not (identity.folder / "cert.pem").exists()
    end = identity.save_certificate(sign_for(identity, name), IDENT)
    assert identity.certificate_end(IDENT) == end and not identity.needs_certificate(IDENT)
    assert identity.certificate_end("zzzzzzzzzzzzzzzzzzzzzzzzzz") is None
    soon = Identity(identity.folder, clock=lambda: NOW + 70 * 86400)     # à moins de 30 jours de l'échéance
    assert soon.needs_certificate(IDENT)


# ---------------------------------------------------------------- faux relais

class FakeRelay:
    """Relais d'essai en TCP simple (le TLS du vrai relais est hors sujet ici) : scénario du contrôle donné par
    `script`, connexions de données gardées dans `data`."""

    def __init__(self, script):
        self.script = script
        self.data: asyncio.Queue = asyncio.Queue()
        self.received: list[dict] = []
        self.server = None
        self.controls = 0

    async def start(self):
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        return self

    @property
    def port(self) -> int:
        return self.server.sockets[0].getsockname()[1]

    async def connect(self, _relay):
        return await asyncio.open_connection("127.0.0.1", self.port)

    async def handle(self, reader, writer):
        first = p.decode(await reader.readline())
        if first["t"] in ("reserve", "data"):
            await self.data.put((first, reader, writer))
            return
        self.controls += 1
        self.received.append(first)

        async def send(m):
            writer.write(p.encode(m))
            await writer.drain()

        async def read():
            m = p.decode(await reader.readline())
            self.received.append(m)
            return m
        try:
            await self.script(send, read, self)
        except (p.ProtocolError, ConnectionError, OSError):
            pass
        finally:
            writer.close()

    async def stop(self):
        self.server.close()


async def handshake(send, read, relay, nonce="bm9uY2U"):
    await send({"t": "defi", "nonce": nonce, "relais": "essai"})
    preuve = await read()
    hello = relay.received[0]
    key = ed25519.Ed25519PublicKey.from_public_bytes(p.de_b64u(hello["pub"]))
    key.verify(p.de_b64u(preuve["sig"]), p.challenge_text(nonce, "essai"))      # lève si la preuve est fausse
    relay.verified = True


def remote_for(identity, relay, **kw):
    kw.setdefault("ct_fetch", lambda name: [])          # journaux CT (lot R5) : jamais le vrai service dans les tests
    return RemoteAccess(identity, relay="essai.invalid", contact="", version="0.512.0", connect=relay.connect,
                        clock=lambda: NOW, **kw)


def run(coro, timeout=10):
    return asyncio.run(asyncio.wait_for(coro, timeout))


def test_new_station_registers_then_gets_turn_certificate_and_reserve(tmp_path):
    identity = identity_in(tmp_path)
    got = {}

    async def script(send, read, relay):
        await handshake(send, read, relay)
        await send({"t": "etat", "etat": "inconnu", "inscription": "ouvert"})
        assert (await read()) == {"t": "inscription", "contact": ""}
        await send({"t": "etat", "etat": "inscrit", "id": IDENT, "jeton": JETON, "inscription": "ouvert"})
        await send({"t": "ping"})
        seen = set()
        while not {"pong", "turn", "csr"} <= seen:
            m = await read()
            seen.add(m["t"])
            if m["t"] == "turn":
                await send([x for x in VECTORS["messages"] if x["t"] == "turn"][0])
            elif m["t"] == "csr":
                csr = x509.load_der_x509_csr(p.de_b64u(m["der"]))
                assert csr.public_key().public_numbers() == identity.tls_key().public_key().public_numbers()
                await send({"t": "certificat", "pem": sign_for(identity, f"{IDENT}.acces.rf-diy.com")})
        got["reserve"] = [await relay.data.get(), await relay.data.get()]
        await send({"t": "etat", "etat": "suspendu"})

    async def scenario():
        relay = await FakeRelay(script).start()
        certs = []
        remote = remote_for(identity, relay, on_certificate=lambda: certs.append(1))
        wait = await remote._session()
        await relay.stop()
        return remote, wait, certs
    remote, wait, certs = run(scenario())
    assert wait == LONG_WAIT_S and remote.state == "suspendu"
    assert remote.ident == IDENT and remote.address() == f"https://{IDENT}.acces.rf-diy.com/"
    assert certs == [1] and identity.certificate_end(IDENT) is not None
    assert remote.turn()["username"] == VECTORS["turn"]["username"]
    assert [first for first, _, _ in got["reserve"]] == [{"t": "reserve", "id": IDENT, "jeton": JETON}] * 2
    state = identity.read_state()
    assert state["id"] == IDENT and "jeton" not in json.dumps(state) and JETON not in json.dumps(state)


def test_full_relay_gets_no_registration_and_waits_six_hours(tmp_path):
    identity = identity_in(tmp_path)

    async def script(send, read, relay):
        await handshake(send, read, relay)
        await send({"t": "etat", "etat": "inconnu", "inscription": "complet"})
        await asyncio.sleep(0.2)

    async def scenario():
        relay = await FakeRelay(script).start()
        remote = remote_for(identity, relay)
        wait = await remote._session()
        await relay.stop()
        return remote, wait, relay
    remote, wait, relay = run(scenario())
    assert wait == LONG_WAIT_S and remote.state == "complet"
    assert [m["t"] for m in relay.received] == ["hello", "preuve"]          # aucune demande d'inscription


def test_pending_registration_stays_connected_and_reconnects_at_once_when_validated(tmp_path):
    identity = identity_in(tmp_path)

    async def script(send, read, relay):
        await handshake(send, read, relay)
        await send({"t": "etat", "etat": "inconnu", "inscription": "ouvert"})
        await read()
        await send({"t": "etat", "etat": "attente"})
        await send({"t": "ping"})
        assert (await read())["t"] == "pong"
        await send({"t": "etat", "etat": "valide"})

    async def scenario():
        relay = await FakeRelay(script).start()
        remote = remote_for(identity, relay)
        wait = await remote._session()
        await relay.stop()
        return remote, wait
    remote, wait = run(scenario())
    assert wait == 0 and remote.state == "valide"


def test_frozen_relay_is_detected_and_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(tunnelmod, "IDLE_S", 0.3)
    identity = identity_in(tmp_path)

    async def script(send, read, relay):
        await handshake(send, read, relay)
        await send({"t": "etat", "etat": "inscrit", "id": IDENT, "jeton": JETON})
        await asyncio.sleep(3)                          # gel : plus rien, pas même un ping

    async def scenario():
        relay = await FakeRelay(script).start()
        remote = remote_for(identity, relay)
        with pytest.raises((TimeoutError, asyncio.TimeoutError)):
            await remote._session()
        await relay.stop()
    run(scenario())


def test_unreachable_relay_is_retried_with_one_alert(tmp_path, monkeypatch):
    monkeypatch.setattr(tunnelmod, "FIRST_RETRY_S", 0.05)
    identity = identity_in(tmp_path)
    alerts, attempts = [], []
    monkeypatch.setattr(tunnelmod, "emit_event", lambda code, **kw: alerts.append(code))

    async def refuse(_relay):
        attempts.append(1)
        raise ConnectionRefusedError("refusé")

    async def scenario():
        stop = asyncio.Event()
        remote = RemoteAccess(identity, relay="essai.invalid", connect=refuse, ct_watch=False)
        task = asyncio.ensure_future(remote.run(stop))
        while len(attempts) < 3:
            await asyncio.sleep(0.02)
        stop.set()
        await task
        return remote
    remote = run(scenario())
    assert alerts == ["ORT-4601"] and remote.state == "arret" and not remote.connected


def test_relayed_client_reaches_the_local_site_with_its_real_address(tmp_path):
    identity = identity_in(tmp_path)
    identity.save_certificate(sign_for(identity, f"{IDENT}.acces.rf-diy.com"), IDENT)
    seen = {}

    async def scenario():
        async def local_site(reader, writer):             # tient lieu du site TLS local : renvoie ce qu'il reçoit
            data = await reader.read(100)                 # comme aiohttp : l'origine est lue À la requête
            seen["source"] = remote.source_for(writer.get_extra_info("peername")[1])
            writer.write(b"echo:" + data)
            await writer.drain()
            writer.close()
        site = await asyncio.start_server(local_site, "127.0.0.1", 0)

        async def script(send, read, relay):
            await handshake(send, read, relay)
            await send({"t": "etat", "etat": "inscrit", "id": IDENT, "jeton": JETON})
            first, r2, w2 = await relay.data.get()
            assert first["t"] == "reserve"
            w2.write(p.encode({"t": "client", "ip": "203.0.113.7"}) + b"\x16\x03\x01premier message")
            await w2.drain()
            seen["reply"] = await r2.read(100)
            await send({"t": "open", "n": 7})
            while True:                                   # la réserve rouverte peut arriver avant
                first, _, _ = await relay.data.get()
                if first["t"] == "data":
                    seen["open"] = first
                    break
            await send({"t": "etat", "etat": "inconnu"})

        relay = await FakeRelay(script).start()
        remote = remote_for(identity, relay, local_port=lambda: site.sockets[0].getsockname()[1], reserve=1)
        wait = await remote._session()
        await relay.stop()
        site.close()
        return remote, wait
    remote, wait = run(scenario())
    assert seen["source"] == "203.0.113.7"
    assert seen["reply"] == b"echo:\x16\x03\x01premier message"
    assert seen["open"] == {"t": "data", "id": IDENT, "n": 7, "jeton": JETON}
    assert wait == LONG_WAIT_S and remote.state == "inconnu" and remote.sources == {}


def test_tunnel_module_has_no_access_to_the_transmitter():
    """Le tunnel transporte la signalisation, jamais une commande du poste : aucun import de la sécurité
    d'émission, de la CAT ni de l'audio."""
    import ast
    folder = Path(__file__).resolve().parents[1] / "trxstation" / "remoteaccess"
    for path in folder.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [node.module or ""] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names]
                for name in names:
                    assert not any(part in (name or "") for part in ("safety", "cat", "audio", "ptt")), (path, name)


# ---------------------------------------------------------------- site du tunnel

class _Hooks:
    def __init__(self, source="203.0.113.7", turn=None):
        self._source, self._turn = source, turn

    def source(self, request):
        return self._source

    def turn(self):
        return self._turn


def _tunnel_app(manager, registry, hooks, **kw):
    from trxstation.gateway.api.server import make_app
    return make_app(registry, manager, web_client=False, tunnel=hooks, **kw)


def test_tunnel_site_uses_the_relay_address_and_refuses_visitors():
    from aiohttp.test_utils import TestClient, TestServer

    from trxstation.gateway.api.access import LISTENER, OPERATOR

    class Registry:
        sources: list[str] = []

        def verify(self, client_id, secret, source):
            self.sources.append(source)
            return True

        def canonical(self, client_id):
            return client_id

    class Access:
        def role(self, client_id):
            return LISTENER if client_id == "visiteur" else OPERATOR

    class Manager:
        access = Access()
        offers: list[dict] = []

        async def handle_offer(self, client_id, sdp, sdp_type, **kw):
            self.offers.append({"client": client_id, **kw})
            return {"sdp": "v=0", "type": "answer"}

    turn = p.turn_credentials([m for m in VECTORS["messages"] if m["t"] == "turn"][0])
    registry, manager = Registry(), Manager()

    async def scenario():
        app = _tunnel_app(manager, registry, _Hooks(turn=turn), ice_servers=[],
                          public_status=lambda: {"version": "x"}, station_ca=b"ca")
        async with TestClient(TestServer(app)) as client:
            body = {"password": "x", "sdp": "v=0", "type": "offer", "lang": "en"}
            ok = await client.post("/offer", json={**body, "client_id": "pc"},
                                   headers={"X-Forwarded-For": "198.51.100.9"})
            visitor = await client.post("/offer", json={**body, "client_id": "visiteur"})
            config = await (await client.get("/config")).json()
            public = await client.get("/public-status")
            ca = await client.get("/station-ca.crt")
            return ok.status, visitor.status, await visitor.json(), config, public.status, ca.status
    ok, visitor, refused, config, public, ca = run(scenario())
    assert ok == 200 and registry.sources[0] == "203.0.113.7"          # X-Forwarded-For jamais cru par le tunnel
    assert manager.offers[0]["source"] == "203.0.113.7" and manager.offers[0]["turn"] == turn
    assert visitor == 403 and refused["error"] == "tunnel_listener" and [o["client"] for o in manager.offers] == ["pc"]
    from trxstation.gateway.api.texts import client_text
    assert refused["message"] == client_text("en", "acces.tunnel_listener")
    assert config["ice_servers"] == ["stun:turn.acces.rf-diy.com:3478"]
    assert public == 404 and ca == 404


def test_tunnel_hooks_never_give_the_loopback_address():
    from trxstation.remoteaccess.gateway import TunnelHooks

    class Transport:
        def __init__(self, port):
            self.port = port

        def get_extra_info(self, name):
            return ("127.0.0.1", self.port) if name == "peername" else None

    class Request:
        def __init__(self, port):
            self.transport = Transport(port)

    class Remote:
        sources = {5555: "198.51.100.4"}

        def source_for(self, port):
            return self.sources.get(port, "")

        def turn(self):
            return None
    hooks = TunnelHooks()
    hooks.remote = Remote()
    assert hooks.source(Request(5555)) == "198.51.100.4"
    assert hooks.source(Request(4444)) == "tunnel-inconnu"


def test_station_uses_the_relay_turn_only_for_a_tunnel_client():
    pytest.importorskip("aiortc")
    from trxstation.gateway.api.webrtc import ice_configuration
    turn = p.turn_credentials([m for m in VECTORS["messages"] if m["t"] == "turn"][0])
    plain = ice_configuration(["stun:stun.example.org:3478"])
    assert [s.urls for s in plain] == ["stun:stun.example.org:3478"] and plain[0].username is None
    servers = ice_configuration([], turn)
    assert [s.urls for s in servers] == ["stun:turn.acces.rf-diy.com:3478",
                                         "turn:turn.acces.rf-diy.com:3478?transport=udp"]
    assert servers[1].username == turn["username"] and servers[1].credential == turn["credential"]
    assert [s.urls for s in ice_configuration(None, turn)][0] == "stun:stun.l.google.com:19302"


# ---------------------------------------------------------------- configuration

def test_remote_access_settings_are_checked():
    from trxstation import config as cfgmod
    from trxstation.setup_wizard import dummy_config
    cfg = dummy_config()
    assert cfg.remote_access.enabled is False and cfg.remote_access.relay == "tunnel.acces.rf-diy.com"
    for field, value in (("relay", "https://tunnel.acces.rf-diy.com"), ("relay", "x"), ("contact", "pas une adresse"),
                         ("enabled", "oui")):
        bad = dummy_config()
        setattr(bad.remote_access, field, value)
        assert any("[remote_access]" in problem for problem in cfgmod.validate(bad)), (field, value)
    good = dummy_config()
    good.remote_access.enabled, good.remote_access.contact = True, "f4abc@example.org"
    assert not [x for x in cfgmod.validate(good) if "[remote_access]" in x]
    text = cfgmod.render_toml(good)
    assert "[remote_access]" in text and cfgmod.from_dict(cfgmod.tomllib.loads(text)).remote_access == good.remote_access


# ---------------------------------------------------------------- lot R1c : désinscription, assistant, menu 4.7

def test_unregister_request_removes_the_station_and_erases_its_keys(tmp_path):
    from trxstation.remoteaccess.identity import UNREGISTER_REQUEST
    identity = identity_in(tmp_path)
    identity.save_certificate(sign_for(identity, f"{IDENT}.acces.rf-diy.com"), IDENT)
    identity.write_state({"id": IDENT, "etat": "inscrit"})
    seen = []

    async def script(send, read, relay):
        await handshake(send, read, relay)
        await send({"t": "etat", "etat": "inscrit", "id": IDENT, "jeton": JETON})
        (tmp_path / UNREGISTER_REQUEST).write_text("desinscription\n", encoding="utf-8")   # dépôt de la console
        await send({"t": "ping"})
        while True:
            m = await read()
            seen.append(m["t"])
            if m["t"] == "desinscription":
                return

    async def scenario():
        relay = await FakeRelay(script).start()
        remote = remote_for(identity, relay, reserve=0)
        stop = asyncio.Event()
        await asyncio.wait_for(remote.run(stop), 8)          # la boucle s'arrête d'elle-même
        await relay.stop()
        return remote
    remote = run(scenario())
    assert "desinscription" in seen and remote.state == "desinscrit" and remote.ident is None
    assert not any((identity.folder / name).exists() for name in ("station.key", "tls.key", "cert.pem"))
    assert not (tmp_path / UNREGISTER_REQUEST).exists()
    assert identity.read_state()["etat"] == "desinscrit" and identity.read_state()["id"] == ""


def test_unregister_request_without_registration_never_contacts_the_relay(tmp_path):
    from trxstation.remoteaccess.identity import UNREGISTER_REQUEST
    identity = identity_in(tmp_path)
    (tmp_path / UNREGISTER_REQUEST).write_text("x", encoding="utf-8")
    calls = []

    async def connect(_relay):
        calls.append(1)
        raise AssertionError("aucune connexion attendue")

    async def scenario():
        remote = RemoteAccess(identity, relay="essai.invalid", connect=connect, ct_watch=False)
        await asyncio.wait_for(remote.run(asyncio.Event()), 5)
        return remote
    remote = run(scenario())
    assert calls == [] and remote.state == "desinscrit" and not (tmp_path / UNREGISTER_REQUEST).exists()


def test_wizard_offers_internet_access_unticked_for_a_new_station(monkeypatch, capsys):
    # lot R2c (décision du 2026-12-31) : NON coché par défaut, la mise en service mène à une demande validée
    from trxstation import setup_wizard as sw
    from trxstation.console import menu_number
    assert sw.REMOTE_ACCESS_MENU == menu_number("remote_access")
    answers = iter([""])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(answers))
    cfg = sw.dummy_config()
    sw.ask_remote_access(cfg, new=True)
    assert cfg.remote_access.enabled is False
    answers = iter(["o", "pas-une-adresse", "f4abc@example.org"])
    cfg = sw.dummy_config()
    sw.ask_remote_access(cfg, new=True)
    assert cfg.remote_access.enabled is True and cfg.remote_access.contact == "f4abc@example.org"
    answers = iter([""])
    old = sw.dummy_config()                                  # assistant relancé : le choix d'avant est repris
    sw.ask_remote_access(old, new=False)
    assert old.remote_access.enabled is False


def _console(tmp_path, answers, running=False):
    from trxstation import config as cfgmod
    from trxstation.console import Console
    from trxstation.setup_wizard import dummy_config
    cfg = dummy_config()
    cfg.supervisor.state_dir = str(tmp_path / "etat")
    path = tmp_path / "etc" / "station.toml"
    path.parent.mkdir(exist_ok=True)
    if not path.exists():                                   # la configuration écrite par l'appel d'avant est gardée
        path.write_text(cfgmod.render_toml(cfg), encoding="utf-8")
    calls, out, script = [], [], iter(answers)

    class Runner:
        def run(self, cmd, *, admin=False):
            calls.append(cmd)
            if cmd[0] == "install":
                Path(cmd[-1]).parent.mkdir(parents=True, exist_ok=True)
                Path(cmd[-1]).write_bytes(Path(cmd[-2]).read_bytes())
            return 0

        def output(self, cmd):
            return "active" if running else "inactive"

    def ask(_):
        try:
            return next(script)
        except StopIteration:
            raise EOFError from None
    con = Console(path, Runner(), ask=ask, say=out.append, python="py", installed="0.512.0",
                  home=tmp_path / "home", editor="editeur")
    return con, path, out, calls


def test_console_menu_turns_internet_access_on_and_shows_the_address(tmp_path, monkeypatch):
    from trxstation import config as cfgmod
    import trxstation.console as console
    monkeypatch.setattr(console, "IS_WINDOWS", False)
    con, path, out, _ = _console(tmp_path, ["1", "o", "n"])
    con.remote_access()
    assert cfgmod.load(path).remote_access.enabled is True
    folder = tmp_path / "etat" / "remote_access"
    folder.mkdir(parents=True)
    (folder / "etat.json").write_text(json.dumps({"etat": "complet", "id": "", "adresse": ""}), encoding="utf-8")
    con, path, out, _ = _console(tmp_path, [""], running=True)
    con.remote_access()
    assert any("Merci de votre patience" in line for line in out)       # message cordial : places prises
    (folder / "etat.json").write_text(json.dumps({"etat": "inscrit", "id": IDENT, "connecte": True,
                                                  "adresse": f"https://{IDENT}.acces.rf-diy.com/"}), encoding="utf-8")
    con, path, out, _ = _console(tmp_path, [""], running=True)
    con.remote_access()
    text = "\n".join(out)
    assert f"https://{IDENT}.acces.rf-diy.com/" in text and "joignable par Internet" in text and "3)" in text


def test_console_unregister_drops_the_request_and_turns_access_off_once_done(tmp_path, monkeypatch):
    from trxstation import config as cfgmod
    import trxstation.console as console
    from trxstation.remoteaccess.identity import UNREGISTER_REQUEST
    monkeypatch.setattr(console, "IS_WINDOWS", False)
    con, path, out, _ = _console(tmp_path, ["1", "o", "n"])
    con.remote_access()                                          # en service d'abord
    folder = tmp_path / "etat" / "remote_access"
    folder.mkdir(parents=True)
    state = folder / "etat.json"
    state.write_text(json.dumps({"etat": "inscrit", "id": IDENT, "connecte": True}), encoding="utf-8")

    def sleep(_s):                                               # la passerelle traite la demande pendant l'attente
        if (tmp_path / "etat" / UNREGISTER_REQUEST).exists():
            state.write_text(json.dumps({"etat": "desinscrit", "id": ""}), encoding="utf-8")
    monkeypatch.setattr(console.time, "sleep", sleep)
    con, path, out, _ = _console(tmp_path, ["3", "o", "o", "n"], running=True)
    con.remote_access()
    assert (tmp_path / "etat" / UNREGISTER_REQUEST).exists()
    assert any("Station retirée du relais" in line for line in out)
    assert cfgmod.load(path).remote_access.enabled is False


# ---------------------------------------------------------------- lot R2b : demande d'accès (protocole § 10)

FORM = {"contact": "f4abc@example.org", "indicatif": "f4abc", "locator": "IN88gb", "modele": "IC-7300",
        "commentaire": "essai"}


def test_validation_relay_without_a_form_closes_and_waits_for_the_console(tmp_path, monkeypatch):
    from trxstation.remoteaccess import tunnel
    from trxstation.remoteaccess.identity import ACCESS_REQUEST
    monkeypatch.setattr(tunnel, "FORM_POLL_S", 0.05)
    identity = identity_in(tmp_path)

    async def script(send, read, relay):
        await handshake(send, read, relay)
        await send({"t": "etat", "etat": "inconnu", "inscription": "validation"})
        await asyncio.sleep(1)

    async def scenario():
        relay = await FakeRelay(script).start()
        remote = remote_for(identity, relay)
        session = asyncio.ensure_future(remote._session())
        await asyncio.sleep(0.4)
        state = identity.read_state()
        (tmp_path / ACCESS_REQUEST).write_text(json.dumps(FORM), encoding="utf-8")     # dépôt de la console
        wait = await session
        await relay.stop()
        return remote, wait, relay, state
    remote, wait, relay, state = run(scenario())
    assert state["etat"] == "a_demander" and wait == 0                 # formulaire déposé : reconnexion aussitôt
    assert [m["t"] for m in relay.received] == ["hello", "preuve"]     # ni inscription ni demande sans formulaire


def test_form_then_wrong_code_then_right_code_waits_for_the_administrator(tmp_path, monkeypatch):
    from trxstation.remoteaccess import tunnel
    from trxstation.remoteaccess.identity import ACCESS_CODE, ACCESS_REQUEST
    monkeypatch.setattr(tunnel, "FORM_POLL_S", 0.05)
    identity = identity_in(tmp_path)
    (tmp_path / ACCESS_REQUEST).write_text(json.dumps(FORM), encoding="utf-8")
    seen = {}

    async def script(send, read, relay):
        await handshake(send, read, relay)
        await send({"t": "etat", "etat": "inconnu", "inscription": "validation"})
        seen["demande"] = await read()
        seen["form_left"] = (tmp_path / ACCESS_REQUEST).exists()
        await send({"t": "code_envoye", "expire": 900})
        await asyncio.sleep(0.2)
        seen["state1"] = identity.read_state()
        (tmp_path / ACCESS_CODE).write_text("111111\n", encoding="utf-8")
        assert (await read()) == {"t": "code", "code": "111111"}
        await send({"t": "erreur", "code": "code_faux", "reste": 4})
        await asyncio.sleep(0.2)
        seen["state2"] = identity.read_state()
        (tmp_path / ACCESS_CODE).write_text("123456", encoding="utf-8")
        assert (await read()) == {"t": "code", "code": "123456"}
        await send({"t": "etat", "etat": "attente"})
        await asyncio.sleep(0.2)
        seen["state3"] = identity.read_state()
        await send({"t": "etat", "etat": "valide"})

    async def scenario():
        relay = await FakeRelay(script).start()
        remote = remote_for(identity, relay)
        wait = await remote._session()
        await relay.stop()
        return remote, wait
    remote, wait = run(scenario())
    assert seen["demande"] == {"t": "demande", "contact": "f4abc@example.org", "indicatif": "F4ABC",
                               "locator": "IN88gb", "modele": "IC-7300", "commentaire": "essai"}
    assert seen["form_left"] is False                                  # données personnelles effacées aussitôt
    assert seen["state1"]["etat"] == "code_attendu" and seen["state1"]["code_jusqua"]
    assert seen["state2"]["erreur"] == "code_faux" and seen["state2"]["reste"] == 4
    assert seen["state3"]["etat"] == "attente" and "erreur" not in seen["state3"]
    assert wait == 0 and remote.state == "valide" and not (tmp_path / ACCESS_CODE).exists()


def test_refused_station_shows_the_reason_and_can_unregister(tmp_path, monkeypatch):
    from trxstation.remoteaccess import tunnel
    from trxstation.remoteaccess.identity import UNREGISTER_REQUEST
    monkeypatch.setattr(tunnel, "FORM_POLL_S", 0.05)
    identity = identity_in(tmp_path)
    seen = []

    async def script(send, read, relay):
        await handshake(send, read, relay)
        await send({"t": "etat", "etat": "refuse", "motif": "indicatif introuvable", "inscription": "validation"})
        if relay.controls == 1:
            await asyncio.sleep(0.3)
            assert identity.read_state()["motif"] == "indicatif introuvable"
            (tmp_path / UNREGISTER_REQUEST).write_text("x", encoding="utf-8")
            await asyncio.sleep(1)
            return
        seen.append((await read())["t"])

    async def scenario():
        relay = await FakeRelay(script).start()
        remote = remote_for(identity, relay, reserve=0)
        await asyncio.wait_for(remote.run(asyncio.Event()), 8)
        await relay.stop()
        return remote
    remote = run(scenario())
    assert seen == ["desinscription"] and remote.state == "desinscrit"   # le relais efface la fiche refusée


def test_bad_form_is_refused_before_anything_is_sent():
    with pytest.raises(p.ProtocolError):
        p.request_fields({"contact": "sans-arobase", "indicatif": "F4ABC"})
    with pytest.raises(p.ProtocolError):
        p.request_fields({"contact": "a@b.fr", "indicatif": "?"})
    fields = p.request_fields({"contact": "a@b.fr", "indicatif": "f4abc", "locator": "ZZ99", "commentaire": "a\x07b\nc"})
    assert fields["locator"] == "" and fields["commentaire"] == "ab\nc" and fields["indicatif"] == "F4ABC"


def _console_ready(tmp_path, answers, accounts=()):
    """Configuration déjà en service avec une adresse et un indicatif (pas de nouvel enregistrement)."""
    from trxstation import config as cfgmod
    from trxstation.setup_wizard import add_client, dummy_config
    cfg = dummy_config()
    for name in accounts:
        add_client(cfg, name, "Mot-De-Passe-Secret-42")
    cfg.supervisor.state_dir = str(tmp_path / "etat")
    cfg.remote_access.enabled = True
    cfg.remote_access.contact = "f4abc@example.org"
    cfg.journal.callsign = "F4ABC"
    path = tmp_path / "etc" / "station.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(cfgmod.render_toml(cfg), encoding="utf-8")
    return _console(tmp_path, answers, running=True)


def test_console_request_form_is_prefilled_then_the_code_is_typed(tmp_path, monkeypatch):
    import trxstation.console as console
    from trxstation.remoteaccess.identity import ACCESS_CODE, ACCESS_REQUEST
    monkeypatch.setattr(console, "IS_WINDOWS", False)
    folder = tmp_path / "etat" / "remote_access"
    folder.mkdir(parents=True)
    state = folder / "etat.json"
    state.write_text(json.dumps({"etat": "a_demander", "id": ""}), encoding="utf-8")
    dropped = {}

    def sleep(_s):                                               # la passerelle : formulaire, puis code
        request, code = tmp_path / "etat" / ACCESS_REQUEST, tmp_path / "etat" / ACCESS_CODE
        if request.exists():
            dropped["form"] = json.loads(request.read_text(encoding="utf-8"))
            request.unlink()
            state.write_text(json.dumps({"etat": "code_attendu", "code_jusqua": "2027-01-01T10:15:00Z"}), "utf-8")
        elif code.exists():
            dropped.setdefault("codes", []).append(code.read_text(encoding="utf-8").strip())
            code.unlink()
            if len(dropped["codes"]) == 1:
                state.write_text(json.dumps({"etat": "code_attendu", "erreur": "code_faux", "reste": 4}), "utf-8")
            else:
                state.write_text(json.dumps({"etat": "attente"}), "utf-8")
    monkeypatch.setattr(console.time, "sleep", sleep)
    # 4 ; adresse, indicatif, locator, poste gardés (Entrée) ; commentaire ; envoi ; code trop court, faux, juste
    con, path, out, _ = _console_ready(tmp_path, ["4", "", "", "JN18du", "", "merci", "o", "123", "111111", "123456"])
    con.remote_access()
    text = "\n".join(out)
    assert dropped["form"] == {"contact": "f4abc@example.org", "indicatif": "F4ABC", "locator": "JN18du",
                               "modele": dropped["form"]["modele"], "commentaire": "merci"}
    assert dropped["codes"] == ["111111", "123456"]
    assert "Six chiffres attendus" in text and "Code faux : 4 essai(s)" in text and "10:15" in text
    assert "la demande est transmise à l'administrateur" in text


def test_console_shows_the_reason_of_a_refusal_and_offers_a_new_request(tmp_path, monkeypatch):
    import trxstation.console as console
    monkeypatch.setattr(console, "IS_WINDOWS", False)
    folder = tmp_path / "etat" / "remote_access"
    folder.mkdir(parents=True)
    (folder / "etat.json").write_text(json.dumps({"etat": "refuse", "motif": "indicatif introuvable"}), "utf-8")
    con, path, out, _ = _console_ready(tmp_path, [""])
    con.remote_access()
    text = "\n".join(out)
    assert "Motif du refus : indicatif introuvable" in text and "4) Demander l'accès" in text and "3)" in text


def test_malformed_request_through_the_tunnel_is_one_info_line(caplog):
    # robot sans en-tête « Host » (essai de l'étape 664) : 400, une ligne d'information, pas de trace d'erreur
    import logging
    from aiohttp import web
    from trxstation.remoteaccess.gateway import HTTP_LOG

    async def scenario():
        runner = web.AppRunner(web.Application(), access_log=None, logger=HTTP_LOG)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"GET / HTTP/1.1\r\n\r\n")
        await writer.drain()
        answer = await asyncio.wait_for(reader.read(200), 5)
        writer.close()
        await runner.cleanup()
        return answer
    with caplog.at_level(logging.INFO, logger=HTTP_LOG.name):
        answer = run(scenario())
    assert answer.split(b" ")[1] == b"400"
    records = [r for r in caplog.records if r.name == HTTP_LOG.name]
    assert records and all(r.levelno == logging.INFO and r.exc_info is None for r in records)
    assert "requête HTTP mal formée refusée" in records[0].getMessage()


def test_service_notice_and_key_pin_reach_the_state_file(tmp_path):
    """Lot R4 : message d'information du relais (vide = retiré, caractères de commande ôtés) et empreinte de la clé
    TLS écrits dans etat.json (lu par la console, qui ne lit pas la clé)."""
    identity = identity_in(tmp_path)
    seen = {}

    async def script(send, read, relay):
        await handshake(send, read, relay)
        await send({"t": "etat", "etat": "inscrit", "id": IDENT, "jeton": JETON, "inscription": "validation"})
        await send({"t": "avis", "texte": "Maintenance\x1b[31m dimanche"})
        while True:
            m = await read()
            if m["t"] == "csr":
                await send({"t": "certificat", "pem": sign_for(identity, f"{IDENT}.acces.rf-diy.com")})
                break
        for _ in range(50):
            await asyncio.sleep(0.05)
            if identity.read_state().get("empreinte_cle"):
                break
        seen["avis"] = identity.read_state().get("avis")
        await send({"t": "avis", "texte": ""})
        await asyncio.sleep(0.1)
        await send({"t": "etat", "etat": "suspendu"})

    async def scenario():
        relay = await FakeRelay(script).start()
        remote = remote_for(identity, relay)
        await remote._session()
        await relay.stop()
    run(scenario())
    state = identity.read_state()
    assert seen["avis"] == "Maintenance[31m dimanche"
    assert state["avis"] == ""
    assert state["empreinte_cle"] == identity.tls_key_pin() and len(state["empreinte_cle"]) == 95


def test_console_shows_the_notice_and_the_internet_qr_code(tmp_path, monkeypatch):
    import trxstation.console as console
    pytest.importorskip("segno")
    monkeypatch.setattr(console, "IS_WINDOWS", False)
    folder = tmp_path / "etat" / "remote_access"
    folder.mkdir(parents=True)
    pin = ":".join(["AB"] * 32)
    (folder / "etat.json").write_text(json.dumps({"etat": "inscrit", "id": IDENT, "connecte": True,
                                                  "adresse": f"https://{IDENT}.acces.rf-diy.com/",
                                                  "avis": "Maintenance dimanche", "empreinte_cle": pin}), "utf-8")
    con, path, out, _ = _console_ready(tmp_path, ["6"], accounts=("S25",))
    con.remote_access()
    text = "\n".join(out)
    assert "Message du service : Maintenance dimanche" in text and "6) QR code" in text
    assert "AB:AB:AB" in text and "█" in text
    (folder / "etat.json").write_text(json.dumps({"etat": "inscrit", "id": IDENT, "connecte": True,
                                                  "adresse": "https://ailleurs.example/", "empreinte_cle": pin}), "utf-8")
    con, path, out, _ = _console_ready(tmp_path, ["6"], accounts=("S25",))
    con.remote_access()
    assert "█" not in "\n".join(out)                              # adresse qui n'est pas celle du relais : pas de QR
