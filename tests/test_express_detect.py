# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Installation express, lot E1a (étape 558) : boîtier USB commun (Linux, Windows), lecture d'identification RTS / DTR
bas, détection et ses replis, liste téléchargée et signée, configuration écrite, commande `trx-setup --express`.
Jamais de vrai poste : sonde, rigctld et /sys sont des faux (relevés de minix-bzh du 2026-12-16/17)."""
from __future__ import annotations

import base64
import io
import json
import os
from contextlib import contextmanager
from pathlib import Path

import pytest

from trxstation import config as cfgmod
from trxstation import express
from trxstation.express import cli, configure, detect, fetch, topology
from trxstation.express.detect import Reply
from trxstation.express.topology import SerialPort, SoundCard
from trxstation.update import signing
from trxstation.usbports import UsbIdentity

IC7300 = UsbIdentity("0C26", "0052", "IC-7300MK2_13003336", "00")     # espace remplacée (usbports)


@pytest.fixture(autouse=True)
def french(monkeypatch):
    monkeypatch.setenv("TRX_LANG", "fr")


@pytest.fixture
def rigs():
    return express.shipped_list()


# ------------------------------------------------------------------ boîtier commun, Linux

def _dev(path: Path, **attrs) -> Path:
    path.mkdir(parents=True)
    for key, value in attrs.items():
        if key == "interfaces":
            for i, cls in enumerate(value):
                sub = path / f"interface{i}"          # « 3-2.1:1.0 » sous Linux ; « : » refusé par Windows
                sub.mkdir()
                (sub / "bInterfaceClass").write_text(cls + "\n")
                (sub / "bInterfaceNumber").write_text(f"{i:02d}\n")
            continue
        (path / key).write_text(f"{value}\n")
    return path


def _minix(root: Path, *, extra: str = "") -> dict[str, str]:
    """IC-7300MK2 derrière son concentrateur interne 3-2 (port 3-2.1, puce son 3-2.2) ; `extra` = classe d'un
    troisième périphérique branché sur ce concentrateur."""
    bus = _dev(root / "devices" / "usb3", idVendor="1d6b", idProduct="0002", bDeviceClass="09")
    hub = _dev(bus / "3-2", idVendor="0424", idProduct="2422", bDeviceClass="09", interfaces=["09"])
    rig = _dev(hub / "3-2.1", idVendor="0c26", idProduct="0052", product="IC-7300MK2",
               serial="IC-7300MK2 13003336", interfaces=["02", "0a"])
    codec = _dev(hub / "3-2.2", idVendor="0d8c", idProduct="0013", product="USB Audio Device",
                 interfaces=["01", "01", "01", "03"])
    if extra:
        _dev(hub / "3-2.3", idVendor="046d", idProduct="c077", interfaces=[extra])
    tty = rig / "interface0" / "tty" / "ttyACM0"
    tty.mkdir(parents=True)
    card = codec / "interface0" / "sound" / "card1"
    card.mkdir(parents=True)
    (root / "class" / "sound" / "card1").mkdir(parents=True)
    (root / "class" / "sound" / "card1" / "id").write_text("CODEC\n")
    return {str(root / "class" / "tty" / "ttyACM0" / "device"): str(tty),
            str(root / "class" / "sound" / "card1" / "device"): str(card)}


@pytest.fixture
def fake_links(monkeypatch):
    """Les liens symboliques de /sys, sans liens (Windows les refuse aux comptes ordinaires)."""
    links: dict[str, str] = {}
    real = os.path.realpath

    def fake(path, *args, **kwargs):
        text = str(path)
        if text in links:
            return links[text]
        return text if text.startswith("/dev") else real(path, *args, **kwargs)
    monkeypatch.setattr(os.path, "realpath", fake)
    return links


def test_linux_rig_port_and_its_sound_card_share_the_internal_hub(tmp_path, fake_links):
    fake_links.update(_minix(tmp_path))
    [port] = topology.serial_ports("linux", ports=["/dev/ttyACM0"], sys_root=tmp_path)
    assert port.group == "3-2" and port.product == "IC-7300MK2"
    assert (port.usb.vid, port.usb.pid, port.usb.interface) == ("0C26", "0052", "00")
    cards = topology.sound_cards("capture", "linux", names=["plughw:CARD=CODEC,DEV=0", "hw:0,0"], sys_root=tmp_path)
    assert [c.group for c in cards] == ["3-2", ""]


@pytest.mark.parametrize("extra", ["03", "08"])
def test_a_hub_that_also_carries_a_mouse_or_a_disk_is_not_a_rig_unit(tmp_path, fake_links, extra):
    fake_links.update(_minix(tmp_path, extra=extra))
    [port] = topology.serial_ports("linux", ports=["/dev/ttyACM0"], sys_root=tmp_path)
    assert port.group == ""


def test_a_device_on_a_root_port_has_no_group(tmp_path):
    bus = _dev(tmp_path / "devices" / "usb3", idVendor="1d6b", idProduct="0002", bDeviceClass="09")
    rig = _dev(bus / "3-4", idVendor="10c4", idProduct="ea70", interfaces=["ff"])
    assert topology.linux_group(rig / "interface0") == ""


# ------------------------------------------------------------------ boîtier commun, Windows

PC = "{00000000-0000-0000-FFFF-FFFFFFFFFFFF}"
PNP = [{"class": "Ports", "name": "Silicon Labs CP210x USB to UART Bridge (COM6)", "container": "{AAA}"},
       {"class": "Ports", "name": "Port de communication (COM1)", "container": PC},
       {"class": "AudioEndpoint", "name": "Microphone (USB Audio CODEC )", "container": "{AAA}"},
       {"class": "AudioEndpoint", "name": "Haut-parleurs (USB Audio CODEC )", "container": "{AAA}"},
       {"class": "AudioEndpoint", "name": "Haut-parleurs (Realtek(R) Audio)", "container": PC}]


def test_windows_groups_by_container_and_never_by_the_pc_container():
    ports = topology.serial_ports("win32", ports=["COM6", "COM1"], pnp=PNP, registry=lambda: [])
    assert [(p.device, p.group) for p in ports] == [("COM6", "{aaa}"), ("COM1", "")]
    cards = topology.sound_cards("playback", "win32", names=["Haut-parleurs (USB Audio CODEC", "Haut-parleurs (Realtek(R) Audio)"],
                                 pnp=PNP)
    assert [c.group for c in cards] == ["{aaa}", ""]                 # nom MME coupé à 31 caractères : reconnu


def test_windows_pnp_reads_one_object_or_nothing():
    class Done:
        def __init__(self, out):
            self.stdout = out
    assert topology.windows_pnp(lambda *a, **k: Done(json.dumps(PNP[0]))) == [PNP[0]]
    assert topology.windows_pnp(lambda *a, **k: Done("pas du JSON")) == []

    def broken(*a, **k):
        raise OSError("powershell absent")
    assert topology.windows_pnp(broken) == []


# ------------------------------------------------------------------ lecture d'identification

class FakeSerial:
    """Poste qui répond « ID0761; » (Yaesu) et / ou à « 19 00 » (Icom) ; garde tout ce qui a été écrit."""

    def __init__(self, ascii_id: bytes = b"", civ: int | None = None):
        self.ascii_id, self.civ, self.written, self.queue, self.closed = ascii_id, civ, [], b"", False

    @property
    def in_waiting(self) -> int:
        return len(self.queue)

    def reset_input_buffer(self) -> None:
        self.queue = b""

    def write(self, data: bytes) -> None:
        self.written.append(bytes(data))
        if data == b";ID;" and self.ascii_id:
            self.queue += self.ascii_id
        if data.startswith(b"\xfe\xfe") and self.civ is not None:
            self.queue += bytes([0xFE, 0xFE, 0xE0, self.civ, 0x19, 0x00, self.civ, 0xFD])

    def read(self, n: int = 1) -> bytes:
        out, self.queue = self.queue[:n], self.queue[n:]
        return out

    def close(self) -> None:
        self.closed = True


def test_probe_reads_both_families_and_writes_nothing_else():
    ser = FakeSerial(civ=0xB6)
    assert detect.serial_probe("COM8", 115200, opener=lambda d, s: ser, timeout=0.2) == [Reply("civ", "B6")]
    assert ser.closed and ser.written[0] == b";ID;" and ser.written[1].startswith(b"\xfe\xfe\x00\xe0\x19\x00")
    ser = FakeSerial(ascii_id=b"ID0761;")
    assert detect.serial_probe("COM6", 38400, opener=lambda d, s: ser, timeout=0.2) == [Reply("ascii", "ID0761;")]


def test_probe_of_a_port_that_does_not_open_is_empty():
    def refuse(device, speed):
        raise OSError("port occupé")
    assert detect.serial_probe("COM9", 9600, opener=refuse) == []


def test_probe_opens_with_rts_and_dtr_low_by_default(monkeypatch):
    seen = []
    monkeypatch.setattr("trxstation.spectrum.probe.open_serial", lambda d, s: seen.append((d, s)) or FakeSerial())
    detect.serial_probe("COM8", 115200, timeout=0.05)
    assert seen == [("COM8", 115200)]                        # open_serial : RTS et DTR à zéro avant l'ouverture


# ------------------------------------------------------------------ détection

class FakeRig:
    """rigctld temporaire : réponses données, commandes gardées."""

    def __init__(self, ptt: str = "0", code: int = 0, fail: Exception | None = None):
        self.ptt, self.code, self.fail, self.sent, self.opened = ptt, code, fail, [], []

    @contextmanager
    def link(self, model, port, speed):
        self.opened.append((model, port, speed))
        if self.fail is not None:
            raise self.fail

        def query(cmd):
            self.sent.append(cmd)
            if cmd == "T 0":
                return 0, ""
            return self.code, {"t": self.ptt, "f": "7074000", "m": "PKTUSB"}[cmd]
        yield query


PORT = SerialPort("COM8", IC7300, "IC-7300MK2", "{aaa}")
CAPS = [SoundCard("Microphone (USB Audio CODEC )", "capture", "{aaa}"), SoundCard("Realtek", "capture", "")]
PLAYS = [SoundCard("Haut-parleurs (USB Audio CODEC )", "playback", "{aaa}"), SoundCard("Realtek", "playback", "")]


def _icom(device, speed):
    return [Reply("civ", "B6")] if speed == 115200 else []


def test_qualified_rig_is_found_read_and_its_sound_card_chosen(rigs):
    rig = FakeRig()
    out = detect.detect(rigs, [PORT], CAPS, PLAYS, probe=_icom, link=rig.link)
    assert out.ok and out.found.rig.model == 3094 and out.found.speed == 115200
    assert (out.found.capture, out.found.playback) == (CAPS[0].name, PLAYS[0].name)
    assert rig.sent == ["t", "f", "m"] and rig.opened == [(3094, "COM8", 115200)]


def test_a_rig_found_transmitting_gets_t0_and_stops_the_express_setup(rigs):
    rig = FakeRig(ptt="1")
    out = detect.detect(rigs, [PORT], CAPS, PLAYS, probe=_icom, link=rig.link)
    assert not out.ok and out.reason == detect.KEYED and rig.sent == ["t", "T 0"]


@pytest.mark.parametrize("rig", [FakeRig(code=-5), FakeRig(fail=RuntimeError("rigctld introuvable"))])
def test_a_rig_that_hamlib_cannot_read_falls_back_to_the_wizard(rigs, rig):
    out = detect.detect(rigs, [PORT], CAPS, PLAYS, probe=_icom, link=rig.link)
    assert out.reason == detect.SILENT and out.found is None


def test_qualified_usb_identity_without_the_expected_answer_is_not_trusted(rigs):
    rig = FakeRig()
    out = detect.detect(rigs, [PORT], CAPS, PLAYS, probe=lambda d, s: [Reply("civ", "94")], link=rig.link)
    assert out.reason == detect.SILENT and rig.opened == []


def test_sound_card_must_be_unique_in_the_rig_unit(rigs):
    two = CAPS + [SoundCard("Ligne (USB Audio CODEC )", "capture", "{aaa}")]
    out = detect.detect(rigs, [PORT], two, PLAYS, probe=_icom, link=FakeRig().link)
    assert out.reason == detect.NO_AUDIO and out.found is not None
    alone = SerialPort("COM8", IC7300, "IC-7300MK2", "")
    assert detect.detect(rigs, [alone], CAPS, PLAYS, probe=_icom, link=FakeRig().link).reason == detect.NO_AUDIO


def test_no_usb_port_two_qualified_rigs_or_a_too_old_station(rigs):
    rig = FakeRig()
    assert detect.detect(rigs, [SerialPort("COM1", None)], CAPS, PLAYS, probe=_icom, link=rig.link).reason == detect.NO_PORT
    other = SerialPort("COM9", UsbIdentity("0C26", "0052", "B", "00"), "IC-7300MK2", "{bbb}")
    assert detect.detect(rigs, [PORT, other], CAPS, PLAYS, probe=_icom, link=rig.link).reason == detect.SEVERAL
    old = detect.detect(rigs, [PORT], CAPS, PLAYS, probe=_icom, link=rig.link, station_version="0.300.0")
    assert old.reason == detect.TOO_OLD and rig.opened == []


def test_generic_detection_finds_a_compatible_rig_at_the_first_answering_speed(rigs):
    ic705 = rigs.find(3085)
    assert ic705 is not None and ic705.category == "compatible"
    asked = []

    def probe(device, speed):
        asked.append(speed)
        return [Reply("civ", "A4")] if speed == 19200 else []
    port = SerialPort("COM5", UsbIdentity("10C4", "EA60", "", "00"), "", "{ccc}")
    out = detect.detect(rigs, [port], [SoundCard("Mic", "capture", "{ccc}")], [SoundCard("HP", "playback", "{ccc}")],
                        probe=probe, link=FakeRig().link)
    assert out.ok and out.found.rig.model == 3085 and out.found.speed == 19200
    assert asked == [115200, 38400, 19200]


def test_generic_detection_without_answer_or_with_two_rigs(rigs):
    port = SerialPort("COM5", UsbIdentity("10C4", "EA60", "", "00"))
    assert detect.detect(rigs, [port], [], [], probe=lambda d, s: [], link=FakeRig().link).reason == detect.NOT_FOUND
    second = SerialPort("COM7", UsbIdentity("10C4", "EA60", "X", "00"))

    def probe(device, speed):
        return [Reply("civ", "A4" if device == "COM5" else "94")]
    assert detect.detect(rigs, [port, second], [], [], probe=probe, link=FakeRig().link).reason == detect.SEVERAL


def test_every_reason_has_its_text_in_the_four_languages():
    from trxstation.i18n import FOLDER, LANGS
    for lang in LANGS:
        catalog = json.loads((FOLDER / f"setup.{lang}.json").read_text(encoding="utf-8"))
        for reason in (detect.NO_PORT, detect.NOT_FOUND, detect.SEVERAL, detect.TOO_OLD, detect.SILENT,
                       detect.KEYED, detect.NO_AUDIO):
            assert f"express.reason.{reason}" in catalog, (lang, reason)
        for origin in ("livree", "gardee", "telechargee"):
            assert f"express.origin.{origin}" in catalog, (lang, origin)


# ------------------------------------------------------------------ liste téléchargée

def _key():
    pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    private = Ed25519PrivateKey.generate()
    raw = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return private, (base64.b64encode(raw).decode("ascii"),)


def _published(tmp_path: Path, private, seq: int) -> tuple[bytes, str]:
    data = json.loads(express.LIST_FILE.read_bytes())
    data["seq"] = seq
    text = (json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    path = tmp_path / "pub" / "postes.json"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(text)
    return text, signing.sign_file(path, str(seq), private)


def _opener(files: dict[str, bytes]):
    def opener(url, timeout):
        if url not in files:
            raise OSError("hors ligne")
        return io.BytesIO(files[url])
    return opener


def test_a_newer_signed_list_is_used_and_kept(tmp_path):
    private, keys = _key()
    shipped = express.shipped_list()
    text, sig = _published(tmp_path, private, shipped.seq + 5)
    files = {fetch.URL: text, fetch.URL + ".sig": sig.encode("utf-8")}
    state = tmp_path / "state"
    got = fetch.current(state, opener=_opener(files), public_keys=keys)
    assert got.origin == "telechargee" and got.rig_list.seq == shipped.seq + 5
    offline = fetch.current(state, opener=_opener({}), public_keys=keys)
    assert offline.origin == "gardee" and offline.rig_list.seq == shipped.seq + 5 and "non téléchargée" in offline.note


def test_a_bad_signature_or_an_older_list_never_replaces_the_best_one(tmp_path):
    private, keys = _key()
    shipped = express.shipped_list()
    text, sig = _published(tmp_path, private, shipped.seq + 1)
    tampered = text.replace(b'"max_power_w": 100', b'"max_power_w": 200')
    got = fetch.current(tmp_path / "s", opener=_opener({fetch.URL: tampered, fetch.URL + ".sig": sig.encode()}),
                        public_keys=keys)
    assert got.origin == "livree" and not (tmp_path / "s" / fetch.KEPT).exists()
    old, old_sig = _published(tmp_path, private, max(shipped.seq - 1, 0))
    got = fetch.current(tmp_path / "s", opener=_opener({fetch.URL: old, fetch.URL + ".sig": old_sig.encode()}),
                        public_keys=keys)
    assert got.origin == "livree"


def test_a_kept_list_tampered_on_disk_is_ignored(tmp_path):
    private, keys = _key()
    shipped = express.shipped_list()
    text, sig = _published(tmp_path, private, shipped.seq + 2)
    state = tmp_path / "state"
    fetch.current(state, opener=_opener({fetch.URL: text, fetch.URL + ".sig": sig.encode()}), public_keys=keys)
    (state / fetch.KEPT).write_bytes(text.replace(b'"max_power_w": 100', b'"max_power_w": 200'))
    assert fetch.current(state, download=False, public_keys=keys).origin == "livree"


# ------------------------------------------------------------------ configuration écrite

def _found(rigs) -> detect.Found:
    return detect.Found(rigs.find(3094), PORT, 115200, "7074000", "PKTUSB", CAPS[0].name, PLAYS[0].name)


def test_configuration_takes_the_rig_sound_and_all_default_bands(rigs):
    cfg = configure.apply(cfgmod.Config(), _found(rigs))
    r = cfg.rig
    assert (r.model, r.port, r.speed, r.ptt_type) == (3094, "COM8", 115200, "RIG")
    assert r.extra_conf == ["rts_state=OFF", "dtr_state=OFF"] and r.max_power_w == 100
    assert "PKTUSB" in r.tx_modes and r.port_usb.startswith("0C26:0052")
    assert (cfg.audio.capture_device, cfg.audio.playback_device) == (CAPS[0].name, PLAYS[0].name)
    names = [b.name for b in cfg.bands]
    assert "CB 11m" in names and len(names) == len(express.default_bands()) and cfg.safety.enforce_bands
    cb = next(b for b in cfg.bands if b.name == "CB 11m")
    assert (cb.low_mhz, cb.high_mhz) == (26.0, 27.999)
    assert cfg.safety.tot_s == cfgmod.Config().safety.tot_s            # sécurités d'émission par défaut


# ------------------------------------------------------------------ commande trx-setup --express

def _run(tmp_path, rigs, *, rig=None, answer=True, monkeypatch=None, **kw):
    said: list[str] = []
    out = tmp_path / "station.toml"
    if monkeypatch is not None:
        monkeypatch.setattr(fetch, "current", lambda *a, **k: fetch.Source(rigs, "livree"))
    code = cli.run(out, say=said.append, confirm=lambda prompt: answer, state_dir=tmp_path,
                   link=(rig or FakeRig()).link, probe=_icom, ports=[PORT], captures=CAPS, playbacks=PLAYS,
                   addresses=lambda: ["192.0.2.10", "172.17.0.1"], route=lambda: "192.0.2.10", running=lambda cfg: False,
                   tls_dir=tmp_path / "tls", **kw)
    return code, out, "\n".join(said)


def test_express_writes_the_configuration_after_one_confirmation(tmp_path, rigs, monkeypatch, capsys):
    pytest.importorskip("cryptography")
    code, out, said = _run(tmp_path, rigs, monkeypatch=monkeypatch, password="Essai-express-2026!")
    printed = capsys.readouterr().out
    assert "notify_url" not in printed and "Configuration écrite" in printed     # alertes réglées plus tard (559)
    assert "172.17.0.1" not in said and "7,074 MHz" in said                      # pont Docker tu, fréquence lisible
    assert code == cli.DONE and out.exists()
    text = out.read_text(encoding="utf-8")
    assert "model = 3094" in text and 'gateway_bind = "0.0.0.0"' in text and "operateur" in text
    assert "Essai-express-2026!" not in text                     # seule l'empreinte est écrite
    assert "https://192.0.2.10:" in said and "menu 3.2" in said and "Essai-express-2026!" in said


def test_express_internet_access_question_is_unticked_and_points_to_menu_4_7(tmp_path, rigs, monkeypatch):
    # lot R2c (décision du 2026-12-31) : question NON cochée ; « oui » = en service, demande au menu 4.7
    pytest.importorskip("cryptography")
    asked: list[str] = []
    code, out, said = _run(tmp_path, rigs, monkeypatch=monkeypatch, ask_remote=lambda p: asked.append(p) or True)
    assert code == cli.DONE and asked and "rf-diy.com" in asked[0] and "4.7" in asked[0]
    assert cfgmod.load(out).remote_access.enabled is True and "menu 4.7" in said
    out.unlink()
    code, out, said = _run(tmp_path, rigs, monkeypatch=monkeypatch)            # sans réponse : laissé arrêté
    assert cfgmod.load(out).remote_access.enabled is False


def test_express_writes_nothing_when_declined_or_when_the_rig_is_keyed(tmp_path, rigs, monkeypatch):
    pytest.importorskip("cryptography")
    code, out, said = _run(tmp_path, rigs, monkeypatch=monkeypatch, answer=False)
    assert code == cli.DECLINED and not out.exists() and "menu 2.1" in said
    rig = FakeRig(ptt="1")
    code, out, said = _run(tmp_path, rigs, monkeypatch=monkeypatch, rig=rig)
    assert code == cli.GUIDED and not out.exists() and "T 0" in rig.sent and "ÉMISSION" in said


def test_express_refuses_an_existing_file_or_a_running_station(tmp_path, rigs):
    out = tmp_path / "station.toml"
    out.write_text("# déjà là\n", encoding="utf-8")
    said: list[str] = []
    assert cli.run(out, say=said.append) == cli.REFUSED and out.read_text(encoding="utf-8") == "# déjà là\n"
    said.clear()
    assert cli.run(tmp_path / "neuf.toml", say=said.append, running=lambda cfg: True) == cli.REFUSED
    assert not (tmp_path / "neuf.toml").exists() and "arrête-la" in said[0]


def test_trx_setup_has_the_express_option(monkeypatch, tmp_path):
    from trxstation import setup_wizard
    seen = []
    monkeypatch.setattr(cli, "run", lambda output: seen.append(output) or 0)
    assert setup_wizard.main(["--express", "-o", str(tmp_path / "s.toml")]) == 0
    assert seen == [tmp_path / "s.toml"]


def test_only_the_home_network_address_is_shown():
    found = ["192.168.1.19", "172.17.0.1", "172.18.0.1"]                   # minix-bzh, ponts Docker (2026-12-17)
    assert cli.page_addresses(found, "192.168.1.19") == ["192.168.1.19"]
    assert cli.page_addresses(found, None) == found                        # route inconnue : toutes
    assert cli.page_addresses(found, "10.8.0.2") == found                  # route hors liste : toutes


@pytest.mark.parametrize("lang, freq, shown", [("fr", "3439000", "3,439 MHz"), ("en", "3439000", "3.439 MHz"),
                                                ("de", "14000000", "14,000 MHz"), ("fr", "3439500", "3,4395 MHz"),
                                                ("es", "144300000", "144,300 MHz"), ("fr", "?", "?")])
def test_frequency_is_shown_in_mhz_with_the_language_separator(monkeypatch, lang, freq, shown):
    monkeypatch.setenv("TRX_LANG", lang)
    assert cli.mhz(freq) == shown


def test_warnings_can_be_quieted_by_key_only():
    cfg = cfgmod.Config()
    cfg.rig.model = 3094
    every = cfgmod.warnings(cfg)
    quiet = cfgmod.warnings(cfg, cli.QUIET_WARNINGS)
    assert len(quiet) == len(every) - 1 and all("notify_url" not in w for w in quiet)
