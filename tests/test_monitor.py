# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""trx-monitor : tout ce qui ne dépend pas de Textual est testé ici ; le test de fumée de
l'interface ne tourne que si Textual est installé (sinon il ne fait rien)."""
import asyncio
import contextlib
import io
import sys
import threading

from trxstation import config as cfgmod
from trxstation.devtools.fake_rigctld import FakeRigctld
from trxstation.monitor.actions import stop_tx
from trxstation.monitor.main import main
from trxstation.monitor.model import (EventLog, Snapshot, SystemInfo, build_panels, format_duration,
                                      format_frequency, render_plain, s_meter_bar, s_meter_text)
from trxstation.monitor.source import StatusSource, read_system_info
from trxstation.setup_wizard import dummy_config
from trxstation.status import GatewayStatus, write_status
from trxstation.supervisor.state import StateStore


def status(state="RX", owner=None, clients=(), fault="", cut="", remaining=None, warn=False,
           connected=True, freq=14_200_000, strength=-12, seq=1, pid=42):
    return GatewayStatus(
        pid=pid, seq=seq, written_at=0.0,
        ptt={"state": state, "owner": owner, "fault": fault, "last_cut_reason": cut,
             "tot_remaining_s": remaining, "tot_warning": warn},
        rig={"connected": connected, "frequency_hz": freq, "mode": "USB", "passband_hz": 2400,
             "strength_db": strength, "last_error": ""},
        clients=list(clients))


def snap(st, fresh=True, stale_s=0.5, safe=None, system=SystemInfo()):
    return Snapshot(status=st, gateway_fresh=fresh, stale_s=stale_s, safe_mode=safe, system=system)


def panel(snapshot, key):
    return {p.key: p for p in build_panels(snapshot)}[key]


def row(p, label):
    return next(r for r in p.rows if r.label == label)


# --------------------------------------------------------------------------- formats

def test_formats():
    assert format_frequency(14_200_000) == "14 200 000 Hz" and format_frequency(7_074_000) == "7 074 000 Hz"
    assert format_frequency(None) == "--"
    assert [s_meter_text(v) for v in (None, 0, 20, -6, -48, -54, -100)] == ["--", "S9", "S9+20 dB", "S8", "S1", "S0", "S0"]
    assert s_meter_bar(None) == "░" * 20 and s_meter_bar(60) == "█" * 20 and s_meter_bar(-90) == "░" * 20
    bars = [s_meter_bar(v).count("█") for v in range(-54, 61, 6)]
    assert bars == sorted(bars) and all(len(s_meter_bar(v)) == 20 for v in range(-60, 70, 10))
    assert format_duration(None) == "--" and format_duration(3 * 3600 + 5 * 60) == "3 h 05 min"
    assert format_duration(2 * 86400 + 60) == "2 j 0 h 01 min"


# --------------------------------------------------------------------------- panneaux

def test_radio_panel_in_reception():
    p = panel(snap(status()), "radio")
    assert (row(p, "PTT").text, row(p, "PTT").level) == ("RÉCEPTION", "ok")
    assert row(p, "Fréquence").text == "14 200 000 Hz" and row(p, "Mode").text == "USB"
    assert row(p, "Filtre").text == "2400 Hz" and row(p, "S-mètre").text.startswith("S7")
    assert not any(r.label == "TOT" for r in p.rows)


def test_radio_panel_in_transmission_with_tot_warning():
    p = panel(snap(status("TX", owner="phone", remaining=8.4, warn=True)), "radio")
    assert (row(p, "PTT").text, row(p, "PTT").level) == ("ÉMISSION", "bad")
    assert (row(p, "TOT").text, row(p, "TOT").level) == ("8 s restantes", "warn")
    p = panel(snap(status("TX", owner="phone", remaining=60)), "radio")
    assert row(p, "TOT").level == "info"


def test_stale_data_is_never_shown_as_live():
    p = panel(snap(status("TX", owner="phone"), fresh=False, stale_s=5), "radio")
    assert row(p, "PTT").text == "ÉMISSION ?" and row(p, "PTT").level == "bad"
    assert row(p, "Fréquence").level == "dim"
    p = panel(snap(status("RX"), fresh=False, stale_s=5), "radio")
    assert row(p, "PTT").text == "RÉCEPTION ?" and row(p, "PTT").level == "warn"


