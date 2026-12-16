# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Lot AN5b (docs/analyseur-signal-cahier-des-charges.md § 8.3, § 37) : référence du mode A « Mon émission ».
Moteur : alignement du son envoyé au poste sur l'émission reçue par le SDR (retard, dérive), réponse de la chaîne,
transfert XY, compression à la crête, SINAD ; chaîne simulée (carte son en avance, poste, SDR, écart de fréquence)."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from trxstation.sdr import analyse, masks
from trxstation.sdr.reference import FRAME, FS, Reference

sys.path.insert(0, str(Path(__file__).parent))

WRITE_AHEAD_S = 0.10          # la passerelle écrit 100 ms avant la sortie de la carte son
RIG_S = 0.03                  # poste : son -> RF
SDR_S = 0.05                  # SDR -> sdr-core -> module
CHAIN_S = WRITE_AHEAD_S + RIG_S + SDR_S


def _voice(seconds: float, seed: int = 5) -> np.ndarray:
    """Son réel « voix » : bruit 300-2700 Hz à modulation syllabique, crête 0,5."""
    rng = np.random.default_rng(seed)
    n = int(seconds * FS)
    t = np.arange(n) / FS
    f = np.fft.rfftfreq(n, 1 / FS)
    spec = np.fft.rfft(rng.normal(size=n))
    spec[(f < 300) | (f > 2700)] = 0
    a = np.fft.irfft(spec, n)
    syl = np.clip(np.sin(2 * np.pi * 4 * t) + 0.3 * np.sin(2 * np.pi * 0.7 * t), 0, None) ** 1.5
    a = a * (0.05 + np.convolve(syl, np.ones(480) / 480, mode="same"))
    return 0.5 * a / np.abs(a).max()


def _ssb(a: np.ndarray, mode: str, drive: float | None, df: float, seed: int = 9) -> np.ndarray:
    """Émission reçue par le SDR : analytique de `a`, filtre d'émission 250-2800 Hz, ampli (Rapp si `drive`),
    écart de fréquence, bruit."""
    n = len(a)
    f = np.fft.fftfreq(n, 1 / FS)
    spec = np.fft.fft(a)
    spec[(f < 250) | (f > 2800)] = 0
    x = np.fft.ifft(spec)
    if drive is not None:
        amp = np.abs(x) / np.abs(x).max() * drive
        x = x / np.maximum(np.abs(x), 1e-15) * amp / (1 + amp ** 4) ** 0.25
    x = 0.05 * x / np.abs(x).max() * np.exp(2j * np.pi * df * np.arange(n) / FS)
    if mode == "LSB":
        x = np.conj(x)
    rng = np.random.default_rng(seed)
    return x + (rng.normal(size=n) + 1j * rng.normal(size=n)) * 2e-5


def _run(mode: str = "USB", drive: float | None = None, df: float = 6.0, seconds: float = 4.0,
         ref_on: bool = True) -> list[dict]:
    """Chaîne simulée : trames de référence horodatées (avance, gigue), IQ horodaté par blocs de 20 ms."""
    a = _voice(seconds + 1.0)
    T0 = 100.0                                         # sortie de la carte son de l'échantillon 0 (horloge monotone)
    rx = _ssb(a, mode, drive, df)
    known = masks.load_all()
    an = analyse.LiveAnalyser(analyse.Settings(mode=mode, freq_hz=7_100_000.0, masks=[known["uit_sm1541_amateur"]]))
    ref = Reference(mode)
    an.ref = ref
    rng = np.random.default_rng(2)
    pcm = np.clip(np.round(a * 32767), -32768, 32767).astype("<i2")
    start_iq = int(0.3 * FS)                          # l'analyse commence 300 ms après la prise (garde)
    k = 0
    for i0 in range(start_iq, start_iq + int(seconds * FS), FRAME):
        now = T0 + (i0 + FRAME) / FS + RIG_S + SDR_S   # arrivée de ce bloc d'IQ au module
        while ref_on and T0 - WRITE_AHEAD_S + k * FRAME / FS <= now:   # trames écrites jusque-là (gigue 0-8 ms)
            ref.add(k, T0 - WRITE_AHEAD_S + k * FRAME / FS + rng.uniform(0, 0.008),
                    pcm[k * FRAME:(k + 1) * FRAME].tobytes())
            k += 1
        an.feed_iq(rx[i0:i0 + FRAME], at=now + rng.uniform(0, 0.004))
    return an.poll()


def _ok(results):
    return [r for r in results if r.get("state") == "ok" and (r.get("ref") or {}).get("state") == "ok"]


