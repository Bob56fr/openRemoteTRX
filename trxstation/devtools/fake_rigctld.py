# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Faux rigctld (protocole étendu) pour développer et tester sans Hamlib ni poste.

Usage manuel (ex. sous Windows, pour lancer la passerelle sans matériel) :
    python -m trxstation.devtools.fake_rigctld --port 4532

Usage en test : voir tests/test_cat.py. Les attributs `errors` (code RPRT par commande),
`delay_s` et `drop_connections()` permettent de simuler des pannes.
Le faux poste enregistre toutes les commandes reçues, dont tout PTT (`ptt_set_calls`).

Cache du PTT (`cache_timeout_ms`, 0 par défaut = pas de cache) : imite Hamlib (relevé dans rig.c de Hamlib 5.0,
étape 176) : après « T x », rigctld garde la valeur COMMANDÉE et la renvoie à « t » sans interroger le poste tant
qu'elle a moins de `cache_timeout_ms` ; « \\set_cache N » / « \\get_cache » le règlent comme le vrai.
"""
from __future__ import annotations

import argparse
import asyncio
import re
import time

from .loop_noise import install_quiet_reset_handler


class FakeRigctld:
    def __init__(self) -> None:
        self.freq = 14_200_000
        self.mode = "USB"
        self.passband = 2400
        self.strength = -54
        self.levels: dict[str, float] = {"ALC": 0.0, "SWR": 1.1, "RFPOWER_METER": 0.0, "COMP_METER": 0.0, "PREAMP": 10,
                                         "ATT": 0, "AGC": 3, "SQL": 0.2, "RFPOWER": 1.0, "VD_METER": 13.8, "TEMP_METER": 31.0,
                                         "NR": 0.4, "NB": 5.0, "AF": 0.5}
        self.funcs: dict[str, int] = {"NR": 0, "NB": 1, "AIP": 0, "ANF": 0, "MN": 0, "COMP": 0, "TUNER": 0, "RIT": 0, "XIT": 0}
        # Split et clarifieur, formats relevés sur un vrai rigctld (IC-7300MK2, Hamlib 5) : « Split: 0 / TX VFO: currVFO »,
        # « TX Frequency: 0 » hors split, « RIT: 20 » et « XIT: 20 » (décalage commun au RIT et au ΔTX sur ce poste).
        self.split = 0
        self.split_freq = 0
        self.rit = 0
        self.xit = 0
        self.ptt = 0
        self.tx_power: float | None = None   # RFPOWER_METER lu EN ÉMISSION (ex. 0.05 comme un vrai poste) ; None = `levels`
        self.cache_timeout_ms = 0          # Hamlib : 500 ms (4.x) ou 1000 ms (5.0) par défaut ; 0 = pas de cache
        self._ptt_cache: tuple[int, float] | None = None   # (valeur, instant) mise par « T » ou par une vraie lecture
        self.writable_levels = {"SQL", "AGC", "PREAMP", "RFPOWER", "ATT", "NR", "NB"}   # « L » accepté (les autres : RPRT -11)
        self.vfo = "VFOA"         # « VFO: VFOA » (format relevé sur rigctld 4.7.2) ; None = poste qui ne le dit pas (RPRT -11)
        self.ascii: dict[str, str] = {}   # réponses aux lectures brutes « w » (ex. {"FT;": "FT0;"}) ; absente = RPRT -5
        self.dcd: bool | None = None   # squelch ouvert (« \get_dcd ») ; None = poste qui ne le dit pas (RPRT -11)
        # Décalage relais (« Repeater Shift: None / + / - », « Repeater Offset: 600000 », relevés sur rigctld 4.7.2,
        # 2026-11-26) ; None = poste qui ne le connaît pas (RPRT -4, comme un backend sans get_rptr_shift), étape 401
        self.rptr_shift: str | None = None
        self.rptr_offs: int | None = None
        # Vrai rigctld (tests/rigctl_parse.c) : tant qu'il se CROIT le poste éteint, il refuse toute commande sauf
        # l'alimentation par RPRT -20, « T 0 » compris ; \get_powerstat d'un poste allumé le détrompe (étape 401)
        self.believes_off = False
        self.commands: list[str] = []
        self.errors: dict[str, int] = {}   # clé = lettre de commande (« l », « F »...) -> code RPRT
        self.delay_s = 0.0
        self.slow: dict[str, float] = {}   # commande exacte (ex. « u COMP ») -> délai avant la réponse (Yaesu FTDX10 : 2,5 s)
        self.fail_t = 0            # les N prochaines commandes T échouent (RPRT -5)
        self.ignore_unkey = False  # « T 0 » accepté mais le PTT reste actif (poste bloqué)
        self.bare = False          # réponses SANS libellé (« 14200000 » au lieu de « Frequency: 14200000 »)
        self.broken_strength = False  # « l STRENGTH » répond sans aucune valeur
        # Alimentation (« Power Status: 1 », relevé sur rigctld 4.7.2 avec un FTDX10, 2026-11-19) : éteint, le poste
        # ne répond plus (RPRT -5) qu'à \get_powerstat / \set_powerstat et aux réglages de rigctld lui-même.
        self.powered = 1
        self.power_supported = True       # False : \get_powerstat et \set_powerstat refusés (RPRT -4)
        self.boot_s = 0.0                 # après « \set_powerstat 1 » : muet encore ce délai (le poste démarre)
        self.ptt_at_boot = 0              # 1 : le poste s'allume EN ÉMISSION (ligne RTS d'un PTT série, test de panne)
        self.off_refuses = False          # True : éteint, « \get_powerstat » REFUSÉ (RPRT -9) comme un IC-7300MK2
        # Menus Icom lus par une trame CI-V brute (« W », TOT du poste, trxstation/rigsettings/tot.py) : trame de demande (octets
        # FE FE … FD) -> valeur ; trame absente = aucune réponse (RPRT -5, comme un poste muet). `civ_echo` : le poste
        # renvoie d'abord la demande (écho CI-V en marche), comme l'IC-7300MK2 relevé le 2026-11-20.
        self.civ_menus: dict[bytes, int] = {}
        self.civ_echo = True
        # Écriture d'un menu (« 1A 05 <menu> <valeur> », gateway/rig_settings.py ; niveau sur deux octets si la valeur
        # rangée en a deux, USB MOD Level, gateway/digital_cal.py) : trame de lecture du même menu connue
        # => valeur rangée dans `civ_menus` et acquittement FB ; `civ_write_refused` = refus FA ; `civ_write_ignored` =
        # acquitté mais rien ne change (relecture fausse) ; `civ_writes` = trames d'écriture reçues
        self.civ_write_refused = False
        self.civ_write_ignored = False
        self.civ_writes: list[bytes] = []
        self.civ_bad_counts: list[int] = []   # lectures « W » dont le nombre d'octets attendu était faux
        self._booting_until = 0.0
        self.port = 0
        self._server: asyncio.AbstractServer | None = None
        self._writers: set[asyncio.StreamWriter] = set()

    @property
    def ptt_set_calls(self) -> int:
        return sum(1 for c in self.commands if c[1:2] == "T" or c.lower().startswith("+\\set_ptt"))

    @property
    def ptt_commands(self) -> list[int]:
        """Valeurs successives envoyées par « T » (1 = émission, 0 = réception)."""
        return [int(c.split()[-1]) for c in self.commands if c[1:2] == "T" and c.split()[-1].lstrip("-").isdigit()]

    def count_command(self, text: str) -> int:
        """Nombre de fois qu'une commande exacte (ex. « l STRENGTH ») a été reçue."""
        return sum(1 for c in self.commands if c.lstrip("+") == text)

    def count(self, letter: str) -> int:
        return sum(1 for c in self.commands if c[1:].split(" ")[0] == letter)

    async def start(self, port: int = 0) -> int:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", port)
        self.port = self._server.sockets[0].getsockname()[1]
        return self.port

    async def stop(self) -> None:
        self.drop_connections()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    def drop_connections(self) -> None:
        for writer in list(self._writers):
            writer.close()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._writers.add(writer)
        try:
            while True:
                raw = await reader.readline()
                if not raw:
                    break
                line = raw.decode(errors="replace").strip()
                self.commands.append(line)
                delay = self.slow.get(line.lstrip("+"), self.delay_s)
                if delay:
                    await asyncio.sleep(delay)
                writer.write(self._reply(line).encode())
                await writer.drain()
        except ConnectionError:
            pass
        finally:
            self._writers.discard(writer)
            writer.close()

    def _out(self, label: str, value) -> str:
        return f"{value}\n" if self.bare else f"{label}: {value}\n"

    def _reply(self, line: str) -> str:
        parts = line.lstrip("+").split()
        if not parts:
            return "RPRT -1\n"
        key, args = parts[0], parts[1:]
        if key in self.errors:
            return f"RPRT {self.errors[key]}\n"
        if self.believes_off and key not in ("\\get_powerstat", "\\set_powerstat", "\\set_cache", "\\get_cache"):
            return "RPRT -20\n"
        if key == "\\get_powerstat":
            if not self.power_supported:
                return "RPRT -4\n"
            on = self.powered and time.monotonic() >= self._booting_until
            if on:
                self.believes_off = False
            if not on and self.off_refuses:
                return "RPRT -9\n"             # Icom éteint (IC-7300MK2, 2026-11-19) : lecture refusée, pas « 0 »
            return f"get_powerstat:\n{self._out('Power Status', 1 if on else 0)}RPRT 0\n"
        if key == "\\set_powerstat" and args:
            if not self.power_supported:
                return "RPRT -4\n"
            value = int(args[0])
            if value == 1 and not self.powered:
                self._booting_until = time.monotonic() + self.boot_s
                self.ptt = self.ptt_at_boot
            elif value == 0:
                self.ptt = 0
            self.powered = 1 if value == 1 else 0
            return f"set_powerstat: {args[0]}\nRPRT 0\n"
        if key not in ("\\set_cache", "\\get_cache") and (not self.powered or time.monotonic() < self._booting_until):
            return "RPRT -5\n"                 # poste éteint ou qui démarre : muet
        try:
            if key == "f":
                return f"get_freq:\n{self._out('Frequency', self.freq)}RPRT 0\n"
            if key == "F":
                self.freq = int(float(args[0]))
                return f"set_freq: {args[0]}\nRPRT 0\n"
            if key == "m":
                return f"get_mode:\n{self._out('Mode', self.mode)}{self._out('Passband', self.passband)}RPRT 0\n"
            if key == "M":
                self.mode = args[0]
                if int(args[1]) != -1:                  # -1 = largeur inchangée (Hamlib RIG_PASSBAND_NOCHANGE)
                    self.passband = int(args[1])
                return f"set_mode: {args[0]} {args[1]}\nRPRT 0\n"
            if key == "l" and args[:1]:
                if self.broken_strength and args[0] == "STRENGTH":
                    return "get_level: STRENGTH\nRPRT 0\n"
                value = self.strength if args[0] == "STRENGTH" else self.levels.get(args[0])
                if args[0] == "RFPOWER_METER" and self.ptt and self.tx_power is not None:
                    value = self.tx_power              # puissance mesurée pendant l'émission (None = celle de `levels`)
                if value is None:
                    return "RPRT -11\n"
                return f"get_level: {args[0]}\n{self._out('Level Value', value)}RPRT 0\n"
            if key == "u" and args:
                if args[0] not in self.funcs:
                    return "RPRT -11\n"
                return f"get_func: {args[0]}\n{self._out('Func Status', self.funcs[args[0]])}RPRT 0\n"
            if key == "U" and len(args) == 2:
                if args[0] not in self.funcs or args[1] not in ("0", "1"):
                    return "RPRT -11\n"
                self.funcs[args[0]] = int(args[1])
                return f"set_func: {args[0]} {args[1]}\nRPRT 0\n"
            if key == "L" and len(args) == 2:
                if args[0] not in self.writable_levels:
                    return "RPRT -11\n"
                self.levels[args[0]] = (int(args[1]) if args[0] in ("AGC", "PREAMP", "ATT") or (args[0].startswith("SPECTRUM_") and args[0] != "SPECTRUM_REF") else float(args[1]))
                return f"set_level: {args[0]} {args[1]}\nRPRT 0\n"
            if key == "s":
                vfo = "VFOB" if self.split else "currVFO"
                return f"get_split_vfo:\n{self._out('Split', self.split)}{self._out('TX VFO', vfo)}RPRT 0\n"
            if key == "S" and len(args) == 2:
                self.split = int(args[0])
                return f"set_split_vfo: {args[0]} {args[1]}\nRPRT 0\n"
            if key == "i":
                return f"get_split_freq:\n{self._out('TX Frequency', self.split_freq if self.split else 0)}RPRT 0\n"
            if key == "I" and args:
                self.split_freq = int(float(args[0]))
                return f"set_split_freq: {args[0]}\nRPRT 0\n"
            if key == "j":
                return f"get_rit:\n{self._out('RIT', self.rit)}RPRT 0\n"
            if key == "J" and args:
                self.rit = int(args[0])
                return f"set_rit: {args[0]}\nRPRT 0\n"
            if key == "z":
                return f"get_xit:\n{self._out('XIT', self.xit)}RPRT 0\n"
            if key == "Z" and args:
                self.xit = int(args[0])
                return f"set_xit: {args[0]}\nRPRT 0\n"
            if key == "r":
                if self.rptr_shift is None:
                    return "RPRT -4\n"
                return f"get_rptr_shift:\n{self._out('Repeater Shift', self.rptr_shift)}RPRT 0\n"
            if key == "o":
                if self.rptr_offs is None:
                    return "RPRT -4\n"
                return f"get_rptr_offs:\n{self._out('Repeater Offset', self.rptr_offs)}RPRT 0\n"
            if key == "\\get_dcd":                  # détection de porteuse (squelch ouvert), étape 396
                if self.dcd is None:
                    return "RPRT -11\n"
                return f"get_dcd:\n{self._out('DCD', 1 if self.dcd else 0)}RPRT 0\n"
            if key == "v":
                if self.vfo is None:
                    return "RPRT -11\n"
                return f"get_vfo:\n{self._out('VFO', self.vfo)}RPRT 0\n"
            if key == "t":
                now = time.monotonic()
                cached = self._ptt_cache
                if cached is not None and (now - cached[1]) * 1000 < self.cache_timeout_ms:
                    return f"get_ptt:\n{self._out('PTT', cached[0])}RPRT 0\n"        # sans interroger le « poste »
                self._ptt_cache = (self.ptt, now)
                return f"get_ptt:\n{self._out('PTT', self.ptt)}RPRT 0\n"
            if key == "T":
                value = int(args[0])
                if self.fail_t > 0:
                    self.fail_t -= 1
                    return "RPRT -5\n"
                if not (value == 0 and self.ignore_unkey):
                    self.ptt = value
                self._ptt_cache = (value, time.monotonic())                       # valeur COMMANDÉE, comme Hamlib
                return f"set_ptt: {args[0]}\nRPRT 0\n"
            if key == "w" and len(args) == 1:          # lecture ASCII brute (Yaesu : « FT; », « FA; »), étape 397
                if args[0] not in self.ascii:
                    return "RPRT -5\n"
                return f"send_cmd: {args[0]}\n{self._out('Reply', self.ascii[args[0]])}RPRT 0\n"
            if key == "W" and len(args) == 2:
                frame = bytes(int(h, 16) for h in re.findall(r"\\0x([0-9A-Fa-f]{2})", args[0]))
                read_frame, written = frame[:-2] + frame[-1:], frame[-2]
                stored = self.civ_menus.get(frame[:-3] + frame[-1:])
                if frame not in self.civ_menus and isinstance(stored, bytes) and len(stored) == 2:
                    read_frame, written = frame[:-3] + frame[-1:], frame[-3:-1]     # niveau sur deux octets BCD
                if frame not in self.civ_menus and read_frame in self.civ_menus and frame[4:6] == b"\x1a\x05":
                    self.civ_writes.append(frame)
                    if int(args[1]) != len(frame) + 6:        # écho + FE FE E0 <poste> FB FD : sinon rigctld bloqué
                        self.civ_bad_counts.append(int(args[1]))
                        return "RPRT -5\n"
                    if not self.civ_write_refused and not self.civ_write_ignored:
                        self.civ_menus[read_frame] = written
                    code = 0xFA if self.civ_write_refused else 0xFB
                    data = (frame if self.civ_echo else b"") + bytes([0xFE, 0xFE, frame[3], frame[2], code, 0xFD])
                    shown = "".join(f"\\0x{b:02X}" for b in data)
                    return f"send_cmd_rx: {args[0]} {args[1]}\nReply: {shown} {args[1]}\nRPRT 0\n"
                if frame not in self.civ_menus:
                    return "RPRT -5\n"
                value = self.civ_menus[frame]          # un octet (int) ou plusieurs (bytes : USB MOD Level, deux octets BCD)
                value = value if isinstance(value, bytes) else bytes([value])
                answer = bytes([0xFE, 0xFE, frame[3], frame[2]]) + frame[4:-1] + value + b"\xFD"
                data = (frame if self.civ_echo else b"") + answer
                if int(args[1]) != len(data):          # un vrai rigctld attend ce nombre d'octets et se BLOQUE (2026-12-28)
                    self.civ_bad_counts.append(int(args[1]))
                    return "RPRT -5\n"
                shown = "".join(f"\\0x{b:02X}" for b in data)
                return f"send_cmd_rx: {args[0]} {args[1]}\nReply: {shown} {args[1]}\nRPRT 0\n"
            if key == "\\set_cache" and args:
                self.cache_timeout_ms = int(args[0])
                return f"set_cache: {args[0]}\nRPRT 0\n"
            if key == "\\get_cache":
                return f"get_cache:\n{self._out('Timeout (msecs)', self.cache_timeout_ms)}RPRT 0\n"
        except (IndexError, ValueError):
            return "RPRT -1\n"
        return "RPRT -4\n"


async def _serve(port: int) -> None:
    install_quiet_reset_handler(asyncio.get_running_loop())
    fake = FakeRigctld()
    await fake.start(port)
    print(f"Faux rigctld en écoute sur 127.0.0.1:{fake.port} (Ctrl+C pour arrêter)")
    await asyncio.Event().wait()


def main() -> None:
    ap = argparse.ArgumentParser(description="Faux rigctld pour le développement")
    ap.add_argument("--port", type=int, default=4532)
    args = ap.parse_args()
    try:
        asyncio.run(_serve(args.port))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
