# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Diffusion avec analyse du signal, lot AN1 (docs/analyseur-signal-cahier-des-charges.md § 6, § 7) : arbitre du SDR
(qui l'utilise, prise exclusive, refus), suivi du TRX (lu, jamais écrit), source « sdr » de la diffusion (son du SDR,
coupé pendant l'émission, prise rendue à la fin), module « diffusion » avec la source SDR."""
from __future__ import annotations

import asyncio
import json
import struct
from types import SimpleNamespace

import pytest

from trxstation.gateway import sdr_owner
from trxstation.gateway.sdr_owner import Follower, SdrArbiter, SdrBusy, follow_settings, sdr_mode


def _sess(cid, view=False, listen=False, listener=False):
    return SimpleNamespace(client_id=cid, sdr_view=view, sdr_listen=listen, listener=listener)


def test_follow_settings_shift_the_sdr_centre_away_from_the_listened_frequency() -> None:
    s = follow_settings(7_074_000, "PKTUSB")
    assert s == {"center_hz": 7_074_000 + sdr_owner.FOLLOW_OFFSET_HZ, "dfreq_hz": 7_074_000, "mode": "USB"}
    assert sdr_owner.FOLLOW_OFFSET_HZ >= 10_000                     # essai AN0 : jamais la porteuse au centre
    assert sdr_mode("FM") == "NFM" and sdr_mode("CWR") == "CW" and sdr_mode("LSB") == "LSB"
    assert sdr_mode(None) == "USB" and sdr_mode("D-STAR") == "USB"


def test_arbiter_knows_who_uses_the_sdr_and_refuses_a_second_user() -> None:
    sessions = [_sess("a", view=True), _sess("b", listen=True), _sess("v", view=True, listener=True)]
    arb = SdrArbiter(lambda: sessions, pseudo=lambda cid: cid.upper())
    users = arb.users()
    assert [u["who"] for u in users] == ["A", "B"]                  # les visiteurs ne comptent jamais
    assert users[1]["what"] == "listen"
    with pytest.raises(SdrBusy) as exc:                             # « b » écoute : le SDR n'est pas libre pour « a »
        arb.take("a")
    assert exc.value.who == "B" and exc.value.what == "listen" and not arb.held
    sessions[1].sdr_listen = False
    arb.take("a")                                                   # son propre usage ne bloque pas le demandeur
    assert arb.held and arb.owned_by("a") and arb.blocks("b") and not arb.blocks("a")
    with pytest.raises(SdrBusy) as exc:
        arb.take("b")
    assert exc.value.what == "diffusion"
    snap = arb.snapshot()
    assert snap["free"] is False and snap["owner"]["who"] == "A" and snap["owner"]["follow"] is True
    assert "client" not in snap["owner"]                            # identifiant de connexion jamais publié
    assert arb.release("fin") and not arb.held and not arb.release()


def test_ownership_is_released_only_after_the_start_grace() -> None:
    now = [1000.0]
    arb = SdrArbiter(lambda: [], clock=lambda: now[0])
    arb.take("a")
    now[0] += 5
    assert arb.release_if_idle() is False and arb.held               # diffusion en train de démarrer
    now[0] += sdr_owner.TAKE_GRACE_S
    assert arb.release_if_idle() is True and not arb.held


def test_follower_reads_the_rig_and_only_sets_the_sdr() -> None:
    arb = SdrArbiter(lambda: [])
    rig = [7_074_000, "USB"]
    calls = []

    async def call(data):
        calls.append(data)
        return {}

    f = Follower(arb, lambda: (rig[0], rig[1]), call)
    assert asyncio.run(f.tick()) is False and calls == []          # pas de prise : rien
    arb.take("a", follow=True)
    assert asyncio.run(f.tick()) is True
    assert calls[-1] == {"action": "set", "args": follow_settings(7_074_000, "USB")}
    assert asyncio.run(f.tick()) is False                           # rien n'a changé : rien n'est renvoyé
    rig[:] = [14_200_000, "LSB"]
    assert asyncio.run(f.tick()) is True and calls[-1]["args"]["dfreq_hz"] == 14_200_000
    rig[0] = None                                                   # fréquence inconnue : dernier réglage gardé
    assert asyncio.run(f.tick()) is False
    assert all(c["action"] == "set" for c in calls)                 # seulement le SDR, jamais le poste
    arb.release(); arb.take("a", follow=False)                      # réglage libre : la passerelle ne touche à rien
    rig[:] = [3_600_000, "LSB"]
    n = len(calls)
    assert asyncio.run(f.tick()) is False and len(calls) == n


def test_sdr_owner_module_never_talks_to_the_rig() -> None:
    from pathlib import Path
    src = (Path(sdr_owner.__file__)).read_text(encoding="utf-8")
    for word in ("rigctl", "set_freq", "set_mode", "\"F \"", "ptt", "Ptt"):
        assert word not in src


def test_sdr_use_keeps_the_module_awake_while_held() -> None:
    from trxstation.gateway.sdr_use import SdrUse
    said = []
    held = [True]
    use = SdrUse(lambda: [], said.append, clock=lambda: 0.0, held=lambda: held[0])
    use.tick()
    assert said[-1] == {"action": "use", "args": {"on": True, "reserved": True}}   # lot MC2c : canaux suspendus
    held[0] = False
    use.tick()
    assert said[-1] == {"action": "use", "args": {"on": False, "reserved": False}}


def _sdr_audio(tx, asked):
    from trxstation.gateway.audio.sdr_audio import SdrAudio
    return SdrAudio(0, b"T" * 16, lambda: tx[0], request_audio=asked.append, clock=lambda: 0.0)


def _packet(value: int, seq: int = 1) -> bytes:
    return b"ORSA" + b"T" * 16 + seq.to_bytes(4, "little") + struct.pack("<960h", *([value] * 960))


def test_sdr_audio_demodulates_for_the_broadcast_without_any_listener() -> None:
    tx, asked = [False], []
    audio = _sdr_audio(tx, asked)
    audio.set_extra("diffusion", True)
    assert audio.active and asked == [True]
    audio.set_listeners(1); audio.set_listeners(0)
    assert asked == [True]                                          # la diffusion le garde actif
    audio.set_extra("diffusion", False)
    assert not audio.active and asked == [True, False]


def _out(sdr_audio=None, status=None, ended=None):
    from trxstation.gateway.audio.diffusion_out import DiffusionOut

    async def call(data):
        return status[0]
    return DiffusionOut(0, b"T" * 16, SimpleNamespace(), None, lambda: False, call, sdr_audio=sdr_audio,
                        on_end=(lambda: ended.append(1)) if ended is not None else None)


def test_broadcast_takes_the_sdr_sound_and_stays_silent_during_transmission() -> None:
    from trxstation.diffusion import audio as au
    tx, asked = [False], []
    audio = _sdr_audio(tx, asked)
    out = _out(audio, [None])
    out.source = "sdr"
    sub = audio.subscribe()
    for i in range(4):
        audio.on_packet(_packet(1000, seq=i))
    mix = SimpleNamespace(next=lambda rx: rx, transmitting=False)
    pcm = out.frame(mix, au.SILENCE, sub)
    assert pcm != au.SILENCE                                         # le son du SDR, pas celui du poste
    tx[0] = True                                                     # émission de la station : fondu puis silence
    blocks = [out.frame(mix, b"\x01" * au.PCM_BYTES, sub) for _ in range(4)]
    assert blocks[-1] == au.SILENCE


def test_end_of_broadcast_gives_the_sdr_back_and_a_silent_module_does_not() -> None:
    status, ended = [{"active": True, "source": "sdr"}], []
    out = _out(None, status, ended)
    out.close_feed = lambda: asyncio.sleep(0)

    async def run():
        out._feed = None
        out.overloaded = lambda: False
        out._feed_loop = lambda: asyncio.sleep(0)
        await out.poll()
        assert ended == [] and out.source == "sdr"
        status[0] = None                                             # module muet : on ne juge pas
        await out.poll()
        assert ended == []
        status[0] = {"active": False}
        await out.poll()
        assert ended == [1]
    asyncio.run(run())


# ------------------------------------------------------------------ session de la passerelle


def _session(sent, arbiter, sdr_calls, diff_calls, freq=7_074_000, role="operator", cid="phone"):
    from trxstation.gateway.api.session import ControlSession
    from trxstation.modules.bus import CommandRefused
    ctrl = SimpleNamespace(snapshot=lambda: SimpleNamespace(state="RX"), heartbeat=lambda c: None,
                           config=SimpleNamespace(rig=SimpleNamespace(), safety=SimpleNamespace(allow_replay=False)))
    link = SimpleNamespace(state=SimpleNamespace(frequency_hz=freq, mode="USB"))
    s = ControlSession(cid, ctrl, link, None, None, sent.append, role=role)

    async def sdr_call(data):
        sdr_calls.append(data)
        if data.get("args", {}).get("gr") == 99:
            raise CommandRefused("sdr_invalid", "gr : entier de 20 à 59")
        return {"state": "running"}

    async def diff_call(data):
        diff_calls.append(data)
        if data["args"].get("access") == "refus":
            raise CommandRefused("malformed", "accès")
        return {"active": True, "source": data["args"].get("source", "trx")}
    s.sdr_call, s.diffusion_call, s.sdr_arbiter = sdr_call, diff_call, arbiter
    s.on_sdr_view = lambda sess, on: None
    return s


def _cmd(s, **msg):
    asyncio.run(s.on_message(json.dumps(msg)))


def test_session_broadcast_from_the_sdr_follows_the_rig_and_takes_the_sdr() -> None:
    sessions = []
    arb = SdrArbiter(lambda: sessions)
    sent, sdr_calls, diff_calls = [], [], []
    s = _session(sent, arb, sdr_calls, diff_calls)
    sessions.append(s)
    assert "diffusion_sdr" in s.features()
    _cmd(s, cmd="diffusion", id=1, action="start", args={"access": "prive", "source": "sdr", "sdr": {"follow": True}})
    assert sent[-1]["ok"] is True and arb.owned_by("phone")
    assert sdr_calls[-1]["action"] == "set" and sdr_calls[-1]["args"] == follow_settings(7_074_000, "USB")
    assert diff_calls[-1]["args"]["source"] == "sdr" and "sdr" not in diff_calls[-1]["args"]
    # un second opérateur ne peut plus rien faire du SDR, sauf lire son état ou fermer sa rubrique
    other_sent = []
    other = _session(other_sent, arb, sdr_calls, diff_calls, cid="tablet")
    sessions.append(other)
    _cmd(other, cmd="sdr", id=2, action="watch", args={"on": True})
    assert other_sent[-1]["ok"] is False and other_sent[-1]["reason"] == "sdr_busy" and other.sdr_view is False
    _cmd(other, cmd="sdr", id=3, action="set", args={"gr": 30})
    assert other_sent[-1]["reason"] == "sdr_busy" and other_sent[-1]["what"] == "diffusion"
    _cmd(other, cmd="sdr", id=4, action="state")
    assert other_sent[-1]["ok"] is True
    _cmd(other, cmd="sdr", id=5, action="watch", args={"on": False})
    assert other_sent[-1]["ok"] is True
    # en « suivre le TRX », même le propriétaire ne règle pas le SDR lui-même
    _cmd(s, cmd="sdr", id=6, action="set", args={"gr": 30})
    assert sent[-1]["reason"] == "sdr_busy"
    _cmd(s, cmd="sdr", id=7, action="watch", args={"on": True})
    assert sent[-1]["ok"] is True                                    # sa rubrique reste à lui
    # une seconde diffusion depuis le SDR est refusée en disant qui le tient
    _cmd(other, cmd="diffusion", id=8, action="start", args={"source": "sdr"})
    assert other_sent[-1]["reason"] == "diffusion_sdr_busy" and other_sent[-1]["what"] == "diffusion"


def test_session_refusals_give_the_sdr_back() -> None:
    sessions = []
    arb = SdrArbiter(lambda: sessions)
    sent, sdr_calls, diff_calls = [], [], []
    s = _session(sent, arb, sdr_calls, diff_calls)
    sessions.append(s)
    _cmd(s, cmd="diffusion", id=1, action="start", args={"source": "sdr", "sdr": {"follow": False, "gr": 99}})
    assert sent[-1]["reason"] == "sdr_invalid" and not arb.held      # réglage libre refusé par le module
    _cmd(s, cmd="diffusion", id=2, action="start", args={"access": "refus", "source": "sdr"})
    assert sent[-1]["reason"] == "diffusion_malformed" and not arb.held   # module diffusion : refus -> prise rendue
    _cmd(s, cmd="diffusion", id=3, action="start", args={"source": "sdr", "sdr": {"follow": True, "gr": 30}})
    assert sent[-1]["reason"] == "diffusion_malformed" and not arb.held
    _cmd(s, cmd="diffusion", id=4, action="start", args={"source": "sdr", "sdr": "oui"})
    assert sent[-1]["reason"] == "diffusion_malformed"
    nofreq = _session(sent, arb, sdr_calls, diff_calls, freq=None, cid="x")
    _cmd(nofreq, cmd="diffusion", id=5, action="start", args={"source": "sdr"})
    assert sent[-1]["reason"] == "diffusion_sdr_no_freq" and not arb.held
    nosdr = _session(sent, None, sdr_calls, diff_calls, cid="y")
    assert "diffusion_sdr" not in nosdr.features()
    _cmd(nosdr, cmd="diffusion", id=6, action="start", args={"source": "sdr"})
    assert sent[-1]["reason"] == "diffusion_sdr_absent"
    # réglage libre accepté : le propriétaire règle ensuite le SDR lui-même
    _cmd(s, cmd="diffusion", id=7, action="start",
         args={"source": "sdr", "sdr": {"dfreq_hz": 3_650_000, "center_hz": 3_700_000, "mode": "LSB"}})
    assert sent[-1]["ok"] is True, sent[-1]
    assert arb.owner["follow"] is False
    _cmd(s, cmd="sdr", id=8, action="set", args={"gr": 30})
    assert sent[-1]["ok"] is True


def test_visitor_never_gets_the_sdr_broadcast() -> None:
    arb = SdrArbiter(lambda: [])
    sent, sdr_calls, diff_calls = [], [], []
    v = _session(sent, arb, sdr_calls, diff_calls, role="listener")
    assert "diffusion_sdr" not in v.features()
    _cmd(v, cmd="diffusion", id=1, action="start", args={"source": "sdr"})
    assert sent[-1].get("ok") is not True and not arb.held and diff_calls == []


# ------------------------------------------------------------------ module « diffusion »


def test_diffusion_module_accepts_the_sdr_source_and_never_mutes_outside_bands(tmp_path) -> None:
    asyncio.run(_module_sdr_source(tmp_path))


async def _module_sdr_source(tmp_path) -> None:
    from test_diffusion_module import started
    from trxstation.diffusion.service import ActionRefused
    fake, svc = await started(tmp_path)
    try:
        with pytest.raises(ActionRefused):
            await svc.act("start", {"confirm": True, "source": "fm"})
        st = await svc.act("start", {"confirm": True, "source": "sdr", "voice": True, "operator": "pc"})
        assert st["source"] == "sdr" and st["voice"] is False         # la voix ne vaut que pour la source TRX
        await svc.on_event("freq_mode", {"freq": 145_500_000, "mode": "FM"})
        assert svc.values.get("frequence_hz") != 145_500_000          # le poste ne décide plus des métadonnées
        svc.on_info({"f": 2_500_000_000})                             # valeur hors limites ignorée
        svc.on_info({"f": 1_000_000_000, "m": "NFM"})
        assert svc.values["frequence_hz"] == 1_000_000_000 and svc.values["mode"] == "NFM"
        assert svc.silence_reason() in (None, "pas_de_son")           # jamais « hors_bandes » pour le SDR
    finally:
        await svc.stop("station_stop")
        await fake.stop()


# ------------------------------------------------------------------ SDR pris par un autre programme (ORT-6009)


def test_idle_probe_sees_the_station_sdr_taken_absent_or_free(tmp_path) -> None:
    from trxstation import config as cfgmod
    from trxstation.errors import codes
    from trxstation.sdr.service import SdrService
    emitted = []
    sd = cfgmod.Sdr(enabled=True, serial="170502E910")
    svc = SdrService(sd, tmp_path, None, core_prefix=["fake"], emit=lambda code, **kw: emitted.append((code, kw)))
    listing = {"found": [], "warnings": []}

    def scan(core, configured):
        assert configured == ""                                     # jamais « station » : on veut l'état réel
        return listing["found"], listing["warnings"]

    def probe():
        return asyncio.run(svc.check_device(scan))["state"]

    listing["found"] = [{"serial": "170502E910", "state": "libre", "holder": ""},
                        {"serial": "170502EC10", "state": "pris", "holder": ""}]
    assert probe() == "ok" and emitted == []
    listing["found"] = [{"serial": "170502E910", "state": "pris", "holder": "AIS-catcher"}]
    assert probe() == "taken"
    assert emitted == [(codes.ORT_6009, {"logger": emitted[0][1]["logger"], "serial": "170502E910", "holder": "AIS-catcher"})]
    assert probe() == "taken" and len(emitted) == 1                  # une seule fois par épisode
    listing["found"] = []
    assert probe() == "absent" and len(emitted) == 2
    listing["warnings"] = ["SDRplay : service du fabricant arrêté (état des RSP inconnu)"]
    assert probe() == "unknown" and len(emitted) == 2                # rien d'affirmé
    listing["found"], listing["warnings"] = [{"serial": "170502E910", "state": "libre"}], []
    assert probe() == "ok"
    assert svc.snapshot()["probe"]["state"] == "ok"


def test_gateway_alerts_once_when_the_sdr_is_taken() -> None:
    from trxstation.errors import codes
    from trxstation.gateway.sdr_owner import ProbeWatch
    st = {"serial": "170502E910", "probe": {"state": "ok", "holder": ""}}
    alerts = []

    async def call(data):
        assert data == {"action": "state"}
        return st

    w = ProbeWatch(call, lambda code, **kw: alerts.append((code, kw)))
    assert asyncio.run(w.tick()) is False
    st["probe"] = {"state": "taken", "holder": "AIS-catcher"}
    assert asyncio.run(w.tick()) is True
    assert alerts == [(codes.ORT_6009, {"key": "sdr_probe", "serial": "170502E910", "holder": "AIS-catcher"})]
    assert asyncio.run(w.tick()) is False                             # même épisode : pas de seconde alerte
    st["probe"] = {"state": "unknown"}
    assert asyncio.run(w.tick()) is False and w.last == "taken"
    st["probe"] = {"state": "absent"}
    assert asyncio.run(w.tick()) is False                             # toujours le même épisode (pas libre entre-temps)
    st["probe"] = {"state": "ok"}
    asyncio.run(w.tick())
    st["probe"] = {"state": "absent", "holder": ""}
    assert asyncio.run(w.tick()) is True and alerts[-1][1]["holder"] == "?"
