# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Image LITE de l'écran d'état USB (étape 450, maquette validée par l'utilisateur le 2026-12-02).

L'écran est petit : grosses polices, aucune courbe. Panneau STATION : fréquence, mode, TUNER (seule pastille de
fonction gardée), S-mètre ou durée d'émission, quatre tuiles, terminaux. Panneau PC : trois colonnes de chiffres
LIVE / 12 h / 24 h (médiane du processeur et de la mémoire, maximum de la température, part du temps avec Internet,
nombre d'alertes), services (pannes d'abord), une ligne SDR. Le tableau de bord complet reste sur la page web.

Même état que `render.draw` (view.build_state) ; chiffres 12 h / 24 h = `History.stats` ; rien n'est lu ici.
"""
from __future__ import annotations

import time

from PIL import Image

from .render import C, Canvas, _banner, _top, font, led_color
from .view import level_of

SPLIT = 566                     # bord droit du panneau STATION
BOTTOM = 448
RANK = {"crit": 0, "warn": 1}
SDR_COLORS = {"running": "ok", "idle": "off", "waking": "ok", "error": "crit", "stopped": "off"}


def _color(level: str | None) -> str:
    return {"warn": C["warn"], "crit": "#FF8A80"}.get(level or "", C["txt"])


def _head(c: Canvas, x0: int, x1: int, y: int, label: str, text: str, level: str | None) -> None:
    lw = c.text(x0, y, label, font(16, True), C["mut"])
    w = c.text(x1, y, text or "", font(16), C["txt2"], anchor="rm", max_w=x1 - x0 - lw - (30 if level else 16))
    if level:
        c.dot(x1 - w - 12, y, 6, led_color(level))


def _bar(c: Canvas, x0: int, x1: int, y: int, label: str, frac: float, color: str, value: str,
         mark: float | None = None) -> None:
    c.text(x0, y, label, font(18), C["mut"])
    tx0, tx1 = x0 + 104, x1 - 118
    c.box(tx0, y - 9, tx1, y + 9, C["bg"], C["line"], 6)
    fill = tx0 + 1 + (tx1 - tx0 - 2) * max(0.0, min(1.0, frac))
    if fill > tx0 + 3:
        c.box(tx0 + 1, y - 8, fill, y + 8, color, None, 5)
    if mark is not None:
        mx = tx0 + (tx1 - tx0) * max(0.0, min(1.0, mark))
        c.d.rectangle((mx - 1, y - 8, mx + 1, y + 8), fill=C["warn"])
    c.text(x1, y, value, font(22, True, mono=True), C["txt"], anchor="rm")


def _tiles(c: Canvas, x0: int, x1: int, y: int, tiles: list[dict]) -> int:
    gap, h = 10, 62
    tw = (x1 - x0 - gap) / 2
    for i, t in enumerate(tiles[:4]):
        tx0 = x0 + (i % 2) * (tw + gap)
        ty = y + (i // 2) * (h + gap)
        level = t.get("level")
        border = {"warn": "#6B5216", "crit": "#7A2A24"}.get(level or "", C["line2"])
        c.box(tx0, ty, tx0 + tw, ty + h, "#1E1012" if level == "crit" else C["tile"], border, 8)
        c.text(tx0 + 12, ty + 17, t.get("label") or "", font(15), C["mut"], max_w=tw - 20)
        f = font(22, True) if t.get("kind") == "text" else font(26, True, mono=True)
        w = c.text(tx0 + 12, ty + 44, str(t.get("value") or "—"), f, _color(level), max_w=tw - 24)
        if t.get("small"):
            c.text(tx0 + 20 + w, ty + 46, t["small"], font(15), C["mut"], max_w=max(0, tw - w - 34))
    return y + 2 * h + gap


def _tuner(c: Canvas, x1: int, y: int, fn: dict) -> float:
    on, tx = fn.get("on"), fn.get("tx")
    fill, border = ("#2A170E", "#8A4A2B") if on and tx else ("#0D2219", "#1F5A3A") if on else (C["tile"], C["line2"])
    lab = ("#FF9F73" if tx else C["lit"]) if on else C["dim"]
    w = c.width("TUNER", font(17, True)) + 28
    c.box(x1 - w, y - 16, x1, y + 16, fill, border, 7)
    c.text(x1 - w / 2, y, "TUNER", font(17, True), lab, anchor="mm")
    return w


def _terminals(c: Canvas, x0: int, x1: int, y: int, terms: list[dict]) -> None:
    x = x0
    for t in terms:
        state = t.get("state")
        fill, border, color, dot = (("#2A170E", "#8A4A2B", "#FF9F73", C["tx"]) if state == "tx" else
                                    ("#0D2219", "#1F5A3A", C["lit"], C["lit"]) if state == "on" else
                                    (C["tile"], C["line2"], C["dim"], "#3A4552"))
        name = str(t.get("name") or "")
        w = 46 + c.width(name, font(17, True))
        if x + w > x1:
            break
        c.box(x, y - 16, x + w, y + 16, fill, border, 16)
        c.dot(x + 17, y, 6, dot)
        c.text(x + 30, y, name, font(17, True), color)
        x += w + 8


def _station(c: Canvas, s: dict, top: int) -> None:
    x0, x1 = 12, SPLIT
    c.box(x0, top, x1, BOTTOM, C["panel"], C["line"], 10)
    ix0, ix1 = x0 + 18, x1 - 18
    r = s.get("rig") or {}
    y = top + 24
    _head(c, ix0, ix1, y, "STATION", r.get("status_text") or "", r.get("level") or "off")
    y += 46
    freq = r.get("freq_text")
    x = ix0 + c.text(ix0, y, freq or "--.---.---", font(46, True, mono=True), C["txt"] if freq else C["off"])
    c.text(x + 8, y + 8, "MHz", font(18), C["mut"])
    mode = r.get("mode") or "—"
    mw = c.width(mode, font(22, True)) + 24
    c.box(ix1 - mw, y - 18, ix1, y + 18, "#1C2733", "#2E3D4E", 6)
    c.text(ix1 - mw / 2, y, mode, font(22, True), C["txt"], anchor="mm")
    y += 40
    # seule pastille de fonction gardée : TUNER (poste joignable et coupleur déclaré)
    tuner = next((f for f in r.get("functions") or [] if f.get("label") == "Tuner"), None) if freq else None
    tw = _tuner(c, ix1, y, tuner) + 16 if tuner else 0
    if r.get("detail_text"):
        c.text(ix0, y, r["detail_text"], font(18), C["txt2"], max_w=ix1 - ix0 - tw)
    y += 40
    tx = s.get("tx")
    if tx and tx.get("tot_s"):
        tot = max(1.0, float(tx["tot_s"]))
        warn = tx.get("warn_s")
        _bar(c, ix0, ix1, y, "Durée TX", (tx.get("elapsed_s") or 0) / tot, C["tx"],
             f"{round(tx.get('elapsed_s') or 0)}/{round(tot)} s", warn / tot if warn else None)
    elif r.get("smeter"):
        _bar(c, ix0, ix1, y, "S-mètre", r["smeter"].get("frac") or 0, C["rx"], r["smeter"].get("text") or "")
    y += 32
    y = _tiles(c, ix0, ix1, y, r.get("tiles") or []) + 10
    if s.get("terminals") and y + 30 <= BOTTOM - 6:
        _terminals(c, ix0, ix1, y + 16, s["terminals"])


def _num(v: float | None) -> str:
    return "—" if v is None else f"{v:.0f}"


def rows(s: dict, stats: dict | None) -> list[dict]:
    """Lignes du tableau LIVE / 12 h / 24 h : [(texte, niveau)] par colonne. LIVE = valeur actuelle de l'état."""
    st = stats or {}
    pc = s.get("pc") or {}

    def live(key: str) -> tuple[str, str]:
        cur = pc.get(key) or {}
        text = str(cur.get("text") or "—").split(" ")[0]
        return text, cur.get("level") or "ok"

    def window(key: str, name: str) -> tuple[str, str]:
        v = (st.get(key) or {}).get(name)
        return _num(v), level_of(key, v)

    out = [{"label": label, "unit": unit, "cells": [live(key), window(key, "12h"), window(key, "24h")]}
           for label, key, unit in (("CPU", "cpu", "%"), ("Mémoire", "mem", "%"), ("Temp. max", "temp", "°C"))]

    def net(name: str) -> tuple[str, str]:
        v = (st.get("net") or {}).get(name)
        return _num(v), "ok" if v is None or v >= 99 else "warn" if v >= 50 else "crit"
    down = (pc.get("internet") or {}).get("level") == "crit"
    out.append({"label": "Internet", "unit": "%",
                "cells": [("COUPÉ", "crit") if down else ("OK", "ok"), net("12h"), net("24h")]})

    def alerts(name: str) -> tuple[str, str]:
        warn, crit = ((st.get("alerts") or {}).get(name) or [0, 0])[:2]
        return str(warn + crit), "crit" if crit else "warn" if warn else "ok"
    out.append({"label": "Alertes", "unit": "", "cells": [alerts("15m"), alerts("12h"), alerts("24h")]})
    return out


