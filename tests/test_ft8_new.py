# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""FT8 lot W3c : filtre « Nouveaux » (champ `new` des messages décodés) d'après le journal de trafic."""
from __future__ import annotations

from types import SimpleNamespace

from trxstation.ft8.messages import Enricher
from trxstation.ft8.worked import Worked
from trxstation.journal import fields as fieldsmod
from trxstation.journal.store import JournalStore

F20 = 14_074_000
F11 = 27_255_000
COUNTRIES = {"K": "United States", "W": "United States", "EA": "Spain", "JA": "Japan", "F": "France"}


def cty():
    def lookup(call):
        for pre in sorted(COUNTRIES, key=len, reverse=True):
            if call.upper().startswith(pre):
                return SimpleNamespace(entity=SimpleNamespace(name=COUNTRIES[pre]))
        return None
    return SimpleNamespace(lookup=lookup)


def add(store: JournalStore, call: str, freq: int, valid: bool = True, t: int = 1_797_590_115_000) -> None:
    f = fieldsmod.clean({"call": call, "freq_hz": freq, "mode": "FT8", "time_on_ms": t}, store.activity)
    q = store.create("manual", f, by="op", now_ms=t)
    if valid:
        store.validate(q["id"], q["revision"], by="op", now_ms=t)


def test_new_country_new_call_or_already_worked(tmp_path):
    s = JournalStore(tmp_path / "journal-ra.sqlite", "ra")
    add(s, "K1ABC", F20)
    add(s, "EA3/F4XYZ/P", F20)                          # indicatif de base F4XYZ, pays d'après l'indicatif entier
    add(s, "JA1ZZZ", F20, valid=False)                  # brouillon : pas un contact confirmé
    w = Worked(tmp_path, cty())
    w.refresh(F20)
    assert w.new("K1ABC", "United States", F20) is False
    assert w.new("K1ABC/P", "United States", F20) is False          # même correspondant
    assert w.new("W2DEF", "United States", F20) == "call"           # pays déjà contacté, indicatif nouveau
    assert w.new("JA1ZZZ", "Japan", F20) == "country"               # le brouillon ne compte pas
    assert w.new("EA5QQQ", "Spain", F20) == "call"                  # Espagne contactée par EA3/F4XYZ/P
    assert w.new("F4XYZ", "France", F20) == "country"
    assert w.new("ZZ9ZZ", None, F20) == "call"                      # pays inconnu : seulement l'indicatif
    assert w.new("F4AAA", "France", F20, mycall="F4AAA/P") is None  # notre indicatif
    assert w.new("", None, F20) is None and w.new("K1ABC", "United States", None) is None
    s.close()


def test_journal_absent_then_created_then_changed(tmp_path):
    w = Worked(tmp_path, cty())
    w.refresh(F20)
    assert w.new("K1ABC", "United States", F20) is None            # pas de journal : inconnu, jamais « nouveau »
    s = JournalStore(tmp_path / "journal-ra.sqlite", "ra")
    w.refresh(F20)
    assert w.new("K1ABC", "United States", F20) == "country"        # journal vide : tout est nouveau
    add(s, "K1ABC", F20)
    w.refresh(F20)                                                  # fichier changé : relu
    assert w.new("K1ABC", "United States", F20) is False
    s.close()


def test_cb_activity_has_calls_only_and_its_own_file(tmp_path):
    ra = JournalStore(tmp_path / "journal-ra.sqlite", "ra")
    cb = JournalStore(tmp_path / "journal-cb.sqlite", "cb")
    add(ra, "K1ABC", F20)
    add(cb, "14AT123", F11)
    w = Worked(tmp_path, cty())
    w.refresh(F11)
    assert w.new("14AT123", None, F11) is False
    assert w.new("K1ABC", "United States", F11) == "call"           # contacté en radioamateur, pas en CB
    assert w.new("K9XYZ", "United States", F11) == "call"           # CB : jamais « pays »
    w.refresh(F20)
    assert w.new("K1ABC", "United States", F20) is False
    ra.close(); cb.close()


def test_unreadable_journal_keeps_the_last_snapshot(tmp_path):
    s = JournalStore(tmp_path / "journal-ra.sqlite", "ra")
    add(s, "K1ABC", F20)
    s.close()
    w = Worked(tmp_path, cty())
    w.refresh(F20)
    assert w.new("K1ABC", "United States", F20) is False
    (tmp_path / "journal-ra.sqlite").write_bytes(b"pas une base sqlite" * 100)
    w.refresh(F20)                                                  # illisible : dernier relevé gardé, rien ne casse
    assert w.new("K1ABC", "United States", F20) is False


def test_enricher_fills_new_and_never_breaks_a_decode(tmp_path):
    s = JournalStore(tmp_path / "journal-ra.sqlite", "ra")
    add(s, "K1ABC", F20)
    e = Enricher("F4AAA", "JN18", cty(), worked=Worked(tmp_path, cty()))
    e.freq_hz = F20
    e.refresh(F20)
    item = lambda m: e.item(m, db=-5, dt=0.1, hz=1200, decoder="ft8_lib", pass_no=1)
    assert item("CQ K1ABC FN42")["new"] is False
    assert item("CQ JA1ZZZ PM95")["new"] == "country"
    assert item("CQ W2DEF FN31")["new"] == "call"
    assert item("CQ F4AAA JN18")["new"] is None                    # notre propre CQ
    assert item("TNX BOB 73 GL")["new"] is None                    # texte libre : pas d'émetteur
    assert Enricher().item("CQ K1ABC FN42", db=0, dt=0, hz=1, decoder="jt9", pass_no=1)["new"] is None
    broken = Enricher("F4AAA", "JN18", cty(), worked=SimpleNamespace(new=lambda *a: 1 / 0, refresh=lambda f: None))
    broken.freq_hz = F20
    assert broken.item("CQ K1ABC FN42", db=0, dt=0, hz=1, decoder="jt9", pass_no=1)["new"] is None
    s.close()
