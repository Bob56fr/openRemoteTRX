# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Dépanneur interactif (scripts/build_depanneur.py, docs/depanneur-cahier-des-charges.md) : page et JSON à jour,
arbre sans impasse, menus / codes / textes / ancres du guide existants, identifiants publiés jamais retirés."""
from __future__ import annotations

import copy
import html
import re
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
    assert guides["depanneur"] == docs.SITE + "depanneur/de/"                  # 4 langues depuis le lot D2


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


# --------------------------------------------------------------------------- lot D2 : EN, DE, ES (étape 572)

@pytest.mark.parametrize("lang", dep.TRANSLATED)
def test_each_translation_has_exactly_the_french_texts_and_numbers(tree: dict, lang: str) -> None:
    import tomllib
    tr = tomllib.loads((dep.SOURCE / f"arbre.{lang}.toml").read_text(encoding="utf-8"))
    assert dep.check_translation(dep.extract(tree), tr, lang) == []
    merged = dep.merge(tree, tr)
    for ident, node in tree["noeud"].items():                      # structure : toujours celle du français
        other = merged["noeud"][ident]
        assert {k: v for k, v in node.items() if k not in ("titre", "ou", "cause", "faire", "reponses")} == \
               {k: v for k, v in other.items() if k not in ("titre", "ou", "cause", "faire", "reponses")}
        assert [r["vers"] for r in node.get("reponses", [])] == [r["vers"] for r in other.get("reponses", [])]
    french = {t for n in dep.extract(tree)["noeud"].values() for t in dep._strings(n) if len(t) > 25}
    left = [t for n in dep.extract(merged)["noeud"].values() for t in dep._strings(n) if t in french]
    assert len(left) <= 3, left[:5]                                 # pas de texte laissé en français


def test_a_bad_translation_is_refused(tree: dict) -> None:
    texts = dep.extract(tree)
    tr = {"langue": "en", **copy.deepcopy(texts)}
    tr["noeud"]["accueil"]["reponses"].pop()
    tr["noeud"]["c-bind"]["faire"][0] = tr["noeud"]["c-bind"]["faire"][0].replace("4.5", "4.6")
    del tr["noeud"]["c-secu"]
    tr["noeud"]["inconnu"] = {"titre": "x"}
    errors = "\n".join(dep.check_translation(texts, tr, "en"))
    assert "accueil.reponses" in errors and "nombres" in errors and "c-secu : manquant" in errors
    assert "inconnu : en trop" in errors


def test_interface_texts_exist_in_every_language_with_the_same_fields() -> None:
    ui = dep.interface()
    assert set(ui) >= set(dep.LANGS) and all(ui[lang].keys() == ui["fr"].keys() for lang in dep.LANGS)
    script = dep.APP_JS
    for key in re.findall(r'U\("([a-z_]+)"', script):
        assert key in ui["fr"], key


@pytest.mark.parametrize("lang", dep.LANGS)
def test_every_language_has_its_page_json_guide_links_and_language_bar(lang: str) -> None:
    folder = dep.SITE / "depanneur"
    data = json.loads((folder / f"arbre.{lang}.json").read_text(encoding="utf-8"))
    page = (folder / ("index.html" if lang == "fr" else f"{lang}/index.html")).read_text(encoding="utf-8")
    assert data["langue"] == lang and data["ui"]["nom_langue"] and f'<html lang="{lang}">' in page
    assert [x["code"] for x in data["langues"]] == list(dep.LANGS)
    bind = data["noeuds"]["c-bind"]
    prefix = dep.PAGES + "guide/" + ("" if lang == "fr" else lang + "/") + "#p-04-41"
    assert bind["guide"][0]["lien"].startswith(prefix)
    assert bind["textes_station"][0]["texte"] == json.loads(
        (ROOT / "trxstation" / "i18n" / f"monitor.{lang}.json").read_text(encoding="utf-8"))["host.fix.bind_missing"]
    assert 'class="langues"' in page and "q.l && q.l !== data.langue" in page


def test_station_links_carry_the_language() -> None:
    from trxstation import depanneur_link as dl
    assert dl.fragment(os="win", lang="de") == "s=os:win,acc:op&l=de"
    assert dl.fragment(os="win", lang="fr") == "s=os:win,acc:op"                   # français : page par défaut
    assert dl.fragment(lang="xx") == "s=acc:op"
    assert dl.fragment(lang="pt") == "s=acc:op&l=en"                               # pas encore traduit : anglais (576)


# ------------------------------------------------------------------ lot D3 (étape 573) : liens contextuels de la station
def test_station_links_are_checked(tree: dict, refs: dict) -> None:
    from trxstation import depanneur_link, fallback_page
    assert dep.LINK_URL == depanneur_link.URL
    assert dep.STATION_KINDS["secours"] == set(fallback_page.KINDS)
    for kind in ("refus", "coupure", "constat", "secours", "connexion"):
        assert any(k.startswith(kind + ".") for k in tree["station"]), kind
    for key, match in (("refus.inexistant", "absent de trxstation/i18n/client"), ("constat.inexistant", "constat inconnu"),
                       ("secours.autre", "cas inconnu"), ("divers.x", "préfixe inconnu")):
        broken = copy.deepcopy(tree)
        broken["station"][key] = "c-secu"
        _fails(broken, refs, match)
    broken = copy.deepcopy(tree)
    broken["station"]["refus.out_of_band"] = "nulle-part"
    _fails(broken, refs, "nœud 'nulle-part' inconnu")


def test_station_reads_the_built_table() -> None:
    from trxstation import depanneur_link as dl
    data = json.loads(dep.NODES_JSON.read_text(encoding="utf-8"))
    assert data["liens"] == dict(sorted(dep.load("fr")["station"].items()))
    assert dl.node_for("refus.out_of_band") == "c-tx-bandes" and dl.node_for("secours.safe_mode") == "c-secu"
    assert dl.node_for("refus.inexistant") is None
    from trxstation.gateway.api.server import WEB_FILES
    assert WEB_FILES["/depanneur.js"][0] == "depanneur.js"
    index = (ROOT / "trxstation" / "gateway" / "api" / "static" / "index.html").read_text(encoding="utf-8")
    assert index.index('src="depanneur.js"') < index.index('src="client.js"')
    assert 'id="login-help"' in index


def test_the_fallback_page_opens_the_matching_conclusion_without_version() -> None:
    from trxstation import fallback_page
    for kind, node in (("safe_mode", "c-secu"), ("console_off", "c-console-off"), ("no_account", "c-compte")):
        for lang in ("fr", "en", "de", "es", "pt"):
            page = fallback_page.render(kind, lang)
            url = html.unescape(re.search(r'<a href="([^"]+)" target="_blank"', page).group(1))
            assert url.startswith(dep.LINK_URL + "#") and f"n={node}" in url
            assert ("l=" + {"pt": "en"}.get(lang, lang) in url) == (lang != "fr")   # pt : dépanneur en anglais (576)
            assert "v=" not in url and "os:" not in url        # page vue sans mot de passe


def test_the_diagnostic_ends_with_a_link_to_the_first_serious_finding(tmp_path: Path, monkeypatch) -> None:
    from trxstation import console as console_mod
    from trxstation.diagnostics import FAIL, INFO, OK, WARN, Check, first_problem
    checks = [Check("a", "a", OK, "x"), Check("h", "h", WARN, "veille", code="constat.sleep_possible"),
              Check("h", "h", INFO, "x", code="constat.no_autologon"), Check("b", "b", FAIL, "x"),
              Check("h", "h", FAIL, "adresse", code="constat.bind_missing")]
    assert first_problem(checks).code == "constat.bind_missing"
    assert first_problem(checks[:3]).code == "constat.sleep_possible"
    assert first_problem(checks[:1]) is None
    con = console_mod.Console.__new__(console_mod.Console)
    con.config = tmp_path / "station.toml"
    con.t = console_mod.Translator("en")
    monkeypatch.setattr(console_mod.Console, "safe_mode_reason", lambda self: None)
    text = con._diagnostic_depanneur(checks)
    url = re.search(r"https://\S+", text).group(0)
    assert "n=c-bind" in url and "c=bind_missing.no_autologon.sleep_possible" in url
    assert "n=" not in re.search(r"https://\S+", con._diagnostic_depanneur(checks[:1])).group(0)


# ------------------------------------------------------------------ lot D4 (étape 575) : constats.json du rapport
def test_the_report_carries_machine_readable_findings(tmp_path: Path) -> None:
    import zipfile

    from trxstation import report
    from trxstation.diagnostics import FAIL, INFO, OK, WARN, Check
    checks = [Check("a", "a", OK, "x"), Check("h", "h", INFO, "dhcp 192.168.1.30", code="constat.dhcp"),
              Check("h", "h", FAIL, "adresse 192.168.1.30 absente", code="constat.bind_missing"),
              Check("h", "h", WARN, "veille", code="constat.sleep_possible")]

    class Item:
        def __init__(self, ident: str, level: str) -> None:
            self.id, self.level = ident, level

    class Deploy:
        verdict = "blocked"

        def sorted(self) -> list:
            return [Item("radio_program", "bad"), Item("inconnu", "warn")]

    class Sys:
        platform = "win32"

    now = 1_800_000_000.0
    from datetime import datetime, timezone
    stamp = datetime.fromtimestamp(now - 60, timezone.utc).isoformat()
    journal = "\n".join([json.dumps({"ts": stamp, "code": "ORT-2015", "gravite": "erreur"}),
                         json.dumps({"ts": stamp, "code": "ORT-9999", "gravite": "info"}), "pas du json"])
    data = json.loads(report.constats_output(Sys(), checks, Deploy(), "[rig]\nmodel = 3094\n", [journal], now))
    assert data["format"] == 1 and data["profil"] == {"os": "win", "rig": "icom"}
    assert data["ordinateur"] == [{"id": "dhcp", "niveau": "info", "noeud": None},
                                  {"id": "bind_missing", "niveau": "bad", "noeud": "c-bind"},
                                  {"id": "sleep_possible", "niveau": "warn", "noeud": "c-veille"}]
    assert data["deploiement"] == {"verdict": "blocked", "constats": [
        {"id": "radio_program", "niveau": "bad", "noeud": "c-ex-programme"}, {"id": "inconnu", "niveau": "warn", "noeud": None}]}
    assert data["codes_recents"] == [{"code": "ORT-2015", "noeud": "c-pm-eteint"}]
    assert "n=c-bind" in data["depanneur"] and "ort=2015" in data["depanneur"] and "os:win,rig:icom" in data["depanneur"]
    assert "192.168" not in json.dumps(data)                     # identifiants seulement, jamais les valeurs relevées
    # rapport réel : le fichier est dans le zip, même sans configuration
    data = json.loads(report.constats_output(Sys(), [], None, None, [], now))
    assert data["deploiement"] is None and data["ordinateur"] == [] and "n=" not in data["depanneur"]
    assert "constats.json" in (ROOT / "docs" / "rapport-format.md").read_text(encoding="utf-8")


def test_station_table_has_the_ort_shortcuts(tree: dict) -> None:
    from trxstation import depanneur_link as dl
    assert json.loads(dep.NODES_JSON.read_text(encoding="utf-8"))["codes"] == dict(sorted(tree["raccourcis"].items()))
    assert dl.node_for_code("ORT-8008") == "c-secu" and dl.node_for_code("ORT-0000") is None
