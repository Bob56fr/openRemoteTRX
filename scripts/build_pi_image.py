# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Image Raspberry Pi d'openRemoteTRX (installation express, lot E5a, étape 568 ; cahier § 7.2, décision 15).

Fabriquée par pi-gen (Raspberry Pi OS Lite 64 bits + étape `pi/stage-openremotetrx`) dans Docker, sur une machine
Linux PARAMÉTRABLE : jamais écrite dans le dépôt, lue dans `.pi-image.toml` (ignoré par git) à la racine :

    host = "compte@adresse"            # SSH par clé ; le compte doit être dans le groupe docker (pas de sudo)
    workdir = "openremotetrx-image"    # dossier de travail, relatif au dossier du compte
    cpus = 4                           # processeurs laissés à la fabrication (le reste à la station qui tourne là)

    python scripts/build_pi_image.py lancer [--zip dist/trx-remote-debian-X.Y.Z.zip]
    python scripts/build_pi_image.py etat
    python scripts/build_pi_image.py recuperer          # image .img.xz et son .sha256 dans dist/

L'image contient le paquet Debian de la version (`install.sh --image` dans le chroot) ; au premier démarrage elle
règle le compte créé par Raspberry Pi Imager, installe la dernière version signée, puis ouvre la page d'installation
(https://openremotetrx.local:8443). Refus de lancer si la station de la machine de fabrication émet : la fabrication
ne touche jamais au poste, mais elle charge le processeur (1 h environ).
Pour l'émulation arm64 sur un PC x86, pi-gen a besoin de binfmt_misc : enregistré par un conteneur privilégié
(`tonistiigi/binfmt`), effacé au redémarrage de la machine.
"""
from __future__ import annotations

import argparse
import io
import re
import shlex
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
STAGE = ROOT / "pi" / "stage-openremotetrx"
SETTINGS = ROOT / ".pi-image.toml"
PI_GEN_URL = "https://github.com/RPi-Distro/pi-gen.git"
PI_GEN_REF = "arm64"                         # branche 64 bits de pi-gen ; commit relevé dans le journal
BINFMT_IMAGE = "tonistiigi/binfmt"
RELEASE = "trixie"
HOSTNAME = "openremotetrx"                   # page d'installation à https://openremotetrx.local:8443 (cahier § 6.2)
STATUS_FILE = "/run/trx-remote/gateway-status.json"
HOST_RE = re.compile(r"^[A-Za-z0-9._-]+@[A-Za-z0-9.-]+$")
DIR_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
ZIP_RE = re.compile(r"^trx-remote-debian-(\d+\.\d+\.\d+)\.zip$")


def station_version() -> str:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def load_settings(path: Path = SETTINGS) -> dict:
    if not path.is_file():
        raise SystemExit(f"{path.name} absent : host = \"compte@adresse\", workdir = \"…\" (voir l'aide du script)")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    host, workdir, cpus = data.get("host", ""), data.get("workdir", "openremotetrx-image"), data.get("cpus", 4)
    if not HOST_RE.match(str(host)) or not DIR_RE.match(str(workdir)) or workdir.startswith(("/", "..")) \
            or ".." in workdir.split("/") or not isinstance(cpus, int) or not 1 <= cpus <= 64:
        raise SystemExit(f"{path.name} : host « compte@adresse », workdir relatif, cpus entre 1 et 64")
    return {"host": host, "workdir": workdir, "cpus": cpus}


def pi_gen_config(version: str) -> str:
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
        "STAGE_LIST=\"stage0 stage1 stage2 stage-openremotetrx\"",
        ""])


def choose_zip(given: Path | None, version: str) -> Path:
    path = given or DIST / f"trx-remote-debian-{version}.zip"
    match = ZIP_RE.match(path.name)
    if not path.is_file() or not match:
        raise SystemExit(f"{path} : paquet Debian introuvable (python scripts/build_debian_zip.py, sur la tour radio)")
    if match.group(1) != version:
        raise SystemExit(f"{path.name} n'est pas la version du dépôt ({version})")
    return path


def bundle(zip_path: Path, version: str) -> bytes:
    """Archive envoyée à la machine de fabrication : config de pi-gen + étape openRemoteTRX + paquet Debian."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        def add(name: str, data: bytes, mode: int = 0o644) -> None:
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            tar.addfile(info, io.BytesIO(data))
        add("config", pi_gen_config(version).encode("utf-8"))
        for path in sorted(STAGE.rglob("*")):
            if path.is_file():
                rel = path.relative_to(STAGE.parent).as_posix()
                data = path.read_bytes().replace(b"\r\n", b"\n")
                add(rel, data, 0o755 if path.suffix == ".sh" else 0o644)
        add(f"stage-openremotetrx/00-station/files/{zip_path.name}", zip_path.read_bytes())
    return out.getvalue()


def remote_launch_script(workdir: str, cpus: int) -> str:
    """Script bash lancé sur la machine de fabrication (entrée standard de ssh)."""
    w = shlex.quote(workdir)
    return f"""set -euo pipefail
cd ~ && mkdir -p {w} && cd {w}
if [ -f {STATUS_FILE} ] && ! python3 -c 'import json,sys; sys.exit(json.load(open("{STATUS_FILE}"))["ptt"]["state"] != "RX")'; then
  echo "REFUS : la station de cette machine émet (ou état illisible) : fabrication non lancée" >&2; exit 3
fi
if pgrep -f build-docker.sh >/dev/null; then echo "REFUS : une fabrication est déjà en cours" >&2; exit 4; fi
[ -d pi-gen ] || git clone --quiet {PI_GEN_URL} pi-gen
cd pi-gen
git fetch --quiet origin {PI_GEN_REF} && git checkout --quiet -B {PI_GEN_REF} origin/{PI_GEN_REF}
rm -rf stage-openremotetrx deploy
tar -xf ../bundle.tar
touch stage2/SKIP_IMAGES
[ -e /proc/sys/fs/binfmt_misc/qemu-aarch64 ] || docker run --privileged --rm {BINFMT_IMAGE} --install arm64 >/dev/null
echo "pi-gen $(git rev-parse --short HEAD) ({PI_GEN_REF})" > ../build.log
docker rm -v pigen_work >/dev/null 2>&1 || true
PIGEN_DOCKER_OPTS="--cpus={cpus}" nohup ./build-docker.sh -c config >> ../build.log 2>&1 &
echo "fabrication lancée : python scripts/build_pi_image.py etat"
"""


def _ssh(host: str, script: str) -> int:
    return subprocess.run(["ssh", "-o", "BatchMode=yes", host, "bash -s"], input=script.encode("utf-8")).returncode


def launch(settings: dict, zip_path: Path, version: str) -> int:
    data = bundle(zip_path, version)
    w = shlex.quote(settings["workdir"])
    put = subprocess.run(["ssh", "-o", "BatchMode=yes", settings["host"], f"mkdir -p ~/{w} && cat > ~/{w}/bundle.tar"],
                         input=data)
    if put.returncode != 0:
        return put.returncode
    return _ssh(settings["host"], remote_launch_script(settings["workdir"], settings["cpus"]))


def status(settings: dict) -> int:
    w = shlex.quote(settings["workdir"])
    return _ssh(settings["host"], f"cd ~/{w} && tail -n 15 build.log; pgrep -f build-docker.sh >/dev/null "
                                  f"&& echo '-- en cours' || echo '-- terminée'; ls -la pi-gen/deploy 2>/dev/null || true\n")


def fetch(settings: dict) -> int:
    w = settings["workdir"]
    DIST.mkdir(exist_ok=True)
    code = subprocess.run(["scp", "-o", "BatchMode=yes", f"{settings['host']}:{w}/pi-gen/deploy/*.img.xz",
                           str(DIST)]).returncode
    if code == 0:
        import hashlib
        for image in DIST.glob("*-openRemoteTRX-*-openremotetrx.img.xz"):
            sha = hashlib.sha256(image.read_bytes()).hexdigest()
            (image.parent / (image.name + ".sha256")).write_text(f"{sha}  {image.name}\n", encoding="ascii")
            print(f"{image.name} : {sha}")
    return code


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Image Raspberry Pi d'openRemoteTRX (pi-gen, machine de .pi-image.toml)")
    sub = ap.add_subparsers(dest="action", required=True)
    go = sub.add_parser("lancer", help="envoie le paquet et lance pi-gen (en arrière-plan)")
    go.add_argument("--zip", type=Path, help="paquet Debian (dist/trx-remote-debian-<version>.zip par défaut)")
    sub.add_parser("etat", help="journal et images produites")
    sub.add_parser("recuperer", help="copie l'image dans dist/ avec son .sha256")
    args = ap.parse_args(argv)
    settings = load_settings()
    if args.action == "lancer":
        version = station_version()
        return launch(settings, choose_zip(args.zip, version), version)
    return status(settings) if args.action == "etat" else fetch(settings)


if __name__ == "__main__":
    raise SystemExit(main())
