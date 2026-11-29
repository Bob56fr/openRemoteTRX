# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Arrêt / redémarrage de l'ordinateur de la station (menus 1.5 et 1.6, étape 417) : programme détaché, demande lue par
la passerelle, console (refus pendant une émission, décompte, commande lancée)."""
from __future__ import annotations

import asyncio
import json
import time

from trxstation import config as cfgmod
from trxstation import host_power as hp
from trxstation.console import Console, menu_number
from trxstation.gateway.access_watch import HOST_REQUEST, AccessWatcher
from trxstation.setup_wizard import dummy_config
from trxstation.status import GatewayStatus, write_status
from test_access import FakeManager, FakeRegistry, control, join
from test_console import FakeRunner


def station(tmp_path, *, power: bool = False):
    path = tmp_path / "station.toml"
    cfg = dummy_config()
    state = tmp_path / "state"
    cfg.supervisor.state_dir, cfg.supervisor.status_path = str(state), str(state / "status.json")
    cfg.power.enabled = power
    path.write_text(cfgmod.render_toml(cfg), encoding="utf-8")
    return path, state


def keyed(state, *, station_tx: bool = False, rig_ptt: bool = False) -> None:
    write_status(state / "status.json", GatewayStatus(pid=1, seq=1, written_at=time.time(),
                                                      ptt={"state": "TX" if station_tx else "RX"}, rig={"ptt": rig_ptt}))


# --------------------------------------------------------------------------- programme détaché

def helper(path, action="poweroff", *, windows=False, rig_off=False, during_wait=None):
    calls, alerts, rig = [], [], []

    def run(cmd):
        calls.append(cmd)
        return 0

    def sleep(_s):
        if during_wait:
            during_wait()

    h = hp.HostPower(path, action, rig_off=rig_off, origin="essai", run=run, sleep=sleep, say=lambda _: None,
                     windows=windows, python="py", alert=lambda cfg, a, f: alerts.append((a, f)),
                     switch_off_rig=lambda cfg: rig.append(1) or "éteint")
    return h, calls, alerts, rig


def test_the_helper_warns_the_devices_stops_the_station_then_shuts_linux_down_ignoring_inhibitors(tmp_path):
    path, state = station(tmp_path)
    seen = []
    h, calls, alerts, rig = helper(path, during_wait=lambda: seen.append(json.loads((state / hp.REQUEST_FILE).read_text())))
    assert h.run() == 0
    assert seen and seen[0]["id"] == "poweroff"                         # demande déposée AVANT l'arrêt de la station
    assert calls == [["systemctl", "stop", hp.TARGET], ["systemctl", "poweroff", "--check-inhibitors=no"]]
    assert alerts == [("poweroff", {"origine": "essai", "poste": "laissé allumé (extinction non demandée)"})] and rig == []
    assert not (state / hp.REQUEST_FILE).exists()


def test_the_helper_switches_the_rig_off_only_when_asked_and_after_the_station_is_stopped(tmp_path):
    path, _ = station(tmp_path, power=True)
    order = []
    h, calls, alerts, _ = helper(path, rig_off=True)
    h.switch_off_rig = lambda cfg: order.append(list(calls)) or "éteint"
    h.run()
    assert order == [[["systemctl", "stop", hp.TARGET]]]               # station déjà arrêtée (port libre)
    assert alerts[0][1]["poste"] == "éteint"


def test_the_helper_never_stops_anything_during_a_transmission(tmp_path):
    for kind in ({"station_tx": True}, {"rig_ptt": True}):            # émission à distance ou au micro du poste
        path, state = station(tmp_path)
        keyed(state, **kind)
        h, calls, alerts, _ = helper(path)
        assert h.run() == 1 and calls == [] and alerts == []


def test_the_helper_gives_up_when_the_local_operator_keys_during_the_warning(tmp_path):
    path, state = station(tmp_path)
    h, calls, alerts, _ = helper(path, windows=True, during_wait=lambda: keyed(state, rig_ptt=True))
    assert h.run() == 1
    assert calls[0][:2] == ["shutdown", "/s"] and calls[-1] == ["shutdown", "/a"]   # filet Windows annulé
    assert not any(c[:2] == ["systemctl", "stop"] or "--stop" in c for c in calls) and alerts == []


def test_windows_schedules_a_safety_shutdown_first_then_stops_the_station_and_shuts_down(tmp_path):
    path, _ = station(tmp_path)
    h, calls, _, _ = helper(path, "reboot", windows=True)
    h.run()
    assert calls[0] == ["shutdown", "/r", "/f", "/t", str(hp.WINDOWS_SAFETY_S), "/c", "openRemoteTRX Console"]
    assert calls[1][-1] == "--stop" and calls[2] == ["shutdown", "/a"]
    assert calls[3] == ["shutdown", "/r", "/f", "/t", "0", "/c", "openRemoteTRX Console"]


def test_reboot_on_linux(tmp_path):
    path, _ = station(tmp_path)
    h, calls, alerts, _ = helper(path, "reboot")
    h.run()
    assert calls[-1] == ["systemctl", "reboot", "--check-inhibitors=no"] and alerts[0][0] == "reboot"


# --------------------------------------------------------------------------- passerelle

def test_the_gateway_disconnects_every_device_with_the_reason(tmp_path):
    assert HOST_REQUEST == hp.REQUEST_FILE
    access, _ = control(listeners_need_operator=False)
    access.switch.open = True                         # écoute des visiteurs ouverte (sinon un visiteur est refusé)
    join(access, "phone")
    join(access, "club1")
    manager = FakeManager()
    watcher = AccessWatcher(access, FakeRegistry(), manager, None, tmp_path)
    (tmp_path / HOST_REQUEST).write_bytes(hp.request_bytes("bizarre"))
    asyncio.run(watcher.step())
    assert manager.kicked == []
    (tmp_path / HOST_REQUEST).write_bytes(hp.request_bytes("reboot"))
    asyncio.run(watcher.step())
    assert sorted(manager.kicked) == [("club1", "host_reboot"), ("phone", "host_reboot")]
    assert not (tmp_path / HOST_REQUEST).exists()


# --------------------------------------------------------------------------- console

class Clock:
    def __init__(self, step):
        self.t, self.step = 0.0, step

    def __call__(self):
        self.t += self.step
        return self.t


class Runner(FakeRunner):
    def spawn(self, cmd):                             # Windows : programme détaché
        self.calls.append((cmd, False))
        return True


def console(tmp_path, answers, *, step=6.0):
    script = iter(answers)
    out = []
    fake = Runner()
    con = Console(tmp_path / "station.toml", fake, ask=lambda _: next(script, ""), say=out.append, python="py")
    con.monotonic = Clock(step)                       # 2 lectures : `step` s entre le début et la fin du décompte
    return con, fake, out


def launched(fake):
    return [cmd for cmd, admin in fake.calls if "trxstation.host_power" in cmd]


def test_menus_1_5_and_1_6():
    assert menu_number("shutdown_host") == "1.5" and menu_number("reboot_host") == "1.6"


def test_the_console_refuses_during_a_transmission(tmp_path):
    path, state = station(tmp_path)
    keyed(state, station_tx=True)
    con, fake, out = console(tmp_path, ["o", "GO"])
    con.shutdown_host()
    assert launched(fake) == [] and any("refusé" in line for line in out)


def test_the_countdown_launches_only_on_go_at_the_end(tmp_path):
    station(tmp_path)
    for answers, step in ((["o", ""], 6.0), (["o", "GO"], 0.1), (["n"], 6.0)):   # annulé, trop tôt, non confirmé
        con, fake, out = console(tmp_path, answers, step=step)
        con.shutdown_host()
        assert launched(fake) == [], answers
        assert any("rien n'a été arrêté" in line for line in out)
    con, fake, out = console(tmp_path, ["o", "GO"])
    hints = []
    ask = con.ask
    con.ask = lambda prompt: (hints.append(con.hint), ask(prompt))[1]
    con.shutdown_host()
    assert hints[-1]["kind"] == "countdown" and hints[-1]["seconds"] == 5
    (cmd,) = launched(fake)
    assert "--action" in cmd and cmd[cmd.index("--action") + 1] == "poweroff" and "--eteindre-trx" not in cmd
    if cmd[0] == "systemd-run":
        assert (["true"], True) in fake.calls and ([*cmd], True) in fake.calls   # mot de passe AVANT le décompte


def test_the_rig_question_only_when_remote_power_is_in_service(tmp_path):
    station(tmp_path, power=True)
    con, fake, out = console(tmp_path, ["o", "o", "GO"])          # TRX ? oui ; confirmer ; décompte
    con.shutdown_host()
    (cmd,) = launched(fake)
    assert "--eteindre-trx" in cmd
    con, fake, out = console(tmp_path, ["o", "GO"])                  # 1.6 : jamais de question sur le TRX
    con.reboot_host()
    (cmd,) = launched(fake)
    assert cmd[cmd.index("--action") + 1] == "reboot" and "--eteindre-trx" not in cmd


# --------------------------------------------------------------------------- extinction du TRX (power_trial.switch_off)

def test_rig_switch_off_returns_to_receive_first_and_never_switches_back_on():
    import subprocess
    from trxstation.power_trial import Trial, switch_off
    cfg = dummy_config()
    cfg.power.enabled = True
    for refuses in (False, True):
        state = {"power": "1", "ptt": "1"}
        sent = []

        def run(cmd, **_):
            order = cmd[-2:] if cmd[-2] in ("set_powerstat", "T") else cmd[-1:]
            sent.append(order)
            if order == ["T", "0"]:
                state["ptt"] = "0"
            if order == ["set_powerstat", "0"] and not refuses:
                state["power"] = "0"
            out = {"get_powerstat": state["power"], "t": state["ptt"]}.get(order[-1], "")
            return subprocess.CompletedProcess(cmd, 0, out.encode(), b"")

        clock = [0.0]
        trial = Trial(cfg, "rigctl", run=run, say=lambda _: None, sleep=lambda s: clock.__setitem__(0, clock[0] + s),
                      clock=lambda: clock[0])
        result = switch_off(cfg, trial)
        assert sent.index(["T", "0"]) < sent.index(["set_powerstat", "0"])      # réception AVANT l'extinction
        assert ["set_powerstat", "1"] not in sent                                # jamais rallumé
        assert result == ("laissé allumé, en réception (extinction refusée par le poste)" if refuses else "éteint")
    cfg.power.enabled = False
    assert switch_off(cfg, trial).startswith("laissé allumé")