def test_absent_gateway():
    s = snap(None, fresh=False, stale_s=None)
    assert row(panel(s, "radio"), "Poste").level == "bad"
    assert "ABSENTE" in row(panel(s, "sante"), "Passerelle openRemoteTRX").text
    assert panel(s, "connexion").rows[0].level == "dim"


def test_sante_panel_alarms():
    p = panel(snap(status(fault="unkey_failed", connected=False), fresh=False, stale_s=5.4,
                   safe="trop de redémarrages"), "sante")
    assert row(p, "Passerelle openRemoteTRX").text.startswith("FIGÉE depuis 5 s") and row(p, "Passerelle openRemoteTRX").level == "bad"
    assert row(p, "Service Hamlib (rigctld)").text == "INJOIGNABLE" and row(p, "Service Hamlib (rigctld)").level == "bad"
    assert "unkey_failed" in row(p, "Défaut PTT").text and row(p, "Défaut PTT").level == "bad"
    assert row(p, "Mise en sécurité").text.startswith("OUI : trop de") and row(p, "Mise en sécurité").level == "bad"
    healthy = panel(snap(status()), "sante")
    assert [r.level for r in healthy.rows] == ["ok", "ok", "ok", "ok"]


def test_connexion_panel_translates_cut_reasons():
    p = panel(snap(status("TX", owner="phone", clients=("phone", "car"), cut="heartbeat")), "connexion")
    assert row(p, "Clients").text == "phone, car" and row(p, "Émetteur").text == "phone"
    assert row(p, "Dernière coupure").text == "perte du heartbeat du client"
    p = panel(snap(status(cut="raison_inconnue")), "connexion")
    assert row(p, "Dernière coupure").text == "raison_inconnue" and row(p, "Clients").text == "aucun"


def test_materiel_panel_levels():
    def temp_level(t):
        return row(panel(snap(status(), system=SystemInfo(temp_c=t)), "materiel"), "Température").level
    assert [temp_level(t) for t in (None, 50, 72, 85)] == ["dim", "ok", "warn", "bad"]
    p = panel(snap(status(), system=SystemInfo(55.0, 0.42, 812.0, 7200)), "materiel")
    assert row(p, "Utilisation du processeur").text == "-- · charge moyenne sur 1 min 0,42" and row(p, "Mémoire RAM libre").text == "812 Mo"
    assert row(p, "En fonctionnement depuis").text == "2 h 00 min"
    assert p.title == "Ordinateur"                                  # nom inconnu
    named = panel(snap(status(), system=SystemInfo(host="minix")), "materiel")
    assert named.title == "Ordinateur minix"


def test_render_plain_is_aligned_and_complete():
    text = render_plain(build_panels(snap(status("TX", owner="phone", remaining=30))))
    for title in ("== Radio ==", "== Connexion ==", "== Santé ==", "== Ordinateur =="):
        assert title in text
    assert "  PTT       : ÉMISSION" in text and "  Fréquence : 14 200 000 Hz" in text   # libellés alignés


def test_audio_panel():
    st = status()
    assert row(panel(snap(st), "audio"), "Audio").level == "dim"                    # audio inactif : pas de donnée
    st.audio = {"rx_db": -30, "tx_db": -90, "gate_open": False, "listeners": 2, "rx_dropped": 0,
                "tx_dropped_not_owner": 0}
    p = panel(snap(st), "audio")
    assert row(p, "Porte micro").text == "fermée" and row(p, "Porte micro").level == "ok"
    assert row(p, "Écoutes du poste").text == "2" and "-30 dBFS" in row(p, "Niveau BF reçu du poste").text
    st.audio.update(rx_frames=1500, tx_frames=240)
    assert "capturées 1500" in row(panel(snap(st), "audio"), "Trames").text and "passées au poste 240" in row(panel(snap(st), "audio"), "Trames").text
    st.audio.pop("rx_frames"), st.audio.pop("tx_frames")
    assert row(p, "Pertes").level == "dim"
    st.audio.update(gate_open=True, tx_db=-12, tx_dropped_not_owner=4)
    p = panel(snap(st), "audio")
    assert row(p, "Porte micro").text.startswith("OUVERTE") and row(p, "Porte micro").level == "bad"
    assert row(p, "Niveau BF émis vers le poste").level == "bad" and row(p, "Pertes").level == "warn"
    p = panel(snap(st, fresh=False), "audio")
    assert row(p, "Niveau BF reçu du poste").level == "dim"                                       # donnée périmée : grisée
    assert [pn.key for pn in build_panels(snap(st))] == ["radio", "audio", "connexion", "sante", "materiel", "reseau"]


