# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Analyse du signal, sous-mode Y « Capture » (cahier de l'analyse du signal § 13 ; lot AN4a).

Pendant une analyse au fil de l'eau, l'IQ du canal (48 kHz, celui que reçoit `analyse.LiveAnalyser`) est enregistré
60 s au PLUS, en entiers 16 bits avec un facteur d'échelle par bloc de 20 ms (`BLOCK`) : la dynamique d'un signal
faible est gardée (le facteur suit le niveau du bloc). La capture finie, elle est traitée en entier par un moteur neuf
sur l'IQ ENREGISTRÉ (le fichier rejoue exactement ce qui a été calculé), puis rangée dans un fichier `.orxa` (zip,
format figé de `docs/protocole-diffusion.md` § 6) :

- `manifest.json` : format, version de la station, fréquence, mode, cadence, durée, fin, gabarits, échelle ;
- `iq.bin` : I, Q entrelacés, int16 petit-boutien ; `scales.bin` : float32 petit-boutien, un par bloc ;
- `status.json` : changements d'état du SDR pendant la capture (saturation, trous), en échantillons ;
- `results.json` : résultats du moteur (mêmes clés que l'analyse au fil de l'eau) ; `events.json` ; `summary.json`.

Ni adresse IP, ni nom de machine, ni numéro de série. Calculs purs : aucun accès au matériel ni au réseau.
"""
from __future__ import annotations

import calendar
import io
import json
import re
import time
import zipfile
from typing import Any, Callable

import numpy as np

from . import analyse
from .capstore import is_raspberry_pi  # noqa: F401  (Raspberry Pi : capture en mémoire seulement)

FORMAT = 1                      # format du fichier .orxa (un ajout s'y écrit, rien ne se renomme)
FS = analyse.FS
MAX_S = 60                      # 60 s au PLUS (décision 9 du cahier)
MIN_S = 1.0                     # plus courte : rien n'est traité (« trop courte »)
BLOCK = 960                     # échantillons complexes par facteur d'échelle (20 ms, une trame IQ de sdr-core)
FULL = 32767.0
ENDS = ("duree", "arret", "emission", "reglage", "analyse", "sdr", "fin_emission")   # causes de fin ; fin_emission : mode A (AN5a)
STAGES = ("analyse", "fichier")


class Recorder:
    """IQ du canal en cours d'enregistrement. `feed` reçoit les octets float32 (I, Q) de sdr-core."""

    def __init__(self, *, freq_hz: int, mode: str, masks: list[str], snr_min_db: int, narrow: bool,
                 clock: Callable[[], float] = time.time, max_s: int = MAX_S, analysis_mode: str = "B",
                 montage: str | None = None) -> None:
        self.max_n = int(max_s * FS)
        self.iq = np.zeros(2 * self.max_n, dtype="<i2")
        self.scales = np.zeros((self.max_n + BLOCK - 1) // BLOCK, dtype="<f4")
        self.n = 0                                  # échantillons complexes enregistrés
        self.pending = np.zeros(0, dtype=np.complex64)
        self.status: list[list[int]] = []          # [échantillon, saturation 0/1, trous cumulés]
        self.freq_hz, self.mode, self.masks = int(freq_hz), str(mode), list(masks)
        self.snr_min_db, self.narrow = int(snr_min_db), bool(narrow)
        # mode A (lot AN5a) : émission de la station, montage d'étalonnage ; écrits dans le manifeste
        self.analysis_mode = analysis_mode if analysis_mode in ("A", "B") else "B"
        self.montage = montage if self.analysis_mode == "A" else None
        self.started = clock()
        self.end: str | None = None

    @property
    def seconds(self) -> float:
        return (self.n + len(self.pending)) / FS

    @property
    def full(self) -> bool:
        return self.n >= self.max_n

    def feed(self, data: bytes) -> bool:
        """Ajoute des IQ ; True quand les 60 s sont pleines (le reste est ignoré)."""
        if self.full or self.end is not None:
            return self.full
        raw = np.frombuffer(bytes(data)[: len(data) - len(data) % 8], dtype="<f4")
        x = (raw[0::2] + 1j * raw[1::2]).astype(np.complex64)
        self.pending = np.concatenate((self.pending, x))
        while len(self.pending) >= BLOCK and not self.full:
            block, self.pending = self.pending[:BLOCK], self.pending[BLOCK:]
            self._store(block)
        return self.full

    def _store(self, block: np.ndarray) -> None:
        k = self.n // BLOCK
        take = min(len(block), self.max_n - self.n)
        block = block[:take]
        peak = float(max(np.max(np.abs(block.real), initial=0.0), np.max(np.abs(block.imag), initial=0.0)))
        scale = peak / FULL if peak > 0 and np.isfinite(peak) else 1.0 / FULL
        self.scales[k] = scale
        out = np.empty(2 * take, dtype=np.float64)
        out[0::2], out[1::2] = block.real / scale, block.imag / scale
        self.iq[2 * self.n: 2 * (self.n + take)] = np.clip(np.round(out), -FULL, FULL).astype("<i2")
        self.n += take

    def note_status(self, overload: bool, gaps: int) -> None:
        last = self.status[-1] if self.status else None
        row = [self.n + len(self.pending), 1 if overload else 0, int(gaps)]
        if last is None or last[1:] != row[1:]:
            self.status.append(row)

    def finish(self, end: str) -> None:
        """Fin de l'enregistrement : le dernier bloc incomplet est gardé (complété de zéros côté facteur)."""
        if self.end is not None:
            return
        self.end = end if end in ENDS else "arret"
        if len(self.pending) and not self.full:
            self._store(self.pending)
        self.pending = np.zeros(0, dtype=np.complex64)


def decode_iq(iq: np.ndarray, scales: np.ndarray, n: int) -> np.ndarray:
    """IQ complexes reconstitués depuis le fichier (int16 × facteur du bloc)."""
    i = iq[0: 2 * n: 2].astype(np.float64)
    q = iq[1: 2 * n: 2].astype(np.float64)
    s = np.repeat(scales.astype(np.float64), BLOCK)[:n]
    return (i + 1j * q) * s


def process(rec: Recorder, masks_by_id: dict, progress: Callable[[str, int], None] | None = None,
            chunk: int = BLOCK * 25) -> dict[str, Any]:
    """Traitement de la capture entière par un moteur neuf (dans un fil d'exécution : calcul pur)."""
    mode = rec.mode if rec.mode in analyse.masksmod.MODES else "USB"
    eng = analyse.LiveAnalyser(analyse.Settings(mode=mode, freq_hz=float(rec.freq_hz),
                                                masks=[masks_by_id[m] for m in rec.masks if m in masks_by_id],
                                                snr_min_db=float(rec.snr_min_db)))
    x = decode_iq(rec.iq, rec.scales, rec.n)
    status = list(rec.status)
    results: list[dict] = []
    for start in range(0, rec.n, chunk):
        while status and status[0][0] <= start:
            _, ov, gaps = status.pop(0)
            eng.feed_status(overload=bool(ov), gaps=int(gaps))
        eng.feed_iq(x[start:start + chunk])
        results.extend(eng.poll())
        if progress is not None:
            progress("analyse", min(99, int(100 * (start + chunk) / max(1, rec.n))))
    results.extend(eng.poll())
    events = [e for r in results for e in r.get("events", [])]
    return {"results": results, "events": events, "summary": summarize(results, rec)}


def summarize(results: list[dict], rec: Recorder) -> dict[str, Any]:
    """Résumé : périodes par état, pire marge et verdicts par gabarit, PEP la plus forte."""
    states: dict[str, int] = {}
    masks: dict[str, dict[str, Any]] = {}
    pep = None
    for r in results:
        st = r.get("state") or "?"
        states[st] = states.get(st, 0) + 1
        if isinstance(r.get("pep_dbfs"), (int, float)) and st == "ok":
            pep = r["pep_dbfs"] if pep is None else max(pep, r["pep_dbfs"])
        for m in r.get("masks") or []:
            s = masks.setdefault(m.get("id", "?"), {"verdicts": {}, "worst_margin_db": None, "worst_margin_hz": None})
            v = m.get("verdict", "?")
            s["verdicts"][v] = s["verdicts"].get(v, 0) + 1
            for key, out in (("margin_db", "worst_margin_db"), ("margin_hz", "worst_margin_hz")):
                val = m.get(key)
                if isinstance(val, (int, float)) and v in ("dans", "hors"):
                    s[out] = val if s[out] is None else min(s[out], val)
    for s in masks.values():
        s["verdict"] = "hors" if s["verdicts"].get("hors") else ("dans" if s["verdicts"].get("dans") else
                                                                 ("voisin" if s["verdicts"].get("voisin")
                                                                  else "non_mesurable"))
    return {"duration_s": round(rec.n / FS, 3), "periods": len(results), "states": states, "masks": masks,
            "pep_max_dbfs": pep, "end": rec.end}


def file_name(rec: Recorder, redo_t: float | None = None) -> str:
    """Nom du fichier ; une analyse REFAITE (lot AN4e) garde la date du signal et ajoute `-r` + l'heure UTC du
    nouveau traitement : l'original n'est jamais remplacé."""
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(rec.started))
    redo = "" if redo_t is None else "-r" + time.strftime("%H%M%S", time.gmtime(redo_t))
    return f"capture-{stamp}-{rec.freq_hz // 1000}kHz-{rec.mode}{redo}.orxa"