def test_linear_chain_is_aligned_straight_and_clean() -> None:
    res = _ok(_run())
    assert len(res) >= 8
    refs = [r["ref"] for r in res]
    delays = [x["delay_ms"] for x in refs]
    assert max(delays) - min(delays) < 3.0                       # retard stable d'une période à l'autre
    assert abs(np.median(delays) - CHAIN_S * 1000) < 10          # ≈ avance d'écriture + poste + SDR
    assert all(x["conf"] >= 0.7 for x in refs)
    assert all(abs(x["df_hz"] - 6.0) < 1.0 for x in refs[2:])     # écart de fréquence retrouvé
    assert np.median([x["sinad_db"] for x in refs[2:]]) > 25      # chaîne linéaire : rien d'ajouté
    assert abs(np.median([x["comp_db"] for x in refs[2:] if x["comp_db"] is not None])) < 1.0
    xy = refs[-1]["xy"]
    assert xy["bins"] == 40 and len(xy["h"]) == 1600 and max(xy["h"]) == 255
    bounds = analyse.LiveAnalyser(analyse.Settings(mode="USB", freq_hz=7_100_000.0, masks=[])).audio_bounds
    resp = [v for f, v in zip(bounds, refs[-1]["resp_db"]) if 400 <= f <= 2500 and v is not None]
    assert len(resp) > 10 and max(resp) <= 0.5 and min(resp) > -3   # réponse plate dans la bande de la voix


def test_a_compressing_amplifier_shows_compression_and_lower_sinad() -> None:
    lin = [r["ref"] for r in _ok(_run())][2:]
    mid = [r["ref"] for r in _ok(_run(drive=3.0))][2:]
    hard = [r["ref"] for r in _ok(_run(drive=6.0))][2:]
    assert mid and hard
    assert np.median([x["sinad_db"] for x in mid]) < np.median([x["sinad_db"] for x in lin]) - 10
    assert np.median([x["comp_db"] for x in hard if x["comp_db"] is not None]) > 2.0
    assert np.median([x["sinad_db"] for x in hard]) < np.median([x["sinad_db"] for x in mid])


def test_lsb_is_measured_like_usb() -> None:
    res = [r["ref"] for r in _ok(_run(mode="LSB", df=-4.0))]
    assert len(res) >= 8 and np.median([x["sinad_db"] for x in res[2:]]) > 25


def test_without_reference_the_rest_of_the_analysis_goes_on() -> None:
    res = _run(ref_on=False)
    ok = [r for r in res if r.get("state") == "ok"]
    assert ok and all(r["ref"]["state"] == "absente" for r in ok)
    assert all("spectrum" in r for r in ok)


def test_no_reference_field_in_mode_b() -> None:
    known = masks.load_all()
    an = analyse.LiveAnalyser(analyse.Settings(mode="USB", freq_hz=7_100_000.0, masks=[known["uit_sm1541_amateur"]]))
    an.feed_iq(_ssb(_voice(1.0), "USB", None, 0.0))
    assert all("ref" not in r for r in an.poll())


def test_a_new_transmission_restarts_the_alignment() -> None:
    ref = Reference("USB")
    pcm = bytes(2 * FRAME)
    ref.add(10, 5.00, pcm)
    ref.add(11, 5.02, pcm)
    ref.delay = 0.18
    ref.add(12, 5.60, pcm)                                       # 0,6 s plus tard : nouvelle émission
    assert ref.delay is None and len(ref.seg) == FRAME
    ref.add(40, 5.62, pcm)                                       # numéro sauté : nouvelle émission aussi
    assert len(ref.seg) == FRAME


# ------------------------------------------------------------------ liaison passerelle -> module SDR
def test_reference_packets_are_checked_by_size_magic_and_token() -> None:
    from trxstation.sdr import reference as rf
    tok = b"K" * 16
    pcm = bytes(range(256)) * 7 + bytes(2 * FRAME - 1792)
    pk = rf.pack_ref(tok, 7, 123.25, pcm)
    assert rf.unpack_ref(tok, pk) == (7, 123.25, pcm)
    assert rf.unpack_ref(b"X" * 16, pk) is None                      # autre jeton
    assert rf.unpack_ref(tok, pk[:-1]) is None and rf.unpack_ref(tok, b"ORSA" + pk[4:]) is None
    assert rf.unpack_ref(b"", pk) is None


