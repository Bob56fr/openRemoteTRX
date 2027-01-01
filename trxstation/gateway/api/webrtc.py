# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Transport WebRTC (aiortc) : fine couche au-dessus de la logique testée (session, porte, hub).

Une connexion par client :
  * piste audio sortante  : le son reçu du poste (RxHub -> RxTrack) ;
  * piste audio entrante  : le micro du client -> porte d'émission (jetée hors TX ou hors propriétaire) ;
  * canal de données « control » : commandes JSON <-> ControlSession ;
  * canal de données « spectrum » (ouvert par le client, non ordonné, sans renvoi) : balayages du spectre HF
    en binaire (spectrum/frame.py), du serveur vers le client seulement ; ce qui arrive dessus est ignoré.
    Rien n'y part tant que le client n'affiche pas la vue HF (commande `spectrum_watch`).
Le jeton est vérifié AVANT la création de la connexion (server.py). Un client qui se reconnecte
remplace l'ancienne connexion (ce qui coupe l'émission s'il l'avait).
Visiteur (rôle listener, access.py) : admis selon les quotas et la présence d'un opérateur ; son micro éventuel est
consommé et jeté (jamais vers la porte d'émission) ; son reçu est remplacé par du silence hors [[bands]].

Nécessite : pip install -e ".[audio]"   (aiortc, aiohttp, sounddevice).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from fractions import Fraction

import av
from aiortc import MediaStreamTrack, RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription
from aiortc.mediastreams import MediaStreamError

from ...spectrum.frame import SpectrumFanout
from ..audio.listeners import ListenerMix, TxTap
from ..audio.pcm import FRAME_SAMPLES, SAMPLE_RATE, FrameAssembler
from .access import LISTENER, OPERATOR
from .session import ControlSession
from ...errors import codes
from ...errors.emit import by_machine, emit_event

log = logging.getLogger(__name__)
CONTROL_LABEL = "control"
SPECTRUM_LABEL = "spectrum"
CW_LABEL = "cw"                                  # fronts de la clé CW (étape 413), client -> station seulement


class PeerLimitError(Exception):
    pass


def pcm_to_frame(pcm: bytes) -> av.AudioFrame:
    frame = av.AudioFrame(format="s16", layout="mono", samples=FRAME_SAMPLES)
    plane = frame.planes[0]
    plane.update(pcm.ljust(plane.buffer_size, b"\x00"))        # le tampon peut être plus grand que nécessaire
    frame.sample_rate = SAMPLE_RATE
    return frame


def frame_to_pcm(frame: av.AudioFrame) -> bytes:
    return bytes(frame.planes[0])[: frame.samples * 2]          # mono s16 : 2 octets par échantillon


def as_list(result) -> list:
    """AudioResampler.resample renvoie une liste (PyAV récent) ou une trame / None (ancien)."""
    if result is None:
        return []
    return list(result) if isinstance(result, (list, tuple)) else [result]


class RxTrack(MediaStreamTrack):
    """Son reçu du poste, vers UN client. `mix` (visiteur, audio/listeners.py) : voix de l'opérateur pendant ses
    émissions, silence hors bandes ; même cadence (horloge : le son du poste)."""

    kind = "audio"

    def __init__(self, hub, mix=None):
        super().__init__()
        self._hub, self._queue, self._pts = hub, hub.subscribe(), 0
        self._mix = mix

    async def recv(self):
        if self.readyState != "live":
            raise MediaStreamError
        pcm = await self._queue.get()
        if self._mix is not None:
            pcm = self._mix.next(pcm)
        frame = pcm_to_frame(pcm)
        frame.pts, frame.time_base = self._pts, Fraction(1, SAMPLE_RATE)
        self._pts += FRAME_SAMPLES
        return frame

    def stop(self) -> None:
        self._hub.unsubscribe(self._queue)
        if self._mix is not None:
            self._mix.close()
        super().stop()


class SdrTrack(MediaStreamTrack):
    """Son du module SDR vers UN opérateur (seconde piste audio, lot S1b). Cadencée par sa propre horloge (20 ms) :
    silence quand il n'écoute pas, pendant toute émission (fondu, gateway/audio/sdr_audio.py) ou en cas de manque."""

    kind = "audio"

    def __init__(self, audio, listening):
        super().__init__()
        self._audio, self._listening = audio, listening      # listening : () -> bool (la session de ce client)
        self._sub = audio.subscribe()
        self._pts, self._t0 = 0, None

    async def recv(self):
        if self.readyState != "live":
            raise MediaStreamError
        loop = asyncio.get_running_loop()
        if self._t0 is None:
            self._t0 = loop.time()
        due = self._t0 + self._pts / SAMPLE_RATE
        wait = due - loop.time()
        if wait > 0:
            await asyncio.sleep(wait)
        elif wait < -0.2:
            self._t0 += -wait                                 # boucle en retard : on ne rattrape pas en rafale
        pcm = self._audio.next_block(self._sub, bool(self._listening()))
        frame = pcm_to_frame(pcm)
        frame.pts, frame.time_base = self._pts, Fraction(1, SAMPLE_RATE)
        self._pts += FRAME_SAMPLES
        return frame

    def stop(self) -> None:
        self._audio.unsubscribe(self._sub)
        super().stop()


async def receive_tx_audio(track, client_id: str, gate) -> None:
    """Micro d'un client -> porte d'émission (ou route de Breizh devant elle : même `push`). Consomme toujours la piste
    (sinon elle s'engorge)."""
    resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
    assembler = FrameAssembler()
    try:
        while True:
            frame = await track.recv()
            for out in as_list(resampler.resample(frame)):
                for chunk in assembler.feed(frame_to_pcm(out)):
                    gate.push(client_id, chunk)
    except MediaStreamError:
        pass


async def drain_audio(track) -> None:
    """Micro d'un visiteur : lu (sinon la piste s'engorge) et jeté, JAMAIS vers la porte d'émission."""
    try:
        while True:
            await track.recv()
    except MediaStreamError:
        pass


DEFAULT_STUN = "stun:stun.l.google.com:19302"      # serveur d'aiortc quand station.toml n'en donne pas


def ice_configuration(urls: list[str] | None, turn: dict | None = None) -> list:
    """Serveurs ICE de la station pour UN client. `turn` (accès par Internet, lot R1b) : identifiants du relais
    d'accès, ajoutés SEULEMENT pour un client arrivé par le tunnel (la collecte d'un relais TURN allonge l'offre).
    aiortc n'utilise que le premier STUN et le premier TURN : STUN d'abord, puis le TURN en UDP."""
    servers = [RTCIceServer(urls=url) for url in (urls if urls is not None else [DEFAULT_STUN])]
    if turn:
        from ...remoteaccess.protocol import stun_from_turn
        if not any(str(s.urls).startswith("stun:") for s in servers):
            stun = stun_from_turn(turn["urls"])
            if stun:
                servers.insert(0, RTCIceServer(urls=stun))
        udp = next((u for u in turn["urls"] if u.startswith("turn:") and u.endswith("transport=udp")),
                   turn["urls"][0])
        servers.append(RTCIceServer(urls=udp, username=turn["username"], credential=turn["credential"]))
    return servers


@dataclass
class _Peer:
    client_id: str
    pc: RTCPeerConnection
    role: str = OPERATOR
    session: ControlSession | None = None
    rx_track: RxTrack | None = None
    sdr_track: SdrTrack | None = None
    tx_task: asyncio.Task | None = None
    spectrum_channel: object | None = None
    closed: bool = False
    lang: str = "fr"


class PeerManager:
    def __init__(self, ctrl, link, pipeline, capabilities, *, max_peers: int = 4, peer_timeout_s: float = 20.0,
                 ice_servers: list[str] | None = None, memories=None, layouts=None, spectrum=None, reports=None,
                 access=None, muted=None, alert=None, voices=None, swr=None, netprobe=None, cw=None):
        self.reports = reports                  # ReportStore : rapports de problème envoyés par la page
        self.access = access                    # AccessControl : rôles, quotas, présence ; None = tout client est opérateur
        self.listener_muted = muted             # () -> bool : silence pour les visiteurs (réception hors bandes)
        self.alert = alert                      # (code du catalogue, détail) -> None : alerte ntfy (Notifier.alert)
        self.ctrl, self.link, self.pipeline, self.capabilities = ctrl, link, pipeline, capabilities
        self.spectrum = spectrum                # SpectrumService : son état est joint aux messages « state »
        self.fanout = SpectrumFanout(spectrum.cfg.max_fps if spectrum is not None else 10, time.monotonic)
        if spectrum is not None:
            spectrum.add_listener(self.fanout.publish)
        self.memories = memories
        self.layouts = layouts
        self.voices = voices                    # VoiceProfileStore : profils d'égaliseur de chaque opérateur
        self.swr = swr                          # SwrRunner : mesure de TOS (une seule à la fois, toutes sessions confondues)
        self.cw = cw                            # CwKeyer (gateway/cw.py, étape 413) ou None : [cw] enabled = false
        self.netprobe = netprobe                # NetProbeHub : sonde de qualité réseau ([netprobe] enabled), sinon None
        self.ice_servers = ice_servers          # None : défaut d'aiortc ; [] : aucun (réseau local / VPN) ; sinon la liste
        self.max_peers, self.peer_timeout_s = max_peers, peer_timeout_s
        self.on_hf_view = None                  # (session, ouverte) -> None ; posé par gateway/main (ModuleBridge.replay)
        self.friends_call = None                # présence de groupe : (données) -> résultat du module (ModuleBridge.call)
        self.sdr_call = None                    # module SDR : (données) -> résultat du module (ModuleBridge.call)
        self.monitoring_call = None             # monitoring inter-stations : (données) -> résultat du module monlink
        self.diffusion_call = None              # diffusion en direct : (données) -> résultat du module diffusion
        self.tx_counter = None                  # TxCounter (stats/counter.py, ST1) ou None : statistiques d'usage
        self.journal_call = None                # journal de trafic : (données) -> résultat du module journal
        self.cattrace = None                    # CatTracer (traceur CAT, lecture seule) : servi aux administrateurs
        self.sstv = None                        # SstvClients (sstv/clients.py, réception SSTV) : opérateurs seulement
        self.sstv_tx = None                     # SstvTransmitter (gateway/sstv_tx.py) : émission SSTV (lot SS2a)
        self.diffusion_status = None            # () -> état résumé de la diffusion (state.diffusion), ou None
        self.sdr_audio = None                   # SdrAudio : son du module SDR (seconde piste des opérateurs), ou None
        self.visitor_sdr = None                 # VisitorSdr : son du SDR mêlé pour les visiteurs (lot S1b-3), ou None
        self.sdr_arbiter = None                 # SdrArbiter : qui utilise le SDR, prise d'une diffusion (lot AN1)
        self.on_sdr_view = None                 # (session, ouverte) -> None : état du SDR rejoué (ModuleBridge.on_sdr_view)
        self.on_operator_activity = None        # () -> None : ModuleBridge.operator_activity
        self.power = None                       # PowerControl (gateway/power.py) : allumage / extinction, opérateurs seulement
        self.rig_tot = None                     # RigTotStore (rigsettings/tot.py) : TOT du poste lu à la connexion, opérateurs seulement
        self.host_shutdown = None               # HostShutdown (gateway/host_shutdown.py, étape 429) : arrêt du PC, administrateurs
        self.rig_settings = None                # RigSettingsManager (gateway/rig_settings.py) : réglages de menu du poste, opérateurs
        self.scan = None                        # ScanRunner (trxstation/scan/runner.py) : scan de fréquences, état vu par tous
        self.sqlvox_bench = None                # BenchStore (sqlvox/bench.py, étape 497) : banc du SQLvox, opérateurs
        self.service_notice = None              # () -> str : message du service d'accès par Internet (étape 669)
        self.wol = None                         # WolList (gateway/wol_list.py, étape 428) : équipements à réveiller, opérateurs
        self.peers: dict[str, _Peer] = {}
        self._tasks: set[asyncio.Task] = set()

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def handle_offer(self, client_id: str, sdp: str, sdp_type: str, source: str = "", device: str = "",
                           agent: str = "", lang: str = "fr", browser: str = "autre", turn: dict | None = None) -> dict:
        """AccessRefused (access.py) : compte désactivé, quota atteint, opérateur absent..."""
        await self.close_peer(client_id)                        # reconnexion : l'ancienne connexion est remplacée
        if self.access is not None:
            role = self.access.admit(client_id, source, agent).role    # SANS attente jusqu'à l'enregistrement : pas de course
        elif len(self.peers) >= self.max_peers:
            raise PeerLimitError(f"{self.max_peers} connexions simultanées au maximum")
        else:
            role = OPERATOR
        configuration = None if self.ice_servers is None and not turn else RTCConfiguration(
            iceServers=ice_configuration(self.ice_servers, turn))
        try:
            pc = RTCPeerConnection(configuration)
        except Exception:
            if self.access is not None:
                self.access.closed(client_id)                   # admis mais jamais créé : la place est rendue
            raise
        peer = _Peer(client_id, pc, role)
        peer.lang = lang                                        # langue des textes de ce client (lot T1)
        self.peers[client_id] = peer

        @pc.on("datachannel")
        def on_datachannel(channel) -> None:
            if channel.label == SPECTRUM_LABEL:
                self._attach_spectrum(client_id, peer, channel)
                return
            if channel.label == CW_LABEL:
                if self.cw is not None and role != LISTENER:        # jamais d'un visiteur : rien n'y est lu
                    keyer = self.cw
                    channel.on("message", lambda message: keyer.receive(client_id, message))
                return
            if channel.label != CONTROL_LABEL or peer.session is not None:
                return                                          # un seul canal de contrôle par client

            def send(message: dict) -> None:
                if channel.readyState == "open":
                    channel.send(json.dumps(message, separators=(",", ":")))

            session = ControlSession(client_id, self.ctrl, self.link, self.pipeline, self.capabilities, send,
                                     memories=self.memories, layouts=self.layouts, spectrum=self.spectrum,
                                     spectrum_watch=lambda on: self._watch_spectrum(client_id, peer, on),
                                     reports=self.reports, role=role, access=self.access, alert=self.alert,
                                     kick_listener=self._kick_listener, voices=self.voices, swr=self.swr,
                                     netprobe=self.netprobe, device=device, agent=agent, source=source, lang=peer.lang,
                                     cw=self.cw,
                                     disconnect=lambda reason: self._spawn(self.kick(client_id, reason, peer)))
            session.on_hf_view = self.on_hf_view        # vue HF ouverte : messages retenus des modules rejoués
            if role != LISTENER:                        # présence de groupe : jamais pour un visiteur
                session.friends_call = self.friends_call
                session.sdr_call = self.sdr_call
                session.sdr_arbiter = self.sdr_arbiter
                session.monitoring_call = self.monitoring_call
                session.diffusion_call = self.diffusion_call
                session.journal_call = self.journal_call
                session.cattrace = self.cattrace
                session.sstv = self.sstv
                session.sstv_tx = self.sstv_tx
                session.diffusion_status = self.diffusion_status
                session.on_sdr_view = self.on_sdr_view
                session.sdr_audio_offered = peer.sdr_track is not None
                session.on_sdr_listen = self._sdr_listeners_changed
                session.on_operator_activity = self.on_operator_activity
                session.power = self.power
                session.rig_tot = self.rig_tot
                session.rig_settings = self.rig_settings
                session.wol = self.wol
                session.sqlvox_bench = self.sqlvox_bench
                session.host_shutdown = self.host_shutdown
                session.service_notice = self.service_notice
                if self.tx_counter is not None:         # statistiques : origin déclaré + famille du navigateur
                    counter = self.tx_counter
                    session.tx_note = lambda origin: counter.note(client_id, origin, browser)
            session.scan = self.scan               # commandes : opérateurs (liste blanche) ; état : tous
            peer.session = session
            if self.power is not None:
                self.power.touch()                      # connexion : l'extinction automatique repart de zéro

            @channel.on("message")
            def on_message(message) -> None:
                self._spawn(session.on_message(message))

            @channel.on("close")
            def on_close() -> None:
                self._spawn(self.close_peer(client_id, peer))

            self._spawn(session.start())

        @pc.on("track")
        def on_track(track) -> None:
            if track.kind == "audio" and peer.tx_task is None:
                peer.tx_task = self._spawn(drain_audio(track) if role == LISTENER
                                           else receive_tx_audio(track, client_id, getattr(self.pipeline, "tx_input",
                                                                                            self.pipeline.gate)))

        @pc.on("connectionstatechange")
        async def on_state() -> None:
            if pc.connectionState in ("failed", "closed"):
                await self.close_peer(client_id, peer)

        try:
            await pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type=sdp_type))
            peer.rx_track = RxTrack(self.pipeline.hub, self._listener_mix() if role == LISTENER else None)
            pc.addTrack(peer.rx_track)
            # Seconde piste : son du SDR, pour un OPÉRATEUR dont l'offre prévoit une seconde réception audio
            # (page 0.142.0+) ; sinon rien ne change (application, anciennes pages).
            audio_slots = [t for t in pc.getTransceivers() if t.kind == "audio"]
            if self.sdr_audio is not None and role != LISTENER and len(audio_slots) >= 2:
                peer.sdr_track = SdrTrack(self.sdr_audio,
                                          lambda: peer.session is not None and getattr(peer.session, "sdr_listen", False))
                pc.addTrack(peer.sdr_track)
            answer = await pc.createAnswer()
            await pc.setLocalDescription(answer)
        except Exception:
            await self.close_peer(client_id, peer)
            raise
        self._spawn(self._expire_if_not_connected(client_id, peer))
        return {"sdp": pc.localDescription.sdp, "type": pc.localDescription.type}

    def _attach_spectrum(self, client_id: str, peer: _Peer, channel) -> None:
        """Un seul canal « spectrum » par client ; rien n'y est lu."""
        if peer.spectrum_channel is not None or self.spectrum is None:
            return
        peer.spectrum_channel = channel

        def send(frame: bytes) -> None:
            if channel.readyState != "open":
                raise ConnectionError("canal du spectre fermé")
            channel.send(frame)

        access = self.access
        cap = (lambda: access.settings.listener_spectrum_fps) if peer.role == LISTENER and access is not None else None

        def subscribe() -> None:
            if not peer.closed:
                self.fanout.add(client_id, send, lambda: channel.bufferedAmount, cap)   # visiteur : cadence plafonnée

        if channel.readyState == "open":
            subscribe()
        else:
            channel.on("open", subscribe)
        channel.on("close", lambda: self.fanout.remove(client_id, send))

    def _watch_spectrum(self, client_id: str, peer: _Peer, on: bool) -> None:
        """Balayages envoyés seulement pendant que ce client affiche la vue HF (connexion encore active)."""
        if not peer.closed and self.peers.get(client_id) is peer:
            self.fanout.watch(client_id, on)
            retry = getattr(self.spectrum, "retry_now", None)
            if on and retry is not None:
                retry()                            # spectre en panne passagère : nouvel essai sans attendre une minute

    async def _expire_if_not_connected(self, client_id: str, peer: _Peer) -> None:
        await asyncio.sleep(self.peer_timeout_s)
        if not peer.closed and peer.pc.connectionState != "connected":
            emit_event(codes.ORT_4009, logger=log, compte=client_id, delai_s=self.peer_timeout_s)
            await self.close_peer(client_id, peer)

    async def kick(self, client_id: str, reason: str, peer: _Peer | None = None, message: str = "") -> None:
        """Ferme une connexion en disant pourquoi (message « bye » avant la fermeture)."""
        peer = peer or self.peers.get(client_id)
        if peer is None or peer.closed:
            return
        emit_event(codes.ORT_4020, logger=log, compte=client_id, role=peer.role, raison=reason, code_cause=by_machine(reason))
        if peer.session is not None:
            peer.session.bye(reason, message)
            await asyncio.sleep(0.3)                            # le temps que le message parte avant la fermeture
        await self.close_peer(client_id, peer)

    def _kick_listener(self, client_id: str) -> bool:
        """« Déconnecter » demandé par un OPÉRATEUR : un visiteur connecté seulement."""
        peer = self.peers.get(client_id)
        if peer is None or peer.role != LISTENER:
            return False
        self._spawn(self.kick(client_id, "kicked", peer))
        return True

    def _listener_mix(self) -> ListenerMix:
        tap = getattr(self.pipeline, "tx_tap", None) or TxTap()        # banc d'essai sans copie : son du poste seul
        return ListenerMix(tap, self.listener_muted, sdr=self.visitor_sdr)

    def broadcast_service_notice(self, text: str) -> None:
        """Message du service d'accès par Internet changé (étape 669) : envoyé aux opérateurs connectés, jamais
        aux visiteurs (ils ne passent pas par le relais) ; vide = message retiré."""
        for peer in list(self.peers.values()):
            if not peer.closed and peer.session is not None and peer.role != LISTENER:
                peer.session.send({"type": "service_notice", "text": text})

    def listener_ids(self) -> list[str]:
        return [cid for cid, peer in self.peers.items() if peer.role == LISTENER]

    async def close_peer(self, client_id: str, peer: _Peer | None = None) -> None:
        peer = peer or self.peers.get(client_id)
        if peer is None or peer.closed:
            return
        peer.closed = True
        if self.power is not None:
            self.power.touch()                          # fin de connexion : le délai sans connexion part d'ici
        if self.peers.get(client_id) is peer:
            del self.peers[client_id]
            self.fanout.remove(client_id)
            if self.access is not None:
                self.access.closed(client_id)                   # dernier opérateur parti : attente des visiteurs
        if peer.session is not None:
            await peer.session.close()                          # coupe l'émission si ce client la détenait
        if self.rig_settings is not None and peer.role != LISTENER:
            self.rig_settings.wake()                            # dernier opérateur parti : réglages du poste remis
        if peer.tx_task is not None:
            peer.tx_task.cancel()
        if peer.rx_track is not None:
            peer.rx_track.stop()
        if peer.role == LISTENER and self.visitor_sdr is not None and not self.listener_ids():
            self.visitor_sdr.idle()                             # plus de visiteur : le SDR ne démodule plus pour eux
        if peer.sdr_track is not None:
            peer.sdr_track.stop()
            self._sdr_listeners_changed()
        try:
            await peer.pc.close()
        except asyncio.InvalidStateError:
            pass                                                # aiortc : fermeture simultanée, sans conséquence

    def _sdr_listeners_changed(self) -> None:
        """Opérateurs qui écoutent le SDR : le module ne démodule que s'il y en a au moins un."""
        if self.sdr_audio is None:
            return
        count = sum(1 for p in self.peers.values()
                    if not p.closed and p.session is not None and getattr(p.session, "sdr_listen", False))
        self.sdr_audio.set_listeners(count)

    async def close_all(self) -> None:
        for client_id in list(self.peers):
            await self.close_peer(client_id)
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
