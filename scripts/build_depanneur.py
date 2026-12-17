# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Fabrique le dépanneur interactif (docs/depanneur-cahier-des-charges.md, lot D1).

Source : `docs/depanneur/arbre.<langue>.toml`. Résultat (GitHub Pages, iframe du site rf-diy.com) :
  - `docs/site/depanneur/index.html` : la page (thème sombre, une question à la fois, aucune donnée envoyée) ;
  - `docs/site/depanneur/arbre.<langue>.json` : l'arbre publié (contrat § 6, lu aussi par l'analyseur des rapports).
Vérifie avant d'écrire : aucun lien cassé ni nœud injoignable, chaque parcours finit sur une conclusion, menus cités
existants (MENU_THEMES), codes ORT existants et non abandonnés, marches à suivre de la station existantes, ancres du
guide existantes, constats de hostcheck existants, aucune adresse IP ni « @ », identifiants publiés jamais retirés
(`docs/depanneur/ids.txt`, complété par cette fabrique). Pas de numéro de version de la station dans la sortie : la
page ne change qu'avec l'arbre ou ce qu'il cite.
Lot D3 (étape 573) : table `[station]` de l'arbre (ce que la station affiche -> nœud), vérifiée puis fabriquée en
`trxstation/depanneur_nodes.json` (station : diagnostic 6.1, page de secours) et
`trxstation/gateway/api/static/depanneur.js` (page de pilotage).
Usage : python scripts/build_depanneur.py
        python scripts/build_depanneur.py --squelette en|de|es|pt   (fichier de traduction à jour du français, lot D2)
"""
from __future__ import annotations

import html
import json
import re
import sys
import tomllib
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_console_doc as base  # noqa: E402  (même style sombre, même ajustement de hauteur dans l'iframe)

SOURCE = ROOT / "docs" / "depanneur"
IDS = SOURCE / "ids.txt"
SITE = ROOT / "docs" / "site"
FOLDER = "depanneur"
LANGS = ("fr", "en", "de", "es", "pt")   # D2 (étape 572) : en, de (vouvoyé), es ; pt (portugais du Brésil, étape 578)
TRANSLATED = LANGS[1:]
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")      # numéros de menus, ports, versions : identiques dans chaque langue
PAGES = "https://bob56fr.github.io/openRemoteTRX/"
GUIDE_HTML = SITE / "guide" / "index.html"
CATALOG_JSON = ROOT / "trxstation" / "errors" / "catalog.json"
STATION_TEXTS = ROOT / "trxstation" / "i18n" / "monitor.fr.json"
INTERFACE = SOURCE / "interface.toml"
HOSTCHECK = ROOT / "trxstation" / "hostcheck.py"
CLIENT_TEXTS = ROOT / "trxstation" / "i18n" / "client.fr.json"
NODES_JSON = ROOT / "trxstation" / "depanneur_nodes.json"
NODES_JS = ROOT / "trxstation" / "gateway" / "api" / "static" / "depanneur.js"
LINK_URL = "https://rf-diy.com/assistance-depannage-pour-openremotetrxwan/"   # = trxstation/depanneur_link.URL (test)
STATION_KINDS = {"refus": None, "coupure": None, "constat": None,
                 "secours": {"safe_mode", "console_off", "no_account"},   # = fallback_page.KINDS (test)
                 "connexion": {"web", "android"}}

ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
CODE_RE = re.compile(r"^[A-Z]{3}-\d{4}$")
MENU_RE = re.compile(r"\bmenus? (\d+\.\d+)")
IP_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
TYPES = ("question", "conclusion", "renvoi", "navigateur")
CONTROLS = ("ancien", "webrtc", "sortie")   # contrôles locaux du navigateur (étape 472), rien n'est envoyé
TEST_PORTS = (8443, 8444)                 # test guidé https://<adresse>:<port>/health
SOURCES = {"constat": {"id"}, "toml": {"champ", "commence_par"}, "systeme": {"windows", "linux"},
           "profil": {"groupe", "valeurs"}}
FORMAT = 2                           # format 2 (étape 471) : « Ta station », conditions `si`, étapes en objets


class DepanneurError(Exception):
    pass


# ----------------------------------------------------------------------------------------------- références
def menu_numbers() -> set[str]:
    from trxstation.console import MENU_THEMES
    return {f"{i}.{j}" for i, theme in enumerate(MENU_THEMES, 1) for j, _ in enumerate(theme[-1], 1)}


def error_codes() -> dict[str, dict]:
    return json.loads(CATALOG_JSON.read_text(encoding="utf-8"))["codes"]


def client_keys() -> set[str]:
    """Clés « refus.<code> » et « coupure.<code> » du tronc commun des clients (page web, application)."""
    return set(json.loads(CLIENT_TEXTS.read_text(encoding="utf-8")))


def station_texts(lang: str = "fr") -> dict[str, str]:
    return json.loads(STATION_TEXTS.with_name(f"monitor.{lang}.json").read_text(encoding="utf-8"))


def interface() -> dict[str, dict[str, str]]:
    """Textes de l'interface de la page, par langue ; DepanneurError si une langue n'a pas les clés du français."""
    data = tomllib.loads(INTERFACE.read_text(encoding="utf-8"))
    errors = []
    for lang in LANGS:
        table = data.get(lang, {})
        missing, extra = data["fr"].keys() - table.keys(), table.keys() - data["fr"].keys()
        if missing or extra:
            errors.append(f"interface.toml [{lang}] : manquant {sorted(missing)}, en trop {sorted(extra)}")
        for key, text in table.items():
            if not isinstance(text, str) or not text.strip():
                errors.append(f"interface.toml [{lang}] {key} : texte vide")
            elif set(re.findall(r"\{(\w+)\}", text)) != set(re.findall(r"\{(\w+)\}", data["fr"].get(key, ""))):
                errors.append(f"interface.toml [{lang}] {key} : champs {{…}} différents du français")
    if errors:
        raise DepanneurError("\n".join(errors))
    return data


def guide_page(lang: str) -> Path:
    return GUIDE_HTML if lang == "fr" else SITE / "guide" / lang / "index.html"


def guide_ids(lang: str) -> dict[str, str]:
    """{identifiant français : identifiant dans `lang`} : les guides des 4 langues ont les mêmes titres dans le même
    ordre (même numérotation « p-NN-NN » vérifiée) ; l'arbre ne cite que les identifiants français."""
    def ids(path: Path) -> list[str]:
        return [html.unescape(i) for i in re.findall(r'<h[2-4] id="([^"]+)"', path.read_text(encoding="utf-8"))]
    fr, other = ids(GUIDE_HTML), ids(guide_page(lang))
    number = re.compile(r"^p-\d\d(?:-\d\d)?")
    if len(fr) != len(other) or any((number.match(a) or [None])[0] != (number.match(b) or [None])[0]
                                    for a, b in zip(fr, other)):
        raise DepanneurError(f"guide {lang} : titres différents du guide français (relancer build_user_guide.py ?)")
    return dict(zip(fr, other))


def finding_ids() -> set[str]:
    return set(re.findall(r'Finding\("([a-z_]+)"', HOSTCHECK.read_text(encoding="utf-8")))


def guide_headings(path: Path = GUIDE_HTML) -> dict[str, str]:
    """{identifiant: titre} des titres du guide publié (page fabriquée par build_user_guide.py)."""
    text = path.read_text(encoding="utf-8")
    out = {}
    for ident, inner in re.findall(r'<h[2-4] id="([^"]+)"[^>]*>(.*?)</h[2-4]>', text, flags=re.S):
        out[html.unescape(ident)] = html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()
    return out


def guide_url(ident: str, lang: str = "fr") -> str:
    return f"{PAGES}guide/{'' if lang == 'fr' else lang + '/'}#{quote(ident, safe='-')}"


def page_url(lang: str) -> str:
    return f"{PAGES}{FOLDER}/{'' if lang == 'fr' else lang + '/'}"


def code_url(code: str) -> str:
    return f"{PAGES}erreurs/{code}/"


