r"""
Multi-Writer — Inline LaTeX Math Run Extractor & Unicode Formatter
======================================================================
Module:       multiwriter.parser.math_extractor
Layer:        Dual-Engine Compiler
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (re, typing)

Purpose:
    Converts inline LaTeX math expressions (`$...$`) into structured Word run
    dictionaries supporting nested `\frac`, `\sqrt[n]{x}`, Greek/calculus/set
    Unicode symbols, blackboard/calligraphic fonts, and native sub/superscripts.

Key Invariants & Design Notes:
    - Compiles a single-pass, longest-first macro regex (`_INLINE_MACRO_RE`)
      with negative-lookahead alphabetic boundaries so prefixes like `\in` never
      corrupt longer macros like `\infty` or `\int`.
    - Protects literal escaped underscores (`\_`) with a sentinel token before
      subscript parsing so variable identifiers stay intact.
"""

import re
from typing import Any, Dict, List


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
    "lor": "∨", "land": "∧", "vee": "∨", "wedge": "∧",
    "dagger": "†", "ddagger": "‡", "bullet": "•", "ast": "*",
    "circ": "∘", "oplus": "⊕", "otimes": "⊗", "perp": "⊥", "parallel": "∥",
    "mid": "|", "prime": "′", "star": "★",
    "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉",
    "langle": "⟨", "rangle": "⟩",
    # Standard math functions
    "log": "log", "ln": "ln", "exp": "exp", "max": "max", "min": "min",
    "sup": "sup", "inf": "inf", "lim": "lim", "arg": "arg", "det": "det",
    "sin": "sin", "cos": "cos", "tan": "tan", "Pr": "Pr",
    # Spacing & sizing no-ops
    "qquad": "  ", "quad": " ",
    "left": "", "right": "",
    "bigl": "", "bigr": "", "Bigl": "", "Bigr": "",
    "biggl": "", "biggr": "", "Biggl": "", "Biggr": "",
    "big": "", "Big": "", "bigg": "", "Bigg": "",
    "displaystyle": "", "textstyle": "", "scriptstyle": "", "scriptscriptstyle": "",
    "limits": "", "nolimits": "",
}

# Single-pass longest-first macro pattern with strict alphabetic boundary so `\in` never matches `\infty`
_INLINE_MACRO_RE = re.compile(
    r"\\(" + "|".join(sorted(_INLINE_MACRO_MAP.keys(), key=len, reverse=True)) + r")(?![a-zA-Z])"
)

_BLACKBOARD_MAP = {
    "E": "𝔼", "I": "𝕀", "R": "ℝ", "N": "ℕ", "Z": "ℤ", "P": "ℙ", "C": "ℂ", "Q": "ℚ", "1": "𝟙",
}
_CALLIGRAPHIC_MAP = {
    "N": "𝒩", "R": "ℛ", "S": "𝒮", "O": "𝒪", "L": "ℒ", "C": "𝒞", "D": "𝒟", "F": "ℱ", "P": "𝒫",
}

_UPRIGHT_OP_CHARS = set("∫∬∭∮∑∏∐⋃⋂⨁⨂∂∇")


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


def unwrap_latex_fractions(text: str) -> str:
    """Iteratively unwraps nested \\frac{num}{den} into (num)/(den) with brace balancing."""
    search_from = 0
    while True:
        m = re.search(r"\\(?:d|t)?frac(?![a-zA-Z])", text[search_from:])
        if not m:
            break
        idx = search_from + m.start()
        cur = search_from + m.end()
        while cur < len(text) and text[cur].isspace():
            cur += 1
        num, pos = _extract_balanced(text, cur, "{", "}")
        if num is None:
            search_from = cur
            continue
        cur2 = pos
        while cur2 < len(text) and text[cur2].isspace():
            cur2 += 1
        den, pos2 = _extract_balanced(text, cur2, "{", "}")
        if den is None:
            search_from = cur2
            continue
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
    """Iteratively unwraps nested \\sqrt{x} and \\sqrt[n]{x} into √(x) / ⁿ√(x) with brace balancing."""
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

        content, pos = _extract_balanced(text, cur, "{", "}")
        if content is None:
            search_from = cur
            continue
        replacement = f"{deg_prefix}√({content})"
        text = text[:idx] + replacement + text[pos:]
        search_from = idx
    return text


