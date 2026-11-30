# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Réveil d'équipements du réseau local par Wake-on-LAN (menu 8.6 de la console, étape 426, demande de l'utilisateur
du 2026-11-30).

Rien ici ne touche au poste ni à l'émission. Liste des équipements (nom, MAC, IP facultative, « répond au ping ») dans
`wol.json` à côté de station.toml, écrite par la console (droits d'administration). Présence : ping ICMP sans
privilège (sonde de la station, `netprobe.station_probes`), sinon connexion TCP sur quelques ports courants (un refus
prouve que la machine répond). Recherche : sous-réseau /24 de la station seulement, adresse privée exigée, ping de
chaque adresse puis lecture de la table ARP (un équipement qui bloque le ping y apparaît quand même) et nom par le
DNS inverse (box). Paquet magique : 6 x FF puis 16 fois la MAC, en UDP port 9, diffusé sur le sous-réseau.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

LIST_NAME = "wol.json"
FORMAT = 1
MAX_DEVICES = 64
NAME_MAX = 32
WOL_PORT = 9
PROBE_TIMEOUT_S = 1.0
SCAN_TIMEOUT_S = 0.6                    # recherche : réponse d'une machine du réseau local en quelques ms
TCP_PORTS = (22, 80, 443, 445, 3389)
SCAN_PARALLEL = 64
WAKE_WAIT_S = 120
WAKE_EVERY_S = 2.0
MAC_RE = re.compile(r"^([0-9A-Fa-f]{2})(?:[:-]?([0-9A-Fa-f]{2})){5}$")
ARP_LINE = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3})\s+(?:0x\S+\s+0x(\S+)\s+)?([0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){5})")


@dataclass
class Device:
    name: str
    mac: str                        # « AA:BB:CC:DD:EE:FF »
    ip: str = ""                    # dernière adresse connue, "" = inconnue
    ping: bool | None = None        # répond au ping (ou à une connexion TCP) ; None = jamais vérifié


@dataclass
class Found:
    ip: str
    mac: str
    name: str = ""


# ------------------------------------------------------------------ adresses

def parse_mac(text: object) -> str | None:
    """MAC normalisée « AA:BB:CC:DD:EE:FF » ; None si invalide, nulle, de diffusion ou de groupe (multicast)."""
    if not isinstance(text, str):
        return None
    raw = re.sub(r"[\s.:-]", "", text.strip())
    if not re.fullmatch(r"[0-9A-Fa-f]{12}", raw):
        return None
    value = bytes.fromhex(raw)
    if value == b"\0" * 6 or value == b"\xff" * 6 or value[0] & 1:
        return None
    return ":".join(f"{b:02X}" for b in value)


def parse_ip(text: object) -> str | None:
    """Adresse IPv4 PRIVÉE (réseau local) ; None sinon."""
    if not isinstance(text, str):
        return None
    try:
        addr = ipaddress.IPv4Address(text.strip())
    except ValueError:
        return None
    if not addr.is_private or addr.is_loopback or addr.is_multicast or addr.is_unspecified or addr.is_link_local:
        return None
    return str(addr)


def clean_name(text: object) -> str | None:
    if not isinstance(text, str):
        return None
    name = " ".join(text.split())
    if not 1 <= len(name) <= NAME_MAX or any(not ch.isprintable() for ch in name):
        return None
    return name


def magic_packet(mac: str) -> bytes:
    value = bytes.fromhex(mac.replace(":", ""))
    return b"\xff" * 6 + value * 16


def broadcasts(*addresses: str) -> list[str]:
    """Adresses de diffusion : générale, puis celle du /24 de chaque adresse connue (station, équipement)."""
    out = ["255.255.255.255"]
    for a in addresses:
        if parse_ip(a):
            b = str(ipaddress.IPv4Network(f"{a}/24", strict=False).broadcast_address)
            if b not in out:
                out.append(b)
    return out


def send_magic(mac: str, targets: list[str], port: int = WOL_PORT) -> int:
    """Envoie le paquet magique vers chaque adresse de diffusion ; nombre d'envois réussis."""
    packet = magic_packet(mac)
    sent = 0
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for target in targets:
            try:
                sock.sendto(packet, (target, port))
                sent += 1
            except OSError:
                pass
    return sent


# ------------------------------------------------------------------ liste

def list_path(config: Path) -> Path:
    return Path(config).parent / LIST_NAME


