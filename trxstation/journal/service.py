# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Module « journal » du bus (lot J1 ; contrat docs/protocole-journal.md).

Il n'a AUCUN droit sur le poste : il lit les événements `ptt` et `freq_mode` (et l'état à sa connexion), tient le
journal technique des émissions, ouvre les brouillons des QSO probables et répond aux commandes `journal` des
OPÉRATEURS relayées par la passerelle. Ses messages ne vont qu'aux opérateurs (`scope: "operators"`).

Lancé par le superviseur quand « journal » est dans [modules] run :
    python -m trxstation.journal.service --config /etc/trx-remote/station.toml
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import logging.handlers
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import __version__
from .. import config as cfgmod
from ..errors import codes
from ..errors.emit import emit_event
from ..cluster import cty as ctymod
from . import adif, destinations as destmod, fields as fieldsmod, keyfile, lookup as lookupmod, model, probable
from .store import JournalStore, StoreRefused

log = logging.getLogger("trxstation.journal")

TICK_S = 5.0
SETTINGS = "settings.json"
EXPORT_PART = 48_000          # octets par morceau (canal de données des clients limité à 64 ko)
EXPORT_KEEP_S = 120.0
ACTIONS = ("info", "list", "get", "save", "validate", "delete", "restore", "mark", "history", "note", "settings",
           "export", "suggest", "lookup")
READ_ONLY = ("info", "list", "get", "history", "export", "suggest", "lookup")
CTY_CHECK_S = 60.0            # cty.dat du Cluster DX relu s'il a changé (pays pendant la frappe, lot J3)
# Annuaires (lot J4) : journal.key relu s'il change ; indicatif absent gardé un jour ; pauses après une erreur ;
# au plus LOOKUP_PER_MIN recherches sur Internet par minute (quotas des services)
KEY_CHECK_S = 30.0
NOT_FOUND_TTL_MS = 24 * 3600 * 1000
PAUSE_S = {"auth": 600.0, "network": 60.0, "format": 60.0}
LOOKUP_PER_MIN = 20
PURGE_EVERY_S = 3600.0
# Destinations (lot J6) : envoi en tâche de fond, nouvel essai après RETRY_S * 2^essais (plafond RETRY_MAX_S) ; un QSO
# en attente le reste tant que la destination existe (PC éteint plusieurs jours) ; état lu par la console
RETRY_S = 30.0
RETRY_MAX_S = 900.0
SEND_BATCH = 50
DEST_STATUS = "destinations.json"


class Refused(Exception):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def default_config_path() -> Path:
    from ..paths import default_config_path as d     # même règle que les autres outils
    return d()


def _arg_int(args: dict, name: str, lo: int, hi: int, default: int | None = None) -> int | None:
    v = args.get(name, default)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise Refused("journal_args", f"{name} : entier entre {lo} et {hi}")
    return v


