# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Locator Maidenhead : validité, centre du carré, distance et azimut depuis la station.

Même centre du carré que trxstation/freedv/activity.py (4 ou 6 caractères ; 8 acceptés, ramenés à 6). Distance
sur une sphère de 6371 km, arrondie au km ; azimut vrai (0 = nord, sens horaire), arrondi au degré.
"""
from __future__ import annotations

import math
import re

_GRID = re.compile(r"^[A-R]{2}[0-9]{2}([A-X]{2}([0-9]{2})?)?$")
EARTH_KM = 6371.0


def normalize_locator(grid: str) -> str:
    """« in88gs » -> « IN88gs » (forme d'usage : paires majuscules, sous-carré minuscule) ; "" si illisible."""
    g = str(grid or "").strip()
    if not _GRID.match(g.upper()):
        return ""
    g = g.upper()
    return g[:4] + g[4:6].lower() + g[6:8]


def valid_locator(grid: str) -> bool:
    return bool(normalize_locator(grid))


def locator_latlon(grid: str) -> tuple[float, float] | None:
    """Centre du carré (4 ou 6 caractères ; au-delà, les 6 premiers), en degrés ; None s'il est illisible."""
    g = normalize_locator(grid).upper()[:6]
    if not g:
        return None
    lon = (ord(g[0]) - 65) * 20 - 180 + int(g[2]) * 2 + 1
    lat = (ord(g[1]) - 65) * 10 - 90 + int(g[3]) + 0.5
    if len(g) == 6:
        lon += (ord(g[4]) - 65) / 12 - 1 + 1 / 24
        lat += (ord(g[5]) - 65) / 24 - 0.5 + 1 / 48
    return lat, lon


def distance_km(a: str, b: str) -> int | None:
    pa, pb = locator_latlon(a), locator_latlon(b)
    if pa is None or pb is None:
        return None
    p1, p2, dl = math.radians(pa[0]), math.radians(pb[0]), math.radians(pb[1] - pa[1])
    c = math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(dl)
    return round(EARTH_KM * math.acos(max(-1.0, min(1.0, c))))


def azimuth_deg(a: str, b: str) -> int | None:
    """Azimut de b vu depuis a (0 à 359) ; None si un locator est illisible ou si les deux carrés sont confondus."""
    pa, pb = locator_latlon(a), locator_latlon(b)
    if pa is None or pb is None or pa == pb:
        return None
    p1, p2, dl = math.radians(pa[0]), math.radians(pb[0]), math.radians(pb[1] - pa[1])
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return round(math.degrees(math.atan2(y, x))) % 360
