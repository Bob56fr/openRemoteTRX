# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Blocs WordPress (`docs/wordpress/*.html`) : WordPress change « & » en « &#038; » dans le script d'un bloc collé et
le casse (vu sur le dépanneur, étape 475) : aucun bloc ne doit en contenir dans un script (étape 650)."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BLOCKS = sorted((ROOT / "docs" / "wordpress").glob("*.html"))
SCRIPT = re.compile(r"<script\b[^>]*>(.*?)</script>", re.S | re.I)


def test_there_are_blocks_and_every_iframe_block_has_its_script() -> None:
    iframes = [p for p in BLOCKS if p.name.endswith("-iframe.html")]
    assert len(iframes) >= 7
    for path in iframes:
        assert SCRIPT.search(path.read_text(encoding="utf-8")), path.name


def test_no_ampersand_in_any_block_script() -> None:
    for path in BLOCKS:
        for script in SCRIPT.findall(path.read_text(encoding="utf-8")):
            assert "&" not in script, f"{path.name} : « & » dans le script (WordPress le change en &#038;)"


def test_height_messages_are_only_taken_from_the_project_pages() -> None:
    for path in BLOCKS:
        for script in SCRIPT.findall(path.read_text(encoding="utf-8")):
            if "trx-doc-height" not in script:
                continue
            assert 'event.origin !== "https://bob56fr.github.io"' in script, path.name
            assert "event.source !== frame.contentWindow" in script, path.name
            assert re.search(r"if \(height <= \d+\) frame\.style\.height", script), path.name


def test_error_block_still_opens_a_code_from_the_address() -> None:
    script = SCRIPT.search((ROOT / "docs" / "wordpress" / "erreurs-iframe.html").read_text(encoding="utf-8")).group(1)
    assert 'URLSearchParams(window.location.search).get("code")' in script
    assert r"/^[A-Za-z]{3}-\d{4}$/.test(code)" in script
