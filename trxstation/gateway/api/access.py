# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Rôles et présence : opérateurs et visiteurs en réception seule (docs/visiteurs-cahier-des-charges.md).

  * rôle lu dans [[clients]] à l'admission, jamais choisi par le client ;
  * quotas séparés : un visiteur ne prend jamais la place d'un opérateur ;
  * `listeners_need_operator` : visiteurs admis seulement si un opérateur est connecté, et déconnectés
    `operator_grace_s` après la perte du dernier opérateur s'il ne revient pas ;
  * pseudos à la place des identifiants dans tout ce qui part vers un autre client ;
  * liste blanche des commandes d'un visiteur : rien qui touche au poste ni à la station.
Pur Python, horloges injectables : testé sans aiortc. N'a AUCUN lien avec le PTT : un visiteur n'est jamais
enregistré auprès du PttController (session.py).
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from dataclasses import dataclass, field
from datetime import date

from ...config import Access, ClientAuth
from .protocol import COMMANDS
from ...errors import codes
from ...errors.emit import emit_event

OPERATOR, LISTENER = "operator", "listener"
log = logging.getLogger(__name__)

# Liste blanche d'un visiteur : relire l'état, recevoir (ou non) les balayages du spectre HF chez lui. Tout le reste
# est refusé, y compris une commande ajoutée plus tard. LISTENER_REFUSED n'est là que pour le test qui oblige à
# classer chaque nouvelle commande (tests/test_access.py) : le refus ne dépend PAS de cette liste.
# net_ping / net_pong / net_report : sonde réseau, la qualité de SON lien (rien n'est enregistré pour un visiteur)
LISTENER_COMMANDS = frozenset({"get_state", "spectrum_watch", "net_ping", "net_pong", "net_report",
                               "set_lang"})                    # sa propre langue : n'agit ni sur le poste ni sur les autres
LISTENER_REFUSED = frozenset({
    "toggle", "stop", "heartbeat", "set_frequency", "set_mode", "set_squelch", "set_function", "set_level",
    "set_offset", "memory_save", "memory_delete", "memory_recall", "layout_get", "layout_save", "layout_reset",
    "spectrum_set", "beeps_set", "local_release", "bug_report", "selcall_activate", "selcall_rearm",
    "selcall_deactivate", "selcall_options", "selcall_send", "selcall_calibrate", "listener_kick", "listeners_reopen",
    "listeners_open", "host_info", "voice_profiles", "voice_profile_save", "voice_profile_delete",
    "swr_plan", "swr_start", "swr_cancel", "swr_last", "breizh_set", "breizh_reactivate", "breizh_log",
    "net_backlog", "net_stats", "net_clear", "net_thresholds", "net_vpn_ignore", "net_export",
    "friends",                      # présence de groupe : opérateurs seulement
    "sdr",                          # module SDR : opérateurs seulement (lot S1a)
    "monitoring",                   # monitoring inter-stations : opérateurs seulement (lot R5)
    "diffusion",                    # diffusion en direct : opérateurs seulement (lot D2)
    "journal",                      # journal de trafic : opérateurs seulement (données personnelles)
    "cattrace",                     # traceur CAT : administrateurs seulement (lecture seule)
    "express",                      # installation express : opérateurs seulement (lot E3)
    "sstv",                         # réception SSTV et galerie : opérateurs seulement (lot SS1b)
    "ft8_set",                      # mode FT8 : change le mode et la fréquence du poste (lot W1b)
    "ft8_arm", "ft8_send", "ft8_stop", "ft8_stop_after",   # émission FT8 (lot W2) : opérateurs seulement
    "ft8_qso",                      # enchaînement d'un QSO FT8 (lot W3a) : opérateurs seulement
    "sstv_upload", "sstv_tot_ack", "sstv_send", "sstv_stop",   # émission SSTV (lot SS2a) : opérateurs seulement
    "digital_calibrate",            # étalonnage numérique : une émission (lot N2)
    "digital_check",                # contrôle des réglages du poste avant une émission numérique (lot N3)
    "digital_mod_level_set",        # niveau du poste mis à 50 % (étape 609) : écrit un menu du poste
    "freedv_set",                   # mode FreeDV de la station : opérateurs seulement (le visiteur en voit l'état)
    "power_on", "power_off",        # allumage et extinction du poste : opérateurs seulement (le visiteur voit « éteint »)
    "cw_arm", "cw_disarm",          # manipulation CW (étape 413) : opérateurs seulement
    "wol_wake", "wol_probe",        # Wake-on-LAN : opérateurs seulement
    "sqlvox_sample",                # banc du SQLvox (étape 497) : opérateurs seulement
    "host_shutdown",                # arrêt du PC de la station (étape 429) : administrateurs seulement
    "rig_settings_apply",           # réglages de menu du poste (cahier « bascule-distant ») : opérateurs seulement
    "scan_start", "scan_stop", "scan_skip", "scan_return", "scan_exclude_add", "scan_exclude_remove",
    "scan_template_save", "scan_template_delete"})   # scan de fréquences : opérateurs seulement (le visiteur voit l'état)
