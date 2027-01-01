# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Point d'entrée de la passerelle : `python -m trxstation.gateway.main` (commande `trx-gateway`).

Assemble : liaison CAT, couche de sécurité PTT, audio (réception diffusée, émission derrière la
porte du PTT), fichier d'état et API WebRTC. Sans client autorisé ([[clients]]) ou sans aiortc,
il n'y a pas d'API : le poste reste en réception, ce qui est le comportement sûr.

Arrêt propre sur SIGTERM / SIGINT (et SIGBREAK sous Windows) : l'émission est coupée avant de
quitter. En mode géré, `--parent-pid` fait quitter la passerelle (après coupure) si le
superviseur disparaît.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import ssl
import sys
from pathlib import Path

from .. import __version__
from .. import config as cfgmod
from .. import rigspec
from ..cattrace import CatTracer
from ..cattrace.layerb import LayerBReader
from ..cattrace.panel import overrides_of
from ..asyncio_noise import install_quiet_handler
from ..audio_devices import real_device_names
from ..config import Config, exposure_problem
from ..layout import LayoutStore
from ..modules.gateway_bridge import ModuleBridge
from ..logsetup import add_json_journal, setup_logging
from ..paths import default_config_path
from ..procutil import pid_alive
from ..spectrum.service import SpectrumService
from ..station_id import ensure_station_id
from ..stats.counter import FILE_NAME as COUNTER_FILE, TxCounter
from ..online import ntfy_record
from ..supervisor.notify import Notifier
from .access_watch import AccessWatcher
from .api.access import OPERATOR, AccessControl, ListenerSwitch, listener_muted
from .api.overload import Limits, LagMeter, OverloadGuard, system_sampler
from .audio import AudioConfigError, AudioPipeline
from .audio.beeps import BeepStore, TailPlayer
from .audio.xruns import XrunWatch
from .bugreports import ReportStore
from .cat import CatLink, load_capabilities
from .memories import MemoryStore
from .power import PowerControl
from .voice_profiles import VoiceProfileStore
from ..swr.runner import SwrRunner
from .cw import CwKeyer
from .digital_cal import DigitalCalibration
from ..digitalcal.store import FILE_NAME as CAL_FILE, CalStore
from ..swr.store import SwrStore
from .safety import PttController
from .status import StatusPublisher
from ..errors import codes
from ..errors.emit import add_sink, emit_event, remove_sink

log = logging.getLogger("trx-gateway")


async def _watch_parent(pid: int, stop: asyncio.Event, every_s: float = 1.0) -> None:
    while not stop.is_set():
        if not pid_alive(pid):
            emit_event(codes.ORT_8017, logger=log, pid=pid)
            stop.set()
            return
        await asyncio.sleep(every_s)


