# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Page d'installation du premier démarrage (installation express, lot E2, étape 561 ; cahier § 6.2, § 6.3).

`trx-setup --express --page` : tant que la station n'a pas de configuration, ce petit serveur occupe le port de la
page de pilotage (8443) avec le certificat que la station gardera (le navigateur n'accepte l'avertissement qu'une
fois), détecte le poste, demande la PREUVE DE PRÉSENCE (« tourne le bouton de fréquence du poste », lue par la CAT),
écrit station.toml, montre le mot de passe UNE fois avec le QR code de l'application, puis rend le port à la station
(commande `--ensuite`, ex. démarrage du service).

Sécurité :
  * HTTPS seulement ; adresses privées, VPN ou cette machine seulement ; en-tête Host = un nom du certificat (pas de
    « DNS rebinding ») ; Origin vérifié pour toute action ; cookie de session HttpOnly, Secure, SameSite=Strict ;
    CSP stricte, aucun script en ligne ;
  * preuve de présence : la fréquence change pendant qu'UNE SEULE page attend ; deux pages en attente = conflit,
    personne ne passe (quelqu'un du réseau qui n'est pas devant le poste peut gêner, jamais prendre la main) ;
  * la page qui a passé la preuve garde la main ; mot de passe montré à elle seule, une fois, jamais écrit en clair ;
  * le poste n'est que LU (détection, fréquence, PTT) ; trouvé en émission : ordre de retour en réception (T 0) ;
    aucune émission n'est possible depuis cette page.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import secrets
import socket
import ssl
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

from aiohttp import web

from ..config import Config
from ..console_web.server import private_source
from ..errors import codes
from ..errors.emit import emit_event
from ..i18n import FOLDER as I18N_FOLDER
from ..i18n import LANGS
from . import configure, deploy, detect, drivers, reminder

log = logging.getLogger(__name__)

STATIC = Path(__file__).with_name("page")
STATIC_FILES = {"install.js": "application/javascript", "install.css": "text/css"}
COOKIE = "orx_install"
SEEN_S = 4.0                 # une page qui ne demande plus l'état depuis 4 s n'attend plus (preuve de présence)
POLL_S = 0.5                 # lecture de la fréquence pendant la preuve
STEP_HZ = 10                 # changement minimal lu (un cran du bouton)
MAX_BODY = 4096
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
ACCOUNT = "operateur"

# Étapes de la page (champ `phase` de /api/state)
DETECTING, FAILED, PRESENCE, CONFLICT, OTHER, WRITING, SHOW, DONE = (
    "detecting", "failed", "presence", "conflict", "other", "writing", "show", "done")


def texts(lang: str) -> dict:
    lang = lang if lang in LANGS else "fr"
    return json.loads((I18N_FOLDER / f"express.{lang}.json").read_text(encoding="utf-8"))


def pick_lang(header: str) -> str:
    """Première langue proposée de l'en-tête Accept-Language ; français sinon."""
    for part in (header or "").split(","):
        code = part.split(";")[0].strip().lower()[:2]
        if code in LANGS:
            return code
    return "fr"


