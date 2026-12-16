# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Installation express, lot E0 (docs/installation-express-cahier-des-charges.md § 4.1, § 5.1, § 5.4) : les DONNÉES.

- Section `[express]` des fiches techniques `trxstation/rigspec/models/<numéro Hamlib>.toml` (`parse_section`,
  `load_section`) : comment reconnaître un poste qualifié et le configurer sans question.
- Bandes par défaut (`bands.toml`, `default_bands`) : bandes radioamateur de la Région 1 aux limites les plus larges,
  plus la CB de 26 à 27,999 MHz (décisions 4, 12, 13) ; 45 m et 85 m jamais par défaut (décision 6).
- Liste publiée des postes (`postes.json`, fabriquée par scripts/build_express_list.py) : lecture STRICTE
  (`parse_list`), vérification de la signature de l'utilisateur (`verify_list`), choix de la liste à garder (`choose`).

Ce module ne fait que lire des données : il n'ouvre aucun port et ne commande jamais le poste. Une liste publiée ne
peut rien imposer de dangereux : PTT par la CAT seulement, aucune bande, aucun chemin de port, réglages du poste à LIRE
seulement (schéma fermé, toute clé inconnue = liste refusée en entier).
"""
from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

FOLDER = Path(__file__).resolve().parent
MODELS = FOLDER.parent / "rigspec" / "models"
LIST_FILE = FOLDER / "postes.json"          # copie de secours livrée avec la station (§ 4.1)
LIST_NAME = "postes.json"                   # nom signé (« file = postes.json » dans la signature)
LIST_TYPE = "openremotetrx-express-rigs"    # la liste ne vaut que pour ce type de fichier
LIST_FORMAT = 1
MAX_LIST_BYTES = 256 * 1024
MAX_RIGS = 300

CATEGORIES = ("qualifie", "compatible")
IDENTS = ("civ", "ascii")
AUDIO_RULES = ("usb_sibling",)              # carte son sous le même concentrateur USB que le port de commande
SPEEDS = (4800, 9600, 19200, 38400, 57600, 115200)
HEX4_RE = re.compile(r"[0-9A-F]{4}")
HEX2_RE = re.compile(r"[0-9A-F]{2}")
PRODUCT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,63}")
CAT_ID_RE = re.compile(r"ID[0-9]{3,4};")    # réponse à la LECTURE « ID; » (Yaesu, Kenwood)
MODE_RE = re.compile(r"[A-Z][A-Z0-9-]{0,15}")
VERSION_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
CHECK_RE = re.compile(r"[a-z][a-z0-9_]{0,31}")
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 /._()-]{0,63}")
CIV_RESERVED = (0x00, 0xE0)                 # diffusion et adresse du contrôleur : jamais l'adresse d'un poste


class ExpressError(ValueError):
    """Donnée express invalide : fiche livrée (défaut à corriger) ou liste reçue (refusée en entier)."""


# ------------------------------------------------------------------ section [express] d'une fiche technique

@dataclass(frozen=True)
class UsbMatch:
    vid: str
    pid: str
    interface: str = ""      # "" = toute interface ; "00" = port de commande d'un poste composite
    product: str = ""        # nom de produit USB attendu ("" = non vérifié)


@dataclass(frozen=True)
class Express:
    qualified: bool
    station_min: str
    usb: tuple[UsbMatch, ...]
    ident: str
    civ_address: int = 0
    cat_id: str = ""
    speeds: tuple[int, ...] = ()
    ptt: str = "cat"
    audio: str = "usb_sibling"
    tx_modes: tuple[str, ...] = ()
    max_power_w: int = 0
    checks: tuple[str, ...] = ()
    verified: bool = False
    source: str = ""


_SECTION_KEYS = {"qualified", "station_min", "usb", "ident", "civ_address", "cat_id", "speeds", "ptt", "audio",
                 "tx_modes", "max_power_w", "checks", "verified", "source"}


def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _ident_problem(ident: object, civ: object, cat_id: object) -> str | None:
    if ident not in IDENTS:
        return f"ident parmi {IDENTS}"
    if ident == "civ":
        if not _is_int(civ) or not 0 < civ <= 0xFF or civ in CIV_RESERVED or cat_id:
            return "ident = civ : civ_address de 0x01 à 0xFF (ni 0x00 ni 0xE0), sans cat_id"
    elif not isinstance(cat_id, str) or not CAT_ID_RE.fullmatch(cat_id) or civ:
        return "ident = ascii : cat_id sous la forme « ID0761; », sans civ_address"
    return None


def _usb(items: object, where: str) -> tuple[UsbMatch, ...]:
    if not isinstance(items, list) or not 1 <= len(items) <= 4:
        raise ExpressError(f"{where} : usb = liste de 1 à 4 tables")
    out = []
    for item in items:
        if not isinstance(item, dict) or set(item) - {"vid", "pid", "interface", "product"}:
            raise ExpressError(f"{where} : usb, table {{vid, pid, interface, product}} attendue")
        vid, pid = item.get("vid"), item.get("pid")
        iface, product = item.get("interface", ""), item.get("product", "")
        if not (isinstance(vid, str) and HEX4_RE.fullmatch(vid) and isinstance(pid, str) and HEX4_RE.fullmatch(pid)):
            raise ExpressError(f"{where} : usb, vid et pid en 4 chiffres hexadécimaux majuscules")
        if not isinstance(iface, str) or (iface and not HEX2_RE.fullmatch(iface)):
            raise ExpressError(f"{where} : usb, interface en 2 chiffres hexadécimaux ou vide")
        if not isinstance(product, str) or (product and not PRODUCT_RE.fullmatch(product)):
            raise ExpressError(f"{where} : usb, nom de produit refusé {product!r}")
        out.append(UsbMatch(vid, pid, iface, product))
    return tuple(out)


def parse_section(data: object, where: str = "[express]") -> Express:
    """Section [express] d'une fiche technique, validée strictement."""
    if not isinstance(data, dict):
        raise ExpressError(f"{where} : table attendue")
    unknown = set(data) - _SECTION_KEYS
    if unknown:
        raise ExpressError(f"{where} : réglage inconnu {sorted(unknown)}")
    for key in ("qualified", "verified"):
        if not isinstance(data.get(key, False), bool):
            raise ExpressError(f"{where} : {key} = true ou false")
    station_min = data.get("station_min")
    if not isinstance(station_min, str) or not VERSION_RE.fullmatch(station_min):
        raise ExpressError(f"{where} : station_min = version « X.Y.Z »")
    problem = _ident_problem(data.get("ident"), data.get("civ_address", 0), data.get("cat_id", ""))
    if problem:
        raise ExpressError(f"{where} : {problem}")
    speeds = data.get("speeds")
    if not isinstance(speeds, list) or not speeds or any(s not in SPEEDS or not _is_int(s) for s in speeds):
        raise ExpressError(f"{where} : speeds parmi {SPEEDS} (au moins un)")
    if data.get("ptt", "cat") != "cat":
        raise ExpressError(f"{where} : ptt = « cat » seulement (installation express)")
    if data.get("audio", "usb_sibling") not in AUDIO_RULES:
        raise ExpressError(f"{where} : audio parmi {AUDIO_RULES}")
    modes = data.get("tx_modes", [])
    if not isinstance(modes, list) or any(not isinstance(m, str) or not MODE_RE.fullmatch(m) for m in modes):
        raise ExpressError(f"{where} : tx_modes = noms de modes Hamlib")
    power = data.get("max_power_w", 0)
    if not _is_int(power) or not 0 <= power <= 2000:
        raise ExpressError(f"{where} : max_power_w de 0 à 2000")
    checks = data.get("checks", [])
    if not isinstance(checks, list) or any(not isinstance(c, str) or not CHECK_RE.fullmatch(c) for c in checks):
        raise ExpressError(f"{where} : checks = clés de [remote_settings.menus]")
    source = data.get("source", "")
    if not isinstance(source, str) or len(source) > 400:
        raise ExpressError(f"{where} : source = texte court")
    express = Express(qualified=data.get("qualified", False), station_min=station_min,
                      usb=_usb(data.get("usb"), where), ident=data["ident"],
                      civ_address=data.get("civ_address", 0), cat_id=data.get("cat_id", ""),
                      speeds=tuple(speeds), ptt="cat", audio=data.get("audio", "usb_sibling"),
                      tx_modes=tuple(modes), max_power_w=power, checks=tuple(checks),
                      verified=data.get("verified", False), source=source)
    if express.qualified and not (express.verified and express.source):
        raise ExpressError(f"{where} : qualified = true exige verified = true et la source du relevé (source)")
    return express


