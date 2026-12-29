# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""PttController : le SEUL composant autorisé à commander le PTT.

Principes (voir CLAUDE.md, « Règles de sécurité d'émission ») :
  * Toggle uniquement. L'état (RX / KEYING / TX / UNKEYING) appartient au serveur.
  * Couper est toujours permis et jamais refusé : n'importe quel client peut couper.
  * Prendre l'émission exige : client connu, liaison CAT active, fréquence d'ÉMISSION LUE À
    L'INSTANT dans une bande autorisée (en split : celle de l'autre VFO ; avec le ΔTX / XIT : décalée ;
    un split ou un XIT que le poste déclare mais qui ne se relit pas => refus), poste pas déjà en émission, PTT relisible,
    aucun défaut verrouillé, pas de coupure en cours, pas dans le délai anti-rebond.
  * Pendant l'émission : TOT (avec avertissement), heartbeat du client propriétaire,
    surveillance de la liaison CAT, et relecture périodique du poste (changement de
    fréquence, de split ou de ΔTX, ou PTT retombé => coupure).
  * Température du poste (thermal.py) : au second seuil, émission à distance coupée et refusée.
  * Changer fréquence ou mode est REFUSÉ tant que l'état n'est pas RX confirmé.
  * Le micro (porte audio) est coupé AVANT d'envoyer « PTT off ».
  * Bips de fin (gateway/audio/beeps.py), désactivés par défaut : roger bip quand le PROPRIÉTAIRE relâche
    lui-même ; bip de liaison perdue quand le terminal ne répond plus (battement, connexion fermée) —
    EXCEPTION assumée au retour RX immédiat (décision de l'utilisateur). Seulement depuis TX confirmé,
    jamais pour une autre coupure, durée bornée (TAIL_MAX_WAIT_S) ; toute coupure pendant le bip
    (STOP, autre client, TOT...) l'interrompt net et coupe aussitôt.
  * SELCALL (docs/selcall-cahier-des-charges.md, exception ÉTENDUE par l'utilisateur le 2026-10-29) : trame de fin
    à la place du roger bip, mêmes règles (seulement relâché par son propriétaire depuis TX confirmé, micro fermé avant,
    toute coupure l'interrompt), attente bornée à sa durée + 0,6 s, et seulement si le TOT la contient. Appel manuel
    (`send_selcall`) : prise d'émission NORMALE (mêmes vérifications que `toggle`), porte du micro gardée FERMÉE, la trame
    N fois, puis retour en RX ; battements, TOT et surveillance du poste restent actifs, toute coupure l'interrompt.
  * Étalonnage numérique (`send_station_tone`, lot N2) : même chemin que l'appel SELCALL manuel (prise NORMALE, micro
    du client FERMÉ, tonalité de la station, toute coupure l'interrompt), sans le blocage du PTT de phonie.
  * Le retour en RX est insistant : on réessaie jusqu'à confirmation par relecture.
    L'état n'affiche RX qu'une fois le retour confirmé. Si cela échoue au-delà du
    délai, un défaut `unkey_failed` est verrouillé, PENDANT une émission seulement (effacé seul après fault_clear_s de réception relue, étape 418), et le
    superviseur autonome prend le relais.
"""
from __future__ import annotations

import asyncio
import contextlib
import enum
import logging
import math
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass

from ...config import Config
from ...errors import codes
from ...errors.emit import by_machine, emit_event
from ..cat import CatConnectionError, CatLink, CatProtocolError, RigError, RigState
from ..cat.client import RIG_ENAVAIL, RIG_ENIMPL
from ... import rigspec
from .local import LocalPresence, panel_of
from .thermal import ThermalGuard

log = logging.getLogger(__name__)

_CAT_ERRORS = (CatConnectionError, CatProtocolError, RigError, OSError)
TAIL_MAX_WAIT_S = 1.2      # bip de fin : 0,6 s de son au plus + marge ; au-delà, on coupe quoi qu'il arrive
TAIL_SELCALL_MAX_S = 4.5   # trame SELCALL de fin (8 chiffres : 3,7 s) + marge : plafond absolu


class PttState(str, enum.Enum):
    RX = "RX"
    KEYING = "KEYING"      # prise d'émission en cours (à afficher comme émission)
    TX = "TX"
    UNKEYING = "UNKEYING"  # coupure demandée, pas encore confirmée (à afficher comme émission)


class Refused(Exception):
    """Une demande est refusée. `reason` est un code stable, utilisable par les clients."""

    def __init__(self, reason: str, detail: str = ""):
        self.reason = reason
        super().__init__(reason + (f" : {detail}" if detail else ""))


@dataclass
class PttLimits:
    tot_s: float = 90.0
    warn_before_s: float = 10.0
    tot_ceiling_s: float = 120.0       # plafond du TOT (station.toml) : jamais dépassé, même par un TOT réservé (SSTV)
    heartbeat_timeout_s: float = 2.0
    tick_s: float = 0.05               # cadence du chien de garde
    rig_poll_s: float = 1.0            # relecture du poste pendant l'émission
    rekey_cooldown_s: float = 1.0      # anti-rebond RX->TX (relais, double appui)
    unkey_retry_s: float = 0.2
    unkey_deadline_s: float = 5.0      # au-delà : défaut verrouillé + alerte
    fault_clear_s: float = 30.0        # défaut verrouillé effacé après ce temps de réception relue sur le poste
    require_ptt_readback: bool = True  # exiger un état PTT relisible pour émettre

    def __post_init__(self) -> None:
        if not 0 < self.warn_before_s < self.tot_s:
            raise ValueError("il faut 0 < warn_before_s < tot_s")
        for name in ("heartbeat_timeout_s", "tick_s", "rig_poll_s", "unkey_retry_s", "unkey_deadline_s"):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} doit être positif")
        if self.rekey_cooldown_s < 0:
            raise ValueError("rekey_cooldown_s ne peut pas être négatif")

    @classmethod
    def from_config(cls, cfg: Config) -> "PttLimits":
        s = cfg.safety
        return cls(tot_s=float(min(s.tot_s, s.tot_ceiling_s)), warn_before_s=float(s.warn_before_s),
                   tot_ceiling_s=float(s.tot_ceiling_s),
                   heartbeat_timeout_s=s.heartbeat_timeout_ms / 1000)


@dataclass(frozen=True)
class PttSnapshot:
    state: str
    owner: str | None
    tot_remaining_s: float | None
    tot_warning: bool
    last_cut_reason: str
    fault: str
    event: str = ""
    local_remaining_s: float | None = None   # poste utilisé sur place : PTT à distance refusé encore N s (None = libre)
    local_reason: str = ""                   # "tx" (micro du poste), "frequency", "mode"
    local_tx: bool = False                   # émission locale EN COURS (reprise de la main impossible)
    local_present: bool = False              # émission locale avec un opérateur PRÉSENT (local.py) : superviseur, local_tx_max_s
    temp_alert: str = ""                     # température du poste : "", "warn" ou "hot" (émission refusée)
    temp_c: float | None = None              # dernière température valable (None : poste sans TEMP_METER)

    def to_dict(self) -> dict:
        return asdict(self)


class PttController:
    def __init__(self, link: CatLink, config: Config, *, limits: PttLimits | None = None,
                 audio_gate: Callable[[bool], None] | None = None, tail=None):
        self.link = link
        self.config = config
        self.limits = limits or PttLimits.from_config(config)
        self._audio_gate = audio_gate or (lambda open_: None)  # appel synchrone et immédiat
        self._state = PttState.RX
        self._owner: str | None = None
        self._clients: set[str] = set()
        self._tx_lock = asyncio.Lock()      # prise d'émission et changements de fréquence/mode s'excluent
        self._epoch = 0                     # incrémenté à chaque coupure : annule les prises en cours
        self._cut_task: asyncio.Task | None = None
        self._watch_task: asyncio.Task | None = None
        self._rig_check: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()
        self._tx_started = 0.0
        self._last_heartbeat = 0.0
        self._tx_freq: int | None = None
        self._tx_mode: str | None = None       # mode relu à la prise d'émission (seulement si tx_modes est défini)
        self._tx_plan: tuple | None = None     # split, XIT, côté et décalage relais relus à la prise d'émission
        self._tx_carrier: int | None = None    # fréquence d'ÉMISSION vérifiée à la prise (statistiques : bande)
        self._cooldown_until = 0.0
        self._warning = False
        # TOT RÉSERVÉ à UNE prise (image SSTV, docs/sstv-cahier-des-charges.md § 6.3) : jamais au-delà du plafond,
        # effacé à toute coupure et à toute nouvelle prise ; le TOT de l'opérateur (limits.tot_s) n'est jamais changé.
        self._take_tot_s: float | None = None
        self._take_warn_s: float | None = None     # avertissement de cette prise : seulement si l'image n'est pas finie
        self._last_cut_reason = ""
        self._fault = ""
        self.alert: Callable[..., object] | None = None   # alerte ntfy (Notifier.alert de la passerelle, étape 418)
        self._starting = True               # tant que le RX de démarrage n'est pas confirmé
        self._closing = False
        self._listeners: list[Callable[[PttSnapshot], None]] = []
        self.tail = tail                    # TailPlayer (bips de fin) ou None : aucun bip
        self._tail_task: asyncio.Task | None = None
        self._reserved_by: str | None = None  # mesure de TOS en cours : seul ce client peut prendre l'émission
        self._reserved_why = ("swr_busy", "mesure de TOS en cours")
        self.last_cut_request = ""          # motif de la DERNIÈRE coupure demandée, même en réception (mesure de TOS)
        self.spec = rigspec.load(config.rig.model)   # fiche technique du poste (délais, filtres, squelch ; étape 393)
        self.local = LocalPresence(timing=self.spec.timing)   # poste utilisé sur place : PTT à distance refusé (local.py)
        if hasattr(link, "read_dcd"):      # état réel du squelch lu sur le poste si sa fiche le permet (étape 396)
            link.read_dcd = self.spec.squelch.source != "estimate"
            sq = self.spec.squelch
            link.dcd_raw = (sq.query, sq.reply, sq.open_value) if sq.query else None
        if hasattr(getattr(link, "client", None), "mode_width"):   # mode sans largeur choisie (fiche, étape 402)
            link.client.mode_width = self.spec.filters.mode_width
        self.thermal = ThermalGuard(config.safety.rig_temp_warn_c, config.safety.rig_temp_cut_c)   # thermal.py
        # Carte son du poste disponible ? (audio/rigcard.py) None = toujours (sources de test, fichiers) ; absente =
        # émission REFUSÉE (`audio_missing`) : une porteuse sans modulation n'a rien à faire sur l'air
        self.audio_ready: Callable[[], bool] | None = None
        # Allumage ou extinction du poste en cours (gateway/power.py) : toute prise d'émission et tout réglage refusés
        self.power_busy: Callable[[], bool] | None = None
        # Réglages de menu du poste (gateway/rig_settings.py, cahier « bascule-distant » § 7) : (mode lu) -> texte du
        # refus « rig_mod_mic » si la source de modulation est lue sur le micro du poste, sinon None ; appelé sous le
        # verrou de l'émission avant chaque prise ; une erreur ne refuse pas (valeur illisible = pas de refus)
        self.tx_precheck: Callable[[str | None], Awaitable[str | None]] | None = None
        # Mode numérique de la station en service (FT8, docs/ft8-cahier-des-charges.md décision 14) : () -> motif du
        # refus (« ft8_on ») ou None. Seules les prises de PHONIE (toggle, appel SELCALL) le consultent ; une coupure
        # n'est jamais refusée ; une erreur de lecture refuse (en cas de doute, ne pas émettre)
        self.voice_block: Callable[[], str | None] | None = None

    # ------------------------------------------------------------------ état

    @property
    def starting(self) -> bool:
        return self._starting

    @property
    def epoch(self) -> int:
        """Compteur de coupures : change à CHAQUE coupure (STOP, TOT, battement, déconnexion...). Une mesure de TOS le
        relit entre ses étapes pour s'arrêter dès qu'une coupure qui n'est pas la sienne a eu lieu."""
        return self._epoch

    @property
    def rx_settled(self) -> bool:
        """RX confirmé ET aucune coupure en cours : les réglages du poste sont de nouveau acceptés."""
        return self._state is PttState.RX and not self._cut_running()

    def reserve(self, client_id: str, reason: str = "swr_busy", detail: str = "mesure de TOS en cours") -> None:
        """Mesure de TOS, étalonnage numérique : entre deux étapes (RX), aucun AUTRE client ne peut prendre l'émission.
        Ne donne aucun droit en plus à `client_id` (chaque prise reste une prise normale) ; STOP et les coupures restent
        toujours possibles. `reason` : refus vu par les autres clients."""
        self._reserved_by = client_id
        self._reserved_why = (reason, detail)

    def release_reservation(self, client_id: str) -> None:
        if self._reserved_by == client_id:
            self._reserved_by = None

    @property
    def reserved_by(self) -> str | None:
        return self._reserved_by

    def snapshot(self, event: str = "") -> PttSnapshot:
        remaining = None
        if self._state is PttState.TX:
            remaining = max(0.0, self._tot() - (time.monotonic() - self._tx_started))
        local_left = self.local.remaining()
        return PttSnapshot(self._state.value, self._owner, remaining, self._warning,
                           self._last_cut_reason, self._fault, event,
                           None if local_left is None else float(math.ceil(local_left)),   # à la seconde : pas plus d'un message d'état par seconde
                           self.local.reason if local_left is not None else "", self.local.transmitting,
                           self.local.present, self.thermal.level, self.thermal.temp_c)

    def add_listener(self, callback: Callable[[PttSnapshot], None]) -> None:
        self._listeners.append(callback)

    def _emit(self, event: str = "") -> None:
        snap = self.snapshot(event)
        for callback in self._listeners:
            try:
                callback(snap)
            except Exception:
                emit_event(codes.ORT_5029, logger=log, trace=True, partie="un écouteur de l'état du PTT", erreur="voir la trace")

    def _set_state(self, new: PttState, event: str = "") -> None:
        if new is not PttState.RX or self._state is not PttState.RX:
            self.local.station_busy()       # émission de la station : le poste relu juste après ne dit rien de l'opérateur
        self._state = new
        self._emit(event)

    def _cut_running(self) -> bool:
        return self._cut_task is not None and not self._cut_task.done()

    def _spawn(self, coro) -> None:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)

        def _done(t: asyncio.Task) -> None:
            self._tasks.discard(t)
            if not t.cancelled() and t.exception() is not None:
                emit_event(codes.ORT_5029, logger=log, partie="une tâche de sécurité", erreur=repr(t.exception()))
        task.add_done_callback(_done)

    # ------------------------------------------------------------------ cycle de vie

    async def start(self) -> None:
        """Démarre la surveillance et force un RX confirmé (toujours RX au démarrage)."""
        self.link.add_listener(self._on_rig_state)
        self._ensure_cut("startup", latch_fault=False)  # réessaie sans limite tant que le CAT est absent

    async def close(self) -> None:
        """Arrêt propre : coupe l'émission (bloque au plus ~unkey_deadline_s) puis arrête les tâches."""
        try:
            await self.force_rx("shutdown")
        finally:
            self._closing = True
            for task in (self._watch_task, self._cut_task, *self._tasks):
                if task is not None and not task.done():
                    task.cancel()

    def _report(self, code: str, **contexte) -> None:
        """Journal ET alerte ntfy (Notifier.alert journalise aussi : une seule ligne) ; sans alerte branchée (tests),
        le journal seul. Le message vient du catalogue, dans la langue du téléphone."""
        if self.alert is not None:
            try:
                self.alert(code, **contexte)
                return
            except Exception:                    # noqa: BLE001 : une alerte ratée ne change rien à la sécurité
                pass
        emit_event(code, logger=log, **contexte)

    async def _fault_watch(self) -> None:
        """Défaut verrouillé : effacé quand le poste est RELU en réception (liaison en place, PTT lu à 0, aucune coupure en
        cours) pendant `fault_clear_s` de suite. Le danger (émission qui résiste) a alors disparu ; avant l'étape 418,
        rien n'effaçait le défaut et l'émission restait refusée jusqu'au redémarrage de la station."""
        since: float | None = None
        while self._fault and not self._closing:
            st = self.link.state
            calm = (self._state is PttState.RX and not self._cut_running() and st.connected and st.ptt is False)
            now = time.monotonic()
            if not calm:
                since = None
            elif since is None:
                since = now
            elif now - since >= self.limits.fault_clear_s:
                fault, self._fault = self._fault, ""
                self._report(codes.ORT_5042, duree_s=round(self.limits.fault_clear_s))
                self._emit("fault_cleared")
                return
            await asyncio.sleep(min(1.0, self.limits.fault_clear_s / 10))

    def clear_fault(self) -> None:
        """Efface un défaut verrouillé. Action de l'opérateur, À NE PAS exposer au smartphone."""
        if self._state is not PttState.RX or self._cut_running():
            raise Refused("not_idle", "effacement impossible tant que le retour RX n'est pas confirmé")
        self._fault = ""
        self._emit("fault_cleared")

    # ------------------------------------------------------------------ clients

    @property
    def clients(self) -> list[str]:
        return sorted(self._clients)

    def connect_client(self, client_id: str) -> None:
        self._clients.add(client_id)

    async def disconnect_client(self, client_id: str) -> None:
        self._clients.discard(client_id)
        if client_id == self._owner and self._state is not PttState.RX:
            await self._end_with_tail("client_disconnected", "link_lost", by=client_id)

    async def vox_guard(self, client_id: str) -> tuple[str, str | None, dict]:
        """À l'ouverture d'une connexion d'OPÉRATEUR (décision de l'utilisateur, 2026-11-19) : le VOX du poste est relu
        et COUPÉ s'il est en marche (un VOX en marche peut faire émettre le poste sur un bruit de la pièce). Seulement
        poste en réception, jamais pendant une émission. Renvoie (événement, code ORT, contexte) : « » rien à dire
        (VOX à l'arrêt, ou poste sans VOX), « vox_off » coupé, « vox_unknown » illisible, « vox_still_on » pas coupé."""
        from ..cat.client import RigError
        if self._state is not PttState.RX or not self.link.state.connected:
            return "", None, {}
        if getattr(self.link.state, "power", None) == "off":
            return "", None, {}              # poste éteint : relu après l'allumage (gateway/power.py), pas d'avis trompeur
        client = self.link.client
        try:
            on = await client.get_func("VOX")
        except RigError as exc:
            if exc.code == -11:                          # fonction absente du poste : rien à surveiller
                return "", None, {}
            ctx = {"client": client_id, "erreur": str(exc)}
            emit_event(codes.ORT_5035, logger=log, **ctx)
            return ("vox_unknown", codes.ORT_5035, ctx)
        except Exception as exc:                         # noqa: BLE001 : liaison perturbée : on le dit, jamais fatal
            ctx = {"client": client_id, "erreur": str(exc)[:120]}
            emit_event(codes.ORT_5035, logger=log, **ctx)
            return ("vox_unknown", codes.ORT_5035, ctx)
        if not on:
            return "", None, {}
        error = ""
        for _ in range(3):
            try:
                await client.switch_vox_off()
                if not await client.get_func("VOX"):
                    ctx = {"client": client_id}
                    emit_event(codes.ORT_5034, logger=log, **ctx)
                    return ("vox_off", codes.ORT_5034, ctx)
            except Exception as exc:                     # noqa: BLE001
                error = str(exc)[:120]
            await asyncio.sleep(0.3)
        ctx = {"client": client_id, "erreur": error or "VOX relu en marche"}
        emit_event(codes.ORT_5036, logger=log, **ctx)
        return ("vox_still_on", codes.ORT_5036, ctx)

    def heartbeat(self, client_id: str) -> bool:
        """Battement du client propriétaire. Les battements des autres clients sont ignorés."""
        if self._state is PttState.TX and client_id == self._owner:
            self._last_heartbeat = time.monotonic()
            return True
        return False

    # ------------------------------------------------------------------ commandes publiques

    async def toggle(self, client_id: str) -> PttSnapshot:
        """RX -> prise d'émission (sous conditions). Autre état -> coupure, toujours acceptée."""
        if self._state is not PttState.RX:
            if self._state is PttState.TX and client_id == self._owner:
                await self._end_with_tail("toggle", self._release_kind(), by=client_id)   # relâché par son propriétaire
            else:
                await self.force_rx("toggle", by=client_id)
            return self.snapshot()
        self._check_voice_block()
        return await self._key(client_id)

    def _check_voice_block(self) -> None:
        if self.voice_block is None:
            return
        try:
            why = self.voice_block()
        except Exception:                     # noqa: BLE001 : en cas de doute, ne pas émettre
            why = "ft8_on"
        if why:
            raise Refused(why, "mode numérique de la station en service : trafic par son onglet")

    def _tot(self) -> float:
        """TOT de la prise en cours : celui réservé à cette prise (SSTV), sinon celui de l'opérateur."""
        t = self._take_tot_s
        return min(t, self.limits.tot_ceiling_s) if t is not None else self.limits.tot_s

    async def force_rx(self, reason: str, by: str | None = None) -> None:
        """Coupure. Jamais refusée, idempotente, envoie toujours « PTT off »."""
        emit_event(codes.ORT_5031, logger=log, raison=reason, par=by or "interne", code_cause=by_machine(reason))
        self._take_tot_s = self._take_warn_s = None    # un TOT réservé ne survit jamais à une coupure
        self.last_cut_request = reason
        self._epoch += 1               # annule toute prise d'émission en préparation
        self._stop_tail()              # un bip de fin en cours s'arrête net
        self._audio_gate(False)        # micro coupé AVANT « PTT off »
        if self._state in (PttState.TX, PttState.KEYING):
            self._set_state(PttState.UNKEYING, "cutting")
        task = self._ensure_cut(reason)
        try:
            await asyncio.wait_for(asyncio.shield(task), self.limits.unkey_deadline_s + 0.5)
        except asyncio.TimeoutError:
            pass  # la coupure continue en tâche de fond ; l'état reste UNKEYING

    def _release_kind(self) -> str:
        """Son de fin quand le propriétaire relâche : trame SELCALL si elle est voulue ET que le TOT la contient, sinon roger."""
        tail, kind = self.tail, "roger"
        try:
            if tail is not None and tail.wanted("selcall"):
                left = self._tot() - (time.monotonic() - self._tx_started)
                if tail.max_wait("selcall") <= left:
                    kind = "selcall"
                else:
                    emit_event(codes.ORT_6802, logger=log, secondes=round(left, 1))
        except Exception:
            emit_event(codes.ORT_5021, logger=log, trace=True, type="SELCALL", detail="roger bip ou coupure à la place")
        return kind

    async def send_selcall(self, client_id: str, sequence, duration_s: float) -> PttSnapshot:
        """Appel SELCALL manuel : prise d'émission par `client_id` (mêmes refus que `toggle`), micro du client FERMÉ,
        `sequence()` joue les trames, puis retour en RX. Toute coupure (STOP, TOT, battement perdu, déconnexion, défaut,
        nouvel appui) l'interrompt net : la séquence est la « tâche de fin » que `force_rx` arrête."""
        if duration_s + 1.0 > self.limits.tot_s:
            raise Refused("selcall_too_long", f"{duration_s:.1f} s pour un TOT de {self.limits.tot_s:.0f} s")
        self._check_voice_block()
        return await self._send_sequence(client_id, sequence, duration_s + 2.0, "selcall")

    async def send_station_tone(self, client_id: str, sequence, bound_s: float) -> PttSnapshot:
        """Étalonnage numérique (docs/numerique-etalonnage-cahier-des-charges.md § 5, lot N2) : prise d'émission
        NORMALE par `client_id` (mêmes refus que `toggle`, battements, TOT, opérateur sur place, bandes), micro du client
        FERMÉ, `sequence()` joue la tonalité fabriquée par la station puis retour en RX (« digital_cal_done »). Toute
        coupure l'interrompt net. Le PTT de phonie bloqué en mode numérique (`voice_block`) ne la concerne pas : c'est
        une émission du mode numérique lui-même, jamais du micro."""
        if bound_s + 1.0 > self.limits.tot_s:
            raise Refused("digital_cal_too_long", f"{bound_s:.1f} s pour un TOT de {self.limits.tot_s:.0f} s")
        return await self._send_sequence(client_id, sequence, bound_s, "digital_cal")

    async def send_ft8_slot(self, client_id: str, sequence, bound_s: float) -> PttSnapshot:
        """Émission FT8 d'UN créneau (docs/ft8-cahier-des-charges.md § 6.2, lot W2) : prise d'émission NORMALE par
        `client_id` (mêmes refus que `toggle`, battements, TOT compté par prise, opérateur sur place, bandes), micro
        du client FERMÉ, `sequence()` joue la forme d'onde fabriquée par la station puis retour en RX (« ft8_sent »).
        Toute coupure l'interrompt net. Comme l'étalonnage, ce n'est pas le PTT de phonie (`voice_block`)."""
        if bound_s + 1.0 > self.limits.tot_s:
            raise Refused("ft8_too_long", f"{bound_s:.1f} s pour un TOT de {self.limits.tot_s:.0f} s")
        return await self._send_sequence(client_id, sequence, bound_s, "ft8")

    async def send_sstv_image(self, client_id: str, sequence, bound_s: float, tot_s: float) -> PttSnapshot:
        """Image SSTV (docs/sstv-cahier-des-charges.md § 6.2, § 6.3, lot SS2) : prise d'émission NORMALE par
        `client_id` (mêmes refus que `toggle`, battements, opérateur sur place, bandes), micro du client FERMÉ,
        `sequence()` joue le son fabriqué par la station puis retour en RX (« sstv_sent »). TOT RÉSERVÉ à cette prise
        (`tot_s` : durée de l'image + marge, autorisée par l'opérateur), JAMAIS au-delà du plafond de la station ;
        effacé à la coupure. Toute coupure l'interrompt net. Ce n'est pas le PTT de phonie (`voice_block`)."""
        if not 0 < tot_s <= self.limits.tot_ceiling_s:
            raise Refused("sstv_tot_ceiling", f"{tot_s:.0f} s pour un plafond de {self.limits.tot_ceiling_s:.0f} s")
        if bound_s + 1.0 > tot_s:
            raise Refused("sstv_too_long", f"{bound_s:.1f} s pour un TOT réservé de {tot_s:.0f} s")
        return await self._send_sequence(client_id, sequence, bound_s, "sstv", tot_s=tot_s)

    async def _send_sequence(self, client_id: str, sequence, bound_s: float, kind: str,
                             tot_s: float | None = None) -> PttSnapshot:
        snap = await self._key(client_id, open_gate=False)
        if tot_s is not None:                         # aucun await depuis la prise : réservé dès le début de l'émission
            self._take_tot_s = tot_s
            self._take_warn_s = min(bound_s, max(0.0, tot_s - self.limits.warn_before_s))
        epoch = self._epoch
        task = asyncio.get_running_loop().create_task(sequence())
        self._tail_task = task
        self._spawn(self._end_selcall_call(task, epoch, client_id, bound_s, kind))
        return snap

    async def key_without_audio(self, client_id: str) -> PttSnapshot:
        """Prise d'émission NORMALE par `client_id` (mêmes refus que `toggle` : bandes, mode, poste sur place,
        battements, TOT...), porte audio du client FERMÉE : porteuse de la mesure de TOS (swr/runner.py)."""
        return await self._key(client_id, open_gate=False)

    async def _end_selcall_call(self, task: asyncio.Task, epoch: int, client_id: str, bound_s: float,
                                kind: str = "selcall") -> None:
        selcall = kind == "selcall"
        reason = "selcall_sent" if selcall else "ft8_sent" if kind == "ft8" else "sstv_sent" if kind == "sstv" \
            else "digital_cal_done"
        try:
            await asyncio.wait_for(asyncio.shield(task), bound_s)
        except asyncio.TimeoutError:
            reason = "selcall_timeout" if selcall else "ft8_timeout" if kind == "ft8" else "sstv_timeout" \
                if kind == "sstv" else "digital_cal_timeout"
            if selcall:
                emit_event(codes.ORT_6804, logger=log, cause="appel plus long que prévu, coupure")
            elif kind in ("ft8", "sstv"):
                emit_event(codes.ORT_5055 if kind == "ft8" else codes.ORT_5056, logger=log, raison="émission plus longue que prévu, coupure")
            else:
                emit_event(codes.ORT_5050, logger=log, raison="tonalité plus longue que prévu, coupure")
        except asyncio.CancelledError:
            if not task.cancelled():
                raise
        except Exception:
            reason = "selcall_failed" if selcall else "ft8_failed" if kind == "ft8" else "sstv_failed" \
                if kind == "sstv" else "digital_cal_failed"
            if selcall:
                emit_event(codes.ORT_6804, logger=log, trace=True, cause="erreur inattendue, coupure")
            elif kind in ("ft8", "sstv"):
                emit_event(codes.ORT_5055 if kind == "ft8" else codes.ORT_5056, logger=log, trace=True, raison="erreur inattendue, coupure")
            else:
                emit_event(codes.ORT_5050, logger=log, trace=True, raison="erreur inattendue, coupure")
        if self._epoch == epoch:                      # personne n'a coupé pendant l'appel : fin normale
            if self._tail_task is task:
                self._tail_task = None
            await self.force_rx(reason, by=client_id)

    def _stop_tail(self) -> None:
        task, self._tail_task = self._tail_task, None
        if task is not None and not task.done():
            task.cancel()
            if self.tail is not None:
                self.tail.stop()       # ce qui attendait dans le tampon de lecture est jeté

    async def _end_with_tail(self, reason: str, kind: str, by: str | None = None) -> None:
        """Fin d'émission précédée d'un bip (roger ou liaison perdue) s'il est activé ; sinon coupure immédiate.

        Seulement depuis TX CONFIRMÉ. Micro du client fermé AVANT le bip ; état UNKEYING pendant le bip
        (affiché comme émission) ; borne TAIL_MAX_WAIT_S ; une coupure venue d'ailleurs pendant le bip
        (STOP, TOT, autre client...) l'interrompt et coupe, et on ne recoupe pas derrière elle.
        """
        tail = self.tail
        try:
            wanted = tail is not None and tail.wanted(kind)
        except Exception:
            emit_event(codes.ORT_5021, logger=log, trace=True, type=kind, detail="réglages des bips illisibles")
            wanted = False
        if self._state is not PttState.TX or not wanted or self._tail_task is not None:
            await self.force_rx(reason, by=by)
            return
        epoch = self._epoch
        log.info("bip %s avant la coupure (%s)", kind, reason)
        self._audio_gate(False)                       # micro du client fermé (et son reste jeté) AVANT le bip
        self._set_state(PttState.UNKEYING, "tail")
        task = asyncio.get_running_loop().create_task(tail.play(kind))
        self._tail_task = task
        bound = TAIL_MAX_WAIT_S
        if kind == "selcall":
            try:
                bound = max(TAIL_MAX_WAIT_S, min(float(tail.max_wait(kind)), TAIL_SELCALL_MAX_S))
            except Exception:
                emit_event(codes.ORT_5021, logger=log, trace=True, type=kind,
                           detail="durée de la trame inconnue, attente limitée à celle d'un bip")
        try:
            await asyncio.wait_for(asyncio.shield(task), bound)
        except asyncio.TimeoutError:
            emit_event(codes.ORT_5021, logger=log, type=kind, detail="bip trop long, coupure sans attendre")
        except asyncio.CancelledError:
            if task.cancelled():
                log.info("bip %s interrompu par une coupure", kind)   # force_rx (SELCALL : trame annulée)
            else:
                # C'est l'appelant qui est annulé (fermeture de connexion, arrêt d'une tâche) : le chien de
                # garde ne surveille plus (état UNKEYING), la coupure part donc quand même, en tâche à part.
                if self._epoch == epoch:
                    self._spawn(self.force_rx(reason, by=by))
                raise
        except Exception:
            emit_event(codes.ORT_5021, logger=log, trace=True, type=kind, detail="erreur pendant le bip")
        if self._epoch == epoch:                      # personne n'a coupé pendant le bip : on coupe maintenant
            await self.force_rx(reason, by=by)

    async def set_frequency(self, hz: int) -> None:
        async with self._tx_lock:
            self._require_rx_for_tuning()
            self.local.expect("frequency")  # ce changement-là est celui de la station, pas de l'opérateur
            try:
                await self.link.set_frequency(hz)
            finally:
                self.local.expect("frequency")   # la fenêtre repart de la FIN de la commande (poste lent)

    async def set_mode(self, mode: str, passband_hz: int = 0) -> None:
        async with self._tx_lock:
            self._require_rx_for_tuning()
            self.local.expect("mode")
            try:
                await self.link.set_mode(mode, passband_hz)
            finally:
                self.local.expect("mode")

    async def set_offset(self, which: str, hz: int) -> None:
        """Décalage RIT ou ΔTX / XIT : refusé pendant l'émission (le XIT déplace la fréquence d'émission ; il est revérifié
        à chaque prise d'émission)."""
        async with self._tx_lock:
            self._require_rx_for_tuning()
            await self.link.set_offset(which, hz)

    def release_local(self, client_id: str) -> PttSnapshot:
        """« Reprendre la main » avant la fin de l'attente. Refusé pendant une émission locale. Ne commande rien au poste."""
        if client_id not in self._clients:
            raise Refused("unknown_client")
        if not self.local.release():
            raise Refused("local_tx", "le poste émet en ce moment depuis son micro")
        emit_event(codes.ORT_5007, logger=log, client=client_id)
        self._emit("local_released")
        return self.snapshot("local_released")

    async def set_function(self, name: str, on: bool) -> None:
        """NR, NB, IP+, compresseur, tuner : refusé pendant l'émission (le tuner pourrait lancer un accord, donc une porteuse)."""
        async with self._tx_lock:
            self._require_rx_for_tuning()
            await self.link.set_function(name, on)

    async def set_level(self, name: str, value) -> None:
        async with self._tx_lock:
            self._require_rx_for_tuning()
            await self.link.set_level(name, value)

    async def set_scope_level(self, name: str, value: int) -> None:
        """Spectre du poste réglé par la STATION (scan guidé par le waterfall) : même verrou et même refus hors RX."""
        async with self._tx_lock:
            self._require_rx_for_tuning()
            await self.link.set_scope_level(name, value)

    async def set_power_exact(self, value: float) -> None:
        """Puissance quelconque (0 à 1) réglée par la STATION (mesure de TOS) : même verrou et même refus hors RX confirmé."""
        async with self._tx_lock:
            self._require_rx_for_tuning()
            await self.link.set_power_exact(value)

    @contextlib.asynccontextmanager
    async def rig_setting(self):
        """Réglage du poste passé par un autre chemin que rigctld (préréglage de filtre par le port B du spectre) :
        même verrou et même refus que fréquence et mode (Refused « tx_active » hors RX confirmé)."""
        async with self._tx_lock:
            self._require_rx_for_tuning()
            yield

    @contextlib.asynccontextmanager
    async def power_window(self, turning_on: bool):
        """Allumage ou extinction du poste (gateway/power.py), SOUS le verrou de l'émission : aucune prise ni aucun
        réglage ne peut s'y glisser ; STOP et les coupures restent toujours possibles (ils ne prennent pas le verrou).
        Éteindre : RX CONFIRMÉ exigé (jamais pendant une émission ni une coupure). Allumer : le poste doit être lu
        éteint ; le retour RX de démarrage peut encore tourner (un poste éteint ne répond pas à « T 0 »), mais jamais
        une émission en cours."""
        async with self._tx_lock:
            if self._state is not PttState.RX:
                raise Refused("tx_active", "allumage ou extinction refusé pendant une émission")
            if turning_on:
                if self.link.state.power != "off":
                    raise Refused("rig_on", "le poste n'est pas lu éteint")
            elif self._cut_running() or self._starting:
                raise Refused("tx_active", "extinction refusée tant que le retour en réception n'est pas confirmé")
            yield

    def _power_refusal(self) -> None:
        if self.power_busy is not None and self.power_busy():
            raise Refused("power_busy", "allumage ou extinction du poste en cours")
        if self.link.state.power == "off":
            raise Refused("rig_off", "poste éteint")

    def _require_rx_for_tuning(self) -> None:
        self._power_refusal()
        if self._state is not PttState.RX or self._cut_running():
            raise Refused("tx_active", "changement de fréquence, de mode ou de réglage refusé tant que le PTT n'est pas en RX confirmé")

    # ------------------------------------------------------------------ prise d'émission

    def _check_idle(self, client_id: str) -> None:
        if self._fault:
            raise Refused("fault_latched", self._fault)
        if self._starting:
            raise Refused("starting", "retour RX de démarrage non confirmé")
        if self._state is not PttState.RX or self._cut_running():
            raise Refused("not_idle")
        if client_id not in self._clients:
            raise Refused("unknown_client")
        if self._reserved_by is not None and client_id != self._reserved_by:
            raise Refused(self._reserved_why[0], f"{self._reserved_why[1]} ({self._reserved_by})")
        if self.config.safety.enforce_bands and not self.config.bands:
            raise Refused("tx_disabled", "aucune bande autorisée dans station.toml")
        if not self.link.state.connected:
            raise Refused("cat_down")
        self._power_refusal()                # poste éteint, ou allumage / extinction en cours
        if self.local.active():
            left = self.local.remaining()
            raise Refused("local_active", f"poste utilisé sur place, encore {left or 0:.0f} s")
        if self.audio_ready is not None and not self.audio_ready():
            raise Refused("audio_missing", "carte son du poste absente (poste débranché ou éteint ?)")
        if self.thermal.hot:
            raise Refused("rig_hot", f"poste à {self.thermal.temp_c:.0f} °C : émission reprise sous {self.thermal.warn_c:.0f} °C")
        if time.monotonic() < self._cooldown_until:
            raise Refused("cooldown")

    async def _key(self, client_id: str, *, open_gate: bool = True) -> PttSnapshot:
        if self.power_busy is not None and self.power_busy():
            raise Refused("power_busy", "allumage ou extinction du poste en cours")   # sans attendre le verrou (30 s)
        async with self._tx_lock:
            epoch = self._epoch
            self._take_tot_s = self._take_warn_s = None    # toute nouvelle prise part du TOT de l'opérateur
            self._check_idle(client_id)
            if self.limits.require_ptt_readback and getattr(self.link, "ptt_cache_ok", None) is False:
                # rigctld renverrait la valeur COMMANDÉE à la relecture : ni la prise ni la coupure ne se vérifieraient.
                raise Refused("ptt_unreadable", "rigctld garde le PTT en cache (relecture non fiable)")
            client = self.link.client
            try:
                freq = await client.get_frequency()
            except _CAT_ERRORS as exc:
                raise Refused("cat_error", str(exc)) from exc
            try:
                keyed = await client.get_ptt()
            except RigError as exc:
                if self.limits.require_ptt_readback:
                    raise Refused("ptt_unreadable", str(exc)) from exc
                keyed = False
            except _CAT_ERRORS as exc:
                raise Refused("cat_error", str(exc)) from exc

            allowed_modes = self.config.rig.tx_modes
            mode = None
            if allowed_modes or self.tx_precheck is not None:   # ex. Icom : l'audio USB n'existe qu'en modes données
                try:
                    mode, _ = await client.get_mode()
                except _CAT_ERRORS as exc:
                    raise Refused("cat_error", f"mode illisible : {exc}") from exc

            tx_freq, plan = await self._transmit_plan(client, freq)
            if self.tx_precheck is not None:
                try:
                    why = await self.tx_precheck(mode)
                except Exception:                  # noqa: BLE001 : lecture ratée = pas de refus (cahier § 7)
                    why = None
                if isinstance(why, tuple):         # (motif, texte) : autre vérification que le micro (coupleur du scan)
                    raise Refused(why[0], why[1])
                if why:
                    raise Refused("rig_mod_mic", why)

            if self._epoch != epoch:
                raise Refused("cancelled")
            if keyed:
                raise Refused("rig_already_tx")
            if allowed_modes and mode not in allowed_modes:
                raise Refused("mode_not_allowed", f"{mode} (autorisés : {', '.join(allowed_modes)})")
            if self.config.safety.enforce_bands and not self.config.tx_allowed(tx_freq):
                why = " (émission en split)" if plan[0] else ""
                why += f" (ΔTX {plan[3]:+d} Hz)" if plan[2] else ""
                why += f" (décalage relais {plan[6] * plan[7] / 1e3:+.0f} kHz)" if plan[6] else ""
                raise Refused("out_of_band", f"{tx_freq / 1e6:.4f} MHz{why}")
            side, side_tx = plan[4], plan[5]       # côté d'émission lu sur le poste : SA fréquence doit être permise aussi
            if self.config.safety.enforce_bands and side_tx is not None and not self.config.tx_allowed(side_tx):
                raise Refused("out_of_band", f"{side_tx / 1e6:.4f} MHz (émission par le {'SUB' if side == 'sub' else 'MAIN'})")

            # Aucune attente entre la dernière vérification d'`epoch` et l'écriture.
            self._tx_freq = freq
            self._tx_mode = mode
            self._tx_plan = plan
            self._tx_carrier = tx_freq
            self._owner = client_id
            self._set_state(PttState.KEYING, "keying")
            try:
                await client.write_ptt(True)
            except _CAT_ERRORS as exc:
                await self.force_rx("ptt_write_failed")  # a-t-il émis ? on ne sait pas : on coupe
                raise Refused("ptt_write_failed", str(exc)) from exc
            if self._epoch != epoch:
                raise Refused("cancelled")                # une coupure est déjà en cours
            if self.limits.require_ptt_readback:
                try:
                    confirmed = await client.get_ptt()
                except _CAT_ERRORS:
                    confirmed = False
                if self._epoch != epoch:
                    raise Refused("cancelled")
                if not confirmed:
                    await self.force_rx("rig_did_not_key")
                    raise Refused("rig_did_not_key")

            self._tx_started = self._last_heartbeat = time.monotonic()
            self._warning = False
            self._set_state(PttState.TX, "tx_started")
            if open_gate:
                self._audio_gate(True)                    # micro ouvert seulement une fois en TX confirmé (jamais pour un appel SELCALL)
            self._watch_task = asyncio.get_running_loop().create_task(self._watchdog())
            return self.snapshot("tx_started")

    async def read_transmit_plan(self) -> tuple[int, int, tuple]:
        """LECTURE seule (manipulation CW, étape 413) : (fréquence affichée, fréquence d'émission, plan) lus à
        l'instant, mêmes règles que la prise d'émission (split, ΔTX, côté d'émission). Refused si illisible."""
        client = self.link.client
        try:
            freq = await client.get_frequency()
        except _CAT_ERRORS as exc:
            raise Refused("cat_error", str(exc)) from exc
        tx, plan = await self._transmit_plan(client, freq)
        return freq, tx, plan

    @property
    def tx_reading(self) -> tuple[int | None, str | None, tuple | None]:
        """(fréquence, mode, plan) relus à la DERNIÈRE prise d'émission : la manipulation CW vérifie que la porteuse
        contrôlée avant la prise est bien celle de la prise."""
        return self._tx_freq, self._tx_mode, self._tx_plan

    @property
    def tx_carrier(self) -> int | None:
        """Fréquence d'émission vérifiée à la DERNIÈRE prise (lecture seule : compteur des statistiques, bandes)."""
        return self._tx_carrier

    async def _transmit_plan(self, client, rx_freq: int) -> tuple[int, tuple]:
        """Fréquence d'ÉMISSION réelle, lue à l'instant : en split, celle de l'autre VFO ; avec le ΔTX / XIT en service,
        décalée ; avec un décalage relais (DUP+ / DUP-, étape 401), décalée de son écart. Retourne (fréquence, (split,
        fréquence en split, XIT, décalage, côté, fréquence du côté, sens du décalage relais, son écart)). Un split, un
        XIT ou un décalage relais que le poste déclare mais qui ne se relit pas => Refused (en cas de doute, ne pas
        émettre). Un poste qui ne les connaît pas du tout (RPRT -4 / -11 sans les avoir déclarés) n'a rien à vérifier."""
        caps = self.link.capabilities
        tx, split, split_freq, xit_on, xit = rx_freq, False, None, False, 0
        if caps is None or caps.can_get_split is not False:
            try:
                split = await client.get_split()
                if split:
                    split_freq = await client.get_split_frequency()
                    if not split_freq or split_freq <= 0:
                        raise Refused("split_unreadable", "fréquence d'émission du split inconnue")
                    tx = split_freq
            except RigError as exc:
                declared = caps is not None and caps.can_get_split is True
                if declared or exc.code not in (RIG_ENIMPL, RIG_ENAVAIL):
                    raise Refused("split_unreadable", str(exc)) from exc
                split, split_freq, tx = False, None, rx_freq
            except CatProtocolError as exc:
                raise Refused("split_unreadable", str(exc)) from exc
            except (CatConnectionError, OSError) as exc:
                raise Refused("cat_error", str(exc)) from exc
        declared_xit = caps is not None and caps.complete and "XIT" in caps.functions
        if caps is None or not caps.complete or not caps.functions or declared_xit:
            try:
                xit_on = await client.get_func("XIT")
                if xit_on:
                    xit = await client.get_offset("XIT")
                    tx += xit
            except RigError as exc:
                if declared_xit or exc.code not in (RIG_ENIMPL, RIG_ENAVAIL):
                    raise Refused("xit_unreadable", str(exc)) from exc
                xit_on, xit = False, 0
            except CatProtocolError as exc:
                raise Refused("xit_unreadable", str(exc)) from exc
            except (CatConnectionError, OSError) as exc:
                raise Refused("cat_error", str(exc)) from exc
        rptr, rptr_offs = await self._repeater_shift(client)
        tx += rptr * rptr_offs
        side, side_tx = None, None
        if self.spec.transmit.side_query:          # poste à deux récepteurs (FTDX101) : côté d'émission lu sur le poste
            side, side_freq = await self._transmit_side(client)
            side_tx = side_freq + (xit if xit_on else 0) + rptr * rptr_offs
        return tx, (split, split_freq, xit_on, xit, side, side_tx, rptr, rptr_offs)

    async def _repeater_shift(self, client) -> tuple[int, int]:
        """Décalage relais lu à l'instant : (sens +1 / -1 / 0, écart en Hz). Un poste VHF / UHF (IC-705, IC-7100…) en
        DUP+ émet sur la fréquence de réception PLUS l'écart : la bande se vérifie sur celle-là (étape 401, lu dans le
        code de Hamlib : Icom commande 0F, Yaesu OS). Décalage en service dont l'écart se relit à 0 (Hamlib Yaesu : 0
        hors des bandes relais qu'il connaît) => Refused ; un poste qui ne le déclare pas et ne le connaît pas
        (RPRT -4 / -11) n'a rien à vérifier."""
        caps = self.link.capabilities
        if caps is not None and caps.can_get_rptr_shift is False:
            return 0, 0
        declared = caps is not None and caps.can_get_rptr_shift is True
        try:
            sign = await client.get_rptr_shift()
            if not sign:
                return 0, 0
            offs = await client.get_rptr_offset()
        except RigError as exc:
            if declared or exc.code not in (RIG_ENIMPL, RIG_ENAVAIL):
                raise Refused("rptr_unreadable", str(exc)) from exc
            return 0, 0
        except CatProtocolError as exc:
            raise Refused("rptr_unreadable", str(exc)) from exc
        except (CatConnectionError, OSError) as exc:
            raise Refused("cat_error", str(exc)) from exc
        if offs <= 0:
            raise Refused("rptr_unreadable", f"décalage relais {'+' if sign > 0 else '-'} en service, écart relu {offs} Hz")
        return sign, offs

    async def _transmit_side(self, client) -> tuple[str, int]:
        """Côté qui émet (« main » / « sub ») et SA fréquence, lus par les lectures brutes de la fiche du poste (étape 397 :
        Yaesu FTDX101, touches TX du MAIN et du SUB, que Hamlib ne lit pas). Toute réponse inattendue => Refused (en cas
        de doute, ne pas émettre)."""
        t = self.spec.transmit
        try:
            raw = await client.read_ascii(t.side_query)
            found = re.fullmatch(t.side_reply, raw)
            value = found.group(1) if found else None
            if value not in (t.main_value, t.sub_value):
                raise Refused("tx_side_unreadable", f"réponse {raw!r} à {t.side_query}")
            side = "sub" if value == t.sub_value else "main"
            query = t.sub_freq_query if side == "sub" else t.main_freq_query
            raw = await client.read_ascii(query)
            found = re.fullmatch(t.freq_reply, raw)
            hz = int(found.group(1)) if found else 0
            if hz <= 0:
                raise Refused("tx_side_unreadable", f"réponse {raw!r} à {query}")
            return side, hz
        except (RigError, CatProtocolError, ValueError) as exc:
            raise Refused("tx_side_unreadable", str(exc)) from exc
        except (CatConnectionError, OSError) as exc:
            raise Refused("cat_error", str(exc)) from exc

    # ------------------------------------------------------------------ surveillance

    def _on_rig_state(self, state: RigState) -> None:
        """Appelé par CatLink à chaque changement : lien perdu ou poste muet pendant l'émission ; poste utilisé sur place."""
        panel = panel_of(state.functions, state.levels, state.offsets, state.split, state.vfo)
        if not self._starting and self.local.observe(state.connected, state.ptt, state.frequency_hz, state.mode,
                                                     self._state.value, panel, getattr(self.link, "writes", None)):
            log.info("poste utilisé sur place (%s) : PTT à distance refusé pendant %.0f s après la dernière action",
                     self.local.reason, self.local.hold_s)
            self._emit("local_active")
        if self.thermal.observe(state.levels.get("TEMP_METER")):
            hot = self.thermal.level == "hot"
            if self.thermal.level in ("warn", "hot"):
                emit_event(codes.ORT_5008 if hot else codes.ORT_5009, logger=log, temp_c=round(self.thermal.temp_c),
                           seuil_c=round(self.thermal.cut_c if hot else self.thermal.warn_c),
                           reprise_c=round(self.thermal.warn_c))
            else:
                log.info("température du poste : %.0f °C (niveau normal)", self.thermal.temp_c)
            self._emit("temp_alert")
        if self._state is not PttState.TX:
            return
        reason = None
        if not state.connected:
            reason = "cat_down"
        elif state.frequency_hz is None:
            reason = "rig_silent"
        elif self.thermal.hot:
            reason = "rig_overheat"
        if reason:
            self._spawn(self.force_rx(reason, by="température du poste" if reason == "rig_overheat" else "liaison CAT"))

    async def _watchdog(self) -> None:
        lim = self.limits
        last_rig_check = time.monotonic()
        while self._state is PttState.TX:
            now = time.monotonic()
            elapsed = now - self._tx_started
            tot = self._tot()
            if elapsed >= tot:
                await self.force_rx("tot", by="chien de garde")
                return
            if now - self._last_heartbeat > lim.heartbeat_timeout_s:
                await self._end_with_tail("heartbeat", "link_lost", by="chien de garde")
                return
            warn_at = self._take_warn_s if self._take_tot_s is not None and self._take_warn_s is not None \
                else tot - lim.warn_before_s
            if not self._warning and elapsed >= warn_at:
                self._warning = True
                self._emit("tot_warning")
            # La relecture du poste tourne en tâche séparée : une liaison lente ne doit pas
            # retarder le TOT, et une commande CAT en cours ne doit jamais être annulée.
            if self._rig_check is None and now - last_rig_check >= lim.rig_poll_s:
                last_rig_check = now
                self._rig_check = asyncio.get_running_loop().create_task(self._rig_disagrees())
            if self._rig_check is not None and self._rig_check.done():
                task, self._rig_check = self._rig_check, None
                reason = None if task.cancelled() else task.result()
                if reason:
                    await self.force_rx(reason, by="chien de garde")
                    return
            await asyncio.sleep(lim.tick_s)

    async def _rig_disagrees(self) -> str | None:
        client = self.link.client
        try:
            freq = await client.get_frequency()
        except _CAT_ERRORS:
            return None  # liaison et poste muet sont surveillés par _on_rig_state
        if self._state is PttState.TX and freq != self._tx_freq:
            return "frequency_changed"
        if self._tx_mode is not None:              # mode changé sur le poste pendant l'émission : la source audio change avec lui
            try:
                mode, _ = await client.get_mode()
            except _CAT_ERRORS:
                return None
            if self._state is PttState.TX and mode != self._tx_mode:
                return "mode_changed"
        if self._tx_plan is not None:              # split ou ΔTX changé sur le poste : la fréquence d'émission a bougé
            try:
                _, plan = await self._transmit_plan(client, freq)
            except Refused:
                plan = None                         # relecture impossible : liaison et poste muet sont surveillés ailleurs
            if plan is not None and self._state is PttState.TX and plan != self._tx_plan:
                if plan[:2] != self._tx_plan[:2]:
                    return "split_changed"
                if plan[2:4] != self._tx_plan[2:4]:
                    return "xit_changed"
                return "rptr_changed" if plan[6:8] != self._tx_plan[6:8] else "tx_side_changed"
        try:
            keyed = await client.get_ptt()
        except _CAT_ERRORS:
            return None
        if self._state is PttState.TX and not keyed:
            return "rig_reported_rx"
        return None

    # ------------------------------------------------------------------ retour en RX

    def _ensure_cut(self, reason: str, latch_fault: bool = True) -> asyncio.Task:
        if not self._cut_running():
            self._cut_task = asyncio.get_running_loop().create_task(self._do_cut(reason, latch_fault))
        assert self._cut_task is not None
        return self._cut_task

    async def _rig_still_keyed(self) -> bool:
        try:
            return await self.link.client.get_ptt()
        except RigError:
            return False  # relecture impossible : on se fie à l'écriture réussie

    async def _do_cut(self, reason: str, latch_fault: bool) -> None:
        was_active = self._state is not PttState.RX
        # Verrou du défaut : seulement si une émission est EN JEU (celle de la station, ou le poste relu en émission au
        # micro). En réception (poste débranché : carte son perdue, STOP), un « T 0 » qui ne passe pas n'est pas une
        # émission qui résiste : on réessaie sans verrouiller (étape 418 : défaut fantôme après un câble USB retiré).
        latch_fault = latch_fault and (was_active or self.link.state.ptt is True)
        deadline = time.monotonic() + self.limits.unkey_deadline_s
        faulted = False
        while not self._closing:
            if latch_fault and not was_active and self.link.state.power == "off":
                # Coupure demandée EN RÉCEPTION (STOP, arrêt de la station) alors que le poste est éteint : rien à
                # couper, et « T 0 » ne passerait pas ; sans cela un défaut verrouillé bloquerait l'émission après
                # l'allumage. Une émission en cours, ou le RX de démarrage, gardent la règle stricte.
                break
            try:
                await self.link.client.write_ptt(False)
                if not await self._rig_still_keyed():
                    break
                emit_event(codes.ORT_5030, logger=log, detail="le poste relit encore « émission »")
            except _CAT_ERRORS as exc:
                if isinstance(exc, CatConnectionError) and not latch_fault:
                    # RX de démarrage : la liaison CAT s'établit, c'est attendu et sans gravité
                    log.debug("RX de démarrage en attente de la liaison CAT (%s)", exc)
                elif not latch_fault and self.link.state.power == "off":
                    # RX de démarrage, poste éteint : « T 0 » ne peut pas passer ; refait plus lentement, sans
                    # remplir le journal (aucune émission n'est permise tant qu'il n'est pas confirmé)
                    log.debug("RX de démarrage en attente : poste éteint (%s)", exc)
                    await asyncio.sleep(2.0)
                else:
                    emit_event(codes.ORT_5030, logger=log, detail=str(exc))
            if not faulted and time.monotonic() >= deadline:
                faulted = True
                if latch_fault:
                    self._fault = "unkey_failed"
                    self._report(codes.ORT_5020, delai_s=self.limits.unkey_deadline_s)
                    self._emit("fault")
                    self._spawn(self._fault_watch())
            await asyncio.sleep(self.limits.unkey_retry_s)
        else:
            return
        self._owner = None
        self._warning = False
        self._starting = False
        if was_active:
            self._last_cut_reason = reason
            self._cooldown_until = time.monotonic() + self.limits.rekey_cooldown_s
        self._set_state(PttState.RX, "cut" if was_active else "rx_confirmed")
