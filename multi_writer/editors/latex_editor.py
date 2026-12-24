"""
Multi-Writer — Typeset Studio: Offline LaTeX Editor & Hardened Compiler Studio
==============================================================================
Module:       multi_writer.editors.latex_editor
Layer:        Editors — Typeset Studio (`.tex`/`.ltx`/`.zip`)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (gzip, os, re, shutil, subprocess, tempfile);
              optional LGPLv3 `PySide6` via `qt_compat`

Purpose:
    Provides Typeset Studio's offline multi-file LaTeX authoring workspace:
    40+ package catalog, symbol/math toolbar, FormCast LaTeX templates,
    real-time diagnostics drawer, offline math preview, SyncTeX navigation,
    and hardened local PDF compilation (`pdflatex`/`xelatex`/`lualatex`/
    `tectonic` + zero-TeX native fallback).

Security & Rootless Invariants:
    - Hardens local TeX invocations with `-no-shell-escape`, `--` end-of-
      options separator, sanitized `job_name`, `shell=False`, and paranoid
      `openin_any=p` / `openout_any=p` environment variables.
    - Keeps `hyperref` last in default preambles and maintains headless Qt
      parity via LGPLv3 `PySide6`-first `qt_compat`.

Key Exports:
    - `extract_latex_citation_keys`, `normalize_biblatex_citations`,
      `LaTeXLibraryCatalog`, `DiagnosticIssue`, `LaTeXDiagnosticsEngine`,
      `LaTeXTemplateLibrary`, `CompileResult`, `OfflinePDFCompiler`,
      `LaTeXPreambleManager`, `TableCorrectionEngine`, `FigureGenerator`,
      `LaTeXStructureItem`, `LaTeXStructureParser`, `TeXLogInspector`,
      `LaTeXWizards`, `LaTeXAutoCompleteEngine`
"""

import gzip
import os
import sys
import re
import shutil
import subprocess
import tempfile
import time
from typing import Optional, Dict, List, Any, Tuple, Set
from dataclasses import dataclass, field

from .markdown_editor import (
    get_completion_candidates,
    SLASH_COMMANDS,
    expand_slash_command,
    build_environment_snippet,
    compute_focus_span,
    discover_project_images,
    LATEX_ENVIRONMENTS,
    LATEX_COMMON_COMMANDS,
)
from .spellcheck import OfflineSpellChecker, SpellCheckHighlighter
from .typewriter_mode import center_cursor_in_viewport
from ..analysis.readability_linter import ReadabilityStyleLinter, HIGHLIGHT_COLORS
from ..core.logging_utils import get_logger, log_suppressed
from ..core.review_comments import ReviewManager, ReviewComment
from ..core.security import PathSecurity, SecurityError, StrictAirGapPolicy
from ..core.template_library import (
    FigureTemplateGallery,
    TableTemplateGallery,
    TemplateLibrary,
)
from ..core.typography_symbols import (
    FONT_SIZE_LABELS,
    FONT_SIZE_SCALE_PT,
    SIL_OFL_FONT_CATALOG,
    CodeBlockDialog,
    SymbolEntry,
    SymbolPickerDialog,
    format_font_size_label,
    format_symbol_for_editor,
    get_font_families,
    parse_custom_font_size,
)
from ..ui.theme import get_theme_tokens, normalize_theme_mode
from ..utils.syntax_highlighter import (
    CODE_BLOCK_FONT_SIZE_PT,
    format_latex_code_block,
    format_latex_inline_code,
)

_logger = get_logger("editors.latex_editor")


# BibLaTeX & Natbib citation parsing / normalization patterns (including plural multi-brace commands)
_BIBLATEX_PLURAL_RE = re.compile(
    r'\\(?:parencites|textcites|autocites|cites)\*?'
    r'(?:\s*\([^)]*\)){0,2}'
    r'((?:(?:\s*\[[^\]]*\]){0,2}\s*\{[^}]+\})+)',
    re.IGNORECASE,
)
_BIBLATEX_SINGLE_RE = re.compile(
    r'\\(?:parencite|textcite|autocite|citep|citet|cite)\*?'
    r'(?:\s*\[[^\]]*\]){0,2}\s*\{([^}]+)\}',
    re.IGNORECASE,
)


def extract_latex_citation_keys(clean_line: str) -> List[Tuple[int, str]]:
    """
    Extract `(1-based column, citekey)` pairs from a comment-stripped LaTeX line.
    Supports standard `\\cite`, Natbib `\\citep`/`\\citet`, and BibLaTeX singular & plural
    multi-brace commands (`\\parencite`, `\\parencites`, `\\textcite`, `\\textcites`,
    `\\autocite`, `\\autocites`, `\\cites`) with optional `(pre)(post)` and `[pre][post]` arguments.
    """
    results: List[Tuple[int, str]] = []
    consumed_spans: List[Tuple[int, int]] = []

    for m in _BIBLATEX_PLURAL_RE.finditer(clean_line):
        consumed_spans.append((m.start(), m.end()))
        col = m.start() + 1
        groups_block = m.group(1)
        for gm in re.finditer(r'\{([^}]+)\}', groups_block):
            for k in (k.strip() for k in gm.group(1).split(",") if k.strip()):
                results.append((col, k))

    for m in _BIBLATEX_SINGLE_RE.finditer(clean_line):
        if any(s <= m.start() < e for s, e in consumed_spans):
            continue
        col = m.start() + 1
        for k in (k.strip() for k in m.group(1).split(",") if k.strip()):
            results.append((col, k))

    return results


def normalize_biblatex_citations(text: str) -> str:
    """
    Convert BibLaTeX / Natbib citation commands (including plural multi-brace `\\parencites{k1}{k2}`
    and `\\textcites[see][]{k1}{k2}`) into Markdown `[@k1] [@k2]` badges for clean live preview rendering.
    """
    if not text:
        return text

    def _plural_repl(m):
        keys: List[str] = []
        for gm in re.finditer(r'\{([^}]+)\}', m.group(1)):
            for k in (k.strip() for k in gm.group(1).split(",") if k.strip()):
                keys.append(k)
        return " ".join(f"[@{k}]" for k in keys)

    def _single_repl(m):
        keys = [k.strip() for k in m.group(1).split(",") if k.strip()]
        return " ".join(f"[@{k}]" for k in keys)

    out = _BIBLATEX_PLURAL_RE.sub(_plural_repl, text)
    out = _BIBLATEX_SINGLE_RE.sub(_single_repl, out)
    return out


# ==============================================================================
# 1. Package Library Catalog (40+ Offline Standard Overleaf Packages)
# ==============================================================================

class LaTeXLibraryCatalog:
    """Comprehensive catalog of standard Overleaf packages. Fully offline with preamble management."""

    PACKAGES: Dict[str, Dict[str, Any]] = {
        # Math & Science
        "amsmath": {
            "category": "Math & Science",
            "description": "AMS mathematical facilities, alignment environments, and display math tools.",
            "options": "",
            "sample": "\\begin{align}\n  a &= b + c \\\\\n  d &= e + f\n\\end{align}",
            "docs": "Essential for multiline equations, align, gather, and subequations."
        },
        "amssymb": {
            "category": "Math & Science",
            "description": "Extended mathematical symbol collection and blackboard bold characters.",
            "options": "",
            "sample": "\\mathbb{R}^n, \\therefore, \\blacksquare",
            "docs": "Provides standard mathematical symbols like real numbers \\mathbb{R}."
        },
        "amsfonts": {
            "category": "Math & Science",
            "description": "TeX fonts from the American Mathematical Society.",
            "options": "",
            "sample": "\\mathfrak{g}, \\mathbb{C}",
            "docs": "Provides fraktur and blackboard fonts."
        },
        "mathtools": {
            "category": "Math & Science",
            "description": "Enhancements, bug fixes, and advanced delimiters for amsmath.",
            "options": "",
            "sample": "\\coloneqq, \\DeclarePairedDelimiter\\abs{\\lvert}{\\rvert}",
            "docs": "Adds definitions for coloneqq, paired delimiters, and arrow extensions."
        },
        "bm": {
            "category": "Math & Science",
            "description": "Bold mathematical symbols preserving font style and italics.",
            "options": "",
            "sample": "\\bm{\\alpha} + \\bm{x}",
            "docs": "Use \\bm{} instead of \\mathbf{} for Greek letters and math symbols."
        },
        "siunitx": {
            "category": "Math & Science",
            "description": "Comprehensive SI units and formatted number typesetting.",
            "options": "",
            "sample": "\\SI{9.81}{\\meter\\per\\second\\squared}, \\num{1.23e-4}",
            "docs": "Ensures consistent scientific typography for numbers and units."
        },
        "physics": {
            "category": "Math & Science",
            "description": "Flexible macros for physics vectors, derivatives, and bra-ket notation.",
            "options": "",
            "sample": "\\bra{\\psi}\\ket{\\phi}, \\pdv{f}{x}, \\grad\\vb{E}",
            "docs": "Standard physics shorthand for quantum states and vector calculus."
        },
        "chemformula": {
            "category": "Math & Science",
            "description": "Typesetting chemical formulas and reaction equations.",
            "options": "",
            "sample": "\\ch{2 H2 + O2 -> 2 H2O}",
            "docs": "Straightforward chemical formula typesetting."
        },
        "cancel": {
            "category": "Math & Science",
            "description": "Draw cancel lines through math expressions for reductions.",
            "options": "",
            "sample": "\\cancel{x + 1}, \\cancelto{0}{x}",
            "docs": "Useful for derivations showing terms canceling out."
        },
        "derivative": {
            "category": "Math & Science",
            "description": "Typeset derivatives, differentials, and partials cleanly.",
            "options": "",
            "sample": "\\odv{y}{x}, \\pdv[2]{f}{t}",
            "docs": "Modern package for ordinary and partial derivatives."
        },

        # Tables & Alignment
        "booktabs": {
            "category": "Tables & Alignment",
            "description": "Publication-quality horizontal rules for professional tables.",
            "options": "",
            "sample": "\\toprule \\midrule \\bottomrule",
            "docs": "Replaces crude \\hline with weighted, spaced rules."
        },
        "tabularx": {
            "category": "Tables & Alignment",
            "description": "Tabular environment with auto-expanding 'X' columns.",
            "options": "",
            "sample": "\\begin{tabularx}{\\linewidth}{l X r}",
            "docs": "Guarantees table matches page width by expanding columns."
        },
        "array": {
            "category": "Tables & Alignment",
            "description": "Extended column formatting and programmatic cell styling.",
            "options": "",
            "sample": "\\newcolumntype{C}{>{\\centering\\arraybackslash}p{3cm}}",
            "docs": "Foundational package for table column definitions."
        },
        "longtable": {
            "category": "Tables & Alignment",
            "description": "Multi-page tables spanning page boundaries with repeat headers.",
            "options": "",
            "sample": "\\begin{longtable}{lll}",
            "docs": "Use when tables contain too many rows for a single page."
        },
        "multirow": {
            "category": "Tables & Alignment",
            "description": "Create tabular cells that span across multiple vertical rows.",
            "options": "",
            "sample": "\\multirow{2}{*}{Merged Cell}",
            "docs": "Supports multirow spanning inside tabular environments."
        },
        "makecell": {
            "category": "Tables & Alignment",
            "description": "Tabular column heads and multilined cells in a single entry.",
            "options": "",
            "sample": "\\makecell{Line 1\\\\Line 2}",
            "docs": "Allows easy manual line breaks inside table cells."
        },
        "colortbl": {
            "category": "Tables & Alignment",
            "description": "Add background color to rows, columns, and individual cells.",
            "options": "",
            "sample": "\\rowcolor{gray!20}",
            "docs": "Enables colored alternating rows in tables."
        },

        # Figures & Graphics
        "graphicx": {
            "category": "Figures & Graphics",
            "description": "Enhanced graphics insertion, scaling, and rotation.",
            "options": "",
            "sample": "\\includegraphics[width=\\linewidth]{figure.png}",
            "docs": "Universal package for including images and PDF figures."
        },
        "subcaption": {
            "category": "Figures & Graphics",
            "description": "Subfigures and subcaptions with independent labels.",
            "options": "",
            "sample": "\\begin{subfigure}{0.48\\linewidth} ... \\end{subfigure}",
            "docs": "Modern replacement for obsolete subfigure and subfig packages."
        },
        "caption": {
            "category": "Figures & Graphics",
            "description": "Fine-grained customization of captions in figures and tables.",
            "options": "font=small,labelfont=bf",
            "sample": "\\captionsetup{font=small,labelfont=bf}",
            "docs": "Controls caption font size, label weights, and separators."
        },
        "float": {
            "category": "Figures & Graphics",
            "description": "Precise float placement control (including [H] hard placement).",
            "options": "",
            "sample": "\\begin{figure}[H]",
            "docs": "Forces figures/tables to stay exactly where defined."
        },
        "wrapfig": {
            "category": "Figures & Graphics",
            "description": "Produces figures with paragraphs wrapping around them.",
            "options": "",
            "sample": "\\begin{wrapfigure}{r}{0.4\\textwidth} ... \\end{wrapfigure}",
            "docs": "Useful for magazine, textbook, or novel layouts."
        },
        "tikz": {
            "category": "Figures & Graphics",
            "description": "Create high-resolution vector diagrams and flowcharts directly in TeX.",
            "options": "",
            "sample": "\\begin{tikzpicture}\n  \\draw[thick,->] (0,0) -- (2,2);\n\\end{tikzpicture}",
            "docs": "Standard LaTeX graphic drawing system."
        },
        "pgfplots": {
            "category": "Figures & Graphics",
            "description": "Publication-quality 2D and 3D scientific plots.",
            "options": "compat=1.18",
            "sample": "\\begin{axis}\n  \\addplot coordinates {(0,1) (1,2)};\n\\end{axis}",
            "docs": "Directly plot scientific data curves within LaTeX."
        },

        # Layout & Typography
        "geometry": {
            "category": "Layout & Typography",
            "description": "Flexible and simple interface to page dimensions and margins.",
            "options": "margin=1in",
            "sample": "\\usepackage[margin=1in]{geometry}",
            "docs": "Set page margins, paper size, and orientation."
        },
        "microtype": {
            "category": "Layout & Typography",
            "description": "Subliminal typographic refinements, font expansion, and character protrusion.",
            "options": "",
            "sample": "\\usepackage{microtype}",
            "docs": "Significantly improves text justification and reduces hyphenation."
        },
        "setspace": {
            "category": "Layout & Typography",
            "description": "Control line spacing (singlespacing, onehalfspacing, doublespacing).",
            "options": "",
            "sample": "\\onehalfspacing",
            "docs": "Essential for thesis and dissertation draft submissions."
        },
        "multicol": {
            "category": "Layout & Typography",
            "description": "Intermix single and multi-column document layouts on the same page.",
            "options": "",
            "sample": "\\begin{multicols}{2} ... \\end{multicols}",
            "docs": "Enables multi-column blocks without starting a new page."
        },
        "fancyhdr": {
            "category": "Layout & Typography",
            "description": "Extensive facilities for constructing custom headers and footers.",
            "options": "",
            "sample": "\\pagestyle{fancy}\n\\rhead{Page \\thepage}",
            "docs": "Configure running page headers and footers."
        },
        "titlesec": {
            "category": "Layout & Typography",
            "description": "Custom styling for section headings, titles, and spacing.",
            "options": "",
            "sample": "\\titleformat{\\section}{\\bfseries\\large}{\\thesection}{1em}{}",
            "docs": "Style section numbers, fonts, and borders."
        },
        "enumitem": {
            "category": "Layout & Typography",
            "description": "Complete control over layout of itemize, enumerate, and description lists.",
            "options": "",
            "sample": "\\begin{enumerate}[label=(\\alph*),noitemsep]",
            "docs": "Customize list labels, indentation, and vertical spacing."
        },
        "lineno": {
            "category": "Layout & Typography",
            "description": "Line numbers on paragraphs for peer-review manuscript submission.",
            "options": "",
            "sample": "\\linenumbers",
            "docs": "Standard requirement for journal review submissions."
        },

        # Citations & Bibliography
        "cite": {
            "category": "Citations & Bibliography",
            "description": "Numeric citation handling with automatic sorting and range compression.",
            "options": "",
            "sample": "\\cite{einstein1905, hawking1974}",
            "docs": "Compresses [1, 2, 3] into [1-3]."
        },
        "natbib": {
            "category": "Citations & Bibliography",
            "description": "Flexible bibliography support for both author-year and numerical citations.",
            "options": "numbers,sort&compress",
            "sample": "\\citep{smith2020}, \\citet{smith2020}",
            "docs": "Standard citation system across sciences."
        },
        "biblatex": {
            "category": "Citations & Bibliography",
            "description": "Modern bibliography management with Biber backend and rich styling.",
            "options": "style=numeric,backend=biber",
            "sample": "\\printbibliography",
            "docs": "Next-generation bibliography system replacing legacy BibTeX."
        },
        "hyperref": {
            "category": "Citations & Bibliography",
            "description": "Hypertext links in PDF documents for cross-references, URLs, citations.",
            "options": "colorlinks=true,linkcolor=blue,citecolor=blue,urlcolor=blue",
            "sample": "\\href{https://example.com}{Link}",
            "docs": "Must typically be loaded as the last package in the preamble."
        },
        "cleveref": {
            "category": "Citations & Bibliography",
            "description": "Intelligent cross-referencing automatically determining reference type.",
            "options": "capitalize",
            "sample": "\\cref{fig:model}, \\cref{eq:loss}",
            "docs": "Automatically prints 'Figure 1' or 'Equation (2)' without manual typing."
        },

        # Code & Algorithms
        "listings": {
            "category": "Code & Algorithms",
            "description": "Typeset source code with syntax highlighting and line numbering.",
            "options": "",
            "sample": "\\begin{lstlisting}[language=Python]\ndef hello():\n    print('hi')\n\\end{lstlisting}",
            "docs": "Standard offline code listing package."
        },
        "algorithm2e": {
            "category": "Code & Algorithms",
            "description": "Floating algorithm environment with flexible pseudocode keywords.",
            "options": "ruled,vlined",
            "sample": "\\begin{algorithm}[H]\n\\caption{Process Data}\n\\KwIn{Data}\n\\Return{Result}\n\\end{algorithm}",
            "docs": "Widely used in computer science publications."
        },
        "algorithmicx": {
            "category": "Code & Algorithms",
            "description": "Second-generation algorithmic pseudocode typesetting system.",
            "options": "",
            "sample": "\\begin{algorithmic}\n\\State $x \\gets 1$\n\\end{algorithmic}",
            "docs": "Flexible algorithm layout system."
        },
        "algpseudocode": {
            "category": "Code & Algorithms",
            "description": "Pseudocode layout system used with algorithmicx.",
            "options": "",
            "sample": "\\begin{algorithmic}[1]\n\\Procedure{Euclid}{$a,b$}\n\\EndProcedure\n\\end{algorithmic}",
            "docs": "Clean, structured pseudocode formatting."
        },

        # Theorems & Callouts
        "amsthm": {
            "category": "Theorems & Callouts",
            "description": "Typesetting theorems, lemmas, proofs, and definitions.",
            "options": "",
            "sample": "\\newtheorem{theorem}{Theorem}\n\\begin{theorem} ... \\end{theorem}\n\\begin{proof} ... \\end{proof}",
            "docs": "Official AMS package for mathematical theorems and proof blocks."
        },
        "thmtools": {
            "category": "Theorems & Callouts",
            "description": "Extended key-value configuration for theorem environments.",
            "options": "",
            "sample": "\\declaretheorem[name=Lemma,numberwithin=section]{lem}",
            "docs": "Powerful interface to customize theorem styling."
        },
        "tcolorbox": {
            "category": "Theorems & Callouts",
            "description": "Colored boxes, callouts, and highlighted frames with rounded corners.",
            "options": "",
            "sample": "\\begin{tcolorbox}[title=Note]\nKey insight here.\n\\end{tcolorbox}",
            "docs": "Popular for callout boxes and highlighted tips."
        },
        "framed": {
            "category": "Theorems & Callouts",
            "description": "Framed or shaded environments that preserve page breaks cleanly.",
            "options": "",
            "sample": "\\begin{framed} ... \\end{framed}",
            "docs": "Simple border frames around text blocks."
        },

        # Colors & Utilities
        "xcolor": {
            "category": "Colors & Utilities",
            "description": "Driver-independent color extensions with custom tint blending.",
            "options": "table,xcdraw",
            "sample": "\\textcolor{blue}{Text}, \\colorbox{yellow}{Highlight}",
            "docs": "Universal color handling in LaTeX."
        },
        "comment": {
            "category": "Colors & Utilities",
            "description": "Selectively include or exclude large multi-line blocks of text.",
            "options": "",
            "sample": "\\begin{comment} ... \\end{comment}",
            "docs": "Multi-line comments ignored during compilation."
        },
        "lipsum": {
            "category": "Colors & Utilities",
            "description": "Generate Lorem Ipsum dummy placeholder paragraphs.",
            "options": "",
            "sample": "\\lipsum[1-3]",
            "docs": "Convenient for testing document layouts."
        },
        "todonotes": {
            "category": "Colors & Utilities",
            "description": "Mark TODO notes in manuscript margins with visual callouts.",
            "options": "",
            "sample": "\\todo{Check citation here}",
            "docs": "Overleaf-style margin notes during manuscript drafting."
        },
        "csquotes": {
            "category": "Colors & Utilities",
            "description": "Context-sensitive quotation facilities respecting localization.",
            "options": "",
            "sample": "\\enquote{Quoted text}",
            "docs": "Ensures proper typographer's quotes."
        }
    }

    @classmethod
    def get_all_libraries(cls) -> Dict[str, Dict[str, Any]]:
        return dict(cls.PACKAGES)

    @classmethod
    def get_categories(cls) -> List[str]:
        return sorted(list({p["category"] for p in cls.PACKAGES.values()}))

    @classmethod
    def get_libraries_by_category(cls, category: str) -> List[Dict[str, Any]]:
        return [
            {"name": name, **info}
            for name, info in cls.PACKAGES.items()
            if info.get("category") == category
        ]

    @classmethod
    def search_libraries(cls, query: str) -> List[Dict[str, Any]]:
        q = query.strip().lower()
        if not q:
            return [{"name": name, **info} for name, info in cls.PACKAGES.items()]
        results = []
        for name, info in cls.PACKAGES.items():
            if (q in name.lower() or
                q in info.get("description", "").lower() or
                q in info.get("category", "").lower() or
                q in info.get("docs", "").lower()):
                results.append({"name": name, **info})
        return results

    @classmethod
    def has_package(cls, latex_text: str, package_name: str) -> bool:
        # Ignore LaTeX comments (% to EOL, respecting escaped \%)
        uncommented = re.sub(r'(?<!\\)%.*', '', latex_text)
        pattern = r'\\usepackage(?:\s*\[[^\]]*\])?\s*\{[^}]*\b' + re.escape(package_name) + r'\b[^}]*\}'
        return bool(re.search(pattern, uncommented))

    @classmethod
    def inject_package(cls, latex_text: str, package_name: str, options: str = "") -> str:
        """Injects \\usepackage[options]{package_name} cleanly into the preamble without duplication."""
        if cls.has_package(latex_text, package_name):
            return latex_text

        opt_part = f"[{options}]" if options else ""
        line_to_add = f"\\usepackage{opt_part}{{{package_name}}}"

        if r"\begin{document}" in latex_text:
            doc_idx = latex_text.find(r"\begin{document}")
            preamble = latex_text[:doc_idx]
            post = latex_text[doc_idx:]

            # Keep hyperref loaded last when injecting other packages
            if package_name != "hyperref":
                href_match = re.search(r'^[ \t]*\\usepackage(?:\[[^\]]*\])?\{[^}]*\bhyperref\b[^}]*\}', preamble, flags=re.MULTILINE)
                if href_match:
                    insert_pos = href_match.start()
                    preamble = preamble[:insert_pos] + line_to_add + "\n" + preamble[insert_pos:]
                    return preamble + post

            pkg_matches = list(re.finditer(r'\\usepackage(?:\[[^\]]*\])?\{[^}]*\}', preamble))
            if pkg_matches:
                last_match = pkg_matches[-1]
                insert_pos = last_match.end()
                nl_pos = preamble.find("\n", insert_pos)
                if nl_pos != -1:
                    preamble = preamble[:nl_pos+1] + line_to_add + "\n" + preamble[nl_pos+1:]
                else:
                    preamble = preamble[:insert_pos] + "\n" + line_to_add + preamble[insert_pos:]
            else:
                preamble = preamble.rstrip() + "\n" + line_to_add + "\n\n"
            return preamble + post
        else:
            return line_to_add + "\n" + latex_text

    @classmethod
    def remove_package(cls, latex_text: str, package_name: str) -> str:
        """Removes a package cleanly from the preamble."""
        def _repl(m):
            full = m.group(0)
            options = m.group(1) or ""
            pkgs_str = m.group(2)
            pkgs = [p.strip() for p in pkgs_str.split(",") if p.strip()]
            if package_name in pkgs:
                pkgs.remove(package_name)
                if not pkgs:
                    return ""
                opt_part = f"[{options}]" if options else ""
                return f"\\usepackage{opt_part}{{{','.join(pkgs)}}}"
            return full

        pattern = r'\\usepackage(?:\[([^\]]*)\])?\{([^}]*)\}\s*\n?'
        return re.sub(pattern, _repl, latex_text)


# ==============================================================================
# 2. Real-Time Offline Diagnostics & Linting Engine
# ==============================================================================

@dataclass
class DiagnosticIssue:
    line: int
    column: int
    severity: str  # "error", "warning", "info"
    message: str
    rule: str
    suggestion: Optional[str] = None


class LaTeXDiagnosticsEngine:
    """
    Parses and audits LaTeX documents completely offline:
    - Unbalanced curly braces { and }
    - Mismatched or unclosed environments (\\begin{...} vs \\end{...})
    - Unclosed math delimiters ($$, \\[ \\], $)
    - Undefined citations
    - Undefined cross-references & duplicate labels
    - Missing package declarations for commands used
    """

    _VERBATIM_ENVS = frozenset({
        "verbatim", "verbatim*", "Verbatim",
        "lstlisting", "lstlisting*",
        "minted", "minted*",
    })
    _VERB_BEGIN_RE = re.compile(
        r"\\begin\{(verbatim\*?|Verbatim|lstlisting\*?|minted\*?)\}"
    )

    @staticmethod
    def _strip_comments(line: str) -> str:
        """Strips TeX comments (% ...) respecting escaped \\% signs."""
        res = []
        escaped = False
        for ch in line:
            if ch == '\\':
                escaped = not escaped
                res.append(ch)
            elif ch == '%' and not escaped:
                break
            else:
                escaped = False
                res.append(ch)
        return "".join(res)

    @classmethod
    def _mask_inline_verb(cls, line: str) -> str:
        """Mask inline `\\verb<d>...<d>` and `\\lstinline[...]<d>...<d>` payloads with spaces,
        preserving exact column offsets and keeping `\\lstinline` visible for missing-package checks.
        """
        if r"\verb" not in line and r"\lstinline" not in line:
            return line
        chars = list(line)
        n = len(chars)
        i = 0
        while i < n:
            if chars[i] != "\\":
                i += 1
                continue
            m_v = re.match(r"\\verb\*?(?![a-zA-Z])", line[i:])
            if m_v:
                d_idx = i + m_v.end()
                if d_idx < n and not line[d_idx].isspace():
                    delim = line[d_idx]
                    end_d = line.find(delim, d_idx + 1)
                    stop = (end_d + 1) if end_d != -1 else n
                    for k in range(i, stop):
                        chars[k] = " "
                    i = stop
                    continue
                i = d_idx
                continue
            m_l = re.match(r"\\lstinline(?![a-zA-Z])", line[i:])
            if m_l:
                cur = i + m_l.end()
                while cur < n and line[cur].isspace():
                    cur += 1
                if cur < n and line[cur] == "[":
                    end_sq = line.find("]", cur + 1)
                    if end_sq != -1:
                        cur = end_sq + 1
                    while cur < n and line[cur].isspace():
                        cur += 1
                if cur < n and not line[cur].isspace():
                    delim = line[cur]
                    close_delim = "}" if delim == "{" else delim
                    end_d = line.find(close_delim, cur + 1)
                    stop = (end_d + 1) if end_d != -1 else n
                    # Keep \lstinline visible for missing-package rule, mask only its delimited body
                    for k in range(cur, stop):
                        chars[k] = " "
                    i = stop
                    continue
                i = cur
                continue
            i += 1
        return "".join(chars)

    @classmethod
    def _mask_verbatim_and_comments(cls, latex_text: str) -> List[str]:
        """Return comment-stripped, verbatim-masked lines preserving exact 1:1 line and column numbers.

        Keeps `\\begin{<env>}` and `\\end{<env>}` tags visible so mismatched/unclosed environments
        and missing `listings` package checks remain accurate while ignoring all code payload inside
        `verbatim`, `lstlisting`, `minted`, and inline `\\verb`/`\\lstinline`.
        """
        raw_lines = latex_text.splitlines()
        masked_lines: List[str] = []
        in_verb_env: Optional[str] = None

        for raw_line in raw_lines:
            if in_verb_env is not None:
                end_tag = f"\\end{{{in_verb_env}}}"
                end_idx = raw_line.find(end_tag)
                if end_idx == -1:
                    masked_lines.append(" " * len(raw_line))
                    continue
                # Mask everything before \end{...}, keep \end{...}, then process remainder normally
                prefix = " " * end_idx + end_tag
                tail = raw_line[end_idx + len(end_tag):]
                in_verb_env = None
                tail_clean = cls._mask_inline_verb(cls._strip_comments(tail))
                masked_lines.append(prefix + tail_clean)
                continue

            # Outside verbatim env: scan for \begin{verbatim|lstlisting|minted} before comments
            stripped = cls._strip_comments(raw_line)
            out_parts: List[str] = []
            pos = 0
            n = len(stripped)
            while pos < n:
                m_beg = cls._VERB_BEGIN_RE.search(stripped, pos)
                if not m_beg:
                    out_parts.append(cls._mask_inline_verb(stripped[pos:]))
                    break
                # Keep code before \begin{...} masked for inline \verb
                out_parts.append(cls._mask_inline_verb(stripped[pos:m_beg.start()]))
                env_nm = m_beg.group(1)
                tag_str = m_beg.group(0)
                out_parts.append(tag_str)
                after_beg = m_beg.end()

                # Check if \end{env_nm} appears on the SAME line (in raw_line so % inside verbatim works!)
                end_tag = f"\\end{{{env_nm}}}"
                same_end = raw_line.find(end_tag, after_beg)
                if same_end != -1:
                    out_parts.append(" " * (same_end - after_beg))
                    out_parts.append(end_tag)
                    rest_raw = raw_line[same_end + len(end_tag):]
                    rest_clean = cls._mask_inline_verb(cls._strip_comments(rest_raw))
                    out_parts.append(rest_clean)
                    pos = n
                    break
                else:
                    # Remainder of this line is verbatim payload
                    out_parts.append(" " * max(0, len(raw_line) - after_beg))
                    in_verb_env = env_nm
                    pos = n
                    break

            masked_lines.append("".join(out_parts))

        return masked_lines

    @classmethod
    def diagnose(cls, latex_text: str, bib_keys: Optional[List[str]] = None) -> List[DiagnosticIssue]:
        issues: List[DiagnosticIssue] = []
        clean_lines = cls._mask_verbatim_and_comments(latex_text)

        # -------------------------------------------------------------
        # 1. Curly Braces Balancing
        # -------------------------------------------------------------
        brace_stack: List[Tuple[int, int]] = []
        for line_no, clean_line in enumerate(clean_lines, start=1):
            escaped = False
            for col_no, ch in enumerate(clean_line, start=1):
                if ch == '\\':
                    escaped = not escaped
                    continue
                if escaped:
                    escaped = False
                    continue
                if ch == '{':
                    brace_stack.append((line_no, col_no))
                elif ch == '}':
                    if not brace_stack:
                        issues.append(DiagnosticIssue(
                            line=line_no,
                            column=col_no,
                            severity="error",
                            message=f"Unmatched closing brace '}}' at line {line_no}, col {col_no}.",
                            rule="unmatched_brace",
                            suggestion="Remove extra closing brace or add matching opening brace."
                        ))
                    else:
                        brace_stack.pop()

        for b_line, b_col in brace_stack:
            issues.append(DiagnosticIssue(
                line=b_line,
                column=b_col,
                severity="error",
                message=f"Unclosed opening brace '{{' at line {b_line}, col {b_col}.",
                rule="unclosed_brace",
                suggestion="Add matching closing brace '}'."
            ))

        # -------------------------------------------------------------
        # 2. Environment Matching (\begin{...} vs \end{...})
        # -------------------------------------------------------------
        env_stack: List[Tuple[str, int]] = []
        env_regex = re.compile(r'\\(begin|end)\{([a-zA-Z0-9*_-]+)\}')

        for line_no, clean_line in enumerate(clean_lines, start=1):
            for m in env_regex.finditer(clean_line):
                action = m.group(1)
                env_name = m.group(2)
                col_no = m.start() + 1
                if action == "begin":
                    env_stack.append((env_name, line_no))
                elif action == "end":
                    if not env_stack:
                        issues.append(DiagnosticIssue(
                            line=line_no,
                            column=col_no,
                            severity="error",
                            message=f"Mismatched \\end{{{env_name}}} with no corresponding \\begin at line {line_no}.",
                            rule="mismatched_env",
                            suggestion=f"Remove \\end{{{env_name}}} or add \\begin{{{env_name}}}."
                        ))
                    elif env_stack[-1][0] == env_name:
                        env_stack.pop()
                    else:
                        top_env, top_line = env_stack.pop()
                        issues.append(DiagnosticIssue(
                            line=line_no,
                            column=col_no,
                            severity="error",
                            message=f"Mismatched environment: \\begin{{{top_env}}} at line {top_line} closed by \\end{{{env_name}}} at line {line_no}.",
                            rule="mismatched_env",
                            suggestion=f"Replace \\end{{{env_name}}} with \\end{{{top_env}}}."
                        ))

        for env_name, start_line in env_stack:
            issues.append(DiagnosticIssue(
                line=start_line,
                column=1,
                severity="error",
                message=f"Unclosed environment \\begin{{{env_name}}} opened at line {start_line}.",
                rule="unclosed_env",
                suggestion=f"Add \\end{{{env_name}}} before the end of document."
            ))

        # -------------------------------------------------------------
        # 3. Math Delimiters (\[ \], $$, $)
        # -------------------------------------------------------------
        disp_stack: List[int] = []
        for line_no, clean_line in enumerate(clean_lines, start=1):
            for m in re.finditer(r'\\(\[|\])', clean_line):
                delim = m.group(1)
                if delim == '[':
                    disp_stack.append(line_no)
                elif delim == ']':
                    if not disp_stack:
                        issues.append(DiagnosticIssue(
                            line=line_no,
                            column=m.start() + 1,
                            severity="error",
                            message=f"Stray display math closing delimiter '\\]' at line {line_no}.",
                            rule="unclosed_math",
                            suggestion="Add matching '\\[ display math opener."
                        ))
                    else:
                        disp_stack.pop()

        for start_line in disp_stack:
            issues.append(DiagnosticIssue(
                line=start_line,
                column=1,
                severity="error",
                message=f"Unclosed display math '\\[ opened at line {start_line}.",
                rule="unclosed_math",
                suggestion="Add matching '\\]' closing delimiter."
            ))

        # Display math $$ pairs
        dollar_pairs = []
        for line_no, clean_line in enumerate(clean_lines, start=1):
            for m in re.finditer(r'\$\$', clean_line):
                dollar_pairs.append(line_no)
        if len(dollar_pairs) % 2 != 0:
            last_line = dollar_pairs[-1] if dollar_pairs else 1
            issues.append(DiagnosticIssue(
                line=last_line,
                column=1,
                severity="error",
                message="Unbalanced display math '$$' delimiters.",
                rule="unclosed_math",
                suggestion="Ensure '$$' blocks are opened and closed in pairs."
            ))

        # -------------------------------------------------------------
        # 4. Citations & References (BibTeX, Natbib, and BibLaTeX singular & plural)
        # -------------------------------------------------------------
        if bib_keys is not None:
            bib_set = set(bib_keys)
            for line_no, clean_line in enumerate(clean_lines, start=1):
                for col_no, k in extract_latex_citation_keys(clean_line):
                    if k not in bib_set:
                        issues.append(DiagnosticIssue(
                            line=line_no,
                            column=col_no,
                            severity="warning",
                            message=f"Undefined citation key: '{k}'.",
                            rule="undefined_citation",
                            suggestion=f"Add BibTeX entry for '{k}' to references."
                        ))

        # Labels & Cross-references
        defined_labels: Dict[str, int] = {}
        label_regex = re.compile(r'\\label\{([^}]+)\}')
        ref_regex = re.compile(r'\\(?:ref|pageref|eqref|cref|Cref)\{([^}]+)\}')

        for line_no, clean_line in enumerate(clean_lines, start=1):
            for m in label_regex.finditer(clean_line):
                lbl = m.group(1).strip()
                if lbl in defined_labels:
                    issues.append(DiagnosticIssue(
                        line=line_no,
                        column=m.start() + 1,
                        severity="warning",
                        message=f"Duplicate label: '{lbl}' previously defined at line {defined_labels[lbl]}.",
                        rule="duplicate_label",
                        suggestion=f"Use a unique identifier for \\label{{{lbl}}}."
                    ))
                else:
                    defined_labels[lbl] = line_no

        for line_no, clean_line in enumerate(clean_lines, start=1):
            for m in ref_regex.finditer(clean_line):
                refs_str = m.group(1)
                for r in [r.strip() for r in refs_str.split(",") if r.strip()]:
                    if r not in defined_labels:
                        issues.append(DiagnosticIssue(
                            line=line_no,
                            column=m.start() + 1,
                            severity="warning",
                            message=f"Undefined cross-reference: '{r}'.",
                            rule="undefined_ref",
                            suggestion=f"Define \\label{{{r}}} near the corresponding float, section, or equation."
                        ))

        # -------------------------------------------------------------
        # 5. Missing Package Rules
        # -------------------------------------------------------------
        package_rules = [
            (r'\\(toprule|midrule|bottomrule)', "booktabs", "Table rule command"),
            (r'\\includegraphics', "graphicx", "Image insertion command"),
            (r'\\begin\{(align|gather|multline|flalign)\*?\}', "amsmath", "Display math environment"),
            (r'\\(href|url)\{', "hyperref", "Hyperlink command"),
            (r'\\begin\{lstlisting\}|\\lstinline', "listings", "Code listing command"),
            (r'\\begin\{tikzpicture\}', "tikz", "Vector graphics environment"),
            (r'\\begin\{subfigure\}', "subcaption", "Subfigure environment"),
            (r'\\(SI|num)\{', "siunitx", "SI units command"),
            (r'\\bm\{', "bm", "Bold math command"),
        ]

        for pattern, pkg, desc in package_rules:
            if not LaTeXLibraryCatalog.has_package(latex_text, pkg):
                reg = re.compile(pattern)
                for line_no, clean_line in enumerate(clean_lines, start=1):
                    m = reg.search(clean_line)
                    if m:
                        issues.append(DiagnosticIssue(
                            line=line_no,
                            column=m.start() + 1,
                            severity="warning",
                            message=f"{desc} '{m.group(0)}' requires package '{pkg}'.",
                            rule="missing_package",
                            suggestion=f"Add \\usepackage{{{pkg}}} to preamble."
                        ))
                        break

        # Sort issues strictly by line and column
        issues.sort(key=lambda x: (x.line, x.column))
        return issues


