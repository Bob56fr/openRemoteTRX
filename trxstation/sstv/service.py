# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Réception SSTV de la station : un USAGE du bus de canaux (docs/sstv-cahier-des-charges.md § 5 ; lot SS1a).

- Quand recevoir (décision 7) : en veille (`[sstv] rx_watch = true`) ou tant qu'un opérateur est en mode SSTV
  (`operator_active`, branché au lot SS1b : `clients.SstvClients`). Quand ni l'un ni l'autre : l'image EN COURS est finie et rangée, puis
  l'abonnement est fermé.
- Canaux (décision 10) : `rig` (son du poste), et / ou `sdr` à `sdr_freq` (source `sdr` du bus, lot MC2a ; lot SS6 :
  canal suspendu tant que `sdr_freq` est hors de la bande du SDR, que le SDR est arrêté ou la station chargée). Un
  décodeur par canal. Tout changement d'état d'un canal est poussé aux clients (`on_state`, lot SS6).
- Fin d'une image (§ 5.2) : JETÉE si une trame `tx` arrive pendant son décodage (décision 11 : le décodeur repart de
  zéro après l'émission), ou si elle s'arrête avant `partial_min_pct` de sa hauteur avec `discard_partial` (décision
  9) ; un trou du flux (`gap`, `resumed`) la close comme incomplète ; sinon elle entre dans la galerie.
- Une erreur du décodeur ou de la galerie n'arrête jamais la passerelle : image perdue, ORT-3007 dans le journal.
Réception seule : rien ici ne touche au poste ni au PTT.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Callable

import numpy as np

from ..channels import ChannelRequest
from ..errors import codes
from ..errors.emit import emit_event
from .decoder import RATE, Decoder, End, Rows, Start

log = logging.getLogger(__name__)

TICK_S = 0.5
LAST_KEEP = 10
R_TX, R_GAP, R_SHORT = "emission", "trou", "trop_courte"


class _Worker:
    """Un canal, un décodeur."""

    def __init__(self, owner: "SstvReceiver", source: str, request: ChannelRequest):
        self.owner, self.source = owner, source
        self.sub = owner.bus.subscribe(request)
        self.dec = Decoder(RATE)
        self.current: dict | None = None             # image en cours (mode, début, lignes)
        self._n0 = 0
        self._utc0 = 0
        self.task: asyncio.Task | None = None

    @property
    def decoding(self) -> bool:
        return self.dec.image is not None

    async def run(self) -> None:
        while True:
            if not self.owner.wanted() and not self.decoding:
                break
            frame = await self.sub.get(timeout=TICK_S)
            if frame is None:
                if self.sub.state in ("refuse", "ferme"):
                    break
                continue
            try:
                self._frame(frame)
            except Exception:                        # noqa: BLE001 : une image perdue, jamais la passerelle
                emit_event(codes.ORT_3007, logger=log, trace=True, erreur="décodage SSTV : image abandonnée")
                self.dec.reset()
                self.current = None
        self.sub.close()

    def _frame(self, frame) -> None:
        if frame.tx:                                 # décision 11 : image chevauchant une émission = jetée
            end = self.dec.abort(R_TX)
            if end is not None:
                self._end(end, discard=R_TX)
            if self.dec._n:
                self.dec.reset()
            return
        if frame.gap or frame.resumed:
            end = self.dec.abort(R_GAP)
            if end is not None:
                self._end(end)
            self.dec.reset()
        x = np.frombuffer(frame.samples, dtype="<f4") if frame.format == "f32" else \
            np.frombuffer(frame.samples, dtype="<i2").astype(np.float32) / 32768.0
        self._n0, self._utc0 = self.dec._n, frame.utc_ns
        freq = frame.freq_hz
        for ev in self.dec.feed(x):
            if isinstance(ev, Start):
                utc = self._utc0 + int((ev.sample - self._n0) * 1e9 / RATE)
                self.current = {"mode": ev.mode.name, "label": ev.mode.label, "utc_ns": utc, "freq_hz": freq,
                                "lines": 0, "height": ev.mode.height, "source": self.source}
                self.owner._start(self)
            elif isinstance(ev, Rows):
                if self.current is not None:
                    self.current["lines"] = ev.first + len(ev.rgb)
                    self.owner._rows(self, ev)
            elif isinstance(ev, End):
                self._end(ev)

    def _end(self, end: End, discard: str = "") -> None:
        meta = self.current or {"mode": end.mode.name, "utc_ns": self._utc0, "freq_hz": None, "source": self.source}
        self.current = None
        cfg = self.owner.cfg
        if not discard and cfg.discard_partial and end.fraction * 100 < cfg.partial_min_pct:
            discard = R_SHORT
        result = {"mode": end.mode.name, "utc_ns": meta["utc_ns"], "freq_hz": meta["freq_hz"], "source": self.source,
                  "status": "discarded" if discard else end.status, "reason": discard or end.reason,
                  "lines": end.lines, "height": end.mode.height, "id": None}
        if not discard:
            try:
                entry = self.owner.gallery.add(end.image, utc_ns=meta["utc_ns"], freq_hz=meta["freq_hz"],
                                               mode=end.mode.name, source=self.source, status=end.status,
                                               lines=end.lines, height=end.mode.height)
                result["id"] = entry["id"]
            except Exception:                        # noqa: BLE001 : disque plein, droits…
                emit_event(codes.ORT_3007, logger=log, trace=True, erreur="galerie SSTV : image non enregistrée")
        self.owner._result(result)


