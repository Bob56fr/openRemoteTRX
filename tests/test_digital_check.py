# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Contrôle avant chaque émission numérique et ALC des créneaux (docs/numerique-etalonnage-cahier-des-charges.md § 6,
lot N3). Comparaison des signatures, refus (pas d'étalonnage, réglage changé, réglage illisible : en cas de doute, ne
pas émettre), lecture seule en réception (jamais de PTT), baisse de 1 dB après deux créneaux avec ALC (jamais de
hausse), commande `digital_check` sur le faux rigctld."""
from __future__ import annotations

import asyncio

import pytest

from trxstation.digitalcal import check
from trxstation.gateway.digital_cal import DigitalRefused
from trxstation.gateway.safety.ptt import Refused

from test_digital_cal import RampTail, make, run
from test_safety import fast_limits
from test_selcall_tx import station

READ_82 = bytes.fromhex("FEFEB6E01A050081FD")      # USB MOD Level (IC-7300MK2, menu 00 81, deux octets ; étape 602)
READ_85 = bytes.fromhex("FEFEB6E01A050085FD")      # DATA MOD

SIG = {"tx_gain_db": 0.0, "device": "x", "mod_level": {"label": "USB MOD Level", "raw": 128, "pct": 50, "menu": "00 81"},
       "data_mod": {"label": "DATA MOD", "value": 1, "name": "USB"}, "comp": False}


# ------------------------------------------------------------------ calculs


def test_same_signature_passes_and_each_difference_is_named_with_both_values():
    assert check.compare(SIG, dict(SIG)) == []
    moved = {**SIG, "mod_level": {"label": "USB MOD Level", "raw": 153, "pct": 60, "menu": "00 81"}}
    changed = check.compare(SIG, moved)
    assert changed == [{"role": "mod_level", "label": "USB MOD Level", "value": "60 %", "expected": "50 %", "kind": "rig"}]
    assert check.refusal_of(changed) == "digital_settings_changed"
    assert check.describe(changed) == "USB MOD Level vaut 60 % au lieu de 50 %"
    comp = check.compare(SIG, {**SIG, "comp": True})
    assert comp[0]["label"] == "COMP" and comp[0]["value"] == "ON" and comp[0]["expected"] == "OFF"


def test_a_station_setting_or_a_setting_new_to_the_profile_means_calibrate_again():
    gain = check.compare(SIG, {**SIG, "tx_gain_db": -3.0})
    assert gain[0]["kind"] == "station" and check.refusal_of(gain) == "digital_recalibrate"
    old = {k: v for k, v in SIG.items() if k != "mod_level"}            # fiche plus riche depuis l'étalonnage
    appeared = check.compare(old, SIG)
    assert appeared[0]["role"] == "mod_level" and appeared[0]["kind"] == "station"
    assert check.refusal_of(appeared) == "digital_recalibrate"
    broken = check.compare({**SIG, "mod_level": "abîmé"}, SIG)            # signature abîmée : jamais « pareil »
    assert broken and broken[0]["role"] == "mod_level"


def test_level_in_service_only_goes_down_and_never_below_the_ramp():
    assert check.level_of({"level_dbfs": -14.0}) == -14.0
    assert check.level_of({"level_dbfs": -14.0, "trim_db": -2.0}) == -16.0
    assert check.level_of({"level_dbfs": -14.0, "trim_db": 3.0}) == -14.0             # jamais de hausse
    assert check.level_of({"level_dbfs": -29.0, "trim_db": -5.0}) == check.LEVEL_FLOOR
    assert check.power_above({"power_pct": 50}, 1.0) and not check.power_above({"power_pct": 50}, 0.5)
    assert not check.power_above({"power_pct": 50}, None)


def test_alc_alert_each_slot_and_1_db_lower_after_two_slots_in_a_row():
    w = check.AlcWatch()
    for alc in (0.0, 0.02):
        w.sample(alc)
    v = w.end()
    assert not v.alert and not v.trim and v.alc_max == 0.02
    w.sample(0.3)
    assert w.end().alert and w.run == 1
    w.sample(None)                                                   # illisible : la série repart
    assert not w.end().alert and w.run == 0
    w.sample(0.2); first = w.end()
    w.sample(0.25); second = w.end()
    assert first.alert and not first.trim and second.alert and second.trim and w.run == 0


# ------------------------------------------------------------------ passerelle (faux rigctld, IC-7300MK2)


def _ic7300(fake, ctrl):
    ctrl.config.rig.model = 3094
    fake.mode = "PKTUSB"                                   # mode numérique du poste (COMP ignoré : data_inactive)
    fake.civ_menus[READ_82] = b"\x01\x28"
    fake.civ_menus[READ_85] = 1


async def _calibrated(cal, *, level=-14.0):
    sig = await cal.signature("PKTUSB")
    cal.store.save(cal.key(), {"level_dbfs": level, "knee_dbfs": level + 3, "power_pct": 50, "signature": sig,
                               "date": "2026-12-28T18:11:43+0000", "account": "phone"})


def test_check_refuses_without_calibration_passes_unchanged_settings_and_never_keys(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            _ic7300(fake, ctrl)
            cal = make(ctrl, tail, tmp_path)
            calls = fake.ptt_set_calls
            with pytest.raises(DigitalRefused) as none:
                await cal.check("phone")
            assert none.value.reason == "digital_uncalibrated"
            await _calibrated(cal)
            out = await cal.check("phone")
            assert out["level_dbfs"] == -14.0 and out["trim_db"] == 0.0
            assert out["power_pct"] == 100 and out["warnings"]                 # 100 % > 50 % de l'étalonnage : alerte
            assert cal.status()["state"] == "ok"
            assert fake.ptt_set_calls == calls and fake.ptt == 0 and gate == []   # lecture seule : jamais de PTT
            assert fake.civ_bad_counts == []
    run(scenario)


def test_a_changed_rig_setting_refuses_with_both_values_and_hello_says_recalibrate(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            _ic7300(fake, ctrl)
            cal = make(ctrl, tail, tmp_path)
            await _calibrated(cal)
            fake.civ_menus[READ_82] = b"\x01\x53"                              # 153 = 60 %
            with pytest.raises(DigitalRefused) as moved:
                await cal.check("phone")
            assert moved.value.reason == "digital_settings_changed"
            assert moved.value.changed[0]["value"] == "60 %" and moved.value.changed[0]["expected"] == "50 %"
            status = cal.status()
            assert status["state"] == "recalibrate" and status["changed"][0]["label"] == "USB MOD Level"
            fake.civ_menus[READ_82] = b"\x01\x28"                              # remis par l'opérateur
            await cal.check("phone")
            assert cal.status()["state"] == "ok"
            ctrl.config.audio.tx_gain_db = -3.0                               # réglage de la station
            with pytest.raises(DigitalRefused) as gain:
                await cal.check("phone")
            assert gain.value.reason == "digital_recalibrate"
            assert fake.ptt == 0
    run(scenario)


def test_an_unreadable_setting_or_an_active_cache_refuses_when_in_doubt(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            _ic7300(fake, ctrl)
            cal = make(ctrl, tail, tmp_path)
            await _calibrated(cal)
            del fake.civ_menus[READ_82]                                       # poste muet sur ce menu
            with pytest.raises(DigitalRefused) as unknown:
                await cal.check("phone")
            assert unknown.value.reason == "digital_settings_unknown" and "USB MOD Level" in str(unknown.value)
            fake.civ_menus[READ_82] = b"\x01\x28"
            ctrl.link.ptt_cache_ok = False
            with pytest.raises(DigitalRefused) as cache:
                await cal.check("phone")
            assert cache.value.reason == "digital_settings_unknown"
            assert fake.ptt == 0
    run(scenario)


def test_check_only_in_receive_and_never_during_a_calibration(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            _ic7300(fake, ctrl)
            cal = make(ctrl, tail, tmp_path)
            await _calibrated(cal)
            real = ctrl.snapshot
            ctrl.snapshot = lambda event="": type("S", (), {"state": "TX"})()
            try:
                with pytest.raises(Refused) as tx:
                    await cal.check("phone")
            finally:
                ctrl.snapshot = real
            assert tx.value.reason == "tx_active"
            cal.owner = "car"
            cal.task = asyncio.get_running_loop().create_future()          # étalonnage en cours
            try:
                with pytest.raises(Refused) as busy:
                    await cal.check("phone")
            finally:
                cal.task.cancel()
            assert busy.value.reason == "digital_cal_busy" and fake.ptt == 0
    run(scenario)


def test_two_slots_with_alc_lower_the_station_level_by_1_db_and_it_is_kept(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            _ic7300(fake, ctrl)
            cal = make(ctrl, tail, tmp_path)
            await _calibrated(cal)
            cal.alc.sample(0.3)
            first = cal.slot_end()
            assert first["alert"] and not first["trimmed"] and first["level_dbfs"] == -14.0
            cal.alc.sample(0.3)
            second = cal.slot_end()
            assert second["trimmed"] and second["level_dbfs"] == -15.0
            assert cal.store.get(cal.key())["trim_db"] == -1.0 and cal.status()["trim_db"] == -1.0
            assert (await cal.check("phone"))["level_dbfs"] == -15.0
            cal.alc.sample(0.0)
            clean = cal.slot_end()
            assert clean["alert"] is None and clean["level_dbfs"] == -15.0         # jamais de hausse
    run(scenario)


def test_a_level_read_at_another_menu_means_calibrate_again_even_with_the_same_value():
    """Piège de l'étape 602 : la fiche corrigée (00 82 -> 00 81) rend l'ancienne référence sans valeur."""
    old = {**SIG, "mod_level": {"label": "USB MOD Level", "raw": 128, "pct": 50}}          # avant la correction
    changed = check.compare(old, SIG)
    assert changed[0]["kind"] == "station" and check.refusal_of(changed) == "digital_recalibrate"
    other = {**SIG, "mod_level": {**SIG["mod_level"], "menu": "00 82"}}
    assert check.refusal_of(check.compare(other, SIG)) == "digital_recalibrate"
    assert check.stale(old, "00 81") and check.stale(other, "00 81") and not check.stale(SIG, "00 81")
    assert not check.stale({"tx_gain_db": 0.0}, "00 81") and not check.stale(old, None)


def test_hello_says_recalibrate_for_a_calibration_read_at_the_old_menu(tmp_path):
    async def scenario(fake):
        tail = RampTail(fake)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            _ic7300(fake, ctrl)
            cal = make(ctrl, tail, tmp_path)
            await _calibrated(cal)
            entry = cal.store.get(cal.key())
            entry["signature"]["mod_level"].pop("menu")                     # étalonnage de l'étape 598
            cal.store.save(cal.key(), entry)
            status = cal.status()
            assert status["state"] == "recalibrate" and status["changed"][0]["kind"] == "station"
            with pytest.raises(DigitalRefused) as old:
                await cal.check("phone")
            assert old.value.reason == "digital_recalibrate" and fake.ptt == 0
    run(scenario)



def test_the_check_waits_for_the_digital_settings_switch_at_entry(tmp_path):
    """Essai réel du 2026-12-29 : à l'entrée en FT8, contrôle refusé sur un réglage lu juste AVANT la bascule de la
    station ; le contrôle attend désormais la bascule (5 s au plus), puis lit le poste tel quel (fail-safe)."""
    async def scenario(fake):
        tail = RampTail(fake)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            _ic7300(fake, ctrl)
            cal = make(ctrl, tail, tmp_path)
            await _calibrated(cal)
            fake.civ_menus[READ_82] = b"\x01\x53"                              # pas encore bon pendant la bascule
            settling = [True]
            cal.rx_settling = lambda: settling[0]

            async def switch():
                await asyncio.sleep(0.4)
                fake.civ_menus[READ_82] = b"\x01\x28"
                settling[0] = False
            task = asyncio.ensure_future(switch())
            out = await cal.check("phone")                                    # attendu, puis conforme
            assert out["level_dbfs"] == -14.0
            await task
            fake.civ_menus[READ_82] = b"\x01\x53"                              # bascule jamais finie : lu tel quel
            settling[0] = True
            cal.sleep = lambda s: asyncio.sleep(min(s, 0.01))
            with pytest.raises(DigitalRefused) as still:
                await cal.check("phone")
            assert still.value.reason == "digital_settings_changed" and fake.ptt == 0
    run(scenario)


def test_comp_ignored_by_the_rig_in_data_modes_is_neither_checked_nor_switched(tmp_path):
    """IC-7300MK2 : COMP inactif en PKTUSB / PKTLSB / PKTFM (relevé de l'utilisateur, 2026-12-29) : `data_inactive`
    de la fiche ; un étalonnage d'avant (COMP dans sa signature) reste valable."""
    from trxstation.rigsettings import digital as digital_profile
    comp = next(d for d in digital_profile.load(3094) if d.role == "speech_comp")
    assert comp.data_inactive and comp.inactive_in("PKTUSB") and comp.inactive_in("pktfm") and not comp.inactive_in("USB")

    async def scenario(fake):
        tail = RampTail(fake)
        async with station(fake, tail, limits=fast_limits(tot_s=30)) as (ctrl, gate):
            _ic7300(fake, ctrl)
            cal = make(ctrl, tail, tmp_path)
            fake.mode = "PKTUSB"
            fake.funcs["COMP"] = 0
            sig = await cal.signature("PKTUSB")
            assert "comp" not in sig
            cal.store.save(cal.key(), {"level_dbfs": -14.0, "knee_dbfs": -11.0, "power_pct": 50,
                                       "signature": {**sig, "comp": False},          # étalonnage d'avant
                                       "date": "2026-12-28T18:11:43+0000", "account": "phone"})
            fake.funcs["COMP"] = 1                                             # COMP mis à la main : sans effet
            assert (await cal.check("phone"))["level_dbfs"] == -14.0
    run(scenario)
