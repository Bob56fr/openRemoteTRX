# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Signalisation HTTP (aiohttp) : POST /offer {client_id, password, sdp, type} -> réponse SDP ; GET /config ; page web.

Mot de passe faux : 401, même réponse quelle que soit la cause. Mot de passe JUSTE mais accès refusé (compte désactivé
ou expiré, visiteurs complets, opérateur absent : access.py) : 403 ou 503 avec {"error": motif, "message": texte}.

Le mot de passe protège la commande de l'émetteur. Sur autre chose que la boucle locale, l'API doit être servie en
HTTPS (tls_cert/tls_key, ou proxy HTTPS devant) : voir docs/acces-distant.md.
"""
from __future__ import annotations

import asyncio
import logging
import ssl
from collections.abc import Callable, Iterable
from pathlib import Path

from aiohttp import web

from .access import LISTENER, MESSAGES, AccessRefused
from ...netprobe.report import clean_agent, clean_device
from ...stats.bands import browser_family
from .auth import DEFAULT_PROXIES, ClientRegistry, client_source
from .protocol import PROTOCOL_VERSION
from ...i18n.text import Text
from .texts import clean_lang, client_text
from .webrtc import PeerLimitError, PeerManager
from ...errors import codes
from ...i18n import LANGS
from ...errors.emit import by_machine, emit_event

log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"
# Catalogues de textes de la page (i18n.js), liste FERMÉE : tronc commun « client » dans chaque langue de la station
I18N_DIR = Path(__file__).resolve().parents[2] / "i18n"
I18N_DOMAINS = ("client", "shared", "page")   # tronc commun, textes communs page / application, page seule
I18N_FILES = tuple(f"{domain}.{lang}.json" for domain in I18N_DOMAINS for lang in LANGS)
WEB_FILES = {"/": ("index.html", "text/html"), "/client.js": ("client.js", "text/javascript"), "/i18n.js": ("i18n.js", "text/javascript"), "/depanneur.js": ("depanneur.js", "text/javascript"),
             "/client.css": ("client.css", "text/css"), "/ui.js": ("ui.js", "text/javascript"),
             "/waterfall.js": ("waterfall.js", "text/javascript"), "/peakhold.js": ("peakhold.js", "text/javascript"), "/layout.js": ("layout.js", "text/javascript"), "/modelb.js": ("modelb.js", "text/javascript"), "/detach-guard.js": ("detach-guard.js", "text/javascript"), "/detache.html": ("detache.html", "text/html"), "/theme.js": ("theme.js", "text/javascript"), "/hfscope.js": ("hfscope.js", "text/javascript"), "/spots.js": ("spots.js", "text/javascript"), "/voice.js": ("voice.js", "text/javascript"), "/swr.js": ("swr.js", "text/javascript"), "/netprobe.js": ("netprobe.js", "text/javascript"), "/selcall.js": ("selcall.js", "text/javascript"), "/scrambler.js": ("scrambler.js", "text/javascript"), "/spatial.js": ("spatial.js", "text/javascript"), "/friends.js": ("friends.js", "text/javascript"), "/journal.js": ("journal.js", "text/javascript"), "/express.js": ("express.js", "text/javascript"), "/cattrace.js": ("cattrace.js", "text/javascript"), "/sstv.js": ("sstv.js", "text/javascript"), "/sstvtx.js": ("sstvtx.js", "text/javascript"), "/scan.js": ("scan.js", "text/javascript"), "/ft8.js": ("ft8.js", "text/javascript"), "/digitalcal.js": ("digitalcal.js", "text/javascript"), "/cattrace-panel.js": ("cattrace-panel.js", "text/javascript"), "/facade.html": ("facade.html", "text/html"), "/monitoring.js": ("monitoring.js", "text/javascript"), "/diffusion.js": ("diffusion.js", "text/javascript"), "/sdr.js": ("sdr.js", "text/javascript"), "/sdrcalib.js": ("sdrcalib.js", "text/javascript"), "/jsqr.js": ("vendor/jsqr.js", "text/javascript"), "/splash.webp": ("splash.webp", "image/webp"),
             "/logo-96.png": ("logo-96.png", "image/png")}   # logo OpenRemoteTRX (pied de l'image d'une mesure de TOS)
TUNNEL_STUN = "stun:turn.acces.rf-diy.com:3478"   # STUN du relais d'accès (coturn), donné aux clients du tunnel
SECURITY_HEADERS = {
    # aucune ressource externe, aucun script ni style en ligne : une page injectée ne pourrait pas lire le jeton
    "Content-Security-Policy": "default-src 'self'; media-src 'self' blob:; connect-src 'self'; "
                               "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
}


def public_rig(state) -> str:
    """État du poste montré AVANT authentification : « on », « off » ou « unknown », rien de plus.

    « off » lu par Hamlib peut vouloir dire « muet » (Yaesu) : c'est un affichage, jamais une preuve de réception.
    Poste qui ne dit pas son alimentation : « on » seulement si rigctld répond et qu'une fréquence a été lue."""
    power = getattr(state, "power", None)
    if power in ("on", "off"):
        return power
    if getattr(state, "connected", False) and getattr(state, "frequency_hz", None) is not None:
        return "on"
    return "unknown"


