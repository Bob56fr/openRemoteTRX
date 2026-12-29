# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Réglages de menu du poste utiles au pilotage à distance (docs/bascule-distant-cahier-des-charges.md).

DONNÉES par modèle dans la section `[remote_settings]` des fiches `trxstation/rigspec/models/<n° Hamlib>.toml` ; la
logique ne connaît que des RÔLES et des CLASSES de valeurs, jamais une marque, un modèle ni un octet de trame (ceux-ci
sont dans `dialects/`). Lot 1 (étape 438) : réorganisation NEUTRE de `spectrum/menus.py` et `rigtot.py`, lecture seule,
mêmes avis qu'avant.

Forme d'une entrée :

    [remote_settings]
    dialect = "civ_menu"
    address = <adresse d'usine>         # adresse du poste sur son bus (dialecte civ_menu)

    [remote_settings.menus.data_mod]
    role = "modulation_source"
    menu = "00 85"
    label = "DATA MOD"                   # texte de l'afficheur du poste, non traduit
    values = { 0 = ["MIC", "local_mic"], 1 = ["USB", "remote_ok"] }
    remote = 1                           # valeur pour le distant
    verified_read = true                 # lecture confirmée à l'afficheur
    verified_write = false               # écriture prouvée par la qualification (aucune écriture au lot 1)
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .dialects import DIALECTS

MODELS = Path(__file__).resolve().parent.parent / "rigspec" / "models"
# Rôles (liste fermée, § 4.2 du cahier) : un nouveau rôle s'ajoute ici
ROLES = ("modulation_source", "tuner_auto", "tuner_ptt_start", "rig_tot", "auto_power_off", "ptt_line_on_port")
# Classes des valeurs : les décisions de la station portent sur elles, jamais sur un nombre
CLASSES = ("remote_ok", "local_mic", "keys_port", "off", "other")
ID_RE = re.compile(r"[a-z][a-z0-9_]{0,31}")        # identifiant d'un réglage (envoyé par les clients)
MODE_RE = re.compile(r"[A-Z][A-Z0-9-]{0,15}")      # nom de mode Hamlib (USB, PKTUSB…)


class RigSettingsError(ValueError):
    """Section [remote_settings] invalide (fichier livré avec le code : défaut à corriger)."""


@dataclass(frozen=True)
class Setting:
    id: str
    role: str
    menu: bytes
    label: str
    values: dict[int, tuple[str, str]]           # valeur -> (libellé de l'afficheur, classe)
    remote: int | None = None                    # valeur pour le distant ; None = lecture seule
    verified_read: bool = False
    verified_write: bool = False
    ptt_types: tuple[str, ...] = ()              # méthodes PTT pour lesquelles le réglage a un effet ; () = toutes
    minutes: dict[int, int] = field(default_factory=dict)   # rôle rig_tot : valeur -> minutes (0 = arrêt)
    validated: str = ""                          # date de la qualification sur le poste ; vide = d'après le manuel
    modes: tuple[str, ...] = ()                  # modes Hamlib où le réglage agit ; () = tous
    digits: int = 0                              # nombre de chiffres de la valeur (dialectes ASCII) ; 0 = sans objet

    def applies_to(self, mode: str | None) -> bool:
        """Le réglage agit dans ce mode (mode inconnu : oui, en cas de doute)."""
        return not self.modes or mode is None or mode in self.modes

    def name_of(self, value: int | None) -> str:
        return self.values[value][0] if value in self.values else f"valeur {value}"

    def class_of(self, value: int | None) -> str | None:
        return self.values[value][1] if value in self.values else None


@dataclass(frozen=True)
class RemoteSettings:
    dialect: str
    address: int
    settings: tuple[Setting, ...]

    def by_role(self, role: str, mode: str | None = None) -> Setting | None:
        """Premier réglage de ce rôle (qui agit dans `mode` si donné)."""
        return next((s for s in self.settings if s.role == role and (mode is None or s.applies_to(mode))), None)

    def all_of(self, role: str) -> tuple[Setting, ...]:
        return tuple(s for s in self.settings if s.role == role)

    def by_id(self, ident: str) -> Setting | None:
        return next((s for s in self.settings if s.id == ident), None)

    @property
    def codec(self):
        return DIALECTS[self.dialect]


_EMPTY = RemoteSettings("", 0, ())
_SETTING_KEYS = {"role", "menu", "label", "values", "remote", "verified_read", "verified_write", "ptt_types",
                 "minutes", "validated", "modes", "digits"}


def _int_keys(table: object, where: str) -> dict[int, object]:
    if not isinstance(table, dict) or not table:
        raise RigSettingsError(f"{where} : table non vide attendue")
    out = {}
    for key, value in table.items():
        if not str(key).isdigit() or not 0 <= int(key) <= 255:
            raise RigSettingsError(f"{where} : clé « {key} » : valeur de 0 à 255 attendue")
        out[int(key)] = value
    return out


