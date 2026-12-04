# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Vecteurs du journal de trafic (tests/protocol/journal_vectors.json).

Entrées FIXES et résultats de la station : relus par les tests de la station, puis par ceux de l'application
(lot J2) et de la page (lot J5), qui doivent rendre les mêmes résultats. Refabriquer :
python -m trxstation.journal.vectors
"""
from __future__ import annotations

import json
from pathlib import Path

from . import adif, geo, model, probable

OUTPUT = Path(__file__).resolve().parents[2] / "tests" / "protocol" / "journal_vectors.json"
MY_GRID = "IN87kq"

LOCATORS = ["IL18", "PM95", "JN18eu", "in88gs", "FN31pr", "IN87kq", "KO85", "JJ00aa", "XX00", "IN8", ""]
FREQS = [137000, 1840000, 3573000, 3450000, 5357000, 6650000, 7074000, 14195000, 14350000, 18100000,
         26965000, 27555000, 28074000, 50313000, 145500000, 433500000]
MODES = [("USB", None), ("PKTUSB", None), ("LSB", None), ("PKTLSB", None), ("AM", None), ("FM", None),
         ("PKTFM", None), ("CW", None), ("CWR", None), ("RTTY", None), ("USB", "FT8"), ("PKTUSB", "FT4"),
         ("USB", "FREEDV"), ("USB", "psk31"), ("XYZ", None), ("USB", "INCONNU")]
CALLS = [("f4abc", "ra"), ("F4ABC/P", "ra"), (" ea8 xyz ", "ra"), ("F/EA8XYZ/P", "ra"), ("TM2026XYZ/P", "ra"),
         ("JA1ABC", "ra"), ("3DA0RU", "ra"), ("F4AB-C", "ra"), ("ABCDEFGHIJKLMNOPQRSTU", "ra"), ("", "ra"),
         ("14 ALFA TANGO 123 OPERATEUR", "cb"), ("14at123", "cb"), ("  14  AT   123 ", "cb"),
         ("1AT001/MM", "cb"), ("14AT123!", "cb"), ("É14", "cb"), ("A" * 65, "cb")]
T0 = 1_788_000_000_000  # 2026-08-29 10:40:00 UTC

DUPS = [
    ("même QSO 2 min plus tard", {"call": "F4ABC", "time_on_ms": T0, "freq_hz": 14195000, "mode": "SSB"},
     {"call": "F4ABC/P", "time_on_ms": T0 + 120_000, "freq_hz": 14250000, "mode": "SSB"}),
    ("6 min plus tard", {"call": "F4ABC", "time_on_ms": T0, "freq_hz": 14195000, "mode": "SSB"},
     {"call": "F4ABC", "time_on_ms": T0 + 360_000, "freq_hz": 14195000, "mode": "SSB"}),
    ("autre bande", {"call": "F4ABC", "time_on_ms": T0, "freq_hz": 14195000, "mode": "SSB"},
     {"call": "F4ABC", "time_on_ms": T0, "freq_hz": 7100000, "mode": "SSB"}),
    ("autre mode", {"call": "F4ABC", "time_on_ms": T0, "freq_hz": 14195000, "mode": "SSB"},
     {"call": "F4ABC", "time_on_ms": T0, "freq_hz": 14195000, "mode": "CW"}),
    ("CB à 5 kHz", {"activity": "cb", "call": "14 AT 123", "time_on_ms": T0, "freq_hz": 27555000, "mode": "SSB"},
     {"activity": "cb", "call": "14AT123", "time_on_ms": T0 + 60_000, "freq_hz": 27560000, "mode": "SSB"}),
    ("CB à 20 kHz", {"activity": "cb", "call": "14AT123", "time_on_ms": T0, "freq_hz": 27555000, "mode": "SSB"},
     {"activity": "cb", "call": "14AT123", "time_on_ms": T0, "freq_hz": 27575000, "mode": "SSB"}),
    ("RA et CB", {"activity": "ra", "call": "F4ABC", "time_on_ms": T0, "freq_hz": 27555000, "mode": "SSB"},
     {"activity": "cb", "call": "F4ABC", "time_on_ms": T0, "freq_hz": 27555000, "mode": "SSB"}),
]

# (nom, seuils modifiés, événements : ["on", t, hz, mode] / ["off", t] / ["tick", t])
SCENARIOS = [
    ("QSO en deux passages", {}, [["on", 0, 14195000, "USB"], ["off", 20], ["on", 60, 14195200, "USB"],
                                  ["off", 90], ["tick", 700], ["tick", 700]]),
    ("appel sans réponse", {}, [["on", 0, 14195000, "USB"], ["off", 30], ["tick", 700]]),
    ("appuis brefs ignorés", {}, [["on", 0, 7100000, "LSB"], ["off", 0.4], ["on", 5, 7100000, "LSB"],
                                  ["off", 5.5], ["tick", 700]]),
    ("deux émissions sans réception", {}, [["on", 0, 7100000, "LSB"], ["off", 10], ["on", 11, 7100000, "LSB"],
                                           ["off", 20], ["tick", 700]]),
    ("QSY ferme le brouillon", {}, [["on", 0, 14195000, "USB"], ["off", 10], ["on", 30, 14195000, "USB"],
                                    ["off", 40], ["on", 50, 14250000, "USB"], ["off", 60]]),
    ("changement de mode", {}, [["on", 0, 14195000, "USB"], ["off", 10], ["on", 30, 14195000, "CW"],
                                ["off", 40]]),
    ("trois passages, mise à jour", {}, [["on", 0, 27555000, "USB"], ["off", 10], ["on", 30, 27555000, "USB"],
                                         ["off", 40], ["on", 70, 27555000, "USB"], ["off", 85]]),
    ("un seul passage suffit", {"min_passes": 1}, [["on", 0, 14195000, "USB"], ["off", 10]]),
    ("fonction coupée", {"enabled": False}, [["on", 0, 14195000, "USB"], ["off", 10],
                                             ["on", 30, 14195000, "USB"], ["off", 40]]),
]

QSOS = [
    {"id": "0b5e1f2a8c3d4e5f9a0b1c2d3e4f5a6b", "activity": "ra", "call": "EA8XYZ", "time_on_ms": T0,
     "time_off_ms": T0 + 300_000, "freq_hz": 14195000, "mode": "SSB", "submode": "USB", "rst_sent": "59",
     "rst_rcvd": "57", "tx_pwr_w": 100, "station_callsign": "F4XYZ", "operator": "F4XYZ",
     "my_gridsquare": "IN87kq", "name": "Juan", "qth": "Las Palmas", "gridsquare": "IL18", "rig": "Icom IC-7300",
     "rx_pwr_w": 500, "comment": "Très bon signal, QSB", "app": {"AMP_W": "500", "ANTENNA": "Yagi 3 él."}},
    {"id": "1c6f2a3b9d4e5f6a0b1c2d3e4f5a6b7c", "activity": "ra", "call": "TM2026XYZ/P", "time_on_ms": T0 + 3_600_000,
     "freq_hz": 7100500, "freq_rx_hz": 7095000, "mode": "SSB", "submode": "LSB", "rst_sent": "59", "rst_rcvd": "59",
     "station_callsign": "F4XYZ", "pota_ref": "FR-0001", "sig": "DFCF", "sig_info": "56-001"},
    {"id": "2d7a3b4c0e5f6a7b1c2d3e4f5a6b7c8d", "activity": "cb", "call": "14 ALFA TANGO 123 OPERATEUR",
     "time_on_ms": T0 + 7_200_000, "time_off_ms": T0 + 7_500_000, "freq_hz": 27555000, "mode": "SSB",
     "submode": "USB", "rst_sent": "59", "rst_rcvd": "58", "tx_pwr_w": 10, "station_callsign": "14 XY 001",
     "comment": "Groupe Alfa Tango, division 14", "app": {"ORIGIN": "probable"}},
    {"id": "3e8b4c5d1f6a7b8c2d3e4f5a6b7c8d9e", "activity": "ra", "call": "JA1ABC", "time_on_ms": T0 + 9_000_000,
     "freq_hz": 14075500, "mode": "FT8", "rst_sent": "-12", "rst_rcvd": "-15", "tx_pwr_w": 30, "gridsquare": "PM95"},
]


def run_scenario(over: dict, events: list) -> list[dict]:
    tr = probable.Tracker(probable.Thresholds(**over))
    out = []
    for ev in events:
        if ev[0] == "on":
            res = tr.tx_on(ev[1], ev[2], ev[3])
        elif ev[0] == "off":
            res = tr.tx_off(ev[1])
        else:
            res = tr.tick(ev[1])
        out.append([{"event": kind, "freq_hz": d.freq_hz, "mode": d.mode, "time_on": d.time_on,
                     "time_off": d.time_off, "passes": d.passes} for kind, d in res])
    return out


def build() -> dict:
    return {
        "protocole": "journal de trafic openRemoteTRX (docs/protocole-journal.md). Fabriqué par "
                     "python -m trxstation.journal.vectors : ne pas modifier à la main.",
        "locators": {"depuis": MY_GRID, "cas": [
            {"locator": g, "normalise": geo.normalize_locator(g), "distance_km": geo.distance_km(MY_GRID, g),
             "azimut": geo.azimuth_deg(MY_GRID, g)} for g in LOCATORS]},
        "frequences": [{"freq_hz": f, "bande_adif": model.adif_band(f), "activite": model.activity_of(f),
                        "bande_cb": model.cb_band(f)} for f in FREQS],
        "modes": [{"mode_poste": m, "decode": d, "adif": list(model.adif_mode(m, d) or []) or None,
                   "report": model.default_rst((model.adif_mode(m, d) or (None,))[0])} for m, d in MODES],
        "indicatifs": [{"saisie": c, "activite": a, "enregistre": (n := model.normalize_call(c, a)),
                        "forme_ra": model.ra_call_looks_valid(n) if (n and a == "ra") else None,
                        "base": model.base_call(n, a) if n else None} for c, a in CALLS],
        "doublons": [{"nom": n, "a": a, "b": b, "doublon": model.same_qso(a, b)} for n, a, b in DUPS],
        "qso_probables": {"seuils_par_defaut": {k: getattr(probable.Thresholds(), k) for k in (
            "enabled", "min_tx_s", "min_passes", "min_rx_s", "freq_tol_hz", "close_after_s")},
            "scenarios": [{"nom": n, "seuils": o, "evenements": e, "resultats": run_scenario(o, e)}
                          for n, o, e in SCENARIOS]},
        "adif": [{"qso": q, "champs": adif.qso_fields(q), "enregistrement": adif.encode_record(adif.qso_fields(q))}
                 for q in QSOS],
    }


def main() -> None:
    OUTPUT.write_bytes((json.dumps(build(), ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    print(f"écrit : {OUTPUT}")


if __name__ == "__main__":
    main()
