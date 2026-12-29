# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Étalonnage du niveau d'émission numérique (docs/numerique-etalonnage-cahier-des-charges.md § 5, lot N2).

Calcul de la rampe, fichier des étalonnages, lecture d'un niveau de menu sur deux octets, puis TESTS DE PANNE du
déroulé (code qui active le PTT, faux rigctld) : STOP, battements perdus, déconnexion, tonalité bloquée, mesure
illisible, puissance non remise, refus à la prise : retour en réception, aucun étalonnage enregistré, puissance
d'origine remise ; le micro du client n'est jamais ouvert."""
from __future__ import annotations

import asyncio
import json

import pytest

from trxstation.devtools.fake_rigctld import FakeRigctld
from trxstation.digitalcal import ramp
from trxstation.digitalcal.store import CalStore, key_of
from trxstation.gateway.digital_cal import DigitalCalibration
from trxstation.gateway.safety.ptt import Refused
from trxstation.rigsettings import allowed_commands
from trxstation.rigsettings import digital as digital_profile
from trxstation.rigsettings.dialects import civ_menu

from test_safety import beating, fast_limits, until
from test_selcall_tx import station


def S(dbfs, po, alc=0.0):
    return ramp.Sample(float(dbfs), po, alc)


def curve(knee: float, top: float = 0.5):
    """Po d'un émetteur : +1 dB de son = +1 dB de puissance jusqu'au coude, puis plateau (ALC du poste)."""
    return lambda lvl: min(top, top * 10 ** ((lvl - knee) / 10))


# ------------------------------------------------------------------ calcul


def test_knee_is_where_the_power_stops_growing_and_the_level_keeps_3_db_below():
    po = curve(-14.0)
    samples = [S(v, po(v)) for v in range(-30, -11)]
    out = ramp.decide(samples)
    assert out.ok and out.knee_dbfs == -13.0 and out.level_dbfs == -16.0 and out.advice == ""
    assert ramp.stop_here(samples) and not ramp.stop_here(samples[:-6])


def test_knee_found_by_the_alc_alone():
    samples = [S(v, 0.01 * 10 ** ((v + 30) / 10), 0.0) for v in range(-30, -19)] + [S(-19, 0.13, 0.25)]
    out = ramp.decide(samples)
    assert out.ok and out.knee_dbfs == -19.0 and out.level_dbfs == -22.0


def test_advice_when_the_knee_is_out_of_range():
    early = ramp.decide([S(v, curve(-27.0)(v)) for v in range(-30, -24)])
    assert early.ok and early.knee_dbfs == -26.0 and early.advice == "mod_level_high"
    late = ramp.decide([S(v, curve(-4.0)(v)) for v in range(-30, -2)])
    assert late.ok and late.knee_dbfs == -3.0 and late.level_dbfs == -6.0 and late.advice == "mod_level_low"
    assert ramp.decide([S(v, curve(-2.0)(v)) for v in range(-30, 0)]).level_dbfs == -4.0


@pytest.mark.parametrize("samples, reason", [
    ([], "cal_unreadable"),
    ([S(-30, 0.01), S(-29, None)], "cal_unreadable"),
    ([S(-30, 0.01, 0.0), S(-29, 0.02, None)], "cal_unreadable"),
    ([S(-30, 0.2), S(-29, 0.1)], "cal_incoherent"),
    ([S(v, 0.005) for v in range(-30, 0)], "cal_no_power"),
    ([S(v, 0.5, 0.4) for v in range(-30, -28)], "cal_too_strong"),
])
def test_doubtful_ramps_are_never_recorded(samples, reason):
    out = ramp.decide(samples)
    assert not out.ok and out.reason == reason and out.level_dbfs is None


def test_no_knee_up_to_the_top_or_an_interrupted_ramp():
    linear = [S(v, 0.02 * 1.12 ** (v + 30)) for v in range(-30, 0)]
    assert ramp.decide(linear).reason == "cal_no_knee" and ramp.decide(linear).advice == "mod_level_low"
    assert ramp.decide(linear[:10]).reason == "cal_unreadable"           # coupée avant la fin : pas de coude supposé


def test_ramp_lasts_15_s_at_most():
    assert ramp.STEPS_DBFS[0] == -30 and ramp.STEPS_DBFS[-1] == -1 and ramp.duration_s() == 15.0
    assert ramp.TONE_HZ == 1500.0 and ramp.POWER_PCT == 50


# ------------------------------------------------------------------ fichier


def test_store_round_trip_corrupt_file_and_clear(tmp_path):
    store = CalStore(tmp_path / "etalonnage-numerique.json")
    key = key_of(3094, "USB Audio CODEC", "PKTUSB")
    assert store.get(key) is None and not store.clear(key)
    store.save(key, {"level_dbfs": -16.0, "knee_dbfs": -13.0})
    assert store.get(key)["level_dbfs"] == -16.0
    assert json.loads(store.path.read_text(encoding="utf-8"))["format"] == 1
    store.path.write_text("{abîmé", encoding="utf-8")
    assert store.get(key) is None                                         # en cas de doute : aucun étalonnage
    store.save(key, {"level_dbfs": True})
    assert store.get(key) is None
    store.save(key, {"level_dbfs": -10})
    assert store.clear(key) and store.get(key) is None


# ------------------------------------------------------------------ niveau du poste (deux octets BCD)


def test_two_byte_menu_read_has_the_exact_byte_count_and_decodes_bcd():
    menu = civ_menu.parse_menu("00 82")
    command = civ_menu.raw_read_command(0xB6, menu, 2)
    assert command.endswith(" 20")                     # écho (9 octets) + réponse (9 + 2) : rigctld bloqué sinon
    reply = "Reply: " + "".join(f"\\0x{b:02X}" for b in
                                bytes.fromhex("FEFEB6E01A050082FD" "FEFEE0B61A0500820128FD")) + " 20"
    assert civ_menu.parse_raw_reply(0xB6, menu, reply, 2) == 128
    assert civ_menu.parse_raw_reply(0xB6, menu, reply, 1) is None
    assert civ_menu.from_bcd_bytes([0x02, 0x55]) == 255 and civ_menu.from_bcd_bytes([0x0A]) is None
    with pytest.raises(ValueError):
        civ_menu.raw_read_command(0xB6, menu, 3)


def test_ic7300mk2_usb_mod_level_is_qualified_and_in_the_closed_list():
    level = digital_profile.load_level(3094)
    assert level.label == "USB MOD Level" and level.menu == "00 81" and level.size == 2 and level.full_scale == 255
    assert level.verified_read and level.advised_pct == 50 and level.percent(128) == 50 and level.percent(256) is None
    assert level.verified_write and level.percent(115) == 45            # qualifié à l'afficheur le 2026-12-29 (45 %, 50 %)
    command = digital_profile.level_read_command(3094)
    assert command in allowed_commands()
    assert digital_profile.level_read_command(1) is None
    reply = "Reply: " + "".join(f"\\0x{b:02X}" for b in bytes.fromhex("FEFEE0B61A0500810256FD"))
    assert digital_profile.parse_level_reply(3094, reply) is None         # 256 > 255 : hors échelle


def test_a_level_without_proven_read_is_never_sent():
    entry = {"menu": "00 83", "size": 2, "full_scale": 255, "label": "LAN MOD Level", "verified_read": False}
    level = digital_profile.parse_level("mod_level", entry, "essai")
    assert not level.verified_read
    with pytest.raises(digital_profile.DigitalProfileError):
        digital_profile.parse_level("mod_level", {**entry, "verified_read": True}, "essai")   # sans date
    with pytest.raises(digital_profile.DigitalProfileError):
        digital_profile.parse_level("mod_level", {**entry, "size": 3}, "essai")
    with pytest.raises(digital_profile.DigitalProfileError):
        digital_profile.parse_level("mod_level", {**entry, "verified_write": True}, "essai")   # écriture sans lecture
    assert not level.verified_write
    with pytest.raises(digital_profile.DigitalProfileError):
        digital_profile.parse({"mod_level": {**entry, "bytes": 2}}, "essai")


# ------------------------------------------------------------------ déroulé (faux rigctld)


class RampTail:
    """Joueur factice : chaque palier règle ce que le faux poste mesure (Po, ALC) d'après le niveau du son."""

    def __init__(self, fake, knee=-8.0, *, hang=False, po=None, spikes=0):
        self.fake, self.hang, self.spikes = fake, hang, spikes
        self.po = po or curve(knee)
        self.knee = knee
        self.levels, self.power_during, self.stopped, self.armed = [], [], 0, 0

    def wanted(self, kind):
        return False

    def max_wait(self, kind):
        return 1.0

    def arm(self):
        self.armed += 1

    async def play_tone(self, hz, level, seconds, *, last=False):
        assert hz == ramp.TONE_HZ
        self.levels.append(level)
        self.power_during.append((self.fake.ptt, self.fake.levels["RFPOWER"]))
        self.fake.tx_power = self.po(level)
        self.fake.levels["ALC"] = 0.3 if level > self.knee else 0.0
        if self.spikes > 0:                       # pointe au passage en émission (relevé du 2026-12-28)
            self.spikes -= 1
            self.fake.tx_power, self.fake.levels["ALC"] = 0.107, 0.575
        await asyncio.sleep(60 if self.hang else seconds)

    def stop(self):
        self.stopped += 1