def _setting(ident: str, data: object, dialect, where: str) -> Setting:
    if not isinstance(data, dict):
        raise RigSettingsError(f"{where} : table attendue")
    unknown = set(data) - _SETTING_KEYS
    if unknown:
        raise RigSettingsError(f"{where} : réglage inconnu {sorted(unknown)}")
    if not ID_RE.fullmatch(ident):
        raise RigSettingsError(f"{where} : identifiant en minuscules, chiffres et _")
    role = data.get("role")
    if role not in ROLES:
        raise RigSettingsError(f"{where}.role parmi {ROLES}")
    menu = dialect.parse_menu(data.get("menu"))
    if menu is None:
        raise RigSettingsError(f"{where}.menu illisible pour le dialecte {dialect.NAME}")
    label = data.get("label")
    if not isinstance(label, str) or not label:
        raise RigSettingsError(f"{where}.label attendu")
    values = {}
    for value, pair in _int_keys(data.get("values"), f"{where}.values").items():
        if (not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[0], str) or not pair[0]
                or pair[1] not in CLASSES):
            raise RigSettingsError(f"{where}.values.{value} : [libellé, classe parmi {CLASSES}] attendu")
        values[value] = (pair[0], pair[1])
    remote = data.get("remote")
    if remote is not None and (isinstance(remote, bool) or remote not in values or values[remote][1] != "remote_ok"):
        raise RigSettingsError(f"{where}.remote : une valeur de classe remote_ok")
    flags = {k: data.get(k, False) for k in ("verified_read", "verified_write")}
    if not all(isinstance(v, bool) for v in flags.values()):
        raise RigSettingsError(f"{where} : verified_read / verified_write booléens")
    if flags["verified_write"] and (remote is None or not flags["verified_read"] or role == "ptt_line_on_port"
                                   or not dialect.CAN_WRITE):
        raise RigSettingsError(f"{where} : verified_write seulement avec remote et verified_read, pour un dialecte qui "
                               f"sait écrire, jamais {role}")
    if role == "ptt_line_on_port" and remote is not None:
        raise RigSettingsError(f"{where} : ptt_line_on_port est en lecture seule (pas de remote)")
    ptt = data.get("ptt_types", [])
    if not isinstance(ptt, list) or not all(isinstance(p, str) and p for p in ptt):
        raise RigSettingsError(f"{where}.ptt_types : liste de méthodes PTT")
    minutes: dict[int, int] = {}
    if role == "rig_tot":
        raw = _int_keys(data.get("minutes"), f"{where}.minutes")
        if set(raw) != set(values) or not all(isinstance(m, int) and not isinstance(m, bool) and 0 <= m <= 600
                                              for m in raw.values()):
            raise RigSettingsError(f"{where}.minutes : mêmes clés que values, minutes de 0 à 600")
        minutes = dict(raw)
        if any((minutes[v] == 0) != (values[v][1] == "off") for v in values):
            raise RigSettingsError(f"{where} : classe « off » exactement pour 0 minute")
    elif "minutes" in data:
        raise RigSettingsError(f"{where}.minutes seulement pour le rôle rig_tot")
    validated = data.get("validated", "")
    if not isinstance(validated, str):
        raise RigSettingsError(f"{where}.validated : date en texte")
    modes = data.get("modes", [])
    if not isinstance(modes, list) or not all(isinstance(m, str) and MODE_RE.fullmatch(m) for m in modes):
        raise RigSettingsError(f"{where}.modes : liste de modes Hamlib")
    digits = data.get("digits", 0)
    if isinstance(digits, bool) or not isinstance(digits, int) or not dialect.digits_ok(digits, max(values)):
        raise RigSettingsError(f"{where}.digits : nombre de chiffres de la valeur, selon le dialecte {dialect.NAME}")
    return Setting(ident, role, menu, label, values, remote, flags["verified_read"], flags["verified_write"],
                   tuple(ptt), minutes, validated, tuple(modes), digits)


def parse(data: object, where: str = "fiche") -> RemoteSettings:
    """Section [remote_settings] déjà lue (dict) ; {} ou None = aucun réglage connu."""
    if not data:
        return _EMPTY
    if not isinstance(data, dict) or set(data) - {"dialect", "address", "menus"}:
        raise RigSettingsError(f"{where} [remote_settings] : dialect, address et menus seulement")
    dialect = DIALECTS.get(data.get("dialect"))
    if dialect is None:
        raise RigSettingsError(f"{where} [remote_settings] : dialect parmi {sorted(DIALECTS)}")
    address = data.get("address", 0)
    if isinstance(address, bool) or not isinstance(address, int) or not 0 <= address <= 255:
        raise RigSettingsError(f"{where} [remote_settings] : address de 0 à 255")
    menus = data.get("menus")
    if not isinstance(menus, dict) or not menus:
        raise RigSettingsError(f"{where} [remote_settings.menus] : au moins un réglage")
    settings = tuple(_setting(ident, entry, dialect, f"{where} [remote_settings.menus.{ident}]")
                     for ident, entry in menus.items())
    for role in {s.role for s in settings}:
        same = [s for s in settings if s.role == role]
        modes = [m for s in same for m in s.modes]
        if len(same) > 1 and (any(not s.modes for s in same) or len(set(modes)) != len(modes)):
            raise RigSettingsError(f"{where} [remote_settings] : plusieurs réglages « {role} » seulement pour des modes "
                                   "distincts")
    if len({s.menu for s in settings}) != len(settings):
        raise RigSettingsError(f"{where} [remote_settings] : deux réglages sur le même menu")
    return RemoteSettings(dialect.NAME, address, settings)


