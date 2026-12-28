r"""
Multi-Writer — TeXAtelier & CodexPage: Bidirectional OMML Math Converter
==============================================================================
Module:       multiwriter.docx_engine.omml_converter
Layer:        Dual-Engine Compiler — LaTeX <-> ISO/IEC 29500 OMML Math
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`re`); `lxml.etree`; `multiwriter.parser.bib_resolver`

Purpose:
    Provides bidirectional translation between LaTeX display/inline math
    (`equation`, `align`, `aligned`, `gather`, `split`, `cases`, `subequations`,
    matrices, operators) and native editable ISO/IEC 29500 OOXML Math
    (`<m:oMathPara>`, `<m:oMath>`, `<m:eqArr>`, `<m:m>`) styled in Cambria Math,
    including full reverse OMML-to-LaTeX round-trip (`omml_to_latex`,
    `omml_eqarr_rows_to_latex`).

Security & Rootless Invariants:
    - Tracks brace (`bdepth`), environment (`edepth`), and delimiter (`ldepth`)
      nesting when splitting `<m:eqArr>` rows so nested matrices never split
      outer equations; reverse XML parsing rejects `<!DOCTYPE`/`<!ENTITY` and
      disables `lxml` entity resolution and network access (`no_network=True`).

Key Exports:
    - `extract_math_operators`, `expand_math_operators`,
      `parse_latex_omml_nodes`, `extract_equation_tag`,
      `latex_subequations_to_omml_rows`, `latex_equation_to_omml_paras`,
      `build_display_equation_omml_plan`, `is_complex_inline_math`,
      `latex_inline_to_omml`, `latex_to_omml_xml`,
      `omml_eqarr_rows_to_latex`, `omml_to_latex`
"""

from __future__ import annotations

import re
import threading
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional, Tuple, Union
from lxml import etree

from multiwriter.parser.bib_resolver import extract_balanced_arg
from multiwriter.parser.latex_ast import _strip_xml_illegal_chars

_OMML_DEPTH_TLS = threading.local()
_MAX_OMML_DEPTH = 96
_MAX_OMML_INPUT_CHARS = 32_768
_MAX_OMML_TOKENS = 4_096
_MAX_OMML_FALLBACK_CHARS = 4_096
_CMD_RE = re.compile(r"\\([a-zA-Z]+)")
_BEGIN_ENV_RE = re.compile(r"\\begin\{([a-zA-Z]+\*?)\}")
_DELIM_CMD_RE = re.compile(r"\\[a-zA-Z]+")


def _is_escaped_at(s: str, pos: int) -> bool:
    """Return True iff `s[pos]` is preceded by an odd number of consecutive backslashes."""
    bs = 0
    k = pos - 1
    while k >= 0 and s[k] == "\\":
        bs += 1
        k -= 1
    return (bs % 2) == 1


def _alpha_lower_suffix(idx_0based: int) -> str:
    n_val = max(0, int(idx_0based)) + 1
    chars: List[str] = []
    while n_val > 0:
        n_val -= 1
        chars.append(chr(ord("a") + (n_val % 26)))
        n_val //= 26
    return "".join(reversed(chars))


def _precompute_left_right_pairs(s: str) -> Dict[int, Tuple[int, int, str, int]]:
    """Map each matched `\\left` index -> `(after_beg_delim, right_pos, end_delim, after_end)` in O(N)."""
    pairs: Dict[int, Tuple[int, int, str, int]] = {}
    if r"\left" not in s or r"\right" not in s:
        return pairs
    stack: List[Tuple[int, int]] = []
    i = 0
    n = len(s)
    while i < n:
        if s[i] == "\\":
            if s.startswith(r"\left", i) and (i + 5 >= n or not s[i + 5].isalpha()):
                _, after_beg = _read_delim_token(s, i + 5)
                stack.append((i, after_beg))
                i = max(i + 5, after_beg)
                continue
            if s.startswith(r"\right", i) and (i + 6 >= n or not s[i + 6].isalpha()):
                end_d, after_end = _read_delim_token(s, i + 6)
                if stack:
                    lp, after_beg = stack.pop()
                    pairs[lp] = (after_beg, i, end_d, after_end)
                i = max(i + 6, after_end)
                continue
        i += 1
    return pairs


def _precompute_cmd_pairs(s: str, open_cmd: str, close_cmd: str) -> Dict[int, Tuple[int, int]]:
    """Map each matched `open_cmd` index -> `(inner_end, after_close)` in O(N)."""
    pairs: Dict[int, Tuple[int, int]] = {}
    if open_cmd not in s or close_cmd not in s:
        return pairs
    stack: List[int] = []
    i = 0
    n = len(s)
    olen, clen = len(open_cmd), len(close_cmd)
    while i < n:
        if s[i] == "\\":
            if s.startswith(open_cmd, i) and (i + olen >= n or not s[i + olen].isalpha()):
                stack.append(i)
                i += olen
                continue
            if s.startswith(close_cmd, i) and (i + clen >= n or not s[i + clen].isalpha()):
                if stack:
                    op_pos = stack.pop()
                    pairs[op_pos] = (i, i + clen)
                i += clen
                continue
        i += 1
    return pairs

OMML_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_OMML_NSMAP = {"m": OMML_NS, "w": W_NS}


def _om(tag: str, *children):
    el = etree.Element(f"{{{OMML_NS}}}{tag}", nsmap=_OMML_NSMAP)
    for ch in children:
        if ch is not None:
            el.append(ch)
    return el


def _omval(tag: str, val: str):
    el = etree.Element(f"{{{OMML_NS}}}{tag}")
    el.set(f"{{{OMML_NS}}}val", _strip_xml_illegal_chars(val))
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
    safe_text = _strip_xml_illegal_chars(text)
    if not safe_text and not align_point:
        return None
    run = _om("r")
    mrpr = _om("rPr")
    # ISO/IEC 29500 CT_RPR XSD order: lit -> nor -> scr -> sty -> brk -> aln (aln MUST be last!)
    if upright:
        mrpr.append(_om("nor"))
    if bold and upright:
        mrpr.append(_omval("sty", "b"))
    elif bold:
        mrpr.append(_omval("sty", "bi"))
    elif not upright:
        mrpr.append(_omval("sty", "i"))
    if align_point:
        mrpr.append(_om("aln"))
    if len(mrpr):
        run.append(mrpr)
    run.append(_om_w_rpr(size_pt=size_pt, bold=bold))
    t = _om("t")
    if safe_text and (safe_text[0].isspace() or safe_text[-1].isspace()):
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = safe_text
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
                rpr.append(_om("aln"))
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


def _om_delim_parts(part_node_lists: List[list], beg: str = "(", end: str = ")", sep: str = "|"):
    dpr = _om(
        "dPr",
        _omval("begChr", beg),
        _omval("sepChr", sep),
        _omval("endChr", end),
        _omval("grow", "1"),
    )
    return _om("d", dpr, *[_om_as_e(part) for part in part_node_lists])


def _om_border_box(body_nodes):
    return _om("borderBox", _om("borderBoxPr"), _om_as_e(body_nodes))


def _om_spre(base, sub_nodes, sup_nodes):
    return _om(
        "sPre",
        _om("sPrePr"),
        _om("sub", *[n for n in (sub_nodes or []) if n is not None]),
        _om("sup", *[n for n in (sup_nodes or []) if n is not None]),
        _om_as_e(base),
    )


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
    # ISO/IEC 29500 CT_NaryPr XSD order: subHide MUST precede supHide
    if not sub_nodes:
        npr.append(_omval("subHide", "1"))
    if not sup_nodes:
        npr.append(_omval("supHide", "1"))
    return _om(
        "nary",
        npr,
        _om("sub", *[n for n in (sub_nodes or []) if n is not None]),
        _om("sup", *[n for n in (sup_nodes or []) if n is not None]),
        _om_as_e(body_nodes if body_nodes else []),
    )