def test_the_tx_tap_gives_each_written_frame_with_its_time_and_a_failing_listener_never_stops_the_rig() -> None:
    from trxstation.gateway.audio.listeners import TapSink, TxTap
    written, got = [], []
    tap = TxTap(clock=lambda: 42.0)
    sink = TapSink(SimpleNamespace(write=written.append), tap)

    def boom(pcm, at):
        raise OSError("port fermé")
    tap.add_direct(boom)
    tap.add_direct(lambda pcm, at: got.append((len(pcm), at)))
    sink.write(bytes(2 * FRAME * 2))                                  # 40 ms d'un coup : deux trames
    assert len(written) == 1 and got == [(2 * FRAME, 42.0), (2 * FRAME, 42.0)]
    tap.remove_direct(boom)
    sink.write(bytes(2 * FRAME))
    assert len(written) == 2 and len(got) == 3


@pytest.mark.parametrize("panne", [None, "exception"])
def test_gateway_sends_the_reference_only_in_mode_a_while_transmitting(monkeypatch, panne) -> None:
    """Pendant l'émission seulement ; un envoi qui lève ne change rien au son de la diffusion ni à l'écriture vers
    le poste (test de panne)."""
    from trxstation.diffusion import audio as au
    from trxstation.gateway.audio import diffusion_out as do
    from trxstation.gateway.audio.listeners import TapSink, TxTap
    from trxstation.gateway.audio.sdr_audio import SdrAudio
    a = {"mode": "A", "montage": "bascule_b", "masks": ["uit_sm1541_amateur"], "snr_min_db": 20, "guard_ms": 200}
    tx, refs, written, sent = [False], [], [], []

    def send_ref(seq, at, pcm):
        if panne:
            raise OSError("module absent")
        refs.append((seq, at, len(pcm)))

    async def scenario():
        async def call(data):
            return {"active": True, "source": "sdr", "voice": False, "analysis": a}

        async def sdr_call(data):
            return None
        tap = TxTap(clock=lambda: 7.0)
        sink = TapSink(SimpleNamespace(write=written.append), tap)
        q: asyncio.Queue = asyncio.Queue()
        hub = SimpleNamespace(subscribe=lambda: q, unsubscribe=lambda _q: None)
        audio = SdrAudio(0, b"T" * 16, lambda: tx[0])
        out = do.DiffusionOut(0, b"T" * 16, hub, tap, lambda: tx[0], call, sdr_audio=audio, sdr_call=sdr_call,
                              send_ref=send_ref)
        monkeypatch.setattr(do, "ListenerMix", lambda tap_, muted: SimpleNamespace(
            next=lambda rx: rx, transmitting=False, close=lambda: None))

        class Sock:
            def __init__(self, *a_): pass
            def setblocking(self, v): pass
            def sendto(self, data, addr): sent.append(data)
            def close(self): pass
        monkeypatch.setattr(do.socket, "socket", Sock)
        await out.poll()
        q.put_nowait(au.SILENCE)                                       # réception
        await asyncio.sleep(0.01)
        sink.write(bytes(2 * FRAME))                                    # (bip, etc.) : rien en réception
        tx[0] = True
        q.put_nowait(au.SILENCE)
        await asyncio.sleep(0.01)
        for _ in range(3):
            sink.write(bytes(2 * FRAME))                                # émission : trois trames écrites
        tx[0] = False
        q.put_nowait(au.SILENCE)
        await asyncio.sleep(0.01)
        sink.write(bytes(2 * FRAME))
        assert len(tap._direct) == 1
        await out.close_feed()
        assert tap._direct == []                                       # plus rien après la diffusion
        sink.write(bytes(2 * FRAME))
        return out
    out = asyncio.run(scenario())
    assert len(written) == 6                                           # le poste a TOUT reçu, panne ou pas
    assert len([d for d in sent if d[:4] == au.MAGIC]) == 3            # son de la diffusion à chaque trame
    if panne:
        assert refs == [] and out.ref_sent == 0
    else:
        assert [r[0] for r in refs] == [1, 2, 3] and all(r[1] == 7.0 and r[2] == 2 * FRAME for r in refs)


def test_no_reference_in_mode_b_or_without_a_sender(monkeypatch) -> None:
    from trxstation.gateway.audio import diffusion_out as do
    from trxstation.gateway.audio.listeners import TxTap
    tap = TxTap()
    for analysis, sender in (({"mode": "B", "masks": [], "snr_min_db": 20}, lambda *a_: None),
                             ({"mode": "A", "montage": "bascule_b", "masks": [], "snr_min_db": 20}, None)):
        out = do.DiffusionOut(0, b"T" * 16, None, tap, lambda: True, None, sdr_audio=object(),
                              sdr_call=lambda d: None, send_ref=sender)
        out.analysis = do.analysis_args(analysis)
        referencing = (out.analysis is not None and out.sdr_audio is not None and out.send_ref is not None
                       and out.analysis.get("mode") == "A")
        assert not referencing