# ----------------------------------------------------------------------------------------------- chargement
def load(lang: str = "fr") -> dict:
    return tomllib.loads((SOURCE / f"arbre.{lang}.toml").read_text(encoding="utf-8"))


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    return []


def _next(node: dict) -> list[str]:
    if node["type"] == "question":
        return [r["vers"] for r in node["reponses"]]
    if node["type"] == "renvoi":
        return [node["vers"]]
    if node["type"] == "navigateur":
        return [node["vers"], *node.get("echecs", {}).values()]
    return list(node.get("voir_aussi", []))


def check(tree: dict, *, menus: set[str] | None = None, codes: dict | None = None, texts: dict | None = None,
          findings: set[str] | None = None, headings: dict | None = None, published: list[str] | None = None,
          clients: set[str] | None = None) -> None:
    """Lève DepanneurError avec TOUTES les fautes trouvées."""
    menus = menu_numbers() if menus is None else menus
    codes = error_codes() if codes is None else codes
    texts = station_texts() if texts is None else texts
    findings = finding_ids() if findings is None else findings
    headings = guide_headings() if headings is None else headings
    clients = client_keys() if clients is None else clients
    nodes: dict = tree.get("noeud", {})
    errors: list[str] = []
    if tree.get("format") != 1:
        errors.append("format : 1 attendu")
    profile: dict[str, set[str]] = {}
    for g in tree.get("profil", []):
        if not ID_RE.match(str(g.get("id", ""))) or not g.get("titre") or not g.get("choix"):
            errors.append(f"profil {g.get('id')!r} : id, titre et choix obligatoires")
            continue
        profile[g["id"]] = {c.get("id") for c in g["choix"]}
        if len(profile[g["id"]]) != len(g["choix"]) or not all(c.get("texte") for c in g["choix"]):
            errors.append(f"profil {g['id']} : choix en double ou sans texte")

    def check_si(where: str, si) -> None:
        if si is None:
            return
        if not isinstance(si, dict) or not si:
            errors.append(f"{where} : condition si invalide")
            return
        for g, values in si.items():
            if g not in profile or not isinstance(values, list) or not values or not set(values) <= profile[g]:
                errors.append(f"{where} : condition si {g} = {values!r} inconnue du profil")
    for key in ("titre", "intro", "depart"):
        if not isinstance(tree.get(key), str) or not tree[key]:
            errors.append(f"{key} manquant")
    if tree.get("depart") not in nodes:
        errors.append(f"depart : nœud {tree.get('depart')!r} inconnu")
    for ident, node in nodes.items():
        where = f"nœud {ident}"
        if not ID_RE.match(ident):
            errors.append(f"{where} : identifiant invalide (minuscules, chiffres, tirets)")
        kind = node.get("type")
        if kind not in TYPES:
            errors.append(f"{where} : type {kind!r} inconnu")
            continue
        if kind != "renvoi" and not node.get("titre"):
            errors.append(f"{where} : titre manquant")
        if kind == "question":
            answers = node.get("reponses") or []
            if len(answers) < 2:
                errors.append(f"{where} : au moins deux réponses")
            for answer in answers:
                if not answer.get("texte") or answer.get("vers") not in nodes:
                    errors.append(f"{where} : réponse {answer.get('texte')!r} vers {answer.get('vers')!r} inconnu")
                check_si(f"{where}, réponse {answer.get('texte')!r}", answer.get("si"))
            for g, values in profile.items():          # quel que soit un choix, il reste au moins une réponse
                for v in values:
                    if answers and not any(v in a.get("si", {}).get(g, [v]) for a in answers):
                        errors.append(f"{where} : aucune réponse pour {g} = {v}")
            for hint in node.get("indices", []):
                need = SOURCES.get(hint.get("source"))
                if need is None or not need <= set(hint):
                    errors.append(f"{where} : indice {hint!r} incomplet")
                    continue
                if hint["source"] == "constat" and hint["id"] not in findings:
                    errors.append(f"{where} : constat {hint['id']!r} inconnu de trxstation/hostcheck.py")
                if hint["source"] == "profil":
                    targets = {a.get("vers") for a in answers}
                    if hint["groupe"] not in profile or not set(hint["valeurs"]) <= profile[hint["groupe"]]:
                        errors.append(f"{where} : indice profil {hint['groupe']} inconnu")
                    for v, goal in hint["valeurs"].items():
                        if goal not in targets:
                            errors.append(f"{where} : indice profil {v} vers {goal!r}, qui n'est pas une réponse")
                for k in ("present", "absent", "vrai", "faux", "windows", "linux"):
                    if k in hint and hint[k] not in nodes:
                        errors.append(f"{where} : indice vers {hint[k]!r} inconnu")
            if "test" in node and (not isinstance(node["test"], dict) or node["test"].get("port") not in TEST_PORTS):
                errors.append(f"{where} : test {node['test']!r} invalide (port 8443 ou 8444)")
        elif kind == "renvoi":
            if node.get("vers") not in nodes:
                errors.append(f"{where} : renvoi vers {node.get('vers')!r} inconnu")
        elif kind == "navigateur":
            controls = node.get("controles") or []
            if not controls or not set(controls) <= set(CONTROLS):
                errors.append(f"{where} : contrôles {controls!r} inconnus")
            if node.get("vers") not in nodes:
                errors.append(f"{where} : vers {node.get('vers')!r} inconnu")
            for control, goal in node.get("echecs", {}).items():
                if control not in controls or goal not in nodes:
                    errors.append(f"{where} : échec {control} vers {goal!r} invalide")
        else:
            if not node.get("cause") or not node.get("faire"):
                errors.append(f"{where} : cause et faire obligatoires")
            for step in node.get("faire", []):
                if isinstance(step, dict):
                    if not step.get("texte"):
                        errors.append(f"{where} : étape sans texte")
                    check_si(f"{where}, étape {step.get('texte')!r}", step.get("si"))
                elif not isinstance(step, str) or not step:
                    errors.append(f"{where} : étape invalide")
            for m in node.get("menus", []):
                if m not in menus:
                    errors.append(f"{where} : menu {m} inexistant")
            for c in node.get("codes", []):
                if not CODE_RE.match(c) or c not in codes:
                    errors.append(f"{where} : code {c} absent du catalogue")
                elif codes[c].get("deprecated"):
                    errors.append(f"{where} : code {c} abandonné")
            for key in node.get("textes_station", []):
                if key not in texts:
                    errors.append(f"{where} : texte de la station {key!r} inconnu")
            for ident_g in node.get("guide", []):
                if ident_g not in headings:
                    errors.append(f"{where} : titre du guide {ident_g!r} introuvable (relancer build_user_guide.py ?)")
            for other in node.get("voir_aussi", []):
                if other not in nodes:
                    errors.append(f"{where} : voir_aussi {other!r} inconnu")
        for text in _strings(node):
            for m in MENU_RE.findall(text):
                if m not in menus:
                    errors.append(f"{where} : « menu {m} » cité mais inexistant")
            if IP_RE.search(text) or "@" in text:
                errors.append(f"{where} : adresse IP ou « @ » interdite dans un contenu public")
    for code, target in tree.get("raccourcis", {}).items():
        if code not in codes:
            errors.append(f"raccourci {code} : absent du catalogue")
        if nodes.get(target, {}).get("type") != "conclusion":
            errors.append(f"raccourci {code} : {target!r} n'est pas une conclusion")
    for key, target in tree.get("station", {}).items():          # liens contextuels de la station (lot D3)
        kind, _, rest = key.partition(".")
        allowed = STATION_KINDS.get(kind, ())
        if kind not in STATION_KINDS or not rest:
            errors.append(f"station {key} : préfixe inconnu (refus, coupure, constat, secours, connexion)")
        elif kind in ("refus", "coupure") and key not in clients:
            errors.append(f"station {key} : absent de trxstation/i18n/client.fr.json")
        elif kind == "constat" and rest not in findings:
            errors.append(f"station {key} : constat inconnu de hostcheck")
        elif allowed and rest not in allowed:
            errors.append(f"station {key} : cas inconnu")
        if target not in nodes or nodes[target].get("type") == "renvoi":
            errors.append(f"station {key} : nœud {target!r} inconnu ou simple renvoi")
    for item in tree.get("sortie", []):
        check_si(f"sortie {item.get('titre')!r}", item.get("si"))
        for m in MENU_RE.findall(item.get("texte", "")):
            if m not in menus:
                errors.append(f"sortie : « menu {m} » inexistant")
    # Atteignables depuis le départ, et chaque question mène à une conclusion.
    seen: set[str] = set()
    stack = [tree.get("depart")]
    while stack:
        ident = stack.pop()
        if ident in seen or ident not in nodes:
            continue
        seen.add(ident)
        stack += _next(nodes[ident])
    for ident, node in nodes.items():
        if ident not in seen and node.get("type") != "renvoi":     # un renvoi garde un lien déjà partagé
            errors.append(f"nœud {ident} : injoignable depuis {tree.get('depart')!r}")
    ends = {i for i, n in nodes.items() if n.get("type") == "conclusion"}
    changed = True
    while changed:
        changed = False
        for ident, node in nodes.items():
            if ident not in ends and node.get("type") in ("question", "renvoi", "navigateur") and any(n in ends for n in _next(node)):
                ends.add(ident)
                changed = True
    for ident in nodes:
        if ident not in ends:
            errors.append(f"nœud {ident} : aucun parcours ne mène à une conclusion")
    for old in published if published is not None else read_ids():
        if old not in nodes:
            errors.append(f"nœud {old} : publié autrefois (ids.txt), ne peut pas disparaître (le garder en renvoi)")
    if errors:
        raise DepanneurError("\n".join(errors))


