# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Client web de référence : cohérence avec le serveur, hygiène de sécurité de la page, logique JavaScript (Node)."""
import json
import re
import shutil
import subprocess
from pathlib import Path

from trxstation.gateway.api.protocol import COMMANDS

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "trxstation" / "gateway" / "api" / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
LOGIC = (STATIC / "client.js").read_text(encoding="utf-8")
UI = (STATIC / "ui.js").read_text(encoding="utf-8")
WATERFALL = (STATIC / "waterfall.js").read_text(encoding="utf-8")
LAYOUT = (STATIC / "layout.js").read_text(encoding="utf-8")
JS = LOGIC + "\n" + UI + "\n" + WATERFALL + "\n" + LAYOUT                               # les quatre scripts de la page
CSS = (STATIC / "client.css").read_text(encoding="utf-8")
PTT = (ROOT / "trxstation" / "gateway" / "safety" / "ptt.py").read_text(encoding="utf-8")
SESSION = (ROOT / "trxstation" / "gateway" / "api" / "session.py").read_text(encoding="utf-8")


def catalog_codes(prefix):
    """Codes du tronc commun des textes (trxstation/i18n/client.fr.json) : « refus.<code> », « coupure.<code> »."""
    data = json.loads((ROOT / "trxstation" / "i18n" / "client.fr.json").read_text(encoding="utf-8"))
    return {key[len(prefix) + 1:] for key in data if key.startswith(prefix + ".") and not key.startswith(prefix + "._")}


def test_page_has_no_inline_code_and_no_external_resource():
    assert not re.search(r"<script(?![^>]*\bsrc=)", HTML) and "<style" not in HTML     # compatible CSP stricte
    assert not re.search(r"\son[a-z]+\s*=", HTML)                                       # aucun gestionnaire en ligne
    site = '<a id="site-link" class="sitelink" href="https://www.rf-diy.com" target="_blank" rel="noopener noreferrer"'
    assert HTML.count(site) == 1                                                        # liens sortants : le site du projet,
    analyzer = ('<a id="mo-analyzer" href="https://rf-diy.com/analyseur-de-fichier-de-log-depannage-openremotetrx/" '
                'target="_blank" rel="noopener noreferrer"')                            # et son analyseur des rapports (étape 352)
    assert HTML.count(analyzer) == 1
    depanneur = ('<a id="login-help" href="https://rf-diy.com/assistance-depannage-pour-openremotetrxwan/" '
                 'target="_blank" rel="noopener noreferrer"')                           # et son dépanneur (lot D3, étape 573)
    assert HTML.count(depanneur) == 1
    assert not re.search(r"https?://", HTML.replace(site, "").replace(analyzer, "").replace(depanneur, "") + JS + CSS)               # nouvel onglet, sans référent ; aucune ressource externe
    for dangerous in ("eval(", "innerHTML", "document.write", "new Function"):
        assert dangerous not in JS, dangerous


def test_every_dom_id_used_by_the_script_exists_in_the_page():
    used = set(re.findall(r'\$\("([a-z-]+)"\)', JS))
    used |= set(re.findall(r'"((?:armed|ptt|stop|freq-set|disconnect|mem-add-current))"', JS))
    used |= {button for _, button in re.findall(r'\["([A-Z]+)", "(ctl-[a-z]+)"\]', UI)}
    used |= {button for button, _ in re.findall(r'\["(wf-[a-z]+)", "([a-z]+)"\]', UI)}              # boutons du waterfall créés en boucle
    defined = set(re.findall(r'\bid="([a-z-]+)"', HTML))
    assert used and used <= defined, used - defined


