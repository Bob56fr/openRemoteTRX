# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Reconnaître le poste branché (installation express, lot E1a, étape 558 ; cahier § 5.2). JAMAIS d'émission.

Ordre :
1. postes QUALIFIÉS : port dont l'identité USB correspond à la liste ;
2. sinon détection GÉNÉRIQUE sur chaque port USB : une seule lecture d'identification par famille et par débit
   (« ID; » pour Yaesu / Kenwood, CI-V « 19 00 » diffusé pour Icom), réponse cherchée dans la liste ;
3. confirmation par un rigctld temporaire (fréquence, mode, PTT) : poste trouvé EN ÉMISSION = ordre de retour en
   réception (T 0), détection arrêtée, assistant guidé ;
4. carte son : celle du même boîtier que le port de commande (topology.py), une en capture et une en lecture.

Sécurité : chaque port est ouvert RTS et DTR à zéro AVANT l'ouverture (`spectrum.probe.open_serial` ; un réglage
« USB SEND » du poste sur une de ces lignes le mettrait en émission) ; le rigctld de confirmation reçoit
`rts_state=OFF` et `dtr_state=OFF` ; seules des LECTURES partent vers le poste, plus l'ordre T 0 qui ne peut que
couper. Tout échec mène à l'assistant guidé (Outcome.reason), jamais à une configuration devinée.
"""
from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field

from .. import __version__
from . import ListedRig, RigList
from .topology import SerialPort, SoundCard

GENERIC_SPEEDS = (115200, 38400, 19200, 9600, 4800)
SAFE_CONF = ("rts_state=OFF", "dtr_state=OFF")
_ID_RE = re.compile(rb"ID[0-9]{3,4};")

# Raisons du repli vers l'assistant guidé (clés express.reason.<code> des textes de l'outil)
NO_PORT, NOT_FOUND, SEVERAL, TOO_OLD, SILENT, KEYED, NO_AUDIO = (
    "no_port", "not_found", "several", "too_old", "silent", "keyed", "no_audio")
# Raisons pour lesquelles un pilote USB peut être en cause : les pilotes sont alors relus (drivers.issues)
DRIVER_REASONS = (NO_PORT, NOT_FOUND, SILENT)


@dataclass(frozen=True)
class Reply:
    kind: str           # civ | ascii
    value: str          # adresse CI-V en hexadécimal (« B6 ») ou réponse « ID0761; »


@dataclass
class Found:
    rig: ListedRig
    port: SerialPort
    speed: int
    freq: str = ""
    mode: str = ""
    capture: str = ""
    playback: str = ""


@dataclass
class Outcome:
    found: Found | None = None
    reason: str = ""                     # vide = installation express possible
    detail: str = ""                     # précision technique (poste, port, débit)
    notes: list[str] = field(default_factory=list)
    drivers: list = field(default_factory=list)   # drivers.Issue : pilote USB manquant ou ancien (Windows, étape 566)

    @property
    def ok(self) -> bool:
        return self.found is not None and not self.reason


def version_key(text: str) -> tuple[int, ...]:
    try:
        return tuple(int(p) for p in text.split("."))
    except ValueError:
        return (0,)


# ------------------------------------------------------------------ correspondances

def usb_matches(rig: ListedRig, port: SerialPort) -> bool:
    """Le port porte l'identité USB d'un poste qualifié (le nom de produit n'est comparé que s'il est connu)."""
    if rig.express is None or port.usb is None:
        return False
    for m in rig.express.usb:
        if (m.vid, m.pid) != (port.usb.vid, port.usb.pid):
            continue
        if m.interface and m.interface != port.usb.interface:
            continue
        if m.product and port.product and m.product != port.product:
            continue
        return True
    return False


def ident_of(rig: ListedRig) -> Reply | None:
    if rig.express is not None:
        e = rig.express
        return Reply("civ", f"{e.civ_address:02X}") if e.ident == "civ" else Reply("ascii", e.cat_id)
    if rig.ident == "civ":
        return Reply("civ", f"{rig.civ_address:02X}")
    if rig.ident == "ascii":
        return Reply("ascii", rig.cat_id)
    return None


def rigs_for(reply: Reply, rig_list: RigList) -> list[ListedRig]:
    return [r for r in rig_list.rigs if ident_of(r) == reply]


# ------------------------------------------------------------------ lecture d'identification (port ouvert RTS / DTR bas)

def serial_probe(device: str, speed: int, *, opener: Callable | None = None, timeout: float = 0.6) -> list[Reply]:
    """Réponses d'identification de ce port à ce débit ; [] si le port ne s'ouvre pas ou ne répond pas."""
    from ..spectrum.civ import BROADCAST
    from ..spectrum.probe import CivPort, open_serial
    try:
        ser = (opener or open_serial)(device, speed)
    except (ImportError, OSError, ValueError):
        return []
    replies: list[Reply] = []
    try:
        ser.reset_input_buffer()
        ser.write(b";ID;")                                    # « ; » vide d'abord un reste de commande
        buf, end = b"", time.monotonic() + timeout
        while time.monotonic() < end and not _ID_RE.search(buf):
            buf += ser.read(ser.in_waiting or 1)
        match = _ID_RE.search(buf)
        if match:
            replies.append(Reply("ascii", match.group(0).decode("ascii")))
        ser.reset_input_buffer()
        address = CivPort(ser, 0, controller=0xE0).identify(to=BROADCAST, timeout=timeout)
        if address is not None:
            replies.append(Reply("civ", f"{address:02X}"))
    except (OSError, ValueError):
        pass
    finally:
        try:
            ser.close()
        except (OSError, ValueError):
            pass
    return replies


# ------------------------------------------------------------------ détection

Probe = Callable[[str, int], list[Reply]]
# link(model, port, speed) -> gestionnaire de contexte qui donne query(cmd) -> (code, valeur) sur un rigctld temporaire
Link = Callable[[int, str, int], AbstractContextManager]


def _confirm(rig: ListedRig, port: SerialPort, speed: int, link: Link) -> tuple[str, Found | None, str]:
    """(raison, trouvé, détail) après lecture par rigctld ; raison vide = poste confirmé en réception."""
    try:
        with link(rig.model, port.device, speed) as query:
            values = {}
            for key, cmd in (("ptt", "t"), ("freq", "f"), ("mode", "m")):
                code, value = query(cmd)
                if code != 0:
                    return SILENT, None, f"{rig.name}, {port.device}, {speed} : « {cmd} » RPRT {code}"
                if key == "ptt" and value != "0":             # PTT lu en premier : coupé AVANT toute autre lecture
                    query("T 0")                              # on ne peut que couper
                    return KEYED, None, f"{rig.name}, {port.device}"
                values[key] = value
    except Exception as exc:                                  # rigctld absent, arrêté, délai : assistant guidé
        return SILENT, None, f"{rig.name}, {port.device}, {speed} : {exc}"
    return "", Found(rig, port, speed, values["freq"], values["mode"]), ""


def _audio(found: Found, captures: Iterable[SoundCard], playbacks: Iterable[SoundCard]) -> bool:
    rule = found.rig.express.audio if found.rig.express is not None else "usb_sibling"
    if rule != "usb_sibling" or not found.port.group:
        return False
    cap = [c.name for c in captures if c.group == found.port.group]
    play = [c.name for c in playbacks if c.group == found.port.group]
    if len(cap) != 1 or len(play) != 1:
        return False
    found.capture, found.playback = cap[0], play[0]
    return True


def detect(rig_list: RigList, ports: list[SerialPort], captures: list[SoundCard], playbacks: list[SoundCard], *,
           probe: Probe = serial_probe, link: Link, station_version: str = __version__) -> Outcome:
    usb_ports = [p for p in ports if p.usb is not None]
    if not usb_ports:
        return Outcome(reason=NO_PORT)
    qualified = [(r, p) for p in usb_ports for r in rig_list.rigs if r.category == "qualifie" and usb_matches(r, p)]
    candidates: list[tuple[ListedRig, SerialPort, int]] = []
    if qualified:
        if len({p.device for _, p in qualified}) > 1:
            return Outcome(reason=SEVERAL, detail=", ".join(sorted({r.name for r, _ in qualified})))
        rig, port = qualified[0]
        expected = ident_of(rig)
        for speed in rig.express.speeds:
            if expected in probe(port.device, speed):
                candidates.append((rig, port, speed))
                break
        else:
            return Outcome(reason=SILENT, detail=f"{rig.name}, {port.device}")
    else:
        for port in usb_ports:
            for speed in GENERIC_SPEEDS:
                found = [r for reply in probe(port.device, speed) for r in rigs_for(reply, rig_list)]
                if found:
                    candidates += [(r, port, speed) for r in found]
                    break
        if not candidates:
            return Outcome(reason=NOT_FOUND)
        if len(candidates) > 1:
            return Outcome(reason=SEVERAL, detail=", ".join(sorted({r.name for r, _, _ in candidates})))
    rig, port, speed = candidates[0]
    if version_key(station_version) < version_key(rig.station_min):
        return Outcome(reason=TOO_OLD, detail=f"{rig.name} : {rig.station_min}")
    reason, found, detail = _confirm(rig, port, speed, link)
    if found is None:
        return Outcome(reason=reason, detail=detail)
    if not _audio(found, captures, playbacks):
        return Outcome(found=found, reason=NO_AUDIO, detail=f"{rig.name}, {port.device}")
    return Outcome(found=found)
