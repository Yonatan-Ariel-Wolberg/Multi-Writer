"""
LaTeX Abstract Syntax Tree (AST) & Document Tokenizer for Multi-Writer.
Parses modular LaTeX source documents, environments, citations, and table blocks.
"""

import re
from typing import List, Dict, Tuple, Any, Optional
from multiwriter.parser.bib_resolver import format_citation_short
from multiwriter.parser.math_extractor import parse_math_to_runs


def clean_plain_text(
    text: str,
    bib_db: Optional[Dict[str, Dict[str, str]]] = None,
    cited_keys: Optional[List[str]] = None,
    label_map: Optional[Dict[str, str]] = None,
) -> str:
    """Strip LaTeX markup into clean plain text for headings and table summaries."""
    if not text:
        return ""
    bib_db = bib_db or {}
    cited_keys = cited_keys if cited_keys is not None else []
    label_map = label_map or {}

    s = text.replace("\n", " ")
    s = re.sub(r"\\texorpdfstring\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}\{([^{}]*)\}", r"\2", s)

    def repl_cite(m):
        keys = [k.strip() for k in m.group(1).split(",") if k.strip()]
        shorts = [format_citation_short(k, bib_db) for k in keys]
        return "(" + "; ".join(shorts) + ")"

    s = re.sub(r"\\(?:parencite|cite|parencites|cites)\*?\{([^}]+)\}", repl_cite, s)
    s = re.sub(r"\\textcites?\*?\{([^}]+)\}", repl_cite, s)

    s = re.sub(r"\\num\{([^}]+)\}", lambda m: f"{int(m.group(1)):,}" if m.group(1).isdigit() and len(m.group(1)) > 3 else m.group(1), s)
    s = re.sub(r"\\enquote\{([^}]+)\}", r'"\1"', s)
    s = re.sub(r"\\(?:ref|nameref)\{([^}]+)\}", lambda m: label_map.get(m.group(1).strip(), f"[{m.group(1).strip()}]"), s)
    s = re.sub(r"\\label\{[^}]+\}", "", s)

    # Math replacements
    math_repls = [
        (r"\geq", "≥"), (r"\ge\b", "≥"), (r"\leq", "≤"), (r"\le\b", "≤"),
        (r"\neq", "≠"), (r"\neg", "¬"), (r"\pm", "±"), (r"\times", "×"),
        (r"\cdot", "·"), (r"\approx", "≈"), (r"\equiv", "≡"), (r"\sim", "~"),
        (r"\to", "→"), (r"\in", "∈"), (r"\Delta", "Δ"), (r"\Sigma", "Σ"),
        (r"\chi^2", "χ²"), (r"\chi", "χ"),
    ]
    for pat, rep in math_repls:
        s = s.replace(pat, rep)

    s = s.replace(r"\%", "%").replace(r"\_", "_").replace(r"\&", "&").replace(r"\#", "#").replace(r"\$", "$")
    s = s.replace("---", "—").replace("--", "–").replace("~", " ")
    s = re.sub(r"\$([^$]+)\$", r"\1", s)
    s = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", s)
    s = s.replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", s).strip()


