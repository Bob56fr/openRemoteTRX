# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Modèles de scan nommés (demande de l'utilisateur du 2026-12-02) : plage, modes cherchés, durées et reprise d'un
scan guidé par le waterfall, gardés sur la STATION (`<state_dir>/scan-modeles.json`) pour l'application et la page.
Données seulement : aucun modèle ne lance un scan, il remplit la fenêtre de lancement du client."""
from __future__ import annotations

import json
import os
from pathlib import Path

FILE_NAME = "scan-modeles.json"
MAX_TEMPLATES = 50
MAX_NAME = 40
MODES = ("USB", "LSB", "AM", "FM")


class TemplateError(ValueError):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code


def check(data: dict) -> dict:
    """Modèle validé (mêmes règles que le protocole) ; TemplateError « scan_template » sinon."""
    def bad(why: str) -> TemplateError:
        return TemplateError("scan_template", why)
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > MAX_NAME \
            or any(ord(c) < 32 for c in name):
        raise bad(f"nom de 1 à {MAX_NAME} caractères")
    out: dict = {"name": name.strip()}
    low, high = data.get("low_hz"), data.get("high_hz")
    if (low is None) != (high is None):
        raise bad("plage : low_hz et high_hz ensemble, ou aucun (toute la bande)")
    if low is not None:
        if any(isinstance(v, bool) or not isinstance(v, int) or not 100_000 <= v <= 10_000_000_000 for v in (low, high)) \
                or high <= low:
            raise bad("plage en Hz, basse < haute")
        out["low_hz"], out["high_hz"] = low, high
    modes = data.get("modes", list(MODES))
    if not isinstance(modes, list) or not modes or any(m not in MODES for m in modes):
        raise bad("modes : au moins un de USB, LSB, AM, FM")
    out["modes"] = [m for m in MODES if m in modes]
    for key, lo, hi, default in (("acquire_s", 10, 60, 20), ("present_s", 5, 60, 10)):
        v = data.get(key, default)
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            raise bad(f"{key} de {lo} à {hi} s")
        out[key] = v
    resume = data.get("resume", "resume")
    if resume not in ("resume", "stop"):
        raise bad("resume : resume ou stop")
    out["resume"] = resume
    silence = data.get("silence", True)
    if not isinstance(silence, bool):
        raise bad("silence : true ou false")
    out["silence"] = silence
    return out


class TemplateStore:
    def __init__(self, state_dir: Path):
        self.path = Path(state_dir) / FILE_NAME
        self.items: list[dict] = self._load()

    def _load(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        out = []
        for item in data.get("items", []) if isinstance(data, dict) else []:
            try:
                out.append(check(item))
            except (TemplateError, AttributeError):
                continue                                    # modèle illisible : ignoré, jamais une panne
        return out[:MAX_TEMPLATES]

    def list(self) -> list[dict]:
        return sorted((dict(t) for t in self.items), key=lambda t: t["name"].casefold())

    def _find(self, name: str) -> int | None:
        key = name.strip().casefold()
        return next((i for i, t in enumerate(self.items) if t["name"].casefold() == key), None)

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"items": self.items}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def save(self, data: dict, replace: bool) -> list[dict]:
        """« Mettre à jour » (replace) ou « Enregistrer sous » (refusé si le nom existe déjà : scan_template_exists)."""
        item = check(data)
        at = self._find(item["name"])
        if at is not None and not replace:
            raise TemplateError("scan_template_exists", f"un modèle « {item['name']} » existe déjà")
        if at is None and len(self.items) >= MAX_TEMPLATES:
            raise TemplateError("scan_too_many", f"{MAX_TEMPLATES} modèles au plus")
        if at is None:
            self.items.append(item)
        else:
            self.items[at] = item
        self._save()
        return self.list()

    def delete(self, name: str) -> list[dict]:
        at = self._find(name) if isinstance(name, str) else None
        if at is not None:
            del self.items[at]
            self._save()
        return self.list()
