# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Messages de l'écran d'état USB (étape 431) : mise à jour en cours, arrêt de l'ordinateur, et arrêt du tableau de
bord par systemd (SIGTERM) qui laisse enfin son image d'adieu au lieu d'un état figé."""
from __future__ import annotations

import asyncio
import inspect
import json
from pathlib import Path

from trxstation import screen_notice as sn
from trxstation.dashboard import app as dash_app
from trxstation.dashboard import render

from test_usbscreen import FakeSerial, loop as screen_loop

ROOT = Path(__file__).resolve().parents[1]


def test_notices_are_written_read_and_expire(tmp_path):
    assert sn.read(tmp_path) is None
    assert sn.write(tmp_path, "update", now=1000.0, text="4/8 Logiciel", version="0.321.0")
    assert sn.read(tmp_path, 1100.0)["text"] == "4/8 Logiciel"
    assert sn.read(tmp_path, 1000.0 + sn.MAX_AGE_S["update"] + 1) is None
    sn.write(tmp_path, "update_done", now=1000.0, version="0.321.0")
    assert sn.read(tmp_path, 1005.0)["kind"] == "update_done" and sn.read(tmp_path, 1015.0) is None
    assert sn.write(tmp_path, "inconnu") is False
    (tmp_path / sn.NOTICE_FILE).write_text("illisible", encoding="utf-8")
    assert sn.read(tmp_path) is None


def test_cards_say_what_happens():
    up = sn.card({"kind": "update", "text": "4/8 Logiciel openRemoteTRX", "version": "0.321.0"})
    assert up["title"] == "Mise à jour en cours" and up["progress"] == (4, 8) and "Étape 4/8" in up["lines"]
    off = sn.card({"kind": "poweroff", "origin": "l'application (S25)"})
    assert off["title"] == "Station TRX et ordinateur arrêtés" and "Demandé par l'application (S25)" in off["lines"]
    assert sn.card({"kind": "update_failed", "text": "2/8 Composants"})["tone"] == "warn"
    assert sn.card({"kind": "reboot"})["title"] == "Redémarrage de l'ordinateur"


def test_system_shutdown_is_seen_even_without_a_notice(tmp_path, monkeypatch):
    monkeypatch.setattr(sn.sys, "platform", "linux")

    class Done:
        def __init__(self, out):
            self.stdout = out

    def run(cmd, **kw):
        return Done("stopping\n" if "is-system-running" in cmd else "12 poweroff.target start running\n")
    assert sn.final(tmp_path, run=run)["kind"] == "poweroff"
    assert sn.final(tmp_path, run=lambda cmd, **kw: Done("running\n")) is None
    sn.write(tmp_path, "reboot", origin="openRemoteTRX Console")
    assert sn.final(tmp_path, run=run)["kind"] == "reboot"            # le message écrit l'emporte


def test_screen_shows_the_update_then_leaves_the_shutdown_message(tmp_path):
    FakeSerial.opened = []
    notice = {"kind": "update", "text": "4/8 Logiciel", "version": "0.321.0", "at": 0}
    sl = screen_loop(get_notice=lambda: notice, get_final=lambda: {"kind": "poweroff", "at": 0})
    assert sl.connect() and sl.show_once()
    link = FakeSerial.opened[0]
    first = link.written[-1]
    asyncio.run(sl.goodbye())
    assert link.closed and link.written[-1] != first and link.written[-1][4:6] == b"\xff\xd8"


def test_notice_screen_is_drawn_with_the_logo():
    assert render.LOGO.is_file()
    img = render.draw_notice("Station TRX et ordinateur arrêtés", ["Demandé par l'application (S25)"], "off", None, 0)
    assert img.size == (960, 480)
    assert img.getpixel((240, 240)) != img.getpixel((700, 300))       # logo à gauche, fond uni à droite


def test_the_dashboard_catches_sigterm_and_install_reports_its_steps():
    src = inspect.getsource(dash_app.Dashboard.run)
    assert "add_signal_handler(signal.SIGTERM" in src
    sh = (ROOT / "debian" / "install.sh").read_text(encoding="utf-8")
    assert 'screen_notice update "$1"' in sh and "screen_notice update_done" in sh and "screen_notice update_failed" in sh
    assert '"trxstation.dashboard" = ["static/*", "assets/*"]' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")


def test_host_power_leaves_the_shutdown_notice(tmp_path):
    from trxstation.host_power import HostPower
    toml = tmp_path / "station.toml"
    toml.write_text(f'[supervisor]\nstate_dir = "{tmp_path.as_posix()}"\nstatus_path = "{(tmp_path / "s.json").as_posix()}"\n',
                    encoding="utf-8")
    import trxstation.host_power as hp
    hp_cfg = hp.cfgmod.load
    try:
        hp.cfgmod.load = lambda p: _cfg(tmp_path)
        HostPower(toml, "poweroff", origin="l'application (PC)", run=lambda cmd: 0, sleep=lambda s: None,
                  say=lambda m: None, windows=False, python="python", alert=lambda *a: None).run()
    finally:
        hp.cfgmod.load = hp_cfg
    data = json.loads((tmp_path / sn.NOTICE_FILE).read_text(encoding="utf-8"))
    assert data["kind"] == "poweroff" and data["origin"] == "l'application (PC)"


def _cfg(tmp_path):
    from types import SimpleNamespace
    return SimpleNamespace(supervisor=SimpleNamespace(state_dir=str(tmp_path), status_path=str(tmp_path / "absent.json"),
                                                      notify_url=""))


def test_a_shutdown_message_never_replaces_the_state_after_a_reboot(tmp_path):
    """Étape 432 : après le redémarrage, le message d'arrêt (10 min de validité) revenait à la place de l'état."""
    sn.write(tmp_path, "poweroff", origin="l'application (S25)")
    assert sn.live(tmp_path) is None and sn.final(tmp_path)["kind"] == "poweroff"
    assert sn.clear_shutdown(tmp_path) is True and sn.read(tmp_path) is None
    sn.write(tmp_path, "update", text="4/8 Logiciel")
    assert sn.clear_shutdown(tmp_path) is False and sn.live(tmp_path)["kind"] == "update"


def test_install_bounds_the_stop_of_sdrplay_without_restarting_it():
    sh = (ROOT / "debian" / "install.sh").read_text(encoding="utf-8")
    assert "sdrplay.service.d/openremotetrx-arret.conf" in sh and "TimeoutStopSec=10" in sh
    assert "restart sdrplay" not in sh and "stop sdrplay" not in sh
    src = inspect.getsource(dash_app.Dashboard)
    assert "screen_notice.live(" in src and "clear_shutdown(" in src
