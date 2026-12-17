# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Son -> images SSTV, au fil de l'eau (docs/sstv-cahier-des-charges.md § 5.1).

1. Fréquence instantanée : le son (12 kHz) est ramené autour de 1 700 Hz, filtré (900 Hz de part et d'autre) puis
   démodulé par l'écart de phase d'un échantillon au suivant. Le résultat (« piste ») est en Hz, échantillon par
   échantillon.
2. En-tête VIS : sur la piste lissée (moyenne centrée de 5 ms), recherche d'un front 1 900 -> 1 200 Hz précédé du
   palier de 300 ms et suivi du bit de départ de 30 ms ; les 7 bits (1 100 Hz = 1, 1 300 Hz = 0) et la parité paire
   donnent le code, la table des modes le mode. L'image commence à la fin du bit d'arrêt.
3. Lignes : pour chaque motif, la synchronisation est cherchée près de sa place prévue (filtre adapté sur « fréquence
   proche de 1 200 Hz ») ; la droite des moindres carrés « début du motif = a + b × numéro » sur les synchronisations
   trouvées (valeurs aberrantes écartées) suit l'horloge de l'émetteur : c'est la correction de PENTE. Chaque motif
   est rendu dès que son son est arrivé (aperçu qui se remplit) ; à la fin, toute l'image est rendue de nouveau avec la
   droite finale.
4. Fin : image COMPLÈTE (toutes les lignes), INCOMPLÈTE (plus aucune synchronisation pendant `LOST_UNITS` motifs,
   nouvel en-tête VIS, ou `abort()` demandé par le service pour un trou ou une émission).
Aucun état global ; une instance par canal. Réception seule.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .color import yuv_to_rgb
from .modes import BLACK_HZ, BY_VIS, SYNC_HZ, VIS_BIT_MS, WHITE_HZ, Mode

RATE = 12000
CENTER_HZ = 1700.0
LP_HZ = 900.0
LP_TAPS = 49
SMOOTH_MS = 5.0
EDGE_HZ = 1550.0             # front de l'en-tête : sous ce seuil, on est dans la partie à 1 200 Hz
TOL_HZ = 90.0                # écart permis pour reconnaître une fréquence de l'en-tête
LOST_UNITS = 20              # motifs de suite sans synchronisation : signal perdu, image close
SYNC_SEARCH_MS = 8.0         # demi-largeur de la recherche d'une synchronisation autour de sa place prévue
SYNC_MIN_SCORE = 0.6
RELOCK_AFTER = 2             # motifs sans synchronisation : recherche élargie (saut du son, pause de l'émetteur)
RELOCK_SCORE = 0.8           # exigence plus forte sur la recherche élargie (moins de fausses synchronisations)
FIT_MIN = 6                  # synchronisations trouvées avant de corriger aussi la cadence (pente)
MAX_SKEW = 0.02              # écart de cadence accepté (2 %)
IDLE_KEEP_S = 2.0            # piste gardée sans image en cours (en-tête VIS en recherche)


@dataclass
class Start:
    mode: Mode
    sample: int              # échantillon (compté depuis le début du flux) où l'image commence


@dataclass
class Rows:
    first: int               # numéro de la première ligne
    rgb: np.ndarray          # lignes rendues (aperçu ; l'image finale est rendue de nouveau à la fin)


@dataclass
class End:
    mode: Mode
    image: np.ndarray        # hauteur × largeur × 3 (lignes non reçues en noir)
    lines: int               # lignes reçues
    status: str              # "complete" ou "incomplete"
    reason: str              # "", "signal_perdu", "nouvelle_image", ou le motif donné à abort()
    start_sample: int

    @property
    def fraction(self) -> float:
        return self.lines / self.mode.height


def _lowpass(rate: int) -> np.ndarray:
    k = np.arange(LP_TAPS) - (LP_TAPS - 1) / 2
    fc = LP_HZ / rate
    h = 2 * fc * np.sinc(2 * fc * k) * np.hamming(LP_TAPS)
    return h / h.sum()


class Decoder:
    def __init__(self, rate: int = RATE):
        self.rate = rate
        self._taps = _lowpass(rate)
        self._hist = np.zeros(LP_TAPS - 1, dtype=np.complex128)
        self._phase = 0.0
        self._prev = 1 + 0j
        self._delay = (LP_TAPS - 1) // 2 + 0.5         # retard (échantillons) entre le son et la piste
        self._buf = np.zeros(1 << 16, dtype=np.float32)   # piste, dans un tampon qui double au besoin
        self._len = 0
        self._base = 0                                  # numéro (dans le flux) de la piste[0]
        self._scan = 0                                  # prochain numéro où chercher un en-tête VIS
        self._n = 0                                     # échantillons reçus
        self.image: _Image | None = None

    # ------------------------------------------------------------------ entrée

    def feed(self, x: np.ndarray) -> list:
        """Son flottant -> événements (Start, Rows, End), dans l'ordre."""
        if len(x) == 0:
            return []
        self._append(self._demod(np.asarray(x, dtype=np.float64)))
        events: list = []
        vis = self._find_vis()
        if vis is not None:
            mode, start = vis
            if self.image is not None:
                events.append(self.image.finish("incomplete", "nouvelle_image"))
            self.image = _Image(self, mode, start)
            events.append(Start(mode, int(round(start - self._delay))))
            self._scan = int(start)
        if self.image is not None:
            events += self.image.advance()
            if self.image.done is not None:
                events.append(self.image.done)
                self.image = None
        self._trim()
        return events

    def abort(self, reason: str) -> End | None:
        """Le service ferme l'image en cours (trou du flux, émission du poste) : incomplète, avec ce motif."""
        if self.image is None:
            return None
        end = self.image.finish("incomplete", reason)
        self.image = None
        return end

    def reset(self) -> None:
        """Trou dans le flux : la piste repart de zéro (l'image en cours doit avoir été close par abort())."""
        self.__init__(self.rate)

    # ------------------------------------------------------------------ démodulation

    def _demod(self, x: np.ndarray) -> np.ndarray:
        n = np.arange(len(x))
        osc = np.exp(-1j * (self._phase + 2 * np.pi * CENTER_HZ * n / self.rate))
        self._phase = (self._phase + 2 * np.pi * CENTER_HZ * len(x) / self.rate) % (2 * np.pi)
        z = np.concatenate((self._hist, x * osc))
        y = np.convolve(z, self._taps, mode="valid")
        self._hist = z[len(z) - (LP_TAPS - 1):]
        prev = np.concatenate(([self._prev], y[:-1]))
        self._prev = y[-1]
        dphi = np.angle(y * np.conj(prev))
        self._n += len(x)
        return (CENTER_HZ + dphi * self.rate / (2 * np.pi)).astype(np.float32)

    @property
    def _track(self) -> np.ndarray:
        return self._buf[:self._len]

    def _append(self, f: np.ndarray) -> None:
        need = self._len + len(f)
        if need > len(self._buf):
            buf = np.zeros(max(need, 2 * len(self._buf)), dtype=np.float32)
            buf[:self._len] = self._buf[:self._len]
            self._buf = buf
        self._buf[self._len:need] = f
        self._len = need

    def _trim(self) -> None:
        if self.image is not None:
            return
        keep = int(IDLE_KEEP_S * self.rate)
        cut = self._len - keep
        if cut > keep:                                  # pas à chaque trame : seulement quand ça vaut la peine
            self._buf[:keep] = self._buf[cut:self._len]
            self._len = keep
            self._base += cut

    @property
    def end(self) -> int:
        """Numéro (dans la piste, échelle du flux) du premier échantillon pas encore reçu."""
        return self._base + len(self._track)

    def track(self, a: float, b: float) -> np.ndarray:
        ia, ib = int(np.floor(a)) - self._base, int(np.ceil(b)) - self._base
        return self._track[max(ia, 0):max(ib, 0)]

    # ------------------------------------------------------------------ en-tête VIS

    def _smooth(self, a: int, b: int) -> tuple[np.ndarray, int]:
        h = int(SMOOTH_MS * self.rate / 1000 / 2)
        seg = self.track(a - h, b + h).astype(np.float64)
        if len(seg) < 2 * h + 1:
            return np.zeros(0), a
        c = np.concatenate(([0.0], np.cumsum(seg)))
        sm = (c[2 * h + 1:] - c[:-2 * h - 1]) / (2 * h + 1)
        return sm, max(a - h, self._base) + h

    def _find_vis(self):
        ms = self.rate / 1000
        need_after = int(round((30 + 8 * VIS_BIT_MS + 30) * ms)) + 4
        lead = int(round(300 * ms))
        a = max(self._scan, self._base + lead + 10)
        b = self.end - need_after
        if b <= a:
            return None
        sm, off = self._smooth(a - lead - 10, self.end)
        if len(sm) == 0:
            return None
        lo, hi = a - off, b - off
        if hi <= lo + 1:
            return None
        seg = sm[lo - 1:hi]
        edges = np.nonzero((seg[:-1] >= EDGE_HZ) & (seg[1:] < EDGE_HZ))[0] + lo
        for e in edges:
            found = self._check_vis(sm, e, ms)
            if found is not None:
                mode, stop_end = found
                return mode, stop_end + off
        self._scan = b
        return None

    def _check_vis(self, sm: np.ndarray, e: int, ms: float):
        def mean(t0, t1):
            i0, i1 = int(round(e + t0 * ms)), int(round(e + t1 * ms))
            if i0 < 0 or i1 > len(sm) or i1 <= i0:
                return None
            return float(sm[i0:i1].mean())
        leader = mean(-280, -20)
        if leader is None or abs(leader - 1900) > TOL_HZ:
            return None
        start = mean(5, 25)
        if start is None or abs(start - SYNC_HZ) > TOL_HZ:
            return None
        bits = []
        for k in range(8):
            v = mean(30 + k * VIS_BIT_MS + 8, 30 + (k + 1) * VIS_BIT_MS - 8)
            if v is None or not 1100 - TOL_HZ < v < 1300 + TOL_HZ:
                return None
            bits.append(1 if v < 1200 else 0)
        stop = mean(270 + 5, 270 + 25)
        if stop is None or abs(stop - SYNC_HZ) > TOL_HZ:
            return None
        if sum(bits[:7]) % 2 != bits[7]:
            return None
        code = sum(bit << i for i, bit in enumerate(bits[:7]))
        mode = BY_VIS.get(code)
        if mode is None:
            return None
        return mode, e + 300 * ms


class _Image:
    """Image en cours : cadence suivie, motifs rendus, fin."""

    def __init__(self, dec: Decoder, mode: Mode, start: float):
        self.dec, self.mode, self.start = dec, mode, start
        ms = dec.rate / 1000
        self.ms = ms
        self.a = start + mode.prefix_ms * ms              # début du premier motif
        self.nominal = mode.unit_ms * ms
        self.b = self.nominal
        self.sync_len = int(round(mode.sync_ms * ms))
        self.syncs: list[tuple[int, float]] = []          # (numéro du motif, début du motif d'après sa synchro)
        self.k = 0                                        # prochain motif à traiter
        self.last_sync = -1
        self.missing = 0
        self.rgb = np.zeros((mode.height, mode.width, 3), dtype=np.uint8)
        self.done: End | None = None
        self.layout = []                                  # (début_ms, durée_ms, canal) des balayages du motif
        t = 0.0
        for kind, dur, what in mode.unit:
            if kind == "scan":
                self.layout.append((t, dur, what))
            t += dur

    # ------------------------------------------------------------------ cadence

    def unit_start(self, k: int) -> float:
        return self.a + self.b * k

    def _refit(self) -> None:
        if not self.syncs:
            return
        ks = np.array([k for k, _ in self.syncs], dtype=np.float64)
        ts = np.array([t for _, t in self.syncs], dtype=np.float64)
        if len(ks) < FIT_MIN:
            self.a = float(np.median(ts - ks * self.b))    # cadence gardée (pente déjà estimée ou nominale)
            return
        for _ in range(2):
            b, a = np.polyfit(ks, ts, 1)
            resid = np.abs(ts - (a + b * ks))
            keep = resid < max(2.0 * self.ms, 3 * np.median(resid) + 1e-9)
            if keep.sum() < FIT_MIN or keep.all():
                break
            ks, ts = ks[keep], ts[keep]
        b, a = np.polyfit(ks, ts, 1)
        if abs(b / self.nominal - 1) <= MAX_SKEW:
            self.a, self.b = float(a), float(b)

    def _find_sync(self, k: int, offset_ms: float, wide: bool = False) -> float | None:
        dec = self.dec
        w = int((0.45 * self.mode.unit_ms if wide else SYNC_SEARCH_MS) * self.ms)
        c = self.unit_start(k) + offset_ms * self.ms
        seg = dec.track(c - w, c + w + self.sync_len)
        if len(seg) < 2 * w + self.sync_len:
            return None
        q = np.clip((1450.0 - seg) / 200.0, 0.0, 1.0)
        cs = np.concatenate(([0.0], np.cumsum(q)))
        score = (cs[self.sync_len:] - cs[:-self.sync_len]) / self.sync_len
        j = int(np.argmax(score))
        if score[j] < (RELOCK_SCORE if wide else SYNC_MIN_SCORE):
            return None
        return (int(np.floor(c - w)) + j) - offset_ms * self.ms      # début du motif d'après cette synchro

    # ------------------------------------------------------------------ rendu

    def _values(self, s: float, dur_ms: float, width: int) -> np.ndarray:
        dec = self.dec
        n = dur_ms * self.ms
        seg = dec.track(s, s + n + 2).astype(np.float64)
        first = int(np.floor(s))
        c = np.concatenate(([0.0], np.cumsum(seg)))
        edges = s - first + np.arange(width + 1) * (n / width)
        ce = np.interp(edges, np.arange(len(c)), c)
        f = np.diff(ce) / np.maximum(np.diff(edges), 1e-9)
        return np.clip((f - BLACK_HZ) * 255.0 / (WHITE_HZ - BLACK_HZ), 0, 255)

    def _render(self, k: int) -> np.ndarray:
        mode = self.mode
        s0 = self.unit_start(k)
        ch = {what: self._values(s0 + t * self.ms, dur, mode.width) for t, dur, what in self.layout}
        if "R" in ch:
            rows = np.stack([ch["R"], ch["G"], ch["B"]], axis=-1).round().astype(np.uint8)[None]
        elif mode.lines_per_unit == 1:
            rows = yuv_to_rgb(ch["Y"], ch["U"], ch["V"])[None]
        else:
            rows = np.stack([yuv_to_rgb(ch["Y0"], ch["U"], ch["V"]), yuv_to_rgb(ch["Y1"], ch["U"], ch["V"])])
        return rows

    def advance(self) -> list:
        events = []
        mode = self.mode
        while self.k < mode.units:
            k = self.k
            need = self.unit_start(k + 1) + (SYNC_SEARCH_MS + mode.sync_ms) * self.ms + 2
            if self.dec.end < need:
                break
            found = [self._find_sync(k, off) for off in mode.syncs]
            hits = [t for t in found if t is not None]
            if not hits and self.missing >= RELOCK_AFTER:
                wide = self._find_sync(k, mode.syncs[0], wide=True)
                if wide is not None:                     # saut du son : la cadence repart de cette synchro
                    self.a += wide - self.unit_start(k)
                    self.syncs = []
                    hits = [wide]
            if hits:
                self.syncs.append((k, float(np.median(hits))))
                self.last_sync, self.missing = k, 0
                self._refit()
            else:
                self.missing += 1
                if self.missing >= LOST_UNITS:
                    self.done = self.finish("incomplete", "signal_perdu", units=self.last_sync + 1)
                    return events
            rows = self._render(k)
            first = k * mode.lines_per_unit
            self.rgb[first:first + len(rows)] = rows
            events.append(Rows(first, rows))
            self.k += 1
        if self.k >= mode.units and self.done is None:
            self.done = self.finish("complete", "")
        return events

    def finish(self, status: str, reason: str, units: int | None = None) -> End:
        units = self.k if units is None else max(units, 0)
        self._refit()
        rgb = np.zeros_like(self.rgb)
        for k in range(units):                       # rendu final avec la cadence finale (pente corrigée)
            rows = self._render(k)
            first = k * self.mode.lines_per_unit
            rgb[first:first + len(rows)] = rows
        lines = units * self.mode.lines_per_unit
        if status == "complete" and lines < self.mode.height:
            status = "incomplete"
        return End(self.mode, rgb, lines, status, reason, int(round(self.start - self.dec._delay)))