class Presence:
    """Preuve de présence : rigctld temporaire ouvert, fréquence relue toutes les POLL_S. Passe quand la fréquence
    change pendant qu'une seule page attend depuis la lecture de départ. Thread à part (lectures bloquantes)."""

    def __init__(self, found: detect.Found, link, clock: Callable[[], float] = time.monotonic):
        self.found, self.link, self.clock = found, link, clock
        self.lock = threading.Lock()
        self.waiting: dict[str, float] = {}           # session -> dernière demande d'état
        self.owner = ""
        self.base_for: frozenset[str] = frozenset()   # pages en attente au moment de la lecture de départ
        self.error = ""                                # keyed | silent : la preuve s'arrête
        self.freq = ""
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None

    def wait(self, session: str) -> None:
        with self.lock:
            self.waiting[session] = self.clock()
        if self.thread is None or not self.thread.is_alive():
            if not self.owner and not self.error:
                self.stop.clear()
                self.thread = threading.Thread(target=self._run, name="presence", daemon=True)
                self.thread.start()

    def seen(self, session: str) -> None:
        with self.lock:
            if session in self.waiting:
                self.waiting[session] = self.clock()

    def _alive(self) -> frozenset[str]:
        now = self.clock()
        with self.lock:
            for s in [s for s, t in self.waiting.items() if now - t > SEEN_S]:
                del self.waiting[s]
            return frozenset(self.waiting)

    def conflict(self) -> bool:
        return len(self._alive()) > 1

    def _run(self) -> None:
        f = self.found
        try:
            with self.link(f.rig.model, f.port.device, f.speed) as query:
                base = None
                while not self.stop.is_set() and not self.owner:
                    code, ptt = query("t")
                    if code == 0 and ptt not in ("", "0"):
                        query("T 0")                          # on ne peut que couper
                        self.error = detect.KEYED
                        return
                    code, value = query("f")
                    if code != 0:
                        self.error = detect.SILENT
                        return
                    alive = self._alive()
                    if not alive:
                        return                                # plus personne n'attend : relancée à la demande
                    try:
                        hz = int(float(value))
                    except ValueError:
                        hz = None
                    self.freq = value
                    if base is None or hz is None or alive != self.base_for:
                        base, self.base_for = hz, alive       # nouvelle lecture de départ à chaque changement de pages
                    elif len(alive) == 1 and abs(hz - base) >= STEP_HZ:
                        self.owner = next(iter(alive))
                        return
                    self.stop.wait(POLL_S)
        except Exception as exc:                              # noqa: BLE001 : rigctld absent, port perdu
            emit_event(codes.ORT_9026, logger=log, etape="presence", detail=str(exc)[:200])
            self.error = detect.SILENT


