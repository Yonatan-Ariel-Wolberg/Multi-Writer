r"""
Multi-Writer — Native OOXML Math (OMML) LaTeX Equation Converter
======================================================================
Module:       multiwriter.docx_engine.omml_converter
Layer:        Dual-Engine Compiler
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (re); lxml.etree; multiwriter.parser.bib_resolver

Purpose:
    Translates LaTeX display math environments (`equation`, `align`, `aligned`,
    `gather`, `split`, `cases`, `subequations`, matrices/arrays, and `\[...\]`)
    into native, editable ISO/IEC 29500 Word OMML (`<m:oMathPara>`/`<m:oMath>`)
    XML trees styled in Cambria Math.

Key Invariants & Design Notes:
    - Emits unified `<m:eqArr>` arrays with `<m:aln/>` alignment anchors for
      multi-line `align`/`split` blocks and native `<m:m>` grids for matrices.
    - Tracks per-line `\label{}` and `\nonumber`/`\notag` inside `subequations`
      so sub-numbered rows (`1.1a`, `1.1b`) align with LaTeX `.aux` numbering.
"""

import re
from typing import Dict, List, Optional, Tuple
from lxml import etree

from multiwriter.parser.bib_resolver import extract_balanced_arg

OMML_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _om(tag: str, *children):
    el = etree.Element(f"{{{OMML_NS}}}{tag}")
    for ch in children:
        if ch is not None:
            el.append(ch)
    return el


def _omval(tag: str, val: str):
    el = etree.Element(f"{{{OMML_NS}}}{tag}")
    el.set(f"{{{OMML_NS}}}val", str(val))
    return el


def _om_w_rpr(size_pt: float = 10.5, bold: bool = False):
    # Word OMML runs require Cambria Math across all 4 font slots for native vector rendering
    rpr = etree.Element(f"{{{W_NS}}}rPr")
    rf = etree.SubElement(rpr, f"{{{W_NS}}}rFonts")
    for attr in ("ascii", "hAnsi", "cs", "eastAsia"):
        rf.set(f"{{{W_NS}}}{attr}", "Cambria Math")
    if bold:
        etree.SubElement(rpr, f"{{{W_NS}}}b")
    col = etree.SubElement(rpr, f"{{{W_NS}}}color")
    col.set(f"{{{W_NS}}}val", "0F172A")
    sz_v = str(int(round(size_pt * 2)))
    sz = etree.SubElement(rpr, f"{{{W_NS}}}sz")
    sz.set(f"{{{W_NS}}}val", sz_v)
    szcs = etree.SubElement(rpr, f"{{{W_NS}}}szCs")
    szcs.set(f"{{{W_NS}}}val", sz_v)
    return rpr


def _om_run(text: str, upright: bool = False, bold: bool = False, size_pt: float = 10.5, align_point: bool = False):
    if not text and not align_point:
        return None
    run = _om("r")
    mrpr = _om("rPr")
    if align_point:
        mrpr.append(_om("aln"))
    if upright:
        mrpr.append(_om("nor"))
    if bold and upright:
        mrpr.append(_omval("sty", "b"))
    elif bold:
        mrpr.append(_omval("sty", "bi"))
    elif not upright:
        mrpr.append(_omval("sty", "i"))
    if len(mrpr):
        run.append(mrpr)
    run.append(_om_w_rpr(size_pt=size_pt, bold=bold))
    t = _om("t")
    if text and (text[0].isspace() or text[-1].isspace()):
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = text
    run.append(t)
    return run


def _mark_first_run_aligned(nodes: list) -> list:
    """Attach `<m:aln/>` to the first `<m:r>` in `nodes`, or prepend an alignment marker run."""
    for el in nodes:
        if el is None:
            continue
        if el.tag == f"{{{OMML_NS}}}r":
            rpr = el.find(f"{{{OMML_NS}}}rPr")
            if rpr is None:
                rpr = _om("rPr")
                el.insert(0, rpr)
            if rpr.find(f"{{{OMML_NS}}}aln") is None:
                rpr.insert(0, _om("aln"))
            return nodes
        break
    return [_om_run("", upright=True, align_point=True)] + list(nodes)


def _om_as_e(nodes):
    if isinstance(nodes, etree._Element):
        if nodes.tag == f"{{{OMML_NS}}}e":
            return nodes
        return _om("e", nodes)
    return _om("e", *[n for n in nodes if n is not None])


def _om_delim(inner_nodes, beg: str = "(", end: str = ")"):
    dpr = _om("dPr", _omval("begChr", beg), _omval("endChr", end), _omval("grow", "1"))
    return _om("d", dpr, _om_as_e(inner_nodes))


def _om_frac(num_nodes, den_nodes, no_bar: bool = False):
    f = _om("f", _om("fPr", _omval("type", "noBar" if no_bar else "bar")))
    f.append(_om("num", *[n for n in num_nodes if n is not None]))
    f.append(_om("den", *[n for n in den_nodes if n is not None]))
    return f


def _om_rad(body_nodes, deg_nodes=None):
    if deg_nodes:
        return _om("rad", _om("radPr"), _om("deg", *[n for n in deg_nodes if n is not None]), _om_as_e(body_nodes))
    return _om("rad", _om("radPr", _omval("degHide", "1")), _om("deg"), _om_as_e(body_nodes))


def _om_acc(body_nodes, ch: str = "\u0304"):
    return _om("acc", _om("accPr", _omval("chr", ch)), _om_as_e(body_nodes))


def _om_bar_top(body_nodes):
    return _om("bar", _om("barPr", _omval("pos", "top")), _om_as_e(body_nodes))


def _om_bar_bot(body_nodes):
    return _om("bar", _om("barPr", _omval("pos", "bot")), _om_as_e(body_nodes))


def _om_group_chr(body_nodes, chr_val: str = "\u23df", pos: str = "bot", vert_jc: str = "top"):
    gpr = _om(
        "groupChrPr",
        _omval("chr", chr_val),
        _omval("pos", pos),
        _omval("vertJc", vert_jc),
    )
    return _om("groupChr", gpr, _om_as_e(body_nodes))


def _om_sub(base, sub_nodes):
    return _om("sSub", _om_as_e(base), _om("sub", *[n for n in sub_nodes if n is not None]))


def _om_sup(base, sup_nodes):
    return _om("sSup", _om_as_e(base), _om("sup", *[n for n in sup_nodes if n is not None]))


def _om_subsup(base, sub_nodes, sup_nodes):
    return _om(
        "sSubSup",
        _om_as_e(base),
        _om("sub", *[n for n in sub_nodes if n is not None]),
        _om("sup", *[n for n in sup_nodes if n is not None]),
    )


def _om_lim_low(base, lim_nodes):
    return _om("limLow", _om_as_e(base), _om("lim", *[n for n in lim_nodes if n is not None]))


def _om_lim_upp(base, lim_nodes):
    return _om("limUpp", _om_as_e(base), _om("lim", *[n for n in lim_nodes if n is not None]))


