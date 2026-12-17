# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Démarrage et veille de l'ordinateur de la station (étape 421) : constats de `hostcheck` sous Linux et Windows (faux
système), verrou anti-veille du superviseur, ligne de la carte Ordinateur, diagnostic 6.1."""
from __future__ import annotations

import json
from types import SimpleNamespace

from trxstation import diagnostics as d, hostcheck as hc
from trxstation.i18n import Translator
from trxstation.supervisor.antisleep import ES_CONTINUOUS, ES_SYSTEM_REQUIRED, AntiSleep

NOW = 1_795_000_000.0
POWERCFG = """Power Setting GUID: 29f6c1db-86da-48c5-9fdb-f2b67b1f44da  (Sleep after)
  Minimum Possible Setting: 0x00000000
  Maximum Possible Setting: 0xffffffff
  Possible Settings increment: 0x00000001
  Possible Settings units: Seconds
Current AC Power Setting Index: 0x{ac:08x}
Current DC Power Setting Index: 0x00000384
"""


class FakeSys:
    def __init__(self, platform: str = "linux", commands: dict | None = None, files: dict | None = None,
                 tools: set | None = None, addresses: list | None = None) -> None:
        self.platform = platform
        self.commands = commands or {}
        self.files = files or {}
        self.tools = tools if tools is not None else {"systemctl", "gsettings", "timedatectl", "nmcli", "iw"}
        self.addresses = addresses if addresses is not None else ["192.168.1.19"]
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
        return str(path).replace("\\", "/") in self.files

    def read_text(self, path):
        return self.files.get(str(path).replace("\\", "/"))

    def now(self):
        return NOW

    def wifi_interfaces(self):
        return ["wlan0"]

    def local_addresses(self):
        return self.addresses


def cfg(state_dir: str = "/var/lib/trx-remote", bind: str = "0.0.0.0"):
    return SimpleNamespace(supervisor=SimpleNamespace(state_dir=state_dir), network=SimpleNamespace(gateway_bind=bind))


def codes(report) -> dict[str, str]:
    return {f.code: f.level for f in report.findings}


GOOD_LINUX = {
    "systemctl is-enabled sleep.target": (0, "masked\nmasked\nmasked\nmasked\n"),
    "systemctl is-enabled trx-remote.target": (0, "enabled\n"),
    "timedatectl show": (0, "yes\n"),
    "nmcli -t": (0, "Filaire:eth0:802-3-ethernet\n"),
    "nmcli -g ipv4.method": (0, "manual\n"),
    "iw dev wlan0 get power_save": (0, "Power save: off\n"),
}


def test_a_well_configured_linux_station_has_nothing_to_say():
    report = hc.analyze(FakeSys(commands=GOOD_LINUX, files={"/proc/uptime": "900.0 1.0"}), cfg())
    assert report.findings == [] and report.level == "ok"
    t = Translator("fr", "monitor")
    assert hc.summary(report, t) == (t("host.ok"), "ok")


def test_linux_sleep_dhcp_clock_reboot_and_late_start_are_found():
    commands = {**GOOD_LINUX,
                "systemctl is-enabled sleep.target": (0, "static\nstatic\nstatic\nstatic\n"),
                "gsettings get org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type": (0, "'suspend'\n"),
                "gsettings get org.gnome.settings-daemon.plugins.power sleep-inactive-ac-timeout": (0, "uint32 1200\n"),
                "timedatectl show": (0, "no\n"),
                "nmcli -g ipv4.method": (0, "auto\n"),
                "iw dev wlan0 get power_save": (0, "Power save: on\n"),
                "grep -rhs Automatic-Reboot": (0, 'Unattended-Upgrade::Automatic-Reboot "true";\n')}
    files = {"/proc/uptime": "3000.0 1.0", "/var/run/reboot-required": "*** System restart required ***",
             "/proc/acpi/button/lid": "", hc.BOOT_ID: "abc\n",
             "/var/lib/trx-remote/demarrage.json": json.dumps({"boot_id": "abc", "after_s": 1500})}
    report = hc.analyze(FakeSys(commands=commands, files=files), cfg())
    assert codes(report) == {"gnome_autosuspend": "warn", "lid_suspend": "warn", "started_late": "warn",
                             "reboot_pending": "warn", "auto_reboot": "info", "clock_unsynced": "warn",
                             "dhcp": "info", "wifi_powersave": "info"}
    auto = next(f for f in report.findings if f.code == "gnome_autosuspend")
    assert auto.fields == {"minutes": 20}
    assert next(f for f in report.findings if f.code == "started_late").fields == {"minutes": 25}
    t = Translator("fr", "monitor")
    text, level = hc.summary(report, t)
    assert level == "warn" and "(+7, voir le diagnostic, menu 6.1)" in text


def test_late_start_is_judged_on_the_first_start_of_this_boot_only(tmp_path):
    """Fausse alerte du 2026-11-30 : installation par le menu 7.3, 44 min après l'allumage, prise pour le démarrage."""
    files = {hc.BOOT_ID: "boot-1\n", hc.UPTIME: "38.5 1.0"}
    written: dict = {}

    def read(path):
        key = str(path).replace("\\", "/")
        return written.get(key, files.get(key))

    def write(path, text):
        written[str(path).replace("\\", "/")] = text
    state = tmp_path.as_posix()
    assert hc.record_first_start(state, read=read, write=write)["after_s"] == 38        # lancé par le démarrage
    files[hc.UPTIME] = "2640.0 1.0"                                                     # relance 44 min après
    assert hc.record_first_start(state, read=read, write=write)["after_s"] == 38
    report = hc.analyze(FakeSys(commands=GOOD_LINUX, files={**files, **written}), cfg(state))
    assert "started_late" not in codes(report)
    files[hc.BOOT_ID] = "boot-2\n"                                                     # nouvel allumage, lancé à la main
    assert hc.record_first_start(state, read=read, write=write)["after_s"] == 2640
    report = hc.analyze(FakeSys(commands=GOOD_LINUX, files={**files, **written}), cfg(state))
    assert codes(report) == {"started_late": "warn"} and report.findings[0].fields == {"minutes": 44}
    files[hc.BOOT_ID] = "boot-3\n"                                                     # témoin d'un autre démarrage
    assert hc.analyze(FakeSys(commands=GOOD_LINUX, files={**files, **written}), cfg(state)).findings == []
    assert hc.record_first_start(state, read=lambda p: None, write=write) is None       # pas de Linux : rien


