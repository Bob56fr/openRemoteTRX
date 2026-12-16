# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Envoi de la trame des statistiques d'usage (cahier § 4 à § 6, § 9, lot ST2) : commande `trx-stats`.

Lancée souvent par une minuterie (systemd `trx-stats.timer`, tâche planifiée sous Windows) ; elle décide seule s'il
faut envoyer (§ 5) : une fois par jour à l'heure tirée à l'installation (plus ou moins 30 min), ou dès que le dernier
envoi réussi date de plus de 24 h (PC allumé le soir seulement) ; après un échec, pas de nouvel essai avant une heure
(jamais de rafale) ; jamais pendant une émission (état publié par la passerelle). `trx-stats --now` envoie tout de
suite (essai, menu de la console) ; `trx-stats --show` montre la trame sans l'envoyer.

Ni la passerelle ni le superviseur n'envoient : une panne du réseau ou du VPS ne peut rien leur faire. La station
n'ouvre aucun port et n'exécute rien de ce qui revient. Contenu : contrat du dépôt openRemoteTRX-stats § 1 (jamais
d'indicatif, d'adresse, de nom de machine ni de fréquence). Chaque trame envoyée est écrite EN ENTIER dans le journal
(ORT-1023), un échec aussi (ORT-1024), toujours au niveau information (jamais d'alerte ntfy).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..crashguard import guarded
from .. import __version__
from ..errors import codes
from ..errors.emit import emit_event
from . import counter as txc
from .bands import BANDS, BROWSERS

log = logging.getLogger("trxstation.stats")

STATE_FILE = "stats-state.json"
FORMAT = 1
DAY_S = 86400
JITTER_S = 1800                    # ± 30 min autour de l'heure tirée à l'installation
RETRY_S = 3600                     # après un échec : rien avant une heure
MIN_GAP_S = 12 * 3600              # deux créneaux réguliers jamais à moins de 12 h
TIMEOUT_S = 10.0
FRAME_MAX = 2048
GEO_SERVICES = (("cloudflare", "https://www.cloudflare.com/cdn-cgi/trace"),
                ("country.is", "https://api.country.is/"))
USER_AGENT = f"openRemoteTRX-stats/{__version__}"    # générique : ni compte, ni machine
_COUNTRY = re.compile(r"[A-Z]{2}")
_VERSION = re.compile(r"\d{1,4}\.\d{1,4}\.\d{1,4}([.+\-][0-9A-Za-z.+\-]{1,40})?")
_PRINTABLE = re.compile(r"[^\x00-\x1f\x7f]*")

Fetch = Callable[[str], bytes]
Post = Callable[[str, bytes], int]


# ------------------------------------------------------------------ état (stats-state.json)

def state_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / STATE_FILE


def new_state(rng: random.Random | None = None) -> dict[str, Any]:
    rng = rng or random.Random()
    return {"v": FORMAT, "n": 0, "slot_s": rng.randrange(DAY_S), "next_due": 0.0, "last_ok": None,
            "last_try": None, "last_error": "", "last_frame": None}


def read_state(path: Path) -> dict[str, Any] | None:
    """État relu (console, envoi) ; None s'il est absent ou abîmé."""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or d.get("v") != FORMAT:
        return None
    n, slot = d.get("n"), d.get("slot_s")
    if isinstance(n, bool) or not isinstance(n, int) or not 0 <= n <= 10**9:
        return None
    if isinstance(slot, bool) or not isinstance(slot, int) or not 0 <= slot < DAY_S:
        return None
    for key in ("next_due", "last_ok", "last_try"):
        value = d.get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))):
            return None
    d.setdefault("last_error", "")
    d.setdefault("last_frame", None)
    d["next_due"] = float(d.get("next_due") or 0.0)
    return d


def write_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-stats-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=1)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def next_slot(state: dict[str, Any], now: float, rng: random.Random | None = None) -> float:
    """Prochain créneau régulier : l'heure tirée à l'installation (UTC) ± 30 min, au moins 12 h après `now`."""
    rng = rng or random.Random()
    day = now - now % DAY_S
    when = day + state["slot_s"] + rng.uniform(-JITTER_S, JITTER_S)
    while when < now + MIN_GAP_S:
        when += DAY_S
    return when


def due(state: dict[str, Any], now: float) -> bool:
    """Faut-il envoyer maintenant ? (§ 5)"""
    last_ok, last_try = state.get("last_ok"), state.get("last_try")
    if last_try is not None and (last_ok is None or last_try > last_ok) and now - last_try < RETRY_S:
        return False                                   # échec récent : jamais de rafale
    if last_ok is None or now - last_ok >= DAY_S:
        return True                                    # premier envoi, ou plus de 24 h (allumage, rattrapage)
    return now >= state.get("next_due", 0.0)


