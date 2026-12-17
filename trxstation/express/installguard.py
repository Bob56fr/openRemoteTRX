# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Garde de l'installateur EXE (installation express, lot E4a, étape 563 ; cahier § 7.1 « Garde de fin, obligatoire »).

Lancée par l'installateur Windows AVANT de remplacer ou de retirer un fichier (installation par-dessus, mise à jour,
désinstallation), avec un Python embarqué que l'installateur extrait à part : ce fichier n'importe RIEN de la station
(bibliothèque standard seule), pour marcher quelle que soit la version déjà installée (zip, EXE, ancienne version).

Leçon de l'essai S0 du Store : une station tuée par un remplacement de fichiers a laissé rigctld orphelin, poste EN
ÉMISSION. Ici :
1. station en marche (verrou d'instance du superviseur tenu) et poste lu EN ÉMISSION : REFUS (code 3), rien n'est
   arrêté : l'opérateur finit son émission puis relance ;
2. sinon arrêt PROPRE demandé au superviseur (fichier `stop_request` du dossier d'état, comme `trx-supervisor --stop`)
   et attente qu'il ait rendu son verrou (code 4 s'il ne s'arrête pas) ;
3. un rigctld qui répond encore (orphelin, autre programme) : cache coupé, « T 0 », PTT relu jusqu'à 0 (code 5 s'il
   reste en émission : installation refusée, poste à remettre en réception à la main).
Ne peut que COUPER : aucune commande ne met le poste en émission. Toute erreur de lecture = on ne sait pas = on
s'arrête pour le cas le plus prudent (refus), jamais « on continue quand même ».

Codes de sortie : 0 station arrêtée et poste en réception (ou rien à faire) ; 3 émission en cours ; 4 la station ne
s'arrête pas ; 5 le poste reste en émission ; 2 configuration illisible.
"""
from __future__ import annotations

import argparse
import os
import socket
import sys
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

OK, CONFIG, TRANSMITTING, NO_STOP, STILL_KEYED = 0, 2, 3, 4, 5
STOP_REQUEST = "stop_request"            # = trxstation.supervisor.main.STOP_REQUEST
DEFAULT_LOCK_PORT = 47321                # = Supervisor.instance_lock_port
STOP_WAIT_S = 45.0
RX_WAIT_S = 5.0


@dataclass
class Settings:
    lock_port: int = DEFAULT_LOCK_PORT
    state_dir: Path = Path()
    rigctld_host: str = "127.0.0.1"
    rigctld_port: int = 4532


def default_root() -> Path:
    """Dossier de la station sous Windows (= trxstation.paths) ; TRX_REMOTE_HOME pour les essais."""
    if home := os.environ.get("TRX_REMOTE_HOME"):
        return Path(home)
    return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "trx-remote"


def load(config: Path | None) -> Settings:
    root = default_root()
    path = config or root / "station.toml"
    s = Settings(state_dir=root / "state")
    if not path.exists():
        return s
    with path.open("rb") as handle:
        data = tomllib.load(handle)                    # ValueError si illisible : l'appelant refuse
    sup, net = data.get("supervisor", {}), data.get("network", {})
    s.lock_port = int(sup.get("instance_lock_port", s.lock_port))
    s.state_dir = Path(sup.get("state_dir") or s.state_dir)
    s.rigctld_host = str(net.get("rigctld_host", s.rigctld_host))
    s.rigctld_port = int(net.get("rigctld_port", s.rigctld_port))
    return s


def station_running(port: int) -> bool:
    """Le superviseur tient son verrou d'instance (port local réservé)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)  # type: ignore[attr-defined]
        sock.bind(("127.0.0.1", port))
        return False
    except OSError:
        return True
    finally:
        sock.close()


class Rigctld:
    """Quelques commandes rigctld, protocole étendu (« +t » -> « PTT: 0 » … « RPRT 0 »), une connexion par commande ;
    même lecture que la sonde du superviseur (trxstation/supervisor/rigctl.py), sans en dépendre."""

    def __init__(self, host: str, port: int, timeout: float = 2.0):
        self.host, self.port, self.timeout = host, port, timeout

    def query(self, command: str) -> dict[str, str] | None:
        """Valeurs « clé: valeur » de la réponse ; None si rigctld ne répond pas ou refuse (RPRT ≠ 0)."""
        try:
            with socket.create_connection((self.host, self.port), self.timeout) as sock:
                sock.settimeout(self.timeout)
                sock.sendall(f"+{command}\n".encode("ascii"))
                buf = b""
                while True:
                    chunk = sock.recv(4096)
                    if not chunk or len(buf) > 65536:
                        return None
                    buf += chunk
                    lines = buf.decode("ascii", "replace").splitlines()
                    if lines and lines[-1].startswith("RPRT"):
                        break
        except OSError:
            return None
        values: dict[str, str] = {}
        for line in lines:
            if line.startswith("RPRT"):
                if line.split()[1:2] != ["0"]:
                    return None
            elif ": " in line:
                key, value = line.split(": ", 1)
                values[key.strip()] = value.strip()
        return values

    def answers(self) -> bool:
        try:
            with socket.create_connection((self.host, self.port), self.timeout):
                return True
        except OSError:
            return False

    def ptt(self) -> int | None:
        """PTT relu SANS cache : 0 réception, autre = émission ; None si illisible."""
        self.query("\\set_cache 0")
        values = self.query("t")
        try:
            return int(values["PTT"]) if values is not None else None
        except (KeyError, ValueError):
            return None

    def unkey(self) -> None:
        self.query("T 0")


def guard(settings: Settings, *, stop_wait_s: float = STOP_WAIT_S, rx_wait_s: float = RX_WAIT_S,
          sleep=time.sleep, clock=time.monotonic, say=print) -> int:
    rig = Rigctld(settings.rigctld_host, settings.rigctld_port)
    if station_running(settings.lock_port):
        ptt = rig.ptt()
        if ptt:                                          # lu en émission : on ne touche à rien
            say("ÉMISSION EN COURS : finis ton émission, puis relance l'installation.")
            return TRANSMITTING
        say("Arrêt de la station (le poste est remis en réception)…")
        settings.state_dir.mkdir(parents=True, exist_ok=True)
        (settings.state_dir / STOP_REQUEST).write_text("arrêt demandé par l'installateur\n", encoding="utf-8")
        deadline = clock() + stop_wait_s
        while station_running(settings.lock_port):
            if clock() > deadline:
                say(f"La station ne s'est pas arrêtée en {stop_wait_s:.0f} s : installation refusée.")
                return NO_STOP
            sleep(0.5)
    # Station arrêtée : un rigctld qui répond encore est orphelin (ou d'un autre programme) : retour en réception relu.
    if not rig.answers():
        say("Station arrêtée.")
        return OK
    deadline = clock() + rx_wait_s
    while True:
        rig.unkey()
        ptt = rig.ptt()
        if ptt == 0:
            say("Station arrêtée, poste relu en réception.")
            return OK
        if ptt is None and not rig.answers():         # rigctld vient de s'arrêter : rien ne tient plus le poste
            say("Station arrêtée.")
            return OK
        if clock() > deadline:
            say("LE POSTE RESTE EN ÉMISSION : remets-le en réception sur sa face avant ; installation refusée.")
            return STILL_KEYED
        sleep(0.3)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Garde de l'installateur : station arrêtée, poste relu en réception")
    ap.add_argument("--config", type=Path)
    args = ap.parse_args(argv)
    try:
        settings = load(args.config)
    except (OSError, ValueError, TypeError) as exc:
        print(f"Configuration illisible ({exc}) : installation refusée.")
        return CONFIG
    return guard(settings)


if __name__ == "__main__":
    raise SystemExit(main())