def test_disabled_target_is_bad():
    commands = {**GOOD_LINUX, "systemctl is-enabled trx-remote.target": (1, "disabled\n")}
    report = hc.analyze(FakeSys(commands=commands, files={"/proc/uptime": "90000.0 1.0"}), cfg())
    assert codes(report) == {"not_at_boot": "bad"}
    commands["systemctl is-enabled trx-remote.target"] = (1, "Failed to get unit file state: No such file\n")
    assert hc.analyze(FakeSys(commands=commands, files={"/proc/uptime": "90000.0 1.0"}), cfg()).findings == []



def test_gdm_login_screen_suspend_is_found_even_when_the_console_account_never_sleeps():
    """Cas de minix-bzh (2026-11-30) : `bob` a « nothing », mais l'écran de connexion se met en veille après 15 min
    quand aucune session de bureau n'est ouverte (après un arrêt par le menu 1.5)."""
    commands = {**GOOD_LINUX, "systemctl is-enabled sleep.target": (0, "static\nstatic\nstatic\nstatic\n"),
                "gsettings get org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type": (0, "'nothing'\n")}
    defaults = ("[org/gnome/settings-daemon/plugins/power]\n# sleep-inactive-ac-timeout=1200\n"
                "# sleep-inactive-ac-type='suspend'\n")
    files = {"/proc/uptime": "900 1", "/etc/gdm3": "", hc.GDM_GREETER: defaults}
    report = hc.analyze(FakeSys(commands=commands, files=files), cfg())
    assert codes(report) == {"greeter_suspend": "warn"} and report.findings[0].fields == {"minutes": 15}
    files[hc.GDM_GREETER] = defaults + "sleep-inactive-ac-type='nothing'\n"
    assert hc.analyze(FakeSys(commands=commands, files=files), cfg()).findings[0].code == "sleep_possible"
    commands["systemctl is-enabled sleep.target"] = (0, "masked\nmasked\nmasked\nmasked\n")   # install.sh 0.312.0
    files[hc.GDM_GREETER] = defaults
    assert hc.analyze(FakeSys(commands=commands, files=files), cfg()).findings == []


def test_install_masks_sleep_and_gives_it_back_on_uninstall():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "debian" / "install.sh").read_text(encoding="utf-8")
    assert "SLEEP_TARGETS=(sleep.target suspend.target hibernate.target hybrid-sleep.target)" in text
    assert 'systemctl mask "${todo[@]}"' in text and 'systemctl unmask "${masked[@]}"' in text
    body = text[text.index("install_services() {"):text.index("hardware_watchdog() {")]
    assert "disable_sleep" in body
    uninstall = text[text.index("uninstall() {"):]
    assert uninstall.index("SLEEP_MARK") < uninstall.index('rm -rf "$APP_DIR"')     # témoin lu avant d'être effacé