async def run(cfg: Config, *, stop: asyncio.Event | None = None, parent_pid: int | None = None,
              config_path: Path | None = None) -> None:
    """`config_path` : station.toml relu à chaud pour [[clients]] et [access] (visiteurs) ; None = jamais relu."""
    stop = stop or asyncio.Event()
    try:
        capabilities = await load_capabilities(cfg.rig.model, cfg.tools.hamlib_dir)
    except Exception as exc:                       # Hamlib absent ou format inattendu : l'interface s'adapte
        emit_event(codes.ORT_2014, logger=log, detail=str(exc))
        capabilities = None
    card = _rig_card(cfg)                          # carte son du poste qui peut manquer et revenir (rigcard.py)
    pipeline = AudioPipeline(cfg.audio, source=card.source, sink=card.sink) if card is not None \
        else AudioPipeline(cfg.audio)              # sources d'essai (tone:, file:) : AudioConfigError = arrêt franc
    try:
        await pipeline.start()                     # AVANT la liaison CAT et la sécurité PTT : un échec ne laisse rien derrière
    except BaseException:
        await pipeline.stop()
        raise
    link = CatLink(cfg.network.rigctld_host, cfg.network.rigctld_port, capabilities=capabilities)
    link.client.tracer = _start_cattrace(cfg)      # traceur CAT, lecture seule, en mémoire (étape 492, lot T1)
    beeps =BeepStore(Path(cfg.supervisor.state_dir) / "beeps.json")   # roger bip, bip de liaison perdue (téléphone)
    tail = TailPlayer(pipeline.tx_sink, beeps, gain_db=cfg.audio.tx_gain_db)   # bips et trame SELCALL entendus aussi des visiteurs
    ctrl = PttController(link, cfg, audio_gate=pipeline.gate.set_open, tail=tail)
    # Statistiques d'usage (ST1) : temps d'émission par client et par bande, LECTURE SEULE de l'état du PTT
    tx_counter = TxCounter(Path(cfg.supervisor.state_dir) / COUNTER_FILE, carrier=lambda: ctrl.tx_carrier)
    ctrl.add_listener(tx_counter.on_ptt)
    ctrl.alert = Notifier(cfg.supervisor.notify_url, lang=cfg.supervisor.notify_lang,   # ORT-5020 / 5042 (étape 418)
                          record=ntfy_record(cfg, "passerelle")).alert
    if card is not None:
        ctrl.audio_ready = lambda: card.available                     # carte absente : émission refusée
        # carte perdue PENDANT une émission seulement (en réception, rien à couper : étape 418)
        card.on_lost = lambda: (asyncio.get_running_loop().create_task(ctrl.force_rx("audio_lost"))
                                if ctrl.snapshot().state != "RX" else None)
    pipeline.gate.owner_provider = lambda: ctrl.snapshot().owner     # seul le propriétaire de l'émission est entendu
    pipeline.selcall = _start_selcall(cfg, pipeline, ctrl, link)        # [selcall] enabled = false : rien
    breizh_link = _start_breizh(cfg, pipeline, config_path)              # [breizh] enabled = false : rien
    pipeline.freedv = _start_freedv(cfg, pipeline)                       # [freedv] enabled = false : rien
    pipeline.channels = _start_channels(pipeline, link, ctrl)            # bus de canaux (lot MC1) : réception seule
    pipeline.ft8 = _start_ft8(cfg, pipeline.channels, link, ctrl)        # [ft8] enabled = false : rien (lot W1b)
    # étalonnage du niveau d'émission numérique (lot N2) : émission NORMALE d'un opérateur, jamais lancée d'office
    pipeline.digital_cal = DigitalCalibration(ctrl, cfg, CalStore(Path(cfg.supervisor.state_dir) / CAL_FILE), tail)
    pipeline.ft8_tx = _start_ft8_tx(cfg, pipeline.ft8, ctrl, pipeline.digital_cal, tail)   # [ft8] tx_enabled
    spectrum = SpectrumService(cfg.spectrum, link, ctrl, model=cfg.rig.model)   # [spectrum] source = "civ_port" ; sinon inactif
    access = AccessControl(cfg.clients, cfg.access)       # rôles, quotas, présence de l'opérateur (visiteurs)
    access.switch = ListenerSwitch(Path(cfg.supervisor.state_dir) / "listeners.json")   # commutateur de l'opérateur
    publisher = StatusPublisher(cfg.supervisor.status_path, link, ctrl, pipeline=pipeline, spectrum=spectrum,
                                presence=lambda: access.presence(OPERATOR))
    tasks = [asyncio.create_task(link.run()), asyncio.create_task(publisher.run()),
             asyncio.create_task(XrunWatch(pipeline.source).run(stop)), asyncio.create_task(tx_counter.run(stop))]   # décrochages de la carte son : ORT-3010
    if card is not None:
        tasks.append(asyncio.create_task(card.watch(stop)))           # recherche de la carte absente
    if breizh_link is not None:
        tasks.append(asyncio.create_task(breizh_link.run(stop)))
    if pipeline.ft8 is not None:
        tasks.append(asyncio.create_task(pipeline.ft8.run(stop)))     # suivi du mode du poste, décodage en mode FT8
    if link.client.tracer is not None:            # couche B du traceur CAT (mode diagnostic, lot T4) : lecture seule
        tasks.append(asyncio.create_task(LayerBReader(cfg.supervisor.state_dir, link.client.tracer).run(stop)))
    if parent_pid is not None:
        tasks.append(asyncio.create_task(_watch_parent(parent_pid, stop)))
    manager = runner = rig_settings = tunnel_site = None
    bridge = ModuleBridge(cfg, ctrl, link, clients=lambda: _client_sessions(manager))
    if pipeline.ft8_tx is not None:
        pipeline.ft8_tx.on_qso = bridge.publish_ft8_qso    # fiche d'un QSO FT8 complet vers le module journal (W3a)
    try:
        await ctrl.start()
        await spectrum.start()                     # n'ouvre le second port qu'en réception confirmée
        manager, runner, registry = await _start_api(cfg, ctrl, link, pipeline, capabilities, spectrum, access,
                                                     tx_counter=tx_counter)
        tunnel_site = getattr(manager, "tunnel_site", None)    # accès par Internet ([remote_access] enabled)
        if tunnel_site is not None:
            tunnel_site.on_notice = manager.broadcast_service_notice   # message du service vers les clients (669)
            tunnel_site.alert = Notifier(cfg.supervisor.notify_url, lang=cfg.supervisor.notify_lang,
                                         record=ntfy_record(cfg, "passerelle")).alert   # certificat étranger (R5)
            manager.service_notice = tunnel_site.notice
            await tunnel_site.start(stop)          # toute erreur : ORT-4606, la station continue sans
        power = PowerControl(cfg, link, ctrl, alert=Notifier(cfg.supervisor.notify_url,
                                                             lang=cfg.supervisor.notify_lang,
                                                             record=ntfy_record(cfg, "passerelle")).alert)
        publisher.power_status = power.snapshot                                 # superviseur : poste éteint exprès ?
        if manager is not None:
            manager.power = power if power.available else None                  # [power] enabled et poste capable

            def diffusing() -> str:
                status = manager.diffusion_status() if getattr(manager, "diffusion_status", None) else None
                return "diffusion" if isinstance(status, dict) and status.get("active") else ""
            if power.available and cfg.power.idle_off:
                tasks.append(asyncio.create_task(power.run_idle(stop, lambda: len(manager.peers), diffusing)))
        if manager is not None:
            manager.channels = pipeline.channels        # bus de canaux : usages de la passerelle (FT8, SSTV…)
            manager.sstv = _start_sstv(cfg, pipeline.channels, stop, tasks)   # opérateurs en mode SSTV (lot SS1b)
            manager.sstv_tx = _start_sstv_tx(cfg, ctrl, manager.sstv, pipeline.digital_cal, tail)   # [sstv] tx_enabled
            ctrl.voice_block = voice_block(pipeline.ft8, manager.sstv)       # Q11 : pas de phonie en SSTV non plus
        if manager is not None and cfg.sqlvox.bench:          # banc du SQLvox (lot SV1) : réception seule
            from ..sqlvox.bench import BenchStore, RxRing
            ring = RxRing(transmitting=lambda: ctrl.snapshot().state != "RX")
            pipeline.hub.taps.append(ring.feed)
            manager.sqlvox_bench = BenchStore(Path(cfg.supervisor.state_dir) / "sqlvox-banc", ring,
                                              max_clips=cfg.sqlvox.bench_max)
        if manager is not None and cfg.safety.rig_tot_warn:
            from ..rigsettings.tot import RigTotStore
            manager.rig_tot = RigTotStore(Path(cfg.supervisor.state_dir) / "rig_tot.json")   # TOT du poste (lecture)
            publisher.rig_tot_status = manager.rig_tot.snapshot                 # trx-monitor : TOT du poste
        if manager is not None:                     # Wake-on-LAN (étape 428) : liste du menu 8.6, station comprise
            from .. import wol
            from .wol_list import WolList
            manager.wol = WolList(wol.list_path(config_path or default_config_path()))
            tasks.append(asyncio.create_task(manager.wol.run(stop)))
            from .host_shutdown import HostShutdown          # arrêt du PC depuis l'application (étape 429)
            manager.host_shutdown = HostShutdown(cfg, link, ctrl, manager.wol, power if power.available else None)
        rig_settings = None
        if manager is not None:                     # réglages de menu du poste pour le distant (cahier « bascule-distant »)
            from .rig_settings import RigSettingsManager
            rig_settings = RigSettingsManager(
                cfg.rig.model, cfg.rig_settings.mode, link, ctrl, cfg.supervisor.state_dir,
                operators=lambda: sum(1 for p in manager.peers.values() if getattr(p, "role", "") != "listener"),
                tuner_used=bool(getattr(cfg.rig, "tuner", False)))
            if rig_settings.available or rig_settings.pending_restore:
                manager.rig_settings = rig_settings
                ctrl.tx_precheck = rig_settings.tx_refusal          # refus « rig_mod_mic » (micro du poste)
                power.before_off = lambda: rig_settings.restore("power_off")
                publisher.rig_settings_status = rig_settings.summary            # console 2.11, trx-monitor, 1.3
                tasks.append(asyncio.create_task(rig_settings.run(stop)))
            else:
                rig_settings = None
        digital_rx = None
        if manager is not None:                     # réglages de réception en mode numérique (lot N1)
            digital_rx = _start_digital_rx(cfg, link, ctrl, pipeline, manager, power, tasks, stop)
            publisher.digital_rx_status = digital_rx.summary              # console 5.8 : filtre, AGC, réglages
            if getattr(pipeline, "digital_cal", None) is not None:
                pipeline.digital_cal.rx_settling = digital_rx.settling     # contrôle : attend la bascule d'entrée
        if manager is not None:                     # scan de fréquences (docs/scan-cahier-des-charges.md), réception seule
            from ..scan.runner import ScanRunner
            manager.scan = scan = ScanRunner(ctrl, cfg, manager.memories, cfg.supervisor.state_dir,
                                             spectrum=spectrum)     # balayages du poste : scan guidé
            previous_check = ctrl.tx_precheck

            async def tx_check(mode, _previous=previous_check, _scan=scan):
                why = await _scan.tx_refusal(mode)          # coupleur du scan pas remis : émission refusée
                return why if why else (await _previous(mode) if _previous is not None else None)
            ctrl.tx_precheck = tx_check
            publisher.scan_status = scan.status             # trx-monitor, console 5.9 : scan en cours (lot SC6a)
            tasks.append(asyncio.create_task(scan.run(stop)))   # remise en état restée en attente (plantage)
        if manager is not None and getattr(manager, "swr", None) is not None:
            publisher.swr_status = manager.swr.status                           # trx-monitor : mesure de TOS en cours
        selcall = getattr(pipeline, "selcall", None)
        if manager is not None and selcall is not None and cfg.selcall.notify_on_call and manager.alert is not None:
            from ..selcall.receiver import open_alert
            selcall.store.add_listener(open_alert(manager.alert, selcall.store.status.state))   # ntfy, sans le code
        if manager is not None and getattr(manager, "netprobe", None) is not None:
            publisher.net_status = manager.netprobe.summary                     # trx-monitor : qualité des liaisons
            tasks.append(asyncio.create_task(manager.netprobe.run(stop)))
            if manager.netprobe.probes is not None:
                tasks.append(asyncio.create_task(manager.netprobe.probes.run(stop)))
        if manager is not None:
            manager.on_hf_view = bridge.on_hf_view     # vue HF ouverte : spots du cluster rejoués à ce client
            if cfg.presence.enabled and bridge.has_client_commands("presence"):   # présence de groupe (« friends »)
                manager.friends_call = lambda data: bridge.call("presence", data)
                manager.on_operator_activity = bridge.operator_activity
            if cfg.monitor_link.enabled and bridge.has_client_commands("monlink"):   # monitoring (opérateurs)
                manager.monitoring_call = lambda data: bridge.call("monlink", data)
            if cfg.journal.enabled and bridge.has_client_commands("journal"):     # journal de trafic (opérateurs)
                manager.journal_call = lambda data: bridge.call("journal", data)
            if cfg.sdr.enabled and bridge.has_client_commands("sdr"):             # module SDR (opérateurs)
                manager.sdr_call = lambda data: bridge.call("sdr", data)
                manager.on_sdr_view = bridge.on_sdr_view
                manager.sdr_audio = await _start_sdr_audio(cfg, manager, ctrl, bridge, stop, tasks, pipeline)
                if manager.sdr_audio is not None and access is not None:     # son du SDR des visiteurs (S1b-3)
                    from .audio.visitor_sdr import VisitorSdr
                    manager.visitor_sdr = VisitorSdr(manager.sdr_audio, lambda: access.settings, cfg.tx_allowed,
                                                     lambda: bridge.sdr_last, lambda: link.state.dcd)
                tasks += _start_sdr_governor(cfg, manager.sdr_audio, pipeline, bridge, stop)
                from . import sdr_owner, sdr_use         # veille du SDR quand personne ne l'utilise (étape 379)
                # arbitre du SDR (lot AN1) : qui l'utilise, prise exclusive d'une diffusion, suivi du TRX (lu)
                manager.sdr_arbiter = sdr_owner.SdrArbiter(bridge.clients, _pseudo_of(access))
                tasks.append(asyncio.create_task(sdr_use.run(
                    sdr_use.SdrUse(bridge.clients, lambda data: bridge.call("sdr", data),
                                   held=lambda: manager.sdr_arbiter.held), stop)))
                follower = sdr_owner.Follower(manager.sdr_arbiter, lambda: _trx_freq_mode(link),
                                              lambda data: bridge.call("sdr", data))
                tasks.append(asyncio.create_task(sdr_owner.run_follow(follower, stop)))
                # SDR pris par un autre programme ou débranché (vu en veille par le module) : alerte téléphone ORT-6009
                tasks.append(asyncio.create_task(sdr_owner.run_probe_watch(
                    sdr_owner.ProbeWatch(lambda data: bridge.call("sdr", data), getattr(manager, "alert", None)), stop)))
            lag = LagMeter()                           # retard de la boucle : premier signe d'une station qui souffre
            a = cfg.access
            access.guard = OverloadGuard(system_sampler(lag), Limits(a.overload_temp_c, a.overload_cpu_pct,
                                                                      a.overload_lag_ms, a.overload_mem_pct))
            watcher = AccessWatcher(access, registry, manager, config_path, Path(cfg.supervisor.state_dir), live_config=cfg)
            tasks += [asyncio.create_task(watcher.run(stop)), asyncio.create_task(lag.run(stop))]
            if cfg.diffusion.enabled and bridge.has_client_commands("diffusion"):   # diffusion en direct (lot D1b)
                tasks.append(_start_diffusion_out(cfg, ctrl, pipeline, bridge, access, stop, manager, link))
        await bridge.start()                       # [modules] run vide : rien ; toute erreur : la station continue
        log.info("passerelle démarrée (RX), état publié dans %s", cfg.supervisor.status_path)
        await stop.wait()
    finally:
        log.info("arrêt : coupure de l'émission")
        if cfg.diffusion.enabled:                  # diffusion en cours : arrêtée avec sa cause (journal, alerte)
            try:
                await asyncio.wait_for(bridge.call("diffusion", {"action": "stop", "args": {"cause": "station_stop"}}), 2)
            except Exception:
                pass
        await bridge.stop()
        await spectrum.stop()                      # réglages du spectre remis, second port fermé
        if tunnel_site is not None:
            await tunnel_site.close()              # tunnel et site local du tunnel fermés
        if runner is not None:
            await runner.cleanup()                 # plus de nouvelle connexion
        if manager is not None and getattr(manager, "scan", None) is not None:
            await manager.scan.stop("station_stop")  # scan arrêté, coupleur et CAG remis avant de fermer
        if manager is not None:
            await manager.close_all()              # déconnecte les clients : coupe l'émission du propriétaire
        if digital_rx is not None and digital_rx.saved:
            try:                                   # NR, NB, ANF, COMP remis comme avant le mode numérique
                await asyncio.wait_for(digital_rx.close(), 8)
            except Exception:                      # noqa: BLE001 : remis au prochain démarrage (fichier gardé)
                pass
        if rig_settings is not None and rig_settings.pending_restore:
            try:                                   # réglages du poste remis comme avant (arrêt, mise à jour, PC arrêté)
                await asyncio.wait_for(rig_settings.restore("station_stop"), 8)
            except Exception:                      # noqa: BLE001 : remis au prochain démarrage (fichier gardé)
                pass
        await ctrl.close()
        await tx_counter.close()                   # secondes en cours rangées, fichier écrit (après le RX confirmé)
        if pipeline.freedv is not None:
            await pipeline.freedv.close()          # décodeurs FreeDV arrêtés (processus enfants)
        await pipeline.stop()
        publisher.stop()
        link.stop()
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if link.client.tracer is not None:
            remove_sink(link.client.tracer.on_event)
            link.client.tracer.flush()             # trace figée en attente : écrite avant l'arrêt