def load_section(model: int, folder: Path = MODELS) -> Express | None:
    """[express] de la fiche technique du modèle ; None si la fiche ou la section manque."""
    path = folder / f"{int(model)}.toml"
    if not path.is_file():
        return None
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if "express" not in data:
        return None
    express = parse_section(data["express"], f"{path.name} [express]")
    menus = data.get("remote_settings", {}).get("menus", {})
    missing = [c for c in express.checks if c not in menus]
    if missing:
        raise ExpressError(f"{path.name} [express] : checks inconnus de [remote_settings.menus] {missing}")
    return express


def sections(folder: Path = MODELS) -> dict[int, Express]:
    """Toutes les sections [express] des fiches livrées, par numéro Hamlib."""
    out: dict[int, Express] = {}
    for path in sorted(folder.glob("*.toml")):
        express = load_section(int(path.stem), folder)
        if express is not None:
            out[int(path.stem)] = express
    return out


# ------------------------------------------------------------------ bandes par défaut

@dataclass(frozen=True)
class DefaultBand:
    name: str
    low_mhz: float
    high_mhz: float


def default_bands(path: Path = FOLDER / "bands.toml") -> tuple[DefaultBand, ...]:
    """Bandes par défaut de l'installation express (§ 5.4), triées, sans recouvrement ; ExpressError sinon."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != 1 or set(data) - {"format", "band"}:
        raise ExpressError(f"{path.name} : « format = 1 » et des [[band]] seulement")
    out: list[DefaultBand] = []
    for item in data.get("band", []):
        if not isinstance(item, dict) or set(item) != {"name", "low_mhz", "high_mhz"}:
            raise ExpressError(f"{path.name} : [[band]] = name, low_mhz, high_mhz")
        name, low, high = item["name"], item["low_mhz"], item["high_mhz"]
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9 ]{1,16}", name):
            raise ExpressError(f"{path.name} : nom de bande refusé {name!r}")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (low, high)) \
                or not 0 < low < high <= 300_000:
            raise ExpressError(f"{path.name} : {name}, limites en MHz croissantes")
        if out and low <= out[-1].high_mhz:
            raise ExpressError(f"{path.name} : {name} avant ou sur {out[-1].name} (ordre croissant, sans recouvrement)")
        out.append(DefaultBand(name, float(low), float(high)))
    if not out:
        raise ExpressError(f"{path.name} : aucune bande (une liste vide = réception seule, jamais en express)")
    return tuple(out)


# ------------------------------------------------------------------ liste publiée (postes.json)

@dataclass(frozen=True)
class ListedRig:
    model: int
    name: str
    category: str
    station_min: str
    express: Express | None = None     # postes qualifiés
    ident: str = ""                    # postes compatibles : identification générique, "" = pas de réponse connue
    civ_address: int = 0
    cat_id: str = ""
    a_confirmer: bool = False


@dataclass(frozen=True)
class RigList:
    seq: int
    date: str
    rigs: tuple[ListedRig, ...]

    def find(self, model: int) -> ListedRig | None:
        return next((r for r in self.rigs if r.model == model), None)


_TOP_KEYS = {"type", "format", "seq", "date", "rigs"}
_QUALIFIED_KEYS = {"model", "name", "category", "station_min", "usb", "ident", "civ_address", "cat_id", "speeds",
                   "ptt", "audio", "tx_modes", "max_power_w", "checks"}
_COMPATIBLE_KEYS = {"model", "name", "category", "station_min", "ident", "civ_address", "cat_id", "a_confirmer"}


def rig_to_dict(rig: ListedRig) -> dict:
    """Entrée JSON d'un poste (ordre et champs fixes : la liste fabriquée est stable d'une fabrication à l'autre)."""
    out: dict = {"model": rig.model, "name": rig.name, "category": rig.category, "station_min": rig.station_min}
    if rig.express is not None:
        e = rig.express
        out["usb"] = [{k: v for k, v in (("vid", u.vid), ("pid", u.pid), ("interface", u.interface),
                                          ("product", u.product)) if v} for u in e.usb]
        out["ident"] = e.ident
        if e.ident == "civ":
            out["civ_address"] = e.civ_address
        else:
            out["cat_id"] = e.cat_id
        out.update(speeds=list(e.speeds), ptt=e.ptt, audio=e.audio, tx_modes=list(e.tx_modes),
                   max_power_w=e.max_power_w, checks=list(e.checks))
        return out
    if rig.ident:
        out["ident"] = rig.ident
        if rig.ident == "civ":
            out["civ_address"] = rig.civ_address
        else:
            out["cat_id"] = rig.cat_id
    if rig.a_confirmer:
        out["a_confirmer"] = True
    return out