def test_supervisor_lock_turns_sleep_into_information(tmp_path):
    commands = {**GOOD_LINUX, "systemctl is-enabled sleep.target": (0, "static\nstatic\nstatic\nstatic\n")}
    files = {"/proc/uptime": "900 1", f"{tmp_path.as_posix()}/anti-veille.json": json.dumps({"seen": NOW - 30})}
    report = hc.analyze(FakeSys(commands=commands, files=files), cfg(tmp_path.as_posix()))
    assert codes(report) == {"sleep_blocked": "info"}
    files[f"{tmp_path.as_posix()}/anti-veille.json"] = json.dumps({"seen": NOW - 3600})    # superviseur disparu
    assert codes(hc.analyze(FakeSys(commands=commands, files=files), cfg(tmp_path.as_posix()))) \
        == {"sleep_possible": "warn"}


def test_gateway_bound_to_an_address_the_computer_lost_is_bad():
    report = hc.analyze(FakeSys(commands=GOOD_LINUX, files={"/proc/uptime": "900 1"}, addresses=["192.168.1.20"]),
                        cfg(bind="192.168.1.19"))
    assert codes(report) == {"bind_missing": "bad"}
    assert report.findings[0].fields == {"address": "192.168.1.19"}
    for bind in ("0.0.0.0", "127.0.0.1", "192.168.1.20"):
        assert hc.analyze(FakeSys(commands=GOOD_LINUX, files={"/proc/uptime": "900 1"}, addresses=["192.168.1.20"]),
                          cfg(bind=bind)).findings == []


def test_windows_sleep_usb_suspend_autologon_reboot_and_public_network():
    commands = {"powercfg /query SCHEME_CURRENT SUB_SLEEP STANDBYIDLE": (0, POWERCFG.format(ac=1800)),
                "powercfg /query SCHEME_CURRENT SUB_SLEEP HIBERNATEIDLE": (0, POWERCFG.format(ac=0)),
                "powercfg /query SCHEME_CURRENT " + hc.USB_SUSPEND[0]: (0, POWERCFG.format(ac=1)),
                "reg query " + hc.WINLOGON: (0, "    AutoAdminLogon    REG_SZ    0\n"),
                "reg query " + hc.WU_REBOOT: (0, "HKEY_LOCAL_MACHINE\\...\\RebootRequired\n"),
                "powershell": (0, "Public\n--\nEnabled\n")}
    report = hc.analyze(FakeSys("win32", commands=commands, tools=set()), cfg())
    assert codes(report) == {"sleep_after": "warn", "usb_suspend": "warn", "no_autologon": "warn",
                             "reboot_pending": "warn", "public_network": "warn", "dhcp": "info"}
    assert next(f for f in report.findings if f.code == "sleep_after").fields == {"minutes": 30}


def test_windows_well_configured_and_localised_powercfg():
    french = POWERCFG.replace("Current AC Power Setting Index", "Index du paramètre d'alimentation CA actuel")
    commands = {"powercfg /query SCHEME_CURRENT SUB_SLEEP": (0, french.format(ac=0)),
                "powercfg /query SCHEME_CURRENT " + hc.USB_SUSPEND[0]: (0, POWERCFG.format(ac=0)),
                "reg query " + hc.WINLOGON: (0, "    AutoAdminLogon    REG_SZ    1\n"),
                "powershell": (0, "Private\n--\nDisabled\n")}
    assert hc.analyze(FakeSys("win32", commands=commands, tools=set()), cfg()).findings == []


def test_cached_reader_refreshes_once_a_minute():
    clock = {"t": 0.0}
    sysm = FakeSys(commands=GOOD_LINUX, files={"/proc/uptime": "900 1"})
    read = hc.cached_reader(cfg(), sysm=sysm, clock=lambda: clock["t"], background=False)
    assert read() is not None
    calls = len(sysm.calls)
    clock["t"] = 30
    read()
    assert len(sysm.calls) == calls
    clock["t"] = 61
    read()
    assert len(sysm.calls) > calls


def test_every_finding_has_its_texts_in_the_four_languages():
    import ast
    import inspect
    found = {n.args[0].value for n in ast.walk(ast.parse(inspect.getsource(hc)))
             if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "Finding" and isinstance(n.args[0], ast.Constant)}
    assert len(found) == 17
    for lang in ("fr", "en", "de", "es", "pt"):
        t = Translator(lang, "monitor")
        for code in found:
            assert t(f"host.{code}") != f"host.{code}" and t(f"host.fix.{code}") != f"host.fix.{code}", (lang, code)


# ------------------------------------------------------------------ verrou anti-veille du superviseur
class FakeProc:
    def __init__(self, cmd, **kw):
        self.cmd, self.alive, self.terminated = cmd, True, False

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.alive, self.terminated = False, True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.alive = False