def parse_math_to_runs(m_str: str) -> List[Dict[str, Any]]:
    """Convert an inline LaTeX math string ($...$) into structured runs with sub/sup properties."""
    m_str = m_str.strip()
    if not m_str:
        return []

    # 1. Combining diacritics
    m_str = re.sub(r"\\bar\{([a-zA-Z0-9]+)\}", r"\1̄", m_str)
    m_str = re.sub(r"\\hat\{([a-zA-Z0-9]+)\}", r"\1̂", m_str)
    m_str = re.sub(r"\\tilde\{([a-zA-Z0-9]+)\}", r"\1̃", m_str)
    m_str = re.sub(r"\\vec\{([a-zA-Z0-9]+)\}", r"\1⃗", m_str)
    m_str = re.sub(r"\\dot\{([a-zA-Z0-9]+)\}", r"\1̇", m_str)
    m_str = re.sub(r"\\ddot\{([a-zA-Z0-9]+)\}", r"\1̈", m_str)

    # 2. Protect literal escaped underscores (\_) from triggering math subscripts
    m_str = m_str.replace(r"\_", "XYZLITERALUNDERSCOREXYZ")

    # 3. Recursive fractions and roots (including optional degree \sqrt[n]{x})
    m_str = unwrap_latex_fractions(m_str)
    m_str = unwrap_latex_sqrts(m_str)

    # 4. Blackboard bold / calligraphic / text & font wrappers
    m_str = re.sub(
        r"\\mathbb\{([^}]*)\}",
        lambda m: "".join(_BLACKBOARD_MAP.get(ch, ch) for ch in m.group(1)),
        m_str,
    )
    m_str = re.sub(
        r"\\mathcal\{([^}]*)\}",
        lambda m: "".join(_CALLIGRAPHIC_MAP.get(ch, ch) for ch in m.group(1)),
        m_str,
    )
    m_str = re.sub(r"\\(?:text|mathrm|mathbf|mathit|operatorname|textrm|textbf|bm)\{([^}]*)\}", r"\1", m_str)

    # 5. Special compound shorthand tokens before single-pass macro substitution
    m_str = re.sub(r"\\chi\^2(?![0-9])", "χ²", m_str)
    m_str = re.sub(r"\\log_2(?![0-9])", "log₂", m_str)
    m_str = re.sub(r"\\log_\{10\}", "log₁₀", m_str)

    # 6. Single-pass longest-first word-boundary macro replacement (zero prefix corruption)
    m_str = _INLINE_MACRO_RE.sub(lambda m: _INLINE_MACRO_MAP[m.group(1)], m_str)

    # 7. Non-alphabetic TeX escapes & spacing
    for esc, rep in (
        (r"\,", " "), (r"\;", " "), (r"\:", " "), (r"\ ", " "), (r"\!", ""),
        (r"\%", "%"), (r"\{", "{"), (r"\}", "}"), (r"\|", "‖"),
    ):
        m_str = m_str.replace(esc, rep)

    # Cleanup leftover unknown LaTeX macro slashes
    m_str = re.sub(r"\\([a-zA-Z]+)", r"\1", m_str)

    # 8. Subscripts and superscripts (including combined base_sub^sup and operator bases like ∫_0^∞)
    base_cls = r"(?:\([^\)]+\)|[∫∬∭∮∑∏∐⋃⋂⨁⨂∂∇]|[a-zA-Zα-ωΑ-Ω0-9̄̂̃⃗̇̈]+)"
    val_cls = r"(?:\{([^}]+)\}|([0-9a-zA-Zα-ωΑ-Ω∞∂∇+\-*′]))"
    sub_pat = re.compile(
        rf"({base_cls})(?:_{val_cls}\^{val_cls}|\^{val_cls}_{val_cls}|_{val_cls}|\^{val_cls})"
    )

    def _is_upright_base(base: str) -> bool:
        if not base:
            return True
        if len(base) == 1 and base in _UPRIGHT_OP_CHARS:
            return True
        return (len(base) > 1 and base.isalpha()) or base.isdigit() or base.startswith("(")

    runs: List[Dict[str, Any]] = []
    last_m = 0
    for sm in sub_pat.finditer(m_str):
        if sm.start() > last_m:
            t_mid = m_str[last_m : sm.start()].replace("XYZLITERALUNDERSCOREXYZ", "_")
            if t_mid:
                runs.append(dict(text=t_mid, bold=False, italic=False, mono=False, sub=False, sup=False))

        base = sm.group(1).replace("XYZLITERALUNDERSCOREXYZ", "_")
        runs.append(dict(text=base, bold=False, italic=not _is_upright_base(base), mono=False, sub=False, sup=False))

        # Groups:
        # 2,3 = sub in _sub^sup ; 4,5 = sup in _sub^sup
        # 6,7 = sup in ^sup_sub ; 8,9 = sub in ^sup_sub
        # 10,11 = sub only
        # 12,13 = sup only
        sub_val = sm.group(2) or sm.group(3) or sm.group(8) or sm.group(9) or sm.group(10) or sm.group(11)
        sup_val = sm.group(4) or sm.group(5) or sm.group(6) or sm.group(7) or sm.group(12) or sm.group(13)

        if sub_val is not None:
            runs.append(
                dict(
                    text=sub_val.replace("XYZLITERALUNDERSCOREXYZ", "_"),
                    bold=False,
                    italic=False,
                    mono=False,
                    sub=True,
                    sup=False,
                )
            )
        if sup_val is not None:
            runs.append(
                dict(
                    text=sup_val.replace("XYZLITERALUNDERSCOREXYZ", "_"),
                    bold=False,
                    italic=False,
                    mono=False,
                    sub=False,
                    sup=True,
                )
            )
        last_m = sm.end()

    if last_m < len(m_str):
        tail = m_str[last_m:].replace("XYZLITERALUNDERSCOREXYZ", "_")
        if tail:
            runs.append(dict(text=tail, bold=False, italic=False, mono=False, sub=False, sup=False))

    return runs
