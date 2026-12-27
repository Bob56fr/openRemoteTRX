# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Décodeurs FT8 externes (lot W1a, docs/ft8-cahier-des-charges.md § 5).

Deux programmes, lancés une fois par créneau sur un WAV mono 16 bits à 12 kHz de 15 s :
  - `ft8_lib` : trx-ft8-decode (decode_ft8 de ft8_lib, MIT ; debian/compiler-ft8lib.sh). Il ne calcule PAS le
    rapport signal / bruit (il affiche une note de détection divisée par deux) : `snr_db` = None, la station
    l'estime elle-même (`signal.estimate_snr`). Son temps est le DÉBUT ABSOLU du signal dans le fichier (plus le
    retard de sa cascade de FFT) : ramené ici au DT de WSJT-X (début - 0,5 s) par `FT8LIB_DT_OFFSET_S`.
  - `jt9` : décodeur de WSJT-X (GPL-3), jamais livré par openRemoteTRX ; programme séparé. Il exige un nom de
    fichier horodaté AAMMJJ_HHMMSS.wav (sinon erreur Fortran « Substring out of bounds ») et écrit ses fichiers de
    travail (decoded.txt, timer.out, jt9_wisdom.dat) dans -a / -t : un dossier de travail à lui.

Réception seule : rien ici ne parle au poste.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

FT8LIB = "ft8_lib"
JT9 = "jt9"
KINDS = (FT8LIB, JT9)
DEFAULT_PROGRAMS = {FT8LIB: "trx-ft8-decode", JT9: "jt9"}
GENERATOR = "trx-ft8-gen"
# DT de WSJT-X = début du signal - 0,5 s. decode_ft8 donne le début absolu, en retard de ~0,18 s (mesuré au lot
# W1a : signal de gen_ft8 commencé à 1,18 s, lu 1,36 s ; jt9 lit 0,7) : 0,5 + 0,18.
FT8LIB_DT_OFFSET_S = 0.68
JT9_WAV_NAME = "000000_000000.wav"       # nom horodaté exigé par jt9 (l'heure lue n'est pas utilisée)

_LINE = re.compile(r"^\s*(\d{6})\s+([-+]?\d+(?:\.\d+)?)\s+([-+]?\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)\s+~\s+(.*?)\s*$")
_JT9_FLAG = re.compile(r"^(.*?)\s{2,}(a\d+|\?)$")       # décodage « a priori » (a1…) ou douteux (?) de jt9


@dataclass(frozen=True)
class Decode:
    message: str
    freq_hz: float
    dt_s: float                          # convention de WSJT-X : début du signal - 0,5 s
    snr_db: float | None                 # None : décodeur sans SNR (ft8_lib)
    decoder: str
    flag: str = ""                       # jt9 : « a1 »… (a priori), « ? » (douteux)


@dataclass
class RunResult:
    decoder: str
    decodes: list[Decode] = field(default_factory=list)
    wall_s: float = 0.0
    cpu_s: float | None = None           # temps de processeur du décodeur (None : non mesuré)
    error: str = ""                      # "" = décodage fait ; sinon motif court (absent, délai, code n…)


def parse_line(line: str, decoder: str) -> Decode | None:
    """Une ligne de sortie -> Decode ; None pour tout le reste (<DecodeFinished>, erreurs de dépaquetage…)."""
    m = _LINE.match(line)
    if not m:
        return None
    _, level, t, freq, text = m.groups()
    flag = ""
    if decoder == JT9:
        f = _JT9_FLAG.match(text)
        if f:
            text, flag = f.group(1), f.group(2)
    text = " ".join(text.split())
    if not text or text.startswith("Error ["):
        return None
    if decoder == FT8LIB:
        return Decode(text, float(freq), round(float(t) - FT8LIB_DT_OFFSET_S, 2), None, decoder)
    return Decode(text, float(freq), float(t), float(level), decoder, flag)


def parse_output(out: str, decoder: str) -> list[Decode]:
    decodes = []
    for line in out.splitlines():
        d = parse_line(line, decoder)
        if d is not None:
            decodes.append(d)
    return decodes


def bundled_dir() -> Path:
    """Programmes livrés avec la station sous Windows : dossier `ft8` à côté de l'environnement Python de la version
    installée (comme les décodeurs FreeDV). Sous Debian, compiler-ft8lib.sh les met dans /usr/local/lib/trx-ft8 avec
    des liens dans /usr/local/bin (PATH)."""
    return Path(sys.prefix).parent / "ft8"


