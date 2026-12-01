# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""TOT du poste (minuterie d'émission interne) : LECTURE SEULE, à la connexion d'un opérateur (ex-`rigtot.py`, lot 1
neutre de docs/bascule-distant-cahier-des-charges.md).

Cahier `docs/tot-poste-cahier-des-charges.md`. Hamlib n'a aucun paramètre pour ce réglage (2026-11-20) : la station
le lit par une commande brute passée à rigctld (« W », port A), fabriquée par le dialecte de la fiche du poste
(rôle `rig_tot` de `[remote_settings]`). Liste fermée : une trame par modèle, jamais fournie par un client ; aucune
écriture.

Règle « à coup sûr » (§ 4 du cahier) : le poste vient de répondre à une autre lecture, la réponse a exactement la forme
attendue et une valeur connue, deux lectures successives sont identiques. Sinon : « unknown », JAMAIS « off » (pour
certains postes, Hamlib répond 0 quand le poste est muet : piège de l'étape 287).
"""
from __future__ import annotations

import datetime as _dt
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import RemoteSettings, Setting, all_models, load

log = logging.getLogger(__name__)


def tot_setting(model: int) -> tuple[RemoteSettings, Setting] | None:
    """Réglage TOT du modèle (rôle rig_tot) ; None si aucun."""
    known = load(model)
    setting = known.by_role("rig_tot")
    return (known, setting) if setting is not None else None


def known_for(model: int, ptt_type: str) -> bool:
    """La station sait lire le TOT de ce poste pour cette méthode PTT (rappel de la configuration)."""
    found = tot_setting(model)
    return found is not None and (not found[1].ptt_types or ptt_type in found[1].ptt_types)


def raw_command(model: int) -> str | None:
    """Commande rigctld de lecture du TOT de ce modèle ; None si aucun."""
    found = tot_setting(model)
    if found is None:
        return None
    known, setting = found
    return known.codec.raw_read_command(known.address, setting.menu)


def parse_reply(model: int, text: str) -> int | None:
    """Valeur lue (connue de la fiche) dans la réponse de rigctld ; None sinon."""
    found = tot_setting(model)
    if found is None:
        return None
    known, setting = found
    value = known.codec.parse_raw_reply(known.address, setting.menu, text)
    return value if value in setting.values else None


def allowed_raw_commands() -> set[str]:
    """Liste FERMÉE des commandes brutes « W » que la passerelle peut envoyer (gateway/cat/client.py)."""
    return {cmd for model in all_models() if (cmd := raw_command(model)) is not None}


@dataclass
class TotReading:
    state: str                        # "on", "off" ou "unknown"
    minutes: int | None = None        # durée réglée quand state == "on"
    reason: str = ""                  # pourquoi « unknown » : model, ptt, silent, unreadable, unstable, busy
    at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return asdict(self)


async def read_tot(client, model: int, ptt_type: str) -> TotReading:
    """Lecture « à coup sûr » par le client rigctld de la station (`RigctldClient`). Jamais d'exception."""
    found = tot_setting(model)
    if found is None:
        return TotReading("unknown", reason="model")
    setting = found[1]
    if setting.ptt_types and ptt_type not in setting.ptt_types:
        return TotReading("unknown", reason="ptt")
    try:
        await client.get_frequency()                   # le poste répond-il en ce moment ?
    except Exception:                                  # noqa: BLE001 : poste muet, liaison perdue
        return TotReading("unknown", reason="silent")
    command = raw_command(model)
    codes = []
    for _ in range(2):
        try:
            text = await client.send_raw(command)
        except Exception:                              # noqa: BLE001 : refus (RPRT), délai, liaison
            return TotReading("unknown", reason="unreadable")
        code = parse_reply(model, text)
        if code is None:
            return TotReading("unknown", reason="unreadable")
        codes.append(code)
    if codes[0] != codes[1]:
        return TotReading("unknown", reason="unstable")
    minutes = setting.minutes[codes[0]]
    return TotReading("off") if minutes == 0 else TotReading("on", minutes=minutes)


class RigTotStore:
    """Dernière lecture (trx-monitor) et jour du dernier avis par compte (une fois par jour, décision du 2026-11-20).
    Fichier `state_dir/rig_tot.json` ; une écriture ratée ne gêne jamais la connexion."""

    def __init__(self, path: str | Path, today=None):
        self.path = Path(path)
        self._today = today or (lambda: _dt.date.today().isoformat())
        self.last: TotReading | None = None
        self._shown: dict[str, str] = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            shown = data.get("shown") if isinstance(data, dict) else None
            if isinstance(shown, dict):
                self._shown = {str(k): str(v) for k, v in shown.items() if isinstance(v, str)}
        except (OSError, ValueError):
            pass

    def snapshot(self) -> dict:
        return self.last.to_dict() if self.last is not None else {}

    def record(self, reading: TotReading) -> None:
        self.last = reading

    def due(self, account: str) -> bool:
        """L'avis « TOT sur OFF » n'a pas encore été donné aujourd'hui à ce compte."""
        return self._shown.get(account) != self._today()

    def shown(self, account: str) -> None:
        self._shown[account] = self._today()
        self._shown = {k: v for k, v in self._shown.items() if v == self._today()}   # les jours passés ne servent plus
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"shown": self._shown}, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass
