# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Dépanneur interactif (scripts/build_depanneur.py, docs/depanneur-cahier-des-charges.md) : page et JSON à jour,
arbre sans impasse, menus / codes / textes / ancres du guide existants, identifiants publiés jamais retirés."""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_depanneur as dep  # noqa: E402


@pytest.fixture(scope="module")
def tree() -> dict:
    return dep.load("fr")


@pytest.fixture(scope="module")
def refs() -> dict:
    return {"menus": dep.menu_numbers(), "codes": dep.error_codes(), "texts": dep.station_texts(),
            "findings": dep.finding_ids(), "headings": dep.guide_headings(), "published": dep.read_ids()}


def _fails(tree: dict, refs: dict, match: str) -> None:
    with pytest.raises(dep.DepanneurError, match=match):
        dep.check(tree, **refs)


def test_page_json_and_ids_are_up_to_date() -> None:
    stale = dep.stale_pages()
    assert not stale, ("dépanneur périmé (relancer python scripts/build_depanneur.py) : "
                       + ", ".join(str(p.relative_to(ROOT)) for p in stale))


def test_the_tree_is_valid_and_has_the_three_first_branches(tree: dict, refs: dict) -> None:
    dep.check(tree, **refs)
    first = [a["vers"] for a in tree["noeud"][tree["depart"]]["reponses"]]
    assert first[:3] == ["cx-quoi", "son-quoi", "tx-quoi"]      # décision du 2026-12-02 : connexion, son, émission
    assert first[3:] == ["pm-quoi", "in-quoi", "ex-quoi", "sp-quoi"]   # puis poste muet, installation (et ses
    # contrôles de l'installation express, étape 571), spectre


def test_a_dead_link_an_orphan_and_a_dead_end_are_refused(tree: dict, refs: dict) -> None:
    broken = copy.deepcopy(tree)
    broken["noeud"]["cx-ou"]["reponses"][0]["vers"] = "nulle-part"
    _fails(broken, refs, "nulle-part")
    broken = copy.deepcopy(tree)
    broken["noeud"]["orphelin"] = {"type": "conclusion", "titre": "x", "cause": "x", "faire": ["x"]}
    _fails(broken, {**refs, "published": []}, "orphelin : injoignable")
    broken = copy.deepcopy(tree)
    broken["noeud"]["cx-ou"]["reponses"] = [{"texte": "a", "vers": "boucle"}, {"texte": "b", "vers": "boucle"}]
    broken["noeud"]["boucle"] = {"type": "question", "titre": "?", "reponses": [{"texte": "a", "vers": "cx-ou"},
                                                                               {"texte": "b", "vers": "boucle"}]}
    _fails(broken, {**refs, "published": []}, "boucle : aucun parcours ne mène à une conclusion")


def test_menus_codes_texts_guide_and_findings_must_exist(tree: dict, refs: dict) -> None:
    cases = (("menus", ["9.9"], "menu 9.9 inexistant"),
             ("codes", ["ORT-0000"], "ORT-0000 absent du catalogue"),
             ("textes_station", ["host.fix.inconnu"], "host.fix.inconnu"),
             ("guide", ["p-99-nulle-part"], "p-99-nulle-part"))
    for field, value, match in cases:
        broken = copy.deepcopy(tree)
        broken["noeud"]["c-bind"][field] = value
        _fails(broken, refs, match)
    broken = copy.deepcopy(tree)
    broken["noeud"]["c-bind"]["faire"] = ["Ouvrir le menu 9.9."]
    _fails(broken, refs, "menu 9.9")
    broken = copy.deepcopy(tree)
    broken["noeud"]["cx-bind"]["indices"] = [{"source": "constat", "id": "inconnu", "present": "c-bind"}]
    _fails(broken, refs, "constat 'inconnu'")
    retired = next(c for c, e in refs["codes"].items() if e.get("deprecated"))
    broken = copy.deepcopy(tree)
    broken["noeud"]["c-bind"]["codes"] = [retired]
    _fails(broken, refs, "abandonné")


def test_public_content_has_no_address_and_published_ids_never_disappear(tree: dict, refs: dict) -> None:
    broken = copy.deepcopy(tree)
    broken["noeud"]["c-bind"]["cause"] = "La station est en 192.168.1.10."
    _fails(broken, refs, "adresse IP")
    broken = copy.deepcopy(tree)
    del broken["noeud"]["c-attendre"]
    broken["noeud"]["m-essais"]["reponses"][0]["vers"] = "c-compte"
    _fails(broken, refs, "c-attendre : publié autrefois")
    assert set(tree["noeud"]) <= set(refs["published"])


def test_the_json_contract_and_the_page(tree: dict) -> None:
    data = json.loads((dep.SITE / "depanneur" / "arbre.fr.json").read_text(encoding="utf-8"))
    assert data["format"] == dep.FORMAT == 2 and data["langue"] == "fr" and data["depart"] == "accueil"
    assert [g["id"] for g in data["profil"]] == ["os", "net", "cli", "ou", "rig", "acc"]   # décision du 2026-12-02
    assert [c["id"] for c in data["profil"][4]["choix"]] == ["icom", "yaesu", "kenwood", "other"]
    assert all(isinstance(f, dict) and f["texte"] for n in data["noeuds"].values() if n["type"] == "conclusion" for f in n["faire"])
    bind = data["noeuds"]["c-bind"]
    assert bind["textes_station"][0]["cle"] == "host.fix.bind_missing" and "{address}" in bind["textes_station"][0]["texte"]
    assert bind["guide"][0]["lien"].startswith(dep.PAGES + "guide/#p-04-41")
    assert data["noeuds"]["cx-bind"]["indices"] == [{"source": "constat", "id": "bind_missing",
                                                      "present": "c-bind", "absent": "cx-adresse"}]
    assert all(data["noeuds"][v]["type"] == "conclusion" for v in data["codes"].values())
    hostile = copy.deepcopy(data)
    hostile["titre"] = "</script><script>alert(1)</script>"
    page = dep.render_page(hostile)
    assert "</script><script>alert(1)" not in page.split('id="arbre">', 1)[1].split("</script>", 1)[0]


def test_wordpress_block_and_console_tile() -> None:
    block = (ROOT / "docs" / "wordpress" / "depanneur-iframe.html").read_text(encoding="utf-8")
    assert "allow-same-origin" in block and "trx-doc-height" in block and dep.PAGES + "depanneur/" in block
    from trxstation.console_web import docs
    guides = {d["id"]: {l["key"]: l["url"] for l in d["links"]} for d in docs.doc_tiles(lambda k: k, "de")}["guides"]
    assert guides["depanneur"] == docs.SITE + "depanneur/"


def test_profile_conditions_and_deductions_are_checked(tree: dict, refs: dict) -> None:
    broken = copy.deepcopy(tree)
    broken["noeud"]["cx-web"]["reponses"][0]["si"] = {"inconnu": ["x"]}
    _fails(broken, refs, "condition si inconnu")
    broken = copy.deepcopy(tree)
    broken["noeud"]["c-pm-modele"]["faire"][0]["si"] = {"os": ["macos"]}
    _fails(broken, refs, "condition si os")
    broken = copy.deepcopy(tree)
    broken["noeud"]["cx-ou"]["indices"][0]["valeurs"]["home"] = "c-secu"
    _fails(broken, refs, "qui n'est pas une réponse")
    broken = copy.deepcopy(tree)                                  # une réponse pour chaque choix du profil
    broken["noeud"]["cx-quoi"]["reponses"] = [r for r in broken["noeud"]["cx-quoi"]["reponses"] if r["vers"] != "cx-console"]
    _fails(broken, {**refs, "published": []}, "aucune réponse pour cli = con")


def test_a_shared_old_link_still_works_through_a_redirect(tree: dict) -> None:
    assert tree["noeud"]["m-quoi"] == {"type": "renvoi", "vers": "m-essais"}


def test_browser_checks_guided_test_and_conditional_exit_are_checked(tree: dict, refs: dict) -> None:
    assert tree["noeud"]["cx-test-web"]["test"] == {"port": 8443}
    assert tree["noeud"]["cx-test-con"]["test"] == {"port": 8444}
    assert tree["sortie"][0]["si"] == {"cli": ["web", "con"]}      # « essaie avec Chrome ou Edge » avant le reste
    broken = copy.deepcopy(tree)
    broken["noeud"]["cx-test-web"]["test"] = {"port": 22}
    _fails(broken, refs, "port 8443 ou 8444")
    broken = copy.deepcopy(tree)
    broken["noeud"]["nav-son"]["controles"] = ["camera"]
    _fails(broken, refs, "contrôles")
    broken = copy.deepcopy(tree)
    broken["noeud"]["nav-son"]["echecs"] = {"webrtc": "nulle-part"}
    _fails(broken, refs, "échec webrtc")