def dumps(seq: int, date: str, rigs: list[ListedRig]) -> str:
    """Texte exact de postes.json (UTF-8, fin de ligne LF) : c'est ce texte qui est signé."""
    data = {"type": LIST_TYPE, "format": LIST_FORMAT, "seq": seq, "date": date,
            "rigs": [rig_to_dict(r) for r in rigs]}
    return json.dumps(data, ensure_ascii=False, indent=1) + "\n"


def _listed(item: object, index: int) -> ListedRig:
    where = f"postes.json, poste n° {index + 1}"
    if not isinstance(item, dict):
        raise ExpressError(f"{where} : objet attendu")
    category = item.get("category")
    if category not in CATEGORIES:
        raise ExpressError(f"{where} : category parmi {CATEGORIES}")
    allowed = _QUALIFIED_KEYS if category == "qualifie" else _COMPATIBLE_KEYS
    unknown = set(item) - allowed
    if unknown:
        raise ExpressError(f"{where} : champ refusé {sorted(unknown)}")
    model, name, station_min = item.get("model"), item.get("name"), item.get("station_min")
    if not _is_int(model) or not 1 <= model <= 99_999:
        raise ExpressError(f"{where} : model = numéro Hamlib")
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise ExpressError(f"{where} : nom refusé")
    if not isinstance(station_min, str) or not VERSION_RE.fullmatch(station_min):
        raise ExpressError(f"{where} : station_min = version « X.Y.Z »")
    if category == "qualifie":
        section = {k: v for k, v in item.items() if k not in ("model", "name", "category")}
        try:
            express = parse_section({**section, "qualified": True, "verified": True, "source": "liste"}, where)
        except ExpressError as exc:
            raise ExpressError(str(exc)) from exc
        return ListedRig(model, name, category, station_min, express=express)
    ident = item.get("ident", "")
    civ, cat_id = item.get("civ_address", 0), item.get("cat_id", "")
    if ident or civ or cat_id:
        problem = _ident_problem(ident, civ, cat_id)
        if problem:
            raise ExpressError(f"{where} : {problem}")
    a_confirmer = item.get("a_confirmer", False)
    if not isinstance(a_confirmer, bool):
        raise ExpressError(f"{where} : a_confirmer = true ou false")
    return ListedRig(model, name, category, station_min, ident=ident, civ_address=civ, cat_id=cat_id,
                     a_confirmer=a_confirmer)


