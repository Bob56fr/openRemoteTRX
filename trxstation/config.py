# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Chargement, validation et écriture de station.toml (stdlib uniquement).

Principe de conception : en cas de doute, on refuse d'émettre.
  - une liste de bandes vide signifie « émission interdite » ;
  - toute incohérence entre les temporisations de sécurité est une erreur bloquante.
"""
from __future__ import annotations

import ipaddress
import math
import json
import re
import tomllib
from dataclasses import dataclass, field, fields
from datetime import date
from pathlib import Path

from .i18n import tool_translator
from .passwords import is_valid_hash
from .paths import default_state_dir, default_status_path


def _t(_key: str, **fields) -> str:
    """Message montré à l'opérateur (problème bloquant, avertissement), dans la langue de l'outil (lot L3) :
    catalogues `trxstation/i18n/checks.<langue>.json`, le français en référence. Lu À CHAQUE APPEL (jamais au
    chargement du module). Les noms de réglages ([safety] tot_s…) restent tels quels dans toutes les langues."""
    return tool_translator("checks")(_key, **fields)       # `_key` : un champ du texte peut s'appeler `key`


SCHEMA_VERSION = 1
DUMMY_MODEL = 1  # modèle factice Hamlib : simule un poste, sans matériel
PTT_TYPES = ("RIG", "RTS", "DTR", "GPIO", "GPION", "NONE")  # noms Hamlib (RIG = via CAT)


class ConfigError(ValueError):
    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


@dataclass
class Rig:
    model: int = 0                 # numéro Hamlib (rigctl -l)
    port: str = ""                 # ex. /dev/serial/by-id/usb-...  (vide pour le modèle factice)
    speed: int | None = None       # débit série ; None = défaut Hamlib du modèle
    ptt_type: str = "RIG"          # RIG (CAT), RTS, DTR, GPIO, GPION, NONE
    ptt_port: str = ""             # périphérique PTT si différent du port CAT
    extra_conf: list[str] = field(default_factory=list)  # options -C de rigctld
    tx_modes: list[str] = field(default_factory=list)    # modes où l'émission est permise (vide = aucune restriction)
    max_power_w: int = 0                                 # puissance maximale du poste en watts ; 0 = inconnue (la page affiche des %)
    tuner: bool = False                                  # coupleur d'antenne du poste utilisé : réglages d'accord vérifiés à chaque connexion
    # Identité USB des ports (« 10C4:EA70 SN=01D0F21E IF=00 », usbports.py), relevée par openRemoteTRX Console (menu 2.8) ; vérifiée
    # avant un allumage à distance (docs/alimentation-poste-cahier-des-charges.md § 4.1) ; vide = non relevée
    port_usb: str = ""
    ptt_port_usb: str = ""

    def rigctld_args(self, host: str, tcp_port: int) -> list[str]:
        args = ["rigctld", "-m", str(self.model), "-T", host, "-t", str(tcp_port)]
        if self.port:
            args += ["-r", self.port]
        if self.speed:
            args += ["-s", str(self.speed)]
        if self.ptt_type != "RIG":
            args += ["-P", self.ptt_type]
        if self.ptt_port:
            args += ["-p", self.ptt_port]
        for conf in self.extra_conf:
            args += ["-C", conf]
        return args + ["-C", NO_CACHE_CONF]          # EN DERNIER : Hamlib garde la dernière valeur d'une option


@dataclass
class Audio:
    capture_device: str = ""       # audio reçu du TRX (ex. plughw:CARD=CODEC,DEV=0)
    playback_device: str = ""      # audio injecté vers le TRX
    sample_rate: int = 48000       # seul 48000 est géré (Opus)
    rx_gain_db: float = 0.0        # gain appliqué au son reçu (openRemoteTRX Console, menu 2.9)
    rx_limiter: bool = True        # limiteur du son reçu (crête à -1 dBFS) avant les terminaux ; coupé = saturation possible
    tx_gain_db: float = 0.0        # gain appliqué au son émis (prudence : un excès sature l'émetteur)


ROLES = ("operator", "listener")     # listener = visiteur en réception seule (docs/visiteurs-cahier-des-charges.md)
PSEUDO_MAX = 32


@dataclass
class ClientAuth:
    id: str = ""                   # identifiant de connexion (ex. phone, car)
    token: str = ""                # ANCIEN secret en clair (16 caractères au moins) : accepté, mais à remplacer
    password_hash: str = ""        # empreinte scrypt du mot de passe (trx-setup --add-client / --set-password)
    role: str = "operator"         # operator | listener (visiteur : écoute et affichage seulement) ; absent = operator
    pseudo: str = ""               # nom montré aux autres connectés (jamais l'identifiant) ; plusieurs comptes peuvent le partager
    enabled: bool = True           # false : connexion refusée, connexion en cours fermée
    expires: str = ""              # AAAA-MM-JJ : refusé après ce jour (heure locale de la station) ; vide = jamais
    admin: bool = False            # true : peut aussi ouvrir openRemoteTRX Console sur le réseau ([remote_console], menu 4.6)

    def __post_init__(self) -> None:
        if isinstance(self.expires, date):      # date TOML écrite sans guillemets : expires = 2026-12-31
            self.expires = self.expires.isoformat()

    def expired(self, today: date) -> bool:
        if not self.expires:
            return False
        try:
            return today > date.fromisoformat(self.expires)
        except (TypeError, ValueError):
            return True                         # illisible (refusé par la validation) : refusé, par prudence


@dataclass
class Access:
    """Visiteurs en réception seule (docs/visiteurs-cahier-des-charges.md). Relu par la passerelle sans redémarrer."""
    max_listeners: int = 0              # visiteurs connectés en même temps ; 0 = fonction désactivée
    max_operators: int = 4              # connexions opérateur : quota à part, jamais pris par un visiteur
    listeners_need_operator: bool = True   # true : visiteurs admis SEULEMENT si un opérateur est connecté à distance
    operator_grace_s: int = 60          # après la perte du dernier opérateur : attente avant de déconnecter les visiteurs
    listeners_outside_bands: bool = False  # false : silence pour les visiteurs quand la réception sort des [[bands]]
    listener_spectrum_fps: int = 5      # spectre HF des visiteurs : images par seconde au plus (l'opérateur garde max_fps)
    # Son du SDR pour les visiteurs (lot S1b-3, cahier du SDR § 13.3) : UN mélange fait par la station, commun à tous ;
    # seulement quand la fréquence écoutée par le SDR est dans les [[bands]] (listeners_outside_bands n'y joue pas)
    listeners_sdr: bool = False         # false (défaut) : les visiteurs n'entendent que le poste
    listeners_sdr_balance: int = 0      # -100 = poste seul … 0 = les deux à plein … +100 = SDR seul
    listeners_sdr_priority: bool = False   # true : SDR baissé de 12 dB tant que le squelch du POSTE est ouvert (dcd)
    # Surcharge (gateway/api/overload.py) : au-delà pendant 10 s, visiteurs déconnectés ; retour sous les seuils 5 min
    overload_temp_c: int = 70           # température du processeur (°C) ; 70 : décision de l'utilisateur (2026-11-11)
    overload_cpu_pct: int = 90          # charge de tous les cœurs (%)
    overload_lag_ms: int = 100          # retard de la boucle de la passerelle (ms)
    overload_mem_pct: int = 10          # mémoire libre minimale (%)


@dataclass
class Power:
    """Allumage et extinction du poste à distance (docs/alimentation-poste-cahier-des-charges.md) : réglages de la
    STATION seulement, mis en service par openRemoteTRX Console (menu 2.8) ; hors service par défaut."""
    enabled: bool = False               # false : ni allumage ni extinction à distance (fonction « power » non annoncée)
    on_timeout_s: int = 30              # attente de la réponse du poste après l'ordre d'allumage (5 à 120 s)
    idle_off: bool = False              # extinction automatique après idle_off_hours sans aucune connexion
    idle_off_hours: int = 4             # 1 à 168 h
    notify: bool = False                # alerte ntfy à chaque allumage, extinction ou échec


@dataclass
class Swr:
    """Mesure de TOS (docs/tos-cahier-des-charges.md) : réglages de la STATION seulement (jamais depuis un client)."""
    enabled: bool = True                # false : mesure absente (fonction « swr » non annoncée)
    max_power_pct: int = 50             # plafond de puissance en % de la puissance du poste (jamais au-dessus de 50)
    max_points: int = 50                # points d'une mesure au plus
    point_tx_max_s: float = 2.0         # émission d'un point au plus (plafond de l'étalonnage du temps de lecture)


@dataclass
class Cw:
    """Manipulation CW (étape 413, docs/exp-cw/cahier-des-charges.md § 10) : manipulation depuis l'écran
    tactile de l'application Android, tonalité recréée par la station (mode A). Réglages de la STATION seulement ;
    désactivée par défaut, notice de station.toml (section [cw])."""
    enabled: bool = False               # désactivé par défaut (fonction « cw » non annoncée)
    modes: list[str] = field(default_factory=lambda: ["A"])   # A seulement dans le POC (C plus tard)
    data_mode: str = ""                 # mode du poste EXIGÉ pour le mode A (un mode de tx_modes) ; jamais changé par la station ;
    # vide = mode numérique de la station ([digital] mode, sinon fiche du poste : étape 591)
    tone_hz: float = 700.0              # tonalité recréée (300 à 1200 Hz)
    edge_ms: float = 5.0                # fronts en cosinus surélevé (3 à 8 ms)
    delay_ms: float = 300.0             # rejeu (150 à 500 ms) ; valeur de départ si adaptive
    adaptive: bool = False              # rejeu adaptatif ENTRE séquences (p95 de la gigue + 50 ms, dans les bornes)
    delay_min_ms: float = 150.0
    delay_max_ms: float = 500.0
    lease_grace_ms: float = 60.0        # marge du bail (20 à 200 ms)
    max_keydown_ms: float = 2000.0      # appui continu au plus (100 à 5000 ms, plafond 5 s)
    seq_gap_ms: float = 1500.0          # silence de fin de séquence
    ptt_variant: str = "hang"           # « hang » (V2, défaut : relâché après hang_ms) ; « hold » (V1 : PTT tenu pendant l'armement)
    idle_disarm_s: float = 8.0          # désarmement après ce temps sans manipulation (2 à 60 s)
    hang_ms: float = 600.0              # V2 : silence avant de relâcher le PTT (200 à 3000 ms), repris au front suivant


@dataclass
class Netprobe:
    """Sonde de qualité réseau (docs/netprobe-cahier-des-charges.md) : mesure et affiche, n'agit JAMAIS sur l'émission.
    Seuils de l'indicateur = valeurs de DÉPART ; ceux choisis par l'opérateur (state_dir/netprobe/seuils.json) priment."""
    enabled: bool = True                # false : aucune mesure (fonction « netprobe » non annoncée)
    heartbeat_interval_s: float = 1.0   # période du battement réseau (0.5 à 10 s)
    outage_missed_beats: int = 3        # battements sans écho pour déclarer une coupure (2 à 20)
    lan_target: str = "auto"            # box à sonder (auto = passerelle par défaut) : sondes de la station
    internet_target: str = "1.1.1.1"    # cible Internet des sondes ; "" = aucune
    loss_warn_pct: float = 2.0          # perte sur 60 s : palier orange
    loss_alert_pct: float = 5.0         # palier rouge (5 % : décision de l'utilisateur, 2026-11-11)
    rtt_warn_ms: int = 250              # aller-retour p95 sur 60 s : palier orange
    rtt_alert_ms: int = 600             # palier rouge
    alert_outage_s: int = 10            # coupure plus longue : alerte ntfy (0 = aucune)
    alert_cooldown_s: int = 300         # délai minimal entre deux alertes de la sonde
    log_retention_days: int = 7         # résumés de 10 s
    stats_retention_days: int = 30      # coupures et résumés horaires
    vpn_shared_warn: bool = True        # avertir quand deux appareils semblent partager un profil VPN
    rsrp_warn_dbm: int = -105           # signal 4G/5G (application) : palier orange
    rsrp_alert_dbm: int = -115          # palier rouge
    sinr_warn_db: int = 3               # rapport signal/bruit : palier orange
    sinr_alert_db: int = 0              # palier rouge


BREIZH_DEFAULT_PORT = 47100
BREIZH_KEY_FILE = "breizh.key"     # à côté de station.toml quand key_file est vide
# Réseaux admis pour [breizh] host : le micro circule EN CLAIR, jamais vers une adresse publique.
BREIZH_NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8",
    "fd00::/8", "fe80::/10", "::1/128"))


@dataclass
class Breizh:
    """Breizh Audio Box dans la chaîne d'émission (docs/breizh-cahier-des-charges.md). Réglages de la station ;
    la clé d'appairage est dans un fichier à part (key_file), le volume retour dans state_dir/breizh.json."""
    enabled: bool = False             # fonction disponible sur cette station
    host: str = ""                    # adresse IP PRIVÉE du PC de Breizh (pas de nom d'hôte)
    port: int = BREIZH_DEFAULT_PORT   # port UDP de Breizh
    key_file: str = ""                # clé d'appairage ; vide = breizh.key à côté de station.toml
    block_timeout_ms: int = 40        # bloc pas revenu à temps : il part « sec » à fallback_gain_db
    lost_ms: int = 100                # aucun retour valable pendant ce délai : repli en direct
    fallback_gain_db: float = -6.0    # gain du son direct en repli
    reactivate_after_s: int = 60      # stabilité exigée avant le retour automatique (0 = seulement à la main)


PRESENCE_DEFAULT_RELAY = "https://relay.rf-diy.com"   # relais de rf-diy.com sur son VPS (étape 342 ; avant : WordPress mutualisé)
PRESENCE_KEY_FILE = "presence.key"   # dans state_dir/presence/ quand key_file est vide
# Relais : https:// obligatoire ; http:// permis SEULEMENT vers la machine elle-même (essais avec un relais local).
_PRESENCE_RELAY_RE = re.compile(r"(https://[a-z0-9.-]{1,100}|http://(127\.0\.0\.1|localhost))(:\d{1,5})?(/[A-Za-z0-9._~-]+)*")


@dataclass
class Presence:
    """Présence de groupe (docs/presence-cahier-des-charges.md) : module « presence », sans AUCUN droit sur le poste.
    Groupes, partage, pseudo et clés de groupe sont dans state_dir/presence/ (choisis depuis la page, l'application
    ou openRemoteTRX Console), jamais ici."""
    enabled: bool = False             # false : le module attend sans rien envoyer
    relay_url: str = PRESENCE_DEFAULT_RELAY   # relais (https:// ; http:// seulement vers 127.0.0.1 pour les essais)
    key_file: str = ""                # clés de la station ; vide = state_dir/presence/presence.key


MONLINK_KEY_FILE = "monlink.key"     # dans state_dir/monlink/ quand key_file est vide

REMOTE_ACCESS_DEFAULT_RELAY = "tunnel.acces.rf-diy.com"   # relais d'accès de rf-diy.com (docs/protocole-acces.md)
_REMOTE_ACCESS_RELAY_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")
_REMOTE_ACCESS_CONTACT_RE = re.compile(r"^[^@\s<>\"]{1,64}@[^@\s<>\"]{1,189}\.[^@\s<>\".]{2,}$")


@dataclass
class RemoteAccess:
    """Accès par Internet sans réglage de la box (docs/relais-acces-cahier-des-charges.md) : la station ouvre un tunnel
    SORTANT vers le relais d'accès de rf-diy.com, qui ne déchiffre jamais rien (TLS de bout en bout avec le certificat
    de la station). Clés, identifiant et certificat dans state_dir/remote_access/, jamais ici. Visiteurs refusés par
    ce chemin. Le tunnel ne touche jamais au poste ni au PTT : il transporte seulement les requêtes de la page."""
    enabled: bool = False             # trx-setup le propose coché ; false : rien ne part vers le relais
    relay: str = REMOTE_ACCESS_DEFAULT_RELAY   # nom du relais (TLS vérifié, port 443)
    contact: str = ""                 # adresse électronique facultative donnée au relais à l'inscription
    ct_watch: bool = True             # journaux Certificate Transparency vérifiés chaque jour (lot R5) ; false : jamais


@dataclass
class MonitorLink:
    """Monitoring inter-stations (docs/cdc-monitoring.md § 17) : module « monlink », sans AUCUN droit sur le poste.
    Liaisons, profils d'envoi et pseudo sont dans state_dir/monlink/ (choisis dans openRemoteTRX Console), jamais ici. Clés À
    PART de la présence (décision de l'utilisateur du 2026-11-16) : les deux services ne peuvent pas être reliés."""
    enabled: bool = False             # false : le module attend sans rien envoyer ni relever
    relay_url: str = PRESENCE_DEFAULT_RELAY   # même relais que la présence (routes /v1/mon/)
    key_file: str = ""                # clés du monitoring ; vide = state_dir/monlink/monlink.key


@dataclass
class Journal:
    """Journal de trafic (docs/journal-trafic-cahier-des-charges.md, docs/protocole-journal.md) : module « journal »,
    sans AUCUN droit sur le poste. Les QSO, les réglages des QSO probables (choisis par l'opérateur) et les notes sont
    dans state_dir/journal/, jamais ici ; secrets des services en ligne : fichier à part (lot J4)."""
    enabled: bool = False             # false : le module attend sans rien enregistrer
    cb: bool = False                  # activité CB tenue (journal à part) ; false : rien hors des bandes amateur
    callsign: str = ""                # indicatif radioamateur de la station (STATION_CALLSIGN des QSO RA)
    cb_callsign: str = ""             # identifiant CB de la station (QSO CB)
    locator: str = ""                 # locator de la station (MY_GRIDSQUARE ; distance et azimut)
    lookup: list[str] = field(default_factory=lambda: ["hamqth", "qrz"])   # annuaires, par priorité (comptes : journal.key)
    lookup_cache_days: int = 30       # durée du cache des fiches d'annuaire (1 à 365 jours)


