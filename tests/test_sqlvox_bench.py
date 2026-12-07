# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Banc du SQLvox, lot SV1 (étape 497) : anneau du son reçu vidé pendant l'émission, extraits WAV + JSON étiquetés,
refus (trop court, plein, disque, émission, double appui), opérateurs seulement, réception seule."""
from __future__ import annotations

import json
import wave

import pytest

from trxstation.config import Sqlvox, _sqlvox_problems
from trxstation.gateway.api.access import LISTENER
from trxstation.gateway.audio.hub import RxHub
from trxstation.gateway.audio.pcm import FRAME_BYTES
from trxstation.sqlvox import bench
from trxstation.sqlvox.bench import BenchRefused, BenchStore, RxRing

from test_api import Client, run, station

FRAME = b"\x01\x00" * (FRAME_BYTES // 2)


def feed(ring: RxRing, seconds: float, frame: bytes = FRAME) -> None:
    for _ in range(round(seconds / 0.02)):
        ring.feed(frame)


def test_ring_keeps_the_last_seconds_and_is_emptied_while_transmitting():
    tx = {"on": False}
    ring = RxRing(transmitting=lambda: tx["on"])
    feed(ring, 20)
    assert ring.seconds() == pytest.approx(bench.RING_S)
    assert len(ring.last(10)) == 10 * 2 * 48000
    tx["on"] = True
    ring.feed(FRAME)                                   # émission : rien gardé, anneau vidé
    assert ring.seconds() == 0
    tx["on"] = False
    feed(ring, 1)
    assert ring.seconds() == pytest.approx(1)


def test_a_clip_is_a_wav_with_its_metadata_and_refusals_are_clear(tmp_path):
    ring = RxRing()
    store = BenchStore(tmp_path / "banc", ring, max_clips=2, clock=lambda: 1_765_000_000.5,
                       free_bytes=lambda p: 10**12)
    with pytest.raises(BenchRefused) as exc:
        store.save("voice", {})
    assert exc.value.reason == "sqlvox_bench_short"            # rien reçu encore
    feed(ring, 12)
    clip = store.save("voice", {"frequency_hz": 14_200_000, "mode": "USB"})
    assert clip.seconds == 10.0 and clip.count == 1 and clip.name.endswith("-voice")
    with wave.open(str(tmp_path / "banc" / (clip.name + ".wav"))) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (1, 2, 48000, 480_000)
    info = json.loads((tmp_path / "banc" / (clip.name + ".json")).read_text(encoding="utf-8"))
    assert info["label"] == "voice" and info["frequency_hz"] == 14_200_000 and info["seconds"] == 10.0
    assert not list((tmp_path / "banc").glob("*.part"))
    store._clock = lambda: 1_765_000_002.0
    store.save("other", {})
    with pytest.raises(BenchRefused) as exc:
        store.save("other", {})
    assert exc.value.reason == "sqlvox_bench_full"             # rien n'est effacé d'office
    with pytest.raises(BenchRefused) as exc:
        store.save("music", {})
    assert exc.value.reason == "invalid_params"
    full = BenchStore(tmp_path / "b2", ring, free_bytes=lambda p: 1000)
    with pytest.raises(BenchRefused) as exc:
        full.save("voice", {})
    assert exc.value.reason == "sqlvox_bench_disk"


def test_the_hub_feeds_the_ring_before_selcall_and_a_failing_copy_never_stops_reception():
    class Source:
        async def read(self):
            return None
    hub = RxHub(Source())
    seen, processed = [], []
    hub.processor = lambda pcm: processed.append(pcm) or b"\x00" * len(pcm)
    hub.taps.append(seen.append)
    hub.taps.append(lambda pcm: 1 / 0)
    queue = hub.subscribe()
    hub.publish(FRAME)
    assert seen and seen[0] == processed[0]                    # copie prise AVANT le traitement SELCALL
    assert len(hub.taps) == 1                                  # la copie en erreur est retirée
    assert queue.get_nowait() == b"\x00" * len(FRAME)          # le son continue vers les clients


def test_config_bounds():
    assert _sqlvox_problems(Sqlvox()) == []
    assert _sqlvox_problems(Sqlvox(bench="yes", bench_max=5)) and len(_sqlvox_problems(Sqlvox(bench="yes", bench_max=5))) == 2


def test_operators_save_clips_visitors_never(tmp_path):
    async def scenario(fake):
        async with station(fake) as st:
            ring = RxRing()
            store = BenchStore(tmp_path / "banc", ring, free_bytes=lambda p: 10**12)
            phone = Client(st, "phone")
            phone.session.sqlvox_bench = store
            visitor = Client(st, "visitor", role=LISTENER)
            visitor.session.sqlvox_bench = store
            st.clients += [phone, visitor]
            await phone.session.start()
            await visitor.session.start()
            assert "sqlvox_bench" in phone.of_type("hello")[0]["features"]
            assert "sqlvox_bench" not in visitor.of_type("hello")[0]["features"]
            await phone.say(cmd="sqlvox_sample", id=1, label="voice")
            assert phone.result(1)["reason"] == "sqlvox_bench_short"
            feed(ring, 12)
            await phone.say(cmd="sqlvox_sample", id=2, label="voice")
            assert phone.result(2)["reason"] == "sqlvox_bench_busy"      # 2 s entre deux appuis
            phone.session._sqlvox_last = -1e9
            await phone.say(cmd="sqlvox_sample", id=3, label="other")
            res = phone.result(3)
            assert res["ok"] and res["count"] == 1 and res["max"] == 200 and res["name"].endswith("-other")
            await visitor.session.on_message(json.dumps({"cmd": "sqlvox_sample", "id": 4, "label": "voice"}))
            assert not any(m.get("id") == 4 and m.get("ok") for m in visitor.messages)
            assert store.count() == 1
    run(scenario)
