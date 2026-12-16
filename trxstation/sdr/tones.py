# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Essai deux tons et porteuse pure (cahier de l'analyse du signal § 10.3, § 40 ; lot AN5c). Calculs purs.

Reconnaît, sur une période d'IQ (48 kHz, centrée comme pour analyse.py), un ESSAI DEUX TONS (BLU : deux raies de
niveaux voisins qui portent presque toute la puissance du canal) ou une PORTEUSE PURE (une seule raie), puis mesure :
- deux tons : produits d'intermodulation d'ordre 3, 5, 7 et 9 (pire des deux côtés), par rapport à UN ton et en dBc
  de la PEP (un ton − 6,02 dB : la PEP de deux tons égaux vaut quatre fois la puissance d'un ton) ;
- porteuse : bruit de part et d'autre en dBc/Hz à 1, 2, 5, 10 et 20 kHz (jupes de l'émetteur, bruit de phase, limité
  par la dynamique du SDR : la valeur proche du plancher est marquée).

Fenêtre de Blackman-Harris à 4 termes (lobes secondaires à −92 dB) sur la période entière (12 000 échantillons,
4 Hz par case) ; spectre moyenné tant que l'essai ne change pas. Seuils de reconnaissance : choix de la station.
"""
from __future__ import annotations

import numpy as np

FS = 48000
SPAN_HZ = 21600.0
LOBE = 4                          # demi-largeur du lobe principal de Blackman-Harris, en cases
EXCLUDE = 8                       # cases écartées autour d'une raie avant de chercher la suivante
ONE_SHARE = 0.95                  # porteuse : la raie porte au moins 95 % de la puissance du canal…
ONE_SECOND_MAX = 0.02             # … et la deuxième raie est à plus de 17 dB sous elle
TWO_SHARE = 0.90                  # deux tons : les deux raies portent au moins 90 % de la puissance du canal…
TWO_DIFF_DB = 3.0                 # … avec moins de 3 dB d'écart…
TWO_SPACING_HZ = (100.0, 3000.0)  # … et un espacement de 100 à 3 000 Hz
SAME_HZ = 20.0                    # un ton qui bouge de plus de 20 Hz = autre essai (moyenne remise à zéro)
AVG_NEW = 0.3                     # poids de la nouvelle période dans la moyenne
ORDERS = (3, 5, 7, 9)
PN_OFFSETS_HZ = (1000.0, 2000.0, 5000.0, 10000.0, 20000.0)
AT_FLOOR_DB = 3.0                 # mesure à moins de 3 dB du plancher : limite de la mesure, pas de l'émetteur
PEP_TWO_DB = 6.02


def _db(p: float) -> float:
    return float(10.0 * np.log10(max(p, 1e-30)))


def _r(v: float | None, step: float = 0.1) -> float | None:
    if v is None or not np.isfinite(v):
        return None
    return round(round(v / step) * step, 3)


class ToneMeter:
    """`measure(x, mode, lo, hi)` -> dict (essai reconnu) ou None (ni deux tons ni porteuse)."""

    def __init__(self) -> None:
        self.n = 0
        self.avg: np.ndarray | None = None
        self.periods = 0
        self.last: tuple[str, tuple[float, ...]] | None = None

    def _setup(self, n: int) -> None:
        k = np.arange(n)
        a = (0.35875, 0.48829, 0.14128, 0.01168)
        w = (a[0] - a[1] * np.cos(2 * np.pi * k / (n - 1)) + a[2] * np.cos(4 * np.pi * k / (n - 1))
             - a[3] * np.cos(6 * np.pi * k / (n - 1)))
        self.n, self.win = n, w
        self.cg2 = float(np.sum(w)) ** 2
        self.enbw = float(n * np.sum(w ** 2) / np.sum(w) ** 2)        # en cases (≈ 2,0)
        self.df = FS / n
        self.freqs = np.fft.fftshift(np.fft.fftfreq(n, 1.0 / FS))
        self.used = np.abs(self.freqs) <= SPAN_HZ
        self.avg, self.periods, self.last = None, 0, None

    def _k(self, f: float) -> int:
        return int(np.argmin(np.abs(self.freqs - f)))

    def _line(self, p: np.ndarray, k: int) -> float:
        """Puissance d'une raie centrée sur la case k (lobe principal sommé, ramené à la largeur de bruit)."""
        return float(np.sum(p[max(0, k - LOBE):k + LOBE + 1]) / self.enbw)

    def _freq(self, p: np.ndarray, k: int) -> float:
        if 0 < k < len(p) - 1:
            a, b, c = (_db(p[k - 1]), _db(p[k]), _db(p[k + 1]))
            den = a - 2 * b + c
            return float(self.freqs[k] + (0.5 * (a - c) / den if den != 0 else 0.0) * self.df)
        return float(self.freqs[k])

    def _detect(self, p: np.ndarray, mode: str, lo: float, hi: float) -> tuple[str, list[int]] | None:
        sel = (self.freqs >= lo) & (self.freqs <= hi)
        chan = float(np.sum(p[sel]) / self.enbw)
        if chan <= 0:
            return None
        q = np.where(sel, p, 0.0)
        k1 = int(np.argmax(q))
        p1 = self._line(p, k1)
        q[max(0, k1 - EXCLUDE):k1 + EXCLUDE + 1] = 0.0
        k2 = int(np.argmax(q))
        p2 = self._line(p, k2) if q[k2] > 0 else 0.0
        if p1 >= ONE_SHARE * chan and p2 < ONE_SECOND_MAX * p1:
            return "porteuse", [k1]
        if mode in ("USB", "LSB") and p2 > 0 and abs(_db(p1) - _db(p2)) <= TWO_DIFF_DB \
                and p1 + p2 >= TWO_SHARE * chan \
                and TWO_SPACING_HZ[0] <= abs(self.freqs[k2] - self.freqs[k1]) <= TWO_SPACING_HZ[1]:
            return "deux_tons", sorted([k1, k2])
        return None

    def measure(self, x: np.ndarray, mode: str, lo: float, hi: float) -> dict | None:
        x = np.asarray(x, dtype=np.complex128)
        if len(x) != self.n:
            self._setup(len(x))
        p = np.abs(np.fft.fftshift(np.fft.fft(x * self.win))) ** 2 / self.cg2
        found = self._detect(p, mode, lo, hi)
        if found is None:
            self.avg, self.periods, self.last = None, 0, None
            return None
        kind, ks = found
        fs_now = tuple(self._freq(p, k) for k in ks)
        if self.last is None or self.last[0] != kind or any(abs(a - b) > SAME_HZ for a, b in zip(self.last[1], fs_now)):
            self.avg, self.periods = p, 0
        else:
            self.avg = (1 - AVG_NEW) * self.avg + AVG_NEW * p
        self.last = (kind, fs_now)
        self.periods += 1
        pa = self.avg
        # plancher : 20e centile du spectre lissé sur 64 cases (256 Hz) ; lissé, il ne sous-estime plus le bruit
        floor_bin = float(np.percentile(np.convolve(pa[self.used], np.ones(64) / 64, mode="valid"), 20))
        sel = (self.freqs >= lo) & (self.freqs <= hi)
        chan = float(np.sum(pa[sel]) / self.enbw)
        # case de chaque raie retrouvée dans la moyenne (± 2 cases)
        ks = [max(k - 2, 0) + int(np.argmax(pa[max(k - 2, 0):k + 3])) for k in ks]
        powers = [self._line(pa, k) for k in ks]
        freqs = [self._freq(pa, k) for k in ks]
        out: dict = {"kind": kind, "f_hz": [_r(f, 0.1) for f in freqs], "dbfs": [_r(_db(v)) for v in powers],
                     "share_pct": _r(100.0 * sum(powers) / chan if chan > 0 else None, 0.1),
                     "periods": self.periods}
        if kind == "deux_tons":
            out.update(self._imd(pa, freqs, powers, floor_bin))
        else:
            out.update(self._noise(pa, freqs[0], powers[0], floor_bin))
        return out

    def _imd(self, pa: np.ndarray, freqs: list[float], powers: list[float], floor_bin: float) -> dict:
        fa, fb = freqs
        delta = fb - fa
        ref = (powers[0] + powers[1]) / 2.0
        floor_line = (2 * LOBE + 1) * floor_bin / self.enbw              # bruit dans la largeur d'une raie
        floor_db = _db(floor_line) - _db(ref)
        imd: list = []
        for n in ORDERS:
            m = (n - 1) // 2
            sides = []
            for f in (fa - m * delta, fb + m * delta):
                if abs(f) > SPAN_HZ - LOBE * self.df:
                    sides.append(None)
                    continue
                k = self._k(f)
                k = max(k - 2, 0) + int(np.argmax(pa[max(k - 2, 0):k + 3]))
                sides.append(_db(self._line(pa, k)) - _db(ref))
            vals = [v for v in sides if v is not None]
            if not vals:
                continue
            worst = max(vals)
            below = worst < floor_db + AT_FLOOR_DB
            imd.append({"n": n, "lo": _r(sides[0]), "hi": _r(sides[1]), "db_tone": _r(worst),
                           "dbc_pep": _r(worst - PEP_TWO_DB), "below": bool(below)})
        return {"diff_db": _r(abs(_db(powers[0]) - _db(powers[1]))), "spacing_hz": _r(delta, 0.1),
                "imd": imd, "floor_db_tone": _r(floor_db)}

    def _noise(self, pa: np.ndarray, fc: float, pc: float, floor_bin: float) -> dict:
        enbw_hz = self.enbw * self.df
        floor_dbc = _db(floor_bin / enbw_hz) - _db(pc)
        pn = []
        for off in PN_OFFSETS_HZ:
            row: list = [off]
            for s in (-1.0, 1.0):
                f = fc + s * off
                half = max(50.0, 0.1 * off)
                band = self.used & (np.abs(self.freqs - f) <= half)
                if not np.any(band) or abs(f) + half > SPAN_HZ:
                    row.append(None)
                    continue
                row.append(_r(_db(float(np.mean(pa[band])) / enbw_hz) - _db(pc)))
            vals = [v for v in row[1:] if v is not None]
            row.append(bool(vals) and max(vals) < floor_dbc + AT_FLOOR_DB)
            pn.append(row)
        return {"pn": pn, "floor_dbc_hz": _r(floor_dbc)}
