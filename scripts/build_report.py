"""Build docs/report/project_report.pdf: the project report, the milestone reports, the
versions, and the end-term report (docs/endterm/I16_Endterm_Report.pdf) appended in full.

The Markdown is converted to HTML by a small converter (headings, paragraphs, lists,
tables, fenced code, bold, italics, inline code, links: what the reports use), printed to
PDF by a locally installed Edge or Chrome in headless mode, and merged with the end-term
report by pypdf. Nothing is downloaded. Run it with a Python that has pypdf:

    python scripts/build_report.py
"""

from __future__ import annotations

import html
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "report"
BROWSERS = [
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
]


def inline(text: str) -> str:
    out = html.escape(text, quote=False)
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"(?<![*\w])\*([^*\s][^*]*?)\*(?!\w)", r"<em>\1</em>", out)
    out = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', out)
    return out


def table(rows: list[str]) -> str:
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    head, body = cells[0], [r for r in cells[2:]]
    out = ["<table><thead><tr>", *(f"<th>{inline(c)}</th>" for c in head), "</tr></thead><tbody>"]
    for r in body:
        out += ["<tr>", *(f"<td>{inline(c)}</td>" for c in r), "</tr>"]
    out.append("</tbody></table>")
    return "".join(out)


def convert(md: str, shift: int = 0) -> str:
    """Markdown to HTML; ``shift`` demotes headings (an appended document's # becomes ##)."""
    lines = md.splitlines()
    out: list[str] = []
    para: list[str] = []
    stack: list[tuple[str, int]] = []  # open lists: (tag, indent)
    i = 0

    def flush() -> None:
        if para:
            out.append(f"<p>{inline(' '.join(para))}</p>")
            para.clear()

    def close_lists(indent: int = -1) -> None:
        while stack and stack[-1][1] > indent:
            out.append(f"</li></{stack.pop()[0]}>")

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            flush()
            close_lists()
            block = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            out.append(f"<pre>{html.escape(chr(10).join(block))}</pre>")
            i += 1
            continue
        if stripped.startswith("|"):
            flush()
            close_lists()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i])
                i += 1
            out.append(table(rows))
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if m:
            flush()
            close_lists()
            level = min(6, len(m.group(1)) + shift)
            out.append(f"<h{level}>{inline(m.group(2))}</h{level}>")
            i += 1
            continue
        if stripped == "---":
            flush()
            close_lists()
            i += 1
            continue
        m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", line)
        if m:
            flush()
            indent = len(m.group(1))
            tag = "ol" if m.group(2)[0].isdigit() else "ul"
            if stack and stack[-1][1] == indent:
                out.append("</li>")
            elif not stack or stack[-1][1] < indent:
                out.append(f"<{tag}>")
                stack.append((tag, indent))
            else:
                close_lists(indent)
                out.append("</li>")
            out.append(f"<li>{inline(m.group(3))}")
            i += 1
            continue
        if not stripped:
            flush()
            if not (i + 1 < len(lines) and re.match(r"^\s*([-*]|\d+\.)\s+", lines[i + 1])):
                close_lists()
            i += 1
            continue
        if stack and line.startswith(" "):
            out.append(" " + inline(stripped))  # continuation of a list item
        else:
            close_lists()
            para.append(stripped)
        i += 1
    flush()
    close_lists()
    return "\n".join(out)


CSS = """
@page { size: A4; margin: 18mm 16mm 18mm 16mm; }
body { font-family: "Segoe UI", Arial, sans-serif; font-size: 10.2pt; line-height: 1.45; color: #1b1f24; }
h1 { font-size: 21pt; margin: 0 0 4pt; color: #0b3d5c; }
h2 { font-size: 15pt; margin: 18pt 0 6pt; color: #0b3d5c; border-bottom: 1.5px solid #c9d6e0; padding-bottom: 3pt; }
h3 { font-size: 12pt; margin: 14pt 0 4pt; color: #12507a; }
h4 { font-size: 10.8pt; margin: 10pt 0 3pt; }
p { margin: 4pt 0 6pt; }
ul, ol { margin: 3pt 0 6pt 16pt; padding: 0; }
li { margin: 1.5pt 0; }
code { font-family: Consolas, monospace; font-size: 9pt; background: #f1f4f7; padding: 0 2px; border-radius: 2px; }
pre { font-family: Consolas, monospace; font-size: 8.2pt; background: #f5f7f9; border: 1px solid #dde3e8;
      padding: 7pt; white-space: pre; overflow: hidden; page-break-inside: avoid; line-height: 1.3; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0 10pt; font-size: 9pt; page-break-inside: auto; }
th, td { border: 1px solid #ccd6de; padding: 3pt 5pt; vertical-align: top; text-align: left; }
th { background: #e8eff5; }
tr { page-break-inside: avoid; }
.cover { margin: 40mm 0 0; }
.cover .sub { font-size: 12.5pt; color: #34495e; margin-top: 6pt; }
.cover .meta { margin-top: 26pt; font-size: 10pt; color: #445; }
.break { page-break-before: always; }
"""


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False).stdout.strip()


