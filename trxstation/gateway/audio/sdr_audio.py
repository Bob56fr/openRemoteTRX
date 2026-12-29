# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Son démodulé du module SDR (lot S1b, docs/sdr-cahier-des-charges.md § 13) : réception et distribution.

- Le module envoie des paquets UDP à 127.0.0.1:[sdr] audio_port : « ORSA », jeton (16 octets, dérivé du secret du
  module), numéro (uint32), 960 échantillons int16 (20 ms à 48 kHz). Un paquet sans le bon jeton est ignoré.
- Chaque opérateur qui ÉCOUTE le SDR a un abonnement (petite file : 160 ms au plus, 40 ms d'avance au départ).
- COUPURE PENDANT TOUTE ÉMISSION (client, micro du poste, SELCALL, TOS) : fondu de 50 ms vers le silence, reprise
  0,5 s après le retour en réception, en fondu. Décidé ICI, par la passerelle, sur l'état du PTT : jamais d'attente
  du module.
- Le module ne démodule que si quelqu'un écoute : la passerelle lui dit « audio » on / off (et le redit toutes les
  5 s tant qu'on écoute sans recevoir de son : module relancé entre-temps).
- Analyse du signal (lot AN3b) : « ORSX », même jeton, puis un résultat JSON du moteur d'analyse ; remis tel quel
  à `on_analysis` (relais vers le module « diffusion » : gateway/audio/diffusion_out.py).
- Canaux de fond (lot MC2a) : « ORSC », même jeton, puis une trame ORS2 (channels/frames.py) ; remise telle quelle
  à `on_channel` (source `sdr` du bus de canaux : channels/sdr.py).
Calculs purs ici (aucun accès à aiortc) : la piste WebRTC est dans gateway/api/webrtc.py (SdrTrack).
"""
from __future__ import annotations

import array
import asyncio
import hmac
import logging
import time
from collections import deque
from collections.abc import Callable

log = logging.getLogger("trx.sdr.audio")

MAGIC = b"ORSA"
TOKEN_BYTES = 16
BLOCK = 960
PACKET_BYTES = 4 + TOKEN_BYTES + 4 + 2 * BLOCK
ANALYSIS_MAGIC = b"ORSX"
ANALYSIS_MAX_BYTES = 60000
CHANNEL_MAGIC = b"ORSC"
CHANNEL_MAX_BYTES = 8192   # trame ORS2 de 20 ms en pcm16 : ~2 ko
QUEUE_MAX = 8              # 160 ms au plus en attente par écoutant
PREBUFFER = 2              # 40 ms d'avance après un manque
FADE_S = 0.05
RELEASE_S = 0.5            # après l'émission : le temps que l'AGC du SDR se reprenne
REASSERT_S = 5.0
SILENCE = bytes(2 * BLOCK)


class Subscriber:
    """File d'un écoutant, avec son gain de fondu."""

    def __init__(self) -> None:
        self.queue: deque[bytes] = deque(maxlen=QUEUE_MAX)
        self.ready = False
        self.gain = 1.0

    def take(self) -> bytes | None:
        if not self.ready:
            if len(self.queue) < PREBUFFER:
                return None
            self.ready = True
        if not self.queue:
            self.ready = False                       # manque : on attend de nouveau un peu d'avance
            return None
        return self.queue.popleft()


def apply_gain(pcm: bytes, start: float, end: float) -> bytes:
    """Gain linéaire de start à end sur le bloc (fondu sans clic)."""
    if start == end == 1.0:
        return pcm
    if start == end == 0.0:
        return SILENCE
    samples = array.array("h")
    samples.frombytes(pcm)
    n = len(samples)
    for i in range(n):
        g = start + (end - start) * (i + 1) / n
        samples[i] = int(samples[i] * g)
    return samples.tobytes()


class SdrAudio:
    def __init__(self, port: int, token: bytes, transmitting: Callable[[], bool], *,
                 request_audio: Callable[[bool], object] | None = None, clock=time.monotonic) -> None:
        self.port, self.token = port, token
        self.transmitting = transmitting          # () -> bool : émission en cours (n'importe laquelle)
        self.request_audio = request_audio        # (on) -> coroutine : action « audio » vers le module
        self.clock = clock
        self.subscribers: set[Subscriber] = set()
        self.listeners = 0
        self.extra: set[str] = set()              # autres consommateurs du son (diffusion depuis le SDR, lot AN1)
        self.blocked = False                      # station chargée (sdr_load.py, niveau >= 1) : son du SDR coupé
        self.packets = self.refused = 0
        self.last_packet = -1e9
        self._muted_until = -1e9                  # fin du maintien du silence après une émission
        self._transport = None
        self._last_assert = -1e9
        self.on_analysis: Callable[[bytes], None] | None = None   # résultat d'analyse (JSON encodé) : relais
        self.analysis_packets = 0
        self.on_channel: Callable[[bytes], None] | None = None    # trame ORS2 d'un canal de fond (lot MC2a)
        self.channel_packets = 0

    # ------------------------------------------------------------- réception
    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self._transport, _ = await loop.create_datagram_endpoint(lambda: _Protocol(self),
                                                                 local_addr=("127.0.0.1", self.port))
        log.info("son du SDR attendu en UDP sur 127.0.0.1:%d", self.port)

    def close(self) -> None:
        if self._transport is not None:
            self._transport.close()
            self._transport = None

    def on_packet(self, data: bytes) -> bool:
        if data[:4] == ANALYSIS_MAGIC:
            return self._on_analysis_packet(data)
        if data[:4] == CHANNEL_MAGIC:
            return self._on_channel_packet(data)
        if (len(data) != PACKET_BYTES or data[:4] != MAGIC
                or not hmac.compare_digest(data[4:4 + TOKEN_BYTES], self.token)):
            self.refused += 1
            return False
        self.packets += 1
        self.last_packet = self.clock()
        pcm = data[4 + TOKEN_BYTES + 4:]
        for sub in list(self.subscribers):
            sub.queue.append(pcm)                   # file pleine : le plus ancien part (retard borné)
        return True

    def _on_analysis_packet(self, data: bytes) -> bool:
        if (len(data) > 4 + TOKEN_BYTES + ANALYSIS_MAX_BYTES
                or not hmac.compare_digest(data[4:4 + TOKEN_BYTES], self.token)):
            self.refused += 1
            return False
        self.analysis_packets += 1
        if self.on_analysis is not None:
            try:
                self.on_analysis(data[4 + TOKEN_BYTES:])
            except Exception as exc:                  # le relais ne doit jamais casser la réception du son
                log.debug("relais de l'analyse : %s", exc)
        return True

    def _on_channel_packet(self, data: bytes) -> bool:
        if (len(data) > 4 + TOKEN_BYTES + CHANNEL_MAX_BYTES
                or not hmac.compare_digest(data[4:4 + TOKEN_BYTES], self.token)):
            self.refused += 1
            return False
        self.channel_packets += 1
        if self.on_channel is not None:
            try:
                self.on_channel(data[4 + TOKEN_BYTES:])
            except Exception as exc:                  # une trame fautive ne casse jamais la réception du son
                log.debug("canal de fond du SDR : %s", exc)
        return True

    # ------------------------------------------------------------- écoutants
    def subscribe(self) -> Subscriber:
        sub = Subscriber()
        self.subscribers.add(sub)
        return sub

    def unsubscribe(self, sub: Subscriber) -> None:
        self.subscribers.discard(sub)

    @property
    def active(self) -> bool:
        """Le module doit démoduler : au moins un opérateur (ou la diffusion) écoute et la station n'a pas coupé le son."""
        return (self.listeners > 0 or bool(self.extra)) and not self.blocked

    def set_extra(self, name: str, on: bool) -> None:
        """Un consommateur qui n'est pas un client (diffusion depuis le SDR) prend ou rend le son du SDR."""
        was = self.active
        (self.extra.add if on else self.extra.discard)(name)
        if was != self.active:
            self._ask(self.active)

    def set_listeners(self, count: int) -> None:
        """Nombre d'opérateurs qui écoutent : le module ne démodule que s'il y en a."""
        was = self.active
        self.listeners = max(0, count)
        if was != self.active:
            self._ask(self.active)

    def set_blocked(self, on: bool) -> None:
        """Station chargée : son du SDR coupé pour tous (fondu) et démodulation arrêtée dans le module."""
        was = self.active
        self.blocked = bool(on)
        if was != self.active:
            self._ask(self.active)

    def tick(self) -> None:
        """Toutes les secondes : on écoute mais rien n'arrive (module relancé) -> redemander le son."""
        now = self.clock()
        if self.active and now - self.last_packet > 2.0 and now - self._last_assert >= REASSERT_S:
            self._ask(True)

    def _ask(self, on: bool) -> None:
        self._last_assert = self.clock()
        if self.request_audio is None:
            return
        try:
            result = self.request_audio(on)
            if asyncio.iscoroutine(result):
                asyncio.ensure_future(result).add_done_callback(_log_failure)
        except Exception as exc:                      # module absent : la page le voit dans l'état du SDR
            log.info("demande de son au module impossible : %s", exc)

    # ------------------------------------------------------------- un bloc de 20 ms pour un écoutant
    def next_block(self, sub: Subscriber, listening: bool, through_tx: bool = False) -> bytes:
        """Bloc suivant pour CE client : son du SDR, ou silence (pas d'écoute, manque, émission en cours).
        `through_tx` (diffusion en mode A, voix demandée, lot AN5a) : l'émission démodulée passe pour CE consommateur ;
        jamais pour les opérateurs (larsen)."""
        now = self.clock()
        if self.transmitting():
            self._muted_until = now + RELEASE_S
        muted = now < self._muted_until and not through_tx
        target = 0.0 if muted or not listening or self.blocked else 1.0
        step = 0.02 / FADE_S
        start = sub.gain
        end = min(target, start + step) if target > start else max(target, start - step)
        sub.gain = end
        pcm = sub.take()
        if not listening:
            sub.queue.clear()
            sub.ready = False
        if pcm is None or (start == 0.0 and end == 0.0):
            return SILENCE
        return apply_gain(pcm, start, end)


def _log_failure(task: asyncio.Future) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.info("demande de son au module : %s", task.exception())


async def run_ticks(audio: SdrAudio, stop: asyncio.Event) -> None:
    while not stop.is_set():
        audio.tick()
        try:
            await asyncio.wait_for(stop.wait(), 1.0)
        except asyncio.TimeoutError:
            pass


class _Protocol(asyncio.DatagramProtocol):
    def __init__(self, owner: SdrAudio) -> None:
        self.owner = owner

    def datagram_received(self, data: bytes, addr) -> None:
        if addr and addr[0] != "127.0.0.1":
            return
        self.owner.on_packet(data)
