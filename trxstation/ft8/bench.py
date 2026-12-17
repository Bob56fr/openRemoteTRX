# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Banc de mesure des décodeurs FT8 (lot W1a, docs/ft8-cahier-des-charges.md § 5 et § 16).

    python -m trxstation.ft8.bench synth DOSSIER [--gen trx-ft8-gen] [--snr -26 -4] [--files 4] [--signals 10]
                                           [--layout espace|charge] [--seed 1]
        fabrique des créneaux d'essai : signaux FT8 de gen_ft8 (ft8_lib) au SNR voulu dans un bruit blanc,
        décalages en temps et en fréquence tirés au hasard ; la vérité va dans DOSSIER/manifest.json.
    python -m trxstation.ft8.bench run DOSSIER [--decoder ft8_lib[=CHEMIN]] [--decoder jt9[=CHEMIN]] [--depth 3]
                                           [--json RESULTAT.json]
        décode chaque WAV du dossier avec chaque décodeur ; avec manifest.json : taux de décodage par SNR, seuil à
        50 %, faux décodages, écart du DT et du SNR estimé ; sans : messages communs et propres à chaque décodeur.
        Temps de calcul par créneau (horloge et processeur).
    python -m trxstation.ft8.bench record DOSSIER --device NOM [--slots 20]
        enregistre des créneaux réels, calés sur l'heure UTC, depuis une carte son LIBRE (passerelle arrêtée) :
        WAV à 12 kHz nommés AAMMJJ_HHMMSS.wav. Le poste doit déjà être sur une fréquence FT8 (réception seule).

Réception et fichiers seulement : ce banc ne parle jamais au poste.
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from . import decoders as dec
from . import signal as sig

MANIFEST = "manifest.json"
PREFIXES = ("F4", "F5", "F8", "DL1", "DL5", "EA3", "EA5", "G4", "M0", "ON4", "PA3", "SP9", "OK1", "IK2", "HB9",
            "OE3", "LA6", "SM5", "OH2", "YO3")
NOISE_RMS = 0.03                         # bruit du fichier d'essai : loin de l'écrêtage
TIMEOUT_S = 14.0


# ------------------------------------------------------------------------------------------- fichiers d'essai
def _call(rng: random.Random) -> str:
    p = rng.choice(PREFIXES)
    digit = "" if p[-1].isdigit() else str(rng.randint(0, 9))
    return p + digit + "".join(rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(rng.randint(2, 3)))


def _grid(rng: random.Random) -> str:
    return (rng.choice("ABCDEFGHIJKLMNOPQR") + rng.choice("ABCDEFGHIJKLMNOPQR")
            + str(rng.randint(0, 9)) + str(rng.randint(0, 9)))


def random_message(rng: random.Random) -> str:
    a, b = _call(rng), _call(rng)
    kind = rng.randrange(5)
    if kind == 0:
        return f"CQ {a} {_grid(rng)}"
    if kind == 1:
        return f"{a} {b} {_grid(rng)}"
    if kind == 2:
        return f"{a} {b} {rng.randint(-24, 10):+03d}"
    if kind == 3:
        return f"{a} {b} R{rng.randint(-24, 10):+03d}"
    return f"{a} {b} {rng.choice(('RR73', 'RRR', '73'))}"


def frequencies(rng: random.Random, count: int, layout: str) -> list[float]:
    """`espace` : signaux sans recouvrement (sensibilité seule) ; `charge` : au hasard, recouvrements possibles."""
    if layout == "charge":
        return [round(rng.uniform(250, 2800), 1) for _ in range(count)]
    step = (2700 - 300) / count
    return [round(300 + i * step + rng.uniform(0, max(step - 60, 0)), 1) for i in range(count)]


