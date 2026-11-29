# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Variables lisibles des alertes du superviseur (étape 419, relecture des alertes ntfy).

Une alerte part avec les VARIABLES du catalogue d'erreurs, rendues dans la langue du téléphone (`Notifier.alert`,
`emit.render` : une valeur qui a une méthode `render(lang)` est traduite). Jamais un nom interne (`rigctld_down`,
`restart_gateway`), une exception Python ou le chemin complet d'un port (il contient le numéro de série du poste) :
le détail technique reste au journal.
"""
from __future__ import annotations

import os
import re

from ..errors import emit
from ..i18n.text import Text


class Titles(str):
    """Liste de problèmes du superviseur, dite par les TITRES de leurs codes du catalogue (« Service Hamlib (rigctld)
    injoignable ; Passerelle muette »), dans la langue demandée. Valeur (str) = le français."""

    names: tuple[str, ...]

    def __new__(cls, names) -> "Titles":
        names = tuple(dict.fromkeys(n for n in names if n))
        obj = super().__new__(cls, _join(names, "fr"))
        obj.names = names
        return obj

    def render(self, lang: str) -> str:
        return _join(self.names, lang)


def _join(names: tuple[str, ...], lang: str) -> str:
    titles = []
    for name in names:
        code = emit.by_machine(name)
        titles.append(emit.render(code, lang)[0] if code else name)
    return " ; ".join(dict.fromkeys(titles))


def short_cause(error: str) -> Text:
    """Erreur de liaison avec rigctld ramenée à quelques mots (le texte brut reste au journal)."""
    e = (error or "").lower()
    if "refused" in e or "10061" in e or "111" in e:
        return Text("station.sup.cause.refused")
    if "timeout" in e or "timed out" in e:
        return Text("station.sup.cause.timeout")
    if "rprt" in e:
        return Text("station.sup.cause.rprt")
    return Text("station.sup.cause.other")


def port_label(port: str):
    """Nom court du port du poste : « COM8 », « ttyUSB0 » ; un chemin /dev/serial/by-id/… (numéro de série du poste
    dedans) devient « port USB du poste »."""
    if not port or "by-id" in port or "by-path" in port:
        return Text("station.sup.rig_port")
    return os.path.basename(port.rstrip("/\\")) or Text("station.sup.rig_port")


def disks_text(disks: dict[str, float], threshold: int) -> str:
    """Disques au-dessus du seuil, un seul dossier par disque (même taux = même disque)."""
    seen: dict[int, str] = {}
    for path, pct in disks.items():
        if threshold and pct >= threshold:
            seen.setdefault(round(pct), path)
    return ", ".join(f"{path} {pct} %" for pct, path in seen.items())


_INTERNAL = re.compile(r"\b(rigctld_down|gateway_silent|usb_missing|rig_absent|restart_gateway|restart_rigctld|"
                       r"reset_usb|unkey_failed|tot_absolu|ptt_mismatch|safe_mode)\b|Error\(")


def looks_internal(text: str) -> bool:
    """Vrai si un texte destiné au téléphone contient un nom interne ou une exception Python (test)."""
    return bool(_INTERNAL.search(text or ""))
