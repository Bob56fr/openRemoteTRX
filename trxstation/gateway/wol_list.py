# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Liste des équipements à réveiller (Wake-on-LAN) envoyée aux OPÉRATEURS (étape 428, demande de l'utilisateur du
2026-11-30) : l'application la garde dans le téléphone pour pouvoir rallumer la station éteinte.

  * source : `wol.json` à côté de station.toml (menu 8.6 de la console), relu dès qu'il change (toutes les 2 s) ;
    chaque connexion d'opérateur reçoit la nouvelle liste (`wol_devices`) ;
  * la station s'y met d'office (sa carte réseau, marquée `station`) : c'est elle qu'on veut pouvoir rallumer ;
  * `wake(mac)` : paquet magique envoyé PAR LA STATION, seulement vers un équipement de la liste.
Rien ici ne touche au poste ni à l'émission ; une erreur ne fait jamais quitter la passerelle.
"""
from __future__ import annotations

import asyncio
import logging
import socket
from collections.abc import Callable
from pathlib import Path

from .. import wol

log = logging.getLogger(__name__)
POLL_S = 2.0
PROBE_KEEP_S = 3.0
OWN_RETRY_S = 300.0


def station_name() -> str:
    return wol.clean_name(socket.gethostname()[:wol.NAME_MAX]) or "Station"


class WolList:
    def __init__(self, path: Path, *, name: str | None = None):
        self.path = Path(path)
        self.name = name or station_name()
        self.own: tuple[str, bool | None, bool | None] | None = None   # (MAC, Wi-Fi ?, WoL armé ?) de la station
        self._probe_lock = asyncio.Lock()
        self._probed: tuple[float, dict[str, str]] | None = None
        self.own_ip = ""
        self._listeners: list[Callable[[list[dict]], None]] = []
        self._mtime = self._stat()
        self._devices = wol.load(self.path)

    def _stat(self) -> float | None:
        try:
            return self.path.stat().st_mtime
        except OSError:
            return None

    def devices(self) -> list[dict]:
        """Liste envoyée aux clients : station en tête, puis les équipements du menu 8.6 (nom, MAC, adresse)."""
        own_mac = self.own[0] if self.own else None
        wifi = self.own[1] if self.own else None
        armed = self.own[2] if self.own else None
        out: list[dict] = []
        station = None
        for d in self._devices:
            entry = {"name": d.name, "mac": d.mac, "ip": d.ip, "station": d.mac == own_mac, "ping": d.ping}
            if entry["station"]:
                entry.update(ip=d.ip or self.own_ip, ping=True, wifi=wifi, wol_armed=armed)
                station = entry
            else:
                out.append(entry)
        if station is None and own_mac:
            station = {"name": self.name, "mac": own_mac, "ip": self.own_ip, "station": True, "ping": True, "wifi": wifi,
                       "wol_armed": armed}
        return ([station] if station else []) + out

    def add_listener(self, fn: Callable[[list[dict]], None]) -> None:
        self._listeners.append(fn)

    def remove_listener(self, fn: Callable[[list[dict]], None]) -> None:
        if fn in self._listeners:
            self._listeners.remove(fn)

    def _notify(self) -> None:
        devices = self.devices()
        for fn in list(self._listeners):
            try:
                fn(devices)
            except Exception:                       # une connexion fautive ne gêne pas les autres
                log.debug("envoi de la liste Wake-on-LAN impossible", exc_info=True)

    def poll(self) -> bool:
        """Vrai si la liste envoyée aux clients a changé (wol.json modifié par la console)."""
        mtime = self._stat()
        if mtime == self._mtime:
            return False
        before = self.devices()
        self._mtime, self._devices = mtime, wol.load(self.path)
        if self.devices() == before:
            return False
        log.info("liste Wake-on-LAN relue : %d équipement(s)", len(self._devices))
        self._notify()
        return True

    def station(self) -> dict | None:
        return next((d for d in self.devices() if d["station"]), None)

    def ready_for_shutdown(self) -> str:
        """"" si la station peut être éteinte à distance (carte filaire, Wake-on-LAN armé), sinon le motif."""
        own = self.station()
        if own is None:
            return "host_wol_unknown"
        if own.get("wifi") is not False:
            return "host_wol_wifi"
        if own.get("wol_armed") is not True:
            return "host_wol_unarmed"
        return ""

    async def probe(self, now: float | None = None) -> dict[str, str]:
        """État de chaque équipement (`on`, `off`, `unknown`) ; la station répond toujours. Une sonde à la fois,
        résultat gardé 3 s (plusieurs fenêtres ouvertes ne multiplient pas les pings)."""
        loop = asyncio.get_running_loop()
        now = loop.time() if now is None else now
        async with self._probe_lock:
            if self._probed is not None and now - self._probed[0] < PROBE_KEEP_S:
                return self._probed[1]
            own_mac = self.own[0] if self.own else None
            others = [d for d in self._devices if d.mac != own_mac]
            answered = await wol.probe_many(sorted({d.ip for d in others if d.ip}))
            result = wol.states(others, answered)
            if own_mac:
                result[own_mac] = "on"
            self._probed = (now, result)
            return result

    def set_own(self, own: tuple[str, bool | None, bool | None] | None, ip: str) -> bool:
        if (own, ip) == (self.own, self.own_ip):
            return False
        self.own, self.own_ip = own, ip
        self._notify()
        return True

    def find(self, mac: str) -> dict | None:
        mac = wol.parse_mac(mac) or ""
        return next((d for d in self.devices() if d["mac"] == mac), None)

    def wake(self, mac: str) -> tuple[str, int] | None:
        """(nom, nombre d'envois réussis) ; None si la MAC n'est pas dans la liste (jamais une MAC quelconque)."""
        device = self.find(mac)
        if device is None:
            return None
        return device["name"], wol.send_magic(device["mac"], wol.broadcasts(wol.local_address(), device["ip"]))

    async def resolve_own(self) -> bool:
        ip = await asyncio.to_thread(wol.local_address)
        own = await asyncio.to_thread(wol.own_interface, ip) if ip else None
        self.set_own(own, ip if own else "")
        return own is not None

    async def run(self, stop: asyncio.Event) -> None:
        next_own = 0.0
        loop = asyncio.get_running_loop()
        while not stop.is_set():
            try:
                if loop.time() >= next_own:
                    found = await self.resolve_own()
                    next_own = loop.time() + (OWN_RETRY_S * 6 if found else OWN_RETRY_S)
                self.poll()
            except Exception:
                log.debug("liste Wake-on-LAN : erreur passagère", exc_info=True)
            try:
                await asyncio.wait_for(stop.wait(), POLL_S)
            except asyncio.TimeoutError:
                pass
