"""
Multi-Writer — InkFlow / Folio Canvas / Typeset Studio: Typography & 509 Symbols
==============================================================================
Module:       multi_writer.core.typography_symbols
Layer:        Core — Shared Typography, Fonts & Symbol Catalog
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (dataclasses, re, typing);
              `multi_writer.ui.headless_qt`, `multi_writer.utils.syntax_highlighter`

Purpose:
    Provides the shared SIL OFL 1.1 / Apache-2.0 commercial-safe font catalog
    (including 6 Hebrew, Rashi & Cursive Ktav/Solitreo SIL OFL typefaces),
    the 8–72 pt scale with custom size parser, the unified 509-symbol
    14-category catalog (including Hebrew & Niqqud), and headless-safe
    `SymbolPickerDialog` / `CodeBlockDialog` widgets for all three editors.

Security & Rootless Invariants:
    - Strictly offline, commercial-safe SIL OFL / MIT catalogs, XSS-escaped
      HTML/OOXML Hebrew script spans, and headless-safe Qt compatibility via
      `qt_compat`.

Key Exports:
    - `FontCatalogEntry`, `SIL_OFL_FONT_CATALOG`, `get_font_families`,
      `get_font_entry`, `get_bundled_rashi_font_path`,
      `get_bundled_hebrew_font_paths`, `load_bundled_hebrew_fonts`,
      `FONT_SIZE_SCALE_PT`, `FONT_SIZE_LABELS`,
      `format_font_size_label`, `parse_custom_font_size`
    - `SYMBOL_CATEGORIES`, `SymbolEntry`, `SYMBOL_CATALOG`, `RASHI_FONT_STACK`,
      `KTAV_FONT_STACK`, `SOLITREO_FONT_STACK`, `DOTTED_CIRCLE`,
      `format_rashi_html_span`, `format_rashi_docx_run_xml`,
      `format_hebrew_script_html_span`, `format_hebrew_script_docx_run_xml`,
      `search_symbols`
"""

from __future__ import annotations

