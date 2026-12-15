# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""État de la station AVANT authentification (modèle B de la page, lot F1, docs/page-modele-b-cahier-des-charges.md
§ 6.1.1) : GET /public-status ne dit que la version et l'état du poste ; 404 quand [network] public_status = false."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from aiohttp.test_utils import TestClient, TestServer

from trxstation import config as cfgmod
from trxstation.gateway.api.server import make_app, public_rig


def fetch(public_status):
    async def scenario():
        app = make_app(None, None, web_client=False, public_status=public_status)   # aucune session n'est ouverte ici
        async with TestClient(TestServer(app)) as http:
            r = await http.get("/public-status")
            return r.status, await r.json(), dict(r.headers)
    return asyncio.run(scenario())


def rig(**kw):
    return SimpleNamespace(**{"connected": True, "frequency_hz": 7074000, "power": None, "mode": "USB", "ptt": True, **kw})


def test_only_the_version_and_the_rig_state_are_published():
    status, body, headers = fetch(lambda: {"version": "0.387.0", "rig": rig(power="on")})
    assert status == 200 and body == {"version": "0.387.0", "rig": "on"}      # ni fréquence, ni mode, ni émission
    assert headers["Cache-Control"] == "no-store" and headers["X-Content-Type-Options"] == "nosniff"


def test_disabled_by_the_station_answers_404():
    status, body, _ = fetch(None)
    assert status == 404 and body == {"error": "disabled"}


def test_an_internal_error_never_leaks():
    def boom():
        raise RuntimeError("chemin secret /home/station")
    status, body, _ = fetch(boom)
    assert status == 200 and body == {"version": "", "rig": "unknown"}


def test_rig_state_mapping():
    assert public_rig(rig(power="off")) == "off"
    assert public_rig(rig(power="on")) == "on"
    assert public_rig(rig(power=None)) == "on"                                # poste sans « get Power Stat » qui répond
    assert public_rig(rig(power=None, frequency_hz=None)) == "unknown"
    assert public_rig(rig(power=None, connected=False)) == "unknown"
    assert public_rig(None) == "unknown"


def test_setting_defaults_to_true_and_is_written_back():
    cfg = cfgmod.Config()
    assert cfg.network.public_status is True
    assert "public_status = true" in cfgmod.render_toml(cfg)
