# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Site TLS local du tunnel, dans la passerelle (lot R1b).

Le site écoute sur 127.0.0.1, port choisi par le système, avec le certificat de `<id>.acces.rf-diy.com` ; seul le
client du tunnel (`tunnel.py`) s'y connecte, pour y recopier les connexions des clients relayées. Il sert la même
application que le site principal (`make_app` avec `tunnel=`), à trois différences près :
- l'origine d'un client est l'adresse réelle annoncée par le relais, jamais X-Forwarded-For ni 127.0.0.1 ;
- comptes visiteurs refusés (visiteurs seulement par la box ou un VPN), ni page d'état publique ni autorité ;
- la station donne au client un STUN et se sert pour elle-même des identifiants TURN du relais.
"""
from __future__ import annotations

import asyncio
import logging
import socket
from collections.abc import Callable
from pathlib import Path

from ..errors import codes
from ..errors.emit import emit_event

log = logging.getLogger(__name__)


class _MalformedRequests(logging.Filter):
    """Requête HTTP mal formée venue par le tunnel (robots des journaux CT : sans « Host », ligne illisible…) :
    refusée en 400 par aiohttp, notée en UNE ligne d'information au lieu d'une trace d'erreur (essai de l'étape 664)."""

    def filter(self, record: logging.LogRecord) -> bool:
        exc = record.exc_info[1] if record.exc_info else None
        try:
            from aiohttp.http_exceptions import HttpProcessingError
        except ImportError:                             # pragma: no cover
            return True
        if isinstance(exc, HttpProcessingError):
            record.levelno, record.levelname = logging.INFO, "INFO"
            record.msg, record.args = "accès par Internet : requête HTTP mal formée refusée (%s)", (
                str(getattr(exc, "message", "") or type(exc).__name__).strip()[:80],)
            record.exc_info = record.exc_text = None
        return True


HTTP_LOG = logging.getLogger(__name__ + ".http")      # journal des connexions du site du tunnel (aiohttp)
HTTP_LOG.addFilter(_MalformedRequests())


class TunnelHooks:
    """Ce que l'application du tunnel demande au client du tunnel (rempli par TunnelSite.start)."""

    def __init__(self) -> None:
        self.remote = None

    def source(self, request) -> str:
        peer = request.transport.get_extra_info("peername") if request.transport is not None else None
        port = peer[1] if isinstance(peer, tuple) and len(peer) >= 2 else None
        found = self.remote.source_for(port) if self.remote is not None else ""
        return found or "tunnel-inconnu"          # jamais 127.0.0.1 : un client inconnu reste à part

    def turn(self) -> dict | None:
        return self.remote.turn() if self.remote is not None else None


class TunnelSite:
    def __init__(self, cfg, app_factory: Callable[[TunnelHooks], object], version: str):
        self.cfg, self.app_factory, self.version = cfg, app_factory, version
        self.hooks = TunnelHooks()
        self.runner = None
        self.port: int | None = None
        self.remote = None
        self.task: asyncio.Task | None = None
        self.on_notice: Callable[[str], None] | None = None   # message du service relayé aux clients (étape 669)
        self.alert: Callable[..., object] | None = None         # Notifier.alert : certificat étranger (lot R5)

    def notice(self) -> str:
        """Message d'information du service (lot R4), vide sans tunnel ou sans message."""
        return self.remote.notice if self.remote is not None else ""

    async def start(self, stop: asyncio.Event) -> bool:
        """Démarre le site local et le tunnel ; toute erreur : ORT-4606, la station continue sans."""
        try:
            from aiohttp import web

            from .identity import Identity, server_context
            from .tunnel import RemoteAccess
            identity = Identity(Path(self.cfg.supervisor.state_dir) / "remote_access")
            await asyncio.to_thread(identity.ensure)
            context = server_context()
            remote = RemoteAccess(identity, relay=self.cfg.remote_access.relay,
                                  contact=self.cfg.remote_access.contact, version=self.version,
                                  lang=getattr(self.cfg.supervisor, "notify_lang", "fr") or "fr",
                                  local_port=lambda: self.port, ct_watch=self.cfg.remote_access.ct_watch,
                                  alert=self.alert)

            def reload_certificate() -> None:
                if remote.ident:
                    identity.load_into(context, remote.ident)
            remote.on_certificate = reload_certificate
            if remote.ident:
                identity.load_into(context, remote.ident)
            self.hooks.remote = remote
            self.runner = web.AppRunner(self.app_factory(self.hooks), access_log=None, logger=HTTP_LOG)
            await self.runner.setup()
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 0))
            sock.listen(64)
            sock.setblocking(False)
            self.port = sock.getsockname()[1]
            await web.SockSite(self.runner, sock, ssl_context=context).start()
        except (ImportError, OSError, ValueError) as exc:
            emit_event(codes.ORT_4606, logger=log, erreur=f"{type(exc).__name__}: {exc}"[:120])
            await self.close()
            return False
        remote.on_notice = self.on_notice
        self.remote = remote
        self.task = asyncio.get_running_loop().create_task(remote.run(stop))
        log.info("accès par Internet : site local du tunnel sur 127.0.0.1:%s, relais %s", self.port,
                 self.cfg.remote_access.relay)
        return True

    async def close(self) -> None:
        if self.remote is not None:
            for task in list(self.remote._data_tasks):   # recopies en cours fermées avec la station
                task.cancel()
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None
        if self.runner is not None:
            await self.runner.cleanup()
            self.runner = None
