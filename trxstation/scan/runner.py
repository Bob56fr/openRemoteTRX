# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Moteur du scan de fréquences dans la passerelle (docs/scan-cahier-des-charges.md, lot SC1).

SÉCURITÉ (règles d'émission, priorité absolue) :
- RÉCEPTION SEULE : ce module ne prend jamais l'émission ; il ne fait que des changements de fréquence et de mode par
  les chemins normaux du contrôleur (`set_frequency`, `set_mode` : refusés hors RX confirmé, attendus par la détection
  « poste utilisé sur place ») et des réglages (coupleur, CAG) par `set_function` / `set_level` ;
- le scan s'ARRÊTE sur : STOP ou toute coupure (`epoch`), PTT de n'importe quel client (la session l'arrête AVANT de
  répondre « scan_stopped », jamais d'émission sur ce premier appui), connexion de son propriétaire perdue, action sur
  le poste (opérateur sur place), poste éteint ou liaison CAT perdue, fréquence changée par quelqu'un d'autre ;
- coupleur et CAG : valeur d'origine LUE puis ÉCRITE SUR DISQUE (`scan-origine.json`) avant d'écrire ; remis et RELUS
  à tout arrêt, avant que la session réponde ; remis au démarrage de la passerelle si le fichier est resté (plantage) ;
- coupleur d'origine en marche et pas relu remis : toute prise d'émission est REFUSÉE (`tx_refusal`) tant qu'il ne
  l'est pas (émettre coupleur coupé sur une antenne qui en a besoin).
"""
from __future__ import annotations

import asyncio
import json
import os
import logging
import time
from collections.abc import Callable
from pathlib import Path

from ..errors import codes
from ..errors.emit import emit_event
from ..gateway.cat import RigError
from ..gateway.safety import Refused
from . import detect as detectmod
from . import templates as templatesmod
from . import plan as planmod

log = logging.getLogger(__name__)

FILE_NAME = "scan-origine.json"
EXCLUDE_FILE = "scan-sauts.json"                 # fréquences sautées (demande du 2026-12-02), gardées sur la station
EXCLUDE_MAX = 200
EXCLUDE_TOL_HZ = 1_000                           # même station : à moins de 1 kHz et même mode
HEARD_MAX = 30                                   # stations entendues gardées dans le message `scan`
HEARD_STARS = (2, 4, 6)                          # ★ / ★★ / ★★★ : vue dans 2 / 4 / 6 acquisitions de ce scan
ZOOM_LOG = "scan-zoom.jsonl"                     # zooms enregistrés pour régler la reconnaissance (lecture seule)
ZOOM_LOG_MAX = 150                               # derniers zooms gardés (~25 Ko chacun)
AGC_FAST = 2                      # valeurs de Hamlib (RIG_AGC_*) : 2 FAST, 3 SLOW, 5 MEDIUM ; 0 OFF
NO_AGC_MODES = ("FM", "WFM", "PKTFM", "FM-D")     # pas de CAG réglable : rien d'écrit
SETTLE_FAST_S, SETTLE_SLOW_S = 0.15, 1.2         # retombée du S-mètre après un pas (SC0, § 16)
READ_PERIOD_S = 0.05
DEFAULT_DWELL_MS, MIN_DWELL_MS, MAX_DWELL_MS = 200, 100, 5000
DEFAULT_HANG_S, MAX_HANG_S = 5.0, 60.0
OPEN_FRACTION = 0.5               # part du temps où le squelch est ouvert pour juger « signal » (jamais une lecture)
HOLD_WINDOW_S = 1.0
DEFAULT_LEVEL_DB = -24            # seuil du S-mètre (≈ S5) quand le poste ne donne pas son squelch
RETRY_S = 10.0
SCOPE_CENTER, SCOPE_FIXED = 1, 2                  # SPECTRUM_MODE de Hamlib
ZOOM_S = 4.0                                     # zoom sur une station : temps pour reconnaître son mode
ZOOM_SWEEPS = 16                                 # ... ou ce nombre de balayages (IC-7300MK2 : ~4 par seconde)
HOLD_PERIOD_S = 0.2
REF_TARGET, REF_LOW, REF_HIGH = 30, 18, 45      # plancher du bruit visé dans l'échelle du poste (0 à 160)
REF_STEP_DB_PER_UNIT = 0.5                       # approximation de l'échelle : réglage par petites touches, relu
REF_TRIES = 4
SIGNAL_MODES = ("AM", "FM", "LSB", "USB")
EDGE_TOLERANCE_HZ = 1_000                        # bornes relues : arrondies au kHz par le poste
SCAN_SPEED = "fast"                              # vitesse du waterfall pendant le scan (plus de balayages à analyser)
# Cycle du scan guidé (décisions de l'utilisateur du 2026-12-02, lot SC3e) : acquisition large, raies, zoom et
# présentation de chaque station son ouvert, puis nouvelle acquisition
DEFAULT_ACQUIRE_S, MIN_ACQUIRE_S, MAX_ACQUIRE_S = 20, 10, 60
DEFAULT_PRESENT_S, MIN_PRESENT_S, MAX_PRESENT_S = 10, 5, 60
ACQUIRE_SWEEPS = 600                             # balayages gardés pendant une acquisition (3 à 10 par seconde)
ACQUIRE_OCCUPANCY = 0.1                          # sur 20 s, une voix ne parle qu'une partie du temps
NO_SWEEP_S = 5.0                                 # aucun balayage en mode fixe depuis le début de l'acquisition : arrêt
RESUMES = ("resume", "stop")
SOURCES = ("memories", "range")
REASONS_TEXT = {"stop": "STOP", "ptt": "PTT appuyé", "owner_left": "connexion perdue", "local": "action sur le poste",
                "rig": "poste éteint ou liaison perdue", "qsy": "fréquence changée par un opérateur",
                "user": "arrêt demandé", "found": "voix trouvée", "cut": "coupure", "tx": "émission",
                "error": "erreur", "station_stop": "arrêt de la station", "startup": "démarrage de la station"}


def amateur_side(kind: str, channels: bool, usual: str | None) -> str:
    """Bande amateur : une BLU est TOUJOURS sur la bande latérale d'usage (LSB sous 10 MHz, USB au-dessus) ; le côté
    lu sur le zoom ne sert qu'en CB (essai sur 20 m du 2026-12-02 : voix USB vue en LSB, cadran 1,5 kHz trop haut,
    poste basculé en LSB pour la suite)."""
    if not channels and kind in ("USB", "LSB") and usual in ("USB", "LSB"):
        return usual
    return kind


class ScanRunner:
    def __init__(self, ctrl, cfg, memories, state_dir: str | Path, *, clock: Callable[[], float] = time.monotonic,
                 sleep=asyncio.sleep, wall: Callable[[], float] = time.time, spectrum=None):
        self.ctrl, self.cfg, self.memories = ctrl, cfg, memories
        self.spectrum = spectrum                      # SpectrumService (balayages du poste) : scan guidé par le waterfall
        self.path = Path(state_dir) / FILE_NAME
        self.clock, self.sleep, self.wall = clock, sleep, wall
        self.spec = planmod.spec_for(cfg.rig.model)
        # plages fixes + plages de la station (`[scan] ranges`, lot SC6a)
        self.ranges = planmod.usage_ranges(getattr(getattr(cfg, "scan", None), "ranges", ()))
        self.task: asyncio.Task | None = None
        self.owner: str | None = None
        self.origin: dict | None = self._load()       # réglages d'origine (fichier) ; None = rien à remettre
        self.home: dict | None = None                 # fréquence et mode au lancement (bouton « Retour »)
        self._listeners: list[Callable[[dict], None]] = []
        self._state: dict = {"type": "scan", "active": False}
        self._stop_reason: str | None = None
        self._skip = False
        self._lock = asyncio.Lock()
        self._tuner_pending = False                   # coupleur d'origine en marche pas relu remis : émission refusée
        self._zoom = None                             # zoom en cours sur une station (scan guidé, lot SC3b)
        self._window = None                           # balayages en mode fixe du scan guidé en cours
        self._excludes: list[dict] = self._load_excludes()
        self.templates = templatesmod.TemplateStore(self.path.parent)     # modèles de scan nommés (étape 466)

    # ------------------------------------------------------------------ état

    @property
    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    def message(self) -> dict:
        return dict(self._state)

    def status(self) -> dict:
        """Fichier d'état (trx-monitor) : scan en cours, propriétaire, plage, canal."""
        s = self._state
        return {k: s.get(k) for k in ("active", "owner", "range", "phase", "hz", "index", "total", "reason", "source",
                                      "spectrum", "candidates")}

    def add_listener(self, callback: Callable[[dict], None]) -> None:
        self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[dict], None]) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _publish(self, **changes) -> None:
        self._state = {**self._state, **changes}
        message = self.message()
        for callback in list(self._listeners):
            try:
                callback(message)
            except Exception:                              # noqa: BLE001 : un client ne gêne pas les autres
                emit_event(codes.ORT_4018, logger=log, trace=True, erreur="envoi de l'état du scan")

    # ------------------------------------------------------------------ fichier d'origine

    def _load(self) -> dict | None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            emit_event(codes.ORT_5603, logger=log, ecarts=f"fichier de remise en état illisible ({self.path.name})")
            return None
        if not isinstance(data, dict):
            return None
        out = {}
        if isinstance(data.get("tuner"), bool):
            out["tuner"] = data["tuner"]
        for key in ("agc", "scope_mode", "edge_low", "edge_high", "scope_span"):
            if isinstance(data.get(key), int) and not isinstance(data.get(key), bool):
                out[key] = data[key]
        if isinstance(data.get("scope_ref"), (int, float)) and not isinstance(data.get("scope_ref"), bool):
            out["scope_ref"] = float(data["scope_ref"])
        if data.get("scope_speed") in ("fast", "mid", "slow"):
            out["scope_speed"] = data["scope_speed"]
        return out or None

    def _save(self) -> None:
        """Écriture atomique ; fichier effacé quand plus rien n'est à remettre. Lève OSError."""
        if not self.origin:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({**self.origin, "at": self.wall()}), encoding="utf-8")
        tmp.replace(self.path)

    @property
    def pending_restore(self) -> bool:
        return bool(self.origin) and not self.busy

    # ------------------------------------------------------------------ refus d'émission

    async def tx_refusal(self, mode: str | None) -> tuple[str, str] | None:
        """Appelé par PttController avant chaque prise (sous son verrou) : refus tant que le coupleur d'origine en
        marche n'est pas relu remis après un scan."""
        if self._tuner_pending:
            return ("scan_tuner", "Le coupleur du poste coupé pendant le scan n'a pas pu être remis en marche : "
                    "remettez-le en marche au poste avant d'émettre.")
        return None

    # ------------------------------------------------------------------ spectre (scan guidé par le waterfall)

    def spectrum_available(self) -> bool:
        """Balayages du poste reçus et mode / bornes du spectre déclarés réglables par le poste (Hamlib)."""
        if self.spectrum is None or self.spectrum.snapshot().get("state") != "ok":
            return False
        caps = self.ctrl.link.capabilities
        needed = {"SPECTRUM_MODE", "SPECTRUM_EDGE_LOW", "SPECTRUM_EDGE_HIGH"}
        return caps is None or not caps.complete or needed <= set(caps.levels or ())

    # ------------------------------------------------------------------ lancement

    def _check_rig(self) -> None:
        ctrl, state = self.ctrl, self.ctrl.link.state
        if ctrl.snapshot().state != "RX" or not ctrl.rx_settled:
            raise Refused("scan_tx", "scan possible seulement en réception")
        if not state.connected:
            raise Refused("cat_down")
        if state.power == "off":
            raise Refused("rig_off", "poste éteint")
        if ctrl.local.active():
            raise Refused("scan_local", "poste utilisé sur place")

    async def start(self, client_id: str, params: dict) -> dict:
        """Lance le scan en tâche de fond ; renvoie le plan (plage, canaux, avertissement). Refused si impossible."""
        async with self._lock:
            if self.busy:
                raise Refused("scan_busy", f"scan déjà en cours ({self.owner})")
            if self.origin:
                await self._restore("startup")             # reste d'un plantage : remis d'abord
            self._check_rig()
            client = self.ctrl.link.client
            freq = await client.get_frequency()
            mode, passband = await client.get_mode()
            try:
                if params.get("low_hz") is not None:        # plage choisie (modèle de scan) : dans UNE bande
                    rng = planmod.custom_range(params["low_hz"], params["high_hz"], self.spec, self.ranges)
                else:
                    rng = planmod.apply_zone(planmod.scan_range(freq, self.spec, self.ranges), params.get("zone"))
                source = params.get("source", "memories")
                if source == "memories":
                    items = planmod.memory_channels(self.memories.list() if self.memories else [], rng,
                                                    bool(params.get("favorites_only", False)))
                    channels = [{"hz": int(m["hz"]), "mode": m["mode"], "name": m["name"]} for m in items]
                else:
                    step = params.get("step_hz") or planmod.default_step(rng)
                    channels = [{"hz": f} for f in planmod.range_channels(rng, freq, step)]
            except planmod.ScanPlanError as exc:
                raise Refused(exc.code, str(exc)) from exc
            if len(channels) < 2:
                raise Refused("scan_no_channels", f"moins de 2 canaux dans la plage {rng.name}")
            use_spectrum = bool(params.get("spectrum")) and source == "range"
            if use_spectrum and not self.spectrum_available():
                raise Refused("scan_spectrum", "spectre du poste indisponible : scan avec un pas seulement")
            dwell = min(MAX_DWELL_MS, max(MIN_DWELL_MS, int(params.get("dwell_ms") or DEFAULT_DWELL_MS))) / 1000
            hang = min(MAX_HANG_S, max(0.0, float(params.get("hang_s", DEFAULT_HANG_S))))
            resume = params.get("resume", "resume")
            info = {"range": {"name": rng.name, "low_hz": rng.low_hz, "high_hz": rng.high_hz}, "source": source,
                    "total": len(channels), "step_hz": params.get("step_hz") or (planmod.default_step(rng)
                                                                                if source == "range" else None),
                    "sideband": planmod.sideband_warning(rng, freq, mode), "dwell_ms": int(dwell * 1000),
                    "hang_s": hang, "resume": resume, "spectrum": use_spectrum, "zone": params.get("zone")}
            self.home = {"hz": freq, "mode": mode, "passband": passband}
            self.owner, self._stop_reason, self._skip = client_id, None, False
            self._publish(type="scan", active=True, owner=client_id, phase="preparing", index=None, hz=None,
                          reason=None, differences=[], name=None, heard=[], **info)
            window = detectmod.SweepWindow(rng.low_hz, rng.high_hz) if use_spectrum else None
            acquire = min(MAX_ACQUIRE_S, max(MIN_ACQUIRE_S, int(params.get("acquire_s") or DEFAULT_ACQUIRE_S)))
            present = min(MAX_PRESENT_S, max(MIN_PRESENT_S, int(params.get("present_s") or DEFAULT_PRESENT_S)))
            self._heard: dict[int, dict] = {}            # stations entendues de CE scan (demande du 2026-12-02)
            self._heard_seq = 0
            self._modes = tuple(params.get("modes") or SIGNAL_MODES)   # modes cherchés (modèle de scan)
            self._guide = {"step": info["step_hz"] or planmod.default_step(rng), "channels": planmod.channelized(rng),
                           "usual": planmod.usual_mode(rng, freq), "acquire_s": acquire, "present_s": present,
                           "windows": planmod.scan_windows(rng), "range": rng}
            if use_spectrum:
                self._publish(acquire_s=acquire, present_s=present)
                info.update(acquire_s=acquire, present_s=present, windows=len(self._guide["windows"]))
            self.task = asyncio.get_running_loop().create_task(
                self._run(client_id, channels, mode, dwell, hang, resume, window, freq))
            emit_event(codes.ORT_5601, logger=log, client=client_id, plage=rng.name, canaux=len(channels),
                       source="mémoires" if source == "memories" else
                       f"pas de {info['step_hz']} Hz" + (", guidé par le waterfall" if use_spectrum else ""))
            return info

    # ------------------------------------------------------------------ arrêt

    async def stop(self, reason: str, by: str | None = None) -> None:
        """Arrête le scan et attend la remise en état (coupleur, CAG relus). Idempotent, ne lève jamais."""
        task = self.task
        if task is None or task.done():
            return
        if self._stop_reason is None:
            self._stop_reason = reason
        try:
            await asyncio.wait_for(asyncio.shield(task), 10)
        except Exception:                                  # noqa: BLE001 : la tâche finit seule
            pass

    def skip(self) -> None:
        self._skip = True

    async def go_home(self) -> dict:
        """« Retour » : fréquence et mode du lancement (scan arrêté)."""
        if self.busy:
            raise Refused("scan_busy", "arrêtez d'abord le scan")
        if self.home is None:
            raise Refused("scan_no_home", "aucune fréquence de départ")
        mode, _ = await self.ctrl.link.client.get_mode()
        if mode != self.home["mode"]:
            await self.ctrl.set_mode(self.home["mode"], 0)
        await self.ctrl.set_frequency(self.home["hz"])
        return dict(self.home)

    def _why_stop(self, epoch: int, expected_hz: int | None) -> str | None:
        if self._stop_reason:
            return self._stop_reason
        ctrl, state = self.ctrl, self.ctrl.link.state
        if ctrl.epoch != epoch:
            return "cut"
        if ctrl.snapshot().state != "RX":
            return "tx"
        if not state.connected or state.power == "off":
            return "rig"
        if ctrl.local.active():
            return "local"
        return None                     # QSY d'un autre opérateur : arrêté par la session (SCAN_BLOCKED)

    # ------------------------------------------------------------------ déroulé

    async def _signal(self) -> bool | None:
        """Squelch ouvert (poste) ou S-mètre au-dessus du seuil ; None = illisible."""
        client, source = self.ctrl.link.client, self.ctrl.spec.squelch.source
        try:
            if source == "dcd":
                return await client.get_dcd()
            if source == "busy":
                return self.ctrl.link.state.dcd
            level = await client.get_level("STRENGTH")
            return float(level) >= DEFAULT_LEVEL_DB
        except Exception:                                  # noqa: BLE001 : lecture manquée
            return None

    async def _open_fraction(self, seconds: float, epoch: int, hz: int) -> float | None:
        start, reads, opened = self.clock(), 0, 0
        while self.clock() - start < seconds:
            if self._why_stop(epoch, hz) or self._skip:
                return None
            value = await self._signal()
            if value is not None:
                reads += 1
                opened += bool(value)
            await self.sleep(READ_PERIOD_S)
        return opened / reads if reads else 0.0

    async def _read_float(self, name: str) -> float | None:
        try:
            return float(await self.ctrl.link.client.get_level(name))
        except Exception:                                  # noqa: BLE001
            return None

    async def _tune_ref(self, window, epoch: int) -> None:
        """REF du spectre réglée pour poser le bruit de fond bas dans l'échelle du poste (raies des stations visibles
        au-dessus du QRM, sans saturer) ; remise à l'arrêt (origine). Jamais d'exception."""
        ref = await self._read_float("SPECTRUM_REF")
        if ref is None:
            return
        gain, before = REF_STEP_DB_PER_UNIT, None
        for _ in range(REF_TRIES):
            window.clear()
            start = self.clock()
            while len(window.sweeps) < 6 and self.clock() - start < 3.0:
                if self._why_stop(epoch, None) is not None:
                    return
                await self.sleep(READ_PERIOD_S)
            floor = window.floor()
            if floor is None or REF_LOW <= floor <= REF_HIGH:
                return
            if before is not None and abs(floor - REF_TARGET) > abs(before - REF_TARGET):
                gain = -gain                                # le poste réagit dans l'autre sens : on inverse
            before = floor
            new = max(-20.0, min(20.0, round((ref + (REF_TARGET - floor) * gain) * 2) / 2))
            if new == ref:
                return
            try:
                await self.ctrl.set_scope_level("SPECTRUM_REF", new)
            except Exception:                              # noqa: BLE001
                return
            ref = new
            self._publish(scope_ref=ref)

    async def _set_edges(self, low: int, high: int) -> None:
        """Bornes du mode fixe : le poste refuse une borne basse au-dessus de la borne haute en place (essai du
        2026-12-02, RPRT -9 en passant à la fenêtre 2/2 de la CB) : la haute d'abord quand on monte."""
        current_high = await self._read_int("SPECTRUM_EDGE_HIGH")
        if current_high is not None and low >= current_high:
            await self.ctrl.set_scope_level("SPECTRUM_EDGE_HIGH", high)
            await self.ctrl.set_scope_level("SPECTRUM_EDGE_LOW", low)
        else:
            await self.ctrl.set_scope_level("SPECTRUM_EDGE_LOW", low)
            await self.ctrl.set_scope_level("SPECTRUM_EDGE_HIGH", high)

    async def _set_speed(self, name: str) -> None:
        """Vitesse du waterfall par le port B (relue par son nom) ; jamais d'exception."""
        if self.spectrum is None or not hasattr(self.spectrum, "set_setting"):
            return
        try:
            await self.spectrum.set_setting("speed", name)
        except Exception:                                  # noqa: BLE001
            pass

    async def _edges_are(self, low: int, high: int) -> bool:
        lo, hi = await self._read_int("SPECTRUM_EDGE_LOW"), await self._read_int("SPECTRUM_EDGE_HIGH")
        return (lo is not None and hi is not None and abs(lo - low) <= EDGE_TOLERANCE_HZ
                and abs(hi - high) <= EDGE_TOLERANCE_HZ)

    async def _read_int(self, name: str) -> int | None:
        try:
            return int(round(float(await self.ctrl.link.client.get_level(name))))
        except Exception:                                  # noqa: BLE001
            return None

    async def _prepare(self, mode: str, window=None) -> tuple[float, bool]:
        """Coupleur coupé, CAG en FAST, spectre en FIXE sur la plage (scan guidé), origines sur disque AVANT d'écrire.
        Renvoie (temps de retombée, spectre réglé)."""
        client, origin = self.ctrl.link.client, {}
        try:
            tuner = bool(await client.get_func("TUNER"))
        except RigError:
            tuner = None                                   # poste sans coupleur lisible : rien à couper
        agc = None
        if mode not in NO_AGC_MODES:
            try:
                agc = int(round(float(await client.get_level("AGC"))))
            except Exception:                              # noqa: BLE001
                agc = None
        if tuner:
            origin["tuner"] = True
        if agc not in (None, 0, AGC_FAST):
            origin["agc"] = agc
        scope = None
        if window is not None:
            scope = {"scope_mode": await self._read_int("SPECTRUM_MODE"),
                     "edge_low": await self._read_int("SPECTRUM_EDGE_LOW"),
                     "edge_high": await self._read_int("SPECTRUM_EDGE_HIGH"),
                     "scope_span": await self._read_int("SPECTRUM_SPAN")}
            ref = await self._read_float("SPECTRUM_REF")
            if None in scope.values():
                scope = None                               # spectre illisible : scan guidé impossible
            else:
                origin.update(scope)
                if ref is not None:
                    origin["scope_ref"] = ref
                speed = (self.spectrum.snapshot().get("settings") or {}).get("speed") if self.spectrum else None
                if isinstance(speed, str) and speed != SCAN_SPEED:
                    origin["scope_speed"] = speed
        self.origin = origin or None
        try:
            self._save()
        except OSError as exc:
            self.origin = None
            raise Refused("scan_file", f"réglages d'origine impossibles à enregistrer ({exc})") from exc
        if tuner:
            await self.ctrl.set_function("TUNER", False)
            if await client.get_func("TUNER"):
                raise Refused("scan_tuner", "coupleur pas relu coupé")
        fast = agc in (None, AGC_FAST) and mode not in NO_AGC_MODES
        if "agc" in origin:
            try:
                await self.ctrl.set_level("AGC", AGC_FAST)
                fast = int(round(float(await client.get_level("AGC")))) == AGC_FAST
            except Exception:                              # noqa: BLE001 : CAG lent gardé, scan plus lent
                fast = False
        settle = SETTLE_FAST_S if fast or mode in NO_AGC_MODES else SETTLE_SLOW_S
        if scope is None:
            return settle, False
        try:
            window.low_hz = -(-window.low_hz // 1000) * 1000      # au kHz, comme le poste (essai du 2026-12-02 sur 20 m)
            window.high_hz = window.high_hz // 1000 * 1000
            await self._set_edges(window.low_hz, window.high_hz)
            await self.ctrl.set_scope_level("SPECTRUM_MODE", SCOPE_FIXED)
            ok = (await self._read_int("SPECTRUM_MODE") == SCOPE_FIXED
                  and await self._edges_are(window.low_hz, window.high_hz))
        except Exception:                                  # noqa: BLE001 : poste qui refuse ces bornes
            ok = False
        if ok and "scope_speed" in origin:
            await self._set_speed(SCAN_SPEED)              # plus de balayages pour reconnaître les raies
        if not ok:
            emit_event(codes.ORT_5603, logger=log, ecarts="spectre du poste pas réglé en mode fixe sur la plage : "
                                                          "scan guidé arrêté")
        return settle, ok

    async def _visit(self, ch: dict, index, epoch: int, settle: float, dwell: float, hang: float,
                     resume: str, state: dict) -> str | None:
        """Un canal : QSY, retombée, écoute. « found » = rester sur le signal, « again » = raison d'arrêt à relire."""
        if ch.get("mode") and ch["mode"] != state["mode"]:
            await self.ctrl.set_mode(ch["mode"], 0)
            state["mode"] = ch["mode"]
        await self.ctrl.set_frequency(ch["hz"])
        state["hz"] = ch["hz"]
        self._publish(phase="searching", index=index, hz=ch["hz"], name=ch.get("name"))
        await self.sleep(settle)
        frac = await self._open_fraction(dwell, epoch, ch["hz"])
        if frac is None and self._skip:
            self._skip = False
            return None
        if frac is None:
            return "again"
        if frac >= OPEN_FRACTION:
            self._publish(phase="listening")
            found = await self._hold(epoch, ch["hz"], hang)
            if found is None:
                return "again"
            if resume == "stop":
                return "found"
        return None

    def _log_zoom(self, hz: int, zoom, kind: str | None, mode: str) -> None:
        """Verdict de chaque raie au journal, et le zoom lui-même dans `scan-zoom.jsonl` (derniers ZOOM_LOG_MAX) pour
        régler la reconnaissance sur les signaux réels de l'opérateur (essai du 2026-12-02 : voix non reconnues).
        Jamais d'exception ; aucun son, seulement les points du waterfall."""
        try:
            log.info("scan guidé : %.3f kHz, %d balayages, verdict %s (mode %s, décalage %d Hz)", hz / 1000,
                     len(zoom.sweeps), kind or "ambigu", mode, zoom.offset_hz)
            path = self.path.parent / ZOOM_LOG
            record = json.dumps({"at": self.wall(), "hz": hz, "mode": mode, "kind": kind, "offset_hz": zoom.offset_hz,
                                 "span_hz": zoom.span_hz, "channels": getattr(self, "_guide", {}).get("channels"),
                                 "sweeps": zoom.recent()}, separators=(",", ":"))
            lines = path.read_text(encoding="utf-8").splitlines()[-(ZOOM_LOG_MAX - 1):] if path.exists() else []
            path.write_text("\n".join(lines + [record]) + "\n", encoding="utf-8")
        except Exception:                                  # noqa: BLE001 : un diagnostic ne gêne jamais le scan
            pass

    async def _guided_cycle(self, epoch: int, state: dict, resume: str) -> str | None:
        """Un cycle (décisions de l'utilisateur du 2026-12-02) : pour chaque fenêtre de la plage, acquisition LARGE du
        waterfall (son coupé), raies repérées, puis chaque station zoomée, reconnue et présentée son ouvert ; « found »
        (rester), « again » (arrêt à relire), « scan_spectrum » (waterfall muet), None (cycle fini : on recommence)."""
        guide = getattr(self, "_guide", {})
        windows = guide.get("windows")
        if not windows:
            return "scan_spectrum"                           # aucune portion de phonie dans la plage
        acquire = guide.get("acquire_s", DEFAULT_ACQUIRE_S)
        for w_index, (low, high) in enumerate(windows):
            if self._why_stop(epoch, None) is not None:
                return "again"
            window = detectmod.SweepWindow(low, high, maxlen=ACQUIRE_SWEEPS)
            self._window = window
            await self._set_edges(low, high)
            await self.ctrl.set_scope_level("SPECTRUM_MODE", SCOPE_FIXED)
            if not getattr(self, "_ref_tuned", False):
                self._ref_tuned = True
                await self._tune_ref(window, epoch)
                window.clear()
            start, shown = self.clock(), -1
            while self.clock() - start < acquire:          # acquisition : aucun QSY, son coupé côté client
                if self._why_stop(epoch, None) is not None:
                    return "again"
                if window.last_at is None and self.clock() - start >= NO_SWEEP_S:
                    emit_event(codes.ORT_5603, logger=log, ecarts=(
                        f"waterfall du poste inutilisable pour le scan guidé ({window.received} balayages reçus"
                        + (f", dernier refusé : {window.refused}" if window.refused else "") + ") : scan arrêté"))
                    return "scan_spectrum"
                done = int(self.clock() - start)
                if done != shown:
                    shown = done
                    self._publish(phase="acquiring", acquired_s=done, window_index=w_index, windows=len(windows),
                                  hz=None, index=None, signal_mode=None)
                await self.sleep(0.25)
            stations = window.stations(guide.get("usual") or state["mode"], guide.get("step", 100),
                                       guide.get("channels", False), ACQUIRE_OCCUPANCY)
            rng = guide.get("range")
            stations = [s for s in stations if rng is None or planmod.voice_ok(rng, s.hz)]   # hors phonie : jamais
            order = detectmod.visit_order(stations, state["hz"])
            self._note_acquisition(low, high, order)
            self._publish(candidates=len(order), heard=self.heard_list())
            self._window = None                              # les balayages du zoom ne remplissent plus la fenêtre
            for n, hz in enumerate(order):
                outcome = await self._visit_guided(hz, n, epoch, 0.0, resume, state)
                if outcome is not None:
                    return outcome
        return None

    # ------------------------------------------------------------------ fréquences sautées

    def _load_excludes(self) -> list[dict]:
        try:
            data = json.loads((self.path.parent / EXCLUDE_FILE).read_text(encoding="utf-8"))
            items = data.get("items", []) if isinstance(data, dict) else []
            return [{"hz": int(e["hz"]), "mode": str(e["mode"])[:16]} for e in items
                    if isinstance(e, dict) and isinstance(e.get("hz"), int) and isinstance(e.get("mode"), str)][:EXCLUDE_MAX]
        except (OSError, ValueError, TypeError, KeyError):
            return []

    def excludes(self) -> list[dict]:
        return sorted((dict(e) for e in self._excludes), key=lambda e: e["hz"])

    def template_save(self, data: dict, replace: bool) -> list[dict]:
        try:
            items = self.templates.save(data, replace)
        except templatesmod.TemplateError as exc:
            raise Refused(exc.code, str(exc)) from exc
        self._publish(templates=items)
        return items

    def template_delete(self, name: str) -> list[dict]:
        items = self.templates.delete(name)
        self._publish(templates=items)
        return items

    def _save_excludes(self) -> None:
        path = self.path.parent / EXCLUDE_FILE
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"items": self._excludes}, indent=1), encoding="utf-8")
        os.replace(tmp, path)
        self._publish(excludes=self.excludes())

    def excluded(self, hz: int, mode: str | None) -> bool:
        return any(abs(hz - e["hz"]) < EXCLUDE_TOL_HZ and e["mode"] == mode for e in self._excludes)

    def exclude_add(self, hz: int, mode: str) -> list[dict]:
        """Ajoute une fréquence / un mode à sauter (jamais présentée par le scan guidé) ; Refused si la liste est pleine."""
        if not self.excluded(hz, mode):
            if len(self._excludes) >= EXCLUDE_MAX:
                raise Refused("scan_too_many", f"{EXCLUDE_MAX} fréquences sautées au plus")
            self._excludes.append({"hz": int(hz), "mode": mode})
            self._save_excludes()
        return self.excludes()

    def exclude_remove(self, hz: int, mode: str) -> list[dict]:
        before = len(self._excludes)
        self._excludes = [e for e in self._excludes if not (abs(hz - e["hz"]) < EXCLUDE_TOL_HZ and e["mode"] == mode)]
        if len(self._excludes) != before:
            self._save_excludes()
        return self.excludes()

    def _note_acquisition(self, low: int, high: int, seen: list[int]) -> None:
        """Acquisition de la fenêtre [low, high] : chaque raie compte une fois de plus ; celles de la liste qui n'y sont
        plus passent « anciennes » (affichées plus bas, en grisé)."""
        heard = getattr(self, "_heard", None)
        if heard is None:
            return
        for hz in seen:
            entry = heard.setdefault(hz, {"hz": hz, "dial_hz": hz, "mode": None, "s_db": None, "seen": 0,
                                          "presented": False, "at": 0})
            entry["seen"] += 1
        for key, entry in heard.items():
            if low <= key <= high:
                entry["fresh"] = key in seen

    def _note_presented(self, key: int, dial_hz: int, mode: str, s_db: float | None) -> None:
        entry = getattr(self, "_heard", {}).get(key)
        if entry is None:
            return
        self._heard_seq += 1
        entry.update(dial_hz=dial_hz, mode=mode, presented=True, at=self._heard_seq, fresh=True)
        if s_db is not None:
            entry["s_db"] = s_db

    def heard_list(self) -> list[dict]:
        """Stations présentées pendant ce scan : celles de la dernière acquisition d'abord (la plus récente en tête),
        puis les anciennes ; étoiles selon le nombre d'acquisitions où elles ont été vues (HEARD_STARS)."""
        entries = [e for e in getattr(self, "_heard", {}).values() if e["presented"]]
        entries.sort(key=lambda e: (not e.get("fresh", False), -e["at"]))
        return [{"hz": e["dial_hz"], "mode": e["mode"], "s_db": e["s_db"], "seen": e["seen"],
                 "stars": sum(e["seen"] >= n for n in HEARD_STARS), "fresh": bool(e.get("fresh", False))}
                for e in entries[:HEARD_MAX]]

    async def _strength(self) -> float | None:
        try:
            return float(await self.ctrl.link.client.get_strength())
        except Exception:                                  # noqa: BLE001 : S-mètre absent ou illisible : sans
            return None

    async def _visit_guided(self, hz: int, index, epoch: int, hang: float, resume: str, state: dict) -> str | None:
        """Scan guidé (lot SC3b) : QSY, zoom sur la station, mode reconnu d'après la forme du signal, puis maintien et
        reprise jugés sur le WATERFALL SEUL (plus de squelch). « found » = rester ; « again » = arrêt à relire ; None =
        station suivante (CW, numérique étroit, plus rien, Passer, fin de l'attente)."""
        guide = getattr(self, "_guide", {})
        key = hz                                           # raie de l'acquisition (clé de la liste des stations entendues)
        await self.ctrl.set_frequency(hz)
        state["hz"] = hz
        self._publish(phase="identifying", index=index, hz=hz, name=None, signal_mode=None)
        zoom = detectmod.ZoomWindow(hz)
        self._zoom = zoom
        try:
            await self.ctrl.set_scope_level("SPECTRUM_SPAN", detectmod.ZOOM_SPAN_HZ)
            await self.ctrl.set_scope_level("SPECTRUM_MODE", SCOPE_CENTER)
            start = self.clock()
            while self.clock() - start < ZOOM_S and len(zoom.sweeps) < ZOOM_SWEEPS:    # son coupé : analyse
                if self._why_stop(epoch, None) is not None:
                    return "again"
                if self._skip:
                    self._skip = False
                    return None
                await self.sleep(READ_PERIOD_S)
            kind = zoom.classify(guide.get("channels", False))
            self._log_zoom(hz, zoom, kind, state["mode"])
            if len(zoom.sweeps) < detectmod.ZOOM_MIN_SWEEPS:
                return None                                 # trop peu vu : station suivante
            if kind not in SIGNAL_MODES:
                return None                                 # CW, porteuse, numérique, QRM, ambigu : jamais présentée
            kind = amateur_side(kind, guide.get("channels", False), guide.get("usual"))
            if kind not in getattr(self, "_modes", SIGNAL_MODES):
                log.info("scan guidé : %.3f kHz en %s sautée (mode non cherché)", hz / 1000, kind)
                return None
            target = kind if kind in SIGNAL_MODES else (guide.get("usual") or state["mode"])
            if target != state["mode"]:
                await self.ctrl.set_mode(target, 0)
                state["mode"] = target
            if not guide.get("channels"):                    # bande amateur : porteuse de la BLU recalée par le zoom
                shift = zoom.refine(kind, guide.get("step", 1000))
                if shift and abs(shift) <= 3_000:
                    hz += shift
                    await self.ctrl.set_frequency(hz)
                    state["hz"] = hz
                    self._publish(hz=hz)
            if self.excluded(hz, kind) or self.excluded(key, kind):
                log.info("scan guidé : %.3f kHz en %s sautée (liste des fréquences sautées)", hz / 1000, kind)
                return None
            log.info("scan guidé : station présentée sur %.3f kHz en %s", hz / 1000, kind)
            if resume == "stop":
                self._publish(phase="listening", signal_mode=kind)
                return "found"                              # « rester sur la première station »
            present = guide.get("present_s", DEFAULT_PRESENT_S)
            self._note_presented(key, hz, kind, await self._strength())
            self._publish(phase="listening", signal_mode=kind, present_left=present, heard=self.heard_list())
            start, best = self.clock(), None
            while self.clock() - start < present:           # présentée son ouvert ; Rester = scan_stop, Passer = suivante
                if self._why_stop(epoch, None) is not None:
                    return "again"
                if self._skip:
                    self._skip = False
                    return None
                left = max(0, int(round(present - (self.clock() - start))))
                if left != self._state.get("present_left"):
                    s_db = await self._strength()               # S-mètre le plus fort de la présentation
                    if s_db is not None and (best is None or s_db > best):
                        best = s_db
                        self._note_presented(key, hz, kind, best)
                        self._publish(present_left=left, heard=self.heard_list())
                    else:
                        self._publish(present_left=left)
                await self.sleep(HOLD_PERIOD_S)
            return None
        finally:
            self._zoom = None

    async def _run(self, client_id: str, channels: list[dict], mode: str, dwell: float, hang: float,
                   resume: str, window=None, freq: int = 0) -> None:
        reason, epoch, listener = "error", self.ctrl.epoch, None
        try:
            settle, guided = await self._prepare(mode, window)
            if window is not None and not guided:
                reason = "scan_spectrum"                    # spectre pas réglé en mode fixe : pas de scan à l'aveugle
                return
            if guided:
                self._window = window
                self._ref_tuned = True

                def listener(sw):
                    if self._window is not None:
                        self._window.add(sw.mode, sw.f1_hz, sw.f2_hz, sw.points, self.clock())
                    if self._zoom is not None:
                        self._zoom.add(sw.mode, sw.f1_hz, sw.points, self.clock())
                self.spectrum.add_listener(listener)
                await self._tune_ref(window, epoch)
            else:
                window = None
                if self._state.get("spectrum"):
                    self._publish(spectrum=False)           # spectre pas réglé : scan avec un pas
            state, index, started = {"mode": mode, "hz": freq}, 0, self.clock()
            usual = getattr(self, "_guide", {}).get("usual")
            if window is not None and usual and mode in ("USB", "LSB") and mode != usual:
                await self.ctrl.set_mode(usual, 0)            # l'analyse commence par la BLU d'usage de la bande
                state["mode"] = usual
            while True:
                if (why := self._why_stop(epoch, None)) is not None:
                    reason = why
                    break
                if window is not None:
                    outcome = await self._guided_cycle(epoch, state, resume)
                    if outcome == "scan_spectrum":
                        reason = "scan_spectrum"
                        break
                    if outcome == "found":
                        reason = "found"
                        break
                    continue
                outcome = await self._visit(channels[index], index, epoch, settle, dwell, hang, resume, state)
                if outcome is None:
                    index = (index + 1) % len(channels)
                if outcome == "found":
                    reason = "found"
                    break
        except Refused as exc:
            reason = exc.reason
        except asyncio.CancelledError:
            reason = "station_stop"
            raise
        except Exception as exc:                            # noqa: BLE001
            emit_event(codes.ORT_5603, logger=log, trace=True, ecarts=f"scan interrompu par une erreur : {exc}")
            reason = "error"
        finally:
            self._window = None
            if listener is not None and self.spectrum is not None:
                try:
                    self.spectrum.remove_listener(listener)
                except Exception:                           # noqa: BLE001
                    pass
            await self._finish(client_id, reason)

    async def _hold(self, epoch: int, hz: int, hang: float) -> bool | None:
        """Signal entendu : on reste tant que le squelch s'ouvre, puis `hang` secondes après. None = arrêt ou
        « Passer »."""
        last_open = self.clock()
        while True:
            frac = await self._open_fraction(HOLD_WINDOW_S, epoch, hz)
            if frac is None:
                if self._skip:
                    self._skip = False
                    return False
                return None
            if frac > 0:
                last_open = self.clock()
                self._publish(phase="listening")
            elif self.clock() - last_open >= hang:
                return True
            else:
                self._publish(phase="pause")

    async def _finish(self, client_id: str, reason: str) -> None:
        differences = await self._restore(reason)
        self.owner = None
        self._publish(active=False, owner=None, phase="stopped", reason=reason, differences=differences)
        emit_event(codes.ORT_5602, logger=log, client=client_id, raison=REASONS_TEXT.get(reason, reason))

    # ------------------------------------------------------------------ remise en état

    async def _restore(self, reason: str) -> list[str]:
        """Coupleur et CAG d'origine remis et relus ; renvoie les écarts lisibles. Jamais d'exception."""
        if not self.origin:
            self._tuner_pending = False
            return []
        client, diffs, left = self.ctrl.link.client, [], dict(self.origin)
        for _ in range(60):                                 # RX confirmé (coupure en cours ?) avant d'écrire
            if self.ctrl.rx_settled:
                break
            await self.sleep(0.05)
        try:
            mode_now, _ = await client.get_mode()
        except Exception:                                  # noqa: BLE001
            mode_now = None
        if "agc" in left and mode_now in NO_AGC_MODES:
            pass                                            # pas de CAG en FM : remis dès que le poste en sort (run)
        elif "agc" in left:
            try:
                await self.ctrl.set_level("AGC", left["agc"])
                if int(round(float(await client.get_level("AGC")))) == left["agc"]:
                    left.pop("agc")
            except Exception as exc:                        # noqa: BLE001
                diffs.append(f"CAG non remis ({exc})")
        if "scope_mode" in left:
            try:                                            # bornes d'abord (gardées par le poste), puis le mode
                await self._set_edges(left["edge_low"], left["edge_high"])
                if left.get("scope_span"):
                    await self.ctrl.set_scope_level("SPECTRUM_SPAN", left["scope_span"])
                if left.get("scope_ref") is not None:
                    await self.ctrl.set_scope_level("SPECTRUM_REF", left["scope_ref"])
                if left.get("scope_speed"):
                    await self._set_speed(left["scope_speed"])
                await self.ctrl.set_scope_level("SPECTRUM_MODE", left["scope_mode"])
                if (await self._read_int("SPECTRUM_MODE") == left["scope_mode"]
                        and await self._edges_are(left["edge_low"], left["edge_high"])):
                    for key in ("scope_mode", "edge_low", "edge_high", "scope_span", "scope_ref", "scope_speed"):
                        left.pop(key, None)
            except Exception as exc:                        # noqa: BLE001
                diffs.append(f"spectre non remis ({exc})")
        if left.get("tuner"):
            try:
                await self.ctrl.set_function("TUNER", True)
                if await client.get_func("TUNER"):
                    left.pop("tuner")
            except Exception as exc:                        # noqa: BLE001
                diffs.append(f"coupleur non remis ({exc})")
        if "agc" in left and mode_now not in NO_AGC_MODES and not any(d.startswith("CAG") for d in diffs):
            diffs.append("CAG relu différent")
        if left.get("tuner") and not any(d.startswith("coupleur") for d in diffs):
            diffs.append("coupleur relu coupé")
        if "scope_mode" in left and not any(d.startswith("spectre") for d in diffs):
            diffs.append("spectre relu différent")
        self.origin = left or None
        self._tuner_pending = bool(left.get("tuner"))
        try:
            self._save()
        except OSError:
            diffs.append("fichier de remise en état non mis à jour")
        if diffs:
            emit_event(codes.ORT_5603, logger=log,
                       ecarts=f"{', '.join(diffs)} ({REASONS_TEXT.get(reason, reason)})")
        return diffs

    async def run(self, stop: asyncio.Event) -> None:
        """Remise en état restée en attente (plantage, poste éteint) : réessayée toutes les RETRY_S."""
        while not stop.is_set():
            if self.origin and not self.busy:
                state = self.ctrl.link.state
                if state.connected and state.power != "off" and self.ctrl.rx_settled:
                    async with self._lock:
                        if self.origin and not self.busy:
                            await self._restore("startup")
            try:
                await asyncio.wait_for(stop.wait(), RETRY_S)
            except asyncio.TimeoutError:
                pass