CATTRACE_TRIGGERS = ("rprt", "timeout", "link", "protocol", "slow", "freq_jump", "freq_change", "ptt_mismatch",
                     "ptt_change", "reply_mismatch", "unknown_cmd", "safety_cut")
CATTRACE_DEFAULT_TRIGGERS = ["rprt", "timeout", "link", "freq_jump", "ptt_mismatch", "reply_mismatch", "safety_cut"]
_CATTRACE_COMMAND_RE = re.compile(r"[A-Za-z\\][A-Za-z0-9_ ;.\-]{0,31}")
_ORT_RE = re.compile(r"ORT-\d{4}")


@dataclass
class Cattrace:
    """Traceur CAT (docs/trace-cat-cahier-des-charges.md) : capture EN LECTURE SEULE des échanges avec rigctld, en
    mémoire ; un déclencheur fige une copie de la fenêtre autour de lui dans state_dir/traces/. Rien n'est jamais
    envoyé au poste ; page réservée aux comptes administrateurs."""
    enabled: bool = True              # false : aucune capture, rubrique absente de la page
    buffer_entries: int = 20_000      # échanges gardés en mémoire (1 000 à 200 000)
    slow_ms: int = 500                # échange plus long = « lent » (50 à 10 000 ms)
    pre_s: int = 30                   # trace figée : secondes avant le déclencheur (0 à 300)
    post_s: int = 10                  # trace figée : secondes après (0 à 120)
    cooldown_s: int = 60              # une trace figée au plus par période (10 à 3 600 s)
    max_files: int = 20               # traces figées gardées (1 à 200), les plus anciennes supprimées
    max_file_kb: int = 2048           # taille d'une trace figée (64 à 16 384 Ko) : au-delà, les plus anciens échanges tombent
    triggers: list[str] = field(default_factory=lambda: list(CATTRACE_DEFAULT_TRIGGERS))   # parmi CATTRACE_TRIGGERS
    commands: list[str] = field(default_factory=list)   # début de commande qui fige (« L RFPOWER », « w FT; »), 10 au plus
    ort_codes: list[str] = field(default_factory=list)  # codes d'erreur qui figent (« ORT-2005 »), 10 au plus


@dataclass
class Sqlvox:
    """SQLvox, squelch vocal (docs/scan-cahier-des-charges.md § 26). Lot SV1 : banc d'extraits étiquetés par les
    opérateurs (« Voix » / « Pas voix » : les 10 dernières secondes reçues, gardées dans state_dir/sqlvox-banc/).
    Réception seule : rien ne touche au poste ni à l'émission."""
    bench: bool = False               # true : boutons « Voix » / « Pas voix » chez les opérateurs, extraits gardés
    bench_max: int = 200              # extraits gardés au plus (10 à 2 000 ; ~1 Mo chacun) ; refus au-delà


@dataclass
class Scan:
    """Scan de fréquences (docs/scan-cahier-des-charges.md § 4 et § 28, lot SC6a) : plages d'usage AJOUTÉES par
    l'opérateur de la station aux plages fixes (bandes amateur, CB, 1600-2000, 2000-5000, 6125-6846 kHz). Réception
    seule ; réglage de la station seulement (jamais depuis un client). La plus petite plage qui contient la fréquence
    du poste l'emporte, coupée aux segments de relais du poste."""
    ranges: list[str] = field(default_factory=list)   # « Nom: bas-haut » en kHz, ex. "Marine: 2170-2194" ; 20 au plus


SCAN_RANGES_MAX = 20
SCAN_RANGE_KHZ = (100.0, 470_000.0)    # bornes permises d'une plage (kHz)
SCAN_RANGE_MIN_KHZ = 10.0              # deux canaux de 5 kHz au moins
_SCAN_RANGE_RE = re.compile(r"^\s*([^:]{1,24}?)\s*:\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*$")


def scan_range_parts(text: object) -> tuple[str, float, float] | None:
    """« Marine: 2170-2194 » -> ("Marine", 2170.0, 2194.0) ; None si la forme ou les bornes ne vont pas."""
    if not isinstance(text, str):
        return None
    m = _SCAN_RANGE_RE.match(text)
    if m is None:
        return None
    name, low, high = m.group(1).strip(), float(m.group(2)), float(m.group(3))
    if not name or not SCAN_RANGE_KHZ[0] <= low < high <= SCAN_RANGE_KHZ[1] or high - low < SCAN_RANGE_MIN_KHZ:
        return None
    return name, low, high


@dataclass
class Sstv:
    """SSTV (docs/sstv-cahier-des-charges.md). Lot SS1a : réception sur la station (images rangées dans
    state_dir/sstv/galerie/). Réception seule : rien ne touche au poste ni à l'émission."""
    rx_watch: bool = False            # true : veille sans client (images décodées même sans opérateur en mode SSTV)
    rx_source: str = "rig"            # rig (son du poste), sdr (canal du SDR, lot MC2), both
    sdr_freq: int = 14_230_000        # fréquence (Hz) de la veille par le SDR ; LSB sous 10 MHz, USB au-dessus
    sdr_retune: bool = False          # true : sans opérateur sur le SDR, la veille SSTV le recale sur sdr_freq (MC2c)
    gallery_max: int = 100            # images gardées sur la station (10 à 1 000)
    discard_partial: bool = True      # jeter une image arrêtée avant partial_min_pct de sa hauteur
    partial_min_pct: int = 20         # 1 à 100
    # Émission (lot SS2a, cahier § 6) : désactivée par défaut ; TOT réservé à chaque image = durée + marge,
    # jamais au-delà de [safety] tot_ceiling_s
    tx_enabled: bool = False
    tot_margin_s: int = 5             # 4 à 15
    templates_max: int = 50           # gabarits gardés sur la station (lot SS3, cahier § 8) : 1 à 200


SSTV_SOURCES = ("rig", "sdr", "both")


@dataclass
class Digital:
    """Réglages communs aux modes numériques (docs/ft8-cahier-des-charges.md § 10.1, décision 12) : mode du poste mis
    par la station quand l'opérateur choisit le mode FT8 ; vide = mode conseillé par la fiche technique du poste
    (`trxstation/rigspec`, `[digital] mode` : PKTUSB sur les Icom, USB sur les Yaesu ; étape 591)."""
    mode: str = ""                    # mode du poste en numérique (PKTUSB sur un Icom, USB possible sur un Yaesu)
    # Réglages de réception du poste à l'entrée d'un mode numérique (lot N1, cahier numerique-etalonnage § 7) :
    # "auto" = NR, NB, ANF, compresseur mis à leur valeur numérique (profil de la fiche du poste) puis remis à la
    # sortie ; "never" = jamais touchés.
    rx_settings: str = "auto"
    keep_nb: bool = False             # true = NB laissé tel quel (parasite local proche : décision QN7)


DIGITAL_DEFAULT_MODE = "PKTUSB"
DIGITAL_RX_SETTINGS = ("never", "auto")   # [digital] rx_settings (lot N1 ; « demander » viendra avec les écrans)


def rig_digital_mode(model: int) -> str:
    """Mode numérique conseillé par la fiche technique du modèle (PKTUSB si la fiche est illisible)."""
    try:
        from .rigspec import load
        return load(int(model)).digital.mode
    except Exception:                    # noqa: BLE001 : fiche livrée défectueuse = défaut sûr, signalé par les tests
        return DIGITAL_DEFAULT_MODE


def digital_mode(cfg: "Config") -> str:
    """Mode du poste en numérique : `[digital] mode`, sinon celui de la fiche technique du poste."""
    return _mode_name(cfg.digital.mode) or rig_digital_mode(cfg.rig.model)


def cw_data_mode(cfg: "Config") -> str:
    """Mode du poste exigé par la manipulation CW : `[cw] data_mode`, sinon le mode numérique de la station."""
    return _mode_name(cfg.cw.data_mode) or digital_mode(cfg)


def _mode_name(value: object) -> str:
    return value.strip().upper() if isinstance(value, str) else ""


FT8_DEFAULT_FREQUENCIES = [1_840_000, 3_573_000, 5_357_000, 7_074_000, 10_136_000, 14_074_000, 18_100_000,
                           21_074_000, 24_915_000, 28_074_000, 50_313_000, 144_174_000]


@dataclass
class Ft8:
    """FT8 (docs/ft8-cahier-des-charges.md § 10.3). Lot W1b : mode FT8 en RÉCEPTION (poste mis dans le mode numérique
    et sur la fréquence FT8 de la bande, décodage en deux temps, messages vers les clients). Lot W2 : émission
    manuelle si `tx_enabled` (gateway/ft8_tx.py)."""
    enabled: bool = False             # offre le mode FT8 aux opérateurs (hello.features « ft8 »)
    ft8lib_path: str = "trx-ft8-decode"   # première passe (ft8_lib, livré avec la station)
    second_pass: str = "auto"         # auto : jt9 de WSJT-X s'il est installé ; off : ft8_lib seul
    jt9_path: str = "jt9"             # nom seul = cherché dans le PATH
    jt9_depth: int = 0                # 0 = profondeur choisie par la station ; 1 à 3 = imposée
    second_pass_budget_s: float = 2.0  # durée visée de la seconde passe (1 à 10 s)
    frequencies: list[int] = field(default_factory=lambda: list(FT8_DEFAULT_FREQUENCIES))   # Hz
    clock_max_s: float = 1.0          # écart d'horloge au-delà duquel l'émission sera refusée (0,2 à 1,0) ; rouge
    # Émission (lot W2, cahier § 6) : false = réception seule. Un appui = UNE émission au créneau choisi, prise
    # d'émission NORMALE à chaque créneau, niveau de l'étalonnage numérique (refus sans étalonnage valable).
    tx_enabled: bool = False
    idle_disarm_s: float = 60.0       # désarmement sans activité de l'opérateur ni émission (10 à 600 s)
    tx_latency_ms: int = 0            # avance du début du son sur le créneau (latence de la sortie, 0 à 1000 ms)
    # Enchaînement d'UN QSO (lot W3a, cahier § 7) : jamais de CQ relancé ni de QSO suivant
    cq_max: int = 4                   # appels CQ sans réponse, puis désarmement (1 à 10)
    retries: int = 4                  # même message sans réponse attendue, puis arrêt (1 à 10)
    max_tx: int = 12                  # émissions d'une séquence au plus (1 à 20, plafond de la station)


FT8_SECOND_PASS = ("auto", "off")


@dataclass
class Diffusion:
    """Diffusion en direct du TRX vers des internautes (docs/diffusion-cahier-des-charges.md, docs/protocole-diffusion.md) :
    module « diffusion », sans AUCUN droit sur le poste. Aucun serveur imposé (rien par défaut). Secrets (mot de passe
    source, clé des métadonnées, identifiants des auditeurs) dans key_file (0600), JAMAIS ici."""
    enabled: bool = False             # false : le module attend sans rien envoyer
    server: str = ""                  # nom du serveur de diffusion (ex. diffusion.example.org)
    station: str = ""                 # nom de la station sur ce serveur (a-z 0-9 -), donné par son administrateur
    source_port: int = 8443           # port TLS des sources (Icecast lui-même, pas le port 443)
    api_port: int = 443               # HTTPS des métadonnées et de la page des auditeurs
    codec: str = "opus"               # opus (défaut, 32 kb/s) ou mp3 (64 kb/s : anciens iPhone, applications de radio)
    audio_port: int = 47822           # son de la passerelle vers le module : UDP en 127.0.0.1 SEULEMENT
    key_file: str = ""                # vide = state_dir/diffusion/diffusion.key
    tls: bool = True                  # false SEULEMENT vers 127.0.0.1 (faux serveur d'essai)
    # Décision de l'utilisateur (2026-11-17) : l'opérateur décide ce qui est diffusé. false : SILENCE pour les auditeurs
    # quand la réception sort des [[bands]] (ou fréquence inconnue), sans arrêter la diffusion ; true : tout est diffusé.
    # Même principe que [access] listeners_outside_bands des visiteurs, réglages indépendants.
    outside_bands: bool = False
    # Diffusion avec analyse du signal (docs/analyseur-signal-cahier-des-charges.md, lot AN3b) : seulement depuis le SDR
    # (module « sdr »), opérateurs ; false = refusée. Seuil « non significatif » et gabarits proposés (trxstation/sdr/gabarits).
    analysis: bool = False
    analysis_snr_min_db: int = 20     # sous ce rapport signal / bruit, mesure « non significative » (10 à 40 dB)
    analysis_masks: list[str] = field(default_factory=lambda: ["uit_sm1541_amateur", "iaru_r1_largeur", "audio_blu_station"])
    analysis_narrow: bool = True      # SDRplay : fenêtre resserrée pendant l'analyse (FI 300 kHz, 250 kHz) ; dynamique


@dataclass
class RemoteConsole:
    """openRemoteTRX Console sur le réseau (étape 233, décisions de l'utilisateur du 2026-11-17) : la console web servie en HTTPS
    sur le réseau local ou le VPN, connexion avec un compte OPÉRATEUR marqué `admin = true`, session fermée après
    `idle_min` minutes sans action. Programme à part de la passerelle, sous le compte Linux `account` (jamais root) :
    le mot de passe sudo reste demandé dans le terminal, une fois par session. Réglé par le menu 4.6.
    (0.176.0-0.177.0 : raccourci SSH ; ses clés ssh_user / ssh_port / web_port sont reprises ou ignorées.)"""
    enabled: bool = False             # false : service arrêté
    account: str = ""                 # compte Linux sous lequel tourne la console (Debian, Pi) ; vide sous Windows
    port: int = 8444                  # port HTTPS de la console (adresse d'écoute : [network] gateway_bind)
    idle_min: int = 30                # session fermée après ce temps sans action (minutes)


@dataclass
class Dashboard:
    """Tableau de bord des signes vitaux (étape 385, demande de l'utilisateur du 2026-11-24) : programme à part, en LECTURE
    SEULE (trxstation/dashboard/, service trx-dashboard), pour le mini écran 960×480 de la station (127.0.0.1, mode kiosque)
    et pour un téléphone par le VPN. Sans clé d'accès (décision du 2026-11-24 : rien de vital) ; hors boucle locale, HTTPS
    par le certificat de [network], comme la page de pilotage. Pastilles des terminaux = comptes opérateurs de [[clients]]
    (jamais une liste écrite à la main)."""
    enabled: bool = True              # false : service arrêté
    port: int = 8450
    # adresses écoutées ; VIDE (défaut, étape 386) = automatique comme la page de pilotage (dashboard/settings.py,
    # listen_addresses) ; rempli = pris tel quel ; jamais 0.0.0.0
    listen: list[str] = field(default_factory=list)
    rig_name: str = ""                # nom du poste affiché (la station ne connaît que le numéro Hamlib)
    # écran d'état USB (étape 427, petit écran série « Hongtai », identité USB 33C3) : "auto" = cherché et repris tout
    # seul ; "" = aucun ; sinon port (/dev/serial/by-id/…, COM5), ouvert seulement s'il porte cette identité
    screen: str = "auto"
    screen_rotate: int = 0            # 0 ou 180 : image retournée si l'écran est monté à l'envers


@dataclass
class SquelchCal:
    """Étalonnage du squelch de CE poste (étape 411, menu 2.10) : 10 valeurs du réglage SQL de Hamlib (0 à 1) relevées
    quand le poste affiche un squelch sur 1, 2… 9, 9+10. Sert au repère du squelch de la page et de l'application
    (trxstation/squelchcal.py). Ignoré si `model` n'est pas le numéro Hamlib de [rig] (poste changé)."""
    model: int = 0                    # numéro Hamlib du poste étalonné ; 0 = aucun étalonnage
    points: list[float] = field(default_factory=list)


@dataclass
class RigSettings:
    """Réglages de menu du poste pour le distant (docs/bascule-distant-cahier-des-charges.md, menu 2.11) : à la
    connexion d'un opérateur, la station lit les réglages connus de la fiche du poste ; « auto » (défaut, décision de
    l'utilisateur du 2026-12-01) = elle règle le poste pour le distant puis le remet comme avant à la fin, « ask » =
    elle demande à l'opérateur, « never » = elle lit et prévient seulement. Seuls les réglages dont l'écriture est
    prouvée par la qualification sont jamais écrits ; le refus de l'émission sur le micro du poste vaut dans tous les
    modes. Pour TOUTE la station (pas par compte)."""
    mode: str = "auto"


@dataclass
class Freedv:
    """FreeDV RADE V1 en RÉCEPTION (lot F1, cahier des charges FreeDV) : deux décodeurs en processus enfants de la
    passerelle (trxstation/freedv/). Le choix du mode FreeDV (voix décodée à la place du son du poste) se fait depuis
    la page ou l'application, jamais ici ; il n'est pas gardé au redémarrage."""
    enabled: bool = False             # fonction disponible sur cette station (décodeurs installés)
    ka9q_path: str = "freedv-ka9q"    # voix décodée et indicatif (freedv-integrations) ; nom seul = cherché dans le PATH
    radae_rx_path: str = "radae_rx"   # synchro, SNR et décalage (rade_c) ; nom seul = cherché dans le PATH
    locator: str = ""                 # locator Maidenhead de la station (4 ou 6 caractères) : distances et note de la
                                      # liste « Activité FreeDV » (module freedv_activity) ; vide = sans distance


# Cadences d'échantillonnage permises et largeur de filtre FI associée (kHz, API SDRplay), mesurées à l'essai S0.
SDR_RATES = {2_000_000: 1536, 6_000_000: 5000, 8_000_000: 8000}     # SDRplay : largeur -> filtre du tuner (kHz)
RTL_RATES = (1_024_000, 2_048_000, 2_400_000)                       # clés RTL-SDR (8 bits, 2,4 MHz au plus sans pertes)
SDR_DRIVERS = ("sdrplay", "rtlsdr")


def sdr_rates(driver: str) -> tuple[int, ...]:
    """Largeurs permises pour ce pilote."""
    return RTL_RATES if driver == "rtlsdr" else tuple(SDR_RATES)


@dataclass
class Sdr:
    """Module SDR (docs/sdr-cahier-des-charges.md) : récepteur SDR en parallèle du TRX, RÉCEPTION SEULE, lancé comme
    module (« sdr » dans [modules] run). Le SDR est désigné par son NUMÉRO DE SÉRIE, jamais par son port."""
    enabled: bool = False             # fonction offerte aux opérateurs (exige « sdr » dans [modules] run)
    driver: str = "sdrplay"           # sdrplay (API du fabricant, installée à la main) ou rtlsdr (clé RTL-SDR, librtlsdr)
    serial: str = ""                  # numéro de série du SDR de CETTE station (trx-sdr --list) ; obligatoire
    core_path: str = ""               # programme sdr-core ; vide = installé avec la station (venv/bin), sinon le PATH
    sample_rate_hz: int = 2_000_000   # 2, 6 ou 8 MHz : largeur du waterfall (2 MHz conseillé, voir le cahier § 16)
    center_hz: int = 7_100_000        # fréquence centrale au démarrage (la dernière choisie depuis la page est reprise)
    antenna: str = "A"                # entrée du RSP2 : A ou B
    lna_state: int = 2                # état du LNA (0 = gain maximal ; 0 à 8 sur le RSP2)
    gain_reduction_db: int = 50       # réduction de gain FI (20 à 59 dB), quand l'AGC de la FI est coupé
    agc: bool = True                  # AGC matériel de la FI : le SDR règle lui-même la réduction de gain FI
    audio_port: int = 47821           # son démodulé du module vers la passerelle : UDP en 127.0.0.1 SEULEMENT
    fft_size: int = 4096              # points de la FFT (512 à 16384, puissance de 2)
    bins: int = 1024                  # cases d'une ligne envoyée aux clients (128 à fft_size, puissance de 2)
    lines_per_s: int = 8              # lignes de waterfall par seconde (1 à 15)
    max_cpu_pct: int = 150            # plafond du module (sdr-core + module), % d'UN cœur : au-delà, il se bride
    max_mem_mb: int = 400             # plafond de mémoire du module (sdr-core + module), Mo
    capture_keep_mb: int = 500        # captures de l'analyse SAUVEGARDÉES : espace au plus, Mo (Raspberry Pi : 100 au plus)


@dataclass
class Tools:
    hamlib_dir: str = ""           # dossier d'installation de Hamlib (Windows) ; vide = PATH


@dataclass
class Network:
    rigctld_host: str = "127.0.0.1"   # rigctld ne doit JAMAIS écouter ailleurs qu'en local
    rigctld_port: int = 4532
    gateway_bind: str = "127.0.0.1"   # 127.0.0.1 = machine seule ; sinon IP du VPN ou 0.0.0.0 (voir docs/acces-distant.md)
    gateway_port: int = 8443
    web_client: bool = True           # sert la page web de contrôle sur le même port
    # état de la station AVANT authentification (écran de connexion de la page, modèle B lot F1) : version et poste
    # allumé / éteint, rien d'autre ; false = GET /public-status répond 404
    public_status: bool = True
    tls_cert: str = ""                # certificat TLS (PEM) : HTTPS natif, sans proxy devant
    tls_key: str = ""                 # clé privée correspondante
    allow_insecure_http: bool = False  # écoute HORS boucle locale sans TLS : à n'accepter que dans un VPN
    trusted_proxies: list[str] = field(default_factory=lambda: ["127.0.0.1", "::1"])  # IP/CIDR crus pour X-Forwarded-For
    ice_servers: list[str] = field(default_factory=lambda: ["stun:stun.l.google.com:19302"])  # [] = réseau local/VPN seul


@dataclass
class Safety:
    tot_s: int = 90                   # durée d'émission max (modifiable depuis le smartphone)
    tot_ceiling_s: int = 120          # plafond du TOT (Pi uniquement)
    enforce_bands: bool = True        # la station refuse d'émettre hors [[bands]] ; false si le poste le fait déjà (ex. « TX limit » des Icom)
    warn_before_s: int = 10           # bip d'avertissement avant coupure
    heartbeat_interval_ms: int = 500  # cadence attendue des battements client en TX
    heartbeat_timeout_ms: int = 2000  # sans battement : retour RX
    rig_temp_warn_c: int = 40         # température du poste (TEMP_METER) : avertissement (page, ntfy)
    rig_temp_cut_c: int = 50          # au-delà : émission à distance coupée et refusée jusqu'au retour sous warn
    # Rediffusion d'un enregistrement de l'audio reçu (application) : ACCORDÉE UNE FOIS par l'assistant, à la demande
    # expresse de l'opérateur (responsabilité réglementaire : rediffuser une station à des tiers est en général interdit)
    allow_replay: bool = False
    swr_alert: float = 2.0            # TOS au-dessus pendant plus d'1 s d'émission : alerte à l'opérateur (jamais de coupure) ; 0 = arrêt
    # TOT du poste (minuterie d'émission interne) LU à la connexion d'un opérateur, jamais écrit ; sur OFF : avis une fois
    # par jour et par compte (docs/tot-poste-cahier-des-charges.md). Seulement pour un modèle dont la fiche connaît le TOT (rigsettings).
    rig_tot_warn: bool = True


TEMP_MIN_C, TEMP_MAX_C = 20, 90      # bornes des seuils de température du poste
LOCAL_TX_CEILING_S = 600             # plafond de [supervisor] local_tx_max_s (décision de l'utilisateur, 2026-11-16)


@dataclass
class Supervisor:
    tot_abs_s: int = 135              # TOT absolu, strictement > plafond de la passerelle
    poll_interval_s: float = 1.0      # cadence au repos (0,25 s pendant une émission)
    max_reboots_per_hour: int = 3     # au-delà : mode sûr (RX, passerelle arrêtée)
    notify_url: str = ""              # ex. https://ntfy.sh/mon-sujet (optionnel)
    notify_lang: str = "fr"           # langue des alertes ntfy : fr, en, de ou es (celles du catalogue d'erreurs)
    status_path: str = field(default_factory=lambda: str(default_status_path()))  # écrit par la passerelle
    state_dir: str = field(default_factory=lambda: str(default_state_dir()))      # mode sûr, reboots
    service_mode: str = "auto"        # auto | systemd | managed (le superviseur lance les processus)
    instance_lock_port: int = 47321   # port local réservé : une seule instance du superviseur
    stale_after_s: float = 2.0        # passerelle muette si son fichier d'état ne change plus
    startup_grace_s: float = 30.0     # délai de grâce au démarrage (passerelle/rigctld pas encore prêts)
    mismatch_grace_s: float = 1.5     # tolérance avant de juger l'émission « inexpliquée »
    rigctld_fail_s: float = 5.0       # rigctld injoignable depuis ce délai : on le redémarre
    recovery_wait_s: float = 20.0     # attente entre deux niveaux de l'échelle de reprise
    healthy_reset_s: float = 120.0    # durée sans problème avant de repartir du niveau 0
    temp_alert_c: float = 70.0        # alerte seule (70 °C : décision de l'utilisateur, 2026-11-11)
    mem_alert_pct: int = 90           # mémoire utilisée au-delà (60 s de suite) : alerte seule, une par heure ; 0 = aucune
    disk_alert_pct: int = 70          # disque (dossier d'état et /) au-delà : alerte seule, une par heure ; 0 = aucune
    alive_every_h: float = 1.0        # battement « Station en service » par notify_url (priorité minimale) ; 0 = aucun
    allow_local_tx: bool = True       # True (« station partagée ») : l'émission locale (micro du poste) n'est pas coupée,
                                      # sauf par tot_abs_s ; False : coupée à chaque passage (jamais d'escalade si « T 0 » marche)
    local_tx_max_s: int = 300         # station partagée, opérateur PRÉSENT (action sur le poste, gateway/safety/local.py) :
                                      # émission locale tolérée jusque-là au lieu de tot_abs_s (étape 206) ; plafond 600 s ;
                                      # jamais moins que tot_abs_s (le plus grand des deux s'applique)
    gateway_unit: str = "trx-gateway.service"
    rigctld_unit: str = "rigctld.service"


@dataclass
class Modules:
    run: list[str] = field(default_factory=list)   # modules à faire tourner (ex. ["demo"]) ; vide = aucun, pas de bus
    bus_port: int = 47810             # API interne des modules : écoute UNIQUEMENT en 127.0.0.1
    run_as: str = "trx"               # Linux, superviseur root : compte d'exécution des modules (jamais root)
    extra_dir: str = ""               # dossier de modules supplémentaires (<nom>/manifest.toml) ; vide = modules fournis

    @property
    def enabled(self) -> bool:
        return bool(self.run)


@dataclass
class Spectrum:
    enabled: bool = False             # spectre HF du poste ; false = comme avant (un seul port, pas de waterfall HF)
    source: str = "rigctld"           # "rigctld" : Hamlib 4.6+ async + diffusion UDP locale (rejeté sous Windows avec un
                                      # IC-7300MK2) ; "civ_port" : second port série du poste réglé en CI-V (Icom)
    data_port: int = 4572             # source rigctld : port UDP de la diffusion, sur 127.0.0.1 SEULEMENT
    max_fps: int = 10                 # cadence maximale envoyée aux clients (images par seconde)
    port: str = ""                    # source civ_port : second port du poste (ex. COM7) ; JAMAIS le port CAT ou PTT
    civ_address: str = ""             # source civ_port : adresse CI-V du poste en hexadécimal (ex. B6), revérifiée à chaque ouverture
    baud: int = 115200                # source civ_port : débit du second port


SPECTRUM_SOURCES = ("rigctld", "civ_port")
CIV_BAUDS = (9600, 19200, 38400, 57600, 115200)


def is_icom_model(model: int) -> bool:
    """Modèles Hamlib du pilote Icom (numéros 3001 à 3999)."""
    return 3000 < model < 4000


def parse_civ_address(text: str) -> int | None:
    """« B6 », « b6 » ou « 0xB6 » -> 0xB6 ; None si invalide (01 à DF)."""
    t = text.strip().lower().removeprefix("0x")
    if not re.fullmatch(r"[0-9a-f]{1,2}", t):
        return None
    value = int(t, 16)
    return value if 0x01 <= value <= 0xDF else None


# Options -C de rigctld réservées à [spectrum] : jamais dans extra_conf (le serveur de commandes UDP de Hamlib
# n'a AUCUNE authentification et pourrait mettre le poste en émission ; la diffusion doit rester locale).
RESERVED_RIGCTLD_CONF = ("async", "multicast_data_addr", "multicast_data_port", "multicast_cmd_addr", "multicast_cmd_port")
# Cache de rigctld COUPÉ (étape 176) : avec un cache (Hamlib 4.0+, 500 ms en 4.x, 1000 en 5.0), rigctld renvoie après
# « T 0 » la valeur COMMANDÉE à la relecture du PTT sans interroger le poste : un poste resté en émission paraîtrait
# coupé. Ajouté par la station à chaque lancement ; interdit dans extra_conf.
NO_CACHE_CONF = "cache_timeout=0"
SAFETY_RIGCTLD_CONF = ("cache_timeout",)
SPECTRUM_MIN_SPEED = 115200


def spectrum_rigctld_conf(cfg: "Config") -> list[str]:
    """Options de rigctld pour le spectre (vide si désactivé) : diffusion vers 127.0.0.1, commandes UDP coupées."""
    if not cfg.spectrum.enabled or cfg.spectrum.source != "rigctld":
        return []
    return ["-C", f"async=1,multicast_data_addr=127.0.0.1,multicast_data_port={cfg.spectrum.data_port},"
                  "multicast_cmd_addr=0.0.0.0"]


def _conf_keys(entries: list[str]) -> list[str]:
    """Noms des options d'une liste « -C » (chaque entrée peut en grouper plusieurs : a=1,b=2)."""
    return [item.split("=", 1)[0].strip().lower() for entry in entries for item in str(entry).split(",") if item.strip()]


@dataclass
class Update:
    enabled: bool = True              # cherche une nouvelle version au démarrage puis toutes les 24 h (rien n'est installé sans confirmation)
    allow_prerelease: bool = False    # true : propose aussi les pré-versions publiées sur GitHub


@dataclass
class Stats:
    # Statistiques d'usage (docs/statistiques-cahier-des-charges.md, ST2) : une trame par jour vers ce service
    # (pays, poste, version, temps d'émission par client et par bande ; jamais d'indicatif ni d'adresse). Toujours
    # active (décision de l'utilisateur, Q1) : seule l'adresse se règle (essais, autre serveur).
    url: str = "https://server-23.rf-diy.com/stats/v1"


_STATS_URL_RE = re.compile(r"(https://[a-z0-9.-]{1,100}|http://(127\.0\.0\.1|localhost))(:\d{1,5})?(/[A-Za-z0-9._~-]+)*")


SELCALL_FILTER_MODES = ("mute", "attenuate", "chime")


@dataclass
class Selcall:
    """SELCALL : squelch numérique par appel de groupe (docs/selcall-cahier-des-charges.md). Réglages de la station ;
    l'état (veille, ouvert), le code armé et l'historique sont dans un fichier d'état à part (state_dir/selcall.json)."""
    enabled: bool = False             # fonction disponible sur cette station
    send_on_tx_end: bool = False      # trame émise en fin d'émission, à la place du roger bip (lot 3)
    manual_repeat: int = 3            # appel manuel : nombre d'émissions de la trame (1 à 5)
    manual_gap_ms: int = 500          # appel manuel : silence entre deux trames
    filter_mode: str = "attenuate"    # tonalités SELCALL dans l'audio reçu : mute | attenuate | chime
    attenuation_db: int = 20          # mode attenuate
    audio_delay_ms: int = 500         # retard de l'audio reçu (250 à 1 000 ms) : les tons sont filtrés avant d'être entendus
    tx_level_dbfs: float = -6.0       # niveau de la trame émise (sous le seuil d'ALC)
    notify_on_call: bool = True       # alerte ntfy (passerelle) quand un appel ouvre le squelch, sans le code
    history_size: int = 10            # derniers codes gardés


CLUSTER_SOURCE_TYPES = ("telnet", "rbn", "web")     # telnet = cluster radioamateur ; web = page clusterdx.org (CB)
_CLUSTER_NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")


@dataclass
class ClusterSource:
    name: str
    type: str = "telnet"              # telnet (cluster DX), rbn (Reverse Beacon Network), web (clusterdx.org, cibistes)
    host: str = ""                    # telnet, rbn
    port: int = 0
    url: str = ""                     # web : https seulement
    call: str = ""                    # vide = [cluster] call
    secret: str = ""                  # NOM d'un mot de passe dans secrets.toml (jamais le mot de passe) ; vide = aucun
    priority: int = 1                 # clusters telnet : 1 = principal, puis secours
    enabled: bool = True


@dataclass
class Cluster:
    enabled: bool = False             # module Cluster DX (spots des clusters, du RBN, des cibistes)
    call: str = ""                    # VOTRE indicatif radioamateur, seul envoyé aux clusters et au RBN ; vide = activation refusée
    cb_call: str = ""                 # votre indicatif de cibiste (sources CB) ; aujourd'hui envoyé nulle part (page publique)
    modes: list[str] = field(default_factory=list)       # modes suivis (CW SSB AM FM FREEDV) ; vide = tous ; jamais le numérique
    bands: list[str] = field(default_factory=list)       # vide = toutes
    continents: list[str] = field(default_factory=list)  # continent du SPOTTEUR ; vide = tous
    blacklist: list[str] = field(default_factory=list)   # indicatifs ignorés ; « XX* » = préfixe
    ttl_min: float = 15.0             # durée de vie des spots de cluster et des cibistes
    rbn_ttl_min: float = 10.0         # durée de vie des spots du RBN
    cty_update: bool = True           # mise à jour hebdomadaire de cty.dat (pays des indicatifs)
    source: list[ClusterSource] = field(default_factory=list)