def _om_nary(sym: str, sub_nodes, sup_nodes, body_nodes, lim_loc: str = "undOvr"):
    npr = _om("naryPr", _omval("chr", sym), _omval("limLoc", lim_loc), _omval("grow", "1"))
    if not sup_nodes:
        npr.append(_omval("supHide", "1"))
    if not sub_nodes:
        npr.append(_omval("subHide", "1"))
    return _om(
        "nary",
        npr,
        _om("sub", *[n for n in (sub_nodes or []) if n is not None]),
        _om("sup", *[n for n in (sup_nodes or []) if n is not None]),
        _om_as_e(body_nodes if body_nodes else []),
    )


def _om_eq_arr(row_node_lists):
    arr = _om("eqArr", _om("eqArrPr", _omval("baseJc", "center")))
    for rnodes in row_node_lists:
        arr.append(_om("e", *[n for n in rnodes if n is not None]))
    return arr


def _om_matrix(row_cell_node_lists: List[List[list]], col_aligns: Optional[List[str]] = None):
    """Build a native ISO/IEC 29500 OOXML `<m:m>` matrix element."""
    ncols = max((len(r) for r in row_cell_node_lists), default=1)
    ncols = max(1, ncols)

    mcs = _om("mcs")
    if col_aligns and len(col_aligns) >= ncols:
        for jc in col_aligns[:ncols]:
            mcs.append(_om("mc", _om("mcPr", _omval("count", "1"), _omval("mcJc", jc))))
    else:
        mcs.append(_om("mc", _om("mcPr", _omval("count", str(ncols)), _omval("mcJc", "center"))))

    mpr = _om("mPr", mcs)
    mat = _om("m", mpr)
    for row_cells in row_cell_node_lists:
        mr = _om("mr")
        for c_idx in range(ncols):
            cnodes = row_cells[c_idx] if c_idx < len(row_cells) else []
            mr.append(_om("e", *[n for n in cnodes if n is not None]))
        mat.append(mr)
    return mat


_MATRIX_DELIMS: Dict[str, Tuple[str, str]] = {
    "pmatrix": ("(", ")"),
    "bmatrix": ("[", "]"),
    "vmatrix": ("|", "|"),
    "Bmatrix": ("{", "}"),
    "Vmatrix": ("‖", "‖"),
    "matrix": ("", ""),
    "smallmatrix": ("", ""),
    "array": ("", ""),
}

