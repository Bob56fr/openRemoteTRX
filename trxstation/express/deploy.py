# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Série d'essais de déploiement SANS émission (installation express, lot E6a, étape 570 ; cahier § 8).

Lancée pendant la détection du poste (`trx-setup --express`, page d'installation) et mise dans le rapport de
dépannage (`deploiement.txt`). LECTURE SEULE : processus, services, fichiers de /sys et /proc, réglages
d'alimentation, pare-feu ; rien n'est corrigé ici (chaque constat dit le geste qui corrige). Tous les accès passent
par `diagnostics.System` (remplacé par un faux dans les tests).

Constats (`Item`) : `bad` empêche de déclarer la station prête, `warn` la laisse prête avec un conseil.
Verdict : READY (« Prête pour le réseau local »), WARNINGS (prête, avec des conseils) ou BLOCKED (ce qui bloque).
Textes : `deploy.<id>` et `deploy.fix.<id>` du catalogue « express » ; les constats de l'ordinateur venus de
`hostcheck` gardent leurs textes `host.<code>` / `host.fix.<code>` du catalogue « monitor » (4 langues).
"""
from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from .. import hostcheck

READY, WARNINGS, BLOCKED = "ready", "warnings", "blocked"
ORDER = {"bad": 0, "warn": 1}

# Programmes de radio qui ouvrent souvent le port CAT du poste (nom de l'exécutable, en minuscules, sans .exe)
RADIO_PROGRAMS = {
    "wsjtx": "WSJT-X", "jtdx": "JTDX", "js8call": "JS8Call", "mshv": "MSHV", "fldigi": "fldigi", "flrig": "flrig",
    "omnirig": "OmniRig", "l4ong": "Log4OM", "log4omcommunicator": "Log4OM", "hamradiodeluxe": "Ham Radio Deluxe",
    "hrdlogbook": "Ham Radio Deluxe", "n1mmlogger.net": "N1MM Logger+", "varac": "VarAC", "rms express": "Winlink",
    "rumlogng": "RUMlogNG", "cqrlog": "CQRLOG", "grig": "Grig", "commander": "DXLab Commander",
}   # nom EXACT (jamais un début de nom : « klogd » n'est pas KLog)
# Constats de l'ordinateur (hostcheck) utiles AVANT la mise en service. Absents : la veille ordinaire
# (sleep_possible, sleep_after, gnome_autosuspend), que le superviseur de la station bloque dès qu'elle tourne ; le
# démarrage et l'adresse d'écoute, qui n'ont de sens qu'une fois la station configurée
HOST_CODES = ("greeter_suspend", "lid_suspend", "usb_suspend", "reboot_pending", "public_network", "clock_unsynced")
# Conclusion du dépanneur de chaque constat (docs/depanneur/arbre.fr.toml, étape 571 ; tests/test_express_deploy.py
# vérifie qu'elles existent) ; la page ouvre le dépanneur directement dessus
NODES = {
    "radio_program": "c-ex-programme", "port_service": "c-pm-port-pris", "serial_access": "c-ex-droits-port",
    "usb_autosuspend": "c-ex-veille-usb", "host.usb_suspend": "c-ex-veille-usb", "hamlib_missing": "c-ex-hamlib",
    "hamlib_old": "c-ex-hamlib", "disk": "c-ex-disque", "memory": "c-ex-memoire", "pi_undervoltage": "c-ex-alim-pi",
    "pi_undervoltage_past": "c-ex-alim-pi", "firewall": "c-ex-parefeu", "driver.missing": "c-pm-pilote",
    "driver.error": "c-pm-pilote", "driver.old": "c-pm-pilote", "host.public_network": "c-public",
    "host.clock_unsynced": "c-ex-horloge", "host.reboot_pending": "c-ex-redemarrage", "host.greeter_suspend": "c-veille",
    "host.lid_suspend": "c-veille",
}
QUESTION = "ex-quoi"                   # question du dépanneur qui liste tous les constats
HAMLIB_MIN = (4, 6)                    # postes récents et lecture du PTT fiables à partir de là
DISK_BAD, DISK_WARN = 1 << 30, 4 << 30
MEMORY_WARN_KB = 1_500_000             # moins de 1,5 Go : page, son et spectre à l'étroit (Pi 1 Go)
MM_RULE = "/etc/udev/rules.d/99-trx-remote-modemmanager.rules"
FIREWALL_GROUP = "TRX distant"         # groupe des règles posées par l'installateur Windows (post-install.ps1)
PS_FIREWALL = ("$r = Get-NetFirewallRule -Group '" + FIREWALL_GROUP + "' -Direction Inbound -Enabled True "
               "-ErrorAction SilentlyContinue | Get-NetFirewallPortFilter | Where-Object LocalPort -eq '{port}'; "
               "if ($r) {{ 'present' }} else {{ 'absent' }}; "
               "(Get-NetFirewallProfile | Where-Object Enabled -eq True | Measure-Object).Count")


@dataclass
class Item:
    id: str                            # radio_program, port_service, serial_access… ou host.<code>
    level: str                         # bad | warn
    fields: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"id": self.id, "level": self.level, "fields": self.fields}


@dataclass
class Result:
    items: list[Item]
    ran: list[str]                     # essais menés (ceux qui ne s'appliquent pas à ce système sont absents)

    @property
    def verdict(self) -> str:
        levels = {i.level for i in self.items}
        return BLOCKED if "bad" in levels else WARNINGS if levels else READY

    def sorted(self) -> list[Item]:
        return sorted(self.items, key=lambda i: ORDER.get(i.level, 2))


# --------------------------------------------------------------------------- essais

def _names_linux(sysm) -> list[str]:
    code, text = sysm.run(["ps", "-eo", "comm="])
    return [line.strip() for line in text.splitlines() if line.strip()] if code == 0 else []


def _names_windows(sysm) -> list[str]:
    code, text = sysm.run(["tasklist", "/fo", "csv", "/nh"])
    if code != 0:
        return []
    return [m.group(1) for m in re.finditer(r'^"([^"]+)"', text, re.M)]


def radio_programs(names: Iterable[str]) -> list[str]:
    """Noms lisibles des programmes de radio en marche, sans doublon, dans l'ordre de RADIO_PROGRAMS."""
    seen = set()
    for name in names:
        base = name.strip().lower()
        base = base[:-4] if base.endswith(".exe") else base
        if base in RADIO_PROGRAMS:
            seen.add(RADIO_PROGRAMS[base])
    return [label for label in dict.fromkeys(RADIO_PROGRAMS.values()) if label in seen]


def check_programs(sysm) -> list[Item]:
    names = _names_windows(sysm) if sysm.platform == "win32" else _names_linux(sysm)
    found = radio_programs(names)
    return [Item("radio_program", "warn", {"programs": ", ".join(found)})] if found else []


def check_port_services(sysm) -> list[Item]:
    """Linux : ModemManager sans la règle qui lui fait ignorer les ports série, brltty actif (ORT-2019)."""
    out: list[Item] = []
    if not sysm.which("systemctl"):
        return out
    code, text = sysm.run(["systemctl", "is-active", "ModemManager"])
    if text.strip().splitlines()[-1:] == ["active"] and not sysm.exists(MM_RULE):
        out.append(Item("port_service", "warn", {"service": "ModemManager"}))
    code, text = sysm.run(["systemctl", "is-active", "brltty"])
    if text.strip().splitlines()[-1:] == ["active"]:
        out.append(Item("port_service", "warn", {"service": "brltty"}))
    return out


def check_serial_access(devices: Iterable[str], access: Callable[[str], bool]) -> list[Item]:
    """Linux : ports série que le compte qui installe ne peut ni lire ni écrire (groupe dialout)."""
    refused = [d for d in devices if not access(d)]
    return [Item("serial_access", "bad", {"ports": ", ".join(refused)})] if refused else []


def _usb_device_dir(tty: Path) -> Path | None:
    """Dossier /sys du périphérique USB qui porte un port série (celui qui a idVendor et power/control)."""
    try:
        node = (tty / "device").resolve()
    except OSError:
        return None
    for parent in (node, *node.parents):
        if (parent / "idVendor").exists() and (parent / "power" / "control").exists():
            return parent
    return None


def check_usb_autosuspend(sysm, devices: Iterable[str]) -> list[Item]:
    """Linux : mise en veille automatique USB (autosuspend) active sur le boîtier du poste."""
    root = Path(sysm.sys_root)
    names = []
    for device in devices:
        try:
            tty = Path(os.path.realpath(device)).name
        except OSError:
            continue
        usb = _usb_device_dir(root / "class" / "tty" / tty)
        if usb is None:
            continue
        control = (sysm.read_text(usb / "power" / "control") or "").strip()
        if control == "auto":
            names.append(Path(device).name)
    return [Item("usb_autosuspend", "warn", {"ports": ", ".join(names)})] if names else []


def check_host(sysm) -> list[Item]:
    report = hostcheck.analyze(sysm, None)
    return [Item(f"host.{f.code}", f.level, dict(f.fields)) for f in report.findings
            if f.code in HOST_CODES and f.level in ("bad", "warn")]


def check_hamlib(sysm, hamlib_dir: str = "") -> list[Item]:
    from ..diagnostics import hamlib_version
    tool = sysm.find_tool("rigctld", hamlib_dir)
    if not tool:
        return [Item("hamlib_missing", "bad")]
    code, text = sysm.run([tool, "--version"])
    version = hamlib_version(text)
    if version is not None and version[:2] < HAMLIB_MIN:
        return [Item("hamlib_old", "warn", {"version": ".".join(map(str, version)),
                                            "minimum": ".".join(map(str, HAMLIB_MIN))})]
    return []


def check_disk(sysm, path: str) -> list[Item]:
    folder = Path(path)
    while not sysm.exists(folder) and folder.parent != folder:     # dossier de données pas encore créé
        folder = folder.parent
    path = str(folder)
    try:
        free = sysm.free_bytes(path)
    except OSError:
        return []
    gib = f"{free / (1 << 30):.1f}"
    if free < DISK_BAD:
        return [Item("disk", "bad", {"free": gib})]
    return [Item("disk", "warn", {"free": gib})] if free < DISK_WARN else []


def check_memory(sysm) -> list[Item]:
    text = sysm.read_text("/proc/meminfo") or ""
    match = re.search(r"^MemTotal:\s+(\d+)\s*kB", text, re.M)
    if not match or int(match.group(1)) >= MEMORY_WARN_KB:
        return []
    return [Item("memory", "warn", {"total": f"{int(match.group(1)) / 1_048_576:.1f}"})]


def check_pi_power(sysm) -> list[Item]:
    """Raspberry Pi : sous-tension en ce moment (bit 0) ou depuis l'allumage (bit 16) d'après `vcgencmd`."""
    if not sysm.which("vcgencmd"):
        return []
    code, text = sysm.run(["vcgencmd", "get_throttled"])
    match = re.search(r"throttled=0x([0-9a-fA-F]+)", text)
    if code != 0 or not match:
        return []
    value = int(match.group(1), 16)
    if value & 0x1:
        return [Item("pi_undervoltage", "bad")]
    return [Item("pi_undervoltage_past", "warn")] if value & 0x10000 else []


def check_firewall(sysm, port: int) -> list[Item]:
    if sysm.platform == "win32":
        code, text = sysm.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                               PS_FIREWALL.format(port=port)])
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if code != 0 or len(lines) < 2 or not lines[-1].isdigit():
            return []
        if lines[-2] == "absent" and int(lines[-1]) > 0:
            return [Item("firewall", "warn", {"port": port})]
        return []
    if sysm.which("ufw"):
        code, text = sysm.run(["ufw", "status"])
        if code == 0 and re.search(r"Status:\s*active", text) and not re.search(rf"^\s*{port}(/tcp)?\s+ALLOW", text,
                                                                                  re.M):
            return [Item("firewall", "warn", {"port": port})]
    return []


