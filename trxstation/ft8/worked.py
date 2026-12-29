# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Indicatifs et pays déjà contactés d'après le journal de trafic (FT8 lot W3c, filtre « Nouveaux »).

Le module « journal » est le SEUL à écrire ses bases (`<state_dir>/journal/journal-<activité>.sqlite`) ; ici, une
lecture SEULE (`mode=ro`), refaite seulement quand le fichier a changé, hors du chemin du décodage (appelée après
l'envoi d'un créneau, dans un fil). QSO comptés : les QSO VALIDÉS (les brouillons « probables » ne sont pas des
contacts confirmés). Activité « cb » : indicatifs seulement (un identifiant CB n'a pas de pays).

`new` d'un message : "country" (pays jamais contacté), "call" (indicatif jamais contacté, pays déjà contacté ou
inconnu), False (déjà contacté), None (journal absent ou illisible, message sans émetteur, ou notre indicatif).
"""
from __future__ import annotations

import logging
import sqlite3
import threading
from dataclasses import dataclass, field
from pathlib import Path

from ..journal import model

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Snapshot:
    calls: frozenset[str] = field(default_factory=frozenset)
    countries: frozenset[str] = field(default_factory=frozenset)


class Worked:
    def __init__(self, folder: Path | str, cty=None) -> None:
        self.folder = Path(folder)
        self.cty = cty
        self._snap: dict[str, _Snapshot] = {}         # activité -> dernier relevé lisible
        self._stamp: dict[str, tuple] = {}            # activité -> (taille, date) des fichiers relevés
        self._lock = threading.Lock()                 # un relevé à la fois (fil du décodage)
        self._warned = False

    def path(self, activity: str) -> Path:
        return self.folder / f"journal-{activity}.sqlite"

    def _country(self, call: str) -> str | None:
        if self.cty is None or not call:
            return None
        try:
            m = self.cty.lookup(call)
        except Exception:                             # noqa: BLE001 : un pays inconnu n'empêche rien
            return None
        return m.entity.name if m is not None else None

    def _files_stamp(self, p: Path) -> tuple | None:
        out = []
        for f in (p, p.with_name(p.name + "-wal")):
            try:
                st = f.stat()
            except OSError:
                if f == p:
                    return None
                out.append(None)
                continue
            out.append((st.st_size, st.st_mtime_ns))
        return tuple(out)

    def refresh(self, freq_hz: int | None) -> None:
        """Relit la base de l'activité de [freq_hz] si elle a changé depuis le dernier relevé."""
        if not freq_hz:
            return
        act = model.activity_of(int(freq_hz))
        p = self.path(act)
        with self._lock:
            stamp = self._files_stamp(p)
            if stamp is None:                         # pas encore de journal : « Nouveaux » inconnu
                self._snap.pop(act, None)
                self._stamp.pop(act, None)
                return
            if self._stamp.get(act) == stamp and act in self._snap:
                return
            try:
                conn = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=1.0)
                try:
                    rows = conn.execute("SELECT DISTINCT call_key, call FROM qso "
                                        "WHERE status = 'valid' AND call_key IS NOT NULL").fetchall()
                finally:
                    conn.close()
            except Exception as exc:                  # noqa: BLE001 : base verrouillée, abîmée… : dernier relevé gardé
                if not self._warned:
                    self._warned = True
                    log.info("FT8 : journal de trafic illisible pour « Nouveaux » (%s) : dernier relevé gardé", str(exc)[:120])
                return
            calls = frozenset(str(k).upper() for k, _ in rows if k)
            countries: frozenset[str] = frozenset()
            if act != "cb":
                countries = frozenset(c for c in (self._country(str(call or k)) for k, call in rows) if c)
            self._snap[act] = _Snapshot(calls, countries)
            self._stamp[act] = stamp

    def new(self, sender: str, country: str | None, freq_hz: int | None, mycall: str = "") -> str | bool | None:
        if not sender or not freq_hz:
            return None
        act = model.activity_of(int(freq_hz))
        snap = self._snap.get(act)
        if snap is None:
            return None
        key = model.base_call(sender.upper(), act).upper()
        if mycall and key == model.base_call(mycall.upper(), act).upper():
            return None
        if act != "cb" and country and country not in snap.countries:
            return "country"
        if key not in snap.calls:
            return "call"
        return False
