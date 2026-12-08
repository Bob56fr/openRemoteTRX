# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Couche B du traceur CAT dans la passerelle (lot T4) : lit, hors de la boucle, le journal filtré de rigctld en mode
diagnostic (`<state_dir>/cattrace/rigctld-b.log`, écrit par diag.Pump) et en donne les blocs au traceur.

Lecture seule : un fichier lu, rien n'est jamais envoyé au poste. Démarre à la FIN du fichier (l'ancien contenu
n'est pas rejoué) ; fichier renommé ou raccourci (diag.Pump : .1) = relu depuis le début.
"""
from __future__ import annotations

import asyncio
import contextlib
import time
from pathlib import Path

from . import diag
from .hamlog import HamlogParser

INTERVAL_S = 0.5
MAX_READ = 4 * 1024 * 1024        # octets lus par tour au plus (le reste au tour suivant)
NO_BYTES_AFTER = 40               # commandes vues sans aucune trame : ce rigctld n'écrit pas les octets


class LayerBReader:
    def __init__(self, state_dir: str | Path, tracer, *, interval: float = INTERVAL_S, clock=time.time):
        self.state_dir, self.tracer, self.interval, self.clock = Path(state_dir), tracer, interval, clock
        self.path = diag.folder(state_dir) / diag.LOGFILE
        self.parser = HamlogParser()
        self._offset, self._ident = self._end()
        self._rest = b""
        self.blocks = self.commands = 0
        self.errors = 0
        self._status: dict = {"requested": None, "applied": None}
        tracer.layer_b = self

    def _end(self) -> tuple[int, tuple | None]:
        try:
            st = self.path.stat()
        except OSError:
            return 0, None
        return st.st_size, (st.st_dev, st.st_ino)

    def read_new(self) -> list[dict]:
        """Lignes ajoutées depuis le dernier tour -> blocs terminés (appelé dans un fil séparé)."""
        self._refresh_status()
        try:
            st = self.path.stat()
        except OSError:
            return []
        ident = (st.st_dev, st.st_ino)
        if ident != self._ident or st.st_size < self._offset:   # renommé (.1) ou recréé : depuis le début
            self._ident, self._offset, self._rest = ident, 0, b""
        if st.st_size == self._offset:
            return []
        with open(self.path, "rb") as fh:
            fh.seek(self._offset)
            data = fh.read(MAX_READ)
        self._offset += len(data)
        data = self._rest + data
        lines = data.split(b"\n")
        self._rest = lines.pop()                                 # ligne pas encore finie
        blocks: list[dict] = []
        for raw in lines:
            blocks += self.parser.feed(raw.decode("utf-8", "replace"))
        self.blocks += len(blocks)
        self.commands += sum(1 for b in blocks if b["source"] == "client")
        return blocks

    def request(self, minutes: int, by: str = "") -> dict:
        """Demande du mode diagnostic (fil séparé) ; état rafraîchi tout de suite pour la page."""
        req = diag.request(self.state_dir, minutes, by, now=self.clock())
        self._refresh_status()
        return req

    def cancel(self) -> bool:
        done = diag.cancel(self.state_dir)
        self._refresh_status()
        return done

    def planned_restart(self, t: float) -> bool:
        """Perte de liaison à l'heure `t` due à une relance de rigctld voulue par le mode diagnostic (étape 498) ?
        Petit fichier lu seulement sur une perte de liaison (rare)."""
        try:
            return diag.planned_restart(self.state_dir, t)
        except Exception:                                        # noqa: BLE001 - dans le doute : une vraie erreur
            return False

    def _refresh_status(self) -> None:
        now = self.clock()
        req = diag.current_request(self.state_dir)
        self._status = {"requested": req, "wanted": diag.wanted(self.state_dir, now) is not None,
                        "applied": diag.applied(self.state_dir), "now": round(now, 3)}

    def status(self) -> dict:
        """État du mode diagnostic pour la page (lu dans le fil du lecteur, jamais dans la boucle)."""
        st = self._status
        req, cur = st.get("requested") or None, st.get("applied") or {}
        active = bool(cur.get("active")) and req is not None and cur.get("id") == req.get("id") and st.get("wanted")
        return {
            "requested": bool(st.get("wanted")), "until": req.get("until") if req else None,
            "minutes": req.get("minutes") if req else None, "by": req.get("by") if req else None,
            "active": bool(active), "applied": bool(cur.get("active")), "since": cur.get("started"),
            "blocks": self.blocks, "frames": self.parser.frames, "commands": self.commands,
            # rigctld en mode diagnostic, des commandes vues, mais aucun octet : ce Hamlib ne les écrit pas
            "no_bytes": bool(cur.get("active")) and self.commands >= NO_BYTES_AFTER and self.parser.frames == 0,
            "errors": self.errors,
        }

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                blocks = await asyncio.to_thread(self.read_new)
                if blocks:
                    self.tracer.record_blocks(blocks)
            except Exception:                                    # noqa: BLE001 - le traceur ne gêne jamais
                self.errors += 1
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(stop.wait(), self.interval)
