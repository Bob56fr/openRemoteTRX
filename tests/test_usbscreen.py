# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Écran d'état USB (étape 427) : protocole Hongtai, boucle d'affichage, image, réglages."""
from __future__ import annotations

import asyncio
import io
import json

import pytest

from trxstation import config
from trxstation.dashboard import demo, render, usbscreen, view
from trxstation.dashboard.history import History
from trxstation.dashboard.screenloop import ScreenLoop
from trxstation.usbports import UsbIdentity

# réponse réelle de l'écran de minix-bzh à 0x06 (2026-11-30)
INFO = {"uid": "891560045006", "width": 960, "height": 480, "diplay_on": True, "brightness": 80,
        "model": "TXW818-ST7701S-5.5inch-hor", "version": "4.1", "shape": "0BB1", "angle": 180}


def info_reply(data: dict = INFO) -> bytes:
    body = json.dumps({"cmd": "info", "data": data}, separators=(",", ":")).encode()
    head = bytes([0x55, 0xAA]) + (len(body) + 7).to_bytes(2, "little") + bytes([0x06]) + body
    return head + (sum(head) & 0xFFFF).to_bytes(2, "little")


class FakeSerial:
    """Port série factice : garde tout ce qui est écrit, répond à 0x06 et 0x11 comme le vrai écran."""
    opened: list["FakeSerial"] = []

    def __init__(self, port, baud, timeout=None, write_timeout=None, *, silent=False):
        self.port, self.baud, self.written, self.pending, self.closed = port, baud, [], b"", False
        self.silent, self.fail_writes = silent, False
        FakeSerial.opened.append(self)

    def reset_input_buffer(self):
        self.pending = b""

    def write(self, data):
        if self.fail_writes:
            raise OSError("écran débranché")
        self.written.append(bytes(data))
        if not self.silent and data == usbscreen.command(0x06):
            self.pending += info_reply()
        elif not self.silent and data == usbscreen.command(0x11):
            self.pending += bytes.fromhex("55aa0800110018 01".replace(" ", ""))
        return len(data)

    def read(self, n):
        out, self.pending = self.pending[:n], self.pending[n:]
        return out

    def flush(self):
        pass

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def _reset():
    FakeSerial.opened = []


# ---------------------------------------------------------------------- protocole

def test_commands_match_the_published_capture():
    assert usbscreen.command(0x06).hex(" ") == "55 aa 07 00 06 0c 01"
    assert usbscreen.command(0x11).hex(" ") == "55 aa 07 00 11 17 01"


@pytest.mark.parametrize("key", [0x01, 0x03, 0x0C, 0x20, 0x26])
def test_only_info_and_stream_commands_can_be_built(key):
    with pytest.raises(usbscreen.ScreenError):
        usbscreen.command(key)


def test_image_frame_length_and_checksum():
    jpeg = b"\xff\xd8" + bytes(range(200)) + b"\xff\xd9"
    frame = usbscreen.image_frame(jpeg)
    assert int.from_bytes(frame[:4], "little") == len(jpeg)
    assert frame[4:-2] == jpeg
    assert int.from_bytes(frame[-2:], "little") == sum(frame[:-2]) & 0xFFFF
    with pytest.raises(usbscreen.ScreenError):
        usbscreen.image_frame(b"PNG...")


def test_info_reply_is_read_and_a_damaged_one_refused():
    assert usbscreen.parse_info(info_reply())["model"] == "TXW818-ST7701S-5.5inch-hor"
    bad = bytearray(info_reply())
    bad[-1] ^= 0xFF
    assert usbscreen.parse_info(bytes(bad)) is None
    assert usbscreen.parse_info(b"") is None
    assert usbscreen.parse_info(info_reply({"model": "x"})) is None          # pas de largeur : refusé


def test_only_ports_with_the_screen_usb_identity_are_found():
    ids = {"/dev/serial/by-id/usb-Icom": UsbIdentity("0C26", "0052", "13003336", "00"),
           "/dev/serial/by-id/usb-HONGTAI_MONITOR": UsbIdentity("33C3", "7789", "A247503XX000000", "00"),
           "COM1": None}
    found = usbscreen.find_ports(lambda: list(ids), lambda p: ids[p])
    assert found == ["/dev/serial/by-id/usb-HONGTAI_MONITOR"]


