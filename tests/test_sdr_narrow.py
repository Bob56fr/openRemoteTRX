# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Fenêtre resserrée du SDR pendant l'analyse du signal (étape 519, sdr-core 1.4) : filtre FI de 300 kHz et décimation
par 8 du RSP (flux à 250 kHz) seulement pendant une analyse, retour à la pleine largeur ensuite, repli si sdr-core est
trop ancien pour --decim."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from trxstation import config as cfgmod
from trxstation.sdr import service as sv

FAKE = [sys.executable, "-m", "trxstation.devtools.fake_sdr_core"]
MASKS = ["uit_sm1541_amateur", "iaru_r1_largeur", "audio_blu_station"]


def _args(narrow: bool, driver: str = "sdrplay") -> list[str]:
    sd = cfgmod.Sdr(enabled=True, serial="TEST1234", driver=driver,
                    sample_rate_hz=2_000_000 if driver == "sdrplay" else 2_048_000)
    s = sv.Settings(center_hz=7_125_000, lna=2, gr=50, rate=8, dfreq_hz=7_100_000)
    return sv.core_args(sd, s, 0, narrow)


def _val(args: list[str], name: str) -> str | None:
    return args[args.index(name) + 1] if name in args else None


def test_core_args_of_the_narrow_window() -> None:
    wide, narrow = _args(False), _args(True)
    assert _val(wide, "--fs") == "2000000" and _val(wide, "--bw") == "1536" and "--decim" not in wide
    assert _val(narrow, "--fs") == str(sv.NARROW_FS) and _val(narrow, "--bw") == "300"
    assert _val(narrow, "--decim") == "8" and sv.NARROW_FS * sv.NARROW_DECIM == 2_000_000
    assert _val(narrow, "--dfreq") == "7100000"                 # 25 kHz du centre : dans la fenêtre de 250 kHz
    rtl = _args(True, "rtlsdr")                                  # clé RTL-SDR : pas de décimation matérielle
    assert "--decim" not in rtl and _val(rtl, "--fs") == "2048000"


def _scenario(tmp_path: Path, extra: list[str] | None = None) -> tuple[list, list]:
    from test_sdr import FakeBus

    async def run():
        svc = sv.SdrService(cfgmod.Sdr(enabled=True, serial="TEST1234"), tmp_path, FakeBus(),
                            core_prefix=FAKE + (extra or []), audio_secret="secret-du-module", audio_sink=lambda pk: None,
                            emit=lambda code, **kw: None)
        task = asyncio.ensure_future(svc.run())

        async def until(cond, n=200):
            for _ in range(n):
                if cond():
                    return True
                await asyncio.sleep(0.05)
            return False
        seen = []
        await until(lambda: svc.state.get("state") == "running")
        seen.append((svc.snapshot()["fs"], svc.state.get("decim"), svc.snapshot()["narrow"]))
        await svc.on_call({"action": "analyse", "args": {"on": True, "masks": MASKS, "snr_min_db": 20, "narrow": True}})
        await until(lambda: svc.state.get("state") == "running" and svc.state.get("decim") != 1
                    or svc._narrow_refused)
        await until(lambda: svc.state.get("state") == "running" and svc._analyser is not None)
        seen.append((svc.snapshot()["fs"], svc.state.get("decim"), svc.snapshot()["narrow"]))
        await svc.on_call({"action": "analyse", "args": {"on": False}})
        await until(lambda: svc.state.get("state") == "running" and svc.state.get("decim") == 1)
        seen.append((svc.snapshot()["fs"], svc.state.get("decim"), svc.snapshot()["narrow"]))
        refused = svc._narrow_refused
        svc.stop()
        await asyncio.wait_for(task, 10)
        return seen, refused
    return asyncio.run(run())


def test_analysis_narrows_the_sdr_then_gives_the_full_width_back(tmp_path: Path) -> None:
    seen, refused = _scenario(tmp_path)
    assert seen[0] == (2_000_000, 1, False)
    assert seen[1] == (sv.NARROW_FS, sv.NARROW_DECIM, True)
    assert seen[2] == (2_000_000, 1, False) and not refused


def test_an_old_core_refusing_decim_falls_back_to_the_full_width(tmp_path: Path) -> None:
    seen, refused = _scenario(tmp_path, ["--refuse-decim"])
    assert refused
    assert seen[1][0] == 2_000_000 and seen[1][2] is False        # analyse quand même, en pleine largeur