def read_ids() -> list[str]:
    if not IDS.exists():
        return []
    return [line.strip() for line in IDS.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]


def ids_text(tree: dict) -> str:
    known = read_ids()
    all_ids = known + sorted(i for i in tree["noeud"] if i not in known)
    return ("# Identifiants des nœuds publiés du dépanneur : jamais retirés ni réutilisés (liens partagés, analyseur).\n"
            "# Complété par python scripts/build_depanneur.py.\n" + "".join(f"{i}\n" for i in all_ids))


# ----------------------------------------------------------------------------------------------- traductions
# `arbre.<langue>.toml` (en, de, es) ne contient QUE les textes de l'arbre français, rangés par nœud : la structure
# (réponses et leurs cibles, conditions, menus, codes, guide, indices) vient toujours du français. Une traduction qui
# manque, en trop, ou dont les nombres (menus, ports, versions) diffèrent du français est refusée.
def extract(tree: dict) -> dict:
    """Textes à traduire de l'arbre français, dans l'ordre de la source."""
    out: dict = {"titre": tree["titre"], "intro": tree["intro"],
                 "profil": {g["id"]: {"titre": g["titre"], "choix": {c["id"]: c["texte"] for c in g["choix"]}}
                            for g in tree.get("profil", [])},
                 "sortie": [{"titre": x["titre"], "texte": x["texte"]} for x in tree.get("sortie", [])], "noeud": {}}
    for ident, node in tree["noeud"].items():
        kind = node["type"]
        if kind == "question":
            texts = {"titre": node["titre"], **({"ou": node["ou"]} if node.get("ou") else {}),
                     "reponses": [r["texte"] for r in node["reponses"]]}
        elif kind == "navigateur":
            texts = {"titre": node["titre"]}
        elif kind == "conclusion":
            texts = {"titre": node["titre"], "cause": node["cause"],
                     "faire": [f if isinstance(f, str) else f["texte"] for f in node["faire"]]}
        else:
            continue
        out["noeud"][ident] = texts
    return out


def _toml_str(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)              # chaîne de base TOML (mêmes échappements que JSON)


def skeleton(lang: str, texts: dict, current: dict | None = None) -> str:
    """Fichier de traduction : textes de `current` (traduction existante) sinon français, à traduire sur place."""
    cur = current or {}
    def pick(path: list, fr):
        node = cur
        for key in path:
            if isinstance(node, dict) and key in node:
                node = node[key]
            elif isinstance(node, list) and isinstance(key, int) and key < len(node):
                node = node[key]
            else:
                return fr
        return node if type(node) is type(fr) else fr
    lines = [f"# Dépanneur, traduction « {lang} » de docs/depanneur/arbre.fr.toml (lot D2, étape 572).",
             "# Seules les VALEURS se traduisent ; clés, identifiants, ordre et nombre de textes = ceux du français",
             "# (python scripts/build_depanneur.py refuse tout écart, et tout nombre différent : menus, ports, versions).",
             "# " + {"en": "Anglais", "de": "Allemand VOUVOYÉ (Sie)", "es": "Espagnol tutoyé (tú), comme le guide",
                   "pt": "Portugais du Brésil (você), comme le guide"}[lang]
             + " ; glossaire docs/i18n-glossaire.md ; libellés cités = ceux des catalogues de la langue.",
             "# Contenu public : ni adresse IP ni « @ ».",
             f'langue = "{lang}"', f"titre = {_toml_str(pick(['titre'], texts['titre']))}",
             f"intro = {_toml_str(pick(['intro'], texts['intro']))}", ""]
    for gid, g in texts["profil"].items():
        lines.append(f"[profil.{gid}]")
        lines.append(f"titre = {_toml_str(pick(['profil', gid, 'titre'], g['titre']))}")
        choix = ", ".join(f"{cid} = {_toml_str(pick(['profil', gid, 'choix', cid], t))}" for cid, t in g["choix"].items())
        lines += [f"choix = {{ {choix} }}", ""]
    for i, x in enumerate(texts["sortie"]):
        lines += ["[[sortie]]", f"titre = {_toml_str(pick(['sortie', i, 'titre'], x['titre']))}",
                  f"texte = {_toml_str(pick(['sortie', i, 'texte'], x['texte']))}", ""]
    for ident, node in texts["noeud"].items():
        lines.append(f"[noeud.{ident}]")
        for key, value in node.items():
            if isinstance(value, list):
                lines.append(f"{key} = [")
                lines += [f"  {_toml_str(pick(['noeud', ident, key, i], v))}," for i, v in enumerate(value)]
                lines.append("]")
            else:
                lines.append(f"{key} = {_toml_str(pick(['noeud', ident, key], value))}")
        lines.append("")
    return "\n".join(lines)


def _numbers(text: str) -> list[str]:
    return sorted(n.replace(",", ".") for n in NUMBER_RE.findall(text))     # « 2,5 » (fr) = « 2.5 » (en)


def check_translation(fr_texts: dict, tr: dict, lang: str) -> list[str]:
    """Fautes d'une traduction : même forme que `extract(français)`, aucun texte vide, mêmes nombres."""
    errors: list[str] = []
    if tr.get("langue") != lang:
        errors.append(f"{lang} : langue = {lang!r} attendu")

    def walk(where: str, fr, other) -> None:
        if isinstance(fr, dict):
            if not isinstance(other, dict):
                errors.append(f"{lang} {where} : table attendue")
                return
            for key in fr.keys() - other.keys():
                errors.append(f"{lang} {where}.{key} : manquant")
            for key in other.keys() - fr.keys():
                errors.append(f"{lang} {where}.{key} : en trop (absent du français)")
            for key in fr.keys() & other.keys():
                walk(f"{where}.{key}", fr[key], other[key])
        elif isinstance(fr, list):
            if not isinstance(other, list) or len(other) != len(fr):
                errors.append(f"{lang} {where} : {len(fr)} textes attendus, comme en français")
                return
            for i, (a, b) in enumerate(zip(fr, other)):
                walk(f"{where}[{i}]", a, b)
        else:
            if not isinstance(other, str) or not other.strip():
                errors.append(f"{lang} {where} : texte vide")
            elif _numbers(fr) != _numbers(other):
                errors.append(f"{lang} {where} : nombres {NUMBER_RE.findall(other)} au lieu de {NUMBER_RE.findall(fr)}")
            elif IP_RE.search(other) or "@" in other:
                errors.append(f"{lang} {where} : adresse IP ou « @ » interdite")
    body = {k: v for k, v in tr.items() if k != "langue"}
    walk("", fr_texts, body)
    return errors


