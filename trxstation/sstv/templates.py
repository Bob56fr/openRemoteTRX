# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Gabarits SSTV rangés sur la station (docs/sstv-cahier-des-charges.md § 8, lot SS3).

Un gabarit = un PNG AVEC TRANSPARENCE posé par-dessus la photo avant l'émission (cadre, indicatif, zones de texte),
aux tailles exactes des modes : 320 × 256 (Martin, Scottie, PD) ou 320 × 240 (Robot 36). Dossier
`state_dir/sstv/gabarits/` : un fichier `<id>.png` par gabarit et `index.json` (nom, taille, compte qui l'a envoyé,
date). Contrôles à l'envoi : PNG seulement, fichier de `MAX_BYTES` au plus, dimensions lues AVANT le décodage
(jamais de « bombe » de décompression), transparence exigée, nom nettoyé, `max_items` gabarits au plus. Le PNG est
RÉÉCRIT par la station (RGBA, sans métadonnées) : rien de ce qu'a écrit l'expéditeur n'est gardé tel quel.
Renommer ou supprimer : le compte qui l'a envoyé, ou un administrateur. Rien ici ne touche au poste ni au PTT.

Zones de texte (lot SS5, cahier § 21) : rectangles du gabarit où l'application écrit un texte à l'envoi, avec des
champs remplis à ce moment (`{CALL}` indicatif de la station, `{TO}` correspondant, `{RST}`, `{DATE}`, `{TIME}` en
UTC, `{FREQ}` en MHz, `{MODE}`, `{LOC}` locator). La station ne fait que les ranger (vérifiées) ; c'est le téléphone
qui dessine, comme la page dans son aperçu.
"""
from __future__ import annotations

import io
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

INDEX = "index.json"
MAX_BYTES = 300_000                       # PNG reçu (base64 : 400 ko, 9 morceaux de 48 000 caractères)
SIZES = ((320, 256), (320, 240))          # tailles des modes d'émission (sstv/modes.py)
NAME_MAX = 40
ID_RE = re.compile(r"[0-9a-f]{12}")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
MAX_ZONES = 8
ZONE_TEXT_MAX = 60
FIELDS = ("CALL", "TO", "RST", "DATE", "TIME", "FREQ", "MODE", "LOC")
_FIELD_RE = re.compile(r"\{([A-Za-z]*)\}")
_COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}")
ALIGNS = ("left", "center", "right")
ZONE_KEYS = {"x", "y", "w", "h", "text", "size", "color", "align", "bold", "outline"}


class TemplateError(Exception):
    def __init__(self, reason: str, detail: str = ""):
        self.reason, self.detail = reason, detail
        super().__init__(detail or reason)


def clean_name(name) -> str:
    """Nom montré : texte imprimable, espaces réunies, 40 caractères au plus ; vide = refus."""
    if not isinstance(name, str):
        raise TemplateError("sstv_template_name", "nom : texte attendu")
    text = " ".join(_CONTROL.sub(" ", name).split())[:NAME_MAX].strip()
    if not text:
        raise TemplateError("sstv_template_name", "nom vide")
    return text


def clean_zones(zones, width: int, height: int) -> list[dict]:
    """Zones de texte d'un gabarit de width × height, vérifiées une à une ; refus `sstv_template_zones` sinon."""
    def bad(detail: str):
        return TemplateError("sstv_template_zones", detail)
    if not isinstance(zones, list) or len(zones) > MAX_ZONES:
        raise bad(f"{MAX_ZONES} zones au plus")
    out = []
    for i, z in enumerate(zones, 1):
        if not isinstance(z, dict) or set(z) - ZONE_KEYS or not {"x", "y", "w", "h", "text"} <= set(z):
            raise bad(f"zone {i} : champs {', '.join(sorted(ZONE_KEYS))}")

        def num(key, low, high, default=None):
            v = z.get(key, default)
            if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
                raise bad(f"zone {i} : {key} entre {low} et {high}")
            return v
        x, y = num("x", 0, width - 8), num("y", 0, height - 8)
        w, h = num("w", 8, width - x), num("h", 8, height - y)
        text = z["text"]
        if not isinstance(text, str):
            raise bad(f"zone {i} : texte attendu")
        text = " ".join(_CONTROL.sub(" ", text).split())
        if not 1 <= len(text) <= ZONE_TEXT_MAX:
            raise bad(f"zone {i} : texte de 1 à {ZONE_TEXT_MAX} caractères")
        unknown = [f for f in _FIELD_RE.findall(text) if f.upper() not in FIELDS]
        if unknown:
            raise bad(f"zone {i} : champ {{{unknown[0]}}} inconnu ({', '.join('{' + f + '}' for f in FIELDS)})")
        text = _FIELD_RE.sub(lambda m: "{" + m.group(1).upper() + "}", text)
        color = z.get("color", "#ffffff")
        if not isinstance(color, str) or not _COLOR_RE.fullmatch(color):
            raise bad(f"zone {i} : couleur #rrggbb")
        align = z.get("align", "center")
        if align not in ALIGNS:
            raise bad(f"zone {i} : align = left, center ou right")
        flags = {}
        for key in ("bold", "outline"):
            v = z.get(key, True)
            if not isinstance(v, bool):
                raise bad(f"zone {i} : {key} vaut true ou false")
            flags[key] = v
        out.append({"x": x, "y": y, "w": w, "h": h, "text": text, "size": num("size", 8, 64, 20),
                    "color": color.lower(), "align": align, **flags})
    return out