assert LISTENER_COMMANDS <= set(COMMANDS)

MESSAGES = {
    "account_disabled": "Ce compte est désactivé sur la station.",
    "account_expired": "Ce compte a expiré.",
    "account_changed": "Compte modifié sur la station : reconnecte-toi.",
    "listeners_off": "L'écoute des visiteurs n'est pas ouverte sur cette station.",
    "listeners_full": "Nombre maximal de visiteurs atteint.",
    "operators_full": "La station est occupée (trop de connexions).",
    "operator_absent": "L'opérateur n'est pas connecté à la station : l'écoute des visiteurs n'est possible qu'en sa présence.",
    "too_many_forbidden": "Trop de commandes refusées : connexion fermée.",
    "kicked": "Déconnecté par l'opérateur de la station.",
    "station_overload": "Station surchargée : écoute des visiteurs suspendue pour protéger la station.",
    "listeners_closed": "L'opérateur a fermé l'écoute des visiteurs.",
    # accès par Internet (rf-diy.com, lot R1b) : visiteurs seulement par la box ou un VPN
    "tunnel_listener": "Les visiteurs ne peuvent pas passer par l'accès par Internet (rf-diy.com) : demande à l'opérateur l'adresse directe de la station.",
    # arrêt / redémarrage de l'ordinateur par openRemoteTRX Console (menus 1.5 et 1.6, étape 417)
    "host_poweroff": "L'ordinateur de la station s'arrête (openRemoteTRX Console) : plus de connexion possible tant qu'il n'est pas rallumé sur place.",
    "host_reboot": "L'ordinateur de la station redémarre (openRemoteTRX Console) : reconnecte-toi dans quelques minutes.",
}


