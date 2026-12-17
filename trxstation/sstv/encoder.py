# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Image -> son SSTV (docs/sstv-cahier-des-charges.md § 6.1) : en-tête VIS puis les lignes, d'après la table des modes.

Phase continue (aucun saut de phase entre deux parties) ; chaque partie commence à l'échantillon le plus proche de son
instant exact (aucune erreur qui s'accumule le long de l'image). Sert au banc et aux essais du décodeur dans le lot
SS1a ; l'émission (lot SS2) l'utilisera à la cadence de la carte son du poste.
"""
from __future__ import annotations

import numpy as np

from .color import rgb_to_yuv
from .modes import BLACK_HZ, VIS_BIT_MS, VIS_LEADER, VIS_ONE_HZ, VIS_STOP, VIS_ZERO_HZ, WHITE_HZ, Mode, vis_bits


def channels(mode: Mode, rgb: np.ndarray) -> dict[str, np.ndarray]:
    """Valeurs 0..255 de chaque canal, une rangée par MOTIF (Y0 / Y1 / U / V moyennés sur les lignes du motif)."""
    if rgb.shape != (mode.height, mode.width, 3):
        raise ValueError(f"image {rgb.shape[1]} x {rgb.shape[0]} : {mode.label} demande {mode.width} x {mode.height}")
    n = mode.lines_per_unit
    out: dict[str, np.ndarray] = {}
    rgbf = rgb.astype(np.float64)
    if n == 1:
        out["R"], out["G"], out["B"] = rgbf[..., 0], rgbf[..., 1], rgbf[..., 2]
        out["Y"], out["U"], out["V"] = rgb_to_yuv(rgb)
    else:
        y, u, v = rgb_to_yuv(rgb)
        out["Y0"], out["Y1"] = y[0::2], y[1::2]
        out["U"] = (u[0::2] + u[1::2]) / 2
        out["V"] = (v[0::2] + v[1::2]) / 2
    return out


def frequencies(mode: Mode, rgb: np.ndarray) -> list[tuple[float, np.ndarray | float]]:
    """Suite de (durée_ms, fréquence) : fréquence fixe (float) ou une fréquence par pixel (tableau)."""
    ch = channels(mode, rgb)
    parts: list[tuple[float, np.ndarray | float]] = [(d, f) for d, f in VIS_LEADER]
    parts += [(VIS_BIT_MS, VIS_ONE_HZ if bit else VIS_ZERO_HZ) for bit in vis_bits(mode.vis)]
    parts.append(VIS_STOP)
    parts += [(dur, hz) for _k, dur, hz in mode.prefix]
    for k in range(mode.units):
        for kind, dur, what in mode.unit:
            if kind == "tone":
                parts.append((dur, what))
            else:
                values = np.clip(ch[what][k], 0, 255)
                parts.append((dur, BLACK_HZ + values * (WHITE_HZ - BLACK_HZ) / 255))
    return parts


def encode(mode: Mode, rgb: np.ndarray, rate: int = 48000, amplitude: float = 0.7) -> np.ndarray:
    """Son flottant (-amplitude..amplitude) de l'image complète, en-tête VIS compris."""
    parts = frequencies(mode, rgb)
    total_ms = sum(d for d, _ in parts)
    n = int(round(total_ms * rate / 1000))
    inst = np.empty(n, dtype=np.float64)
    t = 0.0
    for dur, f in parts:
        a, b = int(round(t * rate / 1000)), int(round((t + dur) * rate / 1000))
        if isinstance(f, np.ndarray):
            idx = ((np.arange(a, b) - t * rate / 1000) / (dur * rate / 1000) * len(f)).astype(int)
            inst[a:b] = f[np.clip(idx, 0, len(f) - 1)]
        else:
            inst[a:b] = f
        t += dur
    phase = 2 * np.pi * np.cumsum(inst) / rate
    return (amplitude * np.sin(phase)).astype(np.float32)
