"""
Multi-Writer — InkFlow & Typeset Studio: Clean-Room Offline Syntax Highlighter
==============================================================================
Module:       multi_writer.utils.syntax_highlighter
Layer:        Utilities — Cross-Editor Syntax & Code-Block Export Engine
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (zero external packages, zero CDNs)

Purpose:
    Provides deterministic lexical tokenization and 10 pt monospace code-block
    rendering across InkFlow (`.md`), Typeset Studio (`.tex`), Folio Canvas
    (`.docx`), PressForge (`.epub` XHTML5), and SlideCraft (offline HTML5).

Security & Rootless Invariants:
    - Lossless tokenization invariant: concatenating `text` across all
      `(token_type, text)` tuples from `tokenize_code()` equals input verbatim.
    - ReDoS-proof linear-time scanning via C-speed `str.find` for multi-line
      strings/comments; emits strictly well-formed, XSS-escaped XHTML5/LaTeX.

Key Exports:
    - `CODE_BLOCK_FONT_SIZE_PT`, `TOKEN_TYPES`, `LIGHT_PALETTE`, `DARK_PALETTE`,
      `LANGUAGE_DISPLAY_NAMES`, `LANGUAGE_SPECS`, `SUPPORTED_LANGUAGES`
    - `normalize_language`, `format_language_badge`, `latex_listings_language`,
      `latex_listings_options`, `build_latex_lstset_preamble`,
      `escape_latex_inline_code`, `format_latex_code_block`,
      `format_latex_inline_code`, `format_markdown_code_block`
"""

from __future__ import annotations

import html
import re
from typing import Any, Dict, FrozenSet, List, Optional, Tuple


CODE_BLOCK_FONT_SIZE_PT: int = 10


# ==============================================================================
# 1. Accessible Color Palettes: token_type -> (hex_rgb, bold, italic)
# ==============================================================================

TOKEN_TYPES: Tuple[str, ...] = (
    "comment",
    "string",
    "keyword",
    "builtin",
    "number",
    "decorator",
    "function",
    "operator",
    "tag",
    "key",
    "plain",
)

# Print / Word .docx / Light HTML / EPUB 3 palette (high contrast on #F1F5F9 / #F8FAFC)
LIGHT_PALETTE: Dict[str, Tuple[str, bool, bool]] = {
    "keyword": ("0033B3", True, False),    # Deep academic blue (bold)
    "string": ("067D17", False, False),    # Forest green
    "comment": ("64748B", False, True),    # Slate-500 (italic)
    "number": ("1750EB", False, False),    # Cobalt blue
    "decorator": ("7A3E9D", False, False), # Plum purple
    "builtin": ("7A3E9D", False, False),   # Plum purple
    "function": ("0E7490", False, False),  # Cyan-teal
    "operator": ("475569", False, False),  # Slate-600
    "tag": ("9A3412", True, False),        # Terracotta rust (bold)
    "key": ("9A3412", False, False),       # Terracotta rust
    "plain": ("0F172A", False, False),     # Slate-900 ink
}

# Dark HTML / Reveal.js palette (high contrast on #020617 / #0F172A)
DARK_PALETTE: Dict[str, Tuple[str, bool, bool]] = {
    "keyword": ("93C5FD", True, False),    # Sky-300 (bold)
    "string": ("86EFAC", False, False),    # Green-300
    "comment": ("94A3B8", False, True),    # Slate-400 (italic)
    "number": ("FCD34D", False, False),    # Amber-300
    "decorator": ("D8B4FE", False, False), # Purple-300
    "builtin": ("C4B5FD", False, False),   # Violet-300
    "function": ("67E8F9", False, False),  # Cyan-300
    "operator": ("CBD5E1", False, False),  # Slate-300
    "tag": ("FDBA74", True, False),        # Orange-300 (bold)
    "key": ("FDBA74", False, False),       # Orange-300
    "plain": ("F1F5F9", False, False),     # Slate-100 ink
}

# Display badge labels for normalized language identifiers
LANGUAGE_DISPLAY_NAMES: Dict[str, str] = {
    "python": "PYTHON",
    "r": "R",
    "bash": "BASH",
    "nextflow": "NEXTFLOW",
    "latex": "LATEX",
    "javascript": "JAVASCRIPT",
    "typescript": "TYPESCRIPT",
    "c": "C",
    "cpp": "C++",
    "csharp": "C#",
    "rust": "RUST",
    "go": "GO",
    "java": "JAVA",
    "sql": "SQL",
    "html": "HTML",
    "css": "CSS",
    "json": "JSON",
    "yaml": "YAML",
    "toml": "TOML",
    "xml": "XML",
    "markdown": "MARKDOWN",
    "julia": "JULIA",
    "matlab": "MATLAB",
    "fortran": "FORTRAN",
    "perl": "PERL",
    "awk": "AWK",
    "ruby": "RUBY",
    "php": "PHP",
    "kotlin": "KOTLIN",
    "swift": "SWIFT",
    "scala": "SCALA",
    "groovy": "GROOVY",
    "snakemake": "SNAKEMAKE",
    "dockerfile": "DOCKERFILE",
    "makefile": "MAKEFILE",
    "powershell": "POWERSHELL",
    "diff": "DIFF",
    "typst": "TYPST",
    "graphql": "GRAPHQL",
    "plaintext": "",
    "plain": "",
}


# ==============================================================================
# 1b. Canonical 40-Language Commercially-Safe Registry (SUPPORTED_LANGUAGES & LANGUAGE_SPECS)
# ==============================================================================

LANGUAGE_SPECS: Dict[str, Dict[str, Any]] = {
    "python": {"id": "python", "display_name": "Python", "badge": "PYTHON", "aliases": ("py", "python", "python3", "py3", "pyi"), "latex_listings": "Python", "extensions": (".py", ".pyi")},
    "r": {"id": "r", "display_name": "R", "badge": "R", "aliases": ("r", "rlang", "rscript"), "latex_listings": "R", "extensions": (".r", ".R", ".Rmd")},
    "bash": {"id": "bash", "display_name": "Bash / Shell", "badge": "BASH", "aliases": ("sh", "shell", "bash", "zsh", "ksh", "shell-session", "console"), "latex_listings": "bash", "extensions": (".sh", ".bash", ".zsh")},
    "sql": {"id": "sql", "display_name": "SQL", "badge": "SQL", "aliases": ("sql", "sqlite", "postgres", "postgresql", "mysql", "tsql", "plsql"), "latex_listings": "SQL", "extensions": (".sql",)},
    "latex": {"id": "latex", "display_name": "LaTeX / TeX", "badge": "LATEX", "aliases": ("tex", "latex", "plaintex", "bibtex", "bib"), "latex_listings": "TeX", "extensions": (".tex", ".sty", ".cls", ".bib")},
    "nextflow": {"id": "nextflow", "display_name": "Nextflow DSL2", "badge": "NEXTFLOW", "aliases": ("nf", "nextflow"), "latex_listings": "", "extensions": (".nf", ".config")},
    "c": {"id": "c", "display_name": "C", "badge": "C", "aliases": ("c", "h"), "latex_listings": "C", "extensions": (".c", ".h")},
    "cpp": {"id": "cpp", "display_name": "C++", "badge": "C++", "aliases": ("cpp", "c++", "cxx", "cc", "hpp", "hxx"), "latex_listings": "C++", "extensions": (".cpp", ".hpp", ".cc", ".cxx")},
    "csharp": {"id": "csharp", "display_name": "C#", "badge": "C#", "aliases": ("csharp", "cs", "c#"), "latex_listings": "[Sharp]C", "extensions": (".cs",)},
    "rust": {"id": "rust", "display_name": "Rust", "badge": "RUST", "aliases": ("rust", "rs"), "latex_listings": "", "extensions": (".rs",)},
    "go": {"id": "go", "display_name": "Go", "badge": "GO", "aliases": ("go", "golang"), "latex_listings": "", "extensions": (".go",)},
    "java": {"id": "java", "display_name": "Java", "badge": "JAVA", "aliases": ("java",), "latex_listings": "Java", "extensions": (".java",)},
    "javascript": {"id": "javascript", "display_name": "JavaScript", "badge": "JAVASCRIPT", "aliases": ("js", "javascript", "jsx", "mjs", "cjs"), "latex_listings": "", "extensions": (".js", ".jsx", ".mjs")},
    "typescript": {"id": "typescript", "display_name": "TypeScript", "badge": "TYPESCRIPT", "aliases": ("ts", "tsx", "typescript"), "latex_listings": "", "extensions": (".ts", ".tsx")},
    "html": {"id": "html", "display_name": "HTML", "badge": "HTML", "aliases": ("html", "htm", "xhtml"), "latex_listings": "HTML", "extensions": (".html", ".htm")},
    "css": {"id": "css", "display_name": "CSS / SCSS", "badge": "CSS", "aliases": ("css", "scss", "sass", "less"), "latex_listings": "", "extensions": (".css", ".scss")},
    "json": {"id": "json", "display_name": "JSON", "badge": "JSON", "aliases": ("json", "jsonc", "json5"), "latex_listings": "", "extensions": (".json",)},
    "yaml": {"id": "yaml", "display_name": "YAML", "badge": "YAML", "aliases": ("yaml", "yml"), "latex_listings": "", "extensions": (".yaml", ".yml")},
    "toml": {"id": "toml", "display_name": "TOML", "badge": "TOML", "aliases": ("toml",), "latex_listings": "", "extensions": (".toml",)},
    "xml": {"id": "xml", "display_name": "XML / SVG", "badge": "XML", "aliases": ("xml", "svg", "xsl", "xslt", "plist"), "latex_listings": "XML", "extensions": (".xml", ".svg")},
    "markdown": {"id": "markdown", "display_name": "Markdown", "badge": "MARKDOWN", "aliases": ("md", "markdown", "qmd", "rmd", "rmarkdown"), "latex_listings": "", "extensions": (".md", ".qmd")},
    "julia": {"id": "julia", "display_name": "Julia", "badge": "JULIA", "aliases": ("julia", "jl"), "latex_listings": "", "extensions": (".jl",)},
    "matlab": {"id": "matlab", "display_name": "MATLAB / Octave", "badge": "MATLAB", "aliases": ("matlab", "octave"), "latex_listings": "Matlab", "extensions": (".m",)},
    "fortran": {"id": "fortran", "display_name": "Fortran", "badge": "FORTRAN", "aliases": ("fortran", "f90", "f95", "f77", "f03"), "latex_listings": "Fortran", "extensions": (".f90", ".f95", ".f")},
    "perl": {"id": "perl", "display_name": "Perl", "badge": "PERL", "aliases": ("perl", "pl", "pm"), "latex_listings": "Perl", "extensions": (".pl", ".pm")},
    "awk": {"id": "awk", "display_name": "AWK", "badge": "AWK", "aliases": ("awk", "gawk", "mawk"), "latex_listings": "Awk", "extensions": (".awk",)},
    "ruby": {"id": "ruby", "display_name": "Ruby", "badge": "RUBY", "aliases": ("ruby", "rb"), "latex_listings": "Ruby", "extensions": (".rb",)},
    "php": {"id": "php", "display_name": "PHP", "badge": "PHP", "aliases": ("php",), "latex_listings": "PHP", "extensions": (".php",)},
    "kotlin": {"id": "kotlin", "display_name": "Kotlin", "badge": "KOTLIN", "aliases": ("kotlin", "kt", "kts"), "latex_listings": "", "extensions": (".kt", ".kts")},
    "swift": {"id": "swift", "display_name": "Swift", "badge": "SWIFT", "aliases": ("swift",), "latex_listings": "", "extensions": (".swift",)},
    "scala": {"id": "scala", "display_name": "Scala", "badge": "SCALA", "aliases": ("scala", "sc"), "latex_listings": "", "extensions": (".scala",)},
    "groovy": {"id": "groovy", "display_name": "Groovy", "badge": "GROOVY", "aliases": ("groovy", "gradle"), "latex_listings": "", "extensions": (".groovy", ".gradle")},
    "snakemake": {"id": "snakemake", "display_name": "Snakemake", "badge": "SNAKEMAKE", "aliases": ("snakemake", "smk", "snakefile"), "latex_listings": "Python", "extensions": (".smk",)},
    "dockerfile": {"id": "dockerfile", "display_name": "Dockerfile", "badge": "DOCKERFILE", "aliases": ("dockerfile", "docker", "containerfile"), "latex_listings": "", "extensions": ("Dockerfile",)},
    "makefile": {"id": "makefile", "display_name": "Makefile", "badge": "MAKEFILE", "aliases": ("makefile", "make", "mk", "gnumake"), "latex_listings": "make", "extensions": ("Makefile", ".mk")},
    "powershell": {"id": "powershell", "display_name": "PowerShell", "badge": "POWERSHELL", "aliases": ("powershell", "ps1", "pwsh", "posh"), "latex_listings": "", "extensions": (".ps1", ".psm1")},
    "diff": {"id": "diff", "display_name": "Diff / Patch", "badge": "DIFF", "aliases": ("diff", "patch", "udiff"), "latex_listings": "", "extensions": (".diff", ".patch")},
    "typst": {"id": "typst", "display_name": "Typst", "badge": "TYPST", "aliases": ("typst", "typ"), "latex_listings": "", "extensions": (".typ",)},
    "graphql": {"id": "graphql", "display_name": "GraphQL", "badge": "GRAPHQL", "aliases": ("graphql", "gql"), "latex_listings": "", "extensions": (".graphql", ".gql")},
    "plaintext": {"id": "plaintext", "display_name": "Plain Text", "badge": "", "aliases": ("plaintext", "plain", "text", "txt", "none"), "latex_listings": "", "extensions": (".txt",)},
}

