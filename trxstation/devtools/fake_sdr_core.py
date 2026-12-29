# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Faux sdr-core (essais sans SDR ni compilateur) : mêmes arguments utiles, mêmes trames, mêmes commandes.

    python -m trxstation.devtools.fake_sdr_core --serial TEST --fs 2000000 --freq 7100000 --rate 8
Lignes : bruit à -95 dBFS et une porteuse à +100 kHz du centre. Pannes simulées par --fail :
absent (code 3), service (code 4), crash (sortie 1 après --crash-after secondes).
Étalonnage (sdr-core 1.1, lot AN2) : « ant A|B », « meas MS » et repères « mark » ; porteuse de référence simulée
(CAL_* ci-dessous) dont le niveau suit le gain et l'entrée, effet de chaque commande 30 ms après elle.
IQ du canal (sdr-core 1.3, lot AN3) : « iq 1 » envoie un signal BLU à deux tons (1 100 et 1 700 Hz, essai de la
note 1 de l'annexe 9 d'UIT-R SM.1541) avec un peu d'intermodulation et du bruit ; FAKE_SDR_IQ_DB règle son niveau.
Canaux de fond (sdr-core 1.7, lot MC2a) : « chan open ID HZ MODE BW AGC » / « chan close ID » ; trames de type 5 (un ton
de 1 kHz, heure à l'antenne = horloge du système - 30 ms), événements « chan » ouvert / suspendu (hors_plage) / actif /
ferme comme le vrai ; un canal hors de fs/2 x 0,95 autour du centre est suspendu.
"""
from __future__ import annotations

import argparse
import random
import sys
import threading
import time

from ..sdr.frames import (AUDIO_BLOCK, CHAN_HEAD, DB_MIN, DB_STEP, IQ_RATE, TYPE_AUDIO, TYPE_CHAN, TYPE_IQ, encode_frame,
                          encode_json, encode_line)

# porteuse de référence de l'étalonnage : niveau = CAL_BASE - réduction du LNA - (gR - 40), entrée B : - CAL_ISOL
CAL_BASE, CAL_ISOL, CAL_DELAY_S, CAL_FOFF = -20.0, 45.0, 0.030, 7.5
LNA_RED = (0, 6, 12, 18, 24, 30, 36, 42, 64, 70)
BLK = 4096


def tx_on() -> bool:
    """Essais : la porteuse de référence n'existe que si le fichier témoin FAKE_SDR_TX (variable d'environnement) existe
    ou si la variable n'est pas donnée (porteuse permanente)."""
    import os
    flag = os.environ.get("FAKE_SDR_TX")
    return flag is None or os.path.exists(flag)


def iq_block(n0: int, level_db: float, rng: random.Random) -> bytes:
    """20 ms d'IQ : deux tons BLU (USB) à 1 100 et 1 700 Hz, produits d'intermodulation d'ordre 3 à -35 dBc, bruit."""
    import numpy as np
    t = (n0 + np.arange(AUDIO_BLOCK)) / IQ_RATE
    a = 10 ** (level_db / 20) / 2
    x = a * (np.exp(2j * np.pi * 1100 * t) + np.exp(2j * np.pi * 1700 * t))
    x += a * 10 ** (-35 / 20) * (np.exp(2j * np.pi * 500 * t) + np.exp(2j * np.pi * 2300 * t))
    g = np.random.default_rng(rng.randrange(1 << 30))
    x += 10 ** (-100 / 20) * (g.standard_normal(AUDIO_BLOCK) + 1j * g.standard_normal(AUDIO_BLOCK)) / np.sqrt(2)
    out = np.empty(2 * AUDIO_BLOCK, dtype="<f4")
    out[0::2], out[1::2] = x.real, x.imag
    return out.tobytes()


