# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Liste Wake-on-LAN envoyée aux opérateurs (étape 428) : station ajoutée d'office, liste renvoyée quand le menu 8.6
la change, réveil par la station vers une MAC de la liste seulement, rien pour un visiteur."""
from __future__ import annotations

import asyncio
import json
import os

from trxstation import wol
from trxstation.gateway.api.access import LISTENER
from trxstation.gateway.wol_list import WolList

from test_api import Client, run, station, until

OWN = ("AA:BB:CC:00:00:01", False, True)


def write_list(path, *devices):
    path.write_bytes(wol.render([wol.Device(*d) for d in devices]))


def bump(path):
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))


def test_the_station_is_put_first_and_marked(tmp_path):
    path = tmp_path / "wol.json"
    write_list(path, ("NAS", "AA:BB:CC:00:00:02", "192.168.1.20"))
    wl = WolList(path, name="minix")
    assert [d["name"] for d in wl.devices()] == ["NAS"]
    wl.set_own(OWN, "192.168.1.19")
    first = wl.devices()[0]
    assert first == {"name": "minix", "mac": OWN[0], "ip": "192.168.1.19", "station": True, "ping": True,
                     "wifi": False, "wol_armed": True}
    write_list(path, ("NAS", "AA:BB:CC:00:00:02", ""), ("Ma station", OWN[0], ""))   # déjà déclarée au menu 8.6
    bump(path)
    wl.poll()
    assert [(d["name"], d["station"]) for d in wl.devices()] == [("Ma station", True), ("NAS", False)]
    assert wl.devices()[0]["ip"] == "192.168.1.19"


def test_a_changed_list_is_pushed_once(tmp_path):
    path = tmp_path / "wol.json"
    wl = WolList(path, name="minix")
    seen = []
    wl.add_listener(seen.append)
    assert wl.poll() is False and seen == []                      # pas de fichier : rien à envoyer
    write_list(path, ("PC", "AA:BB:CC:00:00:03", ""))
    assert wl.poll() is True and seen[-1][0]["name"] == "PC"
    bump(path)
    assert wl.poll() is False and len(seen) == 1                  # même contenu : pas de nouvel envoi
    path.write_text("illisible", encoding="utf-8")
    assert wl.poll() is True and seen[-1] == []


def test_wake_only_targets_a_device_of_the_list(tmp_path, monkeypatch):
    path = tmp_path / "wol.json"
    write_list(path, ("PC", "AA:BB:CC:00:00:03", "192.168.1.30"))
    sent = []
    monkeypatch.setattr(wol, "send_magic", lambda mac, targets: sent.append((mac, targets)) or len(targets))
    monkeypatch.setattr(wol, "local_address", lambda: "192.168.1.19")
    wl = WolList(path, name="minix")
    assert wl.wake("AA:BB:CC:00:00:99") is None and sent == []
    assert wl.wake("aa-bb-cc-00-00-03") == ("PC", 2)
    assert sent == [("AA:BB:CC:00:00:03", ["255.255.255.255", "192.168.1.255"])]


def test_own_interface_is_read_from_linux_and_windows_outputs(tmp_path):
    assert wol.interface_of("1: lo    inet 127.0.0.1/8 scope host lo\n"
                            "2: enp1s0    inet 192.168.1.19/24 brd 192.168.1.255 scope global enp1s0", "192.168.1.19") == "enp1s0"
    assert wol.interface_of("2: enp1s0    inet 192.168.1.19/24", "192.168.1.20") is None
    net = tmp_path / "net"
    (net / "wlan0").mkdir(parents=True)
    (net / "wlan0" / "address").write_text("aa:bb:cc:00:00:05\n", encoding="ascii")
    (net / "wlan0" / "wireless").mkdir()
    (net / "wlan0" / "device" / "power").mkdir(parents=True)
    (net / "wlan0" / "device" / "power" / "wakeup").write_text("enabled\n", encoding="ascii")

    class Done:
        stdout = "3: wlan0    inet 192.168.1.19/24 brd 192.168.1.255"
    if os.name != "nt":
        import shutil
        if shutil.which("ethtool") is None:
            assert wol.own_interface("192.168.1.19", sys_net=net, run=lambda *a, **k: Done()) == (
                "AA:BB:CC:00:00:05", True, True)
    assert wol.parse_windows_adapter('{"MacAddress":"AA-BB-CC-00-00-06","NdisPhysicalMedium":14,"Wake":"Enabled"}') == (
        "AA:BB:CC:00:00:06", False, True)
    assert wol.parse_windows_adapter('{"MacAddress":"AA-BB-CC-00-00-06","NdisPhysicalMedium":9,"Wake":""}') == (
        "AA:BB:CC:00:00:06", True, None)
    assert wol.parse_ethtool_wake("\tSupports Wake-on: pumbg\n\tWake-on: g\n") is True
    assert wol.parse_ethtool_wake("\tSupports Wake-on: pumbg\n\tWake-on: d\n") is False
    assert wol.parse_ethtool_wake("rien") is None
    assert wol.parse_windows_adapter("") is None
    assert wol.own_interface("8.8.8.8") is None                     # jamais une adresse publique


def test_operators_get_the_list_and_its_changes_listeners_never(tmp_path, monkeypatch):
    path = tmp_path / "wol.json"
    write_list(path, ("PC", "AA:BB:CC:00:00:03", "192.168.1.30"))
    monkeypatch.setattr(wol, "send_magic", lambda mac, targets: 1)
    monkeypatch.setattr(wol, "local_address", lambda: "192.168.1.19")

    async def scenario(fake):
        async with station(fake) as st:
            wl = WolList(path, name="minix")
            phone = Client(st, "phone")
            phone.session.wol = wl
            visitor = Client(st, "visitor", role=LISTENER)
            visitor.session.wol = wl
            st.clients += [phone, visitor]
            await phone.session.start()
            await visitor.session.start()
            hello = phone.of_type("hello")[0]
            assert "wol" in hello["features"] and hello["wol"]["devices"][0]["name"] == "PC"
            vh = visitor.of_type("hello")[0]
            assert vh["wol"] is None and "wol" not in vh["features"]
            write_list(path, ("PC", "AA:BB:CC:00:00:03", ""), ("NAS", "AA:BB:CC:00:00:04", ""))
            bump(path)
            wl.poll()
            await until(lambda: phone.of_type("wol_devices"))
            assert [d["name"] for d in phone.of_type("wol_devices")[-1]["devices"]] == ["PC", "NAS"]
            assert visitor.of_type("wol_devices") == []
            await phone.say(cmd="wol_wake", id=1, mac="AA:BB:CC:00:00:04")
            assert phone.result(1) == {"type": "result", "id": 1, "ok": True, "name": "NAS", "sent": 1}
            await phone.say(cmd="wol_wake", id=2, mac="AA:BB:CC:00:00:09")
            assert phone.result(2)["reason"] == "wol_unknown"
            await visitor.session.on_message(json.dumps({"cmd": "wol_wake", "id": 3, "mac": "AA:BB:CC:00:00:04"}))
            assert not any(m.get("id") == 3 and m.get("ok") for m in visitor.messages)
            await phone.session.close()
            write_list(path, ("PC", "AA:BB:CC:00:00:03", ""))
            bump(path)
            n = len(phone.of_type("wol_devices"))
            wl.poll()
            await asyncio.sleep(0.05)
            assert len(phone.of_type("wol_devices")) == n                # connexion fermée : plus rien envoyé
    run(scenario)


def test_probe_states_and_shutdown_readiness(tmp_path, monkeypatch):
    path = tmp_path / "wol.json"
    write_list(path, ("PC", "AA:BB:CC:00:00:03", "192.168.1.30", True), ("Win", "AA:BB:CC:00:00:04", "192.168.1.31", False),
               ("NAS", "AA:BB:CC:00:00:05", "192.168.1.32", True), ("X", "AA:BB:CC:00:00:06", ""))
    calls = []

    async def probe_many(addresses):
        calls.append(addresses)
        return {"192.168.1.30": True, "192.168.1.31": False, "192.168.1.32": False}
    monkeypatch.setattr(wol, "probe_many", probe_many)
    wl = WolList(path, name="minix")
    assert wl.ready_for_shutdown() == "host_wol_unknown"
    wl.set_own(("AA:BB:CC:00:00:01", True, True), "192.168.1.19")
    assert wl.ready_for_shutdown() == "host_wol_wifi"
    wl.set_own(("AA:BB:CC:00:00:01", False, None), "192.168.1.19")
    assert wl.ready_for_shutdown() == "host_wol_unarmed"
    wl.set_own(("AA:BB:CC:00:00:01", False, True), "192.168.1.19")
    assert wl.ready_for_shutdown() == ""

    async def scenario():
        first = await wl.probe(now=100.0)
        again = await wl.probe(now=101.0)                      # gardé 3 s : une seule sonde
        return first, again
    first, again = asyncio.run(scenario())
    assert first == {"AA:BB:CC:00:00:03": "on", "AA:BB:CC:00:00:04": "unknown", "AA:BB:CC:00:00:05": "off",
                     "AA:BB:CC:00:00:06": "unknown", "AA:BB:CC:00:00:01": "on"}
    assert again == first and len(calls) == 1


class FakeSnap:
    def __init__(self, state="RX", local_tx=False):
        self.state, self.local_tx = state, local_tx


class FakeCtrl:
    def __init__(self):
        self.snap = FakeSnap()

    def snapshot(self):
        return self.snap


class FakeLinkState:
    def __init__(self, power="on", connected=True, ptt=False):
        self.power, self.connected, self.ptt = power, connected, ptt


class FakeLink:
    def __init__(self, **kw):
        self.state = FakeLinkState(**kw)


class FakePower:
    available = True

    def __init__(self, link):
        self.link, self.calls = link, []

    async def power_off(self, by, how="stop_hold"):
        self.calls.append((by, how))
        self.link.state.power = "off"
        return {}


def shutdown_station(tmp_path, *, power="on", admin=True, armed=True, with_power=False, present=True):
    from types import SimpleNamespace
    from trxstation.gateway.host_shutdown import HostShutdown
    cfg = SimpleNamespace(supervisor=SimpleNamespace(state_dir=str(tmp_path)), rig=SimpleNamespace(port="/dev/ttyUSB0"),
                          clients=[SimpleNamespace(id="PC", admin=admin)])
    wl = WolList(tmp_path / "wol.json", name="minix")
    wl.set_own(("AA:BB:CC:00:00:01", False, armed), "192.168.1.19")
    link = FakeLink(power=power)
    pw = FakePower(link) if with_power else None
    return HostShutdown(cfg, link, FakeCtrl(), wl, pw, wall=lambda: 1000.0, present=lambda port: present), link, pw


def test_host_shutdown_checks_everything_before_leaving_the_request(tmp_path):
    from trxstation.gateway.host_shutdown import REQUEST_FILE
    from trxstation.gateway.safety import Refused

    def refused(hs, by="PC"):
        try:
            asyncio.run(hs.request(by))
        except Refused as exc:
            return exc.reason
        return None
    hs, _, _ = shutdown_station(tmp_path, admin=False)
    assert refused(hs) == "host_not_admin"
    hs, _, _ = shutdown_station(tmp_path, armed=None)
    assert refused(hs) == "host_wol_unarmed"
    hs, _, _ = shutdown_station(tmp_path)
    hs.ctrl.snap = FakeSnap("TX")
    assert refused(hs) == "tx_active"
    hs, _, _ = shutdown_station(tmp_path)                       # TRX allumé, pas d'extinction à distance
    assert refused(hs) == "host_rig_on"
    assert not (tmp_path / REQUEST_FILE).exists()
    hs, _, pw = shutdown_station(tmp_path, with_power=True)      # éteint d'abord par la station
    assert asyncio.run(hs.request("PC")) == {"rig": "switched_off"} and pw.calls == [("PC", "host_shutdown")]
    data = json.loads((tmp_path / REQUEST_FILE).read_text(encoding="utf-8"))
    assert data == {"at": 1000.0, "by": "PC", "rig": "switched_off"}
    hs, _, _ = shutdown_station(tmp_path, present=False)        # TRX débranché de l'USB
    assert asyncio.run(hs.request("PC")) == {"rig": "absent"}


def test_the_supervisor_launches_the_shutdown_once_for_a_fresh_request(tmp_path):
    from types import SimpleNamespace
    from trxstation.gateway import host_shutdown
    from trxstation.supervisor import hostreq
    assert hostreq.REQUEST_FILE == host_shutdown.REQUEST_FILE
    cfg = SimpleNamespace(supervisor=SimpleNamespace(state_dir=str(tmp_path)))
    launched = []
    req = hostreq.HostRequests(cfg, tmp_path / "station.toml", launch=lambda cmd: launched.append(cmd) or True,
                               wall=lambda: 1000.0)
    assert req.check() is False
    path = tmp_path / hostreq.REQUEST_FILE
    path.write_text(json.dumps({"at": 900.0, "by": "PC", "rig": "off"}), encoding="utf-8")
    assert req.check() is False and not path.exists() and launched == []        # trop ancienne
    path.write_text(json.dumps({"at": 995.0, "by": "PC", "rig": "absent"}), encoding="utf-8")
    assert req.check() is True and not path.exists()
    cmd = launched[0]
    assert "trxstation.host_power" in cmd and "--depuis-application" in cmd and "poweroff" in cmd
    path.write_text(json.dumps({"at": 999.0, "by": "PC", "rig": "off"}), encoding="utf-8")
    assert req.check() is False and len(launched) == 1                           # une seule fois


def test_shutdown_from_the_app_sends_its_own_alert(monkeypatch):
    from types import SimpleNamespace
    import trxstation.host_power as module
    import trxstation.supervisor.notify as notify
    from trxstation.errors import codes
    calls = []

    class Sender:
        def __init__(self, *a, **k):
            pass

        def alert(self, code, **fields):
            calls.append(code)
    monkeypatch.setattr(notify, "Notifier", Sender)
    cfg = SimpleNamespace(supervisor=SimpleNamespace(notify_url="https://ntfy.example/x", notify_lang="fr"))
    module.send_alert(cfg, "app_poweroff", {})
    module.send_alert(cfg, "poweroff", {})
    assert calls == [codes.ORT_8034, codes.ORT_8032]
