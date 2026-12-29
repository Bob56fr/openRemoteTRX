# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""SSTV lot SS6 (docs/sstv-cahier-des-charges.md § 22) : réception par le canal du SDR (source `sdr` du bus, lot MC2a),
état des canaux poussé aux clients (hors de la bande du SDR, SDR arrêté, station chargée). Réception seule."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import numpy as np

from trxstation.channels import ChannelBus
from trxstation.channels.frames import Frame
from trxstation.channels.rig import RigSource
from trxstation.channels.sdr import SdrSource
from trxstation.sstv import modes as M
from trxstation.sstv.clients import SstvClients
from trxstation.sstv.encoder import encode
from trxstation.sstv.gallery import Gallery
from trxstation.sstv.service import SstvReceiver

from test_sstv_ss1a import card

T0 = 1_766_000_000_000_000_000


class Module:
    """Module SDR joué : état publié et action « channel »."""

    def __init__(self, center: int):
        self.snap = {"state": "running", "center": center, "fs": 2_000_000, "channels": []}
        self.calls = []

    async def __call__(self, data):
        self.calls.append(data)
        args = data.get("args") or {}
        if data["action"] == "channel" and args.get("op") == "open":
            self.snap["channels"] = [{"id": args["id"], "state": "actif", "reason": ""}]
        return self.snap


def _cfg(**kw):
    base = dict(rx_watch=True, rx_source="sdr", sdr_freq=14_230_000, gallery_max=100, discard_partial=True,
                partial_min_pct=20)
    base.update(kw)
    return SimpleNamespace(**base)


def _station(tmp_path, cfg, center=14_200_000):
    module = Module(center)
    sdr = SdrSource(module)
    bus = ChannelBus()
    bus.add_source(RigSource(lambda: SimpleNamespace(frequency_hz=7_100_000, mode="LSB", passband_hz=3000)))
    bus.add_source(sdr)
    sdr.update(module.snap)
    rx = SstvReceiver(bus, cfg, Gallery(tmp_path / "galerie", cfg.gallery_max))
    return module, sdr, bus, rx


async def _play_sdr(sdr: SdrSource, x48: np.ndarray, channel: str = "sdr:1"):
    pcm = (np.clip(x48, -1, 0.99) * 32767).astype("<i2")
    for k in range(len(pcm) // 960):
        sdr.on_frame(Frame(channel=channel, seq=k + 1, sample_index=k * 960, utc_ns=T0 + k * 20_000_000, rate=48000,
                           format="pcm16", freq_hz=14_230_000, mode="usb", bw_hz=3000, flags=0,
                           samples=pcm[k * 960:(k + 1) * 960].tobytes()))
        if k % 25 == 0:
            await asyncio.sleep(0)
    for _ in range(20):
        await asyncio.sleep(0.01)


def test_image_received_by_the_sdr_channel_enters_the_gallery_marked_sdr(tmp_path):
    async def scenario():
        module, sdr, bus, rx = _station(tmp_path, _cfg())
        rx.tick()
        await asyncio.sleep(0)
        opened = [c["args"] for c in module.calls if c["action"] == "channel"]
        m = M.BY_NAME["robot36"]
        x = np.concatenate((np.zeros(48000), encode(m, card(m), 48000), np.zeros(48000 * 12)))
        await _play_sdr(sdr, x)
        for w in rx.workers.values():
            w.task.cancel()
        return opened, rx
    opened, rx = asyncio.run(scenario())
    assert opened == [{"op": "open", "id": 1, "freq_hz": 14_230_000, "mode": "usb", "bw_hz": 3000, "agc": "slow",
                       "usage": "sstv", "retune": False}]
    assert len(rx.gallery.entries) == 1
    e = rx.gallery.entries[0]
    assert (e["mode"], e["status"], e["freq_hz"], e["source"]) == ("robot36", "complete", 14_230_000, "sdr")
    assert abs(e["utc_ns"] / 1e9 - (T0 / 1e9 + 1.0 + M.header_ms() / 1000)) < 0.1     # heure à l'antenne du SDR


def test_channel_state_changes_are_pushed_to_the_viewers(tmp_path):
    async def scenario():
        module, sdr, bus, rx = _station(tmp_path, _cfg(rx_watch=False, rx_source="both"), center=7_100_000)
        clients = SstvClients(rx)
        pushed = []
        first = clients.join("c1", pushed.append)                    # canaux ouverts tout de suite
        await asyncio.sleep(0)
        out = [m for m in pushed if m.get("event") == "state"]
        module.snap["center"] = 14_200_000                          # centre du SDR remis sur la fréquence
        sdr.update(module.snap)
        rx.tick()
        back = [m for m in pushed if m.get("event") == "state"][len(out):]
        rx.tick()                                                   # rien de changé : rien de poussé
        again = len([m for m in pushed if m.get("event") == "state"])
        module.snap["state"] = "idle"                               # module en veille ou sdr-core arrêté
        sdr.update(module.snap)
        rx.tick()
        absent = [m for m in pushed if m.get("event") == "state"][-1]
        clients.leave("c1")
        for w in rx.workers.values():
            w.task.cancel()
        return first, back, again, absent, len([m for m in pushed if m.get("event") == "state"])
    first, back, again, absent, total = asyncio.run(scenario())
    chans = {c["source"]: c for c in first["channels"]}
    assert chans["sdr"] == {"source": "sdr", "state": "suspendu", "reason": "hors_plage", "freq_hz": 14_230_000}
    assert chans["rig"]["state"] == "actif" and chans["rig"]["freq_hz"] is None
    assert back and {c["source"]: c["state"] for c in back[-1]["sstv"]["channels"]} == {"rig": "actif", "sdr": "actif"}
    assert again == total - 1                                       # un seul message de plus : la veille du SDR
    sdr_state = {c["source"]: c for c in absent["sstv"]["channels"]}["sdr"]
    assert (sdr_state["state"], sdr_state["reason"]) == ("suspendu", "source_absente")
