# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""FT8 décodé par la station (docs/ft8-cahier-des-charges.md).

Lot W1a : moteur de décodage seul, sans aucune voie d'émission ni lien avec la passerelle.
  - `decoders` : lancement de trx-ft8-decode (ft8_lib, MIT, livré avec la station) ou de jt9 (WSJT-X, s'il est
    installé) sur un créneau de 15 s en WAV, lecture de leur sortie ;
  - `signal`   : créneaux UTC, son à 12 kHz, WAV, rapport signal / bruit estimé (ft8_lib n'en calcule pas) ;
  - `bench`    : banc de mesure (`python -m trxstation.ft8.bench`) : fichiers d'essai à SNR connu, comparaison des
    décodeurs (sensibilité, temps de calcul), enregistrement de créneaux réels depuis une carte son libre.
"""
