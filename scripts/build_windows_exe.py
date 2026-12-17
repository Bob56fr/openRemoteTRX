# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Fabrique l'installateur EXE de la station pour Windows : dist/openRemoteTRX-Setup-X.Y.Z.exe (+ .sha256).

Installation express, lot E4a (étape 563) ; cahier `docs/installation-express-cahier-des-charges.md` § 7.1 (décisions
7 et 11 : un seul fichier, non signé). Contenu, préparé dans un dossier « stage » puis compilé par Inno Setup (ISCC) :
- `python\\` : Python embarqué officiel, modules de `requirements.lock` (empreintes vérifiées, roues Windows x64) et la
  station, prise dans une COPIE PROPRE du dernier commit (`git archive HEAD`) : mêmes règles que le MSIX ;
- `hamlib\\` : Hamlib 64 bits officiel (zip de la Release, empreinte de son fichier SHA256SUM-w64 ; dernière Release à
  chaque fabrication, version figée ci-dessous sans réseau), licence et lien vers les sources ; trouvé par la station
  (`trxstation/hamlib.py`, `bundled_dir`) ;
- `freedv\\` (facultatif, `--freedv DOSSIER`) : décodeurs FreeDV ;
- `guard\\` : Python embarqué nu + `installguard.py` (garde de l'installateur, bibliothèque standard seule) ;
- `windows\\` : `post-install.ps1`, licence, icône, notice ;
- `bin\\` : un relais `.cmd` par commande (`[project.scripts]` moins celles que le superviseur lance), dossier
  ajouté au PATH du système par `post-install.ps1` (étape 566).

À lancer sur le PC « tour radio » (Inno Setup 6 installé ; `--iscc CHEMIN` sinon), depuis une copie extraite de
`git archive HEAD` avec `--source` (pas de git là-bas). Le paquet n'est PAS signé.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_msix as msix  # noqa: E402  (Python embarqué, téléchargements vérifiés)

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
ISS = Path("windows") / "exe" / "openRemoteTRX.iss"
POST_INSTALL = Path("windows") / "exe" / "post-install.ps1"
GUARD = Path("trxstation") / "express" / "installguard.py"
LOGO = Path("docs") / "marque" / "logo-rond.png"
# Hamlib figé (sans réseau) : mettre à jour quand la fabrication affiche « fige encore ».
HAMLIB_W64_VERSION = "4.7.2"
HAMLIB_W64_SHA256 = "8553bc6c5c6032e8debf99c017e98f58fed7e07e7c25d04815dc3e8bbe3304c7"
HAMLIB_API = "https://api.github.com/repos/Hamlib/Hamlib/releases/latest"
HAMLIB_URL = "https://github.com/Hamlib/Hamlib/releases/download/{v}/hamlib-w64-{v}.zip"
HAMLIB_SUMS = "https://github.com/Hamlib/Hamlib/releases/download/{v}/SHA256SUM-w64-{v}"
HAMLIB_SOURCES = "https://github.com/Hamlib/Hamlib/releases/download/{v}/hamlib-{v}.tar.gz"
HAMLIB_KEEP = ("LICENSE.txt", "COPYING.txt", "COPYING.LIB.txt", "AUTHORS.txt", "README.w64-bin.txt")
VERSION_RE = re.compile(r"^\d+\.\d+(\.\d+)*$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
ISCC_PATHS = (r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe", r"C:\Program Files\Inno Setup 6\ISCC.exe")
GUARD_PTH = f"python{msix.PY_TAG}.zip\n.\n"          # garde : bibliothèque standard seule, aucun site-packages
# Commandes lancées par le superviseur, jamais tapées : pas de relais dans bin\ (même liste que $Commands de installer.ps1)
NOT_COMMANDS = ("trx-gateway", "trx-rigctld", "trx-supervisor")
ENTRY_RE = re.compile(r"^[A-Za-z0-9_.]+:[A-Za-z0-9_]+$")


class HamlibLookupError(RuntimeError):
    pass


def _fetch(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "openRemoteTRX-build"})
    with urllib.request.urlopen(request, timeout=20) as answer:          # adresses fixes, en https
        return answer.read(1_000_000).decode("utf-8", errors="replace")


def parse_sums(text: str, version: str) -> str:
    """Empreinte de hamlib-w64-<version>.zip dans SHA256SUM-w64-<version>."""
    wanted = f"hamlib-w64-{version}.zip"
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == wanted and SHA_RE.match(parts[0].lower()):
            return parts[0].lower()
    raise HamlibLookupError(f"empreinte de {wanted} absente de SHA256SUM-w64-{version}")


def latest_hamlib(fetch=_fetch) -> tuple[str, str]:
    """(version, sha256 du zip w64) de la dernière Release publique de Hamlib."""
    try:
        tag = str(json.loads(fetch(HAMLIB_API)).get("tag_name", ""))
        if not VERSION_RE.match(tag):
            raise HamlibLookupError(f"numéro de version inattendu : {tag!r}")
        return tag, parse_sums(fetch(HAMLIB_SUMS.format(v=tag)), tag)
    except HamlibLookupError:
        raise
    except (OSError, ValueError, AttributeError) as exc:
        raise HamlibLookupError(f"GitHub injoignable ou réponse illisible ({exc})") from exc


def choose_hamlib(fetch=_fetch, say=print) -> tuple[str, str]:
    try:
        version, sha = latest_hamlib(fetch)
    except HamlibLookupError as exc:
        say(f"ATTENTION : dernière Release de Hamlib illisible ({exc}) : version figée {HAMLIB_W64_VERSION}")
        return HAMLIB_W64_VERSION, HAMLIB_W64_SHA256
    if version != HAMLIB_W64_VERSION:
        say(f"Hamlib {version} : le dépôt fige encore {HAMLIB_W64_VERSION} (scripts/build_windows_exe.py)")
    return version, sha


def stage_hamlib(stage: Path, version: str, sha: str) -> None:
    archive = msix.fetch(HAMLIB_URL.format(v=version), sha, f"hamlib-w64-{version}.zip")
    target = stage / "hamlib"
    prefix = f"hamlib-w64-{version}/"
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            if not name.startswith(prefix) or name.endswith("/"):
                continue
            rel = name[len(prefix):]
            if rel.startswith("bin/") or rel in HAMLIB_KEEP:
                out = target / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(z.read(name))
    if not (target / "bin" / "rigctld.exe").is_file():
        raise SystemExit(f"hamlib-w64-{version}.zip : pas de bin/rigctld.exe")
    (target / "SOURCES.txt").write_text(
        f"Hamlib {version} (LGPL-2.1-or-later / GPL-2.0-or-later), binaires officiels non modifiés.\r\n"
        f"Sources : {HAMLIB_SOURCES.format(v=version)}\r\nProjet : https://github.com/Hamlib/Hamlib\r\n",
        encoding="utf-8")


def stage_python(stage: Path, src: Path) -> None:
    embed = msix.fetch(msix.PY_EMBED_URL, msix.PY_EMBED_SHA256, f"python-{msix.PY_VERSION}-embed-amd64.zip")
    python = stage / "python"
    with zipfile.ZipFile(embed) as z:
        z.extractall(python)
    (python / f"python{msix.PY_TAG}._pth").write_text(msix.PTH, encoding="ascii")
    site = python / "Lib" / "site-packages"
    msix.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--quiet", "--require-hashes",
              "--no-deps", "--only-binary=:all:", "--platform", "win_amd64", "--implementation", "cp",
              "--python-version", msix.PY_VERSION.rsplit(".", 1)[0], "--abi", f"cp{msix.PY_TAG}", "--target", str(site),
              "-r", str(src / "requirements.lock")])
    msix.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--quiet", "--no-deps",
              "--no-build-isolation", "--target", str(site), str(src)])
    shutil.rmtree(site / "bin", ignore_errors=True)
    # Garde : Python nu (sans modules), installguard.py à côté.
    guard = stage / "guard"
    with zipfile.ZipFile(embed) as z:
        z.extractall(guard)
    (guard / f"python{msix.PY_TAG}._pth").write_text(GUARD_PTH, encoding="ascii")
    shutil.copy2(src / GUARD, guard / "installguard.py")


