# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Lot N1 des modes numériques (docs/numerique-etalonnage-cahier-des-charges.md § 4 et § 7) : profil
`[digital_profile]` des fiches, réglages de réception mis à l'entrée du mode numérique et remis à la sortie, sur le
faux rigctld (modèle factice ; aucun matériel)."""
import json
import tomllib

import pytest

from test_safety import run, station, until
from trxstation.gateway.cat.client import WRITABLE_FUNCS
from trxstation.gateway.digital_rx import FILE_NAME, DigitalRxSettings
from trxstation.rigsettings import MODELS
from trxstation.rigsettings import digital as profile

PROFILE = profile.parse({
    "rx_nr": {"func": "NR", "digital": False, "verified_read": True, "verified_write": True, "validated": "2026-12-28"},
    "rx_nb": {"func": "NB", "digital": False, "verified_read": True, "verified_write": True, "validated": "2026-12-28"},
    "rx_anf": {"func": "ANF", "digital": False, "verified_read": True, "verified_write": True, "validated": "2026-12-28"},
    "speech_comp": {"func": "COMP", "digital": False, "verified_read": True, "verified_write": False},
})


# --------------------------------------------------------------------------- fiches

def test_shipped_profiles_are_valid_and_only_name_writable_functions():
    found = profile.all_models()
    assert 3094 in found                                     # IC-7300MK2 qualifié (2026-12-28)
    assert set(profile.FUNCS) <= set(WRITABLE_FUNCS)
    for model, settings in found.items():
        for s in settings:
            assert s.func in profile.FUNCS and s.role in profile.ROLES, (model, s)
    ic = {s.role: s for s in found[3094]}
    assert set(ic) == {"rx_nr", "rx_nb", "rx_anf", "speech_comp"} and all(s.writable for s in ic.values())


def test_rigspec_loader_ignores_the_section():
    from trxstation import rigspec
    assert rigspec.load(3094).digital.mode == "PKTUSB"
    assert "digital_profile" in tomllib.loads((MODELS / "3094.toml").read_text(encoding="utf-8"))


@pytest.mark.parametrize("bad", [
    {"rx_agc": {"func": "NR", "digital": False}},                                   # rôle inconnu
    {"rx_nr": {"func": "TUNER", "digital": False}},                                 # fonction hors liste (accord !)
    {"rx_nr": {"func": "NR", "digital": "off"}},
    {"rx_nr": {"func": "NR", "digital": False, "verified_write": True}},           # écriture sans lecture
    {"rx_nr": {"func": "NR", "digital": False, "verified_read": True, "verified_write": True}},   # sans date
    {"rx_nr": {"func": "NR", "digital": False, "other": 1}},
    {"rx_nr": {"func": "NR", "digital": False}, "rx_nb": {"func": "NR", "digital": False}},
])
def test_invalid_profiles_are_refused(bad):
    with pytest.raises(profile.DigitalProfileError):
        profile.parse(bad)


def test_settings_are_validated():
    from trxstation.config import Digital, Rig, _digital_problems
    assert _digital_problems(Digital(), Rig()) == []
    assert _digital_problems(Digital(rx_settings="ask"), Rig())                      # pas encore proposé
    assert _digital_problems(Digital(keep_nb="yes"), Rig())


# --------------------------------------------------------------------------- entrée et sortie (modèle factice)

def _manager(link, ctrl, tmp_path, state, **kw):
    rx = DigitalRxSettings(1, kw.pop("mode", "auto"), kw.pop("keep_nb", False), link, ctrl, tmp_path,
                           active=lambda: state["active"], operators=lambda: state["operators"])
    rx.settings = PROFILE
    rx.saved = rx._load()
    return rx


def test_settings_are_set_on_entry_and_restored_on_exit(tmp_path):
    async def scenario(fake):
        async with station(fake) as (ctrl, link, gate):
            fake.funcs.update(NR=1, NB=1, ANF=1, COMP=1)
            state = {"active": False, "operators": 1}
            rx = _manager(link, ctrl, tmp_path, state)
            await rx.step()
            assert fake.funcs["NR"] == 1 and not rx.entered                 # pas en numérique : rien
            state["active"] = True
            await rx.step()
            assert rx.entered and (fake.funcs["NR"], fake.funcs["NB"], fake.funcs["ANF"]) == (0, 0, 0)
            assert fake.funcs["COMP"] == 1                                     # écriture non prouvée : jamais touché
            saved = json.loads((tmp_path / FILE_NAME).read_text(encoding="utf-8"))
            assert set(saved) == {"rx_nr", "rx_nb", "rx_anf"} and saved["rx_nr"]["origin"] is True
            state["active"] = False                                            # mode de phonie choisi
            await rx.step()
            assert (fake.funcs["NR"], fake.funcs["NB"], fake.funcs["ANF"]) == (1, 1, 1)
            assert not rx.entered and not rx.saved and not (tmp_path / FILE_NAME).exists()
    run(scenario)


def test_keep_nb_and_never_leave_the_rig_alone(tmp_path):
    async def scenario(fake):
        async with station(fake) as (ctrl, link, gate):
            fake.funcs.update(NR=1, NB=1)
            state = {"active": True, "operators": 1}
            rx = _manager(link, ctrl, tmp_path, state, keep_nb=True)
            await rx.step()
            assert fake.funcs["NR"] == 0 and fake.funcs["NB"] == 1             # parasite local : NB gardé (QN7)
            never = _manager(link, ctrl, tmp_path / "n", state, mode="never")
            fake.funcs["ANF"] = 1
            await never.step()
            assert fake.funcs["ANF"] == 1 and never.targets() == ()
    run(scenario)


def test_nothing_is_written_during_a_transmission_and_it_is_retried(tmp_path):
    async def scenario(fake):
        async with station(fake) as (ctrl, link, gate):
            fake.funcs.update(NR=1)
            state = {"active": True, "operators": 1}
            rx = _manager(link, ctrl, tmp_path, state)
            await ctrl.toggle("phone")
            await until(lambda: fake.ptt)
            assert await rx.enter() is False
            assert fake.funcs["NR"] == 1 and fake.ptt                          # émission jamais touchée
            await ctrl.force_rx("stop", by="phone")
            await until(lambda: not fake.ptt and ctrl.snapshot().state == "RX")
            assert await rx.enter() is True and fake.funcs["NR"] == 0
    run(scenario)


def test_a_setting_changed_at_the_rig_is_left_alone(tmp_path):
    async def scenario(fake):
        async with station(fake) as (ctrl, link, gate):
            fake.funcs.update(NR=1, ANF=1)
            state = {"active": True, "operators": 1}
            rx = _manager(link, ctrl, tmp_path, state)
            await rx.step()
            fake.funcs["NR"] = 1                                               # l'opérateur remet NR pendant le FT8
            state["active"] = False
            await rx.step()
            assert fake.funcs["NR"] == 1 and fake.funcs["ANF"] == 1 and not rx.saved
    run(scenario)


def test_restore_after_a_crash_and_when_the_last_operator_leaves(tmp_path):
    async def scenario(fake):
        async with station(fake) as (ctrl, link, gate):
            fake.funcs.update(NR=1, NB=1)
            state = {"active": True, "operators": 1}
            rx = _manager(link, ctrl, tmp_path, state)
            await rx.step()
            assert fake.funcs["NR"] == 0
            # plantage : nouvelle passerelle, même dossier d'état, plus personne en numérique
            state.update(active=False, operators=0)
            again = _manager(link, ctrl, tmp_path, state)
            assert set(again.saved) == {"rx_nr", "rx_nb"} and not again.entered
            await again.step()
            assert fake.funcs["NR"] == 1 and fake.funcs["NB"] == 1 and not again.saved
            # départ du dernier opérateur pendant le mode numérique
            state.update(active=True, operators=1)
            await again.step()
            assert fake.funcs["NR"] == 0
            state["operators"] = 0
            await again.step()
            assert fake.funcs["NR"] == 1 and not again.entered
    run(scenario)


def test_an_unreadable_rig_writes_nothing(tmp_path):
    async def scenario(fake):
        async with station(fake) as (ctrl, link, gate):
            fake.funcs.update(NR=1)
            state = {"active": True, "operators": 1}
            rx = _manager(link, ctrl, tmp_path, state)

            async def broken(name):
                raise OSError("délai")
            link.client.get_func = broken
            assert await rx.enter() is True and fake.funcs["NR"] == 1 and not rx.saved
    run(scenario)


def test_a_corrupt_state_file_is_ignored(tmp_path):
    (tmp_path / FILE_NAME).write_text("{pas du json", encoding="utf-8")
    rx = DigitalRxSettings(1, "auto", False, None, None, tmp_path, active=lambda: False, operators=lambda: 0)
    assert rx.saved == {}


# --------------------------------------------------------------------------- relevé du filtre et de l'AGC (lot N1, 2e partie)

def test_filter_and_agc_are_read_on_entry_never_written(tmp_path):
    async def scenario(fake):
        async with station(fake) as (ctrl, link, gate):
            fake.passband, fake.levels["AGC"] = 2400, 3
            state = {"active": True, "operators": 1}
            rx = _manager(link, ctrl, tmp_path, state, mode="never")          # aucune écriture permise
            await rx.step()
            assert rx.entered and rx.observed == {"filter_hz": 2400, "narrow": True, "agc": "SLOW",
                                                  "mode": fake.mode}
            assert rx.summary()["observed"]["narrow"] is True
            assert fake.passband == 2400 and fake.levels["AGC"] == 3               # rien d'écrit
            state["active"] = False
            await rx.step()
            assert not rx.entered and rx.observed == {}                            # sortie : relevé oublié
            fake.passband = 3600
            state["active"] = True
            await rx.step()
            assert rx.observed["filter_hz"] == 3600 and rx.observed["narrow"] is False
    run(scenario)


def test_narrow_filter_raises_ort_5048(tmp_path, monkeypatch):
    from trxstation.gateway import digital_rx
    seen = []
    monkeypatch.setattr(digital_rx, "emit_event", lambda code, **kw: seen.append((code, kw)))

    async def scenario(fake):
        async with station(fake) as (ctrl, link, gate):
            fake.passband = 1200
            rx = _manager(link, ctrl, tmp_path, {"active": True, "operators": 1}, mode="never")
            await rx.step()
    run(scenario)
    from trxstation.errors import codes
    assert [kw["largeur"] for code, kw in seen if code == codes.ORT_5048] == [1200]


def test_status_carries_the_digital_block(tmp_path):
    from trxstation.status import GatewayStatus, read_status, write_status
    path = tmp_path / "s.json"
    block = {"mode": "auto", "observed": {"filter_hz": 3600, "narrow": False, "agc": "MEDIUM", "mode": "PKTUSB"}}
    write_status(path, GatewayStatus(pid=1, seq=1, written_at=0.0, ptt={"state": "rx"}, rig={}, digital_rx=block))
    assert read_status(path).digital_rx == block


def test_settling_is_true_only_between_the_entry_request_and_the_switch(tmp_path):
    """Le contrôle avant émission attend la bascule d'entrée (faux refus « COMP vaut ON » du 2026-12-29)."""
    async def scenario(fake):
        async with station(fake) as (ctrl, link, gate):
            fake.funcs.update(NR=1, NB=1, ANF=1, COMP=1)
            state = {"active": False, "operators": 1}
            rx = _manager(link, ctrl, tmp_path, state)
            assert not rx.settling()                                       # pas en mode numérique
            state["active"] = True
            assert rx.settling()                                           # demandé, pas encore basculé
            await rx.step()
            assert rx.entered and not rx.settling() and fake.funcs["NR"] == 0
            never = _manager(link, ctrl, tmp_path, state, mode="never")
            assert not never.settling()                                    # rien à basculer : rien à attendre
    run(scenario)