def _packages() -> dict[str, str]:
    """Package versions of the project environment (uv), whatever Python runs this."""
    out = subprocess.run(
        ["uv", "pip", "list", "--format", "json"], cwd=ROOT, capture_output=True, text=True, check=False
    ).stdout
    try:
        return {p["name"].lower(): p["version"] for p in json.loads(out)}
    except (json.JSONDecodeError, KeyError, TypeError):
        return {}


def versions() -> str:
    commits = git("log", "--pretty=format:%h|%ad|%s", "--date=short").splitlines()
    rows = ["| Commit | Date | Message |", "|---|---|---|"]
    rows += [f"| `{h}` | {d} | {m} |" for h, d, m in (c.split("|", 2) for c in commits)]
    installed = _packages()
    py = subprocess.run(["uv", "run", "python", "--version"], cwd=ROOT, capture_output=True, text=True).stdout
    pkgs = ["| Package | Version |", "|---|---|", f"| Python | {py.split()[-1] if py else sys.version.split()[0]} |"]
    for name in ("ortools", "simpy", "pydantic", "numpy", "pyyaml", "pytest", "hypothesis", "ruff", "mypy"):
        if name in installed:
            pkgs.append(f"| {name} | {installed[name]} |")
    project = re.search(r'^version\s*=\s*"([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    head = git("rev-parse", "--short", "HEAD")
    text = [
        "# Versions",
        f"Project `nshtn` version {project.group(1) if project else '?'}, repository at commit `{head}`.",
        "## Commit history",
        *rows,
        "## Toolchain",
        *pkgs,
    ]
    return "\n".join(text)


def main() -> None:
    report = (ROOT / "docs" / "PROJECT_REPORT.md").read_text(encoding="utf-8")
    milestones = (ROOT / "REPORTS.md").read_text(encoding="utf-8")
    title, _, rest = report.partition("\n")
    body = [
        '<div class="cover">',
        f"<h1>{inline(title.lstrip('# ').strip())}</h1>",
        '<div class="sub">Domain C (hub apron turnaround) and the v3 repair pipeline</div>',
        f'<div class="meta">B.Tech project, IIT Delhi<br>Milestones M0 to M4<br>Generated {date.today():%d %B %Y}'
        f" from commit <code>{git('rev-parse', '--short', 'HEAD')}</code></div>",
        "</div>",
        '<div class="break"></div>',
        convert(rest),
        '<div class="break"></div>',
        convert(versions(), shift=1),
        '<div class="break"></div>',
        "<h2>Appendix: milestone reports (REPORTS.md)</h2>",
        convert(milestones.partition("\n")[2], shift=1),
    ]
    OUT.mkdir(parents=True, exist_ok=True)
    page = OUT / "project_report.html"
    page.write_text(
        f'<!doctype html><html><head><meta charset="utf-8"><title>Project report</title><style>{CSS}</style>'
        f"</head><body>{''.join(body)}</body></html>",
        encoding="utf-8",
    )
    browser = next((b for b in BROWSERS if b.exists()), None)
    if browser is None:
        sys.exit(f"wrote {page}; no Edge or Chrome found to print it to PDF")
    pdf = OUT / "project_report.pdf"
    subprocess.run(
        [
            str(browser),
            "--headless=new",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf}",
            page.as_uri(),
        ],
        check=True,
        capture_output=True,
        timeout=180,
    )
    endterm = ROOT / "docs" / "endterm" / "I16_Endterm_Report.pdf"
    if endterm.exists():
        from pypdf import PdfReader, PdfWriter

        writer = PdfWriter()
        for source in (pdf, endterm):
            for p in PdfReader(source).pages:
                writer.add_page(p)
        with pdf.open("wb") as fh:
            writer.write(fh)
    print(f"wrote {page} and {pdf}")


if __name__ == "__main__":
    main()
