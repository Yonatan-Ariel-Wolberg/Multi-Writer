"""
Mathematical Equation Extractor and Formatter for Native Word OpenXML.
Handles recursive fractions, roots, Greek letters, sub/superscripts, and operator typography.
"""

import re
from typing import List, Dict, Any


def unwrap_latex_fractions(text: str) -> str:
    """Iteratively unwraps nested \\frac{num}{den} into (num)/(den) with brace balancing."""
    while r"\frac" in text:
        idx = text.find(r"\frac")
        open1 = text.find("{", idx)
        if open1 == -1:
            break
        depth = 1
        pos = open1 + 1
        while pos < len(text) and depth > 0:
            if text[pos] == "{":
                depth += 1
            elif text[pos] == "}":
                depth -= 1
            pos += 1
        if depth != 0:
            break
        num = text[open1 + 1 : pos - 1]

        open2 = text.find("{", pos)
        if open2 == -1 or open2 > pos + 2:
            break
        depth = 1
        pos2 = open2 + 1
        while pos2 < len(text) and depth > 0:
            if text[pos2] == "{":
                depth += 1
            elif text[pos2] == "}":
                depth -= 1
            pos2 += 1
        if depth != 0:
            break
        den = text[open2 + 1 : pos2 - 1]

        text = text[:idx] + f"({num})/({den})" + text[pos2:]
    return text


