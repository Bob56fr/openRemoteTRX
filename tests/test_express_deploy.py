# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Installation express, lot E6a (étape 570 ; cahier § 8) : essais de déploiement SANS émission. Faux système
(commandes, fichiers), jamais l'installation réelle ; verdict, textes dans les 4 langues, page, console, rapport."""
from __future__ import annotations

import asyncio
import json
import socket
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from trxstation.errors import codes
from trxstation.express import deploy
from trxstation.i18n import FOLDER, LANGS, Translator


class FakeSys:
    def __init__(self, platform="linux", commands=None, files=None, tools=None, free=50 << 30, allowed=(),
                 sys_root="/sys-absent", existing=("/",)):
        self.platform, self.commands, self.files = platform, commands or {}, files or {}
        self.tools = tools if tools is not None else {"systemctl"}
        self.free, self.allowed, self.sys_root, self.existing = free, set(allowed), sys_root, set(existing)
        self.calls: list[str] = []

    def run(self, cmd, timeout=15):
        key = " ".join(cmd)
        self.calls.append(key)
        for pattern, reply in self.commands.items():
            if key.startswith(pattern):
                return reply
        return (1, "")

    def which(self, name):
        return f"/usr/bin/{name}" if name in self.tools else None

    def exists(self, path):
        return str(path).replace("\\", "/") in self.existing or str(path).replace("\\", "/") in self.files

    def read_text(self, path):
        key = str(path).replace("\\", "/")
        if key in self.files:
            return self.files[key]
        try:
            return Path(path).read_text(encoding="utf-8")
        except OSError:
            return None

    def find_tool(self, name, hamlib_dir=""):
        return "/usr/local/bin/rigctld" if "rigctld" in self.tools else None

    def free_bytes(self, path):
        return self.free

    def access(self, path):
        return path in self.allowed

    def now(self):
        return 0.0

    def wifi_interfaces(self):
        return []

    def local_addresses(self):
        return []


HEALTHY = {"ps -eo comm=": (0, "systemd\nbash\npython3\n"), "/usr/local/bin/rigctld --version": (0, "rigctld Hamlib 4.7.2")}


def ids(result) -> dict[str, str]:
    return {i.id: i.level for i in result.items}


def test_a_healthy_linux_station_is_ready_for_the_local_network():
    sysm = FakeSys(commands=dict(HEALTHY), tools={"systemctl", "rigctld"}, allowed={"/dev/ttyUSB0"})
    result = deploy.run(sysm, devices=["/dev/ttyUSB0"], data_dir="/")
    assert result.verdict == deploy.READY and result.items == []
    assert {"programs", "hamlib", "disk", "port_services", "serial_access", "memory", "pi_power"} <= set(result.ran)
    assert not any("T " in c or "set_" in c for c in sysm.calls)             # lecture seule, jamais le poste


def test_radio_programs_are_named_once_whatever_the_executable():
    names = ["wsjtx", "WSJT-X.exe", "jt9", "L4ONG.exe", "Log4OmCommunicator.exe", "explorer.exe", "flrig", "klogd"]
    assert deploy.radio_programs(names) == ["WSJT-X", "flrig", "Log4OM"]
    win = FakeSys(platform="win32", commands={"tasklist": (0, '"wsjtx.exe","123","Console","1","80 000 K"\n'
                                                              '"OmniRig.exe","9","Console","1","1 000 K"\n')})
    item = deploy.check_programs(win)[0]
    assert item.level == "warn" and item.fields["programs"] == "WSJT-X, OmniRig"


