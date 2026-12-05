# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Traceur CAT, couche A (passerelle <-> rigctld) : docs/trace-cat-cahier-des-charges.md.

RÈGLES : lecture seule (rien n'est jamais envoyé au poste) ; `record` est appelé dans le chemin de chaque commande, y
compris « T 0 » : il ne fait qu'ajouter en mémoire, n'écrit jamais sur le disque, n'attend jamais et n'émet jamais
d'exception (une erreur interne est comptée dans `internal_errors`). Une trace figée s'écrit hors de la boucle de la
passerelle (fil séparé), une fois la fenêtre « après » écoulée.
"""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import json
import logging
import math
import re
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime, timezone
from pathlib import Path

from .decode import LANGS, decode_cat_ascii, decode_civ, decode_command, first_number, reply_values, vfo_receiver
from .panel import Panel, entry_key, from_trace

log = logging.getLogger(__name__)

FORMAT = "openremotetrx-cattrace"
FORMAT_VERSION = 1
CAPACITY = 20_000           # entrées gardées en mémoire (≈ 8 min à 40 échanges/s)
SLOW_MS = 500.0             # échange plus long : « slow »
PRE_S, POST_S = 30.0, 10.0  # fenêtre d'une trace figée autour du déclencheur
COOLDOWN_S = 60.0           # une trace figée au plus par minute
MAX_FILES = 20              # traces figées gardées sur le disque (les plus anciennes supprimées)
MAX_FILE_KB = 2048          # taille d'une trace figée : au-delà, les plus anciens échanges de la fenêtre tombent
PTT_CHECK_S = 2.0           # PTT relu dans ce délai après un « T x » accepté : comparé à la valeur commandée
VFO_FRESH_S = 10.0          # VFO actif lu il y a moins de 10 s : sert à attribuer une commande sans VFO
MAX_REPLY_LINES, MAX_REPLY_CHARS = 8, 200
NOT_SUPPORTED = (-4, -11)   # « non implémenté », « fonction indisponible » : refus normal, pas une anomalie
# Déclencheurs par défaut ([cattrace] triggers) ; `command` (début de commande) et les codes ORT s'y ajoutent.
TRIGGERS = frozenset({"rprt", "timeout", "link", "freq_jump", "ptt_mismatch", "reply_mismatch", "safety_cut"})
# Coupures ORDINAIRES (ORT-5031) : relâchement par l'opérateur, STOP, CW, mesure de TOS, arrêt, essais ; toute autre
# coupure est une coupure de SÉCURITÉ (TOT, battements perdus, fréquence changée, poste qui ne passe pas en émission…).
NORMAL_CUTS = frozenset({"toggle", "stop", "cw_hang", "cw_disarm", "swr_point", "swr_end", "swr_cancel", "shutdown",
                         "hwtest", "release", "owner_release"})
FILE_RE = re.compile(r"trace-\d{8}-\d{6}-[a-z0-9_]{1,32}\.jsonl")
FILE_PAGE_LINES = 400       # lignes d'une trace figée envoyées en une fois
_REASON_RE = re.compile(r"[^a-z0-9_]+")

ORIGIN: contextvars.ContextVar[str] = contextvars.ContextVar("cattrace_origin", default="commande")


@contextlib.contextmanager
def origin(name: str) -> Iterator[None]:
    """Module à l'origine des commandes envoyées dans ce bloc (« scan », « réglages »…)."""
    token = ORIGIN.set(name)
    try:
        yield
    finally:
        ORIGIN.reset(token)


def set_task_origin(name: str) -> None:
    """Origine de TOUTES les commandes de la tâche asyncio courante (CatLink : « relecture »)."""
    ORIGIN.set(name)


def _power_of_ten(new: float, old: float) -> bool:
    """new = old × 10ⁿ, n ≠ 0, à 2 % près : réponse décalée plutôt qu'un vrai changement de bande."""
    if new <= 0 or old <= 0:
        return False
    ratio = new / old
    n = round(math.log10(ratio))
    return n != 0 and abs(ratio / 10 ** n - 1) < 0.02


class CatTracer:
    def __init__(self, *, capacity: int = CAPACITY, receivers: int = 1, trace_dir: Path | None = None,
                 model: int | None = None, version: str = "", slow_ms: float = SLOW_MS, pre_s: float = PRE_S,
                 post_s: float = POST_S, cooldown_s: float = COOLDOWN_S, max_files: int = MAX_FILES,
                 max_file_kb: int = MAX_FILE_KB, triggers: Iterable[str] = TRIGGERS, commands: Iterable[str] = (),
                 ort_codes: Iterable[str] = (), overrides: dict[str, str] | None = None,
                 vfo_map: dict[str, str] | None = None,
                 clock: Callable[[], float] = time.monotonic, wall: Callable[[], float] = time.time):
        self.receivers = 2 if receivers == 2 else 1
        self.trace_dir = Path(trace_dir) if trace_dir is not None else None
        self.model, self.version = model, version
        self.slow_ms, self.pre_s, self.post_s = slow_ms, pre_s, post_s
        self.cooldown_s, self.max_files, self.max_file_bytes = cooldown_s, max_files, max(64, max_file_kb) * 1024
        self.triggers = frozenset(triggers)
        self.commands = tuple(c for c in commands if c)
        self.ort_codes = frozenset(ort_codes)
        # Fiche du poste ([trace], lot T3) : commande commune ou par récepteur ; récepteur des jetons VFOA / VFOB
        self.overrides = dict(overrides or {})
        self.vfo_map = {k: v for k, v in (vfo_map or {}).items() if v in ("main", "sub")}
        # Façade reconstituée (lot T3) : en direct, et retardée de `pre_s` (état connu au début d'une trace figée)
        tokens = frozenset(self.vfo_map) if self.receivers == 2 else frozenset()
        self.panel = Panel(self.receivers, self.overrides, receiver_tokens=tokens)
        self._lag_panel = Panel(self.receivers, self.overrides, receiver_tokens=tokens)
        self._lag: deque[dict] = deque()
        self._requested: str | None = None               # déclencheur venu d'un événement ORT (autre fil possible)
        self._ptt_read: float | None = None              # dernier PTT relu (changement d'état)
        self.clock, self.wall = clock, wall
        self._entries: deque[dict] = deque(maxlen=max(100, capacity))
        self._seq = 0
        self._last_reply: dict[str, tuple] = {}          # commande -> dernière réponse (changement)
        self._freq: dict[str, float] = {}                # récepteur -> dernière fréquence lue
        self._freq_set: set[str] = set()                 # récepteurs dont la fréquence a été commandée depuis la lecture
        self._ptt_cmd: tuple[bool, float] | None = None  # dernier « T x » accepté : (émission, instant)
        self._vfo: tuple[str, float] | None = None       # dernier VFO actif lu : (jeton, instant)
        self._pending: dict | None = None                # trace figée en attente de sa fenêtre « après »
        self._last_freeze = -math.inf
        self.internal_errors = 0
        self.frozen: list[Path] = []
        self.writer: Callable[[Path, list[str]], None] = _write_lines

    # ------------------------------------------------------------------ capture

    def record(self, line: str, started: float, reply: list[str], rprt: int | None, error: str | None) -> None:
        """Un échange terminé (RPRT reçu, ou erreur `timeout` / `link`). Ne lève jamais."""
        try:
            self._record(line, started, reply, rprt, error)
        except Exception:                                 # le traceur ne doit jamais gêner la commande
            self.internal_errors += 1

    def mark_protocol(self, command: str) -> None:
        """Réponse de `command` illisible pour la passerelle (CatProtocolError) : anomalie `protocol`."""
        try:
            for entry in reversed(self._entries):
                if entry["cmd"] == command:
                    self._flag(entry, "protocol")
                    break
        except Exception:
            self.internal_errors += 1

    def _record(self, line: str, started: float, reply: list[str], rprt: int | None, error: str | None) -> None:
        now = self.clock()
        self._seq += 1
        dec = decode_command(line)
        head = line.split()[0] if line.split() else ""
        entry: dict = {
            "seq": self._seq, "t": round(self.wall(), 3), "mono": now, "ms": round(max(0.0, now - started) * 1000, 1),
            "layer": "A", "origin": "ptt" if head == "T" else ORIGIN.get(), "cmd": line, "name": dec["name"],
            "op": dec["op"], "state": "ok", "anomalies": [],
            "reply": [t[:MAX_REPLY_CHARS] for t in reply[:MAX_REPLY_LINES]],
        }
        if dec["arg"]:
            entry["arg"] = dec["arg"]
        if dec["vfo"]:
            entry["vfo"] = dec["vfo"]
        if dec["target"] != "cat":
            entry["key"] = entry_key(dec["name"], dec["arg"])
        if rprt is not None:
            entry["rprt"] = rprt
        if error:
            entry["error"] = error
        values = reply_values(reply)
        if dec["target"] == "cat":
            entry["cat"] = self._decode_raw(head, dec["arg"] or "", values)
        entry["rx"] = self._receiver(dec, entry.get("cat"))
        ok = error is None and rprt == 0
        # état et anomalies
        if not dec["known"] or any(not f["known"] for f in entry.get("cat", {}).get("frames", [])):
            entry["state"] = "unknown"
            entry["anomalies"].append("unknown_cmd")
        if error:
            self._flag(entry, error, state="error")
        elif rprt is not None and rprt < 0:
            if rprt in NOT_SUPPORTED:
                entry["state"] = "refused"
            else:
                self._flag(entry, "rprt", state="error")
        if ok and entry["ms"] > self.slow_ms and entry["state"] == "ok":
            entry["state"] = "slow"
            entry["anomalies"].append("slow")
        if ok:
            self._check_values(entry, dec, values, now)
        key = line
        signature = tuple(entry["reply"]) if ok else ("!", rprt, error)
        entry["changed"] = self._last_reply.get(key) != signature
        self._last_reply[key] = signature
        self._entries.append(entry)
        self._feed_panels(entry, now)
        if self.commands and any(line.startswith(c) for c in self.commands):
            entry.setdefault("events", []).append("command")
        if self._pending is not None and now >= self._pending["until"]:
            self._finish()
        requested, self._requested = self._requested, None
        if requested:
            self._start_freeze(requested, entry["seq"])
        reason = next((c for c in (*entry["anomalies"], *entry.get("events", ()))
                       if c in self.triggers or c == "command"), None)
        if reason:
            self._start_freeze(reason, entry["seq"])

    def _feed_panels(self, entry: dict, now: float) -> None:
        try:
            self.panel.feed(entry)
            self._lag.append(entry)
            while self._lag and self._lag[0]["mono"] < now - self.pre_s:
                self._lag_panel.feed(self._lag.popleft())
        except Exception:                                 # la façade ne doit jamais gêner la capture
            self.internal_errors += 1

    def _vfo_receiver(self, token: str | None) -> str | None:
        return vfo_receiver(token) or (self.vfo_map.get(token) if token else None)

    def _decode_raw(self, head: str, arg: str, values: dict[str, str]) -> dict:
        """Commande brute « w » (CAT ASCII) ou « W » (octets CI-V) et sa réponse."""
        reply_text = values.get("Reply") or values.get("#2" if head == "W" else "#1") or ""
        if head == "W":
            return {"protocol": "icom_civ", "frames": decode_civ(arg), "reply": decode_civ(reply_text)}
        return {"protocol": "yaesu_newcat", "frames": decode_cat_ascii(arg), "reply": decode_cat_ascii(reply_text)}

    def _receiver(self, dec: dict, cat: dict | None) -> str:
        if cat is not None:
            frames = cat["frames"]
            rx = frames[0]["rx"] if frames else "?"
            if rx in ("selected", "unselected"):          # CI-V 25 / 26 : lequel est sélectionné n'est pas connu ici
                rx = "?"
            if self.receivers == 1 and rx != "common":
                return "main"
            return rx
        target = dec["target"]
        if dec["arg"] and dec["name"] in ("get_level", "set_level", "get_func", "set_func"):
            target = self.overrides.get(entry_key(dec["name"], dec["arg"]), target)
        if target != "rx":
            return "common"
        if self.receivers == 1:
            return "main"
        rx = self._vfo_receiver(dec["vfo"])
        if rx:
            return rx
        if dec["vfo"] is None and self._vfo is not None and self.clock() - self._vfo[1] <= VFO_FRESH_S:
            return self._vfo_receiver(self._vfo[0]) or "?"
        return "?"

    def _check_values(self, entry: dict, dec: dict, values: dict[str, str], now: float) -> None:
        name, rx = dec["name"], entry["rx"]
        if name == "get_vfo":
            token = values.get("VFO") or values.get("#1")
            self._vfo = (token, now) if token else None
        elif name == "set_freq":
            self._freq_set.add(rx)
        elif name == "get_freq":
            freq = first_number(values, "Frequency")
            if freq is not None:
                old = self._freq.get(rx)
                if old is not None and rx not in self._freq_set and _power_of_ten(freq, old):
                    entry["anomalies"].append("freq_jump")
                    entry["state"] = "anomaly"
                    entry["expected"] = old
                elif old is not None and rx not in self._freq_set and freq != old:
                    entry.setdefault("events", []).append("freq_change")     # bouton du poste ou autre logiciel
                self._freq[rx] = freq
                self._freq_set.discard(rx)
        elif name == "set_ptt" and dec["args"]:
            self._ptt_cmd = (dec["args"][-1] not in ("0",), now)
            entry.setdefault("events", []).append("ptt_change")
        if name == "get_ptt":
            value = first_number(values, "PTT")
            if value is not None:
                if self._ptt_read is not None and (value != 0) != (self._ptt_read != 0):
                    entry.setdefault("events", []).append("ptt_change")
                self._ptt_read = value
        if name == "get_ptt" and self._ptt_cmd is not None:
            value = first_number(values, "PTT")
            wanted, at = self._ptt_cmd
            if value is not None and now - at <= PTT_CHECK_S:
                if (value != 0) != wanted:
                    entry["anomalies"].append("ptt_mismatch")
                    entry["state"] = "anomaly"
                    entry["expected"] = 1 if wanted else 0
                self._ptt_cmd = None
        cat = entry.get("cat")
        if cat and cat["protocol"] == "yaesu_newcat" and cat["frames"]:
            asked = cat["frames"][0]["code"]
            answered = [f["code"] for f in cat["reply"]]
            if answered and asked not in answered:
                entry["anomalies"].append("reply_mismatch")
                entry["state"] = "anomaly"

    @staticmethod
    def _flag(entry: dict, code: str, state: str = "anomaly") -> None:
        if code not in entry["anomalies"]:
            entry["anomalies"].append(code)
        if entry["state"] != "error":
            entry["state"] = state

    # ------------------------------------------------------------------ lecture

    def entries(self) -> list[dict]:
        return list(self._entries)

    def view(self, *, collapse: bool = True, show: str = "all", limit: int = 500, since: int = 0,
             lang: str | None = None) -> list[dict]:
        """Vue de la capture. `collapse` : lectures inchangées regroupées (« repeat ») ; `show` : all, anomalies (et
        changements), errors (erreurs et lenteurs), ptt, main, sub ; `since` : seulement après ce numéro. Le tampon,
        lui, garde tout. Sans `mono` (horloge interne)."""
        out: list[dict] = []
        last_index: dict[str, int] = {}
        for entry in list(self._entries):
            if entry["seq"] <= since or not _shown(entry, show):
                continue
            if collapse and entry["state"] == "ok" and not entry["changed"] and entry["cmd"] in last_index:
                kept = out[last_index[entry["cmd"]]]
                kept["repeat"] = kept.get("repeat", 1) + 1
                kept["last_t"] = entry["t"]
                continue
            item = {k: v for k, v in entry.items() if k != "mono"}
            if lang is not None:
                item = _localized(item, lang)
            out.append(item)
            last_index[entry["cmd"]] = len(out) - 1
        return out[-limit:]

    def summary(self) -> dict:
        entries = list(self._entries)
        span = entries[-1]["mono"] - entries[0]["mono"] if len(entries) > 1 else 0.0
        recent = [e for e in entries if entries and e["mono"] >= entries[-1]["mono"] - 10]
        return {"entries": len(entries), "capacity": self._entries.maxlen, "seq": self._seq,
                "span_s": round(span, 1), "rate": round(len(recent) / 10, 1) if recent else 0.0,
                "anomalies": sum(1 for e in entries if e["anomalies"]),
                "errors": sum(1 for e in entries if e["state"] == "error"),
                "pending": self._pending is not None, "internal_errors": self.internal_errors,
                "receivers": self.receivers, "triggers": sorted(self.triggers), "commands": list(self.commands),
                "ort_codes": sorted(self.ort_codes), "pre_s": self.pre_s, "post_s": self.post_s}

    def panel_view(self) -> dict:
        """Façade reconstituée en direct (lot T3)."""
        return self.panel.snapshot()

    # ------------------------------------------------------------------ fichiers (lus dans un fil séparé)

    def files(self) -> list[dict]:
        """Traces figées, la plus récente d'abord : nom, taille, date."""
        if self.trace_dir is None or not self.trace_dir.is_dir():
            return []
        out = []
        for path in self.trace_dir.glob("trace-*.jsonl"):
            if FILE_RE.fullmatch(path.name):
                st = path.stat()
                out.append({"name": path.name, "size": st.st_size, "mtime": round(st.st_mtime)})
        return sorted(out, key=lambda f: f["name"], reverse=True)

    def read_file(self, name: str, offset: int = 0, limit: int = FILE_PAGE_LINES) -> dict:
        """Une page d'une trace figée (lignes JSON brutes). ValueError : nom refusé ou fichier absent."""
        if not isinstance(name, str) or not FILE_RE.fullmatch(name) or self.trace_dir is None:
            raise ValueError("nom de trace refusé")
        path = self.trace_dir / name
        if not path.is_file():
            raise ValueError("trace absente")
        lines = path.read_text(encoding="utf-8").splitlines()
        offset = max(0, int(offset))
        limit = max(1, min(int(limit), FILE_PAGE_LINES))
        return {"name": name, "total": len(lines), "offset": offset, "lines": lines[offset:offset + limit]}

    def file_panel(self, name: str, upto: int | None = None) -> dict:
        """Façade d'une trace figée à l'échange `upto` (curseur de temps). ValueError : nom refusé ou fichier absent."""
        if not isinstance(name, str) or not FILE_RE.fullmatch(name) or self.trace_dir is None:
            raise ValueError("nom de trace refusé")
        path = self.trace_dir / name
        if not path.is_file():
            raise ValueError("trace absente")
        data = from_trace(path.read_text(encoding="utf-8").splitlines(), upto, self.overrides,
                          self.panel.receiver_tokens)
        return {"name": name, **data}

    # ------------------------------------------------------------------ traces figées

    def freeze(self, reason: str = "manual") -> bool:
        """Fige la fenêtre autour de maintenant (« figer maintenant »). False si une trace est déjà en cours ou trop
        récente (COOLDOWN_S)."""
        try:
            return self._start_freeze(reason, self._seq)
        except Exception:
            self.internal_errors += 1
            return False

    # ------------------------------------------------------------------ événements ORT (déclencheurs)

    def on_event(self, event) -> None:
        """Abonné aux événements ORT (errors.emit.add_sink), appelé dans le fil de l'émetteur : note seulement la
        demande, traitée au prochain échange. Coupure de sécurité (ORT-5031 hors coupures ordinaires) ou code choisi."""
        try:
            code = getattr(event, "code", "")
            if code == "ORT-5031" and "safety_cut" in self.triggers:
                reason = str((getattr(event, "contexte", None) or {}).get("raison", ""))
                if reason not in NORMAL_CUTS:
                    self._requested = "safety_cut"
            if code in self.ort_codes:
                self._requested = code.lower()
        except Exception:
            self.internal_errors += 1

    def _start_freeze(self, reason: str, seq: int) -> bool:
        now = self.clock()
        if self.trace_dir is None or self._pending is not None or now - self._last_freeze < self.cooldown_s:
            return False
        self._last_freeze = now
        self._pending = {"reason": _REASON_RE.sub("_", reason.lower())[:32] or "manual", "seq": seq,
                         "since": now - self.pre_s, "until": now + self.post_s, "at": self.wall(),
                         "initial": self._lag_panel.state()}       # façade connue au début de la fenêtre
        try:
            asyncio.get_running_loop().call_later(self.post_s + 0.05, self._finish_if_due)
        except RuntimeError:
            pass                                         # pas de boucle (outil, test) : fini au prochain record ou flush()
        return True

    def _finish_if_due(self) -> None:
        try:
            if self._pending is not None and self.clock() >= self._pending["until"]:
                self._finish()
        except Exception:
            self.internal_errors += 1

    def flush(self) -> None:
        """Écrit tout de suite la trace en attente (arrêt de la passerelle, tests)."""
        if self._pending is not None:
            self._finish()

    def _finish(self) -> None:
        pending, self._pending = self._pending, None
        if pending is None or self.trace_dir is None:
            return
        rows = [e for e in self._entries if pending["since"] <= e["mono"] <= pending["until"]]
        stamp = datetime.fromtimestamp(pending["at"], timezone.utc).strftime("%Y%m%d-%H%M%S")
        path = self.trace_dir / f"trace-{stamp}-{pending['reason']}.jsonl"
        header = {"format": FORMAT, "version": FORMAT_VERSION, "reason": pending["reason"],
                  "trigger_seq": pending["seq"], "created": datetime.fromtimestamp(pending["at"], timezone.utc)
                  .isoformat(timespec="seconds"), "station": self.version, "model": self.model,
                  "receivers": self.receivers, "pre_s": self.pre_s, "post_s": self.post_s, "entries": len(rows),
                  "panel_initial": pending.get("initial")}
        body = [json.dumps({k: v for k, v in e.items() if k != "mono"}, ensure_ascii=False) for e in rows]
        size = sum(len(x.encode("utf-8")) + 1 for x in body)
        cut = 0
        while cut < len(body) and size > self.max_file_bytes:     # trop gros : les plus anciens échanges tombent
            size -= len(body[cut].encode("utf-8")) + 1
            cut += 1
        header["entries"], header["dropped"] = len(body) - cut, cut
        lines = [json.dumps(header, ensure_ascii=False)] + body[cut:]
        self.frozen.append(path)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._write(path, lines)
            return
        loop.run_in_executor(None, self._write, path, lines)   # jamais dans la boucle de la passerelle

    def _write(self, path: Path, lines: list[str]) -> None:
        try:
            self.writer(path, lines)
            log.info("trace CAT figée : %s (%d échanges)", path.name, len(lines) - 1)
            self._prune()
        except Exception:
            self.internal_errors += 1

    def _prune(self) -> None:
        files = sorted(self.trace_dir.glob("trace-*.jsonl")) if self.trace_dir else []
        for old in files[:max(0, len(files) - self.max_files)]:
            with contextlib.suppress(OSError):
                old.unlink()
        self.frozen = [p for p in self.frozen if p.exists()]


def _write_lines(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(path)


def _localized(item: dict, lang: str) -> dict:
    """Rôle de la commande et des trames CAT dans la langue du client (`role`), sans les autres langues."""
    lang = lang if lang in LANGS else "en"
    dec = decode_command(item["cmd"])
    item["role"] = dec.get(lang) or dec.get("en") or ""
    cat = item.get("cat")
    if cat:
        def frames(seq: list[dict]) -> list[dict]:
            return [{**{k: v for k, v in f.items() if k not in LANGS}, "role": f.get(lang) or f.get("en") or ""}
                    for f in seq]
        item["cat"] = {**cat, "frames": frames(cat.get("frames", [])), "reply": frames(cat.get("reply", []))}
    return item


def _shown(entry: dict, show: str) -> bool:
    if show == "anomalies":
        return entry["state"] != "ok" or entry["changed"]
    if show == "errors":
        return entry["state"] in ("error", "slow")
    if show == "ptt":
        return entry["name"] in ("get_ptt", "set_ptt") or entry["origin"] == "ptt"
    if show in ("main", "sub"):
        return entry.get("rx") == show
    return True
