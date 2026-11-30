# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Boucle de l'écran d'état USB (étape 427) : une image de l'état par seconde, écran cherché et repris tout seul.

Lecture seule vis-à-vis de la station : rien n'est commandé, seul l'écran reçoit des octets (usbscreen, liste fermée).
Débranché ou muet : l'écran est recherché toutes les 10 s. Au départ du service, une image « tableau de bord arrêté »
remplace l'état (sinon l'écran garderait la dernière image, trompeuse). Un service tué net laisse l'image figée :
l'heure en haut à droite ne bouge plus.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from pathlib import Path
from typing import Callable

from ..errors import codes
from ..errors.emit import emit_event
from . import usbscreen

log = logging.getLogger(__name__)
SHOW_EVERY_S = 1.0
SEARCH_EVERY_S = 10.0
HISTORY_EVERY_S = 60.0


class ScreenLoop:
    def __init__(self, setting: str, rotate: int, get_state: Callable[[], dict], get_history: Callable[[], dict], *,
                 get_notice: Callable[[], dict | None] = lambda: None,
                 get_final: Callable[[], dict | None] = lambda: None,
                 memory: Path | None = None, uptime: Callable[[], float] | None = None,
                 find: Callable[[], list[str]] = usbscreen.find_ports,
                 is_screen: Callable[[str], bool] = usbscreen.is_screen_port,
                 opener=None, clock: Callable[[], float] = time.time):
        self.setting, self.rotate = setting, rotate
        self.get_state, self.get_history = get_state, get_history
        # Messages (étape 431) : mise à jour en cours, arrêt de l'ordinateur (trxstation/screen_notice.py)
        self.get_notice, self.get_final = get_notice, get_final
        # Identité déjà lue de chaque écran (port -> taille, modèle) : jamais redemandée (étape 433)
        self.memory = memory
        self.uptime = uptime or system_uptime
        self.find, self.is_screen, self.opener, self.clock = find, is_screen, opener, clock
        self.screen: usbscreen.Screen | None = None
        self._history: dict | None = None
        self._history_at = -HISTORY_EVERY_S
        self._failed: str | None = None          # dernier défaut signalé (un seul message par défaut)
        # un envoi en cours dans un fil (tâche annulée à l'arrêt) ne doit pas se mêler à l'image d'arrêt
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ recherche

    def _candidates(self) -> list[str]:
        if self.setting == "auto":
            return self.find()
        # port donné : ouvert seulement s'il porte l'identité d'un écran d'état (jamais le port du poste)
        return [self.setting] if self.is_screen(self.setting) else []

    def _report(self, port: str, error: str) -> None:
        if self._failed != f"{port}|{error}":
            self._failed = f"{port}|{error}"
            emit_event(codes.ORT_6572, logger=log, port=port, erreur=error)

    def connect(self) -> bool:
        """Cherche et ouvre l'écran. Pas d'écran en « auto » = silence (cas normal : la plupart des stations n'en ont
        pas) ; un message seulement pour un port donné à la main ou un écran présent mais inutilisable."""
        try:
            ports = self._candidates()
        except Exception:                        # lecture des ports du système : jamais d'arrêt ni de message
            log.debug("recherche de l'écran d'état impossible", exc_info=True)
            return False
        if ports:
            try:
                from . import render  # noqa: F401  (Pillow : vérifié seulement quand un écran est là)
            except ImportError as exc:
                self._report(ports[0], f"module Pillow absent ({exc})")
                return False
        if not ports:
            if self.setting != "auto":
                self._report(self.setting, "port absent ou pas un écran d'état (identité USB 33C3 attendue)")
            return False
        for port in ports:
            screen = usbscreen.Screen(port, opener=self.opener)
            known = self._known().get(port)
            if known is None and self.uptime() > FRESH_AFTER_BOOT_S:
                # Identité jamais gardée (première mise à jour vers l'étape 433) et ordinateur allumé depuis longtemps :
                # l'écran est sans doute déjà en flux ; le démarrage du flux d'abord, taille habituelle
                known = {"width": 960, "height": 480}
            try:
                info = screen.open(known)
            except Exception as exc:
                self._report(port, str(exc) or type(exc).__name__)
                continue
            if info != known and "model" in info:
                self._remember(port, info)
            self.screen, self._failed = screen, None
            emit_event(codes.ORT_6571, logger=log, port=port, modele=str(info.get("model") or "?"),
                       largeur=screen.size[0], hauteur=screen.size[1])
            return True
        return False

    def _known(self) -> dict:
        if self.memory is None:
            return {}
        try:
            data = json.loads(Path(self.memory).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}

    def _remember(self, port: str, info: dict) -> None:
        if self.memory is None:
            return
        keep = {k: info[k] for k in ("model", "width", "height", "version") if k in info}
        data = self._known()
        data[port] = keep
        try:
            Path(self.memory).parent.mkdir(parents=True, exist_ok=True)
            Path(self.memory).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except OSError:
            log.debug("identité de l'écran pas enregistrée", exc_info=True)

    # ------------------------------------------------------------------ affichage

    def frame(self) -> bytes:
        from . import render                    # Pillow : chargé seulement s'il y a un écran
        now = self.clock()
        notice = self._safe(self.get_notice)
        if notice is not None:
            return render.to_jpeg(_notice_image(render, notice, now), self.screen.size, self.rotate)
        if now - self._history_at >= HISTORY_EVERY_S:
            self._history, self._history_at = self.get_history(), now
        return render.to_jpeg(render.draw(self.get_state(), self._history, now), self.screen.size, self.rotate)

    @staticmethod
    def _safe(fn: Callable[[], dict | None]) -> dict | None:
        try:
            return fn()
        except Exception:
            return None

    def show_once(self) -> bool:
        """Une image ; faux si l'écran est perdu (fermé, à rechercher)."""
        with self._lock:
            return self._show_locked()

    def _show_locked(self) -> bool:
        if self.screen is None:
            return False
        try:
            self.screen.show(self.frame())
            return True
        except Exception as exc:
            self._report(self.screen.port, str(exc) or type(exc).__name__)
            self.screen.close()
            self.screen = None
            return False

    async def run(self) -> None:
        """Ne s'arrête jamais sur une erreur : l'écran est un plus, le tableau de bord continue sans lui."""
        while True:
            try:
                if self.screen is None:
                    if not await asyncio.to_thread(self.connect):
                        await asyncio.sleep(SEARCH_EVERY_S)
                        continue
                start = time.monotonic()
                if await asyncio.to_thread(self.show_once):
                    await asyncio.sleep(max(0.05, SHOW_EVERY_S - (time.monotonic() - start)))
                else:
                    await asyncio.sleep(SEARCH_EVERY_S)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.debug("écran d'état : erreur inattendue", exc_info=True)
                await asyncio.sleep(SEARCH_EVERY_S)

    def _farewell(self) -> None:
        with self._lock:
            self._farewell_locked()

    def _farewell_locked(self) -> None:
        from . import render
        screen = self.screen
        if screen is None:
            return
        try:
            final = self._safe(self.get_final)              # arrêt de l'ordinateur, mise à jour (étape 431)
            if final is not None:
                img = _notice_image(render, final, self.clock())
            else:
                img = render.draw_notice("Tableau de bord arrêté", ["L'état de la station n'est plus mis à jour."],
                                         "warn", None, self.clock())
            screen.show(render.to_jpeg(img, screen.size, self.rotate))
        except Exception:
            pass
        screen.close()
        self.screen = None

    async def goodbye(self) -> None:
        try:
            await asyncio.wait_for(asyncio.to_thread(self._farewell), 3.0)
        except Exception:
            pass


def _notice_image(render, notice: dict, now: float):
    from ..screen_notice import card
    cd = card(notice)
    return render.draw_notice(cd["title"], cd["lines"], cd["tone"], cd["progress"], now)


FRESH_AFTER_BOOT_S = 300.0       # écran redémarré avec l'ordinateur : identité demandée sans risque juste après


def system_uptime() -> float:
    """Durée depuis le démarrage de l'ordinateur (s) : /proc/uptime sous Linux, horloge monotone ailleurs."""
    try:
        return float(Path("/proc/uptime").read_text(encoding="ascii").split()[0])
    except (OSError, ValueError, IndexError):
        return time.monotonic()
