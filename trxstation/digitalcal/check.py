# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Contrôle avant CHAQUE émission numérique et surveillance de l'ALC (lot N3 ;
docs/numerique-etalonnage-cahier-des-charges.md § 6). Calculs seulement, sans entrée ni sortie.

- `compare` : signature relue au moment de la prise comparée à celle de l'étalonnage. Un réglage DU POSTE différent
  (USB MOD Level, DATA MOD, compresseur) = l'opérateur peut le remettre (`digital_settings_changed`) ; un réglage de
  la STATION différent, ou un réglage apparu ou disparu de la fiche depuis l'étalonnage = étalonnage à refaire
  (`digital_recalibrate`).
- `AlcWatch` : ALC lue pendant chaque créneau ; ALC décollée de son zéro = alerte à celui qui émet ; deux créneaux de
  suite = la station baisse SON niveau de 1 dB (QN6), jamais de hausse automatique, jamais de coupure pour cela.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .ramp import ALC_RISE, STEPS_DBFS

RIG_ROLES = ("mod_level", "data_mod", "comp")       # réglages du poste : l'opérateur peut les remettre
STATION_ROLES = ("tx_gain_db",)                     # réglage de la station : étalonnage à refaire
TRIM_STEP_DB = 1.0
TRIM_SLOTS = 2                                      # créneaux de suite avec ALC avant la baisse (QN6)
LEVEL_FLOOR = STEPS_DBFS[0]                         # jamais en dessous du bas de la rampe
POWER_MARGIN = 0.03                                 # puissance au-dessus de l'étalonnage de plus de 3 % = alerte


def _shown(role: str, value) -> str:
    """Valeur telle que l'afficheur la montre (pas de traduction : libellés du poste et unités)."""
    if value is None:
        return "-"
    if role in ("mod_level", "data_mod") and not isinstance(value, dict):
        return str(value)                                   # signature abîmée : montrée telle quelle
    if role == "mod_level":
        return f"{value.get('pct')} %"
    if role == "data_mod":
        return str(value.get("name") or value.get("value"))
    if role == "comp":
        return "ON" if value else "OFF"
    if role == "tx_gain_db":
        return f"{float(value):+.1f} dB"
    return str(value)


def _label(role: str, *values) -> str:
    for v in values:
        if isinstance(v, dict) and isinstance(v.get("label"), str) and v["label"]:
            return v["label"]
    return {"comp": "COMP"}.get(role, role)


def _other_menu(role: str, a, b) -> bool:
    """Niveau lu à un AUTRE menu qu'à l'étalonnage (fiche du poste corrigée) : la référence ne vaut plus rien."""
    return role == "mod_level" and isinstance(a, dict) and isinstance(b, dict) and a.get("menu") != b.get("menu")


def stale(expected: dict, menu: str | None) -> bool:
    """Étalonnage dont le niveau du poste a été lu à un autre menu que celui de la fiche actuelle (sans lecture du
    poste : hello, menu 5.8). Fiche sans niveau = rien à dire ici (le contrôle le verra)."""
    level = expected.get("mod_level") if isinstance(expected, dict) else None
    return menu is not None and isinstance(level, dict) and level.get("menu") != menu


def _same(role: str, a, b) -> bool:
    if role == "mod_level":
        return a.get("raw") == b.get("raw") and a.get("menu") == b.get("menu")
    if role == "data_mod":
        return a.get("value") == b.get("value")
    if role == "tx_gain_db":
        return abs(float(a) - float(b)) < 0.05
    return a == b


def compare(expected: dict, current: dict) -> list[dict]:
    """Réglages qui diffèrent : [{role, label, value, expected, kind}] ; kind = rig (à remettre au poste) ou
    station (étalonnage à refaire) ; un réglage présent d'un seul côté est toujours « station »."""
    changed = []
    for role in RIG_ROLES + STATION_ROLES:
        has_e, has_c = role in expected, role in current
        if not has_e and not has_c:
            continue
        e, c = expected.get(role), current.get(role)
        if has_e and has_c:
            try:
                if _same(role, e, c):
                    continue
            except (AttributeError, TypeError, ValueError):
                pass                                            # signature abîmée : différente
        kind = "rig" if role in RIG_ROLES and has_e and has_c and not _other_menu(role, e, c) else "station"
        changed.append({"role": role, "label": _label(role, c, e), "value": _shown(role, c) if has_c else "-",
                        "expected": _shown(role, e) if has_e else "-", "kind": kind})
    return changed


def refusal_of(changed: list[dict]) -> str:
    """Code de refus d'une différence : réglage du poste à remettre, sinon étalonnage à refaire."""
    if any(c["kind"] == "station" for c in changed):
        return "digital_recalibrate"
    return "digital_settings_changed"


def describe(changed: list[dict]) -> str:
    """Détail français du refus (journal, console, clients français)."""
    return " ; ".join(f"{c['label']} vaut {c['value']} au lieu de {c['expected']}" for c in changed)


def level_of(entry: dict) -> float:
    """Niveau d'émission en service : niveau de l'étalonnage + baisses de la station (jamais au-dessus)."""
    trim = entry.get("trim_db", 0.0)
    if not isinstance(trim, (int, float)) or isinstance(trim, bool) or trim > 0:
        trim = 0.0
    return max(LEVEL_FLOOR, float(entry["level_dbfs"]) + float(trim))


def power_above(entry: dict, power: float | None) -> bool:
    """Puissance réglée au-dessus de celle de l'étalonnage : alerte seule (§ 6.2)."""
    if power is None:
        return False
    pct = entry.get("power_pct", 50)
    return power > float(pct) / 100 + POWER_MARGIN


@dataclass
class SlotVerdict:
    alc_max: float | None
    alert: bool                       # ALC décollée de son zéro pendant ce créneau
    trim: bool                        # la station baisse son niveau de 1 dB au créneau suivant


@dataclass
class AlcWatch:
    """ALC des créneaux d'émission numérique (§ 6.3). `sample` pendant l'émission, `end` à la fin du créneau."""

    threshold: float = ALC_RISE
    slots: int = TRIM_SLOTS
    run: int = 0                                      # créneaux de suite avec ALC
    _values: list = field(default_factory=list)

    def begin(self) -> None:
        self._values = []

    def sample(self, alc: float | None) -> None:
        if alc is not None:
            self._values.append(float(alc))

    def end(self) -> SlotVerdict:
        top = max(self._values) if self._values else None
        alert = top is not None and top >= self.threshold
        self.run = self.run + 1 if alert else 0           # ALC illisible ou propre : la série repart de zéro
        trim = alert and self.run >= self.slots
        if trim:
            self.run = 0
        self._values = []
        return SlotVerdict(top, alert, trim)
