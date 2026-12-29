# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Bus de canaux, lot MC2a (docs/canaux-cahier-des-charges.md § 17) : canaux de fond du SDR (trames de type 5 de
sdr-core, action « channel » du module, trames ORS2 « ORSC » vers la passerelle, source `sdr` du bus) ; contre le faux
sdr-core. Réception seule : aucun chemin ici ne touche au PTT."""
from __future__ import annotations

import asyncio
import json
import struct
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from trxstation import config as cfgmod
from trxstation.channels import ChannelBus, ChannelRequest
from trxstation.channels import bus as B
from trxstation.channels.frames import FLAG_GAP, FLAG_RESUMED, Frame, decode, encode
from trxstation.channels.sdr import SdrSource
from trxstation.gateway.api.protocol import ProtocolError, parse_command
from trxstation.gateway.audio.sdr_audio import SdrAudio
from trxstation.modules.client import CallRefused
from trxstation.sdr import frames as F
from trxstation.sdr.service import CHANNEL_MAGIC, SdrService, audio_token

FAKE = [sys.executable, "-m", "trxstation.devtools.fake_sdr_core"]
TOKEN = audio_token("secret-des-essais")


class FakeBus:
    def __init__(self) -> None:
        self.connected = asyncio.Event()
        self.connected.set()
        self.sent: list[dict] = []
        self.on_call = self.on_connect = None

    async def client_message(self, **message) -> None:
        self.sent.append(message)


async def _until(cond, tries=200):
    for _ in range(tries):
        if cond():
            return True
        await asyncio.sleep(0.05)
    return False


def _svc(tmp_path, packets):
    sd = cfgmod.Sdr(enabled=True, serial="TEST1234", lines_per_s=10)
    return SdrService(sd, tmp_path, FakeBus(), core_prefix=FAKE, emit=lambda code, **kw: None,
                      audio_secret="secret-des-essais", audio_sink=packets.append)


def _open(n=1, freq=7_125_000, mode="usb", bw=2700, agc="slow"):
    return {"action": "channel", "args": {"op": "open", "id": n, "freq_hz": freq, "mode": mode, "bw_hz": bw, "agc": agc}}


# --------------------------------------------------------------------------- trames de type 5 de sdr-core

def test_chan_frame_of_sdr_core_is_parsed():
    pcm = struct.pack("<960h", *range(960))
    data = F.encode_chan(7, 16, 48_000, 1_766_000_000_123_456_789, 7_125_000.0, pcm)
    reader = F.FrameReader()
    frames = reader.feed(data[:10]) + reader.feed(data[10:])
    assert frames == [F.Chan(7, 16, 48_000, 1_766_000_000_123_456_789, 7_125_000.0, pcm)]


def test_chan_frame_of_wrong_size_is_refused():
    bad = F.encode_frame(F.TYPE_CHAN, F.CHAN_HEAD.pack(1, 0, 0, 0, 0.0) + bytes(100))
    with pytest.raises(F.FrameError):
        F.FrameReader().feed(bad)


# --------------------------------------------------------------------------- action « channel » du module

def test_channel_action_checks_every_field(tmp_path: Path):
    svc = _svc(tmp_path, [])

    async def scenario():
        bad = [{"op": "open", "id": 0}, {"op": "open", "id": True}, {"op": "x", "id": 1},
               _open(freq=-5)["args"], _open(mode="fm")["args"], _open(bw=50)["args"], _open(bw=20000)["args"],
               _open(agc="fast")["args"], _open(freq=7.1e6)["args"]]
        for args in bad:
            with pytest.raises(CallRefused):
                await svc.on_call({"action": "channel", "args": args})
        r = await svc.on_call(_open(3))
        assert [c["id"] for c in r["channels"]] == [3]
        for n in range(4, 4 + 31):
            await svc.on_call(_open(n))
        with pytest.raises(CallRefused):                     # 32 canaux au plus (borne de sdr-core)
            await svc.on_call(_open(99))
        await svc.on_call({"action": "channel", "args": {"op": "close", "id": 3}})
        return await svc.on_call({"action": "channel", "args": {"op": "list"}})
    r = asyncio.run(scenario())
    assert len(r["channels"]) == 31 and 3 not in [c["id"] for c in r["channels"]]


def test_a_client_cannot_send_the_channel_action():
    with pytest.raises(ProtocolError):
        parse_command(json.dumps({"cmd": "sdr", "id": 1, "action": "channel", "args": {"op": "list"}}))


def test_open_channels_keep_the_sdr_awake_and_load_suspends_them(tmp_path: Path):
    svc = _svc(tmp_path, [])
    svc._last_use -= 3600
    assert svc.idle_due()
    asyncio.run(svc.on_call(_open(1)))
    assert not svc.idle_due()                                # un canal ouvert : pas de veille
    svc.state["state"] = "running"
    svc._applied = 1                                         # bridé : plus de canal (comme plus de démodulation)
    assert svc.channels_view()[0]["state"] == "suspendu" and svc.channels_view()[0]["reason"] == "charge"
    svc._send_chan(F.Chan(1, 0, 0, 1, 7_125_000.0, bytes(1920)))
    assert svc.channels[1]["frames"] == 0


# --------------------------------------------------------------------------- de bout en bout, faux sdr-core

def test_background_channel_from_the_fake_core_reaches_the_bus(tmp_path: Path):
    packets: list[bytes] = []
    svc = _svc(tmp_path, packets)

    async def scenario():
        task = asyncio.ensure_future(svc.run())
        assert await _until(lambda: svc.state["state"] == "running")
        audio = SdrAudio(0, TOKEN, lambda: False)
        source = SdrSource(svc.on_call)
        bus = ChannelBus()
        bus.add_source(source)
        audio.on_channel = lambda raw: source.on_frame(decode(raw))
        source.update(svc.snapshot())
        assert source.covers(7_125_000) and not source.covers(9_000_000)
        sub = bus.subscribe(ChannelRequest("essai", source="sdr", freq_hz=7_125_000, mode="usb", bw_hz=2700,
                                           out_rate=12000))
        assert sub.state == B.ACTIVE and sub.channel_id == "sdr:1"
        assert await _until(lambda: len(packets) >= 20)
        for p in list(packets):
            assert audio.on_packet(p)
        got = [sub.get_nowait() for _ in range(5)]
        source.update(svc.snapshot())
        snap_on = svc.snapshot()["channels"]
        # centre déplacé loin (sans la garde du lot MC2c, comme une prise exclusive) : canal suspendu, puis repris
        await svc._set({"center_hz": 14_200_000}, check_channels=False)
        assert await _until(lambda: svc.channels[1]["state"] == "suspendu")
        source.update(svc.snapshot())
        suspended = (sub.state, sub.reason)
        await svc.on_call({"action": "set", "args": {"center_hz": 7_100_000}})
        assert await _until(lambda: svc.channels[1]["state"] == "actif")
        source.update(svc.snapshot())
        packets.clear()
        assert await _until(lambda: len(packets) >= 5)
        for p in list(packets):
            audio.on_packet(p)
        sub.close()
        await asyncio.sleep(0.2)
        closed = dict(svc.channels)
        bad = CHANNEL_MAGIC + bytes(16) + packets[0][20:]
        refused = audio.on_packet(bad)
        svc.stop()
        await asyncio.wait_for(task, 10)
        return got, snap_on, suspended, closed, refused, sub
    got, snap_on, suspended, closed, refused, sub = asyncio.run(scenario())
    assert all(f is not None for f in got)
    f = got[0]
    assert f.rate == 12000 and f.channel == "sdr:1" and f.freq_hz == 7_125_000 and f.mode == "usb"
    assert abs(f.utc_ns - time.time_ns()) < 30e9                         # heure à l'antenne, horloge du système
    x = np.frombuffer(b"".join(g.samples for g in got), dtype="<i2").astype(float)
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    assert abs(np.argmax(spec) * 12000 / len(x) - 1000) < 30            # le ton de 1 kHz du faux cœur
    assert snap_on[0]["state"] == "actif" and snap_on[0]["frames"] > 0
    assert suspended == (B.SUSPENDED, B.R_RANGE)
    assert closed == {}                                                  # plus d'usage : canal fermé dans le module
    assert refused is False                                              # jeton faux : trame ignorée


# --------------------------------------------------------------------------- source `sdr` seule

class Calls:
    def __init__(self, snap):
        self.snap, self.calls = snap, []

    async def __call__(self, data):
        self.calls.append(data)
        if data["action"] == "state":
            return self.snap
        return {"channels": []}


def _snap(**kw):
    return {"state": "running", "center": 7_100_000, "fs": 2_000_000, "channels": [], **kw}


def _ors2(index, n=960, flags=0, cid="sdr:1"):
    return Frame(channel=cid, seq=1, sample_index=index, utc_ns=1_766_000_000_000_000_000 + index * 20833,
                 rate=48000, format="pcm16", freq_hz=7_125_000, mode="usb", bw_hz=2700, flags=flags,
                 samples=bytes(2 * n))


def test_sdr_source_refusals_and_window():
    src = SdrSource(Calls(_snap()))
    assert src.descriptor()["ranges"] == [] and not src.covers(7_100_000)        # état pas encore lu
    src.update(_snap())
    assert src.descriptor()["ranges"] == [[6_150_000, 8_050_000]] and src.descriptor()["type"] == "tuned"
    req = dict(usage="u", source="sdr", freq_hz=7_125_000, mode="usb", bw_hz=2700)
    assert src.refusal(ChannelRequest(**req)) == ""
    assert src.refusal(ChannelRequest(**{**req, "mode": "fm"})) == B.R_MODE
    assert src.refusal(ChannelRequest(**{**req, "bw_hz": 50})) == B.R_WIDTH
    assert src.refusal(ChannelRequest(**{**req, "out_format": "iq32"})) == B.R_MODE        # IQ : lot MC2b
    src.update({"state": "idle", "center": 7_100_000, "fs": 2_000_000})
    assert not src.covers(7_100_000)


def test_sdr_source_reopens_forgotten_channels_and_follows_states():
    calls = Calls(_snap())

    async def scenario():
        src = SdrSource(calls)
        bus = ChannelBus()
        bus.add_source(src)
        src.update(_snap())
        sub = bus.subscribe(ChannelRequest("u", source="sdr", freq_hz=7_125_000, mode="usb", bw_hz=2700))
        await asyncio.sleep(0)
        opens = [c for c in calls.calls if c["args"]["op"] == "open"]
        src.update(_snap())                                  # module relancé : canal oublié, redemandé
        await asyncio.sleep(0)
        reopened = len([c for c in calls.calls if c["args"]["op"] == "open"])
        src.update(_snap(channels=[{"id": 1, "state": "suspendu", "reason": "hors_plage"}]))
        s1 = (sub.state, sub.reason)
        src.update(_snap(channels=[{"id": 1, "state": "actif", "reason": ""}]))
        s2 = sub.state
        src.update({"state": "error"})                      # module muet ou sdr-core en panne
        s3 = (sub.state, sub.reason)
        src.on_frame(_ors2(0))                              # trames revenues : le module est là
        s4 = sub.state
        sub.close()
        await asyncio.sleep(0)
        return opens, reopened, s1, s2, s3, s4
    opens, reopened, s1, s2, s3, s4 = asyncio.run(scenario())
    assert opens[0]["args"] == {"op": "open", "id": 1, "freq_hz": 7_125_000, "mode": "usb", "bw_hz": 2700,
                                "agc": "slow", "usage": "u", "retune": False}
    assert reopened == 2
    assert s1 == (B.SUSPENDED, B.R_RANGE) and s2 == B.ACTIVE
    assert s3 == (B.SUSPENDED, B.R_ABSENT) and s4 == B.ACTIVE
    assert calls.calls[-1]["args"] == {"op": "close", "id": 1}


def test_sdr_source_marks_gaps_from_the_sample_index():
    async def scenario():
        src = SdrSource(Calls(_snap()))
        bus = ChannelBus()
        bus.add_source(src)
        src.update(_snap())
        sub = bus.subscribe(ChannelRequest("u", source="sdr", freq_hz=7_125_000, mode="usb", bw_hz=2700,
                                           out_rate=48000))
        src.on_frame(_ors2(0))
        src.on_frame(_ors2(960))
        src.on_frame(_ors2(960 * 5))                         # 3 trames perdues
        src.on_frame(_ors2(960 * 6, flags=FLAG_RESUMED))
        src.on_frame(_ors2(0, cid="sdr:9"))                 # canal inconnu : ignoré
        src.on_frame(Frame(channel="sdr:1", seq=1, sample_index=960 * 7, utc_ns=0, rate=12000, format="pcm16",
                           freq_hz=None, mode=None, bw_hz=None, flags=0, samples=bytes(480)))   # cadence fausse
        frames = []
        while (f := sub.get_nowait()) is not None:
            frames.append(f)
        return frames, src
    frames, src = asyncio.run(scenario())
    assert [bool(f.flags & FLAG_GAP) for f in frames] == [False, False, True, False]
    assert frames[3].flags & FLAG_RESUMED
    assert src.refused == 2


def test_gateway_relays_channel_packets_only_with_the_token():
    audio = SdrAudio(0, TOKEN, lambda: False)
    got = []
    audio.on_channel = got.append
    data = encode(_ors2(0))
    assert audio.on_packet(CHANNEL_MAGIC + TOKEN + data) and got == [data]
    assert not audio.on_packet(CHANNEL_MAGIC + bytes(16) + data)
    assert not audio.on_packet(CHANNEL_MAGIC + TOKEN + bytes(9000))
    audio.on_channel = lambda raw: 1 / 0                    # relais en erreur : la réception continue
    assert audio.on_packet(CHANNEL_MAGIC + TOKEN + data)


# --------------------------------------------------------------------------- admission (lot MC2b)

def test_module_refuses_a_new_channel_above_the_load_limit(tmp_path: Path):
    svc = _svc(tmp_path, [])                                  # max_cpu_pct = 150 : limite d'admission 120 %

    async def scenario():
        svc.state["cpu_total"] = 110.0
        await svc.on_call(_open(1))                           # 110 + 3 = 113 : admis
        await svc.on_call(_open(2))                           # 110 + 6 = 116 : admis (le premier pas encore mesuré)
        with pytest.raises(CallRefused) as refused:
            await svc.on_call(_open(3))                       # 110 + 9 = 119... puis 122 : refusé
            await svc.on_call(_open(4))
        await svc.on_call(_open(1, freq=7_130_000))           # canal déjà ouvert : réglage changé, jamais refusé
        svc.state["cpu_total"] = 40.0
        svc._chan_unmeasured = 0                              # nouvelle mesure
        await svc.on_call(_open(5))
        return refused.value
    refused = asyncio.run(scenario())
    assert refused.code == "sdr_load" and "120 %" in str(refused)
    assert sorted(svc.channels) == [1, 2, 3, 5] and svc.channels[1]["freq_hz"] == 7_130_000


class Refusing(Calls):
    def __init__(self, snap):
        super().__init__(snap)
        self.refuse = True

    async def __call__(self, data):
        self.calls.append(data)
        if data["action"] == "channel" and data["args"]["op"] == "open" and self.refuse:
            raise CallRefused("sdr_load", "processeur")
        return self.snap if data["action"] == "state" else {"channels": []}


def test_sdr_source_refuses_or_waits_when_the_sdr_is_loaded():
    async def scenario():
        calls = Refusing(_snap(cpu_total=119.0, max_cpu_pct=150))
        src = SdrSource(calls)
        bus = ChannelBus()
        bus.add_source(src)
        src.update(calls.snap)
        req = ChannelRequest("u", source="sdr", freq_hz=7_125_000, mode="usb", bw_hz=2700)
        first = bus.subscribe(req)                            # 119 + 3 > 120 : refusé tout de suite
        calls.snap["cpu_total"] = 100.0
        src.update(calls.snap)
        sub = bus.subscribe(req)                              # admis ici, refusé par le module (mesure plus récente)
        await asyncio.sleep(0)
        waiting = (sub.state, sub.reason)
        calls.refuse = False
        src.update(calls.snap)                                # redemandé à chaque état lu
        await asyncio.sleep(0)
        calls.snap["channels"] = [{"id": 1, "state": "actif", "reason": ""}]
        src.update(calls.snap)
        return first, waiting, sub.state, len([c for c in calls.calls if c["action"] == "channel"])
    first, waiting, after, opens = asyncio.run(scenario())
    assert (first.state, first.reason) == (B.REFUSED, B.R_LOAD)
    assert waiting == (B.SUSPENDED, B.R_LOAD)
    assert after == B.ACTIVE and opens == 2


# --------------------------------------------------------------------------- lot MC2c : vue gardée, exclusivité, recalage

def _running(svc, center=7_100_000):
    svc.state["state"] = "running"
    svc.settings.center_hz = center
    svc.settings.dfreq_hz = center


def test_center_move_that_drops_channels_in_use_is_refused(tmp_path: Path):
    svc = _svc(tmp_path, [])
    _running(svc)

    async def scenario():
        await svc.on_call({"action": "channel", "args": {**_open(1)["args"], "usage": "sstv"}})
        svc.channels[1]["state"] = "actif"
        with pytest.raises(CallRefused) as refused:
            await svc.on_call({"action": "set", "args": {"center_hz": 14_200_000, "dfreq_hz": 14_200_000}})
        await svc.on_call({"action": "set", "args": {"center_hz": 7_300_000, "dfreq_hz": 7_300_000}})  # garde le canal
        kept = svc.settings.center_hz
        svc.channels[1]["state"] = "suspendu"                 # canal pas en service : rien à garder
        await svc.on_call({"action": "set", "args": {"center_hz": 14_200_000, "dfreq_hz": 14_200_000}})
        return refused.value, kept
    refused, kept = asyncio.run(scenario())
    assert refused.code == "sdr_channels" and str(refused) == "sstv 7.125 MHz"
    assert kept == 7_300_000 and svc.settings.center_hz == 14_200_000


def test_exclusive_take_suspends_the_channels_and_frees_the_view(tmp_path: Path):
    svc = _svc(tmp_path, [])
    _running(svc)

    async def scenario():
        await svc.on_call(_open(1))
        svc.channels[1]["state"] = "actif"
        await svc.on_call({"action": "use", "args": {"on": True, "reserved": True}})    # diffusion : SDR pris
        view = svc.channels_view()[0]
        await svc.on_call({"action": "set", "args": {"center_hz": 14_200_000, "dfreq_hz": 14_200_000}})  # admis
        moved = svc.settings.center_hz
        await svc.on_call({"action": "use", "args": {"on": False, "reserved": False}})
        return view, moved, svc.channels_view()[0]
    view, moved, after = asyncio.run(scenario())
    assert (view["state"], view["reason"]) == ("suspendu", "source_reservee")
    assert moved == 14_200_000 and after["reason"] != "source_reservee"


def test_watch_retunes_a_free_sdr_only_when_asked_and_nobody_uses_it(tmp_path: Path):
    svc = _svc(tmp_path, [])
    _running(svc, center=7_100_000)
    t = [1_000_000.0]
    svc.clock = lambda: t[0]

    async def scenario():
        svc._use_until = 0
        await svc.on_call({"action": "channel", "args": {**_open(1, freq=3_735_000, mode="lsb")["args"],
                                                          "usage": "sstv", "retune": False}})
        await svc._veille_retune()
        untouched = svc.settings.center_hz                    # sans « retune » : jamais recalé
        await svc.on_call({"action": "channel", "args": {**_open(2, freq=3_735_000, mode="lsb")["args"],
                                                          "usage": "sstv", "retune": True}})
        svc.note_use(True)                                    # un opérateur affiche le SDR : rien
        await svc._veille_retune()
        with_operator = svc.settings.center_hz
        t[0] += 120                                           # bail « use » passé : plus personne
        await svc._veille_retune()
        return untouched, with_operator, svc.settings.center_hz, svc.settings.dfreq_hz
    untouched, with_operator, center, dfreq = asyncio.run(scenario())
    assert untouched == 7_100_000 and with_operator == 7_100_000
    assert center == 3_635_000 and dfreq == 3_735_000


def test_sdr_source_passes_usage_and_retune_and_maps_reserved():
    calls = Calls(_snap())

    async def scenario():
        src = SdrSource(calls)
        bus = ChannelBus()
        bus.add_source(src)
        src.update(_snap())
        sub = bus.subscribe(ChannelRequest("sstv", source="sdr", freq_hz=7_125_000, mode="lsb", bw_hz=3000,
                                           retune=True))
        await asyncio.sleep(0)
        src.update(_snap(channels=[{"id": 1, "state": "suspendu", "reason": "source_reservee"}]))
        return calls.calls, (sub.state, sub.reason)
    got, st = asyncio.run(scenario())
    opened = [c["args"] for c in got if c["action"] == "channel"][0]
    assert opened["usage"] == "sstv" and opened["retune"] is True
    assert st == (B.SUSPENDED, B.R_RESERVED)
