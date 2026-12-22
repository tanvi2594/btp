"""Build the final report PDF (system Python: pypdf, PyYAML; Microsoft Edge or WeasyPrint prints the HTML).

  python scripts/build_final_report.py

Source: docs/final_report/report.md, a Markdown subset with these directives:

  # Chapter title            a numbered chapter (new page); "#* Title" is unnumbered
  ## Section / ### Sub       numbered N.M / N.M.K inside a chapter
  !fig name | caption        docs/final_report/figures/name.svg, numbered Figure N.k
  !diagram name | caption    docs/final_report/diagrams/name.svg (hand-drawn), numbered Figure N.k
  !table name | caption      caption for the pipe table that follows, numbered Table N.k
  !eq name | tex             a display equation (matplotlib mathtext), numbered (N.k);
                             " \\ " starts a new line of the same equation
  {fig:name} {tab:name}      cross-references ("Figure 4.2"); {eq:name} gives "(3.4)"
  [@key] / [@a; @b]          citations, numbered by first use (docs/final_report/references.yaml)
  !pagebreak

Two passes: the first PDF is searched for invisible markers to find the page of every
heading, figure and table; the second fills the contents and the lists with page numbers.
The end-term report is appended as the last appendix.
"""

from __future__ import annotations

import html
import re
import subprocess
import tempfile
import time
from pathlib import Path

import yaml
from pypdf import PdfReader, PdfWriter

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "final_report"
OUT = ROOT / "docs" / "report"
ENDTERM = ROOT / "docs" / "endterm" / "I16_Endterm_Report.pdf"
EDGE = [
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
]

CSS = """
@page { size: A4; margin: 24mm 22mm 22mm 24mm;
  @bottom-center { content: counter(page); font: 10pt Cambria, Georgia, serif; color: #333; } }
@page :first { @bottom-center { content: none; } }
html { font-family: Cambria, Georgia, "Times New Roman", serif; font-size: 11pt; line-height: 1.42; color: #111; }
body { margin: 0; }
p { margin: 0 0 7pt 0; text-align: justify; hyphens: auto; }
.chapter { break-before: page; }
h1 { font-size: 20pt; margin: 0 0 16pt 0; font-weight: bold; line-height: 1.2; }
h1 .label { display: block; font-size: 13pt; font-weight: normal; color: #333; margin-bottom: 6pt; }
h2 { font-size: 13.5pt; margin: 16pt 0 6pt 0; break-after: avoid; }
h3 { font-size: 11.5pt; margin: 12pt 0 5pt 0; break-after: avoid; }
ul, ol { margin: 0 0 7pt 0; padding-left: 20pt; }
li { margin: 0 0 3pt 0; text-align: justify; }
code { font-family: Consolas, "Courier New", monospace; font-size: 9.2pt; }
pre { font-family: Consolas, monospace; font-size: 8.6pt; background: #f6f6f4; padding: 6pt 8pt; border-left: 2pt solid #c3c2b7; white-space: pre-wrap; break-inside: avoid; }
table { border-collapse: collapse; margin: 4pt auto 12pt auto; font-size: 9.2pt; break-inside: auto; }
thead { display: table-header-group; }
tr { break-inside: avoid; }
th { border-top: 1.2pt solid #111; border-bottom: 0.7pt solid #111; padding: 3pt 6pt; text-align: left; vertical-align: bottom; }
td { padding: 2.5pt 6pt; vertical-align: top; text-align: left; }
tbody tr:last-child td { border-bottom: 1.2pt solid #111; }
.caption { font-size: 9.5pt; margin: 4pt 0 10pt 0; text-align: center; }
.caption b { font-weight: bold; }
.tcaption { font-size: 9.5pt; margin: 10pt 0 3pt 0; text-align: center; break-after: avoid; }
figure { margin: 8pt 0 6pt 0; text-align: center; break-inside: avoid; }
figure svg { max-width: 100%; height: auto; }
.mark { font-size: 1px; color: #fff; line-height: 0; }
.title-page { text-align: center; padding-top: 20mm; }
.title-page .t { font-size: 24pt; font-weight: bold; line-height: 1.25; margin-bottom: 20pt; }
.title-page .s { font-size: 13pt; margin: 6pt 0; }
.title-page .gap { height: 22mm; }
.toc { width: 100%; border: none; margin: 0; font-size: 10.5pt; }
.toc td { border: none !important; padding: 1.2pt 0; }
.toc td.n { text-align: right; width: 12mm; }
.toc tr.ch td { font-weight: bold; padding-top: 6pt; }
.toc td.ind { padding-left: 10mm; }
.toc td.lab { white-space: nowrap; padding-right: 3mm; vertical-align: top; }
.abbr td { border: none !important; padding: 1.5pt 10pt 1.5pt 0; }
.refs p { text-align: left; padding-left: 26pt; text-indent: -26pt; font-size: 9.8pt; margin-bottom: 4pt; }
.note { font-size: 9.5pt; color: #333; }
.eq { display: flex; align-items: center; margin: 3pt 0 7pt 0; break-inside: avoid; }
.eq .eqb { flex: 1; display: flex; flex-direction: column; align-items: center; }
.eq .eqb svg { margin: 1pt 0; }
.eq .eqn { width: 14mm; text-align: right; font-size: 10.5pt; }
"""

