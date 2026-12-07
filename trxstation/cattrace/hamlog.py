# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Journal de rigctld en mode diagnostic (traceur CAT, couche B, lot T4) : docs/trace-cat-cahier-des-charges.md § 1.3.

rigctld lancé avec « -vvvvv -Z » écrit, horodatés, les octets échangés avec le poste (format relevé sur un VRAI
rigctld Hamlib 5.0.0 le 2026-12-07, journaux d'essai dans tests/data/cattrace/) :

    2026-12-07T15:58:26.432723-0000: write_block(): TX 7 bytes
    2026-12-07T15:58:26.432726-0000: 0000    fe fe 94 e0 15 02 fd                                .......
    2026-12-07T15:58:26.432894-0000: read_string_generic(): RX 9 characters, direct=1
    2026-12-07T15:58:26.432897-0000: 0000    fe fe e0 94 15 02 01 20 fd                          ....... .

(au-delà de 16 octets, lignes « 0010 … » à la suite) et les bornes de chaque commande d'un client :
« rigctl_parse: called », « rigctl_parse.c(3784):rigctl_get_level entered », « rigctl_parse: return#3 RPRT 0 ».
Les trames hors de ces bornes viennent de Hamlib lui-même (interrogation périodique, ouverture du poste).

Lecture seule : on ne fait que lire un fichier écrit par rigctld. `keep` sert aussi au filtre du journal (diag.py) :
seules ces lignes sont gardées sur le disque.
"""
from __future__ import annotations

import re
from datetime import datetime

MAX_FRAME_BYTES = 512        # trame plus longue (spectre, mémoire) : tronquée
MAX_FRAMES = 40              # trames gardées par bloc (une commande de Hamlib en envoie rarement plus de 10)

_TS = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?[+-]\d{4}"
_LINE = re.compile(rf"^({_TS}): (.*)$")
_IO = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\(\): (TX|RX) (\d+) (?:bytes|characters)")
_DUMP = re.compile(r"^(?:" + _TS + r": )?([0-9a-f]{4})    ((?:[0-9a-f]{2}(?: |$))+)")
_ENTER = re.compile(r"^rigctl_parse\.c\(\d+\):rigctl_([a-z0-9_]+) entered")
_RETURN = re.compile(r"^rigctl_parse: return#\d+ RPRT (-?\d+)")
_CALLED = "rigctl_parse: called"
_CONNECTION = re.compile(r"^Connection (opened|closed) from")


def keep(line: str) -> bool:
    """Ligne utile au traceur (le reste du journal en -vvvvv, ≈ 85 %, n'est pas écrit sur le disque)."""
    m = _LINE.match(line)
    msg = m.group(2) if m else line
    return bool(_IO.match(msg) or _DUMP.match(line) or _ENTER.match(msg) or _RETURN.match(msg)
                or msg.startswith(_CALLED) or _CONNECTION.match(msg) or msg.startswith("rigctld.c(")
                or msg.startswith("rigctld Hamlib"))


def timestamp(text: str) -> float | None:
    """« 2026-12-07T15:58:26.432723-0000 » -> heure en secondes (epoch)."""
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%f%z").timestamp()
    except ValueError:
        try:
            return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S%z").timestamp()
        except ValueError:
            return None


class HamlogParser:
    """Lit le journal ligne par ligne (`feed`) et rend les blocs terminés :
    {t, end, func (« get_freq », None pour Hamlib lui-même), source (« client » / « hamlib »), rprt, frames,
    truncated} ; frames : [{dir (« tx » / « rx »), t, hex (« fe fe 94 e0 03 fd »)}]."""

    def __init__(self) -> None:
        self._block: dict | None = None          # commande d'un client en cours
        self._loose: dict | None = None          # trames de Hamlib lui-même (hors commande)
        self._frame: dict | None = None          # trame en cours de lecture (vidage hexadécimal)
        self._need = 0
        self.lines = 0
        self.frames = 0

    def feed(self, line: str) -> list[dict]:
        self.lines += 1
        done: list[dict] = []
        line = line.rstrip("\r\n")
        m = _LINE.match(line)
        if self._frame is not None and self._need > 0:
            d = _DUMP.match(line)
            if d is not None:
                data = d.group(2).split()
                take = data[:self._need]
                if len(self._frame["bytes"]) < MAX_FRAME_BYTES:
                    self._frame["bytes"].extend(take[:MAX_FRAME_BYTES - len(self._frame["bytes"])])
                self._need -= len(take)
                if self._need <= 0:
                    self._close_frame(done)
                return done
            self._close_frame(done)              # vidage incomplet : trame gardée telle quelle
        if m is None:
            return done                          # suite d'un message sur plusieurs lignes : ignorée
        t, msg = timestamp(m.group(1)), m.group(2)
        if t is None:
            return done
        io = _IO.match(msg)
        if io is not None:
            self._frame = {"dir": io.group(1).lower(), "t": t, "bytes": []}
            self._need = int(io.group(2))
            if self._need <= 0:
                self._close_frame(done)
            return done
        if msg.startswith(_CALLED):
            self._end_block(done, None)          # commande précédente sans « return » : close quand même
            self._end_loose(done)
            self._block = {"t": t, "end": t, "func": None, "source": "client", "rprt": None, "frames": [],
                           "truncated": False}
            return done
        enter = _ENTER.match(msg)
        if enter is not None and self._block is not None and self._block["func"] is None:
            self._block["func"] = enter.group(1)
            return done
        ret = _RETURN.match(msg)
        if ret is not None:
            if self._block is not None:
                self._block["end"] = t
            self._end_block(done, int(ret.group(1)))
            return done
        if _CONNECTION.match(msg):
            self._end_block(done, None)
            self._end_loose(done)
        return done

    def flush(self) -> list[dict]:
        """Fin du journal (arrêt du mode diagnostic) : blocs en cours rendus tels quels."""
        done: list[dict] = []
        if self._frame is not None:
            self._close_frame(done)
        self._end_block(done, None)
        self._end_loose(done)
        return done

    def _close_frame(self, done: list[dict]) -> None:
        frame, self._frame, self._need = self._frame, None, 0
        if frame is None:
            return
        self.frames += 1
        item = {"dir": frame["dir"], "t": frame["t"], "hex": " ".join(frame["bytes"])}
        if self._block is not None and self._block["func"] is not None:
            target = self._block
        elif self._block is not None:
            target = self._block                 # entre « called » et « entered » : rare, gardée dans la commande
        else:
            if self._loose is not None and frame["dir"] == "tx" and any(f["dir"] == "rx" for f in self._loose["frames"]):
                self._end_loose(done)            # nouvelle question de Hamlib : nouveau bloc
            if self._loose is None:
                self._loose = {"t": frame["t"], "end": frame["t"], "func": None, "source": "hamlib", "rprt": None,
                               "frames": [], "truncated": False}
            target = self._loose
        if len(target["frames"]) < MAX_FRAMES:
            target["frames"].append(item)
        else:
            target["truncated"] = True
        target["end"] = max(target["end"], frame["t"])

    def _end_block(self, done: list[dict], rprt: int | None) -> None:
        block, self._block = self._block, None
        if block is None or block["func"] is None:
            return
        block["rprt"] = rprt
        done.append(block)

    def _end_loose(self, done: list[dict]) -> None:
        loose, self._loose = self._loose, None
        if loose is not None and loose["frames"]:
            done.append(loose)
