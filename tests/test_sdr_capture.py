# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Analyse du signal, lot AN4a (cahier § 13, § 27) : capture de 60 s au plus pendant l'analyse, traitement par un
moteur neuf, fichier .orxa (format figé de docs/protocole-diffusion.md § 6), téléchargement par morceaux."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest

from trxstation import config as cfgmod
from trxstation.sdr import capture as cap

MASKS = ["uit_sm1541_amateur", "iaru_r1_largeur", "audio_blu_station"]


def _iq(n: int, amp: float = 0.05, seed: int = 1) -> np.ndarray:
    t = np.arange(n) / cap.FS
    x = amp * (np.exp(2j * np.pi * 1100 * t) + np.exp(2j * np.pi * 1700 * t))
    rng = np.random.default_rng(seed)
    return x + (rng.normal(size=n) + 1j * rng.normal(size=n)) * 1e-5


def _bytes(x: np.ndarray) -> bytes:
    out = np.empty(2 * len(x), dtype="<f4")
    out[0::2], out[1::2] = x.real, x.imag
    return out.tobytes()


def _rec(**kw) -> cap.Recorder:
    args = {"freq_hz": 7_100_000, "mode": "USB", "masks": MASKS, "snr_min_db": 20, "narrow": True,
            "clock": lambda: 1_765_800_000.0}
    args.update(kw)
    return cap.Recorder(**args)


def test_block_scale_keeps_a_weak_block_after_a_strong_one() -> None:
    strong, weak = _iq(cap.BLOCK * 3, 0.5), _iq(cap.BLOCK * 3, 1e-4, seed=2)
    rec = _rec()
    rec.feed(_bytes(np.concatenate((strong, weak))))
    rec.finish("arret")
    back = cap.decode_iq(rec.iq, rec.scales, rec.n)
    assert rec.n == len(strong) + len(weak)
    tail = back[len(strong):]
    err = np.max(np.abs(tail - weak)) / np.max(np.abs(weak))
    assert err < 1e-3                                  # le bloc faible a sa propre échelle : rien d'écrasé