SUPPORTED_LANGUAGES: Tuple[str, ...] = tuple(LANGUAGE_SPECS.keys())


# ==============================================================================
# 2. Language Normalization & LaTeX Listings Mapping
# ==============================================================================

_LANGUAGE_ALIASES: Dict[str, str] = {
    # Python
    "py": "python",
    "python": "python",
    "python3": "python",
    "py3": "python",
    "pyi": "python",
    # R
    "r": "r",
    "rlang": "r",
    "rscript": "r",
    # Bash / POSIX shell
    "sh": "bash",
    "shell": "bash",
    "bash": "bash",
    "zsh": "bash",
    "ksh": "bash",
    "shell-session": "bash",
    "console": "bash",
    # Nextflow / Groovy (preserves legacy normalize_language("groovy") == "nextflow" contract)
    "nf": "nextflow",
    "nextflow": "nextflow",
    "groovy": "nextflow",
    "gradle": "nextflow",
    # LaTeX / TeX
    "tex": "latex",
    "latex": "latex",
    "plaintex": "latex",
    "bibtex": "latex",
    "bib": "latex",
    # JavaScript / TypeScript (preserves legacy normalize_language("ts"|"typescript") == "javascript")
    "js": "javascript",
    "javascript": "javascript",
    "jsx": "javascript",
    "mjs": "javascript",
    "cjs": "javascript",
    "ts": "javascript",
    "tsx": "javascript",
    "typescript": "javascript",
    # C / C++ (preserves legacy normalize_language("c"|"h") == "cpp")
    "c": "cpp",
    "cpp": "cpp",
    "c++": "cpp",
    "cxx": "cpp",
    "cc": "cpp",
    "h": "cpp",
    "hpp": "cpp",
    "hxx": "cpp",
    # C#
    "csharp": "csharp",
    "cs": "csharp",
    "c#": "csharp",
    # Rust
    "rust": "rust",
    "rs": "rust",
    # Go
    "go": "go",
    "golang": "go",
    # Java
    "java": "java",
    # SQL
    "sql": "sql",
    "sqlite": "sql",
    "postgres": "sql",
    "postgresql": "sql",
    "mysql": "sql",
    "tsql": "sql",
    "plsql": "sql",
    # CSS
    "css": "css",
    "scss": "css",
    "sass": "css",
    "less": "css",
    # JSON
    "json": "json",
    "jsonc": "json",
    "json5": "json",
    # YAML
    "yaml": "yaml",
    "yml": "yaml",
    # TOML
    "toml": "toml",
    # HTML / XML (preserves legacy normalize_language("html") == "xml")
    "html": "xml",
    "htm": "xml",
    "xhtml": "xml",
    "xml": "xml",
    "svg": "xml",
    "xsl": "xml",
    "xslt": "xml",
    "plist": "xml",
    # Markdown
    "md": "markdown",
    "markdown": "markdown",
    "qmd": "markdown",
    "rmd": "markdown",
    "rmarkdown": "markdown",
    # Scientific & Scripting Languages
    "julia": "julia",
    "jl": "julia",
    "matlab": "matlab",
    "octave": "matlab",
    "fortran": "fortran",
    "f90": "fortran",
    "f95": "fortran",
    "f77": "fortran",
    "f03": "fortran",
    "perl": "perl",
    "pl": "perl",
    "pm": "perl",
    "awk": "awk",
    "gawk": "awk",
    "mawk": "awk",
    "ruby": "ruby",
    "rb": "ruby",
    "php": "php",
    "kotlin": "kotlin",
    "kt": "kotlin",
    "kts": "kotlin",
    "swift": "swift",
    "scala": "scala",
    "sc": "scala",
    "snakemake": "snakemake",
    "smk": "snakemake",
    "snakefile": "snakemake",
    "dockerfile": "dockerfile",
    "docker": "dockerfile",
    "containerfile": "dockerfile",
    "makefile": "makefile",
    "make": "makefile",
    "mk": "makefile",
    "gnumake": "makefile",
    "powershell": "powershell",
    "ps1": "powershell",
    "pwsh": "powershell",
    "posh": "powershell",
    "diff": "diff",
    "patch": "diff",
    "udiff": "diff",
    "typst": "typst",
    "typ": "typst",
    "graphql": "graphql",
    "gql": "graphql",
    "plaintext": "plain",
    "plain": "plain",
    "text": "plain",
    "txt": "plain",
}

_LATEX_LISTINGS_MAP: Dict[str, str] = {
    "python": "Python",
    "r": "R",
    "bash": "bash",
    "java": "Java",
    "cpp": "C++",
    "csharp": "[Sharp]C",
    "sql": "SQL",
    "latex": "TeX",
    "xml": "XML",
    "matlab": "Matlab",
    "fortran": "Fortran",
    "perl": "Perl",
    "awk": "Awk",
    "ruby": "Ruby",
    "php": "PHP",
    "makefile": "make",
    "snakemake": "Python",
}


def normalize_language(lang: str) -> str:
    """
    Normalizes fenced-code or LaTeX language tags to canonical lowercase identifiers.

    Handles Quarto/R Markdown braces (``{python, echo=FALSE}``), CSS class prefixes
    (``language-python``, ``lang-r``, ``.bash``), and common aliases (``py`` -> ``python``,
    ``nf`` -> ``nextflow``, ``yml`` -> ``yaml``, ``c++`` -> ``cpp``, etc.).
    Returns ``"plain"`` when unknown or empty.
    """
    if not lang:
        return "plain"
    raw = str(lang).strip()
    if not raw:
        return "plain"

    # Strip Quarto / R Markdown curly-brace chunk header: {python, eval=FALSE}
    if raw.startswith("{") and "}" in raw:
        raw = raw[1 : raw.index("}")].strip()

    # Take first token before whitespace, comma, semicolon, or attribute block
    first_tok = re.split(r"[\s,;{(]+", raw, maxsplit=1)[0].strip()
    first_tok = first_tok.lstrip(".")
    lower = first_tok.lower()
    if lower.startswith("language-"):
        lower = lower[len("language-") :]
    elif lower.startswith("lang-"):
        lower = lower[len("lang-") :]

    return _LANGUAGE_ALIASES.get(lower, "plain")


def format_language_badge(language: str) -> str:
    """
    Returns an uppercase display badge label for a language tag (e.g. ``'PYTHON'``,
    ``'R'``, ``'BASH'``, ``'C++'``), or ``''`` when no language tag was supplied.
    """
    norm = normalize_language(language)
    if norm in LANGUAGE_DISPLAY_NAMES and LANGUAGE_DISPLAY_NAMES[norm]:
        return LANGUAGE_DISPLAY_NAMES[norm]
    raw = str(language or "").strip()
    if not raw:
        return ""
    if raw.startswith("{") and "}" in raw:
        raw = raw[1 : raw.index("}")].strip()
    tok = re.split(r"[\s,;{(]+", raw, maxsplit=1)[0].strip().lstrip(".")
    if tok.lower() in ("plain", "text", "txt", "none", ""):
        return ""
    return tok.upper()[:24]


def latex_listings_language(language: str) -> str:
    """
    Maps a language name/alias to a stock LaTeX ``listings`` built-in language specifier
    (``Python``, ``R``, ``bash``, ``Java``, ``C++``, ``SQL``, ``TeX``, ``XML``).
    Returns ``""`` when ``listings`` has no built-in dialect (e.g., Nextflow, JSON, YAML, plain).
    """
    norm = normalize_language(language)
    return _LATEX_LISTINGS_MAP.get(norm, "")


def latex_listings_options(language: str, caption: str = "") -> str:
    """
    Builds the bracketed option list for ``\\begin{lstlisting}[...]`` given a language tag.
    Uses native ``language=<dialect>`` when supported by stock ``listings``, and falls back
    to safe custom comment/string options for Nextflow, JavaScript, JSON, YAML, or unknown tags.
    """
    norm = normalize_language(language)
    opts: List[str] = []
    mapped = _LATEX_LISTINGS_MAP.get(norm, "")
    if mapped:
        opts.append(f"language={mapped}")
    elif norm in ("nextflow", "javascript", "rust", "go", "kotlin", "swift", "scala", "css", "typst"):
        opts.append("morecomment=[l]{//}")
        opts.append("morecomment=[s]{/*}{*/}")
        opts.append('morestring=[b]"')
        opts.append("morestring=[b]'")
    elif norm in ("yaml", "toml", "julia", "dockerfile", "powershell", "graphql"):
        opts.append("morecomment=[l]{\\#}")
        opts.append('morestring=[b]"')
        opts.append("morestring=[b]'")
    elif norm == "json":
        opts.append('morestring=[b]"')
    elif str(language or "").strip():
        # Safe generic comment/string rules for custom/unrecognized language tags
        opts.append("morecomment=[l]{\\#}")
        opts.append("morecomment=[l]{//}")
        opts.append('morestring=[b]"')

    if caption:
        opts.append(f"caption={{{caption}}}")
    return ", ".join(opts)


def format_latex_code_block(
    code: str,
    language: str = "python",
    font_size_pt: int = CODE_BLOCK_FONT_SIZE_PT,
    *,
    caption: str = "",
    label: str = "",
) -> str:
    """Format a 10 pt monospace LaTeX `lstlisting` block preserving spacing and wrapping cleanly."""
    pt = max(6, int(round(float(font_size_pt or CODE_BLOCK_FONT_SIZE_PT))))
    leading = max(pt + 2, int(round(pt * 1.2)))
    lang_raw = (language or "").strip()
    opts_parts: List[str] = []
    base_opts = latex_listings_options(lang_raw, caption=caption)
    if base_opts:
        opts_parts.append(base_opts)
    elif lang_raw and lang_raw.lower() not in ("plain", "plaintext", "text", "txt", "none"):
        opts_parts.append(f"language={lang_raw}")
    if label:
        opts_parts.append(f"label={{{label}}}")
    opts_parts.extend([
        f"basicstyle=\\ttfamily\\fontsize{{{pt}}}{{{leading}}}\\selectfont",
        "breaklines=true",
        "columns=fullflexible",
        "keepspaces=true",
    ])
    body = (code or "").strip("\n")
    return f"\\begin{{lstlisting}}[{', '.join(opts_parts)}]\n{body}\n\\end{{lstlisting}}"


def format_latex_inline_code(code: str, language: str = "") -> str:
    """Format inline LaTeX code as `\\texttt{...}` or `\\lstinline[...]|...|` when a language is set."""
    snippet = str(code or "")
    lang_clean = (language or "").strip()
    if lang_clean and "\n" not in snippet:
        for delim in ("|", "!", "+", "~", "@", "^", "/"):
            if delim not in snippet:
                mapped = latex_listings_language(lang_clean)
                opts = [f"language={mapped}"] if mapped else []
                opts.append(
                    f"basicstyle=\\ttfamily\\fontsize{{{CODE_BLOCK_FONT_SIZE_PT}}}"
                    f"{{{int(round(CODE_BLOCK_FONT_SIZE_PT * 1.2))}}}\\selectfont"
                )
                return f"\\lstinline[{', '.join(opts)}]{delim}{snippet}{delim}"
    return f"\\texttt{{{escape_latex_inline_code(snippet)}}}"


def format_markdown_code_block(code: str, language: str = "python") -> str:
    """Format a Markdown fenced code block safely (expanding fence length if backticks appear)."""
    lang_tag = (language or "").strip()
    if lang_tag.lower() in ("plain", "plaintext", "text", "txt", "none"):
        lang_tag = ""
    body = (code or "").strip("\n")
    fence = "```"
    while fence in body:
        fence += "`"
    return f"{fence}{lang_tag}\n{body}\n{fence}"


def format_markdown_inline_code(code: str) -> str:
    """Format an inline Markdown code span safely (doubling backticks when needed)."""
    snippet = str(code or "")
    if "`" not in snippet:
        return f"`{snippet}`"
    ticks = "``"
    while ticks in snippet:
        ticks += "`"
    pad = " " if (snippet.startswith("`") or snippet.endswith("`")) else ""
    return f"{ticks}{pad}{snippet}{pad}{ticks}"


