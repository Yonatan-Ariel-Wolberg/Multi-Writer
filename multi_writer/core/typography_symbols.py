"""
Multi-Writer — Commercial-Safe Typography, Font Scale & 350+ Symbol Catalog
======================================================================
Module:       multi_writer.core.typography_symbols
Layer:        Core / Shared Editor Services
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (dataclasses, re, typing); multi_writer.ui.headless_qt;
              multi_writer.utils.syntax_highlighter

Purpose:
    Provides the shared SIL OFL 1.1 / Apache-2.0 commercial-safe font catalog,
    the full 8-72 pt typographic scale with custom size parsing, the unified
    360+ 12-category scientific/mathematical/editorial symbol catalog, and
    headless-safe `SymbolPickerDialog` and `CodeBlockDialog` UI widgets for all
    three desktop editors (Markdown, DOCX, LaTeX).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple, Union

from ..ui.headless_qt import (
    QT_AVAILABLE,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    Qt,
    QVBoxLayout,
    _DummySignal,
)
from ..ui.qt_compat import pyqtSignal
from ..utils.syntax_highlighter import (
    CODE_BLOCK_FONT_SIZE_PT,
    LANGUAGE_SPECS,
    SUPPORTED_LANGUAGES,
    format_latex_code_block,
    format_markdown_code_block,
)


# ==============================================================================
# 1. Commercial-Safe SIL OFL 1.1 / Apache-2.0 Font Catalog (>= 22 curated entries)
# ==============================================================================

@dataclass(frozen=True)
class FontCatalogEntry:
    """Metadata entry for a commercial-safe font family or Office metric alias."""

    family: str
    category: str  # "Serif" | "Sans" | "Monospace" | "Math"
    license: str  # "SIL OFL 1.1" | "Apache-2.0" | "System Metric Reference"
    metric_equivalent: str
    latex_package: str
    css_stack: str

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def keys(self) -> Tuple[str, ...]:
        return ("family", "category", "license", "metric_equivalent", "latex_package", "css_stack")

    def to_dict(self) -> Dict[str, str]:
        return {
            "family": self.family,
            "category": self.category,
            "license": self.license,
            "metric_equivalent": self.metric_equivalent,
            "latex_package": self.latex_package,
            "css_stack": self.css_stack,
        }


SIL_OFL_FONT_CATALOG: Tuple[FontCatalogEntry, ...] = (
    # Curated SIL OFL 1.1 / Apache-2.0 commercial-safe typefaces (22 entries)
    FontCatalogEntry(
        family="Carlito",
        category="Sans",
        license="SIL OFL 1.1",
        metric_equivalent="Calibri",
        latex_package="carlito",
        css_stack='"Carlito", "Calibri", "Liberation Sans", sans-serif',
    ),
    FontCatalogEntry(
        family="Caladea",
        category="Serif",
        license="Apache-2.0",
        metric_equivalent="Cambria",
        latex_package="caladea",
        css_stack='"Caladea", "Cambria", "Georgia", serif',
    ),
    FontCatalogEntry(
        family="Liberation Serif",
        category="Serif",
        license="SIL OFL 1.1",
        metric_equivalent="Times New Roman",
        latex_package="fontspec",
        css_stack='"Liberation Serif", "Times New Roman", serif',
    ),
    FontCatalogEntry(
        family="Liberation Sans",
        category="Sans",
        license="SIL OFL 1.1",
        metric_equivalent="Arial",
        latex_package="fontspec",
        css_stack='"Liberation Sans", "Arial", sans-serif',
    ),
    FontCatalogEntry(
        family="Liberation Mono",
        category="Monospace",
        license="SIL OFL 1.1",
        metric_equivalent="Courier New",
        latex_package="fontspec",
        css_stack='"Liberation Mono", "Courier New", monospace',
    ),
    FontCatalogEntry(
        family="Inter",
        category="Sans",
        license="SIL OFL 1.1",
        metric_equivalent="Helvetica / SF Pro",
        latex_package="inter",
        css_stack='"Inter", "Liberation Sans", sans-serif',
    ),
    FontCatalogEntry(
        family="IBM Plex Sans",
        category="Sans",
        license="SIL OFL 1.1",
        metric_equivalent="Helvetica Neue",
        latex_package="plex",
        css_stack='"IBM Plex Sans", "Liberation Sans", sans-serif',
    ),
    FontCatalogEntry(
        family="IBM Plex Serif",
        category="Serif",
        license="SIL OFL 1.1",
        metric_equivalent="Georgia",
        latex_package="plex",
        css_stack='"IBM Plex Serif", "Georgia", serif',
    ),
    FontCatalogEntry(
        family="IBM Plex Mono",
        category="Monospace",
        license="SIL OFL 1.1",
        metric_equivalent="Consolas",
        latex_package="plex",
        css_stack='"IBM Plex Mono", "Consolas", monospace',
    ),
    FontCatalogEntry(
        family="Source Serif 4",
        category="Serif",
        license="SIL OFL 1.1",
        metric_equivalent="Minion Pro / Georgia",
        latex_package="sourceserifpro",
        css_stack='"Source Serif 4", "Georgia", serif',
    ),
    FontCatalogEntry(
        family="Source Sans 3",
        category="Sans",
        license="SIL OFL 1.1",
        metric_equivalent="Myriad Pro / Calibri",
        latex_package="sourcesanspro",
        css_stack='"Source Sans 3", "Carlito", sans-serif',
    ),
    FontCatalogEntry(
        family="Source Code Pro",
        category="Monospace",
        license="SIL OFL 1.1",
        metric_equivalent="Consolas",
        latex_package="sourcecodepro",
        css_stack='"Source Code Pro", "Consolas", monospace',
    ),
    FontCatalogEntry(
        family="EB Garamond",
        category="Serif",
        license="SIL OFL 1.1",
        metric_equivalent="Garamond",
        latex_package="ebgaramond",
        css_stack='"EB Garamond", "Garamond", serif',
    ),
    FontCatalogEntry(
        family="Libertinus Serif",
        category="Serif",
        license="SIL OFL 1.1",
        metric_equivalent="Times New Roman",
        latex_package="libertinus",
        css_stack='"Libertinus Serif", "Liberation Serif", serif',
    ),
    FontCatalogEntry(
        family="Latin Modern Roman",
        category="Serif",
        license="SIL OFL 1.1",
        metric_equivalent="Computer Modern",
        latex_package="lmodern",
        css_stack='"Latin Modern Roman", "STIX Two Text", serif',
    ),
    FontCatalogEntry(
        family="STIX Two Text",
        category="Serif",
        license="SIL OFL 1.1",
        metric_equivalent="Times New Roman",
        latex_package="stix2",
        css_stack='"STIX Two Text", "Times New Roman", serif',
    ),
    FontCatalogEntry(
        family="STIX Two Math",
        category="Math",
        license="SIL OFL 1.1",
        metric_equivalent="Cambria Math",
        latex_package="stix2",
        css_stack='"STIX Two Math", "Cambria Math", math',
    ),
    FontCatalogEntry(
        family="JetBrains Mono",
        category="Monospace",
        license="SIL OFL 1.1",
        metric_equivalent="Consolas",
        latex_package="fontspec",
        css_stack='"JetBrains Mono", "Consolas", "Courier New", monospace',
    ),
    FontCatalogEntry(
        family="Fira Code",
        category="Monospace",
        license="SIL OFL 1.1",
        metric_equivalent="Consolas",
        latex_package="fontspec",
        css_stack='"Fira Code", "Consolas", monospace',
    ),
    FontCatalogEntry(
        family="Noto Sans",
        category="Sans",
        license="SIL OFL 1.1",
        metric_equivalent="Arial / Segoe UI",
        latex_package="noto",
        css_stack='"Noto Sans", "Liberation Sans", sans-serif',
    ),
    FontCatalogEntry(
        family="Noto Serif",
        category="Serif",
        license="SIL OFL 1.1",
        metric_equivalent="Times New Roman / Georgia",
        latex_package="noto",
        css_stack='"Noto Serif", "Liberation Serif", serif',
    ),
    FontCatalogEntry(
        family="Merriweather",
        category="Serif",
        license="SIL OFL 1.1",
        metric_equivalent="Georgia",
        latex_package="merriweather",
        css_stack='"Merriweather", "Georgia", serif',
    ),
    # Office system metric-alias entries (5 entries)
    FontCatalogEntry(
        family="Calibri",
        category="Sans",
        license="System Metric Reference",
        metric_equivalent="Carlito (SIL OFL 1.1)",
        latex_package="carlito",
        css_stack='"Calibri", "Carlito", sans-serif',
    ),
    FontCatalogEntry(
        family="Times New Roman",
        category="Serif",
        license="System Metric Reference",
        metric_equivalent="Liberation Serif / STIX Two Text",
        latex_package="newtxtext",
        css_stack='"Times New Roman", "Liberation Serif", serif',
    ),
    FontCatalogEntry(
        family="Arial",
        category="Sans",
        license="System Metric Reference",
        metric_equivalent="Liberation Sans (SIL OFL 1.1)",
        latex_package="helvet",
        css_stack='"Arial", "Liberation Sans", sans-serif',
    ),
    FontCatalogEntry(
        family="Georgia",
        category="Serif",
        license="System Metric Reference",
        metric_equivalent="Caladea / Merriweather",
        latex_package="charter",
        css_stack='"Georgia", "Caladea", serif',
    ),
    FontCatalogEntry(
        family="Consolas",
        category="Monospace",
        license="System Metric Reference",
        metric_equivalent="JetBrains Mono / IBM Plex Mono",
        latex_package="inconsolata",
        css_stack='"Consolas", "JetBrains Mono", "Courier New", monospace',
    ),
)

_FONT_BY_LOWER: Dict[str, FontCatalogEntry] = {f.family.lower(): f for f in SIL_OFL_FONT_CATALOG}


def get_font_families(
    *,
    category: Optional[str] = None,
    include_aliases: bool = True,
) -> List[str]:
    """Return ordered list of font family names from `SIL_OFL_FONT_CATALOG`."""
    cat_low = (category or "").strip().lower()
    out: List[str] = []
    for entry in SIL_OFL_FONT_CATALOG:
        if not include_aliases and entry.license == "System Metric Reference":
            continue
        if cat_low and entry.category.lower() != cat_low:
            continue
        out.append(entry.family)
    return out


def get_font_entry(family: str) -> Optional[FontCatalogEntry]:
    """Look up a `FontCatalogEntry` by case-insensitive family name."""
    return _FONT_BY_LOWER.get(str(family or "").strip().lower())


# ==============================================================================
# 2. Full 8-72 pt Scale & Custom Font Size Parser
# ==============================================================================

FONT_SIZE_SCALE_PT: List[Union[int, float]] = [
    8, 9, 10, 10.5, 11, 12, 13, 14, 16, 18, 20, 22, 24, 26, 28, 32, 36, 48, 72
]


def format_font_size_label(pt: Union[int, float]) -> str:
    """Format a point size cleanly as `'10.5 pt'` or `'11 pt'`."""
    val = float(pt)
    if val.is_integer():
        return f"{int(val)} pt"
    return f"{val:g} pt"


FONT_SIZE_LABELS: Tuple[str, ...] = tuple(format_font_size_label(pt) for pt in FONT_SIZE_SCALE_PT)


def parse_custom_font_size(
    value: Union[str, int, float],
    min_pt: float = 4.0,
    max_pt: float = 200.0,
) -> float:
    """Parse a user-supplied font size (e.g. `'10.5 pt'`, `'14pt'`, `18`, `'22.5'`) and clamp to `[min_pt, max_pt]`.

    Raises `ValueError` for empty or non-numeric input.
    """
    if isinstance(value, bool):
        raise ValueError("Font size must be numeric, not bool.")
    if isinstance(value, (int, float)):
        num = float(value)
    else:
        raw = str(value or "").strip()
        if not raw:
            raise ValueError("Font size cannot be empty.")
        m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?)\s*(?:pt|pts|px)?\s*$", raw, re.IGNORECASE)
        if not m:
            raise ValueError(f"Invalid font size: {value!r}")
        num = float(m.group(1))
    if num != num:  # NaN guard
        raise ValueError(f"Invalid font size: {value!r}")
    lo = float(min_pt)
    hi = float(max_pt)
    if num < lo:
        return lo
    if num > hi:
        return hi
    return round(num, 2)


# ==============================================================================
# 3. Unified 360+ 12-Category Scientific & Editorial Symbol Catalog
# ==============================================================================

SYMBOL_CATEGORIES: Tuple[str, ...] = (
    "Greek Lowercase",
    "Greek Uppercase",
    "Math Operators",
    "Relations & Inequalities",
    "Sets & Logic",
    "Calculus & Linear Algebra",
    "Arrows",
    "Accents & Diacritics",
    "Brackets & Delimiters",
    "Science, Genomics & SI Units",
    "Typographic & Legal",
    "Currency, Super/Subscripts & Fractions",
)


@dataclass(frozen=True)
class SymbolEntry:
    """Single symbol entry with Unicode glyph, name, LaTeX macro, codepoint hex, and category."""

    symbol: str
    name: str
    latex: str
    unicode_hex: str
    category: str


def _compute_unicode_hex(glyph: str) -> str:
    return " ".join(f"U+{ord(ch):04X}" for ch in glyph)


def _build_symbol_catalog() -> Tuple[SymbolEntry, ...]:
    raw_by_category: List[Tuple[str, List[Tuple[str, str, str]]]] = [
        # 1. Greek Lowercase (32)
        ("Greek Lowercase", [
            ("α", "alpha", r"\alpha"),
            ("β", "beta", r"\beta"),
            ("γ", "gamma", r"\gamma"),
            ("δ", "delta", r"\delta"),
            ("ε", "epsilon (lunate/var)", r"\varepsilon"),
            ("ϵ", "epsilon (lunate)", r"\epsilon"),
            ("ζ", "zeta", r"\zeta"),
            ("η", "eta", r"\eta"),
            ("θ", "theta", r"\theta"),
            ("ϑ", "vartheta", r"\vartheta"),
            ("ι", "iota", r"\iota"),
            ("κ", "kappa", r"\kappa"),
            ("ϰ", "varkappa", r"\varkappa"),
            ("λ", "lambda", r"\lambda"),
            ("μ", "mu", r"\mu"),
            ("ν", "nu", r"\nu"),
            ("ξ", "xi", r"\xi"),
            ("ο", "omicron", "o"),
            ("π", "pi", r"\pi"),
            ("ϖ", "varpi", r"\varpi"),
            ("ρ", "rho", r"\rho"),
            ("ϱ", "varrho", r"\varrho"),
            ("σ", "sigma", r"\sigma"),
            ("ς", "final sigma (varsigma)", r"\varsigma"),
            ("τ", "tau", r"\tau"),
            ("υ", "upsilon", r"\upsilon"),
            ("φ", "varphi", r"\varphi"),
            ("ϕ", "phi (straight)", r"\phi"),
            ("χ", "chi", r"\chi"),
            ("ψ", "psi", r"\psi"),
            ("ω", "omega", r"\omega"),
            ("ϝ", "digamma", r"\digamma"),
        ]),
        # 2. Greek Uppercase (26)
        ("Greek Uppercase", [
            ("Α", "Alpha", "A"),
            ("Β", "Beta", "B"),
            ("Γ", "Gamma", r"\Gamma"),
            ("Δ", "Delta", r"\Delta"),
            ("Ε", "Epsilon", "E"),
            ("Ζ", "Zeta", "Z"),
            ("Η", "Eta", "H"),
            ("Θ", "Theta", r"\Theta"),
            ("ϴ", "Theta symbol", r"\varTheta"),
            ("Ι", "Iota", "I"),
            ("Κ", "Kappa", "K"),
            ("Λ", "Lambda", r"\Lambda"),
            ("Μ", "Mu", "M"),
            ("Ν", "Nu", "N"),
            ("Ξ", "Xi", r"\Xi"),
            ("Ο", "Omicron", "O"),
            ("Π", "Pi", r"\Pi"),
            ("Ρ", "Rho", "P"),
            ("Σ", "Sigma", r"\Sigma"),
            ("Τ", "Tau", "T"),
            ("Υ", "Upsilon", r"\Upsilon"),
            ("ϒ", "Upsilon hook", r"\varUpsilon"),
            ("Φ", "Phi", r"\Phi"),
            ("Χ", "Chi", "X"),
            ("Ψ", "Psi", r"\Psi"),
            ("Ω", "Omega", r"\Omega"),
        ]),
        # 3. Math Operators (36)
        ("Math Operators", [
            ("±", "plus-minus", r"\pm"),
            ("∓", "minus-plus", r"\mp"),
            ("×", "multiplication sign", r"\times"),
            ("÷", "division sign", r"\div"),
            ("·", "middle dot", r"\cdot"),
            ("−", "minus sign", "-"),
            ("∗", "asterisk operator", r"\ast"),
            ("⋆", "star operator", r"\star"),
            ("∘", "ring operator (composition)", r"\circ"),
            ("∙", "bullet operator", r"\bullet"),
            ("⊕", "circled plus (direct sum)", r"\oplus"),
            ("⊖", "circled minus", r"\ominus"),
            ("⊗", "circled times (tensor product)", r"\otimes"),
            ("⊘", "circled division slash", r"\oslash"),
            ("⊙", "circled dot", r"\odot"),
            ("⊚", "circled ring", r"\circledcirc"),
            ("⊛", "circled asterisk", r"\circledast"),
            ("⊞", "squared plus", r"\boxplus"),
            ("⊟", "squared minus", r"\boxminus"),
            ("⊠", "squared times", r"\boxtimes"),
            ("⊡", "squared dot", r"\boxdot"),
            ("√", "square root", r"\sqrt{}"),
            ("∛", "cube root", r"\sqrt[3]{}"),
            ("∜", "fourth root", r"\sqrt[4]{}"),
            ("∖", "set minus", r"\setminus"),
            ("≀", "wreath product", r"\wr"),
            ("⊎", "multiset union", r"\uplus"),
            ("⊓", "square cap", r"\sqcap"),
            ("⊔", "square cup", r"\sqcup"),
            ("⋄", "diamond operator", r"\diamond"),
            ("△", "big triangle up", r"\triangle"),
            ("▽", "big triangle down", r"\triangledown"),
            ("◁", "triangle left", r"\triangleleft"),
            ("▷", "triangle right", r"\triangleright"),
            ("⋇", "division times", r"\divideontimes"),
            ("⋈", "bowtie (natural join)", r"\bowtie"),
        ]),
        # 4. Relations & Inequalities (38)
        ("Relations & Inequalities", [
            ("≠", "not equal to", r"\neq"),
            ("≡", "identical to (congruent)", r"\equiv"),
            ("≢", "not identical to", r"\not\equiv"),
            ("≈", "approximately equal", r"\approx"),
            ("≉", "not approximately equal", r"\not\approx"),
            ("≃", "asymptotically equal", r"\simeq"),
            ("≅", "approximately congruent", r"\cong"),
            ("≇", "neither approx nor equal", r"\ncong"),
            ("∼", "tilde operator (distributed as)", r"\sim"),
            ("≁", "not tilde", r"\nsim"),
            ("∝", "proportional to", r"\propto"),
            ("≤", "less than or equal", r"\le"),
            ("≥", "greater than or equal", r"\ge"),
            ("≦", "less than over equal", r"\leqq"),
            ("≧", "greater than over equal", r"\geqq"),
            ("≪", "much less than", r"\ll"),
            ("≫", "much greater than", r"\gg"),
            ("⋘", "very much less than", r"\lll"),
            ("⋙", "very much greater than", r"\ggg"),
            ("≮", "not less than", r"\nless"),
            ("≯", "not greater than", r"\ngtr"),
            ("≰", "neither less nor equal", r"\nleq"),
            ("≱", "neither greater nor equal", r"\ngeq"),
            ("≺", "precedes", r"\prec"),
            ("≻", "succeeds", r"\succ"),
            ("≼", "precedes or equal", r"\preceq"),
            ("≽", "succeeds or equal", r"\succeq"),
            ("≍", "equivalent to", r"\asymp"),
            ("≎", "geometrically equivalent", r"\Bumpeq"),
            ("≏", "difference between", r"\bumpeq"),
            ("≐", "approaches the limit", r"\doteq"),
            ("≔", "colon equals (defined as)", r"\coloneqq"),
            ("≕", "equals colon", r"\eqqcolon"),
            ("≜", "delta equal to", r"\triangleq"),
            ("≟", "questioned equal to", r"\stackrel{?}{=}"),
            ("∣", "divides", r"\mid"),
            ("∤", "does not divide", r"\nmid"),
            ("∥", "parallel to", r"\parallel"),
        ]),
        # 5. Sets & Logic (34)
        ("Sets & Logic", [
            ("∈", "element of", r"\in"),
            ("∉", "not an element of", r"\notin"),
            ("∋", "contains as member", r"\ni"),
            ("∌", "does not contain as member", r"\not\ni"),
            ("⊂", "subset of", r"\subset"),
            ("⊃", "superset of", r"\supset"),
            ("⊄", "not a subset of", r"\not\subset"),
            ("⊅", "not a superset of", r"\not\supset"),
            ("⊆", "subset of or equal to", r"\subseteq"),
            ("⊇", "superset of or equal to", r"\supseteq"),
            ("⊈", "neither subset nor equal", r"\nsubseteq"),
            ("⊉", "neither superset nor equal", r"\nsupseteq"),
            ("⊊", "subset with not equal", r"\subsetneq"),
            ("⊋", "superset with not equal", r"\supsetneq"),
            ("∪", "union", r"\cup"),
            ("∩", "intersection", r"\cap"),
            ("∅", "empty set", r"\emptyset"),
            ("ℕ", "natural numbers", r"\mathbb{N}"),
            ("ℤ", "integers", r"\mathbb{Z}"),
            ("ℚ", "rational numbers", r"\mathbb{Q}"),
            ("ℝ", "real numbers", r"\mathbb{R}"),
            ("ℂ", "complex numbers", r"\mathbb{C}"),
            ("ℙ", "probability / primes", r"\mathbb{P}"),
            ("𝔼", "expectation operator", r"\mathbb{E}"),
            ("∀", "for all", r"\forall"),
            ("∃", "there exists", r"\exists"),
            ("∄", "there does not exist", r"\nexists"),
            ("¬", "logical not", r"\neg"),
            ("∧", "logical and", r"\land"),
            ("∨", "logical or", r"\lor"),
            ("⊻", "exclusive or (xor)", r"\veebar"),
            ("⊤", "top (tautology / transpose)", r"\top"),
            ("⊥", "bottom (contradiction / orthogonal)", r"\perp"),
            ("⊢", "proves (turnstile)", r"\vdash"),
            ("⊨", "models (double turnstile)", r"\models"),
            ("∴", "therefore", r"\therefore"),
            ("∵", "because", r"\because"),
            ("∎", "end of proof (QED)", r"\blacksquare"),
        ]),
        # 6. Calculus & Linear Algebra (30)
        ("Calculus & Linear Algebra", [
            ("∫", "integral", r"\int"),
            ("∬", "double integral", r"\iint"),
            ("∭", "triple integral", r"\iiint"),
            ("∮", "contour integral", r"\oint"),
            ("∯", "surface integral", r"\oiint"),
            ("∰", "volume integral", r"\oiiint"),
            ("∑", "summation", r"\sum"),
            ("∏", "n-ary product", r"\prod"),
            ("∐", "coproduct", r"\coprod"),
            ("⋃", "n-ary union", r"\bigcup"),
            ("⋂", "n-ary intersection", r"\bigcap"),
            ("⨁", "n-ary circled plus", r"\bigoplus"),
            ("⨂", "n-ary circled times", r"\bigotimes"),
            ("∂", "partial differential", r"\partial"),
            ("∇", "nabla (gradient / del)", r"\nabla"),
            ("∞", "infinity", r"\infty"),
            ("∆", "Laplacian / increment", r"\Delta"),
            ("′", "prime (first derivative)", r"\prime"),
            ("″", "double prime", r"''"),
            ("‴", "triple prime", r"'''"),
            ("ℓ", "script small l", r"\ell"),
            ("℘", "Weierstrass p", r"\wp"),
            ("ℜ", "real part", r"\Re"),
            ("ℑ", "imaginary part", r"\Im"),
            ("ℵ", "aleph", r"\aleph"),
            ("ℶ", "beth", r"\beth"),
            ("∠", "angle", r"\angle"),
            ("∡", "measured angle", r"\measuredangle"),
            ("∟", "right angle", r"\rightangle"),
            ("∦", "not parallel to", r"\nparallel"),
        ]),
        # 7. Arrows (36)
        ("Arrows", [
            ("←", "leftwards arrow", r"\leftarrow"),
            ("→", "rightwards arrow", r"\to"),
            ("↑", "upwards arrow", r"\uparrow"),
            ("↓", "downwards arrow", r"\downarrow"),
            ("↔", "left right arrow", r"\leftrightarrow"),
            ("↕", "up down arrow", r"\updownarrow"),
            ("↖", "north west arrow", r"\nwarrow"),
            ("↗", "north east arrow", r"\nearrow"),
            ("↘", "south east arrow", r"\searrow"),
            ("↙", "south west arrow", r"\swarrow"),
            ("⇐", "leftwards double arrow", r"\Leftarrow"),
            ("⇒", "rightwards double arrow (implies)", r"\implies"),
            ("⇑", "upwards double arrow", r"\Uparrow"),
            ("⇓", "downwards double arrow", r"\Downarrow"),
            ("⇔", "left right double arrow (iff)", r"\iff"),
            ("⇕", "up down double arrow", r"\Updownarrow"),
            ("⟵", "long leftwards arrow", r"\longleftarrow"),
            ("⟶", "long rightwards arrow", r"\longrightarrow"),
            ("⟷", "long left right arrow", r"\longleftrightarrow"),
            ("⟸", "long leftwards double arrow", r"\Longleftarrow"),
            ("⟹", "long rightwards double arrow", r"\Longrightarrow"),
            ("⟺", "long left right double arrow", r"\Longleftrightarrow"),
            ("↦", "rightwards arrow from bar (mapsto)", r"\mapsto"),
            ("↤", "leftwards arrow from bar", r"\mapsfrom"),
            ("↪", "rightwards arrow with hook", r"\hookrightarrow"),
            ("↩", "leftwards arrow with hook", r"\hookleftarrow"),
            ("⇀", "rightwards harpoon barb up", r"\rightharpoonup"),
            ("⇁", "rightwards harpoon barb down", r"\rightharpoondown"),
            ("↼", "leftwards harpoon barb up", r"\leftharpoonup"),
            ("↽", "leftwards harpoon barb down", r"\leftharpoondown"),
            ("⇌", "rightwards over leftwards harpoons (equilibrium)", r"\rightleftharpoons"),
            ("⇋", "leftwards over rightwards harpoons", r"\leftrightharpoons"),
            ("⇄", "rightwards over leftwards arrows", r"\rightleftarrows"),
            ("⇆", "leftwards over rightwards arrows", r"\leftrightarrows"),
            ("↠", "rightwards two-headed arrow (surjection)", r"\twoheadrightarrow"),
            ("↣", "rightwards arrow with tail (injection)", r"\rightarrowtail"),
            ("⇝", "rightwards squiggle arrow", r"\leadsto"),
            ("↺", "anticlockwise open circle arrow", r"\circlearrowleft"),
            ("↻", "clockwise open circle arrow", r"\circlearrowright"),
        ]),
        # 8. Accents & Diacritics (26)
        ("Accents & Diacritics", [
            ("x̂", "hat accent", r"\hat{x}"),
            ("x̄", "bar accent", r"\bar{x}"),
            ("x̃", "tilde accent", r"\tilde{x}"),
            ("x⃗", "vector arrow accent", r"\vec{x}"),
            ("ẋ", "dot accent (time derivative)", r"\dot{x}"),
            ("ẍ", "double dot accent", r"\ddot{x}"),
            ("x̌", "caron / check accent", r"\check{x}"),
            ("x̆", "breve accent", r"\breve{x}"),
            ("x̅", "overline", r"\overline{x}"),
            ("x̲", "underline", r"\underline{x}"),
            ("é", "e acute", r"\'{e}"),
            ("è", "e grave", r"\`{e}"),
            ("ê", "e circumflex", r"\^{e}"),
            ("ë", "e diaeresis", r'\"{e}'),
            ("á", "a acute", r"\'{a}"),
            ("à", "a grave", r"\`{a}"),
            ("â", "a circumflex", r"\^{a}"),
            ("ä", "a umlaut", r'\"{a}'),
            ("å", "a ring above (Angstrom letter)", r"\aa"),
            ("ö", "o umlaut", r'\"{o}'),
            ("ø", "o stroke", r"\o"),
            ("ü", "u umlaut", r'\"{u}'),
            ("ñ", "n tilde", r"\~{n}"),
            ("ç", "c cedilla", r"\c{c}"),
            ("ß", "sharp s (eszett)", r"\ss"),
            ("æ", "ae ligature", r"\ae"),
        ]),
        # 9. Brackets & Delimiters (24)
        ("Brackets & Delimiters", [
            ("(", "left parenthesis", r"\left("),
            (")", "right parenthesis", r"\right)"),
            ("[", "left square bracket", r"\left["),
            ("]", "right square bracket", r"\right]"),
            ("{", "left curly brace", r"\{"),
            ("}", "right curly brace", r"\}"),
            ("⟨", "left angle bracket (bra)", r"\langle"),
            ("⟩", "right angle bracket (ket)", r"\rangle"),
            ("⟪", "left double angle bracket", r"\llangle"),
            ("⟫", "right double angle bracket", r"\rrangle"),
            ("⌊", "left floor", r"\lfloor"),
            ("⌋", "right floor", r"\rfloor"),
            ("⌈", "left ceiling", r"\lceil"),
            ("⌉", "right ceiling", r"\rceil"),
            ("|", "vertical bar", r"|"),
            ("‖", "double vertical bar (norm)", r"\|"),
            ("⟦", "left white square bracket", r"\llbracket"),
            ("⟧", "right white square bracket", r"\rrbracket"),
            ("⟮", "left flattened parenthesis", r"\lgroup"),
            ("⟯", "right flattened parenthesis", r"\rgroup"),
            ("「", "left corner bracket", r"\ulcorner"),
            ("」", "right corner bracket", r"\lrcorner"),
            ("『", "left white corner bracket", r"\llcorner"),
            ("』", "right white corner bracket", r"\urcorner"),
        ]),
        # 10. Science, Genomics & SI Units (26)
        ("Science, Genomics & SI Units", [
            ("°", "degree sign", r"^{\circ}"),
            ("℃", "degree Celsius", r"\SI{}{\celsius}"),
            ("℉", "degree Fahrenheit", r"^{\circ}\mathrm{F}"),
            ("Å", "Angstrom unit", r"\text{\AA}"),
            ("µ", "micro SI prefix", r"\SI{}{\micro}"),
            ("ℏ", "reduced Planck constant (h-bar)", r"\hbar"),
            ("℧", "inverted ohm (mho)", r"\mho"),
            ("Å", "Angstrom sign (SI)", r"\angstrom"),
            ("K", "Kelvin sign", r"\SI{}{\kelvin}"),
            ("‰", "per mille (parts per thousand)", r"\textperthousand"),
            ("‱", "per ten thousand (basis point)", r"\textpertenthousand"),
            ("♀", "female sex symbol (XX)", r"\female"),
            ("♂", "male sex symbol (XY)", r"\male"),
            ("⚥", "hermaphrodite / intersex symbol", r"\hermaphrodite"),
            ("🧬", "DNA double helix", r"\text{DNA}"),
            ("🔬", "microscope / assay", r"\text{assay}"),
            ("⚗", "alembic / chemistry", r"\text{chem}"),
            ("⚛", "atom symbol", r"\text{atom}"),
            ("☢", "radioactive hazard", r"\text{rad}"),
            ("☣", "biohazard symbol", r"\text{biohazard}"),
            ("⚖", "equilibrium / balance scale", r"\text{eq}"),
            ("⌀", "diameter sign", r"\varnothing"),
            ("ℳ", "molarity (script M)", r"\mathcal{M}"),
            ("ℋ", "Hamiltonian (script H)", r"\mathcal{H}"),
            ("ℒ", "Lagrangian (script L)", r"\mathcal{L}"),
            ("ℱ", "Fourier transform (script F)", r"\mathcal{F}"),
        ]),
        # 11. Typographic & Legal (34)
        ("Typographic & Legal", [
            ("—", "em dash", "---"),
            ("–", "en dash", "--"),
            ("‐", "Unicode hyphen", "-"),
            ("…", "horizontal ellipsis", r"\dots"),
            ("⋯", "midline horizontal ellipsis", r"\cdots"),
            ("⋮", "vertical ellipsis", r"\vdots"),
            ("⋱", "diagonal ellipsis", r"\ddots"),
            ("•", "bullet point", r"\textbullet"),
            ("◦", "white bullet", r"\circ"),
            ("▪", "black small square", r"\blacksquare"),
            ("▫", "white small square", r"\square"),
            ("§", "section sign", r"\S"),
            ("¶", "pilcrow (paragraph sign)", r"\P"),
            ("†", "dagger footnote mark", r"\dagger"),
            ("‡", "double dagger footnote mark", r"\ddagger"),
            ("©", "copyright sign", r"\copyright"),
            ("®", "registered trademark", r"\textregistered"),
            ("™", "trademark sign", r"\texttrademark"),
            ("℠", "service mark", r"\textservicemark"),
            ("℗", "sound recording copyright", r"\textcircled{P}"),
            ("№", "numero sign", r"\textnumero"),
            ("“", "left double quotation mark", "``"),
            ("”", "right double quotation mark", "''"),
            ("‘", "left single quotation mark", "`"),
            ("’", "right single quotation mark", "'"),
            ("«", "left guillemet", r"\guillemotleft"),
            ("»", "right guillemet", r"\guillemotright"),
            ("‹", "single left guillemet", r"\guilsinglleft"),
            ("›", "single right guillemet", r"\guilsinglright"),
            ("¡", "inverted exclamation mark", "!`"),
            ("¿", "inverted question mark", "?`"),
            ("✓", "check mark", r"\checkmark"),
            ("✗", "ballot x", r"\times"),
            ("★", "black star", r"\bigstar"),
        ]),
        # 12. Currency, Super/Subscripts & Fractions (64)
        ("Currency, Super/Subscripts & Fractions", [
            # Currencies (16)
            ("$", "US dollar", r"\$"),
            ("€", "euro sign", r"\texteuro"),
            ("£", "pound sterling", r"\pounds"),
            ("¥", "yen / yuan sign", r"\textyen"),
            ("¢", "cent sign", r"\textcent"),
            ("₹", "Indian rupee", r"\text{INR}"),
            ("₽", "Russian ruble", r"\text{RUB}"),
            ("₩", "Korean won", r"\text{KRW}"),
            ("₪", "Israeli new shekel", r"\text{ILS}"),
            ("฿", "Thai baht", r"\text{THB}"),
            ("₫", "Vietnamese dong", r"\text{VND}"),
            ("₴", "Ukrainian hryvnia", r"\text{UAH}"),
            ("₦", "Nigerian naira", r"\text{NGN}"),
            ("₱", "Philippine peso", r"\text{PHP}"),
            ("₿", "Bitcoin sign", r"\text{BTC}"),
            ("¤", "generic currency sign", r"\textcurrency"),
            # Superscripts (15)
            ("⁰", "superscript zero", "^{0}"),
            ("¹", "superscript one", "^{1}"),
            ("²", "superscript two", "^{2}"),
            ("³", "superscript three", "^{3}"),
            ("⁴", "superscript four", "^{4}"),
            ("⁵", "superscript five", "^{5}"),
            ("⁶", "superscript six", "^{6}"),
            ("⁷", "superscript seven", "^{7}"),
            ("⁸", "superscript eight", "^{8}"),
            ("⁹", "superscript nine", "^{9}"),
            ("⁺", "superscript plus", "^{+}"),
            ("⁻", "superscript minus", "^{-}"),
            ("⁼", "superscript equals", "^{=}"),
            ("ⁿ", "superscript n", "^{n}"),
            ("ⁱ", "superscript i", "^{i}"),
            # Subscripts (15)
            ("₀", "subscript zero", "_{0}"),
            ("₁", "subscript one", "_{1}"),
            ("₂", "subscript two", "_{2}"),
            ("₃", "subscript three", "_{3}"),
            ("₄", "subscript four", "_{4}"),
            ("₅", "subscript five", "_{5}"),
            ("₆", "subscript six", "_{6}"),
            ("₇", "subscript seven", "_{7}"),
            ("₈", "subscript eight", "_{8}"),
            ("₉", "subscript nine", "_{9}"),
            ("₊", "subscript plus", "_{+}"),
            ("₋", "subscript minus", "_{-}"),
            ("₌", "subscript equals", "_{=}"),
            ("ₐ", "subscript a", "_{a}"),
            ("ₓ", "subscript x", "_{x}"),
            # Unicode Vulgar Fractions (18)
            ("½", "one half", r"\frac{1}{2}"),
            ("⅓", "one third", r"\frac{1}{3}"),
            ("⅔", "two thirds", r"\frac{2}{3}"),
            ("¼", "one quarter", r"\frac{1}{4}"),
            ("¾", "three quarters", r"\frac{3}{4}"),
            ("⅕", "one fifth", r"\frac{1}{5}"),
            ("⅖", "two fifths", r"\frac{2}{5}"),
            ("⅗", "three fifths", r"\frac{3}{5}"),
            ("⅘", "four fifths", r"\frac{4}{5}"),
            ("⅙", "one sixth", r"\frac{1}{6}"),
            ("⅚", "five sixths", r"\frac{5}{6}"),
            ("⅐", "one seventh", r"\frac{1}{7}"),
            ("⅛", "one eighth", r"\frac{1}{8}"),
            ("⅜", "three eighths", r"\frac{3}{8}"),
            ("⅝", "five eighths", r"\frac{5}{8}"),
            ("⅞", "seven eighths", r"\frac{7}{8}"),
            ("⅑", "one ninth", r"\frac{1}{9}"),
            ("⅒", "one tenth", r"\frac{1}{10}"),
        ]),
    ]

    entries: List[SymbolEntry] = []
    seen_pairs = set()
    for category, items in raw_by_category:
        for glyph, name, tex in items:
            pair = (glyph, category)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            entries.append(
                SymbolEntry(
                    symbol=glyph,
                    name=name,
                    latex=tex,
                    unicode_hex=_compute_unicode_hex(glyph),
                    category=category,
                )
            )
    return tuple(entries)


SYMBOL_CATALOG: Tuple[SymbolEntry, ...] = _build_symbol_catalog()


def search_symbols(
    query: str = "",
    category: Optional[str] = None,
) -> List[SymbolEntry]:
    """Search `SYMBOL_CATALOG` by name, LaTeX command, glyph, Unicode hex, and optional category."""
    q = (query or "").strip().lower()
    cat_filter = (category or "").strip()
    if cat_filter.lower() in ("", "all", "all categories"):
        cat_filter = ""

    results: List[SymbolEntry] = []
    for entry in SYMBOL_CATALOG:
        if cat_filter and entry.category.lower() != cat_filter.lower():
            continue
        if not q:
            results.append(entry)
            continue
        if (
            q in entry.name.lower()
            or q in entry.latex.lower()
            or q in entry.symbol.lower()
            or q in entry.unicode_hex.lower()
            or q in entry.category.lower()
        ):
            results.append(entry)
    return results


def format_symbol_for_editor(
    entry: Union[SymbolEntry, str],
    mode: str = "markdown",
) -> str:
    """Return the insertion string for `entry` tailored to `'markdown'`, `'docx'`, or `'latex'`."""
    m = (mode or "markdown").strip().lower()
    if isinstance(entry, str):
        return entry
    if m == "latex":
        return entry.latex
    return entry.symbol


# ==============================================================================
# 4. Headless-Safe Unified SymbolPickerDialog & CodeBlockDialog
# ==============================================================================

class SymbolPickerDialog(QDialog):
    """Unified searchable 360+ 12-Category Symbol Picker (PySide6 + Headless safe)."""

    if QT_AVAILABLE:
        symbol_selected = pyqtSignal(str)
        entry_selected = pyqtSignal(object)

    def __init__(self, parent=None, *, mode: str = "markdown"):
        super().__init__(parent)
        if not QT_AVAILABLE:
            self.symbol_selected = _DummySignal()
            self.entry_selected = _DummySignal()
        self.mode: str = (mode or "markdown").strip().lower()
        self.selected_entry: Optional[SymbolEntry] = None
        self._filtered_entries: List[SymbolEntry] = list(SYMBOL_CATALOG)

        if hasattr(self, "setWindowTitle"):
            self.setWindowTitle(f"Symbol Picker — {len(SYMBOL_CATALOG)} Symbols (12 Categories)")
        if hasattr(self, "resize"):
            self.resize(620, 460)

        layout = QVBoxLayout(self)
        top_row = QHBoxLayout()

        self.search_input = QLineEdit()
        if hasattr(self.search_input, "setPlaceholderText"):
            self.search_input.setPlaceholderText("Search 360+ symbols by name, LaTeX (\\alpha), or U+hex...")
        self.search_input.textChanged.connect(lambda _t="": self.filter_symbols())
        top_row.addWidget(self.search_input)

        self.cb_category = QComboBox()
        self.cb_category.addItem("All Categories")
        for cat in SYMBOL_CATEGORIES:
            self.cb_category.addItem(cat)
        self.cb_category.currentTextChanged.connect(lambda _t="": self.filter_symbols())
        top_row.addWidget(self.cb_category)
        layout.addLayout(top_row)

        self.lbl_count = QLabel(f"Showing {len(self._filtered_entries)} of {len(SYMBOL_CATALOG)} symbols")
        layout.addWidget(self.lbl_count)

        self.symbol_list = QListWidget()
        if hasattr(self.symbol_list, "itemDoubleClicked"):
            self.symbol_list.itemDoubleClicked.connect(lambda _it=None: self.accept_selection())
        layout.addWidget(self.symbol_list)

        btn_row = QHBoxLayout()
        self.btn_insert = QPushButton("Insert Symbol")
        self.btn_insert.clicked.connect(lambda _c=False: self.accept_selection())
        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(lambda _c=False: self.reject())
        btn_row.addWidget(self.btn_insert)
        btn_row.addWidget(self.btn_close)
        layout.addLayout(btn_row)

        self._populate_list()

    def _populate_list(self) -> None:
        self.symbol_list.clear()
        for entry in self._filtered_entries:
            label = f"{entry.symbol}   {entry.name}   [{entry.latex}]   ({entry.unicode_hex}) — {entry.category}"
            item = QListWidgetItem(label)
            if hasattr(item, "setData"):
                item.setData(Qt.ItemDataRole.UserRole, entry)
            self.symbol_list.addItem(item)
        if hasattr(self.lbl_count, "setText"):
            self.lbl_count.setText(f"Showing {len(self._filtered_entries)} of {len(SYMBOL_CATALOG)} symbols")

    def filter_symbols(
        self,
        query: Optional[str] = None,
        category: Optional[str] = None,
    ) -> List[SymbolEntry]:
        q = query if query is not None else (self.search_input.text() if hasattr(self.search_input, "text") else "")
        cat = category if category is not None else (self.cb_category.currentText() if hasattr(self.cb_category, "currentText") else "")
        self._filtered_entries = search_symbols(q, category=cat)
        self._populate_list()
        return list(self._filtered_entries)

    def select_entry(self, entry: SymbolEntry) -> str:
        """Select `entry`, emit signals, and return the mode-formatted insertion text."""
        self.selected_entry = entry
        formatted = format_symbol_for_editor(entry, mode=self.mode)
        self.entry_selected.emit(entry)
        self.symbol_selected.emit(formatted)
        return formatted

    def accept_selection(self) -> Optional[str]:
        row = self.symbol_list.currentRow() if hasattr(self.symbol_list, "currentRow") else -1
        if row < 0 and self._filtered_entries:
            row = 0
        if 0 <= row < len(self._filtered_entries):
            formatted = self.select_entry(self._filtered_entries[row])
            self.accept()
            return formatted
        return None


class CodeBlockDialog(QDialog):
    """Searchable 40-Language Code Block Dialog with 10 pt Monospace Badge (PySide6 + Headless safe)."""

    if QT_AVAILABLE:
        code_block_ready = pyqtSignal(str, str)

    def __init__(
        self,
        parent=None,
        *,
        mode: str = "markdown",
        default_language: str = "python",
        initial_code: str = "",
    ):
        super().__init__(parent)
        if not QT_AVAILABLE:
            self.code_block_ready = _DummySignal()
        self.mode: str = (mode or "markdown").strip().lower()
        self._all_languages: List[str] = list(SUPPORTED_LANGUAGES)
        self._filtered_languages: List[str] = list(self._all_languages)

        if hasattr(self, "setWindowTitle"):
            self.setWindowTitle(f"Insert Code Block ({len(SUPPORTED_LANGUAGES)} Languages)")
        if hasattr(self, "resize"):
            self.resize(560, 400)

        layout = QVBoxLayout(self)

        top_row = QHBoxLayout()
        self.search_input = QLineEdit()
        if hasattr(self.search_input, "setPlaceholderText"):
            self.search_input.setPlaceholderText("Filter 40+ languages (python, rust, nextflow, sql...)")
        self.search_input.textChanged.connect(lambda _t="": self.filter_languages())
        top_row.addWidget(self.search_input)

        self.cb_language = QComboBox()
        if hasattr(self.cb_language, "setEditable"):
            self.cb_language.setEditable(True)
        self._custom_lang_text: str = ""
        top_row.addWidget(self.cb_language)

        self.lbl_font_badge = QLabel(f"{CODE_BLOCK_FONT_SIZE_PT} pt Monospace")
        self.lbl_font_badge.setObjectName("CodeBlockFontBadge")
        top_row.addWidget(self.lbl_font_badge)
        layout.addLayout(top_row)

        self.code_edit = QPlainTextEdit()
        if hasattr(self.code_edit, "setPlaceholderText"):
            self.code_edit.setPlaceholderText("Paste or write code snippet here...")
        if initial_code:
            self.code_edit.setPlainText(initial_code)
        layout.addWidget(self.code_edit)

        btn_row = QHBoxLayout()
        self.btn_insert = QPushButton("Insert Code Block")
        self.btn_insert.clicked.connect(lambda _c=False: self._on_accept())
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.clicked.connect(lambda _c=False: self.reject())
        btn_row.addWidget(self.btn_insert)
        btn_row.addWidget(self.btn_cancel)
        layout.addLayout(btn_row)

        self._populate_languages(default_language)

    def _populate_languages(self, preferred: str = "python") -> None:
        self.cb_language.clear()
        for lang_id in self._filtered_languages:
            spec = LANGUAGE_SPECS[lang_id]
            label = f"{spec['display_name']} ({lang_id})"
            self.cb_language.addItem(label, lang_id)
        if preferred in self._filtered_languages:
            self.set_language(preferred)
        elif self._filtered_languages:
            self.cb_language.setCurrentIndex(0)

    def filter_languages(self, query: Optional[str] = None) -> List[str]:
        q = (query if query is not None else (self.search_input.text() if hasattr(self.search_input, "text") else "")).strip().lower()
        if not q:
            self._filtered_languages = list(self._all_languages)
        else:
            matches = []
            for lang_id in self._all_languages:
                spec = LANGUAGE_SPECS[lang_id]
                if (
                    q in lang_id.lower()
                    or q in spec["display_name"].lower()
                    or any(q in a.lower() for a in spec.get("aliases", ()))
                ):
                    matches.append(lang_id)
            self._filtered_languages = matches
        current = self.get_language()
        self._populate_languages(current if current in self._filtered_languages else (self._filtered_languages[0] if self._filtered_languages else "python"))
        return list(self._filtered_languages)

    def set_language(self, language: str) -> str:
        target = (language or "python").strip().lower()
        self._custom_lang_text = ""
        for idx, lang_id in enumerate(self._filtered_languages):
            if lang_id == target or target in LANGUAGE_SPECS[lang_id].get("aliases", ()):
                self.cb_language.setCurrentIndex(idx)
                return lang_id
        self._custom_lang_text = target
        if hasattr(self.cb_language, "setCurrentText"):
            self.cb_language.setCurrentText(target)
        return target

    def get_language(self) -> str:
        if getattr(self, "_custom_lang_text", ""):
            return self._custom_lang_text
        if hasattr(self.cb_language, "currentData"):
            data = self.cb_language.currentData()
            if data:
                return str(data)
        txt = self.cb_language.currentText() if hasattr(self.cb_language, "currentText") else "python"
        m = re.search(r"\(([a-zA-Z0-9_+#\-]+)\)\s*$", str(txt or "").strip())
        if m:
            return m.group(1).lower()
        cleaned = str(txt or "python").strip().lower()
        return cleaned or "python"

    def set_code(self, code: str) -> None:
        self.code_edit.setPlainText(str(code or ""))

    def get_code(self) -> str:
        return self.code_edit.toPlainText()

    def get_formatted_block(self) -> str:
        lang = self.get_language()
        code = self.get_code() or "# code"
        if self.mode == "latex":
            return format_latex_code_block(code, language=lang, font_size_pt=CODE_BLOCK_FONT_SIZE_PT)
        return format_markdown_code_block(code, language=lang)

    def _on_accept(self) -> None:
        self.code_block_ready.emit(self.get_language(), self.get_code())
        self.accept()


__all__ = [
    "FontCatalogEntry",
    "SIL_OFL_FONT_CATALOG",
    "get_font_families",
    "get_font_entry",
    "FONT_SIZE_SCALE_PT",
    "FONT_SIZE_LABELS",
    "format_font_size_label",
    "parse_custom_font_size",
    "SYMBOL_CATEGORIES",
    "SymbolEntry",
    "SYMBOL_CATALOG",
    "search_symbols",
    "format_symbol_for_editor",
    "SymbolPickerDialog",
    "CodeBlockDialog",
]
