# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""FT8, lot W1a : lecture des décodeurs, lancement (faux programmes), son à 12 kHz, SNR estimé, banc."""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from trxstation.ft8 import bench
from trxstation.ft8 import decoders as dec
from trxstation.ft8 import signal as sig

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------------------------------- lecture des sorties
def test_ft8lib_line_gives_wsjtx_dt_and_no_snr():
    d = dec.parse_line("000000 +17.0 +1.36 1234 ~  CQ F4AAA JN18", dec.FT8LIB)
    assert d == dec.Decode("CQ F4AAA JN18", 1234.0, round(1.36 - dec.FT8LIB_DT_OFFSET_S, 2), None, dec.FT8LIB)


def test_jt9_line_with_padding_and_flags():
    d = dec.parse_line("120000  42  0.7 1234 ~  CQ F4AAA JN18                           ", dec.JT9)
    assert (d.message, d.snr_db, d.dt_s, d.freq_hz, d.flag) == ("CQ F4AAA JN18", 42.0, 0.7, 1234.0, "")
    d = dec.parse_line("120000 -21 -0.3 2210 ~  F4AAA EA3XYZ -12              a2", dec.JT9)
    assert (d.message, d.snr_db, d.dt_s, d.flag) == ("F4AAA EA3XYZ -12", -21.0, -0.3, "a2")
    d = dec.parse_line("120000 -23  0.1  880 ~  G4ABC ON5BB RR73                ?", dec.JT9)
    assert (d.message, d.flag) == ("G4ABC ON5BB RR73", "?")


@pytest.mark.parametrize("line", ["<DecodeFinished>   0   1        0", "", "Sample rate 12000 Hz",
                                  "000000 +05.0 +0.50 1000 ~  Error [3] while unpacking!"])
def test_other_lines_are_ignored(line):
    assert dec.parse_line(line, dec.FT8LIB) is None
    assert dec.parse_line(line, dec.JT9) is None


def test_commands():
    wd = Path("w")
    assert dec.command(dec.FT8LIB, ("p",), Path("a.wav"), wd) == ["p", "a.wav"]
    cmd = dec.command(dec.JT9, ("jt9",), wd / dec.JT9_WAV_NAME, wd, depth=2)
    assert cmd[:7] == ["jt9", "-8", "-p", "15", "-d", "2", "-a"] and cmd[-1].endswith("000000_000000.wav")
    with pytest.raises(ValueError):
        dec.command("wsjt", ("x",), Path("a.wav"), wd)


# ------------------------------------------------------------------------------- lancement (faux décodeurs)
def _fake(tmp_path: Path, body: str) -> tuple[str, ...]:
    script = tmp_path / "fake_decoder.py"
    script.write_text(body, encoding="utf-8")
    return (sys.executable, str(script))


def test_run_ft8lib_reads_decodes(tmp_path):
    prog = _fake(tmp_path, "import sys, os\n"
                           "assert os.path.isabs(sys.argv[1]) and os.path.isfile(sys.argv[1])\n"
                           "print('000000 +10.0 +0.98 1500 ~  CQ DL1ABC JO62')\n"
                           "print('000000 +03.0 +1.20  700 ~  F4AAA DL1ABC R-07')\n")
    wav = tmp_path / "a.wav"
    sig.write_wav(wav, np.zeros(1000))
    res = dec.run(dec.FT8LIB, prog, wav, tmp_path / "w")
    assert res.error == "" and [d.message for d in res.decodes] == ["CQ DL1ABC JO62", "F4AAA DL1ABC R-07"]
    assert res.decodes[0].dt_s == pytest.approx(0.30) and res.wall_s > 0


def test_run_jt9_gets_a_timestamped_copy_in_its_workdir(tmp_path):
    prog = _fake(tmp_path, "import sys, os\n"
                           "wav = sys.argv[-1]\n"
                           "assert os.path.basename(wav) == '000000_000000.wav' and os.path.isfile(wav)\n"
                           "a = sys.argv[sys.argv.index('-a') + 1]\n"
                           "assert os.path.dirname(wav) == a == os.getcwd()\n"
                           "open(os.path.join(a, 'decoded.txt'), 'w').close()\n"
                           "print('000000 -12  0.3 1234 ~  CQ F4AAA JN18      ')\n"
                           "print('<DecodeFinished>   0   1        0')\n")
    wav = tmp_path / "a.wav"
    sig.write_wav(wav, np.zeros(1000))
    res = dec.run(dec.JT9, prog, wav, tmp_path / "jt9")
    assert res.error == "" and res.decodes[0].snr_db == -12.0
    assert not (tmp_path / "jt9" / dec.JT9_WAV_NAME).exists()        # copie retirée après le décodage


