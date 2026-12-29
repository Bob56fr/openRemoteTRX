# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Arbitre du SDR (diffusion avec analyse du signal, lot AN1 ; docs/analyseur-signal-cahier-des-charges.md § 6).

La passerelle sait à tout instant QUI utilise le SDR de la station :
- les opérateurs qui affichent sa rubrique (`sdr_view`) ou l'écoutent (`sdr_listen`) ;
- la PRISE exclusive d'une diffusion dont la source est le SDR (propriétaire, motif, depuis quand).

Règles :
- Le SDR est LIBRE quand personne d'autre que le demandeur ne l'utilise ; sinon la prise est refusée en disant qui
  l'utilise (`diffusion_sdr_busy`).
- Pendant une prise, tout autre usage est refusé (`sdr_busy`) : écoute, waterfall, réglage. Le PROPRIÉTAIRE garde sa
  rubrique ; en réception « libre », il règle le SDR par ses commandes habituelles ; en « suivre le TRX », c'est la
  passerelle qui le règle (ses réglages à lui sont refusés).
- La prise est rendue à la fin de la diffusion, quelle qu'en soit la cause ; rien ne la garde après une relance de la
  passerelle (en mémoire seulement).
- « Suivre le TRX » : le SDR écoute la fréquence et le mode du poste, son CENTRE décalé de FOLLOW_OFFSET_HZ (essai AN0 :
  une porteuse au centre d'un SDR à FI nulle est déformée par la correction de continue).
Le SDR ne parle jamais au poste : la fréquence du TRX est LUE dans l'état de la passerelle.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Iterable

log = logging.getLogger(__name__)

FOLLOW_OFFSET_HZ = 25_000        # centre du SDR décalé de la fréquence écoutée (AN0 : au moins 10 kHz)
FOLLOW_TICK_S = 0.5
# mode du poste (Hamlib) -> mode de démodulation du SDR (sdr/service.py MODES)
SDR_MODE_OF = {"USB": "USB", "LSB": "LSB", "PKTUSB": "USB", "PKTLSB": "LSB", "RTTY": "LSB", "RTTYR": "USB",
               "CW": "CW", "CWR": "CW", "AM": "AM", "SAM": "AM", "AMS": "AM", "PKTAM": "AM",
               "FM": "NFM", "FMN": "NFM", "PKTFM": "NFM", "WFM": "NFM"}
PURPOSE_DIFFUSION = "diffusion"
PURPOSE_CALIB = "etalonnage"     # étalonnage du SDR depuis la page (lot AN2b)
CALIB_LEASE_S = 600.0            # prise « étalonnage » rendue d'elle-même après 10 min sans épreuve
TAKE_GRACE_S = 10.0              # une prise de moins de 10 s n'est pas rendue faute de diffusion (lancement en cours)


class SdrBusy(Exception):
    """Le SDR est utilisé par quelqu'un d'autre : `who` (pseudo ou client) et `what` (écoute, rubrique, diffusion)."""

    def __init__(self, who: str, what: str) -> None:
        super().__init__(f"SDR utilisé par {who} : {what}")
        self.who, self.what = who, what


def sdr_mode(trx_mode: str | None) -> str:
    """Mode de démodulation du SDR pour un mode du poste ; inconnu : USB (réception seule, sans conséquence)."""
    return SDR_MODE_OF.get(str(trx_mode or "").upper(), "USB")


def follow_settings(freq_hz: int, trx_mode: str | None) -> dict:
    """Réglages du SDR pour écouter le poste : fréquence écoutée = celle du poste, centre décalé, même mode."""
    return {"center_hz": int(freq_hz) + FOLLOW_OFFSET_HZ, "dfreq_hz": int(freq_hz), "mode": sdr_mode(trx_mode)}


class SdrArbiter:
    def __init__(self, sessions: Callable[[], Iterable], pseudo: Callable[[str], str] | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self.sessions = sessions                  # () -> sessions de contrôle ouvertes
        self.pseudo = pseudo                      # client_id -> pseudo affichable (accès), sinon le client_id
        self.clock = clock
        self.owner: dict | None = None            # {"client", "who", "purpose", "since", "follow"}

    def _who(self, client_id: str) -> str:
        if self.pseudo is not None:
            try:
                return str(self.pseudo(client_id) or client_id)[:32]
            except Exception:
                pass
        return str(client_id)[:32]

    def users(self) -> list[dict]:
        """Opérateurs qui utilisent le SDR (rubrique, écoute) ; jamais les visiteurs."""
        out = []
        for s in list(self.sessions()):
            if getattr(s, "listener", True):
                continue
            listen, view = bool(getattr(s, "sdr_listen", False)), bool(getattr(s, "sdr_view", False))
            if listen or view:
                cid = str(getattr(s, "client_id", "?"))
                out.append({"client": cid, "who": self._who(cid), "what": "listen" if listen else "view"})
        return out

    @property
    def held(self) -> bool:
        return self.owner is not None

    def owned_by(self, client_id: str) -> bool:
        return self.owner is not None and self.owner["client"] == client_id

    def blocks(self, client_id: str) -> bool:
        """Vrai si CE client ne peut pas utiliser le SDR (pris par un autre)."""
        return self.owner is not None and self.owner["client"] != client_id

    def take(self, client_id: str, purpose: str = PURPOSE_DIFFUSION, follow: bool = True,
             lease_s: float | None = None) -> None:
        """Prise exclusive ; SdrBusy si le SDR est déjà pris ou utilisé par un AUTRE opérateur."""
        if self.owner is not None:
            raise SdrBusy(self.owner["who"], self.owner["purpose"])
        for u in self.users():
            if u["client"] != client_id:
                raise SdrBusy(u["who"], u["what"])
        self.owner = {"client": client_id, "who": self._who(client_id), "purpose": purpose,
                      "since": int(self.clock()), "since_f": self.clock(), "follow": bool(follow),
                      "lease_until": None if lease_s is None else self.clock() + lease_s}
        log.info("SDR pris par %s (%s, %s)", self.owner["who"], purpose, "suit le TRX" if follow else "réglage libre")

    def release_if_idle(self, grace_s: float = TAKE_GRACE_S) -> bool:
        """Aucune diffusion en cours (vu par la passerelle) : prise rendue, sauf si elle date de moins de grace_s (la
        diffusion est en train de démarrer)."""
        if self.owner is None or self.owner["purpose"] != PURPOSE_DIFFUSION \
                or self.clock() - self.owner["since_f"] < grace_s:
            return False                           # une prise d'étalonnage ne dépend pas de la diffusion
        return self.release("plus de diffusion")

    def touch(self, client_id: str, lease_s: float = CALIB_LEASE_S) -> None:
        """Bail de la prise prolongé (une épreuve d'étalonnage vient d'être demandée)."""
        if self.owned_by(client_id) and self.owner.get("lease_until") is not None:
            self.owner["lease_until"] = self.clock() + lease_s

    def expire(self) -> bool:
        """Prise à bail échue (page fermée sans « Terminer », oubli) : rendue."""
        lease = self.owner.get("lease_until") if self.owner is not None else None
        if lease is not None and self.clock() >= lease:
            return self.release("bail échu")
        return False

    def release(self, reason: str = "") -> bool:
        if self.owner is None:
            return False
        log.info("SDR rendu par %s%s", self.owner["who"], f" ({reason})" if reason else "")
        self.owner = None
        return True

    def snapshot(self) -> dict:
        """state.sdr_use des opérateurs : qui utilise le SDR (jamais de secret)."""
        users = [{"who": u["who"], "what": u["what"]} for u in self.users()]
        owner = None if self.owner is None else {k: self.owner[k] for k in ("who", "purpose", "since", "follow")}
        return {"free": self.owner is None and not users, "owner": owner, "users": users}


class Follower:
    """Pendant une prise « suivre le TRX » : le SDR suit la fréquence et le mode du poste (lus, jamais écrits)."""

    def __init__(self, arbiter: SdrArbiter, trx: Callable[[], tuple[int | None, str | None]],
                 call: Callable[[dict], Awaitable]) -> None:
        self.arbiter, self.trx, self.call = arbiter, trx, call
        self.applied: dict | None = None
        self.refused: dict | None = None

    async def tick(self) -> bool:
        """Un passage : vrai si de nouveaux réglages ont été envoyés au module."""
        self.arbiter.expire()                      # prise d'étalonnage oubliée : rendue après son bail
        owner = self.arbiter.owner
        if owner is None or not owner.get("follow"):
            self.applied = None
            return False
        freq, mode = self.trx()
        if not isinstance(freq, int) or isinstance(freq, bool) or freq <= 0:
            return False                           # fréquence du poste inconnue : on garde le dernier réglage
        wanted = follow_settings(freq, mode)
        if wanted == self.applied:
            return False
        try:
            await self.call({"action": "set", "args": wanted})
        except Exception as exc:                   # module absent ou réglage refusé : redit au prochain passage
            if wanted != self.refused:             # journalisé une fois par réglage refusé
                log.info("SDR : réglage « suivre le TRX » non appliqué : %s", exc)
            self.refused = wanted
            return False
        self.refused = None
        self.applied = wanted
        return True


async def run_follow(follower: Follower, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await follower.tick()
        except Exception as exc:                   # jamais d'arrêt de la tâche : redit au passage suivant
            log.info("SDR : suivi du TRX : %s", exc)
        try:
            await asyncio.wait_for(stop.wait(), FOLLOW_TICK_S)
        except asyncio.TimeoutError:
            pass


PROBE_WATCH_S = 60.0
BAD_PROBES = ("taken", "absent")


class ProbeWatch:
    """Alerte sur le téléphone quand le module SDR voit, en veille, son SDR pris par un autre programme ou débranché
    (état « probe » du module, sdr/service.py check_device ; ORT-6009). Une alerte par épisode ; rien d'autre."""

    def __init__(self, call: Callable[[dict], Awaitable], alert: Callable[..., object] | None) -> None:
        self.call, self.alert = call, alert
        self.last: str | None = None

    async def tick(self) -> bool:
        """Un passage : vrai si une alerte est partie."""
        try:
            st = await self.call({"action": "state"})
        except Exception:                          # module absent ou relancé : rien d'affirmé
            return False
        probe = (st or {}).get("probe") if isinstance(st, dict) else None
        state = probe.get("state") if isinstance(probe, dict) else None
        if state not in ("ok", "taken", "absent"):
            return False                           # inconnu : on garde le dernier état connu
        before, self.last = self.last, state
        if state in BAD_PROBES and before not in BAD_PROBES and self.alert is not None:
            try:
                self.alert(_ORT_6009(), key="sdr_probe", serial=str(st.get("serial") or "?"),
                           holder=str(probe.get("holder") or "?"))
            except Exception as exc:               # une alerte ratée ne gêne rien
                log.info("alerte SDR pris non envoyée : %s", exc)
                return False
            return True
        return False


def _ORT_6009() -> str:
    from ..errors import codes
    return codes.ORT_6009


async def run_probe_watch(watch: ProbeWatch, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await watch.tick()
        except Exception as exc:
            log.info("surveillance du SDR : %s", exc)
        try:
            await asyncio.wait_for(stop.wait(), PROBE_WATCH_S)
        except asyncio.TimeoutError:
            pass
