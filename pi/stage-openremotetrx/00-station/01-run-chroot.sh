#!/bin/bash -e
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
# Dans le chroot de l'image : installation de la station par son install.sh, en mode image (aucune question, rien
# démarré ; premier démarrage et page d'installation activés). Le poste n'est jamais touché ici.
cd /tmp/trx-paquet
unzip -q trx-remote-debian-*.zip
cd trx-remote-debian-*/
bash install.sh --image
cd /
rm -rf /tmp/trx-paquet
