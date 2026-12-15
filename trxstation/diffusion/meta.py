# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Requêtes signées de la station vers le serveur de diffusion (docs/protocole-diffusion.md § 3), par aiohttp.

aiohttp et non urllib : bascule IPv4 / IPv6 (piège de l'étape 208). Réponses = données non fiables.
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Callable

import aiohttp

from ..httpread import read_capped
from ..online import LinkHealth
from . import protocol as p

TIMEOUT_S = 10.0
CAPTURE_TIMEOUT_S = 30.0      # morceau de 192 ko de la capture : liaison montante lente (4G)


class MetaClient:
    def __init__(self, base_url: str, station: str, key: bytes, clock: Callable[[], float] = time.time,
                 health: LinkHealth | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.station = p.check_station(station)
        self.key = key
        self.clock = clock
        self._last_ts = 0
        self._session: aiohttp.ClientSession | None = None
        self.health = health or LinkHealth("ORT-6104")    # services en ligne (étape 351)
        # un envoi à la fois (lot AN3b) : ts_ms doit ARRIVER croissant au serveur, métadonnées et analyse comprises
        self._lock = asyncio.Lock()

    def _ts(self) -> int:
        self._last_ts = p.next_ts_ms(int(self.clock() * 1000), self._last_ts)
        return self._last_ts

    async def _post(self, action: str, body: bytes, timeout: float | None = None,
                    reply_max: int = p.MAX_BODY) -> tuple[int | None, Any]:
        if self._session is None:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=TIMEOUT_S))
        path = p.api_path(self.station, action)
        start = time.monotonic()
        extra = {} if timeout is None else {"timeout": aiohttp.ClientTimeout(total=timeout)}
        try:
            async with self._session.post(self.base_url + path, data=body,
                                          headers=p.signed_headers(self.key, path, body), **extra) as rep:
                raw = await read_capped(rep.content, reply_max)
                try:
                    obj = json.loads(raw) if raw else None
                except ValueError:
                    obj = None
                self.health.ok(time.monotonic() - start)
                return rep.status, obj
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            self.health.fail()
            return None, None

    async def send_meta(self, access: str, meta: dict[str, Any],
                        silence: str | None = None) -> tuple[int | None, dict[str, int] | None]:
        """Envoie les métadonnées ; renvoie (statut HTTP ou None, nombre d'auditeurs vérifié ou None)."""
        async with self._lock:
            status, obj = await self._post("meta", p.meta_body(self.station, self._ts(), access, meta, silence))
        return status, (p.parse_meta_reply(obj) if status == 200 else None)

    async def send_listener(self, user: str, password: str) -> int | None:
        async with self._lock:
            status, _ = await self._post("auditeur", p.listener_body(self.station, self._ts(), user, password))
        return status

    async def send_analysis(self, access: str, mode: str, results: list[dict[str, Any]],
                            masks: list[dict[str, Any]] | None = None,
                            audio_f_hz: list[float] | None = None) -> int | None:
        """Résultats d'analyse compactés (lot AN3b, § 8 du protocole) ; renvoie le statut HTTP ou None."""
        async with self._lock:
            status, _ = await self._post("analyse", p.analyse_body(self.station, self._ts(), access, mode, results,
                                                                   masks, audio_f_hz))
        return status

    async def send_capture_part(self, access: str, cid: str, size: int, part: int, data: bytes,
                                keep: bool = False, keep_until: int | None = None) -> tuple[int | None, Any]:
        """Un morceau du fichier de capture (lot AN4b ; `keep` : capture sauvegardée, lot AN4d) ;
        renvoie (statut HTTP ou None, réponse)."""
        async with self._lock:
            return await self._post("capture", p.capture_body(self.station, self._ts(), access, cid, size, part, data,
                                                              keep, keep_until),
                                    timeout=CAPTURE_TIMEOUT_S)

    async def send_keep(self, access: str, op: str, cid: str | None = None,
                        until: int | None = None) -> tuple[int | None, Any]:
        """Captures gardées sur le serveur (lot AN4d, § 3.5) : liste, garder, oublier."""
        async with self._lock:
            return await self._post("garde", p.keep_body(self.station, self._ts(), access, op, cid, until),
                                    reply_max=p.KEEP_REPLY_MAX)

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None