def load(path: Path) -> list[Device]:
    """Liste lue ; entrées invalides ignorées ; fichier absent ou illisible = liste vide."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("devices") if isinstance(data, dict) else None
    out: list[Device] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        name, mac = clean_name(item.get("name")), parse_mac(item.get("mac"))
        if name is None or mac is None:
            continue
        ping = item.get("ping")
        out.append(Device(name=name, mac=mac, ip=parse_ip(item.get("ip")) or "",
                          ping=ping if isinstance(ping, bool) else None))
    return out[:MAX_DEVICES]


def render(devices: list[Device]) -> bytes:
    return (json.dumps({"format": FORMAT, "devices": [asdict(d) for d in devices]}, ensure_ascii=False, indent=2)
            + "\n").encode("utf-8")


# ------------------------------------------------------------------ réseau local

def local_address() -> str:
    """Adresse IPv4 de la station vers sa passerelle par défaut (box) ; "" si inconnue ou pas privée."""
    from .netprobe.station_probes import default_gateway
    target = default_gateway() or "192.168.1.1"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((target, 9))                 # aucun paquet envoyé : choix de l'interface seulement
            address = sock.getsockname()[0]
    except OSError:
        return ""
    return parse_ip(address) or ""


def parse_arp(text: str) -> dict[str, str]:
    """{MAC: IP} d'après /proc/net/arp (Linux, entrées complètes seulement) ou `arp -a` (Windows)."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = ARP_LINE.search(line)
        if m is None:
            continue
        ip, flags, mac = m.group(1), m.group(2), parse_mac(m.group(3))
        if flags is not None and not int(flags, 16) & 2:
            continue                                  # entrée incomplète
        if mac is not None and parse_ip(ip):
            out.setdefault(mac, ip)
    return out


def arp_table() -> dict[str, str]:
    try:
        if sys.platform.startswith("linux"):
            return parse_arp(Path("/proc/net/arp").read_text(encoding="ascii", errors="replace"))
        if os.name == "nt":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            done = subprocess.run(["arp", "-a"], capture_output=True, timeout=10, creationflags=flags)
            return parse_arp(done.stdout.decode("ascii", errors="replace"))
    except (OSError, subprocess.SubprocessError):
        pass
    return {}


_POOL = None


def _windows_pool():
    """Fils du ping de Windows (IcmpSendEcho bloque) : assez pour sonder tout un /24 en quelques secondes."""
    global _POOL
    if _POOL is None:
        from concurrent.futures import ThreadPoolExecutor
        _POOL = ThreadPoolExecutor(max_workers=SCAN_PARALLEL, thread_name_prefix="wol-ping")
    return _POOL


async def _icmp(address: str, seq: int, timeout: float = PROBE_TIMEOUT_S) -> bool:
    from .netprobe import station_probes as sp
    if os.name == "nt":
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(_windows_pool(), sp._icmp_windows_blocking, address, timeout)
    return await sp.icmp_linux(address, seq, timeout)


async def probe(address: str, seq: int = 1) -> bool:
    """Vrai si la machine répond : ping, sinon une connexion TCP sur un port courant (refus compris)."""
    from .netprobe.station_probes import tcp_probe
    try:
        if await _icmp(address, seq):
            return True
    except (PermissionError, OSError):
        pass
    tries = [asyncio.create_task(tcp_probe(address, port, PROBE_TIMEOUT_S)) for port in TCP_PORTS]
    try:
        for task in asyncio.as_completed(tries):
            if await task:
                return True
    finally:
        for task in tries:
            task.cancel()
    return False


async def probe_many(addresses: list[str]) -> dict[str, bool]:
    gate = asyncio.Semaphore(SCAN_PARALLEL)

    async def one(i: int, address: str) -> tuple[str, bool]:
        async with gate:
            return address, await probe(address, i + 1)
    return dict(await asyncio.gather(*(one(i, a) for i, a in enumerate(addresses))))


async def _icmp_only_many(addresses: list[str]) -> None:
    """Ping de chaque adresse (résultat ignoré) : la table ARP se remplit, même pour un équipement qui bloque le ping."""
    gate = asyncio.Semaphore(SCAN_PARALLEL)

    async def one(i: int, address: str) -> None:
        async with gate:
            try:
                await _icmp(address, i + 1, SCAN_TIMEOUT_S)
            except (PermissionError, OSError):
                from .netprobe.station_probes import tcp_probe
                await tcp_probe(address, 80, SCAN_TIMEOUT_S)
    await asyncio.gather(*(one(i, a) for i, a in enumerate(addresses)))


