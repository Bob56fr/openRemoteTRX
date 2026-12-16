# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Référence du mode A dans les captures `.orxa` (docs/analyseur-signal-cahier-des-charges.md § 38) : le son envoyé au
poste et les arrivées de l'IQ sont gardés ; le traitement de la capture, puis l'analyse refaite sur le fichier relu,
rejouent l'alignement et retrouvent les mêmes mesures."""
from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from trxstation.sdr import capture as cap, masks
from trxstation.sdr.reference import FRAME, FS

sys.path.insert(0, str(Path(__file__).parent))
from test_sdr_an5b import CHAIN_S, RIG_S, SDR_S, WRITE_AHEAD_S, _ssb, _voice  # noqa: E402

IDS = ["uit_sm1541_amateur"]


def _record(seconds: float = 4.0, drive: float | None = None, mode: str = "A") -> cap.Recorder:
    """Capture de la chaîne simulée de test_sdr_an5b : trames de référence horodatées, IQ par blocs de 20 ms."""
    a = _voice(seconds + 1.0)
    rx = _ssb(a, "USB", drive, 6.0)
    rec = cap.Recorder(freq_hz=7_100_000, mode="USB", masks=IDS, snr_min_db=20, narrow=True,
                       clock=lambda: 1_765_800_000.0, analysis_mode=mode, montage="bascule_b" if mode == "A" else None)
    rng = np.random.default_rng(2)
    pcm = np.clip(np.round(a * 32767), -32768, 32767).astype("<i2")
    T0, start_iq, k = 100.0, int(0.3 * FS), 0
    for i0 in range(start_iq, start_iq + int(seconds * FS), FRAME):
        now = T0 + (i0 + FRAME) / FS + RIG_S + SDR_S
        while T0 - WRITE_AHEAD_S + k * FRAME / FS <= now:
            rec.note_ref(k, T0 - WRITE_AHEAD_S + k * FRAME / FS + rng.uniform(0, 0.008),
                         pcm[k * FRAME:(k + 1) * FRAME].tobytes())
            k += 1
        blk = rx[i0:i0 + FRAME]
        raw = np.empty(2 * len(blk), dtype="<f4")
        raw[0::2], raw[1::2] = blk.real, blk.imag
        rec.feed(raw.tobytes(), at=now + rng.uniform(0, 0.004))
    rec.finish("fin_emission")
    return rec


def _refs(processed: dict) -> list[dict]:
    return [r["ref"] for r in processed["results"] if r.get("state") == "ok" and r.get("ref", {}).get("state") == "ok"]


def test_the_capture_replays_the_alignment_and_the_file_gives_the_same_measures() -> None:
    known = masks.load_all()
    rec = _record()
    assert rec.ref16 is not None and len(rec.ref16) == len(rec.ref_frames) * FRAME // 3 and rec.ref_pcm == []
    done = cap.process(rec, known)
    refs = _refs(done)
    assert len(refs) >= 8
    assert abs(np.median([x["delay_ms"] for x in refs]) - CHAIN_S * 1000) < 10
    assert np.median([x["sinad_db"] for x in refs[2:]]) > 25                 # son à 16 kHz : rien de perdu en BLU
    assert done["summary"]["ref"]["periods_ok"] == len(refs)
    data = cap.build_orxa(rec, done, "0.394.0")
    z = zipfile.ZipFile(io.BytesIO(data))
    man = json.loads(z.read("manifest.json"))
    assert man["ref"]["fs"] == 16000 and "ref.bin" in man["files"] and "ref.json" in man["files"]
    again, _ = cap.recorder_from_orxa(data)                                   # analyse refaite (lot AN4e)
    refs2 = _refs(cap.process(again, known))
    assert [x["delay_ms"] for x in refs2] == [x["delay_ms"] for x in refs]
    assert [x["sinad_db"] for x in refs2] == [x["sinad_db"] for x in refs]


def test_a_compressing_amplifier_is_seen_on_the_capture_too() -> None:
    known = masks.load_all()
    lin = _refs(cap.process(_record(), known))[2:]
    hard = _refs(cap.process(_record(drive=6.0), known))[2:]
    assert np.median([x["sinad_db"] for x in hard]) < np.median([x["sinad_db"] for x in lin]) - 10
    assert np.median([x["comp_db"] for x in hard if x["comp_db"] is not None]) > 2.0


