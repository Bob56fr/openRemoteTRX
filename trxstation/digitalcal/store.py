# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Fichier des étalonnages numériques (cahier § 5.4) : `<state_dir>/etalonnage-numerique.json`, 0644, écriture
atomique. Une entrée par poste (numéro Hamlib), carte son d'émission et mode numérique (pas de bande : QN3).

Fichier illisible ou abîmé = AUCUN étalonnage (en cas de doute, ne pas émettre) ; il n'est jamais réparé en silence :
le prochain étalonnage le remplace. Aucun numéro de série n'y est écrit."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

FILE_NAME = "etalonnage-numerique.json"
FORMAT = 1


def key_of(model: int, device: str, mode: str) -> str:
    return f"{int(model)}|{device}|{mode}"


class CalStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("entries"), dict):
            return {}
        return data["entries"]

    def get(self, key: str) -> dict[str, Any] | None:
        entry = self._read().get(key)
        if not isinstance(entry, dict) or not isinstance(entry.get("level_dbfs"), (int, float)) \
                or isinstance(entry.get("level_dbfs"), bool):
            return None
        return entry

    def entries(self) -> dict[str, Any]:
        return self._read()

    def save(self, key: str, entry: dict[str, Any]) -> None:
        entries = self._read()
        entries[key] = entry
        self._write(entries)

    def clear(self, key: str | None = None) -> bool:
        """Efface un étalonnage (ou tous) ; True s'il y avait quelque chose."""
        entries = self._read()
        if key is None:
            had = bool(entries) or self.path.exists()
            entries = {}
        else:
            had = entries.pop(key, None) is not None
        if had:
            self._write(entries)
        return had

    def _write(self, entries: dict[str, Any]) -> None:
        path = self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-etalonnage-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"format": FORMAT, "entries": entries}, fh, ensure_ascii=False, indent=1)
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp, 0o644)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
