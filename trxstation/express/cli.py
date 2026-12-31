# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Commande `trx-setup --express` (installation express, lot E1a, étape 558 ; cahier § 6).

Station ARRÊTÉE, fichier de configuration encore ABSENT : liste des postes (signée), détection du poste branché,
résumé, une confirmation, puis écriture de station.toml (poste, son, bandes larges R1 + 11 m, réseau local en
HTTPS, un compte « operateur » au mot de passe généré). Le moindre doute = assistant guidé (`trx-setup`, menu 2.1),
jamais une configuration devinée. AUCUNE émission : la première se fera par l'opérateur, depuis la page.
"""
from __future__ import annotations

import datetime as dt
import socket
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

from ..config import Config, Rig
from ..setup_wizard import (SetupError, _make_certificate, _query, _station_running, _t, _temp_rigctld,
                            add_client, ask_yes_no, local_addresses, write_config)
from . import ExpressError
from . import configure, deploy, detect, drivers, fetch, reminder, topology

ACCOUNT = "operateur"
# Codes de retour : 0 écrit, 1 refusé par l'opérateur, 2 impossible ici (fichier présent, station en marche),
# 3 poste non reconnu avec certitude (assistant guidé)
DONE, DECLINED, REFUSED, GUIDED = 0, 1, 2, 3


def _menu(method: str, fallback: str) -> str:
    try:
        from ..console import menu_number
        return menu_number(method)
    except Exception:                                     # console absente d'un paquet réduit : numéro connu
        return fallback


@contextmanager
def rigctld_link(model: int, port: str, speed: int, hamlib_dir: str = ""):
    """Lien de confirmation de detect.detect : rigctld temporaire, RTS et DTR au repos, PTT par CAT."""
    rig = Rig(model=model, port=port, speed=speed, ptt_type="RIG", extra_conf=list(detect.SAFE_CONF))
    with _temp_rigctld(rig, hamlib_dir=hamlib_dir) as sock:
        def query(cmd: str) -> tuple[int | None, str]:
            code, values = _query(sock, cmd)
            return code, next(iter(values.values()), "")
        yield query


# Avertissements tus à la fin de l'installation express : les alertes ntfy se règlent plus tard (menu 3.5), le message
# technique perdrait l'opérateur au moment de sa première émission (essai sur minix-bzh, étape 559)
QUIET_WARNINGS = frozenset({"warn.no_notify"})


def route_address() -> str | None:
    """Adresse de l'interface qui porte la route par défaut (celle du réseau de la maison) ; aucune donnée envoyée."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))
            return sock.getsockname()[0]
    except OSError:
        return None


def page_addresses(addresses: list[str], route: str | None) -> list[str]:
    """L'adresse de la page à montrer : celle de la route par défaut, pas celles des ponts Docker ou des machines
    virtuelles (172.17.0.1… vus sur minix-bzh) ; sans route connue, toutes."""
    return [route] if route and route in addresses else addresses


def mhz(freq: str) -> str:
    """« 3439000 » -> « 3,439 MHz » (séparateur décimal de la langue) ; valeur inattendue rendue telle quelle."""
    try:
        value = int(float(freq)) / 1e6
    except ValueError:
        return freq
    text = f"{value:.6f}".rstrip("0")
    text = text + "000"[: max(0, 3 - len(text.split(".")[1]))]
    return text.replace(".", _t("express.decimal")) + " MHz"


def _sound_names(kind: str) -> list[str]:
    from ..audio_devices import list_audio_devices
    return [name for name, _ in list_audio_devices(kind)]


