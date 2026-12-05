# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Base SQLite d'UNE activité du journal (contrat § 6) : QSO, corrections tracées, correspondants, émissions.

Un QSO n'est jamais effacé (`status` = deleted) ; chaque changement garde la ligne d'avant dans `qso_history` et
augmente `revision`. Un changement demandé sur une révision qui n'est plus la dernière est refusé
(`StoreRefused("journal_conflict")`) : deux écrans ne s'écrasent jamais.
"""
from __future__ import annotations

import json
import secrets
import sqlite3
from pathlib import Path

from . import model, schema

COLUMNS = ("id", "status", "origin", "call", "call_key", "time_on_ms", "time_off_ms", "freq_hz", "freq_rx_hz",
           "mode", "submode", "rst_sent", "rst_rcvd", "tx_pwr_w", "profile", "operator", "fields_json",
           "created_ms", "updated_ms", "revision")
DIRECT = ("call", "time_on_ms", "time_off_ms", "freq_hz", "freq_rx_hz", "mode", "submode", "rst_sent", "rst_rcvd",
          "tx_pwr_w", "operator")
ORIGINS = ("probable", "mark", "manual", "decoded", "import")
LIST_MAX = 100
HISTORY_QSOS = 10
SUGGEST_MAX = 8              # suggestions du grand clavier (lot J3)
NOTE_MAX = 2000


class StoreRefused(Exception):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def new_id() -> str:
    return secrets.token_hex(16)


class JournalStore:
    def __init__(self, path: Path | str, activity: str) -> None:
        if activity not in model.ACTIVITIES:
            raise ValueError(f"activité inconnue : {activity!r}")
        self.activity = activity
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        if str(path) != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        schema.create(self.conn)

    def close(self) -> None:
        self.conn.close()

    # ------------------------------------------------------------- lignes
    def _to_dict(self, row: sqlite3.Row) -> dict:
        q = {k: row[k] for k in COLUMNS if k not in ("fields_json", "call_key") and row[k] is not None}
        q.update(json.loads(row["fields_json"] or "{}"))
        q["activity"] = self.activity
        return q

    def _row(self, qso_id: str) -> sqlite3.Row:
        row = self.conn.execute("SELECT * FROM qso WHERE id = ?", (qso_id,)).fetchone()
        if row is None:
            raise StoreRefused("journal_unknown", "QSO inconnu")
        return row

    def _merge(self, row: sqlite3.Row | None, fields: dict) -> dict:
        """Valeurs complètes après changement : colonnes directes + autres champs (None = champ effacé)."""
        cur = {k: row[k] for k in DIRECT} if row is not None else {k: None for k in DIRECT}
        extra = json.loads(row["fields_json"]) if row is not None else {}
        for k, v in fields.items():
            if k in DIRECT:
                cur[k] = v
            elif v is None or v == {}:
                extra.pop(k, None)
            else:
                extra[k] = v
        cur["fields_json"] = json.dumps(extra, ensure_ascii=False, sort_keys=True)
        cur["call_key"] = model.base_call(cur["call"], self.activity) if cur["call"] else None
        return cur

    def _history(self, row: sqlite3.Row, action: str, by: str, now_ms: int) -> None:
        before = {k: row[k] for k in COLUMNS}
        self.conn.execute("INSERT INTO qso_history (qso_id, revision, changed_ms, changed_by, action, before_json) "
                          "VALUES (?, ?, ?, ?, ?, ?)",
                          (row["id"], row["revision"], now_ms, by[:64], action, json.dumps(before, ensure_ascii=False)))

    # ------------------------------------------------------------- écritures
    def create(self, origin: str, fields: dict, *, by: str, now_ms: int, profile: str | None = None,
               qso_id: str | None = None) -> dict:
        """Nouveau brouillon ; `fields` déjà validés (fields.clean) et complets (fréquence, mode, heure)."""
        if origin not in ORIGINS:
            raise ValueError(origin)
        v = self._merge(None, fields)
        if v["freq_hz"] is None or v["mode"] is None or v["time_on_ms"] is None:
            raise StoreRefused("journal_field", "fréquence, mode et heure de début obligatoires")
        qid = qso_id or new_id()
        self.conn.execute(
            "INSERT INTO qso (id, status, origin, call, call_key, time_on_ms, time_off_ms, freq_hz, freq_rx_hz, mode,"
            " submode, rst_sent, rst_rcvd, tx_pwr_w, profile, operator, fields_json, created_ms, updated_ms, revision)"
            " VALUES (?, 'draft', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
            (qid, origin, v["call"], v["call_key"], v["time_on_ms"], v["time_off_ms"], v["freq_hz"], v["freq_rx_hz"],
             v["mode"], v["submode"], v["rst_sent"], v["rst_rcvd"], v["tx_pwr_w"], profile, v["operator"] or by[:64],
             v["fields_json"], now_ms, now_ms))
        return self.get(qid)

    def _change(self, qso_id: str, revision: int, action: str, by: str, now_ms: int, *, fields: dict | None = None,
                status: str | None = None) -> dict:
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self._row(qso_id)
            if row["revision"] != revision:
                raise StoreRefused("journal_conflict", "QSO modifié ailleurs entre-temps : relire puis recommencer")
            v = self._merge(row, fields or {})
            new_status = status or row["status"]
            if new_status == "valid" and not v["call"]:
                raise StoreRefused("journal_call", "indicatif obligatoire pour valider le QSO")
            if v["freq_hz"] is None or v["mode"] is None or v["time_on_ms"] is None:
                raise StoreRefused("journal_field", "fréquence, mode et heure de début obligatoires")
            self._history(row, action, by, now_ms)
            self.conn.execute(
                "UPDATE qso SET status = ?, call = ?, call_key = ?, time_on_ms = ?, time_off_ms = ?, freq_hz = ?,"
                " freq_rx_hz = ?, mode = ?, submode = ?, rst_sent = ?, rst_rcvd = ?, tx_pwr_w = ?, operator = ?,"
                " fields_json = ?, updated_ms = ?, revision = revision + 1 WHERE id = ?",
                (new_status, v["call"], v["call_key"], v["time_on_ms"], v["time_off_ms"], v["freq_hz"], v["freq_rx_hz"],
                 v["mode"], v["submode"], v["rst_sent"], v["rst_rcvd"], v["tx_pwr_w"], v["operator"], v["fields_json"],
                 now_ms, qso_id))
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        return self.get(qso_id)

    def update(self, qso_id: str, revision: int, fields: dict, *, by: str, now_ms: int) -> dict:
        if self._row(qso_id)["status"] == "deleted":
            raise StoreRefused("journal_status", "QSO supprimé : le restaurer d'abord")
        return self._change(qso_id, revision, "update", by, now_ms, fields=fields)

    def validate(self, qso_id: str, revision: int, *, by: str, now_ms: int, fields: dict | None = None) -> dict:
        if self._row(qso_id)["status"] != "draft":
            raise StoreRefused("journal_status", "seul un brouillon se valide")
        return self._change(qso_id, revision, "validate", by, now_ms, fields=fields, status="valid")

    def delete(self, qso_id: str, revision: int, *, by: str, now_ms: int) -> dict:
        if self._row(qso_id)["status"] == "deleted":
            raise StoreRefused("journal_status", "QSO déjà supprimé")
        return self._change(qso_id, revision, "delete", by, now_ms, status="deleted")

    def restore(self, qso_id: str, revision: int, *, by: str, now_ms: int) -> dict:
        row = self._row(qso_id)
        if row["status"] != "deleted":
            raise StoreRefused("journal_status", "QSO non supprimé")
        prev = self.conn.execute("SELECT before_json FROM qso_history WHERE qso_id = ? AND action = 'delete' "
                                 "ORDER BY revision DESC LIMIT 1", (qso_id,)).fetchone()
        status = json.loads(prev["before_json"])["status"] if prev else "draft"
        return self._change(qso_id, revision, "restore", by, now_ms, status=status)

    def add_tx(self, start_ms: int, end_ms: int | None, freq_hz: int, mode: str, *, operator: str | None,
               reason: str | None = None, power_w: float | None = None) -> None:
        self.conn.execute("INSERT INTO tx_log (start_ms, end_ms, freq_hz, mode, power_w, operator, end_reason) "
                          "VALUES (?, ?, ?, ?, ?, ?, ?)", (start_ms, end_ms, freq_hz, mode, power_w, operator, reason))

    def set_note(self, call: str, note: str, *, now_ms: int) -> str:
        if len(note) > NOTE_MAX:
            raise StoreRefused("journal_field", f"note : {NOTE_MAX} caractères au plus")
        key = model.base_call(call, self.activity)
        self.conn.execute("INSERT INTO correspondent (call_key, note, updated_ms) VALUES (?, ?, ?) "
                          "ON CONFLICT (call_key) DO UPDATE SET note = excluded.note, updated_ms = excluded.updated_ms",
                          (key, note, now_ms))
        return note

    # ------------------------------------------------------------- lectures
    def get(self, qso_id: str) -> dict:
        return self._to_dict(self._row(qso_id))

    def revisions(self, qso_id: str) -> list[dict]:
        rows = self.conn.execute("SELECT revision, changed_ms, changed_by, action FROM qso_history WHERE qso_id = ? "
                                 "ORDER BY revision", (qso_id,)).fetchall()
        return [dict(r) for r in rows]

    def list(self, *, status: str | None = None, call: str | None = None, before_ms: int | None = None,
             limit: int = 50) -> tuple[list[dict], bool]:
        """QSO du plus récent au plus ancien ; status None = brouillons et validés (jamais les supprimés)."""
        limit = max(1, min(LIST_MAX, int(limit)))
        where, args = [], []
        if status is None:
            where.append("status IN ('draft', 'valid')")
        else:
            where.append("status = ?")
            args.append(status)
        if call:
            where.append("call_key = ?")
            args.append(model.base_call(call, self.activity))
        if before_ms is not None:
            where.append("time_on_ms < ?")
            args.append(before_ms)
        rows = self.conn.execute(f"SELECT * FROM qso WHERE {' AND '.join(where)} ORDER BY time_on_ms DESC LIMIT ?",
                                 (*args, limit + 1)).fetchall()
        return [self._to_dict(r) for r in rows[:limit]], len(rows) > limit

    def drafts(self, limit: int = 30) -> list[dict]:
        return self.list(status="draft", limit=limit)[0]

    def history(self, call: str) -> dict:
        """Historique d'un correspondant : QSO validés, dernier, note permanente, équipement connu."""
        key = model.base_call(call, self.activity)
        count = self.conn.execute("SELECT COUNT(*) FROM qso WHERE call_key = ? AND status = 'valid'",
                                  (key,)).fetchone()[0]
        rows = self.conn.execute("SELECT * FROM qso WHERE call_key = ? AND status = 'valid' "
                                 "ORDER BY time_on_ms DESC LIMIT ?", (key, HISTORY_QSOS)).fetchall()
        corr = self.conn.execute("SELECT note, equipment_json FROM correspondent WHERE call_key = ?",
                                 (key,)).fetchone()
        qsos = [self._to_dict(r) for r in rows]
        return {"call_key": key, "count": count, "last": qsos[0] if qsos else None, "qsos": qsos,
                "note": corr["note"] if corr else "", "equipment": json.loads(corr["equipment_json"]) if corr else {}}

    def suggest(self, text: str, limit: int = SUGGEST_MAX) -> list[str]:
        """Indicatifs déjà validés qui contiennent `text` (grand clavier, lot J3) : ceux qui COMMENCENT par `text`
        d'abord, puis les plus récents."""
        pat = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = self.conn.execute(
            "SELECT call, MAX(time_on_ms) AS last FROM qso WHERE status = 'valid' AND call LIKE ? ESCAPE '\\' "
            "GROUP BY call ORDER BY (call LIKE ? ESCAPE '\\') DESC, last DESC LIMIT ?",
            (f"%{pat}%", f"{pat}%", limit)).fetchall()
        return [r[0] for r in rows]

    # ------------------------------------------------------------------ cache des annuaires (lot J4)
    def lookup_get(self, call_key: str, source: str) -> tuple[int, dict] | None:
        row = self.conn.execute("SELECT fetched_ms, data_json FROM lookup_cache WHERE call_key = ? AND source = ?",
                                (call_key, source)).fetchone()
        if row is None:
            return None
        try:
            return row[0], json.loads(row[1])
        except ValueError:
            return None

    def lookup_put(self, call_key: str, source: str, fetched_ms: int, data: dict) -> None:
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO lookup_cache (call_key, source, fetched_ms, data_json) "
                              "VALUES (?, ?, ?, ?)", (call_key, source, fetched_ms, json.dumps(data, ensure_ascii=False)))

    def lookup_purge(self, older_than_ms: int) -> int:
        """Fiches plus vieilles que la durée du cache : effacées (données personnelles, durée bornée)."""
        with self.conn:
            return self.conn.execute("DELETE FROM lookup_cache WHERE fetched_ms < ?", (older_than_ms,)).rowcount

    # ------------------------------------------------------------- file d'envoi (lot J6)
    def outbox_add(self, qso_id: str, revision: int, destinations: list[str], now_ms: int) -> int:
        """Met un QSO VALIDÉ en file pour chaque destination ; une seule fois par destination (une correction faite
        après l'envoi n'est pas renvoyée : à refaire dans le logiciel cible). Nombre de lignes ajoutées."""
        n = 0
        with self.conn:
            for dest in destinations:
                n += self.conn.execute(
                    "INSERT OR IGNORE INTO outbox (qso_id, destination, revision, state, tries, next_try_ms) "
                    "VALUES (?, ?, ?, 'pending', 0, ?)", (qso_id, dest, revision, now_ms)).rowcount
        return n

    def outbox_due(self, now_ms: int, limit: int = 50) -> list[dict]:
        rows = self.conn.execute("SELECT qso_id, destination, revision, tries FROM outbox WHERE state = 'pending' "
                                 "AND (next_try_ms IS NULL OR next_try_ms <= ?) ORDER BY next_try_ms, qso_id LIMIT ?",
                                 (now_ms, limit))
        return [dict(r) for r in rows]

    def outbox_set(self, qso_id: str, destination: str, state: str, *, tries: int, next_try_ms: int | None = None,
                   error: str | None = None) -> None:
        with self.conn:
            self.conn.execute("UPDATE outbox SET state = ?, tries = ?, next_try_ms = ?, last_error = ? "
                              "WHERE qso_id = ? AND destination = ?",
                              (state, tries, next_try_ms, error, qso_id, destination))

    def outbox_counts(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        for r in self.conn.execute("SELECT destination, state, COUNT(*) AS n FROM outbox GROUP BY destination, state"):
            out.setdefault(r["destination"], {})[r["state"]] = r["n"]
        return out

    def export(self, from_ms: int | None = None, to_ms: int | None = None) -> list[dict]:
        where, args = ["status = 'valid'"], []
        if from_ms is not None:
            where.append("time_on_ms >= ?")
            args.append(from_ms)
        if to_ms is not None:
            where.append("time_on_ms < ?")
            args.append(to_ms)
        rows = self.conn.execute(f"SELECT * FROM qso WHERE {' AND '.join(where)} ORDER BY time_on_ms", args)
        return [self._to_dict(r) for r in rows]
