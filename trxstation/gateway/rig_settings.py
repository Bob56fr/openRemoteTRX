# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Réglages de menu du poste pour le pilotage à distance : lecture, bascule, remise en état, refus `rig_mod_mic`
(docs/bascule-distant-cahier-des-charges.md, lot 2). Aucune marque ni aucun modèle ici : les réglages viennent de la
fiche du poste (`trxstation/rigsettings`) et passent par son dialecte.

Règles de sécurité :
  * seules les commandes fabriquées par le dialecte d'après la fiche partent vers le poste (liste fermée de
    `RigctldClient.send_raw`) ; un client envoie un IDENTIFIANT de réglage, jamais une valeur ;
  * n'écrit QU'UN réglage dont la lecture et l'écriture sont prouvées (`verified_read`, `verified_write`) ;
  * jamais pendant une émission (verrou et refus de `PttController.rig_setting`) ;
  * valeurs d'origine ÉCRITES SUR DISQUE avant toute écriture (`reglages-poste.json`), remises au départ du dernier
    opérateur, avant l'extinction du poste, à l'arrêt de la passerelle et au démarrage après un plantage ;
  * réglage changé au poste entre-temps : laissé tel quel ;
  * lecture « à coup sûr » (poste qui vient de répondre, deux lectures identiques), sinon « inconnu » : jamais de
    bascule ni de refus sur une valeur incertaine ;
  * refus `rig_mod_mic` : source de modulation LUE sur le micro du poste dans le mode d'émission (réglage confirmé à
    l'afficheur, `verified_read`) ; illisible = pas de refus (règle « à coup sûr », cahier § 7).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Callable

from .. import rigsettings
from ..errors import codes
from ..errors.emit import emit_event
from .safety.ptt import Refused

log = logging.getLogger(__name__)

FILE_NAME = "reglages-poste.json"
MODES = ("never", "ask", "auto")
RETRY_S = 10.0                       # remise en état en attente : nouvel essai (poste revenu, émission finie)
TUNER_ROLES = ("tuner_auto", "tuner_ptt_start")
REASONS = {"startup": "démarrage de la station", "last_operator": "départ du dernier opérateur",
           "power_off": "extinction du poste", "station_stop": "arrêt de la station"}