def _generate(gen: tuple[str, ...], message: str, freq: float, workdir: Path) -> np.ndarray:
    out = workdir / "gen.wav"
    res = subprocess.run([*gen, message, str(out), f"{freq:.1f}"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, errors="replace", timeout=30)
    if res.returncode != 0 or not out.is_file():
        raise RuntimeError(f"générateur en échec pour « {message} » : {res.stdout.strip()[:120]}")
    x = sig.read_wav(out)
    out.unlink()
    return x


def _shift(x: np.ndarray, samples: int) -> np.ndarray:
    y = np.zeros_like(x)
    if samples >= 0:
        y[samples:] = x[:len(x) - samples]
    else:
        y[:samples] = x[-samples:]
    return y


def synth(folder: Path, gen: tuple[str, ...], snrs: list[float], files: int, signals: int, layout: str,
          seed: int) -> dict:
    """Fabrique files x len(snrs) créneaux ; renvoie (et écrit) le manifeste."""
    folder.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    noise_rng = np.random.default_rng(seed)
    noise_var = NOISE_RMS ** 2
    manifest: dict = {"generator": "gen_ft8 (ft8_lib)", "layout": layout, "seed": seed, "noise_rms": NOISE_RMS,
                      "files": {}}
    gen_start = round((sig.SLOT_S - sig.SIGNAL_S) / 2, 3)          # gen_ft8 centre le signal dans les 15 s
    with tempfile.TemporaryDirectory() as tmp:
        for snr in snrs:
            for n in range(files):
                total = np.zeros(sig.SLOT_SAMPLES, dtype=np.float64)
                truth = []
                for freq in frequencies(rng, signals, layout):
                    msg = random_message(rng)
                    dt = round(rng.uniform(-0.4, 0.8), 2)
                    x = _generate(gen, msg, freq, Path(tmp))[:sig.SLOT_SAMPLES].astype(np.float64)
                    x = np.pad(x, (0, sig.SLOT_SAMPLES - len(x)))
                    shift = int(round((sig.NOMINAL_START_S + dt - gen_start) * sig.RATE))
                    x = _shift(x, shift)
                    active = x[np.abs(x) > 1e-6]
                    power = float(np.mean(active ** 2)) if len(active) else 0.0
                    if power <= 0:
                        continue
                    x *= (sig.signal_power_for(snr, noise_var) / power) ** 0.5
                    total += x
                    truth.append({"message": msg, "freq_hz": freq, "dt_s": dt})
                total += noise_rng.normal(0.0, NOISE_RMS, sig.SLOT_SAMPLES)
                name = f"snr{snr:+05.1f}_{n:02d}.wav".replace("+", "p").replace("-", "m")
                sig.write_wav(folder / name, total)
                manifest["files"][name] = {"snr_db": snr, "signals": truth}
    (folder / MANIFEST).write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
    return manifest


# ------------------------------------------------------------------------------------------------- décodage
@dataclass
class FileReport:
    name: str
    decoder: str
    wall_s: float
    cpu_s: float | None
    error: str
    decodes: list[dict] = field(default_factory=list)   # message, freq_hz, dt_s, snr_db (décodeur), snr_est, flag
    snr_db: float | None = None                          # vérité (fichier d'essai)
    expected: int = 0
    found: int = 0
    false: int = 0
    dt_errors: list[float] = field(default_factory=list)
    snr_errors: list[float] = field(default_factory=list)


def score(decodes: list[dict], truth: list[dict]) -> tuple[int, int, list[float]]:
    """(trouvés, faux, écarts de DT) : un décodé compte s'il reproduit exactement un message de la vérité."""
    by_msg = {t["message"]: t for t in truth}
    seen: set[str] = set()
    false = 0
    dt_err = []
    for d in decodes:
        t = by_msg.get(d["message"])
        if t is None:
            false += 1
        elif d["message"] not in seen:
            seen.add(d["message"])
            dt_err.append(round(d["dt_s"] - t["dt_s"], 3))
    return len(seen), false, dt_err


def decode_folder(folder: Path, decoders: dict[str, tuple[str, ...]], depth: int = 3,
                  progress=None) -> list[FileReport]:
    manifest = {}
    if (folder / MANIFEST).is_file():
        manifest = json.loads((folder / MANIFEST).read_text(encoding="utf-8")).get("files", {})
    reports: list[FileReport] = []
    wavs = sorted(p for p in folder.glob("*.wav"))
    with tempfile.TemporaryDirectory() as tmp:
        for i, wav in enumerate(wavs):
            audio = sig.read_wav(wav)
            truth = manifest.get(wav.name)
            for kind, program in decoders.items():
                res = dec.run(kind, program, wav, Path(tmp) / kind, timeout_s=TIMEOUT_S, depth=depth)
                rows = []
                for d in res.decodes:
                    rows.append({"message": d.message, "freq_hz": d.freq_hz, "dt_s": d.dt_s, "snr_db": d.snr_db,
                                 "snr_est": sig.estimate_snr(audio, d.freq_hz, d.dt_s), "flag": d.flag})
                rep = FileReport(wav.name, kind, round(res.wall_s, 3),
                                 None if res.cpu_s is None else round(res.cpu_s, 3), res.error, rows)
                if truth is not None:
                    rep.snr_db = truth["snr_db"]
                    rep.expected = len(truth["signals"])
                    rep.found, rep.false, rep.dt_errors = score(rows, truth["signals"])
                    rep.snr_errors = [round(r["snr_est"] - truth["snr_db"], 1) for r in rows
                                      if r["snr_est"] is not None and r["message"] in
                                      {t["message"] for t in truth["signals"]}]
                reports.append(rep)
            if progress:
                progress(i + 1, len(wavs))
    return reports


def threshold_50(rates: dict[float, float]) -> float | None:
    """SNR où le taux de décodage passe 50 % (interpolation linéaire, en montant) ; None s'il ne le croise pas."""
    pts = sorted(rates.items())
    for (s0, r0), (s1, r1) in zip(pts, pts[1:]):
        if r0 < 0.5 <= r1:
            return round(s0 + (0.5 - r0) * (s1 - s0) / (r1 - r0), 1)
    return None


def summarize(reports: list[FileReport]) -> dict:
    out: dict = {"decoders": {}}
    kinds = sorted({r.decoder for r in reports})
    synthetic = any(r.snr_db is not None for r in reports)
    for kind in kinds:
        mine = [r for r in reports if r.decoder == kind]
        walls = [r.wall_s for r in mine if not r.error]
        cpus = [r.cpu_s for r in mine if r.cpu_s is not None and not r.error]
        d: dict = {
            "files": len(mine), "errors": sorted({r.error for r in mine if r.error}),
            "decodes": sum(len(r.decodes) for r in mine),
            "wall_mean_s": round(statistics.mean(walls), 3) if walls else None,
            "wall_max_s": round(max(walls), 3) if walls else None,
            "cpu_mean_s": round(statistics.mean(cpus), 3) if cpus else None,
        }
        dts = [x["dt_s"] for r in mine for x in r.decodes]
        d["dt_median_s"] = round(statistics.median(dts), 2) if dts else None
        if synthetic:
            by_snr: dict[float, list[int]] = {}
            for r in mine:
                if r.snr_db is None:
                    continue
                acc = by_snr.setdefault(r.snr_db, [0, 0])
                acc[0] += r.found
                acc[1] += r.expected
            rates = {s: (f / e if e else 0.0) for s, (f, e) in by_snr.items()}
            d["rate_by_snr"] = {f"{s:+.1f}": round(v, 3) for s, v in sorted(rates.items())}
            d["threshold_50_db"] = threshold_50(rates)
            d["false"] = sum(r.false for r in mine)
            dt_err = [e for r in mine for e in r.dt_errors]
            snr_err = [e for r in mine for e in r.snr_errors]
            d["dt_error_mean_s"] = round(statistics.mean(dt_err), 3) if dt_err else None
            d["snr_est_error_mean_db"] = round(statistics.mean(snr_err), 2) if snr_err else None
            d["snr_est_error_sd_db"] = round(statistics.pstdev(snr_err), 2) if len(snr_err) > 1 else None
        out["decoders"][kind] = d
    if not synthetic and len(kinds) == 2:
        a, b = kinds
        per_a = {r.name: {x["message"] for x in r.decodes} for r in reports if r.decoder == a}
        per_b = {r.name: {x["message"] for x in r.decodes} for r in reports if r.decoder == b}
        both = only_a = only_b = 0
        est_a: list[float] = []
        est_b: list[float] = []
        for r in reports:
            if r.decoder not in (a, b):
                continue
            other = per_b if r.decoder == a else per_a
            for x in r.decodes:
                if x["message"] not in other.get(r.name, set()) and x["snr_est"] is not None:
                    (est_a if r.decoder == a else est_b).append(x["snr_est"])
        for name in per_a:
            sa, sb = per_a[name], per_b.get(name, set())
            both += len(sa & sb)
            only_a += len(sa - sb)
            only_b += len(sb - sa)
        out["compare"] = {"both": both, f"only_{a}": only_a, f"only_{b}": only_b,
                          f"only_{a}_snr_median": round(statistics.median(est_a), 1) if est_a else None,
                          f"only_{b}_snr_median": round(statistics.median(est_b), 1) if est_b else None}
    return out


def _fmt(v, unit: str = "") -> str:
    if v is None:
        return "-"
    return (f"{v:.2f}" if isinstance(v, float) else str(v)).replace(".", ",") + unit


def print_summary(summary: dict) -> None:
    decs = summary["decoders"]
    kinds = list(decs)
    first = decs[kinds[0]] if kinds else {}
    if "rate_by_snr" in first:
        print("\nTaux de décodage par SNR (dB dans 2 500 Hz)")
        print("  SNR    " + "".join(f"{k:>10}" for k in kinds))
        for snr in first["rate_by_snr"]:
            print(f"  {snr.replace('.', ','):>6} " + "".join(
                f"{_fmt(decs[k]['rate_by_snr'].get(snr, 0) * 100, ' %'):>10}" for k in kinds))
        for k in kinds:
            d = decs[k]
            print(f"\n{k} : seuil à 50 % {_fmt(d['threshold_50_db'], ' dB')} ; faux décodages {d['false']} ; "
                  f"écart du DT {_fmt(d['dt_error_mean_s'], ' s')} ; SNR estimé par la station "
                  f"{_fmt(d['snr_est_error_mean_db'], ' dB')} (écart type {_fmt(d['snr_est_error_sd_db'], ' dB')})")
    if "compare" in summary:
        c = summary["compare"]
        print("\nMessages décodés : " + " ; ".join(f"{k} {_fmt(v)}" for k, v in c.items()))
    print("\nTemps par créneau")
    for k in kinds:
        d = decs[k]
        print(f"  {k:8} moyenne {_fmt(d['wall_mean_s'], ' s')}, maximum {_fmt(d['wall_max_s'], ' s')}, "
              f"processeur {_fmt(d['cpu_mean_s'], ' s')} ; décodés {d['decodes']} ; DT médian "
              f"{_fmt(d['dt_median_s'], ' s')}" + (f" ; ERREURS {', '.join(d['errors'])}" if d["errors"] else ""))


# ----------------------------------------------------------------------------------------------- enregistrement
def record(folder: Path, device: str, slots: int, rate: int = 48000) -> list[Path]:
    """Enregistre `slots` créneaux complets, calés sur l'UTC, en WAV à 12 kHz. Carte son libre exigée."""
    import queue

    import sounddevice as sd

    folder.mkdir(parents=True, exist_ok=True)
    blocks: queue.Queue = queue.Queue()

    def callback(indata, frames, t, status):       # fil de la carte son : rien d'autre qu'une file
        blocks.put((time.time() - frames / rate, indata[:, 0].copy()))

    written: list[Path] = []
    buf: list[np.ndarray] = []
    buf_start: float | None = None
    with sd.InputStream(device=device, channels=1, samplerate=rate, dtype="float32", callback=callback):
        current = sig.slot_start(time.time()) + sig.SLOT_S             # premier créneau COMPLET
        while len(written) < slots:
            t0, data = blocks.get(timeout=5)
            if buf_start is None:
                if t0 + len(data) / rate < current:
                    continue
                skip = max(0, int(round((current - t0) * rate)))
                data, t0 = data[skip:], current
                buf_start = current
            buf.append(data)
            have = sum(len(b) for b in buf)
            if have >= int(sig.SLOT_S * rate):
                x = np.concatenate(buf)
                slot, rest = x[:int(sig.SLOT_S * rate)], x[int(sig.SLOT_S * rate):]
                path = folder / f"{sig.slot_name(buf_start)}.wav"
                sig.write_wav(path, sig.decimate_48k(slot) if rate == 48000 else slot)
                written.append(path)
                print(f"  créneau {len(written)}/{slots} : {path.name}", flush=True)
                buf, buf_start = [rest], buf_start + sig.SLOT_S
    return written


# ------------------------------------------------------------------------------------------------------- entrée
def _decoder_args(values: list[str]) -> dict[str, tuple[str, ...]]:
    out: dict[str, tuple[str, ...]] = {}
    for v in values or [dec.FT8LIB]:
        kind, _, path = v.partition("=")
        if kind not in dec.KINDS:
            raise SystemExit(f"décodeur inconnu : {kind} (choix : {', '.join(dec.KINDS)})")
        found = dec.resolve_program(path or dec.DEFAULT_PROGRAMS[kind])
        if not found:
            raise SystemExit(f"{kind} : programme introuvable ({path or dec.DEFAULT_PROGRAMS[kind]})")
        out[kind] = (found,)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m trxstation.ft8.bench", description="Banc de mesure des décodeurs FT8")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("synth", help="fabriquer des créneaux d'essai à SNR connu")
    s.add_argument("folder", type=Path)
    s.add_argument("--gen", default=dec.GENERATOR)
    s.add_argument("--snr", type=float, nargs=2, default=(-26.0, -4.0), metavar=("MIN", "MAX"))
    s.add_argument("--step", type=float, default=1.0)
    s.add_argument("--files", type=int, default=4)
    s.add_argument("--signals", type=int, default=10)
    s.add_argument("--layout", choices=("espace", "charge"), default="espace")
    s.add_argument("--seed", type=int, default=1)
    r = sub.add_parser("run", help="décoder un dossier de créneaux")
    r.add_argument("folder", type=Path)
    r.add_argument("--decoder", action="append", default=[])
    r.add_argument("--depth", type=int, default=3, choices=(1, 2, 3))
    r.add_argument("--json", type=Path)
    c = sub.add_parser("record", help="enregistrer des créneaux réels (carte son libre)")
    c.add_argument("folder", type=Path)
    c.add_argument("--device", required=True)
    c.add_argument("--slots", type=int, default=20)
    args = ap.parse_args(argv)

    if args.cmd == "synth":
        gen = dec.resolve_program(args.gen)
        if not gen:
            raise SystemExit(f"générateur introuvable : {args.gen} (debian/compiler-ft8lib.sh)")
        lo, hi = sorted(args.snr)
        snrs = [round(lo + i * args.step, 1) for i in range(int(round((hi - lo) / args.step)) + 1)]
        m = synth(args.folder, (gen,), snrs, args.files, args.signals, args.layout, args.seed)
        print(f"{len(m['files'])} créneaux dans {args.folder} (SNR {lo:+.0f} à {hi:+.0f} dB, {args.signals} signaux "
              f"par créneau, {args.layout})")
        return 0
    if args.cmd == "run":
        decoders = _decoder_args(args.decoder)
        reports = decode_folder(args.folder, decoders, args.depth,
                                progress=lambda i, n: print(f"\r  {i}/{n} créneaux", end="", flush=True))
        summary = summarize(reports)
        summary["host"] = {"platform": sys.platform, "decoders": {k: v[0] for k, v in decoders.items()},
                           "depth": args.depth}
        print_summary(summary)
        if args.json:
            args.json.write_text(json.dumps({"summary": summary, "files": [asdict(x) for x in reports]},
                                            indent=1, ensure_ascii=False), encoding="utf-8")
        return 0
    record(args.folder, args.device, args.slots)
    return 0


if __name__ == "__main__":
    sys.exit(main())
