#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Ticket pour Hamlib (en anglais, Markdown) à partir des rapports de l'ESSAI CIBLÉ de l'Autotest (étape 553).

    python scripts/hamlib_issue.py RAPPORT_A.json [RAPPORT_B.json] [-o ticket.md]

RAPPORT_A : essai « comp » en mode A (octets CAT directs, sans Hamlib) ; RAPPORT_B : le même essai en mode B
(Hamlib, journal CAT de rigctld). L'un ou l'autre peut manquer. Le correctif proposé dépend de ce que l'OPÉRATEUR a
vu sur le poste après chaque écriture (mode A) : sans observation concluante, aucun correctif n'est proposé.

Rien n'est envoyé : le texte est écrit pour être relu puis publié par l'utilisateur (ticket GitHub ou liste
hamlib-developer). Contenu public : ni port, ni machine, ni numéro de série (les rapports n'en ont pas).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SEEN = {"marche": "ON", "arret": "OFF", "?": "not seen", None: "no answer"}

PATCH_01 = """\
--- a/rigs/yaesu/newcat.c
+++ b/rigs/yaesu/newcat.c
@@ newcat_set_func(), case RIG_FUNC_COMP @@
         if (is_ft891 || is_ft991 || is_ft710 || is_ftdx1200 || is_ftdx3000
+                || is_ftdx10
                 || is_ftdx101d
                 || is_ftdx101mp)
         {
             SNPRINTF(priv->cmd_str, sizeof(priv->cmd_str), "PR0%d%c", status ? 1 : 0,
@@ newcat_get_func(), case RIG_FUNC_COMP @@
         if (is_ftdx1200 || is_ftdx3000 || is_ft891 || is_ft991
                 || is_ft710
+                || is_ftdx10
                 || is_ftdx101d
                 || is_ftdx101mp)
         {
             SNPRINTF(priv->cmd_str, sizeof(priv->cmd_str), "PR0%c", cat_term);
"""

PATCH_12 = """\
--- a/rigs/yaesu/newcat.c
+++ b/rigs/yaesu/newcat.c
@@ newcat_set_func(), case RIG_FUNC_COMP @@
-        if (is_ft891 || is_ft991 || is_ft710 || is_ftdx1200 || is_ftdx3000
+        if (is_ftdx10)
+        {
+            // FTDX10: PR P1 P2; P1 = 0 (speech processor), P2 = 1 OFF / 2 ON (checked on the radio)
+            SNPRINTF(priv->cmd_str, sizeof(priv->cmd_str), "PR0%d%c", status ? 2 : 1,
+                     cat_term);
+        }
+        else if (is_ft891 || is_ft991 || is_ft710 || is_ftdx1200 || is_ftdx3000
                 || is_ftdx101d
                 || is_ftdx101mp)
@@ newcat_get_func(), case RIG_FUNC_COMP (command) @@
         if (is_ftdx1200 || is_ftdx3000 || is_ft891 || is_ft991
                 || is_ft710
+                || is_ftdx10
                 || is_ftdx101d
                 || is_ftdx101mp)
         {
             SNPRINTF(priv->cmd_str, sizeof(priv->cmd_str), "PR0%c", cat_term);
@@ newcat_get_func(), case RIG_FUNC_COMP (reply) @@
     case RIG_FUNC_COMP:
-        *status = (retfunc[0] == '0') ? 0 : 1;
+        if (is_ftdx10)
+        {
+            *status = (retfunc[0] == '2') ? 1 : 0;    // FTDX10: 1 = OFF, 2 = ON
+        }
+        else
+        {
+            *status = (retfunc[0] == '0') ? 0 : 1;
+        }
         break;
"""


def load(path: str | None) -> dict | None:
    if not path:
        return None
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    probe = data.get("essai_cible")
    if not isinstance(probe, dict) or probe.get("nom") != "comp":
        raise SystemExit(f"{path} : pas un rapport de l'essai ciblé « comp » de l'Autotest.")
    return data


def _ms(value) -> str:
    return "—" if value is None else f"{value} ms"


def _bytes_a(trace: list[dict]) -> str:
    """Trace du mode A (octets directs) : « PR; → ?; »."""
    parts = []
    for item in trace:
        arrow = "→" if item.get("d") == "tx" else "←"
        parts.append(f"{arrow} `{item.get('h', '')}`")
    return " ".join(parts) or "—"


def _bytes_b(action: dict) -> str:
    """Trace du mode B : octets échangés par Hamlib pendant cette commande (journal de rigctld)."""
    frames = []
    for item in action.get("trace") or []:
        for f in (item.get("cat") or {}).get("trames") or []:
            if f.get("source") == "client":
                arrow = "→" if f.get("dir") == "tx" else "←"
                frames.append(f"{arrow} `{f.get('texte', '')}` (+{f.get('ms', 0)} ms)")
    if len(frames) > 12:
        frames = frames[:12] + [f"… ({len(frames) - 12} more)"]
    return " ".join(frames) or "(no bytes in the log)"


def section_b(rep: dict) -> list[str]:
    probe = rep["essai_cible"]
    out = ["## 1. What Hamlib sends (rigctld `-vvvvv -Z`)", "",
           "| rigctld command | result | time | bytes to / from the radio | radio, seen by the operator |",
           "|---|---|---|---|---|"]
    for step in probe.get("etapes") or []:
        seen = SEEN.get(step.get("afficheur"), "—") if "afficheur" in step else "—"
        for i, a in enumerate(step.get("actions") or []):
            result = f"RPRT {a['rprt']}" if a.get("rprt") is not None else a.get("erreur") or a.get("statut")
            if a.get("valeur") is not None:
                result += f", value `{a['valeur']}`"
            shown = seen if i == len(step["actions"]) - 1 else ""
            out.append(f"| `{a.get('envoi')}` | {result} | {_ms(a.get('ms'))} | {_bytes_b(a)} | {shown} |")
    return out + [""]


def section_a(rep: dict) -> list[str]:
    probe = rep["essai_cible"]
    out = ["## 2. What the radio accepts (direct CAT, without Hamlib)", "",
           "Sent by openRemoteTRX-Autotest through the same USB port (Web Serial), one command at a time; each write is "
           "followed by a read of `PR0;`.", "",
           "| sent | answer | time | bytes | radio, seen by the operator |", "|---|---|---|---|---|"]
    for step in probe.get("etapes") or []:
        seen = SEEN.get(step.get("afficheur"), "—") if step.get("code") in ("C2", "C4", "C5", "C6") else ""
        for a in step.get("actions") or []:
            answer = {"ok": f"`{a.get('valeur')}`", "refus": "`?;` (refused)", "delai": "no answer"}.get(a.get("statut"), a.get("statut"))
            out.append(f"| `{a.get('envoi')}` | {answer} | {_ms(a.get('ms'))} | {_bytes_a(a.get('trace') or [])} | {seen} |")
    return out + [""]


def conclusion(a: dict | None, b: dict | None) -> tuple[list[str], str | None]:
    lines = ["## 3. Conclusion", ""]
    patch = None
    if b is not None:
        cb = b["essai_cible"].get("conclusion") or {}
        read = cb.get("lecture") or {}
        if read.get("statut") != "ok":
            lines.append(f"- `u COMP` fails: RPRT {read.get('rprt')} after {_ms(read.get('ms'))}. Hamlib sends `PR;`, the "
                         "radio answers `?;` and newcat retries it as if the radio were busy.")
        if not cb.get("ecriture_agit"):
            lines.append("- `U COMP 1` / `U COMP 0` return RPRT 0 but the speech processor does not follow (seen on the radio).")
    if a is not None:
        ca = a["essai_cible"].get("conclusion") or {}
        codage = ca.get("codage")
        if codage == "1_arret_2_marche":
            lines.append("- The FTDX10 uses `PR0` + `1` (OFF) / `2` (ON), as its CAT manual says; `PR00;` is refused. "
                         "So the `PR0%d` form with 0 / 1 used for the FT-710 / FTDX101 would be WRONG here: `PR01;` "
                         "switches the processor OFF.")
            patch = PATCH_12
        elif codage == "0_arret_1_marche":
            lines.append("- The FTDX10 uses `PR0` + `0` (OFF) / `1` (ON), like the FT-710 / FTDX101 (not what its CAT "
                         "manual says): it only lacks `is_ftdx10` in the two lists of `newcat.c`.")
            patch = PATCH_01
        else:
            lines.append("- The direct test did not show which value switches the processor on: no fix proposed yet.")
        reads = ca.get("lectures") or {}
        if reads.get("PR;", {}).get("statut") == "refus":
            lines.append(f"- Direct `PR;` is refused by the radio (`?;`, {_ms(reads['PR;'].get('ms'))}): the refusal is "
                         "immediate, the 2.4 s come from the busy retries.")
    lines += ["- Suggestion: a definite `?;` to `PR;` could be taken as \"rejected\" "
              "(`question_mark_response_means_rejected`) instead of \"busy\", as already done for some modes.", ""]
    return lines, patch


def build(a: dict | None, b: dict | None) -> str:
    any_rep = b or a
    assert any_rep is not None
    hl = (b or {}).get("poste", {}).get("hamlib") or {}
    out = ["# FTDX10 (model 1042): speech processor (`RIG_FUNC_COMP`) cannot be read nor set", "",
           "## Setup", "",
           f"- Radio: Yaesu FTDX10, CAT over USB (Enhanced COM port), {any_rep.get('poste', {}).get('vitesse') or '?'} baud.",
           f"- Hamlib: {hl.get('version') or '?'} (rigctld, `-C cache_timeout=0`), model 1042"
           + (f", backend status {hl['statut_backend']}" if hl.get("statut_backend") else "") + ".",
           f"- OS: {any_rep.get('systeme') or '?'}. Measured with openRemoteTRX-Autotest "
           f"{any_rep.get('outil', {}).get('version', '?')} (https://github.com/Bob56fr/openRemoteTRX), targeted test "
           "\"comp\": nothing transmitted, the operator reported what the radio shows after each write.", ""]
    if b is not None:
        out += section_b(b)
    if a is not None:
        out += section_a(a)
    lines, patch = conclusion(a, b)
    out += lines
    if patch:
        out += ["## 4. Proposed fix", "",
                "Against the current `rigs/yaesu/newcat.c` (context lines quoted from master; not compiled here):", "",
                "```diff", patch.rstrip("\n"), "```", ""]
    out += ["Full JSON reports (with the raw rigctld log lines) available on request.", ""]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ticket pour Hamlib à partir des rapports de l'essai ciblé « comp ».")
    parser.add_argument("rapports", nargs="+", help="rapports JSON de l'Autotest (mode A et / ou mode B)")
    parser.add_argument("-o", "--output", help="fichier Markdown écrit (sinon : sortie standard)")
    args = parser.parse_args(argv)
    a = b = None
    for path in args.rapports:
        rep = load(path)
        if rep.get("outil", {}).get("mode") == "B":
            b = rep
        else:
            a = rep
    text = build(a, b)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
