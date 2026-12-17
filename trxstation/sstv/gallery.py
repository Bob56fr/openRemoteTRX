# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Galerie des images SSTV reçues, sur la station (docs/sstv-cahier-des-charges.md § 5.3).

Dossier `state_dir/sstv/galerie/` : une image PNG par réception et `index.json` (date et heure UTC, fréquence, mode,
source, état, lignes reçues, marque « garder »). Au-delà de `max_images` (décision 8 : 100), la plus ancienne non
marquée « garder » s'en va. Écriture de l'index par fichier temporaire puis remplacement (jamais d'index à moitié
écrit). Rien n'est envoyé hors de la station.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import numpy as np

INDEX = "index.json"


class Gallery:
    def __init__(self, folder: Path, max_images: int = 100):
        self.folder, self.max_images = Path(folder), max_images
        self._lock = threading.Lock()
        self.entries: list[dict] = self._load()

    def _load(self) -> list[dict]:
        try:
            data = json.loads((self.folder / INDEX).read_text(encoding="utf-8"))
            return [e for e in data.get("images", []) if isinstance(e, dict) and isinstance(e.get("id"), str)]
        except (OSError, ValueError, AttributeError):
            return []

    def _save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.folder / (INDEX + ".tmp")
        tmp.write_text(json.dumps({"images": self.entries}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.folder / INDEX)

    def add(self, rgb: np.ndarray, *, utc_ns: int, freq_hz: int | None, mode: str, source: str, status: str,
            lines: int, height: int) -> dict:
        from PIL import Image
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(utc_ns / 1e9))
        with self._lock:
            n = 1
            ident = f"{stamp}-{mode}"
            while any(e["id"] == ident for e in self.entries):
                n += 1
                ident = f"{stamp}-{mode}-{n}"
            self.folder.mkdir(parents=True, exist_ok=True)
            Image.fromarray(np.ascontiguousarray(rgb, dtype=np.uint8), "RGB").save(self.folder / f"{ident}.png")
            entry = {"id": ident, "utc_ns": int(utc_ns), "freq_hz": freq_hz, "mode": mode, "source": source,
                     "status": status, "lines": int(lines), "height": int(height), "keep": False}
            self.entries.append(entry)
            self._prune()
            self._save()
            return entry

    def _prune(self) -> None:
        while len(self.entries) > self.max_images:
            victim = next((e for e in self.entries if not e.get("keep")), None)
            if victim is None:
                return                                   # tout est marqué « garder » : rien n'est effacé d'office
            self.entries.remove(victim)
            try:
                (self.folder / f"{victim['id']}.png").unlink()
            except OSError:
                pass

    def keep(self, ident: str, keep: bool = True) -> bool:
        with self._lock:
            for e in self.entries:
                if e["id"] == ident:
                    e["keep"] = bool(keep)
                    self._save()
                    return True
        return False

    def delete(self, ident: str) -> bool:
        with self._lock:
            for e in self.entries:
                if e["id"] == ident:
                    self.entries.remove(e)
                    try:
                        (self.folder / f"{ident}.png").unlink()
                    except OSError:
                        pass
                    self._save()
                    return True
        return False

    def path(self, ident: str) -> Path | None:
        if not any(e["id"] == ident for e in self.entries):
            return None                                  # jamais un chemin bâti sur un nom inconnu
        return self.folder / f"{ident}.png"
