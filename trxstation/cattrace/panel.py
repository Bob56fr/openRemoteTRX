# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Façade reconstituée du traceur CAT (lot T3, docs/trace-cat-cahier-des-charges.md § 7).

Ce que la CAPTURE a appris de chaque commande du poste : valeur, nombre de fois vue, dernière fois, changée sur le
poste (◆), récepteur. LECTURE SEULE : construit d'après les échanges déjà capturés, n'envoie jamais rien au poste.
« Jamais vu » n'est jamais « arrêt » ; une valeur vue sans savoir pour quel récepteur reste « récepteur incertain ».
Disposition : `tables/panel.toml` (données) ; colonne d'une commande = table rigctld corrigée par la fiche du poste
(`[trace] common / per_receiver`). Aucun code propre à un modèle.
"""
from __future__ import annotations

import copy
import json
import math
import re
from functools import lru_cache

from .decode import VFO_TOKENS, decode_command, reply_values, table

AGC = {0: "OFF", 1: "SUPERFAST", 2: "FAST", 3: "SLOW", 4: "USER", 5: "MEDIUM", 6: "AUTO"}
VFO_B = frozenset({"VFOB", "MainB", "SubB"})
NOT_SUPPORTED = (-4, -11)
MAX_UNKNOWN = 100          # commandes inconnues gardées (les plus récentes)
MAX_MARKS = 300            # repères du curseur de temps (anomalies, événements)
_ALWAYS = frozenset({"id", "label", "key", "fmt", "state", "display"})
_PREFIX = re.compile(r"^(get|set)_")
_NUMBER = re.compile(r"^-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?$")


def entry_key(name: str, arg: str | None) -> str:
    """Clé d'un échange pour la façade et le filtre de la page : « freq », « mode », « level AF », « func NB »…
    (même calcul dans cattrace-panel.js, `entryKey`)."""
    base = _PREFIX.sub("", name or "")
    return f"{base} {arg}" if arg and base in ("level", "func") else base


@lru_cache(maxsize=None)
def layout() -> tuple[dict, ...]:
    """Groupes de la façade (tables/panel.toml)."""
    return tuple(table("panel")["groups"])


@lru_cache(maxsize=None)
def _by_key() -> dict[str, tuple[dict, ...]]:
    out: dict[str, list[dict]] = {}
    for group in layout():
        for control in group["controls"]:
            out.setdefault(control["key"], []).append(control)
    return {k: tuple(v) for k, v in out.items()}


def table_target(key: str) -> str:
    """« rx » ou « common » d'après la table rigctld."""
    t = table("rigctld")
    if key.startswith("level ") or key.startswith("func "):
        kind, name = key.split(" ", 1)
        spec = t["levels" if kind == "level" else "funcs"].get(name)
        return "rx" if spec is not None and spec["target"] == "rx" else "common"
    for spec in t["commands"].values():
        if spec["name"] in (f"get_{key}", f"set_{key}"):
            return "rx" if spec["target"] == "rx" else "common"
    return "common"


def overrides_of(spec) -> dict[str, str]:
    """Corrections de la fiche du poste (`RigSpec.trace`) : clé -> rx / common."""
    trace = getattr(spec, "trace", None)
    if trace is None:
        return {}
    return {**{k: "common" for k in trace.common}, **{k: "rx" for k in trace.per_receiver}}


def _norm(value: str) -> str:
    """Valeur comparable : « 7074000.000000 » et « 7074000 » sont la même fréquence."""
    text = str(value).strip()
    if _NUMBER.match(text):
        number = float(text)
        return str(int(number)) if number.is_integer() else repr(round(number, 6))
    return text


def _number(value: str | None) -> float | None:
    try:
        number = float(value)                                   # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def display(value: str | None, fmt: str) -> str:
    """Valeur telle que la façade la montre (sans texte à traduire : nombres, unités, ON / OFF, noms de modes)."""
    if value is None:
        return "—"
    n = _number(value)
    if fmt == "text" or n is None:
        return str(value)
    if fmt == "onoff":
        return "ON" if n else "OFF"
    if fmt == "ptt":
        return "TX" if n else "RX"
    if fmt == "db":
        return "OFF" if n == 0 else f"{n:g} dB"
    if fmt == "pct":
        return f"{round(n * 100)} %"
    if fmt == "agc":
        return AGC.get(int(n), f"{n:g}")
    if fmt == "hz":
        return f"{int(round(n)):,}".replace(",", " ")
    if fmt == "width":
        return f"{int(round(n))} Hz"
    if fmt == "offset":
        return "OFF" if n == 0 else f"{int(round(n)):+d} Hz"
    if fmt == "strength":
        return f"S9+{round(n)}" if n > 0 else f"S{max(0, round(9 + n / 6))}"
    return f"{round(n, 2):g}"