def merge(fr: dict, tr: dict) -> dict:
    """Arbre complet dans la langue de `tr` (déjà vérifiée) : structure du français, textes de la traduction."""
    import copy
    tree = copy.deepcopy(fr)
    tree["titre"], tree["intro"] = tr["titre"], tr["intro"]
    for g in tree.get("profil", []):
        g["titre"] = tr["profil"][g["id"]]["titre"]
        for c in g["choix"]:
            c["texte"] = tr["profil"][g["id"]]["choix"][c["id"]]
    for item, t in zip(tree.get("sortie", []), tr["sortie"]):
        item["titre"], item["texte"] = t["titre"], t["texte"]
    for ident, texts in tr["noeud"].items():
        node = tree["noeud"][ident]
        node["titre"] = texts["titre"]
        if "ou" in texts:
            node["ou"] = texts["ou"]
        for r, t in zip(node.get("reponses", []), texts.get("reponses", [])):
            r["texte"] = t
        if "cause" in texts:
            node["cause"] = texts["cause"]
            node["faire"] = [t if isinstance(f, str) else {**f, "texte": t} for f, t in zip(node["faire"], texts["faire"])]
    return tree


def load_lang(lang: str, fr: dict | None = None) -> dict:
    """Arbre complet d'une langue ; DepanneurError si la traduction est absente ou fautive."""
    fr = fr or load("fr")
    if lang == "fr":
        return fr
    path = SOURCE / f"arbre.{lang}.toml"
    if not path.exists():
        raise DepanneurError(f"{path.name} absent : python scripts/build_depanneur.py --squelette {lang}")
    tr = tomllib.loads(path.read_text(encoding="utf-8"))
    errors = check_translation(extract(fr), tr, lang)
    if errors:
        raise DepanneurError("\n".join(errors))
    return merge(fr, tr)


# ----------------------------------------------------------------------------------------------- sortie
def to_json(tree: dict, lang: str = "fr", ui: dict | None = None) -> dict:
    texts = station_texts(lang)
    mapping = guide_ids(lang) if lang != "fr" else None
    headings = guide_headings(guide_page(lang))
    ui = ui or interface()

    def guide_entry(g: str) -> dict:
        local = mapping[g] if mapping else g
        return {"id": local, "titre": headings[local], "lien": guide_url(local, lang)}
    nodes = {}
    for ident, node in tree["noeud"].items():
        kind = node["type"]
        if kind == "question":
            nodes[ident] = {"type": kind, "titre": node["titre"], "ou": node.get("ou"),
                            "reponses": [{"texte": r["texte"], "vers": r["vers"], **({"si": r["si"]} if "si" in r else {})}
                                         for r in node["reponses"]],
                            "indices": node.get("indices", []), **({"test": node["test"]} if "test" in node else {})}
        elif kind == "renvoi":
            nodes[ident] = {"type": kind, "vers": node["vers"]}
        elif kind == "navigateur":
            nodes[ident] = {"type": kind, "titre": node["titre"], "controles": node["controles"],
                            "echecs": node.get("echecs", {}), "vers": node["vers"]}
        else:
            faire = [{"texte": f} if isinstance(f, str) else {"texte": f["texte"], **({"si": f["si"]} if "si" in f else {})}
                     for f in node["faire"]]
            nodes[ident] = {"type": kind, "titre": node["titre"], "cause": node["cause"], "faire": faire,
                            "securite": bool(node.get("securite")),
                            "textes_station": [{"cle": k, "texte": texts[k]} for k in node.get("textes_station", [])],
                            "menus": node.get("menus", []),
                            "codes": [{"code": c, "lien": code_url(c)} for c in node.get("codes", [])],
                            "guide": [guide_entry(g) for g in node.get("guide", [])],
                            "voir_aussi": node.get("voir_aussi", [])}
    profil = [{"id": g["id"], "titre": g["titre"], "multiple": bool(g.get("multiple")),
               "choix": [{"id": c["id"], "texte": c["texte"]} for c in g["choix"]]} for g in tree.get("profil", [])]
    return {"format": FORMAT, "langue": lang, "titre": tree["titre"], "intro": tree["intro"], "depart": tree["depart"],
            "ui": ui[lang], "guide_frequents": guide_entry("p-08-82-problèmes-fréquents"),
            "langues": [{"code": code, "nom": ui[code]["nom_langue"], "url": page_url(code)} for code in LANGS],
            **({"titre_suffixe": tree["titre_suffixe"]} if tree.get("titre_suffixe") else {}),
            "profil": profil,
            "codes": dict(tree.get("raccourcis", {})), "erreurs": f"{PAGES}erreurs/",
            "sortie": [{"titre": s["titre"], "texte": s["texte"], **({"si": s["si"]} if "si" in s else {})}
                       for s in tree.get("sortie", [])], "noeuds": nodes}


def _json_text(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1) + "\n"


