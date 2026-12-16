# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Analyse du signal au fil de l'eau (sous-mode X), moteur numpy (cahier de l'analyse du signal § 10, § 11, § 12 ;
lot AN3a). Calculs purs : aucun accès au matériel ni au réseau, jamais d'écriture au poste.

Entrée : l'IQ du canal décimé à 48 kHz par sdr-core 1.3 (trames de type 4, frames.Iq), centré sur la fréquence écoutée
(BLU : porteuse supprimée ; CW : fréquence écoutée moins 700 Hz, la porteuse est à +700 Hz), et l'état du SDR
(saturation, trous). Toutes les PERIOD_S secondes, un résultat (dict, JSON) : spectre RF moyen et crête maintenue en
dBc, lignes de waterfall, enveloppe, indicateurs de modulation, largeur occupée, canaux adjacents, comparaison aux
gabarits RF (masks.py), spectre audio du son démodulé ICI depuis l'IQ (non filtré par le passe-bande de l'écoute),
gabarit audio, ronflette, contrôle de validité et événements.

Seuils marqués « station » : choix de la station, pas des textes de référence (la page le dit).
"""
from __future__ import annotations

import logging
import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from . import masks as masksmod
from .tones import ToneMeter

log = logging.getLogger("trx.sdr.analyse")

FS = 48000
NFFT = 4096                    # 11,7 Hz par case
HOP = NFFT // 2
PERIOD_S = 0.25                # un résultat 4 fois par seconde (§ 12)
SPAN_HZ = 21600.0              # ±21,6 kHz exploités (bord du rééchantillonneur de sdr-core écarté)
ENBW = 1.5                     # largeur équivalente de bruit de la fenêtre de Hann, en cases
SPEC_POINTS = 512              # points du spectre envoyé (max par groupe)
WF_POINTS = 512                # cases d'une ligne de waterfall (84 Hz ; 256 avant l'étape 522)
ENV_POINTS = 25                # enveloppe : un point par 10 ms
CW_TONE_HZ = 700.0
# validité (§ 11) : seuils « station »
SNR_MIN_DB = 20.0              # sous ce rapport signal / bruit : « non significatif »
SIGNAL_MIN_DB = 6.0            # canal à moins de 6 dB au-dessus du bruit : « pas de signal », rien n'est calculé
HYST_DB = 3.0                  # hystérésis des deux seuils (le fading ne fait pas battre l'état)
OCCUPIED_PCT = 250.0           # largeur occupée cherchée dans ±250 % de B autour du centre (domaine hors bande)
OVERLOAD_STOP_S = 3.0          # saturation continue plus longue : analyse interrompue
GAPS_STOP = 5                  # périodes avec trous en 10 s : analyse interrompue
GAPS_WINDOW_S = 10.0
MEASURABLE_DB = 3.0            # limite de gabarit à moins de 3 dB du bruit : « non mesurable »
AM_ZERO = 0.05                 # AM : enveloppe sous 5 % de la porteuse = passage à zéro (« station »)
FLAT_TOP = 0.98                # écrêtage : part du temps où l'enveloppe est à plus de 98 % de son maximum
# oscilloscope de l'enveloppe (étape 528, cahier § 35) : trace linéaire autour de la crête de chaque période
SCOPE_MS = 50.0                # durée de la trace
SCOPE_POINTS = 400             # points (max et min de l'enveloppe par point : 0,125 ms à 48 kHz)
# plus long plateau de l'enveloppe : enveloppe lissée (1 ms) à plus de 95 % de son maximum ; montré seulement (en BLU,
# les filtres de l'émetteur et du récepteur arrondissent les plateaux : ce n'est PAS un détecteur, étape 529)
PLATEAU_LEVEL = 0.95
PLATEAU_SMOOTH_MS = 1.0
PLATEAU_MS = 3.0
# BLU (étape 529, cahier § 36) : plafond des crêtes = écart-type (dB) des CEIL_TOP plus hautes crêtes locales de la
# dernière seconde ; petit écart = crêtes toutes au même niveau = limiteur (ALC, processeur de parole) qui travaille
CEIL_WINDOW_PERIODS = 4
CEIL_TOP = 10
CEIL_ON_DB = 0.5               # événement « limitation » (information) sous 0,5 dB…
CEIL_OFF_DB = 0.8              # … fini au-dessus de 0,8 dB
CEIL_CREST_DB = 5.0            # … sur un signal MODULÉ seulement (un ton, deux tons, une porteuse ont un plafond naturel)
# BLU : saturation de l'amplificateur = remontée spectrale hors canal (des deux côtés) qui CROÎT plus vite que le
# niveau ; trames de 10 ms sur 3 s : (hors canal − canal) des trames les plus fortes moins celui des trames moyennes ;
# un audio large, une fuite de porteuse ou de bande opposée, une station voisine restent proportionnels ou non corrélés
SAT_FRAME = 480
SAT_WINDOW_FRAMES = 300
SAT_MIN_FRAMES = 100
SAT_ON_DB = 6.0                # événement « saturation » (alerte) à partir de 6 dB…
SAT_OFF_DB = 3.0               # … fini sous 3 dB ; seuils « station », à régler sur l'essai réel
AUDIO_MAX_HZ = 5000.0
HUM_HZ = (50.0, 100.0, 150.0)
HUM_EMERGE_DB = 10.0           # ronflette : raie qui dépasse ses voisines de 10 dB…
HUM_WITHIN_DB = 40.0           # … et à moins de 40 dB du maximum de la voix
ZONE_ABOVE_DB = 6.0            # zone de l'émission : énergie moyenne (lissée) à plus de 6 dB au-dessus du bruit…
ZONE_GAP_HZ = 300.0            # … jusqu'au premier creux de bruit de 300 Hz : au-delà, énergie séparée = voisin probable
ZONE_SMOOTH_BINS = 9           # lissage en fréquence de la recherche de zone (~105 Hz)
FOLLOW_PERIODS = 20            # énergie séparée : corrélée au niveau du canal sur 5 s (20 périodes)…
FOLLOW_MIN = 8                 # … dès 8 périodes d'historique…
FOLLOW_CORR = 0.8              # … corrélation des niveaux en dB d'au moins 0,8…
FOLLOW_STD_DB = 2.0            # … et niveau du canal qui varie (écart type ≥ 2 dB) : raie de l'émetteur, pas un voisin
HOLD_PERIODS = 40              # crête maintenue : 10 s glissantes (un craquement ne reste pas affiché pour toujours)
FINE_HALF_HZ = 5000.0          # spectre fin : centre de l'émission ± 5 kHz (zoom de la page)
FINE_POOL = 1                  # … à pleine résolution (11,7 Hz, étape 519)
FINE_WF_POOL = 2               # waterfall fin : cases de 2 (23,4 Hz)
FINE_WF_HALF_HZ = 10000.0      # … sur le centre de l'émission ± 10 kHz (± 5 kHz avant l'étape 522)

STATES = ("ok", "pas_de_signal", "non_significatif", "interrompu")


def channel(mode: str) -> tuple[float, float]:
    """Canal occupé par l'émission, en Hz autour du 0 de l'IQ."""
    bn = masksmod.necessary_bw(mode)
    if mode == "USB":
        return 0.0, bn
    if mode == "LSB":
        return -bn, 0.0
    if mode == "CW":
        return CW_TONE_HZ - 150.0, CW_TONE_HZ + 150.0
    return -bn / 2, bn / 2


def centre(mode: str) -> float:
    lo, hi = channel(mode)
    if mode in ("USB", "LSB"):
        return (lo + hi) / 2
    if mode == "CW":
        return CW_TONE_HZ
    return 0.0


def db(p: float | np.ndarray) -> float | np.ndarray:
    return 10.0 * np.log10(np.maximum(p, 1e-30))


def _rl(v: np.ndarray, step: float) -> list[float]:
    """Arrondi d'un tableau entier (vectorisé : jamais une boucle Python par case)."""
    return np.round(np.round(np.asarray(v, dtype=np.float64) / step) * step, 2).tolist()


