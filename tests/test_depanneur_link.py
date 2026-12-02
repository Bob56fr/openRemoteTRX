# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Lien du dépanneur rempli par la station (trxstation/depanneur_link.py, étape 474) : paramètres après « # », jamais
d'adresse, de nom de machine ni de texte de journal ; derniers codes ORT tirés des journaux JSON."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from trxstation import depanneur_link as dl

ROOT = Path(__file__).resolve().parents[1]


def _event(ts: float, code: str, gravite: str, message: str = "") -> str:
    when = datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return json.dumps({"ts": when, "processus": "passerelle", "niveau": "WARNING", "source": "x",
                       "message": message, "code": code, "gravite": gravite})


def test_rig_brand_follows_the_hamlib_family() -> None:
    assert dl.rig_brand(3094) == "icom" and dl.rig_brand(1042) == "yaesu" and dl.rig_brand(2031) == "kenwood"
    assert dl.rig_brand(29001) == "other" and dl.rig_brand(1) is None and dl.rig_brand(None) is None


def test_os_and_wifi_are_read_from_the_system(tmp_path: Path) -> None:
    model = tmp_path / "model"
    model.write_bytes(b"Raspberry Pi 4 Model B Rev 1.4\x00")
    assert dl.os_kind("linux", model) == "pi" and dl.os_kind("linux", tmp_path / "absent") == "deb"
    assert dl.os_kind("win32") == "win" and dl.os_kind("darwin") is None
    route = tmp_path / "route"
    route.write_text("Iface\tDestination\tGateway\nwlan0\t00000000\t0101A8C0\nwlan0\t0001A8C0\t00000000\n")
    (tmp_path / "net" / "wlan0" / "wireless").mkdir(parents=True)
    assert dl.route_is_wifi(route, tmp_path / "net") is True
    route.write_text("Iface\tDestination\tGateway\neth0\t00000000\t0101A8C0\n")
    assert dl.route_is_wifi(route, tmp_path / "net") is False
    assert dl.route_is_wifi(tmp_path / "absent", tmp_path / "net") is None


def test_recent_codes_keep_serious_recent_unique_codes_newest_first(tmp_path: Path) -> None:
    now = time.time()
    (tmp_path / "journal-passerelle.jsonl").write_text("\n".join([
        _event(now - 30 * 3600, "ORT-2001", "critique"),          # trop ancien
        _event(now - 3600, "ORT-2015", "avertissement", "port /dev/serial/by-id/usb-Icom_13003336"),
        _event(now - 600, "ORT-4019", "info"),                     # simple information
        _event(now - 300, "ORT-2015", "avertissement"),            # doublon
        "pas du json",
        json.dumps({"ts": "x", "code": "ORT-3012", "gravite": "erreur"}),
    ]) + "\n", encoding="utf-8")
    (tmp_path / "journal-superviseur.jsonl").write_text(_event(now - 60, "ORT-8008", "critique") + "\n", encoding="utf-8")
    assert dl.recent_codes(tmp_path, now) == ["8008", "2015"]
    assert dl.recent_codes(tmp_path / "absent", now) == []
    many = "\n".join(_event(now - i, f"ORT-{2100 + i}", "erreur") for i in range(1, 15))
    (tmp_path / "journal-passerelle.jsonl").write_text(many + "\n", encoding="utf-8")
    assert len(dl.recent_codes(tmp_path, now)) == 10


def test_the_link_carries_only_known_values_after_the_hash() -> None:
    url = dl.link(version="0.354.0", os="deb", wifi=True, rig="icom", findings=["dhcp", "wifi_powersave", "Bad Id"],
                  codes=["2015", "ORT-9999", "12"], safe_mode=True)
    base, frag = url.split("#", 1)
    assert base == dl.URL and "?" not in url
    assert frag == "v=0.354.0&s=os:deb,net:wifi,rig:icom,acc:op&c=dhcp.wifi_powersave&ort=2015&n=c-secu"
    assert dl.fragment(findings=[]) == "s=acc:op&c=-"                      # relevé fait, aucun constat
    assert dl.fragment() == "s=acc:op"                                      # relevé pas encore prêt : rien de déduit
    assert not re.search(r"\d{1,3}(\.\d{1,3}){3}|@", url)


def test_the_wordpress_block_and_the_page_accept_the_link() -> None:
    frag = dl.fragment(version="0.354.0", os="win", wifi=False, rig="yaesu", findings=["public_network"], codes=["2015"])
    block = (ROOT / "docs" / "wordpress" / "depanneur-iframe.html").read_text(encoding="utf-8")
    allowed = re.search(r"/\^\[([^\]]+)\]\{1,(\d+)\}\$/\.test\(h\)", block)
    assert allowed and len(frag) <= int(allowed.group(2))
    assert re.fullmatch("[" + allowed.group(1) + "]+", frag)
    script = block.split("<script>", 1)[1].split("</script>", 1)[0]
    assert "&" not in script                # WordPress change « & » en « &#038; » et casse le script (2026-12-02)
    page = (ROOT / "docs" / "site" / "depanneur" / "index.html").read_text(encoding="utf-8")
    assert 'q.c == null' in page and 'q.ort' in page and 'renderInfos' in page
    assert dl.URL == "https://rf-diy.com/assistance-depannage-pour-openremotetrxwan/"
