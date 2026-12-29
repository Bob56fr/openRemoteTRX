# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""SSTV, lot SS2a : émission d'une image (gateway/sstv_tx.py) et TOT réservé (PttController.send_sstv_image),
tests de panne du cahier § 6.5 sur le poste simulé. Joueur factice : la lecture dure `seconds`, pas l'image entière."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import time

import numpy as np
import pytest
from PIL import Image

from trxstation.config import Band
from trxstation.gateway.digital_cal import DigitalRefused
from trxstation.gateway.safety.ptt import Refused
from trxstation.gateway.sstv_tx import SstvTransmitter, UPLOAD_CHUNK
from trxstation.sstv.modes import BY_NAME

from test_digital_cal import make, run
from test_safety import fast_limits, until
from test_selcall_tx import station

FREQ = 14_230_000


class Clients:
    """Ce que l'émission lit des spectateurs SSTV (sstv/clients.py)."""

    def __init__(self):
        self.viewers = {"phone": lambda m: None}


class SstvTail:
    def __init__(self, fake, seconds=0.4):
        self.fake, self.seconds = fake, seconds
        self.played, self.stopped = [], 0
        self._stopped = False

    def wanted(self, kind):
        return False

    def max_wait(self, kind):
        return 1.0

    def arm(self):
        self._stopped = False

    async def play_samples(self, samples, level):
        self.played.append({"ptt": self.fake.ptt, "level": level, "n": len(samples)})
        end = time.monotonic() + self.seconds
        while time.monotonic() < end and not self._stopped:
            await asyncio.sleep(0.02)

    def stop(self):
        self.stopped += 1
        self._stopped = True


def png(mode_name="robot36", size=None, fmt="PNG") -> bytes:
    m = BY_NAME[mode_name]
    w, h = size or (m.width, m.height)
    buf = io.BytesIO()
    Image.fromarray(np.full((h, w, 3), 120, dtype=np.uint8), "RGB").save(buf, fmt)
    return buf.getvalue()


def upload(tx, blob, mode="robot36", client="phone"):
    data = base64.b64encode(blob).decode("ascii")
    parts = [data[i:i + UPLOAD_CHUNK] for i in range(0, len(data), UPLOAD_CHUNK)]
    out = None
    for i, part in enumerate(parts):
        out = tx.upload(client, {"mode": mode, "part": i, "parts": len(parts), "data": part}, lambda m: None)
    return out


async def _calibrated(cal, level=-14.0):
    sig = await cal.signature("PKTUSB")
    cal.store.save(cal.key(), {"level_dbfs": level, "knee_dbfs": level + 3, "power_pct": 50, "signature": sig,
                               "date": "2026-12-29T18:11:43+0000", "account": "phone"})


async def _make(ctrl, fake, tail, tmp_path, *, calibrate=True):
    cfg = ctrl.config
    cfg.sstv.tx_enabled = True
    fake.levels["RFPOWER"] = 0.5
    await ctrl.set_frequency(FREQ)
    await until(lambda: ctrl.link.state.frequency_hz == FREQ and ctrl.link.state.mode == "PKTUSB")
    cal = make(ctrl, tail, tmp_path)
    if calibrate:
        await _calibrated(cal)
    clients = Clients()
    encoded = []

    def encode_fn(mode, rgb, rate, amplitude):
        encoded.append((mode.name, rgb.shape, amplitude))
        return np.zeros(1000, dtype=np.float32)

    tx = SstvTransmitter(ctrl, cfg, clients, cal, tail, encode_fn=encode_fn)
    return tx, clients, cal, encoded


async def _beat(ctrl, client="phone", every=0.1):
    while True:
        ctrl.heartbeat(client)
        await asyncio.sleep(every)


def scenario_with(test, **limits):
    def body(tmp_path):
        async def scenario(fake):
            tail = SstvTail(fake)
            lim = dict(tot_s=30, heartbeat_timeout_s=1.0)
            lim.update(limits)
            async with station(fake, tail, limits=fast_limits(**lim)) as (ctrl, gate):
                await test(fake, tail, ctrl, gate, tmp_path)
        run(scenario)
    return body