def _start_cattrace(cfg: Config) -> CatTracer | None:
    """Traceur CAT (docs/trace-cat-cahier-des-charges.md) : réglages [cattrace], nombre de récepteurs lu dans la fiche
    du poste ; abonné aux événements ORT (coupure de sécurité, codes choisis). None : [cattrace] enabled = false."""
    ct = cfg.cattrace
    if ct.enabled is not True:
        return None
    try:
        spec = rigspec.load(cfg.rig.model)
        receivers, overrides = spec.receivers, overrides_of(spec)
        vfo_map = {"VFOA": spec.trace.vfo_a, "VFOB": spec.trace.vfo_b}
    except Exception:                              # noqa: BLE001 : fiche illisible = un récepteur (attribution prudente)
        receivers, overrides, vfo_map = 1, {}, {}
    tracer = CatTracer(receivers=receivers, overrides=overrides, vfo_map=vfo_map,
                       trace_dir=Path(cfg.supervisor.state_dir) / "traces",
                       model=cfg.rig.model, version=__version__, capacity=ct.buffer_entries, slow_ms=ct.slow_ms,
                       pre_s=ct.pre_s, post_s=ct.post_s, cooldown_s=ct.cooldown_s, max_files=ct.max_files,
                       max_file_kb=ct.max_file_kb, triggers=ct.triggers, commands=ct.commands, ort_codes=ct.ort_codes)
    add_sink(tracer.on_event)
    return tracer


