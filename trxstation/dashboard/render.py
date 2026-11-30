# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Image de l'écran d'état USB (étape 427) : l'état préparé par `view.build_state` dessiné en 960×480 par Pillow.

Même maquette que la page du tableau de bord (static/app.css : couleurs, blocs, textes déjà rédigés par view.py) ;
rien n'est calculé ici. Polices DejaVu (paquet Debian fonts-dejavu-core), sinon celles de Windows, sinon la police
intégrée de Pillow.
"""
from __future__ import annotations

import io
import time
from pathlib import Path
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

W, H = 960, 480
C = {"bg": "#0B0F14", "panel": "#131A22", "tile": "#0F151C", "line": "#233040", "line2": "#1E2935",
     "txt": "#E6EDF3", "txt2": "#C3CFDB", "mut": "#8B9BAD", "dim": "#5E6B79", "rx": "#4FC3F7", "tx": "#FF7A45",
     "warn": "#F5B83D", "crit": "#FF5C4D", "ok": "#4ADE80", "lit": "#5CFF9D", "off": "#4B5866"}
PILL = {"rx": ("#0E2A36", "#2B6F8A", "#4FC3F7", "#4FC3F7"), "tx": ("#3A1A0E", "#FF7A45", "#FF9F73", "#FF7A45"),
        "safe": ("#3A1010", "#FF5C4D", "#FF8A80", "#FF5C4D"), "off": ("#1A2029", "#3A4552", "#8B9BAD", "#4B5866")}
FONTS = {
    ("sans", False): ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVuSans.ttf", "arial.ttf"],
    ("sans", True): ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVuSans-Bold.ttf", "arialbd.ttf"],
    ("mono", False): ["/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "DejaVuSansMono.ttf", "consola.ttf"],
    ("mono", True): ["/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", "DejaVuSansMono-Bold.ttf",
                     "consolab.ttf"],
}


@lru_cache(maxsize=64)
def font(size: int, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont:
    for name in FONTS[("mono" if mono else "sans", bold)]:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def led_color(level: str | None) -> str:
    return {"ok": C["ok"], "warn": C["warn"], "crit": C["crit"]}.get(level or "", C["off"])


class Canvas:
    def __init__(self) -> None:
        self.img = Image.new("RGB", (W, H), C["bg"])
        self.d = ImageDraw.Draw(self.img)

    def width(self, text: str, f) -> float:
        return self.d.textlength(text, font=f)

    def fit(self, text: str, f, max_w: float) -> str:
        if self.width(text, f) <= max_w:
            return text
        while text and self.width(text + "…", f) > max_w:
            text = text[:-1]
        return text + "…"

    def text(self, x: float, y: float, text: str, f, fill: str, *, max_w: float | None = None,
             anchor: str = "lm") -> float:
        """Texte centré verticalement sur `y` (ancre « l/m/r » + « m ») ; renvoie sa largeur."""
        if max_w is not None:
            text = self.fit(text, f, max_w)
        self.d.text((x, y), text, font=f, fill=fill, anchor=anchor)
        return self.width(text, f)

    def box(self, x0, y0, x1, y1, fill, outline=None, r=8) -> None:
        self.d.rounded_rectangle((x0, y0, x1, y1), radius=r, fill=fill, outline=outline, width=1)

    def dot(self, x, y, r, fill) -> None:
        self.d.ellipse((x - r, y - r, x + r, y + r), fill=fill)


# ---------------------------------------------------------------------- morceaux

def _top(c: Canvas, s: dict, now: float) -> None:
    c.box(12, 12, 948, 64, C["panel"], C["line"], 10)
    c.text(28, 30, "openRemoteTRX", font(20, True), C["txt"])
    name = s.get("station_name")
    c.text(28, 52, f"station {name}" if name else "station", font(12), C["mut"], max_w=240)
    utc = time.strftime("%H:%M:%S", time.gmtime(now))
    w = c.text(932, 31, "UTC", font(12), C["mut"], anchor="rm")
    c.text(932 - w - 6, 31, utc, font(22, True, mono=True), C["txt"], anchor="rm")
    local = time.localtime(now)
    days = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
    months = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
    c.text(932, 53, f"{days[local.tm_wday]} {local.tm_mday} {months[local.tm_mon - 1]} {local.tm_year}"
                    f" · {local.tm_hour:02d}:{local.tm_min:02d} locale", font(12), C["mut"], anchor="rm")
    # pastille d'état au centre
    mode = s.get("mode") or "nolink"
    bg, border, color, dot = PILL.get({"nolink": "off"}.get(mode, mode), PILL["off"])
    label = s.get("mode_text") or "—"
    tx = s.get("tx")
    timer = ""
    if tx:
        v = max(0, round(tx.get("elapsed_s") or 0))
        timer = f"{v // 60:02d}:{v % 60:02d}"
    f, fm = font(18, True), font(18, True, mono=True)
    width = 12 + 10 + c.width(label, f) + (12 + c.width(timer, fm) if timer else 0)
    x0 = 480 - width / 2 - 20
    c.box(x0, 20, x0 + width + 40, 56, bg, border, 18)
    c.dot(x0 + 26, 38, 6, dot)
    x = x0 + 42
    x += c.text(x, 38, label, f, color)
    if timer:
        c.text(x + 12, 38, timer, fm, color)


def _banner(c: Canvas, b: dict, y: int) -> int:
    crit = b.get("level") != "warn"
    c.box(12, y, 948, y + 36, "#3A1010" if crit else "#2E2410", C["crit"] if crit else C["warn"], 10)
    color = C["crit"] if crit else C["warn"]       # triangle dessiné : aucune police n'est sûre d'avoir « ⚠ »
    c.d.polygon(((38, y + 8), (28, y + 28), (48, y + 28)), outline=color, width=2)
    c.d.line((38, y + 15, 38, y + 21), fill=color, width=2)
    c.d.point((38, y + 24), fill=color)
    x = 54 + c.text(54, y + 18, b.get("title") or "", font(15, True), "#FFFFFF")
    c.text(x + 8, y + 18, b.get("text") or "", font(15), "#FFD2CC" if crit else "#FCE7B8", max_w=930 - x - 8)
    return y + 36 + 10


def _head(c: Canvas, x0: int, x1: int, y: int, label: str, text: str, level: str | None) -> None:
    lw = c.text(x0, y, label, font(12, True), C["mut"])
    w = c.text(x1, y, text or "", font(13), C["txt2"], anchor="rm", max_w=x1 - x0 - lw - (26 if level else 14))
    if level:
        c.dot(x1 - w - 10, y, 4, led_color(level))


def _bar(c: Canvas, x0: int, x1: int, y: int, label: str, frac: float, color: str, value: str,
         mark: float | None = None) -> None:
    c.text(x0, y, label, font(13), C["mut"])
    tx0, tx1 = x0 + 78, x1 - 74
    c.box(tx0, y - 5, tx1, y + 5, C["bg"], C["line"], 4)
    fill = tx0 + 1 + (tx1 - tx0 - 2) * max(0.0, min(1.0, frac))
    if fill > tx0 + 2:
        c.box(tx0 + 1, y - 4, fill, y + 4, color, None, 3)
    if mark is not None:
        mx = tx0 + (tx1 - tx0) * max(0.0, min(1.0, mark))
        c.d.rectangle((mx - 1, y - 4, mx, y + 4), fill=C["warn"])
    c.text(x1, y, value, font(13, True, mono=True), C["txt"], anchor="rm")


def _functions(c: Canvas, x0: int, x1: int, y: int, fns: list[dict]) -> int:
    cols, gap, h = 6, 6, 26
    cw = (x1 - x0 - gap * (cols - 1)) / cols
    col, row = 0, 0
    for f in fns:
        span = 2 if f.get("wide") else 1
        if col + span > cols:
            col, row = 0, row + 1
        fx0 = x0 + col * (cw + gap)
        fx1 = fx0 + cw * span + gap * (span - 1)
        fy0 = y + row * (h + gap)
        on, tx = f.get("on"), f.get("tx")
        fill, border = ("#2A170E", "#8A4A2B") if on and tx else ("#0D2219", "#1F5A3A") if on else (C["tile"], C["line2"])
        lab = ("#FF9F73" if tx else C["lit"]) if on else C["dim"]
        val = ("#FFD9C7" if tx else "#C9FFDD") if on else C["mut"]
        c.box(fx0, fy0, fx1, fy0 + h, fill, border, 6)
        cy, label, value = fy0 + h / 2, (f.get("label") or "").upper(), f.get("value")
        if value:
            vw = c.text(fx1 - 7, cy, value, font(12, True, mono=True), val, anchor="rm")
            c.text(fx0 + 7, cy, label, font(11, True), lab, max_w=fx1 - fx0 - vw - 18)
        else:
            c.text((fx0 + fx1) / 2, cy, c.fit(label, font(11, True), fx1 - fx0 - 8), font(11, True), lab, anchor="mm")
        col += span
    return y + (row + 1) * (h + gap) - gap if fns else y


def _tiles(c: Canvas, x0: int, x1: int, y: int, tiles: list[dict]) -> int:
    n, gap, h = 4, 6, 44
    tw = (x1 - x0 - gap * (n - 1)) / n
    for i, t in enumerate(tiles[:n]):
        tx0 = x0 + i * (tw + gap)
        level = t.get("level")
        border = {"warn": "#6B5216", "crit": "#7A2A24"}.get(level or "", C["line2"])
        c.box(tx0, y, tx0 + tw, y + h, "#1E1012" if level == "crit" else C["tile"], border, 8)
        c.text(tx0 + 10, y + 13, t.get("label") or "", font(11), C["mut"], max_w=tw - 16)
        value = str(t.get("value") or "—")
        color = {"warn": C["warn"], "crit": "#FF8A80"}.get(level or "", C["txt"])
        if t.get("kind") == "text":
            c.text(tx0 + 10, y + 31, value, font(15, True), color, max_w=tw - 16)
        else:
            w = c.text(tx0 + 10, y + 31, value, font(18, True, mono=True), color, max_w=tw - 16)
            if t.get("small"):
                c.text(tx0 + 14 + w, y + 32, t["small"], font(12), C["mut"], max_w=max(0, tw - w - 22))
    return y + h


def _terminals(c: Canvas, x0: int, x1: int, y: int, terms: list[dict]) -> None:
    c.text(x0, y, "Terminaux", font(11), C["mut"])
    x = x0 + 72
    for t in terms:
        state = t.get("state")
        fill, border, color, dot = (("#2A170E", "#8A4A2B", "#FF9F73", C["tx"]) if state == "tx" else
                                    ("#0D2219", "#1F5A3A", C["lit"], C["lit"]) if state == "on" else
                                    (C["tile"], C["line2"], C["dim"], "#3A4552"))
        name, note = str(t.get("name") or ""), t.get("note")
        w = 30 + c.width(name, font(13, True)) + (6 + c.width(note, font(11)) if note else 0) + 12
        if x + w > x1:
            break
        c.box(x, y - 13, x + w, y + 13, fill, border, 13)
        c.dot(x + 15, y, 5, dot)
        nx = x + 26 + c.text(x + 26, y, name, font(13, True), color)
        if note:
            c.text(nx + 6, y, note, font(11), color)
        x += w + 8


def _station(c: Canvas, s: dict, top: int, bottom: int) -> None:
    x0, x1 = 12, 608
    c.box(x0, top, x1, bottom, C["panel"], C["line"], 10)
    ix0, ix1 = x0 + 16, x1 - 16
    r = s.get("rig") or {}
    y = top + 22
    _head(c, ix0, ix1, y, "STATION", r.get("status_text") or "", r.get("level") or "off")
    y += 30
    if r.get("freq_text"):
        x = ix0 + c.text(ix0, y, r["freq_text"], font(30, True, mono=True), C["txt"])
        x += 8 + c.text(x + 8, y + 4, "MHz", font(14), C["mut"])
        mode = r.get("mode") or "—"
        mw = c.width(mode, font(15, True)) + 20
        c.box(x + 12, y - 13, x + 12 + mw, y + 13, "#1C2733", "#2E3D4E", 5)
        c.text(x + 22, y, mode, font(15, True), C["txt"])
        x += 12 + mw
    else:
        x = ix0 + c.text(ix0, y, "--.---.---", font(30, True, mono=True), C["off"])
        x += 8 + c.text(x + 8, y + 4, "MHz", font(14), C["mut"])
    if r.get("detail_text"):
        c.text(x + 14, y + 2, r["detail_text"], font(13), C["mut"], max_w=ix1 - x - 14)
    y += 30
    tx = s.get("tx")
    if tx and tx.get("tot_s"):
        tot = max(1.0, float(tx["tot_s"]))
        warn = tx.get("warn_s")
        _bar(c, ix0, ix1, y, "Durée TX", (tx.get("elapsed_s") or 0) / tot, C["tx"],
             f"{round(tx.get('elapsed_s') or 0)}/{round(tot)} s", warn / tot if warn else None)
        y += 22
    elif r.get("smeter"):
        _bar(c, ix0, ix1, y, "S-mètre", r["smeter"].get("frac") or 0, C["rx"], r["smeter"].get("text") or "")
        y += 22
    y = _functions(c, ix0, ix1, y, r.get("functions") or []) + 8
    y = _tiles(c, ix0, ix1, y, r.get("tiles") or []) + 8
    if s.get("terminals") and y + 26 <= bottom - 8:
        _terminals(c, ix0, ix1, y + 13, s["terminals"])


def _spark(c: Canvas, x0, y0, x1, y1, values: list, lo: float, hi: float, thr: float) -> None:
    c.d.rectangle((x0, y0, x1, y1), fill=C["bg"])
    ty = y1 - (max(lo, min(hi, thr)) - lo) / (hi - lo) * (y1 - y0)
    for xx in range(int(x0), int(x1), 6):
        c.d.line((xx, ty, min(x1, xx + 3), ty), fill=C["warn"])
    n = len(values)
    if not n:
        return
    xs = lambda i: x1 if n == 1 else x0 + i * (x1 - x0) / (n - 1)
    ys = lambda v: y1 - (max(lo, min(hi, v)) - lo) / (hi - lo) * (y1 - y0 - 1)
    run: list[tuple[float, float]] = []
    for i, v in enumerate(list(values) + [None]):
        if v is None:
            if len(run) > 1:
                c.d.line(run, fill=C["rx"], width=2)
            elif run:
                c.d.point(run, fill=C["rx"])
            run = []
        else:
            run.append((xs(i), ys(v)))


def _internet(c: Canvas, x0, y0, x1, y1, values: list) -> None:
    n = len(values) or 1
    w = (x1 - x0) / n
    for i, v in enumerate(values):
        color = "#1E2935" if v is None else "#2E7D4F" if v >= 0.99 else C["warn"] if v >= 0.5 else C["crit"]
        c.d.rectangle((x0 + i * w, y0 + 5, x0 + (i + 1) * w, y1 - 5), fill=color)


def _alerts(c: Canvas, x0, y0, x1, y1, marks: list, n: int) -> None:
    c.d.rectangle((x0, (y0 + y1) / 2 - 1, x1, (y0 + y1) / 2 + 1), fill="#233040")
    for m in marks:
        mx = x0 + m.get("i", 0) * (x1 - x0) / max(1, n)
        c.d.rectangle((mx, y0 + 2, mx + 2, y1 - 2), fill=C["crit"] if m.get("level") == "crit" else C["warn"])


def _pc(c: Canvas, s: dict, hist: dict | None, top: int, bottom: int) -> None:
    x0, x1 = 618, 948
    c.box(x0, top, x1, bottom, C["panel"], C["line"], 10)
    ix0, ix1 = x0 + 16, x1 - 16
    pc = s.get("pc") or {}
    y = top + 22
    level = pc.get("level")
    _head(c, ix0, ix1, y, "PC", pc.get("title") or "", level if level and level != "ok" else None)
    y += 16
    h = hist or {"n": 0, "cpu": [], "mem": [], "temp": [], "internet": [], "alerts": [],
                 "thresholds": {"cpu": 75, "mem": 80, "temp": 75}, "temp_range": [30, 95]}
    thr, tr = h.get("thresholds") or {}, h.get("temp_range") or [30, 95]
    rows = [("Processeur", "cpu"), ("Mémoire", "mem"), ("Temp. CPU", "temp"), ("Internet", "internet"),
            ("Alertes", "alerts")]
    gx0, gx1 = ix0 + 80, ix1 - 58
    for label, key in rows:
        ry0, ry1 = y, y + 18
        cy = (ry0 + ry1) / 2
        c.text(ix0, cy, label, font(12), C["txt2"])
        if key in ("cpu", "mem"):
            _spark(c, gx0, ry0, gx1, ry1, h.get(key) or [], 0, 100, thr.get(key, 75))
        elif key == "temp":
            _spark(c, gx0, ry0, gx1, ry1, h.get("temp") or [], tr[0], tr[1], thr.get("temp", 75))
        elif key == "internet":
            _internet(c, gx0, ry0, gx1, ry1, h.get("internet") or [])
        else:
            _alerts(c, gx0, ry0, gx1, ry1, h.get("alerts") or [], int(h.get("n") or 1))
        cur = pc.get(key) or {"text": "—", "level": "ok"}
        color = {"warn": C["warn"], "crit": "#FF8A80"}.get(cur.get("level") or "", C["txt"])
        c.text(ix1, cy, cur.get("text") or "—", font(13, True, mono=True), color, anchor="rm")
        y += 23
    for i, t in enumerate(("−24 h", "−12 h", "maint.")):
        c.text(gx0 + i * (gx1 - gx0) / 2, y + 2, t, font(10, mono=True), C["mut"],
               anchor=("lm", "mm", "rm")[i])
    y += 14
    c.d.line((ix0, y, ix1, y), fill=C["line"])
    y += 14
    services = pc.get("services") or []
    colw = (ix1 - ix0 - 12) / 2
    for i, svc in enumerate(services):
        sx = ix0 + (i % 2) * (colw + 12)
        sy = y + (i // 2) * 20
        if sy > bottom - (70 if s.get("sdr") else 14):
            break
        c.dot(sx + 4, sy, 4, led_color(svc.get("level")))
        nw = c.text(sx + 14, sy, svc.get("name") or "", font(12), C["txt2"], max_w=colw - 50)
        crit = svc.get("level") == "crit"
        c.text(sx + colw, sy, svc.get("text") or "", font(12, crit), "#FF8A80" if crit else C["mut"],
               anchor="rm", max_w=max(10, colw - nw - 22))
    sdr = s.get("sdr")
    if sdr:
        by0 = bottom - 62
        c.box(ix0 - 4, by0, ix1 + 4, bottom - 8, C["tile"], C["line"], 8)
        _head(c, ix0 + 6, ix1 - 6, by0 + 13, "SDR", sdr.get("title") or "", sdr.get("level"))
        cells = sdr.get("cells") or []
        widths = [max(c.width(str(a), font(10)), c.width(str(b), font(11, True, mono=True))) for a, b in cells]
        spare = max(0.0, (ix1 - ix0 - 12) - sum(widths)) / max(1, len(cells) - 1)
        cx = ix0 + 6
        for (a, b), w in zip(cells, widths):
            c.text(cx, by0 + 30, str(a), font(10), C["mut"], max_w=ix1 - cx)
            c.text(cx, by0 + 44, str(b), font(11, True, mono=True), C["txt"], max_w=ix1 - cx)
            cx += w + spare


def draw(state: dict | None, history: dict | None = None, now: float | None = None) -> Image.Image:
    """État du tableau de bord (view.build_state) -> image 960×480 ; None = encore rien lu."""
    now = time.time() if now is None else now
    c = Canvas()
    s = state or {"mode": "nolink", "mode_text": "DÉMARRAGE…", "rig": {"status_text": "lecture de la station…",
                                                                       "level": "off"}}
    _top(c, s, now)
    y = 74
    if s.get("banner"):
        y = _banner(c, s["banner"], y)
    bottom = 434
    _station(c, s, y, bottom)
    _pc(c, s, history, y, bottom)
    left, right = s.get("foot_left") or "", s.get("foot_right") or ""
    rw = c.text(942, 456, right, font(12), C["mut"], anchor="rm", max_w=420)
    c.text(18, 456, left, font(12, bool(s.get("stale"))), "#FF8A80" if s.get("stale") else C["mut"],
           max_w=942 - rw - 30)
    return c.img


def draw_message(title: str, text: str, now: float | None = None) -> Image.Image:
    """Écran simple (tableau de bord arrêté) : il reste affiché quand plus rien n'est envoyé."""
    c = Canvas()
    c.box(12, 12, 948, 468, C["panel"], C["line"], 12)
    c.text(480, 180, "openRemoteTRX", font(26, True), C["txt"], anchor="mm")
    c.text(480, 240, title, font(30, True), C["warn"], anchor="mm", max_w=900)
    c.text(480, 290, text, font(17), C["txt2"], anchor="mm", max_w=900)
    stamp = time.strftime("%d/%m/%Y %H:%M", time.localtime(time.time() if now is None else now))
    c.text(480, 340, stamp, font(15, mono=True), C["mut"], anchor="mm")
    return c.img


