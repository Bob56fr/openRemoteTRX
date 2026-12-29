# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Réglages de réception du poste en mode numérique (docs/numerique-etalonnage-cahier-des-charges.md § 7, lot N1) :
quand un opérateur entre en FT8 ou en SSTV, NR, NB, ANF et le compresseur sont mis à leur valeur numérique (profil
`[digital_profile]` de la fiche du poste, `trxstation/rigsettings/digital.py`) ; ils sont remis à la sortie (mode de
phonie choisi, mode numérique quitté, départ du dernier opérateur, arrêt de la station, démarrage après un plantage).

Mêmes règles que la bascule des réglages pour le distant (`gateway/rig_settings.py`) :
  * seulement les fonctions du profil dont la lecture ET l'écriture sont prouvées (`verified_read`, `verified_write`),
    par `PttController.set_function` (liste fermée de rigctld, verrou de l'émission, refus hors réception confirmée) ;
  * valeur d'origine ÉCRITE SUR DISQUE (`reglages-numerique.json`) avant toute écriture ;
  * lecture « à coup sûr » (deux lectures identiques), sinon rien n'est écrit ;
  * réglage changé au poste entre-temps : laissé tel quel à la sortie ;
  * aucun effet sur l'émission : un échec ne refuse jamais l'entrée dans le mode numérique (avis au journal seul).
  * `[digital] keep_nb` : NB jamais touché (parasite local proche, décision QN7).

Relevé à chaque entrée (lot N1, seconde partie), LECTURE seule, même sans profil : largeur du filtre de réception
(`rx_filter` : avis ORT-5048 sous `NARROW_HZ` ; jamais écrite, piège Icom de `set_mode`, l'opérateur l'élargit au poste)
et AGC (montrée, jamais touchée : QN7) ; publiés dans l'état de la passerelle (`digital_rx`, menu 5.8).
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Callable

from ..errors import codes
from ..errors.emit import emit_event
from ..rigsettings import digital as profile
from .safety.ptt import Refused

log = logging.getLogger(__name__)

FILE_NAME = "reglages-numerique.json"
TICK_S = 1.0                         # comparaison de l'état voulu (sans lecture du poste)
RETRY_S = 10.0                       # échec (émission en cours, poste muet) : nouvel essai
NARROW_HZ = 2800                     # filtre plus étroit = avis (FT8 sur 3 kHz de fenêtre)
AGC_NAMES = {0: "OFF", 1: "SUPERFAST", 2: "FAST", 3: "SLOW", 4: "USER", 5: "MEDIUM", 6: "AUTO"}   # Hamlib enum agc_level_e
REASONS = {"startup": "démarrage de la station", "last_operator": "départ du dernier opérateur",
           "mode_left": "mode numérique quitté", "station_stop": "arrêt de la station", "power_off": "extinction du poste"}


class DigitalRxSettings:
    def __init__(self, model: int, mode: str, keep_nb: bool, link, ctrl, state_dir: str | Path, *,
                 active: Callable[[], bool], operators: Callable[[], int], clock=None, data_mode: str = ""):
        self.settings = profile.load(model)
        self.mode = mode if mode in ("never", "auto") else "never"
        self.keep_nb = keep_nb is True
        self.link, self.ctrl = link, ctrl
        self.active, self.operators = active, operators
        self.path = Path(state_dir) / FILE_NAME
        self.saved: dict[str, dict] = self._load()          # rôle -> {"func", "origin", "written"}
        self.entered = False
        self._clock = clock or (lambda: asyncio.get_running_loop().time())
        self._retry_at = 0.0
        self.observed: dict = {}                            # dernier relevé à l'entrée : filtre, AGC (lecture seule)
        # mode numérique CIBLE du poste (PKTUSB…) : un réglage `data_inactive` n'y est jamais basculé, même si l'état
        # suivi montre encore le mode d'avant (COMP écrit à tort à l'entrée en FT8, essai du 2026-12-29)
        self.data_mode = data_mode or ""

    # ------------------------------------------------------------------ état

    def targets(self) -> tuple[profile.DigitalSetting, ...]:
        """Réglages que la station a le droit de mettre en numérique."""
        if self.mode != "auto":
            return ()
        mode = self.data_mode or getattr(getattr(self.link, "state", None), "mode", None)
        return tuple(s for s in self.settings if s.writable and not (self.keep_nb and s.role == "rx_nb")
                     and not s.inactive_in(mode))           # ignoré par le poste dans ce mode : jamais écrit

    def settling(self) -> bool:
        """Entrée du mode numérique demandée mais réglages pas encore mis (le contrôle avant émission l'attend)."""
        if self.entered or not self.targets():
            return False
        try:
            return bool(self.active()) and self.operators() > 0
        except Exception:                                  # noqa: BLE001
            return False

    def summary(self) -> dict:
        return {"mode": self.mode, "keep_nb": self.keep_nb, "entered": self.entered,
                "roles": [s.role for s in self.targets()], "pending": sorted(self.saved), "observed": self.observed}

    def _load(self) -> dict[str, dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            emit_event(codes.ORT_4018, logger=log, erreur=f"{self.path.name} illisible : ignoré")
            return {}
        out = {}
        known = {s.role: s for s in self.settings}
        for role, entry in (data.items() if isinstance(data, dict) else ()):
            s = known.get(role)
            if (s is not None and isinstance(entry, dict) and entry.get("func") == s.func
                    and isinstance(entry.get("origin"), bool) and isinstance(entry.get("written"), bool)):
                out[role] = {"func": s.func, "origin": entry["origin"], "written": entry["written"]}
        return out

    def _save(self) -> None:
        if not self.saved:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
            return
        tmp = self.path.with_suffix(".tmp")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(self.saved, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    # ------------------------------------------------------------------ poste

    async def _rig_answers(self) -> bool:
        if not self.link.state.connected or self.link.state.power == "off":
            return False
        try:
            await self.link.client.get_frequency()
        except Exception:                                  # noqa: BLE001 : poste muet
            return False
        return True

    async def _read(self, func: str) -> bool | None:
        """Deux lectures identiques, sinon None. Jamais d'exception."""
        found = []
        for _ in range(2):
            try:
                found.append(bool(await self.link.client.get_func(func)))
            except Exception:                              # noqa: BLE001 : refus, délai, liaison
                return None
        return found[0] if found[0] == found[1] else None

    async def _write(self, func: str, value: bool) -> bool:
        """Écrit (sous le verrou de l'émission, RX confirmé) puis relit ; True si la valeur relue est la bonne.
        Refused (émission en cours) remonte à l'appelant."""
        try:
            await self.ctrl.set_function(func, value)
        except Refused:
            raise
        except Exception as exc:                           # noqa: BLE001
            emit_event(codes.ORT_5047, logger=log, reglage=func, detail=str(exc) or type(exc).__name__)
            return False
        readback = await self._read(func)
        if readback is not value:
            emit_event(codes.ORT_5047, logger=log, reglage=func, detail=f"relu {readback}")
            return False
        return True

    async def observe(self) -> dict:
        """Filtre et AGC relevés à l'entrée (lecture seule ; jamais d'exception). Avis ORT-5048 si le filtre est
        plus étroit que `NARROW_HZ`."""
        st = self.link.state
        mode, width = st.mode, st.passband_hz
        try:                                               # lu à l'instant : l'état suivi peut dater du mode d'avant
            mode, width = await self.link.client.get_mode()
        except Exception:                                  # noqa: BLE001
            pass
        width = width if isinstance(width, int) and not isinstance(width, bool) and width > 0 else None
        agc = None
        try:
            raw = int(await self.link.client.get_level("AGC"))
            agc = AGC_NAMES.get(raw, str(raw))
        except Exception:                                  # noqa: BLE001 : AGC absente ou illisible
            pass
        self.observed = {"filter_hz": width, "narrow": width is not None and width < NARROW_HZ, "agc": agc,
                         "mode": mode or ""}
        if self.observed["narrow"]:
            emit_event(codes.ORT_5048, logger=log, largeur=width, mode=mode or "?", minimum=NARROW_HZ)
        log.info("Mode numérique : filtre de réception %s Hz, AGC %s", width or "?", agc or "?")
        return self.observed

    # ------------------------------------------------------------------ entrée et sortie

    async def enter(self) -> bool:
        """Réglages mis à leur valeur numérique. True si l'essai est fini (rien à refaire), False pour réessayer
        (poste muet, émission en cours). Ne lève jamais."""
        try:
            if not await self._rig_answers():
                return not self.targets()                  # rien à écrire : pas de nouvel essai pour le relevé
            if not self.observed:
                await self.observe()
            if not self.targets():
                return True
            done = []
            for s in self.targets():
                if s.role in self.saved:
                    continue                                   # déjà basculé (origine connue)
                value = await self._read(s.func)
                if value is None or value is s.digital:
                    continue                                   # illisible : laissé ; déjà bon : rien à faire
                self.saved[s.role] = {"func": s.func, "origin": value, "written": s.digital}
                self._save()                                   # origine sur disque AVANT l'écriture
                try:
                    written = await self._write(s.func, s.digital)
                except Refused:                                # émission en cours : rien n'a été écrit
                    self.saved.pop(s.role, None)
                    self._save()
                    raise
                if written:
                    done.append(f"{s.func} = {'ON' if s.digital else 'OFF'}")
                else:
                    readback = await self._read(s.func)
                    if readback is value:                      # rien n'a changé au poste : rien à remettre
                        self.saved.pop(s.role, None)
                        self._save()
            if done:
                log.info("Mode numérique : réglages du poste mis pour le numérique : %s", ", ".join(done))
            return True
        except Refused:
            return False
        except Exception:                                  # noqa: BLE001 : la réception continue
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur="réglages du poste à l'entrée du mode numérique")
            return False

    async def restore(self, reason: str) -> bool:
        """Remet les réglages basculés. True si plus rien n'est à remettre. Ne lève jamais."""
        if not self.saved:
            return True
        try:
            if not await self._rig_answers():
                return False
            restored = []
            for role, entry in list(self.saved.items()):
                value = await self._read(entry["func"])
                if value is None:
                    continue                                   # illisible : gardé, nouvel essai plus tard
                if value is not entry["written"]:
                    self.saved.pop(role)                       # changé au poste entre-temps : laissé
                    emit_event(codes.ORT_5045, logger=log, reglage=entry["func"], valeur="ON" if value else "OFF")
                    continue
                if await self._write(entry["func"], entry["origin"]):
                    self.saved.pop(role)
                    restored.append(f"{entry['func']} = {'ON' if entry['origin'] else 'OFF'}")
            self._save()
        except Refused:
            return False
        except Exception:                                  # noqa: BLE001
            emit_event(codes.ORT_4018, logger=log, trace=True, erreur="remise des réglages du mode numérique")
            return False
        if restored:
            emit_event(codes.ORT_5044, logger=log, reglages=", ".join(restored), raison=REASONS.get(reason, reason))
        return not self.saved

    async def step(self) -> None:
        """Un tour : compare l'état voulu (opérateur en mode numérique) à l'état du poste et agit."""
        now = self._clock()
        if now < self._retry_at:
            return
        operators = self.operators()
        want = bool(self.active()) and operators > 0
        if want and not self.entered:
            self.entered = await self.enter()
        elif not want and (self.entered or self.saved):
            reason = "mode_left" if self.entered and operators > 0 else (
                "last_operator" if self.entered else "startup")
            if await self.restore(reason):
                self.entered = False
                self.observed = {}
            else:
                self._retry_at = now + RETRY_S
                return
        if want and not self.entered:
            self._retry_at = now + RETRY_S

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.step()
            except Exception:                              # noqa: BLE001 : jamais d'arrêt de la passerelle
                emit_event(codes.ORT_4018, logger=log, trace=True, erreur="réglages du mode numérique")
            try:
                await asyncio.wait_for(stop.wait(), TICK_S)
            except asyncio.TimeoutError:
                pass

    async def close(self) -> None:
        """Arrêt de la station : remise immédiate (gardée sur disque si impossible, refaite au démarrage)."""
        await self.restore("station_stop")