import html
import logging
import math
from pathlib import Path
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from .logging_utils import get_logger, log_suppressed
from ..ui.headless_qt import (
    QT_AVAILABLE,
    QApplication,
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
from ..ui.qt_compat import QtGui, pyqtSignal
from ..utils.syntax_highlighter import (
    CODE_BLOCK_FONT_SIZE_PT,
    LANGUAGE_SPECS,
    SUPPORTED_LANGUAGES,
    format_latex_code_block,
    format_markdown_code_block,
)

_logger = get_logger("core.typography_symbols")


# ==============================================================================
# 1. Commercial-Safe SIL OFL 1.1 / Apache-2.0 Font Catalog (>= 22 curated entries)
# ==============================================================================

@dataclass(frozen=True)
class FontCatalogEntry:
    """Metadata entry for a commercial-safe font family or Office metric alias."""

    family: str
    category: str  # "Serif" | "Sans" | "Monospace" | "Math" | "Cursive"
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
    FontCatalogEntry(
        family="Noto Rashi Hebrew",
        category="Serif",
        license="SIL OFL 1.1",
        metric_equivalent="Rashi / Guttman Rashi",
        latex_package="fontspec",
        css_stack="'Noto Rashi Hebrew', 'Rashi', 'Guttman Rashi', 'Frank Ruhl Libre', serif",
    ),
    FontCatalogEntry(
        family="Gveret Levin",
        category="Cursive",
        license="SIL OFL 1.1",
        metric_equivalent="Cursive Hebrew (Ktav Yad)",
        latex_package="fontspec",
        css_stack="'Gveret Levin', cursive, serif",
    ),
    FontCatalogEntry(
        family="Solitreo",
        category="Cursive",
        license="SIL OFL 1.1",
        metric_equivalent="Sephardic Cursive Hebrew (Solitreo)",
        latex_package="fontspec",
        css_stack="'Solitreo', cursive, serif",
    ),
    FontCatalogEntry(
        family="Noto Serif Hebrew",
        category="Serif",
        license="SIL OFL 1.1",
        metric_equivalent="David / FrankRuehl",
        latex_package="fontspec",
        css_stack="'Noto Serif Hebrew', 'Frank Ruhl Libre', 'Ezra SIL', serif",
    ),
    FontCatalogEntry(
        family="Frank Ruhl Libre",
        category="Serif",
        license="SIL OFL 1.1",
        metric_equivalent="FrankRuehl / David",
        latex_package="fontspec",
        css_stack="'Frank Ruhl Libre', 'Noto Serif Hebrew', 'Ezra SIL', serif",
    ),
    FontCatalogEntry(
        family="Ezra SIL",
        category="Serif",
        license="SIL OFL 1.1",
        metric_equivalent="SBL Hebrew",
        latex_package="fontspec",
        css_stack="'Ezra SIL', 'Noto Serif Hebrew', 'Frank Ruhl Libre', serif",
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


_VALID_SFNT_FONT_HEADERS: Tuple[bytes, ...] = (
    b"\x00\x01\x00\x00",  # TrueType (TTF)
    b"OTTO",              # OpenType CFF (OTF)
    b"true",              # Apple TrueType
    b"typ1",              # PostScript Type 1 sfnt
    b"ttcf",              # TrueType Collection (TTC)
)
_LOADED_BUNDLED_FONT_PATHS: Set[str] = set()
_LOADED_BUNDLED_FONT_FAMILIES: List[str] = []


def _has_valid_ttf_otf_header(font_path: Path) -> bool:
    """Return True if `font_path` exists and starts with a valid TTF/OTF header."""
    try:
        with font_path.open("rb") as fh:
            magic = fh.read(4)
        return magic in _VALID_SFNT_FONT_HEADERS
    except OSError as exc:
        log_suppressed(_logger, f"Could not inspect font header for {font_path}", exc)
        return False


BUNDLED_HEBREW_FONT_FILES: Tuple[Tuple[str, str, str], ...] = (
    ("Noto Rashi Hebrew", "NotoRashiHebrew-Regular.ttf", "OFL.txt"),
    ("Gveret Levin", "GveretLevin-Regular.ttf", "GveretLevin-OFL.txt"),
    ("Solitreo", "Solitreo-Regular.ttf", "Solitreo-OFL.txt"),
)


def _resolve_bundled_font_path(filename: str) -> Optional[str]:
    """Resolve an offline bundled SIL OFL TTF/OTF font file across package and repo mirrors."""
    pkg_root = Path(__file__).resolve().parent.parent
    repo_root = pkg_root.parent
    candidates = (
        pkg_root / "assets" / "fonts" / filename,
        repo_root / "fonts" / filename,
        repo_root / "docs" / "fonts" / filename,
    )
    for candidate in candidates:
        if candidate.is_file() and _has_valid_ttf_otf_header(candidate):
            return str(candidate)
    return None


def get_bundled_rashi_font_path() -> Optional[str]:
    """Return the absolute path to the bundled SIL OFL 1.1 `NotoRashiHebrew-Regular.ttf` file, if present."""
    return _resolve_bundled_font_path("NotoRashiHebrew-Regular.ttf")


def get_bundled_hebrew_font_paths() -> Dict[str, str]:
    """Return mapping of bundled offline SIL OFL 1.1 Hebrew script font family -> `.ttf` path."""
    found: Dict[str, str] = {}
    for family, filename, _license_file in BUNDLED_HEBREW_FONT_FILES:
        resolved = _resolve_bundled_font_path(filename)
        if resolved:
            found[family] = resolved
    return found


def load_bundled_hebrew_fonts(font_dir: Optional[str] = None) -> List[str]:
    """Register all 3 bundled SIL OFL 1.1 Hebrew script TTF/OTF fonts with PySide6 `QFontDatabase`.

    Loads `NotoRashiHebrew-Regular.ttf`, `GveretLevin-Regular.ttf` (Modern Cursive *Ktav Yad*),
    and `Solitreo-Regular.ttf` (Sephardic Cursive) idempotently. Headless-safe: returns registered
    font family names when a Qt GUI application instance is active, and degrades cleanly otherwise.
    """
    candidate_paths: List[Path] = []
    seen_resolved: Set[str] = set()

    def _add_candidate(path_obj: Path) -> None:
        try:
            key = str(path_obj.resolve())
        except OSError as exc:
            log_suppressed(_logger, f"Could not resolve candidate font path {path_obj}", exc)
            return
        if key not in seen_resolved:
            seen_resolved.add(key)
            candidate_paths.append(path_obj)

    if font_dir:
        base_dir = Path(font_dir)
        if base_dir.is_dir():
            for pattern in ("*.ttf", "*.otf"):
                for p in sorted(base_dir.glob(pattern)):
                    _add_candidate(p)
    else:
        for bundled_path in get_bundled_hebrew_font_paths().values():
            _add_candidate(Path(bundled_path))
        assets_dir = Path(__file__).resolve().parent.parent / "assets" / "fonts"
        if assets_dir.is_dir():
            for pattern in ("*.ttf", "*.otf"):
                for p in sorted(assets_dir.glob(pattern)):
                    _add_candidate(p)

    valid_paths = [p for p in candidate_paths if p.is_file() and _has_valid_ttf_otf_header(p)]
    if not valid_paths or not QT_AVAILABLE or QtGui is None:
        return list(_LOADED_BUNDLED_FONT_FAMILIES)

    app_inst = None
    if QApplication is not None and hasattr(QApplication, "instance"):
        try:
            app_inst = QApplication.instance()
        except RuntimeError as exc:
            log_suppressed(_logger, "QApplication.instance() unavailable during bundled font load", exc)
            app_inst = None
    if app_inst is None:
        gui_app_cls = getattr(QtGui, "QGuiApplication", None)
        if gui_app_cls is not None and hasattr(gui_app_cls, "instance"):
            try:
                app_inst = gui_app_cls.instance()
            except RuntimeError as exc:
                log_suppressed(_logger, "QGuiApplication.instance() unavailable during bundled font load", exc)
                app_inst = None
    if app_inst is None:
        return list(_LOADED_BUNDLED_FONT_FAMILIES)

    font_db = getattr(QtGui, "QFontDatabase", None)
    if font_db is None or not hasattr(font_db, "addApplicationFont"):
        return list(_LOADED_BUNDLED_FONT_FAMILIES)

    loaded_families: List[str] = list(_LOADED_BUNDLED_FONT_FAMILIES)
    for font_path in valid_paths:
        resolved = str(font_path.resolve())
        if resolved in _LOADED_BUNDLED_FONT_PATHS:
            continue
        try:
            font_id = font_db.addApplicationFont(resolved)
            if font_id >= 0:
                _LOADED_BUNDLED_FONT_PATHS.add(resolved)
                for fam in font_db.applicationFontFamilies(font_id):
                    if fam and fam not in _LOADED_BUNDLED_FONT_FAMILIES:
                        _LOADED_BUNDLED_FONT_FAMILIES.append(fam)
                    if fam and fam not in loaded_families:
                        loaded_families.append(fam)
        except Exception as exc:
            log_suppressed(_logger, f"QFontDatabase.addApplicationFont failed for {resolved}", exc)

    return loaded_families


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
    if not math.isfinite(num):  # NaN / ±Inf guard
        raise ValueError(f"Invalid font size: {value!r}")
    lo = float(min_pt)
    hi = float(max_pt)
    if num < lo:
        return lo
    if num > hi:
        return hi
    return round(num, 2)


# ==============================================================================
# 3. Unified 509-Symbol 14-Category Scientific, Editorial & Hebrew/Niqqud Catalog
# ==============================================================================

RASHI_FONT_STACK: str = "'Noto Rashi Hebrew', 'Rashi', 'Guttman Rashi', 'Frank Ruhl Libre', serif"
KTAV_FONT_STACK: str = "'Gveret Levin', cursive, serif"
SOLITREO_FONT_STACK: str = "'Solitreo', cursive, serif"
DOTTED_CIRCLE: str = "\u25CC"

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
    "Hebrew Letters & Punctuation",
    "Hebrew Vowelisation (Niqqud & Vocalised)",
)


@dataclass(frozen=True)
class SymbolEntry:
    """Single symbol entry with Unicode glyph, name, LaTeX macro, codepoint hex, and category."""

    symbol: str
    name: str
    latex: str
    unicode_hex: str
    category: str
    display_symbol: str = ""
    script: str = ""
    font_stack: str = ""
    keywords: str = ""

    @property
    def preview_symbol(self) -> str:
        """Return picker preview glyph (`display_symbol` for combining marks, else `symbol`)."""
        return self.display_symbol or self.symbol

    @property
    def is_rashi(self) -> bool:
        """Return True when this symbol is explicitly flagged for Hebrew Rashi Script."""
        return self.script == "rashi"


_XML_INVALID_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")


def _sanitize_xml_text(glyph: str) -> str:
    """Strip XML 1.0 illegal control/surrogate characters and escape XML/HTML metacharacters."""
    clean = _XML_INVALID_CTRL_RE.sub("", str(glyph))
    return html.escape(clean, quote=True)


_HEBREW_SCRIPT_SPECS: Dict[str, Tuple[str, str, str]] = {
    "rashi": ("rashi-hebrew", "'Noto Rashi Hebrew','Rashi',serif", "Noto Rashi Hebrew"),
    "rashi-hebrew": ("rashi-hebrew", "'Noto Rashi Hebrew','Rashi',serif", "Noto Rashi Hebrew"),
    "noto rashi hebrew": ("rashi-hebrew", "'Noto Rashi Hebrew','Rashi',serif", "Noto Rashi Hebrew"),
    "noto_rashi_hebrew": ("rashi-hebrew", "'Noto Rashi Hebrew','Rashi',serif", "Noto Rashi Hebrew"),
    "ktav": ("ktav-hebrew", "'Gveret Levin',cursive,serif", "Gveret Levin"),
    "ktav yad": ("ktav-hebrew", "'Gveret Levin',cursive,serif", "Gveret Levin"),
    "ktav_yad": ("ktav-hebrew", "'Gveret Levin',cursive,serif", "Gveret Levin"),
    "ktav rahut": ("ktav-hebrew", "'Gveret Levin',cursive,serif", "Gveret Levin"),
    "ktav_rahut": ("ktav-hebrew", "'Gveret Levin',cursive,serif", "Gveret Levin"),
    "ktav-hebrew": ("ktav-hebrew", "'Gveret Levin',cursive,serif", "Gveret Levin"),
    "gveret levin": ("ktav-hebrew", "'Gveret Levin',cursive,serif", "Gveret Levin"),
    "gveret_levin": ("ktav-hebrew", "'Gveret Levin',cursive,serif", "Gveret Levin"),
    "cursive": ("ktav-hebrew", "'Gveret Levin',cursive,serif", "Gveret Levin"),
    "solitreo": ("solitreo-hebrew", "'Solitreo',cursive,serif", "Solitreo"),
    "solitreo-hebrew": ("solitreo-hebrew", "'Solitreo',cursive,serif", "Solitreo"),
    "sephardic cursive": ("solitreo-hebrew", "'Solitreo',cursive,serif", "Solitreo"),
}


def _resolve_hebrew_script_spec(script: str) -> Tuple[str, str, str]:
    """Resolve Hebrew script alias to `(css_class, css_font_family, docx_font_name)`."""
    key = str(script or "").strip().lower()
    spec = _HEBREW_SCRIPT_SPECS.get(key)
    if spec is None:
        raise ValueError(f"Unsupported Hebrew script font identifier: {script!r}")
    return spec


def format_hebrew_script_html_span(glyph: str, script: str = "rashi") -> str:
    """Return an XSS-escaped RTL HTML span for `'rashi'`, `'ktav'` (`'Gveret Levin'`), or `'solitreo'` (`'Solitreo'`)."""
    css_class, css_family, _font_name = _resolve_hebrew_script_spec(script)
    escaped = _sanitize_xml_text(glyph)
    return (
        f'<span class="{css_class}" '
        f'style="font-family:{css_family}" '
        f'dir="rtl">{escaped}</span>'
    )


def format_hebrew_script_docx_run_xml(glyph: str, script: str = "rashi") -> str:
    """Return an XML-safe WordprocessingML `<w:r>` run for `'rashi'`, `'ktav'` (`'Gveret Levin'`), or `'solitreo'` (`'Solitreo'`)."""
    _css_class, _css_family, font_name = _resolve_hebrew_script_spec(script)
    escaped = _sanitize_xml_text(glyph)
    return (
        '<w:r><w:rPr>'
        f'<w:rFonts w:ascii="{font_name}" w:hAnsi="{font_name}" w:cs="{font_name}"/>'
        '<w:rtl/>'
        '</w:rPr>'
        f'<w:t xml:space="preserve">{escaped}</w:t></w:r>'
    )


def format_rashi_html_span(glyph: str) -> str:
    """Return an RTL HTML span styled with the commercial-safe Noto Rashi Hebrew font stack."""
    return format_hebrew_script_html_span(glyph, "rashi")


def format_rashi_docx_run_xml(glyph: str) -> str:
    """Return a WordprocessingML `<w:r>` run XML fragment for Rashi Script (`w:cs="Noto Rashi Hebrew"` + `<w:rtl/>`)."""
    return format_hebrew_script_docx_run_xml(glyph, "rashi")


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

    # 13. Hebrew Letters & Punctuation (32: 22 letters + 5 Sofit finals + 5 punctuation/currency)
    hebrew_letters_and_punct: List[Tuple[str, str, str, str]] = [
        ("\u05D0", "Hebrew Alef", r"\texthebrew{א}", "alef aleph hebrew letter rtl"),
        ("\u05D1", "Hebrew Bet", r"\texthebrew{ב}", "bet vet beth hebrew letter rtl"),
        ("\u05D2", "Hebrew Gimel", r"\texthebrew{ג}", "gimel gimmel hebrew letter rtl"),
        ("\u05D3", "Hebrew Dalet", r"\texthebrew{ד}", "dalet daled daleth hebrew letter rtl"),
        ("\u05D4", "Hebrew He", r"\texthebrew{ה}", "he hey heh hebrew letter rtl"),
        ("\u05D5", "Hebrew Vav", r"\texthebrew{ו}", "vav waw hebrew letter rtl"),
        ("\u05D6", "Hebrew Zayin", r"\texthebrew{ז}", "zayin zain hebrew letter rtl"),
        ("\u05D7", "Hebrew Chet", r"\texthebrew{ח}", "chet het cheth heth hebrew letter rtl"),
        ("\u05D8", "Hebrew Tet", r"\texthebrew{ט}", "tet teth hebrew letter rtl"),
        ("\u05D9", "Hebrew Yod", r"\texthebrew{י}", "yod yud yodh hebrew letter rtl"),
        ("\u05DB", "Hebrew Kaf", r"\texthebrew{כ}", "kaf kaph khaf chaf hebrew letter rtl"),
        ("\u05DC", "Hebrew Lamed", r"\texthebrew{ל}", "lamed lamedh hebrew letter rtl"),
        ("\u05DE", "Hebrew Mem", r"\texthebrew{מ}", "mem hebrew letter rtl"),
        ("\u05E0", "Hebrew Nun", r"\texthebrew{נ}", "nun hebrew letter rtl"),
        ("\u05E1", "Hebrew Samekh", r"\texthebrew{ס}", "samekh samech hebrew letter rtl"),
        ("\u05E2", "Hebrew Ayin", r"\texthebrew{ע}", "ayin ain hebrew letter rtl"),
        ("\u05E4", "Hebrew Pe", r"\texthebrew{פ}", "pe pey fe fey hebrew letter rtl"),
        ("\u05E6", "Hebrew Tsadi", r"\texthebrew{צ}", "tsadi tzadi tsade tzade hebrew letter rtl"),
        ("\u05E7", "Hebrew Qof", r"\texthebrew{ק}", "qof kof qoph kuf hebrew letter rtl"),
        ("\u05E8", "Hebrew Resh", r"\texthebrew{ר}", "resh hebrew letter rtl"),
        ("\u05E9", "Hebrew Shin", r"\texthebrew{ש}", "shin sin hebrew letter rtl"),
        ("\u05EA", "Hebrew Tav", r"\texthebrew{ת}", "tav taf taw thav hebrew letter rtl"),
        ("\u05DA", "Hebrew Final Kaf (Kaf Sofit)", r"\texthebrew{ך}", "kaf sofit final khaf hebrew letter rtl"),
        ("\u05DD", "Hebrew Final Mem (Mem Sofit)", r"\texthebrew{ם}", "mem sofit final hebrew letter rtl"),
        ("\u05DF", "Hebrew Final Nun (Nun Sofit)", r"\texthebrew{ן}", "nun sofit final hebrew letter rtl"),
        ("\u05E3", "Hebrew Final Pe (Pe Sofit)", r"\texthebrew{ף}", "pe fe sofit final hebrew letter rtl"),
        ("\u05E5", "Hebrew Final Tsadi (Tsadi Sofit)", r"\texthebrew{ץ}", "tsadi tzadi sofit final hebrew letter rtl"),
        ("\u05F3", "Hebrew Geresh", r"\texthebrew{׳}", "geresh punctuation apostrophe abbreviation hebrew rtl"),
        ("\u05F4", "Hebrew Gershayim", r"\texthebrew{״}", "gershayim punctuation acronym gematria hebrew rtl"),
        ("\u05BE", "Hebrew Maqaf", r"\texthebrew{־}", "maqaf makaf hyphen dash punctuation hebrew rtl"),
        ("\u05C3", "Hebrew Sof Pasuq", r"\texthebrew{׃}", "sof pasuq punctuation verse end colon hebrew rtl"),
        ("\u20AA", "Israeli New Shekel", r"\texthebrew{₪}", "shekel sheqel nis ils currency hebrew"),
    ]
    for glyph, name, tex, kw in hebrew_letters_and_punct:
        cat = "Hebrew Letters & Punctuation"
        pair = (glyph, cat)
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            entries.append(
                SymbolEntry(
                    symbol=glyph,
                    name=name,
                    latex=tex,
                    unicode_hex=_compute_unicode_hex(glyph),
                    category=cat,
                    script="hebrew",
                    keywords=kw,
                )
            )

    # 14. Hebrew Vowelisation (Niqqud & Vocalised) (64: 16 combining marks + 48 pre-vocalised letters)
    niqqud_combining_marks: List[Tuple[str, str, str, str]] = [
        ("\u05B0", "Niqqud Shva (combining)", r'\char"05B0', "niqqud nikud shva sheva vowel combining mark hebrew"),
        ("\u05B1", "Niqqud Chataf Segol (combining)", r'\char"05B1', "niqqud nikud chataf hataf segol vowel combining mark hebrew"),
        ("\u05B2", "Niqqud Chataf Patach (combining)", r'\char"05B2', "niqqud nikud chataf hataf patach patah vowel combining mark hebrew"),
        ("\u05B3", "Niqqud Chataf Kamatz (combining)", r'\char"05B3', "niqqud nikud chataf hataf kamatz qamats vowel combining mark hebrew"),
        ("\u05B4", "Niqqud Chirik (combining)", r'\char"05B4', "niqqud nikud chirik hiriq vowel combining mark hebrew"),
        ("\u05B5", "Niqqud Tzere (combining)", r'\char"05B5', "niqqud nikud tzere tsere vowel combining mark hebrew"),
        ("\u05B6", "Niqqud Segol (combining)", r'\char"05B6', "niqqud nikud segol vowel combining mark hebrew"),
        ("\u05B7", "Niqqud Patach (combining)", r'\char"05B7', "niqqud nikud patach patah vowel combining mark hebrew"),
        ("\u05B8", "Niqqud Kamatz (combining)", r'\char"05B8', "niqqud nikud kamatz qamats vowel combining mark hebrew"),
        ("\u05B9", "Niqqud Cholam (combining)", r'\char"05B9', "niqqud nikud cholam holam vowel combining mark hebrew"),
        ("\u05BB", "Niqqud Kubutz (combining)", r'\char"05BB', "niqqud nikud kubutz qubuts kibbutz vowel combining mark hebrew"),
        ("\u05BC", "Niqqud Dagesh / Mapiq (combining)", r'\char"05BC', "niqqud nikud dagesh mapiq mappiq shuruk combining mark hebrew"),
        ("\u05BD", "Niqqud Meteg (combining)", r'\char"05BD', "niqqud nikud meteg silluq stress combining mark hebrew"),
        ("\u05BF", "Niqqud Rafe (combining)", r'\char"05BF', "niqqud nikud rafe raphe fricative combining mark hebrew"),
        ("\u05C1", "Niqqud Shin Dot (combining)", r'\char"05C1', "niqqud nikud shin dot right combining mark hebrew"),
        ("\u05C2", "Niqqud Sin Dot (combining)", r'\char"05C2', "niqqud nikud sin dot left combining mark hebrew"),
    ]
    cat_niqqud = "Hebrew Vowelisation (Niqqud & Vocalised)"
    for glyph, name, tex, kw in niqqud_combining_marks:
        pair = (glyph, cat_niqqud)
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            entries.append(
                SymbolEntry(
                    symbol=glyph,
                    name=name,
                    latex=tex,
                    unicode_hex=_compute_unicode_hex(glyph),
                    category=cat_niqqud,
                    display_symbol=f"{DOTTED_CIRCLE}{glyph}",
                    script="hebrew",
                    keywords=kw,
                )
            )

    prevocalised_hebrew: List[Tuple[str, str, str, str]] = [
        # Alef with all 11 vowels
        ("\u05D0\u05B8", "Alef Kamatz", "\\texthebrew{\u05D0\u05B8}", "alef aleph kamatz qamats vocalised niqqud hebrew"),
        ("\u05D0\u05B7", "Alef Patach", "\\texthebrew{\u05D0\u05B7}", "alef aleph patach patah vocalised niqqud hebrew"),
        ("\u05D0\u05B5", "Alef Tzere", "\\texthebrew{\u05D0\u05B5}", "alef aleph tzere tsere vocalised niqqud hebrew"),
        ("\u05D0\u05B6", "Alef Segol", "\\texthebrew{\u05D0\u05B6}", "alef aleph segol vocalised niqqud hebrew"),
        ("\u05D0\u05B4", "Alef Chirik", "\\texthebrew{\u05D0\u05B4}", "alef aleph chirik hiriq vocalised niqqud hebrew"),
        ("\u05D0\u05B9", "Alef Cholam", "\\texthebrew{\u05D0\u05B9}", "alef aleph cholam holam vocalised niqqud hebrew"),
        ("\u05D0\u05BB", "Alef Kubutz", "\\texthebrew{\u05D0\u05BB}", "alef aleph kubutz qubuts vocalised niqqud hebrew"),
        ("\u05D0\u05B0", "Alef Shva", "\\texthebrew{\u05D0\u05B0}", "alef aleph shva sheva vocalised niqqud hebrew"),
        ("\u05D0\u05B2", "Alef Chataf Patach", "\\texthebrew{\u05D0\u05B2}", "alef aleph chataf hataf patach vocalised niqqud hebrew"),
        ("\u05D0\u05B1", "Alef Chataf Segol", "\\texthebrew{\u05D0\u05B1}", "alef aleph chataf hataf segol vocalised niqqud hebrew"),
        ("\u05D0\u05B3", "Alef Chataf Kamatz", "\\texthebrew{\u05D0\u05B3}", "alef aleph chataf hataf kamatz vocalised niqqud hebrew"),
        # Begadkefat with Dagesh / Rafe (12)
        ("\u05D1\u05BC", "Bet Dagesh", "\\texthebrew{\u05D1\u05BC}", "bet dagesh begadkefat vocalised niqqud hebrew"),
        ("\u05D1\u05BF", "Vet (Bet Rafe)", "\\texthebrew{\u05D1\u05BF}", "vet bet rafe begadkefat vocalised niqqud hebrew"),
        ("\u05D2\u05BC", "Gimel Dagesh", "\\texthebrew{\u05D2\u05BC}", "gimel dagesh begadkefat vocalised niqqud hebrew"),
        ("\u05D3\u05BC", "Dalet Dagesh", "\\texthebrew{\u05D3\u05BC}", "dalet dagesh begadkefat vocalised niqqud hebrew"),
        ("\u05DB\u05BC", "Kaf Dagesh", "\\texthebrew{\u05DB\u05BC}", "kaf dagesh begadkefat vocalised niqqud hebrew"),
        ("\u05DA\u05BC", "Final Kaf Dagesh", "\\texthebrew{\u05DA\u05BC}", "kaf sofit final dagesh begadkefat vocalised niqqud hebrew"),
        ("\u05DB\u05BF", "Khaf (Kaf Rafe)", "\\texthebrew{\u05DB\u05BF}", "khaf kaf rafe begadkefat vocalised niqqud hebrew"),
        ("\u05E4\u05BC", "Pe Dagesh", "\\texthebrew{\u05E4\u05BC}", "pe dagesh begadkefat vocalised niqqud hebrew"),
        ("\u05E3\u05BC", "Final Pe Dagesh", "\\texthebrew{\u05E3\u05BC}", "pe sofit final dagesh begadkefat vocalised niqqud hebrew"),
        ("\u05E4\u05BF", "Fe (Pe Rafe)", "\\texthebrew{\u05E4\u05BF}", "fe pe rafe begadkefat vocalised niqqud hebrew"),
        ("\u05EA\u05BC", "Tav Dagesh", "\\texthebrew{\u05EA\u05BC}", "tav dagesh begadkefat vocalised niqqud hebrew"),
        ("\u05EA\u05BF", "Tav Rafe (Thav)", "\\texthebrew{\u05EA\u05BF}", "tav thav rafe begadkefat vocalised niqqud hebrew"),
        # Vav (2)
        ("\u05D5\u05BC", "Vav Shuruk", "\\texthebrew{\u05D5\u05BC}", "vav shuruk dagesh vowel vocalised niqqud hebrew"),
        ("\u05D5\u05B9", "Vav Cholam Male", "\\texthebrew{\u05D5\u05B9}", "vav cholam holam male vowel vocalised niqqud hebrew"),
        # Shin / Sin (4)
        ("\u05E9\u05C1", "Shin (Right Dot)", "\\texthebrew{\u05E9\u05C1}", "shin dot right vocalised niqqud hebrew"),
        ("\u05E9\u05C2", "Sin (Left Dot)", "\\texthebrew{\u05E9\u05C2}", "sin dot left vocalised niqqud hebrew"),
        ("\u05E9\u05BC\u05C1", "Shin Dagesh", "\\texthebrew{\u05E9\u05BC\u05C1}", "shin dot dagesh vocalised niqqud hebrew"),
        ("\u05E9\u05BC\u05C2", "Sin Dagesh", "\\texthebrew{\u05E9\u05BC\u05C2}", "sin dot dagesh vocalised niqqud hebrew"),
        # He Mapiq (1) & Yod (2)
        ("\u05D4\u05BC", "He Mapiq", "\\texthebrew{\u05D4\u05BC}", "he mapiq mappiq dagesh vocalised niqqud hebrew"),
        ("\u05D9\u05B4", "Yod Chirik", "\\texthebrew{\u05D9\u05B4}", "yod chirik hiriq vocalised niqqud hebrew"),
        ("\u05D9\u05BC", "Yod Dagesh", "\\texthebrew{\u05D9\u05BC}", "yod dagesh vocalised niqqud hebrew"),
        # Common vocalised consonants & prefixes (16)
        ("\u05DC\u05B8", "Lamed Kamatz", "\\texthebrew{\u05DC\u05B8}", "lamed kamatz qamats vocalised niqqud hebrew"),
        ("\u05DE\u05B8", "Mem Kamatz", "\\texthebrew{\u05DE\u05B8}", "mem kamatz qamats vocalised niqqud hebrew"),
        ("\u05E0\u05B8", "Nun Kamatz", "\\texthebrew{\u05E0\u05B8}", "nun kamatz qamats vocalised niqqud hebrew"),
        ("\u05E8\u05B8", "Resh Kamatz", "\\texthebrew{\u05E8\u05B8}", "resh kamatz qamats vocalised niqqud hebrew"),
        ("\u05D7\u05B2", "Chet Chataf Patach", "\\texthebrew{\u05D7\u05B2}", "chet het chataf patach vocalised niqqud hebrew"),
        ("\u05E2\u05B2", "Ayin Chataf Patach", "\\texthebrew{\u05E2\u05B2}", "ayin chataf patach vocalised niqqud hebrew"),
        ("\u05D1\u05B8", "Bet Kamatz", "\\texthebrew{\u05D1\u05B8}", "bet vet kamatz vocalised niqqud hebrew"),
        ("\u05D1\u05B0", "Bet Shva (Preposition Be-)", "\\texthebrew{\u05D1\u05B0}", "bet shva prefix preposition vocalised niqqud hebrew"),
        ("\u05D4\u05B7", "He Patach (Article Ha-)", "\\texthebrew{\u05D4\u05B7}", "he patach definite article prefix vocalised niqqud hebrew"),
        ("\u05D4\u05B8", "He Kamatz (Article Ha-)", "\\texthebrew{\u05D4\u05B8}", "he kamatz definite article prefix vocalised niqqud hebrew"),
        ("\u05D5\u05B0", "Vav Shva (Conjunction Ve-)", "\\texthebrew{\u05D5\u05B0}", "vav shva conjunction prefix vocalised niqqud hebrew"),
        ("\u05DC\u05B0", "Lamed Shva (Preposition Le-)", "\\texthebrew{\u05DC\u05B0}", "lamed shva prefix preposition vocalised niqqud hebrew"),
        ("\u05DE\u05B4", "Mem Chirik (Preposition Mi-)", "\\texthebrew{\u05DE\u05B4}", "mem chirik prefix preposition vocalised niqqud hebrew"),
        ("\u05E9\u05B6\u05C1", "Shin Segol (Prefix She-)", "\\texthebrew{\u05E9\u05B6\u05C1}", "shin segol relative prefix vocalised niqqud hebrew"),
        ("\u05E9\u05B8\u05C1", "Shin Kamatz", "\\texthebrew{\u05E9\u05B8\u05C1}", "shin kamatz vocalised niqqud hebrew"),
        ("\u05E2\u05B8", "Ayin Kamatz", "\\texthebrew{\u05E2\u05B8}", "ayin kamatz vocalised niqqud hebrew"),
    ]
    for glyph, name, tex, kw in prevocalised_hebrew:
        pair = (glyph, cat_niqqud)
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            entries.append(
                SymbolEntry(
                    symbol=glyph,
                    name=name,
                    latex=tex,
                    unicode_hex=_compute_unicode_hex(glyph),
                    category=cat_niqqud,
                    script="hebrew",
                    keywords=kw,
                )
            )

    return tuple(entries)


SYMBOL_CATALOG: Tuple[SymbolEntry, ...] = _build_symbol_catalog()


def search_symbols(
    query: str = "",
    category: Optional[str] = None,
) -> List[SymbolEntry]:
    """Search `SYMBOL_CATALOG` by name, LaTeX command, glyph, keywords, script, Unicode hex, and category."""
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
            or q in entry.display_symbol.lower()
            or q in entry.unicode_hex.lower()
            or q in entry.category.lower()
            or q in entry.script.lower()
            or q in entry.keywords.lower()
        ):
            results.append(entry)
    return results


