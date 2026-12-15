# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Analyse du signal, lot AN4e (cahier § 13.5, § 32) : analyse REFAITE dans la station sur une capture relue (la
dernière, une capture sauvegardée ou un fichier .orxa envoyé par morceaux depuis l'appareil de l'opérateur) ; le
résultat est une nouvelle capture, l'original n'est pas modifié."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import sys
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest

from trxstation import config as cfgmod
from trxstation.sdr import capstore, capture as cap

sys.path.insert(0, str(Path(__file__).parent))

MASKS = ["uit_sm1541_amateur", "iaru_r1_largeur"]


def _orxa(seconds: float = 1.5) -> tuple[bytes, cap.Recorder]:
    from test_sdr_capture import _bytes, _iq
    from trxstation.sdr import masks
    rec = cap.Recorder(freq_hz=7_100_000, mode="USB", masks=MASKS, snr_min_db=20, narrow=True,
                       clock=lambda: 1_765_800_000.0)
    rec.note_status(False, 0)
    rec.feed(_bytes(_iq(int(seconds * cap.FS))))
    rec.note_status(True, 0)
    rec.finish("arret")
    return cap.build_orxa(rec, cap.process(rec, masks.load_all()), "0.386.0"), rec


def _rewrite(blob: bytes, name: str, data: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(blob)) as z, zipfile.ZipFile(out, "w") as w:
        for i in z.infolist():
            w.writestr(i, data if i.filename == name else z.read(i.filename))
    return out.getvalue()


def test_a_file_reads_back_as_the_same_recording() -> None:
    blob, rec = _orxa()
    back, man = cap.recorder_from_orxa(blob)
    assert back.n == rec.n and np.array_equal(back.iq[: 2 * rec.n], rec.iq[: 2 * rec.n])
    assert np.array_equal(back.scales, rec.scales[: len(back.scales)]) and back.status == rec.status
    assert (back.freq_hz, back.mode, back.masks, back.snr_min_db, back.narrow, back.end) == \
        (7_100_000, "USB", MASKS, 20, True, "arret")
    assert back.started == 1_765_800_000.0 and man["station_version"] == "0.386.0"
    redo = time.strftime("%H%M%S", time.gmtime(1_765_900_000.0))
    assert cap.file_name(back, 1_765_900_000.0) == cap.file_name(back)[:-5] + f"-r{redo}.orxa"
    assert capstore.saved_id(cap.file_name(back, 1_765_900_000.0)) is not None
    assert capstore.saved_id(cap.file_name(back)) is not None


@pytest.mark.parametrize("damage", ["status", "mode", "masks", "started"])
def test_a_damaged_file_is_refused(damage: str) -> None:
    blob, _ = _orxa(1.2)
    if damage == "status":
        bad = _rewrite(blob, "status.json", json.dumps([[5, 0, 0], [2, 1, 0]]).encode())   # pas dans l'ordre
    else:
        man = json.loads(zipfile.ZipFile(io.BytesIO(blob)).read("manifest.json"))
        man.update({"mode": "SSB"} if damage == "mode" else {"masks": ["../x"]} if damage == "masks"
                   else {"started": "hier"})
        bad = _rewrite(blob, "manifest.json", json.dumps(man).encode())
    with pytest.raises(ValueError):
        cap.recorder_from_orxa(bad)


def _service(tmp_path: Path, blob: bytes):
    from test_sdr import FakeBus
    from trxstation.sdr.service import SdrService
    folder = tmp_path / "sdr" / "captures"
    folder.mkdir(parents=True, exist_ok=True)
    name = "capture-20251215-114000-7100kHz-USB.orxa"
    (folder / "last.orxa").write_bytes(blob)
    (folder / "last.json").write_text(json.dumps({"name": name, "size": len(blob), "duration_s": 1.5,
                                                  "freq_hz": 7100000, "mode": "USB", "end": "arret", "t": 1765800000}))
    svc = SdrService(cfgmod.Sdr(enabled=True, serial="TEST1234"), tmp_path, FakeBus(), core_prefix=["absent"],
                     audio_secret="s", audio_sink=lambda pk: None, emit=lambda code, **kw: None,
                     station_masks=["iaru_r1_largeur"], station_snr_min_db=15)
    svc.wall = lambda: 1_765_900_000.0
    return svc


async def _call(svc, client: str = "c1", **args):
    return await svc.on_call({"action": "capture", "args": args, "client": client})


async def _wait_ready(svc) -> dict:
    for _ in range(400):
        v = svc.capture_view()
        if v["state"] != "processing":
            return v
        await asyncio.sleep(0.02)
    raise AssertionError("traitement trop long")


