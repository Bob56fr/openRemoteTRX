# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Émission SSTV (docs/sstv-cahier-des-charges.md § 6, lot SS2a).

SÉCURITÉ (règles d'émission de CLAUDE.md, cahier § 6.2 à § 6.5) :
- désactivé par défaut (`[sstv] tx_enabled = false`) ; opérateurs seulement (jamais un visiteur), en mode SSTV ;
- l'image est envoyée d'abord (`sstv_upload`, PNG à la taille EXACTE du mode, la dernière seulement) : envoyer une
  image n'émet RIEN ;
- `sstv_send` = UNE image, prise d'émission NORMALE (`PttController.send_sstv_image` : mêmes refus que toggle,
  verrou mono-client, battements 500 ms / 2 s, opérateur sur place, bandes) précédée des vérifications : mode SSTV de
  ce client, poste dans son mode numérique, porteuse et haut du signal dans les bandes, réglages du poste conformes à
  l'étalonnage numérique (`DigitalCalibration.check`) ; micro du client FERMÉ : seul le son fabriqué ici
  (`sstv.encoder`) passe, au niveau de l'étalonnage ;
- TOT RÉSERVÉ à cette prise : durée de l'image + `[sstv] tot_margin_s`, jamais au-delà du plafond de la station
  (refus `sstv_tot_ceiling`) ; au-delà du TOT de l'opérateur, seulement après SON autorisation (`sstv_tot_ack`),
  gardée EN MÉMOIRE pour cette connexion et ce passage en mode SSTV seulement (perdue à la sortie du mode, à la
  déconnexion, au redémarrage) ; le réglage du TOT de l'opérateur n'est JAMAIS modifié ;
- STOP (`sstv_stop`), battement perdu, déconnexion, sortie du mode SSTV, TOT, opérateur sur place, fréquence ou mode
  changés au poste, toute coupure : son coupé net, puis « T 0 ». Fin normale : retour en réception (`sstv_sent`).