_GREEK_LOWER = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ",
    "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ", "eta": "η",
    "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ",
    "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ",
    "pi": "π", "varpi": "ϖ", "rho": "ρ", "varrho": "ϱ",
    "sigma": "σ", "varsigma": "ς", "tau": "τ", "upsilon": "υ",
    "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
}
_GREEK_UPPER = {
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ",
    "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Upsilon": "Υ",
    "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}
_BINARY_REL_OPS = {
    "cdot": " · ", "times": " × ", "div": " ÷ ", "pm": " ± ", "mp": " ∓ ",
    "setminus": " ∖ ", "le": " ≤ ", "leq": " ≤ ", "ge": " ≥ ", "geq": " ≥ ",
    "ne": " ≠ ", "neq": " ≠ ", "approx": " ≈ ", "equiv": " ≡ ", "sim": " ∼ ",
    "simeq": " ≃ ", "propto": " ∝ ", "gg": " ≫ ", "ll": " ≪ ",
    "to": " → ", "rightarrow": " → ", "leftarrow": " ← ",
    "implies": " ⇒ ", "Rightarrow": " ⇒ ", "Leftarrow": " ⇐ ",
    "iff": " ⟺ ", "Longleftrightarrow": " ⟺ ", "leftrightarrow": " ⇔ ",
    "mapsto": " ↦ ", "in": " ∈ ", "notin": " ∉ ", "ni": " ∋ ",
    "subset": " ⊂ ", "subseteq": " ⊆ ", "supset": " ⊃ ", "supseteq": " ⊇ ",
    "cup": " ∪ ", "cap": " ∩ ", "land": " ∧ ", "lor": " ∨ ",
    "wedge": " ∧ ", "vee": " ∨ ", "circ": " ∘ ", "oplus": " ⊕ ", "otimes": " ⊗ ",
    "perp": " ⊥ ", "mid": " | ", "parallel": " ∥ ",
}
_UNARY_OR_ORD_SYMBOLS = {
    "partial": "∂", "nabla": "∇",
    "neg": "¬", "lnot": "¬", "forall": "∀", "exists": "∃", "infty": "∞",
    "emptyset": "∅", "varnothing": "∅",
    "dots": "…", "ldots": "…", "cdots": "⋯", "vdots": "⋮", "ddots": "⋱",
    "dotsb": "⋯", "dotsc": "…", "dotsi": "⋯", "dotsm": "⋯", "dotso": "…",
    "dagger": "†", "ddagger": "‡", "dag": "†", "ddag": "‡",
    "S": "§", "mathsection": "§", "P": "¶", "mathparagraph": "¶",
    "ell": "ℓ", "hbar": "ℏ", "wp": "℘", "Re": "ℜ", "Im": "ℑ", "aleph": "ℵ",
    "ast": "*", "star": "★", "prime": "′", "colon": ":",
    "coloneqq": "≔", "triangleq": "≜", "square": "□", "blacksquare": "∎", "qed": "∎",
    "bullet": "•", "uparrow": "↑", "downarrow": "↓",
    "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉",
    "langle": "⟨", "rangle": "⟩",
    "qquad": "\u2003", "quad": "\u2002",
}
_NARY_OPS = {
    "sum": ("∑", "undOvr"),
    "prod": ("∏", "undOvr"),
    "coprod": ("∐", "undOvr"),
    "bigcup": ("⋃", "undOvr"),
    "bigcap": ("⋂", "undOvr"),
    "bigoplus": ("⨁", "undOvr"),
    "bigotimes": ("⨂", "undOvr"),
    "int": ("∫", "subSup"),
    "iint": ("∬", "subSup"),
    "iiint": ("∭", "subSup"),
    "oint": ("∮", "subSup"),
}
_FUNCS = {
    "min", "max", "sup", "inf", "lim", "arg", "det", "Pr", "dim", "ker",
    "log", "ln", "exp", "sin", "cos", "tan", "sec", "csc", "cot",
    "sinh", "cosh", "tanh", "arcsin", "arccos", "arctan",
    "clip", "Var", "Cov", "Corr", "logit", "sgn", "sign", "tr", "diag", "rank",
}
_LIM_FUNCS = {"min", "max", "sup", "inf", "lim", "argmax", "argmin"}
_ACCENTS = {
    "bar": "\u0304", "hat": "\u0302", "widehat": "\u0302",
    "tilde": "\u0303", "widetilde": "\u0303",
    "vec": "\u20d7", "overrightarrow": "\u20d7",
    "dot": "\u0307", "ddot": "\u0308",
}
_BB = {
    "A": "𝔸", "B": "𝔹", "C": "ℂ", "D": "𝔻", "E": "𝔼", "F": "𝔽", "G": "𝔾",
    "H": "ℍ", "I": "𝕀", "J": "𝕁", "K": "𝕂", "L": "𝕃", "M": "𝕄", "N": "ℕ",
    "O": "𝕆", "P": "ℙ", "Q": "ℚ", "R": "ℝ", "S": "𝕊", "T": "𝕋", "U": "𝕌",
    "V": "𝕍", "W": "𝕎", "X": "𝕏", "Y": "𝕐", "Z": "ℤ", "1": "𝟙",
}
_CAL = {
    "A": "𝒜", "B": "ℬ", "C": "𝒞", "D": "𝒟", "E": "ℰ", "F": "ℱ", "G": "𝒢",
    "H": "ℋ", "I": "ℐ", "J": "𝒥", "K": "𝒦", "L": "ℒ", "M": "ℳ", "N": "𝒩",
    "O": "𝒪", "P": "𝒫", "Q": "𝒬", "R": "ℛ", "S": "𝒮", "T": "𝒯", "U": "𝒰",
    "V": "𝒱", "W": "𝒲", "X": "𝒳", "Y": "𝒴", "Z": "𝒵",
}
_SIZE_PREFIXES = {
    "left", "right", "bigl", "bigr", "Bigl", "Bigr",
    "biggl", "biggr", "Biggl", "Biggr", "big", "Big", "bigg", "Bigg",
}
_DELIM_TOKENS = {
    "(": "(", ")": ")", "[": "[", "]": "]", "|": "|", ".": "",
    r"\{": "{", r"\}": "}", r"\|": "‖",
    r"\lfloor": "⌊", r"\rfloor": "⌋", r"\lceil": "⌈", r"\rceil": "⌉",
    r"\langle": "⟨", r"\rangle": "⟩",
}
_NARY_STOP_CMDS = {
    "le", "leq", "ge", "geq", "ne", "neq", "approx", "equiv", "sim", "simeq", "propto",
    "iff", "Longleftrightarrow", "implies", "Rightarrow", "Leftarrow", "leftrightarrow",
    "to", "rightarrow", "leftarrow", "quad", "qquad",
}
# Domain-agnostic universal mathematical/logical upright words
_UNIVERSAL_UPRIGHT_WORDS = {
    "if", "for", "all", "and", "or", "not", "else", "otherwise", "where", "with",
    "NaN", "df", "std", "mean", "median", "const", "mod",
    "TP", "FP", "TN", "FN",
}


def _clean_text_arg(raw_txt: str) -> str:
    t = raw_txt
    t = re.sub(r"\\enquote\{((?:[^{}]|\{[^{}]*\})*)\}", r'"\1"', t)
    t = t.replace(r"\textunderscore{}", "_").replace(r"\textunderscore", "_")
    t = t.replace(r"\_", "_").replace(r"\%", "%").replace(r"\&", "&").replace(r"\#", "#")
    t = t.replace(r"\{", "{").replace(r"\}", "}").replace(r"\ ", " ").replace(r"\,", " ")
    t = re.sub(r"(?<!^)(?<!\s)~|~(?!$)(?!\s)", "\u00a0", t)
    t = t.replace("---", "—").replace("--", "–").replace(r"\-", "")
    t = re.sub(r"\\(?:textbf|textit|textrm|mathrm|mathbf|emph|code|texttt)\{([^{}]*)\}", r"\1", t)
    return t.replace("{", "").replace("}", "")


def _find_matching_env_end(s: str, env_name: str, search_start: int) -> int:
    open_tag = f"\\begin{{{env_name}}}"
    close_tag = f"\\end{{{env_name}}}"
    depth = 1
    pos = search_start
    n = len(s)
    while pos < n and depth > 0:
        next_open = s.find(open_tag, pos)
        next_close = s.find(close_tag, pos)
        if next_close == -1:
            return -1
        if next_open != -1 and next_open < next_close:
            depth += 1
            pos = next_open + len(open_tag)
        else:
            depth -= 1
            if depth == 0:
                return next_close
            pos = next_close + len(close_tag)
    return -1


def _split_top_level(s: str, sep: str) -> List[str]:
    # Split on `\\` or `&` strictly outside nested braces and inner \begin{...}...\end{...} blocks
    parts: List[str] = []
    buf: List[str] = []
    i = 0
    n = len(s)
    bdepth = 0
    edepth = 0
    while i < n:
        if s.startswith(r"\begin{", i):
            edepth += 1
            buf.append(r"\begin{")
            i += 7
            continue
        if s.startswith(r"\end{", i):
            edepth = max(0, edepth - 1)
            buf.append(r"\end{")
            i += 5
            continue
        if s[i] == "{" and (i == 0 or s[i - 1] != "\\"):
            bdepth += 1
            buf.append("{")
            i += 1
            continue
        if s[i] == "}" and (i == 0 or s[i - 1] != "\\"):
            bdepth = max(0, bdepth - 1)
            buf.append("}")
            i += 1
            continue
        if bdepth == 0 and edepth == 0:
            if sep == r"\\" and s.startswith(r"\\", i):
                parts.append("".join(buf))
                buf = []
                i += 2
                if i < n and s[i] == "*":
                    i += 1
                while i < n and s[i].isspace():
                    i += 1
                if i < n and s[i] == "[":
                    end_sq = s.find("]", i)
                    if end_sq != -1:
                        i = end_sq + 1
                continue
            if sep == "&" and s[i] == "&" and (i == 0 or s[i - 1] != "\\"):
                parts.append("".join(buf))
                buf = []
                i += 1
                continue
        buf.append(s[i])
        i += 1
    parts.append("".join(buf))
    return parts


def _read_delim_token(s: str, pos: int) -> Tuple[str, int]:
    n = len(s)
    while pos < n and s[pos].isspace():
        pos += 1
    if pos >= n:
        return "", pos
    if s[pos] == "\\":
        if pos + 1 < n and s[pos + 1] in "{}|":
            tok = s[pos : pos + 2]
            return _DELIM_TOKENS.get(tok, tok[1]), pos + 2
        m = re.match(r"\\[a-zA-Z]+", s[pos:])
        if m:
            tok = m.group(0)
            return _DELIM_TOKENS.get(tok, ""), pos + len(tok)
    ch = s[pos]
    return _DELIM_TOKENS.get(ch, ch), pos + 1


def _find_matching_right(s: str, start_pos: int) -> Tuple[Optional[str], str, int]:
    i = start_pos
    n = len(s)
    depth = 1
    while i < n:
        if s.startswith(r"\left", i) and (i + 5 >= n or not s[i + 5].isalpha()):
            depth += 1
            i += 5
            continue
        if s.startswith(r"\right", i) and (i + 6 >= n or not s[i + 6].isalpha()):
            depth -= 1
            if depth == 0:
                end_d, after_pos = _read_delim_token(s, i + 6)
                return s[start_pos:i], end_d, after_pos
            i += 6
            continue
        i += 1
    return None, "", start_pos


def _find_matching_cmd_pair(s: str, start_pos: int, open_cmd: str, close_cmd: str) -> Tuple[Optional[str], int]:
    i = start_pos
    n = len(s)
    depth = 1
    olen, clen = len(open_cmd), len(close_cmd)
    while i < n:
        if s.startswith(open_cmd, i) and (i + olen >= n or not s[i + olen].isalpha()):
            depth += 1
            i += olen
            continue
        if s.startswith(close_cmd, i) and (i + clen >= n or not s[i + clen].isalpha()):
            depth -= 1
            if depth == 0:
                return s[start_pos:i], i + clen
            i += clen
            continue
        i += 1
    return None, start_pos


def _read_script_arg(s: str, pos: int):
    n = len(s)
    while pos < n and s[pos].isspace():
        pos += 1
    if pos >= n:
        return [], pos
    if s[pos] == "{":
        inner, next_pos = extract_balanced_arg(s, pos)
        if inner is not None:
            return parse_latex_omml_nodes(inner), next_pos
    if s[pos] == "\\":
        m = re.match(r"\\[a-zA-Z]+", s[pos:])
        if m:
            cmd_tok = m.group(0)
            return parse_latex_omml_nodes(cmd_tok), pos + len(cmd_tok)
    ch = s[pos]
    upright = ch.isdigit() or ch in "+-−*†‡§′"
    if ch == "-":
        ch = "−"
    return [_om_run(ch, upright=upright)], pos + 1


def _extract_nary_body(s: str, pos: int) -> Tuple[str, int]:
    n = len(s)
    while pos < n and s[pos].isspace():
        pos += 1
    start = pos
    j = pos
    bdepth = pdepth = sdepth = ldepth = edepth = 0

    while j < n:
        if s.startswith(r"\begin{", j):
            edepth += 1
            j += 7
            continue
        if s.startswith(r"\end{", j):
            if edepth == 0:
                break
            edepth -= 1
            j += 5
            continue
        if s.startswith(r"\left", j) and (j + 5 >= n or not s[j + 5].isalpha()):
            _, j = _read_delim_token(s, j + 5)
            ldepth += 1
            continue
        if s.startswith(r"\right", j) and (j + 6 >= n or not s[j + 6].isalpha()):
            if ldepth == 0:
                break
            _, j = _read_delim_token(s, j + 6)
            ldepth -= 1
            continue

        ch = s[j]
        at_top = (bdepth == 0 and pdepth == 0 and sdepth == 0 and ldepth == 0 and edepth == 0)

        if ch == "\\":
            if j + 1 >= n:
                j += 1
                break
            if s[j + 1] == "\\":
                if at_top:
                    break
                j += 2
                continue
            if not s[j + 1].isalpha():
                j += 2
                continue
            m_cmd = re.match(r"\\([a-zA-Z]+)", s[j:])
            if m_cmd:
                cmd_name = m_cmd.group(1)
                if at_top:
                    if cmd_name in _NARY_STOP_CMDS:
                        break
                    if cmd_name in ("pm", "mp") and s[start:j].strip():
                        break
                j += len(cmd_name) + 1
                continue
            j += 1
            continue

        if ch == "{":
            bdepth += 1
        elif ch == "}":
            if bdepth == 0:
                break
            bdepth -= 1
        elif ch == "(":
            pdepth += 1
        elif ch == ")":
            if pdepth == 0:
                break
            pdepth -= 1
        elif ch == "[":
            sdepth += 1
        elif ch == "]":
            if sdepth == 0:
                break
            sdepth -= 1
        elif at_top:
            if ch in ("=", ",", ";", "<", ">", "&"):
                break
            if ch in ("+", "-") and s[start:j].strip():
                break
        j += 1

    return s[start:j].strip(), j


def _parse_aligned_line(line: str, bold_ctx: bool = False, use_align: bool = True):
    """Parse a single line of an align/aligned/split/gather block, inserting `<m:aln/>` at `&` points."""
    if not use_align or "&" not in line:
        return parse_latex_omml_nodes(line, bold_ctx=bold_ctx)
    cols = _split_top_level(line, "&")
    rnodes = []
    for ci, col in enumerate(cols):
        col_s = col.strip()
        cnodes = parse_latex_omml_nodes(col_s, bold_ctx=bold_ctx)
        if ci > 0:
            if ci > 1 and ci % 2 == 0:
                rnodes.append(_om_run("\u2003", upright=True))
            cnodes = _mark_first_run_aligned(cnodes)
        rnodes.extend(cnodes)
    return rnodes


def _parse_array_col_aligns(spec: str) -> List[str]:
    aligns: List[str] = []
    for ch in spec:
        if ch == "l":
            aligns.append("left")
        elif ch == "r":
            aligns.append("right")
        elif ch == "c":
            aligns.append("center")
    return aligns


def parse_latex_omml_nodes(s: str, bold_ctx: bool = False):
    """Recursive-descent LaTeX math -> list of native OOXML OMML XML elements."""
    nodes = []
    i = 0
    n = len(s)
    expect_unary = True

    while i < n:
        c = s[i]
        if c.isspace():
            i += 1
            continue

        # Nested environments: matrices, arrays, cases, aligned, gathered, split
        if s.startswith(r"\begin{", i):
            m_env = re.match(r"\\begin\{([a-zA-Z]+\*?)\}", s[i:])
            if m_env:
                env_name = m_env.group(1)
                body_start = i + m_env.end()
                end_pos = _find_matching_env_end(s, env_name, body_start)
                if end_pos != -1:
                    raw_body = s[body_start:end_pos].strip()
                    after_end = end_pos + len(f"\\end{{{env_name}}}")

                    if env_name == "cases":
                        branches = [b.strip() for b in _split_top_level(raw_body, r"\\") if b.strip()]
                        row_lists = []
                        for br in branches:
                            cols = _split_top_level(br, "&")
                            rnodes = []
                            for ci, col in enumerate(cols):
                                if ci > 0:
                                    rnodes.append(_om_run("\u2003", upright=True))
                                rnodes.extend(parse_latex_omml_nodes(col.strip(), bold_ctx=bold_ctx))
                            if rnodes:
                                row_lists.append(rnodes)
                        if row_lists:
                            nodes.append(_om_delim([_om_eq_arr(row_lists)], "{", ""))
                        i = after_end
                        expect_unary = False
                        continue

                    if env_name in _MATRIX_DELIMS:
                        col_aligns: Optional[List[str]] = None
                        mat_body = raw_body
                        if env_name == "array":
                            pos_a = 0
                            while pos_a < len(mat_body) and mat_body[pos_a].isspace():
                                pos_a += 1
                            if pos_a < len(mat_body) and mat_body[pos_a] == "[":
                                _, pos_a = extract_balanced_arg(mat_body, pos_a, "[", "]")
                                while pos_a < len(mat_body) and mat_body[pos_a].isspace():
                                    pos_a += 1
                            if pos_a < len(mat_body) and mat_body[pos_a] == "{":
                                spec, pos_a = extract_balanced_arg(mat_body, pos_a, "{", "}")
                                if spec is not None:
                                    col_aligns = _parse_array_col_aligns(spec)
                                    mat_body = mat_body[pos_a:].strip()
                        raw_rows = [r.strip() for r in _split_top_level(mat_body, r"\\") if r.strip()]
                        row_cell_nodes: List[List[list]] = []
                        for r_str in raw_rows:
                            r_clean = re.sub(r"\\hline(?![a-zA-Z])", "", r_str).strip()
                            if not r_clean:
                                continue
                            cells = _split_top_level(r_clean, "&")
                            row_cell_nodes.append([parse_latex_omml_nodes(cell.strip(), bold_ctx=bold_ctx) for cell in cells])
                        if row_cell_nodes:
                            mat_el = _om_matrix(row_cell_nodes, col_aligns=col_aligns)
                            beg_d, end_d = _MATRIX_DELIMS[env_name]
                            if beg_d or end_d:
                                nodes.append(_om_delim([mat_el], beg_d, end_d))
                            else:
                                nodes.append(mat_el)
                        i = after_end
                        expect_unary = False
                        continue

                    if env_name in ("aligned", "gathered", "split", "align", "align*", "gather", "gather*"):
                        use_aln = env_name not in ("gathered", "gather", "gather*")
                        lines = [ln.strip() for ln in _split_top_level(raw_body, r"\\") if ln.strip()]
                        row_lists = [_parse_aligned_line(ln, bold_ctx=bold_ctx, use_align=use_aln) for ln in lines]
                        row_lists = [rl for rl in row_lists if rl]
                        if row_lists:
                            nodes.append(_om_eq_arr(row_lists))
                        i = after_end
                        expect_unary = False
                        continue

        # Subscripts & superscripts
        if c in ("_", "^"):
            sub_nodes = None
            sup_nodes = None
            while i < n and s[i] in ("_", "^"):
                kind = s[i]
                i += 1
                arg_nodes, i = _read_script_arg(s, i)
                if kind == "_":
                    sub_nodes = arg_nodes
                else:
                    sup_nodes = arg_nodes
                while i < n and s[i].isspace():
                    i += 1
            base = nodes.pop() if nodes else _om_run(" ", upright=True)
            if sub_nodes is not None and sup_nodes is not None:
                nodes.append(_om_subsup(base, sub_nodes, sup_nodes))
            elif sub_nodes is not None:
                nodes.append(_om_sub(base, sub_nodes))
            elif sup_nodes is not None:
                nodes.append(_om_sup(base, sup_nodes))
            expect_unary = False
            continue

        if c == "{":
            inner, end_pos = extract_balanced_arg(s, i)
            if inner is not None:
                inner_nodes = parse_latex_omml_nodes(inner, bold_ctx=bold_ctx)
                look = end_pos
                while look < n and s[look].isspace():
                    look += 1
                if look < n and s[look] in ("_", "^") and len(inner_nodes) > 1:
                    nodes.append(_om_as_e(inner_nodes))
                else:
                    nodes.extend(inner_nodes)
                i = end_pos
                expect_unary = False
                continue
            i += 1
            continue

        if c == "&":
            if i + 1 < n and s[i + 1] == "&":
                nodes.append(_om_run("\u2003", upright=True))
                i += 2
            else:
                i += 1
            expect_unary = True
            continue

        if c == "\\":
            if i + 1 >= n:
                break
            nxt = s[i + 1]
            if nxt == "!":
                i += 2
                continue
            if nxt in (",", ";", ":", " "):
                nodes.append(_om_run(" ", upright=True))
                i += 2
                continue
            if nxt in ("%", "_", "&", "#", "{", "}", "|"):
                sym_ch = "‖" if nxt == "|" else nxt
                nodes.append(_om_run(sym_ch, upright=True, bold=bold_ctx))
                i += 2
                expect_unary = nxt in ("{", "|")
                continue
            if nxt == "-":
                i += 2
                continue
            if nxt == "\\":
                i += 2
                if i < n and s[i] == "[":
                    end_sq = s.find("]", i)
                    if end_sq != -1:
                        i = end_sq + 1
                expect_unary = True
                continue

            m_cmd = re.match(r"\\([a-zA-Z]+)", s[i:])
            if not m_cmd:
                i += 1
                continue
            cmd = m_cmd.group(1)
            i += len(cmd) + 1

            if cmd == "left":
                beg_d, after_beg = _read_delim_token(s, i)
                inner, end_d, after_end = _find_matching_right(s, after_beg)
                if inner is not None:
                    nodes.append(_om_delim(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx), beg_d, end_d))
                    i = after_end
                    expect_unary = False
                else:
                    if beg_d:
                        nodes.append(_om_run(beg_d, upright=True))
                    i = after_beg
                    expect_unary = True
                continue

            if cmd in _SIZE_PREFIXES:
                continue

            if cmd == "lfloor":
                inner, after_end = _find_matching_cmd_pair(s, i, r"\lfloor", r"\rfloor")
                if inner is not None:
                    nodes.append(_om_delim(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx), "⌊", "⌋"))
                    i = after_end
                    expect_unary = False
                    continue
                nodes.append(_om_run("⌊", upright=True))
                expect_unary = True
                continue
            if cmd == "lceil":
                inner, after_end = _find_matching_cmd_pair(s, i, r"\lceil", r"\rceil")
                if inner is not None:
                    nodes.append(_om_delim(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx), "⌈", "⌉"))
                    i = after_end
                    expect_unary = False
                    continue
                nodes.append(_om_run("⌈", upright=True))
                expect_unary = True
                continue

            if cmd in ("frac", "dfrac", "tfrac", "binom"):
                while i < n and s[i].isspace():
                    i += 1
                a1, i2 = extract_balanced_arg(s, i)
                if a1 is not None:
                    i = i2
                    while i < n and s[i].isspace():
                        i += 1
                    a2, i3 = extract_balanced_arg(s, i)
                    if a2 is not None:
                        i = i3
                        n1 = parse_latex_omml_nodes(a1, bold_ctx=bold_ctx)
                        n2 = parse_latex_omml_nodes(a2, bold_ctx=bold_ctx)
                        if cmd == "binom":
                            nodes.append(_om_delim([_om_frac(n1, n2, no_bar=True)], "(", ")"))
                        else:
                            nodes.append(_om_frac(n1, n2, no_bar=False))
                        expect_unary = False
                        continue
                continue

            if cmd == "sqrt":
                while i < n and s[i].isspace():
                    i += 1
                deg_nodes = None
                if i < n and s[i] == "[":
                    deg_inner, after_sq = extract_balanced_arg(s, i, "[", "]")
                    if deg_inner is not None:
                        deg_nodes = parse_latex_omml_nodes(deg_inner, bold_ctx=bold_ctx)
                        i = after_sq
                        while i < n and s[i].isspace():
                            i += 1
                body_arg, i2 = extract_balanced_arg(s, i)
                if body_arg is not None:
                    i = i2
                    nodes.append(_om_rad(parse_latex_omml_nodes(body_arg, bold_ctx=bold_ctx), deg_nodes))
                    expect_unary = False
                continue

            if cmd in ("overset", "underset"):
                while i < n and s[i].isspace():
                    i += 1
                lbl_arg, i2 = extract_balanced_arg(s, i)
                if lbl_arg is not None:
                    i = i2
                    while i < n and s[i].isspace():
                        i += 1
                    base_arg, i3 = extract_balanced_arg(s, i)
                    if base_arg is not None:
                        i = i3
                        lbl_nodes = parse_latex_omml_nodes(lbl_arg, bold_ctx=bold_ctx)
                        base_nodes = parse_latex_omml_nodes(base_arg, bold_ctx=bold_ctx)
                        if cmd == "overset":
                            nodes.append(_om_lim_upp(base_nodes, lbl_nodes))
                        else:
                            nodes.append(_om_lim_low(base_nodes, lbl_nodes))
                        expect_unary = False
                        continue
                continue

            if cmd in ("underbrace", "overbrace"):
                while i < n and s[i].isspace():
                    i += 1
                body_arg, i2 = extract_balanced_arg(s, i)
                if body_arg is not None:
                    i = i2
                    body_nodes = parse_latex_omml_nodes(body_arg, bold_ctx=bold_ctx)
                    if cmd == "underbrace":
                        grp = _om_group_chr(body_nodes, chr_val="\u23df", pos="bot", vert_jc="top")
                        look = i
                        while look < n and s[look].isspace():
                            look += 1
                        if look < n and s[look] == "_":
                            lbl_nodes, i = _read_script_arg(s, look + 1)
                            nodes.append(_om_lim_low(grp, lbl_nodes))
                        else:
                            nodes.append(grp)
                    else:
                        grp = _om_group_chr(body_nodes, chr_val="\u23de", pos="top", vert_jc="bot")
                        look = i
                        while look < n and s[look].isspace():
                            look += 1
                        if look < n and s[look] == "^":
                            lbl_nodes, i = _read_script_arg(s, look + 1)
                            nodes.append(_om_lim_upp(grp, lbl_nodes))
                        else:
                            nodes.append(grp)
                    expect_unary = False
                continue

            if cmd in _NARY_OPS:
                sym, default_lim_loc = _NARY_OPS[cmd]
                lim_loc = default_lim_loc
                sub_n = sup_n = None
                while True:
                    while i < n and s[i].isspace():
                        i += 1
                    if s.startswith(r"\limits", i) and (i + 7 >= n or not s[i + 7].isalpha()):
                        lim_loc = "undOvr"
                        i += 7
                        continue
                    if s.startswith(r"\nolimits", i) and (i + 9 >= n or not s[i + 9].isalpha()):
                        lim_loc = "subSup"
                        i += 9
                        continue
                    if i < n and s[i] in ("_", "^"):
                        kind = s[i]
                        i += 1
                        arg_n, i = _read_script_arg(s, i)
                        if kind == "_":
                            sub_n = arg_n
                        else:
                            sup_n = arg_n
                    else:
                        break
                body_str, next_i = _extract_nary_body(s, i)
                if body_str:
                    body_nodes = parse_latex_omml_nodes(body_str, bold_ctx=bold_ctx)
                    i = next_i
                else:
                    body_nodes = [_om_run(" ", upright=True)]
                nodes.append(_om_nary(sym, sub_n, sup_n, body_nodes or [_om_run(" ", upright=True)], lim_loc=lim_loc))
                expect_unary = False
                continue

            if cmd == "substack":
                while i < n and s[i].isspace():
                    i += 1
                inner, i2 = extract_balanced_arg(s, i)
                if inner is not None:
                    i = i2
                    sub_lines = [ln.strip() for ln in _split_top_level(inner, r"\\") if ln.strip()]
                    if len(sub_lines) > 1:
                        nodes.append(_om_eq_arr([parse_latex_omml_nodes(ln, bold_ctx=bold_ctx) for ln in sub_lines]))
                    elif sub_lines:
                        nodes.extend(parse_latex_omml_nodes(sub_lines[0], bold_ctx=bold_ctx))
                expect_unary = False
                continue

            if cmd in ("text", "mathrm", "textrm", "operatorname", "mbox"):
                is_op_limits = False
                if cmd == "operatorname" and i < n and s[i] == "*":
                    is_op_limits = True
                    i += 1
                while i < n and s[i].isspace():
                    i += 1
                inner, i2 = extract_balanced_arg(s, i)
                if inner is not None:
                    i = i2
                    txt_clean = _clean_text_arg(inner)
                    if txt_clean:
                        op_run = _om_run(txt_clean, upright=True, bold=bold_ctx)
                        if is_op_limits:
                            look = i
                            while look < n and s[look].isspace():
                                look += 1
                            if look < n and s[look] == "_":
                                lim_nodes, i = _read_script_arg(s, look + 1)
                                nodes.append(_om_lim_low(op_run, lim_nodes))
                                expect_unary = False
                                continue
                        nodes.append(op_run)
                expect_unary = False
                continue

            if cmd in ("mathbf", "textbf", "bm", "boldsymbol"):
                while i < n and s[i].isspace():
                    i += 1
                inner, i2 = extract_balanced_arg(s, i)
                if inner is not None:
                    i = i2
                    nodes.extend(parse_latex_omml_nodes(inner, bold_ctx=True))
                expect_unary = False
                continue

            if cmd in ("mathit", "mathbin", "mathrel", "mathord"):
                while i < n and s[i].isspace():
                    i += 1
                inner, i2 = extract_balanced_arg(s, i)
                if inner is not None:
                    i = i2
                    nodes.extend(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx))
                expect_unary = cmd in ("mathbin", "mathrel")
                continue

            if cmd in ("mathbb", "mathcal"):
                while i < n and s[i].isspace():
                    i += 1
                inner, i2 = extract_balanced_arg(s, i)
                if inner is not None:
                    i = i2
                    tbl_m = _BB if cmd == "mathbb" else _CAL
                    mapped = "".join(tbl_m.get(ch, ch) for ch in inner.strip())
                    nodes.append(_om_run(mapped, upright=True, bold=bold_ctx))
                expect_unary = False
                continue

            if cmd == "overline":
                while i < n and s[i].isspace():
                    i += 1
                inner, i2 = extract_balanced_arg(s, i)
                if inner is not None:
                    i = i2
                    nodes.append(_om_bar_top(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx)))
                expect_unary = False
                continue

            if cmd == "underline":
                while i < n and s[i].isspace():
                    i += 1
                inner, i2 = extract_balanced_arg(s, i)
                if inner is not None:
                    i = i2
                    nodes.append(_om_bar_bot(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx)))
                expect_unary = False
                continue

            if cmd in _ACCENTS:
                while i < n and s[i].isspace():
                    i += 1
                inner, i2 = extract_balanced_arg(s, i)
                if inner is not None:
                    i = i2
                    nodes.append(_om_acc(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx), _ACCENTS[cmd]))
                expect_unary = False
                continue

            if cmd in _FUNCS or cmd in _LIM_FUNCS:
                fn_run = _om_run(cmd, upright=True, bold=bold_ctx)
                if cmd in _LIM_FUNCS:
                    look = i
                    while look < n and s[look].isspace():
                        look += 1
                    if look < n and s[look] == "_":
                        lim_nodes, i = _read_script_arg(s, look + 1)
                        nodes.append(_om_lim_low(fn_run, lim_nodes))
                        expect_unary = False
                        continue
                nodes.append(fn_run)
                expect_unary = False
                continue

            if cmd in _GREEK_LOWER:
                nodes.append(_om_run(_GREEK_LOWER[cmd], upright=False, bold=bold_ctx))
                expect_unary = False
                continue
            if cmd in _GREEK_UPPER:
                nodes.append(_om_run(_GREEK_UPPER[cmd], upright=True, bold=bold_ctx))
                expect_unary = False
                continue
            if cmd in _BINARY_REL_OPS:
                nodes.append(_om_run(_BINARY_REL_OPS[cmd], upright=True, bold=bold_ctx))
                expect_unary = True
                continue
            if cmd in _UNARY_OR_ORD_SYMBOLS:
                nodes.append(_om_run(_UNARY_OR_ORD_SYMBOLS[cmd], upright=True, bold=bold_ctx))
                expect_unary = cmd in ("neg", "lnot", "forall", "exists", "langle", "lfloor", "lceil", "quad", "qquad")
                continue
            if cmd in ("color", "pagecolor"):
                while i < n and s[i].isspace():
                    i += 1
                if i < n and s[i] == "[":
                    _, i = extract_balanced_arg(s, i, "[", "]")
                    while i < n and s[i].isspace():
                        i += 1
                if i < n and s[i] == "{":
                    _, i = extract_balanced_arg(s, i)
                continue

            if cmd in ("textcolor", "colorbox"):
                while i < n and s[i].isspace():
                    i += 1
                if i < n and s[i] == "[":
                    _, i = extract_balanced_arg(s, i, "[", "]")
                    while i < n and s[i].isspace():
                        i += 1
                if i < n and s[i] == "{":
                    _, i = extract_balanced_arg(s, i)
                while i < n and s[i].isspace():
                    i += 1
                inner, i2 = extract_balanced_arg(s, i)
                if inner is not None:
                    i = i2
                    nodes.extend(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx))
                expect_unary = False
                continue

            if cmd == "fcolorbox":
                while i < n and s[i].isspace():
                    i += 1
                if i < n and s[i] == "[":
                    _, i = extract_balanced_arg(s, i, "[", "]")
                for _ in range(2):
                    while i < n and s[i].isspace():
                        i += 1
                    if i < n and s[i] == "{":
                        _, i = extract_balanced_arg(s, i)
                while i < n and s[i].isspace():
                    i += 1
                inner, i2 = extract_balanced_arg(s, i)
                if inner is not None:
                    i = i2
                    nodes.extend(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx))
                expect_unary = False
                continue

            if cmd in ("displaystyle", "textstyle", "scriptstyle", "scriptscriptstyle", "nonumber", "notag", "limits", "nolimits", "relax"):
                continue

            nodes.append(_om_run(cmd, upright=True, bold=bold_ctx))
            expect_unary = False
            continue

        if c.isdigit():
            j = i
            while j < n and (
                s[j].isdigit()
                or (s[j] == "." and j + 1 < n and s[j + 1].isdigit())
                or (
                    s[j] == ","
                    and j + 3 < n
                    and s[j + 1 : j + 4].isdigit()
                    and (j + 4 >= n or not s[j + 4].isdigit())
                )
            ):
                j += 1
            nodes.append(_om_run(s[i:j], upright=True, bold=bold_ctx))
            i = j
            expect_unary = False
            continue

        if c.isalpha():
            j = i
            while j < n and s[j].isalpha():
                j += 1
            word = s[i:j]
            is_upright = (
                word in _UNIVERSAL_UPRIGHT_WORDS
                or word in _FUNCS
                or (len(word) >= 3 and word.isupper())
            )
            nodes.append(_om_run(word, upright=is_upright, bold=bold_ctx))
            i = j
            expect_unary = False
            continue

        if c in ("=", "<", ">"):
            nodes.append(_om_run(f" {c} ", upright=True, bold=bold_ctx))
            i += 1
            expect_unary = True
            continue
        if c == "+":
            nodes.append(_om_run("+" if expect_unary else " + ", upright=True, bold=bold_ctx))
            i += 1
            expect_unary = True
            continue
        if c == "-":
            nodes.append(_om_run("−" if expect_unary else " − ", upright=True, bold=bold_ctx))
            i += 1
            expect_unary = True
            continue
        if c == ",":
            nodes.append(_om_run(", ", upright=True, bold=bold_ctx))
            i += 1
            expect_unary = True
            continue
        if c == ";":
            nodes.append(_om_run("; ", upright=True, bold=bold_ctx))
            i += 1
            expect_unary = True
            continue
        if c == ":":
            nodes.append(_om_run(": ", upright=True, bold=bold_ctx))
            i += 1
            expect_unary = True
            continue
        if c in ("(", "[", "|"):
            nodes.append(_om_run(c, upright=True, bold=bold_ctx))
            i += 1
            expect_unary = True
            continue
        if c in (")", "]"):
            nodes.append(_om_run(c, upright=True, bold=bold_ctx))
            i += 1
            expect_unary = False
            continue

        if c == "~":
            nodes.append(_om_run("\u00a0", upright=True, bold=bold_ctx))
            i += 1
            continue

        nodes.append(_om_run(c, upright=True, bold=bold_ctx))
        i += 1
        expect_unary = False

    return nodes


def extract_equation_tag(eq_content: str) -> Tuple[Optional[str], bool]:
    """Extract an explicit `\\tag{...}` or `\\tag*{...}` label from a display equation block.

    Returns `(tag_text, is_starred)` where `is_starred=True` means `\\tag*{...}` (no outer parentheses).
    """
    src = str(eq_content or "")
    m = re.search(r"\\tag(\*?)\s*\{", src)
    if not m:
        return None, False
    is_starred = bool(m.group(1))
    inner, _ = extract_balanced_arg(src, m.end() - 1)
    if inner is None:
        return None, False
    cleaned = _clean_text_arg(inner).strip()
    return (cleaned if cleaned else None), is_starred


def _strip_tag_commands(eq_str: str) -> str:
    """Remove balanced `\\tag{...}` and `\\tag*{...}` commands cleanly from equation math body."""
    out = eq_str
    while True:
        m = re.search(r"\\tag\*?\s*\{", out)
        if not m:
            break
        _, end_p = extract_balanced_arg(out, m.end() - 1)
        if end_p <= m.end() - 1:
            break
        out = out[: m.start()] + out[end_p:]
    return out


def _normalize_eq_str(eq_str: str) -> str:
    s = eq_str.replace("{,}", ",").replace("{:}", ":")
    s = re.sub(r"(?<=\d)\{\.\}(?=\d)", ".", s)
    s = re.sub(r"\\(?:dfrac|tfrac)(?![a-zA-Z])", r"\\frac", s)
    return s.strip()


