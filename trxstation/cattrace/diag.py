# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Mode diagnostic du traceur CAT (couche B, lot T4) : docs/trace-cat-cahier-des-charges.md § 1.3.

Un administrateur demande le mode (page, commande `cattrace` « diag_start ») : la passerelle écrit une DEMANDE à
durée bornée (`<state_dir>/cattrace/diag-request.json`). Le SUPERVISEUR relance rigctld, en réception confirmée
seulement, quand ce que rigctld applique (`diag-applied.json`, écrit à chaque lancement) diffère de la demande ; à
l'échéance (ou sur « diag_stop »), même chose dans l'autre sens : retour automatique, même si la passerelle est
arrêtée. rigctld lancé en mode diagnostic reçoit « -vvvvv -Z » ; son journal passe par une TUYAU lue par `Pump` :
seules les lignes utiles (hamlog.keep) vont dans `rigctld-b.log` (taille bornée), lu par la passerelle.

SÉCURITÉ : rigctld écrit son journal dans la tuyau ; une tuyau pleine le bloquerait (et « T 0 » avec lui). Le fil de
lecture ne fait donc QUE lire et ranger en mémoire (file bornée, les plus anciennes lignes tombent) ; l'écriture sur
le disque se fait dans un autre fil ; une erreur n'arrête jamais la lecture. Rien n'est jamais envoyé au poste.
Stdlib seulement (utilisé par le superviseur sous Windows et par trx-rigctld).
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import secrets
import threading
import time
from collections import deque
from pathlib import Path
from typing import IO

from .hamlog import keep

log = logging.getLogger(__name__)

SUBDIR = "cattrace"
REQUEST = "diag-request.json"
APPLIED = "diag-applied.json"
LOGFILE = "rigctld-b.log"
RESTART = "diag-restart.json"       # relance en cours voulue par le mode diagnostic (écrit par le superviseur)
PLANNED_WINDOW_S = 30.0             # pertes de liaison couvertes après cette relance (rigctld relancé en 2 à 3 s)
ARGS = ("-vvvvv", "-Z")             # journal le plus bavard, horodaté (octets échangés : Hamlib 5, vérifié)
MIN_MINUTES, MAX_MINUTES, DEFAULT_MINUTES = 1, 30, 5
MAX_LOG_BYTES = 20 * 1024 * 1024    # rigctld-b.log ; au-delà : renommé en .1 (un seul ancien gardé)
GRACE_S = 120.0                     # écriture coupée passé l'échéance + ce délai, même si rigctld n'est pas relancé
QUEUE_LINES = 50_000                # file entre les deux fils (lignes) : pleine = les plus anciennes tombent


def folder(state_dir: str | Path) -> Path:
    return Path(state_dir) / SUBDIR


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


# ------------------------------------------------------------------ demande (passerelle) et état voulu (superviseur)

def request(state_dir: str | Path, minutes: int, by: str = "", *, now: float | None = None) -> dict:
    """Demande le mode diagnostic pour `minutes` (1 à 30). Remplace une demande en cours (nouvel identifiant)."""
    minutes = max(MIN_MINUTES, min(MAX_MINUTES, int(minutes)))
    now = time.time() if now is None else now
    data = {"id": secrets.token_hex(4), "requested": round(now, 3), "until": round(now + minutes * 60, 3),
            "minutes": minutes, "by": str(by)[:64]}
    _write_json(folder(state_dir) / REQUEST, data)
    return data


def cancel(state_dir: str | Path) -> bool:
    """Fin demandée avant l'échéance : la demande disparaît, le superviseur remet rigctld en mode normal."""
    try:
        (folder(state_dir) / REQUEST).unlink()
        return True
    except FileNotFoundError:
        return False


def current_request(state_dir: str | Path) -> dict | None:
    return _read_json(folder(state_dir) / REQUEST)


def wanted(state_dir: str | Path, now: float | None = None) -> dict | None:
    """Demande EN COURS (échéance pas passée), sinon None."""
    req = current_request(state_dir)
    now = time.time() if now is None else now
    if req is None or not isinstance(req.get("until"), (int, float)) or req["until"] <= now:
        return None
    if not isinstance(req.get("id"), str):
        return None
    return req


def mark_applied(state_dir: str | Path, req: dict | None, pid: int, *, now: float | None = None) -> None:
    """Ce que rigctld applique à son lancement (écrit à CHAQUE lancement, mode normal compris)."""
    now = time.time() if now is None else now
    data = {"active": req is not None, "id": req["id"] if req else None, "until": req["until"] if req else None,
            "pid": pid, "started": round(now, 3)}
    with contextlib.suppress(OSError):
        _write_json(folder(state_dir) / APPLIED, data)


def applied(state_dir: str | Path) -> dict:
    """Ce que rigctld applique ; sans fichier (rigctld lancé par une ancienne version) : mode normal."""
    data = _read_json(folder(state_dir) / APPLIED) or {}
    return {"active": data.get("active") is True, "id": data.get("id"), "until": data.get("until"),
            "pid": data.get("pid"), "started": data.get("started")}