class SstvReceiver:
    def __init__(self, bus, cfg, gallery, *, operator_active: Callable[[], bool] = lambda: False):
        self.bus, self.cfg, self.gallery = bus, cfg, gallery
        self.operator_active = operator_active
        self.workers: dict[str, _Worker] = {}
        self.last: deque[dict] = deque(maxlen=LAST_KEEP)
        self.on_start: Callable | None = None        # lot SS1b : mode reconnu, vers les clients
        self.on_rows: Callable | None = None         # lot SS1b : lignes vers les clients
        self.on_result: Callable | None = None       # lot SS1b : fin d'une image vers les clients
        self.on_state: Callable | None = None        # lot SS6 : état d'un canal changé (SDR hors bande, arrêté…)
        self._states: dict[str, tuple[str, str]] = {}

    def wanted(self) -> bool:
        try:
            return bool(self.cfg.rx_watch or self.operator_active())
        except Exception:                            # noqa: BLE001
            return bool(self.cfg.rx_watch)

    def requests(self) -> dict[str, ChannelRequest]:
        category = "poste" if self._operator() else "veille"
        out = {}
        if self.cfg.rx_source in ("rig", "both"):
            out["rig"] = ChannelRequest("sstv", category=category, source="rig", out_rate=RATE, out_format="f32",
                                        agc="slow")
        if self.cfg.rx_source in ("sdr", "both"):
            mode = "lsb" if self.cfg.sdr_freq < 10_000_000 else "usb"
            out["sdr"] = ChannelRequest("sstv", category=category, source="sdr", freq_hz=self.cfg.sdr_freq,
                                        mode=mode, bw_hz=3000, out_rate=RATE, out_format="f32", agc="slow",
                                        retune=bool(getattr(self.cfg, "sdr_retune", False)))
        return out

    def _operator(self) -> bool:
        try:
            return bool(self.operator_active())
        except Exception:                            # noqa: BLE001
            return False

    async def run(self, stop: asyncio.Event) -> None:
        try:
            while not stop.is_set():
                self.tick()
                try:
                    await asyncio.wait_for(stop.wait(), TICK_S)
                except asyncio.TimeoutError:
                    pass
        finally:
            for w in self.workers.values():
                if w.task is not None:
                    w.task.cancel()
                w.sub.close()

    def tick(self) -> None:
        for name, w in list(self.workers.items()):
            if w.task is not None and w.task.done():
                del self.workers[name]
        if self.wanted():
            for name, req in self.requests().items():
                if name not in self.workers:
                    w = _Worker(self, name, req)
                    self.workers[name] = w
                    w.task = asyncio.get_running_loop().create_task(w.run())
        states = {name: (w.sub.state, w.sub.reason) for name, w in self.workers.items()}
        changed = any(name in self._states and self._states[name] != st for name, st in states.items())
        self._states = states                        # canal ouvert ou fermé : dit par la réponse de « set »
        if changed:
            if self.on_state is not None:
                try:
                    self.on_state()
                except Exception:                    # noqa: BLE001
                    emit_event(codes.ORT_3007, logger=log, trace=True, erreur="SSTV : envoi de l'état en erreur")

    def _start(self, worker: _Worker) -> None:
        if self.on_start is not None and worker.current is not None:
            try:
                self.on_start(worker.source, dict(worker.current))
            except Exception:                        # noqa: BLE001
                emit_event(codes.ORT_3007, logger=log, trace=True, erreur="SSTV : envoi du début d'image en erreur")

    def _rows(self, worker: _Worker, rows: Rows) -> None:
        if self.on_rows is not None:
            try:
                self.on_rows(worker.source, worker.current, rows)
            except Exception:                        # noqa: BLE001
                emit_event(codes.ORT_3007, logger=log, trace=True, erreur="SSTV : envoi des lignes en erreur")

    def _result(self, result: dict) -> None:
        self.last.appendleft(result)
        if self.on_result is not None:
            try:
                self.on_result(result)
            except Exception:                        # noqa: BLE001
                emit_event(codes.ORT_3007, logger=log, trace=True, erreur="SSTV : envoi du résultat en erreur")

    def snapshot(self) -> dict:
        return {"wanted": self.wanted(), "watch": bool(self.cfg.rx_watch), "source": self.cfg.rx_source,
                "channels": [{"source": name, "channel": w.sub.channel_id, "state": w.sub.state,
                              "reason": w.sub.reason, "freq_hz": w.sub.request.freq_hz,
                              "decoding": dict(w.current) if w.current else None}
                             for name, w in self.workers.items()],
                "last": list(self.last), "gallery": len(self.gallery.entries), "time": time.time()}
