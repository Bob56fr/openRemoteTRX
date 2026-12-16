# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Statistiques d'usage, lot ST2 : `trx-stats` (trxstation/stats/send.py) : rythme d'envoi, pays, contenu de la trame
(contrat du dépôt openRemoteTRX-stats § 1), jamais pendant une émission, échec sans rafale. Aucun réseau réel."""
from __future__ import annotations

import json
import random
import re
import uuid
from dataclasses import replace
from pathlib import Path

import pytest

from trxstation import config as cfgmod
from trxstation.errors import codes
from trxstation.errors.emit import add_sink, remove_sink
from trxstation.setup_wizard import dummy_config
from trxstation.stats import counter as txc
from trxstation.stats import send as st
from trxstation.stats.bands import BANDS, BROWSERS

DAY = st.DAY_S
T0 = 1_800_000_000.0                       # instant fixe des essais (UTC)
GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")


@pytest.fixture
def events():
    seen = []
    add_sink(seen.append)
    yield seen
    remove_sink(seen.append)


def check_contract(frame: dict) -> None:
    """Règles du service du VPS (contrat § 1), recopiées : une trame refusée là-bas l'est ici d'abord."""
    assert set(frame) == {"v", "station_id", "n", "pays_station", "geo_service", "rig_hamlib", "rig_mfg", "rig_model",
                          "os", "version", "tx_s"}
    assert frame["v"] == 1 and GUID.match(frame["station_id"]) and 1 <= frame["n"] <= 10**9
    assert re.fullmatch(r"[A-Z]{2}|\?\?", frame["pays_station"])
    assert frame["geo_service"] in ("cloudflare", "country.is", "aucun")
    assert 0 <= frame["rig_hamlib"] <= 99999
    if frame["rig_hamlib"]:
        assert 1 <= len(frame["rig_mfg"]) <= 32 and 1 <= len(frame["rig_model"]) <= 48
    else:
        assert frame["rig_mfg"] == frame["rig_model"] == ""
    assert frame["os"] in ("windows", "linux", "raspberry")
    assert re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}([.+\-][0-9A-Za-z.+\-]{1,40})?", frame["version"])
    tx = frame["tx_s"]
    assert set(tx) == {"android", "android_auto", "web", "autre", "bandes", "total"}
    assert set(tx["web"]) == set(BROWSERS) and set(tx["bandes"]) == set(BANDS)
    total = tx["android"] + tx["android_auto"] + tx["autre"] + sum(tx["web"].values())
    assert tx["total"] == total == sum(tx["bandes"].values())
    assert len(st.encode(frame)) <= 2048


# ------------------------------------------------------------------ rythme (§ 5)

def test_premier_envoi_tout_de_suite():
    assert st.due(st.new_state(random.Random(1)), T0)


def test_creneau_quotidien_et_rattrapage_apres_24_h():
    s = st.new_state(random.Random(1))
    s.update(last_ok=T0, last_try=T0, next_due=st.next_slot(s, T0, random.Random(2)))
    assert s["next_due"] >= T0 + st.MIN_GAP_S
    assert not st.due(s, T0 + 3600)
    assert st.due(s, s["next_due"]) or s["next_due"] - T0 >= DAY   # créneau atteint
    assert st.due(s, T0 + DAY)                                     # plus de 24 h : allumage du soir compté


def test_creneau_autour_de_l_heure_tiree():
    s = st.new_state(random.Random(3))
    for k in range(50):
        when = st.next_slot(s, T0 + k * 977, random.Random(k))
        offset = (when % DAY - s["slot_s"] + DAY / 2) % DAY - DAY / 2
        assert abs(offset) <= st.JITTER_S + 1


def test_echec_jamais_de_rafale():
    s = st.new_state(random.Random(1))
    s.update(last_try=T0)                                          # échec, aucun envoi réussi
    assert not st.due(s, T0 + 600) and not st.due(s, T0 + st.RETRY_S - 1)
    assert st.due(s, T0 + st.RETRY_S)


def test_etat_abime_refait(tmp_path):
    p = tmp_path / st.STATE_FILE
    for bad in ("{", "[]", '{"v": 1, "n": -1, "slot_s": 5}', '{"v": 1, "n": 1, "slot_s": 90000}',
                '{"v": 1, "n": 1, "slot_s": 5, "last_ok": "hier"}'):
        p.write_text(bad, encoding="utf-8")
        assert st.read_state(p) is None


# ------------------------------------------------------------------ pays (§ 6.1)

def test_pays_par_cloudflare_puis_country_is():
    pages = {"https://www.cloudflare.com/cdn-cgi/trace": b"fl=1\nip=192.0.2.1\nloc=FR\ntls=TLSv1.3\n"}
    assert st.country(lambda url: pages[url]) == ("FR", "cloudflare")

    def cloudflare_down(url):
        if "cloudflare" in url:
            raise OSError("réseau")
        return b'{"ip":"192.0.2.1","country":"BE"}'
    assert st.country(cloudflare_down) == ("BE", "country.is")


@pytest.mark.parametrize("answers", [{}, {"cloudflare": b"loc=XX\n", "country": b'{"country":"fr"}'},
                                     {"cloudflare": b"<html>", "country": b"[]"}])
def test_pays_inconnu(answers):
    def fetch(url):
        for key, value in answers.items():
            if key in url:
                return value
        raise OSError("injoignable")
    assert st.country(fetch) == ("??", "aucun")


def test_systeme(tmp_path):
    pi = tmp_path / "model"
    pi.write_bytes(b"Raspberry Pi 5 Model B Rev 1.0\x00")
    assert st.os_kind("linux", pi) == "raspberry"
    assert st.os_kind("linux", tmp_path / "absent") == "linux"
    assert st.os_kind("win32", pi) == "windows"


# ------------------------------------------------------------------ trame (contrat § 1)

def test_trame_conforme_au_contrat():
    data = txc.empty()
    data["clients"]["android"], data["clients"]["web"]["edge"] = 100, 20
    data["bandes"]["40m"], data["bandes"]["45m"] = 90, 30
    frame = st.build_frame(station_id=str(uuid.uuid4()), n=7, geo=("FR", "cloudflare"), model=3094,
                           names=("Icom", "IC-7300MK2"), os_name="linux", counter=data)
    check_contract(frame)
    assert frame["tx_s"]["total"] == 120
    text = st.encode(frame).decode("utf-8")
    for forbidden in ("callsign", "indicatif", "192.0.2", "hostname"):
        assert forbidden not in text


def test_trame_sans_poste_ni_compteur():
    frame = st.build_frame(station_id=str(uuid.uuid4()), n=1, geo=("??", "aucun"), model=0, names=("", ""),
                           os_name="windows", counter=None, version="0.412.0.dev3+fi")
    check_contract(frame)
    assert frame["tx_s"]["total"] == 0


def test_poste_inconnu_de_hamlib():
    assert st.rig_names(0) == ("", "")
    mfg, model = st.rig_names(999999, hamlib_dir="dossier-qui-n-existe-pas")
    assert mfg and model


# ------------------------------------------------------------------ passage complet

def _cfg(tmp_path, url="https://stats.example/stats/v1"):
    cfg = dummy_config()
    cfg.supervisor.state_dir = str(tmp_path)
    cfg.supervisor.status_path = str(tmp_path / "status.json")
    cfg.stats.url = url
    return cfg


def _fetch(url):
    return b"loc=FR\n" if "cloudflare" in url else b'{"country":"FR"}'


def test_envoi_puis_rien_avant_le_creneau(tmp_path, events):
    sent = []

    def post(url, body):
        sent.append((url, json.loads(body)))
        return 204
    cfg = _cfg(tmp_path)
    assert st.run(cfg, now=T0, fetch=_fetch, post=post, names=lambda m, d: ("Hamlib", "Dummy"),
                  rng=random.Random(1)) == "envoyee"
    url, frame = sent[0]
    assert url == "https://stats.example/stats/v1" and frame["n"] == 1 and frame["pays_station"] == "FR"
    check_contract(frame)
    state = st.read_state(tmp_path / st.STATE_FILE)
    assert state["n"] == 1 and state["last_frame"] == frame and state["last_ok"] == T0
    assert [e for e in events if e.code == codes.ORT_1023 and '"n":1' in e.message]   # trame entière au journal
    assert st.run(cfg, now=T0 + 3600, fetch=_fetch, post=post, names=lambda m, d: ("Hamlib", "Dummy")) == "pas_encore"
    assert st.run(cfg, now=T0 + 3600, force=True, fetch=_fetch, post=post,
                  names=lambda m, d: ("Hamlib", "Dummy")) == "envoyee"
    assert sent[-1][1]["n"] == 2                                    # numéro +1 à chaque envoi réussi


def test_echec_garde_le_numero_et_attend_une_heure(tmp_path, events):
    cfg = _cfg(tmp_path)
    assert st.run(cfg, now=T0, fetch=_fetch, post=lambda u, b: 503, names=lambda m, d: ("?", "?")) == "echec"
    state = st.read_state(tmp_path / st.STATE_FILE)
    assert state["n"] == 0 and "503" in state["last_error"]
    assert [e for e in events if e.code == codes.ORT_1024]
    assert st.run(cfg, now=T0 + 900, fetch=_fetch, post=lambda u, b: 204, names=lambda m, d: ("?", "?")) == "pas_encore"

    def unreachable(url, body):
        raise OSError("Network is unreachable")
    assert st.run(cfg, now=T0 + st.RETRY_S, fetch=_fetch, post=unreachable, names=lambda m, d: ("?", "?")) == "echec"
    assert st.run(cfg, now=T0 + 2 * st.RETRY_S, fetch=_fetch, post=lambda u, b: 204,
                  names=lambda m, d: ("?", "?")) == "envoyee"
    assert st.read_state(tmp_path / st.STATE_FILE)["n"] == 1


def test_jamais_pendant_une_emission(tmp_path):
    from trxstation.status import GatewayStatus, write_status
    cfg = _cfg(tmp_path)
    write_status(cfg.supervisor.status_path, GatewayStatus(pid=1, seq=1, written_at=T0,
                                                            ptt={"state": "TX", "owner": "phone"}, rig={}))
    called = []
    assert st.run(cfg, now=T0, force=True, fetch=_fetch, post=lambda u, b: called.append(b) or 204,
                  names=lambda m, d: ("?", "?")) == "emission"
    assert called == [] and st.read_state(tmp_path / st.STATE_FILE) is None   # rien d'écrit, rien de compté
    write_status(cfg.supervisor.status_path, GatewayStatus(pid=1, seq=2, written_at=T0,
                                                            ptt={"state": "RX", "owner": None}, rig={}))
    assert st.run(cfg, now=T0, fetch=_fetch, post=lambda u, b: 204, names=lambda m, d: ("?", "?")) == "envoyee"


def test_temps_d_emission_lu_dans_le_compteur(tmp_path):
    data = txc.empty()
    data["clients"]["android_auto"] = 42
    data["bandes"]["2m"] = 42
    txc.write_atomic(tmp_path / txc.FILE_NAME, data)
    got = []
    st.run(_cfg(tmp_path), now=T0, fetch=_fetch, post=lambda u, b: got.append(json.loads(b)) or 204,
           names=lambda m, d: ("?", "?"))
    assert got[0]["tx_s"]["android_auto"] == 42 and got[0]["tx_s"]["bandes"]["2m"] == 42 and got[0]["tx_s"]["total"] == 42


# ------------------------------------------------------------------ [stats] dans station.toml

def test_adresse_du_service_verifiee():
    cfg = dummy_config()
    assert cfg.stats.url.startswith("https://")
    assert not [p for p in cfgmod.validate(cfg) if "[stats]" in p]
    for bad in ("http://example.com/stats/v1", "ftp://x", "https://exa mple.com", "", 12):
        cfg.stats.url = bad
        assert [p for p in cfgmod.validate(cfg) if "[stats]" in p], bad
    cfg.stats.url = "http://127.0.0.1:8110/stats/v1"                 # essais sur la machine elle-même
    assert not [p for p in cfgmod.validate(cfg) if "[stats]" in p]


def test_stats_ecrit_et_relu_dans_station_toml(tmp_path):
    cfg = dummy_config()
    text = cfgmod.render_toml(cfg)
    assert "[stats]" in text and cfg.stats.url in text

def test_console_shows_the_statistics_notice_once(tmp_path):
    from trxstation import config as cfgmod
    from trxstation.console import Console, menu_number
    (tmp_path / "station.toml").write_text(cfgmod.render_toml(dummy_config()), encoding="utf-8")
    prefs = tmp_path / "prefs" / "console.json"
    con = Console(tmp_path / "station.toml", ask=lambda _: "", say=lambda _: None, python="py", lang_file=prefs)
    con.station_running = lambda: False
    first = con.header()
    assert "statistiques d'usage" in first and f"menu {menu_number('stats_sent')}" in first
    assert "statistiques d'usage" not in con.header()            # une seule fois
    assert json.loads(prefs.read_text(encoding="utf-8"))["stats_notice"] == "1"
    # Sans fichier de préférences donné (essais) : jamais d'avis, rien d'écrit dans le compte.
    quiet = Console(tmp_path / "station.toml", ask=lambda _: "", say=lambda _: None, python="py")
    quiet.station_running = lambda: False
    assert "statistiques d'usage" not in quiet.header()


# ------------------------------------------------------------------ commande trx-stats

def _main_env(tmp_path, monkeypatch, sent):
    from trxstation import logsetup
    monkeypatch.setattr(logsetup, "setup_logging", lambda *a, **k: None)
    cfg = _cfg(tmp_path)
    path = tmp_path / "station.toml"
    path.write_text(cfgmod.render_toml(cfg), encoding="utf-8")
    real = st.run

    def fake_run(c, **kw):
        return real(c, fetch=_fetch, post=lambda u, b: sent.append(json.loads(b)) or 204,
                    names=lambda m, d: ("Hamlib", "Dummy"), **kw)
    monkeypatch.setattr(st, "run", fake_run)
    return path


def test_show_seul_est_un_apercu_sans_envoi(tmp_path, monkeypatch, capsys):
    sent: list = []
    path = _main_env(tmp_path, monkeypatch, sent)
    assert st.main(["--config", str(path), "--show"]) == 0
    out = capsys.readouterr()
    assert sent == [] and '"pays_station": "??"' in out.out and "Aperçu seulement" in out.err


def test_now_show_envoie_et_montre_la_trame_envoyee(tmp_path, monkeypatch, capsys, events):
    sent: list = []
    path = _main_env(tmp_path, monkeypatch, sent)
    assert st.main(["--config", str(path), "--now", "--show"]) == 0
    out = capsys.readouterr()
    assert len(sent) == 1 and sent[0]["pays_station"] == "FR"
    assert '"pays_station": "FR"' in out.out and "Trame envoyée" in out.err


def test_now_refuse_sans_droit_d_ecriture_sur_l_etat(tmp_path, monkeypatch, capsys):
    sent: list = []
    path = _main_env(tmp_path, monkeypatch, sent)
    monkeypatch.setattr(st, "writable", lambda p: False)
    assert st.main(["--config", str(path), "--now"]) == 1
    assert sent == [] and "sudo -u trx trx-stats --now --show" in capsys.readouterr().err