def _start_digital_rx(cfg, link, ctrl, pipeline, manager, power, tasks, stop):
    """NR, NB, ANF, compresseur mis à leur valeur numérique quand un opérateur est en FT8 ou en SSTV, remis à la
    sortie (docs/numerique-etalonnage-cahier-des-charges.md § 7, lot N1). Aucune écriture sans profil dans la fiche du
    poste ni avec `[digital] rx_settings = "never"` (sauf une remise en attente d'un démarrage précédent) ; le filtre
    et l'AGC sont relevés à chaque entrée dans tous les cas (lecture seule)."""
    from .digital_rx import DigitalRxSettings

    def active() -> bool:
        ft8, sstv = getattr(pipeline, "ft8", None), getattr(manager, "sstv", None)
        return bool((ft8 is not None and ft8.on) or (sstv is not None and sstv.active()))

    rx = DigitalRxSettings(cfg.rig.model, cfg.digital.rx_settings, cfg.digital.keep_nb, link, ctrl,
                           cfg.supervisor.state_dir, active=active, data_mode=cfgmod.digital_mode(cfg),
                           operators=lambda: sum(1 for p in manager.peers.values()
                                                 if getattr(p, "role", "") != "listener"))
    previous = getattr(power, "before_off", None)

    async def before_off(_previous=previous):
        await rx.restore("power_off")
        if _previous is not None:
            return await _previous()
        return True
    power.before_off = before_off
    tasks.append(asyncio.create_task(rx.run(stop)))
    return rx


def voice_block(ft8, sstv):
    """Refus du PTT de PHONIE pendant un mode numérique de la station (décision 14 du FT8 ; Q11, décision de
    l'utilisateur du 2026-12-28 : la phonie seulement en mode phonie, jamais en mode numérique) : `ft8_on` en mode
    FT8, `sstv_on` quand un opérateur est en mode SSTV (la veille seule, sans opérateur, ne bloque rien)."""
    def why() -> str | None:
        if ft8 is not None and ft8.on:
            return "ft8_on"
        if sstv is not None and sstv.active():
            return "sstv_on"
        return None
    return why


def _start_sstv(cfg, channels, stop, tasks):
    """Réception SSTV (docs/sstv-cahier-des-charges.md, lot SS1a) : usage du bus de canaux ; n'ouvre un canal qu'en
    veille (`[sstv] rx_watch`) ou quand un opérateur est en mode SSTV (lot SS1b). Réception seule."""
    from ..sstv.gallery import Gallery
    from ..sstv.service import SstvReceiver
    gallery = Gallery(Path(cfg.supervisor.state_dir) / "sstv" / "galerie", cfg.sstv.gallery_max)
    from ..sstv.clients import SstvClients
    receiver = SstvReceiver(channels, cfg.sstv, gallery)
    tasks.append(asyncio.create_task(receiver.run(stop)))
    from ..sstv.templates import Templates
    templates = Templates(Path(cfg.supervisor.state_dir) / "sstv" / "gabarits", cfg.sstv.templates_max)   # lot SS3
    return SstvClients(receiver, templates)             # lot SS1b : les sessions des opérateurs y passent


