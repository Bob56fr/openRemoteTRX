# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Lien vers le dépanneur interactif, rempli par la station (étape 474, lot D3 de docs/depanneur-cahier-des-charges.md).

Le lien mène à la page WordPress du dépanneur ; tous les paramètres sont APRÈS « # » : un navigateur n'envoie jamais
cette partie au serveur du site (ni journaux du serveur, ni statistiques). Paramètres (lus par la page,
scripts/build_depanneur.py) :
  v    version de la station ;
  s    « Ta station » : os (win / deb / pi), net (lan / wifi, Linux seulement), rig (icom / yaesu / kenwood / other,
       d'après la famille Hamlib du modèle), acc:op (la console web est réservée aux administrateurs) ;
  c    constats du relevé de l'ordinateur (identifiants de trxstation/hostcheck.py), « - » s'il n'y en a aucun ;
  ort  derniers codes ORT des journaux (24 h, avertissement ou plus, 10 au plus, le plus récent d'abord), sans « ORT- » ;
  n    conclusion de départ (mise en sécurité ; constat de l'installation express, étape 571) ;
  l    langue de la page (en, de, es ; français sans paramètre), étape 572.
Lot D3 (étape 573) : `node_for` lit `depanneur_nodes.json` (table [station] de l'arbre, fabriquée par
scripts/build_depanneur.py) : refus, coupure, constat, page de secours -> nœud ; `station_link` est le lien complet de
la station (console web, fin du diagnostic 6.1, page de secours).
JAMAIS d'adresse, de nom de machine, de numéro de série ni de texte de journal : ce lien est fait pour être collé
sur Discord. Lecture seule, aucune dépendance hors stdlib.
"""
from __future__ import annotations

import functools
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .i18n import LANGS as I18N_LANGS

URL = "https://rf-diy.com/assistance-depannage-pour-openremotetrxwan/"
JOURNALS = ("journal-passerelle.jsonl", "journal-superviseur.jsonl")
SERIOUS = ("avertissement", "erreur", "critique")
BRANDS = {1: "yaesu", 2: "kenwood", 3: "icom"}          # famille Hamlib = numéro du modèle // 1000
TAIL_BYTES = 256 * 1024                                 # fin de chaque journal seulement : la page s'ouvre vite
CODE_RE = re.compile(r"^ORT-(\d{4})$")
ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
LANGS = ("en", "de", "es", "pt")                        # langues du dépanneur autres que le français (lot D2 ; pt : 578)
NODE_RE = re.compile(r"^[a-z][a-z0-9-]{1,40}$")         # identifiant d'un nœud du dépanneur
SAFE_RE = re.compile(r"^[A-Za-z0-9=&:,+.~_-]*$")        # caractères acceptés par le bloc WordPress du dépanneur
NODES_FILE = Path(__file__).with_name("depanneur_nodes.json")


@functools.lru_cache(maxsize=2)
def _table(name: str) -> dict[str, str]:
    try:
        data = json.loads(NODES_FILE.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data[name].items() if NODE_RE.match(str(v))}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}                                       # lien sans nœud de départ plutôt qu'une erreur


def _station_nodes() -> dict[str, str]:
    return _table("liens")


def node_for(key: str) -> str | None:
    """Nœud du dépanneur d'un « refus.<code> », « coupure.<code> », « constat.<id> », « secours.<cas> »…"""
    return _table("liens").get(key)


def node_for_code(code: str) -> str | None:
    """Conclusion du dépanneur d'un code ORT (« ORT-2015 » ; raccourcis du champ « J'ai un code », lot D4)."""
    return _table("codes").get(code)


def rig_brand(model: int | None) -> str | None:
    """Marque d'après le numéro Hamlib ; None pour un modèle absent ou factice (1, 2…)."""
    if not isinstance(model, int) or model < 1000:
        return None
    return BRANDS.get(model // 1000, "other")


def os_kind(platform: str = sys.platform, model_file: Path = Path("/proc/device-tree/model")) -> str | None:
    if platform.startswith("win"):
        return "win"
    if not platform.startswith("linux"):
        return None
    try:
        if "raspberry pi" in model_file.read_bytes().decode("utf-8", "replace").lower():
            return "pi"
    except OSError:
        pass
    return "deb"


def route_is_wifi(route: Path = Path("/proc/net/route"), sys_net: Path = Path("/sys/class/net")) -> bool | None:
    """La route par défaut passe-t-elle par une carte Wi-Fi ? None si on ne sait pas (Windows, table illisible)."""
    try:
        lines = route.read_text(encoding="ascii", errors="replace").splitlines()[1:]
    except OSError:
        return None
    for line in lines:
        parts = line.split()
        if len(parts) > 2 and parts[1] == "00000000":
            return (sys_net / parts[0] / "wireless").exists()
    return None


def _tail(path: Path) -> list[str]:
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - TAIL_BYTES))
            data = f.read()
    except OSError:
        return []
    lines = data.decode("utf-8", "replace").splitlines()
    return lines[1:] if size > TAIL_BYTES else lines      # première ligne coupée par le découpage


def recent_codes(state_dir: str | Path, now: float | None = None, hours: float = 24, limit: int = 10) -> list[str]:
    """Numéros des codes ORT récents (« 2015 »), le plus récent d'abord, sans doublon."""
    return codes_from_lines((line for name in JOURNALS for line in _tail(Path(state_dir) / name)), now, hours, limit)


def codes_from_lines(lines: Iterable[str], now: float | None = None, hours: float = 24, limit: int = 10) -> list[str]:
    """Même lecture sur des lignes de journaux structurés déjà lues (rapport de dépannage, lot D4)."""
    now = time.time() if now is None else now
    seen: list[tuple[float, str]] = []
    for line in lines:
        try:
            event = json.loads(line)
            m = CODE_RE.match(str(event.get("code", "")))
            if not m or event.get("gravite") not in SERIOUS:
                continue
            at = datetime.fromisoformat(str(event["ts"]).replace("Z", "+00:00"))
            if at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        ts = at.timestamp()
        if now - hours * 3600 <= ts <= now + 300:
            seen.append((ts, m.group(1)))
    out: list[str] = []
    for _, code in sorted(seen, reverse=True):
        if code not in out:
            out.append(code)
        if len(out) >= limit:
            break
    return out


def fragment(*, version: str | None = None, os: str | None = None, wifi: bool | None = None,
             rig: str | None = None, findings: Iterable[str] | None = None, codes: Iterable[str] = (),
             safe_mode: bool = False, node: str | None = None, lang: str | None = None) -> str:
    """Partie après « # » du lien ; seulement des valeurs connues et des caractères permis."""
    profile = [f"os:{os}"] if os in ("win", "deb", "pi") else []
    if wifi is not None:
        profile.append("net:" + ("wifi" if wifi else "lan"))
    if rig in ("icom", "yaesu", "kenwood", "other"):
        profile.append(f"rig:{rig}")
    profile.append("acc:op")
    parts = []
    if version and re.match(r"^\d+\.\d+\.\d+$", version):
        parts.append(f"v={version}")
    parts.append("s=" + ",".join(profile))
    if findings is not None:
        ids = sorted({f for f in findings if ID_RE.match(f)})
        parts.append("c=" + (".".join(ids) if ids else "-"))
    nums = [c for c in codes if re.match(r"^\d{4}$", c)]
    if nums:
        parts.append("ort=" + ".".join(nums))
    if safe_mode:
        parts.append("n=c-secu")
    elif node and NODE_RE.match(node):            # conclusion de départ (constats de l'installation express, étape 571)
        parts.append(f"n={node}")
    if lang in LANGS:                             # page du dépanneur dans cette langue (lot D2, étape 572)
        parts.append(f"l={lang}")
    elif lang in I18N_LANGS and lang != "fr":     # langue de la station pas encore traduite ici (pt) : l'anglais (576)
        parts.append("l=en")
    out = "&".join(parts)
    assert SAFE_RE.match(out), out
    return out


def link(**kwargs) -> str:
    return URL + "#" + fragment(**kwargs)


def station_link(config_path: str | Path | None, *, lang: str | None = None, safe_mode: bool = False,
                 node: str | None = None, findings: Iterable[str] | None = None) -> str:
    """Lien rempli avec ce que la station sait d'elle-même (version, système, réseau, marque du poste, codes ORT
    récents) ; `findings` = constats d'un relevé de l'ordinateur déjà fait (jamais refait ici : PowerShell prend 1 à
    2 s). Jamais d'exception : un lien moins rempli plutôt qu'un outil en panne."""
    from . import __version__
    kwargs: dict = {"version": __version__, "safe_mode": safe_mode, "node": node, "lang": lang}
    try:
        kwargs["os"] = os_kind()
        kwargs["wifi"] = route_is_wifi()
        if findings is not None:
            kwargs["findings"] = list(findings)
        path = Path(config_path) if config_path else None
        if path is not None and path.exists():
            from . import config as cfgmod
            cfg, _ = cfgmod.load_unchecked(path)
            kwargs["rig"] = rig_brand(cfg.rig.model)
            kwargs["codes"] = recent_codes(cfg.supervisor.state_dir)
    except Exception:                                    # noqa: BLE001 : le lien doit toujours sortir
        pass
    try:
        return link(**kwargs)
    except Exception:                                    # noqa: BLE001
        return URL
