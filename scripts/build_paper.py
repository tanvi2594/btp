"""Build the journal paper from docs/paper/paper.md and meta.yaml.

Two outputs from one source:
  docs/paper/I16_paper_draft.pdf   a readable preview (HTML printed by Microsoft Edge)
  docs/paper/latex/                main.tex for the Springer Nature template (sn-jnl), figures as PDF,
  docs/paper/I16_paper_latex.zip   the same folder zipped for upload to Overleaf

Source dialect (a subset of the final report's):
  # Title {#sec:x} / ## Title {#sec:x}     numbered sections; a title starting "Appendix" starts the appendix
  !fig name | caption                      docs/final_report/figures/name.svg
  !diagram name | caption                  docs/final_report/diagrams/name.svg
  !table name | caption + markdown table
  !eq name | latex || plain text           numbered display equation
  [@key; @key2]  {fig:x} {tab:x} {sec:x} {eq:x}  **bold**  *italic*  `code`
References come from docs/final_report/references.yaml, numbered in order of first citation.

  python scripts/build_paper.py
"""

from __future__ import annotations

import html
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from build_final_report import print_pdf
from pypdf import PdfReader, PdfWriter
from pypdf.generic import RectangleObject

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "paper"
REPORT = ROOT / "docs" / "final_report"
LATEX = SRC / "latex"
PREVIEW = SRC / "preview"
PAPER_FIGS = SRC / "figures"


@dataclass
class Block:
    kind: str  # h1 h2 p ul ol table fig eq
    text: str = ""
    label: str = ""
    items: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    folder: str = ""
    appendix: bool = False


@dataclass
class Doc:
    blocks: list[Block]
    nums: dict[str, str] = field(default_factory=dict)  # fig:x -> "1", sec:x -> "4.2"
    cites: list[str] = field(default_factory=list)


def parse(src: str) -> Doc:
    blocks: list[Block] = []
    lines = src.splitlines()
    i = 0
    appendix = False
    while i < len(lines):
        line = lines[i].rstrip()
        if not line.strip():
            i += 1
            continue
        m = re.match(r"(#{1,2}) (.+?)(?: \{#([\w:-]+)\})?$", line)
        if m:
            level = len(m.group(1))
            title = m.group(2)
            if level == 1 and title.startswith("Appendix"):
                appendix = True
                title = title.split(":", 1)[1].strip().capitalize() if ":" in title else title
            blocks.append(Block(f"h{level}", title, m.group(3) or "", appendix=appendix))
            i += 1
            continue
        m = re.match(r"!(fig|diagram) ([\w-]+) \| (.+)$", line)
        if m:
            folder = "figures" if m.group(1) == "fig" else "diagrams"
            blocks.append(Block("fig", m.group(3), m.group(2), folder=folder))
            i += 1
            continue
        m = re.match(r"!eq ([\w-]+) \| (.+?) \|\| (.+)$", line)
        if m:
            blocks.append(Block("eq", m.group(3), m.group(1), items=[m.group(2)]))
            i += 1
            continue
        m = re.match(r"!table ([\w-]+) \| (.+)$", line)
        if m:
            rows: list[list[str]] = []
            i += 1
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-+:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            blocks.append(Block("table", m.group(2), m.group(1), rows=rows))
            continue
        if re.match(r"(- |\d+\. )", line):
            kind = "ul" if line.startswith("- ") else "ol"
            items: list[str] = []
            while i < len(lines) and re.match(r"(- |\d+\. )", lines[i]):
                items.append(re.sub(r"^(- |\d+\. )", "", lines[i]).strip())
                i += 1
            blocks.append(Block(kind, items=items))
            continue
        para = [line]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(r"(#|!|- |\d+\. |\|)", lines[i]):
            para.append(lines[i].rstrip())
            i += 1
        blocks.append(Block("p", " ".join(para)))
    doc = Doc(blocks)
    counters = {"fig": 0, "tab": 0, "eq": 0}
    sec = [0, 0]
    app = 0
    for b in blocks:
        if b.kind == "h1":
            if b.appendix:
                app += 1
                num = chr(64 + app)
            else:
                sec = [sec[0] + 1, 0]
                num = str(sec[0])
            b.items = [num]
            if b.label:
                doc.nums[b.label] = num
        elif b.kind == "h2":
            sec[1] += 1
            num = f"{sec[0]}.{sec[1]}"
            b.items = [num]
            if b.label:
                doc.nums[b.label] = num
        elif b.kind in ("fig", "table", "eq"):
            key = {"fig": "fig", "table": "tab", "eq": "eq"}[b.kind]
            counters[key] += 1
            doc.nums[f"{key}:{b.label}"] = str(counters[key])
    for b in blocks:
        for t in [b.text, *([] if b.kind == "eq" else b.items), *(c for r in b.rows for c in r)]:
            for grp in re.findall(r"\[(@[^\]]+)\]", t):
                for k in re.findall(r"@([\w-]+)", grp):
                    if k not in doc.cites:
                        doc.cites.append(k)
    return doc


