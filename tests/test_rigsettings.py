# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Réglages de menu du poste (docs/bascule-distant-cahier-des-charges.md, lot 1 : réorganisation neutre) : données dans
les fiches `[remote_settings]`, validées strictement ; logique sans marque ni modèle hors des dialectes."""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

from trxstation import rigsettings, rigspec
from trxstation.rigsettings import RigSettingsError, all_models, load, parse, second_port_reads, second_port_settings
from trxstation.rigsettings.checks import data_mod_check
from trxstation.rigsettings.tot import allowed_raw_commands

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "trxstation" / "rigsettings"


def _good() -> dict:
    return {"dialect": "civ_menu", "address": 0xB6, "menus": {"data_mod": {
        "role": "modulation_source", "menu": "00 85", "label": "DATA MOD",
        "values": {"0": ["MIC", "local_mic"], "1": ["USB", "remote_ok"]}, "remote": 1, "verified_read": True}}}


def test_every_delivered_sheet_is_valid_and_ignored_by_the_rig_spec():
    for path in sorted((ROOT / "trxstation" / "rigspec" / "models").glob("*.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        parse(data.get("remote_settings"), path.name)
        assert "remote_settings" not in rigspec.load(int(path.stem)).to_dict()     # jamais envoyé dans hello.rig_spec


def test_ic7300mk2_settings_are_those_read_on_the_rig():
    known = load(3094)
    assert known.dialect == "civ_menu" and known.address == 0xB6
    assert {s.id: (s.role, s.menu.hex()) for s in known.settings} == {
        "data_mod": ("modulation_source", "0085"), "tuner_switch": ("tuner_auto", "0037"),
        "ptt_start": ("tuner_ptt_start", "0038"), "tot": ("rig_tot", "0032")}
    mod = known.by_role("modulation_source")
    # MIC,USB laisse le micro du shack ouvert (relevé de l'utilisateur, 2026-12-01) : comme MIC
    assert [v for v, (_, cls) in mod.values.items() if cls == "local_mic"] == [0, 3, 4]
    assert known.by_role("auto_power_off") is None                       # pas de ce menu sur ce poste
    assert all(s.verified_write for s in known.settings)                 # écriture prouvée le 2026-12-01 (trx-qualif --menus)


def test_second_port_reads_are_unchanged():
    # avant le lot 1 : exactement les trois menus de spectrum/menus.py (TOT lu par le port A)
    assert second_port_reads() == {b"\x00\x37", b"\x00\x38", b"\x00\x85"}
    assert [s.id for s in second_port_settings(3094)] == ["data_mod", "tuner_switch", "ptt_start"]
    assert second_port_settings(3085) == () and second_port_settings(1042) == ()


def test_raw_commands_are_the_two_tot_reads():
    assert allowed_raw_commands() == {"W \\0xFE\\0xFE\\0xB6\\0xE0\\0x1A\\0x05\\0x00\\0x32\\0xFD 19",
                                      "W \\0xFE\\0xFE\\0xA4\\0xE0\\0x1A\\0x05\\0x00\\0x43\\0xFD 19"}


def test_data_mod_notice_is_the_same_for_mic_usb():
    assert data_mod_check(3094, {"data_mod": 3}) == ("data_mod", {"valeur": "MIC,USB", "attendu": "USB"})


@pytest.mark.parametrize("change", [
    lambda d: d.update(dialect="yaesu"),
    lambda d: d.update(address=0x100),
    lambda d: d["menus"]["data_mod"].update(role="volume"),
    lambda d: d["menus"]["data_mod"].update(menu="00 8"),
    lambda d: d["menus"]["data_mod"].update(remote=0),                    # valeur pour le distant de classe local_mic
    lambda d: d["menus"]["data_mod"].update(values={"0": ["MIC", "micro"]}),
    lambda d: d["menus"]["data_mod"].update(verified_write=True, remote=None),
    lambda d: d["menus"]["data_mod"].update(minutes={"0": 0}),            # minutes : TOT seulement
    lambda d: d["menus"]["data_mod"].update(write="00 85 01"),            # champ inconnu
    lambda d: d["menus"].update(copy={**d["menus"]["data_mod"], "menu": "00 86"}),   # deux réglages, même rôle
])
def test_bad_sections_are_refused(change):
    data = _good()
    change(data)
    with pytest.raises(RigSettingsError):
        parse(data)


def test_tot_needs_minutes_matching_the_off_class():
    data = _good()
    data["menus"] = {"tot": {"role": "rig_tot", "menu": "00 32", "label": "TOT",
                             "values": {"0": ["OFF", "off"], "1": ["3 min", "remote_ok"]}, "remote": 1,
                             "minutes": {"0": 0, "1": 3}}}
    assert parse(data).by_role("rig_tot").minutes == {0: 0, 1: 3}
    data["menus"]["tot"]["minutes"] = {"0": 3, "1": 3}
    with pytest.raises(RigSettingsError):
        parse(data)


def test_logic_has_no_brand_model_or_frame_outside_the_dialects():
    """§ 4.5 du cahier : aucun nom de marque, numéro de modèle Hamlib ni octet de trame dans rigsettings/ hors de
    dialects/ (commentaires et textes compris)."""
    brands = re.compile(r"\b(icom|yaesu|kenwood|elecraft|xiegu|ic-\d|ftdx|ts-\d)", re.IGNORECASE)
    frames = re.compile(r"\\x[0-9a-fA-F]{2}|0x[0-9A-Fa-f]{2}\b|\b(?:1042|3073|3085|3094|1040|1044)\b")
    for path in PACKAGE.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not brands.search(text), (path.name, brands.search(text).group(0))
        assert not frames.search(text), (path.name, frames.search(text).group(0))
    assert set(rigsettings.dialects.DIALECTS) == {"civ_menu", "ascii_ex"}


def test_all_models_lists_only_sheets_with_settings():
    assert set(all_models()) == {1042, 3085, 3094}


def test_ascii_dialect_reads_menus_and_never_writes():
    from trxstation.rigsettings.dialects import ascii_ex
    known = load(1042)
    ssb, data = known.by_role("modulation_source", "USB"), known.by_role("modulation_source", "PKTUSB")
    assert (ssb.id, data.id) == ("ssb_mod_source", "data_mod_source")
    assert known.by_role("modulation_source", "FM") is None
    assert ascii_ex.read_command(0, ssb) == "w EX010113;"
    assert ascii_ex.parse_read(0, ssb, "EX0101131;") == 1
    assert ascii_ex.parse_read(0, ssb, "?;") is None and ascii_ex.parse_read(0, ssb, "EX0101141;") is None
    assert not any(s.verified_read or s.verified_write for s in known.settings)   # jamais lus sur un vrai poste
    with pytest.raises(ValueError):
        ascii_ex.write_command(0, ssb, 1)
    data = {"dialect": "ascii_ex", "menus": {"x": {"role": "modulation_source", "menu": "01 01 13", "digits": 1,
            "label": "X", "values": {"0": ["MIC", "local_mic"], "1": ["REAR", "remote_ok"]}, "remote": 1,
            "verified_read": True, "verified_write": True}}}
    with pytest.raises(RigSettingsError):
        parse(data)                                       # dialecte en lecture seule : écriture refusée dans la fiche


def test_civ_values_are_bcd_and_writes_only_for_proven_settings():
    from trxstation.rigsettings import allowed_commands
    from trxstation.rigsettings.dialects import civ_menu
    assert civ_menu.to_bcd(10) == 0x10 and civ_menu.from_bcd(0x25) == 25 and civ_menu.from_bcd(0x0A) is None
    s = load(3094).by_id("data_mod")
    assert civ_menu.write_command(0xB6, s, 1) == "W \\0xFE\\0xFE\\0xB6\\0xE0\\0x1A\\0x05\\0x00\\0x85\\0x01\\0xFD 16"
    with pytest.raises(ValueError):
        civ_menu.write_command(0xB6, s, 9)                # valeur hors de la fiche
    ack = "\\0xFE\\0xFE\\0xB6\\0xE0\\0x1A\\0x05\\0x00\\0x85\\0x01\\0xFD\\0xFE\\0xFE\\0xE0\\0xB6\\0xFB\\0xFD"
    assert civ_menu.parse_write(0xB6, s, ack) is True
    assert civ_menu.parse_write(0xB6, s, ack.replace("0xFB", "0xFA")) is False
    assert civ_menu.parse_write(0xB6, s, "") is None
    writes = {c for c in allowed_commands() if c.startswith("W ") and c.endswith(" 16")}
    assert len(writes) == 16 and all("0xB6" in c for c in writes)        # IC-7300MK2 seul, ses 4 menus prouvés


def test_several_settings_of_one_role_need_distinct_modes():
    base = {"role": "modulation_source", "label": "X", "values": {"0": ["MIC", "local_mic"], "1": ["USB", "remote_ok"]}}
    ok = {"dialect": "civ_menu", "menus": {"a": {**base, "menu": "00 85", "modes": ["PKTUSB"]},
                                          "b": {**base, "menu": "00 84", "modes": ["USB"]}}}
    assert len(parse(ok).all_of("modulation_source")) == 2
    for modes in ((["USB"], ["USB"]), (["PKTUSB"], [])):
        bad = {"dialect": "civ_menu", "menus": {"a": {**base, "menu": "00 85", "modes": modes[0]},
                                               "b": {**base, "menu": "00 84", "modes": modes[1]}}}
        with pytest.raises(RigSettingsError):
            parse(bad)
