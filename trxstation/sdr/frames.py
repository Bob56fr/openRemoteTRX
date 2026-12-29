# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Trames écrites par sdr-core sur sa sortie standard (docs/protocole.md § 18, lot S1a du module SDR).

Chaque trame : en-tête de 12 octets « ORS1 », type (uint32 petit-boutiste), longueur (uint32), puis la charge.
- type 1, ligne de waterfall : centre (float64, Hz), largeur (float64, Hz), cases (uint16), réservé (uint16),
  puis une valeur uint8 par case, de la fréquence la plus basse à la plus haute ;
  niveau en dBFS = DB_MIN + valeur × DB_STEP (0 = -150 dBFS, 255 = -22,5 dBFS) ;
- type 2, objet JSON (UTF-8) : « started », « status », « event », « error », « stopped » ;
- type 3, son démodulé : 960 échantillons int16 (20 ms à 48 kHz), seulement après « audio 1 » ;
- type 4, IQ du canal (sdr-core 1.3, lot AN3 de l'analyse du signal) : 960 échantillons complexes float32 (I, Q
  entrelacés, petit-boutistes, pleine échelle = 1,0) à 48 kHz autour de la fréquence écoutée, seulement après « iq 1 » ;
- type 5, canal de fond (sdr-core 1.7, lot MC2a du bus de canaux) : numéro du canal (uint32), drapeaux (uint32, ceux
  d'`ORS2` : gap, overload, clip, resumed), index du premier échantillon à 48 kHz depuis l'ouverture (uint64), heure
  UTC de ce premier échantillon À L'ANTENNE (int64, ns), fréquence (float64, Hz), puis 960 échantillons int16.
Calculs purs : aucun accès au matériel ni au réseau.
"""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass

MAGIC = b"ORS1"
HEADER = struct.Struct("<4sII")
LINE_HEAD = struct.Struct("<ddHH")
TYPE_LINE, TYPE_JSON, TYPE_AUDIO, TYPE_IQ, TYPE_CHAN = 1, 2, 3, 4, 5
CHAN_HEAD = struct.Struct("<IIQqd")         # 32 octets
IQ_RATE = 48000
AUDIO_BLOCK = 960            # échantillons int16 à 48 kHz (20 ms) par trame de son
MAX_PAYLOAD = 1 << 16          # une ligne de 16 384 cases + son en-tête tient largement
DB_MIN, DB_STEP = -150.0, 0.5


class FrameError(ValueError):
    """Flux illisible : sdr-core et le module ne se comprennent plus (le module relance le cœur)."""


@dataclass(frozen=True)
class Line:
    center_hz: float
    span_hz: float
    values: bytes              # une valeur uint8 par case
    chan_db: float | None = None   # niveau du canal écouté (dBFS), None sans écoute ou sdr-core ancien

    @property
    def bins(self) -> int:
        return len(self.values)


@dataclass(frozen=True)
class Audio:
    pcm: bytes                 # AUDIO_BLOCK échantillons int16 petit-boutistes, mono, 48 kHz


@dataclass(frozen=True)
class Iq:
    data: bytes                # AUDIO_BLOCK échantillons complexes float32 (I, Q entrelacés), 48 kHz


@dataclass(frozen=True)
class Chan:
    id: int
    flags: int
    index: int                 # premier échantillon (48 kHz) depuis l'ouverture du canal
    utc_ns: int                # heure à l'antenne de ce premier échantillon
    freq_hz: float
    pcm: bytes                 # AUDIO_BLOCK échantillons int16 petit-boutistes, mono, 48 kHz


def level_db(value: int) -> float:
    return DB_MIN + value * DB_STEP


def parse_payload(kind: int, payload: bytes) -> Line | dict | Audio | Iq | Chan:
    if kind == TYPE_LINE:
        if len(payload) < LINE_HEAD.size:
            raise FrameError("ligne trop courte")
        center, span, bins, level = LINE_HEAD.unpack_from(payload)
        values = payload[LINE_HEAD.size:]
        if bins != len(values) or not bins:
            raise FrameError(f"ligne de {len(values)} cases annoncée {bins}")
        return Line(center, span, bytes(values), level / 10.0 - 200.0 if level else None)
    if kind == TYPE_AUDIO:
        if len(payload) != 2 * AUDIO_BLOCK:
            raise FrameError(f"son de {len(payload)} octets (attendu {2 * AUDIO_BLOCK})")
        return Audio(bytes(payload))
    if kind == TYPE_IQ:
        if len(payload) != 8 * AUDIO_BLOCK:
            raise FrameError(f"IQ de {len(payload)} octets (attendu {8 * AUDIO_BLOCK})")
        return Iq(bytes(payload))
    if kind == TYPE_CHAN:
        if len(payload) != CHAN_HEAD.size + 2 * AUDIO_BLOCK:
            raise FrameError(f"canal de {len(payload)} octets (attendu {CHAN_HEAD.size + 2 * AUDIO_BLOCK})")
        cid, flags, index, utc_ns, freq = CHAN_HEAD.unpack_from(payload)
        return Chan(cid, flags, index, utc_ns, freq, bytes(payload[CHAN_HEAD.size:]))
    if kind == TYPE_JSON:
        try:
            obj = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FrameError(f"JSON illisible : {exc}") from None
        if not isinstance(obj, dict) or not isinstance(obj.get("t"), str):
            raise FrameError("objet JSON sans champ « t »")
        return obj
    raise FrameError(f"type de trame inconnu : {kind}")


class FrameReader:
    """Découpe un flux d'octets en trames (les octets arrivent par morceaux quelconques)."""

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, data: bytes) -> list[Line | dict | Audio | Iq]:
        self._buf += data
        out: list[Line | dict | Audio | Iq] = []
        while len(self._buf) >= HEADER.size:
            magic, kind, length = HEADER.unpack_from(self._buf)
            if magic != MAGIC:
                raise FrameError("en-tête de trame invalide")
            if length > MAX_PAYLOAD:
                raise FrameError(f"trame trop longue ({length} octets)")
            if len(self._buf) < HEADER.size + length:
                break
            payload = bytes(self._buf[HEADER.size:HEADER.size + length])
            del self._buf[:HEADER.size + length]
            out.append(parse_payload(kind, payload))
        return out


def encode_frame(kind: int, payload: bytes) -> bytes:
    """Trame comme l'écrit sdr-core (faux cœur des essais, vecteurs de test)."""
    return HEADER.pack(MAGIC, kind, len(payload)) + payload


def encode_line(center_hz: float, span_hz: float, values: bytes, chan_db: float | None = None) -> bytes:
    level = 0 if chan_db is None else max(1, min(65535, round((chan_db + 200.0) * 10)))
    return encode_frame(TYPE_LINE, LINE_HEAD.pack(center_hz, span_hz, len(values), level) + bytes(values))


def encode_chan(cid: int, flags: int, index: int, utc_ns: int, freq_hz: float, pcm: bytes) -> bytes:
    return encode_frame(TYPE_CHAN, CHAN_HEAD.pack(cid, flags, index, utc_ns, freq_hz) + bytes(pcm))


def encode_json(obj: dict) -> bytes:
    return encode_frame(TYPE_JSON, json.dumps(obj, separators=(",", ":")).encode("utf-8"))