class ListenerSwitch:
    """Commutateur « Écoute des visiteurs » de l'OPÉRATEUR (page, application ; demande de l'utilisateur du 2026-10-30) :
    mémorisé dans state_dir/listeners.json, FERMÉ par défaut et si le fichier est illisible. Il ne fait qu'ouvrir ou
    fermer ce que station.toml permet ([access] max_listeners)."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path is not None else None
        self.open = False
        if self.path is not None:
            try:
                self.open = json.loads(self.path.read_text(encoding="utf-8")).get("open") is True
            except (OSError, ValueError, AttributeError):
                self.open = False

    def set(self, on: bool) -> None:
        self.open = bool(on)
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".listeners-", suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump({"open": self.open}, handle)
            from ...status import replace_atomic
            replace_atomic(tmp, self.path)
        except OSError as exc:                     # gardé en mémoire : effet immédiat, perdu au redémarrage
            emit_event(codes.ORT_1008, logger=log, fonction="Écoute des visiteurs", erreur=str(exc),
                       effet="gardé jusqu'au redémarrage")
HTTP_STATUS = {"listeners_full": 503, "operators_full": 503}     # le reste : 403


class AccessRefused(Exception):
    def __init__(self, reason: str, message: str = ""):
        self.reason, self.message = reason, message or MESSAGES.get(reason, reason)
        self.status = HTTP_STATUS.get(reason, 403)
        super().__init__(self.message)


@dataclass
class Connection:
    client_id: str
    role: str
    secret: str                      # empreinte à l'admission : un mot de passe changé ferme la connexion
    number: int                      # « Visiteur 3 » quand le compte n'a pas de pseudo
    source: str = ""
    since: float = 0.0               # horloge monotone
    open: bool = False               # canal de contrôle ouvert (session démarrée)
    agent: str = ""                  # « page Windows », « android 0.66.0 »… (déclaré par le client, tableau de bord)


@dataclass
class _Grace:
    started: float
    members: set[str] = field(default_factory=set)     # visiteurs présents au départ : peuvent se reconnecter pendant l'attente


class AccessControl:
    def __init__(self, clients: list[ClientAuth], settings: Access, *, clock: Callable[[], float] = time.monotonic,
                 today: Callable[[], date] = date.today):
        self.clock, self.today = clock, today
        self.accounts: dict[str, ClientAuth] = {}
        self.settings = settings
        self.connections: dict[str, Connection] = {}
        self._grace: _Grace | None = None
        self._numbers = 0
        self.guard = None                # OverloadGuard (overload.py) : écoute suspendue quand la station souffre
        self.switch = ListenerSwitch()   # commutateur de l'opérateur (gateway/main : fichier dans state_dir)
        self.reload(clients, settings)

    # ------------------------------------------------------------------ comptes

    def reload(self, clients: list[ClientAuth], settings: Access) -> None:
        """Nouvelle liste de comptes et réglages (station.toml relu et VALIDE). Les connexions devenues invalides
        sont rendues par `due()`."""
        self.accounts = {c.id: c for c in clients}
        self.settings = settings

    def role(self, client_id: str) -> str:
        account = self.accounts.get(client_id)
        return account.role if account is not None and account.role == LISTENER else OPERATOR

    def _problem(self, client_id: str, conn: Connection | None = None) -> str:
        """Motif qui interdit ce compte (vide = admis côté compte)."""
        account = self.accounts.get(client_id)
        if account is None:
            return "account_changed"
        if account.enabled is not True:
            return "account_disabled"
        if account.expired(self.today()):
            return "account_expired"
        if conn is not None and (conn.role != self.role(client_id) or conn.secret != _secret(account)):
            return "account_changed"
        return ""

    # ------------------------------------------------------------------ admission

    def operator_present(self) -> bool:
        return any(c.role == OPERATOR and c.open for c in self.connections.values())

    def admit(self, client_id: str, source: str = "", agent: str = "") -> Connection:
        """Appelé APRÈS la vérification du mot de passe et la fermeture d'une ancienne connexion du même compte, sans
        attente entre la vérification et l'enregistrement (boucle asyncio : pas de course entre deux offres)."""
        reason = self._problem(client_id)
        if reason:
            raise AccessRefused(reason)
        role = self.role(client_id)
        others = [c for c in self.connections.values() if c.client_id != client_id]
        s = self.settings
        if role == LISTENER:
            if s.max_listeners <= 0:
                raise AccessRefused("listeners_off")
            if not self.switch.open:
                raise AccessRefused("listeners_closed")
            if self.guard is not None and self.guard.suspended:
                raise AccessRefused("station_overload", self.guard.message())
            if sum(c.role == LISTENER for c in others) >= s.max_listeners:
                raise AccessRefused("listeners_full")
            if s.listeners_need_operator and not self.operator_present():
                grace = self._grace
                if grace is None or client_id not in grace.members:     # pendant l'attente : seul un visiteur déjà là revient
                    raise AccessRefused("operator_absent")
        elif sum(c.role == OPERATOR for c in others) >= s.max_operators:
            raise AccessRefused("operators_full")
        self._numbers += 1
        conn = Connection(client_id, role, _secret(self.accounts[client_id]), self._numbers, source[:64], self.clock(),
                          agent=agent[:64])
        self.connections[client_id] = conn
        return conn

    def opened(self, client_id: str) -> None:
        conn = self.connections.get(client_id)
        if conn is not None:
            conn.open = True
            if conn.role == OPERATOR:
                self._grace = None                      # un opérateur revient : rien n'est coupé

    def closed(self, client_id: str) -> None:
        conn = self.connections.pop(client_id, None)
        if conn is not None and conn.role == OPERATOR and conn.open and not self.operator_present():
            self._start_grace()

    def _start_grace(self) -> None:
        self._grace = _Grace(self.clock(), {c.client_id for c in self.connections.values() if c.role == LISTENER})

    def due(self) -> list[tuple[str, str]]:
        """Connexions à fermer maintenant, avec leur motif (appelé chaque seconde par la passerelle)."""
        out = [(cid, reason) for cid, conn in self.connections.items() if (reason := self._problem(cid, conn))]
        listeners = [cid for cid, c in self.connections.items() if c.role == LISTENER]
        if not self.settings.listeners_need_operator or self.operator_present():
            self._grace = None
        elif listeners:
            if self._grace is None:                     # commutateur passé à true sans opérateur connecté
                self._start_grace()
            elif self.clock() - self._grace.started >= self.settings.operator_grace_s:
                out += [(cid, "operator_absent") for cid in listeners]
        if self.settings.max_listeners <= 0:            # fonction coupée sur la station
            out += [(cid, "listeners_off") for cid in listeners]
        elif not self.switch.open:                       # fermée par l'opérateur
            out += [(cid, "listeners_closed") for cid in listeners]
        seen: set[str] = set()
        return [(cid, reason) for cid, reason in out if not (cid in seen or seen.add(cid))]

    def grace_remaining(self) -> float | None:
        if self._grace is None or not self.settings.listeners_need_operator or self.operator_present():
            return None
        return max(0.0, self.settings.operator_grace_s - (self.clock() - self._grace.started))

    # ------------------------------------------------------------------ noms et présence

    def pseudo(self, client_id: str) -> str:
        """Nom montré aux AUTRES connectés : jamais l'identifiant du compte."""
        account = self.accounts.get(client_id)
        if account is not None and account.pseudo:
            return account.pseudo
        conn = self.connections.get(client_id)
        if self.role(client_id) == LISTENER:
            return f"Visiteur {conn.number}" if conn is not None else "Visiteur"
        return "Opérateur"

    def public_owner(self, owner: str | None) -> str | None:
        """Propriétaire de l'émission tel qu'un visiteur le voit (pseudo ; « local » et None inchangés)."""
        if owner is None or owner not in self.accounts:
            return owner
        return self.pseudo(owner)

    def presence(self, role: str) -> dict:
        """`state.presence` : nombres et pseudos pour tous ; identifiants et origines pour un opérateur seulement."""
        now = self.clock()
        live = [c for c in self.connections.values() if c.open]
        people: dict[tuple[str, str], dict] = {}
        for c in sorted(live, key=lambda c: c.since):
            key = (c.role, self.pseudo(c.client_id))
            entry = people.setdefault(key, {"pseudo": key[1], "role": c.role, "since_s": int(now - c.since), "count": 0})
            entry["count"] += 1
        remaining = self.grace_remaining()
        out = {"operators": sum(c.role == OPERATOR for c in live), "listeners": sum(c.role == LISTENER for c in live),
               "max_listeners": self.settings.max_listeners,
               "open": self.switch.open and self.settings.max_listeners > 0,
               "suspended": self.guard.status() if self.guard is not None else None,
               "grace_remaining_s": None if remaining is None else round(remaining),
               "people": list(people.values())}
        if role == OPERATOR:
            out["connections"] = [{"id": c.client_id, "pseudo": self.pseudo(c.client_id), "role": c.role,
                                   "source": c.source, "since_s": int(now - c.since), "agent": c.agent} for c in live]
        return out


def _secret(account: ClientAuth) -> str:
    return account.password_hash or account.token


def listener_muted(settings: Access, cfg, frequency_hz) -> bool:
    """Silence pour les visiteurs : réception hors [[bands]] (sauf listeners_outside_bands). Fréquence inconnue :
    silence, par prudence. Liste de bandes vide : silence permanent."""
    if settings.listeners_outside_bands:
        return False
    if not isinstance(frequency_hz, (int, float)) or isinstance(frequency_hz, bool) or frequency_hz <= 0:
        return True
    return not cfg.tx_allowed(frequency_hz)
