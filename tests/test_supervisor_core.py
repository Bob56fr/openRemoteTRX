# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Logique du superviseur, testée dans un monde simulé : aucune attente réelle, aucun système."""
import pytest

from trxstation import config as cfgmod
from trxstation.setup_wizard import dummy_config
from trxstation.status import GatewayStatus
from trxstation.errors import codes
from trxstation.supervisor import core
from trxstation.supervisor.core import Supervisor
from trxstation.supervisor.rigctl import RigProbe
from trxstation.supervisor.state import StateStore

FREQ = 14_200_000
ACTION_NAMES = {"force_rx", "kill_gateway", "restart_gateway", "stop_gateway",
                "restart_rigctld", "reset_usb", "reboot"}


class World:
    """Poste, passerelle et horloge simulés. Le World joue aussi le rôle des `actions`."""

    def __init__(self, tmp_path, *, real_rig=False, **supervisor_settings):
        self.cfg = dummy_config()
        self.cfg.supervisor.startup_grace_s = 0.0
        supervisor_settings.setdefault("allow_local_tx", False)   # mode A (« station distante seule ») sauf mention contraire
        for key, value in supervisor_settings.items():
            setattr(self.cfg.supervisor, key, value)
        if real_rig:
            self.cfg.rig.model, self.cfg.rig.port = 3073, "/dev/ttyUSB0"
        self.now, self.wall = 1000.0, 1_800_000_000.0
        self.rig = RigProbe(True, False, FREQ)
        self.gateway_up, self.frozen, self.heals = True, False, True
        self.pid, self.seq, self.status = 100, 0, None
        self.gw_state, self.gw_owner, self.gw_fault, self.gw_clients = "RX", None, "", []
        self.cut_works, self.port_present, self.temp = True, True, None
        self.gw_temp = ""
        self.gw_present = False                   # émission locale avec un opérateur présent (gateway/safety/local.py)
        self.boom: set[str] = set()
        self.calls: list[str] = []
        self.alerts: list[str] = []
        self.codes: list[str] = []
        self.messages: list[str] = []
        self.alive: list[str] = []                # battements « Station en service » (sans sonnerie)
        self.store = StateStore(tmp_path)
        self.sup = self.make_supervisor()

    def make_supervisor(self, store=None):
        return Supervisor(self.cfg, read_status=lambda: self.status, probe_rig=lambda: self.rig,
                          actions=self, store=store or self.store, clock=lambda: self.now,
                          wall=lambda: self.wall, port_exists=lambda p: self.port_present,
                          read_temp=lambda: self.temp)

    def gateway_transmitting(self):
        self.gw_state, self.gw_owner, self.gw_clients = "TX", "phone", ["phone"]
        self.rig = RigProbe(True, True, FREQ)

    def freeze_gateway(self):
        self.frozen = True

    def tick(self, dt=0.25):
        self.now += dt
        self.wall += dt
        if self.gateway_up and not self.frozen:
            self.seq += 1
            self.status = GatewayStatus(
                pid=self.pid, seq=self.seq, written_at=self.wall,
                ptt={"state": self.gw_state, "owner": self.gw_owner, "fault": self.gw_fault,
                     "temp_alert": self.gw_temp, "temp_c": 52.0 if self.gw_temp else None,
                     "local_present": self.gw_present},
                rig={}, clients=list(self.gw_clients))
        return self.sup.step()

    def run(self, seconds, dt=0.25):
        return [self.tick(dt) for _ in range(round(seconds / dt))]

    # ---- actions
    def _record(self, name):
        self.calls.append(name)
        if name in self.boom:
            raise RuntimeError(f"{name} en panne")

    def force_rx(self):
        self._record("force_rx")
        if self.cut_works and self.rig.ok:
            self.rig = RigProbe(True, False, FREQ)
        return self.cut_works

    def kill_gateway(self):
        self._record("kill_gateway")
        self.gateway_up = False

    def restart_gateway(self):
        self._record("restart_gateway")
        self.pid += 1
        self.frozen = False
        self.gw_state, self.gw_owner, self.gw_clients = "RX", None, []
        self.gw_present = False                   # passerelle neuve : aucune action sur le poste vue depuis son départ
        self.gateway_up = self.heals

    def stop_gateway(self):
        self._record("stop_gateway")
        self.gateway_up = False

    def restart_rigctld(self):
        self._record("restart_rigctld")

    def reset_usb(self):
        self._record("reset_usb")

    def reboot(self):
        self._record("reboot")

    def notify(self, code, detail="", key="", **fields):
        # Alerte par code du catalogue : on note le sujet (nom du problème, niveau de reprise) ou le code, et le message
        # TEL QU'IL PART (catalogue rempli par ses variables, étape 419 : `detail` n'est plus envoyé).
        from trxstation.errors import emit
        assert not detail, f"{code} : un détail technique ne part plus vers le téléphone"
        self.codes.append(code)
        self.messages.append(emit.render(code, **fields)[1])
        if code == codes.ORT_8012:
            self.alive.append(self.messages[-1])
        else:
            self.alerts.append(key or code)