EXTRA_CSS = """
main{max-width:68rem}
.haut-page{display:flex;flex-wrap:wrap;gap:.8rem 1.5rem;align-items:end;justify-content:space-between}
.haut-page p{color:var(--doux);margin:.2rem 0 0;max-width:40rem}
#code-form{display:flex;gap:.5rem}
#code-form input{font:inherit;width:17rem;max-width:100%;padding:.5rem .7rem;border:1px solid var(--ligne);border-radius:.5rem;background:var(--carte);color:var(--texte)}
button{font:inherit;font-weight:600;border:1px solid var(--ligne);background:var(--carte);color:var(--texte);border-radius:.6rem;padding:.6rem .8rem;cursor:pointer;text-align:left}
button:hover{border-color:var(--accent)}
button:focus-visible,input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
button:disabled{opacity:.45;cursor:default}
.grille{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(0,1fr);gap:1.5rem;margin-top:1.2rem;align-items:start}
.carte{background:var(--carte);border:1px solid var(--ligne);border-radius:.8rem;padding:1.2rem 1.4rem}
.genre{color:var(--accent);font-weight:600;font-size:.92rem}
.carte h2{border:0;margin:.2rem 0 .6rem;padding:0;font-size:1.45rem;line-height:1.25}
.ou{background:var(--fond);border:1px dashed var(--ligne);border-radius:.5rem;padding:.5rem .8rem;color:var(--doux);margin:0 0 1rem}
.ou strong{color:var(--texte)}
.reponses{display:grid;gap:.55rem}
.reponses button{display:flex;justify-content:space-between;gap:.8rem;align-items:center;min-height:3rem}
.reponses button::after{content:"\\203A";color:var(--accent);font-size:1.3rem}
.conclusion{border-left:.4rem solid var(--ok)}
.conclusion.securite{border-left-color:var(--emission)}
.cause{font-size:1.05rem}
.puces{display:flex;flex-wrap:wrap;gap:.4rem;margin:.4rem 0 .9rem}
.puce{font-size:.9rem;border:1px solid var(--ligne);border-radius:999px;padding:.1rem .7rem;background:var(--fond);white-space:nowrap}
a.puce{color:var(--emission);border-color:var(--emission);text-decoration:none}
.station{border-left:3px solid #e0a040;padding:.3rem .8rem;color:var(--doux);margin:.6rem 0}
.station strong{color:#e0a040;font-weight:600}
.aussi{display:flex;flex-wrap:wrap;gap:.5rem;margin:.6rem 0}
.sortie{border-top:1px solid var(--ligne);margin-top:1rem;padding-top:.8rem}
.sortie h3{margin-bottom:.4rem}
.sortie li strong{color:var(--texte)}
.sortie ol{color:var(--doux)}
.outils{display:flex;flex-wrap:wrap;gap:.5rem;margin-top:1rem}
.outils button{font-weight:500;padding:.45rem .7rem}
.langues{margin:0 0 .4rem;font-size:.92rem;color:var(--doux)}
.langues a{color:var(--doux)}
.langues a[aria-current]{color:var(--texte);font-weight:600;text-decoration:none}
#message{color:var(--doux);font-size:.92rem;margin-top:.6rem;overflow-wrap:anywhere}
.parcours{position:sticky;top:1rem}
.parcours h3{margin-bottom:.7rem}
.etape{position:relative;padding:0 0 .8rem 1.8rem;font-size:.95rem}
.etape::before{content:"";position:absolute;left:.5rem;top:.4rem;bottom:-.3rem;width:2px;background:var(--accent)}
.etape:last-child::before{display:none}
.etape i{position:absolute;left:.1rem;top:.3rem;width:.9rem;height:.9rem;border-radius:50%;background:var(--fond);border:2px solid var(--accent)}
.etape.ici i{background:var(--accent)}
.etape a{color:var(--texte);font-weight:600;text-decoration:none}
.etape a:hover{text-decoration:underline}
.etape small{display:block;color:var(--doux)}
noscript p{background:var(--carte);padding:1rem;border-radius:.5rem}
[hidden]{display:none!important}
h1 .suffixe{font-size:.55em;font-weight:600;margin-left:.08em;letter-spacing:.02em}
.infos{background:var(--carte);border:1px solid var(--ligne);border-left:.3rem solid #e0a040;border-radius:.6rem;padding:.5rem .9rem;margin-top:1.2rem}
.infos p{margin:.2rem 0}
.codes-recents{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center;margin:.3rem 0}
.puce-code{font-size:.92rem;font-weight:500;border:1px solid #e0a040;border-radius:999px;padding:.2rem .7rem;background:var(--fond);color:var(--texte);text-decoration:none}
#profil .carte,.bandeau{margin-top:1.2rem}
#profil h2{border:0;margin:0 0 .3rem;padding:0;font-size:1.4rem}
.aide{color:var(--doux)}
.source{border-left:.25rem solid #e0a040;padding:.2rem .7rem;margin:.4rem 0;color:var(--texte)}
.groupes{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:.4rem 1.8rem;margin:.8rem 0}
.groupe h3{margin:.4rem 0 .5rem;font-size:1rem}
.choix{display:flex;flex-wrap:wrap;gap:.5rem}
.puce-choix{font-weight:500;border-radius:999px;padding:.45rem .9rem;color:var(--doux);background:var(--fond);min-height:2.5rem}
.puce-choix[aria-pressed=true]{background:#163626;border-color:var(--ok);color:var(--texte);font-weight:600}
.puce-choix[aria-pressed=true]::before{content:"\\2713  ";color:var(--ok)}
button.principal{background:var(--accent);border-color:var(--accent);color:#fff}
.bandeau{background:var(--carte);border:1px solid var(--ligne);border-radius:.6rem;padding:.5rem .9rem;margin-bottom:0}
.bandeau strong{color:var(--ok)}
button.lien{background:none;border:0;padding:0 .2rem;color:var(--accent);text-decoration:underline;font-weight:500}
.etape.deduite i{border-color:var(--ok);background:#163626}
.etape.deduite small{color:var(--ok)}
.test{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;margin:0 0 1rem}
.test input{font:inherit;flex:1 1 14rem;padding:.55rem .7rem;border:1px solid var(--ligne);border-radius:.5rem;background:var(--fond);color:var(--texte)}
.bouton-test{font-weight:600;border-radius:.6rem;padding:.55rem .9rem;background:var(--accent);color:#fff;text-decoration:none}
.bouton-test[aria-disabled=true]{opacity:.45;pointer-events:none}
.test .aide{flex-basis:100%;margin:0;font-size:.9rem;overflow-wrap:anywhere}
.controles{list-style:none;margin:.2rem 0 .8rem;padding:0}
.controles li{padding:.45rem .7rem;border:1px solid var(--ligne);border-radius:.5rem;margin:.4rem 0}
.controles li::before{margin-right:.4rem}
.controles li.ok::before{content:"\\2713";color:var(--ok)}
.controles li.doute::before{content:"!";color:#e0a040;font-weight:700}
.controles li.echec{border-color:var(--emission)}
.controles li.echec::before{content:"\\2717";color:var(--emission)}
@media (max-width:46rem){.grille,.groupes{grid-template-columns:minmax(0,1fr)}.parcours{position:static}}
@media print{.outils,#code-form,.parcours,.reponses,footer{display:none}.grille{display:block}}
"""