def parse_list(text: str | bytes) -> RigList:
    """Lecture STRICTE de postes.json : tout écart (type, format, champ inconnu, valeur hors schéma) = refus entier."""
    if isinstance(text, bytes):
        if len(text) > MAX_LIST_BYTES:
            raise ExpressError("postes.json trop grand")
        try:
            text = text.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ExpressError("postes.json n'est pas en UTF-8") from exc
    if len(text.encode("utf-8")) > MAX_LIST_BYTES:
        raise ExpressError("postes.json trop grand")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ExpressError(f"postes.json illisible ({exc.msg})") from exc
    if not isinstance(data, dict) or set(data) != _TOP_KEYS:
        raise ExpressError(f"postes.json : champs de tête attendus {sorted(_TOP_KEYS)}")
    if data["type"] != LIST_TYPE or data["format"] != LIST_FORMAT:
        raise ExpressError("postes.json : type ou format inconnu")
    seq, date, rigs = data["seq"], data["date"], data["rigs"]
    if not _is_int(seq) or seq < 1:
        raise ExpressError("postes.json : seq = entier positif")
    if not isinstance(date, str) or not DATE_RE.fullmatch(date):
        raise ExpressError("postes.json : date « AAAA-MM-JJ »")
    if not isinstance(rigs, list) or len(rigs) > MAX_RIGS:
        raise ExpressError("postes.json : rigs = liste")
    listed = tuple(_listed(item, i) for i, item in enumerate(rigs))
    models = [r.model for r in listed]
    if len(models) != len(set(models)):
        raise ExpressError("postes.json : numéro Hamlib en double")
    return RigList(seq, date, listed)


def verify_list(data: bytes, sig_text: str, public_keys: tuple[str, ...] | None = None) -> RigList:
    """Liste TÉLÉCHARGÉE : lue puis vérifiée contre sa signature (clé des mises à jour ; « file = postes.json »,
    « version = <seq> »). ExpressError au moindre écart : la station garde alors la liste qu'elle a."""
    from ..update import signing

    rig_list = parse_list(data)
    try:
        signing.verify_bytes(data, sig_text, expected_file=LIST_NAME, expected_version=str(rig_list.seq),
                             public_keys=public_keys)
    except signing.SignatureError as exc:
        raise ExpressError(f"postes.json : signature refusée ({exc})") from exc
    return rig_list


def choose(kept: RigList | None, candidate: RigList | None) -> RigList | None:
    """Liste à garder : la plus récente ; une liste de seq INFÉRIEUR à celle déjà gardée est refusée (rejeu)."""
    if candidate is None:
        return kept
    if kept is None or candidate.seq > kept.seq:
        return candidate
    return kept


def shipped_list(path: Path = LIST_FILE) -> RigList:
    """Copie de secours livrée avec la station (paquet signé : pas de signature à part)."""
    return parse_list(path.read_bytes())
