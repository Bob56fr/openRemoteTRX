# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Module « sdr » : processus séparé lancé et surveillé par le superviseur (« sdr » dans [modules] run, [sdr] enabled).

Il lance sdr-core (programme natif, processus enfant), lit ses trames (frames.py) et publie par le bus des modules :
- aux OPÉRATEURS qui affichent la rubrique SDR (scope « sdr_view »), chaque ligne de waterfall :
    {"kind": "sdr_line", "scope": "sdr_view", "c": centre Hz, "s": largeur Hz, "d": cases uint8 en base64, "t": ms,
     "l": niveau du canal écouté en dBFS (seulement pendant l'écoute ; S-SDR de la page, station 0.250.0)}
- aux OPÉRATEURS, l'état (retenu, rejoué à l'ouverture de la rubrique) :
    {"kind": "sdr_state", "retain": "snapshot", "scope": "operators", "state": "starting"|"running"|"error"|"stopped",
     "code": ..., "detail": ..., "serial", "fs", "center", "lna", "gr", "ant", "rate", "bins", "overload", "drops",
     "gaps", "cpu", "restarts", "t", "res_hz" (largeur d'une case de la FFT en Hz, sdr-core 1.5+), "zfft"}
Commandes d'un opérateur (droit client_commands, relayées par la passerelle) : « state », « set » (center_hz, lna, gr,
rate, agc, dfreq_hz, mode, dbw, sql, zoom, zoom_off, fs, ant, nb). Zoom du waterfall (étape 203) : la ligne ne couvre que fs/zoom,
autour de centre + zoom_off ; la fenêtre suit la fréquence écoutée quand celle-ci en sort (zoom_window).
Largeur et antenne depuis la page (étape 204) : `fs` (0 = celle de station.toml, qui reste le PLAFOND posé sur la
station) et `ant` (A ou B, SDRplay seulement ; vide = station.toml) ; un changement relance sdr-core. De la passerelle seulement : « audio » (quelqu'un écoute le SDR) ; le son démodulé
part alors en UDP vers 127.0.0.1:[sdr] audio_port (paquets « ORSA », jeton dérivé du secret du module) ; « load »
(niveau de bridage 0 à 5 décidé par la passerelle, load.py). Le module se bride aussi LUI-MÊME au-delà de
[sdr] max_cpu_pct / max_mem_mb (niveaux 1 à 4) ; le niveau appliqué est le plus haut des deux (5 = sdr-core arrêté). Le module n'a AUCUN droit sur le poste et ne redémarre JAMAIS le service du fabricant (commun à la machine).
VEILLE (étape 380) : la passerelle dit « use » (on / off) selon qu'un opérateur affiche la rubrique SDR ou écoute le SDR ;
sans usage depuis IDLE_S (60 s), sdr-core est arrêté (plus de flux demandé au service du fabricant, qui reste en marche) et
l'état publié devient « idle » ; « use » on (ou « audio ») le relance aussitôt, l'état « starting » porte alors
`waking: true` (la page dit que le réveil prend quelques secondes).
Réglages choisis depuis la page gardés dans state_dir/sdr/last.json (jamais dans station.toml).
CANAUX DE FOND (lot MC2a, docs/canaux-cahier-des-charges.md § 17) : de la passerelle seulement, action « channel »
(op open / close / list) ; chaque canal ouvert est passé à sdr-core (« chan open ID HZ MODE BW AGC ») tant que le module
n'est pas bridé (dès le niveau 1, canaux fermés dans sdr-core, état « suspendu » / « charge ») ; son de chaque canal
(trames de type 5, heure à l'antenne) renvoyé en trames ORS2 (channels/frames.py) par UDP vers 127.0.0.1:[sdr]
audio_port : magie « ORSC », jeton (16), trame. Un canal ouvert empêche la veille. Réception seule.

À la main (essai, sans bus) :  python -m trxstation.sdr.service --config station.toml --once
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import logging.handlers
import os
import sys
import time
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path

from .. import config as cfgmod
from ..errors import codes
from ..errors.emit import emit_event
from ..paths import default_config_path
from ..status import replace_atomic
from .devices import core_path
from .frames import Audio, Chan, FrameError, FrameReader, Iq, Line
from .load import LEVEL_TEXT, TOP, Ladder, sample_rate, waterfall_rate

log = logging.getLogger("trx.sdr")

STATE_EVERY_S = 5.0
STATE_MIN_GAP_S = 1.0          # état publié au plus une fois par seconde (surcharges du CAN en rafale)
RETRY_ABSENT_S = 30.0          # SDR absent / pris, service du fabricant injoignable
RETRY_CONFIG_S = 300.0         # sdr-core introuvable ou réglage refusé
BACKOFF_MIN_S, BACKOFF_MAX_S = 2.0, 60.0
STABLE_RUN_S = 600.0           # 10 min de marche : le compteur de relances repart de zéro
LOSS_REPORT_EVERY_S = 600.0
STOP_GRACE_S = 3.0
IDLE_S = 60.0                  # personne ne regarde ni n'écoute le SDR depuis ce délai : veille, sdr-core arrêté (étape 380)
USE_LEASE_S = 30.0             # « use » de la passerelle valable ce délai (redit toutes les 10 s pendant l'usage)
IDLE_REPUBLISH_S = 5.0         # en veille : état republié (tableau de bord : jamais « module muet »)
PROBE_S = 300.0                # en veille : le SDR de la station est-il toujours là et LIBRE ? (essai AN0, AIS RSSI)
MAX_RATE = 15                  # le bus limite un module à 20 messages par seconde
SET_LIMITS = {"center_hz": (1_000, 2_000_000_000), "lna": (0, 8), "gr": (20, 59), "rate": (1, MAX_RATE)}
SET_BOOLS = ("agc",)           # AGC matériel de la FI
# Démodulation (lot S1b) : fréquence écoutée, mode, largeur du filtre, squelch (dB au-dessus du bruit, 0 = ouvert)
SET_LIMITS.update({"dfreq_hz": (1_000, 2_000_000_000), "dbw": (100, 15_000), "sql": (0, 40)})
# noise blanker de sdr-core 1.6 (étape 544) : 0 = arrêt, 1 léger, 2 moyen, 3 fort ; suspendu par le cœur pendant
# l'analyse du signal (IQ du canal), jamais appliqué aux relevés d'étalonnage
SET_LIMITS["nb"] = (0, 3)
MODES = ("AM", "NFM", "USB", "LSB", "CW")
ZOOMS = (1, 2, 4, 8, 16, 32, 64)   # zoom du waterfall (sdr-core 0.152.0+ : « zoom Z DÉCALAGE ») ; décalage en Hz signé ;
#                                    vrai zoom (sdr-core 1.5, étape 542) : bande décimée puis FFT plus fine (res_hz)
ZOOM_OFF_MAX = 5_000_000       # |zoom_off| au plus (la moitié de 10 MHz) ; borné ensuite à la largeur réelle
ANTENNAS = ("A", "B")          # entrées du RSP2 (une clé RTL-SDR n'en a pas de choix)
# mode A « Mon émission » (lot AN5a, cahier § 8.2) : garde après le passage au gain d'émission, d'après l'étalonnage
TX_GUARD_MS = (50, 2000)       # bornes de la garde lue dans la fiche d'étalonnage (ms)
CHOICE_KEYS = ("mode", "zoom", "zoom_off", "fs", "ant")
DEFAULT_DBW = {"AM": 8000, "NFM": 12500, "USB": 2700, "LSB": 2700, "CW": 500}
AUDIO_MAGIC = b"ORSA"          # paquet de son vers la passerelle : magie, jeton (16), numéro (uint32), 960 int16
AUDIO_TOKEN_BYTES = 16
CAPTURE_PART = 30 * 1024             # octets bruts par morceau du fichier .orxa (base64 : 40 ko, sous 64 ko)
UPLOAD_TTL_S = 600                   # fichier envoyé par morceaux pour une analyse refaite (AN4e) : oublié après 10 min
REDO_MASKS = ("file", "station")     # analyse refaite : gabarits du fichier ou réglés sur la station ([diffusion])
ANALYSIS_MAGIC = b"ORSX"         # résultat de l'analyse du signal vers la passerelle : magie, jeton (16), JSON (lot AN3b)
ANALYSIS_MAX_BYTES = 60000       # un résultat plus gros est abandonné (jamais un datagramme coupé)
CHANNEL_MAGIC = b"ORSC"          # trame ORS2 d'un canal de fond vers la passerelle : magie, jeton (16), trame (lot MC2a)
CHAN_MODES = {"usb": "USB", "lsb": "LSB", "cw": "CW", "am": "AM", "nfm": "NFM"}
CHAN_AGC = {"off": 0, "slow": 1, "on": 2}
CHAN_BW = (100, 15000)
CHAN_MAX = 32                    # = CHAN_MAX de sdr-core (borne de mémoire)
# admission (lot MC2b, cahier des canaux § 18) : canal NOUVEAU refusé si la charge mesurée du module, plus CHAN_COST_PCT
# par canal ouvert depuis la dernière mesure et pour celui-ci, dépasse CHAN_ADMIT de [sdr] max_cpu_pct (sous le seuil
# où le module se bride lui-même) ; mesure de sdr-core 1.8 : environ 2,3 % d'un cœur par canal (i3-N300, 2 MHz)
CHAN_COST_PCT = 3.0
CHAN_ADMIT = 0.8
CHAN_RANGE = 0.95                # = CHAN_RANGE de sdr-core : part de la bande où un canal reste propre
# recalage par une veille (lot MC2c, décision 11) : seulement sans opérateur ni prise exclusive, au plus une fois par
# RETUNE_EVERY_S ; centre mis RETUNE_OFFSET_HZ sous la fréquence du canal (hors de la raie du continu du SDR)
RETUNE_EVERY_S = 10.0
RETUNE_OFFSET_HZ = 100_000
USAGE_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789_:-")
CHAN_ID_MAX = 1_000_000


class SetRefused(ValueError):
    pass


@dataclass
class Settings:
    center_hz: int
    lna: int
    gr: int
    rate: int
    agc: bool = True
    dfreq_hz: int = 0          # 0 = le centre
    mode: str = "USB"
    dbw: int = 2700
    sql: int = 0
    zoom: int = 1              # 1 = toute la largeur
    zoom_off: int = 0          # centre de la fenêtre zoomée par rapport au centre du SDR (Hz)
    fs: int = 0                # largeur choisie depuis la page (0 = station.toml, jamais au-delà)
    ant: str = ""              # antenne choisie depuis la page (vide = station.toml)
    nb: int = 0                # noise blanker (0 = arrêt)


def zoom_window(fs: int, zoom: int, off: int, listen_off: int | None = None) -> int:
    """Décalage de la fenêtre zoomée, borné pour qu'elle reste dans la largeur fs ; listen_off (fréquence écoutée
    moins centre) : si elle sort de la fenêtre (marge 5 %), la fenêtre se recentre sur elle."""
    if zoom <= 1:
        return 0
    span = fs / zoom
    if listen_off is not None and abs(listen_off - off) > span * 0.45:
        off = listen_off
    limit = int(fs / 2 - span / 2)
    return max(-limit, min(limit, int(off)))


def clean_settings(args: dict, current: Settings) -> Settings:
    """Nouveaux réglages demandés par un opérateur ; SetRefused (message en français) si l'un est hors limites."""
    if not isinstance(args, dict) or set(args) - set(SET_LIMITS) - set(SET_BOOLS) - set(CHOICE_KEYS):
        raise SetRefused(f"réglages permis : {', '.join([*SET_LIMITS, *SET_BOOLS, *CHOICE_KEYS])}")
    values = asdict(current)
    for name in SET_BOOLS:
        if name in args:
            if not isinstance(args[name], bool):
                raise SetRefused(f"{name} : true ou false")
            values[name] = args[name]
    if "mode" in args:
        if args["mode"] not in MODES:
            raise SetRefused(f"mode : un de {', '.join(MODES)}")
        values["mode"] = args["mode"]
        if "dbw" not in args:
            values["dbw"] = DEFAULT_DBW[args["mode"]]     # largeur habituelle du nouveau mode
    for name, (lo, hi) in SET_LIMITS.items():
        if name not in args:
            continue
        v = args[name]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi or int(v) != v:
            raise SetRefused(f"{name} : entier de {lo} à {hi}")
        values[name] = int(v)
    if "zoom" in args:
        if isinstance(args["zoom"], bool) or args["zoom"] not in ZOOMS:
            raise SetRefused(f"zoom : un de {', '.join(map(str, ZOOMS))}")
        values["zoom"] = int(args["zoom"])
    if "zoom_off" in args:
        v = args["zoom_off"]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or int(v) != v or abs(v) > ZOOM_OFF_MAX:
            raise SetRefused(f"zoom_off : entier de -{ZOOM_OFF_MAX} à {ZOOM_OFF_MAX}")
        values["zoom_off"] = int(v)
    if "fs" in args:
        v = args["fs"]
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 10_000_000:
            raise SetRefused("fs : largeur en Hz (0 = celle de la station)")
        values["fs"] = v
    if "ant" in args:
        if args["ant"] not in ("", *ANTENNAS):
            raise SetRefused(f"ant : {' ou '.join(ANTENNAS)}")
        values["ant"] = args["ant"]
    return Settings(**values)


def fs_choices(sd: cfgmod.Sdr) -> list[int]:
    """Largeurs que la page peut choisir : celles du pilote, au plus celle de station.toml (plafond de la station)."""
    return [r for r in cfgmod.sdr_rates(sd.driver) if r <= sd.sample_rate_hz]


def base_fs(sd: cfgmod.Sdr, s: Settings) -> int:
    """Largeur demandée (avant bridage) : celle choisie depuis la page si elle est permise, sinon station.toml."""
    return s.fs if s.fs and s.fs in fs_choices(sd) else sd.sample_rate_hz


def antenna(sd: cfgmod.Sdr, s: Settings) -> str:
    return s.ant if s.ant in ANTENNAS and sd.driver == "sdrplay" else sd.antenna


NARROW_FS = 250_000            # fenêtre resserrée pendant l'analyse (SDRplay) : flux à 250 kHz…
NARROW_DECIM = 8               # … décimé par le RSP depuis 2 MHz…
NARROW_BW_KHZ = 300            # … derrière le filtre FI de 300 kHz (fortes stations coupées avant le convertisseur)


def applied_fs(sd: cfgmod.Sdr, s: Settings, level: int, narrow: bool = False) -> int:
    """Largeur réellement appliquée au niveau de bridage donné ; `narrow` : fenêtre resserrée de l'analyse."""
    return NARROW_FS if narrow else sample_rate(base_fs(sd, s), level, low_rate(sd))


def listened(sd: cfgmod.Sdr, s: Settings, fs: int | None = None) -> int:
    """Fréquence écoutée : celle choisie si elle tient dans la largeur du SDR (95 %), sinon le centre."""
    half = (fs or base_fs(sd, s)) * 0.475
    return s.dfreq_hz if s.dfreq_hz and abs(s.dfreq_hz - s.center_hz) <= half else s.center_hz


def audio_token(secret: str) -> bytes:
    """Jeton des paquets de son, dérivé du secret du module (la passerelle le dérive de la même clé)."""
    import hashlib
    import hmac
    return hmac.new(secret.encode("ascii"), b"sdr-audio", hashlib.sha256).digest()[:AUDIO_TOKEN_BYTES]


def low_rate(sd: cfgmod.Sdr) -> int:
    """Échantillonnage le plus bas de ce pilote (niveau 4 du bridage)."""
    return min(cfgmod.sdr_rates(sd.driver))


def core_args(sd: cfgmod.Sdr, s: Settings, level: int = 0, narrow: bool = False) -> list[str]:
    """Arguments de sdr-core ; level = niveau de bridage appliqué (cadence du waterfall, échantillonnage) ; narrow =
    fenêtre resserrée de l'analyse (sdr-core 1.4, SDRplay seulement : filtre FI de 300 kHz, décimation par 8)."""
    narrow = narrow and sd.driver == "sdrplay"
    fs = applied_fs(sd, s, level, narrow)
    bw = NARROW_BW_KHZ if narrow else cfgmod.SDR_RATES.get(fs, 0)
    decim = ["--decim", str(NARROW_DECIM)] if narrow else []     # passé seulement s'il sert (sdr-core 1.3 le refuse)
    # zoom passé seulement s'il sert : un sdr-core plus ancien refuserait l'argument (réglage refusé, code 2)
    zoom = ["--zoom", str(s.zoom), "--zoom-off", str(zoom_window(fs, s.zoom, s.zoom_off))] if s.zoom > 1 else []
    zoom += ["--nb", str(s.nb)] if s.nb else []        # NB passé seulement s'il sert (sdr-core 1.5 le refuserait)
    return [*zoom, "--driver", sd.driver, "--dfreq", str(listened(sd, s, fs)), "--mode", s.mode, "--dbw", str(s.dbw),
            "--sql", str(s.sql), "--serial", sd.serial, "--fs", str(fs), "--bw", str(bw), *decim,
            "--freq", str(s.center_hz), "--lna", str(s.lna), "--gr", str(s.gr), "--ant", antenna(sd, s),
            "--fft", str(sd.fft_size), "--bins", str(sd.bins), "--rate", str(waterfall_rate(s.rate, level)),
            "--agc", str(int(s.agc))]


def line_message(line: Line, now: float) -> dict:
    msg = {"kind": "sdr_line", "scope": "sdr_view", "c": round(line.center_hz), "s": round(line.span_hz),
           "d": base64.b64encode(line.values).decode("ascii"), "t": int(now * 1000)}
    if line.chan_db is not None:                       # S-SDR de la page : niveau du canal écouté (dBFS), écoute seulement
        msg["l"] = round(line.chan_db, 1)
    return msg


def proc_rss_mb(pid: int) -> float | None:
    """Mémoire résidente d'un processus en Mo (Linux, /proc) ; None ailleurs."""
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024.0
    except (OSError, IndexError, ValueError):
        pass
    return None


def proc_cpu_seconds(pid: int) -> float | None:
    """Temps CPU d'un processus (Linux, /proc) ; None ailleurs."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
    except (OSError, IndexError, ValueError, AttributeError):
        return None


class SdrService:
    def __init__(self, sd: cfgmod.Sdr, state_dir: Path, bus=None, *, core: str | None = None,
                 core_prefix: list[str] | None = None, clock=time.time, emit=emit_event,
                 audio_secret: str = "", audio_sink=None, station_masks: list[str] | None = None,
                 station_snr_min_db: int = 20) -> None:
        self.sd, self.bus, self.clock, self.emit = sd, bus, clock, emit
        # gabarits réglés sur la station ([diffusion] analysis_masks) : analyse refaite avec eux (lot AN4e)
        self.station_masks, self.station_snr_min_db = list(station_masks or []), int(station_snr_min_db)
        self.on_iq = self._on_iq                       # IQ du canal (bytes) -> analyse du signal (lot AN3b)
        # analyse du signal (lot AN3b) : demandée par la PASSERELLE pendant une diffusion avec analyse ; en pause
        # pendant toute émission de la station (mode B : l'émission propre n'est pas le sujet)
        self.analysis: dict | None = None
        self._analyser = None
        self._analysis_paused = False
        self._analysis_state: str | None = None
        # mode A (lot AN5a) : émission de la station observée, d'après l'état PTT PUBLIÉ par la passerelle (« tx ») ;
        # le module ne fait que régler SON récepteur (gain et entrée d'émission de l'étalonnage), jamais le poste
        self._tx: dict | None = None           # {"phase": "garde" | "mesure", "since", "ready_at"} pendant une émission
        self._tx_sheet: dict | None = None     # fiche d'étalonnage du montage choisi
        self._calibrated: list[str] | None = None   # montages étalonnés pour CE SDR (relu après un « save »)
        # référence du mode A (lot AN5b) : son ÉCRIT vers le poste, copié par la passerelle (port UDP local publié
        # dans l'état, jeton du son du SDR) ; horodaté avec l'horloge monotone du système, comme l'IQ ici
        self._reference = None
        self._ref_rx = None
        self.ref_clock = time.monotonic
        self.core = core if core is not None else core_path(sd.core_path)
        self.core_prefix = list(core_prefix or [])     # essais : [python, -m, trxstation.devtools.fake_sdr_core]
        self.folder = Path(state_dir) / "sdr"
        self.settings = self._load_settings()
        self.proc: asyncio.subprocess.Process | None = None
        self.restarts = 0
        self.state: dict = {"state": "starting", "code": "", "detail": "", "serial": sd.serial,
                            "fs": sd.sample_rate_hz, "driver": sd.driver, "ant": sd.antenna, "bins": sd.bins, "overload": 0, "overloads": 0, "drops": 0,
                            "gaps": 0, "cpu": None, "restarts": 0}
        self._cpu_mark: tuple[float, float] | None = None
        self._self_cpu_mark: tuple[float, float] | None = None
        # bridage (load.py) : niveau décidé par la passerelle, et le sien au-delà de ses plafonds
        self.gw_level, self.gw_reason = 0, ""
        self.ladder = Ladder(top=TOP - 1, clock=self.clock)       # le module ne se suspend jamais lui-même
        self._applied = 0                      # niveau dont sdr-core a été lancé ou réglé
        self._narrow = False                   # fenêtre resserrée de l'analyse en service (sdr-core relancé)
        self._narrow_refused = False           # sdr-core trop ancien (refuse --decim) : plus redemandé
        self._reload = False                   # sdr-core arrêté exprès (échantillonnage changé) : pas une panne
        self._wake = asyncio.Event()
        self._last_loss = (0, 0)
        self._loss_reported_at = -1e9
        self._stopping = False
        # son démodulé vers la passerelle : demandé par elle (action « audio ») quand un opérateur écoute
        self.audio_on = False
        self._audio_seq = 0
        self._audio_token = audio_token(audio_secret) if audio_secret else b""
        self._audio_sink = audio_sink          # essais : fonction(paquet) ; sinon UDP vers 127.0.0.1:audio_port
        self._udp = None
        # canaux de fond (lot MC2a) : demandés par la passerelle ; `core` = ouvert dans sdr-core en ce moment
        self.channels: dict[int, dict] = {}
        self._chan_unmeasured = 0              # canaux ouverts depuis la dernière mesure du processeur (admission)
        self._chans_in_core = False            # canaux ouverts dans sdr-core en ce moment (ni bridage ni réservation)
        self._reserved_until = 0.0             # SDR pris par une diffusion ou un étalonnage (« use » reserved, MC2c)
        self._last_retune = -1e9
        self._chan_seq: dict[int, int] = {}
        # veille (étape 380) : dernier usage connu ; la station démarre sans client, 60 s de grâce
        self._last_use = clock()
        self._use_until = 0.0                  # « use » on reçu de la passerelle : valable jusqu'à
        self._waking = False                   # relance après une veille (état « starting » avec waking)
        # veille : vérification que le SDR n'est pas pris par un autre programme (lot AN1, cahier § 21), sans l'ouvrir
        self.probe: dict = {"state": "unknown", "holder": "", "t": 0}
        self._last_probe = -1e9
        # étalonnage (lot AN2) : relevé « meas » en cours (trames recueillies, fin attendue)
        self._meas: dict | None = None
        self.calibrating = False
        self._calib_last: dict = {}            # derniers résultats des épreuves (pour « save » sans les renvoyer)
        # capture de l'analyse (sous-mode Y, lot AN4a) : enregistrement, traitement, dernier fichier .orxa
        from . import capture as capmod
        self._rec: capmod.Recorder | None = None
        self._cap_task: asyncio.Task | None = None
        self._cap: dict = {"state": "idle"}
        self._cap_progress = 0
        self._orxa: tuple[str, bytes] | None = None    # (nom, contenu) du dernier fichier
        from .capstore import capture_dir, is_raspberry_pi
        self._cap_mem_only = is_raspberry_pi()          # Raspberry Pi : /dev/shm, jamais sur la carte SD
        self._cap_dir = capture_dir(state_dir, self._cap_mem_only)
        self.wall = time.time                           # heure murale (échéances des captures sauvegardées)
        self._saved: list[dict] = []                    # captures sauvegardées (lot AN4c), relues à chaque changement
        self._saved_cache: tuple[str, bytes] | None = None   # dernière capture sauvegardée lue (téléchargement)
        self._last_purge = -1e18
        self._upload: dict | None = None                # fichier .orxa reçu par morceaux d'un client (lot AN4e)
        self._load_last_capture()

    # ------------------------------------------------------------- réglages gardés
    def _load_settings(self) -> Settings:
        base = Settings(self.sd.center_hz, self.sd.lna_state, self.sd.gain_reduction_db, min(self.sd.lines_per_s, MAX_RATE),
                        self.sd.agc)
        try:
            data = json.loads((self.folder / "last.json").read_text(encoding="utf-8"))
            kept = {k: v for k, v in data.items() if (k in SET_LIMITS or k in SET_BOOLS or k in CHOICE_KEYS)
                    and not (k == "dfreq_hz" and not v)}          # 0 = le centre
            return clean_settings(kept, base)
        except (OSError, ValueError, TypeError, AttributeError):
            return base

    def _save_settings(self) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = self.folder / "last.json.tmp"
            tmp.write_text(json.dumps(asdict(self.settings)), encoding="utf-8")
            os.replace(tmp, self.folder / "last.json")
        except OSError as exc:
            emit_event(codes.ORT_1008, logger=log, fonction="SDR", erreur=str(exc), effet="non gardé au redémarrage")

    # ------------------------------------------------------------- état publié
    def snapshot(self) -> dict:
        s = self.settings
        fs = applied_fs(self.sd, s, self._applied, self._narrow)
        return {**self.state, "ant": antenna(self.sd, s), "fs_max": self.sd.sample_rate_hz,
                "fs_choices": fs_choices(self.sd), "fs_set": base_fs(self.sd, s),
                "ant_choices": list(ANTENNAS) if self.sd.driver == "sdrplay" else [], "center": s.center_hz, "lna": s.lna, "gr": s.gr, "rate": s.rate, "agc": s.agc,
                "zoom": s.zoom, "zoom_off": zoom_window(fs, s.zoom, s.zoom_off), "nb": s.nb,
                "dfreq": listened(self.sd, s, fs), "mode": s.mode, "dbw": s.dbw, "sql": s.sql, "audio": self.demodulating,
                "restarts": self.restarts, "t": int(self.clock()), "fs": fs, "narrow": self._narrow,
                "waking": self._waking and self.state.get("state") == "starting",
                "rate_eff": waterfall_rate(s.rate, self._applied), "load": self._applied,
                "load_gw": self.gw_level, "load_self": self.ladder.level, "load_reason": self.load_reason(),
                "max_cpu_pct": self.sd.max_cpu_pct, "max_mem_mb": self.sd.max_mem_mb, "probe": dict(self.probe),
                "analysis": None if self.analysis is None else {"paused": self._analysis_paused,
                                                                "state": self._analysis_state,
                                                                "mode": self.analysis.get("mode", "B"),
                                                                "montage": self.analysis.get("montage"),
                                                                "tx": None if self._tx is None else self._tx["phase"],
                                                                "ref_port": None if self._ref_rx is None else self._ref_rx.port,
                                                                "ref_frames": 0 if self._reference is None else self._reference.frames},
                "calibrated": self.calibrated_montages(),
                "capture": self.capture_view(),
                "channels": self.channels_view()}

    async def publish_state(self) -> None:
        snap = self.snapshot()
        self.write_status(snap)
        await self._send({"kind": "sdr_state", "retain": "snapshot", "scope": "operators", **snap})

    def write_status(self, snap: dict) -> None:
        """Résumé lu par le tableau de bord (trx-monitor, menu 1.3) : `state_dir/sdr/status.json` (0644, écriture
        atomique, aucun secret). Un échec d'écriture ne gêne jamais le module."""
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = self.folder / "status.json.tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(snap, fh, ensure_ascii=False)
            replace_atomic(tmp, self.folder / "status.json")
            try:
                os.chmod(self.folder / "status.json", 0o644)
            except OSError:
                pass
        except OSError as exc:
            log.debug("état SDR non écrit : %s", exc)

    async def _send(self, message: dict) -> None:
        if self.bus is None or not self.bus.connected.is_set():
            return
        try:
            await self.bus.client_message(**message)
        except Exception as exc:          # cœur occupé, débit dépassé : la ligne suivante suivra
            log.debug("message SDR non publié : %s", exc)

    def _set_state(self, state: str, code: str = "", detail: str = "") -> None:
        self.state.update(state=state, code=code, detail=detail)

    # ------------------------------------------------------------- commandes des opérateurs
    async def on_call(self, data: dict) -> dict:
        from ..modules.client import CallRefused
        action = data.get("action")
        if action == "state":
            return self.snapshot()
        if action == "load":                   # de la PASSERELLE seulement : niveau de bridage (load.py)
            args = data.get("args") or {}
            level = args.get("level")
            if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= TOP:
                raise CallRefused("sdr_invalid", f"load : niveau de 0 à {TOP}")
            self.gw_level, self.gw_reason = level, str(args.get("reason") or "")[:160]
            await self._apply_load()
            return {"load": self.level}
        if action == "use":                    # de la PASSERELLE seulement : rubrique affichée ou écoute (veille)
            args = data.get("args") or {}
            self.note_use(bool(args.get("on")))
            # SDR pris par la passerelle (diffusion, étalonnage : arbitre) : canaux de fond suspendus (lot MC2c, § 9)
            self._reserved_until = self.clock() + USE_LEASE_S if args.get("reserved") is True else 0.0
            await self._sync_chans()
            return {"idle": self.idle_due()}
        if action == "audio":                  # de la PASSERELLE seulement (un client ne peut pas l'envoyer)
            on = bool((data.get("args") or {}).get("on"))
            if on:
                self.note_use(True)
            if on != self.audio_on:
                self.audio_on = on
                await self._write_core([f"audio {int(self.demodulating)}"])
                await self.publish_state()
            return {"audio": self.audio_on}
        if action == "channel":                # de la PASSERELLE seulement : canaux de fond (lot MC2a)
            return await self._channel_action(data.get("args") or {})
        if action == "analyse":                # de la PASSERELLE seulement (absent des actions des clients)
            return await self._analysis_action(data.get("args") or {})
        if action == "capture":                # capture de l'analyse (lot AN4a), relayée par la passerelle
            return await self._capture_action(data.get("args") or {}, str(data.get("client") or ""))
        if action == "set":
            return await self._set(data.get("args") or {}, check_channels=not self.reserved)
        if action == "calibrate":              # de la PASSERELLE seulement (prise « étalonnage » de l'arbitre)
            from . import calib
            try:
                return await self.calibrate(data.get("args") or {})
            except calib.CalibError as exc:
                raise CallRefused("sdr_calib", str(exc)) from None
        raise CallRefused("sdr_invalid", "action inconnue (state, set)")

    # ------------------------------------------------------------- étalonnage (lot AN2)
    async def measure(self, ms: int, schedule: list[tuple[int, str]] | None = None):
        """Relevé « meas » de sdr-core pendant ms millisecondes ; `schedule` : commandes envoyées à t ms du début
        (changements de gain ou d'entrée, repérés par sdr-core à l'échantillon près). Retourne une calib.Capture."""
        from . import calib
        if self.proc is None or self.state.get("state") != "running":
            raise calib.CalibError("SDR arrêté : sdr-core ne tourne pas")
        if self._meas is not None:
            raise calib.CalibError("un relevé est déjà en cours")
        self._meas = {"frames": [], "done": asyncio.get_running_loop().create_future()}
        try:
            await self._write_core([f"meas {int(ms)}"])
            t0 = time.monotonic()
            for at_ms, cmd in sorted(schedule or []):
                wait = at_ms / 1000.0 - (time.monotonic() - t0)
                if wait > 0:
                    await asyncio.sleep(wait)
                await self._write_core([cmd])
            try:
                await asyncio.wait_for(asyncio.shield(self._meas["done"]), ms / 1000.0 + 4.0)
            except asyncio.TimeoutError:
                raise calib.CalibError("relevé sans fin : sdr-core trop ancien (1.1 exigé) ou arrêté") from None
            return calib.collect(self._meas["frames"])
        finally:
            self._meas = None

    async def _wait_running(self, timeout: float = 15.0) -> None:
        from . import calib
        self.note_use(True)
        end = time.monotonic() + timeout
        while self.state.get("state") != "running" or self.proc is None:
            if time.monotonic() > end:
                raise calib.CalibError(f"SDR pas prêt ({self.state.get('state')}) : {self.state.get('detail') or ''}")
            self.note_use(True)
            await asyncio.sleep(0.2)

    def _steps(self, raw) -> list[tuple[str, int, int]]:
        from . import calib
        if not isinstance(raw, list) or not 1 <= len(raw) <= 24:
            raise calib.CalibError("steps : 1 à 24 crans [entrée, LNA, gR]")
        out = []
        for s in raw:
            if not (isinstance(s, list) and len(s) == 3 and s[0] in ANTENNAS and all(
                    isinstance(v, int) and not isinstance(v, bool) for v in s[1:])
                    and 0 <= s[1] <= 9 and 20 <= s[2] <= 59):
                raise calib.CalibError("cran : [\"A\" ou \"B\", LNA 0 à 9, gR 20 à 59]")
            if s[0] == "B" and self.sd.driver != "sdrplay":
                raise calib.CalibError("ce SDR n'a pas d'entrée B")
            out.append((s[0], s[1], s[2]))
        return out

    async def calibrate(self, args: dict) -> dict:
        """Étalonnage, une épreuve à la fois (la passerelle tient la prise « étalonnage » du SDR ; l'émission de
        référence est faite PAR L'OPÉRATEUR) :
        - « levels » {carrier_hz, steps} : niveau de la porteuse, bruit, crête et saturation pour chaque cran ;
        - « delays » {carrier_hz, steps: [cran de départ, autre cran]} : délais gain et entrée à l'échantillon près ;
        - « frequency » {carrier_hz} : écart de la porteuse et ppm ;
        - « noise » {carrier_hz, steps} : bruit du SDR SANS émission pour chaque cran (plancher de mesure, lot AN2c) ;
        - « save » {montage, carrier_hz, power_w, levels, delays, foff_hz} : fiche gardée (calib.save) ;
        - « get » {montage} : fiche gardée pour CE SDR, ou null.
        Le SDR repasse ensuite à ses réglages (AGC, centre, écoute, gain, entrée), même en cas d'erreur."""
        from . import calib
        test = args.get("test")
        folder = self.folder
        if test == "get":
            return {"sheet": calib.load(folder, self.sd.serial, str(args.get("montage") or ""))}
        if test == "save":
            levels = args.get("levels", self._calib_last.get("levels"))
            delay_rows = args.get("delays", self._calib_last.get("delays"))
            if not isinstance(levels, list) or not isinstance(delay_rows, list):
                raise calib.CalibError("save : faire d'abord les épreuves « niveaux » et « délais »")
            power = args.get("power_w")
            sheet = calib.summarize(self.sd.serial, str(args.get("montage") or ""), self._carrier(args),
                                    float(power) if isinstance(power, (int, float)) and not isinstance(power, bool) else None,
                                    [r for r in levels if isinstance(r, dict)][:48],
                                    [r for r in delay_rows if isinstance(r, dict)][:24],
                                    args.get("foff_hz", self._calib_last.get("foff_hz"))
                                    if isinstance(args.get("foff_hz", self._calib_last.get("foff_hz")), (int, float))
                                    else None,
                                    now=self.clock(), quiet=self._calib_last.get("quiet"))
            path = calib.save(folder, sheet)
            self._calibrated = None
            log.info("étalonnage du SDR %s (%s) gardé dans %s", self.sd.serial, sheet["montage"], path)
            return {"sheet": sheet}
        if test not in ("levels", "delays", "frequency", "noise"):
            raise calib.CalibError("test : levels, noise, delays, frequency, save ou get")
        if self.calibrating:
            raise calib.CalibError("un étalonnage est déjà en cours")
        carrier = self._carrier(args)
        steps = self._steps(args.get("steps")) if test != "frequency" else []
        if test == "delays" and len(steps) != 2:
            raise calib.CalibError("delays : deux crans (départ, autre)")
        self.calibrating = True
        try:
            await self._wait_running()
            await self._write_core(["agc 0", f"freq {carrier + 25_000}", f"demod {carrier} AM 6000"])
            await asyncio.sleep(0.3)
            if test == "frequency":
                cap = await self.measure(3000)
                w = calib.whole(cap)
                self._calib_last["foff_hz"] = cap.foff_hz
                return {"test": test, "foff_hz": cap.foff_hz, "ppm": calib.ppm(cap.foff_hz, carrier),
                        "carrier_dbfs": w["carrier_dbfs"], "noise_dbfs": w["noise_dbfs"], "overload": cap.overload}
            if test in ("levels", "noise"):
                rows, ant = [], None
                for a, lna, gr in steps:
                    cmds = ([f"ant {a}"] if a != ant else []) + [f"gain {lna} {gr}"]
                    ant = a
                    await self._write_core(cmds)
                    await asyncio.sleep(0.25)           # AN0 : 61 ms au plus ; marge large
                    cap = await self.measure(300)
                    row = {"ant": a, "lna": lna, "gr": gr, **{k: v for k, v in calib.whole(cap).items() if k != "blocks"},
                           "overload": cap.overload, "gain_db": cap.gain_db, "refused": cap.refused[:2]}
                    row["carrier_ok"] = calib.carrier_ok(row)
                    rows.append(row)
                self._calib_last["levels" if test == "levels" else "quiet"] = rows
                return {"test": test, "levels": rows,
                        "missing": sum(1 for r in rows if not r["carrier_ok"]) if test == "levels" else 0}
            (a0, l0, g0), (a1, l1, g1) = steps
            await self._write_core([f"ant {a0}", f"gain {l0} {g0}"])
            await asyncio.sleep(0.3)
            other_ant = "B" if a0 == "A" else "A"
            schedule = [(500, f"gain {l1} {g1}"), (1100, f"gain {l0} {g0}")]
            if self.sd.driver == "sdrplay":
                schedule += [(1700, f"ant {other_ant}"), (2300, f"ant {a0}")]
            cap = await self.measure(2900, schedule)
            rows = calib.delays(cap)
            self._calib_last["delays"] = rows
            return {"test": test, "delays": rows, "refused": cap.refused[:2]}
        finally:
            self.calibrating = False
            s = self.settings
            fs = applied_fs(self.sd, s, self._applied, self._narrow)
            await self._write_core([f"agc {int(s.agc)}", f"freq {s.center_hz}",
                                    f"demod {listened(self.sd, s, fs)} {s.mode} {s.dbw}", f"gain {s.lna} {s.gr}"]
                                   + ([f"ant {antenna(self.sd, s)}"] if self.sd.driver == "sdrplay" else []))

    def _carrier(self, args: dict) -> int:
        from . import calib
        v = args.get("carrier_hz")
        if isinstance(v, bool) or not isinstance(v, int) or not 100_000 <= v <= 1_999_000_000:
            raise calib.CalibError("carrier_hz : fréquence de la porteuse de référence en Hz")
        return v

    # ------------------------------------------------------------- veille
    async def _set(self, args: dict, check_channels: bool) -> dict:
        """Réglages du SDR (action « set ») ; `check_channels` : refus d'un déplacement qui ferait sortir des canaux de
        fond EN SERVICE de la bande (opérateur, suivi du TRX ; jamais pendant une prise exclusive)."""
        from ..modules.client import CallRefused
        try:
            new = clean_settings(args, self.settings)
        except SetRefused as exc:
            raise CallRefused("sdr_invalid", str(exc)) from None
        if args.get("fs") and args["fs"] not in fs_choices(self.sd):
            raise CallRefused("sdr_invalid", "largeur permise : " + ", ".join(f"{r / 1e6:g} MHz" for r in fs_choices(self.sd))
                              + " (la plus grande se règle sur la station, menu 2.4)")
        if args.get("ant") and self.sd.driver != "sdrplay":
            raise CallRefused("sdr_invalid", "ce SDR n'a pas de choix d'antenne")
        fs = applied_fs(self.sd, new, self._applied, self._narrow)
        if check_channels:                             # lot MC2c (cahier des canaux § 8.1) : canaux en service gardés
            out = self.channels_left_out(new.center_hz, fs)
            if out:
                raise CallRefused("sdr_channels", ", ".join(out))
        if "dfreq_hz" in args and listened(self.sd, new, fs) != new.dfreq_hz:
            raise CallRefused("sdr_invalid", "fréquence écoutée hors de la largeur du SDR : déplacer le centre")
        # fenêtre zoomée : recentrée sur l'écoute si le zoom change (sans décalage demandé) ou si l'écoute en sort
        listen_off = listened(self.sd, new, fs) - new.center_hz
        if "zoom" in args and "zoom_off" not in args:
            new.zoom_off = listen_off
        new.zoom_off = zoom_window(fs, new.zoom, new.zoom_off, None if "zoom_off" in args else listen_off)
        old, self.settings = self.settings, new
        if self.analysis is not None:
            self._new_analyser()                   # fréquence ou mode changés : mesures repartent de zéro
            if (listened(self.sd, old, applied_fs(self.sd, old, self._applied, self._narrow)), old.mode) \
                    != (listened(self.sd, new, fs), new.mode):
                self._capture_end("reglage")       # capture coupée à cet instant (cahier § 11)
        if (base_fs(self.sd, old), antenna(self.sd, old)) != (base_fs(self.sd, new), antenna(self.sd, new)):
            await self._restart_core()             # largeur ou antenne : seulement au lancement de sdr-core
        else:
            await self._command_core(old, new)
        self._save_settings()
        await self.publish_state()
        return self.snapshot()

    # ------------------------------------------------------------- canaux de fond (lot MC2a)
    def channels_view(self) -> list[dict]:
        out = []
        for n, c in sorted(self.channels.items()):
            state, reason = c["state"], c["reason"]
            if self.reserved:
                state, reason = "suspendu", "source_reservee"
            elif self._applied > 0:
                state, reason = "suspendu", "charge"
            elif self.state.get("state") != "running":
                state, reason = "suspendu", "source_absente"
            out.append({"id": n, "freq_hz": c["freq_hz"], "mode": c["mode"], "bw_hz": c["bw_hz"], "agc": c["agc"],
                        "usage": c["usage"], "retune": c["retune"], "state": state, "reason": reason,
                        "frames": c["frames"]})
        return out

    async def _channel_action(self, args: dict) -> dict:
        from ..modules.client import CallRefused
        op = args.get("op")
        if op == "list":
            return {"channels": self.channels_view()}
        n = args.get("id")
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= CHAN_ID_MAX:
            raise CallRefused("sdr_invalid", f"channel : id de 1 à {CHAN_ID_MAX}")
        if op == "close":
            if self.channels.pop(n, None) is not None:
                self._chan_seq.pop(n, None)
                if self._chans_in_core:
                    await self._write_core([f"chan close {n}"])
            return {"channels": self.channels_view()}
        if op != "open":
            raise CallRefused("sdr_invalid", "channel : op open, close ou list")
        freq, mode, bw, agc = args.get("freq_hz"), args.get("mode"), args.get("bw_hz"), args.get("agc", "slow")
        if isinstance(freq, bool) or not isinstance(freq, int) or not 0 < freq < 2_000_000_000:
            raise CallRefused("sdr_invalid", "channel : freq_hz entier en Hz")
        if mode not in CHAN_MODES:
            raise CallRefused("sdr_invalid", "channel : mode " + ", ".join(CHAN_MODES))
        if isinstance(bw, bool) or not isinstance(bw, int) or not CHAN_BW[0] <= bw <= CHAN_BW[1]:
            raise CallRefused("sdr_invalid", f"channel : bw_hz de {CHAN_BW[0]} à {CHAN_BW[1]}")
        if agc not in CHAN_AGC:
            raise CallRefused("sdr_invalid", "channel : agc " + ", ".join(CHAN_AGC))
        usage, retune = args.get("usage", ""), args.get("retune", False)
        if not isinstance(usage, str) or len(usage) > 32 or not set(usage) <= USAGE_CHARS:
            raise CallRefused("sdr_invalid", "channel : usage (32 caractères a-z 0-9 _ : - au plus)")
        if not isinstance(retune, bool):
            raise CallRefused("sdr_invalid", "channel : retune true ou false")
        if n not in self.channels and len(self.channels) >= CHAN_MAX:
            raise CallRefused("sdr_invalid", f"channel : {CHAN_MAX} canaux au plus")
        if n not in self.channels:
            refusal = self.admission()
            if refusal:
                raise CallRefused("sdr_load", refusal)
            self._chan_unmeasured += 1
        self.channels[n] = {"freq_hz": freq, "mode": mode, "bw_hz": bw, "agc": agc, "usage": usage, "retune": retune,
                            "state": "ouvert", "reason": "", "frames": 0}
        self._chan_seq.pop(n, None)
        self._wake.set()                               # sdr-core en veille : relancé
        if self._chans_in_core:
            await self._write_core([self._chan_line(n)])
        else:
            await self._sync_chans()
        return {"channels": self.channels_view()}

    def admission(self) -> str:
        """Vide si un canal de plus tient sous CHAN_ADMIT x [sdr] max_cpu_pct, sinon la raison du refus."""
        cpu = self.state.get("cpu_total")
        if not isinstance(cpu, (int, float)) or isinstance(cpu, bool):
            return ""                                  # pas encore mesuré : admis (le bridage veille de toute façon)
        need = cpu + CHAN_COST_PCT * (self._chan_unmeasured + 1)
        limit = CHAN_ADMIT * self.sd.max_cpu_pct
        return "" if need <= limit else f"processeur à {cpu:.0f} %, un canal de plus dépasserait {limit:.0f} %"

    def _chan_line(self, n: int) -> str:
        c = self.channels[n]
        return f"chan open {n} {c['freq_hz']} {CHAN_MODES[c['mode']]} {c['bw_hz']} {CHAN_AGC[c['agc']]}"

    @property
    def reserved(self) -> bool:
        """Prise exclusive du SDR (lot MC2c, cahier des canaux § 9) : analyse du signal, étalonnage, ou SDR pris par
        la passerelle (diffusion, étalonnage de l'arbitre). Les canaux de fond sont alors suspendus (`source_reservee`)
        et le déplacement du centre n'est plus gardé."""
        return self.analysis is not None or self.calibrating or self.clock() < self._reserved_until

    def operator_present(self) -> bool:
        """Un opérateur affiche ou écoute le SDR (bail « use » de la passerelle) : aucune veille ne le recale."""
        return self.audio_on or self.clock() < self._use_until

    def channels_left_out(self, center: int, fs: int) -> list[str]:
        """Canaux de fond EN SERVICE qui sortiraient de la bande centre ± fs/2 × CHAN_RANGE : « usage x,xxx MHz »."""
        out = []
        for c in self.channels_view():
            if c["state"] == "actif" and abs(c["freq_hz"] - center) > fs / 2 * CHAN_RANGE:
                out.append(f"{c['usage'] or 'canal'} {c['freq_hz'] / 1e6:.3f} MHz")
        return out

    async def _sync_chans(self) -> None:
        """Canaux de fond ouverts dans sdr-core si et seulement si sdr-core tourne, sans bridage ni prise exclusive."""
        want = bool(self.channels) and self._applied == 0 and not self.reserved \
            and self.proc is not None and self.state.get("state") == "running"
        if want == self._chans_in_core:
            return
        lines = [self._chan_line(n) if want else f"chan close {n}" for n in sorted(self.channels)]
        self._chans_in_core = want
        await self._write_core(lines)

    async def _veille_retune(self) -> None:
        """Décision 11 : sans opérateur ni prise exclusive, le plus ancien canal qui le demande (`retune`) recale le
        centre du SDR s'il est hors de sa bande ; les autres canaux qui n'y tiennent plus attendent (hors_plage)."""
        if self.reserved or self.operator_present() or self._applied > 0 or self.state.get("state") != "running":
            return
        asked = sorted(n for n, c in self.channels.items() if c["retune"])
        now = self.clock()
        if not asked or now - self._last_retune < RETUNE_EVERY_S:
            return
        c = self.channels[asked[0]]
        fs = applied_fs(self.sd, self.settings, self._applied, self._narrow)
        if abs(c["freq_hz"] - self.settings.center_hz) <= fs / 2 * CHAN_RANGE:
            return
        half = fs / 2 * CHAN_RANGE
        center = c["freq_hz"] - RETUNE_OFFSET_HZ if RETUNE_OFFSET_HZ + c["bw_hz"] < half else c["freq_hz"]
        self._last_retune = now
        log.info("SDR recalé par la veille %s sur %.3f MHz (personne ne l'utilise)", c["usage"] or "?", c["freq_hz"] / 1e6)
        try:
            await self._set({"center_hz": int(center), "dfreq_hz": int(c["freq_hz"])}, check_channels=False)
        except Exception as exc:                       # noqa: BLE001 : réglage refusé (hors limites) : rien d'autre
            log.info("recalage du SDR par la veille refusé : %s", exc)

    def _on_chan_event(self, ev: dict) -> None:
        c = self.channels.get(ev.get("id")) if isinstance(ev.get("id"), int) else None
        if c is None:
            return
        state = ev.get("state")
        if state in ("ouvert", "actif"):
            c["state"], c["reason"] = "actif", ""
        elif state == "suspendu":
            c["state"], c["reason"] = "suspendu", str(ev.get("reason") or "")[:40]
        elif state == "refuse":
            c["state"], c["reason"] = "suspendu", "charge"     # sdr-core plein : le bus le dira (admission : MC2b)

    def _send_chan(self, ch: Chan) -> None:
        """20 ms d'un canal de fond vers la passerelle, en trame ORS2 ; perdue sans dommage si elle ne l'attend pas."""
        c = self.channels.get(ch.id)
        if c is None or not self._audio_token or not self._chans_in_core:
            return
        from ..channels import frames as ors2
        c["frames"] += 1
        seq = self._chan_seq[ch.id] = (self._chan_seq.get(ch.id, 0) + 1) & 0xFFFFFFFF
        flags = ch.flags & (ors2.FLAG_GAP | ors2.FLAG_OVERLOAD | ors2.FLAG_CLIP | ors2.FLAG_RESUMED)
        data = ors2.encode(ors2.Frame(channel=f"sdr:{ch.id}", seq=seq, sample_index=ch.index, utc_ns=ch.utc_ns,
                                      rate=48000, format="pcm16", freq_hz=int(round(ch.freq_hz)) or None,
                                      mode=c["mode"], bw_hz=c["bw_hz"], flags=flags, samples=ch.pcm))
        self._send_packet(CHANNEL_MAGIC + self._audio_token + data)

    def _send_packet(self, packet: bytes) -> None:
        if self._audio_sink is not None:
            self._audio_sink(packet)
            return
        try:
            if self._udp is None:
                import socket
                self._udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self._udp.setblocking(False)
            self._udp.sendto(packet, ("127.0.0.1", self.sd.audio_port))
        except OSError:
            pass

    def note_use(self, on: bool) -> None:
        now = self.clock()
        self._last_use = now
        self._use_until = now + USE_LEASE_S if on else 0.0
        if on:
            self._wake.set()

    def idle_due(self) -> bool:
        """Personne n'affiche ni n'écoute le SDR depuis IDLE_S : sdr-core peut s'arrêter."""
        now = self.clock()
        if self.audio_on or now < self._use_until or self.channels:
            self._last_use = now
            return False
        return now - self._last_use >= IDLE_S

    # ------------------------------------------------------------- bridage
    @property
    def level(self) -> int:
        return max(self.gw_level, self.ladder.level)

    @property
    def demodulating(self) -> bool:
        """sdr-core démodule : quelqu'un écoute et aucun bridage (dès le niveau 1, plus de son du SDR)."""
        return self.audio_on and self._applied == 0

    def load_reason(self) -> str:
        if not self.level:
            return ""
        if self.gw_level >= self.ladder.level:
            return "station chargée : " + (self.gw_reason or "décision de la passerelle")
        return "module au-delà de ses plafonds : " + (self.ladder.reason or "?")

    async def _apply_load(self) -> None:
        """Applique le niveau courant : cadence du waterfall, échantillonnage (relance de sdr-core), suspension."""
        old, new = self._applied, self.level
        if old == new:
            await self.publish_state()
            return
        self._applied = new
        log.info("bridage du module : niveau %d (%s)%s", new, LEVEL_TEXT[new],
                 f", {self.load_reason()}" if new else "")
        fs_changed = (applied_fs(self.sd, self.settings, old, self._narrow)
                      != applied_fs(self.sd, self.settings, new, self._narrow))
        if new >= TOP or old >= TOP or fs_changed:
            await self._restart_core()
        else:
            lines = []
            if waterfall_rate(self.settings.rate, old) != waterfall_rate(self.settings.rate, new):
                lines.append(f"rate {waterfall_rate(self.settings.rate, new)}")
            if self.audio_on and (old == 0) != (new == 0):
                lines.append(f"audio {int(self.demodulating)}")
            await self._write_core(lines)
            await self._sync_chans()
        await self.publish_state()

    async def _restart_core(self) -> None:
        """Arrêt VOULU de sdr-core (nouvelle largeur, antenne, bridage) : relancé aussitôt, pas compté comme une panne."""
        if self.proc is not None and self.proc.returncode is None:
            self._reload = True
            await self._write_core(["quit"])            # la boucle de lecture voit la fin et relance (ou suspend)
        self._wake.set()

    def _self_measure(self) -> bool:
        """Processeur et mémoire du module (sdr-core + module) ; échelle propre au-delà des plafonds. Vrai si le
        niveau propre change."""
        core_cpu = self.state.get("cpu")
        mine = self._self_cpu()
        cpu = None if core_cpu is None and mine is None else round((core_cpu or 0) + (mine or 0), 1)
        mems = [m for m in (proc_rss_mb(os.getpid()), proc_rss_mb(self.proc.pid) if self.proc else None) if m is not None]
        mem = round(sum(mems), 1) if mems else None
        self.state["cpu_total"], self.state["mem_mb"] = cpu, mem
        self._chan_unmeasured = 0
        over = ""
        if cpu is not None and cpu > self.sd.max_cpu_pct:
            over = f"processeur à {cpu:.0f} % (plafond {self.sd.max_cpu_pct} %)"
        elif mem is not None and mem > self.sd.max_mem_mb:
            over = f"mémoire à {mem:.0f} Mo (plafond {self.sd.max_mem_mb} Mo)"
        green = ((cpu is None or cpu <= 0.7 * self.sd.max_cpu_pct) and (mem is None or mem <= 0.9 * self.sd.max_mem_mb))
        before = self.ladder.level
        changed = self.ladder.step(over, green)
        if changed and self.ladder.level > before:
            self.emit(codes.ORT_6008, logger=log, niveau=self.ladder.level, effet=LEVEL_TEXT[self.ladder.level],
                      cause=self.ladder.reason)
        return changed

    def _self_cpu(self) -> float | None:
        cpu, now = proc_cpu_seconds(os.getpid()), time.monotonic()
        if cpu is None:
            return None
        mark, self._self_cpu_mark = self._self_cpu_mark, (cpu, now)
        if mark is None or now <= mark[1]:
            return None
        return round(100.0 * (cpu - mark[0]) / (now - mark[1]), 1)

    async def _command_core(self, old: Settings, new: Settings) -> None:
        lines = []
        if new.center_hz != old.center_hz:
            lines.append(f"freq {new.center_hz}")
        if (new.lna, new.gr) != (old.lna, old.gr):
            lines.append(f"gain {new.lna} {new.gr}")
        if waterfall_rate(new.rate, self._applied) != waterfall_rate(old.rate, self._applied):
            lines.append(f"rate {waterfall_rate(new.rate, self._applied)}")
        if new.agc != old.agc:
            lines.append(f"agc {int(new.agc)}")
        fs = applied_fs(self.sd, new, self._applied, self._narrow)
        if (listened(self.sd, new, fs), new.mode, new.dbw) != (listened(self.sd, old, fs), old.mode, old.dbw):
            lines.append(f"demod {listened(self.sd, new, fs)} {new.mode} {new.dbw}")
        if new.sql != old.sql:
            lines.append(f"sql {new.sql}")
        if new.nb != old.nb:
            lines.append(f"nb {new.nb}")
        if (new.zoom, zoom_window(fs, new.zoom, new.zoom_off)) != (old.zoom, zoom_window(fs, old.zoom, old.zoom_off)):
            lines.append(f"zoom {new.zoom} {zoom_window(fs, new.zoom, new.zoom_off)}")
        await self._write_core(lines)

    async def _write_core(self, lines: list[str]) -> None:
        proc = self.proc
        if not lines or proc is None or proc.stdin is None or proc.returncode is not None:
            return                         # pris en compte au prochain lancement
        try:
            proc.stdin.write(("\n".join(lines) + "\n").encode("ascii"))
            await proc.stdin.drain()
        except (ConnectionError, OSError) as exc:
            log.info("réglage non transmis à sdr-core (%s) : son arrêt est signalé par ORT-6004", exc)

    # ------------------------------------------------------------- cœur natif
    async def run_core_once(self) -> tuple[int | None, dict | None]:
        """Lance sdr-core et lit ses trames jusqu'à son arrêt : (code de sortie, dernière erreur annoncée)."""
        self._set_state("starting")
        await self.publish_state()
        self._applied = self.level
        self.proc = await asyncio.create_subprocess_exec(
            *(self.core_prefix or [self.core]), *core_args(self.sd, self.settings, self._applied, self._narrow), stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        err_task = asyncio.ensure_future(self._drain_stderr(self.proc))     # un tube jamais lu bloque l'enfant
        reader, error = FrameReader(), None
        last_state, dirty = 0.0, False
        try:
            while True:
                chunk = await self.proc.stdout.read(65536)
                if not chunk:
                    break
                try:
                    frames = reader.feed(chunk)
                except FrameError as exc:
                    log.info("flux de sdr-core illisible (%s) : arrêté, relance signalée par ORT-6004", exc)
                    self.proc.kill()
                    break
                for frame in frames:
                    if isinstance(frame, Line):
                        await self._send(line_message(frame, self.clock()))
                        continue
                    if isinstance(frame, Audio):
                        self._send_audio(frame.pcm)
                        continue
                    if isinstance(frame, Chan):              # canal de fond (lot MC2a) : trame ORS2 vers la passerelle
                        self._send_chan(frame)
                        continue
                    if isinstance(frame, Iq):                # IQ du canal (analyse du signal, lot AN3) : à l'analyse seulement
                        if self.on_iq is not None:
                            self.on_iq(frame.data)
                        continue
                    kind = frame.get("t")
                    if self._meas is not None and (kind in ("meas", "meas_end") or (
                            kind == "event" and frame.get("name") in ("mark", "refused", "ant", "overload"))):
                        self._meas["frames"].append(frame)
                        if kind == "meas_end" and not self._meas["done"].done():
                            self._meas["done"].set_result(True)
                    if kind == "started":
                        self._set_state("running")
                        self.state["decim"] = frame.get("decim", 1)     # sdr-core 1.4 : décimation du RSP en service
                        self._waking = False
                        if self.demodulating:
                            await self._write_core(["audio 1"])     # cœur relancé pendant une écoute
                        self._chans_in_core = False             # cœur relancé : aucun canal ouvert chez lui
                        await self._sync_chans()                # canaux de fond redemandés (sauf bridage, réservation)
                        if self.analysis is not None:
                            self._capture_end("sdr")               # trou dans l'IQ : capture finie à cet instant
                            self._new_analyser()
                            await self._write_core(["iq 1"])        # cœur relancé pendant une analyse
                            if self._tx is not None:               # mode A, pendant une émission : gain d'émission
                                await self._tx_apply()
                        log.info("SDR %s ouvert (API %s)", frame.get("serial"), frame.get("api"))
                        await self.publish_state()
                    elif kind == "status":
                        self._on_status(frame)
                        if self._self_measure():
                            await self._apply_load()
                        await self._sync_chans()                # prise exclusive commencée ou finie (lot MC2c)
                        await self._veille_retune()
                    elif kind == "event" and frame.get("name") == "overload":
                        on = int(bool(frame.get("on")))
                        if on and not self.state["overload"]:
                            self.state["overloads"] = self.state.get("overloads", 0) + 1
                        dirty = dirty or on != self.state["overload"]
                        self.state["overload"] = on
                        if self._analyser is not None:
                            self._analyser.feed_status(overload=bool(on))
                        if self._rec is not None:
                            self._rec.note_status(bool(on), int(self.state.get("gaps") or 0))
                    elif kind == "event" and frame.get("name") == "chan":
                        self._on_chan_event(frame)
                        dirty = True
                    elif kind == "event" and frame.get("name") == "squelch":
                        self.state["sql_open"] = int(bool(frame.get("open")))
                        dirty = True
                    elif kind == "error":
                        error = frame
                if self.idle_due():                       # plus personne : veille (arrêt voulu, pas une panne)
                    log.info("SDR en veille : personne ne l'affiche ni ne l'écoute depuis %.0f s", IDLE_S)
                    self._reload = True
                    await self._stop_core()
                    break
                # une surcharge du CAN peut basculer des dizaines de fois par seconde : état publié au plus 1 fois/s
                now = self.clock()
                every = STATE_MIN_GAP_S if self._cap.get("state") in ("recording", "processing") else STATE_EVERY_S
                if now - last_state >= every or (dirty and now - last_state >= STATE_MIN_GAP_S):
                    last_state, dirty = now, False
                    await self.publish_state()
        finally:
            if self.proc.returncode is None:
                await self._stop_core()
            rc = await self.proc.wait()
            err_task.cancel()
            self.proc = None
        return rc, error

    def _on_status(self, st: dict) -> None:
        for key in ("overload", "drops", "gaps", "sql_open"):
            if isinstance(st.get(key), int):
                self.state[key] = st[key]
        pct = st.get("nb_pct")                                 # NB : part des échantillons effacés (%), sdr-core 1.6
        self.state["nb_pct"] = pct if isinstance(pct, (int, float)) and not isinstance(pct, bool) and pct >= 0 else None
        self.state["nb_held"] = bool(st.get("nb") == 0 and self.settings.nb) if isinstance(st.get("nb"), int) else False
        for key in ("res_hz", "zfft"):                         # résolution réelle du waterfall (sdr-core 1.5, vrai zoom)
            v = st.get(key)
            self.state[key] = v if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None
        for key in ("chan_db", "noise_db"):                    # puissance du canal écouté et bruit estimé (dBFS)
            v = st.get(key)
            self.state[key] = v if isinstance(v, (int, float)) and v > -190 else None
        gr_now, gain = st.get("gr_now"), st.get("gain_db")      # gain réellement appliqué (AGC de la FI)
        self.state["gr_now"] = gr_now if isinstance(gr_now, int) and gr_now >= 0 else None
        self.state["gain_db"] = gain if isinstance(gain, (int, float)) and gain else None
        self.state["cpu"] = self._core_cpu()
        loss = (self.state["drops"], self.state["gaps"])
        now = self.clock()
        if loss != self._last_loss and loss > self._last_loss and now - self._loss_reported_at >= LOSS_REPORT_EVERY_S:
            self._loss_reported_at = now
            self.emit(codes.ORT_6005, logger=log, perdus=loss[0], trous=loss[1])
        self._last_loss = loss
        if self._analyser is not None:
            self._analyser.feed_status(overload=bool(self.state["overload"]), gaps=int(self.state["gaps"]))
        if self._rec is not None:
            self._rec.note_status(bool(self.state["overload"]), int(self.state["gaps"]))

    # ------------------------------------------------------------- analyse du signal (lot AN3b)
    async def _analysis_action(self, args: dict) -> dict:
        from ..modules.client import CallRefused
        from . import masks as masksmod
        if "pause" in args:
            pause = args["pause"]
            if not isinstance(pause, bool):
                raise CallRefused("sdr_invalid", "analyse : pause = true ou false")
            if pause != self._analysis_paused:
                self._analysis_paused = pause
                if self.analysis is not None:
                    if pause:
                        self._capture_end("emission")          # mode B : l'émission de la station n'est pas le sujet
                        self._send_analysis({"t": None, "state": "transition", "marks": [], "events": []})
                    else:
                        self._new_analyser()           # retour en réception : crête et états repartent de zéro
        if "on" in args:
            on = args["on"]
            if not isinstance(on, bool):
                raise CallRefused("sdr_invalid", "analyse : on = true ou false")
            if on:
                known = masksmod.load_all()
                ids = args.get("masks", [])
                snr = args.get("snr_min_db", 20)
                if (not isinstance(ids, list) or len(ids) > 20 or any(not isinstance(m, str) or m not in known for m in ids)
                        or isinstance(snr, bool) or not isinstance(snr, int) or not 10 <= snr <= 40):
                    raise CallRefused("sdr_invalid", "analyse : gabarits connus et seuil de 10 à 40 dB")
                narrow = args.get("narrow", False)
                if not isinstance(narrow, bool):
                    raise CallRefused("sdr_invalid", "analyse : narrow = true ou false")
                narrow = narrow and self.sd.driver == "sdrplay" and not self._narrow_refused
                mode, montage = args.get("mode", "B"), args.get("montage")
                if mode not in ("A", "B"):
                    raise CallRefused("sdr_invalid", "analyse : mode A ou B")
                sheet = None
                if mode == "A":
                    sheet = self.tx_sheet(montage)
                    if sheet is None:
                        raise CallRefused("analyse_not_calibrated",
                                          "mode A : montage non étalonné pour ce SDR (étalonnage à faire ou périmé)")
                wanted = {"masks": ids, "snr_min_db": snr, "mode": mode, "montage": montage if mode == "A" else None}
                fresh = self.analysis != wanted
                if fresh and self._tx is not None:     # mode ou montage changés pendant une émission : réception
                    await self._tx_end(quiet=True)
                self.analysis, self._tx_sheet = wanted, sheet
                self.note_use(True)
                if mode == "A":
                    self._ref_open()
                else:
                    self._ref_close()
                if narrow != self._narrow:             # fenêtre resserrée : sdr-core relancé ; « iq 1 » au redémarrage
                    self._narrow = narrow
                    self._analyser = None
                    await self._restart_core()
                elif fresh or self._analyser is None:
                    self._new_analyser()
                    await self._write_core(["iq 1"])
            elif self.analysis is not None:
                self._capture_end("analyse")
                if self._tx is not None:               # fin de l'analyse pendant une émission : réglages de réception
                    await self._tx_end(quiet=True)
                self.analysis, self._analyser, self._analysis_paused = None, None, False
                self._tx_sheet = None
                self._analysis_state = None
                self._ref_close()
                if self._narrow:                       # fin de l'analyse : retour à la pleine largeur
                    self._narrow = False
                    await self._restart_core()
                else:
                    await self._write_core(["iq 0"])
        if "tx" in args:
            tx = args["tx"]
            if not isinstance(tx, bool):
                raise CallRefused("sdr_invalid", "analyse : tx = true ou false")
            if self.analysis is not None and self.analysis.get("mode") == "A":
                if tx and self._tx is None:
                    await self._tx_begin()
                elif not tx and self._tx is not None:
                    await self._tx_end()
        return {"analysis": self.analysis is not None, "paused": self._analysis_paused, "state": self._analysis_state,
                "tx": None if self._tx is None else self._tx["phase"]}

    # ------------------------------------------------------------- mode A « Mon émission » (lot AN5a)
    def calibrated_montages(self) -> list[str]:
        """Montages dont la fiche d'étalonnage de CE SDR permet le mode A (gain d'émission choisi)."""
        if self._calibrated is None:
            from . import calib
            self._calibrated = [m for m in calib.MONTAGES if self.tx_sheet(m) is not None]
        return list(self._calibrated)

    def tx_sheet(self, montage) -> dict | None:
        """Fiche d'étalonnage du montage pour CE SDR, si elle donne un gain d'émission utilisable ; sinon None."""
        from . import calib
        return calib.tx_sheet(self.folder, self.sd.serial, montage, has_b=self.sd.driver == "sdrplay")

    def _tx_guard_s(self) -> float:
        g = (self._tx_sheet or {}).get("guard_ms")
        if isinstance(g, bool) or not isinstance(g, (int, float)):
            g = 150
        return min(max(float(g), TX_GUARD_MS[0]), TX_GUARD_MS[1]) / 1000.0

    async def _tx_apply(self) -> None:
        """Gain et entrée d'émission de l'étalonnage, AGC coupée ; garde (re)commencée : rien n'est mesuré avant."""
        g = (self._tx_sheet or {}).get("tx_gain") or {}
        now = self.clock()
        self._tx = {"phase": "garde", "since": (self._tx or {}).get("since", now), "ready_at": now + self._tx_guard_s()}
        self._analyser = None
        cmds = ["agc 0"]
        if self.sd.driver == "sdrplay" and g.get("ant") in ANTENNAS:
            cmds.append(f"ant {g['ant']}")
        cmds.append(f"gain {int(g.get('lna', self.settings.lna))} {int(g.get('gr', self.settings.gr))}")
        await self._write_core(cmds)

    async def _tx_begin(self) -> None:
        """La passerelle publie une émission : récepteur réglé pour elle, analyse en transition pendant la garde."""
        self._tx = None
        await self._tx_apply()
        self._send_analysis({"t": None, "state": "transition", "marks": [], "events": []})
        await self.publish_state()

    async def _tx_end(self, quiet: bool = False) -> None:
        """Retour en réception publié : réglages de réception rendus ; l'analyse attend la prochaine émission.
        Une émission finie pendant la garde n'a rien mesuré : « trop courte »."""
        t, self._tx = self._tx, None
        too_short = t is not None and t["phase"] == "garde"
        if self._rec is not None and self._rec.seconds > 0:   # capture armée en réception et rien reçu : elle attend encore
            self._capture_end("fin_emission")
        self._analyser = None
        s = self.settings
        await self._write_core([f"gain {s.lna} {s.gr}"]
                               + ([f"ant {antenna(self.sd, s)}"] if self.sd.driver == "sdrplay" else [])
                               + [f"agc {int(s.agc)}"])
        if not quiet:
            self._analysis_state = "trop_courte" if too_short else "attente_tx"
            self._send_analysis({"t": None, "state": self._analysis_state, "marks": [], "events": []})
            await self.publish_state()

    def _tx_measuring(self) -> bool:
        """Mode A : l'IQ reçu est-il celui de l'émission, garde passée ? (fin de garde : mesures repartent de zéro)"""
        t = self._tx
        if t is None:
            return False
        if t["phase"] == "garde":
            if self.clock() < t["ready_at"]:
                return False
            t["phase"] = "mesure"
            self._new_analyser()
        return True

    # ------------------------------------------------------------- capture de l'analyse (sous-mode Y, lot AN4a)
    def capture_view(self) -> dict:
        """État publié de la capture : idle, recording (secondes), processing (pourcentage), ready ou error ; et le
        dernier fichier prêt (nom, taille, durée, fréquence, mode, fin), gardé jusqu'à la capture suivante."""
        from . import capture as capmod
        out = dict(self._cap)
        if self._rec is not None and out.get("state") == "recording":
            out["elapsed_s"] = round(self._rec.seconds, 1)
        if out.get("state") == "processing":
            out["progress"] = self._cap_progress
        out["max_s"] = capmod.MAX_S
        out["memory_only"] = self._cap_mem_only
        if self.wall() - self._last_purge >= 3600:     # échéances : vérifiées toutes les heures
            self._purge_saved()
        out["saved"] = [dict(x) for x in self._saved]
        out["saved_mb"] = round(sum(int(x.get("size") or 0) for x in self._saved) / 1048576, 1)
        out["saved_max_mb"] = self._saved_limit() // 1048576
        return out

    # ------------------------------------------------------------- captures sauvegardées (lot AN4c, cahier § 13.5)
    def _saved_limit(self) -> int:
        from .capstore import PI_MAX_MB
        mb = int(getattr(self.sd, "capture_keep_mb", 500))
        return (min(mb, PI_MAX_MB) if self._cap_mem_only else mb) * 1048576

    def _purge_saved(self) -> None:
        from .capstore import list_saved, purge_expired
        self._last_purge = self.wall()
        for cid in purge_expired(self._cap_dir, self._last_purge):
            log.info("capture sauvegardée arrivée à échéance, effacée : %s", cid)
        self._saved = list_saved(self._cap_dir)

    def _write_file(self, folder: Path, name: str, data: bytes) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / (name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        replace_atomic(tmp, folder / name)

    def _saved_action(self, op: str, args: dict) -> dict:
        """save (la dernière capture, avec une durée), keep (changer la durée), forget (effacer)."""
        from ..modules.client import CallRefused
        from .capstore import KEEP_S, MAX_SAVED, forget, saved_dir, saved_id
        now = self.wall()
        keep = args.get("keep")
        if op in ("save", "keep") and keep not in KEEP_S:
            raise CallRefused("sdr_invalid", "capture : keep = " + ", ".join(KEEP_S))
        until = None if op == "forget" or KEEP_S.get(keep) is None else int(now + KEEP_S[keep])
        known = {x["id"]: x for x in self._saved}
        if op == "save":
            last = self._last_orxa()
            info = self._cap.get("last") if isinstance(self._cap.get("last"), dict) else None
            cid = saved_id(last[0]) if last else None
            if last is None or info is None or cid is None:
                raise CallRefused("sdr_capture_none", "capture : aucune capture à sauvegarder")
        else:
            cid = args.get("id")
            if not isinstance(cid, str) or cid not in known:
                raise CallRefused("sdr_capture_unknown", "capture : capture sauvegardée inconnue")
        folder = saved_dir(self._cap_dir)
        try:
            if op == "forget":
                forget(self._cap_dir, cid)
                if self._saved_cache is not None and self._saved_cache[0] == cid:
                    self._saved_cache = None
                log.info("capture sauvegardée effacée : %s", cid)
            elif op == "keep" or cid in known:
                fiche = {**{k: v for k, v in known[cid].items() if k != "id"}, "until": until}
                self._write_file(folder, cid + ".json", json.dumps(fiche, ensure_ascii=False).encode())
            else:
                blob = last[1]
                used = sum(int(x.get("size") or 0) for x in self._saved)
                limit = self._saved_limit()
                if len(self._saved) >= MAX_SAVED or used + len(blob) > limit:
                    raise CallRefused("sdr_capture_space",
                                      f"capture : {used / 1048576:.0f} Mo déjà sauvegardés sur {limit // 1048576} Mo "
                                      f"permis ({len(self._saved)} captures)")
                fiche = {k: info[k] for k in ("name", "size", "duration_s", "freq_hz", "mode", "t", "end") if k in info}
                fiche.update({"size": len(blob), "saved_t": int(now), "until": until})
                self._write_file(folder, cid + ".orxa", blob)
                self._write_file(folder, cid + ".json", json.dumps(fiche, ensure_ascii=False).encode())
                log.info("capture sauvegardée : %s (%s)", cid, keep)
        except OSError as exc:
            raise CallRefused("sdr_capture_space", f"capture : écriture impossible ({exc.strerror or exc})") from None
        finally:
            self._purge_saved()
        return self.capture_view()

    def _load_last_capture(self) -> None:
        """Dernier fichier d'un lancement précédent du module : proposé au téléchargement."""
        from .capstore import read_last_info
        info = read_last_info(self._cap_dir)
        if info is not None:
            self._cap = {"state": "idle", "last": info}
        self._purge_saved()

    def _saved_orxa(self, cid: object) -> tuple[str, bytes] | None:
        from ..modules.client import CallRefused
        from .capstore import saved_dir
        x = next((x for x in self._saved if x["id"] == cid), None)
        if x is None:
            raise CallRefused("sdr_capture_unknown", "capture : capture sauvegardée inconnue")
        if self._saved_cache is None or self._saved_cache[0] != x["id"]:
            try:
                self._saved_cache = (x["id"], (saved_dir(self._cap_dir) / (x["id"] + ".orxa")).read_bytes())
            except OSError:
                return None
        return (str(x.get("name") or x["id"] + ".orxa"), self._saved_cache[1])

    def _last_orxa(self) -> tuple[str, bytes] | None:
        if self._orxa is None and isinstance(self._cap.get("last"), dict):
            try:
                self._orxa = (str(self._cap["last"]["name"]), (self._cap_dir / "last.orxa").read_bytes())
            except (OSError, KeyError):
                return None
        return self._orxa

    async def _capture_action(self, args: dict, client: str = "") -> dict:
        from ..modules.client import CallRefused
        from . import capture as capmod, masks as masksmod
        op = args.get("op")
        if op == "status":
            return self.capture_view()
        if op == "start":
            if self.analysis is None or self._analysis_paused:
                raise CallRefused("sdr_capture_off", "capture : seulement pendant une analyse du signal, en réception "
                                  "(mode B) ou pendant l'analyse de l'émission (mode A)")
            if self._cap_task is not None and not self._cap_task.done():
                raise CallRefused("sdr_capture_busy", "capture : traitement de la précédente en cours")
            if self._rec is None or self._rec.end is not None:
                s = self.settings
                fs = applied_fs(self.sd, s, self._applied, self._narrow)
                self._rec = capmod.Recorder(freq_hz=listened(self.sd, s, fs),
                                            mode=s.mode if s.mode in masksmod.MODES else "USB",
                                            masks=list(self.analysis["masks"]),
                                            snr_min_db=int(self.analysis["snr_min_db"]), narrow=self._narrow,
                                            clock=self.clock, analysis_mode=self.analysis.get("mode", "B"),
                                            montage=self.analysis.get("montage"))
                self._rec.note_status(bool(self.state.get("overload")), int(self.state.get("gaps") or 0))
                self._cap = {**{k: v for k, v in self._cap.items() if k == "last"}, "state": "recording"}
                log.info("capture de l'analyse lancée (%d Hz, %s)", self._rec.freq_hz, self._rec.mode)
                await self.publish_state()
            return self.capture_view()
        if op == "stop":
            self._capture_end("arret")
            await self.publish_state()
            return self.capture_view()
        if op in ("save", "keep", "forget"):
            result = self._saved_action(op, args)
            await self.publish_state()
            return result
        if op == "upload":                             # fichier de l'appareil de l'opérateur, par morceaux (AN4e)
            return self._upload_part(args, client)
        if op == "reprocess":                          # analyse refaite sur une capture relue (lot AN4e)
            return await self._reprocess(args, client)
        if op == "part":
            part = args.get("part")
            if isinstance(part, bool) or not isinstance(part, int) or part < 0:
                raise CallRefused("sdr_invalid", "capture : part = entier positif")
            if args.get("id") is not None:                 # une capture sauvegardée (lot AN4c)
                last = self._saved_orxa(args.get("id"))
            else:
                last = self._last_orxa()
            if last is None:
                raise CallRefused("sdr_capture_none", "capture : aucun fichier prêt")
            name, blob = last
            parts = max(1, -(-len(blob) // CAPTURE_PART))
            if part >= parts:
                raise CallRefused("sdr_invalid", f"capture : part de 0 à {parts - 1}")
            chunk = blob[part * CAPTURE_PART:(part + 1) * CAPTURE_PART]
            return {"name": name, "size": len(blob), "parts": parts, "part": part,
                    "data": base64.b64encode(chunk).decode("ascii")}
        raise CallRefused("sdr_invalid", "capture : op = start, stop, status, part, save, keep, forget, upload ou "
                                         "reprocess")

    def _capture_end(self, cause: str) -> None:
        """Fin de l'enregistrement (durée, arrêt, émission, réglage, fin de l'analyse, SDR relancé) : traitement
        lancé en tâche de fond ; une capture trop courte est abandonnée (dit dans l'état)."""
        from . import capture as capmod
        rec = self._rec
        if rec is None or rec.end is not None:
            return
        rec.finish(cause)
        last = {k: v for k, v in self._cap.items() if k == "last"}
        if rec.n < capmod.MIN_S * capmod.FS:
            self._rec = None
            self._cap = {**last, "state": "idle", "end": cause, "short": True}
            return
        self._cap = {**last, "state": "processing", "end": cause, "stage": "analyse"}
        self._cap_progress = 0
        try:
            self._cap_task = asyncio.get_running_loop().create_task(self._process_capture(rec))
        except RuntimeError:                   # pas de boucle (essais synchrones) : traitement non lancé
            self._cap = {**last, "state": "error", "end": cause}

    async def _process_capture(self, rec, redo: dict | None = None) -> None:
        from . import capture as capmod, masks as masksmod
        from .. import __version__

        def progress(stage: str, pct: int) -> None:
            self._cap_progress = pct
            self._cap["stage"] = stage

        last = {k: v for k, v in self._cap.items() if k == "last"}
        try:
            known = masksmod.load_all()
            done = await asyncio.to_thread(capmod.process, rec, known, progress)
            progress("fichier", 99)
            blob = await asyncio.to_thread(capmod.build_orxa, rec, done, __version__, redo)
            name = capmod.file_name(rec, None if redo is None else self.wall())
            info = {"name": name, "size": len(blob), "duration_s": round(rec.n / capmod.FS, 1),
                    "freq_hz": rec.freq_hz, "mode": rec.mode, "end": rec.end, "t": int(rec.started),
                    "summary": {k: done["summary"][k] for k in ("states", "pep_max_dbfs")},
                    "masks": {m: v["verdict"] for m, v in done["summary"]["masks"].items()}}
            if redo is not None:                       # analyse refaite : fabriquée maintenant (envoi au serveur, AN4b)
                info.update({"redo_from": redo["from"], "made_t": int(self.wall())})
            self._orxa = (name, blob)
            await asyncio.to_thread(self._write_capture, blob, info)    # lu aussi par le module « diffusion » (AN4b)
            self._cap = {"state": "ready", "end": None if redo is not None else rec.end, "last": info}
            log.info("capture de l'analyse prête : %s (%d octets)", name, len(blob))
        except Exception as exc:               # une erreur de calcul ne doit jamais arrêter le SDR ni la diffusion
            self.emit(codes.ORT_6011, logger=log, trace=True, detail=type(exc).__name__)
            self._cap = {**last, "state": "error", "end": rec.end}
        finally:
            self._rec = None
            await self.publish_state()

    # ------------------------------------------------------------- analyse refaite (lot AN4e, cahier § 13.5)
    def _upload_part(self, args: dict, client: str) -> dict:
        """Un morceau d'un fichier .orxa de l'appareil de l'opérateur ; `part` 0 recommence. Un envoi à la fois, oublié
        après 10 min ; le fichier n'est relu qu'au « reprocess »."""
        from ..modules.client import CallRefused
        from .capstore import MAX_FILE_BYTES
        part, parts, size = args.get("part"), args.get("parts"), args.get("size")
        if (any(isinstance(v, bool) or not isinstance(v, int) for v in (part, parts, size))
                or not 0 < size <= MAX_FILE_BYTES or parts != -(-size // CAPTURE_PART) or not 0 <= part < parts):
            raise CallRefused("sdr_invalid", f"capture : upload {{part, parts, size}} (fichier de "
                                             f"{MAX_FILE_BYTES // 1048576} Mo au plus, morceaux de {CAPTURE_PART} octets)")
        try:
            chunk = base64.b64decode(str(args.get("data") or ""), validate=True)
        except ValueError:
            chunk = b""
        if len(chunk) != min(CAPTURE_PART, size - part * CAPTURE_PART):
            raise CallRefused("sdr_invalid", "capture : morceau de taille incohérente")
        up = self._upload
        if part == 0 or up is None or up["client"] != client or up["size"] != size or self.wall() - up["t"] > UPLOAD_TTL_S:
            if part != 0:
                raise CallRefused("sdr_capture_none", "capture : envoi à recommencer (morceau 0 attendu)")
            up = self._upload = {"client": client, "size": size, "parts": parts, "got": {}, "t": self.wall()}
        up["got"][part] = chunk
        up["t"] = self.wall()
        return {"part": part, "parts": parts, "received": len(up["got"])}

    async def _reprocess(self, args: dict, client: str) -> dict:
        """Analyse REFAITE par le moteur de cette version sur une capture relue (la dernière, une sauvegardée ou un
        fichier envoyé) : le résultat devient la dernière capture, l'original n'est pas modifié."""
        from ..modules.client import CallRefused
        from . import capture as capmod, masks as masksmod
        if (self._cap_task is not None and not self._cap_task.done()) or (self._rec is not None and self._rec.end is None):
            raise CallRefused("sdr_capture_busy", "capture : une capture est en cours ou en traitement")
        source, which = args.get("source", "last"), args.get("masks", "file")
        if source not in ("last", "saved", "upload") or which not in REDO_MASKS:
            raise CallRefused("sdr_invalid", "capture : reprocess {source : last, saved ou upload ; masks : file ou "
                                             "station}")
        if source == "saved":
            got = self._saved_orxa(args.get("id"))
        elif source == "last":
            got = self._last_orxa()
        else:
            up = self._upload
            if (up is None or up["client"] != client or len(up["got"]) != up["parts"]
                    or self.wall() - up["t"] > UPLOAD_TTL_S):
                raise CallRefused("sdr_capture_none", "capture : fichier pas entièrement reçu")
            got = (str(args.get("name") or "fichier.orxa")[:80],
                   b"".join(up["got"][k] for k in range(up["parts"])))
            self._upload = None
        if got is None:
            raise CallRefused("sdr_capture_none", "capture : aucun fichier à relire")
        name, blob = got
        try:
            rec, man = await asyncio.to_thread(capmod.recorder_from_orxa, blob)
        except (ValueError, KeyError, zipfile.BadZipFile) as exc:
            raise CallRefused("sdr_capture_bad", f"capture : fichier refusé ({exc})") from None
        if which == "station":
            known = masksmod.load_all()
            rec.masks = [m for m in self.station_masks if m in known]
            rec.snr_min_db = self.station_snr_min_db
        redo = {"from": name, "station_version": str(man.get("station_version") or "")[:40],
                "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.wall())), "masks": which}
        last = {k: v for k, v in self._cap.items() if k == "last"}
        self._cap = {**last, "state": "processing", "stage": "analyse", "redo": True}
        self._cap_progress = 0
        self._cap_task = asyncio.get_running_loop().create_task(self._process_capture(rec, redo))
        log.info("analyse refaite lancée : %s (gabarits %s)", name, which)
        await self.publish_state()
        return self.capture_view()

    def _write_capture(self, blob: bytes, info: dict) -> None:
        try:
            self._cap_dir.mkdir(parents=True, exist_ok=True)
            for name, data in (("last.orxa", blob), ("last.json", json.dumps(info, ensure_ascii=False).encode())):
                tmp = self._cap_dir / (name + ".tmp")
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                replace_atomic(tmp, self._cap_dir / name)
        except OSError as exc:                 # disque plein ou dossier en lecture seule : gardé en mémoire
            log.info("capture non écrite sur le disque : %s", exc)

    def _ref_open(self) -> None:
        """Mode A : port de la référence ouvert (une fois par analyse) ; sans jeton (essais sans secret) : rien."""
        if self._ref_rx is not None or not self._audio_token:
            return
        from . import reference
        try:
            self._ref_rx = reference.RefReceiver(self._audio_token)
        except OSError as exc:                 # port local impossible : l'analyse continue sans référence
            log.info("référence du mode A : port local impossible (%s)", exc)
            self._ref_rx = None

    def _ref_close(self) -> None:
        rx, self._ref_rx, self._reference = self._ref_rx, None, None
        if rx is not None:
            rx.close()

    def _ref_drain(self) -> None:
        """Trames de référence arrivées depuis le dernier IQ (jamais d'attente)."""
        from . import reference
        mode = self.settings.mode if self.settings.mode in ("USB", "LSB") else "?"
        if self._reference is None or self._reference.mode != mode:
            self._reference = reference.Reference(mode)
            if self._analyser is not None:
                self._analyser.ref = self._reference
        rec = self._rec if self._rec is not None and self._rec.end is None else None
        for seq, at, pcm in self._ref_rx.drain():
            self._reference.add(seq, at, pcm)
            if rec is not None:                # capture en mode A : la référence est gardée dans le fichier
                rec.note_ref(seq, at, pcm)

    def _new_analyser(self) -> None:
        from . import analyse, masks as masksmod
        if self.analysis is None:
            return
        s = self.settings
        mode = s.mode if s.mode in masksmod.MODES else "USB"
        known = masksmod.load_all()
        fs = applied_fs(self.sd, s, self._applied, self._narrow)
        self._analyser = analyse.LiveAnalyser(analyse.Settings(
            mode=mode, freq_hz=float(listened(self.sd, s, fs)), masks=[known[m] for m in self.analysis["masks"]],
            snr_min_db=float(self.analysis["snr_min_db"])))
        if self.analysis.get("mode") == "A" and self._reference is not None:
            self._reference.restart_iq()       # l'IQ de ce nouvel analyseur repart de l'échantillon 0
            self._analyser.ref = self._reference

    def _on_iq(self, data: bytes) -> None:
        if self._ref_rx is not None:           # mode A : référence arrivée (même en réception : vidée, pas gardée)
            try:
                self._ref_drain()
            except Exception:                  # une erreur ici ne doit jamais gêner l'analyse ni le SDR
                log.info("référence du mode A : trames illisibles", exc_info=True)
        if self.analysis is not None and self.analysis.get("mode") == "A" and not self._tx_measuring():
            return                             # mode A : réception, ou garde de l'émission : rien n'est mesuré
        now = self.ref_clock()                 # instant d'arrivée : même horloge que la référence
        if self._rec is not None and self._rec.end is None and not self._analysis_paused and self.analysis is not None:
            if self._rec.feed(data, at=now):
                self._capture_end("duree")
        a = self._analyser
        if a is None or self._analysis_paused:
            return
        try:
            a.feed_iq(data, at=now)
            results = a.poll()
        except Exception as exc:               # une erreur de calcul ne doit jamais arrêter le SDR ni la diffusion
            self.emit(codes.ORT_6011, logger=log, trace=True, detail=type(exc).__name__)
            self._analyser = None
            return
        for r in results:
            if r.get("state") == "interrompu" and self._analysis_state != "interrompu":
                self.emit(codes.ORT_6012, logger=log, cause=str(r.get("cause") or "?"))
            self._analysis_state = r.get("state")
            self._send_analysis(r)

    def _send_analysis(self, result: dict) -> None:
        if not self._audio_token:
            return
        s = self.settings
        result = {**result, "f": listened(self.sd, s, applied_fs(self.sd, s, self._applied, self._narrow)), "m": s.mode}
        data = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(data) > ANALYSIS_MAX_BYTES:
            log.debug("résultat d'analyse trop gros (%d octets) : abandonné", len(data))
            return
        packet = ANALYSIS_MAGIC + self._audio_token + data
        if self._audio_sink is not None:
            self._audio_sink(packet)
            return
        try:
            if self._udp is None:
                import socket
                self._udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self._udp.setblocking(False)
            self._udp.sendto(packet, ("127.0.0.1", self.sd.audio_port))
        except OSError:
            pass

    def _send_audio(self, pcm: bytes) -> None:
        """20 ms de son vers la passerelle (UDP local) ; perdu sans dommage si elle ne l'attend pas."""
        if not self.demodulating or not self._audio_token:
            return
        self._audio_seq = (self._audio_seq + 1) & 0xFFFFFFFF
        packet = AUDIO_MAGIC + self._audio_token + self._audio_seq.to_bytes(4, "little") + pcm
        if self._audio_sink is not None:
            self._audio_sink(packet)
            return
        try:
            if self._udp is None:
                import socket
                self._udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self._udp.setblocking(False)
            self._udp.sendto(packet, ("127.0.0.1", self.sd.audio_port))
        except OSError:
            pass                               # passerelle arrêtée ou tampon plein : le paquet suivant suivra

    def _core_cpu(self) -> float | None:
        if self.proc is None:
            return None
        cpu, now = proc_cpu_seconds(self.proc.pid), time.monotonic()
        if cpu is None:
            return None
        mark, self._cpu_mark = self._cpu_mark, (cpu, now)
        if mark is None or now <= mark[1]:
            return None
        return round(100.0 * (cpu - mark[0]) / (now - mark[1]), 1)

    async def _drain_stderr(self, proc) -> None:
        while True:
            line = await proc.stderr.readline()
            if not line:
                return
            log.info("sdr-core : %s", line.decode("utf-8", "replace").rstrip())

    async def _stop_core(self) -> None:
        proc = self.proc
        if proc is None or proc.returncode is not None:
            return
        try:
            proc.stdin.write(b"quit\n")
            await proc.stdin.drain()
            proc.stdin.close()
            await asyncio.wait_for(proc.wait(), STOP_GRACE_S)
        except (asyncio.TimeoutError, ConnectionError, OSError):
            proc.kill()

    async def _after_exit(self, rc: int | None, error: dict | None, ran_s: float) -> float:
        """Journalise la cause d'un arrêt de sdr-core et renvoie le délai avant le prochain essai."""
        code = (error or {}).get("code", "")
        detail = str((error or {}).get("detail", ""))[:200]
        if code in ("absent", "busy", "duplicate", "access") or rc == 3:
            self._set_state("error", code or "absent", detail)
            self.emit(codes.ORT_6001, logger=log, serial=self.sd.serial,
                      detail={"busy": "déjà pris par une autre application",
                              "duplicate": "numéro de série en double (deux clés RTL-SDR identiques)",
                              "access": "illisible par le compte de la station (droits USB : relancer l'installation)"}.get(
                                  code, "absent de la liste du fabricant"))
            delay = RETRY_ABSENT_S
        elif code == "service" or rc == 4:
            self._set_state("error", "service", detail)
            self.emit(codes.ORT_6002, logger=log, detail=detail or "API du fabricant absente")
            delay = RETRY_ABSENT_S
        elif rc == 2:
            self._set_state("error", "config", "réglage refusé par sdr-core")
            self.emit(codes.ORT_6003, logger=log, chemin=self.core, detail="réglage refusé (voir [sdr] de station.toml)")
            delay = RETRY_CONFIG_S
        else:
            if ran_s >= STABLE_RUN_S:
                self.restarts = 0
            self.restarts += 1
            self._set_state("error", code or "exit", detail or f"code de sortie {rc}")
            self.emit(codes.ORT_6004, logger=log, detail=detail or f"code de sortie {rc}", relances=self.restarts)
            delay = min(BACKOFF_MAX_S, BACKOFF_MIN_S * 2 ** (self.restarts - 1))
        await self.publish_state()
        return delay

    # ------------------------------------------------------------- boucle principale
    async def run(self) -> None:
        tasks = []
        if self.bus is not None:
            self.bus.on_call = self.on_call
            self.bus.on_connect = self.publish_state
            tasks.append(asyncio.ensure_future(self._bus_forever()))
        try:
            while not self._stopping:
                if not self.core_prefix and (not self.core or not Path(self.core).is_file()):
                    self._set_state("error", "core_missing", "sdr-core introuvable")
                    self.emit(codes.ORT_6003, logger=log, chemin=self.core or self.sd.core_path or "sdr-core",
                              detail="programme absent (installer l'API du fabricant puis relancer l'installation)")
                    await self.publish_state()
                    await asyncio.sleep(RETRY_CONFIG_S)
                    self.core = core_path(self.sd.core_path)
                    continue
                if self.level >= TOP:                     # suspendu par la passerelle : sdr-core arrêté
                    self._applied = self.level
                    self._set_state("suspended", "load", self.load_reason())
                    await self.publish_state()
                    self._wake.clear()
                    while self.level >= TOP and not self._stopping:
                        try:
                            await asyncio.wait_for(self._wake.wait(), 5.0)
                        except asyncio.TimeoutError:
                            pass
                        self._wake.clear()
                    continue
                if self.idle_due():                       # veille : sdr-core arrêté jusqu'au prochain usage
                    self._set_state("idle")
                    self._wake.clear()
                    while self.idle_due() and not self._stopping and self.level < TOP:
                        if self.clock() - self._last_probe >= PROBE_S:
                            await self.check_device()     # SDR pris par un autre programme ? (sans l'ouvrir)
                        await self.publish_state()        # republié : tableau de bord à jour
                        try:
                            await asyncio.wait_for(self._wake.wait(), IDLE_REPUBLISH_S)
                        except asyncio.TimeoutError:
                            pass
                        self._wake.clear()
                    self._waking = not self._stopping
                    continue
                started = time.monotonic()
                self._reload = False
                try:
                    rc, error = await self.run_core_once()
                except OSError as exc:
                    rc, error = None, {"code": "exit", "detail": f"lancement impossible : {exc}"}
                if self._stopping:
                    break
                if self._reload:                          # arrêt voulu (bridage) : relance immédiate, pas une panne
                    self._reload = False
                    continue
                if rc == 2 and self._narrow:              # sdr-core 1.3 ou plus ancien : --decim refusé
                    log.info("sdr-core refuse la fenêtre resserrée (version antérieure à 1.4) : pleine largeur")
                    self._narrow, self._narrow_refused = False, True
                    continue
                await asyncio.sleep(await self._after_exit(rc, error, time.monotonic() - started))
        finally:
            self._stopping = True
            await self._stop_core()
            self.write_status({**self.snapshot(), "state": "stopped"})   # tableau de bord : « arrêté », pas « muet »
            for t in tasks:
                t.cancel()

    async def check_device(self, scan=None) -> dict:
        """EN VEILLE seulement (sdr-core arrêté) : le SDR de la station est-il toujours libre ? Liste de l'API du
        fabricant et appareils USB, SANS ouvrir le SDR. État : « ok » (libre), « taken » (vu sur l'USB mais pris par un
        autre programme : `holder` si connu), « absent » (ni l'API ni l'USB ne le voient ; sous Windows, pris ou
        débranché), « unknown » (API muette). Un passage à « taken » ou « absent » est journalisé (ORT-6009) ; la
        passerelle en fait une alerte sur le téléphone. Jamais d'autre SDR ouvert à la place."""
        from . import devices
        self._last_probe = self.clock()
        if not self.sd.serial or (scan is None and not self.core):
            return self.probe                          # rien pour lister (sdr-core absent) : rien d'affirmé

        def real_scan(core: str, configured: str) -> tuple[list[dict], list[str]]:
            _api, error = devices.api_devices(core)
            if error:                                  # API muette : on ne sait pas, on n'affirme rien
                return [], ["SDRplay : " + error]
            return devices.scan(core, configured)
        try:
            found, warnings = await asyncio.get_running_loop().run_in_executor(
                None, scan or real_scan, self.core, "")
        except Exception as exc:                       # liste impossible : rien d'affirmé
            found, warnings = [], [str(exc)]
        mine = [d for d in found if d.get("serial") == self.sd.serial]
        if mine:
            d = mine[0]
            state = "ok" if d.get("state") == "libre" else ("unknown" if d.get("state") == "?" else "taken")
            holder = d.get("holder") or ("pilote TV du noyau" if d.get("state") == "noyau" else "")
        elif any("SDRplay :" in w for w in warnings) or not found and warnings:
            state, holder = "unknown", ""
        else:
            state, holder = "absent", ""
        before = self.probe.get("state")
        self.probe = {"state": state, "holder": holder, "t": int(self.clock())}
        if state in ("taken", "absent") and before != state:
            self.emit(codes.ORT_6009, logger=log, serial=self.sd.serial, holder=holder or "?")
        elif state == "ok" and before in ("taken", "absent"):
            log.info("SDR %s de nouveau libre pour la station", self.sd.serial)
        return self.probe

    def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        if self.proc is not None and self.proc.returncode is None:
            self.proc.terminate()

    async def _bus_forever(self) -> None:
        try:
            await self.bus.run_forever()
        except Exception as exc:
            emit_event(codes.ORT_6519, logger=log, module="sdr", detail=str(exc) or type(exc).__name__, delai_s=0)


def setup_logging(folder: Path) -> None:
    fmt = logging.Formatter("%(asctime)s sdr %(levelname)s %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    stream = logging.StreamHandler()
    stream.setFormatter(fmt)
    root.addHandler(stream)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(folder / "sdr.log", maxBytes=1_000_000, backupCount=2,
                                                       encoding="utf-8")
        handler.setFormatter(fmt)
        root.addHandler(handler)
    except OSError as exc:
        emit_event(codes.ORT_1009, logger=log, journal=str(folder / "sdr.log"), erreur=str(exc))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m trxstation.sdr.service", description="Module SDR")
    ap.add_argument("--config", type=Path, default=Path(os.environ.get("TRX_CONFIG_PATH") or default_config_path()))
    ap.add_argument("--once", action="store_true", help="essai : 10 s de sdr-core puis l'état")
    args = ap.parse_args(argv)
    try:
        cfg = cfgmod.load(args.config)
    except (cfgmod.ConfigError, OSError) as exc:
        print(f"Configuration illisible ({args.config}) : {exc}", file=sys.stderr)
        return 2
    if not cfg.sdr.serial:
        print("[sdr] serial est vide : le SDR doit être désigné par son numéro (trx-sdr --list)", file=sys.stderr)
        return 2
    state_dir = Path(cfg.supervisor.state_dir)
    if args.once:
        svc = SdrService(cfg.sdr, state_dir)

        async def once() -> None:
            task = asyncio.ensure_future(svc.run())
            await asyncio.sleep(10)
            svc.stop()
            await asyncio.gather(task, return_exceptions=True)
        asyncio.run(once())
        print(json.dumps(svc.snapshot(), ensure_ascii=False, indent=1))
        return 0
    setup_logging(state_dir / "sdr")
    bus = None
    if os.environ.get("TRX_MODULE_SECRET"):
        from ..modules.client import ModuleClient
        bus = ModuleClient.from_env()
    log.info("démarrage : SDR %s, %d Hz", cfg.sdr.serial, cfg.sdr.sample_rate_hz)
    try:
        asyncio.run(SdrService(cfg.sdr, state_dir, bus, audio_secret=os.environ.get("TRX_MODULE_SECRET", ""),
                               station_masks=cfg.diffusion.analysis_masks,
                               station_snr_min_db=cfg.diffusion.analysis_snr_min_db).run())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
