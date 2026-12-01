# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Essai des réglages de menu à la qualification (`trx-qualif --menus`, lot 6 du cahier bascule-distant § 10-11) :
lecture confirmée à l'afficheur AVANT toute écriture, écriture puis remise confirmées, aucune émission, liste fermée
propre à la qualification (jamais utilisée par la passerelle), micrologiciel recopié."""
from __future__ import annotations

import asyncio
import contextlib
import json
from pathlib import Path

from trxstation import config as cfgmod
from trxstation import rigsettings
from trxstation.devtools.fake_rigctld import FakeRigctld
from trxstation.gateway.cat.client import RigctldClient
from trxstation.qualif.menus import run_menus, trial_value

ROOT = Path(__file__).resolve().parent.parent
KNOWN = rigsettings.load(3094)


def frame(menu: bytes) -> bytes:
    return bytes([0xFE, 0xFE, 0xB6, 0xE0, 0x1A, 0x05]) + menu + b"\xFD"


DATA_MOD, TUNER, PTT_START, TOT = (frame(m) for m in (b"\x00\x85", b"\x00\x37", b"\x00\x38", b"\x00\x32"))


def _run(tmp_path, answers, *, ptt=0, prepare=None):
    cfg = cfgmod.Config()
    cfg.rig.model = 3094
    fake = FakeRigctld()
    fake.civ_menus.update({DATA_MOD: 0, TUNER: 1, PTT_START: 0, TOT: 1})
    fake.ptt = ptt
    if prepare:
        prepare(fake)
    replies = iter(answers)
    out: list[str] = []

    async def scenario():
        port = await fake.start()

        @contextlib.asynccontextmanager
        async def session():
            yield "127.0.0.1", port
        try:
            code = await run_menus(cfg, tmp_path, session=session(), ask=lambda _: next(replies, ""), out=out.append,
                                   client_factory=lambda h, p: RigctldClient(h, p, timeout=2.0))
        finally:
            await fake.stop()
        return code
    code = asyncio.run(scenario())
    return code, fake, out


FIRMWARE = ["1.10", "1.02", "1.05", "1.00", "1.01"]
ALL_YES = ["OUI", *FIRMWARE] + ["o", "o", "o", "o"] * 4


def test_everything_confirmed_proves_read_and_write_and_puts_every_value_back(tmp_path):
    code, fake, out = _run(tmp_path, ALL_YES)
    assert code == 0
    assert (fake.civ_menus[DATA_MOD], fake.civ_menus[TUNER], fake.civ_menus[PTT_START], fake.civ_menus[TOT]) == (0, 1, 0, 1)
    written = {w[6:8]: w[8] for w in fake.civ_writes}
    assert written[b"\x00\x85"] == 0 and written[b"\x00\x38"] == 0            # dernière écriture = origine remise
    assert len(fake.civ_writes) == 8                                           # une écriture d'essai + une remise
    folder = next(tmp_path.glob("menus-3094-*"))
    report = json.loads((folder / "resultat.json").read_text(encoding="utf-8"))
    assert report["firmware"] == dict(zip(rigsettings.firmware(3094)[0], FIRMWARE))
    assert all(r["verified_read"] and r["verified_write"] for r in report["results"])
    extract = (folder / "fiche-extrait.toml").read_text(encoding="utf-8")
    assert extract.count("verified_write = true") == 4 and "[remote_settings.menus.data_mod]" in extract
    assert fake.ptt_set_calls == 0                                             # jamais de PTT


def test_a_reading_not_confirmed_on_the_display_is_never_written(tmp_path):
    answers = ["OUI", *FIRMWARE, "n"] + ["o", "o", "o", "o"] * 3              # DATA MOD : « non, pas l'afficheur »
    code, fake, out = _run(tmp_path, answers)
    assert code == 1
    assert all(w[6:8] != b"\x00\x85" for w in fake.civ_writes)
    assert any("jamais écrit" in line for line in out)


def test_a_rig_in_transmit_stops_everything_before_any_write(tmp_path):
    code, fake, out = _run(tmp_path, ALL_YES, ptt=1)
    assert code == 1 and fake.civ_writes == []
    assert any("réception" in line for line in out)


def test_cancel_reads_nothing(tmp_path):
    code, fake, out = _run(tmp_path, ["non"])
    assert code == 1 and fake.civ_writes == [] and not list(tmp_path.glob("menus-*"))


def test_a_value_that_cannot_be_put_back_is_reported_loudly(tmp_path):
    def stuck(fake):
        fake.civ_write_ignored = True             # le poste acquitte mais ne change rien : écriture non prouvée
    code, fake, out = _run(tmp_path, ALL_YES, prepare=stuck)
    assert code == 1
    report = json.loads((next(tmp_path.glob("menus-3094-*")) / "resultat.json").read_text(encoding="utf-8"))
    assert not any(r["verified_write"] for r in report["results"])
    assert all(r["restored"] is not False for r in report["results"])     # rien n'a bougé : rien à remettre


def test_test_value_never_picks_the_rig_microphone_nor_off():
    data_mod, tot = KNOWN.by_id("data_mod"), KNOWN.by_id("tot")
    assert trial_value(data_mod, 0) == 1                                    # MIC -> USB (valeur du distant)
    assert trial_value(data_mod, 1) == 2                                    # déjà USB -> ACC, jamais MIC ni MIC,USB
    assert trial_value(tot, 1) == 2                                         # déjà 3 min -> 5 min, jamais OFF


def test_qualification_commands_are_a_separate_closed_list_never_used_by_the_gateway():
    q, gateway = rigsettings.qualification_commands(), rigsettings.allowed_commands()
    writes = {c for c in q if c.startswith("W ") and c.endswith(" 16")}
    proven = {c for c in gateway if c.startswith("W ") and c.endswith(" 16")}
    assert proven < writes                         # la passerelle : seulement les menus dont l'écriture est prouvée
    assert not any("0xA4" in c for c in proven)                         # IC-705 : TOT pas encore qualifié
    assert all(c in q for c in gateway)
    assert not any(c.startswith("w ") and c[-2].isdigit() and len(c) > 12 for c in q)   # Yaesu : lecture seule
    for path in (ROOT / "trxstation" / "gateway").rglob("*.py"):
        if path.name != "client.py":
            assert "send_raw_qualification" not in path.read_text(encoding="utf-8"), path
