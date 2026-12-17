# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Pilotes USB des postes sous Windows (installation express, lot E4b, étape 566 ; cahier § 7.1).

Lu seulement quand la détection ne trouve pas de poste : un poste branché dont le pilote manque (Windows le montre
en « Autres périphériques », erreur 28) ou est en erreur, ou un pilote Icom plus ancien que la version 1.80, donne
un conseil avec la page du fabricant. Les pilotes ne sont jamais redistribués ni installés par la station. Lecture
seule (Get-PnpDevice) ; rien n'est envoyé au poste. Ailleurs que sous Windows : liste vide.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass

MISSING, ERROR, OLD = "missing", "error", "old"
NO_DRIVER = 28                       # CM_PROB_FAILED_INSTALL : « Les pilotes de ce périphérique ne sont pas installés »


@dataclass(frozen=True)
class Vendor:
    name: str
    url: str
    min_version: tuple[int, ...] = ()     # version minimale du pilote de son port série (vide = pas de minimum)


# Puces USB des postes (identifiant du fabricant USB). Icom : pilote « Icom USB Driver » 1.80 et plus (cahier § 7.1) ;
# CP210x de Silicon Labs : Yaesu (FTDX10, FT-991A, FT-710…), Kenwood, IC-7300 d'origine ; FTDI : interfaces externes.
VENDORS: dict[str, Vendor] = {
    "0C26": Vendor("Icom", "https://www.icomjapan.com/support/firmware_driver/", (1, 8)),
    "10C4": Vendor("Silicon Labs CP210x", "https://www.silabs.com/developer-tools/usb-to-uart-bridge-vcp-drivers"),
    "0403": Vendor("FTDI", "https://ftdichip.com/drivers/vcp-drivers/"),
}

_VID_RE = re.compile(r"^USB\\VID_([0-9A-F]{4})&PID_([0-9A-F]{4})(&MI_[0-9A-F]{2})?", re.IGNORECASE)

PNP_SCRIPT = (
    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "   # noms accentués intacts (« Périphérique USB »)
    "Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | "
    "Where-Object { $_.InstanceId -match '^USB\\\\VID_(" + "|".join(VENDORS) + ")&' } | ForEach-Object { "
    "$v = (Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName DEVPKEY_Device_DriverVersion "
    "-ErrorAction SilentlyContinue).Data; "
    "[pscustomobject]@{ id = [string]$_.InstanceId; name = [string]$_.FriendlyName; cls = [string]$_.Class; "
    "code = [int]$_.ConfigManagerErrorCode; version = [string]$v } } | ConvertTo-Json -Compress"
)


@dataclass(frozen=True)
class Issue:
    kind: str            # missing | error | old
    vendor: str
    device: str          # nom montré par Windows (ou identifiant USB s'il n'en a pas)
    url: str
    code: int = 0        # code d'erreur du Gestionnaire de périphériques
    version: str = ""    # version du pilote installé (kind = old)

    def to_dict(self) -> dict:
        return {"kind": self.kind, "vendor": self.vendor, "device": self.device, "url": self.url,
                "code": self.code, "version": self.version}


def version_key(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text or "")[:4])


def windows_devices(run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> list[dict]:
    """[{id, name, cls, code, version}] des périphériques USB présents des fabricants de VENDORS ; [] si illisible."""
    try:
        done = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PNP_SCRIPT],
                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        data = json.loads(done.stdout or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    items = data if isinstance(data, list) else [data]
    return [i for i in items if isinstance(i, dict)]


def check(devices: list[dict]) -> list[Issue]:
    """Problèmes de pilote, un par périphérique, dans l'ordre reçu. Le périphérique USB composite (sans « &MI_ »)
    est ignoré s'il fonctionne : seules ses interfaces portent le pilote du port série."""
    issues: list[Issue] = []
    for item in devices:
        match = _VID_RE.match(str(item.get("id", "")))
        if not match:
            continue
        vendor = VENDORS.get(match.group(1).upper())
        if vendor is None:
            continue
        device = str(item.get("name") or "").strip() or match.group(0)
        try:
            code = int(item.get("code") or 0)
        except (TypeError, ValueError):
            code = 0
        if code == NO_DRIVER:
            issues.append(Issue(MISSING, vendor.name, device, vendor.url, code))
        elif code:
            issues.append(Issue(ERROR, vendor.name, device, vendor.url, code))
        elif vendor.min_version and str(item.get("cls", "")).lower() == "ports":
            version = str(item.get("version") or "")
            if version_key(version) and version_key(version) < vendor.min_version:
                issues.append(Issue(OLD, vendor.name, device, vendor.url, 0, version))
    return issues


def issues(platform: str | None = None, *, devices: list[dict] | None = None) -> list[Issue]:
    """Problèmes de pilote USB des postes ; [] ailleurs que sous Windows."""
    if (platform or sys.platform) != "win32":
        return []
    return check(windows_devices() if devices is None else devices)
