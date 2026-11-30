# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Réveil d'équipements par Wake-on-LAN, menu 8.6 de la console (étape 426) : adresses, paquet magique, table ARP,
liste, et parcours du menu (présence à l'entrée, ajout par recherche ou à la main avec l'essai du ping, réveil et
attente de la réponse, suppression), réseau simulé."""
from __future__ import annotations

import shutil

import pytest

from trxstation import wol
from test_console import console


def test_mac_ip_and_name_are_checked():
    assert wol.parse_mac("aa-bb-cc-dd-ee-0f") == "AA:BB:CC:DD:EE:0F"
    assert wol.parse_mac(" a0bbccddee0f ") == "A0:BB:CC:DD:EE:0F"
    for bad in ("", "00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF", "01:00:5E:00:00:01", "AA:BB:CC:DD:EE", "zz:bb:cc:dd:ee:ff", 3):
        assert wol.parse_mac(bad) is None
    assert wol.parse_ip("192.168.1.20") == "192.168.1.20" and wol.parse_ip("10.0.0.5") == "10.0.0.5"
    for bad in ("8.8.8.8", "127.0.0.1", "169.254.1.1", "192.168.1", "", None):
        assert wol.parse_ip(bad) is None
    assert wol.clean_name("  PC   du shack ") == "PC du shack"
    assert wol.clean_name("") is None and wol.clean_name("x" * 33) is None


def test_magic_packet_and_broadcast_addresses():
    packet = wol.magic_packet("AA:BB:CC:DD:EE:0F")
    assert len(packet) == 102 and packet[:6] == b"\xff" * 6 and packet[6:12] == bytes.fromhex("AABBCCDDEE0F")
    assert packet[6:] == bytes.fromhex("AABBCCDDEE0F") * 16
    assert wol.broadcasts("192.168.1.19", "192.168.1.30", "") == ["255.255.255.255", "192.168.1.255"]
    assert wol.broadcasts("10.1.2.3") == ["255.255.255.255", "10.1.2.255"]


def test_arp_tables_of_linux_and_windows():
    linux = ("IP address       HW type     Flags       HW address            Mask     Device\n"
             "192.168.1.1      0x1         0x2         aa:bb:cc:00:00:01     *        eth0\n"
             "192.168.1.30     0x1         0x0         00:00:00:00:00:00     *        eth0\n"
             "192.168.1.40     0x1         0x2         aa:bb:cc:00:00:40     *        eth0\n")
    assert wol.parse_arp(linux) == {"AA:BB:CC:00:00:01": "192.168.1.1", "AA:BB:CC:00:00:40": "192.168.1.40"}
    windows = ("\nInterface : 192.168.1.20 --- 0x5\n  Adresse Internet      Adresse physique      Type\n"
               "  192.168.1.1           aa-bb-cc-00-00-01     dynamique\n"
               "  192.168.1.255         ff-ff-ff-ff-ff-ff     statique\n"
               "  224.0.0.22            01-00-5e-00-00-16     statique\n")
    assert wol.parse_arp(windows) == {"AA:BB:CC:00:00:01": "192.168.1.1"}


def test_list_file_round_trip_ignores_bad_entries(tmp_path):
    path = tmp_path / "wol.json"
    devices = [wol.Device("NAS", "AA:BB:CC:00:00:10", "192.168.1.10", True), wol.Device("PC", "AA:BB:CC:00:00:11")]
    path.write_bytes(wol.render(devices))
    assert wol.load(path) == devices
    path.write_text('{"devices": [{"name": "x", "mac": "nul"}, {"name": "ok", "mac": "aabbcc000012", "ip": "8.8.8.8", '
                    '"ping": "oui"}, 5]}', encoding="utf-8")
    assert wol.load(path) == [wol.Device("ok", "AA:BB:CC:00:00:12", "", None)]
    assert wol.load(tmp_path / "absent.json") == []


class Net:
    """Réseau simulé : adresses qui répondent, table ARP, résultat de la recherche, paquets envoyés."""
    def __init__(self, monkeypatch, con, *, up=(), arp=None, found=()):
        self.up, self.arp, self.found, self.sent = set(up), dict(arp or {}), list(found), []
        monkeypatch.setattr(con, "_wol_probe", lambda addrs: {a: a in self.up for a in addrs})
        monkeypatch.setattr(con, "_install_file", lambda src, dst, **_: shutil.copyfile(src, dst) and 0)
        monkeypatch.setattr(wol, "arp_table", lambda: dict(self.arp))
        monkeypatch.setattr(wol, "local_address", lambda: "192.168.1.19")
        monkeypatch.setattr(wol, "scan", lambda station: ("192.168.1.0/24", list(self.found)))
        monkeypatch.setattr(wol, "send_magic", lambda mac, targets: self.sent.append((mac, targets)) or len(targets))


def test_menu_8_6_add_by_search_tests_the_ping_and_shows_presence(tmp_path, monkeypatch):
    import trxstation.console as module
    assert module.menu_number("wake_on_lan") == "8.6" and module.menu_level("wake_on_lan") == "normal"
    con, _, out = console(tmp_path, answers=["2", "1", "2", "", ""])
    net = Net(monkeypatch, con, up={"192.168.1.30"}, found=[wol.Found("192.168.1.30", "AA:BB:CC:00:00:30", "nas.home"),
                                                            wol.Found("192.168.1.31", "AA:BB:CC:00:00:31", "")])
    net.found.insert(0, wol.Found("192.168.1.29", "AA:BB:CC:00:00:29", "tv"))
    con.wake_on_lan()
    text = "\n".join(out)
    assert "nas.home ajouté" in text and "répond au ping" in text and "doit être activé" in text
    assert wol.load(tmp_path / "wol.json") == [wol.Device("nas.home", "AA:BB:CC:00:00:30", "192.168.1.30", True)]
    assert "nas.home (AA:BB:CC:00:00:30, 192.168.1.30) : 🟢 présent" in text      # à la seconde entrée de la liste


def test_device_that_never_answers_ping_stays_unknown_never_off(tmp_path, monkeypatch):
    con, _, out = console(tmp_path, answers=["2", "1", "1", "PC shack", ""])
    Net(monkeypatch, con, up=set(), found=[wol.Found("192.168.1.40", "AA:BB:CC:00:00:40", "")])
    con.wake_on_lan()
    text = "\n".join(out)
    assert "ne répond pas au ping" in text and "PC shack (AA:BB:CC:00:00:40, 192.168.1.40) : ➖ état inconnu" in text
    assert wol.load(tmp_path / "wol.json")[0].ping is False


def test_add_by_hand_checks_mac_ip_and_name(tmp_path, monkeypatch):
    (tmp_path / "wol.json").write_bytes(wol.render([wol.Device("NAS", "AA:BB:CC:00:00:10", "192.168.1.10", True)]))
    con, _, out = console(tmp_path, answers=["2", "2", "nas", "2", "2", "Imprimante", "pas une mac",
                                             "2", "2", "Box", "aa:bb:cc:00:00:10",
                                             "2", "2", "PC", "aa-bb-cc-00-00-50", "8.8.8.8",
                                             "2", "2", "PC", "aa-bb-cc-00-00-50", "192.168.1.50", "o", ""])
    Net(monkeypatch, con, up={"192.168.1.10", "192.168.1.50"})
    con.wake_on_lan()
    text = "\n".join(out)
    assert "« nas » est déjà pris" in text and "Adresse MAC refusée" in text and "déjà dans la liste" in text
    assert "Adresse refusée" in text and "PC ajouté" in text
    assert wol.load(tmp_path / "wol.json")[1] == wol.Device("PC", "AA:BB:CC:00:00:50", "192.168.1.50", True)


def test_entry_finds_a_moved_address_through_the_arp_table(tmp_path, monkeypatch):
    (tmp_path / "wol.json").write_bytes(wol.render([wol.Device("NAS", "AA:BB:CC:00:00:10", "192.168.1.10", True),
                                                    wol.Device("Vieux PC", "AA:BB:CC:00:00:11", "192.168.1.11", True)]))
    con, _, out = console(tmp_path, answers=[""])
    Net(monkeypatch, con, up={"192.168.1.60"}, arp={"AA:BB:CC:00:00:10": "192.168.1.60"})
    con.wake_on_lan()
    text = "\n".join(out)
    assert "192.168.1.10 -> 192.168.1.60" in text and "NAS (AA:BB:CC:00:00:10, 192.168.1.60) : 🟢 présent" in text
    assert "Vieux PC (AA:BB:CC:00:00:11, 192.168.1.11) : ⚪ éteint ou absent" in text
    assert wol.load(tmp_path / "wol.json")[0].ip == "192.168.1.60"


def test_wake_sends_the_packet_then_waits_for_the_answer(tmp_path, monkeypatch):
    import trxstation.console as module
    (tmp_path / "wol.json").write_bytes(wol.render([wol.Device("NAS", "AA:BB:CC:00:00:10", "192.168.1.10", None)]))
    con, _, out = console(tmp_path, answers=["1", "1", ""])
    net = Net(monkeypatch, con)
    clock = {"t": 0.0}

    def sleep(s):
        clock["t"] += s
        if clock["t"] >= 6:
            net.up.add("192.168.1.10")
    monkeypatch.setattr(module.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(module.time, "sleep", sleep)
    con.wake_on_lan()
    text = "\n".join(out)
    assert net.sent == [("AA:BB:CC:00:00:10", ["255.255.255.255", "192.168.1.255"])]
    assert "Paquet de réveil envoyé à NAS" in text and "NAS est réveillé (répond après 6 s)" in text
    assert wol.load(tmp_path / "wol.json")[0].ping is True                  # vérifié par ce réveil


def test_wake_without_answer_explains_what_to_check(tmp_path, monkeypatch):
    import trxstation.console as module
    (tmp_path / "wol.json").write_bytes(wol.render([wol.Device("NAS", "AA:BB:CC:00:00:10", "192.168.1.10", True),
                                                    wol.Device("PC", "AA:BB:CC:00:00:11", "192.168.1.11", False)]))
    con, _, out = console(tmp_path, answers=["1", "1", "1", "2", ""])
    Net(monkeypatch, con)
    clock = {"t": 0.0}
    monkeypatch.setattr(module.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(module.time, "sleep", lambda s: clock.__setitem__("t", clock["t"] + s))
    con.wake_on_lan()
    text = "\n".join(out)
    assert "Pas de réponse après 120 s" in text and "pas encore de réponse (20 s)" in text
    assert "ne répond pas au ping : réveil impossible à vérifier" in text


def test_delete_asks_for_confirmation(tmp_path, monkeypatch):
    (tmp_path / "wol.json").write_bytes(wol.render([wol.Device("NAS", "AA:BB:CC:00:00:10", "192.168.1.10", True)]))
    con, _, out = console(tmp_path, answers=["3", "1", "n", "3", "1", "o", ""])
    Net(monkeypatch, con, up={"192.168.1.10"})
    con.wake_on_lan()
    assert "NAS supprimé de la liste" in "\n".join(out) and wol.load(tmp_path / "wol.json") == []


@pytest.mark.parametrize("lang", ["en", "de", "es"])
def test_menu_runs_in_every_language(tmp_path, monkeypatch, lang):
    from trxstation.i18n import Translator
    con, _, out = console(tmp_path, answers=[""])
    con.t = Translator(lang)
    Net(monkeypatch, con)
    con.wake_on_lan()
    assert "Wake-on-LAN" in "\n".join(out)


def test_device_names_are_asked_to_the_box_dns():
    query = wol.ptr_query("192.168.1.19")
    assert query.endswith(b"\x0219\x011\x03168\x03192\x07in-addr\x04arpa\x00\x00\x0c\x00\x01")
    name = b"\x09minix-bzh\x04home\x00"
    answer = (b"\x74\x72\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00" + query[12:]
              + b"\xc0\x0c\x00\x0c\x00\x01\x00\x00\x00\x3c" + len(name).to_bytes(2, "big") + name)
    assert wol.parse_ptr_answer(answer) == "minix-bzh.home"
    assert wol.parse_ptr_answer(answer[:20]) == "" and wol.parse_ptr_answer(b"\x00\x00" + answer[2:]) == ""
    refused = bytearray(answer)
    refused[3] = 0x83                                                   # NXDOMAIN
    assert wol.parse_ptr_answer(bytes(refused)) == ""


def test_reverse_name_skips_system_placeholders(monkeypatch):
    monkeypatch.setattr(wol, "box_name", lambda address, server: "")
    monkeypatch.setattr(wol.socket, "gethostbyaddr", lambda a: ("_gateway", [], [a]))
    assert wol.reverse_name("192.168.1.254", "192.168.1.254") == ""
    monkeypatch.setattr(wol, "box_name", lambda address, server: "nas.home.")
    assert wol.reverse_name("192.168.1.10", "192.168.1.254") == "nas.home"