def W(tmp_path, **kw):
    return World(tmp_path, **kw)


# --------------------------------------------------------------------------- situation normale

def test_healthy_station_does_nothing(tmp_path):
    w = W(tmp_path)
    reports = w.run(60)
    assert w.calls == [] and all(r.problems == [] for r in reports) and w.alerts == []


def test_explained_transmission_is_left_alone(tmp_path):
    w = W(tmp_path)
    w.gateway_transmitting()
    w.run(100)                                    # < TOT absolu (135 s)
    assert w.calls == []


def test_unknown_ptt_is_ignored(tmp_path):
    w = W(tmp_path)
    w.rig = RigProbe(True, None, FREQ)
    w.run(30)
    assert w.calls == []


def test_gateway_unkeying_is_not_a_mismatch(tmp_path):
    w = W(tmp_path)
    w.gateway_transmitting()
    w.gw_state = "UNKEYING"
    w.run(5)
    assert w.calls == []


# --------------------------------------------------------------------------- garde TX

def test_absolute_tot_cuts_and_restarts_gateway(tmp_path):
    w = W(tmp_path)
    w.gateway_transmitting()
    w.run(134)
    assert w.calls == []
    w.run(4)
    assert "force_rx" in w.calls and "kill_gateway" in w.calls and "restart_gateway" in w.calls
    assert w.rig.ptt is False


def test_tx_timer_restarts_after_a_pause_in_reception(tmp_path):
    w = W(tmp_path)
    w.gateway_transmitting()
    w.run(100)
    w.rig = RigProbe(True, False, FREQ)
    w.run(1)
    w.rig = RigProbe(True, True, FREQ)
    w.run(100)                                    # 100 s + 100 s, mais le chrono est reparti à zéro
    assert w.calls == []


def test_frozen_gateway_during_tx_is_cut(tmp_path):
    w = W(tmp_path)
    w.gateway_transmitting()
    w.run(2)
    w.freeze_gateway()
    w.run(1.5)                                    # encore sous le délai de péremption (2 s)
    assert w.calls == []
    w.run(1.0)
    assert "force_rx" in w.calls and "kill_gateway" in w.calls
    assert w.rig.ptt is False


def test_mismatch_between_rig_and_gateway(tmp_path):
    w = W(tmp_path)
    w.rig = RigProbe(True, True, FREQ)            # le poste émet, la passerelle se croit en RX
    w.run(1.0)                                    # sous la tolérance (1,5 s)
    assert w.calls == []
    w.run(2.0)
    assert "force_rx" in w.calls and w.rig.ptt is False
    assert "restart_gateway" not in w.calls       # la coupure a pris : rien à relancer


def test_mismatch_that_resists_the_cut_escalates(tmp_path):
    w = W(tmp_path)
    w.cut_works = False
    w.rig = RigProbe(True, True, FREQ)
    w.run(6.0)                                    # 1,5 s de tolérance + moins de 5 s de résistance
    assert "force_rx" in w.calls and "restart_gateway" not in w.calls
    w.run(1.5)
    assert "restart_gateway" in w.calls           # « T 0 » sans effet : passerelle relancée


def test_operator_keying_again_after_each_cut_never_leads_to_safe_mode(tmp_path):
    """Incident du 2026-10-27 : micro du poste repris après chaque coupure (station distante seule)."""
    w = W(tmp_path, max_reboots_per_hour=0)
    for _ in range(100):                          # 5 minutes : l'opérateur reprend l'émission toutes les 3 s
        w.rig = RigProbe(True, True, FREQ)
        w.run(3.0)
    assert w.calls.count("force_rx") >= 100       # coupé à chaque fois (mode A)
    assert not set(w.calls) & {"kill_gateway", "restart_gateway", "restart_rigctld", "reset_usb", "reboot", "stop_gateway"}
    assert not w.store.safe_mode()


def test_shared_station_is_the_default(tmp_path):
    assert cfgmod.Supervisor().allow_local_tx is True
    assert dummy_config().supervisor.allow_local_tx is True


def test_shared_station_local_tx_cut_by_absolute_tot_without_escalation(tmp_path):
    w = W(tmp_path, allow_local_tx=True)
    w.rig = RigProbe(True, True, FREQ)            # opérateur local au micro du poste
    w.run(134)
    assert w.calls == []                          # pas coupé avant le TOT absolu
    w.run(2)
    assert "force_rx" in w.calls and w.rig.ptt is False
    assert "restart_gateway" not in w.calls       # la passerelle n'y est pour rien
    w.rig = RigProbe(True, True, FREQ)            # il reprend aussitôt : nouveau chrono
    w.run(30)
    assert w.calls.count("force_rx") == 1


