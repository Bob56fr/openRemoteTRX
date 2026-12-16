# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Où sont branchés les ports série et les cartes son (installation express, lot E1a, étape 558) : LECTURE seule.

But : trouver la carte son DU poste, celle qui est dans le même boîtier que son port de commande (règle `usb_sibling`
de la liste des postes, docs/installation-express-cahier-des-charges.md § 5.1). Chaque port et chaque carte reçoit un
« groupe » :
- Linux : le concentrateur USB qui porte directement le périphérique (ex. « 3-2 » pour « 3-2.1 »), et seulement si ce
  concentrateur n'est pas un port racine du PC et ne porte RIEN d'autre que des périphériques à port série ou à son
  (un concentrateur du PC qui porte aussi une souris ou un clavier n'est pas le boîtier d'un poste : Raspberry Pi) ;
- Windows : l'identifiant de conteneur (ContainerId) que Windows donne à tous les périphériques d'un même appareil
  physique ; celui du PC lui-même ({00000000-0000-0000-FFFF-FFFFFFFFFFFF}) ne compte pas.
Groupe vide = inconnu : aucune carte son n'est alors choisie toute seule.

Aucun port n'est ouvert ici (ouvrir un port série peut lever RTS / DTR, donc un PTT).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .. import usbports
from ..ports import list_serial_ports

PC_CONTAINER = "{00000000-0000-0000-ffff-ffffffffffff}"
_USB_DEVICE_RE = re.compile(r"\d+-\d+(?:\.\d+)*")           # « 3-2.1 » : bus-port.port…
_COM_RE = re.compile(r"\((COM\d+)\)")
_HW_RE = re.compile(r"hw:(\d+)")


@dataclass(frozen=True)
class SerialPort:
    device: str                         # COM6, /dev/serial/by-id/…
    usb: usbports.UsbIdentity | None
    product: str = ""                   # nom de produit USB (Linux) ; "" si inconnu
    group: str = ""


@dataclass(frozen=True)
class SoundCard:
    name: str                           # nom tel que la station l'écrit dans [audio] (PortAudio, sinon ALSA)
    kind: str                           # capture | playback
    group: str = ""


# ------------------------------------------------------------------ Linux (sysfs)

def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _usb_device(node: Path) -> Path | None:
    """Dossier sysfs du périphérique USB (celui qui a idVendor) au-dessus de `node`."""
    for candidate in (node, *node.parents):
        if _USB_DEVICE_RE.fullmatch(candidate.name) and (candidate / "idVendor").exists():
            return candidate
    return None


def _children(hub: Path) -> list[Path]:
    try:
        return [p for p in hub.iterdir() if _USB_DEVICE_RE.fullmatch(p.name) and (p / "idVendor").exists()]
    except OSError:
        return []


def _only_rig_parts(device: Path) -> bool:
    """Le périphérique n'a que des interfaces de port série (classes 02, 0A, FF) ou de son (01) ; une interface HID
    (03) n'est admise qu'à côté du son (boutons de volume de la puce son de l'IC-7300MK2, relevé du 2026-12-17) :
    seule, c'est une souris ou un clavier."""
    classes = set()
    try:
        for entry in device.iterdir():                    # interfaces « 3-2.1:1.0 » : seules à porter bInterfaceClass
            if (entry / "bInterfaceClass").is_file():
                classes.add(_read(entry / "bInterfaceClass").lower())
    except OSError:
        return False
    if "03" in classes and "01" in classes:
        classes.discard("03")
    return bool(classes) and classes <= {"01", "02", "0a", "ff"}


def linux_group(node: Path) -> str:
    """Groupe du périphérique USB qui porte `node` (dossier sysfs d'un tty ou d'une carte son), "" si aucun."""
    device = _usb_device(node)
    if device is None or "." not in device.name:
        return ""                                         # branché sur un port racine du PC : pas de boîtier commun
    hub = device.parent
    if not _USB_DEVICE_RE.fullmatch(hub.name) or _read(hub / "bDeviceClass").lower() != "09":
        return ""
    if not all(_only_rig_parts(child) for child in _children(hub)):
        return ""                                         # souris, clavier, disque… : concentrateur du PC
    return hub.name