def state_of(value: str | None, fmt: str) -> str:
    """marche (on), arrêt (off) ou valeur (val)."""
    n = _number(value)
    if fmt in ("onoff", "ptt", "db", "offset") and n is not None:
        return "on" if n else "off"
    return "val"


def _slot() -> dict:
    return {"value": None, "n": 0, "errors": 0, "refused": 0, "last_t": None, "last_seq": None, "cmd": "",
            "origin": "", "local": False, "local_t": None, "pending": False, "via": "", "src": "",
            "cache": False, "cache_t": None, "swap": False, "swap_t": None}


class Panel:
    """État de la façade, nourri échange par échange (`feed`). `state()` / `Panel(initial=…)` : état sérialisable (en-tête
    d'une trace figée : façade connue au début de la fenêtre)."""

    def __init__(self, receivers: int = 1, overrides: dict[str, str] | None = None, initial: dict | None = None,
                 receiver_tokens: frozenset[str] | set[str] = frozenset()):
        self.receivers = 2 if receivers == 2 else 1
        self.overrides = dict(overrides or {})
        # Jetons qui désignent un RÉCEPTEUR sur ce poste (fiche : FTDX101, VFOA = MAIN, VFOB = SUB), pas un VFO A / B
        self.receiver_tokens = frozenset(receiver_tokens)
        self.slots: dict[str, dict] = {}       # « ID|colonne » -> case (colonne : main, sub, common, uncertain)
        self.raw: dict[str, dict] = {}         # trames CAT / CI-V brutes connues : « cat FT|colonne »
        self.unknown: dict[str, dict] = {}     # inconnues de nos tables
        self.vfo: str | None = None            # dernier VFO actif lu
        self.seq, self.t = 0, None
        if initial:
            data = copy.deepcopy(initial)
            self.slots, self.raw = data.get("slots", {}), data.get("raw", {})
            self.unknown, self.vfo = data.get("unknown", {}), data.get("vfo")

    def target(self, key: str) -> str:
        return self.overrides.get(key) or table_target(key)

    def state(self) -> dict:
        return copy.deepcopy({"slots": self.slots, "raw": self.raw, "unknown": self.unknown, "vfo": self.vfo})

    # ------------------------------------------------------------------ nourrir

    def feed(self, entry: dict) -> None:
        if entry.get("layer") == "B":
            return                                   # couche B : ses marques (≈, ⇄) passent par l'échange de la couche A
        self.seq, self.t = entry.get("seq", self.seq), entry.get("t", self.t)
        ok = entry.get("error") is None and entry.get("rprt") == 0
        if entry.get("cat"):
            self._feed_raw(entry, ok)
            return
        dec = decode_command(entry.get("cmd", ""))
        if not dec["known"]:
            self._feed_unknown(entry.get("cmd", "")[:40], entry, ok)
            return
        key = entry.get("key") or entry_key(dec["name"], dec["arg"])
        read = dec["op"] == "read"
        values: list[str] = []
        if ok:
            if read:
                values = list(reply_values(entry.get("reply", [])).values())
            else:
                values = dec["args"][1:] if key.startswith(("level ", "func ")) else list(dec["args"])
        if key == "vfo" and ok and read and values and values[0] in VFO_TOKENS:
            self.vfo = values[0]
        rx = entry.get("rx", "?")
        column = self._column(key, rx)
        via = "" if self.receivers == 1 or column == "common" else (
            "vfo" if dec["vfo"] else "unknown" if column == "uncertain" else "active")
        for control in _by_key().get(key, ()):
            if control.get("vfo") and (control["vfo"] == "B") != self._is_b(dec["vfo"]):
                continue
            slot = self.slots.setdefault(f"{control['id']}|{column}", _slot())
            self._touch(slot, entry, via)
            self._flags(slot, entry)
            if not ok:
                slot["errors"] += 1
                if entry.get("rprt") in NOT_SUPPORTED:
                    slot["refused"] += 1
                continue
            part = control.get("part", 0)
            if part < len(values):
                self._set(slot, _norm(values[part]), read, entry)

    def mark(self, entry: dict) -> None:
        """Marques ≈ (réponse sans interroger le poste) et ⇄ (basculement de VFO par Hamlib) apprises APRÈS coup par la
        couche B (lot T4) pour un échange de la couche A déjà donné à `feed`."""
        if entry.get("cat") or entry.get("layer") == "B":
            return
        dec = decode_command(entry.get("cmd", ""))
        if not dec["known"]:
            return
        key = entry.get("key") or entry_key(dec["name"], dec["arg"])
        column = self._column(key, entry.get("rx", "?"))
        for control in _by_key().get(key, ()):
            if control.get("vfo") and (control["vfo"] == "B") != self._is_b(dec["vfo"]):
                continue
            slot = self.slots.get(f"{control['id']}|{column}")
            if slot is not None and slot.get("last_seq") == entry.get("seq"):
                self._flags(slot, entry)

    @staticmethod
    def _flags(slot: dict, entry: dict) -> None:
        """Dernière lecture : venue du cache (≈) ? basculement de VFO (⇄) ? Seulement quand la couche B l'a dit."""
        for name in ("cache", "swap"):
            if name in entry:
                slot[name] = bool(entry[name])
                slot[name + "_t"] = entry.get("t") if entry[name] else slot.get(name + "_t")

    def _is_b(self, token: str | None) -> bool:
        if token in VFO_B:
            return token not in self.receiver_tokens
        return token in (None, "currVFO", "VFO") and self.vfo in VFO_B and self.vfo not in self.receiver_tokens

    def _column(self, key: str, rx: str) -> str:
        if self.target(key) == "common":
            return "common"
        if self.receivers == 1:
            return "main"
        return rx if rx in ("main", "sub") else "uncertain"

    @staticmethod
    def _touch(slot: dict, entry: dict, via: str) -> None:
        slot["n"] += 1
        slot["last_t"], slot["last_seq"] = entry.get("t"), entry.get("seq")
        slot["cmd"], slot["origin"] = entry.get("cmd", ""), entry.get("origin", "")
        if via:
            slot["via"] = via

    @staticmethod
    def _set(slot: dict, value: str, read: bool, entry: dict) -> None:
        if read:
            # Valeur LUE différente de la dernière connue, sans commande de la station entre les deux : changée sur le
            # poste (bouton de la face avant, autre logiciel)
            if slot["value"] is not None and value != slot["value"] and not slot["pending"]:
                slot["local"], slot["local_t"] = True, entry.get("t")
            slot["pending"] = False
            slot["src"] = "read"
        else:
            slot["pending"], slot["local"], slot["src"] = True, False, "write"
        slot["value"] = value

    def _feed_raw(self, entry: dict, ok: bool) -> None:
        cat = entry["cat"]
        replied = bool(ok and cat.get("reply"))
        frames = cat.get("reply") if replied else (cat.get("frames") or [])
        for frame in frames:
            code = frame.get("code") or " ".join(x for x in (frame.get("cmd"), frame.get("sub")) if x)
            if not code or code == "?":
                continue
            ident = ("cat " if cat.get("protocol") == "yaesu_newcat" else "civ ") + code
            if not frame.get("known", False):
                self._feed_unknown(ident, entry, ok, frame.get("params") or frame.get("data") or "")
                continue
            rx = frame.get("rx", "?")
            column = "common" if rx in ("common", "both") else ("main" if self.receivers == 1 else
                                                                  rx if rx in ("main", "sub") else "uncertain")
            slot = self.raw.setdefault(f"{ident}|{column}", {**_slot(), "label": code, "name": frame.get("name", "")})
            self._touch(slot, entry, "cat" if column in ("main", "sub") and self.receivers == 2 else "")
            if not ok:
                slot["errors"] += 1
                continue
            value = str(frame.get("params") if "params" in frame else frame.get("data", ""))
            if replied or value:                         # réponse du poste, ou écriture avec un paramètre
                self._set(slot, value, replied, entry)

    def _feed_unknown(self, ident: str, entry: dict, ok: bool, value: str | None = None) -> None:
        item = self.unknown.setdefault(ident, {"id": ident, "n": 0, "value": "", "last_t": None, "last_seq": None,
                                               "cmd": "", "errors": 0})
        item["n"] += 1
        item["last_t"], item["last_seq"], item["cmd"] = entry.get("t"), entry.get("seq"), entry.get("cmd", "")
        if not ok:
            item["errors"] += 1
        if value is None:
            values = reply_values(entry.get("reply", []))
            value = " · ".join(values.values())
        item["value"] = str(value)[:60]
        if len(self.unknown) > MAX_UNKNOWN:
            oldest = min(self.unknown.values(), key=lambda x: x["last_seq"] or 0)
            self.unknown.pop(oldest["id"], None)

    # ------------------------------------------------------------------ montrer

    def snapshot(self) -> dict:
        """Façade à envoyer au client : colonnes main / common (/ sub), groupes, commandes ; inconnues à part."""
        columns = ["main", "common"] + (["sub"] if self.receivers == 2 else [])
        out: dict[str, list[dict]] = {c: [] for c in columns}
        for group in layout():
            per: dict[str, list[dict]] = {c: [] for c in columns}
            for control in group["controls"]:
                common = self.target(control["key"]) == "common"
                for column in (["common"] if common else [c for c in columns if c != "common"]):
                    unsure = None if common or self.receivers == 1 else self.slots.get(f"{control['id']}|uncertain")
                    per[column].append(self._control(control, self.slots.get(f"{control['id']}|{column}"), unsure))
            for column in columns:
                if per[column]:
                    out[column].append({"id": group["id"], "controls": per[column]})
        raw: dict[str, list[dict]] = {}
        for ident, slot in sorted(self.raw.items()):
            name, column = ident.rsplit("|", 1)
            control = {"id": name, "label": slot["label"], "key": name, "fmt": "text"}
            item = self._control(control, slot if column != "uncertain" else None,
                                 slot if column == "uncertain" else None)
            item["name"] = slot.get("name", "")
            raw.setdefault(column if column in out else "common", []).append(item)
        for column, items in raw.items():
            out[column].append({"id": "raw", "controls": items})
        unknown = sorted(self.unknown.values(), key=lambda x: x["last_seq"] or 0, reverse=True)
        return {"receivers": self.receivers, "seq": self.seq, "t": self.t, "vfo": self.vfo, "columns": out,
                "unknown": copy.deepcopy(unknown)}

    @staticmethod
    def _control(control: dict, slot: dict | None, unsure: dict | None) -> dict:
        fmt = control.get("fmt", "text")
        item = {"id": control["id"], "label": control["label"], "key": control["key"], "fmt": fmt}
        if slot is not None:
            item.update({k: slot.get(k) for k in ("n", "errors", "refused", "last_t", "last_seq", "cmd", "origin",
                                                   "local", "local_t", "via", "src", "cache", "cache_t", "swap",
                                                   "swap_t")})
        if slot is not None and slot["value"] is not None:
            item.update(state=state_of(slot["value"], fmt), value=slot["value"], display=display(slot["value"], fmt))
        elif unsure is not None and unsure["value"] is not None:
            item.update({k: unsure.get(k) for k in ("n", "errors", "last_t", "last_seq", "cmd", "origin", "local",
                                                    "local_t", "via", "src", "cache", "cache_t", "swap", "swap_t")})
            item.update(state="uncertain", value=unsure["value"], display=display(unsure["value"], fmt))
        elif slot is not None and slot["refused"]:
            item.update(state="refused", display="—")
        else:
            item.update(state="never", display="—")
        if unsure is not None and unsure["value"] is not None and item["state"] != "uncertain":
            item["uncertain"] = {"n": unsure["n"], "display": display(unsure["value"], fmt), "last_t": unsure["last_t"]}
        # message compact : champs vides omis (une façade complète tient dans un message du canal de données)
        return {k: v for k, v in item.items() if k in _ALWAYS or v not in (None, "", False, 0)}