def test_shared_station_still_cuts_a_frozen_gateway_that_was_transmitting(tmp_path):
    w = W(tmp_path, allow_local_tx=True)
    w.gateway_transmitting()
    w.run(2)
    w.freeze_gateway()                            # dernier état publié : émission à distance
    w.run(3)
    assert "force_rx" in w.calls and "kill_gateway" in w.calls


def test_shared_station_with_unknown_gateway_state_cuts(tmp_path):
    w = W(tmp_path, allow_local_tx=True)
    w.gateway_up = False                          # aucune passerelle n'a jamais publié : prudence
    w.rig = RigProbe(True, True, FREQ)
    w.run(1)
    assert "force_rx" in w.calls


def test_gateway_that_cannot_unkey_triggers_immediate_cut(tmp_path):
    w = W(tmp_path)
    w.gateway_transmitting()
    w.gw_fault = "unkey_failed"
    reports = w.run(0.25)
    assert "gateway_cannot_unkey" in reports[0].problems and "force_rx" in w.calls


def test_local_transmission_tolerated_when_allowed_but_absolute_tot_still_applies(tmp_path):
    w = W(tmp_path, allow_local_tx=True)
    w.rig = RigProbe(True, True, FREQ)            # opérateur local au micro du poste
    w.run(30)
    w.freeze_gateway()
    w.run(30)
    assert "force_rx" not in w.calls              # l'opérateur local n'est pas coupé (la passerelle gelée, si)
    w.run(80)                                     # 140 s d'émission au total
    assert "force_rx" in w.calls


# --------------------------------------------------------------------------- opérateur présent (étape 206)

def local_operator(w, present=True):
    w.rig = RigProbe(True, True, FREQ)            # micro du poste, la passerelle en réception
    w.gw_present = present


def test_present_operator_is_tolerated_until_local_tx_max_with_an_alert_only(tmp_path):
    w = W(tmp_path, allow_local_tx=True)
    local_operator(w)
    w.run(140)
    assert w.calls == [] and "local_tx_long" in w.alerts   # passé le TOT absolu : alerte seule, pas de « T 0 »
    assert codes.ORT_5032 in w.codes
    w.run(158)                                    # 298 s
    assert w.calls == []
    w.run(3)
    assert "force_rx" in w.calls and w.rig.ptt is False and "tot_local" in w.alerts
    assert codes.ORT_5033 in w.codes
    assert "restart_gateway" not in w.calls       # la coupure a pris : rien à relancer


def test_present_operator_whose_mic_resists_reaches_the_ladder_then_safe_mode(tmp_path):
    w = W(tmp_path, allow_local_tx=True, max_reboots_per_hour=0)
    w.cut_works = False                           # micro tenu : « T 0 » sans effet
    local_operator(w)
    w.run(304)
    assert "force_rx" in w.calls and "restart_gateway" not in w.calls
    w.run(2)
    assert "restart_gateway" in w.calls
    w.run(120)                                    # passerelle relancée sans preuve : TOT absolu, déjà dépassé
    assert w.store.safe_mode()


def test_no_proof_of_presence_keeps_the_absolute_tot(tmp_path):
    w = W(tmp_path, allow_local_tx=True)
    local_operator(w, present=False)
    w.run(137)
    assert "force_rx" in w.calls and "tot_absolu" in w.alerts and "local_tx_long" not in w.alerts


def test_presence_is_ignored_when_the_gateway_is_silent(tmp_path):
    w = W(tmp_path, allow_local_tx=True)
    local_operator(w)
    w.run(30)
    w.freeze_gateway()                            # présence inconnue : prudence, règle du TOT absolu
    w.run(110)
    assert "force_rx" in w.calls


def test_presence_is_ignored_for_a_gateway_transmission_and_without_shared_station(tmp_path):
    w = W(tmp_path, allow_local_tx=True)
    w.gateway_transmitting()
    w.gw_present = True                           # incohérent : la passerelle émet elle-même
    w.run(138)
    assert "force_rx" in w.calls and "kill_gateway" in w.calls
    w = W(tmp_path / "b", allow_local_tx=False)
    local_operator(w)
    w.run(3)
    assert "force_rx" in w.calls                  # station distante seule : coupée comme avant


def test_local_tx_max_never_below_the_absolute_tot(tmp_path):
    w = W(tmp_path, allow_local_tx=True, tot_abs_s=400, local_tx_max_s=300)
    local_operator(w)
    w.run(398)
    assert w.calls == []
    w.run(3)
    assert "force_rx" in w.calls


def test_local_tx_max_setting_is_validated():
    assert cfgmod.Supervisor().local_tx_max_s == 300
    for bad in (0, 601, True, 2.5):
        cfg = dummy_config()
        cfg.supervisor.local_tx_max_s = bad
        assert any("local_tx_max_s" in p for p in cfgmod.validate(cfg)), bad
    cfg = dummy_config()
    cfg.supervisor.local_tx_max_s = 600
    assert not any("local_tx_max_s" in p for p in cfgmod.validate(cfg))