def latex_subequations_to_omml_rows(
    eq_content: str,
    base_num: Optional[str] = None,
    label_map: Optional[Dict[str, str]] = None,
) -> List[Tuple[etree._Element, Optional[str], List[str]]]:
    """Convert a `\\begin{subequations}...\\end{subequations}` block into per-line
    `(oMathPara, sub_eq_number, line_labels)` tuples with `(X.Ya)`, `(X.Yb)` numbering.
    """
    label_map = label_map or {}
    raw = str(eq_content or "").strip()
    if not raw:
        return []

    m_sub = re.match(r"^\s*\\begin\{subequations\}(.*)\\end\{subequations\}\s*$", raw, re.DOTALL)
    inner = m_sub.group(1).strip() if m_sub else raw

    # Extract optional parent label right after \begin{subequations}
    parent_labels: List[str] = []
    while True:
        lm = re.match(r"^\s*\\label\{([^}]+)\}", inner)
        if not lm:
            break
        parent_labels.append(lm.group(1).strip())
        inner = inner[lm.end() :].strip()

    # Collect raw equation entries (either multiple inner equation/align blocks or split lines)
    raw_entries: List[Tuple[str, bool]] = []  # (raw_line, is_starred_env)
    inner_env_pat = re.compile(r"\\begin\{(equation\*?|align\*?|gather\*?|displaymath)\}")
    pos = 0
    n = len(inner)
    found_inner_env = False
    while pos < n:
        em = inner_env_pat.search(inner, pos)
        if not em:
            break
        found_inner_env = True
        env = em.group(1)
        end_p = _find_matching_env_end(inner, env, em.end())
        if end_p == -1:
            break
        env_body = inner[em.end() : end_p].strip()
        starred = env.endswith("*") or env == "displaymath"
        pos = end_p + len(f"\\end{{{env}}}")
        if env.rstrip("*") in ("align", "gather"):
            for ln in _split_top_level(env_body, r"\\"):
                if ln.strip():
                    raw_entries.append((ln.strip(), starred))
        else:
            if env_body:
                raw_entries.append((env_body, starred))

    if not found_inner_env:
        for ln in _split_top_level(inner, r"\\"):
            if ln.strip():
                raw_entries.append((ln.strip(), False))

    rows_out: List[Tuple[etree._Element, Optional[str], List[str]]] = []
    sub_idx = 0
    for idx_r, (entry_raw, is_starred) in enumerate(raw_entries):
        line_labels = [lm.group(1).strip() for lm in re.finditer(r"\\label\{([^}]+)\}", entry_raw)]
        if idx_r == 0 and parent_labels:
            line_labels = parent_labels + [lb for lb in line_labels if lb not in parent_labels]

        has_nonumber = bool(re.search(r"\\(?:nonumber|notag)(?![a-zA-Z])", entry_raw))
        tag_m = re.search(r"\\tag\{([^}]*)\}", entry_raw)

        clean_line = re.sub(r"\\label\{[^}]*\}", "", entry_raw)
        clean_line = re.sub(r"\\tag\{[^}]*\}", "", clean_line)
        clean_line = re.sub(r"\\(?:nonumber|notag)(?![a-zA-Z])", "", clean_line)
        clean_line = _normalize_eq_str(clean_line)
        if not clean_line:
            continue

        nodes = _parse_aligned_line(clean_line, use_align=("&" in clean_line))
        if not nodes:
            continue

        om = _om("oMath", *nodes)
        omp = _om("oMathPara", _om("oMathParaPr", _omval("jc", "center")), om)

        eq_num: Optional[str] = None
        if tag_m:
            eq_num = tag_m.group(1).strip()
        elif not is_starred and not has_nonumber:
            # Prefer exact label_map match for this line's own label
            own_lbls = [lb for lb in line_labels if lb not in parent_labels]
            mapped = next((label_map[lb] for lb in own_lbls if lb in label_map), None)
            if mapped:
                eq_num = mapped
            elif base_num:
                eq_num = f"{base_num}{chr(ord('a') + sub_idx)}"
            sub_idx += 1

        rows_out.append((omp, eq_num, line_labels))

    return rows_out