def test_port_rights_services_hamlib_disk_and_memory():
    sysm = FakeSys(commands={**HEALTHY, "systemctl is-active ModemManager": (0, "active"),
                             "systemctl is-active brltty": (0, "active"),
                             "/usr/local/bin/rigctld --version": (0, "rigctld Hamlib 4.5.5")},
                   tools={"systemctl", "rigctld"}, free=600 << 20,
                   files={"/proc/meminfo": "MemTotal:         948000 kB\n"})
    result = deploy.run(sysm, devices=["/dev/serial/by-id/usb-Icom_IC-7300-if00"], data_dir="/var/lib/trx-remote")
    found = ids(result)
    assert found["serial_access"] == "bad" and found["disk"] == "bad" and found["hamlib_old"] == "warn"
    assert found["memory"] == "warn" and result.verdict == deploy.BLOCKED
    assert [i.fields["service"] for i in result.items if i.id == "port_service"] == ["ModemManager", "brltty"]
    assert result.sorted()[0].level == "bad"
    # la règle de l'installation fait ignorer les ports à ModemManager : plus de constat
    sysm.files[deploy.MM_RULE] = ""
    assert [i.fields["service"] for i in deploy.check_port_services(sysm)] == ["brltty"]
    sysm.tools = {"systemctl"}
    assert ids(deploy.run(sysm, data_dir="/"))["hamlib_missing"] == "bad"


def test_raspberry_pi_under_voltage_now_blocks_and_earlier_warns():
    sysm = FakeSys(tools={"vcgencmd"}, commands={"vcgencmd get_throttled": (0, "throttled=0x50005")})
    assert ids(SimpleNamespace(items=deploy.check_pi_power(sysm))) == {"pi_undervoltage": "bad"}
    sysm.commands["vcgencmd get_throttled"] = (0, "throttled=0x50000")
    assert ids(SimpleNamespace(items=deploy.check_pi_power(sysm))) == {"pi_undervoltage_past": "warn"}
    sysm.commands["vcgencmd get_throttled"] = (0, "throttled=0x0")
    assert deploy.check_pi_power(sysm) == []


def test_usb_autosuspend_read_from_the_radio_box_in_sys(tmp_path):
    tty = tmp_path / "class" / "tty" / "ttyUSB0"
    (tty / "device").mkdir(parents=True)
    (tty / "power").mkdir()
    (tty / "idVendor").write_text("0c26\n", encoding="utf-8")
    (tty / "power" / "control").write_text("auto\n", encoding="utf-8")
    sysm = FakeSys(sys_root=str(tmp_path))
    assert deploy.check_usb_autosuspend(sysm, ["/dev/ttyUSB0"])[0].fields == {"ports": "ttyUSB0"}
    (tty / "power" / "control").write_text("on\n", encoding="utf-8")
    assert deploy.check_usb_autosuspend(sysm, ["/dev/ttyUSB0"]) == []


def test_firewall_windows_rule_of_the_installer_and_linux_ufw():
    win = FakeSys(platform="win32", commands={"powershell": (0, "absent\n3\n")})
    assert deploy.check_firewall(win, 8443)[0].fields == {"port": 8443}
    win.commands["powershell"] = (0, "present\n3\n")
    assert deploy.check_firewall(win, 8443) == []
    win.commands["powershell"] = (0, "absent\n0\n")                          # pare-feu coupé : rien à dire
    assert deploy.check_firewall(win, 8443) == []
    lin = FakeSys(tools={"ufw"}, commands={"ufw status": (0, "Status: active\n\nTo  Action  From\n22/tcp  ALLOW  Anywhere\n")})
    assert deploy.check_firewall(lin, 8443)[0].level == "warn"
    lin.commands["ufw status"] = (0, "Status: active\n8443/tcp                   ALLOW       Anywhere\n")
    assert deploy.check_firewall(lin, 8443) == []


def test_windows_drivers_and_host_findings_join_the_series():
    issue = SimpleNamespace(kind="missing", to_dict=lambda: {"kind": "missing", "vendor": "Icom", "device": "IC-7300",
                                                             "url": "https://www.icomjapan.com/", "code": 28,
                                                             "version": ""})
    win = FakeSys(platform="win32", commands={"tasklist": (0, "")})
    result = deploy.run(win, driver_issues=lambda: [issue], data_dir="C:\\")
    assert ids(result)["driver.missing"] == "bad" and "drivers" in result.ran
    lin = FakeSys(tools={"systemctl", "rigctld", "timedatectl"},
                  commands={**HEALTHY, "timedatectl show -p NTPSynchronized --value": (0, "no")})
    assert ids(deploy.run(lin, data_dir="/"))["host.clock_unsynced"] == "warn"