def masks_info(ids: list[str]) -> list[dict[str, Any]]:
    """Description des gabarits (type, source citée, noms en 4 langues), pour relire le fichier sans la station."""
    from . import masks as masksmod
    known = masksmod.load_all()
    return [{"id": m.id, "type": m.type, "source": m.source, "nom": dict(m.names)}
            for m in (known.get(i) for i in ids) if m is not None]


def build_orxa(rec: Recorder, processed: dict[str, Any], station_version: str,
               redo: dict[str, Any] | None = None) -> bytes:
    """Fichier .orxa (zip) : IQ et facteurs stockés tels quels, JSON compressés. `redo` (lot AN4e) : analyse refaite
    sur un fichier relu, `{from, station_version, at, masks}` écrit dans le manifeste (`reprocessed`)."""
    blocks = (rec.n + BLOCK - 1) // BLOCK
    manifest = {"format": FORMAT, "kind": "openremotetrx-analysis-capture", "station_version": station_version,
                "analysis_mode": rec.analysis_mode, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(rec.started)),
                "freq_hz": rec.freq_hz, "mode": rec.mode, "fs": FS, "samples": rec.n, "duration_s": round(rec.n / FS, 3),
                "iq": {"file": "iq.bin", "type": "int16le", "layout": "IQ", "block": BLOCK, "scales": "scales.bin",
                       "scale_type": "float32le", "blocks": blocks},
                "end": rec.end, "masks": rec.masks, "snr_min_db": rec.snr_min_db, "narrow": rec.narrow,
                "engine": {"nfft": analyse.NFFT, "period_s": analyse.PERIOD_S},
                "masks_info": masks_info(rec.masks),
                "files": ["manifest.json", "iq.bin", "scales.bin", "status.json", "results.json", "events.json",
                          "summary.json"]}
    if rec.montage:
        manifest["montage"] = rec.montage
    if redo is not None:
        manifest["reprocessed"] = dict(redo)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        def put(name: str, obj: Any) -> None:
            z.writestr(name, json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
        put("manifest.json", manifest)
        z.writestr(zipfile.ZipInfo("iq.bin", date_time=time.gmtime(rec.started)[:6]),
                   rec.iq[: 2 * rec.n].tobytes(), compress_type=zipfile.ZIP_STORED)
        z.writestr(zipfile.ZipInfo("scales.bin", date_time=time.gmtime(rec.started)[:6]),
                   rec.scales[:blocks].tobytes(), compress_type=zipfile.ZIP_STORED)
        put("status.json", rec.status)
        put("results.json", processed["results"])
        put("events.json", processed["events"])
        put("summary.json", processed["summary"])
    return buf.getvalue()


def read_orxa(data: bytes, max_bytes: int = 64 * 1024 * 1024) -> dict[str, Any]:
    """Relecture d'un fichier .orxa (DONNÉE NON FIABLE) : manifeste, tailles et format vérifiés ; ValueError sinon."""
    if len(data) > max_bytes:
        raise ValueError("fichier trop gros")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        man = json.loads(z.read("manifest.json"))
    except (zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise ValueError("pas un fichier .orxa") from exc
    if not isinstance(man, dict) or man.get("kind") != "openremotetrx-analysis-capture":
        raise ValueError("pas un fichier .orxa")
    if not isinstance(man.get("format"), int) or man["format"] > FORMAT:
        raise ValueError("format trop récent")
    n, blocks = man.get("samples"), (man.get("iq") or {}).get("blocks")
    if not isinstance(n, int) or not 0 < n <= MAX_S * FS or blocks != (n + BLOCK - 1) // BLOCK:
        raise ValueError("tailles incohérentes")
    if z.getinfo("iq.bin").file_size != 4 * n or z.getinfo("scales.bin").file_size != 4 * blocks:
        raise ValueError("tailles incohérentes")
    iq = np.frombuffer(z.read("iq.bin"), dtype="<i2")
    scales = np.frombuffer(z.read("scales.bin"), dtype="<f4")
    if not np.all(np.isfinite(scales)):
        raise ValueError("facteurs d'échelle invalides")
    return {"manifest": man, "iq": decode_iq(iq, scales, n), "summary": json.loads(z.read("summary.json"))}


# ------------------------------------------------------------------ analyse refaite sur un fichier relu (lot AN4e)
MASK_ID = re.compile(r"^[a-z0-9_]{1,40}$")
MAX_STATUS = 100_000


def recorder_from_orxa(data: bytes) -> tuple[Recorder, dict[str, Any]]:
    """Capture relue d'un fichier .orxa (DONNÉE NON FIABLE) pour un NOUVEAU traitement : IQ et facteurs repris tels
    quels, réglages du manifeste vérifiés ; rend (capture, manifeste). ValueError si quelque chose ne va pas."""
    from . import masks as masksmod
    man = read_orxa(data)["manifest"]
    z = zipfile.ZipFile(io.BytesIO(data))
    n = int(man["samples"])
    blocks = (n + BLOCK - 1) // BLOCK
    f, mode = man.get("freq_hz"), man.get("mode")
    if isinstance(f, bool) or not isinstance(f, int) or not 0 < f < 10 ** 10 or mode not in masksmod.MODES:
        raise ValueError("fréquence ou mode")
    try:
        started = float(calendar.timegm(time.strptime(str(man.get("started")), "%Y-%m-%dT%H:%M:%SZ")))
    except ValueError as exc:
        raise ValueError("début") from exc
    ids = man.get("masks")
    if not isinstance(ids, list) or len(ids) > 20 or any(not isinstance(m, str) or not MASK_ID.match(m) for m in ids):
        raise ValueError("gabarits")
    snr = man.get("snr_min_db")
    snr = snr if isinstance(snr, int) and not isinstance(snr, bool) and 10 <= snr <= 40 else 20
    try:
        status = json.loads(z.read("status.json"))
    except (KeyError, ValueError) as exc:
        raise ValueError("état du SDR") from exc
    if not isinstance(status, list) or len(status) > MAX_STATUS:
        raise ValueError("état du SDR")
    prev = -1
    for row in status:
        if (not isinstance(row, list) or len(row) != 3 or any(isinstance(v, bool) or not isinstance(v, int) for v in row)
                or not prev <= row[0] <= n or row[1] not in (0, 1) or row[2] < 0):
            raise ValueError("état du SDR")
        prev = row[0]
    montage = man.get("montage") if isinstance(man.get("montage"), str) and MASK_ID.match(man["montage"]) else None
    rec = Recorder(freq_hz=f, mode=mode, masks=ids, snr_min_db=snr, narrow=man.get("narrow") is True,
                   clock=lambda: started, max_s=0, analysis_mode=man.get("analysis_mode", "B"), montage=montage)
    rec.max_n, rec.n = n, n
    rec.iq = np.frombuffer(z.read("iq.bin"), dtype="<i2").copy()
    rec.scales = np.frombuffer(z.read("scales.bin"), dtype="<f4")[:blocks].copy()
    rec.status = [list(r) for r in status]
    rec.end = man.get("end") if man.get("end") in ENDS else "arret"
    return rec, man
