# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Référence du mode A « Mon émission » (lot AN5b, docs/analyseur-signal-cahier-des-charges.md § 8.3 et § 37) :
le son RÉELLEMENT envoyé au poste, comparé à l'émission reçue par le SDR.

- La passerelle copie chaque trame de 20 ms écrite vers le poste (après la porte d'émission) au module SDR, avec
  son numéro et l'instant de l'écriture (horloge monotone du système, commune aux deux processus) ; seulement en
  mode A et pendant l'émission. Le module horodate l'IQ reçu avec la MÊME horloge.
- Alignement : chaque flux devient « temps = origine + numéro d'échantillon / 48 kHz » (origine = plus petit écart
  vu, donc l'arrivée la moins retardée) ; le retard de la chaîne (carte son, poste, SDR, sdr-core) est cherché par
  corrélation des enveloppes, d'abord sur 0 à 1 s au pas de 1 ms, puis à l'échantillon près ; une fois trouvé, la
  recherche se limite à ±20 ms autour (suivi d'une dérive d'horloge) ; confiance = corrélation normalisée.
- Par période (250 ms) : écart de fréquence entre l'émission et le SDR retiré (pente de la phase), réponse de la
  chaîne H(f) (interspectre moyenné sur les périodes), émission PRÉDITE = référence filtrée par H ; ce qui s'en
  écarte (le résidu) est ce que la chaîne AJOUTE : distorsion et bruit (SINAD). Transfert XY : enveloppe reçue en
  fonction de l'enveloppe prédite (droite = chaîne linéaire ; courbe qui plie en haut = compression ; palier =
  écrêtage) ; compression à la crête en dB.
- Rien ici ne touche au poste ni à l'émission : calculs sur des copies, dans le module SDR.
Émission au micro du poste, CW, SELCALL : pas de référence (« absente ») ; le reste de l'analyse est fait.
"""
from __future__ import annotations

import hmac
import math
import socket
import struct
from collections.abc import Callable

import numpy as np

FS = 48000
FRAME = 960                        # trame de la passerelle : 20 ms
FRAME_S = FRAME / FS
RING_S = 2.0                       # référence gardée
NEW_SEGMENT_S = 0.3                # trame en retard de plus de 0,3 s ou numéro sauté : nouvelle émission
SEARCH_MAX_S = 1.0                 # retard cherché de 0 à 1 s (premier accrochage)
TRACK_S = 0.020                    # accroché : ±20 ms autour du retard connu
LOCK_CONF = 0.7                    # corrélation pour accrocher…
LOSE_CONF = 0.5                    # … et sous laquelle on décroche après LOSE_AFTER périodes
LOSE_AFTER = 4
NFFT_P = 16384                     # FFT d'une période (12 000 échantillons + marge)
H_AVG = 0.3                        # moyenne glissante de l'interspectre d'une période à l'autre
H_SMOOTH = 8                       # lissage de H sur ±8 cases (±23 Hz)
EDGE = 480                         # 10 ms écartées à chaque bord de période
XY_BINS = 40
XY_MAX = 1.25                      # 125 % de la crête prédite : ce qui dépasse reste visible
REF_MIN_DB = -40.0                 # réponse non donnée là où la référence n'a pas d'énergie


def _analytic(a: np.ndarray, n: int) -> np.ndarray:
    """Spectre du signal analytique de `a` (réel), sur n points (fréquences négatives nulles)."""
    spec = np.fft.fft(a, n)
    spec[1:n // 2] *= 2.0
    spec[n // 2 + 1:] = 0.0
    return spec


def _ncc(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Corrélation normalisée de `b` avec chaque fenêtre de `a` de même longueur (décalages 0 à len(a) - len(b)).
    np.correlate et sommes cumulées : aucun produit de matrices (OpenBLAS et ses fils, étape 531)."""
    L = len(b)
    b0 = b - b.mean()
    num = np.correlate(a, b0, mode="valid")              # b0 de moyenne nulle : la moyenne de la fenêtre s'annule
    c1 = np.concatenate(([0.0], np.cumsum(a)))
    c2 = np.concatenate(([0.0], np.cumsum(a * a)))
    s1, s2 = c1[L:] - c1[:-L], c2[L:] - c2[:-L]
    var = np.maximum(s2 - s1 * s1 / L, 0.0)
    den = np.sqrt(var) * float(np.sqrt(np.sum(b0 * b0)))
    return np.where(den > 1e-12 * max(1.0, float(den.max(initial=0.0))), num / np.maximum(den, 1e-30), 0.0)


