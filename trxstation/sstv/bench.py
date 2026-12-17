# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Banc SSTV (lot SS1a), sans station ni poste :

    python -m trxstation.sstv.bench modes
    python -m trxstation.sstv.bench encode IMAGE MODE SORTIE.wav [--rate 48000]
    python -m trxstation.sstv.bench decode ENTREE.wav [--out DOSSIER]

`encode` met l'image à la taille du mode (sans garder les proportions : c'est un outil d'essai) ; `decode` lit un WAV
mono 16 bits (enregistrement du poste, d'un autre programme SSTV…), le ramène à 12 kHz et écrit chaque image trouvée
en PNG, avec son mode, son état et la proportion reçue.
"""
from __future__ import annotations

import argparse
import sys
import wave
from pathlib import Path

import numpy as np

from .decoder import RATE, Decoder, End
from .encoder import encode
from .modes import BY_NAME, MODES


def _read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise SystemExit("WAV 16 bits seulement")
        rate, ch = w.getframerate(), w.getnchannels()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64) / 32768
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x, rate


def _to_rate(x: np.ndarray, rate: int, target: int) -> np.ndarray:
    if rate == target:
        return x
    t_new = np.arange(int(len(x) * target / rate)) / target
    if rate > target:                                   # passe-bas grossier avant de décimer (outil d'essai)
        k = max(1, int(rate / target))
        x = np.convolve(x, np.ones(k) / k, mode="same")
    return np.interp(t_new, np.arange(len(x)) / rate, x)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m trxstation.sstv.bench")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("modes")
    e = sub.add_parser("encode")
    e.add_argument("image")
    e.add_argument("mode", choices=sorted(BY_NAME))
    e.add_argument("out")
    e.add_argument("--rate", type=int, default=48000)
    d = sub.add_parser("decode")
    d.add_argument("wav")
    d.add_argument("--out", default=".")
    a = ap.parse_args(argv)
    if a.cmd == "modes":
        for m in MODES:
            print(f"{m.name:10} {m.label:15} VIS {m.vis:3}  {m.width} x {m.height}  {m.total_s:6.1f} s"
                  f"{'  émission' if m.tx else ''}")
        return 0
    if a.cmd == "encode":
        from PIL import Image
        mode = BY_NAME[a.mode]
        rgb = np.asarray(Image.open(a.image).convert("RGB").resize((mode.width, mode.height)))
        x = encode(mode, rgb, a.rate)
        with wave.open(a.out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(a.rate)
            w.writeframes((x * 32767).astype("<i2").tobytes())
        print(f"{a.out} : {mode.label}, {len(x) / a.rate:.1f} s")
        return 0
    from PIL import Image
    x, rate = _read_wav(Path(a.wav))
    x = _to_rate(x, rate, RATE)
    dec = Decoder(RATE)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    found = 0
    for i in range(0, len(x), 240):
        events = dec.feed(x[i:i + 240])
        if i + 240 >= len(x) and dec.image is not None:
            events.append(dec.abort("fin_du_fichier"))
        for ev in events:
            if isinstance(ev, End):
                found += 1
                name = out / f"{Path(a.wav).stem}-{found}-{ev.mode.name}.png"
                Image.fromarray(ev.image, "RGB").save(name)
                print(f"{name} : {ev.mode.label}, {ev.status} {ev.reason}, {ev.lines}/{ev.mode.height} lignes, "
                      f"début à {ev.start_sample / RATE:.2f} s")
    if not found:
        print("aucune image trouvée")
    return 0


if __name__ == "__main__":
    sys.exit(main())