def run(output: Path, *, say: Callable[[str], None] = print, confirm: Callable[[str], bool] | None = None,
        download: bool = True, state_dir: Path | None = None, link=None, probe=None,
        ports: list[topology.SerialPort] | None = None, captures: list[topology.SoundCard] | None = None,
        playbacks: list[topology.SoundCard] | None = None,
        addresses: Callable[[], list[str]] | None = None, tls_dir: Path | None = None,
        running: Callable[[Config], bool] = _station_running, password: str | None = None,
        route: Callable[[], str | None] = route_address,
        driver_check: Callable[[], list] | None = None,
        checker: Callable[[detect.Outcome], deploy.Result] | None = None,
        ask_remote: Callable[[str], bool] | None = None) -> int:
    if ask_remote is None:                              # appel sans clavier (confirm donné) : accès laissé arrêté
        ask_remote = (lambda prompt: False) if confirm else (lambda prompt: ask_yes_no(prompt, False))
    confirm = confirm or (lambda prompt: ask_yes_no(prompt, True))
    if output.exists():
        say(_t("express.exists", path=output))
        return REFUSED
    base = Config()
    if running(base):
        say(_t("express.running"))
        return REFUSED
    say(_t("express.intro"))
    if state_dir is None:
        from ..paths import default_state_dir
        state_dir = default_state_dir()
    try:
        source = fetch.current(state_dir, download=download)
    except ExpressError as exc:
        say(_t("express.list_broken", error=exc))
        return GUIDED
    say(_t("express.list", seq=source.rig_list.seq, date=source.rig_list.date,
           origin=_t(f"express.origin.{source.origin}")))
    say(_t("express.searching"))
    if driver_check is None and ports is None:      # vraie détection : pilotes USB relus (Windows) en cas d'échec
        driver_check = drivers.issues
    if checker is None and ports is None:           # vraie détection : essais de déploiement sans émission (E6a)
        def checker(outcome: detect.Outcome) -> deploy.Result:
            devices = [outcome.found.port.device] if outcome.ok and outcome.found else []
            return deploy.run(devices=devices, port=Config().network.gateway_port, data_dir=str(state_dir),
                              driver_issues=drivers.issues if outcome.ok else (lambda: []))
    if ports is None:
        ports = topology.serial_ports()
    if captures is None:
        captures = topology.sound_cards("capture", names=_sound_names("capture"))
    if playbacks is None:
        playbacks = topology.sound_cards("playback", names=_sound_names("playback"))
    outcome = detect.detect(source.rig_list, ports, captures, playbacks,
                            probe=probe or detect.serial_probe, link=link or rigctld_link)

    def show_checks() -> None:
        if checker is None:
            return
        try:
            result = checker(outcome)
        except Exception:                           # noqa: BLE001 : les essais ne bloquent jamais l'installation
            return
        express_t, monitor_t = deploy.translators()
        say(express_t("deploy.title"))
        say(deploy.format_text(result, express_t, monitor_t))
    if not outcome.ok:
        say(_t(f"express.reason.{outcome.reason}"))
        if outcome.detail:
            say(_t("express.detail", detail=outcome.detail))
        if outcome.reason in detect.DRIVER_REASONS:
            for issue in (driver_check() if driver_check else []):
                say(_t(f"express.driver.{issue.kind}", device=issue.device, vendor=issue.vendor, code=issue.code,
                       version=issue.version))
                say(_t("express.driver.url", url=issue.url))
        show_checks()
        say(_t("express.guided", menu=_menu("assistant", "2.1")))
        return GUIDED
    found = outcome.found
    say(_t("express.found", rig=found.rig.name, port=found.port.device, speed=found.speed))
    say(_t("express.reading", freq=mhz(found.freq), mode=found.mode))
    say(_t("express.sound", capture=found.capture, playback=found.playback))
    if found.rig.category != "qualifie":
        say(_t("express.compatible", menu=_menu("report", "6.3")))
    show_checks()
    if not confirm(_t("express.confirm")):
        say(_t("express.declined", menu=_menu("assistant", "2.1")))
        return DECLINED
    cfg = configure.apply(base, found)
    # accès par Internet (rf-diy.com) : proposé NON coché (décision de l'utilisateur du 2026-12-31, lot R2c)
    cfg.remote_access.enabled = ask_remote(_t("express.remote_access", menu=_menu("remote_access", "4.7")))
    found_addresses = (addresses or local_addresses)()
    hosts = found_addresses + [socket.gethostname(), f"{socket.gethostname()}.local"]
    lan = True
    try:
        _make_certificate(hosts, tls_dir or output.resolve().parent / "tls", cfg)
        cfg.network.gateway_bind, cfg.network.allow_insecure_http = "0.0.0.0", False
    except ImportError:
        say(_t("network.no_crypto"))
        cfg.network.gateway_bind, lan = "127.0.0.1", False
    secret = add_client(cfg, ACCOUNT, password)
    write_config(cfg, output, skip_warnings=QUIET_WARNINGS)
    reminder.record_install(state_dir, found.rig.model, found.rig.name, found.rig.category, dt.date.today())
    say(_t("express.account", login=ACCOUNT, password=secret))
    say(_t("password.note"))
    port = cfg.network.gateway_port
    for address in (page_addresses(found_addresses, route()) if lan else []) or ["127.0.0.1"]:
        say(_t("express.open", url=f"https://{address}:{port}"))
    say(_t("express.start", menu=_menu("start", "1.1")))
    say(_t("express.bands", count=len(cfg.bands), menu=_menu("bands", "3.2")))
    if cfg.remote_access.enabled:
        say(_t("express.remote_access_on", menu=_menu("remote_access", "4.7")))
    say(_t("express.later"))
    return DONE

