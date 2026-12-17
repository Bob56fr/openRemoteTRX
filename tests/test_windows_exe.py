# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Installateur EXE pour Windows (installation express, lot E4a, étape 563 ; cahier § 7.1) : garde de l'installateur
(tests de panne : émission en cours, station qui ne s'arrête pas, poste qui reste en émission), Hamlib livré, script
Inno Setup et réglages de Windows."""
from __future__ import annotations

import ast
import asyncio
import re
import socket
import sys
import threading
from pathlib import Path

import pytest
from test_api import run

from trxstation.express import installguard as ig
from trxstation.hamlib import find_tool

ROOT = Path(__file__).resolve().parent.parent
ISS = (ROOT / "windows" / "exe" / "openRemoteTRX.iss").read_text(encoding="utf-8")
POST = ROOT / "windows" / "exe" / "post-install.ps1"
sys.path.insert(0, str(ROOT / "scripts"))
import build_windows_exe as bwe  # noqa: E402


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _settings(tmp_path, rig_port: int) -> ig.Settings:
    return ig.Settings(lock_port=_free_port(), state_dir=tmp_path / "state", rigctld_host="127.0.0.1",
                       rigctld_port=rig_port)


def _hold(port: int) -> socket.socket:
    """Verrou d'instance d'un superviseur « en marche »."""
    s = socket.socket()
    s.bind(("127.0.0.1", port))
    return s


# ---------------------------------------------------------------------------- garde de l'installateur

def test_guard_is_standalone_standard_library_only():
    """Lancé par un Python embarqué NU, quelle que soit la version installée : aucun module de la station."""
    tree = ast.parse((ROOT / "trxstation" / "express" / "installguard.py").read_text(encoding="utf-8"))
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert all(not isinstance(n, ast.ImportFrom) or n.level == 0 for n in ast.walk(tree))
    assert names <= set(sys.stdlib_module_names), names - set(sys.stdlib_module_names)


def test_guard_constants_follow_the_supervisor():
    from trxstation.config import Supervisor
    from trxstation.supervisor import main as supmain
    assert ig.STOP_REQUEST == supmain.STOP_REQUEST
    assert ig.DEFAULT_LOCK_PORT == Supervisor().instance_lock_port


def test_nothing_running_nothing_to_do(tmp_path):
    assert ig.guard(_settings(tmp_path, _free_port()), say=lambda _: None) == ig.OK
    assert not (tmp_path / "state").exists()


def test_refused_while_transmitting_and_nothing_is_stopped(tmp_path):
    async def scenario(fake):
        s = _settings(tmp_path, fake.port)
        lock = _hold(s.lock_port)
        try:
            fake.ptt = 1
            code = await asyncio.to_thread(ig.guard, s, say=lambda _: None)
        finally:
            lock.close()
        assert code == ig.TRANSMITTING
        assert not (s.state_dir / ig.STOP_REQUEST).exists() and fake.ptt == 1   # ni arrêt, ni coupure : on n'y touche pas
        assert "+\\set_cache 0" in fake.commands                                  # PTT relu sans cache
    run(scenario)


def test_running_station_is_asked_to_stop_and_the_guard_waits(tmp_path):
    async def scenario(fake):
        s = _settings(tmp_path, fake.port)
        lock = _hold(s.lock_port)

        def supervisor():                                   # superviseur : lit la demande, rend son verrou
            path = s.state_dir / ig.STOP_REQUEST
            for _ in range(200):
                if path.exists():
                    lock.close()
                    return
                threading.Event().wait(0.02)
        threading.Thread(target=supervisor, daemon=True).start()
        code = await asyncio.to_thread(ig.guard, s, say=lambda _: None, sleep=lambda t: threading.Event().wait(0.02))
        assert code == ig.OK and fake.ptt == 0
    run(scenario)


def test_station_that_does_not_stop_refuses_the_installation(tmp_path):
    s = _settings(tmp_path, _free_port())
    lock = _hold(s.lock_port)
    now = [0.0]

    def sleep(t):
        now[0] += t
    try:
        code = ig.guard(s, stop_wait_s=3, sleep=sleep, clock=lambda: now[0], say=lambda _: None)
    finally:
        lock.close()
    assert code == ig.NO_STOP and (s.state_dir / ig.STOP_REQUEST).exists()


def test_orphan_rigctld_is_brought_back_to_receive(tmp_path):
    async def scenario(fake):
        fake.ptt = 1                                        # station tuée, rigctld orphelin, poste EN ÉMISSION
        code = await asyncio.to_thread(ig.guard, _settings(tmp_path, fake.port), say=lambda _: None)
        assert code == ig.OK and fake.ptt == 0
        assert "T 0" in " ".join(fake.commands)
    run(scenario)


def test_rig_that_stays_keyed_refuses_the_installation(tmp_path):
    async def scenario(fake):
        fake.ptt, fake.ignore_unkey = 1, True
        now = [0.0]

        def sleep(t):
            now[0] += t
        code = await asyncio.to_thread(ig.guard, _settings(tmp_path, fake.port), rx_wait_s=1, sleep=sleep,
                                       clock=lambda: now[0], say=lambda _: None)
        assert code == ig.STILL_KEYED
    run(scenario)


def test_unreadable_configuration_refuses(tmp_path, monkeypatch):
    monkeypatch.setenv("TRX_REMOTE_HOME", str(tmp_path))
    (tmp_path / "station.toml").write_text("[supervisor\n", encoding="utf-8")
    assert ig.main([]) == ig.CONFIG


def test_settings_read_from_station_toml(tmp_path, monkeypatch):
    monkeypatch.setenv("TRX_REMOTE_HOME", str(tmp_path))
    (tmp_path / "station.toml").write_text(
        '[supervisor]\ninstance_lock_port = 47999\nstate_dir = "D:/etat"\n[network]\nrigctld_port = 4600\n', encoding="utf-8")
    s = ig.load(None)
    assert (s.lock_port, s.state_dir, s.rigctld_port) == (47999, Path("D:/etat"), 4600)
    (tmp_path / "station.toml").unlink()
    assert ig.load(None).state_dir == tmp_path / "state"


# ---------------------------------------------------------------------------- Hamlib livré

def test_bundled_hamlib_comes_before_the_path(tmp_path):
    exe = tmp_path / "hamlib" / "bin" / "rigctld.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    found = find_tool("rigctld", "", env={}, which=lambda _: r"C:\autre\rigctld.exe", globber=lambda _: [],
                      platform="win32", bundled=tmp_path / "hamlib")
    assert found == str(exe)
    assert find_tool("rigctld", "", env={}, which=lambda _: "/usr/bin/rigctld", globber=lambda _: [],
                     platform="linux", bundled=tmp_path / "hamlib") == "/usr/bin/rigctld"


def test_hamlib_release_is_read_from_its_sha256sum_file():
    sums = ("952fa06edff5c56f5f6b20684cede6e2ea6de4be6cb5b961a076dd5f1191c3b6  hamlib-w64-4.8.0.exe\n"
            "8553bc6c5c6032e8debf99c017e98f58fed7e07e7c25d04815dc3e8bbe3304c7  hamlib-w64-4.8.0.zip\n")
    pages = {bwe.HAMLIB_API: '{"tag_name": "4.8.0"}', bwe.HAMLIB_SUMS.format(v="4.8.0"): sums}
    assert bwe.latest_hamlib(pages.__getitem__) == ("4.8.0", "8553bc6c5c6032e8debf99c017e98f58fed7e07e7c25d04815dc3e8bbe3304c7")
    said = []
    assert bwe.choose_hamlib(pages.__getitem__, said.append)[0] == "4.8.0" and "fige encore" in said[0]

    def offline(url):
        raise OSError("pas de réseau")
    assert bwe.choose_hamlib(offline, said.append) == (bwe.HAMLIB_W64_VERSION, bwe.HAMLIB_W64_SHA256)
    with pytest.raises(bwe.HamlibLookupError):
        bwe.parse_sums(sums, "4.7.9")


# ---------------------------------------------------------------------------- script Inno Setup, réglages de Windows

def test_every_custom_message_exists_in_the_five_languages():
    rows = re.findall(r"^(french|english|german|spanish|brazilianportuguese)\.(\w+)=", ISS, re.M)
    keys = {k for _, k in rows}
    for key in keys:
        assert {lang for lang, k in rows if k == key} == {"french", "english", "german", "spanish", "brazilianportuguese"}, key
    used = set(re.findall(r"\{cm:(\w+)\}", ISS)) | set(re.findall(r"CustomMessage\('(\w+)'\)", ISS))
    assert used <= keys and used, used - keys


def test_guard_runs_before_any_file_is_replaced_and_before_uninstall():
    code = ISS[ISS.index("[Code]"):]
    prepare = code[code.index("function PrepareToInstall"):code.index("function InitializeUninstall")]
    assert "ExtractTemporaryFiles('{app}\\guard\\*')" in prepare and "RunGuard(" in prepare
    assert "Result := GuardMessage(Code)" in prepare                     # code ≠ 0 = installation arrêtée
    uninstall = code[code.index("function InitializeUninstall"):]
    assert "RunGuard(" in uninstall and "Result := False" in uninstall
    for name in ("TRANSMITTING", "NO_STOP", "KEYED"):
        attr = {"KEYED": "STILL_KEYED"}.get(name, name)
        assert re.search(rf"GUARD_{name} = {getattr(ig, attr)};", code), name


def test_windows_settings_match_the_zip_installer():
    post = POST.read_bytes()
    assert post.startswith(b"\xef\xbb\xbf")                                # PowerShell 5.1 : accents lus en UTF-8
    text = post.decode("utf-8")
    zipped = (ROOT / "windows" / "installer.ps1").read_text(encoding="utf-8-sig")
    for line in ('$TaskName = "TRX distant"', '$StatsTaskName = "TRX distant - statistiques"',
                 '$FirewallGroup = "TRX distant"'):
        assert line in text and line in zipped
    assert "-Profile Private" in text and "-Profile Public" not in text and "Profile Any" not in text
    assert '/TN ""TRX distant""' in ISS and "--express --page --navigateur" in ISS


@pytest.mark.parametrize("name", ["installer.ps1", "exe/post-install.ps1"])
def test_data_folder_rights_never_strip_existing_files(name):
    """Essai de l'étape 564 : « icacls /inheritance:r … /T » laisse les fichiers déjà là SANS aucun droit (liste vide) :
    droits posés sur le dossier seul, par le SID du compte, puis contenu remis en héritage."""
    text = (ROOT / "windows" / name).read_text(encoding="utf-8-sig")
    lines = [line for line in text.splitlines() if line.strip().startswith("& icacls")]
    assert lines and not any("/inheritance:r" in line and "/T" in line for line in lines)
    assert any("/reset /T" in line for line in lines)
    assert "GetCurrent().User.Value" in text and "${me}:(OI)" not in text
    if name.startswith("exe"):                       # journal ouvert APRÈS les droits (sinon fichier verrouillé, illisible)
        body = text[text.index("$me = "):]
        assert body.index("/reset /T") < body.index("Start-Transcript")


def test_programs_holding_files_are_closed_only_after_the_guard():
    assert "CloseApplications=force" in ISS and "RestartApplications=no" in ISS


def test_commands_in_the_path_are_the_same_as_the_zip():
    """Étape 566 : un relais .cmd par commande tapée par l'opérateur, comme $Commands de installer.ps1 (zip)."""
    zipped = (ROOT / "windows" / "installer.ps1").read_text(encoding="utf-8-sig")
    listed = re.search(r'^\$Commands = @\(([^)]*)\)', zipped, re.MULTILINE).group(1)
    assert set(bwe.commands(ROOT)) == set(re.findall(r'"([a-z0-9-]+)"', listed))
    assert not set(bwe.NOT_COMMANDS) & set(bwe.commands(ROOT))


def test_relay_runs_the_entry_point_with_its_name(tmp_path):
    import subprocess
    text = bwe.relay("trx-setup", bwe.commands(ROOT)["trx-setup"])
    text.encode("ascii")                                                   # chemin relatif, pur ASCII
    assert text.startswith("@echo off\r\n") and '"%~dp0..\\python\\python.exe" -c "' in text and text.endswith('%*\r\n')
    code = re.search(r'-c "([^"]+)"', text).group(1)
    done = subprocess.run([sys.executable, "-c", code, "--help"], capture_output=True, text=True, timeout=120,
                          cwd=ROOT, encoding="utf-8", errors="replace")
    assert done.returncode == 0 and "trx-setup" in done.stdout
    with pytest.raises(SystemExit):
        bwe.relay("trx-x", "trxstation.console:main;import os")             # jamais de code glissé dans un relais


def test_bin_folder_is_installed_put_in_the_path_and_removed():
    text = POST.read_text(encoding="utf-8-sig")
    assert 'Source: "{#Stage}\\bin\\*"; DestDir: "{app}\\bin"' in ISS and 'Name: "{app}\\bin"' in ISS
    assert "ChangesEnvironment=yes" in ISS
    assert "LocalMachine" in text and "DoNotExpandEnvironmentNames" in text and "ExpandString" in text
    remove = text[text.index("function Remove-Station"):text.index("if ($Uninstall)")]
    assert "Without-BinDir" in remove and "Set-MachinePath" in remove     # retiré à la désinstallation
    assert "[Environment]::SetEnvironmentVariable(\"Path\"" not in text    # REG_EXPAND_SZ jamais perdu
