# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Page publique « Télécharger pour Windows » (installation express, lot E4b, étape 567 ; cahier § 7.1).

docs/site/telecharger/index.html (français), en/, de/, es/ : lien vers l'installateur EXE de la dernière Release qui
le contient, empreinte SHA-256 et sa vérification, avertissements de Windows expliqués AVANT le téléchargement
(SmartScreen en schéma, Smart App Control dit franchement, antivirus). Textes : docs/telechargement/contenu.toml ;
installateur publié : docs/telechargement/windows.toml (vide = pas encore publié, la page renvoie au zip).

    python scripts/build_download_page.py                                  # refabrique les pages
    python scripts/build_download_page.py --publier dist/openRemoteTRX-Setup-X.Y.Z.exe.sha256 --date AAAA-MM-JJ
                                                                           # après la publication de la Release
tests/test_download_page.py refuse une page périmée.
"""
from __future__ import annotations

import argparse
import html
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTENT = ROOT / "docs" / "telechargement" / "contenu.toml"
PUBLISHED = ROOT / "docs" / "telechargement" / "windows.toml"
OUTPUT = ROOT / "docs" / "site" / "telecharger"
LANGS = ("fr", "en", "de", "es")
REPO = "https://github.com/Bob56fr/openRemoteTRX"
EXE_URL = REPO + "/releases/download/v{version}/{file}"
GUIDE = "https://bob56fr.github.io/openRemoteTRX/guide/{prefix}#p-02"
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SUMS_RE = re.compile(r"^([0-9a-f]{64}) [ *]?openRemoteTRX-Setup-(\d+\.\d+\.\d+)\.exe$")


def load_published(path: Path = PUBLISHED) -> dict:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    version, sha, date = data.get("version", ""), data.get("sha256", ""), data.get("date", "")
    if version or sha or date:
        if not (VERSION_RE.match(version) and SHA_RE.match(sha) and DATE_RE.match(date)):
            raise SystemExit(f"{path.name} : version, sha256 et date attendus ensemble ({version!r}, {sha!r}, {date!r})")
    return {"version": version, "sha256": sha, "date": date}


def load_content(path: Path = CONTENT) -> dict:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    keys = set(data["fr"])
    for lang in LANGS:
        if set(data[lang]) != keys:
            raise SystemExit(f"contenu.toml [{lang}] : clés différentes du français ({set(data[lang]) ^ keys})")
    return data


def _date(text: str, lang: str) -> str:
    if not text:
        return ""
    y, m, d = text.split("-")
    return f"{y}-{m}-{d}" if lang == "en" else f"{d}/{m}/{y}" if lang in ("fr", "es") else f"{d}.{m}.{y}"


def _svg_text(x: int, y: int, text: str, *, size: int = 13, weight: str = "normal", fill: str = "#ffffff",
              width: int = 0) -> str:
    """Texte coupé en lignes de `width` caractères au plus (0 = une ligne)."""
    words, lines, line = text.split(), [], ""
    for word in words:
        if width and line and len(line) + 1 + len(word) > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    lines.append(line)
    spans = "".join(f'<tspan x="{x}" dy="{0 if i == 0 else size + 5}">{html.escape(t)}</tspan>'
                    for i, t in enumerate(lines))
    return (f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
            f'font-family="Segoe UI, system-ui, sans-serif">{spans}</text>')


def smartscreen_svg(t: dict, file: str) -> str:
    """Schéma des deux temps de la fenêtre SmartScreen (pas une capture d'écran), textes de la langue."""
    def panel(dx: int, step: str, second: bool) -> str:
        parts = [f'<g transform="translate({dx},0)">',
                 _svg_text(0, 16, step, size=13, weight="600", fill="#dbe3ee"),
                 '<rect x="0" y="28" width="330" height="250" rx="4" fill="#0b5ea8"/>',
                 _svg_text(18, 62, t["ss_head"], size=17, weight="600", width=30),
                 _svg_text(18, 118, t["ss_body"], size=11, width=52)]
        if second:
            parts += [_svg_text(18, 178, f'{t["ss_app"]} {file}', size=11, width=50),
                      _svg_text(18, 198, t["ss_publisher"], size=11),
                      '<rect x="150" y="226" width="164" height="32" fill="#0b5ea8" stroke="#ffd34d" '
                      'stroke-width="3" rx="2"/>',
                      _svg_text(160, 247, t["ss_run"], size=11, weight="600", width=26),
                      '<rect x="18" y="226" width="120" height="32" fill="#ffffff" fill-opacity="0.15" rx="2"/>',
                      _svg_text(28, 247, t["ss_dont"], size=11)]
        else:
            parts += ['<rect x="12" y="172" width="230" height="26" fill="none" stroke="#ffd34d" stroke-width="3" '
                      'rx="2"/>',
                      _svg_text(20, 190, t["ss_more"], size=12, weight="600"),
                      '<rect x="190" y="226" width="124" height="32" fill="#ffffff" fill-opacity="0.15" rx="2"/>',
                      _svg_text(200, 247, t["ss_dont"], size=11)]
        parts.append("</g>")
        return "".join(parts)
    return (f'<svg class="ss" viewBox="0 0 700 290" role="img" aria-label="{html.escape(t["ss_alt"])}" '
            f'xmlns="http://www.w3.org/2000/svg">{panel(0, t["ss_step1"], False)}'
            f'<path d="M340 150 h20" stroke="#ffd34d" stroke-width="3"/>'
            f'<path d="M356 143 l8 7 l-8 7" fill="none" stroke="#ffd34d" stroke-width="3"/>'
            f'{panel(370, t["ss_step2"], True)}</svg>')


CSS = """
body{margin:0;background:#0f141c;color:#dbe3ee;font:16px/1.55 system-ui,"Segoe UI",sans-serif}
main{max-width:760px;margin:0 auto;padding:24px 18px 48px}
h1{font-size:1.6em;margin:.2em 0 .6em}h2{font-size:1.15em;margin:1.8em 0 .5em;color:#fff}
a{color:#4c9be8}.langs{font-size:.9em;margin-bottom:12px}.langs a,.langs b{margin-right:12px}
.dl{display:inline-block;background:#2f8f4e;color:#fff;text-decoration:none;padding:12px 20px;border-radius:6px;
font-weight:600;margin:8px 0}.dl:hover{background:#38a85c}
.note{background:#1a2230;border-left:4px solid #ffd34d;padding:10px 14px;border-radius:4px}
code,pre{background:#1a2230;border-radius:4px;font-family:Consolas,monospace;font-size:.92em}
pre{padding:10px 12px;overflow-x:auto;white-space:pre-wrap;word-break:break-all}
.ss{width:100%;height:auto;margin:10px 0}.muted{color:#9aa7b8;font-size:.9em}
""".strip()


def render(lang: str, content: dict, published: dict) -> str:
    t = content[lang]
    e = html.escape
    prefix = "" if lang == "fr" else f"{lang}/"
    guide = GUIDE.format(prefix=prefix)
    version = published["version"]
    file = f"openRemoteTRX-Setup-{version}.exe" if version else "openRemoteTRX-Setup-X.Y.Z.exe"
    langs = " ".join(f"<b>{e(content[code]['lang_name'])}</b>" if code == lang else
                     f'<a href="{"../" if lang != "fr" else ""}{"" if code == "fr" else code + "/"}">'
                     f"{e(content[code]['lang_name'])}</a>" for code in LANGS)
    body = [f'<p class="langs">{langs}</p>', f"<h1>{e(t['title'])}</h1>", f"<p>{e(t['intro'])}</p>"]
    if version:
        body += [f"<p><b>{e(t['current'].format(version=version, date=_date(published['date'], lang)))}</b></p>",
                 f'<p><a class="dl" href="{e(EXE_URL.format(version=version, file=file))}">'
                 f"{e(t['button'].format(file=file))}</a></p>"]
    else:
        body.append(f'<p class="note">{e(t["not_yet"])}</p>')
    body.append(f'<p><a href="{e(guide)}">{e(t["guide"])}</a></p>')
    body += [f"<h2>{e(t['why_title'])}</h2>", f"<p>{e(t['why_text'])}</p>",
             f"<h2>{e(t['sha_title'])}</h2>", f"<p>{e(t['sha_text'])}</p>",
             f"<pre>Get-FileHash $HOME\\Downloads\\{e(file)}</pre>"]
    body.append(f"<p>{e(t['sha_expected'])}</p><pre>{published['sha256'].upper()}</pre>" if version
                else f'<p class="muted">{e(t["sha_none"])}</p>')
    body += [f"<h2>{e(t['ss_title'])}</h2>", f"<p>{e(t['ss_text'])}</p>", smartscreen_svg(t, file),
             f"<h2>{e(t['uac_title'])}</h2>", f"<p>{e(t['uac_text'])}</p>",
             f"<h2>{e(t['sac_title'])}</h2>", f"<p>{e(t['sac_text'])}</p>", f"<p>{e(t['sac_choice'])}</p>",
             f"<ul><li>{e(t['sac_off'])}</li><li>{e(t['sac_zip'])}</li></ul>",
             f"<h2>{e(t['av_title'])}</h2>", f"<p>{e(t['av_text'])}</p>",
             f"<h2>{e(t['safety_title'])}</h2>", f'<p class="note">{e(t["safety_text"])}</p>',
             f'<p class="muted"><a href="{REPO}/releases">{e(t["sources"])}</a></p>']
    return ("<!doctype html>\n<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->\n"
            "<!-- Copyright (C) 2026 RF-DIY.COM -->\n"
            f'<html lang="{lang}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{e(t['title'])}</title><style>{CSS}</style></head>\n"
            f"<body><main>\n" + "\n".join(body) + "\n</main></body></html>\n")


def pages(content: dict | None = None, published: dict | None = None) -> dict[Path, str]:
    content = content or load_content()
    published = published or load_published()
    return {OUTPUT / ("" if lang == "fr" else lang) / "index.html": render(lang, content, published) for lang in LANGS}


def publish(sums: Path, date: str) -> None:
    match = SUMS_RE.match(sums.read_text(encoding="ascii").strip())
    if not match or not DATE_RE.match(date):
        raise SystemExit(f"{sums} : ligne « <sha256>  openRemoteTRX-Setup-X.Y.Z.exe » et --date AAAA-MM-JJ attendues")
    sha, version = match.groups()
    text = PUBLISHED.read_text(encoding="utf-8")
    for key, value in (("version", version), ("sha256", sha), ("date", date)):
        text = re.sub(rf'^{key} = ".*"$', f'{key} = "{value}"', text, count=1, flags=re.MULTILINE)
    PUBLISHED.write_text(text, encoding="utf-8")
    print(f"installateur publié : {version} du {date}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Page publique « Télécharger pour Windows »")
    ap.add_argument("--publier", type=Path, metavar="FICHIER.sha256",
                    help="installateur publié dans une Release (fichier .sha256 de build_windows_exe.py)")
    ap.add_argument("--date", default="", help="date de la Release (AAAA-MM-JJ), avec --publier")
    args = ap.parse_args(argv)
    if args.publier:
        publish(args.publier, args.date)
    for path, text in pages().items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        print(f"écrit : {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
