# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Banc du SQLvox, lot SV1 (docs/scan-cahier-des-charges.md § 26) : l'opérateur qui écoute appuie sur « Voix » ou
« Pas voix » ; la station garde les DERNIÈRES secondes du son reçu (déjà entendues) dans state_dir/sqlvox-banc/, en WAV
mono 48 kHz 16 bits, avec un JSON (étiquette, fréquence, mode, S-mètre, squelch). Ces fichiers servent à choisir et
régler le détecteur de voix (SV2) ; ils ne quittent jamais la station d'eux-mêmes.

Son pris APRÈS le gain et le limiteur de réception, AVANT FreeDV et SELCALL (le son du poste, comme le détecteur
l'entendra). L'anneau est VIDÉ pendant une émission : jamais de son émis ni de retour d'émission dans le banc.
Réception seule : rien ici ne parle au poste."""
from __future__ import annotations

import json
import re
import shutil
import time
import wave
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..gateway.audio.pcm import FRAME_S, SAMPLE_RATE

LABELS = ("voice", "other")              # « Voix » / « Pas voix » (bruit, porteuse, numérique, QRM…)
CLIP_S = 10.0                            # secondes gardées par appui
RING_S = 12.0                            # anneau un peu plus long que l'extrait
MIN_S = 3.0                              # moins de son reçu depuis la dernière émission ou le démarrage : refusé
MIN_FREE_BYTES = 500 * 1024 * 1024       # disque presque plein : refusé (la station passe avant le banc)
DIR_NAME = "sqlvox-banc"
NAME_RE = re.compile(r"^\d{8}-\d{6}-\d{3}-(voice|other)$")


class BenchRefused(Exception):
    """Refus d'un enregistrement : `reason` = code de refus envoyé au client (client.<langue>.json « refus.* »)."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class Clip:
    name: str                            # sans extension : AAAAMMJJ-HHMMSS-mmm-<étiquette> (heure UTC)
    seconds: float
    count: int                           # extraits gardés après celui-ci


class RxRing:
    """Les RING_S dernières secondes du son reçu, trames de 20 ms ; vidé dès que `transmitting()` est vrai."""

    def __init__(self, transmitting: Callable[[], bool] = lambda: False, seconds: float = RING_S):
        self.transmitting = transmitting
        self._frames: deque[bytes] = deque(maxlen=max(1, round(seconds / FRAME_S)))

    def feed(self, pcm: bytes) -> None:
        if self.transmitting():
            self._frames.clear()
            return
        self._frames.append(pcm)

    def seconds(self) -> float:
        return sum(len(f) for f in self._frames) / (2 * SAMPLE_RATE)

    def last(self, seconds: float) -> bytes:
        want = round(seconds * 2 * SAMPLE_RATE)
        out, size = [], 0
        for frame in reversed(self._frames):
            if size >= want:
                break
            out.append(frame)
            size += len(frame)
        data = b"".join(reversed(out))
        return data[-want:] if len(data) > want else data


class BenchStore:
    """Extraits étiquetés dans `folder` ; `max_clips` au plus (refus au-delà : rien n'est jamais effacé d'office,
    l'opérateur a choisi chaque extrait)."""

    def __init__(self, folder: Path, ring: RxRing, max_clips: int = 200, clock: Callable[[], float] = time.time,
                 free_bytes: Callable[[Path], int] | None = None):
        self.folder, self.ring, self.max_clips, self._clock = Path(folder), ring, max_clips, clock
        self._free = free_bytes or (lambda p: shutil.disk_usage(p).free)

    def count(self) -> int:
        if not self.folder.is_dir():
            return 0
        return sum(1 for p in self.folder.glob("*.wav") if NAME_RE.fullmatch(p.stem))

    def status(self) -> dict:
        return {"count": self.count(), "max": self.max_clips}

    def save(self, label: str, meta: dict) -> Clip:
        """Écrit l'extrait (appelé hors de la boucle asyncio : écriture disque). BenchRefused sur refus."""
        if label not in LABELS:
            raise BenchRefused("invalid_params")
        if self.count() >= self.max_clips:
            raise BenchRefused("sqlvox_bench_full")
        if self.ring.seconds() < MIN_S:
            raise BenchRefused("sqlvox_bench_short")
        pcm = self.ring.last(CLIP_S)
        self.folder.mkdir(parents=True, exist_ok=True)
        if self._free(self.folder) < MIN_FREE_BYTES:
            raise BenchRefused("sqlvox_bench_disk")
        now = self._clock()
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(now)) + f"-{int(now * 1000) % 1000:03d}"
        name = f"{stamp}-{label}"
        tmp = self.folder / (name + ".wav.part")
        with wave.open(str(tmp), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(SAMPLE_RATE)
            out.writeframes(pcm)
        seconds = len(pcm) / (2 * SAMPLE_RATE)
        info = {"label": label, "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
                "seconds": round(seconds, 2), "sample_rate": SAMPLE_RATE, **meta}
        (self.folder / (name + ".json")).write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.folder / (name + ".wav"))
        return Clip(name, round(seconds, 2), self.count())


def rig_meta(state, version: str) -> dict:
    """Ce que la station sait du poste au moment de l'appui (RigState de gateway/cat/link.py)."""
    levels = getattr(state, "levels", {}) or {}
    return {"frequency_hz": state.frequency_hz, "mode": state.mode, "passband_hz": state.passband_hz,
            "strength_db": state.strength_db, "squelch": levels.get("SQL"), "dcd": state.dcd,
            "agc": levels.get("AGC"), "station_version": version}