def test_linux_lock_is_held_refreshed_retaken_and_released(tmp_path):
    procs: list[FakeProc] = []
    clock = {"t": NOW}

    def popen(cmd, **kw):
        procs.append(FakeProc(cmd, **kw))
        return procs[-1]
    lock = AntiSleep(tmp_path, platform="linux", popen=popen, which=lambda n: "/usr/bin/" + n,
                     clock=lambda: clock["t"], pid=4242)
    lock.start()
    cmd = procs[0].cmd
    assert cmd[0].endswith("systemd-inhibit") and "--what=sleep:idle:handle-lid-switch" in cmd and "--mode=block" in cmd
    assert "kill -0 4242" in cmd[-1]                         # s'arrête seul avec le superviseur
    mark = json.loads((tmp_path / hc.ANTISLEEP_FILE).read_text())
    assert mark["how"] == "systemd-inhibit" and mark["seen"] == int(NOW)
    clock["t"] += 61
    lock.maintain()
    assert json.loads((tmp_path / hc.ANTISLEEP_FILE).read_text())["seen"] == int(NOW + 61)
    procs[0].alive = False                                   # outil arrêté : verrou perdu, témoin retiré
    clock["t"] += 400
    lock.maintain()
    assert len(procs) == 2 and (tmp_path / hc.ANTISLEEP_FILE).exists()
    lock.stop()
    assert procs[1].terminated and not (tmp_path / hc.ANTISLEEP_FILE).exists()


def test_lock_without_tool_or_on_error_never_breaks_the_supervisor(tmp_path):
    lock = AntiSleep(tmp_path, platform="linux", which=lambda n: None)
    lock.start()
    lock.maintain()
    lock.stop()
    assert not (tmp_path / hc.ANTISLEEP_FILE).exists()

    def broken(cmd, **kw):
        raise OSError("pas de dbus")
    lock = AntiSleep(tmp_path, platform="linux", popen=broken, which=lambda n: "/usr/bin/" + n)
    lock.start()                                             # aucune exception
    assert not lock.held()


def test_windows_lock_sets_and_clears_the_execution_state(tmp_path):
    calls: list[int] = []
    lock = AntiSleep(tmp_path, platform="win32", set_state=lambda v: calls.append(v) or 1)
    lock.start()
    assert calls == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED] and lock.held()
    lock.stop()
    assert calls[-1] == ES_CONTINUOUS and not (tmp_path / hc.ANTISLEEP_FILE).exists()


# ------------------------------------------------------------------ tableau de bord et diagnostic
def test_dashboard_row_and_diagnostic_lines():
    from trxstation.monitor.model import _host_rows
    report = hc.HostReport([hc.Finding("dhcp", "info", {"iface": "eth0"}),
                            hc.Finding("bind_missing", "bad", {"address": "192.168.1.19"})])
    t = Translator("fr", "monitor")
    (row,) = _host_rows(SimpleNamespace(host_checks=report), t)
    assert row.label == "Démarrage et veille" and row.level == "bad" and "192.168.1.19" in row.text
    assert _host_rows(SimpleNamespace(host_checks=None), t) == ()
    info_only = hc.HostReport([hc.Finding("dhcp", "info", {"iface": "eth0"})])
    assert hc.summary(info_only, t)[1] == "info"

    class Sys(FakeSys):
        pass
    sysm = Sys(commands=GOOD_LINUX, files={"/proc/uptime": "900 1"}, addresses=["10.0.0.2"])
    checks = d.check_host(sysm, cfg(bind="192.168.1.19"))
    assert [c.status for c in checks] == [d.FAIL]
    assert "menu 4.5" in checks[0].fix or "4.5" in checks[0].fix
    assert [c.status for c in d.check_host(FakeSys(commands=GOOD_LINUX, files={"/proc/uptime": "900 1"}), cfg())] \
        == [d.OK]


def test_install_end_message_follows_the_console_and_relogin_only_for_new_rights():
    """Étape 424 : depuis la console web, « Déconnecte-toi… ouvre la console depuis le menu des applications » était
    faux (la console web redémarre seule) ; et se reconnecter n'est utile que si des droits ont été AJOUTÉS."""
    from pathlib import Path
    import trxstation.console as console
    import trxstation.console_web.worker as worker
    root = Path(__file__).resolve().parents[1]
    text = (root / "debian" / "install.sh").read_text(encoding="utf-8")
    end = text[text.index("Installation terminée"):]
    assert "case ${TRX_FROM_CONSOLE:-} in" in end and "  web) ;;" in end
    assert end.index("texte)") < end.index("NEW_GROUPS") and 'NEW_GROUPS=1' in text
    assert console.FROM_CONSOLE_ENV == "TRX_FROM_CONSOLE"
    assert "TRX_FROM_CONSOLE=web" in (root / "trxstation" / "console_web" / "worker.py").read_text(encoding="utf-8")
    assert worker is not None
