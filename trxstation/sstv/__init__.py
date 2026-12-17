# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""SSTV (docs/sstv-cahier-des-charges.md). Lot SS1a : réception sur la station.

- `modes` : table des modes (DONNÉES : parties de ligne, couleurs, VIS, taille) ;
- `encoder` : image -> son (essais et banc ; émission au lot SS2) ;
- `decoder` : son -> images, au fil de l'eau (VIS, synchronisation des lignes, correction de pente) ;
- `gallery` : images gardées sur la station (100 au plus) ;
- `service` : usage du bus de canaux (`trxstation/channels`), veille, règles de fin d'image ;
- `bench` : `python -m trxstation.sstv.bench` (fichiers WAV).
Réception seule dans ce lot : rien ici ne touche au poste ni au PTT.
"""