def check_drivers(issues: Iterable) -> list[Item]:
    """Windows : pilotes USB des boîtiers de poste absents, en erreur ou trop anciens (`drivers.py`, étape 566)."""
    return [Item(f"driver.{i.kind}", "warn" if i.kind == "old" else "bad", i.to_dict()) for i in issues]


# --------------------------------------------------------------------------- série

def run(sysm=None, *, devices: Iterable[str] = (), port: int = 8443, data_dir: str = "",
        hamlib_dir: str = "", access: Callable[[str], bool] | None = None,
        driver_issues: Callable[[], list] | None = None) -> Result:
    """Tous les essais sans émission ; un essai qui plante est simplement absent de `ran`, jamais une exception."""
    if sysm is None:
        from ..diagnostics import System
        sysm = System()
    devices = list(devices)
    linux = sysm.platform.startswith("linux")
    access = access or (lambda d: sysm.access(d))
    data_dir = data_dir or ("C:\\" if sysm.platform == "win32" else "/")
    steps: list[tuple[str, Callable[[], list[Item]]]] = [
        ("programs", lambda: check_programs(sysm)),
        ("host", lambda: check_host(sysm)),
        ("hamlib", lambda: check_hamlib(sysm, hamlib_dir)),
        ("disk", lambda: check_disk(sysm, data_dir)),
        ("firewall", lambda: check_firewall(sysm, port)),
    ]
    if linux:
        steps += [("port_services", lambda: check_port_services(sysm)),
                  ("serial_access", lambda: check_serial_access(devices, access)),
                  ("usb_autosuspend", lambda: check_usb_autosuspend(sysm, devices)),
                  ("memory", lambda: check_memory(sysm)),
                  ("pi_power", lambda: check_pi_power(sysm))]
    elif sysm.platform == "win32":
        if driver_issues is None:
            from . import drivers
            driver_issues = drivers.issues
        steps.append(("drivers", lambda: check_drivers(driver_issues())))
    items: list[Item] = []
    ran: list[str] = []
    for name, step in steps:
        try:
            items += step()
            ran.append(name)
        except Exception:                                # un relevé raté n'empêche pas les autres
            continue
    return Result(items, ran)


