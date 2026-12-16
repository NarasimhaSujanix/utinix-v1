"""Render a playbook Markdown file to a styled A4 PDF (one source, two formats).

    python3 docs/playbook/render.py docs/playbook/lourdu-raju-e2e-playbook.md

Needs the `markdown` package and Google Chrome (headless print). Writes <name>.pdf next to the
Markdown. The HTML is a temporary file; the Markdown stays the only source.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

import markdown

CSS = """
@page { size: A4; margin: 15mm 16mm 16mm; }
:root { --ink:#0B0D12; --text:#2A2F3A; --muted:#6B7280; --faint:#9AA1AD; --line:#E6E8EC;
        --soft:#F5F6F8; --accent:#0E9F6E; --warn:#D97706; --done:#2F6FEB; }
body { font-family: "Inter", system-ui, sans-serif; color: var(--text); font-size: 9.2pt;
       line-height: 1.5; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
h1 { font-size: 22pt; font-weight: 650; color: var(--ink); letter-spacing: -.02em; margin: 0 0 2mm; }
h1 + p { color: var(--muted); }
h2 { font-size: 13pt; font-weight: 650; color: var(--ink); margin: 7mm 0 2mm; padding-top: 3mm;
     border-top: 1px solid var(--line); break-after: avoid; }
h2 .st { font-size: 7pt; letter-spacing: .08em; padding: .6mm 2mm; border-radius: 4mm;
         vertical-align: middle; margin-left: 2mm; }
.st-done { background: #EAF1FE; color: var(--done); }
.st-next { background: #E7F6F0; color: var(--accent); }
.st-me { background: #FDF3E6; color: var(--warn); }
.st-later { background: var(--soft); color: var(--muted); }
strong { color: var(--ink); font-weight: 600; }
a { color: #1D4ED8; text-decoration: none; word-break: break-all; }
code { font-family: "JetBrains Mono", ui-monospace, monospace; font-size: 7.8pt;
       background: var(--soft); padding: .2mm 1mm; border-radius: 1mm; color: var(--ink); }
pre { background: #FAFAFB; border: 1px solid var(--line); border-radius: 2mm; padding: 2.5mm 3mm;
      white-space: pre-wrap; break-inside: avoid; }
pre code { background: none; padding: 0; font-size: 7.4pt; }
table { width: 100%; border-collapse: collapse; font-size: 8.2pt; margin: 2mm 0 3mm;
        break-inside: auto; }
th { font-size: 7pt; letter-spacing: .06em; text-transform: uppercase; color: var(--muted);
     text-align: left; border-bottom: 1px solid var(--ink); padding: 1.4mm 2mm 1.4mm 0; }
td { border-bottom: 1px solid var(--line); padding: 1.4mm 2mm 1.4mm 0; vertical-align: top; }
tr { break-inside: avoid; }
ul, ol { padding-left: 5mm; margin: 1mm 0 2mm; }
li { margin: .6mm 0; }
"""

STATUS = {
    "DONE": "st-done",
    "NEXT": "st-next",
    "MY ACTIONS NEEDED": "st-me",
    "LATER": "st-later",
}


def _badge(match: re.Match[str]) -> str:
    title, status = match.group(1), match.group(2)
    css = next((c for k, c in STATUS.items() if status.startswith(k)), "st-later")
    return f"<h2>{title}<span class='st {css}'>{status}</span></h2>"


def main(src: str) -> None:
    path = Path(src)
    body = markdown.markdown(
        path.read_text(encoding="utf-8"), extensions=["tables", "fenced_code", "sane_lists"]
    )
    # "Stage 5 · Open to the office · MY ACTIONS NEEDED": the status is after the LAST " · ".
    body = re.sub(r"<h2>(.+) · ([A-Z][A-Z ]+[^<]*)</h2>", _badge, body)
    html = f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head>"
    html += f"<body>{body}</body></html>"
    out = path.with_suffix(".pdf")
    with tempfile.NamedTemporaryFile("w", suffix=".html", encoding="utf-8", delete=False) as tmp:
        tmp.write(html)
    subprocess.run(  # noqa: S603 - fixed binary, paths we built
        [
            "google-chrome",
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--print-to-pdf={out}",
            f"file://{tmp.name}",
        ],
        check=True,
        capture_output=True,
    )
    Path(tmp.name).unlink()
    sys.stdout.write(f"wrote {out}\n")


if __name__ == "__main__":
    main(sys.argv[1])
