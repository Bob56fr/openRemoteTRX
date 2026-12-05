# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Destinations du journal de trafic (lot J6, cahier § 9, mode A : la station fait référence et POUSSE chaque QSO
validé vers les logiciels et services de l'opérateur).

Deux familles :
- « adif_udp » : un enregistrement ADIF par datagramme UDP vers un logiciel d'un PC (Log4OM, connexion entrante
  ADIF_MESSAGE, ou tout logiciel qui lit l'ADIF par UDP). UDP n'a pas d'accusé de réception : la socket est
  « connectée » puis on attend un court instant l'erreur ICMP qui arrive quand le PC ou le port est fermé (port
  inaccessible, hôte injoignable) ; sans erreur, le QSO est compté comme envoyé. Sur un réseau local, un PC éteint
  est en général vu (pas de réponse ARP) ; derrière un routeur, ce n'est pas garanti (docs/protocole-journal.md).
- « wavelog » : API HTTP de Wavelog et Cloudlog (même API) avec une clé lecture + écriture : `api/auth/<clé>`,
  `api/station_info/<clé>`, `api/qso` (JSON : key, station_profile_id, type "adif", string).

Les réglages (clé comprise) sont dans `journal.key`, champ « destinations », écrit par la console (menu 5.7) ; une
clé n'apparaît jamais dans un message, un journal, un rapport ni une réponse à un client. Aucun envoi ne touche au
poste. Erreurs : `DeliveryFailed(kind)`, kind = "network" (injoignable, PC éteint, délai), "auth" (clé refusée ou en
lecture seule), "rejected" (le service refuse CE QSO : pas de nouvel essai), "format" (réponse illisible).
"""
from __future__ import annotations

import errno
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass

from . import adif

AGENT = "openRemoteTRX"
SOFTWARE = ("log4om", "adif_udp", "wavelog", "cloudlog")
KIND = {"log4om": "adif_udp", "adif_udp": "adif_udp", "wavelog": "wavelog", "cloudlog": "wavelog"}
NAMES = {"log4om": "Log4OM", "adif_udp": "ADIF UDP", "wavelog": "Wavelog", "cloudlog": "Cloudlog"}
MAX_DESTINATIONS = 8
DEFAULT_UDP_PORT = 2240
UDP_FIRST_WAIT_S = 4.0         # premier envoi d'une passe : le temps d'une résolution ARP manquée (PC éteint)
UDP_NEXT_WAIT_S = 0.3
HTTP_TIMEOUT_S = 10.0
MAX_ANSWER = 65_536
TEST_CALL = "TEST"

_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_HOST = re.compile(r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,62})(?:\.[A-Za-z0-9-]{1,63})*\.?|[0-9A-Fa-f:.]{2,45})$")

Opener = Callable[..., object]


class DestError(ValueError):
    pass


class DeliveryFailed(Exception):
    def __init__(self, kind: str, message: str = "") -> None:
        super().__init__(message or kind)
        self.kind = kind


@dataclass(frozen=True)
class Destination:
    id: str
    software: str
    activity: str = "ra"
    enabled: bool = True
    host: str = ""
    port: int = 0
    url: str = ""
    key: str = ""
    station_id: int = 0

    @property
    def kind(self) -> str:
        return KIND[self.software]

    @property
    def where(self) -> str:
        """Adresse montrée à l'opérateur (jamais la clé)."""
        if self.kind == "adif_udp":
            return f"{self.host}:{self.port}"
        return self.url

    @property
    def label(self) -> str:
        return f"{NAMES[self.software]} ({self.where})"

    def to_json(self) -> dict:
        d = asdict(self)
        keep = ("host", "port") if self.kind == "adif_udp" else ("url", "key", "station_id")
        return {k: v for k, v in d.items() if k in ("id", "software", "activity", "enabled") or k in keep}


def clean_url(url: str) -> str:
    """Adresse d'un Wavelog / Cloudlog : http(s)://hôte[:port][/chemin], sans « /index.php » ni barre finale."""
    u = (url or "").strip()
    if u and "://" not in u:
        u = "https://" + u
    p = urllib.parse.urlsplit(u)
    if (p.scheme not in ("http", "https") or not p.hostname or p.username or p.password or p.query or p.fragment
            or len(u) > 200 or any(c.isspace() for c in u)):
        raise DestError("adresse attendue : https://mon-wavelog.exemple.org")
    path = p.path.rstrip("/")
    if path.endswith("/index.php"):
        path = path[: -len("/index.php")]
    return urllib.parse.urlunsplit((p.scheme, p.netloc, path, "", ""))