# ==============================================================================
# 3. Publication Academic Templates Library (Overleaf Parity)
# ==============================================================================

class LaTeXTemplateLibrary:
    """Pre-configured compile-ready academic templates matching Overleaf's standard catalog."""

    TEMPLATES: Dict[str, Dict[str, Any]] = {
        "article": {
            "id": "article",
            "name": "Standard Academic Article",
            "category": "Journal Article",
            "description": "Clean, single-column academic journal manuscript with abstract, math, and tables.",
            "code": (
                "\\documentclass[11pt,a4paper]{article}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage{amsmath,amsfonts,amssymb,mathtools}\n"
                "\\usepackage{graphicx}\n"
                "\\usepackage{hyperref}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{cite}\n"
                "\\usepackage[margin=1in]{geometry}\n"
                "\\usepackage{microtype}\n\n"
                "\\title{Empirical Analysis of Distributed Systems}\n"
                "\\author{A. Researcher \\and B. Scientist}\n"
                "\\date{\\today}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\begin{abstract}\n"
                "This paper presents a formal analysis and experimental evaluation of distributed coordination protocols.\n"
                "\\end{abstract}\n\n"
                "\\section{Introduction}\n"
                "\\label{sec:intro}\n"
                "Distributed consensus is a foundational challenge in modern computer science \\cite{lamport1998}.\n"
                "We formalize system state evolution in Equation~\\eqref{eq:state}:\n\n"
                "\\begin{equation}\n"
                "S_{t+1} = \\Phi(S_t, U_t) + W_t\n"
                "\\label{eq:state}\n"
                "\\end{equation}\n\n"
                "\\section{Methodology}\n"
                "\\label{sec:method}\n"
                "As detailed in Section~\\ref{sec:intro}, our architecture partitions tasks dynamically.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Performance Metrics Across Configurations}\n"
                "  \\label{tab:results}\n"
                "  \\begin{tabular}{l c c}\n"
                "    \\toprule\n"
                "    Configuration & Latency (ms) & Throughput (req/s) \\\\\n"
                "    \\midrule\n"
                "    Baseline & 124.5 & 4,500 \\\\\n"
                "    Optimized & 38.2 & 18,200 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Conclusion}\n"
                "\\label{sec:conclusion}\n"
                "We established performance bounds with significant throughput improvements.\n\n"
                "\\bibliographystyle{plain}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            )
        },
        "ieee": {
            "id": "ieee",
            "name": "IEEE Transactions / Conference",
            "category": "Conference / Journal",
            "description": "Standard two-column IEEEtran format for electrical engineering and computer science.",
            "code": (
                "\\documentclass[conference]{IEEEtran}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage{amsmath,amsfonts,amssymb}\n"
                "\\usepackage{graphicx}\n"
                "\\usepackage{cite}\n"
                "\\usepackage{booktabs}\n\n"
                "\\title{Scalable Architecture for Parallel Computing}\n"
                "\\author{\\IEEEauthorblockN{Primary Author}\n"
                "\\IEEEauthorblockA{Department of Computer Science\\\\\n"
                "University of Technology\\\\\n"
                "Email: author@example.edu}}\n\n"
                "\\begin{document}\n"
                "\\maketitle\n\n"
                "\\begin{abstract}\n"
                "Parallel processing requires robust synchronization primitives across distributed clusters.\n"
                "\\end{abstract}\n\n"
                "\\begin{IEEEkeywords}\n"
                "Parallel computing, distributed systems, scalability, optimization.\n"
                "\\end{IEEEkeywords}\n\n"
                "\\section{Introduction}\n"
                "\\label{sec:intro}\n"
                "Parallel computing architectures exhibit complex scaling characteristics \\cite{dean2008}.\n\n"
                "\\section{System Model}\n"
                "\\label{sec:model}\n"
                "We formalize throughput $T$ in Equation~\\eqref{eq:throughput}:\n"
                "\\begin{equation}\n"
                "T = \\sum_{i=1}^{N} \\frac{C_i}{\\tau_i}\n"
                "\\label{eq:throughput}\n"
                "\\end{equation}\n\n"
                "\\section{Evaluation}\n"
                "\\label{sec:eval}\n"
                "Table~\\ref{tab:eval} summarizes the benchmark results.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Scaling Performance}\n"
                "  \\label{tab:eval}\n"
                "  \\begin{tabular}{l c c}\n"
                "    \\toprule\n"
                "    Nodes & Speedup & Efficiency \\\\\n"
                "    \\midrule\n"
                "    16 & 14.8 & 92.5\\% \\\\\n"
                "    32 & 28.6 & 89.4\\% \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\section{Conclusion}\n"
                "\\label{sec:conclusion}\n"
                "The proposed framework achieves near-linear speedup.\n\n"
                "\\bibliographystyle{IEEEtran}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            )
        },
        "acm": {
            "id": "acm",
            "name": "ACM Conference Proceedings",
            "category": "Conference",
            "description": "Standard ACM SIGCONF format with author affiliation and bibliography.",
            "code": (
                "\\documentclass[sigconf]{acmart}\n"
                "\\usepackage{booktabs}\n\n"
                "\\title{High-Throughput Stream Processing on Edge Devices}\n"
                "\\author{Primary Author}\n"
                "\\affiliation{%\n"
                "  \\institution{Research Institute}\n"
                "  \\city{New York}\n"
                "  \\country{USA}\n"
                "}\n"
                "\\email{author@acm.org}\n\n"
                "\\begin{document}\n\n"
                "\\begin{abstract}\n"
                "Stream processing on edge hardware requires minimal memory footprint and real-time execution guarantees.\n"
                "\\end{abstract}\n\n"
                "\\maketitle\n\n"
                "\\section{Introduction}\n"
                "\\label{sec:intro}\n"
                "Edge devices frequently operate under tight resource bounds.\n\n"
                "\\section{Architecture}\n"
                "\\label{sec:arch}\n"
                "Our pipeline processes incoming events continuously:\n\n"
                "\\begin{equation}\n"
                "\\mathcal{L}(\\theta) = \\mathbb{E}_{x \\sim \\mathcal{D}} [ \\| f_\\theta(x) - y \\|^2 ]\n"
                "\\label{eq:loss}\n"
                "\\end{equation}\n\n"
                "\\section{Experimental Results}\n"
                "\\label{sec:results}\n"
                "System evaluation is shown in Table~\\ref{tab:acm}.\n\n"
                "\\begin{table}[htbp]\n"
                "  \\centering\n"
                "  \\caption{Latency Benchmarks}\n"
                "  \\label{tab:acm}\n"
                "  \\begin{tabular}{l c}\n"
                "    \\toprule\n"
                "    Platform & Latency (ms) \\\\\n"
                "    \\midrule\n"
                "    Edge A & 12.4 \\\\\n"
                "    Edge B & 8.9 \\\\\n"
                "    \\bottomrule\n"
                "  \\end{tabular}\n"
                "\\end{table}\n\n"
                "\\bibliographystyle{ACM-Reference-Format}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            )
        },
        "nature": {
            "id": "nature",
            "name": "Nature / Springer Scientific Report",
            "category": "Journal Article",
            "description": "Springer Nature sn-jnl article class for multidisciplinary physical and life sciences.",
            "code": (
                "\\documentclass[sn-standardnature]{sn-jnl}\n"
                "\\usepackage{graphicx}\n"
                "\\usepackage{amsmath,amssymb,amsfonts}\n"
                "\\usepackage{booktabs}\n\n"
                "\\begin{document}\n\n"
                "\\title[Scientific Breakthrough]{Observation of Quantum States in Nanoscale Systems}\n"
                "\\author*[1]{\\fnm{Jane} \\sur{Doe}}\\email{jane.doe@nature.org}\n"
                "\\affil[1]{\\orgname{Institute of Physics}, \\orgaddress{\\country{United Kingdom}}}\n\n"
                "\\abstract{Here we report the direct experimental observation of quantum coherence in nanoscale lattices.}\n\n"
                "\\keywords{Quantum physics, Nanotechnology, Coherence}\n\n"
                "\\maketitle\n\n"
                "\\section{Introduction}\n"
                "\\label{sec:nature_intro}\n"
                "Macroscopic quantum phenomena provide critical insights into fundamental physics.\n\n"
                "\\section{Results}\n"
                "\\label{sec:nature_results}\n"
                "The Hamiltonian of the coupled system is given by Equation~\\eqref{eq:hamiltonian}:\n\n"
                "\\begin{equation}\n"
                "\\hat{H} = \\hbar \\omega \\hat{a}^\\dagger \\hat{a} + \\frac{1}{2} \\hbar \\Omega \\hat{\\sigma}_z\n"
                "\\label{eq:hamiltonian}\n"
                "\\end{equation}\n\n"
                "\\section{Discussion}\n"
                "\\label{sec:nature_disc}\n"
                "These findings demonstrate sustained coherence at elevated temperatures.\n\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            )
        },
        "lncs": {
            "id": "lncs",
            "name": "Springer LNCS (Lecture Notes in Computer Science)",
            "category": "Conference",
            "description": "Official Springer llncs class for computer science proceedings and LNCS volumes.",
            "code": (
                "\\documentclass[runningheads]{llncs}\n"
                "\\usepackage{graphicx}\n"
                "\\usepackage{amsmath}\n"
                "\\usepackage{booktabs}\n\n"
                "\\begin{document}\n\n"
                "\\title{Robust Neural Representations for Complex Reasoning}\n"
                "\\titlerunning{Robust Neural Representations}\n\n"
                "\\author{Alice Smith\\inst{1} \\and Bob Jones\\inst{2}}\n"
                "\\authorrunning{A. Smith and B. Jones}\n"
                "\\institute{University of Computer Science, Berlin, Germany \\and Research Labs, Zurich, Switzerland}\n\n"
                "\\maketitle\n\n"
                "\\begin{abstract}\n"
                "We introduce a novel representation learning scheme for relational reasoning across heterogeneous knowledge graphs.\n"
                "\\keywords{Representation Learning \\and Knowledge Graphs \\and Neural Reasoning.}\n"
                "\\end{abstract}\n\n"
                "\\section{Introduction}\n"
                "\\label{sec:lncs_intro}\n"
                "Relational reasoning remains a central goal of artificial intelligence.\n\n"
                "\\section{Methodology}\n"
                "\\label{sec:lncs_method}\n"
                "Let $\\mathcal{G} = (\\mathcal{V}, \\mathcal{E})$ denote the knowledge graph.\n\n"
                "\\begin{equation}\n"
                "\\mathbf{h}_v^{(k+1)} = \\sigma \\left( \\sum_{u \\in \\mathcal{N}(v)} \\mathbf{W} \\mathbf{h}_u^{(k)} \\right)\n"
                "\\label{eq:gnn}\n"
                "\\end{equation}\n\n"
                "\\section{Conclusion}\n"
                "\\label{sec:lncs_concl}\n"
                "Our experiments show consistent gains across standard benchmarks.\n\n"
                "\\bibliographystyle{splncs04}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            )
        },
        "beamer": {
            "id": "beamer",
            "name": "Academic Presentation (Beamer Slides)",
            "category": "Presentation",
            "description": "Slide deck with Madrid theme, blocks, alert boxes, and mathematical formulations.",
            "code": (
                "\\documentclass{beamer}\n"
                "\\usetheme{Madrid}\n"
                "\\usecolortheme{default}\n"
                "\\usepackage{amsmath,amssymb}\n"
                "\\usepackage{booktabs}\n\n"
                "\\title[Conference Presentation]{Advances in Algorithmic Optimization}\n"
                "\\subtitle{Theory and Practice}\n"
                "\\author[Author Name]{Author Name}\n"
                "\\institute[University]{Department of Mathematics\\\\University}\n"
                "\\date{\\today}\n\n"
                "\\begin{document}\n\n"
                "\\begin{frame}\n"
                "  \\titlepage\n"
                "\\end{frame}\n\n"
                "\\begin{frame}{Overview}\n"
                "  \\tableofcontents\n"
                "\\end{frame}\n\n"
                "\\section{Introduction}\n"
                "\\begin{frame}{Research Motivation}\n"
                "  \\begin{itemize}\n"
                "    \\item Real-world optimization problems are high-dimensional.\n"
                "    \\item Traditional gradient methods suffer from local minima.\n"
                "    \\item We propose an accelerated stochastic method.\n"
                "  \\end{itemize}\n"
                "\\end{frame}\n\n"
                "\\section{Mathematical Formulation}\n"
                "\\begin{frame}{Formulation and Convergence}\n"
                "  \\begin{block}{Optimization Objective}\n"
                "    \\begin{equation}\n"
                "      \\min_{\\theta \\in \\mathbb{R}^d} f(\\theta) = \\frac{1}{N} \\sum_{i=1}^N \\ell_i(\\theta)\n"
                "      \\label{eq:opt}\n"
                "    \\end{equation}\n"
                "  \\end{block}\n"
                "  \\begin{alertblock}{Convergence Rate}\n"
                "    The proposed algorithm achieves $\\mathcal{O}(1/k^2)$ accelerated convergence.\n"
                "  \\end{alertblock}\n"
                "\\end{frame}\n\n"
                "\\section{Conclusions}\n"
                "\\begin{frame}{Summary and Next Steps}\n"
                "  \\begin{itemize}\n"
                "    \\item Established tight convergence bounds.\n"
                "    \\item Demonstrated $4\\times$ speedup on benchmark datasets.\n"
                "  \\end{itemize}\n"
                "\\end{frame}\n\n"
                "\\end{document}\n"
            )
        },
        "thesis": {
            "id": "thesis",
            "name": "PhD / Master Dissertation",
            "category": "Thesis",
            "description": "Multi-chapter dissertation template with frontmatter, table of contents, and chapters.",
            "code": (
                "\\documentclass[12pt,a4paper,oneside]{report}\n"
                "\\usepackage[utf8]{inputenc}\n"
                "\\usepackage{amsmath,amsfonts,amssymb}\n"
                "\\usepackage{graphicx}\n"
                "\\usepackage{hyperref}\n"
                "\\usepackage{booktabs}\n"
                "\\usepackage{cite}\n"
                "\\usepackage{setspace}\n"
                "\\usepackage[margin=1.2in]{geometry}\n\n"
                "\\onehalfspacing\n\n"
                "\\title{Theoretical Foundations and Practical Applications of Deep Learning}\n"
                "\\author{Doctoral Candidate}\n"
                "\\date{\\today}\n\n"
                "\\begin{document}\n\n"
                "\\maketitle\n\n"
                "\\begin{abstract}\n"
                "This dissertation investigates the theoretical generalization bounds and architectural paradigms of modern deep neural networks.\n"
                "\\end{abstract}\n\n"
                "\\tableofcontents\n\n"
                "\\chapter{Introduction}\n"
                "\\label{ch:intro}\n"
                "Machine learning has undergone transformative growth across sciences \\cite{lecun2015}.\n\n"
                "\\section{Research Objectives}\n"
                "\\label{sec:thesis_obj}\n"
                "The primary objective of this thesis is to formalize generalization dynamics.\n\n"
                "\\chapter{Mathematical Framework}\n"
                "\\label{ch:framework}\n"
                "We formalize network weights $W$ and empirical risk $R_n(f)$:\n\n"
                "\\begin{equation}\n"
                "R_n(f) = \\frac{1}{n} \\sum_{i=1}^n \\ell(f(x_i), y_i)\n"
                "\\label{eq:risk}\n"
                "\\end{equation}\n\n"
                "\\chapter{Conclusion and Future Work}\n"
                "\\label{ch:concl}\n"
                "We have proved generalization bounds under overparameterized regimes.\n\n"
                "\\bibliographystyle{plain}\n"
                "\\bibliography{references}\n"
                "\\end{document}\n"
            )
        }
    }

    @classmethod
    def get_templates(cls) -> List[Dict[str, Any]]:
        """Return the 7 core built-in Overleaf LaTeX templates (backwards-compatible contract)."""
        return list(cls.TEMPLATES.values())

    @classmethod
    def get_all_templates(cls) -> List[Dict[str, Any]]:
        """Return all 7 built-in LaTeX templates plus every unified TemplateLibrary LaTeX template."""
        combined: List[Dict[str, Any]] = list(cls.TEMPLATES.values())
        seen_ids: Set[str] = set(cls.TEMPLATES.keys())
        for dt in TemplateLibrary.get_all_templates():
            if dt.id in seen_ids:
                continue
            seen_ids.add(dt.id)
            combined.append({
                "id": dt.id,
                "name": dt.name,
                "category": dt.category,
                "subcategory": dt.subcategory,
                "description": dt.description,
                "tags": list(dt.tags),
                "code": dt.latex,
            })
        return combined

    @classmethod
    def get_template(cls, template_id: str) -> Optional[Dict[str, Any]]:
        """Look up a LaTeX template by ID across both core Overleaf templates and TemplateLibrary."""
        if not template_id:
            return None
        direct = cls.TEMPLATES.get(template_id)
        if direct is not None:
            return direct
        dt = TemplateLibrary.get_template(template_id)
        if dt is None:
            return None
        return {
            "id": dt.id,
            "name": dt.name,
            "category": dt.category,
            "subcategory": dt.subcategory,
            "description": dt.description,
            "tags": list(dt.tags),
            "code": dt.latex,
        }

    @classmethod
    def get_template_by_id(cls, template_id: str) -> Optional[Dict[str, Any]]:
        return cls.get_template(template_id)


# ==============================================================================
# 4. Local Offline TeX Engine Detection & Compilation
# ==============================================================================

@dataclass
class CompileResult:
    success: bool
    engine: str
    pdf_path: Optional[str]
    log: str
    errors: List[DiagnosticIssue] = field(default_factory=list)
    duration: float = 0.0
    synctex_path: Optional[str] = None


class OfflinePDFCompiler:
    """Coordinates local offline LaTeX compilers (pdflatex, xelatex, lualatex, tectonic)."""

    # Aligned with multiwriter.compiler priority: native LaTeX family before Tectonic
    SUPPORTED_ENGINES = ["pdflatex", "xelatex", "lualatex", "tectonic"]
    _STAGE_EXTS = frozenset({
        ".tex", ".bib", ".cls", ".sty", ".bst", ".def", ".cfg", ".ist",
        ".png", ".jpg", ".jpeg", ".pdf", ".svg", ".eps", ".tif", ".tiff",
    })
    _STAGE_SKIP_DIRS = frozenset({
        ".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "node_modules",
        "exports", "snapshots", "backups",
    })

    @classmethod
    def resolve_engine_path(cls, engine: str) -> Optional[str]:
        """Resolve an offline TeX binary from bundled `tex_bundle/`, MiKTeX/TeX Live, or PATH."""
        eng = str(engine or "").strip().lower()
        if not eng or eng == "none":
            return None
        try:
            from ..export.dual_engine import discover_tex_engines

            discovered = discover_tex_engines()
            resolved = discovered.get(eng)
            if resolved and os.path.isfile(str(resolved)):
                return str(resolved)
        except Exception as exc:
            log_suppressed(_logger, f"discover_tex_engines lookup failed for {eng!r}", exc)
        return shutil.which(eng)

    @classmethod
    def _stage_project_dir_assets(cls, project_dir: str, work_dir: str, main_tex_name: str) -> None:
        """Stage project subfiles, figures, and bibliography assets into `work_dir` with realpath containment."""
        real_proj = os.path.realpath(os.path.abspath(project_dir))
        real_work = os.path.realpath(os.path.abspath(work_dir))
        if real_proj == real_work or not os.path.isdir(real_proj):
            return
        for dp, dnames, fnames in os.walk(real_proj, followlinks=False):
            pruned = []
            for d in sorted(dnames):
                if d.startswith(".") or d in cls._STAGE_SKIP_DIRS:
                    continue
                cand_d = os.path.join(dp, d)
                if os.path.islink(cand_d):
                    continue
                try:
                    if os.path.commonpath([real_proj, os.path.realpath(cand_d)]) != real_proj:
                        continue
                except ValueError:
                    continue
                if os.path.realpath(cand_d) == real_work:
                    continue
                pruned.append(d)
            dnames[:] = pruned
            for fn in sorted(fnames):
                if fn.startswith("."):
                    continue
                if os.path.splitext(fn)[1].lower() not in cls._STAGE_EXTS:
                    continue
                src_p = os.path.join(dp, fn)
                if os.path.islink(src_p):
                    continue
                try:
                    if os.path.commonpath([real_proj, os.path.realpath(src_p)]) != real_proj:
                        continue
                except ValueError:
                    continue
                rel = os.path.relpath(src_p, real_proj)
                if rel == main_tex_name:
                    continue
                dst_p = os.path.join(real_work, rel)
                os.makedirs(os.path.dirname(dst_p), exist_ok=True)
                try:
                    shutil.copy2(src_p, dst_p)
                except OSError as exc:
                    log_suppressed(_logger, f"Failed staging LaTeX project asset {rel!r}", exc)

    @classmethod
    def detect_available_engines(cls) -> List[str]:
        available = []
        for eng in cls.SUPPORTED_ENGINES:
            if cls.resolve_engine_path(eng) is not None:
                available.append(eng)
        return available

    @classmethod
    def parse_tex_log(cls, log_text: str) -> List[DiagnosticIssue]:
        issues = []
        lines = log_text.splitlines()
        for i, line in enumerate(lines):
            if line.startswith("!"):
                msg = line[1:].strip()
                line_no = 1
                for j in range(i + 1, min(i + 5, len(lines))):
                    m_l = re.match(r'l\.(\d+)', lines[j].strip())
                    if m_l:
                        line_no = int(m_l.group(1))
                        break
                issues.append(DiagnosticIssue(
                    line=line_no,
                    column=1,
                    severity="error",
                    message=f"TeX Compiler Error: {msg}",
                    rule="compiler_error",
                    suggestion="Check syntax or missing packages in preamble."
                ))
            elif "LaTeX Warning:" in line:
                m_warn = re.search(r'LaTeX Warning:\s*(.+?)(?:on input line (\d+))?\.?$', line)
                line_no = int(m_warn.group(2)) if m_warn and m_warn.group(2) else 1
                msg = m_warn.group(1).strip() if m_warn else line.strip()
                issues.append(DiagnosticIssue(
                    line=line_no,
                    column=1,
                    severity="warning",
                    message=f"Compiler Warning: {msg}",
                    rule="compiler_warning",
                    suggestion=None
                ))
        return issues

    @classmethod
    def compile(
        cls,
        latex_text: str,
        engine: Optional[str] = None,
        output_dir: Optional[str] = None,
        job_name: str = "manuscript",
        project_dir: Optional[str] = None,
        timeout: int = 120,
        air_gapped: Optional[bool] = None,
    ) -> CompileResult:
        start_time = time.time()
        available = cls.detect_available_engines()
        engine_map = {
            "pdflatex": "pdflatex",
            "xelatex": "xelatex",
            "lualatex": "lualatex",
            "tectonic": "tectonic",
            "none": "none",
        }
        requested = engine_map.get(engine.strip().lower(), engine.strip().lower()) if engine else None
        target_engine = requested or (available[0] if available else "none")

        if target_engine == "none" or target_engine not in available:
            diag_issues = LaTeXDiagnosticsEngine.diagnose(latex_text)
            return CompileResult(
                success=False,
                engine="none",
                pdf_path=None,
                log=(
                    "Local TeX distribution (pdflatex, xelatex, tectonic) not detected on PATH.\n"
                    "Multi-Writer's offline KaTeX HTML preview renderer is running with full math, table, and figure visualization.\n"
                    "To compile native PDFs locally, install TeX Live (sudo apt install texlive-full) or MiKTeX or Tectonic."
                ),
                errors=diag_issues,
                duration=time.time() - start_time
            )

        # Sanitize job_name to prevent path traversal or leading-dash flag injection
        safe_job = re.sub(r'[^a-zA-Z0-9._\-]', '_', os.path.basename(job_name or "manuscript")).lstrip(".-") or "manuscript"

        created_tmp = output_dir is None
        work_dir = output_dir or tempfile.mkdtemp(prefix="multiwriter_tex_")
        os.makedirs(work_dir, exist_ok=True)
        tex_filename = f"{safe_job}.tex"
        tex_path = os.path.join(work_dir, tex_filename)
        pdf_path = os.path.join(work_dir, f"{safe_job}.pdf")
        log_path = os.path.join(work_dir, f"{safe_job}.log")

        if project_dir and os.path.isdir(project_dir):
            cls._stage_project_dir_assets(project_dir, work_dir, tex_filename)

        with open(tex_path, "w", encoding="utf-8") as f:
            f.write(latex_text)

        # Enforce paranoid TeX file-access boundaries so untrusted .tex inputs cannot escape work_dir
        env = os.environ.copy()
        env["openin_any"] = "p"
        env["openout_any"] = "p"

        eff_air_gapped = (
            StrictAirGapPolicy.is_enabled() or os.environ.get("MULTIWRITER_AIR_GAPPED", "").strip() == "1"
            if air_gapped is None
            else bool(air_gapped)
        )
        eff_timeout = max(10, int(timeout))

        resolved_bin = cls.resolve_engine_path(target_engine)
        # Preserve bare executable name when on PATH (backward-compatible CLI invocation),
        # and use the absolute path for rootless bundled `tex_bundle/` or non-PATH MiKTeX/TeX Live binaries.
        if resolved_bin and (shutil.which(target_engine) != resolved_bin):
            engine_bin = resolved_bin
        else:
            engine_bin = target_engine
        if target_engine == "tectonic":
            cmd = [engine_bin]
            if eff_air_gapped:
                cmd.append("--only-cached")
            cmd.extend(["--synctex", "--outdir", ".", "--", tex_filename])
        else:
            cmd = [
                engine_bin,
                "-no-shell-escape",
                "-synctex=1",
                "-interaction=nonstopmode",
                "-halt-on-error",
                "-output-directory=.",
                "--",
                tex_filename,
            ]

        try:
            res = subprocess.run(cmd, cwd=work_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=eff_timeout, text=True)
            pass1_failed = isinstance(getattr(res, "returncode", 0), int) and res.returncode != 0

            # Native LaTeX engines require a bibliography pass (if cited) + 2nd pass so \ref/\cite resolve
            if target_engine != "tectonic" and not pass1_failed:
                ran_bib = False
                bcf_path = os.path.join(work_dir, f"{safe_job}.bcf")
                aux_path = os.path.join(work_dir, f"{safe_job}.aux")
                if os.path.isfile(bcf_path):
                    biber_bin = shutil.which("biber")
                    if biber_bin:
                        subprocess.run([biber_bin, "--", safe_job], cwd=work_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=eff_timeout, text=True)
                        ran_bib = True
                elif os.path.isfile(aux_path):
                    try:
                        with open(aux_path, "r", encoding="utf-8", errors="ignore") as afh:
                            aux_txt = afh.read()
                        if r"\citation{" in aux_txt and r"\bibdata{" in aux_txt:
                            bibtex_bin = shutil.which("bibtex")
                            if bibtex_bin:
                                subprocess.run([bibtex_bin, safe_job], cwd=work_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=eff_timeout, text=True)
                                ran_bib = True
                    except OSError as exc:
                        log_suppressed(_logger, f"Failed inspecting .aux file {aux_path!r} for bibtex pass", exc)

                extra_passes = 2 if ran_bib else 1
                for _ in range(extra_passes):
                    res = subprocess.run(cmd, cwd=work_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=eff_timeout, text=True)

            log_content = res.stdout or ""
            if os.path.exists(log_path):
                with open(log_path, "r", encoding="utf-8", errors="replace") as f_log:
                    log_content = f_log.read()

            success = os.path.exists(pdf_path) and os.path.getsize(pdf_path) > 0
            synctex_gz = os.path.join(work_dir, f"{safe_job}.synctex.gz")
            synctex_raw = os.path.join(work_dir, f"{safe_job}.synctex")
            synctex_found = (
                synctex_gz if os.path.isfile(synctex_gz)
                else (synctex_raw if os.path.isfile(synctex_raw) else None)
            )
            errors = cls.parse_tex_log(log_content)
            if not success and created_tmp:
                shutil.rmtree(work_dir, ignore_errors=True)
            return CompileResult(
                success=success,
                engine=target_engine,
                pdf_path=pdf_path if success else None,
                log=log_content,
                errors=errors,
                duration=time.time() - start_time,
                synctex_path=synctex_found if success else None,
            )
        except Exception as e:
            if created_tmp:
                shutil.rmtree(work_dir, ignore_errors=True)
            return CompileResult(
                success=False,
                engine=target_engine,
                pdf_path=None,
                log=f"Compilation execution failed: {e}",
                errors=[DiagnosticIssue(line=1, column=1, severity="error", message=str(e), rule="exec_error")],
                duration=time.time() - start_time
            )


# ==============================================================================
# 5. Preamble & Document Wrappers
# ==============================================================================

class LaTeXPreambleManager:
    """Manages LaTeX document preambles, libraries, and class configurations."""

    STANDARD_PACKAGES = [
        "utf8 inputenc",
        "amsmath,amsfonts,amssymb,mathtools",
        "graphicx",
        "hyperref",
        "booktabs",
        "cite",
        "xcolor",
        "geometry",
        "float",
        "caption",
        "subcaption",
        "array",
        "tabularx",
        "listings",
        "tikz",
        "microtype",
        "enumitem",
        "setspace",
    ]

    DOCUMENT_CLASSES = ["article", "report", "book", "letter", "beamer"]

    @classmethod
    def get_default_preamble(cls, title: str = "Manuscript", author: str = "Author",
                             doc_class: str = "article", font_size: str = "11pt",
                             paper: str = "a4paper", margins: str = "1in",
                             line_spacing: str = "singlespacing") -> str:
        lines = [
            f"\\documentclass[{font_size},{paper}]{{{doc_class}}}",
            "\\usepackage[utf8]{inputenc}",
            "\\usepackage{amsmath,amsfonts,amssymb,mathtools}",
            "\\usepackage{graphicx}",
            "\\usepackage{booktabs}",
            "\\usepackage{cite}",
            "\\usepackage{xcolor}",
            f"\\usepackage[margin={margins}]{{geometry}}",
            "\\usepackage{float}",
            "\\usepackage{caption}",
            "\\usepackage{subcaption}",
            "\\usepackage{array}",
            "\\usepackage{tabularx}",
            "\\usepackage{listings}",
            "\\usepackage{tikz}",
            "\\usepackage{microtype}",
            "\\usepackage{enumitem}",
            "\\usepackage{setspace}",
            "\\usepackage{hyperref}",
            f"\\{line_spacing}",
            "",
            f"\\title{{{title}}}",
            f"\\author{{{author}}}",
            "\\date{\\today}",
            "",
            "\\begin{document}",
            "\\maketitle",
            ""
        ]
        return "\n".join(lines)

    @classmethod
    def wrap_body(cls, body_content: str, title: str = "Manuscript", author: str = "Author",
                  doc_class: str = "article", font_size: str = "11pt", paper: str = "a4paper",
                  margins: str = "1in", bib_file: Optional[str] = "references.bib",
                  line_spacing: str = "singlespacing") -> str:
        """Wraps document body into a complete compile-ready Overleaf document."""
        preamble = cls.get_default_preamble(title=title, author=author, doc_class=doc_class,
                                            font_size=font_size, paper=paper, margins=margins,
                                            line_spacing=line_spacing)
        lines = [preamble, body_content.strip()]
        if bib_file:
            bib_stem = os.path.splitext(bib_file)[0]
            lines.extend([
                "",
                "\\bibliographystyle{plain}",
                f"\\bibliography{{{bib_stem}}}"
            ])
        lines.append("\n\\end{document}\n")
        return "\n".join(lines)

    @classmethod
    def extract_body(cls, full_tex: str) -> str:
        """Extracts document body text between \\begin{document} and \\end{document}."""
        m = re.search(r'\\begin\{document\}(.*?)\\end\{document\}', full_tex, flags=re.DOTALL)
        if m:
            body = m.group(1)
            body = re.sub(r'\\maketitle\s*', '', body)
            body = re.sub(r'\\bibliographystyle\{[^}]+\}\s*', '', body)
            body = re.sub(r'\\bibliography\{[^}]+\}\s*', '', body)
            return body.strip()
        return full_tex.strip()

    @classmethod
    def update_preamble(cls, full_tex: str, title: Optional[str] = None,
                        author: Optional[str] = None, doc_class: Optional[str] = None) -> str:
        """Updates document title, author, or class in existing LaTeX content."""
        tex = full_tex
        if title:
            if re.search(r'\\title\{[^}]*\}', tex):
                tex = re.sub(r'\\title\{[^}]*\}', lambda m: f"\\title{{{title}}}", tex, count=1)
            else:
                tex = f"\\title{{{title}}}\n" + tex
        if author:
            if re.search(r'\\author\{[^}]*\}', tex):
                tex = re.sub(r'\\author\{[^}]*\}', lambda m: f"\\author{{{author}}}", tex, count=1)
            else:
                tex = f"\\author{{{author}}}\n" + tex
        if doc_class:
            tex = re.sub(
                r'\\documentclass(\[[^\]]*\])?\{[^}]+\}',
                lambda m: f"\\documentclass{m.group(1) or ''}{{{doc_class}}}",
                tex, count=1
            )
        return tex


# ==============================================================================
# 6. Publication Table Creator and Corrector
# ==============================================================================

class TableCorrectionEngine:
    """Engine for creating, correcting, and normalizing publication-grade LaTeX tables."""

    @staticmethod
    def _extract_balanced(s: str, start: int, open_c: str = "{", close_c: str = "}") -> Tuple[Optional[str], int]:
        if start < 0 or start >= len(s) or s[start] != open_c:
            return None, start
        depth = 0
        i = start
        n = len(s)
        while i < n:
            ch = s[i]
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == open_c:
                depth += 1
            elif ch == close_c:
                depth -= 1
                if depth == 0:
                    return s[start + 1 : i], i + 1
            i += 1
        return None, start

    @classmethod
    def _count_colspec_cols(cls, col_spec: str) -> int:
        """Accurately count logical columns in a LaTeX tabular/tabularx/longtable column spec."""
        if not col_spec:
            return 0
        s = col_spec
        count = 0
        i = 0
        n = len(s)
        while i < n:
            ch = s[i]
            if ch.isspace() or ch in "|!:":
                i += 1
                continue
            if ch in (">", "<", "@"):
                i += 1
                while i < n and s[i].isspace():
                    i += 1
                if i < n and s[i] == "{":
                    _, i = cls._extract_balanced(s, i)
                continue
            if ch == "*":
                i += 1
                while i < n and s[i].isspace():
                    i += 1
                rep_s, i = cls._extract_balanced(s, i)
                while i < n and s[i].isspace():
                    i += 1
                sub_s, i = cls._extract_balanced(s, i)
                if rep_s and rep_s.strip().isdigit() and sub_s is not None:
                    count += int(rep_s.strip()) * cls._count_colspec_cols(sub_s)
                continue
            if ch in ("p", "m", "b"):
                count += 1
                i += 1
                while i < n and s[i].isspace():
                    i += 1
                if i < n and s[i] == "{":
                    _, i = cls._extract_balanced(s, i)
                continue
            if ch in ("l", "c", "r", "X", "S", "L", "C", "R"):
                count += 1
                i += 1
                while i < n and s[i].isspace():
                    i += 1
                if i < n and s[i] == "[":
                    _, i = cls._extract_balanced(s, i, "[", "]")
                continue
            i += 1
        return count

    @classmethod
    def _split_rows_top_level(cls, body: str) -> List[str]:
        """Split table rows on `\\\\` strictly at brace depth 0 (preserving `\\makecell{a \\\\ b}`)."""
        rows: List[str] = []
        buf: List[str] = []
        depth = 0
        i = 0
        n = len(body)
        while i < n:
            ch = body[i]
            if ch == "\\" and i + 1 < n and body[i + 1] in ("{", "}"):
                buf.append(body[i : i + 2])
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
            if ch == "\\" and i + 1 < n and body[i + 1] == "\\" and depth == 0:
                rows.append("".join(buf).strip())
                buf = []
                i += 2
                if i < n and body[i] == "*":
                    i += 1
                while i < n and body[i].isspace():
                    i += 1
                if i < n and body[i] == "[":
                    _, next_i = cls._extract_balanced(body, i, "[", "]")
                    i = next_i if next_i > i else i + 1
                continue
            buf.append(ch)
            i += 1
        tail = "".join(buf).strip()
        if tail:
            rows.append(tail)
        return [r for r in rows if r]

    @staticmethod
    def _split_cells_top_level(row: str) -> List[str]:
        """Split a table row on unescaped `&` strictly at brace depth 0 (never splitting `\\&`)."""
        cells: List[str] = []
        buf: List[str] = []
        depth = 0
        i = 0
        n = len(row)
        while i < n:
            ch = row[i]
            if ch == "\\" and i + 1 < n and row[i + 1] in ("&", "{", "}"):
                buf.append(row[i : i + 2])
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
            if ch == "&" and depth == 0:
                cells.append("".join(buf).strip())
                buf = []
                i += 1
                continue
            buf.append(ch)
            i += 1
        cells.append("".join(buf).strip())
        return cells

    @staticmethod
    def _row_effective_width(cells: List[str]) -> int:
        """Compute logical column count of a row accounting for `\\multicolumn{N}{...}{...}` spans."""
        width = 0
        for cell in cells:
            m = re.search(r"\\multicolumn\s*\{\s*(\d+)\s*\}", cell)
            if m:
                width += max(1, int(m.group(1)))
            else:
                width += 1
        return width

    @classmethod
    def correct_table(cls, raw_latex: str, use_booktabs: bool = True,
                      caption: Optional[str] = None, label: Optional[str] = None) -> str:
        text = raw_latex.strip()

        m_cap = re.search(r'\\caption(?:\[[^\]]*\])?\{', text)
        if m_cap and not caption:
            cap_in, _ = cls._extract_balanced(text, m_cap.end() - 1)
            if cap_in is not None:
                caption = cap_in
        m_lbl = re.search(r'\\label\{([^}]+)\}', text)
        if m_lbl and not label:
            label = m_lbl.group(1)

        tab_env = "tabular"
        width_arg = ""
        col_spec = ""
        tab_body = text

        m_tab = re.search(
            r'\\begin\{(tabularx|tabular\*|tabular|longtable|xltabular)\}',
            text,
        )
        if m_tab:
            tab_env = m_tab.group(1)
            end_tag = f"\\end{{{tab_env}}}"
            end_idx = text.rfind(end_tag)
            inner = text[m_tab.end() : end_idx if end_idx != -1 else len(text)]
            pos = 0
            n_in = len(inner)
            while pos < n_in and inner[pos].isspace():
                pos += 1
            if pos < n_in and inner[pos] == "[":
                _, pos = cls._extract_balanced(inner, pos, "[", "]")
                while pos < n_in and inner[pos].isspace():
                    pos += 1
            if tab_env in ("tabularx", "xltabular", "tabular*"):
                w_val, pos = cls._extract_balanced(inner, pos)
                width_arg = f"{{{w_val}}}" if w_val is not None else r"{\textwidth}"
                while pos < n_in and inner[pos].isspace():
                    pos += 1
            cs_val, pos = cls._extract_balanced(inner, pos)
            if cs_val is not None:
                col_spec = cs_val.strip()
            tab_body = inner[pos:].strip()

        # Strip \caption / \label lines inside longtable/xltabular body and booktabs/hline rules
        cleaned_body = re.sub(r'\\(toprule|midrule|bottomrule|hline)(?![a-zA-Z])\s*', '', tab_body)
        raw_rows = cls._split_rows_top_level(cleaned_body)
        if not raw_rows:
            return raw_latex

        rule_only_re = re.compile(
            r'^(?:\s*\\(?:cmidrule(?:\([^)]*\))?\{[^}]*\}|cline\{[^}]*\}|addlinespace(?:\[[^\]]*\])?))+\s*$'
        )
        leading_rule_re = re.compile(
            r'^((?:\s*\\(?:cmidrule(?:\([^)]*\))?\{[^}]*\}|cline\{[^}]*\}|addlinespace(?:\[[^\]]*\])?))+)\s*'
        )

        # Each entry is ("rule", rule_str) or ("row", cells_list)
        structured_rows: List[Tuple[str, Any]] = []
        max_cols = 1
        for r in raw_rows:
            if r"\caption" in r and tab_env in ("longtable", "xltabular"):
                continue
            if rule_only_re.match(r):
                structured_rows.append(("rule", r.strip()))
                continue
            m_lead = leading_rule_re.match(r)
            row_body = r
            if m_lead:
                structured_rows.append(("rule", m_lead.group(1).strip()))
                row_body = r[m_lead.end():].strip()
                if not row_body:
                    continue
            cells = cls._split_cells_top_level(row_body)
            eff_w = cls._row_effective_width(cells)
            max_cols = max(max_cols, eff_w)
            structured_rows.append(("row", cells))

        if not any(kind == "row" for kind, _ in structured_rows):
            return raw_latex

        # Pad ONLY rows whose effective width (respecting \multicolumn) is below max_cols
        formatted_entries: List[Tuple[str, str]] = []
        for kind, payload in structured_rows:
            if kind == "rule":
                formatted_entries.append(("rule", payload))
            else:
                cells = list(payload)
                missing = max_cols - cls._row_effective_width(cells)
                if missing > 0:
                    cells.extend([""] * missing)
                formatted_entries.append(("row", " & ".join(cells) + " \\\\"))

        if not col_spec or cls._count_colspec_cols(col_spec) != max_cols:
            if tab_env in ("tabularx", "xltabular"):
                col_spec = " ".join(["l"] + ["X"] * max(0, max_cols - 1)) if max_cols > 1 else "X"
            else:
                col_spec = " ".join(["c"] * max_cols)

        is_long = tab_env in ("longtable", "xltabular")
        open_env = f"\\begin{{{tab_env}}}{width_arg}{{{col_spec}}}"
        close_env = f"\\end{{{tab_env}}}"

        lines: List[str] = []
        if is_long:
            lines.append(open_env)
            if caption:
                lbl_part = f" \\label{{{label}}}" if label else ""
                lines.append(f"  \\caption{{{caption}}}{lbl_part} \\\\")
            indent = "  "
        else:
            lines.extend([
                "\\begin{table}[htbp]",
                "  \\centering",
            ])
            if caption:
                lines.append(f"  \\caption{{{caption}}}")
            if label:
                lines.append(f"  \\label{{{label}}}")
            lines.append(f"  {open_env}")
            indent = "    "

        if use_booktabs:
            lines.append(f"{indent}\\toprule")
            emitted_midrule = False
            first_row_idx = next((idx for idx, (k, _) in enumerate(formatted_entries) if k == "row"), -1)
            for idx, (kind, line_str) in enumerate(formatted_entries):
                if kind == "rule":
                    lines.append(f"{indent}{line_str}")
                else:
                    lines.append(f"  {line_str}")
                    # Place \midrule after the header block without splitting a \multirow data row
                    if not emitted_midrule:
                        next_is_rule = (idx + 1 < len(formatted_entries) and formatted_entries[idx + 1][0] == "rule")
                        next_after_rule_is_multirow = (
                            next_is_rule
                            and idx + 2 < len(formatted_entries)
                            and r"\multirow" in formatted_entries[idx + 2][1]
                        )
                        if idx == first_row_idx and (not next_is_rule or next_after_rule_is_multirow):
                            if not next_is_rule:
                                lines.append(f"{indent}\\midrule")
                                emitted_midrule = True
                        elif idx > first_row_idx and not next_is_rule and r"\multirow" not in line_str:
                            lines.append(f"{indent}\\midrule")
                            emitted_midrule = True
            lines.append(f"{indent}\\bottomrule")
        else:
            lines.append(f"{indent}\\hline")
            for kind, line_str in formatted_entries:
                if kind == "rule":
                    lines.append(f"{indent}{line_str}")
                else:
                    lines.append(f"  {line_str}")
                    lines.append(f"{indent}\\hline")

        if is_long:
            lines.append(close_env)
        else:
            lines.append(f"  {close_env}")
            lines.append("\\end{table}")

        return "\n".join(lines)

    @classmethod
    def convert_markdown_table_to_latex(cls, md_table: str, use_booktabs: bool = True,
                                        caption: str = "Summary Table", label: str = "tab:summary") -> str:
        lines = [l.strip() for l in md_table.strip().split("\n") if l.strip()]
        if not lines:
            return ""

        header_cells = []
        alignments = []
        data_rows = []

        for i, line in enumerate(lines):
            if not line.startswith("|") and "|" not in line:
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]

            if i == 0:
                header_cells = cells
            elif i == 1 and all(set(c).issubset({"-", ":", " "}) for c in cells):
                for c in cells:
                    s = c.strip()
                    if s.startswith(":") and s.endswith(":"):
                        alignments.append("c")
                    elif s.endswith(":"):
                        alignments.append("r")
                    else:
                        alignments.append("l")
            else:
                data_rows.append(cells)

        num_cols = len(header_cells)
        if num_cols == 0 and data_rows:
            num_cols = len(data_rows[0])
            header_cells = [f"Col {j+1}" for j in range(num_cols)]

        if not alignments:
            alignments = ["l"] * num_cols
        while len(alignments) < num_cols:
            alignments.append("c")

        col_spec = " ".join(alignments[:num_cols])

        out = [
            "\\begin{table}[htbp]",
            "  \\centering",
            f"  \\caption{{{caption}}}",
            f"  \\label{{{label}}}",
            f"  \\begin{{tabular}}{{{col_spec}}}"
        ]

        if use_booktabs:
            out.append("    \\toprule")
            out.append(f"    {' & '.join(header_cells)} \\\\")
            out.append("    \\midrule")
            for row in data_rows:
                while len(row) < num_cols:
                    row.append("")
                out.append(f"    {' & '.join(row[:num_cols])} \\\\")
            out.append("    \\bottomrule")
        else:
            out.append("    \\hline")
            out.append(f"    {' & '.join(header_cells)} \\\\")
            out.append("    \\hline")
            for row in data_rows:
                while len(row) < num_cols:
                    row.append("")
                out.append(f"    {' & '.join(row[:num_cols])} \\\\")
            out.append("    \\hline")

        out.append("  \\end{tabular}")
        out.append("\\end{table}")

        return "\n".join(out)

    @classmethod
    def convert_csv_to_latex(cls, csv_text: str, delimiter: str = ",",
                             use_booktabs: bool = True, caption: str = "Data Table",
                             label: str = "tab:data") -> str:
        lines = [l.strip() for l in csv_text.strip().split("\n") if l.strip()]
        if not lines:
            return ""

        rows = []
        max_cols = 1
        for line in lines:
            cells = [c.strip().strip('"') for c in line.split(delimiter)]
            max_cols = max(max_cols, len(cells))
            rows.append(cells)

        header = rows[0]
        data = rows[1:] if len(rows) > 1 else []

        col_spec = " ".join(["l"] + ["c"] * (max_cols - 1))
        out = [
            "\\begin{table}[htbp]",
            "  \\centering",
            f"  \\caption{{{caption}}}",
            f"  \\label{{{label}}}",
            f"  \\begin{{tabular}}{{{col_spec}}}"
        ]

        if use_booktabs:
            out.append("    \\toprule")
            while len(header) < max_cols: header.append("")
            out.append(f"    {' & '.join(header[:max_cols])} \\\\")
            out.append("    \\midrule")
            for r in data:
                while len(r) < max_cols: r.append("")
                out.append(f"    {' & '.join(r[:max_cols])} \\\\")
            out.append("    \\bottomrule")
        else:
            out.append("    \\hline")
            while len(header) < max_cols: header.append("")
            out.append(f"    {' & '.join(header[:max_cols])} \\\\")
            out.append("    \\hline")
            for r in data:
                while len(r) < max_cols: r.append("")
                out.append(f"    {' & '.join(r[:max_cols])} \\\\")
            out.append("    \\hline")

        out.append("  \\end{tabular}")
        out.append("\\end{table}")

        return "\n".join(out)

    @classmethod
    def generate_blank_table(cls, rows: int = 3, cols: int = 3,
                             headers: Optional[List[str]] = None,
                             use_booktabs: bool = True,
                             caption: str = "Summary of Results",
                             label: str = "tab:results") -> str:
        if not headers:
            headers = [f"Header {i+1}" for i in range(cols)]
        while len(headers) < cols:
            headers.append(f"Header {len(headers)+1}")
        headers = headers[:cols]

        col_spec = " ".join(["c"] * cols)
        lines = [
            "\\begin{table}[htbp]",
            "  \\centering",
            f"  \\caption{{{caption}}}",
            f"  \\label{{{label}}}",
            f"  \\begin{{tabular}}{{{col_spec}}}"
        ]
        if use_booktabs:
            lines.append("    \\toprule")
            lines.append(f"    {' & '.join(headers)} \\\\")
            lines.append("    \\midrule")
            for r in range(rows):
                row_cells = [f"Data ({r+1},{c+1})" for c in range(cols)]
                lines.append(f"    {' & '.join(row_cells)} \\\\")
            lines.append("    \\bottomrule")
        else:
            lines.append("    \\hline")
            lines.append(f"    {' & '.join(headers)} \\\\")
            lines.append("    \\hline")
            for r in range(rows):
                row_cells = [f"Data ({r+1},{c+1})" for c in range(cols)]
                lines.append(f"    {' & '.join(row_cells)} \\\\")
            lines.append("    \\hline")
        lines.append("  \\end{tabular}")
        lines.append("\\end{table}")
        return "\n".join(lines)


# ==============================================================================
# 7. Figure & Subfigure Generator
# ==============================================================================

class FigureGenerator:
    """Generates standard Overleaf figures and subfigures with captions and labels."""

    @classmethod
    def generate_figure(cls, filepath: str, caption: str = "Figure description",
                        label: str = "fig:example", width: str = r"0.8\linewidth",
                        placement: str = "htbp", centering: bool = True) -> str:
        filename = os.path.basename(filepath)
        center_cmd = "  \\centering\n" if centering else ""
        return (
            f"\\begin{{figure}}[{placement}]\n"
            f"{center_cmd}"
            f"  \\includegraphics[width={width}]{{{filename}}}\n"
            f"  \\caption{{{caption}}}\n"
            f"  \\label{{{label}}}\n"
            f"\\end{{figure}}"
        )

    @classmethod
    def generate_subfigures(cls, subfigures: List[Dict[str, str]],
                            main_caption: str = "Composite Figure",
                            main_label: str = "fig:composite",
                            placement: str = "htbp") -> str:
        lines = [
            f"\\begin{{figure}}[{placement}]",
            "  \\centering"
        ]
        for sub in subfigures:
            w = sub.get("width", r"0.48\linewidth")
            fn = os.path.basename(sub.get("file", "image.png"))
            cap = sub.get("caption", "Subfigure")
            lbl = sub.get("label", "fig:sub")
            lines.extend([
                f"  \\begin{{subfigure}}{{{w}}}",
                "    \\centering",
                f"    \\includegraphics[width=\\linewidth]{{{fn}}}",
                f"    \\caption{{{cap}}}",
                f"    \\label{{{lbl}}}",
                "  \\end{subfigure}\\hfill"
            ])

        lines.extend([
            f"  \\caption{{{main_caption}}}",
            f"  \\label{{{main_label}}}",
            "\\end{figure}"
        ])
        return "\n".join(lines)


# ==============================================================================
# 7. Document Structure Tree, TeX Log Inspector, Wizards & Auto-Complete
# ==============================================================================

@dataclass
class LaTeXStructureItem:
    title: str
    level: int
    line: int
    item_type: str  # 'part', 'chapter', 'section', 'subsection', 'subsubsection', 'paragraph', 'figure', 'table', 'equation', 'label'


class LaTeXStructureParser:
    """Parses LaTeX text to extract document structure hierarchy and elements with line numbers."""

    LEVEL_MAP = {
        "part": 0,
        "chapter": 1,
        "section": 2,
        "subsection": 3,
        "subsubsection": 4,
        "paragraph": 5,
        "figure": 3,
        "table": 3,
        "equation": 3,
        "label": 4,
    }

    @classmethod
    def parse_structure(cls, text: str) -> List[LaTeXStructureItem]:
        items = []
        lines = text.split("\n")
        in_fig = False
        in_tbl = False
        fig_cap = ""
        tbl_cap = ""
        fig_start = 0
        tbl_start = 0

        for idx, line in enumerate(lines, 1):
            s = line.strip()

            if s.startswith("%"):
                continue

            # Headings
            m_sec = re.search(r'\\(part|chapter|section|subsection|subsubsection|paragraph)\*?\{([^}]+)\}', s)
            if m_sec:
                sec_type = m_sec.group(1)
                sec_title = m_sec.group(2).strip()
                lvl = cls.LEVEL_MAP.get(sec_type, 2)
                items.append(LaTeXStructureItem(title=sec_title, level=lvl, line=idx, item_type=sec_type))
                continue

            # Figure environment
            if r"\begin{figure}" in s:
                in_fig = True
                fig_start = idx
                fig_cap = ""
            elif in_fig:
                m_cap = re.search(r'\\caption\{([^}]+)\}', s)
                if m_cap:
                    fig_cap = m_cap.group(1).strip()
                if r"\end{figure}" in s:
                    items.append(LaTeXStructureItem(
                        title=f"Figure: {fig_cap or 'Untitled'}",
                        level=cls.LEVEL_MAP["figure"],
                        line=fig_start,
                        item_type="figure"
                    ))
                    in_fig = False

            # Table environment
            if r"\begin{table}" in s:
                in_tbl = True
                tbl_start = idx
                tbl_cap = ""
            elif in_tbl:
                m_cap = re.search(r'\\caption\{([^}]+)\}', s)
                if m_cap:
                    tbl_cap = m_cap.group(1).strip()
                if r"\end{table}" in s:
                    items.append(LaTeXStructureItem(
                        title=f"Table: {tbl_cap or 'Untitled'}",
                        level=cls.LEVEL_MAP["table"],
                        line=tbl_start,
                        item_type="table"
                    ))
                    in_tbl = False

            # Equations
            if r"\begin{equation}" in s or r"\begin{align}" in s:
                items.append(LaTeXStructureItem(title="Equation", level=cls.LEVEL_MAP["equation"], line=idx, item_type="equation"))

            # Standalone Labels
            m_lbl = re.search(r'\\label\{([^}]+)\}', s)
            if m_lbl and not in_fig and not in_tbl:
                items.append(LaTeXStructureItem(title=f"Label: {m_lbl.group(1)}", level=cls.LEVEL_MAP["label"], line=idx, item_type="label"))

        return items


class TeXLogInspector:
    """Parses raw TeX compiler logs into categorized Errors, Warnings, and Bad Boxes."""

    @classmethod
    def parse_log(cls, log_text: str) -> Dict[str, List[Dict[str, Any]]]:
        errors = []
        warnings = []
        bad_boxes = []

        lines = log_text.splitlines()
        for idx, line in enumerate(lines):
            # 1. Fatal Errors
            if line.startswith("!"):
                msg = line[1:].strip()
                line_no = None
                for next_l in lines[idx:idx+4]:
                    m_l = re.search(r'l\.(\d+)', next_l)
                    if m_l:
                        line_no = int(m_l.group(1))
                        break
                errors.append({"line": line_no, "message": msg, "raw": line})

            # 2. LaTeX Warnings
            elif "LaTeX Warning:" in line:
                msg = line.split("LaTeX Warning:", 1)[1].strip()
                m_l = re.search(r'line (\d+)', line)
                line_no = int(m_l.group(1)) if m_l else None
                warnings.append({"line": line_no, "message": msg, "raw": line})

            # 3. Bad Boxes (Overfull & Underfull)
            elif "Overfull \\hbox" in line or "Underfull \\hbox" in line or "Overfull \\vbox" in line or "Underfull \\vbox" in line:
                box_type = "Overfull \\hbox" if "Overfull \\hbox" in line else ("Underfull \\hbox" if "Underfull \\hbox" in line else "Bad Box")
                m_pt = re.search(r'\(([\d.]+)pt too wide\)', line)
                pt_val = float(m_pt.group(1)) if m_pt else 0.0
                m_lines = re.search(r'lines? (\d+)(?:--(\d+))?', line)
                line_no = int(m_lines.group(1)) if m_lines else None
                bad_boxes.append({
                    "type": box_type,
                    "line": line_no,
                    "pt_overflow": pt_val,
                    "message": line.strip()
                })

        return {
            "errors": errors,
            "warnings": warnings,
            "bad_boxes": bad_boxes,
        }


class LaTeXWizards:
    """Generates production-grade LaTeX snippets for matrices, tables, and Beamer slides."""

    @classmethod
    def generate_matrix(cls, rows: int = 3, cols: int = 3, style: str = "pmatrix",
                        entries: Optional[List[List[str]]] = None) -> str:
        row_lines = []
        for r in range(rows):
            row_vals = []
            for c in range(cols):
                val = entries[r][c] if entries and r < len(entries) and c < len(entries[r]) else f"a_{{{r+1},{c+1}}}"
                row_vals.append(val)
            row_lines.append("  " + " & ".join(row_vals) + r" \\")
        return f"\\begin{{{style}}}\n" + "\n".join(row_lines) + f"\n\\end{{{style}}}"

    @classmethod
    def generate_table(cls, rows: int = 3, cols: int = 3, alignments: Optional[List[str]] = None,
                       booktabs: bool = True, caption: str = "Experimental Results",
                       label: str = "tab:results") -> str:
        align_str = "".join(alignments) if alignments else "l" + "c" * (cols - 1)
        lines = [
            r"\begin{table}[htbp]",
            r"  \centering",
            f"  \\caption{{{caption}}}",
            f"  \\label{{{label}}}",
            f"  \\begin{{tabular}}{{{align_str}}}",
        ]
        if booktabs:
            lines.append(r"    \toprule")
            headers = [f"Header {c+1}" for c in range(cols)]
            lines.append("    " + " & ".join(headers) + r" \\")
            lines.append(r"    \midrule")
            for r in range(rows - 1):
                row_vals = [f"Data {r+1},{c+1}" for c in range(cols)]
                lines.append("    " + " & ".join(row_vals) + r" \\")
            lines.append(r"    \bottomrule")
        else:
            lines.append(r"    \hline")
            headers = [f"Header {c+1}" for c in range(cols)]
            lines.append("    " + " & ".join(headers) + r" \\ \hline")
            for r in range(rows - 1):
                row_vals = [f"Data {r+1},{c+1}" for c in range(cols)]
                lines.append("    " + " & ".join(row_vals) + r" \\ \hline")

        lines.extend([
            r"  \end{tabular}",
            r"\end{table}"
        ])
        return "\n".join(lines)

    @classmethod
    def generate_beamer_frame(cls, title: str = "Slide Title", subtitle: str = "",
                              bullets: Optional[List[str]] = None, pause: bool = True) -> str:
        bullets = bullets or ["Key discovery in the experiment", "Secondary observation", "Implications for theory"]
        lines = [
            f"\\begin{{frame}}{{{title}}}{{{subtitle}}}",
            r"  \begin{itemize}"
        ]
        pause_tag = r" \pause" if pause else ""
        for b in bullets:
            lines.append(f"    \\item {b}{pause_tag}")
        lines.extend([
            r"  \end{itemize}",
            r"\end{frame}"
        ])
        return "\n".join(lines)


class LaTeXAutoCompleteEngine:
    """Provides BibTeX citation keys and label completions."""

    @classmethod
    def extract_bib_keys(cls, bib_text: str) -> List[Dict[str, str]]:
        pattern = r'@([a-zA-Z]+)\s*\{\s*([^,]+),([^@]*?)(?=\n@|\Z)'
        matches = re.finditer(pattern, bib_text, re.DOTALL)
        results = []
        for m in matches:
            entry_type = m.group(1)
            key = m.group(2).strip()
            fields_block = m.group(3)
            title_m = re.search(r'title\s*=\s*[\{"]([^"\}]+)[\}"]', fields_block, re.IGNORECASE)
            author_m = re.search(r'author\s*=\s*[\{"]([^"\}]+)[\}"]', fields_block, re.IGNORECASE)
            year_m = re.search(r'year\s*=\s*[\{"]?(\d+)[\}"]?', fields_block, re.IGNORECASE)
            results.append({
                "key": key,
                "type": entry_type,
                "title": title_m.group(1).strip() if title_m else "",
                "author": author_m.group(1).strip() if author_m else "",
                "year": year_m.group(1).strip() if year_m else ""
            })
        return results

    @classmethod
    def extract_labels(cls, latex_text: str) -> List[str]:
        return list(set(re.findall(r'\\label\{([^}]+)\}', latex_text)))


# ==============================================================================
# 7b. Multi-File TeX Project Explorer, SyncTeX Parser & Embedded PDF Renderer
# ==============================================================================

_TEX_INCLUDE_DIRECTIVE_RE = re.compile(
    r"\\(input|include|subfile|addbibresource|bibliography)\*?(?:\s*\[[^\]]*\])?\s*\{([^}]+)\}"
)


def _normalize_tex_ref_target(raw_target: str, directive: str) -> str:
    """Normalize a TeX directive argument to its relative POSIX filename."""
    cleaned = str(raw_target or "").strip().strip('"').strip("'").replace("\\", "/")
    if not cleaned:
        return ""
    ext = os.path.splitext(cleaned)[1].lower()
    if directive in ("input", "include", "subfile"):
        if not ext:
            return f"{cleaned}.tex"
        return cleaned
    if directive in ("bibliography", "addbibresource"):
        if not ext:
            return f"{cleaned}.bib"
        return cleaned
    return cleaned


def _is_unsafe_raw_target(raw_target: str) -> bool:
    """Return True if a raw TeX target attempts absolute-path or drive-letter escape."""
    s = str(raw_target or "").strip().replace("\\", "/")
    if not s or "\x00" in s:
        return True
    if s.startswith("/") or s.startswith("~"):
        return True
    if re.match(r"^[A-Za-z]:", s):
        return True
    return False


def parse_tex_project_tree(
    root_tex_text: str,
    base_dir: str,
    *,
    root_filename: str = "main.tex",
    max_depth: int = 16,
) -> Dict[str, Any]:
    """
    Recursively discover multi-file LaTeX project dependencies (`\\input{...}`,
    `\\include{...}`, `\\subfile{...}`, `\\addbibresource{...}`, `\\bibliography{...}`)
    rooted at `base_dir`.

    Security & safety guarantees:
    - Enforces symlink-safe containment via `PathSecurity.safe_join` (rejects `../`
      path traversal, absolute paths, and symlink escapes into `blocked_paths`)
    - Detects and halts circular includes (`a.tex -> b.tex -> a.tex`) without recursion errors
    - Strips TeX `%` comments so commented-out directives are ignored
    """
    real_base = os.path.realpath(base_dir) if base_dir else os.getcwd()
    root_rel = str(root_filename or "main.tex").replace("\\", "/").lstrip("/")
    try:
        root_abs = PathSecurity.safe_join(real_base, root_rel)
    except SecurityError:
        root_rel = "main.tex"
        root_abs = os.path.join(real_base, root_rel)

    discovered_files: List[str] = [root_rel]
    discovered_set: Set[str] = {root_rel}
    cycles: List[str] = []
    blocked_paths: List[str] = []

    def _extract_directives(tex_content: str) -> List[Tuple[str, str]]:
        directives: List[Tuple[str, str]] = []
        for raw_line in (tex_content or "").splitlines():
            clean_line = LaTeXDiagnosticsEngine._strip_comments(raw_line)
            for m in _TEX_INCLUDE_DIRECTIVE_RE.finditer(clean_line):
                kind = m.group(1).lower()
                arg = m.group(2).strip()
                if not arg:
                    continue
                if kind == "bibliography":
                    for part in arg.split(","):
                        p = part.strip()
                        if p:
                            directives.append((kind, p))
                else:
                    directives.append((kind, arg))
        return directives

    def _walk(
        tex_content: str,
        current_rel: str,
        active_stack: Set[str],
        depth: int,
    ) -> List[Dict[str, Any]]:
        if depth >= max_depth:
            return []
        children: List[Dict[str, Any]] = []
        for directive, raw_arg in _extract_directives(tex_content):
            if _is_unsafe_raw_target(raw_arg):
                if raw_arg not in blocked_paths:
                    blocked_paths.append(raw_arg)
                continue

            norm_rel = _normalize_tex_ref_target(raw_arg, directive)
            if not norm_rel:
                continue

            # Resolve safely within real_base (first relative to base_dir; also fallback relative to current file dir)
            candidate_paths = [norm_rel]
            cur_dir = os.path.dirname(current_rel)
            if cur_dir and not norm_rel.startswith(cur_dir + "/"):
                candidate_paths.append(f"{cur_dir}/{norm_rel}")

            resolved_abs: Optional[str] = None
            resolved_rel: Optional[str] = None
            traversal_blocked = False

            for cand in candidate_paths:
                try:
                    safe_abs = PathSecurity.safe_join(real_base, cand)
                except SecurityError:
                    traversal_blocked = True
                    continue
                if resolved_abs is None:
                    resolved_abs = safe_abs
                    resolved_rel = os.path.relpath(safe_abs, real_base).replace("\\", "/")
                if os.path.isfile(safe_abs):
                    resolved_abs = safe_abs
                    resolved_rel = os.path.relpath(safe_abs, real_base).replace("\\", "/")
                    break

            if resolved_abs is None or resolved_rel is None:
                if traversal_blocked and raw_arg not in blocked_paths:
                    blocked_paths.append(raw_arg)
                continue

            node_kind = "bibliography" if directive in ("bibliography", "addbibresource") else directive
            exists = os.path.isfile(resolved_abs)

            if resolved_abs in active_stack:
                cycle_edge = f"{current_rel} -> {resolved_rel}"
                if cycle_edge not in cycles:
                    cycles.append(cycle_edge)
                children.append(
                    {
                        "name": os.path.basename(resolved_rel),
                        "rel_path": resolved_rel,
                        "abs_path": resolved_abs,
                        "kind": node_kind,
                        "exists": exists,
                        "cycle": True,
                        "children": [],
                    }
                )
                continue

            if resolved_rel not in discovered_set:
                discovered_set.add(resolved_rel)
                discovered_files.append(resolved_rel)

            sub_children: List[Dict[str, Any]] = []
            if node_kind != "bibliography" and exists:
                try:
                    with open(resolved_abs, "r", encoding="utf-8", errors="replace") as fh:
                        sub_text = fh.read()
                    next_stack = set(active_stack)
                    next_stack.add(resolved_abs)
                    sub_children = _walk(sub_text, resolved_rel, next_stack, depth + 1)
                except OSError:
                    sub_children = []

            children.append(
                {
                    "name": os.path.basename(resolved_rel),
                    "rel_path": resolved_rel,
                    "abs_path": resolved_abs,
                    "kind": node_kind,
                    "exists": exists,
                    "cycle": False,
                    "children": sub_children,
                }
            )
        return children

    root_children = _walk(root_tex_text or "", root_rel, {root_abs}, 0)
    return {
        "name": os.path.basename(root_rel),
        "rel_path": root_rel,
        "abs_path": root_abs,
        "kind": "root",
        "exists": os.path.isfile(root_abs),
        "cycle": False,
        "children": root_children,
        "files": discovered_files,
        "cycles": cycles,
        "blocked_paths": blocked_paths,
    }


def flatten_tex_project_tree(tree: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Flatten a `parse_tex_project_tree()` result into a unique display-ordered file list."""
    out: List[Dict[str, Any]] = []
    seen: Set[str] = set()

    def _visit(node: Dict[str, Any], depth: int) -> None:
        rel = node.get("rel_path", "")
        if rel and rel not in seen:
            seen.add(rel)
            out.append(
                {
                    "name": node.get("name", os.path.basename(rel)),
                    "rel_path": rel,
                    "abs_path": node.get("abs_path", ""),
                    "kind": node.get("kind", "input"),
                    "exists": bool(node.get("exists", False)),
                    "cycle": bool(node.get("cycle", False)),
                    "depth": depth,
                }
            )
        for ch in node.get("children", []):
            _visit(ch, depth + 1)

    if isinstance(tree, dict):
        _visit(tree, 0)
    return out


_SYNCTEX_INPUT_RE = re.compile(r"^Input:(\d+):(.+)$")
_SYNCTEX_PAGE_START_RE = re.compile(r"^\{(\d+)\s*$")
_SYNCTEX_PAGE_END_RE = re.compile(r"^\}(\d+)\s*$")
_SYNCTEX_RECORD_RE = re.compile(r"^[hvkgx\(\[\$](\d+),(\d+)(?:,\d+)?:")


def parse_synctex_mapping(synctex_path: str) -> Dict[str, Any]:
    """
    Parse a SyncTeX v1 file (`.synctex.gz` or uncompressed `.synctex`) using stdlib `gzip`
    and return bidirectional `(file, line) <-> page` lookup tables.
    """
    result: Dict[str, Any] = {
        "synctex_path": synctex_path,
        "inputs": {},
        "source_to_page": {},
        "page_to_sources": {},
        "pages": [],
    }
    if not synctex_path or not os.path.isfile(synctex_path):
        return result

    try:
        with open(synctex_path, "rb") as probe:
            magic = probe.read(2)
        is_gzip = (magic == b"\x1f\x8b") or synctex_path.lower().endswith(".gz")
        if is_gzip:
            with gzip.open(synctex_path, "rt", encoding="utf-8", errors="replace") as fh:
                lines = fh.readlines()
        else:
            with open(synctex_path, "r", encoding="utf-8", errors="replace") as fh:
                lines = fh.readlines()
    except (OSError, EOFError, gzip.BadGzipFile):
        return result

    inputs: Dict[int, str] = {}
    source_to_page: Dict[Tuple[str, int], int] = {}
    page_to_sources: Dict[int, List[Tuple[str, int]]] = {}
    page_seen_pairs: Dict[int, Set[Tuple[str, int]]] = {}
    pages_set: Set[int] = set()
    current_page: Optional[int] = None

    for raw in lines:
        line = raw.strip()
        if not line:
            continue

        m_in = _SYNCTEX_INPUT_RE.match(line)
        if m_in:
            tag = int(m_in.group(1))
            fpath = m_in.group(2).strip().replace("\\", "/")
            # Clean redundant `/./` segments emitted by TeX Live SyncTeX
            fpath = re.sub(r"/\./", "/", fpath)
            if fpath.startswith("./"):
                fpath = fpath[2:]
            inputs[tag] = fpath
            continue

        m_ps = _SYNCTEX_PAGE_START_RE.match(line)
        if m_ps:
            current_page = int(m_ps.group(1))
            pages_set.add(current_page)
            page_to_sources.setdefault(current_page, [])
            page_seen_pairs.setdefault(current_page, set())
            continue

        m_pe = _SYNCTEX_PAGE_END_RE.match(line)
        if m_pe:
            current_page = None
            continue

        if current_page is not None:
            m_rec = _SYNCTEX_RECORD_RE.match(line)
            if m_rec:
                tag = int(m_rec.group(1))
                line_no = int(m_rec.group(2))
                fpath = inputs.get(tag)
                if fpath and line_no > 0:
                    key = (fpath, line_no)
                    if key not in source_to_page:
                        source_to_page[key] = current_page
                    base_key = (os.path.basename(fpath), line_no)
                    if base_key not in source_to_page:
                        source_to_page[base_key] = current_page
                    if key not in page_seen_pairs[current_page]:
                        page_seen_pairs[current_page].add(key)
                        page_to_sources[current_page].append(key)

    result["inputs"] = inputs
    result["source_to_page"] = source_to_page
    result["page_to_sources"] = page_to_sources
    result["pages"] = sorted(pages_set)
    return result


def synctex_source_to_page(
    mapping: Dict[str, Any],
    filename: str,
    line_no: int,
) -> Optional[int]:
    """Resolve `(filename, line_no)` to a 1-based PDF page number using a SyncTeX mapping."""
    if not mapping or not filename:
        return None
    src_map = mapping.get("source_to_page", {})
    norm = str(filename).replace("\\", "/")
    if norm.startswith("./"):
        norm = norm[2:]
    base = os.path.basename(norm)

    for candidate in (norm, base):
        if (candidate, line_no) in src_map:
            return src_map[(candidate, line_no)]

    # Nearest-line fallback within the matching file
    best_dist: Optional[int] = None
    best_page: Optional[int] = None
    for (fpath, ln), pg in src_map.items():
        if fpath == norm or os.path.basename(fpath) == base:
            dist = abs(int(ln) - int(line_no))
            if best_dist is None or dist < best_dist:
                best_dist = dist
                best_page = pg
    return best_page


def synctex_page_to_source(
    mapping: Dict[str, Any],
    page_num: int,
) -> Optional[Tuple[str, int]]:
    """Resolve a 1-based PDF page number to its primary `(filepath, line_no)` source anchor."""
    if not mapping:
        return None
    entries = mapping.get("page_to_sources", {}).get(int(page_num), [])
    return entries[0] if entries else None


def render_pdf_page_image(
    pdf_path: str,
    page_num: int = 1,
    *,
    output_dir: Optional[str] = None,
    dpi: int = 144,
) -> Dict[str, Any]:
    """
    Render a single 1-based PDF page to PNG using `pdftoppm` or Ghostscript (`gs`) if available.
    Always returns a structured status dict `{success, image_path, page, renderer, message}`
    with graceful fallback when PDF tools are absent or inputs are invalid.
    """
    try:
        page = int(page_num)
    except (TypeError, ValueError):
        page = 1
    if page < 1:
        return {
            "success": False,
            "image_path": None,
            "page": page,
            "renderer": "none",
            "message": f"Invalid page number {page_num}; page numbers are 1-based.",
        }

    if not pdf_path or not os.path.isfile(pdf_path):
        return {
            "success": False,
            "image_path": None,
            "page": page,
            "renderer": "none",
            "message": f"PDF file not found: {pdf_path}",
        }

    abs_pdf = os.path.abspath(pdf_path)
    render_dpi = max(72, min(300, int(dpi)))
    pdftoppm_bin = shutil.which("pdftoppm")
    gs_bin = shutil.which("gs") or shutil.which("gswin64c") or shutil.which("gswin32c")

    if not pdftoppm_bin and not gs_bin:
        return {
            "success": False,
            "image_path": None,
            "page": page,
            "renderer": "none",
            "message": (
                "Neither `pdftoppm` (Poppler) nor `gs` (Ghostscript) was found on PATH. "
                "Install poppler-utils or ghostscript to enable embedded PDF page raster preview."
            ),
        }

    target_dir = os.path.abspath(output_dir) if output_dir else tempfile.mkdtemp(prefix="multiwriter_pdfpage_")
    os.makedirs(target_dir, exist_ok=True)
    stem = re.sub(r"[^a-zA-Z0-9._\-]", "_", os.path.splitext(os.path.basename(abs_pdf))[0]) or "page"
    out_prefix = os.path.join(target_dir, f"{stem}_p{page}")
    out_png = f"{out_prefix}.png"

    if pdftoppm_bin:
        cmd = [
            pdftoppm_bin,
            "-png",
            "-r",
            str(render_dpi),
            "-f",
            str(page),
            "-l",
            str(page),
            "-singlefile",
            abs_pdf,
            out_prefix,
        ]
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20, text=True)
            if proc.returncode == 0 and os.path.isfile(out_png) and os.path.getsize(out_png) > 0:
                return {
                    "success": True,
                    "image_path": out_png,
                    "page": page,
                    "renderer": "pdftoppm",
                    "message": f"Rendered page {page} via pdftoppm ({render_dpi} DPI).",
                }
        except Exception as exc:
            if not gs_bin:
                return {
                    "success": False,
                    "image_path": None,
                    "page": page,
                    "renderer": "pdftoppm",
                    "message": f"pdftoppm failed: {exc}",
                }

    if gs_bin:
        cmd = [
            gs_bin,
            "-dSAFER",
            "-dBATCH",
            "-dNOPAUSE",
            "-q",
            "-sDEVICE=png16m",
            f"-r{render_dpi}",
            f"-dFirstPage={page}",
            f"-dLastPage={page}",
            f"-sOutputFile={out_png}",
            abs_pdf,
        ]
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20, text=True)
            if proc.returncode == 0 and os.path.isfile(out_png) and os.path.getsize(out_png) > 0:
                return {
                    "success": True,
                    "image_path": out_png,
                    "page": page,
                    "renderer": "gs",
                    "message": f"Rendered page {page} via Ghostscript ({render_dpi} DPI).",
                }
            return {
                "success": False,
                "image_path": None,
                "page": page,
                "renderer": "gs",
                "message": (proc.stderr or proc.stdout or f"Ghostscript exited with code {proc.returncode}").strip(),
            }
        except Exception as exc:
            return {
                "success": False,
                "image_path": None,
                "page": page,
                "renderer": "gs",
                "message": f"Ghostscript failed: {exc}",
            }

    return {
        "success": False,
        "image_path": None,
        "page": page,
        "renderer": "pdftoppm",
        "message": f"Failed to render page {page} from {os.path.basename(abs_pdf)}.",
    }


# ==============================================================================
# 8. GUI Components (LGPLv3 PySide6-first via qt_compat)
# ==============================================================================

from ..ui.qt_compat import (
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    QT_BINDING,
    QtWidgets,
    QtCore,
    QtGui,
    Signal,
    pyqtSignal,
)

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None and QtGui is not None:
    QWidget = QtWidgets.QWidget
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QPlainTextEdit = QtWidgets.QPlainTextEdit
    QTextEdit = QtWidgets.QTextEdit
    QPushButton = QtWidgets.QPushButton
    QSplitter = QtWidgets.QSplitter
    QLabel = QtWidgets.QLabel
    QComboBox = QtWidgets.QComboBox
    QStackedWidget = QtWidgets.QStackedWidget
    QTextBrowser = QtWidgets.QTextBrowser
    QDialog = QtWidgets.QDialog
    QFormLayout = QtWidgets.QFormLayout
    QLineEdit = QtWidgets.QLineEdit
    QInputDialog = QtWidgets.QInputDialog
    QFileDialog = QtWidgets.QFileDialog
    QMessageBox = QtWidgets.QMessageBox
    QCheckBox = QtWidgets.QCheckBox
    QSpinBox = QtWidgets.QSpinBox
    QTabWidget = QtWidgets.QTabWidget
    QListWidget = QtWidgets.QListWidget
    QListWidgetItem = QtWidgets.QListWidgetItem
    QTableWidget = QtWidgets.QTableWidget
    QTableWidgetItem = QtWidgets.QTableWidgetItem
    QHeaderView = QtWidgets.QHeaderView
    QGridLayout = QtWidgets.QGridLayout
    QScrollArea = QtWidgets.QScrollArea
    QToolButton = QtWidgets.QToolButton
    QMenu = QtWidgets.QMenu
    QFrame = QtWidgets.QFrame
    QCompleter = QtWidgets.QCompleter
    Qt = QtCore.Qt
    QTimer = QtCore.QTimer
    QRegularExpression = QtCore.QRegularExpression
    QStringListModel = QtCore.QStringListModel
    QFont = QtGui.QFont
    QTextCursor = QtGui.QTextCursor
    QSyntaxHighlighter = QtGui.QSyntaxHighlighter
    QTextCharFormat = QtGui.QTextCharFormat
    QColor = QtGui.QColor
    QKeySequence = QtGui.QKeySequence
    QShortcut = QtGui.QShortcut
    QPixmap = QtGui.QPixmap


# Lazy/defensive FindReplaceBar import
try:
    from ..ui.find_replace import FindReplaceBar
except Exception:
    FindReplaceBar = None


def _resolve_find_replace_bar():
    global FindReplaceBar
    if FindReplaceBar is None:
        try:
            from ..ui.find_replace import FindReplaceBar as _FRB
            FindReplaceBar = _FRB
        except Exception:
            return None
    return FindReplaceBar


if PYQT_AVAILABLE:
    class LaTeXSyntaxHighlighter(QSyntaxHighlighter):
        """Overleaf-style syntax highlighter for LaTeX source documents."""

        def __init__(self, document, dark: bool = True):
            super().__init__(document)
            self.dark = dark
            self._init_rules()

        def set_dark_mode(self, dark: bool) -> None:
            self.dark = bool(dark)
            self._init_rules()
            doc = self.document() if callable(getattr(self, "document", None)) else None
            was_blocked = doc.blockSignals(True) if doc is not None and callable(getattr(doc, "blockSignals", None)) else None
            try:
                self.rehighlight()
            finally:
                if doc is not None and was_blocked is not None:
                    doc.blockSignals(was_blocked)

        def _init_rules(self):
            self.rules = []

            # Commands
            fmt_cmd = QTextCharFormat()
            fmt_cmd.setForeground(QColor("#38bdf8" if self.dark else "#0284c7"))
            fmt_cmd.setFontWeight(QFont.Weight.Bold)
            self.rules.append((QRegularExpression(r'\\[a-zA-Z]+'), fmt_cmd))

            # Environments
            fmt_env = QTextCharFormat()
            fmt_env.setForeground(QColor("#c084fc" if self.dark else "#9333ea"))
            fmt_env.setFontWeight(QFont.Weight.Bold)
            self.rules.append((QRegularExpression(r'\\(begin|end)\{[^}]+\}'), fmt_env))

            # Math
            fmt_math = QTextCharFormat()
            fmt_math.setForeground(QColor("#34d399" if self.dark else "#059669"))
            self.rules.append((QRegularExpression(r'\$[^\$\n]*\$'), fmt_math))
            self.rules.append((QRegularExpression(r'\$\$.*?\$\$'), fmt_math))
            self.rules.append((QRegularExpression(r'\\\[.*?\\\]'), fmt_math))

            # Arguments & Braces
            fmt_arg = QTextCharFormat()
            fmt_arg.setForeground(QColor("#fbbf24" if self.dark else "#d97706"))
            self.rules.append((QRegularExpression(r'\{[^}]*\}'), fmt_arg))

            # Options
            fmt_opt = QTextCharFormat()
            fmt_opt.setForeground(QColor("#f472b6" if self.dark else "#db2777"))
            self.rules.append((QRegularExpression(r'\[[^\]]*\]'), fmt_opt))

            # Comments
            fmt_comm = QTextCharFormat()
            fmt_comm.setForeground(QColor("#64748b" if self.dark else "#94a3b8"))
            fmt_comm.setFontItalic(True)
            self.rules.append((QRegularExpression(r'%[^\n]*'), fmt_comm))

        def highlightBlock(self, text: str):
            for pattern, fmt in self.rules:
                match_iter = pattern.globalMatch(text)
                while match_iter.hasNext():
                    match = match_iter.next()
                    self.setFormat(match.capturedStart(), match.capturedLength(), fmt)


    class LibraryCatalogDialog(QDialog):
        """Interactive search and package manager for 40+ standard Overleaf libraries."""

        def __init__(self, current_text: str = "", parent=None):
            super().__init__(parent)
            self.current_text = current_text
            self.setWindowTitle("Overleaf Library & Package Catalog (Offline)")
            self.resize(750, 520)

            layout = QVBoxLayout(self)

            # Search bar & category filter
            top_bar = QHBoxLayout()
            self.search_in = QLineEdit()
            self.search_in.setPlaceholderText("Search 40+ offline packages (e.g., amsmath, tikz, booktabs)...")
            self.search_in.textChanged.connect(self._refresh_list)

            self.cb_cat = QComboBox()
            self.cb_cat.addItem("All Categories")
            self.cb_cat.addItems(LaTeXLibraryCatalog.get_categories())
            self.cb_cat.currentTextChanged.connect(self._refresh_list)

            top_bar.addWidget(self.search_in, 2)
            top_bar.addWidget(self.cb_cat, 1)
            layout.addLayout(top_bar)

            # Splitter: List on Left, Details on Right
            splitter = QSplitter(Qt.Orientation.Horizontal)

            self.pkg_list = QListWidget()
            self.pkg_list.currentRowChanged.connect(self._on_package_selected)
            splitter.addWidget(self.pkg_list)

            details_widget = QWidget()
            details_layout = QVBoxLayout(details_widget)
            details_layout.setContentsMargins(10, 0, 0, 0)

            self.lbl_name = QLabel("<b>Select a package</b>")
            self.lbl_name.setStyleSheet("font-size: 15px; color: #38bdf8;")
            self.lbl_cat = QLabel("")
            self.lbl_cat.setStyleSheet("color: #94a3b8; font-size: 11px;")

            self.txt_desc = QTextBrowser()
            self.txt_desc.setOpenExternalLinks(False)

            self.lbl_status = QLabel("")
            self.lbl_status.setStyleSheet("font-weight: bold;")

            action_row = QHBoxLayout()
            self.btn_add = QPushButton("➕ Add to Manuscript")
            self.btn_add.clicked.connect(self._add_current_pkg)
            self.btn_remove = QPushButton("➖ Remove from Manuscript")
            self.btn_remove.clicked.connect(self._remove_current_pkg)
            action_row.addWidget(self.btn_add)
            action_row.addWidget(self.btn_remove)
            action_row.addStretch()

            details_layout.addWidget(self.lbl_name)
            details_layout.addWidget(self.lbl_cat)
            details_layout.addWidget(self.txt_desc)
            details_layout.addWidget(self.lbl_status)
            details_layout.addLayout(action_row)

            splitter.addWidget(details_widget)
            splitter.setSizes([260, 490])
            layout.addWidget(splitter)

            # Close button
            btn_close = QPushButton("Close")
            btn_close.clicked.connect(self.accept)
            bottom_bar = QHBoxLayout()
            bottom_bar.addStretch()
            bottom_bar.addWidget(btn_close)
            layout.addLayout(bottom_bar)

            self._refresh_list()

        def _refresh_list(self):
            q = self.search_in.text().strip()
            cat = self.cb_cat.currentText()
            self.pkg_list.clear()

            matched = LaTeXLibraryCatalog.search_libraries(q)
            if cat != "All Categories":
                matched = [p for p in matched if p.get("category") == cat]

            for pkg in matched:
                item = QListWidgetItem(pkg["name"])
                installed = LaTeXLibraryCatalog.has_package(self.current_text, pkg["name"])
                if installed:
                    item.setText(f"✓ {pkg['name']}")
                    item.setForeground(QColor("#34d399"))
                else:
                    item.setText(f"  {pkg['name']}")
                item.setData(Qt.ItemDataRole.UserRole, pkg["name"])
                self.pkg_list.addItem(item)

            if self.pkg_list.count() > 0:
                self.pkg_list.setCurrentRow(0)

        def _on_package_selected(self, row: int):
            item = self.pkg_list.item(row)
            if not item:
                return
            pkg_name = item.data(Qt.ItemDataRole.UserRole)
            info = LaTeXLibraryCatalog.PACKAGES.get(pkg_name, {})

            self.lbl_name.setText(f"<b>{pkg_name}</b>")
            self.lbl_cat.setText(f"Category: {info.get('category', 'General')}")

            installed = LaTeXLibraryCatalog.has_package(self.current_text, pkg_name)
            if installed:
                self.lbl_status.setText("● Currently active in manuscript")
                self.lbl_status.setStyleSheet("color: #34d399; font-weight: bold;")
                self.btn_add.setEnabled(False)
                self.btn_remove.setEnabled(True)
            else:
                self.lbl_status.setText("○ Not included in manuscript")
                self.lbl_status.setStyleSheet("color: #94a3b8;")
                self.btn_add.setEnabled(True)
                self.btn_remove.setEnabled(False)

            html = f"""
            <p><b>Description:</b> {info.get('description', '')}</p>
            <p><b>Default Options:</b> <code>{info.get('options') or '(none)'}</code></p>
            <p><b>Usage Notes:</b> {info.get('docs', '')}</p>
            <p><b>Sample Code:</b></p>
            <pre style="background: #1e293b; color: #f8fafc; padding: 8px; border-radius: 4px;">{info.get('sample', '')}</pre>
            """
            self.txt_desc.setHtml(html)

        def _add_current_pkg(self):
            item = self.pkg_list.currentItem()
            if not item:
                return
            pkg_name = item.data(Qt.ItemDataRole.UserRole)
            info = LaTeXLibraryCatalog.PACKAGES.get(pkg_name, {})
            self.current_text = LaTeXLibraryCatalog.inject_package(
                self.current_text, pkg_name, options=info.get("options", "")
            )
            self._refresh_list()

        def _remove_current_pkg(self):
            item = self.pkg_list.currentItem()
            if not item:
                return
            pkg_name = item.data(Qt.ItemDataRole.UserRole)
            self.current_text = LaTeXLibraryCatalog.remove_package(self.current_text, pkg_name)
            self._refresh_list()

        def get_updated_text(self) -> str:
            return self.current_text


    class SymbolPaletteDialog(QDialog):
        """Instant Overleaf Math & Symbol Palette for one-click insertion."""
        symbol_selected = pyqtSignal(str)

        SYMBOLS = {
            "Greek Lowercase": [
                (r"\alpha", "α"), (r"\beta", "β"), (r"\gamma", "γ"), (r"\delta", "δ"),
                (r"\epsilon", "ε"), (r"\zeta", "ζ"), (r"\eta", "η"), (r"\theta", "θ"),
                (r"\iota", "ι"), (r"\kappa", "κ"), (r"\lambda", "λ"), (r"\mu", "μ"),
                (r"\nu", "ν"), (r"\xi", "ξ"), (r"\pi", "π"), (r"\rho", "ρ"),
                (r"\sigma", "σ"), (r"\tau", "τ"), (r"\upsilon", "υ"), (r"\phi", "φ"),
                (r"\chi", "χ"), (r"\psi", "ψ"), (r"\omega", "ω")
            ],
            "Greek Uppercase": [
                (r"\Gamma", "Γ"), (r"\Delta", "Δ"), (r"\Theta", "Θ"), (r"\Lambda", "Λ"),
                (r"\Xi", "Ξ"), (r"\Pi", "Π"), (r"\Sigma", "Σ"), (r"\Upsilon", "Υ"),
                (r"\Phi", "Φ"), (r"\Psi", "Ψ"), (r"\Omega", "Ω")
            ],
            "Operators": [
                (r"\pm", "±"), (r"\mp", "∓"), (r"\times", "×"), (r"\div", "÷"),
                (r"\cdot", "·"), (r"\circ", "∘"), (r"\otimes", "⊗"), (r"\oplus", "⊕"),
                (r"\odot", "⊙"), (r"\nabla", "∇"), (r"\partial", "∂"), (r"\int", "∫"),
                (r"\iint", "∬"), (r"\iiint", "∭"), (r"\oint", "∮"), (r"\sum", "∑"),
                (r"\prod", "∏"), (r"\sqrt{}", "√"), (r"\infty", "∞")
            ],
            "Relations": [
                (r"\le", "≤"), (r"\ge", "≥"), (r"\ne", "≠"), (r"\approx", "≈"),
                (r"\equiv", "≡"), (r"\sim", "∼"), (r"\simeq", "≃"), (r"\ll", "≪"),
                (r"\gg", "≫"), (r"\propto", "∝"), (r"\in", "∈"), (r"\notin", "∉"),
                (r"\subset", "⊂"), (r"\supset", "⊃"), (r"\subseteq", "⊆"), (r"\supseteq", "⊇"),
                (r"\cup", "∪"), (r"\cap", "∩"), (r"\setminus", "∖"), (r"\emptyset", "∅")
            ],
            "Arrows & Logic": [
                (r"\to", "→"), (r"\leftarrow", "←"), (r"\leftrightarrow", "↔"), (r"\implies", "⇒"),
                (r"\Leftarrow", "⇐"), (r"\iff", "⇔"), (r"\mapsto", "↦"), (r"\uparrow", "↑"),
                (r"\downarrow", "↓"), (r"\forall", "∀"), (r"\exists", "∃"), (r"\neg", "¬"),
                (r"\land", "∧"), (r"\lor", "∨")
            ],
            "Accents & Decorators": [
                (r"\hat{x}", "x̂"), (r"\bar{x}", "x̄"), (r"\tilde{x}", "x̃"), (r"\vec{x}", "x⃗"),
                (r"\dot{x}", "ẋ"), (r"\ddot{x}", "ẍ"), (r"\overline{x}", "x̅"), (r"\underline{x}", "x̲")
            ],
            "Delimiters": [
                (r"\left( x \right)", "( )"), (r"\left[ x \right]", "[ ]"),
                (r"\left\{ x \right\}", "{ }"), (r"\left| x \right|", "| |"),
                (r"\left\| x \right\|", "‖ ‖"), (r"\left\langle x \right\rangle", "⟨ ⟩")
            ]
        }

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setWindowTitle("Overleaf Symbol Palette")
            self.resize(520, 380)

            layout = QVBoxLayout(self)
            self.tabs = QTabWidget()

            for cat, sym_list in self.SYMBOLS.items():
                tab = QWidget()
                grid = QGridLayout(tab)
                grid.setSpacing(4)
                cols = 6
                for idx, (tex, glyph) in enumerate(sym_list):
                    btn = QPushButton(f"{glyph}\n{tex}")
                    btn.setToolTip(tex)
                    btn.setStyleSheet("font-size: 11px; padding: 4px;")
                    btn.clicked.connect(lambda _, t=tex: self._on_clicked(t))
                    r, c = idx // cols, idx % cols
                    grid.addWidget(btn, r, c)
                grid.setRowStretch(grid.rowCount(), 1)
                self.tabs.addTab(tab, cat)

            layout.addWidget(self.tabs)

            btn_close = QPushButton("Close")
            btn_close.clicked.connect(self.accept)
            layout.addWidget(btn_close)

        def _on_clicked(self, tex: str):
            self.symbol_selected.emit(tex)


    class TemplatePickerDialog(QDialog):
        """Interactive template selector with live preview for publication templates."""
        template_selected = pyqtSignal(str)

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setWindowTitle("Overleaf Publication Templates (Offline)")
            self.resize(780, 520)

            layout = QVBoxLayout(self)

            splitter = QSplitter(Qt.Orientation.Horizontal)

            self.list_widget = QListWidget()
            self.list_widget.currentRowChanged.connect(self._on_template_selected)
            for t in LaTeXTemplateLibrary.get_all_templates():
                cat_tag = f" [{t['category']}]" if t.get("category") else ""
                item = QListWidgetItem(f"📄 {t['name']}{cat_tag}")
                item.setData(Qt.ItemDataRole.UserRole, t["id"])
                self.list_widget.addItem(item)
            splitter.addWidget(self.list_widget)

            right_panel = QWidget()
            right_layout = QVBoxLayout(right_panel)
            right_layout.setContentsMargins(10, 0, 0, 0)

            self.lbl_title = QLabel("<b>Select a template</b>")
            self.lbl_title.setStyleSheet("font-size: 15px; color: #38bdf8;")
            self.lbl_desc = QLabel("")
            self.lbl_desc.setWordWrap(True)
            self.lbl_desc.setStyleSheet("color: #94a3b8; font-size: 12px;")

            self.preview_code = QPlainTextEdit()
            self.preview_code.setReadOnly(True)
            font = QFont("Consolas", 10)
            font.setStyleHint(QFont.StyleHint.Monospace)
            self.preview_code.setFont(font)

            btn_box = QHBoxLayout()
            self.btn_use = QPushButton("🚀 Use Template in Editor")
            self.btn_use.setStyleSheet("background-color: #10b981; color: white; font-weight: bold; padding: 6px 14px;")
            self.btn_use.clicked.connect(lambda _checked=False: self._on_use_template())
            btn_cancel = QPushButton("Cancel")
            btn_cancel.clicked.connect(lambda _checked=False: self.reject())
            btn_box.addStretch()
            btn_box.addWidget(btn_cancel)
            btn_box.addWidget(self.btn_use)

            right_layout.addWidget(self.lbl_title)
            right_layout.addWidget(self.lbl_desc)
            right_layout.addWidget(self.preview_code)
            right_layout.addLayout(btn_box)

            splitter.addWidget(right_panel)
            splitter.setSizes([280, 500])
            layout.addWidget(splitter)

            if self.list_widget.count() > 0:
                self.list_widget.setCurrentRow(0)

        def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
            theme_mode = normalize_theme_mode(mode=mode, dark=dark)
            t = get_theme_tokens(theme_mode == "dark", mode=theme_mode)
            self.setStyleSheet(
                f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
                f"QListWidget, QPlainTextEdit {{ background-color: {t['editor_bg']}; color: {t['text']}; "
                f"border: 1px solid {t['border']}; border-radius: 6px; }}"
            )
            self.lbl_title.setStyleSheet(f"font-size: 15px; color: {t['accent']};")
            self.lbl_desc.setStyleSheet(f"color: {t['text_muted']}; font-size: 12px;")

        def _on_template_selected(self, row: int):
            item = self.list_widget.item(row)
            if not item:
                return
            t_id = item.data(Qt.ItemDataRole.UserRole)
            tmpl = LaTeXTemplateLibrary.get_template_by_id(t_id)
            if tmpl:
                self.lbl_title.setText(f"<b>{tmpl['name']}</b> ({tmpl['category']})")
                self.lbl_desc.setText(tmpl["description"])
                self.preview_code.setPlainText(tmpl["code"])

        def _on_use_template(self):
            item = self.list_widget.currentItem()
            if not item:
                return
            t_id = item.data(Qt.ItemDataRole.UserRole)
            tmpl = LaTeXTemplateLibrary.get_template_by_id(t_id)
            if tmpl:
                self.template_selected.emit(tmpl["code"])
                self.accept()


    class DiagnosticsDrawerWidget(QWidget):
        """Collapsible Overleaf error/warning drawer with clickable line jumping."""
        jump_requested = pyqtSignal(int)

        def __init__(self, parent=None):
            super().__init__(parent)
            self.issues: List[DiagnosticIssue] = []

            layout = QVBoxLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(2)

            # Header row
            header = QHBoxLayout()
            header.setContentsMargins(6, 2, 6, 2)
            self.lbl_summary = QLabel("● Diagnostics: Ready")
            self.lbl_summary.setStyleSheet("font-weight: bold; font-size: 11px; color: #10b981;")

            self.btn_toggle = QToolButton()
            self.btn_toggle.setText("▼ Issues (0)")
            self.btn_toggle.setCheckable(True)
            self.btn_toggle.setChecked(True)
            self.btn_toggle.clicked.connect(self._toggle_collapse)

            header.addWidget(self.lbl_summary)
            header.addStretch()
            header.addWidget(self.btn_toggle)
            layout.addLayout(header)

            # Table of issues
            self.table = QTableWidget()
            self.table.setColumnCount(4)
            self.table.setHorizontalHeaderLabels(["Sev", "Line", "Message", "Rule"])
            self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
            self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
            self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
            self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
            self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            self.table.itemDoubleClicked.connect(self._on_item_activated)
            self.table.itemClicked.connect(self._on_item_activated)
            self.table.setMaximumHeight(140)

            layout.addWidget(self.table)
            self._is_dark_theme = True

        def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
            self._is_dark_theme = bool(dark)
            t = get_theme_tokens(self._is_dark_theme, mode=mode)
            self.setStyleSheet(
                f"QWidget {{ background-color: {t['surface']}; color: {t['text']}; }}"
                f"QToolButton {{ background-color: {t['surface_alt']}; color: {t['text']}; border: 1px solid {t['border']}; "
                f"border-radius: 5px; padding: 2px 8px; font-size: 11px; }}"
            )
            self.table.setStyleSheet(
                f"QTableWidget {{ background-color: {t['editor_bg']}; color: {t['text']}; border: 1px solid {t['divider']}; gridline-color: {t['divider']}; }}"
                f"QHeaderView::section {{ background-color: {t['surface_alt']}; color: {t['text_muted']}; border: none; border-bottom: 1px solid {t['border']}; padding: 4px 6px; }}"
            )

        def set_issues(self, issues: List[DiagnosticIssue]):
            self.issues = issues
            self.table.setRowCount(0)

            errors = sum(1 for i in issues if i.severity == "error")
            warnings = sum(1 for i in issues if i.severity == "warning")

            if errors > 0:
                self.lbl_summary.setText(f"● {errors} Error{'s' if errors > 1 else ''}, {warnings} Warning{'s' if warnings > 1 else ''}")
                self.lbl_summary.setStyleSheet("font-weight: bold; font-size: 11px; color: #ef4444;")
            elif warnings > 0:
                self.lbl_summary.setText(f"● {warnings} Warning{'s' if warnings > 1 else ''}")
                self.lbl_summary.setStyleSheet("font-weight: bold; font-size: 11px; color: #f59e0b;")
            else:
                self.lbl_summary.setText("● Diagnostics: No errors or warnings found")
                self.lbl_summary.setStyleSheet("font-weight: bold; font-size: 11px; color: #10b981;")

            self.btn_toggle.setText(f"▼ Issues ({len(issues)})")

            for r, iss in enumerate(issues):
                self.table.insertRow(r)
                icon = "🔴" if iss.severity == "error" else ("🟡" if iss.severity == "warning" else "🔵")
                item_sev = QTableWidgetItem(icon)
                item_line = QTableWidgetItem(str(iss.line))
                item_msg = QTableWidgetItem(iss.message)
                item_rule = QTableWidgetItem(iss.rule)

                if iss.severity == "error":
                    item_msg.setForeground(QColor("#f87171"))
                elif iss.severity == "warning":
                    item_msg.setForeground(QColor("#fbbf24"))

                self.table.setItem(r, 0, item_sev)
                self.table.setItem(r, 1, item_line)
                self.table.setItem(r, 2, item_msg)
                self.table.setItem(r, 3, item_rule)

        def _on_item_activated(self, item: QTableWidgetItem):
            row = item.row()
            if 0 <= row < len(self.issues):
                self.jump_requested.emit(self.issues[row].line)

        def _toggle_collapse(self):
            if self.btn_toggle.isChecked():
                self.table.show()
                self.btn_toggle.setText(f"▼ Issues ({len(self.issues)})")
            else:
                self.table.hide()
                self.btn_toggle.setText(f"▲ Issues ({len(self.issues)})")


    class FigureDialog(QDialog):
        """Interactive Figure & Subfigure creation dialog with 7 publication template presets."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setWindowTitle("Insert Overleaf Figure / Subfigures")
            self.resize(620, 470)
            self._active_preset_id: str = ""

            layout = QVBoxLayout(self)

            # Publication Figure Template Preset picker (all 7 FigureTemplateGallery presets)
            preset_row = QHBoxLayout()
            preset_row.addWidget(QLabel("<b>Figure Template Preset:</b>"))
            self.cb_figure_preset = QComboBox()
            self.cb_figure_preset.addItem("Custom (Use Single / Subfigure Tabs Below)", "")
            for entry in FigureTemplateGallery.get_all():
                self.cb_figure_preset.addItem(str(entry["name"]), str(entry["id"]))
            self.cb_figure_preset.currentIndexChanged.connect(self._on_figure_preset_changed)
            preset_row.addWidget(self.cb_figure_preset, 1)
            layout.addLayout(preset_row)

            self.tab_widget = QTabWidget()

            # Single Figure
            tab_single = QWidget()
            form_single = QFormLayout(tab_single)

            path_row = QHBoxLayout()
            self.in_path = QLineEdit()
            self.in_path.setPlaceholderText("image.png or figures/chart.pdf")
            btn_browse = QPushButton("Browse...")
            btn_browse.clicked.connect(lambda _checked=False: self._browse_image())
            path_row.addWidget(self.in_path)
            path_row.addWidget(btn_browse)
            form_single.addRow("Image File:", path_row)

            self.in_caption = QLineEdit("Experimental results and comparison")
            form_single.addRow("Caption:", self.in_caption)

            self.in_label = QLineEdit("fig:results")
            form_single.addRow("Label:", self.in_label)

            self.cb_width = QComboBox()
            self.cb_width.addItems([r"0.8\linewidth", r"1.0\textwidth", r"0.5\linewidth", r"10cm", r"6cm"])
            self.cb_width.setEditable(True)
            form_single.addRow("Width:", self.cb_width)

            self.cb_placement = QComboBox()
            self.cb_placement.addItems(["htbp", "h!", "t", "b", "p"])
            form_single.addRow("Placement:", self.cb_placement)

            self.chk_center = QCheckBox("Center Figure (\\centering)")
            self.chk_center.setChecked(True)
            form_single.addRow("", self.chk_center)

            self.tab_widget.addTab(tab_single, "🖼️ Single Figure")

            # Composite Subfigures
            tab_sub = QWidget()
            form_sub = QFormLayout(tab_sub)

            self.in_sub_cap = QLineEdit("Comparative Analysis Across Systems")
            form_sub.addRow("Main Caption:", self.in_sub_cap)
            self.in_sub_lbl = QLineEdit("fig:comparison")
            form_sub.addRow("Main Label:", self.in_sub_lbl)

            self.in_sub1_file = QLineEdit("subfig_a.png")
            form_sub.addRow("Subfigure 1 File:", self.in_sub1_file)
            self.in_sub1_cap = QLineEdit("Baseline Model")
            form_sub.addRow("Subfigure 1 Cap:", self.in_sub1_cap)
            self.in_sub1_lbl = QLineEdit("fig:sub_baseline")
            form_sub.addRow("Subfigure 1 Label:", self.in_sub1_lbl)

            self.in_sub2_file = QLineEdit("subfig_b.png")
            form_sub.addRow("Subfigure 2 File:", self.in_sub2_file)
            self.in_sub2_cap = QLineEdit("Proposed Architecture")
            form_sub.addRow("Subfigure 2 Cap:", self.in_sub2_cap)
            self.in_sub2_lbl = QLineEdit("fig:sub_proposed")
            form_sub.addRow("Subfigure 2 Label:", self.in_sub2_lbl)

            self.tab_widget.addTab(tab_sub, "👥 Composite Subfigures")

            # Publication Preset Preview / Customizer tab (Single, 1x2, 1x3, 2x2, figure*, wrapfigure, sidewaysfigure)
            tab_preset = QWidget()
            preset_layout = QVBoxLayout(tab_preset)
            self.lbl_preset_info = QLabel("Select a Figure Template Preset above to preview and customize its LaTeX.")
            self.lbl_preset_info.setWordWrap(True)
            preset_layout.addWidget(self.lbl_preset_info)
            self.txt_preset_preview = QPlainTextEdit()
            pfont = QFont("Consolas", 10)
            pfont.setStyleHint(QFont.StyleHint.Monospace)
            self.txt_preset_preview.setFont(pfont)
            preset_layout.addWidget(self.txt_preset_preview, 1)
            self.tab_widget.addTab(tab_preset, "📐 Template Preset")

            layout.addWidget(self.tab_widget)

            btn_box = QHBoxLayout()
            self.btn_insert = QPushButton("Insert Figure")
            self.btn_insert.clicked.connect(lambda _checked=False: self.accept())
            self.btn_cancel = QPushButton("Cancel")
            self.btn_cancel.clicked.connect(lambda _checked=False: self.reject())
            btn_box.addStretch()
            btn_box.addWidget(self.btn_cancel)
            btn_box.addWidget(self.btn_insert)
            layout.addLayout(btn_box)

        def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
            theme_mode = normalize_theme_mode(mode=mode, dark=dark)
            t = get_theme_tokens(theme_mode == "dark", mode=theme_mode)
            self.setStyleSheet(
                f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
                f"QLineEdit, QComboBox, QPlainTextEdit {{ background-color: {t['input_bg']}; color: {t['text']}; "
                f"border: 1px solid {t['border']}; border-radius: 5px; }}"
            )

        def _on_figure_preset_changed(self, idx: int) -> None:
            preset_id = str(self.cb_figure_preset.itemData(idx) or "").strip()
            if not preset_id:
                self._active_preset_id = ""
                return
            self.apply_figure_preset(preset_id)

        def apply_figure_preset(self, template_id: str) -> str:
            """Load one of the 7 FigureTemplateGallery presets into the preset preview tab."""
            tid = str(template_id or "").strip()
            code = FigureTemplateGallery.get_template(tid, fmt="latex")
            if not code:
                return ""
            self._active_preset_id = tid
            idx = self.cb_figure_preset.findData(tid)
            if idx >= 0 and self.cb_figure_preset.currentIndex() != idx:
                prev = self.cb_figure_preset.blockSignals(True)
                try:
                    self.cb_figure_preset.setCurrentIndex(idx)
                finally:
                    self.cb_figure_preset.blockSignals(prev)
            meta = FigureTemplateGallery.FIGURE_TEMPLATES.get(tid, {})
            pkgs = meta.get("packages", "graphicx")
            desc = meta.get("description", "")
            self.lbl_preset_info.setText(f"<b>{meta.get('name', tid)}</b> — {desc} (Packages: {pkgs})")
            self.txt_preset_preview.setPlainText(code)
            self.tab_widget.setCurrentIndex(2)
            return code

        def _browse_image(self):
            path, _ = QFileDialog.getOpenFileName(
                self, "Select Image File", "",
                "Images (*.png *.jpg *.jpeg *.pdf *.eps *.svg);;All Files (*)"
            )
            if path:
                self.in_path.setText(os.path.basename(path))
                stem = os.path.splitext(os.path.basename(path))[0]
                self.in_label.setText(f"fig:{stem.lower()}")

        def get_latex_code(self) -> str:
            curr_idx = self.tab_widget.currentIndex()
            if curr_idx == 2:
                preset_text = self.txt_preset_preview.toPlainText().strip()
                if preset_text:
                    return preset_text
                if self._active_preset_id:
                    return FigureTemplateGallery.get_template(self._active_preset_id, fmt="latex")
            if curr_idx == 1:
                subs = [
                    {
                        "file": self.in_sub1_file.text().strip() or "sub1.png",
                        "caption": self.in_sub1_cap.text().strip() or "Subfigure A",
                        "label": self.in_sub1_lbl.text().strip() or "fig:sub_a",
                        "width": r"0.48\linewidth"
                    },
                    {
                        "file": self.in_sub2_file.text().strip() or "sub2.png",
                        "caption": self.in_sub2_cap.text().strip() or "Subfigure B",
                        "label": self.in_sub2_lbl.text().strip() or "fig:sub_b",
                        "width": r"0.48\linewidth"
                    }
                ]
                return FigureGenerator.generate_subfigures(
                    subfigures=subs,
                    main_caption=self.in_sub_cap.text().strip() or "Composite Figure",
                    main_label=self.in_sub_lbl.text().strip() or "fig:composite"
                )
            else:
                return FigureGenerator.generate_figure(
                    filepath=self.in_path.text().strip() or "image.png",
                    caption=self.in_caption.text().strip() or "Figure description",
                    label=self.in_label.text().strip() or "fig:example",
                    width=self.cb_width.currentText().strip() or r"0.8\linewidth",
                    placement=self.cb_placement.currentText().strip() or "htbp",
                    centering=self.chk_center.isChecked()
                )


    FigureInsertDialog = FigureDialog


    class TableCorrectionDialog(QDialog):
        """Interactive Table Creation, 7-Preset Gallery & Publication Correction Dialog."""

        def __init__(self, initial_text: str = "", parent=None):
            super().__init__(parent)
            self.setWindowTitle("LaTeX Table Tool & Publication Corrector")
            self.resize(680, 560)

            layout = QVBoxLayout(self)

            # Publication Table Template Preset picker (all 7 TableTemplateGallery presets)
            preset_row = QHBoxLayout()
            preset_row.addWidget(QLabel("<b>Table Template Preset:</b>"))
            self.cb_table_preset = QComboBox()
            self.cb_table_preset.addItem("— Load Publication Table Preset (7) —", "")
            for entry in TableTemplateGallery.get_all():
                self.cb_table_preset.addItem(str(entry["name"]), str(entry["id"]))
            self.cb_table_preset.currentIndexChanged.connect(self._on_table_preset_changed)
            preset_row.addWidget(self.cb_table_preset, 1)
            layout.addLayout(preset_row)

            layout.addWidget(QLabel("<b>Input LaTeX, Markdown, or CSV Table:</b>"))
            self.txt_input = QPlainTextEdit()
            self.txt_input.setPlaceholderText(
                "Paste malformed LaTeX table, Markdown (| a | b |), CSV, or choose a Publication Table Preset above..."
            )
            if initial_text:
                self.txt_input.setPlainText(initial_text)
            layout.addWidget(self.txt_input)

            form = QFormLayout()
            self.in_caption = QLineEdit("Summary of Experimental Results")
            form.addRow("Caption:", self.in_caption)
            self.in_label = QLineEdit("tab:results")
            form.addRow("Label:", self.in_label)

            self.chk_booktabs = QCheckBox("Use Publication Booktabs (\\toprule, \\midrule, \\bottomrule)")
            self.chk_booktabs.setChecked(True)
            form.addRow("", self.chk_booktabs)
            layout.addLayout(form)

            btn_row = QHBoxLayout()
            btn_correct = QPushButton("⚡ Auto-Correct / Standardize Table")
            btn_correct.clicked.connect(lambda _checked=False: self._run_correction())

            btn_template = QPushButton("▦ 3x3 Template")
            btn_template.clicked.connect(lambda _checked=False: self._insert_template())

            lbl_grid = QLabel("New Grid:")
            self.spin_rows = QSpinBox()
            self.spin_rows.setRange(1, 20)
            self.spin_rows.setValue(3)
            self.spin_rows.setPrefix("Rows: ")

            self.spin_cols = QSpinBox()
            self.spin_cols.setRange(1, 15)
            self.spin_cols.setValue(3)
            self.spin_cols.setPrefix("Cols: ")

            btn_grid = QPushButton("Create Grid")
            btn_grid.clicked.connect(lambda _checked=False: self._generate_custom_grid())

            btn_row.addWidget(btn_correct)
            btn_row.addWidget(btn_template)
            btn_row.addWidget(lbl_grid)
            btn_row.addWidget(self.spin_rows)
            btn_row.addWidget(self.spin_cols)
            btn_row.addWidget(btn_grid)
            btn_row.addStretch()
            layout.addLayout(btn_row)

            btn_box = QHBoxLayout()
            self.btn_insert = QPushButton("Insert Table into Manuscript")
            self.btn_insert.clicked.connect(lambda _checked=False: self.accept())
            self.btn_cancel = QPushButton("Cancel")
            self.btn_cancel.clicked.connect(lambda _checked=False: self.reject())
            btn_box.addStretch()
            btn_box.addWidget(self.btn_cancel)
            btn_box.addWidget(self.btn_insert)
            layout.addLayout(btn_box)

        def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
            theme_mode = normalize_theme_mode(mode=mode, dark=dark)
            t = get_theme_tokens(theme_mode == "dark", mode=theme_mode)
            self.setStyleSheet(
                f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
                f"QLineEdit, QComboBox, QPlainTextEdit, QSpinBox {{ background-color: {t['input_bg']}; color: {t['text']}; "
                f"border: 1px solid {t['border']}; border-radius: 5px; }}"
            )

        def _on_table_preset_changed(self, idx: int) -> None:
            preset_id = str(self.cb_table_preset.itemData(idx) or "").strip()
            if not preset_id:
                return
            self.apply_table_preset(preset_id)

        def apply_table_preset(self, template_id: str) -> str:
            """Insert one of the 7 TableTemplateGallery LaTeX presets cleanly into `txt_input`."""
            tid = str(template_id or "").strip()
            code = TableTemplateGallery.get_template(tid, fmt="latex")
            if not code:
                return ""
            idx = self.cb_table_preset.findData(tid)
            if idx >= 0 and self.cb_table_preset.currentIndex() != idx:
                prev = self.cb_table_preset.blockSignals(True)
                try:
                    self.cb_table_preset.setCurrentIndex(idx)
                finally:
                    self.cb_table_preset.blockSignals(prev)
            self.txt_input.setPlainText(code)
            return code

        def _insert_template(self):
            template = (
                "Metric & Baseline & Proposed \\\\\n"
                "Accuracy & 84.2\\% & 96.5\\% \\\\\n"
                "Speed (ms) & 120 & 45 \\\\\n"
                "F1 Score & 0.82 & 0.95 \\\\"
            )
            self.txt_input.setPlainText(template)
            self._run_correction()

        def _generate_custom_grid(self):
            rows = self.spin_rows.value()
            cols = self.spin_cols.value()
            cap = self.in_caption.text().strip() or "Table"
            lbl = self.in_label.text().strip() or "tab:data"
            use_bt = self.chk_booktabs.isChecked()
            tbl = TableCorrectionEngine.generate_blank_table(
                rows=rows, cols=cols, use_booktabs=use_bt, caption=cap, label=lbl
            )
            self.txt_input.setPlainText(tbl)

        def _run_correction(self):
            raw = self.txt_input.toPlainText().strip()
            if not raw:
                return

            cap = self.in_caption.text().strip() or "Table"
            lbl = self.in_label.text().strip() or "tab:data"
            use_bt = self.chk_booktabs.isChecked()

            if "|" in raw and any(line.strip().startswith("|") for line in raw.split("\n")):
                corrected = TableCorrectionEngine.convert_markdown_table_to_latex(
                    raw, use_booktabs=use_bt, caption=cap, label=lbl
                )
            elif "," in raw and "\\begin" not in raw and "&" not in raw:
                corrected = TableCorrectionEngine.convert_csv_to_latex(
                    raw, delimiter=",", use_booktabs=use_bt, caption=cap, label=lbl
                )
            else:
                corrected = TableCorrectionEngine.correct_table(
                    raw, use_booktabs=use_bt, caption=cap, label=lbl
                )

            self.txt_input.setPlainText(corrected)

        def get_latex_code(self) -> str:
            text = self.txt_input.toPlainText().strip()
            table_envs = (
                "\\begin{tabular}",
                "\\begin{tabularx}",
                "\\begin{longtable}",
                "\\begin{table}",
                "\\begin{sidewaystable}",
                "\\begin{threeparttable}",
            )
            if not any(env in text for env in table_envs):
                self._run_correction()
                return self.txt_input.toPlainText().strip()
            return text


    class DocumentSettingsDialog(QDialog):
        """Overleaf Document Settings & Custom Preamble Configuration Dialog."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setWindowTitle("Overleaf Document Setup & Libraries")
            self.resize(460, 380)

            layout = QVBoxLayout(self)
            form = QFormLayout()

            self.in_title = QLineEdit("Academic Manuscript")
            form.addRow("Document Title:", self.in_title)

            self.in_author = QLineEdit("Author Name")
            form.addRow("Author(s):", self.in_author)

            self.cb_class = QComboBox()
            self.cb_class.addItems(["article", "report", "book", "beamer", "letter"])
            form.addRow("Document Class:", self.cb_class)

            self.cb_font = QComboBox()
            self.cb_font.addItems(["11pt", "10pt", "12pt"])
            form.addRow("Base Font Size:", self.cb_font)

            self.cb_paper = QComboBox()
            self.cb_paper.addItems(["a4paper", "letterpaper"])
            form.addRow("Paper Size:", self.cb_paper)

            self.cb_margin = QComboBox()
            self.cb_margin.addItems(["1in", "0.75in", "2cm", "2.5cm"])
            self.cb_margin.setEditable(True)
            form.addRow("Margins (Geometry):", self.cb_margin)

            self.cb_spacing = QComboBox()
            self.cb_spacing.addItems(["singlespacing", "onehalfspacing", "doublespacing"])
            form.addRow("Line Spacing:", self.cb_spacing)

            self.cb_bibstyle = QComboBox()
            self.cb_bibstyle.addItems(["plain", "alpha", "unsrt", "IEEEtran", "apalike"])
            form.addRow("BibTeX Style:", self.cb_bibstyle)

            layout.addLayout(form)

            btn_box = QHBoxLayout()
            self.btn_apply = QPushButton("Apply to Manuscript")
            self.btn_apply.clicked.connect(self.accept)
            self.btn_cancel = QPushButton("Cancel")
            self.btn_cancel.clicked.connect(self.reject)
            btn_box.addStretch()
            btn_box.addWidget(self.btn_cancel)
            btn_box.addWidget(self.btn_apply)
            layout.addLayout(btn_box)

        def get_preamble(self) -> str:
            return LaTeXPreambleManager.get_default_preamble(
                title=self.in_title.text().strip() or "Manuscript",
                author=self.in_author.text().strip() or "Author",
                doc_class=self.cb_class.currentText(),
                font_size=self.cb_font.currentText(),
                paper=self.cb_paper.currentText(),
                margins=self.cb_margin.currentText(),
                line_spacing=self.cb_spacing.currentText()
            )


    class OverleafLaTeXEditor(QWidget):
        """
        Dedicated Offline LaTeX Editor with full Overleaf feature parity:
        - 40+ package catalog with one-click injection and removal
        - Instant symbol & math palette
        - Pre-configured academic templates (IEEE, ACM, Nature, LNCS, Beamer, Thesis)
        - Real-time offline diagnostics drawer with line-jumping
        - Dual compilation: built-in offline KaTeX/HTML live preview + native TeX compiler detection
        - Prominent green '▶ Recompile' button (Ctrl+Return / F5)
        - Publication-grade figure and table builders
        """
        text_changed = pyqtSignal()
        send_to_markdown = pyqtSignal(str)
        request_citation_picker = pyqtSignal()
        file_opened = pyqtSignal(str)
        comment_added = pyqtSignal(object)
        request_add_comment = pyqtSignal(str, int)

        DEFAULT_FONT_SIZE = 11
        MIN_FONT_SIZE = 8
        MAX_FONT_SIZE = 72

        def __init__(self, parent=None):
            super().__init__(parent)
            self.view_mode = "split"
            self.references_dict: Dict[str, str] = {}
            self.auto_compile_enabled = True
            self._is_dark_theme: bool = True
            self._font_family: str = "JetBrains Mono"
            self._font_size: float = float(self.DEFAULT_FONT_SIZE)
            self._last_err_count: int = 0
            self._last_warn_count: int = 0
            self._typewriter_mode: bool = False
            self._completion_context: Tuple[str, str, List[str]] = ("", "", [])
            self._completer = None
            self._completer_model = None
            self._project_dir: Optional[str] = None
            self._root_filename: str = "main.tex"
            self._current_file_rel_path: str = "main.tex"
            self._project_tree: Dict[str, Any] = {}
            self._project_files: List[Dict[str, Any]] = []
            self._preview_pane_mode: str = "html"  # "html" | "pdf" | "log"
            self._last_pdf_path: Optional[str] = None
            self._last_compile_log: str = ""
            self._last_synctex_mapping: Optional[Dict[str, Any]] = None
            self._current_pdf_page: int = 1
            self._focus_dimming_mode: str = "off"
            self._active_focus_span: Optional[Tuple[int, int]] = None
            self._readability_overlay_enabled: bool = False
            self._last_readability_report: Optional[Dict[str, Any]] = None
            self._spellcheck_enabled: bool = False
            self._linter = ReadabilityStyleLinter()
            self._spellchecker = OfflineSpellChecker(load_system_dict=True)
            self._review_manager: Optional[ReviewManager] = None
            self._local_comments: List[ReviewComment] = []

            self._main_layout = QVBoxLayout(self)
            self._main_layout.setContentsMargins(0, 0, 0, 0)
            self._main_layout.setSpacing(0)

            # =========================================================
            # Tier 1: Overleaf Project Header & Compiler Bar (scrollable)
            # =========================================================
            self.header_scroll = QScrollArea()
            self.header_scroll.setObjectName("LatexHeaderScroll")
            self.header_scroll.setWidgetResizable(True)
            self.header_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.header_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.header_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.header_scroll.setFixedHeight(38)
            self.header_scroll.setMinimumWidth(0)

            self.header_bar = QWidget()
            self.header_bar.setObjectName("LatexHeaderBar")
            h_layout = QHBoxLayout(self.header_bar)
            h_layout.setContentsMargins(8, 3, 8, 3)
            h_layout.setSpacing(5)

            # Overleaf Menu Button
            self.btn_menu = QToolButton()
            self.btn_menu.setText("☰ Menu")
            self.btn_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = QMenu(self.btn_menu)
            act_settings = menu.addAction("⚙️ Document Settings & Preamble")
            act_settings.triggered.connect(self._show_document_settings)
            act_pkgs = menu.addAction("📦 Manage Overleaf Packages (40+)")
            act_pkgs.triggered.connect(self._show_library_catalog)
            act_tmpls = menu.addAction("📄 Academic Templates Gallery")
            act_tmpls.triggered.connect(self._show_template_picker)
            menu.addSeparator()
            act_pdf = menu.addAction("📥 Export Standalone PDF...")
            act_pdf.triggered.connect(self._export_pdf_dialog)
            act_md = menu.addAction("📝 Convert & Send to Markdown")
            act_md.triggered.connect(self._emit_send_to_markdown)
            menu.addSeparator()
            act_stats = menu.addAction("📊 Document Statistics")
            act_stats.triggered.connect(self._show_word_count_dialog)
            self.btn_menu.setMenu(menu)
            h_layout.addWidget(self.btn_menu)

            self.btn_toggle_files = QPushButton("📁 Files")
            self.btn_toggle_files.setCheckable(True)
            self.btn_toggle_files.setChecked(False)
            self.btn_toggle_files.setToolTip("Show/hide multi-file TeX project explorer")
            self.btn_toggle_files.toggled.connect(self.toggle_file_explorer)
            h_layout.addWidget(self.btn_toggle_files)

            self.lbl_title = QLabel("Overleaf LaTeX")
            h_layout.addWidget(self.lbl_title)

            # Compiler Engine Selector
            self.lbl_eng = QLabel("Engine:")
            h_layout.addWidget(self.lbl_eng)
            self.cb_engine = QComboBox()
            self.cb_engine.addItems(["pdfLaTeX", "XeLaTeX", "LuaLaTeX", "Tectonic"])
            h_layout.addWidget(self.cb_engine)

            # Prominent Green Recompile Button
            self.btn_recompile = QPushButton("▶ Recompile")
            self.btn_recompile.setToolTip("Recompile Manuscript & Run Diagnostics (Ctrl+Return or F5)")
            self.btn_recompile.setStyleSheet(
                "QPushButton { background-color: #10b981; color: white; font-weight: bold; "
                "border: none; border-radius: 4px; padding: 3px 12px; font-size: 11px; } "
                "QPushButton:hover { background-color: #059669; }"
            )
            self.btn_recompile.clicked.connect(self.recompile)
            h_layout.addWidget(self.btn_recompile)

            # Recompile shortcuts (Ctrl+Return and F5)
            self.sc_recompile_return = QShortcut(QKeySequence("Ctrl+Return"), self)
            self.sc_recompile_return.activated.connect(self.recompile)
            self.sc_recompile_f5 = QShortcut(QKeySequence("F5"), self)
            self.sc_recompile_f5.activated.connect(self.recompile)

            # Auto-compile toggle button
            self.btn_autocompile = QPushButton("⚡ Auto")
            self.btn_autocompile.setCheckable(True)
            self.btn_autocompile.setChecked(True)
            self.btn_autocompile.setToolTip("Toggle automatic compilation on text edits (300ms debounce)")
            self.btn_autocompile.toggled.connect(self._toggle_autocompile)
            h_layout.addWidget(self.btn_autocompile)

            # Diagnostic Status Badges (Pills)
            self.btn_err_pill = QPushButton("❌ 0 Errors")
            self.btn_err_pill.setToolTip("Click to expand/collapse diagnostics drawer")
            self.btn_err_pill.clicked.connect(self._toggle_diagnostics_drawer)
            h_layout.addWidget(self.btn_err_pill)

            self.btn_warn_pill = QPushButton("⚠️ 0 Warnings")
            self.btn_warn_pill.setToolTip("Click to expand/collapse diagnostics drawer")
            self.btn_warn_pill.clicked.connect(self._toggle_diagnostics_drawer)
            h_layout.addWidget(self.btn_warn_pill)

            h_layout.addStretch()

            # Sync Button
            self.btn_sync = QPushButton("↕ Sync")
            self.btn_sync.setToolTip("Synchronize source cursor and live KaTeX preview")
            self.btn_sync.clicked.connect(self.recompile)
            h_layout.addWidget(self.btn_sync)

            # Download PDF Button
            self.btn_download_pdf = QPushButton("📥 PDF")
            self.btn_download_pdf.setToolTip("Compile & Download Standalone PDF with Local Engine")
            self.btn_download_pdf.clicked.connect(self._export_pdf_dialog)
            h_layout.addWidget(self.btn_download_pdf)

            # View Mode Selector
            self.cb_view = QComboBox()
            self.cb_view.addItems(["Split View (Overleaf)", "LaTeX Code Only", "Preview Only"])
            self.cb_view.currentTextChanged.connect(self._on_view_changed)
            h_layout.addWidget(self.cb_view)

            self.header_scroll.setWidget(self.header_bar)
            self._main_layout.addWidget(self.header_scroll)

            # =========================================================
            # Tier 2: Overleaf Source & Math Editing Ribbon (scrollable, zero min-width bloat)
            # =========================================================
            self.ribbon_scroll = QScrollArea()
            self.ribbon_scroll.setObjectName("LatexRibbonScroll")
            self.ribbon_scroll.setWidgetResizable(True)
            self.ribbon_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.ribbon_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.ribbon_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.ribbon_scroll.setFixedHeight(36)
            self.ribbon_scroll.setMinimumWidth(0)

            self.ribbon_bar = QWidget()
            self.ribbon_bar.setObjectName("LatexRibbonBar")
            r_layout = QHBoxLayout(self.ribbon_bar)
            r_layout.setContentsMargins(6, 2, 6, 2)
            r_layout.setSpacing(3)

            # SIL OFL 1.1 Commercial-Safe Font Picker & Full 8-72 pt Editable Size Scale
            self.cb_font = QComboBox()
            self.cb_font.setObjectName("LatexFontCombo")
            self.cb_font.setToolTip("Select SIL OFL 1.1 / Apache-2.0 Commercial-Safe Font Family")
            self.cb_font.addItems(get_font_families(include_aliases=True))
            self.cb_font.setCurrentText(self._font_family)
            self.cb_font.currentTextChanged.connect(self.set_font_family)
            r_layout.addWidget(self.cb_font)

            self.cb_font_size = QComboBox()
            self.cb_font_size.setObjectName("LatexFontSizeCombo")
            self.cb_font_size.setToolTip("Font Size (8–72 pt, editable for custom sizes)")
            self.cb_font_size.setEditable(True)
            self.cb_font_size.addItems(list(FONT_SIZE_LABELS))
            self.cb_font_size.setCurrentText(format_font_size_label(self._font_size))
            self.cb_font_size.currentTextChanged.connect(self._on_font_size_changed)
            r_layout.addWidget(self.cb_font_size)

            # Structure dropdown
            self.cb_structure = QComboBox()
            self.cb_structure.addItems([
                "Structure...",
                "Section (\\section)",
                "Subsection (\\subsection)",
                "Subsubsection (\\subsubsection)",
                "Paragraph (\\paragraph)",
                "Chapter (\\chapter)",
                "Appendix (\\appendix)"
            ])
            self.cb_structure.activated.connect(self._insert_structure)
            r_layout.addWidget(self.cb_structure)

            # Text styling buttons
            btn_bold = QPushButton("𝐁")
            btn_bold.setToolTip("Bold (\\textbf{...}) - Ctrl+B")
            btn_bold.setFixedWidth(26)
            btn_bold.clicked.connect(lambda: self._wrap_selection(r"\textbf{", "}"))
            r_layout.addWidget(btn_bold)

            btn_italic = QPushButton("𝐼")
            btn_italic.setToolTip("Italic (\\textit{...}) - Ctrl+I")
            btn_italic.setFixedWidth(26)
            btn_italic.clicked.connect(lambda: self._wrap_selection(r"\textit{", "}"))
            r_layout.addWidget(btn_italic)

            btn_underline = QPushButton("U̲")
            btn_underline.setToolTip("Underline (\\underline{...})")
            btn_underline.setFixedWidth(26)
            btn_underline.clicked.connect(lambda: self._wrap_selection(r"\underline{", "}"))
            r_layout.addWidget(btn_underline)

            btn_sout = QPushButton("S̶")
            btn_sout.setToolTip("Strikethrough (\\sout{...})")
            btn_sout.setFixedWidth(26)
            btn_sout.clicked.connect(lambda: self._wrap_selection(r"\sout{", "}"))
            r_layout.addWidget(btn_sout)

            self.btn_inline_code = QPushButton("` Inline Code")
            self.btn_inline_code.setObjectName("LatexInlineCodeBtn")
            self.btn_inline_code.setToolTip("Inline Code (\\texttt{code} / \\lstinline|code|)")
            self.btn_inline_code.clicked.connect(lambda _c=False: self.insert_inline_code())
            r_layout.addWidget(self.btn_inline_code)

            # Lists
            btn_item = QPushButton("• List")
            btn_item.setToolTip("Bulleted List (\\begin{itemize})")
            btn_item.clicked.connect(lambda: self._insert_list("itemize"))
            r_layout.addWidget(btn_item)

            btn_enum = QPushButton("1. List")
            btn_enum.setToolTip("Numbered List (\\begin{enumerate})")
            btn_enum.clicked.connect(lambda: self._insert_list("enumerate"))
            r_layout.addWidget(btn_enum)

            # Math buttons
            btn_inline_math = QPushButton("$...$")
            btn_inline_math.setToolTip("Inline Math ($...$)")
            btn_inline_math.clicked.connect(lambda: self._wrap_selection("$", "$"))
            r_layout.addWidget(btn_inline_math)

            btn_disp_math = QPushButton("\\[ \\]")
            btn_disp_math.setToolTip("Display Math (\\[...\\])")
            btn_disp_math.clicked.connect(self._insert_display_math)
            r_layout.addWidget(btn_disp_math)

            btn_eq_env = QPushButton("∑ Eq")
            btn_eq_env.setToolTip("Equation Environment (\\begin{equation})")
            btn_eq_env.clicked.connect(self._insert_equation_env)
            r_layout.addWidget(btn_eq_env)

            # Math tools dropdown (single source of truth shared with _insert_math_tool)
            self.cb_math = QComboBox()
            self.cb_math.addItems([label for label, _ in self.MATH_TOOL_ENTRIES])
            self.cb_math.activated.connect(self._insert_math_tool)
            r_layout.addWidget(self.cb_math)

            # Quick Greek & Math Symbols combo
            self.cb_quick_symbols = QComboBox()
            self._init_quick_symbols_dropdown()
            self.cb_quick_symbols.activated.connect(self._insert_quick_symbol)
            r_layout.addWidget(self.cb_quick_symbols)

            # Unified 360+ 12-Category Symbol Picker button
            self.btn_symbol_picker = QPushButton("Ω Symbols")
            self.btn_symbol_picker.setObjectName("LatexSymbolPickerBtn")
            self.btn_symbol_picker.setToolTip("Open Unified 360+ 12-Category Symbol Picker (inserts LaTeX commands)")
            self.btn_symbol_picker.clicked.connect(lambda _c=False: self.open_symbol_picker(show_modal=True))
            r_layout.addWidget(self.btn_symbol_picker)

            # Insert Academic Items
            btn_cite = QPushButton("📎 \\cite")
            btn_cite.setToolTip("Insert Citation (\\cite{key})")
            btn_cite.clicked.connect(self.request_citation_picker.emit)
            r_layout.addWidget(btn_cite)

            btn_ref = QPushButton("🏷️ \\ref")
            btn_ref.setToolTip("Insert Cross-Reference (\\ref{...})")
            btn_ref.clicked.connect(self._insert_ref)
            r_layout.addWidget(btn_ref)

            btn_fig = QPushButton("🖼️ Figure")
            btn_fig.setToolTip("Insert Overleaf Figure / Subfigures")
            btn_fig.clicked.connect(self._show_figure_dialog)
            r_layout.addWidget(btn_fig)

            btn_table = QPushButton("▦ Table")
            btn_table.setToolTip("Create or Correct LaTeX Table")
            btn_table.clicked.connect(self._show_table_dialog)
            r_layout.addWidget(btn_table)

            self.btn_code_block = QPushButton("💻 Code Block")
            self.btn_code_block.setObjectName("LatexCodeBlockBtn")
            self.btn_code_block.setToolTip("Insert 10 pt Monospace Code Block (\\begin{lstlisting}, 40+ Languages)")
            self.btn_code_block.clicked.connect(lambda _c=False: self.insert_code_block())
            r_layout.addWidget(self.btn_code_block)

            btn_fn = QPushButton("🦶 Note")
            btn_fn.setToolTip("Insert Footnote (\\footnote{...})")
            btn_fn.clicked.connect(self._insert_footnote)
            r_layout.addWidget(btn_fn)

            btn_find = QPushButton("🔍 Find")
            btn_find.setToolTip("Find & Replace (Ctrl+F / Ctrl+H)")
            btn_find.clicked.connect(lambda: self.open_find(False))
            r_layout.addWidget(btn_find)

            self.btn_readability = QPushButton("📊 Readability")
            self.btn_readability.setCheckable(True)
            self.btn_readability.setToolTip("Toggle Hemingway / Style Readability Overlay")
            self.btn_readability.toggled.connect(self.set_readability_overlay)
            r_layout.addWidget(self.btn_readability)

            self.btn_spellcheck = QPushButton("✓ Spell")
            self.btn_spellcheck.setCheckable(True)
            self.btn_spellcheck.setToolTip("Toggle Live Inline Spellcheck")
            self.btn_spellcheck.toggled.connect(self.set_spellcheck_enabled)
            r_layout.addWidget(self.btn_spellcheck)

            self.btn_comment = QPushButton("💬 Comment")
            self.btn_comment.setToolTip("Add Margin Comment at Current Line / Selection")
            self.btn_comment.clicked.connect(self._prompt_add_comment)
            r_layout.addWidget(self.btn_comment)

            r_layout.addStretch()

            btn_pkgs = QPushButton("📦 Packages")
            btn_pkgs.setToolTip("Browse & Manage 40+ Standard Overleaf Libraries")
            btn_pkgs.clicked.connect(self._show_library_catalog)
            r_layout.addWidget(btn_pkgs)

            btn_tmpls = QPushButton("📄 Templates")
            btn_tmpls.setToolTip("Choose Publication Template (IEEE, ACM, Nature, LNCS, Beamer, Thesis)")
            btn_tmpls.clicked.connect(self._show_template_picker)
            r_layout.addWidget(btn_tmpls)

            self.ribbon_scroll.setWidget(self.ribbon_bar)
            self._main_layout.addWidget(self.ribbon_scroll)

            # Editor (created before FindReplaceBar so bar attaches cleanly)
            self.editor = QPlainTextEdit()
            self._apply_editor_font()
            try:
                self.editor.document().setDocumentMargin(10)
            except Exception as exc:
                log_suppressed(_logger, "Failed setting LaTeX editor document margin", exc)
            self.editor.setPlaceholderText("Write your complete Overleaf-compatible LaTeX manuscript here (type / for slash commands)...")
            self.highlighter = LaTeXSyntaxHighlighter(self.editor.document(), dark=self._is_dark_theme)
            self.editor.textChanged.connect(self._on_text_modified)
            self.editor.cursorPositionChanged.connect(self._on_cursor_moved)
            self._init_completer()

            # Inline Find & Replace Bar
            self.find_bar = None
            frb_cls = _resolve_find_replace_bar()
            if frb_cls is not None:
                try:
                    self.find_bar = frb_cls(editor=self.editor, parent=self)
                    self._main_layout.addWidget(self.find_bar)
                except Exception:
                    self.find_bar = None

            # ---------------------------------------------------------
            # Central Splitter: Collapsible TeX File Tree | Editor | Preview/PDF/Log
            # ---------------------------------------------------------
            self.splitter = QSplitter(Qt.Orientation.Horizontal)

            # Collapsible Left Multi-File TeX Project Explorer
            self.file_explorer_panel = QWidget()
            self.file_explorer_panel.setObjectName("LatexFileExplorer")
            fe_layout = QVBoxLayout(self.file_explorer_panel)
            fe_layout.setContentsMargins(4, 4, 4, 4)
            fe_layout.setSpacing(4)
            fe_hdr = QHBoxLayout()
            self.lbl_files_hdr = QLabel("<b>TeX Files</b>")
            btn_refresh_files = QPushButton("↻")
            btn_refresh_files.setFixedWidth(24)
            btn_refresh_files.setToolTip("Refresh multi-file TeX project tree")
            btn_refresh_files.clicked.connect(self.refresh_project_files)
            fe_hdr.addWidget(self.lbl_files_hdr)
            fe_hdr.addStretch()
            fe_hdr.addWidget(btn_refresh_files)
            fe_layout.addLayout(fe_hdr)
            self.file_list = QListWidget()
            self.file_list.itemClicked.connect(self._on_file_item_clicked)
            fe_layout.addWidget(self.file_list)
            self.file_explorer_panel.setMinimumWidth(140)
            self.file_explorer_panel.setMaximumWidth(280)
            self.file_explorer_panel.hide()
            self.splitter.addWidget(self.file_explorer_panel)

            self.splitter.addWidget(self.editor)

            # Right Preview Container with KaTeX Live / PDF Pages / Raw .log Mode Switcher
            self.preview_container = QWidget()
            self.preview_container.setObjectName("LatexPreviewContainer")
            pv_layout = QVBoxLayout(self.preview_container)
            pv_layout.setContentsMargins(0, 0, 0, 0)
            pv_layout.setSpacing(0)

            self.preview_mode_bar = QWidget()
            self.preview_mode_bar.setObjectName("LatexPreviewModeBar")
            pm_layout = QHBoxLayout(self.preview_mode_bar)
            pm_layout.setContentsMargins(6, 3, 6, 3)
            pm_layout.setSpacing(4)
            self.btn_mode_html = QPushButton("⚡ Live HTML")
            self.btn_mode_html.setCheckable(True)
            self.btn_mode_html.setChecked(True)
            self.btn_mode_html.clicked.connect(lambda: self.set_preview_pane_mode("html"))
            self.btn_mode_pdf = QPushButton("📄 PDF Pages")
            self.btn_mode_pdf.setCheckable(True)
            self.btn_mode_pdf.clicked.connect(lambda: self.set_preview_pane_mode("pdf"))
            self.btn_mode_log = QPushButton("📜 Raw .log")
            self.btn_mode_log.setCheckable(True)
            self.btn_mode_log.clicked.connect(lambda: self.set_preview_pane_mode("log"))
            pm_layout.addWidget(self.btn_mode_html)
            pm_layout.addWidget(self.btn_mode_pdf)
            pm_layout.addWidget(self.btn_mode_log)
            pm_layout.addStretch()
            pv_layout.addWidget(self.preview_mode_bar)

            self.preview_stack = QStackedWidget()

            # Stack Page 0: KaTeX Live HTML Preview
            self.preview_view = QTextBrowser()
            self.preview_view.setOpenExternalLinks(True)
            self.preview_stack.addWidget(self.preview_view)

            # Stack Page 1: Embedded PDF Page Viewer + SyncTeX controls
            self.pdf_page_widget = QWidget()
            pdf_layout = QVBoxLayout(self.pdf_page_widget)
            pdf_layout.setContentsMargins(6, 6, 6, 6)
            pdf_layout.setSpacing(4)
            pdf_nav = QHBoxLayout()
            self.btn_pdf_prev = QPushButton("◀ Prev")
            self.btn_pdf_prev.clicked.connect(lambda: self.show_pdf_page(max(1, self._current_pdf_page - 1)))
            self.lbl_pdf_page = QLabel("Page 1")
            self.btn_pdf_next = QPushButton("Next ▶")
            self.btn_pdf_next.clicked.connect(lambda: self.show_pdf_page(self._current_pdf_page + 1))
            self.btn_synctex_jump = QPushButton("🎯 SyncTeX")
            self.btn_synctex_jump.setToolTip("Jump PDF page to current source line via SyncTeX")
            self.btn_synctex_jump.clicked.connect(self.sync_cursor_to_pdf_page)
            pdf_nav.addWidget(self.btn_pdf_prev)
            pdf_nav.addWidget(self.lbl_pdf_page)
            pdf_nav.addWidget(self.btn_pdf_next)
            pdf_nav.addStretch()
            pdf_nav.addWidget(self.btn_synctex_jump)
            pdf_layout.addLayout(pdf_nav)

            self.pdf_scroll = QScrollArea()
            self.pdf_scroll.setWidgetResizable(True)
            self.lbl_pdf_canvas = QLabel("Compile with local TeX or attach a compiled PDF to view pages here.")
            self.lbl_pdf_canvas.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.lbl_pdf_canvas.setWordWrap(True)
            self.pdf_scroll.setWidget(self.lbl_pdf_canvas)
            pdf_layout.addWidget(self.pdf_scroll)
            self.preview_stack.addWidget(self.pdf_page_widget)

            # Stack Page 2: Raw TeX Compiler .log Drawer
            self.log_viewer = QPlainTextEdit()
            self.log_viewer.setReadOnly(True)
            self.log_viewer.setPlaceholderText("Raw TeX compiler .log output will appear here after compilation.")
            log_font = QFont("Consolas", 10)
            log_font.setStyleHint(QFont.StyleHint.Monospace)
            self.log_viewer.setFont(log_font)
            self.preview_stack.addWidget(self.log_viewer)

            pv_layout.addWidget(self.preview_stack)
            self.splitter.addWidget(self.preview_container)
            self.splitter.setSizes([0, 600, 500])
            self._main_layout.addWidget(self.splitter)

            # ---------------------------------------------------------
            # Bottom Overleaf Diagnostics Drawer
            # ---------------------------------------------------------
            self.diagnostics_drawer = DiagnosticsDrawerWidget(self)
            self.diagnostics_drawer.jump_requested.connect(self.jump_to_line)
            self._main_layout.addWidget(self.diagnostics_drawer)

            # Bottom Status Bar
            self.status_bar_widget = QWidget()
            self.status_bar_widget.setObjectName("LatexStatsBar")
            self.status_bar = QHBoxLayout(self.status_bar_widget)
            self.status_bar.setContentsMargins(8, 3, 8, 3)
            self.lbl_metrics = QLabel("LaTeX: 0 lines • 0 words • 0 equations • 0 figures • 0 tables")
            self.status_bar.addWidget(self.lbl_metrics)
            self.status_bar.addStretch()
            self._main_layout.addWidget(self.status_bar_widget)

            # Coalesce rapid edits into a single 300ms preview + diagnostics refresh
            self.render_timer = QTimer(self)
            self.render_timer.setSingleShot(True)
            self.render_timer.timeout.connect(self._on_debounced_render)

            self.apply_theme(self._is_dark_theme)

        def _apply_editor_font(self) -> None:
            fam = getattr(self, "_font_family", "JetBrains Mono") or "Consolas"
            pt = float(getattr(self, "_font_size", self.DEFAULT_FONT_SIZE))
            font = QFont(fam, int(round(pt)))
            if hasattr(font, "setPointSizeF"):
                font.setPointSizeF(pt)
            self.editor.setFont(font)

        def set_font_family(self, family: str) -> str:
            """Select a commercial-safe SIL OFL 1.1 / system font family for the LaTeX editor."""
            clean = str(family or "").strip() or "JetBrains Mono"
            self._font_family = clean
            if hasattr(self, "cb_font") and self.cb_font is not None:
                self.cb_font.blockSignals(True)
                self.cb_font.setCurrentText(clean)
                self.cb_font.blockSignals(False)
            self._apply_editor_font()
            return self._font_family

        def get_font_family(self) -> str:
            return getattr(self, "_font_family", "JetBrains Mono")

        def set_font_size(self, size: Any) -> float:
            """Apply a standard (8-72 pt) or custom point size to the LaTeX editor."""
            pt = parse_custom_font_size(size, min_pt=4.0, max_pt=200.0)
            self._font_size = pt
            if hasattr(self, "cb_font_size") and self.cb_font_size is not None:
                self.cb_font_size.blockSignals(True)
                self.cb_font_size.setCurrentText(format_font_size_label(pt))
                self.cb_font_size.blockSignals(False)
            self._apply_editor_font()
            return self._font_size

        def get_font_size(self) -> float:
            return float(getattr(self, "_font_size", self.DEFAULT_FONT_SIZE))

        def _on_font_size_changed(self, size_text: str) -> None:
            try:
                self.set_font_size(size_text)
            except ValueError as exc:
                log_suppressed(_logger, f"Ignored invalid LaTeX font size {size_text!r}", exc)

        def insert_inline_code(self, code: Optional[str] = None, language: str = "") -> str:
            """Wrap selection or insert placeholder/text as LaTeX inline code (`\\texttt{...}` / `\\lstinline|...|`)."""
            cursor = self.editor.textCursor()
            if code is not None:
                snippet = format_latex_inline_code(code, language=language)
                cursor.insertText(snippet)
                self.editor.setTextCursor(cursor)
                return snippet
            sel = cursor.selectedText()
            target = sel if sel else "code"
            snippet = format_latex_inline_code(target, language=language)
            cursor.insertText(snippet)
            self.editor.setTextCursor(cursor)
            return snippet

        def open_code_block_dialog(
            self,
            *,
            default_language: str = "python",
            initial_code: str = "",
        ) -> CodeBlockDialog:
            """Instantiate a searchable 40-language CodeBlockDialog configured for LaTeX `lstlisting`."""
            return CodeBlockDialog(
                self,
                mode="latex",
                default_language=default_language,
                initial_code=initial_code,
            )

        def insert_code_block(
            self,
            language: Optional[str] = None,
            code: Optional[str] = None,
        ) -> str:
            """Insert a 10 pt monospace LaTeX `lstlisting` block (opens 40-lang picker if `language` is None)."""
            chosen_lang = language
            chosen_code = code
            if chosen_lang is None:
                dlg = self.open_code_block_dialog(initial_code=chosen_code or "")
                if hasattr(self, "isVisible") and self.isVisible():
                    if dlg.exec() != QDialog.DialogCode.Accepted:
                        return ""
                    chosen_lang = dlg.get_language()
                    chosen_code = dlg.get_code()
                else:
                    chosen_lang = dlg.get_language()
                    chosen_code = chosen_code if chosen_code is not None else (dlg.get_code() or "# Code snippet")
            snippet = format_latex_code_block(
                chosen_code if chosen_code is not None else "# Code snippet\ndef solve():\n    return 42",
                language=chosen_lang,
                font_size_pt=CODE_BLOCK_FONT_SIZE_PT,
            )
            self.insert_text_at_cursor(f"\n{snippet}\n")
            return snippet

        def open_symbol_picker(self, *, show_modal: bool = False) -> SymbolPickerDialog:
            """Open the unified 360+ 12-Category Symbol Picker wired to insert LaTeX macros."""
            dlg = SymbolPickerDialog(self, mode="latex")
            dlg.entry_selected.connect(self.insert_symbol)
            if show_modal and hasattr(dlg, "exec"):
                dlg.exec()
            return dlg

        def insert_symbol(self, entry: Any) -> str:
            """Insert a `SymbolEntry` (or raw LaTeX macro string) into the LaTeX editor."""
            rendered = format_symbol_for_editor(entry, mode="latex")
            if rendered:
                self.insert_text_at_cursor(rendered)
            return rendered

        def _style_autocompile_button(self) -> None:
            t = get_theme_tokens(self._is_dark_theme, mode=getattr(self, "_theme_mode", None))
            if self.auto_compile_enabled:
                self.btn_autocompile.setStyleSheet(
                    f"QPushButton {{ background-color: {t['success']}; color: #ffffff; border: none; "
                    f"border-radius: 5px; padding: 3px 9px; font-size: 11px; font-weight: 600; }} "
                    f"QPushButton:hover {{ opacity: 0.9; }}"
                )
            else:
                self.btn_autocompile.setStyleSheet(
                    f"QPushButton {{ background-color: transparent; color: {t['text_muted']}; border: 1px solid {t['border']}; "
                    f"border-radius: 5px; padding: 3px 9px; font-size: 11px; }} "
                    f"QPushButton:hover {{ background-color: {t['hover_bg']}; color: {t['text']}; }}"
                )

        def _style_diagnostic_pills(self) -> None:
            t = get_theme_tokens(self._is_dark_theme, mode=getattr(self, "_theme_mode", None))
            idle_bg = t["surface_alt"]
            idle_fg = t["text_muted"]
            idle_border = t["border"]
            if hasattr(self, "btn_err_pill"):
                self.btn_err_pill.setText(f"● {self._last_err_count} Errors")
                if self._last_err_count > 0:
                    self.btn_err_pill.setStyleSheet(
                        f"background-color: {t['danger']}; color: #ffffff; font-weight: 600; "
                        f"border: none; border-radius: 10px; padding: 2px 9px; font-size: 11px;"
                    )
                else:
                    self.btn_err_pill.setStyleSheet(
                        f"background-color: {idle_bg}; color: {idle_fg}; border: 1px solid {idle_border}; "
                        f"border-radius: 10px; padding: 2px 9px; font-size: 11px;"
                    )
            if hasattr(self, "btn_warn_pill"):
                self.btn_warn_pill.setText(f"● {self._last_warn_count} Warnings")
                if self._last_warn_count > 0:
                    self.btn_warn_pill.setStyleSheet(
                        f"background-color: {t['warning']}; color: #14171d; font-weight: 600; "
                        f"border: none; border-radius: 10px; padding: 2px 9px; font-size: 11px;"
                    )
                else:
                    self.btn_warn_pill.setStyleSheet(
                        f"background-color: {idle_bg}; color: {idle_fg}; border: 1px solid {idle_border}; "
                        f"border-radius: 10px; padding: 2px 9px; font-size: 11px;"
                    )

        def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
            """Applies cohesive Dark, Light, or Sepia editorial theme across LaTeX header, ribbon, editor, drawer, and preview."""
            self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
            self._is_dark_theme = (self._theme_mode == "dark")
            t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)

            hdr_bg = t["surface"]
            hdr_border = t["divider"]
            hdr_fg = t["text"]
            title_fg = t["accent_hover"] if self._is_dark_theme else t["accent"]
            muted_fg = t["text_muted"]
            ctrl_bg = t["input_bg"]
            ctrl_hover = t["hover_bg"]
            ctrl_border = t["border"]
            pdf_fg = title_fg
            rib_bg = t["surface"]
            rib_border = t["divider"]
            rib_fg = t["text"]
            editor_bg = t["editor_bg"]
            preview_bg = "#faf4e6" if self._theme_mode == "sepia" else ("#0f172a" if self._is_dark_theme else "#ffffff")
            scroll_handle = t["scroll_handle"]

            self.header_scroll.setStyleSheet(
                f"QScrollArea#LatexHeaderScroll {{ background-color: {hdr_bg}; border: none; border-bottom: 1px solid {hdr_border}; }}"
                f"QScrollArea#LatexHeaderScroll QScrollBar:horizontal {{ height: 4px; background: transparent; }}"
                f"QScrollArea#LatexHeaderScroll QScrollBar::handle:horizontal {{ background: {scroll_handle}; border-radius: 2px; }}"
            )
            if hasattr(self.header_scroll, "viewport"):
                try:
                    self.header_scroll.viewport().setStyleSheet(f"background-color: {hdr_bg};")
                except Exception as exc:
                    log_suppressed(_logger, "Failed styling LaTeX header scroll viewport", exc)
            self.header_bar.setStyleSheet(
                f"QWidget#LatexHeaderBar {{ background-color: {hdr_bg}; color: {hdr_fg}; }}"
            )
            self.lbl_title.setStyleSheet(
                f"font-weight: 600; color: {title_fg}; font-size: 12px; margin-left: 2px; background: transparent;"
            )
            self.lbl_eng.setStyleSheet(f"color: {muted_fg}; font-size: 11px; background: transparent;")
            self.btn_menu.setStyleSheet(
                f"QToolButton {{ background-color: transparent; color: {hdr_fg}; font-weight: 600; "
                f"border: 1px solid {ctrl_border}; border-radius: 5px; padding: 3px 9px; font-size: 11px; }} "
                f"QToolButton:hover {{ background-color: {ctrl_hover}; }}"
            )
            if hasattr(self, "btn_toggle_files"):
                self.btn_toggle_files.setStyleSheet(
                    f"QPushButton {{ background-color: transparent; color: {hdr_fg}; border: 1px solid {ctrl_border}; "
                    f"border-radius: 5px; padding: 3px 8px; font-size: 11px; }} "
                    f"QPushButton:hover {{ background-color: {ctrl_hover}; }} "
                    f"QPushButton:checked {{ background-color: {t['accent']}; color: #ffffff; border-color: {t['accent']}; }}"
                )
            combo_qss = (
                f"QComboBox {{ background-color: {ctrl_bg}; color: {hdr_fg}; border: 1px solid {ctrl_border}; "
                f"border-radius: 5px; padding: 2px 7px; font-size: 11px; max-height: 25px; }}"
            )
            self.cb_engine.setStyleSheet(combo_qss)
            self.cb_view.setStyleSheet(combo_qss)
            self.btn_sync.setStyleSheet(
                f"QPushButton {{ background-color: transparent; color: {hdr_fg}; border: 1px solid {ctrl_border}; "
                f"border-radius: 5px; padding: 3px 8px; font-size: 11px; }} "
                f"QPushButton:hover {{ background-color: {ctrl_hover}; }}"
            )
            self.btn_download_pdf.setStyleSheet(
                f"QPushButton {{ background-color: transparent; color: {pdf_fg}; border: 1px solid {ctrl_border}; "
                f"font-weight: 600; border-radius: 5px; padding: 3px 9px; font-size: 11px; }} "
                f"QPushButton:hover {{ background-color: {ctrl_hover}; }}"
            )
            self._style_autocompile_button()
            self._style_diagnostic_pills()

            self.ribbon_scroll.setStyleSheet(
                f"QScrollArea#LatexRibbonScroll {{ background-color: {rib_bg}; border: none; border-bottom: 1px solid {rib_border}; }}"
                f"QScrollArea#LatexRibbonScroll QScrollBar:horizontal {{ height: 4px; background: transparent; }}"
                f"QScrollArea#LatexRibbonScroll QScrollBar::handle:horizontal {{ background: {scroll_handle}; border-radius: 2px; }}"
            )
            if hasattr(self.ribbon_scroll, "viewport"):
                try:
                    self.ribbon_scroll.viewport().setStyleSheet(f"background-color: {rib_bg};")
                except Exception as exc:
                    log_suppressed(_logger, "Failed styling LaTeX ribbon scroll viewport", exc)
            self.ribbon_bar.setStyleSheet(
                f"QWidget#LatexRibbonBar {{ background-color: {rib_bg}; color: {rib_fg}; }}"
                f"QWidget#LatexRibbonBar QPushButton {{ background-color: transparent; color: {muted_fg}; "
                f"border: 1px solid transparent; border-radius: 5px; padding: 3px 7px; font-size: 11px; font-weight: 500; max-height: 24px; }}"
                f"QWidget#LatexRibbonBar QPushButton:hover {{ background-color: {ctrl_hover}; color: {rib_fg}; border-color: {ctrl_border}; }}"
                f"QWidget#LatexRibbonBar QComboBox {{ background-color: {ctrl_bg}; color: {rib_fg}; "
                f"border: 1px solid {ctrl_border}; border-radius: 5px; padding: 2px 7px; font-size: 11px; max-height: 24px; }}"
            )
            self.editor.setStyleSheet(
                f"QPlainTextEdit {{ background-color: {editor_bg}; color: {rib_fg}; border: none; padding: 14px 20px; "
                f"selection-background-color: {t['selection_bg']}; selection-color: {t['selection_text']}; }}"
            )
            self.preview_view.setStyleSheet(
                f"QTextBrowser {{ background-color: {preview_bg}; color: {rib_fg}; border: none; }}"
            )
            if hasattr(self, "file_explorer_panel"):
                self.file_explorer_panel.setStyleSheet(
                    f"QWidget#LatexFileExplorer {{ background-color: {rib_bg}; color: {rib_fg}; border-right: 1px solid {rib_border}; }}"
                    f"QListWidget {{ background-color: {editor_bg}; color: {rib_fg}; border: 1px solid {rib_border}; }}"
                )
            if hasattr(self, "preview_mode_bar"):
                self.preview_mode_bar.setStyleSheet(
                    f"QWidget#LatexPreviewModeBar {{ background-color: {rib_bg}; border-bottom: 1px solid {rib_border}; }}"
                    f"QWidget#LatexPreviewModeBar QPushButton {{ background-color: transparent; color: {muted_fg}; "
                    f"border: 1px solid transparent; border-radius: 5px; padding: 2px 8px; font-size: 11px; }}"
                    f"QWidget#LatexPreviewModeBar QPushButton:hover {{ background-color: {ctrl_hover}; color: {rib_fg}; }}"
                    f"QWidget#LatexPreviewModeBar QPushButton:checked {{ background-color: {t['accent_subtle']}; color: {t['selection_text']}; border-color: {ctrl_border}; }}"
                )
            if hasattr(self, "log_viewer"):
                self.log_viewer.setStyleSheet(
                    f"QPlainTextEdit {{ background-color: {editor_bg}; color: {rib_fg}; border: none; padding: 12px 16px; }}"
                )
            self.status_bar_widget.setStyleSheet(
                f"QWidget#LatexStatsBar {{ background-color: {hdr_bg}; border-top: 1px solid {hdr_border}; }}"
            )
            self.lbl_metrics.setStyleSheet(f"color: {muted_fg}; font-size: 11px; background: transparent;")

            if hasattr(self, "highlighter") and hasattr(self.highlighter, "set_dark_mode"):
                ed_blocked = (
                    self.editor.blockSignals(True)
                    if hasattr(self, "editor") and callable(getattr(self.editor, "blockSignals", None))
                    else None
                )
                try:
                    self.highlighter.set_dark_mode(self._is_dark_theme)
                finally:
                    if ed_blocked is not None:
                        self.editor.blockSignals(ed_blocked)
            if hasattr(self, "diagnostics_drawer") and hasattr(self.diagnostics_drawer, "apply_theme"):
                try:
                    self.diagnostics_drawer.apply_theme(self._is_dark_theme, mode=self._theme_mode)
                except TypeError:
                    self.diagnostics_drawer.apply_theme(self._is_dark_theme)
            if self.find_bar is not None and hasattr(self.find_bar, "apply_theme"):
                try:
                    self.find_bar.apply_theme(self._is_dark_theme, mode=self._theme_mode)
                except TypeError:
                    self.find_bar.apply_theme(self._is_dark_theme)
                except Exception as exc:
                    log_suppressed(_logger, "Failed applying theme to LaTeX find bar", exc)

            self._update_preview()
            self._refresh_editor_decorations()

        def open_find(self, show_replace: bool = False) -> None:
            """Opens inline Find & Replace bar attached to the LaTeX source editor."""
            if self.find_bar is None:
                frb_cls = _resolve_find_replace_bar()
                if frb_cls is not None:
                    try:
                        self.find_bar = frb_cls(editor=self.editor, parent=self)
                        self._main_layout.insertWidget(2, self.find_bar)
                        if hasattr(self.find_bar, "apply_theme"):
                            self.find_bar.apply_theme(self._is_dark_theme)
                    except Exception:
                        self.find_bar = None
            if self.find_bar is not None and hasattr(self.find_bar, "open_find"):
                self.find_bar.open_find(show_replace=show_replace)

        def zoom_in(self, step: int = 1) -> int:
            self._font_size = float(min(self.MAX_FONT_SIZE, int(round(self._font_size)) + max(1, int(step))))
            self._apply_editor_font()
            return int(round(self._font_size))

        def zoom_out(self, step: int = 1) -> int:
            self._font_size = float(max(self.MIN_FONT_SIZE, int(round(self._font_size)) - max(1, int(step))))
            self._apply_editor_font()
            return int(round(self._font_size))

        def zoom_reset(self) -> int:
            self._font_size = float(self.DEFAULT_FONT_SIZE)
            self._apply_editor_font()
            return int(round(self._font_size))

        def undo(self) -> None:
            self.editor.undo()

        def redo(self) -> None:
            self.editor.redo()

        def cut(self) -> None:
            self.editor.cut()

        def copy(self) -> None:
            self.editor.copy()

        def paste(self) -> None:
            self.editor.paste()

        def select_all(self) -> None:
            self.editor.selectAll()

        def _init_completer(self) -> None:
            try:
                self._completer_model = QStringListModel([], self)
                self._completer = QCompleter(self._completer_model, self)
                self._completer.setWidget(self.editor)
                self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
                if hasattr(QCompleter, "CompletionMode"):
                    self._completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
                self._completer.activated.connect(self.apply_completion)
                self.sc_autocomplete = QShortcut(QKeySequence("Ctrl+Space"), self)
                if hasattr(Qt, "ShortcutContext"):
                    self.sc_autocomplete.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                self.sc_autocomplete.activated.connect(self.trigger_autocomplete)
            except Exception:
                self._completer = None
                self._completer_model = None

        def set_typewriter_mode(self, enabled: bool) -> None:
            """Enable or disable center-locked typewriter scrolling on the LaTeX editor."""
            self._typewriter_mode = bool(enabled)
            if hasattr(self.editor, "setCenterOnScroll"):
                try:
                    self.editor.setCenterOnScroll(self._typewriter_mode)
                except Exception as exc:
                    log_suppressed(_logger, "Failed toggling centerOnScroll for LaTeX typewriter mode", exc)
            if self._typewriter_mode:
                self._on_typewriter_cursor_moved()

        def is_typewriter_mode(self) -> bool:
            return bool(self._typewriter_mode)

        def _on_typewriter_cursor_moved(self) -> None:
            if self._typewriter_mode:
                center_cursor_in_viewport(self.editor)

        def _on_cursor_moved(self) -> None:
            self._on_typewriter_cursor_moved()
            if self._focus_dimming_mode != "off":
                self._refresh_editor_decorations()

        # ------------------------------------------------------------------
        # Multi-File TeX Project Explorer, Preview Modes, Readability & Spell
        # ------------------------------------------------------------------

        def set_project_dir(self, base_dir: Optional[str], root_filename: str = "main.tex") -> Dict[str, Any]:
            """Bind multi-file TeX explorer, image autocomplete, spellcheck, and review comments to `base_dir`."""
            self._project_dir = os.path.abspath(base_dir) if base_dir else None
            self._root_filename = str(root_filename or "main.tex")
            self._current_file_rel_path = self._root_filename
            self._linter = ReadabilityStyleLinter(project_root=self._project_dir)
            self._spellchecker = OfflineSpellChecker(project_root=self._project_dir, load_system_dict=True)
            self._review_manager = ReviewManager(self._project_dir) if self._project_dir else None
            return self.refresh_project_files()

        def refresh_project_files(self) -> Dict[str, Any]:
            """Re-parse the multi-file TeX project tree and update the left file explorer panel."""
            if not self._project_dir:
                self._project_tree = {}
                self._project_files = []
                if hasattr(self, "file_list"):
                    self.file_list.clear()
                return {}
            self._project_tree = parse_tex_project_tree(
                self.editor.toPlainText(),
                self._project_dir,
                root_filename=self._root_filename,
            )
            self._project_files = flatten_tex_project_tree(self._project_tree)
            if hasattr(self, "file_list"):
                self.file_list.clear()
                for entry in self._project_files:
                    indent = "  " * int(entry.get("depth", 0))
                    icon = "📚" if entry.get("kind") == "bibliography" else "📄"
                    suffix = " (missing)" if not entry.get("exists", True) else ""
                    item = QListWidgetItem(f"{indent}{icon} {entry['rel_path']}{suffix}")
                    item.setData(Qt.ItemDataRole.UserRole, entry["rel_path"])
                    self.file_list.addItem(item)
            return self._project_tree

        def toggle_file_explorer(self, visible: Optional[bool] = None) -> bool:
            """Show or hide the collapsible left TeX file explorer panel."""
            if not hasattr(self, "file_explorer_panel"):
                return False
            target = (not self.file_explorer_panel.isVisible()) if visible is None else bool(visible)
            self.file_explorer_panel.setVisible(target)
            if hasattr(self, "btn_toggle_files"):
                self.btn_toggle_files.blockSignals(True)
                self.btn_toggle_files.setChecked(target)
                self.btn_toggle_files.blockSignals(False)
            if target:
                self.refresh_project_files()
                self.splitter.setSizes([190, 560, 450])
            else:
                self.splitter.setSizes([0, 600, 500])
            return target

        def _on_file_item_clicked(self, item: QListWidgetItem) -> None:
            rel_path = item.data(Qt.ItemDataRole.UserRole)
            if rel_path:
                self.open_subfile(str(rel_path))

        def open_subfile(self, rel_path: str) -> bool:
            """Safely open a sub-file inside `self._project_dir` (blocked against path traversal)."""
            if not self._project_dir or not rel_path:
                return False
            try:
                safe_abs = PathSecurity.safe_join(self._project_dir, rel_path)
            except SecurityError:
                return False
            if not os.path.isfile(safe_abs):
                return False
            try:
                with open(safe_abs, "r", encoding="utf-8", errors="replace") as fh:
                    content = fh.read()
            except OSError:
                return False
            self._current_file_rel_path = os.path.relpath(safe_abs, self._project_dir).replace("\\", "/")
            self.set_text(content)
            self.file_opened.emit(self._current_file_rel_path)
            return True

        def set_preview_pane_mode(self, mode: str) -> str:
            """Switch the right pane between `'html'` (KaTeX Live), `'pdf'` (PDF Pages), and `'log'` (Raw .log)."""
            norm = str(mode or "html").strip().lower()
            if norm not in ("html", "pdf", "log"):
                raise ValueError(f"Invalid preview pane mode {mode!r}; expected 'html', 'pdf', or 'log'")
            self._preview_pane_mode = norm
            idx_map = {"html": 0, "pdf": 1, "log": 2}
            if hasattr(self, "preview_stack"):
                self.preview_stack.setCurrentIndex(idx_map[norm])
            for key, btn_name in (("html", "btn_mode_html"), ("pdf", "btn_mode_pdf"), ("log", "btn_mode_log")):
                btn = getattr(self, btn_name, None)
                if btn is not None:
                    btn.blockSignals(True)
                    btn.setChecked(key == norm)
                    btn.blockSignals(False)
            if norm == "pdf" and self._last_pdf_path:
                self.show_pdf_page(self._current_pdf_page)
            elif norm == "log" and hasattr(self, "log_viewer"):
                self.log_viewer.setPlainText(self._last_compile_log or "(No compiler log recorded yet.)")
            return self._preview_pane_mode

        def get_preview_pane_mode(self) -> str:
            return self._preview_pane_mode

        def set_compiled_artifacts(
            self,
            pdf_path: Optional[str] = None,
            log_text: str = "",
            synctex_path: Optional[str] = None,
        ) -> None:
            """Attach compiled PDF, raw `.log`, and optional `.synctex(.gz)` artifacts to the preview pane."""
            self._last_pdf_path = pdf_path
            self._last_compile_log = str(log_text or "")
            if hasattr(self, "log_viewer"):
                self.log_viewer.setPlainText(self._last_compile_log)
            if synctex_path and os.path.isfile(synctex_path):
                self._last_synctex_mapping = parse_synctex_mapping(synctex_path)
            if pdf_path and self._preview_pane_mode == "pdf":
                self.show_pdf_page(self._current_pdf_page)

        def show_pdf_page(self, page_num: int = 1) -> Dict[str, Any]:
            """Render and display page `page_num` of the latest compiled PDF inside the PDF Pages viewer."""
            self._current_pdf_page = max(1, int(page_num))
            if hasattr(self, "lbl_pdf_page"):
                self.lbl_pdf_page.setText(f"Page {self._current_pdf_page}")
            if not self._last_pdf_path:
                res = {
                    "success": False,
                    "image_path": None,
                    "page": self._current_pdf_page,
                    "renderer": "none",
                    "message": "No compiled PDF available yet.",
                }
                if hasattr(self, "lbl_pdf_canvas"):
                    self.lbl_pdf_canvas.setText(res["message"])
                return res
            res = render_pdf_page_image(self._last_pdf_path, self._current_pdf_page)
            if hasattr(self, "lbl_pdf_canvas"):
                if res["success"] and res["image_path"]:
                    pix = QPixmap(res["image_path"])
                    if not pix.isNull():
                        self.lbl_pdf_canvas.setPixmap(pix)
                        self.lbl_pdf_canvas.setText("")
                    else:
                        self.lbl_pdf_canvas.setText(res["message"])
                else:
                    self.lbl_pdf_canvas.setText(res["message"])
            return res

        def sync_cursor_to_pdf_page(self) -> Optional[int]:
            """Map current editor cursor line via SyncTeX to its PDF page and jump PDF viewer."""
            if not self._last_synctex_mapping:
                return None
            full_text = self.editor.toPlainText()
            try:
                pos = self.editor.textCursor().position()
            except Exception:
                pos = 0
            line_no = full_text[:pos].count("\n") + 1
            page = synctex_source_to_page(self._last_synctex_mapping, self._current_file_rel_path, line_no)
            if page is not None:
                self.set_preview_pane_mode("pdf")
                self.show_pdf_page(page)
            return page

        def set_focus_dimming(self, mode: str) -> str:
            norm = str(mode or "off").strip().lower()
            if norm not in ("off", "sentence", "paragraph"):
                raise ValueError(f"Invalid focus dimming mode {mode!r}")
            self._focus_dimming_mode = norm
            self._refresh_editor_decorations()
            return self._focus_dimming_mode

        def get_focus_dimming(self) -> str:
            return self._focus_dimming_mode

        def set_readability_overlay(self, enabled: bool) -> bool:
            self._readability_overlay_enabled = bool(enabled)
            if hasattr(self, "btn_readability"):
                self.btn_readability.blockSignals(True)
                self.btn_readability.setChecked(self._readability_overlay_enabled)
                self.btn_readability.blockSignals(False)
            self._refresh_editor_decorations()
            return self._readability_overlay_enabled

        def is_readability_overlay_enabled(self) -> bool:
            return bool(self._readability_overlay_enabled)

        def get_readability_report(
            self,
            *,
            spelling_standard: Optional[str] = None,
            custom_rules: Optional[Dict[str, Any]] = None,
            full_project_text: Optional[str] = None,
        ) -> Dict[str, Any]:
            report = self._linter.analyze_text(
                self.editor.toPlainText(),
                spelling_standard=spelling_standard,
                custom_rules=custom_rules,
                full_project_text=full_project_text,
            )
            self._last_readability_report = report
            return report

        def set_spellcheck_enabled(self, enabled: bool) -> bool:
            self._spellcheck_enabled = bool(enabled)
            if hasattr(self, "btn_spellcheck"):
                self.btn_spellcheck.blockSignals(True)
                self.btn_spellcheck.setChecked(self._spellcheck_enabled)
                self.btn_spellcheck.blockSignals(False)
            self._refresh_editor_decorations()
            return self._spellcheck_enabled

        def is_spellcheck_enabled(self) -> bool:
            return bool(self._spellcheck_enabled)

        def get_spellcheck_issues(self) -> List[Dict[str, Any]]:
            return self._spellchecker.check_text(self.editor.toPlainText())

        def apply_slash_command(self, cmd: str) -> bool:
            snippet = expand_slash_command(cmd, mode="latex")
            if snippet is None:
                return False
            self.insert_text_at_cursor(snippet)
            return True

        def add_margin_comment(
            self,
            text: str,
            author: str = "Author",
            *,
            doc_id: Optional[str] = None,
            quote: Optional[str] = None,
            line_no: Optional[int] = None,
        ) -> ReviewComment:
            full_text = self.editor.toPlainText()
            target_doc = str(doc_id or self._current_file_rel_path or "main.tex")
            resolved_quote = quote
            resolved_line = line_no
            try:
                cursor = self.editor.textCursor()
                if resolved_quote is None and cursor.hasSelection():
                    resolved_quote = cursor.selectedText().replace("\u2029", "\n")
                if resolved_line is None:
                    resolved_line = full_text[:cursor.position()].count("\n") + 1
            except Exception:
                if resolved_quote is None:
                    resolved_quote = ""
                if resolved_line is None:
                    resolved_line = 1
            resolved_quote = str(resolved_quote or "")
            resolved_line = max(1, int(resolved_line or 1))
            if self._review_manager is not None:
                comment = self._review_manager.add_comment(
                    doc_id=target_doc,
                    author=author,
                    text=text,
                    quote=resolved_quote,
                    line_no=resolved_line,
                )
            else:
                comment = ReviewComment(
                    id=f"cmt_{len(self._local_comments) + 1:04d}",
                    doc_id=target_doc,
                    author=author,
                    text=text,
                    quote=resolved_quote,
                    line_no=resolved_line,
                )
                self._local_comments.append(comment)
            self.comment_added.emit(comment)
            self.request_add_comment.emit(resolved_quote, resolved_line)
            return comment

        def get_margin_comments(self, doc_id: Optional[str] = None) -> List[ReviewComment]:
            target_doc = doc_id if doc_id is not None else self._current_file_rel_path
            if self._review_manager is not None:
                return self._review_manager.list_comments(doc_id=target_doc)
            return [c for c in self._local_comments if c.doc_id == target_doc]

        def _prompt_add_comment(self) -> None:
            full_text = self.editor.toPlainText()
            quote = ""
            line_no = 1
            try:
                cursor = self.editor.textCursor()
                if cursor.hasSelection():
                    quote = cursor.selectedText().replace("\u2029", "\n")
                line_no = full_text[:cursor.position()].count("\n") + 1
            except Exception as exc:
                log_suppressed(_logger, "Failed reading cursor selection for LaTeX margin comment", exc)
            self.request_add_comment.emit(quote, line_no)
            try:
                note, ok = QInputDialog.getText(self, "Add Margin Comment", f"Comment for line {line_no}:")
                if ok and note.strip():
                    self.add_margin_comment(note.strip(), quote=quote, line_no=line_no)
            except Exception as exc:
                log_suppressed(_logger, "Failed prompting for LaTeX margin comment", exc)

        def _refresh_editor_decorations(self) -> None:
            """Apply Focus Dimming + Readability Overlay + Spellcheck wavy underlines via ExtraSelections (preserving LaTeXSyntaxHighlighter)."""
            text = self.editor.toPlainText()
            try:
                pos = self.editor.textCursor().position()
            except Exception:
                pos = len(text)
            self._active_focus_span = compute_focus_span(text, pos, self._focus_dimming_mode)

            report = self.get_readability_report() if self._readability_overlay_enabled else None
            spell_issues = self._spellchecker.check_text(text, include_suggestions=False) if self._spellcheck_enabled else []

            selections = []
            try:
                if self._active_focus_span is not None and text:
                    f_start, f_end = self._active_focus_span
                    dim_fmt = QTextCharFormat()
                    dim_fmt.setForeground(QColor("#475569" if self._is_dark_theme else "#94a3b8"))
                    if f_start > 0:
                        sel = QTextEdit.ExtraSelection()
                        c = self.editor.textCursor()
                        c.setPosition(0)
                        c.setPosition(f_start, QTextCursor.MoveMode.KeepAnchor)
                        sel.cursor = c
                        sel.format = dim_fmt
                        selections.append(sel)
                    if f_end < len(text):
                        sel = QTextEdit.ExtraSelection()
                        c = self.editor.textCursor()
                        c.setPosition(f_end)
                        c.setPosition(len(text), QTextCursor.MoveMode.KeepAnchor)
                        sel.cursor = c
                        sel.format = dim_fmt
                        selections.append(sel)

                if report is not None:
                    for h in report.get("highlights", []):
                        h_start = max(0, min(int(h["start"]), len(text)))
                        h_end = max(h_start, min(int(h["end"]), len(text)))
                        if h_end <= h_start:
                            continue
                        sel = QTextEdit.ExtraSelection()
                        c = self.editor.textCursor()
                        c.setPosition(h_start)
                        c.setPosition(h_end, QTextCursor.MoveMode.KeepAnchor)
                        fmt = QTextCharFormat()
                        bg = QColor(h.get("color", HIGHLIGHT_COLORS.get(h["category"], "#f59e0b")))
                        bg.setAlpha(60 if self._is_dark_theme else 75)
                        fmt.setBackground(bg)
                        fmt.setToolTip(h.get("suggestion", ""))
                        sel.cursor = c
                        sel.format = fmt
                        selections.append(sel)

                if spell_issues:
                    spell_fmt = QTextCharFormat()
                    spell_fmt.setUnderlineColor(QColor("#ef4444"))
                    try:
                        spell_fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
                    except AttributeError:
                        spell_fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
                    for item in spell_issues:
                        s_start = max(0, min(int(item["start"]), len(text)))
                        s_end = max(s_start, min(int(item["end"]), len(text)))
                        if s_end <= s_start:
                            continue
                        sel = QTextEdit.ExtraSelection()
                        c = self.editor.textCursor()
                        c.setPosition(s_start)
                        c.setPosition(s_end, QTextCursor.MoveMode.KeepAnchor)
                        sel.cursor = c
                        sel.format = spell_fmt
                        selections.append(sel)

                self.editor.setExtraSelections(selections)
            except Exception as exc:
                log_suppressed(_logger, "Failed updating LaTeX editor extra selections", exc)

        def trigger_autocomplete(self) -> List[str]:
            """Compute citation, cross-ref, \\begin{}, \\includegraphics{}, \\cmd, and slash completions."""
            full_text = self.editor.toPlainText()
            try:
                cursor = self.editor.textCursor()
                pos = cursor.position() if hasattr(cursor, "position") else len(full_text)
            except Exception:
                pos = len(full_text)
            before = full_text[:pos]
            trigger, prefix, matches = get_completion_candidates(
                before,
                self.references_dict,
                full_text,
                project_dir=self._project_dir,
                enable_slash=True,
            )
            self._completion_context = (trigger, prefix, matches)

            if self._completer is not None and self._completer_model is not None:
                try:
                    if not matches:
                        popup = self._completer.popup()
                        if popup is not None:
                            popup.hide()
                    else:
                        self._completer_model.setStringList(matches)
                        self._completer.setCompletionPrefix("")
                        rect = self.editor.cursorRect()
                        rect.setWidth(240)
                        self._completer.complete(rect)
                except Exception as exc:
                    log_suppressed(_logger, "Failed showing LaTeX autocomplete popup", exc)
            return matches

        def apply_completion(self, candidate: str) -> bool:
            """Insert selected completion candidate at cursor (auto-closing \\end{} and expanding / commands)."""
            if not candidate:
                return False
            trigger, prefix, _ = self._completion_context
            try:
                cursor = self.editor.textCursor()
                if prefix:
                    cursor.movePosition(
                        QTextCursor.MoveOperation.Left,
                        QTextCursor.MoveMode.KeepAnchor,
                        len(prefix),
                    )
                full_text = self.editor.toPlainText()
                end_pos = cursor.selectionEnd() if hasattr(cursor, "selectionEnd") else cursor.position()
                next_ch = full_text[end_pos:end_pos + 1] if 0 <= end_pos < len(full_text) else ""
                if trigger == "/" or candidate.startswith("/"):
                    insertion = expand_slash_command(candidate, mode="latex")
                    if insertion is None:
                        return False
                elif trigger == "\\begin{":
                    insertion = build_environment_snippet(candidate)
                elif trigger == "\\":
                    insertion = candidate
                else:
                    suffix = ""
                    if trigger == "[@" and next_ch not in ("]", ";"):
                        suffix = "]"
                    elif trigger.startswith("\\") and next_ch not in ("}", ","):
                        suffix = "}"
                    insertion = f"{candidate}{suffix}"
                cursor.insertText(insertion)
                self.editor.setTextCursor(cursor)
                self._completion_context = ("", "", [])
                return True
            except Exception:
                return False

        def recompile(self):
            """Manual recompile: updates preview, runs diagnostics, and checks local PDF engine."""
            self._update_preview()
            self._run_diagnostics()
            self._update_metrics()

        def jump_to_line(self, line_number: int):
            """Moves editor cursor directly to specified line and highlights it."""
            if line_number < 1:
                line_number = 1
            doc = self.editor.document()
            block = doc.findBlockByLineNumber(line_number - 1)
            if block.isValid():
                cursor = QTextCursor(block)
                cursor.select(QTextCursor.SelectionType.LineUnderCursor)
                self.editor.setTextCursor(cursor)
                self.editor.centerCursor()
                self.editor.setFocus()

        def set_references(self, refs: Dict[str, str]):
            self.references_dict = refs
            self._update_preview()
            self._run_diagnostics()

        def set_text(self, text: str, *, preserve_undo: bool = False):
            new_text = text if text is not None else ""
            if self.editor.toPlainText() == new_text:
                return
            self.editor.blockSignals(True)
            replaced_via_cursor = False
            if preserve_undo and hasattr(self.editor, "textCursor"):
                try:
                    cursor = self.editor.textCursor()
                    if hasattr(cursor, "beginEditBlock") and hasattr(cursor, "select") and QTextCursor is not None:
                        cursor.beginEditBlock()
                        cursor.select(QTextCursor.SelectionType.Document)
                        cursor.insertText(new_text)
                        cursor.endEditBlock()
                        replaced_via_cursor = True
                except Exception:
                    replaced_via_cursor = False
            if not replaced_via_cursor:
                self.editor.setPlainText(new_text)
            self.editor.blockSignals(False)
            self._update_preview()
            self._run_diagnostics()
            self._update_metrics()

        def get_text(self) -> str:
            return self.editor.toPlainText()

        def insert_text_at_cursor(self, text: str):
            cursor = self.editor.textCursor()
            cursor.insertText(text)
            self.editor.setTextCursor(cursor)

        def load_markdown(self, md_text: str):
            from ..export.exporter import ManuscriptExporter
            tex = ManuscriptExporter.export_latex(md_text)
            self.set_text(tex)

        def _wrap_selection(self, before: str, after: str):
            cursor = self.editor.textCursor()
            sel = cursor.selectedText()
            if sel:
                cursor.insertText(f"{before}{sel}{after}")
            else:
                cursor.insertText(f"{before}{after}")
                cursor.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.MoveAnchor, len(after))
                self.editor.setTextCursor(cursor)

        def _insert_display_math(self):
            self.insert_text_at_cursor("\n\\[\n  E = mc^2\n\\]\n")

        def _insert_equation_env(self):
            eq = "\\begin{equation}\n  T = \\frac{\\hbar c^3}{8\\pi G M k_B}\n\\label{eq:hawking}\n\\end{equation}\n"
            self.insert_text_at_cursor(f"\n{eq}\n")

        MATH_TOOL_ENTRIES = [
            ("∑ Math Tools...", ""),
            ("Fraction (\\frac{a}{b})", "\\frac{numerator}{denominator}"),
            ("Square Root (\\sqrt{x})", "\\sqrt{x}"),
            ("Integral (\\int_a^b)", "\\int_{a}^{b} f(x) \\, dx"),
            ("Summation (\\sum_i^n)", "\\sum_{i=1}^{n} x_i"),
            ("Limit (\\lim_{x \\to 0})", "\\lim_{x \\to 0} f(x)"),
            ("Vector (\\vec{v})", "\\vec{v}"),
            ("Matrix (pmatrix)", "\\begin{pmatrix}\n  a & b \\\\\n  c & d\n\\end{pmatrix}"),
            ("Matrix (bmatrix)", "\\begin{bmatrix}\n  1 & 0 \\\\\n  0 & 1\n\\end{bmatrix}"),
            ("Cases (\\begin{cases})", "\\begin{cases}\n  a & \\text{if } x > 0 \\\\\n  b & \\text{otherwise}\n\\end{cases}"),
            ("Align (\\begin{align})", "\\begin{align}\n  y &= ax + b \\\\\n  z &= cy + d\n\\end{align}"),
        ]

        def _insert_math_tool(self, idx: int):
            if idx <= 0 or idx >= len(self.MATH_TOOL_ENTRIES):
                return
            snippet = self.MATH_TOOL_ENTRIES[idx][1]
            if snippet:
                self.insert_text_at_cursor(f"\n{snippet}\n")
            self.cb_math.setCurrentIndex(0)

        def _insert_structure(self, idx: int):
            if idx == 0:
                return
            cmds = ["", "section", "subsection", "subsubsection", "paragraph", "chapter", "appendix"]
            cmd = cmds[idx]
            if cmd == "appendix":
                self.insert_text_at_cursor("\n\\appendix\n")
            else:
                self._wrap_selection(f"\\{cmd}{{", "}\n")
            self.cb_structure.setCurrentIndex(0)

        def _show_symbol_palette(self):
            self.open_symbol_picker(show_modal=True)

        def _show_library_catalog(self):
            diag = LibraryCatalogDialog(current_text=self.get_text(), parent=self)
            if diag.exec() == QDialog.DialogCode.Accepted:
                updated = diag.get_updated_text()
                if updated != self.get_text():
                    self.set_text(updated)

        def _show_template_picker(self):
            diag = TemplatePickerDialog(self)
            diag.apply_theme(self._is_dark_theme, mode=getattr(self, "_theme_mode", None))
            diag.template_selected.connect(self._load_template_confirm)
            diag.exec()

        def _load_template_confirm(self, code: str):
            if self.get_text().strip():
                reply = QMessageBox.question(
                    self, "Replace Manuscript?",
                    "Loading this template will replace the current manuscript content. Proceed?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                )
                if reply != QMessageBox.StandardButton.Yes:
                    return
            self.set_text(code)

        def _show_figure_dialog(self):
            diag = FigureDialog(self)
            diag.apply_theme(self._is_dark_theme, mode=getattr(self, "_theme_mode", None))
            if diag.exec() == QDialog.DialogCode.Accepted:
                code = diag.get_latex_code()
                self.insert_text_at_cursor(f"\n{code}\n")

        def _show_table_dialog(self):
            cursor = self.editor.textCursor()
            sel = cursor.selectedText().replace("\u2029", "\n")
            diag = TableCorrectionDialog(initial_text=sel, parent=self)
            diag.apply_theme(self._is_dark_theme, mode=getattr(self, "_theme_mode", None))
            if diag.exec() == QDialog.DialogCode.Accepted:
                code = diag.get_latex_code()
                if sel:
                    cursor.insertText(code)
                else:
                    self.insert_text_at_cursor(f"\n{code}\n")

        def _show_document_settings(self):
            diag = DocumentSettingsDialog(self)
            if diag.exec() == QDialog.DialogCode.Accepted:
                new_preamble = diag.get_preamble()
                current_text = self.get_text()
                if "\\begin{document}" in current_text:
                    body = LaTeXPreambleManager.extract_body(current_text)
                    doc_class = diag.cb_class.currentText()
                    font_size = diag.cb_font.currentText()
                    paper = diag.cb_paper.currentText()
                    margins = diag.cb_margin.currentText()
                    updated = LaTeXPreambleManager.wrap_body(
                        body_content=body,
                        title=diag.in_title.text().strip() or "Manuscript",
                        author=diag.in_author.text().strip() or "Author",
                        doc_class=doc_class,
                        font_size=font_size,
                        paper=paper,
                        margins=margins,
                        bib_file="references.bib"
                    )
                    self.set_text(updated)
                else:
                    self.set_text(new_preamble + "\n" + current_text + "\n\\end{document}\n")

        def _emit_send_to_markdown(self):
            text = self.get_text()
            if text.strip():
                self.send_to_markdown.emit(text)

        def _export_pdf_dialog(self):
            engines = OfflinePDFCompiler.detect_available_engines()
            if not engines:
                QMessageBox.information(
                    self, "Offline PDF Engine Notice",
                    "No local TeX compiler (pdflatex, xelatex, or tectonic) was detected on your PATH.\n\n"
                    "Multi-Writer's built-in offline KaTeX HTML preview renderer is running with full math, table, and figure visualization.\n\n"
                    "To generate standalone native PDFs offline, install TeX Live (sudo apt install texlive-full) or MiKTeX or Tectonic."
                )
                return

            path, _ = QFileDialog.getSaveFileName(self, "Export Standalone PDF", "manuscript.pdf", "PDF Files (*.pdf)")
            if not path:
                return

            out_dir = os.path.dirname(path)
            stem = os.path.splitext(os.path.basename(path))[0]
            selected_engine = self.cb_engine.currentText().strip().lower() if hasattr(self, "cb_engine") else None
            if selected_engine and selected_engine not in engines:
                selected_engine = engines[0]
            res = OfflinePDFCompiler.compile(
                self.get_text(),
                engine=selected_engine,
                output_dir=out_dir,
                job_name=stem,
                project_dir=getattr(self, "_project_dir", None),
            )
            self.set_compiled_artifacts(pdf_path=res.pdf_path, log_text=res.log, synctex_path=res.synctex_path)
            if res.success:
                QMessageBox.information(self, "Compilation Successful", f"PDF compiled successfully via {res.engine} in {res.duration:.2f}s:\n{path}")
            else:
                QMessageBox.warning(self, "Compilation Failed", f"TeX compilation failed via {res.engine}:\n\n{res.log[:1000]}")

        def _init_quick_symbols_dropdown(self):
            items = [
                ("Special / Greek...", ""),
                # Greek Lowercase
                ("α (alpha)", r"\alpha "),
                ("β (beta)", r"\beta "),
                ("γ (gamma)", r"\gamma "),
                ("δ (delta)", r"\delta "),
                ("ε (epsilon)", r"\epsilon "),
                ("θ (theta)", r"\theta "),
                ("λ (lambda)", r"\lambda "),
                ("μ (mu)", r"\mu "),
                ("π (pi)", r"\pi "),
                ("σ (sigma)", r"\sigma "),
                ("τ (tau)", r"\tau "),
                ("φ (phi)", r"\phi "),
                ("ψ (psi)", r"\psi "),
                ("ω (omega)", r"\omega "),
                # Greek Uppercase
                ("Γ (Gamma)", r"\Gamma "),
                ("Δ (Delta)", r"\Delta "),
                ("Θ (Theta)", r"\Theta "),
                ("Λ (Lambda)", r"\Lambda "),
                ("Σ (Sigma)", r"\Sigma "),
                ("Φ (Phi)", r"\Phi "),
                ("Ω (Omega)", r"\Omega "),
                # Math Relations & Operators
                ("≤ (le)", r"\le "),
                ("≥ (ge)", r"\ge "),
                ("≠ (neq)", r"\neq "),
                ("≈ (approx)", r"\approx "),
                ("± (pm)", r"\pm "),
                ("× (times)", r"\times "),
                ("÷ (div)", r"\div "),
                ("· (cdot)", r"\cdot "),
                ("∈ (in)", r"\in "),
                ("∉ (notin)", r"\notin "),
                ("⊂ (subset)", r"\subset "),
                ("∪ (cup)", r"\cup "),
                ("∩ (cap)", r"\cap "),
                ("→ (to)", r"\to "),
                ("⇒ (implies)", r"\implies "),
                ("⇔ (iff)", r"\iff "),
                ("∞ (infty)", r"\infty "),
                ("∂ (partial)", r"\partial "),
                ("∇ (nabla)", r"\nabla "),
                # Escapes & Special chars
                ("% (percent)", r"\%"),
                ("& (ampersand)", r"\&"),
                ("_ (underscore)", r"\_"),
                ("# (hash)", r"\#"),
                ("$ (dollar)", r"\$"),
                ("{ } (braces)", r"\{ \} "),
                ("~ (tilde)", r"\~{}"),
                ("^ (caret)", r"\^{}"),
                (r"\ (backslash)", r"\textbackslash ")
            ]
            self.cb_quick_symbols.clear()
            for label, code in items:
                self.cb_quick_symbols.addItem(label, code)

        def _insert_quick_symbol(self, idx: int):
            if idx == 0:
                return
            sym = self.cb_quick_symbols.itemData(idx)
            if sym:
                self.insert_text_at_cursor(sym)
            self.cb_quick_symbols.setCurrentIndex(0)

        def _insert_list(self, list_type: str):
            if list_type == "itemize":
                self.insert_text_at_cursor("\n\\begin{itemize}\n  \\item \n\\end{itemize}\n")
            elif list_type == "enumerate":
                self.insert_text_at_cursor("\n\\begin{enumerate}\n  \\item \n\\end{enumerate}\n")

        def _insert_ref(self):
            self._wrap_selection(r"\ref{", "}")

        def _insert_code_listing(self):
            self.insert_code_block(
                language="python",
                code="# Code snippet\ndef solve():\n    return 42",
            )

        def _insert_footnote(self):
            self._wrap_selection(r"\footnote{", "}")

        def _toggle_autocompile(self, checked: bool):
            self.auto_compile_enabled = bool(checked)
            self._style_autocompile_button()
            if self.auto_compile_enabled:
                self.recompile()

        def _toggle_diagnostics_drawer(self):
            self.diagnostics_drawer.btn_toggle.setChecked(not self.diagnostics_drawer.btn_toggle.isChecked())
            self.diagnostics_drawer._toggle_collapse()

        def _show_word_count_dialog(self):
            text = self.editor.toPlainText()
            lines = len(text.splitlines()) if text else 0
            words = len(re.findall(r'\b[a-zA-Z]+\b', text))
            chars = len(text)
            eq_count = len(re.findall(r'\\begin\{(?:equation|align)', text)) + len(re.findall(r'\$\$|\\\[', text))
            fig_count = len(re.findall(r'\\begin\{figure\}', text))
            tab_count = len(re.findall(r'\\begin\{tabular\}', text))
            cite_count = sum(
                len(extract_latex_citation_keys(LaTeXDiagnosticsEngine._strip_comments(ln)))
                for ln in text.splitlines()
            )

            msg = (
                f"<b>Manuscript Statistics:</b><br><br>"
                f"• <b>Words:</b> {words:,}<br>"
                f"• <b>Characters:</b> {chars:,}<br>"
                f"• <b>Lines:</b> {lines:,}<br>"
                f"• <b>Equations:</b> {eq_count:,}<br>"
                f"• <b>Figures:</b> {fig_count:,}<br>"
                f"• <b>Tables:</b> {tab_count:,}<br>"
                f"• <b>Citations:</b> {cite_count:,}"
            )
            QMessageBox.information(self, "Overleaf Document Statistics", msg)

        def _on_text_modified(self):
            if self.auto_compile_enabled:
                self.render_timer.start(300)
            self._update_metrics()
            if hasattr(self.editor, "hasFocus") and self.editor.hasFocus():
                self.trigger_autocomplete()
            if self._focus_dimming_mode != "off" or self._readability_overlay_enabled or self._spellcheck_enabled:
                self._refresh_editor_decorations()
            self.text_changed.emit()

        def _on_debounced_render(self):
            self._update_preview()
            self._run_diagnostics()

        def _update_metrics(self):
            text = self.editor.toPlainText()
            lines = len(text.splitlines()) if text else 0
            words = len(re.findall(r'\b[a-zA-Z]+\b', text))
            eq_count = len(re.findall(r'\\begin\{(?:equation|align)', text)) + len(re.findall(r'\$\$|\\\[', text))
            fig_count = len(re.findall(r'\\begin\{figure\}', text))
            tab_count = len(re.findall(r'\\begin\{tabular\}', text))

            self.lbl_metrics.setText(
                f"LaTeX: {lines:,} lines • {words:,} words • {eq_count} equations • {fig_count} figures • {tab_count} tables"
            )

        def _run_diagnostics(self):
            text = self.editor.toPlainText()
            bib_keys = list(self.references_dict.keys()) if self.references_dict else None
            issues = LaTeXDiagnosticsEngine.diagnose(text, bib_keys=bib_keys)
            self.diagnostics_drawer.set_issues(issues)

            self._last_err_count = sum(1 for i in issues if i.severity == "error")
            self._last_warn_count = sum(1 for i in issues if i.severity == "warning")
            self._style_diagnostic_pills()

        def _update_preview(self):
            from ..export.exporter import ManuscriptExporter
            from .live_preview import PreviewRenderer

            theme_mode = getattr(self, "_theme_mode", "dark" if self._is_dark_theme else "light")
            t = get_theme_tokens(self._is_dark_theme, mode=theme_mode)
            latex_text = self.editor.toPlainText()
            if not latex_text.strip():
                bg = t["editor_bg"]
                fg = t["text_muted"]
                self.preview_view.setHtml(
                    f"<html><body style='background-color:{bg}; color:{fg}; "
                    f"font-family: -apple-system, BlinkMacSystemFont, \"Segoe UI\", sans-serif; padding:28px 36px;'>"
                    f"<p>No LaTeX content to preview yet. Start typing or pick a template from <b>Templates</b>.</p>"
                    f"</body></html>"
                )
                return

            try:
                parsed = ManuscriptExporter.import_latex(latex_text)
                preview_md = normalize_biblatex_citations(parsed["content"])
                rendered_html = PreviewRenderer.render(
                    markdown_text=preview_md,
                    title=parsed.get("title", "Manuscript Preview"),
                    references=self.references_dict,
                    dark_mode=self._is_dark_theme,
                    theme_mode=theme_mode,
                )
                vbar = self.preview_view.verticalScrollBar()
                old_scroll = vbar.value()
                self.preview_view.setHtml(rendered_html)
                vbar.setValue(old_scroll)
            except Exception as exc:
                log_suppressed(_logger, "Failed updating LaTeX HTML live preview", exc)

        def _on_view_changed(self, mode_text: str):
            left_w = 190 if (hasattr(self, "file_explorer_panel") and self.file_explorer_panel.isVisible()) else 0
            if "Split" in mode_text:
                self.editor.show()
                self.preview_container.show()
                self.splitter.setSizes([left_w, 600, 500])
            elif "Code" in mode_text:
                self.editor.show()
                self.preview_container.hide()
            elif "Preview" in mode_text:
                self.editor.hide()
                self.preview_container.show()
                self._update_preview()
else:
    from ..ui.headless_qt import (
        QCheckBox as _HqCheckBox,
        QComboBox as _HqComboBox,
        QDialog as _HqDialog,
        QLabel as _HqLabel,
        QLineEdit as _HqLineEdit,
        QListWidget as _HqListWidget,
        QListWidgetItem as _HqListWidgetItem,
        QPlainTextEdit as _HqPlainTextEdit,
        QPushButton as _HqPushButton,
        QSpinBox as _HqSpinBox,
        QTabWidget as _HqTabWidget,
        QWidget as _HqWidget,
        Qt as _HqQt,
        _DummySignal as _HqSignal,
    )

    class TemplatePickerDialog(_HqDialog):
        """Headless-safe interactive template selector mirroring Qt TemplatePickerDialog."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self.template_selected = _HqSignal()
            self.list_widget = _HqListWidget()
            self.lbl_title = _HqLabel("<b>Select a template</b>")
            self.lbl_desc = _HqLabel("")
            self.preview_code = _HqPlainTextEdit()
            self.preview_code.setReadOnly(True)
            self.btn_use = _HqPushButton("🚀 Use Template in Editor")
            self.btn_use.clicked.connect(lambda _checked=False: self._on_use_template())
            self._templates = LaTeXTemplateLibrary.get_all_templates()
            for t in self._templates:
                cat_tag = f" [{t['category']}]" if t.get("category") else ""
                item = _HqListWidgetItem(f"📄 {t['name']}{cat_tag}")
                item.setData(_HqQt.ItemDataRole.UserRole, t["id"])
                self.list_widget.addItem(item)
            if self.list_widget.count() > 0:
                self.list_widget.setCurrentRow(0)
                self._on_template_selected(0)

        def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
            theme_mode = normalize_theme_mode(mode=mode, dark=dark)
            t = get_theme_tokens(theme_mode == "dark", mode=theme_mode)
            self.setStyleSheet(f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}")

        def _on_template_selected(self, row: int):
            item = self.list_widget.item(row)
            if not item:
                return
            t_id = item.data(_HqQt.ItemDataRole.UserRole)
            tmpl = LaTeXTemplateLibrary.get_template_by_id(t_id)
            if tmpl:
                self.lbl_title.setText(f"<b>{tmpl['name']}</b> ({tmpl['category']})")
                self.lbl_desc.setText(tmpl["description"])
                self.preview_code.setPlainText(tmpl["code"])

        def _on_use_template(self):
            item = self.list_widget.currentItem()
            if not item:
                return
            t_id = item.data(_HqQt.ItemDataRole.UserRole)
            tmpl = LaTeXTemplateLibrary.get_template_by_id(t_id)
            if tmpl:
                self.template_selected.emit(tmpl["code"])
                self.accept()

    class FigureDialog(_HqDialog):
        """Headless-safe Figure & Subfigure dialog with all 7 FigureTemplateGallery presets."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self._active_preset_id: str = ""
            self.cb_figure_preset = _HqComboBox()
            self.cb_figure_preset.addItem("Custom (Use Single / Subfigure Tabs Below)", "")
            for entry in FigureTemplateGallery.get_all():
                self.cb_figure_preset.addItem(str(entry["name"]), str(entry["id"]))
            self.cb_figure_preset.currentIndexChanged.connect(self._on_figure_preset_changed)

            self.tab_widget = _HqTabWidget()
            self.in_path = _HqLineEdit()
            self.in_caption = _HqLineEdit()
            self.in_caption.setText("Experimental results and comparison")
            self.in_label = _HqLineEdit()
            self.in_label.setText("fig:results")
            self.cb_width = _HqComboBox()
            for w in (r"0.8\linewidth", r"1.0\textwidth", r"0.5\linewidth", "10cm", "6cm"):
                self.cb_width.addItem(w)
            self.cb_placement = _HqComboBox()
            for pl in ("htbp", "h!", "t", "b", "p"):
                self.cb_placement.addItem(pl)
            self.chk_center = _HqCheckBox("Center Figure (\\centering)")
            self.chk_center.setChecked(True)
            self.tab_widget.addTab(_HqWidget(), "🖼️ Single Figure")

            self.in_sub_cap = _HqLineEdit()
            self.in_sub_cap.setText("Comparative Analysis Across Systems")
            self.in_sub_lbl = _HqLineEdit()
            self.in_sub_lbl.setText("fig:comparison")
            self.in_sub1_file = _HqLineEdit()
            self.in_sub1_file.setText("subfig_a.png")
            self.in_sub1_cap = _HqLineEdit()
            self.in_sub1_cap.setText("Baseline Model")
            self.in_sub1_lbl = _HqLineEdit()
            self.in_sub1_lbl.setText("fig:sub_baseline")
            self.in_sub2_file = _HqLineEdit()
            self.in_sub2_file.setText("subfig_b.png")
            self.in_sub2_cap = _HqLineEdit()
            self.in_sub2_cap.setText("Proposed Architecture")
            self.in_sub2_lbl = _HqLineEdit()
            self.in_sub2_lbl.setText("fig:sub_proposed")
            self.tab_widget.addTab(_HqWidget(), "👥 Composite Subfigures")

            self.lbl_preset_info = _HqLabel("")
            self.txt_preset_preview = _HqPlainTextEdit()
            self.tab_widget.addTab(_HqWidget(), "📐 Template Preset")

            self.btn_insert = _HqPushButton("Insert Figure")
            self.btn_insert.clicked.connect(lambda _checked=False: self.accept())
            self.btn_cancel = _HqPushButton("Cancel")
            self.btn_cancel.clicked.connect(lambda _checked=False: self.reject())

        def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
            theme_mode = normalize_theme_mode(mode=mode, dark=dark)
            t = get_theme_tokens(theme_mode == "dark", mode=theme_mode)
            self.setStyleSheet(f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}")

        def _on_figure_preset_changed(self, idx: int) -> None:
            preset_id = str(self.cb_figure_preset.itemData(idx) or "").strip()
            if not preset_id:
                self._active_preset_id = ""
                return
            self.apply_figure_preset(preset_id)

        def apply_figure_preset(self, template_id: str) -> str:
            tid = str(template_id or "").strip()
            code = FigureTemplateGallery.get_template(tid, fmt="latex")
            if not code:
                return ""
            self._active_preset_id = tid
            idx = self.cb_figure_preset.findData(tid)
            if idx >= 0 and self.cb_figure_preset.currentIndex() != idx:
                prev = self.cb_figure_preset.blockSignals(True)
                try:
                    self.cb_figure_preset.setCurrentIndex(idx)
                finally:
                    self.cb_figure_preset.blockSignals(prev)
            meta = FigureTemplateGallery.FIGURE_TEMPLATES.get(tid, {})
            self.lbl_preset_info.setText(f"<b>{meta.get('name', tid)}</b>")
            self.txt_preset_preview.setPlainText(code)
            self.tab_widget.setCurrentIndex(2)
            return code

        def get_latex_code(self) -> str:
            curr_idx = self.tab_widget.currentIndex()
            if curr_idx == 2:
                preset_text = self.txt_preset_preview.toPlainText().strip()
                if preset_text:
                    return preset_text
                if self._active_preset_id:
                    return FigureTemplateGallery.get_template(self._active_preset_id, fmt="latex")
            if curr_idx == 1:
                subs = [
                    {
                        "file": self.in_sub1_file.text().strip() or "sub1.png",
                        "caption": self.in_sub1_cap.text().strip() or "Subfigure A",
                        "label": self.in_sub1_lbl.text().strip() or "fig:sub_a",
                        "width": r"0.48\linewidth",
                    },
                    {
                        "file": self.in_sub2_file.text().strip() or "sub2.png",
                        "caption": self.in_sub2_cap.text().strip() or "Subfigure B",
                        "label": self.in_sub2_lbl.text().strip() or "fig:sub_b",
                        "width": r"0.48\linewidth",
                    },
                ]
                return FigureGenerator.generate_subfigures(
                    subfigures=subs,
                    main_caption=self.in_sub_cap.text().strip() or "Composite Figure",
                    main_label=self.in_sub_lbl.text().strip() or "fig:composite",
                )
            return FigureGenerator.generate_figure(
                filepath=self.in_path.text().strip() or "image.png",
                caption=self.in_caption.text().strip() or "Figure description",
                label=self.in_label.text().strip() or "fig:example",
                width=self.cb_width.currentText().strip() or r"0.8\linewidth",
                placement=self.cb_placement.currentText().strip() or "htbp",
                centering=self.chk_center.isChecked(),
            )

    FigureInsertDialog = FigureDialog

    class TableCorrectionDialog(_HqDialog):
        """Headless-safe Table Tool & Corrector with all 7 TableTemplateGallery presets."""

        def __init__(self, initial_text: str = "", parent=None):
            super().__init__(parent)
            self.cb_table_preset = _HqComboBox()
            self.cb_table_preset.addItem("— Load Publication Table Preset (7) —", "")
            for entry in TableTemplateGallery.get_all():
                self.cb_table_preset.addItem(str(entry["name"]), str(entry["id"]))
            self.cb_table_preset.currentIndexChanged.connect(self._on_table_preset_changed)

            self.txt_input = _HqPlainTextEdit()
            if initial_text:
                self.txt_input.setPlainText(initial_text)
            self.in_caption = _HqLineEdit()
            self.in_caption.setText("Summary of Experimental Results")
            self.in_label = _HqLineEdit()
            self.in_label.setText("tab:results")
            self.chk_booktabs = _HqCheckBox("Booktabs")
            self.chk_booktabs.setChecked(True)
            self.spin_rows = _HqSpinBox()
            self.spin_rows.setValue(3)
            self.spin_cols = _HqSpinBox()
            self.spin_cols.setValue(3)
            self.btn_insert = _HqPushButton("Insert Table into Manuscript")
            self.btn_insert.clicked.connect(lambda _checked=False: self.accept())
            self.btn_cancel = _HqPushButton("Cancel")
            self.btn_cancel.clicked.connect(lambda _checked=False: self.reject())

        def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
            theme_mode = normalize_theme_mode(mode=mode, dark=dark)
            t = get_theme_tokens(theme_mode == "dark", mode=theme_mode)
            self.setStyleSheet(f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}")

        def _on_table_preset_changed(self, idx: int) -> None:
            preset_id = str(self.cb_table_preset.itemData(idx) or "").strip()
            if not preset_id:
                return
            self.apply_table_preset(preset_id)

        def apply_table_preset(self, template_id: str) -> str:
            tid = str(template_id or "").strip()
            code = TableTemplateGallery.get_template(tid, fmt="latex")
            if not code:
                return ""
            idx = self.cb_table_preset.findData(tid)
            if idx >= 0 and self.cb_table_preset.currentIndex() != idx:
                prev = self.cb_table_preset.blockSignals(True)
                try:
                    self.cb_table_preset.setCurrentIndex(idx)
                finally:
                    self.cb_table_preset.blockSignals(prev)
            self.txt_input.setPlainText(code)
            return code

        def _run_correction(self):
            raw = self.txt_input.toPlainText().strip()
            if not raw:
                return
            cap = self.in_caption.text().strip() or "Table"
            lbl = self.in_label.text().strip() or "tab:data"
            use_bt = self.chk_booktabs.isChecked()
            if "|" in raw and any(line.strip().startswith("|") for line in raw.split("\n")):
                corrected = TableCorrectionEngine.convert_markdown_table_to_latex(
                    raw, use_booktabs=use_bt, caption=cap, label=lbl
                )
            elif "," in raw and "\\begin" not in raw and "&" not in raw:
                corrected = TableCorrectionEngine.convert_csv_to_latex(
                    raw, delimiter=",", use_booktabs=use_bt, caption=cap, label=lbl
                )
            else:
                corrected = TableCorrectionEngine.correct_table(
                    raw, use_booktabs=use_bt, caption=cap, label=lbl
                )
            self.txt_input.setPlainText(corrected)

        def get_latex_code(self) -> str:
            text = self.txt_input.toPlainText().strip()
            table_envs = (
                "\\begin{tabular}",
                "\\begin{tabularx}",
                "\\begin{longtable}",
                "\\begin{table}",
                "\\begin{sidewaystable}",
                "\\begin{threeparttable}",
            )
            if not any(env in text for env in table_envs):
                self._run_correction()
                return self.txt_input.toPlainText().strip()
            return text

    class _HeadlessLatexTextStub:
        """Minimal editor proxy bound to OverleafLaTeXEditor._text for headless FindReplaceBar compatibility."""

        def __init__(self, owner):
            self._owner = owner

        def toPlainText(self) -> str:
            return self._owner._text

        def setPlainText(self, text: str) -> None:
            self._owner._text = str(text)

        def textCursor(self):
            class _Cursor:
                def hasSelection(self): return False
                def selectedText(self): return ""
                def position(self): return len(self._owner._text)
                def insertText(self, t): self._owner._text += str(t)
                def movePosition(self, *a, **k): pass
            c = _Cursor()
            c._owner = self._owner
            return c

        def setTextCursor(self, *a, **k): pass
        def setFocus(self): pass
        def undo(self): pass
        def redo(self): pass
        def cut(self): pass
        def copy(self): pass
        def paste(self): pass
        def selectAll(self): pass

    class _HeadlessEditableComboBox(_HqComboBox):
        """Headless editable QComboBox supporting custom text (e.g., custom pt sizes) and addItems."""

        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._editable = False
            self._custom_text = ""

        def setEditable(self, b: bool) -> None:
            self._editable = bool(b)

        def isEditable(self) -> bool:
            return self._editable

        def addItems(self, items) -> None:
            for it in items:
                self.addItem(str(it), it)

        def setCurrentText(self, text: str) -> None:
            t_s = str(text)
            idx = self.findText(t_s)
            if idx >= 0:
                self._custom_text = ""
                self.setCurrentIndex(idx)
            else:
                self._custom_text = t_s
                if not self._signals_blocked:
                    self.currentTextChanged.emit(t_s)

        def currentText(self) -> str:
            if self._custom_text:
                return self._custom_text
            return super().currentText()

    class OverleafLaTeXEditor:
        """Headless mock for CI environments without PyQt6/PyQt5."""
        DEFAULT_FONT_SIZE = 11
        MIN_FONT_SIZE = 8
        MAX_FONT_SIZE = 72

        MATH_TOOL_ENTRIES = [
            ("∑ Math Tools...", ""),
            ("Fraction (\\frac{a}{b})", "\\frac{numerator}{denominator}"),
            ("Square Root (\\sqrt{x})", "\\sqrt{x}"),
            ("Integral (\\int_a^b)", "\\int_{a}^{b} f(x) \\, dx"),
            ("Summation (\\sum_i^n)", "\\sum_{i=1}^{n} x_i"),
            ("Limit (\\lim_{x \\to 0})", "\\lim_{x \\to 0} f(x)"),
            ("Vector (\\vec{v})", "\\vec{v}"),
            ("Matrix (pmatrix)", "\\begin{pmatrix}\n  a & b \\\\\n  c & d\n\\end{pmatrix}"),
            ("Matrix (bmatrix)", "\\begin{bmatrix}\n  1 & 0 \\\\\n  0 & 1\n\\end{bmatrix}"),
            ("Cases (\\begin{cases})", "\\begin{cases}\n  a & \\text{if } x > 0 \\\\\n  b & \\text{otherwise}\n\\end{cases}"),
            ("Align (\\begin{align})", "\\begin{align}\n  y &= ax + b \\\\\n  z &= cy + d\n\\end{align}"),
        ]

        def __init__(self, parent=None):
            self._text = ""
            self.references_dict = {}
            self.view_mode = "split"
            self.auto_compile_enabled = True
            self._is_dark_theme: bool = True
            self._font_family: str = "JetBrains Mono"
            self._font_size: float = float(self.DEFAULT_FONT_SIZE)
            self._typewriter_mode: bool = False
            self._completion_context: Tuple[str, str, List[str]] = ("", "", [])
            self._project_dir: Optional[str] = None
            self._root_filename: str = "main.tex"
            self._current_file_rel_path: str = "main.tex"
            self._project_tree: Dict[str, Any] = {}
            self._project_files: List[Dict[str, Any]] = []
            self._file_explorer_visible: bool = False
            self._preview_pane_mode: str = "html"
            self._last_pdf_path: Optional[str] = None
            self._last_compile_log: str = ""
            self._last_synctex_mapping: Optional[Dict[str, Any]] = None
            self._current_pdf_page: int = 1
            self._focus_dimming_mode: str = "off"
            self._active_focus_span: Optional[Tuple[int, int]] = None
            self._readability_overlay_enabled: bool = False
            self._last_readability_report: Optional[Dict[str, Any]] = None
            self._spellcheck_enabled: bool = False
            self._linter = ReadabilityStyleLinter()
            self._spellchecker = OfflineSpellChecker(load_system_dict=True)
            self._review_manager: Optional[ReviewManager] = None
            self._local_comments: List[ReviewComment] = []
            self.editor = _HeadlessLatexTextStub(self)

            # Headless parity widgets: SIL OFL Font Picker, 8-72 pt Size, Inline Code, Code Block, Symbol Picker
            self.cb_font = _HeadlessEditableComboBox()
            self.cb_font.addItems(get_font_families(include_aliases=True))
            self.cb_font.setCurrentText(self._font_family)
            self.cb_font.currentTextChanged.connect(self.set_font_family)

            self.cb_font_size = _HeadlessEditableComboBox()
            self.cb_font_size.setEditable(True)
            self.cb_font_size.addItems(list(FONT_SIZE_LABELS))
            self.cb_font_size.setCurrentText(format_font_size_label(self._font_size))
            self.cb_font_size.currentTextChanged.connect(self._on_font_size_changed)

            self.btn_inline_code = _HqPushButton("` Inline Code")
            self.btn_inline_code.clicked.connect(lambda _c=False: self.insert_inline_code())

            self.btn_code_block = _HqPushButton("💻 Code Block")
            self.btn_code_block.clicked.connect(lambda _c=False: self.insert_code_block())

            self.btn_symbol_picker = _HqPushButton("Ω Symbols")
            self.btn_symbol_picker.clicked.connect(lambda _c=False: self.open_symbol_picker(show_modal=False))

            self.find_bar = None
            frb_cls = _resolve_find_replace_bar()
            if frb_cls is not None:
                try:
                    self.find_bar = frb_cls(editor=self.editor, parent=None)
                except Exception:
                    self.find_bar = None

        def set_font_family(self, family: str) -> str:
            clean = str(family or "").strip() or "JetBrains Mono"
            self._font_family = clean
            self.cb_font.blockSignals(True)
            self.cb_font.setCurrentText(clean)
            self.cb_font.blockSignals(False)
            return self._font_family

        def get_font_family(self) -> str:
            return self._font_family

        def set_font_size(self, size: Any) -> float:
            pt = parse_custom_font_size(size, min_pt=4.0, max_pt=200.0)
            self._font_size = pt
            self.cb_font_size.blockSignals(True)
            self.cb_font_size.setCurrentText(format_font_size_label(pt))
            self.cb_font_size.blockSignals(False)
            return self._font_size

        def get_font_size(self) -> float:
            return float(self._font_size)

        def _on_font_size_changed(self, size_text: str) -> None:
            try:
                self.set_font_size(size_text)
            except ValueError as exc:
                log_suppressed(_logger, f"Ignored invalid headless LaTeX font size {size_text!r}", exc)

        def insert_inline_code(self, code: Optional[str] = None, language: str = "") -> str:
            target = code if code is not None else "code"
            snippet = format_latex_inline_code(target, language=language)
            self.insert_text_at_cursor(snippet)
            return snippet

        def open_code_block_dialog(
            self,
            *,
            default_language: str = "python",
            initial_code: str = "",
        ) -> CodeBlockDialog:
            return CodeBlockDialog(
                None,
                mode="latex",
                default_language=default_language,
                initial_code=initial_code,
            )

        def insert_code_block(
            self,
            language: Optional[str] = None,
            code: Optional[str] = None,
        ) -> str:
            chosen_lang = language or "python"
            chosen_code = code if code is not None else "# Code snippet\ndef solve():\n    return 42"
            snippet = format_latex_code_block(
                chosen_code,
                language=chosen_lang,
                font_size_pt=CODE_BLOCK_FONT_SIZE_PT,
            )
            self.insert_text_at_cursor(f"\n{snippet}\n")
            return snippet

        def open_symbol_picker(self, *, show_modal: bool = False) -> SymbolPickerDialog:
            dlg = SymbolPickerDialog(None, mode="latex")
            dlg.entry_selected.connect(self.insert_symbol)
            return dlg

        def insert_symbol(self, entry: Any) -> str:
            rendered = format_symbol_for_editor(entry, mode="latex")
            if rendered:
                self.insert_text_at_cursor(rendered)
            return rendered

        def set_typewriter_mode(self, enabled: bool) -> None:
            self._typewriter_mode = bool(enabled)

        def is_typewriter_mode(self) -> bool:
            return bool(self._typewriter_mode)

        def set_project_dir(self, base_dir: Optional[str], root_filename: str = "main.tex") -> Dict[str, Any]:
            self._project_dir = os.path.abspath(base_dir) if base_dir else None
            self._root_filename = str(root_filename or "main.tex")
            self._current_file_rel_path = self._root_filename
            self._linter = ReadabilityStyleLinter(project_root=self._project_dir)
            self._spellchecker = OfflineSpellChecker(project_root=self._project_dir, load_system_dict=True)
            self._review_manager = ReviewManager(self._project_dir) if self._project_dir else None
            return self.refresh_project_files()

        def refresh_project_files(self) -> Dict[str, Any]:
            if not self._project_dir:
                self._project_tree = {}
                self._project_files = []
                return {}
            self._project_tree = parse_tex_project_tree(
                self._text,
                self._project_dir,
                root_filename=self._root_filename,
            )
            self._project_files = flatten_tex_project_tree(self._project_tree)
            return self._project_tree

        def toggle_file_explorer(self, visible: Optional[bool] = None) -> bool:
            self._file_explorer_visible = (not self._file_explorer_visible) if visible is None else bool(visible)
            if self._file_explorer_visible:
                self.refresh_project_files()
            return self._file_explorer_visible

        def open_subfile(self, rel_path: str) -> bool:
            if not self._project_dir or not rel_path:
                return False
            try:
                safe_abs = PathSecurity.safe_join(self._project_dir, rel_path)
            except SecurityError:
                return False
            if not os.path.isfile(safe_abs):
                return False
            try:
                with open(safe_abs, "r", encoding="utf-8", errors="replace") as fh:
                    self._text = fh.read()
            except OSError:
                return False
            self._current_file_rel_path = os.path.relpath(safe_abs, self._project_dir).replace("\\", "/")
            return True

        def set_preview_pane_mode(self, mode: str) -> str:
            norm = str(mode or "html").strip().lower()
            if norm not in ("html", "pdf", "log"):
                raise ValueError(f"Invalid preview pane mode {mode!r}; expected 'html', 'pdf', or 'log'")
            self._preview_pane_mode = norm
            return self._preview_pane_mode

        def get_preview_pane_mode(self) -> str:
            return self._preview_pane_mode

        def set_compiled_artifacts(
            self,
            pdf_path: Optional[str] = None,
            log_text: str = "",
            synctex_path: Optional[str] = None,
        ) -> None:
            self._last_pdf_path = pdf_path
            self._last_compile_log = str(log_text or "")
            if synctex_path and os.path.isfile(synctex_path):
                self._last_synctex_mapping = parse_synctex_mapping(synctex_path)

        def show_pdf_page(self, page_num: int = 1) -> Dict[str, Any]:
            self._current_pdf_page = max(1, int(page_num))
            if not self._last_pdf_path:
                return {
                    "success": False,
                    "image_path": None,
                    "page": self._current_pdf_page,
                    "renderer": "none",
                    "message": "No compiled PDF available yet.",
                }
            return render_pdf_page_image(self._last_pdf_path, self._current_pdf_page)

        def sync_cursor_to_pdf_page(self, line_no: Optional[int] = None) -> Optional[int]:
            if not self._last_synctex_mapping:
                return None
            ln = int(line_no) if line_no is not None else (self._text.count("\n") + 1)
            page = synctex_source_to_page(self._last_synctex_mapping, self._current_file_rel_path, ln)
            if page is not None:
                self._preview_pane_mode = "pdf"
                self._current_pdf_page = page
            return page

        def set_focus_dimming(self, mode: str) -> str:
            norm = str(mode or "off").strip().lower()
            if norm not in ("off", "sentence", "paragraph"):
                raise ValueError(f"Invalid focus dimming mode {mode!r}")
            self._focus_dimming_mode = norm
            self._active_focus_span = compute_focus_span(self._text, len(self._text), norm)
            return self._focus_dimming_mode

        def get_focus_dimming(self) -> str:
            return self._focus_dimming_mode

        def set_readability_overlay(self, enabled: bool) -> bool:
            self._readability_overlay_enabled = bool(enabled)
            if self._readability_overlay_enabled:
                self.get_readability_report()
            return self._readability_overlay_enabled

        def is_readability_overlay_enabled(self) -> bool:
            return bool(self._readability_overlay_enabled)

        def get_readability_report(
            self,
            *,
            spelling_standard: Optional[str] = None,
            custom_rules: Optional[Dict[str, Any]] = None,
            full_project_text: Optional[str] = None,
        ) -> Dict[str, Any]:
            report = self._linter.analyze_text(
                self._text,
                spelling_standard=spelling_standard,
                custom_rules=custom_rules,
                full_project_text=full_project_text,
            )
            self._last_readability_report = report
            return report

        def set_spellcheck_enabled(self, enabled: bool) -> bool:
            self._spellcheck_enabled = bool(enabled)
            return self._spellcheck_enabled

        def is_spellcheck_enabled(self) -> bool:
            return bool(self._spellcheck_enabled)

        def get_spellcheck_issues(self) -> List[Dict[str, Any]]:
            return self._spellchecker.check_text(self._text)

        def apply_slash_command(self, cmd: str) -> bool:
            snippet = expand_slash_command(cmd, mode="latex")
            if snippet is None:
                return False
            self.insert_text_at_cursor(snippet)
            return True

        def add_margin_comment(
            self,
            text: str,
            author: str = "Author",
            *,
            doc_id: Optional[str] = None,
            quote: str = "",
            line_no: int = 1,
        ) -> ReviewComment:
            target_doc = str(doc_id or self._current_file_rel_path or "main.tex")
            if self._review_manager is not None:
                return self._review_manager.add_comment(
                    doc_id=target_doc,
                    author=author,
                    text=text,
                    quote=quote,
                    line_no=line_no,
                )
            comment = ReviewComment(
                id=f"cmt_{len(self._local_comments) + 1:04d}",
                doc_id=target_doc,
                author=author,
                text=text,
                quote=quote,
                line_no=line_no,
            )
            self._local_comments.append(comment)
            return comment

        def get_margin_comments(self, doc_id: Optional[str] = None) -> List[ReviewComment]:
            target_doc = doc_id if doc_id is not None else self._current_file_rel_path
            if self._review_manager is not None:
                return self._review_manager.list_comments(doc_id=target_doc)
            return [c for c in self._local_comments if c.doc_id == target_doc]

        def trigger_autocomplete(self) -> List[str]:
            full_text = self._text
            trigger, prefix, matches = get_completion_candidates(
                full_text,
                self.references_dict,
                full_text,
                project_dir=self._project_dir,
                enable_slash=True,
            )
            self._completion_context = (trigger, prefix, matches)
            return matches

        def apply_completion(self, candidate: str) -> bool:
            if not candidate:
                return False
            trigger, prefix, _ = self._completion_context
            base = self._text[:-len(prefix)] if (prefix and self._text.endswith(prefix)) else self._text
            if trigger == "/" or candidate.startswith("/"):
                snippet = expand_slash_command(candidate, mode="latex")
                if snippet is None:
                    return False
                self._text = f"{base}{snippet}"
            elif trigger == "\\begin{":
                self._text = f"{base}{build_environment_snippet(candidate)}"
            elif trigger == "\\":
                self._text = f"{base}{candidate}"
            else:
                suffix = "]" if trigger == "[@" else ("}" if trigger.startswith("\\") else "")
                self._text = f"{base}{candidate}{suffix}"
            self._completion_context = ("", "", [])
            return True

        def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
            self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
            self._is_dark_theme = (self._theme_mode == "dark")
            if self.find_bar is not None and hasattr(self.find_bar, "apply_theme"):
                try:
                    self.find_bar.apply_theme(self._is_dark_theme, mode=self._theme_mode)
                except TypeError:
                    self.find_bar.apply_theme(self._is_dark_theme)
                except Exception as exc:
                    log_suppressed(_logger, "Failed applying theme to LaTeX find bar", exc)

        def open_find(self, show_replace: bool = False) -> None:
            if self.find_bar is None:
                frb_cls = _resolve_find_replace_bar()
                if frb_cls is not None:
                    try:
                        self.find_bar = frb_cls(editor=self.editor, parent=None)
                        if hasattr(self.find_bar, "apply_theme"):
                            self.find_bar.apply_theme(self._is_dark_theme)
                    except Exception:
                        self.find_bar = None
            if self.find_bar is not None and hasattr(self.find_bar, "open_find"):
                self.find_bar.open_find(show_replace=show_replace)

        def zoom_in(self, step: int = 1) -> int:
            self._font_size = float(min(self.MAX_FONT_SIZE, int(round(self._font_size)) + max(1, int(step))))
            return int(round(self._font_size))

        def zoom_out(self, step: int = 1) -> int:
            self._font_size = float(max(self.MIN_FONT_SIZE, int(round(self._font_size)) - max(1, int(step))))
            return int(round(self._font_size))

        def zoom_reset(self) -> int:
            self._font_size = float(self.DEFAULT_FONT_SIZE)
            return int(round(self._font_size))

        def undo(self) -> None:
            self.editor.undo()

        def redo(self) -> None:
            self.editor.redo()

        def cut(self) -> None:
            self.editor.cut()

        def copy(self) -> None:
            self.editor.copy()

        def paste(self) -> None:
            self.editor.paste()

        def select_all(self) -> None:
            self.editor.selectAll()

        def set_text(self, text: str):
            self._text = text

        def get_text(self) -> str:
            return self._text

        def insert_text_at_cursor(self, text: str):
            self._text += text

        def load_markdown(self, md_text: str):
            from ..export.exporter import ManuscriptExporter
            self.set_text(ManuscriptExporter.export_latex(md_text))

        def _insert_math_tool(self, idx: int):
            if idx <= 0 or idx >= len(self.MATH_TOOL_ENTRIES):
                return
            snippet = self.MATH_TOOL_ENTRIES[idx][1]
            if snippet:
                self.insert_text_at_cursor(f"\n{snippet}\n")

        def recompile(self):
            pass

        def set_references(self, refs):
            self.references_dict = refs

        def jump_to_line(self, line_number: int):
            pass


LaTeXEditorTab = OverleafLaTeXEditor
LatexEditor = OverleafLaTeXEditor