def parse_latex_to_runs(
    text: str,
    bib_db: Optional[Dict[str, Dict[str, str]]] = None,
    cited_keys: Optional[List[str]] = None,
    label_map: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """Parse LaTeX formatted text into rich character runs for OpenXML paragraphs."""
    if not text:
        return []

    bib_db = bib_db or {}
    cited_keys = cited_keys if cited_keys is not None else []
    label_map = label_map or {}

    lines = [re.sub(r"(?<!\\)%.*$", "", l) for l in text.splitlines()]
    raw = " ".join(lines)
    raw = re.sub(r"\\texorpdfstring\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}\{([^{}]*)\}", r"\2", raw)

    def repl_cite(m):
        keys = [k.strip() for k in m.group(1).split(",") if k.strip()]
        shorts = []
        for k in keys:
            if k not in cited_keys:
                cited_keys.append(k)
            shorts.append(format_citation_short(k, bib_db))
        return "(" + "; ".join(shorts) + ")"

    def repl_textcite(m):
        keys = [k.strip() for k in m.group(1).split(",") if k.strip()]
        shorts = []
        for k in keys:
            if k not in cited_keys:
                cited_keys.append(k)
            shorts.append(format_citation_short(k, bib_db))
        return ", ".join(shorts)

    raw = re.sub(r"\\parencites?\{([^}]+)\}", repl_cite, raw)
    raw = re.sub(r"\\cites?\{([^}]+)\}", repl_cite, raw)
    raw = re.sub(r"\\textcites?\{([^}]+)\}", repl_textcite, raw)

    raw = re.sub(r"\\num\{([^}]+)\}", lambda m: f"{int(m.group(1).strip()):,}" if m.group(1).strip().isdigit() and len(m.group(1).strip()) > 3 else m.group(1).strip(), raw)
    raw = re.sub(r"\\enquote\{([^}]+)\}", r'"\1"', raw)
    raw = re.sub(r"\\nameref\{([^}]+)\}", lambda m: label_map.get(m.group(1).strip(), f"[{m.group(1).strip()}]"), raw)
    raw = re.sub(r"\\ref\{([^}]+)\}", lambda m: label_map.get(m.group(1).strip(), f"[{m.group(1).strip()}]"), raw)
    raw = re.sub(r"\\label\{[^}]+\}", "", raw)

    token_pat = re.compile(
        r"\\textbf\{(?P<bold>(?:[^{}]|\{[^{}]*\})*)\}|"
        r"\\textit\{(?P<italic>(?:[^{}]|\{[^{}]*\})*)\}|"
        r"\\emph\{(?P<emph>(?:[^{}]|\{[^{}]*\})*)\}|"
        r"\\(?:code|texttt)\{(?P<code>(?:[^{}]|\{[^{}]*\})*)\}|"
        r"\$(?P<math>[^$]+)\$"
    )

    def clean_plain_run(t: str) -> str:
        if not t:
            return ""
        math_map = [
            (r"\\ge\b", "≥"), (r"\\geq\b", "≥"), (r"\\le\b", "≤"), (r"\\leq\b", "≤"),
            (r"\\neq\b", "≠"), (r"\\neg\b", "¬"), (r"\\pm\b", "±"), (r"\\times\b", "×"),
            (r"\\cdot\b", "·"), (r"\\approx\b", "≈"), (r"\\equiv\b", "≡"), (r"\\sim\b", "~"),
            (r"\\to\b", "→"), (r"\\in\b", "∈"), (r"\\Delta\b", "Δ"), (r"\\Sigma\b", "Σ"),
            (r"\\alpha\b", "α"), (r"\\beta\b", "β"), (r"\\mu\b", "μ"), (r"\\sigma\b", "σ"),
            (r"\\phi\b", "φ"), (r"\\Omega\b", "Ω"), (r"\\chi\b", "χ"),
            (r"\\dagger\b", "†"), (r"\\ddagger\b", "‡"), (r"\\bullet\b", "•"), (r"\\ast\b", "*"),
            (r"\\sum\b", "∑"), (r"\\prod\b", "∏"),
        ]
        for pat, rep in math_map:
            t = re.sub(pat, rep, t)
        t = re.sub(r"\\bar\{([a-zA-Z0-9]+)\}", r"\1̄", t)
        t = t.replace(r"\%", "%").replace(r"\_", "_").replace(r"\&", "&").replace(r"\#", "#").replace(r"\$", "$")
        t = t.replace("---", "—").replace("--", "–").replace("~", " ")
        t = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", t)
        t = t.replace("{", "").replace("}", "")
        return t

    runs = []
    last_idx = 0
    for match in token_pat.finditer(raw):
        if match.start() > last_idx:
            chunk = clean_plain_run(raw[last_idx : match.start()])
            if chunk:
                runs.append(dict(text=chunk, bold=False, italic=False, mono=False, sub=False, sup=False))

        gd = match.groupdict()
        if gd.get("bold"):
            b_txt = clean_plain_run(gd["bold"])
            if b_txt:
                runs.append(dict(text=b_txt, bold=True, italic=False, mono=False, sub=False, sup=False))
        elif gd.get("italic") or gd.get("emph"):
            i_txt = clean_plain_run(gd.get("italic") or gd.get("emph"))
            if i_txt:
                runs.append(dict(text=i_txt, bold=False, italic=True, mono=False, sub=False, sup=False))
        elif gd.get("code"):
            c_txt = gd["code"].replace(r"\_", "_").replace(r"\%", "%")
            if c_txt:
                runs.append(dict(text=c_txt, bold=False, italic=False, mono=True, sub=False, sup=False))
        elif gd.get("math"):
            math_runs = parse_math_to_runs(gd["math"])
            runs.extend(math_runs)

        last_idx = match.end()

    if last_idx < len(raw):
        tail = clean_plain_run(raw[last_idx:])
        if tail:
            runs.append(dict(text=tail, bold=False, italic=False, mono=False, sub=False, sup=False))

    return runs


def parse_latex_table_block(
    block: str,
    bib_db: Optional[Dict[str, Dict[str, str]]] = None,
    cited_keys: Optional[List[str]] = None,
    label_map: Optional[Dict[str, str]] = None,
) -> Tuple[str, List[List[str]]]:
    """Parse a LaTeX table environment (tabular, tabularx, longtable, xltabular) into (caption, rows)."""
    cap_m = re.search(r"\\caption(?:\[[^\]]*\])?\{((?:[^{}]|\{[^{}]*\})*)\}", block, re.DOTALL)
    caption = clean_plain_text(cap_m.group(1), bib_db, cited_keys, label_map) if cap_m else ""

    tab_m = re.search(r"\\begin\{(tabularx|tabular|xltabular|longtable)\*?\}(.*?)\\end\{\1\*?\}", block, re.DOTALL)
    if not tab_m:
        return caption, []

    env = tab_m.group(1)
    tab_inner = tab_m.group(2).strip()

    # Skip col spec args like {\textwidth}{col_spec} or {col_spec}
    idx = 0
    col_spec_blocks = []
    while idx < len(tab_inner):
        if tab_inner[idx].isspace():
            idx += 1
            continue
        if tab_inner[idx] == "{":
            start = idx + 1
            depth = 1
            idx += 1
            while idx < len(tab_inner) and depth > 0:
                if tab_inner[idx] == "{":
                    depth += 1
                elif tab_inner[idx] == "}":
                    depth -= 1
                idx += 1
            col_spec_blocks.append(tab_inner[start : idx - 1])
            if env in ["tabularx", "xltabular"] and len(col_spec_blocks) == 2:
                break
            elif env in ["tabular", "longtable"] and len(col_spec_blocks) == 1:
                break
        else:
            break

    table_body = tab_inner[idx:].strip()
    table_body = re.sub(r"\\endfirsthead.*?\\endhead", "", table_body, flags=re.DOTALL)
    table_body = re.sub(r"\\endfirsthead.*?\\endlastfoot", "", table_body, flags=re.DOTALL)
    table_body = re.sub(r"\\endhead", "", table_body)
    table_body = re.sub(r"\\endfoot", "", table_body)
    table_body = re.sub(r"\\endlastfoot", "", table_body)

    rows_raw = []
    cur_row = []
    cur_cell = []
    depth = 0
    i = 0
    while i < len(table_body):
        c = table_body[i]
        if c == "{":
            depth += 1
            cur_cell.append(c)
            i += 1
        elif c == "}":
            depth = max(0, depth - 1)
            cur_cell.append(c)
            i += 1
        elif c == "\\" and i + 1 < len(table_body) and table_body[i + 1] == "\\" and depth == 0:
            cur_row.append("".join(cur_cell).strip())
            rows_raw.append(cur_row)
            cur_row = []
            cur_cell = []
            i += 2
            if i < len(table_body) and table_body[i] == "[":
                while i < len(table_body) and table_body[i] != "]":
                    i += 1
                if i < len(table_body):
                    i += 1
        elif c == "\\" and i + 1 < len(table_body) and table_body[i + 1] == "&":
            cur_cell.append("&")
            i += 2
        elif c == "&" and depth == 0:
            cur_row.append("".join(cur_cell).strip())
            cur_cell = []
            i += 1
        else:
            cur_cell.append(c)
            i += 1

    if cur_cell or cur_row:
        cur_row.append("".join(cur_cell).strip())
        rows_raw.append(cur_row)

    # Clean rows: remove \toprule, \midrule, \bottomrule, \hline
    cleaned_rows = []
    for r in rows_raw:
        row_cells = []
        for cell in r:
            cl = re.sub(r"\\(?:toprule|midrule|bottomrule|hline)\b", "", cell).strip()
            cl = re.sub(r"\\multicolumn\{[0-9]+\}\{[^}]*\}\{(.*?)\}", r"\1", cl)
            cl = re.sub(r"\\multirow\{[0-9*]+\}(?:\[[^\]]*\])?\{[^}]*\}\{(.*?)\}", r"\1", cl)
            cl = re.sub(r"\\rowcolor\{[^}]+\}", "", cl).strip()
            row_cells.append(cl)
        if any(c for c in row_cells):
            cleaned_rows.append(row_cells)

    return caption, cleaned_rows


def parse_latex_document(content: str) -> List[Dict[str, Any]]:
    """Parse complete LaTeX document text into structured sequential tokens."""
    token_pattern = re.compile(
        r"(\\begin\{landscape\}|"
        r"\\end\{landscape\}|"
        r"\\newpage|"
        r"\\clearpage|"
        r"\\cleardoublepage|"
        r"\\pagebreak|"
        r"\\begin\{(?:figure|sidewaysfigure)\*?\}(?:\[[^\]]*\])?.*?\\end\{(?:figure|sidewaysfigure)\*?\}|"
        r"\\begin\{(?:table|sidewaystable|longtable|xltabular)\*?\}(?:\[[^\]]*\])?.*?\\end\{(?:table|sidewaystable|longtable|xltabular)\*?\}|"
        r"\\begin\{lstlisting\}(?:\[[^\]]*\])?.*?\\end\{lstlisting\}|"
        r"\\begin\{tcolorbox\}(?:\[[^\]]*\])?.*?\\end\{tcolorbox\}|"
        r"\\begin\{displaymath\}.*?\\end\{displaymath\}|"
        r"\\begin\{equation\*?\}.*?\\end\{equation\*?\}|"
        r"\\begin\{align\*?\}.*?\\end\{align\*?\}|"
        r"\\\[.*?\\\]|"
        r"\\(?:chapter|section|subsection|subsubsection|paragraph)\*?\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\})",
        re.DOTALL,
    )

    elements = []
    pos = 0
    while pos < len(content):
        m = token_pattern.search(content, pos)
        if not m:
            tail = content[pos:].strip()
            if tail:
                elements.append(dict(type="text", content=tail))
            break

        if m.start() > pos:
            chunk = content[pos : m.start()].strip()
            if chunk:
                elements.append(dict(type="text", content=chunk))

        tok_text = m.group(1).strip()
        if tok_text.startswith(r"\begin{table") or tok_text.startswith(r"\begin{sidewaystable") or tok_text.startswith(r"\begin{longtable") or tok_text.startswith(r"\begin{xltabular"):
            elements.append(dict(type="table", content=tok_text))
        elif tok_text.startswith(r"\begin{figure") or tok_text.startswith(r"\begin{sidewaysfigure"):
            elements.append(dict(type="figure", content=tok_text))
        elif tok_text.startswith(r"\begin{landscape"):
            elements.append(dict(type="landscape_start"))
        elif tok_text.startswith(r"\end{landscape"):
            elements.append(dict(type="landscape_end"))
        elif tok_text in [r"\newpage", r"\clearpage", r"\cleardoublepage", r"\pagebreak"]:
            elements.append(dict(type="pagebreak"))
        elif tok_text.startswith(r"\begin{lstlisting}"):
            elements.append(dict(type="code_block", content=tok_text))
        elif tok_text.startswith(r"\begin{tcolorbox}"):
            elements.append(dict(type="callout_box", content=tok_text))
        elif tok_text.startswith((r"\begin{equation", r"\begin{align", r"\begin{displaymath", r"\[")):
            elements.append(dict(type="equation", content=tok_text))
        elif tok_text.startswith(("\\chapter", "\\section", "\\subsection", "\\subsubsection", "\\paragraph")):
            elements.append(dict(type="heading", content=tok_text))

        pos = m.end()

    return elements
