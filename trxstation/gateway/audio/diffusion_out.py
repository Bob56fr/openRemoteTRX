# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Son de la diffusion en direct : la passerelle le donne au module « diffusion » (docs/diffusion-cahier-des-charges.md
§ 3, lot D1b). L'inverse du son du SDR (sdr_audio.py).

- Le MÊME son que celui des visiteurs (`ListenerMix` : son du poste, voix de l'opérateur pendant ses émissions). Hors
  des [[bands]] : silence pour les auditeurs, sauf `[diffusion] outside_bands = true` (décision de l'utilisateur du
  2026-11-17 : l'opérateur décide ; même principe que les visiteurs, réglage indépendant).
- Voix émise : seulement si l'opérateur l'a demandé au lancement (option `voice`) ; sinon SILENCE pendant TOUTE
  émission (client, micro du poste, SELCALL, TOS). Décidé ICI, sur l'état du PTT de la passerelle.
- Rien n'est envoyé hors diffusion : la passerelle demande l'état du module toutes les 2 s.
- Station surchargée (même garde que les visiteurs) : la passerelle arrête la diffusion (cause « overload »).
- SOURCE « sdr » (diffusion avec analyse du signal, lot AN1) : le son démodulé du SDR remplace celui du poste (même
  cadence de 20 ms) ; coupé pendant toute émission comme pour les opérateurs (sdr_audio.py) ; aucun silence hors bandes
  (décision de l'utilisateur du 2026-12-13 : l'opérateur est responsable) ; fréquence et mode du SDR dans les infos.
  À la fin de la diffusion, quelle qu'en soit la cause, `on_end` rend la prise du SDR (sdr_owner.py).
- ANALYSE DU SIGNAL (lot AN3b, mode B) : diffusion depuis le SDR lancée avec `analysis` -> la passerelle demande au
  module SDR l'action « analyse » (redite toutes les 5 s : module relancé), relaie chaque résultat (ORSX reçu par
  sdr_audio.py) au module « diffusion » en « ORDX », met l'analyse en PAUSE pendant toute émission (reprise 0,5 s après
  le retour en réception, comme le son) et l'arrête à la fin de la diffusion. Décidé ICI : jamais d'attente du module.
- MODE A « Mon émission » (lot AN5a) : au lieu de la pause, la passerelle dit au module SDR chaque passage en émission
  et en réception (« tx », sur SON état PTT, aussitôt, sans attendre de réponse ; redit toutes les 5 s) ; le module
  règle SON récepteur (gain d'émission de l'étalonnage) et mesure après la garde. Rien ici ne retarde ni ne touche
  « T 1 » / « T 0 » : un module gelé, lent ou absent ne change rien à l'émission. Le son du SDR pendant l'émission
  (l'émission démodulée) part dans la diffusion seulement si l'opérateur a demandé sa voix (`voice`), garde passée.
- RÉFÉRENCE DU MODE A (lot AN5b) : pendant l'émission, chaque trame ÉCRITE vers le poste (après la porte d'émission)
  est copiée au module SDR avec son numéro et l'instant de l'écriture (`send_ref`, UDP local non bloquant, jeton du
  module SDR) ; rien en réception, rien en mode B, rien hors analyse. Une erreur d'envoi est ignorée.