# ------------------------------------------------------------------ image, autorisation : jamais d'émission


def test_upload_checks_png_and_size_and_never_keys(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tx, clients, cal, _ = await _make(ctrl, fake, tail, tmp_path)
        calls = fake.ptt_set_calls
        out = upload(tx, png())
        assert out["ready"] and out["tx"]["image"] == "robot36"
        for blob, why in ((png(size=(320, 256)), "320 × 256"), (png(fmt="JPEG"), "PNG seulement"),
                          (b"\x89PNG\r\n\x1a\n" + b"x" * 100, "PNG illisible")):
            with pytest.raises(Refused) as exc:
                upload(tx, blob)
            assert exc.value.reason == "sstv_upload" and why in str(exc.value), exc.value
        with pytest.raises(Refused) as exc:
            upload(tx, png(), mode="robot72")                    # réception seule : pas proposé à l'émission
        assert exc.value.reason == "sstv_tx_mode"
        with pytest.raises(Refused) as exc:
            tx.upload("phone", {"mode": "robot36", "part": 0, "parts": 1, "data": "@@@"}, lambda m: None)
        assert exc.value.reason == "sstv_upload"
        clients.viewers.clear()                                  # pas en mode SSTV
        with pytest.raises(Refused) as exc:
            upload(tx, png())
        assert exc.value.reason == "sstv_not_on"
        assert fake.ptt_set_calls == calls and tail.played == []
    scenario_with(test)(tmp_path)


def test_send_refusals_never_key(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tx, clients, cal, encoded = await _make(ctrl, fake, tail, tmp_path, calibrate=False)
        calls = fake.ptt_set_calls

        async def refused(reason, mode="robot36", cls=Refused):
            with pytest.raises(cls) as exc:
                await tx.send("phone", {"mode": mode}, lambda m: None)
            assert exc.value.reason == reason, (reason, exc.value)

        await refused("sstv_no_image")
        upload(tx, png())
        await refused("sstv_tot_ack")                            # Robot 36 : 36 s + 5 > TOT de 30 s
        assert tx.status("phone")["needed_s"] >= 41
        tx.ack("phone", lambda m: None)
        await refused("digital_uncalibrated", cls=DigitalRefused)   # pas d'étalonnage (N3)
        await _calibrated(cal)
        await refused("sstv_no_image", mode="martin1")           # l'image envoyée est celle de Robot 36
        await refused("sstv_tx_mode", mode="pd120")
        fake.mode = "USB"
        await refused("sstv_mode")
        fake.mode = "PKTUSB"
        saved = ctrl.config.bands
        ctrl.config.bands = [Band("20m bas", 14.000, 14.231)]     # le haut du signal (+2300 Hz) sort de la bande
        await refused("out_of_band")
        ctrl.config.bands = []
        await refused("tx_disabled")
        ctrl.config.bands = saved
        ctrl.config.sstv.tx_enabled = False
        await refused("sstv_tx_off")
        ctrl.config.sstv.tx_enabled = True
        clients.viewers.clear()
        await refused("sstv_not_on")
        assert fake.ptt_set_calls == calls and tail.played == [] and encoded == []
    scenario_with(test)(tmp_path)


def test_reserved_tot_never_above_the_ceiling(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tx, clients, cal, _ = await _make(ctrl, fake, tail, tmp_path)
        ctrl.limits.tot_ceiling_s = 60.0                         # plafond de la station plus bas que Martin M1
        upload(tx, png("martin1"), mode="martin1")
        tx.ack("phone", lambda m: None)
        st = tx.status("phone")
        m1 = next(m for m in st["modes"] if m["name"] == "martin1")
        assert not m1["allowed"] and st["needed_s"] <= 60
        calls = fake.ptt_set_calls
        with pytest.raises(Refused) as exc:
            await tx.send("phone", {"mode": "martin1"}, lambda m: None)
        assert exc.value.reason == "sstv_tot_ceiling"
        with pytest.raises(Refused) as exc:                      # même en appelant le contrôleur directement
            await ctrl.send_sstv_image("phone", lambda: asyncio.sleep(0), 50.0, 61.0)
        assert exc.value.reason == "sstv_tot_ceiling"
        assert fake.ptt_set_calls == calls
    scenario_with(test)(tmp_path)


def test_ack_dies_with_the_sstv_mode_and_the_connection(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tx, clients, cal, _ = await _make(ctrl, fake, tail, tmp_path)
        upload(tx, png())
        tx.ack("phone", lambda m: None)
        assert tx.status("phone")["ack"]
        tx.forget("phone")                                       # sortie du mode SSTV ou connexion fermée
        st = tx.status("phone")
        assert not st["ack"] and st["image"] is None
        with pytest.raises(Refused) as exc:                      # nouvelle connexion : rien n'a survécu
            await tx.send("phone", {"mode": "robot36"}, lambda m: None)
        assert exc.value.reason == "sstv_no_image"
        upload(tx, png())
        with pytest.raises(Refused) as exc:
            await tx.send("phone", {"mode": "robot36"}, lambda m: None)
        assert exc.value.reason == "sstv_tot_ack"
    scenario_with(test)(tmp_path)


# ------------------------------------------------------------------ une image : prise normale, coupures


def test_one_image_is_one_normal_take_with_its_reserved_tot(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tail.seconds = 2.0                                        # plus long que le TOT de l'opérateur (1,5 s)
        tx, clients, cal, encoded = await _make(ctrl, fake, tail, tmp_path)
        told = []
        upload(tx, png())
        tx.ack("phone", lambda m: None)
        beat = asyncio.create_task(_beat(ctrl))
        try:
            mode = BY_NAME["robot36"]
            tx.cfg.sstv.tot_margin_s = 5
            status = await tx.send("phone", {"mode": "robot36"}, told.append)
            assert status["sending"]["tot_s"] == int(np.ceil(mode.total_s + 5))
            assert encoded == [("robot36", (240, 320, 3), 1.0)]
            await until(lambda: ctrl.snapshot().state == "TX", timeout=3)
            assert ctrl.snapshot().tot_remaining_s > 30          # TOT réservé, pas celui de l'opérateur
            await until(lambda: any(m.get("event") == "end" for m in told), timeout=8)
        finally:
            beat.cancel()
        end = [m for m in told if m.get("event") == "end"][0]
        assert end["status"] == "sent" and end["reason"] == "sstv_sent", told
        await until(lambda: ctrl.snapshot().state == "RX", timeout=3)   # « end » peut précéder la fin de UNKEYING
        assert ctrl.snapshot().state == "RX" and not fake.ptt
        assert tail.played and tail.played[0]["ptt"] and tail.played[0]["level"] == -14.0
        assert all(open_ is False for open_, _ in gate)          # micro du client JAMAIS ouvert
        assert not ctrl.snapshot().tot_warning                    # image finie avant l'avertissement
        # la prise suivante (phonie) repart du TOT de l'opérateur : jamais du TOT réservé
        ctrl.config.sstv.tx_enabled = True
        clients.viewers.clear()
        assert ctrl._take_tot_s is None
    scenario_with(test, tot_s=1.5, warn_before_s=0.5)(tmp_path)


def _cut_case(cut, expected):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tail.seconds = 30.0
        tx, clients, cal, _ = await _make(ctrl, fake, tail, tmp_path)
        told = []
        upload(tx, png())
        tx.ack("phone", lambda m: None)
        beat = asyncio.create_task(_beat(ctrl))
        try:
            await tx.send("phone", {"mode": "robot36"}, told.append)
            await until(lambda: ctrl.snapshot().state == "TX" and tail.played, timeout=3)
            await cut(tx, ctrl, clients, beat, fake)
            await until(lambda: any(m.get("event") == "end" for m in told), timeout=6)
        finally:
            beat.cancel()
        end = [m for m in told if m.get("event") == "end"][0]
        ok = expected if isinstance(expected, tuple) else (expected,)
        assert end["status"] == "cut" and end["reason"] in ok, told
        assert ctrl.snapshot().state == "RX" and not fake.ptt and tail.stopped >= 1
        assert tx.sending is None and ctrl._take_tot_s is None
        assert all(open_ is False for open_, _ in gate)
    return test


def test_stop_cuts_the_image_at_once(tmp_path):
    async def cut(tx, ctrl, clients, beat, fake):
        await tx.stop("phone")
    scenario_with(_cut_case(cut, "sstv_stop"))(tmp_path)


def test_lost_heartbeat_cuts_the_image(tmp_path):
    async def cut(tx, ctrl, clients, beat, fake):
        beat.cancel()
    scenario_with(_cut_case(cut, "heartbeat"))(tmp_path)


def test_leaving_the_sstv_mode_cuts_the_image(tmp_path):
    async def cut(tx, ctrl, clients, beat, fake):
        clients.viewers.clear()
    scenario_with(_cut_case(cut, "sstv_off"))(tmp_path)


def test_connection_closed_cuts_the_image(tmp_path):
    async def cut(tx, ctrl, clients, beat, fake):
        await ctrl.disconnect_client("phone")
    scenario_with(_cut_case(cut, "client_disconnected"))(tmp_path)


def test_frequency_changed_on_the_rig_cuts_the_image(tmp_path):
    async def cut(tx, ctrl, clients, beat, fake):
        fake.freq = FREQ + 5_000
    # la station (fréquence relue) ou la garde de l'opérateur sur place : l'une ou l'autre coupe d'abord
    scenario_with(_cut_case(cut, ("sstv_qsy", "frequency_changed", "local_frequency", "local_tx")))(tmp_path)


def test_second_image_refused_while_one_is_sent(tmp_path):
    async def test(fake, tail, ctrl, gate, tmp_path):
        tail.seconds = 3.0
        tx, clients, cal, _ = await _make(ctrl, fake, tail, tmp_path)
        upload(tx, png())
        tx.ack("phone", lambda m: None)
        beat = asyncio.create_task(_beat(ctrl))
        try:
            await tx.send("phone", {"mode": "robot36"}, lambda m: None)
            with pytest.raises(Refused) as exc:
                await tx.send("phone", {"mode": "robot36"}, lambda m: None)
            assert exc.value.reason == "sstv_busy"
            await tx.stop("phone")
        finally:
            beat.cancel()
        await until(lambda: tx.sending is None, timeout=5)
    scenario_with(test)(tmp_path)


def test_a_full_size_upload_chunk_passes_the_message_size_limit() -> None:
    """Étape 617 : un morceau de 48 000 caractères (vraie photo) passe la limite des messages ; plus gros = refusé ;
    seule `sstv_upload` en profite."""
    from trxstation.gateway.api.protocol import MAX_MESSAGE_BYTES, ProtocolError, parse_command
    data = "A" * 48_000
    raw = json.dumps({"cmd": "sstv_upload", "id": 7, "mode": "martin1", "part": 11, "parts": 12, "data": data},
                     separators=(",", ":"))
    assert len(raw) > MAX_MESSAGE_BYTES
    cmd = parse_command(raw)
    assert cmd.name == "sstv_upload" and len(cmd.params["data"]) == 48_000
    with pytest.raises(ProtocolError, match="too_large"):
        parse_command(raw.replace('"data":"', '"data":"' + "A" * 2_000))
    with pytest.raises(ProtocolError, match="too_large"):
        parse_command(json.dumps({"cmd": "sstv_send", "id": 8, "mode": "martin1", "pad": data}, separators=(",", ":")))