def _om_eq_arr(row_node_lists):
    # ISO/IEC 29500 <m:eqArr>: each equation row is an independent <m:e> child
    # inside <m:eqArr> so Word renders aligned multi-line equations natively.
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
    "check": "\u030c", "breve": "\u0306",
}
_BB = {
    "A": "𝔸", "B": "𝔹", "C": "ℂ", "D": "𝔻", "E": "𝔼", "F": "𝔽", "G": "𝔾",
    "H": "ℍ", "I": "𝕀", "J": "𝕁", "K": "𝕂", "L": "𝕃", "M": "𝕄", "N": "ℕ",
    "O": "𝕆", "P": "ℙ", "Q": "ℚ", "R": "ℝ", "S": "𝕊", "T": "𝕋", "U": "𝕌",
    "V": "𝕍", "W": "𝕎", "X": "𝕏", "Y": "𝕐", "Z": "ℤ",
    "0": "𝟘", "1": "𝟙", "2": "𝟚", "3": "𝟛", "4": "𝟜",
    "5": "𝟝", "6": "𝟞", "7": "𝟟", "8": "𝟠", "9": "𝟡",
    "k": "𝕜",
}
_CAL = {
    "A": "𝒜", "B": "ℬ", "C": "𝒞", "D": "𝒟", "E": "ℰ", "F": "ℱ", "G": "𝒢",
    "H": "ℋ", "I": "ℐ", "J": "𝒥", "K": "𝒦", "L": "ℒ", "M": "ℳ", "N": "𝒩",
    "O": "𝒪", "P": "𝒫", "Q": "𝒬", "R": "ℛ", "S": "𝒮", "T": "𝒯", "U": "𝒰",
    "V": "𝒱", "W": "𝒲", "X": "𝒳", "Y": "𝒴", "Z": "𝒵",
}
_SCR = dict(_CAL)
_SCR.update({
    "a": "𝒶", "b": "𝒷", "c": "𝒸", "d": "𝒹", "e": "ℯ", "f": "𝒻", "g": "ℊ",
    "h": "𝒽", "i": "𝒾", "j": "𝒿", "k": "𝓀", "l": "𝓁", "m": "𝓂", "n": "𝓃",
    "o": "ℴ", "p": "𝓅", "q": "𝓆", "r": "𝓇", "s": "𝓈", "t": "𝓉", "u": "𝓊",
    "v": "𝓋", "w": "𝓌", "x": "𝓍", "y": "𝓎", "z": "𝓏",
})
_FRAK = {
    "A": "𝔄", "B": "𝔅", "C": "ℭ", "D": "𝔇", "E": "𝔈", "F": "𝔉", "G": "𝔊",
    "H": "ℌ", "I": "ℑ", "J": "𝔍", "K": "𝔎", "L": "𝔏", "M": "𝔐", "N": "𝔑",
    "O": "𝔒", "P": "𝔓", "Q": "𝔔", "R": "ℜ", "S": "𝔖", "T": "𝔗", "U": "𝔘",
    "V": "𝔙", "W": "𝔚", "X": "𝔛", "Y": "𝔜", "Z": "ℨ",
    "a": "𝔞", "b": "𝔟", "c": "𝔠", "d": "𝔡", "e": "𝔢", "f": "𝔣", "g": "𝔤",
    "h": "𝔥", "i": "𝔦", "j": "𝔧", "k": "𝔨", "l": "𝔩", "m": "𝔪", "n": "𝔫",
    "o": "𝔬", "p": "𝔭", "q": "𝔮", "r": "𝔯", "s": "𝔰", "t": "𝔱", "u": "𝔲",
    "v": "𝔳", "w": "𝔴", "x": "𝔵", "y": "𝔶", "z": "𝔷",
}
_SI_PREFIXES: Dict[str, str] = {
    "yocto": "y", "zepto": "z", "atto": "a", "femto": "f", "pico": "p",
    "nano": "n", "micro": "μ", "milli": "m", "centi": "c", "deci": "d",
    "deca": "da", "deka": "da", "hecto": "h", "kilo": "k", "mega": "M",
    "giga": "G", "tera": "T", "peta": "P", "exa": "E", "zetta": "Z", "yotta": "Y",
}
_SI_UNITS: Dict[str, str] = {
    "metre": "m", "meter": "m", "gram": "g", "second": "s", "ampere": "A",
    "kelvin": "K", "mole": "mol", "candela": "cd", "hertz": "Hz",
    "newton": "N", "pascal": "Pa", "joule": "J", "watt": "W", "coulomb": "C",
    "volt": "V", "farad": "F", "ohm": "Ω", "siemens": "S", "weber": "Wb",
    "tesla": "T", "henry": "H", "celsius": "°C", "lumen": "lm", "lux": "lx",
    "becquerel": "Bq", "gray": "Gy", "sievert": "Sv", "katal": "kat",
    "litre": "L", "liter": "L", "tonne": "t", "minute": "min", "hour": "h",
    "day": "d", "degree": "°", "arcminute": "′", "arcsecond": "″",
    "percent": "%", "angstrom": "Å", "electronvolt": "eV", "dalton": "Da",
    "atomicmassunit": "u", "bar": "bar", "bel": "B", "decibel": "dB",
    "neper": "Np", "radian": "rad", "steradian": "sr", "basepair": "bp",
    "molar": "M",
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
    # Track brace nesting (`bdepth`) and inner `\begin{...}`/`\end{...}` nesting (`edepth`)
    # so `\\` or `&` inside nested matrices/cases/braces never falsely splits outer <m:eqArr> rows.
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
        if s[i] == "{" and not _is_escaped_at(s, i):
            bdepth += 1
            buf.append("{")
            i += 1
            continue
        if s[i] == "}" and not _is_escaped_at(s, i):
            bdepth = max(0, bdepth - 1)
            buf.append("}")
            i += 1
            continue
        if bdepth == 0 and edepth == 0:
            if sep == r"\\" and s.startswith(r"\\", i):
                parts.append("".join(buf))
                buf = []
                i += 2
                # Consume optional no-page-break `\\*` and vertical spacing `\\[6pt]` modifiers.
                if i < n and s[i] == "*":
                    i += 1
                while i < n and s[i].isspace():
                    i += 1
                if i < n and s[i] == "[":
                    end_sq = s.find("]", i)
                    if end_sq != -1:
                        i = end_sq + 1
                continue
            if sep == "&" and s[i] == "&" and not _is_escaped_at(s, i):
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
        m = _DELIM_CMD_RE.match(s, pos)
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


def _extract_tex_arg(s: str, pos: int) -> Tuple[Optional[str], int]:
    """Read a TeX argument: balanced `{...}`, single control sequence `\\cmd`, or single char."""
    n = len(s)
    while pos < n and s[pos].isspace():
        pos += 1
    if pos >= n:
        return None, pos
    if s[pos] == "{":
        return extract_balanced_arg(s, pos)
    if s[pos] == "\\":
        if pos + 1 < n and s[pos + 1] == "\\":
            return None, pos
        m = _DELIM_CMD_RE.match(s, pos)
        if m:
            return m.group(0), m.end()
        if pos + 1 < n:
            return s[pos : pos + 2], pos + 2
        return None, pos
    if s[pos] in ("}", "&"):
        return None, pos
    return s[pos], pos + 1


def _split_top_level_cmd(s: str, cmd_name: str) -> Optional[Tuple[str, str]]:
    """Split `s` at the first top-level infix `\\<cmd_name>` (e.g. `\\choose`)."""
    target = "\\" + cmd_name
    tlen = len(target)
    i = 0
    n = len(s)
    bdepth = 0
    edepth = 0
    while i < n:
        if s.startswith(r"\begin{", i):
            edepth += 1
            i += 7
            continue
        if s.startswith(r"\end{", i):
            edepth = max(0, edepth - 1)
            i += 5
            continue
        ch = s[i]
        if ch == "{" and not _is_escaped_at(s, i):
            bdepth += 1
            i += 1
            continue
        if ch == "}" and not _is_escaped_at(s, i):
            bdepth = max(0, bdepth - 1)
            i += 1
            continue
        if bdepth == 0 and edepth == 0 and s.startswith(target, i):
            end_tok = i + tlen
            if end_tok >= n or not s[end_tok].isalpha():
                return s[:i].strip(), s[end_tok:].strip()
        i += 1
    return None


def _split_top_level_middle(s: str) -> Tuple[List[str], Optional[str]]:
    """Split `\\left...\\right` interior on top-level `\\middle<delim>` or `\\mid`."""
    parts: List[str] = []
    sep_found: Optional[str] = None
    buf_start = 0
    i = 0
    n = len(s)
    bdepth = 0
    edepth = 0
    ldepth = 0
    while i < n:
        if s.startswith(r"\begin{", i):
            edepth += 1
            i += 7
            continue
        if s.startswith(r"\end{", i):
            edepth = max(0, edepth - 1)
            i += 5
            continue
        if s.startswith(r"\left", i) and (i + 5 >= n or not s[i + 5].isalpha()):
            _, i = _read_delim_token(s, i + 5)
            ldepth += 1
            continue
        if s.startswith(r"\right", i) and (i + 6 >= n or not s[i + 6].isalpha()):
            _, i = _read_delim_token(s, i + 6)
            ldepth = max(0, ldepth - 1)
            continue
        ch = s[i]
        if ch == "{" and not _is_escaped_at(s, i):
            bdepth += 1
            i += 1
            continue
        if ch == "}" and not _is_escaped_at(s, i):
            bdepth = max(0, bdepth - 1)
            i += 1
            continue
        if bdepth == 0 and edepth == 0 and ldepth == 0:
            if s.startswith(r"\middle", i) and (i + 7 >= n or not s[i + 7].isalpha()):
                delim_ch, next_pos = _read_delim_token(s, i + 7)
                if sep_found is None:
                    sep_found = delim_ch or "|"
                parts.append(s[buf_start:i].strip())
                buf_start = next_pos
                i = next_pos
                continue
            if s.startswith(r"\mid", i) and (i + 4 >= n or not s[i + 4].isalpha()):
                if sep_found is None:
                    sep_found = "|"
                parts.append(s[buf_start:i].strip())
                buf_start = i + 4
                i += 4
                continue
        i += 1
    if sep_found is None:
        return [s], None
    parts.append(s[buf_start:].strip())
    return parts, sep_found


def _split_top_level_bar(s: str) -> List[str]:
    """Split a `\\braket{a|b}` or `\\braket{a|H|b}` argument on top-level `|` or `\\mid`."""
    parts: List[str] = []
    buf_start = 0
    i = 0
    n = len(s)
    bdepth = 0
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            if bdepth == 0 and s.startswith(r"\mid", i) and (i + 4 >= n or not s[i + 4].isalpha()):
                parts.append(s[buf_start:i].strip())
                buf_start = i + 4
                i += 4
                continue
            i += 2
            continue
        if ch == "{":
            bdepth += 1
        elif ch == "}":
            bdepth = max(0, bdepth - 1)
        elif ch == "|" and bdepth == 0:
            parts.append(s[buf_start:i].strip())
            buf_start = i + 1
        i += 1
    parts.append(s[buf_start:].strip())
    return parts


def extract_math_operators(text: str) -> Tuple[str, Dict[str, Tuple[str, bool]]]:
    """Extract `\\DeclareMathOperator{\\cmd}{body}` and `\\DeclareMathOperator*{\\cmd}{body}` declarations.

    Returns `(cleaned_text, operators)` where `operators[cmd_name] = (body_str, is_starred)`.
    """
    src = str(text or "")
    ops: Dict[str, Tuple[str, bool]] = {}
    out_chunks: List[str] = []
    pos = 0
    n = len(src)
    pat = re.compile(r"\\DeclareMathOperator(\*?)(?![a-zA-Z])")
    while pos < n:
        m = pat.search(src, pos)
        if not m:
            out_chunks.append(src[pos:])
            break
        out_chunks.append(src[pos : m.start()])
        is_starred = bool(m.group(1))
        cur = m.end()
        while cur < n and src[cur].isspace():
            cur += 1
        cmd_arg, next_c = _extract_tex_arg(src, cur)
        if cmd_arg is None:
            out_chunks.append(src[m.start() : m.end()])
            pos = m.end()
            continue
        cur = next_c
        while cur < n and src[cur].isspace():
            cur += 1
        body_arg, end_b = _extract_tex_arg(src, cur)
        if body_arg is None:
            out_chunks.append(src[m.start() : cur])
            pos = cur
            continue
        cmd_name = cmd_arg.strip().lstrip("\\")
        if cmd_name:
            ops[cmd_name] = (body_arg.strip(), is_starred)
        pos = end_b
    return "".join(out_chunks), ops


def expand_math_operators(
    expr: str,
    operators: Optional[Dict[str, Tuple[str, bool]]] = None,
) -> str:
    """Extract any inline `\\DeclareMathOperator` macros in `expr` and expand all known operators."""
    cleaned, inline_ops = extract_math_operators(expr)
    merged: Dict[str, Tuple[str, bool]] = {}
    if operators:
        for k, v in operators.items():
            name = str(k).strip().lstrip("\\")
            if isinstance(v, tuple):
                merged[name] = (str(v[0]), bool(v[1]))
            else:
                merged[name] = (str(v), False)
    merged.update(inline_ops)
    if not merged:
        return cleaned
    pat = re.compile(
        r"\\(" + "|".join(re.escape(k) for k in sorted(merged.keys(), key=len, reverse=True)) + r")(?![a-zA-Z])"
    )
    def _repl(m):
        body, starred = merged[m.group(1)]
        star = "*" if starred else ""
        return f"\\operatorname{star}{{{body}}}"
    return pat.sub(_repl, cleaned)


def _parse_mhchem_omml_nodes(formula: str, bold_ctx: bool = False) -> list:
    """Convert `mhchem` `\\ce{...}` / `\\ch{...}` chemical formulas into upright OMML nodes."""
    s = (formula or "").strip()
    if not s:
        return []
    nodes = []
    i = 0
    n = len(s)
    prev_was_species = False
    while i < n:
        ch = s[i]
        if ch.isspace():
            while i < n and s[i].isspace():
                i += 1
            nodes.append(_om_run(" ", upright=True, bold=bold_ctx))
            prev_was_species = False
            continue
        if s.startswith("<=>", i) or s.startswith("<->", i):
            nodes.append(_om_run(" ⇌ ", upright=True, bold=bold_ctx))
            i += 3
            prev_was_species = False
            continue
        if s.startswith("->", i):
            nodes.append(_om_run(" → ", upright=True, bold=bold_ctx))
            i += 2
            prev_was_species = False
            continue
        if s.startswith("<-", i):
            nodes.append(_om_run(" ← ", upright=True, bold=bold_ctx))
            i += 2
            prev_was_species = False
            continue
        if ch == "^":
            i += 1
            if i < n and s[i] == "{":
                chg, i = extract_balanced_arg(s, i)
                sup_txt = (chg or "").replace("-", "−")
            else:
                j = i
                while j < n and (s[j].isdigit() or s[j] in "+-"):
                    j += 1
                sup_txt = s[i:j].replace("-", "−")
                i = j
            sup_nodes = [_om_run(sup_txt, upright=True, bold=bold_ctx)] if sup_txt else []
            if nodes and sup_nodes:
                prev = nodes.pop()
                if prev.tag == f"{{{OMML_NS}}}sSub":
                    base_e = prev.find(f"{{{OMML_NS}}}e")
                    sub_el = prev.find(f"{{{OMML_NS}}}sub")
                    nodes.append(
                        _om(
                            "sSubSup",
                            base_e,
                            sub_el,
                            _om("sup", *sup_nodes),
                        )
                    )
                else:
                    nodes.append(_om_sup(prev, sup_nodes))
            elif sup_nodes:
                nodes.extend(sup_nodes)
            prev_was_species = True
            continue
        if ch == "_":
            i += 1
            if i < n and s[i] == "{":
                sub_raw, i = extract_balanced_arg(s, i)
                sub_txt = sub_raw or ""
            else:
                j = i
                while j < n and s[j].isalnum():
                    j += 1
                sub_txt = s[i:j]
                i = j
            sub_nodes = [_om_run(sub_txt, upright=True, bold=bold_ctx)] if sub_txt else []
            if nodes and sub_nodes:
                nodes.append(_om_sub(nodes.pop(), sub_nodes))
            elif sub_nodes:
                nodes.extend(sub_nodes)
            prev_was_species = True
            continue
        if ch.isalpha():
            j = i + 1
            if ch.isupper():
                while j < n and s[j].islower():
                    j += 1
            else:
                while j < n and s[j].isalpha():
                    j += 1
            nodes.append(_om_run(s[i:j], upright=True, bold=bold_ctx))
            i = j
            prev_was_species = True
            continue
        if ch.isdigit():
            j = i
            while j < n and (s[j].isdigit() or (s[j] == "." and j + 1 < n and s[j + 1].isdigit())):
                j += 1
            num_str = s[i:j]
            i = j
            if prev_was_species and nodes:
                nodes.append(_om_sub(nodes.pop(), [_om_run(num_str, upright=True, bold=bold_ctx)]))
            else:
                nodes.append(_om_run(num_str, upright=True, bold=bold_ctx))
            continue
        if ch in "+-" and prev_was_species and (i + 1 >= n or s[i + 1].isspace() or s[i + 1] in ",;.)]"):
            sup_sym = "−" if ch == "-" else "+"
            if nodes:
                prev = nodes.pop()
                if prev.tag == f"{{{OMML_NS}}}sSub":
                    nodes.append(
                        _om(
                            "sSubSup",
                            prev.find(f"{{{OMML_NS}}}e"),
                            prev.find(f"{{{OMML_NS}}}sub"),
                            _om("sup", _om_run(sup_sym, upright=True, bold=bold_ctx)),
                        )
                    )
                else:
                    nodes.append(_om_sup(prev, [_om_run(sup_sym, upright=True, bold=bold_ctx)]))
            i += 1
            prev_was_species = False
            continue
        if ch in "+-":
            sym = " + " if ch == "+" else " − "
            nodes.append(_om_run(sym, upright=True, bold=bold_ctx))
            i += 1
            prev_was_species = False
            continue
        if ch in "()[]":
            nodes.append(_om_run(ch, upright=True, bold=bold_ctx))
            i += 1
            prev_was_species = ch in ")]"
            continue
        if ch == "{":
            inner, end_p = extract_balanced_arg(s, i)
            if inner is not None:
                nodes.extend(_parse_mhchem_omml_nodes(inner, bold_ctx=bold_ctx))
                i = end_p
                prev_was_species = True
                continue
        nodes.append(_om_run(ch, upright=True, bold=bold_ctx))
        i += 1
        prev_was_species = False
    return nodes


def _parse_siunitx_num_omml_nodes(raw_num: str, bold_ctx: bool = False) -> list:
    """Convert `siunitx` `\\num{1.5e-4}` / `\\num{50}` into upright OMML nodes."""
    s = (raw_num or "").strip().replace("{,}", ",").replace("_", "")
    if not s:
        return []
    m = re.match(r"^([+-]?\d+(?:[.,]\d+)?)\s*(?:\+-\s*(\d+(?:[.,]\d+)?))?\s*(?:[eE]([+-]?\d+))?$", s)
    if not m:
        return [_om_run(s.replace("-", "−").replace("+-", " ± "), upright=True, bold=bold_ctx)]
    mantissa, unc, exp_s = m.group(1), m.group(2), m.group(3)
    nodes = [_om_run(mantissa.replace("-", "−"), upright=True, bold=bold_ctx)]
    if unc:
        nodes.append(_om_run(" ± ", upright=True, bold=bold_ctx))
        nodes.append(_om_run(unc, upright=True, bold=bold_ctx))
    if exp_s:
        nodes.append(_om_run(" × ", upright=True, bold=bold_ctx))
        exp_clean = exp_s.lstrip("+").replace("-", "−")
        nodes.append(
            _om_sup(
                _om_run("10", upright=True, bold=bold_ctx),
                [_om_run(exp_clean, upright=True, bold=bold_ctx)],
            )
        )
    return nodes


def _parse_siunitx_unit_omml_nodes(raw_unit: str, bold_ctx: bool = False) -> list:
    """Convert `siunitx` unit specification (e.g. `\\micro\\metre\\per\\second\\squared`) into upright OMML nodes."""
    s = (raw_unit or "").strip()
    if not s:
        return []
    nodes = []
    i = 0
    n = len(s)
    pending_prefix = ""
    while i < n:
        ch = s[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "\\":
            m_cmd = re.match(r"\\([a-zA-Z]+)", s[i:])
            if not m_cmd:
                i += 1
                continue
            ucmd = m_cmd.group(1)
            i += len(ucmd) + 1
            if ucmd in _SI_PREFIXES:
                pending_prefix += _SI_PREFIXES[ucmd]
            elif ucmd in _SI_UNITS:
                nodes.append(_om_run(pending_prefix + _SI_UNITS[ucmd], upright=True, bold=bold_ctx))
                pending_prefix = ""
            elif ucmd == "per":
                if pending_prefix:
                    nodes.append(_om_run(pending_prefix, upright=True, bold=bold_ctx))
                    pending_prefix = ""
                nodes.append(_om_run("/", upright=True, bold=bold_ctx))
            elif ucmd == "squared":
                if nodes:
                    nodes.append(_om_sup(nodes.pop(), [_om_run("2", upright=True, bold=bold_ctx)]))
            elif ucmd == "cubed":
                if nodes:
                    nodes.append(_om_sup(nodes.pop(), [_om_run("3", upright=True, bold=bold_ctx)]))
            elif ucmd in ("tothe", "raiseto"):
                exp_arg, i = _extract_tex_arg(s, i)
                if exp_arg is not None and nodes:
                    nodes.append(
                        _om_sup(
                            nodes.pop(),
                            [_om_run(exp_arg.replace("-", "−"), upright=True, bold=bold_ctx)],
                        )
                    )
            else:
                nodes.append(_om_run(pending_prefix + ucmd, upright=True, bold=bold_ctx))
                pending_prefix = ""
            continue
        if ch == ".":
            if pending_prefix:
                nodes.append(_om_run(pending_prefix, upright=True, bold=bold_ctx))
                pending_prefix = ""
            nodes.append(_om_run("·", upright=True, bold=bold_ctx))
            i += 1
            continue
        if ch == "^":
            i += 1
            exp_arg, i = _extract_tex_arg(s, i)
            if exp_arg is not None and nodes:
                nodes.append(
                    _om_sup(
                        nodes.pop(),
                        [_om_run(exp_arg.replace("-", "−"), upright=True, bold=bold_ctx)],
                    )
                )
            continue
        j = i
        while j < n and s[j] not in "\\.^ \t\r\n":
            j += 1
        nodes.append(_om_run(pending_prefix + s[i:j], upright=True, bold=bold_ctx))
        pending_prefix = ""
        i = j
    if pending_prefix:
        nodes.append(_om_run(pending_prefix, upright=True, bold=bold_ctx))
    return nodes


def _read_prescript_base(s: str, pos: int, bold_ctx: bool = False) -> Tuple[Optional[list], int]:
    """Read the immediately following base atom for a pre-script `{}^a_b X`."""
    n = len(s)
    while pos < n and s[pos].isspace():
        pos += 1
    if pos >= n or s[pos] in "=+-<>,;)&]":
        return None, pos
    if s[pos] == "{":
        inner, end_p = extract_balanced_arg(s, pos)
        if inner is not None:
            return parse_latex_omml_nodes(inner, bold_ctx=bold_ctx), end_p
    if s[pos] == "\\":
        m = re.match(r"\\([a-zA-Z]+)", s[pos:])
        if m:
            cmd = m.group(1)
            after_cmd = pos + len(cmd) + 1
            if cmd in ("text", "mathrm", "textrm", "mathbf", "textbf", "bm", "boldsymbol", "mathbb", "mathcal", "mathfrak", "mathscr", "ce", "ch"):
                arg, end_a = _extract_tex_arg(s, after_cmd)
                if arg is not None:
                    return parse_latex_omml_nodes(s[pos:end_a], bold_ctx=bold_ctx), end_a
            return parse_latex_omml_nodes(m.group(0), bold_ctx=bold_ctx), after_cmd
    ch = s[pos]
    if ch.isalnum():
        return [_om_run(ch, upright=ch.isdigit(), bold=bold_ctx)], pos + 1
    return None, pos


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


def _parse_aligned_line(
    line: str,
    bold_ctx: bool = False,
    use_align: bool = True,
    is_eqnarray: bool = False,
):
    """Parse a single line of an align/aligned/split/gather/flalign/eqnarray block, inserting `<m:aln/>` at `&` points."""
    if not use_align:
        return parse_latex_omml_nodes(line, bold_ctx=bold_ctx)
    cols = _split_top_level(line, "&")
    if len(cols) <= 1:
        return parse_latex_omml_nodes(line, bold_ctx=bold_ctx)
    # Strip trailing empty `&` spacer columns (e.g. flalign's flush-left `x &= y + 1 &`)
    while len(cols) > 1 and not cols[-1].strip():
        cols.pop()
    if len(cols) <= 1:
        return parse_latex_omml_nodes(cols[0].strip(), bold_ctx=bold_ctx)
    # Collapse 3-column `eqnarray` `LHS &=& RHS` into `[LHS, "= RHS"]` aligned at the operator
    if is_eqnarray and len(cols) == 3:
        cols = [cols[0], f"{cols[1].strip()} {cols[2].strip()}".strip()]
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
    # Strip brace-delimited modifiers (p{3cm}, m{...}, @{...}) before scanning column alignments
    cleaned_chars: List[str] = []
    i = 0
    n = len(spec)
    while i < n:
        if spec[i] == "{":
            _, next_i = extract_balanced_arg(spec, i)
            i = next_i if next_i > i else (i + 1)
            continue
        cleaned_chars.append(spec[i])
        i += 1
    aligns: List[str] = []
    for ch in cleaned_chars:
        if ch == "l":
            aligns.append("left")
        elif ch == "r":
            aligns.append("right")
        elif ch == "c":
            aligns.append("center")
    return aligns


def parse_latex_omml_nodes(
    s: str,
    bold_ctx: bool = False,
    operators: Optional[Dict[str, Tuple[str, bool]]] = None,
):
    """Recursive-descent LaTeX math -> list of native OOXML OMML XML elements (depth-, input-, & O(N)-bounded)."""
    if not s:
        return []
    if len(s) > _MAX_OMML_INPUT_CHARS:
        safe_fb = _strip_xml_illegal_chars(s[:_MAX_OMML_FALLBACK_CHARS]).strip()
        run_el = _om_run(safe_fb, upright=True, bold=bold_ctx) if safe_fb else None
        return [run_el] if run_el is not None else []
    cur_depth = getattr(_OMML_DEPTH_TLS, "parse_depth", 0)
    if cur_depth >= _MAX_OMML_DEPTH:
        safe_fb = _strip_xml_illegal_chars(s[:_MAX_OMML_FALLBACK_CHARS]).strip()
        run_el = _om_run(safe_fb, upright=True, bold=bold_ctx) if safe_fb else None
        return [run_el] if run_el is not None else []
    _OMML_DEPTH_TLS.parse_depth = cur_depth + 1
    try:
        return _parse_latex_omml_nodes_impl(s, bold_ctx=bold_ctx, operators=operators)
    finally:
        _OMML_DEPTH_TLS.parse_depth = cur_depth


def _parse_latex_omml_nodes_impl(
    s: str,
    bold_ctx: bool = False,
    operators: Optional[Dict[str, Tuple[str, bool]]] = None,
):
    s = _strip_xml_illegal_chars(s)
    if len(s) > _MAX_OMML_INPUT_CHARS:
        safe_fb = s[:_MAX_OMML_FALLBACK_CHARS].strip()
        run_el = _om_run(safe_fb, upright=True, bold=bold_ctx) if safe_fb else None
        return [run_el] if run_el is not None else []
    if operators or r"\DeclareMathOperator" in s:
        s = expand_math_operators(s, operators=operators)
        if len(s) > _MAX_OMML_INPUT_CHARS:
            safe_fb = s[:_MAX_OMML_FALLBACK_CHARS].strip()
            run_el = _om_run(safe_fb, upright=True, bold=bold_ctx) if safe_fb else None
            return [run_el] if run_el is not None else []

    # Handle TeX infix `{n \choose k}` / `n \choose k` at top level of current group
    if r"\choose" in s:
        choose_split = _split_top_level_cmd(s, "choose")
        if choose_split is not None:
            left_s, right_s = choose_split
            n1 = parse_latex_omml_nodes(left_s, bold_ctx=bold_ctx)
            n2 = parse_latex_omml_nodes(right_s, bold_ctx=bold_ctx)
            return [_om_delim([_om_frac(n1, n2, no_bar=True)], "(", ")")]

    # O(N) delimiter pair precomputation defeats quadratic DoS on unclosed \left( / \lfloor / \lceil
    lr_pairs = _precompute_left_right_pairs(s)
    floor_pairs = _precompute_cmd_pairs(s, r"\lfloor", r"\rfloor")
    ceil_pairs = _precompute_cmd_pairs(s, r"\lceil", r"\rceil")
    failed_envs: set = set()

    nodes = []
    i = 0
    n = len(s)
    expect_unary = True
    token_steps = 0

    while i < n:
        token_steps += 1
        if token_steps > _MAX_OMML_TOKENS:
            rem = s[i : i + _MAX_OMML_FALLBACK_CHARS].strip()
            if rem:
                nodes.append(_om_run(rem, upright=True, bold=bold_ctx))
            break
        c = s[i]
        if c.isspace():
            i += 1
            continue

        # Nested environments: matrices, arrays, cases, aligned, gathered, split, multline, subequations
        if s.startswith(r"\begin{", i):
            m_env = _BEGIN_ENV_RE.match(s, i)
            if m_env:
                env_name = m_env.group(1)
                body_start = m_env.end()
                if env_name in failed_envs:
                    end_pos = -1
                else:
                    end_pos = _find_matching_env_end(s, env_name, body_start)
                    if end_pos == -1:
                        failed_envs.add(env_name)
                if end_pos != -1:
                    raw_body = s[body_start:end_pos].strip()
                    after_end = end_pos + len(f"\\end{{{env_name}}}")

                    if env_name in ("cases", "dcases", "rcases", "cases*"):
                        branches = [b.strip() for b in _split_top_level(raw_body, r"\\") if b.strip()]
                        row_lists = []
                        for br in branches:
                            cols = _split_top_level(br, "&")
                            rnodes = []
                            for ci, col in enumerate(cols):
                                cnodes = parse_latex_omml_nodes(col.strip(), bold_ctx=bold_ctx)
                                if ci > 0:
                                    rnodes.append(_om_run("\u2003", upright=True))
                                    cnodes = _mark_first_run_aligned(cnodes)
                                rnodes.extend(cnodes)
                            if rnodes:
                                row_lists.append(rnodes)
                        if row_lists:
                            beg_c, end_c = ("", "}") if env_name == "rcases" else ("{", "")
                            nodes.append(_om_delim([_om_eq_arr(row_lists)], beg_c, end_c))
                        i = after_end
                        expect_unary = False
                        continue

                    base_mat_env = env_name.rstrip("*")
                    if base_mat_env in _MATRIX_DELIMS:
                        col_aligns: Optional[List[str]] = None
                        mat_body = raw_body
                        if env_name.endswith("*") and mat_body.startswith("["):
                            opt_al, next_m = extract_balanced_arg(mat_body, 0, "[", "]")
                            if opt_al is not None and next_m > 0:
                                col_aligns = _parse_array_col_aligns(opt_al)
                                mat_body = mat_body[next_m:].strip()
                        if base_mat_env == "array":
                            pos_a = 0
                            while pos_a < len(mat_body) and mat_body[pos_a].isspace():
                                pos_a += 1
                            if pos_a < len(mat_body) and mat_body[pos_a] == "[":
                                opt_v, next_a = extract_balanced_arg(mat_body, pos_a, "[", "]")
                                pos_a = next_a if (opt_v is not None and next_a > pos_a) else (pos_a + 1)
                                while pos_a < len(mat_body) and mat_body[pos_a].isspace():
                                    pos_a += 1
                            if pos_a < len(mat_body) and mat_body[pos_a] == "{":
                                spec, next_a = extract_balanced_arg(mat_body, pos_a, "{", "}")
                                if spec is not None:
                                    col_aligns = _parse_array_col_aligns(spec)
                                    mat_body = mat_body[next_a:].strip()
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
                            beg_d, end_d = _MATRIX_DELIMS[base_mat_env]
                            if beg_d or end_d:
                                nodes.append(_om_delim([mat_el], beg_d, end_d))
                            else:
                                nodes.append(mat_el)
                        i = after_end
                        expect_unary = False
                        continue

                    if env_name in (
                        "aligned", "gathered", "split", "align", "align*",
                        "gather", "gather*", "multline", "multline*",
                        "flalign", "flalign*", "alignat", "alignat*",
                        "eqnarray", "eqnarray*",
                        "equation", "equation*", "subequations",
                    ):
                        inner_body = raw_body
                        if env_name.rstrip("*") == "alignat" and inner_body.startswith("{"):
                            _, after_n = extract_balanced_arg(inner_body, 0)
                            inner_body = inner_body[after_n:].strip()
                        use_aln = env_name not in ("gathered", "gather", "gather*", "multline", "multline*")
                        is_eqnarr = env_name.rstrip("*") == "eqnarray"
                        lines = [ln.strip() for ln in _split_top_level(inner_body, r"\\") if ln.strip()]
                        row_lists = [
                            _parse_aligned_line(ln, bold_ctx=bold_ctx, use_align=use_aln, is_eqnarray=is_eqnarr)
                            for ln in lines
                        ]
                        row_lists = [rl for rl in row_lists if rl]
                        if len(row_lists) == 1 and env_name in ("equation", "equation*"):
                            nodes.extend(row_lists[0])
                        elif row_lists:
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
                # Pre-script idiom: {}^a_b X or {}_b^a X -> native <m:sPre>
                if inner.strip() == "":
                    look = end_pos
                    while look < n and s[look].isspace():
                        look += 1
                    if look < n and s[look] in ("_", "^"):
                        pre_sub = None
                        pre_sup = None
                        cur_p = look
                        while cur_p < n and s[cur_p] in ("_", "^"):
                            kind = s[cur_p]
                            cur_p += 1
                            arg_nodes, cur_p = _read_script_arg(s, cur_p)
                            if kind == "_":
                                pre_sub = arg_nodes
                            else:
                                pre_sup = arg_nodes
                            while cur_p < n and s[cur_p].isspace():
                                cur_p += 1
                        base_nodes, after_base = _read_prescript_base(s, cur_p, bold_ctx=bold_ctx)
                        if base_nodes:
                            nodes.append(_om_spre(base_nodes, pre_sub, pre_sup))
                            i = after_base
                            expect_unary = False
                            continue
                        base_blank = _om_run(" ", upright=True)
                        if pre_sub is not None and pre_sup is not None:
                            nodes.append(_om_subsup(base_blank, pre_sub, pre_sup))
                        elif pre_sub is not None:
                            nodes.append(_om_sub(base_blank, pre_sub))
                        elif pre_sup is not None:
                            nodes.append(_om_sup(base_blank, pre_sup))
                        i = cur_p
                        expect_unary = False
                        continue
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

            cmd_start = i
            m_cmd = _CMD_RE.match(s, i)
            if not m_cmd:
                i += 1
                continue
            cmd = m_cmd.group(1)
            i = m_cmd.end()

            if cmd == "left":
                beg_d, after_beg = _read_delim_token(s, i)
                matched_lr = lr_pairs.get(cmd_start)
                if matched_lr is not None:
                    _, right_pos, end_d, after_end = matched_lr
                    inner = s[after_beg:right_pos]
                    mid_parts, sep_ch = _split_top_level_middle(inner)
                    if sep_ch is not None and len(mid_parts) > 1:
                        part_nodes = [parse_latex_omml_nodes(p, bold_ctx=bold_ctx) for p in mid_parts]
                        nodes.append(_om_delim_parts(part_nodes, beg_d, end_d, sep=sep_ch))
                    else:
                        nodes.append(_om_delim(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx), beg_d, end_d))
                    i = after_end
                    expect_unary = False
                else:
                    if beg_d:
                        nodes.append(_om_run(beg_d, upright=True))
                    i = after_beg
                    expect_unary = True
                continue

            if cmd == "middle":
                mid_d, after_mid = _read_delim_token(s, i)
                nodes.append(_om_run(f" {mid_d or '|'} ", upright=True, bold=bold_ctx))
                i = after_mid
                expect_unary = True
                continue

            if cmd in _SIZE_PREFIXES:
                continue

            if cmd == "lfloor":
                matched_fl = floor_pairs.get(cmd_start)
                if matched_fl is not None:
                    inner_end, after_end = matched_fl
                    inner = s[i:inner_end]
                    nodes.append(_om_delim(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx), "⌊", "⌋"))
                    i = after_end
                    expect_unary = False
                    continue
                nodes.append(_om_run("⌊", upright=True))
                expect_unary = True
                continue
            if cmd == "lceil":
                matched_cl = ceil_pairs.get(cmd_start)
                if matched_cl is not None:
                    inner_end, after_end = matched_cl
                    inner = s[i:inner_end]
                    nodes.append(_om_delim(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx), "⌈", "⌉"))
                    i = after_end
                    expect_unary = False
                    continue
                nodes.append(_om_run("⌈", upright=True))
                expect_unary = True
                continue

            if cmd in ("frac", "dfrac", "tfrac", "binom", "tbinom", "dbinom"):
                a1, i2 = _extract_tex_arg(s, i)
                if a1 is not None:
                    i = i2
                    a2, i3 = _extract_tex_arg(s, i)
                    if a2 is not None:
                        i = i3
                        n1 = parse_latex_omml_nodes(a1, bold_ctx=bold_ctx)
                        n2 = parse_latex_omml_nodes(a2, bold_ctx=bold_ctx)
                        if cmd in ("binom", "tbinom", "dbinom"):
                            nodes.append(_om_delim([_om_frac(n1, n2, no_bar=True)], "(", ")"))
                        else:
                            nodes.append(_om_frac(n1, n2, no_bar=False))
                        expect_unary = False
                        continue
                    # Preserve already-parsed first argument if second argument is missing/unclosed
                    nodes.extend(parse_latex_omml_nodes(a1, bold_ctx=bold_ctx))
                    expect_unary = False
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
                body_arg, i2 = _extract_tex_arg(s, i)
                if body_arg is not None:
                    i = i2
                    nodes.append(_om_rad(parse_latex_omml_nodes(body_arg, bold_ctx=bold_ctx), deg_nodes))
                    expect_unary = False
                continue

            if cmd == "boxed":
                inner, i2 = _extract_tex_arg(s, i)
                if inner is not None:
                    i = i2
                    nodes.append(_om_border_box(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx)))
                    expect_unary = False
                continue

            if cmd == "prescript":
                sup_arg, i2 = _extract_tex_arg(s, i)
                if sup_arg is not None:
                    i = i2
                    sub_arg, i3 = _extract_tex_arg(s, i)
                    if sub_arg is not None:
                        i = i3
                        base_arg, i4 = _extract_tex_arg(s, i)
                        if base_arg is not None:
                            i = i4
                            sup_n = parse_latex_omml_nodes(sup_arg, bold_ctx=bold_ctx) if sup_arg.strip() else []
                            sub_n = parse_latex_omml_nodes(sub_arg, bold_ctx=bold_ctx) if sub_arg.strip() else []
                            base_n = parse_latex_omml_nodes(base_arg, bold_ctx=bold_ctx)
                            nodes.append(_om_spre(base_n, sub_n, sup_n))
                            expect_unary = False
                            continue
                        nodes.extend(parse_latex_omml_nodes(sup_arg, bold_ctx=bold_ctx))
                        nodes.extend(parse_latex_omml_nodes(sub_arg, bold_ctx=bold_ctx))
                        continue
                    nodes.extend(parse_latex_omml_nodes(sup_arg, bold_ctx=bold_ctx))
                continue

            if cmd in ("overset", "underset", "stackrel"):
                lbl_arg, i2 = _extract_tex_arg(s, i)
                if lbl_arg is not None:
                    i = i2
                    base_arg, i3 = _extract_tex_arg(s, i)
                    if base_arg is not None:
                        i = i3
                        lbl_nodes = parse_latex_omml_nodes(lbl_arg, bold_ctx=bold_ctx)
                        base_nodes = parse_latex_omml_nodes(base_arg, bold_ctx=bold_ctx)
                        if cmd in ("overset", "stackrel"):
                            nodes.append(_om_lim_upp(base_nodes, lbl_nodes))
                        else:
                            nodes.append(_om_lim_low(base_nodes, lbl_nodes))
                        expect_unary = False
                        continue
                    nodes.extend(parse_latex_omml_nodes(lbl_arg, bold_ctx=bold_ctx))
                continue

            if cmd in ("ce", "ch"):
                inner, i2 = _extract_tex_arg(s, i)
                if inner is not None:
                    i = i2
                    nodes.extend(_parse_mhchem_omml_nodes(inner, bold_ctx=bold_ctx))
                    expect_unary = False
                continue

            if cmd in ("SI", "qty"):
                while i < n and s[i].isspace():
                    i += 1
                if i < n and s[i] == "[":
                    _, i = extract_balanced_arg(s, i, "[", "]")
                val_arg, i2 = _extract_tex_arg(s, i)
                if val_arg is not None:
                    i = i2
                    unit_arg, i3 = _extract_tex_arg(s, i)
                    if unit_arg is not None:
                        i = i3
                        nodes.extend(_parse_siunitx_num_omml_nodes(val_arg, bold_ctx=bold_ctx))
                        unit_nodes = _parse_siunitx_unit_omml_nodes(unit_arg, bold_ctx=bold_ctx)
                        if unit_nodes:
                            nodes.append(_om_run("\u2009", upright=True, bold=bold_ctx))
                            nodes.extend(unit_nodes)
                        expect_unary = False
                        continue
                    nodes.extend(_parse_siunitx_num_omml_nodes(val_arg, bold_ctx=bold_ctx))
                    expect_unary = False
                continue

            if cmd in ("si", "unit"):
                while i < n and s[i].isspace():
                    i += 1
                if i < n and s[i] == "[":
                    _, i = extract_balanced_arg(s, i, "[", "]")
                unit_arg, i2 = _extract_tex_arg(s, i)
                if unit_arg is not None:
                    i = i2
                    nodes.extend(_parse_siunitx_unit_omml_nodes(unit_arg, bold_ctx=bold_ctx))
                    expect_unary = False
                continue

            if cmd == "num":
                while i < n and s[i].isspace():
                    i += 1
                if i < n and s[i] == "[":
                    _, i = extract_balanced_arg(s, i, "[", "]")
                val_arg, i2 = _extract_tex_arg(s, i)
                if val_arg is not None:
                    i = i2
                    nodes.extend(_parse_siunitx_num_omml_nodes(val_arg, bold_ctx=bold_ctx))
                    expect_unary = False
                continue

            if cmd in ("bra", "Bra"):
                inner, i2 = _extract_tex_arg(s, i)
                if inner is not None:
                    i = i2
                    nodes.append(_om_delim(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx), "⟨", "|"))
                    expect_unary = False
                continue

            if cmd in ("ket", "Ket"):
                inner, i2 = _extract_tex_arg(s, i)
                if inner is not None:
                    i = i2
                    nodes.append(_om_delim(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx), "|", "⟩"))
                    expect_unary = False
                continue

            if cmd in ("braket", "Braket"):
                inner, i2 = _extract_tex_arg(s, i)
                if inner is not None:
                    i = i2
                    bk_parts = _split_top_level_bar(inner)
                    if len(bk_parts) > 1:
                        nodes.append(
                            _om_delim_parts(
                                [parse_latex_omml_nodes(p, bold_ctx=bold_ctx) for p in bk_parts],
                                "⟨",
                                "⟩",
                                sep="|",
                            )
                        )
                    else:
                        nodes.append(_om_delim(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx), "⟨", "⟩"))
                    expect_unary = False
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
                inner, i2 = _extract_tex_arg(s, i)
                if inner is not None:
                    i = i2
                    nodes.extend(parse_latex_omml_nodes(inner, bold_ctx=True))
                expect_unary = False
                continue

            if cmd in ("mathit", "mathbin", "mathrel", "mathord"):
                inner, i2 = _extract_tex_arg(s, i)
                if inner is not None:
                    i = i2
                    nodes.extend(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx))
                expect_unary = cmd in ("mathbin", "mathrel")
                continue

            if cmd in ("mathbb", "mathcal", "mathfrak", "mathscr"):
                inner, i2 = _extract_tex_arg(s, i)
                if inner is not None:
                    i = i2
                    tbl_map = {
                        "mathbb": _BB,
                        "mathcal": _CAL,
                        "mathfrak": _FRAK,
                        "mathscr": _SCR,
                    }[cmd]
                    mapped = "".join(tbl_map.get(ch, ch) for ch in inner.strip())
                    nodes.append(_om_run(mapped, upright=True, bold=bold_ctx))
                expect_unary = False
                continue

            if cmd == "overline":
                inner, i2 = _extract_tex_arg(s, i)
                if inner is not None:
                    i = i2
                    nodes.append(_om_bar_top(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx)))
                expect_unary = False
                continue

            if cmd == "underline":
                inner, i2 = _extract_tex_arg(s, i)
                if inner is not None:
                    i = i2
                    nodes.append(_om_bar_bot(parse_latex_omml_nodes(inner, bold_ctx=bold_ctx)))
                expect_unary = False
                continue

            if cmd in _ACCENTS:
                inner, i2 = _extract_tex_arg(s, i)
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
            # In TeX math mode, adjacent italic variables like `mc^2` attach scripts to the final token `c`
            look = j
            while look < n and s[look].isspace():
                look += 1
            if not is_upright and len(word) > 1 and look < n and s[look] in ("_", "^"):
                nodes.append(_om_run(word[:-1], upright=False, bold=bold_ctx))
                nodes.append(_om_run(word[-1], upright=False, bold=bold_ctx))
            else:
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
    inner_env_pat = re.compile(
        r"\\begin\{(equation\*?|align\*?|gather\*?|flalign\*?|alignat\*?|multline\*?|eqnarray\*?|displaymath)\}"
    )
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
        if env.rstrip("*") == "alignat" and env_body.startswith("{"):
            _, after_n = extract_balanced_arg(env_body, 0)
            env_body = env_body[after_n:].strip()
        if env.rstrip("*") in ("align", "gather", "flalign", "alignat", "multline", "eqnarray"):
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
        explicit_tag, _ = extract_equation_tag(entry_raw)

        clean_line = re.sub(r"\\label\{[^}]*\}", "", entry_raw)
        clean_line = _strip_tag_commands(clean_line)
        clean_line = re.sub(r"\\(?:nonumber|notag)(?![a-zA-Z])", "", clean_line)
        clean_line = _normalize_eq_str(clean_line)
        if not clean_line:
            continue

        nodes = _parse_aligned_line(clean_line, use_align=False)
        if not nodes:
            continue

        om = _om("oMath", *nodes)
        omp = _om("oMathPara", _om("oMathParaPr", _omval("jc", "center")), om)

        eq_num: Optional[str] = None
        if explicit_tag is not None:
            eq_num = explicit_tag
        elif not is_starred and not has_nonumber:
            # Prefer exact label_map match for this line's own label
            own_lbls = [lb for lb in line_labels if lb not in parent_labels]
            mapped = next((label_map[lb] for lb in own_lbls if lb in label_map), None)
            if mapped:
                eq_num = mapped
            elif base_num:
                eq_num = f"{base_num}{_alpha_lower_suffix(sub_idx)}"
            sub_idx += 1

        rows_out.append((omp, eq_num, line_labels))

    return rows_out


