# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Alertes du superviseur lisibles par un opérateur (étape 419, relecture des alertes ntfy) : message du catalogue
rempli par ses variables, traduit, sans nom interne, exception Python ni numéro de série du poste."""
from __future__ import annotations

from trxstation.errors import codes, emit
from trxstation.supervisor import notify
from trxstation.supervisor.rigctl import RigProbe
from trxstation.i18n.text import Text
from trxstation.supervisor.texts import Titles, looks_internal, port_label, short_cause
from test_supervisor_core import W


def rendered(w, lang):
    """Messages et marches à suivre des alertes envoyées, rendus dans `lang` (variables gardées par le faux notify)."""
    return w.rendered[lang]


def world(tmp_path, **kw):
    w = W(tmp_path, **kw)
    w.rendered = {"fr": [], "en": [], "de": [], "es": []}
    fake = w.notify

    def notify(code, detail="", key="", **fields):
        fake(code, detail, key, **fields)
        for lang in w.rendered:
            title, message = emit.render(code, lang, **fields)
            e = emit.entry(code)
            texts = e if lang == "fr" else e[lang]
            w.rendered[lang].append(f"{title}\n{message}\n{emit.format_text(texts['preconisation'], lang, **fields)}")
    w.notify = notify
    return w


def test_safety_lockout_on_a_desktop_pc_tells_the_cause_in_plain_words_and_in_the_phone_language(tmp_path):
    """Alerte réelle de l'utilisateur : « 0 redémarrage(s) sans succès : rigctld_down »."""
    w = world(tmp_path, real_rig=True, max_reboots_per_hour=0)
    w.rig = RigProbe(False, error="ConnectionRefusedError(111, 'Connect call failed')")
    w.run(200)
    assert w.store.safe_mode() is not None
    assert codes.ORT_8006 not in w.codes                 # aucun redémarrage n'a lieu : jamais annoncé
    fr = w.rendered["fr"][w.codes.index(codes.ORT_8008)]
    assert "Service Hamlib (rigctld) injoignable" in fr and "redémarrage automatique de l'ordinateur désactivé" in fr
    assert "menu 1.4" in fr and "menu 6.1" in fr
    en = w.rendered["en"][w.codes.index(codes.ORT_8008)]
    assert "Hamlib service (rigctld) unreachable" in en and "automatic restart of the computer disabled" in en
    for lang, texts in w.rendered.items():
        for text in texts:
            assert not looks_internal(text), (lang, text)
            assert "{" not in text, (lang, text)         # aucune variable laissée vide


def test_one_alert_per_fact_the_restart_tells_its_cause(tmp_path):
    w = world(tmp_path, real_rig=True)
    w.rig = RigProbe(False, error="TimeoutError('timed out')")
    w.run(8)
    assert codes.ORT_2005 not in w.codes and w.codes.count(codes.ORT_8001) == 1
    text = w.rendered["fr"][w.codes.index(codes.ORT_8001)]
    assert "Relance du service Hamlib (rigctld)" in text and "Cause : Service Hamlib (rigctld) injoignable" in text


def test_a_real_reboot_is_announced_with_the_quota(tmp_path):
    w = world(tmp_path, real_rig=True, max_reboots_per_hour=3)
    w.rig = RigProbe(False, error="RigctlError('RPRT -5')")
    w.run(120)
    assert codes.ORT_8006 in w.codes and "reboot" in w.calls
    text = w.rendered["fr"][w.codes.index(codes.ORT_8006)]
    assert "(1 sur 3 permis par heure)" in text and "Au-delà de 3 redémarrages" in text


def test_rig_absent_hides_the_serial_number_and_is_repeated_once_an_hour(tmp_path):
    w = world(tmp_path, real_rig=True)
    w.cfg.rig.port = "/dev/serial/by-id/usb-Icom_Inc._IC-7300MK2_13003336-if00-port0"
    w.sup = w.make_supervisor()
    w.port_present = False
    w.rig = RigProbe(False, error="timed out")
    w.run(3000, dt=5)
    assert w.codes.count(codes.ORT_2015) == 1             # 50 min : une seule alerte (une par heure)
    assert all("13003336" not in t for t in w.rendered["fr"])
    assert "port USB du poste" in w.rendered["fr"][w.codes.index(codes.ORT_2015)]


