# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Réglages ALSA de la carte son du poste (lot N1 des modes numériques ; piège du 2026-12-28) : sorties d'`amixer`
RELEVÉES sur minix-bzh (puce C-Media de l'IC-7300MK2, carte HDA Intel du PC)."""
from types import SimpleNamespace

from trxstation import mixercheck as m

CMEDIA = """numid=3,iface=MIXER,name='Mic Playback Switch'
  ; type=BOOLEAN,access=rw------,values=1
  : values=off
numid=4,iface=MIXER,name='Mic Playback Volume'
  ; type=INTEGER,access=rw---R--,values=1,min=0,max=31,step=0
  : values=16
  | dBminmax-min=-23.00dB,max=8.00dB
numid=7,iface=MIXER,name='Mic Capture Switch'
  ; type=BOOLEAN,access=rw------,values=1
  : values=on
numid=8,iface=MIXER,name='Mic Capture Volume'
  ; type=INTEGER,access=rw---R--,values=1,min=0,max=35,step=0
  : values={gain}
  | dBminmax-min=-12.00dB,max=23.00dB
numid=9,iface=MIXER,name='Auto Gain Control'
  ; type=BOOLEAN,access=rw------,values=1
  : values={agc}
numid=2,iface=PCM,name='Capture Channel Map'
  ; type=INTEGER,access=r--v-R--,values=1,min=0,max=36,step=0
  : values=2
  | container
    | chmap-fixed=MONO
"""
HDA = """numid=6,iface=MIXER,name='Capture Volume'
  ; type=INTEGER,access=rw---R--,values=2,min=0,max=63,step=0
  : values=39,39
  | dBscale-min=-17.25dB,step=0.75dB,mute=0
numid=42,iface=MIXER,name='Digital Capture Volume'
  ; type=INTEGER,access=rw---RW-,values=2,min=0,max=120,step=0
  : values=60,60
  | dBscale-min=-30.00dB,step=0.50dB,mute=0
"""
ARECORD = ("**** List of CAPTURE Hardware Devices ****\n"
           "card 0: PCH [HDA Intel PCH], device 0: ALC269VC Analog [ALC269VC Analog]\n"
           "card 1: Device [USB Audio Device], device 0: USB Audio [USB Audio]\n")


def test_the_factory_state_of_the_rig_chip_is_reported():
    found = {f.kind: f for f in m.analyse(CMEDIA.format(gain=35, agc="on"))}
    assert set(found) == {"agc_on", "gain_max"}
    assert found["agc_on"].numid == 9
    g = found["gain_max"]
    assert (g.numid, g.gain_db, g.value, g.target_db) == (8, 23.0, 30, 18.0)        # +18 dB : la correction de minix


def test_the_corrected_chip_is_fine():
    found = m.analyse(CMEDIA.format(gain=30, agc="off"))
    assert [(f.kind, f.gain_db) for f in found] == [("gain_ok", 18.0)]


def test_db_scale_cards_and_analog_gain_first():
    c = m.capture_gain(m.parse_contents(HDA))
    assert c.name == "Capture Volume" and c.db(39) == -17.25 + 0.75 * 39
    assert [f.kind for f in m.analyse(HDA)] == ["gain_ok"]
    assert m.analyse("") == [] and m.analyse("n'importe quoi\n") == []


def test_card_is_found_by_name_not_by_portaudio_number():
    assert m.card_index("USB Audio Device: - (hw:0,0)", ARECORD) == 1               # station.toml de minix-bzh
    assert m.card_index("plughw:CARD=Device,DEV=0", ARECORD) == 1
    assert m.card_index("Autre: - (hw:3,0)", ARECORD) is None and m.card_index("", ARECORD) is None


def test_diagnostic_and_its_advice(tmp_path):
    from test_diagnostics import by_name, healthy
    from trxstation import diagnostics as d
    sysm, path = healthy(tmp_path)
    sysm.commands["arecord -l"] = (0, ARECORD.replace("USB Audio Device", "USB Audio CODEC"))
    sysm.commands["amixer -c 1 contents"] = (0, CMEDIA.format(gain=35, agc="on"))
    checks = [c for c in d.run_all(sysm, path) if c.name == "Réglages de la carte son du poste"]
    assert [c.status for c in checks] == [d.WARN, d.WARN]
    assert "amixer -c 1 cset numid=9 off" in checks[0].fix and "alsactl store" in checks[0].fix
    assert "amixer -c 1 cset numid=8 30" in checks[1].fix and "+23 dB" in checks[1].message
    sysm.commands["amixer -c 1 contents"] = (0, CMEDIA.format(gain=30, agc="off"))
    check = by_name(d.run_all(sysm, path), "Réglages de la carte son du poste")
    assert check.status == d.OK and "+18 dB" in check.message


def test_setup_wizard_shows_only_warnings(monkeypatch, capsys):
    from trxstation import diagnostics as d
    from trxstation import setup_wizard as w
    monkeypatch.setattr(w.sys, "platform", "linux")
    monkeypatch.setattr(d, "check_mixer", lambda sysm, cfg: [
        d.Check("s", "n", d.WARN, "gain au maximum", "amixer cset"), d.Check("s", "n", d.OK, "bon")])
    w.show_mixer_advice(SimpleNamespace())
    out = capsys.readouterr().out
    assert "gain au maximum" in out and "amixer cset" in out and "bon" not in out