def test_screen_open_asks_identity_then_starts_the_stream():
    s = usbscreen.Screen("COM5", opener=FakeSerial)
    assert s.open()["width"] == 960 and s.size == (960, 480)
    link = FakeSerial.opened[0]
    assert link.baud == 2_000_000
    assert link.written == [usbscreen.command(0x06), usbscreen.command(0x11)]
    s.show(b"\xff\xd8\xff\xd9")
    assert link.written[-1] == usbscreen.image_frame(b"\xff\xd8\xff\xd9")


def test_a_silent_device_is_closed_and_never_gets_an_image():
    s = usbscreen.Screen("COM5", opener=lambda *a, **k: FakeSerial(*a, **k, silent=True))
    with pytest.raises(usbscreen.ScreenError):
        s.open()
    link = FakeSerial.opened[0]
    assert link.closed and link.written == [usbscreen.command(0x06)]


# ---------------------------------------------------------------------- boucle

def loop(setting="auto", **kw) -> ScreenLoop:
    kw.setdefault("find", lambda: ["COM5"])
    kw.setdefault("is_screen", lambda p: p == "COM5")
    kw.setdefault("opener", FakeSerial)
    kw.setdefault("uptime", lambda: 10.0)                   # juste après le démarrage : identité demandée
    return ScreenLoop(setting, 0, lambda: None, lambda: None, **kw)


def test_a_given_port_that_is_not_a_screen_is_never_opened():
    sl = loop("/dev/serial/by-id/usb-Icom_IC-7300MK2-if00")
    assert sl.connect() is False
    assert FakeSerial.opened == []


def test_images_are_jpeg_960x480_and_a_lost_screen_is_searched_again():
    from PIL import Image
    sl = loop()
    assert sl.connect() and sl.show_once()
    link = FakeSerial.opened[0]
    jpeg = link.written[-1][4:-2]
    assert Image.open(io.BytesIO(jpeg)).size == (960, 480)
    link.fail_writes = True
    assert sl.show_once() is False and sl.screen is None and link.closed
    assert sl.connect() and len(FakeSerial.opened) == 2


def test_the_station_stopping_leaves_a_farewell_image():
    sl = loop()
    sl.connect()
    asyncio.run(sl.goodbye())
    link = FakeSerial.opened[0]
    assert link.closed and link.written[-1][4:6] == b"\xff\xd8"
    assert sl.screen is None


def test_drawing_follows_every_mode_and_fits_the_screen():
    h = History(None)
    demo.fill_history(h)
    hv = view.history_view(h.view())
    base = 1_700_000_040
    for phase in (5, 35, 50):                         # réception, émission, mise en sécurité
        v = view.merge(view.vitals_template(), demo.vitals(base + phase))
        s = view.build_state(v, {"internet_pct": 98, "alerts_warn": 1, "alerts_crit": 0},
                             {"station_name": "station", "accounts": demo.ACCOUNTS, "version": "x"})
        assert render.draw(s, hv).size == (960, 480)
    muted = view.build_state(view.vitals_template(), {}, {})
    assert muted["mode"] == "nolink" and render.draw(muted, None).size == (960, 480)
    assert render.draw(None).size == (960, 480)
    j = render.to_jpeg(render.draw(None), (960, 480), rotate=180)
    assert j.startswith(b"\xff\xd8")


# ---------------------------------------------------------------------- réglages

def test_screen_settings_are_checked():
    cfg = config.Config()
    assert cfg.dashboard.screen == "auto" and cfg.dashboard.screen_rotate == 0
    cfg.dashboard.screen_rotate = 90
    cfg.dashboard.screen = cfg.rig.port = "/dev/ttyACM0"
    problems = " ".join(config._dashboard_problems(cfg))
    assert "screen_rotate" in problems and "/dev/ttyACM0" in problems


