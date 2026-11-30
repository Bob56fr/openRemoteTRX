# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Ordinateur de la station : veille, démarrage automatique, réseau (étape 421, demande de l'utilisateur du 2026-11-30).

LECTURE SEULE : commandes de consultation (`systemctl is-enabled`, `powercfg /query`, `reg query`, `nmcli -g`…) et
fichiers ; rien n'est réglé ici (décision : afficher d'abord, corriger plus tard dans un menu). Les commandes passent par
`diagnostics.System` (remplacé par un faux dans les tests).

Constats (`code`, `level` bad | warn | info, champs), textes « host.<code> » et « host.fix.<code> » du catalogue
« monitor » (4 langues) :
- veille : `sleep_possible`, `sleep_after` (Windows, minutes), `gnome_autosuspend`, `greeter_suspend` (écran de
  connexion GDM : veille après 15 min sans session de bureau, étape 422), `lid_suspend`, `usb_suspend`
  (Windows : veille sélective USB) ; `sleep_blocked` (info) quand le superviseur tient son verrou anti-veille
  (`supervisor/antisleep.py`, témoin `<state_dir>/anti-veille.json`) ;
- démarrage : `not_at_boot` (bad), `started_late`, `reboot_pending`, `auto_reboot` (info), `no_autologon` (Windows :
  la tâche de la station attend l'ouverture de session ; signalé seulement, jamais conseillé : décision du 2026-11-30) ;
- réseau : `bind_missing` (bad : adresse de `gateway_bind` absente), `public_network` (Windows), `clock_unsynced`,
  `dhcp` (info : la box peut changer l'adresse), `wifi_powersave` (info).
"""
from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

ANTISLEEP_FILE = "anti-veille.json"
ANTISLEEP_STALE_S = 300.0              # témoin rafraîchi chaque minute par le superviseur
LATE_START_S = 600                     # station lancée plus de 10 min après l'allumage : démarrage automatique douteux
FIRST_START_FILE = "demarrage.json"    # premier lancement du superviseur depuis l'allumage (étape 423)
BOOT_ID = "/proc/sys/kernel/random/boot_id"
UPTIME = "/proc/uptime"
CACHE_S = 60.0                         # commandes lentes sous Windows (PowerShell) : un relevé par minute au plus
SLEEP_TARGETS = ("sleep.target", "suspend.target", "hibernate.target", "hybrid-sleep.target")
LOGIND_FILES = ("/etc/systemd/logind.conf",)
LOGIND_DIRS = ("/etc/systemd/logind.conf.d", "/usr/lib/systemd/logind.conf.d", "/run/systemd/logind.conf.d")
USB_SUSPEND = ("2a737441-1930-4402-8d77-b2bebba308a3", "48e6b7a6-50f5-4782-a5d4-53bb8f07e226")
WINLOGON = r"HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon"
WU_REBOOT = r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired"
PS_NETWORK = ("Get-NetConnectionProfile | Select-Object -ExpandProperty NetworkCategory; '--'; "
              "Get-NetIPInterface -AddressFamily IPv4 -ConnectionState Connected | "
              "Where-Object { $_.InterfaceAlias -notmatch 'Loopback' } | Select-Object -ExpandProperty Dhcp")
ORDER = {"bad": 0, "warn": 1, "info": 2}


@dataclass
class Finding:
    code: str
    level: str                    # bad | warn | info
    fields: dict = field(default_factory=dict)


@dataclass
class HostReport:
    findings: list[Finding]

    @property
    def level(self) -> str:
        levels = {f.level for f in self.findings}
        return "bad" if "bad" in levels else "warn" if "warn" in levels else "ok"

    def sorted(self) -> list[Finding]:
        return sorted(self.findings, key=lambda f: ORDER.get(f.level, 3))


def _last(text: str) -> str:
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    return lines[-1] if lines else ""


def antisleep_active(sysm, state_dir: str | Path | None, now: float | None = None) -> bool:
    """Le superviseur tient-il son verrou anti-veille ? Témoin récent (il est rafraîchi chaque minute)."""
    if not state_dir:
        return False
    text = sysm.read_text(Path(state_dir) / ANTISLEEP_FILE)
    if not text:
        return False
    try:
        mark = json.loads(text)
        seen = float(mark.get("seen") or mark.get("since") or 0)
    except (ValueError, TypeError, AttributeError):
        return False
    return (now if now is not None else sysm.now()) - seen < ANTISLEEP_STALE_S


# --------------------------------------------------------------------------- Linux
def _logind_value(sysm, key: str) -> str | None:
    """Dernière valeur de `key` dans logind.conf puis ses compléments (ordre de systemd, le dernier l'emporte)."""
    found = None
    files = list(LOGIND_FILES)
    for folder in LOGIND_DIRS:
        try:
            files += sorted(str(p) for p in Path(folder).glob("*.conf"))
        except OSError:
            pass
    for name in files:
        text = sysm.read_text(name) or ""
        for line in text.splitlines():
            m = re.match(rf"\s*{key}\s*=\s*(\S+)", line)
            if m:
                found = m.group(1).lower()
    return found


GDM_GREETER = "/etc/gdm3/greeter.dconf-defaults"
GDM_DCONF_DIR = "/etc/dconf/db/gdm.d"
GDM_DEFAULT_S = 900                    # GNOME : écran de connexion en veille après 15 min sur secteur (vu sur minix-bzh)


def _greeter_suspend_minutes(sysm) -> int | None:
    """Minutes avant la veille de l'écran de connexion GDM, qui a SES réglages (pas ceux du compte de la console) ;
    None : pas de GDM, ou veille de l'écran de connexion coupée."""
    if not (sysm.exists("/etc/gdm3") or sysm.exists(GDM_GREETER)):
        return None
    texts = [sysm.read_text(GDM_GREETER) or ""]
    try:
        texts += [sysm.read_text(str(f)) or "" for f in sorted(Path(GDM_DCONF_DIR).glob("*"))]
    except OSError:
        pass
    kind, seconds = "suspend", GDM_DEFAULT_S
    for text in texts:
        for line in text.splitlines():
            m = re.match(r"\s*sleep-inactive-ac-type\s*=\s*'?([a-z-]+)", line)
            if m:
                kind = m.group(1)
            m = re.match(r"\s*sleep-inactive-ac-timeout\s*=\s*(?:uint32\s+)?(\d+)", line)
            if m:
                seconds = int(m.group(1))
    if kind not in ("suspend", "hibernate") or seconds <= 0:
        return None
    return max(1, seconds // 60)


def _linux_sleep(sysm, blocked: bool) -> list[Finding]:
    if sysm.which("systemctl") is None:
        return []
    _, text = sysm.run(["systemctl", "is-enabled", *SLEEP_TARGETS])
    states = [l.strip() for l in text.splitlines() if l.strip()]
    if states and all(s == "masked" for s in states):
        return []                                            # veille impossible : l'idéal
    if blocked:
        return [Finding("sleep_blocked", "info")]
    out: list[Finding] = []
    if sysm.which("gsettings"):
        _, kind = sysm.run(["gsettings", "get", "org.gnome.settings-daemon.plugins.power", "sleep-inactive-ac-type"])
        if kind.strip().strip("'") in ("suspend", "hibernate"):
            _, delay = sysm.run(["gsettings", "get", "org.gnome.settings-daemon.plugins.power",
                                 "sleep-inactive-ac-timeout"])
            numbers = re.findall(r"\d+", _last(delay))           # « uint32 1200 » : le dernier nombre
            seconds = int(numbers[-1]) if numbers else 0
            if seconds > 0:
                out.append(Finding("gnome_autosuspend", "warn", {"minutes": max(1, seconds // 60)}))
    greeter = _greeter_suspend_minutes(sysm)
    if greeter is not None:
        out.append(Finding("greeter_suspend", "warn", {"minutes": greeter}))
    if sysm.exists("/proc/acpi/button/lid"):
        lid = _logind_value(sysm, "HandleLidSwitchExternalPower") or _logind_value(sysm, "HandleLidSwitch") or "suspend"
        if lid not in ("ignore", "lock"):
            out.append(Finding("lid_suspend", "warn"))
    if not out:
        out.append(Finding("sleep_possible", "warn"))
    return out


def record_first_start(state_dir: str | Path, *, read=None, write=None) -> dict | None:
    """Appelé par le superviseur à son lancement (Linux) : note, UNE fois par démarrage de l'ordinateur (identifiant de
    démarrage du noyau), combien de secondes après l'allumage il a été lancé. Les relances suivantes (installation,
    menus 1.2 / 1.1, reprise) ne changent rien : seul ce premier lancement dit si le démarrage automatique marche.
    Jamais d'exception ; None hors Linux ou si le noyau ne donne pas son identifiant de démarrage."""
    def _read(path):
        try:
            return Path(path).read_text(encoding="utf-8")
        except OSError:
            return None
    read = read or _read
    path = Path(state_dir) / FIRST_START_FILE
    try:
        boot = (read(BOOT_ID) or "").strip()
        uptime = float((read(UPTIME) or "").split()[0])
    except (ValueError, IndexError):
        return None
    if not boot:
        return None
    try:
        old = json.loads(read(path) or "{}")
        if isinstance(old, dict) and old.get("boot_id") == boot:
            return old                                  # relance : le premier lancement reste noté
    except ValueError:
        pass
    mark = {"boot_id": boot, "after_s": int(uptime), "at": int(time.time())}
    try:
        if write is not None:
            write(path, json.dumps(mark))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(mark), encoding="utf-8")
            path.chmod(0o644)                           # lu par le compte de la console
    except OSError:
        return None
    return mark


def _first_start_after_s(sysm, state_dir) -> int | None:
    """Secondes entre l'allumage et le PREMIER lancement du superviseur de ce démarrage (témoin de record_first_start) ;
    None si le témoin manque ou date d'un autre démarrage."""
    if not state_dir:
        return None
    boot = (sysm.read_text(BOOT_ID) or "").strip()
    try:
        mark = json.loads(sysm.read_text(Path(state_dir) / FIRST_START_FILE) or "{}")
    except ValueError:
        return None
    if not boot or not isinstance(mark, dict) or mark.get("boot_id") != boot:
        return None
    after = mark.get("after_s")
    return after if isinstance(after, int) and not isinstance(after, bool) else None


def _linux_boot(sysm, state_dir=None) -> list[Finding]:
    out: list[Finding] = []
    if sysm.which("systemctl") is not None:
        _, text = sysm.run(["systemctl", "is-enabled", "trx-remote.target"])
        state = _last(text)
        if state and state not in ("enabled", "static", "indirect") and "not-found" not in state \
                and "No such file" not in text and "not found" not in text:
            out.append(Finding("not_at_boot", "bad", {"state": state}))
    # Étape 423 : jugé sur le PREMIER lancement de ce démarrage, noté par le superviseur ; l'heure de démarrage
    # actuelle du service ne vaut rien (une installation par le menu 7.3 le relance : fausse alerte du 2026-11-30).
    after_s = _first_start_after_s(sysm, state_dir)
    if after_s is not None and after_s > LATE_START_S:
        out.append(Finding("started_late", "warn", {"minutes": after_s // 60}))
    if sysm.exists("/var/run/reboot-required"):
        out.append(Finding("reboot_pending", "warn"))
    _, apt = sysm.run(["grep", "-rhs", "Automatic-Reboot", "/etc/apt/apt.conf.d"])
    if re.search(r'^\s*Unattended-Upgrade::Automatic-Reboot\s+"true"', apt, re.M):
        out.append(Finding("auto_reboot", "info"))
    return out


def _linux_network(sysm) -> list[Finding]:
    out: list[Finding] = []
    if sysm.which("timedatectl"):
        code, text = sysm.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"])
        if code == 0 and _last(text) == "no":
            out.append(Finding("clock_unsynced", "warn"))
    if sysm.which("nmcli"):
        _, active = sysm.run(["nmcli", "-t", "-f", "NAME,DEVICE,TYPE", "connection", "show", "--active"])
        for line in active.splitlines():
            parts = line.rsplit(":", 2)
            if len(parts) == 3 and ("ethernet" in parts[2] or "wireless" in parts[2]):
                _, method = sysm.run(["nmcli", "-g", "ipv4.method", "connection", "show", parts[0]])
                if _last(method) == "auto":
                    out.append(Finding("dhcp", "info", {"iface": parts[1]}))
                break
    elif sysm.which("dhcpcd") and sysm.exists("/etc/dhcpcd.conf"):
        conf = sysm.read_text("/etc/dhcpcd.conf") or ""
        if not re.search(r"^\s*static\s+ip_address", conf, re.M):
            out.append(Finding("dhcp", "info", {"iface": "dhcpcd"}))
    if sysm.which("iw"):
        for iface in sysm.wifi_interfaces():
            _, ps = sysm.run(["iw", "dev", iface, "get", "power_save"])
            if re.search(r"power save:\s*on", ps, re.I):
                out.append(Finding("wifi_powersave", "info", {"iface": iface}))
    return out


# --------------------------------------------------------------------------- Windows
def _powercfg_ac(sysm, *ids: str) -> int | None:
    """Valeur sur SECTEUR d'un réglage d'alimentation : avant-dernier nombre « 0x… » de `powercfg /query` (les
    libellés sont traduits selon la langue de Windows ; les deux derniers nombres sont secteur puis batterie)."""
    code, text = sysm.run(["powercfg", "/query", "SCHEME_CURRENT", *ids])
    values = re.findall(r"0x([0-9a-fA-F]{8})", text)
    if code != 0 or len(values) < 2:
        return None
    return int(values[-2], 16)


def _windows_sleep(sysm, blocked: bool) -> list[Finding]:
    out: list[Finding] = []
    idle = [v for v in (_powercfg_ac(sysm, "SUB_SLEEP", "STANDBYIDLE"),
                        _powercfg_ac(sysm, "SUB_SLEEP", "HIBERNATEIDLE")) if v]
    if idle:
        out.append(Finding("sleep_blocked", "info") if blocked
                   else Finding("sleep_after", "warn", {"minutes": max(1, min(idle) // 60)}))
    if _powercfg_ac(sysm, *USB_SUSPEND) == 1:
        out.append(Finding("usb_suspend", "warn"))
    return out


def _windows_boot(sysm) -> list[Finding]:
    out: list[Finding] = []
    _, text = sysm.run(["reg", "query", WINLOGON, "/v", "AutoAdminLogon"])
    if not re.search(r"AutoAdminLogon\s+REG_SZ\s+1\b", text):
        out.append(Finding("no_autologon", "warn"))
    code, _ = sysm.run(["reg", "query", WU_REBOOT])
    if code == 0:
        out.append(Finding("reboot_pending", "warn"))
    return out


def _windows_network(sysm) -> list[Finding]:
    code, text = sysm.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_NETWORK])
    if code != 0 or "--" not in text:
        return []
    profiles, _, dhcp = text.partition("--")
    out: list[Finding] = []
    if re.search(r"^\s*Public\s*$", profiles, re.M):
        out.append(Finding("public_network", "warn"))
    if re.search(r"^\s*Enabled\s*$", dhcp, re.M):
        out.append(Finding("dhcp", "info", {"iface": ""}))
    return out


# --------------------------------------------------------------------------- relevé
def _bind(sysm, cfg) -> list[Finding]:
    if cfg is None:
        return []
    bind = (cfg.network.gateway_bind or "").strip()
    if not bind or bind in ("0.0.0.0", "::") or bind.startswith("127.") or bind == "::1":
        return []
    try:
        if bind in sysm.local_addresses():
            return []
    except Exception:                                   # adresses illisibles : on ne conclut pas
        return []
    return [Finding("bind_missing", "bad", {"address": bind})]


def analyze(sysm=None, cfg=None) -> HostReport:
    """Tous les constats de l'ordinateur (jamais d'exception pour une commande absente ou une sortie inattendue)."""
    if sysm is None:
        from .diagnostics import System
        sysm = System()
    state_dir = getattr(getattr(cfg, "supervisor", None), "state_dir", None)
    blocked = antisleep_active(sysm, state_dir)
    findings: list[Finding] = []
    parts: list[Callable[[], list[Finding]]]
    if sysm.platform.startswith("linux"):
        parts = [lambda: _linux_sleep(sysm, blocked), lambda: _linux_boot(sysm, state_dir), lambda: _linux_network(sysm)]
    elif sysm.platform == "win32":
        parts = [lambda: _windows_sleep(sysm, blocked), lambda: _windows_boot(sysm), lambda: _windows_network(sysm)]
    else:
        parts = []
    parts.append(lambda: _bind(sysm, cfg))
    for part in parts:
        try:
            findings += part()
        except Exception:                               # un relevé raté n'empêche pas les autres
            continue
    return HostReport(findings)


def cached_reader(cfg=None, *, sysm=None, clock: Callable[[], float] = time.monotonic,
                  background: bool = True) -> Callable[[], HostReport | None]:
    """Relevé gardé CACHE_S secondes, refait DANS UN FIL (PowerShell prend 1 à 2 s : la page du tableau de bord ne
    doit jamais attendre) ; None tant que le premier relevé n'est pas prêt."""
    memo: dict = {"at": -1e18, "report": None, "busy": False}
    lock = threading.Lock()

    def refresh() -> None:
        try:
            report = analyze(sysm, cfg)
        except Exception:
            report = None
        with lock:
            memo["report"], memo["busy"] = report, False

    def read() -> HostReport | None:
        now = clock()
        with lock:
            due = now - memo["at"] >= CACHE_S and not memo["busy"]
            if due:
                memo["at"], memo["busy"] = now, True
        if due:
            if background:
                threading.Thread(target=refresh, name="hostcheck", daemon=True).start()
            else:
                refresh()
        with lock:
            return memo["report"]
    return read


# --------------------------------------------------------------------------- textes (catalogue « monitor »)
def finding_text(finding: Finding, t: Callable[..., str]) -> str:
    return t(f"host.{finding.code}", **finding.fields)


def summary(report: HostReport, t: Callable[..., str]) -> tuple[str, str]:
    """(texte, niveau ok | info | warn | bad) de la ligne « Démarrage et veille » de la carte Ordinateur."""
    ordered = report.sorted()
    if not ordered:
        return t("host.ok"), "ok"
    text = finding_text(ordered[0], t)
    if len(ordered) > 1:
        text += t("host.more", n=len(ordered) - 1)
    level = ordered[0].level
    return text, "info" if level == "info" else level