def ptr_query(address: str, qid: int = 0x7472) -> bytes:
    """Question DNS « PTR » de l'adresse (x.y.z.w.in-addr.arpa)."""
    labels = list(reversed(address.split("."))) + ["in-addr", "arpa"]
    qname = b"".join(bytes([len(x)]) + x.encode("ascii") for x in labels) + b"\x00"
    return qid.to_bytes(2, "big") + b"\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00" + qname + b"\x00\x0c\x00\x01"


def _dns_name(data: bytes, pos: int, depth: int = 0) -> tuple[str, int]:
    parts: list[str] = []
    while depth < 10:
        length = data[pos]
        if length == 0:
            return ".".join(parts), pos + 1
        if length & 0xC0 == 0xC0:                    # pointeur de compression
            target = ((length & 0x3F) << 8) | data[pos + 1]
            rest, _ = _dns_name(data, target, depth + 1)
            return ".".join(parts + ([rest] if rest else [])), pos + 2
        parts.append(data[pos + 1:pos + 1 + length].decode("ascii", errors="replace"))
        pos += 1 + length
    raise ValueError("nom DNS trop imbriqué")


def parse_ptr_answer(data: bytes, qid: int = 0x7472) -> str:
    """Premier nom PTR de la réponse ; "" si absent ou réponse invalide."""
    try:
        if len(data) < 12 or int.from_bytes(data[:2], "big") != qid or not data[2] & 0x80 or data[3] & 0x0F:
            return ""
        questions, answers = int.from_bytes(data[4:6], "big"), int.from_bytes(data[6:8], "big")
        pos = 12
        for _ in range(questions):
            _, pos = _dns_name(data, pos)
            pos += 4
        for _ in range(answers):
            _, pos = _dns_name(data, pos)
            rtype, length = int.from_bytes(data[pos:pos + 2], "big"), int.from_bytes(data[pos + 8:pos + 10], "big")
            pos += 10
            if rtype == 12:
                return _dns_name(data, pos)[0]
            pos += length
    except (IndexError, ValueError):
        pass
    return ""


def box_name(address: str, server: str, timeout: float = 1.0) -> str:
    """Nom de l'équipement demandé directement au DNS de la box (sous Debian, le résolveur du système ne le fait pas)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            sock.sendto(ptr_query(address), (server, 53))
            return parse_ptr_answer(sock.recv(1500))
    except OSError:
        return ""


def reverse_name(address: str, server: str = "") -> str:
    name = box_name(address, server) if server else ""
    if not name:
        try:
            name = socket.gethostbyaddr(address)[0]
        except (OSError, UnicodeError):
            name = ""
    name = name.rstrip(".")
    return "" if name.startswith("_") else clean_name(name) or ""


def interface_of(ip_addr_output: str, address: str) -> str | None:
    """Nom de l'interface qui porte `address`, d'après `ip -o -4 addr show` (« 2: enp1s0    inet 192.168.1.19/24 … »)."""
    for line in ip_addr_output.splitlines():
        parts = line.split()
        if "inet" in parts and len(parts) > parts.index("inet") + 1 and len(parts) > 1:
            if parts[parts.index("inet") + 1].split("/")[0] == address:
                name = parts[1].rstrip(":").split("@")[0]
                return name if name and "/" not in name and name != ".." else None
    return None


def parse_ethtool_wake(text: str) -> bool | None:
    """Wake-on-LAN armé d'après `ethtool <carte>` : ligne « Wake-on: g » (paquet magique) ; None si absente."""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("Wake-on:"):
            return "g" in line.split(":", 1)[1]
    return None