# --------------------------------------------------------------------------- textes

def item_texts(item: Item, express_t: Callable[..., str], monitor_t: Callable[..., str]) -> tuple[str, str]:
    """(constat, geste qui corrige) dans la langue des deux traducteurs."""
    if item.id.startswith("host."):
        code = item.id[5:]
        return monitor_t(f"host.{code}", **item.fields), monitor_t(f"host.fix.{code}", **item.fields)
    if item.id.startswith("driver."):                    # textes de la page des pilotes (étape 566), lien à part
        return express_t(item.id, **item.fields), express_t("driver.link") + " : " + str(item.fields.get("url", ""))
    return express_t(f"deploy.{item.id}", **item.fields), express_t(f"deploy.fix.{item.id}", **item.fields)


def help_url(node: str, os_kind: str | None = None, lang: str | None = None) -> str:
    """Lien du dépanneur ouvert sur `node`, dans `lang`, profil « Ta station » rempli (système, opérateur) ; rien
    d'autre."""
    from .. import depanneur_link
    if os_kind is None:
        os_kind = depanneur_link.os_kind()
    return depanneur_link.URL + "#" + depanneur_link.fragment(os=os_kind, node=node, lang=lang)


def to_dict(result: Result, express_t: Callable[..., str], monitor_t: Callable[..., str],
            os_kind: str | None = None) -> dict:
    """État envoyé à la page : verdict et constats déjà traduits (posés en textContent), lien du dépanneur."""
    items = []
    for item in result.sorted():
        text, fix = item_texts(item, express_t, monitor_t)
        items.append({"id": item.id, "level": item.level, "text": text, "fix": fix,
                      **({"help": help_url(NODES[item.id], os_kind, getattr(express_t, "lang", None))}
                         if item.id in NODES else {}),
                      **({"url": item.fields["url"]} if str(item.fields.get("url", "")).startswith("https://")
                         else {})})
    return {"verdict": result.verdict, "count": len(result.ran), "items": items}


def format_text(result: Result, express_t: Callable[..., str], monitor_t: Callable[..., str],
                os_kind: str | None = None) -> str:
    """Texte de la console et du rapport de dépannage."""
    lines = [express_t(f"deploy.verdict.{result.verdict}", count=len(result.ran))]
    for item in result.sorted():
        text, fix = item_texts(item, express_t, monitor_t)
        mark = "[!!]" if item.level == "bad" else "[ ! ]"
        lines.append(f"  {mark} {text}")
        if fix:
            lines.append(f"        {fix}")
    if result.items:
        lines.append(express_t("deploy.help_all", url=help_url(QUESTION, os_kind, getattr(express_t, "lang", None))))
    return "\n".join(lines)


def translators(lang: str | None = None):
    """(express, monitor) dans la langue de l'outil, ou dans `lang` (page)."""
    from ..i18n import Translator, tool_translator
    if lang is None:
        return tool_translator("express"), tool_translator("monitor")
    return Translator(lang, "express"), Translator(lang, "monitor")
