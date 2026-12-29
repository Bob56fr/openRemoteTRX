# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Émission FT8 manuelle (docs/ft8-cahier-des-charges.md § 6, § 7, lot W2).

SÉCURITÉ (règles d'émission de CLAUDE.md, cahier § 6 et § 13) :
- « Armer FT8 » (`ft8_arm`) n'émet RIEN : il vérifie (mode FT8 choisi, émission permise par la station, poste dans
  son mode numérique, décodeur, horloge, indicatif standard, fréquence audio 200-2900 Hz, porteuse ET fréquence
  affichée dans les bandes, réglages du poste conformes à l'étalonnage numérique : `DigitalCalibration.check`) et
  réserve le FT8 pour UN opérateur ;
- un appui (`ft8_send`) = UNE émission au prochain créneau de la parité choisie ; chaque émission est une prise
  d'émission NORMALE (`PttController.send_ft8_slot` : mêmes refus que toggle, verrou mono-client, TOT compté par
  prise, opérateur sur place) précédée des MÊMES vérifications qu'à l'armement ; refus = FT8 désarmé
  (`ft8_retake_refused`), jamais d'émission en dehors de ce chemin ;
- micro du client FERMÉ : seule la forme d'onde fabriquée ici (`ft8.encode`) passe, au niveau de l'étalonnage ;
- PTT TOUJOURS relâché entre deux émissions ; signal pas parti à +1 s du début du créneau = créneau SAUTÉ, jamais
  d'émission en retard ni à cheval sur deux créneaux ;
- battements du propriétaire suivis pendant TOUT l'armement (aussi entre les émissions) : absents 2 s = désarmé ;
  connexion fermée, STOP, TOT, toute coupure du PttController, sortie du mode FT8, mode ou fréquence changés au
  poste, horloge ou décodeur en panne : FT8 désarmé pour de bon (une coupure n'est jamais suivie d'une reprise) ;
- sans activité pendant `[ft8] idle_disarm_s`, désarmement seul ; ALC au-dessus de zéro = alerte seule (puis baisse
  de 1 dB du niveau de la station, `DigitalCalibration.slot_end`), jamais une coupure pour ce motif.
Ce module ne peut QUE demander une prise d'émission normale ou couper : aucun autre chemin vers le PTT.

Enchaînement d'UN QSO (lot W3a, `ft8_qso`, `trxstation/ft8/qso.py`) : FT8 déjà armé ; le séquenceur choisit le message
de chaque créneau d'après les messages décodés SUR LE POSTE (source `trx`) ; chaque émission reste une prise normale
précédée des vérifications (faites PREPARE_S avant le créneau, pendant que le créneau du correspondant se décode,
puis message choisi au dernier moment) ; limites `cq_max`, `retries`, `max_tx` ; fin du QSO = désarmement, JAMAIS de
CQ relancé ni de QSO suivant ; fiche du QSO complet envoyée au module « journal » (événement `ft8_qso` du bus).
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

from ..errors import codes
from ..errors.emit import emit_event
from ..ft8 import encode
from ..ft8 import qso as qsomod
from .cw import carrier_sign
from .safety import Refused

log = logging.getLogger(__name__)

SLOT_S = 15.0
START_S = 0.5                    # début du son après le début du créneau (DT = 0 chez les correspondants)
LATE_S = 1.0                     # son pas parti à ce moment du créneau : créneau sauté (§ 6.2)
PREPARE_S = 2.0                  # vérifications commencées autant avant le début du créneau
KEY_LEAD_S = 0.35                # prise d'émission demandée autant avant le début du son (relecture du PTT)
TICK_S = 0.1
ALC_EVERY_S = 1.0
OFFSET_MIN_HZ, OFFSET_MAX_HZ = 200, 2900
SIGNAL_WIDTH_HZ = 50             # 8 tons de 6,25 Hz : la porteuse et son haut doivent être dans les bandes
BOUND_MARGIN_S = 3.0
QSY_CONFIRM_S = 0.3              # fréquence différente vue autant de temps de suite : QSY
LATE_RUN_MAX = 3                 # créneaux sautés de suite (signal en retard) : FT8 désarmé
MAX_TX_CEILING = 20              # plafond de la station pour [ft8] max_tx (cahier § 7)
DECIDE_MARGIN_S = 0.15           # QSO : message choisi au plus tard autant avant la prise (décodage du créneau d'avant)


