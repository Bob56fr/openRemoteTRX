# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Pages de secours (étape 405) : station mise en sécurité, console web désactivée, aucun compte."""
from __future__ import annotations

import http.client
import json
import socket
import ssl
from pathlib import Path

from trxstation import config as cfgmod
from trxstation.console import menu_number
from trxstation.fallback_page import (CODES, KINDS, MENUS, FallbackServer, json_body, pick_lang, port_answers,
                                      render, texts)
from trxstation.i18n import LANGS, catalog
from trxstation.setup_wizard import dummy_config
from trxstation.supervisor.fallback import RETRY_S, FallbackPages


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def request(port: int, method: str = "GET", path: str = "/", lang: str = "fr", tls: bool = False):
    if tls:
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        conn = http.client.HTTPSConnection("127.0.0.1", port, timeout=5, context=ctx)
    else:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path, body=b"{}" if method == "POST" else None,
                     headers={"Accept-Language": lang, "Content-Type": "application/json"})
        r = conn.getresponse()
        return r.status, dict(r.getheaders()), r.read().decode("utf-8")
    finally:
        conn.close()


def test_every_language_has_the_same_texts_and_every_menu_number_is_the_console_one():
    keys = set(catalog("fr", "fallback"))
    assert keys and all(set(catalog(lang, "fallback")) == keys for lang in LANGS)
    assert MENUS == {name: menu_number(name) for name in MENUS}
    for kind in KINDS:
        for lang in LANGS:
            t = texts(kind, lang)
            assert all(t.values()) and not any("{" in v for v in t.values()), (kind, lang)
    assert "menu 1.4 « Réactiver la station »" in texts("safe_mode", "fr")["what"]
    assert "Menü 4.3" in texts("no_account", "de")["what"]


def test_browser_language_is_followed():
    assert pick_lang(None) == "fr" and pick_lang("de-DE,de;q=0.9,en;q=0.8") == "de"
    assert pick_lang("es") == "es" and pick_lang("it-IT,it") == "en"


def test_the_safe_mode_page_never_shows_the_detailed_cause_and_has_no_script():
    page = render("safe_mode", "fr")
    assert "Station mise en sécurité" in page and CODES["safe_mode"] in page
    assert "<script" not in page and "http://" not in page


def test_server_answers_503_with_the_page_the_json_and_frees_its_port(tmp_path):
    port = free_port()
    server = FallbackServer("safe_mode", "127.0.0.1", port)
    assert server.start()
    try:
        assert not FallbackServer("safe_mode", "127.0.0.1", port).start()     # port pris : refus sans exception
        status, headers, body = request(port, lang="en")
        assert status == 503 and "Station in safety lockout" in body and headers["Retry-After"] == "60"
        assert "default-src 'none'" in headers["Content-Security-Policy"] and headers["Cache-Control"] == "no-store"
        status, _, body = request(port, path="/safe-mode.json")
        assert status == 503 and json.loads(body)["error"] == "safe_mode" and json.loads(body)["code"] == "ORT-8008"
        status, _, body = request(port, method="POST", path="/offer", lang="es")       # page et application
        data = json.loads(body)
        assert status == 503 and data["error"] == "safe_mode" and "bloqueo de seguridad" in data["message"]
        assert request(port, method="HEAD")[0] == 503
    finally:
        server.stop()
    assert not port_answers("127.0.0.1", port)
    again = FallbackServer("console_off", "127.0.0.1", port)                 # port vraiment libéré
    assert again.start()
    again.stop()


def test_server_speaks_tls_with_the_station_certificate(tmp_path):
    from trxstation.setup_wizard import _make_certificate
    cfg = dummy_config()
    _make_certificate(["127.0.0.1"], tmp_path, cfg)
    port = free_port()
    server = FallbackServer("console_off", "127.0.0.1", port, cfg.network.tls_cert, cfg.network.tls_key)
    assert server.start()
    try:
        status, _, body = request(port, tls=True, lang="de")
        assert status == 503 and "Web-Konsole deaktiviert" in body and "Menü 4.6" in body
    finally:
        server.stop()
    assert not FallbackServer("console_off", "127.0.0.1", port, str(tmp_path / "absent.pem")).start()