def test_force_rx_repeated_every_pass_while_rig_keeps_transmitting(tmp_path):
    w = W(tmp_path)
    w.cut_works = False
    w.rig = RigProbe(True, True, FREQ)
    w.run(4)
    assert w.calls.count("force_rx") >= 8


# --------------------------------------------------------------------------- échelle de reprise

def first_times(w, names):
    return [w.calls.index(n) for n in names]


def test_ineffective_cut_escalates_in_order_with_pauses_then_safe_mode(tmp_path):
    w = W(tmp_path)
    w.cut_works = False
    w.heals = False                               # la passerelle ne revient pas
    w.rig = RigProbe(True, True, FREQ)
    w.freeze_gateway()
    stamps = []
    for _ in range(round(200 / 0.25)):
        before = len(w.calls)
        w.tick()
        for name in w.calls[before:]:
            if name in {"restart_gateway", "restart_rigctld", "reset_usb", "reboot"}:
                stamps.append((name, w.now))
    names = [n for n, _ in stamps]
    assert names[:4] == ["restart_gateway", "restart_rigctld", "reset_usb", "reboot"]
    assert all(b - a >= 19.5 for (_, a), (_, b) in zip(stamps, stamps[1:]))   # recovery_wait_s = 20
    assert names.count("reboot") == 3                                          # 3 par heure maximum
    assert w.store.safe_mode() is not None and "stop_gateway" in w.calls


def test_zero_reboot_budget_goes_straight_to_safe_mode(tmp_path):
    w = W(tmp_path, max_reboots_per_hour=0)
    w.cut_works = False
    w.heals = False
    w.rig = RigProbe(True, True, FREQ)
    w.freeze_gateway()
    w.run(120)
    assert "reboot" not in w.calls and w.store.safe_mode() is not None


def test_reboot_history_survives_supervisor_restart(tmp_path):
    w = W(tmp_path, max_reboots_per_hour=1)
    w.store.add_reboot(w.wall - 600)              # un reboot il y a 10 minutes
    w.cut_works = False
    w.heals = False
    w.rig = RigProbe(True, True, FREQ)
    w.freeze_gateway()
    w.run(120)
    assert "reboot" not in w.calls and w.store.safe_mode() is not None


def test_old_reboots_do_not_count(tmp_path):
    w = W(tmp_path, max_reboots_per_hour=1)
    w.store.add_reboot(w.wall - 7200)
    w.cut_works = False
    w.heals = False
    w.rig = RigProbe(True, True, FREQ)
    w.freeze_gateway()
    w.run(75)
    assert "reboot" in w.calls and w.store.safe_mode() is None


def test_unwritable_reboot_history_forbids_reboot(tmp_path):
    w = W(tmp_path, max_reboots_per_hour=3)
    w.cut_works = False
    w.heals = False
    w.rig = RigProbe(True, True, FREQ)
    w.freeze_gateway()

    def broken(_):
        raise OSError("disque en lecture seule")
    w.store.add_reboot = broken
    w.run(100)
    assert "reboot" not in w.calls and "stop_gateway" in w.calls


def test_safe_mode_persists_and_keeps_gateway_stopped(tmp_path):
    w = W(tmp_path)
    w.store.set_safe_mode("test")
    report = w.run(0.25)[0]
    assert report.safe_mode and "stop_gateway" in w.calls
    w.gateway_up = True                           # systemd l'a relancée malgré tout
    w.calls.clear()
    w.run(20)
    assert "stop_gateway" not in w.calls          # au plus une fois toutes les 30 s
    w.run(15)
    assert w.calls.count("stop_gateway") == 1
    assert not {"restart_gateway", "restart_rigctld", "reboot"} & set(w.calls)
    w.rig = RigProbe(True, True, FREQ)            # le poste émet : coupé à chaque passage
    w.calls.clear()
    w.run(1)
    assert "force_rx" in w.calls
    # un nouveau superviseur (redémarré) reste en mode sûr
    again = w.make_supervisor(StateStore(tmp_path))
    assert again.step().safe_mode
    w.store.clear_safe_mode()
    w.gateway_up = True
    w.calls.clear()
    w.run(10)
    assert w.calls == []


def test_a_forced_safety_lockout_is_applied_and_alerted_once(tmp_path):
    """Menu 8.7 (essai volontaire, 2026-12-02) : fichier posé par `trx-supervisor --force-safe-mode` pendant que le
    superviseur tourne : poste en réception, passerelle arrêtée et UNE alerte ORT-8008."""
    w = W(tmp_path)
    w.run(1)
    assert w.alerts == []
    w.store.set_safe_mode("essai volontaire de l'opérateur (menu 8.7 de la console)")
    w.rig = RigProbe(True, True, FREQ)
    report = w.run(0.5)[0]
    assert report.safe_mode and "stop_gateway" in w.calls and "force_rx" in w.calls
    w.run(60)
    assert w.alerts.count("safe_mode") == 1


