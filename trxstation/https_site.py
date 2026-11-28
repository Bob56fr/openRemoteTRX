# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Site aiohttp qui renvoie HTTP vers HTTPS sur le même port (étape 415 ; principe dans `https_redirect.py`)."""
from __future__ import annotations

import asyncio
import select
import socket
import ssl
import sys
import threading
import time
from collections.abc import Callable

from aiohttp import web

from .https_redirect import MAX_HEAD, MAX_PENDING, SNIFF_S, TLS_HANDSHAKE, head_complete, redirect_response

SELECT_S = 0.5                 # le fil revoit l'ordre d'arrêt au moins aussi souvent


class _RedirectProtocol(asyncio.Protocol):
    def __init__(self, port: int):
        self.port = port
        self.buffer = b""
        self.transport: asyncio.Transport | None = None
        self.timer: asyncio.TimerHandle | None = None

    def connection_made(self, transport) -> None:
        self.transport = transport
        self.timer = asyncio.get_running_loop().call_later(SNIFF_S, transport.abort)

    def data_received(self, data: bytes) -> None:
        if self.transport is None or self.transport.is_closing():
            return
        self.buffer += data
        if head_complete(self.buffer):
            local = self.transport.get_extra_info("sockname") or ("127.0.0.1", 0)
            self.transport.write(redirect_response(self.buffer[:MAX_HEAD], self.port, str(local[0])))
            self.transport.close()

    def eof_received(self) -> bool:
        self.data_received(b"\r\n\r\n")        # requête coupée court : on répond quand même avec ce qu'on a
        return False

    def connection_lost(self, exc) -> None:
        if self.timer is not None:
            self.timer.cancel()


def _listening_sockets(host: str | None, port: int, backlog: int) -> list[socket.socket]:
    """Mêmes adresses qu'asyncio.create_server : toutes les interfaces si `host` est vide."""
    infos = socket.getaddrinfo(host or None, port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE)
    sockets: list[socket.socket] = []
    seen = set()
    try:
        for family, kind, proto, _, address in infos:
            if (family, address) in seen:
                continue
            seen.add((family, address))
            sock = socket.socket(family, kind, proto)
            sockets.append(sock)
            if sys.platform == "win32":
                # Windows : SO_REUSEADDR laisserait ouvrir un port déjà pris (piège de l'étape 405)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if family == socket.AF_INET6 and hasattr(socket, "IPPROTO_IPV6"):
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            sock.bind(address)
            sock.listen(backlog)
            sock.setblocking(False)
    except BaseException:
        for sock in sockets:
            sock.close()
        raise
    return sockets


class _Sniffer:
    """Fil qui accepte les connexions, attend leur premier octet et les rend à la boucle asyncio."""

    def __init__(self, sockets: list[socket.socket], hand: Callable[[socket.socket, bool], None], name: str):
        self.sockets = sockets
        self.hand = hand
        self.closing = threading.Event()
        self.thread = threading.Thread(target=self._run, name=name, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.closing.set()
        self.thread.join(timeout=5)
        for sock in self.sockets:
            sock.close()

    def _run(self) -> None:
        pending: dict[socket.socket, float] = {}
        try:
            while not self.closing.is_set():
                try:
                    readable, _, _ = select.select([*self.sockets, *pending], [], [], SELECT_S)
                except (OSError, ValueError):
                    if self.closing.is_set():
                        break
                    for sock in [s for s in pending if s.fileno() < 0]:
                        pending.pop(sock, None)
                    continue
                now = time.monotonic()
                for sock in readable:
                    if sock in pending:
                        del pending[sock]
                        self._sniff(sock, pending, now)
                    else:
                        self._accept(sock, pending, now)
                for sock, deadline in list(pending.items()):
                    if deadline < now:
                        del pending[sock]
                        sock.close()
        finally:
            for sock in pending:
                sock.close()

    def _accept(self, listener: socket.socket, pending: dict, now: float) -> None:
        try:
            conn, _ = listener.accept()
        except OSError:
            return
        if len(pending) >= MAX_PENDING:
            conn.close()
            return
        conn.setblocking(False)
        pending[conn] = now + SNIFF_S

    def _sniff(self, conn: socket.socket, pending: dict, now: float) -> None:
        try:
            first = conn.recv(1, socket.MSG_PEEK)
        except (BlockingIOError, InterruptedError):
            pending[conn] = now + SNIFF_S
            return
        except OSError:
            conn.close()
            return
        if not first:
            conn.close()
            return
        self.hand(conn, first[0] == TLS_HANDSHAKE)


class RedirectingSite(web.BaseSite):
    """Comme `web.TCPSite` avec TLS, mais une requête HTTP en clair reçoit un renvoi vers HTTPS sur le même port."""

    def __init__(self, runner: web.BaseRunner, host: str | None, port: int, *, ssl_context: ssl.SSLContext,
                 backlog: int = 128) -> None:
        super().__init__(runner, ssl_context=ssl_context, backlog=backlog)
        self._host = host
        self._port = port
        self._bound_port: int | None = None
        self._sniffer: _Sniffer | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._tasks: set[asyncio.Task] = set()

    @property
    def port(self) -> int:
        return self._bound_port if self._bound_port is not None else self._port

    @property
    def name(self) -> str:
        host = self._host or "0.0.0.0"
        return f"https://{f'[{host}]' if ':' in host else host}:{self.port}"

    async def start(self) -> None:
        sockets = _listening_sockets(self._host, self._port, self._backlog)   # port pris : OSError, comme TCPSite
        await super().start()
        self._loop = asyncio.get_running_loop()
        self._bound_port = sockets[0].getsockname()[1]
        self._sniffer = _Sniffer(sockets, self._hand, name=f"https-{self._bound_port}")
        self._sniffer.start()

    async def stop(self) -> None:
        sniffer, self._sniffer = self._sniffer, None
        if sniffer is not None:
            await asyncio.to_thread(sniffer.stop)
        for task in list(self._tasks):
            task.cancel()
        await super().stop()

    # appelé dans le fil : rien d'autre que passer la main à la boucle
    def _hand(self, conn: socket.socket, tls: bool) -> None:
        loop = self._loop
        try:
            if loop is None or loop.is_closed():
                raise RuntimeError
            loop.call_soon_threadsafe(self._adopt, conn, tls)
        except RuntimeError:
            conn.close()

    def _adopt(self, conn: socket.socket, tls: bool) -> None:
        if self._sniffer is None:                    # arrêt en cours
            conn.close()
            return
        task = asyncio.ensure_future(self._connect(conn, tls))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _connect(self, conn: socket.socket, tls: bool) -> None:
        loop = asyncio.get_running_loop()
        try:
            if tls:
                server = self._runner.server
                assert server is not None
                await loop.connect_accepted_socket(server, conn, ssl=self._ssl_context, ssl_handshake_timeout=SNIFF_S)
            else:
                port = self.port
                await loop.connect_accepted_socket(lambda: _RedirectProtocol(port), conn)
        except (OSError, ssl.SSLError, asyncio.TimeoutError, ConnectionError):
            conn.close()                             # poignée ratée, client parti : rien à signaler
        except asyncio.CancelledError:
            conn.close()
            raise


def make_site(runner: web.BaseRunner, host: str | None, port: int,
              ssl_context: ssl.SSLContext | None) -> web.BaseSite:
    """Site aiohttp du port : avec TLS, renvoi de HTTP vers HTTPS ; sans TLS, `TCPSite` ordinaire."""
    if ssl_context is None:
        return web.TCPSite(runner, host, port)
    return RedirectingSite(runner, host, port, ssl_context=ssl_context)