def build_latex_lstset_preamble() -> str:
    """
    Emits clean, Overleaf- and TeX Live-compatible ``xcolor`` + ``listings`` color
    definitions and ``\\lstset{...}`` styling synchronized with ``LIGHT_PALETTE``.
    """
    kw_hex = LIGHT_PALETTE["keyword"][0]
    str_hex = LIGHT_PALETTE["string"][0]
    cmt_hex = LIGHT_PALETTE["comment"][0]
    plain_hex = LIGHT_PALETTE["plain"][0]
    return "\n".join(
        [
            "% Multi-Writer offline syntax highlighting style (xcolor + listings)",
            "\\definecolor{mwCodeBg}{HTML}{F1F5F9}",
            "\\definecolor{mwCodeAccent}{HTML}{0284C7}",
            f"\\definecolor{{mwCodeKeyword}}{{HTML}}{{{kw_hex}}}",
            f"\\definecolor{{mwCodeString}}{{HTML}}{{{str_hex}}}",
            f"\\definecolor{{mwCodeComment}}{{HTML}}{{{cmt_hex}}}",
            f"\\definecolor{{mwCodePlain}}{{HTML}}{{{plain_hex}}}",
            "\\lstset{",
            "  backgroundcolor=\\color{mwCodeBg},",
            "  basicstyle=\\ttfamily\\small\\color{mwCodePlain},",
            "  keywordstyle=\\color{mwCodeKeyword}\\bfseries,",
            "  stringstyle=\\color{mwCodeString},",
            "  commentstyle=\\color{mwCodeComment}\\itshape,",
            "  frame=leftline,",
            "  framerule=2pt,",
            "  rulecolor=\\color{mwCodeAccent},",
            "  breaklines=true,",
            "  columns=fullflexible,",
            "  keepspaces=true,",
            "  showstringspaces=false,",
            "  tabsize=4",
            "}",
        ]
    )


_LATEX_INLINE_CODE_ESCAPES: Dict[str, str] = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "_": r"\_",
    "%": r"\%",
    "#": r"\#",
    "&": r"\&",
    "$": r"\$",
    "^": r"\textasciicircum{}",
    "~": r"\textasciitilde{}",
}


def escape_latex_inline_code(code: str) -> str:
    """
    Single-pass LaTeX escaper for inline ``\\texttt{...}`` spans.
    Safely escapes ``_``, ``%``, ``#``, ``&``, ``$``, ``{``, ``}``, ``^``, ``~``, and ``\\``
    without double-escaping.
    """
    if not code:
        return ""
    return "".join(_LATEX_INLINE_CODE_ESCAPES.get(ch, ch) for ch in code)


# ==============================================================================
# 3. Language Lexicon Tables
# ==============================================================================

_PYTHON_KEYWORDS: FrozenSet[str] = frozenset({
    "False", "None", "True", "and", "as", "assert", "async", "await", "break",
    "case", "class", "continue", "def", "del", "elif", "else", "except",
    "finally", "for", "from", "global", "if", "import", "in", "is", "lambda",
    "match", "nonlocal", "not", "or", "pass", "raise", "return", "try",
    "while", "with", "yield",
})

_PYTHON_BUILTINS: FrozenSet[str] = frozenset({
    "abs", "all", "any", "ascii", "bin", "bool", "breakpoint", "bytearray",
    "bytes", "callable", "chr", "classmethod", "compile", "complex", "delattr",
    "dict", "dir", "divmod", "enumerate", "eval", "exec", "filter", "float",
    "format", "frozenset", "getattr", "globals", "hasattr", "hash", "help",
    "hex", "id", "input", "int", "isinstance", "issubclass", "iter", "len",
    "list", "locals", "map", "max", "memoryview", "min", "next", "object",
    "oct", "open", "ord", "pow", "print", "property", "range", "repr",
    "reversed", "round", "set", "setattr", "slice", "sorted", "staticmethod",
    "str", "sum", "super", "tuple", "type", "vars", "zip", "self", "cls",
    "Exception", "ValueError", "TypeError", "KeyError", "IndexError",
    "RuntimeError", "FileNotFoundError", "OSError", "NotImplementedError",
})

_R_KEYWORDS: FrozenSet[str] = frozenset({
    "if", "else", "repeat", "while", "function", "for", "in", "next", "break",
    "TRUE", "FALSE", "NULL", "Inf", "NaN", "NA", "NA_integer_", "NA_real_",
    "NA_complex_", "NA_character_", "return", "library", "require", "source",
})

_R_BUILTINS: FrozenSet[str] = frozenset({
    "c", "list", "data.frame", "tibble", "matrix", "vector", "factor", "array",
    "length", "nrow", "ncol", "dim", "names", "colnames", "rownames", "sum",
    "mean", "median", "sd", "var", "min", "max", "range", "summary", "str",
    "head", "tail", "print", "cat", "paste", "paste0", "sprintf", "grep",
    "grepl", "gsub", "sub", "lapply", "sapply", "vapply", "apply", "tapply",
    "mapply", "Map", "Filter", "Reduce", "subset", "merge", "rbind", "cbind",
    "seq", "rep", "which", "is.na", "is.null", "as.numeric", "as.character",
    "as.factor", "as.data.frame", "ggplot", "aes", "theme", "geom_point",
    "geom_line", "geom_bar", "read.csv", "read.table", "write.csv",
    "write.table", "stop", "warning", "message", "tryCatch", "mutate",
    "select", "filter", "summarise", "summarize", "group_by", "arrange",
})

_BASH_KEYWORDS: FrozenSet[str] = frozenset({
    "if", "then", "else", "elif", "fi", "for", "in", "do", "done", "while",
    "until", "case", "esac", "function", "select", "time", "coproc", "return",
    "exit", "break", "continue", "local", "export", "readonly", "declare",
    "typeset", "unset", "shift", "source", "trap", "eval", "exec", "set",
})

_BASH_BUILTINS: FrozenSet[str] = frozenset({
    "echo", "printf", "cd", "pwd", "ls", "cp", "mv", "rm", "mkdir", "rmdir",
    "cat", "head", "tail", "grep", "egrep", "fgrep", "sed", "awk", "cut",
    "sort", "uniq", "wc", "find", "xargs", "tr", "tee", "chmod", "chown",
    "ln", "tar", "gzip", "gunzip", "curl", "wget", "git", "test", "true",
    "false", "read", "python", "python3", "Rscript", "nextflow", "samtools",
    "bcftools", "bedtools", "sbatch", "squeue", "sacct", "singularity",
    "apptainer", "docker", "module", "conda", "mamba",
})

_NEXTFLOW_KEYWORDS: FrozenSet[str] = frozenset({
    "process", "workflow", "include", "from", "as", "input", "output",
    "script", "shell", "exec", "stub", "when", "take", "main", "emit", "def",
    "if", "else", "for", "while", "switch", "case", "default", "return",
    "try", "catch", "finally", "throw", "new", "class", "import", "package",
    "in", "true", "false", "null", "nextflow", "enable", "dsl", "params",
    "profiles", "plugins", "process", "manifest", "docker", "singularity",
    "apptainer", "slurm",
})

_NEXTFLOW_BUILTINS: FrozenSet[str] = frozenset({
    "Channel", "channel", "val", "path", "file", "env", "stdin", "stdout",
    "tuple", "each", "tag", "label", "cpus", "memory", "time", "queue",
    "container", "conda", "publishDir", "errorStrategy", "maxRetries",
    "cache", "stageInMode", "scratch", "executor", "clusterOptions", "ext",
    "task", "workDir", "projectDir", "launchDir", "baseDir", "println",
    "error", "log", "fromPath", "fromFilePairs", "of", "value", "empty",
    "map", "flatMap", "filter", "branch", "join", "combine", "groupTuple",
    "collect", "mix", "concat", "view", "set", "into", "optional", "emit",
})

_JS_KEYWORDS: FrozenSet[str] = frozenset({
    "async", "await", "break", "case", "catch", "class", "const", "continue",
    "debugger", "default", "delete", "do", "else", "enum", "export",
    "extends", "false", "finally", "for", "from", "function", "get", "if",
    "implements", "import", "in", "instanceof", "interface", "let", "new",
    "null", "of", "private", "protected", "public", "readonly", "return",
    "set", "static", "super", "switch", "this", "throw", "true", "try",
    "type", "typeof", "undefined", "var", "void", "while", "with", "yield",
    "as", "keyof", "namespace", "declare",
})

_JS_BUILTINS: FrozenSet[str] = frozenset({
    "console", "Math", "Object", "Array", "String", "Number", "Boolean",
    "Promise", "Map", "Set", "Date", "RegExp", "Error", "JSON", "Symbol",
    "BigInt", "parseInt", "parseFloat", "isNaN", "setTimeout", "setInterval",
    "fetch", "document", "window", "globalThis", "require", "module",
    "exports",
})

_CPP_KEYWORDS: FrozenSet[str] = frozenset({
    "alignas", "alignof", "auto", "bool", "break", "case", "catch", "char",
    "char16_t", "char32_t", "class", "const", "constexpr", "const_cast",
    "continue", "decltype", "default", "delete", "do", "double",
    "dynamic_cast", "else", "enum", "explicit", "export", "extern", "false",
    "float", "for", "friend", "goto", "if", "inline", "int", "long",
    "mutable", "namespace", "new", "noexcept", "nullptr", "operator",
    "override", "private", "protected", "public", "register",
    "reinterpret_cast", "return", "short", "signed", "sizeof", "static",
    "static_assert", "static_cast", "struct", "switch", "template", "this",
    "throw", "true", "try", "typedef", "typeid", "typename", "union",
    "unsigned", "using", "virtual", "void", "volatile", "wchar_t", "while",
    "size_t", "int8_t", "int16_t", "int32_t", "int64_t", "uint8_t",
    "uint16_t", "uint32_t", "uint64_t",
})

_CPP_BUILTINS: FrozenSet[str] = frozenset({
    "std", "cout", "cin", "cerr", "endl", "string", "vector", "map",
    "unordered_map", "set", "pair", "tuple", "unique_ptr", "shared_ptr",
    "make_unique", "make_shared", "printf", "fprintf", "sprintf", "malloc",
    "calloc", "realloc", "free", "memcpy", "memset", "strlen", "assert",
    "NULL",
})

_JAVA_KEYWORDS: FrozenSet[str] = frozenset({
    "abstract", "assert", "boolean", "break", "byte", "case", "catch", "char",
    "class", "const", "continue", "default", "do", "double", "else", "enum",
    "extends", "false", "final", "finally", "float", "for", "goto", "if",
    "implements", "import", "instanceof", "int", "interface", "long",
    "native", "new", "null", "package", "private", "protected", "public",
    "record", "return", "sealed", "short", "static", "strictfp", "super",
    "switch", "synchronized", "this", "throw", "throws", "transient", "true",
    "try", "var", "void", "volatile", "while", "yield",
})

_JAVA_BUILTINS: FrozenSet[str] = frozenset({
    "System", "String", "Object", "Integer", "Long", "Double", "Float",
    "Boolean", "Character", "List", "ArrayList", "Map", "HashMap", "Set",
    "HashSet", "Optional", "Stream", "Arrays", "Collections", "Math",
    "Exception", "RuntimeException", "Override", "Deprecated",
})

_SQL_KEYWORDS: FrozenSet[str] = frozenset({
    "SELECT", "FROM", "WHERE", "JOIN", "INNER", "LEFT", "RIGHT", "FULL",
    "OUTER", "CROSS", "ON", "USING", "GROUP", "BY", "HAVING", "ORDER", "ASC",
    "DESC", "LIMIT", "OFFSET", "INSERT", "INTO", "VALUES", "UPDATE", "SET",
    "DELETE", "CREATE", "ALTER", "DROP", "TABLE", "VIEW", "INDEX", "TRIGGER",
    "DATABASE", "SCHEMA", "IF", "EXISTS", "NOT", "NULL", "PRIMARY", "KEY",
    "FOREIGN", "REFERENCES", "UNIQUE", "CHECK", "DEFAULT", "CONSTRAINT", "AS",
    "DISTINCT", "ALL", "UNION", "INTERSECT", "EXCEPT", "AND", "OR", "IN",
    "BETWEEN", "LIKE", "ILIKE", "IS", "CASE", "WHEN", "THEN", "ELSE", "END",
    "WITH", "RECURSIVE", "OVER", "PARTITION", "BEGIN", "COMMIT", "ROLLBACK",
    "TRANSACTION", "PRAGMA", "EXPLAIN", "ANALYZE", "VACUUM", "TRUE", "FALSE",
    "INTEGER", "INT", "BIGINT", "REAL", "FLOAT", "DOUBLE", "NUMERIC",
    "DECIMAL", "TEXT", "VARCHAR", "CHAR", "BLOB", "BOOLEAN", "DATE",
    "TIMESTAMP",
})

_SQL_BUILTINS: FrozenSet[str] = frozenset({
    "COUNT", "SUM", "AVG", "MIN", "MAX", "COALESCE", "NULLIF", "IFNULL",
    "CAST", "LOWER", "UPPER", "LENGTH", "SUBSTR", "SUBSTRING", "TRIM",
    "REPLACE", "ROUND", "ABS", "NOW", "CURRENT_TIMESTAMP", "ROW_NUMBER",
    "RANK", "DENSE_RANK", "LAG", "LEAD", "GROUP_CONCAT", "JSON_EXTRACT",
})