def run(scenario):
    async def wrapper():
        fake = FakeRigctld()
        fake.mode = "PKTUSB"
        await fake.start()
        try:
            await asyncio.wait_for(scenario(fake), 40)
        finally:
            await fake.stop()
    asyncio.run(wrapper())


def make(ctrl, tail, tmp_path, steps=range(-20, 0), dwell=0.05):
    return DigitalCalibration(ctrl, ctrl.config, CalStore(tmp_path / "etalonnage-numerique.json"), tail,
                              steps=[float(v) for v in steps], dwell=dwell)


def test_calibration_ramps_at_half_power_records_and_restores(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake, knee=-8.0)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            cal = make(ctrl, tail, tmp_path)
            assert cal.status()["state"] == "none"
            msgs = []
            beat = asyncio.ensure_future(beating(ctrl, "phone"))
            plan = await cal.start("phone", msgs.append)
            assert plan["power_pct"] == 50 and plan["tone_hz"] == 1500.0
            with pytest.raises(Refused) as again:
                await cal.start("car", msgs.append)
            assert again.value.reason == "digital_cal_busy"
            await asyncio.wait_for(cal.task, 15)
            beat.cancel()
            assert msgs[0]["state"] == "preparing" and msgs[-1]["state"] == "done", msgs[-1]
            assert tail.levels[-1] == -7.0 and len(tail.levels) == 14            # arrêt au coude
            assert all(ptt == 1 and power == 0.5 for ptt, power in tail.power_during)
            assert fake.ptt == 0 and ctrl.snapshot().state == "RX" and fake.levels["RFPOWER"] == 1.0
            assert not any(open_ for open_, _ in gate)                            # micro du client jamais ouvert
            entry = cal.store.get(cal.key())
            assert entry["level_dbfs"] == -10.0 and entry["knee_dbfs"] == -7.0 and entry["power_pct"] == 50
            assert entry["signature"]["tx_gain_db"] == ctrl.config.audio.tx_gain_db and len(entry["steps"]) == 14
            status = cal.status()
            assert status["state"] == "ok" and status["level_dbfs"] == -10.0 and status["running"] is None
            assert msgs[-1]["calibration"] == status and ctrl.reserved_by is None
    run(scenario)