class RigSettingsManager:
    def __init__(self, model: int, mode: str, link, ctrl, state_dir: str | Path, *,
                 operators: Callable[[], int] = lambda: 0, wall: Callable[[], float] = time.time,
                 tuner_used: bool = True):
        self.known = rigsettings.load(model)
        self.mode = mode if mode in MODES else "ask"
        self.link, self.ctrl = link, ctrl
        self.path = Path(state_dir) / FILE_NAME
        self.operators = operators          # nombre d'opérateurs connectés (visiteurs exclus)
        self.wall = wall
        self.tuner_used = tuner_used        # `[rig] tuner` : sans coupleur utilisé, ses réglages ne sont jamais changés
        self.values: dict[str, int | None] = {}      # dernière lecture sûre par identifiant
        self.failed: set[str] = set()
        self.saved: dict[str, dict] = self._load()   # id -> {"origin": v, "written": v}
        self._lock = asyncio.Lock()
        self._listeners: list[Callable[[dict], None]] = []
        self._wake = asyncio.Event()
        self._pending_told = False

    # ------------------------------------------------------------------ état

    @property
    def available(self) -> bool:
        return bool(self.known.settings)

    @property
    def pending_restore(self) -> bool:
        return bool(self.saved)

    def writable(self, s: rigsettings.Setting) -> bool:
        return (self.mode != "never" and s.remote is not None and s.verified_read and s.verified_write
                and self.known.codec.CAN_WRITE and (self.tuner_used or s.role not in TUNER_ROLES))

    def handles(self, role: str) -> bool:
        """La station sait régler elle-même un réglage de ce rôle (fenêtre ou bascule automatique) : l'ancien avis du
        même sujet (fenêtre « TOT du poste désactivé ») n'a plus lieu d'être (une seule fenêtre, cahier § 6)."""
        return any(self.writable(s) for s in self.known.all_of(role))

    def state_of(self, s: rigsettings.Setting) -> str:
        value = self.values.get(s.id)
        entry = self.saved.get(s.id)
        if s.id in self.failed:
            return "failed"
        if value is None:
            return "unknown"
        if entry is not None and value == entry.get("written"):
            return "switched"
        if s.remote is None:
            return "read_only"
        if value == s.remote:
            return "ok"
        return "to_change" if self.writable(s) else "read_only"

    def items(self) -> list[dict]:
        out = []
        for s in self.known.settings:
            value = self.values.get(s.id)
            out.append({"id": s.id, "role": s.role, "label": s.label,
                        "current": s.name_of(value) if value is not None else None,
                        "current_class": s.class_of(value),
                        "remote": s.name_of(s.remote) if s.remote is not None else None,
                        "verified": s.verified_read, "state": self.state_of(s)})
        return out

    def summary(self) -> dict:
        """Pour le fichier d'état (menu 2.11 de la console, trx-monitor, tableau de bord 1.3) : mêmes champs que le
        message `rig_settings`, plus le nombre de réglages basculés."""
        items = self.items()
        return {"mode": self.mode, "items": items, "pending_restore": self.pending_restore,
                "switched": sum(1 for i in items if i["state"] == "switched")}

    def message(self) -> dict:
        return {"type": "rig_settings", "mode": self.mode, "items": self.items(), "pending_restore": self.pending_restore}

    def add_listener(self, callback: Callable[[dict], None]) -> None:
        self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[dict], None]) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _changed(self) -> None:
        message = self.message()
        for callback in list(self._listeners):
            try:
                callback(message)
            except Exception:                              # noqa: BLE001 : un client ne gêne pas les autres
                emit_event(codes.ORT_4018, logger=log, trace=True, erreur="envoi des réglages du poste")

    # ------------------------------------------------------------------ fichier

    def _load(self) -> dict[str, dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            emit_event(codes.ORT_5046, logger=log, reglages="fichier illisible", raison=str(self.path))
            return {}
        out = {}
        for ident, entry in (data.get("settings") or {}).items() if isinstance(data, dict) else ():
            s = self.known.by_id(ident)
            if (s is not None and isinstance(entry, dict) and entry.get("origin") in s.values
                    and entry.get("written") in s.values):
                out[ident] = {"origin": entry["origin"], "written": entry["written"]}
        return out

    def _save(self) -> None:
        """Écriture atomique ; fichier effacé quand plus rien n'est à remettre. Lève OSError (la bascule s'arrête)."""
        if not self.saved:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"at": self.wall(), "settings": self.saved}, ensure_ascii=False), encoding="utf-8")
        try:
            tmp.chmod(0o644)
        except OSError:
            pass
        tmp.replace(self.path)

    # ------------------------------------------------------------------ lectures

    async def _read(self, s: rigsettings.Setting) -> int | None:
        """Deux lectures identiques, sinon None. Jamais d'exception."""
        codec, client = self.known.codec, self.link.client
        found = []
        for _ in range(2):
            try:
                text = await client.send_raw(codec.read_command(self.known.address, s))
            except Exception:                              # noqa: BLE001 : refus, délai, liaison
                return None
            value = codec.parse_read(self.known.address, s, text)
            if value is None or value not in s.values:
                return None
            found.append(value)
        return found[0] if found[0] == found[1] else None

    async def _rig_answers(self) -> bool:
        if not self.link.state.connected or self.link.state.power == "off":
            return False
        try:
            await self.link.client.get_frequency()
        except Exception:                                  # noqa: BLE001 : poste muet
            return False
        return True

    async def read_all(self) -> None:
        answers = await self._rig_answers()
        for s in self.known.settings:
            self.values[s.id] = await self._read(s) if answers else None

    # ------------------------------------------------------------------ écriture

    async def _write(self, s: rigsettings.Setting, value: int) -> bool:
        """Écrit puis relit (à coup sûr) ; True si la valeur relue est celle écrite."""
        codec = self.known.codec
        try:
            reply = await self.link.client.send_raw(codec.write_command(self.known.address, s, value))
        except Exception as exc:                           # noqa: BLE001
            emit_event(codes.ORT_5047, logger=log, reglage=s.label, detail=str(exc) or type(exc).__name__)
            return False
        if codec.parse_write(self.known.address, s, reply) is False:
            emit_event(codes.ORT_5047, logger=log, reglage=s.label, detail="refusé par le poste")
            return False
        readback = await self._read(s)
        self.values[s.id] = readback
        if readback != value:
            emit_event(codes.ORT_5047, logger=log, reglage=s.label, detail=f"relu {s.name_of(readback)}")
            return False
        return True

    # ------------------------------------------------------------------ connexion d'un opérateur

    async def on_operator(self, client_id: str) -> None:
        """Connexion d'un OPÉRATEUR : lecture, puis bascule si la station est en « auto ». Ne lève jamais."""
        if not self.available:
            return
        try:
            async with self._lock:
                await self.read_all()
            if self.mode == "auto":
                ids = [s.id for s in self.known.settings if self.state_of(s) == "to_change"]
                if ids:
                    await self.apply(ids, client_id)
        except Refused:
            pass                                           # émission en cours, poste éteint : rien, réessayé plus tard
        except Exception:                                  # noqa: BLE001 : la connexion continue
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur=f"réglages du poste pour {client_id}")
        self._changed()

    async def apply(self, ids: list[str], by: str) -> dict:
        """Bascule des réglages demandés. Refused si impossible (mode « never », émission, poste éteint)."""
        if self.mode == "never":
            raise Refused("rig_settings_never", "la station ne touche jamais aux réglages du poste (station.toml, [rig_settings])")
        settings = [s for s in self.known.settings if s.id in ids and self.writable(s)]
        if not settings:
            raise Refused("rig_settings_nothing", "aucun de ces réglages ne peut être changé par la station")
        switched, failed = [], []
        async with self._lock, self.ctrl.rig_setting():    # Refused « tx_active », « rig_off » hors réception
            if not await self._rig_answers():
                raise Refused("cat_error", "le poste ne répond pas")
            todo = []
            for s in settings:
                value = await self._read(s)
                self.values[s.id] = value
                if value is None:
                    failed.append(s.id)
                elif value != s.remote:
                    todo.append((s, value))
            for s, origin in todo:                          # origines sur disque AVANT la première écriture
                self.saved.setdefault(s.id, {"origin": origin, "written": s.remote})
            try:
                self._save()
            except OSError as exc:
                for s, _ in todo:
                    self.saved.pop(s.id, None)
                raise Refused("rig_settings_file", f"valeurs d'origine impossibles à enregistrer ({exc})") from exc
            for s, origin in todo:
                if await self._write(s, s.remote):
                    switched.append(s.id)
                    self.failed.discard(s.id)
                    continue
                failed.append(s.id)
                self.failed.add(s.id)
                if self.values.get(s.id) != origin:
                    await self._write(s, origin)              # relecture fausse : origine remise
                if self.values.get(s.id) == origin:
                    self.saved.pop(s.id, None)               # rien n'a changé : rien à remettre
            try:
                self._save()
            except OSError:
                emit_event(codes.ORT_5046, logger=log, reglages="fichier de remise en état", raison="écriture")
        if switched:
            emit_event(codes.ORT_5043, logger=log, client=by,
                       reglages=", ".join(self._label(i) for i in switched))
        self._changed()
        return {"switched": switched, "failed": failed}

    def _label(self, ident: str) -> str:
        s = self.known.by_id(ident)
        return f"{s.label} = {s.name_of(s.remote)}" if s is not None and s.remote is not None else ident

    # ------------------------------------------------------------------ remise en état

    async def restore(self, reason: str) -> bool:
        """Remet les réglages basculés. True si plus rien n'est à remettre. Jamais pendant une émission ; ne lève
        jamais."""
        if not self.saved:
            return True
        try:
            async with self._lock, self.ctrl.rig_setting():
                if not await self._rig_answers():
                    self._tell_pending(reason)
                    return False
                restored, left = [], []
                for ident, entry in list(self.saved.items()):
                    s = self.known.by_id(ident)
                    if s is None:
                        self.saved.pop(ident)
                        continue
                    value = await self._read(s)
                    self.values[ident] = value
                    if value is None:
                        continue                              # illisible : gardé, nouvel essai plus tard
                    if value != entry["written"]:
                        self.saved.pop(ident)                 # changé au poste entre-temps : laissé
                        left.append(ident)
                        emit_event(codes.ORT_5045, logger=log, reglage=s.label, valeur=s.name_of(value))
                        continue
                    if await self._write(s, entry["origin"]):
                        self.saved.pop(ident)
                        self.failed.discard(ident)
                        restored.append(f"{s.label} = {s.name_of(entry['origin'])}")
                self._save()
        except Refused:
            self._tell_pending(reason)
            return False
        except Exception:                                  # noqa: BLE001
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur="remise en état des réglages du poste")
            return False
        if restored:
            emit_event(codes.ORT_5044, logger=log, reglages=", ".join(restored), raison=REASONS.get(reason, reason))
        if self.saved:
            self._tell_pending(reason)
        else:
            self._pending_told = False
        self._changed()
        return not self.saved

    def _tell_pending(self, reason: str) -> None:
        if self._pending_told:
            return                                         # une seule ligne par attente, jamais en boucle
        self._pending_told = True
        emit_event(codes.ORT_5046, logger=log, reglages=", ".join(self._label(i) for i in self.saved),
                   raison=REASONS.get(reason, reason))

    def wake(self) -> None:
        """Un opérateur est parti : remise en état tentée tout de suite par `run`."""
        self._wake.set()

    async def run(self, stop: asyncio.Event) -> None:
        """Remise en état quand plus aucun opérateur n'est connecté (départ du dernier, démarrage après un plantage),
        réessayée toutes les RETRY_S tant qu'il reste quelque chose à remettre."""
        while not stop.is_set():
            if self.saved and self.operators() == 0:
                await self.restore("startup" if not self.values else "last_operator")
            self._wake.clear()
            stopper = asyncio.ensure_future(stop.wait())
            waker = asyncio.ensure_future(self._wake.wait())
            await asyncio.wait({stopper, waker}, timeout=RETRY_S, return_when=asyncio.FIRST_COMPLETED)
            for task in (stopper, waker):
                task.cancel()

    # ------------------------------------------------------------------ prise d'émission

    async def tx_refusal(self, mode: str | None) -> str | None:
        """Appelé par PttController AVANT chaque prise d'émission (sous son verrou) : texte du refus si la source de
        modulation est lue sur le micro du poste dans ce mode ; None sinon (valeur illisible comprise)."""
        for s in self.known.all_of("modulation_source"):
            if not s.verified_read or not s.applies_to(mode):
                continue
            value = await self._read(s)
            if value is None:
                continue
            self.values[s.id] = value
            if s.class_of(value) == "local_mic":
                wanted = s.name_of(s.remote) if s.remote is not None else "?"
                return (f"Le micro du poste est ouvert dans ce mode ({s.label} = {s.name_of(value)}) : votre voix ne "
                        f"passerait pas seule et le son de la pièce du poste partirait sur l'air. Réglez le poste pour "
                        f"le distant ou mettez {s.label} sur {wanted} au poste.")
        return None