_LATEX_KEYWORDS: FrozenSet[str] = frozenset({
    "documentclass", "usepackage", "newcommand", "renewcommand",
    "providecommand", "DeclareMathOperator", "begin", "end", "input",
    "include", "part", "chapter", "section", "subsection", "subsubsection",
    "paragraph", "subparagraph", "title", "author", "date", "maketitle",
    "tableofcontents", "listoffigures", "listoftables", "bibliography",
    "bibliographystyle", "addbibresource", "printbibliography", "label",
    "ref", "eqref", "cref", "Cref", "autoref", "pageref", "nameref", "cite",
    "parencite", "textcite", "autocite", "citep", "citet", "caption",
    "includegraphics", "item", "appendix", "footnote",
})

_YAML_KEYWORDS: FrozenSet[str] = frozenset({
    "true", "false", "yes", "no", "on", "off", "null", "~",
})

_RUST_KEYWORDS: FrozenSet[str] = frozenset({
    "as", "async", "await", "break", "const", "continue", "crate", "dyn", "else",
    "enum", "extern", "false", "fn", "for", "if", "impl", "in", "let", "loop",
    "match", "mod", "move", "mut", "pub", "ref", "return", "self", "Self",
    "static", "struct", "super", "trait", "true", "type", "unsafe", "use",
    "where", "while",
})
_RUST_BUILTINS: FrozenSet[str] = frozenset({
    "Option", "Some", "None", "Result", "Ok", "Err", "Vec", "String", "Box",
    "Rc", "Arc", "HashMap", "HashSet", "println", "eprintln", "format", "vec",
    "i8", "i16", "i32", "i64", "i128", "isize", "u8", "u16", "u32", "u64",
    "u128", "usize", "f32", "f64", "bool", "char", "str",
})

_GO_KEYWORDS: FrozenSet[str] = frozenset({
    "break", "case", "chan", "const", "continue", "default", "defer", "else",
    "fallthrough", "for", "func", "go", "goto", "if", "import", "interface",
    "map", "package", "range", "return", "select", "struct", "switch", "type",
    "var", "true", "false", "nil", "iota",
})
_GO_BUILTINS: FrozenSet[str] = frozenset({
    "append", "cap", "close", "complex", "copy", "delete", "imag", "len",
    "make", "new", "panic", "print", "println", "real", "recover", "error",
    "string", "bool", "byte", "rune", "int", "int32", "int64", "uint", "float64",
    "fmt", "os", "io", "sync", "context",
})

_CSHARP_KEYWORDS: FrozenSet[str] = frozenset({
    "abstract", "as", "async", "await", "base", "bool", "break", "byte", "case",
    "catch", "char", "checked", "class", "const", "continue", "decimal", "default",
    "delegate", "do", "double", "else", "enum", "event", "explicit", "extern",
    "false", "finally", "fixed", "float", "for", "foreach", "goto", "if",
    "implicit", "in", "int", "interface", "internal", "is", "lock", "long",
    "namespace", "new", "null", "object", "operator", "out", "override", "params",
    "private", "protected", "public", "readonly", "record", "ref", "return",
    "sealed", "short", "sizeof", "static", "string", "struct", "switch", "this",
    "throw", "true", "try", "typeof", "uint", "ulong", "unchecked", "unsafe",
    "ushort", "using", "var", "virtual", "void", "volatile", "while", "yield",
})
_CSHARP_BUILTINS: FrozenSet[str] = frozenset({
    "Console", "String", "List", "Dictionary", "HashSet", "Task", "Math",
    "Enumerable", "Exception", "Guid", "DateTime", "TimeSpan", "Span", "StringBuilder",
})

_KOTLIN_KEYWORDS: FrozenSet[str] = frozenset({
    "as", "break", "class", "companion", "const", "continue", "data", "do",
    "else", "enum", "false", "final", "for", "fun", "if", "import", "in",
    "init", "inner", "interface", "internal", "is", "lateinit", "null", "object",
    "open", "operator", "override", "package", "private", "protected", "public",
    "return", "sealed", "super", "suspend", "this", "throw", "true", "try",
    "typealias", "val", "var", "vararg", "when", "where", "while",
})
_KOTLIN_BUILTINS: FrozenSet[str] = frozenset({
    "println", "print", "listOf", "mutableListOf", "mapOf", "setOf", "arrayOf",
    "Int", "Long", "Double", "Float", "Boolean", "String", "Unit", "Any", "Nothing",
})

_SWIFT_KEYWORDS: FrozenSet[str] = frozenset({
    "actor", "as", "associatedtype", "async", "await", "break", "case", "catch",
    "class", "continue", "default", "defer", "deinit", "do", "else", "enum",
    "extension", "fallthrough", "false", "fileprivate", "for", "func", "guard",
    "if", "import", "in", "init", "inout", "internal", "is", "let", "nil",
    "open", "operator", "private", "protocol", "public", "repeat", "rethrows",
    "return", "self", "Self", "static", "struct", "subscript", "super", "switch",
    "throw", "throws", "true", "try", "typealias", "var", "where", "while",
})
_SWIFT_BUILTINS: FrozenSet[str] = frozenset({
    "print", "Int", "Double", "Float", "Bool", "String", "Array", "Dictionary",
    "Set", "Optional", "Result", "Error", "Codable", "Equatable", "Hashable",
})

_SCALA_KEYWORDS: FrozenSet[str] = frozenset({
    "abstract", "case", "catch", "class", "def", "do", "else", "enum", "export",
    "extends", "false", "final", "finally", "for", "given", "if", "implicit",
    "import", "lazy", "match", "new", "null", "object", "override", "package",
    "private", "protected", "return", "sealed", "super", "then", "this", "throw",
    "trait", "true", "try", "type", "using", "val", "var", "while", "with", "yield",
})
_SCALA_BUILTINS: FrozenSet[str] = frozenset({
    "println", "print", "List", "Seq", "Vector", "Map", "Set", "Option", "Some",
    "None", "Either", "Try", "Future", "Int", "Long", "Double", "Boolean", "String", "Unit",
})

_JULIA_KEYWORDS: FrozenSet[str] = frozenset({
    "abstract", "baremodule", "begin", "break", "catch", "const", "continue",
    "do", "else", "elseif", "end", "export", "false", "finally", "for",
    "function", "global", "if", "import", "in", "isa", "let", "local", "macro",
    "module", "mutable", "primitive", "quote", "return", "struct", "true", "try",
    "using", "where", "while",
})
_JULIA_BUILTINS: FrozenSet[str] = frozenset({
    "println", "print", "show", "length", "size", "push!", "pop!", "map",
    "filter", "reduce", "sum", "mean", "zeros", "ones", "rand", "Array",
    "Vector", "Matrix", "Dict", "Set", "Tuple", "Float64", "Int64", "String", "Bool",
})

_MATLAB_KEYWORDS: FrozenSet[str] = frozenset({
    "break", "case", "catch", "classdef", "continue", "else", "elseif", "end",
    "for", "function", "global", "if", "methods", "otherwise", "parfor",
    "persistent", "properties", "return", "spmd", "switch", "try", "while",
    "true", "false",
})
_MATLAB_BUILTINS: FrozenSet[str] = frozenset({
    "disp", "fprintf", "sprintf", "zeros", "ones", "eye", "linspace", "meshgrid",
    "plot", "figure", "xlabel", "ylabel", "title", "legend", "size", "length",
    "sum", "mean", "std", "min", "max", "abs", "sqrt", "exp", "log", "sin", "cos",
})

_FORTRAN_KEYWORDS: FrozenSet[str] = frozenset({
    "PROGRAM", "END", "SUBROUTINE", "FUNCTION", "MODULE", "USE", "IMPLICIT",
    "NONE", "INTEGER", "REAL", "DOUBLE", "PRECISION", "COMPLEX", "LOGICAL",
    "CHARACTER", "PARAMETER", "DIMENSION", "ALLOCATABLE", "ALLOCATE", "DEALLOCATE",
    "INTENT", "IN", "OUT", "INOUT", "IF", "THEN", "ELSE", "ELSEIF", "ENDIF",
    "DO", "ENDDO", "WHILE", "CYCLE", "EXIT", "SELECT", "CASE", "CALL", "RETURN",
    "CONTAINS", "PRINT", "WRITE", "READ", "OPEN", "CLOSE", "TYPE", "INTERFACE",
})
_FORTRAN_BUILTINS: FrozenSet[str] = frozenset({
    "SIN", "COS", "TAN", "EXP", "LOG", "SQRT", "ABS", "MOD", "MAX", "MIN",
    "SUM", "DOT_PRODUCT", "MATMUL", "SIZE", "SHAPE", "RESHAPE", "LEN", "TRIM",
})

_PERL_KEYWORDS: FrozenSet[str] = frozenset({
    "my", "our", "local", "sub", "if", "elsif", "else", "unless", "while",
    "until", "for", "foreach", "last", "next", "redo", "return", "use",
    "require", "package", "BEGIN", "END", "die", "warn", "eval", "do",
    "and", "or", "not", "eq", "ne", "lt", "gt", "le", "ge", "cmp",
})
_PERL_BUILTINS: FrozenSet[str] = frozenset({
    "print", "printf", "say", "chomp", "chop", "split", "join", "push", "pop",
    "shift", "unshift", "keys", "values", "each", "exists", "delete", "sort",
    "map", "grep", "open", "close", "defined", "undef", "scalar", "length",
})

_AWK_KEYWORDS: FrozenSet[str] = frozenset({
    "BEGIN", "END", "BEGINFILE", "ENDFILE", "if", "else", "while", "do", "for",
    "in", "break", "continue", "delete", "exit", "next", "nextfile", "function",
    "return", "print", "printf", "getline",
})
_AWK_BUILTINS: FrozenSet[str] = frozenset({
    "NR", "NF", "FNR", "FS", "OFS", "RS", "ORS", "FILENAME", "ENVIRON",
    "length", "substr", "index", "split", "sub", "gsub", "match", "sprintf",
    "tolower", "toupper", "int", "sqrt", "log", "exp", "sin", "cos",
})

_RUBY_KEYWORDS: FrozenSet[str] = frozenset({
    "BEGIN", "END", "alias", "and", "begin", "break", "case", "class", "def",
    "defined?", "do", "else", "elsif", "end", "ensure", "false", "for", "if",
    "in", "module", "next", "nil", "not", "or", "redo", "rescue", "retry",
    "return", "self", "super", "then", "true", "undef", "unless", "until",
    "when", "while", "yield", "require", "require_relative", "include", "extend",
})
_RUBY_BUILTINS: FrozenSet[str] = frozenset({
    "puts", "print", "p", "gets", "Array", "Hash", "String", "Integer", "Float",
    "File", "Dir", "Enumerable", "attr_reader", "attr_writer", "attr_accessor", "raise",
})

_PHP_KEYWORDS: FrozenSet[str] = frozenset({
    "abstract", "and", "array", "as", "break", "callable", "case", "catch",
    "class", "clone", "const", "continue", "declare", "default", "do", "echo",
    "else", "elseif", "empty", "enddeclare", "endfor", "endforeach", "endif",
    "endswitch", "endwhile", "enum", "extends", "false", "final", "finally",
    "fn", "for", "foreach", "function", "global", "goto", "if", "implements",
    "include", "include_once", "instanceof", "interface", "isset", "list",
    "match", "namespace", "new", "null", "or", "print", "private", "protected",
    "public", "readonly", "require", "require_once", "return", "static",
    "switch", "throw", "trait", "true", "try", "unset", "use", "var", "while", "yield",
})
_PHP_BUILTINS: FrozenSet[str] = frozenset({
    "count", "strlen", "substr", "strpos", "str_replace", "explode", "implode",
    "array_map", "array_filter", "array_merge", "json_encode", "json_decode",
    "var_dump", "print_r", "sprintf", "preg_match", "file_get_contents",
})

_SNAKEMAKE_KEYWORDS: FrozenSet[str] = _PYTHON_KEYWORDS | frozenset({
    "rule", "checkpoint", "module", "use", "input", "output", "params", "log",
    "threads", "resources", "shell", "run", "script", "notebook", "wrapper",
    "conda", "container", "singularity", "envmodules", "shadow", "group",
    "priority", "wildcard_constraints", "configfile", "include", "localrules",
    "ruleorder", "pepfile", "pepschema", "scattergather", "default_target",
})
_SNAKEMAKE_BUILTINS: FrozenSet[str] = _PYTHON_BUILTINS | frozenset({
    "expand", "temp", "protected", "directory", "touch", "pipe", "ancient",
    "multiext", "unpack", "config", "wildcards", "workflow", "checkpoints", "rules",
})

_DOCKERFILE_KEYWORDS: FrozenSet[str] = frozenset({
    "FROM", "AS", "RUN", "CMD", "LABEL", "MAINTAINER", "EXPOSE", "ENV", "ADD",
    "COPY", "ENTRYPOINT", "VOLUME", "USER", "WORKDIR", "ARG", "ONBUILD",
    "STOPSIGNAL", "HEALTHCHECK", "SHELL",
})

