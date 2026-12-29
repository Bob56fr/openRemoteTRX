# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Étalonnage du niveau d'émission numérique (docs/numerique-etalonnage-cahier-des-charges.md § 5, lot N2).

UNE émission NORMALE de l'opérateur qui l'a demandé (`PttController.send_station_tone` : mêmes refus que toggle,
battements 500 ms / 2 s, TOT, opérateur sur place, bandes vérifiées, micro du client FERMÉ, STOP et toute coupure
l'interrompent net). Jamais lancé par la station d'elle-même.

Déroulé (§ 5.3) :
1. refus d'abord : déjà en cours, poste pas dans son mode numérique, émission en cours, autre réservation ;
2. réglages relevés (signature : niveau du poste `mod_level`, DATA MOD, compresseur, gain de la station, carte son) ;
   un réglage connu de la fiche mais illisible = pas d'étalonnage (en cas de doute, ne pas émettre) ;
3. puissance d'origine relue, puissance mise à 50 % (QN2) et relue ;
4. tonalité de 1 500 Hz par paliers de 1 dB (`digitalcal.ramp`), Po et ALC lues à chaque palier ;
5. retour en réception CONFIRMÉ, puissance d'origine remise et RELUE (aussi après STOP, coupure ou erreur) ;
6. résultat (coude - 3 dB) enregistré SEULEMENT si la rampe est allée à son terme, que le poste est revenu en RX et que
   la puissance d'origine est relue ; sinon rien n'est enregistré.

La progression part vers le client qui a lancé l'étalonnage (messages « digital_calibration ») ; le niveau du poste
(USB MOD Level) n'est JAMAIS écrit pendant l'étalonnage.

« Mettre USB MOD Level à 50 % » (`set_mod_level`, cahier § 5.3 point 7, étape 609) : SEULEMENT sur le bouton exprès d'un
opérateur, en réception confirmée (verrou de l'émission, `PttController.rig_setting`), pour un poste dont l'écriture
du menu est prouvée à l'afficheur (`verified_write`), à la SEULE valeur conseillée (liste fermée de `send_raw`) ;
valeur d'origine relue (deux lectures identiques) et notée au journal, écriture relue ; pas de remise automatique
(réglage de l'opérateur) ; l'étalonnage fait à un autre niveau est effacé (à refaire).

Contrôle avant CHAQUE émission numérique (lot N3, cahier § 6) : `check` relit la signature (rigctld sans cache) et la
compare à l'étalonnage ; pas d'étalonnage, réglage changé ou illisible = REFUS (en cas de doute, ne pas émettre, QN5) ;
lecture seule, en réception seulement. `slot_end` suit l'ALC des créneaux : alerte, puis baisse de 1 dB du niveau de
la station après deux créneaux de suite (QN6), enregistrée avec l'étalonnage.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

from ..config import Config, digital_mode
from ..digitalcal import check as digital_check
from ..digitalcal import ramp
from ..digitalcal.store import CalStore, key_of
from ..errors import codes
from ..errors.emit import emit_event
from ..i18n.text import Text
from ..rigsettings import digital as digital_profile
from ..rigsettings import load as load_remote
from .safety.ptt import Refused

log = logging.getLogger(__name__)
POWER_TOLERANCE = 0.03                   # puissance relue à ± 3 % de la valeur écrite
END_WAIT_S = 10.0                        # retour en réception confirmé attendu au plus
RX_SETTLE_WAIT_S = 5.0                   # contrôle : attente de la bascule des réglages à l'entrée du mode numérique
READ_MARGIN_S = 0.3                      # par palier : lectures de Po et d'ALC qui débordent du palier


class CalAbort(Exception):
    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(detail or reason)
        self.reason, self.detail = reason, detail


class DigitalRefused(Refused):
    """Refus du contrôle avant une émission numérique, avec les réglages qui diffèrent (cahier § 6.1)."""

    def __init__(self, reason: str, detail: str = "", changed: list[dict] | None = None) -> None:
        super().__init__(reason, detail)
        self.changed = list(changed or [])


class DigitalCalibration:
    def __init__(self, ctrl, cfg: Config, store: CalStore, tail, *, steps=ramp.STEPS_DBFS,
                 dwell: float = ramp.DWELL_S, sleep=asyncio.sleep, clock: Callable[[], float] = time.monotonic) -> None:
        self.ctrl, self.cfg, self.store, self.tail = ctrl, cfg, store, tail
        self.steps, self.dwell = tuple(steps), float(dwell)
        self.sleep, self.clock = sleep, clock
        self.settle = min(ramp.SETTLE_S, self.dwell)           # stabilisation avant le premier palier (bancs : court)
        self.owner: str | None = None
        self.task: asyncio.Task | None = None
        self.last: dict = {}                       # dernier message de progression (reprise d'un écran)
        self.last_check: dict = {}                 # dernier contrôle : {key, date, changed} (hello : « recalibrate »)
        self.alc = digital_check.AlcWatch()
        # Bascule des réglages du poste à l'entrée du mode numérique (gateway/digital_rx.py) pas encore finie : le
        # contrôle l'attend (faux refus « COMP vaut ON au lieu de OFF » du 2026-12-29, lu juste avant la bascule)
        self.rx_settling: Callable[[], bool] = lambda: False

    # ------------------------------------------------------------------ état

    @property
    def available(self) -> bool:
        return self.tail is not None and bool(digital_mode(self.cfg))

    @property
    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    def key(self) -> str:
        return key_of(self.cfg.rig.model, self.cfg.audio.playback_device, digital_mode(self.cfg))

    def status(self) -> dict:
        """`hello.digital.calibration` (cahier § 9) : none / ok / recalibrate (dernier contrôle en écart, lot N3)."""
        key = self.key()
        entry = self.store.get(key)
        running = self.owner if self.busy else None
        if entry is None:
            return {"state": "none", "running": running}
        out = {k: entry.get(k) for k in ("level_dbfs", "knee_dbfs", "date", "advice", "power_pct")}
        out["trim_db"] = round(digital_check.level_of(entry) - float(entry["level_dbfs"]), 1)
        level = digital_profile.load_level(self.cfg.rig.model)
        sig = entry.get("signature") if isinstance(entry.get("signature"), dict) else {}
        if level is not None and level.verified_read and digital_check.stale(sig, level.menu):
            old = sig.get("mod_level", {}).get("menu") or "?"
            return {"state": "recalibrate", "running": running, **out,
                    "changed": [{"role": "mod_level", "label": level.label, "value": f"menu {level.menu}",
                                 "expected": f"menu {old}", "kind": "station"}]}
        last = self.last_check
        if last.get("key") == key and last.get("date") == entry.get("date") and last.get("changed"):
            return {"state": "recalibrate", "running": running, **out, "changed": last["changed"]}
        return {"state": "ok", "running": running, **out}

    # ------------------------------------------------------------------ contrôle avant chaque émission (N3)

    def _checked(self, key: str, entry: dict | None, changed: list[dict]) -> None:
        self.last_check = {"key": key, "date": entry.get("date") if entry else None, "changed": changed}

    async def check(self, client_id: str) -> dict:
        """Contrôle avant une prise numérique (cahier § 6.1) : AVANT le PTT, en réception, lecture seule.
        Refus (DigitalRefused) : pas d'étalonnage, réglage changé, réglage illisible. Sinon le niveau à employer,
        l'écart de la station (baisses de 1 dB) et les alertes (puissance au-dessus de celle de l'étalonnage)."""
        if not self.available:
            raise Refused("digital_cal_unavailable")
        if self.busy:
            raise Refused("digital_cal_busy", f"étalonnage en cours ({self.owner})")
        if self.ctrl.snapshot().state != "RX":
            raise Refused("tx_active", "contrôle des réglages en réception seulement")
        await self._wait_rx_settings()
        key = self.key()
        entry = self.store.get(key)
        if entry is None:
            self._checked(key, None, [])
            emit_event(codes.ORT_5052, logger=log, compte=client_id, raison="aucun étalonnage")
            raise DigitalRefused("digital_uncalibrated", "étalonnez d'abord le niveau d'émission numérique")
        if getattr(self.ctrl.link, "ptt_cache_ok", None) is False:
            return self._unknown(client_id, key, entry, "cache de rigctld actif")
        try:
            mode, _ = await self.ctrl.link.client.get_mode()
            sig = await self.signature(mode)
        except CalAbort as exc:
            return self._unknown(client_id, key, entry, exc.detail or exc.reason)
        except Exception as exc:                            # noqa: BLE001 : poste illisible = refus
            return self._unknown(client_id, key, entry, f"mode illisible : {exc}")
        expected = entry.get("signature") if isinstance(entry.get("signature"), dict) else {}
        if "comp" in expected and "comp" not in sig and self._comp_inactive(mode):
            expected = {k: v for k, v in expected.items() if k != "comp"}   # étalonnage d'avant : COMP n'y compte plus
        changed = digital_check.compare(expected, sig)
        self._checked(key, entry, changed)
        if changed:
            reason = digital_check.refusal_of(changed)
            detail = digital_check.describe(changed)
            emit_event(codes.ORT_5052, logger=log, compte=client_id, raison=detail)
            raise DigitalRefused(reason, detail, changed)
        power = await self._level("RFPOWER")
        warnings = []
        if digital_check.power_above(entry, power):
            warnings.append(Text("station.digital_power_above", now=str(round(power * 100)),
                                 pct=str(entry.get("power_pct", 50))))
        level = digital_check.level_of(entry)
        return {"level_dbfs": level, "trim_db": round(level - float(entry["level_dbfs"]), 1),
                "power_pct": None if power is None else round(power * 100), "warnings": warnings}

    def _comp_inactive(self, mode: str | None) -> bool:
        return any(d.role == "speech_comp" and d.inactive_in(mode) for d in digital_profile.load(self.cfg.rig.model))

    async def _wait_rx_settings(self) -> None:
        """Attend (RX_SETTLE_WAIT_S au plus) que la station ait fini de mettre les réglages du poste à leur valeur
        numérique ; au-delà, le contrôle lit le poste tel quel (un réglage resté faux = refus : fail-safe)."""
        end = self.clock() + RX_SETTLE_WAIT_S
        while self._settling() and self.clock() < end:
            await self.sleep(0.1)

    def _settling(self) -> bool:
        try:
            return bool(self.rx_settling())
        except Exception:                                   # noqa: BLE001 : jamais une gêne pour le contrôle
            return False

    def _unknown(self, client_id: str, key: str, entry: dict, what: str) -> dict:
        self._checked(key, entry, [])
        emit_event(codes.ORT_5052, logger=log, compte=client_id, raison=f"réglage illisible : {what}")
        raise DigitalRefused("digital_settings_unknown", what)

    def slot_end(self) -> dict:
        """Fin d'un créneau d'émission numérique (ALC lue par `self.alc.sample` pendant l'émission, § 6.3) :
        {alert, trimmed, level_dbfs, alc}. Alerte seule ; deux créneaux de suite = niveau de la station baissé de
        1 dB pour les suivants, enregistré (jamais de hausse automatique, jamais de coupure)."""
        verdict = self.alc.end()
        out: dict = {"alert": None, "trimmed": False, "level_dbfs": None, "alc": verdict.alc_max}
        key = self.key()
        entry = self.store.get(key)
        if entry is None:
            return out
        level = digital_check.level_of(entry)
        if verdict.alert:
            emit_event(codes.ORT_5053, logger=log, alc=f"{verdict.alc_max:.2f}", niveau=f"{level:.0f}")
            out["alert"] = Text("station.digital_alc", alc=f"{verdict.alc_max:.2f}")
        if verdict.trim and level > digital_check.LEVEL_FLOOR:
            new = max(digital_check.LEVEL_FLOOR, level - digital_check.TRIM_STEP_DB)
            entry = {**entry, "trim_db": round(new - float(entry["level_dbfs"]), 1)}
            try:
                self.store.save(key, entry)
            except OSError as exc:
                emit_event(codes.ORT_1008, logger=log, fonction="étalonnage numérique", erreur=str(exc),
                           effet="baisse du niveau non enregistrée")
            emit_event(codes.ORT_5054, logger=log, avant=f"{level:.0f}", apres=f"{new:.0f}")
            out["trimmed"], level = True, new
            out["alert"] = Text("station.digital_trimmed", level=f"{new:.0f}")
        out["level_dbfs"] = level
        return out

    def bound_s(self) -> float:
        return (len(self.steps) + ramp.FIRST_RETRIES) * (self.dwell + READ_MARGIN_S) + self.settle + 3.0

    # ------------------------------------------------------------------ lancement

    async def start(self, client_id: str, send: Callable[[dict], None]) -> dict:
        """Refus (Refused) si impossible, rien n'est touché ; sinon l'étalonnage part en tâche de fond."""
        if not self.available:
            raise Refused("digital_cal_unavailable")
        if self.busy:
            raise Refused("digital_cal_busy", f"étalonnage en cours ({self.owner})")
        if self.ctrl.snapshot().state != "RX":
            raise Refused("tx_active", "étalonnage possible seulement en réception")
        if self.ctrl.reserved_by is not None:
            raise Refused("swr_busy")
        if self.bound_s() + 1.0 > self.ctrl.limits.tot_s:
            raise Refused("digital_cal_too_long", f"{self.bound_s():.0f} s pour un TOT de {self.ctrl.limits.tot_s:.0f} s")
        wanted = digital_mode(self.cfg)
        try:
            mode, _ = await self.ctrl.link.client.get_mode()
        except Exception as exc:                            # noqa: BLE001 : poste illisible = refus
            raise Refused("cat_error", f"mode illisible : {exc}") from exc
        if mode != wanted:
            raise Refused("digital_cal_mode", f"{mode} au lieu de {wanted}")
        self.owner = client_id
        self.ctrl.reserve(client_id, "digital_cal_busy", "étalonnage numérique en cours")
        self.last = {}
        self.task = asyncio.get_running_loop().create_task(self._run(client_id, send))
        return {"steps": len(self.steps), "dwell_s": self.dwell, "tone_hz": ramp.TONE_HZ, "power_pct": ramp.POWER_PCT,
                "max_s": round(self.bound_s(), 1)}

    # ------------------------------------------------------------------ lectures

    async def _level(self, name: str) -> float | None:
        try:
            return float(await self.ctrl.link.client.get_level(name))
        except Exception:                                   # noqa: BLE001 : illisible
            return None

    async def _raw_twice(self, command: str, parse) -> int | None:
        """Deux lectures identiques, sinon None (comme gateway/rig_settings.py)."""
        found = []
        for _ in range(2):
            try:
                text = await self.ctrl.link.client.send_raw(command)
            except Exception:                               # noqa: BLE001
                return None
            value = parse(text)
            if value is None:
                return None
            found.append(value)
        return found[0] if found[0] == found[1] else None

    async def signature(self, mode: str | None) -> dict:
        """Réglages d'émission dont dépend l'étalonnage (cahier § 5.4). CalAbort si un réglage CONNU est illisible."""
        model = self.cfg.rig.model
        sig: dict = {"tx_gain_db": self.cfg.audio.tx_gain_db, "device": self.cfg.audio.playback_device}
        level = digital_profile.load_level(model)
        command = digital_profile.level_read_command(model)
        if level is not None and command is not None:
            raw = await self._raw_twice(command, lambda text: digital_profile.parse_level_reply(model, text))
            if raw is None:
                raise CalAbort("cal_settings_unknown", level.label)
            sig["mod_level"] = {"label": level.label, "raw": raw, "pct": level.percent(raw), "menu": level.menu}
        known = load_remote(model)
        for s in known.settings:
            if s.role != "modulation_source" or not s.verified_read or not s.applies_to(mode):
                continue
            codec = known.codec

            def parse(text: str, s=s, codec=codec) -> int | None:
                value = codec.parse_read(known.address, s, text)
                return value if value in s.values else None
            value = await self._raw_twice(codec.read_command(known.address, s), parse)
            if value is None:
                raise CalAbort("cal_settings_unknown", s.label)
            sig["data_mod"] = {"label": s.label, "value": value, "name": s.name_of(value)}
        comp = [d for d in digital_profile.load(model) if d.role == "speech_comp" and d.verified_read
                and not d.inactive_in(mode)]                # ignoré par le poste dans ce mode : hors signature
        if comp:
            try:
                sig["comp"] = bool(await self.ctrl.link.client.get_func(comp[0].func))
            except Exception as exc:                        # noqa: BLE001
                raise CalAbort("cal_settings_unknown", comp[0].func) from exc
        return sig

    # ------------------------------------------------------------------ niveau du poste à 50 % (§ 5.3, point 7)

    def mod_level_info(self) -> dict | None:
        """hello.digital.mod_level : {label, path, advised_pct, writable} ; None sans niveau lu prouvé dans la fiche."""
        level = digital_profile.load_level(self.cfg.rig.model)
        if level is None or not level.verified_read:
            return None
        return {"label": level.label, "path": level.path, "advised_pct": level.advised_pct,
                "writable": digital_profile.level_write_command(self.cfg.rig.model) is not None}

    async def set_mod_level(self, client_id: str) -> dict:
        """Niveau du poste mis à la valeur conseillée (50 %) sur demande EXPRESSE de l'opérateur. Refused : pas de
        niveau écrivable (`digital_mod_level_manual` : marche à suivre au poste), étalonnage en cours, émission en
        cours, poste éteint ou muet, niveau illisible, écriture refusée ou relue fausse (`digital_mod_level_failed`)."""
        model = self.cfg.rig.model
        level = digital_profile.load_level(model)
        read = digital_profile.level_read_command(model)
        write = digital_profile.level_write_command(model)
        if not self.available:
            raise Refused("digital_cal_unavailable")
        if level is None or read is None or write is None:
            raise Refused("digital_mod_level_manual", level.path if level is not None else "")
        if self.busy:
            raise Refused("digital_cal_busy", f"étalonnage en cours ({self.owner})")
        target = level.advised_raw

        def parse(text: str) -> int | None:
            return digital_profile.parse_level_reply(model, text)
        async with self.ctrl.rig_setting():                 # verrou de l'émission ; Refused tx_active / rig_off
            if self.busy:
                raise Refused("digital_cal_busy", f"étalonnage en cours ({self.owner})")
            before = await self._raw_twice(read, parse)
            if before is None:
                raise Refused("cat_error", f"{level.label} illisible")
            if before != target:
                try:
                    reply = await self.ctrl.link.client.send_raw(write)
                except Exception as exc:                    # noqa: BLE001 : délai, liaison
                    emit_event(codes.ORT_5047, logger=log, reglage=level.label, detail=str(exc) or type(exc).__name__)
                    raise Refused("digital_mod_level_failed", level.label) from exc
                if digital_profile.parse_level_ack(model, reply) is False:
                    emit_event(codes.ORT_5047, logger=log, reglage=level.label, detail="refusé par le poste")
                    raise Refused("digital_mod_level_failed", level.label)
                after = await self._raw_twice(read, parse)
                if after != target:
                    shown = f"{level.percent(after)} %" if after is not None else "illisible"
                    emit_event(codes.ORT_5047, logger=log, reglage=level.label, detail=f"relu {shown}")
                    raise Refused("digital_mod_level_failed", level.label)
        changed = before != target
        if changed:
            self.last_check = {}                            # contrôle fait avant l'écriture : caduc (essai du 2026-12-29)
            emit_event(codes.ORT_4019, logger=log, compte=client_id,
                       action=(f"{level.label} mis à {level.percent(target)} % (valeur d'origine "
                               f"{level.percent(before)} %, brute {before})"))
            key = self.key()
            entry = self.store.get(key)
            sig = entry.get("signature") if isinstance(entry, dict) and isinstance(entry.get("signature"), dict) else {}
            if entry is not None and (sig.get("mod_level") or {}).get("raw") != target:
                try:
                    self.store.clear(key)                  # étalonné à un autre niveau : à refaire
                    emit_event(codes.ORT_4019, logger=log, compte=client_id,
                               action=f"étalonnage numérique effacé ({level.label} changé) : à refaire")
                except OSError as exc:
                    emit_event(codes.ORT_1008, logger=log, fonction="étalonnage numérique", erreur=str(exc),
                               effet="ancien étalonnage pas effacé (refusé au contrôle : à refaire)")
        return {"label": level.label, "before_pct": level.percent(before), "after_pct": level.percent(target),
                "changed": changed, "calibration": self.status()}

    # ------------------------------------------------------------------ déroulé

    async def _run(self, client_id: str, send: Callable[[dict], None]) -> None:
        ctrl, tail = self.ctrl, self.tail
        samples: list[ramp.Sample] = []
        saved_power: float | None = None
        power_changed = False
        finished = asyncio.Event()
        ended = asyncio.Event()
        reason, detail, result, sig = "", "", None, {}

        def progress(state: str, **extra) -> None:
            message = {"type": "digital_calibration", "state": state, "power_pct": ramp.POWER_PCT,
                       "max_power_w": self.cfg.rig.max_power_w,
                       "steps": [{"dbfs": s.dbfs, "po": s.po, "alc": s.alc} for s in samples], **extra}
            self.last = message
            try:
                send(message)
            except Exception:                               # noqa: BLE001 : client parti, l'étalonnage finit seul
                pass

        async def sequence() -> None:
            loop = asyncio.get_running_loop()
            tail.arm()
            try:
                await self.sleep(self.settle)                       # poste stabilisé avant le premier palier
                retries = ramp.FIRST_RETRIES
                i = 0
                while i < len(self.steps):
                    lvl = self.steps[i]
                    play = loop.create_task(tail.play_tone(ramp.TONE_HZ, lvl, self.dwell))
                    try:
                        await self.sleep(self.dwell * ramp.READ_AT)
                        po, alc = await self._level("RFPOWER_METER"), await self._level("ALC")
                        await play
                    finally:
                        if not play.done():
                            play.cancel()
                    sample = ramp.Sample(lvl, po, alc)
                    if i == 0 and retries > 0 and ramp.first_suspect(sample):
                        retries -= 1                                # premier palier douteux : refait une fois
                        continue
                    samples.append(sample)
                    progress("ramp", step=i)
                    if ramp.stop_here(samples):
                        break
                    i += 1
                finished.set()
            finally:
                ended.set()

        try:
            progress("preparing")
            epoch = ctrl.epoch
            mode, _ = await ctrl.link.client.get_mode()
            sig = await self.signature(mode)
            saved_power = await self._level("RFPOWER")
            if saved_power is None:
                raise CalAbort("cal_power_unknown")
            target = ramp.POWER_PCT / 100
            caps = ctrl.link.capabilities
            if caps is not None and caps.level_ranges.get("RFPOWER"):
                target = max(target, float(caps.level_ranges["RFPOWER"][0]))
            if ctrl.epoch != epoch:
                raise CalAbort("cut", ctrl.last_cut_request or "coupure")
            power_changed = True
            await ctrl.set_power_exact(round(target, 3))
            now = await self._level("RFPOWER")
            if now is None or abs(now - target) > POWER_TOLERANCE:
                raise CalAbort("cal_power_unknown", f"puissance relue {now} au lieu de {target}")
            emit_event(codes.ORT_4019, logger=log, compte=client_id,
                       action=f"étalonnage numérique : émission d'une tonalité par paliers à {ramp.POWER_PCT} %")
            await ctrl.send_station_tone(client_id, sequence, self.bound_s())
            try:
                await asyncio.wait_for(ended.wait(), self.bound_s() + 2.0)
            except asyncio.TimeoutError:
                pass
            if not finished.is_set():
                raise CalAbort("cut", ctrl.last_cut_request or "coupure")
        except CalAbort as exc:
            reason, detail = exc.reason, exc.detail
        except Refused as exc:
            reason, detail = exc.reason, str(exc)
        except asyncio.CancelledError:
            reason = "cut"
            raise
        except Exception as exc:                            # noqa: BLE001
            emit_event(codes.ORT_5050, logger=log, trace=True, raison=f"erreur inattendue : {exc}")
            reason, detail = "digital_cal_failed", str(exc)
        finally:
            await self._finish(client_id, samples, sig, saved_power, power_changed, reason, detail, progress,
                               finished.is_set())

    async def _rx_confirmed(self) -> bool:
        deadline = self.clock() + END_WAIT_S
        while self.clock() < deadline:
            if self.ctrl.snapshot().state == "RX" and self.ctrl.rx_settled:
                return True
            await self.sleep(0.05)
        return False

    async def _finish(self, client_id, samples, sig, saved_power, power_changed, reason, detail, progress,
                      finished) -> None:
        ctrl = self.ctrl
        restored = None
        try:
            if ctrl.snapshot().state != "RX":
                await ctrl.force_rx("digital_cal_end", by=client_id)
            rx = await self._rx_confirmed()
            if not rx:
                await ctrl.force_rx("digital_cal_end", by=client_id)
                rx = await self._rx_confirmed()
            if power_changed and saved_power is not None:
                progress("restoring")
                if rx:
                    try:
                        await ctrl.set_power_exact(round(saved_power, 3))
                    except Exception as exc:                # noqa: BLE001
                        detail = detail or str(exc)
                    restored = await self._level("RFPOWER")
                if restored is None or abs(restored - saved_power) > POWER_TOLERANCE:
                    emit_event(codes.ORT_5051, logger=log, attendue=f"{round(saved_power * 100)} %",
                               relue="?" if restored is None else f"{round(restored * 100)} %")
                    if not reason:
                        reason = "cal_power_not_restored"
            elif not rx and not reason:
                reason = "digital_cal_failed"
        except Exception as exc:                            # noqa: BLE001
            emit_event(codes.ORT_5050, logger=log, trace=True, raison=f"remise en état impossible : {exc}")
            reason = reason or "digital_cal_failed"
        finally:
            ctrl.release_reservation(client_id)
            self.owner = None
        outcome = None
        if not reason:
            outcome = ramp.decide(samples, self.steps)
            if outcome.ok:
                entry = {"level_dbfs": outcome.level_dbfs, "knee_dbfs": outcome.knee_dbfs, "po_knee": outcome.po_knee,
                         "advice": outcome.advice, "power_pct": ramp.POWER_PCT, "tone_hz": ramp.TONE_HZ,
                         "signature": sig, "steps": [[s.dbfs, s.po, s.alc] for s in samples],
                         "date": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "account": client_id}
                try:
                    self.store.save(self.key(), entry)
                except OSError as exc:
                    emit_event(codes.ORT_1008, logger=log, fonction="étalonnage numérique", erreur=str(exc),
                               effet="étalonnage non enregistré")
                    reason = "digital_cal_storage"
            else:
                reason = outcome.reason
        if not reason:
            emit_event(codes.ORT_5049, logger=log, niveau=outcome.level_dbfs, coude=outcome.knee_dbfs,
                       avis=outcome.advice or "aucun")
            state = "done"
        else:
            emit_event(codes.ORT_5050, logger=log, raison=f"{reason} {detail}".strip())
            state = "cut" if reason == "cut" else "failed"
        level = digital_profile.load_level(self.cfg.rig.model)
        progress(state, reason=reason, detail=detail,
                 result=outcome.to_dict() if outcome is not None else None,
                 mod_level=sig.get("mod_level") if isinstance(sig, dict) else None,
                 mod_level_path=level.path if level is not None else "",
                 mod_level_advised=level.advised_pct if level is not None else None,
                 calibration=self.status())
