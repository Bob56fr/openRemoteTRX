# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Analyse du signal, lot AN5a (docs/analyseur-signal-cahier-des-charges.md § 8.2, § 34) : mode A « Mon émission ».

La passerelle dit au module SDR chaque passage en émission ou en réception (« tx », sur SON état PTT, sans attendre) ;
le module règle SON récepteur (cran d'émission de l'étalonnage), ne mesure rien pendant la garde, rend les réglages de
réception au retour ; une émission finie pendant la garde est « trop courte ». Rien ne touche au poste ; un module
gelé, lent ou en panne ne change rien à l'émission (tests de panne ci-dessous)."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from trxstation import config as cfgmod
from trxstation.diffusion import audio as au
from trxstation.sdr import calib, capture as cap

sys.path.insert(0, str(Path(__file__).parent))

TOKEN = b"T" * 16
MASKS = ["uit_sm1541_amateur", "iaru_r1_largeur"]
SERIAL = "TEST1234"


def _sheet(montage: str = "bascule_b", **tx) -> dict:
    g = {"ant": "B", "lna": 2, "gr": 50, "carrier_dbfs": -22.0, **tx}
    return {"format": calib.FORMAT, "serial": SERIAL, "montage": montage, "date": 1, "carrier_hz": 7_100_000,
            "power_w": 5, "ppm": 0.1, "delays_ms": {"ant": 40, "gain": 45}, "guard_ms": 200, "levels": [], "quiet": [],
            "tx_gain": g, "isolation_db": 50.0, "floor_db": 70.0, "tx_noise_dbc": -60.0, "missing": 0}


def _iq_bytes(seconds: float = 0.3) -> bytes:
    n = int(seconds * cap.FS)
    t = np.arange(n) / cap.FS
    x = 0.05 * (np.exp(2j * np.pi * 1100 * t) + np.exp(2j * np.pi * 1700 * t))
    x += (np.random.default_rng(1).normal(size=n) + 1j * np.random.default_rng(2).normal(size=n)) * 1e-5
    out = np.empty(2 * n, dtype="<f4")
    out[0::2], out[1::2] = x.real, x.imag
    return out.tobytes()


# ------------------------------------------------------------------ fiche d'étalonnage du mode A
def test_only_a_sheet_with_a_usable_transmit_step_allows_mode_a(tmp_path: Path) -> None:
    folder = tmp_path / "sdr"
    assert calib.tx_sheet(folder, SERIAL, "bascule_b") is None                     # pas d'étalonnage
    calib.save(folder, _sheet())
    assert calib.tx_sheet(folder, SERIAL, "bascule_b")["tx_gain"]["lna"] == 2
    assert calib.tx_sheet(folder, "AUTRE", "bascule_b") is None                    # SDR changé : périmé
    assert calib.tx_sheet(folder, SERIAL, "coupleur") is None                      # autre montage
    assert calib.tx_sheet(folder, SERIAL, "../x") is None
    assert calib.tx_sheet(folder, SERIAL, "bascule_b", has_b=False) is None        # pas d'entrée B sur ce SDR
    for bad in ({"lna": 9}, {"gr": 10}, {"ant": "C"}, {"lna": True}, {"gr": "50"}):
        calib.save(folder, _sheet("coupleur", **bad))
        assert calib.tx_sheet(folder, SERIAL, "coupleur") is None, bad
    sheet = _sheet("derivation")
    sheet["tx_gain"] = None                                                        # aucun cran sans saturation
    calib.save(folder, sheet)
    assert calib.tx_sheet(folder, SERIAL, "derivation") is None


# ------------------------------------------------------------------ module SDR : séquence du mode A
class _Svc:
    """Module SDR sans sdr-core : commandes écrites et résultats envoyés relevés, horloge réglable."""

    def __init__(self, tmp_path: Path, driver: str = "sdrplay") -> None:
        from test_sdr import FakeBus
        from trxstation.sdr.service import SdrService
        self.now = [1_765_800_000.0]
        self.cmds: list[list[str]] = []
        self.sent: list[dict] = []
        self.emitted: list = []
        self.svc = SdrService(cfgmod.Sdr(enabled=True, serial=SERIAL, driver=driver), tmp_path, FakeBus(),
                              core_prefix=["absent"], audio_secret="s", audio_sink=lambda pk: None,
                              emit=lambda code, **kw: self.emitted.append((code, kw, __import__("traceback").format_exc())), clock=lambda: self.now[0])

        async def write(lines):
            self.cmds.append(list(lines))

        async def publish():
            pass

        self.svc._write_core = write
        self.svc.publish_state = publish
        self.svc._send_analysis = self.sent.append

    async def act(self, **args):
        return await self.svc.on_call({"action": "analyse", "args": args})


