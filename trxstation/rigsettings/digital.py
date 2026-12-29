# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Profil « numérique » du poste : réglages de RÉCEPTION (et compresseur) mis à leur valeur numérique quand un
opérateur entre dans un mode numérique (FT8, SSTV), remis à la sortie (docs/numerique-etalonnage-cahier-des-charges.md
§ 4 et § 7, lot N1). DONNÉES par modèle dans la section `[digital_profile]` des fiches
`trxstation/rigspec/models/<n° Hamlib>.toml` ; aucune marque ni aucun modèle ici.

Forme d'une entrée (une table par RÔLE, liste fermée `ROLES`) :

    [digital_profile.rx_nr]
    func = "NR"                 # fonction Hamlib (U / u), dans la liste fermée des écritures de la passerelle
    digital = false             # valeur en mode numérique
    verified_read = true        # lecture prouvée sur un vrai poste
    verified_write = true       # écriture prouvée (écrite, relue, remise) : seule condition pour que la station écrive
    validated = "2026-12-28"    # date de la qualification
    data_inactive = true        # facultatif : le poste ignore lui-même ce réglage dans ses modes données (PKT…) :
                                # ni contrôlé avant une émission numérique, ni basculé à l'entrée

Rôle ÉMISSION relevé (signature de l'étalonnage, lot N2) : un NIVEAU de menu lu par le dialecte de `[remote_settings]`,
jamais écrit d'office (QN1) :

    [digital_profile.mod_level]
    menu = "00 81"              # numéro du menu (dialecte et adresse : [remote_settings])
    size = 2                    # octets BCD de la valeur
    full_scale = 255            # valeur brute à 100 %
    label = "USB MOD Level"     # texte de l'afficheur, non traduit
    path = "MENU > SET > …"     # où le régler au poste (avis de l'étalonnage)
    advised_pct = 50            # valeur conseillée quand l'opérateur ne sait pas le régler (QN1)
    verified_read = true
    validated = "2026-12-28"
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from functools import lru_cache

from . import MODELS

# Rôles du lot N1 : fonctions Hamlib marche / arrêt (cahier § 4) ; un nouveau rôle s'ajoute ici
ROLES = ("rx_nr", "rx_nb", "rx_anf", "speech_comp")
# Fonctions qu'un profil peut nommer : sous-ensemble de WRITABLE_FUNCS de gateway/cat/client.py (test)
FUNCS = ("NR", "NB", "ANF", "COMP")
_KEYS = {"func", "digital", "verified_read", "verified_write", "validated", "data_inactive"}
DATA_MODE_PREFIX = "PKT"          # modes « données » de Hamlib : PKTUSB, PKTLSB, PKTFM, PKTAM
# Rôles NIVEAU (lot N2) : lus par un menu, jamais écrits ici
LEVEL_ROLES = ("mod_level",)
_LEVEL_KEYS = {"menu", "size", "full_scale", "label", "path", "advised_pct", "verified_read", "verified_write", "validated"}


class DigitalProfileError(ValueError):
    """Section [digital_profile] invalide (fichier livré avec le code : défaut à corriger)."""


@dataclass(frozen=True)
class DigitalSetting:
    role: str
    func: str
    digital: bool
    verified_read: bool = False
    verified_write: bool = False
    validated: str = ""
    # Le poste ignore lui-même ce réglage dans ses modes données (PKT…) : ni contrôlé avant une émission numérique, ni
    # basculé à l'entrée (donnée de la fiche du poste ; premier cas : un compresseur inactif en PKTUSB / PKTFM)
    data_inactive: bool = False

    @property
    def writable(self) -> bool:
        return self.verified_read and self.verified_write

    def inactive_in(self, mode: str | None) -> bool:
        return self.data_inactive and isinstance(mode, str) and mode.upper().startswith(DATA_MODE_PREFIX)


def parse(data: object, where: str = "fiche") -> tuple[DigitalSetting, ...]:
    """Section [digital_profile] déjà lue (dict) ; {} ou None = aucun réglage connu."""
    if not data:
        return ()
    if not isinstance(data, dict):
        raise DigitalProfileError(f"{where} [digital_profile] : table attendue")
    out = []
    for role, entry in data.items():
        at = f"{where} [digital_profile.{role}]"
        if role in LEVEL_ROLES:
            parse_level(role, entry, at)              # vérifié ici aussi : une fiche fausse est refusée en entier
            continue
        if role not in ROLES:
            raise DigitalProfileError(f"{at} : rôle parmi {ROLES}")
        if not isinstance(entry, dict) or set(entry) - _KEYS:
            raise DigitalProfileError(f"{at} : seulement {sorted(_KEYS)}")
        func = entry.get("func")
        if func not in FUNCS:
            raise DigitalProfileError(f"{at}.func parmi {FUNCS}")
        digital = entry.get("digital")
        if not isinstance(digital, bool):
            raise DigitalProfileError(f"{at}.digital : true ou false")
        read, write = entry.get("verified_read", False), entry.get("verified_write", False)
        if not isinstance(read, bool) or not isinstance(write, bool) or (write and not read):
            raise DigitalProfileError(f"{at} : verified_read / verified_write booléens, l'écriture après la lecture")
        validated = entry.get("validated", "")
        if not isinstance(validated, str) or (write and not validated):
            raise DigitalProfileError(f"{at}.validated : date de la qualification (exigée avec verified_write)")
        inactive = entry.get("data_inactive", False)
        if not isinstance(inactive, bool):
            raise DigitalProfileError(f"{at}.data_inactive : true ou false")
        out.append(DigitalSetting(role, func, digital, read, write, validated, inactive))
    if len({s.func for s in out}) != len(out):
        raise DigitalProfileError(f"{where} [digital_profile] : deux rôles sur la même fonction")
    return tuple(out)


@dataclass(frozen=True)
class MenuLevel:
    """Niveau d'un menu du poste (USB MOD Level…) : lu, montré, gardé dans la signature de l'étalonnage."""
    role: str
    menu: str
    size: int
    full_scale: int
    label: str
    path: str = ""
    advised_pct: int = 50
    verified_read: bool = False
    validated: str = ""
    verified_write: bool = False         # écriture prouvée à l'afficheur (aucune écriture d'elle-même : § 6.7 du cahier)

    def percent(self, raw: int | None) -> int | None:
        if raw is None or not 0 <= raw <= self.full_scale:
            return None
        return round(raw * 100 / self.full_scale)

    @property
    def advised_raw(self) -> int:
        """Valeur brute de `advised_pct` (50 % de 255 = 128, relevé à l'afficheur le 2026-12-29)."""
        return (self.full_scale * self.advised_pct + 50) // 100


def parse_level(role: str, entry: object, at: str) -> MenuLevel:
    if not isinstance(entry, dict) or set(entry) - _LEVEL_KEYS:
        raise DigitalProfileError(f"{at} : seulement {sorted(_LEVEL_KEYS)}")
    menu = entry.get("menu")
    if not isinstance(menu, str) or not menu.strip():
        raise DigitalProfileError(f"{at}.menu : numéro du menu (« 00 81 »)")
    size, full = entry.get("size", 1), entry.get("full_scale")
    if size not in (1, 2) or isinstance(size, bool):
        raise DigitalProfileError(f"{at}.size : 1 ou 2 octets")
    if isinstance(full, bool) or not isinstance(full, int) or not 1 <= full <= (99 if size == 1 else 9999):
        raise DigitalProfileError(f"{at}.full_scale : valeur brute à 100 %")
    label, path = entry.get("label"), entry.get("path", "")
    if not isinstance(label, str) or not label or not isinstance(path, str):
        raise DigitalProfileError(f"{at}.label : texte de l'afficheur ; path : texte")
    advised = entry.get("advised_pct", 50)
    if isinstance(advised, bool) or not isinstance(advised, int) or not 1 <= advised <= 100:
        raise DigitalProfileError(f"{at}.advised_pct : 1 à 100")
    read, validated = entry.get("verified_read", False), entry.get("validated", "")
    if not isinstance(read, bool) or not isinstance(validated, str) or (read and not validated):
        raise DigitalProfileError(f"{at} : verified_read booléen, validated = date de la lecture prouvée")
    write = entry.get("verified_write", False)
    if not isinstance(write, bool) or (write and not read):
        raise DigitalProfileError(f"{at}.verified_write : booléen, l'écriture après la lecture")
    return MenuLevel(role, menu.strip(), size, full, label, path, advised, read, validated, write)


@lru_cache(maxsize=None)
def load_level(model: int | None, role: str = "mod_level") -> MenuLevel | None:
    """Niveau `role` du profil numérique du modèle ; None sans fiche, sans section ou sans ce rôle."""
    if isinstance(model, bool) or not isinstance(model, int):
        return None
    path = MODELS / f"{model}.toml"
    if not path.is_file():
        return None
    data = tomllib.loads(path.read_text(encoding="utf-8")).get("digital_profile") or {}
    entry = data.get(role) if isinstance(data, dict) else None
    return parse_level(role, entry, f"{path.name} [digital_profile.{role}]") if entry is not None else None


@lru_cache(maxsize=None)
def load(model: int | None) -> tuple[DigitalSetting, ...]:
    """Profil numérique du modèle Hamlib `model` ; vide pour un modèle inconnu, sans fiche ou sans section."""
    if isinstance(model, bool) or not isinstance(model, int):
        return ()
    path = MODELS / f"{model}.toml"
    if not path.is_file():
        return ()
    return parse(tomllib.loads(path.read_text(encoding="utf-8")).get("digital_profile"), path.name)


def all_models() -> dict[int, tuple[DigitalSetting, ...]]:
    out = {}
    for path in sorted(MODELS.glob("*.toml")):
        if path.stem.isdigit() and (found := load(int(path.stem))):
            out[int(path.stem)] = found
    return out


def level_read_command(model: int | None, role: str = "mod_level") -> str | None:
    """Commande rigctld de lecture du niveau `role` (dialecte civ_menu de `[remote_settings]`) ; None si le niveau
    n'est pas connu, pas prouvé en lecture (`verified_read`) ou si le dialecte ne sait pas le lire. Une lecture non
    prouvée n'est JAMAIS envoyée : un nombre d'octets faux bloque rigctld (piège du 2026-12-28)."""
    from . import load as load_remote
    from .dialects import civ_menu
    level = load_level(model, role)
    known = load_remote(model)
    if level is None or not level.verified_read or known.dialect != "civ_menu":
        return None
    menu = civ_menu.parse_menu(level.menu)
    if menu is None:
        return None
    return civ_menu.raw_read_command(known.address, menu, level.size)


def level_write_command(model: int | None, role: str = "mod_level") -> str | None:
    """Commande rigctld d'écriture du niveau `role` à sa valeur CONSEILLÉE (`advised_pct`, 50 %), la seule écrite
    (cahier numérique § 5.3, point 7, sur un bouton exprès de l'opérateur) ; None si l'écriture n'est pas prouvée à
    l'afficheur (`verified_write`) : le poste n'a alors que la marche à suivre au poste."""
    from . import load as load_remote
    from .dialects import civ_menu
    level = load_level(model, role)
    known = load_remote(model)
    if level is None or not (level.verified_read and level.verified_write) or known.dialect != "civ_menu":
        return None
    menu = civ_menu.parse_menu(level.menu)
    if menu is None:
        return None
    return civ_menu.raw_write_command(known.address, menu, level.advised_raw, level.size)


def parse_level_ack(model: int | None, text: str) -> bool | None:
    """Réponse à `level_write_command` : True acquittée, False refusée, None illisible."""
    from . import load as load_remote
    from .dialects import civ_menu
    known = load_remote(model)
    return civ_menu.parse_ack(known.address, text) if known.dialect == "civ_menu" else None


def parse_level_reply(model: int | None, text: str, role: str = "mod_level") -> int | None:
    """Valeur BRUTE lue (0 à full_scale) dans la réponse de rigctld ; None si illisible ou hors échelle."""
    from . import load as load_remote
    from .dialects import civ_menu
    level = load_level(model, role)
    known = load_remote(model)
    if level is None or known.dialect != "civ_menu":
        return None
    menu = civ_menu.parse_menu(level.menu)
    if menu is None:
        return None
    raw = civ_menu.parse_raw_reply(known.address, menu, text, level.size)
    return raw if raw is not None and 0 <= raw <= level.full_scale else None