def check_png(blob: bytes) -> bytes:
    """PNG vérifié puis RÉÉCRIT en RGBA à la taille d'un mode ; refus motivé sinon."""
    from PIL import Image
    if not isinstance(blob, (bytes, bytearray)) or not blob:
        raise TemplateError("sstv_template_format", "fichier vide")
    if len(blob) > MAX_BYTES:
        raise TemplateError("sstv_template_size", f"{len(blob)} octets, {MAX_BYTES} au plus")
    if not bytes(blob[:8]) == PNG_MAGIC:
        raise TemplateError("sstv_template_format", "PNG seulement")
    try:
        img = Image.open(io.BytesIO(bytes(blob)))
        if img.format != "PNG":
            raise TemplateError("sstv_template_format", "PNG seulement")
        if img.size not in SIZES:                         # lu dans l'en-tête, AVANT tout décodage des points
            raise TemplateError("sstv_template_dims", f"{img.size[0]} × {img.size[1]} : 320 × 256 ou 320 × 240")
        has_alpha = img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info
        img.load()
        rgba = img.convert("RGBA")
    except TemplateError:
        raise
    except Exception:                                     # noqa: BLE001 : PNG abîmé, quelle qu'en soit la forme
        raise TemplateError("sstv_template_format", "PNG illisible") from None
    if not has_alpha or rgba.getchannel("A").getextrema()[0] == 255:
        raise TemplateError("sstv_template_opaque", "aucune zone transparente : la photo serait cachée")
    out = io.BytesIO()
    rgba.save(out, "PNG", optimize=True)                  # réécrit : ni métadonnées ni morceaux inconnus
    return out.getvalue()


class Templates:
    def __init__(self, folder: Path, max_items: int = 50):
        self.folder, self.max_items = Path(folder), max_items
        self._lock = threading.Lock()
        self.entries: list[dict] = self._load()

    def _load(self) -> list[dict]:
        try:
            data = json.loads((self.folder / INDEX).read_text(encoding="utf-8"))
            return [e for e in data.get("templates", []) if isinstance(e, dict)
                    and isinstance(e.get("id"), str) and ID_RE.fullmatch(e["id"])]
        except (OSError, ValueError, AttributeError):
            return []

    def _save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.folder / (INDEX + ".tmp")
        tmp.write_text(json.dumps({"templates": self.entries}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.folder / INDEX)

    @staticmethod
    def view(e: dict) -> dict:
        return {"id": e["id"], "name": e.get("name", ""), "width": e.get("width"), "height": e.get("height"),
                "owner": e.get("owner", ""), "created_ms": e.get("created_ms"), "size": e.get("size"),
                "zones": e.get("zones", [])}

    def list(self) -> list[dict]:
        return [self.view(e) for e in self.entries]

    def _find(self, ident: str) -> dict:
        e = next((x for x in self.entries if x["id"] == ident), None)
        if e is None:
            raise TemplateError("sstv_template", "gabarit inconnu")
        return e

    def add(self, name, blob: bytes, owner: str) -> dict:
        from PIL import Image
        clean = clean_name(name)
        png = check_png(blob)
        width, height = Image.open(io.BytesIO(png)).size
        with self._lock:
            if len(self.entries) >= self.max_items:
                raise TemplateError("sstv_template_full", f"{self.max_items} gabarits au plus : supprimez-en un")
            ident = secrets.token_hex(6)
            while any(e["id"] == ident for e in self.entries):
                ident = secrets.token_hex(6)
            self.folder.mkdir(parents=True, exist_ok=True)
            (self.folder / f"{ident}.png").write_bytes(png)
            entry = {"id": ident, "name": clean, "width": width, "height": height, "owner": str(owner)[:64],
                     "created_ms": int(time.time() * 1000), "size": len(png)}
            self.entries.append(entry)
            self._save()
            return self.view(entry)

    def _allowed(self, e: dict, by: str, admin: bool) -> None:
        if not admin and e.get("owner") != by:
            raise TemplateError("sstv_template_owner", "seul le compte qui l'a envoyé, ou un administrateur")

    def rename(self, ident: str, name, by: str, admin: bool = False) -> dict:
        clean = clean_name(name)
        with self._lock:
            e = self._find(ident)
            self._allowed(e, by, admin)
            e["name"] = clean
            self._save()
            return self.view(e)

    def set_zones(self, ident: str, zones, by: str, admin: bool = False) -> dict:
        with self._lock:
            e = self._find(ident)
            self._allowed(e, by, admin)
            clean = clean_zones(zones, int(e.get("width") or 320), int(e.get("height") or 256))
            e["zones"] = clean
            self._save()
            return self.view(e)

    def delete(self, ident: str, by: str, admin: bool = False) -> None:
        with self._lock:
            e = self._find(ident)
            self._allowed(e, by, admin)
            self.entries.remove(e)
            try:
                (self.folder / f"{ident}.png").unlink()
            except OSError:
                pass
            self._save()

    def path(self, ident: str) -> Path | None:
        if not isinstance(ident, str) or not any(e["id"] == ident for e in self.entries):
            return None                                   # jamais un chemin bâti sur un nom inconnu
        return self.folder / f"{ident}.png"
