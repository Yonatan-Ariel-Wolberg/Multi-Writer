r"""
Multi-Writer — TeXAtelier: Inline LaTeX Math Run Extractor & Unicode Engine
==============================================================================
Module:       multiwriter.parser.math_extractor
Layer:        Dual-Engine Compiler — Inline Math Parser
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (`re`, `typing`)

Purpose:
    Converts inline LaTeX math expressions (`$...$`) into structured OpenXML
    run dictionaries supporting nested `\frac`, `\sqrt[n]{x}`, Greek/calculus/
    set Unicode symbols, blackboard/calligraphic fonts, and sub/superscripts.

Security & Rootless Invariants:
    - Pure-stdlib linear scanner using a single-pass longest-first regex with
      alphabetic boundaries (so `\in` never splits `\infty`/`\int`) and
      escaped-underscore sentinels (`\_`).

Key Exports:
    - `is_complex_inline_math`, `unwrap_latex_fractions`,
      `unwrap_latex_sqrts`, `parse_math_to_runs`
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple


_SUPERSCRIPT_MAP = {
    "0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴",
    "5": "⁵", "6": "⁶", "7": "⁷", "8": "⁸", "9": "⁹",
    "+": "⁺", "-": "⁻", "=": "⁼", "(": "⁽", ")": "⁾",
    "n": "ⁿ", "i": "ⁱ",
}

_INLINE_MACRO_MAP: Dict[str, str] = {
    # Greek lowercase
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ",
    "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ", "eta": "η",
    "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ",
    "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ",
    "pi": "π", "varpi": "ϖ", "rho": "ρ", "varrho": "ϱ",
    "sigma": "σ", "varsigma": "ς", "tau": "τ", "upsilon": "υ",
    "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    # Greek uppercase
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ",
    "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Upsilon": "Υ",
    "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
    # Calculus & n-ary operators
    "int": "∫", "iint": "∬", "iiint": "∭", "oint": "∮",
    "partial": "∂", "nabla": "∇",
    "sum": "∑", "prod": "∏", "coprod": "∐",
    "bigcup": "⋃", "bigcap": "⋂", "bigoplus": "⨁", "bigotimes": "⨂",
    # Relations & set operators
    "geq": "≥", "ge": "≥", "leq": "≤", "le": "≤",
    "neq": "≠", "ne": "≠", "neg": "¬", "lnot": "¬",
    "pm": "±", "mp": "∓", "times": "×", "div": "÷", "cdot": "·",
    "approx": "≈", "equiv": "≡", "simeq": "≃", "sim": "~", "propto": "∝",
    "gg": "≫", "ll": "≪",
    "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇",
    "cup": "∪", "cap": "∩", "setminus": "∖", "emptyset": "∅", "varnothing": "∅",
    "in": "∈", "notin": "∉", "ni": "∋",
    "forall": "∀", "exists": "∃", "infty": "∞",
    # Arrows
    "to": "→", "rightarrow": "→", "leftarrow": "←", "leftrightarrow": "⇔",
    "implies": "⇒", "Rightarrow": "⇒", "Leftarrow": "⇐",
    "iff": "⇔", "Longleftrightarrow": "⇔", "mapsto": "↦", "hookrightarrow": "↪",
    "uparrow": "↑", "downarrow": "↓",
    # Logic & misc symbols
    "dots": "…", "ldots": "…", "cdots": "⋯", "vdots": "⋮", "ddots": "⋱",
    "dotsb": "⋯", "dotsc": "…", "dotsi": "⋯", "dotsm": "⋯", "dotso": "…",
    "lor": "∨", "land": "∧", "vee": "∨", "wedge": "∧",
    "dagger": "†", "ddagger": "‡", "dag": "†", "ddag": "‡",
    "S": "§", "mathsection": "§", "P": "¶", "mathparagraph": "¶",
    "ell": "ℓ", "hbar": "ℏ", "wp": "℘", "Re": "ℜ", "Im": "ℑ", "aleph": "ℵ",
    "bullet": "•", "ast": "*", "degree": "°", "checkmark": "✓",
    "circ": "∘", "oplus": "⊕", "otimes": "⊗", "perp": "⊥", "parallel": "∥",
    "mid": "|", "prime": "′", "star": "★", "colon": ":",
    "coloneqq": "≔", "triangleq": "≜", "preceq": "≼", "succeq": "≽",
    "angle": "∠", "triangle": "△", "square": "□", "blacksquare": "∎", "qed": "∎",
    "top": "⊤", "bot": "⊥", "models": "⊨", "vdash": "⊢",
    "therefore": "∴", "because": "∵",
    "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉",
    "langle": "⟨", "rangle": "⟩",
    # Standard math functions
    "log": "log", "ln": "ln", "exp": "exp", "max": "max", "min": "min",
    "sup": "sup", "inf": "inf", "lim": "lim", "arg": "arg", "det": "det",
    "argmax": "argmax", "argmin": "argmin", "diag": "diag",
    "Var": "Var", "Cov": "Cov", "Corr": "Corr", "logit": "logit",
    "clip": "clip", "sign": "sign", "sgn": "sgn",
    "sin": "sin", "cos": "cos", "tan": "tan", "Pr": "Pr",
    # Spacing & sizing no-ops
    "qquad": "  ", "quad": " ", "enspace": " ", "thinspace": " ", "negthinspace": "",
    "left": "", "right": "",
    "bigl": "", "bigr": "", "Bigl": "", "Bigr": "",
    "biggl": "", "biggr": "", "Biggl": "", "Biggr": "",
    "big": "", "Big": "", "bigg": "", "Bigg": "",
    "displaystyle": "", "textstyle": "", "scriptstyle": "", "scriptscriptstyle": "",
    "limits": "", "nolimits": "", "mathstrut": "", "strut": "", "relax": "",
}

# Single-pass longest-first macro pattern with strict alphabetic boundary so `\in` never matches `\infty`
_INLINE_MACRO_RE = re.compile(
    r"\\(" + "|".join(sorted(_INLINE_MACRO_MAP.keys(), key=len, reverse=True)) + r")(?![a-zA-Z])"
)

_BLACKBOARD_MAP = {
    "A": "𝔸", "B": "𝔹", "C": "ℂ", "D": "𝔻", "E": "𝔼", "F": "𝔽", "G": "𝔾",
    "H": "ℍ", "I": "𝕀", "J": "𝕁", "K": "𝕂", "L": "𝕃", "M": "𝕄", "N": "ℕ",
    "O": "𝕆", "P": "ℙ", "Q": "ℚ", "R": "ℝ", "S": "𝕊", "T": "𝕋", "U": "𝕌",
    "V": "𝕍", "W": "𝕎", "X": "𝕏", "Y": "𝕐", "Z": "ℤ",
    "0": "𝟘", "1": "𝟙", "2": "𝟚", "3": "𝟛", "4": "𝟜",
    "5": "𝟝", "6": "𝟞", "7": "𝟟", "8": "𝟠", "9": "𝟡", "k": "𝕜",
}
_CALLIGRAPHIC_MAP = {
    "A": "𝒜", "B": "ℬ", "C": "𝒞", "D": "𝒟", "E": "ℰ", "F": "ℱ", "G": "𝒢",
    "H": "ℋ", "I": "ℐ", "J": "𝒥", "K": "𝒦", "L": "ℒ", "M": "ℳ", "N": "𝒩",
    "O": "𝒪", "P": "𝒫", "Q": "𝒬", "R": "ℛ", "S": "𝒮", "T": "𝒯", "U": "𝒰",
    "V": "𝒱", "W": "𝒲", "X": "𝒳", "Y": "𝒴", "Z": "𝒵",
}
_SCRIPT_MAP = dict(_CALLIGRAPHIC_MAP)
_SCRIPT_MAP.update({
    "a": "𝒶", "b": "𝒷", "c": "𝒸", "d": "𝒹", "e": "ℯ", "f": "𝒻", "g": "ℊ",
    "h": "𝒽", "i": "𝒾", "j": "𝒿", "k": "𝓀", "l": "𝓁", "m": "𝓂", "n": "𝓃",
    "o": "ℴ", "p": "𝓅", "q": "𝓆", "r": "𝓇", "s": "𝓈", "t": "𝓉", "u": "𝓊",
    "v": "𝓋", "w": "𝓌", "x": "𝓍", "y": "𝓎", "z": "𝓏",
})
_FRAKTUR_MAP = {
    "A": "𝔄", "B": "𝔅", "C": "ℭ", "D": "𝔇", "E": "𝔈", "F": "𝔉", "G": "𝔊",
    "H": "ℌ", "I": "ℑ", "J": "𝔍", "K": "𝔎", "L": "𝔏", "M": "𝔐", "N": "𝔑",
    "O": "𝔒", "P": "𝔓", "Q": "𝔔", "R": "ℜ", "S": "𝔖", "T": "𝔗", "U": "𝔘",
    "V": "𝔙", "W": "𝔚", "X": "𝔛", "Y": "𝔜", "Z": "ℨ",
    "a": "𝔞", "b": "𝔟", "c": "𝔠", "d": "𝔡", "e": "𝔢", "f": "𝔣", "g": "𝔤",
    "h": "𝔥", "i": "𝔦", "j": "𝔧", "k": "𝔨", "l": "𝔩", "m": "𝔪", "n": "𝔫",
    "o": "𝔬", "p": "𝔭", "q": "𝔮", "r": "𝔯", "s": "𝔰", "t": "𝔱", "u": "𝔲",
    "v": "𝔳", "w": "𝔴", "x": "𝔵", "y": "𝔶", "z": "𝔷",
}
_SUBSCRIPT_MAP = {
    "0": "₀", "1": "₁", "2": "₂", "3": "₃", "4": "₄",
    "5": "₅", "6": "₆", "7": "₇", "8": "₈", "9": "₉",
    "+": "₊", "-": "₋", "=": "₌", "(": "₍", ")": "₎",
}
_SI_UNIT_PREFIXES = {
    "yocto": "y", "zepto": "z", "atto": "a", "femto": "f", "pico": "p",
    "nano": "n", "micro": "μ", "milli": "m", "centi": "c", "deci": "d",
    "deca": "da", "hecto": "h", "kilo": "k", "mega": "M", "giga": "G",
    "tera": "T", "peta": "P", "exa": "E",
}
_SI_UNIT_NAMES = {
    "metre": "m", "meter": "m", "gram": "g", "second": "s", "ampere": "A",
    "kelvin": "K", "mole": "mol", "candela": "cd", "hertz": "Hz",
    "newton": "N", "pascal": "Pa", "joule": "J", "watt": "W", "volt": "V",
    "ohm": "Ω", "celsius": "°C", "litre": "L", "liter": "L", "degree": "°",
    "percent": "%", "angstrom": "Å", "dalton": "Da", "basepair": "bp",
    "per": "/", "squared": "²", "cubed": "³",
}

_UPRIGHT_OP_CHARS = set("∫∬∭∮∑∏∐⋃⋂⨁⨂∂∇|")
_ACCENT_COMBINING_MAP: Dict[str, str] = {
    "bar": "\u0304",
    "overline": "\u0304",
    "hat": "\u0302",
    "widehat": "\u0302",
    "tilde": "\u0303",
    "widetilde": "\u0303",
    "vec": "\u20d7",
    "overrightarrow": "\u20d7",
    "dot": "\u0307",
    "ddot": "\u0308",
    "check": "\u030c",
    "breve": "\u0306",
    "acute": "\u0301",
    "grave": "\u0300",
}
_FONT_WRAPPER_CMDS = (
    "text", "mathrm", "mathbf", "mathit", "operatorname",
    "textrm", "textbf", "textit", "textsf", "texttt",
    "mathsf", "mathtt", "bm", "boldsymbol", "boxed",
    "mbox", "hbox", "mathbin", "mathrel", "mathord", "underline",
)
_COMBINING_MARKS = frozenset(
    ("\u0300", "\u0301", "\u0302", "\u0303", "\u0304", "\u0305", "\u0306", "\u0307", "\u0308", "\u030c", "\u20d7")
)
_SPECIAL_SYMBOL_BASES = (
    set(_BLACKBOARD_MAP.values())
    | set(_CALLIGRAPHIC_MAP.values())
    | set(_SCRIPT_MAP.values())
    | set(_FRAKTUR_MAP.values())
    | _UPRIGHT_OP_CHARS
    | {"ℓ", "ℏ", "℘", "ℜ", "ℑ", "ℵ"}
)

_COMPLEX_INLINE_MATH_RE = re.compile(
    r"(?:\\(?:d|t)?frac(?![a-zA-Z])|\\(?:d|t)?binom(?![a-zA-Z])|\\choose(?![a-zA-Z])"
    r"|\\sqrt(?![a-zA-Z])|\\(?:i{1,3}nt|oint|sum|prod|coprod|bigcup|bigcap|bigoplus|bigotimes)(?![a-zA-Z])"
    r"|\\begin\{|\\(?:overset|underset|stackrel|substack|boxed|prescript|underbrace|overbrace|overline|underline)(?![a-zA-Z])"
    r"|\\(?:ce|ch|SI|qty|si|unit|num|bra|ket|braket|Bra|Ket|Braket|DeclareMathOperator)(?![a-zA-Z])"
    r"|\\(?:left|middle)(?![a-zA-Z])|(?<!\\)[_^])"
)


def is_complex_inline_math(expr: str) -> bool:
    """Return True if an inline LaTeX expression requires native `<m:oMath>` rather than flat Unicode."""
    s = (expr or "").strip()
    if not s:
        return False
    return bool(_COMPLEX_INLINE_MATH_RE.search(s))


def _extract_balanced(text: str, open_idx: int, open_ch: str = "{", close_ch: str = "}"):
    n = len(text)
    if open_idx < 0 or open_idx >= n or text[open_idx] != open_ch:
        return None, open_idx
    depth = 1
    pos = open_idx + 1
    while pos < n and depth > 0:
        if text[pos] == "\\" and pos + 1 < n and text[pos + 1] in (open_ch, close_ch, "\\"):
            pos += 2
            continue
        if text[pos] == open_ch:
            depth += 1
        elif text[pos] == close_ch:
            depth -= 1
        pos += 1
    if depth != 0:
        return None, open_idx
    return text[open_idx + 1 : pos - 1], pos


def _extract_single_arg(text: str, start_idx: int) -> Tuple[Optional[str], int]:
    """Read either balanced `{...}`, a `\\cmd` token, or a single non-delimiter token."""
    n = len(text)
    cur = start_idx
    while cur < n and text[cur].isspace():
        cur += 1
    if cur >= n:
        return None, cur
    if text[cur] == "{":
        return _extract_balanced(text, cur, "{", "}")
    if text[cur] == "\\":
        m = re.match(r"\\[a-zA-Z]+", text[cur:])
        if m:
            return m.group(0), cur + len(m.group(0))
        if cur + 1 < n:
            return text[cur : cur + 2], cur + 2
        return None, cur
    if text[cur] in ("}", "&"):
        return None, cur
    return text[cur], cur + 1


def unwrap_latex_fractions(text: str) -> str:
    """Iteratively unwraps nested `\\frac{num}{den}`, unbraced `\\frac12`, and `\\binom{n}{k}`."""
    search_from = 0
    while True:
        m = re.search(r"\\(?:(?:d|t)?frac|(?:d|t)?binom)(?![a-zA-Z])", text[search_from:])
        if not m:
            break
        idx = search_from + m.start()
        cmd = m.group(0)
        cur = search_from + m.end()
        num, pos = _extract_single_arg(text, cur)
        if num is None:
            search_from = cur
            continue
        den, pos2 = _extract_single_arg(text, pos)
        if den is None:
            search_from = pos
            continue
        if "binom" in cmd:
            replacement = f"C({num}, {den})"
        else:
            replacement = f"({num})/({den})"
        text = text[:idx] + replacement + text[pos2:]
        search_from = idx
    return text


def _format_radical_degree(deg: str) -> str:
    d = deg.strip()
    if not d:
        return ""
    if all(ch in _SUPERSCRIPT_MAP for ch in d):
        return "".join(_SUPERSCRIPT_MAP[ch] for ch in d)
    return f"({d})"


def unwrap_latex_sqrts(text: str) -> str:
    """Iteratively unwraps nested `\\sqrt{x}`, `\\sqrt[n]{x}`, and unbraced `\\sqrt2`."""
    search_from = 0
    while True:
        m = re.search(r"\\sqrt(?![a-zA-Z])", text[search_from:])
        if not m:
            break
        idx = search_from + m.start()
        cur = search_from + m.end()
        while cur < len(text) and text[cur].isspace():
            cur += 1

        deg_prefix = ""
        if cur < len(text) and text[cur] == "[":
            deg_inner, after_deg = _extract_balanced(text, cur, "[", "]")
            if deg_inner is not None:
                deg_prefix = _format_radical_degree(deg_inner)
                cur = after_deg
                while cur < len(text) and text[cur].isspace():
                    cur += 1

        content, pos = _extract_single_arg(text, cur)
        if content is None:
            search_from = cur
            continue
        replacement = f"{deg_prefix}√({content})"
        text = text[:idx] + replacement + text[pos:]
        search_from = idx
    return text


def _expand_scientific_inline_macros(text: str) -> str:
    """Expand `\\ce`, `\\SI`, `\\num`, `\\bra`, `\\ket`, `\\braket`, `\\prescript`, `\\overset`, `\\underset`, `\\stackrel`, `{n \\choose k}`."""
    s = text
    # {n \choose k}
    s = re.sub(r"\{([^{}]+?)\\choose(?![a-zA-Z])([^{}]+?)\}", lambda m: f"C({m.group(1).strip()}, {m.group(2).strip()})", s)
    # \DeclareMathOperator(*){cmd}{body}
    ops: Dict[str, str] = {}
    def _collect_op(m):
        cmd_nm = m.group(1).strip().lstrip("\\")
        body = m.group(2).strip()
        if cmd_nm:
            ops[cmd_nm] = body
        return ""
    s = re.sub(r"\\DeclareMathOperator\*?\s*\{\\?([a-zA-Z]+)\}\s*\{([^{}]*)\}", _collect_op, s)
    for op_name, op_body in ops.items():
        s = re.sub(rf"\\{re.escape(op_name)}(?![a-zA-Z])", op_body, s)

    # \prescript{a}{b}{X}
    def _unwrap_prescript(src: str) -> str:
        pat = re.compile(r"\\prescript(?![a-zA-Z])")
        pos = 0
        while True:
            m = pat.search(src, pos)
            if not m:
                break
            a1, p1 = _extract_single_arg(src, m.end())
            a2, p2 = _extract_single_arg(src, p1) if a1 is not None else (None, p1)
            a3, p3 = _extract_single_arg(src, p2) if a2 is not None else (None, p2)
            if a1 is not None and a2 is not None and a3 is not None:
                sup_s = "".join(_SUPERSCRIPT_MAP.get(c, c) for c in a1.strip())
                sub_s = "".join(_SUBSCRIPT_MAP.get(c, c) for c in a2.strip())
                rep = f"{sup_s}{sub_s}{a3}"
                src = src[: m.start()] + rep + src[p3:]
                pos = m.start() + len(rep)
            else:
                pos = m.end()
        return src
    s = _unwrap_prescript(s)

    # \overset / \underset / \stackrel
    def _unwrap_two_arg(src: str, names: Tuple[str, ...], fmt) -> str:
        pat = re.compile(r"\\(" + "|".join(names) + r")(?![a-zA-Z])")
        pos = 0
        while True:
            m = pat.search(src, pos)
            if not m:
                break
            a1, p1 = _extract_single_arg(src, m.end())
            a2, p2 = _extract_single_arg(src, p1) if a1 is not None else (None, p1)
            if a1 is not None and a2 is not None:
                rep = fmt(m.group(1), a1, a2)
                src = src[: m.start()] + rep + src[p2:]
                pos = m.start() + len(rep)
            else:
                pos = m.end()
        return src

    s = _unwrap_two_arg(s, ("overset", "stackrel"), lambda _c, top, base: f"{base}[{top}]")
    s = _unwrap_two_arg(s, ("underset",), lambda _c, bot, base: f"{base}_{{{bot}}}")
    s = _unwrap_two_arg(
        s,
        ("SI", "qty"),
        lambda _c, val, unit: f"{_format_si_num(val)}\u2009{_format_si_unit(unit)}",
    )
    s = _unwrap_balanced_cmd(s, ("num",), lambda _c, inner: _format_si_num(inner))
    s = _unwrap_balanced_cmd(s, ("si", "unit"), lambda _c, inner: _format_si_unit(inner))
    s = _unwrap_balanced_cmd(s, ("ce", "ch"), lambda _c, inner: _format_mhchem_inline(inner))
    s = _unwrap_balanced_cmd(s, ("bra", "Bra"), lambda _c, inner: f"⟨{inner}|")
    s = _unwrap_balanced_cmd(s, ("ket", "Ket"), lambda _c, inner: f"|{inner}⟩")
    s = _unwrap_balanced_cmd(s, ("braket", "Braket"), lambda _c, inner: f"⟨{inner}⟩")
    s = _unwrap_balanced_cmd(s, ("substack",), lambda _c, inner: inner.replace(r"\\", ", "))
    return s


def _format_si_num(raw: str) -> str:
    s = (raw or "").strip()
    m = re.match(r"^([+-]?\d+(?:[.,]\d+)?)[eE]([+-]?\d+)$", s)
    if m:
        exp_s = "".join(_SUPERSCRIPT_MAP.get(c, c) for c in m.group(2).lstrip("+"))
        return f"{m.group(1)} × 10{exp_s}"
    return s


def _format_si_unit(raw: str) -> str:
    def _sub(m):
        tok = m.group(1)
        if tok in _SI_UNIT_PREFIXES:
            return _SI_UNIT_PREFIXES[tok]
        return _SI_UNIT_NAMES.get(tok, tok)
    return re.sub(r"\\([a-zA-Z]+)", _sub, (raw or "").strip()).replace(" ", "")


def _format_mhchem_inline(raw: str) -> str:
    s = (raw or "").strip()
    s = s.replace("<=>", " ⇌ ").replace("<->", " ⇌ ").replace("->", " → ").replace("<-", " ← ")
    s = re.sub(r"\^\{([^{}]+)\}", lambda m: "".join(_SUPERSCRIPT_MAP.get(c, c) for c in m.group(1)), s)
    s = re.sub(r"(?<=[A-Za-z)\]])(\d+)", lambda m: "".join(_SUBSCRIPT_MAP.get(c, c) for c in m.group(1)), s)
    return s


def _strip_color_cmds_in_math(text: str) -> str:
    """Consume \\color, \\pagecolor, \\textcolor, \\colorbox, and \\fcolorbox inside inline math."""
    pat = re.compile(r"\\(fcolorbox|colorbox|textcolor|pagecolor|color)(?![a-zA-Z])")
    pos = 0
    while True:
        m = pat.search(text, pos)
        if not m:
            break
        cmd = m.group(1)
        idx = m.start()
        cur = m.end()
        n = len(text)
        while cur < n and text[cur].isspace():
            cur += 1
        if cur < n and text[cur] == "[":
            _, next_p = _extract_balanced(text, cur, "[", "]")
            if next_p > cur:
                cur = next_p
                while cur < n and text[cur].isspace():
                    cur += 1
        if cmd in ("color", "pagecolor"):
            arg, end_p = _extract_balanced(text, cur, "{", "}")
            if arg is not None:
                text = text[:idx] + text[end_p:]
                pos = idx
                continue
            pos = m.end()
            continue
        skip_args = 2 if cmd == "fcolorbox" else 1
        ok = True
        for _ in range(skip_args):
            while cur < n and text[cur].isspace():
                cur += 1
            a_skip, next_p = _extract_balanced(text, cur, "{", "}")
            if a_skip is None:
                ok = False
                break
            cur = next_p
        if not ok:
            pos = m.end()
            continue
        while cur < n and text[cur].isspace():
            cur += 1
        body, end_p = _extract_balanced(text, cur, "{", "}")
        if body is None:
            pos = m.end()
            continue
        text = text[:idx] + body + text[end_p:]
        pos = idx
    return text


def _unwrap_balanced_cmd(text: str, cmd_names: tuple, transform) -> str:
    """Iteratively unwrap balanced-brace single-argument LaTeX commands `\\cmd{body}`."""
    pat = re.compile(r"\\(" + "|".join(sorted(cmd_names, key=len, reverse=True)) + r")\*?(?![a-zA-Z])")
    for _ in range(8):
        changed = False
        pos = 0
        while True:
            m = pat.search(text, pos)
            if not m:
                break
            cmd = m.group(1)
            idx = m.start()
            cur = m.end()
            n = len(text)
            while cur < n and text[cur].isspace():
                cur += 1
            if cur < n and text[cur] == "{":
                inner, end_p = _extract_balanced(text, cur, "{", "}")
                if inner is not None:
                    rep = transform(cmd, inner)
                    text = text[:idx] + rep + text[end_p:]
                    pos = idx
                    changed = True
                    continue
            pos = m.end()
        if not changed:
            break
    return text


def _unwrap_accents(text: str) -> str:
    """Convert `\\hat{\\pi}`, `\\bar{\\eta}`, `\\overline{LR}`, etc. to clean Unicode combining marks."""
    pat = re.compile(r"\\(" + "|".join(sorted(_ACCENT_COMBINING_MAP.keys(), key=len, reverse=True)) + r")(?![a-zA-Z])")
    for _ in range(6):
        changed = False
        pos = 0
        while True:
            m = pat.search(text, pos)
            if not m:
                break
            cmd = m.group(1)
            mark = _ACCENT_COMBINING_MAP[cmd]
            idx = m.start()
            cur = m.end()
            n = len(text)
            while cur < n and text[cur].isspace():
                cur += 1
            if cur < n and text[cur] == "{":
                inner, end_p = _extract_balanced(text, cur, "{", "}")
                if inner is not None:
                    inner_s = inner.strip()
                    rep = (inner_s + mark) if inner_s else ""
                    text = text[:idx] + rep + text[end_p:]
                    pos = idx + len(rep)
                    changed = True
                    continue
            elif cur < n and text[cur] not in ("\\", "{", "}", "_", "^"):
                ch = text[cur]
                rep = ch + mark
                text = text[:idx] + rep + text[cur + 1 :]
                pos = idx + len(rep)
                changed = True
                continue
            pos = m.end()
        if not changed:
            break
    return text


def _split_trailing_base(buf: str):
    """Split optional math base token from the tail of `buf` ahead of `_` or `^`."""
    if not buf:
        return "", ""
    # Do not steal trailing whitespace; standalone `^{...}` after space has no base
    if buf[-1].isspace():
        return buf, ""

    # Balanced parenthesized group at end of buf, e.g. `(L2R_i - L2R̄)^2`
    if buf[-1] == ")":
        depth = 1
        j = len(buf) - 2
        while j >= 0 and depth > 0:
            if buf[j] == ")":
                depth += 1
            elif buf[j] == "(":
                depth -= 1
            j -= 1
        if depth == 0:
            return buf[: j + 1], buf[j + 1 :]

    # Trailing combining marks + single special symbol base (∫, ∑, 𝒮, ℤ, ℝ, |, ℓ)
    end_idx = len(buf)
    j = end_idx - 1
    while j >= 0 and buf[j] in _COMBINING_MARKS:
        j -= 1
    if j >= 0 and buf[j] in _SPECIAL_SYMBOL_BASES:
        return buf[:j], buf[j:]

    # Trailing alphanumeric / Greek / combining-mark identifier or number
    k = end_idx - 1
    while k >= 0 and (
        buf[k].isalnum()
        or buf[k] in _COMBINING_MARKS
        or ("\u0370" <= buf[k] <= "\u03ff")
    ):
        k -= 1
    if k + 1 < end_idx:
        return buf[: k + 1], buf[k + 1 :]

    return buf, ""


def _is_upright_base(base: str) -> bool:
    if not base:
        return True
    stripped = "".join(ch for ch in base if ch not in _COMBINING_MARKS)
    if not stripped:
        return True
    if len(stripped) == 1 and stripped in _SPECIAL_SYMBOL_BASES:
        return True
    return (len(stripped) > 1 and stripped.isalpha()) or stripped.isdigit() or stripped.startswith("(")


def _restore_math_sentinels(txt: str) -> str:
    return (
        txt.replace("{", "")
        .replace("}", "")
        .replace("XYZLEFTBRACEXYZ", "{")
        .replace("XYZRIGHTBRACEXYZ", "}")
        .replace("XYZLITERALUNDERSCOREXYZ", "_")
    )


def _clean_script_value(val: str) -> str:
    """Clean nested script tokens inside `{...}` so zero literal `{`, `}`, or `^` leak."""
    s = val.strip()
    if "^" in s:
        s = re.sub(
            r"\^\{([0-9+\-=()ni]+)\}|\^([0-9+\-=()ni])",
            lambda m: "".join(_SUPERSCRIPT_MAP.get(c, c) for c in (m.group(1) or m.group(2))),
            s,
        )
    return _restore_math_sentinels(s)


def parse_math_to_runs(m_str: str) -> List[Dict[str, Any]]:
    """Convert an inline LaTeX math string ($...$) into structured runs with sub/sup properties."""
    m_str = m_str.strip()
    if not m_str:
        return []

    # 1. Protect literal escaped underscores (\_) and set braces (\{ \}) with sentinels
    m_str = m_str.replace(r"\textunderscore{}", "XYZLITERALUNDERSCOREXYZ")
    m_str = m_str.replace(r"\textunderscore", "XYZLITERALUNDERSCOREXYZ")
    m_str = m_str.replace(r"\_", "XYZLITERALUNDERSCOREXYZ")
    m_str = m_str.replace(r"\{", "XYZLEFTBRACEXYZ")
    m_str = m_str.replace(r"\}", "XYZRIGHTBRACEXYZ")

    # 2. Strip LaTeX thousands-separator / punctuation grouping braces ({,}, {:}, digit{.}digit) & tie `~`
    m_str = m_str.replace("{,}", ",").replace("{:}", ":")
    m_str = re.sub(r"(?<=\d)\{\.\}(?=\d)", ".", m_str)
    m_str = re.sub(r"(?<!^)(?<!\s)~|~(?!$)(?!\s)", "\u00a0", m_str)

    # 3. Consume any color/box wrappers inside math mode
    m_str = _strip_color_cmds_in_math(m_str)

    # 3b. Expand scientific, braket, prescript, overset/underset, choose, and DeclareMathOperator macros
    m_str = _expand_scientific_inline_macros(m_str)

    # 4. Recursive fractions, binomials, and roots (including optional degree \sqrt[n]{x} and unbraced shorthands)
    m_str = unwrap_latex_fractions(m_str)
    m_str = unwrap_latex_sqrts(m_str)

    # 5. Balanced-brace blackboard bold, calligraphic, script, fraktur, and font/text wrappers
    m_str = _unwrap_balanced_cmd(
        m_str,
        ("mathbb",),
        lambda _cmd, inner: "".join(_BLACKBOARD_MAP.get(ch, ch) for ch in inner),
    )
    m_str = _unwrap_balanced_cmd(
        m_str,
        ("mathcal",),
        lambda _cmd, inner: "".join(_CALLIGRAPHIC_MAP.get(ch, ch) for ch in inner),
    )
    m_str = _unwrap_balanced_cmd(
        m_str,
        ("mathscr",),
        lambda _cmd, inner: "".join(_SCRIPT_MAP.get(ch, ch) for ch in inner),
    )
    m_str = _unwrap_balanced_cmd(
        m_str,
        ("mathfrak",),
        lambda _cmd, inner: "".join(_FRAKTUR_MAP.get(ch, ch) for ch in inner),
    )
    m_str = _unwrap_balanced_cmd(
        m_str,
        _FONT_WRAPPER_CMDS,
        lambda _cmd, inner: inner.replace("---", "—").replace("--", "–"),
    )
    m_str = m_str.replace("---", "—").replace("--", "–")

    # 6. Special compound shorthand tokens before single-pass macro substitution
    m_str = re.sub(r"\\chi\^2(?![0-9])", "χ²", m_str)
    m_str = re.sub(r"\\log_2(?![0-9])", "log₂", m_str)
    m_str = re.sub(r"\\log_\{10\}", "log₁₀", m_str)

    # 7. Single-pass longest-first word-boundary macro replacement (zero prefix corruption)
    m_str = _INLINE_MACRO_RE.sub(lambda m: _INLINE_MACRO_MAP[m.group(1)], m_str)

    # 8. Combining diacritics & overlines AFTER Greek/text unwrapping (\hat{\pi}, \bar{\eta}, \overline{LR})
    m_str = _unwrap_accents(m_str)

    # 9. Non-alphabetic TeX escapes & spacing
    for esc, rep in (
        (r"\,", " "), (r"\;", " "), (r"\:", " "), (r"\ ", " "), (r"\!", ""),
        (r"\%", "%"), (r"\&", "&"), (r"\#", "#"), (r"\$", "$"), (r"\|", "‖"),
    ):
        m_str = m_str.replace(esc, rep)

    # Cleanup leftover unknown LaTeX macro slashes
    m_str = re.sub(r"\\([a-zA-Z]+)", r"\1", m_str)

    # 10. Balanced linear scanner for ALL subscripts & superscripts (with or without base)
    runs: List[Dict[str, Any]] = []
    plain_buf: List[str] = []
    pos = 0
    n = len(m_str)

    def _emit_run(txt: str, italic: bool = False, sub: bool = False, sup: bool = False) -> None:
        if not txt:
            return
        if runs:
            prev = runs[-1]
            if (
                prev.get("italic") == italic
                and prev.get("sub") == sub
                and prev.get("sup") == sup
                and not prev.get("bold")
                and not prev.get("mono")
            ):
                prev["text"] += txt
                return
        runs.append(dict(text=txt, bold=False, italic=italic, mono=False, sub=sub, sup=sup))

    while pos < n:
        ch = m_str[pos]
        if ch in ("_", "^"):
            raw_buf = "".join(plain_buf)
            plain_buf.clear()
            prefix, base = _split_trailing_base(raw_buf)
            if prefix:
                _emit_run(_restore_math_sentinels(prefix), italic=False)
            if base:
                clean_base = _restore_math_sentinels(base)
                _emit_run(clean_base, italic=not _is_upright_base(clean_base))

            sub_val = None
            sup_val = None
            while pos < n and m_str[pos] in ("_", "^"):
                kind = m_str[pos]
                pos += 1
                while pos < n and m_str[pos].isspace():
                    pos += 1
                if pos >= n:
                    break
                if m_str[pos] == "{":
                    inner, next_p = _extract_balanced(m_str, pos, "{", "}")
                    if inner is not None:
                        val = _clean_script_value(inner)
                        pos = next_p
                    else:
                        val = ""
                        pos += 1
                else:
                    start_c = pos
                    pos += 1
                    while pos < n and m_str[pos] in _COMBINING_MARKS:
                        pos += 1
                    val = _restore_math_sentinels(m_str[start_c:pos])

                if kind == "_":
                    sub_val = val if sub_val is None else (sub_val + val)
                else:
                    sup_val = val if sup_val is None else (sup_val + val)

            if sub_val:
                _emit_run(sub_val, sub=True)
            if sup_val:
                _emit_run(sup_val, sup=True)
            continue

        plain_buf.append(ch)
        pos += 1

    if plain_buf:
        _emit_run(_restore_math_sentinels("".join(plain_buf)), italic=False)

    return runs
