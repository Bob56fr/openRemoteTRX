# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Étalonnage du SDR (diffusion avec analyse du signal, lot AN2 ; docs/analyseur-signal-cahier-des-charges.md § 17).

Calculs purs, sans matériel : les relevés viennent de sdr-core 1.1 (commande « meas MS » : par bloc de FFT, niveau de la
porteuse sur la fréquence écoutée, bruit 5 kHz au-dessus, crête du convertisseur ; repères « mark » des changements de
gain ou d'entrée ; écart de fréquence de la porteuse à la fin).

Ce que l'étalonnage établit, par NUMÉRO DE SÉRIE du SDR et par MONTAGE (bascule sur l'entrée B chargée, dérivation de
réception du poste, coupleur) :
- correction de fréquence (ppm) d'après une porteuse de fréquence connue ;
- délais commande -> effet (entrée, gain, LNA) mesurés à l'échantillon près, et la garde à respecter ;
- niveau de la porteuse et saturation pour chaque cran de gain : cran d'émission conseillé (porteuse entre -30 et
  -15 dBFS, sans saturation) ;
- isolement entre les entrées A et B (même gain) ;
- plancher de mesure (porteuse - bruit, en dB).
Rien ici ne touche au poste : l'émission de référence est faite PAR L'OPÉRATEUR, par une prise normale.
"""
from __future__ import annotations

import json
import math
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

FORMAT = 2                            # 2 (lot AN2c) : porteuse vérifiée, plancher sans émission, isolement extrapolé
MONTAGES = ("bascule_b", "derivation", "coupleur")
TARGET_DBFS = (-30.0, -15.0)          # porteuse d'émission visée : marge sous la saturation, loin du plancher
JUMP_DB = 6.0                         # un changement compte s'il déplace le niveau d'au moins 6 dB
GUARD_MARGIN = 2.0                    # garde = 2 x le plus long délai mesuré
GUARD_MIN_MS = 100
CHANGE_KINDS = ("gain", "ant")
CARRIER_MIN_DB = 10.0                 # porteuse « présente » si elle dépasse le bruit d'au moins 10 dB


class CalibError(ValueError):
    pass


@dataclass
class Capture:
    """Un relevé « meas » : blocs (index du premier échantillon, porteuse dBFS, bruit dBFS, crête dBFS)."""
    fs: float = 0.0
    blk: int = 0
    blocks: list[tuple[int, float, float, float]] = field(default_factory=list)
    marks: list[tuple[str, int]] = field(default_factory=list)
    foff_hz: float | None = None
    overload: bool = False
    gain_db: float | None = None          # gain réel du récepteur à la fin du relevé (sdr-core 1.2+)
    refused: list[str] = field(default_factory=list)

    @property
    def blk_ms(self) -> float:
        return 1000.0 * self.blk / self.fs if self.fs else 0.0


def collect(frames: list[dict]) -> Capture:
    """Trames JSON de sdr-core (meas, meas_end, event mark / refused / overload) -> Capture ; trames mal formées
    ignorées (donnée externe)."""
    cap = Capture()
    for f in frames:
        if not isinstance(f, dict):
            continue
        t = f.get("t")
        if t == "meas":
            try:
                at, blk, fs = int(f["at"]), int(f["blk"]), float(f["fs"])
                rows = list(zip(f["db"], f["ndb"], f["pk"]))
            except (KeyError, TypeError, ValueError):
                continue
            if blk <= 0 or fs <= 0:
                continue
            cap.fs, cap.blk = fs, blk
            for i, (db, ndb, pk) in enumerate(rows):
                if all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in (db, ndb, pk)):
                    cap.blocks.append((at + i * blk, float(db), float(ndb), float(pk)))
        elif t == "meas_end":
            v = f.get("foff_hz")
            cap.foff_hz = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
            cap.overload = cap.overload or bool(f.get("overload"))
            g = f.get("gain_db")
            cap.gain_db = float(g) if isinstance(g, (int, float)) and not isinstance(g, bool) and g else None
        elif t == "event" and f.get("name") == "mark" and f.get("what") in CHANGE_KINDS and isinstance(f.get("at"), int):
            cap.marks.append((f["what"], f["at"]))
        elif t == "event" and f.get("name") == "overload" and f.get("on"):
            cap.overload = True
        elif t == "event" and f.get("name") == "refused":
            cap.refused.append(str(f.get("detail") or "")[:120])
    cap.blocks.sort()
    return cap


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    v = sorted(values)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def scallop_db(foff_hz: float | None, blk: int, fs: float) -> float:
    """Perte de niveau d'une porteuse à foff_hz du centre d'une case de DFT rectangulaire de blk échantillons (dB,
    positive) : à AJOUTER au niveau mesuré. Au-delà d'une demi-case : 0 (la porteuse n'est plus dans la case)."""
    if not foff_hz or blk <= 0 or fs <= 0:
        return 0.0
    x = abs(foff_hz) * blk / fs
    if x >= 0.5:
        return 0.0
    return -20.0 * math.log10(math.sin(math.pi * x) / (math.pi * x))


def window(cap: Capture, start: int, end: int) -> dict:
    """Niveaux d'une plage d'échantillons [start, end) : médianes de la porteuse et du bruit, crête maximale."""
    rows = [b for b in cap.blocks if start <= b[0] < end]
    if not rows:
        return {"carrier_dbfs": None, "noise_dbfs": None, "peak_dbfs": None, "blocks": 0}
    corr = scallop_db(cap.foff_hz, cap.blk, cap.fs)
    car = _median([r[1] for r in rows])
    return {"carrier_dbfs": round(car + corr, 1) if car is not None else None,
            "noise_dbfs": round(_median([r[2] for r in rows]), 1),
            "peak_dbfs": round(max(r[3] for r in rows), 1), "blocks": len(rows)}


def whole(cap: Capture) -> dict:
    if not cap.blocks:
        return window(cap, 0, 0)
    return window(cap, cap.blocks[0][0], cap.blocks[-1][0] + 1)


def delays(cap: Capture) -> list[dict]:
    """Pour chaque repère : niveau avant / après et délai (ms) jusqu'au premier bloc qui franchit le milieu du saut ;
    None si le niveau ne bouge pas d'au moins JUMP_DB (rien de mesurable)."""
    if not cap.blocks or not cap.fs:
        return []
    out = []
    fs = cap.fs
    marks = sorted(cap.marks, key=lambda m: m[1])
    for i, (what, at) in enumerate(marks):
        nxt = marks[i + 1][1] if i + 1 < len(marks) else cap.blocks[-1][0] + cap.blk
        before = _median([b[1] for b in cap.blocks if at - int(0.15 * fs) <= b[0] < at])
        after = _median([b[1] for b in cap.blocks if max(at + int(0.2 * fs), nxt - int(0.15 * fs)) <= b[0] < nxt])
        row = {"what": what, "before_dbfs": before, "after_dbfs": after, "delay_ms": None}
        if before is not None and after is not None and abs(after - before) >= JUMP_DB:
            mid = (before + after) / 2
            for b in cap.blocks:
                if at <= b[0] < nxt and ((after > before and b[1] > mid) or (after < before and b[1] < mid)):
                    row["delay_ms"] = round((b[0] - at) / fs * 1000 + cap.blk_ms, 1)   # fin du bloc : majorant
                    break
        out.append(row)
    return out