def test_audio_panel_breizh_row():
    st = status()
    st.audio = {"rx_db": -30, "tx_db": -90, "gate_open": False}
    assert not [r for r in panel(snap(st), "audio").rows if r.label == "Breizh"]          # station sans Breizh
    st.breizh = {"state": "ready", "route": "breizh", "bypass": False, "rtt_ms": 3, "late": 0, "lost": 0,
                 "reactivate_in_s": None}
    r = row(panel(snap(st), "audio"), "Breizh Audio")
    assert r.level == "ok" and "prêt" in r.text and "aller-retour 3 ms" in r.text
    st.breizh.update(state="fallback", route="direct", late=7, reactivate_in_s=42)
    r = row(panel(snap(st), "audio"), "Breizh Audio")
    assert r.level == "bad" and "REPLI" in r.text and "7 bloc(s)" in r.text and "retour dans 42 s" in r.text
    assert row(panel(snap(st, fresh=False), "audio"), "Breizh Audio").level == "dim"


# --------------------------------------------------------------------------- journal

def test_event_log_reports_changes_only():
    clock = iter(f"12:00:{i:02d}" for i in range(100))
    log = EventLog(now_text=lambda: next(clock))
    assert log.observe(snap(status())) == ["12:00:00  trx-monitor démarré"]
    assert log.observe(snap(status())) == []

    lines = log.observe(snap(status("TX", owner="phone", clients=("phone",))))
    assert any("PTT RX → TX (client phone)" in l for l in lines) and any("client connecté : phone" in l for l in lines)

    lines = log.observe(snap(status("RX", clients=("phone",), cut="tot")))
    assert any("PTT TX → RX" in l for l in lines) and any("coupure : TOT dépassé" in l for l in lines)
    assert log.observe(snap(status("RX", clients=("phone",), cut="tot"))) == []   # même raison : pas répétée

    lines = log.observe(snap(status("RX", clients=(), cut="tot", fault="unkey_failed", connected=False),
                             fresh=False, safe="x"))
    joined = " | ".join(lines)
    for expected in ("client déconnecté : phone", "PASSERELLE FIGÉE", "RIGCTLD INJOIGNABLE",
                     "DÉFAUT PTT : unkey_failed", "STATION MISE EN SÉCURITÉ : x"):
        assert expected in joined, expected
    lines = log.observe(snap(status(), fresh=True))
    assert any("passerelle active" in l for l in lines) and any("défaut PTT effacé" in l for l in lines)
    assert any("station réactivée" in l for l in lines)


def test_event_log_is_bounded():
    log = EventLog(limit=5)
    for i in range(20):
        log.observe(snap(status(clients=(f"c{i}",))))
    assert len(log.lines) == 5


# --------------------------------------------------------------------------- sources

def test_status_source_freshness_follows_seq_changes(tmp_path):
    path, now = tmp_path / "s.json", [100.0]
    source = StatusSource(path, tmp_path / "state", stale_after_s=2.0, clock=lambda: now[0],
                          system_reader=lambda: SystemInfo())
    s = source.poll()
    assert s.status is None and not s.gateway_fresh and s.stale_s is None
    write_status(path, status(seq=1))
    assert source.poll().gateway_fresh
    now[0] += 1.0
    assert source.poll().gateway_fresh                      # seq inchangé depuis 1 s : encore tolérée
    now[0] += 2.0
    s = source.poll()
    assert not s.gateway_fresh and 2.9 < s.stale_s < 3.1    # figée depuis 3 s
    write_status(path, status(seq=2))
    assert source.poll().gateway_fresh                      # elle repart
    StateStore(tmp_path / "state").set_safe_mode("test")
    assert source.poll().safe_mode == "test"