def test_a_setting_ignored_in_data_modes_is_never_switched_even_before_the_mode_change(tmp_path):
    """Essai du 2026-12-29 : « COMP = OFF » écrit à l'entrée en FT8, l'état suivi montrant encore USB : la bascule
    raisonne sur le mode numérique CIBLE (PKTUSB)."""
    inactive = profile.parse({
        "rx_nr": {"func": "NR", "digital": False, "verified_read": True, "verified_write": True, "validated": "2026-12-28"},
        "speech_comp": {"func": "COMP", "digital": False, "verified_read": True, "verified_write": True,
                        "validated": "2026-12-28", "data_inactive": True},
    })

    async def scenario(fake):
        async with station(fake) as (ctrl, link, gate):
            fake.funcs.update(NR=1, COMP=1)
            fake.mode = "USB"                                              # pas encore passé en PKTUSB
            state = {"active": True, "operators": 1}
            rx = DigitalRxSettings(1, "auto", False, link, ctrl, tmp_path, active=lambda: state["active"],
                                   operators=lambda: state["operators"], data_mode="PKTUSB")
            rx.settings = inactive
            rx.saved = rx._load()
            assert [s.role for s in rx.targets()] == ["rx_nr"]
            assert await rx.enter() is True
            assert fake.funcs["NR"] == 0 and fake.funcs["COMP"] == 1 and "speech_comp" not in rx.saved
    run(scenario)