def guard_ms(measured: list[float]) -> int:
    """Garde après la dernière commande d'une séquence (essai AN0 : 61 ms au plus -> 150 ms)."""
    good = [d for d in measured if isinstance(d, (int, float))]
    if not good:
        return 150
    return max(GUARD_MIN_MS, int(math.ceil(max(good) * GUARD_MARGIN / 10.0) * 10))


def ppm(foff_hz: float | None, carrier_hz: float) -> float | None:
    """Erreur de fréquence du couple SDR + poste : porteuse vue foff_hz au-dessus de la fréquence annoncée."""
    if foff_hz is None or carrier_hz <= 0:
        return None
    return round(foff_hz / carrier_hz * 1e6, 3)


def gain_step(lna: int, gr: int) -> str:
    return f"LNA {lna} / gR {gr}"


def carrier_ok(row: dict) -> bool:
    """La porteuse était-elle là pendant la mesure de ce cran (au moins CARRIER_MIN_DB au-dessus du bruit) ?"""
    c, n = row.get("carrier_dbfs"), row.get("noise_dbfs")
    return isinstance(c, (int, float)) and isinstance(n, (int, float)) and c - n >= CARRIER_MIN_DB


def choose_tx_gain(levels: list[dict]) -> dict | None:
    """Cran conseillé pendant l'émission : sans saturation, porteuse dans TARGET_DBFS (la plus forte), sinon la plus
    forte sous -15 dBFS, sinon None. `levels` : [{ant, lna, gr, carrier_dbfs, peak_dbfs, overload}]."""
    ok = [r for r in levels if not r.get("overload") and carrier_ok(r) and isinstance(r.get("carrier_dbfs"), (int, float))
          and isinstance(r.get("peak_dbfs"), (int, float)) and r["peak_dbfs"] < -1.0]
    inside = [r for r in ok if TARGET_DBFS[0] <= r["carrier_dbfs"] <= TARGET_DBFS[1]]
    pick = inside or [r for r in ok if r["carrier_dbfs"] <= TARGET_DBFS[1]]
    if not pick:
        return None
    best = max(pick, key=lambda r: r["carrier_dbfs"])
    return {k: best[k] for k in ("ant", "lna", "gr", "carrier_dbfs")}