def _db(v):
    return 10.0 * np.log10(np.maximum(v, 1e-30))


def _r(v, step: float = 0.1):
    return None if v is None or not math.isfinite(v) else round(round(v / step) * step, 3)


class Reference:
    """Flux de référence reçu de la passerelle et ses mesures, pour UN analyseur (remis à zéro avec lui)."""

    def __init__(self, mode: str) -> None:
        self.mode = mode                         # USB ou LSB (sinon : rien n'est mesuré)
        self.seg: np.ndarray = np.zeros(0)      # échantillons de la référence (émission en cours), 2 s au plus
        self.seg_k0 = 0                          # numéro (dans l'émission) du premier échantillon gardé
        self.seg_t0: float | None = None         # origine des temps de l'émission (arrivée la moins retardée)
        self.last_seq: int | None = None
        self.last_t: float | None = None
        self.seg_frames = 0
        self.iq_t0: float | None = None          # origine des temps de l'IQ (même horloge)
        self.delay: float | None = None          # retard accroché (s)
        self.bad = 0
        self.sxy: np.ndarray | None = None       # interspectre moyenné
        self.sxx: np.ndarray | None = None
        self.frames = 0

    def restart_iq(self) -> None:
        """Nouvel analyseur (début de la mesure d'une émission) : l'IQ repart de l'échantillon 0."""
        self.iq_t0 = None

    # ------------------------------------------------------------ entrées
    def add(self, seq: int, t: float, pcm: bytes) -> None:
        """Une trame de 20 ms écrite vers le poste (int16 petit-boutien, 48 kHz), son numéro et son instant."""
        x = np.frombuffer(pcm[:2 * FRAME], dtype="<i2").astype(np.float64) / 32768.0
        if len(x) != FRAME:
            return
        new = (self.last_seq is None or seq != (self.last_seq + 1) % 2 ** 32
               or (self.last_t is not None and t - self.last_t > NEW_SEGMENT_S))
        if new:
            self.seg, self.seg_k0, self.seg_t0, self.seg_frames = np.zeros(0), 0, None, 0
            self.delay, self.bad = None, 0
        k = self.seg_k0 + len(self.seg)
        start = t - k / FS                       # origine vue par CETTE trame
        self.seg_t0 = start if self.seg_t0 is None else min(self.seg_t0, start)
        self.seg = np.concatenate((self.seg, x))
        keep = int(RING_S * FS)
        if len(self.seg) > keep:
            drop = len(self.seg) - keep
            self.seg, self.seg_k0 = self.seg[drop:], self.seg_k0 + drop
        self.last_seq, self.last_t = seq, t
        self.seg_frames += 1
        self.frames += 1

    def note_iq(self, n_end: int, t: float) -> None:
        """IQ reçu jusqu'à l'échantillon n_end (compté depuis le début de l'analyse) à l'instant t."""
        start = t - n_end / FS
        self.iq_t0 = start if self.iq_t0 is None else min(self.iq_t0, start)

    # ------------------------------------------------------------ alignement
    def _ref_at(self, t_start: float, n: int) -> np.ndarray | None:
        """Référence de [t_start, t_start + n / FS) (temps de la référence) ; None si elle n'y est pas (≥ 80 %)."""
        if self.seg_t0 is None or not len(self.seg):
            return None
        k = int(round((t_start - self.seg_t0) * FS)) - self.seg_k0
        a, b = max(0, k), min(len(self.seg), k + n)
        if b - a < 0.8 * n:
            return None
        out = np.zeros(n)
        out[a - k:b - k] = self.seg[a:b]
        return out

    def _align(self, t_iq: float, env_rf: np.ndarray) -> tuple[float | None, float]:
        """Retard (s) de l'émission sur la référence pour une période commençant à t_iq, et sa confiance."""
        n = len(env_rf)
        if self.delay is None:
            lo, hi = 0.0, SEARCH_MAX_S
        else:
            lo, hi = max(0.0, self.delay - TRACK_S), self.delay + TRACK_S
        span = int(math.ceil((hi - lo) * FS))
        ref = self._ref_at(t_iq - hi, n + span)
        if ref is None:
            return None, 0.0
        env_ref = np.abs(np.fft.ifft(_analytic(ref, 1 << int(math.ceil(math.log2(len(ref) + 1)))))[:len(ref)])
        # pas de 1 ms : enveloppes moyennées par milliseconde, corrélation normalisée sur tous les retards
        m = FS // 1000
        e_rf = env_rf[:n // m * m].reshape(-1, m).mean(axis=1)
        e_ref = env_ref[:len(env_ref) // m * m].reshape(-1, m).mean(axis=1)
        if np.std(e_rf) <= 0 or len(e_ref) < len(e_rf) + 1:
            return None, 0.0
        ncc = _ncc(e_ref, e_rf)
        j = int(np.argmax(ncc))                  # j ms après le début de `ref` : retard = hi - j ms
        conf = float(ncc[j])
        # affinage à l'échantillon : ±2 ms autour
        s0, s1 = max(0, j * m - 2 * m), min(len(env_ref) - n, j * m + 2 * m)
        if s1 < s0:
            return hi - j * m / FS, conf
        fine = _ncc(env_ref[s0:s1 + n], env_rf)
        k = int(np.argmax(fine))
        return hi - (s0 + k) / FS, max(conf, float(fine[k]))

    # ------------------------------------------------------------ mesures d'une période
    def measure(self, n0: int, xf: np.ndarray, bounds: np.ndarray) -> dict:
        """Période de l'analyseur commençant à l'échantillon n0 (IQ du canal `xf`) -> champ `ref` du résultat."""
        if self.mode not in ("USB", "LSB"):
            return {"state": "indisponible"}
        if self.iq_t0 is None or self.seg_t0 is None or not self.seg_frames:
            return {"state": "absente"}
        n = len(xf)
        t_iq = self.iq_t0 + n0 / FS
        y = xf if self.mode == "USB" else np.conj(xf)    # BLI : même sens de rotation que la BLU
        delay, conf = self._align(t_iq, np.abs(y))
        if delay is None:
            return {"state": "absente"}
        if conf >= LOCK_CONF:
            self.delay, self.bad = delay, 0
        elif self.delay is not None:
            self.bad += 1
            if self.bad >= LOSE_AFTER:
                self.delay, self.bad = None, 0
        if self.delay is None or conf < LOSE_CONF:
            return {"state": "non_alignee", "conf": _r(conf, 0.01)}
        ref = self._ref_at(t_iq - self.delay, n)
        if ref is None:
            return {"state": "absente"}
        ra = _analytic(ref, NFFT_P)
        r_t = np.fft.ifft(ra)[:n]
        # écart de fréquence émission / SDR : pente de la phase de y · conj(référence), blocs de 10 ms
        z = (y * np.conj(r_t))[:n // EDGE * EDGE].reshape(-1, EDGE).sum(axis=1)
        w = np.abs(z)
        ph = np.unwrap(np.angle(z))
        tb = (np.arange(len(z)) + 0.5) * EDGE / FS
        df, ph0 = 0.0, 0.0
        if np.sum(w > 0.05 * w.max()) >= 4:
            sel = w > 0.05 * w.max()
            slope, ph0 = np.polyfit(tb[sel], ph[sel], 1, w=w[sel])
            df = float(slope / (2 * math.pi))
        # pente ET phase de départ retirées : d'une période à l'autre, H garde la même phase (moyenne possible)
        y = y * np.exp(-1j * (2 * math.pi * df * np.arange(n) / FS + ph0))
        # réponse de la chaîne (interspectre moyenné), émission prédite, résidu
        Y = np.fft.fft(y, NFFT_P)
        sxy, sxx = Y * np.conj(ra), np.abs(ra) ** 2
        self.sxy = sxy if self.sxy is None else (1 - H_AVG) * self.sxy + H_AVG * sxy
        self.sxx = sxx if self.sxx is None else (1 - H_AVG) * self.sxx + H_AVG * sxx
        k = np.ones(2 * H_SMOOTH + 1)
        num = np.convolve(self.sxy, k, mode="same")
        den = np.convolve(self.sxx, k, mode="same")
        H = np.where(den > den.max() * 10 ** (REF_MIN_DB / 10), num / np.maximum(den, 1e-30), 0.0)
        pred = np.fft.ifft(H * ra)[:n]
        a, b = EDGE, n - EDGE
        p, yy = pred[a:b], y[a:b]
        pk = float(np.percentile(np.abs(p), 99.9))
        if pk <= 0:
            return {"state": "non_alignee", "conf": _r(conf, 0.01)}
        loud = np.abs(p) > 0.1 * pk
        e = yy - p
        sinad = float(_db(np.sum(np.abs(p[loud]) ** 2)) - _db(np.sum(np.abs(e[loud]) ** 2))) if loud.any() else None
        xs, ys = np.abs(p) / pk, np.abs(yy) / pk
        hist, _, _ = np.histogram2d(xs, ys, bins=XY_BINS, range=[[0, XY_MAX], [0, XY_MAX]])
        top = hist.max()
        xy = (np.round(np.log1p(hist) / math.log1p(top) * 255).astype(int) if top > 0
              else np.zeros_like(hist, dtype=int))
        comp = None
        hi_sel, mid_sel = (xs >= 0.85) & (xs <= 1.0), (xs >= 0.3) & (xs <= 0.6)
        if hi_sel.sum() >= 20 and mid_sel.sum() >= 20:
            comp = float(20 * math.log10(np.median(ys[mid_sel] / xs[mid_sel]) / np.median(ys[hi_sel] / xs[hi_sel])))
        # réponse |H| par bande audio (bornes de l'analyseur), 0 dB = maximum de 300 à 2 700 Hz
        f = np.fft.fftfreq(NFFT_P, 1 / FS)
        hm = np.abs(H) ** 2
        ref_ok = den > den.max() * 10 ** (REF_MIN_DB / 10)
        band = (f >= 300) & (f <= 2700) & ref_ok
        ref_top = float(_db(hm[band].max())) if band.any() else None
        resp: list = []
        edges = list(bounds) + [bounds[-1] * 1.07]
        for lo_f, hi_f in zip(edges[:-1], edges[1:]):
            s = (f >= lo_f) & (f < hi_f) & ref_ok
            resp.append(None if ref_top is None or not s.any() else _r(float(_db(hm[s].mean())) - ref_top, 0.5))
        return {"state": "ok", "delay_ms": _r(self.delay * 1000, 0.1), "conf": _r(conf, 0.01), "df_hz": _r(df, 0.1),
                "sinad_db": _r(sinad), "comp_db": _r(comp), "resp_db": resp,
                "xy": {"bins": XY_BINS, "max": XY_MAX, "h": xy.T.flatten().tolist()}}


# ---------------------------------------------------------------- liaison passerelle -> module SDR
REF_MAGIC = b"ORSR"                # « ORSR », jeton (16 octets, celui du son du SDR), numéro (uint32), instant
REF_HEAD = struct.Struct("<Id")    # (float64, horloge monotone), puis 960 échantillons int16
REF_PACKET = len(REF_MAGIC) + 16 + REF_HEAD.size + 2 * FRAME


def pack_ref(token: bytes, seq: int, at: float, pcm: bytes) -> bytes:
    return REF_MAGIC + token + REF_HEAD.pack(seq % 2 ** 32, at) + pcm[:2 * FRAME]


def unpack_ref(token: bytes, data: bytes) -> tuple[int, float, bytes] | None:
    """Paquet de référence -> (numéro, instant, trame) ; None si la taille, la magie ou le jeton ne vont pas."""
    if len(data) != REF_PACKET or data[:4] != REF_MAGIC or not token or not hmac.compare_digest(data[4:20], token):
        return None
    seq, at = REF_HEAD.unpack_from(data, 20)
    if not math.isfinite(at):
        return None
    return seq, at, data[20 + REF_HEAD.size:]


class RefSender:
    """Côté passerelle : envoie une trame de référence au port publié par le module SDR (`port()`, None = rien).
    UDP local non bloquant : jamais d'attente ; un envoi impossible est perdu."""

    def __init__(self, token: bytes, port: Callable[[], int | None]) -> None:
        self.token, self.port = token, port
        self._sock: socket.socket | None = None

    def __call__(self, seq: int, at: float, pcm: bytes) -> None:
        p = self.port()
        if not isinstance(p, int) or isinstance(p, bool) or not 0 < p < 65536:
            return
        if self._sock is None:
            self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._sock.setblocking(False)
        self._sock.sendto(pack_ref(self.token, seq, at, pcm), ("127.0.0.1", p))


class RefReceiver:
    """Côté module SDR : port UDP local (choisi par le système, publié dans l'état), vidé sans attente."""

    def __init__(self, token: bytes) -> None:
        self.token = token
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 19)
        except OSError:
            pass
        self.sock.bind(("127.0.0.1", 0))
        self.sock.setblocking(False)
        self.port = self.sock.getsockname()[1]
        self.refused = 0

    def drain(self, limit: int = 200) -> list[tuple[int, float, bytes]]:
        out = []
        for _ in range(limit):
            try:
                data = self.sock.recv(REF_PACKET + 64)
            except (BlockingIOError, InterruptedError):
                break
            except OSError:                      # Windows : ICMP d'un envoi précédent, etc.
                break
            item = unpack_ref(self.token, data)
            if item is None:
                self.refused += 1
            else:
                out.append(item)
        return out

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


__all__ = ["Reference", "FRAME", "FS", "RefSender", "RefReceiver", "pack_ref", "unpack_ref"]
