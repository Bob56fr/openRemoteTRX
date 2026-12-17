#!/bin/bash -e
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
# Côté pi-gen (hors chroot) : le paquet Debian de la station (posé dans files/ par scripts/build_pi_image.py) entre
# dans l'image, pour 01-run-chroot.sh.
install -d -m 0700 "${ROOTFS_DIR}/tmp/trx-paquet"
install -m 0644 files/trx-remote-debian-*.zip "${ROOTFS_DIR}/tmp/trx-paquet/"