def test_mode_a_is_refused_without_calibration_and_offered_per_calibrated_setup(tmp_path: Path) -> None:
    from trxstation.modules.client import CallRefused
    s = _Svc(tmp_path)

    async def run():
        with pytest.raises(CallRefused) as e:
            await s.act(on=True, masks=MASKS, snr_min_db=20, mode="A", montage="bascule_b")
        assert e.value.code == "analyse_not_calibrated" and s.svc.analysis is None
        with pytest.raises(CallRefused):
            await s.act(on=True, masks=MASKS, snr_min_db=20, mode="C")
        assert s.svc.calibrated_montages() == []
        calib.save(s.svc.folder, _sheet())
        s.svc._calibrated = None
        assert s.svc.calibrated_montages() == ["bascule_b"]
        await s.act(on=True, masks=MASKS, snr_min_db=20, mode="A", montage="bascule_b")
        snap = s.svc.snapshot()
        assert snap["analysis"]["mode"] == "A" and snap["analysis"]["montage"] == "bascule_b"
        assert snap["analysis"]["tx"] is None and snap["calibrated"] == ["bascule_b"]
    asyncio.run(run())


def test_the_transmit_sequence_sets_the_receiver_waits_for_the_guard_and_gives_reception_back(tmp_path: Path) -> None:
    s = _Svc(tmp_path)
    calib.save(s.svc.folder, _sheet())

    async def run():
        await s.act(on=True, masks=MASKS, snr_min_db=20, mode="A", montage="bascule_b")
        s.cmds.clear()
        s.svc._on_iq(_iq_bytes())                       # en réception : rien n'est mesuré
        assert s.sent == [] and s.svc._rec is None
        r = await s.act(tx=True)
        assert r["tx"] == "garde"
        assert s.cmds == [["agc 0", "ant B", "gain 2 50"]]                     # cran d'émission de l'étalonnage
        assert s.sent[-1]["state"] == "transition"
        s.svc._on_iq(_iq_bytes())                       # pendant la garde (200 ms) : rien
        assert s.svc._analyser is None and len(s.sent) == 1
        await s.act(tx=True)                            # redit (rappel toutes les 5 s) : rien ne change
        assert len(s.cmds) == 1
        s.now[0] += 0.25
        for _ in range(4):
            s.svc._on_iq(_iq_bytes())
        assert s.svc._tx["phase"] == "mesure" and s.svc.snapshot()["analysis"]["tx"] == "mesure"
        assert any(x.get("state") in ("ok", "pas_de_signal", "non_significatif") for x in s.sent[1:])
        r = await s.act(tx=False)
        assert r["tx"] is None
        st = s.svc.settings
        assert s.cmds[-1] == [f"gain {st.lna} {st.gr}", "ant A", f"agc {int(st.agc)}"]   # réglages de réception
        assert s.sent[-1]["state"] == "attente_tx" and s.svc._analyser is None
        n = len(s.sent)
        s.svc._on_iq(_iq_bytes())                       # de nouveau en réception : rien
        assert len(s.sent) == n
        await s.act(tx=True)                            # émission plus courte que la garde
        s.now[0] += 0.1
        await s.act(tx=False)
        assert s.sent[-1]["state"] == "trop_courte" and s.svc.snapshot()["analysis"]["state"] == "trop_courte"
    asyncio.run(run())


def test_mode_b_ignores_tx_and_the_end_of_the_analysis_gives_reception_back(tmp_path: Path) -> None:
    s = _Svc(tmp_path)
    calib.save(s.svc.folder, _sheet())

    async def run():
        await s.act(on=True, masks=MASKS, snr_min_db=20)
        s.cmds.clear()
        await s.act(tx=True)                            # mode B : « tx » sans effet (la pause reste celle de AN3b)
        assert s.cmds == [] and s.svc._tx is None
        await s.act(on=True, masks=MASKS, snr_min_db=20, mode="A", montage="bascule_b", tx=True)
        assert s.svc._tx is not None
        s.cmds.clear()
        await s.act(on=False)                           # fin de l'analyse pendant une émission
        assert s.svc._tx is None and s.svc.analysis is None
        assert any(c[0].startswith("gain ") for c in s.cmds)        # réglages de réception rendus
    asyncio.run(run())