_POWERSHELL_KEYWORDS: FrozenSet[str] = frozenset({
    "begin", "break", "catch", "class", "continue", "data", "define", "do",
    "dynamicparam", "else", "elseif", "end", "enum", "exit", "filter", "finally",
    "for", "foreach", "from", "function", "hidden", "if", "in", "param",
    "process", "return", "static", "switch", "throw", "trap", "try", "until",
    "using", "var", "while", "workflow",
})
_POWERSHELL_BUILTINS: FrozenSet[str] = frozenset({
    "Write-Host", "Write-Output", "Write-Error", "Write-Warning", "Get-Item",
    "Get-ChildItem", "Get-Content", "Set-Content", "Select-Object", "Where-Object",
    "ForEach-Object", "Sort-Object", "Measure-Object", "Test-Path", "New-Item",
    "Remove-Item", "Copy-Item", "Move-Item", "Invoke-Command", "Import-Module",
})

_GRAPHQL_KEYWORDS: FrozenSet[str] = frozenset({
    "query", "mutation", "subscription", "fragment", "on", "type", "interface",
    "union", "enum", "input", "extend", "scalar", "schema", "directive",
    "implements", "repeatable", "true", "false", "null",
})
_GRAPHQL_BUILTINS: FrozenSet[str] = frozenset({
    "Int", "Float", "String", "Boolean", "ID",
})

_TYPST_KEYWORDS: FrozenSet[str] = frozenset({
    "let", "set", "show", "import", "include", "if", "else", "for", "in",
    "while", "break", "continue", "return", "and", "or", "not", "none", "auto",
    "true", "false", "context",
})
_TYPST_BUILTINS: FrozenSet[str] = frozenset({
    "heading", "text", "par", "page", "figure", "table", "grid", "align",
    "block", "box", "stack", "cite", "bibliography", "footnote", "ref", "label",
    "math", "emph", "strong", "raw", "image", "link", "outline", "numbering",
})


# ==============================================================================
# 4. ReDoS-Safe Linear-Time Tokenizers
# ==============================================================================

def _emit(out: List[Tuple[str, str]], tok_type: str, text: str) -> None:
    """Appends ``(tok_type, text)`` while coalescing adjacent tokens of identical type."""
    if not text:
        return
    if out and out[-1][0] == tok_type:
        out[-1] = (tok_type, out[-1][1] + text)
    else:
        out.append((tok_type, text))


def _scan_quoted_single_line(code: str, start: int, quote: str, allow_escape: bool = True) -> int:
    """
    O(L) linear scanner for single-line quoted strings without regex backtracking.
    Stops at matching unescaped ``quote``, newline, or EOF.
    """
    n = len(code)
    i = start + 1
    while i < n:
        ch = code[i]
        if ch == "\n":
            return i
        if allow_escape and ch == "\\":
            i += 2 if (i + 1 < n and code[i + 1] != "\n") else 1
            continue
        if ch == quote:
            return i + 1
        i += 1
    return n


def _scan_sql_string(code: str, start: int, quote: str) -> int:
    """O(L) linear scanner for SQL strings supporting doubled-quote escapes (``''``)."""
    n = len(code)
    i = start + 1
    while i < n:
        ch = code[i]
        if ch == quote:
            if i + 1 < n and code[i + 1] == quote:
                i += 2
                continue
            return i + 1
        i += 1
    return n


def _scan_triple_quoted(code: str, start: int, delim: str, is_raw: bool = False) -> int:
    """O(L) linear scanner for triple-quoted Python/Groovy strings using C-speed ``str.find``."""
    n = len(code)
    i = start + len(delim)
    while i < n:
        hit = code.find(delim, i)
        if hit == -1:
            return n
        if not is_raw:
            # Count consecutive preceding backslashes to check if delim is escaped
            bs = 0
            k = hit - 1
            while k >= start + len(delim) and code[k] == "\\":
                bs += 1
                k -= 1
            if bs % 2 == 1:
                i = hit + 1
                continue
        return hit + len(delim)
    return n


def _scan_block_comment(code: str, start: int, closer: str) -> int:
    """O(L) linear scanner for block comments (``/*...*/``, ``<!--...-->``)."""
    hit = code.find(closer, start + 2)
    return (hit + len(closer)) if hit != -1 else len(code)


# Compiled single-pass master regexes (all linear, disjoint branches, no nested quantifiers)

_PY_MASTER_RE = re.compile(
    r"(?P<comment>#[^\n]*)"
    r"|(?P<tri>[rRbBuUfF]{0,2}(?:\"\"\"|'''))"
    r"|(?P<str>[rRbBuUfF]{0,2}[\"'])"
    r"|(?P<decorator>@[A-Za-z_][A-Za-z0-9_.]*)"
    r"|(?P<number>\b(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|\d[\d_]*(?:\.[\d_]*)?(?:[eE][+-]?\d[\d_]*)?[jJ]?)\b)"
    r"|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<operator>->|:=|\*\*|//|<<|>>|[+\-*/%&|^~<>!=]=?)"
)

_R_MASTER_RE = re.compile(
    r"(?P<comment>#[^\n]*)"
    r"|(?P<str>[\"'])"
    r"|(?P<number>\b(?:0[xX][0-9a-fA-F]+|\d+(?:\.\d*)?(?:[eE][+-]?\d+)?[Li]?)\b)"
    r"|(?P<operator>%>%|\|>|<<-|->>|<-|->|:::|::|%[^%\s\n]+%|==|!=|<=|>=|[+\-*/^$=<>!&|~])"
    r"|(?P<ident>[A-Za-z][A-Za-z0-9_.]*|\.[A-Za-z][A-Za-z0-9_.]*)"
)

_BASH_MASTER_RE = re.compile(
    r"(?P<comment>(?:^|(?<=[\s;|&]))#[^\n]*)"
    r"|(?P<str>[\"'])"
    r"|(?P<var>\$\{[A-Za-z0-9_#%/:.\-!?*+@]+\}|\$[A-Za-z_][A-Za-z0-9_]*|\$[@*#?$!0-9\-])"
    r"|(?P<flag>(?:^|(?<=\s))--?[A-Za-z0-9][A-Za-z0-9_\-]*)"
    r"|(?P<number>\b\d+(?:\.\d+)?\b)"
    r"|(?P<ident>[A-Za-z_][A-Za-z0-9_\-]*)"
    r"|(?P<operator>&&|\|\||>>|<<|2>&1|[|&;<>]=?|=)",
    re.MULTILINE,
)

_C_STYLE_MASTER_RE = re.compile(
    r"(?P<lcomment>//[^\n]*)"
    r"|(?P<bcomment>/\*)"
    r"|(?P<preproc>^[ \t]*#[ \t]*[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<tri>\"\"\"|''')"
    r"|(?P<str>[\"'`])"
    r"|(?P<decorator>@[A-Za-z_$][A-Za-z0-9_$.]*)"
    r"|(?P<number>\b(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|\d[\d_]*(?:\.[\d_]*)?(?:[eE][+-]?\d[\d_]*)?[fFdDlLuU]*)\b)"
    r"|(?P<ident>[A-Za-z_$][A-Za-z0-9_$]*)"
    r"|(?P<operator>===|!==|=>|\?\?|\?\.|::|->|<<|>>|&&|\|\||==~|=~|\*\*|[+\-*/%&|^~<>!=]=?)",
    re.MULTILINE,
)

_SQL_MASTER_RE = re.compile(
    r"(?P<lcomment>--[^\n]*)"
    r"|(?P<bcomment>/\*)"
    r"|(?P<str>[\"'])"
    r"|(?P<number>\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)"
    r"|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<operator><>|!=|<=|>=|\|\||[=<>+\-*/%])"
)

_LATEX_MASTER_RE = re.compile(
    r"(?P<comment>(?<!\\)%[^\n]*)"
    r"|(?P<env>\\(?:begin|end)\{[A-Za-z0-9_*]+\})"
    r"|(?P<cmd>\\[A-Za-z@]+\*?)"
    r"|(?P<math>\$\$|\$|\\\[|\\\]|\\\(|\\\))"
    r"|(?P<escaped>\\[%&#$_{}~^\\])"
    r"|(?P<number>\b\d+(?:\.\d+)?(?:pt|em|ex|cm|mm|in|bp|pc)?\b)"
)

_JSON_MASTER_RE = re.compile(
    r'(?P<str>")'
    r"|(?P<keyword>\b(?:true|false|null)\b)"
    r"|(?P<number>-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?)"
    r"|(?P<operator>:)"
)

_YAML_LINE_KEY_RE = re.compile(
    r"^(?P<prefix>[ \t]*(?:-[ \t]+)?)(?P<key>[A-Za-z0-9_.\-/][A-Za-z0-9_.\-/ ]*?)(?P<colon>[ \t]*:)(?=(?:\s|$))"
)

_YAML_VALUE_RE = re.compile(
    r"(?P<comment>(?:^|(?<=\s))#[^\n]*)"
    r"|(?P<str>[\"'])"
    r"|(?P<decorator>[&*][A-Za-z0-9_\-]+|!!?[A-Za-z0-9_./\-]+)"
    r"|(?P<keyword>\b(?:true|false|yes|no|on|off|null)\b|~(?=\s|$))"
    r"|(?P<number>(?:^|(?<=[\s,\[{]))[+-]?(?:0[xX][0-9a-fA-F]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)(?=[\s,\]}]|$))",
    re.IGNORECASE,
)

_MD_INLINE_RE = re.compile(
    r"(?P<code>`[^`\n]+`)"
    r"|(?P<bold>\*\*[^*\n]+\*\*)"
    r"|(?P<italic>(?<!\*)\*[^*\n]+\*(?!\*))"
    r"|(?P<link>!?\[[^\]\n]+\]\([^)\n]+\))"
)


