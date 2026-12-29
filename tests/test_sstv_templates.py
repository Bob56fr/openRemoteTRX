# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Gabarits SSTV sur la station (lot SS3, docs/sstv-cahier-des-charges.md § 8) : contrôles, droits, envoi par
morceaux, protocole. Rien ici ne touche au poste."""
from __future__ import annotations

import base64
import io
import json
import random

import pytest
from PIL import Image

from trxstation.gateway.api.protocol import ProtocolError, parse_command
from trxstation.sstv.clients import SstvClients, SstvError
from trxstation.sstv.templates import MAX_BYTES, TemplateError, Templates, check_png, clean_name, clean_zones


def png(size=(320, 256), mode="RGBA", alpha=0, fmt="PNG", noise=False) -> bytes:
    img = Image.new(mode, size, {"RGBA": (200, 30, 30, alpha), "RGB": (200, 30, 30)}.get(mode, 128))
    if noise:                                                      # ~100 ko : plusieurs morceaux, sous MAX_BYTES
        r = random.Random(1)
        img = Image.frombytes("RGBA", size, bytes(
            (r.randrange(256) if (i // 4) % 4 == 0 else 0) if i % 4 != 3 else (0 if (i // 4) % 3 else 255)
            for i in range(size[0] * size[1] * 4)))
    out = io.BytesIO()
    img.save(out, fmt)
    return out.getvalue()


def test_png_checks_refuse_what_would_not_fit_a_mode() -> None:
    assert Image.open(io.BytesIO(check_png(png()))).mode == "RGBA"
    assert Image.open(io.BytesIO(check_png(png((320, 240))))).size == (320, 240)
    for blob, reason in ((png(mode="RGB"), "sstv_template_opaque"),          # aucune transparence
                         (png(alpha=255), "sstv_template_opaque"),           # canal alpha plein partout
                         (png((640, 480)), "sstv_template_dims"),
                         (png((320, 255)), "sstv_template_dims"),
                         (png(fmt="JPEG", mode="RGB"), "sstv_template_format"),
                         (b"\x89PNG\r\n\x1a\nabime", "sstv_template_format"),
                         (b"", "sstv_template_format"),
                         (b"\x89PNG\r\n\x1a\n" + b"0" * MAX_BYTES, "sstv_template_size")):
        with pytest.raises(TemplateError) as exc:
            check_png(blob)
        assert exc.value.reason == reason
    # une « bombe » : en-tête de 30 000 × 30 000 points, refusée sur l'en-tête, sans rien décoder
    with pytest.raises(TemplateError) as exc:
        check_png(png((3000, 3000), mode="L"))
    assert exc.value.reason in ("sstv_template_dims", "sstv_template_size")


def test_png_is_rewritten_without_metadata() -> None:
    from PIL.PngImagePlugin import PngInfo
    info = PngInfo()
    info.add_text("Comment", "texte de l'expéditeur")
    out = io.BytesIO()
    Image.new("RGBA", (320, 256), (0, 0, 0, 0)).save(out, "PNG", pnginfo=info)
    assert b"Comment" in out.getvalue()
    assert b"Comment" not in check_png(out.getvalue())


def test_names_are_cleaned() -> None:
    assert clean_name("  Cadre\n F4AAA \x00 ") == "Cadre F4AAA"
    assert len(clean_name("x" * 80)) == 40
    with pytest.raises(TemplateError):
        clean_name("  \t ")


def test_add_list_rename_delete_owner_or_admin_and_kept_after_restart(tmp_path) -> None:
    t = Templates(tmp_path, max_items=2)
    a = t.add("Cadre", png(), "S25")
    assert a["width"] == 320 and a["height"] == 256 and a["owner"] == "S25" and t.path(a["id"]).exists()
    b = t.add("Robot", png((320, 240)), "PC")
    with pytest.raises(TemplateError) as exc:
        t.add("Trop", png(), "S25")
    assert exc.value.reason == "sstv_template_full"
    with pytest.raises(TemplateError) as exc:
        t.rename(a["id"], "Autre", "PC")                           # pas son gabarit
    assert exc.value.reason == "sstv_template_owner"
    assert t.rename(a["id"], "Cadre 2", "S25")["name"] == "Cadre 2"
    assert t.rename(a["id"], "Cadre 3", "PC", admin=True)["name"] == "Cadre 3"
    with pytest.raises(TemplateError):
        t.delete(b["id"], "S25")
    t.delete(b["id"], "PC")
    assert t.path(b["id"]) is None and not (tmp_path / f"{b['id']}.png").exists()
    again = Templates(tmp_path, max_items=2)                       # relu après un redémarrage
    assert [e["name"] for e in again.list()] == ["Cadre 3"]
    assert again.path("../index.json") is None and again.path("0" * 12) is None


def _clients(tmp_path):
    class Receiver:
        operator_active = on_start = on_rows = on_result = None
        gallery = None
    return SstvClients(Receiver(), Templates(tmp_path))


def _parts(blob: bytes, size: int = 48_000) -> list[str]:
    b64 = base64.b64encode(blob).decode("ascii")
    return [b64[i:i + size] for i in range(0, len(b64), size)]


def test_upload_in_order_then_read_back_by_parts(tmp_path) -> None:
    c = _clients(tmp_path)
    blob = png(noise=True)                                         # gros : plusieurs morceaux
    parts = _parts(blob)
    assert len(parts) > 1
    for i, data in enumerate(parts):
        res = c.command("S25", print, "template_upload", {"name": "Bruit", "part": i, "parts": len(parts), "data": data})
    assert res["ready"] and res["template"]["name"] == "Bruit" and len(res["templates"]) == 1
    tid = res["template"]["id"]
    got, part, total = b"", 0, 1
    while part < total:
        r = c.command("PC", print, "template", {"template": tid, "part": part})
        got += base64.b64decode(r["data"]); total = r["parts"]; part += 1
    assert Image.open(io.BytesIO(got)).size == (320, 256)
    assert c.command("PC", print, "templates", {})["templates"][0]["id"] == tid
    with pytest.raises(SstvError) as exc:
        c.command("PC", print, "template_delete", {"template": tid})
    assert exc.value.reason == "sstv_template_owner"
    assert c.command("PC", print, "template_delete", {"template": tid}, admin=True)["deleted"]


def test_upload_out_of_order_or_bad_is_refused_and_forgotten(tmp_path) -> None:
    c = _clients(tmp_path)
    parts = _parts(png(noise=True))
    with pytest.raises(SstvError) as exc:
        c.command("S25", print, "template_upload", {"name": "x", "part": 1, "parts": len(parts), "data": parts[1]})
    assert exc.value.reason == "sstv_template_upload"
    c.command("S25", print, "template_upload", {"name": "x", "part": 0, "parts": len(parts), "data": parts[0]})
    c.forget("S25")                                                # connexion fermée
    with pytest.raises(SstvError):
        c.command("S25", print, "template_upload", {"name": "x", "part": 1, "parts": len(parts), "data": parts[1]})
    with pytest.raises(SstvError) as exc:
        c.command("S25", print, "template_upload", {"name": "x", "part": 0, "parts": 1,
                                                    "data": base64.b64encode(png(mode="RGB")).decode()})
    assert exc.value.reason == "sstv_template_opaque"
    assert c.command("S25", print, "templates", {})["templates"] == []


def test_protocol_large_chunk_only_for_template_upload() -> None:
    data = "A" * 48_000
    raw = json.dumps({"cmd": "sstv", "id": 3, "action": "template_upload",
                      "args": {"name": "Cadre", "part": 0, "parts": 9, "data": data}}, separators=(",", ":"))
    assert parse_command(raw).params["args"]["data"] == data
    with pytest.raises(ProtocolError, match="too_large"):
        parse_command(json.dumps({"cmd": "sstv", "id": 4, "action": "template_rename",
                                  "args": {"template": "0" * 12, "name": "x", "pad": data}}, separators=(",", ":")))
    for bad in ({"action": "template", "args": {"template": "../index"}},
                {"action": "template_upload", "args": {"name": "x", "part": 9, "parts": 9, "data": "AA"}},
                {"action": "template_upload", "args": {"name": "", "part": 0, "parts": 1, "data": "AA"}},
                {"action": "template_rename", "args": {"template": "0" * 12, "name": "x" * 41}},
                {"action": "template_delete", "args": {}}):
        with pytest.raises(ProtocolError):
            parse_command(json.dumps({"cmd": "sstv", "id": 5, **bad}))


def test_templates_feature_is_offered_to_the_application():
    """Lot SS4 : l'application ne demande les gabarits que si le hello porte `sstv_templates` (station 0.476.0+)."""
    from trxstation.gateway.api.protocol import OPTIONAL_FEATURES
    assert "sstv_templates" in OPTIONAL_FEATURES
    from trxstation.sstv.clients import SstvClients
    from types import SimpleNamespace
    assert SstvClients(SimpleNamespace()).templates is None                           # sans dossier de gabarits : fonction absente


