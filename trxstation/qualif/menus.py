# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Essai des réglages de menu du poste à la QUALIFICATION (`trx-qualif --menus` ; docs/bascule-distant-cahier-des-charges.md
§ 10 et § 11, lot 6). Pour chaque entrée `[remote_settings]` de la fiche du poste, par son dialecte, sans code par
marque :

  1. lecture (deux lectures identiques) ; l'opérateur confirme que la valeur est celle de l'AFFICHEUR du poste (preuve
     du numéro de menu : un mauvais numéro écrirait un AUTRE réglage) ; sinon ce menu n'est JAMAIS écrit ;
  2. réglage qui a une valeur pour le distant : écriture d'une autre valeur (celle du distant, ou une valeur sans
     risque si le poste y est déjà), relecture, confirmation à l'afficheur ;
  3. remise de la valeur d'origine, relecture, confirmation ;
  4. `ptt_line_on_port` : lecture seule.

AUCUNE émission : PTT relu en réception avant chaque écriture, sinon arrêt. rigctld propre à l'outil (station arrêtée).
Versions du micrologiciel recopiées par l'opérateur (parties de la fiche, `[firmware]`). Résultat : `resultat.json` et
`fiche-extrait.toml` (valeurs `verified_read` / `verified_write` par menu, à reporter dans la fiche du modèle).
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from .. import rigsettings
from ..answers import yes_no
from .texts import _t, typed_yes

SAFE_CLASSES = ("remote_ok", "other")      # valeur d'essai quand le poste est déjà sur la valeur pour le distant


@dataclass
class MenuResult:
    id: str
    label: str
    read: str = ""                     # libellé lu, vide si illisible
    verified_read: bool = False
    write_tried: bool = False
    written: str = ""
    verified_write: bool = False
    restored: bool | None = None       # None : rien écrit ; False : origine PAS remise (à remettre à la main)
    note: str = ""


@dataclass
class MenuTrialReport:
    model: int
    date: str
    firmware: dict[str, str] = field(default_factory=dict)
    results: list[MenuResult] = field(default_factory=list)
    stopped: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def trial_value(s: rigsettings.Setting, current: int) -> int | None:
    """Valeur à écrire pour prouver l'écriture : celle du distant, ou, si le poste y est déjà, une autre valeur SANS
    risque (classe remote_ok ou other : jamais le micro du poste, une ligne du port ni l'arrêt)."""
    if s.remote is not None and current != s.remote:
        return s.remote
    return next((v for v, (_, cls) in sorted(s.values.items()) if v != current and cls in SAFE_CLASSES), None)


class MenuTrial:
    def __init__(self, client, known: rigsettings.RemoteSettings, *, ask, out):
        self.client, self.known, self.ask, self.out = client, known, ask, out

    async def _ask(self, text: str) -> str:
        return (await asyncio.to_thread(self.ask, text)) or ""

    async def _yes(self, text: str) -> bool:
        return yes_no(await self._ask(text)) is True

    async def _read(self, s: rigsettings.Setting) -> int | None:
        codec, found = self.known.codec, []
        for _ in range(2):
            try:
                text = await self.client.send_raw_qualification(codec.read_command(self.known.address, s))
            except Exception:                              # noqa: BLE001 : refus, délai, liaison
                return None
            value = codec.parse_read(self.known.address, s, text)
            if value is None or value not in s.values:
                return None
            found.append(value)
        return found[0] if found[0] == found[1] else None

    async def _write(self, s: rigsettings.Setting, value: int) -> bool:
        codec = self.known.codec
        try:
            reply = await self.client.send_raw_qualification(codec.write_command(self.known.address, s, value))
        except Exception:                                  # noqa: BLE001
            return False
        if codec.parse_write(self.known.address, s, reply) is False:
            return False
        return await self._read(s) == value

    async def _receiving(self) -> bool:
        try:
            return await self.client.get_ptt() is False
        except Exception:                                  # noqa: BLE001 : PTT illisible = on n'écrit pas
            return False

    async def run(self, report: MenuTrialReport) -> None:
        if not await self._receiving():
            report.stopped = "ptt"
            self.out(_t("menus.not_rx"))
            return
        for s in self.known.settings:
            r = MenuResult(s.id, s.label)
            report.results.append(r)
            value = await self._read(s)
            if value is None:
                r.note = "unreadable"
                self.out(_t("menus.unreadable", label=s.label))
                continue
            r.read = s.name_of(value)
            r.verified_read = await self._yes(_t("menus.confirm_read", label=s.label, value=r.read))
            if not r.verified_read:
                r.note = "display_differs"
                self.out(_t("menus.read_refused", label=s.label))
                continue
            if not rigsettings.qualifiable_write(self.known, s):
                r.note = "read_only"
                continue
            target = trial_value(s, value)
            if target is None:
                r.note = "no_safe_value"
                self.out(_t("menus.no_safe_value", label=s.label))
                continue
            if not await self._yes(_t("menus.ask_write", label=s.label, value=s.name_of(target), back=r.read)):
                r.note = "write_skipped"
                continue
            if not await self._receiving():
                report.stopped = "ptt"
                self.out(_t("menus.not_rx"))
                return
            r.write_tried, r.written = True, s.name_of(target)
            wrote = await self._write(s, target)
            shown = await self._yes(_t("menus.confirm_write", label=s.label, value=r.written)) if wrote else False
            if not wrote:
                self.out(_t("menus.write_failed", label=s.label))
            restored = await self._read(s) == value or await self._write(s, value)
            r.restored = restored
            if not restored:
                self.out(_t("menus.restore_failed", label=s.label, value=r.read))
                r.note = "restore_failed"
                continue
            back_shown = await self._yes(_t("menus.confirm_restore", label=s.label, value=r.read))
            r.verified_write = wrote and shown and back_shown
            if not r.verified_write and not r.note:
                r.note = "write_not_confirmed"