# ------------------------------------------------------------------ trace figée (curseur de temps)

def from_trace(lines: list[str], upto: int | None = None, overrides: dict[str, str] | None = None,
               receiver_tokens: frozenset[str] | set[str] = frozenset()) -> dict:
    """Façade d'une trace figée au numéro `upto` (dernier échange si None), à partir de l'état connu au début de la
    fenêtre (`panel_initial` de l'en-tête, lot T3) ; `range` et `marks` pour le curseur de temps."""
    header: dict = {}
    entries: list[dict] = []
    for line in lines:
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not header and isinstance(obj, dict) and obj.get("format"):
            header = obj
        elif isinstance(obj, dict) and isinstance(obj.get("seq"), int):
            entries.append(obj)
    panel = Panel(header.get("receivers", 1), overrides, header.get("panel_initial"), receiver_tokens)
    last = entries[-1]["seq"] if entries else 0
    upto = last if upto is None else upto
    for entry in entries:
        if entry["seq"] > upto:
            break
        panel.feed(entry)
    marks = [{"seq": e["seq"], "t": e.get("t"), "bad": bool(e.get("anomalies"))}
             for e in entries if e.get("anomalies") or e.get("events")][:MAX_MARKS]
    return {"panel": panel.snapshot(), "upto": upto,
            "range": {"first_seq": entries[0]["seq"] if entries else 0, "last_seq": last,
                      "first_t": entries[0].get("t") if entries else None,
                      "last_t": entries[-1].get("t") if entries else None,
                      "trigger_seq": header.get("trigger_seq"), "initial": bool(header.get("panel_initial"))},
            "marks": marks}