LOGO = Path(__file__).with_name("assets") / "logo.jpg"
TONES = {"info": "#4FC3F7", "ok": "#4ADE80", "warn": "#F5B83D", "off": "#E6EDF3"}


@lru_cache(maxsize=1)
def _logo(size: int) -> Image.Image | None:
    try:
        return Image.open(LOGO).convert("RGB").resize((size, size), Image.Resampling.LANCZOS)
    except OSError:
        return None


def _wrap(c: Canvas, text: str, f, max_w: float, max_lines: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if c.width(trial, f) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines - 1] + [c.fit(" ".join(lines[max_lines - 1:]), f, max_w)]
    return lines


def draw_notice(title: str, lines: list[str], tone: str = "info", progress: tuple[int, int] | None = None,
                now: float | None = None) -> Image.Image:
    """Écran de message (étape 431) : logo carré à gauche, titre et textes à droite, barre d'avancement facultative.
    Reste affiché quand plus rien n'est envoyé (arrêt de l'ordinateur)."""
    c = Canvas()
    logo = _logo(440)
    if logo is not None:
        c.img.paste(logo, (20, 20))
    else:
        c.box(20, 20, 460, 460, C["panel"], C["line"], 16)
        c.text(240, 240, "openRemoteTRX", font(30, True), C["txt"], anchor="mm")
    x, w = 492, 440
    color = TONES.get(tone, C["txt"])
    y = 58
    c.text(x, y, "openRemoteTRX", font(18, True), C["mut"])
    y += 52
    for line in _wrap(c, title, font(32, True), w, 2):
        c.text(x, y, line, font(32, True), color)
        y += 42
    y += 14
    for text in lines:
        for line in _wrap(c, text, font(21), w, 3):
            if y > 380:
                break
            c.text(x, y, line, font(21), C["txt2"])
            y += 30
        y += 6
    if progress is not None and progress[1] > 0:
        done = max(0.0, min(1.0, progress[0] / progress[1]))
        c.box(x, 392, x + w, 414, C["tile"], C["line"], 11)
        if done > 0:
            c.box(x, 392, x + max(22, int(w * done)), 414, color, None, 11)
    stamp = time.strftime("%d/%m/%Y %H:%M", time.localtime(time.time() if now is None else now))
    c.text(x + w, 448, stamp, font(16, mono=True), C["mut"], anchor="rm")
    return c.img


def to_jpeg(img: Image.Image, size: tuple[int, int] = (W, H), rotate: int = 0) -> bytes:
    if img.size != size:
        img = img.resize(size, Image.Resampling.LANCZOS)
    if rotate:
        img = img.rotate(rotate, expand=True)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()
