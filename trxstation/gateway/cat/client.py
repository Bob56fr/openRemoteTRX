# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Client asynchrone du protocole rigctld (Hamlib), protocole étendu ('+').

RÈGLE DE SÉCURITÉ : le PTT se LIT librement, mais n'a qu'UN SEUL chemin d'écriture,
`write_ptt`, que seul `gateway/safety/ptt.py` (PttController : toggle, TOT, heartbeat,
verrou, bandes) a le droit d'appeler. CatLink et l'API ne l'exposent jamais. Un test
parcourt le code source et échoue si un autre fichier y fait référence.

Toute valeur envoyée à rigctld est validée (entiers, noms de mode filtrés) : un saut de
ligne dans un paramètre permettrait sinon d'injecter une seconde commande (ex. « T 1 »).
"""
from __future__ import annotations

import asyncio
import math
import re
import time

MAX_RESPONSE_LINES = 64
MODE_RE = re.compile(r"^[A-Za-z0-9\-]{1,16}$")
LEVEL_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,23}$")
FUNC_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,15}$")
# Écritures autorisées : une liste FERMÉE (jamais de nom libre vers rigctld). Aucune n'agit sur le PTT.
WRITABLE_FUNCS = ("NR", "NB", "AIP", "COMP", "TUNER", "ANF", "MN", "RIT", "XIT")   # AIP = IP+ ; TUNER = tuner d'antenne ; ANF/MN = notch auto/manuel ; RIT/XIT = clarifieur (XIT = ΔTX, décale l'ÉMISSION)
OFFSET_MAX_HZ = 99_999                                       # décalage RIT / XIT : borne large ; la passerelle resserre avec « Max RIT/XIT » du poste
WRITABLE_LEVELS = ("SQL", "AGC", "PREAMP", "RFPOWER", "ATT", "NR", "NB")
POWER_STEPS = (0.05, 0.10, 0.25, 0.50, 0.80, 1.00)         # RFPOWER : fraction de la puissance maximale (5, 10, 25, 50, 80, 100 %)
INT_LEVELS = {"AGC": (0, 6), "PREAMP": (0, 30), "ATT": (0, 60)}   # AGC : 0 OFF … 6 AUTO ; PREAMP et ATT en dB (0 = arrêt)
# Niveaux décimaux : bornes LARGES (toutes versions de Hamlib) ; la passerelle resserre avec la plage déclarée par le poste.
FLOAT_LEVELS = {"SQL": (0.0, 1.0), "NR": (0.0, 1.0), "NB": (0.0, 10.0)}
# Spectre du poste réglé par la STATION seulement (scan guidé par le waterfall, docs/scan-cahier-des-charges.md § 8) :
# jamais une commande d'un client ; mode 1 CENTER / 2 FIXED de Hamlib, bornes du mode fixe en Hz
SCOPE_LEVELS = {"SPECTRUM_MODE": (1, 2), "SPECTRUM_EDGE_LOW": (1, 10_000_000_000),
                "SPECTRUM_EDGE_HIGH": (1, 10_000_000_000), "SPECTRUM_SPAN": (1_000, 10_000_000)}
_HEADER_RE = re.compile(r"^(get|set)_[a-z_]+:")        # écho de la commande : « get_level: STRENGTH »

VFO_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,11}")
RIG_ENIMPL = -4    # non implémenté par le backend
RIG_ENAVAIL = -11  # fonction indisponible sur ce poste
RIG_EPOWER = -20   # rigctld croit le poste éteint : il refuse toute commande sauf l'alimentation (« T 0 » compris)
HAMLIB_ERRORS = {
    -1: "paramètre invalide", -2: "configuration invalide", -3: "mémoire insuffisante",
    -4: "non implémenté", -5: "délai dépassé côté poste", -6: "erreur d'entrée/sortie",
    -7: "erreur interne", -8: "erreur de protocole", -9: "commande rejetée par le poste",
    -10: "réponse tronquée", -11: "fonction indisponible", -12: "cible inexistante",
    -13: "erreur de bus", -14: "bus occupé", -15: "argument invalide",
    -16: "VFO invalide", -17: "argument hors domaine",
}


class CatConnectionError(ConnectionError):
    """Lien avec rigctld perdu ou illisible : la connexion est abandonnée."""


class CatProtocolError(Exception):
    """Réponse bien terminée mais d'un format inattendu (champ manquant ou illisible)."""