def validate_cluster(c: Cluster, modules: "Modules") -> list[str]:
    """Erreurs bloquantes de [cluster] (contrôlées même désactivé, sauf l'indicatif et les sources actives)."""
    from .cluster.bandplan import BAND_NAMES, MODES
    from .cluster.cty import CONTINENTS
    from .cluster.text import own_call_problem
    p: list[str] = []
    for name in ("enabled", "cty_update"):
        if not isinstance(getattr(c, name), bool):
            p.append(_t("bool", where="[cluster]", name=name))
    for key, values, allowed in (("modes", c.modes, MODES), ("bands", c.bands, BAND_NAMES),
                                 ("continents", c.continents, CONTINENTS)):
        if not isinstance(values, list) or any(v not in allowed for v in values):
            p.append(_t("cluster.values", key=key, allowed=' '.join(allowed)))
    if not isinstance(c.blacklist, list) or any(not isinstance(b, str) or not re.fullmatch(r"[A-Z0-9/]{1,15}\*?", b)
                                                for b in c.blacklist):
        p.append(_t("cluster.blacklist"))
    if c.cb_call and own_call_problem(c.cb_call):
        p.append(f"[cluster] cb_call : {own_call_problem(c.cb_call)}")
    for key in ("ttl_min", "rbn_ttl_min"):
        v = getattr(c, key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 1 <= v <= 120:
            p.append(_t("cluster.ttl", key=key))
    names: set[str] = set()
    for s in c.source:
        label = f"[[cluster.source]] « {s.name} »"
        if not isinstance(s.name, str) or not _CLUSTER_NAME_RE.fullmatch(s.name):
            p.append(_t("cluster.source_name", name=repr(s.name)))
        elif s.name in names:
            p.append(_t("cluster.source_duplicate", label=label))
        names.add(s.name)
        if s.type not in CLUSTER_SOURCE_TYPES:
            p.append(_t("cluster.source_type", label=label, types=' ou '.join(CLUSTER_SOURCE_TYPES)))
        elif s.type == "web":
            if not isinstance(s.url, str) or not re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d+)?(/[^\s\"']*)?", s.url):
                p.append(_t("cluster.source_url", label=label))
        else:
            if not isinstance(s.host, str) or not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", s.host or ""):
                p.append(_t("cluster.source_host", label=label))
            if isinstance(s.port, bool) or not isinstance(s.port, int) or not 1 <= s.port <= 65535:
                p.append(_t("cluster.source_port", label=label))
        if s.call and own_call_problem(s.call):
            p.append(f"{label} : call : {own_call_problem(s.call)}")
        if s.secret and (not isinstance(s.secret, str) or not _CLUSTER_NAME_RE.fullmatch(s.secret)):
            p.append(_t("cluster.source_secret", label=label))
        if not isinstance(s.enabled, bool):
            p.append(_t("bool_at", where=label, name="enabled"))
        if isinstance(s.priority, bool) or not isinstance(s.priority, int) or not 1 <= s.priority <= 99:
            p.append(_t("cluster.source_priority", label=label))
    if c.enabled is True:
        active = [s for s in c.source if s.enabled is True]
        if not active:
            p.append(_t("cluster.no_source"))
        if any(s.type != "web" and not s.call for s in active) and own_call_problem(c.call):
            p.append(_t("cluster.call_required", problem=own_call_problem(c.call)))
        if "cluster" not in modules.run:
            p.append(_t("module_not_run", where="[cluster]", module="cluster"))
    return p


@dataclass
class Band:
    name: str
    low_mhz: float
    high_mhz: float


# Points de départ pour la région 1 de l'IARU. À VÉRIFIER ET ADAPTER à ta licence et à ton pays.
DEFAULT_BANDS_R1 = (
    Band("160m", 1.810, 2.000), Band("80m", 3.500, 3.800), Band("60m", 5.3515, 5.3665),
    Band("40m", 7.000, 7.200), Band("30m", 10.100, 10.150), Band("20m", 14.000, 14.350),
    Band("17m", 18.068, 18.168), Band("15m", 21.000, 21.450), Band("12m", 24.890, 24.990),
    Band("10m", 28.000, 29.700), Band("2m", 144.000, 146.000), Band("70cm", 430.000, 440.000),
)


@dataclass
class Config:
    schema_version: int = SCHEMA_VERSION
    config_revision: int = 1
    rig: Rig = field(default_factory=Rig)
    audio: Audio = field(default_factory=Audio)
    tools: Tools = field(default_factory=Tools)
    network: Network = field(default_factory=Network)
    safety: Safety = field(default_factory=Safety)
    supervisor: Supervisor = field(default_factory=Supervisor)
    modules: Modules = field(default_factory=Modules)
    update: Update = field(default_factory=Update)
    stats: Stats = field(default_factory=Stats)
    spectrum: Spectrum = field(default_factory=Spectrum)
    cluster: Cluster = field(default_factory=Cluster)
    selcall: Selcall = field(default_factory=Selcall)
    access: Access = field(default_factory=Access)
    swr: Swr = field(default_factory=Swr)
    cw: Cw = field(default_factory=Cw)
    power: Power = field(default_factory=Power)
    breizh: Breizh = field(default_factory=Breizh)
    netprobe: Netprobe = field(default_factory=Netprobe)
    presence: Presence = field(default_factory=Presence)
    remote_access: RemoteAccess = field(default_factory=RemoteAccess)
    monitor_link: MonitorLink = field(default_factory=MonitorLink)
    diffusion: Diffusion = field(default_factory=Diffusion)
    journal: Journal = field(default_factory=Journal)
    cattrace: Cattrace = field(default_factory=Cattrace)
    sqlvox: Sqlvox = field(default_factory=Sqlvox)
    scan: Scan = field(default_factory=Scan)
    sstv: Sstv = field(default_factory=Sstv)
    digital: Digital = field(default_factory=Digital)
    ft8: Ft8 = field(default_factory=Ft8)
    remote_console: RemoteConsole = field(default_factory=RemoteConsole)
    dashboard: Dashboard = field(default_factory=Dashboard)
    squelch_cal: SquelchCal = field(default_factory=SquelchCal)
    rig_settings: RigSettings = field(default_factory=RigSettings)
    freedv: Freedv = field(default_factory=Freedv)
    sdr: Sdr = field(default_factory=Sdr)
    bands: list[Band] = field(default_factory=list)
    clients: list[ClientAuth] = field(default_factory=list)

    def tx_allowed(self, freq_hz: float) -> bool:
        """Vrai si la fréquence est dans une bande autorisée. Liste vide = jamais."""
        mhz = freq_hz / 1e6
        return any(b.low_mhz <= mhz <= b.high_mhz for b in self.bands)


def validate(cfg: Config) -> list[str]:
    """Retourne la liste des erreurs bloquantes (vide si la config est valide)."""
    p: list[str] = []
    if cfg.schema_version != SCHEMA_VERSION:
        p.append(_t("schema_version", version=cfg.schema_version, expected=SCHEMA_VERSION))

    r = cfg.rig
    if not isinstance(r.model, int) or r.model <= 0:
        p.append(_t("rig.model"))
    elif r.model != DUMMY_MODEL and not r.port:
        p.append(_t("rig.port"))
    if not 0 <= r.max_power_w <= 2000:
        p.append(_t("rig.max_power_w"))
    if not isinstance(r.tuner, bool):
        p.append(_t("rig.tuner"))
    for mode in r.tx_modes:
        if not re.fullmatch(r"[A-Za-z0-9\-]{1,16}", mode):
            p.append(_t("rig.tx_modes", mode=mode))
    if r.ptt_type not in PTT_TYPES:
        p.append(_t("rig.ptt_type", ptt_type=r.ptt_type, choices=', '.join(PTT_TYPES)))
    if r.speed is not None and r.speed <= 0:
        p.append(_t("positive", where="[rig]", name="speed"))

    if cfg.audio.sample_rate != 48000:
        p.append(_t("audio.sample_rate"))
    for name in ("rx_gain_db", "tx_gain_db"):
        if not -40 <= getattr(cfg.audio, name) <= 20:
            p.append(_t("audio.gain", name=name))
    if not isinstance(cfg.audio.rx_limiter, bool):
        p.append(_t("audio.rx_limiter"))
    seen: set[str] = set()
    for client in cfg.clients:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", client.id):
            p.append(_t("clients.id_invalid", id=repr(client.id)))
        elif client.id.casefold() in seen:           # identifiant accepté sans tenir compte des majuscules (0.247.0)
            p.append(_t("clients.id_duplicate", id=client.id))
        seen.add(client.id.casefold())
        if bool(client.password_hash) == bool(client.token):
            p.append(_t("clients.one_secret", id=client.id))
        elif client.password_hash and not is_valid_hash(client.password_hash):
            p.append(_t("clients.bad_hash", id=client.id))
        elif client.token and len(client.token) < 16:
            p.append(_t("clients.short_token", id=client.id))
        p += _client_problems(client, cfg.clients)
    p += _access_problems(cfg.access)
    p += _swr_problems(cfg.swr)
    p += _cw_problems(cfg.cw, cfg.rig, _safe_mode(cw_data_mode, cfg))
    p += _power_problems(cfg.power, cfg.rig)
    p += _netprobe_problems(cfg.netprobe)
    p += _breizh_problems(cfg.breizh, cfg)
    p += _presence_problems(cfg.presence)
    p += _remote_access_problems(cfg.remote_access)
    p += _monitor_link_problems(cfg.monitor_link, cfg.modules)
    p += _diffusion_problems(cfg.diffusion, cfg.modules, cfg.sdr)
    p += _journal_problems(cfg.journal, cfg.modules)
    p += _cattrace_problems(cfg.cattrace)
    p += _sqlvox_problems(cfg.sqlvox)
    p += _scan_problems(cfg.scan)
    p += _sstv_problems(cfg.sstv)
    p += _digital_problems(cfg.digital, cfg.rig, used=cfg.ft8.enabled is True,
                           resolved=_safe_mode(digital_mode, cfg))
    p += _ft8_problems(cfg.ft8)
    p += _remote_console_problems(cfg)
    p += _dashboard_problems(cfg)
    p += _squelch_cal_problems(cfg)
    if cfg.rig_settings.mode not in ("never", "ask", "auto"):
        p.append(_t("rig_settings.mode"))
    p += _freedv_problems(cfg.freedv)
    p += _sdr_problems(cfg.sdr, cfg.modules)
    if bool(cfg.network.tls_cert) != bool(cfg.network.tls_key):
        p.append(_t("network.tls_pair"))
    for proxy in cfg.network.trusted_proxies:
        try:
            ipaddress.ip_network(proxy, strict=False)
        except ValueError:
            p.append(_t("network.trusted_proxies", proxy=proxy))
    for server in cfg.network.ice_servers:
        if not re.fullmatch(r"(stun|turn)s?:[^\s]+", server):
            p.append(_t("network.ice_servers", server=server))

    n = cfg.network
    if n.rigctld_host not in ("127.0.0.1", "localhost", "::1"):
        p.append(_t("network.rigctld_host"))
    for name, port in (("rigctld_port", n.rigctld_port), ("gateway_port", n.gateway_port)):
        if not 1 <= port <= 65535:
            p.append(_t("out_of_range", where="[network]", name=name))

    s = cfg.safety
    if not 0 < s.tot_s <= s.tot_ceiling_s:
        p.append(_t("safety.tot", tot=s.tot_s, ceiling=s.tot_ceiling_s))
    if not 0 < s.warn_before_s < s.tot_s:
        p.append(_t("safety.warn_before", warn=s.warn_before_s, tot=s.tot_s))
    if s.heartbeat_interval_ms <= 0 or s.heartbeat_timeout_ms < 2 * s.heartbeat_interval_ms:
        p.append(_t("safety.heartbeat"))
    if not isinstance(s.allow_replay, bool):
        p.append(_t("bool", where="[safety]", name="allow_replay"))
    if not isinstance(s.rig_tot_warn, bool):
        p.append(_t("bool", where="[safety]", name="rig_tot_warn"))
    if isinstance(s.swr_alert, bool) or not isinstance(s.swr_alert, (int, float)) \
            or not (s.swr_alert == 0 or 1.2 <= s.swr_alert <= 10):
        p.append(_t("safety.swr_alert", value=s.swr_alert))
    if not TEMP_MIN_C <= s.rig_temp_warn_c < s.rig_temp_cut_c <= TEMP_MAX_C:
        p.append(_t("safety.rig_temp", warn=s.rig_temp_warn_c, cut=s.rig_temp_cut_c, low=TEMP_MIN_C, high=TEMP_MAX_C))

    v = cfg.supervisor
    if v.tot_abs_s <= s.tot_ceiling_s:
        p.append(_t("supervisor.tot_abs"))
    if isinstance(v.local_tx_max_s, bool) or not isinstance(v.local_tx_max_s, int)             or not 0 < v.local_tx_max_s <= LOCAL_TX_CEILING_S:
        # pas de borne basse liée à tot_abs_s : une station.toml existante resterait refusée ; le superviseur prend le
        # plus grand des deux (jamais moins que le TOT absolu)
        p.append(_t("supervisor.local_tx_max", ceiling=LOCAL_TX_CEILING_S))
    if v.max_reboots_per_hour < 0:
        p.append(_t("not_negative", where="[supervisor]", name="max_reboots_per_hour"))
    if v.stale_after_s < 0.5:
        p.append(_t("supervisor.stale_after"))
    for name in ("poll_interval_s", "recovery_wait_s", "healthy_reset_s", "rigctld_fail_s", "temp_alert_c"):
        if getattr(v, name) <= 0:
            p.append(_t("positive", where="[supervisor]", name=name))
    for name in ("startup_grace_s", "mismatch_grace_s"):
        if getattr(v, name) < 0:
            p.append(_t("not_negative", where="[supervisor]", name=name))
    for name in ("mem_alert_pct", "disk_alert_pct"):
        value = getattr(v, name)
        if isinstance(value, bool) or not isinstance(value, int) or not (value == 0 or 50 <= value <= 99):
            p.append(_t("supervisor.alert_pct", name=name))
    if v.alive_every_h != 0 and not 0.25 <= v.alive_every_h <= 168:
        p.append(_t("supervisor.alive_every_h"))
    if v.service_mode not in ("auto", "systemd", "managed"):
        p.append(_t("supervisor.service_mode"))
    if not 1 <= v.instance_lock_port <= 65535:
        p.append(_t("out_of_range", where="[supervisor]", name="instance_lock_port"))
    if not v.status_path or not v.state_dir:
        p.append(_t("supervisor.paths"))
    if v.notify_url and not v.notify_url.startswith(("https://", "http://")):
        p.append(_t("supervisor.notify_url"))
    if v.notify_lang not in ("fr", "en", "de", "es", "pt"):
        p.append(_t("supervisor.notify_lang"))

    m = cfg.modules
    for name in m.run:
        if not re.fullmatch(r"[a-z][a-z0-9_-]{1,31}", name):
            p.append(_t("modules.run_name", name=name))
    if len(set(m.run)) != len(m.run):
        p.append(_t("modules.run_twice"))
    if not 1024 <= m.bus_port <= 65535:
        p.append(_t("modules.bus_port_range"))
    elif m.bus_port in (n.gateway_port, n.rigctld_port, v.instance_lock_port):
        p.append(_t("modules.bus_port_clash"))
    if m.run_as and not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", m.run_as):
        p.append(_t("modules.run_as", account=m.run_as))
    elif m.run_as == "root":
        p.append(_t("modules.run_as_root"))

    for name in ("enabled", "allow_prerelease"):
        if not isinstance(getattr(cfg.update, name), bool):
            p.append(_t("bool", where="[update]", name=name))
    if not isinstance(cfg.stats.url, str) or not _STATS_URL_RE.fullmatch(cfg.stats.url):
        p.append(_t("stats.url"))

    sc = cfg.selcall
    for name in ("enabled", "send_on_tx_end", "notify_on_call"):
        if not isinstance(getattr(sc, name), bool):
            p.append(_t("bool", where="[selcall]", name=name))
    ranges = {"manual_repeat": (1, 5), "manual_gap_ms": (200, 3000), "attenuation_db": (6, 60),
              "audio_delay_ms": (250, 1000), "history_size": (1, 50)}
    for name, (lo, hi) in ranges.items():
        v = getattr(sc, name)
        if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
            p.append(_t("int_range_expected", where="[selcall]", name=name, low=lo, high=hi))
    if sc.filter_mode not in SELCALL_FILTER_MODES:
        p.append(_t("selcall.filter_mode", modes=' | '.join(SELCALL_FILTER_MODES)))
    if not isinstance(sc.tx_level_dbfs, (int, float)) or isinstance(sc.tx_level_dbfs, bool) or not -30 <= sc.tx_level_dbfs <= -1:
        p.append(_t("selcall.tx_level"))

    sp = cfg.spectrum
    reserved = sorted(set(_conf_keys(r.extra_conf)) & set(RESERVED_RIGCTLD_CONF))
    if reserved:
        p.append(_t("rig.extra_conf_reserved", keys=', '.join(reserved)))
    if set(_conf_keys(r.extra_conf)) & set(SAFETY_RIGCTLD_CONF):
        p.append(_t("rig.extra_conf_cache"))
    if not isinstance(sp.enabled, bool):
        p.append(_t("bool", where="[spectrum]", name="enabled"))
    if isinstance(sp.data_port, bool) or not isinstance(sp.data_port, int) or not 1024 <= sp.data_port <= 65535:
        p.append(_t("spectrum.data_port"))
    if isinstance(sp.max_fps, bool) or not isinstance(sp.max_fps, int) or not 1 <= sp.max_fps <= 20:
        p.append(_t("spectrum.max_fps"))
    if sp.source not in SPECTRUM_SOURCES:
        p.append(_t("spectrum.source", sources=' ou '.join(SPECTRUM_SOURCES)))
    if sp.enabled is True and sp.source == "civ_port":
        same = {x.strip().lower() for x in (r.port, r.ptt_port) if x and x.strip()}
        if not isinstance(sp.port, str) or not sp.port.strip():
            p.append(_t("spectrum.port_missing"))
        elif sp.port.strip().lower() in same:
            p.append(_t("spectrum.port_is_cat", port=sp.port))
        if not isinstance(sp.civ_address, str) or parse_civ_address(sp.civ_address) is None:
            p.append(_t("spectrum.civ_address"))
        if sp.baud not in CIV_BAUDS:
            p.append(_t("spectrum.baud", bauds=', '.join(map(str, CIV_BAUDS))))
        if not is_icom_model(r.model):
            p.append(_t("spectrum.icom_only"))
    if sp.enabled is True and sp.source == "rigctld" and r.speed and r.speed < SPECTRUM_MIN_SPEED:
        p.append(_t("spectrum.speed", min_speed=SPECTRUM_MIN_SPEED, speed=r.speed))

    for b in cfg.bands:
        if not 0 < b.low_mhz < b.high_mhz:
            p.append(_t("bands.limits", name=b.name))
    p += validate_cluster(cfg.cluster, cfg.modules)
    return p


def _client_problems(client: ClientAuth, clients: list[ClientAuth]) -> list[str]:
    """Rôle, pseudo, activation et expiration d'un compte. Un rôle inconnu est BLOQUANT : une faute de frappe ne doit
    jamais donner un compte opérateur."""
    p, where = [], f"[[clients]] {client.id}"
    if client.role not in ROLES:
        p.append(_t("clients.role", where=where, role=client.role))
    if not isinstance(client.pseudo, str) or len(client.pseudo) > PSEUDO_MAX or client.pseudo != client.pseudo.strip() \
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in client.pseudo):
        p.append(_t("clients.pseudo_invalid", where=where, max=PSEUDO_MAX))
    elif client.pseudo and any(client.pseudo.casefold() == other.id.casefold() for other in clients):
        p.append(_t("clients.pseudo_is_id", where=where, pseudo=client.pseudo))
    if not isinstance(client.enabled, bool):
        p.append(_t("bool_at", where=where, name="enabled"))
    if not isinstance(client.admin, bool):
        p.append(_t("bool_at", where=where, name="admin"))
    elif client.admin and client.role != "operator":
        p.append(_t("clients.listener_admin", where=where))
    if not isinstance(client.expires, str) or (client.expires and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", client.expires)):
        p.append(_t("clients.expires_format", where=where))
    elif client.expires:
        try:
            date.fromisoformat(client.expires)
        except ValueError:
            p.append(_t("clients.expires_invalid", where=where, expires=client.expires))
    return p


def _access_problems(a: Access) -> list[str]:
    p = []
    for name, low, high in (("max_listeners", 0, 20), ("max_operators", 1, 8), ("operator_grace_s", 0, 600),
                            ("listener_spectrum_fps", 1, 20), ("listeners_sdr_balance", -100, 100), ("overload_temp_c", 50, 105), ("overload_cpu_pct", 50, 100),
                            ("overload_lag_ms", 20, 2000), ("overload_mem_pct", 1, 50)):
        value = getattr(a, name)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            p.append(_t("int_between", where="[access]", name=name, low=low, high=high))
    for name in ("listeners_need_operator", "listeners_outside_bands", "listeners_sdr", "listeners_sdr_priority"):
        if not isinstance(getattr(a, name), bool):
            p.append(_t("bool", where="[access]", name=name))
    return p


USB_IDENTITY_RE = re.compile(r"^[0-9A-F]{4}:[0-9A-F]{4}( SN=[A-Za-z0-9_.&-]{1,64})?( IF=[0-9A-F]{2})?$")


def _power_problems(pw: Power, rig: Rig) -> list[str]:
    p = []
    for name in ("enabled", "idle_off", "notify"):
        if not isinstance(getattr(pw, name), bool):
            p.append(_t("bool", where="[power]", name=name))
    for name, low, high in (("on_timeout_s", 5, 120), ("idle_off_hours", 1, 168)):
        value = getattr(pw, name)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            p.append(_t("int_between", where="[power]", name=name, low=low, high=high))
    for name in ("port_usb", "ptt_port_usb"):
        value = getattr(rig, name)
        if not isinstance(value, str) or (value and not USB_IDENTITY_RE.fullmatch(value)):
            p.append(_t("rig.port_usb", name=name, value=str(value)[:80]))
    return p


def _swr_problems(s: Swr) -> list[str]:
    p = []
    if not isinstance(s.enabled, bool):
        p.append(_t("bool", where="[swr]", name="enabled"))
    for name, low, high in (("max_power_pct", 5, 50), ("max_points", 2, 200)):
        value = getattr(s, name)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            p.append(_t("int_between", where="[swr]", name=name, low=low, high=high))
    value = s.point_tx_max_s
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.5 <= value <= 3.0:
        p.append(_t("number_between", where="[swr]", name="point_tx_max_s", low="0.5", high="3"))
    return p


def _cw_problems(c: Cw, rig: Rig, resolved: str = "") -> list[str]:
    """[cw] (étape 413). Toute incohérence est bloquante ; data_mode n'est confronté à tx_modes que fonction en
    service (le défaut PKTUSB n'a pas à exister sur un poste où la CW est désactivée)."""
    p = []
    if not isinstance(c.enabled, bool):
        p.append(_t("bool", where="[cw]", name="enabled"))
    if not isinstance(c.adaptive, bool):
        p.append(_t("bool", where="[cw]", name="adaptive"))
    if not isinstance(c.modes, list) or not c.modes or any(m not in ("A",) for m in c.modes):
        p.append(_t("cw.choice", name="modes", choices='["A"]'))
    if c.ptt_variant not in ("hold", "hang"):
        p.append(_t("cw.choice", name="ptt_variant", choices="hold, hang"))
    if not isinstance(c.data_mode, str) or (c.data_mode.strip() and not re.fullmatch(r"[A-Za-z0-9]{1,12}",
                                                                                     c.data_mode.strip())):
        p.append(_t("cw.data_mode", mode=str(c.data_mode)[:16], allowed=", ".join(rig.tx_modes) or "-"))
    elif c.enabled is True and rig.tx_modes and (resolved or c.data_mode.strip().upper()) not in rig.tx_modes:
        p.append(_t("cw.data_mode", mode=resolved or c.data_mode, allowed=", ".join(rig.tx_modes)))
    for name, low, high in (("tone_hz", 300, 1200), ("edge_ms", 3, 8), ("delay_ms", 150, 500),
                            ("delay_min_ms", 150, 500), ("delay_max_ms", 150, 500), ("lease_grace_ms", 20, 200),
                            ("max_keydown_ms", 100, 5000), ("seq_gap_ms", 500, 10000), ("idle_disarm_s", 2, 60),
                            ("hang_ms", 200, 3000)):
        value = getattr(c, name)
        if not _number(value) or not low <= value <= high:
            p.append(_t("number_between", where="[cw]", name=name, low=low, high=high))
    if _number(c.delay_min_ms) and _number(c.delay_max_ms) and _number(c.delay_ms) and \
            not c.delay_min_ms <= c.delay_ms <= c.delay_max_ms:
        p.append(_t("cw.delay_order"))
    return p


def _number(value) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _ip_text(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def _netprobe_problems(n: Netprobe) -> list[str]:
    p = []
    for name in ("enabled", "vpn_shared_warn"):
        if not isinstance(getattr(n, name), bool):
            p.append(_t("bool", where="[netprobe]", name=name))
    if not _number(n.heartbeat_interval_s) or not 0.5 <= n.heartbeat_interval_s <= 10:
        p.append(_t("number_between", where="[netprobe]", name="heartbeat_interval_s", low="0.5", high="10"))
    for name, low, high in (("outage_missed_beats", 2, 20), ("rtt_warn_ms", 20, 5000), ("rtt_alert_ms", 20, 5000),
                            ("alert_outage_s", 0, 3600), ("alert_cooldown_s", 30, 86400),
                            ("log_retention_days", 1, 30), ("stats_retention_days", 7, 90),
                            ("rsrp_warn_dbm", -140, -40), ("rsrp_alert_dbm", -140, -40),
                            ("sinr_warn_db", -20, 30), ("sinr_alert_db", -20, 30)):
        value = getattr(n, name)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            p.append(_t("int_between", where="[netprobe]", name=name, low=low, high=high))
    for name in ("loss_warn_pct", "loss_alert_pct"):
        value = getattr(n, name)
        if not _number(value) or not 0.1 <= value <= 100:
            p.append(_t("number_between", where="[netprobe]", name=name, low="0.1", high="100"))
    if not p:
        for warn, alert in (("loss_warn_pct", "loss_alert_pct"), ("rtt_warn_ms", "rtt_alert_ms")):
            if getattr(n, warn) >= getattr(n, alert):
                p.append(_t("netprobe.warn_below_alert", warn=warn, alert=alert))
        if n.rsrp_alert_dbm >= n.rsrp_warn_dbm or n.sinr_alert_db >= n.sinr_warn_db:
            p.append(_t("netprobe.signal_thresholds"))
    if not isinstance(n.lan_target, str) or (n.lan_target != "auto" and not _ip_text(n.lan_target)):
        p.append(_t("netprobe.lan_target"))
    if not isinstance(n.internet_target, str) or (n.internet_target and not _ip_text(n.internet_target)):
        p.append(_t("netprobe.internet_target"))
    return p


def breizh_host_allowed(host: str) -> bool:
    """Adresse IP privée, de lien local ou locale (jamais un nom : pas de DNS dans le chemin du son)."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(address in net for net in BREIZH_NETWORKS if net.version == address.version)


def _breizh_problems(b: Breizh, cfg: Config) -> list[str]:
    p = []
    if not isinstance(b.enabled, bool):
        p.append(_t("bool", where="[breizh]", name="enabled"))
    if not isinstance(b.host, str) or (b.host and not breizh_host_allowed(b.host)):
        p.append(_t("breizh.host_private"))
    elif b.enabled is True and not b.host:
        p.append(_t("breizh.host_required"))
    if not isinstance(b.key_file, str):
        p.append(_t("path", where="[breizh]", name="key_file"))
    ints = {"port": (1024, 65535), "block_timeout_ms": (15, 100), "lost_ms": (50, 500)}
    for name, (low, high) in ints.items():
        value = getattr(b, name)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            p.append(_t("int_between", where="[breizh]", name=name, low=low, high=high))
    if (isinstance(b.block_timeout_ms, int) and isinstance(b.lost_ms, int)
            and not isinstance(b.lost_ms, bool) and b.lost_ms <= b.block_timeout_ms):
        p.append(_t("breizh.lost_ms"))
    value = b.fallback_gain_db
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not -20 <= value <= 0:
        p.append(_t("breizh.fallback_gain"))
    value = b.reactivate_after_s
    if isinstance(value, bool) or not isinstance(value, int) or not (value == 0 or 30 <= value <= 3600):
        p.append(_t("breizh.reactivate"))
    if isinstance(b.host, str) and b.host and is_loopback(b.host) and b.port in (
            cfg.network.gateway_port, cfg.network.rigctld_port, cfg.modules.bus_port, cfg.supervisor.instance_lock_port):
        p.append(_t("breizh.port_taken"))
    return p


def _presence_problems(pr: Presence) -> list[str]:
    p = []
    if not isinstance(pr.enabled, bool):
        p.append(_t("bool", where="[presence]", name="enabled"))
    if not isinstance(pr.relay_url, str) or not _PRESENCE_RELAY_RE.fullmatch(pr.relay_url):
        p.append(_t("relay_url", where="[presence]"))
    if not isinstance(pr.key_file, str):
        p.append(_t("path", where="[presence]", name="key_file"))
    return p


def _remote_access_problems(ra: RemoteAccess) -> list[str]:
    p = []
    if not isinstance(ra.enabled, bool):
        p.append(_t("bool", where="[remote_access]", name="enabled"))
    if not isinstance(ra.relay, str) or len(ra.relay) > 253 or not _REMOTE_ACCESS_RELAY_RE.fullmatch(ra.relay):
        p.append(_t("remote_access.relay"))
    if not isinstance(ra.contact, str) or (ra.contact and (len(ra.contact) > 254
                                                           or not _REMOTE_ACCESS_CONTACT_RE.fullmatch(ra.contact))):
        p.append(_t("remote_access.contact"))
    if not isinstance(ra.ct_watch, bool):
        p.append(_t("bool", where="[remote_access]", name="ct_watch"))
    return p


_LOCATOR = re.compile(r"^[A-R]{2}[0-9]{2}([A-X]{2})?$")


def _freedv_problems(fd: Freedv) -> list[str]:
    p = []
    if not isinstance(fd.enabled, bool):
        p.append(_t("bool", where="[freedv]", name="enabled"))
    for name in ("ka9q_path", "radae_rx_path"):
        value = getattr(fd, name)
        if not isinstance(value, str) or not value.strip() or any(c in value for c in "\r\n\0"):
            p.append(_t("freedv.program", name=name))
    if not isinstance(fd.locator, str) or (fd.locator.strip() and not _LOCATOR.match(fd.locator.strip().upper())):
        p.append(_t("freedv.locator"))
    return p


_SDR_SERIAL = re.compile(r"^[A-Za-z0-9]{4,32}$")


def _pow2(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v > 0 and v & (v - 1) == 0


def _sdr_problems(sd: Sdr, modules: Modules) -> list[str]:
    p = []
    if not isinstance(sd.enabled, bool):
        p.append(_t("bool", where="[sdr]", name="enabled"))
    if sd.driver not in SDR_DRIVERS:
        p.append(_t("sdr.driver", drivers=', '.join(SDR_DRIVERS)))
    if not isinstance(sd.serial, str) or (sd.serial and not _SDR_SERIAL.match(sd.serial)):
        p.append(_t("sdr.serial"))
    if not isinstance(sd.core_path, str) or any(c in sd.core_path for c in "\r\n\0"):
        p.append(_t("sdr.core_path"))
    if sd.sample_rate_hz not in sdr_rates(sd.driver):
        p.append(_t("sdr.sample_rate", driver=sd.driver, rates=", ".join(str(r) for r in sdr_rates(sd.driver))))
    for name, lo, hi in (("center_hz", 1_000, 2_000_000_000), ("lna_state", 0, 8), ("gain_reduction_db", 20, 59),
                         ("lines_per_s", 1, 15),      # le bus limite un module à 20 messages par seconde
                         ("max_cpu_pct", 20, 800), ("max_mem_mb", 50, 4000),
                         ("capture_keep_mb", 20, 20000)):
        v = getattr(sd, name)
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            p.append(_t("int_range", where="[sdr]", name=name, low=lo, high=hi))
    if sd.antenna not in ("A", "B"):
        p.append(_t("sdr.antenna"))
    if not isinstance(sd.agc, bool):
        p.append(_t("bool", where="[sdr]", name="agc"))
    if isinstance(sd.audio_port, bool) or not isinstance(sd.audio_port, int) or not 1024 <= sd.audio_port <= 65535:
        p.append(_t("sdr.audio_port_range"))
    elif sd.audio_port == modules.bus_port:
        p.append(_t("sdr.audio_port_bus"))
    if not _pow2(sd.fft_size) or not 512 <= sd.fft_size <= 16384:
        p.append(_t("sdr.fft_size"))
    if not _pow2(sd.bins) or not 128 <= sd.bins <= min(16384, sd.fft_size if isinstance(sd.fft_size, int) else 16384):
        p.append(_t("sdr.bins"))
    if sd.enabled is True:
        if not sd.serial:
            p.append(_t("sdr.no_serial"))
        if "sdr" not in modules.run:
            p.append(_t("module_not_run", where="[sdr]", module="sdr"))
    return p


def _sstv_problems(s: Sstv) -> list[str]:
    p = []
    for name in ("rx_watch", "discard_partial", "tx_enabled"):
        if not isinstance(getattr(s, name), bool):
            p.append(_t("bool", where="[sstv]", name=name))
    if isinstance(s.tot_margin_s, bool) or not isinstance(s.tot_margin_s, int) or not 4 <= s.tot_margin_s <= 15:
        p.append(_t("out_of_range", where="[sstv]", name="tot_margin_s"))
    if isinstance(s.templates_max, bool) or not isinstance(s.templates_max, int) or not 1 <= s.templates_max <= 200:
        p.append(_t("out_of_range", where="[sstv]", name="templates_max"))
    if s.rx_source not in SSTV_SOURCES:
        p.append(_t("sstv.choice", name="rx_source", choices=", ".join(SSTV_SOURCES)))
    if isinstance(s.sdr_freq, bool) or not isinstance(s.sdr_freq, int) or not 100_000 <= s.sdr_freq <= 2_000_000_000:
        p.append(_t("out_of_range", where="[sstv]", name="sdr_freq"))
    if isinstance(s.gallery_max, bool) or not isinstance(s.gallery_max, int) or not 10 <= s.gallery_max <= 1_000:
        p.append(_t("out_of_range", where="[sstv]", name="gallery_max"))
    if isinstance(s.partial_min_pct, bool) or not isinstance(s.partial_min_pct, int) \
            or not 1 <= s.partial_min_pct <= 100:
        p.append(_t("out_of_range", where="[sstv]", name="partial_min_pct"))
    return p


def _safe_mode(fn, cfg: "Config") -> str:
    """Mode résolu pour la validation ; "" si une section est mal typée (son erreur est signalée par ailleurs)."""
    try:
        return fn(cfg)
    except Exception:                    # noqa: BLE001
        return ""


def _digital_problems(d: Digital, rig: Rig, used: bool = True, resolved: str = "") -> list[str]:
    """`used` : un mode numérique en service ([ft8] enabled) ; sinon le mode n'est pas confronté à tx_modes (le
    mode de la fiche n'a pas à exister sur un poste qui ne fait pas de numérique), comme [cw] data_mode. `resolved` :
    mode réellement mis (vide = celui de la fiche technique du poste, étape 591)."""
    p = []
    mode = d.mode
    if not isinstance(mode, str) or (mode.strip() and not re.fullmatch(r"[A-Za-z0-9]{1,12}", mode.strip())):
        p.append(_t("digital.mode", mode=str(mode)[:16], allowed=", ".join(rig.tx_modes) or "-"))
    elif used and rig.tx_modes and (resolved or mode.strip().upper() or DIGITAL_DEFAULT_MODE) not in rig.tx_modes:
        p.append(_t("digital.mode", mode=resolved or mode.strip().upper() or DIGITAL_DEFAULT_MODE,
                    allowed=", ".join(rig.tx_modes)))
    if d.rx_settings not in DIGITAL_RX_SETTINGS:
        p.append(_t("digital.rx_settings", value=str(d.rx_settings)[:16], choices=", ".join(DIGITAL_RX_SETTINGS)))
    if not isinstance(d.keep_nb, bool):
        p.append(_t("bool", where="[digital]", name="keep_nb"))
    return p


def _ft8_problems(f: Ft8) -> list[str]:
    p = []
    if not isinstance(f.enabled, bool):
        p.append(_t("bool", where="[ft8]", name="enabled"))
    if not isinstance(f.tx_enabled, bool):
        p.append(_t("bool", where="[ft8]", name="tx_enabled"))
    if not _number(f.idle_disarm_s) or not 10 <= f.idle_disarm_s <= 600:
        p.append(_t("number_between", where="[ft8]", name="idle_disarm_s", low=10, high=600))
    if isinstance(f.tx_latency_ms, bool) or not isinstance(f.tx_latency_ms, int) or not 0 <= f.tx_latency_ms <= 1000:
        p.append(_t("number_between", where="[ft8]", name="tx_latency_ms", low=0, high=1000))
    for name, low, high in (("cq_max", 1, 10), ("retries", 1, 10), ("max_tx", 1, 20)):
        v = getattr(f, name)
        if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
            p.append(_t("number_between", where="[ft8]", name=name, low=low, high=high))
    if f.second_pass not in FT8_SECOND_PASS:
        p.append(_t("ft8.choice", name="second_pass", choices=", ".join(FT8_SECOND_PASS)))
    for name in ("ft8lib_path", "jt9_path"):
        value = getattr(f, name)
        if not isinstance(value, str) or not value.strip() or len(value) > 400:
            p.append(_t("ft8.path", name=name))
    if isinstance(f.jt9_depth, bool) or not isinstance(f.jt9_depth, int) or not 0 <= f.jt9_depth <= 3:
        p.append(_t("number_between", where="[ft8]", name="jt9_depth", low=0, high=3))
    for name, low, high in (("second_pass_budget_s", 1, 10), ("clock_max_s", 0.2, 1.0)):
        value = getattr(f, name)
        if not _number(value) or not low <= value <= high:
            p.append(_t("number_between", where="[ft8]", name=name, low=low, high=high))
    freqs = f.frequencies
    if not isinstance(freqs, list) or not 1 <= len(freqs) <= 40 or any(
            isinstance(x, bool) or not isinstance(x, int) or not 100_000 <= x <= 2_000_000_000 for x in freqs):
        p.append(_t("ft8.frequencies"))
    return p


def _sqlvox_problems(sv: Sqlvox) -> list[str]:
    p = []
    if not isinstance(sv.bench, bool):
        p.append(_t("bool", where="[sqlvox]", name="bench"))
    if isinstance(sv.bench_max, bool) or not isinstance(sv.bench_max, int) or not 10 <= sv.bench_max <= 2_000:
        p.append(_t("out_of_range", where="[sqlvox]", name="bench_max"))
    return p


def _scan_problems(sc: Scan) -> list[str]:
    if not isinstance(sc.ranges, list) or len(sc.ranges) > SCAN_RANGES_MAX:
        return [_t("out_of_range", where="[scan]", name="ranges")]
    p, names = [], set()
    for entry in sc.ranges:
        parts = scan_range_parts(entry)
        if parts is None or parts[0].lower() in names:          # forme, bornes, ou nom déjà pris
            p.append(_t("out_of_range", where="[scan]", name=f"ranges « {str(entry)[:40]} »"))
        else:
            names.add(parts[0].lower())
    return p


def _cattrace_problems(ct: Cattrace) -> list[str]:
    p = []
    if not isinstance(ct.enabled, bool):
        p.append(_t("bool", where="[cattrace]", name="enabled"))
    for name, low, high in (("buffer_entries", 1_000, 200_000), ("slow_ms", 50, 10_000), ("pre_s", 0, 300),
                            ("post_s", 0, 120), ("cooldown_s", 10, 3_600), ("max_files", 1, 200),
                            ("max_file_kb", 64, 16_384)):
        v = getattr(ct, name)
        if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
            p.append(_t("out_of_range", where="[cattrace]", name=name))
    if (not isinstance(ct.triggers, list) or any(t not in CATTRACE_TRIGGERS for t in ct.triggers)
            or len(set(ct.triggers)) != len(ct.triggers)):
        p.append(_t("cattrace.triggers", names=", ".join(CATTRACE_TRIGGERS)))
    if (not isinstance(ct.commands, list) or len(ct.commands) > 10
            or any(not isinstance(c, str) or not _CATTRACE_COMMAND_RE.fullmatch(c) for c in ct.commands)):
        p.append(_t("cattrace.commands"))
    if (not isinstance(ct.ort_codes, list) or len(ct.ort_codes) > 10
            or any(not isinstance(c, str) or not _ORT_RE.fullmatch(c) for c in ct.ort_codes)):
        p.append(_t("cattrace.ort_codes"))
    return p


def _journal_problems(jc: Journal, modules: Modules) -> list[str]:
    from .journal import geo, model
    p = []
    for name in ("enabled", "cb"):
        if not isinstance(getattr(jc, name), bool):
            p.append(_t("bool", where="[journal]", name=name))
    for name, act in (("callsign", "ra"), ("cb_callsign", "cb")):
        v = getattr(jc, name)
        if not isinstance(v, str) or (v and model.normalize_call(v, act) != (v.upper() if act == "ra" else " ".join(v.split()).upper())):
            p.append(_t("journal.callsign", name=name))
    if not isinstance(jc.locator, str) or (jc.locator and not geo.valid_locator(jc.locator)):
        p.append(_t("journal.locator"))
    if (not isinstance(jc.lookup, list) or any(x not in ("hamqth", "qrz") for x in jc.lookup)
            or len(set(jc.lookup)) != len(jc.lookup)):
        p.append(_t("journal.lookup"))
    if isinstance(jc.lookup_cache_days, bool) or not isinstance(jc.lookup_cache_days, int) \
            or not 1 <= jc.lookup_cache_days <= 365:
        p.append(_t("out_of_range", where="[journal]", name="lookup_cache_days"))
    if jc.enabled is True and "journal" not in modules.run:
        p.append(_t("module_not_run", where="[journal]", module="journal"))
    return p


def _monitor_link_problems(ml: MonitorLink, modules: Modules) -> list[str]:
    p = []
    if not isinstance(ml.enabled, bool):
        p.append(_t("bool", where="[monitor_link]", name="enabled"))
    if not isinstance(ml.relay_url, str) or not _PRESENCE_RELAY_RE.fullmatch(ml.relay_url):
        p.append(_t("relay_url", where="[monitor_link]"))
    if not isinstance(ml.key_file, str):
        p.append(_t("path", where="[monitor_link]", name="key_file"))
    if ml.enabled is True and "monlink" not in modules.run:
        p.append(_t("module_not_run", where="[monitor_link]", module="monlink"))
    return p


_SERVER_NAME_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")


def _diffusion_problems(df: Diffusion, modules: Modules, sdr: Sdr) -> list[str]:
    from .diffusion.protocol import CODECS, STATION_NAME   # calculs purs, sans dépendance
    p = []
    for name in ("enabled", "tls", "outside_bands", "analysis", "analysis_narrow"):
        if not isinstance(getattr(df, name), bool):
            p.append(_t("bool", where="[diffusion]", name=name))
    if not isinstance(df.server, str) or (df.server and not _SERVER_NAME_RE.fullmatch(df.server)):
        p.append(_t("diffusion.server"))
    if not isinstance(df.station, str) or (df.station and not STATION_NAME.fullmatch(df.station)):
        p.append(_t("diffusion.station"))
    if df.codec not in CODECS:
        p.append(_t("diffusion.codec"))
    for name in ("source_port", "api_port", "audio_port"):
        v = getattr(df, name)
        low = 1024 if name == "audio_port" else 1
        if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= 65535:
            p.append(_t("int_range", where="[diffusion]", name=name, low=low, high=65535))
    if df.audio_port in (modules.bus_port, sdr.audio_port):
        p.append(_t("diffusion.audio_port_clash"))
    if not isinstance(df.key_file, str):
        p.append(_t("path", where="[diffusion]", name="key_file"))
    if df.tls is False and df.server not in ("127.0.0.1", "localhost"):
        p.append(_t("diffusion.tls_local"))
    v = df.analysis_snr_min_db
    if isinstance(v, bool) or not isinstance(v, int) or not 10 <= v <= 40:
        p.append(_t("int_range", where="[diffusion]", name="analysis_snr_min_db", low=10, high=40))
    from .sdr.masks import load_all as _masks
    known = set(_masks())
    if (not isinstance(df.analysis_masks, list) or len(df.analysis_masks) > 20
            or any(not isinstance(m, str) or m not in known for m in df.analysis_masks)):
        p.append(_t("diffusion.analysis_masks", known=", ".join(sorted(known))))
    if df.analysis is True and "sdr" not in modules.run:
        p.append(_t("module_not_run", where="[diffusion] analysis", module="sdr"))
    if df.enabled is True:
        if "diffusion" not in modules.run:
            p.append(_t("module_not_run", where="[diffusion]", module="diffusion"))
        if not df.server or not df.station:
            p.append(_t("diffusion.incomplete"))
    return p


def diffusion_key_path(cfg: "Config", config_path: str | Path) -> Path:
    """Secrets de la diffusion : key_file (relatif = à côté de station.toml), sinon state_dir/diffusion/diffusion.key
    (0600). Jamais dans station.toml (cahier § 3)."""
    if cfg.diffusion.key_file:
        path = Path(cfg.diffusion.key_file)
        return path if path.is_absolute() else Path(config_path).parent / path
    return Path(cfg.supervisor.state_dir) / "diffusion" / "diffusion.key"


SSH_USER_RE = re.compile(r"[a-z_][a-z0-9_.-]{0,31}")


def _remote_console_problems(cfg: Config) -> list[str]:
    rc, p = cfg.remote_console, []
    if not isinstance(rc.enabled, bool):
        p.append(_t("bool", where="[remote_console]", name="enabled"))
    if not isinstance(rc.account, str) or (rc.account and not SSH_USER_RE.fullmatch(rc.account)):
        p.append(_t("remote_console.account", account=rc.account))
    if isinstance(rc.port, bool) or not isinstance(rc.port, int) or not 1024 <= rc.port <= 65535:
        p.append(_t("remote_console.port_range", port=rc.port))
    elif rc.port in (cfg.network.gateway_port, cfg.network.rigctld_port):
        p.append(_t("remote_console.port_taken", port=rc.port))
    if isinstance(rc.idle_min, bool) or not isinstance(rc.idle_min, int) or not 5 <= rc.idle_min <= 240:
        p.append(_t("remote_console.idle_min", idle=rc.idle_min))
    if rc.enabled is True:
        admins = [c.id for c in cfg.clients if c.admin is True and c.role == "operator" and c.password_hash]
        if not admins:
            p.append(_t("remote_console.no_admin"))
    return p


def _squelch_cal_problems(cfg: Config) -> list[str]:
    from .squelchcal import problem
    c = cfg.squelch_cal
    if isinstance(c.model, bool) or not isinstance(c.model, int) or c.model < 0:
        return [_t("squelch_cal.model")]
    if not c.points:
        return []
    bad = problem(c.points)
    return [_t("squelch_cal.points")] if bad else []


def _dashboard_problems(cfg: Config) -> list[str]:
    db, p = cfg.dashboard, []
    if not isinstance(db.enabled, bool):
        p.append(_t("bool", where="[dashboard]", name="enabled"))
    if isinstance(db.port, bool) or not isinstance(db.port, int) or not 1024 <= db.port <= 65535:
        p.append(_t("dashboard.port_range", port=db.port))
    elif db.port in (cfg.network.gateway_port, cfg.network.rigctld_port, cfg.remote_console.port):
        p.append(_t("dashboard.port_taken", port=db.port))
    if not isinstance(db.listen, list) or not all(isinstance(a, str) for a in db.listen):   # [] = automatique
        p.append(_t("dashboard.listen", address=db.listen))
    else:
        for addr in db.listen:
            try:
                ip = ipaddress.ip_address(addr)
            except ValueError:
                p.append(_t("dashboard.listen", address=addr))
                continue
            if ip.is_unspecified:
                p.append(_t("dashboard.listen_any", address=addr))
            elif not ip.is_loopback and not (cfg.network.tls_cert and cfg.network.tls_key) \
                    and cfg.network.allow_insecure_http is not True:
                p.append(_t("dashboard.tls", address=addr))       # même règle que la page de pilotage
    if not isinstance(db.rig_name, str) or len(db.rig_name) > 40:
        p.append(_t("dashboard.rig_name"))
    if not isinstance(db.screen, str) or len(db.screen) > 200:
        p.append(_t("dashboard.screen"))
    elif db.screen.strip() and db.screen.strip() == (cfg.rig.port or "").strip():
        p.append(_t("dashboard.screen_rig", port=db.screen))
    if isinstance(db.screen_rotate, bool) or db.screen_rotate not in (0, 180):
        p.append(_t("dashboard.screen_rotate", value=db.screen_rotate))
    return p


def _remote_console_compat(d: dict) -> dict:
    """[remote_console] des versions 0.176.0 et 0.177.0 (raccourci SSH) : ssh_user devient account, les ports SSH et
    du tunnel sont oubliés, et le service n'est PAS mis en marche sans un choix fait au menu 4.6."""
    rc = d.get("remote_console")
    if not isinstance(rc, dict) or not ({"ssh_user", "ssh_port", "web_port"} & set(rc)):
        return rc if isinstance(rc, dict) else {}
    rc = dict(rc)
    user = rc.pop("ssh_user", "")
    rc.pop("ssh_port", None)
    rc.pop("web_port", None)
    rc.setdefault("account", user)
    rc["enabled"] = False
    return rc


def monlink_key_path(cfg: Config, config_path: str | Path) -> Path:
    """Clés du monitoring : key_file (relatif = à côté de station.toml), sinon state_dir/monlink/monlink.key (écrit par
    le module lui-même, droits 0600). Jamais le fichier de la présence."""
    if cfg.monitor_link.key_file:
        path = Path(cfg.monitor_link.key_file)
        return path if path.is_absolute() else Path(config_path).parent / path
    return Path(cfg.supervisor.state_dir) / "monlink" / MONLINK_KEY_FILE


def presence_key_path(cfg: Config, config_path: str | Path) -> Path:
    """Clés de la station pour la présence : key_file (relatif = à côté de station.toml), sinon
    state_dir/presence/presence.key (écrit par le module lui-même, droits 0600)."""
    if cfg.presence.key_file:
        path = Path(cfg.presence.key_file)
        return path if path.is_absolute() else Path(config_path).parent / path
    return Path(cfg.supervisor.state_dir) / "presence" / PRESENCE_KEY_FILE


def breizh_key_path(cfg: Config, config_path: str | Path) -> Path:
    """Fichier de la clé d'appairage : key_file (relatif = à côté de station.toml), sinon breizh.key."""
    name = cfg.breizh.key_file or BREIZH_KEY_FILE
    path = Path(name)
    return path if path.is_absolute() else Path(config_path).parent / path


def is_loopback(host: str) -> bool:
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def exposure_problem(cfg: Config) -> str:
    """Texte du problème si l'API écoute hors de la machine sans chiffrement, sinon chaîne vide.

    La passerelle refuse alors de démarrer son API (elle reste en réception seule) : un mot de passe ne doit
    jamais circuler en clair sur un réseau. Seul `allow_insecure_http = true` (VPN qui chiffre déjà) le permet.
    """
    n = cfg.network
    if is_loopback(n.gateway_bind) or (n.tls_cert and n.tls_key) or n.allow_insecure_http:
        return ""
    return _t("network.exposure", bind=n.gateway_bind)


def warnings(cfg: Config, skip: frozenset[str] = frozenset()) -> list[str]:
    """Points non bloquants mais à connaître ; `skip` : clés à taire (installation express : alertes réglées plus tard)."""
    w: list[str] = []

    def add(key: str, **fields) -> None:
        if key not in skip:
            w.append(_t(key, **fields))
    if cfg.safety.enforce_bands and not cfg.bands:
        add("warn.no_band")
    if not cfg.safety.enforce_bands:
        add("warn.bands_off")
    if cfg.rig.model != DUMMY_MODEL:
        if not cfg.audio.capture_device or not cfg.audio.playback_device:
            add("warn.no_audio")
    problem = exposure_problem(cfg)
    if problem:
        w.append(problem)
    if cfg.spectrum.enabled and cfg.spectrum.source == "rigctld" and cfg.rig.port and not cfg.rig.speed:
        add("warn.spectrum_speed", min_speed=SPECTRUM_MIN_SPEED)
    if any(c.token for c in cfg.clients):
        add("warn.token")
    if not cfg.clients:
        add("warn.no_client")
    if cfg.rig.model != DUMMY_MODEL and not cfg.supervisor.notify_url:
        add("warn.no_notify")
    if cfg.rig.ptt_type in ("RTS", "DTR"):
        add("warn.ptt_rts_dtr")
    return w


def _build(cls, data: dict, section: str, problems: list[str]):
    known = {f.name for f in fields(cls)}
    for key in sorted(set(data) - known):
        problems.append(_t("unknown_key", section=section, key=key))
    return cls(**{k: v for k, v in data.items() if k in known})


def _build_cluster(data: dict, problems: list[str]) -> Cluster:
    data = dict(data)
    sources = data.pop("source", [])
    if not isinstance(sources, list):
        problems.append(_t("cluster.sources_table"))
        sources = []
    cluster = _build(Cluster, data, "cluster", problems)
    cluster.source = [_build(ClusterSource, s, "cluster.source", problems) for s in sources]
    return cluster


def build(d: dict) -> tuple[Config, list[str]]:
    """Construit une Config SANS la refuser : retourne (config, problèmes). Les clés inconnues sont ignorées et signalées.

    Sert à reprendre une configuration incomplète (import depuis un autre PC, assistant relancé) comme base
    de départ. Une config qui sert à faire tourner la station passe TOUJOURS par `from_dict` / `load`.
    """
    problems: list[str] = []
    top_known = {"schema_version", "config_revision", "rig", "audio", "tools", "network",
                 "safety", "supervisor", "modules", "update", "stats", "spectrum", "cluster", "selcall", "access", "swr", "cw", "power", "breizh",
                 "netprobe", "presence", "monitor_link", "diffusion", "journal", "cattrace", "sqlvox", "scan", "sstv", "digital", "ft8", "remote_console", "dashboard", "squelch_cal", "rig_settings", "freedv", "sdr", "bands",
                 "remote_access", "clients"}
    for key in sorted(set(d) - top_known):
        problems.append(_t("unknown_root_key", key=key))
    try:
        cfg = Config(
            schema_version=d.get("schema_version", SCHEMA_VERSION),
            config_revision=d.get("config_revision", 1),
            rig=_build(Rig, d.get("rig", {}), "rig", problems),
            audio=_build(Audio, d.get("audio", {}), "audio", problems),
            tools=_build(Tools, d.get("tools", {}), "tools", problems),
            network=_build(Network, d.get("network", {}), "network", problems),
            safety=_build(Safety, d.get("safety", {}), "safety", problems),
            supervisor=_build(Supervisor, d.get("supervisor", {}), "supervisor", problems),
            modules=_build(Modules, d.get("modules", {}), "modules", problems),
            update=_build(Update, d.get("update", {}), "update", problems),
            stats=_build(Stats, d.get("stats", {}), "stats", problems),
            spectrum=_build(Spectrum, d.get("spectrum", {}), "spectrum", problems),
            cluster=_build_cluster(d.get("cluster", {}), problems),
            selcall=_build(Selcall, d.get("selcall", {}), "selcall", problems),
            access=_build(Access, d.get("access", {}), "access", problems),
            swr=_build(Swr, d.get("swr", {}), "swr", problems),
            cw=_build(Cw, d.get("cw", {}), "cw", problems),
            power=_build(Power, d.get("power", {}), "power", problems),
            breizh=_build(Breizh, d.get("breizh", {}), "breizh", problems),
            netprobe=_build(Netprobe, d.get("netprobe", {}), "netprobe", problems),
            presence=_build(Presence, d.get("presence", {}), "presence", problems),
            remote_access=_build(RemoteAccess, d.get("remote_access", {}), "remote_access", problems),
            monitor_link=_build(MonitorLink, d.get("monitor_link", {}), "monitor_link", problems),
            diffusion=_build(Diffusion, d.get("diffusion", {}), "diffusion", problems),
            journal=_build(Journal, d.get("journal", {}), "journal", problems),
            cattrace=_build(Cattrace, d.get("cattrace", {}), "cattrace", problems),
            sqlvox=_build(Sqlvox, d.get("sqlvox", {}), "sqlvox", problems),
            scan=_build(Scan, d.get("scan", {}), "scan", problems),
            sstv=_build(Sstv, d.get("sstv", {}), "sstv", problems),
            digital=_build(Digital, d.get("digital", {}), "digital", problems),
            ft8=_build(Ft8, d.get("ft8", {}), "ft8", problems),
            remote_console=_build(RemoteConsole, _remote_console_compat(d), "remote_console", problems),
            dashboard=_build(Dashboard, d.get("dashboard", {}), "dashboard", problems),
            squelch_cal=_build(SquelchCal, d.get("squelch_cal", {}), "squelch_cal", problems),
            rig_settings=_build(RigSettings, d.get("rig_settings", {}), "rig_settings", problems),
            freedv=_build(Freedv, d.get("freedv", {}), "freedv", problems),
            sdr=_build(Sdr, d.get("sdr", {}), "sdr", problems),
            bands=[_build(Band, b, "bands", problems) for b in d.get("bands", [])],
            clients=[_build(ClientAuth, c, "clients", problems) for c in d.get("clients", [])],
        )
    except TypeError as exc:  # champ obligatoire manquant (ex. Band sans nom)
        raise ConfigError(problems + [_t("bad_structure", error=exc)]) from exc
    return cfg, problems + validate(cfg)


def from_dict(d: dict) -> Config:
    cfg, problems = build(d)
    if problems:
        raise ConfigError(problems)
    return cfg


def _read_toml(path: str | Path) -> dict:
    try:
        return tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        problems = [_t("toml_unreadable", error=exc)]
        if "Unescaped '\\'" in str(exc):           # chemin Windows avec une seule barre (essai du 2026-11-19)
            problems.append(_t("toml_backslash"))
        raise ConfigError(problems) from exc


def load(path: str | Path) -> Config:
    return from_dict(_read_toml(path))


def load_unchecked(path: str | Path) -> tuple[Config, list[str]]:
    """Comme `load`, sans refuser une config incomplète : (config, problèmes). ConfigError si illisible."""
    return build(_read_toml(path))


def _s(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)  # chaîne TOML valide


def _list(values: list[str]) -> str:
    return f"[{', '.join(_s(v) for v in values)}]"


def _toml_value(value: object) -> str:
    """Valeur TOML d'un réglage plat (booléen, nombre, texte ou liste de ceux-ci)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return _s(value)
    if isinstance(value, (list, tuple)):
        return f"[{', '.join(_toml_value(v) for v in value)}]"
    raise TypeError(f"valeur non plate : {value!r}")


def _render_flat(name: str, section: object, comment: str) -> list[str]:
    """Section plate écrite champ par champ (étape 591 : [cw], [sqlvox], [sstv], [digital] et [ft8] n'étaient pas
    écrits : tout enregistrement par la console les effaçait)."""
    lines = [f"[{name}]   # {comment}"]
    for f in fields(section):
        lines.append(f"{f.name} = {_toml_value(getattr(section, f.name))}")
    return lines + [""]


def _render_cluster(c: Cluster) -> list[str]:
    lines = [
        "[cluster]   # module Cluster DX : se règle avec openRemoteTRX Console (menu 5.1) ou python -m trxstation.cluster.setup",
        f"enabled = {str(c.enabled).lower()}",
        f"call = {_s(c.call)}   # VOTRE indicatif radioamateur, seul envoyé aux clusters et au RBN",
        f"cb_call = {_s(c.cb_call)}   # votre indicatif de cibiste (sources CB)",
        f"modes = {_list(c.modes)}   # CW SSB AM FM FREEDV ; [] = tous ; le numérique (FT8...) est toujours écarté",
        f"bands = {_list(c.bands)}   # [] = toutes",
        f"continents = {_list(c.continents)}   # continent du spotteur, ex. [\"EU\"] ; [] = tous",
        f"blacklist = {_list(c.blacklist)}",
        f"ttl_min = {c.ttl_min}",
        f"rbn_ttl_min = {c.rbn_ttl_min}",
        f"cty_update = {str(c.cty_update).lower()}",
        "",
    ]
    for s in c.source:
        lines += ["[[cluster.source]]", f"name = {_s(s.name)}", f"type = {_s(s.type)}"]
        if s.type == "web":
            lines.append(f"url = {_s(s.url)}")
        else:
            lines += [f"host = {_s(s.host)}", f"port = {s.port}"]
        if s.call:
            lines.append(f"call = {_s(s.call)}")
        if s.secret:
            lines.append(f"secret = {_s(s.secret)}   # nom du mot de passe dans secrets.toml, jamais le mot de passe")
        lines += [f"priority = {s.priority}", f"enabled = {str(s.enabled).lower()}", ""]
    return lines


def render_toml(cfg: Config) -> str:
    r, a, n, s, v = cfg.rig, cfg.audio, cfg.network, cfg.safety, cfg.supervisor
    np = cfg.netprobe
    lines = [
        "# station.toml : source de vérité de la station (générée par trx-setup).",
        "# Les clés de [rig], [network], [bands], le plafond du TOT et [supervisor] ne se",
        "# modifient que sur le Pi. Le smartphone ne pourra changer que le reste.",
        f"schema_version = {cfg.schema_version}",
        f"config_revision = {cfg.config_revision}",
        "",
        "[rig]",
        f"model = {r.model}",
        f"port = {_s(r.port)}",
    ]
    if r.speed:
        lines.append(f"speed = {r.speed}")
    lines += [
        f"ptt_type = {_s(r.ptt_type)}   # RIG (CAT), RTS, DTR, GPIO, GPION, NONE",
        f"ptt_port = {_s(r.ptt_port)}",
        f"extra_conf = [{', '.join(_s(c) for c in r.extra_conf)}]",
        f"tx_modes = [{', '.join(_s(m) for m in r.tx_modes)}]   # ex. Icom : [\"PKTUSB\", \"PKTLSB\"] ; vide = pas de restriction",
        f"max_power_w = {r.max_power_w}   # puissance maximale du poste (ex. 100) : la page affiche des watts ; 0 = inconnue, des %",
        f"tuner = {'true' if r.tuner else 'false'}   # coupleur d'antenne du poste utilisé : réglages d'accord vérifiés à chaque connexion",
        f"port_usb = {_s(r.port_usb)}   # identité USB du port du poste (openRemoteTRX Console, menu 2.8) ; vide = non relevée",
        f"ptt_port_usb = {_s(r.ptt_port_usb)}   # identité USB du port du PTT, s'il est séparé",
        "",
        "[audio]",
        f"capture_device = {_s(a.capture_device)}",
        f"playback_device = {_s(a.playback_device)}",
        f"sample_rate = {a.sample_rate}",
        f"rx_gain_db = {a.rx_gain_db}   # gain du son reçu, -40 à +20 dB (openRemoteTRX Console, menu 2.9)",
        f"rx_limiter = {'true' if a.rx_limiter else 'false'}   # limiteur du son reçu (crête à -1 dBFS) ; false = saturation possible",
        f"tx_gain_db = {a.tx_gain_db}",
        "",
        "[tools]",
        f"hamlib_dir = {_s(cfg.tools.hamlib_dir)}   # Windows : dossier contenant bin\\rigctld.exe",
        "",
        "[network]",
        f"rigctld_host = {_s(n.rigctld_host)}   # doit rester local",
        f"rigctld_port = {n.rigctld_port}",
        f"gateway_bind = {_s(n.gateway_bind)}   # 127.0.0.1 = machine seule ; hors machine : TLS requis (docs/acces-distant.md)",
        f"gateway_port = {n.gateway_port}",
        f"web_client = {str(n.web_client).lower()}   # page web de contrôle sur le même port",
        f"public_status = {str(n.public_status).lower()}   # écran de connexion : version et poste allumé, sans mot de passe",
        f"tls_cert = {_s(n.tls_cert)}   # HTTPS natif (PEM) ; vide = pas de TLS (proxy HTTPS ou VPN devant)",
        f"tls_key = {_s(n.tls_key)}",
        f"allow_insecure_http = {str(n.allow_insecure_http).lower()}   # true : écoute réseau sans TLS (VPN uniquement)",
        f"trusted_proxies = [{', '.join(_s(x) for x in n.trusted_proxies)}]   # crus pour X-Forwarded-For",
        f"ice_servers = [{', '.join(_s(x) for x in n.ice_servers)}]   # [] : réseau local ou VPN seulement",
        "",
        "[safety]",
        f"tot_s = {s.tot_s}",
        f"tot_ceiling_s = {s.tot_ceiling_s}",
        f"enforce_bands = {str(s.enforce_bands).lower()}   # false : le poste interdit déjà l'émission hors bandes",
        f"warn_before_s = {s.warn_before_s}",
        f"heartbeat_interval_ms = {s.heartbeat_interval_ms}",
        f"heartbeat_timeout_ms = {s.heartbeat_timeout_ms}",
        f"rig_temp_warn_c = {s.rig_temp_warn_c}   # température du poste : avertissement (sans effet si le poste ne la donne pas)",
        f"rig_temp_cut_c = {s.rig_temp_cut_c}   # émission à distance coupée, reprise sous rig_temp_warn_c",
        f"allow_replay = {str(s.allow_replay).lower()}   # rediffusion d'un enregistrement de l'audio reçu (accordée par l'assistant, responsabilité de l'opérateur)",
        f"swr_alert = {s.swr_alert:g}   # TOS au-dessus pendant plus d'1 s d'émission : alerte à l'opérateur, jamais de coupure ; 0 = arrêt",
        f"rig_tot_warn = {str(s.rig_tot_warn).lower()}   # TOT du poste lu à la connexion (jamais écrit) : avis s'il est sur OFF, une fois par jour",
        "",
        "[supervisor]",
        f"tot_abs_s = {v.tot_abs_s}",
        f"poll_interval_s = {v.poll_interval_s}",
        f"max_reboots_per_hour = {v.max_reboots_per_hour}",
        f"notify_url = {_s(v.notify_url)}",
        f"notify_lang = {_s(v.notify_lang)}   # langue des alertes : fr, en, de ou es",
        f"status_path = {_s(v.status_path)}",
        f"state_dir = {_s(v.state_dir)}",
        f"service_mode = {_s(v.service_mode)}   # auto | systemd | managed",
        f"instance_lock_port = {v.instance_lock_port}",
        f"stale_after_s = {v.stale_after_s}",
        f"startup_grace_s = {v.startup_grace_s}",
        f"mismatch_grace_s = {v.mismatch_grace_s}",
        f"rigctld_fail_s = {v.rigctld_fail_s}",
        f"recovery_wait_s = {v.recovery_wait_s}",
        f"healthy_reset_s = {v.healthy_reset_s}",
        f"temp_alert_c = {v.temp_alert_c}",
        f"mem_alert_pct = {v.mem_alert_pct}   # mémoire utilisée (%) : alerte ntfy seule ; 0 = aucune",
        f"disk_alert_pct = {v.disk_alert_pct}   # disque utilisé (%), dossier d'état et / : alerte ntfy seule ; 0 = aucune",
        f"alive_every_h = {v.alive_every_h}   # message « Station en service » sans sonnerie par notify_url ; 0 = aucun",
        f"allow_local_tx = {str(v.allow_local_tx).lower()}   # true : station partagée, l'émission au micro du poste n'est coupée que par tot_abs_s",
        f"local_tx_max_s = {v.local_tx_max_s}   # station partagée, opérateur présent (action sur le poste) : émission locale tolérée jusque-là (600 au plus)",
        f"gateway_unit = {_s(v.gateway_unit)}",
        f"rigctld_unit = {_s(v.rigctld_unit)}",
        "",
        "[modules]",
        f"run = [{', '.join(_s(x) for x in cfg.modules.run)}]   # modules à faire tourner, ex. [\"demo\"] ; [] = aucun",
        f"bus_port = {cfg.modules.bus_port}   # API interne, écoute en 127.0.0.1 seulement",
        f"run_as = {_s(cfg.modules.run_as)}   # Linux : compte des modules quand le superviseur est root (jamais root)",
        f"extra_dir = {_s(cfg.modules.extra_dir)}   # modules supplémentaires ; vide = modules fournis seulement",
        "",
        "[update]",
        f"enabled = {str(cfg.update.enabled).lower()}   # cherche une nouvelle version sur GitHub (installation après confirmation seulement)",
        f"allow_prerelease = {str(cfg.update.allow_prerelease).lower()}   # true : propose aussi les pré-versions",
        "",
        "[stats]",
        f"url = {_s(cfg.stats.url)}   # statistiques d'usage : une trame par jour (pays, poste, temps d'émission ; jamais d'indicatif)",
        "",
        "[spectrum]",
        f"enabled = {str(cfg.spectrum.enabled).lower()}   # spectre HF du poste (waterfall HF) ; false = un seul port, comme avant",
        f"source = {_s(cfg.spectrum.source)}   # civ_port : second port CI-V du poste (Icom) ; rigctld : Hamlib 4.6+ async",
        f"port = {_s(cfg.spectrum.port)}   # civ_port : second port du poste (jamais le port CAT) ; trx-setup --spectre PORT",
        f"civ_address = {_s(cfg.spectrum.civ_address)}   # civ_port : adresse CI-V du poste (hexadécimal), revérifiée à chaque ouverture",
        f"baud = {cfg.spectrum.baud}   # civ_port : débit du second port",
        f"data_port = {cfg.spectrum.data_port}   # rigctld : UDP sur 127.0.0.1",
        f"max_fps = {cfg.spectrum.max_fps}   # images par seconde envoyées aux clients (1 à 20)",
        "",
        *_render_cluster(cfg.cluster),
        "[selcall]   # squelch numérique par appel de groupe (docs/selcall-cahier-des-charges.md)",
        f"enabled = {str(cfg.selcall.enabled).lower()}   # fonction disponible sur cette station",
        f"send_on_tx_end = {str(cfg.selcall.send_on_tx_end).lower()}   # trame émise en fin d'émission, à la place du roger bip",
        f"manual_repeat = {cfg.selcall.manual_repeat}   # appel manuel : nombre d'émissions de la trame (1 à 5)",
        f"manual_gap_ms = {cfg.selcall.manual_gap_ms}",
        f"filter_mode = {_s(cfg.selcall.filter_mode)}   # tonalités dans l'audio reçu : mute | attenuate | chime",
        f"attenuation_db = {cfg.selcall.attenuation_db}",
        f"audio_delay_ms = {cfg.selcall.audio_delay_ms}   # retard de l'audio reçu (250 à 1 000 ms)",
        f"tx_level_dbfs = {cfg.selcall.tx_level_dbfs}   # niveau de la trame émise (sous le seuil d'ALC)",
        f"notify_on_call = {str(cfg.selcall.notify_on_call).lower()}   # notification ntfy à l'ouverture",
        f"history_size = {cfg.selcall.history_size}",
        "",
        "# Bandes où l'émission est autorisée si enforce_bands = true. Liste vide = réception seule.",
        "# À vérifier et adapter à ta licence et à ton pays.",
    ]
    ac = cfg.access
    lines += [
        "[access]   # visiteurs en réception seule (docs/visiteurs-cahier-des-charges.md) ; relu sans redémarrer",
        f"max_listeners = {ac.max_listeners}   # visiteurs connectés en même temps ; 0 = fonction désactivée",
        f"max_operators = {ac.max_operators}   # connexions opérateur (quota à part, jamais pris par un visiteur)",
        f"listeners_need_operator = {str(ac.listeners_need_operator).lower()}   # true : visiteurs admis seulement si un opérateur est connecté",
        f"operator_grace_s = {ac.operator_grace_s}   # opérateur perdu : attente avant de déconnecter les visiteurs (0 à 600 s)",
        f"listeners_outside_bands = {str(ac.listeners_outside_bands).lower()}   # false : silence pour les visiteurs hors [[bands]]",
        f"listener_spectrum_fps = {ac.listener_spectrum_fps}   # spectre HF des visiteurs : images par seconde au plus (1 à 20)",
        f"listeners_sdr = {str(ac.listeners_sdr).lower()}   # true : son du SDR mêlé pour les visiteurs (SDR dans les [[bands]] seulement)",
        f"listeners_sdr_balance = {ac.listeners_sdr_balance}   # -100 = poste seul, 0 = les deux, +100 = SDR seul",
        f"listeners_sdr_priority = {str(ac.listeners_sdr_priority).lower()}   # true : SDR baissé de 12 dB quand le squelch du poste est ouvert",
        "# Surcharge : au-delà pendant 10 s, visiteurs déconnectés ; réouverture après 5 min nettement en dessous",
        f"overload_temp_c = {ac.overload_temp_c}   # température du processeur (°C)",
        f"overload_cpu_pct = {ac.overload_cpu_pct}   # charge de tous les cœurs (%)",
        f"overload_lag_ms = {ac.overload_lag_ms}   # retard de la boucle de la passerelle (ms)",
        f"overload_mem_pct = {ac.overload_mem_pct}   # mémoire libre minimale (%)",
        "",
        "[swr]   # mesure de TOS de l'antenne (docs/tos-cahier-des-charges.md) ; réglages de la station seulement",
        f"enabled = {str(cfg.swr.enabled).lower()}   # false : mesure absente",
        f"max_power_pct = {cfg.swr.max_power_pct}   # plafond de puissance, % de la puissance du poste (5 à 50)",
        f"max_points = {cfg.swr.max_points}   # points d'une mesure au plus (2 à 200)",
        f"point_tx_max_s = {cfg.swr.point_tx_max_s}   # émission d'un point au plus, en secondes (0.5 à 3)",
        "",
        "[power]   # allumage et extinction du poste à distance (docs/alimentation-poste-cahier-des-charges.md) ; openRemoteTRX Console, menu 2.8",
        f"enabled = {str(cfg.power.enabled).lower()}   # false : ni allumage ni extinction à distance",
        f"on_timeout_s = {cfg.power.on_timeout_s}   # attente de la réponse du poste après l'ordre d'allumage (5 à 120 s)",
        f"idle_off = {str(cfg.power.idle_off).lower()}   # extinction automatique après idle_off_hours sans aucune connexion",
        f"idle_off_hours = {cfg.power.idle_off_hours}   # 1 à 168 h",
        f"notify = {str(cfg.power.notify).lower()}   # alerte ntfy à chaque allumage, extinction ou échec",
        "",
        "[breizh]   # Breizh Audio Box dans la chaîne d'émission (docs/breizh-cahier-des-charges.md) ; le micro circule EN CLAIR sur le réseau local",
        f"enabled = {str(cfg.breizh.enabled).lower()}",
        f"host = {_s(cfg.breizh.host)}   # adresse IP PRIVÉE du PC de Breizh",
        f"port = {cfg.breizh.port}   # port UDP de Breizh (1024 à 65535)",
        f"key_file = {_s(cfg.breizh.key_file)}   # clé d'appairage ; vide = {BREIZH_KEY_FILE} à côté de ce fichier",
        f"block_timeout_ms = {cfg.breizh.block_timeout_ms}   # bloc pas revenu à temps : part sans traitement (15 à 100 ms)",
        f"lost_ms = {cfg.breizh.lost_ms}   # sans retour pendant ce délai : repli en direct (50 à 500 ms, > block_timeout_ms)",
        f"fallback_gain_db = {cfg.breizh.fallback_gain_db}   # gain du son direct en repli (-20 à 0 dB)",
        f"reactivate_after_s = {cfg.breizh.reactivate_after_s}   # stabilité avant le retour automatique (0 = à la main, 30 à 3600 s)",
        "",
        "[netprobe]   # sonde de qualité réseau (docs/netprobe-cahier-des-charges.md) : mesure et affiche, n'agit jamais sur l'émission",
        f"enabled = {str(np.enabled).lower()}",
        f"heartbeat_interval_s = {np.heartbeat_interval_s}   # battement réseau (0.5 à 10 s)",
        f"outage_missed_beats = {np.outage_missed_beats}   # battements sans écho = coupure (2 à 20)",
        f"lan_target = {_s(np.lan_target)}   # box à sonder ; auto = passerelle par défaut",
        f'internet_target = {_s(np.internet_target)}   # cible Internet ; "" = aucune',
        "# Seuils de DÉPART de l'indicateur ; ceux choisis dans la page ou l'application (statistiques) priment",
        f"loss_warn_pct = {np.loss_warn_pct}   # perte sur 60 s : orange (%)",
        f"loss_alert_pct = {np.loss_alert_pct}   # perte sur 60 s : rouge (%)",
        f"rtt_warn_ms = {np.rtt_warn_ms}   # aller-retour p95 sur 60 s : orange (ms)",
        f"rtt_alert_ms = {np.rtt_alert_ms}   # aller-retour p95 sur 60 s : rouge (ms)",
        f"alert_outage_s = {np.alert_outage_s}   # coupure plus longue : alerte par notify_url (0 = aucune)",
        f"alert_cooldown_s = {np.alert_cooldown_s}   # délai minimal entre deux alertes de la sonde (s)",
        f"log_retention_days = {np.log_retention_days}   # résumés de 10 s (1 à 30 jours)",
        f"stats_retention_days = {np.stats_retention_days}   # coupures et statistiques (7 à 90 jours)",
        f"vpn_shared_warn = {str(np.vpn_shared_warn).lower()}   # avertir quand deux appareils semblent partager un profil VPN",
        f"rsrp_warn_dbm = {np.rsrp_warn_dbm}   # signal 4G/5G de l'application : orange (dBm)",
        f"rsrp_alert_dbm = {np.rsrp_alert_dbm}   # rouge (dBm)",
        f"sinr_warn_db = {np.sinr_warn_db}   # rapport signal/bruit : orange (dB)",
        f"sinr_alert_db = {np.sinr_alert_db}   # rouge (dB)",
        "",
        "[presence]   # présence de groupe (docs/presence-cahier-des-charges.md) : module « presence » de [modules] run",
        f"enabled = {str(cfg.presence.enabled).lower()}",
        f"relay_url = {_s(cfg.presence.relay_url)}   # relais (https:// ; http:// seulement vers 127.0.0.1)",
        f"key_file = {_s(cfg.presence.key_file)}   # clés de la station ; vide = state_dir/presence/{PRESENCE_KEY_FILE}",
        "",
        "[remote_access]   # accès par Internet sans réglage de la box (rf-diy.com) : tunnel sortant, jamais déchiffré par le relais",
        f"enabled = {str(cfg.remote_access.enabled).lower()}",
        f"relay = {_s(cfg.remote_access.relay)}   # relais d'accès (TLS vérifié, port 443)",
        f"contact = {_s(cfg.remote_access.contact)}   # adresse électronique facultative donnée au relais ; vide = aucune",
        f"ct_watch = {str(cfg.remote_access.ct_watch).lower()}   # certificats de son nom vérifiés chaque jour (api.certspotter.com)",
        "",
        "[monitor_link]   # monitoring inter-stations, assistance à distance (docs/cdc-monitoring.md § 17) : module « monlink »",
        f"enabled = {str(cfg.monitor_link.enabled).lower()}",
        f"relay_url = {_s(cfg.monitor_link.relay_url)}   # même relais que la présence (https://)",
        f"key_file = {_s(cfg.monitor_link.key_file)}   # clés du monitoring ; vide = state_dir/monlink/{MONLINK_KEY_FILE}",
        "",
        "[diffusion]   # diffusion en direct vers des internautes (docs/diffusion-cahier-des-charges.md) : module « diffusion »",
        f"enabled = {str(cfg.diffusion.enabled).lower()}",
        f"server = {_s(cfg.diffusion.server)}   # serveur de diffusion (aucun par défaut)",
        f"station = {_s(cfg.diffusion.station)}   # nom de la station sur ce serveur (a-z 0-9 -)",
        f"source_port = {cfg.diffusion.source_port}   # port TLS des sources (Icecast)",
        f"api_port = {cfg.diffusion.api_port}   # HTTPS des métadonnées",
        f"codec = {_s(cfg.diffusion.codec)}   # opus ou mp3",
        f"audio_port = {cfg.diffusion.audio_port}   # son de la passerelle vers le module (UDP, 127.0.0.1 seulement)",
        f"key_file = {_s(cfg.diffusion.key_file)}   # secrets ; vide = state_dir/diffusion/diffusion.key (0600)",
        f"tls = {str(cfg.diffusion.tls).lower()}   # false seulement vers 127.0.0.1 (faux serveur d'essai)",
        f"outside_bands = {str(cfg.diffusion.outside_bands).lower()}   # false : silence hors des [[bands]] ; true : tout diffuser",
        "",
        "[journal]   # journal de trafic (docs/protocole-journal.md) : module « journal » de [modules] run",
        f"enabled = {str(cfg.journal.enabled).lower()}",
        f"cb = {str(cfg.journal.cb).lower()}   # activité CB tenue à part (rien hors des bandes amateur sinon)",
        f"callsign = {_s(cfg.journal.callsign)}   # indicatif radioamateur de la station",
        f"cb_callsign = {_s(cfg.journal.cb_callsign)}   # identifiant CB de la station",
        f"locator = {_s(cfg.journal.locator)}   # locator de la station (AA00aa)",
        f"lookup = {_list(cfg.journal.lookup)}   # annuaires par priorité : \"hamqth\", \"qrz\" (comptes : journal.key, console)",
        f"lookup_cache_days = {cfg.journal.lookup_cache_days}   # durée du cache des fiches d'annuaire (1 à 365 jours)",
        "",
        "[cattrace]   # traceur CAT : échanges avec rigctld gardés en mémoire, lecture seule (page : administrateurs)",
        f"enabled = {str(cfg.cattrace.enabled).lower()}",
        f"buffer_entries = {cfg.cattrace.buffer_entries}   # échanges gardés en mémoire (1 000 à 200 000)",
        f"slow_ms = {cfg.cattrace.slow_ms}   # échange plus long = lent (50 à 10 000 ms)",
        f"pre_s = {cfg.cattrace.pre_s}   # trace figée : secondes avant le déclencheur (0 à 300)",
        f"post_s = {cfg.cattrace.post_s}   # trace figée : secondes après (0 à 120)",
        f"cooldown_s = {cfg.cattrace.cooldown_s}   # une trace figée au plus par période (10 à 3 600 s)",
        f"max_files = {cfg.cattrace.max_files}   # traces figées gardées dans state_dir/traces (1 à 200)",
        f"max_file_kb = {cfg.cattrace.max_file_kb}   # taille d'une trace figée (64 à 16 384 Ko)",
        f"triggers = {_list(cfg.cattrace.triggers)}   # déclencheurs (docs/trace-cat-cahier-des-charges.md § 6)",
        f"commands = {_list(cfg.cattrace.commands)}   # début de commande qui fige (« L RFPOWER »), 10 au plus",
        f"ort_codes = {_list(cfg.cattrace.ort_codes)}   # codes d'erreur qui figent (« ORT-2005 »), 10 au plus",
        "",
        "[remote_console]   # openRemoteTRX Console sur le réseau (HTTPS, comptes opérateurs admin = true) : menu 4.6",
        f"enabled = {str(cfg.remote_console.enabled).lower()}",
        f"account = {_s(cfg.remote_console.account)}   # compte Linux de la console (jamais root) ; vide sous Windows",
        f"port = {cfg.remote_console.port}   # https://<station>:{cfg.remote_console.port}/",
        f"idle_min = {cfg.remote_console.idle_min}   # session fermée après ce temps sans action (minutes)",
        "",
        "[dashboard]   # tableau de bord des signes vitaux, lecture seule (mini écran de la station, téléphone par le VPN)",
        f"enabled = {str(cfg.dashboard.enabled).lower()}",
        f"port = {cfg.dashboard.port}",
        f"listen = {_list(cfg.dashboard.listen)}   # vide = automatique (comme la page de pilotage) ; sinon adresses exactes",
        f"rig_name = {_s(cfg.dashboard.rig_name)}   # nom du poste affiché",
        "",
        "[squelch_cal]   # étalonnage du squelch (menu 2.10) : SQL de Hamlib quand le poste affiche 1 à 9 puis 9+10",
        f"model = {cfg.squelch_cal.model}   # numéro Hamlib du poste étalonné (ignoré si ce n'est plus celui de [rig])",
        f"points = [{', '.join(f'{float(v):.4f}' for v in cfg.squelch_cal.points)}]",
        "",
        "[rig_settings]   # réglages de menu du poste pour le distant (lus à la connexion d'un opérateur)",
        f"mode = {_s(cfg.rig_settings.mode)}   # auto = régler puis remettre comme avant ; ask = demander ; never = jamais",
        "",
        "[freedv]   # FreeDV RADE V1 en réception : décodeurs freedv-ka9q et radae_rx (le mode se choisit depuis la page)",
        f"enabled = {str(cfg.freedv.enabled).lower()}",
        f"ka9q_path = {_s(cfg.freedv.ka9q_path)}   # nom seul = cherché dans le PATH",
        f"radae_rx_path = {_s(cfg.freedv.radae_rx_path)}",
        f"locator = {_s(cfg.freedv.locator)}   # locator de la station (JN18du) : distances de la liste « Activité FreeDV »",
        "",
        *_render_flat("cw", cfg.cw, "manipulation CW depuis l'écran tactile de l'application (docs/exp-cw/cahier-des-charges.md)"),
        *_render_flat("sqlvox", cfg.sqlvox, "banc du squelch vocal (docs/scan-cahier-des-charges.md § 26)"),
        *_render_flat("scan", cfg.scan, "plages du scan ajoutées aux plages fixes : \"Nom: bas-haut\" en kHz (menu 5.9)"),
        *_render_flat("sstv", cfg.sstv, "SSTV en réception (docs/sstv-cahier-des-charges.md)"),
        *_render_flat("digital", cfg.digital, "modes numériques : mode du poste ; vide = fiche technique du poste (menu 5.8)"),
        *_render_flat("ft8", cfg.ft8, "FT8 en réception (docs/ft8-cahier-des-charges.md ; menu 5.8)"),
        "[sdr]   # récepteur SDR en parallèle du TRX (réception seule) : module « sdr » de [modules] run",
        f"enabled = {str(cfg.sdr.enabled).lower()}",
        f"driver = {_s(cfg.sdr.driver)}   # sdrplay (API du fabricant, installée à la main) ou rtlsdr (clé RTL-SDR)",
        f"serial = {_s(cfg.sdr.serial)}   # numéro de série du SDR de cette station (trx-sdr --list)",
        f"core_path = {_s(cfg.sdr.core_path)}   # vide = sdr-core installé avec la station",
        f"sample_rate_hz = {cfg.sdr.sample_rate_hz}   # largeur : SDRplay 2000000 / 6000000 / 8000000 ; RTL-SDR 1024000 / 2048000 / 2400000",
        f"center_hz = {cfg.sdr.center_hz}   # fréquence centrale au démarrage",
        f"antenna = {_s(cfg.sdr.antenna)}   # entrée A ou B (RSP2 ; sans effet sur une clé RTL-SDR)",
        f"lna_state = {cfg.sdr.lna_state}   # 0 = gain maximal (0 à 8)",
        f"gain_reduction_db = {cfg.sdr.gain_reduction_db}   # réduction de gain FI (20 à 59 dB), AGC coupé",
        f"agc = {str(cfg.sdr.agc).lower()}   # AGC de la FI : le SDR règle lui-même la réduction de gain",
        f"audio_port = {cfg.sdr.audio_port}   # son du module vers la passerelle (UDP, 127.0.0.1 seulement)",
        f"fft_size = {cfg.sdr.fft_size}",
        f"bins = {cfg.sdr.bins}   # cases d'une ligne envoyée aux clients",
        f"lines_per_s = {cfg.sdr.lines_per_s}",
        f"max_cpu_pct = {cfg.sdr.max_cpu_pct}   # plafond du module, % d'un cœur : au-delà il se bride lui-même",
        f"max_mem_mb = {cfg.sdr.max_mem_mb}   # plafond de mémoire du module (Mo)",
        f"capture_keep_mb = {cfg.sdr.capture_keep_mb}   # captures de l'analyse sauvegardées : espace au plus (Mo)",
        "",
    ]
    for client in cfg.clients:
        lines += ["[[clients]]", f"id = {_s(client.id)}"]
        if client.password_hash:
            lines.append(f"password_hash = {_s(client.password_hash)}")
        if client.token:
            lines.append(f"token = {_s(client.token)}   # ancien secret en clair : à remplacer")
        if client.role != "operator":
            lines.append(f"role = {_s(client.role)}   # visiteur : réception seule")
        if client.pseudo:
            lines.append(f"pseudo = {_s(client.pseudo)}")
        if client.enabled is not True:
            lines.append("enabled = false")
        if client.expires:
            lines.append(f"expires = {_s(client.expires)}")
        if client.admin is True:
            lines.append("admin = true   # peut ouvrir openRemoteTRX Console sur le réseau")
        lines.append("")
    for b in cfg.bands:
        lines += ["[[bands]]", f"name = {_s(b.name)}", f"low_mhz = {b.low_mhz}",
                  f"high_mhz = {b.high_mhz}", ""]
    return "\n".join(lines).rstrip() + "\n"