def format_symbol_for_editor(
    entry: Union[SymbolEntry, str],
    mode: str = "markdown",
) -> str:
    """Return the insertion string for `entry` tailored to `'markdown'`, `'docx'`, `'latex'`, `'html'`, `'docx_ooxml'`, or `'unicode'`."""
    m = (mode or "markdown").strip().lower()
    if isinstance(entry, str):
        return entry
    if m in ("latex", "tex", "typeset", "typeset_studio"):
        return entry.latex
    if m in ("unicode", "plain"):
        return entry.symbol
    if entry.script in ("rashi", "ktav", "solitreo"):
        if m in ("docx_ooxml", "ooxml", "word_ooxml"):
            return format_hebrew_script_docx_run_xml(entry.symbol, entry.script)
        return format_hebrew_script_html_span(entry.symbol, entry.script)
    return entry.symbol


# ==============================================================================
# 4. Headless-Safe Unified SymbolPickerDialog & CodeBlockDialog
# ==============================================================================

class SymbolPickerDialog(QDialog):
    """Unified searchable 509-Symbol 14-Category Symbol Picker (PySide6 + Headless safe)."""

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
        load_bundled_hebrew_fonts()

        if hasattr(self, "setWindowTitle"):
            self.setWindowTitle(
                f"Symbol Picker — {len(SYMBOL_CATALOG)} Symbols ({len(SYMBOL_CATEGORIES)} Categories)"
            )
        if hasattr(self, "resize"):
            self.resize(620, 460)

        layout = QVBoxLayout(self)
        top_row = QHBoxLayout()

        self.search_input = QLineEdit()
        if hasattr(self.search_input, "setPlaceholderText"):
            self.search_input.setPlaceholderText(
                "Search 500+ symbols by name, LaTeX (\\alpha), Hebrew/Niqqud, or U+hex..."
            )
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
            badge = " [Rashi]" if entry.is_rashi else ""
            label = (
                f"{entry.preview_symbol}   {entry.name}{badge}   [{entry.latex}]"
                f"   ({entry.unicode_hex}) — {entry.category}"
            )
            item = QListWidgetItem(label)
            if hasattr(item, "setData"):
                item.setData(Qt.ItemDataRole.UserRole, entry)
            if entry.is_rashi and QT_AVAILABLE and QtGui is not None and hasattr(item, "setFont"):
                qfont_cls = getattr(QtGui, "QFont", None)
                if qfont_cls is not None:
                    item.setFont(qfont_cls("Noto Rashi Hebrew", 12))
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
    "BUNDLED_HEBREW_FONT_FILES",
    "get_font_families",
    "get_font_entry",
    "get_bundled_rashi_font_path",
    "get_bundled_hebrew_font_paths",
    "load_bundled_hebrew_fonts",
    "FONT_SIZE_SCALE_PT",
    "FONT_SIZE_LABELS",
    "format_font_size_label",
    "parse_custom_font_size",
    "SYMBOL_CATEGORIES",
    "SymbolEntry",
    "SYMBOL_CATALOG",
    "RASHI_FONT_STACK",
    "KTAV_FONT_STACK",
    "SOLITREO_FONT_STACK",
    "DOTTED_CIRCLE",
    "format_rashi_html_span",
    "format_rashi_docx_run_xml",
    "format_hebrew_script_html_span",
    "format_hebrew_script_docx_run_xml",
    "search_symbols",
    "format_symbol_for_editor",
    "SymbolPickerDialog",
    "CodeBlockDialog",
]
