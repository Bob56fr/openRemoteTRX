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
- `results.json` : résultats du moteur (mêmes clés que l'analyse au fil de l'eau) ; `events.json` ; `summary.json` ;
- mode A seulement (station 0.394.0+, cahier § 38) : `ref.bin` = son ENVOYÉ AU POSTE ramené à 16 kHz (int16
  petit-boutien, 320 échantillons par trame de 20 ms, trames dans l'ordre d'arrivée) et `ref.json` = {`fs`,
  `frames` [[numéro, instant]…], `iq` [[échantillons d'IQ reçus, instant]…]}, instants en secondes depuis le début
  de la capture (horloge monotone de la machine) : de quoi rejouer l'alignement de `reference.Reference`.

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
REF_FS = 16000                  # son envoyé au poste, dans le fichier : 16 kHz (la BLU ne passe rien au-delà de 3 kHz)
REF_DOWN = FS // REF_FS         # 3
REF_FRAME = 960                 # trame de la passerelle (20 ms à 48 kHz)
REF_MAX_FRAMES = (MAX_S + 10) * 50   # 70 s de trames au plus (garde de l'émission comprise)
REF_MAX_MARKS = (MAX_S + 10) * 100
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
        # mode A, référence (lot AN5b) : trames envoyées au poste et arrivées de l'IQ, instants relatifs à t0
        self.t0: float | None = None
        self.ref_frames: list[list] = []           # [numéro, instant]
        self.ref_pcm: list[bytes] = []             # trames à 48 kHz (jusqu'à la fin), puis…
        self.ref16: np.ndarray | None = None       # … le son à 16 kHz du fichier (après `finish`)
        self.iq_marks: list[list] = []             # [échantillons reçus, instant]

    @property
    def seconds(self) -> float:
        return (self.n + len(self.pending)) / FS

    @property
    def full(self) -> bool:
        return self.n >= self.max_n

    def _rel(self, at: float) -> float:
        if self.t0 is None:
            self.t0 = at
        return round(at - self.t0, 6)

    def note_ref(self, seq: int, at: float, pcm: bytes) -> None:
        """Mode A : une trame de 20 ms envoyée au poste (numéro, instant monotone, int16 à 48 kHz)."""
        if (self.analysis_mode != "A" or self.end is not None or len(self.ref_frames) >= REF_MAX_FRAMES
                or len(pcm) < 2 * REF_FRAME):
            return
        self.ref_frames.append([int(seq) % 2 ** 32, self._rel(float(at))])
        self.ref_pcm.append(bytes(pcm[:2 * REF_FRAME]))

    def feed(self, data: bytes, at: float | None = None) -> bool:
        """Ajoute des IQ ; True quand les 60 s sont pleines (le reste est ignoré). `at` (mode A) : instant
        monotone de l'arrivée de ces IQ, gardé pour rejouer l'alignement de la référence."""
        if self.full or self.end is not None:
            return self.full
        raw = np.frombuffer(bytes(data)[: len(data) - len(data) % 8], dtype="<f4")
        x = (raw[0::2] + 1j * raw[1::2]).astype(np.complex64)
        self.pending = np.concatenate((self.pending, x))
        if at is not None and self.analysis_mode == "A" and len(self.iq_marks) < REF_MAX_MARKS:
            self.iq_marks.append([min(self.n + len(self.pending), self.max_n), self._rel(float(at))])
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
        if self.ref_pcm:                            # référence ramenée à 16 kHz : c'est elle que le fichier rejoue
            self.ref16 = ref_down(self.ref_frames, self.ref_pcm)
            self.ref_pcm = []


def _segments(frames: list[list]) -> list[tuple[int, int]]:
    """Suites de trames de numéros consécutifs (une émission) : [(début, fin)…] en indices de trame."""
    out, a = [], 0
    for i in range(1, len(frames) + 1):
        if i == len(frames) or frames[i][0] != (frames[i - 1][0] + 1) % 2 ** 32:
            out.append((a, i))
            a = i
    return out


def _resample(x: np.ndarray, n_out: int) -> np.ndarray:
    """Changement de cadence par FFT (passe-bas idéal, sans retard) d'une suite continue."""
    spec = np.fft.rfft(x)
    keep = min(len(spec), n_out // 2 + 1)
    out = np.zeros(n_out // 2 + 1, dtype=complex)
    out[:keep] = spec[:keep]
    return np.fft.irfft(out, n_out) * (n_out / len(x))


def ref_down(frames: list[list], pcm: list[bytes]) -> np.ndarray:
    """Trames à 48 kHz -> son à 16 kHz (int16), chaque émission d'un seul tenant (pas de bord à chaque trame)."""
    out = []
    for a, b in _segments(frames):
        x = np.frombuffer(b"".join(pcm[a:b]), dtype="<i2").astype(np.float64)
        out.append(_resample(x, len(x) // REF_DOWN))
    y = np.concatenate(out) if out else np.zeros(0)
    return np.clip(np.round(y), -32768, 32767).astype("<i2")


def ref_up(frames: list[list], ref16: np.ndarray) -> list[bytes]:
    """Son du fichier (16 kHz) -> trames de 960 échantillons à 48 kHz, une par trame enregistrée."""
    n16 = REF_FRAME // REF_DOWN
    out: list[bytes] = []
    for a, b in _segments(frames):
        x = ref16[a * n16: b * n16].astype(np.float64)
        y = np.clip(np.round(_resample(x, len(x) * REF_DOWN)), -32768, 32767).astype("<i2")
        out.extend(y[i * REF_FRAME:(i + 1) * REF_FRAME].tobytes() for i in range(b - a))
    return out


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
    marks = _replay_marks(rec, chunk)
    ref = None
    if marks is not None:                       # mode A : la référence est rejouée au rythme où elle est arrivée
        from .reference import Reference
        ref = Reference(mode)
        eng.ref = ref
        frames = list(zip(rec.ref_frames, ref_up(rec.ref_frames, rec.ref16)))
    start = 0
    for end, at in (marks or [(min(s + chunk, rec.n), None) for s in range(0, rec.n, chunk)]):
        while status and status[0][0] <= start:
            _, ov, gaps = status.pop(0)
            eng.feed_status(overload=bool(ov), gaps=int(gaps))
        if ref is not None:
            while frames and frames[0][0][1] <= at:
                (seq, t), pcm = frames.pop(0)
                ref.add(seq, t, pcm)
        eng.feed_iq(x[start:end], at=at)
        start = end
        results.extend(eng.poll())
        if progress is not None:
            progress("analyse", min(99, int(100 * end / max(1, rec.n))))
    results.extend(eng.poll())
    events = [e for r in results for e in r.get("events", [])]
    return {"results": results, "events": events, "summary": summarize(results, rec)}


def _replay_marks(rec: Recorder, chunk: int) -> list[tuple[int, float]] | None:
    """Mode A avec référence : arrivées de l'IQ [(fin, instant)…] jusqu'à la fin de la capture ; None sinon."""
    if rec.analysis_mode != "A" or rec.ref16 is None or not rec.ref_frames or not rec.iq_marks:
        return None
    out, prev = [], 0
    for n_end, t in rec.iq_marks:
        n_end = min(int(n_end), rec.n)
        if n_end > prev:
            out.append((n_end, float(t)))
            prev = n_end
    if prev < rec.n:                            # dernier bloc sans instant : celui du précédent
        out.append((rec.n, out[-1][1] if out else 0.0))
    return out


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
    out = {"duration_s": round(rec.n / FS, 3), "periods": len(results), "states": states, "masks": masks,
           "pep_max_dbfs": pep, "end": rec.end}
    refs = [r["ref"] for r in results if isinstance(r.get("ref"), dict) and r["ref"].get("state") == "ok"]
    if refs:                                    # mode A avec référence (station 0.394.0+) : médianes des périodes
        def med(key):
            v = sorted(x[key] for x in refs if isinstance(x.get(key), (int, float)))
            return None if not v else round(float(v[len(v) // 2]), 2)
        out["ref"] = {"periods_ok": len(refs), "delay_ms": med("delay_ms"), "sinad_db": med("sinad_db"),
                      "comp_db": med("comp_db"), "df_hz": med("df_hz")}
    tones = tones_summary(results)
    if tones is not None:
        out["tones"] = tones
    return out


def tones_summary(results: list[dict]) -> dict[str, Any] | None:
    """Essai deux tons ou porteuse pure (lot AN5c) : essai le plus fréquent, médianes de ses périodes."""
    tl = [r["tones"] for r in results if isinstance(r.get("tones"), dict)]
    if not tl:
        return None
    kind = max(("deux_tons", "porteuse"), key=lambda k: sum(1 for x in tl if x.get("kind") == k))
    tl = [x for x in tl if x.get("kind") == kind]

    def med(vals):
        v = sorted(x for x in vals if isinstance(x, (int, float)) and not isinstance(x, bool))
        return None if not v else round(float(v[len(v) // 2]), 1)
    out: dict[str, Any] = {"kind": kind, "periods": len(tl),
                           "f_hz": [med(x["f_hz"][i] for x in tl if len(x.get("f_hz") or []) > i)
                                    for i in range(2 if kind == "deux_tons" else 1)]}
    if kind == "deux_tons":
        out["imd"] = []
        for n in (3, 5, 7, 9):
            rows = [i for x in tl for i in x.get("imd") or [] if isinstance(i, dict) and i.get("n") == n]
            if rows:
                out["imd"].append({"n": n, "dbc_pep": med(i.get("dbc_pep") for i in rows),
                                   "below": sum(1 for i in rows if i.get("below")) * 2 > len(rows)})
    else:
        out["pn"] = []
        for k, off in enumerate((1000.0, 2000.0, 5000.0, 10000.0, 20000.0)):
            rows = [x["pn"][k] for x in tl if isinstance(x.get("pn"), list) and len(x["pn"]) > k]
            worst = [max(v for v in row[1:3] if isinstance(v, (int, float))) for row in rows
                     if any(isinstance(v, (int, float)) and not isinstance(v, bool) for v in row[1:3])]
            out["pn"].append([off, med(worst), sum(1 for row in rows if row[3] is True) * 2 > len(rows)])
    return out


def file_name(rec: Recorder, redo_t: float | None = None) -> str:
    """Nom du fichier ; une analyse REFAITE (lot AN4e) garde la date du signal et ajoute `-r` + l'heure UTC du
    nouveau traitement : l'original n'est jamais remplacé."""
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(rec.started))
    redo = "" if redo_t is None else "-r" + time.strftime("%H%M%S", time.gmtime(redo_t))
    return f"capture-{stamp}-{rec.freq_hz // 1000}kHz-{rec.mode}{redo}.orxa"


def masks_info(ids: list[str]) -> list[dict[str, Any]]:
    """Description des gabarits (type, source citée, noms dans toutes les langues), pour relire le fichier sans la station."""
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
    with_ref = rec.ref16 is not None and bool(rec.ref_frames)
    if with_ref:                                # mode A : son envoyé au poste (station 0.394.0+)
        manifest["ref"] = {"file": "ref.bin", "type": "int16le", "fs": REF_FS, "frame": REF_FRAME // REF_DOWN,
                           "frames": len(rec.ref_frames), "times": "ref.json"}
        manifest["files"] += ["ref.bin", "ref.json"]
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
        if with_ref:
            z.writestr("ref.bin", rec.ref16.tobytes())
            put("ref.json", {"fs": REF_FS, "frames": rec.ref_frames, "iq": rec.iq_marks})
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
    if rec.analysis_mode == "A" and isinstance(man.get("ref"), dict):
        _read_ref(z, rec, n)
    return rec, man


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and np.isfinite(v) and abs(v) < 1e6


def _read_ref(z: zipfile.ZipFile, rec: Recorder, n: int) -> None:
    """Référence d'un fichier relu (DONNÉE NON FIABLE) : tailles, numéros et instants vérifiés ; ValueError sinon."""
    try:
        info = json.loads(z.read("ref.json"))
        size = z.getinfo("ref.bin").file_size
    except (KeyError, ValueError) as exc:
        raise ValueError("référence") from exc
    if not isinstance(info, dict) or info.get("fs") != REF_FS:
        raise ValueError("référence")
    frames, marks = info.get("frames"), info.get("iq")
    if (not isinstance(frames, list) or not isinstance(marks, list) or not 0 < len(frames) <= REF_MAX_FRAMES
            or len(marks) > REF_MAX_MARKS or size != 2 * len(frames) * (REF_FRAME // REF_DOWN)):
        raise ValueError("référence")
    for f in frames:
        if (not isinstance(f, list) or len(f) != 2 or isinstance(f[0], bool) or not isinstance(f[0], int)
                or not 0 <= f[0] < 2 ** 32 or not _num(f[1])):
            raise ValueError("référence")
    prev = 0
    for m in marks:
        if (not isinstance(m, list) or len(m) != 2 or isinstance(m[0], bool) or not isinstance(m[0], int)
                or not prev <= m[0] <= n or not _num(m[1])):
            raise ValueError("référence")
        prev = m[0]
    rec.ref_frames = [[int(a), float(b)] for a, b in frames]
    rec.iq_marks = [[int(a), float(b)] for a, b in marks]
    rec.ref16 = np.frombuffer(z.read("ref.bin"), dtype="<i2").copy()