def cal_level(lna: int, gr: int, ant: str) -> float:
    return CAL_BASE - LNA_RED[max(0, min(9, lna))] - (gr - 40) - (CAL_ISOL if ant == "B" else 0.0)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="fake_sdr_core")
    ap.add_argument("--serial", default="TEST")
    ap.add_argument("--fs", type=float, default=2e6)
    ap.add_argument("--freq", type=float, default=7.1e6)
    ap.add_argument("--rate", type=float, default=8)
    ap.add_argument("--bins", type=int, default=1024)
    ap.add_argument("--lna", type=int, default=2)
    ap.add_argument("--gr", type=int, default=50)
    ap.add_argument("--ant", default="A")
    ap.add_argument("--bw", type=int, default=1536)
    ap.add_argument("--decim", type=int, default=1, help="décimation du RSP (sdr-core 1.4)")
    ap.add_argument("--refuse-decim", action="store_true", help="joue un sdr-core 1.3 : --decim refusé (code 2)")
    ap.add_argument("--fft", type=int, default=4096)
    ap.add_argument("--agc", type=int, default=1)
    ap.add_argument("--zoom", type=int, default=1)
    ap.add_argument("--nb", type=int, default=0, choices=range(4))
    ap.add_argument("--zoom-off", type=float, default=0)
    ap.add_argument("--fail", choices=("absent", "service", "crash"), default=None)
    ap.add_argument("--crash-after", type=float, default=1.0)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--overloads", type=int, default=0, help="rafale de surcharges du CAN au démarrage")
    a, _ = ap.parse_known_args(argv)
    out = sys.stdout.buffer
    if a.list:
        print('{"api":3.15,"devices":[{"serial":"%s","hw":2}]}' % a.serial)
        return 0
    if a.refuse_decim and a.decim != 1:
        sys.stderr.write("argument inconnu : --decim\n")
        return 2
    if a.fail == "absent":
        out.write(encode_json({"t": "error", "code": "absent", "detail": a.serial})); out.flush()
        return 3
    if a.fail == "service":
        out.write(encode_json({"t": "error", "code": "service", "detail": "service SDRplay injoignable"})); out.flush()
        return 4
    state = {"freq": a.freq, "lna": a.lna, "gr": a.gr, "rate": a.rate, "agc": a.agc, "stop": False, "audio": 0, "iq": 0,
             "demod": None, "zoom": a.zoom, "zoom_off": a.zoom_off, "ant": a.ant, "nb": a.nb, "chans": {}}
    t_start = time.monotonic()
    history = [(0.0, a.lna, a.gr, a.ant)]            # (instant d'effet, lna, gr, entrée)
    lock = threading.Lock()

    def sample_now() -> int:
        return int((time.monotonic() - t_start) * a.fs)

    def setting_at(ts: float) -> tuple[int, int, str]:
        cur = history[0][1:]
        for h in history:
            if h[0] <= ts:
                cur = h[1:]
        return cur

    def change(lna: int, gr: int, ant: str, what: str) -> None:
        with lock:
            out.write(encode_json({"t": "event", "name": "mark", "what": what, "at": sample_now()}))
            out.flush()
        history.append((time.monotonic() - t_start + CAL_DELAY_S, lna, gr, ant))

    def measure(ms: int) -> None:
        start = sample_now()
        time.sleep(ms / 1000.0)
        n = int(ms / 1000.0 * a.fs / BLK)
        rows = []
        overload = 0
        for i in range(n):
            at = start + i * BLK
            lna, gr, ant = setting_at(at / a.fs)
            car = cal_level(lna, gr, ant) if tx_on() else cal_level(lna, gr, ant) - 200.0
            peak = min(0.0, car + 3.0)
            overload |= int(car > -1.0)
            noise = cal_level(lna, gr, ant) - 90.0                 # bruit du SDR (sans émission)
            ndb = max(noise, car - 60.0 - (10.0 if ant == "B" else 0.0))   # bruit de l'émetteur 5 kHz à côté
            rows.append((at, round(max(car, noise), 1), round(ndb, 1), round(max(peak, noise + 3), 1)))
        with lock:
            for k in range(0, len(rows), 20):
                part = rows[k:k + 20]
                out.write(encode_json({"t": "meas", "at": part[0][0], "blk": BLK, "fs": a.fs, "db": [r[1] for r in part],
                                       "ndb": [r[2] for r in part], "pk": [r[3] for r in part]}))
            lna, gr, ant = setting_at(start / a.fs + ms / 1000.0)
            out.write(encode_json({"t": "meas_end", "foff_hz": CAL_FOFF, "blocks": n, "overload": overload,
                                   "gain_db": round(cal_level(lna, gr, "A") - CAL_BASE + 60.0, 2), "gr_now": gr}))
            out.flush()

    def commands() -> None:
        for line in sys.stdin:
            parts = line.split()
            if parts[:1] == ["freq"] and len(parts) == 2:
                state["freq"] = float(parts[1])
            elif parts[:1] == ["gain"] and len(parts) == 3:
                state["lna"], state["gr"] = int(parts[1]), int(parts[2])
                change(state["lna"], state["gr"], state["ant"], "gain")
            elif parts[:1] == ["ant"] and len(parts) == 2 and parts[1] in ("A", "B"):
                state["ant"] = parts[1]
                change(state["lna"], state["gr"], state["ant"], "ant")
                with lock:
                    out.write(encode_json({"t": "event", "name": "ant", "ant": parts[1]})); out.flush()
            elif parts[:1] == ["meas"] and len(parts) == 2:
                threading.Thread(target=measure, args=(int(parts[1]),), daemon=True).start()
            elif parts[:1] == ["iq"] and len(parts) == 2 and parts[1] in ("0", "1"):
                state["iq"] = int(parts[1])
            elif parts[:1] == ["audio"] and len(parts) == 2:
                state["audio"] = int(parts[1])
            elif parts[:1] == ["demod"] and len(parts) == 4:
                state["demod"] = (int(float(parts[1])), parts[2], int(parts[3]))
            elif parts[:1] == ["agc"] and len(parts) == 2:
                state["agc"] = int(parts[1])
            elif parts[:1] == ["nb"] and len(parts) == 2 and parts[1] in ("0", "1", "2", "3"):
                state["nb"] = int(parts[1])
            elif parts[:1] == ["zoom"] and len(parts) == 3:
                state["zoom"], state["zoom_off"] = int(parts[1]), float(parts[2])
            elif parts[:1] == ["rate"] and len(parts) == 2:
                state["rate"] = float(parts[1])
            elif parts[:2] == ["chan", "open"] and len(parts) == 7:
                cid = int(parts[2])
                with lock:
                    state["chans"][cid] = {"freq": float(parts[3]), "index": 0, "on": True, "resumed": False}
                    out.write(encode_json({"t": "event", "name": "chan", "id": cid, "state": "ouvert",
                                           "freq": float(parts[3])})); out.flush()
            elif parts[:2] == ["chan", "close"] and len(parts) == 3:
                with lock:
                    if state["chans"].pop(int(parts[2]), None) is not None:
                        out.write(encode_json({"t": "event", "name": "chan", "id": int(parts[2]), "state": "ferme"}))
                        out.flush()
            elif parts[:1] == ["quit"]:
                break
        state["stop"] = True

    threading.Thread(target=commands, daemon=True).start()
    out.write(encode_json({"t": "started", "serial": a.serial, "hw": 2, "api": 3.15, "core": "fake", "decim": a.decim,
                           "bw": a.bw})); out.flush()
    for i in range(2 * a.overloads):                       # surcharge qui bascule en rafale (vu sur le vrai RSP)
        out.write(encode_json({"t": "event", "name": "overload", "on": int(i % 2 == 0)}))
    out.flush()
    rng = random.Random(1)
    noise = int((-95 - DB_MIN) / DB_STEP)
    carrier = a.bins // 2 + int(100e3 / a.fs * a.bins)
    t0 = last_status = time.monotonic()
    n_iq = 0
    try:
        while not state["stop"]:
            now = time.monotonic()
            if a.fail == "crash" and now - t0 >= a.crash_after:
                return 1
            values = bytes(min(255, max(0, noise + rng.randint(-6, 6))) for _ in range(a.bins))
            if 0 <= carrier < a.bins:
                values = values[:carrier] + bytes([int((-40 - DB_MIN) / DB_STEP)]) + values[carrier + 1:]
            zoom = max(1, state["zoom"])               # zoom : même ligne, centre et largeur de la fenêtre
            out.write(encode_line(state["freq"] + (state["zoom_off"] if zoom > 1 else 0), a.fs / zoom, values,
                                  -60.0 + rng.uniform(-3, 3) if state["audio"] else None))   # niveau du canal écouté
            if state["audio"]:                              # son : 1 kHz à -20 dBFS, 20 ms par trame
                import math
                import struct
                for _ in range(max(1, int(round(50 / max(1.0, state["rate"]))))):
                    out.write(encode_frame(TYPE_AUDIO, struct.pack("<960h", *(int(3277 * math.sin(2 * math.pi * 1000 * i / 48000))
                                                                             for i in range(960)))))
            if state["iq"]:                                 # IQ du canal : 50 trames de 20 ms par seconde
                import os
                level = float(os.environ.get("FAKE_SDR_IQ_DB", "-30"))
                for _ in range(max(1, int(round(50 / max(1.0, state["rate"]))))):
                    out.write(encode_frame(TYPE_IQ, iq_block(n_iq, level, rng)))
                    n_iq += AUDIO_BLOCK
            n_frames = max(1, int(round(50 / max(1.0, state["rate"]))))
            with lock:
                for cid, c in list(state["chans"].items()):
                    inside = abs(c["freq"] - state["freq"]) <= a.fs / 2 * 0.95
                    if inside != c["on"]:
                        c["on"] = inside
                        c["resumed"] = inside
                        out.write(encode_json({"t": "event", "name": "chan", "id": cid,
                                               "state": "actif" if inside else "suspendu",
                                               "reason": "" if inside else "hors_plage", "freq": c["freq"]}))
                    if not inside:
                        continue
                    import math
                    import struct
                    utc0 = time.time_ns() - 30_000_000 - n_frames * 20_000_000
                    for k in range(n_frames):
                        pcm = struct.pack("<960h", *(int(3277 * math.sin(2 * math.pi * 1000 * (c["index"] + i) / 48000))
                                                     for i in range(960)))
                        flags = 16 if c["resumed"] else 0
                        c["resumed"] = False
                        out.write(encode_frame(TYPE_CHAN, CHAN_HEAD.pack(cid, flags, c["index"],
                                                                         utc0 + k * 20_000_000, c["freq"]) + pcm))
                        c["index"] += 960
            if now - last_status >= 1.0:
                last_status = now
                out.write(encode_json({"t": "status", "fs": a.fs, "freq": state["freq"], "lna": state["lna"],
                                       "gr": state["gr"], "ant": a.ant, "rate": state["rate"], "bins": a.bins,
                                       "agc": state["agc"], "gr_now": 38 if state["agc"] else state["gr"],
                                       "audio": state["audio"], "sql_open": 1, "chan_db": -60.0 if state["audio"] else -200,
                                       "noise_db": -95.0 if state["audio"] else -200,
                                       "gain_db": 61.5,
                                       "overload": 0, "samples": 0, "drops": 0, "gaps": 0,
                                       "zoom": state["zoom"], "iq": state["iq"],
                                       "res_hz": round(a.fs / max(1, state["zoom"] // 2) / 8192, 1)
                                       if state["zoom"] > 1 else round(a.fs / a.fft, 1),
                                       "zfft": 8192 if state["zoom"] > 1 else 0,
                                       "nb": 0 if state["iq"] else state["nb"],
                                       "nb_pct": 0.25 if state["nb"] and not state["iq"] else 0.0, "chans": len(state["chans"])}))
            with lock:
                out.flush()
            time.sleep(1.0 / max(1.0, state["rate"]))
        out.write(encode_json({"t": "stopped"})); out.flush()
    except (BrokenPipeError, OSError):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