def _start_ft8(cfg, channels, link, ctrl):
    """Mode FT8 en réception (docs/ft8-cahier-des-charges.md, lot W1b) : usage du bus de canaux (source `trx` = canal
    `rig`) ; décodage seulement en mode FT8, choisi par un opérateur ; PTT de phonie refusé pendant ce mode (ft8_on).
    Ne fait jamais émettre. Une erreur ici n'empêche jamais la passerelle de démarrer."""
    if cfg.ft8.enabled is not True:
        return None
    try:
        from ..cluster import cty as ctymod
        from ..ft8.messages import Enricher
        from ..ft8.worked import Worked
        from ..ft8.service import Ft8Service
        table, _ = ctymod.load_or_empty(Path(cfg.supervisor.state_dir) / "cluster" / "cty.dat")
        service = Ft8Service(cfg.ft8, cfgmod.digital_mode(cfg), channels, link, ctrl,
                             Path(cfg.supervisor.state_dir) / "ft8",
                             enricher=Enricher(cfg.journal.callsign, cfg.journal.locator, table if len(table) else None,
                                               worked=Worked(Path(cfg.supervisor.state_dir) / "journal",
                                                             table if len(table) else None)))
    except Exception:                                    # noqa: BLE001 : numpy absent, dossier… : station sans FT8
        emit_event(codes.ORT_6501, logger=log, trace=True, module="FT8", detail="mode FT8 indisponible")
        return None
    ctrl.voice_block = voice_block(service, None)   # décision 14 : pas de PTT de phonie en mode FT8
    if not service.available():
        emit_event(codes.ORT_6501, logger=log, module="FT8",
                   detail=f"décodeur {cfg.ft8.ft8lib_path} introuvable : le mode FT8 sera refusé (compiler-ft8lib.sh)")
    else:
        log.info("FT8 disponible (réception, mode choisi par l'opérateur ; poste en %s)", cfgmod.digital_mode(cfg))
    return service


def _start_sstv_tx(cfg, ctrl, clients, digital_cal, tail):
    """Émission SSTV (docs/sstv-cahier-des-charges.md § 6, lot SS2a) : seulement avec la réception SSTV, la tonalité
    de la station et `[sstv] tx_enabled` ; sinon None (aucune commande d'émission SSTV acceptée)."""
    if clients is None or tail is None or not cfg.sstv.tx_enabled:
        return None
    try:
        from .sstv_tx import SstvTransmitter
        tx = SstvTransmitter(ctrl, cfg, clients, digital_cal, tail)
    except Exception:                                    # noqa: BLE001 : numpy ou PIL absents : réception seule
        emit_event(codes.ORT_6501, logger=log, trace=True, module="SSTV", detail="émission SSTV indisponible")
        return None
    log.info("émission SSTV permise (une image = une émission, TOT réservé par image)")
    return tx


def _start_ft8_tx(cfg, service, ctrl, digital_cal, tail):
    """Émission FT8 manuelle (docs/ft8-cahier-des-charges.md § 6, lot W2) : seulement si le mode FT8 existe et que
    `[ft8] tx_enabled` est vrai ; chaque émission est une prise d'émission NORMALE d'un opérateur, jamais d'office."""
    if service is None or cfg.ft8.tx_enabled is not True:
        return None
    from .ft8_tx import Ft8Transmitter
    tx = Ft8Transmitter(ctrl, cfg, service, digital_cal, tail)
    service.tx = tx
    log.info("émission FT8 permise (un appui = une émission, niveau de l'étalonnage numérique)")
    return tx


def _start_channels(pipeline, link, ctrl):
    """Bus de canaux (docs/canaux-cahier-des-charges.md, lot MC1) et sa source `rig` : le son du poste, copié de
    RxHub, horodaté ; drapeau `tx` LU dans l'état du PTT (émission de la station ou locale). Réception seule."""
    from ..channels import ChannelBus
    from ..channels.rig import RigSource

    def tx_active() -> bool:
        snap = ctrl.snapshot()
        return snap.state != "RX" or bool(snap.local_tx)

    source = pipeline.source
    bus = ChannelBus(tx_active=tx_active)
    rig = RigSource(lambda: link.state, available=lambda: bool(getattr(source, "card", None) is None
                                                               or source.card.available),
                    latency_s=lambda: float(getattr(source, "latency", 0.0) or 0.0),
                    overruns=lambda: int(getattr(source, "overruns", 0) or 0),
                    xruns=lambda: int(getattr(source, "xruns", 0) or 0))
    bus.add_source(rig)
    pipeline.hub.taps.append(rig.feed)
    return bus


def _rig_card(cfg: Config):
    """Carte son du poste quand les DEUX sens sont de vrais périphériques ; sinon None (essais : tone:, file:…)."""
    capture, playback = (cfg.audio.capture_device or "").strip(), (cfg.audio.playback_device or "").strip()
    if len(real_device_names(capture, playback)) != 2:
        return None
    from .audio.rigcard import RigCard
    notifier = Notifier(cfg.supervisor.notify_url, lang=cfg.supervisor.notify_lang, record=ntfy_record(cfg, "passerelle"))
    return RigCard(capture, playback, alert=notifier.alert)


def _start_selcall(cfg: Config, pipeline: AudioPipeline, ctrl, link):
    """SELCALL (docs/selcall-cahier-des-charges.md) : squelch numérique sur le son reçu, état dans state_dir/selcall.json.
    Décodeur suspendu pendant toute émission (de la station ou au micro du poste). N'émet jamais rien."""
    sc = cfg.selcall
    if not sc.enabled:
        return None
    from ..selcall.receiver import SelcallReceiver, SelcallStore      # numpy : seulement si la fonction est en service

    store = SelcallStore(Path(cfg.supervisor.state_dir) / "selcall.json", history_size=sc.history_size,
                         filter_mode=sc.filter_mode, attenuation_db=sc.attenuation_db, send_on_tx_end=sc.send_on_tx_end,
                         tx_level_dbfs=sc.tx_level_dbfs)
    tail = getattr(ctrl, "tail", None)
    if tail is not None:                                    # trame de fin d'émission à la place du roger bip (option)
        tail.selcall_code = store.tail_code
        tail.selcall_level = lambda: store.status.tx_level_dbfs     # curseur et réglage automatique (clients)

    def transmitting() -> bool:
        return ctrl.snapshot().state != "RX" or bool(getattr(link.state, "ptt", False))

    receiver = SelcallReceiver(store, delay_ms=sc.audio_delay_ms, transmitting=transmitting)
    pipeline.hub.processor = receiver.process
    log.info("SELCALL en service : état %s%s", store.status.state, f" (code {store.status.code})" if store.status.code else "")
    return receiver