def ref_text(kind: str, num: str) -> str:
    return {"fig": f"Fig. {num}", "tab": f"Table {num}", "eq": f"({num})", "sec": num}[kind]


def _check_refs(doc: Doc, text: str) -> None:
    for kind, name in re.findall(r"\{(fig|tab|sec|eq):([\w-]+)\}", text):
        if f"{kind}:{name}" not in doc.nums and name not in doc.nums and f"sec:{name}" not in doc.nums:
            raise KeyError(f"unknown reference {{{kind}:{name}}}")


def _num_of(doc: Doc, kind: str, name: str) -> str:
    return doc.nums.get(f"{kind}:{name}") or doc.nums[f"sec:{name}"]


# ---------------------------------------------------------------- HTML preview

CSS = """
@page { size: A4; margin: 22mm 20mm 22mm 20mm; }
body { font-family: Cambria, Georgia, serif; font-size: 10.5pt; line-height: 1.42; color: #111; }
h1.title { font-size: 17pt; line-height: 1.25; margin: 0 0 10pt; }
.authors { font-size: 11pt; margin-bottom: 2pt; }
.affil, .note { font-size: 9pt; color: #444; }
.note { color: #a33; margin-top: 4pt; }
.abstract { margin: 14pt 0 6pt; padding: 8pt 12pt; background: #f4f4f1; font-size: 9.8pt; }
.kw { font-size: 9.5pt; margin-bottom: 14pt; }
.draft { font-size: 8.5pt; color: #777; border-bottom: 1px solid #ccc; padding-bottom: 4pt; margin-bottom: 14pt; }
h2 { font-size: 12.5pt; margin: 16pt 0 6pt; }
h3 { font-size: 11pt; margin: 12pt 0 4pt; }
p { margin: 0 0 7pt; text-align: justify; hyphens: auto; }
figure { margin: 12pt 0; text-align: center; break-inside: avoid; }
figure img { max-width: 100%; max-height: 215mm; }
figcaption, .tcap { font-size: 9pt; text-align: left; margin-top: 4pt; }
.tcap { margin: 10pt 0 4pt; }
table { border-collapse: collapse; width: 100%; font-size: 8.4pt; margin-bottom: 12pt; break-inside: avoid; }
th, td { border-top: 1px solid #bbb; padding: 2.5pt 4pt; text-align: left; vertical-align: top; }
thead th { border-top: 1.4px solid #333; border-bottom: 1px solid #333; }
tbody tr:last-child td { border-bottom: 1.4px solid #333; }
.eq { display: flex; justify-content: space-between; margin: 6pt 0 8pt 24pt; font-style: italic; }
.eq span:last-child { font-style: normal; }
ol.refs { font-size: 8.8pt; padding-left: 22pt; }
ol.refs li { margin-bottom: 3pt; }
.decl dt { font-weight: bold; font-size: 9.5pt; }
.decl dd { margin: 0 0 5pt 0; font-size: 9.5pt; }
code { font-size: 9pt; }
"""


def h_inline(text: str, doc: Doc) -> str:
    _check_refs(doc, text)
    t = html.escape(text, quote=False)

    def cite(m: re.Match[str]) -> str:
        nums = sorted(doc.cites.index(k) + 1 for k in re.findall(r"@([\w-]+)", m.group(1)))
        out: list[str] = []
        j = 0
        while j < len(nums):
            k = j
            while k + 1 < len(nums) and nums[k + 1] == nums[k] + 1:
                k += 1
            out.append(f"{nums[j]}-{nums[k]}" if k - j >= 2 else ", ".join(map(str, nums[j : k + 1])))
            j = k + 1
        return "[" + ", ".join(out) + "]"

    t = re.sub(r"\[(@[^\]]+)\]", cite, t)
    t = re.sub(
        r"\{(fig|tab|sec|eq):([\w-]+)\}", lambda m: ref_text(m.group(1), _num_of(doc, m.group(1), m.group(2))), t
    )
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)
    t = re.sub(r"`(.+?)`", r"<code>\1</code>", t)
    return t


