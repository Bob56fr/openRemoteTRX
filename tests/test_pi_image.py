# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Images Raspberry Pi (installation express, lots E5a et E5b, étapes 568-569) : premier démarrage, units, install.sh --image,
mise à jour du premier démarrage, étape pi-gen et script de fabrication."""
from __future__ import annotations

import io
import sys
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from trxstation.config import Config
from trxstation.express import firstboot
from trxstation.update import apply

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_debian_zip as bdz  # noqa: E402
import build_pi_image as bpi  # noqa: E402

INSTALL = (ROOT / "debian" / "install.sh").read_text(encoding="utf-8")
EXPRESS_UNIT = (ROOT / "systemd" / "trx-express.service").read_text(encoding="utf-8")
FIRSTBOOT_UNIT = (ROOT / "systemd" / "trx-firstboot.service").read_text(encoding="utf-8")

PASSWD = """root:x:0:0:root:/root:/bin/bash
trx:x:998:998::/var/lib/trx-remote:/usr/sbin/nologin
radio:x:1000:1000:,,,:/home/radio:/bin/bash
nobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin
oubli:x:1001:1001::/home/oubli:/usr/sbin/nologin
"""


# ------------------------------------------------------------------ premier démarrage

def test_only_the_person_created_by_imager_gets_the_station_groups():
    assert firstboot.operator_accounts(PASSWD) == ["radio"]
    calls = []
    done = firstboot.add_groups(["radio"], lambda cmd: calls.append(cmd) or 0,
                                group_exists=lambda g: g != "systemd-journal")
    assert done == ["radio"] and calls == [["usermod", "-aG", "trx,dialout,audio,plugdev", "radio"]]


def _state(ok=True, version=None):
    return SimpleNamespace(ok=ok, release=SimpleNamespace(version=version) if version else None)


def test_self_update_never_runs_once_configured_and_only_installs_a_newer_signed_version(tmp_path):
    conf, calls = tmp_path / "station.toml", []
    run = lambda cmd: calls.append(cmd) or 0                                                    # noqa: E731
    conf.write_text("", encoding="utf-8")
    assert firstboot.self_update(conf=conf, run=run, check=lambda **k: _state(version="9.9.9")) == firstboot.CONFIGURED
    conf.unlink()
    assert firstboot.self_update(conf=conf, run=run, check=lambda **k: _state(ok=False)) == firstboot.OFFLINE
    assert firstboot.self_update(conf=conf, run=run, check=lambda **k: _state()) == firstboot.LATEST
    assert calls == []
    assert firstboot.self_update(conf=conf, run=run, check=lambda **k: _state(version="9.9.9"),
                                 python="py") == firstboot.UPDATED
    assert calls == [["py", "-m", "trxstation.update.apply", "--premier-demarrage", "install", "--version", "9.9.9"]]
    assert firstboot.self_update(conf=conf, run=lambda cmd: 1, check=lambda **k: _state(version="9.9.9")) \
        == firstboot.FAILED


def test_boot_marks_itself_done_only_when_the_update_is_settled(tmp_path):
    passwd, conf, mark = tmp_path / "passwd", tmp_path / "station.toml", tmp_path / "etat" / "fait"
    passwd.write_text(PASSWD, encoding="utf-8")
    said = []
    kw = dict(passwd=passwd, conf=conf, mark=mark, run=lambda cmd: 0, say=said.append, group_exists=lambda g: True)
    assert firstboot.boot(check=lambda **k: _state(ok=False), **kw) == 0 and not mark.exists()   # réseau absent
    assert firstboot.boot(check=lambda **k: (_ for _ in ()).throw(OSError("dns")), **kw) == 0 and not mark.exists()
    assert firstboot.boot(check=lambda **k: _state(), **kw) == 0 and mark.read_text(encoding="utf-8") == "latest\n"
    assert any("radio" in line for line in said)


def test_finish_installs_the_page_configuration_then_starts_the_station(tmp_path):
    source, conf, calls = tmp_path / "express" / "station.toml", tmp_path / "etc" / "station.toml", []
    run = lambda cmd: calls.append(cmd) or 0                                                    # noqa: E731
    assert firstboot.finish(source=source, conf=conf, run=run, say=lambda s: None) == 0 and calls == []
    source.parent.mkdir()
    source.write_text("[rig]\nmodel = 3094\n", encoding="utf-8")
    assert firstboot.finish(source=source, conf=conf, run=run, say=lambda s: None) == 0
    assert conf.read_text(encoding="utf-8") == "[rig]\nmodel = 3094\n" and not source.exists()
    assert calls == [["systemctl", "start", "--no-block", "trx-remote.target"]]
    source.write_text("autre", encoding="utf-8")                  # configuration déjà là : jamais écrasée
    assert firstboot.finish(source=source, conf=conf, run=run, say=lambda s: None) == 0
    assert conf.read_text(encoding="utf-8") == "[rig]\nmodel = 3094\n" and len(calls) == 1


def test_first_boot_update_refuses_an_existing_configuration_and_other_actions(tmp_path, monkeypatch):
    conf = tmp_path / "station.toml"
    seen = []
    monkeypatch.setattr(apply.Updater, "install", lambda self, version: seen.append((version, self.cfg)) or 0)
    system = SimpleNamespace()
    assert apply.main(["--config", str(conf), "--premier-demarrage", "install", "--version", "1.2.3"],
                      system=system) == 0
    assert seen[0][0] == "1.2.3" and seen[0][1] == Config()                 # réglages par défaut, aucun fichier lu
    assert apply.main(["--config", str(conf), "--premier-demarrage", "rollback"], system=system) == apply.EXIT_REFUSED
    conf.write_text("", encoding="utf-8")
    assert apply.main(["--config", str(conf), "--premier-demarrage", "install", "--version", "1.2.3"],
                      system=system) == apply.EXIT_REFUSED
    assert len(seen) == 1


# ------------------------------------------------------------------ units et install.sh

def test_units_are_shipped_copied_and_enabled_only_for_the_image():
    for unit in ("trx-firstboot.service", "trx-express.service"):
        assert f"systemd/{unit}" == bdz.SYSTEM_FILES[unit]
    helper = INSTALL[INSTALL.index("HELPER_UNITS=("):INSTALL.index("IMAGE_UNITS=(")]
    assert "trx-firstboot.service" in helper and "trx-express.service" in helper
    at = INSTALL.index('systemctl enable "${IMAGE_UNITS[@]}"')
    assert INSTALL[:at].rstrip().endswith("if [[ $IMAGE -eq 1 ]]; then")       # activées en mode image seulement
    assert 'systemctl disable "${IMAGE_UNITS[@]}"' in INSTALL                    # désinstallation


def test_image_mode_asks_nothing_starts_nothing_and_reads_nothing_of_the_build_pc():
    assert "--image) IMAGE=1 ;;" in INSTALL
    assert '[[ $IMAGE -eq 0 ]] && ask_yes "Utilises-tu un afficheur braille' in INSTALL
    assert "[[ $IMAGE -eq 1 ]] || start_if_configured" in INSTALL
    # SUDO_USER du chroot = compte du PC de fabrication (sudo build.sh) : jamais touché, trx-firstboot s'en charge
    at = INSTALL.index("if [[ $IMAGE -eq 1 ]]; then   # image : SUDO_USER")
    assert INSTALL[at:INSTALL.index("\n", INSTALL.index("\n", at) + 1)].endswith('TARGET_USER=""')
    assert at < INSTALL.index('usermod -aG "$groups_to_add" "$TARGET_USER"')
    assert "[[ $IMAGE -eq 1 ]] || systemctl daemon-reexec" in INSTALL
    udev = INSTALL[INSTALL.index("if [[ $IMAGE -eq 0 ]]; then     # image : pas d'udev"):]
    assert udev.index("udevadm control") < udev.index("\nfi\n")
    sensors = INSTALL[INSTALL.index("if [[ $IMAGE -eq 1 ]]; then\n  ok \"image Raspberry Pi : température"):]
    assert sensors.index("cpu_thermal") < sensors.index("modprobe")             # pas de pilote du PC de fabrication


def test_express_page_runs_unprivileged_and_hands_over_with_full_rights_only_at_the_end():
    assert "User=trx" in EXPRESS_UNIT and "ConditionPathExists=!/etc/trx-remote/station.toml" in EXPRESS_UNIT
    assert "--express --page --output /var/lib/trx-remote/express/station.toml" in EXPRESS_UNIT
    assert "ExecStopPost=+/opt/trx-remote/venv/bin/python -m trxstation.express.firstboot finish" in EXPRESS_UNIT
    assert "--ensuite" not in EXPRESS_UNIT and "Restart=on-failure" in EXPRESS_UNIT
    assert str(firstboot.EXPRESS_OUTPUT).replace("\\", "/") == "/var/lib/trx-remote/express/station.toml"
    assert "ConditionPathExists=!/var/lib/trx-remote/premier-demarrage.fait" in FIRSTBOOT_UNIT
    assert str(firstboot.DONE_MARK).replace("\\", "/") == "/var/lib/trx-remote/premier-demarrage.fait"
    assert "Before=trx-express.service" in FIRSTBOOT_UNIT and "-m trxstation.express.firstboot boot" in FIRSTBOOT_UNIT


# ------------------------------------------------------------------ pi-gen et fabrication

def test_pi_gen_stage_installs_the_station_with_install_sh_in_image_mode():
    stage = ROOT / "pi" / "stage-openremotetrx"
    chroot = (stage / "00-station" / "01-run-chroot.sh").read_bytes()
    assert b"\r\n" not in chroot and b"bash install.sh --image" in chroot
    assert "copy_previous" in (stage / "prerun.sh").read_text(encoding="utf-8")
    assert 'IMG_SUFFIX="-openremotetrx-lite"' in (stage / "EXPORT_IMAGE").read_text(encoding="utf-8")
    config = bpi.pi_gen_config("1.2.3")
    assert "TARGET_HOSTNAME=openremotetrx" in config and "stage-openremotetrx" in config
    assert "FIRST_USER_PASS" not in config and "PUBKEY" not in config      # aucun compte ni clé dans l'image


def test_both_images_come_from_one_build_desktop_on_top_of_the_lite_station():
    full = bpi.pi_gen_config("1.2.3").split("STAGE_LIST=")[1].strip().strip('"').split()
    assert full == ["stage0", "stage1", "stage2", "stage-openremotetrx", "stage3", "stage4",
                    "stage-openremotetrx-bureau"]
    lite = bpi.pi_gen_config("1.2.3", "lite").split("STAGE_LIST=")[1].strip().strip('"').split()
    assert lite == full[:4]
    script = bpi.wsl_build_script("image", "C:/dev/img")
    assert "touch stage2/SKIP_IMAGES stage4/SKIP_IMAGES" in script            # seulement nos deux images
    assert "touch stage2/SKIP_IMAGES\n" in bpi.wsl_build_script("image", "C:/dev/img", "lite")


def test_desktop_stage_opens_the_install_page_only_until_the_station_is_configured():
    stage = ROOT / "pi" / "stage-openremotetrx-bureau"
    assert 'IMG_SUFFIX="-openremotetrx-bureau"' in (stage / "EXPORT_IMAGE").read_text(encoding="utf-8")
    assert "copy_previous" in (stage / "prerun.sh").read_text(encoding="utf-8")
    page = (stage / "00-page" / "files" / "openremotetrx-page-installation").read_bytes()
    assert b"\r\n" not in page and page.startswith(b"#!/bin/bash")
    text = page.decode("utf-8")
    assert "/etc/trx-remote/station.toml" in text and "https://localhost:8443/" in text
    assert text.index("station.toml") < text.index("chromium")                # configurée : rien ne s'ouvre
    desktop = (stage / "00-page" / "files" / "openremotetrx-installation.desktop").read_text(encoding="utf-8")
    assert "Exec=/usr/local/bin/openremotetrx-page-installation" in desktop
    assert "/etc/xdg/autostart/" in (stage / "00-page" / "00-run.sh").read_text(encoding="utf-8")
    # pi-gen n'installe que rpi-chromium-mods : le navigateur lui-même vient de notre étape (première fabrication)
    assert "chromium" in (stage / "00-page" / "00-packages").read_text(encoding="utf-8").split()


def test_bundle_carries_config_stage_and_package(tmp_path):
    package = tmp_path / "trx-remote-debian-1.2.3.zip"
    package.write_bytes(b"PK")
    with tarfile.open(fileobj=io.BytesIO(bpi.bundle(package, "1.2.3"))) as tar:
        names = set(tar.getnames())
        assert {"config", "stage-openremotetrx/prerun.sh", "stage-openremotetrx/00-station/01-run-chroot.sh",
                "stage-openremotetrx/00-station/files/trx-remote-debian-1.2.3.zip"} <= names
        assert tar.getmember("stage-openremotetrx/prerun.sh").mode == 0o755
        assert {"stage-openremotetrx-bureau/prerun.sh", "stage-openremotetrx-bureau/EXPORT_IMAGE"} <= names
        page = "stage-openremotetrx-bureau/00-page/files/openremotetrx-page-installation"
        assert tar.getmember(page).mode == 0o755
        assert tar.getmember("stage-openremotetrx-bureau/EXPORT_IMAGE").mode == 0o644
        assert b"\r\n" not in tar.extractfile(page).read()


def test_build_machine_comes_from_local_settings_never_from_the_repository(tmp_path):
    with pytest.raises(SystemExit):
        bpi.load_settings(tmp_path / "absent.toml")
    path = tmp_path / "r.toml"
    for bad in ('host = "pas une adresse"', 'host = "a@b"\nworkdir = "/etc"', 'host = "a@b"\nworkdir = "../x"',
                'host = "a@b; rm -rf ~"'):
        path.write_text(bad + "\n", encoding="utf-8")
        with pytest.raises(SystemExit):
            bpi.load_settings(path)
    path.write_text('host = "bob@station.lan"\nworkdir = "image"\ncpus = 3\n', encoding="utf-8")
    assert bpi.load_settings(path) == {"host": "bob@station.lan", "workdir": "image", "cpus": 3,
                                       "wsl": "", "windows_dir": ""}
    for bad in ('wsl = "Debian; rm"\nwindows_dir = "C:/dev/x"', 'wsl = "Debian"\nwindows_dir = "/tmp"',
                'wsl = "Debian"', 'wsl = "Debian"\nwindows_dir = "C:/dev/../x"'):
        path.write_text('host = "chris@tour.lan"\n' + bad + "\n", encoding="utf-8")
        with pytest.raises(SystemExit):
            bpi.load_settings(path)
    path.write_text('host = "chris@tour.lan"\nwsl = "Debian"\nwindows_dir = "C:/dev/img"\n', encoding="utf-8")
    assert bpi.load_settings(path)["wsl"] == "Debian"
    assert ".pi-image.toml" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


def test_remote_build_refuses_while_the_station_transmits_and_limits_the_processors():
    script = bpi.remote_launch_script("image", 3)
    assert script.index("REFUS : une station") < script.index("build-docker.sh -c config")
    assert '["ptt"]["state"] != "RX"' in script and "--cpus=3" in script and "SKIP_IMAGES" in script


def test_wsl_build_refuses_while_the_windows_station_transmits_and_stays_attached():
    script = bpi.wsl_build_script("image", "C:/dev/img")
    assert "/mnt/c/ProgramData/trx-remote/run/gateway-status.json" in script     # station Windows vue de WSL
    assert script.index("REFUS : une station") < script.index("./build.sh -c config")
    assert "cp /mnt/c/dev/img/bundle.tar bundle.tar" in script
    assert "nohup" not in script and "sudo -n true" in script                   # au premier plan : WSL reste ouvert
    assert "test -n \"$(ls deploy/*.img.xz" in script                          # échec visible


def test_package_must_be_the_repository_version(tmp_path):
    other = tmp_path / "trx-remote-debian-0.1.0.zip"
    other.write_bytes(b"PK")
    with pytest.raises(SystemExit):
        bpi.choose_zip(other, "0.2.0")
    assert bpi.choose_zip(other, "0.1.0") == other
