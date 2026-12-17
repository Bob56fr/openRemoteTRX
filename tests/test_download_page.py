# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Page publique « Télécharger pour Windows » (installation express, lot E4b, étape 567)."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_download_page as bdp  # noqa: E402

PUBLISHED = {"version": "0.429.0", "sha256": "ab" * 32, "date": "2026-12-17"}


def test_published_pages_are_up_to_date():
    for path, text in bdp.pages().items():
        assert path.read_bytes() == text.encode("utf-8"), f"{path} périmée : python scripts/build_download_page.py"


def test_four_languages_with_the_same_texts_and_fields():
    content = bdp.load_content()
    assert set(content) == set(bdp.LANGS)
    for key, text in content["fr"].items():
        for lang in bdp.LANGS:
            assert set(re.findall(r"\{\w+\}", content[lang][key])) == set(re.findall(r"\{\w+\}", text)), (lang, key)


def test_published_installer_has_its_link_fingerprint_and_warnings():
    content = bdp.load_content()
    for lang in bdp.LANGS:
        page = bdp.render(lang, content, PUBLISHED)
        t = content[lang]
        assert ("https://github.com/Bob56fr/openRemoteTRX/releases/download/v0.429.0/openRemoteTRX-Setup-0.429.0.exe"
                in page)
        assert ("AB" * 32) in page and "Get-FileHash" in page
        for key in ("ss_more", "ss_run", "sac_off", "sac_zip"):
            assert bdp.html.escape(t[key]) in page, (lang, key)
        assert bdp.html.escape(t["not_yet"]) not in page
    assert "17/12/2026" in bdp.render("fr", content, PUBLISHED) and "17.12.2026" in bdp.render("de", content, PUBLISHED)


def test_nothing_published_yet_points_to_the_zip_without_a_dead_link():
    content = bdp.load_content()
    empty = {"version": "", "sha256": "", "date": ""}
    page = bdp.render("en", content, empty)
    assert "releases/download" not in page and bdp.html.escape(content["en"]["not_yet"]) in page
    assert "/guide/en/#p-02" in page


def test_language_links_point_to_each_other():
    content = bdp.load_content()
    fr, de = bdp.render("fr", content, PUBLISHED), bdp.render("de", content, PUBLISHED)
    assert 'href="en/"' in fr and 'href="es/"' in fr
    assert 'href="../"' in de and 'href="../en/"' in de


def test_public_content_has_no_address_nor_machine_name():
    for path, text in bdp.pages().items():
        assert not re.search(r"\b(?:192\.168|10\.\d+\.\d+|172\.(?:1[6-9]|2\d|3[01]))\.\d+", text), path
        assert "minix" not in text.lower() and "tour radio" not in text.lower()


def test_publish_records_the_release_from_the_sha256_file(tmp_path, monkeypatch):
    published = tmp_path / "windows.toml"
    published.write_text(bdp.PUBLISHED.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(bdp, "PUBLISHED", published)
    sums = tmp_path / "x.sha256"
    sums.write_text(f"{'cd' * 32}  openRemoteTRX-Setup-0.430.0.exe\n", encoding="ascii")
    bdp.publish(sums, "2026-12-20")
    assert bdp.load_published(published) == {"version": "0.430.0", "sha256": "cd" * 32, "date": "2026-12-20"}
    with pytest.raises(SystemExit):
        bdp.publish(sums, "20/12/2026")
    sums.write_text("pas une empreinte\n", encoding="ascii")
    with pytest.raises(SystemExit):
        bdp.publish(sums, "2026-12-20")


def test_incomplete_published_entry_is_refused(tmp_path):
    path = tmp_path / "windows.toml"
    path.write_text('version = "0.429.0"\nsha256 = ""\ndate = ""\n', encoding="utf-8")
    with pytest.raises(SystemExit):
        bdp.load_published(path)