def build_html(doc: Doc, meta: dict) -> str:
    out: list[str] = []
    out.append(
        '<div class="draft">Draft manuscript for <i>Applied Intelligence</i> (Springer Nature). '
        "Preview rendering; the LaTeX source in docs/paper/latex is the submission version.</div>"
    )
    out.append(f'<h1 class="title">{html.escape(meta["title"])}</h1>')
    names = []
    for a in meta["authors"]:
        star = "*" if a.get("corresponding") else ""
        names.append(f"{html.escape(a['first'])} {html.escape(a['last'])}<sup>{a['affil']}{star}</sup>")
    out.append(f'<div class="authors">{", ".join(names)}</div>')
    for k, af in meta["affiliations"].items():
        out.append(
            f'<div class="affil"><sup>{k}</sup>{af["orgdiv"]}, {af["orgname"]}, '
            f"{af['city']} {af['postcode']}, {af['country']}</div>"
        )
    out.append(f'<div class="note">{html.escape(meta["author_note"])}</div>')
    out.append(f'<div class="abstract"><b>Abstract</b> {h_inline(meta["abstract"], doc)}</div>')
    out.append(f'<div class="kw"><b>Keywords</b> {" · ".join(html.escape(k) for k in meta["keywords"])}</div>')
    appendix_started = False
    for b in doc.blocks:
        if b.kind == "h1":
            if b.appendix and not appendix_started:
                appendix_started = True
                out.append(back_matter_html(meta))
            prefix = f"Appendix {b.items[0]}" if b.appendix else b.items[0]
            out.append(f"<h2>{prefix} {h_inline(b.text, doc)}</h2>")
        elif b.kind == "h2":
            out.append(f"<h3>{b.items[0]} {h_inline(b.text, doc)}</h3>")
        elif b.kind == "p":
            out.append(f"<p>{h_inline(b.text, doc)}</p>")
        elif b.kind in ("ul", "ol"):
            out.append(f"<{b.kind}>" + "".join(f"<li>{h_inline(x, doc)}</li>" for x in b.items) + f"</{b.kind}>")
        elif b.kind == "eq":
            out.append(
                f'<div class="eq"><span>{html.escape(b.text)}</span><span>({doc.nums["eq:" + b.label]})</span></div>'
            )
        elif b.kind == "fig":
            src = fig_path(b).as_uri()
            n = doc.nums["fig:" + b.label]
            out.append(
                f'<figure><img src="{src}"><figcaption><b>Fig. {n}</b> {h_inline(b.text, doc)}</figcaption></figure>'
            )
        elif b.kind == "table":
            n = doc.nums["tab:" + b.label]
            head, *body = b.rows
            t = [f'<div class="tcap"><b>Table {n}</b> {h_inline(b.text, doc)}</div><table><thead><tr>']
            t += [f"<th>{h_inline(c, doc)}</th>" for c in head]
            t.append("</tr></thead><tbody>")
            for r in body:
                t.append("<tr>" + "".join(f"<td>{h_inline(c, doc)}</td>" for c in r) + "</tr>")
            t.append("</tbody></table>")
            out.append("".join(t))
    if not appendix_started:
        out.append(back_matter_html(meta))
    refs = yaml.safe_load((REPORT / "references.yaml").read_text(encoding="utf-8"))
    out.append(
        "<h2>References</h2><ol class='refs'>"
        + "".join(f"<li>{html.escape(refs[k])}</li>" for k in doc.cites)
        + "</ol>"
    )
    head = f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>{CSS}</style></head>"
    return head + f"<body>{''.join(out)}</body></html>"


def back_matter_html(meta: dict) -> str:
    dl = "".join(f"<dt>{html.escape(k)}</dt><dd>{html.escape(v)}</dd>" for k, v in meta["declarations"].items())
    return (
        f"<h2>Acknowledgements</h2><p>{html.escape(meta['acknowledgements'])}</p>"
        f"<h2>Declarations</h2><dl class='decl'>{dl}</dl>"
    )