def test_run_failures_never_raise(tmp_path):
    wav = tmp_path / "a.wav"
    sig.write_wav(wav, np.zeros(1000))
    assert dec.run(dec.FT8LIB, (str(tmp_path / "absent"),), wav, tmp_path / "w").error == "absent"
    slow = _fake(tmp_path, "import time\ntime.sleep(30)\n")
    t0 = time.monotonic()
    res = dec.run(dec.FT8LIB, slow, wav, tmp_path / "w", timeout_s=0.5)
    assert res.error == "delai" and res.decodes == [] and time.monotonic() - t0 < 10
    bad = _fake(tmp_path, "import sys\nprint('000000 +10.0 +0.98 1500 ~  CQ DL1ABC JO62')\nsys.exit(3)\n")
    res = dec.run(dec.FT8LIB, bad, wav, tmp_path / "w")
    assert res.error == "code 3" and len(res.decodes) == 1
    assert dec.run(dec.JT9, slow, tmp_path / "absent.wav", tmp_path / "j").error == "wav"


def test_resolve_program(tmp_path):
    (tmp_path / "trx-ft8-decode").write_text("")
    if sys.platform == "win32":
        (tmp_path / "trx-ft8-decode.exe").write_text("")
    assert dec.resolve_program("trx-ft8-decode", bundled=tmp_path) is not None
    assert dec.resolve_program("pas-de-decodeur-ft8", bundled=tmp_path) is None
    assert dec.resolve_program(str(tmp_path / "trx-ft8-decode")) == str(tmp_path / "trx-ft8-decode")


# ------------------------------------------------------------------------------------------------------ son
def test_slots():
    t = 1_765_000_000.0 + 7.3                    # 1 765 000 005 = début d'un créneau impair (+2,3 s)
    assert sig.slot_start(t) == 1_765_000_005.0 and sig.slot_parity(t) == 1
    assert sig.slot_parity(1_765_000_020.0) == 0
    assert sig.slot_name(1_765_000_020.0) == time.strftime("%y%m%d_%H%M%S", time.gmtime(1_765_000_020.0))


def test_wav_round_trip_and_48k(tmp_path):
    x = 0.5 * np.sin(2 * np.pi * 1000 * np.arange(48000) / 48000)
    sig.write_wav(tmp_path / "48.wav", x, rate=48000)
    y = sig.read_wav(tmp_path / "48.wav")
    assert len(y) == 12000
    ref = 0.5 * np.sin(2 * np.pi * 1000 * np.arange(12000) / 12000)
    assert np.max(np.abs(y[200:-200] - ref[200:-200])) < 0.01   # 1 kHz gardé, en phase
    alias = sig.decimate_48k(0.5 * np.sin(2 * np.pi * 7000 * np.arange(48000) / 48000))
    assert np.max(np.abs(alias[200:-200])) < 0.002               # 7 kHz retiré avant le passage à 12 kHz
    with pytest.raises(ValueError):
        sig.write_wav(tmp_path / "8.wav", x, rate=8000)
        sig.read_wav(tmp_path / "8.wav")


def _fsk(freq: float, start_s: float, rng: np.random.Generator) -> np.ndarray:
    """Signal à 8 tonalités de 6,25 Hz d'écart, 79 symboles de 0,16 s, phase continue (forme d'onde du FT8)."""
    n = int(sig.SYMBOL_S * sig.RATE)
    tones = rng.integers(0, 8, 79)
    f = np.repeat(freq + tones * sig.TONE_HZ, n)
    wave_ = np.sin(2 * np.pi * np.cumsum(f) / sig.RATE)
    x = np.zeros(sig.SLOT_SAMPLES)
    i = int(start_s * sig.RATE)
    x[i:i + len(wave_)] = wave_
    return x


@pytest.mark.parametrize("snr", [-20.0, -12.0, -4.0])
def test_estimated_snr_matches_the_wsjtx_definition(snr):
    rng = np.random.default_rng(3)
    noise_var = 0.01 ** 2
    x = _fsk(1200.0, 0.5 + 0.2, rng)
    x *= math.sqrt(sig.signal_power_for(snr, noise_var) / np.mean(x[x != 0] ** 2))
    x += _fsk(2300.0, 0.5, rng) * math.sqrt(sig.signal_power_for(-8, noise_var) / 0.5)   # un voisin
    x += rng.normal(0, 0.01, sig.SLOT_SAMPLES)
    est = sig.estimate_snr(x, 1200.0, 0.2)
    assert est is not None and abs(est - snr) < 1.5


def test_estimated_snr_outside_the_file():
    x = np.random.default_rng(1).normal(0, 0.01, sig.SLOT_SAMPLES)
    assert sig.estimate_snr(x, 5990.0, 0.0) is None
    assert sig.estimate_snr(x, 1000.0, 14.0) is None
    assert sig.estimate_snr(np.zeros(sig.SLOT_SAMPLES), 1000.0, 0.0) is None


