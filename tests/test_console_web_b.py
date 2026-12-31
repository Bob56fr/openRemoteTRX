# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Console web « modèle B » en bêta (étape 650, docs/console-web-b-cahier-des-charges.md) : page à /b/ sur le même
serveur et la même session, liste de choix du menu marquée `home` par le worker, état du menu, `/api/switch` qui ferme
d'un bloc un menu en attente à sa liste et refuse sinon, commandes des menus qui ne s'interrompent pas."""
from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from trxstation.console_web import worker
from trxstation.console_web.flow import Flow
from trxstation.console_web.server import NO_STOP_METHODS, STATIC, STATIC_FILES, UI_KEYS

from test_console_web import login, make
from test_console_web_forms import FakeFlow, run_worker

ROOT = Path(__file__).resolve().parents[1]


class StateFlow(FakeFlow):
    """Faux menu dont l'état se règle (comme `Flow.state`)."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.state_value, self.cmd = "home", False

    @property
    def state(self):
        return "done" if self.done else self.state_value


def scenario(tmp_path, body):
    async def run():
        wc = make(tmp_path)
        wc.flow_factory = StateFlow
        StateFlow.made.clear()
        server = TestServer(wc.app(), host="127.0.0.1", port=wc.port)
        async with TestClient(server) as client:
            await body(wc, client)
    asyncio.run(run())


# ---------------------------------------------------------------- page

def test_the_beta_page_needs_the_same_session_and_serves_only_its_listed_files(tmp_path):
    async def body(wc, client):
        assert (await client.get("/b/")).status == 403                       # sans le cookie de la session
        await login(wc, client)
        r = await client.get("/b/")
        html = await r.text()
        assert r.status == 200 and "script-src 'self'" in r.headers["Content-Security-Policy"]
        assert '<script src="/static/b/menu.js">' in html and '<script src="/static/b/app.js">' in html
        assert "<script>" not in html and "onclick" not in html               # aucun script en ligne (CSP)
        r = await client.get("/b", allow_redirects=False)
        assert r.status == 302 and r.headers["Location"] == "/b/"
        for name in ("b/app.js", "b/menu.js", "b/app.css"):
            assert (await client.get(f"/static/{name}")).status == 200
        assert (await client.get("/static/b/index.html")).status == 404       # la page passe par /b/ seulement
        assert (await client.get("/static/b/../server.py")).status in (403, 404)
    scenario(tmp_path, body)


def test_the_old_page_links_to_the_beta_and_the_scripts_have_their_header():
    assert 'href="/b/"' in (STATIC / "index.html").read_text(encoding="utf-8")
    assert '"/b/"' in (STATIC / "login.js").read_text(encoding="utf-8")       # connexion réseau : retour à la page B
    for name in ("b/app.js", "b/menu.js", "b/app.css", "b/index.html"):
        text = (STATIC / name).read_text(encoding="utf-8")
        assert "SPDX-License-Identifier: AGPL-3.0-or-later" in text[:200]
    assert {"b/app.js", "b/menu.js", "b/app.css"} <= set(STATIC_FILES)


def test_every_text_of_the_beta_page_is_sent_and_exists_in_the_five_languages():
    used = set()
    import re
    for name in ("b/app.js", "b/menu.js"):
        used |= set(re.findall(r'ui\("([a-z0-9_.]+)"', (STATIC / name).read_text(encoding="utf-8")))
    used = {k for k in used if not k.endswith(".")}                           # « level. » + niveau : clés complètes ailleurs
    assert used and not used - set(UI_KEYS), sorted(used - set(UI_KEYS))
    for lang in ("fr", "en", "de", "es", "pt"):
        cat = json.loads((ROOT / "trxstation" / "i18n" / f"console.{lang}.json").read_text(encoding="utf-8"))
        assert not used - cat.keys(), (lang, sorted(used - cat.keys()))
        fr = json.loads((ROOT / "trxstation" / "i18n" / "console.fr.json").read_text(encoding="utf-8"))
        for key in used:
            if "{" in fr[key]:                                                  # mêmes variables dans chaque langue
                assert set(re.findall(r"\{\w+\}", cat[key])) == set(re.findall(r"\{\w+\}", fr[key])), (lang, key)


def test_the_state_tells_which_menus_cannot_be_interrupted(tmp_path):
    async def body(wc, client):
        await login(wc, client)
        data = await (await client.get("/api/state")).json()
        nostop = {it["key"] for th in data["themes"] for it in th["items"] if it["nostop"]}
        assert nostop == {"2.1", "7.1", "7.2", "7.3"}
        assert NO_STOP_METHODS == {"update", "rollback", "install_zip", "assistant"}
    scenario(tmp_path, body)


def test_menu_code_runs_under_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node absent")
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "console_b_test.js")], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


# ---------------------------------------------------------------- liste de choix du menu (worker)

def form(choices, extra=(), **kw):
    return {"type": "form", "kind": "choice", "choices": [list(c) for c in choices], "extra": [list(p) for p in extra], **kw}


