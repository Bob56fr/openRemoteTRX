# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""ADIF 3.1 au format ADI : écriture et lecture d'un QSO du journal (contrat docs/protocole-journal.md § 4).

Écriture : UTF-8, longueur de chaque champ en OCTETS UTF-8 (identique au nombre de caractères pour un texte ASCII),
champs dans un ordre fixe, une ligne par QSO. Lecture tolérante : longueur en octets d'abord, en caractères si la
lecture en octets ne tombe pas sur une fin de champ (fichiers d'autres logiciels). Ce qui n'a pas de champ standard
part dans des champs APP_OPENREMOTETRX_* avec une copie lisible à la fin de COMMENT, retirée à la relecture.
"""
from __future__ import annotations

import datetime as _dt
import re
from collections.abc import Iterable, Mapping

from . import model

PROGRAM_ID = "openRemoteTRX"
ADIF_VER = "3.1.4"
APP = "APP_OPENREMOTETRX_"
COPY_OPEN, COPY_CLOSE = " [openRemoteTRX: ", "]"

# champ du QSO -> champ ADIF (texte tel quel)
_TEXT = (
    ("station_callsign", "STATION_CALLSIGN"), ("operator", "OPERATOR"), ("my_gridsquare", "MY_GRIDSQUARE"),
    ("my_rig", "MY_RIG"), ("my_antenna", "MY_ANTENNA"), ("rst_sent", "RST_SENT"), ("rst_rcvd", "RST_RCVD"),
    ("name", "NAME"), ("qth", "QTH"), ("gridsquare", "GRIDSQUARE"), ("rig", "RIG"), ("qsl_via", "QSL_VIA"),
    ("qsl_sent", "QSL_SENT"), ("qsl_rcvd", "QSL_RCVD"), ("sig", "SIG"), ("sig_info", "SIG_INFO"),
    ("pota_ref", "POTA_REF"), ("sota_ref", "SOTA_REF"), ("iota", "IOTA"), ("wwff_ref", "WWFF_REF"),
    ("notes", "NOTES"),
)
# champs propres à openRemoteTRX (sans champ standard)
APP_FIELDS = ("QSO_ID", "ACTIVITY", "BAND", "ORIGIN", "AMP_W", "AMP", "ANTENNA", "ANTENNA_HEIGHT_M")


def _freq(hz: int) -> str:
    s = f"{hz / 1e6:.6f}".rstrip("0")
    return s + "0" if s.endswith(".") else s


def _date_time(ms: int) -> tuple[str, str]:
    t = _dt.datetime.fromtimestamp(ms / 1000, _dt.timezone.utc)
    return t.strftime("%Y%m%d"), t.strftime("%H%M%S")


def _w(v) -> str:
    return f"{v:g}" if isinstance(v, float) else str(v)


def qso_fields(q: Mapping) -> list[tuple[str, str]]:
    """Champs ADIF d'un QSO, dans l'ordre d'écriture (vides omis)."""
    out: list[tuple[str, str]] = [("CALL", q["call"])]
    d, t = _date_time(int(q["time_on_ms"]))
    out += [("QSO_DATE", d), ("TIME_ON", t)]
    if q.get("time_off_ms"):
        d2, t2 = _date_time(int(q["time_off_ms"]))
        out += [("QSO_DATE_OFF", d2), ("TIME_OFF", t2)]
    freq = int(q["freq_hz"])
    band = model.adif_band(freq)
    if band:
        out.append(("BAND", band))
    out.append(("FREQ", _freq(freq)))
    if q.get("freq_rx_hz") and int(q["freq_rx_hz"]) != freq:
        rx = int(q["freq_rx_hz"])
        out += ([("BAND_RX", model.adif_band(rx))] if model.adif_band(rx) else []) + [("FREQ_RX", _freq(rx))]
    out.append(("MODE", q["mode"]))
    if q.get("submode"):
        out.append(("SUBMODE", q["submode"]))
    if q.get("tx_pwr_w") is not None:
        out.append(("TX_PWR", _w(q["tx_pwr_w"])))
    if q.get("rx_pwr_w") is not None:
        out.append(("RX_PWR", _w(q["rx_pwr_w"])))
    for key, name in _TEXT:
        if q.get(key) not in (None, ""):
            out.append((name, str(q[key])))
    app = dict(q.get("app") or {})
    app.setdefault("QSO_ID", q.get("id"))
    app.setdefault("ACTIVITY", q.get("activity"))
    if not band and q.get("activity") == "cb":
        app.setdefault("BAND", model.cb_band(freq))
    app = {k.upper(): _w(v) for k, v in app.items() if v not in (None, "")}
    comment = str(q.get("comment") or "")
    readable = [f"{k}={v}" for k, v in app.items() if k not in ("QSO_ID", "ACTIVITY")]
    if readable:
        comment += COPY_OPEN + "; ".join(readable) + COPY_CLOSE
    if comment:
        out.append(("COMMENT", comment))
    out += [(APP + k, v) for k, v in app.items()]
    return out


def encode_field(name: str, value: str) -> str:
    return f"<{name}:{len(value.encode('utf-8'))}>{value}"


def encode_record(fields: Iterable[tuple[str, str]]) -> str:
    return " ".join(encode_field(n, v) for n, v in fields) + " <EOR>\n"


def encode_file(qsos: Iterable[Mapping], *, version: str, created_ms: int) -> str:
    d, t = _date_time(created_ms)
    head = ("Journal de trafic openRemoteTRX\n"
            + "".join(encode_field(n, v) for n, v in (
                ("ADIF_VER", ADIF_VER), ("PROGRAMID", PROGRAM_ID), ("PROGRAMVERSION", version),
                ("CREATED_TIMESTAMP", f"{d} {t}")))
            + " <EOH>\n")
    return head + "".join(encode_record(qso_fields(q)) for q in qsos)


# --- lecture ------------------------------------------------------------------------------------------------

class AdifError(ValueError):
    pass


_TAG = re.compile(rb"<([A-Za-z0-9_]+)(?::(\d+)(?::[A-Za-z])?)?>")


def _ends_field(raw: bytes, pos: int) -> bool:
    return pos >= len(raw) or raw[pos:pos + 1] in (b"<", b" ", b"\t", b"\r", b"\n")


def parse(data: bytes | str) -> tuple[dict[str, str], list[dict[str, str]]]:
    """(en-tête, QSO) ; noms de champs en majuscules. AdifError si un champ déborde de la fin du fichier."""
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    header: dict[str, str] = {}
    records: list[dict[str, str]] = []
    cur: dict[str, str] = {}
    in_header = not raw.lstrip().startswith(b"<")
    pos = 0
    while True:
        m = _TAG.search(raw, pos)
        if not m:
            break
        name = m.group(1).decode("ascii").upper()
        pos = m.end()
        if m.group(2) is None:
            if name == "EOH":
                header, cur, in_header = cur, {}, False
            elif name == "EOR":
                if cur:
                    records.append(cur)
                cur = {}
            continue
        n = int(m.group(2))
        chunk = raw[pos:pos + n]
        if pos + n > len(raw):
            raise AdifError(f"champ {name} plus long que le fichier")
        try:
            value = chunk.decode("utf-8")
            ok = _ends_field(raw, pos + n)
        except UnicodeDecodeError:
            ok = False
        if ok:
            pos += n
        else:  # longueur comptée en caractères par l'autre logiciel
            text = raw[pos:].decode("utf-8", errors="replace")
            value = text[:n]
            pos += len(value.encode("utf-8"))
        cur[name] = value
    if cur and not in_header:
        records.append(cur)
    return header, records


def _ms(date: str, time: str) -> int:
    time = (time or "0000").ljust(6, "0")[:6]
    t = _dt.datetime.strptime(date + time, "%Y%m%d%H%M%S").replace(tzinfo=_dt.timezone.utc)
    return int(t.timestamp() * 1000)


def _num(v: str | None):
    if v in (None, ""):
        return None
    f = float(v)
    return int(f) if f.is_integer() else f


def record_to_qso(r: Mapping[str, str]) -> dict:
    """QSO du journal relu d'un enregistrement ADIF (le nôtre ou celui d'un autre logiciel)."""
    freq = round(float(r["FREQ"]) * 1e6) if r.get("FREQ") else None
    app = {k[len(APP):]: v for k, v in r.items() if k.startswith(APP)}
    activity = app.pop("ACTIVITY", None) or (model.activity_of(freq) if freq else "ra")
    q: dict = {"id": app.pop("QSO_ID", None), "activity": activity, "call": r["CALL"],
               "time_on_ms": _ms(r["QSO_DATE"], r.get("TIME_ON", "")), "freq_hz": freq,
               "mode": r.get("MODE")}
    if r.get("SUBMODE"):
        q["submode"] = r["SUBMODE"]
    if r.get("TIME_OFF"):
        q["time_off_ms"] = _ms(r.get("QSO_DATE_OFF") or r["QSO_DATE"], r["TIME_OFF"])
    if r.get("FREQ_RX"):
        q["freq_rx_hz"] = round(float(r["FREQ_RX"]) * 1e6)
    for key, name in (("tx_pwr_w", "TX_PWR"), ("rx_pwr_w", "RX_PWR")):
        if r.get(name):
            q[key] = _num(r[name])
    for key, name in _TEXT:
        if r.get(name) not in (None, ""):
            q[key] = r[name]
    comment = r.get("COMMENT", "")
    i = comment.rfind(COPY_OPEN)
    if i >= 0 and comment.endswith(COPY_CLOSE) and q["id"]:
        comment = comment[:i]
    if comment:
        q["comment"] = comment
    app.pop("BAND", None)
    if app:
        q["app"] = app
    return q
