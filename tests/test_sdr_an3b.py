# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Analyse du signal, lot AN3b (docs/analyseur-signal-cahier-des-charges.md § 23) : action « analyse » du module SDR,
relais par la passerelle (ORSX -> ORDX), pause pendant l'émission, module « diffusion » (validation, envoi au serveur),
format compact du protocole de diffusion (§ 8), configuration."""
from __future__ import annotations

import asyncio
import base64
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from trxstation import config as cfgmod
from trxstation.diffusion import audio as au
from trxstation.diffusion import protocol as p
from trxstation.errors import codes

sys.path.insert(0, str(Path(__file__).parent))

FAKE = [sys.executable, "-m", "trxstation.devtools.fake_sdr_core"]
TOKEN = b"T" * 16
MASKS = ["uit_sm1541_amateur", "iaru_r1_largeur", "audio_blu_station"]


def _two_tones(n: int = 48000, fs: float = 48000.0) -> bytes:
    t = np.arange(n) / fs
    x = 0.05 * (np.exp(2j * np.pi * 1100 * t) + np.exp(2j * np.pi * 1700 * t))
    x += (np.random.default_rng(1).normal(size=n) + 1j * np.random.default_rng(2).normal(size=n)) * 1e-5
    out = np.empty(2 * n, dtype="<f4")
    out[0::2], out[1::2] = x.real, x.imag
    return out.tobytes()


def _results() -> list[dict]:
    from trxstation.sdr import analyse, masks
    known = masks.load_all()
    a = analyse.LiveAnalyser(analyse.Settings(mode="USB", freq_hz=7_100_000.0, masks=[known[m] for m in MASKS]))
    a.feed_iq(_two_tones())
    return a.poll()


# ------------------------------------------------------------------ protocole (format compact, § 8)
def test_analyse_is_an_allowed_signed_action_and_others_stay_refused() -> None:
    assert p.api_path("bob56fr", "analyse") == "/api/v1/bob56fr/analyse"
    with pytest.raises(p.DiffusionRefused):
        p.api_path("bob56fr", "commande")


def test_spectra_become_bytes_of_half_db() -> None:
    raw = base64.b64decode(p.dbc_bytes([0.0, -3.5, -127.5, -200.0, None, 4.0]))
    assert list(raw) == [0, 7, 255, 255, 255, 0]
    assert p.dbc_bytes(None) is None


def test_a_real_result_fits_the_body_ceiling_and_keeps_its_verdicts() -> None:
    results = _results()
    ok = [r for r in results if r.get("state") == "ok"]
    assert ok, [r.get("state") for r in results]
    compact = [p.compact_result(r, with_hold=(i == 0)) for i, r in enumerate(results[-2:])]
    c = compact[-1]
    assert len(base64.b64decode(c["spec"]["avg"])) == len(results[-1]["spectrum"]["avg_dbc"])
    assert c["masks"] == results[-1]["masks"] and c["state"] == "ok" and "wf" in c
    assert "hold" in compact[0]["spec"] and "hold" not in compact[1]["spec"]      # crête maintenue : 1 fois / s
    body = p.analyse_body("bob56fr", 1_000, "public", "B", compact, p.mask_descriptions(MASKS),
                          results[-1]["audio"]["f_hz"])
    assert len(body) < p.MAX_ANALYSIS_BODY
    obj = json.loads(body)
    assert obj["analyse"]["mode"] == "B" and [m["id"] for m in obj["analyse"]["gabarits"]] == MASKS
    assert all(m["source"] for m in obj["analyse"]["gabarits"])                    # source citée, jamais inventée


def test_unknown_modes_and_oversized_bodies_are_refused() -> None:
    with pytest.raises(p.DiffusionRefused):
        p.analyse_body("bob56fr", 1, "public", "C", [])
    with pytest.raises(p.DiffusionRefused):
        p.analyse_body("bob56fr", 1, "public", "B", [{"marks": ["x" * 40000]}])


def test_analysis_packets_need_the_token() -> None:
    pkt = au.pack_analysis(TOKEN, json.dumps({"state": "ok"}).encode())
    assert au.unpack_analysis(TOKEN, pkt) == {"state": "ok"}
    assert au.unpack_analysis(b"X" * 16, pkt) is None
    assert au.unpack_analysis(TOKEN, au.ANALYSIS_MAGIC + TOKEN + b"[1]") is None
    with pytest.raises(ValueError):
        au.pack_analysis(TOKEN, b"x" * (au.MAX_ANALYSIS_BYTES + 1))


# ------------------------------------------------------------------ passerelle : réception ORSX, relais, pause
def test_sdr_audio_hands_analysis_packets_over_and_refuses_a_wrong_token() -> None:
    from trxstation.gateway.audio.sdr_audio import SdrAudio
    audio = SdrAudio(0, TOKEN, lambda: False)
    got = []
    audio.on_analysis = got.append
    assert audio.on_packet(b"ORSX" + TOKEN + b'{"state":"ok"}')
    assert not audio.on_packet(b"ORSX" + b"X" * 16 + b"{}")
    assert got == [b'{"state":"ok"}'] and audio.analysis_packets == 1 and audio.refused == 1
    audio.on_analysis = lambda _: 1 / 0                      # un relais en panne ne casse rien
    assert audio.on_packet(b"ORSX" + TOKEN + b"{}")


class _Hub:
    def __init__(self) -> None:
        self.q: asyncio.Queue = asyncio.Queue()

    def subscribe(self):
        return self.q

    def unsubscribe(self, q) -> None:
        pass


def test_gateway_drives_the_analysis_pauses_it_during_transmission_and_relays_results(monkeypatch) -> None:
    from trxstation.gateway.audio import diffusion_out as do
    from trxstation.gateway.audio.sdr_audio import SdrAudio

    async def scenario():
        tx, now, sdr_calls, sent = [False], [0.0], [], []

        async def sdr_call(data):
            sdr_calls.append(data["args"])

        async def call(data):
            return {"active": True, "source": "sdr", "analysis": {"mode": "B", "masks": MASKS, "snr_min_db": 20}}
        audio = SdrAudio(0, TOKEN, lambda: tx[0], clock=lambda: now[0])
        hub = _Hub()
        out = do.DiffusionOut(0, TOKEN, hub, None, lambda: tx[0], call, sdr_audio=audio, sdr_call=sdr_call,
                              clock=lambda: now[0])
        monkeypatch.setattr(do, "ListenerMix", lambda tap, muted: SimpleNamespace(
            next=lambda rx: rx, transmitting=False, close=lambda: None))

        class Sock:
            def __init__(self, *a): pass
            def setblocking(self, v): pass
            def sendto(self, data, addr): sent.append(data)
            def close(self): pass
        monkeypatch.setattr(do.socket, "socket", Sock)
        await out.poll()
        assert out.analysis == {"masks": MASKS, "snr_min_db": 20, "narrow": False}
        await asyncio.sleep(0.01)
        assert sdr_calls[0] == {"on": True, "masks": MASKS, "snr_min_db": 20, "narrow": False}
        audio.on_packet(b"ORSX" + TOKEN + b'{"state":"ok"}')
        assert [d for d in sent if d[:4] == b"ORDX"] == [b"ORDX" + TOKEN + b'{"state":"ok"}']
        tx[0] = True                                             # émission : pause tout de suite
        hub.q.put_nowait(au.SILENCE)
        await asyncio.sleep(0.01)
        assert sdr_calls[-1] == {"pause": True} and out.analysis_paused
        tx[0] = False
        hub.q.put_nowait(au.SILENCE)
        await asyncio.sleep(0.01)
        assert out.analysis_paused                               # 0,5 s de garde après le retour en réception
        now[0] = 0.6
        hub.q.put_nowait(au.SILENCE)
        await asyncio.sleep(0.01)
        assert sdr_calls[-1] == {"pause": False} and not out.analysis_paused
        await out.close_feed()
        await asyncio.sleep(0.01)
        assert sdr_calls[-1] == {"on": False} and audio.on_analysis is None
    asyncio.run(scenario())


def test_trx_broadcast_never_asks_for_an_analysis() -> None:
    from trxstation.gateway.audio.diffusion_out import DiffusionOut

    async def call(data):
        return {"active": True, "source": "trx", "analysis": {"mode": "B", "masks": MASKS, "snr_min_db": 20}}

    async def scenario():
        out = DiffusionOut(0, TOKEN, _Hub(), None, lambda: False, call, sdr_call=call)
        out._feed_loop = lambda: asyncio.sleep(0)
        await out.poll()
        return out.analysis
    assert asyncio.run(scenario()) is None


# ------------------------------------------------------------------ module SDR : action « analyse »
def test_sdr_module_analyses_iq_from_the_core_and_sends_results_with_the_token(tmp_path: Path) -> None:
    from test_sdr import FakeBus
    from trxstation.modules.client import CallRefused
    from trxstation.sdr.service import SdrService, audio_token
    got: list[bytes] = []
    emitted: list = []

    async def scenario():
        svc = SdrService(cfgmod.Sdr(enabled=True, serial="TEST1234"), tmp_path, FakeBus(), core_prefix=FAKE,
                         audio_secret="secret-du-module", audio_sink=got.append,
                         emit=lambda code, **kw: emitted.append(code))
        task = asyncio.ensure_future(svc.run())
        for _ in range(100):
            if svc.state.get("state") == "running":
                break
            await asyncio.sleep(0.05)
        with pytest.raises(CallRefused):
            await svc.on_call({"action": "analyse", "args": {"on": True, "masks": ["inconnu"]}})
        with pytest.raises(CallRefused):
            await svc.on_call({"action": "analyse", "args": {"on": True, "masks": MASKS, "snr_min_db": 5}})
        r = await svc.on_call({"action": "analyse", "args": {"on": True, "masks": MASKS, "snr_min_db": 20}})
        assert r["analysis"] is True
        for _ in range(100):
            if any(pk[:4] == b"ORSX" for pk in got):
                break
            await asyncio.sleep(0.05)
        await svc.on_call({"action": "analyse", "args": {"pause": True}})
        paused = len([pk for pk in got if pk[:4] == b"ORSX"])
        await asyncio.sleep(0.6)
        still = len([pk for pk in got if pk[:4] == b"ORSX"])
        snap = svc.snapshot()
        r = await svc.on_call({"action": "analyse", "args": {"on": False}})
        svc.stop()
        await asyncio.wait_for(task, 10)
        return paused, still, snap, r
    paused, still, snap, r = asyncio.run(scenario())
    results = [json.loads(pk[20:]) for pk in got if pk[:4] == b"ORSX"]
    assert all(pk[4:20] == audio_token("secret-du-module") for pk in got if pk[:4] == b"ORSX")
    assert results and all("f" in x and "m" in x and "state" in x for x in results)
    assert results[-1]["state"] == "transition" and still == paused      # en pause : plus rien après « transition »
    assert snap["analysis"] and r["analysis"] is False
    assert codes.ORT_6011 not in emitted


# ------------------------------------------------------------------ module « diffusion »
def test_diffusion_module_validates_and_sends_the_analysis_to_the_server(tmp_path) -> None:
    asyncio.run(_module(tmp_path))


async def _module(tmp_path) -> None:
    from test_diffusion_module import feed, started, until
    from trxstation.diffusion.service import ActionRefused
    fake, svc = await started(tmp_path)
    try:
        with pytest.raises(ActionRefused) as e:
            await svc.act("start", {"confirm": True, "source": "sdr", "analysis": True})
        assert e.value.reason == "analysis_off"
        svc.df.analysis = True
        for args, reason in (({"source": "trx", "analysis": True}, "analysis_source"),
                             ({"source": "sdr", "analysis": {"mode": "A", "montage": "coupleur"}}, "analysis_not_calibrated"),
                             ({"source": "sdr", "analysis": {"mode": "A"}}, "malformed"),
                             ({"source": "sdr", "analysis": {"mode": "C"}}, "malformed"),
                             ({"source": "sdr", "analysis": "oui"}, "malformed")):
            with pytest.raises(ActionRefused) as e:
                await svc.act("start", {"confirm": True, **args})
            assert e.value.reason == reason
        st = await svc.act("start", {"confirm": True, "source": "sdr", "analysis": True, "operator": "pc"})
        assert st["analysis"]["mode"] == "B" and st["analysis"]["masks"] == MASKS
        await until(lambda: svc._session and svc._session["phase"] == "en_direct")
        result = _results()[-1]
        for _ in range(3):
            feed(svc, 5)
            svc.on_packet(au.pack_analysis(svc.token, json.dumps(result).encode()))
            await asyncio.sleep(0.2)
        await until(lambda: fake.analyses, timeout=5)
        first = fake.analyses[0]["analyse"]
        assert first["mode"] == "B" and first["gabarits"] and first["r"][0]["state"] == "ok"
        assert svc.status()["analysis"]["state"] == "ok"
        assert svc.status()["analysis"]["page"] == f"https://{svc.df.server}/analyse/{svc.df.station}"   # 0.379.0
        # serveur lent : quatre résultats d'un coup (trop gros ensemble) ; les plus anciens restent en route, le
        # waterfall part avec les autres (étape 522)
        big = dict(result, wf=[[100] * 512] * 2,
                   wf_fine={"f0_hz": -8500.0, "f1_hz": 11500.0, "lines": [[100] * 854] * 2},
                   spectrum={**result["spectrum"], "avg_dbc": [-50.0] * 512, "peak_dbc": [-40.0] * 512,
                             "hold_dbc": [-40.0] * 512,
                             "fine": {"f0_hz": 0.0, "f1_hz": 10000.0, "avg_dbc": [-50.0] * 854,
                                      "peak_dbc": [-40.0] * 854}})
        n0 = len(fake.analyses)
        for _ in range(4):
            svc.on_packet(au.pack_analysis(svc.token, json.dumps(big).encode()))
        await until(lambda: len(fake.analyses) > n0, timeout=5)
        r = fake.analyses[n0]["analyse"]["r"]
        assert 1 < len(r) < 4 and all("wf" in x and "wf_fin" in x for x in r)
        fake.refuse_analysis = 404
        for _ in range(4):
            svc.on_packet(au.pack_analysis(svc.token, json.dumps(result).encode()))
            await asyncio.sleep(0.3)
        await until(lambda: svc.status()["analysis"]["refused"], timeout=5)
        assert fake.metas                                                # les métadonnées continuent
    finally:
        await svc.stop("station_stop")
        await fake.stop()


# ------------------------------------------------------------------ configuration
def _problems(**kw) -> set[str]:
    cfg = cfgmod.Config()
    for k, v in kw.items():
        setattr(cfg.diffusion, k, v)
    return set(cfgmod.validate(cfg)) - set(cfgmod.validate(cfgmod.Config()))


def test_analysis_settings_are_checked() -> None:
    assert _problems() == set()
    assert _problems(analysis_snr_min_db=50)
    assert _problems(analysis_masks=["inconnu"])
    assert _problems(analysis="oui")
    assert _problems(analysis=True)                       # sans le module « sdr » dans [modules] run
