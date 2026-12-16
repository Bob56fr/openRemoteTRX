# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""scripts/hamlib_issue.py (étape 553) : ticket Hamlib fabriqué à partir des rapports de l'essai ciblé « comp » ; le
correctif proposé suit ce que l'opérateur a vu sur le poste, aucun correctif sans observation concluante."""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("hamlib_issue", ROOT / "scripts" / "hamlib_issue.py")
hi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hi)


def act(envoi, statut, valeur=None, ms=40, trace=None, rprt=None):
    return {"envoi": envoi, "statut": statut, "valeur": valeur, "ms": ms, "trace": trace or [], "rprt": rprt}


def report_a(on: str, off: str) -> dict:
    seen = {on: "marche", off: "arret"}
    steps = [{"code": "C1", "actions": [], "mode": "USB"},
             {"code": "C2", "actions": [act("PR0;", "ok", "1")], "afficheur": "arret"},
             {"code": "C3", "actions": [act("PR;", "refus", ms=38, trace=[{"d": "tx", "h": "PR;"}, {"d": "rx", "h": "?;"}]),
                                        act("PR1;", "ok", "0"), act("PR0;", "ok", "1")]}]
    for code, v in (("C4", "2"), ("C5", "1"), ("C6", "0")):
        ok = v in (on, off)
        steps.append({"code": code, "ecrit": v, "afficheur": seen.get(v, "arret"),
                      "actions": [act(f"PR0{v};PR0;", "ok" if ok else "refus", v if ok else None)]})
    eff = {s["ecrit"]: {"statut": s["actions"][0]["statut"], "afficheur": s["afficheur"]} for s in steps if "ecrit" in s}
    codage = "1_arret_2_marche" if (on, off) == ("2", "1") else "0_arret_1_marche" if (on, off) == ("1", "0") else "indetermine"
    return {"outil": {"mode": "A", "version": "0.12.0"}, "systeme": "Windows", "poste": {"vitesse": 38400},
            "essai_cible": {"nom": "comp", "famille": "yaesu", "etapes": steps,
                            "conclusion": {"codage": codage, "ecritures": eff,
                                           "lectures": {"PR;": {"statut": "refus", "ms": 38}}}}}


REPORT_B = {"outil": {"mode": "B", "version": "0.12.0"}, "systeme": "Windows",
            "poste": {"vitesse": 38400, "hamlib": {"version": "4.7.2", "statut_backend": "Stable"}},
            "essai_cible": {"nom": "comp", "famille": "hamlib", "etapes": [
                {"code": "C2", "afficheur": "arret", "actions": [
                    {"envoi": "u COMP", "statut": "refus", "rprt": -9, "ms": 2450, "trace": [{"cat": {"trames": [
                        {"dir": "tx", "ms": 0, "texte": "PR;", "source": "client"},
                        {"dir": "rx", "ms": 40, "texte": "?;", "source": "client"},
                        {"dir": "tx", "ms": 30, "texte": "FA;", "source": "hamlib"}]}}]}]}],
                "conclusion": {"lecture": {"statut": "refus", "rprt": -9, "ms": 2450}, "ecriture_agit": False}}}


def test_manual_coding_gives_the_ftdx10_branch(tmp_path: Path) -> None:
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    a.write_text(json.dumps(report_a("2", "1")), encoding="utf-8")
    b.write_text(json.dumps(REPORT_B), encoding="utf-8")
    out = tmp_path / "ticket.md"
    assert hi.main([str(a), str(b), "-o", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "Hamlib: 4.7.2" in text and "RPRT -9" in text and "→ `PR;` (+0 ms) ← `?;` (+40 ms)" in text
    assert "`FA;`" not in text                                     # trame de Hamlib lui-même : pas dans la commande
    assert "status ? 2 : 1" in text and "retfunc[0] == '2'" in text and "would be WRONG" in text
    assert "192.168." not in text and not re.search(r"\bCOM\d", text)


def test_zero_one_coding_only_adds_the_model_to_the_lists() -> None:
    text = hi.build(report_a("1", "0"), None)
    assert "+                || is_ftdx10" in text and "status ? 2 : 1" not in text


def test_no_fix_without_a_conclusive_observation() -> None:
    text = hi.build(report_a("x", "y"), REPORT_B)
    assert "no fix proposed" in text and "```diff" not in text


def test_refuses_a_report_of_the_full_test(tmp_path: Path) -> None:
    f = tmp_path / "full.json"
    f.write_text(json.dumps({"outil": {"mode": "A"}, "essai_cible": None}), encoding="utf-8")
    with pytest.raises(SystemExit):
        hi.main([str(f)])
