# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Arrêt du PC de la station depuis l'application (étape 429, demande et décisions de l'utilisateur du 2026-11-30 :
administrateurs seulement, application seule, réveil déjà réussi exigé côté téléphone).

La passerelle (compte `trx`) n'a pas le droit d'éteindre l'ordinateur : elle VÉRIFIE puis dépose une demande
(`host-poweroff-request.json` dans le dossier d'état) ; le SUPERVISEUR (root sous Debian) la revérifie et lance
l'arrêt du menu 1.5 (`trxstation/host_power.py` : terminaux prévenus, station arrêtée, alerte ORT-8032, système arrêté).
Vérifié ici, refus sinon :
  * carte réseau FILAIRE de la station avec Wake-on-LAN armé (sinon plus moyen de la rallumer à distance) ;
  * aucune émission (station, micro du poste) ;
  * TRX éteint, ou absent de l'USB ; allumé : éteint d'abord par la station si `[power]` est en service (relu
    éteint), sinon refus.
Rien ici ne peut déclencher une émission : il ne fait que couper.
"""
from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from pathlib import Path

from ..ports import port_present
from .safety import Refused

log = logging.getLogger(__name__)
REQUEST_FILE = "host-poweroff-request.json"     # même nom que supervisor/hostreq.py (test)


class HostShutdown:
    def __init__(self, cfg, link, ctrl, wol, power=None, *, wall: Callable[[], float] = time.time,
                 present: Callable[[str], bool] = port_present) -> None:
        self.cfg, self.link, self.ctrl, self.wol, self.power = cfg, link, ctrl, wol, power
        self.wall, self.present = wall, present
        self.path = Path(cfg.supervisor.state_dir) / REQUEST_FILE

    def is_admin(self, client_id: str) -> bool:
        return any(c.id == client_id and c.admin is True for c in self.cfg.clients)

    def _rig_absent(self) -> bool:
        port = getattr(self.cfg.rig, "port", "") or ""
        try:
            return bool(port) and not self.present(port)
        except Exception:
            return False

    def _check_tx(self) -> None:
        snap = self.ctrl.snapshot()
        if snap.state != "RX" or snap.local_tx or self.link.state.ptt is True:
            raise Refused("tx_active", "émission en cours : arrêt du PC refusé")

    async def request(self, by: str) -> dict:
        """Vérifie, éteint le TRX si besoin, dépose la demande ; Refused (motif stable) sinon."""
        if not self.is_admin(by):
            raise Refused("host_not_admin", "réservé aux comptes administrateurs de la station")
        reason = self.wol.ready_for_shutdown() if self.wol is not None else "host_wol_unknown"
        if reason:
            raise Refused(reason, "la station ne pourrait pas être rallumée par Wake-on-LAN")
        self._check_tx()
        state = self.link.state
        if self._rig_absent():
            rig = "absent"
        elif state.power == "off":
            rig = "off"
        elif self.power is not None and self.power.available and state.connected:
            await self.power.power_off(by, how="host_shutdown")        # Refused : refus habituel de l'extinction
            if self.link.state.power != "off":
                raise Refused("host_rig_on", "le TRX n'est pas relu éteint")
            rig = "switched_off"
        else:
            raise Refused("host_rig_on", "TRX allumé : l'éteindre d'abord (ou le débrancher de l'USB)")
        self._check_tx()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"at": self.wall(), "by": by, "rig": rig}), encoding="utf-8")
        except OSError as exc:
            raise Refused("host_request_failed", f"demande impossible à déposer ({exc})") from exc
        return {"rig": rig}
