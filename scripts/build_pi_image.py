# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Images Raspberry Pi d'openRemoteTRX (installation express, lots E5a et E5b, étapes 568-569 ; cahier § 7.2).

Une fabrication pi-gen (Raspberry Pi OS 64 bits, trixie) donne DEUX images :
- `…-openremotetrx-lite.img.xz` : sans bureau (stage2 + `pi/stage-openremotetrx`), page d'installation par le réseau ;
- `…-openremotetrx-bureau.img.xz` : avec bureau (stage3 et stage4 posés sur la précédente, puis
  `pi/stage-openremotetrx-bureau` : la page s'ouvre dans le navigateur du Pi tant que la station n'est pas configurée).

Machine de fabrication PARAMÉTRABLE, jamais écrite dans le dépôt : `.pi-image.toml` (ignoré par git) à la racine.
Deux façons :

    # Debian dans WSL sur un PC Windows (le PC des calculs lourds) : pi-gen natif (sudo sans mot de passe dans WSL)
    host = "compte@adresse"            # SSH par clé vers Windows
    wsl = "Debian"                     # distribution WSL
    windows_dir = "C:/dev/openremotetrx-image"
    workdir = "openremotetrx-image"    # dans le dossier du compte Linux (système de fichiers de WSL, pas /mnt/c)

    # PC Linux : pi-gen dans Docker (compte du groupe docker, sans sudo ; binfmt arm64 par un conteneur privilégié)
    host = "compte@adresse"
    workdir = "openremotetrx-image"
    cpus = 4                           # processeurs laissés à la fabrication

    python scripts/build_pi_image.py lancer [--variante lite|toutes] [--zip dist/trx-remote-debian-X.Y.Z.zip]
    python scripts/build_pi_image.py etat
    python scripts/build_pi_image.py recuperer          # images .img.xz et leurs .sha256 dans dist/

En WSL, `lancer` reste attaché jusqu'à la fin (1 h environ) : une session WSL fermée arrête la fabrication.
Refus de lancer si une station de la machine de fabrication émet : la fabrication ne touche jamais au poste, mais
elle charge le processeur.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import re
import shlex
import subprocess
import tarfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
PI_DIR = ROOT / "pi"
STAGES = ("stage-openremotetrx", "stage-openremotetrx-bureau")
SETTINGS = ROOT / ".pi-image.toml"
PI_GEN_URL = "https://github.com/RPi-Distro/pi-gen.git"
PI_GEN_REF = "arm64"                         # branche 64 bits de pi-gen ; commit relevé dans le journal
BINFMT_IMAGE = "tonistiigi/binfmt"
RELEASE = "trixie"
HOSTNAME = "openremotetrx"                   # page d'installation à https://openremotetrx.local:8443 (cahier § 6.2)
# États de la passerelle de la machine de fabrication : Linux, et station Windows vue depuis WSL
STATUS_FILES = ("/run/trx-remote/gateway-status.json", "/mnt/c/ProgramData/trx-remote/run/gateway-status.json")
VARIANTS = {
    "lite": "stage0 stage1 stage2 stage-openremotetrx",
    "toutes": "stage0 stage1 stage2 stage-openremotetrx stage3 stage4 stage-openremotetrx-bureau",
}
HOST_RE = re.compile(r"^[A-Za-z0-9._-]+@[A-Za-z0-9.-]+$")
DIR_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
WIN_DIR_RE = re.compile(r"^[A-Za-z]:/[A-Za-z0-9._/-]+$")
NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
ZIP_RE = re.compile(r"^trx-remote-debian-(\d+\.\d+\.\d+)\.zip$")


def station_version() -> str:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def load_settings(path: Path = SETTINGS) -> dict:
    if not path.is_file():
        raise SystemExit(f"{path.name} absent : host = \"compte@adresse\", workdir = \"…\" (voir l'aide du script)")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    host, workdir, cpus = data.get("host", ""), data.get("workdir", "openremotetrx-image"), data.get("cpus", 4)
    wsl, windows_dir = data.get("wsl", ""), data.get("windows_dir", "")
    if not HOST_RE.match(str(host)) or not DIR_RE.match(str(workdir)) or workdir.startswith(("/", "..")) \
            or ".." in workdir.split("/") or not isinstance(cpus, int) or not 1 <= cpus <= 64:
        raise SystemExit(f"{path.name} : host « compte@adresse », workdir relatif, cpus entre 1 et 64")
    if wsl and (not NAME_RE.match(str(wsl)) or not WIN_DIR_RE.match(str(windows_dir)) or ".." in windows_dir):
        raise SystemExit(f"{path.name} : wsl = nom de la distribution, windows_dir = « C:/dossier » pour le transfert")
    return {"host": host, "workdir": workdir, "cpus": cpus, "wsl": wsl, "windows_dir": windows_dir}


