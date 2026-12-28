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

Les rôles ÉMISSION contrôlés (signature de l'étalonnage : `mod_level`, `tx_eq`…) viendront avec les lots N2 et N3.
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
_KEYS = {"func", "digital", "verified_read", "verified_write", "validated"}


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

    @property
    def writable(self) -> bool:
        return self.verified_read and self.verified_write


def parse(data: object, where: str = "fiche") -> tuple[DigitalSetting, ...]:
    """Section [digital_profile] déjà lue (dict) ; {} ou None = aucun réglage connu."""
    if not data:
        return ()
    if not isinstance(data, dict):
        raise DigitalProfileError(f"{where} [digital_profile] : table attendue")
    out = []
    for role, entry in data.items():
        at = f"{where} [digital_profile.{role}]"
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
        out.append(DigitalSetting(role, func, digital, read, write, validated))
    if len({s.func for s in out}) != len(out):
        raise DigitalProfileError(f"{where} [digital_profile] : deux rôles sur la même fonction")
    return tuple(out)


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
