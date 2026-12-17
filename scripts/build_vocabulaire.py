#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Vocabulaire radio de référence des cinq langues (étape 581, demande de l'utilisateur du 2026-12-17).

Données : `docs/i18n/vocabulaire/notions.toml` (la liste des notions, anglais d'Icom comme pivot) et
`docs/i18n/vocabulaire/<langue>.toml` (terme retenu chez nous, termes de la notice du poste avec leur page, variantes
interdites, note). Sources : notices de base de l'Icom IC-7300 dans les cinq langues, notice du Yaesu FTDX10 en
allemand. Une notice de fabricant est souvent traduite mot à mot : elle éclaire le choix, elle ne l'impose pas.

    python scripts/build_vocabulaire.py           fabrique docs/i18n/vocabulaire-radio.md (tableau lisible)
    python scripts/build_vocabulaire.py --check   cherche les variantes interdites dans les textes de chaque langue

`tests/test_vocabulaire.py` refuse une page périmée, une langue incomplète et toute variante interdite dans les textes
montrés à l'opérateur (catalogues de la station et de l'application, guide, notice de station.toml, dépanneur, mode
d'emploi de la console, traceur CAT, catalogue d'erreurs).
"""
from __future__ import annotations

import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "docs" / "i18n" / "vocabulaire"
MARKDOWN = ROOT / "docs" / "i18n" / "vocabulaire-radio.md"
LANGS = ("fr", "en", "de", "es", "pt")
NAMES = {"fr": "Français", "en": "English", "de": "Deutsch", "es": "Español", "pt": "Português (BR)"}
# Textes figés : les textes français de trx-qualif sont les ORIGINAUX du code et de la fiche de qualification (rapport
# en français, comparé aux fiches de référence par les tests) : ils ne suivent pas l'harmonisation (étape 581).
FROZEN = frozenset({"qualif.fr.json"})
_CODE_BLOCK = re.compile(r"^```.*?^```", re.M | re.S)


class VocabError(Exception):
    pass


def load() -> tuple[dict, dict[str, dict]]:
    notions = tomllib.loads((FOLDER / "notions.toml").read_text(encoding="utf-8"))["notions"]
    langs = {lang: tomllib.loads((FOLDER / f"{lang}.toml").read_text(encoding="utf-8")) for lang in LANGS}
    return notions, langs


def check(notions: dict, langs: dict[str, dict]) -> None:
    """Chaque langue décrit TOUTES les notions, et rien d'autre ; expressions interdites valides."""
    problems = []
    for lang, data in langs.items():
        if data.get("langue") != lang:
            problems.append(f"{lang}.toml : langue = « {data.get('langue')} »")
        terms = data.get("termes", {})
        if set(terms) != set(notions):
            problems.append(f"{lang}.toml : notions absentes {sorted(set(notions) - set(terms))}, "
                            f"en trop {sorted(set(terms) - set(notions))}")
        sources = data.get("sources", {})
        for nid, t in terms.items():
            if not isinstance(t.get("retenu"), str):
                problems.append(f"{lang}.{nid} : « retenu » absent")
            for n in t.get("notice", []):
                if n.get("source") not in sources or not n.get("terme") or not n.get("page"):
                    problems.append(f"{lang}.{nid} : notice incomplète ou source inconnue {n}")
            for pattern in t.get("interdit", []):
                try:
                    re.compile(pattern)
                except re.error as exc:
                    problems.append(f"{lang}.{nid} : expression interdite invalide {pattern!r} ({exc})")
    if problems:
        raise VocabError("\n".join(problems))


# ------------------------------------------------------------------ textes de chaque langue

def _strings(value, where: str):
    if isinstance(value, str):
        yield where, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v, f"{where}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _strings(v, f"{where}[{i}]")


