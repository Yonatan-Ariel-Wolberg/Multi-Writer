r"""
Multi-Writer — TeXAtelier: LaTeX AST Parser, Layout & Safe Macro Expander
==============================================================================
Module:       multiwriter.parser.latex_ast
Layer:        Dual-Engine Compiler — TeXAtelier LaTeX AST Engine
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`hashlib`, `re`, `dataclasses`);
              `multiwriter.parser.{bib_resolver,math_extractor}`

Purpose:
    Implements the core LaTeX AST tokenizer, preamble page-geometry extractor,
    bounded user-macro expander, recursive inline run parser, and rich table /
    subfloat parser converting modular `.tex` sources into structured nodes
    and OpenXML-ready runs with full math, citations, cross-references,
    figures, tables, TikZ diagrams, and code listings.

Security & Rootless Invariants:
    - Safe macro expansion shields built-in commands, caps recursion depth
      (`<= 32`) and output size against macro bombs, skips verbatim/code
      environments, and maps `\label{}` keys to collision-free <= 40-char
      ISO/IEC 29500 bookmarks with deterministic SHA-1 suffixes.

Key Exports:
    - `TableBlock`, `TikzBlock`, `extract_document_layout`,
      `extract_user_macros`, `expand_user_macros`, `sanitize_bookmark_name`,
      `parse_latex_to_runs`, `clean_plain_text`, `strip_nested_subfloats`,
      `extract_subfigures`, `extract_latex_caption`,
      `has_explicit_short_caption`, `extract_latex_short_caption`,
      `parse_latex_table_block_rich`, `parse_latex_table_block`,
      `parse_latex_document`
"""

import hashlib
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

_XML_ILLEGAL_CHARS_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\ud800-\udfff\ufffe\uffff]"
)


def _strip_xml_illegal_chars(text: Any) -> str:
    """Strip XML 1.0 illegal control chars, C1 controls, non-characters, and lone UTF-16 surrogates."""
    if text is None:
        return ""
    s = text if isinstance(text, str) else str(text)
    if not s:
        return ""
    return _XML_ILLEGAL_CHARS_RE.sub("", s)


sanitize_xml_text = _strip_xml_illegal_chars

try:
    from multi_writer.core.logging_utils import get_logger, log_suppressed
    _logger = get_logger("multiwriter.parser.latex_ast")
except Exception:
    _logger = logging.getLogger("multiwriter.parser.latex_ast")

    def log_suppressed(logger, context, exc, *, level=logging.DEBUG):
        logger.log(level, "%s (%s: %s)", context, type(exc).__name__, exc)

from multiwriter.parser.bib_resolver import (
    clean_latex_accents,
    extract_balanced_arg,
    format_citation_alt,
    format_citation_author,
    format_citation_narrative,
    format_citation_short,
    format_citation_year,
)
from multiwriter.parser.math_extractor import parse_math_to_runs


@dataclass
class TableBlock:
    """Rich parsed LaTeX table representation preserving spans, panels, diagbox, and footnotes."""

    caption: str = ""
    raw_caption: str = ""
    short_caption: str = ""
    raw_short_caption: str = ""
    rows: List[Any] = field(default_factory=list)
    footnotes: List[str] = field(default_factory=list)
    labels: List[str] = field(default_factory=list)
    is_landscape: bool = False
    header_row_count: int = 1
    diag_cells: Dict[Tuple[int, int], Dict[str, str]] = field(default_factory=dict)


@dataclass
class TikzBlock:
    """Parsed inline TikZ / PGFPlots / Forest / CircuiTikZ diagram block."""

    env: str = "tikzpicture"
    code: str = ""
    caption: str = ""
    raw_caption: str = ""
    short_caption: str = ""
    raw_short_caption: str = ""
    labels: List[str] = field(default_factory=list)
    is_landscape: bool = False


_PAPER_DIMENSIONS_MM: Dict[str, Tuple[float, float]] = {
    "a4paper": (210.0, 297.0),
    "letterpaper": (215.9, 279.4),
    "a5paper": (148.0, 210.0),
    "b5paper": (176.0, 250.0),
    "legalpaper": (215.9, 355.6),
    "executivepaper": (184.15, 266.7),
}

_CHAPTER_CLASSES = frozenset({
    "book", "report", "memoir", "scrbook", "scrreprt", "thesis", "tufte-book", "amsbook",
})

_PROTECTED_BUILTIN_COMMANDS = frozenset({
    # Document & sectioning
    "documentclass", "usepackage", "begin", "end", "input", "include", "appendix",
    "chapter", "section", "subsection", "subsubsection", "paragraph", "subparagraph",
    "title", "author", "date", "maketitle", "tableofcontents", "listoffigures", "listoftables",
    "printbibliography", "printnomenclature", "bibliography", "bibliographystyle", "addbibresource",
    # Cross-refs, citations & floats
    "label", "ref", "eqref", "pageref", "nameref", "autoref", "cref", "Cref",
    "caption", "includegraphics", "includepdf", "footnote", "nomenclature",
    "cite", "cites", "parencite", "parencites", "textcite", "textcites", "autocite", "autocites",
    "citep", "citet", "citealp", "citealt", "citeauthor", "citeyear", "citeyearpar",
    # Formatting & hyperlinks
    "textbf", "textit", "emph", "underline", "texttt", "verb", "textrm", "textsf", "textsc",
    "textsuperscript", "textsubscript", "MakeUppercase", "textcolor", "href", "hyperref", "url", "nolinkurl", "path",
    "enquote", "mbox", "fbox", "resizebox", "shortstack", "makecell", "multicolumn", "multirow",
    "item", "num", "SI", "qty", "texorpdfstring", "operatorname", "mathrm", "mathbf", "mathit",
    "mathcal", "mathbb", "text", "frac", "dfrac", "tfrac", "sqrt",
    # Structural / layout hooks commonly redefined via \renewcommand in preambles
    "nomname", "contentsname", "listfigurename", "listtablename", "figurename", "tablename",
    "bibname", "refname", "abstractname", "appendixname", "chaptername", "partname",
    "arraystretch", "baselinestretch", "familydefault", "rmdefault", "sfdefault", "ttdefault",
    "headrulewidth", "footrulewidth", "footnoterule", "qedsymbol", "UrlFont",
    "labelenumi", "labelenumii", "labelenumiii", "labelitemi", "labelitemii", "labelitemiii",
    "chaptermark", "sectionmark", "subsectionmark", "maketitle", "today", "and",
    "toprule", "midrule", "bottomrule", "hline", "cline", "cmidrule",
    "setstretch", "linespread", "onehalfspacing", "doublespacing", "singlespacing",
    "geometry", "hypersetup", "captionsetup", "graphicspath", "DeclareGraphicsExtensions",
    "newcommand", "renewcommand", "providecommand", "DeclareMathOperator",
    "setlength", "addtolength", "setcounter", "addtocounter", "definecolor", "colorlet",
    "usetikzlibrary", "usepgfplotslibrary", "pgfplotsset", "tikzset", "tikzstyle",
    "newpage", "clearpage", "cleardoublepage", "pagebreak", "noindent", "centering",
    "frontmatter", "mainmatter", "backmatter", "pagenumbering", "thispagestyle", "pagestyle",
    "diagbox",
    "raggedright", "raggedleft", "par", "vspace", "hspace", "hfill", "vfill",
    "quad", "qquad", "xspace", "relax", "protect",
})


def _parse_latex_length_to_mm(raw_val: str, *, allow_zero: bool = False) -> Optional[float]:
    """Parse a LaTeX length specification (`cm`, `mm`, `in`, `pt`, `bp`, `pc`) into millimetres."""
    if not raw_val:
        return None
    s = raw_val.strip().strip("{}").strip()
    m = re.match(r"^([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*(cm|mm|in|pt|bp|pc)\b", s, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2).lower()
    if allow_zero:
        if val < 0:
            return None
    elif val <= 0:
        return None
    if unit == "mm":
        return val
    if unit == "cm":
        return val * 10.0
    if unit == "in":
        return val * 25.4
    if unit == "pt":
        # TeX point: 72.27 pt = 1 in = 25.4 mm
        return (val / 72.27) * 25.4
    if unit == "bp":
        # PostScript big point: 72 bp = 1 in = 25.4 mm
        return (val / 72.0) * 25.4
    if unit == "pc":
        # 1 pica = 12 TeX pt
        return (val * 12.0 / 72.27) * 25.4
    return None


def _split_top_level_options(opt_str: str) -> List[str]:
    """Split comma-separated LaTeX key=value options while respecting `{...}` nesting."""
    parts: List[str] = []
    cur: List[str] = []
    depth = 0
    for ch in opt_str or "":
        if ch == "{":
            depth += 1
            cur.append(ch)
        elif ch == "}":
            depth = max(0, depth - 1)
            cur.append(ch)
        elif ch == "," and depth == 0:
            tok = "".join(cur).strip()
            if tok:
                parts.append(tok)
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def _apply_geometry_option_list(opt_str: str, state: Dict[str, Any]) -> None:
    """Parse a single `geometry` option string into `state` (margin, top/bottom/left/right/inner/outer, paper)."""
    tokens = _split_top_level_options(opt_str)
    # Preserve TeX geometry precedence: broad margin= first, then hmargin/vmargin, then individual sides
    broad: List[Tuple[str, str]] = []
    axis_pairs: List[Tuple[str, str]] = []
    specific: List[Tuple[str, str]] = []

    for tok in tokens:
        if "=" in tok:
            k, v = tok.split("=", 1)
            k = k.strip().lower()
            v = v.strip()
            if k == "margin":
                broad.append((k, v))
            elif k in ("hmargin", "vmargin"):
                axis_pairs.append((k, v))
            else:
                specific.append((k, v))
        else:
            flag = tok.strip().lower()
            if flag in _PAPER_DIMENSIONS_MM:
                w_mm, h_mm = _PAPER_DIMENSIONS_MM[flag]
                state["paper_size"] = flag
                state["page_width_mm"] = w_mm
                state["page_height_mm"] = h_mm
                state["has_explicit_paper_size"] = True
            elif flag == "landscape":
                state["orientation"] = "landscape"
            elif flag == "portrait":
                state["orientation"] = "portrait"

    def _set_side(side: str, mm_val: Optional[float]) -> None:
        if mm_val is not None:
            state["margins_mm"][side] = mm_val
            state["has_explicit_geometry"] = True

    for _, v in broad:
        mm_v = _parse_latex_length_to_mm(v, allow_zero=True)
        if mm_v is not None:
            for side in ("top", "bottom", "left", "right"):
                _set_side(side, mm_v)

    for k, v in axis_pairs:
        inner_v = v.strip()
        if inner_v.startswith("{") and inner_v.endswith("}"):
            sub_vals = _split_top_level_options(inner_v[1:-1])
        else:
            sub_vals = [inner_v]
        if k == "hmargin":
            if len(sub_vals) >= 2:
                _set_side("left", _parse_latex_length_to_mm(sub_vals[0], allow_zero=True))
                _set_side("right", _parse_latex_length_to_mm(sub_vals[1], allow_zero=True))
            elif len(sub_vals) == 1:
                mm_v = _parse_latex_length_to_mm(sub_vals[0], allow_zero=True)
                _set_side("left", mm_v)
                _set_side("right", mm_v)
        elif k == "vmargin":
            if len(sub_vals) >= 2:
                _set_side("top", _parse_latex_length_to_mm(sub_vals[0], allow_zero=True))
                _set_side("bottom", _parse_latex_length_to_mm(sub_vals[1], allow_zero=True))
            elif len(sub_vals) == 1:
                mm_v = _parse_latex_length_to_mm(sub_vals[0], allow_zero=True)
                _set_side("top", mm_v)
                _set_side("bottom", mm_v)

    for k, v in specific:
        if k in ("top", "tmargin"):
            _set_side("top", _parse_latex_length_to_mm(v, allow_zero=True))
        elif k in ("bottom", "bmargin"):
            _set_side("bottom", _parse_latex_length_to_mm(v, allow_zero=True))
        elif k in ("left", "lmargin", "inner"):
            _set_side("left", _parse_latex_length_to_mm(v, allow_zero=True))
        elif k in ("right", "rmargin", "outer"):
            _set_side("right", _parse_latex_length_to_mm(v, allow_zero=True))
        elif k == "paper":
            p_low = v.strip().lower()
            if p_low in _PAPER_DIMENSIONS_MM:
                w_mm, h_mm = _PAPER_DIMENSIONS_MM[p_low]
                state["paper_size"] = p_low
                state["page_width_mm"] = w_mm
                state["page_height_mm"] = h_mm
                state["has_explicit_paper_size"] = True
            elif f"{p_low}paper" in _PAPER_DIMENSIONS_MM:
                pk = f"{p_low}paper"
                w_mm, h_mm = _PAPER_DIMENSIONS_MM[pk]
                state["paper_size"] = pk
                state["page_width_mm"] = w_mm
                state["page_height_mm"] = h_mm
                state["has_explicit_paper_size"] = True
        elif k == "paperwidth":
            mm_v = _parse_latex_length_to_mm(v)
            if mm_v is not None:
                state["page_width_mm"] = mm_v
                state["has_explicit_paper_size"] = True
        elif k == "paperheight":
            mm_v = _parse_latex_length_to_mm(v)
            if mm_v is not None:
                state["page_height_mm"] = mm_v
                state["has_explicit_paper_size"] = True


def extract_document_layout(tex_source: str) -> Dict[str, Any]:
    """Extract paper size, margins, base font size, line spacing, and documentclass from LaTeX source.

    Returns safe sensible defaults (A4 210x297mm, 11pt, 1.35 line spacing, 1.0/1.0/1.2/1.0 in margins)
    whenever the LaTeX preamble omits explicit directives, while flagging `has_explicit_*` booleans.
    """
    cleaned = _strip_line_comments(tex_source or "")
    doc_m = re.search(r"\\begin\{document\}", cleaned)
    preamble = cleaned[: doc_m.start()] if doc_m else cleaned
    early_body = cleaned[doc_m.end() :] if doc_m else ""

    # Default layout matching existing Multi-Writer Word defaults
    state: Dict[str, Any] = {
        "documentclass": "report",
        "chapter_page_break": False,
        "paper_size": "a4paper",
        "orientation": "portrait",
        "page_width_mm": 210.0,
        "page_height_mm": 297.0,
        "base_font_size_pt": 11.0,
        "line_spacing": 1.35,
        "line_spacing_source": "default",
        "margins_mm": {
            "top": 25.4,     # 1.0 in
            "bottom": 25.4,  # 1.0 in
            "left": 30.48,   # 1.2 in (3.0 cm binding default)
            "right": 25.4,   # 1.0 in
        },
        "has_explicit_geometry": False,
        "has_explicit_spacing": False,
        "has_explicit_font_size": False,
        "has_explicit_paper_size": False,
    }

    # 1. Parse \documentclass[options]{class}
    dc_m = re.search(r"\\documentclass\s*(?:\[([^\]]*)\])?\s*\{([^}]+)\}", preamble, flags=re.DOTALL)
    if dc_m:
        cls_opts = dc_m.group(1) or ""
        cls_name = dc_m.group(2).strip()
        state["documentclass"] = cls_name
        state["chapter_page_break"] = cls_name.lower() in _CHAPTER_CLASSES
        for tok in _split_top_level_options(cls_opts):
            tl = tok.strip().lower()
            if tl in _PAPER_DIMENSIONS_MM:
                w_mm, h_mm = _PAPER_DIMENSIONS_MM[tl]
                state["paper_size"] = tl
                state["page_width_mm"] = w_mm
                state["page_height_mm"] = h_mm
                state["has_explicit_paper_size"] = True
            elif tl == "landscape":
                state["orientation"] = "landscape"
            else:
                fm = re.match(r"^(?:fontsize\s*=\s*)?(9|10|11|12|14|17)pt$", tl)
                if fm:
                    state["base_font_size_pt"] = float(fm.group(1))
                    state["has_explicit_font_size"] = True
    elif re.search(r"\\chapter(?:\*)?(?:\[[^\]]*\])?\s*\{", early_body):
        state["chapter_page_break"] = True

    # 2. Parse \usepackage[...]{geometry} and \geometry{...} in order of declaration
    geom_pat = re.compile(
        r"\\usepackage\s*\[([^\]]*)\]\s*\{geometry\}|\\geometry\s*\{",
        flags=re.DOTALL,
    )
    pos = 0
    plen = len(preamble)
    while pos < plen:
        gm = geom_pat.search(preamble, pos)
        if not gm:
            break
        if gm.group(1) is not None:
            _apply_geometry_option_list(gm.group(1), state)
            pos = gm.end()
        else:
            inner_g, next_p = extract_balanced_arg(preamble, gm.end() - 1)
            if inner_g is not None:
                _apply_geometry_option_list(inner_g, state)
                pos = next_p
            else:
                pos = gm.end()

    # 3. Parse \usepackage[onehalfspacing|doublespacing|singlespacing]{setspace}
    ss_pkg = re.search(r"\\usepackage\s*\[([^\]]*)\]\s*\{setspace\}", preamble, flags=re.DOTALL)
    if ss_pkg:
        for tok in _split_top_level_options(ss_pkg.group(1)):
            tl = tok.strip().lower()
            if tl == "onehalfspacing":
                state["line_spacing"] = 1.5
                state["line_spacing_source"] = "onehalfspacing"
                state["has_explicit_spacing"] = True
            elif tl == "doublespacing":
                state["line_spacing"] = 2.0
                state["line_spacing_source"] = "doublespacing"
                state["has_explicit_spacing"] = True
            elif tl == "singlespacing":
                state["line_spacing"] = 1.0
                state["line_spacing_source"] = "singlespacing"
                state["has_explicit_spacing"] = True

    # Scan only the preamble and pre-section body opening so local spacing overrides inside
    # tables, figures, or minipages do not corrupt the document-wide line_spacing setting.
    body_prefix = early_body
    first_struct = re.search(r"\\(?:chapter|section|begin\{titlepage|begin\{table|begin\{figure|begin\{minipage)", body_prefix)
    if first_struct:
        body_prefix = body_prefix[: first_struct.start()]
    spacing_scan = preamble + "\n" + body_prefix

    spacing_pat = re.compile(
        r"\\(onehalfspacing|doublespacing|singlespacing)(?![a-zA-Z])|"
        r"\\(setstretch|linespread)\s*\{\s*([0-9]+(?:\.[0-9]+)?)\s*\}"
    )
    for sm in spacing_pat.finditer(spacing_scan):
        if sm.group(1):
            cmd = sm.group(1)
            if cmd == "onehalfspacing":
                state["line_spacing"] = 1.5
            elif cmd == "doublespacing":
                state["line_spacing"] = 2.0
            elif cmd == "singlespacing":
                state["line_spacing"] = 1.0
            state["line_spacing_source"] = cmd
            state["has_explicit_spacing"] = True
        elif sm.group(2):
            try:
                val = float(sm.group(3))
                if 0.8 <= val <= 3.5:
                    state["line_spacing"] = round(val, 4)
                    state["line_spacing_source"] = sm.group(2)
                    state["has_explicit_spacing"] = True
            except ValueError as exc:
                log_suppressed(_logger, f"Failed parsing line-spacing value {sm.group(3)!r}", exc)

    state["page_width_in"] = round(state["page_width_mm"] / 25.4, 4)
    state["page_height_in"] = round(state["page_height_mm"] / 25.4, 4)
    state["margins_mm"] = {k: round(v, 4) for k, v in state["margins_mm"].items()}
    state["margins_in"] = {k: round(v / 25.4, 4) for k, v in state["margins_mm"].items()}
    return state


