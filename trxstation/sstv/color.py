# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Couleurs des modes SSTV à luminance et différences de couleur (Robot, PD) : YUV « studio » de la recommandation
UIT-R BT.601 (Y 16 à 235, U et V 16 à 240 autour de 128), comme les programmes SSTV courants."""
from __future__ import annotations

import numpy as np


def rgb_to_yuv(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    r, g, b = (rgb[..., i].astype(np.float64) for i in range(3))
    y = 16 + (65.738 * r + 129.057 * g + 25.064 * b) / 256
    u = 128 + (-37.945 * r - 74.494 * g + 112.439 * b) / 256
    v = 128 + (112.439 * r - 94.154 * g - 18.285 * b) / 256
    return y, u, v


def yuv_to_rgb(y: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    y, u, v = (np.asarray(a, dtype=np.float64) for a in (y, u, v))
    yy = 1.164 * (y - 16)
    r = yy + 1.596 * (v - 128)
    g = yy - 0.813 * (v - 128) - 0.391 * (u - 128)
    b = yy + 2.018 * (u - 128)
    return np.clip(np.stack([r, g, b], axis=-1), 0, 255).round().astype(np.uint8)
