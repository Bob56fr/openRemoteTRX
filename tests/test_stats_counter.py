# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Statistiques d'usage, lot ST1 : bandes, navigateur, compteur du temps d'émission (`trxstation/stats/`) et ses
tests de panne (plantage pendant une émission, fichier abîmé, disque refusé, compteur en panne pendant une coupure)."""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass

import pytest

from trxstation.errors import codes
from trxstation.errors.emit import add_sink, remove_sink
from trxstation.gateway.api.protocol import ProtocolError, parse_command
from trxstation.stats import counter as tc
from trxstation.stats.bands import BANDS, BROWSERS, band_of, browser_family

from test_safety import beating, run, state_is, station


# ------------------------------------------------------------------ bandes et navigateurs (contrat § 1.1, § 1.3)

@pytest.mark.parametrize("hz, band", [
    (1_800_000, "160m"), (3_500_000, "80m"), (3_499_000, "85m"), (3_400_000, "85m"), (3_450_000, "85m"),
    (5_300_000, "60m"), (6_600_000, "45m"), (7_000_000, "40m"), (7_300_000, "40m"), (7_300_001, "autre"),
    (10_120_000, "30m"), (14_200_000, "20m"), (18_100_000, "17m"), (21_300_000, "15m"), (24_940_000, "12m"),
    (26_000_000, "11m"), (27_555_000, "11m"), (27_999_000, "11m"), (28_000_000, "10m"), (50_100_000, "6m"),
    (70_200_000, "4m"), (145_500_000, "2m"), (433_000_000, "70cm"), (1_296_000_000, "23cm"),
    (136_000, "autre_ham"), (475_000, "autre_ham"), (40_680_000, "autre_ham"), (2_320_000_000, "autre_ham"),
    (10_368_000_000, "autre_ham"), (100_000_000, "autre"), (None, "autre"), ("abc", "autre"),
])
def test_bande_de_la_porteuse(hz, band):
    assert band_of(hz) == band


def test_liste_des_bandes_du_contrat():
    assert BANDS == ("160m", "80m", "60m", "40m", "30m", "20m", "17m", "15m", "12m", "10m", "6m", "4m", "2m", "70cm",
                     "23cm", "11m", "45m", "85m", "autre_ham", "autre")
    assert BROWSERS == ("chrome", "edge", "firefox", "safari", "samsung", "opera", "autre")


@pytest.mark.parametrize("ua, family", [
    ("Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/131.0 Safari/537.36 Edg/131.0", "edge"),
    ("Mozilla/5.0 (Linux; Android 14) Chrome/131.0 Mobile Safari/537.36 EdgA/131.0", "edge"),
    ("Mozilla/5.0 (Windows NT 10.0) Chrome/131.0 Safari/537.36 OPR/115.0", "opera"),
    ("Mozilla/5.0 (Linux; Android 14) SamsungBrowser/26.0 Chrome/122.0 Mobile Safari/537.36", "samsung"),
    ("Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0", "firefox"),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1) FxiOS/133.0 Mobile/15E148 Safari/605.1.15", "firefox"),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36", "chrome"),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1) CriOS/131.0 Mobile/15E148 Safari/604.1", "chrome"),
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_7) AppleWebKit/605.1.15 Version/18.1 Safari/605.1.15", "safari"),
    ("okhttp/4.12.0", "autre"), ("", "autre"), (None, "autre"),
])
def test_famille_du_navigateur(ua, family):
    assert browser_family(ua) == family


# ------------------------------------------------------------------ protocole : champ origin

@pytest.mark.parametrize("raw", ['{"cmd":"toggle","origin":"app"}', '{"cmd":"selcall_send","origin":"web"}',
                                 '{"cmd":"cw_arm","origin":"auto"}'])
def test_origin_accepte(raw):
    assert parse_command(raw).params["origin"] in ("app", "auto", "web")


@pytest.mark.parametrize("raw", ['{"cmd":"toggle","origin":"local"}', '{"cmd":"toggle","origin":null}',
                                 '{"cmd":"selcall_send","origin":["app"]}', '{"cmd":"cw_arm","origin":"x"}'])
def test_origin_inconnu_refuse(raw):
    with pytest.raises(ProtocolError):
        parse_command(raw)


def test_origin_absent_et_hors_des_commandes_d_emission():
    assert "origin" not in parse_command('{"cmd":"toggle"}').params
    assert "origin" not in parse_command('{"cmd":"stop","origin":"app"}').params   # ignoré hors prise d'émission


# ------------------------------------------------------------------ compteur seul (horloge et états simulés)

@dataclass
class Snap:
    state: str
    owner: str | None


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def events():
    seen = []
    add_sink(seen.append)
    yield seen
    remove_sink(seen.append)


def make(tmp_path, freq=7_100_000, **kw):
    clock = Clock()
    carrier = {"hz": freq}
    c = tc.TxCounter(tmp_path / tc.FILE_NAME, carrier=lambda: carrier["hz"], clock=clock, **kw)
    return c, clock, carrier


def emit(c, clock, owner, seconds, state="TX"):
    c.on_ptt(Snap(state, owner))
    clock.t += seconds
    c.on_ptt(Snap("RX", None))


def test_secondes_rangees_par_client_et_par_bande(tmp_path):
    c, clock, carrier = make(tmp_path)
    c.note("phone", "app")
    emit(c, clock, "phone", 10.4)
    c.note("car", "auto")
    carrier["hz"] = 145_500_000
    emit(c, clock, "car", 5.0)
    c.note("pc", "web", "firefox")
    emit(c, clock, "pc", 3.0)
    emit(c, clock, "inconnu", 2.0)                              # aucune commande notée : « autre »
    d = c.snapshot()
    assert d["clients"]["android"] == 10 and d["clients"]["android_auto"] == 5 and d["clients"]["autre"] == 2
    assert d["clients"]["web"]["firefox"] == 3
    assert d["bandes"]["40m"] == 10 and d["bandes"]["2m"] == 10                 # 2 m depuis la deuxième émission
    assert tc.total(d) == sum(d["bandes"].values()) == 20
    on_disk = json.loads((tmp_path / tc.FILE_NAME).read_text(encoding="utf-8"))   # écrit au retour en réception
    assert tc.parse(on_disk) == d


def test_emission_locale_et_prise_non_confirmee_non_comptees(tmp_path):
    c, clock, _ = make(tmp_path)
    emit(c, clock, None, 30.0)                                   # micro du poste (Q6) : pas de propriétaire
    emit(c, clock, "phone", 30.0, state="KEYING")                # prise pas encore confirmée
    emit(c, clock, "phone", 30.0, state="UNKEYING")              # coupure demandée
    assert tc.total(c.snapshot()) == 0


def test_origine_gardee_pour_la_reprise_de_la_cw(tmp_path):
    c, clock, _ = make(tmp_path)
    c.note("phone", "app")                                       # cw_arm
    emit(c, clock, "phone", 4.0)                                  # signe, PTT relâché (V2)
    emit(c, clock, "phone", 4.0)                                  # reprise sans nouvelle commande
    assert c.snapshot()["clients"]["android"] == 8


def test_fractions_de_seconde_jamais_perdues_pendant_une_emission(tmp_path):
    c, clock, _ = make(tmp_path)
    c.note("phone", "app")
    c.on_ptt(Snap("TX", "phone"))
    for _ in range(10):                                           # passages de la minuterie à 0,7 s d'écart
        clock.t += 0.7
        c._accrue(clock())
    c.on_ptt(Snap("RX", None))
    assert c.snapshot()["clients"]["android"] == 7


def test_relu_au_redemarrage(tmp_path):
    c, clock, _ = make(tmp_path)
    c.note("phone", "app")
    emit(c, clock, "phone", 42)
    c2, _, _ = make(tmp_path)
    assert c2.snapshot()["clients"]["android"] == 42 and c2.snapshot()["bandes"]["40m"] == 42


def test_plantage_pendant_une_emission_perd_au_plus_une_minute(tmp_path):
    """Passerelle tuée en pleine émission : relu au redémarrage, au plus la dernière minute est perdue."""
    async def scenario():
        c, clock, _ = make(tmp_path, flush_s=0.01)
        c.note("phone", "app")
        c.on_ptt(Snap("TX", "phone"))
        stop = asyncio.Event()
        task = asyncio.create_task(c.run(stop))
        clock.t += 61
        await asyncio.sleep(0.2)                                  # la minuterie range et écrit
        clock.t += 30                                             # 30 s de plus, jamais écrites : plantage
        task.cancel()
    asyncio.run(scenario())
    relu, _, _ = make(tmp_path)
    assert relu.snapshot()["clients"]["android"] == 61


@pytest.mark.parametrize("content", ["{abîmé", "[]", '{"v": 2}', '{"v": 1, "clients": {}, "bandes": {"40m": 5}}',
                                     '{"v": 1, "clients": {"android": -3}, "bandes": {}}',
                                     '{"v": 1, "clients": {"android": "12"}, "bandes": {"40m": 12}}'])
def test_fichier_abime_recompte_a_partir_de_zero(tmp_path, events, content):
    (tmp_path / tc.FILE_NAME).write_text(content, encoding="utf-8")
    c, clock, _ = make(tmp_path)
    assert tc.total(c.snapshot()) == 0
    assert (tmp_path / (tc.FILE_NAME + ".abime")).read_text(encoding="utf-8") == content   # copie gardée
    assert [e.code for e in events if e.code == codes.ORT_1021]
    c.note("phone", "app")
    emit(c, clock, "phone", 3)                                     # le compteur continue
    assert tc.read(tmp_path / tc.FILE_NAME)["clients"]["android"] == 3


def test_case_ajoutee_plus_tard_vaut_zero(tmp_path):
    data = tc.empty()
    del data["bandes"]["23cm"]
    del data["clients"]["web"]["opera"]
    data["bandes"]["inconnue"] = 0
    assert tc.parse(data) == tc.empty()


def test_disque_refuse_ne_gene_rien(tmp_path, events):
    (tmp_path / "bloque").mkdir()
    c = tc.TxCounter(tmp_path / "bloque", clock=Clock())          # un DOSSIER à la place du fichier : écriture refusée
    c.note("phone", "app")
    for _ in range(3):
        c.on_ptt(Snap("TX", "phone"))
        c.on_ptt(Snap("RX", None))
    assert len([e for e in events if e.code == codes.ORT_1022]) == 1   # une seule fois par panne


def test_ecouteur_ne_leve_jamais(tmp_path, events):
    def boom():
        raise RuntimeError("fréquence illisible")
    c = tc.TxCounter(tmp_path / tc.FILE_NAME, carrier=boom, clock=Clock())
    c.on_ptt(Snap("TX", "phone"))                                  # aucune exception
    assert [e.code for e in events if e.code == codes.ORT_1022]


# ------------------------------------------------------------------ avec le vrai contrôleur PTT (faux rigctld)

def test_compteur_branche_sur_le_ptt(tmp_path):
    async def scenario(fake):
        async with station(fake) as (ctrl, link, gate):
            c = tc.TxCounter(tmp_path / tc.FILE_NAME, carrier=lambda: ctrl.tx_carrier)
            ctrl.add_listener(c.on_ptt)
            c.note("phone", "web", "edge")
            await ctrl.toggle("phone")
            hb = asyncio.create_task(beating(ctrl, "phone"))
            assert ctrl.tx_carrier == 14_200_000
            await asyncio.sleep(1.2)
            await ctrl.toggle("phone")
            hb.cancel()
            assert state_is(ctrl, "RX") and fake.ptt == 0
            await c.close()
            d = tc.read(tmp_path / tc.FILE_NAME)
            assert d["clients"]["web"]["edge"] >= 1 and d["bandes"]["20m"] == tc.total(d)
    run(scenario)


def test_compteur_en_panne_n_empeche_pas_la_coupure(tmp_path):
    """Test de panne : compteur dont tout échoue (porteuse illisible, disque refusé) ; la coupure se fait quand même."""
    async def scenario(fake):
        async with station(fake) as (ctrl, link, gate):
            (tmp_path / "bloque").mkdir()

            def boom():
                raise RuntimeError("panne")
            c = tc.TxCounter(tmp_path / "bloque", carrier=boom)
            ctrl.add_listener(c.on_ptt)
            await ctrl.toggle("phone")
            await ctrl.force_rx("stop", by="car")
            assert state_is(ctrl, "RX") and fake.ptt == 0 and gate[-1][0] is False
    run(scenario)


# ------------------------------------------------------------------ session : origin transmis au compteur

def _session(role="operator"):
    from types import SimpleNamespace
    from trxstation.gateway.api.session import ControlSession

    async def toggle(client_id):
        return SimpleNamespace(to_dict=lambda: {"state": "TX"})
    ctrl = SimpleNamespace(snapshot=lambda: SimpleNamespace(state="RX", to_dict=lambda: {}), toggle=toggle,
                           config=SimpleNamespace(rig=SimpleNamespace()))
    sent, noted = [], []
    session = ControlSession("phone", ctrl, SimpleNamespace(), None, None, sent.append, role=role)
    session.tx_note = noted.append
    return session, sent, noted


def test_session_note_l_origine_avant_la_prise():
    session, sent, noted = _session()
    asyncio.run(session.on_message('{"cmd":"toggle","id":1,"origin":"auto"}'))
    asyncio.run(session.on_message('{"cmd":"toggle","id":2}'))
    assert noted == ["auto", None] and sent[-1]["ok"]


def test_session_compteur_en_panne_n_empeche_pas_la_prise():
    session, sent, _ = _session()

    def boom(origin):
        raise RuntimeError("panne")
    session.tx_note = boom
    asyncio.run(session.on_message('{"cmd":"toggle","id":3,"origin":"app"}'))
    assert sent[-1]["ok"] is True


def test_visiteur_jamais_note():
    session, sent, noted = _session(role="listener")
    asyncio.run(session.on_message('{"cmd":"toggle","id":4,"origin":"web"}'))
    assert noted == []


def test_start_api_never_shadows_its_parameters():
    """Étape 552 : une fonction locale `tx_counter` de la sonde réseau écrasait le compteur passé à `_start_api` :
    toutes les émissions comptées en « autre » (AttributeError rattrapée, ORT-1022). Aucun nom local ne reprend
    celui d'un paramètre."""
    import ast
    from pathlib import Path
    import trxstation.gateway.main as gw
    tree = ast.parse(Path(gw.__file__).read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_start_api")
    params = {a.arg for a in fn.args.args + fn.args.kwonlyargs}
    local = set()
    for node in ast.walk(fn):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node is not fn:
            local.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            local.add(node.id)
    assert "tx_counter" in params
    assert not params & local, params & local
