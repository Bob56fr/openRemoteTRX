# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Message du service d'accès par Internet relayé aux clients (étape 669) : `hello.service_notice` et message
`service_notice` pour les opérateurs, jamais pour un visiteur ; un rappel fautif n'arrête ni le hello ni le tunnel."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_api import Client, run, station  # noqa: E402


async def _hello(st, client_id, notice, **kwargs):
    client = Client(st, client_id, **kwargs)
    client.session.service_notice = notice
    st.clients.append(client)
    await client.session.start()
    return client.of_type("hello")[0]


def test_hello_gives_the_notice_to_operators_only():
    async def scenario(fake):
        async with station(fake) as st:
            assert (await _hello(st, "phone", lambda: "Maintenance ce soir"))["service_notice"] == "Maintenance ce soir"
            assert (await _hello(st, "tablet", None))["service_notice"] is None           # sans accès par Internet
            assert (await _hello(st, "guest", lambda: "x", role="listener"))["service_notice"] is None

            def broken() -> str:
                raise RuntimeError("tunnel fermé")
            assert (await _hello(st, "car", broken))["service_notice"] is None            # hello envoyé quand même
            assert (await _hello(st, "pc", lambda: "y" * 900))["service_notice"] == "y" * 500
    run(scenario)


def test_changed_notice_is_sent_to_connected_operators_only():
    webrtc = pytest.importorskip("trxstation.gateway.api.webrtc")
    sent: dict[str, list] = {"op": [], "guest": [], "gone": []}

    def peer(name, role="operator", closed=False):
        return SimpleNamespace(role=role, closed=closed, session=SimpleNamespace(send=sent[name].append))
    manager = SimpleNamespace(peers={"op": peer("op"), "guest": peer("guest", role="listener"),
                                     "gone": peer("gone", closed=True), "new": SimpleNamespace(
                                         role="operator", closed=False, session=None)})
    webrtc.PeerManager.broadcast_service_notice(manager, "Relais redémarré")
    webrtc.PeerManager.broadcast_service_notice(manager, "")
    assert sent["op"] == [{"type": "service_notice", "text": "Relais redémarré"},
                          {"type": "service_notice", "text": ""}]
    assert sent["guest"] == [] and sent["gone"] == []


def test_tunnel_calls_back_on_change_and_survives_a_failing_callback(tmp_path):
    from trxstation.remoteaccess.identity import Identity
    from trxstation.remoteaccess.tunnel import RemoteAccess
    remote = RemoteAccess(Identity(tmp_path), relay="tunnel.example.invalid:443")
    seen: list[str] = []
    remote.on_notice = seen.append
    remote._set_notice({"texte": "Maintenance\x1b[31m dimanche"})
    remote._set_notice({"texte": "Maintenance\x1b[31m dimanche"})                  # inchangé : pas de rappel
    remote._set_notice({"texte": ""})
    assert seen == ["Maintenance[31m dimanche", ""]

    def broken(text: str) -> None:
        raise RuntimeError("client fermé")
    remote.on_notice = broken
    remote._set_notice({"texte": "Autre"})                                        # rien ne remonte au tunnel
    assert remote.notice == "Autre"