# --- zones de texte (lot SS5, cahier § 21) ---------------------------------------------------------------------
def _zone(**kw):
    z = {"x": 8, "y": 8, "w": 304, "h": 36, "text": "{CALL}"}
    z.update(kw)
    return z


def test_zones_are_checked_and_cleaned() -> None:
    out = clean_zones([_zone(text="  de {call}\n {rst} ", color="#FFAA00")], 320, 256)
    assert out == [{"x": 8, "y": 8, "w": 304, "h": 36, "text": "de {CALL} {RST}", "size": 20, "color": "#ffaa00",
                    "align": "center", "bold": True, "outline": True}]
    assert clean_zones([], 320, 240) == []
    for bad in ([_zone(w=400)], [_zone(x=-1)], [_zone(y=250, h=8)], [_zone(h=7)], [_zone(text="")],
                [_zone(text="x" * 61)], [_zone(text="{NOM}")], [_zone(color="red")], [_zone(align="top")],
                [_zone(bold=1)], [_zone(size=65)], [_zone(size=True)], [_zone(extra=1)], [{"x": 1}],
                [_zone()] * 9, "pas une liste", [_zone(h=30, y=220)]):
        with pytest.raises(TemplateError) as exc:
            clean_zones(bad, 320, 240)
        assert exc.value.reason == "sstv_template_zones", bad


