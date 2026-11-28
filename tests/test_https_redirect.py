# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Renvoi de http:// vers https:// sur le même port (étape 415) : calcul, site aiohttp, page de secours."""
from __future__ import annotations

import asyncio
import socket
import ssl

import aiohttp
from aiohttp import web

from trxstation import https_site
from trxstation.fallback_page import FallbackServer
from trxstation.gateway.api.tls import generate_self_signed
from trxstation.https_redirect import location, redirect_response


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def plain_request(port: int, raw: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(raw)
        data = b""
        while chunk := s.recv(4096):
            data += chunk
        return data


def certificate(tmp_path):
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    generate_self_signed(["127.0.0.1"], cert, key)
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(cert, key)
    return ctx, str(cert), str(key)


def test_redirect_keeps_the_name_and_path_and_takes_the_port_of_the_server():
    head = b"GET /api/state?x=1 HTTP/1.1\r\nHost: station.local:9999\r\nUser-Agent: t\r\n\r\n"
    assert location(head, 8444, "192.0.2.5") == "https://station.local:8444/api/state?x=1"
    assert location(b"GET / HTTP/1.1\r\nhost: [fd00::5]:80\r\n\r\n", 8443, "x") == "https://[fd00::5]:8443/"
    assert location(b"GET /a HTTP/1.0\r\n\r\n", 8450, "192.0.2.5") == "https://192.0.2.5:8450/a"     # sans Host
    assert location(b"GET / HTTP/1.1\r\n\r\n", 8450, "fe80::1%3") == "https://[fe80::1]:8450/"


def test_suspicious_host_or_path_never_reaches_the_answer():
    evil = b"GET http://evil.example/x HTTP/1.1\r\nHost: evil.example/<script>\r\n\r\n"
    assert location(evil, 8444, "192.0.2.5") == "https://192.0.2.5:8444/"
    assert location(b"GET /a b HTTP/1.1\r\nHost: a b\r\n\r\n", 8444, "192.0.2.5") == "https://192.0.2.5:8444/a"
    assert location(b"GET /a\x7fb HTTP/1.1\r\n\r\n", 8444, "192.0.2.5") == "https://192.0.2.5:8444/"
    answer = redirect_response(b"\x16\x03garbage", 8443, "192.0.2.5")
    assert answer.startswith(b"HTTP/1.1 302 Found\r\nLocation: https://192.0.2.5:8443/\r\n")
    assert b"Cache-Control: no-store" in answer and b"Connection: close" in answer


def test_site_redirects_plain_http_and_serves_https_on_the_same_port(tmp_path, monkeypatch):
    ctx, _, _ = certificate(tmp_path)
    monkeypatch.setattr(https_site, "SNIFF_S", 0.5)

    async def remote(request):
        return web.Response(text=f"{request.remote} {request.secure}")

    async def scenario():
        app = web.Application()
        app.router.add_get("/who", remote)
        runner = web.AppRunner(app)
        await runner.setup()
        port = free_port()
        site = https_site.make_site(runner, "127.0.0.1", port, ctx)
        assert isinstance(site, https_site.RedirectingSite)
        await site.start()
        try:
            answer = await asyncio.to_thread(plain_request, port,
                                             b"GET /who?a=1 HTTP/1.1\r\nHost: 127.0.0.1:" + str(port).encode() + b"\r\n\r\n")
            assert answer.startswith(b"HTTP/1.1 302 Found\r\n")
            assert f"Location: https://127.0.0.1:{port}/who?a=1\r\n".encode() in answer
            async with aiohttp.ClientSession() as session:
                async with session.get(f"https://127.0.0.1:{port}/who", ssl=False) as resp:
                    assert resp.status == 200
                    assert await resp.text() == "127.0.0.1 True"          # adresse du client et TLS gardés
                async with session.get(f"http://127.0.0.1:{port}/who", allow_redirects=False) as resp:
                    assert resp.status == 302                              # un vrai client HTTP aussi
            silent = await asyncio.to_thread(plain_request, port, b"")    # rien envoyé : fermée après SNIFF_S
            assert silent == b""
        finally:
            await runner.cleanup()
        with socket.socket() as again:                                     # port vraiment rendu
            again.bind(("127.0.0.1", port))

    asyncio.run(scenario())


def test_site_refuses_a_port_already_taken_like_tcpsite(tmp_path):
    ctx, _, _ = certificate(tmp_path)

    async def scenario():
        runner = web.AppRunner(web.Application())
        await runner.setup()
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            try:
                await https_site.make_site(runner, "127.0.0.1", taken.getsockname()[1], ctx).start()
            except OSError:
                pass
            else:
                raise AssertionError("port pris accepté")
            finally:
                await runner.cleanup()

    asyncio.run(scenario())


def test_without_certificate_the_site_is_a_plain_tcpsite():
    async def scenario():
        runner = web.AppRunner(web.Application())
        await runner.setup()
        assert type(https_site.make_site(runner, "127.0.0.1", 0, None)) is web.TCPSite
        await runner.cleanup()

    asyncio.run(scenario())


def test_fallback_page_redirects_plain_http_too(tmp_path):
    _, cert, key = certificate(tmp_path)
    port = free_port()
    server = FallbackServer("console_off", "127.0.0.1", port, cert, key)
    assert server.start()
    try:
        answer = plain_request(port, b"GET /x HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        assert answer.startswith(b"HTTP/1.1 302 Found\r\n")
        assert f"Location: https://127.0.0.1:{port}/x\r\n".encode() in answer
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        with socket.create_connection(("127.0.0.1", port), timeout=5) as raw, \
                ctx.wrap_socket(raw, server_hostname="127.0.0.1") as tls:
            tls.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            data = b""
            while chunk := tls.recv(4096):
                data += chunk
            assert b" 503 " in data.split(b"\r\n", 1)[0]                  # HTTPS : la page de secours, comme avant
    finally:
        server.stop()