def _linux_ports(ports: list[str], sys_root: Path) -> list[SerialPort]:
    out = []
    for device in ports:
        try:
            tty = os.path.basename(os.path.realpath(device))
            node = Path(os.path.realpath(sys_root / "class" / "tty" / tty / "device"))
        except OSError:
            node = None
        usb_dir = _usb_device(node) if node is not None else None
        product = _read(usb_dir / "product") if usb_dir is not None else ""
        out.append(SerialPort(device, usbports.identity(device, "linux", sys_root=sys_root), product,
                              linux_group(node) if node is not None else ""))
    return out


def _linux_cards(names: list[str], kind: str, sys_root: Path) -> list[SoundCard]:
    out = []
    for name in names:
        match = _HW_RE.search(name)
        card = match.group(1) if match else ""
        if not card:                                      # nom ALSA « plughw:CARD=CODEC,DEV=0 »
            alias = re.search(r"CARD=([A-Za-z0-9_]+)", name)
            if alias:
                for entry in (sys_root / "class" / "sound").glob("card*"):
                    if _read(entry / "id") == alias.group(1):
                        card = entry.name.removeprefix("card")
        group = ""
        if card.isdigit():
            try:
                group = linux_group(Path(os.path.realpath(sys_root / "class" / "sound" / f"card{card}" / "device")))
            except OSError:
                group = ""
        out.append(SoundCard(name, kind, group))
    return out


# ------------------------------------------------------------------ Windows (PnP, conteneurs)

PNP_SCRIPT = (
    "Get-PnpDevice -PresentOnly -Class Ports,AudioEndpoint -ErrorAction SilentlyContinue | ForEach-Object { "
    "$c = (Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName DEVPKEY_Device_ContainerId "
    "-ErrorAction SilentlyContinue).Data; "
    "[pscustomobject]@{ class = [string]$_.Class; name = [string]$_.FriendlyName; container = [string]$c } "
    "} | ConvertTo-Json -Compress"
)


def windows_pnp(run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> list[dict]:
    """[{class, name, container}] des ports et des sorties / entrées son présents ; [] si illisible."""
    try:
        done = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PNP_SCRIPT],
                   capture_output=True, text=True, timeout=60)
        data = json.loads(done.stdout or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    items = data if isinstance(data, list) else [data]
    return [i for i in items if isinstance(i, dict)]


def _container(value: object) -> str:
    text = str(value or "").strip().lower()
    return "" if not text or text == PC_CONTAINER else text


def _windows_ports(ports: list[str], pnp: list[dict], registry) -> list[SerialPort]:
    groups = {}
    for item in pnp:
        if item.get("class") == "Ports":
            match = _COM_RE.search(str(item.get("name", "")))
            if match:
                groups[match.group(1).upper()] = _container(item.get("container"))
    return [SerialPort(p, usbports.identity(p, "win32", registry=registry), "", groups.get(p.upper(), ""))
            for p in ports]


def _windows_cards(names: list[str], kind: str, pnp: list[dict]) -> list[SoundCard]:
    endpoints = [(str(i.get("name", "")), _container(i.get("container"))) for i in pnp
                 if i.get("class") == "AudioEndpoint"]
    out = []
    for name in names:
        clean = name.strip()
        # MME coupe les noms à 31 caractères : « Microphone (USB Audio CODEC ) » peut être un début de nom
        groups = {g for full, g in endpoints if clean and (full.strip() == clean or full.strip().startswith(clean))}
        out.append(SoundCard(name, kind, groups.pop() if len(groups) == 1 else ""))
    return out


# ------------------------------------------------------------------ API

def serial_ports(platform: str | None = None, *, ports: list[str] | None = None, sys_root: str | Path = "/sys",
                 pnp: list[dict] | None = None, registry=None) -> list[SerialPort]:
    plat = platform or sys.platform
    names = ports if ports is not None else list_serial_ports(plat)
    if plat == "win32":
        return _windows_ports(names, windows_pnp() if pnp is None else pnp, registry)
    return _linux_ports(names, Path(sys_root))


def sound_cards(kind: str, platform: str | None = None, *, names: list[str] | None = None,
                sys_root: str | Path = "/sys", pnp: list[dict] | None = None) -> list[SoundCard]:
    plat = platform or sys.platform
    if names is None:
        from ..audio_devices import list_audio_devices
        names = [device for device, _ in list_audio_devices(kind)]
    if plat == "win32":
        return _windows_cards(names, kind, windows_pnp() if pnp is None else pnp)
    return _linux_cards(names, kind, Path(sys_root))