def test_ladder_level_resets_after_healthy_period(tmp_path):
    w = W(tmp_path)
    w.run(2)
    w.freeze_gateway()
    w.run(3)
    assert "restart_gateway" in w.calls
    w.calls.clear()
    w.run(130)                                    # sain plus de healthy_reset_s (120 s)
    w.freeze_gateway()
    w.run(4)
    assert "restart_gateway" in w.calls and "restart_rigctld" not in w.calls


# --------------------------------------------------------------------------- santé du système

def test_rigctld_down_restarts_rigctld_not_the_gateway(tmp_path):
    w = W(tmp_path)
    w.rig = RigProbe(False, error="connexion refusée")
    w.run(4)
    assert w.calls == []
    w.run(2.5)
    assert w.calls == ["restart_rigctld"]
    w.rig = RigProbe(True, False, FREQ)
    w.calls.clear()
    w.run(10)
    assert w.calls == []


def test_rigctld_lost_during_tx_is_cut_then_restarted_after_one_second(tmp_path):
    w = W(tmp_path)
    w.gateway_transmitting()
    w.run(1)
    w.rig = RigProbe(False, error="connexion refusée")
    reports = w.run(1.0)                          # 4 lectures ratées (0,75 s depuis la première) : pas encore une panne
    assert w.calls == [] and w.alerts == [] and not any(r.problems for r in reports)
    reports = w.run(0.25)                         # 1 s depuis la première lecture ratée
    assert "rigctld_down_during_tx" in reports[0].problems
    assert w.calls == ["force_rx", "restart_rigctld"]   # « T 0 » tenté d'abord, puis l'échelle
    assert "rigctld_down_during_tx" in w.alerts
    w.run(1)
    assert w.calls.count("force_rx") == 5 and w.calls.count("restart_rigctld") == 1   # « T 0 » à chaque passage


def test_one_failed_read_during_tx_is_not_a_fault(tmp_path):
    """Étape 104 : rigctld referme parfois une connexion ; une lecture ratée ne relance plus rien."""
    w = W(tmp_path)
    w.gateway_transmitting()
    w.run(1)
    w.rig = RigProbe(False, error="ConnectionResetError(104, 'Connection reset by peer')")
    w.run(0.5)
    w.gateway_transmitting()                      # lecture suivante : le poste émet toujours
    w.run(5)
    assert w.calls == [] and w.alerts == []


def test_repeated_short_failures_during_tx_never_lead_to_safe_mode(tmp_path):
    """Le cas du 2026-11-02 : trois connexions ratées en deux minutes d'émissions menaient au mode sûr."""
    w = W(tmp_path, max_reboots_per_hour=0)
    for _ in range(6):                            # émissions de 40 s, une connexion ratée dans chacune
        w.gateway_transmitting()
        w.run(20)
        w.rig = RigProbe(False, error="ConnectionResetError(104, 'Connection reset by peer')")
        w.run(0.5)
        w.gateway_transmitting()
        w.run(20)
        w.gw_state, w.gw_owner = "RX", None       # fin d'émission (toggle)
        w.rig = RigProbe(True, False, FREQ)
        w.run(5)
    assert w.calls == [] and w.alerts == [] and not w.store.safe_mode()


def test_rigctld_really_lost_during_tx_still_climbs_to_safe_mode(tmp_path):
    w = W(tmp_path, max_reboots_per_hour=0)
    w.gateway_transmitting()
    w.run(1)
    w.rig = RigProbe(False, error="connexion refusée")
    reports = w.run(60)
    assert w.calls[0] == "force_rx"
    assert [c for c in w.calls if c != "force_rx"][:3] == ["restart_rigctld", "reset_usb", "stop_gateway"]
    assert any(r.safe_mode for r in reports) and w.store.safe_mode()


def test_startup_grace_period(tmp_path):
    w = W(tmp_path, startup_grace_s=30.0)
    w.gateway_up = False                          # passerelle pas encore démarrée
    w.rig = RigProbe(False, error="pas encore prêt")
    w.run(29)
    assert w.calls == []
    w.run(8)
    assert w.calls                                # le délai de grâce est écoulé


def test_unexplained_tx_is_cut_even_during_startup_grace(tmp_path):
    w = W(tmp_path, startup_grace_s=300.0)
    w.gateway_up = False
    w.rig = RigProbe(True, True, FREQ)
    w.run(1)
    assert "force_rx" in w.calls


def test_rig_switched_off_is_awaited_never_escalated_to_safe_mode(tmp_path):
    """Poste éteint au démarrage du PC (cas réel, Debian 13) : avant, l'échelle menait au mode sûr en une minute."""
    w = W(tmp_path, real_rig=True, max_reboots_per_hour=0)
    w.port_present, w.gateway_up = False, False
    w.rig = RigProbe(False, error="TimeoutError('timed out')")
    w.run(600)                                                       # dix minutes poste éteint
    # passerelle muette : relancée seule (étape 304), jamais rigctld, l'USB, le redémarrage ni le mode sûr
    assert set(w.calls) <= {"kill_gateway", "restart_gateway"} and w.store.safe_mode() is None
    assert "rig_absent" in w.alerts and codes.ORT_8008 not in w.alerts and codes.ORT_2015 in w.codes
    assert codes.ORT_2005 not in w.codes          # rigctld forcément muet sans le port : pas d'alerte en double (étape 418)
    w.port_present, w.gateway_up = True, True                       # poste rallumé : rigctld relancé par la reprise normale
    w.run(30)
    assert "restart_rigctld" in w.calls and w.store.safe_mode() is None