def latex_equation_to_omml_paras(
    eq_content: str,
    operators: Optional[Dict[str, Tuple[str, bool]]] = None,
    split_multiline_paras: bool = False,
):
    """Convert any LaTeX display equation block into native Word `<m:oMathPara>` elements.

    Multi-line `align`/`aligned`/`gather`/`gathered`/`split`/`multline` blocks emit a single unified
    `<m:oMathPara>` containing `<m:eqArr>` (with `<m:aln/>` alignment points for `align`/`split`),
    or when `split_multiline_paras=True`, emit one centered `<m:oMathPara>` per top-level row so
    Word renders multi-line equations cleanly without ever nesting `<m:eqArr>` inside `<m:eqArr>`.
    """
    eq_str = _strip_xml_illegal_chars(eq_content or "").strip()
    if not eq_str:
        return []
    if len(eq_str) > _MAX_OMML_INPUT_CHARS:
        fb_nodes = parse_latex_omml_nodes(eq_str)
        if not fb_nodes:
            return []
        om = _om("oMath", *fb_nodes)
        return [_om("oMathPara", _om("oMathParaPr", _omval("jc", "center")), om)]

    if operators or r"\DeclareMathOperator" in eq_str:
        eq_str = expand_math_operators(eq_str, operators=operators)

    eq_str = re.sub(r"\\label\{[^}]*\}", "", eq_str)
    eq_str = _strip_tag_commands(eq_str)
    eq_str = re.sub(r"\\(?:nonumber|notag)(?![a-zA-Z])", "", eq_str)

    env_open_re = re.compile(
        r"^\s*\\begin\{(subequations|equation\*?|align\*?|aligned|gather\*?|gathered|multline\*?|flalign\*?|eqnarray\*?|alignat\*?|split|displaymath)\}"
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
        m_open = env_open_re.match(eq_str)
        if m_open:
            env_nm = m_open.group(1)
            end_pos = _find_matching_env_end(eq_str, env_nm, m_open.end())
            end_tag = f"\\end{{{env_nm}}}"
            # Only unwrap when the matching \end{env_nm} reaches the end of eq_str;
            # consecutive separate equation blocks are split cleanly into multiple <m:oMathPara> elements.
            if end_pos != -1 and not eq_str[end_pos + len(end_tag) :].strip():
                inner_body = eq_str[m_open.end() : end_pos].strip()
                if env_nm == "subequations":
                    sub_env_re = r"\\begin\{(equation\*?|align\*?|gather\*?|multline\*?|flalign\*?|alignat\*?|eqnarray\*?)\}"
                    sub_blocks = list(re.finditer(sub_env_re, inner_body))
                    if len(sub_blocks) > 1:
                        row_lists = []
                        pos_s = 0
                        while pos_s < len(inner_body):
                            em = re.search(sub_env_re, inner_body[pos_s:])
                            if not em:
                                break
                            in_env = em.group(1)
                            b_start = pos_s + em.end()
                            b_end = _find_matching_env_end(inner_body, in_env, b_start)
                            if b_end == -1:
                                break
                            seg_raw = inner_body[b_start:b_end].strip()
                            if in_env.rstrip("*") == "alignat" and seg_raw.startswith("{"):
                                _, after_n = extract_balanced_arg(seg_raw, 0)
                                seg_raw = seg_raw[after_n:].strip()
                            seg = _normalize_eq_str(seg_raw)
                            in_eqnarr = in_env.rstrip("*") == "eqnarray"
                            for ln in _split_top_level(seg, r"\\"):
                                if ln.strip():
                                    has_amp = len(_split_top_level(ln, "&")) > 1
                                    rn = _parse_aligned_line(ln.strip(), use_align=has_amp, is_eqnarray=in_eqnarr)
                                    if rn:
                                        row_lists.append(rn)
                            pos_s = b_end + len(f"\\end{{{in_env}}}")
                        if row_lists:
                            om = _om("oMath", _om_eq_arr(row_lists))
                            omp = _om("oMathPara", _om("oMathParaPr", _omval("jc", "center")), om)
                            return [omp]
                outer_envs.append(env_nm)
                eq_str = inner_body
                if env_nm.rstrip("*") == "alignat" and eq_str.startswith("{"):
                    _, after_n = extract_balanced_arg(eq_str, 0)
                    eq_str = eq_str[after_n:].strip()
                continue
            elif end_pos != -1:
                # Multiple consecutive display environments in one string -> convert each independently
                first_block = eq_str[: end_pos + len(end_tag)]
                rest_blocks = eq_str[end_pos + len(end_tag) :].strip()
                return latex_equation_to_omml_paras(
                    first_block, operators=operators, split_multiline_paras=split_multiline_paras
                ) + latex_equation_to_omml_paras(
                    rest_blocks, operators=operators, split_multiline_paras=split_multiline_paras
                )
        break

    eq_str = _normalize_eq_str(eq_str)
    if not eq_str:
        return []

    raw_lines = [ln.strip() for ln in _split_top_level(eq_str, r"\\") if ln.strip()]
    if not raw_lines:
        raw_lines = [eq_str]

    is_align_env = any(e.rstrip("*") in ("align", "aligned", "flalign", "eqnarray", "alignat", "split") for e in outer_envs)
    is_eqnarray = any(e.rstrip("*") == "eqnarray" for e in outer_envs)
    has_top_amp = any(len(_split_top_level(ln, "&")) > 1 for ln in raw_lines)
    use_align = is_align_env or has_top_amp

    # Multi-line align/aligned/gather/gathered/split/multline/flalign:
    # When `split_multiline_paras=True` (used by OverleafDocxBuilder), emit one centered `<m:oMathPara>`
    # per top-level row inside the equation cell — eliminating Word's broken nested `<m:eqArr>` (e.g.
    # `\begin{cases}` inside `gathered`/`aligned`) and matching native multi-paragraph thesis layout.
    if len(raw_lines) > 1:
        if split_multiline_paras:
            paras_out = []
            for line in raw_lines:
                rnodes = _parse_aligned_line(line, use_align=False, is_eqnarray=is_eqnarray)
                if rnodes:
                    om = _om("oMath", *rnodes)
                    paras_out.append(_om("oMathPara", _om("oMathParaPr", _omval("jc", "center")), om))
            return paras_out
        row_node_lists = []
        for line in raw_lines:
            rnodes = _parse_aligned_line(line, use_align=use_align, is_eqnarray=is_eqnarray)
            if rnodes:
                row_node_lists.append(rnodes)
        if not row_node_lists:
            return []
        om = _om("oMath", _om_eq_arr(row_node_lists))
        omp = _om("oMathPara", _om("oMathParaPr", _omval("jc", "center")), om)
        return [omp]

    # Single-line aligned block with top-level `&` (e.g. single-row align/flalign/eqnarray) -> <m:eqArr> + <m:aln/>
    if use_align and not split_multiline_paras and len(_split_top_level(raw_lines[0], "&")) > 1:
        rnodes = _parse_aligned_line(raw_lines[0], use_align=True, is_eqnarray=is_eqnarray)
        if not rnodes:
            return []
        om = _om("oMath", _om_eq_arr([rnodes]))
        omp = _om("oMathPara", _om("oMathParaPr", _omval("jc", "center")), om)
        return [omp]

    # Single-line equation
    nodes = parse_latex_omml_nodes(raw_lines[0])
    if not nodes:
        return []
    om = _om("oMath", *nodes)
    omp = _om("oMathPara", _om("oMathParaPr", _omval("jc", "center")), om)
    return [omp]


_DISPLAY_PLAN_ENV_RE = re.compile(
    r"^\s*\\begin\{(subequations|equation\*?|align\*?|aligned|gather\*?|gathered|multline\*?|flalign\*?|eqnarray\*?|alignat\*?|split|displaymath)\}"
)
_PER_LINE_NUMBERED_ENVS = frozenset({"align", "gather", "flalign", "alignat", "eqnarray"})
_PER_LINE_UNNUMBERED_ENVS = frozenset({
    "align*", "gather*", "flalign*", "alignat*", "eqnarray*",
    "aligned", "gathered", "split",
})
_BLOCK_NUMBERED_ENVS = frozenset({"equation", "multline"})
_NONUMBER_CMD_RE = re.compile(r"\\(?:nonumber|notag)(?![a-zA-Z])")


def _clean_line_for_empty_check(raw_line: str) -> str:
    cleaned = re.sub(r"\\label\{[^}]*\}", "", raw_line or "")
    cleaned = _strip_tag_commands(cleaned)
    cleaned = _NONUMBER_CMD_RE.sub("", cleaned)
    return _normalize_eq_str(cleaned)


def _format_eq_tag_label(tag_text: str, is_bare: bool) -> str:
    return tag_text if is_bare else f"({tag_text})"


def build_display_equation_omml_plan(
    eq_content: str,
    eq_counter: Optional[List[int]] = None,
    operators: Optional[Dict[str, Tuple[str, bool]]] = None,
) -> List[Dict[str, object]]:
    """Build native OMML `<m:oMathPara>` elements paired with exact right-aligned equation numbers.

    Handles `\\tag{...}`, `\\tag*{...}`, `\\nonumber`, `\\notag`, per-line numbered environments
    (`align`, `gather`, `flalign`, `alignat`, `eqnarray`, `subequations`), block-numbered environments
    (`equation`, `multline`, including `equation` wrapping `split`/`aligned`), and unnumbered blocks
    (`align*`, `gather*`, `$$...$$`, `\\[...\\]`, `cases`, matrices).
    """
    if eq_counter is None:
        eq_counter = [0]
    src = _strip_xml_illegal_chars(eq_content or "").strip()
    if not src:
        return []
    if operators or r"\DeclareMathOperator" in src:
        src = expand_math_operators(src, operators=operators)

    # Strip outer $$...$$ or \[...\] delimiters once so inner environments are visible
    work = src
    for _ in range(3):
        work = work.strip()
        if work.startswith(r"\[") and work.endswith(r"\]") and len(work) >= 4:
            work = work[2:-2].strip()
            continue
        if work.startswith("$$") and work.endswith("$$") and len(work) >= 4:
            work = work[2:-2].strip()
            continue
        break
    if not work:
        return []

    work_no_lbl = re.sub(r"\\label\{[^}]*\}", "", work).strip()

    # Check if outer \tag{...} sits OUTSIDE a wrapped inner environment (e.g. `\begin{aligned}...\end{aligned} \tag{4.2}`)
    m_open = _DISPLAY_PLAN_ENV_RE.match(work_no_lbl)
    if m_open:
        env_nm = m_open.group(1)
        end_pos = _find_matching_env_end(work_no_lbl, env_nm, m_open.end())
        end_tag = f"\\end{{{env_nm}}}"
        if end_pos != -1:
            after_env = work_no_lbl[end_pos + len(end_tag) :].strip()
            # If another display environment follows, process each independently
            if after_env and _DISPLAY_PLAN_ENV_RE.match(after_env):
                first_blk = work_no_lbl[: end_pos + len(end_tag)]
                return build_display_equation_omml_plan(
                    first_blk, eq_counter=eq_counter, operators=operators
                ) + build_display_equation_omml_plan(
                    after_env, eq_counter=eq_counter, operators=operators
                )
            outer_tag_txt, outer_tag_bare = extract_equation_tag(after_env) if after_env else (None, False)
            outer_nonum = bool(_NONUMBER_CMD_RE.search(after_env)) if after_env else False
            inner_body = work_no_lbl[m_open.end() : end_pos].strip()

            omml_paras = latex_equation_to_omml_paras(work, operators=operators)
            if not omml_paras:
                return []

            # 1. Subequations block: single counter bump, (Xa), (Xb) per numbered line
            if env_nm == "subequations":
                sub_env_pat = re.compile(
                    r"\\begin\{(equation\*?|align\*?|gather\*?|flalign\*?|alignat\*?|multline\*?|eqnarray\*?|displaymath)\}"
                )
                sub_entries: List[Tuple[str, bool]] = []
                pos_s = 0
                found_sub = False
                while pos_s < len(inner_body):
                    sm = sub_env_pat.search(inner_body, pos_s)
                    if not sm:
                        break
                    found_sub = True
                    s_env = sm.group(1)
                    s_end = _find_matching_env_end(inner_body, s_env, sm.end())
                    if s_end == -1:
                        break
                    s_body = inner_body[sm.end() : s_end].strip()
                    s_starred = s_env.endswith("*") or s_env == "displaymath"
                    pos_s = s_end + len(f"\\end{{{s_env}}}")
                    if s_env.rstrip("*") == "alignat" and s_body.startswith("{"):
                        _, after_n = extract_balanced_arg(s_body, 0)
                        s_body = s_body[after_n:].strip()
                    if s_env.rstrip("*") in ("align", "gather", "flalign", "alignat", "multline", "eqnarray"):
                        for ln in _split_top_level(s_body, r"\\"):
                            if _clean_line_for_empty_check(ln):
                                sub_entries.append((ln.strip(), s_starred))
                    elif _clean_line_for_empty_check(s_body):
                        sub_entries.append((s_body, s_starred))
                if not found_sub:
                    for ln in _split_top_level(inner_body, r"\\"):
                        if _clean_line_for_empty_check(ln):
                            sub_entries.append((ln.strip(), False))

                needs_base = any(
                    (not is_st)
                    and (extract_equation_tag(raw_ln)[0] is None)
                    and (not _NONUMBER_CMD_RE.search(raw_ln))
                    for raw_ln, is_st in sub_entries
                )
                base_str = ""
                if needs_base:
                    eq_counter[0] += 1
                    base_str = str(eq_counter[0])
                line_labels: List[str] = []
                sub_idx = 0
                for raw_ln, is_st in sub_entries:
                    t_txt, t_bare = extract_equation_tag(raw_ln)
                    if t_txt is not None:
                        line_labels.append(_format_eq_tag_label(t_txt, t_bare))
                    elif is_st or _NONUMBER_CMD_RE.search(raw_ln):
                        line_labels.append("")
                    else:
                        line_labels.append(f"({base_str}{_alpha_lower_suffix(sub_idx)})")
                        sub_idx += 1
                return [
                    {
                        "omml_para": omp,
                        "line_labels": line_labels if idx == 0 else [],
                        "has_numbers": any(line_labels) if idx == 0 else False,
                        "per_line": True,
                    }
                    for idx, omp in enumerate(omml_paras)
                ]

            # 2. Per-line environments (align, gather, flalign, alignat, eqnarray, and starred/aligned/split variants)
            if env_nm in _PER_LINE_NUMBERED_ENVS or env_nm in _PER_LINE_UNNUMBERED_ENVS:
                body_lines_src = inner_body
                if env_nm.rstrip("*") == "alignat" and body_lines_src.startswith("{"):
                    _, after_n = extract_balanced_arg(body_lines_src, 0)
                    body_lines_src = body_lines_src[after_n:].strip()

                # If an explicit \tag{...} was placed OUTSIDE `\end{aligned}` / `\end{split}`, treat as block tag
                if outer_tag_txt is not None:
                    blk_lbl = [_format_eq_tag_label(outer_tag_txt, outer_tag_bare)]
                    return [
                        {
                            "omml_para": omp,
                            "line_labels": blk_lbl if idx == 0 else [],
                            "has_numbers": True if idx == 0 else False,
                            "per_line": False,
                        }
                        for idx, omp in enumerate(omml_paras)
                    ]

                auto_lines = (env_nm in _PER_LINE_NUMBERED_ENVS) and (not outer_nonum)
                raw_lines = [ln.strip() for ln in _split_top_level(body_lines_src, r"\\") if _clean_line_for_empty_check(ln)]
                line_labels = []
                for ln in raw_lines:
                    t_txt, t_bare = extract_equation_tag(ln)
                    if t_txt is not None:
                        line_labels.append(_format_eq_tag_label(t_txt, t_bare))
                    elif _NONUMBER_CMD_RE.search(ln) or not auto_lines:
                        line_labels.append("")
                    else:
                        eq_counter[0] += 1
                        line_labels.append(f"({eq_counter[0]})")
                has_nums = any(line_labels)
                return [
                    {
                        "omml_para": omp,
                        "line_labels": (line_labels if has_nums else []) if idx == 0 else [],
                        "has_numbers": has_nums if idx == 0 else False,
                        "per_line": True,
                    }
                    for idx, omp in enumerate(omml_paras)
                ]

            # 3. Block-level environments (equation, equation*, multline, multline*, displaymath)
            tag_txt, tag_bare = (
                (outer_tag_txt, outer_tag_bare)
                if outer_tag_txt is not None
                else extract_equation_tag(inner_body)
            )
            has_nonum = outer_nonum or bool(_NONUMBER_CMD_RE.search(inner_body))
            if tag_txt is not None:
                blk_labels = [_format_eq_tag_label(tag_txt, tag_bare)]
            elif env_nm in _BLOCK_NUMBERED_ENVS and not has_nonum:
                eq_counter[0] += 1
                blk_labels = [f"({eq_counter[0]})"]
            else:
                blk_labels = []
            return [
                {
                    "omml_para": omp,
                    "line_labels": blk_labels if idx == 0 else [],
                    "has_numbers": bool(blk_labels) if idx == 0 else False,
                    "per_line": False,
                }
                for idx, omp in enumerate(omml_paras)
            ]

    # 4. Bare display math (`$$...$$`, `\[...\]`, standalone `cases`, `pmatrix`, `bmatrix`, etc.)
    omml_paras = latex_equation_to_omml_paras(work, operators=operators)
    if not omml_paras:
        return []
    tag_txt, tag_bare = extract_equation_tag(work_no_lbl)
    blk_labels = [_format_eq_tag_label(tag_txt, tag_bare)] if tag_txt is not None else []
    return [
        {
            "omml_para": omp,
            "line_labels": blk_labels if idx == 0 else [],
            "has_numbers": bool(blk_labels) if idx == 0 else False,
            "per_line": False,
        }
        for idx, omp in enumerate(omml_paras)
    ]


# ==============================================================================
# Inline Complex Math Promotion & Serialized OMML Helpers
# ==============================================================================

_COMPLEX_INLINE_MATH_RE = re.compile(
    r"(?:\\(?:d|t)?frac(?![a-zA-Z])|\\(?:d|t)?binom(?![a-zA-Z])|\\choose(?![a-zA-Z])"
    r"|\\sqrt(?![a-zA-Z])|\\(?:i{1,3}nt|oint|sum|prod|coprod|bigcup|bigcap|bigoplus|bigotimes)(?![a-zA-Z])"
    r"|\\begin\{|\\(?:overset|underset|stackrel|substack|boxed|prescript|underbrace|overbrace|overline|underline)(?![a-zA-Z])"
    r"|\\(?:ce|ch|SI|qty|si|unit|num|bra|ket|braket|Bra|Ket|Braket|DeclareMathOperator)(?![a-zA-Z])"
    r"|\\(?:left|middle)(?![a-zA-Z])|(?<!\\)[_^])"
)


def is_complex_inline_math(expr: str) -> bool:
    """Return True if an inline LaTeX expression should be promoted to native `<m:oMath>`."""
    s = (expr or "").strip()
    if not s:
        return False
    return bool(_COMPLEX_INLINE_MATH_RE.search(s))


def latex_inline_to_omml(
    expr: str,
    operators: Optional[Dict[str, Tuple[str, bool]]] = None,
    size_pt: Optional[float] = None,
) -> Optional[etree._Element]:
    """Convert inline LaTeX math into a native `<m:oMath>` XML element (not wrapped in `<m:oMathPara>`)."""
    s = (expr or "").strip()
    if not s:
        return None
    if len(s) > _MAX_OMML_INPUT_CHARS:
        nodes = parse_latex_omml_nodes(s)
        return _om("oMath", *nodes) if nodes else None
    if s.startswith("$") and s.endswith("$") and not s.startswith("$$") and len(s) >= 2:
        s = s[1:-1].strip()
    elif s.startswith(r"\(") and s.endswith(r"\)"):
        s = s[2:-2].strip()
    if not s:
        return None
    if len(s) > _MAX_OMML_INPUT_CHARS:
        nodes = parse_latex_omml_nodes(s)
        return _om("oMath", *nodes) if nodes else None
    if operators or r"\DeclareMathOperator" in s:
        s = expand_math_operators(s, operators=operators)
    s = _normalize_eq_str(s)
    nodes = parse_latex_omml_nodes(s)
    if not nodes:
        return None
    om = _om("oMath", *nodes)
    if size_pt is not None and size_pt > 0:
        sz_v = str(int(round(float(size_pt) * 2)))
        for sz_el in om.iter(f"{{{W_NS}}}sz", f"{{{W_NS}}}szCs"):
            sz_el.set(f"{{{W_NS}}}val", sz_v)
    return om


def latex_to_omml_xml(
    expr: str,
    *,
    display: bool = False,
    operators: Optional[Dict[str, Tuple[str, bool]]] = None,
) -> str:
    """Serialize LaTeX math into a standalone UTF-8 OMML XML string (`<m:oMathPara>` or `<m:oMath>`)."""
    if display:
        paras = latex_equation_to_omml_paras(expr, operators=operators)
        if not paras:
            return ""
        return "".join(etree.tostring(p, encoding="unicode") for p in paras)
    om = latex_inline_to_omml(expr, operators=operators)
    if om is None:
        return ""
    return etree.tostring(om, encoding="unicode")


# ==============================================================================
# Reverse OMML (<m:oMath> / <m:oMathPara>) -> LaTeX Converter
# ==============================================================================

_REV_NARY: Dict[str, str] = {
    "∑": r"\sum", "∏": r"\prod", "∐": r"\coprod",
    "⋃": r"\bigcup", "⋂": r"\bigcap", "⨁": r"\bigoplus", "⨂": r"\bigotimes",
    "∫": r"\int", "∬": r"\iint", "∭": r"\iiint", "∮": r"\oint",
}
_REV_ACCENT: Dict[str, str] = {
    "\u0302": r"\hat", "^": r"\hat",
    "\u0304": r"\bar", "\u0305": r"\bar",
    "\u0303": r"\tilde", "~": r"\tilde",
    "\u20d7": r"\vec", "→": r"\vec",
    "\u0307": r"\dot", "\u0308": r"\ddot",
    "\u030c": r"\check", "\u0306": r"\breve",
}
_REV_DELIM_TO_ENV: Dict[Tuple[str, str], str] = {
    ("(", ")"): "pmatrix",
    ("[", "]"): "bmatrix",
    ("|", "|"): "vmatrix",
    ("{", "}"): "Bmatrix",
    ("‖", "‖"): "Vmatrix",
}
_REV_DELIM_TO_TEX: Dict[str, str] = {
    "(": "(", ")": ")", "[": "[", "]": "]", "|": "|", "": ".",
    "{": r"\{", "}": r"\}", "‖": r"\|",
    "⟨": r"\langle", "⟩": r"\rangle",
    "⌊": r"\lfloor", "⌋": r"\rfloor",
    "⌈": r"\lceil", "⌉": r"\rceil",
}

_REV_SYMBOL_MAP: Dict[str, str] = {}
for _k, _v in _GREEK_LOWER.items():
    if _v not in _REV_SYMBOL_MAP and not _k.startswith("var"):
        _REV_SYMBOL_MAP[_v] = "\\" + _k
_REV_SYMBOL_MAP.update({"ϑ": r"\vartheta", "ϖ": r"\varpi", "ϱ": r"\varrho", "ς": r"\varsigma"})
for _k, _v in _GREEK_UPPER.items():
    _REV_SYMBOL_MAP[_v] = "\\" + _k
_REV_SYMBOL_MAP.update({
    "·": r"\cdot", "×": r"\times", "÷": r"\div", "±": r"\pm", "∓": r"\mp",
    "∖": r"\setminus", "≤": r"\le", "≥": r"\ge", "≠": r"\neq",
    "≈": r"\approx", "≡": r"\equiv", "∼": r"\sim", "≃": r"\simeq", "∝": r"\propto",
    "≫": r"\gg", "≪": r"\ll", "→": r"\to", "←": r"\leftarrow",
    "⇒": r"\implies", "⇐": r"\Leftarrow", "⟺": r"\iff", "⇔": r"\leftrightarrow",
    "↦": r"\mapsto", "∈": r"\in", "∉": r"\notin", "∋": r"\ni",
    "⊂": r"\subset", "⊆": r"\subseteq", "⊃": r"\supset", "⊇": r"\supseteq",
    "∪": r"\cup", "∩": r"\cap", "∧": r"\land", "∨": r"\lor",
    "∘": r"\circ", "⊕": r"\oplus", "⊗": r"\otimes", "⊥": r"\perp", "∥": r"\parallel",
    "∂": r"\partial", "∇": r"\nabla", "¬": r"\neg", "∀": r"\forall",
    "∃": r"\exists", "∞": r"\infty", "∅": r"\emptyset",
    "…": r"\dots", "⋯": r"\cdots", "⋮": r"\vdots", "⋱": r"\ddots",
    "†": r"\dagger", "‡": r"\ddagger", "§": r"\S", "¶": r"\P",
    "ℓ": r"\ell", "ℏ": r"\hbar", "℘": r"\wp", "ℵ": r"\aleph",
    "′": "'", "≔": r"\coloneqq", "≜": r"\triangleq",
    "□": r"\square", "∎": r"\blacksquare", "•": r"\bullet",
    "↑": r"\uparrow", "↓": r"\downarrow", "⇌": r"\rightleftharpoons",
    "⌊": r"\lfloor", "⌋": r"\rfloor", "⌈": r"\lceil", "⌉": r"\rceil",
    "⟨": r"\langle", "⟩": r"\rangle", "‖": r"\|", "−": "-",
    "\u2003": r"\qquad", "\u2002": r"\quad", "\u2009": r"\,", "\u00a0": "~",
})
_REV_BB: Dict[str, str] = {v: k for k, v in _BB.items()}
_REV_FRAK: Dict[str, str] = {v: k for k, v in _FRAK.items()}
_REV_CAL: Dict[str, str] = {v: k for k, v in _CAL.items()}
_REV_SCR_LOWER: Dict[str, str] = {v: k for k, v in _SCR.items() if k.islower()}


def _local_tag(el) -> str:
    tag = getattr(el, "tag", "")
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _get_omml_attr(el, attr_name: str, default: str = "") -> str:
    if el is None:
        return default
    for k, v in el.attrib.items():
        local_k = k.rsplit("}", 1)[1] if "}" in k else k
        if local_k == attr_name:
            return v
    return default


def _find_child(el, local_name: str):
    if el is None:
        return None
    for ch in el:
        if _local_tag(ch) == local_name:
            return ch
    return None


def _findall_children(el, local_name: str) -> list:
    if el is None:
        return []
    return [ch for ch in el if _local_tag(ch) == local_name]


def _needs_script_braces(tex: str) -> str:
    s = tex.strip()
    if not s:
        return ""
    if len(s) == 1 and s.isalnum():
        return s
    return f"{{{s}}}"


def _convert_run_text_to_latex(raw: str, *, is_upright: bool = False, sty: str = "") -> str:
    """Convert Unicode text inside `<m:r><m:t>` back into clean LaTeX."""
    if not raw:
        return ""
    stripped = raw.strip()
    lead_sp = " " if raw and raw[0].isspace() and stripped else ""
    trail_sp = " " if raw and raw[-1].isspace() and stripped else ""

    if not stripped:
        if "\u2003" in raw:
            return r"\qquad "
        if "\u2002" in raw:
            return r"\quad "
        if "\u2009" in raw:
            return r"\,"
        return " "

    # Check single-run mathematical alphabets (e.g. ℝ, 𝔤, 𝒜, ℒ)
    if all(ch in _REV_BB for ch in stripped):
        inner = "".join(_REV_BB[ch] for ch in stripped)
        core = rf"\mathbb{{{inner}}}"
        return f"{lead_sp}{core}{trail_sp}"
    if all(ch in _REV_FRAK for ch in stripped):
        inner = "".join(_REV_FRAK[ch] for ch in stripped)
        core = rf"\mathfrak{{{inner}}}"
        return f"{lead_sp}{core}{trail_sp}"
    if all(ch in _REV_CAL for ch in stripped):
        inner = "".join(_REV_CAL[ch] for ch in stripped)
        core = rf"\mathcal{{{inner}}}"
        return f"{lead_sp}{core}{trail_sp}"
    if all(ch in _REV_SCR_LOWER for ch in stripped):
        inner = "".join(_REV_SCR_LOWER[ch] for ch in stripped)
        core = rf"\mathscr{{{inner}}}"
        return f"{lead_sp}{core}{trail_sp}"

    # Known upright standard functions
    if is_upright and stripped in _FUNCS:
        core = f"\\{stripped}"
        return f"{lead_sp}{core}{trail_sp}"

    # Convert individual Unicode symbols
    out_parts: List[str] = []
    idx = 0
    n = len(stripped)
    while idx < n:
        ch = stripped[idx]
        if ch in _REV_BB:
            out_parts.append(rf"\mathbb{{{_REV_BB[ch]}}}")
        elif ch in _REV_FRAK:
            out_parts.append(rf"\mathfrak{{{_REV_FRAK[ch]}}}")
        elif ch in _REV_CAL:
            out_parts.append(rf"\mathcal{{{_REV_CAL[ch]}}}")
        elif ch in _REV_SCR_LOWER:
            out_parts.append(rf"\mathscr{{{_REV_SCR_LOWER[ch]}}}")
        elif ch in _REV_SYMBOL_MAP:
            tok = _REV_SYMBOL_MAP[ch]
            if tok.startswith("\\") and idx + 1 < n and stripped[idx + 1].isalpha():
                tok += " "
            out_parts.append(tok)
        else:
            out_parts.append(ch)
        idx += 1

    core = "".join(out_parts)
    if sty == "bi":
        core = rf"\bm{{{core}}}"
    elif sty == "b":
        core = rf"\mathbf{{{core}}}"
    elif is_upright and len(stripped) > 1 and stripped.replace(" ", "").isalpha() and stripped not in _FUNCS:
        # Preserve multi-letter upright prose labels (e.g. `if`, `def`, `otherwise`) cleanly
        if any(c.islower() for c in stripped):
            core = rf"\text{{{core}}}"
        else:
            core = rf"\mathrm{{{core}}}"
    return f"{lead_sp}{core}{trail_sp}"


def _is_atomic_latex_base(base_s: str) -> bool:
    if len(base_s) <= 1:
        return True
    if re.fullmatch(r"\\[a-zA-Z]+", base_s):
        return True
    if base_s.startswith("{") and base_s.endswith("}"):
        inner, end_p = extract_balanced_arg(base_s, 0)
        return inner is not None and end_p == len(base_s)
    return False


def _convert_omml_elem(el, *, in_substack: bool = False) -> str:
    cur_depth = getattr(_OMML_DEPTH_TLS, "rev_depth", 0)
    if cur_depth >= _MAX_OMML_DEPTH:
        return ""
    _OMML_DEPTH_TLS.rev_depth = cur_depth + 1
    try:
        return _convert_omml_elem_impl(el, in_substack=in_substack)
    finally:
        _OMML_DEPTH_TLS.rev_depth = cur_depth


def _convert_omml_elem_impl(el, *, in_substack: bool = False) -> str:
    tag = _local_tag(el)
    if not tag:
        return ""

    if tag in ("oMathPara", "oMath", "e", "num", "den", "sub", "sup", "lim", "deg", "fName", "box", "phant"):
        parts: List[str] = []
        for ch in el:
            lt = _local_tag(ch)
            if lt.endswith("Pr"):
                continue
            piece = _convert_omml_elem(ch, in_substack=(in_substack and tag in ("sub", "sup", "e")))
            if piece:
                parts.append(piece)
        return _join_latex_tokens(parts)

    if tag == "r":
        rpr = _find_child(el, "rPr")
        has_aln = _find_child(rpr, "aln") is not None if rpr is not None else False
        is_nor = _find_child(rpr, "nor") is not None if rpr is not None else False
        sty_el = _find_child(rpr, "sty") if rpr is not None else None
        sty = _get_omml_attr(sty_el, "val", "") if sty_el is not None else ""
        t_parts = []
        for ch in el:
            if _local_tag(ch) == "t" and ch.text:
                t_parts.append(ch.text)
        raw_txt = "".join(t_parts)
        converted = _convert_run_text_to_latex(raw_txt, is_upright=is_nor, sty=sty)
        if has_aln:
            stripped_conv = converted.lstrip()
            if not stripped_conv:
                return " & "
            if stripped_conv[0] in ("=", "<", ">", "+", "-"):
                return f" &{stripped_conv}"
            return f" & {stripped_conv}"
        return converted

    if tag == "f":
        fpr = _find_child(el, "fPr")
        ftype_el = _find_child(fpr, "type") if fpr is not None else None
        ftype = _get_omml_attr(ftype_el, "val", "bar")
        num_s = _convert_omml_elem(_find_child(el, "num")).strip()
        den_s = _convert_omml_elem(_find_child(el, "den")).strip()
        if ftype == "noBar":
            return rf"\binom{{{num_s}}}{{{den_s}}}"
        return rf"\frac{{{num_s}}}{{{den_s}}}"

    if tag == "rad":
        rpr = _find_child(el, "radPr")
        deg_hide = _get_omml_attr(_find_child(rpr, "degHide"), "val", "0") if rpr is not None else "0"
        deg_el = _find_child(el, "deg")
        deg_s = _convert_omml_elem(deg_el).strip() if (deg_el is not None and deg_hide != "1") else ""
        body_s = _convert_omml_elem(_find_child(el, "e")).strip()
        if deg_s:
            return rf"\sqrt[{deg_s}]{{{body_s}}}"
        return rf"\sqrt{{{body_s}}}"

    if tag == "sSup":
        base_s = _convert_omml_elem(_find_child(el, "e")).strip()
        sup_s = _convert_omml_elem(_find_child(el, "sup")).strip()
        if not _is_atomic_latex_base(base_s):
            base_s = f"{{{base_s}}}"
        return f"{base_s}^{_needs_script_braces(sup_s)}" if sup_s else base_s

    if tag == "sSub":
        base_s = _convert_omml_elem(_find_child(el, "e")).strip()
        sub_s = _convert_omml_elem(_find_child(el, "sub")).strip()
        if not _is_atomic_latex_base(base_s):
            base_s = f"{{{base_s}}}"
        return f"{base_s}_{_needs_script_braces(sub_s)}" if sub_s else base_s

    if tag == "sSubSup":
        base_s = _convert_omml_elem(_find_child(el, "e")).strip()
        sub_s = _convert_omml_elem(_find_child(el, "sub")).strip()
        sup_s = _convert_omml_elem(_find_child(el, "sup")).strip()
        if not _is_atomic_latex_base(base_s):
            base_s = f"{{{base_s}}}"
        out = base_s
        if sub_s:
            out += f"_{_needs_script_braces(sub_s)}"
        if sup_s:
            out += f"^{_needs_script_braces(sup_s)}"
        return out

    if tag == "sPre":
        sub_s = _convert_omml_elem(_find_child(el, "sub")).strip()
        sup_s = _convert_omml_elem(_find_child(el, "sup")).strip()
        base_s = _convert_omml_elem(_find_child(el, "e")).strip()
        return rf"\prescript{{{sup_s}}}{{{sub_s}}}{{{base_s}}}"

    if tag == "nary":
        npr = _find_child(el, "naryPr")
        chr_el = _find_child(npr, "chr") if npr is not None else None
        # ISO/IEC 29500 default nary chr when omitted is integral sign
        sym = _get_omml_attr(chr_el, "val", "∫") if chr_el is not None else "∫"
        op_tex = _REV_NARY.get(sym, r"\int")
        sub_hide = _get_omml_attr(_find_child(npr, "subHide"), "val", "0") if npr is not None else "0"
        sup_hide = _get_omml_attr(_find_child(npr, "supHide"), "val", "0") if npr is not None else "0"
        sub_el = _find_child(el, "sub")
        sup_el = _find_child(el, "sup")
        sub_s = _convert_omml_elem(sub_el, in_substack=True).strip() if (sub_el is not None and sub_hide != "1") else ""
        sup_s = _convert_omml_elem(sup_el, in_substack=True).strip() if (sup_el is not None and sup_hide != "1") else ""
        body_s = _convert_omml_elem(_find_child(el, "e")).strip()
        out = op_tex
        if sub_s:
            out += f"_{_needs_script_braces(sub_s)}"
        if sup_s:
            out += f"^{_needs_script_braces(sup_s)}"
        if body_s:
            out += f" {body_s}"
        return out

    if tag == "d":
        dpr = _find_child(el, "dPr")
        beg_el = _find_child(dpr, "begChr") if dpr is not None else None
        end_el = _find_child(dpr, "endChr") if dpr is not None else None
        sep_el = _find_child(dpr, "sepChr") if dpr is not None else None
        beg = _get_omml_attr(beg_el, "val", "(") if beg_el is not None else "("
        end = _get_omml_attr(end_el, "val", ")") if end_el is not None else ")"
        sep = _get_omml_attr(sep_el, "val", "|") if sep_el is not None else "|"
        e_children = _findall_children(el, "e")

        if len(e_children) == 1:
            e0 = e_children[0]
            content_nodes = [c for c in e0 if not _local_tag(c).endswith("Pr")]
            if len(content_nodes) == 1:
                only = content_nodes[0]
                only_tag = _local_tag(only)
                # Barless fraction inside () -> \binom{n}{k}
                if only_tag == "f" and beg == "(" and end == ")":
                    fpr = _find_child(only, "fPr")
                    ftype = _get_omml_attr(_find_child(fpr, "type"), "val", "bar") if fpr is not None else "bar"
                    if ftype == "noBar":
                        return _convert_omml_elem(only)
                # Matrix inside delimiters -> pmatrix/bmatrix/vmatrix/Bmatrix/Vmatrix
                if only_tag == "m" and (beg, end) in _REV_DELIM_TO_ENV:
                    return _convert_matrix_elem(only, _REV_DELIM_TO_ENV[(beg, end)])
                # Equation array inside left { with empty right -> cases (or empty left with right } -> rcases)
                if only_tag == "eqArr" and ((beg == "{" and end == "") or (beg == "" and end == "}")):
                    env_c = "cases" if beg == "{" else "rcases"
                    rows = [
                        _normalize_eqarr_row_latex(_convert_omml_elem(r), is_cases=True)
                        for r in _findall_children(only, "e")
                    ]
                    rows = [r for r in rows if r]
                    return rf"\begin{{{env_c}}} " + r" \\ ".join(rows) + rf" \end{{{env_c}}}"

            inner_s = _convert_omml_elem(e0).strip()
            if beg == "⟨" and end == "|":
                return rf"\bra{{{inner_s}}}"
            if beg == "|" and end == "⟩":
                return rf"\ket{{{inner_s}}}"
            beg_tex = _REV_DELIM_TO_TEX.get(beg, beg or ".")
            end_tex = _REV_DELIM_TO_TEX.get(end, end or ".")
            return rf"\left{beg_tex} {inner_s} \right{end_tex}"

        # Multiple <m:e> elements separated by sepChr
        part_strs = [_convert_omml_elem(ec).strip() for ec in e_children]
        if beg == "⟨" and end == "⟩" and sep == "|":
            return rf"\braket{{{'|'.join(part_strs)}}}"
        beg_tex = _REV_DELIM_TO_TEX.get(beg, beg or ".")
        end_tex = _REV_DELIM_TO_TEX.get(end, end or ".")
        sep_tex = _REV_DELIM_TO_TEX.get(sep, sep or "|")
        joined = f" \\middle{sep_tex} ".join(part_strs)
        return rf"\left{beg_tex} {joined} \right{end_tex}"

    if tag == "m":
        return _convert_matrix_elem(el, "matrix")

    if tag == "acc":
        apr = _find_child(el, "accPr")
        chr_el = _find_child(apr, "chr") if apr is not None else None
        acc_ch = _get_omml_attr(chr_el, "val", "\u0302") if chr_el is not None else "\u0302"
        cmd = _REV_ACCENT.get(acc_ch, r"\hat")
        body_s = _convert_omml_elem(_find_child(el, "e")).strip()
        return f"{cmd}{{{body_s}}}"

    if tag == "bar":
        bpr = _find_child(el, "barPr")
        pos_el = _find_child(bpr, "pos") if bpr is not None else None
        pos_val = _get_omml_attr(pos_el, "val", "top") if pos_el is not None else "top"
        body_s = _convert_omml_elem(_find_child(el, "e")).strip()
        cmd = r"\underline" if pos_val == "bot" else r"\overline"
        return f"{cmd}{{{body_s}}}"

    if tag == "borderBox":
        body_s = _convert_omml_elem(_find_child(el, "e")).strip()
        return rf"\boxed{{{body_s}}}"

    if tag == "groupChr":
        gpr = _find_child(el, "groupChrPr")
        gch = _get_omml_attr(_find_child(gpr, "chr"), "val", "\u23df") if gpr is not None else "\u23df"
        body_s = _convert_omml_elem(_find_child(el, "e")).strip()
        if gch == "\u23de":
            return rf"\overbrace{{{body_s}}}"
        if gch == "\u23df":
            return rf"\underbrace{{{body_s}}}"
        return body_s

    if tag == "limUpp":
        e_el = _find_child(el, "e")
        lim_s = _convert_omml_elem(_find_child(el, "lim")).strip()
        content_nodes = [c for c in (e_el if e_el is not None else []) if not _local_tag(c).endswith("Pr")]
        if len(content_nodes) == 1 and _local_tag(content_nodes[0]) == "groupChr":
            base_s = _convert_omml_elem(content_nodes[0]).strip()
            return f"{base_s}^{{{lim_s}}}"
        base_s = _convert_omml_elem(e_el).strip()
        return rf"\overset{{{lim_s}}}{{{base_s}}}"

    if tag == "limLow":
        e_el = _find_child(el, "e")
        lim_s = _convert_omml_elem(_find_child(el, "lim"), in_substack=True).strip()
        content_nodes = [c for c in (e_el if e_el is not None else []) if not _local_tag(c).endswith("Pr")]
        if len(content_nodes) == 1 and _local_tag(content_nodes[0]) == "groupChr":
            base_s = _convert_omml_elem(content_nodes[0]).strip()
            return f"{base_s}_{{{lim_s}}}"
        base_s = _convert_omml_elem(e_el).strip()
        bare_base = base_s.lstrip("\\")
        if bare_base in _LIM_FUNCS:
            return f"\\{bare_base}_{{{lim_s}}}"
        return rf"\underset{{{lim_s}}}{{{base_s}}}"

    if tag == "func":
        fname_s = _convert_omml_elem(_find_child(el, "fName")).strip()
        arg_s = _convert_omml_elem(_find_child(el, "e")).strip()
        bare = fname_s.lstrip("\\")
        if fname_s.startswith("\\"):
            fn_tex = fname_s
        elif bare in _FUNCS:
            fn_tex = f"\\{bare}"
        else:
            fn_tex = rf"\operatorname{{{fname_s}}}"
        return f"{fn_tex} {arg_s}".strip()

    if tag == "eqArr":
        rows = [_normalize_eqarr_row_latex(_convert_omml_elem(r), is_cases=False) for r in _findall_children(el, "e")]
        rows = [r for r in rows if r]
        if not rows:
            return ""
        if in_substack:
            return r"\substack{" + r" \\ ".join(rows) + "}"
        return r"\begin{aligned} " + r" \\ ".join(rows) + r" \end{aligned}"

    # Fallback: recurse into any child elements
    fallback_parts = [_convert_omml_elem(ch, in_substack=in_substack) for ch in el]
    return _join_latex_tokens([p for p in fallback_parts if p])


def _normalize_eqarr_row_latex(row_tex: str, *, is_cases: bool = False) -> str:
    """Normalize alignment column spacers inside `<m:eqArr>` rows for idempotent LaTeX round-trip."""
    s = (row_tex or "").strip()
    if not s:
        return ""
    s = re.sub(r"\s*\\qquad\s*&\s*", " & ", s)
    if is_cases:
        s = re.sub(r"\s*&\s*", " & ", s)
        if " & " not in s and r"\qquad" in s:
            s = re.sub(r"\s*\\qquad\s*", " & ", s, count=1)
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip()


def omml_eqarr_rows_to_latex(omml_element: Union[etree._Element, ET.Element]) -> Optional[List[str]]:
    """If `omml_element` (`<m:oMathPara>` or `<m:oMath>`) wraps a top-level `<m:eqArr>`, return its row LaTeX list."""
    if omml_element is None:
        return None
    cur = omml_element
    if _local_tag(cur) == "oMathPara":
        om = _find_child(cur, "oMath")
        if om is None:
            return None
        cur = om
    if _local_tag(cur) != "oMath":
        return None
    content_nodes = [ch for ch in cur if not _local_tag(ch).endswith("Pr")]
    if len(content_nodes) != 1 or _local_tag(content_nodes[0]) != "eqArr":
        return None
    rows = [
        _normalize_eqarr_row_latex(_convert_omml_elem(r), is_cases=False)
        for r in _findall_children(content_nodes[0], "e")
    ]
    rows = [r for r in rows if r]
    return rows if rows else None


def _convert_matrix_elem(mat_el, env_name: str) -> str:
    rows_tex: List[str] = []
    for mr in _findall_children(mat_el, "mr"):
        cells = [_convert_omml_elem(cell).strip() for cell in _findall_children(mr, "e")]
        rows_tex.append(" & ".join(cells))
    return rf"\begin{{{env_name}}} " + r" \\ ".join(rows_tex) + rf" \end{{{env_name}}}"


def _join_latex_tokens(parts: List[str]) -> str:
    """Join LaTeX fragments cleanly while preventing adjacent `\\cmd` + alpha collisions."""
    out: List[str] = []
    for p in parts:
        if not p:
            continue
        if out:
            prev = out[-1]
            if (
                prev
                and re.search(r"\\[a-zA-Z]+$", prev)
                and p[0].isalpha()
            ):
                out.append(" ")
        out.append(p)
    joined = "".join(out)
    joined = re.sub(r"[ \t]{2,}", " ", joined)
    return joined.strip()


def omml_to_latex(omml_element_or_xml: Union[str, etree._Element, ET.Element]) -> str:
    """Convert an ISO/IEC 29500 Word OMML `<m:oMath>` or `<m:oMathPara>` XML tree/string back to LaTeX."""
    if omml_element_or_xml is None:
        return ""
    if isinstance(omml_element_or_xml, (bytes, bytearray)):
        omml_element_or_xml = omml_element_or_xml.decode("utf-8", errors="replace")
    if isinstance(omml_element_or_xml, str):
        raw = _strip_xml_illegal_chars(omml_element_or_xml).strip()
        if not raw:
            return ""
        # Reject DTD / entity expansion payloads before parsing and disable lxml
        # entity resolution + network access to neutralize XXE and billion-laughs attacks.
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", raw, re.IGNORECASE):
            return ""
        raw_no_decl = re.sub(r"^\s*<\?xml\b[^?]*\?>\s*", "", raw, count=1)
        parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True, huge_tree=False)
        try:
            el = etree.fromstring(raw_no_decl.encode("utf-8"), parser=parser)
        except Exception:
            try:
                wrapped = f'<root xmlns:m="{OMML_NS}" xmlns:w="{W_NS}">{raw_no_decl}</root>'
                root = etree.fromstring(wrapped.encode("utf-8"), parser=parser)
                el = root[0] if len(root) else root
            except Exception:
                return ""
    else:
        el = omml_element_or_xml

    res = _convert_omml_elem(el)
    return res.strip()