def test_noise_and_signal_power_are_inverse():
    assert sig.noise_power_for(-10, sig.signal_power_for(-10, 2.0)) == pytest.approx(2.0)


# ---------------------------------------------------------------------------------------------------------- banc
def test_messages_and_frequencies():
    import random
    rng = random.Random(1)
    for _ in range(50):
        m = bench.random_message(rng).split()
        assert 3 == len(m)
    f = bench.frequencies(rng, 10, "espace")
    assert all(b - a >= 60 for a, b in zip(f, f[1:])) and 300 <= f[0] and f[-1] <= 2700


def test_score_and_threshold():
    truth = [{"message": "CQ F4AAA JN18", "dt_s": 0.2}, {"message": "F4AAA DL1AB -10", "dt_s": 0.0}]
    decodes = [{"message": "CQ F4AAA JN18", "dt_s": 0.25}, {"message": "CQ F4AAA JN18", "dt_s": 0.25},
               {"message": "CQ K1XYZ FN42", "dt_s": 0.0}]
    assert bench.score(decodes, truth) == (1, 1, [0.05])
    assert bench.threshold_50({-22.0: 0.0, -21.0: 0.25, -20.0: 0.75, -19.0: 1.0}) == -20.5
    assert bench.threshold_50({-10.0: 1.0}) is None


def test_synth_and_run_with_fake_programs(tmp_path):
    gen = _fake(tmp_path, "import sys, wave, math\n"
                          "msg, out, freq = sys.argv[1], sys.argv[2], float(sys.argv[3])\n"
                          "n, start = 151680, 14160\n"
                          "data = bytearray(180000 * 2)\n"
                          "for i in range(n):\n"
                          "    v = int(20000 * math.sin(2 * math.pi * freq * i / 12000))\n"
                          "    data[2 * (start + i):2 * (start + i) + 2] = v.to_bytes(2, 'little', signed=True)\n"
                          "w = wave.open(out, 'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(12000)\n"
                          "w.writeframes(bytes(data)); w.close()\n")
    folder = tmp_path / "essais"
    manifest = bench.synth(folder, gen, [-10.0], files=1, signals=3, layout="espace", seed=2)
    (name, entry), = manifest["files"].items()
    assert (folder / name).is_file() and len(entry["signals"]) == 3
    assert json.loads((folder / bench.MANIFEST).read_text(encoding="utf-8")) == manifest
    first = entry["signals"][0]
    # faux décodeur : rend le premier message de la vérité, avec son DT (convention ft8_lib)
    decoder = _fake(tmp_path, f"print('000000 +10.0 {first['dt_s'] + dec.FT8LIB_DT_OFFSET_S:+.2f} "
                              f"{first['freq_hz']:.0f} ~  {first['message']}')\n")
    reports = bench.decode_folder(folder, {dec.FT8LIB: decoder})
    assert reports[0].found == 1 and reports[0].expected == 3 and reports[0].false == 0
    summary = bench.summarize(reports)["decoders"][dec.FT8LIB]
    assert summary["rate_by_snr"] == {"-10.0": round(1 / 3, 3)} and summary["dt_error_mean_s"] == 0.0
    # sinusoïde pure au lieu d'un signal à 8 tonalités : SNR estimé à quelques dB près seulement
    assert abs(reports[0].snr_errors[0]) < 4


def test_compare_without_manifest(tmp_path):
    reports = [bench.FileReport("a.wav", "ft8_lib", 0.01, 0.01, "", [
                   {"message": "A", "dt_s": 0.1, "snr_est": -5.0}, {"message": "B", "dt_s": 0.1, "snr_est": -15.0}]),
               bench.FileReport("a.wav", "jt9", 0.5, 0.5, "", [
                   {"message": "A", "dt_s": 0.2, "snr_est": -5.0}, {"message": "C", "dt_s": 0.3, "snr_est": -20.0}])]
    c = bench.summarize(reports)["compare"]
    assert c == {"both": 1, "only_ft8_lib": 1, "only_jt9": 1, "only_ft8_lib_snr_median": -15.0,
                 "only_jt9_snr_median": -20.0}


def test_compile_script_is_pinned_and_packaged():
    script = (ROOT / "debian" / "compiler-ft8lib.sh").read_text(encoding="utf-8")
    assert "\r" not in script and "SPDX-License-Identifier: AGPL-3.0-or-later" in script
    assert "FT8LIB_COMMIT=9fec6ca39886edbf96f4f5e71edc76da5074e871" in script
    zip_script = (ROOT / "scripts" / "build_debian_zip.py").read_text(encoding="utf-8")
    assert '("compiler-ft8lib.sh", root / "debian" / "compiler-ft8lib.sh")' in zip_script
    install = (ROOT / "debian" / "install.sh").read_text(encoding="utf-8")
    assert "rm -rf /usr/local/lib/trx-ft8" in install          # désinstallation : programmes FT8 retirés