@pytest.mark.parametrize("how", ["stop", "heartbeat", "disconnect", "other_client"])
def test_any_cut_during_the_ramp_returns_to_rx_records_nothing_and_restores_power(tmp_path, how):
    async def scenario(fake):
        tail = RampTail(fake, knee=-2.0)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            cal = make(ctrl, tail, tmp_path, dwell=0.2)
            msgs = []
            beat = asyncio.ensure_future(beating(ctrl, "phone")) if how != "heartbeat" else None
            await cal.start("phone", msgs.append)
            await until(lambda: len(tail.levels) >= 3)
            if how == "stop":
                await ctrl.force_rx("stop", by="car")
            elif how == "disconnect":
                await ctrl.disconnect_client("phone")
            elif how == "other_client":
                await ctrl.toggle("car")                                         # un autre appui coupe, ne prend pas
            await asyncio.wait_for(cal.task, 15)
            if beat is not None:
                beat.cancel()
            assert fake.ptt == 0 and ctrl.snapshot().state == "RX"
            assert msgs[-1]["state"] == "cut" and msgs[-1]["result"] is None
            assert cal.store.get(cal.key()) is None and fake.levels["RFPOWER"] == 1.0
            assert len(tail.levels) < 20 and tail.stopped >= 1 and ctrl.reserved_by is None
    run(scenario)


