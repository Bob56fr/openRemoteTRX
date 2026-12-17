# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""AudioPipeline : source -> RxHub (vers les clients) et porte d'émission -> puits (vers le poste)."""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

from ...config import Audio
from .devices import make_sink, make_source
from .gate import TxAudioGate
from .hub import RxHub
from .levels import LevelMeter
from .listeners import TapSink, TxTap
from .rxadvice import RxAdvice

log = logging.getLogger(__name__)


class AudioPipeline:
    def __init__(self, cfg: Audio, *, source=None, sink=None, sd=None,
                 owner_provider: Callable[[], str | None] = lambda: None, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self.rx_advice = RxAdvice()               # avis trop fort / trop faible sur 30 s (trx-monitor, menu 2.9)
        self.source = source if source is not None else make_source(cfg.capture_device, sd)
        self.sink = sink if sink is not None else make_sink(cfg.playback_device, sd)
        self.rx_meter, self.tx_meter = LevelMeter(), LevelMeter()
        self.hub = RxHub(self.source, self.rx_meter, cfg.rx_gain_db, cfg.rx_limiter)
        self.tx_tap = TxTap()                     # copie de ce qui part vers le poste, pour les VISITEURS (listeners.py)
        self.tx_sink = TapSink(self.sink, self.tx_tap)    # puits de la porte et des bips de fin : poste + visiteurs
        self.gate = TxAudioGate(self.tx_sink, self.tx_meter, cfg.tx_gain_db, owner_provider)
        self._task: asyncio.Task | None = None
        self.selcall = None                       # SelcallReceiver si [selcall] enabled (gateway/main)
        self.route = None                         # TxRoute si [breizh] enabled (gateway/main) : micro -> Breizh -> porte
        self.freedv = None                        # FreedvService si [freedv] enabled (gateway/main) : voix décodée
        self.channels = None                      # ChannelBus (gateway/main, lot MC1) : canal `rig` des usages

    @property
    def tx_input(self):
        """Entrée du micro des clients (push) : la route de Breizh si elle existe, sinon la porte directement."""
        return self.route if self.route is not None else self.gate

    async def start(self) -> None:
        await self.source.start()
        self._task = asyncio.get_running_loop().create_task(self.hub.run())

    async def stop(self) -> None:
        self.gate.set_open(False)
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        await self.source.stop()
        self.sink.close()

    def stats(self) -> dict:
        """Chiffres publiés dans l'état (fichier d'état, clients, trx-monitor)."""
        if not self.gate.is_open:                 # pendant une émission, le son reçu ne dit rien du réglage
            self.rx_advice.feed(self._clock(), self.rx_meter.value, self.hub.limited, self.hub.frames)
        return {"rx_db": round(self.rx_meter.value), "tx_db": round(self.tx_meter.value),
                "gate_open": self.gate.is_open, "listeners": self.hub.subscribers,
                "rx_dropped": self.hub.dropped, "tx_dropped_not_owner": self.gate.dropped_not_owner,
                "rx_frames": self.hub.frames,              # trames capturées sur la carte son du poste
                "rx_gain_db": self.hub.gain_db,            # gain du son reçu ([audio] rx_gain_db), compris dans rx_db
                "rx_limiter": self.hub.limiter is not None,     # limiteur du son reçu en service
                "rx_limited": self.hub.limited,            # trames baissées par ce limiteur (crête au-delà de -1 dBFS)
                "rx_advice": self.rx_advice.verdict(),     # niveau reçu sur 30 s : high / low / ok, ou None (étape 301)
                "tx_frames": self.gate.passed,             # trames du micro d'un client passées au poste (porte ouverte)
                "tx_dropped_closed": self.gate.dropped_closed,   # trames jetées porte fermée (normal en réception)
                "tx_dropped_stale": self.gate.dropped_stale,     # son revenu de Breizh après la coupure : jeté
                "tx_underruns": getattr(self.sink, "underruns", 0),   # trous dans le son envoyé au poste (réseau en retard)
                "tx_overruns": getattr(self.sink, "overruns", 0),     # son jeté car arrivé trop tard
                # carte son du poste (rigcard.py) : False = absente, émission refusée ; None = source d'essai
                "rig_card": getattr(getattr(self.source, "card", None), "available", None)}
