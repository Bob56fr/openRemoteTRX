# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Client du tunnel vers le relais d'accès (docs/protocole-acces.md § 3 à 8).

Une connexion de CONTRÔLE permanente (inscription, défi signé, pings, certificat, TURN) et des connexions de
DONNÉES (une par client relayé, deux ouvertes d'avance). Chaque connexion de données est recopiée vers le site TLS
local du tunnel (`gateway.py`) ; le port local de cette recopie donne l'adresse réelle du client (`source_for`),
pour que le freinage des mots de passe faux reste propre à chaque client.

Le tunnel n'a AUCUN accès au poste : rien ici n'importe la sécurité d'émission. Une coupure du tunnel ne change
rien à une session WebRTC en cours ; si le son ou les commandes passaient par le TURN et qu'il tombe, la perte des
battements ramène le poste en réception (sécurité de la passerelle, inchangée).
"""
from __future__ import annotations

import asyncio
import logging
import random
import ssl
import time
from collections.abc import Awaitable, Callable

from ..errors import codes
from ..errors.emit import emit_event
from . import ctwatch
from . import protocol as p
from .identity import Identity

log = logging.getLogger(__name__)

PORT = 443
CONNECT_S = 15.0              # connexion + poignée de main TLS
ANSWER_S = 20.0               # réponse du relais pendant l'ouverture du contrôle
IDLE_S = 90.0                 # rien reçu (pas même un ping) : connexion morte (§ 5)
REPORT_S = 5.0                # alerte_ct au relais avant la fermeture (certificat étranger)
RESERVE = 2                   # connexions de données ouvertes d'avance (§ 6)
RESERVE_WAIT_S = 11 * 60.0    # le relais garde une réserve 10 min au plus
MAX_DATA = 32                 # connexions de données simultanées au plus
LONG_WAIT_S = 6 * 3600.0      # complet, suspendu, supprimé : nouvel essai dans 6 h (§ 4)
FIRST_RETRY_S, MAX_RETRY_S = 5.0, 300.0
REQUEST_ANSWER_S = 90.0       # le relais envoie le courriel du code avant de répondre (§ 10)
FORM_POLL_S = 1.0             # fichiers de la console (formulaire, code) relus chaque seconde
CERT_RETRY_S = {"cert_quota": LONG_WAIT_S, "trop_vite": LONG_WAIT_S, "cert_echec": 3600.0, "cert_refus": 86400.0,
                "invalide": 3600.0, "sans_reponse": 3600.0}

Connector = Callable[[str], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]]


async def tls_connect(relay: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Connexion TLS au relais, certificat VÉRIFIÉ (autorités du système), TLS 1.2 au moins."""
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return await asyncio.wait_for(asyncio.open_connection(relay, PORT, ssl=context, server_hostname=relay,
                                                          limit=p.MAX_LINE * 2), CONNECT_S)


def _close(writer: asyncio.StreamWriter | None) -> None:
    if writer is not None:
        try:
            writer.close()
        except (OSError, RuntimeError):
            pass


class _Control:
    """Connexion de contrôle ouverte : écritures sérialisées (plusieurs tâches y écrivent)."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader, self.writer = reader, writer
        self.lock = asyncio.Lock()

    async def send(self, message: dict) -> None:
        async with self.lock:
            self.writer.write(p.encode(message))
            await self.writer.drain()

    async def read(self, timeout: float) -> dict:
        try:
            line = await asyncio.wait_for(self.reader.readline(), timeout)
        except ValueError as exc:                       # ligne plus longue que la limite du lecteur
            raise p.ProtocolError("ligne trop longue") from exc
        return p.decode(line)


class RemoteAccess:
    def __init__(self, identity: Identity, *, relay: str, contact: str = "", version: str = "", lang: str = "fr",
                 local_port: Callable[[], int | None] = lambda: None,
                 on_certificate: Callable[[], None] = lambda: None,
                 connect: Connector = tls_connect, clock: Callable[[], float] = time.time,
                 reserve: int = RESERVE, ct_watch: bool = True, ct_fetch: ctwatch.Fetch | None = None,
                 alert: Callable[..., object] | None = None):
        self.identity, self.relay, self.contact = identity, relay, contact
        self.version, self.lang = version, lang
        self.local_port, self.on_certificate = local_port, on_certificate
        self.connect, self.clock, self.reserve_size = connect, clock, reserve
        self.ident: str | None = identity.read_state().get("id") if p.valid_id(identity.read_state().get("id")) else None
        self.state = "arret"
        self.inscription = ""
        self.connected = False
        self.sources: dict[int, str] = {}          # port local de la recopie -> adresse réelle du client
        self._turn: dict | None = None
        self._turn_until = 0.0
        self._jeton: str | None = None
        self._reserve = 0
        self._reserve_changed = asyncio.Event()
        self._data = 0
        self._tasks: set[asyncio.Task] = set()       # tâches de la session de contrôle (arrêtées avec elle)
        self._data_tasks: set[asyncio.Task] = set()  # recopies en cours : un client servi n'est pas coupé
        self._cert_answer: asyncio.Queue = asyncio.Queue()
        self._turn_answer = asyncio.Event()
        self._last_alert: tuple | None = None
        self.request_info: dict = {}                  # demande d'accès (§ 10) : motif, erreur, champ, reste
        self._code_until = 0.0                        # code envoyé à l'adresse, valable jusqu'à (secondes Unix)
        self.notice = ""                              # message d'information du service (« avis », lot R4)
        self.on_notice = None                         # (texte) -> None : clients prévenus au changement (étape 669)
        # journaux Certificate Transparency (lot R5) : une clé inconnue ferme le tunnel jusqu'au menu 4.7
        self.ct_enabled = ct_watch
        self.ct = ctwatch.CtWatch(identity.folder, clock=clock)
        self.ct_fetch = ct_fetch or (lambda name: ctwatch.fetch_issuances(name, version=version))
        self.alert = alert                            # Notifier.alert (code, détail, **contexte) ; None : journal seul
        self._halt = asyncio.Event()                  # certificat étranger : session fermée net
        self._control: _Control | None = None         # session de contrôle inscrite (alerte_ct au relais)

    # ------------------------------------------------------------------ vues pour la passerelle
    def source_for(self, local_port: int | None) -> str:
        """Adresse réelle du client d'une connexion du site du tunnel (port local de la recopie) ; inconnue : vide."""
        return self.sources.get(local_port or -1, "")

    def turn(self) -> dict | None:
        """Identifiants TURN valides encore au moins 10 min, sinon None."""
        if self._turn is not None and self._turn_until - self.clock() > 600:
            return self._turn
        return None

    def address(self) -> str:
        return f"https://{p.station_name(self.ident)}/" if p.valid_id(self.ident) else ""

    # ------------------------------------------------------------------ boucle principale
    async def run(self, stop: asyncio.Event) -> None:
        retry = FIRST_RETRY_S
        watcher = asyncio.ensure_future(self._watch_ct(stop)) if self.ct_enabled else None
        try:
            await self._run(stop, retry)
        finally:
            if watcher is not None:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)

    async def _run(self, stop: asyncio.Event, retry: float) -> None:
        while not stop.is_set() and self.state != "desinscrit":
            if self.ct.blocked():
                await self._blocked(stop)
                continue
            started = self.clock()
            try:
                wait = await self._until_stop(self._session(), stop, self._halt)
                if self.clock() - started > 60:
                    retry = FIRST_RETRY_S
            except (OSError, ssl.SSLError, TimeoutError, asyncio.TimeoutError, asyncio.IncompleteReadError,
                    p.ProtocolError) as exc:
                wait = retry
                self._alert(codes.ORT_4601, relais=self.relay, erreur=_why(exc), delai=int(wait))
                retry = min(retry * 2, MAX_RETRY_S)
            except asyncio.CancelledError:
                raise
            except Exception as exc:                    # noqa: BLE001 : la station continue, le tunnel reprend
                wait = retry
                emit_event(codes.ORT_4607, logger=log, trace=True, erreur=type(exc).__name__, delai=int(wait))
                retry = min(retry * 2, MAX_RETRY_S)
            finally:
                self.connected = False
                self._jeton = None
                for task in list(self._tasks):
                    task.cancel()
                self._write_state()
            if wait > 0 and not self.ct.blocked():
                try:
                    await asyncio.wait_for(stop.wait(), wait * random.uniform(0.9, 1.1))
                except (TimeoutError, asyncio.TimeoutError):
                    pass
        for task in list(self._data_tasks):             # arrêt de la station : tout est fermé
            task.cancel()
        if self.state != "desinscrit":
            self.state = "arret"
        self._write_state()

    @staticmethod
    async def _until_stop(coroutine, stop: asyncio.Event, halt: asyncio.Event | None = None) -> float:
        """La session, interrompue net par l'ordre d'arrêt de la station (ou par un certificat étranger)."""
        session = asyncio.ensure_future(coroutine)
        stopping = asyncio.ensure_future(stop.wait())
        halting = asyncio.ensure_future(halt.wait()) if halt is not None else None
        try:
            await asyncio.wait({session, stopping} | ({halting} if halting else set()),
                               return_when=asyncio.FIRST_COMPLETED)
        finally:
            stopping.cancel()
            if halting is not None:
                halting.cancel()
            if not session.done():
                session.cancel()
                await asyncio.gather(session, return_exceptions=True)
        if session.cancelled():
            return 0.0
        return session.result()

    def _alert(self, code: str, **fields) -> None:
        """Même alerte répétée (relais toujours injoignable) : une fois dans le journal, pas à chaque essai."""
        key = (code, fields.get("erreur"))
        if key != self._last_alert:
            emit_event(code, logger=log, **fields)
            self._last_alert = key

    async def _session(self) -> float:
        """Une connexion de contrôle, du hello à la fermeture. Retourne l'attente avant la suivante (s)."""
        if (self.identity.unregister_requested() and self.ident is None
                and self.state != "refuse"):            # jamais inscrite : rien à demander au relais
            self.identity.forget()
            self.identity.clear_unregister_request()
            self.state = "desinscrit"
            return 0.0
        self.state = "connexion"
        reader, writer = await self.connect(self.relay)
        control = _Control(reader, writer)
        try:
            await control.send(p.hello(self.identity.public_key(), self.version, self.lang))
            m = await control.read(ANSWER_S)
            if m["t"] != "defi" or not isinstance(m.get("nonce"), str) or not isinstance(m.get("relais"), str):
                raise p.ProtocolError(f"défi attendu ({m['t']})")
            await control.send({"t": "preuve", "sig": p.sign_challenge(self.identity.station_key(), m["nonce"],
                                                                       m["relais"])})
            m = await control.read(ANSWER_S)
            if (m["t"] == "etat" and m.get("etat") == "inconnu" and m.get("inscription") == "ouvert"
                    and not self.identity.unregister_requested()):
                await control.send({"t": "inscription", "contact": self.contact})
                m = await control.read(ANSWER_S)
            return await self._after(control, m)
        finally:
            self._control = None
            _close(writer)

    async def _after(self, control: _Control, m: dict) -> float:
        if m["t"] == "erreur":
            raise p.ProtocolError(f"refusé par le relais ({str(m.get('code'))[:20]})")
        if m["t"] != "etat" or m.get("etat") not in p.ETATS:
            raise p.ProtocolError(f"état attendu ({m['t']})")
        etat = m["etat"]
        self.inscription = m.get("inscription", self.inscription) if m.get("inscription") in p.INSCRIPTIONS else self.inscription
        self._last_alert = None
        if etat == "inscrit":
            if not p.valid_id(m.get("id")) or not isinstance(m.get("jeton"), str) or not m["jeton"]:
                raise p.ProtocolError("inscription incomplète")
            return await self._registered(control, m["id"], m["jeton"])
        if etat == "attente":
            return await self._pending(control)
        if etat == "refuse" or (etat == "inconnu" and m.get("inscription") == "validation"):
            return await self._request(control, m)
        return self._closed_state(etat, m)

    # ------------------------------------------------------------------ demande d'accès (§ 10, lot R2b)
    async def _request(self, control: _Control, m: dict) -> float:
        """Station sans compte (mode validation) ou refusée : formulaire déposé par la console, code reçu par courriel
        et tapé dans la console. Sans formulaire ni code en cours : connexion fermée, fichiers surveillés ici."""
        if m["etat"] == "refuse":
            self.state = "refuse"
            self.request_info = {"motif": str(m.get("motif", ""))[:300]}
            self._alert(codes.ORT_4610, relais=self.relay, motif=self.request_info["motif"] or "-")
        else:
            self.state, self.request_info = "a_demander", {}
            self._alert(codes.ORT_4609, relais=self.relay)
        while True:
            if self.identity.unregister_requested():
                return await self._unregister(control)
            self._write_state()
            if self._code_until > self.clock():
                code = self.identity.read_code()
                if code is not None:
                    self.request_info = {}                  # la console attend une réponse NEUVE (pas l'erreur d'avant)
                    self._write_state()
                    self.identity.clear_code()
                    await control.send({"t": "code", "code": code})
                    answer = await control.read(ANSWER_S)
                    if answer["t"] == "etat":
                        self._code_until, self.request_info = 0.0, {}
                        return await self._after(control, answer)
                    self._request_error(answer)
                    continue
                await self._read_or_tick(control)
                continue
            form = self.identity.read_request()
            if form is None:
                _close(control.writer)
                return await self._wait_form()
            self.identity.clear_request()               # données personnelles : pas plus longtemps que nécessaire
            try:
                await control.send(p.request_fields(form))
            except p.ProtocolError:
                self.request_info = {"erreur": "demande_refus", "champ": "formulaire"}
                continue
            answer = await control.read(REQUEST_ANSWER_S)
            if answer["t"] == "code_envoye":
                expire = answer.get("expire")
                expire = expire if isinstance(expire, int) and 60 <= expire <= 3600 else 900
                self._code_until = self.clock() + expire
                self.state, self.request_info = "code_attendu", {}
                self.identity.clear_code()
            elif answer["t"] == "etat":
                return await self._after(control, answer)
            else:
                self._request_error(answer)

    def _request_error(self, answer: dict) -> None:
        if answer["t"] != "erreur":
            raise p.ProtocolError(f"réponse attendue ({answer['t']})")
        code = str(answer.get("code", ""))[:30]
        info = {"erreur": code}
        if isinstance(answer.get("champ"), str):
            info["champ"] = answer["champ"][:20]
        if code == "code_faux" and isinstance(answer.get("reste"), int):
            info["reste"] = answer["reste"]
            if answer["reste"] <= 0:
                self._code_until = 0.0
        elif code in ("code_expire", "demande_absente"):
            self._code_until = 0.0
        if self._code_until <= self.clock() and self.state == "code_attendu":
            self.state = "a_demander"
        if self.state == "refuse":
            info["motif"] = self.request_info.get("motif", "")
        self.request_info = info

    async def _read_or_tick(self, control: _Control) -> None:
        """Une seconde d'attente sur la connexion (le relais peut la fermer : ProtocolError, reprise)."""
        try:
            m = await control.read(FORM_POLL_S)
        except (TimeoutError, asyncio.TimeoutError):
            return
        if m["t"] == "ping":
            await control.send({"t": "pong"})

    async def _wait_form(self) -> float:
        """Rien à envoyer : attente locale d'un formulaire (ou d'une désinscription) ; le relais est revu toutes les
        6 h (une décision de l'administrateur peut arriver sans demande)."""
        self._write_state()
        until = self.clock() + LONG_WAIT_S
        while self.clock() < until:
            if self.identity.read_request() is not None or self.identity.unregister_requested():
                return 0.0
            await asyncio.sleep(FORM_POLL_S)
        return 0.0

    def _closed_state(self, etat: str, m: dict) -> float:
        if etat == "valide":                            # validée pendant l'attente : nouvelle connexion AUSSITÔT
            self.state = "valide"
            return 0.0
        if etat == "suspendu":
            self.state = "suspendu"
            self._alert(codes.ORT_4603, relais=self.relay)
        elif m.get("inscription") == "complet":
            self.state = "complet"
            self._alert(codes.ORT_4602, relais=self.relay)
        elif self.identity.unregister_requested():     # déjà oubliée par le relais : désinscription faite
            self.identity.forget()
            self.identity.clear_unregister_request()
            self.ident, self.state = None, "desinscrit"
            return 0.0
        else:                                           # supprimée ou demande refusée
            self.state = "inconnu"
            log.info("accès par Internet : station inconnue du relais, nouvel essai dans 6 h")
        return LONG_WAIT_S

    async def _pending(self, control: _Control) -> float:
        self.state = "attente"
        self._write_state()
        self._alert(codes.ORT_4604, relais=self.relay)
        while True:
            if self.identity.unregister_requested():
                return await self._unregister(control)
            m = await control.read(IDLE_S)
            if m["t"] == "ping":
                await control.send({"t": "pong"})
            elif m["t"] == "etat" and m.get("etat") in ("valide", "suspendu", "inconnu"):
                return self._closed_state(m["etat"], m)
            elif m["t"] == "avis":
                self._set_notice(m)

    # ------------------------------------------------------------------ station inscrite
    async def _registered(self, control: _Control, ident: str, jeton: str) -> float:
        if ident != self.ident:
            log.info("accès par Internet : identifiant de la station reçu (%s…)", ident[:6])
        self.ident, self._jeton = ident, jeton
        self._control = control
        self.state, self.connected = "inscrit", True
        self._write_state()
        log.info("accès par Internet : tunnel ouvert vers %s", self.relay)
        self._start(self._keep_reserve())
        self._start(self._keep_certificate(control))
        self._start(self._keep_turn(control))
        while True:
            if self.identity.unregister_requested():
                return await self._unregister(control)
            m = await control.read(IDLE_S)
            t = m["t"]
            if t == "ping":
                await control.send({"t": "pong"})
            elif t == "open":
                n = m.get("n")
                if isinstance(n, int) and not isinstance(n, bool) and n >= 0:
                    self._start(self._data_connection(n), data=True)
            elif t == "certificat":
                self._cert_answer.put_nowait(("pem", m.get("pem")))
            elif t == "turn":
                self._set_turn(m)
            elif t == "erreur":
                code = str(m.get("code", ""))[:20]
                if code in CERT_RETRY_S:
                    self._cert_answer.put_nowait(("erreur", code))
            elif t == "etat" and m.get("etat") in ("suspendu", "inconnu"):
                return self._closed_state(m["etat"], m)
            elif t == "avis":
                self._set_notice(m)

    def _set_notice(self, m: dict) -> None:
        """Message d'information du service (protocole-acces.md § 5) : texte brut, vide = message retiré ; montré au
        menu 4.7, jamais interprété."""
        texte = str(m.get("texte", ""))[:500]
        text = "".join(c for c in texte if c.isprintable() or c == "\n").strip()
        if text != self.notice:
            self.notice = text
            if text:
                log.info("accès par Internet, message du service : %s", text)
            self._write_state()
            if self.on_notice is not None:
                try:
                    self.on_notice(text)
                except Exception as exc:              # un client mal fermé ne doit jamais arrêter le tunnel
                    log.info("accès par Internet : message du service non relayé (%s)", type(exc).__name__)

    async def _unregister(self, control: _Control) -> float:
        """Demande de la console (menu « Accès par Internet ») : la station est retirée du relais, ses clés et son
        certificat sont effacés, et le tunnel s'arrête jusqu'au prochain démarrage."""
        await control.send({"t": "desinscription"})
        await asyncio.sleep(1.0)                        # le temps que le relais lise la demande avant la fermeture
        for task in list(self._tasks) + list(self._data_tasks):
            task.cancel()
        self.identity.forget()
        self.identity.clear_unregister_request()
        log.info("accès par Internet : station désinscrite du relais %s", self.relay)
        self.ident, self.state, self.connected, self.inscription = None, "desinscrit", False, ""
        self._turn = None
        return 0.0

    def _start(self, coroutine, data: bool = False) -> None:
        task = asyncio.get_running_loop().create_task(coroutine)
        group = self._data_tasks if data else self._tasks
        group.add(task)
        task.add_done_callback(group.discard)

    def _set_turn(self, m: dict) -> None:
        creds = p.turn_credentials(m)
        if creds is not None:
            self._turn, self._turn_until = creds, self.clock() + creds["ttl"]
            self._turn_answer.set()

    async def _keep_turn(self, control: _Control) -> None:
        while True:
            self._turn_answer.clear()
            await control.send({"t": "turn"})
            try:
                await asyncio.wait_for(self._turn_answer.wait(), 60)
                wait = max(300.0, (self._turn_until - self.clock()) * 0.8)
            except (TimeoutError, asyncio.TimeoutError):
                wait = 600.0
            await asyncio.sleep(wait)

    async def _keep_certificate(self, control: _Control) -> None:
        ident = self.ident
        assert ident is not None
        while True:
            if not self.identity.needs_certificate(ident):
                await asyncio.sleep(max(3600.0, min(86400.0, (self.identity.certificate_end(ident) or 0)
                                                    - self.clock() - 30 * 86400 + 60)))
                continue
            while not self._cert_answer.empty():
                self._cert_answer.get_nowait()
            self.ct.remember(self.identity.tls_key_pin())   # ses propres certificats ne sont jamais « étrangers »
            await control.send({"t": "csr", "der": p.b64u(self.identity.csr(ident))})
            try:
                kind, value = await asyncio.wait_for(self._cert_answer.get(), 600)
            except (TimeoutError, asyncio.TimeoutError):
                kind, value = "erreur", "sans_reponse"
            if kind == "pem":
                try:
                    end = self.identity.save_certificate(value, ident)
                except (ValueError, OSError):
                    kind, value = "erreur", "invalide"
                else:
                    log.info("accès par Internet : certificat de %s reçu (jusqu'au %s)", p.station_name(ident),
                             time.strftime("%Y-%m-%d", time.gmtime(end)))
                    self._write_state()
                    self.on_certificate()
                    self._reserve_changed.set()
                    continue
            delay = CERT_RETRY_S.get(value, 3600.0)
            emit_event(codes.ORT_4605, logger=log, nom=p.station_name(ident), motif=value, delai=int(delay))
            await asyncio.sleep(delay)

    # ------------------------------------------------------------------ connexions de données
    async def _keep_reserve(self) -> None:
        """Garde `reserve_size` connexions de données ouvertes d'avance, une fois le certificat là."""
        while True:
            self._reserve_changed.clear()
            ready = self.ident is not None and self.identity.certificate_end(self.ident) is not None
            while ready and self._reserve < self.reserve_size and self._data < MAX_DATA:
                self._reserve += 1
                self._start(self._data_connection(None), data=True)   # le relais les ferme avec la session
            try:
                await asyncio.wait_for(self._reserve_changed.wait(), 60)
            except (TimeoutError, asyncio.TimeoutError):
                pass
            await asyncio.sleep(1.0)                    # jamais de rafale si le relais referme aussitôt

    async def _data_connection(self, n: int | None) -> None:
        reserve = n is None
        writer = local_writer = None
        port = None
        self._data += 1
        try:
            if self._jeton is None or self.ident is None:
                return
            message = {"t": "reserve", "id": self.ident, "jeton": self._jeton}
            if not reserve:
                message = {"t": "data", "id": self.ident, "n": n, "jeton": self._jeton}
            reader, writer = await self.connect(self.relay)
            writer.write(p.encode(message))
            await writer.drain()
            line = await asyncio.wait_for(reader.readline(), RESERVE_WAIT_S if reserve else ANSWER_S)
            m = p.decode(line)
            if m["t"] != "client":
                return
            ip = p.client_ip(m)
            if reserve:
                self._reserve -= 1
                reserve = False
                self._reserve_changed.set()
            port = self.local_port()
            if port is None or self.identity.certificate_end(self.ident) is None:
                return                                   # pas encore de certificat : rien à servir
            local_reader, local_writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 5)
            local = local_writer.get_extra_info("sockname")
            if not local:
                return
            port = local[1]
            self.sources[port] = ip                      # AVANT le premier octet : la passerelle le lit à la requête
            await _splice(reader, writer, local_reader, local_writer)
        except (OSError, ssl.SSLError, TimeoutError, asyncio.TimeoutError, asyncio.IncompleteReadError,
                p.ProtocolError, ValueError):
            pass
        finally:
            self._data -= 1
            if reserve:
                self._reserve -= 1
                self._reserve_changed.set()
            if port is not None:
                self.sources.pop(port, None)
            _close(writer)
            _close(local_writer)

    # ------------------------------------------------------------------ journaux Certificate Transparency (R5)
    async def _watch_ct(self, stop: asyncio.Event) -> None:
        """Une vérification par jour tant que la station a un nom et un certificat ; une clé inconnue ferme tout."""
        started = self.clock()
        while not stop.is_set():
            wait = self.ct.due_in(started) if not self.ct.blocked() else ctwatch.CHECK_EVERY_S
            if wait > 0:
                try:
                    await asyncio.wait_for(stop.wait(), min(wait, 3600.0))
                except (TimeoutError, asyncio.TimeoutError):
                    pass
                continue
            if await self.check_ct() == "attente":      # pas encore de nom ni de certificat : revoir dans 5 min
                try:
                    await asyncio.wait_for(stop.wait(), 300.0)
                except (TimeoutError, asyncio.TimeoutError):
                    pass

    async def check_ct(self) -> str:
        """Une vérification : « ok », « etranger », « echec » ou « attente » (pas encore de nom ni de certificat)."""
        ident = self.ident
        if not p.valid_id(ident) or not self.identity.certificate_end(ident):
            return "attente"
        name = p.station_name(ident)
        try:
            own = ctwatch.normalize_pin(self.identity.tls_key_pin())
            self.ct.remember(own)
            issuances = await asyncio.to_thread(self.ct_fetch, name)
            foreign = ctwatch.foreign_certificates(issuances, name, self.ct.known() | {own})
        except (OSError, ValueError) as exc:
            stale = self.ct.failed()
            log.info("accès par Internet : journaux Certificate Transparency non vérifiés (%s)", _why(exc))
            if stale:
                self._notify(codes.ORT_4612, nom=name, service="api.certspotter.com")
            self._write_state()
            return "echec"
        if not foreign:
            self.ct.succeeded()
            log.info("accès par Internet : journaux Certificate Transparency vérifiés, %d certificat(s), tous de la "
                     "station", sum(1 for i in issuances if isinstance(i, dict)))
            self._write_state()
            return "ok"
        self.ct.block(foreign)
        first = foreign[0]
        self._notify(codes.ORT_4611, nom=name, nombre=len(foreign), empreinte=first["empreinte"][:23] + "…",
                     debut=first["debut"][:10])
        await self._report_ct(foreign)
        self._close_everything()
        self._write_state()
        return "etranger"

    async def _report_ct(self, foreign: list[dict]) -> None:
        """Prévient le relais (console de l'administrateur) avant de fermer : 5 s au plus, rien si la session n'est
        pas ouverte ; un envoi raté ne change rien au blocage."""
        control = self._control
        if control is None:
            return
        message = {"t": "alerte_ct", "nombre": len(foreign),
                   "empreintes": [ctwatch.normalize_pin(f.get("empreinte")) for f in foreign[:5]],
                   "debut": str(foreign[0].get("debut", ""))[:25]}
        try:
            await asyncio.wait_for(control.send(message), REPORT_S)
            log.info("accès par Internet : relais prévenu du certificat étranger")
        except (OSError, RuntimeError, TimeoutError, asyncio.TimeoutError) as exc:
            log.info("accès par Internet : relais non prévenu (%s)", _why(exc))

    def _close_everything(self) -> None:
        """Certificat étranger : contrôle fermé et clients relayés coupés (leur session WebRTC tombe ; sans battements,
        la passerelle remet le poste en réception, comme pour toute coupure)."""
        self._halt.set()
        for task in list(self._data_tasks):
            task.cancel()

    async def _blocked(self, stop: asyncio.Event) -> None:
        """Tunnel fermé jusqu'à ce que l'opérateur ait vérifié et rouvert l'accès au menu 4.7."""
        self.state, self.connected = "bloque_ct", False
        self._write_state()
        while not stop.is_set():
            if self.identity.unregister_requested():      # désinscription demandée : le relais oubliera ce nom
                self.ct.data["etrangers"], self.ct.data["depuis"] = [], 0.0
                self.ct.save()
                self._halt.clear()
                return
            if self.ct.accept_requested():
                pins = self.ct.accept()
                self._halt.clear()
                log.info("accès par Internet : accès rouvert par l'opérateur après vérification (%d clé(s) acceptée(s))",
                         len(pins))
                self.state = "connexion"
                self._write_state()
                return
            try:
                await asyncio.wait_for(stop.wait(), FORM_POLL_S)
            except (TimeoutError, asyncio.TimeoutError):
                pass

    def _notify(self, code: str, **fields) -> None:
        if self.alert is not None:
            try:
                self.alert(code, **fields)
                return
            except Exception:                           # noqa: BLE001 : une alerte ratée ne change rien au blocage
                pass
        emit_event(code, logger=log, **fields)

    # ------------------------------------------------------------------ état pour la console
    def _key_pin(self) -> str:
        """Empreinte de la clé TLS pour le QR code du menu 4.7 (la console ne lit pas la clé : elle est à la
        passerelle seule) ; vide tant qu'aucun certificat n'est arrivé."""
        try:
            return self.identity.tls_key_pin() if self.ident and self.identity.certificate_end(self.ident) else ""
        except (OSError, ValueError):
            return ""

    def _write_state(self) -> None:
        end = self.identity.certificate_end(self.ident) if self.ident else None
        state = {"etat": self.state, "connecte": self.connected, "relais": self.relay, "id": self.ident or "",
                 "adresse": self.address(), "inscription": self.inscription, **self.request_info,
                 "code_jusqua": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self._code_until))
                 if self._code_until > self.clock() else "",
                 "certificat_fin": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(end)) if end else "",
                 "avis": self.notice, "empreinte_cle": self._key_pin(),
                 "ct_surveillance": self.ct_enabled, **self.ct.summary(),
                 "maj": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.clock()))}
        try:
            self.identity.write_state(state)
        except OSError:
            pass


async def _splice(r1: asyncio.StreamReader, w1: asyncio.StreamWriter,
                  r2: asyncio.StreamReader, w2: asyncio.StreamWriter) -> None:
    """Recopie dans les deux sens ; la première fin (ou erreur) ferme les deux côtés."""
    async def copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while True:
            data = await reader.read(65536)
            if not data:
                return
            writer.write(data)
            await writer.drain()

    tasks = [asyncio.ensure_future(copy(r1, w2)), asyncio.ensure_future(copy(r2, w1))]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def _why(exc: BaseException) -> str:
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return "délai dépassé"
    if isinstance(exc, ssl.SSLCertVerificationError):
        return "certificat du relais refusé"
    text = str(exc) or type(exc).__name__
    return text[:80]
