# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Schéma SQLite du journal (contrat docs/protocole-journal.md § 6) : une base par activité,
<state_dir>/journal/journal-ra.sqlite et journal-cb.sqlite, écrites par le module « journal » seul (lot J1).

Heures en millisecondes UTC, fréquences en Hz. Un QSO n'est jamais effacé : `status` = « deleted », et chaque
changement garde l'état d'avant dans `qso_history` (corrections tracées, cahier § 11).
"""
from __future__ import annotations

import sqlite3

SCHEMA_VERSION = 1

DDL = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS qso (
    id           TEXT PRIMARY KEY,                -- identifiant unique (UUID), APP_OPENREMOTETRX_QSO_ID
    status       TEXT NOT NULL CHECK (status IN ('draft', 'valid', 'deleted')),
    origin       TEXT NOT NULL CHECK (origin IN ('probable', 'mark', 'manual', 'decoded', 'import')),
    call         TEXT,                            -- NULL tant qu'un brouillon n'a pas d'indicatif
    call_key     TEXT,                            -- model.base_call : historique d'un correspondant
    time_on_ms   INTEGER NOT NULL,
    time_off_ms  INTEGER,
    freq_hz      INTEGER NOT NULL,
    freq_rx_hz   INTEGER,
    mode         TEXT NOT NULL,                   -- MODE ADIF
    submode      TEXT,
    rst_sent     TEXT,
    rst_rcvd     TEXT,
    tx_pwr_w     REAL,
    profile      TEXT,                            -- profil de station (indicatif, locator, matériel)
    operator     TEXT,                            -- compte connecté qui opérait
    fields_json  TEXT NOT NULL DEFAULT '{}',      -- autres champs du QSO (noms du contrat § 3)
    created_ms   INTEGER NOT NULL,
    updated_ms   INTEGER NOT NULL,
    revision     INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS qso_call ON qso (call_key, time_on_ms);
CREATE INDEX IF NOT EXISTS qso_time ON qso (time_on_ms);
CREATE INDEX IF NOT EXISTS qso_status ON qso (status, time_on_ms);

CREATE TABLE IF NOT EXISTS qso_history (
    qso_id       TEXT NOT NULL REFERENCES qso (id),
    revision     INTEGER NOT NULL,                -- révision REMPLACÉE
    changed_ms   INTEGER NOT NULL,
    changed_by   TEXT NOT NULL,                   -- compte, ou « station »
    action       TEXT NOT NULL CHECK (action IN ('update', 'validate', 'delete', 'restore')),
    before_json  TEXT NOT NULL,                   -- ligne complète avant le changement
    PRIMARY KEY (qso_id, revision)
);

CREATE TABLE IF NOT EXISTS correspondent (
    call_key     TEXT PRIMARY KEY,
    note         TEXT NOT NULL DEFAULT '',        -- note permanente sur l'opérateur
    equipment_json TEXT NOT NULL DEFAULT '{}',    -- dernier équipement connu (cahier § 7)
    updated_ms   INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS tx_log (               -- journal technique de TOUTES les émissions
    start_ms     INTEGER NOT NULL,
    end_ms       INTEGER,
    freq_hz      INTEGER NOT NULL,
    mode         TEXT NOT NULL,                   -- mode du poste (Hamlib)
    power_w      REAL,
    operator     TEXT,
    end_reason   TEXT                             -- motif de fin donné par la station (toggle, TOT, coupure…)
);
CREATE INDEX IF NOT EXISTS tx_log_start ON tx_log (start_ms);

CREATE TABLE IF NOT EXISTS lookup_cache (
    call_key     TEXT NOT NULL,
    source       TEXT NOT NULL,                   -- hamqth, qrz…
    fetched_ms   INTEGER NOT NULL,
    data_json    TEXT NOT NULL,
    PRIMARY KEY (call_key, source)
);

CREATE TABLE IF NOT EXISTS outbox (               -- file d'envoi par destination
    qso_id       TEXT NOT NULL REFERENCES qso (id),
    destination  TEXT NOT NULL,                   -- identifiant de la fiche de destination
    revision     INTEGER NOT NULL,                -- révision du QSO à envoyer
    state        TEXT NOT NULL CHECK (state IN ('pending', 'sent', 'failed', 'skipped')),
    tries        INTEGER NOT NULL DEFAULT 0,
    next_try_ms  INTEGER,
    last_error   TEXT,
    PRIMARY KEY (qso_id, destination)
);
"""


def create(conn: sqlite3.Connection) -> None:
    """Crée (ou complète) une base vide et note la version du schéma."""
    conn.executescript(DDL)
    conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
    conn.commit()