def test_recording_stops_at_its_ceiling_and_keeps_the_last_partial_block() -> None:
    rec = _rec(max_s=1)
    assert rec.feed(_bytes(_iq(cap.FS // 2))) is False
    assert rec.feed(_bytes(_iq(cap.FS))) is True       # 1 s atteinte : le reste est ignoré
    assert rec.n == cap.FS and rec.feed(_bytes(_iq(100))) is True
    rec2 = _rec()
    rec2.feed(_bytes(_iq(cap.BLOCK + 10)))
    rec2.finish("duree")
    assert rec2.n == cap.BLOCK + 10 and rec2.end == "duree"
    rec2.finish("arret")
    assert rec2.end == "duree"                         # une fin ne se réécrit pas


def test_processing_builds_an_orxa_that_reads_back_with_the_same_samples() -> None:
    from trxstation.sdr import masks
    rec = _rec()
    x = _iq(int(2.2 * cap.FS))
    rec.feed(_bytes(x))
    rec.note_status(False, 0)
    rec.finish("arret")
    steps: list[tuple[str, int]] = []
    done = cap.process(rec, masks.load_all(), lambda st, pct: steps.append((st, pct)))
    assert len(done["results"]) == 8 and steps and steps[-1][1] <= 99
    assert done["summary"]["states"].get("ok") and done["summary"]["end"] == "arret"
    assert set(done["summary"]["masks"]) >= {"uit_sm1541_amateur", "iaru_r1_largeur"}
    blob = cap.build_orxa(rec, done, "0.383.0")
    z = zipfile.ZipFile(io.BytesIO(blob))
    assert z.namelist() == ["manifest.json", "iq.bin", "scales.bin", "status.json", "results.json", "events.json",
                            "summary.json"]
    man = json.loads(z.read("manifest.json"))
    assert man["format"] == cap.FORMAT and man["fs"] == 48000 and man["samples"] == rec.n and man["narrow"] is True
    text = blob.decode("latin-1")
    assert "TEST1234" not in text and "192.168." not in text          # ni numéro de série ni adresse
    back = cap.read_orxa(blob)
    assert np.max(np.abs(back["iq"] - x)) < 1e-5 * 50 and back["manifest"]["freq_hz"] == 7_100_000
    assert cap.file_name(rec).endswith("-7100kHz-USB.orxa")


@pytest.mark.parametrize("damage", ["garbage", "kind", "future", "short_iq"])
def test_a_damaged_or_foreign_file_is_refused(damage: str) -> None:
    from trxstation.sdr import masks
    rec = _rec()
    rec.feed(_bytes(_iq(cap.FS)))
    rec.finish("arret")
    blob = cap.build_orxa(rec, cap.process(rec, masks.load_all()), "0.383.0")
    if damage == "garbage":
        blob = b"PK\x03\x04" + b"x" * 100
    else:
        z = zipfile.ZipFile(io.BytesIO(blob))
        files = {n: z.read(n) for n in z.namelist()}
        man = json.loads(files["manifest.json"])
        if damage == "kind":
            man["kind"] = "autre"
        elif damage == "future":
            man["format"] = cap.FORMAT + 1
        else:
            files["iq.bin"] = files["iq.bin"][:-4]
        files["manifest.json"] = json.dumps(man).encode()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as out:
            for n, data in files.items():
                out.writestr(n, data)
        blob = buf.getvalue()
    with pytest.raises(ValueError):
        cap.read_orxa(blob)


# ------------------------------------------------------------------ module SDR : action « capture »
def _service(tmp_path: Path):
    from test_sdr import FakeBus
    from trxstation.sdr.service import SdrService
    return SdrService(cfgmod.Sdr(enabled=True, serial="TEST1234"), tmp_path, FakeBus(),
                      core_prefix=["absent"], audio_secret="s", audio_sink=lambda pk: None,
                      emit=lambda code, **kw: None)


async def _wait_ready(svc) -> dict:
    for _ in range(400):
        if svc.capture_view()["state"] in ("ready", "error", "idle"):
            break
        await asyncio.sleep(0.05)
    return svc.capture_view()


def test_sdr_module_captures_processes_and_serves_the_file_in_parts(tmp_path: Path) -> None:
    from trxstation.modules.client import CallRefused

    async def scenario():
        svc = _service(tmp_path)
        with pytest.raises(CallRefused) as off:
            await svc.on_call({"action": "capture", "args": {"op": "start"}})
        assert off.value.code == "sdr_capture_off"
        await svc.on_call({"action": "analyse", "args": {"on": True, "masks": MASKS, "snr_min_db": 20}})
        v = await svc.on_call({"action": "capture", "args": {"op": "start"}})
        assert v["state"] == "recording" and v["max_s"] == 60
        data = _bytes(_iq(int(1.6 * cap.FS)))
        for k in range(0, len(data), 7680):                     # trames de 20 ms comme sdr-core
            svc._on_iq(data[k:k + 7680])
        assert svc.snapshot()["capture"]["elapsed_s"] == pytest.approx(1.6, abs=0.05)
        await svc.on_call({"action": "capture", "args": {"op": "stop"}})
        view = await _wait_ready(svc)
        parts, blob = None, b""
        k = 0
        while parts is None or k < parts:
            r = await svc.on_call({"action": "capture", "args": {"op": "part", "part": k}})
            parts = r["parts"]
            blob += base64.b64decode(r["data"])
            assert len(json.dumps(r)) < 60 * 1024               # sous la limite d'un message du bus
            k += 1
        with pytest.raises(CallRefused):
            await svc.on_call({"action": "capture", "args": {"op": "part", "part": parts}})
        return view, blob, r
    view, blob, last = asyncio.run(scenario())
    assert view["state"] == "ready" and view["end"] == "arret" and view["last"]["size"] == len(blob)
    assert cap.read_orxa(blob)["manifest"]["samples"] == int(1.6 * cap.FS)
    assert (tmp_path / "sdr" / "captures" / "last.orxa").read_bytes() == blob
    again = _service(tmp_path)                                  # station relancée : le dernier fichier reste proposé
    assert again.capture_view()["last"]["name"] == last["name"]


def test_an_emission_ends_the_capture_and_a_too_short_one_is_dropped(tmp_path: Path) -> None:
    async def scenario():
        svc = _service(tmp_path)
        await svc.on_call({"action": "analyse", "args": {"on": True, "masks": MASKS, "snr_min_db": 20}})
        await svc.on_call({"action": "capture", "args": {"op": "start"}})
        svc._on_iq(_bytes(_iq(cap.FS // 4)))
        await svc.on_call({"action": "analyse", "args": {"pause": True}})     # la station émet
        short = svc.capture_view()
        await svc.on_call({"action": "analyse", "args": {"pause": False}})
        await svc.on_call({"action": "capture", "args": {"op": "start"}})
        svc._on_iq(_bytes(_iq(int(1.2 * cap.FS))))
        await svc.on_call({"action": "analyse", "args": {"pause": True}})
        return short, await _wait_ready(svc)
    short, view = asyncio.run(scenario())
    assert short["state"] == "idle" and short.get("short") and short["end"] == "emission"
    assert view["state"] == "ready" and view["end"] == "emission"


def test_memory_only_on_a_raspberry_pi(tmp_path: Path) -> None:
    model = tmp_path / "model"
    model.write_bytes(b"Raspberry Pi 4 Model B Rev 1.4\x00")
    assert cap.is_raspberry_pi(model) and not cap.is_raspberry_pi(tmp_path / "absent")

    async def scenario():
        svc = _service(tmp_path)
        svc._cap_mem_only = True
        svc._cap_dir = tmp_path / "shm"                          # /dev/shm de l'essai
        await svc.on_call({"action": "analyse", "args": {"on": True, "masks": MASKS, "snr_min_db": 20}})
        await svc.on_call({"action": "capture", "args": {"op": "start"}})
        svc._on_iq(_bytes(_iq(int(1.1 * cap.FS))))
        await svc.on_call({"action": "capture", "args": {"op": "stop"}})
        return await _wait_ready(svc)
    view = asyncio.run(scenario())
    assert view["state"] == "ready" and view["memory_only"] is True
    assert not (tmp_path / "sdr" / "captures").exists()          # jamais écrit sur la carte SD
    assert (tmp_path / "shm" / "last.orxa").is_file()
    from trxstation.sdr.capstore import SHM_DIR, capture_dir
    assert capture_dir(tmp_path, True) == SHM_DIR and capture_dir(tmp_path, False) == tmp_path / "sdr" / "captures"
