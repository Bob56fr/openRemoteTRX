# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""SSTV, lot SS1a (docs/sstv-cahier-des-charges.md) : table des modes, encodeur, décodeur (VIS, lignes, pente, bruit),
service de réception sur le bus de canaux (image rangée, jetée pendant une émission, trop courte, veille), galerie,
réglages [sstv]."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import numpy as np
import pytest

from trxstation.channels import ChannelBus
from trxstation.channels.rig import RigSource
from trxstation.sstv import modes as M
from trxstation.sstv.decoder import RATE, Decoder, End, Rows, Start
from trxstation.sstv.encoder import encode
from trxstation.sstv.gallery import Gallery
from trxstation.sstv.service import SstvReceiver

# Durées des images (sans en-tête VIS) d'après les spécifications publiées des modes
EXPECTED_S = {"robot36": 36.0, "robot72": 72.0, "martin1": 114.3, "martin2": 58.1, "scottie1": 109.6,
              "scottie2": 71.1, "scottiedx": 268.9, "pd50": 49.7, "pd90": 90.0, "pd120": 126.1, "pd160": 160.9,
              "pd180": 187.1, "pd240": 248.0, "pd290": 288.7, "sc2_180": 182.0}


def card(mode: M.Mode) -> np.ndarray:
    """Mire : barres de couleur en haut, dégradé de gris en bas."""
    h, w = mode.height, mode.width
    img = np.zeros((h, w, 3), dtype=np.uint8)
    bars = [(255, 255, 255), (255, 255, 0), (0, 255, 255), (0, 255, 0), (255, 0, 255), (255, 0, 0), (0, 0, 255),
            (0, 0, 0)]
    for i, c in enumerate(bars):
        img[: h // 2, i * w // 8:(i + 1) * w // 8] = c
    img[h // 2:] = np.linspace(0, 255, w).astype(np.uint8)[None, :, None]
    return img


def run_decoder(x: np.ndarray, frame: int = 240) -> list:
    dec = Decoder(RATE)
    events = []
    for i in range(0, len(x), frame):
        events += dec.feed(x[i:i + frame])
    return events


def noisy(x: np.ndarray, snr_db: float, seed: int = 3) -> np.ndarray:
    rng = np.random.default_rng(seed)
    p = np.mean(x ** 2)
    return x + rng.normal(0, np.sqrt(p / 10 ** (snr_db / 10)), len(x))


# --------------------------------------------------------------------------- table

def test_mode_table_durations_vis_and_transmit_list():
    assert set(EXPECTED_S) == set(M.BY_NAME)
    for m in M.MODES:
        assert abs(m.image_s - EXPECTED_S[m.name]) < 0.5, m.name
        assert m.height % m.lines_per_unit == 0
        assert all(0 <= s < m.unit_ms for s in m.syncs)
        assert m.sync_ms > 0, m.name
    assert len(M.BY_VIS) == len(M.MODES)
    assert [m.name for m in M.TX_MODES] == ["robot36", "martin1", "martin2", "scottie1", "scottie2", "pd50", "pd90"]
    assert {(m.width, m.height) for m in M.TX_MODES} == {(320, 256), (320, 240)}   # deux formats d'image (§ 3)
    assert M.vis_bits(44) == [0, 0, 1, 1, 0, 1, 0, 1]     # Martin M1 : 0101100, parité paire


def test_encoder_length_and_refusal_of_a_wrong_size():
    m = M.BY_NAME["martin2"]
    x = encode(m, card(m), 12000)
    assert abs(len(x) / 12000 - m.total_s) < 0.01
    assert np.max(np.abs(x)) <= 0.7 + 1e-6
    with pytest.raises(ValueError):
        encode(m, np.zeros((240, 320, 3), np.uint8))


# --------------------------------------------------------------------------- décodeur

@pytest.mark.parametrize("name", sorted(M.BY_NAME))
def test_vis_header_is_recognised_for_every_mode(name):
    m = M.BY_NAME[name]
    x = encode(m, card(m), RATE)
    head = int((M.header_ms() + 4 * m.unit_ms) * RATE / 1000)
    starts = [e for e in run_decoder(noisy(np.concatenate((np.zeros(3000), x[:head])), 15)) if isinstance(e, Start)]
    assert [s.mode.name for s in starts] == [name]
    assert abs(starts[0].sample - (3000 + M.header_ms() * RATE / 1000)) < 0.003 * RATE


@pytest.mark.parametrize("name", ["robot36", "martin2", "scottie2", "pd50"])
def test_full_image_decodes_with_noise(name):
    m = M.BY_NAME[name]
    ref = card(m)
    x = np.concatenate((np.zeros(6000), encode(m, ref, RATE), np.zeros(6000)))
    events = run_decoder(noisy(x, 20))
    ends = [e for e in events if isinstance(e, End)]
    assert len(ends) == 1 and ends[0].status == "complete" and ends[0].lines == m.height
    err = np.abs(ends[0].image.astype(int) - ref.astype(int))
    assert np.median(err) < 8 and np.mean(err) < 16, (np.median(err), np.mean(err))
    rows = [e for e in events if isinstance(e, Rows)]
    assert sum(len(r.rgb) for r in rows) == m.height                 # aperçu ligne par ligne


def test_sender_clock_error_is_corrected_slant():
    m = M.BY_NAME["martin2"]
    ref = card(m)
    x = encode(m, ref, int(RATE * 1.003))                              # émetteur 0,3 % trop lent pour nous
    ends = [e for e in run_decoder(np.concatenate((np.zeros(3000), x, np.zeros(6000)))) if isinstance(e, End)]
    assert ends and ends[0].lines == m.height
    left = ends[0].image[:, :, :].astype(int)
    err = np.abs(left - ref.astype(int))
    assert np.median(err) < 8, (np.median(err), [np.median(err[i:i+32]) for i in range(0, 256, 32)], ends[0].status, ends[0].reason)


def test_lost_signal_closes_the_image_as_incomplete():
    m = M.BY_NAME["martin2"]
    x = encode(m, card(m), RATE)
    cut = int((M.header_ms() / 1000 + 0.3 * m.image_s) * RATE)
    ends = [e for e in run_decoder(np.concatenate((x[:cut], np.zeros(RATE * 10)))) if isinstance(e, End)]
    assert len(ends) == 1 and ends[0].status == "incomplete" and ends[0].reason == "signal_perdu"
    assert 0.25 < ends[0].fraction < 0.35


def test_new_header_closes_the_current_image():
    a, b = M.BY_NAME["robot36"], M.BY_NAME["martin2"]
    xa = encode(a, card(a), RATE)
    xb = encode(b, card(b), RATE)
    half = int((M.header_ms() / 1000 + 0.5 * a.image_s) * RATE)
    events = run_decoder(np.concatenate((xa[:half], xb, np.zeros(3000))))
    ends = [e for e in events if isinstance(e, End)]
    assert [(e.mode.name, e.reason) for e in ends] == [("robot36", "nouvelle_image"), ("martin2", "")]


def test_noise_alone_finds_nothing():
    rng = np.random.default_rng(1)
    assert run_decoder(rng.normal(0, 0.3, RATE * 30)) == []


# --------------------------------------------------------------------------- galerie

def test_gallery_keeps_at_most_max_images_and_respects_keep(tmp_path):
    g = Gallery(tmp_path, max_images=3)
    img = np.zeros((4, 4, 3), np.uint8)
    ids = [g.add(img, utc_ns=1_766_000_000_000_000_000 + i * 10 ** 9, freq_hz=14_230_000, mode="martin1",
                 source="rig", status="complete", lines=4, height=4)["id"] for i in range(3)]
    assert g.keep(ids[0])
    g.add(img, utc_ns=1_766_000_100_000_000_000, freq_hz=None, mode="pd90", source="rig", status="incomplete",
          lines=2, height=4)
    assert [e["id"] for e in g.entries][0] == ids[0] and ids[1] not in [e["id"] for e in g.entries]
    assert not (tmp_path / f"{ids[1]}.png").exists()
    assert Gallery(tmp_path, 3).entries == g.entries                  # index relu
    assert g.path("../../etc/passwd") is None and g.path(ids[0]) is not None
    assert g.delete(ids[0]) and not g.delete(ids[0])


# --------------------------------------------------------------------------- service sur le bus de canaux

def _cfg(**kw):
    base = dict(rx_watch=True, rx_source="rig", sdr_freq=14_230_000, gallery_max=100, discard_partial=True,
                partial_min_pct=20)
    base.update(kw)
    return SimpleNamespace(**base)


async def _play(rig: RigSource, x48: np.ndarray, *, tx_at: tuple[int, int] | None = None, tx=None):
    """Son à 48 kHz donné au canal `rig` trame par trame (20 ms), en laissant tourner les usages."""
    clock = {"t": 1_766_000_000.0}
    rig._clock = lambda: clock["t"]
    for k in range(0, len(x48) // 960):
        if tx is not None:
            tx["on"] = tx_at is not None and tx_at[0] <= k < tx_at[1]
        clock["t"] += 0.02
        rig.feed((np.clip(x48[k * 960:(k + 1) * 960], -1, 0.99) * 32767).astype("<i2").tobytes())
        if k % 25 == 0:
            await asyncio.sleep(0)
    for _ in range(20):
        await asyncio.sleep(0.01)


def _station(tmp_path, cfg, tx=None):
    state = SimpleNamespace(frequency_hz=14_230_000, mode="USB", passband_hz=3000)
    rig = RigSource(lambda: state)
    bus = ChannelBus(tx_active=(lambda: tx["on"]) if tx is not None else (lambda: False))
    bus.add_source(rig)
    rx = SstvReceiver(bus, cfg, Gallery(tmp_path / "galerie", cfg.gallery_max))
    return bus, rig, rx


def _audio48(name: str, cut: float | None = None) -> np.ndarray:
    m = M.BY_NAME[name]
    x = encode(m, card(m), 48000)
    if cut is not None:
        x = x[:int((M.header_ms() / 1000 + cut * m.image_s) * 48000)]
    return np.concatenate((np.zeros(48000), x, np.zeros(48000 * 12)))


def test_watch_decodes_from_the_rig_channel_into_the_gallery(tmp_path):
    async def scenario():
        bus, rig, rx = _station(tmp_path, _cfg())
        rx.tick()
        assert bus.snapshot()["channels"][0]["usages"] == ["sstv"]
        await _play(rig, _audio48("robot36"))
        assert len(rx.gallery.entries) == 1
        e = rx.gallery.entries[0]
        assert (e["mode"], e["status"], e["freq_hz"], e["source"]) == ("robot36", "complete", 14_230_000, "rig")
        assert rx.last[0]["id"] == e["id"]
        assert abs(e["utc_ns"] / 1e9 - (1_766_000_000.0 + 1.0 + M.header_ms() / 1000)) < 0.1
    asyncio.run(scenario())


def test_image_overlapping_a_transmission_is_discarded(tmp_path):
    async def scenario():
        tx = {"on": False}
        bus, rig, rx = _station(tmp_path, _cfg(), tx=tx)
        rx.tick()
        await _play(rig, _audio48("robot36"), tx_at=(900, 950), tx=tx)      # émission au milieu de l'image
        assert rx.gallery.entries == []
        assert rx.last[0]["status"] == "discarded" and rx.last[0]["reason"] == "emission"
    asyncio.run(scenario())


@pytest.mark.parametrize("discard,kept", [(True, 0), (False, 1)])
def test_too_short_image_follows_the_setting(tmp_path, discard, kept):
    async def scenario():
        bus, rig, rx = _station(tmp_path, _cfg(discard_partial=discard))
        rx.tick()
        await _play(rig, _audio48("robot36", cut=0.1))
        assert len(rx.gallery.entries) == kept
        assert rx.last[0]["status"] == ("discarded" if discard else "incomplete")
    asyncio.run(scenario())


def test_without_watch_nor_operator_nothing_is_opened(tmp_path):
    async def scenario():
        bus, rig, rx = _station(tmp_path, _cfg(rx_watch=False))
        rx.tick()
        assert rx.workers == {} and bus.snapshot()["channels"] == []
    asyncio.run(scenario())


def test_operator_leaving_lets_the_current_image_finish_then_stops(tmp_path):
    async def scenario():
        present = {"on": True}
        bus, rig, rx = _station(tmp_path, _cfg(rx_watch=False))
        rx.operator_active = lambda: present["on"]
        rx.tick()
        x = _audio48("robot36")
        half = len(x) // 3
        await _play(rig, x[:half])
        present["on"] = False                                              # client perdu pendant l'image
        await _play(rig, x[half:])
        rx.tick()
        assert len(rx.gallery.entries) == 1 and rx.gallery.entries[0]["status"] == "complete", [(r["status"], r["reason"], r["lines"]) for r in rx.last]
        assert rx.workers == {} and bus.snapshot()["channels"] == []
    asyncio.run(scenario())


def test_sdr_source_waits_for_a_sdr_on_the_bus(tmp_path):
    async def scenario():
        bus, rig, rx = _station(tmp_path, _cfg(rx_source="both", sdr_freq=7_165_000))
        rx.tick()
        snap = rx.snapshot()
        states = {c["source"]: c["state"] for c in snap["channels"]}
        assert states == {"rig": "actif", "sdr": "en_attente"}
        assert rx.requests()["sdr"].mode == "lsb"                          # sous 10 MHz : LSB
        for w in rx.workers.values():
            w.task.cancel()
    asyncio.run(scenario())


# --------------------------------------------------------------------------- réglages

def test_sstv_settings_are_validated():
    from trxstation.config import Sstv, _sstv_problems
    assert _sstv_problems(Sstv()) == []
    assert Sstv().gallery_max == 100 and Sstv().rx_source == "rig" and not Sstv().rx_watch
    bad = [Sstv(rx_watch="oui"), Sstv(rx_source="ici"), Sstv(gallery_max=0), Sstv(gallery_max=5000),
           Sstv(partial_min_pct=150), Sstv(discard_partial=1), Sstv(sdr_freq=-3)]
    for s in bad:
        assert _sstv_problems(s), s