def test_script_only_sends_commands_the_server_knows():
    # [a-z0-9_] : les commandes `ft8_*` portent un chiffre (lots W5a-W5b : envoyées par la page)
    sent = (set(re.findall(r'send\("([a-z0-9_]+)"', JS)) | set(re.findall(r'_rigSetting\("([a-z0-9_]+)"', JS))
            | set(re.findall(r'cmd: "([a-z0-9_]+)"', JS)) | set(re.findall(r'_selcallCommand\("([a-z0-9_]+)"', JS)) | set(re.findall(r'_scanAsk\("([a-z0-9_]+)"', JS)))
    # set_lang : la page change de langue HORS connexion (elle se recharge et annonce sa langue par /offer) ; seule
    # l'application change de langue pendant une connexion
    # cw_arm / cw_disarm : la manipulation CW se fait SEULEMENT depuis l'application Android (étape 413, décision
    # de l'utilisateur du 2026-11-26), jamais depuis la page
    page_never = {"set_lang", "cw_arm", "cw_disarm", "wol_wake", "wol_probe", "host_shutdown"}   # wol_wake : application seule (étape 428)
    page_later: set[str] = set()
    # FT8 (lots W5a-W5b, étapes 634-635), étalonnage numérique (lot N4a, étape 636), émission SSTV (lot SS7,
    # étape 637) et scan de fréquences (lot SC5, étape 639) : envoyés par la page
    assert sent == set(COMMANDS) - page_never - page_later, (sent ^ (set(COMMANDS) - page_never - page_later))    # ni inconnue, ni oubliée


def test_every_refusal_and_cut_reason_of_the_server_has_a_french_message():
    reasons = catalog_codes("refus")
    refused = set(re.findall(r'Refused\("([a-z_]+)"', PTT)) | set(re.findall(r'reason="([a-z_]+)"', SESSION))
    assert refused <= reasons, refused - reasons
    cuts = catalog_codes("coupure")
    produced = (set(re.findall(r'force_rx\("([a-z_]+)"', PTT + SESSION)) | set(re.findall(r'return "([a-z_]+)"', PTT))
                | set(re.findall(r'reason = "([a-z_]+)"', PTT)))
    assert produced and produced <= cuts, produced - cuts


def test_javascript_client_logic_with_a_fake_browser():
    node = shutil.which("node")
    if not node:
        return                                                                          # Node absent : test ignoré
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "client_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_voice_equalizer_and_effects_with_a_fake_audio_context():
    """Égaliseur et effets de voix (voice.js) : biquads = vecteurs partagés, limiteur toujours là, rien vers la station hors TX."""
    node = shutil.which("node")
    if not node:
        return
    html = (ROOT / "trxstation" / "gateway" / "api" / "static" / "index.html").read_text(encoding="utf-8")
    assert html.index('src="voice.js"') < html.index('src="ui.js"')
    server = (ROOT / "trxstation" / "gateway" / "api" / "server.py").read_text(encoding="utf-8")
    assert '"/voice.js": ("voice.js", "text/javascript")' in server
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "voice_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_scrambler_bands_round_trip_and_shared_modes():
    """Scrambler (scrambler.js) : bins pairs, aller-retour décalé dans le temps, BLU mal accordée, modes partagés avec l'application."""
    node = shutil.which("node")
    if not node:
        return
    html = (ROOT / "trxstation" / "gateway" / "api" / "static" / "index.html").read_text(encoding="utf-8")
    assert html.index('src="scrambler.js"') < html.index('src="ui.js"')
    server = (ROOT / "trxstation" / "gateway" / "api" / "server.py").read_text(encoding="utf-8")
    assert '"/scrambler.js": ("scrambler.js", "text/javascript")' in server
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "scrambler_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr


def test_spatial_stereo_dsp_and_shared_presets():
    """Spatialisation (spatial.js) : 90° du binaural, somme mono, sonie, clics, limiteur, préréglages partagés avec l'application."""
    node = shutil.which("node")
    if not node:
        return
    html = (ROOT / "trxstation" / "gateway" / "api" / "static" / "index.html").read_text(encoding="utf-8")
    assert html.index('src="spatial.js"') < html.index('src="ui.js"')
    assert 'id="st-direct"' in html and 'id="sec-spatial"' in html
    server = (ROOT / "trxstation" / "gateway" / "api" / "server.py").read_text(encoding="utf-8")
    assert '"/spatial.js": ("spatial.js", "text/javascript")' in server
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "spatial_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr


def test_page_reads_the_shared_protocol_examples():
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "protocol_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_every_script_and_stylesheet_of_the_page_is_served_by_the_station():
    """Chaque <script src> et <link href> de index.html est dans la liste fermée de la passerelle (WEB_FILES) :
    friends.js oublié à l'étape 159 = rubrique « Amis » invisible sur une vraie station (404), tests verts."""
    from trxstation.gateway.api.server import WEB_FILES
    html = (ROOT / "trxstation" / "gateway" / "api" / "static" / "index.html").read_text(encoding="utf-8")
    wanted = set(re.findall(r'<script src="([^"]+)"', html)) | set(re.findall(r'<link[^>]+href="([^"]+\.css)"', html))
    assert wanted, "aucun fichier relevé dans index.html"
    missing = sorted(name for name in wanted if "/" + name not in WEB_FILES)
    assert not missing, f"fichiers de la page non servis par la station : {missing}"


def test_friends_logic_of_the_page_matches_the_station_vectors():
    """friends.js (présence de groupe) : âges, pseudo et texte libre comme la station (presence_vectors.json), QSY."""
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "friends_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_express_panel_of_the_page_follows_the_station_message():
    """express.js (installation express, lot E3) : panneau « Ta première émission » ou bandeau, défis jamais cochés
    par la page, liste dans l'ordre de la station (exemple du contrat messages.json)."""
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "express_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_sstv_section_of_the_page_reads_the_station_messages():
    """sstv.js (réception SSTV, lot SS1b) : lignes RGB vers l'aperçu, nom de fichier du cahier, textes de fin d'image
    d'après les exemples du contrat (messages.json), motifs de fin identiques à ceux de la station."""
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "sstv_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_ft8_section_of_the_page_reads_the_station_messages():
    """ft8.js (mode FT8 de la page, lot W5a) : créneaux (passe 1 / passe 2), filtres, horloge, lignes comme WSJT-X."""
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "ft8_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_digital_calibration_panel_of_the_page():
    """digitalcal.js (étalonnage de l'émission numérique dans la page, lot N4a) : exemples du contrat, textes, panneau."""
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "digitalcal_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_sstv_transmit_panel_of_the_page():
    """sstvtx.js (émission SSTV dans la page, lot SS7) : exemples du contrat, cadrage, morceaux, panneau."""
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "sstvtx_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_scan_of_the_page():
    """Scan de fréquences dans la page (scan.js, lot SC5) : mêmes règles que l'application, exemples du contrat."""
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "scan_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_ft8_page_reads_the_decodes_example_of_the_contract():
    """Le message `ft8_decodes` de tests/protocol (contrat) entre dans le carnet de la page (mêmes champs)."""
    import json
    node = shutil.which("node")
    if not node:
        return
    msgs = json.loads((ROOT / "tests" / "protocol" / "messages.json").read_text(encoding="utf-8"))
    sample = msgs["ft8_decodes"][0]
    assert sample is not None
    script = ("const f = require(process.argv[1]); const b = new f.Book(); const ok = b.add(JSON.parse(process.argv[2]));"
              "process.stdout.write(JSON.stringify({ok: ok, n: b.rows.length}));")
    done = subprocess.run([node, "-e", script, str(ROOT / "trxstation" / "gateway" / "api" / "static" / "ft8.js"), json.dumps(sample)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    out = json.loads(done.stdout)
    assert out["ok"] and out["n"] == len(sample["items"])


def test_journal_logic_of_the_page_matches_the_station_vectors():
    """journal.js (journal de trafic, lot J5) : indicatifs, locators, modes et reports comme la station
    (journal_vectors.json) et l'application ; fiche annuaire, suggestions, export ADIF réuni."""
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "journal_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_cattrace_logic_of_the_page():
    """cattrace.js (traceur CAT, lot T2) : filtres, regroupement des lectures inchangées, échanges sautés, détail,
    trace figée relue."""
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "cattrace_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_cattrace_front_panel_of_the_page():
    """cattrace-panel.js (façade reconstituée, lot T3) : clé d'un échange, filtre de la capture, détail d'un bouton."""
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "cattrace_panel_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_page_display_with_a_fake_browser_loading_the_real_page():
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "ui_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_classes_set_by_the_scripts_exist_in_the_stylesheet():
    classes = set()
    for found in re.findall(r'el\("[a-z]+", "([a-z0-9 -]+)"', UI) + re.findall(r'className = "([a-z0-9 -]+)"', UI):
        classes |= set(found.split())
    classes |= set(re.findall(r'" (fav|active|on|tx)"', UI)) | {"ptt", "ptt-state", "chip", "badge", "ok", "busy", "bad", "warn",
                                                              "dig", "sep", "active", "pending", "locked", "txzone", "wf", "keypad", "bands", "lost", "reconnect"}
    classes |= set(re.findall(r'status\("[^"]*", "([a-z]+)"\)', LOGIC))
    missing = {c for c in classes if not re.search(rf"\.{re.escape(c)}\b", CSS)}
    assert classes and not missing, missing
    for token in ("portrait", "landscape"):                                              # les deux dispositions existent
        assert f"#app.{token}" in CSS or token == "portrait", token
    for size in ("s", "m", "l"):
        assert f'html[data-text="{size}"]' in CSS, size


def test_the_top_part_stays_visible_and_only_the_bottom_scrolls():
    assert re.search(r"#top\s*\{[^}]*flex:\s*0 0 auto", CSS) and re.search(r"#bottom\s*\{[^}]*overflow-y:\s*auto", CSS)
    assert HTML.index('id="ptt"') < HTML.index('id="bottom"')                           # le bouton d'émission est dans la partie haute
    top = HTML[HTML.index('<header id="top">'):HTML.index("</header>")]
    for needed in ("freq", "mode-pill", "smeter-text", "sql-marker", "po-text", "swr-text", "alc-text", "ctl-nr", "ctl-nb", "ctl-preamp", "ctl-aip",
                   "ctl-agc", "ctl-comp", "ctl-fil", "ctl-tuner", "ptt", "stop", "armed", "squelch"):
        assert f'id="{needed}"' in top, needed
    assert re.search(r"\.ptt\s*\{[^}]*min-height:\s*3\.\d+rem", CSS)               # bouton d'émission assez grand


def test_hidden_attribute_always_wins_over_class_display_rules():
    assert re.search(r"\[hidden\]\s*\{[^}]*display:\s*none\s*!important", CSS)           # sinon .memform { display: grid } reste visible


def test_control_buttons_sit_above_the_ptt_button_and_the_ptt_button_is_named_ptt():
    top = HTML[HTML.index('<header id="top">'):HTML.index("</header>")]
    assert top.index('id="ctl-nr"') < top.index('id="ptt"') and top.index('id="ctl-tuner"') < top.index('id="ptt"')   # juste au-dessus du bouton
    assert re.search(r'<button id="ptt"[^>]*>PTT</button>', top)
    assert top.index('id="po-mask"') < top.index('id="swr-mask"') and top.index('id="po-mask"') < top.index('id="alc-mask"')   # SWR et ALC sous la puissance
    assert top.index('id="sql-marker"') < top.index('id="smeter-mask"')                                                          # le repère est dans le S-mètre
    assert "ÉMETTRE" not in HTML + UI


def test_every_control_button_is_a_real_button_with_a_touch_friendly_size():
    for key in ("nr", "nb", "preamp", "aip", "agc", "comp", "fil", "tuner"):
        assert re.search(rf'<button id="ctl-{key}" class="chip"', HTML), key
    assert re.search(r"\.chip\s*\{[^}]*min-height:\s*1\.9\d*rem", CSS)


def test_waterfall_logic_with_node():
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "waterfall_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_peak_hold_bars_are_loaded_served_and_their_logic_passes_with_node():
    """Barre de pic des bargraphs (étape 496) : script chargé avant ui.js, servi, une barre par bargraph, calcul testé."""
    assert HTML.index('src="peakhold.js"') < HTML.index('src="ui.js"')
    server = (ROOT / "trxstation" / "gateway" / "api" / "server.py").read_text(encoding="utf-8")
    assert '"/peakhold.js": ("peakhold.js", "text/javascript")' in server
    for meter in ("smeter", "po", "swr", "alc"):
        assert f'id="{meter}-peak" class="mpeak"' in HTML, meter
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "peakhold_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr



def test_hf_scope_view_is_loaded_served_and_its_logic_passes_with_node():
    assert HTML.index('src="client.js"') < HTML.index('src="hfscope.js"') < HTML.index('src="ui.js"')
    server = (ROOT / "trxstation" / "gateway" / "api" / "server.py").read_text(encoding="utf-8")
    assert '"/hfscope.js": ("hfscope.js", "text/javascript")' in server
    for element in ("hfscope", "hf-plot", "hf-spec", "hf-fall", "hf-grid", "hf-axis", "hf-marker", "hf-stop", "hf-close", "hf-gain", "hf-range", "hf-tx", "hf-set-mode", "hf-set-span", "hf-ref-down", "hf-ref", "hf-ref-up", "hf-set-speed", "hf-vfo"):
        assert f'id="{element}"' in HTML, element
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "hfscope_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr

def test_power_zone_toggles_with_the_waterfall_and_contains_po_swr_alc():
    def inside(container_id, element_id):                    # l'élément est-il dans le conteneur ? (analyse de la structure, pas une simple recherche de texte)
        from html.parser import HTMLParser

        class Finder(HTMLParser):
            def __init__(self):
                super().__init__()
                self.stack, self.found = [], False

            def handle_starttag(self, tag, attrs):
                a = dict(attrs)
                if a.get("id") == element_id and any(entry == container_id for entry in self.stack):
                    self.found = True
                if tag not in ("meta", "link", "input", "br", "img", "hr"):
                    self.stack.append(a.get("id"))

            def handle_endtag(self, tag):
                if tag not in ("meta", "link", "input", "br", "img", "hr") and self.stack:
                    self.stack.pop()
        finder = Finder()
        finder.feed(HTML)
        return finder.found
    for needed in ("po-mask", "swr-mask", "alc-mask"):
        assert inside("txzone", needed), needed
    assert not inside("txzone", "smeter-mask") and not inside("waterfall", "po-mask")             # le S-mètre reste visible quand le waterfall s'ouvre
    for needed in ("wf-spec", "wf-fall", "wf-grid", "wf-axis", "wf-speed", "wf-width", "wf-gain", "wf-peak"):
        assert inside("waterfall", needed), needed
    assert re.search(r'<div id="waterfall"[^>]*\bhidden\b', HTML) and not re.search(r'<div id="txzone"[^>]*\bhidden\b', HTML)   # fermé au départ
    assert HTML.index('id="waterfall"') < HTML.index('class="chips')                                                              # toujours dans la partie haute, avant les boutons et le PTT


def test_loading_order_of_the_scripts_and_no_forbidden_constructs():
    assert HTML.index('src="client.js"') < HTML.index('src="waterfall.js"') < HTML.index('src="ui.js"')
    for dangerous in ("eval(", "innerHTML", "document.write", "new Function", "insertAdjacentHTML", "outerHTML"):
        assert dangerous not in JS, dangerous


def test_tune_section_comes_before_memories_and_is_open():
    assert HTML.index('id="sec-tune"') < HTML.index('id="sec-memories"')
    assert re.search(r'<details id="sec-tune"[^>]* open>', HTML)
    for needed in ("bands", "step-down", "step-select", "step-up", "freq-input", "mode-buttons"):
        assert f'id="{needed}"' in HTML[HTML.index('id="sec-tune"'):HTML.index('id="sec-memories"')], needed


def test_connection_loss_history_lives_in_the_journal_and_the_last_reason_next_to_the_connect_button():
    diag = HTML[HTML.index('id="sec-diag"'):]
    for needed in ("loss-select", "loss-detail", "loss-copy", "loss-clear", 'id="log"'):
        assert needed in diag, needed
    login = HTML[HTML.index('id="login-screen"'):HTML.index('<div id="app"')]     # écran de connexion (modèle B, lot F1)
    assert 'id="loss-last"' in login and 'id="loss-open"' in login and 'id="connect"' in login


def test_splash_image_is_small_served_and_fades_out_by_itself_after_two_seconds():
    assets = [p for p in STATIC.iterdir() if p.name.startswith("splash.")]
    assert len(assets) == 1 and assets[0].stat().st_size < 150_000, assets            # trois cents ko d'image rendraient l'accueil lent en 4G
    name = assets[0].name
    body = HTML[HTML.index("<body>"):]
    assert re.match(rf'<body>\s*<div id="splash" class="splash"[^>]*><img src="{re.escape(name)}" alt="[^"]+"></div>', body)   # premier élément de la page
    server = (ROOT / "trxstation" / "gateway" / "api" / "server.py").read_text(encoding="utf-8")
    assert f'"/{name}": ("{name}", "image/' in server                                  # la passerelle sert l'image avec son type
    assert re.search(r"\.splash\s*\{[^}]*animation:\s*splash-out\s+\.35s\s+ease\s+2s\s+forwards", CSS)   # 2 s puis un fondu, sans JavaScript
    assert re.search(r"@keyframes splash-out\s*\{[^}]*visibility:\s*hidden", CSS)                        # une fois effacée, elle ne bloque plus aucun appui
    assert "prefers-reduced-motion" in CSS and 'getElementById("splash")' in UI.replace("$(\"splash\")", 'getElementById("splash")')
    assert re.search(r"z-index:\s*100", CSS[CSS.index(".splash"):])


def test_reconnect_banner_replaces_the_frequency_area_and_the_duration_is_adjustable():
    header = HTML[HTML.index('<header id="top">'):HTML.index("</header>")]
    assert header.index('id="freq"') < header.index('id="reconnect"') < header.index('class="meters"')     # même emplacement que la fréquence
    assert re.search(r'<div id="reconnect" class="reconnect" hidden>', header) and 'id="reconnect-cancel"' in header
    options = re.findall(r'<option value="(\d+)"[^>]*>', HTML[HTML.index('id="reconnect-select"'):HTML.index("</select>", HTML.index('id="reconnect-select"'))])
    assert options == ["0", "15", "30", "60"]
    assert re.search(r"\.reconnect-text\s*\{[^}]*animation:\s*blink", CSS) and "@keyframes blink" in CSS     # le texte clignote
    assert re.search(r"@media \(prefers-reduced-motion: reduce\)\s*\{\s*\.reconnect-text\s*\{\s*animation:\s*none", CSS)   # sauf si l'utilisateur a demandé moins d'animation
    assert re.search(r"\.reconnect-text\s*\{[^}]*font-size:\s*min\(2\.[0-9]+rem", CSS)                  # gros texte
    assert "frequencyPending" in LOGIC and "reconnectWindowS: Number($(\"reconnect-select\").value)" in UI


def test_the_password_is_never_written_to_any_storage():
    stored = re.findall(r'(?:storage|store)\.set\(\s*"([^"]+)"', LOGIC + UI)
    assert stored and not any("pass" in key.lower() or "secret" in key.lower() for key in stored), stored
    assert re.findall(r'storage\.set\("([^"]+)"', LOGIC) and set(re.findall(r'storage\.set\("([^"]+)"', LOGIC)) <= {"trx.bands", "trx.losses", "trx.device"}
    assert "localStorage.setItem" in UI and "password" not in UI[UI.index("const store = {"):UI.index("const el = ")]    # le magasin du navigateur ne manipule jamais le mot de passe
    assert 'client.disconnect()' in UI and "this._credentials = null" in LOGIC                                         # oublié à la déconnexion voulue


def test_layout_logic_with_node_and_the_page_loads_it():
    assert HTML.index('src="layout.js"') < HTML.index('src="ui.js"')                       # chargé avant l'affichage
    server = (ROOT / "trxstation" / "gateway" / "api" / "server.py").read_text(encoding="utf-8")   # sans importer aiohttp
    assert '"/layout.js": ("layout.js", "text/javascript")' in server
    classes = set()
    for found in re.findall(r'_el\("[a-z]+", "([a-z0-9 -]+)"', LAYOUT):
        classes |= set(found.split())
    classes |= {"laygrid", "safe", "safe-title", "safe-body", "modegrp"}
    missing = {c for c in classes if not re.search(rf"\.{re.escape(c)}\b", CSS)}
    assert not missing, missing
    assert re.search(r'\[data-lay="off"\]\s*\{[^}]*display:\s*none\s*!important', CSS)   # masquage plus fort que ui.js (hidden, className)
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "layout_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_swr_calculations_shared_with_the_station_and_the_app():
    """Mesure de TOS (swr.js) : mêmes plans, bandes et échelle que trxstation/swr/plan.py (tests/protocol/swr_plans.json)."""
    node = shutil.which("node")
    if not node:
        return                                                                          # Node absent : test ignoré
    html = (ROOT / "trxstation" / "gateway" / "api" / "static" / "index.html").read_text(encoding="utf-8")
    assert html.index('src="swr.js"') < html.index('src="ui.js"')
    server = (ROOT / "trxstation" / "gateway" / "api" / "server.py").read_text(encoding="utf-8")
    assert '"/swr.js": ("swr.js", "text/javascript")' in server and '"/logo-96.png"' in server
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "swr_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_model_b_placement_and_choice_with_node():
    """Modèle B de la page (modelb.js, lot F2) : choix du modèle, éléments déplacés puis remis à leur place, jamais un
    élément de l'émission ; grille CSS seulement quand #app porte data-model="b" ; STOP du spectre masqué seulement là."""
    assert re.search(r'#app\[data-model="b"\]\s*\{[^}]*display:\s*grid', CSS)
    assert re.search(r'#app\[data-model="b"\] \.hf\.docked #hf-stop\s*\{\s*display:\s*none', CSS)
    assert HTML.index('src="modelb.js"') < HTML.index('src="ui.js"')
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "modelb_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_scripts_read_at_load_by_client_js_come_before_it_in_the_page():
    """client.js lit `root.TrxXxx` au chargement (DCAL, SSTVTX…) : le script qui le définit doit être chargé AVANT
    lui dans index.html, sinon le client ne se crée pas dans le navigateur (étape 637 : connexion bloquée sur
    « vérification… » ; les tests Node chargent par require et ne le voient pas)."""
    import re
    static = ROOT / "trxstation" / "gateway" / "api" / "static"
    order = re.findall(r'<script src="([^"]+)"></script>', (static / "index.html").read_text(encoding="utf-8"))
    names = re.findall(r'^  const \w+ = root\.(Trx\w+) \|\|', (static / "client.js").read_text(encoding="utf-8"), re.M)
    assert "TrxSstvTx" in names and "TrxDigitalCal" in names
    for name in names:
        owner = [f for f in order if f.endswith(".js") and (static / f).exists()
                 and f"root.{name} = " in (static / f).read_text(encoding="utf-8")]
        assert owner, name
        assert order.index(owner[0]) < order.index("client.js"), (name, owner[0])


def test_page_scripts_load_like_in_a_browser_and_the_client_is_created():
    """tests/js/load_order_test.js : scripts d'index.html jusqu'à client.js, sans require (étape 637)."""
    node = shutil.which("node")
    if not node:
        return
    done = subprocess.run([node, str(ROOT / "tests" / "js" / "load_order_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
