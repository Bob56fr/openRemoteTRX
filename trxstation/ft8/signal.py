# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Son des créneaux FT8 (lot W1a) : créneaux UTC, passage de 48 à 12 kHz, WAV, SNR estimé.

Convention de WSJT-X pour le SNR : puissance du signal rapportée à celle du bruit dans 2 500 Hz. ft8_lib n'en
calcule pas : `estimate_snr` la mesure sur le son du créneau (8 tonalités à 6,25 Hz d'écart, symboles de 0,16 s),
le bruit étant pris comme un BAS percentile des cases de 200 à 2 900 Hz (une bande chargée ne le gonfle pas).
"""
from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np

RATE = 12000                             # Hz : son des décodeurs
SLOT_S = 15.0
SLOT_SAMPLES = int(SLOT_S * RATE)
NOMINAL_START_S = 0.5                    # une émission FT8 commence 0,5 s après le début du créneau (DT = 0)
SYMBOL_S = 0.16
TONE_HZ = 6.25
TONES = 8
SIGNAL_S = 79 * SYMBOL_S                 # 12,64 s
REF_BW_HZ = 2500.0                       # largeur de référence du SNR de WSJT-X
NOISE_PERCENTILE = 30.0
NOISE_WINDOW_HZ = 300.0                  # bruit estimé de chaque côté du signal (étape 591 : bord du filtre du poste)


def slot_start(t: float) -> float:
    """Début (heure Unix) du créneau de 15 s qui contient `t`."""
    return math.floor(t / SLOT_S) * SLOT_S


def slot_parity(t: float) -> int:
    """0 = créneau pair (:00, :30), 1 = impair (:15, :45)."""
    return int(slot_start(t) // SLOT_S) % 2


def slot_name(t: float) -> str:
    """Nom de fichier horodaté d'un créneau, en UTC (AAMMJJ_HHMMSS, celui de WSJT-X)."""
    import time as _time
    return _time.strftime("%y%m%d_%H%M%S", _time.gmtime(slot_start(t)))


def _lowpass_taps(n: int = 127, cutoff: float = 0.1) -> np.ndarray:
    """Passe-bas à fenêtre de Blackman ; `cutoff` en fraction de la fréquence d'échantillonnage d'ENTRÉE."""
    k = np.arange(n) - (n - 1) / 2
    h = np.sinc(2 * cutoff * k) * np.blackman(n)
    return h / h.sum()


_TAPS_48_TO_12 = _lowpass_taps(127, 4800.0 / 48000.0)


def decimate_48k(x: np.ndarray) -> np.ndarray:
    """48 kHz -> 12 kHz (filtre à 4,8 kHz puis un échantillon sur quatre), même durée."""
    y = np.convolve(np.asarray(x, dtype=np.float64), _TAPS_48_TO_12, mode="same")
    return y[::4].astype(np.float32)


def read_wav(path: Path) -> np.ndarray:
    """WAV mono 16 bits, 12 ou 48 kHz -> son à 12 kHz en flottants (-1 à 1)."""
    with wave.open(str(path), "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(f"{path} : WAV mono 16 bits attendu")
        rate = w.getframerate()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
    if rate == RATE:
        return data
    if rate == 4 * RATE:
        return decimate_48k(data)
    raise ValueError(f"{path} : {rate} Hz (12 ou 48 kHz attendus)")


def write_wav(path: Path, x: np.ndarray, rate: int = RATE) -> None:
    """Son flottant (-1 à 1, écrêté au-delà) -> WAV mono 16 bits, sans autre bloc que fmt et data (ft8_lib)."""
    pcm = np.clip(np.round(np.asarray(x, dtype=np.float64) * 32767.0), -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


def noise_power_for(snr_db: float, signal_power: float) -> float:
    """Variance d'un bruit blanc (0 à RATE/2) qui donne `snr_db` dans 2 500 Hz pour un signal de cette puissance."""
    return signal_power * (RATE / 2) / (REF_BW_HZ * 10 ** (snr_db / 10))


def signal_power_for(snr_db: float, noise_var: float) -> float:
    """Puissance d'un signal qui donne `snr_db` dans 2 500 Hz au-dessus d'un bruit blanc de variance `noise_var`."""
    return noise_var * REF_BW_HZ / (RATE / 2) * 10 ** (snr_db / 10)


def _spectrogram(x: np.ndarray) -> np.ndarray:
    """Puissance [trame, case] : trames de 0,16 s (cases de 6,25 Hz), pas de 0,08 s, fenêtre de Hann."""
    n = int(SYMBOL_S * RATE)
    hop = n // 2
    if len(x) < n:
        x = np.pad(x, (0, n - len(x)))
    count = 1 + (len(x) - n) // hop
    idx = np.arange(n)[None, :] + hop * np.arange(count)[:, None]
    frames = x[idx] * np.hanning(n)[None, :]
    return np.abs(np.fft.rfft(frames, axis=1)) ** 2


def estimate_snr(x: np.ndarray, freq_hz: float, dt_s: float) -> float | None:
    """SNR (dB dans 2 500 Hz) d'un signal FT8 décodé à `freq_hz` (tonalité 0) et `dt_s` (convention WSJT-X) dans le
    son `x` d'un créneau (12 kHz) ; None si le signal sort du fichier ou si le bruit est nul."""
    p = _spectrogram(np.asarray(x, dtype=np.float64))
    hop_s = SYMBOL_S / 2
    start = NOMINAL_START_S + dt_s
    t0 = int(math.ceil(start / hop_s))
    t1 = int(math.floor((start + SIGNAL_S - SYMBOL_S) / hop_s))
    t0, t1 = max(t0, 0), min(t1, p.shape[0] - 1)
    if t1 - t0 < 10:
        return None
    b0 = int(round(freq_hz / TONE_HZ))
    lo, hi = b0 - 1, b0 + TONES + 1                      # tonalités 0 à 7, plus une case de chaque côté
    band_lo, band_hi = int(200 / TONE_HZ), int(2900 / TONE_HZ)
    if lo < 0 or hi > p.shape[1]:
        return None
    mean = p.mean(axis=0)                                # puissance moyenne de chaque case sur le créneau
    # Bruit LOCAL (étape 591) : cases voisines du signal, de part et d'autre, dans la bande utile. Sur toute la bande,
    # le bruit était surestimé près du bord du filtre du poste (au-dessus de 2,6 kHz sur l'IC-7300MK2 en PKTUSB) :
    # signal moins bruit négatif, SNR en butée à -40 dB (essai réel du 2026-12-27).
    width = int(NOISE_WINDOW_HZ / TONE_HZ)
    near = np.concatenate((mean[max(band_lo, lo - width):max(band_lo, lo)],
                           mean[min(band_hi, hi):min(band_hi, hi + width)]))
    if len(near) < width // 2:
        near = mean[band_lo:band_hi]
    noise_bin = float(np.percentile(near, NOISE_PERCENTILE))
    if noise_bin <= 0:
        return None
    signal = float(p[t0:t1 + 1, lo:hi].mean(axis=0).sum()) - noise_bin * (hi - lo)
    noise_ref = noise_bin / TONE_HZ * REF_BW_HZ
    if signal <= noise_ref * 1e-4:
        return None                                      # SNR non mesurable : rien plutôt qu'une butée trompeuse
    return round(10 * math.log10(signal / noise_ref), 1)