def _edges(n: int, groups: int) -> np.ndarray:
    return np.linspace(0, n, groups + 1).astype(int)[:-1]


def _r(v: float | None, step: float = 0.1) -> float | None:
    if v is None or not math.isfinite(v):
        return None
    return round(round(v / step) * step, 2)


@dataclass
class Settings:
    mode: str = "USB"
    freq_hz: float = 7.1e6                         # fréquence écoutée (gabarit au-dessus / au-dessous de 30 MHz)
    power_w: float | None = None                   # puissance (gabarits au-dessus de 30 MHz : 10 log P)
    masks: list = field(default_factory=list)      # gabarits choisis (masks.Mask)
    snr_min_db: float = SNR_MIN_DB


class LiveAnalyser:
    """Sous-mode X. `feed_iq` (octets float32 ou tableau complexe) puis `poll()` : liste de résultats prêts."""

    def __init__(self, settings: Settings) -> None:
        if settings.mode not in masksmod.MODES:
            raise ValueError(f"mode inconnu : {settings.mode}")
        self.s = settings
        self.win = np.hanning(NFFT).astype(np.float64)
        self.wnorm = float(np.sum(self.win)) ** 2
        self.freqs = np.fft.fftshift(np.fft.fftfreq(NFFT, 1.0 / FS))
        self.used = np.abs(self.freqs) <= SPAN_HZ
        self.used_idx = np.where(self.used)[0]
        self.spec_edges = _edges(len(self.used_idx), SPEC_POINTS)
        self.wf_edges = _edges(len(self.used_idx), WF_POINTS)
        fa = np.fft.rfftfreq(NFFT, 1.0 / FS)
        self.audio_keep = fa <= AUDIO_MAX_HZ
        self.audio_f = fa[self.audio_keep]
        bounds = np.unique(np.round(np.geomspace(50, AUDIO_MAX_HZ, 65)))
        self.audio_bounds = bounds[:-1]
        idx = np.searchsorted(self.audio_f, bounds)
        self.audio_idx = np.minimum(idx[:-1], len(self.audio_f) - 1)
        self.audio_empty = idx[1:] <= idx[:-1]
        self.buf = np.zeros(0, dtype=np.complex128)
        self.period = int(round(PERIOD_S * FS))
        self.n_done = 0                            # échantillons traités (horloge de l'analyse)
        self.avg: np.ndarray | None = None
        self.audio_avg: np.ndarray | None = None
        self.holds: deque[tuple[np.ndarray, float]] = deque(maxlen=HOLD_PERIODS)   # (crête par case, PEP) par période
        self.overload = False
        self.overload_since: float | None = None
        self.gap_count = 0
        self._gap_seen = 0
        self.gap_periods: list[float] = []
        self.state = "pas_de_signal"
        self.cause: str | None = None
        self.mask_state: dict[str, str] = {}
        self.limit_on = False                            # BLU : limitation en cours (événement au début seulement)
        self.sat_on = False                              # BLU : saturation en cours
        self.overmod_on = False                          # AM : passage à zéro en cours
        self.peaks: deque[np.ndarray] = deque(maxlen=CEIL_WINDOW_PERIODS)    # crêtes locales des dernières périodes
        self.sat_frames: deque[tuple[float, float]] = deque(maxlen=SAT_WINDOW_FRAMES)   # (canal, hors canal) par trame
        self.sat_win = np.hanning(SAT_FRAME)
        self.sat_f = np.fft.fftfreq(SAT_FRAME, 1.0 / FS)
        self.tones = ToneMeter()                         # essai deux tons ou porteuse pure (AN5c)
        self.ref = None                                  # mode A : référence du son envoyé au poste (reference.py, AN5b)
        self.carrier0: float | None = None
        self.out: list[dict] = []
        self.hist: deque[tuple[float, np.ndarray]] = deque(maxlen=FOLLOW_PERIODS)   # (canal en dB, spectre)
        self.fine_idx: np.ndarray | None = None
        self.fine_wf_idx: np.ndarray | None = None
        self.fine_wf_fc: float | None = None
        self.above = np.zeros(NFFT, dtype=bool)          # cases au-dessus du bruit (dernière recherche de zone)
        self.fine_fc: float | None = None

    # ------------------------------------------------------------ entrées
    def feed_iq(self, data, at: float | None = None) -> None:
        """IQ du canal ; `at` = instant d'arrivée (horloge monotone du système) pour aligner la référence (mode A)."""
        if self.state == "interrompu":
            return
        if isinstance(data, (bytes, bytearray, memoryview)):
            raw = np.frombuffer(bytes(data), dtype="<f4")
            x = raw[0::2].astype(np.float64) + 1j * raw[1::2].astype(np.float64)
        else:
            x = np.asarray(data, dtype=np.complex128)
        self.buf = np.concatenate((self.buf, x))
        if self.ref is not None and at is not None:
            self.ref.note_iq(self.n_done + len(self.buf), at)
        while len(self.buf) >= self.period and self.state != "interrompu":
            block, self.buf = self.buf[:self.period], self.buf[self.period:]
            self.out.append(self._analyse(block))

    def feed_status(self, *, overload: bool | None = None, gaps: int | None = None) -> None:
        """État du SDR (trame « status » ou événement « overload » de sdr-core)."""
        if overload is not None:
            now = self.n_done / FS
            if overload and not self.overload:
                self.overload_since = now
            self.overload = bool(overload)
            if not overload:
                self.overload_since = None
        if gaps is not None and gaps >= 0:
            self.gap_count = gaps

    def reset_peak(self) -> None:
        self.holds.clear()

    def poll(self) -> list[dict]:
        out, self.out = self.out, []
        return out

    # ------------------------------------------------------------ calculs
    def _spectra(self, x: np.ndarray) -> np.ndarray:
        """Puissance par case (pleine échelle : un ton d'amplitude A donne A² sur sa case), une ligne par FFT."""
        rows = []
        for k in range(0, max(1, len(x) - NFFT + 1), HOP):
            seg = x[k:k + NFFT]
            if len(seg) < NFFT:
                seg = np.pad(seg, (0, NFFT - len(seg)))
            rows.append(np.abs(np.fft.fftshift(np.fft.fft(seg * self.win))) ** 2 / self.wnorm)
        return np.array(rows)

    def _band(self, x: np.ndarray, lo: float, hi: float) -> np.ndarray:
        """Signal limité à [lo, hi] Hz (filtre par FFT sur la période)."""
        f = np.fft.fftfreq(len(x), 1.0 / FS)
        X = np.fft.fft(x)
        X[(f < lo) | (f > hi)] = 0
        return np.fft.ifft(X)

    def _bandpower(self, p: np.ndarray, lo: float, hi: float) -> float:
        sel = (self.freqs >= lo) & (self.freqs <= hi)
        return float(np.sum(p[sel]) / ENBW)

    def _analyse(self, x: np.ndarray) -> dict:
        t = self.n_done / FS
        self.n_done += len(x)
        mode = self.s.mode
        marks: list[str] = []
        events: list[dict] = []
        # validité : saturation, trous
        if self.overload:
            marks.append("saturation")
            if self.overload_since is not None and t + PERIOD_S - self.overload_since > OVERLOAD_STOP_S:
                return self._interrupt(t, "saturation", events)
        if self.gap_count > self._gap_seen:
            self._gap_seen = self.gap_count
            marks.append("trous")
            self.gap_periods = [g for g in self.gap_periods if t - g < GAPS_WINDOW_S] + [t]
            if len(self.gap_periods) >= GAPS_STOP:
                return self._interrupt(t, "trous", events)
        rows = self._spectra(x)
        p_avg = rows.mean(axis=0)
        p_peak = rows.max(axis=0)
        self.avg = p_avg if self.avg is None else 0.7 * self.avg + 0.3 * p_avg
        lo, hi = channel(mode)
        fc = centre(mode)
        width = hi - lo
        # bruit : 20e centile des cases hors du canal (résiste au splatter), par case
        far = self.used & ((self.freqs < lo - width / 2) | (self.freqs > hi + width / 2))
        floor_bin = float(np.percentile(p_avg[far], 20)) if np.any(far) else float(np.median(p_avg))
        chan_p = self._bandpower(p_avg, lo, hi)
        noise_chan = floor_bin * (width / (FS / NFFT)) / ENBW
        snr = float(db(chan_p) - db(noise_chan))
        xf = self._band(x, lo, hi)
        env2 = np.abs(xf) ** 2
        pep = float(env2.max())
        mean = float(env2.mean())
        res = {"t": _r(t, 0.001), "mode": mode, "marks": marks, "events": events,
               "chan_dbfs": _r(float(db(chan_p))), "floor_dbfs_hz": _r(float(db(floor_bin * NFFT / FS / ENBW))),
               "snr_db": _r(snr), "pep_dbfs": _r(float(db(pep))), "mean_dbfs": _r(float(db(mean))),
               "wf": self._wf_lines(rows), "wf_fine": self._wf_fine(rows, fc)}
        if snr < SIGNAL_MIN_DB or (self.state == "pas_de_signal" and snr < SIGNAL_MIN_DB + HYST_DB):
            self._set_state("pas_de_signal", None, t, events)
            res["state"] = self.state
            return res
        low = snr < self.s.snr_min_db or (self.state != "ok" and snr < self.s.snr_min_db + HYST_DB)
        self._set_state("non_significatif" if low else "ok", None, t, events)
        res["state"] = self.state
        self.hist.append((float(db(chan_p)), p_avg))
        self.holds.append((p_peak, pep))
        ref = db(pep)
        res["spectrum"] = self._spectrum(p_avg, p_peak, ref)
        res["spectrum"]["fine"] = self._fine(p_avg, p_peak, ref, fc)
        z_lo, z_hi = self._zone(self.avg, floor_bin, lo, hi)
        res["zone_hz"] = [_r(z_lo, 1), _r(z_hi, 1)]
        res["envelope"] = self._envelope(env2, pep)
        res["ind"] = self._indicators(x, xf, env2, p_avg, pep, mean)
        if self.ref is not None:                         # mode A : comparaison au son envoyé au poste (AN5b)
            try:
                res["ref"] = self.ref.measure(int(round(t * FS)), xf, self.audio_bounds)
            except Exception:                            # une erreur ici n'arrête jamais le reste de l'analyse
                log.info("référence du mode A : mesure impossible", exc_info=True)
                res["ref"] = {"state": "erreur"}
        if self.state == "ok":                           # essai deux tons ou porteuse pure (AN5c, cahier § 40)
            try:
                tones = self.tones.measure(x, mode, lo, hi)
            except Exception:                            # une erreur ici n'arrête jamais le reste de l'analyse
                log.info("essai deux tons : mesure impossible", exc_info=True)
                tones = None
            if tones is not None:
                res["tones"] = tones
        else:
            self.tones.last = None                       # essai interrompu : moyenne reprise à zéro
        scope = self._scope(env2, pep)
        if scope is not None:
            res["scope"] = scope
        if self.state == "ok":
            self._clip_events(t, res, events)
        res["occupied_hz"] = self._occupied(p_avg, floor_bin, fc, max(masksmod.necessary_bw(mode), 4000.0),
                                            (z_lo, z_hi))
        res["acpr"] = self._acpr(p_avg, lo, hi, chan_p)
        if self.state == "ok":
            res["masks"] = [self._mask(m, p_peak, pep, mean, floor_bin, res["occupied_hz"], t, events, (z_lo, z_hi))
                            for m in self.s.masks if m.type in ("rf", "largeur")]
        else:
            res["masks"] = [{"id": m.id, "verdict": "non_mesurable", "why": "snr"} for m in self.s.masks
                            if m.type in ("rf", "largeur")]
        res["audio"] = self._audio(x, t, events)
        return res

    def _interrupt(self, t: float, cause: str, events: list[dict]) -> dict:
        self.state, self.cause = "interrompu", cause
        events.append({"t": _r(t, 0.001), "what": "interrompu", "cause": cause, "level": "grave"})
        return {"t": _r(t, 0.001), "mode": self.s.mode, "state": "interrompu", "cause": cause, "marks": [cause],
                "events": events}

    def _set_state(self, state: str, cause: str | None, t: float, events: list[dict]) -> None:
        if state != self.state:
            events.append({"t": _r(t, 0.001), "what": "etat", "state": state, "level": "info"})
        self.state, self.cause = state, cause

    def _wf_lines(self, rows: np.ndarray) -> list[list[int]]:
        """Deux lignes de waterfall par période (8 par seconde, § 12), en valeurs de trame (0 = -150 dBFS, pas 0,5 dB)."""
        out = []
        for half in np.array_split(rows, 2):
            if not len(half):
                continue
            v = db(np.maximum.reduceat(half.mean(axis=0)[self.used_idx], self.wf_edges))
            out.append(np.clip(np.round((v + 150.0) / 0.5), 0, 255).astype(int).tolist())
        return out

    def _spectrum(self, p_avg: np.ndarray, p_peak: np.ndarray, ref: float) -> dict:
        f = self.freqs[self.used_idx]

        def pool(p: np.ndarray, r: float) -> list[float]:
            return _rl(db(np.maximum.reduceat(p[self.used_idx], self.spec_edges)) - r, 0.5)

        hold = None
        if self.holds:                            # crête des 10 dernières s, rapportée à la PEP la plus forte de ces 10 s
            hold = pool(np.max(np.array([h for h, _ in self.holds]), axis=0), db(max(e for _, e in self.holds)))
        return {"f0_hz": _r(float(f[0]), 0.1), "f1_hz": _r(float(f[-1]), 0.1), "avg_dbc": pool(p_avg, ref),
                "peak_dbc": pool(p_peak, ref), "hold_dbc": hold}

    def _fine_bins(self, fc: float) -> np.ndarray:
        """Cases du spectre fin (centre de l'émission ± 5 kHz, dans la bande exploitée), en multiple de FINE_WF_POOL."""
        if self.fine_idx is None or self.fine_fc != fc:
            idx = np.where(self.used & (np.abs(self.freqs - fc) <= FINE_HALF_HZ))[0]
            self.fine_idx = idx[:len(idx) - len(idx) % FINE_WF_POOL]
            self.fine_fc = fc
        return self.fine_idx

    def _fine(self, p_avg: np.ndarray, p_peak: np.ndarray, ref: float, fc: float) -> dict:
        """Spectre fin pour le zoom de la page : cases de 11,7 Hz (FINE_POOL cases regroupées) autour du canal."""
        idx = self._fine_bins(fc)
        f = self.freqs[idx].reshape(-1, FINE_POOL).mean(axis=1)

        def pool(p: np.ndarray) -> list[float]:
            return _rl(db(p[idx].reshape(-1, FINE_POOL).max(axis=1)) - ref, 0.5)

        return {"f0_hz": _r(float(f[0]), 0.1), "f1_hz": _r(float(f[-1]), 0.1), "avg_dbc": pool(p_avg),
                "peak_dbc": pool(p_peak)}

    def _fine_wf_bins(self, fc: float) -> np.ndarray:
        """Cases du waterfall fin (centre de l'émission ± 10 kHz, dans la bande exploitée), en multiple de FINE_WF_POOL."""
        if self.fine_wf_idx is None or self.fine_wf_fc != fc:
            self.fine_wf_fc = fc
            idx = np.where(self.used & (np.abs(self.freqs - fc) <= FINE_WF_HALF_HZ))[0]
            self.fine_wf_idx = idx[:len(idx) - len(idx) % FINE_WF_POOL]
        return self.fine_wf_idx

    def _wf_fine(self, rows: np.ndarray, fc: float) -> dict:
        """Waterfall fin (centre ± 10 kHz, cases de 23,4 Hz), deux lignes par période comme `wf`."""
        idx = self._fine_wf_bins(fc)
        f = self.freqs[idx].reshape(-1, FINE_WF_POOL).mean(axis=1)
        lines = []
        for half in np.array_split(rows, 2):
            if not len(half):
                continue
            v = db(half.mean(axis=0)[idx].reshape(-1, FINE_WF_POOL).max(axis=1))
            lines.append(np.clip(np.round((v + 150.0) / 0.5), 0, 255).astype(int).tolist())
        return {"f0_hz": _r(float(f[0]), 0.1), "f1_hz": _r(float(f[-1]), 0.1), "lines": lines}

    def _zone(self, p: np.ndarray, floor_bin: float, lo: float, hi: float) -> tuple[float, float]:
        """Zone de l'émission : bande d'énergie continue autour du canal (moyenne lissée à plus de ZONE_ABOVE_DB
        au-dessus du bruit), arrêtée de chaque côté au premier creux de bruit d'au moins ZONE_GAP_HZ. Une énergie
        séparée du canal par un tel creux (station voisine, en général) n'entre ni dans la largeur occupée ni dans le
        verdict « hors » des gabarits : elle est signalée à part (« voisin »). Le canal lui-même est toujours dedans."""
        k = ZONE_SMOOTH_BINS
        ps = np.convolve(p, np.ones(k) / k, mode="same")
        above = (ps > floor_bin * 10 ** (ZONE_ABOVE_DB / 10)) & self.used
        self.above = above
        gap = max(1, int(round(ZONE_GAP_HZ / (FS / NFFT))))
        i_lo = int(np.searchsorted(self.freqs, lo))
        i_hi = int(np.searchsorted(self.freqs, hi, side="right")) - 1
        edges = []
        for start, step in ((i_lo, -1), (i_hi, 1)):
            last, run, j = start, 0, start
            while 0 <= j + step < NFFT and self.used[j + step]:
                j += step
                if above[j]:
                    last, run = j, 0
                else:
                    run += 1
                    if run >= gap:
                        break
            edges.append(last)
        return float(self.freqs[edges[0]]), float(self.freqs[edges[1]])

    def _follows(self, j: int, half: int) -> bool:
        """Vrai si la puissance autour de la case j suit le niveau du canal sur l'historique (raie produite par
        l'émetteur lui-même : produits d'intermodulation, parasites) ; une station voisine ne le suit pas."""
        if len(self.hist) < FOLLOW_MIN:
            return False
        chan = np.array([c for c, _ in self.hist])
        if float(np.std(chan)) < FOLLOW_STD_DB:
            return False
        a, b = max(0, j - half), min(NFFT, j + half + 1)
        other = np.array([float(db(float(np.sum(p[a:b])) + 1e-30)) for _, p in self.hist])
        if float(np.std(other)) < 1e-6:
            return False
        return float(np.corrcoef(chan, other)[0, 1]) >= FOLLOW_CORR

    def _envelope(self, env2: np.ndarray, pep: float) -> dict:
        n = len(env2) // ENV_POINTS
        pts = db(env2[:n * ENV_POINTS].reshape(ENV_POINTS, n).max(axis=1)) - db(pep)
        amp = np.sqrt(env2)
        loud = amp[amp > 0.3 * amp.max()]
        flat = float(np.mean(loud >= FLAT_TOP * amp.max()) * 100) if len(loud) else 0.0
        return {"max_dbc": _rl(pts, 0.5), "flat_top_pct": _r(flat), "plateau_ms": _r(self._plateau_ms(amp), 0.1)}

    @staticmethod
    def _plateau_ms(amp: np.ndarray) -> float:
        """Plus long passage d'un seul tenant où l'enveloppe LISSÉE reste à plus de PLATEAU_LEVEL de son maximum (ms)."""
        k = max(1, int(round(PLATEAU_SMOOTH_MS / 1000 * FS)))
        if len(amp) < k:
            return 0.0
        sm = np.convolve(amp, np.ones(k) / k, mode="valid")
        top = float(sm.max())
        if top <= 0:
            return 0.0
        above = np.concatenate(([0], (sm >= PLATEAU_LEVEL * top).astype(np.int8), [0]))
        edges = np.flatnonzero(np.diff(above))
        runs = edges[1::2] - edges[0::2]
        return float(runs.max()) * 1000.0 / FS if len(runs) else 0.0

    def _scope(self, env2: np.ndarray, pep: float) -> dict | None:
        """Oscilloscope : SCOPE_MS d'enveloppe LINÉAIRE (amplitude / amplitude de crête) centrés sur la crête de la
        période ; par point, max et min (0 à 255) : plateaux (écrêtage) et passages à zéro (AM) restent visibles."""
        per = max(1, int(round(SCOPE_MS / 1000 * FS)) // SCOPE_POINTS)
        n = per * SCOPE_POINTS
        if len(env2) < n or pep <= 0:
            return None
        amp = np.sqrt(env2 / pep)
        k = int(np.argmax(amp))
        a = min(max(0, k - n // 2), len(amp) - n)
        seg = amp[a:a + n].reshape(SCOPE_POINTS, per)
        q = lambda v: np.clip(np.round(v * 255.0), 0, 255).astype(int).tolist()      # noqa: E731
        return {"ms": _r(n * 1000.0 / FS, 0.1), "t0": round(a / FS, 4), "max": q(seg.max(axis=1)),
                "min": q(seg.min(axis=1))}

    def _ceiling(self, amp: np.ndarray) -> float | None:
        """Plafond des crêtes (BLU) : écart-type en dB des CEIL_TOP plus hautes crêtes locales (maximum sur ±1 ms,
        au-dessus de 30 % du maximum) de la dernière seconde ; None s'il y en a moins de CEIL_TOP."""
        w = int(FS / 1000)
        if len(amp) > 2 * w + 1:
            mx = np.lib.stride_tricks.sliding_window_view(amp, 2 * w + 1).max(axis=1)
            c = amp[w:-w]
            self.peaks.append(c[(c == mx) & (c > 0.3 * float(amp.max()))])
        allp = np.concatenate(list(self.peaks)) if self.peaks else np.zeros(0)
        allp = allp[allp > 0.3 * float(allp.max())] if len(allp) else allp
        if len(allp) < CEIL_TOP:
            return None
        top = np.sort(allp)[-CEIL_TOP:]
        return _r(float(np.std(20 * np.log10(top))), 0.01)

    def _saturation(self, x: np.ndarray) -> tuple[float | None, bool]:
        """Remontée hors canal (BLU) : (excès en dB, mesurable). Trames de 10 ms : P = canal, S = hors canal des deux
        côtés (côté opposé 300 à 2 300 Hz de la porteuse, au-delà du canal 800 à 2 300 Hz), bruit de S retiré (10e
        centile) ; excès = (S − P) des trames à 3 dB de la crête moins (S − P) des trames 6 à 12 dB dessous. Linéaire
        (audio large, fuite, voisin) : 0 ou moins ; saturation (intermodulation) : plusieurs dB, croissant avec la
        commande. Non mesurable si S des trames fortes ne sort pas du bruit."""
        lo, hi = channel(self.s.mode)
        f = self.sat_f
        if self.s.mode == "USB":
            out = ((f >= -2300) & (f <= -300)) | ((f >= hi + 800) & (f <= hi + 2300))
        else:
            out = ((f >= 300) & (f <= 2300)) | ((f >= lo - 2300) & (f <= lo - 800))
        inn = (f >= lo) & (f <= hi)
        n = len(x) // SAT_FRAME
        if n:
            F = np.abs(np.fft.fft(x[:n * SAT_FRAME].reshape(n, SAT_FRAME) * self.sat_win, axis=1)) ** 2
            for pw, sw in zip(F[:, inn].sum(axis=1), F[:, out].sum(axis=1)):
                self.sat_frames.append((float(pw), float(sw)))
        if len(self.sat_frames) < SAT_MIN_FRAMES:
            return None, False
        arr = np.array(self.sat_frames)
        pd = db(arr[:, 0] + 1e-30)
        top = float(np.percentile(pd, 99))
        strong, mid = pd >= top - 3, (pd >= top - 12) & (pd < top - 6)
        if strong.sum() < 5 or mid.sum() < 5:
            return None, False
        sn = float(np.percentile(arr[:, 1], 10))
        sc = np.maximum(arr[:, 1] - sn, 1e-30)
        if not float(np.mean(sc[strong] > 3 * sn)) >= 0.5:
            return None, False
        r = db(sc) - pd
        return _r(float(np.median(r[strong]) - np.median(r[mid])), 0.1), True

    def _clip_events(self, t: float, res: dict, events: list[dict]) -> None:
        """Événements horodatés au DÉBUT d'un épisode : limitation et saturation (BLU), surmodulation (AM : passage à
        zéro). Plus d'« écrêtage » sur le plateau de l'enveloppe (étape 529 : les filtres arrondissent les plateaux)."""
        mode = self.s.mode
        if mode in ("USB", "LSB"):
            ind = res["ind"]
            sd = ind.get("peak_sd_db")
            crest = ind.get("crest_db")
            on = (isinstance(sd, (int, float)) and isinstance(crest, (int, float)) and crest >= CEIL_CREST_DB
                  and (sd <= CEIL_ON_DB or (self.limit_on and sd <= CEIL_OFF_DB)))
            if on and not self.limit_on:
                events.append({"t": _r(t, 0.001), "what": "limitation", "sd_db": sd, "level": "info"})
            self.limit_on = on
            ex = ind.get("sat_excess_db")
            on = isinstance(ex, (int, float)) and (ex >= SAT_ON_DB or (self.sat_on and ex >= SAT_OFF_DB))
            if on and not self.sat_on:
                events.append({"t": _r(t, 0.001), "what": "saturation", "excess_db": ex, "level": "alerte"})
            self.sat_on = on
        elif mode == "AM":
            on = res["ind"].get("am_zero") is True
            if on and not self.overmod_on:
                events.append({"t": _r(t, 0.001), "what": "surmodulation", "level": "alerte"})
            self.overmod_on = on

    def _indicators(self, x, xf, env2, p_avg, pep, mean) -> dict:
        mode = self.s.mode
        ind: dict = {"crest_db": _r(float(db(pep) - db(mean))), "pep_mean_db": _r(float(db(pep) - db(mean)))}
        if mode in ("USB", "LSB"):
            ind["carrier_dbc"] = _r(float(db(self._bandpower(p_avg, -40, 40)) - db(pep)))
            want = (300, 3000) if mode == "USB" else (-3000, -300)
            other = (-3000, -300) if mode == "USB" else (300, 3000)
            ind["opposite_db"] = _r(float(db(self._bandpower(p_avg, *other)) - db(self._bandpower(p_avg, *want))))
            ind["peak_sd_db"] = self._ceiling(np.sqrt(env2))
            ind["sat_excess_db"], ind["sat_measurable"] = self._saturation(x)
        amp = np.sqrt(env2)
        if mode == "AM":
            c = float(amp.mean())
            hi_a, lo_a = np.percentile(amp, (99.9, 0.1))                    # centiles : une pointe isolée ne compte pas
            ind["am_depth_pct"] = _r(max(float(hi_a) - c, c - float(lo_a)) / c * 100 if c > 0 else None)
            ind["am_zero"] = bool(c > 0 and float(lo_a) < AM_ZERO * c)            # surmodulation : passage à zéro
        if mode == "NFM":
            fi = np.angle(xf[1:] * np.conj(xf[:-1])) * FS / (2 * math.pi)
            off = float(np.mean(fi))
            ind["fm_dev_hz"] = _r(float(np.percentile(np.abs(fi - off), 99.9)), 1)
            ind["carrier_hz"] = _r(off, 0.1)
        if mode in ("AM", "CW"):
            lo, hi = channel(mode)
            sel = (self.freqs >= lo) & (self.freqs <= hi)
            k = int(np.argmax(np.where(sel, p_avg, 0)))
            if 0 < k < NFFT - 1:                                  # interpolation parabolique de la raie
                a, b, c = db(p_avg[k - 1]), db(p_avg[k]), db(p_avg[k + 1])
                d = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
                ind["carrier_hz"] = _r(float(self.freqs[k] + d * FS / NFFT), 0.1)
        if "carrier_hz" in ind and ind["carrier_hz"] is not None:
            if self.carrier0 is None:
                self.carrier0 = ind["carrier_hz"]
            ind["drift_hz"] = _r(ind["carrier_hz"] - self.carrier0, 0.1)
        return ind

    def _occupied(self, p_avg: np.ndarray, floor_bin: float, fc: float, b: float,
                  zone: tuple[float, float]) -> float | None:
        """Largeur occupée à 99 % (0,5 % de la puissance de chaque côté), bruit retiré, cherchée dans la zone de
        l'émission (`_zone`) et dans ±250 % de B autour de son centre : une station voisine n'y entre pas."""
        near = (self.used & (np.abs(self.freqs - fc) <= OCCUPIED_PCT / 100.0 * b)
                & (self.freqs >= zone[0]) & (self.freqs <= zone[1]))
        p = np.where(near, np.maximum(p_avg - floor_bin, 0.0), 0.0)
        tot = float(p.sum())
        if tot <= 0:
            return None
        c = np.cumsum(p) / tot
        f_lo = self.freqs[int(np.searchsorted(c, 0.005))]
        f_hi = self.freqs[min(NFFT - 1, int(np.searchsorted(c, 0.995)))]
        return _r(float(f_hi - f_lo), 1)

    def _acpr(self, p_avg, lo, hi, chan_p) -> dict:
        w = hi - lo
        out = {}
        for name, k in (("lower", -1), ("upper", 1), ("lower2", -2), ("upper2", 2)):
            a, b = lo + k * w, hi + k * w
            if max(abs(a), abs(b)) > SPAN_HZ:
                out[name] = None
                continue
            out[name] = _r(float(db(self._bandpower(p_avg, a, b)) - db(chan_p)))
        return out

    def _mask(self, m, p_peak, pep, mean, floor_bin, occupied, t, events, zone) -> dict:
        if m.type == "largeur":
            limit = m.widths.get(self.s.mode)
            if limit is None or occupied is None:
                return {"id": m.id, "verdict": "non_mesurable", "why": "mode"}
            verdict = "dans" if occupied <= limit else "hors"
            self._mask_event(m.id, verdict, t, events, {"occupied_hz": occupied, "limit_hz": limit})
            return {"id": m.id, "verdict": verdict, "occupied_hz": occupied, "limit_hz": limit,
                    "margin_hz": _r(limit - occupied, 1)}
        band = m.band_for(self.s.freq_hz)
        if band is None:
            return {"id": m.id, "verdict": "non_mesurable", "why": "frequence"}
        ref = db(pep) if band.reference == "pep" else db(mean)
        b = max(masksmod.necessary_bw(self.s.mode), band.b_l_hz)
        fc = centre(self.s.mode)
        dist = np.abs(self.freqs - fc) / b * 100.0
        cum = np.concatenate(([0.0], np.cumsum(p_peak)))
        df = FS / NFFT
        segs, worst, verdict, worst_f, neighbour = [], None, "dans", None, None
        inside = (self.freqs >= zone[0]) & (self.freqs <= zone[1])
        for st in band.steps:
            sel = np.where((dist >= st.start_pct) & (dist < st.end_pct))[0]
            if not len(sel):
                continue
            off_max = st.end_pct / 100.0 * b + abs(fc)
            if off_max > SPAN_HZ:
                segs.append({"pct": [st.start_pct, st.end_pct], "verdict": "non_mesurable", "why": "largeur"})
                continue
            half = max(1, int(round(st.rbw_hz / df / 2)))
            lo_i = np.clip(sel - half, 0, NFFT)
            hi_i = np.clip(sel + half + 1, 0, NFFT)
            rbw_p = (cum[hi_i] - cum[lo_i]) / ENBW
            meas = db(rbw_p) - ref
            limit = -st.attenuation(self.s.power_w)
            floor_rel = float(db(floor_bin * (st.rbw_hz / df) / ENBW) - ref)
            if limit < floor_rel + MEASURABLE_DB:
                segs.append({"pct": [st.start_pct, st.end_pct], "limit_dbc": _r(limit), "verdict": "non_mesurable",
                             "why": "plancher", "floor_dbc": _r(floor_rel)})
                continue
            # écartées : seulement les cases hors zone dont la largeur de résolution touche une énergie séparée ;
            # le bruit hors zone reste mesuré comme l'émission (marge calculée)
            near_sep = np.convolve((self.above & ~inside).astype(float), np.ones(2 * half + 1), mode="same") > 0
            own = ~(near_sep[sel] & ~inside[sel])
            seg = {"pct": [st.start_pct, st.end_pct], "limit_dbc": _r(limit)}
            if np.any(~own):                         # énergie séparée du canal : raie de l'émetteur ou voisin ?
                kn = int(np.argmax(np.where(own, -np.inf, meas)))
                if meas[kn] > limit and self._follows(int(sel[kn]), half):
                    own = np.ones_like(own)            # suit le niveau de l'émission : comptée comme elle
                elif meas[kn] > limit:
                    seg["voisin"] = {"max_dbc": _r(float(meas[kn])), "at_hz": _r(float(self.freqs[sel[kn]]), 1)}
                    if neighbour is None or meas[kn] - limit > neighbour[0]:
                        neighbour = (float(meas[kn] - limit), float(self.freqs[sel[kn]]))
            if np.any(own):
                k = int(np.argmax(np.where(own, meas, -np.inf)))
                margin = float(limit - meas[k])
                sv = "dans" if margin >= 0 else "hors"
                seg.update({"max_dbc": _r(float(meas[k])), "margin_db": _r(margin),
                            "at_hz": _r(float(self.freqs[sel[k]]), 1), "verdict": sv})
                if worst is None or margin < worst:
                    worst, worst_f = margin, float(self.freqs[sel[k]])
                if sv == "hors":
                    verdict = "hors"
            else:                                    # palier tout entier hors de la zone de l'émission
                seg["verdict"] = "voisin" if "voisin" in seg else "dans"
                seg["why"] = "hors_zone"
            segs.append(seg)
        measured = any(sg.get("verdict") in ("dans", "hors", "voisin") for sg in segs)
        if not measured:
            verdict = "non_mesurable"
        elif verdict != "hors" and neighbour is not None:
            verdict = "voisin"
        self._mask_event(m.id, verdict, t, events, {"margin_db": _r(worst), "at_hz": _r(worst_f, 1)})
        out = {"id": m.id, "verdict": verdict, "margin_db": _r(worst), "at_hz": _r(worst_f, 1),
               "reference": band.reference, "b_hz": b, "segments": segs}
        if neighbour is not None:
            out["voisin"] = {"excess_db": _r(neighbour[0]), "at_hz": _r(neighbour[1], 1)}
        return out

    def _mask_event(self, mid: str, verdict: str, t: float, events: list[dict], detail: dict) -> None:
        if verdict == "hors" and self.mask_state.get(mid) != "hors":
            events.append({"t": _r(t, 0.001), "what": "hors_gabarit", "mask": mid, "level": "alerte", **detail})
        self.mask_state[mid] = verdict

    def _audio(self, x: np.ndarray, t: float, events: list[dict]) -> dict:
        """Son démodulé depuis l'IQ (sans le passe-bande de l'écoute), spectre 0 à 5 kHz, coupures, ronflette."""
        mode = self.s.mode
        if mode == "USB":
            a = np.real(self._band(x, 0, AUDIO_MAX_HZ))
        elif mode == "LSB":
            a = np.real(self._band(x, -AUDIO_MAX_HZ, 0))
        elif mode == "AM":
            e = np.abs(self._band(x, -AUDIO_MAX_HZ, AUDIO_MAX_HZ))
            a = e - e.mean()
        elif mode == "NFM":
            xf = self._band(x, -8000, 8000)
            a = np.concatenate(([0.0], np.angle(xf[1:] * np.conj(xf[:-1]))))
        else:
            return {}
        rows = []
        for k in range(0, max(1, len(a) - NFFT + 1), HOP):
            seg = a[k:k + NFFT]
            if len(seg) < NFFT:
                seg = np.pad(seg, (0, NFFT - len(seg)))
            rows.append(np.abs(np.fft.rfft(seg * self.win)) ** 2 / self.wnorm)
        p = np.mean(rows, axis=0)
        self.audio_avg = p if self.audio_avg is None else 0.7 * self.audio_avg + 0.3 * p
        fa, pa = self.audio_f, self.audio_avg[self.audio_keep]
        smooth = np.convolve(pa, np.ones(9) / 9, mode="same")             # ≈ 100 Hz
        top = float(db(smooth[fa >= 100].max()))
        vals = _rl(db(np.maximum.reduceat(pa, self.audio_idx)) - top, 0.5)
        spec = [None if e else v for v, e in zip(vals, self.audio_empty)]
        out: dict = {"f_hz": self.audio_bounds.tolist(), "spectrum_db": spec}
        hum = []
        for h in HUM_HZ:
            k = int(np.argmin(np.abs(fa - h)))
            near = np.r_[pa[max(0, k - 4):max(0, k - 1)], pa[k + 2:k + 5]]
            line = float(db(pa[max(0, k - 1):k + 2].max()))
            if len(near) and line - float(db(np.median(near))) >= HUM_EMERGE_DB and line >= top - HUM_WITHIN_DB:
                hum.append({"hz": h, "db": _r(line - top)})
        out["hum"] = hum
        for m in self.s.masks:
            if m.type != "audio" or mode not in m.modes:
                continue
            above = fa[(db(smooth) >= top - m.threshold_db) & (fa >= 50)]
            low, high = (float(above.min()), float(above.max())) if len(above) else (None, None)
            verdict = "non_mesurable" if low is None else ("dans" if low >= m.low_hz and high <= m.high_hz else "hors")
            out.setdefault("masks", []).append({"id": m.id, "verdict": verdict, "low_hz": _r(low, 1),
                                                "high_hz": _r(high, 1), "band_hz": [m.low_hz, m.high_hz]})
            self._mask_event(m.id, verdict, t, events, {"low_hz": _r(low, 1), "high_hz": _r(high, 1)})
            out["low_hz"], out["high_hz"] = _r(low, 1), _r(high, 1)
        return out