def test_mark_home_takes_the_first_choice_list_that_offers_a_way_out():
    memo: dict = {}
    first = form([("1", "Ajouter"), ("2", "Supprimer")], [("", "retour")])
    first["prompt"] = "Choix (Entrée = retour) :"
    worker.mark_home(first, memo)
    assert first["home"] is True and memo["values"] == ["1", "2"]
    again = form([("1", "Ajouter"), ("2", "Supprimer"), ("3", "Pseudo")], [("", "retour")],   # choix ajouté selon l'état
                 prompt="Choix (Entrée = retour) :")
    worker.mark_home(again, memo)
    assert again["home"] is True
    inner = form([("1", "PC"), ("2", "S25"), ("3", "tablette"), ("4", "portable")], [("", "retour")],
                 prompt="Quel compte ? (Entrée = retour) :")                       # même numéros, autre question
    worker.mark_home(inner, memo)
    assert "home" not in inner
    same_prompt = form([("1", "PC"), ("2", "S25"), ("3", "tablette")], prompt="Choix (Entrée = retour) :")
    worker.mark_home(same_prompt, memo)                                            # mêmes numéros, autres libellés
    assert "home" not in same_prompt


def test_mark_home_never_marks_a_list_without_exit_a_tool_question_or_another_kind():
    memo: dict = {}
    for f in (form([("1", "Rapide"), ("2", "Complet")]),                     # aucune sortie : question ordinaire
              form([("1", "A")], [("", "retour")], tool=True),                # question d'un outil (trx-setup)
              {"type": "form", "kind": "yesno", "choices": [], "extra": [["", "non"]]}):
        worker.mark_home(f, memo)
        assert "home" not in f
    assert memo == {}
    q_list = form([("1", "Charger"), ("q", "Retour")])
    worker.mark_home(q_list, memo)
    assert q_list["home"] is True


def test_the_real_worker_marks_the_visitors_menu_list(tmp_path):
    events, errors = run_worker(tmp_path, "4.2", ["1", "3", "n", "", "", "", ""])
    forms = [e for e in events if e["type"] == "form"]
    homes = [f for f in forms if f.get("home")]
    assert homes, errors
    assert homes[0]["choices"][0][0] == "1" and len(homes[0]["choices"]) >= 5
    assert any(not f.get("home") for f in forms)                              # les questions du réglage, elles, non
    assert events[-1]["type"] == "done"


# ---------------------------------------------------------------- état du menu (Flow)

def test_flow_state_follows_questions_commands_and_the_end(tmp_path):
    f = Flow("4.3", "Comptes", tmp_path / "station.toml", lambda e: None)
    assert f.state == "running"
    f.asking = {"type": "form", "kind": "choice", "home": True}
    assert f.state == "home" and f.summary()["state"] == "home"
    f.cmd = True                                                               # question d'un outil pendant une commande
    assert f.state == "asking"
    f.cmd, f.asking = False, {"type": "form", "kind": "yesno"}
    assert f.state == "asking"
    f.asking = None
    assert f.state == "running"
    f.done = True
    assert f.state == "done" and f.summary()["cmd"] is False


# ---------------------------------------------------------------- /api/switch

def test_switch_opens_then_closes_a_menu_waiting_at_its_list_without_asking(tmp_path):
    async def body(wc, client):
        origin = await login(wc, client)
        assert (await client.post("/api/switch", json={"key": "4.3"})).status == 403            # sans Origin
        assert (await client.post("/api/switch", json={"key": "9.9"}, headers=origin)).status == 400
        r = await client.post("/api/switch", json={"key": "4.3"}, headers=origin)
        assert r.status == 200 and (await r.json()) == {"ok": True, "mode": "form", "left": None}
        first = StateFlow.made[-1]
        r = await client.post("/api/switch", json={"key": "4.3"}, headers=origin)
        assert (await r.json())["same"] is True and len(StateFlow.made) == 1    # déjà ouvert : rien de relancé
        r = await client.post("/api/switch", json={"key": "3.3"}, headers=origin)
        assert r.status == 200 and (await r.json())["left"] == "4.3"
        assert first.stopped and StateFlow.made[-1].key == "3.3" and wc.flow is StateFlow.made[-1]
        r = await client.post("/api/switch", json={"key": "1.3"}, headers=origin)               # tableau de bord
        assert (await r.json())["mode"] == "dashboard" and not StateFlow.made[-1].stopped
    scenario(tmp_path, body)


def test_switch_refuses_while_a_question_waits_or_a_command_runs_unless_confirmed(tmp_path):
    async def body(wc, client):
        origin = await login(wc, client)
        await client.post("/api/switch", json={"key": "4.3"}, headers=origin)
        flow = StateFlow.made[-1]
        for state in ("asking", "running"):
            flow.state_value = state
            r = await client.post("/api/switch", json={"key": "3.3"}, headers=origin)
            assert r.status == 409
            assert await r.json() == {"ok": False, "busy": "flow", "key": "4.3", "state": state, "nostop": False}
            assert not flow.stopped and wc.flow is flow
        r = await client.post("/api/switch", json={"key": "3.3", "force": True}, headers=origin)   # confirmé
        assert r.status == 200 and flow.stopped and wc.flow.key == "3.3"
    scenario(tmp_path, body)


