# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Trame d'un canal (docs/canaux-cahier-des-charges.md § 5.1) et son format `ORS2` entre processus (§ 5.3).

Octets d'une trame `ORS2` (petit-boutiste ; vecteurs : tests/protocol/channels_vectors.json) :

    0   4  « ORS2 »
    4   1  version du format (1)
    5   1  type (1 = trame de canal ; un autre type est SAUTÉ grâce aux deux longueurs qui suivent)
    6   2  longueur de l'en-tête (octets, du début jusqu'aux échantillons)
    8   4  longueur des échantillons (octets)
    12  4  seq
    16  4  drapeaux (FLAG_*)
    20  8  sample_index (non signé)
    28  8  utc_ns (signé)
    36  8  freq_hz (signé ; 0 = inconnue)
    44  4  rate (Hz)
    48  4  bw_hz (0 = inconnue)
    52  1  format (1 pcm16, 2 f32, 3 iq32)
    53  1  longueur n du nom du canal (ASCII)
    54  1  longueur m du mode (ASCII, vide = inconnu)
    55  1  réservé (0)
    56  n  nom du canal, puis m octets du mode, puis les échantillons

Sur UDP, chaque datagramme porte devant la trame le jeton de 16 octets du module (comme `ORSA`) : c'est une
enveloppe du transport, pas une partie de la trame. Un en-tête plus long d'une version future est accepté : les
champs connus sont lus, le reste de l'en-tête est sauté.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

MAGIC = b"ORS2"
VERSION = 1
TYPE_FRAME = 1
FIXED = struct.Struct("<4sBBHIIIQqqIIBBBB")          # 56 octets
assert FIXED.size == 56

FLAG_TX = 1           # émission du poste en cours, ou dans la seconde qui suit (§ 7)
FLAG_GAP = 2          # échantillons manquants juste avant cette trame
FLAG_OVERLOAD = 4     # saturation de la source
FLAG_CLIP = 8         # écrêtage dans le moteur
FLAG_RESUMED = 16     # première trame après une suspension (un trou la précède)
FLAG_NAMES = {FLAG_TX: "tx", FLAG_GAP: "gap", FLAG_OVERLOAD: "overload", FLAG_CLIP: "clip",
              FLAG_RESUMED: "resumed"}

FORMATS = {"pcm16": 1, "f32": 2, "iq32": 3}
FORMAT_NAMES = {v: k for k, v in FORMATS.items()}
BYTES_PER_SAMPLE = {"pcm16": 2, "f32": 4, "iq32": 8}


class FrameError(ValueError):
    """Trame `ORS2` illisible (jamais une exception d'un autre type pour une entrée externe)."""


@dataclass(frozen=True)
class Frame:
    channel: str
    seq: int
    sample_index: int
    utc_ns: int
    rate: int
    format: str
    freq_hz: int | None
    mode: str | None
    bw_hz: int | None
    flags: int
    samples: bytes = field(repr=False)

    @property
    def count(self) -> int:
        """Nombre d'échantillons de la trame."""
        return len(self.samples) // BYTES_PER_SAMPLE[self.format]

    @property
    def tx(self) -> bool:
        return bool(self.flags & FLAG_TX)

    @property
    def gap(self) -> bool:
        return bool(self.flags & FLAG_GAP)

    @property
    def resumed(self) -> bool:
        return bool(self.flags & FLAG_RESUMED)

    def flag_names(self) -> list[str]:
        return [name for bit, name in FLAG_NAMES.items() if self.flags & bit]


def _ascii(text: str, what: str) -> bytes:
    try:
        raw = text.encode("ascii")
    except UnicodeEncodeError as exc:
        raise FrameError(f"{what} non ASCII : {text!r}") from exc
    if len(raw) > 255:
        raise FrameError(f"{what} trop long ({len(raw)} octets)")
    return raw


def encode(frame: Frame) -> bytes:
    if frame.format not in FORMATS:
        raise FrameError(f"format inconnu : {frame.format}")
    if len(frame.samples) % BYTES_PER_SAMPLE[frame.format]:
        raise FrameError("échantillons incomplets")
    name = _ascii(frame.channel, "nom du canal")
    if not name:
        raise FrameError("nom du canal vide")
    mode = _ascii(frame.mode or "", "mode")
    head_len = FIXED.size + len(name) + len(mode)
    head = FIXED.pack(MAGIC, VERSION, TYPE_FRAME, head_len, len(frame.samples), frame.seq & 0xFFFFFFFF,
                      frame.flags & 0xFFFFFFFF, frame.sample_index, frame.utc_ns, frame.freq_hz or 0, frame.rate,
                      frame.bw_hz or 0, FORMATS[frame.format], len(name), len(mode), 0)
    return head + name + mode + frame.samples


def frame_length(data: bytes) -> int | None:
    """Longueur totale de la trame qui commence `data` (None = en-tête pas encore complet) : sert à découper un flux."""
    if len(data) < 12:
        return None
    if data[:4] != MAGIC:
        raise FrameError("signature ORS2 absente")
    head_len, payload = struct.unpack_from("<HI", data, 6)
    if head_len < 12:
        raise FrameError("en-tête trop court")
    return head_len + payload


def decode(data: bytes) -> Frame | None:
    """Une trame complète -> `Frame` ; un TYPE inconnu -> None (à sauter) ; tout défaut -> FrameError."""
    total = frame_length(data)
    if total is None or len(data) < total:
        raise FrameError("trame tronquée")
    if len(data) != total:
        raise FrameError("octets en trop après la trame")
    kind = data[5]
    if kind != TYPE_FRAME:
        return None
    if len(data) < FIXED.size or data[6] | data[7] << 8 < FIXED.size:
        raise FrameError("en-tête de trame de canal trop court")
    (_m, _version, _t, head_len, payload, seq, flags, index, utc_ns, freq, rate, bw, fmt, n, m,
     _r) = FIXED.unpack_from(data, 0)
    if FIXED.size + n + m > head_len:
        raise FrameError("noms plus longs que l'en-tête")
    if fmt not in FORMAT_NAMES:
        raise FrameError(f"format inconnu : {fmt}")
    if rate <= 0:
        raise FrameError("cadence nulle")
    fmt_name = FORMAT_NAMES[fmt]
    if payload % BYTES_PER_SAMPLE[fmt_name]:
        raise FrameError("échantillons incomplets")
    try:
        channel = data[FIXED.size:FIXED.size + n].decode("ascii")
        mode = data[FIXED.size + n:FIXED.size + n + m].decode("ascii")
    except UnicodeDecodeError as exc:
        raise FrameError("nom non ASCII") from exc
    if not channel:
        raise FrameError("nom du canal vide")
    return Frame(channel=channel, seq=seq, sample_index=index, utc_ns=utc_ns, rate=rate, format=fmt_name,
                 freq_hz=freq or None, mode=mode or None, bw_hz=bw or None, flags=flags,
                 samples=bytes(data[head_len:head_len + payload]))