Ce module ne peut QUE demander une prise d'émission normale ou couper : aucun autre chemin vers le PTT.
"""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import math
import time
from collections.abc import Callable

from ..errors import codes
from ..errors.emit import emit_event
from ..sstv.modes import BY_NAME
from .cw import carrier_sign
from .safety import Refused

log = logging.getLogger(__name__)

LOW_HZ, HIGH_HZ = 1100, 2300        # tonalités SSTV (VIS 1100 / 1300, synchro 1200, image 1500-2300)
BOUND_MARGIN_S = 2.0                # prise + fin jouée par la carte, au-delà de la durée de l'image
UPLOAD_CHUNK = 48_000               # base64 par morceau au plus (64 ko par message du canal de données)
UPLOAD_PARTS_MAX = 12               # PNG de 432 ko au plus (une image 320 × 256 en couleurs en fait moins de 250)
PROGRESS_S = 2.0                    # avancement envoyé au propriétaire
ALC_EVERY_S = 1.0                   # ALC lue pendant l'image : alerte seule, jamais une coupure
TICK_S = 0.1
QSY_CONFIRM_S = 0.3
TOT_MARGIN_MIN_S = BOUND_MARGIN_S + 1.5   # le TOT réservé doit contenir la borne de la séquence


def tx_modes() -> list:
    return [m for m in BY_NAME.values() if m.tx]


class SstvTransmitter:
    def __init__(self, ctrl, cfg, clients, digital_cal, tail, *, monotonic: Callable[[], float] = time.monotonic,
                 sleep=asyncio.sleep, rate: int = 48000, encode_fn=None) -> None:
        self.ctrl, self.cfg, self.clients, self.cal, self.tail = ctrl, cfg, clients, digital_cal, tail
        self.monotonic, self.sleep, self.rate = monotonic, sleep, rate
        if encode_fn is None:
            from ..sstv.encoder import encode as encode_fn
        self.encode_fn = encode_fn
        self.acks: set[str] = set()                   # autorisation du TOT : connexion ET passage en mode SSTV
        self.images: dict[str, dict] = {}             # client -> {"mode", "rgb"} : la dernière image seulement
        self.uploads: dict[str, dict] = {}            # client -> {"mode", "parts", "chunks"} en cours d'envoi
        self.sending: dict | None = None              # {"owner", "mode", "label", "started", "seconds", "tot_s"}
        self.last_reason = ""
        self._tells: dict[str, Callable[[dict], None]] = {}
        self._watch: asyncio.Task | None = None
        self._cut_task: asyncio.Task | None = None
        self.sent = 0

    # ------------------------------------------------------------------ état
    @property
    def enabled(self) -> bool:
        return self.cfg.sstv.tx_enabled is True

    def _in_mode(self, client_id: str) -> bool:
        return client_id in getattr(self.clients, "viewers", {})

    def reserved_tot(self, mode) -> int:
        return int(math.ceil(mode.total_s + float(self.cfg.sstv.tot_margin_s)))

    def identity(self) -> dict:
        """Indicatif et locator de la station (`[journal]`) pour les zones de texte des gabarits (lot SS5)."""
        import re
        from ..journal.geo import normalize_locator
        j = getattr(self.cfg, "journal", None)
        call = re.sub(r"[^A-Z0-9/]", "", str(getattr(j, "callsign", "") or "").upper())[:16]
        return {"callsign": call, "locator": normalize_locator(getattr(j, "locator", "") or "")[:6]}

    def status(self, client_id: str) -> dict:
        """Ce que l'onglet SSTV de ce client sait de l'émission (réponse de `set`, `sstv_tot_ack`, `sstv_upload`)."""
        lim = self.ctrl.limits
        modes = []
        for m in tx_modes():
            tot = self.reserved_tot(m)
            modes.append({"name": m.name, "label": m.label, "seconds": round(m.total_s, 1), "width": m.width,
                          "height": m.height, "tot_s": tot, "allowed": tot <= lim.tot_ceiling_s,
                          "needs_ack": tot > lim.tot_s})
        longest = max((x["tot_s"] for x in modes if x["allowed"]), default=0)
        s = self.sending
        img = self.images.get(client_id)
        return {"enabled": self.enabled, "modes": modes, "user_tot_s": round(lim.tot_s),
                "ceiling_s": round(lim.tot_ceiling_s), "needed_s": longest if longest > lim.tot_s else 0,
                "ack": client_id in self.acks, "image": img["mode"] if img else None,
                "sending": None if s is None else {"owner": s["owner"], "mode": s["mode"], "label": s["label"],
                                                   "seconds": s["seconds"], "tot_s": s["tot_s"],
                                                   "elapsed_s": round(self.monotonic() - s["started"], 1)},
                "reason": self.last_reason, **self.identity()}

    def _tell(self, client_id: str, message: dict) -> None:
        send = self._tells.get(client_id)
        if send is None:
            return
        try:
            send(message)
        except Exception:                             # noqa: BLE001 : client parti, la coupure se fait sans lui
            pass

    def _require(self, client_id: str) -> None:
        if not self.enabled:
            raise Refused("sstv_tx_off", "émission SSTV non permise par la station ([sstv] tx_enabled)")
        if not self._in_mode(client_id):
            raise Refused("sstv_not_on", "mode SSTV pas choisi")

    # ------------------------------------------------------------------ autorisation du TOT, image
    def ack(self, client_id: str, send: Callable[[dict], None]) -> dict:
        self._require(client_id)
        self._tells[client_id] = send
        self.acks.add(client_id)
        emit_event(codes.ORT_4019, logger=log, compte=client_id,
                   action=f"SSTV : TOT réservé autorisé jusqu'à {self.status(client_id)['needed_s']} s pour ce passage")
        return self.status(client_id)

    def upload(self, client_id: str, params: dict, send: Callable[[dict], None]) -> dict:
        """Un morceau du PNG (base64). Image complète : vérifiée (PNG, taille exacte du mode), gardée seule."""
        self._require(client_id)
        self._tells[client_id] = send
        mode = BY_NAME.get(params["mode"])
        if mode is None or not mode.tx:
            raise Refused("sstv_tx_mode", f"mode {params['mode']} non proposé à l'émission")
        part, parts = params["part"], params["parts"]
        if not 1 <= parts <= UPLOAD_PARTS_MAX or not 0 <= part < parts:
            raise Refused("sstv_upload", f"morceau {part} sur {parts} (au plus {UPLOAD_PARTS_MAX})")
        cur = self.uploads.get(client_id)
        if part == 0 or cur is None or cur["mode"] != mode.name or cur["parts"] != parts:
            cur = self.uploads[client_id] = {"mode": mode.name, "parts": parts, "chunks": {}}
        try:
            cur["chunks"][part] = base64.b64decode(params["data"], validate=True)
        except Exception as exc:                      # noqa: BLE001 : base64 illisible
            self.uploads.pop(client_id, None)
            raise Refused("sstv_upload", "morceau illisible") from exc
        if len(cur["chunks"]) < parts:
            return {"mode": mode.name, "received": len(cur["chunks"]), "parts": parts, "ready": False}
        self.uploads.pop(client_id, None)
        blob = b"".join(cur["chunks"][i] for i in range(parts))
        self.images[client_id] = {"mode": mode.name, "rgb": self._decode_png(blob, mode)}
        log.info("SSTV : image %s reçue de %s (%d octets)", mode.label, client_id, len(blob))
        return {"mode": mode.name, "received": parts, "parts": parts, "ready": True, "tx": self.status(client_id)}

    @staticmethod
    def _decode_png(blob: bytes, mode):
        import numpy as np
        from PIL import Image
        if not blob.startswith(b"\x89PNG\r\n\x1a\n"):
            raise Refused("sstv_upload", "PNG seulement")
        try:
            img = Image.open(io.BytesIO(blob))
            if img.format != "PNG" or img.size != (mode.width, mode.height):   # taille lue AVANT de décompresser
                raise Refused("sstv_upload", f"{img.size[0]} × {img.size[1]} : {mode.width} × {mode.height} attendu")
            rgb = np.asarray(img.convert("RGB"), dtype=np.uint8)
        except Refused:
            raise
        except Exception as exc:                      # noqa: BLE001 : PNG abîmé
            raise Refused("sstv_upload", "PNG illisible") from exc
        if rgb.shape != (mode.height, mode.width, 3):
            raise Refused("sstv_upload", "PNG illisible")
        return rgb

    # ------------------------------------------------------------------ émission
    async def _verify(self, client_id: str, mode) -> tuple[int, float, int]:
        """Vérifications avant la prise ; rend (fréquence affichée, niveau dBFS, TOT réservé). Refused (ou
        DigitalRefused) : rien n'émet."""
        self._require(client_id)
        img = self.images.get(client_id)
        if img is None or img["mode"] != mode.name:
            raise Refused("sstv_no_image", f"aucune image {mode.label} envoyée à la station")
        tot = self.reserved_tot(mode)
        lim = self.ctrl.limits
        if tot > lim.tot_ceiling_s:
            raise Refused("sstv_tot_ceiling", f"{tot} s pour un plafond de {lim.tot_ceiling_s:.0f} s")
        if tot > lim.tot_s and client_id not in self.acks:
            raise Refused("sstv_tot_ack", f"image de {mode.total_s:.0f} s pour un TOT de {lim.tot_s:.0f} s")
        if float(self.cfg.sstv.tot_margin_s) < TOT_MARGIN_MIN_S:
            raise Refused("sstv_tot_ceiling", "marge du TOT réservé trop petite ([sstv] tot_margin_s)")
        try:
            rig_mode, _ = await self.ctrl.link.client.get_mode()
        except Exception as exc:                      # noqa: BLE001 : illisible = pas d'émission
            raise Refused("cat_error", f"mode illisible : {exc}") from exc
        from ..config import digital_mode
        want = digital_mode(self.cfg)
        if rig_mode != want:
            raise Refused("sstv_mode", f"poste en {rig_mode} : {want} attendu")
        freq, tx, _plan = await self.ctrl.read_transmit_plan()
        sign = carrier_sign(rig_mode)
        if self.cfg.safety.enforce_bands:
            if not self.cfg.bands:
                raise Refused("tx_disabled", "aucune bande autorisée dans station.toml")
            for hz, what in ((tx + sign * LOW_HZ, "bas du signal SSTV"), (tx + sign * HIGH_HZ, "haut du signal SSTV"),
                             (tx, "fréquence affichée")):
                if not self.cfg.tx_allowed(hz):
                    raise Refused("out_of_band", f"{hz / 1e6:.6f} MHz ({what})")
        out = await self.cal.check(client_id)         # DigitalRefused : pas d'étalonnage, réglage changé ou illisible
        return freq, float(out["level_dbfs"]), tot

    async def send(self, client_id: str, params: dict, send: Callable[[dict], None]) -> dict:
        self._tells[client_id] = send
        if self.sending is not None:
            raise Refused("sstv_busy", f"image en cours d'émission ({self.sending['owner']})")
        mode = BY_NAME.get(params["mode"])
        if mode is None or not mode.tx:
            raise Refused("sstv_tx_mode", f"mode {params['mode']} non proposé à l'émission")
        if self.ctrl.snapshot().state != "RX":
            raise Refused("tx_active", "émission en cours")
        freq, level, tot = await self._verify(client_id, mode)
        rgb = self.images[client_id]["rgb"]
        samples = await asyncio.to_thread(self.encode_fn, mode, rgb, self.rate, 1.0)   # son fabriqué AVANT la prise
        if self.sending is not None or not self._in_mode(client_id):
            raise Refused("sstv_not_on", "mode SSTV quitté pendant la préparation")
        played = asyncio.Event()

        async def sequence() -> None:
            tail = self.tail
            tail.arm()
            self.cal.alc.begin()
            await tail.play_samples(samples, level)
            played.set()

        bound = mode.total_s + BOUND_MARGIN_S
        epoch = self.ctrl.epoch
        self.last_reason = ""
        self.sending = {"owner": client_id, "mode": mode.name, "label": mode.label, "started": self.monotonic(),
                        "seconds": round(mode.total_s, 1), "tot_s": tot, "freq": freq}
        try:
            await self.ctrl.send_sstv_image(client_id, sequence, bound, float(tot))
        except Refused:
            self.sending = None
            raise
        emit_event(codes.ORT_4019, logger=log, compte=client_id,
                   action=f"SSTV : image {mode.label} ({mode.total_s:.0f} s), TOT réservé {tot} s, "
                          f"{freq / 1e6:.6f} MHz, niveau {level:.1f} dBFS")
        self._watch = asyncio.get_running_loop().create_task(self._follow(client_id, epoch, played, bound))
        self._tell(client_id, {"type": "sstv_tx", "event": "start", "mode": mode.name, "label": mode.label,
                               "seconds": round(mode.total_s, 1), "tot_s": tot})
        return self.status(client_id)

    def _qsy(self) -> bool:
        s = self.sending
        freq = getattr(self.ctrl.link.state, "frequency_hz", None)
        return s is not None and freq is not None and freq != s["freq"]

    async def _follow(self, owner: str, epoch: int, played: asyncio.Event, bound: float) -> None:
        """Pendant l'image : sortie du mode SSTV ou fréquence changée = coupure tout de suite ; avancement au
        propriétaire ; à la fin, retour en réception constaté et compte rendu."""
        next_progress = self.monotonic() + PROGRESS_S
        next_alc = self.monotonic() + ALC_EVERY_S
        qsy_since: float | None = None
        deadline = self.monotonic() + bound + 3.0
        try:
            while self.ctrl.epoch == epoch and self.monotonic() < deadline:
                await self.sleep(TICK_S)
                why = None
                if not self._in_mode(owner):
                    why = "sstv_off"
                elif self._qsy():
                    qsy_since = qsy_since if qsy_since is not None else self.monotonic()
                    if self.monotonic() - qsy_since >= QSY_CONFIRM_S:
                        why = "sstv_qsy"
                else:
                    qsy_since = None
                if why and self.ctrl.epoch == epoch:
                    self._cut_task = asyncio.get_running_loop().create_task(self.ctrl.force_rx(why, by=owner))
                    await asyncio.shield(self._cut_task)
                    break
                if self.monotonic() >= next_alc and self.ctrl.snapshot().state == "TX":
                    next_alc += ALC_EVERY_S
                    try:
                        self.cal.alc.sample(await asyncio.wait_for(self.cal._level("ALC"), 0.5))
                    except Exception:                 # noqa: BLE001 : ALC illisible = pas de mesure, jamais de coupure
                        pass
                if self.monotonic() >= next_progress and self.sending is not None:
                    next_progress += PROGRESS_S
                    s = self.sending
                    elapsed = self.monotonic() - s["started"]
                    self._tell(owner, {"type": "sstv_tx", "event": "progress", "mode": s["mode"],
                                       "elapsed_s": round(elapsed, 1), "seconds": s["seconds"],
                                       "left_s": round(max(0.0, s["seconds"] - elapsed), 1)})
            if self.ctrl.epoch == epoch:              # séquence plus longue que sa borne + 3 s : coupure
                await self.ctrl.force_rx("sstv_timeout", by=owner)
        except asyncio.CancelledError:
            raise
        except Exception:                             # noqa: BLE001 : jamais une émission sans son module
            emit_event(codes.ORT_5056, logger=log, trace=True, raison="erreur inattendue pendant l'image")
            await self.ctrl.force_rx("sstv_failed", by=owner)
        reason = self.ctrl.last_cut_request or "cut"
        ok = reason == "sstv_sent" and played.is_set()
        self.sending = None
        self.last_reason = reason
        if ok:
            self.sent += 1
            log.info("SSTV : image envoyée par %s", owner)
            try:
                verdict = self.cal.slot_end()             # ALC au-dessus de zéro : alerte (et niveau baissé de 1 dB)
            except Exception:                             # noqa: BLE001 : jamais une gêne après l'émission
                verdict = {}
            if verdict.get("alert") is not None:
                self._tell(owner, {"type": "sstv_tx", "event": "alert", "alert": verdict["alert"],
                                   "alc": verdict.get("alc"), "trimmed": verdict.get("trimmed", False)})
        else:
            emit_event(codes.ORT_5056, logger=log, raison=reason)
        self._tell(owner, {"type": "sstv_tx", "event": "end", "status": "sent" if ok else "cut", "reason": reason})

    async def stop(self, client_id: str) -> dict:
        """STOP : image coupée net, retour en réception. Sans image en cours : rien (pas d'erreur)."""
        s = self.sending
        if s is not None and s["owner"] == client_id:
            await self.ctrl.force_rx("sstv_stop", by=client_id)
        return self.status(client_id)

    def forget(self, client_id: str) -> None:
        """Sortie du mode SSTV ou déconnexion : autorisation du TOT et image oubliées ; image en cours coupée."""
        self.acks.discard(client_id)
        self.images.pop(client_id, None)
        self.uploads.pop(client_id, None)
        s = self.sending
        if s is not None and s["owner"] == client_id:
            try:
                self._cut_task = asyncio.get_running_loop().create_task(self.ctrl.force_rx("sstv_off", by=client_id))
            except RuntimeError:                      # pas de boucle : la déconnexion coupe de toute façon
                pass
        self._tells.pop(client_id, None)
