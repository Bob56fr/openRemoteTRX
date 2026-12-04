# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""QSO probables : brouillons créés d'après les passages en émission (cahier § 4, décision v2 : interrupteur et
seuils réglables par l'opérateur ; valeurs par défaut à régler après essais réels).

Calcul PUR : on lui donne les débuts et fins d'émission (heure, fréquence, mode), il rend les brouillons ouverts,
mis à jour et fermés. Il ne lit ni ne commande le poste.

Règles (contrat docs/protocole-journal.md § 5) :
- un PASSAGE = une émission d'au moins `min_tx_s` ; plus courte (appui bref, essai) : ignorée ;
- passages « au même endroit » = fréquences à `freq_tol_hz` près et même mode ;
- un brouillon s'OUVRE au `min_passes`-ième passage au même endroit, chacun séparé du précédent par au moins
  `min_rx_s` de réception ; son heure de début = début du premier passage ;
- il se FERME après `close_after_s` sans émission au même endroit, ou dès une émission ailleurs (QSY) ;
- chaque passage suivant au même endroit le met à jour (heure de fin = fin du dernier passage).
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Thresholds:
    enabled: bool = True
    min_tx_s: float = 1.0
    min_passes: int = 2
    min_rx_s: float = 2.0
    freq_tol_hz: int = 500
    close_after_s: float = 600.0

    LIMITS = {"min_tx_s": (0.0, 30.0), "min_passes": (1, 10), "min_rx_s": (0.0, 60.0),
              "freq_tol_hz": (0, 5000), "close_after_s": (60.0, 3600.0)}

    def check(self) -> None:
        for name, (lo, hi) in self.LIMITS.items():
            v = getattr(self, name)
            if not lo <= v <= hi:
                raise ValueError(f"{name} = {v} hors de [{lo}, {hi}]")


@dataclass
class Draft:
    freq_hz: int
    mode: str
    time_on: float
    time_off: float
    passes: int


@dataclass
class _Spot:
    freq_hz: int
    mode: str
    first_start: float
    last_end: float
    passes: int
    draft: Draft | None = None


@dataclass
class Tracker:
    th: Thresholds = field(default_factory=Thresholds)
    _spot: _Spot | None = None
    _tx_start: tuple[float, int, str] | None = None

    def _here(self, freq_hz: int, mode: str) -> bool:
        s = self._spot
        return s is not None and s.mode == mode and abs(s.freq_hz - freq_hz) <= self.th.freq_tol_hz

    def _close(self) -> list[tuple[str, Draft]]:
        s, self._spot = self._spot, None
        return [("closed", s.draft)] if s and s.draft else []

    def tick(self, now: float) -> list[tuple[str, Draft]]:
        """Ferme le brouillon resté sans émission depuis `close_after_s` (appelé régulièrement)."""
        s = self._spot
        if s and self._tx_start is None and now - s.last_end >= self.th.close_after_s:
            return self._close()
        return []

    def tx_on(self, now: float, freq_hz: int, mode: str) -> list[tuple[str, Draft]]:
        if not self.th.enabled:
            return []
        events = self.tick(now)
        if self._spot and not self._here(freq_hz, mode):
            events += self._close()
        self._tx_start = (now, freq_hz, mode)
        return events

    def tx_off(self, now: float) -> list[tuple[str, Draft]]:
        if not self.th.enabled or self._tx_start is None:
            return []
        start, freq, mode = self._tx_start
        self._tx_start = None
        if now - start < self.th.min_tx_s:
            return []
        s = self._spot
        if s is None or not self._here(freq, mode):
            self._spot = _Spot(freq, mode, start, now, 1)
            s = self._spot
        else:
            if start - s.last_end < self.th.min_rx_s:   # pas de réception entre les deux : même passage
                s.last_end = now
            else:
                s.passes += 1
                s.last_end = now
        if s.draft is None and s.passes >= self.th.min_passes:
            s.draft = Draft(s.freq_hz, s.mode, s.first_start, s.last_end, s.passes)
            return [("opened", s.draft)]
        if s.draft is not None:
            s.draft.time_off, s.draft.passes = s.last_end, s.passes
            return [("updated", s.draft)]
        return []
