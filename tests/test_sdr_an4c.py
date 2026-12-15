# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Analyse du signal, lot AN4c (cahier § 13.5, § 30) : captures sauvegardées sur la station avec une durée (1 jour,
7 jours, 30 jours, sans limite), plafond d'espace, liste, téléchargement, durée changée, effacement, échéances."""
from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

import pytest

from trxstation import config as cfgmod
from trxstation.sdr import capstore

NAME = "capture-20261215-190801-7185kHz-LSB.orxa"


def _service(tmp_path: Path, keep_mb: int = 500, blob: bytes = b"x" * 70000, name: str = NAME, pi: bool = False):
    from test_sdr import FakeBus
    from trxstation.sdr.service import SdrService
    folder = tmp_path / "sdr" / "captures"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "last.orxa").write_bytes(blob)
    (folder / "last.json").write_text(json.dumps({"name": name, "size": len(blob), "duration_s": 12.4,
                                                  "freq_hz": 7185000, "mode": "LSB", "end": "arret", "t": 1797966481}))
    svc = SdrService(cfgmod.Sdr(enabled=True, serial="TEST1234", capture_keep_mb=keep_mb), tmp_path, FakeBus(),
                     core_prefix=["absent"], audio_secret="s", audio_sink=lambda pk: None, emit=lambda code, **kw: None)
    if pi:
        svc._cap_mem_only = True
    return svc


def _call(svc, **args):
    return asyncio.run(svc.on_call({"action": "capture", "args": args}))


def test_save_lists_downloads_changes_and_forgets_a_capture(tmp_path: Path) -> None:
    svc = _service(tmp_path)
    clock = [1_800_000_000.0]
    svc.wall = lambda: clock[0]
    v = _call(svc, op="save", keep="7d")
    (x,) = v["saved"]
    assert x["id"] == NAME[:-5] and x["until"] == int(clock[0]) + 7 * 86400 and x["size"] == 70000
    assert x["freq_hz"] == 7185000 and x["mode"] == "LSB" and x["duration_s"] == 12.4
    assert v["saved_max_mb"] == 500 and v["saved_mb"] == pytest.approx(0.1, abs=0.05)
    saved = tmp_path / "sdr" / "captures" / "saved"
    assert (saved / (x["id"] + ".orxa")).read_bytes() == b"x" * 70000
    # téléchargement de la capture sauvegardée, par morceaux comme la dernière
    blob, k, parts = b"", 0, None
    while parts is None or k < parts:
        r = _call(svc, op="part", part=k, id=x["id"])
        parts, blob, k = r["parts"], blob + base64.b64decode(r["data"]), k + 1
    assert blob == b"x" * 70000 and r["name"] == NAME
    # sauvegarder de nouveau la même : la durée change, pas de doublon
    v = _call(svc, op="save", keep="always")
    assert len(v["saved"]) == 1 and v["saved"][0]["until"] is None
    v = _call(svc, op="keep", id=x["id"], keep="1d")
    assert v["saved"][0]["until"] == int(clock[0]) + 86400
    # relancé : la liste est relue ; l'échéance passée efface la capture
    again = _service(tmp_path)
    assert [s["id"] for s in again.capture_view()["saved"]] == [x["id"]]
    clock[0] += 86401
    again.wall = lambda: clock[0]
    again._last_purge = -1e18
    assert again.capture_view()["saved"] == [] and not (saved / (x["id"] + ".orxa")).exists()


def test_forget_and_unknown_ids_and_bad_durations_are_refused(tmp_path: Path) -> None:
    from trxstation.modules.client import CallRefused
    svc = _service(tmp_path)
    with pytest.raises(CallRefused) as e:
        _call(svc, op="save", keep="2d")
    assert e.value.code == "sdr_invalid"
    v = _call(svc, op="save", keep="30d")
    cid = v["saved"][0]["id"]
    for args in ({"op": "keep", "id": "../last", "keep": "1d"}, {"op": "forget", "id": "capture-x"},
                 {"op": "part", "part": 0, "id": "inconnue"}):
        with pytest.raises(CallRefused) as e:
            _call(svc, **args)
        assert e.value.code == "sdr_capture_unknown"
    assert _call(svc, op="forget", id=cid)["saved"] == []
    assert not list((tmp_path / "sdr" / "captures" / "saved").iterdir())
    with pytest.raises(CallRefused) as e:
        _call(svc, op="keep", id=cid, keep="1d")
    assert e.value.code == "sdr_capture_unknown"


def test_space_ceiling_refuses_without_deleting_anything(tmp_path: Path) -> None:
    from trxstation.modules.client import CallRefused
    big = b"y" * (12 * 1048576)
    svc = _service(tmp_path, keep_mb=20, blob=big)
    _call(svc, op="save", keep="always")
    # une autre capture du même poids : plus de place (12 + 12 > 20 Mo), rien n'est effacé
    other = "capture-20261215-191500-7185kHz-LSB.orxa"
    svc2 = _service(tmp_path, keep_mb=20, blob=big, name=other)
    with pytest.raises(CallRefused) as e:
        _call(svc2, op="save", keep="1d")
    assert e.value.code == "sdr_capture_space" and "20 Mo" in str(e.value)
    assert [s["id"] for s in svc2.capture_view()["saved"]] == [NAME[:-5]]


def test_raspberry_pi_ceiling_is_bounded_and_ids_are_checked(tmp_path: Path) -> None:
    svc = _service(tmp_path, keep_mb=5000, pi=True)
    assert svc.capture_view()["saved_max_mb"] == capstore.PI_MAX_MB
    assert capstore.saved_id(NAME) == NAME[:-5]
    for bad in ("../etc/passwd", "capture-1-2-3kHz-USB.orxa", "last.orxa", "", None):
        assert capstore.saved_id(bad) is None
    assert cfgmod.Sdr().capture_keep_mb == 500
    cfg = cfgmod.Config()
    cfg.sdr.capture_keep_mb = 10
    assert any("capture_keep_mb" in p for p in cfgmod.validate(cfg))
