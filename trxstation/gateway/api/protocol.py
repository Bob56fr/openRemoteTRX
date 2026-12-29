# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Protocole de commandes (JSON) : validation stricte de tout ce qui vient d'un client.

Client -> passerelle : {"cmd": <nom>, "id": <entier optionnel : numéro de la REQUÊTE, repris dans la réponse>, ...paramètres}
(l'identifiant d'une mémoire s'appelle « memory_id » : « id » est toujours le numéro de requête)
Passerelle -> client : {"type": "hello"|"state"|"result"|"error"|"memories"|"beeps"|"module", ...}
Description complète, règles de version et exemples partagés : docs/protocole.md, tests/protocol/.
Spectre HF : `hello.spectrum` = {source, level_max, max_fps} ou null ; `state.spectrum` = {state, code, message} ;
balayages en BINAIRE sur un second canal « spectrum » ouvert par le client (non ordonné, maxRetransmits 0),
format dans trxstation/spectrum/frame.py ; la passerelle n'y lit rien. Les balayages ne partent QUE pendant que
le client affiche la vue HF : `spectrum_watch {on: true}` à l'ouverture, `{on: false}` à la fermeture (défaut : rien).
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field

from ...i18n import LANGS
from ...wol import parse_mac as parse_wol_mac
from ...layout.catalog import MAX_PROFILE_BYTES
from ..cat.client import FLOAT_LEVELS, INT_LEVELS, OFFSET_MAX_HZ, POWER_STEPS, WRITABLE_FUNCS
from ..memories import ID_RE, validate_fields
from ...netprobe.report import (EPOCH_MAX_MS, EPOCH_MIN_MS, ReportInvalid, clean_address, clean_backlog, clean_device,
                                clean_report, clean_thresholds)

PROTOCOL_VERSION = 1
MAX_MESSAGE_BYTES = 2048
# Seule exception à la limite : l'enregistrement d'un profil de mise en page, reconnu à son début
# (le client envoie toujours « cmd » en premier) AVANT toute analyse JSON.
MAX_LAYOUT_MESSAGE_BYTES = MAX_PROFILE_BYTES + 1024
LAYOUT_SAVE_PREFIX = '{"cmd":"layout_save"'
# Même exception pour le rapport de problème de la page (texte relu et validé par l'utilisateur avant l'envoi).
BUG_REPORT_PREFIX = '{"cmd":"bug_report"'
MAX_BUG_REPORT_CHARS = 30_000
MAX_BUG_MESSAGE_BYTES = 60_000                               # sous la taille maximale d'un message du canal (aiortc : 64 ko)
# Et pour les 10 dernières minutes de mesures réseau remises par un client après une coupure (sonde réseau).
NET_BACKLOG_PREFIX = '{"cmd":"net_backlog"'
MAX_NET_BACKLOG_BYTES = 60_000
# Et pour un morceau d'un fichier .orxa envoyé pour une analyse refaite (lot AN4e) : seule l'action « capture »,
# op « upload », a droit à des arguments plus longs (vérifié après l'analyse JSON).
SDR_PREFIX = '{"cmd":"sdr"'
MAX_SDR_UPLOAD_ARGS_BYTES = 44_000                           # 30 Kio en base64 (40 960) et les champs
MAX_SDR_MESSAGE_BYTES = 45_000
# Et pour un morceau de l'image SSTV à émettre (lot SS2a : `data` de 48 000 caractères base64 au plus, vérifié après
# l'analyse JSON ; étape 617 : oublié à l'étape 615, le premier morceau d'une vraie photo était refusé « too_large »).
SSTV_UPLOAD_PREFIX = '{"cmd":"sstv_upload"'
MAX_SSTV_UPLOAD_MESSAGE_BYTES = 49_000
# Et pour un morceau d'un gabarit SSTV (lot SS3) : seule l'action « template_upload » de `sstv` a droit à des
# arguments plus longs (vérifié après l'analyse JSON, comme `sdr`).
SSTV_PREFIX = '{"cmd":"sstv"'
MAX_SSTV_ARGS_BYTES = 1_800
MAX_SSTV_ZONES_BYTES = 6_000          # template_zones : 8 zones de texte au plus (lot SS5)
MAX_SSTV_MESSAGE_BYTES = 49_000
LARGE_MESSAGES = {LAYOUT_SAVE_PREFIX: MAX_LAYOUT_MESSAGE_BYTES, BUG_REPORT_PREFIX: MAX_BUG_MESSAGE_BYTES,
                  NET_BACKLOG_PREFIX: MAX_NET_BACKLOG_BYTES, SDR_PREFIX: MAX_SDR_MESSAGE_BYTES,
                  SSTV_UPLOAD_PREFIX: MAX_SSTV_UPLOAD_MESSAGE_BYTES, SSTV_PREFIX: MAX_SSTV_MESSAGE_BYTES}
MODE_RE = re.compile(r"^[A-Za-z0-9\-]{1,16}$")
RIG_SETTING_ID_RE = re.compile(r"[a-z][a-z0-9_]{0,31}")   # même forme que trxstation/rigsettings.ID_RE
COMMANDS = ("toggle", "stop", "heartbeat", "set_frequency", "set_mode", "get_state",
            "set_squelch", "set_function", "set_level", "memory_save", "memory_delete", "memory_recall",
            "layout_get", "layout_save", "layout_reset", "spectrum_set", "spectrum_watch", "beeps_set",
            "local_release",                 # « reprendre la main » quand le poste est utilisé sur place (sans paramètre)
            "bug_report",                    # rapport de problème de la page, rangé sur la station (text)
            "set_offset",                    # décalage du clarifieur : name RIT ou XIT (ΔTX), hz entier
            # SELCALL (docs/selcall-cahier-des-charges.md) : squelch numérique de la station ; n'émettent jamais rien
            "selcall_activate", "selcall_rearm", "selcall_deactivate", "selcall_options",
            "selcall_send",                  # appel manuel : ÉMISSION (prise normale, micro fermé, trame N fois) ; annuler = stop
            "selcall_calibrate",             # réglage automatique du niveau d'après l'ALC : ÉMISSION d'un ton par paliers ; annuler = stop
            # étalonnage du niveau d'émission numérique (docs/numerique-etalonnage-cahier-des-charges.md § 5, lot N2) :
            # OPÉRATEURS ; ÉMISSION NORMALE d'une tonalité par paliers (micro fermé) ; annuler = stop ; sans paramètre
            "digital_calibrate",
            # contrôle des réglages avant une émission numérique (cahier § 6, lot N3) : OPÉRATEURS ; LECTURE SEULE, en
            # réception ; sans paramètre ; refus avec `changed` (réglages qui diffèrent de l'étalonnage)
            "digital_check",
            # niveau du poste (USB MOD Level) mis à la valeur conseillée, 50 % (cahier § 5.3, point 7, étape 609) :
            # OPÉRATEURS ; bouton EXPRÈS, en réception ; poste qualifié en écriture seulement ; sans paramètre
            "digital_mod_level_set",
            # visiteurs (docs/visiteurs-cahier-des-charges.md) : OPÉRATEURS seulement, n'agissent jamais sur le poste
            "listener_kick",                 # déconnecter un visiteur : account
            "listeners_reopen",              # rouvrir l'écoute après une surcharge (acceptée seulement au vert)
            "listeners_open",                # commutateur « Écoute des visiteurs » : on (mémorisé sur la station)
            "host_info",                     # synthèse du matériel de la station (OPÉRATEURS seulement, sans paramètre)
            # profils d'égaliseur de l'opérateur, rangés sur la station (OPÉRATEURS seulement ; n'agissent pas sur le poste)
            "voice_profiles", "voice_profile_save", "voice_profile_delete",
            # mesure de TOS (docs/tos-cahier-des-charges.md) : OPÉRATEURS ; swr_start = prises d'émission NORMALES du client
            "swr_plan", "swr_start", "swr_cancel", "swr_last",
            # Breizh Audio Box (docs/breizh-cahier-des-charges.md) : OPÉRATEURS ; n'agissent que sur la route du micro
            "breizh_set",                    # volume retour (return_gain_db) et/ou « Direct » (bypass), prochaine émission
            "breizh_reactivate",             # reprendre Breizh après un repli (à la prochaine émission)
            "breizh_log",                    # journal de la liaison (50 derniers événements)
            # sonde de qualité réseau (docs/netprobe-cahier-des-charges.md) : mesurent, n'agissent JAMAIS sur le poste ;
            # net_ping / net_pong / net_report : sans réponse « result », admis pour un visiteur (son propre lien)
            "net_ping", "net_pong", "net_report",
            "net_backlog",                   # 10 dernières minutes du client après une coupure (opérateurs)
            "net_stats", "net_clear", "net_thresholds", "net_vpn_ignore",   # statistiques, effacement, seuils (opérateurs)
            "net_export",                    # export anonyme (zip) par morceaux : part (opérateurs)
            # présence de groupe (docs/presence-cahier-des-charges.md) : OPÉRATEURS ; relayée au module « presence »
            # qui n'a AUCUN droit sur le poste (un QSY vers un ami = set_mode puis set_frequency du client)
            "friends",                       # action (liste FRIENDS_ACTIONS) et args (objet, validé par le module)
            # FreeDV RADE V1 en réception (cahier FreeDV, lot F1) : OPÉRATEURS ; refusé pendant toute émission ;
            # on = voix décodée vers tous les clients, visiteurs compris ; n'agit JAMAIS sur le poste
            "freedv_set",
            # module SDR (docs/sdr-cahier-des-charges.md) : OPÉRATEURS ; « watch » = afficher la rubrique (lignes de
            # waterfall envoyées à CE client), les autres actions sont relayées au module « sdr », qui n'agit JAMAIS
            # sur le poste (un QSY du TRX vers une fréquence du SDR = set_frequency du client)
            "sdr",
            # monitoring inter-stations (docs/cdc-monitoring.md § 17) : OPÉRATEURS ; relayé au module « monlink », qui
            # n'a AUCUN droit sur le poste et ne peut rien commander chez une autre station (lot R5 : la page)
            "monitoring",
            # diffusion en direct (docs/diffusion-cahier-des-charges.md) : OPÉRATEURS ; relayée au module « diffusion »,
            # qui n'a AUCUN droit sur le poste ; la passerelle fabrique les arguments (liste fermée par action)
            "diffusion",
            # allumage et extinction du poste à distance (docs/alimentation-poste-cahier-des-charges.md) : OPÉRATEURS ;
            # power_off exige confirm: true ; power_on suit ses étapes par des messages power_progress ; n'émettent jamais
            "power_on", "power_off",
            # langue des textes que la station envoie à CE client (refus, coupures, messages), changée en cours de
            # connexion (lot T5 bis) : lang dans la liste fermée ; tout compte, visiteurs compris ; n'agit pas sur le poste
            "set_lang",
            # manipulation CW, mode A (étape 413 ; docs/exp-cw/cahier-des-charges.md) : OPÉRATEURS ;
            # cw_arm = prise d'émission NORMALE (mêmes refus que toggle, battements, TOT), micro FERMÉ, seule la tonalité
            # recréée par la station part ; fronts de la clé sur le canal « cw » ; cw_disarm (ou STOP) = retour RX
            "cw_arm", "cw_disarm",
            # réveil d'un équipement du réseau local (Wake-on-LAN, étape 428) : OPÉRATEURS ; mac = une MAC de la liste
            # envoyée (hello.wol, wol_devices) ; paquet magique envoyé par la station ; n'agit jamais sur le poste
            "wol_wake",
            "wol_probe",                     # état de chaque équipement de la liste (on / off / unknown), sans paramètre
            # banc du SQLvox (lot SV1, étape 497 ; docs/scan-cahier-des-charges.md § 26) : OPÉRATEURS ; label = voice ou
            # other ; garde les 10 dernières secondes REÇUES sur la station ; réception seule, refusé pendant l'émission
            "sqlvox_sample",
            # arrêt du PC de la station (étape 429) : ADMINISTRATEURS ; confirm = true exigé ; refusé pendant toute
            # émission, TRX allumé sans extinction à distance, station en Wi-Fi ou sans Wake-on-LAN armé
            "host_shutdown",
            # réglages de menu du poste pour le distant (docs/bascule-distant-cahier-des-charges.md) : OPÉRATEURS ;
            # ids = identifiants reçus dans le message rig_settings ; la STATION choisit les valeurs (fiche du poste)
            "rig_settings_apply",
            # scan de fréquences (docs/scan-cahier-des-charges.md) : OPÉRATEURS ; RÉCEPTION SEULE, piloté par la station
            # dans la plage de F (plage d'usage et segment de relais du poste) ; tout PTT ou STOP l'arrête
            "scan_start", "scan_stop", "scan_skip", "scan_return", "scan_exclude_add", "scan_exclude_remove",
            "scan_template_save", "scan_template_delete",
            # journal de trafic (docs/protocole-journal.md) : OPÉRATEURS ; relayé au module « journal », qui n'a AUCUN
            # droit sur le poste ; action dans JOURNAL_ACTIONS, args validés par le module
            "journal",
            # traceur CAT (docs/trace-cat-cahier-des-charges.md, lot T2) : ADMINISTRATEURS ; LECTURE SEULE (vue de la
            # capture, traces figées) ; « freeze » fige une copie de la capture, n'envoie rien au poste
            "cattrace",
            # installation express (lot E3, cahier § 6.4-6.5) : OPÉRATEURS ; « view » relit la liste de fin, « ack » note
            # un point lu (item dans EXPRESS_ITEMS) ; n'agit JAMAIS sur le poste
            "express",
            # réception SSTV (docs/sstv-cahier-des-charges.md, lot SS1b) : OPÉRATEURS ; action dans SSTV_ACTIONS :
            # set {on} = mode SSTV de ce client (images décodées poussées en sstv_rx), gallery, image {image, part},
            # keep {image, keep}, delete {image} ; RÉCEPTION SEULE, n'agit jamais sur le poste
            "sstv",
            # mode FT8 de la station (docs/ft8-cahier-des-charges.md § 4, lot W1b) : OPÉRATEURS ; {on} ; en entrant, le
            # poste est mis dans le mode numérique et sur la fréquence FT8 de la bande (commandes ordinaires) ; PTT de
            # phonie refusé tant que le mode dure (ft8_on)
            "ft8_set",
            # émission FT8 manuelle (cahier § 6, lot W2) : OPÉRATEURS ; ft8_arm {tx_hz} n'émet rien (vérifications,
            # FT8 réservé) ; ft8_send {message, parity} = UNE émission au prochain créneau de cette parité, prise
            # d'émission NORMALE à chaque créneau ; ft8_stop (tout de suite) ; ft8_stop_after (après l'émission en cours)
            "ft8_arm", "ft8_send", "ft8_stop", "ft8_stop_after",
            # UN QSO enchaîné (cahier § 7, lot W3a) : OPÉRATEURS, FT8 armé ; {cq: "" | "DX"…, parity} ou
            # {reply_to: {start_ms, msg}} (message décodé sur le poste) ; chaque émission reste une prise normale
            "ft8_qso",
            # émission SSTV (docs/sstv-cahier-des-charges.md § 6, lot SS2a) : OPÉRATEURS en mode SSTV ; sstv_upload
            # {mode, part, parts, data} = image PNG par morceaux, n'émet rien ; sstv_tot_ack = TOT réservé autorisé
            # pour ce passage en mode SSTV ; sstv_send {mode} = UNE image, prise d'émission NORMALE ; sstv_stop
            "sstv_upload", "sstv_tot_ack", "sstv_send", "sstv_stop")
# hello.features : fonctions toujours offertes ; la session ajoute memories, layouts, spectrum, beeps, bug_report
# selon la station. Ajouter une fonction = un nouveau mot ici (ou dans la session), SANS changer PROTOCOL_VERSION.
BASE_FEATURES = ("ptt", "frequency", "mode", "squelch", "functions", "levels", "local_release",
                 "i18n",                 # textes (`detail`, `message`) dans la langue annoncée par /offer `lang` (0.236.0+)
                 "set_lang",             # langue changée en cours de connexion, sans se reconnecter (0.243.0+)
                 "tx_origin",            # champ `origin` des commandes d'émission accepté (statistiques, 0.412.0+)
                 "lang_pt")              # langue `pt` (portugais du Brésil) acceptée par /offer et set_lang (0.439.0+)
OPTIONAL_FEATURES = ("memories", "layouts", "spectrum", "beeps", "bug_report", "selcall",
                     "selcall_send",              # appel SELCALL manuel et trame de fin (0.62.0+) : le client n'offre le bouton que si annoncé
                     "selcall_calibrate",         # niveau de la trame et réglage automatique d'après l'ALC (0.64.0+)
                     "digital_calibrate",         # étalonnage du niveau d'émission numérique (0.455.0+, lot N2)
                     "digital_check",             # contrôle des réglages avant une émission numérique (0.457.0+, lot N3)
                     "digital_mod_level",         # niveau du poste mis à 50 % sur demande (0.466.0+, digital_mod_level_set)
                     "host",                      # santé de la machine (state.host) et synthèse host_info (0.83.0+)
                     "voice_profiles",            # profils d'égaliseur de l'opérateur rangés sur la station (0.86.0+)
                     "swr",                       # mesure de TOS de l'antenne (0.90.0+)
                     "replay",                    # rediffusion d'un enregistrement de l'audio reçu (0.91.0+, accordée par l'assistant)
                     "breizh",                    # Breizh Audio Box dans la chaîne d'émission (0.100.0+, [breizh] enabled)
                     "netprobe",                  # sonde de qualité réseau (0.106.0+, [netprobe] enabled)
                     "friends",                   # présence de groupe « Amis » (0.118.0+, module presence)
                     "freedv",                    # FreeDV RADE V1 en réception (0.122.0+, [freedv] enabled)
                     "sdr",                       # module SDR : waterfall du SDR (0.140.0+, [sdr] enabled, module sdr)
                     "sdr_audio",                 # son du SDR sur une seconde piste (0.142.0+, offre à deux réceptions audio)
                     "monitoring",                # monitoring inter-stations dans la page (0.164.0+, module monlink)
                     "diffusion",                 # diffusion en direct vers un serveur Icecast (0.189.0+, module diffusion)
                     "diffusion_sdr",             # diffusion depuis le SDR, arbitre du SDR (0.371.0+, modules diffusion et sdr)
                     "remote_console",            # lien vers openRemoteTRX Console sur le réseau (0.178.0+, opérateurs admin)
                     "cw",                        # manipulation CW, mode A (étape 413, [cw] enabled)
                     "host_shutdown",             # arrêt du PC de la station depuis l'application (0.319.0+, administrateurs)
                     "rig_settings",              # réglages de menu du poste pour le distant (0.328.0+, message rig_settings)
                     "wol",                       # liste Wake-on-LAN (hello.wol, wol_devices) et wol_wake (0.318.0+, opérateurs)
                     "scan",                      # scan de fréquences piloté par la station (0.333.0+, message scan)
                     "journal",                   # journal de trafic (0.356.0+, [journal] enabled, module journal)
                     "cattrace",                  # traceur CAT (0.364.0+, [cattrace] enabled, administrateurs seulement)
                     "scan_spectrum",             # scan guidé par le waterfall du poste (0.334.0+, scan_start spectrum)
                     "scan_zone",                 # zones d'une plage (0.347.0+, hello.scan_zones, scan_start zone)
                     "scan_exclude",              # fréquences sautées (0.350.0+, hello.scan_excludes, scan_exclude_*)
                     "sstv",                      # réception SSTV et galerie de la station (0.447.0+, lot SS1b)
                     "ft8",                       # mode FT8 en réception (0.449.0+, lot W1b) : bouton FT8, hello.ft8
                     "ft8_tx",                    # émission FT8 manuelle (0.461.0+, lot W2) : ft8_arm, ft8_send, ft8_stop
                     "ft8_qso",                   # enchaînement d'UN QSO FT8 (0.468.0+, lot W3a) : ft8_qso
                     "sstv_tx",                   # émission SSTV (0.472.0+, lot SS2a) : sstv_upload, sstv_send, sstv_stop
                     "sstv_templates",            # gabarits SSTV (0.476.0+, lot SS3/SS4) : actions template* de sstv
                     "scan_template",             # modèles de scan nommés (0.351.0+, hello.scan_templates, scan_template_*)
                     "power")                     # allumage et extinction du poste à distance (0.222.0+, [power] enabled)
EXPRESS_ACTIONS = ("view", "ack")
SSTV_ACTIONS = ("set", "gallery", "image", "keep", "delete",      # = sstv/clients.ACTIONS
                "templates", "template", "template_upload", "template_rename", "template_delete",   # gabarits (lot SS3)
                "template_zones")                                                # zones de texte (lot SS5)
SSTV_TEMPLATE_RE = re.compile(r"[0-9a-f]{12}")                     # = sstv/templates.ID_RE
SSTV_IMAGE_RE = re.compile(r"[0-9]{8}-[0-9]{6}-[a-z0-9_]{1,16}(-[0-9]{1,4})?")   # identifiant de la galerie
EXPRESS_ITEMS = ("bands", "compatible", "callsign", "rig_tot", "alerts", "app", "remote")   # = progress.ACKABLE
FRIENDS_ACTIONS = ("view", "stats", "pseudo", "texts", "shack_for", "shack_cancel", "shack_rules", "create", "invite",
                   "join", "leave", "delete", "exclude", "role", "share", "rename", "qsy_mark", "qsy_back")
MAX_FRIENDS_ARGS_BYTES = 1500
SDR_ACTIONS = ("watch", "listen", "state", "set", "calibrate", "capture")   # capture : lot AN4a (0.383.0+)
# Mêmes actions que le menu 6.5 d'openRemoteTRX Console (monlink/service.py ACTIONS), plus le rapport reçu par morceaux.
MONITORING_ACTIONS = ("view", "pseudo", "invite", "join", "confirm", "profile", "pause", "end", "request_assist",
                      "request_report", "answer", "received", "send_report", "report_part")
MAX_MONITORING_ARGS_BYTES = 1500
JOURNAL_ACTIONS = ("info", "list", "get", "save", "validate", "delete", "restore", "mark", "history", "note", "settings",
                   "export", "suggest", "lookup")
MAX_JOURNAL_ARGS_BYTES = 8000         # un QSO complet avec ses notes (2 000 caractères au plus chacune)
CATTRACE_ACTIONS = ("info", "view", "freeze", "files", "file", "panel", "diag_start", "diag_stop")
CATTRACE_SHOW = ("all", "anomalies", "errors", "ptt", "main", "sub", "layer_a", "layer_b")
CATTRACE_MAX_LIMIT = 200              # échanges par réponse « view » (message du canal de données raisonnable)
# Diffusion en direct : état, lancement, arrêt, identifiants des auditeurs (choisis, générés, montrés sur demande).
DIFFUSION_ACTIONS = ("status", "start", "stop", "listener", "reveal")
MAX_DIFFUSION_ARGS_BYTES = 600
MAX_SDR_ARGS_BYTES = 300
CW_INTERFACES = ("straight", "iambic_a", "iambic_b", "single_lever")
CW_NETS = ("", "wifi", "cellular", "ethernet", "vpn", "other")
SPECTRUM_SETTINGS = ("mode", "span", "ref", "speed", "filter", "filter_widths", "filter_width")
# valeurs vérifiées par la liste fermée de spectrum/civ.py ; filter = préréglage FIL1/2/3 du poste (port B) ;
# filter_widths = lecture des largeurs des trois préréglages du mode en cours, filter_width = {filter, hz} (étape 395)


class ProtocolError(Exception):
    def __init__(self, code: str, detail: str = ""):
        self.code, self.detail = code, detail
        super().__init__(f"{code}: {detail}" if detail else code)


@dataclass(frozen=True)
class Command:
    name: str
    id: int | None = None
    params: dict = field(default_factory=dict)


def _int(value, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ProtocolError("invalid_params", f"{name} doit être un entier entre {low} et {high}")
    return value


def _memory_id(value) -> str:
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise ProtocolError("invalid_params", "identifiant de mémoire invalide")
    return value


def _cattrace_args(action: str, args: object) -> dict:
    """Arguments du traceur CAT : liste FERMÉE par action, valeurs bornées ; défauts remplis ici."""
    if not isinstance(args, dict):
        raise ProtocolError("invalid_params", "args : objet JSON")

    def integer(key: str, low: int, high: int, default: int) -> int:
        v = args.get(key, default)
        if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
            raise ProtocolError("invalid_params", f"args.{key} : entier de {low} à {high}")
        return v

    if action == "view":
        if set(args) - {"show", "collapse", "limit", "since"}:
            raise ProtocolError("invalid_params", "args : show, collapse, limit, since")
        show, collapse = args.get("show", "all"), args.get("collapse", True)
        if show not in CATTRACE_SHOW or not isinstance(collapse, bool):
            raise ProtocolError("invalid_params", f"args.show : une de {', '.join(CATTRACE_SHOW)} ; collapse : booléen")
        return {"show": show, "collapse": collapse, "limit": integer("limit", 1, CATTRACE_MAX_LIMIT, 100),
                "since": integer("since", 0, 2**53, 0)}
    if action == "file":
        if set(args) - {"name", "offset"} or not isinstance(args.get("name"), str) or len(args["name"]) > 64:
            raise ProtocolError("invalid_params", "args : name (64 caractères au plus), offset")
        return {"name": args["name"], "offset": integer("offset", 0, 10_000_000, 0)}
    if action == "panel":                     # façade (lot T3) : en direct, ou trace figée `name` à l'échange `upto`
        if set(args) - {"name", "upto"} or ("upto" in args and "name" not in args):
            raise ProtocolError("invalid_params", "args : name, upto (avec name)")
        name = args.get("name")
        if name is not None and (not isinstance(name, str) or len(name) > 64):
            raise ProtocolError("invalid_params", "args.name : 64 caractères au plus")
        return {"name": name, "upto": integer("upto", 0, 2**53, 0) if "upto" in args else None}
    if action == "diag_start":               # mode diagnostic, couche B (lot T4) : durée bornée
        if set(args) - {"minutes"}:
            raise ProtocolError("invalid_params", "args : minutes")
        return {"minutes": integer("minutes", 1, 30, 5)}
    if args:
        raise ProtocolError("invalid_params", "args : aucun argument pour cette action")
    return {}


TX_ORIGIN_COMMANDS = ("toggle", "cw_arm", "selcall_send", "ft8_arm", "sstv_send")   # commandes qui prennent l'émission : champ `origin`
TX_ORIGINS = ("app", "auto", "web")                          # application, Android Auto, page web (station 0.411.0)


def parse_command(raw: str | bytes) -> Command:
    if len(raw) > MAX_MESSAGE_BYTES:
        allowed = next((limit for prefix, limit in LARGE_MESSAGES.items()
                        if (raw[:len(prefix)].decode("utf-8", "replace") if isinstance(raw, bytes) else raw[:len(prefix)])
                        == prefix), None)
        if allowed is None or len(raw) > allowed:
            raise ProtocolError("too_large")
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise ProtocolError("bad_json") from None
    if not isinstance(data, dict):
        raise ProtocolError("bad_message", "un objet JSON est attendu")
    name = data.get("cmd")
    if name not in COMMANDS:
        raise ProtocolError("unknown_command", str(name)[:40])
    ident = data.get("id")
    if ident is not None:
        ident = _int(ident, "id", 0, 2**31 - 1)
    params: dict = {}
    if name in TX_ORIGIN_COMMANDS and "origin" in data:
        # D'où vient la prise d'émission (statistiques d'usage, cahier § 8) : DÉCLARÉ par le client, ne sert JAMAIS à
        # autoriser ou refuser une émission ; absent = « autre »
        if data["origin"] not in TX_ORIGINS:
            raise ProtocolError("invalid_params", "origin : " + ", ".join(TX_ORIGINS))
        params["origin"] = data["origin"]
    if name == "set_frequency":
        params["hz"] = _int(data.get("hz"), "hz", 1, 10_000_000_000)
    elif name == "set_lang":
        lang = data.get("lang")
        if lang not in LANGS:
            raise ProtocolError("invalid_params", "lang : " + ", ".join(LANGS))
        params["lang"] = lang
    elif name == "set_mode":
        mode = data.get("mode")
        if not isinstance(mode, str) or not MODE_RE.fullmatch(mode):
            raise ProtocolError("invalid_params", "mode invalide")
        params["mode"] = mode
        params["passband"] = _int(data.get("passband", 0), "passband", 0, 20_000)
    elif name == "set_squelch":
        value = data.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ProtocolError("invalid_params", "value doit être un nombre entre 0 et 1")
        params["value"] = float(value)
    elif name == "set_function":
        if data.get("name") not in WRITABLE_FUNCS:
            raise ProtocolError("invalid_params", "name doit être l'une des fonctions : " + ", ".join(WRITABLE_FUNCS))
        if not isinstance(data.get("on"), bool):
            raise ProtocolError("invalid_params", "on doit valoir true ou false")
        params["name"], params["on"] = data["name"], data["on"]
    elif name == "set_offset":
        if data.get("name") not in ("RIT", "XIT"):
            raise ProtocolError("invalid_params", "name doit valoir RIT ou XIT")
        params["name"] = data["name"]
        params["hz"] = _int(data.get("hz"), "hz", -OFFSET_MAX_HZ, OFFSET_MAX_HZ)
    elif name == "set_level":
        level, value = data.get("name"), data.get("value")
        if level == "RFPOWER":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or round(float(value), 3) not in POWER_STEPS:
                raise ProtocolError("invalid_params", "value doit être l'une des puissances : " + ", ".join(str(round(p * 100)) for p in POWER_STEPS) + " % (0.05 à 1)")
            params["name"], params["value"] = level, float(value)
        elif level in INT_LEVELS:
            low, high = INT_LEVELS[level]
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ProtocolError("invalid_params", f"value doit être un entier entre {low} et {high}")
            params["name"], params["value"] = level, value
        elif level in FLOAT_LEVELS and level != "SQL":                    # NR, NB (le squelch garde set_squelch)
            low, high = FLOAT_LEVELS[level]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
                raise ProtocolError("invalid_params", f"value doit être un nombre entre {low:g} et {high:g}")
            params["name"], params["value"] = level, float(value)
        else:
            raise ProtocolError("invalid_params", "name doit être l'un des niveaux : RFPOWER, "
                                + ", ".join([*INT_LEVELS, *[n for n in FLOAT_LEVELS if n != "SQL"]]))
    elif name == "memory_save":
        try:
            params["name"], params["hz"], params["mode"], params["favorite"] = validate_fields(
                data.get("name"), data.get("hz"), data.get("mode"), data.get("favorite", False))
        except ValueError as exc:
            raise ProtocolError("invalid_params", str(exc)) from None
        params["memory_id"] = None if data.get("memory_id") is None else _memory_id(data.get("memory_id"))
    elif name in ("memory_delete", "memory_recall"):
        params["memory_id"] = _memory_id(data.get("memory_id"))
    elif name == "spectrum_set":
        setting, value = data.get("name"), data.get("value")
        if setting not in SPECTRUM_SETTINGS:
            raise ProtocolError("invalid_params", "name doit être l'un des réglages : " + ", ".join(SPECTRUM_SETTINGS))
        if setting in ("mode", "speed"):
            if not isinstance(value, str) or len(value) > 16:
                raise ProtocolError("invalid_params", "value doit être un nom de réglage")
        elif setting == "span":
            value = _int(value, "value", 1, 1_000_000)
        elif setting == "filter":
            value = _int(value, "value", 1, 3)
        elif setting == "filter_widths":
            value = None                                    # lecture seule : aucune valeur
        elif setting == "filter_width":
            if not isinstance(value, dict) or set(value) != {"filter", "hz"}:
                raise ProtocolError("invalid_params", "value doit être {filter, hz}")
            value = {"filter": _int(value.get("filter"), "filter", 1, 3), "hz": _int(value.get("hz"), "hz", 50, 10_000)}
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or abs(value) > 100:
            raise ProtocolError("invalid_params", "value doit être un niveau en dB")
        else:
            value = float(value)
        params["name"], params["value"] = setting, value
    elif name == "beeps_set":
        from ..audio.beeps import validate_changes
        changes = {k: v for k, v in data.items() if k not in ("cmd", "id")}
        try:
            params.update(validate_changes(changes))     # liste FERMÉE de réglages et de valeurs
        except ValueError as exc:
            raise ProtocolError("invalid_params", str(exc)) from exc
    elif name == "spectrum_watch":
        if not isinstance(data.get("on"), bool):
            raise ProtocolError("invalid_params", "on doit valoir true ou false")
        params["on"] = data["on"]
    elif name == "bug_report":
        text = data.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_BUG_REPORT_CHARS:
            raise ProtocolError("invalid_params", f"text doit être un texte non vide de {MAX_BUG_REPORT_CHARS} caractères au plus")
        params["text"] = text
    elif name == "selcall_activate":
        code = data.get("code")
        if not isinstance(code, str) or not code.isascii() or not code.isdigit() or not 3 <= len(code) <= 8:
            raise ProtocolError("invalid_params", "code : 3 à 8 chiffres")
        params["code"] = code
    elif name == "selcall_options":
        if "filter_mode" in data:
            if data["filter_mode"] not in ("mute", "attenuate", "chime"):
                raise ProtocolError("invalid_params", "filter_mode : mute, attenuate ou chime")
            params["filter_mode"] = data["filter_mode"]
        if "attenuation_db" in data:
            params["attenuation_db"] = _int(data["attenuation_db"], "attenuation_db", 6, 60)
        if "tx_level_dbfs" in data:
            v = data["tx_level_dbfs"]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not -30 <= v <= -1:
                raise ProtocolError("invalid_params", "tx_level_dbfs : de -30 à -1 dBFS")
            params["tx_level_dbfs"] = float(v)
        if "send_on_tx_end" in data:
            if not isinstance(data["send_on_tx_end"], bool):
                raise ProtocolError("invalid_params", "send_on_tx_end doit valoir true ou false")
            params["send_on_tx_end"] = data["send_on_tx_end"]
        unknown = set(data) - {"cmd", "id", "filter_mode", "attenuation_db", "send_on_tx_end", "tx_level_dbfs"}
        if unknown or not params:
            raise ProtocolError("invalid_params", "filter_mode, attenuation_db, send_on_tx_end et/ou tx_level_dbfs attendus")
    elif name == "freedv_set":
        if not isinstance(data.get("on"), bool) or set(data) - {"cmd", "id", "on"}:
            raise ProtocolError("invalid_params", "on doit valoir true ou false")
        params["on"] = data["on"]
    elif name == "listeners_open":
        if not isinstance(data.get("on"), bool):
            raise ProtocolError("invalid_params", "on doit valoir true ou false")
        params["on"] = data["on"]
    elif name in ("swr_plan", "swr_start"):
        params["low_hz"] = _int(data.get("low_hz"), "low_hz", 1, 10_000_000_000)
        params["high_hz"] = _int(data.get("high_hz"), "high_hz", 1, 10_000_000_000)
        params["points"] = _int(data.get("points"), "points", 2, 200)
        power = data.get("power_pct", 15)
        if isinstance(power, bool) or not isinstance(power, (int, float)) or not math.isfinite(power) or not 1 <= power <= 100:
            raise ProtocolError("invalid_params", "power_pct : puissance en % (1 à 100 ; plafonnée par la station)")
        params["power_pct"] = float(power)
    elif name in ("voice_profile_save", "voice_profile_delete"):
        profile = data.get("name")
        if not isinstance(profile, str) or not 1 <= len(profile.strip()) <= 32 or not profile.strip().isprintable():
            raise ProtocolError("invalid_params", "name : nom de profil de 1 à 32 caractères imprimables")
        params["name"] = profile.strip()
        if name == "voice_profile_save":
            if not isinstance(data.get("settings"), dict):
                raise ProtocolError("invalid_params", "settings : réglages de voix (objet JSON)")
            params["settings"] = data["settings"]
    elif name == "breizh_set":
        unknown = set(data) - {"cmd", "id", "return_gain_db", "bypass"}
        if unknown or not ({"return_gain_db", "bypass"} & set(data)):
            raise ProtocolError("invalid_params", "return_gain_db et/ou bypass attendus")
        if "return_gain_db" in data:
            from ...breizh.store import check_return_gain
            try:
                params["return_gain_db"] = check_return_gain(data["return_gain_db"])
            except ValueError as exc:
                raise ProtocolError("invalid_params", str(exc)) from None
        if "bypass" in data:
            if not isinstance(data["bypass"], bool):
                raise ProtocolError("invalid_params", "bypass doit valoir true ou false")
            params["bypass"] = data["bypass"]
    elif name == "listener_kick":
        account = data.get("account")
        if not isinstance(account, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", account):
            raise ProtocolError("invalid_params", "account : identifiant d'un compte visiteur")
        params["account"] = account
    elif name in ("net_ping", "net_pong"):
        params["seq"] = _int(data.get("seq"), "seq", 0, 2**31 - 1)
        params["t"] = _int(data.get("t"), "t", 0, 2**53)
        if name == "net_pong":
            params["tr"] = _int(data.get("tr"), "tr", 0, 2**53)
        elif data.get("w") is not None:
            params["w"] = _int(data.get("w"), "w", EPOCH_MIN_MS, EPOCH_MAX_MS)
    elif name.startswith("net_") and name not in ("net_clear",):
        try:
            if name == "net_report":
                params["report"] = clean_report(data.get("report"))
            elif name == "net_backlog":
                params["reports"] = clean_backlog(data.get("reports"))
            elif name == "net_stats":
                params["days"] = _int(data.get("days", 30), "days", 1, 90)
                device = data.get("device", "")
                if device != "" and not clean_device(device):
                    raise ReportInvalid("device : identifiant d'appareil (32 caractères hexadécimaux) ou vide")
                params["device"] = device
            elif name == "net_thresholds":
                params.update(clean_thresholds(data))
            elif name == "net_vpn_ignore":
                params["address"] = clean_address(data.get("address"))
            elif name == "net_export":
                params["part"] = _int(data.get("part", 0), "part", 0, 99)
        except ReportInvalid as exc:
            raise ProtocolError("invalid_params", str(exc)) from None
    elif name == "friends":
        unknown = set(data) - {"cmd", "id", "action", "args"}
        if unknown or data.get("action") not in FRIENDS_ACTIONS:
            raise ProtocolError("invalid_params", f"action : une de {', '.join(FRIENDS_ACTIONS)}")
        args = data.get("args", {})
        if not isinstance(args, dict) or len(json.dumps(args, ensure_ascii=False)) > MAX_FRIENDS_ARGS_BYTES:
            raise ProtocolError("invalid_params", f"args : objet JSON de {MAX_FRIENDS_ARGS_BYTES} octets au plus")
        params["action"], params["args"] = data["action"], args
    elif name == "journal":
        unknown = set(data) - {"cmd", "id", "action", "args"}
        if unknown or data.get("action") not in JOURNAL_ACTIONS:
            raise ProtocolError("invalid_params", f"action : une de {', '.join(JOURNAL_ACTIONS)}")
        args = data.get("args", {})
        if not isinstance(args, dict) or len(json.dumps(args, ensure_ascii=False).encode("utf-8")) > MAX_JOURNAL_ARGS_BYTES:
            raise ProtocolError("invalid_params", f"args : objet JSON de {MAX_JOURNAL_ARGS_BYTES} octets au plus")
        params["action"], params["args"] = data["action"], args
    elif name == "express":
        unknown = set(data) - {"cmd", "id", "action", "item"}
        if unknown or data.get("action") not in EXPRESS_ACTIONS:
            raise ProtocolError("invalid_params", f"action : une de {', '.join(EXPRESS_ACTIONS)}")
        if data["action"] == "ack" and data.get("item") not in EXPRESS_ITEMS:
            raise ProtocolError("invalid_params", f"item : un de {', '.join(EXPRESS_ITEMS)}")
        if data["action"] == "view" and "item" in data:
            raise ProtocolError("invalid_params", "item : seulement avec ack")
        params["action"] = data["action"]
        if data["action"] == "ack":
            params["item"] = data["item"]
    elif name == "cattrace":
        unknown = set(data) - {"cmd", "id", "action", "args"}
        if unknown or data.get("action") not in CATTRACE_ACTIONS:
            raise ProtocolError("invalid_params", f"action : une de {', '.join(CATTRACE_ACTIONS)}")
        params["action"], params["args"] = data["action"], _cattrace_args(data["action"], data.get("args", {}))
    elif name == "monitoring":
        unknown = set(data) - {"cmd", "id", "action", "args"}
        if unknown or data.get("action") not in MONITORING_ACTIONS:
            raise ProtocolError("invalid_params", f"action : une de {', '.join(MONITORING_ACTIONS)}")
        args = data.get("args", {})
        if not isinstance(args, dict) or len(json.dumps(args, ensure_ascii=False)) > MAX_MONITORING_ARGS_BYTES:
            raise ProtocolError("invalid_params", f"args : objet JSON de {MAX_MONITORING_ARGS_BYTES} octets au plus")
        params["action"], params["args"] = data["action"], args
    elif name == "diffusion":
        unknown = set(data) - {"cmd", "id", "action", "args"}
        if unknown or data.get("action") not in DIFFUSION_ACTIONS:
            raise ProtocolError("invalid_params", f"action : une de {', '.join(DIFFUSION_ACTIONS)}")
        args = data.get("args", {})
        if not isinstance(args, dict) or len(json.dumps(args, ensure_ascii=False)) > MAX_DIFFUSION_ARGS_BYTES:
            raise ProtocolError("invalid_params", f"args : objet JSON de {MAX_DIFFUSION_ARGS_BYTES} octets au plus")
        params["action"], params["args"] = data["action"], args
    elif name == "sdr":
        unknown = set(data) - {"cmd", "id", "action", "args"}
        if unknown or data.get("action") not in SDR_ACTIONS:
            raise ProtocolError("invalid_params", f"action : une de {', '.join(SDR_ACTIONS)}")
        args = data.get("args", {})
        upload = data["action"] == "capture" and isinstance(args, dict) and args.get("op") == "upload"
        limit = MAX_SDR_UPLOAD_ARGS_BYTES if upload else MAX_SDR_ARGS_BYTES
        if not isinstance(args, dict) or len(json.dumps(args, ensure_ascii=False)) > limit:
            raise ProtocolError("invalid_params", f"args : objet JSON de {limit} octets au plus")
        if data["action"] in ("watch", "listen") and not isinstance(args.get("on"), bool):
            raise ProtocolError("invalid_params", f"{data['action']} : args.on vaut true ou false")
        params["action"], params["args"] = data["action"], args
    elif name == "ft8_set":
        unknown = set(data) - {"cmd", "id", "on"}
        if unknown or not isinstance(data.get("on"), bool):
            raise ProtocolError("invalid_params", "ft8_set : on vaut true ou false, rien d'autre")
        params["on"] = data["on"]
    elif name == "ft8_arm":
        unknown = set(data) - {"cmd", "id", "tx_hz", "origin"}
        if unknown:
            raise ProtocolError("invalid_params", "champs inconnus : " + ", ".join(sorted(unknown))[:80])
        if "tx_hz" in data:
            params["tx_hz"] = _int(data["tx_hz"], "tx_hz", 200, 2900)
    elif name == "ft8_send":
        unknown = set(data) - {"cmd", "id", "message", "parity"}
        message = data.get("message")
        if unknown or not isinstance(message, str) or not 1 <= len(message) <= 40:
            raise ProtocolError("invalid_params", "ft8_send : message (texte de 1 à 40 caractères), parity 0 ou 1")
        params["message"] = message
        if "parity" in data:
            params["parity"] = _int(data["parity"], "parity", 0, 1)
    elif name == "ft8_qso":
        unknown = set(data) - {"cmd", "id", "cq", "parity", "reply_to"}
        cq, reply = data.get("cq"), data.get("reply_to")
        bad = unknown or (cq is None) == (reply is None)
        if cq is not None and (not isinstance(cq, str) or len(cq) > 4):
            bad = True
        if reply is not None and (not isinstance(reply, dict) or set(reply) - {"start_ms", "msg"}
                                  or not isinstance(reply.get("msg"), str) or not 1 <= len(reply["msg"]) <= 40
                                  or isinstance(reply.get("start_ms"), bool) or not isinstance(reply.get("start_ms"), int)):
            bad = True
        if bad:
            raise ProtocolError("invalid_params", "ft8_qso : cq (texte de 4 caractères au plus) ou reply_to {start_ms, msg}")
        if cq is not None:
            params["cq"] = cq
            if "parity" in data:
                params["parity"] = _int(data["parity"], "parity", 0, 1)
        else:
            params["reply_to"] = {"start_ms": reply["start_ms"], "msg": reply["msg"]}
    elif name in ("ft8_stop", "ft8_stop_after", "sstv_tot_ack", "sstv_stop"):
        if set(data) - {"cmd", "id"}:
            raise ProtocolError("invalid_params", f"{name} : sans paramètre")
    elif name == "sstv_send":
        mode = data.get("mode")
        if set(data) - {"cmd", "id", "mode", "origin"} or not isinstance(mode, str) or not 1 <= len(mode) <= 20:
            raise ProtocolError("invalid_params", "sstv_send : mode (nom court du mode SSTV)")
        params["mode"] = mode
    elif name == "sstv_upload":
        mode, chunk = data.get("mode"), data.get("data")
        if set(data) - {"cmd", "id", "mode", "part", "parts", "data"} or not isinstance(mode, str) \
                or not 1 <= len(mode) <= 20 or not isinstance(chunk, str) or not 1 <= len(chunk) <= 48_000:
            raise ProtocolError("invalid_params", "sstv_upload : mode, part, parts, data (base64, 48 000 caractères au plus)")
        params.update(mode=mode, part=_int(data.get("part"), "part", 0, 11), parts=_int(data.get("parts"), "parts", 1, 12),
                      data=chunk)
    elif name == "sstv":
        unknown = set(data) - {"cmd", "id", "action", "args"}
        if unknown or data.get("action") not in SSTV_ACTIONS:
            raise ProtocolError("invalid_params", f"action : une de {', '.join(SSTV_ACTIONS)}")
        args = data.get("args", {})
        if not isinstance(args, dict):
            raise ProtocolError("invalid_params", "args : objet JSON")
        action, clean = data["action"], {}
        limit = MAX_SSTV_ZONES_BYTES if action == "template_zones" else MAX_SSTV_ARGS_BYTES
        if action != "template_upload" and len(json.dumps(args, ensure_ascii=False)) > limit:
            raise ProtocolError("too_large", f"args : {limit} octets au plus")
        allowed = {"set": {"on"}, "gallery": set(), "image": {"image", "part"}, "keep": {"image", "keep"},
                   "delete": {"image"}, "templates": set(), "template": {"template", "part"},
                   "template_upload": {"name", "part", "parts", "data"}, "template_rename": {"template", "name"},
                   "template_delete": {"template"}, "template_zones": {"template", "zones"}}[action]
        if set(args) - allowed:
            raise ProtocolError("invalid_params", f"{action} : champs permis {', '.join(sorted(allowed)) or 'aucun'}")
        for key in ("on", "keep"):
            if key in allowed:
                if not isinstance(args.get(key), bool):
                    raise ProtocolError("invalid_params", f"{action} : args.{key} vaut true ou false")
                clean[key] = args[key]
        if "image" in allowed:
            image_id = args.get("image")
            if not isinstance(image_id, str) or not SSTV_IMAGE_RE.fullmatch(image_id):
                raise ProtocolError("invalid_params", f"{action} : args.image = identifiant d'une image de la galerie")
            clean["image"] = image_id
        if "template" in allowed:
            tid = args.get("template")
            if not isinstance(tid, str) or not SSTV_TEMPLATE_RE.fullmatch(tid):
                raise ProtocolError("invalid_params", f"{action} : args.template = identifiant d'un gabarit")
            clean["template"] = tid
        if "name" in allowed:
            tpl_name = args.get("name")
            if not isinstance(tpl_name, str) or not 1 <= len(tpl_name) <= 40:
                raise ProtocolError("invalid_params", f"{action} : args.name = texte de 1 à 40 caractères")
            clean["name"] = tpl_name
        if action == "template_upload":
            clean["parts"] = _int(args.get("parts"), "parts", 1, 9)
            clean["part"] = _int(args.get("part"), "part", 0, clean["parts"] - 1)
            chunk = args.get("data")
            if not isinstance(chunk, str) or not 1 <= len(chunk) <= 48_000:
                raise ProtocolError("invalid_params", "template_upload : args.data = base64 de 48 000 caractères au plus")
            clean["data"] = chunk
        elif "part" in allowed:
            clean["part"] = _int(args.get("part", 0), "part", 0, 99)
        if action == "template_zones":                    # forme ici, contenu vérifié par sstv/templates.py
            zones = args.get("zones")
            if not isinstance(zones, list) or len(zones) > 8 or not all(isinstance(z, dict) for z in zones):
                raise ProtocolError("invalid_params", "template_zones : args.zones = liste de 8 zones au plus")
            clean["zones"] = zones
        params["action"], params["args"] = action, clean
    elif name == "cw_arm":
        unknown = set(data) - {"cmd", "id", "mode", "wpm", "tone_hz", "delay_ms", "align", "interface", "net", "origin"}
        if unknown:
            raise ProtocolError("invalid_params", "champs inconnus : " + ", ".join(sorted(unknown))[:80])
        if data.get("mode", "A") != "A":
            raise ProtocolError("invalid_params", "mode : A (tonalité recréée par la station)")
        params["mode"] = "A"
        params["wpm"] = _int(data.get("wpm", 20), "wpm", 5, 40)
        for key, low, high in (("tone_hz", 300, 1200), ("delay_ms", 150, 500)):
            if key in data:
                value = data[key]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                        or not low <= value <= high:
                    raise ProtocolError("invalid_params", f"{key} : nombre de {low} à {high}")
                params[key] = float(value)
        if not isinstance(data.get("align", False), bool):
            raise ProtocolError("invalid_params", "align doit valoir true ou false")
        params["align"] = data.get("align", False)
        if data.get("interface", "straight") not in CW_INTERFACES:
            raise ProtocolError("invalid_params", "interface : " + ", ".join(CW_INTERFACES))
        params["interface"] = data.get("interface", "straight")
        if data.get("net", "") not in CW_NETS:
            raise ProtocolError("invalid_params", "net : " + ", ".join(n for n in CW_NETS if n))
        params["net"] = data.get("net", "")
    elif name == "power_off":
        if data.get("confirm") is not True or set(data) - {"cmd", "id", "confirm"}:
            raise ProtocolError("invalid_params", "confirm doit valoir true (arrêt confirmé par l'opérateur)")
    elif name == "power_on":
        how = data.get("how", "button")
        if how not in ("connect", "button") or set(data) - {"cmd", "id", "how"}:
            raise ProtocolError("invalid_params", "how : connect (à la connexion) ou button")
        params["how"] = how
    elif name == "host_shutdown":
        if data.get("confirm") is not True or set(data) - {"cmd", "id", "confirm"}:
            raise ProtocolError("invalid_params", "confirm doit valoir true (arrêt confirmé par l'opérateur)")
    elif name == "rig_settings_apply":
        ids = data.get("ids")
        if (not isinstance(ids, list) or not 1 <= len(ids) <= 16 or set(data) - {"cmd", "id", "ids"}
                or not all(isinstance(i, str) and RIG_SETTING_ID_RE.fullmatch(i) for i in ids) or len(set(ids)) != len(ids)):
            raise ProtocolError("invalid_params", "ids : 1 à 16 identifiants de réglage (message rig_settings)")
        params["ids"] = list(ids)
    elif name == "scan_start":
        extra = set(data) - {"cmd", "id", "source", "favorites_only", "step_hz", "dwell_ms", "hang_s", "resume",
                             "spectrum", "acquire_s", "present_s", "zone", "low_hz", "high_hz", "modes"}
        source = data.get("source", "memories")
        if extra or source not in ("memories", "range"):
            raise ProtocolError("invalid_params", "source : memories ou range ; champs : favorites_only, step_hz, "
                                                  "dwell_ms, hang_s, resume")
        params["source"] = source
        fav = data.get("favorites_only", False)
        if not isinstance(fav, bool):
            raise ProtocolError("invalid_params", "favorites_only doit valoir true ou false")
        params["favorites_only"] = fav
        if data.get("step_hz") is not None:
            params["step_hz"] = _int(data.get("step_hz"), "step_hz", 500, 100_000)
        if data.get("dwell_ms") is not None:
            params["dwell_ms"] = _int(data.get("dwell_ms"), "dwell_ms", 100, 5000)
        hang = data.get("hang_s", 5)
        if isinstance(hang, bool) or not isinstance(hang, (int, float)) or not math.isfinite(hang) or not 0 <= hang <= 60:
            raise ProtocolError("invalid_params", "hang_s : secondes d'attente après la voix (0 à 60)")
        params["hang_s"] = float(hang)
        resume = data.get("resume", "resume")
        if resume not in ("resume", "stop"):
            raise ProtocolError("invalid_params", "resume : resume (reprendre) ou stop (rester sur la voix)")
        params["resume"] = resume
        spectrum = data.get("spectrum", False)
        if not isinstance(spectrum, bool):
            raise ProtocolError("invalid_params", "spectrum doit valoir true ou false (scan guidé par le waterfall)")
        params["spectrum"] = spectrum
        if data.get("acquire_s") is not None:              # scan guidé : acquisition large du waterfall
            params["acquire_s"] = _int(data.get("acquire_s"), "acquire_s", 10, 60)
        if data.get("present_s") is not None:              # scan guidé : présentation de chaque station, son ouvert
            params["present_s"] = _int(data.get("present_s"), "present_s", 5, 60)
        zone = data.get("zone")
        if zone is not None:                                # zone de la plage (hello.scan_zones, ex. « dx » du 27 MHz)
            if not isinstance(zone, str) or not zone.isascii() or not zone.isalpha() or not 1 <= len(zone) <= 16:
                raise ProtocolError("invalid_params", "zone : identifiant d'une zone de hello.scan_zones")
            params["zone"] = zone
        low, high = data.get("low_hz"), data.get("high_hz")
        if low is not None or high is not None:             # plage choisie (modèle de scan)
            if low is None or high is None or zone is not None:
                raise ProtocolError("invalid_params", "low_hz et high_hz ensemble, jamais avec zone")
            params["low_hz"] = _int(low, "low_hz", 100_000, 10_000_000_000)
            params["high_hz"] = _int(high, "high_hz", 100_000, 10_000_000_000)
            if params["high_hz"] <= params["low_hz"]:
                raise ProtocolError("invalid_params", "high_hz doit dépasser low_hz")
        modes = data.get("modes")
        if modes is not None:                               # modes cherchés par le scan guidé
            if not isinstance(modes, list) or not modes or any(m not in ("USB", "LSB", "AM", "FM") for m in modes):
                raise ProtocolError("invalid_params", "modes : liste de USB, LSB, AM, FM")
            params["modes"] = list(dict.fromkeys(modes))
    elif name == "scan_template_save":                  # modèle de scan nommé (vérifié par scan/templates.py)
        from ...scan.templates import TemplateError, check as check_template
        replace = data.get("replace", False)
        fields = {k: v for k, v in data.items() if k not in ("cmd", "id", "replace")}
        if not isinstance(replace, bool) or set(fields) - {"name", "low_hz", "high_hz", "modes", "acquire_s",
                                                           "present_s", "resume", "silence"}:
            raise ProtocolError("invalid_params", "name, low_hz, high_hz, modes, acquire_s, present_s, resume, "
                                                  "silence, replace")
        try:
            params.update(check_template(fields))
        except TemplateError as exc:
            raise ProtocolError("invalid_params", str(exc)) from None
        params["replace"] = replace
    elif name == "scan_template_delete":
        tname = data.get("name")
        if set(data) - {"cmd", "id", "name"} or not isinstance(tname, str) or not 1 <= len(tname) <= 40:
            raise ProtocolError("invalid_params", "name : nom du modèle")
        params["name"] = tname
    elif name in ("scan_exclude_add", "scan_exclude_remove"):     # fréquences sautées par le scan guidé
        mode = data.get("mode")
        if set(data) - {"cmd", "id", "hz", "mode"} or not isinstance(mode, str) or not MODE_RE.fullmatch(mode):
            raise ProtocolError("invalid_params", "hz (Hz) et mode (USB, LSB, AM, FM…) de la station à sauter")
        params["hz"] = _int(data.get("hz"), "hz", 100_000, 10_000_000_000)
        params["mode"] = mode.upper()
    elif name in ("scan_stop", "scan_skip", "scan_return"):
        if set(data) - {"cmd", "id"}:
            raise ProtocolError("invalid_params", f"{name} ne prend aucun paramètre")
    elif name == "sqlvox_sample":
        if set(data) - {"cmd", "id", "label"} or data.get("label") not in ("voice", "other"):
            raise ProtocolError("invalid_params", "label : voice ou other")
        params["label"] = data["label"]
    elif name == "wol_wake":
        mac = parse_wol_mac(data.get("mac"))
        if mac is None or set(data) - {"cmd", "id", "mac"}:
            raise ProtocolError("invalid_params", "mac : adresse MAC d'un équipement de la liste")
        params["mac"] = mac
    elif name == "layout_save":
        profile = data.get("profile")
        if not isinstance(profile, dict):
            raise ProtocolError("invalid_params", "profile doit être un objet (profil de mise en page)")
        params["profile"] = profile                         # validé en détail par la session (capacités du poste)
    return Command(name, ident, params)