def _is_protected_macro_name(name: str) -> bool:
    """Return True if a LaTeX command name is a built-in/structural command that must not be expanded."""
    if not name or "@" in name:
        return True
    if name in _PROTECTED_BUILTIN_COMMANDS:
        return True
    if name.startswith("the") and len(name) > 3 and name[3:].lower() in (
        "chapter", "section", "subsection", "subsubsection", "paragraph",
        "figure", "table", "equation", "page", "enumi", "enumii", "footnote",
    ):
        return True
    return False


def _parse_macro_definition_at(text: str, start_idx: int) -> Optional[Tuple[Dict[str, Any], int]]:
    """Parse a single `\\newcommand`/`\\renewcommand`/`\\providecommand`/`\\DeclareMathOperator` at `start_idx`."""
    n = len(text)
    m = re.match(
        r"\\(newcommand|renewcommand|providecommand|DeclareMathOperator)(\*?)",
        text[start_idx:],
    )
    if not m:
        return None
    kind = m.group(1)
    pos = start_idx + m.end()
    while pos < n and text[pos].isspace():
        pos += 1

    # Macro name: either {\foo} or \foo
    macro_name = ""
    if pos < n and text[pos] == "{":
        inner_name, pos = extract_balanced_arg(text, pos)
        if inner_name is None:
            return None
        nm = re.match(r"^\s*\\([a-zA-Z]+)\s*$", inner_name)
        if not nm:
            return None
        macro_name = nm.group(1)
    elif pos < n and text[pos] == "\\":
        nm = re.match(r"\\([a-zA-Z]+)", text[pos:])
        if not nm:
            return None
        macro_name = nm.group(1)
        pos += nm.end()
    else:
        return None

    while pos < n and text[pos].isspace():
        pos += 1

    if kind == "DeclareMathOperator":
        body, end_pos = extract_balanced_arg(text, pos)
        if body is None:
            return None
        return (
            {
                "name": macro_name,
                "nargs": 0,
                "default": None,
                "body": f"\\operatorname{{{body.strip()}}}",
                "kind": kind,
            },
            end_pos,
        )

    # Optional [nargs] and optional [default]
    nargs = 0
    default_arg: Optional[str] = None
    if pos < n and text[pos] == "[":
        n_str, next_p = extract_balanced_arg(text, pos, "[", "]")
        if n_str is None:
            return None
        n_clean = n_str.strip()
        if not n_clean.isdigit():
            return None
        nargs = int(n_clean)
        pos = next_p
        while pos < n and text[pos].isspace():
            pos += 1
        if pos < n and text[pos] == "[":
            def_str, next_p2 = extract_balanced_arg(text, pos, "[", "]")
            if def_str is None:
                return None
            default_arg = def_str
            pos = next_p2
            while pos < n and text[pos].isspace():
                pos += 1

    body, end_pos = extract_balanced_arg(text, pos)
    if body is None:
        return None

    return (
        {
            "name": macro_name,
            "nargs": nargs,
            "default": default_arg,
            "body": body,
            "kind": kind,
        },
        end_pos,
    )


def extract_user_macros(tex_source: str) -> Dict[str, Dict[str, Any]]:
    """Extract user-defined 0-arg and parameterized (`[1]`..`[4]`+) macros from LaTeX source.

    Supports `\\newcommand`, `\\renewcommand`, `\\providecommand`, and `\\DeclareMathOperator`
    while strictly skipping built-in structural commands.
    """
    cleaned = _strip_line_comments(tex_source or "")
    macros: Dict[str, Dict[str, Any]] = {}
    pat = re.compile(r"\\(?:newcommand|renewcommand|providecommand|DeclareMathOperator)\*?(?![a-zA-Z])")
    pos = 0
    n = len(cleaned)
    while pos < n:
        m = pat.search(cleaned, pos)
        if not m:
            break
        parsed = _parse_macro_definition_at(cleaned, m.start())
        if parsed is None:
            pos = m.end()
            continue
        info, end_pos = parsed
        pos = end_pos
        name = info["name"]
        nargs = info["nargs"]
        if _is_protected_macro_name(name) or nargs < 0 or nargs > 9:
            continue
        if info["kind"] == "providecommand" and name in macros:
            continue
        macros[name] = info
    return macros


_MACRO_PROTECT_PAT = re.compile(
    r"\\(?:newcommand|renewcommand|providecommand|DeclareMathOperator)\*?(?![a-zA-Z])|"
    r"\\begin\{(verbatim\*?|lstlisting\*?|minted\*?)\}|"
    r"\\verb\*?(.)"
)
_XSPACE_RE = re.compile(r"\\xspace(?![a-zA-Z])")
_PARAM_SLOT_RE = re.compile(r"#([1-9])")


def _expand_macros_single_pass(
    text: str,
    macros: Dict[str, Dict[str, Any]],
    macro_re: re.Pattern,
    max_output_chars: int,
    *,
    max_expansions: int = 25_000,
    deadline: Optional[float] = None,
) -> Tuple[str, bool, bool]:
    """Run one O(N) bounded macro-expansion pass, protecting definitions, verbatim blocks, and \\verb.

    Returns `(result_text, changed, limit_hit)`. When `max_output_chars`, `max_expansions`, or
    `deadline` would be exceeded, aborts immediately in O(1) without allocating oversized output.
    """
    out: List[str] = []
    out_len = 0
    changed = False
    expansions = 0
    pos = 0
    n = len(text)

    # Pre-clean macro bodies and parameter slot counts once per pass for O(1) pre-allocation size guards
    clean_specs: Dict[str, Tuple[int, Optional[str], str, int, Dict[int, int]]] = {}
    for m_name, m_spec in macros.items():
        b_clean = _XSPACE_RE.sub("", str(m_spec.get("body", "")))
        nargs = int(m_spec.get("nargs", 0))
        slot_counts: Dict[int, int] = {}
        static_len = len(b_clean)
        if nargs > 0 and "#" in b_clean:
            for pm in _PARAM_SLOT_RE.finditer(b_clean):
                idx_k = int(pm.group(1))
                if idx_k <= nargs:
                    slot_counts[idx_k] = slot_counts.get(idx_k, 0) + 1
                    static_len -= 2
        clean_specs[m_name] = (nargs, m_spec.get("default"), b_clean, static_len, slot_counts)

    # Cache regex cursors so non-matching patterns never rescan to EOF (eliminates O(N^2) blowup)
    m_prot = _MACRO_PROTECT_PAT.search(text, 0)
    m_mac = macro_re.search(text, 0)

    def _emit_str(chunk: str) -> bool:
        nonlocal out_len
        clen = len(chunk)
        if out_len + clen > max_output_chars:
            return False
        out.append(chunk)
        out_len += clen
        return True

    while pos < n:
        if out_len > max_output_chars:
            return text, False, True
        if expansions >= max_expansions:
            return text, False, True
        if deadline is not None and (expansions & 0xFF) == 0 and time.monotonic() > deadline:
            return text, False, True

        if m_prot is not None and m_prot.start() < pos:
            m_prot = _MACRO_PROTECT_PAT.search(text, pos)
        if m_mac is not None and m_mac.start() < pos:
            m_mac = macro_re.search(text, pos)

        # Pick earliest match between protected region and macro call
        if m_prot is not None and (m_mac is None or m_prot.start() <= m_mac.start()):
            if m_prot.start() > pos:
                if not _emit_str(text[pos : m_prot.start()]):
                    return text, False, True
            if m_prot.group(1):
                env_name = m_prot.group(1)
                end_env = _find_matching_env_end(text, env_name, m_prot.end())
                if end_env == -1:
                    if not _emit_str(text[m_prot.start() :]):
                        return text, False, True
                    return "".join(out), changed, False
                if not _emit_str(text[m_prot.start() : end_env]):
                    return text, False, True
                pos = end_env
            elif m_prot.group(2):
                delim = m_prot.group(2)
                end_d = text.find(delim, m_prot.end())
                if end_d == -1:
                    if not _emit_str(text[m_prot.start() : m_prot.end()]):
                        return text, False, True
                    pos = m_prot.end()
                else:
                    if not _emit_str(text[m_prot.start() : end_d + 1]):
                        return text, False, True
                    pos = end_d + 1
            else:
                parsed = _parse_macro_definition_at(text, m_prot.start())
                if parsed is not None:
                    _, end_def = parsed
                    if not _emit_str(text[m_prot.start() : end_def]):
                        return text, False, True
                    pos = end_def
                else:
                    if not _emit_str(text[m_prot.start() : m_prot.end()]):
                        return text, False, True
                    pos = m_prot.end()
            continue

        if m_mac is None:
            if not _emit_str(text[pos:]):
                return text, False, True
            break

        if m_mac.start() > pos:
            if not _emit_str(text[pos : m_mac.start()]):
                return text, False, True

        name = m_mac.group(1)
        spec_tuple = clean_specs.get(name)
        if spec_tuple is None:
            if not _emit_str(m_mac.group(0)):
                return text, False, True
            pos = m_mac.end()
            continue

        cur = m_mac.end()
        nargs, default_arg, body_clean, static_len, slot_counts = spec_tuple

        if nargs == 0:
            # Consume empty trailing {} commonly written after 0-arg macros (e.g. \cohort{})
            if cur + 1 < n and text[cur] == "{" and text[cur + 1] == "}":
                cur += 2
            if not _emit_str(body_clean):
                return text, False, True
            pos = cur
            changed = True
            expansions += 1
            continue

        # Collect parameterized arguments (#1 .. #nargs)
        args_vals: List[str] = []
        ok = True
        arg_start_idx = 0
        if default_arg is not None:
            look = cur
            while look < n and text[look].isspace():
                look += 1
            if look < n and text[look] == "[":
                opt_val, next_p = extract_balanced_arg(text, look, "[", "]")
                if opt_val is not None:
                    args_vals.append(opt_val)
                    cur = next_p
                else:
                    args_vals.append(default_arg)
            else:
                args_vals.append(default_arg)
            arg_start_idx = 1

        for _ in range(arg_start_idx, nargs):
            look = cur
            while look < n and text[look].isspace():
                look += 1
            if look < n and text[look] == "{":
                val, next_p = extract_balanced_arg(text, look)
                if val is None:
                    ok = False
                    break
                args_vals.append(val)
                cur = next_p
            elif look < n and text[look] not in ("\\", "%", "}", "\n"):
                args_vals.append(text[look])
                cur = look + 1
            else:
                ok = False
                break

        if not ok or len(args_vals) != nargs:
            if not _emit_str(m_mac.group(0)):
                return text, False, True
            pos = m_mac.end()
            continue

        # Pre-calculate expanded substitution size BEFORE calling re.sub to defeat OOM amplification
        est_len = static_len
        for idx_k, cnt_k in slot_counts.items():
            est_len += cnt_k * len(args_vals[idx_k - 1])
        if out_len + est_len > max_output_chars:
            return text, False, True

        # Single-pass substitution of #1..#9 so args containing #k are never double-substituted
        expanded_call = _PARAM_SLOT_RE.sub(
            lambda pm: args_vals[int(pm.group(1)) - 1] if int(pm.group(1)) <= len(args_vals) else pm.group(0),
            body_clean,
        )
        if not _emit_str(expanded_call):
            return text, False, True
        pos = cur
        changed = True
        expansions += 1

    return "".join(out), changed, False


def expand_user_macros(
    tex_source: str,
    max_depth: int = 8,
    macros: Optional[Dict[str, Dict[str, Any]]] = None,
    max_output_chars: Optional[int] = None,
) -> str:
    """Expand user-defined LaTeX macros safely with bounded O(N) expansion against macro bombs.

    If `macros` is omitted, extracts definitions automatically from `tex_source` via
    `extract_user_macros(tex_source)`. Protects macro definitions themselves and verbatim/listing/\\verb blocks.
    """
    if not tex_source:
        return ""
    active_macros = dict(macros) if macros is not None else extract_user_macros(tex_source)
    active_macros = {k: v for k, v in active_macros.items() if not _is_protected_macro_name(k)}
    if not active_macros:
        return tex_source

    # Anti-macro-bomb circuit breakers: cap depth, output bytes, expansions, and wall time
    depth_cap = max(1, min(int(max_depth), 32))
    if max_output_chars is None:
        eff_max_chars = max(len(tex_source) * 16, 200_000)
        eff_max_chars = min(eff_max_chars, max(len(tex_source) * 4, 2_000_000))
    else:
        eff_max_chars = max(len(tex_source), int(max_output_chars))

    # Longest-first alternation with negative alphabetic lookahead prevents prefix hijacking (\foo vs \foobar)
    names_sorted = sorted(active_macros.keys(), key=len, reverse=True)
    macro_re = re.compile(r"\\(" + "|".join(re.escape(nm) for nm in names_sorted) + r")(?![a-zA-Z])")

    cur_text = tex_source
    deadline = time.monotonic() + 2.0
    for _ in range(depth_cap):
        next_text, changed, limit_hit = _expand_macros_single_pass(
            cur_text,
            active_macros,
            macro_re,
            eff_max_chars,
            max_expansions=25_000,
            deadline=deadline,
        )
        if limit_hit:
            _logger.warning(
                "Macro expansion aborted safely at circuit breaker (len=%d, limit=%d)",
                len(cur_text),
                eff_max_chars,
            )
            break
        cur_text = next_text
        if not changed or len(cur_text) > eff_max_chars:
            break
    return cur_text


def sanitize_bookmark_name(label: str) -> str:
    """Convert any LaTeX `\\label{...}` into a valid ISO/IEC 29500 Word bookmark name (<=40 chars)."""
    raw = (label or "").strip()
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", raw)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    name = f"ref_{cleaned}" if cleaned else "ref_target"
    # Append deterministic SHA-1 suffix whenever sanitization altered/collapsed chars or exceeded 40 chars
    # so non-ASCII labels (e.g. CJK/Hebrew) and punctuation-distinct labels (fig:1.2 vs fig:1-2) never collide.
    if len(name) > 40 or (bool(raw) and cleaned != raw):
        digest = hashlib.sha1(raw.encode("utf-8", errors="replace")).hexdigest()[:8]
        prefix = name[:31].rstrip("_") or "ref"
        name = f"{prefix}_{digest}"
    return name


_LATEX_URL_CTRL_WS_RE = re.compile(r"[\x00-\x20\x7f]+")
_SAFE_LATEX_URL_SCHEME_RE = re.compile(r"^(?:https?://\S|ftp://\S|mailto:\S)", re.IGNORECASE)


def _clean_latex_url(raw_url: str) -> str:
    """Unescape LaTeX URL metacharacters cleanly while preserving raw URL syntax."""
    if not raw_url:
        return ""
    out = str(raw_url)
    out = out.replace(r"\~{}", "~")
    out = out.replace(r"\textasciitilde{}", "~")
    out = re.sub(r"\\textasciitilde(?![a-zA-Z])", "~", out)
    out = (
        out.replace(r"\~", "~")
        .replace(r"\_", "_")
        .replace(r"\%", "%")
        .replace(r"\&", "&")
        .replace(r"\#", "#")
        .replace(r"\$", "$")
        .replace(r"\{", "{")
        .replace(r"\}", "}")
    )
    return out.strip()


def _is_safe_latex_url(url: str) -> bool:
    """Allow ONLY safe external URL schemes (`http://`, `https://`, `mailto:`, `ftp://`)."""
    if not url:
        return False
    raw = str(url).strip()
    if not raw or re.search(r"[\x00-\x1f\x7f]", raw):
        return False
    compact = _LATEX_URL_CTRL_WS_RE.sub("", raw)
    if not compact:
        return False
    return bool(_SAFE_LATEX_URL_SCHEME_RE.match(raw)) and bool(_SAFE_LATEX_URL_SCHEME_RE.match(compact))


_VERBATIM_BEGIN_RE = re.compile(r"\\begin\{(verbatim\*?|lstlisting\*?|minted\*?)\}")
_INLINE_VERB_RE = re.compile(r"\\verb\*?(.)")
_URL_CMD_RE = re.compile(r"\\(?:url|href|nolinkurl)(?![a-zA-Z])\s*")


def _strip_line_comments(text: str) -> str:
    """Strip `%` line comments while preserving `\\%`, verbatim/code environments, `\\verb`, and `\\url`/`\\href`."""
    out_lines: List[str] = []
    active_verbatim_env: Optional[str] = None
    for line in text.splitlines():
        if active_verbatim_env is not None:
            out_lines.append(line)
            end_tag = f"\\end{{{active_verbatim_env}}}"
            if end_tag in line:
                active_verbatim_env = None
            continue

        i = 0
        n = len(line)
        cut = n
        while i < n:
            ch = line[i]
            if ch == "\\":
                # Check for start of verbatim/lstlisting/minted environment
                m_vb = _VERBATIM_BEGIN_RE.match(line, i)
                if m_vb:
                    env_name = m_vb.group(1)
                    end_tag = f"\\end{{{env_name}}}"
                    end_idx = line.find(end_tag, m_vb.end())
                    if end_idx != -1:
                        i = end_idx + len(end_tag)
                        continue
                    active_verbatim_env = env_name
                    break
                # Protect inline \verb<delim>...<delim>
                m_iv = _INLINE_VERB_RE.match(line, i)
                if m_iv:
                    delim = m_iv.group(1)
                    end_d = line.find(delim, m_iv.end())
                    i = (end_d + 1) if end_d != -1 else n
                    continue
                # Protect first argument of \url{...} / \href{...} / \nolinkurl{...} containing percent-encoding
                m_u = _URL_CMD_RE.match(line, i)
                if m_u and m_u.end() < n and line[m_u.end()] == "{":
                    _, end_u = extract_balanced_arg(line, m_u.end())
                    i = end_u if end_u > m_u.end() else (m_u.end() + 1)
                    continue
                i += 2
                continue
            if ch == "%":
                cut = i
                break
            i += 1
        out_lines.append(line[:cut])
    return "\n".join(out_lines)


_SI_PREFIXES: Dict[str, str] = {
    "yocto": "y", "zepto": "z", "atto": "a", "femto": "f", "pico": "p",
    "nano": "n", "micro": "μ", "milli": "m", "centi": "c", "deci": "d",
    "deca": "da", "deka": "da", "hecto": "h", "kilo": "k", "mega": "M",
    "giga": "G", "tera": "T", "peta": "P", "exa": "E", "zetta": "Z", "yotta": "Y",
    "kibi": "Ki", "mebi": "Mi", "gibi": "Gi", "tebi": "Ti", "pebi": "Pi",
}