def sheet_extract(known: rigsettings.RemoteSettings, report: MenuTrialReport) -> str:
    """Extrait à reporter dans `trxstation/rigspec/models/<n°>.toml` (relu par le développeur, jamais appliqué seul)."""
    lines = [f"# Essai des menus du {report.date} (trx-qualif --menus), modèle {report.model}",
             "# À reporter dans la section [remote_settings] de la fiche ; validated = date de cet essai."]
    if report.firmware:
        lines.append("# Micrologiciel : " + ", ".join(f"{k} {v}" for k, v in report.firmware.items()))
    for r in report.results:
        lines += ["", f"[remote_settings.menus.{r.id}]   # {r.label} lu {r.read or '?'} ; {r.note or 'ok'}",
                  f"verified_read = {str(r.verified_read).lower()}",
                  f"verified_write = {str(r.verified_write).lower()}"]
        if r.verified_read:
            lines.append(f'validated = "{report.date[:10]}"')
    return "\n".join(lines) + "\n"


async def run_menus(cfg, output: Path, *, session, client_factory, ask=input, out=print) -> int:
    """Essai complet ; `session` = rigctld_session de main.py, `client_factory(host, port)` = client rigctld.
    Codes de sortie : 0 tout confirmé, 1 incomplet ou refusé, 2 poste sans réglage connu."""
    model = cfg.rig.model
    known = rigsettings.load(model)
    if not known.settings:
        out(_t("menus.none"))
        return 2
    out(_t("menus.preflight"))
    if not typed_yes(await asyncio.to_thread(ask, _t("menus.confirm", word=_t("word.yes")))):
        out(_t("menus.cancelled"))
        return 1
    report = MenuTrialReport(model, datetime.now().isoformat(timespec="seconds"))
    parts, where = rigsettings.firmware(model)
    if parts:
        out(_t("menus.firmware_where", where=where))
    for part in parts or (_t("menus.firmware_single"),):
        value = (await asyncio.to_thread(ask, _t("menus.firmware_part", part=part))).strip()
        if value and len(value) <= 24 and all(c.isalnum() or c in ".-_ ()" for c in value):
            report.firmware[part] = value
    async with session as (host, port):
        client = client_factory(host, port)
        await client.connect()
        try:
            await MenuTrial(client, known, ask=ask, out=out).run(report)
        finally:
            await client.close()
    directory = output / f"menus-{model}-{datetime.now():%Y%m%d-%H%M%S}"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "resultat.json").write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    (directory / "fiche-extrait.toml").write_text(sheet_extract(known, report), encoding="utf-8")
    for r in report.results:
        out(_t("menus.summary_line", label=r.label, read="OK" if r.verified_read else "X",   # jamais de ✓ (cp1252)
               write="OK" if r.verified_write else ("-" if not r.write_tried else "X")))
    out(_t("menus.report", directory=directory))
    if any(r.restored is False for r in report.results):
        out(_t("menus.restore_by_hand"))
    complete = not report.stopped and all(r.verified_read and (r.verified_write or r.note == "read_only")
                                          for r in report.results)
    return 0 if complete else 1