class JournalService:
    def __init__(self, cfg: cfgmod.Config, bus_client=None, *, clock: Callable[[], float] = time.time,
                 folder: Path | None = None, key_file: Path | None = None,
                 opener: Callable[..., Any] | None = None) -> None:
        self.cfg, self.bus, self.clock = cfg, bus_client, clock
        self.jc = cfg.journal
        self.folder = folder or Path(cfg.supervisor.state_dir) / "journal"
        self.stores: dict[str, JournalStore] = {}
        self.freq: int | None = None
        self.mode: str | None = None
        self.ptt = False
        self._tx: dict | None = None               # émission en cours : début, fréquence, mode, opérateur
        self._drafts: dict[str, tuple[str, str]] = {}   # brouillon probable ouvert -> (activité, id)
        self.tracker = probable.Tracker(self.load_settings())
        self._exports: dict[tuple, tuple[float, bytes]] = {}
        self._owner: str | None = None             # opérateur de la dernière émission (brouillon ouvert après)
        self._cty = ctymod.Cty()                   # table vide tant que le Cluster DX n'a pas téléchargé cty.dat
        self._cty_mtime: float | None = None
        self._cty_checked = float("-inf")
        self.key_file = key_file                   # journal.key (secrets des annuaires) ; None = aucun
        self._opener = opener                      # essais : faux urlopen
        self._accounts: dict[str, dict[str, str]] = {}
        self._key_problem = ""
        self._key_mtime: tuple[int, int] | None = None
        self._key_checked = float("-inf")
        self._directories: dict[str, Any] = {}
        self._dir_problems: dict[str, str] = {}    # source -> "auth" / "network" / "format" (dernière erreur)
        self._paused: dict[str, float] = {}
        self._fetch_times: list[float] = []
        self._inflight: set[str] = set()
        self._lookup_lock = asyncio.Lock()
        self._lookup_tasks: set[asyncio.Task] = set()
        self._last_purge = float("-inf")
        self._destinations: list[destmod.Destination] = []
        self._dest_status: dict[str, dict] = {}    # id -> dernier succès, dernière erreur (fichier destinations.json)
        self._send_task: asyncio.Task | None = None
        self._status_written = ""
        self.ft8_active = False                    # QSO FT8 enchaîné en cours : pas de « QSO probable » (doublon)

    # ------------------------------------------------------------- réglages et bases
    def load_settings(self) -> probable.Thresholds:
        try:
            data = json.loads((self.folder / SETTINGS).read_text(encoding="utf-8")).get("probable", {})
            th = probable.Thresholds(**{k: data[k] for k in data if k in probable.Thresholds.LIMITS or k == "enabled"})
            th.check()
            return th
        except FileNotFoundError:
            return probable.Thresholds()
        except Exception:
            emit_event(codes.ORT_6202, logger=log, trace=True, contexte="réglages des QSO probables illisibles")
            return probable.Thresholds()

    def thresholds_dict(self) -> dict:
        th = self.tracker.th
        return {k: getattr(th, k) for k in ("enabled", "min_tx_s", "min_passes", "min_rx_s", "freq_tol_hz",
                                            "close_after_s")}

    def activities(self) -> list[str]:
        return ["ra", "cb"] if self.jc.cb else ["ra"]

    def open_stores(self) -> None:
        for act in self.activities():
            path = self.folder / f"journal-{act}.sqlite"
            try:
                self.stores[act] = JournalStore(path, act)
            except Exception as exc:
                emit_event(codes.ORT_6201, logger=log, trace=True, fichier=str(path), detail=str(exc)[:200])

    def store(self, args: dict) -> JournalStore:
        act = args.get("activity", "ra")
        if act not in self.activities():
            if act == "cb":                              # poste hors des bandes radioamateur, journal CB pas activé
                raise Refused("journal_cb_off", "journal CB non activé ([journal] cb, menu « Journal de trafic »)")
            raise Refused("journal_activity", f"activité non tenue sur cette station : {act}")
        s = self.stores.get(act)
        if s is None:
            raise Refused("journal_off", "base du journal indisponible (voir le journal de la station)")
        return s

    def cty(self) -> ctymod.Cty:
        """Table des pays du Cluster DX (`<state_dir>/cluster/cty.dat`, lecture seule) ; vide si absente."""
        now = self.clock()
        if now - self._cty_checked >= CTY_CHECK_S:
            self._cty_checked = now
            path = self.folder.parent / "cluster" / "cty.dat"
            try:
                mtime = path.stat().st_mtime
            except OSError:
                mtime = None
            if mtime != self._cty_mtime:
                self._cty_mtime = mtime
                self._cty = ctymod.load_or_empty(path)[0] if mtime is not None else ctymod.Cty()
        return self._cty

    def suggest(self, s: JournalStore, args: dict) -> dict:
        """Grand clavier (lot J3) : indicatifs du journal qui contiennent le texte tapé, pays d'après le préfixe (RA)."""
        text = args.get("text")
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 64:
            raise Refused("journal_args", "text : 1 à 64 caractères")
        text = text.strip()
        if s.activity == "ra":
            text = text.upper()
        out: dict = {"text": text, "calls": s.suggest(text), "country": None, "continent": None}
        if s.activity == "ra":
            m = self.cty().lookup(text)
            if m is not None:
                out["country"], out["continent"] = m.entity.name, m.continent
        return out

    # ------------------------------------------------------------------ annuaires (lot J4)
    def accounts(self) -> dict[str, dict[str, str]]:
        """Comptes de journal.key (relu s'il a changé) ; jamais envoyés à un client."""
        now = self.clock()
        if self.key_file is not None and now - self._key_checked >= KEY_CHECK_S:
            self._key_checked = now
            try:                                         # date ET taille : deux écritures dans le même instant
                st = self.key_file.stat()                # (horloge du système de fichiers) restent distinguées
                mtime = (st.st_mtime_ns, st.st_size)
            except OSError:
                mtime = None
            if mtime != self._key_mtime:
                self._key_mtime = mtime
                try:
                    (self._accounts, self._destinations), self._key_problem = keyfile.read_all(self.key_file), ""
                except keyfile.KeyFileError as exc:
                    self._accounts, self._destinations, self._key_problem = {}, [], str(exc)
                    log.info("journal.key refusé : %s", exc)
                self._directories.clear()
                self._dir_problems.clear()
                self._paused.clear()
        return self._accounts

    def sources(self) -> list[str]:
        """Annuaires interrogés, dans l'ordre de [journal] lookup, seulement ceux qui ont un compte."""
        acc = self.accounts()
        return [s for s in self.jc.lookup if s in acc]

    def _ttl_ms(self) -> int:
        return int(self.jc.lookup_cache_days) * 24 * 3600 * 1000

    def card(self, s: JournalStore, key: str, call: str, now_ms: int, refresh: bool = False) -> tuple[dict, list[str]]:
        """Fiche fusionnée depuis le cache ; (fiche, sources à interroger sur Internet)."""
        order = self.sources()
        cards: dict[str, dict | None] = {}
        missing: list[str] = []
        fetched = 0
        for src in order:
            got = s.lookup_get(key, src)
            if got is None:
                missing.append(src)
                continue
            at, data = got
            found = bool(data.get("found"))
            age = now_ms - at
            if refresh or age > (self._ttl_ms() if found else NOT_FOUND_TTL_MS):
                missing.append(src)
            cards[src] = data.get("fields") if found else None
            fetched = max(fetched, at)
        fields, origin = lookupmod.merge(order, cards)
        return {"call": call, "call_key": key, "found": bool(fields), "fields": fields, "sources": origin,
                "fetched_ms": fetched or None}, missing

    def lookup_problems(self) -> list[dict]:
        if self._key_problem:
            return [{"source": "*", "kind": "keyfile"}]
        if self.jc.lookup and not self.sources():
            return [{"source": "*", "kind": "nokey"}]
        return [{"source": src, "kind": k} for src, k in self._dir_problems.items()]

    def lookup(self, s: JournalStore, args: dict) -> dict:
        """Fiche annuaire (cahier § 8) : réponse IMMÉDIATE depuis le cache ; ce qui manque est cherché sur Internet en
        tâche de fond (le bus traite une commande à la fois) et arrive par un message `lookup` aux opérateurs."""
        call = fieldsmod.clean({"call": args.get("call")}, s.activity).get("call")
        if not call:
            raise Refused("journal_call", "indicatif obligatoire")
        refresh = args.get("refresh", False)
        if not isinstance(refresh, bool):
            raise Refused("journal_args", "refresh : vrai ou faux")
        if s.activity != "ra" or not self.jc.lookup:
            return {"call": call, "call_key": call, "found": False, "fields": {}, "sources": {}, "fetched_ms": None,
                    "pending": False, "problems": []}
        key = model.base_call(call, "ra")
        now_ms = int(self.clock() * 1000)
        card, missing = self.card(s, key, call, now_ms, refresh)
        pending = bool(missing) and self._start_fetch(s, key, call, missing)
        return {**card, "pending": pending, "problems": self.lookup_problems()}

    def _start_fetch(self, s: JournalStore, key: str, call: str, missing: list[str]) -> bool:
        now = self.clock()
        todo = [src for src in missing if self._paused.get(src, 0.0) <= now]
        self._fetch_times = [t for t in self._fetch_times if now - t < 60.0]
        if not todo or key in self._inflight or len(self._fetch_times) >= LOOKUP_PER_MIN:
            return key in self._inflight
        self._fetch_times.append(now)
        self._inflight.add(key)
        task = asyncio.get_running_loop().create_task(self._fetch(s, key, call, todo))
        self._lookup_tasks.add(task)
        task.add_done_callback(self._lookup_tasks.discard)
        return True

    def _directory(self, src: str):
        d = self._directories.get(src)
        if d is None:
            acc = self._accounts[src]
            kw = {"opener": self._opener} if self._opener is not None else {}
            d = self._directories[src] = lookupmod.make(src, acc["user"], acc["password"], **kw)
        return d

    async def _fetch(self, s: JournalStore, key: str, call: str, todo: list[str]) -> None:
        try:
            async with self._lookup_lock:                     # une recherche à la fois (sessions des annuaires)
                for src in todo:
                    if src not in self._accounts:
                        continue
                    d = self._directory(src)
                    try:
                        fields = await asyncio.to_thread(d.fetch, key)
                    except lookupmod.LookupFailed as exc:
                        self._dir_problems[src] = exc.kind
                        self._paused[src] = self.clock() + PAUSE_S.get(exc.kind, 60.0)
                        log.info("annuaire %s : %s (%s)", src, exc.kind, exc)
                        continue
                    self._dir_problems.pop(src, None)
                    s.lookup_put(key, src, int(self.clock() * 1000), {"found": fields is not None, "fields": fields or {}})
            card, _ = self.card(s, key, call, int(self.clock() * 1000))
            if self.bus is not None:
                try:
                    await self.bus.client_message(kind="lookup", scope="operators", activity=s.activity,
                                                  card={**card, "pending": False, "problems": self.lookup_problems()})
                except Exception:
                    pass                                      # bus coupé : le client redemandera
        except Exception:
            emit_event(codes.ORT_6202, logger=log, trace=True, contexte="recherche dans les annuaires")
        finally:
            self._inflight.discard(key)

    def purge_lookups(self) -> None:
        now = self.clock()
        if now - self._last_purge < PURGE_EVERY_S:
            return
        self._last_purge = now
        limit = int(now * 1000) - self._ttl_ms()
        for s in self.stores.values():
            s.lookup_purge(limit)

    def station_fields(self, activity: str) -> dict:
        out = {}
        call = self.jc.callsign if activity == "ra" else self.jc.cb_callsign
        if call:
            out["station_callsign"] = call
        if self.jc.locator:
            out["my_gridsquare"] = self.jc.locator
        return out

    # ------------------------------------------------------------- bus
    def setup(self) -> None:
        if self.bus is not None:
            self.bus.on_call = self.on_call
            self.bus.on_event = self.on_event
            self.bus.on_connect = lambda: asyncio.ensure_future(self.load_state())
            self.bus.on_gap = lambda: asyncio.ensure_future(self.load_state())
            self.bus.metrics = lambda: {"drafts": len(self._drafts)}

    async def load_state(self) -> None:
        self.ft8_active = False                    # passerelle (re)connectée : aucun QSO FT8 en cours connu
        try:
            st = await self.bus.get_state()
        except Exception:
            return
        if isinstance(st, dict):
            await self.on_event("freq_mode", {"freq": st.get("freq"), "mode": st.get("mode")})

    async def on_event(self, name: str, data: dict) -> None:
        if not isinstance(data, dict):
            return
        if name == "freq_mode":
            f, m = data.get("freq"), data.get("mode")
            if isinstance(f, int) and not isinstance(f, bool) and f > 0:
                self.freq = f
            if isinstance(m, str) and m:
                self.mode = m[:16]
        elif name == "ft8_qso":
            await self.on_ft8_qso(data)
        elif name == "ptt":
            active = bool(data.get("active"))
            owner = data.get("owner") if isinstance(data.get("owner"), str) else None
            if active and not self.ptt:
                await self.tx_on(owner)
            elif not active and self.ptt:
                await self.tx_off(data.get("reason") if isinstance(data.get("reason"), str) else None)
            self.ptt = active

    async def on_ft8_qso(self, data: dict) -> None:
        """QSO FT8 enchaîné par la passerelle (lot W3a) : pendant le QSO, pas de brouillon probable ; à la fin, la
        fiche d'un QSO complet devient un QSO VALIDÉ d'origine `decoded`, envoyé aux destinations."""
        if data.get("active") is True:
            self.ft8_active = True
            return
        self.ft8_active = False
        record = data.get("record")
        if not isinstance(record, dict) or not self.jc.enabled:
            return
        try:
            freq = record.get("freq_hz")
            if isinstance(freq, bool) or not isinstance(freq, int) or freq <= 0:
                return
            act = model.activity_of(freq)
            s = self.stores.get(act) or self.stores.get("ra")
            if s is None:
                return
            keep = ("call", "freq_hz", "mode", "rst_sent", "rst_rcvd", "time_on_ms", "time_off_ms", "gridsquare", "operator")
            f = fieldsmod.clean({k: record[k] for k in keep if k in record}, s.activity)
            who = str(record.get("operator") or "")[:64]
            now_ms = int(self.clock() * 1000)
            q = s.create("decoded", {**self.station_fields(s.activity), **f}, by=who, now_ms=now_ms)
            q = s.validate(q["id"], q["revision"], by=who, now_ms=now_ms)
            self.enqueue(s, q)
            await self.notify(s.activity, q["id"])
        except Exception:
            emit_event(codes.ORT_6202, logger=log, trace=True, contexte="fiche d'un QSO FT8")

    async def tx_on(self, owner: str | None) -> None:
        now = self.clock()
        self._tx = {"start": now, "freq": self.freq, "mode": self.mode, "owner": owner}
        if self.ft8_active:
            return                                 # QSO FT8 enchaîné : fiche exacte à la fin, pas de brouillon
        if self.freq and self.mode and self.jc.enabled:
            await self.apply(self.tracker.tx_on(now, self.freq, self.mode))

    async def tx_off(self, reason: str | None) -> None:
        now, tx, self._tx = self.clock(), self._tx, None
        if tx is None or not self.jc.enabled:
            return
        if tx["freq"] and tx["mode"]:
            act = model.activity_of(tx["freq"])
            s = self.stores.get(act) or self.stores.get("ra")
            if s is not None:
                try:
                    s.add_tx(int(tx["start"] * 1000), int(now * 1000), tx["freq"], tx["mode"], operator=tx["owner"],
                             reason=(reason or "")[:32] or None)
                except Exception:
                    emit_event(codes.ORT_6202, logger=log, trace=True, contexte="journal des émissions")
        self._owner = tx["owner"]
        if self.ft8_active:
            return
        await self.apply(self.tracker.tx_off(now))

    async def tick(self) -> None:
        await self.apply(self.tracker.tick(self.clock()))
        self.purge_lookups()
        self.start_sending()

    # ------------------------------------------------------------- destinations (lot J6)
    def destinations(self) -> list[destmod.Destination]:
        self.accounts()                                   # journal.key relu s'il a changé
        return self._destinations

    def enqueue(self, s: JournalStore, q: dict) -> None:
        """QSO validé : en file pour chaque destination active de son activité (une seule fois par destination)."""
        if q.get("status") != "valid":
            return
        ids = [d.id for d in self.destinations() if d.enabled and d.activity == s.activity]
        if ids and s.outbox_add(q["id"], int(q["revision"]), ids, int(self.clock() * 1000)):
            self.start_sending()

    def start_sending(self) -> None:
        if self._send_task is not None and not self._send_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._send_task = loop.create_task(self.send_pending())

    async def send_pending(self) -> None:
        """Une passe d'envoi : les QSO dus, une destination muette n'est plus essayée pendant la passe."""
        try:
            dests = {d.id: d for d in self.destinations()}
            down: set[str] = set()
            tried: set[str] = set()
            for s in list(self.stores.values()):
                for row in s.outbox_due(int(self.clock() * 1000), SEND_BATCH):
                    did, qid, tries = row["destination"], row["qso_id"], int(row["tries"])
                    d = dests.get(did)
                    if d is None or d.activity != s.activity:
                        s.outbox_set(qid, did, "skipped", tries=tries, error="destination")
                        continue
                    if not d.enabled or did in down:
                        continue
                    try:
                        q = s.get(qid)
                    except Exception:
                        q = None
                    if q is None or q.get("status") != "valid":
                        s.outbox_set(qid, did, "skipped", tries=tries, error="status")
                        continue
                    wait = destmod.UDP_NEXT_WAIT_S if did in tried else destmod.UDP_FIRST_WAIT_S
                    tried.add(did)
                    kw = {"opener": self._opener} if self._opener is not None else {}
                    try:
                        await asyncio.to_thread(destmod.send, d, q, wait_s=wait, **kw)
                    except destmod.DeliveryFailed as exc:
                        st = self._dest_status.setdefault(did, {})
                        st.update({"last_error": exc.kind, "last_error_ms": int(self.clock() * 1000)})
                        if exc.kind == "rejected":
                            s.outbox_set(qid, did, "failed", tries=tries + 1, error=str(exc)[:120])
                            log.info("destination %s : QSO refusé (%s)", did, exc)
                            continue
                        delay = min(RETRY_S * 2 ** min(tries, 10), RETRY_MAX_S)
                        s.outbox_set(qid, did, "pending", tries=tries + 1,
                                     next_try_ms=int((self.clock() + delay) * 1000), error=exc.kind)
                        down.add(did)
                        log.info("destination %s : %s, nouvel essai dans %d s", did, exc.kind, delay)
                        continue
                    s.outbox_set(qid, did, "sent", tries=tries + 1)
                    st = self._dest_status.setdefault(did, {})
                    st.update({"last_ok_ms": int(self.clock() * 1000), "last_error": None})
            self.write_dest_status()
        except Exception:
            emit_event(codes.ORT_6202, logger=log, trace=True, contexte="envoi vers les destinations")

    def dest_status(self) -> dict:
        """État des destinations pour la console (aucune clé, aucune adresse) : file et dernier résultat."""
        counts: dict[str, dict[str, int]] = {}
        for s in self.stores.values():
            for did, c in s.outbox_counts().items():
                tot = counts.setdefault(did, {})
                for k, n in c.items():
                    tot[k] = tot.get(k, 0) + n
        out = {}
        for d in self._destinations:
            c = counts.get(d.id, {})
            st = self._dest_status.get(d.id, {})
            out[d.id] = {"pending": c.get("pending", 0), "sent": c.get("sent", 0), "failed": c.get("failed", 0),
                         "last_ok_ms": st.get("last_ok_ms"), "last_error": st.get("last_error"),
                         "last_error_ms": st.get("last_error_ms")}
        return {"destinations": out}

    def write_dest_status(self) -> None:
        data = self.dest_status()
        text = json.dumps(data, sort_keys=True)
        if text == self._status_written:
            return
        from ..presence.store import write_json
        try:
            write_json(self.folder / DEST_STATUS, {**data, "updated_ms": int(self.clock() * 1000)}, private=False)
            self._status_written = text
        except OSError:
            pass

    async def apply(self, events: list) -> None:
        """Brouillons des QSO probables : ouverts, mis à jour (heure de fin), oubliés quand ils se ferment."""
        changed = set()
        for kind, d in events:
            key = f"{d.freq_hz}:{d.mode}:{d.time_on}"
            try:
                if kind == "opened":
                    act = model.activity_of(d.freq_hz)
                    s = self.stores.get(act)
                    if s is None:                       # activité CB non tenue : aucun brouillon
                        continue
                    mode = model.adif_mode(d.mode) or ("SSB", None)
                    f = {"time_on_ms": int(d.time_on * 1000), "time_off_ms": int(d.time_off * 1000),
                         "freq_hz": d.freq_hz, "mode": mode[0], "submode": mode[1],
                         "rst_sent": model.default_rst(mode[0]), "rst_rcvd": model.default_rst(mode[0]),
                         "operator": self._owner,
                         **self.station_fields(act)}
                    q = s.create("probable", {k: v for k, v in f.items() if v is not None}, by="station",
                                 now_ms=int(self.clock() * 1000))
                    self._drafts[key] = (act, q["id"])
                    changed.add(act)
                elif kind == "updated" and key in self._drafts:
                    act, qid = self._drafts[key]
                    s = self.stores[act]
                    s.conn.execute("UPDATE qso SET time_off_ms = ?, updated_ms = ?, revision = revision + 1 "
                                   "WHERE id = ? AND status = 'draft'",
                                   (int(d.time_off * 1000), int(self.clock() * 1000), qid))
                    changed.add(act)
                elif kind == "closed":
                    self._drafts.pop(key, None)
            except Exception:
                emit_event(codes.ORT_6202, logger=log, trace=True, contexte="brouillon d'un QSO probable")
        for act in changed:
            await self.notify(act)

    async def notify(self, activity: str, changed: str | None = None) -> None:
        if self.bus is None or activity not in self.stores:
            return
        drafts = [{k: q.get(k) for k in ("id", "origin", "call", "time_on_ms", "freq_hz", "mode", "revision")}
                  for q in self.stores[activity].drafts()]
        try:
            await self.bus.client_message(kind="journal", scope="operators", activity=activity, drafts=drafts,
                                          changed=changed)
        except Exception:
            pass                                        # bus coupé : les clients relisent à la reconnexion

    # ------------------------------------------------------------- commandes des opérateurs
    async def on_call(self, data: dict):
        from ..modules.client import CallRefused
        args = data.get("args") or {}
        if not isinstance(args, dict):
            raise CallRefused("journal_args", "arguments mal formés")
        who = str(data.get("operator") or data.get("client") or "")[:64]
        try:
            return await self.act(str(data.get("action")), args, who)
        except (Refused, StoreRefused) as exc:
            raise CallRefused(exc.code, str(exc)) from None
        except fieldsmod.FieldError as exc:
            raise CallRefused("journal_field", str(exc)) from None

    async def act(self, action: str, args: dict, who: str) -> Any:
        if action not in ACTIONS:
            raise Refused("journal_args", f"action inconnue : {action}")
        if action == "info":
            return {"enabled": bool(self.jc.enabled), "activities": self.activities(),
                    "probable": self.thresholds_dict(), "callsigns": {"ra": self.jc.callsign, "cb": self.jc.cb_callsign},
                    "locator": self.jc.locator, "freq_hz": self.freq, "mode": self.mode,
                    "activity": model.activity_of(self.freq) if self.freq else None}
        if not self.jc.enabled:
            raise Refused("journal_off", "journal de trafic hors service ([journal] enabled)")
        now_ms = int(self.clock() * 1000)
        if action == "settings":
            return self.save_settings(args.get("probable"))
        if action == "mark":
            return await self.mark(args, who, now_ms)
        s = self.store(args)
        if action == "list":
            status = args.get("status")
            if status not in (None, "draft", "valid", "deleted"):
                raise Refused("journal_args", "status : draft, valid ou deleted")
            call = args.get("call")
            if call is not None and (not isinstance(call, str) or len(call) > 64):
                raise Refused("journal_args", "call : texte de 64 caractères au plus")
            qsos, more = s.list(status=status, call=call or None, before_ms=_arg_int(args, "before_ms", 0, 2**53),
                                limit=_arg_int(args, "limit", 1, 100, 50))
            return {"activity": s.activity, "qsos": qsos, "more": more}
        if action == "get":
            qid = self._id(args)
            return {"qso": s.get(qid), "revisions": s.revisions(qid)}
        if action == "history":
            call = fieldsmod.clean({"call": args.get("call")}, s.activity).get("call")
            if not call:
                raise Refused("journal_call", "indicatif obligatoire")
            return s.history(call)
        if action == "suggest":
            return self.suggest(s, args)
        if action == "lookup":
            return self.lookup(s, args)
        if action == "note":
            call = fieldsmod.clean({"call": args.get("call")}, s.activity).get("call")
            note = args.get("note", "")
            if not call or not isinstance(note, str):
                raise Refused("journal_args", "call et note attendus")
            return {"call": call, "note": s.set_note(call, note.strip(), now_ms=now_ms)}
        if action == "export":
            return await self.export(s, args, who)
        qid = self._id(args) if action != "save" or args.get("id") is not None else None
        if action == "save":
            f = fieldsmod.clean(args.get("fields") or {}, s.activity)
            if qid is None:
                base = {"time_on_ms": now_ms, "freq_hz": self.freq, "operator": who or None,
                        **self.station_fields(s.activity)}
                mode = model.adif_mode(self.mode or "")
                if mode:
                    base.update({"mode": mode[0], "submode": mode[1], "rst_sent": model.default_rst(mode[0]),
                                 "rst_rcvd": model.default_rst(mode[0])})
                q = s.create("manual", {**{k: v for k, v in base.items() if v is not None}, **f}, by=who,
                             now_ms=now_ms)
                if args.get("validate") is True:
                    q = s.validate(q["id"], q["revision"], by=who, now_ms=now_ms)
            else:
                rev = self._rev(args)
                q = (s.validate(qid, rev, by=who, now_ms=now_ms, fields=f) if args.get("validate") is True
                     and s.get(qid)["status"] == "draft" else s.update(qid, rev, f, by=who, now_ms=now_ms))
        elif action == "validate":
            q = s.validate(qid, self._rev(args), by=who, now_ms=now_ms)
        elif action == "delete":
            q = s.delete(qid, self._rev(args), by=who, now_ms=now_ms)
        else:
            q = s.restore(qid, self._rev(args), by=who, now_ms=now_ms)
        self.enqueue(s, q)
        await self.notify(s.activity, q["id"])
        return {"qso": q}

    @staticmethod
    def _id(args: dict) -> str:
        v = args.get("id")
        if not isinstance(v, str) or len(v) != 32 or any(c not in "0123456789abcdef" for c in v):
            raise Refused("journal_args", "id : 32 caractères hexadécimaux")
        return v

    @staticmethod
    def _rev(args: dict) -> int:
        v = _arg_int(args, "revision", 1, 2**31)
        if v is None:
            raise Refused("journal_args", "revision obligatoire")
        return v

    async def mark(self, args: dict, who: str, now_ms: int) -> dict:
        """« Marquer QSO » : fige l'instant (heure, fréquence, mode du poste) dans un brouillon à compléter."""
        if not self.freq or not self.mode:
            raise Refused("journal_rig", "fréquence ou mode du poste inconnus")
        act = args.get("activity") or model.activity_of(self.freq)
        s = self.store({"activity": act})
        mode = model.adif_mode(self.mode) or ("SSB", None)
        f = {"time_on_ms": now_ms, "freq_hz": self.freq, "mode": mode[0], "submode": mode[1],
             "rst_sent": model.default_rst(mode[0]), "rst_rcvd": model.default_rst(mode[0]), "operator": who or None,
             **self.station_fields(act)}
        q = s.create("mark", {k: v for k, v in f.items() if v is not None}, by=who, now_ms=now_ms)
        await self.notify(act, q["id"])
        return {"qso": q}

    def save_settings(self, data) -> dict:
        if not isinstance(data, dict):
            raise Refused("journal_args", "probable : objet attendu")
        cur = self.thresholds_dict()
        for k, v in data.items():
            if k not in cur:
                raise Refused("journal_args", f"réglage inconnu : {k}")
            if k == "enabled" and not isinstance(v, bool):
                raise Refused("journal_args", "enabled : vrai ou faux")
            if k != "enabled" and (isinstance(v, bool) or not isinstance(v, (int, float))):
                raise Refused("journal_args", f"{k} : nombre attendu")
            cur[k] = int(v) if k in ("min_passes", "freq_tol_hz") else v
        th = probable.Thresholds(**cur)
        try:
            th.check()
        except ValueError as exc:
            raise Refused("journal_args", str(exc)) from None
        from ..presence.store import write_json
        write_json(self.folder / SETTINGS, {"probable": cur}, private=False)
        self.tracker = probable.Tracker(th)
        self._drafts.clear()
        return {"probable": self.thresholds_dict()}

    async def export(self, s: JournalStore, args: dict, who: str) -> dict:
        frm, to = _arg_int(args, "from_ms", 0, 2**53), _arg_int(args, "to_ms", 0, 2**53)
        part = _arg_int(args, "part", 0, 10_000, 0)
        key = (who, s.activity, frm, to)
        now = self.clock()
        self._exports = {k: v for k, v in self._exports.items() if now - v[0] < EXPORT_KEEP_S}
        if part == 0 or key not in self._exports:
            path, act = s.path, s.activity
            created = int(now * 1000)

            def build() -> bytes:
                reader = JournalStore(path, act)
                try:
                    return adif.encode_file(reader.export(frm, to), version=__version__,
                                            created_ms=created).encode("utf-8")
                finally:
                    reader.close()
            self._exports[key] = (now, await asyncio.to_thread(build))
        data = self._exports[key][1]
        parts = max(1, -(-len(data) // EXPORT_PART))
        if part >= parts:
            raise Refused("journal_args", f"part : 0 à {parts - 1}")
        chunk = data[part * EXPORT_PART:(part + 1) * EXPORT_PART]
        return {"activity": s.activity, "part": part, "parts": parts, "size": len(data),
                "name": f"journal-{s.activity}.adi", "data": base64.b64encode(chunk).decode("ascii")}

    # ------------------------------------------------------------- boucle
    async def run(self) -> None:
        self.open_stores()
        self.setup()
        tasks = []
        if self.bus is not None:
            tasks.append(asyncio.ensure_future(self._bus_forever()))
        log.info("prêt : journal %s, activités %s", "en service" if self.jc.enabled else "hors service",
                 ", ".join(self.activities()))
        while True:
            await asyncio.sleep(TICK_S)
            try:
                await self.tick()
            except Exception:
                emit_event(codes.ORT_6202, logger=log, trace=True, contexte="délai des QSO probables")

    async def _bus_forever(self) -> None:
        try:
            await self.bus.run_forever()
        except Exception as exc:
            log.info("API interne indisponible : %s", exc)


def setup_logging(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s journal %(levelname)s %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    stream = logging.StreamHandler()
    stream.setFormatter(fmt)
    root.addHandler(stream)
    try:
        handler = logging.handlers.RotatingFileHandler(folder / "journal.log", maxBytes=1_000_000, backupCount=4,
                                                       encoding="utf-8")
        handler.setFormatter(fmt)
        root.addHandler(handler)
    except OSError as exc:
        log.info("journal %s impossible : %s", folder / "journal.log", exc)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m trxstation.journal.service", description="Module du journal de trafic")
    ap.add_argument("--config", type=Path, default=Path(os.environ.get("TRX_CONFIG_PATH") or default_config_path()))
    args = ap.parse_args(argv)
    try:
        cfg = cfgmod.load(args.config)
    except (cfgmod.ConfigError, OSError) as exc:
        print(f"Configuration illisible ({args.config}) : {exc}", file=sys.stderr)
        return 2
    setup_logging(Path(cfg.supervisor.state_dir) / "journal")
    bus = None
    if os.environ.get("TRX_MODULE_SECRET"):
        from ..modules.client import ModuleClient       # droits du manifeste : ptt, freq_mode, messages aux opérateurs
        bus = ModuleClient.from_env()
    try:
        asyncio.run(JournalService(cfg, bus_client=bus, key_file=keyfile.key_path(args.config)).run())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