class Ft8Transmitter:
    def __init__(self, ctrl, cfg, service, digital_cal, tail, *, clock: Callable[[], float] = time.time,
                 monotonic: Callable[[], float] = time.monotonic, sleep=asyncio.sleep, slot_s: float = SLOT_S,
                 rate: int = 48000) -> None:
        self.ctrl, self.cfg, self.service, self.cal, self.tail = ctrl, cfg, service, digital_cal, tail
        self.clock, self.monotonic, self.sleep = clock, monotonic, sleep
        self.slot_s, self.rate = slot_s, rate
        self.owner: str | None = None
        self.tx_hz = 1500
        self.freq_hz: int | None = None          # fréquence affichée à l'armement (QSY = désarmé)
        self.queued: dict | None = None          # {message, parity, tones} : UNE émission demandée
        self.sending: dict | None = None
        self.stop_after = False
        self.sent = 0
        self.skipped = 0
        self.last_reason = ""
        self.last_alert = None
        self._send: Callable[[dict], None] = lambda message: None
        self._task: asyncio.Task | None = None
        self._beat = 0.0
        self._activity = 0.0
        self._epoch = -1
        self._level_dbfs: float | None = None
        self._late_run = 0
        self._qsy_since: float | None = None
        self._cut_task: asyncio.Task | None = None
        self.qso: qsomod.Qso | None = None       # QSO en cours (lot W3a) ; None : émission manuelle
        self.last_qso: dict | None = None        # dernier QSO (vue), montré après la fin
        self._prepared: dict | None = None       # vérifications faites pour un créneau : {start, level, epoch}
        self.on_qso: Callable[[dict], None] = lambda data: None   # événement « ft8_qso » du bus (module journal)
        if service is not None and hasattr(service, "add_listener"):
            service.add_listener(self._on_decodes)

    # ------------------------------------------------------------------ état
    @property
    def enabled(self) -> bool:
        return self.cfg.ft8.tx_enabled is True

    @property
    def armed(self) -> bool:
        return self.owner is not None

    def identity(self) -> dict:
        """Indicatif et locator (4 caractères) sous lesquels la station émet : `hello.ft8` (opérateurs), pour que
        l'application PROPOSE les messages ; la station revérifie tout message reçu (`ft8_send`). Vides sans
        émission permise ou sans indicatif standard."""
        call = encode.normalize(self.cfg.journal.callsign)
        if not self.enabled or not encode.is_standard_call(call):
            return {"callsign": "", "locator": ""}
        grid = (self.cfg.journal.locator or "").strip().upper()[:4]
        ok = len(grid) == 4 and grid[:2].isalpha() and "A" <= grid[0] <= "R" and "A" <= grid[1] <= "R" \
            and grid[2:].isdigit()
        return {"callsign": call, "locator": grid if ok else ""}

    def status(self) -> dict:
        q, s = self.queued, self.sending
        return {"armed": self.armed, "owner": self.owner, "tx_hz": self.tx_hz,
                "next": None if q is None else {"message": q["message"], "parity": q["parity"]},
                "sending": None if s is None else {"message": s["message"], "start_ms": s["start_ms"]},
                "stop_after": self.stop_after, "sent": self.sent, "skipped": self.skipped,
                "level_dbfs": self._level_dbfs, "reason": self.last_reason,
                "qso": self.qso.view() if self.qso is not None else self.last_qso}

    def _changed(self) -> None:
        try:
            self.service._changed()
        except Exception:                         # noqa: BLE001 : jamais une gêne pour l'émission
            pass

    def _tell(self, message: dict) -> None:
        try:
            self._send(message)
        except Exception:                         # noqa: BLE001 : client parti, le module conclut seul
            pass

    # ------------------------------------------------------------------ vérifications (armement ET chaque émission)
    async def _verify(self, client_id: str, tx_hz: int) -> tuple[int, float]:
        """Mêmes vérifications à l'armement et avant chaque émission. Rend (fréquence affichée, niveau dBFS) ;
        Refused (ou DigitalRefused) si l'émission n'est pas permise : rien n'émet."""
        f, svc = self.cfg.ft8, self.service
        if not self.enabled:
            raise Refused("ft8_tx_off", "émission FT8 non permise par la station ([ft8] tx_enabled)")
        if svc is None or not svc.on:
            raise Refused("ft8_not_on", "mode FT8 pas choisi")
        if svc.engine != "ok":
            raise Refused("ft8_engine", f"décodeur {svc.engine}")
        clock = svc.clock_state()
        if clock.get("level") == "red":
            raise Refused("ft8_clock", f"écart d'horloge {clock.get('offset_s')} s (au plus {f.clock_max_s:g} s)")
        if not encode.is_standard_call(self.cfg.journal.callsign):
            raise Refused("ft8_callsign", "indicatif de la station vide ou non standard ([journal] callsign)")
        if not OFFSET_MIN_HZ <= tx_hz <= OFFSET_MAX_HZ:
            raise Refused("ft8_offset", f"{tx_hz} Hz (de {OFFSET_MIN_HZ} à {OFFSET_MAX_HZ} Hz)")
        if self.bound_s() + 1.0 > self.ctrl.limits.tot_s:
            raise Refused("ft8_too_long", f"{self.bound_s():.1f} s pour un TOT de {self.ctrl.limits.tot_s:.0f} s")
        try:
            mode, _ = await self.ctrl.link.client.get_mode()
        except Exception as exc:                  # noqa: BLE001 : illisible = pas d'émission
            raise Refused("cat_error", f"mode illisible : {exc}") from exc
        want = svc.digital_mode
        if mode != want:
            raise Refused("ft8_mode", f"poste en {mode} : {want} attendu")
        freq, tx, _plan = await self.ctrl.read_transmit_plan()
        sign = carrier_sign(mode)
        low = tx + sign * tx_hz
        high = low + sign * SIGNAL_WIDTH_HZ
        if self.cfg.safety.enforce_bands:
            if not self.cfg.bands:
                raise Refused("tx_disabled", "aucune bande autorisée dans station.toml")
            for hz, what in ((low, "porteuse FT8"), (high, "haut du signal FT8"), (tx, "fréquence affichée")):
                if not self.cfg.tx_allowed(hz):
                    raise Refused("out_of_band", f"{hz / 1e6:.6f} MHz ({what})")
        out = await self.cal.check(client_id)    # DigitalRefused : pas d'étalonnage, réglage changé ou illisible
        return freq, float(out["level_dbfs"])

    def bound_s(self) -> float:
        """Durée au plus d'une émission : prise, son de 12,64 s, fin jouée par la carte."""
        return encode.SIGNAL_S + KEY_LEAD_S + BOUND_MARGIN_S

    # ------------------------------------------------------------------ commandes
    async def arm(self, client_id: str, params: dict, send: Callable[[dict], None]) -> dict:
        if self.armed:
            raise Refused("ft8_armed", f"FT8 déjà armé ({self.owner})")
        if self.ctrl.snapshot().state != "RX":
            raise Refused("tx_active", "armement possible seulement en réception")
        tx_hz = params.get("tx_hz", self.tx_hz)
        if isinstance(tx_hz, bool) or not isinstance(tx_hz, (int, float)):
            raise Refused("ft8_offset", str(tx_hz))
        tx_hz = int(round(tx_hz))
        freq, level = await self._verify(client_id, tx_hz)
        self.owner, self._send, self.tx_hz, self.freq_hz = client_id, send, tx_hz, freq
        self.queued = self.sending = None
        self.stop_after = False
        self.sent = self.skipped = self._late_run = 0
        self.last_reason, self.last_alert = "", None
        self.qso, self.last_qso, self._prepared = None, None, None
        self._level_dbfs = level
        self._beat = self._activity = self.monotonic()
        self._qsy_since = None
        self._epoch = self.ctrl.epoch
        self._task = asyncio.get_running_loop().create_task(self._run())
        emit_event(codes.ORT_4019, logger=log, compte=client_id,
                   action=f"FT8 armé, {freq / 1e6:.6f} MHz + {tx_hz} Hz, niveau {level:.0f} dBFS")
        self._changed()
        return self.status()

    def send_message(self, client_id: str, params: dict) -> dict:
        """UNE émission au prochain créneau de la parité voulue (0 : :00 / :30, 1 : :15 / :45). Remplace le message
        en attente (pas celui en cours d'émission)."""
        if not self.armed or client_id != self.owner:
            raise Refused("ft8_not_armed", "armer FT8 d'abord")
        message = encode.normalize(str(params.get("message", "")))
        parity = params.get("parity")
        if parity not in (0, 1):
            parity = self._next_parity()
        try:
            tones = encode.tones(message)
            kind = encode.kind(message)
        except encode.MessageError as exc:
            raise Refused("ft8_message", f"message impossible en FT8 : {message!r}") from exc
        if kind == "standard":                 # message standard : toujours émis SOUS l'indicatif de la station
            _to, de, _extra = encode.fields(message)
            mine = encode.normalize(self.cfg.journal.callsign)
            if de != mine:
                raise Refused("ft8_message", f"émetteur {de} : l'indicatif de la station ({mine}) est attendu")
        if self.qso is not None:               # message choisi à la main : l'enchaînement s'arrête (rien n'est émis)
            self._end_qso("ft8_qso_manual")
        replaced = self.queued is not None
        self.queued = {"message": message, "parity": parity, "tones": tones, "kind": kind}
        # chaque demande au journal : un appui de l'opérateur = UNE ligne (diagnostic de l'essai du 2026-12-29)
        emit_event(codes.ORT_4019, logger=log, compte=client_id,
                   action=f"FT8 : « {message} » demandé, créneaux {':00 / :30' if parity == 0 else ':15 / :45'}"
                          + (" (remplace le message en attente)" if replaced else ""))
        self.stop_after = False
        self._activity = self.monotonic()
        self._changed()
        return self.status()

    def start_qso(self, client_id: str, params: dict) -> dict:
        """UN QSO (cahier § 7) : `{"cq": ""|"DX"|…}` ou `{"reply_to": {"start_ms", "msg"}}` (message décodé SUR LE
        POSTE dans un créneau récent : la station le retrouve elle-même, jamais un texte du client). N'émet rien
        par lui-même : le message part au prochain créneau, par le chemin normal."""
        if not self.armed or client_id != self.owner:
            raise Refused("ft8_not_armed", "armer FT8 d'abord")
        if self.qso is not None:
            raise Refused("ft8_qso_busy", f"QSO déjà en cours ({self.qso.their or 'CQ'})")
        ident = self.identity()
        mycall, mygrid = ident["callsign"], ident["locator"]
        if not mycall:
            raise Refused("ft8_callsign", "indicatif de la station vide ou non standard ([journal] callsign)")
        f = self.cfg.ft8
        limits = {"cq_max": f.cq_max, "retries": f.retries, "max_tx": min(f.max_tx, MAX_TX_CEILING)}
        reply = params.get("reply_to")
        if reply is not None:
            found = self._find_decode(reply)
            if found is None:
                raise Refused("ft8_qso_unknown", "message introuvable dans les créneaux récents du poste")
            item, cycle = found
            if not item.get("from") or "<" in item["from"] or not encode.is_standard_call(item["from"]):
                raise Refused("ft8_qso_call", f"indicatif du correspondant illisible ou non standard : {item.get('msg')}")
            if qsomod.same_call(item["from"], mycall):
                raise Refused("ft8_qso_call", "message de la station elle-même")
            q = qsomod.Qso.reply(mycall, mygrid, item, int(cycle["parity"]), start_ms=int(cycle["start_ms"]), **limits)
        else:
            modifier = str(params.get("cq") or "").strip().upper()
            if modifier and not (modifier.isalpha() and len(modifier) <= 4 or modifier.isdigit() and len(modifier) == 3):
                raise Refused("ft8_message", f"CQ {modifier} impossible en FT8")
            parity = params.get("parity")
            if parity not in (0, 1):
                parity = self._next_parity()
            q = qsomod.Qso.cq(mycall, mygrid, parity, modifier=modifier, **limits)
        try:
            encode.tones(q.next)                # message de départ encodable (sinon : refus, rien n'est demandé)
        except encode.MessageError as exc:
            raise Refused("ft8_message", f"message impossible en FT8 : {q.next!r}") from exc
        self.queued, self._prepared, self.stop_after = None, None, False
        self.qso, self.last_qso = q, None
        self._activity = self.monotonic()
        self.on_qso({"active": True, "kind": q.kind, "call": q.their, "owner": client_id})
        emit_event(codes.ORT_4019, logger=log, compte=client_id,
                   action=(f"FT8 : QSO lancé ({'appel ' + q.next if q.kind == 'cq' else 'réponse à ' + q.their}), "
                           f"créneaux {':00 / :30' if q.parity == 0 else ':15 / :45'}"))
        self._changed()
        return self.status()

    def _find_decode(self, ref) -> tuple[dict, dict] | None:
        if not isinstance(ref, dict):
            return None
        start_ms, msg = ref.get("start_ms"), ref.get("msg")
        if isinstance(start_ms, bool) or not isinstance(start_ms, int) or not isinstance(msg, str):
            return None
        for message in reversed(list(getattr(self.service, "recent", []))):
            cycle = message.get("cycle") or {}
            if message.get("source") != "trx" or cycle.get("start_ms") != start_ms:
                continue
            for item in message.get("items") or []:
                if item.get("msg") == msg:
                    return item, cycle
        return None

    def _on_decodes(self, message: dict) -> None:
        """Messages décodés sur le poste : le QSO en cours les lit (jamais ceux d'un SDR, décision 17)."""
        q = self.qso
        if q is None or not isinstance(message, dict) or message.get("source") != "trx" \
                or message.get("type") != "ft8_decodes":
            return
        cycle = message.get("cycle") or {}
        try:
            changed = q.on_decodes(list(message.get("items") or []), int(cycle.get("parity")), int(cycle.get("start_ms")))
        except (TypeError, ValueError):
            return
        if changed:
            self._activity = self.monotonic()
            self._changed()

    async def _qso_tick(self, owner: str) -> None:
        """QSO en cours, rien en attente : vérifications PREPARE_S avant notre créneau, puis message choisi quand le
        créneau du correspondant est lu (ou au dernier moment)."""
        q = self.qso
        if q is None:
            return
        if q.done:
            await self._qso_done()
            return
        start = self._next_start(q.parity)
        if self.clock() < start - PREPARE_S:
            return
        p = self._prepared
        if p is None or p["start"] != start or p["epoch"] != self.ctrl.epoch:
            try:
                _freq, level = await self._verify(owner, self.tx_hz)
            except Refused as exc:
                await self._refused(exc)
                return
            if self.qso is not q or not self.armed:
                return
            self._prepared = {"start": start, "level": level, "epoch": self.ctrl.epoch}
        latency = self.cfg.ft8.tx_latency_ms / 1000
        deadline = start + START_S - latency - KEY_LEAD_S - DECIDE_MARGIN_S
        their_ms = int(round((start - self.slot_s) * 1000))
        if their_ms not in q.decided and self.clock() < deadline:
            return                                   # le créneau du correspondant n'est pas encore décodé
        message = q.message_for_slot()
        if not message:
            await self._qso_done()
            return
        try:
            tones = encode.tones(message)
        except encode.MessageError:
            q._finish("ft8_message")
            await self._qso_done()
            return
        self.queued = {"message": message, "parity": q.parity, "tones": tones, "kind": encode.kind(message),
                       "qso": True}
        self._changed()

    async def _qso_done(self) -> None:
        """Fin du QSO : fiche au journal si complet, puis désarmé (jamais de CQ relancé ni de QSO suivant)."""
        q = self.qso
        if q is None:
            return
        reason = q.reason or qsomod.END_OK
        self._end_qso(reason)
        await self._disarm(reason, cut=False)

    def _end_qso(self, reason: str) -> None:
        q, self.qso = self.qso, None
        if q is None:
            return
        q._finish(reason)
        view = q.view()
        self.last_qso = view
        sign = 1
        try:
            sign = carrier_sign(getattr(self.service, "digital_mode", "PKTUSB") or "PKTUSB")
        except Exception:                          # noqa: BLE001
            pass
        record = q.record((self.freq_hz or 0) + sign * self.tx_hz, self.owner) if self.freq_hz else None
        if record is not None:
            emit_event(codes.ORT_4019, logger=log, compte=self.owner or "?",
                       action=(f"FT8 : QSO avec {record['call']} terminé, reports {record['rst_sent']} / "
                               f"{record['rst_rcvd']}, fiche envoyée au journal"))
        else:
            log.info("FT8 : QSO arrêté (%s, %s)", reason, q.their or "CQ")
        try:
            self.on_qso({"active": False, "reason": reason, "record": record})
        except Exception:                          # noqa: BLE001 : le journal ne gêne jamais l'émission
            emit_event(codes.ORT_5055, logger=log, trace=True, raison="fiche du QSO non transmise au journal")
        self._tell({"type": "ft8_qso", "state": "done" if reason == qsomod.END_OK else "stopped", "reason": reason,
                    "qso": view, "record": record})

    async def stop(self, client_id: str, after: bool = False) -> dict:
        if not self.armed or client_id != self.owner:
            return self.status()
        if after and self.sending is not None:
            self.stop_after = True             # l'émission en cours va à son terme, puis désarmement
            self.queued = None
            self._changed()
            return self.status()
        await self._disarm("ft8_stop", cut=True)
        return self.status()

    def heartbeat(self, client_id: str) -> None:
        if self.armed and client_id == self.owner:
            self._beat = self.monotonic()

    def forget(self, client_id: str) -> None:
        """Connexion fermée : la coupure d'une émission en cours vient du PttController (déconnexion)."""
        if self.armed and client_id == self.owner:
            self._stop_now("client_disconnected")

    # ------------------------------------------------------------------ créneaux
    def _slot_start(self, t: float) -> float:
        return (t // self.slot_s) * self.slot_s

    def _parity(self, start: float) -> int:
        return int(round(start / self.slot_s)) % 2

    def _next_parity(self) -> int:
        """Parité du créneau qui suit celui en cours (le créneau en cours a déjà commencé)."""
        return self._parity(self._slot_start(self.clock()) + self.slot_s)

    def _next_start(self, parity: int) -> float:
        """Début du prochain créneau de cette parité dont le son peut encore partir à l'heure."""
        now = self.clock()
        start = self._slot_start(now)
        latency = self.cfg.ft8.tx_latency_ms / 1000
        while self._parity(start) != parity or now > start + START_S - latency - KEY_LEAD_S:
            start += self.slot_s
        return start

    def _cut_elsewhere(self) -> str | None:
        """Motif d'un désarmement venu d'ailleurs entre deux émissions (None : tout va bien)."""
        if self.ctrl.epoch != self._epoch:
            return self.ctrl.last_cut_request or "cut"
        if self.monotonic() - self._beat > self.ctrl.limits.heartbeat_timeout_s:
            return "heartbeat"
        svc = self.service
        if not svc.on:
            return "ft8_mode_left" if svc.reason == "mode_left" else "ft8_off"
        if svc.engine != "ok":
            return "ft8_engine"
        if self._qsy():
            return "ft8_qsy"
        if self.queued is None and self.monotonic() - self._activity > self.cfg.ft8.idle_disarm_s:
            return "ft8_idle"
        return None

    def _qsy(self) -> bool:
        """Fréquence affichée changée depuis l'armement, vue au moins QSY_CONFIRM_S de suite (l'état du poste est
        relu en tâche de fond : un écart d'un seul tour n'est pas un QSY)."""
        freq = getattr(self.ctrl.link.state, "frequency_hz", None)
        if freq is None or self.freq_hz is None or freq == self.freq_hz:
            self._qsy_since = None
            return False
        now = self.monotonic()
        if self._qsy_since is None:
            self._qsy_since = now
        return now - self._qsy_since >= QSY_CONFIRM_S

    async def _run(self) -> None:
        owner = self.owner
        try:
            while self.armed and self.owner == owner:
                why = self._cut_elsewhere()
                if why:
                    await self._disarm(why, cut=self.ctrl.snapshot().state != "RX")
                    return
                q = self.queued
                if q is None and self.qso is not None and self.sending is None:
                    await self._qso_tick(owner)
                    q = self.queued
                if q is not None:
                    start = self._next_start(q["parity"])
                    if self.clock() >= start - PREPARE_S:
                        await self._slot(q, start)
                        continue
                await self.sleep(TICK_S)
        except asyncio.CancelledError:
            raise
        except Exception:                         # noqa: BLE001 : jamais une émission sans son module
            emit_event(codes.ORT_5055, logger=log, trace=True, raison="erreur inattendue entre deux créneaux")
            await self._disarm("ft8_failed", cut=True)

    async def _slot(self, q: dict, start: float) -> None:
        owner = self.owner
        p, self._prepared = self._prepared, None
        if p is not None and p["start"] == start and p["epoch"] == self.ctrl.epoch and q.get("qso"):
            level = p["level"]                       # vérifications faites PREPARE_S avant CE créneau (QSO)
        else:
            try:
                _freq, level = await self._verify(owner, self.tx_hz)
            except Refused as exc:
                await self._refused(exc)
                return
        if self.queued is not q or not self.armed:
            return                                 # message remplacé ou désarmé pendant les vérifications
        why = self._cut_elsewhere()
        if why:
            await self._disarm(why, cut=False)
            return
        latency = self.cfg.ft8.tx_latency_ms / 1000
        audio_at = start + START_S - latency
        wait = audio_at - KEY_LEAD_S - self.clock()
        if wait > 0:
            await self.sleep(wait)
        if not self.armed or self.owner != owner or self.queued is not q:
            return
        why = self._cut_elsewhere()
        if why:
            await self._disarm(why, cut=False)
            return
        if self.clock() > start + LATE_S - KEY_LEAD_S:
            await self._skip(q, "late")
            return
        samples = encode.waveform(q["tones"], float(self.tx_hz), rate=self.rate)
        played = asyncio.Event()
        late = asyncio.Event()

        async def sequence() -> None:
            tail = self.tail
            tail.arm()
            delay = audio_at - self.clock()
            if delay > 0:
                await self.sleep(delay)
            if self.clock() > start + LATE_S:
                late.set()                          # PTT pris trop tard : rien n'est joué, retour en RX
                return
            self.cal.alc.begin()
            watch = asyncio.get_running_loop().create_task(self._watch_tx(owner))
            try:
                await tail.play_samples(samples, level)
                played.set()
            finally:
                watch.cancel()

        bound = self.bound_s()
        epoch = self.ctrl.epoch
        self.queued = None
        self.sending = {"message": q["message"], "start_ms": int(start * 1000)}
        self._activity = self.monotonic()
        self._changed()
        try:
            await self.ctrl.send_ft8_slot(owner, sequence, bound)
        except Refused as exc:
            self.sending = None
            await self._refused(exc)
            return
        await self._wait_rx(bound + 2.0)
        self.sending = None
        self._activity = self.monotonic()
        if self.ctrl.epoch != epoch + 1 or self.ctrl.last_cut_request != "ft8_sent":
            reason = self.ctrl.last_cut_request or "cut"
            self._stop_now(reason)                  # coupure venue d'ailleurs : désarmé, jamais de reprise
            return
        self._epoch = self.ctrl.epoch
        if late.is_set():
            await self._skip(q, "late_key")
            if not self.armed:
                return
        elif played.is_set():
            self.sent += 1
            self._late_run = 0
            verdict = self.cal.slot_end()
            if verdict.get("level_dbfs") is not None:
                self._level_dbfs = verdict["level_dbfs"]
            if verdict.get("alert") is not None:
                self.last_alert = verdict["alert"]
                self._tell({"type": "ft8_tx_alert", "alert": verdict["alert"], "alc": verdict.get("alc"),
                            "trimmed": verdict.get("trimmed", False)})
            self._tell({"type": "ft8_tx_sent", "message": q["message"], "start_ms": int(start * 1000)})
            if q.get("qso") and self.qso is not None:
                self.qso.on_sent(q["message"], int(start * 1000))
        if self.stop_after:
            await self._disarm("ft8_stop_after", cut=False)
            return
        self._changed()

    async def _watch_tx(self, owner: str) -> None:
        """Pendant l'émission : sortie du mode FT8, fréquence changée ou désarmement = coupure tout de suite ;
        ALC lue chaque seconde (alerte seule)."""
        next_alc = self.monotonic() + ALC_EVERY_S
        while True:
            await self.sleep(TICK_S)
            svc = self.service
            why = None
            if not self.armed or self.owner != owner:
                why = self.last_reason or "ft8_stop"
            elif not svc.on:
                why = "ft8_mode_left" if svc.reason == "mode_left" else "ft8_off"
            elif self._qsy():
                why = "ft8_qsy"
            if why:
                # tâche à part : la coupure arrête la séquence qui a lancé cette surveillance (elle ne s'annule pas)
                self._cut_task = asyncio.get_running_loop().create_task(self.ctrl.force_rx(why, by=owner))
                return
            if self.monotonic() >= next_alc:
                next_alc += ALC_EVERY_S
                try:
                    self.cal.alc.sample(await self.cal._level("ALC"))
                except Exception:                 # noqa: BLE001 : ALC illisible = pas de mesure, jamais de coupure
                    pass

    async def _wait_rx(self, bound: float) -> None:
        deadline = self.monotonic() + bound
        while self.monotonic() < deadline:
            if self.ctrl.snapshot().state == "RX" and self.ctrl.rx_settled:
                return
            await self.sleep(0.05)

    async def _skip(self, q: dict, why: str) -> None:
        """Créneau sauté (machine chargée) : le message reste demandé pour le créneau suivant de même parité ;
        LATE_RUN_MAX créneaux sautés de suite = désarmé (`ft8_late`)."""
        self.skipped += 1
        self._late_run += 1
        if self._late_run >= LATE_RUN_MAX:
            emit_event(codes.ORT_5055, logger=log, raison=f"{self._late_run} créneaux sautés de suite (machine chargée)")
            await self._disarm("ft8_late", cut=False)
            return
        if q.get("qso"):                           # QSO : message rechoisi au prochain créneau (le correspondant a parlé)
            log.info("FT8 : créneau sauté (%s), QSO : message rechoisi au suivant", why)
            self._tell({"type": "ft8_tx_skipped", "message": q["message"], "why": why})
            self._changed()
            return
        log.info("FT8 : créneau sauté (%s), message %r gardé pour le suivant", why, q["message"])
        if self.queued is None:
            self.queued = q
        self._tell({"type": "ft8_tx_skipped", "message": q["message"], "why": why})
        self._changed()

    async def _refused(self, exc: Refused) -> None:
        """Reprise refusée : FT8 désarmé (jamais d'émission par un autre chemin)."""
        emit_event(codes.ORT_5055, logger=log, raison=f"reprise refusée : {exc.reason}")
        self._tell({"type": "ft8_tx_refused", "reason": exc.reason, "detail": str(exc),
                    "changed": getattr(exc, "changed", None) or []})
        await self._disarm("ft8_retake_refused", cut=self.ctrl.snapshot().state != "RX")

    # ------------------------------------------------------------------ fins
    async def _disarm(self, reason: str, *, cut: bool) -> None:
        owner = self.owner
        self._stop_now(reason)
        if cut and owner is not None:
            await self.ctrl.force_rx(reason, by=owner)

    def _stop_now(self, reason: str) -> None:
        """Désarmé ; n'émet JAMAIS rien. Une émission en cours est coupée par celui qui appelle (ou l'a déjà été)."""
        if not self.armed:
            return
        owner = self.owner
        if self.qso is not None:
            self._end_qso(reason)                  # coupure, STOP, battements… : QSO arrêté, fiche si complet
        self.owner = None
        self.queued = self.sending = None
        self._prepared = None
        self.stop_after = False
        self.last_reason = reason
        task, self._task = self._task, None
        if task is not None and task is not asyncio.current_task() and not task.done():
            task.cancel()
        log.info("FT8 désarmé (%s, %s)", owner, reason)
        self._tell({"type": "ft8_tx_state", "armed": False, "reason": reason})
        self._changed()