def _start_freedv(cfg: Config, pipeline: AudioPipeline):
    """FreeDV RADE V1 en réception (lot F1) : service prêt, décodeurs lancés SEULEMENT quand l'opérateur choisit le
    mode FreeDV (commande freedv_set). Une erreur du moteur n'arrête jamais la passerelle."""
    fd = cfg.freedv
    if fd.enabled is not True:
        return None
    from ..freedv.service import FreedvService, resolve_program   # numpy : seulement si la fonction est en service

    service = FreedvService(fd.ka9q_path, fd.radae_rx_path, Path(cfg.supervisor.state_dir) / "freedv")
    pipeline.hub.freedv = service
    missing = [p for p in (fd.ka9q_path, fd.radae_rx_path) if resolve_program(p) is None]
    if missing:
        emit_event(codes.ORT_6501, logger=log, module="FreeDV",
                   detail=f"décodeur introuvable ({', '.join(missing)}) : le mode FreeDV sera refusé")
    else:
        log.info("FreeDV disponible (réception, mode choisi par l'opérateur)")
    return service


def _start_breizh(cfg: Config, pipeline: AudioPipeline, config_path: Path | None):
    """Breizh Audio Box dans la chaîne d'émission (docs/breizh-cahier-des-charges.md). Clé illisible : la station
    continue SANS Breizh (jamais de sortie : le superviseur relancerait la passerelle en boucle). Retourne la liaison."""
    b = cfg.breizh
    if b.enabled is not True:
        return None
    from ..breizh.keyfile import KeyFileError, read_key
    from ..breizh.link import BreizhLink
    from ..breizh.store import BreizhStore
    from .audio.route import TxRoute

    try:
        key = read_key(cfgmod.breizh_key_path(cfg, config_path or default_config_path()))
    except KeyFileError as exc:
        emit_event(codes.ORT_6531, logger=log, probleme=str(exc))
        return None
    store = BreizhStore(cfg.supervisor.state_dir)
    link = BreizhLink(b.host, b.port, key, reactivate_after_s=b.reactivate_after_s, station_version=__version__,
                      notify=store.event)
    pipeline.route = TxRoute(pipeline.gate, link, b, store)
    log.info("Breizh Audio Box : liaison avec %s:%s (le micro circule en clair sur le réseau local)", b.host, b.port)
    return link


def bind_hint(host: str) -> str:
    """Conseil lisible quand l'adresse d'écoute ne peut pas être ouverte."""
    if host in ("0.0.0.0", "::") or cfgmod.is_loopback(host):
        return "Le port est sans doute déjà pris (autre passerelle encore active ?) : change [network] gateway_port ou arrête l'autre programme."
    return (f"Cette machine n'a peut-être plus l'adresse {host} (réseau ou box changés) : relance l'assistant, "
            "étape Accès (écoute sur toutes les adresses), ou corrige [network] gateway_bind.")


def _client_sessions(manager) -> list:
    """Sessions client ouvertes (relais des messages des modules)."""
    if manager is None:
        return []
    return [peer.session for peer in list(manager.peers.values()) if peer.session is not None]


def _start_sdr_governor(cfg, audio, pipeline, bridge, stop) -> list:
    """La passerelle bride le module SDR quand elle souffre (sdr_load.py) ; seuils sous ceux des visiteurs."""
    from .sdr_load import SdrGovernor, limits_from_access
    lag = LagMeter()
    governor = SdrGovernor(system_sampler(lag), limits_from_access(cfg.access),
                           lambda level, why: bridge.call("sdr", {"action": "load", "args": {"level": level, "reason": why}}),
                           audio=audio, xrun_source=pipeline.source)
    return [asyncio.create_task(governor.run(stop)), asyncio.create_task(lag.run(stop))]


def _pseudo_of(access):
    """client_id -> pseudo affichable (accès), pour dire qui utilise le SDR."""
    def pseudo(client_id: str) -> str:
        try:
            return access.pseudo(client_id) or client_id
        except Exception:
            return client_id
    return pseudo


def _trx_freq_mode(link) -> tuple:
    st = getattr(link, "state", None)
    return getattr(st, "frequency_hz", None), getattr(st, "mode", None)


