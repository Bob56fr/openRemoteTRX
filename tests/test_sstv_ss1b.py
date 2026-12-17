# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Réception SSTV vers les clients, lot SS1b (docs/sstv-cahier-des-charges.md § 10, docs/protocole.md § 30) :
mode SSTV d'un opérateur (décodage tant qu'un spectateur est là, image en cours finie quand il part), messages
`sstv_rx` (début, lignes, fin), galerie (liste, image par morceaux, garder, effacer), commande `sstv` réservée aux
opérateurs. Réception seule : aucune de ces actions ne touche au poste ni au PTT."""
from __future__ import annotations

import asyncio
import base64
import json
from types import SimpleNamespace

import numpy as np
import pytest
from test_sstv_ss1a import _audio48, _cfg, _play, _station

from trxstation.gateway.api.access import LISTENER_COMMANDS
from trxstation.gateway.api.protocol import COMMANDS, OPTIONAL_FEATURES, ProtocolError, parse_command
from trxstation.sstv.clients import IMAGE_CHUNK, SstvClients, SstvError, entry_view


def _clients(tmp_path, **cfg):
    bus, rig, rx = _station(tmp_path, _cfg(rx_watch=False, **cfg))
    return bus, rig, rx, SstvClients(rx)


def test_command_is_known_operator_only_and_announced():
    assert "sstv" in COMMANDS and "sstv" in OPTIONAL_FEATURES
    assert "sstv" not in LISTENER_COMMANDS                       # jamais un visiteur
    cmd = parse_command(json.dumps({"cmd": "sstv", "id": 3, "action": "image",
                                    "args": {"image": "20261218-101502-pd90-2", "part": 2}}))
    assert cmd.params == {"action": "image", "args": {"image": "20261218-101502-pd90-2", "part": 2}}
    assert parse_command(json.dumps({"cmd": "sstv", "action": "image",
                                     "args": {"image": "20261218-101502-pd90"}})).params["args"]["part"] == 0
    for bad in ({"action": "send"}, {"action": "keep", "args": {"image": "20261218-101502-pd90"}},
                {"action": "delete", "args": {"image": "index.json"}}, {"action": "set", "args": {"on": 1}}):
        with pytest.raises(ProtocolError):
            parse_command(json.dumps({"cmd": "sstv", **bad}))


def test_viewer_turns_decoding_on_and_receives_start_rows_end(tmp_path):
    async def scenario():
        bus, rig, rx, cl = _clients(tmp_path)
        rx.tick()
        assert rx.workers == {}                                   # sans spectateur ni veille : rien d'ouvert
        got: list[dict] = []
        res = cl.command("PC", got.append, "set", {"on": True})
        assert res["sstv"]["viewers"] == 1 and res["sstv"]["channels"][0]["source"] == "rig"
        assert set(rx.workers) == {"rig"}                         # canal ouvert tout de suite
        await _play(rig, _audio48("robot36"))
        kinds = [m["event"] for m in got]
        assert kinds[0] == "start" and kinds[-1] == "end" and kinds.count("start") == 1
        start, end = got[0], got[-1]
        assert (start["mode"], start["width"], start["height"], start["freq_hz"]) == ("robot36", 320, 240, 14_230_000)
        assert isinstance(start["utc_ms"], int) and start["utc_ms"] < 2 ** 53
        rows = [m for m in got if m["event"] == "rows"]
        assert sum(m["count"] for m in rows) == 240
        for m in rows:
            assert len(base64.b64decode(m["rgb"])) == m["count"] * m["width"] * 3
            assert len(json.dumps(m)) < 30_000                    # message du canal de données raisonnable
        assert (end["status"], end["reason"], end["image"]) == ("complete", "", rx.gallery.entries[0]["id"])
        assert end["label"] == "Robot 36" and end["utc_ms"] == start["utc_ms"]
    asyncio.run(scenario())


def test_last_viewer_leaving_lets_the_image_finish_then_stops(tmp_path):
    async def scenario():
        bus, rig, rx, cl = _clients(tmp_path)
        got: list[dict] = []
        cl.command("PC", got.append, "set", {"on": True})
        cl.join("phone", lambda m: None)
        x = _audio48("robot36")
        await _play(rig, x[:len(x) // 3])
        cl.leave("PC")
        assert cl.active()                                        # l'autre opérateur regarde encore
        cl.command("phone", lambda m: None, "set", {"on": False})  # connexion perdue ou rubrique fermée
        assert not cl.active()
        await _play(rig, x[len(x) // 3:])
        rx.tick()
        assert len(rx.gallery.entries) == 1 and rx.gallery.entries[0]["status"] == "complete"
        assert rx.workers == {} and bus.snapshot()["channels"] == []
        assert not any(m["event"] == "end" for m in got)          # parti : plus rien ne lui est poussé
    asyncio.run(scenario())


def test_image_during_own_transmission_is_pushed_as_discarded(tmp_path):
    async def scenario():
        tx = {"on": False}
        bus, rig, rx = _station(tmp_path, _cfg(rx_watch=False), tx=tx)
        cl = SstvClients(rx)
        got: list[dict] = []
        cl.join("PC", got.append)
        await _play(rig, _audio48("robot36"), tx_at=(900, 950), tx=tx)
        end = [m for m in got if m["event"] == "end"][-1]
        assert (end["status"], end["reason"], end["image"]) == ("discarded", "emission", None)
        assert rx.gallery.entries == []
    asyncio.run(scenario())


def test_gallery_list_image_parts_keep_and_delete(tmp_path):
    async def scenario():
        bus, rig, rx, cl = _clients(tmp_path)
        rng = np.random.default_rng(5)
        noise = rng.integers(0, 256, (256, 320, 3), dtype=np.uint8)    # PNG peu compressible : plusieurs morceaux
        a = rx.gallery.add(noise, utc_ns=1_797_590_102_000_000_000, freq_hz=14_230_000, mode="martin1",
                           source="rig", status="complete", lines=256, height=256)
        b = rx.gallery.add(noise[:240], utc_ns=1_797_590_302_000_000_000, freq_hz=None, mode="robot36",
                           source="rig", status="incomplete", lines=120, height=240)
        send = lambda m: None                                       # noqa: E731
        listing = cl.command("PC", send, "gallery", {})
        assert [e["id"] for e in listing["images"]] == [b["id"], a["id"]]     # plus récente en tête
        assert listing["images"][1] == entry_view(a) and listing["images"][1]["utc_ms"] == 1_797_590_102_000
        assert listing["images"][0]["width"] == 320 and listing["max"] == 100
        blob, parts, part = b"", 1, 0
        while part < parts:
            res = cl.command("PC", send, "image", {"image": a["id"], "part": part})
            parts = res["parts"]
            blob += base64.b64decode(res["data"])
            part += 1
        assert parts > 1 and blob == rx.gallery.path(a["id"]).read_bytes() and len(blob) == res["size"]
        assert blob[:8] == b"\x89PNG\r\n\x1a\n"
        assert all(len(base64.b64decode(cl.command("PC", send, "image", {"image": a["id"], "part": p})["data"]))
                   <= IMAGE_CHUNK for p in range(parts))
        with pytest.raises(SstvError) as exc:
            cl.command("PC", send, "image", {"image": a["id"], "part": parts})
        assert exc.value.reason == "invalid"
        assert cl.command("PC", send, "keep", {"image": a["id"], "keep": True}) == {"image": a["id"], "keep": True}
        assert rx.gallery.entries[0]["keep"] is True
        assert cl.command("PC", send, "delete", {"image": b["id"]})["deleted"] is True
        assert [e["id"] for e in rx.gallery.entries] == [a["id"]]
        for action, args in (("image", {"image": b["id"]}), ("keep", {"image": b["id"], "keep": False}),
                             ("delete", {"image": b["id"]})):
            with pytest.raises(SstvError) as exc:
                cl.command("PC", send, action, args)
            assert exc.value.reason == "sstv_image"
    asyncio.run(scenario())


def _session(sstv, listener=False, results=None):
    from trxstation.gateway.api.session import ControlSession
    s = SimpleNamespace(sstv=sstv, listener=listener, client_id="PC", send=lambda m: None,
                        _result=lambda cid, ok, **kw: results.append((ok, kw)))
    return s, ControlSession


def test_session_serves_operators_only(tmp_path):
    async def scenario():
        bus, rig, rx, cl = _clients(tmp_path)
        cmd = parse_command(json.dumps({"cmd": "sstv", "id": 1, "action": "set", "args": {"on": True}}))
        results: list = []
        s, CS = _session(cl, results=results)
        CS._sstv(s, cmd)
        assert results[-1][0] is True and cl.active()
        s, CS = _session(cl, listener=True, results=results)
        CS._sstv(s, cmd)
        assert results[-1] == (False, {"reason": "sstv_unavailable", "detail": "SSTV indisponible sur cette station"})
        s, CS = _session(None, results=results)
        CS._sstv(s, cmd)
        assert results[-1][1]["reason"] == "sstv_unavailable"
        cmd = parse_command(json.dumps({"cmd": "sstv", "id": 2, "action": "delete",
                                        "args": {"image": "20261218-101502-martin1"}}))
        s, CS = _session(cl, results=results)
        CS._sstv(s, cmd)
        assert results[-1] == (False, {"reason": "sstv_image", "detail": "image inconnue"})
    asyncio.run(scenario())


def test_refusal_texts_exist_in_the_five_languages():
    from pathlib import Path
    folder = Path(__file__).resolve().parents[1] / "trxstation" / "i18n"
    for lang in ("fr", "en", "de", "es", "pt"):
        data = json.loads((folder / f"client.{lang}.json").read_text(encoding="utf-8"))
        assert data.get("refus.sstv_unavailable") and data.get("refus.sstv_image"), lang