def pi_gen_config(version: str, variant: str = "toutes") -> str:
    """Fichier `config` de pi-gen. Aucun compte ni mot de passe : Raspberry Pi Imager les règle (ou l'assistant du
    premier démarrage de Raspberry Pi OS)."""
    return "\n".join([
        f"IMG_NAME=openRemoteTRX-{version}",
        f"RELEASE={RELEASE}",
        f"TARGET_HOSTNAME={HOSTNAME}",
        "DEPLOY_COMPRESSION=xz",
        "LOCALE_DEFAULT=en_GB.UTF-8",
        "KEYBOARD_KEYMAP=gb",
        "KEYBOARD_LAYOUT=\"English (UK)\"",
        "TIMEZONE_DEFAULT=Europe/London",
        "ENABLE_SSH=0",
        f"STAGE_LIST=\"{VARIANTS[variant]}\"",
        ""])


def choose_zip(given: Path | None, version: str) -> Path:
    path = given or DIST / f"trx-remote-debian-{version}.zip"
    match = ZIP_RE.match(path.name)
    if not path.is_file() or not match:
        raise SystemExit(f"{path} : paquet Debian introuvable (python scripts/build_debian_zip.py, sur la tour radio)")
    if match.group(1) != version:
        raise SystemExit(f"{path.name} n'est pas la version du dépôt ({version})")
    return path


def bundle(zip_path: Path, version: str, variant: str = "toutes") -> bytes:
    """Archive envoyée à la machine de fabrication : config de pi-gen + étapes openRemoteTRX + paquet Debian."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        def add(name: str, data: bytes, mode: int = 0o644) -> None:
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            tar.addfile(info, io.BytesIO(data))
        add("config", pi_gen_config(version, variant).encode("utf-8"))
        for stage in STAGES:
            for path in sorted((PI_DIR / stage).rglob("*")):
                if path.is_file():
                    rel = path.relative_to(PI_DIR).as_posix()
                    data = path.read_bytes().replace(b"\r\n", b"\n")
                    executable = path.suffix == ".sh" or "/files/" in rel and not path.suffix
                    add(rel, data, 0o755 if executable else 0o644)
        add(f"stage-openremotetrx/00-station/files/{zip_path.name}", zip_path.read_bytes())
    return out.getvalue()


def _refuse_while_transmitting() -> str:
    checks = " ".join(shlex.quote(p) for p in STATUS_FILES)
    return f"""for status in {checks}; do
  if [ -f "$status" ] && ! python3 -c 'import json,sys; sys.exit(json.load(open(sys.argv[1]))["ptt"]["state"] != "RX")' "$status"; then
    echo "REFUS : une station de cette machine émet (ou état illisible : $status) : fabrication non lancée" >&2; exit 3
  fi
done
"""


def _prepare_pi_gen(variant: str) -> str:
    skips = "touch stage2/SKIP_IMAGES" + (" stage4/SKIP_IMAGES" if variant == "toutes" else "")
    return f"""[ -d pi-gen ] || git clone --quiet {PI_GEN_URL} pi-gen
cd pi-gen
git fetch --quiet origin {PI_GEN_REF} && git checkout --quiet -B {PI_GEN_REF} origin/{PI_GEN_REF}
rm -f stage2/SKIP_IMAGES stage4/SKIP_IMAGES
{skips}
"""


def remote_launch_script(workdir: str, cpus: int, variant: str = "toutes") -> str:
    """Script bash lancé sur une machine Linux (entrée standard de ssh) : pi-gen dans Docker, en arrière-plan."""
    w = shlex.quote(workdir)
    return f"""set -euo pipefail
cd ~ && mkdir -p {w} && cd {w}
{_refuse_while_transmitting()}if pgrep -f build-docker.sh >/dev/null; then echo "REFUS : une fabrication est déjà en cours" >&2; exit 4; fi
{_prepare_pi_gen(variant)}rm -rf {" ".join(STAGES)} deploy
tar -xf ../bundle.tar
[ -e /proc/sys/fs/binfmt_misc/qemu-aarch64 ] || docker run --privileged --rm {BINFMT_IMAGE} --install arm64 >/dev/null
echo "pi-gen $(git rev-parse --short HEAD) ({PI_GEN_REF}), variante {variant}" > ../build.log
docker rm -v pigen_work >/dev/null 2>&1 || true
PIGEN_DOCKER_OPTS="--cpus={cpus}" nohup ./build-docker.sh -c config >> ../build.log 2>&1 &
echo "fabrication lancée : python scripts/build_pi_image.py etat"
"""


def wsl_build_script(workdir: str, windows_dir: str, variant: str = "toutes") -> str:
    """Script bash lancé dans WSL : pi-gen natif (build.sh, sudo sans mot de passe), au premier plan."""
    w = shlex.quote(workdir)
    tar = shlex.quote("/mnt/" + windows_dir[0].lower() + windows_dir[2:] + "/bundle.tar")
    return f"""set -euo pipefail