def _start_diffusion_out(cfg, ctrl, pipeline, bridge, access, stop, manager=None, link=None):
    """Son du TRX vers le module « diffusion » (même son que les visiteurs ; hors bandes : silence sauf
    [diffusion] outside_bands) ; voix émise seulement si l'opérateur l'a demandé ; arrêt si la station est surchargée."""
    from ..diffusion.audio import audio_token
    from ..modules.keys import key_path, load_or_create_key, module_secret
    from .audio.diffusion_out import DiffusionOut

    def transmitting() -> bool:
        snap = ctrl.snapshot()
        return snap.state != "RX" or bool(getattr(snap, "local_tx", False))

    def overloaded() -> bool:
        guard = getattr(access, "guard", None)
        return bool(guard is not None and guard.suspended)

    key = load_or_create_key(key_path(cfg.supervisor.state_dir))
    def muted() -> bool:                           # même règle que les visiteurs, réglage de la diffusion
        if cfg.diffusion.outside_bands:
            return False
        freq = getattr(getattr(link, "state", None), "frequency_hz", None)
        if not isinstance(freq, (int, float)) or isinstance(freq, bool) or freq <= 0:
            return True                            # fréquence inconnue : silence, par prudence
        return not cfg.tx_allowed(freq)

    def info(rms_db: float) -> dict:              # S-mètre, squelch, filtre, voyants (comme la page de la station)
        from ..diffusion.rigview import snapshot
        caps = getattr(link, "capabilities", None)
        return snapshot(getattr(link, "state", None), getattr(caps, "preamps", ()) or (), rms_db)

    arbiter = getattr(manager, "sdr_arbiter", None)
    sdr_state = {"f": None, "m": None, "ref_port": None}   # dernier réglage du SDR connu (état publié par le module)

    def sdr_info() -> dict:                        # fréquence et mode du SDR écouté (source « sdr », lot AN1)
        out_ = {}
        if isinstance(sdr_state["f"], int):
            out_["f"] = sdr_state["f"]
        if isinstance(sdr_state["m"], str):
            out_["m"] = sdr_state["m"]
        return out_

    def on_end() -> None:                          # plus de diffusion : prise du SDR rendue (après le délai de grâce)
        if arbiter is not None:
            arbiter.release_if_idle()

    ref_sender = None                              # référence du mode A (lot AN5b) : port publié par le module SDR
    if cfg.diffusion.analysis:
        from ..sdr.reference import RefSender
        from ..sdr.service import audio_token as sdr_token
        ref_sender = RefSender(sdr_token(module_secret(key, "sdr")), lambda: sdr_state["ref_port"])
    out = DiffusionOut(cfg.diffusion.audio_port, audio_token(module_secret(key, "diffusion")), pipeline.hub,
                       pipeline.tx_tap, transmitting, lambda data: bridge.call("diffusion", data), overloaded, muted,
                       alert=getattr(manager, "alert", None), info=info, sdr_audio=getattr(manager, "sdr_audio", None),
                       sdr_info=sdr_info, on_end=on_end,
                       sdr_call=(lambda data: bridge.call("sdr", data)) if cfg.diffusion.analysis else None,
                       send_ref=ref_sender)
    if manager is not None:                        # commande des opérateurs et état publié (lot D2)
        manager.diffusion_call = lambda data: bridge.call("diffusion", data)

        def status() -> dict | None:
            s = out.summary()
            if s is not None and arbiter is not None:
                s["sdr_use"] = arbiter.snapshot()  # qui utilise le SDR (lot AN1)
            return s
        manager.diffusion_status = status

    async def track_sdr() -> None:                 # réglage du SDR pour les métadonnées (fréquence, mode écoutés)
        while not stop.is_set():
            if arbiter is not None and arbiter.held:
                try:
                    st = await bridge.call("sdr", {"action": "state"})
                    s = st if isinstance(st, dict) else {}
                    f = s.get("dfreq")                # fréquence écoutée (sdr/service.py snapshot)
                    sdr_state["f"] = f if isinstance(f, int) and not isinstance(f, bool) else None
                    sdr_state["m"] = s.get("mode") if isinstance(s.get("mode"), str) else None
                    a = s.get("analysis") if isinstance(s.get("analysis"), dict) else {}
                    rp = a.get("ref_port")
                    sdr_state["ref_port"] = rp if isinstance(rp, int) and not isinstance(rp, bool) else None
                except Exception:
                    pass
            try:
                await asyncio.wait_for(stop.wait(), 2.0)
            except asyncio.TimeoutError:
                pass
    if arbiter is not None:
        asyncio.ensure_future(track_sdr())
    return asyncio.create_task(out.run(stop))


def _station_ca(cfg) -> bytes | None:
    """Certificat de l'autorité de la station (DER), proposé en téléchargement par la page ; None sans autorité."""
    try:
        from .api.tls import station_ca_der
        return station_ca_der(cfg.network.tls_cert)
    except Exception:                              # module cryptography absent : pas de téléchargement, rien d'autre
        return None


async def _start_sdr_audio(cfg, manager, ctrl, bridge, stop, tasks, pipeline=None):
    """Son du module SDR (seconde piste des opérateurs) ; coupé pendant TOUTE émission. None si le port est pris."""
    from ..modules.keys import key_path, load_or_create_key, module_secret
    from ..sdr.service import audio_token
    from .audio.sdr_audio import SdrAudio, run_ticks

    def transmitting() -> bool:
        snap = ctrl.snapshot()
        return snap.state != "RX" or bool(getattr(snap, "local_tx", False))

    try:
        key = load_or_create_key(key_path(cfg.supervisor.state_dir))
        audio = SdrAudio(cfg.sdr.audio_port, audio_token(module_secret(key, "sdr")), transmitting,
                         request_audio=lambda on: bridge.call("sdr", {"action": "audio", "args": {"on": on}}))
        await audio.start()
    except OSError as exc:
        emit_event(codes.ORT_6003, logger=log, chemin=f"127.0.0.1:{cfg.sdr.audio_port}",
                   detail=f"port du son du SDR indisponible ({exc}) : waterfall seul")
        return None
    tasks.append(asyncio.create_task(run_ticks(audio, stop)))
    _start_sdr_channels(getattr(pipeline, "channels", None), audio, bridge, stop, tasks)
    return audio


def _start_sdr_channels(channels, audio, bridge, stop, tasks) -> None:
    """Source `sdr` du bus de canaux (lot MC2a) : canaux de fond du SDR, trames ORS2 reçues avec son son. Réception
    seule ; aucun usage ne la choisit encore d'office (`source="rig"` par défaut)."""
    if channels is None:
        return
    from ..channels.frames import FrameError, decode
    from ..channels.sdr import SdrSource

    source = SdrSource(lambda data: bridge.call("sdr", data))
    channels.add_source(source)

    def on_channel(raw: bytes) -> None:
        try:
            frame = decode(raw)
        except FrameError:
            source.refused += 1
            return
        if frame is not None:
            source.on_frame(frame)
    audio.on_channel = on_channel
    tasks.append(asyncio.create_task(source.run(stop)))


_FALLBACK: list = []                        # page de secours gardée en vie tant que la passerelle tourne


def _no_account_page(cfg: Config) -> None:
    """Sans aucun compte, l'API ne démarre pas : une page explique pourquoi (menu 4.3 puis redémarrage). Port pris
    ou certificat illisible : rien, comme avant."""
    from ..fallback_page import FallbackServer
    n = cfg.network
    tls = bool(n.tls_cert and n.tls_key)
    server = FallbackServer("no_account", n.gateway_bind, n.gateway_port, n.tls_cert if tls else "",
                            n.tls_key if tls else "")
    if server.start():
        _FALLBACK.append(server)