def test_zones_saved_by_owner_or_admin_and_kept_after_restart(tmp_path) -> None:
    t = Templates(tmp_path)
    e = t.add("Cadre", png(), "S25")
    assert e["zones"] == []
    with pytest.raises(TemplateError) as exc:
        t.set_zones(e["id"], [_zone()], "PC")
    assert exc.value.reason == "sstv_template_owner"
    assert t.set_zones(e["id"], [_zone()], "PC", admin=True)["zones"][0]["text"] == "{CALL}"
    assert t.set_zones(e["id"], [_zone(text="{TO} {RST}"), _zone(y=200, h=40)], "S25")["zones"][0]["text"] == "{TO} {RST}"
    assert len(Templates(tmp_path).list()[0]["zones"]) == 2                 # relu après un redémarrage
    with pytest.raises(TemplateError):
        t.set_zones("000000000000", [], "S25")


def test_zones_action_and_protocol(tmp_path) -> None:
    c = _clients(tmp_path)
    e = c.templates.add("Cadre", png((320, 240)), "S25")
    res = c.command("S25", print, "template_zones", {"template": e["id"], "zones": [_zone(h=30)]})
    assert res["template"]["zones"][0]["h"] == 30 and res["templates"][0]["zones"]
    with pytest.raises(SstvError) as exc:
        c.command("S25", print, "template_zones", {"template": e["id"], "zones": [_zone(h=300)]})
    assert exc.value.reason == "sstv_template_zones"
    zones = [_zone(text="{CALL} " + "é" * 53, color="#ffffff", align="left", bold=True, outline=True, size=24)] * 8
    raw = json.dumps({"cmd": "sstv", "id": 1, "action": "template_zones", "args": {"template": e["id"], "zones": zones}},
                     ensure_ascii=False, separators=(",", ":"))   # comme les clients : "cmd" d'abord, compact
    assert len(raw.encode()) > 1_800                                        # 8 zones pleines passent
    cmd = parse_command(raw)
    assert len(cmd.params["args"]["zones"]) == 8
    for bad in ({"template": e["id"]}, {"template": e["id"], "zones": {}}, {"template": e["id"], "zones": [1]},
                {"template": e["id"], "zones": [_zone()] * 9}, {"template": "x", "zones": []}):
        with pytest.raises(ProtocolError):
            parse_command(json.dumps({"cmd": "sstv", "id": 1, "action": "template_zones", "args": bad}))


def test_identity_for_the_zones() -> None:
    from types import SimpleNamespace
    from trxstation.gateway.sstv_tx import SstvTransmitter
    tx = SstvTransmitter.__new__(SstvTransmitter)
    tx.cfg = SimpleNamespace(journal=SimpleNamespace(callsign=" f4abc/p<script>", locator="in88gs12"))
    assert tx.identity() == {"callsign": "F4ABC/PSCRIPT", "locator": "IN88gs"}
    tx.cfg = SimpleNamespace()
    assert tx.identity() == {"callsign": "", "locator": ""}