_SI_UNITS: Dict[str, str] = {
    "metre": "m", "meter": "m", "gram": "g", "second": "s", "ampere": "A",
    "kelvin": "K", "mole": "mol", "candela": "cd", "hertz": "Hz",
    "newton": "N", "pascal": "Pa", "joule": "J", "watt": "W", "coulomb": "C",
    "volt": "V", "farad": "F", "ohm": "Ω", "siemens": "S", "weber": "Wb",
    "tesla": "T", "henry": "H", "degreeCelsius": "°C", "celsius": "°C",
    "degree": "°", "arcminute": "′", "arcsecond": "″",
    "radian": "rad", "steradian": "sr", "lumen": "lm", "lux": "lx",
    "becquerel": "Bq", "gray": "Gy", "sievert": "Sv", "katal": "kat",
    "litre": "L", "liter": "L", "minute": "min", "hour": "h", "day": "d",
    "tonne": "t", "electronvolt": "eV", "dalton": "Da", "atomicmassunit": "u",
    "angstrom": "Å", "bar": "bar", "percent": "%", "decibel": "dB",
    "byte": "B", "bit": "b", "basepair": "bp", "kilobase": "kb",
    "megabase": "Mb", "gigabase": "Gb", "neper": "Np", "bel": "B",
    "astronomicalunit": "au", "hectare": "ha",
}

_SUP_DIGITS = str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")