def check(d: Destination) -> Destination:
    if not _ID.match(d.id):
        raise DestError(f"destination {d.id!r} : identifiant mal formé")
    if d.software not in SOFTWARE:
        raise DestError(f"destination {d.id} : logiciel inconnu {d.software!r}")
    if d.activity not in ("ra", "cb"):
        raise DestError(f"destination {d.id} : activité ra ou cb")
    if not isinstance(d.enabled, bool):
        raise DestError(f"destination {d.id} : enabled vrai ou faux")
    if d.kind == "adif_udp":
        if not isinstance(d.host, str) or not _HOST.match(d.host) or len(d.host) > 253:
            raise DestError(f"destination {d.id} : adresse du PC mal formée")
        if isinstance(d.port, bool) or not isinstance(d.port, int) or not 1 <= d.port <= 65535:
            raise DestError(f"destination {d.id} : port entre 1 et 65535")
        return d
    if d.activity != "ra":                       # un journal CB ne part jamais vers un service radioamateur
        raise DestError(f"destination {d.id} : {NAMES[d.software]} ne reçoit que le journal radioamateur")
    if not isinstance(d.key, str) or not d.key.strip() or len(d.key) > 128 or any(c.isspace() for c in d.key):
        raise DestError(f"destination {d.id} : clé d'API mal formée")
    if isinstance(d.station_id, bool) or not isinstance(d.station_id, int) or not 1 <= d.station_id <= 10**9:
        raise DestError(f"destination {d.id} : profil de station (station_id) attendu")
    url = clean_url(d.url if isinstance(d.url, str) else "")
    return Destination(d.id, d.software, d.activity, d.enabled, url=url, key=d.key, station_id=d.station_id)


def parse(items) -> list[Destination]:
    """Champ « destinations » de journal.key ; DestError si une fiche est mal formée."""
    if items is None:
        return []
    if not isinstance(items, list) or len(items) > MAX_DESTINATIONS:
        raise DestError(f"destinations : liste de {MAX_DESTINATIONS} fiches au plus")
    out: list[Destination] = []
    for it in items:
        if not isinstance(it, dict):
            raise DestError("destinations : fiche mal formée")
        known = {"id", "software", "activity", "enabled", "host", "port", "url", "key", "station_id"}
        if set(it) - known:
            raise DestError(f"destination : champs inconnus {sorted(set(it) - known)}")
        try:
            d = Destination(**it)
        except TypeError:
            raise DestError("destination : id et software obligatoires") from None
        out.append(check(d))
    if len({d.id for d in out}) != len(out):
        raise DestError("destinations : identifiants en double")
    return out


def new_id(software: str, existing: Iterable[str]) -> str:
    taken = set(existing)
    n = 1
    while f"{software.replace('_', '-')}-{n}" in taken:
        n += 1
    return f"{software.replace('_', '-')}-{n}"


# ------------------------------------------------------------------------------------------- ADIF par UDP
_UNREACHABLE = {errno.ECONNREFUSED, errno.EHOSTUNREACH, errno.ENETUNREACH, getattr(errno, "EHOSTDOWN", -1),
                getattr(errno, "WSAECONNRESET", 10054), getattr(errno, "WSAEHOSTUNREACH", 10065),
                getattr(errno, "WSAENETUNREACH", 10051)}