def make_app(registry: ClientRegistry, manager: PeerManager, *, web_client: bool = True,
             trusted_proxies: Iterable[str] = DEFAULT_PROXIES, ice_servers: Iterable[str] = (),
             rig_audio: Iterable[str] = (), station_ca: bytes | None = None,
             public_status: Callable[[], dict] | None = None, tunnel=None) -> web.Application:
    """`tunnel` (TunnelHooks, trxstation/remoteaccess/gateway.py) : application du site local du tunnel de l'accès
    par Internet : origine = adresse réelle annoncée par le relais (jamais X-Forwarded-For), visiteurs refusés, ni page
    d'état publique ni autorité, STUN donné au client et TURN du relais pour la station."""
    proxies, ice, rig = tuple(trusted_proxies), list(ice_servers), list(rig_audio)
    if tunnel is not None:
        proxies, public_status, station_ca = (), None, None
        if not any(str(url).startswith("stun:") for url in ice):
            ice.append(TUNNEL_STUN)              # le client (4G, CGNAT) doit connaître son adresse publique
    hashing = asyncio.Semaphore(2)          # au plus 2 vérifications de mot de passe (~100 ms de calcul) en parallèle

    async def offer(request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"error": "bad_request"}, status=400)
        if not isinstance(data, dict):
            return web.json_response({"error": "bad_request"}, status=400)
        secret = data.get("password", data.get("token"))                       # « token » : ancien nom, toujours accepté
        fields = [data.get("client_id"), secret, data.get("sdp"), data.get("type")]
        if not all(isinstance(f, str) for f in fields):
            return web.json_response({"error": "bad_request"}, status=400)
        client_id, secret, sdp, sdp_type = fields
        if tunnel is not None:
            source = tunnel.source(request)      # adresse réelle du client relayé, jamais 127.0.0.1
        else:
            source = client_source(request.remote, request.headers.get("X-Forwarded-For"), proxies)
        async with hashing:
            # scrypt est CPU-bound : hors de la boucle, pour ne jamais retarder la surveillance de l'émission
            allowed = await asyncio.to_thread(registry.verify, client_id, secret, source)
        if not allowed:
            emit_event(codes.ORT_4004, logger=log, compte=client_id[:32], source=source[:64])
            return web.json_response({"error": "unauthorized"}, status=401)    # même réponse quelle que soit la cause
        client_id = registry.canonical(client_id)    # « PC » tapé = compte « pc » : la session porte le vrai identifiant
        lang = clean_lang(data.get("lang"))          # langue des textes envoyés à ce client (station 0.236.0+, lot T1)
        access = getattr(manager, "access", None)
        if tunnel is not None and access is not None and access.role(client_id) == LISTENER:
            emit_event(codes.ORT_4608, logger=log, compte=client_id[:32])   # visiteurs : box ou VPN seulement
            message = MESSAGES["tunnel_listener"] if lang == "fr" else (client_text(lang, "acces.tunnel_listener")
                                                                        or MESSAGES["tunnel_listener"])
            return web.json_response({"error": "tunnel_listener", "message": message}, status=403)
        try:
            # device : identifiant tiré au hasard par le client, agent : « page Windows »... (sonde réseau, facultatifs)
            return web.json_response(await manager.handle_offer(client_id, sdp, sdp_type, source=source,
                                                                device=clean_device(data.get("device")),
                                                                agent=clean_agent(data.get("agent")), lang=lang,
                                                                # statistiques : famille du navigateur, jamais l'en-tête
                                                                browser=browser_family(request.headers.get("User-Agent")),
                                                                **({"turn": tunnel.turn()} if tunnel is not None else {})))
        except AccessRefused as exc:
            emit_event(codes.ORT_4021, logger=log, compte=client_id[:32], source=source[:64], detail=exc.message,
                       raison=exc.reason, code_cause=by_machine(exc.reason))
            if isinstance(exc.message, Text):            # message précis (surcharge : cause et valeur) : traduit tel quel
                message = exc.message.render(lang)
            else:
                message = exc.message if lang == "fr" else (client_text(lang, "acces." + exc.reason) or exc.message)
            return web.json_response({"error": exc.reason, "message": message}, status=exc.status)
        except PeerLimitError:
            return web.json_response({"error": "busy"}, status=503)
        except Exception:
            emit_event(codes.ORT_4006, logger=log, trace=True, compte=client_id[:32], erreur="voir la trace")
            return web.json_response({"error": "server_error"}, status=500)

    async def health(_: web.Request) -> web.Response:
        return web.json_response({"ok": True})                                # n'expose aucun état

    async def public(_: web.Request) -> web.Response:
        """Écran de connexion (lot F1 du modèle B) : version et poste, SANS authentification ; rien d'autre (ni
        indicatif, ni fréquence, ni client connecté, ni émission). [network] public_status = false : 404."""
        if public_status is None:
            return web.json_response({"error": "disabled"}, status=404, headers=SECURITY_HEADERS)
        try:
            view = public_status()
            body = {"version": str(view.get("version", ""))[:32], "rig": public_rig(view.get("rig"))}
        except Exception:                                   # jamais d'erreur 500 ni de détail sur cette route
            body = {"version": "", "rig": "unknown"}
        return web.json_response(body, headers=SECURITY_HEADERS)

    async def ca_certificate(_: web.Request) -> web.Response:
        """Certificat PUBLIC de l'autorité de la station (DER), à installer sur un appareil ; 404 sans autorité."""
        if not station_ca:
            return web.json_response({"error": "no_station_ca"}, status=404, headers=SECURITY_HEADERS)
        return web.Response(body=station_ca, content_type="application/x-x509-ca-cert",
                            headers={**SECURITY_HEADERS,
                                     "Content-Disposition": 'attachment; filename="openremotetrx-station-ca.crt"'})

    async def config(_: web.Request) -> web.Response:
        return web.json_response({"protocol": PROTOCOL_VERSION, "ice_servers": ice, "rig_audio": rig}, headers=SECURITY_HEADERS)

    def static_handler(filename: str, content_type: str, folder: Path = STATIC_DIR):
        body = (folder / filename).read_bytes()

        async def handler(_: web.Request) -> web.Response:
            return web.Response(body=body, content_type=content_type, charset="utf-8", headers=SECURITY_HEADERS)
        return handler

    app = web.Application(client_max_size=64 * 1024)
    if web_client:
        for url, (filename, content_type) in WEB_FILES.items():
            app.router.add_get(url, static_handler(filename, content_type))
        for filename in I18N_FILES:
            if (I18N_DIR / filename).is_file():
                app.router.add_get("/i18n/" + filename, static_handler(filename, "application/json", I18N_DIR))
    app.router.add_get("/config", config)
    app.router.add_post("/offer", offer)
    app.router.add_get("/health", health)
    app.router.add_get("/public-status", public)
    app.router.add_get("/station-ca.crt", ca_certificate)
    return app


async def start_server(app: web.Application, host: str, port: int,
                       ssl_context: ssl.SSLContext | None = None) -> web.AppRunner:
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        from ...https_site import make_site     # avec TLS : http:// renvoyé vers https:// (étape 415)
        await make_site(runner, host, port, ssl_context).start()
    except BaseException:
        await runner.cleanup()                     # port refusé : rien ne doit rester ouvert à moitié
        raise
    return runner
