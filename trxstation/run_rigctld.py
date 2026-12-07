# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Lance rigctld avec les réglages de station.toml (utilisé par l'unit systemd rigctld.service)."""
from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
from pathlib import Path

from . import config as cfgmod
from .cattrace import diag
from .hamlib import rigctld_command
from .paths import default_config_path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="trx-rigctld")
    ap.add_argument("--config", type=Path, default=default_config_path())
    ap.add_argument("--print", action="store_true", help="affiche la commande sans l'exécuter")
    args = ap.parse_args(argv)
    try:
        cfg = cfgmod.load(args.config)
    except cfgmod.ConfigError as exc:
        print("Configuration invalide :\n  - " + "\n  - ".join(exc.problems), file=sys.stderr)
        return 2
    if args.print:
        print(" ".join(cfg.rig.rigctld_args(cfg.network.rigctld_host, cfg.network.rigctld_port)
                       + cfgmod.spectrum_rigctld_conf(cfg)))
        return 0
    try:
        command = rigctld_command(cfg)
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 3
    state_dir = cfg.supervisor.state_dir
    req = diag.wanted(state_dir)       # mode diagnostic du traceur CAT (couche B, lot T4) demandé et pas échu
    if req is not None:
        return _run_diagnostic(command, req, state_dir)
    if os.name == "nt":                # Windows : execv ne remplace pas le processus, on attend rigctld
        proc = subprocess.Popen(command)
        diag.mark_applied(state_dir, None, proc.pid)
        return proc.wait()
    diag.mark_applied(state_dir, None, os.getpid())   # même numéro de processus après execv
    os.execv(command[0], command)      # remplace ce processus : systemd suit directement rigctld


def _run_diagnostic(command: list[str], req: dict, state_dir) -> int:
    """rigctld en « -vvvvv -Z », journal filtré vers state_dir/cattrace/rigctld-b.log (diag.Pump, jamais bloquant).
    Ce processus reste le parent : un arrêt (SIGTERM de systemd) est transmis à rigctld."""
    print(f"trx-rigctld : mode diagnostic du traceur CAT jusqu'à {req['until']:.0f} (journal de rigctld dans "
          f"{diag.folder(state_dir) / diag.LOGFILE})", file=sys.stderr)
    proc, pump = diag.start_logged(command, req, state_dir)
    diag.mark_applied(state_dir, req, proc.pid)

    def forward(signum, _frame) -> None:
        try:
            proc.send_signal(signum)
        except OSError:
            pass

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, forward)
        except (ValueError, OSError):
            pass
    code = proc.wait()
    pump.join(5)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