def test_a_failing_check_is_skipped_never_raised():
    class Broken(FakeSys):
        def free_bytes(self, path):
            raise RuntimeError("disque illisible")
    result = deploy.run(Broken(commands=dict(HEALTHY), tools={"systemctl", "rigctld"}), data_dir="/")
    assert "disk" not in result.ran and "programs" in result.ran


@pytest.mark.parametrize("lang", LANGS)
def test_every_finding_has_its_text_and_fix_in_every_language(lang):
    catalog = json.loads((FOLDER / f"express.{lang}.json").read_text(encoding="utf-8"))
    for item_id in ("radio_program", "port_service", "serial_access", "usb_autosuspend", "hamlib_missing",
                    "hamlib_old", "disk", "memory", "pi_undervoltage", "pi_undervoltage_past", "firewall"):
        assert f"deploy.{item_id}" in catalog and f"deploy.fix.{item_id}" in catalog
    assert catalog["deploy.help"] and "{url}" in catalog["deploy.help_all"]
    for verdict in (deploy.READY, deploy.WARNINGS, deploy.BLOCKED):
        assert "{count}" in catalog[f"deploy.verdict.{verdict}"]
    monitor = json.loads((FOLDER / f"monitor.{lang}.json").read_text(encoding="utf-8"))
    for code in deploy.HOST_CODES:
        assert f"host.{code}" in monitor


def test_texts_for_the_page_and_the_console_report():
    result = deploy.Result([deploy.Item("disk", "warn", {"free": "2.0"}),
                            deploy.Item("serial_access", "bad", {"ports": "/dev/ttyUSB0"}),
                            deploy.Item("host.usb_suspend", "warn")], ["disk", "serial_access", "host"])
    ex, mon = Translator("fr", "express"), Translator("fr", "monitor")
    page = deploy.to_dict(result, ex, mon)
    assert page["verdict"] == "blocked" and page["count"] == 3
    assert [i["id"] for i in page["items"]][0] == "serial_access" and "dialout" in page["items"][0]["fix"]
    assert page["items"][2]["text"] == mon("host.usb_suspend")
    text = deploy.format_text(result, ex, mon)
    assert text.splitlines()[0].startswith("Pas encore prête") and "  [!!] " in text and "  [ ! ] " in text
    assert deploy.to_dict(deploy.Result([], ["disk"]), Translator("de", "express"), mon)["verdict"] == "ready"


def test_every_finding_leads_to_a_conclusion_of_the_troubleshooter():
    import tomllib
    tree = tomllib.loads((Path(deploy.__file__).parents[2] / "docs" / "depanneur" / "arbre.fr.toml")
                         .read_text(encoding="utf-8"))
    nodes = tree["noeud"]
    possible = {"radio_program", "port_service", "serial_access", "usb_autosuspend", "hamlib_missing", "hamlib_old",
                "disk", "memory", "pi_undervoltage", "pi_undervoltage_past", "firewall", "driver.missing",
                "driver.error", "driver.old", *(f"host.{c}" for c in deploy.HOST_CODES)}
    assert possible == set(deploy.NODES)
    assert all(nodes[n]["type"] == "conclusion" for n in deploy.NODES.values())
    question = {a["vers"] for a in nodes[deploy.QUESTION]["reponses"]}
    assert set(deploy.NODES.values()) <= question                       # toutes listées dans « ex-quoi »
    assert any(a["vers"] == deploy.QUESTION for a in nodes[tree["depart"]]["reponses"])