def test_poll_once_detects_frozen_gateway(tmp_path):
    path = tmp_path / "s.json"
    write_status(path, status(seq=1))
    frozen = StatusSource(path, tmp_path / "st", sleep=lambda s: None, system_reader=lambda: SystemInfo())
    s = frozen.poll_once(0.6)
    assert not s.gateway_fresh and s.stale_s == 0.6

    def advance(_):
        write_status(path, status(seq=2))                   # la passerelle écrit pendant l'attente
    alive = StatusSource(path, tmp_path / "st", sleep=advance, system_reader=lambda: SystemInfo())
    s = alive.poll_once(0.6)
    assert s.gateway_fresh and s.status.seq == 2
    missing = StatusSource(tmp_path / "absent.json", tmp_path / "st", sleep=lambda s: None,
                           system_reader=lambda: SystemInfo())
    assert missing.poll_once().status is None


def test_read_system_info(tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "meminfo").write_text("MemTotal: 4000000 kB\nMemAvailable: 2048000 kB\n")
    (proc / "loadavg").write_text("0.35 0.20 0.10 1/200 999\n")
    (proc / "uptime").write_text("3600.55 7000.1\n")
    chip = tmp_path / "sys" / "class" / "hwmon" / "hwmon3"
    chip.mkdir(parents=True)
    (chip / "name").write_text("coretemp\n")
    (chip / "temp1_input").write_text("47500\n")
    info = read_system_info(str(proc), str(tmp_path / "sys"))
    assert (info.temp_c, info.load1, info.mem_available_mb, info.uptime_s) == (47.5, 0.35, 2000.0, 3600.55)
    empty = read_system_info(str(tmp_path / "rien"), str(tmp_path / "rien"))
    assert empty == SystemInfo(host=empty.host, cpu_count=empty.cpu_count)                   # nom de l'ordinateur lu partout


# --------------------------------------------------------------------------- STOP TX

class ServerThread:
    def __init__(self):
        self.fake, self.loop, self.thread = FakeRigctld(), None, None

    def start(self):
        ready = threading.Event()

        def target():
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)
            self.loop.run_until_complete(self.fake.start())
            ready.set()
            self.loop.run_forever()
        self.thread = threading.Thread(target=target, daemon=True)
        self.thread.start()
        assert ready.wait(5)
        return self

    def stop(self):
        asyncio.run_coroutine_threadsafe(self.fake.stop(), self.loop).result(5)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)


def test_stop_tx_cuts_transmission_and_reports_failure():
    srv = ServerThread().start()
    try:
        cfg = dummy_config()
        cfg.network.rigctld_port = srv.fake.port
        srv.fake.ptt = 1
        ok, message = stop_tx(cfg)
        assert ok and srv.fake.ptt == 0 and "PTT coupé" in message
        assert srv.fake.ptt_commands == [0]                     # ne sait envoyer que « T 0 »
        srv.fake.ptt, srv.fake.ignore_unkey = 1, True
        ok, message = stop_tx(cfg)
        assert not ok and "ÉCHEC" in message
    finally:
        srv.stop()
    cfg.network.rigctld_port = 1
    assert stop_tx(cfg)[0] is False


# --------------------------------------------------------------------------- ligne de commande

def _config_file(tmp_path):
    cfg = dummy_config()
    cfg.supervisor.status_path = str(tmp_path / "status.json")
    cfg.supervisor.state_dir = str(tmp_path / "state")
    path = tmp_path / "station.toml"
    path.write_text(cfgmod.render_toml(cfg), encoding="utf-8")
    return path


def test_main_once_prints_snapshot(tmp_path):
    config = _config_file(tmp_path)
    write_status(tmp_path / "status.json", status("RX", clients=("phone",)))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(["--once", "--config", str(config)])
    text = out.getvalue()
    assert code == 0 and "== Radio ==" in text and "14 200 000 Hz" in text
    assert "FIGÉE" in text                                    # personne n'écrit : seq ne bouge pas