APP_JS = r"""
(function () {
  var data = JSON.parse(document.getElementById("arbre").textContent);
  var N = data.noeuds, G = data.profil, KEY = "trx-depanneur-station";
  var S = {}, path = [], C = null, ORT = [], V = "";   // C, ORT, V : envoyés par la station (étape 474)
  var SRC = "";                                        // d'où viennent les choix de « Ta station » : lien ou visite
  function U(k, f) {      // textes de l'interface dans la langue de la page (docs/depanneur/interface.toml, étape 572)
    var t = Object.prototype.hasOwnProperty.call(data.ui, k) ? data.ui[k] : k;
    for (var x in f || {}) t = t.split("{" + x + "}").join(String(f[x]));
    return t;
  }
  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function group(id) { for (var i = 0; i < G.length; i++) if (G[i].id === id) return G[i]; return null; }
  function label(g, v) { var gr = group(g); for (var i = 0; gr && i < gr.choix.length; i++) if (gr.choix[i].id === v) return gr.choix[i].texte; return v; }
  function clean(x) {   // garde seulement des groupes et des choix connus ; un seul choix si le groupe n'est pas multiple
    var out = {};
    G.forEach(function (g) {
      var v = ((x && x[g.id]) || []).filter(function (c) { return g.choix.some(function (o) { return o.id === c; }); });
      if (!g.multiple) v = v.slice(0, 1);
      if (v.length) out[g.id] = v;
    });
    return out;
  }
  function save() { try { localStorage.setItem(KEY, JSON.stringify(S)); } catch (e) {} }
  function stored() { try { return clean(JSON.parse(localStorage.getItem(KEY) || "{}")); } catch (e) { return {}; } }
  function known(g) { return S[g] && S[g].length; }
  function allowed(si) {   // condition `si` : vraie si le groupe est inconnu ou si l'un des choix correspond
    if (!si) return true;
    for (var g in si) if (known(g) && !si[g].some(function (v) { return S[g].indexOf(v) >= 0; })) return false;
    return true;
  }
  function answers(n) { var a = n.reponses.filter(function (r) { return allowed(r.si); }); return a.length ? a : n.reponses; }
  function resolve(id) { var guard = 0; while (N[id] && N[id].type === "renvoi" && guard++ < 20) id = N[id].vers; return id; }
  function deduce(n) {     // réponse déduite de « Ta station », ou null
    var hints = n.indices || [];
    for (var i = 0; i < hints.length; i++) {
      var h = hints[i];
      if (h.source === "constat" && C) {       // constats envoyés par la station (lien de la console, étape 474)
        if (C.indexOf(h.id) >= 0 && h.present) return h.present;
        if (C.indexOf(h.id) < 0 && h.absent) return h.absent;
        continue;
      }
      if (h.source !== "profil" || !known(h.groupe)) continue;
      var hit = S[h.groupe].filter(function (v) { return h.valeurs[v]; });
      if (hit.length === 1) return h.valeurs[hit[0]];
    }
    return null;
  }
  function advance(id) {
    id = resolve(id);
    for (var guard = 0; N[id] && N[id].type === "question" && guard < 30; guard++) {
      var t = deduce(N[id]); if (!t) break;
      path.push({ id: id, ded: true }); id = resolve(t);
    }
    path.push({ id: id });
  }
  function restart() { path = []; advance(data.depart); }
  function answerText(i) {
    var n = N[path[i].id], next = path[i + 1] && path[i + 1].id;
    if (n && n.type === "navigateur" && next) return U("verifie_ici");
    if (!n || n.type !== "question" || !next) return "";
    for (var k = 0; k < n.reponses.length; k++) if (resolve(n.reponses[k].vers) === next) return n.reponses[k].texte;
    var t = N[next]; return t && t.titre ? t.titre : "";
  }
  function summary() {
    var parts = [];
    G.forEach(function (g) { if (known(g.id)) parts.push(S[g.id].map(function (v) { return label(g.id, v); }).join(" + ")); });
    return parts.length ? parts.join(" · ") : U("rien_indique");
  }
  // ------------------------------------------------------------------------------------------- « Ta station »
  function showProfile() {
    $("depannage").hidden = true; $("profil").hidden = false;
    var src = $("source-profil");
    src.textContent = SRC === "lien" ? U("source_lien")
                    : SRC === "visite" ? U("source_visite") : "";
    src.hidden = !src.textContent;
    var box = $("groupes"); box.textContent = "";
    G.forEach(function (g) {
      var d = el("div", "groupe"); d.appendChild(el("h3", null, g.titre));
      var chips = el("div", "choix");
      g.choix.forEach(function (o) {
        var b = el("button", "puce-choix", o.texte); b.type = "button";
        b.setAttribute("aria-pressed", known(g.id) && S[g.id].indexOf(o.id) >= 0 ? "true" : "false");
        b.onclick = function () {
          var cur = S[g.id] || [], on = cur.indexOf(o.id) >= 0;
          if (g.multiple) cur = on ? cur.filter(function (x) { return x !== o.id; }) : cur.concat([o.id]);
          else cur = on ? [] : [o.id];
          if (cur.length) S[g.id] = cur; else delete S[g.id];
          showProfile();
        };
        chips.appendChild(b);
      });
      d.appendChild(chips); box.appendChild(d);
    });
  }
  function start(keep) { if (keep) save(); restart(); go(); }
  // ------------------------------------------------------------------------------------------- dépannage
  function render() {
    $("profil").hidden = true; $("depannage").hidden = false;
    $("station-texte").textContent = summary();
    var cur = path[path.length - 1], n = N[cur.id], card = $("carte");
    card.textContent = "";
    if (n.type === "question") {
      card.className = "carte";
      var asked = path.filter(function (p) { return !p.ded && N[p.id].type === "question"; }).length;
      card.appendChild(el("div", "genre", asked <= 1 ? U("pour_commencer") : U("question", { n: asked - 1 })));
      card.appendChild(el("h2", null, n.titre));
      if (n.ou) { var ou = el("p", "ou"); ou.appendChild(el("strong", null, U("ou_regarder"))); ou.appendChild(document.createTextNode(n.ou)); card.appendChild(ou); }
      if (n.test) card.appendChild(testBox(n.test.port));
      var list = el("div", "reponses");
      answers(n).forEach(function (r) { var b = el("button", null, r.texte); b.type = "button"; b.onclick = function () { advance(r.vers); go(); }; list.appendChild(b); });
      card.appendChild(list);
    } else if (n.type === "navigateur") {
      card.className = "carte";
      card.appendChild(el("div", "genre", U("verification")));
      card.appendChild(el("h2", null, n.titre));
      var res = checks(n.controles), ul = el("ul", "controles"), failed = null;
      res.forEach(function (r) {
        var li = el("li", r.etat); li.appendChild(el("strong", null, r.titre + " : ")); li.appendChild(document.createTextNode(r.texte)); ul.appendChild(li);
        if (r.etat === "echec" && !failed && n.echecs[r.id]) failed = n.echecs[r.id];
      });
      card.appendChild(ul);
      card.appendChild(el("p", "aide", U("rien_envoye")));
      var acts = el("div", "reponses");
      if (failed) { var f = el("button", null, U("voir_solution")); f.type = "button"; f.onclick = function () { advance(failed); go(); }; acts.appendChild(f); }
      var c = el("button", null, failed ? U("continuer_quand_meme") : U("continuer")); c.type = "button"; c.onclick = function () { advance(n.vers); go(); }; acts.appendChild(c);
      card.appendChild(acts);
    } else {
      card.className = "carte conclusion" + (n.securite ? " securite" : "");
      card.appendChild(el("div", "genre", U("cause")));
      card.appendChild(el("h2", null, n.titre));
      card.appendChild(el("p", "cause", n.cause));
      var ol = el("ol"); n.faire.forEach(function (f) { if (allowed(f.si)) ol.appendChild(el("li", null, f.texte)); }); card.appendChild(ol);
      if (n.menus.length || n.codes.length) {
        var p = el("div", "puces");
        n.menus.forEach(function (m) { p.appendChild(el("span", "puce", U("menu", { m: m }))); });
        n.codes.forEach(function (c) { var a = el("a", "puce", c.code); a.href = c.lien; a.target = "_blank"; a.rel = "noopener noreferrer"; p.appendChild(a); });
        card.appendChild(p);
      }
      n.textes_station.forEach(function (t) {
        var q = el("p", "station"); q.appendChild(el("strong", null, U("tableau_station"))); q.appendChild(document.createTextNode(fill(t.texte))); card.appendChild(q);
      });
      if (n.guide.length) {
        var g = el("p"); g.appendChild(document.createTextNode(U("guide_operateur")));
        n.guide.forEach(function (x, i) { if (i) g.appendChild(document.createTextNode(" · ")); var a = el("a", null, x.titre); a.href = x.lien; a.target = "_blank"; a.rel = "noopener noreferrer"; g.appendChild(a); });
        card.appendChild(g);
      }
      if (n.voir_aussi.length) {
        var also = el("div", "aussi");
        n.voir_aussi.forEach(function (v) { var t = N[resolve(v)]; var b = el("button", null, U("voir_aussi") + (t.titre || v)); b.type = "button"; b.onclick = function () { advance(v); go(); }; also.appendChild(b); });
        card.appendChild(also);
      }
      var s = el("div", "sortie"); s.appendChild(el("h3", null, U("toujours_pas")));
      var so = el("ol"); data.sortie.filter(function (x) { return allowed(x.si); }).forEach(function (x) { var li = el("li"); li.appendChild(el("strong", null, x.titre)); li.appendChild(document.createTextNode(" : " + x.texte)); so.appendChild(li); });
      s.appendChild(so); card.appendChild(s);
    }
    var route = $("route"); route.textContent = "";
    path.forEach(function (p, i) {
      var step = el("div", "etape" + (i === path.length - 1 ? " ici" : "") + (p.ded ? " deduite" : "")); step.appendChild(el("i"));
      var a = el("a", null, N[p.id].titre); a.href = "#n=" + p.id;
      a.onclick = function (e) { e.preventDefault(); path = path.slice(0, i); path.push({ id: p.id }); go(); };
      step.appendChild(a);
      var ans = answerText(i); if (ans) step.appendChild(el("small", null, (p.ded ? U("d_apres_station") : "→ ") + ans));
      route.appendChild(step);
    });
    $("retour").disabled = !path.slice(0, -1).some(function (p) { return !p.ded; });
  }
  // ------------------------------------------------------------------ contrôles locaux du navigateur (étape 472)
  function browser() {
    var ua = navigator.userAgent, m, rules = [
      [/Edg\/(\d+)/, "Edge", 110], [/SamsungBrowser\/(\d+)/, "Samsung Internet", 20], [/OPR\/(\d+)/, "Opera", 95],
      [/Firefox\/(\d+)/, "Firefox", 115], [/Chrome\/(\d+)/, "Chrome", 110], [/Version\/(\d+)[^ ]* .*Safari/, "Safari", 16]];
    for (var i = 0; i < rules.length; i++) if ((m = rules[i][0].exec(ua))) return { nom: rules[i][1], v: +m[1], min: rules[i][2] };
    return { nom: "", v: 0, min: 0 };
  }
  function checks(controls) {
    var out = [], b = browser();
    controls.forEach(function (c) {
      if (c === "ancien") out.push(!b.nom ? { id: c, etat: "doute", titre: U("navigateur"), texte: U("nav_inconnu") }
        : b.v < b.min ? { id: c, etat: "echec", titre: U("navigateur"), texte: U("nav_ancien", { nom: b.nom, v: b.v }) }
        : { id: c, etat: "ok", titre: U("navigateur"), texte: U("nav_a_jour", { nom: b.nom, v: b.v }) });
      if (c === "webrtc") {
        var ok = typeof RTCPeerConnection === "function" && !!navigator.mediaDevices && typeof navigator.mediaDevices.getUserMedia === "function";
        out.push({ id: c, etat: ok ? "ok" : "echec", titre: U("webrtc"), texte: ok ? U("webrtc_ok") : U("webrtc_absent") });
      }
      if (c === "sortie") {
        var sink = typeof HTMLMediaElement !== "undefined" && "setSinkId" in HTMLMediaElement.prototype;
        out.push({ id: c, etat: sink ? "ok" : "doute", titre: U("sortie_son"),
                   texte: sink ? U("sortie_ok") : U("sortie_absente") });
      }
    });
    return out;
  }
  // ------------------------------------------------------------------ test guidé https://<adresse>:<port>/health
  var ADDR = "trx-depanneur-adresse";
  function host(raw) {
    var h = String(raw || "").trim().replace(/^https?:\/\//i, "").split(/[\/?#]/)[0];
    if (/^\[[0-9a-fA-F:.]+\](:\d+)?$/.test(h)) return h.replace(/\](:\d+)?$/, "]");
    h = h.split(":")[0];
    return /^[A-Za-z0-9.-]{1,253}$/.test(h) ? h : "";
  }
  function testBox(port) {
    var box = el("div", "test"), input = el("input"), link = el("a", "bouton-test", U("ouvrir_test"));
    input.id = "adresse-test"; input.placeholder = U("adresse_placeholder"); input.autocomplete = "off";
    input.setAttribute("aria-label", U("adresse_aria"));
    try { input.value = localStorage.getItem(ADDR) || ""; } catch (e) {}
    link.target = "_blank"; link.rel = "noopener noreferrer";
    var hint = el("p", "aide");
    function update() {
      var h = host(input.value);
      if (h) { link.href = "https://" + h + ":" + port + "/health"; link.removeAttribute("aria-disabled"); hint.textContent = U("test_ouvre", { url: link.href }); }
      else { link.removeAttribute("href"); link.setAttribute("aria-disabled", "true"); hint.textContent = U("adresse_aide"); }
      try { localStorage.setItem(ADDR, input.value.trim()); } catch (e) {}
    }
    input.oninput = update; update();
    box.appendChild(input); box.appendChild(link); box.appendChild(hint);
    return box;
  }
  function fill(text) {
    return text.replace(/\{address\}/g, U("fill_adresse")).replace(/\{iface\}/g, U("fill_wifi"))
               .replace(/\{minutes\}/g, "N").replace(/\{[a-z_]+\}/g, "…");
  }
  function encodeProfile() { return G.filter(function (g) { return known(g.id); }).map(function (g) { return g.id + ":" + S[g.id].join("+"); }).join(","); }
  function hash() {
    var last = path[path.length - 1].id, mid = path.slice(1, -1).map(function (p) { return (p.ded ? "~" : "") + p.id; });
    var s = encodeProfile();
    return "#n=" + last + (mid.length ? "&p=" + mid.join(".") : "") + (s ? "&s=" + s : "") + extra();
  }
  function extra() {
    return (V ? "&v=" + V : "") + (C ? "&c=" + (C.length ? C.join(".") : "-") : "") + (ORT.length ? "&ort=" + ORT.join(".") : "");
  }
  function renderInfos() {   // version et derniers codes d'erreur envoyés par la station
    var box = $("infos"); box.textContent = "";
    if (!V && !ORT.length) { box.hidden = true; return; }
    if (V) box.appendChild(el("p", null, U("version") + V));
    if (ORT.length) {
      var p = el("div", "codes-recents"); p.appendChild(el("strong", null, U("derniers_codes")));
      ORT.forEach(function (n) {
        var code = "ORT-" + n, target = data.codes[code];
        if (target) {
          var b = el("button", "puce-code", code + " · " + N[target].titre); b.type = "button";
          b.onclick = function () { path = [{ id: data.depart }, { id: target }]; go(); }; p.appendChild(b);
        } else {
          var a = el("a", "puce-code", code); a.href = data.erreurs + code + "/"; a.target = "_blank"; a.rel = "noopener noreferrer"; p.appendChild(a);
        }
      });
      box.appendChild(p);
    }
    box.hidden = false;
  }
  function go() { try { history.replaceState(null, "", hash()); } catch (e) {} $("message").textContent = ""; render(); $("carte").scrollIntoView({ block: "nearest" }); }
  function fromCode(raw) {
    var c = String(raw || "").trim().toUpperCase(); if (/^\d{4}$/.test(c)) c = "ORT-" + c;
    if (data.codes[c]) { path = [{ id: data.depart }, { id: data.codes[c] }]; go(); return; }
    render();
    if (/^[A-Z]{3}-\d{4}$/.test(c)) {
      $("message").textContent = U("code_absent", { code: c });
      var a = el("a", null, U("page_code", { code: c })); a.href = data.erreurs + c + "/"; a.target = "_blank"; a.rel = "noopener noreferrer"; $("message").appendChild(a);
    } else if (c) $("message").textContent = U("code_attendu");
  }
  function fromHash() {
    var h = location.hash.slice(1), q = {};
    h.split("&").forEach(function (kv) { var i = kv.indexOf("="); if (i > 0) q[kv.slice(0, i)] = decodeURIComponent(kv.slice(i + 1)); });
    if (q.l && q.l !== data.langue) {      // lien de la station dans une autre langue (l=en…) : page de cette langue
      var other = data.langues.filter(function (x) { return x.code === q.l; })[0];
      if (other) { location.replace(other.url + "#" + h.split("&").filter(function (kv) { return kv.indexOf("l=") !== 0; }).join("&")); return; }
    }
    S = stored();
    SRC = Object.keys(S).length ? "visite" : "";
    if (q.s != null) {
      SRC = "lien";
      var x = {}; q.s.split(",").forEach(function (part) { var j = part.indexOf(":"); if (j > 0) x[part.slice(0, j)] = part.slice(j + 1).split("+"); });
      S = clean(x);
    }
    V = q.v && /^\d+\.\d+\.\d+$/.test(q.v) ? q.v : "";
    C = q.c == null ? null : q.c === "-" ? [] : q.c.split(".").filter(function (x) { return /^[a-z][a-z0-9_]{0,40}$/.test(x); });
    ORT = (q.ort || "").split(".").filter(function (x) { return /^\d{4}$/.test(x); }).slice(0, 10);
    renderInfos();
    if (q.code) { restart(); fromCode(q.code); return; }
    var id = q.n && N[q.n] ? resolve(q.n) : null;
    if (!id) { showProfile(); return; }   // chaque visite commence par « Ta station » (décision du 2026-12-02)
    path = [{ id: data.depart }];
    (q.p || "").split(".").forEach(function (x) { var ded = x.charAt(0) === "~", k = ded ? x.slice(1) : x; if (N[k]) path.push({ id: resolve(k), ded: ded }); });
    if (id !== data.depart) path.push({ id: id });
    render();
  }
  $("commencer").onclick = function () { start(true); };
  $("effacer").onclick = function () { S = {}; try { localStorage.removeItem(KEY); } catch (e) {} showProfile(); };
  $("passer").onclick = function () { S = {}; start(false); };
  $("modifier").onclick = function () { showProfile(); };
  $("retour").onclick = function () {
    while (path.length > 1) { path.pop(); if (!path[path.length - 1].ded) break; }
    if (path[path.length - 1].ded) { var keep = path[path.length - 1]; path.pop(); path.push({ id: keep.id }); }
    go();
  };
  $("recommencer").onclick = function () { restart(); go(); };
  $("copier").onclick = function () {
    var url = location.href.split("#")[0] + hash();
    var done = function () { $("message").textContent = U("lien_copie", { url: url }); };
    if (navigator.clipboard) navigator.clipboard.writeText(url).then(done, function () { $("message").textContent = url; });
    else $("message").textContent = url;
  };
  $("code-form").onsubmit = function (e) { e.preventDefault(); if (!path.length) restart(); fromCode($("code").value); };
  window.addEventListener("hashchange", function () { if (location.hash.slice(1) !== hash().slice(1)) fromHash(); });
  // Langues (étape 572) : le lien d'une autre langue garde l'étape en cours (partie après « # »)
  Array.prototype.forEach.call(document.querySelectorAll(".langues a[data-langue]"), function (a) {
    a.onclick = function (e) { e.preventDefault(); location.href = a.href.split("#")[0] + hash(); };
  });
  fromHash();
})();
"""


