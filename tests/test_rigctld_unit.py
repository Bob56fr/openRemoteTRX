# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Arrêt de rigctld borné (étape 430) : TRX éteint ou débranché, rigctld mettait jusqu'à 90 s (délai par défaut de
systemd) à s'arrêter et retardait l'arrêt du PC ; la passerelle, qui renvoie le poste en réception, s'arrête AVANT lui."""
from __future__ import annotations

import configparser
from pathlib import Path

SYSTEMD = Path(__file__).resolve().parents[1] / "systemd"


def unit(name: str) -> configparser.ConfigParser:
    cp = configparser.ConfigParser(strict=False, interpolation=None)
    cp.optionxform = str
    cp.read(SYSTEMD / name, encoding="utf-8")
    return cp


def test_rigctld_is_stopped_within_a_few_seconds():
    service = unit("rigctld.service")["Service"]
    assert int(service["TimeoutStopSec"]) <= 10
    assert service.get("KillSignal", "SIGTERM") == "SIGTERM"


def test_the_gateway_stops_before_rigctld_to_send_t0_first():
    after = unit("trx-gateway.service")["Unit"]["After"].split()
    assert "rigctld.service" in after          # ordre inverse à l'arrêt : passerelle arrêtée en premier