_EQ_CACHE: dict[tuple[str, str], str] = {}


def equation_svg(tex: str, uid: str) -> str:
    """One line of a display equation as inline SVG: matplotlib's mathtext with STIX fonts,
    glyphs drawn as paths (no font is needed to print). Ids get the prefix ``uid`` so that
    many equations can share one page."""
    key = (tex, uid)
    if key not in _EQ_CACHE:
        import io

        import matplotlib
        from matplotlib.backends.backend_svg import FigureCanvasSVG
        from matplotlib.figure import Figure

        with matplotlib.rc_context({"mathtext.fontset": "stix", "svg.fonttype": "path", "svg.hashsalt": uid}):
            fig = Figure(figsize=(1, 1))
            FigureCanvasSVG(fig)
            # fractions at full size: mathtext's inline \frac shrinks both parts too far to read in print
            fig.text(0, 0, "$" + re.sub(r"\\frac(?=\{)", r"\\dfrac", tex) + "$", fontsize=11.5)
            buf = io.StringIO()
            fig.savefig(
                buf, format="svg", bbox_inches="tight", pad_inches=0.01, transparent=True, metadata={"Date": None}
            )
        svg = re.sub(r"<\?xml[^>]*\?>|<!DOCTYPE[^>]*>|<metadata>.*?</metadata>", "", buf.getvalue(), flags=re.S)
        svg = re.sub(r'<g id="patch_1">.*?</g>', "", svg, flags=re.S)  # the empty figure background
        # A <style> inside any inline SVG applies to the whole page (the diagrams set
        # "path { stroke; fill: none }"), so every path states its own fill and stroke.
        svg = re.sub(r'<path\b([^>]*?)style="([^"]*)"', r'<path\1style="\2; stroke: none"', svg)
        svg = re.sub(r"<path\b(?![^>]*style=)", '<path style="fill: #111111; stroke: none"', svg)
        svg = re.sub(r'id="([^"]+)"', lambda m: f'id="{uid}-{m.group(1)}"', svg)
        svg = re.sub(r'(href="#|url\(#)([^")]+)', lambda m: f"{m.group(1)}{uid}-{m.group(2)}", svg)
        _EQ_CACHE[key] = svg
    return _EQ_CACHE[key]


def equation_lines(tex: str) -> list[str]:
    return [t.strip() for t in re.split(r"\s\\\\\s", tex) if t.strip()]


class Doc:
    def __init__(self, refs: dict[str, str], pages: dict[str, int] | None) -> None:
        self.refs = refs
        self.cite_order: list[str] = []
        self.pages = pages or {}
        self.chapter = 0
        self.section = 0
        self.sub = 0
        self.fig = 0
        self.tab = 0
        self.eq = 0
        self.figs: list[tuple[str, str, str]] = []  # (marker, number, caption)
        self.tabs: list[tuple[str, str, str]] = []
        self.toc: list[tuple[str, str, str, int]] = []  # (marker, number, title, level)
        self.labels: dict[str, str] = {}
        self.marks = 0

    def marker(self) -> str:
        self.marks += 1
        return f"QQM{self.marks:04d}QQ"

    def page(self, m: str) -> str:
        return str(self.pages.get(m, "00"))


