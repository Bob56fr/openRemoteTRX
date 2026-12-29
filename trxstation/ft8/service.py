# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Mode FT8 de la station, réception (docs/ft8-cahier-des-charges.md § 4, § 5, § 8 ; lot W1b).

- `set_on(True)` (commande `ft8_set` d'un opérateur) : le poste est mis dans le MODE NUMÉRIQUE (`[digital] mode`)
  et, dans une bande radioamateur qui a une fréquence FT8 dans `[ft8] frequencies`, sur cette fréquence (décision
  6) ; par les commandes ORDINAIRES du poste (mêmes refus qu'un changement de mode de l'opérateur) ; puis le
  décodage démarre. Mode de la STATION : vu par tous les clients, visiteurs compris (Q5).
- Le poste quitte le mode numérique sans commande FT8 (face avant, autre mode choisi par un client) : mode FT8
  quitté (`mode_left`). Un changement de fréquence ne le quitte pas.
- Source `trx` : abonnement au canal `rig` du bus (catégorie « poste », 12 kHz). Décodage en deux temps (§ 5) :
  ft8_lib à chaque créneau, puis jt9 s'il est installé ; les décodeurs tournent dans un fil à part.
- Horloge (§ 8) : médiane du DT des messages des 4 derniers créneaux (5 messages au moins).
- Pendant le mode FT8, le PTT de phonie est refusé par la passerelle (`ft8_on`, décision 14 : `PttController`).
Rien ici ne commande le PTT ; une erreur du moteur n'arrête jamais la passerelle.
"""
from __future__ import annotations

import asyncio
import logging
import statistics
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from ..channels import ChannelRequest
from .. import timesync
from ..errors import codes
from ..errors.emit import emit_event
from . import decoders
from .engine import DepthControl, Slot, SlotAssembler, first_pass, second_pass
from .messages import Enricher
from .signal import RATE, SLOT_S

log = logging.getLogger(__name__)

TICK_S = 0.5
MODE_GRACE_S = 5.0               # délai laissé au poste pour lire le mode numérique après `ft8_set`
FAILS_FOR_FAULT = 4              # créneaux ratés de suite : décodeur « en panne »
RECENT_SLOTS = 4                 # créneaux renvoyés à un client qui arrive
CLOCK_SLOTS, CLOCK_MIN = 4, 5
CLOCK_ORANGE_S = 0.5
SYNC_EVERY_S = 60.0             # relecture de la synchronisation de l'heure du système (§ 8)
JT9_TIMEOUT_S = 12.5             # fini (ou arrêté) bien avant le créneau suivant (rendu 15 s plus tard)

# Bandes radioamateur (toutes régions réunies : la station ne contrôle ni pays ni licence) ; sert seulement à
# savoir si le poste est « dans la bande » d'une fréquence FT8 (décision 6). La CB (27 MHz) n'y est pas.
HAM_BANDS = ((1_800_000, 2_000_000), (3_500_000, 4_000_000), (5_250_000, 5_450_000), (7_000_000, 7_300_000),
             (10_100_000, 10_150_000), (14_000_000, 14_350_000), (18_068_000, 18_168_000),
             (21_000_000, 21_450_000), (24_890_000, 24_990_000), (28_000_000, 29_700_000), (50_000_000, 54_000_000),
             (70_000_000, 70_500_000), (144_000_000, 148_000_000), (430_000_000, 440_000_000))


class Ft8Error(Exception):
    def __init__(self, reason: str, detail: str = ""):
        self.reason, self.detail = reason, detail
        super().__init__(detail or reason)


def ham_band(hz: int | None) -> tuple[int, int] | None:
    if not hz:
        return None
    for lo, hi in HAM_BANDS:
        if lo <= hz <= hi:
            return lo, hi
    return None


def ft8_frequency_for(hz: int | None, frequencies) -> int | None:
    """Fréquence FT8 de la bande radioamateur où est le poste ; None hors des bandes ou sans fréquence FT8 dans la
    liste (l'opérateur choisit alors lui-même : décision 6)."""
    band = ham_band(hz)
    if band is None:
        return None
    for f in frequencies:
        if band[0] <= int(f) <= band[1]:
            return int(f)
    return None


def same_mode(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and str(a).upper() == str(b).upper()


class Ft8Service:
    def __init__(self, cfg, digital_mode: str, bus, link, ctrl, workdir: Path, *, enricher: Enricher | None = None,
                 clock: Callable[[], float] = time.time, monotonic: Callable[[], float] = time.monotonic,
                 resolve: Callable[[str], str | None] = decoders.resolve_program,
                 sync_reader: Callable[[], dict] = timesync.system_sync):
        self.cfg, self.digital_mode, self.bus, self.link, self.ctrl = cfg, digital_mode, bus, link, ctrl
        self.workdir = Path(workdir)
        self.enricher = enricher or Enricher()
        self.clock, self.monotonic, self.resolve = clock, monotonic, resolve
        self.on = False
        self.reason = ""                       # motif de la dernière sortie du mode (operator, mode_left…)
        self.engine = "ok"                     # ok, absent, panne (première passe)
        self.second = "off" if cfg.second_pass == "off" else "on"   # off, on, absent, panne
        self.depth = DepthControl(cfg.second_pass_budget_s, cfg.jt9_depth, clock=monotonic)
        self.counts = {"slots": 0, "skipped_tx": 0, "skipped_gap": 0, "pass2_abandoned": 0}
        self.recent: deque[dict] = deque(maxlen=RECENT_SLOTS * 2)
        self._dts: deque[list[float]] = deque(maxlen=CLOCK_SLOTS)
        self._fails = self._fails2 = 0
        self._listeners: list[Callable[[dict], None]] = []
        self._lock = asyncio.Lock()
        self._worker: asyncio.Task | None = None
        self._sub = None
        self._pass2: asyncio.Task | None = None
        self._mode_seen = False
        self._entered = 0.0
        self.last_count = 0
        self.state_changed: Callable[[], None] | None = None
        self.sync_reader = sync_reader
        self.system = timesync.unknown()       # synchronisation de l'heure du système (§ 8, lot W1b-2)
        self._sync_at: float | None = None
        self.tx = None                         # Ft8Transmitter (gateway/ft8_tx.py) si [ft8] tx_enabled (lot W2)

    # ------------------------------------------------------------------ abonnés (sessions des clients)
    def add_listener(self, fn: Callable[[dict], None]) -> None:
        self._listeners.append(fn)

    def remove_listener(self, fn: Callable[[dict], None]) -> None:
        if fn in self._listeners:
            self._listeners.remove(fn)

    def _notify(self, message: dict) -> None:
        for fn in list(self._listeners):
            try:
                fn(message)
            except Exception:                              # noqa: BLE001 : un client en panne ne gêne pas les autres
                emit_event(codes.ORT_3007, logger=log, trace=True, erreur="FT8 : envoi vers un client")

    # ------------------------------------------------------------------ mode
    def available(self) -> bool:
        return self.resolve(self.cfg.ft8lib_path) is not None

    async def set_on(self, on: bool, by: str = "") -> None:
        """Entrée dans le mode FT8 (poste réglé, décodage lancé) ou sortie. Ft8Error, ou Refused du poste."""
        async with self._lock:
            if not on:
                await self._leave("operator", by)
                return
            if self.on:
                return
            if not self.available():
                raise Ft8Error("ft8_engine", f"décodeur FT8 introuvable ({self.cfg.ft8lib_path})")
            state = self.link.state
            if not same_mode(state.mode, self.digital_mode):
                await self.ctrl.set_mode(self.digital_mode, 0)          # largeur : celle du poste (jamais imposée)
            target = ft8_frequency_for(state.frequency_hz, self.cfg.frequencies)
            if target is not None and target != state.frequency_hz:
                await self.ctrl.set_frequency(target)
            self.on, self.reason = True, ""
            self._mode_seen, self._entered = same_mode(self.link.state.mode, self.digital_mode), self.monotonic()
            self.engine = "ok"
            self._fails = self._fails2 = 0
            if self.cfg.second_pass != "off":
                self.second = "on" if self.resolve(self.cfg.jt9_path) else "absent"
            self.recent.clear()
            self._dts.clear()
            log.info("mode FT8 choisi par %s : poste en %s, %s", by or "?", self.digital_mode,
                     f"{target / 1e6:.3f} MHz" if target else "fréquence inchangée")
            self._start_worker()
            self._changed()

    async def _leave(self, reason: str, by: str = "") -> None:
        if not self.on:
            return
        self.on, self.reason = False, reason
        self._stop_worker()
        log.info("mode FT8 quitté (%s%s)", reason, f", {by}" if by else "")
        self._changed()

    def _changed(self) -> None:
        if self.state_changed is not None:
            try:
                self.state_changed()
            except Exception:                              # noqa: BLE001
                emit_event(codes.ORT_3007, logger=log, trace=True, erreur="FT8 : état vers les clients")

    def _start_worker(self) -> None:
        self._stop_worker()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._worker = loop.create_task(self._run_source())

    def _stop_worker(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            self._worker = None
        if self._sub is not None:
            self._sub.close()
            self._sub = None

    async def check_mode(self) -> None:
        """Appelée à chaque tour : le poste a-t-il quitté le mode numérique ? (§ 4.2)"""
        if not self.on:
            return
        mode = getattr(self.link.state, "mode", None)
        if same_mode(mode, self.digital_mode):
            self._mode_seen = True
            return
        if not mode:
            return                                         # mode pas encore lu (liaison perturbée) : on attend
        if self._mode_seen or self.monotonic() - self._entered > MODE_GRACE_S:
            async with self._lock:
                await self._leave("mode_left")

    async def run(self, stop: asyncio.Event) -> None:
        try:
            while not stop.is_set():
                try:
                    await self.check_mode()
                except Exception:                          # noqa: BLE001 : jamais la passerelle
                    emit_event(codes.ORT_3007, logger=log, trace=True, erreur="FT8 : suivi du mode du poste")
                await self.refresh_sync()
                try:
                    await asyncio.wait_for(stop.wait(), TICK_S)
                except asyncio.TimeoutError:
                    pass
        finally:
            self._stop_worker()

    # ------------------------------------------------------------------ décodage (source `trx`)
    async def _run_source(self) -> None:
        sub = self.bus.subscribe(ChannelRequest("ft8", category="poste", source="rig", out_rate=RATE,
                                                out_format="f32"))
        self._sub = sub
        assembler = SlotAssembler()
        try:
            while self.on:
                frame = await sub.get(timeout=TICK_S)
                if frame is None:
                    if sub.state in ("refuse", "ferme"):
                        break
                    continue
                for slot in assembler.feed(frame):
                    self._slot_ready(slot)
        except asyncio.CancelledError:
            raise
        except Exception:                                  # noqa: BLE001
            emit_event(codes.ORT_3007, logger=log, trace=True, erreur="FT8 : lecture du canal du poste")
        finally:
            sub.close()

    def _slot_ready(self, slot: Slot) -> None:
        self.counts["slots"] += 1
        if slot.tx:
            self.counts["skipped_tx"] += 1
            return
        if not slot.usable:
            self.counts["skipped_gap"] += 1
            return
        asyncio.get_running_loop().create_task(self._decode(slot))

    def _cycle(self, slot: Slot) -> dict:
        return {"start_ms": slot.start_ns // 1_000_000, "parity": slot.parity, "freq_hz": slot.freq_hz}

    async def _decode(self, slot: Slot) -> None:
        program = self.resolve(self.cfg.ft8lib_path)
        workdir = self.workdir / "trx"
        try:
            workdir.mkdir(parents=True, exist_ok=True)
        except OSError:
            emit_event(codes.ORT_3007, logger=log, erreur=f"FT8 : dossier {workdir} impossible à créer")
            return
        if program is None:
            self._engine_failed("absent")
            return
        try:
            result = await asyncio.to_thread(first_pass, (program,), slot, workdir)
        except Exception:                                  # noqa: BLE001
            emit_event(codes.ORT_3007, logger=log, trace=True, erreur="FT8 : première passe")
            return
        if not self.on:
            return
        if result.error:
            self._engine_failed(result.error)
            return
        if self._fails or self.engine != "ok":
            self._fails, self.engine = 0, "ok"
            self._changed()
        self.enricher.freq_hz = slot.freq_hz
        items = [self.enricher.item(d.message, db=d.snr_db, dt=d.dt_s, hz=d.freq_hz, decoder=d.decoder, pass_no=1)
                 for d in result.decodes]
        self._clock_note([d.dt_s for d in result.decodes])
        self.last_count = len(items)
        message = {"type": "ft8_decodes", "source": "trx", "cycle": self._cycle(slot), "pass": 1, "items": items}
        self.recent.append(message)
        self._notify(message)
        self._changed()
        try:                                               # « Nouveaux » (W3c) : journal relu APRÈS l'envoi, dans un fil
            await asyncio.to_thread(self.enricher.refresh, slot.freq_hz)
        except Exception:                                  # noqa: BLE001
            emit_event(codes.ORT_3007, logger=log, trace=True, erreur="FT8 : relevé du journal")
        if self.second == "on":
            if self._pass2 is not None and not self._pass2.done():
                self.counts["pass2_abandoned"] += 1        # la précédente n'a pas fini : pas de seconde passe ici
                return
            seen = {i["msg"] for i in items}
            self._pass2 = asyncio.get_running_loop().create_task(self._second(slot, workdir / "creneau.wav", seen))

    async def _second(self, slot: Slot, wav: Path, seen: set[str]) -> None:
        program = self.resolve(self.cfg.jt9_path)
        if program is None:
            self.second = "absent"
            self._changed()
            return
        depth = self.depth.depth
        try:
            result = await asyncio.to_thread(second_pass, (program,), wav, self.workdir / "jt9", depth,
                                             JT9_TIMEOUT_S)
        except Exception:                                  # noqa: BLE001
            emit_event(codes.ORT_3007, logger=log, trace=True, erreur="FT8 : seconde passe")
            return
        if not self.on:
            return
        timed_out = result.error == "delai"
        self.depth.record(result.wall_s, timed_out)
        if result.error and not (timed_out and depth > 1):
            self._fails2 += 1
            if result.error == "absent":
                self.second = "absent"
            elif self._fails2 >= FAILS_FOR_FAULT:
                self.second = "panne"
                emit_event(codes.ORT_6501, logger=log, module="FT8 (jt9)",
                           detail=f"seconde passe arrêtée : {result.error}")
            self._changed()
            return
        self._fails2 = 0
        if result.error:
            return                                         # trop lent : la profondeur vient de baisser
        new, updates = [], []
        for d in result.decodes:
            if d.message in seen:
                if d.snr_db is not None:
                    updates.append({"msg": d.message, "db": int(round(d.snr_db))})
                continue
            seen.add(d.message)
            new.append(self.enricher.item(d.message, db=d.snr_db, dt=d.dt_s, hz=d.freq_hz, decoder=d.decoder,
                                          pass_no=2))
        self._clock_note([d.dt_s for d in result.decodes], extend=True)
        if not new and not updates:
            return
        self.last_count += len(new)
        message = {"type": "ft8_decodes", "source": "trx", "cycle": self._cycle(slot), "pass": 2, "items": new,
                   "updates": updates}
        self.recent.append(message)
        self._notify(message)

    def _engine_failed(self, error: str) -> None:
        self._fails += 1
        if error == "absent":
            state = "absent"
        elif self._fails >= FAILS_FOR_FAULT:
            state = "panne"
        else:
            return
        if self.engine != state:
            self.engine = state
            emit_event(codes.ORT_6501, logger=log, module="FT8 (ft8_lib)", detail=f"décodage impossible : {error}")
            self._changed()

    # ------------------------------------------------------------------ horloge (§ 8)
    def _clock_note(self, dts: list[float], extend: bool = False) -> None:
        if extend and self._dts:
            self._dts[-1] = self._dts[-1] + list(dts)
        else:
            self._dts.append(list(dts))

    def clock_offset(self) -> float | None:
        values = [v for slot in self._dts for v in slot]
        if len(values) < CLOCK_MIN:
            return None
        return round(statistics.median(values), 2)

    async def refresh_sync(self, force: bool = False) -> None:
        """Synchronisation de l'heure du système, relue toutes les minutes (outil lancé dans un fil à part)."""
        now = self.monotonic()
        if not force and self._sync_at is not None and now - self._sync_at < SYNC_EVERY_S:
            return
        self._sync_at = now
        try:
            got = await asyncio.to_thread(self.sync_reader)
        except Exception:                                  # noqa: BLE001 : lecture seule, jamais la passerelle
            got = timesync.unknown()
        if got != self.system:
            self.system = dict(got)
            self._changed()

    def clock_state(self) -> dict:
        """Écart MESURÉ (DT médian) : vert, orange au-delà de 0,5 s, rouge au-delà de `clock_max_s` ; système qui se dit
        NON synchronisé : orange au mieux (alerte seule, § 8)."""
        offset = self.clock_offset()
        level = "unknown" if offset is None else ("green" if abs(offset) <= CLOCK_ORANGE_S else
                                                  "orange" if abs(offset) <= self.cfg.clock_max_s else "red")
        if self.system.get("synced") is False and level in ("unknown", "green"):
            level = "orange"
        return {"offset_s": offset, "level": level, "max_s": self.cfg.clock_max_s, "system": dict(self.system)}

    # ------------------------------------------------------------------ état
    def snapshot(self) -> dict:
        now = self.clock()
        start = (now // SLOT_S) * SLOT_S
        return {"on": self.on, "reason": self.reason, "mode": self.digital_mode, "engine": self.engine,
                "second_pass": {"state": self.second, "depth": self.depth.depth if self.second == "on" else None},
                # début du créneau en cours (change toutes les 15 s : l'état n'est pas renvoyé plus souvent pour lui)
                "cycle": {"start_ms": int(start * 1000), "parity": int(start // SLOT_S) % 2},
                "clock": self.clock_state(), "count": self.last_count, "source": "trx",
                "channel": self._sub.state if self._sub is not None else None, "counts": dict(self.counts),
                "tx": self.tx.status() if self.tx is not None else None}

    def hello(self) -> dict:
        return {"mode": self.digital_mode, "frequencies": [int(f) for f in self.cfg.frequencies],
                "tx": self.tx is not None and self.tx.enabled,
                "callsign_ok": bool(self.enricher.callsign), "available": self.available(),
                **(self.tx.identity() if self.tx is not None else {"callsign": "", "locator": ""})}