def unwrap_latex_sqrts(text: str) -> str:
    """Iteratively unwraps nested \\sqrt{content} into √(content) with brace balancing."""
    while r"\sqrt" in text:
        idx = text.find(r"\sqrt")
        open1 = text.find("{", idx)
        if open1 == -1:
            break
        depth = 1
        pos = open1 + 1
        while pos < len(text) and depth > 0:
            if text[pos] == "{":
                depth += 1
            elif text[pos] == "}":
                depth -= 1
            pos += 1
        if depth != 0:
            break
        content = text[open1 + 1 : pos - 1]
        text = text[:idx] + f"√({content})" + text[pos:]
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

    # 2. Protect literal escaped underscores (\_) from triggering math subscripts
    m_str = m_str.replace(r"\_", "XYZLITERALUNDERSCOREXYZ")

    # 3. Recursive fractions and roots
    m_str = unwrap_latex_fractions(m_str)
    m_str = unwrap_latex_sqrts(m_str)

    # 4. Text and font tags
    m_str = re.sub(r"\\(?:text|mathrm|mathbf|mathit|operatorname)\{([^}]*)\}", r"\1", m_str)

    # 5. Greek letters, mathematical operators, and symbols
    replacements = [
        # Greek letters
        (r"\alpha", "α"), (r"\beta", "β"), (r"\gamma", "γ"), (r"\delta", "δ"),
        (r"\Delta", "Δ"), (r"\epsilon", "ε"), (r"\varepsilon", "ε"), (r"\zeta", "ζ"),
        (r"\eta", "η"), (r"\theta", "θ"), (r"\iota", "ι"), (r"\kappa", "κ"),
        (r"\lambda", "λ"), (r"\mu", "μ"), (r"\nu", "ν"), (r"\xi", "ξ"),
        (r"\pi", "π"), (r"\rho", "ρ"), (r"\sigma", "σ"), (r"\Sigma", "Σ"),
        (r"\tau", "τ"), (r"\phi", "φ"), (r"\varphi", "φ"), (r"\Phi", "Φ"),
        (r"\chi^2", "χ²"), (r"\chi", "χ"), (r"\psi", "ψ"), (r"\omega", "ω"),
        (r"\Omega", "Ω"),
        # Relations & operators
        (r"\geq", "≥"), (r"\ge\b", "≥"), (r"\leq", "≤"), (r"\le\b", "≤"),
        (r"\neq", "≠"), (r"\neg", "¬"), (r"\ne\b", "≠"), (r"\pm", "±"),
        (r"\times", "×"), (r"\cdot", "·"), (r"\approx", "≈"), (r"\equiv", "≡"),
        (r"\sim", "~"), (r"\propto", "∝"), (r"\gg", "≫"), (r"\ll", "≪"),
        (r"\to", "→"), (r"\rightarrow", "→"), (r"\leftarrow", "←"),
        (r"\implies", "⇒"), (r"\iff", "⇔"), (r"\hookrightarrow", "↪"),
        (r"\in", "∈"), (r"\notin", "∉"), (r"\forall", "∀"), (r"\exists", "∃"),
        (r"\infty", "∞"), (r"\dots", "…"), (r"\ldots", "…"), (r"\cdots", "⋯"),
        (r"\sum", "∑"), (r"\prod", "∏"),
        (r"\lor", "∨"), (r"\land", "∧"),
        (r"\dagger", "†"), (r"\ddagger", "‡"), (r"\bullet", "•"), (r"\ast", "*"),
        (r"\lfloor", "⌊"), (r"\rfloor", "⌋"),
        # Blackboard bold
        (r"\mathbb{E}", "𝔼"), (r"\mathbb{I}", "𝕀"), (r"\mathbb{R}", "ℝ"),
        (r"\mathbb{N}", "ℕ"), (r"\mathbb{Z}", "ℤ"), (r"\mathbb{P}", "ℙ"),
        (r"\mathbb{C}", "ℂ"),
        # Math functions
        (r"\log_2", "log₂"), (r"\log_{10}", "log₁₀"), (r"\log", "log"),
        (r"\ln", "ln"), (r"\exp", "exp"), (r"\max", "max"), (r"\min", "min"),
        # Spacing
        (r"\qquad", "  "), (r"\quad", " "), (r"\,", " "), (r"\;", " "),
        (r"\:", " "), (r"\ ", " "), (r"\left", ""), (r"\right", ""),
        (r"\%", "%"),
    ]
    for pat, rep in replacements:
        m_str = m_str.replace(pat, rep)

    # Cleanup leftover LaTeX macro slashes
    m_str = re.sub(r"\\(?:text|mathrm|mathbf|mathit|operatorname|mathbb|mathcal)\{([^}]*)\}", r"\1", m_str)
    m_str = re.sub(r"\\([a-zA-Z]+)", r"\1", m_str)

    # Subscripts and superscripts pattern
    sub_pat = re.compile(
        r"(\([^\)]+\)|[a-zA-Zα-ωΑ-Ω0-9̄̂̃⃗]+)_(?:\{([^}]+)\}|([0-9a-zA-Zα-ωΑ-Ω+-]))|"
        r"(\([^\)]+\)|[a-zA-Zα-ωΑ-Ω0-9̄̂̃⃗]+)\^(?:\{([^}]+)\}|([0-9a-zA-Zα-ωΑ-Ω+-]))"
    )

    runs = []
    last_m = 0
    for sm in sub_pat.finditer(m_str):
        if sm.start() > last_m:
            t_mid = m_str[last_m : sm.start()].replace("XYZLITERALUNDERSCOREXYZ", "_")
            if t_mid:
                runs.append(dict(text=t_mid, bold=False, italic=False, mono=False, sub=False, sup=False))
        if sm.group(1):
            base = sm.group(1).replace("XYZLITERALUNDERSCOREXYZ", "_")
            val = (sm.group(2) or sm.group(3)).replace("XYZLITERALUNDERSCOREXYZ", "_")
            is_word = (len(base) > 1 and base.isalpha()) or base.isdigit() or base.startswith("(")
            runs.append(dict(text=base, bold=False, italic=not is_word, mono=False, sub=False, sup=False))
            runs.append(dict(text=val, bold=False, italic=False, mono=False, sub=True, sup=False))
        elif sm.group(4):
            base = sm.group(4).replace("XYZLITERALUNDERSCOREXYZ", "_")
            val = (sm.group(5) or sm.group(6)).replace("XYZLITERALUNDERSCOREXYZ", "_")
            is_word = (len(base) > 1 and base.isalpha()) or base.isdigit() or base.startswith("(")
            runs.append(dict(text=base, bold=False, italic=not is_word, mono=False, sub=False, sup=False))
            runs.append(dict(text=val, bold=False, italic=False, mono=False, sub=False, sup=True))
        last_m = sm.end()

    if last_m < len(m_str):
        tail = m_str[last_m:].replace("XYZLITERALUNDERSCOREXYZ", "_")
        if tail:
            runs.append(dict(text=tail, bold=False, italic=False, mono=False, sub=False, sup=False))

    return runs
