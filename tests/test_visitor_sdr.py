# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Son du SDR pour les visiteurs (lot S1b-3, étape 632) : un mélange commun, fermé par défaut, SDR dans les bandes
de la station seulement, jamais pendant une émission, part du poste seule coupée hors bandes."""
from __future__ import annotations

import struct

from trxstation import config as cfgmod
from trxstation.gateway.audio.listeners import ListenerMix, TxTap
from trxstation.gateway.audio.pcm import FRAME_BYTES, FRAME_SAMPLES
from trxstation.gateway.audio.sdr_audio import BLOCK, MAGIC, SdrAudio
from trxstation.gateway.audio.visitor_sdr import EXTRA_NAME, VisitorSdr, balance_gains, mix
from trxstation.sdr.service import audio_token

TOKEN = audio_token("secret-des-essais")


def frame(value: int) -> bytes:
    return struct.pack(f"<{FRAME_SAMPLES}h", *([value] * FRAME_SAMPLES))


def first(pcm: bytes) -> int:
    return struct.unpack_from("<h", pcm)[0]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def setup(listeners_sdr=True, balance=0, state="running", dfreq=14_230_000, tx=None):
    clock = Clock()
    tx = tx if tx is not None else {"on": False}
    asked = []
    audio = SdrAudio(0, TOKEN, lambda: tx["on"], request_audio=asked.append, clock=clock)
    access = cfgmod.Access(listeners_sdr=listeners_sdr, listeners_sdr_balance=balance)
    cfg = cfgmod.Config()
    cfg.bands = [cfgmod.Band(name="20m", low_mhz=14.0, high_mhz=14.35)]
    st = {"state": state, "dfreq": dfreq}
    vs = VisitorSdr(audio, lambda: access, cfg.tx_allowed, lambda: st)
    return vs, audio, access, st, asked, tx, clock


def feed(audio: SdrAudio, value: int, n: int = 3) -> None:
    for i in range(n):
        audio.on_packet(MAGIC + TOKEN + struct.pack("<I", i) + struct.pack(f"<{BLOCK}h", *([value] * BLOCK)))


def test_balance_follows_the_page_formula():
    assert balance_gains(0) == (1.0, 1.0)
    assert balance_gains(-100) == (1.0, 0.0) and balance_gains(100) == (0.0, 1.0)
    assert balance_gains(50) == (0.5, 1.0) and balance_gains(-50) == (1.0, 0.5) and balance_gains(999) == (0.0, 1.0)
    assert first(mix(frame(30000), frame(30000), 1.0, 1.0)) == 32767                  # écrêté, jamais replié
    assert first(mix(frame(-30000), frame(-30000), 1.0, 1.0)) == -32768


def test_off_by_default_and_nothing_asked_of_the_module():
    assert cfgmod.Access().listeners_sdr is False and cfgmod.Access().listeners_sdr_balance == 0
    vs, audio, *_ , asked, _tx, _c = setup(listeners_sdr=False)
    feed(audio, 1000)
    rx = frame(200)
    assert vs.mix(rx, False) == rx and vs.status() == {"on": False, "reason": "off"}
    assert asked == [] and EXTRA_NAME not in audio.extra


def test_mixed_once_for_all_visitors_and_the_module_asked_to_demodulate():
    vs, audio, _a, _st, asked, _tx, _c = setup()
    feed(audio, 1000, 6)
    rx1, rx2 = frame(200), frame(300)
    out1 = vs.mix(rx1, False)                       # premier bloc : fondu d'entrée (0 -> 0,4)
    assert vs.status() == {"on": True, "reason": "on"} and asked == [True] and EXTRA_NAME in audio.extra
    assert vs.mix(rx1, False) is out1               # deuxième visiteur, même trame : déjà mêlée, SDR pas avancé
    left = len(vs._sub.queue)
    out2 = vs.mix(rx2, False)
    assert len(vs._sub.queue) == left - 1           # une trame nouvelle = UN bloc du SDR
    assert vs.mix(rx1, False) is out1               # visiteur un peu en retard : trame encore dans le cache
    for _ in range(4):
        out = vs.mix(frame(300), False)
    assert first(out) == 1300                       # fondu fini : poste + SDR à plein
    vs.idle()
    assert asked[-1] is False and EXTRA_NAME not in audio.extra


def test_balance_and_muted_rig_part_only():
    vs, audio, access, *_ = setup(balance=-50)
    feed(audio, 1000, 8)
    for _ in range(4):
        out = vs.mix(frame(200), False)
    assert first(out) == 200 + 500                  # SDR à moitié
    access.listeners_sdr_balance = 100              # relu à chaud : SDR seul
    assert first(vs.mix(frame(200), False)) == 1000
    access.listeners_sdr_balance = 0
    assert first(vs.mix(frame(200), True)) == 1000  # poste hors bandes : sa part coupée, le SDR reste


def test_sdr_outside_the_bands_stopped_or_unknown_never_mixed():
    for kwargs, reason in (({"dfreq": 156_800_000}, "out_of_bands"), ({"dfreq": None}, "out_of_bands"),
                           ({"state": "idle"}, "sdr_stopped"), ({"state": "error"}, "sdr_stopped")):
        vs, audio, *_ = setup(**kwargs)
        feed(audio, 1000, 8)
        rx = frame(200)
        for _ in range(4):
            out = vs.mix(frame(200), False)
        assert first(out) == 200 and vs.status() == {"on": False, "reason": reason}, kwargs
        assert EXTRA_NAME not in audio.extra
    vs, audio, access, st, asked, _tx, _c = setup()
    feed(audio, 1000, 8)
    vs.mix(frame(1), False)
    assert vs.on
    st["dfreq"] = 7_100_000                         # le SDR part hors des bandes de la station : fondu puis rien
    vs.mix(frame(1), False)
    assert not vs.on and asked[-1] is False
    for _ in range(3):
        out = vs.mix(frame(200), False)
    assert first(out) == 200
    access_none = setup()[0]
    access_none.settings = lambda: None             # réglage illisible : prudence, poste seul
    assert access_none.mix(frame(5), False) == frame(5)


def test_never_during_a_transmission():
    tx = {"on": False}
    vs, audio, _a, _st, _asked, tx, clock = setup(tx=tx)
    feed(audio, 1000, 8)
    for _ in range(4):
        out = vs.mix(frame(200), False)
    assert first(out) == 1200
    tx["on"] = True
    for _ in range(3):
        vs.mix(frame(200), False)                   # fondu de sortie (50 ms)
    feed(audio, 1000, 4)
    assert first(vs.mix(frame(200), False)) == 200  # émission : SDR coupé
    tx["on"] = False
    clock.t += 0.2
    assert first(vs.mix(frame(200), False)) == 200  # maintien de 0,5 s après le retour en réception


def test_listener_mix_uses_the_common_mix_and_voice_replaces_it_during_tx():
    vs, audio, *_ = setup()
    feed(audio, 1000, 8)
    tap = TxTap()
    muted = {"on": False}
    a = ListenerMix(tap, lambda: muted["on"], sdr=vs)
    b = ListenerMix(tap, lambda: muted["on"], sdr=vs)
    for _ in range(4):
        rx = frame(200)
        oa, ob = a.next(rx), b.next(rx)
    assert oa is ob and first(oa) == 1200            # même trame mêlée pour les deux visiteurs
    tap.publish(frame(-7))                           # voix de l'opérateur pendant son émission
    rx = frame(200)
    a.next(rx)
    tap.publish(frame(-7))
    assert first(a.next(frame(200))) == -7           # la voix, jamais le SDR par-dessus
    short = ListenerMix(TxTap(), None, sdr=vs).next(b"\x01\x00")
    assert len(short) == FRAME_BYTES


def test_access_validation_and_rendering():
    cfg = cfgmod.Config()
    cfg.access.listeners_sdr_balance = 101
    assert any("listeners_sdr_balance" in p for p in cfgmod.validate(cfg))
    cfg.access.listeners_sdr_balance, cfg.access.listeners_sdr = -40, "oui"
    assert any("listeners_sdr" in p for p in cfgmod.validate(cfg))
    cfg.access.listeners_sdr = True
    text = cfgmod.render_toml(cfg)
    assert "listeners_sdr = true" in text and "listeners_sdr_balance = -40" in text


def test_trx_priority_lowers_the_sdr_while_the_rig_squelch_is_open():
    """Lot S1b-4 (étape 633) : `listeners_sdr_priority` = SDR baissé de 12 dB quand le squelch du POSTE est ouvert."""
    vs, audio, access, *_ = setup()
    squelch = {"open": None}
    vs.squelch_open = lambda: squelch["open"]

    def step(v, a):                                 # un bloc du SDR par trame du poste
        feed(a, 1000, 1)
        return first(v.mix(frame(200), False))
    feed(audio, 1000, 12)
    for _ in range(4):
        out = vs.mix(frame(200), False)
    assert first(out) == 1200
    squelch["open"] = True                          # priorité pas demandée : rien ne change
    assert step(vs, audio) == 1200
    access.listeners_sdr_priority = True
    assert step(vs, audio) == 200 + 250
    squelch["open"] = None                          # squelch non lu : sans effet
    assert step(vs, audio) == 1200
    squelch["open"] = False
    assert step(vs, audio) == 1200
    vs.squelch_open = lambda: 1 / 0                 # lecture en panne : sans effet
    assert step(vs, audio) == 1200
    assert cfgmod.Access().listeners_sdr_priority is False
    cfg = cfgmod.Config()
    cfg.access.listeners_sdr_priority = "oui"
    assert any("listeners_sdr_priority" in p for p in cfgmod.validate(cfg))
