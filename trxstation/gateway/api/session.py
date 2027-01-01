# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""ControlSession : la conversation d'UN client authentifié avec la passerelle.

Le client est déjà authentifié (jeton vérifié avant la création de la connexion). La session :
  * enregistre le client auprès du PttController, et le désenregistre à la fermeture (ce qui
    COUPE l'émission si ce client la détenait : perte de connexion = retour RX) ; un VISITEUR (rôle listener,
    access.py) n'y est jamais enregistré et ne peut envoyer que get_state et spectrum_watch ;
  * traite les commandes (toggle, stop, heartbeat, fréquence, mode) ;
  * diffuse l'état toutes les 0,25 s (changement, ou au moins chaque seconde) ;
  * limite le débit des messages.
Rien ici ne dépend d'un transport : `send` est une fonction fournie par la couche réseau.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable

from ...scan import plan as scanplan
from ... import __version__, squelchcal
from ...config import cw_data_mode, digital_mode
from ...errors import codes
from ...errors.emit import by_machine
from ...hostinfo import hamlib_version, host_details, shared_monitor
from ...online import online_section
from ...update.check import parse_version, read_state, state_path
from ...layout import LayoutInvalid, LayoutStorageError, LayoutStore, validate_profile
from ..bugreports import ReportRefused
from ..cat import Capabilities, CatConnectionError, CatLink, RigError
from ..memories import MemoryStore, MemoryStoreError
from ..voice_profiles import VoiceProfileError
from ..safety import PttController, Refused
from ..digital_cal import DigitalRefused
from ...i18n.text import Text
from .texts import clean_lang, client_text, errors_lang, localize, needs_localize
from .access import LISTENER, LISTENER_COMMANDS, MESSAGES, OPERATOR
from ...modules.bus import CommandRefused
from .protocol import (BASE_FEATURES, MAX_MESSAGE_BYTES, PROTOCOL_VERSION, TX_ORIGIN_COMMANDS, Command, ProtocolError,
                       parse_command)
from ...errors.emit import emit_event

log = logging.getLogger(__name__)
SQLVOX_SAMPLE_GAP_S = 2.0                # banc du SQLvox : un extrait toutes les 2 s au plus par client


# Commandes qui ne disent pas qu'un opérateur est actif (présence de groupe) : battement, état, consultations.
PASSIVE_COMMANDS = frozenset({"heartbeat", "get_state", "layout_get", "spectrum_watch", "host_info", "voice_profiles",
                              "swr_last", "swr_plan", "breizh_log", "set_lang", "cattrace"})
_hamlib_version: str | None = None                # version de Hamlib (synthèse host_info), lue une fois
FORBIDDEN_LIMIT, FORBIDDEN_WINDOW_S = 20, 60.0
# Pendant une mesure de TOS, aucun client ne change les réglages du poste (la mesure les a pris et les remettra) ;
# STOP et toute coupure restent TOUJOURS possibles (ils arrêtent la mesure).
# Pendant un scan (docs/scan-cahier-des-charges.md § 5) : ces commandes, d'où qu'elles viennent, ARRÊTENT d'abord le
# scan (coupleur et CAG remis et relus), puis s'exécutent normalement ; PTT : arrêt SANS émission (« scan_stopped »).
SCAN_STOPPERS = frozenset({"set_frequency", "set_mode", "set_function", "set_level", "set_offset", "memory_recall",
                           "spectrum_set", "selcall_send", "selcall_calibrate", "power_on", "power_off", "cw_arm",
                           "swr_start", "rig_settings_apply", "digital_calibrate", "digital_mod_level_set", "ft8_arm",
                           "ft8_send", "ft8_qso", "sstv_send", "stop"})
SWR_BLOCKED = frozenset({"set_frequency", "set_mode", "set_function", "set_level", "set_offset", "memory_recall",
                         "spectrum_set", "selcall_send", "selcall_calibrate", "local_release", "power_on", "power_off", "cw_arm",
                         "digital_calibrate", "digital_check", "digital_mod_level_set", "ft8_arm", "ft8_send",
                         "ft8_qso", "sstv_send", "sstv_upload", "sstv_tot_ack"})    # visiteur : au-delà, connexion fermée et alerte


def build_state(link: CatLink, ctrl: PttController, pipeline=None, spectrum=None, access=None,
                role: str = OPERATOR, net: dict | None = None, diffusion: dict | None = None,
                power: dict | None = None) -> dict:
    """`spectrum` : SpectrumService (facultatif) ; seul son état (state, code, message) part vers les clients.
    `access` (AccessControl, facultatif) : présence ; pour un visiteur, pseudos à la place des identifiants."""
    rig, ptt = link.state, ctrl.snapshot()
    listener = role == LISTENER
    remaining = None if ptt.tot_remaining_s is None else round(ptt.tot_remaining_s, 1)
    local_left = None if ptt.local_remaining_s is None else round(ptt.local_remaining_s, 1)
    return {
        "type": "state",
        "ptt": {"state": ptt.state, "owner": access.public_owner(ptt.owner) if listener and access else ptt.owner,
                "tot_remaining_s": remaining,
                "tot_warning": ptt.tot_warning, "last_cut_reason": ptt.last_cut_reason, "fault": ptt.fault,
                # poste utilisé sur place et température : bandeaux et « Reprendre la main » de la page
                "local_remaining_s": local_left, "local_reason": ptt.local_reason, "local_tx": ptt.local_tx,
                "temp_alert": ptt.temp_alert, "temp_c": ptt.temp_c},
        "rig": {"connected": rig.connected, "frequency_hz": rig.frequency_hz, "mode": rig.mode,
                "passband_hz": rig.passband_hz, "strength_db": rig.strength_db,
                "functions": dict(rig.functions), "levels": dict(rig.levels),
                # split (fréquence d'émission = autre VFO) et décalages du clarifieur (RIT, XIT = ΔTX) ; None = inconnu
                "split": rig.split, "tx_frequency_hz": rig.tx_frequency_hz, "offsets": dict(rig.offsets),
                "vfo": rig.vfo,
                "dcd": getattr(rig, "dcd", None),   # squelch ouvert lu sur le poste (étape 396) ; None = non lu
                # alimentation : "on", "off" (éteint ou muet), None = inconnue ; visiteurs compris (bandeau « éteint »)
                "power": getattr(rig, "power", None)},
        "audio": pipeline.stats() if pipeline is not None else {},
        "clients": [] if listener else ctrl.clients,             # identifiants : jamais vers un visiteur
        "spectrum": spectrum.snapshot() if spectrum is not None else {"state": "off", "code": "", "message": ""},
        "presence": access.presence(role) if access is not None else None,
        # santé de la machine de la station (petit bargraph) : opérateurs seulement, jamais vers un visiteur
        "host": None if listener else shared_monitor().summary(),
        # Breizh Audio Box : opérateurs seulement, et seulement si la station l'emploie ([breizh] enabled)
        **({} if listener or getattr(pipeline, "route", None) is None else {"breizh": pipeline.route.snapshot()}),
        # sonde de qualité réseau : la liaison de CE client (docs/netprobe-cahier-des-charges.md), si la station l'a
        **({} if net is None else {"net": net}),
        # FreeDV en réception ([freedv] enabled) : mode, synchro, SNR, indicatifs ; visiteurs compris
        **({} if getattr(pipeline, "freedv", None) is None else {"freedv": pipeline.freedv.snapshot()}),
        # mode FT8 de la station ([ft8] enabled, docs/ft8-cahier-des-charges.md § 11) : visiteurs compris (Q5)
        **({} if getattr(pipeline, "ft8", None) is None else {"ft8": pipeline.ft8.snapshot()}),
        # diffusion en direct (module « diffusion ») : OPÉRATEURS seulement, si la station l'emploie
        **({} if listener or diffusion is None else {"diffusion": diffusion}),
        # allumage / extinction à distance (gateway/power.py) : OPÉRATEURS seulement, si la station l'a
        **({} if listener or power is None else {"power": power}),
    }


def with_error_code(message: dict) -> dict:
    """Refus (`result` à `ok: false`) et erreurs (`error`) : code du catalogue en plus (`ort`, étape 215), pour que la
    page et l'application l'affichent avec le texte ; motif sans code connu = message inchangé."""
    kind = message.get("type")
    machine = message.get("reason") if kind == "result" and message.get("ok") is False else \
        message.get("code") if kind == "error" else None
    if not isinstance(machine, str) or "ort" in message:
        return message
    code = by_machine(machine)
    return {**message, "ort": code} if code else message


