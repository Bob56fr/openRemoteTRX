# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""trxstation : côté Raspberry Pi du système de pilotage à distance d'un TRX."""
import os as _os

# Calcul numérique sur UN fil par programme (étape 531) : OpenBLAS (numpy) lance sinon un fil par cœur pour un
# produit de matrices, fils qui attendent en tournant à vide ; sur minix-bzh (8 cœurs), l'alignement de la référence
# du mode A a ainsi occupé tout le processeur (bridage du SDR, diffusion arrêtée). Fixé AVANT tout import de numpy ;
# une valeur déjà donnée par l'environnement est gardée.
for _var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "BLIS_NUM_THREADS"):
    _os.environ.setdefault(_var, "1")
del _var
__version__ = "0.442.0"