Le module ne peut rien demander d'autre : il n'a aucun droit sur le poste.
"""
from __future__ import annotations

import array
import asyncio
import logging
import math
import socket
import time
from collections.abc import Awaitable, Callable

from ...diffusion import audio as au
from ...errors import codes
from ...i18n.text import Text
from .listeners import ListenerMix

log = logging.getLogger("trx.diffusion.out")

POLL_S = 2.0
INFO_EVERY = 10                                    # infos du poste (S-mètre, voyants) : toutes les 10 trames = 200 ms
ANALYSIS_REASSERT = 250                            # analyse redemandée au module SDR toutes les 250 trames = 5 s
ANALYSIS_RELEASE_S = 0.5                           # reprise de l'analyse après le retour en réception
# Alerte de fin (ntfy) : cause d'arrêt en clair (mêmes causes que le module, docs/protocole.md § 20)
STOP_TEXTS = {"operator": "arrêt par un opérateur", "duration": "fin de la durée", "overload": "station surchargée",
              "gateway_restart": "passerelle relancée", "auth": "source refusée", "disabled": "fonction mise hors service",
              "station_stop": "arrêt de la station"}


def _duration(seconds: float) -> str:
    m = int(max(seconds, 0) // 60)
    return f"{m // 60} h {m % 60:02d} min" if m >= 60 else f"{m} min"


class DiffusionOut:
    def __init__(self, port: int, token: bytes, hub, tap, transmitting: Callable[[], bool],
                 call: Callable[[dict], Awaitable], overloaded: Callable[[], bool] = lambda: False,
                 muted: Callable[[], bool] | None = None, alert: Callable[..., None] | None = None,
                 info: Callable[[float], dict] | None = None, sdr_audio=None,
                 sdr_info: Callable[[], dict | None] | None = None, on_end: Callable[[], None] | None = None,
                 sdr_call: Callable[[dict], Awaitable] | None = None,
                 send_ref: Callable[[int, float, bytes], None] | None = None, clock=time.monotonic) -> None:
        self.port, self.token, self.hub, self.tap = port, token, hub, tap
        self.transmitting = transmitting          # () -> bool : émission en cours (n'importe laquelle)
        self.call = call                          # (data) -> coroutine : commande vers le module
        self.overloaded = overloaded              # () -> bool : garde de surcharge des visiteurs déclenchée
        self.muted = muted                        # () -> bool : réception hors bandes (et non permise) : silence
        self.alert = alert                        # Notifier.alert : ntfy au début et à la fin d'une diffusion (§ 8)
        self.info = info                          # (niveau du son reçu en dBFS) -> infos du poste (diffusion/rigview)
        self.sdr_audio = sdr_audio                # SdrAudio : son du SDR (source « sdr »), ou None sans module SDR
        self.sdr_info = sdr_info                  # () -> {"f": Hz, "m": mode} du SDR écouté, ou None
        self.on_end = on_end                      # () -> None : aucune diffusion en cours (prise du SDR rendue)
        self.sdr_call = sdr_call                  # (data) -> coroutine : commande vers le module SDR (analyse, AN3b)
        self.send_ref = send_ref                  # (numéro, instant, trame) -> None : référence du mode A (AN5b)
        self.ref_sent = 0
        self._ref_seq = 0
        self.clock = clock
        self.analysis: dict | None = None         # {"masks", "snr_min_db", "narrow", "mode", "montage"} ou None
        self.analysis_tx: bool | None = None      # mode A : dernier état « tx » dit au module SDR
        self._tx_since: float | None = None       # mode A : début de l'émission en cours (son de l'émission démodulée)
        self.tx_guard_s = 0.15                    # mode A : garde de l'étalonnage (son de l'émission après elle)
        self.analysis_paused = False
        self.analysis_relayed = 0
        self._rx_since = -1e9                     # retour en réception (reprise de l'analyse 0,5 s après)
        self._sock: socket.socket | None = None
        self.source = "trx"
        self.rms_db = -120.0
        self.voice = False
        self.packets = 0
        self.status: dict | None = None           # dernier état du module (state.diffusion des opérateurs)
        self._feed: asyncio.Task | None = None

    async def poll(self) -> None:
        """Un tour : état du module, arrêt en surcharge, envoi du son ouvert ou fermé."""
        try:
            status = await self.call({"action": "status"})
        except Exception:                          # module absent, relancé ou lent : on n'envoie rien
            status = None
        before = self.status
        self.status = status if isinstance(status, dict) else None
        active = isinstance(status, dict) and status.get("active") is True
        self._announce(before, self.status)
        if isinstance(status, dict) and not active and self.on_end is not None:
            self._end()                            # pas de diffusion : prise du SDR rendue (l'arbitre garde un délai de
                                                   # grâce pour une prise en cours de lancement) ; module muet : rien
        if active and self.overloaded():
            try:
                await self.call({"action": "stop", "args": {"cause": "overload"}})
            except Exception:
                pass
            active = False
        self.voice = active and status.get("voice") is True
        if active and self._feed is None:
            self.source = "sdr" if status.get("source") == "sdr" else "trx"
            self.analysis = analysis_args(status.get("analysis")) \
                if self.source == "sdr" and self.sdr_call is not None else None
            a = status.get("analysis")
            g = a.get("guard_ms") if isinstance(a, dict) else None
            self.tx_guard_s = min(max(float(g), 50.0), 2000.0) / 1000 if isinstance(g, (int, float)) and not isinstance(g, bool) else 0.15
            self._feed = asyncio.ensure_future(self._feed_loop())
        elif not active and self._feed is not None:
            await self.close_feed()

    def _end(self) -> None:
        try:
            self.on_end()
        except Exception:                          # rendre la prise ne doit jamais gêner la diffusion suivante
            log.info("fin de diffusion : prise du SDR non rendue")

    def _announce(self, before: dict | None, now: dict | None) -> None:
        """Alerte ntfy quand une diffusion commence ou s'arrête (vu d'un tour à l'autre ; module muet = rien)."""
        if self.alert is None or now is None:
            return
        was, is_ = bool(before and before.get("active")), bool(now.get("active"))
        try:
            if is_ and not was:
                left = now.get("remaining_s")
                self.alert(codes.ORT_6101, operateur=str(now.get("operator") or "?"),
                           acces=Text("station.diff.public" if now.get("access") == "public" else "station.diff.private"),
                           duree=Text("station.diff.unlimited") if left is None else _duration(left + 59),
                           voix=Text("station.sup.yes" if now.get("voice") else "station.sup.no"))
            elif was and not is_:
                cause = (now.get("last_stop") or {}).get("cause")
                started = before.get("started") if before else None
                self.alert(codes.ORT_6102, cause=Text(f"station.diff_stop.{cause}") if cause in STOP_TEXTS else cause or "?",
                           duree=_duration(time.time() - started) if isinstance(started, (int, float)) else "?")
        except Exception:                         # une alerte ne doit jamais gêner le son
            log.info("alerte de diffusion non envoyée")

    def summary(self) -> dict | None:
        """state.diffusion : ce qu'une page d'opérateur affiche (indicateur, rubrique) ; jamais un secret."""
        s = self.status
        if s is None:
            return None
        keys = ("enabled", "active", "accepted", "outside_bands", "codec", "problem", "last_stop", "listen_page",
                "access", "voice",
                "phase", "listeners", "operator", "remaining_s", "stream_url", "listener_user", "meta_choice",
                "silence", "source", "analysis")
        return {k: s.get(k) for k in keys if k in s}

    async def close_feed(self) -> None:
        feed, self._feed = self._feed, None
        if feed is not None:
            feed.cancel()
            try:
                await feed
            except (asyncio.CancelledError, Exception):
                pass

    def frame(self, mix: ListenerMix, rx: bytes, sdr_sub=None) -> bytes:
        if sdr_sub is not None:                    # source « sdr » : le son du poste ne sert qu'à la cadence
            mix.next(rx)
            return self.sdr_audio.next_block(sdr_sub, True, through_tx=self._tx_audio())
        out = mix.next(rx)
        if not self.voice and (mix.transmitting or self.transmitting()):
            return au.SILENCE
        return out

    async def _feed_loop(self) -> None:
        queue = self.hub.subscribe()
        mix = ListenerMix(self.tap, self.muted)    # silence hors bandes, sauf [diffusion] outside_bands
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setblocking(False)
        seq = 0
        sdr_sub = None
        self._sock = sock
        if self.source == "sdr" and self.sdr_audio is not None:
            sdr_sub = self.sdr_audio.subscribe()
            self.sdr_audio.set_extra("diffusion", True)
        analysing = self.analysis is not None and self.sdr_audio is not None
        referencing = analysing and self.send_ref is not None and (self.analysis or {}).get("mode") == "A"
        if referencing:
            self.tap.add_direct(self._ref_frame)
        if analysing:
            self.analysis_paused = False
            self.analysis_tx, self._tx_since = None, None
            self.sdr_audio.on_analysis = self._relay_analysis
            self._sdr_analyse({"on": True, **self.analysis})
        try:
            while True:
                rx = await queue.get()
                if analysing:
                    self._analysis_tick(seq)
                pcm = self.frame(mix, rx, sdr_sub)
                try:
                    sock.sendto(au.pack(self.token, seq, pcm), ("127.0.0.1", self.port))
                    self.packets += 1
                except OSError:                    # module absent : paquet perdu, rien d'autre
                    pass
                seq += 1
                self._level(rx)
                if self.info is not None and seq % INFO_EVERY == 0:
                    self._send_info(sock)
        finally:
            if referencing:
                self.tap.remove_direct(self._ref_frame)
            if analysing:
                self.sdr_audio.on_analysis = None
                self._sdr_analyse({"on": False})
                self.analysis_paused = False
                self.analysis_tx, self._tx_since = None, None
            self._sock = None
            self.hub.unsubscribe(queue)
            mix.close()
            sock.close()
            if sdr_sub is not None:
                self.sdr_audio.unsubscribe(sdr_sub)
                self.sdr_audio.set_extra("diffusion", False)

    # ------------------------------------------------------------- analyse du signal (AN3b)
    def _analysis_tick(self, seq: int) -> None:
        """À chaque trame de 20 ms : pause pendant toute émission, reprise 0,5 s après, rappel toutes les 5 s.
        Mode A : chaque passage en émission ou en réception est dit au module (« tx »), aussitôt."""
        now = self.clock()
        if (self.analysis or {}).get("mode") == "A":
            tx = bool(self.transmitting())
            if tx and self._tx_since is None:
                self._tx_since = now
            elif not tx:
                self._tx_since = None
            if tx != self.analysis_tx:
                self.analysis_tx = tx
                self._sdr_analyse({"tx": tx})
            if seq and seq % ANALYSIS_REASSERT == 0:
                self._sdr_analyse({"on": True, **(self.analysis or {}), "tx": tx})   # module SDR relancé entre-temps
            return
        if self.transmitting():
            self._rx_since = None
            if not self.analysis_paused:
                self.analysis_paused = True
                self._sdr_analyse({"pause": True})
        elif self.analysis_paused:
            if self._rx_since is None:
                self._rx_since = now
            if now - self._rx_since >= ANALYSIS_RELEASE_S:
                self.analysis_paused = False
                self._sdr_analyse({"pause": False})
        if seq and seq % ANALYSIS_REASSERT == 0 and not self.analysis_paused:
            self._sdr_analyse({"on": True, **(self.analysis or {})})      # module SDR relancé entre-temps

    def _ref_frame(self, pcm: bytes, at: float) -> None:
        """Trame écrite vers le poste (porte d'émission) : copiée au module SDR pendant l'émission seulement."""
        if not self.analysis_tx:
            return
        self._ref_seq = (self._ref_seq + 1) % 2 ** 32
        try:
            self.send_ref(self._ref_seq, at, pcm)
            self.ref_sent += 1
        except Exception:                            # module absent ou port inconnu : rien d'autre
            pass

    def _tx_audio(self) -> bool:
        """Mode A, voix demandée : l'émission démodulée par le SDR part dans la diffusion, garde de l'étalonnage passée."""
        return (self.voice and self._tx_since is not None and (self.analysis or {}).get("mode") == "A"
                and self.clock() - self._tx_since >= self.tx_guard_s)

    def _sdr_analyse(self, args: dict) -> None:
        if self.sdr_call is None:
            return
        try:
            result = self.sdr_call({"action": "analyse", "args": args})
            if asyncio.iscoroutine(result):
                asyncio.ensure_future(result).add_done_callback(_quiet)
        except Exception as exc:                     # module SDR absent : la page le voit dans l'état du SDR
            log.info("analyse demandée au module SDR impossible : %s", exc)

    def _relay_analysis(self, payload: bytes) -> None:
        """Résultat reçu du module SDR (JSON encodé) -> module « diffusion », tel quel (« ORDX »)."""
        if self._sock is None or self.analysis is None:
            return
        try:
            self._sock.sendto(au.pack_analysis(self.token, payload), ("127.0.0.1", self.port))
            self.analysis_relayed += 1
        except (OSError, ValueError):                # module absent ou résultat trop gros : perdu, rien d'autre
            pass

    def _level(self, rx: bytes) -> None:
        """Niveau du son REÇU du poste (avant silence hors bandes), lissé sur ~200 ms : état indicatif du squelch."""
        samples = array.array("h")
        try:
            samples.frombytes(rx[: len(rx) - len(rx) % 2])
        except ValueError:
            return
        if not samples:
            return
        step = max(1, len(samples) // 120)           # 120 échantillons suffisent pour un niveau
        part = samples[::step]
        rms = math.sqrt(sum(v * v for v in part) / len(part)) / 32768
        self.rms_db += (20 * math.log10(rms + 1e-9) - self.rms_db) * 0.1

    def _send_info(self, sock: socket.socket) -> None:
        try:
            data = self.info(self.rms_db)
            if self.source == "sdr" and self.sdr_info is not None:
                data = {**data, **(self.sdr_info() or {})}     # fréquence et mode du SDR écouté
            sock.sendto(au.pack_info(self.token, data), ("127.0.0.1", self.port))
        except Exception:                            # des infos ne doivent JAMAIS gêner le son
            pass

    async def run(self, stop: asyncio.Event) -> None:
        try:
            while not stop.is_set():
                await self.poll()
                try:
                    await asyncio.wait_for(stop.wait(), POLL_S)
                except asyncio.TimeoutError:
                    pass
        finally:
            await self.close_feed()


def analysis_args(a) -> dict | None:
    """Réglages de l'analyse (état du module « diffusion ») -> arguments de l'action « analyse » du module SDR."""
    if not isinstance(a, dict):
        return None
    out = {"masks": list(a.get("masks") or []), "snr_min_db": a.get("snr_min_db"), "narrow": a.get("narrow") is True}
    if a.get("mode") == "A":
        out.update(mode="A", montage=a.get("montage"))
    return out


def _quiet(task: asyncio.Future) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.info("analyse demandée au module SDR : %s", task.exception())
