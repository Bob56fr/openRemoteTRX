# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Enchaînement d'UN QSO FT8 (docs/ft8-cahier-des-charges.md § 7, lot W3a) : logique seule, sans poste ni réseau.

Le séquenceur ne fait que CHOISIR le prochain message ; l'émission reste celle de `gateway/ft8_tx.py` (une prise
d'émission NORMALE par créneau, toutes les vérifications refaites). Il lit SEULEMENT les messages décodés sur le son
du poste qui émet (source `trx`, décision 17), et seulement ceux du créneau du correspondant (parité opposée).

Déroulé (messages standards de WSJT-X) :
- appel CQ : « CQ [DX] MOI LOC » ; la PREMIÈRE station qui répond (« MOI LUI LOC » ou « MOI LUI -12 ») devient le
  correspondant, les autres sont montrées, jamais prises ;
- réponse : « LUI MOI LOC » (au CQ ou à un message qui ne m'est pas adressé) ;
- puis, selon ce que dit le correspondant : locator reçu -> report ; report reçu -> R-report ; R-report reçu ->
  RR73 (fin après l'envoi) ; RRR / RR73 reçu -> 73 (fin après l'envoi) ; 73 reçu, reports échangés -> fin.
Limites : CQ au plus `cq_max` fois sans réponse ; même message au plus `retries` fois sans avancer ; `max_tx`
émissions en tout ; jamais de CQ relancé ni de QSO suivant (fin = désarmement).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import messages

END_OK = "ft8_qso_done"
NO_ANSWER = "ft8_no_answer"
MAX_TX = "ft8_max_tx"


def report_of(db) -> str:
    """SNR décodé -> report FT8 (« -07 », « +05 ») borné à -30 … +49 ; inconnu = « -10 »."""
    try:
        v = int(round(float(db)))
    except (TypeError, ValueError):
        v = -10
    v = max(-30, min(49, v))
    return f"{'+' if v >= 0 else '-'}{abs(v):02d}"


def same_call(a: str, b: str) -> bool:
    return bool(a) and bool(b) and messages.base_call(a) == messages.base_call(b)


@dataclass
class Qso:
    mycall: str
    mygrid: str
    parity: int                          # parité de NOS créneaux (0 : :00 / :30 ; 1 : :15 / :45)
    kind: str                            # "cq" ou "reply"
    cq_max: int = 4
    retries: int = 4
    max_tx: int = 12
    modifier: str = ""                   # CQ DX, CQ POTA…
    their: str = ""
    their_grid: str = ""
    rst_sent: str = ""
    rst_rcvd: str = ""
    next: str = ""                       # message de notre prochain créneau ("" : rien à émettre)
    end_after_send: bool = False         # ce message est le dernier du QSO
    tx_count: int = 0
    cq_count: int = 0
    repeats: int = 0                     # envois de suite du même message sans avancer
    last_sent: str = ""
    done: bool = False
    reason: str = ""
    complete: bool = False               # reports échangés et fin reçue ou envoyée : fiche au journal
    time_on_ms: int | None = None
    time_off_ms: int | None = None
    others: list[str] = field(default_factory=list)   # autres stations qui ont répondu à notre CQ (montrées)
    decided: set[int] = field(default_factory=set)    # créneaux du correspondant déjà lus (début, ms)

    # ------------------------------------------------------------------ départs
    @classmethod
    def cq(cls, mycall: str, mygrid: str, parity: int, *, modifier: str = "", **limits) -> "Qso":
        q = cls(mycall, mygrid, parity, "cq", modifier=modifier, **limits)
        q.next = " ".join(w for w in ("CQ", modifier, mycall, mygrid) if w)
        return q

    @classmethod
    def reply(cls, mycall: str, mygrid: str, item: dict, their_parity: int, *, start_ms: int, **limits) -> "Qso":
        """Réponse à un message décodé (CQ, ou message à quelqu'un d'autre, ou message qui m'appelle)."""
        sender = item.get("from") or ""
        if not sender:
            raise ValueError("message sans émetteur lisible")
        q = cls(mycall, mygrid, 1 - their_parity, "reply", **limits)
        q.their = sender
        if item.get("grid"):
            q.their_grid = item["grid"]
        q.time_on_ms = start_ms
        if item.get("to_me") or same_call(item.get("to") or "", mycall):
            q._incoming(item)
        if not q.next:
            q.next = " ".join(w for w in (sender, mycall, mygrid) if w)
        return q

    # ------------------------------------------------------------------ ce que dit le correspondant
    def _from_them(self, item: dict) -> bool:
        to = item.get("to") or ""
        return same_call(to, self.mycall) and same_call(item.get("from") or "", self.their)

    def on_decodes(self, items: list[dict], cycle_parity: int, start_ms: int) -> bool:
        """Messages d'un créneau décodés sur le poste. True si le prochain message a changé."""
        if self.done or cycle_parity == self.parity:
            return False
        self.decided.add(start_ms)
        if self.kind == "cq" and not self.their:
            for it in items:
                sender = it.get("from") or ""
                if not same_call(it.get("to") or "", self.mycall) or not sender or "<" in sender:
                    continue
                if not (it.get("grid") or it.get("report")):
                    continue
                if not self.their:
                    self.their = sender
                    self.time_on_ms = start_ms
                    self._incoming(it)
                elif not same_call(sender, self.their) and sender not in self.others:
                    self.others.append(sender)
            return bool(self.their)
        for it in items:
            if self._from_them(it):
                before = (self.next, self.done)
                self._incoming(it)
                return (self.next, self.done) != before
        return False

    def _incoming(self, it: dict) -> None:
        grid, rep = it.get("grid") or "", it.get("report") or ""
        snr = report_of(it.get("db"))
        call = self.their
        if grid and not rep:
            self.their_grid = grid
            if not self.rst_sent:
                self.rst_sent = snr
            self._set(f"{call} {self.mycall} {self.rst_sent}")
        elif rep in ("RRR", "RR73"):
            if self.rst_sent:
                self._set(f"{call} {self.mycall} 73", end=True)
                self.complete = bool(self.rst_rcvd)
        elif rep == "73":
            if self.rst_sent and self.rst_rcvd:
                self.complete = True
                self._finish(END_OK)
        elif rep.startswith("R") and len(rep) == 4:
            self.rst_rcvd = rep[1:]
            if not self.rst_sent:
                self.rst_sent = snr
            self._set(f"{call} {self.mycall} RR73", end=True)
            self.complete = True
        elif rep:
            self.rst_rcvd = rep
            if not self.rst_sent:
                self.rst_sent = snr
            self._set(f"{call} {self.mycall} R{self.rst_sent}")

    def _set(self, message: str, end: bool = False) -> None:
        if message != self.next:
            self.repeats = 0
        self.next, self.end_after_send = message, end

    # ------------------------------------------------------------------ nos émissions
    def message_for_slot(self) -> str:
        """Message à émettre dans notre prochain créneau ; "" = fin (`done`, `reason`)."""
        if self.done:
            return ""
        if self.tx_count >= self.max_tx:
            self._finish(MAX_TX)
            return ""
        if self.kind == "cq" and not self.their:
            if self.cq_count >= self.cq_max:
                self._finish(NO_ANSWER)
                return ""
            return self.next
        if self.next == self.last_sent and self.repeats >= self.retries:
            self._finish(NO_ANSWER)
            return ""
        return self.next

    def on_sent(self, message: str, start_ms: int) -> None:
        self.tx_count += 1
        self.repeats = self.repeats + 1 if message == self.last_sent else 1
        self.last_sent = message
        if message.startswith("CQ "):
            self.cq_count += 1
        elif self.time_on_ms is None:
            self.time_on_ms = start_ms
        self.time_off_ms = start_ms + 13_000
        if self.end_after_send and message == self.next:
            self._finish(END_OK)

    def _finish(self, reason: str) -> None:
        if not self.done:
            self.done, self.reason = True, reason

    # ------------------------------------------------------------------ état et fiche
    def view(self) -> dict:
        return {"kind": self.kind, "call": self.their, "grid": self.their_grid, "rst_sent": self.rst_sent,
                "rst_rcvd": self.rst_rcvd, "next": "" if self.done else self.next, "tx_count": self.tx_count,
                "cq_count": self.cq_count, "repeats": self.repeats, "others": list(self.others[:5]),
                "done": self.done, "reason": self.reason, "complete": self.complete,
                "limits": {"cq_max": self.cq_max, "retries": self.retries, "max_tx": self.max_tx}}

    def record(self, freq_hz: int, operator: str | None) -> dict | None:
        """Fiche du journal (origine `decoded`) d'un QSO complet ; None sinon."""
        if not (self.complete and self.their and self.rst_sent and self.rst_rcvd and self.time_on_ms):
            return None
        out = {"call": self.their, "mode": "FT8", "freq_hz": int(freq_hz), "rst_sent": self.rst_sent,
               "rst_rcvd": self.rst_rcvd, "time_on_ms": int(self.time_on_ms),
               "time_off_ms": int(self.time_off_ms or self.time_on_ms)}
        if self.their_grid:
            out["gridsquare"] = self.their_grid
        if operator:
            out["operator"] = operator
        return out