@lru_cache(maxsize=None)
def load(model: int | None) -> RemoteSettings:
    """Réglages connus du modèle Hamlib `model` ; aucun pour un modèle inconnu (None compris), sans fiche ou sans
    section."""
    if isinstance(model, bool) or not isinstance(model, int):
        return _EMPTY
    path = MODELS / f"{model}.toml"
    if not path.is_file():
        return _EMPTY
    return parse(tomllib.loads(path.read_text(encoding="utf-8")).get("remote_settings"), path.name)


def all_models() -> dict[int, RemoteSettings]:
    """Tous les modèles livrés qui ont des réglages (listes fermées, tests)."""
    out = {}
    for path in sorted(MODELS.glob("*.toml")):
        if path.stem.isdigit() and (found := load(int(path.stem))).settings:
            out[int(path.stem)] = found
    return out


def second_port_settings(model: int) -> tuple[Setting, ...]:
    """Réglages lus par le second port CI-V (fil du spectre) : tous sauf le TOT, lu par le port A (`tot.py`).
    Seulement pour le dialecte civ_menu (le second port est CI-V)."""
    found = load(model)
    if found.dialect != "civ_menu":
        return ()
    return tuple(s for s in found.settings if s.role != "rig_tot")


def second_port_reads() -> set[bytes]:
    """Toutes les demandes de lecture du second port (liste fermée de spectrum/civ.py)."""
    return {s.menu for model in all_models() for s in second_port_settings(model)}


def allowed_commands() -> set[str]:
    """Liste FERMÉE des commandes brutes que la passerelle peut envoyer à rigctld pour les réglages de menu
    (gateway/cat/client.py, `send_raw`) : la lecture de chaque réglage de chaque fiche livrée et, pour un réglage dont
    l'écriture est prouvée (`verified_write`), l'écriture de chacune de SES valeurs. Rien d'autre."""
    out: set[str] = set()
    for known in all_models().values():
        codec = known.codec
        for s in known.settings:
            out.add(codec.read_command(known.address, s))
            if s.verified_write and codec.CAN_WRITE:
                out.update(codec.write_command(known.address, s, value) for value in s.values)
    from . import digital                           # niveaux du profil numérique (lot N2) : lecture prouvée et, si
    for model in all_models():                      # l'écriture est prouvée, la SEULE valeur conseillée (50 %)
        for command in (digital.level_read_command(model), digital.level_write_command(model)):
            if command is not None:
                out.add(command)
    return out


def qualification_commands() -> set[str]:
    """Liste FERMÉE des commandes de l'essai des menus de la QUALIFICATION (`trx-qualif --menus`, jamais la
    passerelle) : lecture de chaque réglage livré et, pour un réglage qui a une valeur pour le distant (jamais
    `ptt_line_on_port`) dans un dialecte qui sait écrire, l'écriture de chacune de SES valeurs. L'opérateur confirme
    chaque lecture à l'afficheur avant toute écriture de ce menu."""
    out: set[str] = set()
    for known in all_models().values():
        codec = known.codec
        for s in known.settings:
            out.add(codec.read_command(known.address, s))
            if qualifiable_write(known, s):
                out.update(codec.write_command(known.address, s, value) for value in s.values)
    from . import digital                           # niveaux du profil numérique : les mêmes commandes que la passerelle
    for model in all_models():
        for command in (digital.level_read_command(model), digital.level_write_command(model)):
            if command is not None:
                out.add(command)
    return out


def qualifiable_write(known: RemoteSettings, s: Setting) -> bool:
    """L'essai de qualification peut-il essayer d'écrire ce réglage ?"""
    return s.remote is not None and s.role != "ptt_line_on_port" and known.codec.CAN_WRITE


def firmware(model: int) -> tuple[tuple[str, ...], str]:
    """Parties du micrologiciel du modèle (section [firmware] de la fiche) et où les lire sur le poste ; ((), "") si
    inconnues (une seule version est alors demandée)."""
    path = MODELS / f"{int(model)}.toml" if isinstance(model, int) and not isinstance(model, bool) else None
    if path is None or not path.is_file():
        return (), ""
    data = tomllib.loads(path.read_text(encoding="utf-8")).get("firmware") or {}
    parts = data.get("parts") if isinstance(data, dict) else None
    where = data.get("where", "") if isinstance(data, dict) else ""
    if not (isinstance(parts, list) and all(isinstance(p, str) and p for p in parts) and isinstance(where, str)):
        return (), ""
    return tuple(parts), where
