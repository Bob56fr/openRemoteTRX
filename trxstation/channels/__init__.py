# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Bus de canaux (docs/canaux-cahier-des-charges.md, lot MC1).

Un USAGE (écoute, FT8, SSTV, enregistrement…) demande un CANAL à une SOURCE (le poste `rig`, plus tard un SDR) et
reçoit des trames horodatées (`Frame`), sans savoir d'où vient le son. Réception seule : rien ici ne touche au PTT.

- `frames` : la trame (champs du § 5.1, figés) et son format `ORS2` entre processus (§ 5.3) ;
- `bus` : demandes, abonnements, états des canaux (§ 4) ;
- `rig` : la source du poste (son de la carte, horodaté, drapeau `tx`) ;
- `resample` : passage de 48 kHz aux cadences de sortie.
"""
from __future__ import annotations

from .bus import ChannelBus, ChannelRequest, Subscription
from .frames import Frame

__all__ = ["ChannelBus", "ChannelRequest", "Frame", "Subscription"]
