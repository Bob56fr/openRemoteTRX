#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Fabrique la liste des postes de l'installation express (docs/installation-express-cahier-des-charges.md § 4.1).

    python scripts/build_express_list.py              fabrique (ou laisse) la liste, sans signature
    python scripts/build_express_list.py --signer     puis la SIGNE (clé et phrase secrète des mises à jour)
    python scripts/build_express_list.py --signer --cle F    clé privée ailleurs que l'emplacement par défaut

Sources (jamais la liste écrite à la main) :
- postes QUALIFIÉS : section [express] des fiches techniques `trxstation/rigspec/models/<numéro>.toml` avec
  `qualified = true` ; refusé si la fiche publique du même poste (`docs/postes/donnees/`) n'a pas le verdict ★ GO ou
  GO avec réserve (scripts/build_rigs_doc.verdict) ;
- postes POTENTIELLEMENT COMPATIBLES : `docs/postes/usb-integre.toml`, [[usb]] (un seul câble), moins les postes
  qualifiés et ceux dont la fiche publique dit NO-GO.

Écrit `docs/site/express/postes.json` (publié par GitHub Pages, lu par les stations) et sa copie de secours
`trxstation/express/postes.json` (livrée avec la station), octet pour octet identiques. Le numéro `seq` ne monte que
si la liste des postes change ; une liste changée perd sa signature : la refaire avec --signer (tests/test_express.py
refuse une signature qui ne correspond plus).
"""
from __future__ import annotations

import argparse
import datetime
import getpass
import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from trxstation import express  # noqa: E402

PUBLISHED = ROOT / "docs" / "site" / "express" / "postes.json"
SHIPPED = ROOT / "trxstation" / "express" / "postes.json"
USB_FILE = ROOT / "docs" / "postes" / "usb-integre.toml"
GOOD_VERDICTS = ("go", "go_reserve")


class ListError(Exception):
    pass


def collect(root: Path = ROOT) -> list[express.ListedRig]:
    """Postes de la liste, d'après les sources ; ListError si une source est incohérente."""
    import build_rigs_doc as doc

    fiches = {r["poste"].get("hamlib_model"): r for r in doc.load_rigs(root / "docs" / "postes" / "donnees")}
    usb = tomllib.loads((root / "docs" / "postes" / "usb-integre.toml").read_text(encoding="utf-8"))
    names = {e["hamlib_model"]: f"{e['fabricant']} {e['modele']}" for g in ("usb", "cat_seule")
             for e in usb.get(g, []) if isinstance(e.get("hamlib_model"), int)}
    problems: list[str] = []
    rigs: list[express.ListedRig] = []
    qualified: set[int] = set()
    try:
        sections = express.sections(root / "trxstation" / "rigspec" / "models")
    except express.ExpressError as exc:
        raise ListError(str(exc)) from exc
    for model, section in sorted(sections.items()):
        if not section.qualified:
            continue
        fiche = fiches.get(model)
        if fiche is None:
            problems.append(f"{model} : qualified = true sans fiche publique dans docs/postes/donnees/")
            continue
        verdict = doc.verdict(fiche)["verdict"]
        if verdict not in GOOD_VERDICTS:
            problems.append(f"{model} ({fiche['id']}) : qualified = true mais verdict public « {verdict} » "
                            "(★ GO ou GO avec réserve exigé) : retirer qualified ou corriger la fiche")
            continue
        name = names.get(model) or f"{fiche['poste']['fabricant']} {fiche['poste']['modele']}"
        rigs.append(express.ListedRig(model, name, "qualifie", section.station_min, express=section))
        qualified.add(model)
    station_min = usb.get("express_station_min", "")
    if not express.VERSION_RE.fullmatch(str(station_min)):
        problems.append("usb-integre.toml : express_station_min = version « X.Y.Z »")
    for entry in usb.get("usb", []):
        model = entry.get("hamlib_model")
        if not isinstance(model, int) or model in qualified or entry.get("express", True) is False:
            continue                                     # express = false : installation guidée seulement
        fiche = fiches.get(model)
        if fiche is not None and doc.verdict(fiche)["verdict"] == "no_go":
            continue                                     # essayé et refusé : installation guidée seulement
        ident = "civ" if "civ_address" in entry else "ascii" if "cat_id" in entry else ""
        rigs.append(express.ListedRig(model, f"{entry['fabricant']} {entry['modele']}", "compatible",
                                      str(station_min), ident=ident, civ_address=entry.get("civ_address", 0),
                                      cat_id=entry.get("cat_id", ""),
                                      a_confirmer=bool(entry.get("a_confirmer", False))))
    if problems:
        raise ListError("\n".join(problems))
    rigs.sort(key=lambda r: (r.category != "qualifie", r.model))
    text = express.dumps(1, "2000-01-01", rigs)
    try:
        express.parse_list(text)                          # la station doit pouvoir la lire
    except express.ExpressError as exc:
        raise ListError(f"liste fabriquée illisible par la station : {exc}") from exc
    return rigs


