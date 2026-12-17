# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Menus en formulaires (étape 235) : questions reconnues, menu joué sans terminal par le worker, commandes et sudo
(mot de passe jamais montré ni gardé ailleurs qu'en mémoire), serveur (un menu à la fois, mot de passe de la
session redonné sans le redemander, oublié à la fermeture)."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time

from aiohttp.test_utils import TestClient, TestServer

from trxstation.console_web import worker
from trxstation.console_web.server import TERMINAL_MENUS
from trxstation.console_web.worker import Channel, Inbox, WebRunner, classify

from trxstation.console_web.terminal import IDLE_MARK

from test_console_web import FakeTerminal, login, make


# ---------------------------------------------------------------- questions reconnues

def test_choices_come_from_the_lines_said_just_before_or_from_the_prompt():
    form = classify("Choix (r = retour) : ", [(1, "Titre"), (2, "  1) Démarrer\n  2) Arrêter")], None)
    assert form["kind"] == "choice" and form["choices"] == [["1", "Démarrer"], ["2", "Arrêter"]]
    assert form["hide"] == [2] and form["extra"] == [["r", "retour"]]
    form = classify("\n  1) Réglages\n  2) Créer\nChoix (Entrée = retour) : ", [], None)
    assert form["choices"] == [["1", "Réglages"], ["2", "Créer"]] and form["extra"] == [["", "retour"]]
    form = classify("Nom ? ", [(4, "Titre\n  a) x\n  b) y")], None)
    assert form["rewrite"] == [[4, "Titre"]] and [c[0] for c in form["choices"]] == ["a", "b"]
    form = classify("Adresse du serveur : ", [(5, "Une phrase sans choix.")], None)
    assert form["kind"] == "text" and form["choices"] == []


def test_the_menu_tells_the_nature_of_its_question():
    form = classify("TOT (30 à 120, Entrée = 90) : ", [(1, "  1) x")], {"kind": "int", "low": 30, "high": 120,
                                                                         "current": 90})
    assert form["kind"] == "int" and form["low"] == 30 and form["choices"] == [] and form["extra"] == []
    form = classify("Tape EFFACER (Entrée = non) : ", [], {"kind": "word", "word": "EFFACER"})
    assert form["kind"] == "word" and form["word"] == "EFFACER" and form["extra"] == []


def test_console_helpers_set_the_hint_and_the_terminal_ignores_it(tmp_path):
    from trxstation.console import Console
    seen = []

    def ask(prompt):
        seen.append(con.hint)
        return ""
    con = Console(tmp_path / "station.toml", ask=ask, say=lambda _t: None)
    con._ask_int("TOT", 90, 30, 120)
    con.yes("Sûr ?", False)
    con._ask_new_password("bob")
    con.pause()
    kinds = [h["kind"] for h in seen]
    assert kinds == ["int", "yesno", "password", "pause"] and seen[0]["high"] == 120 and seen[1]["default"] is False


# ---------------------------------------------------------------- worker (vrai processus)