def corpus(lang: str) -> list[tuple[str, str]]:
    """(endroit, texte) de tout ce qui est montré à l'opérateur dans cette langue (valeurs, jamais les clés)."""
    out: list[tuple[str, str]] = []
    for path in sorted((ROOT / "trxstation" / "i18n").glob(f"*.{lang}.json")):
        if path.name in FROZEN:
            continue
        out += _strings(json.loads(path.read_text(encoding="utf-8")), path.name)
    app = ROOT / "android" / "logic" / "src" / "main" / "resources" / "i18n" / f"app.{lang}.json"
    out += _strings(json.loads(app.read_text(encoding="utf-8")), app.name)
    for path in sorted((ROOT / "User-Guide" / lang).glob("*.md")):
        out.append((f"User-Guide/{lang}/{path.name}", _CODE_BLOCK.sub("", path.read_text(encoding="utf-8"))))
    suffix = "" if lang == "fr" else f".{lang}"
    for rel in (f"docs/station-toml/contenu{suffix}.toml", f"docs/console/contenu{suffix}.toml",
                f"docs/depanneur/arbre.{lang}.toml"):
        out += _strings(tomllib.loads((ROOT / rel).read_text(encoding="utf-8")), rel)
    for path in sorted((ROOT / "trxstation" / "cattrace" / "tables").glob("*.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        for section in ("commands", "codes", "levels", "funcs", "parms"):
            for key, spec in data.get(section, {}).items():
                if isinstance(spec, dict) and isinstance(spec.get(lang), str):
                    out.append((f"cattrace/{path.name}:{section}.{key}", spec[lang]))
    codes = json.loads((ROOT / "trxstation" / "errors" / "catalog.json").read_text(encoding="utf-8"))["codes"]
    for code, entry in codes.items():
        block = entry if lang == "fr" else entry.get(lang, {})
        for field in ("titre", "message", "causes", "preconisation"):
            if field in block:
                out += _strings(block[field], f"erreurs/{code}.{field}")
    return out


def forbidden_hits(langs: dict[str, dict] | None = None) -> list[str]:
    """« langue notion : 'variante' dans endroit » pour chaque variante interdite trouvée."""
    if langs is None:
        langs = load()[1]
    hits = []
    for lang, data in langs.items():
        rules = [(nid, re.compile(p, re.I)) for nid, t in data["termes"].items() for p in t.get("interdit", [])]
        if not rules:
            continue
        for where, text in corpus(lang):
            for nid, rx in rules:
                for m in rx.finditer(text):
                    hits.append(f"[{lang}] {nid} : « {m.group(0)} » dans {where}")
    return hits


# ------------------------------------------------------------------ page lisible

def _cell(t: dict) -> str:
    out = f"**{t['retenu']}**" if t.get("retenu") else "—"
    notice = [f"{n['terme']} ({n['source']} {n['page']})" for n in t.get("notice", [])]
    if notice:
        out += "<br>notice : " + " ; ".join(notice)
    if t.get("interdit"):
        out += "<br>jamais : " + ", ".join(f"`{p}`" for p in t["interdit"])
    return out.replace("|", "\\|")


def render(notions: dict, langs: dict[str, dict]) -> str:
    lines = ["<!-- Fabriqué par scripts/build_vocabulaire.py depuis docs/i18n/vocabulaire/*.toml : ne pas modifier "
             "à la main. -->", "", "# Vocabulaire radio de référence (cinq langues)", "",
             "Pour chaque notion : le terme **retenu** dans nos textes, ceux de la notice du poste (source et page), "
             "et les variantes **interdites** (le test `tests/test_vocabulaire.py` les cherche dans tous nos textes). "
             "Les notices des fabricants sont souvent traduites mot à mot : elles éclairent le choix, elles ne "
             "l'imposent pas ; la raison d'un écart est dans la note de la langue.", "", "Sources :", ""]
    for lang in LANGS:
        for sid, s in langs[lang].get("sources", {}).items():
            lines.append(f"- {lang} `{sid}` : {s.get('titre', '')}")
    lines += ["", "| Notion | " + " | ".join(NAMES[l] for l in LANGS) + " |",
              "|---" * (len(LANGS) + 1) + "|"]
    for nid, n in notions.items():
        cells = [_cell(langs[l]["termes"][nid]) for l in LANGS]
        lines.append(f"| `{nid}`<br>{n['en']}<br>*{n['sens']}* | " + " | ".join(cells) + " |")
    lines += ["", "## Notes", ""]
    for lang in LANGS:
        notes = [(nid, t["note"]) for nid, t in langs[lang]["termes"].items() if t.get("note")]
        if notes:
            lines += [f"### {NAMES[lang]}", ""] + [f"- `{nid}` : {note}" for nid, note in notes] + [""]
    return "\n".join(lines).rstrip() + "\n"


def build() -> dict[Path, str]:
    notions, langs = load()
    check(notions, langs)
    return {MARKDOWN: render(notions, langs)}


def main(argv: list[str]) -> int:
    if "--check" in argv:
        notions, langs = load()
        check(notions, langs)
        hits = forbidden_hits(langs)
        print("\n".join(hits) or "aucune variante interdite")
        return 1 if hits else 0
    for path, text in build().items():
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"écrit : {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