def test_switch_never_stops_a_running_update_or_installation(tmp_path):
    async def body(wc, client):
        origin = await login(wc, client)
        for key in ("7.1", "2.1"):
            if wc.flow is not None:
                wc.flow.done = True
            await client.post("/api/switch", json={"key": key}, headers=origin)
            flow = StateFlow.made[-1]
            flow.state_value, flow.cmd = "running", True
            r = await client.post("/api/switch", json={"key": "6.1", "force": True}, headers=origin)
            assert r.status == 409 and (await r.json())["nostop"] is True
            assert not flow.stopped and wc.flow is flow
            flow.state_value = "asking"                                        # question de trx-setup pendant la commande
            r = await client.post("/api/switch", json={"key": "6.1", "force": True}, headers=origin)
            assert r.status == 409 and (await r.json())["nostop"] is True and not flow.stopped
        flow.cmd = False                                                       # entre deux commandes : arrêt permis
        r = await client.post("/api/switch", json={"key": "6.1", "force": True}, headers=origin)
        assert r.status == 200 and flow.stopped
    scenario(tmp_path, body)


def test_a_menu_closed_for_another_no_longer_talks_to_the_pages(tmp_path):
    async def body(wc, client):
        origin = await login(wc, client)
        seen: list = []
        wc.on_flow_event = seen.append                                         # lu par le menu à chaque message
        await client.post("/api/switch", json={"key": "4.3"}, headers=origin)
        old = StateFlow.made[-1]
        old.on_event({"type": "say", "text": "avant"})
        await client.post("/api/switch", json={"key": "3.3"}, headers=origin)
        old.on_event({"type": "done", "code": 0})                              # fin tardive de l'ancien menu
        StateFlow.made[-1].on_event({"type": "say", "text": "nouveau"})
        assert [e.get("text", e["type"]) for e in seen] == ["avant", "nouveau"]
    scenario(tmp_path, body)


def test_switch_waits_for_the_text_console_busy_in_the_terminal(tmp_path):
    async def body(wc, client):
        origin = await login(wc, client)
        wc.ensure_terminal()                                                   # console du terminal, pas à son menu
        r = await client.post("/api/switch", json={"key": "4.3"}, headers=origin)
        assert r.status == 409 and (await r.json())["busy"] is True and not StateFlow.made
    scenario(tmp_path, body)


# ---------------------------------------------------------------- lot B2 (étape 654) : terminal, 6.5 direct

def test_switch_to_the_terminal_closes_the_menu_at_its_list_then_types_the_number(tmp_path):
    async def body(wc, client):
        from trxstation.console_web.terminal import IDLE_MARK
        origin = await login(wc, client)
        await client.post("/api/switch", json={"key": "4.3"}, headers=origin)
        flow = StateFlow.made[-1]
        flow.state_value = "asking"                                            # question en attente : on demande
        r = await client.post("/api/switch", json={"key": "4.3", "terminal": True}, headers=origin)
        assert r.status == 409 and (await r.json())["state"] == "asking" and not flow.stopped
        flow.state_value = "home"
        wc.ensure_terminal()
        wc.on_output("menu…" + IDLE_MARK)                                       # console texte à son menu
        r = await client.post("/api/switch", json={"key": "4.3", "terminal": True}, headers=origin)
        assert r.status == 200 and await r.json() == {"ok": True, "mode": "terminal", "full": False, "left": "4.3"}
        assert flow.stopped and wc.terminal.written == ["4.3\r"] and wc.idle is False
        r = await client.post("/api/switch", json={"key": "3.3"}, headers=origin)   # console texte occupée
        assert r.status == 409 and (await r.json())["busy"] is True
        wc.on_output(IDLE_MARK)
        r = await client.post("/api/switch", json={"key": "1.3", "terminal": True}, headers=origin)
        assert (await r.json())["full"] is True and wc.terminal.written[-1] == "1.3\r"   # tableau de bord plein écran
    scenario(tmp_path, body)


def test_switch_terminal_types_nothing_while_the_text_console_is_not_at_its_menu(tmp_path):
    async def body(wc, client):
        origin = await login(wc, client)
        r = await client.post("/api/switch", json={"key": "3.3", "terminal": True}, headers=origin)
        assert r.status == 409 and (await r.json())["busy"] is True
        assert wc.terminal.written == [] and not StateFlow.made
    scenario(tmp_path, body)


def test_switch_opens_the_real_menu_6_5_only_when_asked_directly(tmp_path):
    async def body(wc, client):
        origin = await login(wc, client)
        r = await client.post("/api/switch", json={"key": "6.5"}, headers=origin)
        assert (await r.json())["mode"] == "monitoring" and not StateFlow.made
        r = await client.post("/api/switch", json={"key": "6.5", "direct": True}, headers=origin)
        assert (await r.json())["mode"] == "form" and StateFlow.made[-1].key == "6.5"
    scenario(tmp_path, body)
