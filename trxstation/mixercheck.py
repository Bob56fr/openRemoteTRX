# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Réglages ALSA de la carte son du poste sous Linux (lot N1 des modes numériques,
docs/numerique-etalonnage-cahier-des-charges.md § 10 ; piège du 2026-12-28 dans docs/pieges.md) : la puce C-Media de
l'IC-7300MK2 démarrait avec le gain d'entrée au MAXIMUM (+23 dB) et son AGC en service : son reçu saturé, niveau qui
pompe, mauvais pour le FT8 et la SSTV.

LECTURE seule (`amixer -c N contents`, sans droits particuliers) ; aucune écriture : la marche à suivre donne la
commande `amixer cset numid=…` (jamais `amixer sset`, qui change aussi la sortie jointe sur cette puce) puis
`sudo alsactl store`. Aucun nom de poste ni de puce ici : les contrôles sont reconnus par leur nom ALSA générique
(« … Capture Volume », « Auto Gain Control »)."""
from __future__ import annotations

import re
from dataclasses import dataclass

_HEAD = re.compile(r"^numid=(\d+),iface=(\w+),name='([^']*)'")
_TYPE = re.compile(r"type=(\w+).*?values=(\d+)(?:,min=(-?\d+),max=(-?\d+))?")
_MINMAX = re.compile(r"dBminmax-min=(-?[\d.]+)dB,max=(-?[\d.]+)dB")
_SCALE = re.compile(r"dBscale-min=(-?[\d.]+)dB,step=(-?[\d.]+)dB")
_CARD = re.compile(r"^card (\d+): (\S+) \[(.+?)\], device (\d+):")
GAIN_MARGIN_DB = 5.0                 # gain conseillé : 5 dB sous le maximum (relevé de minix-bzh : +18 dB pour +23)


@dataclass(frozen=True)
class Control:
    numid: int
    iface: str
    name: str
    kind: str                         # INTEGER, BOOLEAN, ENUMERATED…
    values: tuple[str, ...]
    low: int | None = None
    high: int | None = None
    db_min: float | None = None       # dB de `low`
    db_max: float | None = None       # dB de `high` (dBminmax) ou calculé (dBscale)

    def db(self, value: int) -> float | None:
        if None in (self.low, self.high, self.db_min, self.db_max) or self.high == self.low:
            return None
        return self.db_min + (self.db_max - self.db_min) * (value - self.low) / (self.high - self.low)

    def ints(self) -> list[int]:
        out = []
        for v in self.values:
            try:
                out.append(int(v))
            except ValueError:
                pass
        return out


@dataclass(frozen=True)
class Finding:
    kind: str                         # "agc_on", "gain_max", "gain_ok"
    numid: int
    name: str
    gain_db: float | None = None      # gain actuel
    value: int | None = None          # valeur conseillée (gain_max)
    target_db: float | None = None


def parse_contents(text: str) -> list[Control]:
    """`amixer -c N contents` -> contrôles ; lignes inconnues ignorées."""
    controls: list[Control] = []
    current: dict | None = None

    def close() -> None:
        if current is not None:
            controls.append(Control(**current))

    for line in text.splitlines():
        head = _HEAD.match(line)
        if head:
            close()
            current = {"numid": int(head.group(1)), "iface": head.group(2), "name": head.group(3),
                       "kind": "", "values": ()}
            continue
        if current is None:
            continue
        body = line.strip()
        if body.startswith("; type="):
            m = _TYPE.search(body)
            if m:
                current["kind"] = m.group(1)
                if m.group(3) is not None:
                    current["low"], current["high"] = int(m.group(3)), int(m.group(4))
        elif body.startswith(": values="):
            current["values"] = tuple(v.strip() for v in body[len(": values="):].split(","))
        elif body.startswith("| dB"):
            mm, sc = _MINMAX.search(body), _SCALE.search(body)
            if mm:
                current["db_min"], current["db_max"] = float(mm.group(1)), float(mm.group(2))
            elif sc and current.get("low") is not None and current.get("high") is not None:
                current["db_min"] = float(sc.group(1))
                current["db_max"] = float(sc.group(1)) + float(sc.group(2)) * (current["high"] - current["low"])
    close()
    return controls


def capture_gain(controls: list[Control]) -> Control | None:
    """Gain d'entrée analogique : « … Capture Volume » de type entier avec une échelle en dB (le « Digital » en
    dernier recours)."""
    found = [c for c in controls if c.iface == "MIXER" and c.kind == "INTEGER" and c.name.endswith("Capture Volume")
             and c.db(c.low if c.low is not None else 0) is not None and c.ints()]
    found.sort(key=lambda c: "digital" in c.name.lower())
    return found[0] if found else None


def analyse(text: str) -> list[Finding]:
    """Constats sur la carte : AGC de la puce en service, gain d'entrée au maximum (avec un gain positif), sinon le
    gain relevé."""
    controls = parse_contents(text)
    out: list[Finding] = []
    for c in controls:
        if c.kind == "BOOLEAN" and "auto gain" in c.name.lower() and "on" in c.values:
            out.append(Finding("agc_on", c.numid, c.name))
    gain = capture_gain(controls)
    if gain is not None:
        value = max(gain.ints())
        db = gain.db(value)
        if value == gain.high and db is not None and db > 0:
            target = db - GAIN_MARGIN_DB
            best = min(range(gain.low, gain.high + 1), key=lambda v: abs(gain.db(v) - target))
            out.append(Finding("gain_max", gain.numid, gain.name, db, best, gain.db(best)))
        else:
            out.append(Finding("gain_ok", gain.numid, gain.name, db))
    return out


def card_index(spec: str, arecord_list: str) -> int | None:
    """Numéro de la carte ALSA d'un nom de station.toml (« USB Audio Device: - (hw:0,0) » de PortAudio,
    « plughw:CARD=CODEC,DEV=0 » d'ALSA) d'après `arecord -l` ; None si introuvable. Le numéro « hw:N » de PortAudio
    n'est pas celui d'ALSA : la carte est reconnue par son nom."""
    alsa = re.search(r"CARD=([^,]+)", spec or "")
    wanted = (alsa.group(1) if alsa else (spec or "").split(":", 1)[0]).strip().lower()
    if not wanted:
        return None
    for line in arecord_list.splitlines():
        m = _CARD.match(line)
        if m and wanted in (m.group(2).lower(), m.group(3).lower()):
            return int(m.group(1))
    return None


def fmt_db(db: float | None) -> str:
    return "?" if db is None else f"{db:+.0f}"