def run_worker(tmp_path, key, answers, timeout=60):
    from trxstation.config import render_toml
    from trxstation.setup_wizard import dummy_config
    cfg = dummy_config()
    cfg.supervisor.state_dir = str(tmp_path / "etat")
    path = tmp_path / "station.toml"
    path.write_text(render_toml(cfg), encoding="utf-8")
    env = dict(os.environ, APPDATA=str(tmp_path / "appdata"), HOME=str(tmp_path / "home"), PYTHONIOENCODING="utf-8")
    proc = subprocess.Popen([sys.executable, "-m", "trxstation.console_web.worker", "--config", str(path), "--key", key],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    events, pending = [], list(answers)
    deadline = time.monotonic() + timeout
    for line in proc.stdout:
        ev = json.loads(line)
        events.append(ev)
        if ev["type"] == "form":
            proc.stdin.write((json.dumps({"type": "answer", "value": pending.pop(0) if pending else ""}) + "\n").encode())
            proc.stdin.flush()
        if ev["type"] == "done" or time.monotonic() > deadline:
            break
    proc.stdin.close()
    proc.wait(timeout=20)
    return events, proc.stderr.read().decode("utf-8", "replace")


def test_worker_plays_the_language_menu_without_a_terminal(tmp_path):
    events, errors = run_worker(tmp_path, "0", ["2", "3"])
    forms = [e for e in events if e["type"] == "form"]
    assert [f["kind"] for f in forms] == ["choice", "choice"] and len(forms[0]["choices"]) == 5
    assert events[-1] == {"type": "done", "code": 0, "id": events[-1]["id"]}
    assert "Fatal" not in errors and "Traceback" not in errors                      # fin nette (os._exit)
    prefs = next((tmp_path / "appdata").rglob("console.json"), None) or next((tmp_path / "home").rglob("console.json"))
    assert json.loads(prefs.read_text(encoding="utf-8")) == {"lang": "en", "level": "expert"}


def test_worker_plays_a_settings_menu_with_numbers_and_yes_no(tmp_path):
    events, _ = run_worker(tmp_path, "4.2", ["1", "3", "n", "", "", "", ""])
    kinds = [e["kind"] for e in events if e["type"] == "form"]
    assert kinds[:3] == ["choice", "int", "yesno"] and events[-1]["type"] == "done"


def test_a_refusal_is_marked_and_the_pseudo_equal_to_the_login_is_refused_at_its_question(tmp_path):
    # 4.2 > 2 (créer) : identifiant « essai », pseudo « ESSAI » refusé TOUT DE SUITE (avant le mot de passe), redemandé,
    # puis « - » = abandon. Le refus arrive marqué « bad » (rouge dans la page).
    events, errors = run_worker(tmp_path, "4.2", ["2", "essai", "ESSAI", "-", ""])
    forms = [e for e in events if e["type"] == "form"]
    assert not any(f["kind"] == "password" for f in forms), "mot de passe demandé avant le refus du pseudo"
    refused = [e for e in events if e["type"] == "say" and e.get("tone") == "bad"]
    assert len(refused) == 1 and "pseudo" in refused[0]["text"].lower() and events[-1]["type"] == "done"
    assert not any(e.get("tone") for e in events if e["type"] == "say" and e is not refused[0])


def test_after_an_installation_the_page_never_says_to_press_q(tmp_path, monkeypatch):
    from trxstation.console import Console
    con = Console(tmp_path / "station.toml", ask=lambda p: "", say=lambda s: None, lang="fr")
    monkeypatch.delenv("TRX_CONSOLE_PAGE", raising=False)
    assert "(q)" in con.t(con.reopen_key("install_zip.14"), version="1.2.3")       # console texte : inchangé
    for page, word in (("network", "F5"), ("local", "trx-console --web")):
        monkeypatch.setenv("TRX_CONSOLE_PAGE", page)
        for key, fields in (("update.18", {"version": "1"}), ("install_zip.14", {"version": "1"}),
                            ("rollback.4", {"previous": "1"})):
            text = con.t(con.reopen_key(key), **fields)
            assert "(q)" not in text and word in text and "{" not in text


# ---------------------------------------------------------------- questions des outils (étape 236, W3b)

def test_a_tool_question_becomes_a_form_and_its_prompt_is_not_repeated():
    from trxstation import formhint
    channel = Collect()
    runner = WebRunner(channel)
    stream = worker.ToolStream(runner)
    hint = {"kind": "choice", "prompt": "Port CAT", "echo": "Choix [1] : ",
            "choices": [["1", "/dev/ttyUSB0"], ["m", "Saisir à la main"]], "evil": "x"}
    line = formhint.MARK + json.dumps(hint) + "\n"
    whole = "Avant\n" + line + "Choix [1] : "
    for i in range(0, len(whole), 3):                 # coupé n'importe où, la marque comprise
        stream.feed(whole[i:i + 3])
    stream.feed("", final=True)
    out = "".join(m["data"] for m in channel.messages if m["type"] == "out")
    forms = [m for m in channel.messages if m["type"] == "form"]
    assert out == "Avant\n" and len(forms) == 1 and runner.tool_asking
    f = forms[0]
    assert f["tool"] and f["kind"] == "choice" and f["choices"][0] == ["1", "/dev/ttyUSB0"] and "evil" not in f


def test_the_answer_to_a_tool_question_goes_to_the_tool_not_to_the_menu():
    runner = WebRunner(Collect())
    fed = []
    runner.feed = fed.append
    inbox = Inbox(iter([json.dumps({"type": "answer", "value": "2"}), json.dumps({"type": "answer", "value": "x"})]), runner)
    runner.tool_asking = True
    inbox.run()
    assert fed == ["2\n"] and inbox.answers.get() == "x"


def test_the_wizard_announces_its_questions_only_to_the_page(monkeypatch, capsys):
    from trxstation import formhint, setup_wizard
    answers = iter(["2", "o"])
    monkeypatch.setattr("builtins.input", lambda prompt="": (print(prompt, end=""), next(answers))[1])
    monkeypatch.delenv(formhint.ENV, raising=False)
    assert setup_wizard.choose("Port", [("a", "A"), ("b", "B")]) == "b"
    assert formhint.MARK not in capsys.readouterr().out
    answers = iter(["2", "o", "7"])
    monkeypatch.setenv(formhint.ENV, "1")
    assert setup_wizard.choose("Port", [("a", "A"), ("b", "B")]) == "b"
    assert setup_wizard.ask_yes_no("Sûr", False) is True
    assert setup_wizard.ask_number("Watts", 5, 0, 10) == 7
    out = capsys.readouterr().out
    hints = [json.loads(part.split("\n", 1)[0]) for part in out.split(formhint.MARK)[1:]]   # invite sans fin de ligne avant
    assert [h["kind"] for h in hints] == ["choice", "yesno", "int"]
    assert hints[0]["choices"] == [["1", "A"], ["2", "B"], ["m", "Saisir à la main"]] and "1) A" not in out
    assert hints[2]["low"] == 0 and hints[2]["high"] == 10 and hints[2]["current"] == 5


def test_worker_plays_a_wizard_part_with_forms(tmp_path):
    from trxstation import config as cfgmod
    # 3.3 = trx-setup --partie emission : puissance 50 W, TOT gardé, station NON démarrée
    events, errors = run_worker(tmp_path, "3.3", ["50", "", "n"])
    tool = [e for e in events if e["type"] == "form" and e.get("tool")]
    assert [f["kind"] for f in tool] == ["int", "int"] and tool[0]["high"] == 2000
    out = "".join(e["data"] for e in events if e["type"] == "out")
    assert "(de 0 à 2000)" not in out and "\x1e" not in out              # invites remplacées par les formulaires
    assert cfgmod.load(tmp_path / "station.toml").rig.max_power_w == 50
    runs = [e["cmd"] for e in events if e["type"] == "run"]           # « n » : station PAS démarrée (rien d'autre)
    assert len(runs) == 1 and runs[0].endswith("--partie emission")


def test_every_key_that_colours_a_message_exists():
    from trxstation.i18n import catalog
    fr = catalog("fr", "console")
    assert not (worker.REFUSED_KEYS | worker.UNCHANGED_KEYS | worker.DONE_KEYS) - fr.keys()
    assert not worker.REFUSED_KEYS & worker.UNCHANGED_KEYS and not worker.DONE_KEYS & (worker.REFUSED_KEYS | worker.UNCHANGED_KEYS)
    assert worker.tone_of(["save_config.8"]) == "success"
    assert worker.tone_of(["install_zip.14.page", "apply_result.3"]) == "bad"     # échec de l'installation : rouge
    assert worker.tone_of(["visitors.3", "ask_pseudo.6"]) == "bad" and worker.tone_of(["save_accounts.1"]) == "unchanged"
    assert worker.tone_of(["visitors.3"]) == ""


# ---------------------------------------------------------------- commandes et sudo

FAKE_SUDO = r'''
import subprocess, sys
line = sys.stdin.readline().rstrip("\n")
if line != "secret":
    sys.exit(1)
args = sys.argv[1:]
if args == ["true"]:
    sys.exit(0)
sys.exit(subprocess.call(args))
'''


class Collect:
    def __init__(self):
        self.messages = []
        self.next_id = 0

    def send(self, message):
        self.messages.append(message)
        return len(self.messages)


def runner_with(tmp_path, passwords):
    fake = tmp_path / "fake_sudo.py"
    fake.write_text(FAKE_SUDO, encoding="utf-8")
    channel = Collect()
    runner = WebRunner(channel)
    runner.sudo, runner.use_sudo = [sys.executable, str(fake)], True
    inbox = Inbox(iter(()), runner)
    for p in passwords:
        inbox.passwords.put(p)
    runner.inbox = inbox
    return runner, channel


def test_a_command_streams_its_output_and_reads_what_the_page_types(tmp_path):
    runner, channel = runner_with(tmp_path, [])
    cmd = [sys.executable, "-c", "name = input('Nom ? '); print('Bonjour ' + name)"]
    threading.Timer(1.0, runner.feed, args=("Bob\n",)).start()
    assert runner.run(cmd) == 0
    out = "".join(m["data"] for m in channel.messages if m["type"] == "out")
    assert "Nom ?" in out and "Bonjour Bob" in out
    assert channel.messages[0]["type"] == "run" and channel.messages[-1] == {"type": "end", "code": 0}


def test_sudo_password_is_checked_asked_again_once_wrong_and_never_shown(tmp_path):
    runner, channel = runner_with(tmp_path, ["faux", "secret"])
    cmd = [sys.executable, "-c", "print('fait en administrateur')"]
    assert runner.run(cmd, admin=True) == 0 and runner.run(cmd, admin=True) == 0
    asked = [m for m in channel.messages if m["type"] == "sudo"]
    assert [m["retry"] for m in asked] == [0, 1]                   # faux, puis bon ; pas redemandé la 2e fois
    assert "secret" not in json.dumps(channel.messages) and "faux" not in json.dumps(channel.messages)
    assert sum("fait en administrateur" in m.get("data", "") for m in channel.messages) == 2


def test_sudo_refused_three_times_or_abandoned_runs_nothing(tmp_path):
    runner, channel = runner_with(tmp_path, ["a", "b", "c"])
    assert runner.run([sys.executable, "-c", "print('jamais')"], admin=True) == 1
    assert [m["type"] for m in channel.messages if m["type"].startswith("sudo")] == ["sudo"] * 3 + ["sudo_bad"]
    assert "jamais" not in json.dumps(channel.messages)
    runner, channel = runner_with(tmp_path, [""])                  # « Annuler » dans la page
    assert runner.run([sys.executable, "-c", "print('jamais')"], admin=True) == 1


# ---------------------------------------------------------------- serveur

class FakeFlow:
    made: list = []

    def __init__(self, key, label, config, on_event, network=False):
        self.key, self.label, self.on_event = key, label, on_event
        self.events, self.done, self.answers, self.passwords, self.stopped = [], False, [], [], False
        FakeFlow.made.append(self)

    @property
    def alive(self):
        return not self.done

    def summary(self):
        return {"key": self.key, "label": self.label, "done": self.done, "events": self.events}

    async def start(self):
        pass

    def record(self, ev):
        self.events.append(ev)

    def answer(self, value, label=""):
        self.answers.append(value)
        return True

    def stdin(self, data):
        pass

    def password(self, value):
        self.passwords.append(value)

    def stop(self):
        self.stopped = True
        self.done = True


def test_server_opens_menus_in_forms_one_at_a_time_and_keeps_sudo_for_the_session(tmp_path):
    async def run():
        wc = make(tmp_path)
        wc.flow_factory = FakeFlow
        server = TestServer(wc.app(), host="127.0.0.1", port=wc.port)
        async with TestClient(server) as client:
            origin = await login(wc, client)
            data = await (await client.get("/api/state")).json()
            modes = {it["key"]: it["mode"] for th in data["themes"] for it in th["items"]}
            assert modes["4.2"] == "form" and modes["1.3"] == "dashboard" and modes["8.1"] == "form" and not TERMINAL_MENUS
            r = await client.post("/api/open", json={"key": "4.2"}, headers=origin)
            assert r.status == 200 and (await r.json())["mode"] == "form"
            flow = FakeFlow.made[-1]
            assert (await client.post("/api/open", json={"key": "4.3"}, headers=origin)).status == 409
            ws = await client.ws_connect("/ws", headers=origin)        # lance la console du terminal
            wc.on_output("menu" + IDLE_MARK)                              # … qui attend à son menu
            await ws.send_str(json.dumps({"type": "flow_answer", "value": "1", "label": "Réglages"}))
            flow.on_event({"type": "sudo", "retry": 0})                 # première commande d'administration
            await ws.send_str(json.dumps({"type": "flow_password", "value": "secret"}))
            await asyncio.sleep(0.2)
            flow.on_event({"type": "sudo_ok"})
            assert flow.answers == ["1"] and flow.passwords == ["secret"] and wc.sudo_password == "secret"
            assert "secret" not in json.dumps(flow.events)
            flow.done = True
            assert (await client.post("/api/open", json={"key": "4.3"}, headers=origin)).status == 200
            second = FakeFlow.made[-1]
            second.on_event({"type": "sudo", "retry": 0})               # même session : pas redemandé
            assert second.passwords == ["secret"]
            second.on_event({"type": "sudo", "retry": 1})               # changé entre-temps : oublié, redemandé
            assert wc.sudo_password is None
            await ws.send_str(json.dumps({"type": "flow_stop"}))
            await asyncio.sleep(0.2)
            assert second.stopped
            await ws.close()
    asyncio.run(run())


def test_closing_a_network_session_stops_the_menu_and_forgets_the_password(tmp_path):
    wc = make(tmp_path)
    wc.network = True
    wc.session = {"id": "x", "account": "pc", "created": 0.0, "last": 0.0}
    flow = FakeFlow("4.2", "Visiteurs", None, lambda e: None)
    wc.flow, wc.sudo_password = flow, "secret"

    async def run():
        wc.close_session("inactivité")
    asyncio.run(run())
    assert flow.stopped and wc.flow is None and wc.sudo_password is None


def test_the_page_scripts_are_served(tmp_path):
    from trxstation.console_web.server import STATIC, STATIC_FILES
    assert "flow.js" in STATIC_FILES and (STATIC / "flow.js").exists()
    assert '<script src="/static/flow.js">' in (STATIC / "index.html").read_text(encoding="utf-8")


def test_unused_imports_stay_honest():
    assert worker.CHOICE_LINE.match("  1) Démarrer") and not worker.CHOICE_LINE.match("1) collé au bord")
    assert FakeTerminal


def test_the_page_changes_the_language_in_the_same_preferences_as_menu_0(tmp_path, monkeypatch):
    """Étape 235 : boutons FR / EN / DE / ES de la page ; la console du terminal qui attend est relancée."""
    import trxstation.console_web.server as server
    prefs = tmp_path / "prefs" / "console.json"
    monkeypatch.setattr(server, "prefs_path", lambda: prefs)

    async def run():
        wc = make(tmp_path)
        test_server = TestServer(wc.app(), host="127.0.0.1", port=wc.port)
        async with TestClient(test_server) as client:
            origin = await login(wc, client)
            data = await (await client.get("/api/state")).json()
            assert [c for c, _ in data["langs"]] == ["fr", "en", "de", "es", "pt"]
            wc.ensure_terminal()
            wc.on_output("menu" + IDLE_MARK)
            term = wc.terminal
            assert (await client.post("/api/lang", json={"lang": "de"})).status == 403          # sans Origin
            assert (await client.post("/api/lang", json={"lang": "xx"}, headers=origin)).status == 400
            assert (await client.post("/api/lang", json={"lang": "de"}, headers=origin)).status == 200
            assert json.loads(prefs.read_text(encoding="utf-8"))["lang"] == "de"
            assert not term.alive and wc.terminal is None                                    # relancée en allemand
    asyncio.run(run())