class InstallPage:
    def __init__(self, output: Path, *, port: int = 8443, hosts: list[str], detector: Callable[[], detect.Outcome],
                 link, cert: Callable[[Config], None], then: Callable[[], None] | None = None,
                 password: str | None = None, state_dir: Path | None = None, pairing_name: str = "",
                 clock: Callable[[], float] = time.monotonic,
                 checker: Callable[[detect.Outcome], deploy.Result] | None = None):
        self.output, self.port, self.hosts = output, port, hosts
        self.checker = checker                # essais de déploiement sans émission (lot E6a, étape 570)
        self.deploy: deploy.Result | None = None
        self.detector, self.link, self.cert, self.then = detector, link, cert, then
        self.password_given, self.state_dir, self.clock = password, state_dir, clock
        self.pairing_name = pairing_name or socket.gethostname()
        self.outcome: detect.Outcome | None = None
        self.detecting: asyncio.Task | None = None
        self.presence: Presence | None = None
        self.secret = ""                      # mot de passe, en mémoire le temps de le montrer une fois
        self.shown = False
        self.result: dict = {}
        self.write_error = ""
        self.writing = asyncio.Lock()
        self.finished = asyncio.Event()

    # ------------------------------------------------------------------ garde

    def host_ok(self, request: web.Request) -> bool:
        return request.host in {f"{h}:{self.port}" for h in self.hosts} | {f"[{h}]:{self.port}" for h in self.hosts}

    def same_origin(self, request: web.Request) -> bool:
        return request.headers.get("Origin", "") == f"https://{request.host}"

    @web.middleware
    async def guard(self, request: web.Request, handler):
        if not private_source(request.remote) or not self.host_ok(request):
            return web.Response(status=403, text="Adresse refusée.")
        if request.method == "POST" and not self.same_origin(request):
            return web.Response(status=403, text="Origine refusée.")
        response = await handler(request)
        for key, value in (("Content-Security-Policy", CSP), ("X-Content-Type-Options", "nosniff"),
                           ("Referrer-Policy", "no-referrer"), ("Cache-Control", "no-store")):
            response.headers.setdefault(key, value)
        return response

    def session(self, request: web.Request) -> str:
        return request.cookies.get(COOKIE, "")

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self.guard], client_max_size=MAX_BODY)
        app.router.add_get("/", self.index)
        app.router.add_get("/static/{name}", self.static)
        app.router.add_get("/api/texts", self.get_texts)
        app.router.add_get("/api/state", self.state)
        app.router.add_post("/api/retry", self.retry)
        app.router.add_post("/api/presence", self.start_presence)
        app.router.add_post("/api/noted", self.noted)
        return app

    # ------------------------------------------------------------------ pages

    async def index(self, request: web.Request) -> web.StreamResponse:
        response = web.FileResponse(STATIC / "index.html", headers={"Content-Type": "text/html; charset=utf-8"})
        if not self.session(request):
            response.set_cookie(COOKIE, secrets.token_urlsafe(24), httponly=True, secure=True, samesite="Strict")
        return response

    async def static(self, request: web.Request) -> web.StreamResponse:
        name = request.match_info["name"]
        if name not in STATIC_FILES:
            raise web.HTTPNotFound()
        return web.FileResponse(STATIC / name, headers={"Content-Type": STATIC_FILES[name]})

    async def get_texts(self, request: web.Request) -> web.StreamResponse:
        lang = request.query.get("lang") or pick_lang(request.headers.get("Accept-Language", ""))
        return web.json_response({"lang": lang if lang in LANGS else "fr", "texts": texts(lang)})

    # ------------------------------------------------------------------ déroulement

    def _start_detection(self) -> None:
        if self.detecting is None or self.detecting.done():
            self.outcome, self.deploy = None, None
            self.detecting = asyncio.create_task(self._detect())

    async def _detect(self) -> None:
        try:
            self.outcome = await asyncio.to_thread(self.detector)
        except Exception as exc:                              # noqa: BLE001
            emit_event(codes.ORT_9026, logger=log, etape="detection", detail=str(exc)[:200])
            self.outcome = detect.Outcome(reason=detect.SILENT, detail=str(exc)[:200])
        if self.checker is not None:
            try:
                self.deploy = await asyncio.to_thread(self.checker, self.outcome)
                emit_event(codes.ORT_9028, logger=log, verdict=self.deploy.verdict,
                           constats=", ".join(f"{i.id}:{i.level}" for i in self.deploy.sorted()) or "-")
            except Exception as exc:                          # noqa: BLE001 : les essais ne bloquent jamais la page
                emit_event(codes.ORT_9026, logger=log, etape="essais", detail=str(exc)[:200])

    def phase(self, session: str) -> dict:
        if self.write_error:
            return {"phase": FAILED, "reason": "write", "detail": self.write_error}
        if self.result:
            if session != self.presence.owner:
                return {"phase": DONE if self.shown else OTHER}
            return {"phase": SHOW if not self.shown else DONE, **self.result}
        if self.outcome is None:
            return {"phase": DETECTING}
        if not self.outcome.ok:
            return {"phase": FAILED, "reason": self.outcome.reason, "detail": self.outcome.detail,
                    "drivers": [i.to_dict() for i in self.outcome.drivers]}
        found = self.outcome.found
        info = {"rig": found.rig.name, "port": found.port.device, "compatible": found.rig.category != "qualifie"}
        p = self.presence
        if p is not None and p.error:
            return {"phase": FAILED, "reason": p.error, "detail": found.rig.name}
        if p is not None and p.owner:
            return {"phase": WRITING if p.owner == session else OTHER, **info}
        if p is not None and session in p.waiting:
            return {"phase": CONFLICT if p.conflict() else PRESENCE, "freq": p.freq, **info}
        return {"phase": PRESENCE, "waiting": False, **info}

    async def state(self, request: web.Request) -> web.StreamResponse:
        session = self.session(request)
        if not session:
            return web.json_response({"phase": "reload"})
        if self.outcome is None and not self.result:
            self._start_detection()
        if self.presence is not None:
            self.presence.seen(session)
            if self.presence.owner == session and not self.result and not self.write_error:
                async with self.writing:
                    if not self.result and not self.write_error:
                        try:
                            await self._write()
                        except Exception as exc:              # noqa: BLE001 : fichier, droits, certificat
                            self.write_error = str(exc)[:300]
                            emit_event(codes.ORT_9026, logger=log, trace=True, etape="ecriture", detail=self.write_error)
        answer = self.phase(session)
        if self.deploy is not None and answer["phase"] in (FAILED, PRESENCE, SHOW, DONE):
            lang = request.query.get("lang", "")
            lang = lang if lang in LANGS else pick_lang(request.headers.get("Accept-Language", ""))
            answer["deploy"] = deploy.to_dict(self.deploy, *deploy.translators(lang))
        return web.json_response(answer)

    async def retry(self, request: web.Request) -> web.StreamResponse:
        if self.result or (self.presence is not None and self.presence.owner and not self.write_error):
            return web.json_response({"ok": False})
        if self.write_error and self.output.exists():
            return web.json_response({"ok": False})          # écrite malgré tout : plus rien à refaire ici
        self.presence, self.write_error = None, ""
        self._start_detection()
        return web.json_response({"ok": True})

    async def start_presence(self, request: web.Request) -> web.StreamResponse:
        session = self.session(request)
        if not session or self.outcome is None or not self.outcome.ok or self.result:
            return web.json_response({"ok": False})
        if self.presence is None or self.presence.error:
            self.presence = Presence(self.outcome.found, self.link, self.clock)
        self.presence.wait(session)
        return web.json_response({"ok": True})

    async def _write(self) -> None:
        """Page qui a passé la preuve : configuration écrite, mot de passe généré (montré une fois)."""
        from ..gateway.api.tls import certificate_fingerprint
        from ..setup_wizard import add_client, pairing_uri, write_config
        from .cli import QUIET_WARNINGS
        found = self.outcome.found
        cfg = configure.apply(Config(), found)
        self.cert(cfg)
        cfg.network.gateway_bind, cfg.network.gateway_port, cfg.network.allow_insecure_http = "0.0.0.0", self.port, False
        self.secret = add_client(cfg, ACCOUNT, self.password_given)
        await asyncio.to_thread(write_config, cfg, self.output, skip_warnings=QUIET_WARNINGS)
        state_dir = self.state_dir or Path(cfg.supervisor.state_dir)
        reminder.record_install(state_dir, found.rig.model, found.rig.name, found.rig.category, dt.date.today())
        fingerprint = certificate_fingerprint(cfg.network.tls_cert)
        addresses = [h for h in self.hosts if h not in ("localhost", "127.0.0.1", "::1")]
        main = addresses[0] if addresses else "127.0.0.1"
        uri = pairing_uri(self.pairing_name, f"https://{main}:{self.port}", ACCOUNT, fingerprint)
        self.result = {"login": ACCOUNT, "password": self.secret, "qr": qr_svg(uri),
                       "urls": [f"https://{h}:{self.port}/" for h in addresses], "bands": len(cfg.bands),
                       "rig": found.rig.name, "compatible": found.rig.category != "qualifie"}
        emit_event(codes.ORT_9027, logger=log, poste=found.rig.name, fichier=str(self.output))

    def _remote_access_on(self) -> None:
        """Case « Accès par Internet » cochée (NON cochée par défaut, lot R2c) : réglage écrit dans la configuration ;
        la demande d'accès se fait ensuite au menu 4.7."""
        from .. import config as cfgmod
        from ..setup_wizard import write_config
        from .cli import QUIET_WARNINGS
        cfg = cfgmod.load(self.output)
        cfg.remote_access.enabled = True
        write_config(cfg, self.output, skip_warnings=QUIET_WARNINGS)

    async def noted(self, request: web.Request) -> web.StreamResponse:
        """« J'ai noté mon mot de passe » : le mot de passe est oublié, le port rendu à la station."""
        if not self.result or self.session(request) != self.presence.owner:
            return web.json_response({"ok": False})
        try:
            body = await request.json()
        except ValueError:
            body = {}
        if isinstance(body, dict) and body.get("remote_access") is True:
            await asyncio.to_thread(self._remote_access_on)
        self.shown, self.secret = True, ""
        self.result = {k: v for k, v in self.result.items() if k != "password"}
        self.finished.set()
        return web.json_response({"ok": True})