def render_page(data: dict) -> str:
    esc = html.escape
    ui = data["ui"]
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    langs = " · ".join(f'<a href="{esc(x["url"])}" data-langue="{x["code"]}"' + (' aria-current="page"' if x["code"] == data["langue"] else "")
                       + f'>{esc(x["nom"])}</a>' for x in data["langues"])
    out = ["<!doctype html>", "<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->", "<!-- Copyright (C) 2026 RF-DIY.COM -->",
           f"<!-- Fabriqué par scripts/build_depanneur.py depuis docs/depanneur/arbre.{data['langue']}.toml : ne pas modifier à la main. -->",
           f'<html lang="{data["langue"]}">', "<head>", '<meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           f"<title>{esc(data['titre'] + data.get('titre_suffixe', ''))}</title>",
           f"<style>{base.CSS.strip()}{EXTRA_CSS.strip()}</style>", "</head>", "<body>", "<main>",
           f'<p class="langues">{langs}</p>',
           '<div class="haut-page"><div>', f"<h1>{esc(data['titre'])}" + (f'<small class="suffixe"><em>{esc(data["titre_suffixe"])}</em></small>'
                                           if data.get("titre_suffixe") else "") + "</h1>", f"<p>{esc(data['intro'])}</p>", "</div>",
           f'<form id="code-form"><input id="code" placeholder="{esc(ui["code_placeholder"])}" aria-label="{esc(ui["code_placeholder"])}" autocomplete="off">'
           f'<button type="submit">{esc(ui["aller"])}</button></form></div>',
           f'<noscript><p>{esc(ui["noscript"])}'
           f'<a href="{esc(data["guide_frequents"]["lien"])}">{esc(ui["noscript_lien"])}</a>.</p></noscript>',
           '<div id="infos" class="infos" hidden></div>',
           '<section id="profil" hidden><div class="carte">',
           f"<h2>{esc(ui['profil_titre'])}</h2>",
           f'<p class="aide">{esc(ui["profil_aide"])}</p>',
           '<p id="source-profil" class="source" hidden></p>',
           '<div id="groupes" class="groupes"></div>',
           f'<div class="outils"><button id="commencer" type="button" class="principal">{esc(ui["commencer"])}</button>'
           f'<button id="effacer" type="button">{esc(ui["effacer"])}</button><button id="passer" type="button">{esc(ui["passer"])}</button></div>',
           "</div></section>",
           '<section id="depannage" hidden>',
           f'<p class="bandeau"><strong>{esc(ui["ta_station"])}</strong> <span id="station-texte"></span> '
           f'<button id="modifier" type="button" class="lien">{esc(ui["modifier"])}</button></p>',
           '<div class="grille"><div>', '<div id="carte" class="carte"></div>',
           f'<div class="outils"><button id="retour" type="button">{esc(ui["retour"])}</button>'
           f'<button id="recommencer" type="button">{esc(ui["recommencer"])}</button>'
           f'<button id="copier" type="button">{esc(ui["copier"])}</button></div>',
           '<p id="message" aria-live="polite"></p>', "</div>",
           f'<aside class="carte parcours"><h3>{esc(ui["parcours"])}</h3><div id="route"></div></aside>', "</div>", "</section>",
           "<footer>",
           f'<p><a href="{guide_url("", data["langue"]).rstrip("#")}">{esc(ui["footer_guide"])}</a> · '
           f'<a href="{PAGES}erreurs/">{esc(ui["footer_codes"])}</a> · '
           f'<a href="{PAGES}console/">openRemoteTRX Console</a> · '
           f'<a href="{PAGES}{FOLDER}/arbre.{data["langue"]}.json">{esc(ui["footer_json"])}</a> · '
           f'<a href="{base.REPO_URL}" target="_blank" rel="noopener noreferrer">{esc(ui["footer_source"])}</a> · '
           f'<a href="{base.SITE_URL}" target="_blank" rel="noopener noreferrer">rf-diy.com</a></p>',
           "</footer>", "</main>",
           f'<script type="application/json" id="arbre">{payload}</script>',
           f"<script>{APP_JS.strip()}</script>", f"<script>{base.RESIZE_JS.strip()}</script>",
           "</body>", "</html>", ""]
    return "\n".join(out)