# ---------------------------------------------------------------- LaTeX (sn-jnl)

SUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")
UNI = {
    "×": r"$\times$",
    "−": r"$-$",
    "·": r"$\cdot$",
    "≤": r"$\leq$",
    "≥": r"$\geq$",
    "→": r"$\rightarrow$",
    "≈": r"$\approx$",
    "α": r"$\alpha$",
    "β": r"$\beta$",
    "σ": r"$\sigma$",
    "π": r"$\pi$",
    "φ": r"$\phi$",
    "ρ": r"$\rho$",
    "ε": r"$\varepsilon$",
    "Σ": r"$\Sigma$",
    "…": r"\ldots{}",
    "–": "--",
    "—": "---",
    "‘": "`",
    "’": "'",
    "“": "``",
    "”": "''",
}
MATH_TOKENS = {  # identifiers with subscripts, written plainly in the source
    "h_add": r"$h_{\mathrm{add}}$",
    "h_FF": r"$h_{\mathrm{FF}}$",
    "k_WL": r"$k_{\mathrm{WL}}$",
    "s_t": "$s_t$",
    "a_1": "$a_1$",
    "a_k": "$a_k$",
    "y_w": "$y_w$",
    "y_l": "$y_l$",
    "π_ref": r"$\pi_{\mathrm{ref}}$",
    "A_k": "$A_k$",
    "R_k": "$R_k$",
}


