# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""FT8, lot W2 : encodeur (77 bits, CRC, LDPC, 79 tons, GFSK) comparé à gen_ft8 de ft8_lib."""
from __future__ import annotations

import shutil
import subprocess

import numpy as np
import pytest

from trxstation.ft8 import encode as enc
from trxstation.ft8 import signal as sig

# « message|octets de gen_ft8|79 tons de gen_ft8 », relevés avec trx-ft8-gen (ft8_lib) le 2026-12-28.
VECTORS = [
    "CQ F4AAA JN18|0000002046e035911b88|3140652000000001005225016210522520253140652237557506463650610602030302213140652",
    "CQ DX F4AAA JN18|000046f046e035911b88|3140652000001047505225016210522535553140652471165634020613335267143526743140652",
    "CQ 145 F4AAA JN18|0000094046e035911b88|3140652000000113005225016210522530353140652754664735742536344357727534713140652",
    "CQ POTA F4AAA|004feef046e0359fa448|3140652000577647505225016217455326163140652420573103660671715337650721063140652",
    "F4AAA K1ABC FN42|08dc06b04def1a8a1988|3140652031640046505476704606021537613140652707362313342625661577720732023140652",
    "K1ABC F4AAA -12|09bde35046e0359fa9c8|3140652032247523505225016217461427433140652254133347402513167536160262213140652",
    "F4AAA K1ABC R+05|08dc06b04def1abfae08|3140652031640046505476704627464024533140652123546267104062203034374327133140652",
    "K1ABC F4AAA RRR|09bde35046e0359fa488|3140652032247523505225016217455526113140652466370515530564226612544147233140652",
    "F4AAA K1ABC RR73|08dc06b04def1a9fa4c8|3140652031640046505476704617455426213140652442701575354077341700274661633140652",
    "K1ABC F4AAA 73|09bde35046e0359fa508|3140652032247523505225016217456033113140652716572525462335247161262471503140652",
    "F4AAA/P K1ABC JN18|08dc06b84def1a911b90|3140652031640046405476704610522551563140652312071260436636656004270214713140652",
    "K1ABC/R F4AAA JN18|09bde35846e035911b88|3140652032247523405225016210522535323140652333626544143511543263133771703140652",
    "QRZ F4AAA IN88|0000001046e0358f6b08|3140652000000000505225016207662025743140652723153043563367370507127655763140652",
    "DE F4AAA|0000000046e0359fa448|3140652000000000005225016217455322003140652035525243671363003264115105123140652",
    "3DA0XYZ F4AAA|2374c23046e0359fa448|3140652104732031505225016217455335673140652121775372207002207403334256533140652",
    "TNX BOB 73 GL|63edcee2a4ae07f50000|3140652207447147063336401773500017703140652646427306546072440503670130533140652",
    "F4AAA K1ABC|08dc06b04def1a9fa448|3140652031640046505476704617455320213140652423024004510055465062732643703140652",

]


@pytest.mark.parametrize("line", VECTORS)
def test_payload_and_tones_match_gen_ft8(line):
    message, packed, tones = line.split("|")
    assert enc.payload_bytes(message).hex() == packed
    assert "".join(str(t) for t in enc.tones(message)) == tones


def test_lower_case_and_spaces_are_normalized():
    assert enc.tones("  cq   f4aaa jn18 ") == enc.tones("CQ F4AAA JN18")


def test_free_text_layout_and_limits():
    p = enc.pack77("TNX BOB 73 GL")
    assert p & 0x3F == 0                                  # i3.n3 = 0.0
    assert enc.kind("TNX BOB 73 GL") == "free"
    assert enc.kind("F4AAA K1ABC -12") == "standard"
    with pytest.raises(enc.MessageError):
        enc.pack77("ABCDEFGHIJKLMN")                       # 14 caractères
    with pytest.raises(enc.MessageError):
        enc.pack77("CAFÉ")
    with pytest.raises(enc.MessageError):
        enc.pack77("")
    with pytest.raises(enc.MessageError):
        enc.pack77("TNX BOB 73 GL", free=False)


@pytest.mark.parametrize("call,ok", [("F4AAA", True), ("K1ABC", True), ("F4AAA/P", True), ("3DA0XYZ", True),
                                     ("PJ4/K1ABC", False), ("TOOLONGCALL", False), ("F4", False), ("", False),
                                     ("HELLO", False)])
def test_standard_calls(call, ok):
    assert enc.is_standard_call(call) is ok


@pytest.mark.parametrize("message", ["F4AAA K1ABC -31", "F4AAA K1ABC +50", "F4AAA K1ABC R-31"])
def test_reports_out_of_range_are_never_sent_as_reports(message):
    with pytest.raises(enc.MessageError):
        enc.pack77(message, free=False)


def test_crc_is_checked_by_the_decoder_layout():
    # La CRC occupe les bits 77 à 90 du mot de code : un bit changé dans le message la change.
    a = enc.codeword(enc.pack77("CQ F4AAA JN18"))
    b = enc.codeword(enc.pack77("CQ F4AAA JN18") ^ 1)
    assert (a >> 83) & 0x3FFF != (b >> 83) & 0x3FFF


def test_waveform_length_level_and_spectrum():
    x = enc.signal("CQ F4AAA JN18", 1500.0, rate=48000)
    assert x.dtype == np.float32
    assert len(x) == 79 * 7680                            # 12,64 s à 48 kHz
    assert 0.99 < float(np.max(np.abs(x))) <= 1.0
    spec = np.abs(np.fft.rfft(x))
    f = np.fft.rfftfreq(len(x), 1 / 48000)
    band = spec[(f > 1490) & (f < 1500 + 7 * 6.25 + 10)].sum()
    assert band / spec.sum() > 0.97                       # presque tout le signal dans 60 Hz (GFSK)
    assert x[0] == 0.0 and abs(x[-1]) < 1e-3              # rampes : pas de clic


@pytest.mark.parametrize("f0", [0.0, -5.0, 23900.0])
def test_bad_audio_frequency_refused(f0):
    with pytest.raises(ValueError):
        enc.signal("CQ F4AAA JN18", f0)


DECODER = shutil.which("trx-ft8-decode")


@pytest.mark.skipif(DECODER is None, reason="trx-ft8-decode absent")
@pytest.mark.parametrize("message", ["CQ F4AAA JN18", "K1ABC F4AAA R-07", "TNX BOB 73 GL"])
def test_round_trip_through_ft8_lib_decoder(tmp_path, message):
    x = np.zeros(15 * sig.RATE, dtype=np.float32)
    y = enc.signal(message, 1200.0, rate=sig.RATE) * 0.3
    start = int(0.5 * sig.RATE)
    x[start:start + len(y)] = y
    path = tmp_path / "s.wav"
    sig.write_wav(path, x)
    out = subprocess.run([DECODER, str(path)], capture_output=True, text=True, timeout=30).stdout
    assert message in out
