# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Installation express, lot E0 (étape 555) : section [express], bandes par défaut, liste publiée et sa signature."""
from __future__ import annotations

import base64
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_express_list as builder  # noqa: E402
from trxstation import express  # noqa: E402
from trxstation.update import signing  # noqa: E402

GOOD_SECTION = {"qualified": True, "station_min": "0.418.0",
                "usb": [{"vid": "0C26", "pid": "0052", "interface": "00", "product": "IC-7300MK2"}],
                "ident": "civ", "civ_address": 0xB6, "speeds": [115200], "ptt": "cat", "audio": "usb_sibling",
                "tx_modes": ["PKTUSB"], "max_power_w": 100, "checks": ["data_mod"], "verified": True,
                "source": "essai"}


# ------------------------------------------------------------------ données livrées

def test_shipped_list_is_fresh_signed_or_not_and_identical_in_both_places():
    assert builder.stale() == []
    assert (ROOT / "docs/site/express/postes.json").read_bytes().replace(b"\r\n", b"\n") == \
        (ROOT / "trxstation/express/postes.json").read_bytes().replace(b"\r\n", b"\n")


def test_shipped_list_reads_and_the_ic7300mk2_is_qualified():
    rig_list = express.shipped_list()
    rig = rig_list.find(3094)
    assert rig is not None and rig.category == "qualifie" and rig.express is not None
    assert rig.express.civ_address == 0xB6 and rig.express.ptt == "cat" and rig.express.usb[0].interface == "00"
    assert all(r.category == "compatible" for r in rig_list.rigs if r.model != 3094)


def test_rigs_set_aside_by_the_user_are_not_listed():
    assert express.shipped_list().find(3070) is None      # IC-7100 : accord du coupleur sans PTT (2026-12-16)


def test_every_shipped_section_is_valid_and_its_checks_exist():
    sections = express.sections()
    assert 3094 in sections and sections[3094].qualified
    assert set(sections[3094].checks) <= {"data_mod", "tot", "tuner_switch", "ptt_start"}


def test_default_bands_follow_the_decisions_of_the_user():
    bands = express.default_bands()
    def covered(mhz: float) -> bool:
        return any(b.low_mhz <= mhz <= b.high_mhz for b in bands)
    cb = next(b for b in bands if b.name == "CB 11m")
    assert (cb.low_mhz, cb.high_mhz) == (26.0, 27.999)                  # décision 13
    assert covered(3.9) and covered(7.25) and covered(52.0) and covered(147.0) and covered(445.0)   # décision 12
    assert not covered(6.7) and not covered(3.45)                       # 45 m et 85 m : jamais par défaut (décision 6)
    assert all(a.high_mhz < b.low_mhz for a, b in zip(bands, bands[1:]))


def test_rigspec_ignores_the_express_section():
    from trxstation import rigspec
    assert rigspec.load(3094).name == "Icom IC-7300MK2"
    assert "express" not in rigspec.load(3094).to_dict()


# ------------------------------------------------------------------ section [express]

@pytest.mark.parametrize("change, message", [
    ({"ptt": "rts"}, "ptt"),
    ({"bands": []}, "inconnu"),
    ({"civ_address": 0xE0}, "civ_address"),
    ({"ident": "ascii"}, "cat_id"),
    ({"speeds": [1200]}, "speeds"),
    ({"usb": [{"vid": "0c26", "pid": "0052"}]}, "vid"),
    ({"verified": False}, "verified"),
    ({"source": ""}, "verified"),
    ({"station_min": "1.2"}, "station_min"),
    ({"checks": ["DATA MOD"]}, "checks"),
])
def test_bad_sections_are_refused(change, message):
    with pytest.raises(express.ExpressError, match=message):
        express.parse_section({**GOOD_SECTION, **change})


def test_unknown_check_key_is_refused(tmp_path):
    (tmp_path / "9999.toml").write_text(
        'format = 1\nmodel = 9999\n[express]\nqualified = false\nstation_min = "1.0.0"\n'
        'usb = [{ vid = "1234", pid = "5678" }]\nident = "ascii"\ncat_id = "ID0123;"\nspeeds = [9600]\n'
        'checks = ["absent"]\n', encoding="utf-8")
    with pytest.raises(express.ExpressError, match="checks inconnus"):
        express.load_section(9999, tmp_path)


# ------------------------------------------------------------------ liste publiée : lecture stricte

def _list(**top) -> dict:
    data = json.loads(express.LIST_FILE.read_text(encoding="utf-8"))
    data.update(top)
    return data


@pytest.mark.parametrize("mutate, message", [
    (lambda d: d.update(type="autre"), "type"),
    (lambda d: d.update(bands=[]), "tête"),
    (lambda d: d.update(seq=0), "seq"),
    (lambda d: d.update(date="hier"), "date"),
    (lambda d: d["rigs"][0].update(ptt="rts"), "ptt"),
    (lambda d: d["rigs"][0].update(bands=[[26.0, 28.0]]), "refusé"),
    (lambda d: d["rigs"][0].update(port="/dev/ttyUSB0"), "refusé"),
    (lambda d: d["rigs"][0].update(category="autre"), "category"),
    (lambda d: d["rigs"].append(dict(d["rigs"][0])), "double"),
    (lambda d: d["rigs"][1].update(civ_address=0x00, ident="civ"), "civ_address"),
    (lambda d: d["rigs"][1].update(usb=[]), "refusé"),
])
def test_bad_lists_are_refused_whole(mutate, message):
    data = _list()
    mutate(data)
    with pytest.raises(express.ExpressError, match=message):
        express.parse_list(json.dumps(data))