# ------------------------------------------------------------------ contenu de la trame

def http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        return resp.read(4096)


def http_post(url: str, body: bytes) -> int:
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code


def country(fetch: Fetch = http_get) -> tuple[str, str]:
    """(pays, service) : Cloudflare puis country.is ; (« ?? », « aucun ») si aucun ne répond correctement (§ 6.1).
    Le service voit l'adresse IP de la station (dit à l'installation) ; l'indicatif n'est jamais utilisé."""
    for name, url in GEO_SERVICES:
        try:
            raw = fetch(url).decode("utf-8", "replace")
            if name == "cloudflare":
                code = next((line[4:].strip() for line in raw.splitlines() if line.startswith("loc=")), "")
            else:
                data = json.loads(raw)
                code = data.get("country", "") if isinstance(data, dict) else ""
        except Exception:                            # noqa: BLE001 : réseau, réponse inattendue : service suivant
            continue
        if isinstance(code, str) and _COUNTRY.fullmatch(code) and code != "XX":   # XX : Cloudflare ne sait pas
            return code, name
    return "??", "aucun"


def os_kind(platform: str = sys.platform, model_file: Path = Path("/proc/device-tree/model")) -> str:
    if platform.startswith("win"):
        return "windows"
    try:
        if "raspberry pi" in model_file.read_bytes().decode("utf-8", "replace").lower():
            return "raspberry"
    except OSError:
        pass
    return "linux"


def _clean(text: str, limit: int) -> str:
    text = " ".join(str(text).split())[:limit]
    return text if _PRINTABLE.fullmatch(text) else ""


def rig_names(model: int, hamlib_dir: str = "") -> tuple[str, str]:
    """(marque, modèle) selon Hamlib (`rigctl -l`) ; « ? » si rigctl ne le connaît pas ; ("", "") sans poste."""
    if model <= 0:
        return "", ""
    try:
        from ..hamlib import find_tool
        from ..setup_wizard import parse_rig_list
        rigctl = find_tool("rigctl", hamlib_dir)
        if rigctl is not None:
            out = subprocess.run([rigctl, "-l"], capture_output=True, text=True, timeout=30).stdout
            for n, mfg, name in parse_rig_list(out):
                if n == model:
                    return _clean(mfg, 32) or "?", _clean(name, 48) or "?"
    except Exception:                                # noqa: BLE001 : la marque n'empêche jamais l'envoi
        pass
    return "?", "?"


def tx_seconds(counter: dict[str, Any] | None) -> dict[str, Any]:
    """Cases `tx_s` du contrat d'après `tx-counter.json` (zéros s'il est absent ou abîmé) ; total = somme."""
    data = counter or txc.empty()
    c = data["clients"]
    tx = {"android": c["android"], "android_auto": c["android_auto"], "web": {b: c["web"][b] for b in BROWSERS},
          "autre": c["autre"], "bandes": {b: data["bandes"][b] for b in BANDS}}
    tx["total"] = txc.total(data)
    return tx


def build_frame(*, station_id: str, n: int, geo: tuple[str, str], model: int, names: tuple[str, str], os_name: str,
                counter: dict[str, Any] | None, version: str = __version__) -> dict[str, Any]:
    if not _VERSION.fullmatch(version or "") or len(version) > 48:
        version = "0.0.0"
    return {"v": 1, "station_id": station_id, "n": n, "pays_station": geo[0], "geo_service": geo[1],
            "rig_hamlib": model if 0 <= model <= 99999 else 0, "rig_mfg": names[0] if 0 < model <= 99999 else "",
            "rig_model": names[1] if 0 < model <= 99999 else "", "os": os_name, "version": version,
            "tx_s": tx_seconds(counter)}