def qr_svg(text: str) -> str:
    """QR code en image SVG (data:) ; "" si segno est absent (la page montre alors l'adresse seule)."""
    try:
        import segno
    except ImportError:
        return ""
    return segno.make(text, error="m", micro=False).svg_data_uri(scale=6, border=2)


# ------------------------------------------------------------------ lancement

def install_hosts(addresses: list[str]) -> list[str]:
    host = socket.gethostname()
    return list(dict.fromkeys([*addresses, host, f"{host}.local", "localhost", "127.0.0.1"]))


async def serve(page: InstallPage, ssl_context: ssl.SSLContext, *, bind: str = "0.0.0.0",
                announce: Callable[[str], None] = print, linger_s: float = 1.0,
                ready: Callable[[], None] | None = None) -> bool:
    from ..https_site import make_site
    runner = web.AppRunner(page.app(), access_log=None)
    await runner.setup()
    site = make_site(runner, bind, page.port, ssl_context)
    try:
        await site.start()
    except OSError as exc:
        emit_event(codes.ORT_9026, logger=log, etape="port", detail=f"{page.port} : {exc}")
        await runner.cleanup()
        return False
    for host in page.hosts:
        if host not in ("localhost", "127.0.0.1"):
            announce(f"https://{host}:{page.port}/")
    if ready is not None:
        ready()                                           # installateur EXE : navigateur ouvert, port déjà à l'écoute
    try:
        await page.finished.wait()
        await asyncio.sleep(linger_s)                     # dernière réponse partie avant de fermer le port
    finally:
        if page.presence is not None:
            page.presence.stop.set()
        await runner.cleanup()
    if page.then is not None:
        await asyncio.to_thread(page.then)
    return True