class FakeServer:
    made: list["FakeServer"] = []
    busy: set[int] = set()

    def __init__(self, kind, host, port, cert="", key="", *, insider=None):
        self.kind, self.host, self.port, self.cert, self.running = kind, host, port, cert, False
        self.insider = insider
        FakeServer.made.append(self)

    def start(self):
        self.running = self.port not in FakeServer.busy
        return self.running

    def stop(self):
        self.running = False


def network_config(tmp_path, *, console=False) -> tuple[cfgmod.Config, Path]:
    cfg = dummy_config()
    cfg.network.gateway_bind = "0.0.0.0"
    cfg.network.tls_cert, cfg.network.tls_key = "cert.pem", "key.pem"
    cfg.remote_console.enabled = console
    path = tmp_path / "station.toml"
    path.write_text(cfgmod.render_toml(cfg), encoding="utf-8")
    return cfg, path


def test_supervisor_serves_the_safe_mode_page_only_during_the_lockout_and_follows_the_console_switch(tmp_path):
    FakeServer.made.clear()
    FakeServer.busy.clear()
    safe: list[str | None] = [None]
    now = [0.0]
    cfg, path = network_config(tmp_path)
    pages = FallbackPages(cfg, path, lambda: safe[0], clock=lambda: now[0], factory=FakeServer)
    pages.sync()
    assert pages.serving() == {"console_off"}                     # console désactivée : page sur 8444
    assert FakeServer.made[0].port == 8444 and FakeServer.made[0].cert == "cert.pem"
    safe[0] = "ORT-8008 passerelle muette"
    pages.sync()
    assert pages.serving() == {"console_off", "safe_mode"}
    page = next(s for s in FakeServer.made if s.kind == "safe_mode")
    assert (page.host, page.port) == ("0.0.0.0", 8443)
    safe[0] = None                                                # menu 1.4 : port rendu tout de suite
    pages.sync()
    assert pages.serving() == {"console_off"} and not page.running
    network_config(tmp_path, console=True)                        # menu 4.6 : console activée, superviseur pas relancé
    import os
    os.utime(path, (1_000_000_000, 1_000_000_000))
    pages.sync()
    assert pages.serving() == set()


def test_a_busy_port_is_retried_later_and_a_local_station_gets_no_console_page(tmp_path):
    FakeServer.made.clear()
    FakeServer.busy = {8444}
    now = [0.0]
    cfg, path = network_config(tmp_path)
    pages = FallbackPages(cfg, path, lambda: None, clock=lambda: now[0], factory=FakeServer)
    pages.sync()
    pages.sync()
    assert pages.serving() == set() and len(FakeServer.made) == 1         # pas un essai par tour
    FakeServer.busy.clear()
    now[0] = RETRY_S + 1
    pages.sync()
    assert pages.serving() == {"console_off"}
    FakeServer.made.clear()
    local = dummy_config()                                         # 127.0.0.1 sans TLS : mise en sécurité seulement
    pages = FallbackPages(local, None, lambda: "x", factory=FakeServer)
    pages.sync()
    assert pages.serving() == {"safe_mode"} and FakeServer.made[0].cert == ""


def test_gateway_without_any_account_serves_the_no_account_page():
    from trxstation.gateway import main as gw
    cfg = dummy_config()
    cfg.clients = []
    cfg.network.gateway_bind, cfg.network.gateway_port = "127.0.0.1", free_port()
    gw._no_account_page(cfg)
    try:
        status, _, body = request(cfg.network.gateway_port)
        assert status == 503 and "Aucun compte sur cette station" in body and "menu 4.3" in body
    finally:
        while gw._FALLBACK:
            gw._FALLBACK.pop().stop()


def test_clear_safe_mode_waits_for_the_port_to_be_released():
    from trxstation.supervisor.main import _wait_fallback_released
    cfg = dummy_config()
    cfg.network.gateway_bind, cfg.network.gateway_port = "127.0.0.1", free_port()
    server = FallbackServer("safe_mode", "127.0.0.1", cfg.network.gateway_port)
    assert server.start()
    import threading
    threading.Timer(0.3, server.stop).start()
    _wait_fallback_released(cfg, timeout_s=3.0)
    assert not port_answers("127.0.0.1", cfg.network.gateway_port)
    assert json_body("no_account", "fr")["code"] == "ORT-9710"


