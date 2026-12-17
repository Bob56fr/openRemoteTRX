# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Pilotes USB des postes sous Windows (installation express, lot E4b, étape 566) : lecture, conseils, assistant."""
from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

from trxstation.express import cli, detect, drivers, fetch
from trxstation.i18n import FOLDER, LANGS

ICOM_PORT = {"id": "USB\\VID_0C26&PID_0036&MI_00\\6&1A2B&0&0000", "name": "IC-7300MK2 Serial Port A (COM8)",
             "cls": "Ports", "code": 0, "version": "1.8.0.17"}
ICOM_COMPOSITE = {"id": "USB\\VID_0C26&PID_0036\\13003336", "name": "Périphérique USB composite", "cls": "USB",
                  "code": 0, "version": "10.0.26100.1"}


def test_working_recent_drivers_give_no_advice():
    assert drivers.check([ICOM_PORT, ICOM_COMPOSITE]) == []


def test_missing_driver_error_and_old_icom_driver():
    missing = {"id": "USB\\VID_10C4&PID_EA70&MI_00\\7&2&0&0000", "name": "", "cls": "", "code": 28, "version": ""}
    broken = {**ICOM_PORT, "code": 10}
    old = {**ICOM_PORT, "version": "1.3.0.0"}
    found = drivers.check([missing, broken, old])
    assert [i.kind for i in found] == [drivers.MISSING, drivers.ERROR, drivers.OLD]
    assert found[0].vendor == "Silicon Labs CP210x" and found[0].device.startswith("USB\\VID_10C4&PID_EA70")
    assert found[0].url.startswith("https://www.silabs.com/") and found[1].code == 10
    assert found[2].version == "1.3.0.0" and found[2].url.startswith("https://www.icomjapan.com/")


def test_only_the_serial_port_of_an_icom_carries_the_minimum_version():
    # le pilote du périphérique composite ou de la carte son est celui de Windows (10.0…) : jamais jugé
    assert drivers.check([{**ICOM_COMPOSITE, "version": "1.0"}, {**ICOM_PORT, "cls": "MEDIA", "version": "1.0"}]) == []
    # CP210x : aucun minimum, seule l'absence ou l'erreur compte ; version illisible : rien
    assert drivers.check([{"id": "USB\\VID_10C4&PID_EA60\\0001", "cls": "Ports", "code": 0, "version": "6.0"},
                          {**ICOM_PORT, "version": ""}]) == []


def test_unknown_vendors_and_odd_entries_are_ignored():
    assert drivers.check([{"id": "USB\\VID_8087&PID_0026\\5", "code": 28}, {"id": "HID\\VID_0C26"}, {},
                          {**ICOM_PORT, "code": "x"}]) == []


def test_windows_devices_reads_one_object_a_list_or_nothing():
    def runner(stdout):
        return lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=stdout)
    assert drivers.windows_devices(runner(json.dumps(ICOM_PORT))) == [ICOM_PORT]
    assert drivers.windows_devices(runner(json.dumps([ICOM_PORT, 3]))) == [ICOM_PORT]
    assert drivers.windows_devices(runner("")) == [] and drivers.windows_devices(runner("pas du json")) == []

    def broken(*a, **k):
        raise OSError("powershell absent")
    assert drivers.windows_devices(broken) == []
    assert "VID_(0C26|10C4|0403)&" in drivers.PNP_SCRIPT and "Set-" not in drivers.PNP_SCRIPT   # lecture seule


def test_nothing_is_read_outside_windows():
    assert drivers.issues("linux", devices=[{**ICOM_PORT, "code": 28}]) == []
    assert [i.kind for i in drivers.issues("win32", devices=[{**ICOM_PORT, "code": 28}])] == [drivers.MISSING]


def test_every_driver_text_exists_in_the_four_languages_with_the_same_fields():
    for lang in LANGS:
        setup = json.loads((FOLDER / f"setup.{lang}.json").read_text(encoding="utf-8"))
        page = json.loads((FOLDER / f"express.{lang}.json").read_text(encoding="utf-8"))
        for kind in (drivers.MISSING, drivers.ERROR, drivers.OLD):
            assert "{device}" in setup[f"express.driver.{kind}"] and "{device}" in page[f"driver.{kind}"]
        assert "{code}" in setup["express.driver.error"] and "{version}" in page["driver.old"]
        assert "{url}" in setup["express.driver.url"] and page["driver.link"]


def test_the_wizard_gives_the_driver_advice_only_when_no_rig_answered(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "current", lambda *a, **k: fetch.Source(SimpleNamespace(seq=1, date="2026-12-17",
                                                                                    rigs=[]), "livree"))
    issue = drivers.Issue(drivers.MISSING, "Icom", "IC-7300MK2", "https://www.icomjapan.com/support/firmware_driver/", 28)
    said: list[str] = []
    asked = []
    code = cli.run(tmp_path / "station.toml", say=said.append, state_dir=tmp_path, ports=[], captures=[], playbacks=[],
                   running=lambda cfg: False, driver_check=lambda: asked.append(1) or [issue])
    text = "\n".join(said)
    assert code == cli.GUIDED and asked == [1] and "IC-7300MK2" in text and "icomjapan.com" in text
    # ports fournis par l'appelant (tests) et aucune vérification demandée : les vrais périphériques ne sont pas lus
    monkeypatch.setattr(drivers, "issues", lambda *a, **k: (_ for _ in ()).throw(AssertionError("lu")))
    said.clear()
    assert cli.run(tmp_path / "station.toml", say=said.append, state_dir=tmp_path, ports=[], captures=[],
                   playbacks=[], running=lambda cfg: False) == cli.GUIDED
    assert detect.NO_PORT in detect.DRIVER_REASONS and detect.KEYED not in detect.DRIVER_REASONS
