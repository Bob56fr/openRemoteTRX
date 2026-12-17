# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Tuiles « Guides » et « Références » de la console web (étape 349) : documentations publiées sur GitHub Pages,
classées par pertinence, sans numéro de menu. Titres dans la langue de la console (`web.docs.*` des catalogues
console.<langue>.json) ; une documentation pas encore traduite mène à sa version française."""
from __future__ import annotations

from typing import Callable

SITE = "https://bob56fr.github.io/openRemoteTRX/"
ISSUES = "https://github.com/Bob56fr/openRemoteTRX/issues/new/choose"
# Langues publiées : mêmes listes que scripts/build_user_guide.py et scripts/build_console_doc.py (vérifié par les tests).
GUIDE_LANGS = ("fr", "en", "de", "es", "pt")   # guide traduit à l'étape 388 ; pt à l'étape 576
CONSOLE_LANGS = ("fr", "en", "de", "es", "pt")
DEPANNEUR_LANGS = ("fr", "en", "de", "es", "pt")   # dépanneur en portugais depuis l'étape 578
STATION_TOML_LANGS = ("fr", "en", "de", "es", "pt")   # notice de station.toml : es (étape 391), pt (étape 579)


def _in(langs: tuple[str, ...], lang: str) -> str:
    """Sous-dossier de la langue ("" pour le français, à la racine) ; langue pas encore publiée : l'anglais (étape
    576 : un opérateur en portugais lit mieux l'anglais que le français), le français s'il n'y en a pas."""
    if lang not in langs and lang != "fr":
        lang = "en" if "en" in langs else "fr"
    return f"{lang}/" if lang in langs and lang != "fr" else ""


def _guide_lang(lang: str) -> str:
    return lang if lang in GUIDE_LANGS else "en"


# (clé, pictogramme, couleur, [(clé du lien, adresse selon la langue)]) ; ordre = pertinence.
GROUPS: tuple[tuple[str, str, str, tuple[tuple[str, Callable[[str], str]], ...]], ...] = (
    ("guides", "📚", "#38bdf8", (
        ("console", lambda lg: f"{SITE}console/{_in(CONSOLE_LANGS, lg)}"),
        ("depanneur", lambda lg: f"{SITE}depanneur/{_in(DEPANNEUR_LANGS, lg)}"),   # dépanneur (étape 469), 4 langues (572), pt (578)
        ("quick", lambda lg: f"{SITE}guide/{_in(GUIDE_LANGS, lg)}#demarrage-rapide"),
        ("guide", lambda lg: f"{SITE}guide/{_in(GUIDE_LANGS, lg)}"),
        ("pdf", lambda lg: f"{SITE}guide/{_in(GUIDE_LANGS, lg)}guide-openRemoteTRX-{_guide_lang(lg)}.pdf"),
    )),
    ("refs", "🔎", "#a3a3a3", (
        ("errors", lambda lg: f"{SITE}erreurs/"),            # la page choisit seule la langue du navigateur
        ("rigs", lambda lg: f"{SITE}postes/"),
        ("toml", lambda lg: f"{SITE}station-toml/{_in(STATION_TOML_LANGS, lg)}"),
        ("autotest", lambda lg: f"{SITE}autotest/"),
        ("github", lambda lg: ISSUES),
    )),
)

KEYS = tuple(f"web.docs.{g}" for g, *_ in GROUPS) + tuple(f"web.docs.{k}" for *_, links in GROUPS for k, _ in links)


def doc_tiles(t: Callable[[str], str], lang: str) -> list[dict]:
    """[{id, title, icon, color, links: [{key, label, url}]}] pour la page."""
    return [{"id": group, "title": t(f"web.docs.{group}"), "icon": icon, "color": color,
             "links": [{"key": key, "label": t(f"web.docs.{key}"), "url": url(lang)} for key, url in links]}
            for group, icon, color, links in GROUPS]