def l_inline(text: str, doc: Doc) -> str:
    _check_refs(doc, text)
    keep: list[str] = []

    def stash(s: str) -> str:
        keep.append(s)
        return f"\x00{len(keep) - 1}\x00"

    t = re.sub(
        r"\[(@[^\]]+)\]", lambda m: stash(r"\cite{" + ",".join(re.findall(r"@([\w-]+)", m.group(1))) + "}"), text
    )

    def ref(m: re.Match[str]) -> str:
        kind, name = m.group(1), m.group(2)
        label = f"{kind}:{name}" if kind != "sec" else f"sec:{name}"
        if kind == "fig":
            return stash(rf"Fig.~\ref{{{label}}}")
        if kind == "tab":
            return stash(rf"Table~\ref{{{label}}}")
        if kind == "eq":
            return stash(rf"(\ref{{{label}}})")
        return stash(rf"\ref{{{label}}}")

    t = re.sub(r"\{(fig|tab|sec|eq):([\w-]+)\}", ref, t)
    for tok, rep in MATH_TOKENS.items():
        t = re.sub(rf"(?<![\w]){re.escape(tok)}(?![\w])", lambda _m, r=rep: stash(r), t)
    t = re.sub(r"(\d+)([⁰¹²³⁴⁵⁶⁷⁸⁹⁻]+)", lambda m: stash(f"${m.group(1)}^{{{m.group(2).translate(SUP)}}}$"), t)
    t = re.sub(r"`(.+?)`", lambda m: stash(r"\texttt{" + _esc(m.group(1)) + "}"), t)
    t = _esc(t)
    t = re.sub(r"\*\*(.+?)\*\*", r"\\textbf{\1}", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\\emph{\1}", t)
    t = re.sub(r'"(.+?)"', r"``\1''", t)
    t = re.sub(r"(?<=\d)-(?=\d)", "--", t)  # numeric ranges take an en dash
    t = "".join(UNI.get(ch, ch) for ch in t)
    t = re.sub(r"\x00(\d+)\x00", lambda m: keep[int(m.group(1))], t)
    t = t.replace("$$", "")  # two adjacent math stashes
    return t


def _esc(s: str) -> str:
    rep = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    return "".join(rep.get(ch, ch) for ch in s)


def build_latex(doc: Doc, meta: dict) -> str:
    o: list[str] = []
    o.append(r"""%% Applied Intelligence (Springer Nature). Generated by scripts/build_paper.py from paper.md.
%% Needs the Springer Nature LaTeX template class sn-jnl.cls (and its .bst files) in this folder,
%% e.g. start from Overleaf's "Springer Nature LaTeX Template" and replace its main file with this one.
\documentclass[pdflatex,sn-mathphys-num]{sn-jnl}
\usepackage[T1]{fontenc}
\usepackage{graphicx}
\usepackage{multirow}
\usepackage{amsmath,amssymb,amsfonts}
\usepackage{booktabs}
\usepackage{tabularx}
\usepackage{xcolor}
\newcolumntype{Y}{>{\raggedright\arraybackslash}X}
\raggedbottom
\begin{document}
""")
    o.append(rf"\title[{l_inline(meta['short_title'], doc)}]{{{l_inline(meta['title'], doc)}}}")
    for a in meta["authors"]:
        star = "*" if a.get("corresponding") else ""
        o.append(
            rf"\author{star}[{a['affil']}]{{\fnm{{{a['first']}}} \sur{{{a['last']}}}}}\email{{{_esc(a['email'])}}}"
        )
    for k, af in meta["affiliations"].items():
        o.append(
            rf"\affil*[{k}]{{\orgdiv{{{af['orgdiv']}}}, \orgname{{{af['orgname']}}}, "
            rf"\orgaddress{{\city{{{af['city']}}}, \postcode{{{af['postcode']}}}, \country{{{af['country']}}}}}}}"
        )
    o.append(f"%% {meta['author_note']}")
    o.append(rf"\abstract{{{l_inline(meta['abstract'], doc)}}}")
    o.append(r"\keywords{" + ", ".join(l_inline(k, doc) for k in meta["keywords"]) + "}")
    o.append(r"\maketitle" + "\n")
    in_app = False
    for b in doc.blocks:
        if b.kind == "h1":
            if b.appendix and not in_app:
                in_app = True
                o.append(back_matter_latex(meta, doc))
                o.append(r"\begin{appendices}")
            lab = rf"\label{{{b.label}}}" if b.label else ""
            o.append(rf"\section{{{l_inline(b.text, doc)}}}{lab}" + "\n")
        elif b.kind == "h2":
            lab = rf"\label{{{b.label}}}" if b.label else ""
            o.append(rf"\subsection{{{l_inline(b.text, doc)}}}{lab}" + "\n")
        elif b.kind == "p":
            o.append(l_inline(b.text, doc) + "\n")
        elif b.kind in ("ul", "ol"):
            env = "itemize" if b.kind == "ul" else "enumerate"
            o.append(
                rf"\begin{{{env}}}" + "".join(f"\n\\item {l_inline(x, doc)}" for x in b.items) + f"\n\\end{{{env}}}\n"
            )
        elif b.kind == "eq":
            o.append(rf"\begin{{equation}}\label{{eq:{b.label}}}" + "\n" + b.items[0] + "\n" + r"\end{equation}" + "\n")
        elif b.kind == "fig":
            o.append(
                r"\begin{figure}[htbp]"
                "\n"
                r"\centering"
                "\n"
                rf"\includegraphics[width=\textwidth]{{figures/{b.label}.pdf}}"
                "\n"
                rf"\caption{{{l_inline(b.text, doc)}}}\label{{fig:{b.label}}}"
                "\n"
                r"\end{figure}"
                "\n"
            )
        elif b.kind == "table":
            o.append(latex_table(b, doc))
    if in_app:
        o.append(r"\end{appendices}")
    else:
        o.append(back_matter_latex(meta, doc))
    refs = yaml.safe_load((REPORT / "references.yaml").read_text(encoding="utf-8"))
    o.append(r"\begin{thebibliography}{" + str(len(doc.cites)) + "}")
    for k in doc.cites:
        o.append(rf"\bibitem{{{k}}} {l_inline(refs[k], doc)}")
    o.append(r"\end{thebibliography}" + "\n" + r"\end{document}")
    return "\n".join(o) + "\n"


def latex_table(b: Block, doc: Doc) -> str:
    head, *body = b.rows
    ncol = len(head)
    width = [max(len(r[j]) if j < len(r) else 0 for r in b.rows) for j in range(ncol)]
    spec = "".join("Y" if w > 16 else "l" for w in width)
    use_x = "Y" in spec
    env = "tabularx" if use_x else "tabular"
    arg = r"{\textwidth}" if use_x else ""
    lines = [
        r"\begin{table}[htbp]",
        r"\caption{" + l_inline(b.text, doc) + rf"}}\label{{tab:{b.label}}}",
        r"\footnotesize",
        rf"\begin{{{env}}}{arg}{{{spec}}}",
        r"\toprule",
    ]
    lines.append(" & ".join(l_inline(c, doc) for c in head) + r" \\")
    lines.append(r"\midrule")
    for r in body:
        lines.append(" & ".join(l_inline(c, doc) for c in r) + r" \\")
    lines += [r"\bottomrule", rf"\end{{{env}}}", r"\end{table}", ""]
    return "\n".join(lines)


def back_matter_latex(meta: dict, doc: Doc) -> str:
    items = "\n".join(rf"\item \textbf{{{_esc(k)}}}: {l_inline(v, doc)}" for k, v in meta["declarations"].items())
    return (
        rf"\bmhead{{Acknowledgements}}"
        "\n"
        f"{l_inline(meta['acknowledgements'], doc)}\n\n"
        r"\section*{Declarations}"
        "\n"
        r"\begin{itemize}"
        "\n"
        f"{items}\n"
        r"\end{itemize}"
        "\n"
    )


def lint_latex(tex: str) -> list[str]:
    """Cheap checks, since no TeX engine is installed here: balanced braces and environments,
    no unescaped specials outside math, no raw Unicode the pdflatex setup cannot typeset."""
    problems = []
    body = re.sub(r"(?<!\\)%.*", "", tex)
    depth = 0
    for ch_i, ch in enumerate(body):
        if ch == "{" and body[ch_i - 1] != "\\":
            depth += 1
        elif ch == "}" and body[ch_i - 1] != "\\":
            depth -= 1
            if depth < 0:
                problems.append(f"unbalanced }} near: {body[max(0, ch_i - 60) : ch_i]!r}")
                depth = 0
    if depth:
        problems.append(f"{depth} unclosed {{")
    begins = re.findall(r"\\begin\{(\w+\*?)\}", body)
    ends = re.findall(r"\\end\{(\w+\*?)\}", body)
    for env in set(begins) | set(ends):
        if begins.count(env) != ends.count(env):
            problems.append(f"environment {env}: {begins.count(env)} begin, {ends.count(env)} end")
    text_only = re.sub(r"\\(cite|bibitem|label|ref|includegraphics(\[[^\]]*\])?)\{[^}]*\}", "", body)
    text_only = re.sub(r"\$[^$]*\$", "", text_only)
    text_only = re.sub(r"\\begin\{equation\}.*?\\end\{equation\}", "", text_only, flags=re.S)
    for m in re.finditer(r"(?<!\\)[_^]", text_only):
        problems.append(f"unescaped {m.group()} near: {text_only[max(0, m.start() - 40) : m.start() + 10]!r}")
    odd = {ch for ch in text_only if ord(ch) > 127 and not 0xC0 <= ord(ch) <= 0x17F}  # T1 covers Latin-1, Extended-A
    if odd:
        problems.append(f"Unicode characters pdflatex may not typeset: {''.join(sorted(odd))}")
    if text_only.count("$") % 2:
        problems.append("odd number of $")
    return problems


# ---------------------------------------------------------------- figures as PDF for LaTeX


def svg_size_pt(svg: Path) -> tuple[float, float]:
    head = svg.read_text(encoding="utf-8")[:2000]
    w = re.search(r'<svg[^>]*\swidth="([\d.]+)(pt|px)?"', head)
    h = re.search(r'<svg[^>]*\sheight="([\d.]+)(pt|px)?"', head)
    if w and h:
        f_w = 1.0 if w.group(2) == "pt" else 0.75
        f_h = 1.0 if h.group(2) == "pt" else 0.75
        return float(w.group(1)) * f_w, float(h.group(1)) * f_h
    vb = re.search(r'viewBox="[\d.\-]+ [\d.\-]+ ([\d.]+) ([\d.]+)"', head)
    if not vb:
        raise ValueError(f"no size in {svg}")
    return float(vb.group(1)) * 0.75, float(vb.group(2)) * 0.75


def svg_to_pdf(svg: Path, pdf: Path) -> None:
    w, h = svg_size_pt(svg)
    scale = min(1.0, 540.0 / w, 760.0 / h)
    w, h = w * scale, h * scale
    page = PREVIEW / f"_fig_{svg.stem}.html"
    page.write_text(
        f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>@page{{size:{w:.2f}pt {h:.2f}pt;margin:0}}"
        f"html,body{{margin:0;padding:0;overflow:hidden}}img{{display:block;width:{w:.2f}pt;height:{h:.2f}pt}}</style>"
        f"</head><body><img src='{svg.as_uri()}'></body></html>",
        encoding="utf-8",
    )
    tmp = pdf.with_suffix(".tmp.pdf")
    print_pdf(page, tmp)
    reader = PdfReader(str(tmp))
    writer = PdfWriter()
    first = reader.pages[0]
    top = float(first.mediabox.top)
    box = RectangleObject([0, top - h, w, top])
    first.mediabox = box
    first.cropbox = box
    writer.add_page(first)
    with pdf.open("wb") as fh:
        writer.write(fh)
    tmp.unlink()
    page.unlink()


def fig_path(b: Block) -> Path:
    own = PAPER_FIGS / f"{b.label}.svg"
    return own if b.folder == "figures" and own.exists() else REPORT / b.folder / f"{b.label}.svg"


def paper_figures(names: list[str]) -> None:
    """Re-render the report's charts for the paper, without the report's milestone and hypothesis
    labels in their titles ("M8: ...", "H2: ..."), which the paper does not use."""
    import make_figures as mf
    import paper_figures as pf
    from matplotlib.axes import Axes

    original = Axes.set_title

    def set_title(self: Axes, label: str, *args: object, **kwargs: object) -> object:
        label = re.sub(r"^(M\d+|H\d+): ", "", label)
        return original(self, label[:1].upper() + label[1:], *args, **kwargs)  # type: ignore[arg-type]

    PAPER_FIGS.mkdir(parents=True, exist_ok=True)
    mf.OUT = PAPER_FIGS
    Axes.set_title = set_title  # type: ignore[method-assign]
    try:
        for n in names:
            (pf.FIGURES.get(n) or getattr(mf, f"fig_{n}"))()  # the paper's own figures first
    finally:
        Axes.set_title = original  # type: ignore[method-assign]


def main() -> None:
    meta = yaml.safe_load((SRC / "meta.yaml").read_text(encoding="utf-8"))
    doc = parse((SRC / "paper.md").read_text(encoding="utf-8"))
    refs = yaml.safe_load((REPORT / "references.yaml").read_text(encoding="utf-8"))
    missing = [k for k in doc.cites if k not in refs]
    if missing:
        raise KeyError(f"citations without a reference: {missing}")
    PREVIEW.mkdir(parents=True, exist_ok=True)
    paper_figures([b.label for b in doc.blocks if b.kind == "fig" and b.folder == "figures"])
    page = PREVIEW / "paper.html"
    page.write_text(build_html(doc, meta), encoding="utf-8")
    out_pdf = SRC / "I16_paper_draft.pdf"
    print_pdf(page, out_pdf)
    n_pages = len(PdfReader(str(out_pdf)).pages)

    figs = LATEX / "figures"
    figs.mkdir(parents=True, exist_ok=True)
    for b in doc.blocks:
        if b.kind == "fig":
            svg_to_pdf(fig_path(b), figs / f"{b.label}.pdf")
    tex = build_latex(doc, meta)
    (LATEX / "main.tex").write_text(tex, encoding="utf-8")
    (LATEX / "README.txt").write_text(
        "Overleaf: create a project from the Springer Nature LaTeX template (it provides sn-jnl.cls and the\n"
        "reference styles), upload main.tex and the figures folder, and set main.tex as the main document.\n"
        "Generated by scripts/build_paper.py from docs/paper/paper.md; edit the Markdown, not main.tex.\n",
        encoding="utf-8",
    )
    problems = lint_latex(tex)
    zpath = SRC / "I16_paper_latex.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(LATEX.rglob("*")):
            if f.is_file():
                z.write(f, f"paper_latex/{f.relative_to(LATEX).as_posix()}")
    words_abs = len(meta["abstract"].split())
    words_body = sum(
        len(re.sub(r"\[@[^\]]+\]", "", b.text + " " + " ".join(b.items)).split())
        for b in doc.blocks
        if b.kind in ("p", "ul", "ol")
    )
    n_fig = sum(b.kind == "fig" for b in doc.blocks)
    n_tab = sum(b.kind == "table" for b in doc.blocks)
    print(
        f"wrote {out_pdf}: {n_pages} pages; {words_abs} words in the abstract, about {words_body} in the text; "
        f"{n_fig} figures, {n_tab} tables, {len(doc.cites)} references"
    )
    print(f"wrote {LATEX / 'main.tex'} and {zpath}; LaTeX lint: {problems or 'clean'}")


if __name__ == "__main__":
    main()
