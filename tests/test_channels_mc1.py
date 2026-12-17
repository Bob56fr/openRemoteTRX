# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Bus de canaux, lot MC1 (docs/canaux-cahier-des-charges.md) : format ORS2, conversion, source `rig`, horodatage,
trous, drapeau d'émission, usage lent, états, branchement dans la passerelle."""
from __future__ import annotations

import asyncio
import json
import random
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from trxstation.channels import ChannelBus, ChannelRequest
from trxstation.channels import bus as B
from trxstation.channels.frames import (FLAG_GAP, FLAG_RESUMED, FLAG_TX, Frame, FrameError, decode, encode,
                                        frame_length)
from trxstation.channels.resample import Decimator
from trxstation.channels.rig import RigSource

VECTORS = json.loads((Path(__file__).parent / "protocol" / "channels_vectors.json").read_text(encoding="utf-8"))
T0 = 1_766_000_000.0                       # origine VRAIE du son (heure à l'antenne du premier échantillon)


# --------------------------------------------------------------------------- format ORS2

def _frame(d: dict) -> Frame:
    return Frame(channel=d["channel"], seq=d["seq"], sample_index=d["sample_index"], utc_ns=d["utc_ns"],
                 rate=d["rate"], format=d["format"], freq_hz=d["freq_hz"], mode=d["mode"], bw_hz=d["bw_hz"],
                 flags=d["flags"], samples=bytes.fromhex(d["samples_hex"]))


@pytest.mark.parametrize("vec", VECTORS["valid"], ids=lambda v: v["name"])
def test_valid_vectors_decode_to_the_documented_fields(vec):
    assert decode(bytes.fromhex(vec["hex"])) == _frame(vec["frame"])


def test_encoder_produces_the_vectors_byte_for_byte():
    for vec in VECTORS["valid"]:
        if "plus long" not in vec["name"]:
            assert encode(_frame(vec["frame"])).hex() == vec["hex"], vec["name"]


@pytest.mark.parametrize("vec", VECTORS["invalid"], ids=lambda v: v["name"])
def test_invalid_vectors_are_refused(vec):
    with pytest.raises(FrameError):
        decode(bytes.fromhex(vec["hex"]))


def test_unknown_type_is_skipped_and_a_stream_can_be_cut_into_frames():
    skip = bytes.fromhex(VECTORS["skip"][0]["hex"])
    assert decode(skip) is None
    stream = b"".join(bytes.fromhex(v["hex"]) for v in VECTORS["valid"][:2]) + skip
    out, pos = [], 0
    while pos < len(stream):
        n = frame_length(stream[pos:])
        out.append(decode(stream[pos:pos + n]))
        pos += n
    assert [f.channel if f else None for f in out] == ["rig", "sdr:2", None]
    assert frame_length(stream[:11]) is None


# --------------------------------------------------------------------------- conversion

def test_decimator_output_is_continuous_across_frames_and_filters_aliases():
    t = np.arange(48000 * 2) / 48000
    x = (0.5 * np.sin(2 * np.pi * 1000 * t) + 0.5 * np.sin(2 * np.pi * 10000 * t)).astype(np.float32)
    whole = Decimator(12000).process(x)
    d = Decimator(12000)
    parts = np.concatenate([d.process(x[i:i + 960]) for i in range(0, len(x), 960)])
    assert np.allclose(whole, parts, atol=1e-6)
    spec = np.abs(np.fft.rfft(parts[4000:16000] * np.hanning(12000)))
    f = np.fft.rfftfreq(12000, 1 / 12000)
    tone = spec[np.argmin(abs(f - 1000))]
    alias = spec[np.argmin(abs(f - 2000))]                       # 10 kHz replié en 2 kHz s'il n'était pas filtré
    assert 20 * np.log10(alias / tone) < -60


# --------------------------------------------------------------------------- source `rig`