def test_the_last_capture_is_redone_into_a_new_one(tmp_path: Path) -> None:
    blob, _ = _orxa()
    svc = _service(tmp_path, blob)

    async def run() -> None:
        v = await _call(svc, op="reprocess", source="last", masks="station")
        assert v["state"] == "processing"
        v = await _wait_ready(svc)
        assert v["state"] == "ready" and v["last"]["redo_from"] == "capture-20251215-114000-7100kHz-USB.orxa"
        redo = time.strftime("%H%M%S", time.gmtime(1_765_900_000.0))
        assert v["last"]["name"] == f"capture-20251215-120000-7100kHz-USB-r{redo}.orxa"
        assert v["last"]["made_t"] == 1_765_900_000 and v["last"]["t"] == 1_765_800_000
        assert set(v["last"]["masks"]) == {"iaru_r1_largeur"}                     # gabarits de la station
        new = (tmp_path / "sdr" / "captures" / "last.orxa").read_bytes()
        man = json.loads(zipfile.ZipFile(io.BytesIO(new)).read("manifest.json"))
        assert man["reprocessed"]["from"].endswith("USB.orxa") and man["reprocessed"]["masks"] == "station"
        assert man["masks"] == ["iaru_r1_largeur"] and man["snr_min_db"] == 15
        assert man["samples"] == cap.recorder_from_orxa(blob)[0].n
        # sauvegardée puis refaite de nouveau, avec les gabarits du fichier
        saved = await _call(svc, op="save", keep="7d")
        cid = saved["saved"][0]["id"]
        assert cid == v["last"]["name"][:-5]
        await _call(svc, op="reprocess", source="saved", id=cid, masks="file")
        v2 = await _wait_ready(svc)
        assert v2["last"]["redo_from"] == v["last"]["name"] and set(v2["last"]["masks"]) == {"iaru_r1_largeur"}
        assert (tmp_path / "sdr" / "captures" / "saved" / (cid + ".orxa")).read_bytes() == new   # original intact
    asyncio.run(run())


def test_a_file_from_the_device_is_sent_in_parts_then_redone(tmp_path: Path) -> None:
    from trxstation.modules.client import CallRefused
    from trxstation.sdr.service import CAPTURE_PART
    blob, _ = _orxa(1.2)
    svc = _service(tmp_path, b"autre")

    async def run() -> None:
        parts = -(-len(blob) // CAPTURE_PART)
        with pytest.raises(CallRefused) as e:                                    # rien reçu
            await _call(svc, op="reprocess", source="upload")
        assert e.value.code == "sdr_capture_none"
        with pytest.raises(CallRefused) as e:                                    # pas le morceau 0 d'abord
            await _call(svc, op="upload", part=1, parts=parts, size=len(blob),
                        data=base64.b64encode(blob[CAPTURE_PART:2 * CAPTURE_PART]).decode())
        assert e.value.code == "sdr_capture_none"
        for k in range(parts):
            r = await _call(svc, op="upload", part=k, parts=parts, size=len(blob),
                            data=base64.b64encode(blob[k * CAPTURE_PART:(k + 1) * CAPTURE_PART]).decode())
        assert r["received"] == parts
        with pytest.raises(CallRefused) as e:                                    # un autre client
            await _call(svc, "c2", op="reprocess", source="upload")
        assert e.value.code == "sdr_capture_none"
        await _call(svc, op="reprocess", source="upload", masks="file", name="essai.orxa")
        v = await _wait_ready(svc)
        assert v["state"] == "ready" and v["last"]["redo_from"] == "essai.orxa"
        assert set(v["last"]["masks"]) == set(MASKS)
        with pytest.raises(CallRefused) as e:                                    # envoi consommé
            await _call(svc, op="reprocess", source="upload")
        assert e.value.code == "sdr_capture_none"
        for bad in ({"part": 0, "parts": 1, "size": len(blob), "data": ""},      # parts incohérent
                    {"part": 0, "parts": parts, "size": len(blob), "data": base64.b64encode(b"x").decode()},
                    {"part": 0, "parts": 1, "size": capstore.MAX_FILE_BYTES + 1, "data": ""}):
            with pytest.raises(CallRefused) as e:
                await _call(svc, op="upload", **bad)
            assert e.value.code == "sdr_invalid"
    asyncio.run(run())


def test_a_foreign_file_or_a_busy_module_is_refused(tmp_path: Path) -> None:
    from trxstation.modules.client import CallRefused
    svc = _service(tmp_path, b"PK\x05\x06" + bytes(18))

    async def run() -> None:
        with pytest.raises(CallRefused) as e:
            await _call(svc, op="reprocess", source="last")
        assert e.value.code == "sdr_capture_bad" and svc.capture_view()["state"] == "idle"
        with pytest.raises(CallRefused) as e:
            await _call(svc, op="reprocess", source="saved", id="capture-inconnue")
        assert e.value.code == "sdr_capture_unknown"
        with pytest.raises(CallRefused) as e:
            await _call(svc, op="reprocess", source="disque")
        assert e.value.code == "sdr_invalid"
        blob, _ = _orxa(1.2)
        (tmp_path / "sdr" / "captures" / "last.orxa").write_bytes(blob)
        svc._orxa = None
        await _call(svc, op="reprocess", source="last")
        with pytest.raises(CallRefused) as e:                                    # un traitement à la fois
            await _call(svc, op="reprocess", source="last")
        assert e.value.code == "sdr_capture_busy"
        await _wait_ready(svc)
    asyncio.run(run())


def test_only_an_upload_part_may_exceed_the_message_limit() -> None:
    from trxstation.gateway.api.protocol import MAX_MESSAGE_BYTES, ProtocolError, parse_command
    data = base64.b64encode(bytes(30 * 1024)).decode()
    C = (",", ":")                                         # comme JSON.stringify du navigateur
    up = json.dumps({"cmd": "sdr", "id": 3, "action": "capture",
                     "args": {"op": "upload", "part": 0, "parts": 1, "size": 30 * 1024, "data": data}}, separators=C)
    assert len(up) > MAX_MESSAGE_BYTES and parse_command(up).params["args"]["op"] == "upload"
    other = json.dumps({"cmd": "sdr", "id": 4, "action": "set", "args": {"op": "upload", "data": data}}, separators=C)
    with pytest.raises(ProtocolError):
        parse_command(other)
    big = json.dumps({"cmd": "sdr", "id": 5, "action": "capture", "args": {"op": "upload", "data": data + data}}, separators=C)
    with pytest.raises(ProtocolError):
        parse_command(big)