cd ~ && mkdir -p {w} && cd {w}
{_refuse_while_transmitting()}if pgrep -f 'pi-gen/build.sh' >/dev/null; then echo "REFUS : une fabrication est déjà en cours" >&2; exit 4; fi
sudo -n true || {{ echo "REFUS : sudo sans mot de passe nécessaire dans WSL" >&2; exit 5; }}
cp {tar} bundle.tar
{_prepare_pi_gen(variant)}sudo rm -rf {" ".join(STAGES)} deploy work
tar -xf ../bundle.tar
echo "pi-gen $(git rev-parse --short HEAD) ({PI_GEN_REF}), variante {variant}, WSL" > ../build.log
sudo nice -n 10 ./build.sh -c config 2>&1 | tee -a ../build.log | grep --line-buffered -E '^\\[|Error|error:' || true
ls -la deploy
test -n "$(ls deploy/*.img.xz 2>/dev/null)"
"""


def _remote(settings: dict, script: str) -> int:
    shell = f"wsl -d {settings['wsl']} -- bash -s" if settings["wsl"] else "bash -s"
    return subprocess.run(["ssh", "-o", "BatchMode=yes", settings["host"], shell],
                          input=script.encode("utf-8")).returncode


def launch(settings: dict, zip_path: Path, version: str, variant: str) -> int:
    data = bundle(zip_path, version, variant)
    if settings["wsl"]:
        win = settings["windows_dir"]
        mk = subprocess.run(["ssh", "-o", "BatchMode=yes", settings["host"],
                             f"powershell -NoProfile -Command \"New-Item -ItemType Directory -Force -Path '{win}' | Out-Null\""])
        local = DIST / "pi-bundle.tar"
        DIST.mkdir(exist_ok=True)
        local.write_bytes(data)
        try:
            put = subprocess.run(["scp", "-q", "-o", "BatchMode=yes", str(local), f"{settings['host']}:{win}/bundle.tar"])
        finally:
            local.unlink(missing_ok=True)
        if mk.returncode or put.returncode:
            return mk.returncode or put.returncode
        return _remote(settings, wsl_build_script(settings["workdir"], win, variant))
    w = shlex.quote(settings["workdir"])
    put = subprocess.run(["ssh", "-o", "BatchMode=yes", settings["host"], f"mkdir -p ~/{w} && cat > ~/{w}/bundle.tar"],
                         input=data)
    if put.returncode != 0:
        return put.returncode
    return _remote(settings, remote_launch_script(settings["workdir"], settings["cpus"], variant))


def status(settings: dict) -> int:
    w = shlex.quote(settings["workdir"])
    running = "pgrep -f 'pi-gen/build.sh|build-docker.sh' >/dev/null"
    return _remote(settings, f"cd ~/{w} && tail -n 15 build.log; {running} && echo '-- en cours' "
                             f"|| echo '-- terminée'; ls -la pi-gen/deploy 2>/dev/null || true\n")


def fetch(settings: dict) -> int:
    DIST.mkdir(exist_ok=True)
    w = settings["workdir"]
    if settings["wsl"]:
        win = settings["windows_dir"]
        target = "/mnt/" + win[0].lower() + win[2:]
        code = _remote(settings, f"cp ~/{shlex.quote(w)}/pi-gen/deploy/*.img.xz {shlex.quote(target)}/\n")
        source = f"{settings['host']}:{win}/*.img.xz"
    else:
        code, source = 0, f"{settings['host']}:{w}/pi-gen/deploy/*.img.xz"
    if code == 0:
        code = subprocess.run(["scp", "-o", "BatchMode=yes", source, str(DIST)]).returncode
    if code == 0:
        for image in DIST.glob("*openremotetrx*.img.xz"):
            sha = hashlib.sha256(image.read_bytes()).hexdigest()
            (image.parent / (image.name + ".sha256")).write_text(f"{sha}  {image.name}\n", encoding="ascii")
            print(f"{image.name} : {sha}")
    return code


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Images Raspberry Pi d'openRemoteTRX (pi-gen, machine de .pi-image.toml)")
    sub = ap.add_subparsers(dest="action", required=True)
    go = sub.add_parser("lancer", help="envoie le paquet et lance pi-gen")
    go.add_argument("--zip", type=Path, help="paquet Debian (dist/trx-remote-debian-<version>.zip par défaut)")
    go.add_argument("--variante", choices=sorted(VARIANTS), default="toutes",
                    help="lite = sans bureau seulement ; toutes = sans et avec bureau (défaut)")
    sub.add_parser("etat", help="journal et images produites")
    sub.add_parser("recuperer", help="copie les images dans dist/ avec leur .sha256")
    args = ap.parse_args(argv)
    settings = load_settings()
    if args.action == "lancer":
        version = station_version()
        return launch(settings, choose_zip(args.zip, version), version, args.variante)
    return status(settings) if args.action == "etat" else fetch(settings)


if __name__ == "__main__":
    raise SystemExit(main())
