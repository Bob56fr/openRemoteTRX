# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""openRemoteTRX-Autotest, ESSAI CIBLÉ du mode B (étape 553) : rigctld en « -vvvvv -Z » seulement sur demande, journal
CAT lu en continu et joint à chaque commande, « ?essai=comp » gardé (liste fermée) à l'ouverture de la page."""
from __future__ import annotations

import asyncio
import socket
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from trxstation.autotest import rig as rg
from trxstation.autotest import server as sv

DATA = Path(__file__).resolve().parent / "data" / "cattrace"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_verbose_log_only_on_request() -> None:
    plain = rg.RigSettings(model=1042, port="COM12", speed=38400).args("rigctld", 4532)
    probe = rg.RigSettings(model=1042, port="COM12", speed=38400, hamlog=True).args("rigctld", 4532)
    assert "-vvvvv" not in plain and "-Z" not in plain
    assert probe[probe.index("-vvvvv") + 1] == "-Z" and probe[-2:] == ["-C", plain[-1]]


def test_real_log_of_a_yaesu_gives_ascii_frames_per_command() -> None:
    """Journal d'un VRAI rigctld 5.0 (FTDX101D, tests/data/cattrace) : trames décodées, texte ASCII lisible."""
    r = rg.Rigctld(rg.RigSettings(model=1040, port="COM1", hamlog=True))
    mark = r.hamlog_mark()
    for line in (DATA / "rigctld5-ftdx101d.log").read_text(encoding="utf-8").splitlines():
        r.feed_stderr(line + "\n")
    got = r.hamlog_since(mark)
    assert got["trames"] and all(f["texte"].endswith(";") for f in got["trames"] if f["dir"] == "tx")
    assert {f["source"] for f in got["trames"]} <= {"client", "hamlib"}
    assert got["brut"] and any("write_block" in line for line in got["brut"])
    assert r.hamlog_since(r.hamlog_mark()) == {"brut": [], "brut_coupe": False, "trames": []}
    assert rg.ascii_of("50 52 3b 0d") == "PR;."


def test_log_is_not_kept_without_the_option_but_the_tail_is() -> None:
    r = rg.Rigctld(rg.RigSettings(model=1, hamlog=False))
    r.feed_stderr("2026-12-07T16:01:39.593409-0000: write_block(): TX 3 bytes\n")
    r.feed_stderr("rig_open: error = Communication timed out\n")
    assert r.hamlog_since(0) == {"brut": [], "brut_coupe": False, "trames": []}
    assert list(r._tail)[-1] == "rig_open: error = Communication timed out"


FTDX10_COMP = """2026-12-16T10:00:00.000000-0000: rigctl_parse: called
2026-12-16T10:00:00.000100-0000: rigctl_parse.c(3784):rigctl_get_func entered
2026-12-16T10:00:00.001000-0000: write_block(): TX 3 bytes
2026-12-16T10:00:00.001001-0000: 0000    50 52 3b                                            PR;
2026-12-16T10:00:00.041000-0000: read_string_generic(): RX 2 characters, direct=1
2026-12-16T10:00:00.041001-0000: 0000    3f 3b                                               ?;
2026-12-16T10:00:00.041500-0000: newcat_get_cmd: Rig busy - retrying 1 of 3: '?;'
2026-12-16T10:00:02.450000-0000: rigctl_parse: return#3 RPRT -9""".splitlines()


def test_each_command_gets_its_own_bytes() -> None:
    class Probe(rg.Rigctld):
        async def _query(self, line: str) -> dict:
            for text in FTDX10_COMP:
                self.feed_stderr(text + "\n")
            return {"rprt": -9, "valeurs": [], "ms": 2450}

    async def run() -> dict:
        return await Probe(rg.RigSettings(model=1042, port="COM12", hamlog=True)).query("u COMP")
    got = asyncio.run(run())
    cat = got["journal_cat"]
    assert [(f["dir"], f["texte"]) for f in cat["trames"]] == [("tx", "PR;"), ("rx", "?;")]
    assert cat["trames"][1]["ms"] == 40 and cat["trames"][0]["source"] == "client"
    assert any("Rig busy" in line for line in cat["brut"])


def test_probe_parameter_kept_and_journal_requested_at_connect() -> None:
    seen: list[rg.RigSettings] = []

    class NoRig(rg.Rigctld):
        async def start(self) -> None:
            raise rg.RigError("hamlib_absent")

    async def run() -> None:
        server = sv.AutotestServer(port=free_port(), rigctld_factory=lambda s: (seen.append(s), NoRig(s))[1])
        async with TestClient(TestServer(server.app(), host="127.0.0.1", port=server.port)) as client:
            r = await client.get(f"/?t={server.token}&essai=comp&lang=en&x=1", allow_redirects=False)
            assert r.status == 302 and r.headers["Location"] == "/?essai=comp&lang=en"
            h = {"Origin": f"http://127.0.0.1:{server.port}"}
            await client.post("/api/connect", json={"modele": 1042, "port": "COM12", "journal_cat": True}, headers=h)
            await client.post("/api/connect", json={"modele": 1042, "port": "COM12", "journal_cat": "oui"}, headers=h)
        server2 = sv.AutotestServer(port=free_port())
        async with TestClient(TestServer(server2.app(), host="127.0.0.1", port=server2.port)) as client:
            r = await client.get(f"/?t={server2.token}&essai=autre", allow_redirects=False)
            assert r.headers["Location"] == "/"
    asyncio.run(run())
    assert [s.hamlog for s in seen] == [True, False]
