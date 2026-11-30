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

OWN = ("AA:BB:CC:00:00:01", False)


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
    assert first == {"name": "minix", "mac": OWN[0], "ip": "192.168.1.19", "station": True, "wifi": False}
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

    class Done:
        stdout = "3: wlan0    inet 192.168.1.19/24 brd 192.168.1.255"
    if os.name != "nt":
        assert wol.own_interface("192.168.1.19", sys_net=net, run=lambda *a, **k: Done()) == ("AA:BB:CC:00:00:05", True)
    assert wol.parse_windows_adapter('{"MacAddress":"AA-BB-CC-00-00-06","NdisPhysicalMedium":14}') == (
        "AA:BB:CC:00:00:06", False)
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