def _pc(c: Canvas, s: dict, stats: dict | None, top: int) -> None:
    x0, x1 = SPLIT + 10, 948
    c.box(x0, top, x1, BOTTOM, C["panel"], C["line"], 10)
    ix0, ix1 = x0 + 16, x1 - 16
    pc = s.get("pc") or {}
    y = top + 24
    level = pc.get("level")
    _head(c, ix0, ix1, y, "PC", (pc.get("title") or "").split(" · ")[0], level if level and level != "ok" else None)
    y += 34
    colw = 76
    cols = [ix1 - colw * 2.5, ix1 - colw * 1.5, ix1 - colw * 0.5]
    for cx, t in zip(cols, ("LIVE", "12 h", "24 h")):
        c.text(cx, y, t, font(15, True), C["rx"] if t == "LIVE" else C["mut"], anchor="mm")
    c.text(ix0, y, "médiane", font(13), C["dim"])
    y += 16
    c.d.line((ix0, y, ix1, y), fill=C["line"])
    y += 22
    for row in rows(s, stats):
        lw = c.text(ix0, y, row["label"], font(18), C["txt2"])
        if row["unit"]:
            c.text(ix0 + lw + 6, y + 2, row["unit"], font(13), C["mut"])
        for cx, (val, lvl) in zip(cols, row["cells"]):
            c.text(cx, y, val, font(24, True, mono=True), _color(lvl), anchor="mm")
        y += 35
    y -= 12
    c.d.line((ix0, y, ix1, y), fill=C["line"])
    y += 20
    sdr = s.get("sdr")
    limit = BOTTOM - (44 if sdr else 14)
    # pannes d'abord : quand la place manque, ce sont les services OK qui disparaissent
    services = sorted(pc.get("services") or [], key=lambda v: RANK.get(v.get("level"), 2))
    half = (ix1 - ix0 - 12) / 2
    for i, svc in enumerate(services):
        sx, sy = ix0 + (i % 2) * (half + 12), y + (i // 2) * 26
        if sy > limit:
            break
        c.dot(sx + 6, sy, 6, led_color(svc.get("level")))
        crit = svc.get("level") == "crit"
        c.text(sx + 18, sy, svc.get("name") or "", font(16, crit), "#FF8A80" if crit else C["txt2"], max_w=half - 22)
    if sdr:
        _sdr_line(c, ix0, ix1, BOTTOM - 22, sdr)


def _sdr_line(c: Canvas, x0: int, x1: int, y: int, sdr: dict) -> None:
    """Une ligne : pastille verte en marche, grise arrêté ou en veille, orange absent, rouge en panne."""
    c.d.line((x0, y - 18, x1, y - 18), fill=C["line2"])
    cells = dict(sdr.get("cells") or [])
    state = str(cells.get("État") or "—")
    level = sdr.get("level")
    color = C["crit"] if level == "crit" else C["warn"] if level == "warn" else \
        C["ok"] if state in ("En marche", "Réveil") else C["off"]
    c.dot(x0 + 6, y, 6, color)
    w = c.text(x0 + 18, y, "SDR", font(16, True), C["mut"])
    model = (sdr.get("title") or "SDR").split(" · ")[0]
    c.text(x0 + 26 + w, y, f"{model} · {state}", font(16), C["txt2"], max_w=x1 - x0 - w - 30)


def draw_lite(state: dict | None, history: dict | None = None, now: float | None = None) -> Image.Image:
    """État du tableau de bord (view.build_state) -> image LITE 960×480 ; None = encore rien lu."""
    now = time.time() if now is None else now
    c = Canvas()
    s = state or {"mode": "nolink", "mode_text": "DÉMARRAGE…", "rig": {"status_text": "lecture de la station…",
                                                                       "level": "off"}}
    _top(c, s, now)
    y = 74
    if s.get("banner"):
        y = _banner(c, s["banner"], y)
    _station(c, s, y)
    _pc(c, s, (history or {}).get("stats"), y)
    stale = bool(s.get("stale"))
    c.text(18, 464, s.get("foot_left") or "", font(14, stale), "#FF8A80" if stale else C["mut"], max_w=600)
    c.text(942, 464, (s.get("foot_right") or "").split(" · ")[0], font(14), C["mut"], anchor="rm", max_w=300)
    return c.img