def test_a_restarted_core_during_a_transmission_gets_the_transmit_step_again(tmp_path: Path) -> None:
    s = _Svc(tmp_path, driver="rtlsdr")
    calib.save(s.svc.folder, _sheet("derivation", ant="A", lna=5, gr=40))

    async def run():
        await s.act(on=True, masks=MASKS, snr_min_db=20, mode="A", montage="derivation", tx=True)
        assert s.cmds[-1] == ["agc 0", "gain 5 40"]                # clé sans choix d'entrée : pas de « ant »
        s.now[0] += 1
        s.svc._on_iq(_iq_bytes())
        assert s.svc._tx["phase"] == "mesure"
        await s.svc._tx_apply()                          # ce que fait la relance de sdr-core (trame « started »)
        assert s.svc._tx["phase"] == "garde" and s.cmds[-1] == ["agc 0", "gain 5 40"]
    asyncio.run(run())


def test_a_capture_of_mode_a_waits_for_the_transmission_and_ends_with_it(tmp_path: Path) -> None:
    s = _Svc(tmp_path)
    calib.save(s.svc.folder, _sheet())

    async def run():
        await s.act(on=True, masks=MASKS, snr_min_db=20, mode="A", montage="bascule_b")
        await s.svc.on_call({"action": "capture", "args": {"op": "start"}, "client": "c1"})
        rec = s.svc._rec
        assert rec is not None and rec.analysis_mode == "A" and rec.montage == "bascule_b"
        s.svc._on_iq(_iq_bytes())                        # réception : la capture attend
        assert rec.seconds == 0
        await s.act(tx=True)
        await s.act(tx=False)                            # trop courte : la capture attend encore
        assert s.svc._rec is rec and rec.end is None
        await s.act(tx=True)
        s.now[0] += 1
        for _ in range(5):
            s.svc._on_iq(_iq_bytes())
        assert rec.seconds > 1
        await s.act(tx=False)
        assert rec.end == "fin_emission"
        for _ in range(400):
            if s.svc.capture_view()["state"] != "processing":
                break
            await asyncio.sleep(0.02)
        return s.svc.capture_view()
    v = asyncio.run(run())
    assert v["state"] == "ready", (v, s.emitted)
    blob = (s.svc._cap_dir / "last.orxa").read_bytes()
    back, man = cap.recorder_from_orxa(blob)
    assert man["analysis_mode"] == "A" and man["montage"] == "bascule_b" and man["end"] == "fin_emission"
    assert back.analysis_mode == "A" and back.montage == "bascule_b"


# ------------------------------------------------------------------ passerelle : fronts PTT, jamais d'attente
class _Hub:
    def __init__(self) -> None:
        self.q: asyncio.Queue = asyncio.Queue()

    def subscribe(self):
        return self.q

    def unsubscribe(self, q) -> None:
        pass


def _gateway(monkeypatch, sdr_call, tx, now, sent, status=None):
    from trxstation.gateway.audio import diffusion_out as do
    from trxstation.gateway.audio.sdr_audio import SdrAudio
    a = {"mode": "A", "montage": "bascule_b", "masks": MASKS, "snr_min_db": 20, "narrow": True, "guard_ms": 200}

    async def call(data):
        return status or {"active": True, "source": "sdr", "voice": True, "analysis": a}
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
    return out, hub, audio


def test_gateway_tells_each_transmit_edge_at_once_and_relays_the_settings(monkeypatch) -> None:
    async def scenario():
        tx, now, calls, sent = [False], [0.0], [], []

        async def sdr_call(data):
            calls.append(data["args"])
        out, hub, _ = _gateway(monkeypatch, sdr_call, tx, now, sent)
        await out.poll()
        assert out.analysis == {"masks": MASKS, "snr_min_db": 20, "narrow": True, "mode": "A", "montage": "bascule_b"}
        assert out.tx_guard_s == 0.2
        await asyncio.sleep(0.01)
        assert calls[0] == {"on": True, **out.analysis}                 # « narrow » enfin relayé (défaut de l'étape 519)
        hub.q.put_nowait(au.SILENCE)
        await asyncio.sleep(0.01)
        assert calls[-1] == {"tx": False}
        tx[0] = True
        hub.q.put_nowait(au.SILENCE)
        await asyncio.sleep(0.01)
        assert calls[-1] == {"tx": True} and not out.analysis_paused   # aussitôt, pas de pause en mode A
        tx[0] = False
        hub.q.put_nowait(au.SILENCE)
        await asyncio.sleep(0.01)
        assert calls[-1] == {"tx": False}                               # aussitôt, sans les 0,5 s du mode B
        n = len(calls)
        for _ in range(3):
            hub.q.put_nowait(au.SILENCE)
        await asyncio.sleep(0.01)
        assert len(calls) == n                                         # au changement seulement
        await out.close_feed()
    asyncio.run(scenario())