def test_the_sdr_module_opens_a_local_port_in_mode_a_and_keeps_only_good_frames(tmp_path) -> None:
    import socket
    from test_sdr_an5a import MASKS as M, _sheet, _Svc
    from trxstation.sdr import calib, reference as rf
    s = _Svc(tmp_path)
    calib.save(s.svc.folder, _sheet())

    async def run():
        await s.act(on=True, masks=M, snr_min_db=20, mode="A", montage="bascule_b")
        port = s.svc.snapshot()["analysis"]["ref_port"]
        assert isinstance(port, int) and port > 0
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        pcm = bytes(2 * FRAME)
        u.sendto(rf.pack_ref(s.svc._audio_token, 1, 10.0, pcm), ("127.0.0.1", port))
        u.sendto(rf.pack_ref(s.svc._audio_token, 2, 10.02, pcm), ("127.0.0.1", port))
        u.sendto(rf.pack_ref(b"Z" * 16, 3, 10.04, pcm), ("127.0.0.1", port))   # mauvais jeton
        u.close()
        await asyncio.sleep(0.05)
        s.svc._on_iq(bytes(8 * FRAME))                                  # en réception : vidé, rien de mesuré
        assert s.svc.snapshot()["analysis"]["ref_frames"] == 2 and s.svc._ref_rx.refused == 1
        await s.act(on=True, masks=M, snr_min_db=20, mode="B")
        assert s.svc.snapshot()["analysis"]["ref_port"] is None       # mode B : port fermé
        await s.act(on=True, masks=M, snr_min_db=20, mode="A", montage="bascule_b")
        assert s.svc.snapshot()["analysis"]["ref_port"] is not None
        await s.act(on=False)
        assert s.svc._ref_rx is None
    asyncio.run(run())


def test_the_compact_result_carries_the_reference_and_xy_once_per_second() -> None:
    import base64
    from trxstation.diffusion import protocol as p
    res = _ok(_run())
    r = res[-1]
    c1, c0 = p.compact_result(r, with_hold=True), p.compact_result(r, with_hold=False)
    assert c1["ref"]["state"] == "ok" and c1["ref"]["delay_ms"] == r["ref"]["delay_ms"]
    assert len(base64.b64decode(c1["ref"]["xy"]["h"])) == 1600 and "xy" not in c0["ref"]
    assert len(base64.b64decode(c1["ref"]["resp"])) == len(r["ref"]["resp_db"])
    body = p.analyse_body("bob56fr", 1, "public", "A", [c1, c0], p.mask_descriptions(["uit_sm1541_amateur"]),
                          r["audio"]["f_hz"])
    assert len(body) < p.MAX_ANALYSIS_BODY


# ------------------------------------------------------------------ charge du processeur (étape 531)
def test_numeric_code_runs_on_one_thread_per_program() -> None:
    """OpenBLAS lançait un fil par cœur pour l'alignement : processeur plein sur minix-bzh (8 cœurs), SDR bridé."""
    import os
    import subprocess
    env = {k: v for k, v in os.environ.items() if not k.endswith("_NUM_THREADS")}
    out = subprocess.run([sys.executable, "-c", "import trxstation, os, numpy; print(os.environ['OPENBLAS_NUM_THREADS'],"
                          " os.environ['OMP_NUM_THREADS'])"], env=env, capture_output=True, text=True,
                         cwd=str(Path(__file__).parent.parent), check=True)
    assert out.stdout.split() == ["1", "1"]


def test_the_alignment_correlation_matches_the_direct_computation_without_matrix_products() -> None:
    from trxstation.sdr import reference as rf
    rng = np.random.default_rng(4)
    a, b = rng.normal(size=300), rng.normal(size=50)
    direct = []
    for s in range(len(a) - len(b) + 1):
        w = a[s:s + len(b)] - a[s:s + len(b)].mean()
        direct.append(float(np.sum(w * (b - b.mean())) / np.sqrt(np.sum(w * w) * np.sum((b - b.mean()) ** 2))))
    assert np.allclose(rf._ncc(a, b), direct, atol=1e-9)
    src = Path(rf.__file__).read_text(encoding="utf-8")
    assert " @ " not in src and "linalg" not in src