def test_page_items_open_the_troubleshooter_on_their_conclusion():
    result = deploy.Result([deploy.Item("radio_program", "warn", {"programs": "WSJT-X"})], ["programs"])
    ex, mon = Translator("fr", "express"), Translator("fr", "monitor")
    item = deploy.to_dict(result, ex, mon, os_kind="win")["items"][0]
    assert item["help"].endswith("#s=os:win,acc:op&n=c-ex-programme")
    text = deploy.format_text(result, ex, mon, os_kind="pi")
    assert text.splitlines()[-1].endswith("#s=os:pi,acc:op&n=ex-quoi")
    assert "n=" not in deploy.help_url("Pas un nœud!", "win")                    # identifiant refusé : rien
    js = (Path(deploy.__file__).with_name("page") / "install.js").read_text(encoding="utf-8")
    assert 'item.help.startsWith("https://")' in js and 'rel = "noopener"' in js


def test_ort_code_of_the_series_exists():
    assert codes.ORT_9028 == "ORT-9028"


# --------------------------------------------------------------------------- page, console, rapport

def test_install_page_shows_the_verdict_in_the_browser_language(tmp_path):
    pytest.importorskip("cryptography")
    from aiohttp.test_utils import TestClient, TestServer
    from test_express_page import FakeRig, _outcome, _page, _session_headers, _until
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    page, _ = _page(tmp_path, FakeRig(), port=port)
    seen = []
    page.checker = lambda outcome: seen.append(outcome.found.port.device) or deploy.Result(
        [deploy.Item("radio_program", "warn", {"programs": "WSJT-X"})], ["programs"])

    async def scenario():
        async with TestClient(TestServer(page.app(), host="127.0.0.1", port=port)) as client:
            await _until(client, port, "moi", {"presence"})
            for _ in range(100):
                r = await client.get("/api/state?lang=en", headers=_session_headers(port, "moi"))
                state = await r.json()
                if "deploy" in state:
                    return state
                await asyncio.sleep(0.02)
            raise AssertionError(state)
    state = asyncio.run(scenario())
    assert seen == ["COM8"] and state["deploy"]["verdict"] == "warnings"
    assert state["deploy"]["items"][0]["text"] == "Radio program open: WSJT-X"
    js = (Path(deploy.__file__).with_name("page") / "install.js").read_text(encoding="utf-8")
    assert "/api/state?lang=" in js and "deployBlock" in js and "innerHTML" not in js


def test_console_prints_the_series_before_the_confirmation(tmp_path, monkeypatch):
    from test_express_page import FakeRig, PORT
    from trxstation.express import cli, fetch
    from trxstation import express
    monkeypatch.setattr(fetch, "current", lambda state_dir, download=True: SimpleNamespace(
        rig_list=express.shipped_list(), seq=1, date="2026-12-17", origin="livree"))
    monkeypatch.setenv("TRX_LANG", "fr")
    said, order = [], []
    code = cli.run(tmp_path / "station.toml", say=said.append, confirm=lambda p: order.append(len(said)) or False,
                   download=False, state_dir=tmp_path, ports=[PORT], captures=[], playbacks=[],
                   link=FakeRig().link, probe=lambda *a, **k: [], running=lambda cfg: False,
                   checker=lambda outcome: deploy.Result([], ["disk"]))
    text = "\n".join(said)
    assert code in (cli.DECLINED, cli.GUIDED) and "Prête pour le réseau local" in text


def test_report_contains_the_deployment_file(tmp_path, monkeypatch):
    from test_diagnostics import healthy
    from trxstation.report import make_report
    sysm, path = healthy(tmp_path)
    with zipfile.ZipFile(make_report(tmp_path, sysm=sysm, config_path=path)) as archive:
        text = archive.read("deploiement.txt").decode("utf-8")
        constats = json.loads(archive.read("constats.json"))           # dépanneur, lot D4 (étape 575)
    assert constats["format"] == 1 and "erreur" not in constats and constats["depanneur"].startswith("https://")
    assert text.splitlines()[0].startswith(("Prête", "Pas encore", "# essais"))