def test_gateway_frozen_while_rig_absent_is_restarted_alone_and_rarely(tmp_path):
    """Station d'un bêta-testeur (Pi, 18 et 19/11) : câble du poste disparu, passerelle figée au même instant ; avant,
    aucune reprise pendant une heure (page morte). Maintenant : la passerelle seule, une fois par période, sans échelle."""
    w = W(tmp_path, real_rig=True, max_reboots_per_hour=0)
    w.run(5)
    w.port_present = False
    w.rig = RigProbe(False, error="TimeoutError('timed out')")
    w.heals = False                                                  # elle se refige à chaque relance
    w.freeze_gateway()
    w.run(3 * 600 + 60)
    restarts = w.calls.count("restart_gateway")
    assert 2 <= restarts <= 4                                        # une par période de 10 min, pas une par passage
    assert set(w.calls) <= {"kill_gateway", "restart_gateway"}       # jamais rigctld, USB, redémarrage
    assert w.store.safe_mode() is None and codes.ORT_8008 not in w.alerts


def test_gateway_restarted_while_rig_absent_comes_back_once(tmp_path):
    w = W(tmp_path, real_rig=True)
    w.run(5)
    w.port_present = False
    w.rig = RigProbe(False, error="TimeoutError('timed out')")
    w.freeze_gateway()
    w.run(900)
    assert w.calls.count("restart_gateway") == 1                     # relancée, elle publie de nouveau : plus rien


def test_rig_lost_while_transmitting_still_escalates(tmp_path):
    w = W(tmp_path, real_rig=True)
    w.gateway_transmitting()
    w.run(1)
    w.port_present = False
    w.rig = RigProbe(False, error="perdu")                           # dernier état connu : émission
    w.run(5)
    assert any(c in w.calls for c in ("restart_rigctld", "kill_gateway", "reset_usb"))


def test_cpu_hot_only_alerts(tmp_path):
    w = W(tmp_path)
    w.temp = 85.0
    w.run(61)
    assert w.calls == [] and "cpu_hot" in w.alerts


def test_cpu_hot_alerts_only_after_sixty_seconds(tmp_path):
    """Pointes de quelques secondes (turbo du processeur, tâche périodique) : aucune alerte (étape 378)."""
    w = W(tmp_path)
    for _ in range(5):
        w.temp = 85.0
        w.run(5)
        w.temp = 50.0
        w.run(5)
    assert "cpu_hot" not in w.alerts
    w.temp = 85.0
    w.run(30)
    w.temp = 68.5                                   # baisse d'un instant, au-dessus du seuil moins 3 °C : toujours chaud
    w.run(1)
    w.temp = 85.0
    w.run(25)
    assert "cpu_hot" not in w.alerts
    w.run(5)
    assert "cpu_hot" in w.alerts


def test_hot_rig_only_alerts(tmp_path):
    w = W(tmp_path)
    w.gw_temp = "warn"
    w.run(10)
    assert w.calls == [] and "rig_warm" in w.alerts
    w.gw_temp = "hot"                                                # la passerelle coupe elle-même ; ici l'alerte seule
    w.run(10)
    assert w.calls == [] and "rig_hot" in w.alerts


def test_alerts_are_not_repeated_and_recovery_is_announced(tmp_path):
    w = W(tmp_path)
    w.heals = False
    w.run(2)
    w.freeze_gateway()
    w.run(100)
    # une seule alerte pour la passerelle muette : celle de sa relance, qui dit la cause (étape 419)
    assert "gateway_silent" not in w.alerts and w.alerts.count("restart_gateway") == 1
    relance = w.messages[w.codes.index(codes.ORT_8001)]
    assert "Passerelle muette" in relance and "gateway_silent" not in relance
    w.gateway_up, w.frozen = True, False
    w.run(5)
    assert codes.ORT_8011 in w.alerts


# --------------------------------------------------------------------------- robustesse

@pytest.mark.parametrize("name", ["force_rx", "kill_gateway", "restart_gateway"])
def test_failing_actions_never_crash_the_supervisor(tmp_path, name):
    w = W(tmp_path)
    w.boom = {name}
    w.cut_works = False                           # émission qui résiste : l'échelle de reprise est sollicitée
    w.rig = RigProbe(True, True, FREQ)
    w.run(10)                                     # ne doit lever aucune exception
    assert name in w.calls


