# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Décodage des échanges avec rigctld pour le traceur CAT (docs/trace-cat-cahier-des-charges.md § 2 et § 4).

Lecture seule : ces fonctions ne font que lire une ligne déjà envoyée et la réponse déjà reçue. Les noms, rôles et la
cible (récepteur ou commun) viennent des tables `tables/*.toml` (données, jamais de code propre à un modèle).
"""
from __future__ import annotations

import re
import tomllib
from functools import lru_cache
from pathlib import Path

TABLES = Path(__file__).with_name("tables")
LANGS = ("fr", "en", "de", "es", "pt")           # rôles des commandes : langues des tables (pt : étape 580)
# Jetons de VFO de Hamlib (mode VFO de rigctld : le VFO vient en premier argument).
VFO_TOKENS = frozenset({
    "VFOA", "VFOB", "VFOC", "currVFO", "VFO", "MEM", "Main", "Sub", "MainA", "MainB", "MainC", "SubA", "SubB", "SubC",
    "TX", "RX", "None",
})
_CAT_FRAME = re.compile(r"([A-Za-z]{2})([^;]*);")
_HEX = re.compile(r"\\0x([0-9A-Fa-f]{2})")
_NUMBER = re.compile(r"^-?\d+(?:\.\d+)?$")


@lru_cache(maxsize=None)
def table(name: str) -> dict:
    """Table livrée (`rigctld`, `yaesu_newcat`, `icom_civ`) ; lue une fois."""
    with open(TABLES / f"{name}.toml", "rb") as fh:
        return tomllib.load(fh)


def vfo_receiver(token: str | None) -> str | None:
    """Récepteur d'un jeton de VFO : « main », « sub », ou None (VFOA / VFOB : dépend du poste, lot T3)."""
    if not token:
        return None
    if token.startswith("Main"):
        return "main"
    if token.startswith("Sub"):
        return "sub"
    return None


def decode_command(line: str) -> dict:
    """Ligne rigctld envoyée -> {name, op, target, arg, vfo, args, known, fr, en}. `known` = False : absente des tables."""
    tokens = line.split()
    head = tokens[0] if tokens else ""
    commands = table("rigctld")["commands"]
    spec = commands.get(head)
    out: dict = {"name": head, "op": "?", "target": "common", "arg": None, "vfo": None, "args": tokens[1:],
                 "known": spec is not None, **{lang: "" for lang in LANGS}}
    if spec is None:
        return out
    out.update(name=spec["name"], op=spec["op"], target=spec["target"], **{lang: spec[lang] for lang in LANGS})
    rest = tokens[1:]
    if spec["target"] == "cat":
        out["arg"] = line[len(head):].strip()
        return out
    if rest and rest[0] in VFO_TOKENS:
        out["vfo"], rest = rest[0], rest[1:]
    out["args"] = rest
    if spec["target"] == "arg":
        kind = "levels" if head in ("l", "L") else "funcs"
        name = rest[0] if rest else ""
        out["arg"] = name
        sub = table("rigctld")[kind].get(name)
        if sub is None:
            out["known"], out["target"] = False, "common"
        else:
            out["target"] = sub["target"]
            for lang in LANGS:
                out[lang] = f"{spec[lang]}{' : ' if lang == 'fr' else ': '}{sub[lang]}"
    return out


def reply_values(lines: list[str]) -> dict[str, str]:
    """Valeurs « Libellé: valeur » de la réponse ; une valeur sans libellé est rangée sous #1, #2…"""
    values: dict[str, str] = {}
    bare = 0
    for text in lines:
        if text.startswith("RPRT") or re.match(r"^(get|set)_[a-z_]+:", text):
            continue
        if ": " in text:
            key, value = text.split(": ", 1)
            values[key.strip()] = value.strip()
        elif text:
            bare += 1
            values[f"#{bare}"] = text
    return values


def first_number(values: dict[str, str], *keys: str) -> float | None:
    for key in (*keys, "#1"):
        raw = values.get(key)
        if raw is not None and _NUMBER.match(raw.strip()):
            return float(raw)
    return None


def _cat_receiver(kind: str, params: str) -> str:
    if kind in ("main", "sub", "common"):
        return kind
    if kind == "p1":
        return {"0": "main", "1": "sub"}.get(params[:1], "?")
    return "both"                                   # combined, both : MAIN et SUB dans le même chiffre ou la même réponse


def decode_cat_ascii(text: str) -> list[dict]:
    """Trames CAT ASCII (Yaesu récents) d'un texte « FT; » ou « FA014250000;BY10; » -> [{code, params, name, rx, known, fr, en}].
    `vfo_switch` : la trame change le récepteur actif (« VS1; », table : vfo_switch = true, avec un paramètre)."""
    codes = table("yaesu_newcat")["codes"]
    frames = []
    for match in _CAT_FRAME.finditer(text or ""):
        code, params = match.group(1).upper(), match.group(2)
        spec = codes.get(code)
        frame = {"code": code, "params": params, "known": spec is not None, "name": code, "rx": "?"}
        if spec is not None:
            frame.update(name=spec["name"], rx=_cat_receiver(spec["rx"], params), **{lang: spec[lang] for lang in LANGS})
            if spec.get("vfo_switch") and params:
                frame["vfo_switch"] = True
        frames.append(frame)
    if text and text.strip() == "?;":
        frames.append({"code": "?", "params": "", "known": True, "name": "?", "rx": "common",
                       "fr": "Commande refusée par le poste", "en": "Command rejected by the radio",
                       "de": "Befehl vom Gerät abgelehnt", "es": "Orden rechazada por el equipo",
                       "pt": "Comando recusado pelo transceptor"})
    return frames