def stage_windows(stage: Path, src: Path) -> None:
    folder = stage / "windows"
    folder.mkdir(parents=True)
    shutil.copy2(src / POST_INSTALL, folder / "post-install.ps1")
    shutil.copy2(src / "LICENSE", folder / "LICENSE.txt")
    shutil.copy2(src / "windows" / "notice-windows.html", folder / "notice-windows.html")
    from PIL import Image
    Image.open(src / LOGO).convert("RGBA").save(folder / "openRemoteTRX.ico",
                                                sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (256, 256)])


def commands(src: Path) -> dict[str, str]:
    """{commande: "module:fonction"} des commandes tapées par l'opérateur, d'après [project.scripts]."""
    scripts = tomllib.loads((src / "pyproject.toml").read_text(encoding="utf-8"))["project"]["scripts"]
    return {name: target for name, target in scripts.items() if name not in NOT_COMMANDS}


def relay(name: str, target: str) -> str:
    """Relais .cmd vers le Python embarqué, chemin relatif au relais (%~dp0) ; pur ASCII. Même effet qu'un
    lanceur de pip : sys.argv[0] = nom de la commande, code de sortie = valeur rendue par la fonction."""
    if not ENTRY_RE.match(target) or not re.match(r"^[a-z0-9-]+$", name):
        raise SystemExit(f"commande inattendue dans pyproject.toml : {name} = {target}")
    module, func = target.split(":")
    return ("@echo off\r\n"
            f"rem openRemoteTRX : commande {name} (installateur EXE)\r\n"
            f"\"%~dp0..\\python\\python.exe\" -c \"import sys;sys.argv[0]='{name}';"
            f"from {module} import {func};sys.exit({func}())\" %*\r\n")