def needs_restart(state_dir: str | Path, now: float | None = None) -> tuple[bool, str]:
    """(relance nécessaire, clé de la cible) : la demande en cours et ce que rigctld applique diffèrent."""
    req = wanted(state_dir, now)
    cur = applied(state_dir)
    target = req["id"] if req else "normal"
    if req is None:
        return cur["active"], target
    return not (cur["active"] and cur["id"] == req["id"]), target


def mark_restarting(state_dir: str | Path, target: str, *, now: float | None = None) -> None:
    """Écrit par le superviseur JUSTE AVANT de relancer rigctld pour le mode diagnostic (étape 498) : la passerelle
    reconnaît la perte de liaison qui suit comme une « relance prévue » (ni erreur, ni trace figée)."""
    now = time.time() if now is None else now
    with contextlib.suppress(OSError):
        _write_json(folder(state_dir) / RESTART, {"at": round(now, 3), "target": str(target)[:16]})


def planned_restart(state_dir: str | Path, t: float) -> bool:
    """Vrai si une relance de rigctld voulue par le mode diagnostic explique une perte de liaison à l'heure `t`."""
    data = _read_json(folder(state_dir) / RESTART)
    at = data.get("at") if data else None
    return isinstance(at, (int, float)) and at - 1.0 <= t <= at + PLANNED_WINDOW_S


def command_for(command: list[str], req: dict | None) -> list[str]:
    """Commande de rigctld, avec « -vvvvv -Z » en mode diagnostic."""
    return [*command, *ARGS] if req is not None else list(command)


# ------------------------------------------------------------------ journal de rigctld (tuyau -> fichier borné)

class Pump:
    """Vide la sortie d'erreur de rigctld SANS JAMAIS la bloquer et écrit les lignes utiles dans un fichier borné."""

    def __init__(self, stream: IO[bytes], path: str | Path, until: float, *, max_bytes: int = MAX_LOG_BYTES,
                 grace_s: float = GRACE_S, clock=time.time):
        self.stream, self.path, self.until = stream, Path(path), until
        self.max_bytes, self.grace_s, self.clock = max_bytes, grace_s, clock
        self._queue: deque[bytes] = deque(maxlen=QUEUE_LINES)
        self._ready = threading.Event()
        self._closed = threading.Event()
        self.lines = self.kept = self.dropped = self.errors = 0
        self.rotate_failed = 0                    # renommages refusés (Windows : fichier ouvert ailleurs)
        self._reader = threading.Thread(target=self._read, name="cattrace-diag-read", daemon=True)
        self._writer = threading.Thread(target=self._write, name="cattrace-diag-write", daemon=True)

    def start(self) -> "Pump":
        self._reader.start()
        self._writer.start()
        return self

    def join(self, timeout: float | None = None) -> None:
        self._reader.join(timeout)
        self._writer.join(timeout)

    def _read(self) -> None:
        while True:
            try:
                line = self.stream.readline()
            except Exception:                         # noqa: BLE001 - lire toujours, quoi qu'il arrive
                self.errors += 1
                if self.errors > 1000:
                    break
                continue
            if not line:
                break                                 # rigctld terminé
            self.lines += 1
            if len(self._queue) == self._queue.maxlen:
                self.dropped += 1
            self._queue.append(line)
            self._ready.set()
        self._closed.set()
        self._ready.set()

    def _write(self) -> None:
        out = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            out = open(self.path, "ab")               # noqa: SIM115 - gardé ouvert, vidé à chaque lot
        except OSError:
            self.errors += 1
        try:
            while True:
                self._ready.wait(0.5)
                self._ready.clear()
                batch = []
                while self._queue:
                    batch.append(self._queue.popleft())
                if out is not None and batch and self.clock() <= self.until + self.grace_s:
                    out = self._store(out, batch)
                if self._closed.is_set() and not self._queue:
                    break
        finally:
            if out is not None:
                with contextlib.suppress(OSError):
                    out.close()

    def _store(self, out, batch: list[bytes]):
        try:
            for raw in batch:
                text = raw.decode("utf-8", "replace")
                if keep(text):
                    out.write(raw if raw.endswith(b"\n") else raw + b"\n")
                    self.kept += 1
            out.flush()
            if out.tell() > self.max_bytes:          # fichier trop gros : renommé, un neuf repart à zéro
                out.close()
                try:
                    os.replace(self.path, self.path.with_name(self.path.name + ".1"))
                except OSError:
                    # Windows refuse de renommer un fichier ouvert ailleurs (la passerelle le lit à cet instant) :
                    # on continue dans le même fichier, renommé au lot suivant (essai sous Windows, étape 647).
                    self.errors += 1
                    self.rotate_failed += 1
                out = open(self.path, "ab")          # noqa: SIM115
        except OSError:
            self.errors += 1
        return out


def start_logged(command: list[str], req: dict, state_dir: str | Path, *, popen=None, **popen_kwargs):
    """Lance rigctld en mode diagnostic (sortie d'erreur dans la tuyau vidée par `Pump`) -> (processus, pump)."""
    import subprocess
    popen = popen or subprocess.Popen
    proc = popen(command_for(command, req), stderr=subprocess.PIPE, **popen_kwargs)
    pump = Pump(proc.stderr, folder(state_dir) / LOGFILE, float(req["until"])).start()
    return proc, pump
