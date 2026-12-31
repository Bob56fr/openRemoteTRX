# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Serveur de la console web : `trx-console --web` (cette machine) ou `trx-console --reseau` (réseau, étape 233).

Sécurité (cahier § 2 et § 5 ter, décisions de l'utilisateur du 2026-11-17) :
  * mode local : 127.0.0.1 seulement, jeton à usage unique dans l'adresse ouverte, échangé contre un cookie de
    session ; en-tête Host vérifié (pas de « DNS rebinding ») ; arrêt après 30 minutes sans page ouverte ;
  * mode réseau : HTTPS avec le certificat de la station, adresses privées / VPN seulement, connexion avec un compte
    OPÉRATEUR marqué `admin` (relu dans station.toml à chaque connexion), UNE session à la fois (une nouvelle connexion
    ferme l'ancienne et son terminal : jamais de sudo hérité), fermée après `idle_min` sans action et 8 h au plus,
    5 échecs par adresse = blocage 15 minutes, alerte ntfy à chaque connexion ;
  * dans les deux : Origin vérifié pour toute action et pour le terminal ; cookie HttpOnly, SameSite=Strict ; le mot de
    passe sudo ne fait que traverser le terminal (jamais gardé).
La page ne fait que ce que fait openRemoteTRX Console, qui ne peut jamais déclencher d'émission.
"""
from __future__ import annotations

import asyncio
import hmac
import ipaddress
import json
import re
import logging
import os
import secrets
import ssl
import sys
import time
import webbrowser
from collections import deque
from collections.abc import Callable
from pathlib import Path

from aiohttp import WSMsgType, web

from .. import __version__
from ..packaging import python_executable
from ..console import MENU_THEMES, Console, load_help, menu_level, menu_number
from ..i18n import LANGS, LEVELS, NAMES, load_lang, load_level, prefs_path, save_lang, save_level
from ..errors import codes
from ..errors.emit import emit_event
from ..i18n.text import Text
from ..https_site import make_site
from .docs import doc_tiles
from .flow import Flow
from .terminal import IDLE_MARK, Terminal, make_terminal

log = logging.getLogger(__name__)

DEFAULT_PORT = 8765
COOKIE = "trx_console"
IDLE_EXIT_S = 30 * 60              # plus aucune page ouverte depuis 30 min : le serveur s'arrête
SCROLLBACK_CHARS = 200_000         # sortie du terminal rejouée à une page qui se (re)connecte
STATIC = Path(__file__).with_name("static")
NET_SESSION_MAX_S = 8 * 3600       # réseau : session fermée après 8 h, même active
FAIL_LIMIT, FAIL_WINDOW_S, BLOCK_S = 5, 15 * 60, 15 * 60     # 5 échecs en 15 min = adresse bloquée 15 min
GLOBAL_FAIL_LIMIT = 30             # échecs toutes adresses confondues en 15 min : connexions suspendues 15 min
STATIC_FILES = {"app.js": "application/javascript", "app.css": "text/css", "login.js": "application/javascript",
                "vendor/xterm.js": "application/javascript", "vendor/xterm.css": "text/css",
                "vendor/addon-fit.js": "application/javascript", "flow.js": "application/javascript",
                "dash.js": "application/javascript", "mon.js": "application/javascript",
                # page « modèle B » en bêta à /b/ (étape 650, docs/console-web-b-cahier-des-charges.md)
                "b/app.js": "application/javascript", "b/menu.js": "application/javascript", "b/app.css": "text/css"}
# Menus dont une commande en cours ne s'interrompt pas depuis la page B (mise à jour, retour arrière, paquet zip,
# installation de l'assistant : coupés, ils laisseraient la station dans un état incertain ; cahier B § 4.2, Q1).
NO_STOP_METHODS = frozenset({"update", "rollback", "install_zip", "assistant"})
THEME_ICONS = {"station": "📡", "hardware": "📻", "safety": "🚨", "access": "🔑", "features": "✨",
               "troubleshooting": "🔧", "updates": "🔄", "expert": "🔬"}
THEME_COLORS = {"station": "#2fd3c0", "hardware": "#5aa9ff", "safety": "#ff6b5e", "access": "#ffb340",
                "features": "#c084fc", "troubleshooting": "#4ade80", "updates": "#38bdf8", "expert": "#94a3b8"}
# Menus qui dessinent tout l'écran (tableau de bord, éditeur de texte) : toujours dans le terminal (étape 235)
# Menus qui ne s'ouvrent qu'au terminal intégré : plus aucun depuis l'étape 238 (lot W3c). Le tableau de bord (1.3)
# est dessiné par la page elle-même (DASHBOARD) ; station.toml (8.1) se modifie dans un champ de la page.
TERMINAL_MENUS: frozenset[str] = frozenset()
DASHBOARD = "monitor"
# Réponses AUTOMATIQUES de xterm.js, jamais des frappes (étape 654) : focus (ESC [ I / ESC [ O, suivi demandé par
# ConPTY sous Windows), position du curseur (ESC [ l ; c R) et identité du terminal (ESC [ ? … c), réponses aux
# questions de ConPTY rejouées avec l'écran à chaque page ouverte. Transmises, mais la console reste à son menu.
TERMINAL_REPORTS = re.compile(r"(?:\x1b\[[IO]|\x1b\[\d+;\d+R|\x1b\[\?[\d;]*c)+")
MONITORING = "monitoring"                        # 6.5 : tableau des stations suivies dessiné par la page (étape 643)
MAX_EDIT = 512 * 1024                            # station.toml modifiée dans la page : taille maximale
DASH_LOG = 100                                   # lignes du journal du tableau de bord envoyées à la page
# style-src 'unsafe-inline' : xterm.js pose ses propres styles (grille du terminal) ; AUCUN script en ligne permis.
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
       "font-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


class WebConsole:
    def __init__(self, config: Path, *, port: int = DEFAULT_PORT,
                 terminal_factory: Callable[..., Terminal] = make_terminal,
                 console_factory: Callable[[Path], Console] | None = None,
                 clock: Callable[[], float] = time.monotonic, network: bool = False, idle_s: float = 30 * 60,
                 notify: Callable[..., object] | None = None):
        self.config, self.port, self.network, self.idle_s = config, port, network, idle_s
        self.token: str | None = None if network else secrets.token_urlsafe(32)
        self.sessions: set[str] = set()
        self.session: dict | None = None                 # réseau : la session ouverte (une seule à la fois)
        self.failures: dict[str, deque[float]] = {}
        self.all_failures: deque[float] = deque()
        self.blocked: dict[str, float] = {}
        self.notify = notify or (lambda *a, **k: None)
        self.terminal_factory, self.clock = terminal_factory, clock
        # Langue et niveau du compte (menu 0, mêmes préférences que la console texte de la page)
        self.console_factory = console_factory or (lambda path: Console(
            path, ask=lambda _p: "", say=lambda _t: None, lang=load_lang(prefs_path()),
            level=load_level(prefs_path(), path.exists())))
        self.terminal: Terminal | None = None
        self.scrollback: deque[str] = deque()
        self.scroll_len = 0
        self.clients: set[web.WebSocketResponse] = set()
        self.idle = False                                # la console attend au menu : un menu peut être ouvert
        self.last_client = clock()
        self.stop = asyncio.Event()
        self.flow: Flow | None = None                    # menu ouvert en formulaires (étape 235)
        self.flow_factory: Callable[..., Flow] = Flow
        self.sudo_password: str | None = None            # mot de passe sudo de la session, en mémoire seulement
        self.sudo_pending: str | None = None
        self.dash_source = None                          # tableau de bord natif (étape 238) : lecteur du bus d'état
        self.dash_log = None

    # ------------------------------------------------------------------ application

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self.guard])
        app.router.add_get("/", self.index)
        app.router.add_get("/b", self.index_b_slash)
        app.router.add_get("/b/", self.index_b)
        app.router.add_get("/static/{name:.+}", self.static)
        app.router.add_get("/api/state", self.state)
        app.router.add_post("/api/open", self.open_menu)
        app.router.add_post("/api/switch", self.switch_menu)
        app.router.add_post("/api/level", self.set_level)
        app.router.add_post("/api/lang", self.set_lang)
        app.router.add_get("/api/dashboard", self.dashboard)
        app.router.add_get("/api/monitoring", self.monitoring)
        app.router.add_post("/api/stop_tx", self.stop_tx)
        app.router.add_get("/api/report/{name}", self.report_download)
        app.router.add_get("/api/config/{name}", self.config_download)
        app.router.add_get("/api/squelch/{name}", self.squelch_download)
        app.router.add_get("/ws", self.websocket)
        if self.network:
            app.router.add_post("/api/login", self.login)
            app.router.add_get("/api/login", self.login_texts)
            app.router.add_post("/api/logout", self.logout)
        return app

    def allowed_hosts(self) -> set[str]:
        return {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

    def host_ok(self, request: web.Request) -> bool:
        if self.network:                                  # adresse de la station telle que l'appareil la connaît
            return request.host.endswith(f":{self.port}")
        return request.host in self.allowed_hosts()       # DNS rebinding : nom étranger qui pointe vers 127.0.0.1

    @web.middleware
    async def guard(self, request: web.Request, handler):
        if not self.host_ok(request) or (self.network and not private_source(request.remote)):
            return web.Response(status=403, text="Adresse refusée.")
        response = await handler(request)
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    def has_session(self, request: web.Request) -> bool:
        value = request.cookies.get(COOKIE, "")
        if self.network:
            return self.session is not None and bool(value) and hmac.compare_digest(value, self.session["id"]) \
                and not self.session_expired()
        return any(hmac.compare_digest(value, s) for s in self.sessions)

    def same_origin(self, request: web.Request) -> bool:
        origin = request.headers.get("Origin", "")
        if self.network:
            return origin == f"https://{request.host}"
        return origin in {f"http://{h}" for h in self.allowed_hosts()}

    def touch(self) -> None:
        """Action de l'utilisateur (menu ouvert, touche tapée) : la session reste ouverte."""
        if self.session is not None:
            self.session["last"] = self.clock()

    def session_expired(self) -> bool:
        s, now = self.session, self.clock()
        return s is None or now - s["last"] > self.idle_s or now - s["created"] > NET_SESSION_MAX_S

    def close_session(self, reason: str) -> None:
        """Session fermée : terminal (et donc le sudo qu'il retenait) fermé, pages prévenues."""
        if self.session is None:
            return
        log.info("openRemoteTRX Console sur le réseau : session de %s fermée (%s)", self.session["account"], reason)
        self.session = None
        if self.terminal is not None:
            self.terminal.close()
        self.terminal, self.idle = None, False
        self.stop_flow()
        self.flow = None
        self.sudo_password = self.sudo_pending = None
        self.scrollback.clear()
        self.scroll_len = 0
        for ws in list(self.clients):
            asyncio.ensure_future(self._send(ws, {"type": "expired"}))
            asyncio.ensure_future(ws.close())

    # ------------------------------------------------------------------ connexion (réseau)

    def _blocked_for(self, source: str) -> float:
        now = self.clock()
        until = max(self.blocked.get(source, 0.0), self.blocked.get("*", 0.0))
        return max(0.0, until - now)

    def _failed(self, source: str) -> None:
        now = self.clock()
        for key, queue in ((source, self.failures.setdefault(source, deque())), ("*", self.all_failures)):
            queue.append(now)
            while queue and now - queue[0] > FAIL_WINDOW_S:
                queue.popleft()
            limit = FAIL_LIMIT if key != "*" else GLOBAL_FAIL_LIMIT
            if len(queue) >= limit and self.blocked.get(key, 0.0) <= now:
                self.blocked[key] = now + BLOCK_S
                queue.clear()
                self.notify(codes.ORT_4023, source=Text("station.console_all_sources") if key == "*" else key, minutes=BLOCK_S // 60)

    def _check_account(self, login: str, password: str) -> str | None:
        """Compte opérateur ADMINISTRATEUR, actif, non expiré, mot de passe juste : son identifiant, sinon None.
        station.toml est relu à chaque connexion : un compte retiré ou désactivé ne se connecte plus."""
        from datetime import date

        from .. import config as cfgmod
        from ..passwords import verify_password
        try:
            cfg = cfgmod.load(self.config)
        except (OSError, cfgmod.ConfigError):
            verify_password(password, _dummy_hash())
            return None
        client = next((c for c in cfg.clients if c.id.casefold() == login.strip().casefold()), None)   # majuscules indifférentes
        usable = (client is not None and cfg.remote_console.enabled is True and client.admin is True
                  and client.role == "operator" and client.enabled is True and bool(client.password_hash)
                  and not client.expired(date.today()))
        ok = verify_password(password, client.password_hash if usable else _dummy_hash())   # même durée dans tous les cas
        return client.id if usable and ok else None

    async def login(self, request: web.Request) -> web.StreamResponse:
        if not self.same_origin(request):
            raise web.HTTPForbidden()
        source = request.remote or "?"
        wait = self._blocked_for(source)
        if wait > 0:
            return web.json_response({"ok": False, "blocked_min": -(-int(wait) // 60)}, status=429)
        try:
            data = await request.json()
            login, password = str(data.get("id", ""))[:64], str(data.get("password", ""))[:256]
        except (ValueError, AttributeError):
            raise web.HTTPBadRequest()
        account = await asyncio.to_thread(self._check_account, login, password)
        if account is None:
            self._failed(source)
            emit_event(codes.ORT_4021, logger=log, compte=login[:32], source=source,
                       detail="openRemoteTRX Console sur le réseau : identifiant, mot de passe ou droit d'administration refusé")
            return web.json_response({"ok": False}, status=401)
        self.close_session("nouvelle connexion")
        self.failures.pop(source, None)
        now = self.clock()
        self.session = {"id": secrets.token_urlsafe(32), "account": account, "created": now, "last": now,
                        "source": source}
        self.notify(codes.ORT_4022, compte=account, source=source)
        response = web.json_response({"ok": True})
        response.set_cookie(COOKIE, self.session["id"], httponly=True, secure=True, samesite="Strict", path="/")
        return response

    async def login_texts(self, request: web.Request) -> web.StreamResponse:
        t = self.console_factory(self.config).t
        return web.json_response({"lang": t.lang, "ui": {k: t(k) for k in LOGIN_KEYS}})

    async def logout(self, request: web.Request) -> web.StreamResponse:
        if not self.has_session(request) or not self.same_origin(request):
            raise web.HTTPForbidden()
        self.close_session("déconnexion")
        response = web.json_response({"ok": True})
        response.del_cookie(COOKIE, path="/")
        return response

    async def index(self, request: web.Request) -> web.StreamResponse:
        if self.network:
            page = "index.html" if self.has_session(request) else "login.html"
            return web.FileResponse(STATIC / page, headers={"Content-Type": "text/html; charset=utf-8"})
        token = request.query.get("t")
        if token is not None:
            if self.token is None or not hmac.compare_digest(token, self.token):
                return web.Response(status=403, content_type="text/html", text=EXPIRED_PAGE)
            self.token = None                             # usage unique
            session = secrets.token_urlsafe(32)
            self.sessions.add(session)
            response = web.HTTPFound("/")
            response.set_cookie(COOKIE, session, httponly=True, samesite="Strict", path="/")
            raise response
        if not self.has_session(request):
            return web.Response(status=403, content_type="text/html", text=EXPIRED_PAGE)
        return web.FileResponse(STATIC / "index.html", headers={"Content-Type": "text/html; charset=utf-8"})

    async def index_b_slash(self, request: web.Request) -> web.StreamResponse:
        raise web.HTTPFound("/b/")

    async def index_b(self, request: web.Request) -> web.StreamResponse:
        """Page « modèle B » en bêta (étape 650) : même session que la page actuelle (cookie posé par le jeton de `/`
        en local, connexion en réseau), mêmes API ; sans session, comme `/`."""
        if self.network:
            page = "b/index.html" if self.has_session(request) else "login.html"
            return web.FileResponse(STATIC / page, headers={"Content-Type": "text/html; charset=utf-8"})
        if not self.has_session(request):
            return web.Response(status=403, content_type="text/html", text=EXPIRED_PAGE)
        return web.FileResponse(STATIC / "b" / "index.html", headers={"Content-Type": "text/html; charset=utf-8"})

    async def static(self, request: web.Request) -> web.StreamResponse:
        name = request.match_info["name"]
        if name not in STATIC_FILES:                      # liste fermée : rien d'autre n'est servi
            raise web.HTTPNotFound()
        return web.FileResponse(STATIC / name, headers={"Content-Type": f"{STATIC_FILES[name]}; charset=utf-8"})

    # ------------------------------------------------------------------ état et menus

    def describe(self) -> dict:
        con = self.console_factory(self.config)
        t = con.t
        texts = load_help(t.lang)
        items = {key: (label, fn.__name__) for key, label, fn in con.items}
        themes = []
        for number, theme_id, methods in MENU_THEMES:
            entries = []
            for n in range(1, len(methods) + 1):
                key = f"{number}.{n}"
                label, method = items[key]
                help_ = texts.get(method, {})
                entries.append({"key": key, "label": label, "short": label.split(" (", 1)[0],
                                "mode": ("dashboard" if method == DASHBOARD else
                                         "terminal" if method in TERMINAL_MENUS else
                                         "monitoring" if method == MONITORING else "form"),
                                "level": menu_level(method), "visible": con.visible(method),
                                "nostop": method in NO_STOP_METHODS,
                                "role": help_.get("role", ""), "when": help_.get("quand", ""),
                                "changes": help_.get("modifie", ""), "admin": bool(help_.get("admin"))})
            themes.append({"number": number, "id": theme_id, "title": t(f"theme.{theme_id}"),
                           "summary": t(f"theme.{theme_id}.desc"), "icon": THEME_ICONS.get(theme_id, "•"),
                           "color": THEME_COLORS.get(theme_id, "#94a3b8"), "items": entries})
        status = con._gateway_status() if con.config.exists() else None
        rig = status.rig if status is not None and isinstance(status.rig, dict) else {}
        ptt = status.ptt if status is not None and isinstance(status.ptt, dict) else {}
        levels = rig.get("levels") if isinstance(rig.get("levels"), dict) else {}
        release = con.offered(con.update_state())
        return {"webapp": self.webapp(con), "version": __version__, "lang": t.lang, "configured": con.config.exists(),
                "running": bool(con.config.exists() and con.station_running()),
                "safe_mode": con.safe_mode_reason(), "safe_menu": menu_number("clear_safe_mode"),
                "rig": {"connected": bool(rig.get("connected")), "frequency_hz": rig.get("frequency_hz"),
                        "mode": rig.get("mode"), "strength_db": rig.get("strength_db"), "vd": levels.get("VD_METER")},
                "ptt": ptt.get("state") or "RX", "update": release.version if release is not None else None,
                "idle": self.idle and self.terminal is not None and self.terminal.alive,
                "assistant": menu_number("assistant"), "update_menu": menu_number("update"), "ui": {k: t(k) for k in UI_KEYS}, "themes": themes,
                "level": con.level, "langs": [[code, NAMES[code]] for code in LANGS],
                "network": self.network, "docs": doc_tiles(t, t.lang), "depanneur": self.depanneur(con)}

    DEPANNEUR_CACHE_S = 30.0

    def depanneur(self, con: Console) -> str:
        """Lien du dépanneur rempli par la station (étape 474) : recalculé au plus toutes les 30 s (la page interroge
        l'état toutes les secondes ; les journaux sont lus en fin de fichier seulement). Jamais d'exception."""
        cache = getattr(self, "_depanneur_cache", None)
        now = self.clock()
        if cache is not None and now - cache[0] < self.DEPANNEUR_CACHE_S:
            return cache[1]
        from .. import depanneur_link as dl
        findings = None
        try:
            if con.config.exists():
                if getattr(self, "_host_reader", None) is None:
                    from .. import config as cfgmod
                    from .. import hostcheck
                    cfg, _ = cfgmod.load_unchecked(con.config)
                    self._host_reader = hostcheck.cached_reader(cfg)
                report = self._host_reader()
                if report is not None:
                    findings = [f.code for f in report.findings]
            url = dl.station_link(con.config, lang=getattr(con.t, "lang", None), safe_mode=bool(con.safe_mode_reason()),
                                  findings=findings)
        except Exception:                                  # un lien moins rempli plutôt qu'une console en panne
            url = dl.URL
        self._depanneur_cache = (now, url)
        return url

    @staticmethod
    def webapp(con: Console) -> dict | None:
        """Lien vers l'application web de la station (page de pilotage), sous l'état de la station (étape 343) : le
        schéma et le port seulement ; la page y met le NOM par lequel la console a été ouverte (l'adresse qui marche
        depuis cet appareil). `local` : passerelle sur 127.0.0.1, injoignable d'un autre appareil."""
        if not con.config.exists():
            return None
        from .. import config as cfgmod
        try:
            cfg, _ = cfgmod.load_unchecked(con.config)
        except (cfgmod.ConfigError, OSError):
            return None
        n, db = cfg.network, cfg.dashboard
        # tableau de bord des signes vitaux (étape 385) : ses adresses exactes (il vérifie l'en-tête Host, et n'écoute
        # jamais sur toutes les adresses) ; None s'il est hors service
        dash_hosts = [a for a in _dashboard_listen(cfg) if a not in ("127.0.0.1", "localhost", "::1")]
        dashboard = {"scheme": "https" if n.tls_cert and dash_hosts else "http", "port": db.port,
                     "hosts": dash_hosts} if db.enabled is True else None
        rc = cfg.remote_console               # console sur le réseau : désactivée = mention et menu 4.6 (étape 405)
        console_on = bool(rc.enabled is True and n.tls_cert and n.gateway_bind not in ("", "127.0.0.1", "localhost", "::1"))
        return {"scheme": "https" if n.tls_cert else "http", "port": n.gateway_port,
                "local": n.gateway_bind in ("", "127.0.0.1", "localhost", "::1"), "dashboard": dashboard,
                "console": {"enabled": console_on, "menu": menu_number("remote_console")}}

    async def state(self, request: web.Request) -> web.StreamResponse:
        if not self.has_session(request):
            raise web.HTTPForbidden()
        return web.json_response(await asyncio.to_thread(self.describe))

    async def set_level(self, request: web.Request) -> web.StreamResponse:
        """Niveau d'affichage (étape 234) : le même fichier de préférences que le menu 0 de la console."""
        if not self.has_session(request) or not self.same_origin(request):
            raise web.HTTPForbidden()
        try:
            level = str((await request.json()).get("level", ""))
        except (ValueError, AttributeError):
            raise web.HTTPBadRequest()
        if level not in LEVELS:
            raise web.HTTPBadRequest()
        self.touch()
        return web.json_response({"ok": save_level(prefs_path(), level)})

    async def set_lang(self, request: web.Request) -> web.StreamResponse:
        """Langue choisie dans la page (étape 235) : le même fichier de préférences que le menu 0. La console du
        terminal, si elle attend à son menu, est relancée dans la nouvelle langue."""
        if not self.has_session(request) or not self.same_origin(request):
            raise web.HTTPForbidden()
        try:
            lang = str((await request.json()).get("lang", ""))
        except (ValueError, AttributeError):
            raise web.HTTPBadRequest()
        if lang not in LANGS:
            raise web.HTTPBadRequest()
        self.touch()
        saved = save_lang(prefs_path(), lang)
        if self.terminal is not None and self.terminal.alive and self.idle:
            self.terminal.close()
            self.terminal, self.idle = None, False
            self.scrollback.clear()
            self.scroll_len = 0
            self.broadcast({"type": "output", "data": "\x1bc"})          # écran du terminal effacé
        return web.json_response({"ok": saved})

    async def open_menu(self, request: web.Request) -> web.StreamResponse:
        if not self.has_session(request) or not self.same_origin(request):
            raise web.HTTPForbidden()
        try:
            data = await request.json()
            key, in_terminal = str(data.get("key", "")), data.get("terminal") is True
        except (ValueError, AttributeError):
            raise web.HTTPBadRequest()
        methods = {"0": "language"} | {f"{n}.{i}": m for n, _, ms in MENU_THEMES for i, m in enumerate(ms, 1)}
        if key not in methods:
            raise web.HTTPBadRequest()
        if methods[key] == DASHBOARD and not in_terminal:  # lecture seule : jamais en conflit avec un menu en cours
            self.touch()
            return web.json_response({"ok": True, "mode": "dashboard"})
        if self.flow is not None and self.flow.alive:     # un seul menu à la fois, formulaires ou terminal
            return web.json_response({"ok": False, "busy": "flow"}, status=409)
        if in_terminal or methods[key] in TERMINAL_MENUS:
            self.ensure_terminal()
            if not self.idle:                             # un menu est en cours : ne jamais taper dans ses questions
                return web.json_response({"ok": False, "busy": True}, status=409)
            self.idle = False
            self.touch()
            self.terminal.write(key + "\r")
            return web.json_response({"ok": True, "mode": "terminal", "full": methods[key] == "monitor"})
        if self.terminal is not None and self.terminal.alive and not self.idle:
            return web.json_response({"ok": False, "busy": True}, status=409)
        self.touch()
        await self.start_flow(key)
        return web.json_response({"ok": True, "mode": "form"})

    def no_stop(self, flow) -> bool:
        """Commande en cours d'un menu qui ne s'interrompt pas (NO_STOP_METHODS) : la page B n'offre pas « Arrêter »."""
        methods = {f"{n}.{i}": m for n, _, ms in MENU_THEMES for i, m in enumerate(ms, 1)}
        return methods.get(flow.key) in NO_STOP_METHODS and bool(getattr(flow, "cmd", False))

    async def switch_menu(self, request: web.Request) -> web.StreamResponse:
        """Ouvrir un menu depuis la page B (étape 650, cahier B § 4.2) : le menu ouvert est fermé d'un bloc s'il est
        fini ou attend à SA liste de choix (état relu ici même : jamais de course avec une réponse en route) ; sinon
        refus 409 avec son état, et la page demande ; `force` (confirmé par l'opérateur) l'arrête, sauf commande en
        cours d'un menu qui ne s'interrompt pas. Toujours UN SEUL menu à la fois.
        Lot B2 (étape 654) : `terminal` ouvre le menu dans le terminal (mêmes règles pour le menu en formulaires, le
        numéro n'est tapé que si la console texte attend à son menu) ; `direct` ouvre le vrai menu 6.5 au lieu du
        tableau des stations suivies."""
        if not self.has_session(request) or not self.same_origin(request):
            raise web.HTTPForbidden()
        try:
            data = await request.json()
            key, force = str(data.get("key", "")), data.get("force") is True
            in_terminal, direct = data.get("terminal") is True, data.get("direct") is True
        except (ValueError, AttributeError):
            raise web.HTTPBadRequest()
        methods = {"0": "language"} | {f"{n}.{i}": m for n, _, ms in MENU_THEMES for i, m in enumerate(ms, 1)}
        if key not in methods:
            raise web.HTTPBadRequest()
        method = methods[key]
        if not in_terminal and (method == DASHBOARD or (method == MONITORING and not direct)):
            self.touch()                                  # pages en lecture seule : jamais en conflit avec un menu
            return web.json_response({"ok": True, "mode": "dashboard" if method == DASHBOARD else "monitoring"})
        to_terminal = in_terminal or method in TERMINAL_MENUS
        terminal_busy = self.terminal is not None and self.terminal.alive and not self.idle
        flow, left = self.flow, None
        if flow is not None and flow.alive:
            if flow.key == key and not to_terminal:
                return web.json_response({"ok": True, "mode": "form", "same": True})
            state = getattr(flow, "state", "running")
            if state != "home":
                nostop = self.no_stop(flow)
                if not force or nostop:
                    return web.json_response({"ok": False, "busy": "flow", "key": flow.key, "state": state,
                                              "nostop": nostop}, status=409)
            if terminal_busy:
                return web.json_response({"ok": False, "busy": True}, status=409)
            flow.stop()
            left = flow.key
        elif terminal_busy:
            return web.json_response({"ok": False, "busy": True}, status=409)
        self.touch()
        if to_terminal:
            self.ensure_terminal()
            if not self.idle:                             # console texte pas encore à son menu : ne rien y taper
                return web.json_response({"ok": False, "busy": True, "left": left}, status=409)
            self.idle = False
            self.terminal.write(key + "\r")
            return web.json_response({"ok": True, "mode": "terminal", "full": method == DASHBOARD, "left": left})
        await self.start_flow(key)
        return web.json_response({"ok": True, "mode": "form", "left": left})

    # ------------------------------------------------------------------ tableau de bord natif (étape 238)

    def dash_snapshot(self, net_detail: bool) -> dict:
        """Mêmes panneaux et même journal que trx-monitor (`monitor/model.py`), en données pour la page."""
        from .. import config as cfgmod
        from ..monitor.model import EventLog, build_panels
        from ..monitor.source import StatusSource
        if self.dash_source is None:
            try:
                cfg = cfgmod.load(self.config)
            except (cfgmod.ConfigError, OSError) as exc:
                problems = getattr(exc, "problems", None) or [str(exc)]
                return {"ok": False, "error": "; ".join(problems)[:500]}
            from .. import hostcheck, usbcheck
            self.dash_source = StatusSource(cfg.supervisor.status_path, cfg.supervisor.state_dir,
                                            cfg.supervisor.stale_after_s,
                                            usb_reader=usbcheck.cached_reader(**usbcheck.for_config(cfg)),
                                            host_reader=hostcheck.cached_reader(cfg))
            self.dash_log = EventLog()
        snap = self.dash_source.poll()
        t = self.dash_translator()                       # langue de la page (lot L3), relue à chaque appel
        self.dash_log.t = t
        self.dash_log.observe(snap)
        ptt = snap.status.ptt.get("state") if snap.status is not None and isinstance(snap.status.ptt, dict) else None
        panels = [{"key": p.key, "title": p.title, "rows": [[r.label, r.text, r.level] for r in p.rows]}
                  for p in build_panels(snap, net_detail, t=t)]
        for p in panels:                                  # la console elle-même : qui la tient en ce moment
            if p["key"] == "connexion":
                p["rows"].append(self.console_row(t))
        return {"ok": True, "fresh": snap.gateway_fresh, "ptt": ptt or "", "safe_mode": snap.safe_mode or "",
                "panels": panels, "net_button": t("net.detail_hide") if net_detail else t("net.detail_show"),
                "log": self.dash_log.entries()[-DASH_LOG:]}          # [{text, level}] : rouge = level bad

    def console_row(self, t) -> list:
        """Ligne « Console » : session réseau (compte, adresse, durée) ou navigateur de la station (mode local)."""
        s = self.session
        if self.network and s is not None:
            since = int(self.clock() - s["created"])
            duration = f"{since // 3600:02d}:{since % 3600 // 60:02d}"
            return [t("label.console"), t("console.network", account=s["account"], source=s.get("source", "?"),
                                          duration=duration), "info"]
        return [t("label.console"), t("console.local"), "info"]

    @staticmethod
    def dash_translator():
        from ..i18n import Translator
        return Translator(load_lang(prefs_path()), "monitor")

    async def dashboard(self, request: web.Request) -> web.StreamResponse:
        """Lecture seule, rafraîchie par la page. Ne prolonge pas la session : seule une action le fait."""
        if not self.has_session(request):
            raise web.HTTPForbidden()
        return web.json_response(await asyncio.to_thread(self.dash_snapshot, request.query.get("net") == "1"))

    def monitoring_snapshot(self) -> dict:
        """Tableau des stations suivies (menu 6.5, monitoring lot 2, étape 643) : lu dans `monlink/status.json`
        (écrit par le module « monlink »), textes calculés par la console comme la version texte du menu. Lecture
        seule : aucune action d'ici, les actions passent par le menu lui-même."""
        from ..console import config_state_dir
        con = self.console_factory(self.config)
        try:
            status = json.loads((config_state_dir(self.config) / "monlink" / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            status = None
        if not isinstance(status, dict) or not status.get("enabled"):
            text = con.t("monitoring.off", menu=menu_number("features_switch"), start=menu_number("start"))
            return {"ok": False, "message": text.strip()}
        links = status.get("links") if isinstance(status.get("links"), list) else []
        nobody = con.t("monitoring.situation.nobody")

        def names(role: str) -> str:
            return ", ".join(str(l.get("pseudo") or "?") for l in links if isinstance(l, dict) and l.get("role") == role) or nobody
        return {"ok": True, "pseudo": status.get("pseudo") or con.t("monitoring.summary.no_pseudo"),
                "problem": status.get("problem") or "",
                "situation": con.t("monitoring.situation", helping=names("receiver"), helped_by=names("emitter")).strip(),
                "rows": con.monitoring_board(status)}

    async def monitoring(self, request: web.Request) -> web.StreamResponse:
        """Lecture seule, rafraîchie par la page ; ne prolonge pas la session (comme le tableau de bord)."""
        if not self.has_session(request):
            raise web.HTTPForbidden()
        return web.json_response(await asyncio.to_thread(self.monitoring_snapshot))

    async def report_download(self, request: web.Request) -> web.StreamResponse:
        """Rapport de dépannage du menu 6.3 téléchargé depuis la page (étape 359) : session exigée, NOM au format du
        rapport seulement (`trx-remote-rapport-AAAAMMJJ-HHMM.zip`), et seulement dans le dossier où le menu 6.3 l'écrit
        (Bureau du compte de la console) : jamais un autre fichier ni un autre dossier. Étape 416 : aussi le rapport
        d'une station aidée copié par le choix 10 du menu 6.5 (`rapport-<pseudo>-AAAAMMJJ-HHMMSS.zip`), mêmes règles."""
        if not self.has_session(request):
            raise web.HTTPForbidden()
        name = request.match_info["name"]
        if not (REPORT_NAME.fullmatch(name) or PEER_REPORT_NAME.fullmatch(name)):
            raise web.HTTPNotFound()
        from ..report import desktop_dir
        folder = desktop_dir()
        path = folder / name
        try:
            if path.resolve().parent != folder.resolve() or not path.is_file():
                raise web.HTTPNotFound()
        except OSError:
            raise web.HTTPNotFound() from None
        self.touch()
        return web.FileResponse(path, headers={"Content-Type": "application/zip",
                                               "Content-Disposition": f'attachment; filename="{name}"'})

    async def config_download(self, request: web.Request) -> web.StreamResponse:
        """Copie de station.toml du menu 8.5 (étape 399) : session exigée, NOM au format de la copie seulement
        (`station-AAAAMMJJ-HHMM.toml`), et seulement sur le Bureau du compte de la console : jamais un autre fichier."""
        if not self.has_session(request):
            raise web.HTTPForbidden()
        name = request.match_info["name"]
        if not CONFIG_COPY_NAME.fullmatch(name):
            raise web.HTTPNotFound()
        from ..report import desktop_dir
        folder = desktop_dir()
        path = folder / name
        try:
            if path.resolve().parent != folder.resolve() or not path.is_file():
                raise web.HTTPNotFound()
        except OSError:
            raise web.HTTPNotFound() from None
        self.touch()
        return web.FileResponse(path, headers={"Content-Type": "application/toml; charset=utf-8",
                                               "Content-Disposition": f'attachment; filename="{name}"'})

    async def squelch_download(self, request: web.Request) -> web.StreamResponse:
        """Export de l'étalonnage du squelch du menu 2.10 (étape 411) : session exigée, NOM au format de l'export
        seulement (`squelch-<modèle>-AAAAMMJJ-HHMM.zip`), et seulement sur le Bureau du compte de la console."""
        if not self.has_session(request):
            raise web.HTTPForbidden()
        name = request.match_info["name"]
        if not SQUELCH_EXPORT_NAME.fullmatch(name):
            raise web.HTTPNotFound()
        from ..report import desktop_dir
        folder = desktop_dir()
        path = folder / name
        try:
            if path.resolve().parent != folder.resolve() or not path.is_file():
                raise web.HTTPNotFound()
        except OSError:
            raise web.HTTPNotFound() from None
        self.touch()
        return web.FileResponse(path, headers={"Content-Type": "application/zip",
                                               "Content-Disposition": f'attachment; filename="{name}"'})

    async def stop_tx(self, request: web.Request) -> web.StreamResponse:
        """STOP TX du tableau de bord : « T 0 » direct à rigctld (`monitor/actions.py`), comme la touche s de
        trx-monitor. Ne peut que COUPER une émission, jamais en déclencher une."""
        if not self.has_session(request) or not self.same_origin(request):
            raise web.HTTPForbidden()
        from .. import config as cfgmod
        from ..monitor.actions import stop_tx
        self.touch()
        try:
            cfg = cfgmod.load(self.config)
        except (cfgmod.ConfigError, OSError):
            return web.json_response({"ok": False, "message": "station.toml illisible : STOP TX impossible d'ici "
                                                              "(bouton STOP de la page de pilotage)"})
        t = self.dash_translator()
        ok, message = await asyncio.to_thread(stop_tx, cfg, t)
        if self.dash_log is not None:
            self.dash_log.record(t("app.stop_line", message=message), "bad")   # toujours bien visible
        return web.json_response({"ok": ok, "message": message})

    # ------------------------------------------------------------------ menus en formulaires (étape 235)

    async def start_flow(self, key: str) -> None:
        con = self.console_factory(self.config)
        label = con.t("menu.language") if key == "0" else next(lbl for k, lbl, _ in con.items if k == key)
        mine: list = []

        def on_event(event: dict) -> None:
            # un menu fermé pour en ouvrir un autre (page B) finit après coup : ses derniers messages ne vont plus
            # aux pages, qui montrent déjà le nouveau
            if mine and self.flow is mine[0]:
                self.on_flow_event(event)

        self.flow = self.flow_factory(key, label, self.config, on_event, network=self.network)
        mine.append(self.flow)
        self.broadcast({"type": "flow_start", "flow": self.flow.summary()})
        await self.flow.start()

    def stop_flow(self) -> None:
        if self.flow is not None:
            self.flow.stop()

    def on_flow_event(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "sudo":
            if event.get("retry") == 0 and self.sudo_password is not None and self.flow is not None:
                self.flow.password(self.sudo_password)     # déjà donné dans cette session : pas redemandé
                return
            self.sudo_password = None
        elif kind == "sudo_ok":
            if self.sudo_pending is not None:
                self.sudo_password, self.sudo_pending = self.sudo_pending, None
            return
        elif kind == "sudo_bad":
            self.sudo_password = self.sudo_pending = None
        if kind in ("sudo", "sudo_bad") and self.flow is not None:
            self.flow.events.append(event)               # rejoué à une page qui se reconnecte (aucun secret)
        self.broadcast({"type": "flow", "event": event})

    def broadcast(self, message: dict) -> None:
        for ws in list(self.clients):
            asyncio.ensure_future(self._send(ws, message))

    def flow_message(self, data: dict) -> None:
        flow = self.flow
        if flow is None:
            return
        kind = data.get("type")
        if kind == "flow_stop":
            self.touch()
            flow.stop()
            return
        if not flow.alive:
            return
        if kind == "flow_answer" and isinstance(data.get("value"), str):
            self.touch()
            label = data.get("label") if isinstance(data.get("label"), str) else ""
            flow.answer(data["value"][:4096], label[:200])
        elif kind == "flow_edit":                          # éditeur de station.toml dans la page (8.1)
            self.touch()
            text = data.get("text")
            flow.edit(text[:MAX_EDIT] if isinstance(text, str) and data.get("cancel") is not True else None)
        elif kind == "flow_stdin" and isinstance(data.get("data"), str):
            self.touch()
            flow.stdin(data["data"][:4096])
        elif kind == "flow_password" and isinstance(data.get("value"), str):
            self.touch()
            self.sudo_pending = data["value"][:256]
            flow.password(self.sudo_pending)
            flow.record({"type": "sudo_sent"})            # la question du mot de passe est close (jamais la valeur)

    # ------------------------------------------------------------------ terminal

    def ensure_terminal(self) -> None:
        if self.terminal is not None and self.terminal.alive:
            return
        env = dict(os.environ, TRX_CONSOLE_WEB="1", TERM="xterm-256color", COLORTERM="truecolor")
        cmd = [python_executable(windowed=False), "-m", "trxstation.console", "--texte", "--config", str(self.config)]
        self.idle = False
        self.terminal = self.terminal_factory(cmd, env, self.on_output, self.on_exit)
        self.terminal.start(asyncio.get_running_loop())

    def on_output(self, text: str) -> None:
        if IDLE_MARK in text:
            self.idle = True
            text = text.replace(IDLE_MARK, "")
        if not text:
            return
        self.scrollback.append(text)
        self.scroll_len += len(text)
        while self.scroll_len > SCROLLBACK_CHARS and len(self.scrollback) > 1:
            self.scroll_len -= len(self.scrollback.popleft())
        for ws in list(self.clients):
            asyncio.ensure_future(self._send(ws, {"type": "output", "data": text}))

    def on_exit(self) -> None:
        self.idle = False
        self.on_output("\r\n[openRemoteTRX Console terminée : actualiser la page pour la relancer en faisant F5 dans votre navigateur web]\r\n")

    async def _send(self, ws: web.WebSocketResponse, message: dict) -> None:
        try:
            await ws.send_str(json.dumps(message))
        except (ConnectionError, RuntimeError):
            self.clients.discard(ws)

    async def websocket(self, request: web.Request) -> web.StreamResponse:
        if not self.has_session(request) or not self.same_origin(request):
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=64 * 1024)
        await ws.prepare(request)
        self.ensure_terminal()
        self.clients.add(ws)
        await self._send(ws, {"type": "output", "data": "".join(self.scrollback)})
        if self.flow is not None:
            await self._send(ws, {"type": "flow_start", "flow": self.flow.summary()})
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except ValueError:
                    continue
                if str(data.get("type", "")).startswith("flow_"):
                    self.flow_message(data)
                elif data.get("type") == "input" and isinstance(data.get("data"), str) and self.terminal is not None:
                    if not TERMINAL_REPORTS.fullmatch(data["data"]):   # quelqu'un tape : la console n'attend plus au menu
                        self.idle = False
                    self.touch()
                    self.terminal.write(data["data"][:4096])
                elif data.get("type") == "resize" and self.terminal is not None:
                    rows, cols = data.get("rows"), data.get("cols")
                    if isinstance(rows, int) and isinstance(cols, int) and 5 <= rows <= 300 and 20 <= cols <= 500:
                        self.terminal.resize(rows, cols)
        finally:
            self.clients.discard(ws)
            self.last_client = self.clock()
        return ws

    async def watchdog(self, period_s: float = 30) -> None:
        while not self.stop.is_set():
            await asyncio.sleep(period_s)
            if self.network:                              # service permanent : seule la session se ferme
                if self.session is not None and self.session_expired():
                    self.close_session("inactivité")
            elif not self.clients and self.clock() - self.last_client > IDLE_EXIT_S:
                self.stop.set()

    # ------------------------------------------------------------------ lancement

    async def serve(self, *, open_browser: bool = True, announce: Callable[[str], None] = print,
                    bind: str = "127.0.0.1", ssl_context: ssl.SSLContext | None = None) -> bool:
        """Mode local : 127.0.0.1, port suivant si le sien est pris. Mode réseau : `bind` et `ssl_context` donnés par
        `run_network`, port fixe (celui que la page de pilotage annonce). Faux si la console n'a pas démarré."""
        from ..asyncio_noise import install_quiet_handler
        install_quiet_handler(asyncio.get_running_loop())   # Windows : page fermée brutalement = bruit, pas une panne
        runner = web.AppRunner(self.app(), access_log=None)
        await runner.setup()
        site = None
        for port in range(self.port, self.port + (1 if self.network else 20)):
            try:
                site = make_site(runner, bind, port, ssl_context)   # réseau : http:// renvoyé vers https://
                await site.start()
                self.port = port
                break
            except OSError:
                site = None
        if site is None:
            if self.network:
                emit_event(codes.ORT_4024, logger=log, raison=f"port {self.port} déjà pris sur {bind}")
            else:
                announce("Aucun port libre entre {} et {} : console web non lancée.".format(self.port, self.port + 19))
            await runner.cleanup()
            return False
        if self.network:
            log.info("openRemoteTRX Console sur le réseau : https://%s:%d/", bind, self.port)
        else:
            url = f"http://127.0.0.1:{self.port}/?t={self.token}"
            announce(UI_START.format(url=url, port=self.port))
            if open_browser and not os.environ.get("SSH_CONNECTION"):
                try:
                    webbrowser.open(url)
                except Exception:
                    pass
        if os.name == "posix":                              # arrêt du service (systemd) : terminal fermé proprement
            import signal
            for sig in (signal.SIGHUP, signal.SIGTERM):
                try:
                    asyncio.get_running_loop().add_signal_handler(sig, self.stop.set)
                except (NotImplementedError, RuntimeError, ValueError):
                    pass
        watchdog = asyncio.create_task(self.watchdog())
        try:
            await self.stop.wait()
        finally:
            watchdog.cancel()
            if self.terminal is not None:
                self.terminal.close()
            self.stop_flow()
            await runner.cleanup()
        return True


UI_KEYS = ("web.title", "web.search", "web.expand", "web.collapse", "web.language", "web.open", "web.busy",
           "web.running", "web.stopped", "web.not_configured", "web.safe_mode", "web.safe_mode_open", "web.console_off", "web.tx", "web.rx", "web.update", "web.role",
           "web.when", "web.changes", "web.admin", "web.terminal", "web.hide", "web.show", "web.click_open",
           "web.tap_open", "web.no_rig", "web.first_use", "web.logout", "web.level", "level.basic", "level.normal",
           "level.expert", "level.basic.desc", "level.normal.desc", "level.expert.desc", "web.flow.close",
           "web.flow.stop", "web.flow.send", "web.flow.free", "web.flow.yes", "web.flow.no", "web.flow.continue",
           "web.flow.generate", "web.flow.confirm", "web.flow.cancel", "web.flow.keep", "web.flow.sudo",
           "web.flow.sudo_bad", "web.flow.input", "web.flow.done", "web.flow.running", "web.flow.terminal", "web.max",
           "web.flow.busy", "web.flow.tab", "web.version", "web.update_open", "web.dash.stop", "web.dash.close", "web.dash.stale", "web.report.download",
           "web.dash.log", "web.edit.save", "web.edit.cancel", "web.edit.hint", "web.webapp", "web.webapp_open", "web.dashboard",
           "web.dashboard_open", "web.discussions", "web.discord", "web.depanneur", "web.depanneur_open",
           "web.mon.title", "web.mon.open", "web.mon.hint", "web.mon.empty", "web.mon.col.station", "web.mon.col.state",
           "web.mon.col.age", "web.mon.col.worst", "web.mon.col.assist", "web.mon.col.report",
           "web.config.download", "web.squelch.download", "web.b.ask_text", "web.b.ask_title", "web.b.back_old",
           "web.b.beta", "web.b.burger", "web.b.guides", "web.b.hello", "web.b.help", "web.b.home", "web.b.leave",
           "web.b.leave_open", "web.b.leave_term", "web.b.left", "web.b.let_finish", "web.b.menus", "web.b.none", "web.b.nostop_text",
           "web.b.pick", "web.b.quit", "web.b.recent", "web.b.reopen", "web.b.run_text",
           "web.b.run_title", "web.b.search", "web.b.stay", "web.b.stop", "web.b.stop_open", "web.b.stop_term", "web.b.submenu",
           "web.b.try")

UI_START = ("\nConsole web de la station : {url}\n"
            "  Adresse à usage unique, à ouvrir sur CETTE machine (navigateur ouvert tout seul s'il y en a un).\n"
            "  Depuis un autre PC : ssh -L {port}:127.0.0.1:{port} <compte>@<station>, puis cette adresse.\n"
            "  Ctrl+C pour arrêter ; arrêt seul après 30 minutes sans page ouverte.\n")

EXPIRED_PAGE = ("<!doctype html><meta charset=utf-8><title>openRemoteTRX Console</title>"
                "<p style='font-family:sans-serif;margin:2em'>Lien expiré ou déjà utilisé. Relancer "
                "<code>trx-console --web</code> sur la station et ouvrir la nouvelle adresse.</p>")


LOGIN_KEYS = ("web.login.title", "web.login.id", "web.login.password", "web.login.submit", "web.login.bad",
              "web.login.blocked", "web.login.note")


_DUMMY: list[str] = []


_DASH_CACHE: dict = {"t": -1e9, "key": None, "listen": []}
DASH_CACHE_S = 60.0


def _dashboard_listen(cfg) -> list[str]:
    """Adresses du tableau de bord (étape 386 : automatiques si [dashboard] listen est vide), relues au plus une fois
    par minute : la page interroge l'état toutes les secondes, et la recherche des adresses lance « hostname -I »."""
    from ..dashboard.settings import listen_addresses
    key = (tuple(cfg.dashboard.listen) if isinstance(cfg.dashboard.listen, list) else None,
           cfg.network.gateway_bind, bool(cfg.network.tls_cert), cfg.network.allow_insecure_http)
    now = time.monotonic()
    if _DASH_CACHE["key"] != key or now - _DASH_CACHE["t"] > DASH_CACHE_S:
        try:
            listen = listen_addresses(cfg)
        except Exception:                                  # une adresse introuvable ne gêne pas la console
            listen = []
        _DASH_CACHE.update(t=now, key=key, listen=listen)
    return list(_DASH_CACHE["listen"])


def _dummy_hash() -> str:
    """Empreinte d'un mot de passe au hasard : un compte inconnu coûte le même calcul qu'un vrai (pas d'indice)."""
    if not _DUMMY:
        from ..passwords import hash_password
        _DUMMY.append(hash_password(secrets.token_hex(16)))
    return _DUMMY[0]


REPORT_NAME = re.compile(r"trx-remote-rapport-\d{8}-\d{4}\.zip")    # rapport du menu 6.3 (report.py)
# rapport REÇU d'une station aidée, copié sur le Bureau par le choix 10 du menu 6.5 (monlink/engine.py, étape 416)
PEER_REPORT_NAME = re.compile(r"rapport-[A-Za-z0-9_-]{1,80}-\d{8}-\d{6}\.zip")
CONFIG_COPY_NAME = re.compile(r"station-\d{8}-\d{4}\.toml")              # copie de station.toml du menu 8.5
SQUELCH_EXPORT_NAME = re.compile(r"squelch-\d{1,6}-\d{8}-\d{4}\.zip")   # export du menu 2.10 (étape 411)


def private_source(remote: str | None) -> bool:
    """Réseau local, VPN (dont 100.64.0.0/10 des VPN maillés) ou cette machine : jamais une adresse publique."""
    try:
        ip = ipaddress.ip_address((remote or "").split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    cgnat = ipaddress.ip_network("100.64.0.0/10")
    return ip.is_private or ip.is_loopback or ip.is_link_local or (ip.version == 4 and ip in cgnat)


def run(config: Path, port: int = DEFAULT_PORT) -> int:
    try:
        asyncio.run(WebConsole(config, port=port).serve())
    except KeyboardInterrupt:
        pass
    return 0


def run_network(config: Path) -> int:
    """`trx-console --reseau` : service permanent (systemd sous Debian, superviseur sous Windows)."""
    from .. import config as cfgmod
    from ..logsetup import setup_logging
    from ..supervisor.notify import Notifier
    setup_logging("console-reseau")
    try:
        cfg = cfgmod.load(config)
    except (OSError, cfgmod.ConfigError) as exc:
        emit_event(codes.ORT_4024, logger=log, raison=f"configuration illisible ({exc})")
        return 2
    rc, net = cfg.remote_console, cfg.network
    if rc.enabled is not True:
        emit_event(codes.ORT_4024, logger=log, raison="[remote_console] enabled = false (menu 4.6)")
        return 2
    if not (net.tls_cert and net.tls_key):
        emit_event(codes.ORT_4024, logger=log, raison="pas de certificat ([network] tls_cert, tls_key : menu 4.4)")
        return 2
    try:
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.load_cert_chain(net.tls_cert, net.tls_key)
    except (OSError, ssl.SSLError) as exc:
        emit_event(codes.ORT_4024, logger=log, raison=f"certificat illisible ({exc})")
        return 2
    notifier = Notifier(cfg.supervisor.notify_url, lang=cfg.supervisor.notify_lang, min_interval_s=0)
    console = WebConsole(config, port=rc.port, network=True, idle_s=rc.idle_min * 60,
                         notify=lambda code, **ctx: notifier.alert(code, key=str(ctx.get("source", "")), **ctx))
    try:
        started = asyncio.run(console.serve(bind=net.gateway_bind, ssl_context=context))
    except KeyboardInterrupt:
        started = True
    return 0 if started else 2