def test_oversized_or_unreadable_lists_are_refused():
    with pytest.raises(express.ExpressError, match="trop grand"):
        express.parse_list(b"{" + b" " * (express.MAX_LIST_BYTES + 1))
    with pytest.raises(express.ExpressError, match="illisible"):
        express.parse_list("{pas du json")


def test_choose_never_goes_back_to_an_older_list():
    old, new = express.RigList(3, "2026-12-01", ()), express.RigList(4, "2026-12-16", ())
    assert express.choose(old, new) is new
    assert express.choose(new, old) is new                              # rejeu d'une liste plus ancienne : refusé
    assert express.choose(None, old) is old and express.choose(old, None) is old


def test_seq_only_moves_when_the_rigs_change():
    rigs = builder.collect()
    first = builder.render(rigs, None, "2026-12-16")
    assert builder.render(rigs, first, "2027-01-01") == first
    changed = builder.render(rigs[:-1], first, "2027-01-01")
    assert json.loads(changed)["seq"] == 2 and json.loads(changed)["date"] == "2027-01-01"


# ------------------------------------------------------------------ signature

def _key():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    private = Ed25519PrivateKey.generate()
    raw = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return private, (base64.b64encode(raw).decode("ascii"),)


def _signed(tmp_path: Path, text: str, private, name: str = "postes.json", version: str | None = None) -> str:
    path = tmp_path / name
    path.write_bytes(text.encode("utf-8"))
    return signing.sign_file(path, version or str(json.loads(text)["seq"]), private)


def test_signed_list_is_accepted_and_any_change_is_refused(tmp_path):
    pytest.importorskip("cryptography")
    private, keys = _key()
    text = express.LIST_FILE.read_bytes().replace(b"\r\n", b"\n").decode("utf-8")
    sig = _signed(tmp_path, text, private)
    assert express.verify_list(text.encode("utf-8"), sig, keys).find(3094) is not None
    tampered = text.replace('"max_power_w": 100', '"max_power_w": 200')
    with pytest.raises(express.ExpressError, match="signature"):
        express.verify_list(tampered.encode("utf-8"), sig, keys)
    with pytest.raises(express.ExpressError, match="signature"):
        express.verify_list(text.encode("utf-8"), sig, _key()[1])       # autre clé


def test_signature_is_bound_to_the_file_name_and_the_seq(tmp_path):
    pytest.importorskip("cryptography")
    private, keys = _key()
    text = express.LIST_FILE.read_bytes().replace(b"\r\n", b"\n").decode("utf-8")
    other_name = _signed(tmp_path, text, private, name="trx-remote-debian-9.9.9.zip")
    with pytest.raises(express.ExpressError, match="signature"):
        express.verify_list(text.encode("utf-8"), other_name, keys)
    data = json.loads(text)
    data["seq"] += 1
    newer = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    old_seq = _signed(tmp_path, newer, private, version=str(data["seq"] - 1))
    with pytest.raises(express.ExpressError, match="signature"):
        express.verify_list(newer.encode("utf-8"), old_seq, keys)


# ------------------------------------------------------------------ cohérence avec les fiches publiques

def _copy_sources(tmp_path: Path) -> Path:
    for rel in ("docs/postes/donnees", "trxstation/rigspec/models"):
        shutil.copytree(ROOT / rel, tmp_path / rel)
    (tmp_path / "docs/postes/usb-integre.toml").write_bytes((ROOT / "docs/postes/usb-integre.toml").read_bytes())
    return tmp_path


def test_a_qualified_rig_whose_public_sheet_is_no_go_stops_the_build(tmp_path):
    root = _copy_sources(tmp_path)
    fiche = root / "docs/postes/donnees/icom-ic7300mk2.toml"
    fiche.write_text(fiche.read_text(encoding="utf-8").replace('statut = "valide"', 'statut = "refuse"', 1),
                     encoding="utf-8")
    with pytest.raises(builder.ListError, match="verdict"):
        builder.collect(root)


def test_a_compatible_rig_whose_public_sheet_is_no_go_is_left_out(tmp_path):
    root = _copy_sources(tmp_path)
    model = root / "trxstation/rigspec/models/3094.toml"
    model.write_text(model.read_text(encoding="utf-8").replace("qualified = true", "qualified = false"),
                     encoding="utf-8")
    assert any(r.model == 3094 and r.category == "compatible" for r in builder.collect(root))
    fiche = root / "docs/postes/donnees/icom-ic7300mk2.toml"
    fiche.write_text(fiche.read_text(encoding="utf-8").replace('statut = "valide"', 'statut = "refuse"', 1),
                     encoding="utf-8")
    assert all(r.model != 3094 for r in builder.collect(root))