@pytest.mark.parametrize("panne", ["gel", "exception", "refus_immediat"])
def test_a_frozen_or_failing_sdr_module_never_holds_the_broadcast_or_the_transmission(monkeypatch, panne) -> None:
    """Test de panne : le module SDR gelé (ne répond jamais), en erreur ou qui lève tout de suite ; la passerelle
    continue d'envoyer le son à chaque trame, ne lit que son propre état PTT et n'attend rien."""
    async def scenario():
        tx, now, sent = [False], [0.0], []
        frozen = asyncio.Event()

        def sdr_call(data):
            if panne == "refus_immediat":
                raise RuntimeError("module absent")

            async def answer():
                if panne == "gel":
                    await frozen.wait()                 # jamais libéré
                raise RuntimeError("panne du module")
            return answer()
        out, hub, _ = _gateway(monkeypatch, sdr_call, tx, now, sent)
        await out.poll()
        for i in range(30):
            tx[0] = (i // 5) % 2 == 1                    # émissions et retours en réception à la suite
            hub.q.put_nowait(au.SILENCE)
            await asyncio.sleep(0)
        await asyncio.sleep(0.02)
        packets = [d for d in sent if d[:4] == au.MAGIC]
        last = out.analysis_tx
        await out.close_feed()
        return packets, last
    packets, last_tx = asyncio.run(scenario())
    assert len(packets) == 30 and last_tx is True


def test_the_broadcast_carries_the_received_transmission_only_after_the_guard_and_never_to_operators() -> None:
    from trxstation.gateway.audio.sdr_audio import SdrAudio
    tx, now = [True], [0.0]
    audio = SdrAudio(0, TOKEN, lambda: tx[0], clock=lambda: now[0])
    op, dif = audio.subscribe(), audio.subscribe()
    loud = (1000).to_bytes(2, "little", signed=True) * 960
    for _ in range(40):
        audio.on_packet(au_packet(loud))
        a = audio.next_block(op, True)
        b = audio.next_block(dif, True, through_tx=True)
    from trxstation.gateway.audio.sdr_audio import SILENCE
    assert a == SILENCE and b != SILENCE


def au_packet(pcm: bytes) -> bytes:
    from trxstation.gateway.audio import sdr_audio as sa
    return sa.MAGIC + TOKEN + (1).to_bytes(4, "little") + pcm


def test_gateway_lets_the_transmission_into_the_broadcast_only_with_voice_and_after_the_guard(monkeypatch) -> None:
    async def scenario():
        tx, now, calls, sent = [False], [0.0], [], []

        async def sdr_call(data):
            calls.append(data["args"])
        out, hub, _ = _gateway(monkeypatch, sdr_call, tx, now, sent)
        await out.poll()
        tx[0] = True
        out._analysis_tick(1)
        first = out._tx_audio()
        now[0] = 0.25
        after = out._tx_audio()
        out.voice = False
        no_voice = out._tx_audio()
        await out.close_feed()
        return first, after, no_voice
    assert asyncio.run(scenario()) == (False, True, False)


# ------------------------------------------------------------------ module « diffusion » : lancement du mode A
def test_diffusion_module_starts_mode_a_only_on_a_calibrated_setup(tmp_path) -> None:
    asyncio.run(_module(tmp_path))


async def _module(tmp_path) -> None:
    from test_diffusion_module import started
    from trxstation.diffusion.service import ActionRefused
    fake, svc = await started(tmp_path)
    try:
        svc.df.analysis = True
        svc.cfg.sdr.serial, svc.cfg.sdr.driver = SERIAL, "sdrplay"
        args = {"confirm": True, "source": "sdr", "voice": True, "operator": "pc",
                "analysis": {"mode": "A", "montage": "bascule_b"}}
        with pytest.raises(ActionRefused) as e:
            await svc.act("start", args)
        assert e.value.reason == "analysis_not_calibrated"
        with pytest.raises(ActionRefused) as e:
            await svc.act("start", {**args, "analysis": {"mode": "B", "montage": "bascule_b"}})
        assert e.value.reason == "malformed"
        calib.save(Path(svc.cfg.supervisor.state_dir) / "sdr", _sheet())
        st = await svc.act("start", args)
        assert st["analysis"]["mode"] == "A" and st["analysis"]["montage"] == "bascule_b"
        assert st["analysis"]["guard_ms"] == 200 and st["voice"] is True    # voix permise en mode A
    finally:
        await svc.act("stop", {"operator": "pc"})
        await fake.stop()