def run_page(output: Path, *, then_cmd: str = "", port: int = 8443, browser: bool = False) -> int:
    """`trx-setup --express --page` ; 0 = configuration écrite et port rendu, 2 = impossible ici."""
    from ..setup_wizard import _make_certificate, _station_running, _t, local_addresses
    from .cli import _sound_names, rigctld_link
    from . import fetch, topology
    if output.exists():
        print(_t("express.exists", path=output))
        return 2
    if _station_running(Config()):
        print(_t("express.running"))
        return 2
    hosts = install_hosts(local_addresses())
    tls_dir = output.resolve().parent / "tls"
    holder = Config()
    try:
        _make_certificate(hosts, tls_dir, holder)
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.load_cert_chain(holder.network.tls_cert, holder.network.tls_key)
    except (ImportError, OSError, ssl.SSLError) as exc:
        print(_t("express.page_no_tls", error=exc))
        return 2
    from ..paths import default_state_dir
    state_dir = default_state_dir()

    def detector() -> detect.Outcome:
        source = fetch.current(state_dir)
        outcome = detect.detect(source.rig_list, topology.serial_ports(),
                                topology.sound_cards("capture", names=_sound_names("capture")),
                                topology.sound_cards("playback", names=_sound_names("playback")), link=rigctld_link)
        if outcome.reason in detect.DRIVER_REASONS:
            outcome.drivers = drivers.issues()            # pilote USB manquant ou ancien (Windows, étape 566)
        return outcome

    def checker(outcome: detect.Outcome) -> deploy.Result:
        devices = [outcome.found.port.device] if outcome.ok and outcome.found else []
        # échec de la détection : les pilotes sont déjà montrés par la page (phase « failed »)
        return deploy.run(devices=devices, port=port, data_dir=str(state_dir),
                          driver_issues=drivers.issues if outcome.ok else (lambda: []))

    def cert(cfg: Config) -> None:
        cfg.network.tls_cert, cfg.network.tls_key = holder.network.tls_cert, holder.network.tls_key

    def then() -> None:
        if then_cmd:
            subprocess.run(then_cmd, shell=True, check=False)     # commande de l'installateur (démarrage du service)

    page = InstallPage(output, port=port, hosts=hosts, detector=detector, link=rigctld_link, cert=cert, then=then,
                       state_dir=state_dir, checker=checker)
    print(_t("express.page_open"))
    try:
        import webbrowser
        opener = (lambda: webbrowser.open(f"https://localhost:{port}/")) if browser else None
        done = asyncio.run(serve(page, context, ready=opener))
    except KeyboardInterrupt:
        return 1
    return 0 if done else 2