def latex_equation_to_omml_paras(eq_content: str):
    """Convert any LaTeX display equation block into native Word `<m:oMathPara>` elements.

    Multi-line `align`/`aligned`/`gather`/`gathered`/`split` blocks emit a single unified
    `<m:oMathPara>` containing `<m:eqArr>` (with `<m:aln/>` alignment points for `align`/`split`).
    """
    eq_str = str(eq_content or "").strip()
    if not eq_str:
        return []

    eq_str = re.sub(r"\\label\{[^}]*\}", "", eq_str)
    eq_str = _strip_tag_commands(eq_str)
    eq_str = re.sub(r"\\(?:nonumber|notag)(?![a-zA-Z])", "", eq_str)

    env_outer = re.compile(
        r"^\s*\\begin\{(subequations|equation\*?|align\*?|aligned|gather\*?|gathered|multline\*?|flalign\*?|eqnarray\*?|alignat\*?|split|displaymath)\}(.*)\\end\{\1\}\s*$",
        re.DOTALL,
    )
    outer_envs: List[str] = []
    for _ in range(5):
        eq_str = eq_str.strip()
        if eq_str.startswith(r"\[") and eq_str.endswith(r"\]"):
            eq_str = eq_str[2:-2].strip()
            continue
        if eq_str.startswith("$$") and eq_str.endswith("$$"):
            eq_str = eq_str[2:-2].strip()
            continue
        m_env = env_outer.match(eq_str)
        if m_env:
            env_nm = m_env.group(1)
            outer_envs.append(env_nm)
            eq_str = m_env.group(2).strip()
            # alignat{N} starts with a required column-count brace arg
            if env_nm.rstrip("*") == "alignat" and eq_str.startswith("{"):
                _, after_n = extract_balanced_arg(eq_str, 0)
                eq_str = eq_str[after_n:].strip()
            continue
        break

    eq_str = _normalize_eq_str(eq_str)
    if not eq_str:
        return []

    raw_lines = [ln.strip() for ln in _split_top_level(eq_str, r"\\") if ln.strip()]
    if not raw_lines:
        raw_lines = [eq_str]

    use_align = any(e.rstrip("*") in ("align", "aligned", "flalign", "eqnarray", "alignat", "split") for e in outer_envs) or any("&" in ln for ln in raw_lines)

    # Multi-line align/aligned/gather/gathered/split -> single unified <m:eqArr> inside <m:oMathPara>
    if len(raw_lines) > 1:
        row_node_lists = []
        for line in raw_lines:
            rnodes = _parse_aligned_line(line, use_align=use_align)
            if rnodes:
                row_node_lists.append(rnodes)
        if not row_node_lists:
            return []
        om = _om("oMath", _om_eq_arr(row_node_lists))
        omp = _om("oMathPara", _om("oMathParaPr", _omval("jc", "center")), om)
        return [omp]

    # Single-line equation
    nodes = parse_latex_omml_nodes(raw_lines[0])
    if not nodes:
        return []
    om = _om("oMath", *nodes)
    omp = _om("oMathPara", _om("oMathParaPr", _omval("jc", "center")), om)
    return [omp]