class ControlSession:
    def __init__(self, client_id: str, ctrl: PttController, link: CatLink, pipeline,
                 capabilities: Capabilities | None, send: Callable[[dict], None], *,
                 max_msgs_per_s: int = 30, state_interval_s: float = 0.25,
                 clock: Callable[[], float] = time.monotonic, memories: MemoryStore | None = None,
                 layouts: LayoutStore | None = None, spectrum=None,
                 spectrum_watch: Callable[[bool], None] | None = None, reports=None,
                 role: str = OPERATOR, access=None, disconnect: Callable[[str], None] | None = None,
                 alert: Callable[[str, str], None] | None = None,
                 kick_listener: Callable[[str], bool] | None = None, voices=None, swr=None,
                 netprobe=None, device: str = "", agent: str = "", source: str = "", lang: str = "fr", cw=None):
        self.client_id, self.ctrl, self.link, self.pipeline = client_id, ctrl, link, pipeline
        self.lang = clean_lang(lang)             # langue des textes envoyés à CE client (`detail`, lot T1) ; codes inchangés
        self.role = LISTENER if role == LISTENER else OPERATOR
        self.access = access                     # AccessControl (access.py) ou None : tout client est opérateur
        self.disconnect = disconnect             # (motif) -> None : la couche réseau ferme CETTE connexion
        self.alert = alert                       # (code du catalogue, détail) -> None : alerte ntfy (Notifier.alert) (refus répétés d'un visiteur)
        self.kick_listener = kick_listener       # (compte) -> bool : « Déconnecter » un visiteur (opérateur seulement)
        self._forbidden: deque[float] = deque()
        self._forbidden_logged = 0.0
        self.spectrum = spectrum
        self.spectrum_watch = spectrum_watch     # vue HF ouverte/fermée chez ce client (SpectrumFanout.watch)
        self.reports = reports                   # ReportStore : rapports de problème de la page (bugreports.py)
        self.hf_view = False                     # vue HF affichée chez ce client (dernier spectrum_watch accepté)
        self.on_hf_view: Callable[["ControlSession", bool], None] | None = None   # ModuleBridge.replay (gateway/main)
        # Présence de groupe : commande relayée au module « presence » (ModuleBridge.call), activité de l'opérateur
        # (ModuleBridge.operator_activity) ; posés par gateway/main, None sans le module. Jamais pour un visiteur.
        self.friends_call: Callable[[dict], Awaitable] | None = None
        self.monitoring_call: Callable[[dict], Awaitable] | None = None   # module monlink (opérateurs, lot R5)
        # Diffusion en direct (lot D2) : commande relayée au module « diffusion » et état résumé pour state ; posés par
        # gateway/main, None sans le module. Jamais pour un visiteur.
        self.diffusion_call: Callable[[dict], Awaitable] | None = None
        self.journal_call: Callable[[dict], Awaitable] | None = None     # module journal (opérateurs, lot J1)
        self.sstv = None         # SstvClients (sstv/clients.py) : réception SSTV, opérateurs seulement (lot SS1b)
        self.sstv_tx = None      # SstvTransmitter (gateway/sstv_tx.py) : émission SSTV, [sstv] tx_enabled (lot SS2a)
        self.cattrace = None     # CatTracer (trxstation/cattrace, lecture seule) : opérateurs ; servi aux ADMINISTRATEURS
        self._express_on = False  # installation express pas finie (lot E3) : première émission et défis notés
        self.diffusion_status: Callable[[], dict | None] | None = None
        # Module SDR : commande relayée au module « sdr » (ModuleBridge.call) et rejeu de son état à l'ouverture de la
        # rubrique (ModuleBridge.on_sdr_view) ; posés par gateway/main, None sans le module. Jamais pour un visiteur.
        self.sdr_call: Callable[[dict], Awaitable] | None = None
        self.sdr_arbiter = None                  # SdrArbiter (gateway/sdr_owner.py) : prise exclusive du SDR (lot AN1)
        self.on_sdr_view: Callable[["ControlSession", bool], None] | None = None
        self.sdr_view = False                    # rubrique SDR affichée chez ce client : lignes de waterfall envoyées
        self.sdr_listen = False                  # écoute du SDR (seconde piste audio) demandée par ce client
        self.sdr_audio_offered = False           # cette connexion a une piste pour le son du SDR (posé par webrtc)
        self.on_sdr_listen: Callable[[], None] | None = None   # PeerManager._sdr_listeners_changed
        self.on_operator_activity: Callable[[], None] | None = None
        # Allumage et extinction du poste (gateway/power.py, PowerControl) : posé par webrtc pour un OPÉRATEUR ; None sinon
        self.power = None
        # TOT du poste (trxstation/rigsettings/tot.py, RigTotStore) : posé par webrtc pour un OPÉRATEUR si [safety] rig_tot_warn
        self.rig_tot = None
        # Réglages de menu du poste (gateway/rig_settings.py) : posé par webrtc pour un OPÉRATEUR si la fiche en connaît
        self.rig_settings = None
        # Liste Wake-on-LAN (gateway/wol_list.py, étape 428) : posée par webrtc pour un OPÉRATEUR ; None sinon
        self.wol = None
        # Banc du SQLvox (sqlvox/bench.py, lot SV1, étape 497) : posé par webrtc pour un OPÉRATEUR si [sqlvox] bench
        self.sqlvox_bench = None
        self._sqlvox_last = -1e9                 # dernier extrait demandé (horloge monotone) : un seul par SQLVOX_SAMPLE_GAP_S
        # Arrêt du PC de la station (gateway/host_shutdown.py, étape 429) : posé par webrtc pour un OPÉRATEUR ; seuls
        # les administrateurs s'en servent (hello.features « host_shutdown »)
        self.host_shutdown = None
        self.service_notice: Callable[[], str] | None = None   # message du service d'accès (étape 669), opérateurs
        # Scan de fréquences (trxstation/scan/runner.py) : posé par webrtc pour TOUS (état vu par les visiteurs)
        self.scan = None
        self._scan_listener = lambda message: None if self.closed else self.send(message)
        self._wol_listener = lambda devices: self.send({"type": "wol_devices", "devices": devices})
        self.capabilities, self._send = capabilities, send
        self.memories = memories
        self.layouts = layouts
        self.voices = None if role == LISTENER else voices   # VoiceProfileStore : profils d'égaliseur du COMPTE (opérateurs)
        self.swr = None if role == LISTENER else swr         # SwrRunner : mesure de TOS (opérateurs seulement)
        self.cw = None if role == LISTENER else cw           # CwKeyer (gateway/cw.py, étape 413) ou None
        self._memories_listener = lambda items: self.send({"type": "memories", "items": items})
        self._beeps_listener = lambda settings: self.send({"type": "beeps", "settings": settings})
        self._selcall_listener = lambda status: self.send({"type": "selcall", "status": status.to_dict()})
        self._breizh_listener = lambda entry: self.send({"type": "breizh_event", **entry})
        self._freedv_listener = lambda event: self.send({"type": "freedv_event", **event})
        self.freedv = getattr(pipeline, "freedv", None)   # FreedvService (freedv/service.py) ou None : [freedv] enabled = false
        self.ft8 = getattr(pipeline, "ft8", None)         # Ft8Service (ft8/service.py) ou None : [ft8] enabled = false
        # émission FT8 (gateway/ft8_tx.py, lot W2) : opérateurs seulement, [ft8] tx_enabled
        self.ft8_tx = None if role == LISTENER else getattr(pipeline, "ft8_tx", None)
        # étalonnage numérique (gateway/digital_cal.py, lot N2) : opérateurs seulement
        self.digital_cal = None if role == LISTENER else getattr(pipeline, "digital_cal", None)
        self._ft8_listener = lambda message: self.send(message)   # ft8_decodes : à tous, visiteurs compris (Q5)
        self.breizh = None if role == LISTENER else getattr(pipeline, "route", None)   # TxRoute ou None
        receiver = getattr(pipeline, "selcall", None)
        self.selcall = getattr(receiver, "store", None)   # SELCALL (selcall/receiver.py) ou None : [selcall] enabled = false
        tail = getattr(ctrl, "tail", None)
        self.beeps = getattr(tail, "store", None)  # réglages des bips de fin (gateway/audio/beeps.py) ou None
        if self.role == LISTENER:
            self.beeps = None                    # réglage de la station : rien vers un visiteur
            self.selcall = None                  # code de groupe : jamais vers un visiteur (hello, messages, fonctions) ;
                                                 # le squelch s'applique quand même au son qu'il reçoit
        self.netprobe = netprobe                 # NetProbeHub (netprobe/probe.py) ou None : [netprobe] enabled = false
        self.probe = None                        # ClientProbe de CETTE connexion (ouverte au démarrage)
        self._net_export: tuple[str, bytes] | None = None   # dernier export fabriqué (envoyé par morceaux)
        self.device, self.agent, self.source = device, agent, source   # appareil (aléatoire), « page Windows »..., adresse
        self.tx_note: Callable[[str | None], None] | None = None   # (origin) -> None : compteur des statistiques (ST1)
        self.max_msgs_per_s, self.state_interval_s, self.clock = max_msgs_per_s, state_interval_s, clock
        self._times: deque[float] = deque()
        self._state_task: asyncio.Task | None = None
        self._vox_task: asyncio.Task | None = None
        self._swr_since: float | None = None      # TOS au-dessus du seuil depuis (horloge de la session)
        self._swr_alerted = False                 # une alerte par émission
        self.closed = False

    def send(self, message: dict) -> None:
        try:
            if needs_localize(self.lang, message):
                message = localize(self.lang, message)       # textes de la station dans la langue de CE client (T5)
            self._send(with_error_code(message))
        except Exception:
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur=f"envoi vers {self.client_id}")

    SWR_HOLD_S = 1.0                              # TOS au-dessus du seuil pendant au moins ce temps

    def _swr_watch(self) -> None:
        """Alerte de TOS élevé (2026-11-19) : pendant l'émission de CE client, TOS lu au-dessus de `[safety] swr_alert`
        plus de SWR_HOLD_S => `rig_notice` « swr_high » une fois par émission (et une ligne au journal). ALERTE
        SEULEMENT : aucune coupure (le poste réduit déjà sa puissance de lui-même)."""
        if self.listener:
            return
        limit = getattr(self.ctrl.config.safety, "swr_alert", 0) or 0
        snap = self.ctrl.snapshot()
        if snap.state != "TX" or snap.owner != self.client_id:
            self._swr_since, self._swr_alerted = None, False
            return
        swr = self.link.state.levels.get("SWR") if limit else None
        if not isinstance(swr, (int, float)) or swr < limit:
            self._swr_since = None
            return
        now = self.clock()
        if self._swr_since is None:
            self._swr_since = now
        if self._swr_alerted or now - self._swr_since < self.SWR_HOLD_S:
            return
        self._swr_alerted = True
        from ...errors.emit import render
        freq = self.link.state.frequency_hz or 0
        ctx = {"client": self.client_id, "tos": f"{swr:.1f}", "frequence": f"{freq / 1e6:.4f}", "seuil": f"{limit:g}"}
        emit_event(codes.ORT_5039, logger=log, **ctx)
        _, text = render(codes.ORT_5039, errors_lang(self.lang), **ctx)
        self.send({"type": "rig_notice", "event": "swr_high", "detail": text, "ort": codes.ORT_5039,
                   "swr": round(float(swr), 2)})

    async def _vox_guard(self) -> None:
        """Décision de l'utilisateur (2026-11-19) : à l'ouverture d'une connexion d'opérateur, VOX relu et coupé s'il
        est en marche ; l'opérateur reçoit `rig_notice` (texte du catalogue d'erreurs). Jamais fatal."""
        from ...errors.emit import render
        try:
            event, code, ctx = await self.ctrl.vox_guard(self.client_id)
        except Exception:                                # noqa: BLE001 : une vérification ratée ne ferme pas la session
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur=f"vérification du VOX pour {self.client_id}")
            event = ""
        if event and not self.closed:
            _, text = render(code, errors_lang(self.lang), **ctx)
            self.send({"type": "rig_notice", "event": event, "detail": text, "ort": code})
        try:
            await self._tuner_check(render)
        except Exception:                                # noqa: BLE001
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur=f"réglages du coupleur pour {self.client_id}")
        try:
            await self._rig_tot_check(render)
        except Exception:                                # noqa: BLE001
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur=f"TOT du poste pour {self.client_id}")
        try:
            await self._express_reminder(render)
        except Exception:                                # noqa: BLE001
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur=f"rappel du poste compatible pour {self.client_id}")
        try:
            await self._express_send()
        except Exception:                                # noqa: BLE001
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur=f"liste de l'installation express pour {self.client_id}")
        if self.rig_settings is not None and not self.listener and not self.closed:
            self.rig_settings.add_listener(self._rig_settings_listener)
            await self.rig_settings.on_operator(self.client_id)     # lecture, bascule en « auto » ; ne lève jamais

    def _rig_settings_listener(self, message: dict) -> None:
        if not self.closed:
            self.send(message)

    async def _rig_tot_check(self, render) -> None:
        """TOT du poste (docs/tot-poste-cahier-des-charges.md, décisions du 2026-11-20) : LU à la connexion d'un
        opérateur, poste en réception, jamais écrit ; sur OFF « à coup sûr » => `rig_notice` « rig_tot_off » une fois
        par jour et par compte. Lecture incertaine : rien (rappel à la configuration). L'émission n'est jamais bloquée."""
        store = self.rig_tot
        if store is None or self.listener or self.closed:
            return
        if self.rig_settings is not None and self.rig_settings.handles("rig_tot"):
            return                                       # TOT réglé par la station : ligne de la fenêtre des réglages
        snap = self.ctrl.snapshot()
        if snap.state != "RX" or self.link.state.ptt is not False or self.link.state.power == "off":
            return                                       # pas pendant une émission (locale comprise) ni poste éteint
        from ...rigsettings.tot import read_tot
        cfg = self.ctrl.config
        reading = await read_tot(self.link.client, cfg.rig.model, cfg.rig.ptt_type)
        store.record(reading)
        if reading.state != "off" or self.closed or not store.due(self.client_id):
            return
        store.shown(self.client_id)
        ctx = {"client": self.client_id}
        emit_event(codes.ORT_5041, logger=log, **ctx)
        _, text = render(codes.ORT_5041, errors_lang(self.lang), **ctx)
        self.send({"type": "rig_notice", "event": "rig_tot_off", "detail": text, "ort": codes.ORT_5041})

    async def _express_reminder(self, render) -> None:
        """Installation express d'un poste POTENTIELLEMENT compatible (cahier § 4.2, étape 560) : `rig_notice`
        « express_reminder » à l'opérateur qui se connecte, une fois par semaine et par compte, 3 mois au plus ; jamais
        à un visiteur ni pendant une émission. Rien n'agit sur le poste."""
        if self.listener or self.closed:
            return
        snap = self.ctrl.snapshot()
        if snap.state != "RX" or self.link.state.ptt is not False:
            return
        import datetime as dt
        from ...express import reminder
        state_dir = self.ctrl.config.supervisor.state_dir
        result = await asyncio.to_thread(reminder.take, state_dir, self.client_id, dt.date.today())
        if result is None or self.closed:
            return
        code = reminder.code_of(result)
        ctx = {"poste": result.name or str(result.model), "fin": result.until.isoformat()}
        emit_event(code, logger=log, client=self.client_id, **ctx)
        _, text = render(code, errors_lang(self.lang), **ctx)
        self.send({"type": "rig_notice", "event": "express_reminder", "detail": text, "ort": code})

    async def _express_send(self) -> None:
        """Installation express (lot E3, cahier § 6.4-6.5) : message « express » (première émission, défis, liste de
        fin) à l'opérateur, à la connexion et à chaque changement, tant que la liste n'est pas finie. Jamais à un
        visiteur. Rien n'agit sur le poste."""
        if self.listener or self.closed:
            return
        from ...express import progress
        view = await asyncio.to_thread(progress.view, self.ctrl.config.supervisor.state_dir, self.ctrl.config)
        self._express_on = view is not None
        if view is not None and not self.closed:
            self.send(view)

    async def _express_note(self, kind: str) -> None:
        """Première émission ou défi de sécurité réussi (STOP, connexion fermée, refus hors bande) PENDANT/POUR SA
        propre émission : noté par la station, jamais coché par le client. Ne lève jamais."""
        if not self._express_on or self.listener:
            return
        from ...express import progress
        try:
            changed = await asyncio.to_thread(progress.record, self.ctrl.config.supervisor.state_dir, kind,
                                              self.ctrl.config)
            if changed and not self.closed:
                await self._express_send()
        except Exception:                                # noqa: BLE001 : jamais de gêne pour l'émission
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur=f"installation express ({kind}) pour {self.client_id}")

    def _own_tx(self) -> bool:
        snap = self.ctrl.snapshot()
        return snap.owner == self.client_id and snap.state in ("KEYING", "TX")

    async def _express(self, cmd: Command) -> None:
        """Commande « express » : relire la liste ou noter un point lu. Opérateurs seulement (liste blanche)."""
        from ...express import progress
        cfg = self.ctrl.config
        if cmd.params["action"] == "ack":
            ok = await asyncio.to_thread(progress.ack, cfg.supervisor.state_dir, cmd.params["item"], cfg)
            if not ok:
                self._result(cmd.id, False, reason="express_unavailable", detail="pas d'installation express à suivre")
                return
        view = await asyncio.to_thread(progress.view, cfg.supervisor.state_dir, cfg)
        self._express_on = view is not None
        self._result(cmd.id, True, express=view)
        if view is not None and not self.closed:
            self.send(view)

    async def _tuner_check(self, render) -> None:
        """Décisions de l'utilisateur (2026-11-19) : réglages de menu du poste LUS à la connexion (second port CI-V, table
        par modèle), JAMAIS écrits : coupleur déclaré utilisé (`[rig] tuner`) => accord automatique (faux ou illisible :
        avis) ; DATA MOD qui n'est pas sur USB => avis (la voix de la station ne modulerait pas en mode données)."""
        cfg = self.ctrl.config
        from ...rigsettings.checks import data_mod_check, has_modulation_source, tuner_check
        tuner = getattr(cfg.rig, "tuner", False)
        if not tuner and not has_modulation_source(cfg.rig.model):
            return
        values: dict = {}
        spectrum = self.spectrum
        if spectrum is not None and getattr(spectrum, "active", False) and hasattr(spectrum, "rig_menus"):
            stamp = spectrum.menus_stamp() if hasattr(spectrum, "menus_stamp") else None
            if hasattr(spectrum, "refresh_menus"):
                spectrum.refresh_menus()                 # réglage peut-être changé sur le poste depuis l'ouverture du port
            for _ in range(30):                          # relecture (ou port B qui s'ouvre encore) : 3 s au plus
                if self.closed:
                    break
                if stamp is None or spectrum.menus_stamp() != stamp:
                    values = spectrum.rig_menus()
                    if values:
                        break
                await asyncio.sleep(0.1)
            else:
                values = spectrum.rig_menus()            # pas de relecture à temps : dernière valeur connue
        notices = [data_mod_check(cfg.rig.model, values)]        # voix de la station en mode données
        if tuner:
            notices.append(tuner_check(cfg.rig.model, values))
        codes_of = {"tuner_settings": codes.ORT_5037, "tuner_unverified": codes.ORT_5038, "data_mod": codes.ORT_5040}
        for event, ctx in notices:
            if not event or self.closed:
                continue
            code = codes_of[event]
            ctx = {"client": self.client_id, **ctx}
            emit_event(code, logger=log, **ctx)
            _, text = render(code, errors_lang(self.lang), **ctx)
            self.send({"type": "rig_notice", "event": event, "detail": text, "ort": code})

    @property
    def listener(self) -> bool:
        return self.role == LISTENER

    async def start(self) -> None:
        if not self.listener:
            self.ctrl.connect_client(self.client_id)     # un visiteur ne peut JAMAIS devenir propriétaire de l'émission
        if self.access is not None:
            self.access.opened(self.client_id)
        self.send({"type": "hello", "protocol": PROTOCOL_VERSION, "client_id": self.client_id,
                   "role": self.role,
                   "pseudo": self.access.pseudo(self.client_id) if self.access is not None else "",
                   "version": __version__,                          # affichée par la page (clients authentifiés seulement)
                   "capabilities": self.capabilities.to_dict() if self.capabilities else None,
                   "tx_modes": list(self.ctrl.config.rig.tx_modes),
                   "max_power_w": self.ctrl.config.rig.max_power_w,
                   "memories": self.memories.list() if self.memories else [],
                   "layouts": self.layouts is not None,
                   "spectrum": self.spectrum.capability() if self.spectrum is not None else None,
                   "beeps": self.beeps.config.to_dict() if self.beeps is not None else None,
                   "selcall": self.selcall.status.to_dict() if self.selcall is not None else None,
                   "freedv": self.freedv.snapshot() if self.freedv is not None else None,
                   # FT8 (lot W1b) : mode numérique du poste, fréquences FT8 ; opérateurs seulement
                   "ft8": self.ft8.hello() if self.ft8 is not None and not self.listener else None,
                   # mode du poste en numérique (lot W1c) : bouton SSTV de l'application (commande de mode ORDINAIRE)
                   "digital": self._digital_hello() if not self.listener else None,
                   # rediffusion d'un enregistrement (application) : accordée sur la station, durée bornée au TOT - 5 s
                   "replay": {"max_s": max(0, int(self.ctrl.limits.tot_s) - 5)} if self._replay_allowed() else None,
                   # openRemoteTRX Console sur le réseau (étape 233) : lien pour les opérateurs administrateurs seulement
                   "remote_console": self._remote_console(),
                   # mises à jour connues de la station (latest.json, étape 392) : opérateurs seulement
                   "updates": self._updates(),
                   # fiche technique du poste (étape 393) : délais, filtres, source du squelch, récepteurs
                   "rig_spec": spec.to_dict() if (spec := getattr(self.ctrl, "spec", None)) is not None else None,
                   # étalonnage du squelch (étape 411) : repère et valeur « S5,4 » des clients ; None = repère estimé
                   "squelch_cal": squelchcal.effective(self.ctrl.config, spec),
                   # CW (étape 413) : mode du poste exigé (la page CW propose de l'y mettre) et variante du PTT
                   "cw": ({"mode": cw_data_mode(self.cw.cfg), "variant": self.cw.cfg.cw.ptt_variant}
                          if self.cw is not None and self.cw.enabled and not self.listener else None),
                   # équipements à réveiller (étape 428) : opérateurs seulement, gardés par l'application
                   "wol": {"devices": self.wol.devices()} if self.wol is not None and not self.listener else None,
                   # zones du scan (étape 462, « Zone DX » du 27 MHz) : opérateurs seulement
                   "scan_zones": scanplan.zones() if self.scan is not None and not self.listener else None,
                   # fréquences sautées par le scan guidé (étape 465), gardées sur la station
                   "scan_excludes": self.scan.excludes() if self.scan is not None and not self.listener else None,
                   # modèles de scan nommés (étape 466), gardés sur la station
                   "scan_templates": self.scan.templates.list() if self.scan is not None and not self.listener else None,
                   "lang": self.lang,                                 # langue retenue pour les textes de ce client
                   # message du service d'accès par Internet (étape 669) : texte brut, opérateurs ; "" = aucun
                   "service_notice": self._service_notice(),
                   "features": self.features()})
        if not self.listener:
            self._vox_task = asyncio.ensure_future(self._vox_guard())   # VOX du poste coupé s'il est en marche
        # « spectrum » : canal du même nom ; « layouts » : mises en page personnalisées (layout_get)
        if self.beeps is not None:
            self.beeps.add_listener(self._beeps_listener)             # réglé depuis un autre téléphone : affiché ici
        if self.selcall is not None:
            self.selcall.add_listener(self._selcall_listener)         # armé ailleurs, ou appel reçu : affiché ici
        if self.memories:
            self.memories.add_listener(self._memories_listener)       # une mémoire créée ailleurs apparaît ici aussitôt
        if self.breizh is not None:
            self.breizh.store.add_listener(self._breizh_listener)     # repli, retour, refus : prévenir l'opérateur
        if self.freedv is not None:
            self.freedv.add_listener(self._freedv_listener)           # indicatifs, fins de séquence, abandon : tous
        if self.ft8 is not None:
            self.ft8.add_listener(self._ft8_listener)                 # messages décodés : tous les clients
            if self.ft8.on:
                for message in list(self.ft8.recent):                 # derniers créneaux, pour un client qui arrive
                    self.send(message)
        if self.wol is not None and not self.listener:
            self.wol.add_listener(self._wol_listener)
        if self.scan is not None:
            self.scan.add_listener(self._scan_listener)                # état du scan (bandeau) : tous les clients
            if self.scan.busy:
                self.send(self.scan.message())                 # liste changée au menu 8.6 : envoyée aussitôt
        if self.netprobe is not None:
            try:
                self.probe = self.netprobe.open(self.client_id, self.role, self.device, self.agent, self.source, self.send)
            except Exception:                            # la sonde ne doit jamais empêcher une connexion
                emit_event(codes.ORT_4509, logger=log, trace=True, erreur=f"ouverture pour {self.client_id}")
        self.send(self._state())
        self._state_task = asyncio.get_running_loop().create_task(self._state_loop())

    def _service_notice(self) -> str | None:
        if self.service_notice is None or self.listener:
            return None
        try:
            return str(self.service_notice() or "")[:500]
        except Exception:                               # jamais de hello manqué pour un message d'information
            return None

    def features(self) -> list[str]:
        """hello.features : ce que CETTE station offre. Un client affiche une fonction parce qu'elle est annoncée ici,
        jamais d'après un numéro de version (docs/protocole.md)."""
        offered = {"memories": self.memories is not None, "layouts": self.layouts is not None,
                   "spectrum": self.spectrum is not None and self.spectrum.capability() is not None,
                   "beeps": self.beeps is not None, "bug_report": self.reports is not None,
                   "selcall": self.selcall is not None,
                   "selcall_send": self.selcall is not None and getattr(self.ctrl, "tail", None) is not None,
                   "selcall_calibrate": self.selcall is not None and getattr(self.ctrl, "tail", None) is not None,
                   "digital_calibrate": self.digital_cal is not None and self.digital_cal.available,
                   "digital_check": self.digital_cal is not None and self.digital_cal.available,
                   "digital_mod_level": (self.digital_cal is not None and self.digital_cal.available
                                         and bool((self.digital_cal.mod_level_info() or {}).get("writable"))),
                   "presence": self.access is not None,
                   "host": not self.listener,
                   "voice_profiles": self.voices is not None,
                   "swr": self.swr is not None and self.ctrl.config.swr.enabled,
                   "replay": self._replay_allowed(),
                   "remote_console": self._remote_console() is not None,
                   "breizh": self.breizh is not None,
                   "netprobe": self.netprobe is not None,
                   "friends": self.friends_call is not None and not self.listener,
                   "monitoring": self.monitoring_call is not None and not self.listener,
                   "diffusion": self.diffusion_call is not None and not self.listener,
                   "journal": self.journal_call is not None and not self.listener,
                   "cattrace": self._cattrace_admin(),
                   "sstv": self.sstv is not None and not self.listener,
                   "freedv": self.freedv is not None,
                   "ft8": self.ft8 is not None and not self.listener,
                   "ft8_tx": self.ft8_tx is not None and self.ft8_tx.enabled,
                   "ft8_qso": self.ft8_tx is not None and self.ft8_tx.enabled,
                   "sstv_tx": self.sstv_tx is not None and self.sstv_tx.enabled and not self.listener,
                   "sstv_templates": self.sstv is not None and getattr(self.sstv, "templates", None) is not None
                                     and not self.listener,               # gabarits SSTV (lot SS3)
                   "sdr": self.sdr_call is not None and not self.listener,
                   "sdr_audio": self.sdr_call is not None and not self.listener and self.sdr_audio_offered,
                   "diffusion_sdr": (self.diffusion_call is not None and self.sdr_call is not None
                                     and self.sdr_arbiter is not None and not self.listener),
                   # diffusion avec analyse du signal (lot AN3b, mode B) : depuis le SDR, si la station l'a permise
                   "analysis": (self.diffusion_call is not None and self.sdr_call is not None
                                and self.sdr_arbiter is not None and not self.listener
                                and bool(getattr(getattr(self.ctrl.config, "diffusion", None), "analysis", False))),
                   "power": self.power is not None and not self.listener and self.power.available,
                   "cw": self.cw is not None and self.cw.enabled,
                   "wol": self.wol is not None and not self.listener,
                   "sqlvox_bench": self.sqlvox_bench is not None and not self.listener,
                   "rig_settings": self.rig_settings is not None and not self.listener,
                   "scan": self.scan is not None and not self.listener,
                   "scan_spectrum": (self.scan is not None and not self.listener
                                     and self.scan.spectrum_available()),
                   "scan_zone": self.scan is not None and not self.listener,
                   "scan_exclude": self.scan is not None and not self.listener,
                   "scan_template": self.scan is not None and not self.listener,
                   "host_shutdown": (self.host_shutdown is not None and not self.listener
                                     and self.host_shutdown.is_admin(self.client_id))}
        return [*BASE_FEATURES, *(name for name, on in offered.items() if on)]

    def _cattrace_admin(self) -> bool:
        """Traceur CAT : opérateur marqué administrateur (admin = true dans [[clients]]), jamais un visiteur."""
        if self.cattrace is None or self.listener:
            return False
        try:
            return any(c.id == self.client_id and c.admin is True for c in self.ctrl.config.clients)
        except Exception:
            return False

    def _remote_console(self) -> dict | None:
        cfg = self.ctrl.config
        rc = getattr(cfg, "remote_console", None)
        if self.listener or rc is None or rc.enabled is not True:
            return None
        admin = any(c.id == self.client_id and c.admin is True for c in cfg.clients)
        return {"port": rc.port} if admin else None

    def _updates(self) -> dict | None:
        """Dernière version publiée de la station (si plus récente que celle qui tourne) et de l'application, d'après
        `<state_dir>/update/latest.json` écrit par trx-update-check ; None pour un visiteur ou sans ce fichier."""
        if self.listener:
            return None
        try:
            known = read_state(state_path(self.ctrl.config.supervisor.state_dir))
        except Exception:                                  # jamais d'exception ici : hello part quoi qu'il arrive
            known = None
        if known is None:
            return None
        station = None
        if known.release is not None and (parse_version(known.release.version) or ()) > (parse_version(__version__) or ()):
            station = {"version": known.release.version, "page_url": known.release.page_url}
        app = {"version": known.app.version, "code": known.app.code, "page_url": known.app.page_url} if known.app else None
        return {"station": station, "app": app}

    def _replay_allowed(self) -> bool:
        return not self.listener and self.ctrl.config.safety.allow_replay is True

    def _state(self) -> dict:
        net = None
        if self.probe is not None:
            try:
                net = self.probe.state()
            except Exception:
                emit_event(codes.ORT_4509, logger=log, trace=True, erreur=f"état pour {self.client_id}")
        diffusion = None
        if self.diffusion_status is not None and not self.listener:
            try:
                diffusion = self.diffusion_status()
            except Exception:
                diffusion = None
        power = None
        if self.power is not None and not self.listener:
            try:
                power = self.power.snapshot()
            except Exception:
                power = None
        return build_state(self.link, self.ctrl, self.pipeline, self.spectrum, self.access, self.role, net, diffusion,
                           power)

    async def _wol_wake(self, cmd: Command) -> None:
        """Paquet magique envoyé par la station vers un équipement de SA liste (étape 428)."""
        if self.wol is None or self.listener:
            self._result(cmd.id, False, reason="wol_unavailable")
            return
        done = await asyncio.to_thread(self.wol.wake, cmd.params["mac"])
        if done is None:
            self._result(cmd.id, False, reason="wol_unknown")
        elif done[1] == 0:
            self._result(cmd.id, False, reason="wol_send_failed")
        else:
            emit_event(codes.ORT_4019, logger=log, compte=self.client_id, action=f"réveil Wake-on-LAN de « {done[0]} »")
            self._result(cmd.id, True, name=done[0], sent=done[1])

    async def _sqlvox_sample(self, cmd: Command) -> None:
        """Banc du SQLvox (lot SV1, étape 497) : garde les 10 dernières secondes reçues avec l'étiquette de l'opérateur.
        Réception seule ; refusé pendant une émission (l'anneau est de toute façon vidé dès qu'on émet)."""
        from ...sqlvox.bench import BenchRefused, rig_meta
        if self.sqlvox_bench is None or self.listener:
            self._result(cmd.id, False, reason="sqlvox_bench_off")
            return
        if self.ctrl.snapshot().state != "RX":
            self._result(cmd.id, False, reason="sqlvox_bench_tx")
            return
        now = time.monotonic()
        if now - self._sqlvox_last < SQLVOX_SAMPLE_GAP_S:   # double appui : un seul extrait
            self._result(cmd.id, False, reason="sqlvox_bench_busy")
            return
        self._sqlvox_last = now
        meta = rig_meta(self.link.state, __version__)
        try:
            clip = await asyncio.to_thread(self.sqlvox_bench.save, cmd.params["label"], meta)
        except BenchRefused as exc:
            self._result(cmd.id, False, reason=exc.reason)
        except OSError:
            self._result(cmd.id, False, reason="sqlvox_bench_storage")
        else:
            self._result(cmd.id, True, name=clip.name, seconds=clip.seconds, count=clip.count,
                         max=self.sqlvox_bench.max_clips)

    async def _power_command(self, cmd: Command) -> None:
        """Allumage / extinction du poste (OPÉRATEURS : la liste blanche des visiteurs ne les contient pas)."""
        from ..power import PowerError
        if self.power is None:
            self._result(cmd.id, False, reason="power_disabled",
                         detail="allumage et extinction à distance hors service sur cette station (openRemoteTRX Console, menu 2.8)")
            return
        if cmd.name == "power_off":
            result = await self.power.power_off(self.client_id, how="stop_hold")      # Refused : refus habituel
            emit_event(codes.ORT_4019, logger=log, compte=self.client_id, action="arrêt du poste à distance")
            self._result(cmd.id, True, **result)
            return

        def progress(message: dict) -> None:
            if not self.closed:
                self.send({"type": "power_progress", **message})

        task = self.power.power_on(self.client_id, how=cmd.params.get("how", "button"), progress=progress)
        emit_event(codes.ORT_4019, logger=log, compte=self.client_id, action="allumage du poste à distance")
        try:
            result = await asyncio.shield(task)     # une connexion fermée n'interrompt pas l'allumage
        except PowerError as exc:
            self._result(cmd.id, False, reason=exc.reason, ort=exc.ort, step=exc.step, detail=exc.detail)
            return
        self._result(cmd.id, True, **result)

    async def close(self) -> None:
        """Idempotent. Désenregistre le client : coupe l'émission s'il en était propriétaire."""
        if self.closed:
            return
        self.closed = True
        if self.memories:
            self.memories.remove_listener(self._memories_listener)
        if self.beeps is not None:
            self.beeps.remove_listener(self._beeps_listener)
        if self.selcall is not None:
            self.selcall.remove_listener(self._selcall_listener)    # la déconnexion ne change PAS l'état du SELCALL
        if self.breizh is not None:
            self.breizh.store.remove_listener(self._breizh_listener)
        if self.freedv is not None:
            self.freedv.remove_listener(self._freedv_listener)
        if self.ft8 is not None:
            self.ft8.remove_listener(self._ft8_listener)          # le mode FT8 est celui de la STATION : il reste
        if self.wol is not None:
            self.wol.remove_listener(self._wol_listener)
        if self.sstv_tx is not None and not self.listener:
            self.sstv_tx.forget(self.client_id)          # autorisation du TOT oubliée ; image en cours coupée net
        if self.sstv is not None and not self.listener:
            self.sstv.leave(self.client_id)              # image en cours finie, puis arrêt sauf veille (décision 7)
            forget = getattr(self.sstv, "forget", None)
            if forget is not None:
                forget(self.client_id)                   # gabarit à moitié envoyé oublié (lot SS3)
        if self.scan is not None:
            self.scan.remove_listener(self._scan_listener)
            if not self.listener and self.scan.owner == self.client_id:
                await self.scan.stop("owner_left", by=self.client_id)   # connexion perdue : scan arrêté, poste remis
        if self.rig_settings is not None:
            self.rig_settings.remove_listener(self._rig_settings_listener)
        arb = self.sdr_arbiter
        if arb is not None and arb.owned_by(self.client_id) and arb.owner["purpose"] == "etalonnage":
            arb.release("connexion fermée pendant l'étalonnage")     # jamais de SDR gardé par une page partie
        if self.probe is not None:
            try:
                self.netprobe.close(self.probe)
            except Exception:
                emit_event(codes.ORT_4509, logger=log, trace=True, erreur=f"fermeture pour {self.client_id}")
        if self._vox_task is not None:
            self._vox_task.cancel()
        if self._state_task is not None:
            self._state_task.cancel()
            await asyncio.gather(self._state_task, return_exceptions=True)
        if self.cw is not None:
            self.cw.forget(self.client_id)                   # tonalité arrêtée net AVANT la coupure du PTT
        if self.ft8_tx is not None:
            self.ft8_tx.forget(self.client_id)               # FT8 désarmé : aucune émission suivante
        if not self.listener:
            own_tx = self._express_on and self._own_tx()
            await self.ctrl.disconnect_client(self.client_id)
            if own_tx:
                await self._express_note("close")           # défi : connexion fermée pendant SA propre émission

    async def _state_loop(self) -> None:
        last_key, last_sent = "", 0.0
        while not self.closed:
            message = self._state()
            self._swr_watch()
            key, now = json.dumps(message, sort_keys=True), self.clock()
            if key != last_key or now - last_sent >= 1.0:
                self.send(message)
                last_key, last_sent = key, now
            await asyncio.sleep(self.state_interval_s)

    # ------------------------------------------------------------------ commandes

    async def _scan_command(self, cmd) -> None:
        """Scan de fréquences (docs/scan-cahier-des-charges.md) : RÉCEPTION SEULE, piloté par la station."""
        if self.scan is None or self.listener:
            self._result(cmd.id, False, reason="scan_unavailable")
            return
        try:
            if cmd.name == "scan_start":
                info = await self.scan.start(self.client_id, cmd.params)
                emit_event(codes.ORT_4019, logger=log, compte=self.client_id, action=f"scan lancé ({info['range']['name']})")
                self._result(cmd.id, True, scan=info)
            elif cmd.name == "scan_stop":
                await self.scan.stop("user", by=self.client_id)
                self._result(cmd.id, True, scan=self.scan.message())
            elif cmd.name == "scan_skip":
                self.scan.skip()
                self._result(cmd.id, True)
            elif cmd.name == "scan_template_save":
                p = dict(cmd.params)
                replace = p.pop("replace", False)
                items = self.scan.template_save(p, replace)
                emit_event(codes.ORT_4019, logger=log, compte=self.client_id, action=f"modèle de scan enregistré : {p['name']}")
                self._result(cmd.id, True, templates=items)
            elif cmd.name == "scan_template_delete":
                self._result(cmd.id, True, templates=self.scan.template_delete(cmd.params["name"]))
            elif cmd.name in ("scan_exclude_add", "scan_exclude_remove"):
                p = cmd.params
                items = (self.scan.exclude_add if cmd.name == "scan_exclude_add" else self.scan.exclude_remove)(
                    p["hz"], p["mode"])
                emit_event(codes.ORT_4019, logger=log, compte=self.client_id, action=(
                    f"fréquence {'sautée' if cmd.name == 'scan_exclude_add' else 'rendue'} au scan : "
                    f"{p['hz'] / 1000:.3f} kHz {p['mode']}"))
                self._result(cmd.id, True, excludes=items)
            else:                                                # scan_return
                self._result(cmd.id, True, home=await self.scan.go_home())
        except Refused as exc:
            self._result(cmd.id, False, reason=exc.reason, detail=str(exc))
        except (RigError, CatConnectionError) as exc:
            self._result(cmd.id, False, reason="cat_error", detail=str(exc))

    async def _swr_command(self, cmd) -> None:
        """Mesure de TOS (docs/tos-cahier-des-charges.md). swr_start : prises d'émission NORMALES de CE client, une par
        point (swr/runner.py) ; la progression arrive par les messages « swr » envoyés à CE client seulement."""
        from ...swr.plan import PlanError
        if self.swr is None or not self.ctrl.config.swr.enabled:
            self._result(cmd.id, False, reason="swr_unavailable")
            return
        p = cmd.params
        if cmd.name == "swr_plan":
            try:
                plan = self.swr.make_plan(p["low_hz"], p["high_hz"], p["points"], p["power_pct"])
            except PlanError as exc:
                self._result(cmd.id, False, reason=exc.code, detail=str(exc))
            else:
                self._result(cmd.id, True, plan=plan, choices=self.swr.store.choices(self.client_id))
        elif cmd.name == "swr_start":
            plan = await self.swr.start(self.client_id, p["low_hz"], p["high_hz"], p["points"], p["power_pct"], self.send)
            emit_event(codes.ORT_4019, logger=log, compte=self.client_id,
                       action=f"mesure de TOS lancée : {len(plan['points'])} points, {plan['power_pct']} % en {plan['fm_mode']}")
            self._result(cmd.id, True, plan=plan)
        elif cmd.name == "swr_cancel":
            await self.swr.cancel(self.client_id)
            self._result(cmd.id, True)
        else:                                            # swr_last
            self._result(cmd.id, True, last=self.swr.store.last(), choices=self.swr.store.choices(self.client_id))

    async def _freedv_set(self, cmd) -> None:
        """Mode FreeDV de la station (réception) : n'agit JAMAIS sur le poste ; refusé pendant toute émission (de la
        station ou au micro du poste), comme le cahier FreeDV le demande pour l'entrée et la sortie du mode."""
        from ...freedv.service import FreedvUnavailable
        if self.freedv is None:
            self._result(cmd.id, False, reason="freedv_unavailable")
            return
        if self.ctrl.snapshot().state != "RX" or bool(getattr(self.link.state, "ptt", False)):
            self._result(cmd.id, False, reason="freedv_tx", detail="émission en cours : mode FreeDV changé après")
            return
        try:
            await self.freedv.set_on(cmd.params["on"])
        except FreedvUnavailable as exc:
            self._result(cmd.id, False, reason=exc.reason, detail=exc.detail)
            return
        log.info("mode FreeDV %s par %s", "choisi" if cmd.params["on"] else "quitté", self.client_id)
        self._result(cmd.id, True, freedv=self.freedv.snapshot())

    async def _ft8_set(self, cmd) -> None:
        """Mode FT8 de la station (docs/ft8-cahier-des-charges.md § 4, lot W1b) : en entrant, le poste est mis dans le
        mode numérique et sur la fréquence FT8 de la bande par les commandes ORDINAIRES (Refused comme un changement de
        mode) ; refusé pendant toute émission. Réception seule : aucune émission FT8 dans ce lot."""
        from ...ft8.service import Ft8Error
        if self.ft8 is None or self.listener:
            self._result(cmd.id, False, reason="ft8_unavailable")
            return
        on = cmd.params["on"]
        if on:
            if self.ctrl.snapshot().state != "RX" or bool(getattr(self.link.state, "ptt", False)):
                self._result(cmd.id, False, reason="ft8_tx", detail="émission en cours : mode FT8 choisi après")
                return
            if (self.cw is not None and getattr(self.cw, "owner", None)) or (self.freedv is not None and self.freedv.on):
                self._result(cmd.id, False, reason="ft8_busy", detail="CW armée ou FreeDV en service")
                return
        try:
            await self.ft8.set_on(on, by=self.client_id)
        except Ft8Error as exc:
            self._result(cmd.id, False, reason=exc.reason, detail=exc.detail)
            return
        self._result(cmd.id, True, ft8=self.ft8.snapshot())

    def _ft8_send(self, message: dict) -> None:
        """Messages de l'émission FT8 vers son propriétaire : alertes (Text) rendues dans SA langue."""
        alert = message.get("alert")
        if isinstance(alert, Text):
            message = {**message, "alert": alert.render(self.lang)}
        self.send(message)

    async def _ft8_tx_command(self, cmd) -> None:
        """Émission FT8 manuelle (docs/ft8-cahier-des-charges.md § 6, lot W2) : ft8_arm n'émet rien ; ft8_send = UNE
        émission au prochain créneau, prise d'émission normale ; ft8_stop / ft8_stop_after arrêtent."""
        tx = self.ft8_tx
        if tx is None or not tx.enabled or self.ft8 is None:
            self._result(cmd.id, False, reason="ft8_tx_off", detail="émission FT8 non permise par la station")
            return
        if cmd.name == "ft8_arm":
            if self.cw is not None and getattr(self.cw, "owner", None):
                self._result(cmd.id, False, reason="ft8_busy", detail="CW armée")
                return
            try:
                status = await tx.arm(self.client_id, cmd.params, self._ft8_send)
            except DigitalRefused as exc:
                self._result(cmd.id, False, reason=exc.reason, detail=str(exc), changed=exc.changed,
                             calibration=self.digital_cal.status() if self.digital_cal is not None else None)
                return
            self._result(cmd.id, True, tx=status)
        elif cmd.name == "ft8_send":
            self._result(cmd.id, True, tx=tx.send_message(self.client_id, cmd.params))
        elif cmd.name == "ft8_qso":
            self._result(cmd.id, True, tx=tx.start_qso(self.client_id, cmd.params))
        else:
            self._result(cmd.id, True, tx=await tx.stop(self.client_id, after=cmd.name == "ft8_stop_after"))

    def _breizh_command(self, cmd) -> None:
        """Breizh Audio Box : réglages de la route du micro, jamais d'effet sur le PTT ; pris à la PROCHAINE émission."""
        route = self.breizh
        if route is None:
            self._result(cmd.id, False, reason="breizh_unavailable")
            return
        if cmd.name == "breizh_log":
            self._result(cmd.id, True, entries=route.store.last(50))
        elif cmd.name == "breizh_reactivate":
            pending = route.link.reactivate()
            emit_event(codes.ORT_4019, logger=log, compte=self.client_id, action="réactivation de Breizh Audio Box")
            self._result(cmd.id, True, pending=pending, breizh=route.snapshot())
        else:                                            # breizh_set
            before = route.store.settings.bypass
            try:
                settings = route.store.update(**cmd.params)
            except OSError as exc:
                emit_event(codes.ORT_1008, logger=log, fonction="Breizh Audio Box", erreur=str(exc), effet="refusé")
                self._result(cmd.id, False, reason="breizh_storage_error")
                return
            if settings.bypass != before:
                route.store.event("bypass" if settings.bypass else "unbypass",
                                  Text("station.breizh_bypass_on" if settings.bypass else "station.breizh_bypass_off",
                                       client=self.client_id))
            self._result(cmd.id, True, breizh=route.snapshot())

    async def _memory_command(self, cmd) -> None:
        if self.memories is None:
            self._result(cmd.id, False, reason="memories_unavailable")
            return
        params = cmd.params
        if cmd.name == "memory_save":
            try:
                memory = self.memories.save(name=params["name"], hz=params["hz"], mode=params["mode"],
                                            favorite=params["favorite"], memory_id=params["memory_id"])
            except MemoryStoreError as exc:
                self._result(cmd.id, False, reason="storage_error", detail=str(exc))
                return
            self._result(cmd.id, True, memory=memory.to_dict())
        elif cmd.name == "memory_delete":
            try:
                deleted = self.memories.delete(params["memory_id"])
            except MemoryStoreError as exc:
                self._result(cmd.id, False, reason="storage_error", detail=str(exc))
                return
            self._result(cmd.id, deleted, **({} if deleted else {"reason": "unknown_memory"}))
        else:                                                                 # memory_recall : mode d'abord, puis fréquence
            memory = self.memories.get(params["memory_id"])
            if memory is None:
                self._result(cmd.id, False, reason="unknown_memory")
                return
            if self.link.state.mode != memory.mode:                           # inutile de toucher au filtre si le mode est le bon
                await self.ctrl.set_mode(memory.mode)
            await self.ctrl.set_frequency(memory.hz)
            self._result(cmd.id, True, memory=memory.to_dict())

    def _layout_command(self, cmd) -> None:
        """Profil de mise en page de CE client. Aucun effet sur le poste : le profil ne fait que présenter."""
        if self.layouts is None:
            self._result(cmd.id, False, reason="layouts_unavailable")
            return
        try:
            if cmd.name == "layout_save":
                report = self.layouts.save(self.client_id, cmd.params["profile"], self.capabilities)
                self._result(cmd.id, True, warnings=report.warnings)
                return
            if cmd.name == "layout_reset":
                self.layouts.reset(self.client_id)
        except LayoutInvalid as exc:
            self._result(cmd.id, False, reason="layout_invalid", detail=str(exc), errors=exc.report.errors)
            return
        except LayoutStorageError as exc:
            self._result(cmd.id, False, reason="layout_storage_error", detail=str(exc))
            return
        profile, source = self.layouts.get(self.client_id)
        warnings = validate_profile(profile, self.capabilities).warnings
        self._result(cmd.id, True, profile=profile, source=source, warnings=warnings)

    async def _selcall_send(self, cmd) -> None:
        """Appel SELCALL manuel : ÉMISSION par ce client (mêmes vérifications que toggle), code armé, trame N fois."""
        tail = getattr(self.ctrl, "tail", None)
        if self.selcall is None or tail is None:
            self._result(cmd.id, False, reason="selcall_unavailable")
            return
        status = self.selcall.status
        if status.state == "disabled" or not status.code:
            self._result(cmd.id, False, reason="selcall_not_armed")
            return
        from ...selcall import protocol as sp
        sc = self.ctrl.config.selcall
        code, repeat, gap = status.code, sc.manual_repeat, sc.manual_gap_ms / 1000
        duration = repeat * sp.duration_s(code) + (repeat - 1) * gap
        store = self.selcall

        async def sequence() -> None:
            try:
                await tail.play_selcall_call(code, repeat, gap, progress=lambda k, n: store.set_sending(f"{k}/{n}"))
            finally:
                store.set_sending("")

        emit_event(codes.ORT_4019, logger=log, compte=self.client_id, action=f"appel SELCALL manuel {code} ({repeat} fois)")
        snapshot = await self.ctrl.send_selcall(self.client_id, sequence, duration)    # Refused : refus comme toggle
        self._result(cmd.id, True, ptt=snapshot.to_dict())

    async def _selcall_calibrate(self, cmd) -> None:
        """Réglage automatique du niveau de la trame d'après l'ALC : ÉMISSION d'un ton par paliers (mêmes vérifications que
        toggle, micro du client fermé, toute coupure l'interrompt) ; niveau retenu enregistré et annoncé à tous."""
        tail = getattr(self.ctrl, "tail", None)
        if self.selcall is None or tail is None:
            self._result(cmd.id, False, reason="selcall_unavailable")
            return
        from ...selcall import calibrate
        store, link = self.selcall, self.link

        def read_alc():
            value = link.state.levels.get("ALC")
            return float(value) if isinstance(value, (int, float)) else None

        async def step(level, seconds):
            await tail.play_tone(calibrate.TONE_HZ, level, seconds)

        async def sequence() -> None:
            try:
                level, why = await calibrate.run(step, read_alc, store.set_sending)
                if level is not None:
                    store.set_options(tx_level_dbfs=level)
                emit_event(codes.ORT_4019, logger=log, compte=self.client_id, action=f"réglage automatique SELCALL : {why}")
                store.set_calibration(why)
            finally:
                store.set_sending("")

        store.set_calibration("")
        emit_event(codes.ORT_4019, logger=log, compte=self.client_id, action="réglage automatique du niveau SELCALL demandé")
        snapshot = await self.ctrl.send_selcall(self.client_id, sequence, calibrate.duration_s())
        self._result(cmd.id, True, ptt=snapshot.to_dict())

    def _digital_hello(self) -> dict:
        """hello.digital : mode du poste en numérique (lot W1c) et état de l'étalonnage (lot N2, cahier § 9)."""
        out: dict = {"mode": digital_mode(self.ctrl.config)}
        if self.digital_cal is not None and self.digital_cal.available:
            try:
                out["calibration"] = self.digital_cal.status()
            except Exception:                                # noqa: BLE001 : fichier illisible = pas d'étalonnage
                out["calibration"] = {"state": "none", "running": None}
            out["mod_level"] = self.digital_cal.mod_level_info()
        return out

    async def _digital_calibrate(self, cmd) -> None:
        """Étalonnage du niveau d'émission numérique (cahier § 5) : UNE émission NORMALE de CE client (mêmes refus que
        toggle, micro fermé, toute coupure l'interrompt) ; progression en messages « digital_calibration » à CE client,
        état final (hello.digital.calibration) aussi."""
        if self.digital_cal is None or not self.digital_cal.available:
            self._result(cmd.id, False, reason="digital_cal_unavailable")
            return
        plan = await self.digital_cal.start(self.client_id, self.send)      # Refused : refus comme toggle
        emit_event(codes.ORT_4019, logger=log, compte=self.client_id, action="étalonnage numérique lancé")
        self._result(cmd.id, True, plan=plan)

    async def _digital_check(self, cmd) -> None:
        """Contrôle des réglages avant une émission numérique (cahier § 6.1) : LECTURE SEULE, en réception. Refus avec
        les réglages qui diffèrent (`changed`) ; accepté : niveau en service et alertes (`warnings`)."""
        if self.digital_cal is None or not self.digital_cal.available:
            self._result(cmd.id, False, reason="digital_cal_unavailable")
            return
        try:
            out = await self.digital_cal.check(self.client_id)
        except DigitalRefused as exc:
            self._result(cmd.id, False, reason=exc.reason, detail=str(exc), changed=exc.changed,
                         calibration=self.digital_cal.status())
            return
        warnings = [w.render(self.lang) if isinstance(w, Text) else str(w) for w in out.pop("warnings", [])]
        self._result(cmd.id, True, **out, warnings=warnings, calibration=self.digital_cal.status())

    async def _digital_mod_level_set(self, cmd) -> None:
        """« Mettre USB MOD Level à 50 % » (cahier numérique § 5.3, point 7) : bouton EXPRÈS de l'opérateur, en
        réception ; Refused (refus comme les autres) sinon. Réponse : label, before_pct, after_pct, changed, calibration."""
        if self.digital_cal is None or not self.digital_cal.available:
            self._result(cmd.id, False, reason="digital_cal_unavailable")
            return
        emit_event(codes.ORT_4019, logger=log, compte=self.client_id, action="niveau du poste à la valeur conseillée demandé")
        out = await self.digital_cal.set_mod_level(self.client_id)
        self._result(cmd.id, True, **out)

    def _selcall_command(self, cmd) -> None:
        """SELCALL : n'agit que sur le son reçu par les clients (squelch), jamais sur le poste ni sur l'émission."""
        if self.selcall is None:
            self._result(cmd.id, False, reason="selcall_unavailable")
            return
        if cmd.name == "selcall_activate":
            status = self.selcall.activate(cmd.params["code"])
        elif cmd.name == "selcall_rearm":
            status = self.selcall.rearm()
        elif cmd.name == "selcall_deactivate":
            status = self.selcall.deactivate()
        else:
            status = self.selcall.set_options(**cmd.params)
        log.info("SELCALL : %s par %s -> %s", cmd.name, self.client_id, status.state)
        self._result(cmd.id, True, status=status.to_dict())

    def _net_command(self, cmd) -> None:
        """Sonde de qualité réseau. net_ping / net_pong / net_report : sans réponse (fréquents) ; les autres : `result`.
        Toute erreur reste ici : la sonde ne gêne jamais la session ni l'émission."""
        silent = cmd.name in ("net_ping", "net_pong", "net_report")
        if self.probe is None:
            if not silent:
                self._result(cmd.id, False, reason="netprobe_unavailable")
            return
        try:
            if cmd.name == "net_ping":
                self.probe.on_ping(cmd.params)
            elif cmd.name == "net_pong":
                self.probe.on_pong(cmd.params)
            elif cmd.name == "net_report":
                self.probe.on_report(cmd.params["report"])
            elif cmd.name == "net_backlog":
                self.probe.on_backlog(cmd.params["reports"])
                self._result(cmd.id, True, count=len(cmd.params["reports"]))
            elif cmd.name == "net_stats":
                self._result(cmd.id, True, stats=self.netprobe.stats(cmd.params["days"], cmd.params["device"]))
            elif cmd.name == "net_clear":
                self.netprobe.clear(self.client_id)
                self._result(cmd.id, True)
            elif cmd.name == "net_thresholds":
                self._result(cmd.id, True, thresholds=self.netprobe.set_thresholds(cmd.params))
            elif cmd.name == "net_vpn_ignore":
                self.netprobe.vpn.ignore(cmd.params["address"])
                self._result(cmd.id, True)
            elif cmd.name == "net_export":                      # zip anonyme, par morceaux de 36 ko (base64 : 48 ko)
                part = cmd.params["part"]
                if part == 0 or self._net_export is None:
                    self._net_export = self.netprobe.export()
                name, blob = self._net_export
                chunk = 36_000
                parts = max(1, -(-len(blob) // chunk))
                if part >= parts:
                    self._result(cmd.id, False, reason="invalid", detail=f"{parts} morceau(x) seulement")
                else:
                    self._result(cmd.id, True, name=name, part=part, parts=parts, size=len(blob),
                                 data=base64.b64encode(blob[part * chunk:(part + 1) * chunk]).decode("ascii"))
        except Exception:
            emit_event(codes.ORT_4509, logger=log, trace=True, erreur=f"commande {cmd.name} de {self.client_id}")
            if not silent:
                self._result(cmd.id, False, reason="netprobe_error")

    def bye(self, reason: str, message: str = "") -> None:
        """Dernier message avant que la station ferme cette connexion : le client affiche le motif et ne se
        reconnecte pas tout seul."""
        if self.lang != "fr" and not isinstance(message, Text):   # motif connu : texte dans la langue du client
            message = client_text(self.lang, "acces." + reason) or message   # (un Text précis est traduit par send)
        self.send({"type": "bye", "reason": reason, "message": message or MESSAGES.get(reason, reason)})

    def _forbid(self, name: str, ident) -> None:
        """Commande refusée à un visiteur : réponse, journal limité, fermeture au-delà de 20 refus par minute."""
        now = self.clock()
        self._forbidden.append(now)
        while self._forbidden and now - self._forbidden[0] > FORBIDDEN_WINDOW_S:
            self._forbidden.popleft()
        if now - self._forbidden_logged >= 1.0:
            self._forbidden_logged = now
            emit_event(codes.ORT_4306, logger=log, visiteur=self.client_id, commande=name[:40])
        self._result(ident, False, reason="forbidden", detail="visiteur : réception seule, aucune commande")
        if len(self._forbidden) > FORBIDDEN_LIMIT and self.disconnect is not None:
            emit_event(codes.ORT_4307, logger=log, visiteur=self.client_id, max=FORBIDDEN_LIMIT, n=len(self._forbidden))
            if self.alert is not None:
                self.alert(codes.ORT_4307, visiteur=self.client_id, max=FORBIDDEN_LIMIT, n=len(self._forbidden))
            self._forbidden.clear()
            self.disconnect("too_many_forbidden")

    async def _friends(self, cmd: Command) -> None:
        """Présence de groupe : relayée au module, qui n'agit JAMAIS sur le poste ; son refus revient tel quel."""
        if self.friends_call is None or self.listener:
            self._result(cmd.id, False, reason="friends_unavailable", detail="présence de groupe non disponible")
            return
        try:
            data = await self.friends_call({"action": cmd.params["action"], "args": cmd.params["args"],
                                            "client": self.client_id})
        except CommandRefused as exc:
            self._result(cmd.id, False, reason=exc.code, detail=str(exc))
            return
        except Exception:
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur=f"commande friends de {self.client_id}")
            self._result(cmd.id, False, reason="friends_error")
            return
        if cmd.params["action"] == "view":
            self._friends_bands(data)
        self._result(cmd.id, True, action=cmd.params["action"], data=data)

    async def _monitoring(self, cmd: Command) -> None:
        """Monitoring inter-stations (lot R5) : relayé au module « monlink », qui n'agit JAMAIS sur le poste et ne peut
        rien commander chez une autre station ; son refus revient tel quel. Jamais pour un visiteur."""
        if self.monitoring_call is None or self.listener:
            self._result(cmd.id, False, reason="monitoring_unavailable", detail="monitoring non disponible")
            return
        try:
            data = await self.monitoring_call({"action": cmd.params["action"], "args": cmd.params["args"],
                                               "client": self.client_id})
        except CommandRefused as exc:
            self._result(cmd.id, False, reason=exc.code, detail=str(exc))
            return
        except Exception:
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur=f"commande monitoring de {self.client_id}")
            self._result(cmd.id, False, reason="monitoring_error")
            return
        self._result(cmd.id, True, action=cmd.params["action"], data=data)

    async def _cattrace_diag(self, cmd_id, action: str, args: dict) -> dict | None:
        """Mode diagnostic du traceur CAT (couche B) : la passerelle n'écrit qu'une DEMANDE à durée bornée ; c'est le
        superviseur qui relance rigctld, en réception confirmée seulement (cattrace/diag.py). Rien vers le poste."""
        reader = getattr(self.cattrace, "layer_b", None)
        if reader is None:
            self._result(cmd_id, False, reason="cattrace_unavailable", detail="mode diagnostic indisponible")
            return None
        if action == "diag_start":
            req = await asyncio.to_thread(reader.request, args["minutes"], self.client_id)
            log.info("traceur CAT : mode diagnostic demandé par %s pour %d min", self.client_id, req["minutes"])
            return {"diag": {"requested": True, "until": req["until"], "minutes": req["minutes"]}}
        stopped = await asyncio.to_thread(reader.cancel)
        log.info("traceur CAT : fin du mode diagnostic demandée par %s", self.client_id)
        return {"diag": {"requested": False, "stopped": stopped}}

    def _sstv(self, cmd: Command) -> None:
        """Réception SSTV (docs/sstv-cahier-des-charges.md § 10) : mode SSTV de CET opérateur (images décodées
        poussées en `sstv_rx`), galerie de la station. Réception seule : rien vers le poste ni le PTT."""
        if self.sstv is None or self.listener:
            self._result(cmd.id, False, reason="sstv_unavailable", detail="SSTV indisponible sur cette station")
            return
        from ...sstv.clients import SstvError
        try:
            data = self.sstv.command(self.client_id, self.send, cmd.params["action"], cmd.params["args"],
                                     admin=cmd.params["action"].startswith("template") and self._cattrace_admin())   # gabarits (lot SS3)
        except SstvError as exc:
            self._result(cmd.id, False, reason=exc.reason, detail=exc.detail)
            return
        except Exception:
            emit_event(codes.ORT_3007, logger=log, trace=True, erreur=f"commande sstv de {self.client_id}")
            self._result(cmd.id, False, reason="sstv_unavailable")
            return
        tx = getattr(self, "sstv_tx", None)
        if tx is not None and cmd.params["action"] == "set":
            if not cmd.params["args"].get("on"):
                tx.forget(self.client_id)                # sortie du mode SSTV : autorisation du TOT perdue, image coupée
            elif tx.enabled:
                data["tx"] = tx.status(self.client_id)   # modes proposés, TOT réservé à autoriser (lot SS2a)
        self._result(cmd.id, True, **data)

    async def _sstv_tx_command(self, cmd) -> None:
        """Émission SSTV (docs/sstv-cahier-des-charges.md § 6, lot SS2a) : sstv_upload (image, n'émet rien),
        sstv_tot_ack (TOT réservé autorisé pour ce passage en mode SSTV), sstv_send (UNE image, prise d'émission
        normale), sstv_stop. Refused / DigitalRefused : refus habituels."""
        tx = self.sstv_tx
        if tx is None or not tx.enabled or self.listener:
            self._result(cmd.id, False, reason="sstv_tx_off", detail="émission SSTV non permise par la station")
            return
        if cmd.name == "sstv_upload":
            self._result(cmd.id, True, **tx.upload(self.client_id, cmd.params, self.send))
        elif cmd.name == "sstv_tot_ack":
            self._result(cmd.id, True, tx=tx.ack(self.client_id, self.send))
        elif cmd.name == "sstv_send":
            if self.cw is not None and getattr(self.cw, "owner", None):
                self._result(cmd.id, False, reason="sstv_busy", detail="CW armée")
                return
            if self.ft8_tx is not None and self.ft8_tx.armed:
                self._result(cmd.id, False, reason="sstv_busy", detail="FT8 armé")
                return
            try:
                status = await tx.send(self.client_id, cmd.params, self.send)
            except DigitalRefused as exc:
                self._result(cmd.id, False, reason=exc.reason, detail=str(exc), changed=exc.changed,
                             calibration=self.digital_cal.status() if self.digital_cal is not None else None)
                return
            self._result(cmd.id, True, tx=status)
        else:
            self._result(cmd.id, True, tx=await tx.stop(self.client_id))

    async def _cattrace(self, cmd: Command) -> None:
        """Traceur CAT (docs/trace-cat-cahier-des-charges.md, lot T2) : ADMINISTRATEURS ; LECTURE SEULE, n'agit
        jamais sur le poste (« freeze » ne fait que copier la capture dans un fichier). Fichiers lus hors de la boucle."""
        if not self._cattrace_admin():
            self._result(cmd.id, False, reason="cattrace_unavailable", detail="traceur CAT réservé aux administrateurs")
            return
        tracer, action, args = self.cattrace, cmd.params["action"], cmd.params["args"]
        try:
            if action == "info":
                data = tracer.summary()
            elif action == "view":
                data = {"entries": tracer.view(show=args["show"], collapse=args["collapse"], limit=args["limit"],
                                               since=args["since"], lang=self.lang), "summary": tracer.summary()}
            elif action == "freeze":
                data = {"started": tracer.freeze("manual")}
            elif action == "files":
                data = {"files": await asyncio.to_thread(tracer.files)}
            elif action in ("diag_start", "diag_stop"):     # mode diagnostic, couche B (lot T4)
                data = await self._cattrace_diag(cmd.id, action, args)
                if data is None:
                    return
            elif action == "panel":                           # façade reconstituée (lot T3)
                if args["name"] is None:
                    data = {"panel": tracer.panel_view()}
                else:
                    data = await asyncio.to_thread(tracer.file_panel, args["name"], args["upto"])
            else:
                data = await asyncio.to_thread(tracer.read_file, args["name"], args["offset"])
        except ValueError as exc:
            self._result(cmd.id, False, reason="cattrace_file", detail=str(exc))
            return
        except Exception:
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur=f"commande cattrace de {self.client_id}")
            self._result(cmd.id, False, reason="cattrace_error")
            return
        self._result(cmd.id, True, action=action, data=data)

    async def _journal(self, cmd: Command) -> None:
        """Journal de trafic (lot J1) : relayé au module « journal », qui n'agit JAMAIS sur le poste ; l'opérateur
        enregistré dans les QSO est fabriqué ICI (pseudo du compte), jamais choisi par le client. Jamais un visiteur."""
        if self.journal_call is None or self.listener:
            self._result(cmd.id, False, reason="journal_unavailable", detail="journal de trafic non disponible")
            return
        who = self.client_id
        if self.access is not None:
            try:
                who = self.access.pseudo(self.client_id) or self.client_id
            except Exception:
                who = self.client_id
        try:
            data = await self.journal_call({"action": cmd.params["action"], "args": cmd.params["args"],
                                            "client": self.client_id, "operator": str(who)[:32]})
        except CommandRefused as exc:
            self._result(cmd.id, False, reason=exc.code, detail=str(exc))
            return
        except Exception:
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur=f"commande journal de {self.client_id}")
            self._result(cmd.id, False, reason="journal_error")
            return
        self._result(cmd.id, True, action=cmd.params["action"], data=data)

    def _diffusion_args(self, action: str, args: dict) -> dict:
        """Arguments transmis au module : liste FERMÉE par action, fabriquée ici. Un client ne peut ni choisir la
        cause d'un arrêt (surcharge…), ni se faire passer pour un autre opérateur."""
        who = self.client_id
        if self.access is not None:
            try:
                who = self.access.pseudo(self.client_id) or self.client_id
            except Exception:
                who = self.client_id
        allowed = {"start": ("access", "hours", "voice", "meta", "pseudo", "indicatif", "message", "confirm",
                             "source", "analysis"),
                   "listener": ("user", "password", "generate")}.get(action, ())
        out = {k: args[k] for k in allowed if k in args}
        if action in ("start", "stop"):
            out["operator"] = str(who)[:32]
        return out

    async def _diffusion(self, cmd: Command) -> None:
        """Diffusion en direct (lot D2) : relayée au module « diffusion », qui n'agit JAMAIS sur le poste. Ses refus
        reviennent préfixés (« diffusion_busy »…) : codes du catalogue (ORT-6109). Jamais pour un visiteur."""
        if self.diffusion_call is None or self.listener:
            self._result(cmd.id, False, reason="diffusion_unavailable", detail="diffusion non disponible")
            return
        action = cmd.params["action"]
        args = cmd.params["args"]
        took = False
        if action == "start" and args.get("source", "trx") == "sdr":
            refused = await self._take_sdr_for_diffusion(args)
            if refused is not None:
                self._result(cmd.id, False, **refused)
                return
            took = True
        try:
            data = await self.diffusion_call({"action": action, "args": self._diffusion_args(action, args),
                                              "client": self.client_id})
        except CommandRefused as exc:
            if took:
                self.sdr_arbiter.release("lancement refusé")
            reason = exc.code if exc.code in ("module_absent", "timeout", "forbidden") else f"diffusion_{exc.code}"
            self._result(cmd.id, False, reason=reason, detail=str(exc))
            return
        except Exception:
            if took:
                self.sdr_arbiter.release("lancement en erreur")
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur=f"commande diffusion de {self.client_id}")
            self._result(cmd.id, False, reason="diffusion_error")
            return
        self._result(cmd.id, True, action=action, data=data)

    async def _take_sdr_for_diffusion(self, args: dict) -> dict | None:
        """Diffusion depuis le SDR (lot AN1) : prise EXCLUSIVE du SDR, puis réglage (« suivre le TRX » ou réglages
        libres, vérifiés par le module SDR). None si c'est fait, sinon les champs du refus. Le SDR ne touche jamais au
        poste : la fréquence du TRX est lue dans l'état de la passerelle."""
        from ..sdr_owner import SdrBusy, follow_settings
        if self.sdr_call is None or self.sdr_arbiter is None:
            return {"reason": "diffusion_sdr_absent", "detail": "pas de SDR sur cette station (module « sdr »)"}
        sdr = args.get("sdr", {"follow": True})
        if not isinstance(sdr, dict) or not isinstance(sdr.get("follow", True), bool):
            return {"reason": "diffusion_malformed", "detail": "sdr : {follow: true} ou des réglages du SDR"}
        settings = {k: v for k, v in sdr.items() if k != "follow"}
        follow = sdr.get("follow", not settings)   # des réglages sans « follow » : réception libre
        if follow and settings:
            return {"reason": "diffusion_malformed", "detail": "sdr : « follow » ou des réglages, pas les deux"}
        if follow:
            st = getattr(self.link, "state", None)
            freq, mode = getattr(st, "frequency_hz", None), getattr(st, "mode", None)
            if not isinstance(freq, int) or isinstance(freq, bool) or freq <= 0:
                return {"reason": "diffusion_sdr_no_freq", "detail": "fréquence du poste encore inconnue"}
            settings = follow_settings(freq, mode)
        try:
            self.sdr_arbiter.take(self.client_id, follow=follow)
        except SdrBusy as exc:
            return {"reason": "diffusion_sdr_busy", "detail": str(exc), "who": exc.who, "what": exc.what}
        if settings:
            try:
                await self.sdr_call({"action": "set", "args": settings, "client": self.client_id})
            except Exception as exc:               # réglage refusé par le module (hors limites) ou module absent
                self.sdr_arbiter.release("réglage refusé")
                code = getattr(exc, "code", "")
                return {"reason": "sdr_invalid" if code == "sdr_invalid" else "diffusion_sdr_absent",
                        "detail": str(exc)[:200]}
        return None

    async def _sdr(self, cmd: Command) -> None:
        """Module SDR : « watch » est traité ici (envoi des lignes à CE client) ; le reste est relayé au module, qui
        n'agit JAMAIS sur le poste ; son refus revient tel quel."""
        if self.sdr_call is None or self.listener:
            self._result(cmd.id, False, reason="sdr_unavailable", detail="SDR non disponible")
            return
        action, args = cmd.params["action"], cmd.params["args"]
        # capture de l'analyse (lot AN4a) : tout opérateur, SDR pris ou non (le module la refuse hors analyse)
        if self.sdr_arbiter is not None and action not in ("state", "capture"):
            # SDR pris par une diffusion (lot AN1) : aucun autre usage ; le propriétaire garde sa rubrique, et ne règle
            # le SDR lui-même qu'en réception « libre » (en « suivre le TRX », c'est la passerelle qui le règle)
            owner = self.sdr_arbiter.owner
            blocked = self.sdr_arbiter.blocks(self.client_id) and (args.get("on") is not False)
            if not blocked and owner is not None and action == "set" and owner.get("follow"):
                blocked = True
            if blocked:
                self._result(cmd.id, False, reason="sdr_busy", who=owner["who"], what=owner["purpose"],
                             detail=f"SDR utilisé par {owner['who']} : {owner['purpose']}")
                return
        if action == "calibrate":
            await self._sdr_calibrate(cmd, args)
            return
        if action == "listen":                   # écoute du SDR : seconde piste de CETTE connexion (passerelle)
            if not self.sdr_audio_offered:
                self._result(cmd.id, False, reason="sdr_audio_unavailable",
                             detail="son du SDR indisponible sur cette connexion (page à recharger ?)")
                return
            self.sdr_listen = args["on"]
            if self.on_sdr_listen is not None:
                self.on_sdr_listen()
            self._result(cmd.id, True, action="listen", on=self.sdr_listen)
            return
        if action == "watch":
            self.sdr_view = args["on"]
            self._result(cmd.id, True, action="watch", on=self.sdr_view)
            if self.sdr_view and self.on_sdr_view is not None:
                try:
                    self.on_sdr_view(self, True)          # état du SDR rejoué tout de suite
                except Exception:
                    emit_event(codes.ORT_6527, logger=log, trace=True, contexte="rejeu de l'état du SDR",
                               detail="voir la trace")
            return
        try:
            data = await self.sdr_call({"action": action, "args": args, "client": self.client_id})
        except CommandRefused as exc:
            self._result(cmd.id, False, reason=exc.code, detail=str(exc))
            return
        except Exception:
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur=f"commande sdr de {self.client_id}")
            self._result(cmd.id, False, reason="sdr_error")
            return
        self._result(cmd.id, True, action=action, data=data)

    async def _sdr_calibrate(self, cmd: Command, args: dict) -> None:
        """Étalonnage du SDR depuis la page (lot AN2b, opérateurs) : la passerelle PREND le SDR pour ce client (motif
        « etalonnage », bail de 10 min prolongé à chaque épreuve), relaie l'épreuve au module, et le rend sur « end »,
        à la fermeture de la connexion ou au bail échu. Le module n'agit jamais sur le poste ; l'émission de référence
        est faite par l'opérateur, par une prise normale."""
        from ..sdr_owner import PURPOSE_CALIB, SdrBusy
        arb = self.sdr_arbiter
        if arb is None:
            self._result(cmd.id, False, reason="sdr_unavailable", detail="SDR non disponible")
            return
        test = args.get("test")
        if test == "end":
            done = arb.owned_by(self.client_id) and arb.owner["purpose"] == PURPOSE_CALIB and arb.release("fin de l'étalonnage")
            self._result(cmd.id, True, action="calibrate", data={"released": bool(done)})
            return
        if arb.owned_by(self.client_id) and arb.owner["purpose"] != PURPOSE_CALIB:
            self._result(cmd.id, False, reason="sdr_busy", who=arb.owner["who"], what=arb.owner["purpose"],
                         detail="SDR pris par votre diffusion : l'arrêter d'abord")
            return
        # l'épreuve suppose la porteuse de l'opérateur (ou son absence) : lue sur l'état du PTT, jamais commandée ici
        needs_tx = test in ("levels", "delays", "frequency")
        tx_before = self._station_transmitting()
        if needs_tx and not tx_before:
            self._result(cmd.id, False, reason="sdr_calib_no_tx",
                         detail="émettez d'abord la porteuse (prise normale, charge fictive), puis lancez la mesure")
            return
        if test == "noise" and tx_before:
            self._result(cmd.id, False, reason="sdr_calib_tx", detail="relâchez l'émission : cette mesure se fait sans porteuse")
            return
        if test not in ("get", "save") and not arb.owned_by(self.client_id):
            try:
                arb.take(self.client_id, PURPOSE_CALIB, follow=False, lease_s=600.0)
            except SdrBusy as exc:
                self._result(cmd.id, False, reason="sdr_busy", who=exc.who, what=exc.what, detail=str(exc))
                return
        arb.touch(self.client_id)
        allowed = ("test", "carrier_hz", "steps", "montage", "power_w")
        try:
            data = await self.sdr_call({"action": "calibrate", "args": {k: args[k] for k in allowed if k in args},
                                        "client": self.client_id})
        except CommandRefused as exc:
            self._result(cmd.id, False, reason=exc.code, detail=str(exc))
            return
        except Exception:
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur=f"étalonnage du SDR de {self.client_id}")
            self._result(cmd.id, False, reason="sdr_error")
            return
        if needs_tx and isinstance(data, dict) and not self._station_transmitting():
            data = {**data, "tx_dropped": True}     # émission finie pendant la mesure : résultats douteux
        self._result(cmd.id, True, action="calibrate", data=data)

    def _station_transmitting(self) -> bool:
        snap = self.ctrl.snapshot()
        return getattr(snap, "state", "RX") != "RX" or bool(getattr(snap, "local_tx", False))

    def _friends_bands(self, view) -> None:
        """Vue des amis : `tx_ok` sur chaque fréquence partagée, d'après les [[bands]] de CETTE station (le module ne
        les connaît pas) ; seulement si la station impose ses bandes. Une indication : l'émission reste jugée à l'instant."""
        safety = getattr(self.ctrl.config, "safety", None)
        if not isinstance(view, dict) or not getattr(safety, "enforce_bands", False):
            return
        for group in view.get("groups") or []:
            for member in (group.get("members") or []) if isinstance(group, dict) else []:
                f = member.get("f") if isinstance(member, dict) else None
                if isinstance(f, int) and not isinstance(f, bool):
                    member["tx_ok"] = bool(self.ctrl.config.tx_allowed(f))

    def _result(self, ident, ok: bool, **extra) -> None:
        reason = extra.get("reason")
        if not ok and self.lang != "fr" and isinstance(reason, str):
            text = client_text(self.lang, "refus." + reason)          # refus connu : texte dans la langue du client
            if text is not None:
                extra["detail"] = text
        self.send({"type": "result", "id": ident, "ok": ok, **extra})

    def _rate_limited(self) -> bool:
        now = self.clock()
        self._times.append(now)
        while self._times and now - self._times[0] > 1.0:
            self._times.popleft()
        return len(self._times) > self.max_msgs_per_s

    async def on_message(self, raw: str | bytes) -> None:
        if self.closed:
            return
        if self._rate_limited():
            self.send({"type": "error", "code": "rate_limited"})
            return
        if self.listener and len(raw) > MAX_MESSAGE_BYTES:
            self._forbid("(message trop long)", None)            # rapport, mise en page : jamais d'un visiteur
            return
        try:
            cmd = parse_command(raw)
        except ProtocolError as exc:
            self.send({"type": "error", "code": exc.code, "detail": exc.detail})
            return
        if self.listener and cmd.name not in LISTENER_COMMANDS:   # LISTE BLANCHE : tout le reste est refusé
            if cmd.name != "heartbeat":                          # battement : ignoré sans réponse, comme pour un non-propriétaire
                self._forbid(cmd.name, cmd.id)
            return
        if self.swr is not None and self.swr.busy and (
                cmd.name in SWR_BLOCKED or (cmd.name == "toggle" and self.ctrl.snapshot().state == "RX")):
            self._result(cmd.id, False, reason="swr_busy", detail="mesure de TOS en cours : STOP pour l'arrêter")
            return
        if not self.listener and self.scan is not None and self.scan.busy:
            if cmd.name == "toggle" and self.ctrl.snapshot().state == "RX":
                await self.scan.stop("ptt", by=self.client_id)   # PTT : scan arrêté, AUCUNE émission sur cet appui
                self._result(cmd.id, False, reason="scan_stopped", detail="scan arrêté : appuyez de nouveau pour émettre")
                return
            if cmd.name in SCAN_STOPPERS:
                await self.scan.stop("stop" if cmd.name == "stop" else "qsy", by=self.client_id)
        if cmd.name.startswith("scan_"):
            await self._scan_command(cmd)                        # opérateur seulement (liste blanche des visiteurs)
            return
        if cmd.name.startswith("net_"):
            self._net_command(cmd)                               # sonde réseau : n'agit JAMAIS sur le poste
            return
        if cmd.name == "set_lang":
            # Langue des textes envoyés à CE client désormais (lot T5 bis) ; textes fabriqués à l'envoi : rien à refaire
            self.lang = clean_lang(cmd.params["lang"])
            self._result(cmd.id, True, lang=self.lang)
            return
        if (not self.listener and self.on_operator_activity is not None and cmd.name not in PASSIVE_COMMANDS
                and not (cmd.name == "friends" and cmd.params.get("action") in ("view", "stats"))
                and not (cmd.name == "monitoring" and cmd.params.get("action") in ("view", "received", "report_part"))
                and not (cmd.name == "sdr" and cmd.params.get("action") in ("watch", "state", "listen"))
                and not (cmd.name == "sstv" and cmd.params.get("action") in ("set", "gallery", "image"))
                and not (cmd.name == "diffusion" and cmd.params.get("action") in ("status", "reveal"))
                and not (cmd.name == "journal" and cmd.params.get("action") in ("info", "list", "get", "history",
                                                                                "export", "suggest", "lookup"))):
            try:
                self.on_operator_activity()                      # statut « En RX » de la présence de groupe
            except Exception:
                emit_event(codes.ORT_6527, logger=log, trace=True, contexte="activité de l'opérateur vers les modules",
                           detail="voir la trace")
        if cmd.name == "friends":
            await self._friends(cmd)                             # opérateur seulement (liste blanche des visiteurs)
            return
        if cmd.name == "monitoring":
            await self._monitoring(cmd)                          # opérateur seulement (liste blanche des visiteurs)
            return
        if cmd.name == "diffusion":
            await self._diffusion(cmd)                           # opérateur seulement (liste blanche des visiteurs)
            return
        if cmd.name == "journal":
            await self._journal(cmd)                             # opérateur seulement (liste blanche des visiteurs)
            return
        if cmd.name == "express":
            await self._express(cmd)                             # opérateur seulement (liste blanche des visiteurs)
            return
        if cmd.name == "cattrace":
            await self._cattrace(cmd)                            # administrateurs seulement, lecture seule
            return
        if cmd.name == "sdr":
            await self._sdr(cmd)                                 # opérateur seulement (liste blanche des visiteurs)
            return
        if cmd.name == "sstv":
            self._sstv(cmd)                                      # opérateur seulement ; réception seule (lot SS1b)
            return
        if self.tx_note is not None and cmd.name in TX_ORIGIN_COMMANDS:
            try:                                                 # statistiques : d'où vient la prise, rien d'autre
                self.tx_note(cmd.params.get("origin"))
            except Exception:                                    # noqa: BLE001 : jamais de gêne pour l'émission
                emit_event(codes.ORT_1022, logger=log, trace=True, fichier="tx-counter.json", erreur="voir la trace")
        try:
            if cmd.name == "heartbeat":
                self.ctrl.heartbeat(self.client_id)             # silencieux : 2 par seconde en émission
                if self.ft8_tx is not None:
                    self.ft8_tx.heartbeat(self.client_id)       # FT8 armé : battements suivis aussi entre les émissions
            elif cmd.name == "get_state":
                self._result(cmd.id, True, state=self._state())
            elif cmd.name == "toggle" and self.cw is not None and self.cw.owner == self.client_id:
                await self.cw.disarm(self.client_id)             # CW armée par ce client : relâcher = désarmer
                self._result(cmd.id, True, ptt=self.ctrl.snapshot().to_dict())
            elif cmd.name == "cw_arm":
                if self.cw is None or not self.cw.enabled:
                    self._result(cmd.id, False, reason="cw_unavailable")
                elif self.ft8 is not None and self.ft8.on:
                    self._result(cmd.id, False, reason="ft8_busy", detail="mode FT8 en service : le quitter d'abord")
                else:                                            # prise d'émission NORMALE ; Refused : refus comme toggle
                    info = await self.cw.arm(self.client_id, cmd.params, self.send)
                    emit_event(codes.ORT_4019, logger=log, compte=self.client_id,
                               action=f"CW armée, porteuse {info['carrier_hz'] / 1e6:.4f} MHz")
                    self._result(cmd.id, True, cw=info, ptt=self.ctrl.snapshot().to_dict())
            elif cmd.name == "cw_disarm":
                if self.cw is not None:
                    await self.cw.disarm(self.client_id)
                self._result(cmd.id, True, ptt=self.ctrl.snapshot().to_dict())
            elif cmd.name == "toggle":
                snapshot = await self.ctrl.toggle(self.client_id)
                self._result(cmd.id, True, ptt=snapshot.to_dict())
                if self._express_on and snapshot.state == "TX" and snapshot.owner == self.client_id:
                    await self._express_note("first_tx")
            elif cmd.name == "stop":
                own_tx = self._express_on and self._own_tx()
                await self.ctrl.force_rx("stop", by=self.client_id)
                self._result(cmd.id, True, ptt=self.ctrl.snapshot().to_dict())
                if own_tx:
                    await self._express_note("stop")        # défi : STOP pendant SA propre émission
            elif cmd.name == "local_release":                    # ne commande rien au poste : lève seulement l'attente
                self._result(cmd.id, True, ptt=self.ctrl.release_local(self.client_id).to_dict())
            elif cmd.name == "bug_report":                       # aucun effet sur le poste : un fichier texte sur la station
                if self.reports is None:
                    self._result(cmd.id, False, reason="reports_unavailable")
                else:
                    try:
                        name = self.reports.save(self.client_id, cmd.params["text"])   # compte de la SESSION
                    except ReportRefused as exc:
                        self._result(cmd.id, False, reason=exc.reason)
                    else:
                        log.info("rapport de problème reçu de %s : %s", self.client_id, name)
                        self._result(cmd.id, True, name=name)
            elif cmd.name == "set_frequency":
                await self.ctrl.set_frequency(cmd.params["hz"])
                self._result(cmd.id, True)
            elif cmd.name == "set_mode":
                await self.ctrl.set_mode(cmd.params["mode"], cmd.params["passband"])
                self._result(cmd.id, True)
            elif cmd.name == "set_squelch":
                await self.link.set_squelch(cmd.params["value"])                # réception seulement : aucun effet sur l'émission
                self._result(cmd.id, True)
            elif cmd.name == "set_function":
                await self.ctrl.set_function(cmd.params["name"], cmd.params["on"])     # refusé pendant l'émission
                self._result(cmd.id, True)
            elif cmd.name == "set_level":
                await self.ctrl.set_level(cmd.params["name"], cmd.params["value"])
                self._result(cmd.id, True)
            elif cmd.name == "set_offset":
                await self.ctrl.set_offset(cmd.params["name"], cmd.params["hz"])          # refusé pendant l'émission
                self._result(cmd.id, True)
            elif cmd.name == "spectrum_set":
                if self.spectrum is None:
                    self._result(cmd.id, False, reason="spectrum_unavailable")
                else:                                    # aucun effet sur l'émission ; refusé hors réception par le service
                    ok, reason = await self.spectrum.set_setting(cmd.params["name"], cmd.params["value"])
                    extra = {} if ok else {"reason": reason}
                    self._result(cmd.id, ok, settings=self.spectrum.snapshot().get("settings", {}), **extra)
            elif cmd.name == "beeps_set":
                if self.beeps is None:
                    self._result(cmd.id, False, reason="beeps_unavailable")
                else:                                    # n'agit sur le poste qu'à la PROCHAINE fin d'émission
                    try:
                        config = self.beeps.update(cmd.params)
                    except OSError as exc:
                        emit_event(codes.ORT_1008, logger=log, fonction="Bips de fin", erreur=str(exc), effet="refusé")
                        self._result(cmd.id, False, reason="beeps_storage_error")
                    else:
                        log.info("bips réglés par %s : %s", self.client_id, cmd.params)
                        self._result(cmd.id, True, settings=config.to_dict())
            elif cmd.name == "selcall_send":
                await self._selcall_send(cmd)
            elif cmd.name == "selcall_calibrate":
                await self._selcall_calibrate(cmd)
            elif cmd.name == "digital_calibrate":
                await self._digital_calibrate(cmd)
            elif cmd.name == "digital_check":
                await self._digital_check(cmd)
            elif cmd.name == "digital_mod_level_set":
                await self._digital_mod_level_set(cmd)
            elif cmd.name.startswith("selcall_"):
                self._selcall_command(cmd)
            elif cmd.name == "spectrum_watch":
                if self.spectrum is None or self.spectrum_watch is None:
                    self._result(cmd.id, False, reason="spectrum_unavailable")
                else:                                    # n'agit que sur l'envoi des balayages à CE client
                    self.spectrum_watch(cmd.params["on"])
                    self.hf_view = cmd.params["on"]      # spots du cluster : envoyés seulement vue HF ouverte
                    self._result(cmd.id, True, on=cmd.params["on"])
                    if self.on_hf_view is not None:
                        try:
                            self.on_hf_view(self, self.hf_view)
                        except Exception:                # un module ne doit jamais gêner la session
                            emit_event(codes.ORT_6527, logger=log, trace=True, contexte="rejeu des messages des modules",
                                       detail="voir la trace")
            elif cmd.name == "listener_kick":            # opérateur seulement (liste blanche : jamais d'un visiteur)
                ok = self.kick_listener is not None and self.kick_listener(cmd.params["account"])
                if ok:
                    emit_event(codes.ORT_4305, logger=log, visiteur=cmd.params["account"], par=f"l'opérateur {self.client_id}")
                self._result(cmd.id, ok, **({} if ok else {"reason": "unknown_listener"}))
            elif cmd.name == "listeners_open":          # opérateur : commutateur « Écoute des visiteurs »
                if self.access is None:
                    self._result(cmd.id, False, reason="listeners_unavailable")
                elif cmd.params["on"] and self.access.settings.max_listeners <= 0:
                    self._result(cmd.id, False, reason="listeners_off",
                                 detail="écoute des visiteurs fermée sur la station ([access] max_listeners, openRemoteTRX Console menu 4.2)")
                else:
                    self.access.switch.set(cmd.params["on"])
                    emit_event(codes.ORT_4019, logger=log, compte=self.client_id,
                               action="écoute des visiteurs " + ("OUVERTE" if cmd.params["on"] else "fermée"))
                    self._result(cmd.id, True, open=self.access.switch.open)
            elif cmd.name == "host_info":                # opérateur seulement (liste blanche) ; n'agit sur rien
                global _hamlib_version
                if _hamlib_version is None:              # `rigctld --version` : une fois, hors de la boucle (3 s au plus)
                    _hamlib_version = await asyncio.to_thread(hamlib_version, self.ctrl.config.tools.hamlib_dir)
                sections = host_details(shared_monitor(), self.ctrl.config, self.capabilities, _hamlib_version,
                                        self.link.state.levels)
                online = online_section(self.ctrl.config.supervisor.state_dir, self.lang)   # étape 351
                self._result(cmd.id, True, sections=sections + ([online] if online else []))
            elif cmd.name.startswith("swr_"):
                await self._swr_command(cmd)
            elif cmd.name.startswith("breizh_"):
                self._breizh_command(cmd)
            elif cmd.name == "freedv_set":
                if cmd.params["on"] and self.ft8 is not None and self.ft8.on:
                    self._result(cmd.id, False, reason="ft8_busy", detail="mode FT8 en service : le quitter d'abord")
                else:
                    await self._freedv_set(cmd)
            elif cmd.name == "ft8_set":
                await self._ft8_set(cmd)
            elif cmd.name.startswith("ft8_"):
                await self._ft8_tx_command(cmd)
            elif cmd.name.startswith("sstv_"):           # émission SSTV (lot SS2a) : opérateurs en mode SSTV
                await self._sstv_tx_command(cmd)
            elif cmd.name in ("power_on", "power_off"):
                await self._power_command(cmd)
            elif cmd.name == "wol_wake":                 # opérateur seulement (liste blanche) ; n'agit pas sur le poste
                await self._wol_wake(cmd)
            elif cmd.name == "rig_settings_apply":       # opérateur seulement (liste blanche) ; valeurs choisies par la station
                if self.rig_settings is None or self.listener:
                    self._result(cmd.id, False, reason="rig_settings_unavailable")
                else:
                    result = await self.rig_settings.apply(cmd.params["ids"], self.client_id)   # Refused : refus habituel
                    emit_event(codes.ORT_4019, logger=log, compte=self.client_id, action="réglages du poste pour le distant")
                    self._result(cmd.id, True, **result)
            elif cmd.name == "sqlvox_sample":            # opérateur seulement (liste blanche) ; réception seule
                await self._sqlvox_sample(cmd)
            elif cmd.name == "wol_probe":
                if self.wol is None or self.listener:
                    self._result(cmd.id, False, reason="wol_unavailable")
                else:
                    self._result(cmd.id, True, states=await self.wol.probe())
            elif cmd.name == "host_shutdown":            # administrateurs (vérifié par HostShutdown) ; ne fait que couper
                if self.host_shutdown is None or self.listener:
                    self._result(cmd.id, False, reason="host_not_admin")
                else:
                    result = await self.host_shutdown.request(self.client_id)      # Refused : refus habituel
                    emit_event(codes.ORT_4019, logger=log, compte=self.client_id,
                               action=f"arrêt du PC de la station demandé (TRX : {result['rig']})")
                    self._result(cmd.id, True, **result)
            elif cmd.name.startswith("voice_profile"):     # opérateur seulement ; un fichier sur la station, rien vers le poste
                if self.voices is None:
                    self._result(cmd.id, False, reason="voice_profiles_unavailable")
                else:
                    try:
                        if cmd.name == "voice_profile_save":
                            profiles = self.voices.save(self.client_id, cmd.params["name"], cmd.params["settings"])
                        elif cmd.name == "voice_profile_delete":
                            profiles = self.voices.delete(self.client_id, cmd.params["name"])
                        else:
                            profiles = self.voices.list(self.client_id)
                    except VoiceProfileError as exc:
                        emit_event(codes.ORT_1008, logger=log, fonction="Profils de voix", erreur=str(exc), effet="refusé")
                        self._result(cmd.id, False, reason="voice_profiles_storage_error")
                    except ValueError as exc:
                        self._result(cmd.id, False, reason="voice_profile_refused", detail=str(exc))
                    else:
                        self._result(cmd.id, True, profiles=profiles)
            elif cmd.name == "listeners_reopen":
                guard = getattr(self.access, "guard", None)
                refusal = guard.reopen() if guard is not None else ""
                if not refusal:
                    emit_event(codes.ORT_4019, logger=log, compte=self.client_id, action="écoute des visiteurs rouverte")
                self._result(cmd.id, not refusal, **({"reason": "still_overloaded", "detail": refusal} if refusal else {}))
            elif cmd.name.startswith("memory_"):
                await self._memory_command(cmd)
            elif cmd.name.startswith("layout_"):
                self._layout_command(cmd)
        except Refused as exc:
            self._result(cmd.id, False, reason=exc.reason, detail=str(exc))
            if cmd.name == "toggle" and exc.reason == "out_of_band":
                await self._express_note("band")            # défi : émission refusée hors des bandes
        except ValueError as exc:
            self._result(cmd.id, False, reason="invalid", detail=str(exc))
        except RigError as exc:
            self._result(cmd.id, False, reason="rig_error", detail=str(exc))
        except CatConnectionError as exc:
            self._result(cmd.id, False, reason="cat_down", detail=str(exc))