def wsjtx_dirs(env: dict | None = None) -> list[Path]:
    """Dossiers habituels de WSJT-X sous Windows (installateur officiel : C:\\WSJT\\wsjtx\\bin ; variantes « improved »
    et installation dans Program Files) : jt9 y est cherché quand il n'est pas dans le PATH (étape 591)."""
    env = os.environ if env is None else env
    out = [Path("C:/WSJT/wsjtx/bin"), Path("C:/WSJT/wsjtx-improved/bin")]
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = env.get(var)
        if base:
            out += [Path(base) / "wsjtx" / "bin", Path(base) / "WSJT-X" / "bin"]
    return out


def resolve_program(path: str, bundled: Path | None = None, *, platform: str = sys.platform,
                    extra_dirs: list[Path] | None = None) -> str | None:
    """Chemin complet : nom seul = PATH puis programmes livrés (puis, pour jt9 sous Windows, dossiers de WSJT-X) ;
    None s'il est introuvable."""
    if Path(path).name == path:
        found = shutil.which(path)
        if found:
            return found
        folder = bundled if bundled is not None else bundled_dir()
        names = (path, path + ".exe") if platform == "win32" and not path.lower().endswith(".exe") else (path,)
        folders = [folder]
        if platform == "win32" and Path(path).stem.lower() == "jt9":
            folders += wsjtx_dirs() if extra_dirs is None else extra_dirs
        for where in folders:
            for name in names:
                if (where / name).is_file():
                    return str(where / name)
        return None
    p = Path(path)
    return str(p) if p.is_file() else None


def command(decoder: str, program: tuple[str, ...], wav: Path, workdir: Path, depth: int = 3) -> list[str]:
    """Ligne de commande d'un décodage (le WAV de jt9 doit déjà porter le nom horodaté, dans `workdir`)."""
    if decoder == FT8LIB:
        return [*program, str(wav)]
    if decoder == JT9:
        return [*program, "-8", "-p", "15", "-d", str(depth), "-a", str(workdir), "-t", str(workdir), str(wav)]
    raise ValueError(f"décodeur inconnu : {decoder}")


def _windows_cpu_s(proc: subprocess.Popen) -> float | None:
    """Temps de processeur d'un enfant TERMINÉ mais pas encore libéré (GetProcessTimes)."""
    try:
        import ctypes
        from ctypes import wintypes
        ft = [wintypes.FILETIME() for _ in range(4)]
        handle = wintypes.HANDLE(int(proc._handle))            # type: ignore[attr-defined]
        if not ctypes.windll.kernel32.GetProcessTimes(handle, *[ctypes.byref(f) for f in ft]):
            return None
        ticks = [(f.dwHighDateTime << 32) | f.dwLowDateTime for f in ft[2:]]   # noyau + utilisateur, en 100 ns
        return sum(ticks) / 1e7
    except Exception:                                           # mesure facultative : jamais d'échec du décodage
        return None


def run(decoder: str, program: tuple[str, ...], wav: Path, workdir: Path, *, timeout_s: float = 13.0,
        depth: int = 3) -> RunResult:
    """Décode UN créneau. Jamais d'exception : un échec revient dans `error`, sans décodés."""
    result = RunResult(decoder)
    wav, workdir = Path(wav).resolve(), Path(workdir).resolve()     # le décodeur tourne DANS workdir
    workdir.mkdir(parents=True, exist_ok=True)
    target = wav
    if decoder == JT9:
        target = workdir / JT9_WAV_NAME
        try:
            shutil.copyfile(wav, target)
        except OSError:
            result.error = "wav"
            return result
    cmd = command(decoder, program, target, workdir, depth)
    usage_before = None
    if sys.platform != "win32":
        import resource
        usage_before = resource.getrusage(resource.RUSAGE_CHILDREN)
    start = time.perf_counter()
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=str(workdir),
                                text=True, errors="replace")
    except OSError:
        result.error = "absent"
        return result
    try:
        out, _ = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        result.wall_s = time.perf_counter() - start
        result.error = "delai"
        return result
    result.wall_s = time.perf_counter() - start
    if usage_before is not None:
        import resource
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        result.cpu_s = (after.ru_utime - usage_before.ru_utime) + (after.ru_stime - usage_before.ru_stime)
    else:
        result.cpu_s = _windows_cpu_s(proc)
    if proc.returncode != 0:
        result.error = f"code {proc.returncode}"
    result.decodes = parse_output(out, decoder)
    if decoder == JT9:
        try:
            os.remove(target)
        except OSError:
            pass
    return result