def test_a_hanging_tone_cannot_hold_the_transmitter(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake, hang=True)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            cal = make(ctrl, tail, tmp_path, steps=range(-20, -17), dwell=0.05)
            beat = asyncio.ensure_future(beating(ctrl, "phone"))
            msgs = []
            await cal.start("phone", msgs.append)
            await asyncio.wait_for(cal.task, cal.bound_s() + 8)
            beat.cancel()
            assert fake.ptt == 0 and msgs[-1]["state"] == "cut" and cal.store.get(cal.key()) is None
            assert fake.levels["RFPOWER"] == 1.0
    run(scenario)


def test_unreadable_power_meter_stops_the_ramp_and_records_nothing(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            del fake.levels["RFPOWER_METER"]
            fake.tx_power = None
            tail.po = lambda lvl: None
            cal = make(ctrl, tail, tmp_path)
            beat = asyncio.ensure_future(beating(ctrl, "phone"))
            msgs = []
            await cal.start("phone", msgs.append)
            await asyncio.wait_for(cal.task, 15)
            beat.cancel()
            assert len(tail.levels) == 1 and fake.ptt == 0                      # arrêt au premier palier illisible
            assert msgs[-1]["state"] == "failed" and msgs[-1]["reason"] == "cal_unreadable"
            assert cal.store.get(cal.key()) is None and fake.levels["RFPOWER"] == 1.0
    run(scenario)


def test_power_not_restored_means_no_calibration_and_an_event(tmp_path, monkeypatch):
    seen = []
    import trxstation.gateway.digital_cal as module
    real = module.emit_event
    monkeypatch.setattr(module, "emit_event", lambda code, **kw: (seen.append(code), real(code, **kw)))

    async def scenario(fake):
        tail = RampTail(fake, knee=-8.0)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            cal = make(ctrl, tail, tmp_path)
            calls = []
            original = ctrl.set_power_exact

            async def refusing(value):
                calls.append(value)
                if len(calls) > 1:
                    raise RuntimeError("poste muet")
                await original(value)
            ctrl.set_power_exact = refusing
            beat = asyncio.ensure_future(beating(ctrl, "phone"))
            msgs = []
            await cal.start("phone", msgs.append)
            await asyncio.wait_for(cal.task, 15)
            beat.cancel()
            assert calls == [0.5, 1.0] and fake.ptt == 0
            assert msgs[-1]["reason"] == "cal_power_not_restored" and cal.store.get(cal.key()) is None
    run(scenario)
    from trxstation.errors import codes
    assert codes.ORT_5051 in seen and codes.ORT_5050 in seen


def test_refused_at_keying_restores_the_power_and_never_transmits(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            cal = make(ctrl, tail, tmp_path)
            keyed_before = fake.ptt_set_calls
            fake.freq = 4_000_000                                                 # hors des bandes autorisées
            msgs = []
            await cal.start("phone", msgs.append)
            await asyncio.wait_for(cal.task, 15)
            assert tail.levels == [] and fake.ptt_set_calls == keyed_before
            # fréquence changée « au poste » : selon la charge, le relevé la voit d'abord comme une action de
            # l'opérateur sur place (local_active) ou la prise la refuse hors bandes ; les deux refusent sans émettre
            assert msgs[-1]["state"] == "failed" and msgs[-1]["reason"] in ("out_of_band", "local_active")
            assert fake.levels["RFPOWER"] == 1.0 and cal.store.get(cal.key()) is None
    run(scenario)


def test_refusals_before_anything_is_touched(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            cal = make(ctrl, tail, tmp_path)
            keyed_before = fake.ptt_set_calls
            fake.mode = "USB"
            with pytest.raises(Refused) as wrong_mode:
                await cal.start("phone", lambda m: None)
            assert wrong_mode.value.reason == "digital_cal_mode"
            fake.mode = "PKTUSB"
            short = make(ctrl, tail, tmp_path, steps=range(-30, 0), dwell=1.0)
            ctrl.limits.tot_s = 20.0
            with pytest.raises(Refused) as too_long:
                await short.start("phone", lambda m: None)
            assert too_long.value.reason == "digital_cal_too_long"
            ctrl.limits.tot_s = 30.0
            ctrl.reserve("car")
            with pytest.raises(Refused) as busy:
                await cal.start("phone", lambda m: None)
            assert busy.value.reason == "swr_busy"
            ctrl.release_reservation("car")
            assert fake.ptt_set_calls == keyed_before and fake.levels["RFPOWER"] == 1.0 and cal.owner is None
            assert DigitalCalibration(ctrl, ctrl.config, cal.store, None).available is False
    run(scenario)


def test_other_clients_are_refused_while_the_calibration_prepares(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake, knee=-2.0)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            cal = make(ctrl, tail, tmp_path, dwell=0.2)
            beat = asyncio.ensure_future(beating(ctrl, "phone"))
            await cal.start("phone", lambda m: None)
            assert ctrl.reserved_by == "phone"
            await until(lambda: fake.ptt == 1)
            await ctrl.force_rx("stop", by="phone")
            await asyncio.wait_for(cal.task, 15)
            beat.cancel()
            assert ctrl.reserved_by is None
    run(scenario)


def test_signature_reads_usb_mod_level_and_data_mod_or_refuses(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            ctrl.config.rig.model = 3094
            cal = make(ctrl, tail, tmp_path)
            read_82 = bytes.fromhex("FEFEB6E01A050081FD")            # USB MOD Level : menu 00 81 (étape 602)
            read_85 = bytes.fromhex("FEFEB6E01A050085FD")
            with pytest.raises(Exception) as unknown:
                await cal.signature("PKTUSB")                                     # menus muets : illisible
            assert getattr(unknown.value, "reason", "") == "cal_settings_unknown"
            fake.civ_menus[read_82] = b"\x01\x28"
            fake.civ_menus[read_85] = 1
            sig = await cal.signature("PKTUSB")
            assert sig["mod_level"] == {"label": "USB MOD Level", "raw": 128, "pct": 50, "menu": "00 81"}
            assert sig["data_mod"]["name"] == "USB" and "comp" not in sig and fake.civ_bad_counts == []   # COMP ignoré en PKT
            sig_usb = await cal.signature("USB")                                  # DATA MOD n'agit qu'en mode données
            assert "data_mod" not in sig_usb
    run(scenario)


# ------------------------------------------------------------------ console, menu 5.8


def test_menu_5_8_shows_the_calibration_its_advice_and_erases_it(tmp_path, monkeypatch):
    from trxstation import config as cfgmod
    from trxstation.digitalcal.store import FILE_NAME
    from test_console_tools import make
    from test_ft8_w1b2 import _console_config, _patch
    path = _console_config(tmp_path)
    cfg = cfgmod.load(path)
    _patch(monkeypatch)
    from pathlib import Path
    store = CalStore(Path(cfg.supervisor.state_dir) / FILE_NAME)
    key = key_of(cfg.rig.model, cfg.audio.playback_device, cfgmod.digital_mode(cfg))
    con, fake, out = make(tmp_path, answers=["9", ""])
    con.digital_modes()
    assert "étalonnage à faire" in "\n".join(out) and "Aucun étalonnage à effacer" in "\n".join(out)
    store.save(key, {"level_dbfs": -26.0, "knee_dbfs": -23.0, "power_pct": 50, "advice": "mod_level_high",
                     "date": "2026-12-28T10:00:00+0100",
                     "signature": {"mod_level": {"label": "USB MOD Level", "raw": 230, "pct": 90}}})
    con, fake, out = make(tmp_path, answers=["9", "o", ""])
    con.digital_modes()
    text = "\n".join(out)
    assert "étalonnée le 2026-12-28 10:00 : niveau -26 dBFS (coude à -23 dBFS, puissance 50 %)" in text
    assert "USB MOD Level relevé à l'étalonnage : 90 %" in text
    assert "MENU > SET > Connectors > USB MOD Level" in text and "mettez-le à 50 %" in text
    assert "Étalonnage effacé" in text and store.get(key) is None
    assert fake.admin_commands() == []


def test_first_step_suspect_only_for_alc_or_clear_power():
    assert ramp.first_suspect(S(-30, 0.107, 0.575)) and ramp.first_suspect(S(-30, 0.0, 0.2))
    assert ramp.first_suspect(S(-30, 0.06, 0.0)) and not ramp.first_suspect(S(-30, 0.005, 0.0))
    assert not ramp.first_suspect(S(-30, None, None))


def test_a_spike_at_key_up_is_measured_again_and_the_calibration_is_recorded(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake, knee=-8.0, spikes=1)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            cal = make(ctrl, tail, tmp_path)
            beat = asyncio.ensure_future(beating(ctrl, "phone"))
            await cal.start("phone", lambda m: None)
            await asyncio.wait_for(cal.task, 15)
            beat.cancel()
            assert tail.levels[:2] == [-20.0, -20.0]                         # premier palier refait une fois
            entry = cal.store.get(cal.key())
            assert entry is not None and entry["steps"][0][2] == 0.0 and entry["knee_dbfs"] == -7.0
            assert fake.ptt == 0
    run(scenario)


def test_a_really_too_strong_rig_still_fails_after_the_single_retry(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake, knee=-40.0)                                 # ALC dès le premier palier, à chaque fois
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            cal = make(ctrl, tail, tmp_path)
            msgs = []
            beat = asyncio.ensure_future(beating(ctrl, "phone"))
            await cal.start("phone", msgs.append)
            await asyncio.wait_for(cal.task, 15)
            beat.cancel()
            assert tail.levels == [-20.0, -20.0]                             # une seule reprise, puis arrêt
            assert msgs[-1]["reason"] == "cal_too_strong" and cal.store.get(cal.key()) is None and fake.ptt == 0
    run(scenario)



# ------------------------------------------------------------------ « Mettre USB MOD Level à 50 % » (étape 609)

READ_81 = bytes.fromhex("FEFEB6E01A050081FD")                  # USB MOD Level de l'IC-7300MK2 (menu 00 81)


def test_the_only_level_write_is_the_advised_value_of_a_qualified_rig():
    command = digital_profile.level_write_command(3094)
    frame = "".join(f"\\0x{b:02X}" for b in bytes.fromhex("FEFEB6E01A0500810128FD"))
    assert command == f"W {frame} 17"                           # écho (11) + FE FE E0 B6 FB FD (6), relevé le 2026-12-29
    assert command in allowed_commands() and digital_profile.load_level(3094).advised_raw == 128
    assert digital_profile.level_write_command(1) is None
    others = [c for c in allowed_commands() if c.startswith("W ") and "\\0x1A\\0x05\\0x00\\0x81\\0x" in c
              and c.count("\\0x") > 9 and "\\0xB6" in c]
    assert others == [command]                                  # aucune autre valeur écrivable
    assert civ_menu.to_bcd_bytes(128, 2) == b"\x01\x28" and civ_menu.to_bcd_bytes(5, 1) == b"\x05"
    with pytest.raises(ValueError):
        civ_menu.to_bcd_bytes(10000, 2)
    reply = "Reply: " + "".join(f"\\0x{b:02X}" for b in bytes.fromhex("FEFEB6E01A0500810128FD" "FEFEE0B6FBFD"))
    assert digital_profile.parse_level_ack(3094, reply) is True
    assert digital_profile.parse_level_ack(3094, reply.replace("\\0xFB", "\\0xFA")) is False
    assert digital_profile.parse_level_ack(3094, "Reply: ") is None


def _calibrated(cal, raw):
    cal.store.save(cal.key(), {"level_dbfs": -12.0, "knee_dbfs": -9.0, "date": "2026-12-29T10:00:00",
                               "signature": {"mod_level": {"label": "USB MOD Level", "raw": raw, "pct": 45,
                                                           "menu": "00 81"}}})


def test_mod_level_set_writes_50_percent_in_rx_reads_back_and_clears_the_old_calibration(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            ctrl.config.rig.model = 3094
            cal = make(ctrl, tail, tmp_path)
            assert cal.mod_level_info() == {"label": "USB MOD Level", "path": digital_profile.load_level(3094).path,
                                            "advised_pct": 50, "writable": True}
            fake.civ_menus[READ_81] = b"\x01\x15"                 # 45 %
            _calibrated(cal, 115)
            keyed = fake.ptt_set_calls
            out = await cal.set_mod_level("phone")
            assert out["before_pct"] == 45 and out["after_pct"] == 50 and out["changed"] is True
            assert fake.civ_menus[READ_81] == b"\x01\x28" and len(fake.civ_writes) == 1 and fake.civ_bad_counts == []
            assert cal.store.get(cal.key()) is None and out["calibration"]["state"] == "none"   # à refaire
            again = await cal.set_mod_level("phone")                # déjà à 50 % : rien écrit
            assert again["changed"] is False and len(fake.civ_writes) == 1
            _calibrated(cal, 128)                                   # étalonné à 50 % : gardé
            fake.civ_menus[READ_81] = b"\x01\x15"
            cal.last_check = {"key": cal.key(), "date": "2026-12-29T10:00:00",   # « Vérifier » fait à 45 %
                              "changed": [{"role": "mod_level", "label": "USB MOD Level", "value": "45 %",
                                           "expected": "50 %", "kind": "rig"}]}
            assert cal.status()["state"] == "recalibrate"
            kept = await cal.set_mod_level("phone")
            assert cal.store.get(cal.key()) is not None and kept["calibration"]["state"] == "ok"   # essai du 2026-12-29
            assert fake.ptt_set_calls == keyed and fake.ptt == 0    # jamais d'émission
    run(scenario)


def test_mod_level_set_refusals_never_write_during_a_transmission(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            cal = make(ctrl, tail, tmp_path)
            with pytest.raises(Refused) as manual:                  # modèle factice : pas de niveau écrivable
                await cal.set_mod_level("phone")
            assert manual.value.reason == "digital_mod_level_manual" and cal.mod_level_info() is None
            ctrl.config.rig.model = 3094
            with pytest.raises(Refused) as unreadable:              # menu muet : rien écrit
                await cal.set_mod_level("phone")
            assert unreadable.value.reason == "cat_error" and fake.civ_writes == []
            fake.civ_menus[READ_81] = b"\x01\x15"
            fake.mode = "USB"
            beat = asyncio.ensure_future(beating(ctrl, "phone"))
            try:
                await ctrl.toggle("phone")
                await until(lambda: ctrl.snapshot().state == "TX")
                with pytest.raises(Refused) as tx:
                    await cal.set_mod_level("phone")
                assert tx.value.reason == "tx_active" and fake.civ_writes == []
                await ctrl.toggle("phone")
                await until(lambda: ctrl.snapshot().state == "RX")
            finally:
                beat.cancel()
            fake.civ_write_refused = True
            with pytest.raises(Refused) as refused:
                await cal.set_mod_level("phone")
            assert refused.value.reason == "digital_mod_level_failed" and fake.civ_menus[READ_81] == b"\x01\x15"
            fake.civ_write_refused, fake.civ_write_ignored = False, True
            with pytest.raises(Refused) as ignored:                 # acquitté mais relu faux
                await cal.set_mod_level("phone")
            assert ignored.value.reason == "digital_mod_level_failed"
            fake.civ_write_ignored = False
            assert (await cal.set_mod_level("phone"))["after_pct"] == 50
    run(scenario)
