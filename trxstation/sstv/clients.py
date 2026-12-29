# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Réception SSTV vers les clients (docs/sstv-cahier-des-charges.md § 10 ; lot SS1b).

- Un OPÉRATEUR ouvre le mode SSTV (`sstv` action `set` {on: true}) : il devient « spectateur ». Tant qu'il y a au
  moins un spectateur, la station décode (`operator_active` du récepteur) ; le dernier qui part (action `set`
  {on: false}, connexion fermée) laisse finir l'image en cours, puis le décodage s'arrête, sauf `[sstv] rx_watch`
  (décision 7).
- Messages poussés aux spectateurs (`type: sstv_rx`) : `start` (mode reconnu), `rows` (lignes de l'aperçu, RGB en
  base64), `end` (complète / incomplète / jetée et motif, identifiant dans la galerie).
- Galerie : liste, image PNG par morceaux (base64, comme `net_export`), « garder », effacer.
Réception seule : rien ici ne touche au poste ni au PTT.
"""
from __future__ import annotations

import base64
import logging
from collections.abc import Callable

from ..errors import codes
from ..errors.emit import emit_event
from .modes import BY_NAME

log = logging.getLogger(__name__)

IMAGE_CHUNK = 36_000                 # octets du PNG par morceau (base64 : 48 ko), comme net_export
ROWS_BYTES = 15_000                  # RGB brut par message `rows` au plus (base64 : 20 ko)
ACTIONS = ("set", "gallery", "image", "keep", "delete",
           "templates", "template", "template_upload", "template_rename", "template_delete",
           "template_zones")   # gabarits : lot SS3
TEMPLATE_PARTS_MAX = 9               # morceaux d'un gabarit envoyé (48 000 caractères base64 chacun : 300 ko)


class SstvError(Exception):
    def __init__(self, reason: str, detail: str = ""):
        self.reason, self.detail = reason, detail
        super().__init__(detail or reason)


def _utc_ms(utc_ns) -> int | None:
    return int(utc_ns) // 1_000_000 if isinstance(utc_ns, int) and not isinstance(utc_ns, bool) else None


def entry_view(e: dict) -> dict:
    """Une image de la galerie telle que les clients la voient (heure en millisecondes : sûre en JavaScript)."""
    mode = BY_NAME.get(e.get("mode", ""))
    return {"id": e["id"], "utc_ms": _utc_ms(e.get("utc_ns")), "freq_hz": e.get("freq_hz"), "mode": e.get("mode"),
            "label": mode.label if mode else e.get("mode"), "source": e.get("source"), "status": e.get("status"),
            "lines": e.get("lines"), "height": e.get("height"), "width": mode.width if mode else None,
            "keep": bool(e.get("keep"))}


class SstvClients:
    def __init__(self, receiver, templates=None):
        self.receiver = receiver
        self.templates = templates                       # Templates (sstv/templates.py) : gabarits, lot SS3
        self._uploads: dict[str, dict] = {}              # gabarit en cours d'envoi, par client
        self.viewers: dict[str, Callable[[dict], None]] = {}
        receiver.operator_active = self.active
        receiver.on_start = self._start
        receiver.on_rows = self._rows
        receiver.on_result = self._result
        receiver.on_state = self._state

    # --- spectateurs -------------------------------------------------------------------------------------------
    def active(self) -> bool:
        return bool(self.viewers)

    def join(self, client_id: str, send: Callable[[dict], None]) -> dict:
        self.viewers[client_id] = send
        self.receiver.tick()                             # canal ouvert tout de suite, sans attendre le tour suivant
        return self.status()

    def leave(self, client_id: str) -> None:
        self.viewers.pop(client_id, None)                # l'image en cours sera finie (décision 7)

    def status(self) -> dict:
        snap = self.receiver.snapshot()
        decoding = []
        for ch in snap["channels"]:
            cur = ch.get("decoding")
            if cur:
                decoding.append({"source": ch["source"], "mode": cur.get("mode"), "label": cur.get("label"),
                                 "lines": cur.get("lines"), "height": cur.get("height"),
                                 "freq_hz": cur.get("freq_hz"), "utc_ms": _utc_ms(cur.get("utc_ns"))})
        return {"watch": snap["watch"], "source": snap["source"], "viewers": len(self.viewers),
                "channels": [{"source": ch["source"], "state": ch["state"], "reason": ch.get("reason") or "",
                              "freq_hz": ch.get("freq_hz")} for ch in snap["channels"]],
                "decoding": decoding, "gallery": snap["gallery"]}

    def _push(self, message: dict) -> None:
        for client_id, send in list(self.viewers.items()):
            try:
                send(message)
            except Exception:                            # noqa: BLE001 : un client en panne ne gêne pas les autres
                emit_event(codes.ORT_3007, logger=log, trace=True, erreur=f"SSTV : envoi vers {client_id}")

    # --- événements du récepteur -------------------------------------------------------------------------------
    def _start(self, source: str, current: dict) -> None:
        mode = BY_NAME.get(current.get("mode", ""))
        self._push({"type": "sstv_rx", "event": "start", "source": source, "mode": current.get("mode"),
                    "label": current.get("label"), "width": mode.width if mode else None,
                    "height": current.get("height"), "freq_hz": current.get("freq_hz"),
                    "utc_ms": _utc_ms(current.get("utc_ns"))})

    def _rows(self, source: str, current: dict | None, rows) -> None:
        if not self.viewers:
            return
        rgb = rows.rgb
        width = int(rgb.shape[1])
        step = max(1, ROWS_BYTES // (width * 3))
        for i in range(0, len(rgb), step):
            part = rgb[i:i + step].astype("uint8", copy=False)
            self._push({"type": "sstv_rx", "event": "rows", "source": source,
                        "mode": (current or {}).get("mode"), "first": int(rows.first) + i, "count": int(len(part)),
                        "width": width, "rgb": base64.b64encode(part.tobytes()).decode("ascii")})

    def _state(self) -> None:
        """État d'un canal changé (lot SS6) : même contenu que la réponse de « set »."""
        if self.viewers:
            self._push({"type": "sstv_rx", "event": "state", "sstv": self.status()})

    def _result(self, result: dict) -> None:
        mode = BY_NAME.get(result.get("mode", ""))
        self._push({"type": "sstv_rx", "event": "end", "source": result.get("source"), "mode": result.get("mode"),
                    "label": mode.label if mode else result.get("mode"), "status": result.get("status"),
                    "reason": result.get("reason") or "", "lines": result.get("lines"),
                    "height": result.get("height"), "freq_hz": result.get("freq_hz"),
                    "utc_ms": _utc_ms(result.get("utc_ns")), "image": result.get("id")})

    # --- commandes -------------------------------------------------------------------------------------------
    def command(self, client_id: str, send: Callable[[dict], None], action: str, args: dict,
                admin: bool = False) -> dict:
        if action.startswith("template"):
            return self._template(client_id, action, args, admin)
        gallery = self.receiver.gallery
        if action == "set":
            if args.get("on"):
                return {"sstv": self.join(client_id, send)}
            self.leave(client_id)
            return {"sstv": self.status()}
        if action == "gallery":
            return {"images": [entry_view(e) for e in reversed(gallery.entries)],
                    "max": gallery.max_images}
        ident = args.get("image")
        if action == "image":
            path = gallery.path(ident)
            if path is None:
                raise SstvError("sstv_image", "image inconnue")
            try:
                blob = path.read_bytes()
            except OSError:
                raise SstvError("sstv_image", "image illisible sur la station") from None
            part = args.get("part", 0)
            parts = max(1, -(-len(blob) // IMAGE_CHUNK))
            if part >= parts:
                raise SstvError("invalid", f"{parts} morceau(x) seulement")
            return {"image": ident, "part": part, "parts": parts, "size": len(blob),
                    "data": base64.b64encode(blob[part * IMAGE_CHUNK:(part + 1) * IMAGE_CHUNK]).decode("ascii")}
        if action == "keep":
            if not gallery.keep(ident, bool(args.get("keep"))):
                raise SstvError("sstv_image", "image inconnue")
            return {"image": ident, "keep": bool(args.get("keep"))}
        if action == "delete":
            if not gallery.delete(ident):
                raise SstvError("sstv_image", "image inconnue")
            return {"image": ident, "deleted": True}
        raise SstvError("invalid", "action inconnue")

    def forget(self, client_id: str) -> None:
        """Connexion fermée : gabarit à moitié envoyé oublié."""
        self._uploads.pop(client_id, None)

    # --- gabarits (lot SS3, cahier § 8) ------------------------------------------------------------------------
    def _template(self, client_id: str, action: str, args: dict, admin: bool) -> dict:
        from .templates import TemplateError
        t = self.templates
        if t is None:
            raise SstvError("sstv_unavailable", "gabarits indisponibles sur cette station")
        try:
            if action == "templates":
                return {"templates": t.list(), "max": t.max_items}
            if action == "template":
                path = t.path(args.get("template"))
                if path is None:
                    raise SstvError("sstv_template", "gabarit inconnu")
                try:
                    blob = path.read_bytes()
                except OSError:
                    raise SstvError("sstv_template", "gabarit illisible sur la station") from None
                part = args.get("part", 0)
                parts = max(1, -(-len(blob) // IMAGE_CHUNK))
                if part >= parts:
                    raise SstvError("invalid", f"{parts} morceau(x) seulement")
                return {"template": args["template"], "part": part, "parts": parts, "size": len(blob),
                        "data": base64.b64encode(blob[part * IMAGE_CHUNK:(part + 1) * IMAGE_CHUNK]).decode("ascii")}
            if action == "template_upload":
                return self._upload(client_id, args)
            if action == "template_rename":
                return {"template": t.rename(args["template"], args["name"], client_id, admin), "templates": t.list()}
            if action == "template_zones":                # lot SS5 : zones de texte
                entry = t.set_zones(args["template"], args["zones"], client_id, admin)
                return {"template": entry, "templates": t.list()}
            if action == "template_delete":
                t.delete(args["template"], client_id, admin)
                return {"template": args["template"], "deleted": True, "templates": t.list()}
        except TemplateError as exc:
            raise SstvError(exc.reason, exc.detail) from None
        raise SstvError("invalid", "action inconnue")

    def _upload(self, client_id: str, args: dict) -> dict:
        """Un morceau du PNG (base64), un à la fois et dans l'ordre ; le dernier : gabarit vérifié et rangé."""
        part, parts = args["part"], args["parts"]
        cur = self._uploads.get(client_id)
        if part == 0:
            cur = self._uploads[client_id] = {"name": args["name"], "parts": parts, "data": []}
        if cur is None or cur["parts"] != parts or len(cur["data"]) != part or cur["name"] != args["name"]:
            self._uploads.pop(client_id, None)
            raise SstvError("sstv_template_upload", f"morceau {part} inattendu : recommencez l'envoi")
        cur["data"].append(args["data"])
        if part + 1 < parts:
            return {"received": part + 1, "parts": parts, "ready": False}
        self._uploads.pop(client_id, None)
        try:
            blob = base64.b64decode("".join(cur["data"]), validate=True)
        except (ValueError, TypeError):
            raise SstvError("sstv_template_format", "morceaux illisibles") from None
        entry = self.templates.add(cur["name"], blob, client_id)
        emit_event(codes.ORT_4019, logger=log, compte=client_id,
                   action=f"SSTV : gabarit « {entry['name']} » ({entry['width']} × {entry['height']}) ajouté")
        return {"received": parts, "parts": parts, "ready": True, "template": entry, "templates": self.templates.list()}