def inline(text: str, doc: Doc) -> str:
    text = html.escape(text, quote=False)

    def cite(m: re.Match[str]) -> str:
        keys = [k.strip().lstrip("@") for k in m.group(1).split(";")]
        nums = []
        for k in keys:
            if k not in doc.refs:
                raise KeyError(f"unknown reference {k}")
            if k not in doc.cite_order:
                doc.cite_order.append(k)
            nums.append(doc.cite_order.index(k) + 1)
        return "[" + ", ".join(str(n) for n in sorted(nums)) + "]"

    text = re.sub(r"\[(@[^\]]+)\]", cite, text)
    text = re.sub(r"\{(fig|tab|eq):([\w-]+)\}", lambda m: doc.labels.get(f"{m.group(1)}:{m.group(2)}", "??"), text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<![\w*])\*([^*\s][^*]*)\*(?![\w*])", r"<i>\1</i>", text)
    text = text.replace(" -- ", " &ndash; ")
    return text


def prescan(lines: list[str], doc: Doc) -> None:
    """Assign figure and table numbers first so forward references resolve."""
    ch = fig = tab = 0
    for line in lines:
        if (line.startswith("# ") and not line.startswith("#*")) or line.startswith("#A "):
            ch, fig, tab = ch + 1, 0, 0
        m = re.match(r"!(fig|diagram) ([\w-]+) \|", line)
        if m:
            fig += 1
            doc.labels[f"fig:{m.group(2)}"] = f"Figure {_num(ch, fig)}"
        m = re.match(r"!table ([\w-]+) \|", line)
        if m:
            tab += 1
            doc.labels[f"tab:{m.group(1)}"] = f"Table {_num(ch, tab)}"


APPENDIX_START = 100


def _num(ch: int, k: int) -> str:
    return f"{_chap(ch)}.{k}"


def _chap(ch: int) -> str:
    return chr(ord("A") + ch - APPENDIX_START) if ch >= APPENDIX_START else str(ch)