def post(port: int, body: dict, lang: str = "fr") -> tuple[int, dict]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("POST", "/offer", body=json.dumps(body).encode("utf-8"),
                     headers={"Accept-Language": lang, "Content-Type": "application/json"})
        r = conn.getresponse()
        return r.status, json.loads(r.read().decode("utf-8"))
    finally:
        conn.close()


def detailed_pages(tmp_path):
    from trxstation.passwords import hash_password
    cfg, path = network_config(tmp_path)
    secret = hash_password("mot-de-passe-1")
    cfg.clients = [cfgmod.ClientAuth(id="op", password_hash=secret),
                   cfgmod.ClientAuth(id="visiteur", password_hash=secret, role="listener"),
                   cfgmod.ClientAuth(id="coupe", password_hash=secret, enabled=False),
                   cfgmod.ClientAuth(id="ancien", password_hash=secret, expires="2020-01-01")]
    return FallbackPages(cfg, None, lambda: "passerelle relancée 5 fois en 10 min", factory=FakeServer,
                         since=lambda: 1_700_000_000.0)


def test_only_a_valid_operator_account_gets_the_detailed_cause_of_the_lockout(tmp_path):
    """Lot 2 de « l'opérateur présent » (étape 648) : cause et heure aux seuls opérateurs ; état et code aux autres."""
    pages = detailed_pages(tmp_path)
    port = free_port()
    server = FallbackServer("safe_mode", "127.0.0.1", port, insider=pages.insider)
    assert server.start()
    try:
        status, data = post(port, {"client_id": "op", "password": "mot-de-passe-1", "sdp": "x", "type": "offer"})
        assert status == 503 and data["code"] == "ORT-8008"
        assert data["detail"] == {"reason": "passerelle relancée 5 fois en 10 min", "since": 1_700_000_000.0}
        assert "Cause relevée par le superviseur : passerelle relancée 5 fois" in data["message"]
        assert "menu 1.4" in data["message"]
        assert data["message"].index("Cause relevée") < 200                      # visible dans l'application
        status, data = post(port, {"client_id": "op", "password": "mot-de-passe-1"}, lang="de")
        assert "Vom Supervisor festgestellte Ursache" in data["message"]
        for body in ({"client_id": "op", "password": "faux"}, {"client_id": "visiteur", "password": "mot-de-passe-1"},
                     {"client_id": "coupe", "password": "mot-de-passe-1"},
                     {"client_id": "ancien", "password": "mot-de-passe-1"}, {"client_id": "op"}, {}, [1, 2]):
            status, data = post(port, body)
            assert status == 503 and data["code"] == "ORT-8008" and "detail" not in data, body
            assert "passerelle relancée" not in data["message"]
        status, _, body = request(port, path="/safe-mode.json")
        assert "detail" not in json.loads(body) and "passerelle relancée" not in request(port)[2]
    finally:
        server.stop()


def test_the_detailed_cause_follows_the_attempt_brake_and_is_only_wired_to_the_lockout_page(tmp_path):
    pages = detailed_pages(tmp_path)
    for _ in range(5):
        assert pages.insider({"client_id": "op", "password": "faux"}, "192.0.2.7") is None
    assert pages.insider({"client_id": "op", "password": "mot-de-passe-1"}, "192.0.2.7") is None   # freinée
    assert pages.insider({"client_id": "op", "password": "mot-de-passe-1"}, "192.0.2.8")["reason"]
    assert pages.insider({"client_id": 3, "password": None}, "192.0.2.9") is None
    long = json_body("safe_mode", "en", {"reason": "x" * 500, "since": "?"})
    assert long["detail"] == {"reason": "x" * 120, "since": None} and "(since ?)" in long["message"]
    assert json_body("console_off", "fr", {"reason": "x", "since": 1.0}).get("detail") is None
    FakeServer.made.clear()
    pages.cfg.remote_console.enabled = False
    pages.sync()
    by_kind = {s.kind: s for s in FakeServer.made}
    assert by_kind["safe_mode"].insider == pages.insider and by_kind["console_off"].insider is None