def decode_civ(text: str) -> list[dict]:
    """Trames CI-V d'un texte « \\0xFE\\0xFE\\0x94\\0xE0\\0x03\\0xFD » -> [{to, frm, cmd, data, name, rx, known, fr, en}]."""
    return decode_civ_bytes([int(h, 16) for h in _HEX.findall(text or "")])


def _bcd(byte: int) -> int:
    return (byte >> 4) * 10 + (byte & 0x0F)


def civ_value(kind: str, data: list[int]) -> str | None:
    """Valeur lisible des données d'une trame CI-V (`value` de la table) ; None si la forme ne correspond pas."""
    if not data:
        return None
    if kind == "freq" and len(data) >= 4 and all((b >> 4) < 10 and (b & 0x0F) < 10 for b in data[:6]):
        hz = sum(_bcd(b) * 100 ** i for i, b in enumerate(data[:6]))
        return f"{hz} Hz"
    if kind == "mode":
        name = table("icom_civ")["modes"].get(f"{data[0]:02X}", f"{data[0]:02X}")
        return name + (f" FIL{data[1]}" if len(data) > 1 and 1 <= data[1] <= 3 else "")
    if kind in ("level", "meter") and len(data) == 2:
        return str(_bcd(data[0]) * 100 + _bcd(data[1]))
    if kind == "onoff" and len(data) == 1:
        return {0: "OFF", 1: "ON"}.get(data[0], str(data[0]))
    if kind == "ptt" and len(data) == 1:
        return {0: "RX", 1: "TX"}.get(data[0], str(data[0]))
    if kind == "byte" and len(data) == 1:
        return str(_bcd(data[0]))
    if kind == "vfo" and len(data) == 1:
        return table("icom_civ")["vfos"].get(f"{data[0]:02X}", f"{data[0]:02X}")
    if kind == "offset" and len(data) == 3:
        hz = _bcd(data[0]) + _bcd(data[1]) * 100
        return f"{'-' if data[2] else '+'}{hz} Hz"
    return None


def decode_civ_bytes(data: list[int]) -> list[dict]:
    """Trames CI-V d'une suite d'octets -> [{to, frm, cmd, sub, data, name, rx, known, value?, vfo_switch?, fr, en}].
    `value` : données lues d'après la table (fréquence, mode, niveau…), absente sans données ou de forme inattendue."""
    codes = table("icom_civ")["codes"]
    frames = []
    i = 0
    while i < len(data) - 1:
        if data[i] != 0xFE or data[i + 1] != 0xFE:
            i += 1
            continue
        try:
            end = data.index(0xFD, i + 2)
        except ValueError:
            break
        body = data[i + 2:end]
        i = end + 1
        if len(body) < 3:
            continue
        to, frm, cmd, rest = body[0], body[1], body[2], body[3:]
        key2 = f"{cmd:02X} {rest[0]:02X}" if rest else None
        spec = codes.get(key2) if key2 else None
        used = 1 if spec is not None else 0
        if spec is None:
            spec = codes.get(f"{cmd:02X}")
        frame = {"to": f"{to:02X}", "frm": f"{frm:02X}", "cmd": f"{cmd:02X}",
                 "sub": f"{rest[0]:02X}" if used else None, "data": " ".join(f"{b:02X}" for b in rest[used:]),
                 "known": spec is not None, "name": f"{cmd:02X}", "rx": "?"}
        if spec is not None:
            rx = spec["rx"]
            payload = rest[used:]
            if rx == "select":
                rx = {0: "selected", 1: "unselected"}.get(rest[0] if rest else -1, "?")
                payload = rest[1:]
            frame.update(name=spec["name"], rx=rx, **{lang: spec[lang] for lang in LANGS})
            value = civ_value(spec.get("value", ""), payload)
            if value is not None:
                frame["value"] = value
            # Changement de VFO ou de récepteur (07 00 / 01 / B0 / D0 / D1), pas une simple lecture (07 D2)
            if spec.get("vfo_switch") and payload and payload[0] in (0x00, 0x01, 0xB0, 0xD0, 0xD1):
                frame["vfo_switch"] = True
        frames.append(frame)
    return frames


def decode_hex(hex_text: str) -> tuple[str, list[dict]]:
    """Octets lus dans le journal de rigctld (« fe fe 94 e0 03 fd » ou « 46 41 3b ») -> (protocole, trames) :
    « icom_civ » (commence par FE FE), « yaesu_newcat » (texte « XX…; »), sinon « bytes » sans trame."""
    try:
        data = [int(h, 16) for h in hex_text.split()]
    except ValueError:
        return "bytes", []
    if len(data) >= 2 and data[0] == 0xFE and data[1] == 0xFE:
        return "icom_civ", decode_civ_bytes(data)
    if data and all(0x20 <= b < 0x7F for b in data):
        text = bytes(data).decode("ascii")
        if text.endswith(";"):
            return "yaesu_newcat", decode_cat_ascii(text)
    return "bytes", []
