# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Analyse du signal, lot AN4d (cahier § 31) : les captures SAUVEGARDÉES sur la station sont gardées par le serveur
de diffusion jusqu'à leur échéance (docs/protocole-diffusion.md § 3.5) : liste, garder, envoi par /capture avec
`garde`, oublier."""
from __future__ import annotations

import asyncio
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

SHA = "a" * 64


def test_keep_body_is_small_and_checked() -> None:
    assert json.loads(p.keep_body("bob56fr", 1, "public", "liste"))["garde"] == {"op": "liste"}
    assert json.loads(p.keep_body("bob56fr", 1, "prive", "garder", SHA, None))["garde"] == \
        {"op": "garder", "id": SHA, "jusqu": None}
    assert json.loads(p.keep_body("bob56fr", 1, "prive", "garder", SHA, 2_000_000_000))["garde"]["jusqu"] == 2_000_000_000
    assert json.loads(p.keep_body("bob56fr", 1, "prive", "oublier", SHA))["garde"] == {"op": "oublier", "id": SHA}
    assert len(p.keep_body("bob56fr", 1, "prive", "garder", SHA, 2_000_000_000)) < p.MAX_BODY
    assert p.api_path("bob56fr", "garde") == "/api/v1/bob56fr/garde"
    for bad in (("effacer", SHA), ("garder", "x" * 64), ("oublier", None)):
        with pytest.raises(p.DiffusionRefused):
            p.keep_body("bob56fr", 1, "prive", *bad)
    with pytest.raises(p.DiffusionRefused):
        p.keep_body("bob56fr", 1, "prive", "garder", SHA, True)


def test_capture_body_carries_the_keep_only_when_asked() -> None:
    blob = b"x" * 10
    cid = hashlib.sha256(blob).hexdigest()
    assert "garde" not in json.loads(p.capture_body("bob56fr", 1, "prive", cid, 10, 0, blob))["capture"]
    c = json.loads(p.capture_body("bob56fr", 1, "prive", cid, 10, 0, blob, True, None))["capture"]
    assert c["garde"] == {"jusqu": None}


def test_keep_list_reply_is_checked() -> None:
    assert p.parse_keep_list({"ok": True, "gardees": [{"id": SHA, "jusqu": None, "acces": "public"}]}) == {SHA: None}
    assert p.parse_keep_list({"ok": True, "gardees": []}) == {}
    for bad in (None, {}, {"gardees": [{"id": "x"}]}, {"gardees": [{"id": SHA, "jusqu": "demain"}]}):
        assert p.parse_keep_list(bad) is None


def _save(folder: Path, cid: str, blob: bytes, until: int | None, t: int = 1) -> None:
    d = capstore.saved_dir(folder)
    d.mkdir(parents=True, exist_ok=True)
    (d / (cid + ".orxa")).write_bytes(blob)
    (d / (cid + ".json")).write_text(json.dumps({"name": cid + ".orxa", "size": len(blob), "t": t, "until": until}),
                                     encoding="utf-8")


def test_saved_captures_are_kept_by_the_server_and_forgotten(tmp_path, monkeypatch) -> None:
    asyncio.run(_keeps(tmp_path, monkeypatch))


async def _keeps(tmp_path, monkeypatch) -> None:
    from test_diffusion_module import started, until
    from trxstation.diffusion import service as sv
    monkeypatch.setattr(sv, "KEEP_POLL_S", 0.05)
    monkeypatch.setattr(sv, "CAPTURE_POLL_S", 0.05)
    monkeypatch.setattr(capstore, "is_raspberry_pi", lambda *a: False)
    emitted: list = []
    monkeypatch.setattr(sv, "emit_event", lambda code, **kw: emitted.append(code))
    fake, svc = await started(tmp_path)
    try:
        svc.df.analysis = True
        folder = capstore.capture_dir(svc.cfg.supervisor.state_dir, False)
        a, b = os.urandom(p.CAPTURE_CHUNK + 7), b"petite capture"
        ida, idb = "capture-20261215-190801-7100kHz-LSB", "capture-20261215-191000-14200kHz-USB"
        later = int(svc.clock()) + 7 * 86400
        _save(folder, ida, a, None)
        _save(folder, idb, b, later)
        sha_a, sha_b = hashlib.sha256(a).hexdigest(), hashlib.sha256(b).hexdigest()
        fake.kept["f" * 64] = {"jusqu": None, "acces": "public", "octets": b"ancienne"}   # effacée sur la station
        await svc.act("start", {"confirm": True, "source": "sdr", "analysis": True, "operator": "pc"})
        await until(lambda: (svc.status().get("analysis") or {}).get("kept", {}).get("state") == "ok"
                    and svc.status()["analysis"]["kept"]["n"] == 2, timeout=10)
        assert set(fake.kept) == {sha_a, sha_b}
        assert fake.kept[sha_a]["octets"] == a and fake.kept[sha_a]["jusqu"] is None
        assert fake.kept[sha_b]["jusqu"] == later and fake.kept[sha_b]["acces"] == "prive"
        assert not fake.capture_parts                                              # la capture partagée ne bouge pas
        assert all(h["corps"] <= p.MAX_CAPTURE_BODY for h in fake.capture_heads)
        sent = len(fake.capture_heads)
        await asyncio.sleep(0.3)
        assert len(fake.capture_heads) == sent                                     # une seule fois par fichier
        # durée changée sur la station : « garder » seul, sans renvoyer le fichier
        info = json.loads((capstore.saved_dir(folder) / (idb + ".json")).read_text(encoding="utf-8"))
        info["until"] = None
        (capstore.saved_dir(folder) / (idb + ".json")).write_text(json.dumps(info), encoding="utf-8")
        await until(lambda: fake.kept[sha_b]["jusqu"] is None, timeout=5)
        assert len(fake.capture_heads) == sent
        capstore.forget(folder, ida)                                               # effacée : oubliée du serveur
        await until(lambda: sha_a not in fake.kept, timeout=5)
        assert svc._session is not None and codes.ORT_6111 not in emitted
    finally:
        await svc.stop("station_stop")
        await fake.stop()


def test_server_full_or_old_does_not_stop_the_diffusion(tmp_path, monkeypatch) -> None:
    asyncio.run(_refused(tmp_path, monkeypatch))


async def _refused(tmp_path, monkeypatch) -> None:
    from test_diffusion_module import started, until
    from trxstation.diffusion import service as sv
    monkeypatch.setattr(sv, "KEEP_POLL_S", 0.05)
    monkeypatch.setattr(capstore, "is_raspberry_pi", lambda *a: False)
    emitted: list = []
    monkeypatch.setattr(sv, "emit_event", lambda code, **kw: emitted.append(code))
    fake, svc = await started(tmp_path)
    try:
        svc.df.analysis = True
        folder = capstore.capture_dir(svc.cfg.supervisor.state_dir, False)
        _save(folder, "capture-20261215-190801-7100kHz-LSB", b"x" * 50, None)
        fake.refuse_keep_upload = 507                                              # place pleine sur le serveur
        await svc.act("start", {"confirm": True, "source": "sdr", "analysis": True, "operator": "pc"})
        await until(lambda: (svc.status().get("analysis") or {}).get("kept", {}).get("state") == "refusee", timeout=10)
        k = svc.status()["analysis"]["kept"]
        assert k["n"] == 0 and k["total"] == 1 and k["status"] == 507
        assert codes.ORT_6111 in emitted and svc._session is not None
        ops = len(fake.keep_ops)
        await asyncio.sleep(0.3)
        assert len(fake.keep_ops) == ops                                           # pas réessayé
        await svc.stop("station_stop")
        fake.refuse_keep = 404                                                     # serveur d'avant AN4d
        await svc.act("start", {"confirm": True, "source": "sdr", "analysis": True, "operator": "pc"})
        await until(lambda: (svc.status().get("analysis") or {}).get("kept", {}).get("state") == "indisponible",
                    timeout=10)
        ops = len(fake.keep_ops)
        await asyncio.sleep(0.3)
        assert len(fake.keep_ops) == ops and svc._session is not None
    finally:
        await svc.stop("station_stop")
        await fake.stop()
