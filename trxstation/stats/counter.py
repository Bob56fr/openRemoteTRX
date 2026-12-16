# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Compteur du temps d'émission (statistiques d'usage, cahier § 8 et § 8.1, lot ST1) : `tx-counter.json`.

Secondes d'émission CONFIRMÉE depuis l'installation, rangées deux fois : par client qui a PRIS l'émission
(`android`, `android_auto`, `web` par navigateur, `autre`) et par bande de la porteuse lue à la prise (`bands.py`).
Les deux rangements portent les MÊMES secondes entières : la somme des bandes égale toujours celle des clients.

Règles (sécurité d'émission) :
- LECTURE SEULE de l'état du PTT : abonné à `PttController.add_listener`, il ne touche ni au PTT, ni à la porte
  audio, ni au superviseur ; l'écouteur ne fait que des calculs en mémoire, l'écriture du fichier part dans un fil à
  part (jamais d'attente disque sur le chemin d'une coupure) ; toute erreur est avalée (ORT-1022).
- Émission locale (micro du poste) NON comptée (décision de l'utilisateur, Q6) : seul un état TX AVEC propriétaire
  (un client de la station) compte.
- `origin` (`app`, `auto`, `web`) est DÉCLARÉ par le client : il ne sert qu'au rangement, jamais à autoriser.
- Fichier abîmé : recompté à partir de zéro (copie gardée en `.abime`, ORT-1021), la passerelle continue.
- Écrit de façon atomique toutes les 60 s pendant une émission et au retour en réception : un plantage perd au plus
  une minute.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..errors import codes
from ..errors.emit import emit_event
from .bands import BANDS, BROWSERS, band_of

log = logging.getLogger(__name__)

FILE_NAME = "tx-counter.json"
FORMAT = 1
FLUSH_S = 60.0
CLIENTS = ("android", "android_auto", "web", "autre")
ORIGINS = {"app": "android", "auto": "android_auto", "web": "web"}   # champ `origin` des commandes d'émission
MAX_SECONDS = 10**9                                                    # borne du contrat (31 ans d'émission)


def empty() -> dict[str, Any]:
    return {"v": FORMAT, "clients": {"android": 0, "android_auto": 0, "web": {b: 0 for b in BROWSERS}, "autre": 0},
            "bandes": {b: 0 for b in BANDS}}


def _count(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not 0 <= value <= MAX_SECONDS:
        raise ValueError("nombre de secondes invalide")
    return int(value)


def parse(raw: Any) -> dict[str, Any]:
    """Contenu du fichier -> compteur ; ValueError s'il est abîmé. Une case absente vaut 0 (case ajoutée par une
    version plus récente du contrat), une case inconnue est oubliée ; la somme des bandes doit égaler celle des
    clients (sinon le fichier n'est pas de nous)."""
    if not isinstance(raw, dict) or raw.get("v") != FORMAT:
        raise ValueError("format inconnu")
    clients, bandes = raw.get("clients"), raw.get("bandes")
    if not isinstance(clients, dict) or not isinstance(bandes, dict) or not isinstance(clients.get("web", {}), dict):
        raise ValueError("structure inattendue")
    data = empty()
    for key in ("android", "android_auto", "autre"):
        data["clients"][key] = _count(clients.get(key, 0))
    for key in BROWSERS:
        data["clients"]["web"][key] = _count(clients.get("web", {}).get(key, 0))
    for key in BANDS:
        data["bandes"][key] = _count(bandes.get(key, 0))
    if total(data) != sum(data["bandes"].values()):
        raise ValueError("bandes et clients ne concordent pas")
    return data


def total(data: dict[str, Any]) -> int:
    c = data["clients"]
    return c["android"] + c["android_auto"] + c["autre"] + sum(c["web"].values())


def write_atomic(path: Path, data: dict[str, Any]) -> None:
    """Fichier temporaire + os.replace (un lecteur ne voit jamais un fichier à moitié écrit) ; OSError remonte."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-tx-counter-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o644)                     # rien de secret : relu par trx-stats et la console
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read(path: Path) -> dict[str, Any] | None:
    """Lecture SEULE pour la console et trx-stats : None si absent ou abîmé (rien n'est renommé ni journalisé)."""
    try:
        return parse(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


@dataclass
class _Run:
    owner: str
    client: str                 # android, android_auto, web, autre
    browser: str                # famille si client == web, sinon ""
    band: str
    mark: float                 # instant (horloge monotone) jusqu'où les secondes sont rangées
    carry: float = 0.0          # fraction de seconde pas encore rangée


class TxCounter:
    def __init__(self, path: str | Path, *, carrier: Callable[[], int | None] | None = None,
                 clock: Callable[[], float] = time.monotonic, flush_s: float = FLUSH_S):
        self.path = Path(path)
        self.carrier = carrier or (lambda: None)   # fréquence d'émission relue à la prise (PttController.tx_carrier)
        self.clock, self.flush_s = clock, flush_s
        self._lock = threading.Lock()              # données lues par le fil d'écriture
        self._origins: dict[str, tuple[str, str]] = {}
        self._run: _Run | None = None
        self._write_failed = False
        self._saving: asyncio.Task | None = None
        self._dirty = False
        self.data = self._load()

    # ------------------------------------------------------------------ fichier

    def _load(self) -> dict[str, Any]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return empty()                          # première fois : créé au premier retour en réception
        except OSError as exc:
            emit_event(codes.ORT_1021, logger=log, fichier=str(self.path), detail=str(exc)[:120])
            return empty()
        try:
            return parse(json.loads(text))
        except ValueError as exc:
            try:                                    # copie gardée pour comprendre, puis recompté à partir de zéro
                os.replace(self.path, self.path.with_name(self.path.name + ".abime"))
            except OSError:
                pass
            emit_event(codes.ORT_1021, logger=log, fichier=str(self.path), detail=str(exc)[:120])
            return empty()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self.data))

    def _write(self, data: dict[str, Any]) -> None:
        try:
            write_atomic(self.path, data)
        except OSError as exc:
            if not self._write_failed:              # une fois par panne, pas à chaque minute
                emit_event(codes.ORT_1022, logger=log, fichier=str(self.path), erreur=str(exc)[:120])
            self._write_failed = True
        else:
            self._write_failed = False

    async def _save_loop(self) -> None:
        while self._dirty:
            self._dirty = False
            await asyncio.to_thread(self._write, self.snapshot())

    def _schedule_save(self) -> None:
        """Depuis l'écouteur du PTT (boucle asyncio) : jamais d'attente ici."""
        self._dirty = True
        if self._saving is None or self._saving.done():
            try:
                self._saving = asyncio.get_running_loop().create_task(self._save_loop())
            except RuntimeError:                    # hors boucle (tests synchrones) : écrit tout de suite
                self._dirty = False
                self._write(self.snapshot())

    # ------------------------------------------------------------------ origine déclarée par le client

    def note(self, client_id: str, origin: str | None, browser: str = "") -> None:
        """Commande qui prend l'émission (`toggle`, `cw_arm`, `selcall_send`) : d'où vient-elle ? Absent = autre.
        Gardé par compte jusqu'à la prochaine commande (la reprise de la CW en V2 garde celle de l'armement)."""
        client = ORIGINS.get(origin or "", "autre")
        self._origins[client_id] = (client, (browser if browser in BROWSERS else "autre") if client == "web" else "")

    # ------------------------------------------------------------------ écouteur du PTT

    def on_ptt(self, snap) -> None:
        """PttController.add_listener : calculs en mémoire seulement ; ne lève jamais."""
        try:
            owner = getattr(snap, "owner", None)
            transmitting = getattr(snap, "state", "") == "TX" and bool(owner)
            run = self._run
            if run is not None and (not transmitting or owner != run.owner):
                self._accrue(self.clock())
                self._run = None
                self._schedule_save()
            if transmitting and self._run is None:
                client, browser = self._origins.get(owner, ("autre", ""))
                self._run = _Run(owner, client, browser, band_of(self.carrier()), self.clock())
        except Exception:                           # noqa: BLE001 : le compteur ne gêne jamais l'émission
            emit_event(codes.ORT_1022, logger=log, trace=True, fichier=str(self.path), erreur="voir la trace")

    def _accrue(self, now: float) -> None:
        run = self._run
        if run is None:
            return
        elapsed = run.carry + max(0.0, now - run.mark)
        whole = int(elapsed)
        run.carry, run.mark = elapsed - whole, now
        if whole <= 0:
            return
        with self._lock:
            c = self.data["clients"]
            if run.client == "web":
                c["web"][run.browser or "autre"] = min(MAX_SECONDS, c["web"][run.browser or "autre"] + whole)
            else:
                c[run.client] = min(MAX_SECONDS, c[run.client] + whole)
            self.data["bandes"][run.band] = min(MAX_SECONDS, self.data["bandes"][run.band] + whole)

    # ------------------------------------------------------------------ cycle de vie

    async def run(self, stop: asyncio.Event) -> None:
        """Toutes les `flush_s` pendant une émission : secondes rangées et fichier réécrit."""
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), self.flush_s)
            except asyncio.TimeoutError:
                pass
            if self._run is not None:
                try:
                    self._accrue(self.clock())
                    self._schedule_save()
                except Exception:                   # noqa: BLE001
                    emit_event(codes.ORT_1022, logger=log, trace=True, fichier=str(self.path), erreur="voir la trace")

    async def close(self) -> None:
        """Arrêt de la passerelle : secondes en cours rangées, fichier écrit."""
        try:
            self._accrue(self.clock())
            if self._saving is not None and not self._saving.done():
                await asyncio.wait_for(asyncio.shield(self._saving), 5)
            await asyncio.to_thread(self._write, self.snapshot())
        except Exception:                           # noqa: BLE001
            emit_event(codes.ORT_1022, logger=log, trace=True, fichier=str(self.path), erreur="voir la trace")
