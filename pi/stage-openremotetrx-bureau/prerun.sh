#!/bin/bash -e
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
# Étape pi-gen de l'image AVEC BUREAU (étape 569) : part de stage4 (bureau de Raspberry Pi OS), lui-même construit sur
# l'image Lite d'openRemoteTRX (station déjà installée, icône openRemoteTRX Console comprise).
if [ ! -d "${ROOTFS_DIR}" ]; then
  copy_previous
fi