def encode(frame: dict[str, Any]) -> bytes:
    return json.dumps(frame, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def transmitting(status_path: str | Path) -> bool:
    """Émission en cours d'après l'état publié par la passerelle (absent ou illisible : non)."""
    from ..status import read_status
    st = read_status(status_path)
    return st is not None and st.ptt.get("state", "RX") != "RX"


# ------------------------------------------------------------------ envoi

def run(cfg, *, force: bool = False, now: float | None = None, fetch: Fetch = http_get, post: Post = http_post,
        names: Callable[[int, str], tuple[str, str]] = rig_names, rng: random.Random | None = None) -> str:
    """Un passage : « pas_encore », « emission », « envoyee » ou « echec »."""
    from ..station_id import ensure_station_id
    now = time.time() if now is None else now
    state_dir = Path(cfg.supervisor.state_dir)
    path = state_path(state_dir)
    state = read_state(path) or new_state(rng)
    if not force and not due(state, now):
        return "pas_encore"
    if transmitting(cfg.supervisor.status_path):
        return "emission"                              # réessayé au passage suivant, sans compter d'échec
    frame = None
    try:
        frame = build_frame(station_id=ensure_station_id(state_dir), n=state["n"] + 1, geo=country(fetch),
                            model=cfg.rig.model, names=names(cfg.rig.model, cfg.tools.hamlib_dir), os_name=os_kind(),
                            counter=txc.read(state_dir / txc.FILE_NAME))
        body = encode(frame)
        if len(body) > FRAME_MAX:
            raise ValueError(f"trame de {len(body)} octets (2048 au plus)")
        code = post(cfg.stats.url, body)
        if code != 204:
            raise ValueError(f"réponse {code} du service")
    except Exception as exc:                           # noqa: BLE001 : réseau, VPS, disque : simple information
        detail = str(exc)[:160] or exc.__class__.__name__
        state.update(last_try=now, last_error=detail)
        emit_event(codes.ORT_1024, logger=log, detail=detail)
        _save(path, state)
        return "echec"
    state.update(n=frame["n"], last_ok=now, last_try=now, last_error="", last_frame=frame,
                 next_due=next_slot(state, now, rng))
    emit_event(codes.ORT_1023, logger=log, service=frame["geo_service"], trame=encode(frame).decode("utf-8"))
    _save(path, state)
    return "envoyee"


def _save(path: Path, state: dict[str, Any]) -> None:
    try:
        write_state(path, state)
    except OSError as exc:
        emit_event(codes.ORT_1022, logger=log, fichier=str(path), erreur=str(exc)[:120])


@guarded("trx-stats")
def main(argv: list[str] | None = None) -> int:
    from .. import config as cfgmod
    from ..logsetup import setup_logging
    from ..paths import default_config_path

    ap = argparse.ArgumentParser(prog="trx-stats", description="Statistiques d'usage d'openRemoteTRX (une trame par jour)")
    ap.add_argument("--config", type=Path, default=default_config_path())
    ap.add_argument("--now", action="store_true", help="envoyer tout de suite (sauf pendant une émission)")
    ap.add_argument("--show", action="store_true", help="montrer la trame sans l'envoyer")
    ap.add_argument("--log-dir", default="", help="dossier du journal (tâche planifiée Windows, sans fenêtre)")
    args = ap.parse_args(argv)
    if args.log_dir:
        from ..logsetup import LOG_DIR_ENV
        os.environ[LOG_DIR_ENV] = args.log_dir
    setup_logging("trx-stats")
    try:
        cfg = cfgmod.load(args.config)
    except cfgmod.ConfigError as exc:
        print("\n".join(exc.problems), file=sys.stderr)
        return 2
    state_dir = Path(cfg.supervisor.state_dir)
    if args.show and not args.now:
        # Aperçu : ni géolocalisation ni envoi (le pays n'est demandé qu'au moment d'envoyer).
        state = read_state(state_path(state_dir)) or new_state()
        from ..station_id import read_station_id
        frame = build_frame(station_id=read_station_id(state_dir) or "?", n=state["n"] + 1,
                            geo=("??", "aucun"), model=cfg.rig.model, names=rig_names(cfg.rig.model, cfg.tools.hamlib_dir),
                            os_name=os_kind(), counter=txc.read(state_dir / txc.FILE_NAME))
        print(json.dumps(frame, ensure_ascii=False, indent=1))
        print("\nAperçu seulement : rien n'est envoyé, pays demandé seulement à l'envoi (« ?? » ici).\n"
              "Pour envoyer tout de suite : trx-stats --now --show", file=sys.stderr)
        return 0
    if args.now and not writable(state_dir):
        # Sans droit d'écriture, le numéro de la trame ne serait pas gardé : la minuterie renverrait le même (refus du VPS).
        print(f"Le dossier d'état {state_dir} n'est pas modifiable par ce compte : rien n'est envoyé.\n"
              "Sous Debian : sudo -u trx trx-stats --now --show", file=sys.stderr)
        return 1
    result = run(cfg, force=args.now)
    if args.now:
        state = read_state(state_path(state_dir)) or {}
        if result == "envoyee":
            if args.show:
                print(json.dumps(state.get("last_frame"), ensure_ascii=False, indent=1))
            print("Trame envoyée (ORT-1023 dans le journal).", file=sys.stderr)
        elif result == "emission":
            print("Émission en cours : rien n'est envoyé (nouvel essai au passage suivant de la minuterie).",
                  file=sys.stderr)
        else:
            print(f"Échec de l'envoi : {state.get('last_error') or '?'} (ORT-1024).", file=sys.stderr)
    return 0                                           # un échec réseau n'est pas une panne du service


def writable(path: Path) -> bool:
    """Dossier d'état modifiable par ce compte (créé s'il manque) ?"""
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    return os.access(path, os.W_OK | os.X_OK)


if __name__ == "__main__":
    raise SystemExit(main())