def parse_windows_adapter(text: str) -> tuple[str, bool | None, bool | None] | None:
    """(MAC, Wi-Fi ?, Wake-on-LAN armé ?) d'après `Get-NetAdapter … | ConvertTo-Json` (MacAddress,
    NdisPhysicalMedium : 9 = 802.11 ; Wake = WakeOnMagicPacket de Get-NetAdapterPowerManagement)."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if isinstance(data, list):
        data = data[0] if data else None
    if not isinstance(data, dict):
        return None
    mac = parse_mac(data.get("MacAddress"))
    medium = data.get("NdisPhysicalMedium")
    wake = str(data.get("Wake") or "")
    armed = True if wake.lower() in ("enabled", "2") else False if wake.lower() in ("disabled", "1", "unsupported", "0") else None
    return (mac, medium == 9 if isinstance(medium, int) else None, armed) if mac else None


def linux_wake_armed(name: str, sys_net: Path = Path("/sys/class/net"), run=subprocess.run) -> bool | None:
    """Wake-on-LAN armé sur la carte `name` : `ethtool` (Wake-on: g) s'il est installé, sinon le réveil autorisé par
    le système (`/sys/class/net/<carte>/device/power/wakeup` = enabled) ; None si rien n'est lisible."""
    import shutil
    tool = shutil.which("ethtool") or next((p for p in ("/usr/sbin/ethtool", "/sbin/ethtool") if Path(p).exists()), None)
    if tool:
        try:
            got = parse_ethtool_wake(run([tool, name], capture_output=True, text=True, timeout=5).stdout or "")
        except (OSError, subprocess.SubprocessError):
            got = None
        if got is not None:
            return got
    try:
        return (sys_net / name / "device" / "power" / "wakeup").read_text(encoding="ascii").strip() == "enabled"
    except OSError:
        return None


def own_interface(address: str, *, sys_net: Path = Path("/sys/class/net"),
                  run=subprocess.run) -> tuple[str, bool | None, bool | None] | None:
    """(MAC, Wi-Fi ?, Wake-on-LAN armé ?) de la carte réseau de la station qui porte `address` (étape 428 : la station se propose
    elle-même au réveil depuis l'application) ; None si introuvable. Lecture seule, quelques secondes au plus."""
    if parse_ip(address) is None:
        return None
    try:
        if sys.platform == "win32":
            script = (f"$i=(Get-NetIPAddress -IPAddress '{address}' -AddressFamily IPv4 -ErrorAction Stop).InterfaceIndex;"
                      "$a=Get-NetAdapter -InterfaceIndex $i;"
                      "$p=Get-NetAdapterPowerManagement -Name $a.Name -ErrorAction SilentlyContinue;"
                      "[pscustomobject]@{MacAddress=$a.MacAddress;NdisPhysicalMedium=$a.NdisPhysicalMedium;"
                      "Wake=\"$($p.WakeOnMagicPacket)\"} | ConvertTo-Json -Compress")
            done = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                       text=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return parse_windows_adapter(done.stdout or "")
        done = run(["ip", "-o", "-4", "addr", "show"], capture_output=True, text=True, timeout=5)
        name = interface_of(done.stdout or "", address)
        if name is None:
            return None
        mac = parse_mac((sys_net / name / "address").read_text(encoding="ascii").strip())
        if mac is None:
            return None
        wifi = (sys_net / name / "wireless").exists() or (sys_net / name / "phy80211").exists()
        return mac, wifi, linux_wake_armed(name, sys_net, run)
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return None


def states(devices: list[Device], answered: dict[str, bool]) -> dict[str, str]:
    """État de chaque équipement d'après les réponses aux sondes (adresse -> répond) : `on` (répond), `off` (éteint
    ou absent), `unknown` (pas d'adresse, ou équipement qui ne répond pas au ping quand il est allumé)."""
    out: dict[str, str] = {}
    for d in devices:
        if d.ip and answered.get(d.ip):
            out[d.mac] = "on"
        elif not d.ip or d.ping is False:
            out[d.mac] = "unknown"
        else:
            out[d.mac] = "off"
    return out


def scan(station_ip: str) -> tuple[str, list[Found]]:
    """(réseau sondé, équipements vus) sur le /24 de la station, sans la station elle-même ; triés par adresse."""
    network = ipaddress.IPv4Network(f"{station_ip}/24", strict=False)
    hosts = [str(h) for h in network.hosts() if str(h) != station_ip]
    asyncio.run(_icmp_only_many(hosts))
    time.sleep(0.5)
    seen = [(ip, mac) for mac, ip in arp_table().items()
            if ipaddress.IPv4Address(ip) in network and ip != station_ip]
    from concurrent.futures import ThreadPoolExecutor
    from .netprobe.station_probes import default_gateway
    box = parse_ip(default_gateway()) or ""
    with ThreadPoolExecutor(max_workers=16) as pool:
        names = list(pool.map(lambda ip: reverse_name(ip, box), [ip for ip, _ in seen]))
    found = [Found(ip=ip, mac=mac, name=name) for (ip, mac), name in zip(seen, names)]
    found.sort(key=lambda f: ipaddress.IPv4Address(f.ip))
    return str(network), found
