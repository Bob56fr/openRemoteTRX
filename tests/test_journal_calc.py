# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Journal de trafic, lot J0 : calculs purs et vecteurs (docs/protocole-journal.md)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from trxstation.journal import adif, geo, model, probable, schema, vectors

VECTORS = Path(__file__).resolve().parent / "protocol" / "journal_vectors.json"


def test_published_vectors_are_up_to_date():
    published = json.loads(VECTORS.read_text(encoding="utf-8"))
    rebuilt = json.loads(json.dumps(vectors.build(), ensure_ascii=False))
    assert published == rebuilt, "refabriquer : python -m trxstation.journal.vectors"


def test_every_adif_record_reads_back_to_the_same_qso():
    for q in vectors.QSOS:
        header, recs = adif.parse(adif.encode_record(adif.qso_fields(q)))
        assert header == {} and len(recs) == 1
        assert adif.record_to_qso(recs[0]) == q


def test_a_whole_file_keeps_its_header_and_all_its_qsos():
    text = adif.encode_file(vectors.QSOS, version="0.355.0", created_ms=vectors.T0)
    header, recs = adif.parse(text.encode("utf-8"))
    assert header["ADIF_VER"] == adif.ADIF_VER and header["PROGRAMID"] == "openRemoteTRX"
    assert [adif.record_to_qso(r) for r in recs] == vectors.QSOS


def test_lengths_are_counted_in_utf8_bytes_and_read_in_characters_too():
    assert adif.encode_field("COMMENT", "Très") == "<COMMENT:5>Très"
    # un autre logiciel qui compte en caractères
    _, recs = adif.parse("<CALL:5>F4ABC <QSO_DATE:8>20260829 <COMMENT:4>Très <MODE:3>SSB <EOR>")
    assert recs[0]["COMMENT"] == "Très" and recs[0]["MODE"] == "SSB"


def test_foreign_records_without_our_fields():
    _, recs = adif.parse("<call:6>EA8XYZ<qso_date:8>20260829<time_on:4>1040<freq:6>27.555<mode:2>AM<eor>")
    q = adif.record_to_qso(recs[0])
    assert q["call"] == "EA8XYZ" and q["activity"] == "cb" and q["freq_hz"] == 27555000
    assert q["time_on_ms"] == vectors.T0 and q["id"] is None


def test_a_field_longer_than_the_file_is_refused():
    with pytest.raises(adif.AdifError):
        adif.parse("<CALL:40>F4ABC <EOR>")


def test_a_comment_that_looks_like_our_copy_is_kept_for_a_foreign_record():
    _, recs = adif.parse("<CALL:5>F4ABC <QSO_DATE:8>20260829 <FREQ:4>14.2 <MODE:3>SSB "
                         "<COMMENT:20>x [openRemoteTRX: a] <EOR>")
    assert adif.record_to_qso(recs[0])["comment"] == "x [openRemoteTRX: a]"


def test_schema_creates_and_completes_a_database():
    conn = sqlite3.connect(":memory:")
    schema.create(conn)
    schema.create(conn)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"meta", "qso", "qso_history", "correspondent", "tx_log", "lookup_cache", "outbox"} <= tables
    assert conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone() == ("1",)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO qso (id, status, origin, time_on_ms, freq_hz, mode, created_ms, updated_ms) "
                     "VALUES ('x', 'perdu', 'manual', 0, 0, 'SSB', 0, 0)")


def test_thresholds_are_bounded():
    probable.Thresholds().check()
    for bad in ({"min_passes": 0}, {"close_after_s": 10}, {"freq_tol_hz": 9000}):
        with pytest.raises(ValueError):
            probable.Thresholds(**bad).check()


def test_an_open_draft_is_not_closed_while_transmitting():
    tr = probable.Tracker()
    tr.tx_on(0, 14195000, "USB"), tr.tx_off(10), tr.tx_on(20, 14195000, "USB"), tr.tx_off(30)
    tr.tx_on(40, 14195000, "USB")
    assert tr.tick(5000) == []
    assert tr.tx_off(5010)[0][0] == "updated"


def test_unknown_activity_is_an_error():
    with pytest.raises(ValueError):
        model.normalize_call("F4ABC", "swl")


def test_locator_azimuth_of_a_due_north_square():
    assert geo.azimuth_deg("IN87", "IN89") == 0 and geo.distance_km("IN87", "IN89") == 222
