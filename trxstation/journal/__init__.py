# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Journal de trafic (cahier docs/journal-trafic-cahier-des-charges.md, contrat docs/protocole-journal.md).

Lot J0 (étape 480) : calculs PURS seulement (modèle d'un QSO, ADIF, locator, QSO probables, schéma SQLite), sans
réseau, sans fichier, sans droit sur le poste. Le module du bus « journal » (lot J1) les utilise ; les vecteurs
tests/protocol/journal_vectors.json fixent les mêmes résultats pour l'application et la page.
"""