def test_probe_and_status_exceptions_are_contained(tmp_path):
    w = W(tmp_path)

    def broken_probe():
        raise RuntimeError("sonde en panne")

    def broken_status():
        raise RuntimeError("fichier d'état en panne")
    w.sup.probe_rig, w.sup.read_status = broken_probe, broken_status
    w.run(10)
    assert "rigctld_down" in w.sup.step().problems


# --------------------------------------------------------------------------- battement

def test_alive_message_after_grace_then_every_period(tmp_path):
    w = W(tmp_path, alive_every_h=1.0)
    w.run(1)
    assert len(w.alive) == 1 and w.alerts == []
    text = w.alive[0]
    assert "passerelle en marche" in text and "en réception, 14.200 MHz" in text
    assert "mise en sécurité non" in text and "problèmes aucun" in text and "1 h" in text
    w.run(3590, dt=5)
    assert len(w.alive) == 1
    w.run(15, dt=5)
    assert len(w.alive) == 2


def test_alive_message_waits_for_startup_grace(tmp_path):
    w = W(tmp_path, alive_every_h=1.0)
    w.cfg.supervisor.startup_grace_s = 30.0
    w.sup = w.make_supervisor()
    w.run(29)
    assert w.alive == []
    w.run(2)
    assert len(w.alive) == 1


def test_alive_message_disabled_with_zero(tmp_path):
    w = W(tmp_path, alive_every_h=0.0)
    w.run(7300, dt=5)
    assert w.alive == []


def test_alive_message_tells_safe_mode_and_rigctld_down(tmp_path):
    w = W(tmp_path, alive_every_h=1.0)
    w.store.set_safe_mode("essai")
    w.rig = RigProbe(False, error="connexion refusée")
    w.run(1)
    assert len(w.alive) == 1
    assert "mise en sécurité essai" in w.alive[0] and "injoignable (service Hamlib)" in w.alive[0]


def test_alive_message_never_acts(tmp_path):
    w = W(tmp_path, alive_every_h=0.25)
    w.run(3700, dt=5)
    assert len(w.alive) == 5 and w.calls == []


# --------------------------------------------------------------------------- configuration

def test_supervisor_settings_validation_and_roundtrip(tmp_path):
    cfg = dummy_config()
    cfg.supervisor.allow_local_tx = True
    cfg.supervisor.notify_url = "https://ntfy.sh/exemple"
    path = tmp_path / "station.toml"
    path.write_text(cfgmod.render_toml(cfg), encoding="utf-8")
    assert cfgmod.load(path) == cfg
    for field, value in (("stale_after_s", 0.1), ("recovery_wait_s", 0), ("notify_url", "ftp://x"),
                         ("status_path", "")):
        bad = dummy_config()
        setattr(bad.supervisor, field, value)
        assert any("[supervisor]" in p for p in cfgmod.validate(bad)), field


# --------------------------------------------------------------------------- mémoire, disque, Pi ralenti (alerte seule)

def _host_world(tmp_path, **kw):
    from trxstation.supervisor.core import HostReading
    w = W(tmp_path, **kw)
    w.host = HostReading()
    w.sup = Supervisor(w.cfg, read_status=lambda: w.status, probe_rig=lambda: w.rig, actions=w, store=w.store,
                       clock=lambda: w.now, wall=lambda: w.wall, port_exists=lambda p: w.port_present,
                       read_temp=lambda: w.temp, read_host=lambda: w.host)
    return w


def test_memory_high_alerts_after_a_minute_then_once_an_hour_and_never_acts(tmp_path):
    from trxstation.supervisor.core import HostReading
    w = _host_world(tmp_path)
    w.host = HostReading(mem_pct=95.0)
    w.run(45, dt=1)
    assert "memory_high" not in w.alerts                    # pic passager (< 60 s) : rien
    w.run(60, dt=1)
    assert w.alerts.count("memory_high") == 1
    w.run(1800, dt=1)
    assert w.alerts.count("memory_high") == 1               # pas toutes les 10 min comme les pannes
    w.run(1900, dt=1)
    assert w.alerts.count("memory_high") == 2               # une par heure
    assert w.calls == []                                               # ni relance, ni mode sûr, ni « T 0 »


def test_short_spike_and_disabled_thresholds_do_not_alert(tmp_path):
    from trxstation.supervisor.core import HostReading
    w = _host_world(tmp_path, mem_alert_pct=0, disk_alert_pct=0)
    w.host = HostReading(mem_pct=99.0, disks={"/": 99.0})
    w.run(300, dt=1)
    assert not [a for a in w.alerts if a in core.HOST_PROBLEMS]
    w = _host_world(tmp_path)
    w.host = HostReading(mem_pct=95.0)
    w.run(40, dt=1)
    w.host = HostReading(mem_pct=50.0)                                 # redescendue avant la minute
    w.run(300, dt=1)
    assert "memory_high" not in w.alerts


