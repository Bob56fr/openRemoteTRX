# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Accès par Internet sans réglage de la box (lot R1b, docs/relais-acces-cahier-des-charges.md).

La station ouvre un tunnel SORTANT vers le relais d'accès de rf-diy.com (`protocol.py`, contrat
docs/protocole-acces.md). Le relais ne déchiffre jamais les connexions des clients : elles arrivent telles quelles
sur un site TLS local réservé au tunnel (`gateway.py`), avec le certificat de la station (`identity.py`). Le tunnel
ne touche jamais au poste ni au PTT : il transporte seulement la signalisation de la page (fichiers, /config,
/offer) ; le son et les commandes passent ensuite par WebRTC, avec les mêmes sécurités que tout client.
"""
