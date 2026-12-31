# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Installation express, lot E2 (étape 561 ; cahier § 6.2, § 6.3) : page d'installation du premier démarrage.
Preuve de présence par le bouton de fréquence (une seule page en attente), main gardée par cette page, mot de passe
montré à elle seule, gardes (Host, Origin, adresses), poste trouvé en émission = T 0. Faux poste, faux rigctld."""
from __future__ import annotations

import asyncio
import json
import socket
from contextlib import contextmanager
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from trxstation import config as cfgmod
from trxstation import express
from trxstation.express import detect, reminder, web
from trxstation.express.topology import SerialPort, SoundCard
from trxstation.i18n import FOLDER, LANGS
from trxstation.usbports import UsbIdentity

PORT = SerialPort("COM8", UsbIdentity("0C26", "0052", "X", "00"), "IC-7300MK2", "{aaa}")


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(web, "POLL_S", 0.01)
    monkeypatch.setenv("TRX_LANG", "fr")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeRig:
    def __init__(self, freqs=("7074000",), ptt="0"):
        self.freqs, self.ptt, self.sent = list(freqs), ptt, []

    @contextmanager
    def link(self, model, port, speed):
        def query(cmd):
            self.sent.append(cmd)
            if cmd == "t":
                return 0, self.ptt
            if cmd == "f":
                return 0, self.freqs.pop(0) if len(self.freqs) > 1 else self.freqs[0]
            return 0, ""
        yield query


def _outcome(reason: str = "") -> detect.Outcome:
    if reason:
        return detect.Outcome(reason=reason, detail="essai")
    rig = express.shipped_list().find(3094)
    return detect.Outcome(found=detect.Found(rig, PORT, 115200, "7074000", "USB", "Mic (USB Audio CODEC )",
                                             "HP (USB Audio CODEC )"))


def _page(tmp_path: Path, rig: FakeRig, outcome=None, port: int = 0):
    pytest.importorskip("cryptography")
    from trxstation.setup_wizard import _make_certificate
    holder = cfgmod.Config()
    _make_certificate(["127.0.0.1", "localhost"], tmp_path / "tls", holder)

    def cert(cfg):
        cfg.network.tls_cert, cfg.network.tls_key = holder.network.tls_cert, holder.network.tls_key
    calls = []
    page = web.InstallPage(tmp_path / "station.toml", port=port, hosts=["127.0.0.1", "localhost"],
                           detector=lambda: calls.append(1) or (outcome or _outcome()), link=rig.link, cert=cert,
                           state_dir=tmp_path / "state", password="Essai-page-2026!", pairing_name="essai")
    return page, calls


def _session_headers(port: int, session: str) -> dict:
    return {"Cookie": f"{web.COOKIE}={session}", "Origin": f"https://127.0.0.1:{port}"}


async def _state(client, port, session):
    r = await client.get("/api/state", headers=_session_headers(port, session))
    return await r.json()


async def _until(client, port, session, phases, tries=300):
    for _ in range(tries):
        s = await _state(client, port, session)
        if s["phase"] in phases:
            return s
        await asyncio.sleep(0.02)
    raise AssertionError(f"phase {phases} jamais atteinte : {s}")


def _run(scenario):
    asyncio.run(scenario())


def test_full_path_presence_password_once_then_port_given_back(tmp_path):
    rig = FakeRig(freqs=["7074000", "7074000", "7074000", "7074010"])
    port = _free_port()
    page, calls = _page(tmp_path, rig, port=port)
    seen = {}

    async def scenario():
        async with TestClient(TestServer(page.app(), host="127.0.0.1", port=port)) as client:
            h = _session_headers(port, "moi")
            s = await _until(client, port, "moi", {"presence"})
            assert s["waiting"] is False and s["rig"] == "Icom IC-7300MK2" and not s["compatible"]
            assert (await (await client.post("/api/presence", headers=h)).json())["ok"]
            s = await _until(client, port, "moi", {"show"})
            seen["show"] = s
            assert (await _state(client, port, "autre"))["phase"] == "other"     # autre page : rien
            r = await client.post("/api/noted", headers=_session_headers(port, "autre"))
            assert not (await r.json())["ok"]
            assert (await (await client.post("/api/noted", headers=h)).json())["ok"]
            seen["after"] = await _state(client, port, "moi")
    _run(scenario)
    show = seen["show"]
    assert show["password"] == "Essai-page-2026!" and show["login"] == "operateur" and show["bands"] == 21
    assert show["qr"].startswith("data:image/svg+xml") and calls == [1]
    assert seen["after"] == {"phase": "done", **{k: v for k, v in show.items() if k not in ("phase", "password")}}
    assert page.finished.is_set() and page.secret == ""
    text = (tmp_path / "station.toml").read_text(encoding="utf-8")
    assert "model = 3094" in text and "Essai-page-2026!" not in text and 'gateway_bind = "0.0.0.0"' in text
    assert reminder.read(tmp_path / "state")["category"] == "qualifie"
    assert "T 0" not in rig.sent


def test_internet_access_box_is_unticked_by_default_and_written_when_ticked(tmp_path):
    # lot R2c (décision du 2026-12-31) : case NON cochée ; cochée = [remote_access] enabled, demande au menu 4.7
    js = (Path(web.__file__).parent / "page" / "install.js").read_text(encoding="utf-8")
    assert 'remote.type = "checkbox"' in js and "remote.checked = true" not in js
    for ticked in (False, True):
        folder = tmp_path / str(ticked)
        folder.mkdir()
        rig = FakeRig(freqs=["7074000", "7074000", "7074000", "7074010"])
        port = _free_port()
        page, _ = _page(folder, rig, port=port)

        async def scenario():
            async with TestClient(TestServer(page.app(), host="127.0.0.1", port=port)) as client:
                h = _session_headers(port, "moi")
                await _until(client, port, "moi", {"presence"})
                await client.post("/api/presence", headers=h)
                await _until(client, port, "moi", {"show"})
                r = await client.post("/api/noted", headers=h, json={"remote_access": ticked})
                assert (await r.json())["ok"]
        _run(scenario)
        assert cfgmod.load(folder / "station.toml").remote_access.enabled is ticked


def test_two_pages_waiting_means_nobody_passes(tmp_path):
    rig = FakeRig(freqs=["7074000"] * 20 + ["7075000"])
    port = _free_port()
    page, _ = _page(tmp_path, rig, port=port)
    seen = {}

    async def scenario():
        async with TestClient(TestServer(page.app(), host="127.0.0.1", port=port)) as client:
            await _until(client, port, "a", {"presence"})
            for who in ("a", "b"):
                await client.post("/api/presence", headers=_session_headers(port, who))
            for _ in range(30):                                  # le bouton tourne pendant que deux pages attendent
                seen["a"] = await _state(client, port, "a")
                seen["b"] = await _state(client, port, "b")
                await asyncio.sleep(0.02)
            page.presence.stop.set()
    _run(scenario)
    assert seen["a"]["phase"] == seen["b"]["phase"] == "conflict"
    assert not page.presence.owner and not (tmp_path / "station.toml").exists()


def test_rig_found_transmitting_during_the_proof_gets_t0(tmp_path):
    rig = FakeRig(ptt="1")
    port = _free_port()
    page, _ = _page(tmp_path, rig, port=port)
    seen = {}

    async def scenario():
        async with TestClient(TestServer(page.app(), host="127.0.0.1", port=port)) as client:
            await _until(client, port, "a", {"presence"})
            await client.post("/api/presence", headers=_session_headers(port, "a"))
            seen["s"] = await _until(client, port, "a", {"failed"})
    _run(scenario)
    assert seen["s"]["reason"] == "keyed" and rig.sent[:2] == ["t", "T 0"]
    assert not (tmp_path / "station.toml").exists()


def test_detection_failure_and_retry(tmp_path):
    port = _free_port()
    page, calls = _page(tmp_path, FakeRig(), outcome=_outcome(detect.NO_AUDIO), port=port)
    seen = {}

    async def scenario():
        async with TestClient(TestServer(page.app(), host="127.0.0.1", port=port)) as client:
            seen["s"] = await _until(client, port, "a", {"failed"})
            assert (await (await client.post("/api/retry", headers=_session_headers(port, "a"))).json())["ok"]
            await _until(client, port, "a", {"failed"})
            r = await client.post("/api/presence", headers=_session_headers(port, "a"))
            seen["presence"] = await r.json()
    _run(scenario)
    assert seen["s"]["reason"] == "no_audio" and len(calls) == 2 and seen["presence"] == {"ok": False}


def test_failure_carries_the_usb_driver_advice(tmp_path):
    from trxstation.express import drivers
    port = _free_port()
    outcome = _outcome(detect.NO_PORT)
    outcome.drivers = [drivers.Issue(drivers.OLD, "Icom", "IC-7300MK2 (COM8)", "https://www.icomjapan.com/", 0, "1.3")]
    page, _ = _page(tmp_path, FakeRig(), outcome=outcome, port=port)
    seen = {}

    async def scenario():
        async with TestClient(TestServer(page.app(), host="127.0.0.1", port=port)) as client:
            seen["s"] = await _until(client, port, "a", {"failed"})
    _run(scenario)
    assert seen["s"]["reason"] == "no_port" and seen["s"]["drivers"] == [
        {"kind": "old", "vendor": "Icom", "device": "IC-7300MK2 (COM8)", "url": "https://www.icomjapan.com/",
         "code": 0, "version": "1.3"}]


def test_guards_host_origin_cookie_and_files(tmp_path):
    port = _free_port()
    page, _ = _page(tmp_path, FakeRig(), port=port)
    seen = {}

    async def scenario():
        async with TestClient(TestServer(page.app(), host="127.0.0.1", port=port)) as client:
            seen["nocookie"] = await (await client.get("/api/state")).json()
            r = await client.get("/", headers={"Host": f"rebinding.example:{port}"})
            seen["host"] = r.status
            r = await client.post("/api/presence", headers={"Cookie": f"{web.COOKIE}=a"})
            seen["origin"] = r.status
            r = await client.get("/")
            seen["cookie"] = r.headers.get("Set-Cookie", "")
            seen["csp"] = r.headers.get("Content-Security-Policy", "")
            seen["html"] = await r.text()
            seen["missing"] = (await client.get("/static/station.toml")).status
            seen["js"] = (await client.get("/static/install.js")).status
    _run(scenario)
    assert seen["host"] == 403 and seen["origin"] == 403 and seen["missing"] == 404 and seen["js"] == 200
    assert "HttpOnly" in seen["cookie"] and "Secure" in seen["cookie"] and "SameSite=Strict" in seen["cookie"]
    assert "script-src 'self'" in seen["csp"] and "unsafe-inline" not in seen["csp"]
    assert "<script>" not in seen["html"] and seen["nocookie"] == {"phase": "reload"}


def test_language_choice():
    assert web.pick_lang("de-DE,de;q=0.9,en;q=0.8") == "de"
    assert web.pick_lang("it-IT,es;q=0.5") == "es"
    assert web.pick_lang("") == "fr"


def test_page_texts_in_the_four_languages_cover_every_key_used():
    fr = json.loads((FOLDER / "express.fr.json").read_text(encoding="utf-8"))
    script = (Path(web.STATIC) / "install.js").read_text(encoding="utf-8")
    import re
    used = {k for k in re.findall(r'\bt\("([a-z_.]+)"', script) if not k.endswith(".")}
    used |= {f"reason.{r}" for r in (detect.NO_PORT, detect.NOT_FOUND, detect.SEVERAL, detect.TOO_OLD,
                                     detect.SILENT, detect.KEYED, detect.NO_AUDIO, "write")}
    assert used <= set(fr), sorted(used - set(fr))
    for lang in LANGS:
        other = json.loads((FOLDER / f"express.{lang}.json").read_text(encoding="utf-8"))
        assert set(other) == set(fr), lang
        for key, text in fr.items():
            assert set(re.findall(r"\{(\w+)\}", other[key])) == set(re.findall(r"\{(\w+)\}", text)), (lang, key)


def test_page_files_have_their_license_header_and_no_inline_script():
    for name in ("index.html", "install.js", "install.css"):
        text = (Path(web.STATIC) / name).read_text(encoding="utf-8")
        assert "SPDX-License-Identifier: AGPL-3.0-or-later" in text, name
    html = (Path(web.STATIC) / "index.html").read_text(encoding="utf-8")
    assert "onclick" not in html and "<script>" not in html


def test_trx_setup_has_the_page_option(monkeypatch, tmp_path):
    from trxstation import setup_wizard
    seen = []
    monkeypatch.setattr(web, "run_page", lambda output, then_cmd="", browser=False: seen.append((output, then_cmd)) or 0)
    assert setup_wizard.main(["--express", "--page", "--ensuite", "true", "-o", str(tmp_path / "s.toml")]) == 0
    assert seen == [(tmp_path / "s.toml", "true")]