def _tokenize_python(code: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    n = len(code)
    pos = 0
    expect_func_name = False

    while pos < n:
        m = _PY_MASTER_RE.search(code, pos)
        if not m:
            _emit(out, "plain", code[pos:])
            break
        if m.start() > pos:
            gap = code[pos : m.start()]
            _emit(out, "plain", gap)
            if gap.strip():
                expect_func_name = False

        kind = m.lastgroup
        if kind == "comment":
            _emit(out, "comment", m.group(0))
            pos = m.end()
            expect_func_name = False
        elif kind == "tri":
            prefix_and_delim = m.group(0)
            delim = prefix_and_delim[-3:]
            prefix = prefix_and_delim[:-3]
            is_raw = "r" in prefix.lower()
            end = _scan_triple_quoted(code, m.start() + len(prefix), delim, is_raw=is_raw)
            _emit(out, "string", code[m.start() : end])
            pos = end
            expect_func_name = False
        elif kind == "str":
            tok = m.group(0)
            quote = tok[-1]
            end = _scan_quoted_single_line(code, m.end() - 1, quote, allow_escape=True)
            _emit(out, "string", code[m.start() : end])
            pos = end
            expect_func_name = False
        elif kind == "decorator":
            _emit(out, "decorator", m.group(0))
            pos = m.end()
            expect_func_name = False
        elif kind == "number":
            _emit(out, "number", m.group(0))
            pos = m.end()
            expect_func_name = False
        elif kind == "operator":
            _emit(out, "operator", m.group(0))
            pos = m.end()
            expect_func_name = False
        elif kind == "ident":
            word = m.group(0)
            if expect_func_name:
                _emit(out, "function", word)
                expect_func_name = False
            elif word in _PYTHON_KEYWORDS:
                _emit(out, "keyword", word)
                expect_func_name = word in ("def", "class")
            elif word in _PYTHON_BUILTINS:
                _emit(out, "builtin", word)
            elif m.end() < n and code[m.end()] == "(":
                _emit(out, "function", word)
            else:
                _emit(out, "plain", word)
            pos = m.end()
    return out


def _tokenize_r(code: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    n = len(code)
    pos = 0
    while pos < n:
        m = _R_MASTER_RE.search(code, pos)
        if not m:
            _emit(out, "plain", code[pos:])
            break
        if m.start() > pos:
            _emit(out, "plain", code[pos : m.start()])
        kind = m.lastgroup
        if kind == "comment":
            _emit(out, "comment", m.group(0))
            pos = m.end()
        elif kind == "str":
            end = _scan_quoted_single_line(code, m.start(), m.group(0), allow_escape=True)
            _emit(out, "string", code[m.start() : end])
            pos = end
        elif kind == "number":
            _emit(out, "number", m.group(0))
            pos = m.end()
        elif kind == "operator":
            _emit(out, "operator", m.group(0))
            pos = m.end()
        elif kind == "ident":
            word = m.group(0)
            if word in _R_KEYWORDS:
                _emit(out, "keyword", word)
            elif word in _R_BUILTINS:
                _emit(out, "builtin", word)
            elif m.end() < n and code[m.end()] == "(":
                _emit(out, "function", word)
            else:
                _emit(out, "plain", word)
            pos = m.end()
    return out


def _tokenize_bash(code: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    n = len(code)
    pos = 0
    expect_func_name = False
    while pos < n:
        m = _BASH_MASTER_RE.search(code, pos)
        if not m:
            _emit(out, "plain", code[pos:])
            break
        if m.start() > pos:
            gap = code[pos : m.start()]
            _emit(out, "plain", gap)
            if gap.strip():
                expect_func_name = False
        kind = m.lastgroup
        if kind == "comment":
            _emit(out, "comment", m.group(0))
            pos = m.end()
            expect_func_name = False
        elif kind == "str":
            quote = m.group(0)
            end = _scan_quoted_single_line(code, m.start(), quote, allow_escape=(quote == '"'))
            _emit(out, "string", code[m.start() : end])
            pos = end
            expect_func_name = False
        elif kind == "var":
            _emit(out, "decorator", m.group(0))
            pos = m.end()
            expect_func_name = False
        elif kind == "flag":
            _emit(out, "key", m.group(0))
            pos = m.end()
            expect_func_name = False
        elif kind == "number":
            _emit(out, "number", m.group(0))
            pos = m.end()
            expect_func_name = False
        elif kind == "operator":
            _emit(out, "operator", m.group(0))
            pos = m.end()
            expect_func_name = False
        elif kind == "ident":
            word = m.group(0)
            if expect_func_name:
                _emit(out, "function", word)
                expect_func_name = False
            elif word in _BASH_KEYWORDS:
                _emit(out, "keyword", word)
                expect_func_name = word == "function"
            elif word in _BASH_BUILTINS:
                _emit(out, "builtin", word)
            elif m.end() + 1 < n and code[m.end() : m.end() + 2] == "()":
                _emit(out, "function", word)
            else:
                _emit(out, "plain", word)
            pos = m.end()
    return out


def _tokenize_c_family(
    code: str,
    keywords: FrozenSet[str],
    builtins: FrozenSet[str],
    *,
    allow_triple: bool = False,
    allow_backtick: bool = False,
    allow_preproc: bool = False,
    def_keywords: FrozenSet[str] = frozenset({"function", "class", "def", "process", "workflow"}),
) -> List[Tuple[str, str]]:
    """Shared linear tokenizer for Nextflow/Groovy, JavaScript/TS, C/C++, and Java."""
    out: List[Tuple[str, str]] = []
    n = len(code)
    pos = 0
    expect_func_name = False

    while pos < n:
        m = _C_STYLE_MASTER_RE.search(code, pos)
        if not m:
            _emit(out, "plain", code[pos:])
            break
        if m.start() > pos:
            gap = code[pos : m.start()]
            _emit(out, "plain", gap)
            if gap.strip():
                expect_func_name = False
        kind = m.lastgroup
        if kind == "lcomment":
            _emit(out, "comment", m.group(0))
            pos = m.end()
            expect_func_name = False
        elif kind == "bcomment":
            end = _scan_block_comment(code, m.start(), "*/")
            _emit(out, "comment", code[m.start() : end])
            pos = end
            expect_func_name = False
        elif kind == "preproc":
            if allow_preproc:
                _emit(out, "decorator", m.group(0))
            else:
                _emit(out, "plain", m.group(0))
            pos = m.end()
            expect_func_name = False
        elif kind == "tri":
            if allow_triple:
                end = _scan_triple_quoted(code, m.start(), m.group(0), is_raw=False)
                _emit(out, "string", code[m.start() : end])
                pos = end
            else:
                # Treat as normal opening quote for C/C++/JS/Java (e.g., "" empty string)
                quote = m.group(0)[0]
                end = _scan_quoted_single_line(code, m.start(), quote, allow_escape=True)
                _emit(out, "string", code[m.start() : end])
                pos = end
            expect_func_name = False
        elif kind == "str":
            quote = m.group(0)
            if quote == "`" and not allow_backtick:
                _emit(out, "plain", quote)
                pos = m.end()
            elif quote == "`":
                # Template literal (may span lines); scan linearly to unescaped backtick
                i = m.start() + 1
                while i < n:
                    if code[i] == "\\":
                        i += 2
                        continue
                    if code[i] == "`":
                        i += 1
                        break
                    i += 1
                _emit(out, "string", code[m.start() : i])
                pos = i
            else:
                end = _scan_quoted_single_line(code, m.start(), quote, allow_escape=True)
                _emit(out, "string", code[m.start() : end])
                pos = end
            expect_func_name = False
        elif kind == "decorator":
            _emit(out, "decorator", m.group(0))
            pos = m.end()
            expect_func_name = False
        elif kind == "number":
            _emit(out, "number", m.group(0))
            pos = m.end()
            expect_func_name = False
        elif kind == "operator":
            _emit(out, "operator", m.group(0))
            pos = m.end()
            expect_func_name = False
        elif kind == "ident":
            word = m.group(0)
            if expect_func_name:
                _emit(out, "function", word)
                expect_func_name = False
            elif word in keywords:
                _emit(out, "keyword", word)
                expect_func_name = word in def_keywords
            elif word in builtins:
                _emit(out, "builtin", word)
            elif m.end() < n and code[m.end()] == "(":
                _emit(out, "function", word)
            else:
                _emit(out, "plain", word)
            pos = m.end()
    return out


def _tokenize_sql(code: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    n = len(code)
    pos = 0
    while pos < n:
        m = _SQL_MASTER_RE.search(code, pos)
        if not m:
            _emit(out, "plain", code[pos:])
            break
        if m.start() > pos:
            _emit(out, "plain", code[pos : m.start()])
        kind = m.lastgroup
        if kind == "lcomment":
            _emit(out, "comment", m.group(0))
            pos = m.end()
        elif kind == "bcomment":
            end = _scan_block_comment(code, m.start(), "*/")
            _emit(out, "comment", code[m.start() : end])
            pos = end
        elif kind == "str":
            end = _scan_sql_string(code, m.start(), m.group(0))
            _emit(out, "string", code[m.start() : end])
            pos = end
        elif kind == "number":
            _emit(out, "number", m.group(0))
            pos = m.end()
        elif kind == "operator":
            _emit(out, "operator", m.group(0))
            pos = m.end()
        elif kind == "ident":
            word = m.group(0)
            upper = word.upper()
            if upper in _SQL_KEYWORDS:
                _emit(out, "keyword", word)
            elif upper in _SQL_BUILTINS:
                _emit(out, "builtin", word)
            elif m.end() < n and code[m.end()] == "(":
                _emit(out, "function", word)
            else:
                _emit(out, "plain", word)
            pos = m.end()
    return out


def _tokenize_latex(code: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    n = len(code)
    pos = 0
    while pos < n:
        m = _LATEX_MASTER_RE.search(code, pos)
        if not m:
            _emit(out, "plain", code[pos:])
            break
        if m.start() > pos:
            _emit(out, "plain", code[pos : m.start()])
        kind = m.lastgroup
        tok = m.group(0)
        if kind == "comment":
            _emit(out, "comment", tok)
        elif kind == "env":
            # Split \begin{env} into keyword (\begin), plain ({), tag (env), plain (})
            brace_i = tok.index("{")
            _emit(out, "keyword", tok[:brace_i])
            _emit(out, "plain", "{")
            _emit(out, "tag", tok[brace_i + 1 : -1])
            _emit(out, "plain", "}")
        elif kind == "cmd":
            cmd_name = tok[1:].rstrip("*")
            if cmd_name in _LATEX_KEYWORDS:
                _emit(out, "keyword", tok)
            else:
                _emit(out, "function", tok)
        elif kind == "math":
            _emit(out, "operator", tok)
        elif kind == "escaped":
            _emit(out, "string", tok)
        elif kind == "number":
            _emit(out, "number", tok)
        pos = m.end()
    return out


def _tokenize_json(code: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    n = len(code)
    pos = 0
    while pos < n:
        m = _JSON_MASTER_RE.search(code, pos)
        if not m:
            _emit(out, "plain", code[pos:])
            break
        if m.start() > pos:
            _emit(out, "plain", code[pos : m.start()])
        kind = m.lastgroup
        if kind == "str":
            end = _scan_quoted_single_line(code, m.start(), '"', allow_escape=True)
            # Peek past whitespace for ':' to distinguish object keys from string values
            look = end
            while look < n and code[look] in (" ", "\t"):
                look += 1
            tok_kind = "key" if (look < n and code[look] == ":") else "string"
            _emit(out, tok_kind, code[m.start() : end])
            pos = end
        elif kind == "keyword":
            _emit(out, "keyword", m.group(0))
            pos = m.end()
        elif kind == "number":
            _emit(out, "number", m.group(0))
            pos = m.end()
        elif kind == "operator":
            _emit(out, "operator", m.group(0))
            pos = m.end()
    return out


def _tokenize_yaml_value(out: List[Tuple[str, str]], segment: str) -> None:
    """Tokenizes a YAML value portion on a single line linearly."""
    n = len(segment)
    pos = 0
    while pos < n:
        m = _YAML_VALUE_RE.search(segment, pos)
        if not m:
            _emit(out, "plain", segment[pos:])
            break
        if m.start() > pos:
            _emit(out, "plain", segment[pos : m.start()])
        kind = m.lastgroup
        if kind == "comment":
            _emit(out, "comment", m.group(0))
            pos = m.end()
        elif kind == "str":
            quote = m.group(0)
            end = _scan_quoted_single_line(segment, m.start(), quote, allow_escape=(quote == '"'))
            _emit(out, "string", segment[m.start() : end])
            pos = end
        elif kind == "decorator":
            _emit(out, "decorator", m.group(0))
            pos = m.end()
        elif kind == "keyword":
            _emit(out, "keyword", m.group(0))
            pos = m.end()
        elif kind == "number":
            _emit(out, "number", m.group(0))
            pos = m.end()


def _tokenize_yaml(code: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    # Keep line endings verbatim via splitlines(keepends=True)
    for raw_line in code.splitlines(keepends=True):
        # Separate line content and trailing newline (\r\n or \n)
        if raw_line.endswith("\r\n"):
            line, eol = raw_line[:-2], "\r\n"
        elif raw_line.endswith("\n"):
            line, eol = raw_line[:-1], "\n"
        else:
            line, eol = raw_line, ""

        stripped = line.lstrip(" \t")
        if stripped.startswith("#"):
            lead = line[: len(line) - len(stripped)]
            _emit(out, "plain", lead)
            _emit(out, "comment", stripped)
        elif stripped in ("---", "..."):
            lead = line[: len(line) - len(stripped)]
            _emit(out, "plain", lead)
            _emit(out, "operator", stripped)
        else:
            mk = _YAML_LINE_KEY_RE.match(line)
            if mk:
                prefix = mk.group("prefix")
                if "-" in prefix:
                    dash_idx = prefix.index("-")
                    _emit(out, "plain", prefix[:dash_idx])
                    _emit(out, "operator", "-")
                    _emit(out, "plain", prefix[dash_idx + 1 :])
                else:
                    _emit(out, "plain", prefix)
                _emit(out, "key", mk.group("key"))
                colon_part = mk.group("colon")
                _emit(out, "plain", colon_part[:-1])
                _emit(out, "operator", ":")
                _tokenize_yaml_value(out, line[mk.end() :])
            else:
                # Handle plain list item "- value"
                m_dash = re.match(r"^([ \t]*)(-)([ \t]+)(.*)$", line)
                if m_dash:
                    _emit(out, "plain", m_dash.group(1))
                    _emit(out, "operator", m_dash.group(2))
                    _emit(out, "plain", m_dash.group(3))
                    _tokenize_yaml_value(out, m_dash.group(4))
                else:
                    _tokenize_yaml_value(out, line)
        if eol:
            _emit(out, "plain", eol)
    return out


def _tokenize_xml(code: str) -> List[Tuple[str, str]]:
    """Linear O(N) HTML/XML/SVG tokenizer handling tags, attributes, comments, CDATA, and PIs."""
    out: List[Tuple[str, str]] = []
    n = len(code)
    pos = 0

    while pos < n:
        lt = code.find("<", pos)
        if lt == -1:
            _emit(out, "plain", code[pos:])
            break
        if lt > pos:
            _emit(out, "plain", code[pos:lt])

        # Comment <!-- ... -->
        if code.startswith("<!--", lt):
            end = _scan_block_comment(code, lt, "-->")
            _emit(out, "comment", code[lt:end])
            pos = end
            continue

        # CDATA <![CDATA[ ... ]]>
        if code.startswith("<![CDATA[", lt):
            hit = code.find("]]>", lt + 9)
            end = (hit + 3) if hit != -1 else n
            _emit(out, "string", code[lt:end])
            pos = end
            continue

        # Processing instruction <? ... ?>
        if code.startswith("<?", lt):
            hit = code.find("?>", lt + 2)
            end = (hit + 2) if hit != -1 else n
            _emit(out, "decorator", code[lt:end])
            pos = end
            continue

        # DOCTYPE <!DOCTYPE ...>
        if code.startswith("<!", lt):
            gt = code.find(">", lt + 2)
            end = (gt + 1) if gt != -1 else n
            _emit(out, "decorator", code[lt:end])
            pos = end
            continue

        # Opening or closing tag: <tagName attr="val" ...> or </tagName>
        i = lt + 1
        is_close = i < n and code[i] == "/"
        if is_close:
            i += 1
        name_start = i
        while i < n and (code[i].isalnum() or code[i] in ("_", "-", ":", ".")):
            i += 1
        if i == name_start:
            # Bare '<' in text
            _emit(out, "operator", "<")
            pos = lt + 1
            continue

        _emit(out, "operator", "</" if is_close else "<")
        _emit(out, "tag", code[name_start:i])

        # Scan attributes until '>' or EOF
        while i < n:
            ch = code[i]
            if ch.isspace():
                ws_start = i
                while i < n and code[i].isspace():
                    i += 1
                _emit(out, "plain", code[ws_start:i])
            elif ch == ">":
                _emit(out, "operator", ">")
                i += 1
                break
            elif ch == "/" and i + 1 < n and code[i + 1] == ">":
                _emit(out, "operator", "/>")
                i += 2
                break
            elif ch == "=":
                _emit(out, "operator", "=")
                i += 1
            elif ch in ('"', "'"):
                end_q = _scan_quoted_single_line(code, i, ch, allow_escape=False)
                _emit(out, "string", code[i:end_q])
                i = end_q
            elif ch.isalnum() or ch in ("_", "-", ":", "."):
                a_start = i
                while i < n and (code[i].isalnum() or code[i] in ("_", "-", ":", ".")):
                    i += 1
                _emit(out, "key", code[a_start:i])
            else:
                _emit(out, "plain", ch)
                i += 1
        pos = i
    return out


def _tokenize_markdown(code: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for raw_line in code.splitlines(keepends=True):
        if raw_line.endswith("\r\n"):
            line, eol = raw_line[:-2], "\r\n"
        elif raw_line.endswith("\n"):
            line, eol = raw_line[:-1], "\n"
        else:
            line, eol = raw_line, ""

        if re.match(r"^[ \t]*#{1,6}[ \t]+", line):
            _emit(out, "keyword", line)
        else:
            rem = line
            m_lead = re.match(r"^([ \t]*)(>[ \t]?|[-*+][ \t]+|\d+\.[ \t]+)", rem)
            if m_lead:
                _emit(out, "plain", m_lead.group(1))
                _emit(out, "operator", m_lead.group(2))
                rem = rem[m_lead.end() :]
            pos = 0
            rlen = len(rem)
            while pos < rlen:
                m = _MD_INLINE_RE.search(rem, pos)
                if not m:
                    _emit(out, "plain", rem[pos:])
                    break
                if m.start() > pos:
                    _emit(out, "plain", rem[pos : m.start()])
                kind = m.lastgroup
                if kind == "code":
                    _emit(out, "string", m.group(0))
                elif kind == "bold":
                    _emit(out, "keyword", m.group(0))
                elif kind == "italic":
                    _emit(out, "comment", m.group(0))
                elif kind == "link":
                    _emit(out, "function", m.group(0))
                pos = m.end()
        if eol:
            _emit(out, "plain", eol)
    return out


def _tokenize_hash_script(
    code: str,
    keywords: FrozenSet[str],
    builtins: FrozenSet[str],
    *,
    case_insensitive: bool = False,
    highlight_vars: bool = False,
) -> List[Tuple[str, str]]:
    """Shared linear tokenizer for `#`-comment languages (Julia, Perl, AWK, Ruby, PowerShell, GraphQL, Snakemake)."""
    out: List[Tuple[str, str]] = []
    pat = re.compile(
        r"(?P<comment>#[^\n]*)"
        r"|(?P<str>[\"'])"
        r"|(?P<var>\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|\$[0-9@*#?$!])"
        r"|(?P<decorator>@[A-Za-z_][A-Za-z0-9_]*)"
        r"|(?P<number>\b(?:0[xX][0-9a-fA-F_]+|\d[\d_]*(?:\.[\d_]*)?(?:[eE][+-]?\d+)?)\b)"
        r"|(?P<ident>[A-Za-z_][A-Za-z0-9_\-!?]*)"
        r"|(?P<operator>->|=>|::|\.\.|==|!=|<=|>=|&&|\|\||[+\-*/%&|^~<>!=]=?)"
    )
    kw_set = frozenset(k.lower() for k in keywords) if case_insensitive else keywords
    bi_set = frozenset(b.lower() for b in builtins) if case_insensitive else builtins
    n = len(code)
    pos = 0
    while pos < n:
        m = pat.search(code, pos)
        if not m:
            _emit(out, "plain", code[pos:])
            break
        if m.start() > pos:
            _emit(out, "plain", code[pos : m.start()])
        kind = m.lastgroup
        if kind == "comment":
            _emit(out, "comment", m.group(0))
            pos = m.end()
        elif kind == "str":
            end = _scan_quoted_single_line(code, m.start(), m.group(0), allow_escape=True)
            _emit(out, "string", code[m.start() : end])
            pos = end
        elif kind == "var":
            _emit(out, "decorator" if highlight_vars else "plain", m.group(0))
            pos = m.end()
        elif kind == "decorator":
            _emit(out, "decorator", m.group(0))
            pos = m.end()
        elif kind == "number":
            _emit(out, "number", m.group(0))
            pos = m.end()
        elif kind == "operator":
            _emit(out, "operator", m.group(0))
            pos = m.end()
        elif kind == "ident":
            word = m.group(0)
            probe = word.lower() if case_insensitive else word
            if probe in kw_set:
                _emit(out, "keyword", word)
            elif probe in bi_set:
                _emit(out, "builtin", word)
            elif m.end() < n and code[m.end()] == "(":
                _emit(out, "function", word)
            else:
                _emit(out, "plain", word)
            pos = m.end()
    return out


def _tokenize_css(code: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    pat = re.compile(
        r"(?P<bcomment>/\*)"
        r"|(?P<lcomment>//[^\n]*)"
        r"|(?P<str>[\"'])"
        r"|(?P<decorator>@[A-Za-z\-]+|#[0-9a-fA-F]{3,8}\b)"
        r"|(?P<number>\b\d+(?:\.\d+)?(?:px|em|rem|pt|%|vh|vw|s|ms|deg|fr)?\b)"
        r"|(?P<key>[A-Za-z\-]+(?=\s*:))"
        r"|(?P<tag>\.[A-Za-z_][A-Za-z0-9_\-]*|#[A-Za-z_][A-Za-z0-9_\-]*)"
        r"|(?P<operator>[:;{}(),>+~])"
    )
    n = len(code)
    pos = 0
    while pos < n:
        m = pat.search(code, pos)
        if not m:
            _emit(out, "plain", code[pos:])
            break
        if m.start() > pos:
            _emit(out, "plain", code[pos : m.start()])
        kind = m.lastgroup
        if kind == "bcomment":
            end = _scan_block_comment(code, m.start(), "*/")
            _emit(out, "comment", code[m.start() : end])
            pos = end
        elif kind == "lcomment":
            _emit(out, "comment", m.group(0))
            pos = m.end()
        elif kind == "str":
            end = _scan_quoted_single_line(code, m.start(), m.group(0), allow_escape=True)
            _emit(out, "string", code[m.start() : end])
            pos = end
        else:
            _emit(out, kind, m.group(0))
            pos = m.end()
    return out


def _tokenize_toml(code: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for raw_line in code.splitlines(keepends=True):
        if raw_line.endswith("\r\n"):
            line, eol = raw_line[:-2], "\r\n"
        elif raw_line.endswith("\n"):
            line, eol = raw_line[:-1], "\n"
        else:
            line, eol = raw_line, ""
        stripped = line.lstrip(" \t")
        lead = line[: len(line) - len(stripped)]
        if stripped.startswith("#"):
            _emit(out, "plain", lead)
            _emit(out, "comment", stripped)
        elif stripped.startswith("["):
            _emit(out, "plain", lead)
            _emit(out, "tag", stripped)
        else:
            m_kv = re.match(r"^([ \t]*)([A-Za-z0-9_.\-]+)([ \t]*)(=)(.*)$", line)
            if m_kv:
                _emit(out, "plain", m_kv.group(1))
                _emit(out, "key", m_kv.group(2))
                _emit(out, "plain", m_kv.group(3))
                _emit(out, "operator", m_kv.group(4))
                _tokenize_yaml_value(out, m_kv.group(5))
            else:
                _tokenize_yaml_value(out, line)
        if eol:
            _emit(out, "plain", eol)
    return out


def _tokenize_matlab(code: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    pat = re.compile(
        r"(?P<comment>%[^\n]*)"
        r"|(?P<str>[\"'])"
        r"|(?P<number>\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?[ij]?\b)"
        r"|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)"
        r"|(?P<operator>\.\*|\./|\.\^|==|~=|<=|>=|[+\-*/^=<>~&|])"
    )
    n = len(code)
    pos = 0
    while pos < n:
        m = pat.search(code, pos)
        if not m:
            _emit(out, "plain", code[pos:])
            break
        if m.start() > pos:
            _emit(out, "plain", code[pos : m.start()])
        kind = m.lastgroup
        if kind == "comment":
            _emit(out, "comment", m.group(0))
            pos = m.end()
        elif kind == "str":
            end = _scan_quoted_single_line(code, m.start(), m.group(0), allow_escape=False)
            _emit(out, "string", code[m.start() : end])
            pos = end
        elif kind == "number":
            _emit(out, "number", m.group(0))
            pos = m.end()
        elif kind == "operator":
            _emit(out, "operator", m.group(0))
            pos = m.end()
        elif kind == "ident":
            word = m.group(0)
            if word in _MATLAB_KEYWORDS:
                _emit(out, "keyword", word)
            elif word in _MATLAB_BUILTINS:
                _emit(out, "builtin", word)
            elif m.end() < n and code[m.end()] == "(":
                _emit(out, "function", word)
            else:
                _emit(out, "plain", word)
            pos = m.end()
    return out


def _tokenize_fortran(code: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    pat = re.compile(
        r"(?P<comment>![^\n]*)"
        r"|(?P<str>[\"'])"
        r"|(?P<number>\b\d+(?:\.\d*)?(?:[dDeE][+-]?\d+)?(?:_[A-Za-z0-9]+)?\b)"
        r"|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)"
        r"|(?P<operator>::|==|/=|<=|>=|\*\*|[+\-*/=<>])"
    )
    n = len(code)
    pos = 0
    while pos < n:
        m = pat.search(code, pos)
        if not m:
            _emit(out, "plain", code[pos:])
            break
        if m.start() > pos:
            _emit(out, "plain", code[pos : m.start()])
        kind = m.lastgroup
        if kind == "comment":
            _emit(out, "comment", m.group(0))
            pos = m.end()
        elif kind == "str":
            end = _scan_quoted_single_line(code, m.start(), m.group(0), allow_escape=False)
            _emit(out, "string", code[m.start() : end])
            pos = end
        elif kind == "number":
            _emit(out, "number", m.group(0))
            pos = m.end()
        elif kind == "operator":
            _emit(out, "operator", m.group(0))
            pos = m.end()
        elif kind == "ident":
            word = m.group(0)
            up = word.upper()
            if up in _FORTRAN_KEYWORDS:
                _emit(out, "keyword", word)
            elif up in _FORTRAN_BUILTINS:
                _emit(out, "builtin", word)
            elif m.end() < n and code[m.end()] == "(":
                _emit(out, "function", word)
            else:
                _emit(out, "plain", word)
            pos = m.end()
    return out


def _tokenize_dockerfile(code: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for raw_line in code.splitlines(keepends=True):
        if raw_line.endswith("\r\n"):
            line, eol = raw_line[:-2], "\r\n"
        elif raw_line.endswith("\n"):
            line, eol = raw_line[:-1], "\n"
        else:
            line, eol = raw_line, ""
        stripped = line.lstrip(" \t")
        lead = line[: len(line) - len(stripped)]
        if stripped.startswith("#"):
            _emit(out, "plain", lead)
            _emit(out, "comment", stripped)
        else:
            m_inst = re.match(r"^([ \t]*)([A-Za-z]+)(.*)$", line)
            if m_inst and m_inst.group(2).upper() in _DOCKERFILE_KEYWORDS:
                _emit(out, "plain", m_inst.group(1))
                _emit(out, "keyword", m_inst.group(2))
                for t_k, t_v in _tokenize_bash(m_inst.group(3)):
                    _emit(out, t_k, t_v)
            else:
                for t_k, t_v in _tokenize_bash(line):
                    _emit(out, t_k, t_v)
        if eol:
            _emit(out, "plain", eol)
    return out


def _tokenize_makefile(code: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for raw_line in code.splitlines(keepends=True):
        if raw_line.endswith("\r\n"):
            line, eol = raw_line[:-2], "\r\n"
        elif raw_line.endswith("\n"):
            line, eol = raw_line[:-1], "\n"
        else:
            line, eol = raw_line, ""
        stripped = line.lstrip(" \t")
        if stripped.startswith("#"):
            lead = line[: len(line) - len(stripped)]
            _emit(out, "plain", lead)
            _emit(out, "comment", stripped)
        elif line.startswith("\t"):
            _emit(out, "plain", "\t")
            for t_k, t_v in _tokenize_bash(line[1:]):
                _emit(out, t_k, t_v)
        else:
            m_tgt = re.match(r"^([A-Za-z0-9_.\-/]+)(:)(.*)$", line)
            m_var = re.match(r"^([ \t]*)([A-Za-z0-9_]+)([ \t]*)([:?+]?=)(.*)$", line)
            if m_var:
                _emit(out, "plain", m_var.group(1))
                _emit(out, "key", m_var.group(2))
                _emit(out, "plain", m_var.group(3))
                _emit(out, "operator", m_var.group(4))
                _emit(out, "string", m_var.group(5))
            elif m_tgt:
                _emit(out, "function", m_tgt.group(1))
                _emit(out, "operator", m_tgt.group(2))
                _emit(out, "plain", m_tgt.group(3))
            else:
                _emit(out, "plain", line)
        if eol:
            _emit(out, "plain", eol)
    return out


def _tokenize_diff(code: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for raw_line in code.splitlines(keepends=True):
        if raw_line.endswith("\r\n"):
            line, eol = raw_line[:-2], "\r\n"
        elif raw_line.endswith("\n"):
            line, eol = raw_line[:-1], "\n"
        else:
            line, eol = raw_line, ""
        if line.startswith("@@"):
            _emit(out, "decorator", line)
        elif line.startswith("+++") or line.startswith("---"):
            _emit(out, "keyword", line)
        elif line.startswith("+"):
            _emit(out, "string", line)
        elif line.startswith("-"):
            _emit(out, "tag", line)
        elif line.startswith("diff ") or line.startswith("index "):
            _emit(out, "comment", line)
        else:
            _emit(out, "plain", line)
        if eol:
            _emit(out, "plain", eol)
    return out


def _tokenize_typst(code: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    pat = re.compile(
        r"(?P<lcomment>//[^\n]*)"
        r"|(?P<bcomment>/\*)"
        r"|(?P<str>\")"
        r"|(?P<hashcmd>#[A-Za-z_][A-Za-z0-9_\-]*)"
        r"|(?P<math>\$)"
        r"|(?P<number>\b\d+(?:\.\d+)?(?:pt|mm|cm|in|em|fr|%)?\b)"
        r"|(?P<operator>[=<>+\-*/:]+)"
    )
    n = len(code)
    pos = 0
    while pos < n:
        m = pat.search(code, pos)
        if not m:
            _emit(out, "plain", code[pos:])
            break
        if m.start() > pos:
            _emit(out, "plain", code[pos : m.start()])
        kind = m.lastgroup
        if kind == "lcomment":
            _emit(out, "comment", m.group(0))
            pos = m.end()
        elif kind == "bcomment":
            end = _scan_block_comment(code, m.start(), "*/")
            _emit(out, "comment", code[m.start() : end])
            pos = end
        elif kind == "str":
            end = _scan_quoted_single_line(code, m.start(), '"', allow_escape=True)
            _emit(out, "string", code[m.start() : end])
            pos = end
        elif kind == "hashcmd":
            tok = m.group(0)
            name = tok[1:]
            if name in _TYPST_KEYWORDS:
                _emit(out, "keyword", tok)
            elif name in _TYPST_BUILTINS:
                _emit(out, "builtin", tok)
            else:
                _emit(out, "function", tok)
            pos = m.end()
        elif kind == "math":
            _emit(out, "operator", m.group(0))
            pos = m.end()
        elif kind == "number":
            _emit(out, "number", m.group(0))
            pos = m.end()
        else:
            _emit(out, "operator", m.group(0))
            pos = m.end()
    return out


def tokenize_code(code: str, language: str = "plain") -> List[Tuple[str, str]]:
    """
    Tokenizes ``code`` for ``language`` into lossless ``(token_type, text)`` pairs.

    Invariant: ``"".join(text for _, text in tokenize_code(code, lang)) == code``
    ALWAYS holds verbatim for every input string and language.
    """
    if not code:
        return []
    norm = normalize_language(language)
    if norm == "python":
        return _tokenize_python(code)
    if norm == "r":
        return _tokenize_r(code)
    if norm == "bash":
        return _tokenize_bash(code)
    if norm == "nextflow":
        return _tokenize_c_family(
            code,
            _NEXTFLOW_KEYWORDS,
            _NEXTFLOW_BUILTINS,
            allow_triple=True,
            allow_backtick=False,
            allow_preproc=False,
        )
    if norm == "javascript":
        return _tokenize_c_family(
            code,
            _JS_KEYWORDS,
            _JS_BUILTINS,
            allow_triple=False,
            allow_backtick=True,
            allow_preproc=False,
        )
    if norm == "cpp":
        return _tokenize_c_family(
            code,
            _CPP_KEYWORDS,
            _CPP_BUILTINS,
            allow_triple=False,
            allow_backtick=False,
            allow_preproc=True,
            def_keywords=frozenset({"class", "struct", "namespace"}),
        )
    if norm == "csharp":
        return _tokenize_c_family(
            code,
            _CSHARP_KEYWORDS,
            _CSHARP_BUILTINS,
            allow_triple=True,
            allow_backtick=False,
            allow_preproc=True,
            def_keywords=frozenset({"class", "struct", "interface", "record", "namespace"}),
        )
    if norm == "rust":
        return _tokenize_c_family(
            code,
            _RUST_KEYWORDS,
            _RUST_BUILTINS,
            allow_triple=False,
            allow_backtick=False,
            allow_preproc=True,
            def_keywords=frozenset({"fn", "struct", "enum", "trait", "mod"}),
        )
    if norm == "go":
        return _tokenize_c_family(
            code,
            _GO_KEYWORDS,
            _GO_BUILTINS,
            allow_triple=False,
            allow_backtick=True,
            allow_preproc=False,
            def_keywords=frozenset({"func", "type"}),
        )
    if norm == "java":
        return _tokenize_c_family(
            code,
            _JAVA_KEYWORDS,
            _JAVA_BUILTINS,
            allow_triple=True,
            allow_backtick=False,
            allow_preproc=False,
            def_keywords=frozenset({"class", "interface", "enum", "record"}),
        )
    if norm == "kotlin":
        return _tokenize_c_family(
            code,
            _KOTLIN_KEYWORDS,
            _KOTLIN_BUILTINS,
            allow_triple=True,
            allow_backtick=False,
            allow_preproc=False,
            def_keywords=frozenset({"fun", "class", "interface", "object"}),
        )
    if norm == "swift":
        return _tokenize_c_family(
            code,
            _SWIFT_KEYWORDS,
            _SWIFT_BUILTINS,
            allow_triple=True,
            allow_backtick=False,
            allow_preproc=True,
            def_keywords=frozenset({"func", "class", "struct", "enum", "protocol", "actor"}),
        )
    if norm == "scala":
        return _tokenize_c_family(
            code,
            _SCALA_KEYWORDS,
            _SCALA_BUILTINS,
            allow_triple=True,
            allow_backtick=False,
            allow_preproc=False,
            def_keywords=frozenset({"def", "class", "trait", "object"}),
        )
    if norm == "php":
        return _tokenize_c_family(
            code,
            _PHP_KEYWORDS,
            _PHP_BUILTINS,
            allow_triple=False,
            allow_backtick=False,
            allow_preproc=False,
            def_keywords=frozenset({"function", "class", "interface", "trait"}),
        )
    if norm == "sql":
        return _tokenize_sql(code)
    if norm == "latex":
        return _tokenize_latex(code)
    if norm == "css":
        return _tokenize_css(code)
    if norm == "json":
        return _tokenize_json(code)
    if norm == "yaml":
        return _tokenize_yaml(code)
    if norm == "toml":
        return _tokenize_toml(code)
    if norm == "xml":
        return _tokenize_xml(code)
    if norm == "markdown":
        return _tokenize_markdown(code)
    if norm == "julia":
        return _tokenize_hash_script(code, _JULIA_KEYWORDS, _JULIA_BUILTINS)
    if norm == "matlab":
        return _tokenize_matlab(code)
    if norm == "fortran":
        return _tokenize_fortran(code)
    if norm == "perl":
        return _tokenize_hash_script(code, _PERL_KEYWORDS, _PERL_BUILTINS, highlight_vars=True)
    if norm == "awk":
        return _tokenize_hash_script(code, _AWK_KEYWORDS, _AWK_BUILTINS, highlight_vars=True)
    if norm == "ruby":
        return _tokenize_hash_script(code, _RUBY_KEYWORDS, _RUBY_BUILTINS, highlight_vars=True)
    if norm == "snakemake":
        return _tokenize_hash_script(code, _SNAKEMAKE_KEYWORDS, _SNAKEMAKE_BUILTINS)
    if norm == "dockerfile":
        return _tokenize_dockerfile(code)
    if norm == "makefile":
        return _tokenize_makefile(code)
    if norm == "powershell":
        return _tokenize_hash_script(
            code, _POWERSHELL_KEYWORDS, _POWERSHELL_BUILTINS, case_insensitive=True, highlight_vars=True
        )
    if norm == "diff":
        return _tokenize_diff(code)
    if norm == "typst":
        return _tokenize_typst(code)
    if norm == "graphql":
        return _tokenize_hash_script(code, _GRAPHQL_KEYWORDS, _GRAPHQL_BUILTINS)
    return [("plain", code)]


# ==============================================================================
# 5. Offline HTML5 / XHTML5 Syntax Highlight Renderer (Zero CDNs)
# ==============================================================================

def highlight_to_html(
    code: str,
    language: str = "plain",
    *,
    dark: bool = False,
    include_language_badge: bool = True,
) -> str:
    """
    Renders syntax-highlighted code as 100% offline, strictly valid XHTML5/HTML5
    with inline styles (zero external CDNs, safe for EPUB 3 XML parsing & Reveal.js).
    """
    norm = normalize_language(language)
    palette = DARK_PALETTE if dark else LIGHT_PALETTE
    tokens = tokenize_code(code or "", norm)

    if dark:
        box_bg = "#020617"
        box_border = "#334155"
        accent = "#38BDF8"
        plain_fg = "#F1F5F9"
    else:
        box_bg = "#F1F5F9"
        box_border = "#CBD5E1"
        accent = "#0284C7"
        plain_fg = "#0F172A"

    span_parts: List[str] = []
    for tok_type, text in tokens:
        escaped = html.escape(text, quote=True)
        if tok_type == "plain":
            span_parts.append(escaped)
            continue
        hex_rgb, is_bold, is_italic = palette.get(tok_type, palette["plain"])
        styles = [f"color:#{hex_rgb}"]
        if is_bold:
            styles.append("font-weight:700")
        if is_italic:
            styles.append("font-style:italic")
        span_parts.append(
            f'<span class="mw-tok-{tok_type}" style="{";".join(styles)};">{escaped}</span>'
        )

    badge_html = ""
    badge_label = format_language_badge(language)
    if include_language_badge and badge_label:
        badge_html = (
            f'<div class="mw-code-lang" style="font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;'
            f"font-size:0.72em;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;"
            f'color:{accent};padding:0.35em 0.85em 0.1em 0.85em;">{html.escape(badge_label, quote=True)}</div>'
        )

    code_cls = f"language-{norm}" if norm != "plain" else "language-plain"
    return (
        f'<div class="mw-code-block" data-language="{html.escape(norm, quote=True)}" '
        f'style="background:{box_bg};border:1px solid {box_border};border-left:4px solid {accent};'
        f'border-radius:6px;margin:0.85em 0;overflow-x:auto;">'
        f"{badge_html}"
        f'<pre class="mw-code-pre" style="margin:0;padding:0.55em 0.85em 0.75em 0.85em;'
        f"overflow-x:auto;background:transparent;border:none;"
        f"font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;"
        f'font-size:0.88em;line-height:1.45;color:{plain_fg};">'
        f'<code class="{html.escape(code_cls, quote=True)}" '
        f'style="background:transparent;padding:0;font-family:inherit;color:inherit;">'
        f'{"".join(span_parts)}</code></pre></div>'
    )


def format_inline_code_html(code: str, *, dark: bool = False) -> str:
    """Renders an inline `` `code` `` snippet as a clean, XHTML5-safe inline pill."""
    escaped = html.escape(code or "", quote=True)
    if dark:
        bg, fg, border = "#1E293B", "#E2E8F0", "#334155"
    else:
        bg, fg, border = "#F1F5F9", "#1E293B", "#CBD5E1"
    return (
        f'<code class="mw-inline-code" style="font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;'
        f"font-size:0.9em;background:{bg};color:{fg};border:1px solid {border};"
        f'border-radius:4px;padding:0.1em 0.35em;">{escaped}</code>'
    )


__all__ = [
    "CODE_BLOCK_FONT_SIZE_PT",
    "TOKEN_TYPES",
    "LIGHT_PALETTE",
    "DARK_PALETTE",
    "LANGUAGE_DISPLAY_NAMES",
    "LANGUAGE_SPECS",
    "SUPPORTED_LANGUAGES",
    "normalize_language",
    "format_language_badge",
    "latex_listings_language",
    "latex_listings_options",
    "build_latex_lstset_preamble",
    "escape_latex_inline_code",
    "format_latex_code_block",
    "format_latex_inline_code",
    "format_markdown_code_block",
    "format_markdown_inline_code",
    "tokenize_code",
    "highlight_to_html",
    "format_inline_code_html",
]
