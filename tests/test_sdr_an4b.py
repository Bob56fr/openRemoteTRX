# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Analyse du signal, lot AN4b (cahier § 28) : le dernier fichier .orxa fabriqué pendant une diffusion avec analyse
est envoyé au serveur de diffusion par morceaux signés (docs/protocole-diffusion.md § 3.4)."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

from trxstation.diffusion import protocol as p
from trxstation.errors import codes
from trxstation.sdr import capstore

sys.path.insert(0, str(Path(__file__).parent))


def test_capture_body_is_bounded_and_checked() -> None:
    blob = os.urandom(p.CAPTURE_CHUNK + 1000)
    cid = hashlib.sha256(blob).hexdigest()
    assert p.capture_parts(len(blob)) == 2 and p.capture_parts(1) == 1
    body = p.capture_body("bob56fr", 1_000, "prive", cid, len(blob), 0, blob[:p.CAPTURE_CHUNK])
    assert len(body) <= p.MAX_CAPTURE_BODY
    c = json.loads(body)["capture"]
    assert c["morceaux"] == 2 and c["morceau"] == 0 and base64.b64decode(c["donnees"]) == blob[:p.CAPTURE_CHUNK]
    assert p.api_path("bob56fr", "capture") == "/api/v1/bob56fr/capture"
    for bad in (("x" * 64, len(blob), 0, blob[:p.CAPTURE_CHUNK]),                # id qui n'est pas un SHA-256
                (cid, len(blob), 1, blob[:10]),                                   # taille du dernier morceau fausse
                (cid, len(blob), 2, b"x"),                                        # morceau hors du fichier
                (cid, p.MAX_CAPTURE_BYTES + 1, 0, blob[:p.CAPTURE_CHUNK])):       # fichier trop grand
        with pytest.raises(p.DiffusionRefused):
            p.capture_body("bob56fr", 1_000, "prive", *bad)


def test_last_info_must_match_the_file(tmp_path: Path) -> None:
    (tmp_path / capstore.LAST_FILE).write_bytes(b"x" * 10)
    (tmp_path / capstore.LAST_INFO).write_text(json.dumps({"name": "a.orxa", "size": 10, "t": 5}), encoding="utf-8")
    assert capstore.read_last_info(tmp_path)["name"] == "a.orxa"
    (tmp_path / capstore.LAST_FILE).write_bytes(b"x" * 11)                       # fichier remplacé entre-temps
    assert capstore.read_last_info(tmp_path) is None
    assert capstore.read_last_info(tmp_path / "absent") is None


def _write_capture(folder: Path, blob: bytes, t: int, name: str = "capture-essai.orxa") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / capstore.LAST_FILE).write_bytes(blob)
    (folder / capstore.LAST_INFO).write_text(json.dumps({"name": name, "size": len(blob), "t": t}), encoding="utf-8")


def test_diffusion_module_sends_the_new_capture_once_in_signed_parts(tmp_path, monkeypatch) -> None:
    asyncio.run(_sends(tmp_path, monkeypatch))


async def _sends(tmp_path, monkeypatch) -> None:
    from test_diffusion_module import started, until
    from trxstation.diffusion import service as sv
    monkeypatch.setattr(sv, "CAPTURE_POLL_S", 0.05)
    monkeypatch.setattr(capstore, "is_raspberry_pi", lambda *a: False)
    emitted: list = []
    monkeypatch.setattr(sv, "emit_event", lambda code, **kw: emitted.append(code))
    fake, svc = await started(tmp_path)
    try:
        svc.df.analysis = True
        folder = capstore.capture_dir(svc.cfg.supervisor.state_dir, False)
        _write_capture(folder, b"ancienne", 1, "ancienne.orxa")                  # d'avant la diffusion : jamais envoyée
        await svc.act("start", {"confirm": True, "source": "sdr", "analysis": True, "operator": "pc"})
        await until(lambda: svc._session and svc._session["phase"] == "en_direct")
        await asyncio.sleep(0.3)
        assert not fake.capture_heads
        blob = os.urandom(2 * p.CAPTURE_CHUNK + 5)
        _write_capture(folder, blob, svc._session["started"])
        await until(lambda: (svc.status()["analysis"].get("capture") or {}).get("state") == "envoyee", timeout=10)
        assert fake.capture_bytes() == blob
        heads = fake.capture_heads
        assert [h["morceau"] for h in heads] == [0, 1, 2] and {h["id"] for h in heads} == {hashlib.sha256(blob).hexdigest()}
        assert all(h["corps"] <= p.MAX_CAPTURE_BODY and h["acces"] == "prive" for h in heads)
        await asyncio.sleep(0.3)
        assert len(fake.capture_heads) == 3                                       # un seul envoi par fichier
        fake.refuse_capture = 404
        _write_capture(folder, b"y" * 100, svc._session["started"] + 1, "suivante.orxa")
        await until(lambda: svc.status()["analysis"]["capture"]["state"] == "refusee", timeout=15)
        assert codes.ORT_6111 in emitted and svc._session is not None            # la diffusion continue
    finally:
        await svc.stop("station_stop")
        await fake.stop()