class RigError(Exception):
    """rigctld a répondu RPRT <code non nul> : le poste (ou Hamlib) refuse la commande."""

    def __init__(self, code: int, command: str):
        self.code = code
        self.command = command
        meaning = HAMLIB_ERRORS.get(code, "erreur inconnue")
        super().__init__(f"rigctld a refusé '{command}' : RPRT {code} ({meaning})")


class RigctldClient:
    def __init__(self, host: str = "127.0.0.1", port: int = 4532, timeout: float = 3.0):
        self.mode_width = 0      # largeur envoyée avec un mode sans largeur choisie : 0 ou -1 (fiche du poste, étape 402)
        self.host, self.port, self.timeout = host, port, timeout
        self.tracer = None       # traceur CAT (trxstation.cattrace, lecture seule) ; None = pas de capture
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._lock = asyncio.Lock()  # une seule commande en vol à la fois

    @property
    def connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    async def connect(self) -> None:
        await self.close()
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), self.timeout)
        except (asyncio.TimeoutError, OSError) as exc:
            self._reader = self._writer = None
            raise CatConnectionError(f"connexion à rigctld impossible ({self.host}:{self.port}) : {exc!r}") from exc

    async def close(self) -> None:
        writer, self._reader, self._writer = self._writer, None, None
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    async def _command(self, line: str, timeout: float | None = None) -> dict[str, str]:
        """`timeout` : délai de CETTE commande (allumage du poste : bien plus long qu'une lecture) ; défaut : self.timeout."""
        if "\n" in line or "\r" in line:
            raise ValueError("saut de ligne interdit dans une commande rigctld")
        wait = self.timeout if timeout is None else timeout
        async with self._lock:
            if not self.connected:
                raise CatConnectionError("non connecté à rigctld")
            assert self._reader is not None and self._writer is not None
            started = time.monotonic()
            received: list[str] = []            # lignes reçues, pour le traceur CAT (lecture seule)
            try:
                self._writer.write(f"+{line}\n".encode())
                await asyncio.wait_for(self._writer.drain(), wait)
                values: dict[str, str] = {}
                payloads: list[str] = []        # valeurs dans l'ordre, avec ou sans libellé
                for _ in range(MAX_RESPONSE_LINES):
                    raw = await asyncio.wait_for(self._reader.readline(), wait)
                    if not raw:
                        raise CatConnectionError("connexion fermée par rigctld")
                    text = raw.decode(errors="replace").strip()
                    received.append(text)
                    if text.startswith("RPRT"):
                        try:
                            code = int(text.split()[1])
                        except (IndexError, ValueError):
                            raise CatConnectionError(f"ligne RPRT illisible : {text!r}") from None
                        self._trace(line, started, received, code, None)
                        if code != 0:
                            raise RigError(code, line)  # le flux reste synchronisé
                        values.update({f"#{i}": p for i, p in enumerate(payloads, 1)})
                        return values
                    if _HEADER_RE.match(text):
                        continue
                    if ": " in text:
                        key, value = text.split(": ", 1)
                        values[key.strip()] = value.strip()
                        payloads.append(value.strip())
                    elif text:
                        payloads.append(text)    # valeur sans libellé (selon la version de Hamlib)
                raise CatConnectionError("réponse trop longue, flux désynchronisé")
            except (asyncio.TimeoutError, OSError, CatConnectionError) as exc:
                self._trace(line, started, received, None,
                            "timeout" if isinstance(exc, asyncio.TimeoutError) else "link")
                await self.close()  # après un délai ou une erreur, le flux n'est plus fiable
                if isinstance(exc, CatConnectionError):
                    raise
                raise CatConnectionError(f"liaison rigctld perdue : {exc!r}") from exc

    def _trace(self, line: str, started: float, received: list[str], rprt: int | None, error: str | None) -> None:
        """Échange terminé, remis au traceur CAT s'il y en a un. `record` ne lève jamais (lecture seule, en mémoire)."""
        tracer = self.tracer
        if tracer is not None:
            tracer.record(line, started, received, rprt, error)

    def _pick(self, values: dict[str, str], *keys: str, command: str) -> str:
        """Premier libellé présent, sinon la valeur par position (#1, #2...). Le message d'erreur montre la réponse."""
        for key in keys:
            if key in values:
                return values[key]
        if self.tracer is not None:
            self.tracer.mark_protocol(command)
        seen = {k: v for k, v in values.items()} or "réponse vide"
        raise CatProtocolError(f"réponse inattendue à '{command}' : {str(seen)[:200]}")

    # ------------------------------------------------------------------ lecture

    async def get_frequency(self) -> int:
        """Fréquence en Hz."""
        raw = self._pick(await self._command("f"), "Frequency", "#1", command="f")
        try:
            return int(float(raw))
        except ValueError:
            raise CatProtocolError(f"fréquence illisible : {raw!r}") from None

    async def get_mode(self) -> tuple[str, int]:
        """(mode, largeur de filtre en Hz)."""
        values = await self._command("m")
        mode = self._pick(values, "Mode", "#1", command="m")
        try:
            return mode, int(float(self._pick(values, "Passband", "#2", command="m")))
        except ValueError:
            raise CatProtocolError("largeur de filtre illisible") from None

    async def get_strength(self) -> int:
        """S-mètre en dB relatifs à S9 (valeur brute Hamlib, 0 = S9). RigError -11 si absent."""
        raw = self._pick(await self._command("l STRENGTH"), "Level Value", "STRENGTH", "#1", command="l STRENGTH")
        try:
            return int(float(raw))
        except ValueError:
            raise CatProtocolError(f"niveau illisible : {raw!r}") from None

    async def get_level(self, name: str) -> float:
        """Niveau Hamlib en lecture seule (ALC, SWR, RFPOWER_METER, STRENGTH...). RigError -11 si absent."""
        if not isinstance(name, str) or not LEVEL_RE.fullmatch(name):
            raise ValueError(f"nom de niveau invalide : {name!r}")
        raw = self._pick(await self._command(f"l {name}"), "Level Value", name, "#1", command=f"l {name}")
        try:
            return float(raw)
        except ValueError:
            raise CatProtocolError(f"niveau illisible : {raw!r}") from None

    async def get_func(self, name: str) -> bool:
        """État d'une fonction Hamlib en lecture seule (NR, NB, AIP = IP+, ANF...). RigError si le poste ne la gère pas."""
        if not isinstance(name, str) or not FUNC_RE.fullmatch(name):
            raise ValueError(f"nom de fonction invalide : {name!r}")
        raw = self._pick(await self._command(f"u {name}"), "Func Status", name, "#1", command=f"u {name}")
        try:
            return int(float(raw)) != 0
        except ValueError:
            raise CatProtocolError(f"état de fonction illisible : {raw!r}") from None

    async def set_cache_timeout(self, ms: int) -> None:
        """Délai du cache de rigctld (TOUTES les connexions : réglage global de rigctld). 0 = pas de cache.
        Ce n'est pas une commande au poste. Hamlib 4.0+ : après « T x », rigctld garde la valeur COMMANDÉE et la
        renvoie à « t » sans relire le poste tant qu'elle est plus jeune que ce délai (500 ms en 4.x, 1000 en 5.0)."""
        if isinstance(ms, bool) or not isinstance(ms, int) or not 0 <= ms <= 5000:
            raise ValueError(f"délai de cache invalide : {ms!r}")
        await self._command(f"\\set_cache {ms}")

    async def get_cache_timeout(self) -> int:
        raw = self._pick(await self._command("\\get_cache"), "Timeout (msecs)", "#1", command="\\get_cache")
        try:
            return int(float(raw))
        except ValueError:
            raise CatProtocolError(f"délai de cache illisible : {raw!r}") from None

    async def send_raw(self, command: str) -> str:
        """Commande brute de rigctld (« W » octets CI-V, « w » texte CAT), LISTE FERMÉE : seulement une commande
        fabriquée par un dialecte d'après les fiches des postes (`trxstation/rigsettings`, `allowed_commands`) : lecture
        d'un réglage de menu, ou écriture d'une valeur de la fiche pour un réglage dont l'écriture est prouvée.
        Renvoie la réponse telle que rigctld l'écrit (« \\0xFE\\0xFE… » ou « EX0101131; »)."""
        from ...rigsettings import allowed_commands
        if command not in allowed_commands():
            raise ValueError("commande brute hors de la liste fermée")
        return await self._raw(command)

    async def send_raw_qualification(self, command: str) -> str:
        """Même chose pour l'essai des menus de la QUALIFICATION (`trx-qualif --menus`, rigctld propre à l'outil, station
        arrêtée), LISTE FERMÉE `rigsettings.qualification_commands` ; la passerelle ne l'appelle JAMAIS (test)."""
        from ...rigsettings import qualification_commands
        if command not in qualification_commands():
            raise ValueError("commande brute hors de la liste fermée de la qualification")
        return await self._raw(command)

    async def _raw(self, command: str) -> str:
        values = await self._command(command)
        if command.startswith("w "):
            return self._pick(values, "Reply", "#1", command="w").strip()
        return self._pick(values, "Reply", "#2", command="W")

    async def read_ascii(self, query: str) -> str:
        """Lecture CAT ASCII brute (Yaesu, Kenwood) par la commande « w » de rigctld, LISTE FERMÉE : seulement une lecture
        de deux lettres et « ; » écrite dans une fiche technique livrée (`rigspec.read_queries`), jamais une écriture.
        Renvoie la réponse du poste (ex. « FT1; ») ; étape 397, côté d'émission du FTDX101."""
        from ...rigspec import READ_QUERY_RE, read_queries
        if not READ_QUERY_RE.fullmatch(query) or query not in read_queries():
            raise ValueError("lecture brute hors de la liste fermée")
        values = await self._command(f"w {query}")
        return self._pick(values, "Reply", "#1", command=f"w {query}").strip()

    async def get_ptt(self) -> bool:
        """État du PTT, LECTURE SEULE. Toute valeur non nulle (1, 2, 3) signifie émission."""
        raw = self._pick(await self._command("t"), "PTT", "#1", command="t")
        try:
            return int(raw) != 0
        except ValueError:
            raise CatProtocolError(f"état PTT illisible : {raw!r}") from None

    async def get_split(self) -> bool:
        """Split en service ? (« Split: 0 / TX VFO: currVFO » sur un vrai rigctld). RigError si le poste ne le dit pas."""
        raw = self._pick(await self._command("s"), "Split", "#1", command="s")
        try:
            return int(float(raw)) != 0
        except ValueError:
            raise CatProtocolError(f"split illisible : {raw!r}") from None

    async def get_vfo(self) -> str:
        """VFO actif (« VFO: VFOA » sur un vrai rigctld : VFOA, VFOB, MEM, Main, Sub...). RigError si le poste ne le dit pas
        (IC-7300MK2 : RPRT -11)."""
        raw = self._pick(await self._command("v"), "VFO", "#1", command="v")
        if not VFO_RE.fullmatch(raw):
            raise CatProtocolError(f"VFO illisible : {raw!r}")
        return raw

    async def get_dcd(self) -> bool:
        """Squelch ouvert (porteuse détectée) d'après le poste : « DCD: 1 » (Hamlib : Yaesu « BY », Icom « 15 01 »).
        RigError si le poste ne le dit pas (étape 396)."""
        raw = self._pick(await self._command("\\get_dcd"), "DCD", "#1", command="\\get_dcd")
        try:
            return int(float(raw)) != 0
        except ValueError:
            raise CatProtocolError(f"état du squelch illisible : {raw!r}") from None

    async def get_split_frequency(self) -> int:
        """Fréquence d'ÉMISSION en split, en Hz (« TX Frequency: 0 » hors split)."""
        raw = self._pick(await self._command("i"), "TX Frequency", "#1", command="i")
        try:
            return int(float(raw))
        except ValueError:
            raise CatProtocolError(f"fréquence d'émission illisible : {raw!r}") from None

    async def get_offset(self, which: str) -> int:
        """Décalage du clarifieur en Hz : `which` = « RIT » (réception) ou « XIT » (ΔTX, émission)."""
        letter = {"RIT": "j", "XIT": "z"}.get(which)
        if letter is None:
            raise ValueError(f"décalage inconnu : {which!r}")
        raw = self._pick(await self._command(letter), which, "#1", command=letter)
        try:
            return int(float(raw))
        except ValueError:
            raise CatProtocolError(f"décalage illisible : {raw!r}") from None

    async def get_rptr_shift(self) -> int:
        """Décalage relais : +1 (DUP+), -1 (DUP-), 0 (simplex). Formats relevés sur un vrai rigctld 4.7.2 (2026-11-26) :
        « Repeater Shift: None », « + » ou « - ». RigError si le poste ne le dit pas (étape 401)."""
        raw = self._pick(await self._command("r"), "Repeater Shift", "#1", command="r")
        sign = {"None": 0, "+": 1, "-": -1}.get(raw)
        if sign is None:
            raise CatProtocolError(f"décalage relais illisible : {raw!r}")
        return sign

    async def get_rptr_offset(self) -> int:
        """Écart du décalage relais en Hz (« Repeater Offset: 600000 », relevé sur rigctld 4.7.2). Chez Yaesu, Hamlib
        répond 0 hors des bandes relais qu'il connaît : 0 n'est pas une preuve d'absence de décalage (étape 401)."""
        raw = self._pick(await self._command("o"), "Repeater Offset", "#1", command="o")
        try:
            return int(float(raw))
        except ValueError:
            raise CatProtocolError(f"écart du décalage relais illisible : {raw!r}") from None

    async def get_powerstat(self, timeout: float | None = None) -> bool:
        """Poste allumé ? (« Power Status: 1 », relevé sur rigctld 4.7.2 avec un FTDX10.) ATTENTION : chez Yaesu, Hamlib
        répond « éteint » (0) quand le poste ne répond pas du tout : 0 veut dire « éteint OU muet », jamais une preuve
        de réception. RigError si le poste ne le gère pas."""
        raw = self._pick(await self._command("\\get_powerstat", timeout), "Power Status", "#1",
                         command="\\get_powerstat")
        try:
            return int(float(raw)) != 0
        except ValueError:
            raise CatProtocolError(f"état d'alimentation illisible : {raw!r}") from None

    # ------------------------------------------------------------------ alimentation (réservé)

    async def set_powerstat(self, on: bool, timeout: float = 20.0) -> None:
        """RÉSERVÉ à gateway/power.py (PowerControl : opérateur, poste en réception, ports vérifiés). Allume (1) ou
        éteint (0) le poste ; jamais la veille (2). Délai long : un FTDX10 répond à l'allumage en ~8 s (2026-11-19)."""
        if not isinstance(on, bool):
            raise ValueError(f"état invalide (vrai ou faux attendu) : {on!r}")
        await self._command(f"\\set_powerstat {1 if on else 0}", timeout)

    # ------------------------------------------------------------------ PTT (réservé)

    async def write_ptt(self, tx: bool) -> None:
        """RÉSERVÉ à PttController. Ne jamais appeler ailleurs, ne jamais exposer à l'API.
        Retour en réception refusé par RPRT -20 (RIG_EPOWER) : rigctld se CROIT le poste éteint et refuse alors toute
        commande, « T 0 » compris (Hamlib, tests/rigctl_parse.c) ; il ne relit l'alimentation que sur get_powerstat.
        Poste rallumé à la main après une extinction par la station : on relit l'alimentation puis on renvoie « T 0 »
        une fois (étape 401). Jamais pour « T 1 » : une prise d'émission refusée reste refusée."""
        try:
            await self._command(f"T {1 if tx else 0}")
        except RigError as exc:
            if tx or exc.code != RIG_EPOWER:
                raise
            try:
                await self._command("\\get_powerstat")
            except RigError:
                pass                                      # lecture refusée : « T 0 » est renvoyé quand même
            await self._command("T 0")

    # ------------------------------------------------------------------ écriture

    async def set_frequency(self, hz: int) -> None:
        if isinstance(hz, bool) or not isinstance(hz, int) or not 0 < hz < 10_000_000_000:
            raise ValueError(f"fréquence invalide : {hz!r}")
        await self._command(f"F {hz}")

    async def set_power_exact(self, value: float) -> None:
        """Puissance d'émission QUELCONQUE de 0 à 1, pour la station seulement (mesure de TOS : 15 %, remise de la puissance
        réglée à la main). Les clients, eux, n'ont que les paliers POWER_STEPS (set_level, vérifié aussi par le protocole)."""
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0.0 <= value <= 1.0:
            raise ValueError(f"puissance invalide (0 à 1 attendu) : {value!r}")
        await self._command(f"L RFPOWER {float(value):.3f}")

    async def set_level(self, name: str, value) -> None:
        """Réglage d'un niveau de la liste WRITABLE_LEVELS : SQL (0 à 1), AGC et PREAMP (entiers)."""
        if name not in WRITABLE_LEVELS:
            raise ValueError(f"niveau non modifiable : {name!r}")
        if name in INT_LEVELS:
            low, high = INT_LEVELS[name]
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ValueError(f"valeur invalide ({low} à {high}, entier attendu) : {value!r}")
            text = str(value)
        elif name == "RFPOWER":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or round(float(value), 3) not in POWER_STEPS:
                raise ValueError(f"puissance invalide (parmi {', '.join(str(round(p * 100)) for p in POWER_STEPS)} %) : {value!r}")
            text = f"{float(value):.3f}"
        else:
            low, high = FLOAT_LEVELS[name]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f"valeur invalide ({low:g} à {high:g} attendu) : {value!r}")
            text = f"{float(value):.3f}"
        await self._command(f"L {name} {text}")

    async def set_scope_level(self, name: str, value) -> None:
        """Mode, bornes, largeur et niveau de référence du spectre du poste (liste FERMÉE SCOPE_LEVELS, station
        seulement : scan guidé par le waterfall)."""
        if name == "SPECTRUM_REF":
            if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
                    or not -20.0 <= float(value) <= 20.0):
                raise ValueError(f"référence du spectre invalide (-20 à 20 dB) : {value!r}")
            await self._command(f"L SPECTRUM_REF {round(float(value) * 2) / 2:.1f}")
            return
        bounds = SCOPE_LEVELS.get(name)
        if bounds is None:
            raise ValueError(f"réglage du spectre non modifiable : {name!r}")
        if isinstance(value, bool) or not isinstance(value, int) or not bounds[0] <= value <= bounds[1]:
            raise ValueError(f"valeur invalide pour {name} : {value!r}")
        await self._command(f"L {name} {value}")

    async def set_offset(self, which: str, hz: int) -> None:
        """Décalage RIT (« J ») ou XIT / ΔTX (« Z ») en Hz, entier borné : jamais d'autre valeur vers rigctld."""
        letter = {"RIT": "J", "XIT": "Z"}.get(which)
        if letter is None:
            raise ValueError(f"décalage inconnu : {which!r}")
        if isinstance(hz, bool) or not isinstance(hz, int) or not -OFFSET_MAX_HZ <= hz <= OFFSET_MAX_HZ:
            raise ValueError(f"décalage invalide (entier de {-OFFSET_MAX_HZ} à {OFFSET_MAX_HZ} Hz) : {hz!r}")
        await self._command(f"{letter} {hz}")

    async def switch_vox_off(self) -> None:
        """Arrête le VOX du poste. C'est la SEULE écriture du VOX permise à la station : elle ne peut jamais le mettre en
        marche (un VOX en marche peut faire émettre le poste sans commande ; décision de l'utilisateur, 2026-11-19)."""
        await self._command("U VOX 0")

    async def set_func(self, name: str, on: bool) -> None:
        """Met en ou hors service une fonction de la liste WRITABLE_FUNCS (NR, NB, IP+, compresseur, tuner)."""
        if name not in WRITABLE_FUNCS:
            raise ValueError(f"fonction non modifiable : {name!r}")
        if not isinstance(on, bool):
            raise ValueError(f"état invalide (vrai ou faux attendu) : {on!r}")
        await self._command(f"U {name} {1 if on else 0}")

    async def set_mode(self, mode: str, passband_hz: int = 0) -> None:
        """passband_hz = 0 : pas de largeur choisie, envoie `self.mode_width` (fiche du poste, posée par PttController :
        0 = largeur « normale » du backend, -1 = largeur inchangée, Hamlib RIG_PASSBAND_NOCHANGE ; étape 402)."""
        if not isinstance(mode, str) or not MODE_RE.fullmatch(mode):
            raise ValueError(f"mode invalide : {mode!r}")
        if isinstance(passband_hz, bool) or not isinstance(passband_hz, int) or not 0 <= passband_hz <= 20_000:
            raise ValueError(f"largeur de filtre invalide : {passband_hz!r}")
        if passband_hz == 0:
            passband_hz = self.mode_width
        await self._command(f"M {mode} {passband_hz}")