def test_the_setup_wizard_does_not_offer_the_screen_for_the_radio(monkeypatch):
    from trxstation import setup_wizard as sw
    monkeypatch.setattr(sw, "list_serial_ports", lambda: ["/dev/ttyACM0", "/dev/ttyACM2"])
    monkeypatch.setattr(sw, "is_screen_port", lambda p: p == "/dev/ttyACM2")
    assert sw.rig_serial_ports() == ["/dev/ttyACM0"]


def test_no_screen_means_no_message_and_no_crash(monkeypatch):
    events = []
    monkeypatch.setattr("trxstation.dashboard.screenloop.emit_event", lambda *a, **k: events.append(a))
    assert loop(find=lambda: []).connect() is False

    def broken():
        raise OSError("registre illisible")
    assert loop(find=broken).connect() is False
    assert events == [] and FakeSerial.opened == []


def test_pillow_missing_is_only_reported_when_a_screen_is_there(monkeypatch):
    import builtins
    events = []
    monkeypatch.setattr("trxstation.dashboard.screenloop.emit_event", lambda *a, **k: events.append(a))
    real_import = builtins.__import__

    def no_pillow(name, globals=None, locals=None, fromlist=(), level=0):
        if fromlist and "render" in fromlist:
            raise ImportError("No module named 'PIL'")
        return real_import(name, globals, locals, fromlist, level)
    monkeypatch.setattr(builtins, "__import__", no_pillow)
    assert loop(find=lambda: []).connect() is False and events == []
    assert loop().connect() is False and len(events) == 1 and FakeSerial.opened == []


def test_the_loop_survives_an_unexpected_error(monkeypatch):
    sl = loop()
    calls = []

    def boom():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("inattendu")
        raise asyncio.CancelledError
    monkeypatch.setattr(sl, "connect", boom)
    monkeypatch.setattr("trxstation.dashboard.screenloop.SEARCH_EVERY_S", 0)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(sl.run())
    assert len(calls) == 2


class StreamingSerial(FakeSerial):
    """Écran déjà en flux d'images (tableau de bord relancé sans débrancher l'écran) : la demande d'identité est prise
    pour un en-tête d'image et rien ne répond plus ; le démarrage du flux (0x11) est accusé."""

    def write(self, data):
        if self.fail_writes:
            raise OSError("écran débranché")
        self.written.append(bytes(data))
        if data == usbscreen.command(0x06):
            self.silent = True                               # bloqué jusqu'au débranchement
        elif data == usbscreen.command(0x11) and not self.silent:
            self.pending += bytes.fromhex("55aa080011001801")
        return len(data)


def test_a_known_screen_is_never_asked_its_identity_again(tmp_path):
    """Étape 433 : tableau de bord relancé (mise à jour) alors que l'écran était en flux : la demande d'identité le
    bloquait jusqu'au débranchement ; l'identité gardée suffit, seul le démarrage du flux est envoyé."""
    memory = tmp_path / "ecran.json"
    first = loop(memory=memory)
    assert first.connect()
    assert json.loads(memory.read_text(encoding="utf-8"))["COM5"]["width"] == 960
    FakeSerial.opened = []
    again = loop(memory=memory, opener=lambda *a, **k: StreamingSerial(*a, **k))
    assert again.connect() and again.screen.size == (960, 480)
    assert FakeSerial.opened[0].written == [usbscreen.command(0x11)]


def test_without_ack_the_identity_is_asked_as_a_last_resort(tmp_path):
    s = usbscreen.Screen("COM5", opener=lambda *a, **k: FakeSerial(*a, **k, silent=True))
    try:
        s.open({"width": 960, "height": 480})
    except usbscreen.ScreenError:
        pass
    assert FakeSerial.opened[0].written[:2] == [usbscreen.command(0x11), usbscreen.command(0x06)]


def test_long_after_boot_an_unknown_screen_gets_the_stream_command_first(tmp_path):
    again = loop(memory=tmp_path / "ecran.json", uptime=lambda: 3600.0,
                 opener=lambda *a, **k: StreamingSerial(*a, **k))
    assert again.connect() and again.screen.size == (960, 480)
    assert FakeSerial.opened[0].written == [usbscreen.command(0x11)]
    assert not (tmp_path / "ecran.json").exists()          # taille supposée : rien d'enregistré
