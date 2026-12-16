# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Bande d'une seconde d'émission et famille du navigateur, pour les statistiques d'usage.

Recopie EXACTE du contrat des échanges (dépôt openRemoteTRX-stats, `docs/contrat.md` § 1.1 et § 1.3, décisions de
l'utilisateur du 2026-12-15) : le service du VPS refuse une trame dont les cases ne sont pas exactement celles-ci.
Limites en MHz, bornes comprises. Rien ici ne sert à autoriser ou refuser une émission (les bandes autorisées restent
celles de `station.toml`) : ce n'est qu'un rangement pour les comptes.
"""
from __future__ import annotations

# (case, [(début MHz, fin MHz), ...]) dans l'ordre du contrat
_BANDS_MHZ: tuple[tuple[str, tuple[tuple[float, float], ...]], ...] = (
    ("160m", ((1.800, 2.000),)),
    ("80m", ((3.500, 4.000),)),
    ("60m", ((5.250, 5.450),)),
    ("40m", ((7.000, 7.300),)),
    ("30m", ((10.100, 10.150),)),
    ("20m", ((14.000, 14.350),)),
    ("17m", ((18.068, 18.168),)),
    ("15m", ((21.000, 21.450),)),
    ("12m", ((24.890, 24.990),)),
    ("10m", ((28.000, 29.700),)),
    ("6m", ((50.000, 54.000),)),
    ("4m", ((70.000, 70.500),)),
    ("2m", ((144.000, 148.000),)),
    ("70cm", ((420.000, 450.000),)),
    ("23cm", ((1240.000, 1300.000),)),
    ("11m", ((26.000, 27.999),)),
    ("45m", ((6.500, 6.999),)),
    ("85m", ((3.400, 3.499),)),
    ("autre_ham", ((0.1357, 0.1378), (0.472, 0.479), (40.0, 40.7), (222.0, 225.0), (902.0, 928.0),
                   (2300.0, 2450.0), (3300.0, 3500.0), (5650.0, 5925.0), (10000.0, 10500.0))),
)
BANDS: tuple[str, ...] = tuple(name for name, _ in _BANDS_MHZ) + ("autre",)
_EDGES_HZ = tuple((name, tuple((round(lo * 1e6), round(hi * 1e6)) for lo, hi in ranges)) for name, ranges in _BANDS_MHZ)

BROWSERS: tuple[str, ...] = ("chrome", "edge", "firefox", "safari", "samsung", "opera", "autre")
# Premier motif trouvé dans l'en-tête User-Agent (contrat § 1.1) ; l'ordre compte (Edge et Opera disent aussi Chrome)
_BROWSER_MARKS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("edge", ("Edg/", "EdgA/", "EdgiOS/")),
    ("opera", ("OPR/", "OPT/")),
    ("samsung", ("SamsungBrowser/",)),
    ("firefox", ("Firefox/", "FxiOS/")),
    ("chrome", ("Chrome/", "CriOS/", "Chromium/")),
    ("safari", ("Safari/",)),
)


def band_of(hz: int | float | None) -> str:
    """Case de la fréquence PORTEUSE `hz` (Hz) ; « autre » si elle n'est dans aucune bande listée ou inconnue."""
    if hz is None:
        return "autre"
    try:
        f = round(float(hz))
    except (TypeError, ValueError, OverflowError):
        return "autre"
    for name, ranges in _EDGES_HZ:
        for lo, hi in ranges:
            if lo <= f <= hi:
                return name
    return "autre"


def browser_family(user_agent: str | None) -> str:
    """Famille du navigateur d'après l'en-tête User-Agent ; seule la famille est gardée, jamais l'en-tête."""
    text = user_agent if isinstance(user_agent, str) else ""
    for family, marks in _BROWSER_MARKS:
        if any(mark in text for mark in marks):
            return family
    return "autre"