def test_disk_full_and_throttled_pi_alert_with_details(tmp_path):
    from trxstation.supervisor.core import HostReading
    details = []
    w = _host_world(tmp_path)
    w.notify = lambda code, detail="", key="", **f: details.append((key, f)) if code != codes.ORT_8012 else None
    w.host = HostReading(mem_pct=20.0, disks={"/var/lib/trx-remote": 97.0, "/": 40.0}, throttled="sous-tension")
    w.run(100, dt=1)
    text = dict(details)
    assert text["disk_high"]["disques"] == "/var/lib/trx-remote 97 %"
    assert "sous-tension" in text["pi_throttled"]["etat"]
    assert w.calls == []


def test_a_failing_host_reading_never_stops_supervision(tmp_path):
    w = _host_world(tmp_path)

    def boom():
        raise OSError("lecture impossible")
    w.sup.read_host = boom
    w.gateway_transmitting()
    w.run(5)                                                           # la supervision continue normalement


def test_default_host_reader_uses_hostinfo(monkeypatch):
    from trxstation import hostinfo
    from trxstation.supervisor.core import default_read_host
    monkeypatch.setattr(hostinfo, "memory", lambda: (91.5, 4 << 30))
    monkeypatch.setattr(hostinfo, "disk", lambda path: (93.0, 1, 100) if path == "/a" else None)
    monkeypatch.setattr(hostinfo, "read_throttled", lambda: 0x50005)    # sous-tension + ralenti maintenant, et depuis
    r = default_read_host(("/a", "/b"))
    assert r.mem_pct == 91.5 and r.disks == {"/a": 93.0} and r.throttled == "sous-tension, ralenti"
    monkeypatch.setattr(hostinfo, "read_throttled", lambda: 0x50000)    # seulement « depuis le démarrage » : pas d'alerte
    assert default_read_host(()).throttled == ""


@pytest.mark.parametrize("value, ok", [(0, True), (50, True), (90, True), (99, True), (49, False), (100, False), (True, False)])
def test_memory_and_disk_thresholds_are_validated(value, ok):
    cfg = dummy_config()
    cfg.supervisor.mem_alert_pct = value
    cfg.supervisor.disk_alert_pct = value
    problems = [p for p in cfgmod.validate(cfg) if "_alert_pct" in p]
    assert (problems == []) is ok


def test_stop_on_a_pc_without_an_installed_station_says_so_without_a_trace(tmp_path, capsys):
    """Essai du 2026-11-19 (PC de la valise, notice § 3.1) : `trx-supervisor --stop` sans station installée
    finissait sur une trace Python (FileNotFoundError)."""
    from trxstation.supervisor import main as sup_main
    missing = tmp_path / "absent" / "station.toml"
    assert sup_main.main(["--stop", "--config", str(missing)]) == 0
    assert "rien à arrêter" in capsys.readouterr().out
    assert sup_main.main(["--config", str(missing)]) == 2
    assert "Configuration absente" in capsys.readouterr().err


# --------------------------------------------------------------------------- mode diagnostic du traceur CAT (lot T4)

def test_diagnostic_mode_restarts_rigctld_only_in_confirmed_reception(tmp_path):
    from trxstation.cattrace import diag
    w = W(tmp_path)
    state = w.cfg.supervisor.state_dir
    w.run(2)
    assert w.calls == []                                   # aucune demande : rien
    w.gateway_transmitting()
    req = diag.request(state, 5, "PC", now=w.wall)
    w.run(5)
    assert w.calls == []                                   # émission en cours : rigctld n'est pas relancé
    w.gw_state, w.gw_owner, w.gw_clients = "RX", None, []
    w.rig = RigProbe(True, False, FREQ)
    assert not diag.planned_restart(state, w.wall)
    w.tick()
    assert w.calls == ["restart_rigctld"]
    assert diag.planned_restart(state, w.wall + 2)         # marqueur écrit avant la relance (étape 498)
    diag.mark_applied(state, req, 1234)                    # rigctld relancé en mode diagnostic
    w.run(60)
    assert w.calls == ["restart_rigctld"] and w.alerts == []
    w.wall = req["until"] + 1                              # échéance : retour automatique au mode normal
    w.tick()
    assert w.calls == ["restart_rigctld", "restart_rigctld"]
    diag.mark_applied(state, None, 1235)
    w.run(60)
    assert w.calls.count("restart_rigctld") == 2


def test_diagnostic_mode_gives_up_after_two_tries_and_never_with_an_unknown_ptt(tmp_path):
    from trxstation.cattrace import diag
    w = W(tmp_path)
    w.rig = RigProbe(True, None, FREQ)                     # PTT illisible : prudence, rien
    diag.request(w.cfg.supervisor.state_dir, 30, now=w.wall)
    w.run(5)
    assert w.calls == []
    w.rig = RigProbe(True, False, FREQ)
    w.run(200)                                             # rigctld lancé à part (rien n'applique la demande)
    assert w.calls == ["restart_rigctld", "restart_rigctld"]
    diag.request(w.cfg.supervisor.state_dir, 30, now=w.wall)   # nouvelle demande : nouvelle cible, nouveaux essais
    w.run(1)
    assert w.calls.count("restart_rigctld") == 3
