# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Son du SDR pour les VISITEURS (lot S1b-3, docs/sdr-cahier-des-charges.md § 13.3 et § 20).

- UN mélange fait par la station, commun à tous les visiteurs (pas de mélange par visiteur : processeur) : chaque
  trame reçue du poste n'est mêlée qu'une fois ; les visiteurs suivants reçoivent la trame déjà mêlée (cache des
  dernières trames, reconnues par l'OBJET reçu du poste : un visiteur un peu en retard ne fait pas avancer le SDR).
- Fermé par défaut (`[access] listeners_sdr = false`), réglé dans openRemoteTRX Console (menu des visiteurs) :
  oui / non et balance poste / SDR (`listeners_sdr_balance`, même formule que la page : `sdr.js balanceGains`).
- SEULEMENT quand la fréquence écoutée par le SDR est dans les `[[bands]]` de la station ; `listeners_outside_bands`
  n'y joue pas (bandes marines et correspondances privées jamais mêlées) ; fréquence inconnue : rien.
- Seulement quand le SDR est en marche : les visiteurs ne le réveillent pas de sa veille (sdr_use.py).
- Pendant TOUTE émission : son du SDR coupé (sdr_audio.py) ; les visiteurs entendent la voix de l'opérateur
  (listeners.py), jamais le SDR par-dessus.
- Le silence hors bandes du poste (`listener_muted`) ne coupe que la part du poste.
- Priorité TRX (lot S1b-4, `listeners_sdr_priority`) : SDR baissé de 12 dB (PRIORITY_GAIN, = sdr.js) tant que le
  squelch du POSTE est ouvert (`state.rig.dcd`) ; squelch non lu = sans effet.
Calculs purs ici : aucune dépendance à aiortc.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Callable

from .pcm import FRAME_BYTES, silence, to_bytes, to_samples

SILENCE = silence()
PRIORITY_GAIN = 0.25           # -12 dB (= sdr.js PRIORITY_GAIN, Sdrs.PRIORITY_GAIN)
CACHE = 12                      # trames déjà mêlées gardées (240 ms : écart toléré entre deux visiteurs)
EXTRA_NAME = "visiteurs"        # consommateur du son du SDR (SdrAudio.set_extra)


def balance_gains(balance: int) -> tuple[float, float]:
    """(gain du poste, gain du SDR) : -100 = poste seul, 0 = les deux à plein, +100 = SDR seul (= sdr.js)."""
    v = max(-100, min(100, int(balance))) / 100
    return (1 - v if v > 0 else 1.0), (1 + v if v < 0 else 1.0)


def mix(rx: bytes, sdr: bytes, g_rx: float, g_sdr: float) -> bytes:
    a, b = to_samples(rx), to_samples(sdr)
    n = min(len(a), len(b))
    for i in range(n):
        v = int(a[i] * g_rx + b[i] * g_sdr)
        a[i] = 32767 if v > 32767 else -32768 if v < -32768 else v
    return to_bytes(a)


class VisitorSdr:
    def __init__(self, audio, settings: Callable[[], object], in_bands: Callable[[int], bool],
                 sdr_state: Callable[[], dict | None], squelch_open: Callable[[], bool | None] | None = None) -> None:
        self.audio = audio                    # SdrAudio
        self.settings = settings              # () -> Access (relu sans redémarrer)
        self.in_bands = in_bands              # (Hz) -> bool : dans les [[bands]] de la station
        self.sdr_state = sdr_state            # () -> dernier état publié par le module SDR, ou None
        self.squelch_open = squelch_open      # () -> squelch du poste ouvert (dcd), None = non lu
        self._sub = audio.subscribe()
        self._sub.gain = 0.0                  # fermé au départ : fondu d'entrée à l'ouverture, jamais un bloc plein
        self._cache: deque = deque(maxlen=CACHE)    # (trame du poste, coupée hors bandes, trame mêlée)
        self.on = False
        self.reason = "off"
        self.frames = 0

    def check(self) -> tuple[bool, str]:
        """(mêlé, motif) : off | sdr_stopped | out_of_bands | on."""
        a = self.settings()
        if not getattr(a, "listeners_sdr", False):
            return False, "off"
        st = self.sdr_state() or {}
        if st.get("state") != "running":
            return False, "sdr_stopped"
        f = st.get("dfreq")
        if isinstance(f, bool) or not isinstance(f, int) or f <= 0 or not self.in_bands(f):
            return False, "out_of_bands"
        return True, "on"

    def _set(self, on: bool, reason: str) -> None:
        self.reason = reason
        if on != self.on:
            self.on = on
            self.audio.set_extra(EXTRA_NAME, on)

    def mix(self, rx: bytes, muted: bool) -> bytes:
        """Trame des visiteurs pour CETTE trame du poste (`muted` : part du poste coupée hors bandes)."""
        for frame, was_muted, out in self._cache:
            if frame is rx and was_muted == muted:
                return out
        base = SILENCE if muted else (rx if len(rx) == FRAME_BYTES else (rx + SILENCE)[:FRAME_BYTES])
        try:
            on, reason = self.check()
        except Exception:                      # réglage illisible : prudence, poste seul
            on, reason = False, "off"
        self._set(on, reason)
        sdr = self.audio.next_block(self._sub, on)
        if sdr == SILENCE:                     # rien à mêler (fermé, émission, manque) ; fondu de sortie mêlé
            out = base
        else:
            a = self.settings()
            g_rx, g_sdr = balance_gains(getattr(a, "listeners_sdr_balance", 0))
            if getattr(a, "listeners_sdr_priority", False) and self._squelch() is True:
                g_sdr *= PRIORITY_GAIN
            out = mix(base, sdr, g_rx, g_sdr)
            self.frames += 1
        self._cache.append((rx, muted, out))
        return out

    def _squelch(self) -> bool | None:
        try:
            return self.squelch_open() if self.squelch_open is not None else None
        except Exception:
            return None

    def idle(self) -> None:
        """Plus aucun visiteur : le SDR n'a plus à démoduler pour eux."""
        self._cache.clear()
        self._set(False, self.reason)

    def close(self) -> None:
        self.idle()
        self.audio.unsubscribe(self._sub)

    def status(self) -> dict:
        return {"on": self.on, "reason": self.reason}
