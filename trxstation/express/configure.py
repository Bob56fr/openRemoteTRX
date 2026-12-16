# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Configuration écrite par l'installation express (lot E1a, étape 558 ; cahier § 5.3, § 5.4).

Ne remplit QUE le poste, le son et les bandes d'une configuration (neuve ou de départ) : réseau, certificat et compte
sont faits par l'appelant avec les fonctions de l'assistant. Les sécurités d'émission gardent leurs valeurs par
défaut (TOT 90 s, contrôle des bandes en service).
"""
from __future__ import annotations

from ..config import Band, Config
from . import default_bands
from .detect import SAFE_CONF, Found


def apply(cfg: Config, found: Found) -> Config:
    """Poste, son et bandes de l'installation express dans `cfg` (modifiée et rendue)."""
    from ..usbports import identity
    rig = cfg.rig
    rig.model = found.rig.model
    rig.port, rig.speed = found.port.device, found.speed
    rig.ptt_type, rig.ptt_port = "RIG", ""
    rig.extra_conf = list(SAFE_CONF)                      # RTS et DTR au repos, comme pendant la détection
    express = found.rig.express
    rig.tx_modes = list(express.tx_modes) if express is not None else []
    rig.max_power_w = express.max_power_w if express is not None else 0
    ident = found.port.usb or identity(found.port.device)
    rig.port_usb = str(ident) if ident is not None else ""
    rig.ptt_port_usb = ""
    cfg.audio.capture_device, cfg.audio.playback_device = found.capture, found.playback
    cfg.bands = [Band(b.name, b.low_mhz, b.high_mhz) for b in default_bands()]   # largeurs entières (cahier § 5.4 :
                                                          # le poste impose ses limites, pas la station)
    cfg.safety.enforce_bands = True
    return cfg
