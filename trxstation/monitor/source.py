# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Sources de données de trx-monitor : fichier d'état de la passerelle, mode sûr, matériel.

Lecture seule. La fraîcheur de la passerelle se juge sur le changement de `seq`
(horloge monotone locale), comme dans le superviseur.
"""
from __future__ import annotations

import json
import os
import socket
import sys
import time
from collections.abc import Callable
from pathlib import Path

from .. import hostinfo
from ..cpu_temp import cpu_celsius
from ..online import read_ntfy
from ..status import GatewayWatch, read_status
from ..supervisor.state import StateStore
from .model import Snapshot, SystemInfo


def _read_float(path: Path, scale: float = 1.0) -> float | None:
    try:
        return float(path.read_text().split()[0]) / scale
    except (OSError, ValueError, IndexError):
        return None


def read_system_info(proc: str = "/proc", sys_root: str = "/sys", cpu: hostinfo.CpuMeter | None = None) -> SystemInfo:
    """Température du PROCESSEUR (cpu_temp.py), charge, mémoire libre, disponibilité (Linux ; champs None ailleurs),
    nom de l'ordinateur (partout). `cpu` : compteur gardé d'un appel à l'autre (`hostinfo.CpuMeter`, Linux et Windows) :
    utilisation du processeur en % de TOUS les cœurs entre deux lectures (None à la première). Sous Windows (pas de
    /proc), mémoire libre et durée de marche viennent de `hostinfo`."""
    mem = None
    try:
        for line in (Path(proc) / "meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                mem = int(line.split()[1]) / 1024.0
                break
    except (OSError, ValueError, IndexError):
        pass
    uptime = _read_float(Path(proc) / "uptime")
    if sys.platform.startswith("win") and proc == "/proc":       # Windows : mêmes mesures que la synthèse du matériel
        ram = hostinfo.memory()
        mem = ram[1] * (1 - ram[0] / 100) / 1048576 if ram else None
        uptime = hostinfo.uptime_s()
    return SystemInfo(temp_c=cpu_celsius(sys_root), load1=_read_float(Path(proc) / "loadavg"),
                      mem_available_mb=mem, uptime_s=uptime, host=_host_name(),
                      cpu_pct=cpu.read() if cpu is not None else None, cpu_count=os.cpu_count())


def _host_name() -> str | None:
    try:
        return socket.gethostname().split(".")[0][:40] or None
    except OSError:
        return None


def read_presence(path: Path) -> dict | None:
    """Résumé du module de présence (status.json : jamais de clé ni de fréquence d'ami) ; None si absent."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


class StatusSource:
    def __init__(self, status_path: str | Path, state_dir: str | Path, stale_after_s: float = 2.0, *,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 system_reader: Callable[[], SystemInfo] | None = None,
                 usb_reader: Callable[[], object] | None = None, host_reader: Callable[[], object] | None = None):
        self.status_path = Path(status_path)
        self.store = StateStore(state_dir)           # utilisé en lecture seule (safe_mode())
        self.presence_path = Path(state_dir) / "presence" / "status.json"   # module « presence » (sans clé)
        self.monlink_path = Path(state_dir) / "monlink" / "status.json"     # module « monlink » (sans clé)
        self.sdr_path = Path(state_dir) / "sdr" / "status.json"             # module « sdr » (état du récepteur)
        self.diffusion_path = Path(state_dir) / "diffusion" / "status.json" # module « diffusion » (sans secret)
        self.state_dir = Path(state_dir)                                     # alertes ntfy : state_dir/ntfy/*.json
        self.watch = GatewayWatch(stale_after_s)
        if system_reader is None:                     # un compteur par source : % du processeur entre deux lectures
            meter = hostinfo.CpuMeter()
            system_reader = lambda: read_system_info(cpu=meter)      # noqa: E731
        self.clock, self.sleep, self.system_reader = clock, sleep, system_reader
        self.usb_reader = usb_reader                 # ports USB (usbcheck.cached_reader), None : pas de ligne
        self.host_reader = host_reader               # veille et démarrage (hostcheck.cached_reader), None : pas de ligne

    def poll(self) -> Snapshot:
        status = read_status(self.status_path)
        now = self.clock()
        self.watch.update(status, now)
        return Snapshot(status=status, gateway_fresh=self.watch.fresh(now),
                        stale_s=self.watch.age(now) if status is not None else None,
                        safe_mode=self.store.safe_mode(), system=self.system_reader(),
                        presence=read_presence(self.presence_path), monlink=read_presence(self.monlink_path),
                        sdr=read_presence(self.sdr_path), diffusion=read_presence(self.diffusion_path),
                        ntfy=read_ntfy(self.state_dir), usb=self.usb_reader() if self.usb_reader else None,
                        host_checks=self.host_reader() if self.host_reader else None)

    def poll_once(self, wait_s: float = 0.6) -> Snapshot:
        """Pour une capture unique (--once) : deux lectures espacées ; figée si `seq` n'a pas bougé."""
        first = self.poll()
        if first.status is None:
            return first
        self.sleep(wait_s)
        second = self.poll()
        if second.status is not None and second.status.seq != first.status.seq:
            return second
        return Snapshot(status=second.status, gateway_fresh=False, stale_s=wait_s,
                        safe_mode=second.safe_mode, system=second.system, presence=second.presence,
                        monlink=second.monlink, sdr=second.sdr, diffusion=second.diffusion, ntfy=second.ntfy, usb=second.usb)