def rigs_part(text: str) -> list:
    return json.loads(text)["rigs"]


def render(rigs: list[express.ListedRig], current: str | None, today: str) -> str:
    """Texte de la liste : seq et date gardés si les postes n'ont pas changé, sinon seq + 1 et date du jour."""
    fresh = express.dumps(1, today, rigs)
    if current is None:
        return fresh
    old = json.loads(current)
    if old.get("rigs") == rigs_part(fresh):
        return express.dumps(old["seq"], old["date"], rigs)
    return express.dumps(int(old["seq"]) + 1, today, rigs)


def _read(path: Path) -> str | None:
    return path.read_bytes().replace(b"\r\n", b"\n").decode("utf-8") if path.is_file() else None


def stale(root: Path = ROOT) -> list[str]:
    """Problèmes de la liste publiée (vide = à jour) : postes changés, copies différentes, signature périmée."""
    published, shipped = root / PUBLISHED.relative_to(ROOT), root / SHIPPED.relative_to(ROOT)
    out: list[str] = []
    try:
        rigs = collect(root)
    except ListError as exc:
        return [str(exc)]
    current = _read(published)
    if current is None:
        return [f"{published.relative_to(root)} absent : python scripts/build_express_list.py"]
    if rigs_part(current) != rigs_part(express.dumps(1, "2000-01-01", rigs)):
        out.append("liste des postes périmée : python scripts/build_express_list.py (puis --signer)")
    if _read(shipped) != current:
        out.append(f"{shipped.relative_to(root)} différent de la liste publiée : python scripts/build_express_list.py")
    sig = published.with_name(published.name + ".sig")
    if sig.is_file():
        try:
            express.verify_list(current.encode("utf-8"), sig.read_text(encoding="utf-8"))
        except express.ExpressError as exc:
            out.append(f"signature de la liste périmée ({exc}) : python scripts/build_express_list.py --signer")
    return out


def write(root: Path = ROOT, today: str | None = None) -> tuple[str, bool]:
    """Écrit les deux copies ; (texte, changé)."""
    published, shipped = root / PUBLISHED.relative_to(ROOT), root / SHIPPED.relative_to(ROOT)
    current = _read(published)
    text = render(collect(root), current, today or datetime.date.today().isoformat())
    changed = text != current
    for path in (published, shipped):
        if _read(path) != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))
    sig = published.with_name(published.name + ".sig")
    if changed and sig.is_file():
        sig.unlink()                                     # signature d'une autre liste : à refaire
    return text, changed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="build_express_list", description="Liste des postes de l'installation express")
    ap.add_argument("--signer", action="store_true", help="signer la liste (clé et phrase secrète des mises à jour)")
    ap.add_argument("--cle", type=Path, default=None, help="clé privée de signature (hors du dépôt)")
    args = ap.parse_args(argv)
    try:
        text, changed = write()
    except ListError as exc:
        print("Liste NON fabriquée :\n" + str(exc), file=sys.stderr)
        return 1
    seq = json.loads(text)["seq"]
    print(f"Liste des postes : seq {seq}, {len(rigs_part(text))} poste(s)" + (" (CHANGÉE)" if changed else ""))
    if not args.signer:
        if not PUBLISHED.with_name(PUBLISHED.name + ".sig").is_file():
            print("Pas encore signée : python scripts/build_express_list.py --signer")
        return 0
    import build_debian_zip as zipper
    from trxstation.update.keyfile import default_key_path
    key = args.cle or default_key_path()
    try:
        sig = zipper.sign(PUBLISHED, str(seq), key, lambda: getpass.getpass("Phrase secrète : ").encode("utf-8"))
    except zipper.SigningError as exc:
        print(f"Signature impossible : {exc}", file=sys.stderr)
        return 1
    express.verify_list(PUBLISHED.read_bytes(), sig.read_text(encoding="utf-8"))
    print(f"Signée : {sig.relative_to(ROOT)} (seq {seq}) ; à committer avec la liste")
    return 0


if __name__ == "__main__":
    sys.exit(main())
