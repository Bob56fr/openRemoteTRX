#!/bin/bash -e
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
# Étape pi-gen d'openRemoteTRX (image Raspberry Pi, lot E5a, étape 568) : part du système de stage2 (Lite).
if [ ! -d "${ROOTFS_DIR}" ]; then
  copy_previous
fi