def test_main_rejects_invalid_config(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text("[rig]\nmodel = 0\n", encoding="utf-8")
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        assert main(["--once", "--config", str(bad)]) == 2
    assert "Configuration invalide" in err.getvalue()


def test_main_without_textual_explains_how_to_install(tmp_path):
    config = _config_file(tmp_path)
    saved = sys.modules.get("trxstation.monitor.app", "absent")
    sys.modules["trxstation.monitor.app"] = None              # force ImportError, Textual installé ou non
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            assert main(["--config", str(config)]) == 3
    finally:
        if saved == "absent":
            del sys.modules["trxstation.monitor.app"]
        else:
            sys.modules["trxstation.monitor.app"] = saved
    assert "Textual" in err.getvalue() and "--once" in err.getvalue()


# --------------------------------------------------------------------------- interface (si Textual est installé)

def test_textual_app_smoke(tmp_path):
    """Non exécuté dans mon environnement (Textual absent) : à valider chez toi."""
    try:
        from trxstation.monitor.app import MonitorApp, render_markup
    except ImportError:
        return
    write_status(tmp_path / "status.json", status("RX", clients=("phone",)))
    source = StatusSource(tmp_path / "status.json", tmp_path / "state", system_reader=lambda: SystemInfo())
    stops = []

    def fake_stop():
        stops.append(True)
        return True, "PTT coupé"
    assert "\\[" in render_markup(panel(snap(status(clients=("a[b]",))), "connexion"))   # crochets échappés

    async def scenario():
        app = MonitorApp(source, fake_stop, interval_s=0.05)
        async with app.run_test() as pilot:
            await pilot.pause(0.3)
            await pilot.press("s")
            await pilot.pause(0.3)
        assert stops == [True]
        assert any("trx-monitor démarré" in line for line in app.events.lines)
    asyncio.run(scenario())


def test_connexion_panel_lists_operators_and_listeners_read_only():
    from dataclasses import replace
    st = replace(status(clients=("phone",)), presence={
        "listeners": 2, "max_listeners": 5, "grace_remaining_s": 42, "suspended": {"reason": "processeur à 87 °C", "locked": True},
        "connections": [{"id": "phone", "pseudo": "Kriss", "role": "operator", "source": "192.0.2.10", "since_s": 3725},
                        {"id": "club1", "pseudo": "Club", "role": "listener", "source": "198.51.100.7", "since_s": 125}]})
    p = panel(snap(st), "connexion")
    assert row(p, "Visiteurs").text == "2 / 5"
    assert row(p, "Écoute suspendue").text == "processeur à 87 °C (réouverture à la main)"
    assert row(p, "Opérateur absent").text == "visiteurs déconnectés dans 42 s"
    assert row(p, "Opérateur").text == "Kriss (phone, 192.0.2.10, 01:02)"
    assert row(p, "Visiteur").text == "Club (club1, 198.51.100.7, 00:02)"
    closed = panel(snap(replace(status(), presence={"listeners": 0, "max_listeners": 0, "connections": []})), "connexion")
    assert row(closed, "Visiteurs").text == "écoute fermée"
    assert not [r for r in panel(snap(status()), "connexion").rows if r.label == "Visiteurs"]    # ancienne passerelle : rien


def test_connexion_panel_says_who_is_connected_with_which_device():
    # Étape 241 : type d'appareil, qui émet, écoutes qui ne sont pas des connexions (outil local), Breizh reliée
    from dataclasses import replace
    st = replace(status(state="TX", owner="S25", clients=("S25", "PC")), presence={
        "operators": 2, "listeners": 1, "max_listeners": 3, "connections": [
            {"id": "S25", "pseudo": "Bob", "role": "operator", "source": "10.0.0.5", "since_s": 600, "agent": "android 0.66.0"},
            {"id": "PC", "pseudo": "Bob", "role": "operator", "source": "192.0.2.21", "since_s": 60, "agent": "page Windows"},
            {"id": "club", "pseudo": "Club", "role": "listener", "source": "198.51.100.7", "since_s": 0, "agent": ""}]},
        audio={"listeners": 4}, breizh={"state": "active", "route": "breizh"})
    p = panel(snap(st), "connexion")
    ops = [r for r in p.rows if r.label == "Opérateur"]
    assert ops[0].text == "Bob (S25, application Android 0.66.0, 10.0.0.5, 00:10) · ÉMET" and ops[0].level == "bad"
    assert ops[1].text == "Bob (PC, page web (Windows), 192.0.2.21, 00:01)" and ops[1].level == "info"
    assert row(p, "Visiteur").text == "Club (club, 198.51.100.7, 00:00)"
    assert row(p, "Autres écoutes").text.startswith("1 (outil")
    assert row(p, "Application").text == "Breizh Audio Box reliée"
    quiet = replace(st, audio={"listeners": 3}, breizh={"state": "connecting"})
    assert not [r for r in panel(snap(quiet), "connexion").rows if r.label in ("Autres écoutes", "Application")]


def test_a_client_that_never_answered_the_network_probe_is_not_an_outage():
    from dataclasses import replace
    st = replace(status(), net={"enabled": True, "clients": [
        {"id": "diffusion-poc", "role": "listener", "agent": "", "level": "red", "outage": False, "silent": True}]})
    r = panel(snap(st), "reseau").rows[0]
    assert "mesure indisponible" in r.text and r.level == "dim"


def test_network_panel_and_events():
    """Sonde de qualité réseau : une ligne par client, sondes, dernière coupure, profil VPN ; touche n = détail."""
    from dataclasses import replace
    assert panel(snap(status()), "reseau").rows[0].text.startswith("absente")
    net = {"enabled": True,
           "clients": [{"id": "phone", "role": "operator", "agent": "android 0.53.0", "net_type": "4g", "level": "orange",
                        "loss_pct": 3.3, "rtt_ms": 180, "outage": False},
                       {"id": "club1", "role": "listener", "agent": "", "net_type": None, "level": "green",
                        "loss_pct": 0.0, "rtt_ms": 40, "outage": True},
                       {"id": "s25", "role": "operator", "agent": "android 0.54.0", "net_type": "4g", "level": "green",
                        "loss_pct": 0.0, "rtt_ms": 60, "outage": False, "rsrp_dbm": -98, "signal_level": 3}],
           "probes": {"lan": {"address": "192.168.1.254", "method": "icmp", "ok": True, "loss_pct": 0.0, "rtt_ms": 2},
                      "internet": {"address": "1.1.1.1", "method": "tcp", "ok": False, "loss_pct": 60.0, "rtt_ms": None}},
           "vpn": [{"address": "192.168.27.2", "kind": "same_time", "agents": ["page Windows", "android"]}],
           "last_outage": {"end_ms": 1_762_700_006_000, "duration_ms": 6000, "diagnosis": "vpn_shared",
                           "basis": ["regular_pattern"], "agent": "android"}}
    st = replace(status(), net=net)
    rows = {r.label: r for r in panel(snap(st), "reseau").rows}
    assert rows["phone"].level == "warn" and "MOYENNE · 4G · perte 3.3 % · 180 ms · android 0.53.0" == rows["phone"].text
    assert rows["club1 (visiteur)"].text.startswith("COUPURE") and rows["club1 (visiteur)"].level == "bad"
    assert rows["s25"].text.endswith("· radio -98 dBm 3/4")
    assert rows["Box"].text == "répond · ping · 2 ms" and rows["Internet"].level == "bad"
    assert "profil VPN probablement partagé" in rows["Dernière coupure"].text and rows["PROFIL VPN"].level == "bad"
    assert "192.168.1.254" not in rows["Box"].text
    detail = {r.label: r for r in build_panels(snap(st), net_detail=True)[-1].rows}
    assert "192.168.1.254" in detail["Box"].text and "regular_pattern" in detail["Dernière coupure"].text
    log = EventLog(now_text=lambda: "12:00:00")
    log.observe(snap(status()))
    lines = log.observe(snap(st))
    assert any("coupure réseau de 6 s (android) : profil VPN" in line for line in lines)
    assert any("PROFIL VPN PROBABLEMENT PARTAGÉ (192.168.27.2)" in line for line in lines)
    assert log.observe(snap(st)) == []                                       # rien de neuf : aucune ligne


def test_audio_panel_selcall_rows():
    st = status()
    st.audio = {"rx_db": -30, "tx_db": -90, "gate_open": False}
    assert not [r for r in panel(snap(st), "audio").rows if r.label == "SELCALL"]         # fonction absente
    st.selcall = {"state": "standby", "code": "4721", "last_call": None, "sending": "", "frames_valid": 0,
                  "frames_rejected": 3}
    p = panel(snap(st), "audio")
    assert row(p, "SELCALL").text == "veille · code 4721" and row(p, "SELCALL").level == "info"
    assert "rejetées 3" in row(p, "Appels").text
    st.selcall.update(state="open", last_call={"code": "4721", "delta_hz": -42.4, "snr_db": 14.2, "at": 0.0})
    p = panel(snap(st), "audio")
    assert row(p, "SELCALL").level == "warn" and "OUVERT" in row(p, "SELCALL").text
    assert "dernier appel 4721" in row(p, "Appels").text and "Δ -42 Hz" in row(p, "Appels").text
    st.selcall.update(sending="2/3")
    assert row(panel(snap(st), "audio"), "SELCALL").level == "bad"
    assert row(panel(snap(st, fresh=False), "audio"), "SELCALL").level == "dim"


# --------------------------------------------------------------------------- rubrique SDR (étape 346)

SDR_STATE = {"state": "running", "driver": "sdrplay", "serial": "1705TEST", "ant": "A", "dfreq": 7_074_000, "mode": "USB",
             "dbw": 2700, "fs": 2_000_000, "center": 7_100_000, "lna": 4, "gr": 40, "agc": True, "gain_db": 31.6,
             "overload": 0, "overloads": 2, "audio": True, "cpu_total": 12.4, "mem_mb": 85.2, "load": 0, "t": 1000}


def _sdr_panel(sd, now=1002.0):
    from trxstation.monitor.model import Snapshot, _sdr_panel as build
    return build(Snapshot(status=None, gateway_fresh=True, stale_s=None, safe_mode=None, sdr=sd), now=now)


def test_sdr_panel_absent_or_forgotten():
    assert _sdr_panel(None) is None and _sdr_panel({}) is None
    assert _sdr_panel(dict(SDR_STATE), now=1000 + 2 * 86400) is None          # hors service depuis plus d'un jour
    assert all(p.key != "sdr" for p in build_panels(snap(status())))


def test_sdr_panel_running():
    p = _sdr_panel(dict(SDR_STATE))
    rows = {r.label: r for r in p.rows}
    assert p.title == "SDR" and rows["État"].text == "en service" and rows["État"].level == "ok"
    assert rows["Récepteur"].text == "SDRplay RSP · n° 1705TEST · antenne A"
    assert rows["Fréquence écoutée"].text == "7 074 000 Hz · USB · filtre 2700 Hz"
    assert rows["Largeur"].text == "2 MHz autour de 7 100 000 Hz"
    assert rows["Gain"].text == "LNA 4 · FI automatique · gain réel 32 dB"
    assert rows["Surcharge"].text == "non (2 depuis le démarrage)" and rows["Surcharge"].level == "warn"
    assert rows["Écoute"].text.startswith("son démodulé")
    assert rows["Charge du module"].text == "12 % du processeur · 85 Mo"


def test_sdr_panel_alarms():
    rows = {r.label: r for r in _sdr_panel({**SDR_STATE, "overload": 1}).rows}
    assert rows["Surcharge"].level == "bad" and rows["Surcharge"].text.startswith("EN COURS")
    rows = {r.label: r for r in _sdr_panel({**SDR_STATE, "load": 2, "load_reason": "station chargée"}).rows}
    assert rows["État"].text == "bridé (niveau 2) : station chargée" and rows["État"].level == "warn"
    rows = {r.label: r for r in _sdr_panel({**SDR_STATE, "state": "error", "detail": "SDR absent"}).rows}
    assert rows["État"].text == "en erreur : SDR absent" and rows["État"].level == "bad"
    rows = {r.label: r for r in _sdr_panel({**SDR_STATE, "agc": False, "driver": "rtlsdr"}).rows}
    assert rows["Gain"].text.startswith("LNA 4 · FI manuelle (40 dB de réduction)")
    assert "antenne" not in rows["Récepteur"].text                               # RTL-SDR : pas de choix d'antenne
    stale = _sdr_panel(dict(SDR_STATE), now=1000 + 120)
    assert stale.rows[0].text == "module muet depuis 2 min 00 s" and {r.level for r in stale.rows} == {"dim"}


def test_sdr_panel_background_channels_and_analysis():
    """Étape 631 (S1c-3) : canaux de fond (mêmes mots que la page) et analyse du signal qui réserve le SDR."""
    chans = [{"id": 1, "freq_hz": 14_230_000, "mode": "usb", "usage": "sstv", "state": "actif", "reason": None},
             {"id": 2, "freq_hz": 7_074_000, "mode": "usb", "usage": "ft8:bob", "state": "suspendu", "reason": "charge"},
             {"id": 3, "freq_hz": 3_735_000, "mode": "lsb", "usage": "sstv", "state": "suspendu", "reason": "inconnu"}]
    rows = {r.label: r for r in _sdr_panel({**SDR_STATE, "channels": chans[:1]}).rows}
    assert rows["Canaux de fond"].text == "SSTV 14.230 MHz USB en service" and rows["Canaux de fond"].level == "ok"
    assert "Analyse du signal" not in rows
    rows = {r.label: r for r in _sdr_panel({**SDR_STATE, "channels": chans}).rows}
    assert rows["Canaux de fond"].text == ("SSTV 14.230 MHz USB en service · FT8 7.074 MHz USB en attente (station trop "
                                           "chargée) · SSTV 3.735 MHz LSB en attente (pas encore disponible)")
    assert rows["Canaux de fond"].level == "warn"
    rows = {r.label: r for r in _sdr_panel({**SDR_STATE, "channels": [], "analysis": {"paused": False, "mode": "A"}}).rows}
    assert "Canaux de fond" not in rows and rows["Analyse du signal"].text.startswith("en cours (mode A)")
    stale = {r.label: r for r in _sdr_panel({**SDR_STATE, "channels": chans}, now=1000 + 120).rows}
    assert stale["Canaux de fond"].level == "dim"
    from trxstation.i18n import Translator
    from trxstation.monitor.model import sdr_channels
    assert sdr_channels({"channels": chans[:1]}, Translator("en", "monitor")) == [("SSTV 14.230 MHz USB in use", "ok")]
    assert sdr_channels({"channels": "x"}) == [] and sdr_channels({}) == []
    many = sdr_channels({"channels": chans[:1] * 10})
    assert len(many) == 9 and many[-1][0] == "… et 2 autres"


def test_sdr_panel_is_read_from_the_state_dir(tmp_path):
    import json
    from trxstation.monitor.source import StatusSource
    (tmp_path / "sdr").mkdir()
    (tmp_path / "sdr" / "status.json").write_text(json.dumps(SDR_STATE), encoding="utf-8")
    source = StatusSource(tmp_path / "absent.json", tmp_path, system_reader=SystemInfo)
    assert source.poll().sdr["serial"] == "1705TEST"


def test_network_detail_is_a_button_not_a_row():
    st = status()
    st.net = {"clients": [], "probes": {"lan": {"ok": True, "method": "icmp", "rtt_ms": 1, "address": "192.168.1.254"}}}
    rows = build_panels(snap(st))[-1].rows
    assert all("touche" not in r.text and r.label != "Détail" for r in rows)


# --------------------------------------------------------------------------- utilisation du processeur (étape 348)

def test_cpu_row_shows_a_percentage_of_all_cores_and_the_load_average_apart():
    from trxstation.i18n import Translator
    from trxstation.monitor.model import cpu_row
    r = cpu_row(SystemInfo(load1=1.16, cpu_pct=14.4, cpu_count=8))
    assert r.label == "Utilisation du processeur" and r.text == "14 % (8 cœurs) · charge moyenne sur 1 min 1,16" and r.level == "ok"
    assert cpu_row(SystemInfo(cpu_pct=80, cpu_count=4)).level == "warn"
    assert cpu_row(SystemInfo(cpu_pct=95, cpu_count=4)).level == "bad"
    assert cpu_row(SystemInfo(cpu_count=4)).text == "4 cœurs" and cpu_row(SystemInfo(cpu_count=4)).level == "dim"
    assert cpu_row(SystemInfo()).text == "--"                                       # Windows sans mesure : rien d'inventé
    en = cpu_row(SystemInfo(load1=1.16, cpu_pct=14.4, cpu_count=8), Translator("en", "monitor"))
    assert en.text == "14 % (8 cores) · 1 min load average 1.16"


def test_cpu_percentage_is_measured_between_two_polls(tmp_path, monkeypatch):
    from trxstation.hostinfo import CpuMeter
    monkeypatch.setattr("trxstation.hostinfo._windows", lambda: False)     # /proc simulé, même sous Windows
    proc = tmp_path / "proc"
    proc.mkdir()
    stat = proc / "stat"
    stat.write_text("cpu  100 0 100 800 0 0 0 0 0 0\n")
    meter = CpuMeter(proc)
    assert read_system_info(str(proc), str(tmp_path), cpu=meter).cpu_pct is None       # première lecture
    stat.write_text("cpu  150 0 150 900 0 0 0 0 0 0\n")                                 # 100 occupés sur 200
    info = read_system_info(str(proc), str(tmp_path), cpu=meter)
    assert info.cpu_pct == 50.0 and info.cpu_count and info.cpu_count >= 1