def station_nodes(tree: dict) -> dict:
    return {"url": LINK_URL, "liens": dict(sorted(tree.get("station", {}).items())),
            "codes": dict(sorted(tree.get("raccourcis", {}).items()))}       # codes ORT -> conclusion (lot D4)


def nodes_js(data: dict) -> str:
    """Données de la page de pilotage : aucun texte montré (les libellés sont dans les catalogues de la page)."""
    return ("// SPDX-License-Identifier: AGPL-3.0-or-later\n// Copyright (C) 2026 RF-DIY.COM\n"
            "// Fabriqué par scripts/build_depanneur.py d'après la table [station] de docs/depanneur/arbre.fr.toml :\n"
            "// ne pas modifier à la main. Refus, coupure ou échec de connexion -> nœud du dépanneur (lot D3).\n"
            "(function (root) {\n"
            f"  const data = Object.freeze({json.dumps(data, ensure_ascii=False, indent=2)});\n"
            '  if (typeof module === "object" && module.exports) module.exports = data;\n'
            "  else root.DEPANNEUR = data;\n"
            '})(typeof window !== "undefined" ? window : this);\n')


def build(site: Path = SITE) -> dict[Path, str]:
    pages: dict[Path, str] = {}
    fr = load("fr")
    ui = interface()
    for lang in LANGS:
        tree = load_lang(lang, fr)
        check(tree)
        data = to_json(tree, lang, ui)
        pages[site / FOLDER / f"arbre.{lang}.json"] = _json_text(data)
        pages[site / FOLDER / ("index.html" if lang == "fr" else f"{lang}/index.html")] = render_page(data)
        if lang == "fr":
            pages[IDS] = ids_text(tree)
            station = station_nodes(tree)
            pages[NODES_JSON] = _json_text(station)
            pages[NODES_JS] = nodes_js(station)
    return pages


def stale_pages(site: Path = SITE) -> list[Path]:
    return [p for p, text in build(site).items()
            if not p.exists() or p.read_bytes().replace(b"\r\n", b"\n") != text.encode("utf-8")]


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) == 2 and args[0] == "--squelette" and args[1] in TRANSLATED:
        # Fichier de traduction à jour de l'arbre français : textes déjà traduits gardés, nouveaux textes en français
        path = SOURCE / f"arbre.{args[1]}.toml"
        current = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        path.write_text(skeleton(args[1], extract(load("fr")), current), encoding="utf-8", newline="\n")
        print(f"{path} écrit : traduire les textes restés en français")
        return 0
    try:
        pages = build()
    except DepanneurError as exc:
        print("Dépanneur NON fabriqué :\n" + str(exc), file=sys.stderr)
        return 1
    written = 0
    for path, text in pages.items():
        data = text.encode("utf-8")
        if path.exists() and path.read_bytes().replace(b"\r\n", b"\n") == data:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        written += 1
    print(f"{written} fichier(s) écrit(s) sur {len(pages)} (docs/site/{FOLDER}, docs/depanneur/ids.txt, "
          "trxstation/depanneur_nodes.json, depanneur.js de la page)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