def test_mode_b_keeps_no_reference_and_old_files_still_open() -> None:
    known = masks.load_all()
    rec = _record(seconds=1.5, mode="B")
    assert rec.ref_frames == [] and rec.iq_marks == [] and rec.ref16 is None
    done = cap.process(rec, known)
    assert all("ref" not in r for r in done["results"]) and "ref" not in done["summary"]
    data = cap.build_orxa(rec, done, "0.394.0")
    assert "ref.bin" not in zipfile.ZipFile(io.BytesIO(data)).namelist()
    again, man = cap.recorder_from_orxa(data)
    assert again.ref16 is None and "ref" not in man


def _rezip(data: bytes, name: str, content: bytes) -> bytes:
    src = zipfile.ZipFile(io.BytesIO(data))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n in src.namelist():
            z.writestr(n, content if n == name else src.read(n))
    return buf.getvalue()


@pytest.mark.parametrize("bad", [
    {"fs": 48000},
    {"frames": [[1, "x"]]},
    {"frames": [[-1, 0.0]]},
    {"iq": [[10 ** 9, 0.0]]},
    {"iq": [[100, 0.0], [50, 0.1]]},
    {"frames": []},
])
def test_a_bad_reference_in_a_file_is_refused(bad) -> None:
    rec = _record(seconds=1.5)
    data = cap.build_orxa(rec, {"results": [], "events": [], "summary": {}}, "0.394.0")
    info = json.loads(zipfile.ZipFile(io.BytesIO(data)).read("ref.json"))
    info.update(bad)
    with pytest.raises(ValueError):
        cap.recorder_from_orxa(_rezip(data, "ref.json", json.dumps(info).encode()))
    with pytest.raises(ValueError):                                          # taille de ref.bin incohérente
        cap.recorder_from_orxa(_rezip(data, "ref.bin", b"\0" * 10))


def test_sixty_seconds_with_reference_stay_under_the_file_limit() -> None:
    from trxstation.diffusion import protocol as p
    from trxstation.sdr import capstore
    rec = cap.Recorder(freq_hz=7_100_000, mode="USB", masks=IDS, snr_min_db=20, narrow=True, analysis_mode="A",
                       montage="bascule_b")
    rng = np.random.default_rng(3)
    blk = rng.normal(size=2 * FRAME).astype("<f4").tobytes()
    pcm = (rng.normal(size=FRAME) * 3000).astype("<i2").tobytes()           # son peu compressible : le pire
    k = 0
    while not rec.feed(blk, at=k * 0.02):
        rec.note_ref(k, k * 0.02, pcm)
        k += 1
    for j in range(k, k + 500):                                              # trames de la garde en plus
        rec.note_ref(j, j * 0.02, pcm)
    rec.finish("duree")
    data = cap.build_orxa(rec, {"results": [], "events": [], "summary": {}}, "0.394.0")
    # place laissée aux résultats : 2,1 Mo mesurés sur 58 s de voix en mode A (tour radio, étape 532), 2,5 Mo gardés
    assert len(data) < min(capstore.MAX_FILE_BYTES, p.MAX_CAPTURE_BYTES) - 2_500_000


def test_the_sdr_module_hands_the_reference_frames_to_a_running_capture() -> None:
    from trxstation.sdr import service
    rec = cap.Recorder(freq_hz=7_100_000, mode="USB", masks=IDS, snr_min_db=20, narrow=True, analysis_mode="A",
                       montage="bascule_b")
    frames = [(5, 1.0, bytes(2 * FRAME)), (6, 1.02, bytes(2 * FRAME))]
    fake = SimpleNamespace(settings=SimpleNamespace(mode="USB"), _reference=None, _analyser=None, _rec=rec,
                           _ref_rx=SimpleNamespace(drain=lambda: frames))
    service.SdrService._ref_drain(fake)
    assert [f[0] for f in rec.ref_frames] == [5, 6] and fake._reference.frames == 2
    rec.finish("arret")
    service.SdrService._ref_drain(fake)                                       # capture finie : plus rien
    assert len(rec.ref_frames) == 2