class Clock:
    def __init__(self, t: float = 0.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


def _rig(**kw):
    state = SimpleNamespace(frequency_hz=14_074_000, mode="PKTUSB", passband_hz=3000)
    wall = Clock(T0)
    kw.setdefault("clock", wall)
    return RigSource(lambda: state, **kw), state, wall


def _run(rig: RigSource, wall: Clock, frames: int, *, latency: float = 0.0, jitter: float = 0.03, start: int = 0,
         signal=None, seed: int = 1):
    rnd = random.Random(seed)
    for k in range(start, start + frames):
        end = T0 + (k + 1) * 960 / 48000                          # fin VRAIE de la trame
        wall.t = end + latency + (0.0 if k % 7 == 0 else rnd.uniform(0, jitter))
        x = signal[k * 960:(k + 1) * 960] if signal is not None else np.zeros(960)
        rig.feed((np.clip(x, -1, 0.99997) * 32768).astype("<i2").tobytes())


def _drain(sub) -> list[Frame]:
    out = []
    while (f := sub.get_nowait()) is not None:
        out.append(f)
    return out


@pytest.mark.parametrize("latency", [0.0, 0.085])
def test_rig_frames_carry_the_antenna_time_with_capture_delay_and_filter_delay_removed(latency):
    n = 48000 * 6
    click = 48000 * 4 + 123                                       # un clic à un instant connu
    signal = np.zeros(n)
    signal[click] = 0.9
    rig, _state, wall = _rig(latency_s=lambda: latency)
    bus = ChannelBus()
    bus.add_source(rig)
    sub = bus.subscribe(ChannelRequest("ft8", category="poste", out_rate=12000, out_format="f32"), maxlen=1000)
    _run(rig, wall, n // 960, latency=latency, signal=signal)
    frames = _drain(sub)
    assert len(frames) == n // 960
    best = max(((f, i, v) for f in frames for i, v in enumerate(np.frombuffer(f.samples, "<f4"))),
               key=lambda item: item[2])
    f, i, _v = best
    seen = f.utc_ns / 1e9 + i / 12000
    assert abs(seen - (T0 + click / 48000)) < 0.002              # bien sous les 50 ms du contrat (§ 6.1)
    assert f.freq_hz == 14_074_000 and f.mode == "PKTUSB" and f.bw_hz == 3000 and f.channel == "rig"
    assert all(b.sample_index - a.sample_index == 240 for a, b in zip(frames, frames[1:]))
    assert [x.seq for x in frames] == list(range(len(frames)))


def test_two_rates_share_the_rig_channel_with_consistent_indexes():
    rig, _s, wall = _rig()
    bus = ChannelBus()
    bus.add_source(rig)
    a = bus.subscribe(ChannelRequest("ft8", out_rate=12000))
    b = bus.subscribe(ChannelRequest("listen:bob", category="operateur", out_rate=48000, out_format="f32"))
    assert a.channel is b.channel and a.channel_id == "rig" and len(bus.channels) == 1
    _run(rig, wall, 20)
    fa, fb = _drain(a), _drain(b)
    assert [f.sample_index * 4 for f in fa] == [f.sample_index for f in fb]
    assert all(abs(x.utc_ns - y.utc_ns) < 4e6 for x, y in zip(fa, fb))     # retards de filtre différents, même heure
    assert fa[0].format == "pcm16" and len(fa[0].samples) == 480
    a.close()
    assert len(bus.channels) == 1
    b.close()
    assert not bus.channels and rig.channel is None
    rig.feed(bytes(1920))                                          # plus aucun usage : rien ne se passe


def test_transmission_marks_frames_during_and_one_second_after_without_cutting():
    mono = Clock(100.0)
    tx = {"on": False}
    rig, _s, wall = _rig()
    bus = ChannelBus(tx_active=lambda: tx["on"], clock=mono)
    bus.add_source(rig)
    sub = bus.subscribe(ChannelRequest("ft8"), maxlen=1000)
    flags = []
    for k in range(200):
        tx["on"] = 50 <= k < 100
        mono.t = 100.0 + k * 0.02
        _run(rig, wall, 1, start=k)
        flags.append(_drain(sub)[0].tx)
    assert flags[:50] == [False] * 50
    assert all(flags[50:149])                                      # émission puis 1 s (50 trames) après
    assert flags[151:] == [False] * 49                             # (la trame de la limite exacte : arrondi)


def test_unreadable_ptt_state_marks_frames_as_transmitting():
    def broken():
        raise RuntimeError("état illisible")
    rig, _s, wall = _rig()
    bus = ChannelBus(tx_active=broken)
    bus.add_source(rig)
    sub = bus.subscribe(ChannelRequest("ft8"))
    _run(rig, wall, 1)
    assert sub.get_nowait().tx


def test_dropped_card_frames_make_a_gap_and_jump_the_index_xruns_only_flag():
    counters = {"over": 0, "xrun": 0}
    rig, _s, wall = _rig(overruns=lambda: counters["over"], xruns=lambda: counters["xrun"])
    bus = ChannelBus()
    bus.add_source(rig)
    sub = bus.subscribe(ChannelRequest("sstv"), maxlen=1000)
    _run(rig, wall, 5)
    counters["over"] = 2
    _run(rig, wall, 1, start=7)                                    # deux trames jetées par la file de la carte
    counters["xrun"] = 1
    _run(rig, wall, 1, start=8)
    frames = _drain(sub)
    assert not any(f.gap for f in frames[:5])
    assert frames[5].gap and frames[5].sample_index - frames[4].sample_index == 240 + 2 * 240
    assert frames[6].gap and frames[6].sample_index - frames[5].sample_index == 240


def test_missing_card_suspends_the_channel_then_resumes_with_flags():
    present = {"ok": True}
    rig, _s, wall = _rig(available=lambda: present["ok"])
    bus = ChannelBus()
    bus.add_source(rig)
    sub = bus.subscribe(ChannelRequest("ft8"), maxlen=1000)
    _run(rig, wall, 3)
    present["ok"] = False
    _run(rig, wall, 3, start=3)
    assert (sub.state, sub.reason) == (B.SUSPENDED, B.R_ABSENT)
    assert len(_drain(sub)) == 3
    present["ok"] = True
    _run(rig, wall, 3, start=6)
    frames = _drain(sub)
    assert sub.state == B.ACTIVE and len(frames) == 3
    assert frames[0].flags & FLAG_RESUMED and frames[0].flags & FLAG_GAP
    assert not frames[1].resumed


def test_slow_usage_never_blocks_the_source_and_sees_the_loss():
    rig, _s, wall = _rig()
    bus = ChannelBus()
    bus.add_source(rig)
    sub = bus.subscribe(ChannelRequest("ft8"), maxlen=5)
    _run(rig, wall, 20)
    frames = _drain(sub)
    assert len(frames) == 5 and sub.dropped == 15
    assert frames[0].seq == 15


def test_a_failing_usage_conversion_or_state_never_stops_the_rig():
    def broken():
        raise RuntimeError("lecture impossible")
    rig = RigSource(broken, clock=Clock(T0))
    bus = ChannelBus()
    bus.add_source(rig)
    sub = bus.subscribe(ChannelRequest("ft8"))
    rig.feed(bytes(1920))
    f = sub.get_nowait()
    assert f is not None and f.freq_hz is None and f.mode is None
    rig.feed(b"\x01")                                              # trame impossible : ignorée, sans exception
    rig.feed(bytes(1920))
    assert sub.get_nowait() is not None


def test_requests_refusals_and_waiting():
    rig, _s, _w = _rig()
    bus = ChannelBus()
    bus.add_source(rig)
    assert bus.subscribe(ChannelRequest("x", out_format="iq32")).state == B.REFUSED
    assert bus.subscribe(ChannelRequest("x", source="auto")).reason == B.R_NO_SOURCE
    auto = bus.subscribe(ChannelRequest("ft8", source="auto", freq_hz=14_075_000))
    assert auto.channel_id == "rig"                                # le poste couvre la fréquence : canal `rig`
    waiting = bus.subscribe(ChannelRequest("sstv", source="sdr", freq_hz=14_230_000, mode="usb"))
    assert waiting.state == B.WAITING and bus.snapshot()["waiting"] == ["sstv"]
    waiting.close()
    assert bus.snapshot()["waiting"] == []
    for bad in (dict(out_rate=11025), dict(out_format="mp3"), dict(category="x"), dict(agc="vite"),
                dict(freq_hz=-1)):
        with pytest.raises(ValueError):
            bus.subscribe(ChannelRequest("x", **bad))
    with pytest.raises(ValueError):
        bus.add_source(rig)


def test_get_waits_for_a_frame_and_returns_none_when_closed():
    async def scenario():
        rig, _s, wall = _rig()
        bus = ChannelBus()
        bus.add_source(rig)
        sub = bus.subscribe(ChannelRequest("ft8"))
        loop = asyncio.get_running_loop()
        loop.call_later(0.01, lambda: _run(rig, wall, 1))
        frame = await sub.get(timeout=1)
        assert frame is not None and frame.channel == "rig"
        assert await sub.get(timeout=0.01) is None
        loop.call_later(0.01, sub.close)
        assert await sub.get() is None
    asyncio.run(scenario())


# --------------------------------------------------------------------------- passerelle

def test_gateway_wires_the_rig_channel_on_the_received_sound():
    from trxstation.gateway.audio.hub import RxHub
    from trxstation.gateway.main import _start_channels

    class Src:
        overruns = xruns = 0
        latency = 0.0
    hub = RxHub(Src())
    pipeline = SimpleNamespace(source=Src(), hub=hub)
    link = SimpleNamespace(state=SimpleNamespace(frequency_hz=7_074_000, mode="PKTUSB", passband_hz=3000))
    snap = {"state": "RX", "local_tx": False}
    ctrl = SimpleNamespace(snapshot=lambda: SimpleNamespace(**snap))
    bus = _start_channels(pipeline, link, ctrl)
    assert len(hub.taps) == 1
    sub = bus.subscribe(ChannelRequest("ft8", category="poste"))
    hub.publish(bytes(1920))
    snap["local_tx"] = True                                        # émission au micro du poste : marquée aussi
    hub.publish(bytes(1920))
    a, b = sub.get_nowait(), sub.get_nowait()
    assert a.freq_hz == 7_074_000 and not a.tx and b.tx
    assert bus.snapshot()["channels"][0]["usages"] == ["ft8"]