def _format_si_unit(unit_raw: str) -> str:
    """Format siunitx unit macros (e.g. `\\micro\\metre\\per\\second`) into clean Unicode (`μm/s`)."""
    s = (unit_raw or "").strip()
    if not s:
        return ""
    if "\\" not in s:
        return s

    out_parts: List[str] = []
    pending_prefix = ""
    pending_power = ""
    after_per = False
    i = 0
    n = len(s)

    while i < n:
        ch = s[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "\\":
            m = re.match(r"\\([a-zA-Z]+)", s[i:])
            if not m:
                if i + 1 < n:
                    out_parts.append(s[i + 1])
                    i += 2
                else:
                    i += 1
                continue
            cmd = m.group(1)
            i += m.end()

            if cmd == "per":
                if pending_prefix:
                    out_parts.append(pending_prefix)
                    pending_prefix = ""
                out_parts.append("/")
                after_per = True
                continue
            if cmd in ("squared", "cubed"):
                sup = "²" if cmd == "squared" else "³"
                if out_parts:
                    out_parts[-1] += sup
                else:
                    out_parts.append(sup)
                continue
            if cmd in ("square", "cubic"):
                pending_power = "²" if cmd == "square" else "³"
                continue
            if cmd in ("tothe", "raiseto"):
                while i < n and s[i].isspace():
                    i += 1
                exp_arg, next_i = extract_balanced_arg(s, i)
                if exp_arg is not None:
                    i = next_i
                    sup_txt = exp_arg.strip().translate(_SUP_DIGITS)
                    if cmd == "tothe" and out_parts:
                        out_parts[-1] += sup_txt
                    else:
                        pending_power = sup_txt
                continue
            if cmd in _SI_PREFIXES:
                pending_prefix += _SI_PREFIXES[cmd]
                continue
            if cmd in _SI_UNITS:
                unit_sym = pending_prefix + _SI_UNITS[cmd] + pending_power
                pending_prefix = ""
                pending_power = ""
                if out_parts and not after_per and out_parts[-1] != "/":
                    out_parts.append("·")
                out_parts.append(unit_sym)
                after_per = False
                continue
            # Unknown unit command: preserve clean text
            unit_sym = pending_prefix + cmd + pending_power
            pending_prefix = ""
            pending_power = ""
            if out_parts and not after_per and out_parts[-1] != "/":
                out_parts.append(" ")
            out_parts.append(unit_sym)
            after_per = False
            continue

        # Literal character chunk (e.g. '/', '^', 'm', 's')
        j = i
        while j < n and s[j] != "\\":
            j += 1
        lit = s[i:j].strip()
        i = j
        if lit:
            if pending_prefix:
                lit = pending_prefix + lit
                pending_prefix = ""
            if pending_power:
                lit = lit + pending_power
                pending_power = ""
            out_parts.append(lit)
            after_per = lit.endswith("/")

    if pending_prefix:
        out_parts.append(pending_prefix)
    if pending_power:
        out_parts.append(pending_power)
    return "".join(out_parts).strip()


def _format_unresolved_ref(label: str) -> str:
    """Format an unresolved LaTeX label clearly so parity audits catch missing targets."""
    lb = (label or "").strip()
    if ":" in lb:
        return f"[{lb}]"
    return f"[ref:{lb}]"


def _format_num(raw_num: str) -> str:
    s = raw_num.strip()
    if s.isdigit() and len(s) > 3:
        return f"{int(s):,}"
    if re.match(r"^\d+\.\d+$", s):
        ip, fp = s.split(".", 1)
        if len(ip) > 3:
            return f"{int(ip):,}.{fp}"
    return s


_CITATION_COMMANDS = {
    # BibLaTeX
    "parencite", "parencites", "cite", "cites", "autocite", "autocites",
    "textcite", "textcites",
    # natbib
    "citep", "citeP", "citet", "citeT", "citealp", "citealt",
    "citeauthor", "citeyear", "citeyearpar",
}


def _parse_citation_groups(
    s: str,
    start_idx: int,
    cmd: str,
    bib_db: Dict[str, Dict[str, str]],
    cited_keys: List[str],
) -> Tuple[str, int]:
    """Parse BibLaTeX and natbib citation commands including optional [pre][post] and multi-group commands."""
    n = len(s)
    pos = start_idx
    is_multi = cmd in ("parencites", "cites", "autocites", "textcites")
    is_narrative = cmd in ("textcite", "textcites", "citet", "citeT")
    is_alp = cmd == "citealp"
    is_alt = cmd == "citealt"
    is_author_only = cmd == "citeauthor"
    is_year_only = cmd == "citeyear"
    is_year_par = cmd == "citeyearpar"

    groups: List[Tuple[str, str, List[str]]] = []

    while pos < n:
        save_pos = pos
        while pos < n and s[pos].isspace():
            pos += 1

        opt_args: List[str] = []
        while pos < n and s[pos] == "[":
            inner, next_p = extract_balanced_arg(s, pos, "[", "]")
            if inner is None:
                break
            opt_args.append(inner.strip())
            pos = next_p
            while pos < n and s[pos].isspace():
                pos += 1

        if pos < n and s[pos] == "{":
            keys_str, next_p = extract_balanced_arg(s, pos, "{", "}")
            if keys_str is None:
                pos = save_pos
                break
            keys = [k.strip() for k in keys_str.split(",") if k.strip()]
            pre = _clean_plain_chunk(opt_args[0]) if len(opt_args) >= 2 else ""
            post = _clean_plain_chunk(opt_args[1]) if len(opt_args) >= 2 else (_clean_plain_chunk(opt_args[0]) if len(opt_args) == 1 else "")
            groups.append((pre, post, keys))
            pos = next_p
            if not is_multi:
                break
        else:
            pos = save_pos
            break

    if not groups:
        return "", start_idx

    formatted_parts: List[str] = []
    for pre, post, keys in groups:
        for k in keys:
            if k not in cited_keys:
                cited_keys.append(k)
        if is_narrative:
            for k in keys:
                item = format_citation_narrative(k, bib_db)
                if post:
                    item = item[:-1] + f", {post})" if item.endswith(")") else f"{item} ({post})"
                if pre:
                    item = f"{pre} {item}"
                formatted_parts.append(item)
        elif is_alt:
            for idx_k, k in enumerate(keys):
                item = format_citation_alt(k, bib_db)
                if idx_k == 0 and pre:
                    item = f"{pre} {item}"
                if idx_k == len(keys) - 1 and post:
                    item = f"{item}, {post}"
                formatted_parts.append(item)
        elif is_author_only:
            for k in keys:
                formatted_parts.append(format_citation_author(k, bib_db))
        elif is_year_only or is_year_par:
            for idx_k, k in enumerate(keys):
                item = format_citation_year(k, bib_db)
                if idx_k == 0 and pre:
                    item = f"{pre} {item}"
                if idx_k == len(keys) - 1 and post:
                    item = f"{item}, {post}"
                formatted_parts.append(item)
        else:
            # parencite / cite / autocite / citep / citealp
            for idx_k, k in enumerate(keys):
                item = format_citation_short(k, bib_db)
                if idx_k == 0 and pre:
                    item = f"{pre} {item}"
                if idx_k == len(keys) - 1 and post:
                    item = f"{item}, {post}"
                formatted_parts.append(item)

    if is_narrative or is_author_only:
        if len(formatted_parts) == 2:
            return f"{formatted_parts[0]} and {formatted_parts[1]}", pos
        return ", ".join(formatted_parts), pos

    if is_alp or is_alt or is_year_only:
        sep = "; " if is_alp else ", "
        return sep.join(formatted_parts), pos

    if is_year_par:
        return "(" + "; ".join(formatted_parts) + ")", pos

    return "(" + "; ".join(formatted_parts) + ")", pos


_CREF_PREFIX_MAP: Dict[str, Tuple[str, str, bool]] = {
    "fig": ("figure", "figures", False),
    "figure": ("figure", "figures", False),
    "tab": ("table", "tables", False),
    "table": ("table", "tables", False),
    "sec": ("section", "sections", False),
    "subsec": ("section", "sections", False),
    "subsubsec": ("section", "sections", False),
    "section": ("section", "sections", False),
    "ch": ("chapter", "chapters", False),
    "chap": ("chapter", "chapters", False),
    "chapter": ("chapter", "chapters", False),
    "app": ("appendix", "appendices", False),
    "appendix": ("appendix", "appendices", False),
    "eq": ("equation", "equations", True),
    "eqn": ("equation", "equations", True),
    "equation": ("equation", "equations", True),
    "lst": ("listing", "listings", False),
    "listing": ("listing", "listings", False),
}


def _cref_type_info(lbl: str) -> Tuple[str, str, bool]:
    if ":" in lbl:
        pfx = lbl.split(":", 1)[0].strip().lower()
        if pfx in _CREF_PREFIX_MAP:
            return _CREF_PREFIX_MAP[pfx]
    return ("", "", False)


def _clean_plain_chunk(t: str) -> str:
    """Clean a plain-text chunk (outside macros/math) into crisp Unicode text."""
    if not t:
        return ""
    out = clean_latex_accents(t)
    out = out.replace(r"\%", "%").replace(r"\_", "_").replace(r"\&", "&")
    out = out.replace(r"\#", "#").replace(r"\$", "$").replace(r"\{", "{").replace(r"\}", "}")
    out = out.replace(r"\textbackslash", "\\").replace(r"\textasciitilde", "XYZLITERALTILDEXYZ")
    out = out.replace(r"\textunderscore", "_").replace(r"\textendash", "–").replace(r"\textemdash", "—")
    out = out.replace(r"\quad", "  ").replace(r"\qquad", "    ").replace(r"\,", " ").replace(r"\;", " ").replace(r"\!", "")
    out = out.replace(r"\ ", " ").replace(r"\-", "")
    out = out.replace("{,}", ",").replace("{:}", ":")
    out = out.replace("---", "—").replace("--", "–")
    # Replace LaTeX non-breaking tie `~` with Unicode NBSP (\u00a0), preserving standalone `~` surrounded by spaces (e.g. `~ 90%`)
    out = re.sub(r"(?<!^)(?<!\s)~|~(?!$)(?!\s)", "\u00a0", out)
    out = out.replace("XYZLITERALTILDEXYZ", "~")
    out = out.replace("``", "“").replace("''", "”")
    sym_map = [
        (r"\\geq(?![a-zA-Z])", "≥"), (r"\\ge(?![a-zA-Z])", "≥"),
        (r"\\leq(?![a-zA-Z])", "≤"), (r"\\le(?![a-zA-Z])", "≤"),
        (r"\\neq(?![a-zA-Z])", "≠"), (r"\\ne(?![a-zA-Z])", "≠"),
        (r"\\neg(?![a-zA-Z])", "¬"), (r"\\pm(?![a-zA-Z])", "±"),
        (r"\\times(?![a-zA-Z])", "×"), (r"\\cdot(?![a-zA-Z])", "·"),
        (r"\\approx(?![a-zA-Z])", "≈"), (r"\\equiv(?![a-zA-Z])", "≡"),
        (r"\\simeq(?![a-zA-Z])", "≃"), (r"\\sim(?![a-zA-Z])", "~"),
        (r"\\to(?![a-zA-Z])", "→"), (r"\\rightarrow(?![a-zA-Z])", "→"), (r"\\leftarrow(?![a-zA-Z])", "←"),
        (r"\\in(?![a-zA-Z])", "∈"), (r"\\Delta(?![a-zA-Z])", "Δ"),
        (r"\\Sigma(?![a-zA-Z])", "Σ"), (r"\\Omega(?![a-zA-Z])", "Ω"),
        (r"\\alpha(?![a-zA-Z])", "α"), (r"\\beta(?![a-zA-Z])", "β"),
        (r"\\gamma(?![a-zA-Z])", "γ"), (r"\\mu(?![a-zA-Z])", "μ"),
        (r"\\sigma(?![a-zA-Z])", "σ"), (r"\\phi(?![a-zA-Z])", "φ"),
        (r"\\chi(?![a-zA-Z])", "χ"), (r"\\pi(?![a-zA-Z])", "π"),
        (r"\\partial(?![a-zA-Z])", "∂"), (r"\\nabla(?![a-zA-Z])", "∇"),
        (r"\\dagger(?![a-zA-Z])", "†"), (r"\\ddagger(?![a-zA-Z])", "‡"),
        (r"\\mathsection(?![a-zA-Z])", "§"), (r"\\S(?![a-zA-Z])", "§"),
        (r"\\mathparagraph(?![a-zA-Z])", "¶"), (r"\\P(?![a-zA-Z])", "¶"),
        (r"\\ell(?![a-zA-Z])", "ℓ"),
        (r"\\bullet(?![a-zA-Z])", "•"), (r"\\ast(?![a-zA-Z])", "*"),
        (r"\\sum(?![a-zA-Z])", "∑"), (r"\\prod(?![a-zA-Z])", "∏"),
        (r"\\infty(?![a-zA-Z])", "∞"), (r"\\ldots(?![a-zA-Z])", "…"),
        (r"\\dots(?![a-zA-Z])", "…"), (r"\\cdots(?![a-zA-Z])", "⋯"),
    ]
    for pat, rep in sym_map:
        out = re.sub(pat, rep, out)
    return out


_LAYOUT_NOOP_ZERO_ARG = {
    "noindent", "centering", "raggedright", "raggedleft", "par", "hfill", "vfill",
    "smallskip", "medskip", "bigskip", "smallbreak", "medbreak", "bigbreak",
    "tiny", "scriptsize", "footnotesize", "small",
    "normalsize", "large", "Large", "LARGE", "huge", "Huge", "bfseries", "itshape",
    "mdseries", "upshape", "slshape", "scshape", "sffamily", "rmfamily", "ttfamily",
    "normalfont", "normalcolor", "selectfont", "relax",
    "hline", "toprule", "midrule", "bottomrule", "arraybackslash", "protect", "strut",
    "tableofcontents", "listoffigures", "listoftables", "printnomenclature", "clearpage",
    "cleardoublepage", "newpage", "pagebreak", "nopagebreak", "linebreak", "nolinebreak",
    "allowbreak", "goodbreak", "sloppy", "fussy", "UrlFont", "onecolumn",
    "fboxsep", "fboxrule", "tabcolsep", "arrayrulewidth",
    "textwidth", "linewidth", "columnwidth", "textheight", "paperwidth", "paperheight",
    "baselineskip", "parskip", "parindent", "hsize", "vsize",
    "enspace", "thinspace", "negthinspace", "newline",
}

_LAYOUT_NOOP_ONE_ARG = {
    "label", "vspace", "hspace", "setstretch", "thispagestyle", "pagestyle",
    "pagenumbering", "color", "pagecolor", "rowcolor", "cellcolor", "captionsetup",
    "hypersetup", "phantom", "hphantom", "vphantom", "cline", "cmidrule", "bibliographystyle",
}

_LAYOUT_NOOP_TWO_ARG = {
    "setlength", "addtolength", "renewcommand", "newcommand", "providecommand",
    "setcounter", "addtocounter", "fontsize", "definecolor",
}


def parse_latex_to_runs(
    text: str,
    bib_db: Optional[Dict[str, Dict[str, str]]] = None,
    cited_keys: Optional[List[str]] = None,
    label_map: Optional[Dict[str, str]] = None,
    nameref_map: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """Recursively parse LaTeX text into rich OpenXML runs preserving nested formatting and links."""
    if not text:
        return []

    bib_db = bib_db or {}
    cited_keys = cited_keys if cited_keys is not None else []
    label_map = label_map or {}
    nameref_map = nameref_map or {}

    cleaned_raw = _strip_line_comments(text)
    raw = re.sub(r"\s*\n\s*", " ", cleaned_raw)

    runs: List[Dict[str, Any]] = []

    def _emit(
        chunk: str,
        bold: bool = False,
        italic: bool = False,
        mono: bool = False,
        sub: bool = False,
        sup: bool = False,
        underline: bool = False,
        uppercase: bool = False,
        anchor: Optional[str] = None,
        url: Optional[str] = None,
    ) -> None:
        chunk = _strip_xml_illegal_chars(chunk)
        if not chunk:
            return
        if uppercase:
            chunk = chunk.upper()
        # Coalesce adjacent runs sharing identical formatting and link targets to minimize Word XML run bloat
        if runs:
            prev = runs[-1]
            if (
                not prev.get("omml_latex")
                and prev.get("bold") == bold
                and prev.get("italic") == italic
                and prev.get("mono") == mono
                and prev.get("sub") == sub
                and prev.get("sup") == sup
                and prev.get("underline", False) == underline
                and prev.get("anchor") == anchor
                and prev.get("url") == url
            ):
                prev["text"] += chunk
                return
        entry: Dict[str, Any] = dict(
            text=chunk,
            bold=bold,
            italic=italic,
            mono=mono,
            sub=sub,
            sup=sup,
            underline=underline,
        )
        if anchor:
            entry["anchor"] = anchor
        if url:
            entry["url"] = url
        runs.append(entry)

    _rec_depth = 0
    _MAX_INLINE_DEPTH = 64

    # Precompute matching '{' -> '}' indices once in O(N) so deep/unclosed braces never cause O(D*N) scans
    _root_brace_map: Dict[int, int] = {}
    if "{" in raw:
        _bstack: List[int] = []
        _bi = 0
        _bn = len(raw)
        while _bi < _bn:
            _bch = raw[_bi]
            if _bch == "\\" and _bi + 1 < _bn:
                _bi += 2
                continue
            if _bch == "{":
                _bstack.append(_bi)
            elif _bch == "}":
                if _bstack:
                    _root_brace_map[_bstack.pop()] = _bi
            _bi += 1

    def _parse(
        s: str,
        bold: bool = False,
        italic: bool = False,
        mono: bool = False,
        sub: bool = False,
        sup: bool = False,
        underline: bool = False,
        uppercase: bool = False,
        anchor: Optional[str] = None,
        url: Optional[str] = None,
        _bmap: Optional[Dict[int, int]] = None,
        _boff: int = 0,
    ) -> None:
        nonlocal _rec_depth
        if _rec_depth >= _MAX_INLINE_DEPTH:
            txt = _clean_plain_chunk(s)
            if txt:
                _emit(
                    txt,
                    bold=bold,
                    italic=italic,
                    mono=mono,
                    sub=sub,
                    sup=sup,
                    underline=underline,
                    uppercase=uppercase,
                    anchor=anchor,
                    url=url,
                )
            return
        _rec_depth += 1
        try:
            _parse_impl(
                s,
                bold=bold,
                italic=italic,
                mono=mono,
                sub=sub,
                sup=sup,
                underline=underline,
                uppercase=uppercase,
                anchor=anchor,
                url=url,
                _bmap=_bmap,
                _boff=_boff,
            )
        finally:
            _rec_depth -= 1

    def _parse_impl(
        s: str,
        bold: bool = False,
        italic: bool = False,
        mono: bool = False,
        sub: bool = False,
        sup: bool = False,
        underline: bool = False,
        uppercase: bool = False,
        anchor: Optional[str] = None,
        url: Optional[str] = None,
        _bmap: Optional[Dict[int, int]] = None,
        _boff: int = 0,
    ) -> None:
        i = 0
        n = len(s)
        plain_buf: List[str] = []

        def _extract_brace(pos_idx: int) -> Tuple[Optional[str], int]:
            if _bmap is not None:
                if pos_idx >= n or s[pos_idx] != "{":
                    return None, pos_idx
                abs_cl = _bmap.get(_boff + pos_idx)
                if abs_cl is None or abs_cl >= _boff + n:
                    return None, pos_idx
                rel_cl = abs_cl - _boff
                return s[pos_idx + 1 : rel_cl], rel_cl + 1
            return extract_balanced_arg(s, pos_idx)

        def _flush_plain() -> None:
            if plain_buf:
                txt = _clean_plain_chunk("".join(plain_buf))
                plain_buf.clear()
                if txt:
                    _emit(
                        txt,
                        bold=bold,
                        italic=italic,
                        mono=mono,
                        sub=sub,
                        sup=sup,
                        underline=underline,
                        uppercase=uppercase,
                        anchor=anchor,
                        url=url,
                    )

        # Scan character-by-character dispatching inline math ($...$), scoped groups ({...}), and \commands
        while i < n:
            ch = s[i]

            # Inline math $...$
            if ch == "$":
                _flush_plain()
                if i + 1 < n and s[i + 1] == "$":
                    end_m = s.find("$$", i + 2)
                    if end_m != -1:
                        m_runs = parse_math_to_runs(s[i + 2 : end_m])
                        for mr in m_runs:
                            _emit(
                                mr.get("text", ""),
                                bold=bold or mr.get("bold", False),
                                italic=italic or mr.get("italic", False),
                                mono=mono or mr.get("mono", False),
                                sub=sub or mr.get("sub", False),
                                sup=sup or mr.get("sup", False),
                                underline=underline,
                                uppercase=uppercase,
                                anchor=anchor,
                                url=url,
                            )
                        i = end_m + 2
                        continue
                j = i + 1
                while j < n:
                    if s[j] == "\\" and j + 1 < n:
                        j += 2
                        continue
                    if s[j] == "$":
                        break
                    j += 1
                if j < n:
                    math_body = s[i + 1 : j]
                    m_runs = parse_math_to_runs(math_body)
                    # Promote ONLY structural inline math (\frac, \sum, \prod, \int, \sqrt, \binom,
                    # \overset, \underset, \overline, \begin{...}) to native Cambria Math <m:oMath>,
                    # keeping simple subscripts/superscripts (e.g. $F_2$, $10^{-4}$) as native Word runs!
                    if (
                        not anchor
                        and not url
                        and not sub
                        and not sup
                        and re.search(
                            r"\\(?:(?:d|t)?frac|(?:d|t)?binom|choose|sqrt|sum|prod|i{1,3}nt|oint|"
                            r"bigcup|bigcap|overset|underset|stackrel|begin)(?![a-zA-Z])",
                            math_body,
                        )
                    ):
                        fallback_txt = _strip_xml_illegal_chars("".join(mr.get("text", "") for mr in m_runs))
                        if fallback_txt:
                            runs.append({
                                "text": fallback_txt,
                                "omml_latex": math_body,
                                "bold": bold,
                                "italic": italic,
                                "mono": False,
                                "sub": False,
                                "sup": False,
                                "underline": underline,
                            })
                            i = j + 1
                            continue
                    for mr in m_runs:
                        _emit(
                            mr.get("text", ""),
                            bold=bold or mr.get("bold", False),
                            italic=italic or mr.get("italic", False),
                            mono=mono or mr.get("mono", False),
                            sub=sub or mr.get("sub", False),
                            sup=sup or mr.get("sup", False),
                            underline=underline,
                            uppercase=uppercase,
                            anchor=anchor,
                            url=url,
                        )
                    i = j + 1
                    continue
                plain_buf.append("$")
                i += 1
                continue

            # Scoped group { ... } (O(1) lookup via precomputed brace map + iterative redundant-brace peeling)
            if ch == "{":
                if _bmap is not None:
                    abs_open = _boff + i
                    abs_close = _bmap.get(abs_open)
                    if abs_close is None or abs_close >= _boff + n:
                        i += 1
                        continue
                    end_pos = (abs_close - _boff) + 1
                    cur_open = abs_open
                    cur_close = abs_close
                    while cur_open + 1 < cur_close - 1:
                        nxt_open = cur_open + 1
                        nxt_close = cur_close - 1
                        if raw[nxt_open] == "{" and _bmap.get(nxt_open) == nxt_close:
                            cur_open = nxt_open
                            cur_close = nxt_close
                        else:
                            break
                    inner = raw[cur_open + 1 : cur_close]
                    inner_boff = cur_open + 1
                else:
                    inner, end_pos = extract_balanced_arg(s, i)
                    inner_boff = 0
                if inner is not None:
                    _flush_plain()
                    grp_bold = bold
                    grp_italic = italic
                    grp_mono = mono
                    inner_s = inner.lstrip()
                    lstrip_delta = len(inner) - len(inner_s)
                    sw_delta = 0
                    while True:
                        col_m = re.match(r"^\\(?:page)?color(?:\[[^\]]*\])?\{[^}]*\}\s*", inner_s)
                        if col_m:
                            sw_delta += col_m.end()
                            inner_s = inner_s[col_m.end() :]
                            continue
                        fs_m = re.match(r"^\\fontsize\{[^}]*\}\{[^}]*\}\s*", inner_s)
                        if fs_m:
                            sw_delta += fs_m.end()
                            inner_s = inner_s[fs_m.end() :]
                            continue
                        sw_m = re.match(
                            r"^\\(bfseries|itshape|slshape|scshape|upshape|mdseries|ttfamily|UrlFont|"
                            r"tiny|scriptsize|footnotesize|small|normalsize|large|Large|LARGE|huge|Huge|"
                            r"sffamily|rmfamily|normalfont|normalcolor|selectfont|raggedright|raggedleft|"
                            r"centering|noindent|relax|protect)(?![a-zA-Z])\s*",
                            inner_s,
                        )
                        if not sw_m:
                            break
                        sw = sw_m.group(1)
                        if sw == "bfseries":
                            grp_bold = True
                        elif sw in ("itshape", "slshape"):
                            grp_italic = True
                        elif sw in ("ttfamily", "UrlFont"):
                            grp_mono = True
                        sw_delta += sw_m.end()
                        inner_s = inner_s[sw_m.end() :]
                    if inner_s:
                        _parse(
                            inner_s,
                            bold=grp_bold,
                            italic=grp_italic,
                            mono=grp_mono,
                            sub=sub,
                            sup=sup,
                            underline=underline,
                            uppercase=uppercase,
                            anchor=anchor,
                            url=url,
                            _bmap=_bmap,
                            _boff=(inner_boff + lstrip_delta + sw_delta) if _bmap is not None else 0,
                        )
                    i = end_pos
                    continue
                i += 1
                continue

            if ch == "}":
                i += 1
                continue

            # Backslash commands
            if ch == "\\":
                if i + 1 >= n:
                    break
                nxt = s[i + 1]

                # Inline math \( ... \)
                if nxt == "(":
                    end_m = s.find(r"\)", i + 2)
                    if end_m != -1:
                        _flush_plain()
                        for mr in parse_math_to_runs(s[i + 2 : end_m]):
                            _emit(
                                mr.get("text", ""),
                                bold=bold or mr.get("bold", False),
                                italic=italic or mr.get("italic", False),
                                mono=mono or mr.get("mono", False),
                                sub=sub or mr.get("sub", False),
                                sup=sup or mr.get("sup", False),
                                underline=underline,
                                uppercase=uppercase,
                                anchor=anchor,
                                url=url,
                            )
                        i = end_m + 2
                        continue

                # Line break \\ or \\[0.4em]
                if nxt == "\\":
                    _flush_plain()
                    i += 2
                    if i < n and s[i] == "*":
                        i += 1
                    while i < n and s[i].isspace():
                        i += 1
                    if i < n and s[i] == "[":
                        _, end_sq = extract_balanced_arg(s, i, "[", "]")
                        i = end_sq if end_sq > i else i + 1
                    _emit("\n", bold=bold, italic=italic, mono=mono, anchor=anchor, url=url)
                    continue

                # Escaped single characters & accents like \'e, \"o, \%, \_, \&, \#, \$
                if not nxt.isalpha():
                    if nxt in ("'", '"', "`", "^", "~", "="):
                        if i + 2 < n and s[i + 2] == "{":
                            _, end_a = extract_balanced_arg(s, i + 2)
                            plain_buf.append(s[i:end_a])
                            i = end_a
                            continue
                        elif i + 2 < n:
                            plain_buf.append(s[i : i + 3])
                            i += 3
                            continue
                    plain_buf.append(s[i : i + 2])
                    i += 2
                    continue

                m_cmd = re.match(r"\\([a-zA-Z]+)(\*?)", s[i:])
                if not m_cmd:
                    i += 1
                    continue
                cmd = m_cmd.group(1)
                after_cmd = i + m_cmd.end()

                # Single-letter accent commands \c{c}, \v{s}, \u{g}, \H{o}, \k{a}
                if cmd in ("c", "v", "u", "H", "k") and after_cmd < n and s[after_cmd] == "{":
                    _, end_a = extract_balanced_arg(s, after_cmd)
                    plain_buf.append(s[i:end_a])
                    i = end_a
                    continue

                # Special character commands
                if cmd in ("l", "L", "o", "O", "aa", "AA", "ss", "ae", "AE", "oe", "OE"):
                    plain_buf.append(s[i:after_cmd])
                    i = after_cmd
                    continue

                # Citations (BibLaTeX + natbib)
                if cmd in _CITATION_COMMANDS:
                    _flush_plain()
                    cite_str, new_pos = _parse_citation_groups(s, after_cmd, cmd, bib_db, cited_keys)
                    if cite_str:
                        _emit(cite_str, bold=bold, italic=italic, mono=mono, uppercase=uppercase, anchor=anchor, url=url)
                        i = new_pos
                        continue
                    i = after_cmd
                    continue

                # Cross-references (with clickable bookmark anchors and multi-label \cref/\Cref support)
                if cmd in ("ref", "eqref", "nameref", "pageref", "autoref", "cref", "Cref"):
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    arg, end_p = extract_balanced_arg(s, cur)
                    if arg is not None:
                        _flush_plain()
                        raw_labels = [lb.strip() for lb in arg.split(",") if lb.strip()]
                        if cmd in ("cref", "Cref") and raw_labels:
                            capitalize = cmd == "Cref"
                            # Group labels by cleveref type while preserving order
                            grouped: List[Tuple[Tuple[str, str, bool], List[str]]] = []
                            for lb in raw_labels:
                                tinfo = _cref_type_info(lb)
                                if grouped and grouped[-1][0] == tinfo:
                                    grouped[-1][1].append(lb)
                                else:
                                    grouped.append((tinfo, [lb]))

                            for g_idx, ((sing, plur, is_eq), g_lbls) in enumerate(grouped):
                                if g_idx > 0:
                                    _emit(" and " if g_idx == len(grouped) - 1 else ", ", bold=bold, italic=italic, uppercase=uppercase)
                                word = plur if len(g_lbls) > 1 else sing
                                if word:
                                    if capitalize and g_idx == 0:
                                        word = word[0].upper() + word[1:]
                                    _emit(f"{word} ", bold=bold, italic=italic, uppercase=uppercase)
                                for l_idx, lb in enumerate(g_lbls):
                                    if l_idx > 0:
                                        if len(g_lbls) == 2:
                                            _emit(" and ", bold=bold, italic=italic, uppercase=uppercase)
                                        elif l_idx == len(g_lbls) - 1:
                                            _emit(", and ", bold=bold, italic=italic, uppercase=uppercase)
                                        else:
                                            _emit(", ", bold=bold, italic=italic, uppercase=uppercase)
                                    val = label_map[lb] if lb in label_map else _format_unresolved_ref(lb)
                                    disp = f"({val})" if is_eq else val
                                    _emit(
                                        disp,
                                        bold=bold,
                                        italic=italic,
                                        uppercase=uppercase,
                                        anchor=sanitize_bookmark_name(lb),
                                    )
                        elif cmd == "autoref" and raw_labels:
                            lb = raw_labels[0]
                            sing, _, is_eq = _cref_type_info(lb)
                            val = label_map[lb] if lb in label_map else _format_unresolved_ref(lb)
                            if sing:
                                word = sing[0].upper() + sing[1:]
                                _emit(f"{word} ", bold=bold, italic=italic, uppercase=uppercase)
                            disp = f"({val})" if is_eq else val
                            _emit(
                                disp,
                                bold=bold,
                                italic=italic,
                                uppercase=uppercase,
                                anchor=sanitize_bookmark_name(lb),
                            )
                        elif cmd == "nameref" and raw_labels:
                            lb = raw_labels[0]
                            val = nameref_map.get(lb) or label_map.get(lb) or _format_unresolved_ref(lb)
                            _emit(
                                val,
                                bold=bold,
                                italic=italic,
                                uppercase=uppercase,
                                anchor=sanitize_bookmark_name(lb),
                            )
                        elif cmd == "eqref" and raw_labels:
                            for l_idx, lb in enumerate(raw_labels):
                                if l_idx > 0:
                                    _emit(", ", bold=bold, italic=italic, uppercase=uppercase)
                                val = label_map[lb] if lb in label_map else _format_unresolved_ref(lb)
                                _emit(
                                    f"({val})",
                                    bold=bold,
                                    italic=italic,
                                    uppercase=uppercase,
                                    anchor=sanitize_bookmark_name(lb),
                                )
                        elif raw_labels:
                            for l_idx, lb in enumerate(raw_labels):
                                if l_idx > 0:
                                    _emit(", ", bold=bold, italic=italic, uppercase=uppercase)
                                val = label_map[lb] if lb in label_map else _format_unresolved_ref(lb)
                                _emit(
                                    val,
                                    bold=bold,
                                    italic=italic,
                                    uppercase=uppercase,
                                    anchor=sanitize_bookmark_name(lb),
                                )
                        i = end_p
                        continue

                # \hyperref[target_label]{display text} -> clickable internal bookmark hyperlink preserving nested styles
                if cmd == "hyperref":
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    if cur < n and s[cur] == "[":
                        lbl_arg, p1 = extract_balanced_arg(s, cur, "[", "]")
                        if lbl_arg is not None:
                            cur = p1
                            while cur < n and s[cur].isspace():
                                cur += 1
                            txt_arg, p2 = extract_balanced_arg(s, cur, "{", "}")
                            if txt_arg is not None:
                                _flush_plain()
                                target_lbl = lbl_arg.strip()
                                target_anchor = sanitize_bookmark_name(target_lbl) if target_lbl else anchor
                                _parse(
                                    txt_arg,
                                    bold=bold,
                                    italic=italic,
                                    mono=mono,
                                    sub=sub,
                                    sup=sup,
                                    underline=underline,
                                    uppercase=uppercase,
                                    anchor=target_anchor,
                                    url=None if target_anchor else url,
                                )
                                i = p2
                                continue
                    elif cur < n and s[cur] == "{":
                        # Legacy 4-argument form \hyperref{url}{category}{name}{text}
                        a1, p1 = extract_balanced_arg(s, cur, "{", "}")
                        if a1 is not None:
                            cur2 = p1
                            extra_args: List[str] = []
                            for _ in range(3):
                                while cur2 < n and s[cur2].isspace():
                                    cur2 += 1
                                if cur2 < n and s[cur2] == "{":
                                    ax, px = extract_balanced_arg(s, cur2, "{", "}")
                                    if ax is None:
                                        break
                                    extra_args.append(ax)
                                    cur2 = px
                                else:
                                    break
                            if len(extra_args) == 3:
                                _flush_plain()
                                clean_u = _clean_latex_url(a1)
                                safe_u = clean_u if _is_safe_latex_url(clean_u) else None
                                _parse(
                                    extra_args[2],
                                    bold=bold,
                                    italic=italic,
                                    mono=mono,
                                    sub=sub,
                                    sup=sup,
                                    underline=underline,
                                    uppercase=uppercase,
                                    anchor=None if safe_u else anchor,
                                    url=safe_u,
                                )
                                i = cur2
                                continue

                # \texorpdfstring{tex}{pdf}
                if cmd == "texorpdfstring":
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    a1, p1 = extract_balanced_arg(s, cur)
                    if a1 is not None:
                        cur = p1
                        while cur < n and s[cur].isspace():
                            cur += 1
                        a2, p2 = extract_balanced_arg(s, cur)
                        if a2 is not None:
                            _flush_plain()
                            _parse(a1, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                            i = p2
                            continue

                # Formatting macros
                if cmd in ("textbf", "textit", "emph", "underline", "MakeUppercase", "textsuperscript", "textsubscript", "textsc", "textrm", "textsf", "mbox", "fbox", "operatorname"):
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    arg, end_p = _extract_brace(cur)
                    if arg is not None:
                        _flush_plain()
                        _parse(
                            arg,
                            bold=bold or (cmd == "textbf"),
                            italic=italic or (cmd in ("textit", "emph")),
                            mono=mono,
                            sub=sub or (cmd == "textsubscript"),
                            sup=sup or (cmd == "textsuperscript"),
                            underline=underline or (cmd == "underline"),
                            uppercase=uppercase or (cmd == "MakeUppercase"),
                            anchor=anchor,
                            url=url,
                            _bmap=_bmap,
                            _boff=(_boff + cur + 1) if _bmap is not None else 0,
                        )
                        i = end_p
                        continue

                # \verb<delim>...<delim> and \verb*<delim>...<delim> accept any non-whitespace delimiter character
                if cmd == "verb":
                    if after_cmd < n and not s[after_cmd].isspace():
                        delim = s[after_cmd]
                        end_d = s.find(delim, after_cmd + 1)
                        if end_d != -1:
                            _flush_plain()
                            _emit(
                                s[after_cmd + 1 : end_d],
                                bold=bold,
                                italic=italic,
                                mono=True,
                                sub=sub,
                                sup=sup,
                                uppercase=uppercase,
                                anchor=anchor,
                                url=url,
                            )
                            i = end_d + 1
                            continue
                    i = after_cmd
                    continue

                # \code{...}, \texttt{...}, \path{...}, \url{...}, \nolinkurl{...}
                if cmd in ("code", "texttt", "path", "url", "nolinkurl"):
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    arg, end_p = extract_balanced_arg(s, cur)
                    if arg is not None:
                        _flush_plain()
                        c_raw = arg
                        # Strip embedded LaTeX color/font/break switches inside \texttt{...} or \code{...}
                        if cmd in ("texttt", "code"):
                            c_raw = re.sub(r"\\(?:page)?color(?:\[[^\]]*\])?\{[^}]*\}\s*", "", c_raw)
                            c_raw = re.sub(r"\\allowbreak(?:\{\})?", "", c_raw)
                            c_raw = re.sub(
                                r"\\(?:footnotesize|scriptsize|small|tiny|normalsize|bfseries|itshape|ttfamily|selectfont|relax)(?![a-zA-Z])\s*",
                                "",
                                c_raw,
                            )
                            c_raw = re.sub(r"\\textcolor(?:\[[^\]]*\])?\{[^}]*\}\{([^{}]*)\}", r"\1", c_raw)
                            c_raw = re.sub(r"\\(?:textbf|textit|emph)\{([^{}]*)\}", r"\1", c_raw)
                        if cmd in ("url", "nolinkurl"):
                            c_txt = _clean_latex_url(c_raw)
                        else:
                            c_txt = (
                                c_raw.replace(r"\_", "_")
                                .replace(r"\%", "%")
                                .replace(r"\&", "&")
                                .replace(r"\#", "#")
                                .replace(r"\$", "$")
                                .replace(r"\{", "{")
                                .replace(r"\}", "}")
                            )
                        if cmd == "texttt":
                            # Replace LaTeX tie `~` between alphanumerics (e.g. \texttt{Model~B66}) while preserving paths like ~/bin
                            c_txt = re.sub(r"(?<=[A-Za-z0-9])~(?=[A-Za-z0-9])", "\u00a0", c_txt)
                            c_txt = c_txt.replace("{,}", ",")
                        link_url = url
                        link_anchor = anchor
                        if cmd == "url":
                            link_url = c_txt if _is_safe_latex_url(c_txt) else None
                            link_anchor = None if link_url else anchor
                        _emit(
                            c_txt,
                            bold=bold,
                            italic=italic,
                            mono=True,
                            sub=sub,
                            sup=sup,
                            uppercase=uppercase,
                            anchor=link_anchor,
                            url=link_url,
                        )
                        i = end_p
                        continue

                # \href{url}{text} -> clickable external hyperlink preserving safe URLs and blocking XSS schemes
                if cmd == "href":
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    url_arg, p1 = extract_balanced_arg(s, cur)
                    cur = p1
                    while cur < n and s[cur].isspace():
                        cur += 1
                    txt_arg, p2 = extract_balanced_arg(s, cur)
                    if txt_arg is not None:
                        _flush_plain()
                        clean_url = _clean_latex_url(url_arg or "")
                        href_url: Optional[str] = None
                        href_anchor: Optional[str] = None
                        if clean_url.startswith("#") and len(clean_url) > 1 and not re.search(r"[\s\x00-\x1f\x7f]", clean_url):
                            href_anchor = sanitize_bookmark_name(clean_url[1:])
                        elif _is_safe_latex_url(clean_url):
                            href_url = clean_url
                        _parse(
                            txt_arg,
                            bold=bold,
                            italic=italic,
                            mono=mono,
                            sub=sub,
                            sup=sup,
                            underline=underline,
                            uppercase=uppercase,
                            anchor=href_anchor,
                            url=href_url,
                        )
                        i = p2
                        continue

                # \textcolor[model]{color}{text} and \colorbox[model]{color}{body}
                if cmd in ("textcolor", "colorbox"):
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    if cur < n and s[cur] == "[":
                        _, cur = extract_balanced_arg(s, cur, "[", "]")
                        while cur < n and s[cur].isspace():
                            cur += 1
                    col_arg, p1 = extract_balanced_arg(s, cur)
                    if col_arg is not None:
                        cur = p1
                        while cur < n and s[cur].isspace():
                            cur += 1
                        txt_arg, p2 = extract_balanced_arg(s, cur)
                        if txt_arg is not None:
                            _flush_plain()
                            _parse(txt_arg, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                            i = p2
                            continue

                # \fcolorbox[model]{frame_color}{bg_color}{body}
                if cmd == "fcolorbox":
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    if cur < n and s[cur] == "[":
                        _, cur = extract_balanced_arg(s, cur, "[", "]")
                    ok_fc = True
                    for _ in range(2):
                        while cur < n and s[cur].isspace():
                            cur += 1
                        ca, next_p = extract_balanced_arg(s, cur)
                        if ca is None:
                            ok_fc = False
                            break
                        cur = next_p
                    if ok_fc:
                        while cur < n and s[cur].isspace():
                            cur += 1
                        txt_arg, p2 = extract_balanced_arg(s, cur)
                        if txt_arg is not None:
                            _flush_plain()
                            _parse(txt_arg, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                            i = p2
                            continue

                # \parbox[pos][height][inner-pos]{width}{body}
                if cmd == "parbox":
                    cur = after_cmd
                    for _ in range(3):
                        while cur < n and s[cur].isspace():
                            cur += 1
                        if cur < n and s[cur] == "[":
                            _, cur = extract_balanced_arg(s, cur, "[", "]")
                        else:
                            break
                    while cur < n and s[cur].isspace():
                        cur += 1
                    w_arg, p1 = extract_balanced_arg(s, cur)
                    if w_arg is not None:
                        cur = p1
                        while cur < n and s[cur].isspace():
                            cur += 1
                        body_arg, p2 = extract_balanced_arg(s, cur)
                        if body_arg is not None:
                            _flush_plain()
                            _parse(body_arg, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                            i = p2
                            continue

                # \makebox[w][pos]{body} / \framebox[w][pos]{body}
                if cmd in ("makebox", "framebox"):
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    if cur < n and s[cur] == "(":
                        end_par = s.find(")", cur)
                        if end_par != -1:
                            cur = end_par + 1
                    for _ in range(2):
                        while cur < n and s[cur].isspace():
                            cur += 1
                        if cur < n and s[cur] == "[":
                            _, cur = extract_balanced_arg(s, cur, "[", "]")
                        else:
                            break
                    while cur < n and s[cur].isspace():
                        cur += 1
                    body_arg, p2 = extract_balanced_arg(s, cur)
                    if body_arg is not None:
                        _flush_plain()
                        _parse(body_arg, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                        i = p2
                        continue

                # \scalebox{h-scale}[v-scale]{body}
                if cmd == "scalebox":
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    sc_arg, p1 = extract_balanced_arg(s, cur)
                    if sc_arg is not None:
                        cur = p1
                        while cur < n and s[cur].isspace():
                            cur += 1
                        if cur < n and s[cur] == "[":
                            _, cur = extract_balanced_arg(s, cur, "[", "]")
                        while cur < n and s[cur].isspace():
                            cur += 1
                        body_arg, p2 = extract_balanced_arg(s, cur)
                        if body_arg is not None:
                            _flush_plain()
                            _parse(body_arg, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                            i = p2
                            continue

                # \adjustbox{opts}{body}
                if cmd == "adjustbox":
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    opt_arg, p1 = extract_balanced_arg(s, cur)
                    if opt_arg is not None:
                        cur = p1
                        while cur < n and s[cur].isspace():
                            cur += 1
                        body_arg, p2 = extract_balanced_arg(s, cur)
                        if body_arg is not None:
                            _flush_plain()
                            _parse(body_arg, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                            i = p2
                            continue

                # \raisebox{lift}[h][d]{body}
                if cmd == "raisebox":
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    lift_arg, p1 = extract_balanced_arg(s, cur)
                    if lift_arg is not None:
                        cur = p1
                        for _ in range(2):
                            while cur < n and s[cur].isspace():
                                cur += 1
                            if cur < n and s[cur] == "[":
                                _, cur = extract_balanced_arg(s, cur, "[", "]")
                            else:
                                break
                        while cur < n and s[cur].isspace():
                            cur += 1
                        body_arg, p2 = extract_balanced_arg(s, cur)
                        if body_arg is not None:
                            _flush_plain()
                            _parse(body_arg, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                            i = p2
                            continue

                # \dimexpr ... \relax (consume TeX dimension arithmetic cleanly so `-2` never leaks)
                if cmd == "dimexpr":
                    cur = after_cmd
                    relax_m = re.search(r"\\relax(?![a-zA-Z])", s[cur:])
                    if relax_m:
                        i = cur + relax_m.end()
                    else:
                        end_d = re.match(r"[^}\]]*", s[cur:])
                        i = cur + (end_d.end() if end_d else 0)
                    continue

                # \twocolumn[...] fallback if invoked directly inside run parser
                if cmd == "twocolumn":
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    if cur < n and s[cur] == "[":
                        inner_tc, end_tc = extract_balanced_arg(s, cur, "[", "]")
                        if inner_tc is not None:
                            _flush_plain()
                            _parse(inner_tc, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                            i = end_tc
                            continue
                    i = after_cmd
                    continue

                # \enquote{...}
                if cmd == "enquote":
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    arg, end_p = extract_balanced_arg(s, cur)
                    if arg is not None:
                        _flush_plain()
                        _emit("‘", bold=bold, italic=italic, uppercase=uppercase, anchor=anchor, url=url)
                        _parse(arg, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                        _emit("’", bold=bold, italic=italic, uppercase=uppercase, anchor=anchor, url=url)
                        i = end_p
                        continue

                # \num{12345}
                if cmd == "num":
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    if cur < n and s[cur] == "[":
                        _, cur = extract_balanced_arg(s, cur, "[", "]")
                        while cur < n and s[cur].isspace():
                            cur += 1
                    arg, end_p = extract_balanced_arg(s, cur)
                    if arg is not None:
                        _flush_plain()
                        _emit(_format_num(arg), bold=bold, italic=italic, mono=mono, uppercase=uppercase, anchor=anchor, url=url)
                        i = end_p
                        continue

                # \SI[opts]{val}{unit} / \qty[opts]{val}{unit}
                if cmd in ("SI", "qty"):
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    if cur < n and s[cur] == "[":
                        _, cur = extract_balanced_arg(s, cur, "[", "]")
                        while cur < n and s[cur].isspace():
                            cur += 1
                    val_a, p1 = extract_balanced_arg(s, cur)
                    if val_a is not None:
                        cur = p1
                        while cur < n and s[cur].isspace():
                            cur += 1
                        unit_a, p2 = extract_balanced_arg(s, cur)
                        if unit_a is not None:
                            _flush_plain()
                            u_clean = _format_si_unit(unit_a)
                            sep = "" if u_clean in ("%", "°", "′", "″") else " "
                            _emit(f"{_format_num(val_a)}{sep}{u_clean}", bold=bold, italic=italic, mono=mono, uppercase=uppercase, anchor=anchor, url=url)
                            i = p2
                            continue

                # \rule{width}{height}
                if cmd == "rule":
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    if cur < n and s[cur] == "[":
                        _, cur = extract_balanced_arg(s, cur, "[", "]")
                        while cur < n and s[cur].isspace():
                            cur += 1
                    w_a, p1 = extract_balanced_arg(s, cur)
                    if w_a is not None:
                        _, p2 = extract_balanced_arg(s, p1)
                        _flush_plain()
                        _emit("________________________", bold=bold, italic=italic)
                        i = p2
                        continue

                # \footnote{...}
                if cmd == "footnote":
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    arg, end_p = extract_balanced_arg(s, cur)
                    if arg is not None:
                        _flush_plain()
                        _emit(" (", bold=bold, italic=italic)
                        _parse(arg, bold=bold, italic=italic, mono=mono)
                        _emit(")", bold=bold, italic=italic)
                        i = end_p
                        continue

                # \diagbox[opts]{Row}{Col} (and optional 3rd {Mid} arg) -> formatted "Col / Row" without leaking raw \diagbox
                if cmd == "diagbox":
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    if cur < n and s[cur] == "[":
                        _, cur = extract_balanced_arg(s, cur, "[", "]")
                        while cur < n and s[cur].isspace():
                            cur += 1
                    row_a, p1 = extract_balanced_arg(s, cur)
                    if row_a is not None:
                        cur = p1
                        while cur < n and s[cur].isspace():
                            cur += 1
                        col_a, p2 = extract_balanced_arg(s, cur)
                        if col_a is not None:
                            cur = p2
                            while cur < n and s[cur].isspace():
                                cur += 1
                            third_a = None
                            if cur < n and s[cur] == "{":
                                third_a, p3 = extract_balanced_arg(s, cur)
                                if third_a is not None:
                                    cur = p3
                            _flush_plain()
                            if third_a is not None:
                                _parse(third_a, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                                _emit(" / ", bold=bold, italic=italic, mono=mono, uppercase=uppercase, anchor=anchor, url=url)
                                _parse(col_a, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                                _emit(" / ", bold=bold, italic=italic, mono=mono, uppercase=uppercase, anchor=anchor, url=url)
                                _parse(row_a, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                            else:
                                _parse(col_a, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                                _emit(" / ", bold=bold, italic=italic, mono=mono, uppercase=uppercase, anchor=anchor, url=url)
                                _parse(row_a, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                            i = cur
                            continue

                # \shortstack[align]{a \\ b} / \makecell[align]{a \\ b}
                if cmd in ("shortstack", "makecell"):
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    if cur < n and s[cur] == "[":
                        _, cur = extract_balanced_arg(s, cur, "[", "]")
                        while cur < n and s[cur].isspace():
                            cur += 1
                    arg, end_p = extract_balanced_arg(s, cur)
                    if arg is not None:
                        _flush_plain()
                        joined = re.sub(r"\\\\(?:\[[^\]]*\])?", " ", arg)
                        _parse(joined, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                        i = end_p
                        continue

                # \addcontentsline{toc}{chapter}{Title}
                if cmd == "addcontentsline":
                    cur = after_cmd
                    for _ in range(3):
                        while cur < n and s[cur].isspace():
                            cur += 1
                        _, cur = extract_balanced_arg(s, cur)
                    i = cur
                    continue

                # \resizebox{w}{h}{body}
                if cmd == "resizebox":
                    cur = after_cmd
                    for _ in range(2):
                        while cur < n and s[cur].isspace():
                            cur += 1
                        _, cur = extract_balanced_arg(s, cur)
                    while cur < n and s[cur].isspace():
                        cur += 1
                    body_a, end_p = extract_balanced_arg(s, cur)
                    if body_a is not None:
                        _flush_plain()
                        _parse(body_a, bold=bold, italic=italic, mono=mono, sub=sub, sup=sup, underline=underline, uppercase=uppercase, anchor=anchor, url=url)
                        i = end_p
                        continue

                # Macro definition directives (skip cleanly even with [nargs][default])
                if cmd in ("newcommand", "renewcommand", "providecommand", "DeclareMathOperator"):
                    parsed_def = _parse_macro_definition_at(s, i)
                    if parsed_def is not None:
                        i = parsed_def[1]
                        continue

                # Layout-only commands with 2 braced args
                if cmd in _LAYOUT_NOOP_TWO_ARG:
                    cur = after_cmd
                    for _ in range(2):
                        while cur < n and s[cur].isspace():
                            cur += 1
                        if cur < n and s[cur] == "{":
                            _, cur = extract_balanced_arg(s, cur)
                    i = cur
                    continue

                # Layout-only commands with 1 braced arg (plus optional [...])
                if cmd in _LAYOUT_NOOP_ONE_ARG:
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    if cur < n and s[cur] == "(":
                        end_p = s.find(")", cur)
                        if end_p != -1:
                            cur = end_p + 1
                    if cur < n and s[cur] == "[":
                        _, cur = extract_balanced_arg(s, cur, "[", "]")
                    while cur < n and s[cur].isspace():
                        cur += 1
                    if cur < n and s[cur] == "{":
                        _, cur = extract_balanced_arg(s, cur)
                    i = cur
                    continue

                # Zero-arg layout commands
                if cmd in _LAYOUT_NOOP_ZERO_ARG:
                    if cmd == "newline":
                        _flush_plain()
                        _emit("\n", bold=bold, italic=italic, mono=mono)
                    elif cmd == "hfill":
                        _flush_plain()
                        _emit(" ", bold=bold, italic=italic, mono=mono)
                    i = after_cmd
                    continue

                # Known symbol macro outside math mode
                if cmd in (
                    "ge", "geq", "le", "leq", "neq", "ne", "neg", "pm", "times", "cdot",
                    "approx", "equiv", "simeq", "sim", "to", "rightarrow", "leftarrow", "in",
                    "Delta", "Sigma", "Omega", "alpha", "beta", "gamma", "mu", "sigma",
                    "phi", "chi", "pi", "partial", "nabla", "dagger", "ddagger", "mathsection", "S",
                    "mathparagraph", "P", "ell",
                    "bullet", "ast", "sum", "prod", "infty", "ldots", "dots", "cdots",
                    "quad", "qquad", "textbackslash", "textasciitilde", "textunderscore",
                    "textendash", "textemdash",
                ):
                    plain_buf.append(s[i:after_cmd])
                    i = after_cmd
                    continue

                # Consume stray \begin{env} / \end{env} wrappers cleanly so `{abstract}` / `{quote}` never leak
                if cmd in ("begin", "end"):
                    cur = after_cmd
                    while cur < n and s[cur].isspace():
                        cur += 1
                    env_nm = ""
                    if cur < n and s[cur] == "{":
                        env_arg, cur = extract_balanced_arg(s, cur)
                        env_nm = (env_arg or "").strip().rstrip("*")
                    if cmd == "begin":
                        for _ in range(3):
                            while cur < n and s[cur].isspace():
                                cur += 1
                            if cur < n and s[cur] == "[":
                                _, cur = extract_balanced_arg(s, cur, "[", "]")
                            else:
                                break
                        if env_nm in ("spacing", "minipage"):
                            while cur < n and s[cur].isspace():
                                cur += 1
                            if cur < n and s[cur] == "{":
                                _, cur = extract_balanced_arg(s, cur)
                        elif env_nm in ("wrapfigure", "wraptable"):
                            for _ in range(2):
                                while cur < n and s[cur].isspace():
                                    cur += 1
                                if cur < n and s[cur] == "{":
                                    _, cur = extract_balanced_arg(s, cur)
                    i = cur
                    continue

                # Unknown macro: skip optional [...]
                cur = after_cmd
                while cur < n and s[cur].isspace():
                    cur += 1
                if cur < n and s[cur] == "[":
                    _, cur = extract_balanced_arg(s, cur, "[", "]")
                i = cur
                continue

            plain_buf.append(ch)
            i += 1

        _flush_plain()

    _parse(raw, _bmap=_root_brace_map, _boff=0)

    cleaned_runs: List[Dict[str, Any]] = []
    for r in runs:
        t = r["text"]
        if not r.get("mono"):
            t = re.sub(r"[ \t]{2,}", " ", t)
            t = re.sub(r" *\n *", "\n", t)
        if t:
            r["text"] = t
            cleaned_runs.append(r)

    if cleaned_runs:
        cleaned_runs[0]["text"] = cleaned_runs[0]["text"].lstrip(" ")
        cleaned_runs[-1]["text"] = cleaned_runs[-1]["text"].rstrip(" ")
    return [r for r in cleaned_runs if r["text"]]


def clean_plain_text(
    text: str,
    bib_db: Optional[Dict[str, Dict[str, str]]] = None,
    cited_keys: Optional[List[str]] = None,
    label_map: Optional[Dict[str, str]] = None,
    nameref_map: Optional[Dict[str, str]] = None,
) -> str:
    """Strip LaTeX markup into clean plain text using the recursive run parser."""
    if not text:
        return ""
    runs = parse_latex_to_runs(
        text,
        bib_db=bib_db,
        cited_keys=cited_keys,
        label_map=label_map,
        nameref_map=nameref_map,
    )
    joined = "".join(r.get("text", "") for r in runs)
    return re.sub(r"\s+", " ", joined).strip()


def _find_matching_env_end(content: str, env_name: str, search_start: int) -> int:
    """Find matching `\\end{env_name}` handling nested same-name environments."""
    open_tag = f"\\begin{{{env_name}}}"
    close_tag = f"\\end{{{env_name}}}"
    depth = 1
    pos = search_start
    n = len(content)
    while pos < n and depth > 0:
        next_open = content.find(open_tag, pos)
        next_close = content.find(close_tag, pos)
        if next_close == -1:
            return -1
        if next_open != -1 and next_open < next_close:
            depth += 1
            pos = next_open + len(open_tag)
        else:
            depth -= 1
            if depth == 0:
                return next_close + len(close_tag)
            pos = next_close + len(close_tag)
    return -1


def strip_nested_subfloats(block: str) -> str:
    """Remove nested `subfigure`/`subtable` environments so parent caption/label queries stay accurate."""
    out_parts: List[str] = []
    pat = re.compile(r"\\begin\{(subfigure\*?|subtable\*?)\}")
    pos = 0
    n = len(block)
    while pos < n:
        m = pat.search(block, pos)
        if not m:
            out_parts.append(block[pos:])
            break
        out_parts.append(block[pos : m.start()])
        env = m.group(1)
        end_pos = _find_matching_env_end(block, env, m.end())
        if end_pos == -1:
            out_parts.append(block[m.start() :])
            break
        pos = end_pos
    return "".join(out_parts)


def extract_subfigures(block: str) -> List[Dict[str, Any]]:
    """Extract nested `\\begin{subfigure}...\\end{subfigure}` blocks with image, caption, and labels."""
    subfigs: List[Dict[str, Any]] = []
    pat = re.compile(r"\\begin\{(subfigure\*?)\}")
    pos = 0
    n = len(block)
    while pos < n:
        m = pat.search(block, pos)
        if not m:
            break
        env = m.group(1)
        end_pos = _find_matching_env_end(block, env, m.end())
        if end_pos == -1:
            break
        sblk = block[m.start() : end_pos]
        pos = end_pos

        cap_m = re.search(r"\\caption(?:\[[^\]]*\])?\s*\{", sblk, flags=re.DOTALL)
        sub_cap = ""
        if cap_m:
            c_in, _ = extract_balanced_arg(sblk, cap_m.end() - 1)
            sub_cap = (c_in or "").strip()
        inc_m = re.search(r"\\includegraphics(?:\[([^\]]*)\])?\{([^}]+)\}", sblk)
        labels = [lm.group(1).strip() for lm in re.finditer(r"\\label\{([^}]+)\}", sblk)]
        subfigs.append(
            {
                "image": inc_m.group(2).strip() if inc_m else "",
                "inc_opts": (inc_m.group(1) or "") if inc_m else "",
                "raw_caption": sub_cap,
                "labels": labels,
            }
        )
    return subfigs


_SHORT_CAP_ABBREV_RE = re.compile(
    r"(?:^|[\s(])(?:Fig|Figs|Tab|Tabs|Eq|Eqs|Sec|Secs|Ch|Dr|Prof|Mr|Mrs|Ms|vs|approx|no|vol|pp|Ref|Refs|et\s+al|e\.g|i\.e)\.$",
    re.IGNORECASE,
)


def _extract_caption_parts(block: str) -> Tuple[Optional[str], str]:
    """Extract `(optional_short_caption, full_caption)` from the parent float's `\\caption[short]{long}`."""
    parent_only = strip_nested_subfloats(block)
    m = re.search(r"\\caption\*?(?![a-zA-Z])", parent_only)
    if not m:
        return None, ""
    pos = m.end()
    n = len(parent_only)
    while pos < n and parent_only[pos].isspace():
        pos += 1
    opt_short: Optional[str] = None
    if pos < n and parent_only[pos] == "[":
        opt_inner, next_pos = extract_balanced_arg(parent_only, pos, "[", "]")
        if opt_inner is not None:
            opt_short = opt_inner.strip()
            pos = next_pos
            while pos < n and parent_only[pos].isspace():
                pos += 1
    if pos < n and parent_only[pos] == "{":
        long_inner, _ = extract_balanced_arg(parent_only, pos, "{", "}")
        return opt_short, (long_inner or "").strip()
    return opt_short, ""


def extract_latex_caption(block: str) -> str:
    """Extract parent float's balanced-brace `\\caption[short]{long}` ignoring nested subfigure/subtable captions."""
    _, full_cap = _extract_caption_parts(block)
    return full_cap


def has_explicit_short_caption(block: str) -> bool:
    """Return True if the parent float's `\\caption` explicitly supplies an optional `[Short Title]` argument."""
    opt_short, _ = _extract_caption_parts(block)
    return bool(opt_short and opt_short.strip())


def _split_first_sentence_latex(raw_caption: str) -> str:
    """Extract the first complete sentence from a LaTeX caption while respecting braces and math mode."""
    s = (raw_caption or "").strip()
    if not s:
        return ""

    # Common journal pattern: `\textbf{Concise title sentence.} Long multi-sentence legend...`
    m_lead_bf = re.match(r"^\\textbf\s*\{", s)
    if m_lead_bf:
        inner_bf, end_bf = extract_balanced_arg(s, m_lead_bf.end() - 1)
        if inner_bf is not None:
            rem = s[end_bf:].strip()
            inner_s = inner_bf.strip()
            if rem and (inner_s.endswith((".", "!", "?", ":")) or rem.startswith((".", ":"))):
                if rem.startswith(".") and not inner_s.endswith("."):
                    return s[:end_bf] + "."
                return s[:end_bf].strip()

    depth = 0
    in_math = False
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "$":
            in_math = not in_math
            i += 1
            continue
        if not in_math:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth = max(0, depth - 1)
            elif depth == 0 and ch in (".", "!", "?"):
                nxt = s[i + 1] if i + 1 < n else ""
                # Do not break on decimal numbers (e.g. 0.95) or version numbers (v4.4.6)
                prev_ch = s[i - 1] if i > 0 else ""
                if ch == "." and prev_ch.isdigit() and nxt.isdigit():
                    i += 1
                    continue
                if nxt == "" or nxt.isspace():
                    prefix = s[: i + 1].strip()
                    if ch == "." and _SHORT_CAP_ABBREV_RE.search(prefix):
                        i += 1
                        continue
                    # Only split if substantial prose follows
                    rest = s[i + 1 :].strip()
                    if rest:
                        return prefix
                    return s
        i += 1
    return s


def extract_latex_short_caption(block: str, max_chars: int = 160) -> str:
    """Extract the optional `[Short Title]` from `\\caption[...]{...}`, or a concise first sentence/clause when absent."""
    opt_short, full_cap = _extract_caption_parts(block)
    if opt_short and opt_short.strip():
        return opt_short.strip()
    if not full_cap:
        return ""

    first_sent = _split_first_sentence_latex(full_cap)
    plain_first = clean_plain_text(first_sent)
    if plain_first and len(plain_first) <= max_chars:
        return first_sent.strip()

    # Concise clause fallback for single run-on 200-word captions without early periods
    plain_full = clean_plain_text(full_cap)
    if len(plain_full) <= max_chars:
        return full_cap.strip()

    for sep in ("; ", ": ", " — ", " – "):
        idx_sep = plain_full.find(sep)
        if 24 <= idx_sep <= max_chars:
            return plain_full[:idx_sep].rstrip(" ,;:")

    cut = plain_full[:max_chars].rsplit(" ", 1)[0].rstrip(" ,;:")
    return (cut or plain_full[:max_chars]).strip() + "…"


def _extract_diagbox_cell(text: str) -> Tuple[Optional[Dict[str, str]], str]:
    """Parse `\\diagbox[opts]{Row}{Col}` inside a table cell into `(diag_meta, formatted_cell_tex)`."""
    m = re.search(r"\\diagbox(?![a-zA-Z])", text or "")
    if not m:
        return None, text
    n = len(text)
    cur = m.end()
    while cur < n and text[cur].isspace():
        cur += 1
    if cur < n and text[cur] == "[":
        _, cur = extract_balanced_arg(text, cur, "[", "]")
        while cur < n and text[cur].isspace():
            cur += 1
    row_arg, p1 = extract_balanced_arg(text, cur)
    if row_arg is None:
        return None, text
    cur = p1
    while cur < n and text[cur].isspace():
        cur += 1
    col_arg, p2 = extract_balanced_arg(text, cur)
    if col_arg is None:
        return None, text
    cur = p2
    while cur < n and text[cur].isspace():
        cur += 1
    mid_arg: Optional[str] = None
    if cur < n and text[cur] == "{":
        third_arg, p3 = extract_balanced_arg(text, cur)
        if third_arg is not None:
            mid_arg = col_arg.strip()
            col_arg = third_arg.strip()
            cur = p3

    raw_row = row_arg.strip()
    raw_col = col_arg.strip()
    diag_meta = {
        "diag_row": clean_plain_text(raw_row),
        "diag_col": clean_plain_text(raw_col),
        "raw_diag_row": raw_row,
        "raw_diag_col": raw_col,
    }
    if mid_arg is not None:
        diag_meta["diag_mid"] = clean_plain_text(mid_arg)
        formatted = f"{raw_col} / {mid_arg} / {raw_row}"
    else:
        formatted = f"{raw_col} / {raw_row}"
    replaced = (text[: m.start()] + formatted + text[cur:]).strip()
    return diag_meta, replaced


def _parse_multicolumn(text: str) -> Tuple[Optional[int], Optional[str]]:
    m = re.search(r"\\multicolumn\{(\d+)\}", text)
    if not m:
        return None, None
    span = int(m.group(1))
    pos = m.end()
    while pos < len(text) and text[pos].isspace():
        pos += 1
    _, p1 = extract_balanced_arg(text, pos)
    if p1 == pos:
        return None, None
    pos = p1
    while pos < len(text) and text[pos].isspace():
        pos += 1
    content, p2 = extract_balanced_arg(text, pos)
    if content is None:
        return None, None
    return span, content.strip()


def _extract_multirow(text: str) -> Tuple[int, str]:
    m = re.search(r"\\multirow\{([0-9\-]+)\}", text)
    if not m:
        return 1, text
    try:
        vspan = abs(int(m.group(1)))
    except ValueError:
        vspan = 1
    pos = m.end()
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos < len(text) and text[pos] == "[":
        _, pos = extract_balanced_arg(text, pos, "[", "]")
        while pos < len(text) and text[pos].isspace():
            pos += 1
    if pos < len(text) and text[pos] == "{":
        _, pos = extract_balanced_arg(text, pos)  # braced width arg
    elif pos < len(text) and text[pos] in ("*", "="):
        pos += 1  # unbraced single-token width (* or =)
    else:
        return 1, text
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos < len(text) and text[pos] == "[":
        _, pos = extract_balanced_arg(text, pos, "[", "]")
        while pos < len(text) and text[pos].isspace():
            pos += 1
    inner, end_p = extract_balanced_arg(text, pos)
    if inner is None:
        return 1, text
    replaced = text[: m.start()] + inner.strip() + text[end_p:]
    return max(1, vspan), replaced.strip()


def _unwrap_shortstack(text: str) -> str:
    out = text
    while True:
        m = re.search(r"\\(?:shortstack|makecell)(?:\[[^\]]*\])?\s*\{", out)
        if not m:
            break
        inner, end_p = extract_balanced_arg(out, m.end() - 1)
        if inner is None:
            break
        joined = re.sub(r"\\\\(?:\[[^\]]*\])?", " ", inner).strip()
        out = out[: m.start()] + joined + out[end_p:]
    return out


def _extract_post_tabular_footnotes(tail_text: str) -> List[str]:
    """Extract post-tabular `minipage`, `tablenotes`, and braced `{\\scriptsize ...}` footnotes."""
    out: List[str] = []
    if not tail_text:
        return out
    env_pat = re.compile(
        r"\\begin\{(minipage|tablenotes)\}(?:\[[^\]]*\])?(?:\{[^}]*\})?(.*?)\\end\{\1\}",
        re.DOTALL,
    )
    layout_pat = re.compile(
        r"\\(?:tiny|scriptsize|footnotesize|small|normalsize|raggedright|raggedleft|centering|"
        r"noindent|par|smallskip|medskip|bigskip|flushleft|flushright|selectfont)(?![a-zA-Z])|"
        r"\\(?:vspace|hspace)\*?\{[^}]*\}|\\setlength\{[^}]*\}\{[^}]*\}|\\fontsize\{[^}]*\}\{[^}]*\}",
    )
    consumed_spans: List[Tuple[int, int]] = []
    for m in env_pat.finditer(tail_text):
        consumed_spans.append((m.start(), m.end()))
        env_name = m.group(1)
        body = m.group(2)
        if env_name == "tablenotes":
            raw_items = re.split(r"\\item(?:\[([^\]]*)\])?", body)
            idx = 1
            while idx < len(raw_items):
                opt_lbl = (raw_items[idx] or "").strip()
                item_body = (raw_items[idx + 1] if idx + 1 < len(raw_items) else "").strip()
                idx += 2
                cleaned = re.sub(r"\s+", " ", layout_pat.sub(" ", item_body)).strip()
                if opt_lbl and cleaned:
                    cleaned = f"{opt_lbl} {cleaned}"
                if cleaned:
                    out.append(cleaned)
            continue
        for para in re.split(r"\n\s*\n|\\par(?![a-zA-Z])", body):
            cleaned = re.sub(r"\s+", " ", layout_pat.sub(" ", para)).strip()
            if cleaned:
                out.append(cleaned)

    # Also harvest standalone braced footnote groups after \end{tabular}: e.g. {\scriptsize\raggedright ...\par}
    pos = 0
    tlen = len(tail_text)
    size_start_re = re.compile(r"^\s*\\(?:tiny|scriptsize|footnotesize)(?![a-zA-Z])")
    while pos < tlen:
        if any(s <= pos < e for s, e in consumed_spans):
            pos += 1
            continue
        if tail_text[pos] == "{" and (pos == 0 or tail_text[pos - 1] != "\\"):
            inner, end_p = extract_balanced_arg(tail_text, pos)
            if inner is not None:
                if (
                    size_start_re.match(inner)
                    and r"\begin{tabular" not in inner
                    and r"\caption" not in inner
                ):
                    for para in re.split(r"\n\s*\n|\\par(?![a-zA-Z])", inner):
                        cleaned = re.sub(r"\s+", " ", layout_pat.sub(" ", para)).strip()
                        if cleaned:
                            out.append(cleaned)
                pos = end_p
                continue
        pos += 1
    return out


def parse_latex_table_block_rich(
    block: str,
    bib_db: Optional[Dict[str, Dict[str, str]]] = None,
    cited_keys: Optional[List[str]] = None,
    label_map: Optional[Dict[str, str]] = None,
    nameref_map: Optional[Dict[str, str]] = None,
) -> TableBlock:
    """Parse a full LaTeX table block into a `TableBlock` with spans, panels, and footnotes."""
    raw_caption = extract_latex_caption(block)
    caption = clean_plain_text(raw_caption, bib_db, cited_keys, label_map, nameref_map) if raw_caption else ""
    raw_short_caption = extract_latex_short_caption(block)
    short_caption = (
        clean_plain_text(raw_short_caption, bib_db, None, label_map, nameref_map)
        if raw_short_caption
        else ""
    )
    parent_block = strip_nested_subfloats(block)
    labels = [m.group(1).strip() for m in re.finditer(r"\\label\{([^}]+)\}", parent_block)]
    is_landscape = ("sidewaystable" in block) or (r"\begin{landscape}" in block)

    open_m = re.search(r"\\begin\{(tabularx|tabular|xltabular|longtable)(\*?)\}", block)
    if not open_m:
        return TableBlock(
            caption=caption,
            raw_caption=raw_caption,
            short_caption=short_caption,
            raw_short_caption=raw_short_caption,
            rows=[],
            footnotes=[],
            labels=labels,
            is_landscape=is_landscape,
        )

    env = open_m.group(1)
    full_env = f"{env}{open_m.group(2)}"
    end_tab_pos = _find_matching_env_end(block, full_env, open_m.end())
    if end_tab_pos == -1:
        tab_inner = block[open_m.end() :].strip()
        post_tab_tail = ""
    else:
        end_tag_len = len(f"\\end{{{full_env}}}")
        tab_inner = block[open_m.end() : end_tab_pos - end_tag_len].strip()
        post_tab_tail = block[end_tab_pos:]

    idx = 0
    col_spec_blocks = []
    while idx < len(tab_inner):
        if tab_inner[idx].isspace():
            idx += 1
            continue
        if tab_inner[idx] == "[" and not col_spec_blocks:
            opt_val, next_idx = extract_balanced_arg(tab_inner, idx, "[", "]")
            if opt_val is None or next_idx <= idx:
                idx += 1
            else:
                idx = next_idx
            continue
        if tab_inner[idx] == "{":
            blk, next_idx = extract_balanced_arg(tab_inner, idx)
            if blk is None or next_idx <= idx:
                break
            idx = next_idx
            col_spec_blocks.append(blk)
            if env in ("tabularx", "xltabular") and len(col_spec_blocks) == 2:
                break
            if env in ("tabular", "longtable") and len(col_spec_blocks) == 1:
                break
        else:
            break

    raw_table_body = tab_inner[idx:].strip()
    footnotes: List[str] = []

    # longtable/xltabular repeat headers/footers across page breaks; keep only the first header
    # and harvest \endlastfoot / \endfoot rows as table footnotes so duplicated rows are not emitted.
    if r"\endlastfoot" in raw_table_body:
        idx_lastfoot = raw_table_body.find(r"\endlastfoot")
        # Slice strictly after the latest preceding marker (\endfoot, \endhead, or \endfirsthead)
        # so longtables without \endfoot never leak \caption or header rows into TableNote footnotes.
        foot_start = 0
        for prev_marker in (r"\endfoot", r"\endhead", r"\endfirsthead"):
            m_idx = raw_table_body.rfind(prev_marker, 0, idx_lastfoot)
            if m_idx != -1:
                foot_start = max(foot_start, m_idx + len(prev_marker))
        foot_region = raw_table_body[foot_start:idx_lastfoot]
        foot_rule_re = re.compile(
            r"\\(?:toprule|midrule|bottomrule|hline|addlinespace(?:\[[^\]]*\])?|"
            r"cline\{[^}]*\}|cmidrule(?:\([^)]*\))?\{[^}]*\})"
        )
        for fline in re.split(r"\\\\", foot_region):
            if r"\caption" in fline:
                if not raw_caption:
                    raw_caption = extract_latex_caption(fline)
                    caption = clean_plain_text(raw_caption, bib_db, cited_keys, label_map, nameref_map)
                for lm in re.finditer(r"\\label\{([^}]+)\}", fline):
                    lb = lm.group(1).strip()
                    if lb not in labels:
                        labels.append(lb)
                continue
            fline = foot_rule_re.sub("", fline)
            fline = re.sub(r"\\label\{[^}]*\}", "", fline).strip()
            if not fline:
                continue
            _, content = _parse_multicolumn(fline)
            fn_text = content if content else fline
            fn_text = re.sub(r"^\\(?:tiny|scriptsize|footnotesize|small)\s*", "", fn_text).strip()
            if fn_text:
                footnotes.append(fn_text)
        header_part = ""
        if r"\endfirsthead" in raw_table_body:
            header_part = raw_table_body[: raw_table_body.find(r"\endfirsthead")].strip()
        elif r"\endhead" in raw_table_body:
            header_part = raw_table_body[: raw_table_body.find(r"\endhead")].strip()
        body_part = raw_table_body[idx_lastfoot + len(r"\endlastfoot") :].strip()
        table_body = (header_part + "\n" + body_part).strip() if header_part else body_part
    elif r"\endfoot" in raw_table_body:
        idx_ef = raw_table_body.find(r"\endfoot")
        header_part = ""
        if r"\endfirsthead" in raw_table_body:
            header_part = raw_table_body[: raw_table_body.find(r"\endfirsthead")].strip()
        elif r"\endhead" in raw_table_body:
            header_part = raw_table_body[: raw_table_body.find(r"\endhead")].strip()
        body_part = raw_table_body[idx_ef + len(r"\endfoot") :].strip()
        table_body = (header_part + "\n" + body_part).strip() if header_part else body_part
    elif r"\endfirsthead" in raw_table_body:
        idx_fh = raw_table_body.find(r"\endfirsthead")
        idx_eh = raw_table_body.find(r"\endhead")
        header_part = raw_table_body[:idx_fh]
        after_head = (
            raw_table_body[idx_eh + len(r"\endhead") :].strip()
            if idx_eh != -1
            else raw_table_body[idx_fh + len(r"\endfirsthead") :].strip()
        )
        table_body = header_part + "\n" + after_head
    else:
        table_body = raw_table_body

    table_body = re.sub(r"\\endfirsthead.*?\\endhead", "", table_body, flags=re.DOTALL)
    for marker in (r"\endhead", r"\endfoot", r"\endlastfoot"):
        table_body = table_body.replace(marker, "")

    # Split table rows (\\) and cells (&) only at brace & nested-env depth 0 so nested tabulars stay intact
    rows_raw: List[List[str]] = []
    cur_row: List[str] = []
    cur_cell: List[str] = []
    depth = 0
    env_depth = 0
    i = 0
    tlen = len(table_body)
    _nested_tab_open_re = re.compile(r"\\begin\{(?:tabularx|tabular|xltabular|longtable|array)\*?\}")
    _nested_tab_close_re = re.compile(r"\\end\{(?:tabularx|tabular|xltabular|longtable|array)\*?\}")
    while i < tlen:
        c = table_body[i]
        if c == "\\":
            m_no = _nested_tab_open_re.match(table_body, i)
            if m_no:
                env_depth += 1
                cur_cell.append(m_no.group(0))
                i = m_no.end()
                continue
            m_nc = _nested_tab_close_re.match(table_body, i)
            if m_nc:
                env_depth = max(0, env_depth - 1)
                cur_cell.append(m_nc.group(0))
                i = m_nc.end()
                continue
        if c == "\\" and i + 1 < tlen and table_body[i + 1] in ("{", "}"):
            cur_cell.append(table_body[i : i + 2])
            i += 2
        elif c == "{":
            depth += 1
            cur_cell.append(c)
            i += 1
        elif c == "}":
            depth = max(0, depth - 1)
            cur_cell.append(c)
            i += 1
        elif c == "\\" and i + 1 < tlen and table_body[i + 1] == "\\" and depth == 0 and env_depth == 0:
            cur_row.append("".join(cur_cell).strip())
            rows_raw.append(cur_row)
            cur_row = []
            cur_cell = []
            i += 2
            while i < tlen and table_body[i].isspace():
                i += 1
            if i < tlen and table_body[i] == "[":
                opt_v, next_i = extract_balanced_arg(table_body, i, "[", "]")
                if opt_v is not None and next_i > i:
                    i = next_i
        elif c == "\\" and i + 1 < tlen and table_body[i + 1] == "&":
            cur_cell.append(r"\&")
            i += 2
        elif c == "&" and depth == 0 and env_depth == 0:
            cur_row.append("".join(cur_cell).strip())
            cur_cell = []
            i += 1
        else:
            cur_cell.append(c)
            i += 1
    if cur_cell or cur_row:
        cur_row.append("".join(cur_cell).strip())
        rows_raw.append(cur_row)

    rows: List[Any] = []
    diag_cells_map: Dict[Tuple[int, int], Dict[str, str]] = {}
    rule_pat = re.compile(
        r"\\(?:toprule|midrule|bottomrule|hline|addlinespace(?:\[[^\]]*\])?|cline\{[^}]*\}|cmidrule(?:\([^)]*\))?\{[^}]*\})"
    )
    midrule_header_rows: Optional[int] = None
    saw_cmidrule_before_midrule = False
    saw_multicolumn_in_header = False

    for r in rows_raw:
        joined_row = " ".join(r)
        if r"\caption" in joined_row:
            if not raw_caption:
                raw_caption = extract_latex_caption(joined_row)
                caption = clean_plain_text(raw_caption, bib_db, cited_keys, label_map, nameref_map)
            for lm in re.finditer(r"\\label\{([^}]+)\}", joined_row):
                lb = lm.group(1).strip()
                if lb not in labels:
                    labels.append(lb)
            continue

        if any(
            w in joined_row
            for w in ("Continued on next page", "continued on next page", "Continued from previous page", "Table continued")
        ):
            continue

        # Track booktabs header boundary: \cmidrule separates multi-row grouped headers,
        # and the first \midrule after header rows marks the end of the header block.
        # If row 0 is a leading Panel A banner, wait for the actual column header row before locking.
        if midrule_header_rows is None:
            if r"\cmidrule" in joined_row or r"\cline" in joined_row:
                saw_cmidrule_before_midrule = True
            only_leading_panel = (
                len(rows) == 1
                and isinstance(rows[0], dict)
                and bool(rows[0].get("is_panel"))
            )
            if r"\midrule" in joined_row and len(rows) >= 1 and not only_leading_panel:
                has_leading_panel = isinstance(rows[0], dict) and bool(rows[0].get("is_panel"))
                if len(rows) <= 4 and (
                    len(rows) == 1
                    or (has_leading_panel and len(rows) == 2)
                    or saw_cmidrule_before_midrule
                    or saw_multicolumn_in_header
                ):
                    midrule_header_rows = len(rows)
                else:
                    midrule_header_rows = 2 if has_leading_panel else 1

        is_highlighted = any(re.search(r"\\rowcolor(?:\[[^\]]*\])?\{", cell) for cell in r)
        cleaned_r: List[Tuple[Any, ...]] = []
        row_diag_entries: List[Tuple[int, Dict[str, str]]] = []
        is_panel = False
        panel_text = ""
        panel_span = 0
        col_cursor = 0

        for cell in r:
            c_clean = rule_pat.sub("", cell).strip()
            c_clean = re.sub(r"\\(?:rowcolor|cellcolor)(?:\[[^\]]*\])?\{[^}]*\}", "", c_clean).strip()
            vspan, c_clean = _extract_multirow(c_clean)
            c_clean = _unwrap_shortstack(c_clean)
            span, content = _parse_multicolumn(c_clean)
            if span is not None and content is not None:
                mc_vspan, mc_unwrapped = _extract_multirow(content)
                vspan = max(vspan, mc_vspan)
                c_txt = _unwrap_shortstack(mc_unwrapped)
                diag_meta, c_txt = _extract_diagbox_cell(c_txt)
                if len(r) == 1 and span >= 2 and (
                    c_txt.startswith((
                        r"\tiny", r"\scriptsize", r"\footnotesize",
                        "$^{\\dagger", "$^{\\ddagger", "$^{*", "$^{\\ast", "$^{\\mathsection", "$^{\\S",
                    ))
                    or r"\tiny" in cell
                    or r"\scriptsize" in cell
                ):
                    fn_txt = re.sub(r"^\\(?:tiny|scriptsize|footnotesize|small)\s*", "", c_txt).strip()
                    if fn_txt:
                        footnotes.append(fn_txt)
                    cleaned_r = []
                    is_panel = False
                    break
                if len(r) == 1 and (
                    "Panel " in c_txt
                    or (len(rows) > 0 and span >= 3 and r"\textbf" in cell)
                ):
                    is_panel = True
                    panel_text = c_txt
                    panel_span = span
                else:
                    if midrule_header_rows is None and span > 1:
                        saw_multicolumn_in_header = True
                    if diag_meta is not None:
                        row_diag_entries.append((col_cursor, diag_meta))
                        cleaned_r.append((c_txt, span, vspan, diag_meta))
                    else:
                        cleaned_r.append((c_txt, span, vspan))
                col_cursor += span
            else:
                diag_meta, c_clean = _extract_diagbox_cell(c_clean)
                if diag_meta is not None:
                    row_diag_entries.append((col_cursor, diag_meta))
                    cleaned_r.append((c_clean, 1, vspan, diag_meta))
                else:
                    cleaned_r.append((c_clean, 1, vspan))
                col_cursor += 1

        if is_panel:
            rows.append({"is_panel": True, "text": panel_text, "span": panel_span})
        elif any(c[0].strip() for c in cleaned_r):
            cur_row_idx = len(rows)
            for c_pos, dmeta in row_diag_entries:
                diag_cells_map[(cur_row_idx, c_pos)] = dmeta
            if is_highlighted:
                rows.append({"is_highlighted": True, "cells": cleaned_r})
            else:
                rows.append(cleaned_r)

    footnotes.extend(_extract_post_tabular_footnotes(post_tab_tail))
    eff_header_rows = 1
    if midrule_header_rows is not None and 1 <= midrule_header_rows < len(rows):
        eff_header_rows = midrule_header_rows

    if not raw_short_caption and raw_caption:
        raw_short_caption = extract_latex_short_caption(f"\\caption{{{raw_caption}}}")
        short_caption = clean_plain_text(raw_short_caption, bib_db, None, label_map, nameref_map)

    return TableBlock(
        caption=caption,
        raw_caption=raw_caption,
        short_caption=short_caption,
        raw_short_caption=raw_short_caption,
        rows=rows,
        footnotes=footnotes,
        labels=labels,
        is_landscape=is_landscape,
        header_row_count=eff_header_rows,
        diag_cells=diag_cells_map,
    )


def parse_latex_table_block(
    block: str,
    bib_db: Optional[Dict[str, Dict[str, str]]] = None,
    cited_keys: Optional[List[str]] = None,
    label_map: Optional[Dict[str, str]] = None,
) -> Tuple[str, List[List[str]]]:
    """Backward-compatible table parser returning `(caption, simple_rows)`."""
    tb = parse_latex_table_block_rich(block, bib_db=bib_db, cited_keys=cited_keys, label_map=label_map)
    simple_rows: List[List[str]] = []
    for r in tb.rows:
        if isinstance(r, dict):
            if r.get("is_panel"):
                simple_rows.append([r.get("text", "")])
            elif r.get("is_highlighted"):
                simple_rows.append([c[0] for c in r.get("cells", [])])
        else:
            simple_rows.append([c[0] if isinstance(c, tuple) else str(c) for c in r])
    return tb.caption, simple_rows


def _split_top_level_par(text: str) -> List[str]:
    """Split `text` on top-level `\\par` commands and blank lines while respecting `{...}` nesting."""
    parts: List[str] = []
    buf: List[str] = []
    i = 0
    n = len(text)
    depth = 0
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n and text[i + 1] in ("{", "}", "\\"):
            buf.append(text[i : i + 2])
            i += 2
            continue
        if ch == "{":
            depth += 1
            buf.append(ch)
            i += 1
            continue
        if ch == "}":
            depth = max(0, depth - 1)
            buf.append(ch)
            i += 1
            continue
        if depth == 0:
            if ch == "\\" and re.match(r"\\par(?![a-zA-Z])", text[i:]):
                seg = "".join(buf).strip()
                if seg:
                    parts.append(seg)
                buf = []
                i += 4
                continue
            if ch == "\n":
                m_blank = re.match(r"\n[ \t]*\n+", text[i:])
                if m_blank:
                    seg = "".join(buf).strip()
                    if seg:
                        parts.append(seg)
                    buf = []
                    i += m_blank.end()
                    continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _strip_spacing_prefix(seg: str) -> str:
    """Remove leading vertical-spacing / size-switch directives from a split frontmatter/abstract paragraph."""
    s = (seg or "").strip()
    while True:
        m = re.match(
            r"^(?:\\(?:vspace|hspace)\*?\{[^}]*\}|"
            r"\\(?:smallskip|medskip|bigskip|smallbreak|medbreak|bigbreak|"
            r"noindent|par|small|footnotesize|scriptsize|tiny|normalsize|relax)(?![a-zA-Z]))\s*",
            s,
        )
        if not m:
            break
        s = s[m.end() :]
    return s.strip()


def _extract_colorbox_box(text: str, start_idx: int) -> Optional[Tuple[str, str, int]]:
    """Parse `(?:\\noindent\\s*)?\\f?colorbox{...}{\\parbox{...}{body}|\\begin{minipage}...}` at `start_idx`.

    Returns `(bg_color, inner_body, end_pos)` or `None` when not a block-level parbox/minipage box.
    """
    n = len(text)
    cur = start_idx
    m_open = re.match(r"(?:\\noindent\s*)?\\(f?)colorbox(?![a-zA-Z])", text[cur:])
    if not m_open:
        return None
    is_fbox = bool(m_open.group(1))
    cur += m_open.end()
    while cur < n and text[cur].isspace():
        cur += 1
    if cur < n and text[cur] == "[":
        _, cur = extract_balanced_arg(text, cur, "[", "]")
        while cur < n and text[cur].isspace():
            cur += 1
    if is_fbox:
        frame_c, cur = extract_balanced_arg(text, cur)
        if frame_c is None:
            return None
        while cur < n and text[cur].isspace():
            cur += 1
    bg_color, cur = extract_balanced_arg(text, cur)
    if bg_color is None:
        return None
    while cur < n and text[cur].isspace():
        cur += 1
    outer_body, end_pos = extract_balanced_arg(text, cur)
    if outer_body is None:
        return None

    ob = outer_body.strip()
    inner_body: Optional[str] = None
    if re.match(r"^\\parbox(?![a-zA-Z])", ob):
        p = len(r"\parbox")
        for _ in range(3):
            while p < len(ob) and ob[p].isspace():
                p += 1
            if p < len(ob) and ob[p] == "[":
                _, p = extract_balanced_arg(ob, p, "[", "]")
            else:
                break
        while p < len(ob) and ob[p].isspace():
            p += 1
        w_arg, p = extract_balanced_arg(ob, p)
        if w_arg is not None:
            while p < len(ob) and ob[p].isspace():
                p += 1
            inner_body, _ = extract_balanced_arg(ob, p)
    elif ob.startswith(r"\begin{minipage}"):
        p = len(r"\begin{minipage}")
        for _ in range(3):
            while p < len(ob) and ob[p].isspace():
                p += 1
            if p < len(ob) and ob[p] == "[":
                _, p = extract_balanced_arg(ob, p, "[", "]")
            else:
                break
        while p < len(ob) and ob[p].isspace():
            p += 1
        if p < len(ob) and ob[p] == "{":
            _, p = extract_balanced_arg(ob, p)
        end_mp = ob.rfind(r"\end{minipage}")
        inner_body = ob[p : end_mp if end_mp != -1 else len(ob)].strip()

    if inner_body is None:
        return None

    # Consume immediately trailing \par / vertical spacing after the closed box
    while end_pos < n:
        m_tr = re.match(r"^\s*(?:\\par(?![a-zA-Z])|\\(?:smallskip|medskip|bigskip)(?![a-zA-Z])|\\vspace\*?\{[^}]*\})", text[end_pos:])
        if not m_tr:
            break
        end_pos += m_tr.end()

    return bg_color.strip(), inner_body.strip(), end_pos


def _make_abstract_callout_element(bg_color: str, inner_body: str) -> Dict[str, Any]:
    """Build a structured abstract `callout_box` AST node from an unwrapped colorbox/parbox body."""
    raw_paras = _split_top_level_par(inner_body)
    clean_paras: List[str] = []
    for rp in raw_paras:
        sp = _strip_spacing_prefix(rp)
        if sp and clean_plain_text(sp):
            clean_paras.append(sp)
    joined = "\n\n".join(clean_paras)
    safe_bg = re.sub(r"[^A-Za-z0-9_!#-]", "", bg_color or "absbg") or "absbg"
    return {
        "type": "callout_box",
        "content": f"\\begin{{tcolorbox}}[abstractbox=true,colback={safe_bg}]\n{joined}\n\\end{{tcolorbox}}",
    }


def _split_frontmatter_paragraphs(chunk: str) -> List[Dict[str, Any]]:
    """Split a `\\twocolumn[...]` frontmatter region into crisp per-block AST `text` elements."""
    out: List[Dict[str, Any]] = []
    s = (chunk or "").strip()
    if not s:
        return out

    sw_lead_re = re.compile(
        r"^(?:\\(?:page)?color(?:\[[^\]]*\])?\{[^}]*\}|"
        r"\\fontsize\{[^}]*\}\{[^}]*\}|"
        r"\\(?:tiny|scriptsize|footnotesize|small|normalsize|large|Large|LARGE|huge|Huge|"
        r"bfseries|itshape|slshape|scshape|upshape|mdseries|sffamily|rmfamily|ttfamily|"
        r"normalfont|selectfont|raggedright|raggedleft|centering|noindent|relax)(?![a-zA-Z]))\s*"
    )

    pos = 0
    n = len(s)
    unbraced_buf: List[str] = []

    def _flush_unbraced() -> None:
        if not unbraced_buf:
            return
        raw_u = "".join(unbraced_buf).strip()
        unbraced_buf.clear()
        for seg in _split_top_level_par(raw_u):
            sp = _strip_spacing_prefix(seg)
            if sp and clean_plain_text(sp):
                out.append({"type": "text", "content": sp})

    while pos < n:
        # Skip inter-block whitespace and spacing/par tokens
        m_skip = re.match(
            r"^(?:\s+|\\(?:vspace|hspace)\*?\{[^}]*\}|"
            r"\\(?:smallskip|medskip|bigskip|par|noindent|relax)(?![a-zA-Z]))+",
            s[pos:],
        )
        if m_skip:
            if unbraced_buf and (r"\par" in m_skip.group(0) or "\n\n" in m_skip.group(0) or r"\vspace" in m_skip.group(0)):
                _flush_unbraced()
            elif unbraced_buf:
                unbraced_buf.append(" ")
            pos += m_skip.end()
            continue

        if s[pos] == "{":
            grp_inner, end_p = extract_balanced_arg(s, pos)
            if grp_inner is not None:
                _flush_unbraced()
                # Extract leading formatting switch prefix so each \par-split line preserves its style
                sw_parts: List[str] = []
                rem = grp_inner.lstrip()
                while True:
                    m_sw = sw_lead_re.match(rem)
                    if not m_sw:
                        break
                    sw_parts.append(m_sw.group(0).strip())
                    rem = rem[m_sw.end() :]
                sw_prefix = "".join(sw_parts)
                sub_segs = _split_top_level_par(rem)
                for seg in sub_segs:
                    sp = _strip_spacing_prefix(seg)
                    if not sp or not clean_plain_text(sp):
                        continue
                    wrapped = f"{{{sw_prefix} {sp}}}" if sw_prefix else sp
                    out.append({"type": "text", "content": wrapped})
                pos = end_p
                continue

        unbraced_buf.append(s[pos])
        pos += 1

    _flush_unbraced()
    return out


def _parse_twocolumn_frontmatter(inner: str) -> List[Dict[str, Any]]:
    """Unwrap `\\twocolumn[...]` / `@twocolumnfalse` into clean frontmatter + shaded abstract elements."""
    s = (inner or "").strip()
    # Unwrap single outer `{ ... }` commonly written as `\twocolumn[{ ... }]`
    while s.startswith("{") and s.endswith("}"):
        unwrapped, end_p = extract_balanced_arg(s, 0)
        if unwrapped is not None and end_p == len(s):
            s = unwrapped.strip()
        else:
            break

    s = re.sub(r"\\begin\{@twocolumnfalse\}", "", s)
    s = re.sub(r"\\end\{@twocolumnfalse\}", "", s).strip()
    if not s:
        return []

    # Standard LaTeX `\twocolumn[\maketitle\begin{abstract}...\end{abstract}]` delegates to full parser
    if re.search(r"\\(?:maketitle|section|chapter)\b|\\begin\{(?:abstract|titlepage|table|figure)\}", s):
        return parse_latex_document(s)

    elements: List[Dict[str, Any]] = []
    box_pat = re.compile(
        r"(?:\\noindent\s*)?\\f?colorbox(?:\[[^\]]*\])?\s*\{[^{}]*\}\s*(?:\{[^{}]*\}\s*)?\{\s*(?:\\parbox|\\begin\{minipage\})"
    )
    pos = 0
    n = len(s)
    while pos < n:
        bm = box_pat.search(s, pos)
        if not bm:
            elements.extend(_split_frontmatter_paragraphs(s[pos:]))
            break
        if bm.start() > pos:
            elements.extend(_split_frontmatter_paragraphs(s[pos : bm.start()]))
        parsed_box = _extract_colorbox_box(s, bm.start())
        if parsed_box is not None:
            bg_col, box_body, end_p = parsed_box
            elements.append(_make_abstract_callout_element(bg_col, box_body))
            pos = end_p
        else:
            elements.extend(_split_frontmatter_paragraphs(s[bm.start() : bm.end()]))
            pos = bm.end()
    return elements


_MAX_DOC_AST_DEPTH = 64


def parse_latex_document(
    content: str,
    *,
    _depth: int = 0,
    _already_stripped: bool = False,
) -> List[Dict[str, Any]]:
    """Parse a complete LaTeX document body into ordered structural AST elements."""
    cleaned = content if _already_stripped else _strip_line_comments(content)
    if _depth >= _MAX_DOC_AST_DEPTH:
        tail = cleaned.strip()
        return [{"type": "text", "content": tail}] if tail else []
    elements: List[Dict[str, Any]] = []

    top_pat = re.compile(
        r"\\begin\{(titlepage|landscape|refsegment|@twocolumnfalse|minipage|"
        r"singlespace|onehalfspace|doublespace|spacing|"
        r"abstract|quote|quotation|"
        r"theorem\*?|lemma\*?|proposition\*?|corollary\*?|definition\*?|remark\*?|proof\*?|"
        r"figure\*?|sidewaysfigure\*?|wrapfigure\*?|"
        r"tikzpicture|pgfpicture|forest|circuitikz|"
        r"table\*?|sidewaystable\*?|wraptable\*?|longtable\*?|xltabular\*?|tabularx\*?|tabular\*?|"
        r"lstlisting\*?|minted\*?|verbatim|tcolorbox|"
        r"subequations|equation\*?|align\*?|gather\*?|multline\*?|flalign\*?|eqnarray\*?|alignat\*?|"
        r"displaymath|itemize|enumerate|description)\}|"
        r"\\end\{(landscape|refsegment)\}|"
        r"\\\[|"
        r"\\twocolumn(?![a-zA-Z])|"
        r"(?:\\noindent\s*)?\\f?colorbox(?:\[[^\]]*\])?\s*\{[^{}]*\}\s*(?:\{[^{}]*\}\s*)?\{\s*(?:\\parbox|\\begin\{minipage\})|"
        r"\\(frontmatter|mainmatter|backmatter)(?![a-zA-Z])|"
        r"\\pagenumbering\s*\{\s*(roman|Roman|arabic|Arabic|alph|Alph|gobble|none)\s*\}|"
        r"\\thispagestyle\s*\{\s*(empty)\s*\}|"
        r"\\setcounter\{\s*page\s*\}\{\s*(-?\d+)\s*\}|"
        r"\\(newpage|clearpage|cleardoublepage|pagebreak|appendix|maketitle|tableofcontents|"
        r"listoffigures|listoftables|printnomenclature)(?![a-zA-Z])|"
        r"\\printbibliography(?:\[([^\]]*)\])?|"
        r"\\bibliography\s*\{([^}]+)\}|"
        r"\\includepdf(?:\[([^\]]*)\])?\{([^}]+)\}|"
        r"\\setcounter\{(figure|table|equation|chapter)\}\{(-?\d+)\}|"
        r"\\(chapter|section|subsection|subsubsection|paragraph)(\*?)(?:\[[^\]]*\])?\s*\{",
        re.DOTALL,
    )

    tikz_inner_pat = re.compile(r"\\begin\{(tikzpicture|pgfpicture|forest|circuitikz)\}")

    def _append_page_numbering(
        fmt: Optional[str],
        start: Optional[int],
        suppress_first_page: bool,
        source: str,
    ) -> None:
        new_el: Dict[str, Any] = {
            "type": "page_numbering",
            "fmt": fmt,
            "start": start,
            "suppress_first_page": bool(suppress_first_page),
            "source": source,
        }
        # Coalesce directly adjacent page-numbering directives (no content between them)
        if elements and elements[-1].get("type") == "page_numbering":
            prev = elements[-1]
            if source == "setcounter_page" and prev.get("fmt") is not None:
                prev["start"] = start
                return
            if (
                source == "pagenumbering"
                and prev.get("source") in ("frontmatter", "mainmatter", "backmatter")
                and prev.get("fmt") == fmt
            ):
                if start is not None:
                    prev["start"] = start
                return
            if prev.get("suppress_first_page") and prev.get("fmt") is None and fmt is not None:
                prev["fmt"] = fmt
                prev["start"] = start
                prev["source"] = source
                return
            if suppress_first_page and fmt is None and start is None:
                prev["suppress_first_page"] = True
                return
        elements.append(new_el)

    pos = 0
    n = len(cleaned)
    while pos < n:
        m = top_pat.search(cleaned, pos)
        if not m:
            tail = cleaned[pos:].strip()
            if tail:
                elements.append({"type": "text", "content": tail})
            break

        if m.start() > pos:
            chunk = cleaned[pos : m.start()].strip()
            if chunk:
                elements.append({"type": "text", "content": chunk})

        if m.group(1):  # \begin{env}
            env = m.group(1)
            if env == "landscape":
                elements.append({"type": "landscape_start"})
                pos = m.end()
                continue
            if env == "refsegment":
                elements.append({"type": "refsegment_start"})
                pos = m.end()
                continue

            end_pos = _find_matching_env_end(cleaned, env, m.end())
            if end_pos == -1:
                pos = m.end()
                continue
            block = cleaned[m.start() : end_pos]
            pos = end_pos

            base_env = env.rstrip("*")
            if base_env == "@twocolumnfalse":
                inner = cleaned[m.end() : end_pos - len(f"\\end{{{env}}}")]
                elements.extend(_parse_twocolumn_frontmatter(inner))
            elif base_env == "minipage":
                inner = cleaned[m.end() : end_pos - len(f"\\end{{{env}}}")]
                mp_i = 0
                for _ in range(3):
                    while mp_i < len(inner) and inner[mp_i].isspace():
                        mp_i += 1
                    if mp_i < len(inner) and inner[mp_i] == "[":
                        _, mp_i = extract_balanced_arg(inner, mp_i, "[", "]")
                    else:
                        break
                while mp_i < len(inner) and inner[mp_i].isspace():
                    mp_i += 1
                if mp_i < len(inner) and inner[mp_i] == "{":
                    _, mp_i = extract_balanced_arg(inner, mp_i)
                elements.extend(
                    parse_latex_document(inner[mp_i:], _depth=_depth + 1, _already_stripped=True)
                )
            elif base_env in ("singlespace", "onehalfspace", "doublespace", "spacing"):
                inner = cleaned[m.end() : end_pos - len(f"\\end{{{env}}}")]
                if base_env == "spacing":
                    sp_i = 0
                    while sp_i < len(inner) and inner[sp_i].isspace():
                        sp_i += 1
                    if sp_i < len(inner) and inner[sp_i] == "{":
                        _, sp_i = extract_balanced_arg(inner, sp_i)
                    inner = inner[sp_i:]
                elements.extend(
                    parse_latex_document(inner, _depth=_depth + 1, _already_stripped=True)
                )
            elif base_env == "abstract":
                inner = cleaned[m.end() : end_pos - len(f"\\end{{{env}}}")].strip()
                elements.append({"type": "abstract", "content": inner})
            elif base_env in ("quote", "quotation"):
                inner = cleaned[m.end() : end_pos - len(f"\\end{{{env}}}")].strip()
                elements.append({"type": "quote", "env": base_env, "content": inner})
            elif base_env in ("theorem", "lemma", "proposition", "corollary", "definition", "remark", "proof"):
                inner = cleaned[m.end() : end_pos - len(f"\\end{{{env}}}")]
                opt_title = ""
                ti = 0
                while ti < len(inner) and inner[ti].isspace():
                    ti += 1
                if ti < len(inner) and inner[ti] == "[":
                    t_arg, ti = extract_balanced_arg(inner, ti, "[", "]")
                    opt_title = (t_arg or "").strip()
                inner_body = inner[ti:].strip()
                thm_labels = [lm.group(1).strip() for lm in re.finditer(r"\\label\{([^}]+)\}", inner_body)]
                elements.append(
                    {
                        "type": "theorem_block",
                        "env": base_env,
                        "starred": env.endswith("*"),
                        "title": opt_title,
                        "labels": thm_labels,
                        "content": inner_body,
                    }
                )
            elif base_env == "titlepage":
                elements.append({"type": "titlepage", "content": block})
            elif base_env in ("tikzpicture", "pgfpicture", "forest", "circuitikz"):
                tblock = TikzBlock(env=base_env, code=block)
                elements.append(
                    {
                        "type": "tikz",
                        "env": base_env,
                        "content": block,
                        "tikz_block": tblock,
                        "is_figure": False,
                    }
                )
            elif base_env in ("figure", "sidewaysfigure", "wrapfigure"):
                tm = tikz_inner_pat.search(block)
                has_inc = bool(re.search(r"\\includegraphics(?:\[[^\]]*\])?\{", block))
                has_subfig = bool(re.search(r"\\begin\{subfigure\*?\}", block))
                # Promote pure TikZ/PGFPlots/Forest figures (no external image or subfigures) to native tikz AST nodes
                if tm and not has_inc and not has_subfig:
                    t_env = tm.group(1)
                    t_end = _find_matching_env_end(block, t_env, tm.end())
                    tikz_code = block[tm.start() : t_end] if t_end != -1 else block[tm.start() :]
                    raw_cap = extract_latex_caption(block)
                    raw_short = extract_latex_short_caption(block)
                    parent_blk = strip_nested_subfloats(block)
                    fig_lbls = [lm.group(1).strip() for lm in re.finditer(r"\\label\{([^}]+)\}", parent_blk)]
                    tblock = TikzBlock(
                        env=t_env,
                        code=tikz_code,
                        caption=clean_plain_text(raw_cap) if raw_cap else "",
                        raw_caption=raw_cap,
                        short_caption=clean_plain_text(raw_short) if raw_short else "",
                        raw_short_caption=raw_short,
                        labels=fig_lbls,
                        is_landscape=(base_env == "sidewaysfigure"),
                    )
                    elements.append(
                        {
                            "type": "tikz",
                            "env": t_env,
                            "content": block,
                            "tikz_block": tblock,
                            "is_figure": True,
                        }
                    )
                else:
                    elements.append({"type": "figure", "content": block})
            elif base_env in ("table", "sidewaystable", "wraptable", "longtable", "xltabular", "tabularx", "tabular"):
                elements.append({"type": "table", "content": block, "standalone_tabular": base_env in ("tabularx", "tabular")})
            elif base_env in ("lstlisting", "minted", "verbatim"):
                elements.append({"type": "code_block", "content": block})
            elif base_env == "tcolorbox":
                elements.append({"type": "callout_box", "content": block})
            elif base_env in ("subequations", "equation", "align", "gather", "multline", "flalign", "eqnarray", "alignat", "displaymath"):
                elements.append({"type": "equation", "content": block, "starred": env.endswith("*") or base_env == "displaymath"})
            elif base_env in ("itemize", "enumerate", "description"):
                elements.append({"type": "list", "list_type": base_env, "content": block})
            continue

        if m.group(2):  # \end{landscape|refsegment}
            end_env = m.group(2)
            elements.append({"type": f"{end_env}_end"})
            pos = m.end()
            continue

        if m.group(0) == r"\[":
            end_eq = cleaned.find(r"\]", m.end())
            if end_eq != -1:
                elements.append({"type": "equation", "content": cleaned[m.start() : end_eq + 2], "starred": True})
                pos = end_eq + 2
            else:
                pos = m.end()
            continue

        if m.group(0) == r"\twocolumn":
            cur = m.end()
            while cur < n and cleaned[cur].isspace():
                cur += 1
            if cur < n and cleaned[cur] == "[":
                tc_inner, tc_end = extract_balanced_arg(cleaned, cur, "[", "]")
                if tc_inner is not None:
                    elements.extend(_parse_twocolumn_frontmatter(tc_inner))
                    pos = tc_end
                    continue
            pos = m.end()
            continue

        if r"\colorbox" in m.group(0) or r"\fcolorbox" in m.group(0):
            parsed_box = _extract_colorbox_box(cleaned, m.start())
            if parsed_box is not None:
                bg_col, box_body, end_p = parsed_box
                elements.append(_make_abstract_callout_element(bg_col, box_body))
                pos = end_p
                continue
            pos = m.end()
            continue

        if m.group(3):  # \frontmatter | \mainmatter | \backmatter
            matter_cmd = m.group(3)
            if matter_cmd == "frontmatter":
                _append_page_numbering("roman", 1, False, "frontmatter")
            elif matter_cmd == "mainmatter":
                _append_page_numbering("arabic", 1, False, "mainmatter")
            else:
                _append_page_numbering("arabic", None, False, "backmatter")
            pos = m.end()
            continue

        if m.group(4):  # \pagenumbering{...}
            raw_fmt = m.group(4).strip()
            if raw_fmt in ("gobble", "none"):
                _append_page_numbering("none", None, False, "pagenumbering")
            elif raw_fmt == "Arabic":
                _append_page_numbering("arabic", 1, False, "pagenumbering")
            else:
                _append_page_numbering(raw_fmt, 1, False, "pagenumbering")
            pos = m.end()
            continue

        if m.group(5):  # \thispagestyle{empty}
            _append_page_numbering(None, None, True, "thispagestyle_empty")
            pos = m.end()
            continue

        if m.group(6):  # \setcounter{page}{N}
            page_val = max(1, int(m.group(6)))
            _append_page_numbering(None, page_val, False, "setcounter_page")
            pos = m.end()
            continue

        if m.group(7):  # Zero-arg directive
            d = m.group(7)
            if d in ("newpage", "clearpage", "cleardoublepage", "pagebreak"):
                elements.append({"type": "pagebreak"})
            else:
                elements.append({"type": d})
            pos = m.end()
            continue

        if m.group(0).startswith(r"\printbibliography"):
            elements.append({"type": "printbibliography", "options": (m.group(8) or "").strip()})
            pos = m.end()
            continue

        if m.group(0).startswith(r"\bibliography"):
            elements.append({"type": "printbibliography", "options": "", "bib_arg": (m.group(9) or "").strip()})
            pos = m.end()
            continue

        if m.group(0).startswith(r"\includepdf"):
            elements.append({"type": "includepdf", "options": (m.group(10) or "").strip(), "path": m.group(11).strip()})
            pos = m.end()
            continue

        if m.group(12):  # \setcounter{figure|table|equation|chapter}
            elements.append({"type": "setcounter", "counter": m.group(12), "value": int(m.group(13))})
            pos = m.end()
            continue

        if m.group(14):  # Heading
            cmd = m.group(14)
            starred = bool(m.group(15))
            title_raw, end_pos = extract_balanced_arg(cleaned, m.end() - 1)
            if title_raw is None:
                pos = m.end()
                continue

            # Capture any \label{...} inside the heading title or immediately following it
            heading_labels = [lm.group(1).strip() for lm in re.finditer(r"\\label\{([^}]+)\}", title_raw)]
            look_pos = end_pos
            while True:
                lm_after = re.match(r"\s*\\label\{([^}]+)\}", cleaned[look_pos:])
                if not lm_after:
                    break
                lb = lm_after.group(1).strip()
                if lb and lb not in heading_labels:
                    heading_labels.append(lb)
                look_pos += lm_after.end()

            elements.append(
                {
                    "type": "heading",
                    "command": cmd,
                    "starred": starred,
                    "title": title_raw.strip(),
                    "labels": heading_labels,
                    "content": cleaned[m.start() : look_pos],
                }
            )
            pos = look_pos
            continue

        pos = m.end()

    return elements