def isolation(levels: list[dict]) -> float | None:
    """Isolement A -> B (dB) sur la porteuse, entre deux crans sans saturation où elle est présente : au même cran
    (écart direct), sinon ramené au gain réel du récepteur de chaque cran (`gain_db`, sdr-core 1.2 ; comme à l'essai AN0
    quand une entrée sature). La plus petite valeur trouvée (prudence)."""
    good = [r for r in levels if not r.get("overload") and carrier_ok(r)]
    found = []
    for a in (r for r in good if r.get("ant") == "A"):
        for b in (r for r in good if r.get("ant") == "B"):
            if (a.get("lna"), a.get("gr")) == (b.get("lna"), b.get("gr")):
                found.append(a["carrier_dbfs"] - b["carrier_dbfs"])
            elif isinstance(a.get("gain_db"), (int, float)) and isinstance(b.get("gain_db"), (int, float)):
                found.append((a["carrier_dbfs"] - a["gain_db"]) - (b["carrier_dbfs"] - b["gain_db"]))
    return round(min(found), 1) if found else None


def _row(rows: list[dict] | None, step: dict) -> dict | None:
    for r in rows or []:
        if (r.get("ant"), r.get("lna"), r.get("gr")) == (step["ant"], step["lna"], step["gr"]):
            return r
    return None


def floor_db(quiet: list[dict] | None, choice: dict | None) -> float | None:
    """Plancher de mesure du SDR au cran conseillé : porteuse (pendant l'émission) - bruit du SDR SANS émission (épreuve
    « noise »), en dB dans une case de la DFT. None sans l'épreuve « noise » (pendant l'émission, la case voisine voit le
    bruit de l'émetteur, pas la limite du SDR : lot AN2c)."""
    if not choice:
        return None
    q = _row(quiet, choice)
    if q is None or not isinstance(q.get("noise_dbfs"), (int, float)):
        return None
    return round(choice["carrier_dbfs"] - q["noise_dbfs"], 1)


