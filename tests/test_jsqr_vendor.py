# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""jsQR livré avec la page (étape 425) : copie intacte du paquet npm, licence jointe, et lecture réelle d'une
invitation de groupe dans une image de QR code fabriquée comme celle du menu 5.3 (segno)."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "trxstation" / "gateway" / "api" / "static" / "vendor"
JSQR_SHA256 = "bc40c8a15196236b2314db0856f72ca0b49980cd5413b8c852a7349f5fee0859"   # dist/jsQR.js de jsqr-1.4.0.tgz


def test_jsqr_is_the_unmodified_npm_file_with_its_licence():
    text = (VENDOR / "jsqr.js").read_bytes()
    head, _, body = text.partition(b"(function webpackUniversalModuleDefinition")
    assert b"SPDX-License-Identifier: Apache-2.0" in head
    assert hashlib.sha256(b"(function webpackUniversalModuleDefinition" + body).hexdigest() == JSQR_SHA256
    assert "Apache License" in (VENDOR / "jsqr-LICENSE.txt").read_text(encoding="utf-8")
    for word in (b"XMLHttpRequest", b"fetch(", b"WebSocket", b"eval("):     # aucun serveur contacté, rien d'exécuté
        assert word not in body


def test_jsqr_reads_a_group_invitation_qr_code():
    segno = pytest.importorskip("segno")
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node absent")
    url = "https://relay.rf-diy.com/i#eyJ2IjoxLCJyIjoiaHR0cHM6Ly9yZWxheS5yZi1kaXkuY29tIiwiZyI6ImFiYyIsImUiOjE3OTUwMDAwMDB9"
    matrix = segno.make(url, error="m", micro=False).matrix
    scale, border = 6, 4
    size = (len(matrix) + 2 * border) * scale
    rgba = bytearray([255] * size * size * 4)
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                for dy in range(scale):
                    for dx in range(scale):
                        i = (((y + border) * scale + dy) * size + (x + border) * scale + dx) * 4
                        rgba[i:i + 3] = b"\0\0\0"
    script = ("const jsQR = require(" + json.dumps(str(VENDOR / "jsqr.js")) + ");"
              "const data = Uint8ClampedArray.from(require('fs').readFileSync(0));"
              f"const r = jsQR(data, {size}, {size}); process.stdout.write(r ? r.data : '');")
    done = subprocess.run([node, "-e", script], input=bytes(rgba), capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert done.stdout.decode("utf-8") == url
