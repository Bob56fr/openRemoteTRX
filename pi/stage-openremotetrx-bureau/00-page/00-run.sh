#!/bin/bash -e
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
# Ouverture automatique de la page d'installation dans le navigateur du Pi, à l'ouverture de session, tant que la
# station n'est pas configurée (image avec bureau, étape 569).
install -m 0755 files/openremotetrx-page-installation "${ROOTFS_DIR}/usr/local/bin/"
install -D -m 0644 files/openremotetrx-installation.desktop "${ROOTFS_DIR}/etc/xdg/autostart/openremotetrx-installation.desktop"