def tx_noise_dbc(levels: list[dict], choice: dict | None) -> float | None:
    """Bruit de l'émetteur 5 kHz à côté de la porteuse (dBc), au cran conseillé, mesuré pendant l'émission."""
    if not choice:
        return None
    r = _row(levels, choice)
    if r is None or not isinstance(r.get("noise_dbfs"), (int, float)):
        return None
    return round(r["noise_dbfs"] - r["carrier_dbfs"], 1)


def summarize(serial: str, montage: str, carrier_hz: int, power_w: float | None, levels: list[dict],
              delay_rows: list[dict], foff_hz: float | None, now: float | None = None,
              quiet: list[dict] | None = None) -> dict:
    """Fiche d'étalonnage d'un montage (gardée par numéro de série et montage)."""
    if montage not in MONTAGES:
        raise CalibError(f"montage : un de {', '.join(MONTAGES)}")
    choice = choose_tx_gain(levels)
    by_kind: dict[str, list[float]] = {}
    for r in delay_rows:
        if isinstance(r.get("delay_ms"), (int, float)):
            by_kind.setdefault(r["what"], []).append(r["delay_ms"])
    return {"format": FORMAT, "serial": serial, "montage": montage, "date": int(now if now is not None else time.time()),
            "carrier_hz": int(carrier_hz), "power_w": power_w, "ppm": ppm(foff_hz, carrier_hz),
            "delays_ms": {k: max(v) for k, v in by_kind.items()},
            "guard_ms": guard_ms([d for v in by_kind.values() for d in v]),
            "levels": levels, "quiet": quiet or [], "tx_gain": choice, "isolation_db": isolation(levels),
            "floor_db": floor_db(quiet, choice), "tx_noise_dbc": tx_noise_dbc(levels, choice),
            "missing": sum(1 for r in levels if not carrier_ok(r))}


_SAFE = re.compile(r"[^A-Za-z0-9_-]")


def calib_path(folder: Path, serial: str, montage: str) -> Path:
    if montage not in MONTAGES:
        raise CalibError(f"montage : un de {', '.join(MONTAGES)}")
    return Path(folder) / "etalonnage" / f"{_SAFE.sub('_', serial)[:40]}-{montage}.json"


def save(folder: Path, sheet: dict) -> Path:
    path = calib_path(folder, sheet["serial"], sheet["montage"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(sheet, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
    return path


def load(folder: Path, serial: str, montage: str) -> dict | None:
    """Fiche du montage pour CE SDR, None si absente, illisible ou d'un autre SDR (étalonnage périmé)."""
    try:
        sheet = json.loads(calib_path(folder, serial, montage).read_text(encoding="utf-8"))
    except (OSError, ValueError, CalibError):
        return None
    if not isinstance(sheet, dict) or sheet.get("format") != FORMAT or sheet.get("serial") != serial \
            or sheet.get("montage") != montage:
        return None
    return sheet


TX_LNA = (0, 8)                       # bornes d'un cran d'émission lu dans une fiche (mêmes que les réglages du SDR)
TX_GR = (20, 59)


def tx_sheet(folder: Path, serial: str, montage, has_b: bool = True) -> dict | None:
    """Mode A (lot AN5a) : fiche du montage pour CE SDR si elle donne un cran d'émission utilisable (entrée, LNA, gR
    dans leurs bornes ; entrée B seulement si le SDR en a une) ; None sinon (mode A refusé : « non étalonné »)."""
    if montage not in MONTAGES:
        return None
    sheet = load(folder, serial, montage)
    g = sheet.get("tx_gain") if isinstance(sheet, dict) else None
    if not isinstance(g, dict):
        return None
    lna, gr, ant = g.get("lna"), g.get("gr"), g.get("ant")
    if (isinstance(lna, bool) or not isinstance(lna, int) or not TX_LNA[0] <= lna <= TX_LNA[1]
            or isinstance(gr, bool) or not isinstance(gr, int) or not TX_GR[0] <= gr <= TX_GR[1]
            or ant not in ("A", "B") or (ant == "B" and not has_b)):
        return None
    return sheet