def send_udp(host: str, port: int, payload: bytes, wait_s: float = UDP_FIRST_WAIT_S) -> None:
    """Un datagramme ; DeliveryFailed("network") si le PC ou le port se signale fermé pendant `wait_s`."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_DGRAM)
    except OSError:
        raise DeliveryFailed("network", "adresse introuvable") from None
    fam, typ, proto, _, addr = infos[0]
    sock = socket.socket(fam, typ, proto)
    try:
        sock.connect(addr)
        sock.send(payload)
        sock.settimeout(wait_s)
        try:
            sock.recv(512)                      # aucune réponse attendue : seule une erreur ICMP arrive ici
        except (socket.timeout, TimeoutError):
            return
    except OSError as exc:
        if isinstance(exc, (ConnectionRefusedError, ConnectionResetError)) or exc.errno in _UNREACHABLE:
            raise DeliveryFailed("network", "PC ou port fermé") from None
        raise DeliveryFailed("network", type(exc).__name__) from None
    finally:
        sock.close()


# ------------------------------------------------------------------------------------------- Wavelog / Cloudlog
def _http(opener: Opener, url: str, body: dict | None = None) -> tuple[int, bytes]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"User-Agent": AGENT, "Accept": "application/json, text/xml"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with opener(req, timeout=HTTP_TIMEOUT_S) as resp:
            return getattr(resp, "status", 200), resp.read(MAX_ANSWER)
    except urllib.error.HTTPError as exc:      # l'adresse contient la clé : jamais dans un message
        try:
            return exc.code, exc.read(MAX_ANSWER)
        except Exception:
            return exc.code, b""
    except OSError as exc:
        raise DeliveryFailed("network", type(exc).__name__) from None


def _api(url: str, name: str, key: str = "") -> str:
    return f"{url}/index.php/api/{name}" + (f"/{urllib.parse.quote(key, safe='')}" if key else "")


def wavelog_auth(url: str, key: str, opener: Opener = urllib.request.urlopen) -> str:
    """Droits de la clé : "rw" ; DeliveryFailed("auth") si refusée ou en lecture seule ("readonly" dans le message)."""
    code, raw = _http(opener, _api(url, "auth", key))
    if code in (401, 403):
        raise DeliveryFailed("auth", "clé refusée")
    if code >= 400:
        raise DeliveryFailed("network" if code >= 500 else "format", f"HTTP {code}")
    rights = status = ""
    try:
        root = ET.fromstring(raw)
        rights = (root.findtext("rights") or "").strip().lower()
        status = (root.findtext("status") or root.findtext("message") or "").strip().lower()
    except ET.ParseError:
        try:
            j = json.loads(raw)
            rights = str(j.get("rights", "")).lower()
            status = str(j.get("status", j.get("message", ""))).lower()
        except (ValueError, AttributeError):
            raise DeliveryFailed("format", "réponse illisible") from None
    if "invalid" in status or "not found" in status or "disabled" in status or not rights:
        raise DeliveryFailed("auth", "clé refusée")
    if "w" not in rights:
        raise DeliveryFailed("auth", "readonly")
    return "rw"


def wavelog_stations(url: str, key: str, opener: Opener = urllib.request.urlopen) -> list[dict]:
    """Profils de station du compte : [{id, name, callsign, gridsquare, active}]."""
    code, raw = _http(opener, _api(url, "station_info", key))
    if code in (401, 403):
        raise DeliveryFailed("auth", "clé refusée")
    if code >= 400:
        raise DeliveryFailed("network" if code >= 500 else "format", f"HTTP {code}")
    try:
        items = json.loads(raw)
    except ValueError:
        raise DeliveryFailed("format", "réponse illisible") from None
    if isinstance(items, dict):
        items = [items]
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        try:
            sid = int(it.get("station_id"))
        except (TypeError, ValueError):
            continue
        out.append({"id": sid, "name": str(it.get("station_profile_name") or "")[:60],
                    "callsign": str(it.get("station_callsign") or "")[:20],
                    "gridsquare": str(it.get("station_gridsquare") or "")[:10],
                    "active": str(it.get("station_active") or "") in ("1", "true", "True")})
    return out


def wavelog_send(url: str, key: str, station_id: int, record: str,
                 opener: Opener = urllib.request.urlopen) -> str:
    """Un QSO ; "created" ou "duplicate" (déjà présent : compté comme envoyé)."""
    code, raw = _http(opener, _api(url, "qso"), {"key": key, "station_profile_id": str(station_id),
                                                 "type": "adif", "string": record})
    try:
        answer = json.loads(raw) if raw else {}
    except ValueError:
        answer = {}
    if not isinstance(answer, dict):
        answer = {}
    text = " ".join(str(answer.get(k, "")) for k in ("status", "reason", "message", "messages")).lower()
    if "dupe" in text or "duplicate" in text:
        return "duplicate"
    if code in (401, 403) or ("key" in text and ("invalid" in text or "missing" in text or "rights" in text)):
        raise DeliveryFailed("auth", "clé refusée")
    if code >= 500:
        raise DeliveryFailed("network", f"HTTP {code}")
    if 200 <= code < 300 and str(answer.get("status", "created")).lower() in ("created", "ok", "success"):
        return "created"
    if code >= 400 or str(answer.get("status", "")).lower() in ("failed", "abort", "error"):
        raise DeliveryFailed("rejected", (str(answer.get("reason", "")) or f"HTTP {code}")[:120])
    raise DeliveryFailed("format", "réponse illisible")


# ------------------------------------------------------------------------------------------- envoi
def record(q: dict, d: Destination) -> str:
    """Enregistrement ADIF d'un QSO pour cette destination (une ligne, terminée par <EOR>)."""
    fields = adif.qso_fields(q)
    if d.kind == "wavelog":                     # Wavelog prend l'indicatif de son profil de station
        fields = [(n, v) for n, v in fields if n != "STATION_CALLSIGN"]
    return adif.encode_record(fields).strip()


def send(d: Destination, q: dict, *, opener: Opener = urllib.request.urlopen,
         wait_s: float = UDP_FIRST_WAIT_S) -> str:
    """Envoie un QSO : "sent", "created" ou "duplicate" ; DeliveryFailed sinon."""
    rec = record(q, d)
    if d.kind == "adif_udp":
        send_udp(d.host, d.port, rec.encode("utf-8"), wait_s)
        return "sent"
    return wavelog_send(d.url, d.key, d.station_id, rec, opener)


def test_qso(now_ms: int | None = None, *, callsign: str = "", locator: str = "") -> dict:
    """QSO d'essai (indicatif TEST, cahier § 10 « Tester ») : à supprimer ensuite dans le logiciel cible."""
    q = {"id": "0" * 32, "call": TEST_CALL, "time_on_ms": int(now_ms if now_ms is not None else time.time() * 1000),
         "freq_hz": 14_200_000, "mode": "SSB", "submode": "USB", "rst_sent": "59", "rst_rcvd": "59",
         "comment": "openRemoteTRX test", "activity": "ra", "origin": "manual"}
    if callsign:
        q["station_callsign"] = callsign
    if locator:
        q["my_gridsquare"] = locator
    return q
