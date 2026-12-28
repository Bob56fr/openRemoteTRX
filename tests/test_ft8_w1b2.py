# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""FT8, lot W1b-2 (étape 591, docs/ft8-cahier-des-charges.md § 18) : mode numérique tiré de la fiche technique du
poste, `[cw] data_mode` vide = mode numérique de la station, synchronisation de l'heure du système, jt9 dans les
dossiers de WSJT-X sous Windows, SNR estimé sur le bruit voisin, menu 5.8 « Modes numériques » de la console."""
from __future__ import annotations

import asyncio
import math
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest

from trxstation import config as cfgmod
from trxstation import rigspec, timesync
from trxstation.ft8 import decoders
from trxstation.ft8 import signal as sig


# --------------------------------------------------------------------------- fiche technique
def test_every_sheet_gives_a_digital_mode():
    assert rigspec.load(0).digital.mode == "PKTUSB"
    assert rigspec.load(1).digital == rigspec.Digital()                   # modèle factice : fiche générique
    for model in (3073, 3085, 3094):
        assert rigspec.load(model).digital.mode == "PKTUSB"
    for model in (1040, 1042, 1044):                                       # Yaesu : USB, à relever
        assert rigspec.load(model).digital.mode == "USB" and rigspec.load(model).digital.verified is False
    assert rigspec.load(3094).digital.verified is True                     # FT8 reçu sur minix-bzh


def test_digital_mode_of_a_sheet_is_checked_and_sent_to_clients():
    text = (rigspec.FOLDER / "generic.toml").read_text(encoding="utf-8")
    with pytest.raises(rigspec.RigSpecError):
        rigspec.parse(text.replace('mode = "PKTUSB"', 'mode = "pkt usb"'))
    with pytest.raises(rigspec.RigSpecError):
        rigspec.parse(text.replace('verified = false\n\n[timing]', 'verified = false\n\n[timing]').replace(
            "[digital]", "[digital]\nbidule = 1"))
    assert rigspec.load(3094).to_dict()["digital"] == {"mode": "PKTUSB", "verified": True}


# --------------------------------------------------------------------------- station.toml
def _cfg(model=1, tx_modes=None):
    from trxstation.setup_wizard import dummy_config
    cfg = dummy_config()
    cfg.rig.model = model
    if model != cfgmod.DUMMY_MODEL:
        cfg.rig.port = "/dev/ttyUSB0"
    if tx_modes is not None:
        cfg.rig.tx_modes = tx_modes
    return cfg


def test_empty_digital_mode_follows_the_sheet_and_an_explicit_one_wins():
    assert cfgmod.digital_mode(_cfg(1)) == "PKTUSB"
    assert cfgmod.digital_mode(_cfg(1042)) == "USB"
    assert cfgmod.digital_mode(_cfg(3094)) == "PKTUSB"
    cfg = _cfg(1042)
    cfg.digital.mode = "pktusb"
    assert cfgmod.digital_mode(cfg) == "PKTUSB"


def test_empty_cw_data_mode_follows_the_digital_mode():
    assert cfgmod.Cw().data_mode == ""
    cfg = _cfg(1042)
    assert cfgmod.cw_data_mode(cfg) == "USB"
    cfg.digital.mode = "PKTUSB"
    assert cfgmod.cw_data_mode(cfg) == "PKTUSB"
    cfg.cw.data_mode = "USB"
    assert cfgmod.cw_data_mode(cfg) == "USB"


def test_resolved_modes_are_checked_against_tx_modes_only_when_used():
    cfg = _cfg(1042, tx_modes=["PKTUSB", "LSB"])                           # USB de la fiche absent de tx_modes
    assert cfgmod.validate(cfg) == []                                      # ni FT8 ni CW : rien à reprocher
    cfg.ft8.enabled = True
    assert any("USB" in p for p in cfgmod.validate(cfg))
    cfg.digital.mode = "PKTUSB"
    assert cfgmod.validate(cfg) == []
    cfg.ft8.enabled = False
    cfg.digital.mode = ""
    cfg.cw.enabled = True
    assert any("data_mode" in p for p in cfgmod.validate(cfg))           # CW : mode résolu (USB) refusé
    cfg.cw.data_mode = "PKTUSB"
    assert cfgmod.validate(cfg) == []
    cfg.cw.data_mode = "PKT USB"
    assert any("data_mode" in p for p in cfgmod.validate(cfg))


def test_cw_refuses_a_rig_outside_the_digital_mode_when_data_mode_is_empty(tmp_path):
    """Panne : `[cw] data_mode` vide, mode numérique de la station = USB, poste en PKTUSB : armement refusé (cw_mode),
    rien n'émet, le mode du poste n'est pas touché ; poste mis en USB par une commande de l'opérateur : la CW s'arme."""
    from test_api import connect, run, station
    from test_cw_gateway import armed, bench, prepare, unkeyed

    async def scenario(fake):
        prepare(fake, mode="PKTUSB")
        async with station(fake) as st:
            st.ctrl.config.digital.mode = "USB"
            b = bench(st, tmp_path, data_mode="")
            phone = await connect(st, "phone", cw=b.keyer)
            assert phone.of_type("hello")[0]["cw"]["mode"] == "USB"
            r = await armed(st, b, phone)
            assert not r["ok"] and r["reason"] == "cw_mode" and fake.mode == "PKTUSB" and fake.ptt == 0
            await st.ctrl.set_mode("USB", 0)              # « Passer en USB » : commande de mode de l'opérateur
            r = await armed(st, b, phone, ident=2)
            assert r["ok"], r
            await phone.say(cmd="stop", id=3)
            await unkeyed(st, fake)
    run(scenario)


# --------------------------------------------------------------------------- heure du système
def _proc(out="", code=0):
    return subprocess.CompletedProcess([], code, stdout=out, stderr="")


CHRONY = """Reference ID    : C0A80101 (192.168.1.1)
Stratum         : 3
System time     : 0.000123456 seconds slow of NTP time
Leap status     : Normal
"""


def test_chrony_gives_the_offset_and_the_sync():
    got = timesync.system_sync(platform="linux", run=lambda a: _proc(CHRONY), which=lambda n: "/usr/bin/" + n)
    assert got["synced"] is True and got["tool"] == "chronyc" and got["offset_s"] == pytest.approx(0.0, abs=1e-3)
    fast = CHRONY.replace("0.000123456 seconds slow", "1.5 seconds fast").replace("Normal", "Not synchronised")
    got = timesync.system_sync(platform="linux", run=lambda a: _proc(fast), which=lambda n: "/usr/bin/" + n)
    assert got == {"synced": False, "offset_s": 1.5, "tool": "chronyc"}


def test_timedatectl_when_chrony_is_absent():
    answers = {"yes\n": True, "no\n": False}
    for out, synced in answers.items():
        got = timesync.system_sync(platform="linux", run=lambda a, out=out: _proc(out),
                                   which=lambda n: "/usr/bin/timedatectl" if n == "timedatectl" else None)
        assert got == {"synced": synced, "offset_s": None, "tool": "timedatectl"}
    assert timesync.system_sync(platform="linux", run=lambda a: _proc("?"), which=lambda n: None) == timesync.unknown()


def test_windows_time_service():
    win = lambda out, code=0: timesync.system_sync(platform="win32", run=lambda a: _proc(out, code))   # noqa: E731
    assert win("time.windows.com,0x9\n") == {"synced": True, "offset_s": None, "tool": "w32tm"}
    assert win("Local CMOS Clock\n")["synced"] is False
    assert win("Free-running System Clock\n")["synced"] is False
    assert win("", 1)["synced"] is False                                   # service de temps arrêté


def test_a_broken_tool_never_raises():
    def boom(args):
        raise subprocess.TimeoutExpired(args, 5)
    assert timesync.system_sync(platform="linux", run=boom, which=lambda n: "/x") == timesync.unknown()
    assert timesync.system_sync(platform="win32", run=boom) == timesync.unknown()


def _service(reader, clock_max=1.0):
    from trxstation.ft8.service import Ft8Service
    now = {"t": 0.0}
    svc = Ft8Service(SimpleNamespace(second_pass="off", second_pass_budget_s=2.0, jt9_depth=0, clock_max_s=clock_max,
                                     frequencies=[], ft8lib_path="x", jt9_path="jt9"),
                     "PKTUSB", None, None, None, ".", monotonic=lambda: now["t"], resolve=lambda p: None,
                     sync_reader=reader)
    return svc, now


def test_an_unsynchronised_system_makes_the_clock_orange_at_best():
    calls = []

    def reader():
        calls.append(1)
        return {"synced": False, "offset_s": None, "tool": "timedatectl"}
    svc, now = _service(reader)
    changed = []
    svc.state_changed = lambda: changed.append(1)
    asyncio.run(svc.refresh_sync())
    assert svc.clock_state()["level"] == "orange" and svc.clock_state()["system"]["synced"] is False
    assert changed == [1]
    svc._dts.append([0.1] * 6)                                             # mesuré vert : orange quand même
    assert svc.clock_state()["level"] == "orange"
    svc._dts.clear()
    svc._dts.append([1.6] * 6)                                             # mesuré rouge : reste rouge
    assert svc.clock_state()["level"] == "red"
    now["t"] = 30.0
    asyncio.run(svc.refresh_sync())
    assert len(calls) == 1                                                 # relu au plus chaque minute
    now["t"] = 61.0
    asyncio.run(svc.refresh_sync())
    assert len(calls) == 2 and changed == [1]                              # même réponse : pas de renvoi de l'état


def test_a_synchronised_system_keeps_the_measured_level():
    svc, _ = _service(lambda: {"synced": True, "offset_s": 0.001, "tool": "chronyc"})
    asyncio.run(svc.refresh_sync())
    assert svc.clock_state()["level"] == "unknown"
    svc._dts.append([0.05] * 6)
    assert svc.clock_state()["level"] == "green"
    assert svc.snapshot()["clock"]["system"] == {"synced": True, "offset_s": 0.001, "tool": "chronyc"}


def test_a_failing_reader_is_unknown():
    def boom():
        raise RuntimeError("x")
    svc, _ = _service(boom)
    asyncio.run(svc.refresh_sync())
    assert svc.clock_state()["system"] == timesync.unknown()


# --------------------------------------------------------------------------- jt9 sous Windows
def test_jt9_is_found_in_the_wsjtx_folder_on_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(decoders.shutil, "which", lambda name: None)
    folder = tmp_path / "WSJT" / "wsjtx" / "bin"
    folder.mkdir(parents=True)
    (folder / "jt9.exe").write_bytes(b"")
    empty = tmp_path / "vide"
    empty.mkdir()
    found = decoders.resolve_program("jt9", empty, platform="win32", extra_dirs=[folder])
    assert found == str(folder / "jt9.exe")
    assert decoders.resolve_program("trx-ft8-decode", empty, platform="win32", extra_dirs=[folder]) is None
    assert decoders.resolve_program("jt9", empty, platform="linux", extra_dirs=[folder]) is None


def test_usual_wsjtx_folders():
    dirs = [str(d).replace("\\", "/") for d in decoders.wsjtx_dirs({"ProgramFiles": "C:/Program Files"})]
    assert "C:/WSJT/wsjtx/bin" in dirs and "C:/Program Files/wsjtx/bin" in dirs


# --------------------------------------------------------------------------- SNR au bord du filtre
def _fsk(freq, start_s, rng):
    n = int(sig.SYMBOL_S * sig.RATE)
    tones = rng.integers(0, 8, 79)
    f = np.repeat(freq + tones * sig.TONE_HZ, n)
    wave_ = np.sin(2 * np.pi * np.cumsum(f) / sig.RATE)
    x = np.zeros(sig.SLOT_SAMPLES)
    i = int(start_s * sig.RATE)
    x[i:i + len(wave_)] = wave_
    return x


def test_snr_near_the_edge_of_the_rig_filter_is_measured_on_the_nearby_noise():
    """Essai réel du 2026-12-27 : messages au-dessus de 2,6 kHz notés -40 dB (bruit pris sur toute la bande, plus
    fort que le bruit atténué du bord du filtre)."""
    rng = np.random.default_rng(5)
    noise = rng.normal(0, 0.01, sig.SLOT_SAMPLES)
    spectrum = np.fft.rfft(noise)
    hz = np.fft.rfftfreq(sig.SLOT_SAMPLES, 1 / sig.RATE)
    spectrum[hz > 2550] *= 0.1                                             # bord du filtre : bruit 20 dB plus bas
    noise = np.fft.irfft(spectrum, sig.SLOT_SAMPLES)
    local_var = 0.01 ** 2 * 0.01
    x = _fsk(2750.0, 0.6, rng)
    x *= math.sqrt(sig.signal_power_for(-10.0, local_var) / np.mean(x[x != 0] ** 2))
    est = sig.estimate_snr(x + noise, 2750.0, 0.1)
    assert est is not None and abs(est - (-10.0)) < 3.0


def test_snr_without_a_signal_is_unknown_rather_than_a_floor():
    x = np.random.default_rng(2).normal(0, 0.01, sig.SLOT_SAMPLES)
    est = sig.estimate_snr(x, 1500.0, 0.0)
    assert est is None or est > -40


# --------------------------------------------------------------------------- menu 5.8 de la console
def _console_config(tmp_path, model=3094):
    from test_console_tools import write_config
    path = write_config(tmp_path)
    cfg, _ = cfgmod.load_unchecked(path)
    cfg.rig.model = model
    if model != cfgmod.DUMMY_MODEL:
        cfg.rig.port = "/dev/ttyUSB0"
    path.write_text(cfgmod.render_toml(cfg), encoding="utf-8")
    return path


def test_menu_5_8_is_at_the_end_of_the_features_theme():
    from trxstation.console import menu_level, menu_number
    assert menu_number("digital_modes") == "5.8" and menu_level("digital_modes") == "normal"


def _patch(monkeypatch, status=None, sync=None):
    from trxstation.console import Console
    monkeypatch.setattr(Console, "_gateway_status", lambda self: status)
    monkeypatch.setattr(timesync, "system_sync", lambda: sync or {"synced": True, "offset_s": None,
                                                                   "tool": "timedatectl"})
    monkeypatch.setattr(decoders, "resolve_program", lambda path, *a, **k: None)


def test_menu_5_8_shows_the_mode_the_input_and_the_clock(tmp_path, monkeypatch):
    from test_console_tools import make
    _console_config(tmp_path)
    status = SimpleNamespace(rig_settings={"items": [{"id": "data_mod", "label": "DATA MOD", "current": "MIC"}]})
    _patch(monkeypatch, status, {"synced": False, "offset_s": None, "tool": "timedatectl"})
    con, fake, out = make(tmp_path, answers=[""])
    con.digital_modes()
    text = "\n".join(out)
    assert "Mode du poste en numérique : PKTUSB (d'après la fiche du poste)" in text
    assert "essayé sur un vrai poste" in text
    assert "DATA MOD : MIC (pour la station : USB)" in text and "ATTENTION : DATA MOD n'est pas sur USB" in text
    assert "NON synchronisée (timedatectl)" in text
    assert "FT8 : hors service" in text and "introuvable" in text
    assert fake.admin_commands() == []


def test_menu_5_8_sets_the_mode_and_enables_ft8(tmp_path, monkeypatch):
    from test_console_tools import make
    path = _console_config(tmp_path)
    _patch(monkeypatch)
    con, fake, out = make(tmp_path, answers=["1", "usb", "o", "2", "o", "o", ""])
    con.digital_modes()
    cfg = cfgmod.load(path)
    assert cfg.digital.mode == "USB" and cfg.ft8.enabled is True, "\n".join(out)
    assert "décodeur ft8_lib est introuvable" in "\n".join(out)


def test_menu_5_8_back_to_the_sheet_frequencies_and_refusals(tmp_path, monkeypatch):
    from test_console_tools import make
    path = _console_config(tmp_path)
    cfg = cfgmod.load(path)
    cfg.digital.mode = "USB"
    path.write_text(cfgmod.render_toml(cfg), encoding="utf-8")
    _patch(monkeypatch)
    con, fake, out = make(tmp_path, answers=["1", "-", "o", "6", "7.074 14.074", "o", "5", "3", "1", "FM", "10", ""])
    con.digital_modes()
    cfg = cfgmod.load(path)
    assert cfg.digital.mode == "" and cfg.ft8.frequencies == [7_074_000, 14_074_000]
    text = "\n".join(out)
    assert "Valeur refusée : de 0,2 à 1 s." in text and "Mode refusé" in text and "Choix inconnu." in text


# --------------------------------------------------------------------------- station.toml réécrit par la console
def test_every_section_survives_the_standard_rewrite():
    """Défaut trouvé à l'étape 591 : render_toml n'écrivait ni [cw], ni [sqlvox], ni [sstv], ni [digital], ni [ft8] ;
    tout enregistrement par un menu de la console (comptes, réglages) les effaçait (sur minix-bzh, le compte d'essai
    créé au menu 4.3 a effacé `[ft8] enabled = true`)."""
    import dataclasses
    import tomllib
    from trxstation.setup_wizard import dummy_config
    cfg = dummy_config()
    cfg.cw.enabled, cfg.cw.data_mode, cfg.cw.tone_hz = True, "PKTUSB", 650.0
    cfg.sqlvox.bench, cfg.sqlvox.bench_max = True, 70
    cfg.sstv.rx_watch, cfg.sstv.gallery_max = True, 42
    cfg.digital.mode = "USB"
    cfg.ft8.enabled, cfg.ft8.jt9_depth, cfg.ft8.frequencies = True, 2, [7_074_000, 14_074_000]
    text = cfgmod.render_toml(cfg)
    back = cfgmod.from_dict(tomllib.loads(text))
    for f in dataclasses.fields(cfg):
        assert getattr(back, f.name) == getattr(cfg, f.name), f.name
    for name in ("cw", "sqlvox", "sstv", "digital", "ft8", "cluster", "freedv", "sdr", "journal"):
        assert f"\n[{name}]" in text, name
