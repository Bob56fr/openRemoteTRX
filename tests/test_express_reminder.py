# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Installation express, lot E1b (étape 560 ; cahier § 4.2) : rappel d'un poste POTENTIELLEMENT compatible, une fois
par semaine et par destinataire (compte de la page ou de l'application, alerte du téléphone, console), 3 mois au plus,
arrêté par le rapport déclaré envoyé ou par la qualification du poste ; jamais à un visiteur ni pendant une émission."""
from __future__ import annotations

import asyncio
import dataclasses
import datetime as dt
import json
from pathlib import Path

import pytest
from test_api import connect, run, station, until

from trxstation import config as cfgmod
from trxstation import express
from trxstation.errors import codes
from trxstation.errors.emit import render
from trxstation.express import reminder
from trxstation.setup_wizard import dummy_config

DAY = dt.date(2026, 12, 17)


@pytest.fixture(autouse=True)
def french(monkeypatch):
    monkeypatch.setenv("TRX_LANG", "fr")
IC705 = 3085                                              # potentiellement compatible dans la liste n° 2


def _installed(tmp_path: Path, category: str = "compatible", day: dt.date = DAY, model: int = IC705) -> Path:
    assert reminder.record_install(tmp_path, model, "Icom IC-705", category, day)
    return tmp_path


def test_three_months_and_last_reminder():
    assert reminder.add_months(dt.date(2026, 11, 30), 3) == dt.date(2027, 2, 28)
    assert reminder.add_months(dt.date(2026, 12, 17), 3) == dt.date(2027, 3, 17)


def test_status_of_a_compatible_rig_during_three_months(tmp_path):
    state = _installed(tmp_path)
    first = reminder.status(state, DAY)
    assert first is not None and first.until == dt.date(2027, 3, 16) and not first.last
    assert reminder.status(state, dt.date(2027, 3, 10)).last                    # moins d'une semaine avant la fin
    assert reminder.status(state, dt.date(2027, 3, 17)) is None                  # 3 mois passés
    assert reminder.status(state, DAY - dt.timedelta(days=1)) is None


def test_no_reminder_for_a_qualified_rig_a_sent_report_or_a_rig_qualified_since(tmp_path):
    assert reminder.status(_installed(tmp_path / "q", "qualifie", model=3094), DAY) is None
    state = _installed(tmp_path / "r")
    assert reminder.mark_report_sent(state, DAY)
    assert reminder.status(state, DAY) is None
    state = _installed(tmp_path / "l")
    rigs = express.shipped_list()
    assert reminder.status(state, DAY, rigs) is not None
    qualified = dataclasses.replace(rigs, rigs=tuple(dataclasses.replace(r, category="qualifie") if r.model == IC705
                                                     else r for r in rigs.rigs))
    assert reminder.status(state, DAY, qualified) is None                       # rapport d'un autre opérateur


def test_unreadable_or_foreign_file_means_no_reminder(tmp_path):
    (tmp_path / reminder.FILE_NAME).write_text("pas du JSON", encoding="utf-8")
    assert reminder.status(tmp_path, DAY) is None and reminder.take(tmp_path, "phone", DAY) is None
    (tmp_path / reminder.FILE_NAME).write_text(json.dumps({"format": 9}), encoding="utf-8")
    assert reminder.status(tmp_path, DAY) is None


def test_once_a_week_for_each_recipient(tmp_path):
    state = _installed(tmp_path)
    assert reminder.take(state, "phone", DAY) is not None
    assert reminder.take(state, "phone", DAY + dt.timedelta(days=6)) is None
    assert reminder.take(state, "pc", DAY + dt.timedelta(days=6)) is not None    # autre compte : son rappel
    assert reminder.take(state, "phone", DAY + dt.timedelta(days=7)) is not None


def test_a_reminder_that_cannot_be_noted_is_not_shown(tmp_path, monkeypatch):
    state = _installed(tmp_path)
    monkeypatch.setattr(reminder, "_write", lambda *a: False)   # dossier en lecture seule : pas un rappel à chaque fois
    assert reminder.take(state, "phone", DAY) is None


def test_report_sent_text_keeps_the_rest(tmp_path):
    state = _installed(tmp_path)
    reminder.take(state, "phone", DAY)
    data = json.loads(reminder.report_sent_text(state, DAY))
    assert data["report_sent"] == DAY.isoformat() and data["shown"] == {"phone": DAY.isoformat()}
    assert reminder.report_sent_text(tmp_path / "vide", DAY) is None


def test_texts_of_both_codes_in_the_four_languages():
    for code in (codes.ORT_9024, codes.ORT_9025):
        for lang in ("fr", "en", "de", "es", "pt"):
            _, text = render(code, lang, poste="Icom IC-705", fin="2027-03-16")
            assert "Icom IC-705" in text and "6.3" in text and "{" not in text, (code, lang)


# ------------------------------------------------------------------ alerte du téléphone

class FakeNotifier:
    def __init__(self):
        self.sent = []

    def alert(self, code, detail="", **ctx):
        self.sent.append((code, ctx))
        return True


def _cfg(state: Path, url: str = "https://ntfy.example/station") -> cfgmod.Config:
    cfg = dummy_config()
    cfg.supervisor.state_dir, cfg.supervisor.notify_url = str(state), url
    cfg.supervisor.status_path = str(state / "status.json")
    return cfg


def test_phone_alert_once_a_week_only_with_alerts_and_never_while_transmitting(tmp_path):
    state = _installed(tmp_path)
    notifier = FakeNotifier()
    assert not reminder.alert_once_a_week(_cfg(state, ""), DAY, transmitting=False, notifier=notifier)
    assert not reminder.alert_once_a_week(_cfg(state), DAY, transmitting=True, notifier=notifier)
    assert reminder.alert_once_a_week(_cfg(state), DAY, transmitting=False, notifier=notifier)
    assert not reminder.alert_once_a_week(_cfg(state), DAY + dt.timedelta(days=3), transmitting=False, notifier=notifier)
    assert notifier.sent == [(codes.ORT_9024, {"poste": "Icom IC-705", "fin": "2027-03-16"})]
    assert reminder.alert_once_a_week(_cfg(state), dt.date(2027, 3, 12), transmitting=False, notifier=notifier)
    assert notifier.sent[-1][0] == codes.ORT_9025


def test_daily_check_reads_the_list_only_on_an_express_station(tmp_path, monkeypatch):
    from trxstation.update import check
    asked = []

    def fetch(url):
        asked.append(url)
        raise check.CheckError("hors ligne")
    check.express_daily(_cfg(tmp_path / "ordinaire"), fetch)
    assert asked == []                                    # station installée autrement : aucun accès réseau
    state = _installed(tmp_path / "express")
    sent = []
    monkeypatch.setattr(reminder, "alert_once_a_week", lambda cfg, today, **kw: sent.append(kw) or True)
    check.express_daily(_cfg(state), fetch)                # hors ligne : jamais d'exception, rappel quand même
    assert asked and asked[0].endswith("/express/postes.json") and sent == [{"transmitting": False}]


# ------------------------------------------------------------------ console

def _console(tmp_path: Path, answers: list[str] | None = None):
    from trxstation.console import Console
    cfg = dummy_config()
    cfg.supervisor.state_dir = str(tmp_path / "state")
    (tmp_path / "station.toml").write_text(cfgmod.render_toml(cfg), encoding="utf-8")
    said: list[str] = []
    queue = list(answers or [])
    con = Console(tmp_path / "station.toml", ask=lambda _: queue.pop(0) if queue else "", say=said.append, python="py",
                  lang_file=tmp_path / "prefs" / "console.json")
    con.station_running = lambda: False
    return con, said


def test_console_header_shows_the_reminder_once_a_week(tmp_path):
    con, _ = _console(tmp_path)
    _installed(tmp_path / "state")
    first = con.express_notice(DAY)
    assert "IC-705" in first and "6.3" in first
    assert con.express_notice(DAY + dt.timedelta(days=2)) == ""
    assert "IC-705" in con.express_notice(DAY + dt.timedelta(days=7))


def test_console_report_menu_asks_and_writes_with_admin_rights(tmp_path):
    con, said = _console(tmp_path, ["o"])
    state = _installed(tmp_path / "state", day=dt.date.today())
    copies = []

    def install(src, dst, **kw):
        copies.append(dst)
        Path(dst).write_bytes(Path(src).read_bytes())
        return 0
    con._install_file = install
    con.express_report_question()
    assert copies == [state / reminder.FILE_NAME] and reminder.status(state, dt.date.today()) is None
    assert any("Plus de rappel" in s for s in said)


def test_console_report_menu_says_nothing_without_a_reminder_and_keeps_it_on_no(tmp_path):
    con, said = _console(tmp_path, ["n"])
    con.express_report_question()
    assert said == []
    state = _installed(tmp_path / "state", day=dt.date.today())
    con.express_report_question()
    assert reminder.status(state, dt.date.today()) is not None and "issues/new" in said[-1]


# ------------------------------------------------------------------ page et application (rig_notice)

def _notices(tmp_path, monkeypatch, *, listener=False, keyed=False, accounts=("phone",)):
    """Avis reçus par chaque connexion, par la VRAIE vérification de connexion (jamais d'appel à la main : les deux
    se disputeraient le rappel de la semaine)."""
    from trxstation.gateway.api import session as sessmod
    seen, done = {}, []
    original = sessmod.ControlSession._express_reminder

    async def watched(self, render_fn):
        try:
            await original(self, render_fn)
        finally:
            done.append(self.client_id)
    monkeypatch.setattr(sessmod.ControlSession, "_express_reminder", watched)

    async def scenario(fake):
        async with station(fake) as st:
            st.ctrl.config.supervisor.state_dir = str(_installed(tmp_path, day=dt.date.today()))
            if keyed:
                fake.ptt = 1
                await until(lambda: st.link.state.ptt is True)
            notes = []
            for n, account in enumerate(accounts, 1):
                client = await connect(st, account, **({"role": "listener"} if listener else {}))
                try:
                    await until(lambda: len(done) >= n, timeout=2.0)
                except AssertionError:
                    pass                                   # visiteur : vérifications de l'opérateur jamais lancées
                await asyncio.sleep(0.05)                  # message envoyé juste avant la fin de la vérification
                notes.append([m for m in client.messages if m.get("type") == "rig_notice"
                              and m["event"] == "express_reminder"])
            seen["notes"] = notes
            fake.ptt = 0
    run(scenario)
    return seen["notes"]


def test_operator_gets_the_reminder_once_a_week_per_account(tmp_path, monkeypatch):
    first, again, other = _notices(tmp_path, monkeypatch, accounts=("phone", "phone", "pc"))
    assert len(first) == 1 and first[0]["ort"] == codes.ORT_9024 and "IC-705" in first[0]["detail"]
    assert again == [] and len(other) == 1


@pytest.mark.parametrize("kw", [{"listener": True}, {"keyed": True}])
def test_never_for_a_visitor_nor_during_a_transmission(tmp_path, monkeypatch, kw):
    assert _notices(tmp_path, monkeypatch, **kw) == [[]]


def test_express_setup_records_the_installation(tmp_path, monkeypatch):
    pytest.importorskip("cryptography")
    from test_express_detect import _run
    rigs = express.shipped_list()
    code, out, said = _run(tmp_path, rigs, monkeypatch=monkeypatch)
    data = reminder.read(tmp_path)
    assert code == 0 and data["model"] == 3094 and data["category"] == "qualifie"
    assert reminder.status(tmp_path, dt.date.today()) is None              # poste qualifié : jamais de rappel