def render(src: str, doc: Doc) -> str:
    lines = src.splitlines()
    # appendix chapters are numbered A, B, ...: shift their counter
    fixed = []
    seen_appendix = False
    for line in lines:
        if line.startswith("#A ") and not seen_appendix:
            seen_appendix = True
        fixed.append(line)
    pre = Doc(doc.refs, None)
    _prescan_with_appendix(fixed, pre)
    doc.labels = pre.labels
    out: list[str] = []
    i = 0
    para: list[str] = []
    pending_table_caption: str | None = None
    appendix_mode = False

    def flush() -> None:
        if para:
            out.append(f"<p>{inline(' '.join(para), doc)}</p>")
            para.clear()

    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if not s:
            flush()
            i += 1
            continue
        if s == "!pagebreak":
            flush()
            out.append('<div style="break-after: page"></div>')
            i += 1
            continue
        if s.startswith("#* ") or s.startswith("# ") or s.startswith("#A "):
            flush()
            title = s.split(" ", 1)[1]
            m = doc.marker()
            if s.startswith("#* "):
                out.append(
                    f'<section class="chapter"><h1><span class="mark">{m}</span>{inline(title, doc)}</h1></section>'
                )
                doc.toc.append((m, "", title, 0))
            else:
                if s.startswith("#A ") and not appendix_mode:
                    appendix_mode = True
                    doc.chapter = APPENDIX_START - 1
                doc.chapter += 1
                doc.section = doc.sub = doc.fig = doc.tab = doc.eq = 0
                label = f"Appendix {_chap(doc.chapter)}" if appendix_mode else f"Chapter {doc.chapter}"
                out.append(
                    f'<section class="chapter"><h1><span class="mark">{m}</span><span class="label">{label}</span>{inline(title, doc)}</h1></section>'
                )
                doc.toc.append((m, label + ":", title, 0))
            i += 1
            continue
        if s.startswith("## ") or s.startswith("### "):
            flush()
            level = 2 if s.startswith("## ") else 3
            title = s.split(" ", 1)[1]
            m = doc.marker()
            if level == 2:
                doc.section += 1
                doc.sub = 0
                num = f"{_chap(doc.chapter)}.{doc.section}"
            else:
                doc.sub += 1
                num = f"{_chap(doc.chapter)}.{doc.section}.{doc.sub}"
            out.append(f'<h{level}><span class="mark">{m}</span>{num} {inline(title, doc)}</h{level}>')
            if level == 2:
                doc.toc.append((m, num, title, 1))
            i += 1
            continue
        if s.startswith("!fig ") or s.startswith("!diagram "):
            flush()
            kind, rest = s[1:].split(" ", 1)
            name, caption = (x.strip() for x in rest.split("|", 1))
            folder = "figures" if kind == "fig" else "diagrams"
            path = SRC / folder / f"{name}.svg"
            svg = path.read_text(encoding="utf-8") if path.exists() else f"<p>[missing figure {name}]</p>"
            svg = re.sub(r"<\?xml[^>]*\?>", "", svg)
            svg = re.sub(r"<!DOCTYPE[^>]*>", "", svg)
            doc.fig += 1
            num = f"{_chap(doc.chapter)}.{doc.fig}"
            m = doc.marker()
            out.append(
                f'<figure>{svg}<div class="caption"><span class="mark">{m}</span><b>Figure {num}:</b> {inline(caption, doc)}</div></figure>'
            )
            doc.figs.append((m, num, caption))
            i += 1
            continue
        if s.startswith("!table "):
            flush()
            name, caption = (x.strip() for x in s[len("!table ") :].split("|", 1))
            pending_table_caption = caption
            i += 1
            continue
        if s.startswith("!eq "):
            flush()
            name, tex = (x.strip() for x in s[len("!eq ") :].split("|", 1))
            doc.eq += 1
            num = f"{_chap(doc.chapter)}.{doc.eq}"
            svgs = "".join(equation_svg(t, f"eq-{name}-{k}") for k, t in enumerate(equation_lines(tex)))
            out.append(f'<div class="eq"><div class="eqb">{svgs}</div><div class="eqn">({num})</div></div>')
            i += 1
            continue
        if s.startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            header, body = rows[0], [r for r in rows[1:] if not all(re.fullmatch(r":?-+:?", c) for c in r)]
            cap = ""
            if pending_table_caption is not None:
                doc.tab += 1
                num = f"{_chap(doc.chapter)}.{doc.tab}"
                m = doc.marker()
                cap = f'<div class="tcaption"><span class="mark">{m}</span><b>Table {num}:</b> {inline(pending_table_caption, doc)}</div>'
                doc.tabs.append((m, num, pending_table_caption))
                pending_table_caption = None
            th = "".join(f"<th>{inline(c, doc)}</th>" for c in header)
            tb = "".join("<tr>" + "".join(f"<td>{inline(c, doc)}</td>" for c in r) + "</tr>" for r in body)
            out.append(f"{cap}<table><thead><tr>{th}</tr></thead><tbody>{tb}</tbody></table>")
            continue
        if s.startswith("```"):
            flush()
            i += 1
            code = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(html.escape(lines[i]))
                i += 1
            out.append("<pre>" + "\n".join(code) + "</pre>")
            i += 1
            continue
        if re.match(r"^(\s*)([-*]|\d+\.) ", line):
            flush()
            out.append(_list(lines, i, doc))
            while i < len(lines) and (
                re.match(r"^(\s*)([-*]|\d+\.) ", lines[i]) or (lines[i].startswith("   ") and lines[i].strip())
            ):
                i += 1
            continue
        if s.startswith("!raw "):
            flush()
            out.append(s[5:])
            i += 1
            continue
        if s in ("!decisions", "!commits", "!versions"):
            flush()
            out.append(generated_table(s[1:], doc))
            i += 1
            continue
        para.append(s)
        i += 1
    flush()
    return "\n".join(out)


