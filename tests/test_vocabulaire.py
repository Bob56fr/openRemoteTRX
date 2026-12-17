# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Vocabulaire radio de référence (étape 581) : cinq langues complètes, page à jour, aucune variante interdite dans les
textes montrés à l'opérateur."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("build_vocabulaire", ROOT / "scripts" / "build_vocabulaire.py")
vocab = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vocab)


def test_every_language_describes_every_notion():
    notions, langs = vocab.load()
    assert set(langs) == {"fr", "en", "de", "es", "pt"} and len(notions) >= 80
    vocab.check(notions, langs)
    langs["de"]["termes"].pop("squelch")
    with pytest.raises(vocab.VocabError, match=r"de\.toml.*squelch"):
        vocab.check(notions, langs)


def test_no_forbidden_variant_in_the_texts():
    hits = vocab.forbidden_hits()
    assert not hits, ("variantes interdites (docs/i18n/vocabulaire-radio.md) :\n" + "\n".join(hits[:40]))


def test_a_forbidden_variant_is_found():
    notions, langs = vocab.load()
    fr = {"fr": langs["fr"]}
    fr["fr"]["termes"]["squelch"]["interdit"] = [r"\bsquelch\b"]          # le terme retenu, pour être sûr d'en trouver
    assert any("squelch" in h for h in vocab.forbidden_hits(fr))


def test_corpus_covers_every_kind_of_text():
    where = {w.split("/")[0].split(".")[0].split(":")[0] for w, _ in vocab.corpus("pt")}
    for expected in ("page", "app", "User-Guide", "docs", "cattrace", "erreurs"):
        assert expected in where, expected


def test_markdown_is_up_to_date():
    for path, text in vocab.build().items():
        assert path.read_text(encoding="utf-8") == text, "lancer python scripts/build_vocabulaire.py"