async def _start_api(cfg: Config, ctrl, link, pipeline, capabilities, spectrum=None, access=None, tx_counter=None):
    """Démarre l'API WebRTC si des clients sont autorisés, si aiortc/aiohttp sont installés et si l'exposition est sûre.
    Retourne (manager, runner, registry), ou trois None."""
    problem = exposure_problem(cfg)
    if not cfg.clients:
        emit_event(codes.ORT_9710, logger=log)
        if not problem:                     # page « Aucun compte » à la place du silence (étape 405)
            _no_account_page(cfg)
        return None, None, None
    if problem:
        emit_event(codes.ORT_9711, logger=log, probleme=problem)   # on ne quitte pas : le superviseur redémarrerait la station
        return None, None, None
    try:
        from .api.auth import ClientRegistry
        from .api.server import make_app, start_server
        from .api.tls import make_ssl_context
        from .api.webrtc import PeerManager
    except ImportError as exc:
        emit_event(codes.ORT_9709, logger=log, erreur=str(exc))
        return None, None, None
    ssl_context = None
    if cfg.network.tls_cert and cfg.network.tls_key:
        try:
            ssl_context = make_ssl_context(cfg.network.tls_cert, cfg.network.tls_key)
        except (OSError, ssl.SSLError) as exc:
            emit_event(codes.ORT_4101, logger=log, erreur=str(exc))
            return None, None, None
    memories = MemoryStore(Path(cfg.supervisor.state_dir) / "memories.json")
    layouts = LayoutStore(Path(cfg.supervisor.state_dir) / "layouts")     # profils de mise en page (designer)
    voices = VoiceProfileStore(Path(cfg.supervisor.state_dir) / "voice_profiles.json")   # profils d'égaliseur des opérateurs
    swr = SwrRunner(ctrl, cfg, SwrStore(Path(cfg.supervisor.state_dir) / "swr.json")) if cfg.swr.enabled else None
    cw = CwKeyer(ctrl, pipeline.tx_sink, cfg, state_dir=cfg.supervisor.state_dir) if cfg.cw.enabled else None   # étape 413
    try:
        station_id = ensure_station_id(cfg.supervisor.state_dir)    # GUID de la station (créé une seule fois)
    except OSError as exc:                                           # jamais bloquant : la station marche sans
        emit_event(codes.ORT_1004, logger=log, detail=str(exc))
        station_id = ""
    reports = ReportStore(Path(cfg.supervisor.state_dir) / "reports", version=__version__,   # « Signaler un problème »
                          station_id=station_id)
    notifier = Notifier(cfg.supervisor.notify_url, lang=cfg.supervisor.notify_lang, record=ntfy_record(cfg, "passerelle"))
    netprobe = None
    if cfg.netprobe.enabled:                       # sonde de qualité réseau : mesure et affiche, n'agit jamais sur l'émission
        from ..netprobe.probe import NetProbeHub

        def tx_glitches():                         # (propriétaire du PTT, trous de l'audio émis) ; nom distinct du
            stats = pipeline.stats()               # compteur des statistiques (étape 552 : il l'écrasait)
            return ctrl.snapshot().owner, stats.get("tx_underruns", 0) + stats.get("tx_overruns", 0)
        from ..netprobe.station_probes import StationProbes
        probes = StationProbes(cfg.netprobe.lan_target, cfg.netprobe.internet_target)   # box et Internet (diagnostic)
        netprobe = NetProbeHub(cfg.netprobe, cfg.supervisor.state_dir, alert=notifier.alert, tx_counter=tx_glitches,
                               probes=probes)
    manager = PeerManager(ctrl, link, pipeline, capabilities, ice_servers=cfg.network.ice_servers, memories=memories,
                          layouts=layouts, spectrum=spectrum, reports=reports, access=access,
                          muted=None if access is None else
                          lambda: listener_muted(access.settings, cfg, link.state.frequency_hz),
                          alert=notifier.alert, voices=voices, swr=swr, netprobe=netprobe, cw=cw)
    manager.cattrace = getattr(getattr(link, "client", None), "tracer", None)   # traceur CAT (lot T2), lecture seule
    manager.tx_counter = tx_counter                # statistiques : origin des commandes d'émission (ST1)
    registry = ClientRegistry(cfg.clients)
    app = make_app(registry, manager, web_client=cfg.network.web_client,
                   trusted_proxies=cfg.network.trusted_proxies, ice_servers=cfg.network.ice_servers,
                   rig_audio=real_device_names(cfg.audio.capture_device, cfg.audio.playback_device),
                   station_ca=_station_ca(cfg),
                   public_status=(lambda: {"version": __version__, "rig": link.state}) if cfg.network.public_status else None)
    if cfg.remote_access.enabled:                  # accès par Internet (lot R1b) : même application, origine réelle
        from ..remoteaccess.gateway import TunnelSite
        manager.tunnel_site = TunnelSite(cfg, lambda hooks: make_app(
            registry, manager, web_client=cfg.network.web_client, trusted_proxies=(),
            ice_servers=cfg.network.ice_servers,
            rig_audio=real_device_names(cfg.audio.capture_device, cfg.audio.playback_device), tunnel=hooks),
            __version__)
    try:
        runner = await start_server(app, cfg.network.gateway_bind, cfg.network.gateway_port, ssl_context)
    except OSError as exc:                         # on ne quitte pas : le superviseur relancerait la passerelle en boucle
        emit_event(codes.ORT_4102, logger=log, adresse=cfg.network.gateway_bind, port=cfg.network.gateway_port,
                   erreur=str(exc), conseil=bind_hint(cfg.network.gateway_bind))
        return None, None, None
    log.info("API WebRTC%s en écoute en %s sur %s:%s", " et page web" if cfg.network.web_client else "",
             "HTTPS" if ssl_context else "HTTP", cfg.network.gateway_bind, cfg.network.gateway_port)
    return manager, runner, registry


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="trx-gateway", description="Passerelle de la station TRX")
    ap.add_argument("--config", type=Path, default=default_config_path())
    ap.add_argument("--parent-pid", type=int, default=None, help="mode géré : quitter si ce processus disparaît")
    args = ap.parse_args(argv)
    setup_logging("passerelle")
    try:
        cfg = cfgmod.load(args.config)
    except cfgmod.ConfigError as exc:
        print("Configuration invalide :\n  - " + "\n  - ".join(exc.problems), file=sys.stderr)
        return 2
    add_json_journal("passerelle", cfg.supervisor.state_dir)

    async def _main() -> None:
        loop = asyncio.get_running_loop()
        install_quiet_handler(loop)
        stop = asyncio.Event()
        for name in ("SIGTERM", "SIGINT", "SIGBREAK"):     # SIGBREAK : CTRL_BREAK_EVENT sous Windows
            if hasattr(signal, name):
                signal.signal(getattr(signal, name), lambda *_: loop.call_soon_threadsafe(stop.set))
        await run(cfg, stop=stop, parent_pid=args.parent_pid, config_path=args.config)

    try:
        asyncio.run(_main())
    except AudioConfigError as exc:
        print(f"Audio : {exc}", file=sys.stderr)
        return 5
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