def stage_bin(stage: Path, src: Path) -> None:
    folder = stage / "bin"
    folder.mkdir(parents=True)
    for name, target in commands(src).items():
        (folder / f"{name}.cmd").write_bytes(relay(name, target).encode("ascii"))


def iscc_path(given: Path | None) -> Path:
    for candidate in ([given] if given else []) + [Path(p) for p in ISCC_PATHS] + \
            [Path.home() / "AppData" / "Local" / "Programs" / "Inno Setup 6" / "ISCC.exe"]:
        if candidate and candidate.is_file():
            return candidate
    raise SystemExit("ISCC.exe (Inno Setup 6) introuvable : l'installer, ou donner --iscc CHEMIN")


def build(out_dir: Path, *, freedv: Path | None, iscc: Path | None, source: Path | None = None, fetch=_fetch) -> Path:
    compiler = iscc_path(iscc)
    work = Path(tempfile.mkdtemp(prefix="trx-exe-"))
    src, stage = work / "src", work / "stage"
    src.mkdir()
    try:
        if source is not None:                            # PC « tour radio » (sans git) : copie propre déjà extraite
            shutil.copytree(source, src, dirs_exist_ok=True)
        else:
            archive = work / "src.tar"
            msix.run(["git", "-C", str(ROOT), "archive", "--format=tar", "-o", str(archive), "HEAD"])
            with tarfile.open(archive) as tar:
                tar.extractall(src, filter="data")
        version = tomllib.loads((src / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        if version != msix.station_version():
            raise SystemExit(f"version du commit ({version}) différente de la copie de travail : commiter d'abord")
        stage_python(stage, src)
        stage_hamlib(stage, *choose_hamlib(fetch))
        if freedv is not None:
            if not (freedv / "radae_rx.exe").exists():
                raise SystemExit(f"{freedv} : pas de radae_rx.exe (dossier fabriqué par compiler-freedv.sh --windows)")
            shutil.copytree(freedv, stage / "freedv")
        else:
            print("ATTENTION : installateur SANS décodeurs FreeDV (--freedv DOSSIER pour les inclure)", flush=True)
        stage_windows(stage, src)
        stage_bin(stage, src)
        out_dir.mkdir(parents=True, exist_ok=True)
        msix.run([str(compiler), "/Q", f"/DAppVersion={version}", f"/DStage={stage}", f"/DOutDir={out_dir.resolve()}",
                  str(src / ISS)])
        exe = out_dir / f"openRemoteTRX-Setup-{version}.exe"
        (out_dir / (exe.name + ".sha256")).write_text(f"{msix.sha256(exe)}  {exe.name}\n", encoding="ascii")
        return exe
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Installateur EXE de la station pour Windows (Inno Setup, non signé)")
    ap.add_argument("--output", type=Path, default=DIST, help="dossier de l'installateur (dist par défaut)")
    ap.add_argument("--freedv", type=Path, help="décodeurs FreeDV pour Windows (compiler-freedv.sh --windows)")
    ap.add_argument("--iscc", type=Path, help="chemin de ISCC.exe s'il n'est pas à sa place habituelle")
    ap.add_argument("--source", type=Path, help="copie propre du commit déjà extraite (git archive), sans git")
    args = ap.parse_args(argv)
    if sys.platform != "win32":
        raise SystemExit("à fabriquer sous Windows (PC « tour radio »)")
    exe = build(args.output, freedv=args.freedv, iscc=args.iscc, source=args.source)
    print(f"Installateur (non signé) : {exe} ({exe.stat().st_size / 1e6:.0f} Mo)")
    print(f"SHA-256 : {exe.with_name(exe.name + '.sha256').read_text(encoding='ascii').split()[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