def test_labels():
    assert port_label("COM8") == "COM8" and port_label("/dev/ttyUSB0") == "ttyUSB0"
    assert port_label("/dev/serial/by-id/usb-X_123-if00").render("en") == "rig USB port"
    assert short_cause("ConnectionRefusedError(10061, '…')").render("de") == "Verbindung abgelehnt"
    assert short_cause("TimeoutError('timed out')") == "pas de réponse"
    titles = Titles(["rigctld_down", "gateway_silent", "rigctld_down"])
    assert titles == "Service Hamlib (rigctld) injoignable ; Passerelle muette"
    assert titles.render("en").startswith("Hamlib service (rigctld) unreachable")


def test_ntfy_titles_keep_their_accents():
    import base64
    assert notify.header_title("Station en service") == "Station en service"
    encoded = notify.header_title("Station mise en sécurité")
    assert encoded.startswith("=?UTF-8?B?") and encoded.endswith("?=")
    assert base64.b64decode(encoded[10:-2]).decode("utf-8") == "Station mise en sécurité"
    encoded.encode("ascii")                               # en-tête HTTP : ASCII seulement


def test_the_advice_variables_are_filled_in_the_alert():
    sent = []
    n = notify.Notifier("https://ntfy.example/t", post=lambda url, title, body, prio="": sent.append(body),
                        threaded=False, lang="en")
    n.alert(codes.ORT_8006, problemes=Titles(["rigctld_down"]), n=1, max_par_heure=3)
    assert "Beyond 3 restarts per hour" in sent[0] and "Hamlib service (rigctld) unreachable" in sent[0]


# ---------------------------------------------------------------- étape 419b : passerelle et modules

def _alerts(lang="en"):
    sent = []
    n = notify.Notifier("https://ntfy.example/t", post=lambda url, title, body, prio="": sent.append((title, body)),
                        threaded=False, lang=lang)
    return n, sent


def test_a_free_detail_never_replaces_the_translated_message():
    n, sent = _alerts("de")
    n.alert(codes.ORT_8002, "arrêté 4 fois en moins de 60 s : désactivé", key="cluster", module="cluster", n=4, fenetre_s=60)
    assert "désactivé" not in sent[0][1] and "Modul cluster 4-mal" in sent[0][1]


def test_module_alerts_name_the_function_and_explain_the_exit():
    from trxstation.modules.launcher import exit_label
    from trxstation.modules.supervisor_glue import module_label
    n, sent = _alerts("en")
    n.alert(codes.ORT_6517, "arrêt inattendu (code -9)", key="presence", module=module_label("presence"),
            code_sortie=exit_label(-9), delai_s=2)
    body = sent[0][1]
    assert "Group presence" in body and "killed by the system, signal 9" in body and "menu 6.2" in body
    assert "(waiting)" not in body and module_label("tiers") == "tiers"


def test_gateway_alerts_are_rendered_in_the_phone_language():
    from trxstation.gateway.power import _how_text
    from trxstation.netprobe.probe import diagnosis_label
    n, sent = _alerts("es")
    n.alert(codes.ORT_4501, duree_s=15, appareil="S25", troncon=diagnosis_label("mobile_or_tunnel"))
    n.alert(codes.ORT_2801, par="BOB", comment=_how_text("stop_hold"), relu=Text("station.sup.yes"))
    n.alert(codes.ORT_4023, source=Text("station.console_all_sources"), minutes=15)
    for title, body in sent:
        assert "{" not in body and not looks_internal(body), body
    assert "teléfono, red móvil o túnel" in sent[0][1] and "STOP mantenido" in sent[1][1] and "sí" in sent[1][1]
    assert "varias direcciones" in sent[2][1]


def test_journal_only_codes_never_reach_the_phone():
    """Décision de l'utilisateur (étape 419) : codes jamais émis vers ntfy par la station = journal seulement."""
    for code in (codes.ORT_6001, codes.ORT_6002, codes.ORT_6003, codes.ORT_5036, codes.ORT_7030):
        assert not emit.entry(code)["ntfy_defaut"], code
    n, sent = _alerts()
    assert n.alert(codes.ORT_6001, serial="X", detail="pris") is False and sent == []