def generated_table(kind: str, doc: Doc) -> str:
    """Tables built from the repository itself: design decisions, commits, versions."""
    if kind == "decisions":
        rows = []
        for line in (ROOT / "PLAN.md").read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\| (A\d+) \| (.*?) \| (.*?) \| (.*) \|$", line)
            if m:
                rows.append((m.group(1), m.group(2), m.group(4)))
        head = "<tr><th>ID</th><th>Question</th><th>Decision</th></tr>"
        body = "".join(f"<tr><td>{a}</td><td>{inline(q, doc)}</td><td>{inline(d, doc)}</td></tr>" for a, q, d in rows)
        return f'<table style="font-size:8.4pt"><thead>{head}</thead><tbody>{body}</tbody></table>'
    if kind == "commits":
        log = (
            subprocess.run(
                ["git", "log", "--reverse", "--format=%h|%ad|%s", "--date=short"],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            .stdout.strip()
            .splitlines()
        )
        body = "".join(
            f"<tr><td><code>{h}</code></td><td>{d}</td><td>{html.escape(m)}</td></tr>"
            for h, d, m in (x.split("|", 2) for x in log)
        )
        return (
            f"<table><thead><tr><th>Commit</th><th>Date</th><th>Message</th></tr></thead><tbody>{body}</tbody></table>"
        )
    if kind == "versions":
        import json

        out = subprocess.run(["uv", "pip", "list", "--format", "json"], cwd=ROOT, capture_output=True, text=True).stdout
        pkgs = {p["name"].lower(): p["version"] for p in json.loads(out or "[]")}
        wanted = ["pydantic", "pyyaml", "numpy", "ortools", "simpy", "pytest", "hypothesis", "ruff", "mypy"]
        body = "".join(f"<tr><td>{w}</td><td>{pkgs.get(w, '-')}</td></tr>" for w in wanted)
        return f"<table><thead><tr><th>Package</th><th>Version</th></tr></thead><tbody>{body}</tbody></table>"
    return ""


def _prescan_with_appendix(lines: list[str], pre: Doc) -> None:
    ch = fig = tab = eq = 0
    appendix = False
    for line in lines:
        s = line.strip()
        if s.startswith("#A ") or (s.startswith("# ") and not s.startswith("#*")):
            if s.startswith("#A ") and not appendix:
                appendix = True
                ch = APPENDIX_START - 1
            ch, fig, tab, eq = ch + 1, 0, 0, 0
        m = re.match(r"!eq ([\w-]+) \|", s)
        if m:
            eq += 1
            pre.labels[f"eq:{m.group(1)}"] = f"({_num(ch, eq)})"
        m = re.match(r"!(fig|diagram) ([\w-]+) \|", s)
        if m:
            fig += 1
            pre.labels[f"fig:{m.group(2)}"] = f"Figure {_num(ch, fig)}"
        m = re.match(r"!table ([\w-]+) \|", s)
        if m:
            tab += 1
            pre.labels[f"tab:{m.group(1)}"] = f"Table {_num(ch, tab)}"


def _list(lines: list[str], start: int, doc: Doc) -> str:
    """Bulleted or numbered list with one level of nesting (2+ spaces of indent)."""
    items: list[tuple[int, bool, str]] = []
    i = start
    while i < len(lines):
        m = re.match(r"^(\s*)([-*]|\d+\.) (.*)$", lines[i])
        if m:
            items.append((len(m.group(1)), m.group(2)[0].isdigit(), m.group(3)))
        elif lines[i].startswith("   ") and lines[i].strip() and items:
            d, o, t = items[-1]
            items[-1] = (d, o, t + " " + lines[i].strip())
        else:
            break
        i += 1
    html_out: list[str] = []
    stack: list[tuple[int, str]] = []
    for depth, ordered, text in items:
        tag = "ol" if ordered else "ul"
        while stack and depth < stack[-1][0]:
            html_out.append(f"</li></{stack.pop()[1]}>")
        if not stack or depth > stack[-1][0]:
            html_out.append(f"<{tag}>")
            stack.append((depth, tag))
        elif html_out and not html_out[-1].endswith(f"<{tag}>"):
            html_out.append("</li>")
        html_out.append(f"<li>{inline(text, doc)}")
    while stack:
        html_out.append(f"</li></{stack.pop()[1]}>")
    return "".join(html_out)


def front_matter(meta: dict, doc: Doc) -> tuple[str, str]:
    rows = []
    for m, num, title, level in doc.toc:
        if level == 0:
            label = f"{num} {title}" if num else title
            rows.append(f'<tr class="ch"><td>{html.escape(label)}</td><td class="n">{doc.page(m)}</td></tr>')
        else:
            rows.append(f'<tr><td class="ind">{num} {html.escape(title)}</td><td class="n">{doc.page(m)}</td></tr>')
    figs = "".join(
        f'<tr><td class="lab">Figure {n}</td><td>{inline(c.split(".")[0], doc)}</td><td class="n">{doc.page(m)}</td></tr>'
        for m, n, c in doc.figs
    )
    tabs = "".join(
        f'<tr><td class="lab">Table {n}</td><td>{inline(c.split(".")[0], doc)}</td><td class="n">{doc.page(m)}</td></tr>'
        for m, n, c in doc.tabs
    )
    abbr = "".join(
        f"<tr><td><b>{html.escape(k)}</b></td><td>{html.escape(v)}</td></tr>" for k, v in meta["abbreviations"].items()
    )
    title = meta["title"]
    title_html = f"""
<div class="title-page">
  <div class="t">{html.escape(title)}</div>
  <div class="s">Project Number: I16</div>
  <div class="s">{html.escape(meta["subtitle"])}</div>
  <div class="gap"></div>
  <div class="s">Submitted by:</div>
  <div class="s"><b>Suhani Bansal</b> (2023ME20411)</div>
  <div class="s"><b>Tanvi Nagar</b> (2023ME20717)</div>
  <div class="gap"></div>
  <div class="s">Supervisor:</div>
  <div class="s"><b>Prof. Shaurya Shriyam</b></div>
  <div class="gap"></div>
  <div class="s">Department of Mechanical Engineering</div>
  <div class="s">Indian Institute of Technology Delhi</div>
  <div class="s">{html.escape(meta["date"])}</div>
</div>"""
    lists_html = f"""
<section class="chapter"><h1>Contents</h1><table class="toc">{"".join(rows)}</table></section>
<section class="chapter"><h1>List of Figures</h1><table class="toc">{figs}</table>
<h1 style="margin-top:18pt">List of Tables</h1><table class="toc">{tabs}</table></section>
<section class="chapter"><h1>List of Abbreviations</h1><table class="abbr">{abbr}</table></section>
"""
    return title_html, lists_html


def references(doc: Doc) -> str:
    items = "".join(f"<p>[{i + 1}] {html.escape(doc.refs[k])}</p>" for i, k in enumerate(doc.cite_order))
    m = doc.marker()
    doc.toc.append((m, "", "References", 0))
    return f'<section class="chapter"><h1><span class="mark">{m}</span>References</h1><div class="refs">{items}</div></section>'


def build_html(pages: dict[str, int] | None, body_pages: int = 0) -> tuple[str, Doc]:
    meta = yaml.safe_load((SRC / "meta.yaml").read_text(encoding="utf-8"))
    refs = yaml.safe_load((SRC / "references.yaml").read_text(encoding="utf-8"))
    src = (SRC / "report.md").read_text(encoding="utf-8")
    body_src, _, appendix_src = src.partition("<!-- APPENDICES -->")
    doc = Doc(refs, pages)
    abstract_html = ""
    if body_src.lstrip().startswith("#* Abstract"):  # the abstract precedes the contents, as in the end-term report
        cut = re.search(r"^# ", body_src, flags=re.M)
        abstract_src, body_src = (body_src[: cut.start()], body_src[cut.start() :]) if cut else (body_src, "")
        abstract_html = render(abstract_src, doc)
    body = render(body_src, doc)
    refs_html = references(doc)
    # appendices after the references, numbered A, B, ...
    app_doc_html = render_appendices(appendix_src, doc)
    doc.toc.append(("ENDTERM", f"Appendix {_chap(doc.chapter + 1)}:", "The end-term report (November 2026)", 0))
    doc.pages["ENDTERM"] = body_pages + 1 if body_pages else 0
    title_html, lists_html = front_matter(meta, doc)
    page = f'<!doctype html><html><head><meta charset="utf-8"><title>{html.escape(meta["title"])}</title><style>{CSS}</style></head><body>{title_html}{abstract_html}{lists_html}{body}{refs_html}{app_doc_html}</body></html>'
    return page, doc


def render_appendices(src: str, doc: Doc) -> str:
    if not src.strip():
        return ""
    return render(src.replace("\n# ", "\n#A "), doc) if not src.lstrip().startswith("#A ") else render(src, doc)


def edge() -> Path:
    for p in EDGE:
        if p.exists():
            return p
    raise FileNotFoundError("Microsoft Edge not found")


def print_pdf(html_path: Path, pdf_path: Path) -> None:
    # A profile of its own, so that an Edge window the user has open does not take over the job.
    # Edge's launcher can return before the page is printed, so wait for the file to be complete.
    pdf_path.unlink(missing_ok=True)
    try:
        browser = edge()
    except FileNotFoundError:
        # Linux and macOS builds do not require a Windows installation.
        # Install WeasyPrint in the report-building environment, not the planner.
        from weasyprint import HTML

        HTML(filename=str(html_path)).write_pdf(str(pdf_path))
        return
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        subprocess.run(
            [
                str(browser),
                "--headless=new",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--user-data-dir={profile}",
                f"--print-to-pdf={pdf_path}",
                html_path.resolve().as_uri(),
            ],
            check=True,
            capture_output=True,
            timeout=300,
        )
        deadline, size = time.monotonic() + 120, -1
        while not (pdf_path.exists() and pdf_path.stat().st_size == size > 0):
            if time.monotonic() > deadline:
                raise RuntimeError(f"Edge wrote no PDF for {html_path}")
            size = pdf_path.stat().st_size if pdf_path.exists() else -1
            time.sleep(0.5)


def find_pages(pdf: Path) -> dict[str, int]:
    pages: dict[str, int] = {}
    for n, page in enumerate(PdfReader(str(pdf)).pages, start=1):
        for m in re.findall(r"QQM\d{4}QQ", page.extract_text() or ""):
            pages.setdefault(m, n)
    return pages


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    html1, _ = build_html(None)
    h = OUT / "final_report.html"
    p1 = OUT / "final_report_pass1.pdf"
    h.write_text(html1, encoding="utf-8")
    print_pdf(h, p1)
    pages = find_pages(p1)
    # filled-in numbers and references change the layout a little, so repeat until the pages are stable
    for _ in range(4):
        html_k, _ = build_html(pages, len(PdfReader(str(p1)).pages))
        h.write_text(html_k, encoding="utf-8")
        print_pdf(h, p1)
        found = find_pages(p1)
        if found == pages:
            break
        pages = found
    html2, doc = build_html(pages, len(PdfReader(str(p1)).pages))
    # the markers have done their job: hide them so they stay out of the text layer; removing them
    # would reflow the pages they were found on, while hidden text keeps its space
    css = ".mark { font-size: 1px; color: #fff; line-height: 0; }"
    assert css in html2
    html2 = html2.replace(css, css[:-1] + "visibility: hidden; }")
    h.write_text(html2, encoding="utf-8")
    p2 = OUT / "final_report_body.pdf"
    print_pdf(h, p2)
    p1.unlink(missing_ok=True)
    writer = PdfWriter()
    body = PdfReader(str(p2))
    for page in body.pages:
        writer.add_page(page)
    n_body = len(body.pages)
    if ENDTERM.exists():
        for page in PdfReader(str(ENDTERM)).pages:
            writer.add_page(page)
    writer.add_metadata(
        {
            "/Title": "Adaptive Neuro-Symbolic HTN Planning with LLM-Guided Local Repair: Final Report",
            "/Author": "Suhani Bansal, Tanvi Nagar",
        }
    )
    final = OUT / "I16_Final_Report.pdf"
    with final.open("wb") as f:
        writer.write(f)
    missing = [m for m, *_ in doc.toc if m not in pages]
    print(
        f"wrote {final}: {n_body} report pages + end-term appendix; {len(doc.figs)} figures, {len(doc.tabs)} tables, {len(doc.cite_order)} references; unplaced markers: {len(missing)}"
    )


if __name__ == "__main__":
    main()
