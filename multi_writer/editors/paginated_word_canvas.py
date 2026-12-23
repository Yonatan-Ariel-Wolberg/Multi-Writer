"""
Multi-Writer — Interactive Paginated Print-Layout Word Canvas
======================================================================
Module:       multi_writer.editors.paginated_word_canvas
Layer:        Editors
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (html, math, re, typing); multi_writer.core.security;
              multi_writer.export.docx_export; multi_writer.ui.{headless_qt, qt_compat, theme}

Purpose:
    Provides a 100% offline, interactive paginated print-layout Word canvas
    (`PaginatedWordCanvas`) and pure-Python HTML/CSS generator
    (`build_paginated_word_html`) rendering genuine physical A4 (210mm x 297mm)
    and US Letter (8.5in x 11in) paper sheets with drop-shadow page breaks,
    an interactive cm/in top margin ruler with draggable margin guides, live
    editable headers and footers with `Page X of Y` numbering, mid-document
    Portrait <-> Landscape page orientation switches, drag-resizable figures
    and tables, CriticMarkup Track Changes redlines, and Light / Dark / Book
    Sepia desk framing.

Key Invariants & Design Notes:
    - Uses `QWebEngineView` ONLY when `can_use_webengine()` is True; degrades
      cleanly to a scrollable `QTextBrowser` / headless widget under
      `QT_QPA_PLATFORM=offscreen` or headless stubs without crashing.
    - Sanitizes all untrusted Markdown HTML/URLs through `HTMLSanitizer` and
      `_StrictHTMLSanitizerParser.is_safe_url()` to prevent XSS injection.
    - Zero network calls, zero `eval`/`exec`, zero direct PyQt imports, and
      zero silent `except ...: pass` blocks.
"""

from __future__ import annotations

import html
import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from ..core.logging_utils import get_logger, log_suppressed
from ..core.security import HTMLSanitizer, _StrictHTMLSanitizerParser
from ..export.docx_export import DocxEngine
from ..ui.headless_qt import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
    Qt,
    QT_AVAILABLE,
    QtWebEngineWidgets,
    can_use_webengine,
)
from ..ui.qt_compat import Signal
from ..ui.theme import get_theme_tokens, normalize_theme_mode

_logger = get_logger("editors.paginated_word_canvas")

QWebEngineView = (
    getattr(QtWebEngineWidgets, "QWebEngineView", None)
    if (QT_AVAILABLE and QtWebEngineWidgets is not None)
    else None
)

PAPER_SPECS: Dict[str, Dict[str, Any]] = {
    "A4": {
        "label": "A4",
        "css_class": "mw-paper-a4",
        "width_mm": 210.0,
        "height_mm": 297.0,
        "css_portrait_w": "210mm",
        "css_portrait_h": "297mm",
        "css_landscape_w": "297mm",
        "css_landscape_h": "210mm",
        "ruler_unit": "cm",
        "ruler_total_portrait": 21.0,
        "ruler_total_landscape": 29.7,
        "page_css_portrait": "A4 portrait",
        "page_css_landscape": "A4 landscape",
    },
    "US Letter": {
        "label": "US Letter",
        "css_class": "mw-paper-letter",
        "width_mm": 215.9,
        "height_mm": 279.4,
        "css_portrait_w": "8.5in",
        "css_portrait_h": "11in",
        "css_landscape_w": "11in",
        "css_landscape_h": "8.5in",
        "ruler_unit": "in",
        "ruler_total_portrait": 8.5,
        "ruler_total_landscape": 11.0,
        "page_css_portrait": "letter portrait",
        "page_css_landscape": "letter landscape",
    },
    "Legal": {
        "label": "Legal",
        "css_class": "mw-paper-legal",
        "width_mm": 215.9,
        "height_mm": 355.6,
        "css_portrait_w": "8.5in",
        "css_portrait_h": "14in",
        "css_landscape_w": "14in",
        "css_landscape_h": "8.5in",
        "ruler_unit": "in",
        "ruler_total_portrait": 8.5,
        "ruler_total_landscape": 14.0,
        "page_css_portrait": "legal portrait",
        "page_css_landscape": "legal landscape",
    },
}

MARGIN_PRESETS_MM: Dict[str, Tuple[float, float, float, float]] = {
    "Standard 25mm": (25.0, 25.0, 25.0, 25.0),
    "Narrow 12.7mm": (12.7, 12.7, 12.7, 12.7),
    "Academic Thesis 25/25/25/20mm": (25.0, 25.0, 25.0, 20.0),
}

_SECTION_BREAK_RE = re.compile(
    r"^<!--\s*section\s*:\s*(landscape|portrait)\s*-->$",
    re.IGNORECASE,
)
_SECTION_PAGENUM_RE = re.compile(
    r"^<!--\s*[Ss][Ee][Cc][Tt][Ii][Oo][Nn]\s*:\s*[Pp][Aa][Gg][Ee]-[Nn][Uu][Mm][Bb][Ee][Rr]\s+"
    r"(roman|Roman|arabic|Arabic|alph|Alph|none|None|gobble|Gobble)"
    r"(?:\s+[Ss][Tt][Aa][Rr][Tt]\s*=\s*(\d+))?\s*-->$"
)
_SECTION_TITLEPAGE_UNNUMBERED_RE = re.compile(
    r"^<!--\s*section\s*:\s*titlepage-unnumbered\s*-->$",
    re.IGNORECASE,
)
_EXPLICIT_PAGEBREAK_RE = re.compile(
    r"^(?:---pagebreak---|<!--\s*pagebreak\s*-->|\*\*\*pagebreak\*\*\*|\\newpage|\\pagebreak)$",
    re.IGNORECASE,
)

_ROMAN_NUMERAL_PAIRS: Tuple[Tuple[int, str], ...] = (
    (1000, "M"),
    (900, "CM"),
    (500, "D"),
    (400, "CD"),
    (100, "C"),
    (90, "XC"),
    (50, "L"),
    (40, "XL"),
    (10, "X"),
    (9, "IX"),
    (5, "V"),
    (4, "IV"),
    (1, "I"),
)


def int_to_roman(n: int, uppercase: bool = False) -> str:
    """Convert any positive integer (1..3999+) to lowercase (`i..N`) or uppercase (`I..N`) Roman numerals."""
    val = int(n)
    if val <= 0:
        return str(val)
    parts: List[str] = []
    rem = val
    for arabic_val, sym in _ROMAN_NUMERAL_PAIRS:
        while rem >= arabic_val:
            parts.append(sym)
            rem -= arabic_val
    out = "".join(parts)
    return out if uppercase else out.lower()


def int_to_alph(n: int, uppercase: bool = False) -> str:
    """Convert any positive integer (1..N) to alphabetic page labels (`a..z, aa..zz` or `A..Z, AA..ZZ`)."""
    val = int(n)
    if val <= 0:
        return str(val)
    base = ord("A") if uppercase else ord("a")
    chars: List[str] = []
    while val > 0:
        val, rem = divmod(val - 1, 26)
        chars.append(chr(base + rem))
    return "".join(reversed(chars))


def format_page_number(n: int, fmt: str = "arabic") -> str:
    """Format logical page integer `n` according to `roman`, `Roman`, `arabic`, `alph`, `Alph`, or `none`."""
    f = (fmt or "arabic").strip()
    if f in ("none", "gobble"):
        return ""
    if f == "roman":
        return int_to_roman(n, uppercase=False)
    if f == "Roman":
        return int_to_roman(n, uppercase=True)
    if f == "alph":
        return int_to_alph(n, uppercase=False)
    if f == "Alph":
        return int_to_alph(n, uppercase=True)
    return str(int(n))


def _normalize_canvas_pagenum_fmt(raw_fmt: str) -> str:
    s = (raw_fmt or "").strip()
    if s in ("roman", "Roman", "alph", "Alph"):
        return s
    if s.lower() in ("none", "gobble"):
        return "none"
    return "arabic"
_MD_IMAGE_LINE_RE = re.compile(
    r'^!\[([^\]]*)\]\(\s*(?:<([^>]+)>|([^)\s]+))(?:\s+(?:"([^"]*)"|\'([^\']*)\'))?\s*\)'
    r'(?:\s*\{\s*width\s*=\s*(\d{1,3})\s*%?\s*\})?\s*$'
)
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_ORDERED_LIST_RE = re.compile(r"^\d+\.\s+(.*)$")
_RAW_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")


def normalize_paper_size(paper: Optional[str]) -> str:
    """Normalize a paper size selector string to `'A4'`, `'US Letter'`, or `'Legal'`."""
    raw = str(paper or "A4").strip().lower()
    if "letter" in raw:
        return "US Letter"
    if "legal" in raw:
        return "Legal"
    return "A4"


def normalize_margins_mm(
    margins_mm: Union[None, float, int, Sequence[float], Dict[str, float]] = None,
) -> Tuple[float, float, float, float]:
    """Normalize `(top, right, bottom, left)` page margins in millimetres safely."""
    default = (25.0, 25.0, 25.0, 25.0)
    if margins_mm is None:
        return default
    if isinstance(margins_mm, (int, float)):
        v = _clamp_margin_mm(float(margins_mm))
        return (v, v, v, v)
    if isinstance(margins_mm, dict):
        return (
            _clamp_margin_mm(float(margins_mm.get("top", 25.0))),
            _clamp_margin_mm(float(margins_mm.get("right", 25.0))),
            _clamp_margin_mm(float(margins_mm.get("bottom", 25.0))),
            _clamp_margin_mm(float(margins_mm.get("left", 25.0))),
        )
    try:
        seq = list(margins_mm)
    except TypeError:
        return default
    if len(seq) == 1:
        v = _clamp_margin_mm(float(seq[0]))
        return (v, v, v, v)
    if len(seq) == 2:
        tb = _clamp_margin_mm(float(seq[0]))
        lr = _clamp_margin_mm(float(seq[1]))
        return (tb, lr, tb, lr)
    if len(seq) >= 4:
        return (
            _clamp_margin_mm(float(seq[0])),
            _clamp_margin_mm(float(seq[1])),
            _clamp_margin_mm(float(seq[2])),
            _clamp_margin_mm(float(seq[3])),
        )
    return default


def _clamp_margin_mm(val: float) -> float:
    if math.isnan(val) or math.isinf(val):
        return 25.0
    return round(max(5.0, min(80.0, val)), 2)


def _canvas_theme_palette(theme_name: Optional[str]) -> Dict[str, str]:
    """Return desk, chrome, paper, ink, and CriticMarkup colors for Light, Dark, and Book Sepia."""
    mode = normalize_theme_mode(mode=theme_name, dark=(str(theme_name or "").strip().lower() == "dark"))
    if mode == "sepia":
        return {
            "mode": "sepia",
            "desk_bg": "#e5dbc6",
            "ruler_bg": "#efe6d4",
            "ruler_margin_bg": "#dfd2b7",
            "ruler_border": "#cbb998",
            "ruler_fg": "#5c4a38",
            "ruler_handle": "#994c24",
            "paper_bg": "#faf4e6",
            "paper_fg": "#2f251b",
            "paper_muted": "#72614f",
            "paper_border": "#d4c6ab",
            "paper_shadow": "0 6px 22px rgba(68, 45, 22, 0.16), 0 1px 4px rgba(68, 45, 22, 0.10)",
            "heading_h1": "#7c3a18",
            "heading_h2": "#994c24",
            "heading_h3": "#b45309",
            "table_head_bg": "#f1e7d2",
            "table_stripe_bg": "#f7efe0",
            "table_border": "#d4c6ab",
            "code_bg": "#efe6d4",
            "accent": "#994c24",
            "ins_bg": "#e6f2e1",
            "ins_fg": "#1e5631",
            "del_bg": "#f8e4dc",
            "del_fg": "#8b2c1d",
            "cmt_bg": "#f6eccb",
            "cmt_fg": "#7c4a12",
            "cmt_border": "#d6b972",
            "land_bg": "#f3ead8",
            "land_border": "#994c24",
            "land_fg": "#7c3a18",
            "port_bg": "#ede2cc",
            "port_border": "#6b5340",
            "port_fg": "#4a3728",
        }
    if mode == "dark":
        # Dark desk surround while keeping physical paper crisp paper-white for true print fidelity
        return {
            "mode": "dark",
            "desk_bg": "#0f172a",
            "ruler_bg": "#191d25",
            "ruler_margin_bg": "#252c3a",
            "ruler_border": "#334155",
            "ruler_fg": "#cbd5e1",
            "ruler_handle": "#60a5fa",
            "paper_bg": "#ffffff",
            "paper_fg": "#1e293b",
            "paper_muted": "#64748b",
            "paper_border": "#334155",
            "paper_shadow": "0 12px 34px rgba(0, 0, 0, 0.55), 0 2px 8px rgba(0, 0, 0, 0.35)",
            "heading_h1": "#1e3a8a",
            "heading_h2": "#1e40af",
            "heading_h3": "#2563eb",
            "table_head_bg": "#f1f5f9",
            "table_stripe_bg": "#f8fafc",
            "table_border": "#cbd5e1",
            "code_bg": "#f1f5f9",
            "accent": "#3b82f6",
            "ins_bg": "#dcfce7",
            "ins_fg": "#15803d",
            "del_bg": "#fee2e2",
            "del_fg": "#b91c1c",
            "cmt_bg": "#fef3c7",
            "cmt_fg": "#92400e",
            "cmt_border": "#f59e0b",
            "land_bg": "#1e293b",
            "land_border": "#3b82f6",
            "land_fg": "#93c5fd",
            "port_bg": "#132a2e",
            "port_border": "#14b8a6",
            "port_fg": "#5eead4",
        }
    return {
        "mode": "light",
        "desk_bg": "#e2e6ec",
        "ruler_bg": "#f8fafc",
        "ruler_margin_bg": "#e2e8f0",
        "ruler_border": "#cbd5e1",
        "ruler_fg": "#475569",
        "ruler_handle": "#2563eb",
        "paper_bg": "#ffffff",
        "paper_fg": "#1e293b",
        "paper_muted": "#64748b",
        "paper_border": "#cbd5e1",
        "paper_shadow": "0 6px 20px rgba(15, 23, 42, 0.12), 0 1px 3px rgba(15, 23, 42, 0.08)",
        "heading_h1": "#1e3a8a",
        "heading_h2": "#1e40af",
        "heading_h3": "#2563eb",
        "table_head_bg": "#f1f5f9",
        "table_stripe_bg": "#f8fafc",
        "table_border": "#cbd5e1",
        "code_bg": "#f1f5f9",
        "accent": "#2563eb",
        "ins_bg": "#dcfce7",
        "ins_fg": "#166534",
        "del_bg": "#fee2e2",
        "del_fg": "#991b1b",
        "cmt_bg": "#fef3c7",
        "cmt_fg": "#92400e",
        "cmt_border": "#fde68a",
        "land_bg": "#eff6ff",
        "land_border": "#2563eb",
        "land_fg": "#1d4ed8",
        "port_bg": "#f0fdfa",
        "port_border": "#0d9488",
        "port_fg": "#0f766e",
    }


def _strip_unsafe_html_fragment(raw_text: str) -> str:
    """
    Sanitize any raw HTML embedded in user text via HTMLSanitizer while preserving
    plain text punctuation safely. Drops <script>, <iframe>, <svg>, on* attributes,
    and javascript:/data:/vbscript: URLs completely.
    """
    if not raw_text:
        return ""
    if "<" not in raw_text and ">" not in raw_text:
        return html.escape(raw_text, quote=False)
    # Pass through HTMLSanitizer so <script>...</script> subtrees and on* handlers are stripped entirely
    sanitized = HTMLSanitizer.sanitize(raw_text)
    return sanitized


def _sanitize_plain_field(val: str) -> str:
    """Sanitize a metadata/header/footer string: drop dangerous HTML subtrees and escape safely."""
    if not val:
        return ""
    cleaned = HTMLSanitizer.sanitize(str(val))
    # Strip any residual allowed tags from header/footer plain fields
    plain = re.sub(r"<[^>]+>", "", cleaned)
    return html.unescape(plain).strip()


def _count_prose_words(markdown_text: str) -> int:
    """Count lexical words in Markdown excluding HTML section/pagebreak comments."""
    if not markdown_text:
        return 0
    cleaned = re.sub(
        r"<!--\s*(?:section\s*:\s*(?:landscape|portrait|titlepage-unnumbered|page-number[^<>]*)|pagebreak)\s*-->",
        " ",
        markdown_text,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"(?:---pagebreak---|\*\*\*pagebreak\*\*\*)", " ", cleaned, flags=re.IGNORECASE)
    return len(re.findall(r"\S+", cleaned))


def _split_markdown_into_orientation_sections(markdown_text: str) -> List[Dict[str, Any]]:
    """
    Split Markdown into ordered layout/numbering sections on `<!-- section:landscape|portrait -->`,
    `<!-- section:page-number ... -->`, and `<!-- section:titlepage-unnumbered -->`, ignoring
    markers inside fenced code blocks.
    """
    text = (markdown_text or "").replace("\r\n", "\n")
    sections: List[Dict[str, Any]] = [{
        "orientation": "portrait",
        "page_num_fmt": "arabic",
        "page_num_start": None,
        "suppress_first_page": False,
        "explicit_numbering": False,
        "section_reason": "initial",
        "lines": [],
    }]
    in_code = False

    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            sections[-1]["lines"].append(line)
            continue

        if not in_code:
            m_sec = _SECTION_BREAK_RE.match(stripped)
            if m_sec:
                new_orient = m_sec.group(1).lower()
                cur = sections[-1]
                cur_has_content = any(ln.strip() for ln in cur["lines"])
                if not cur_has_content:
                    cur["orientation"] = new_orient
                elif cur["orientation"] != new_orient:
                    sections.append({
                        "orientation": new_orient,
                        "page_num_fmt": cur["page_num_fmt"],
                        "page_num_start": None,
                        "suppress_first_page": False,
                        "explicit_numbering": cur["explicit_numbering"],
                        "section_reason": "orientation",
                        "lines": [],
                    })
                continue

            m_tp = _SECTION_TITLEPAGE_UNNUMBERED_RE.match(stripped)
            if m_tp:
                cur = sections[-1]
                cur_has_content = any(ln.strip() for ln in cur["lines"])
                if not cur_has_content:
                    cur["suppress_first_page"] = True
                    cur["explicit_numbering"] = True
                    cur["section_reason"] = "titlepage"
                else:
                    sections.append({
                        "orientation": cur["orientation"],
                        "page_num_fmt": cur["page_num_fmt"],
                        "page_num_start": None,
                        "suppress_first_page": True,
                        "explicit_numbering": True,
                        "section_reason": "titlepage",
                        "lines": [],
                    })
                continue

            m_pg = _SECTION_PAGENUM_RE.match(stripped)
            if m_pg:
                new_fmt = _normalize_canvas_pagenum_fmt(m_pg.group(1))
                new_start = int(m_pg.group(2)) if m_pg.group(2) else None
                cur = sections[-1]
                cur_has_content = any(ln.strip() for ln in cur["lines"])
                if not cur_has_content and not cur["suppress_first_page"]:
                    cur["page_num_fmt"] = new_fmt
                    cur["page_num_start"] = new_start
                    cur["explicit_numbering"] = True
                    cur["section_reason"] = "page_number"
                else:
                    sections.append({
                        "orientation": cur["orientation"],
                        "page_num_fmt": new_fmt,
                        "page_num_start": new_start,
                        "suppress_first_page": False,
                        "explicit_numbering": True,
                        "section_reason": "page_number",
                        "lines": [],
                    })
                continue

        sections[-1]["lines"].append(line)

    if not sections:
        sections = [{
            "orientation": "portrait",
            "page_num_fmt": "arabic",
            "page_num_start": None,
            "suppress_first_page": False,
            "explicit_numbering": False,
            "section_reason": "initial",
            "lines": [],
        }]
    return sections


def _group_lines_into_blocks(lines: List[str]) -> List[Dict[str, Any]]:
    """Group Markdown lines within a single section chunk into indivisible layout blocks with weight estimates."""
    blocks: List[Dict[str, Any]] = []
    idx = 0
    n = len(lines)

    while idx < n:
        line = lines[idx]
        s = line.strip()
        if not s:
            idx += 1
            continue

        # Fenced code block (including mermaid)
        if s.startswith("```"):
            lang = s[3:].strip()
            buf: List[str] = []
            idx += 1
            while idx < n and not lines[idx].strip().startswith("```"):
                buf.append(lines[idx])
                idx += 1
            if idx < n:
                idx += 1
            weight = max(45, len(buf) * 14)
            blocks.append({"type": "code", "lang": lang, "lines": buf, "weight": weight})
            continue

        # Pipe table
        if s.startswith("|") and s.endswith("|"):
            t_rows: List[str] = []
            while idx < n and lines[idx].strip().startswith("|") and lines[idx].strip().endswith("|"):
                t_rows.append(lines[idx].strip())
                idx += 1
            weight = max(55, len(t_rows) * 26)
            blocks.append({"type": "table", "rows": t_rows, "weight": weight})
            continue

        # Standalone image / figure line
        m_img = _MD_IMAGE_LINE_RE.match(s)
        if m_img:
            alt = m_img.group(1) or ""
            src = (m_img.group(2) or m_img.group(3) or "").strip()
            caption = m_img.group(4) or m_img.group(5) or alt
            width_pct = int(m_img.group(6)) if m_img.group(6) else 80
            width_pct = max(20, min(100, width_pct))
            blocks.append({
                "type": "figure",
                "alt": alt,
                "src": src,
                "caption": caption,
                "width_pct": width_pct,
                "weight": 110,
            })
            idx += 1
            continue

        # Heading
        m_h = _HEADING_RE.match(s)
        if m_h:
            level = len(m_h.group(1))
            text_h = m_h.group(2).strip()
            blocks.append({
                "type": "heading",
                "level": level,
                "text": text_h,
                "weight": max(24, len(text_h.split()) + (32 if level <= 2 else 18)),
            })
            idx += 1
            continue

        # Horizontal rule
        if re.fullmatch(r"(?:-{3,}|\*{3,}|_{3,})", s):
            blocks.append({"type": "hr", "weight": 12})
            idx += 1
            continue

        # Blockquote
        if s.startswith("> "):
            q_lines: List[str] = []
            while idx < n and lines[idx].strip().startswith("> "):
                q_lines.append(lines[idx].strip()[2:])
                idx += 1
            q_text = " ".join(q_lines)
            blocks.append({"type": "blockquote", "text": q_text, "weight": max(20, len(q_text.split()) + 12)})
            continue

        # Unordered list
        if s.startswith("- ") or s.startswith("* "):
            items: List[str] = []
            while idx < n and (lines[idx].strip().startswith("- ") or lines[idx].strip().startswith("* ")):
                items.append(lines[idx].strip()[2:])
                idx += 1
            w = sum(max(8, len(it.split()) + 4) for it in items)
            blocks.append({"type": "ul", "items": items, "weight": w})
            continue

        # Ordered list
        if _ORDERED_LIST_RE.match(s):
            items_ol: List[str] = []
            while idx < n:
                m_ol = _ORDERED_LIST_RE.match(lines[idx].strip())
                if not m_ol:
                    break
                items_ol.append(m_ol.group(1))
                idx += 1
            w = sum(max(8, len(it.split()) + 4) for it in items_ol)
            blocks.append({"type": "ol", "items": items_ol, "weight": w})
            continue

        # Standard paragraph (coalesce consecutive non-empty plain lines)
        p_lines = [s]
        idx += 1
        while idx < n:
            nxt = lines[idx].strip()
            if (
                not nxt
                or nxt.startswith("```")
                or nxt.startswith("#")
                or nxt.startswith("> ")
                or nxt.startswith("- ")
                or nxt.startswith("* ")
                or (nxt.startswith("|") and nxt.endswith("|"))
                or _ORDERED_LIST_RE.match(nxt)
                or _MD_IMAGE_LINE_RE.match(nxt)
                or re.fullmatch(r"(?:-{3,}|\*{3,}|_{3,})", nxt)
            ):
                break
            p_lines.append(nxt)
            idx += 1
        p_text = " ".join(p_lines)
        blocks.append({"type": "paragraph", "text": p_text, "weight": max(14, len(p_text.split()) + 8)})

    return blocks


def analyze_paginated_document(
    markdown_text: str,
    paper: str = "A4",
    margins_mm: Union[None, float, int, Sequence[float], Dict[str, float]] = (25.0, 25.0, 25.0, 25.0),
    *,
    words_per_page_portrait: int = 420,
    words_per_page_landscape: int = 520,
) -> Dict[str, Any]:
    """
    Paginate Markdown into physical sheets honoring mid-document Portrait <-> Landscape
    section breaks, explicit page breaks, paper dimensions, and margin area.
    """
    canon_paper = normalize_paper_size(paper)
    m_top, m_right, m_bottom, m_left = normalize_margins_mm(margins_mm)
    spec = PAPER_SPECS[canon_paper]

    raw_sections = _split_markdown_into_orientation_sections(markdown_text)
    has_custom_numbering = any(
        bool(s.get("explicit_numbering") or s.get("suppress_first_page"))
        for s in raw_sections
    )
    pages: List[Dict[str, Any]] = []
    orientation_sections: List[Dict[str, Any]] = []
    logical_counter = 0

    for sec_idx, sec in enumerate(raw_sections):
        orient = sec["orientation"]
        is_land = orient == "landscape"
        sec_fmt = str(sec.get("page_num_fmt") or "arabic")
        sec_start = sec.get("page_num_start")
        sec_suppress_first = bool(sec.get("suppress_first_page", False))
        sec_reason = str(sec.get("section_reason") or "orientation")

        # Scale page budget gently by printable area ratio vs standard 25mm margins
        sheet_w = spec["height_mm"] if is_land else spec["width_mm"]
        sheet_h = spec["width_mm"] if is_land else spec["height_mm"]
        std_area = max(1.0, (sheet_w - 50.0) * (sheet_h - 50.0))
        cur_area = max(1.0, max(40.0, sheet_w - m_left - m_right) * max(40.0, sheet_h - m_top - m_bottom))
        area_scale = max(0.55, min(1.55, cur_area / std_area))
        base_budget = words_per_page_landscape if is_land else words_per_page_portrait
        page_budget = max(120, int(round(base_budget * area_scale)))

        # Split section lines on explicit page breaks outside code fences
        explicit_chunks: List[List[str]] = [[]]
        in_code = False
        for ln in sec["lines"]:
            st = ln.strip()
            if st.startswith("```"):
                in_code = not in_code
                explicit_chunks[-1].append(ln)
                continue
            if not in_code and _EXPLICIT_PAGEBREAK_RE.match(st):
                explicit_chunks.append([])
                continue
            explicit_chunks[-1].append(ln)

        sec_start_page = len(pages) + 1
        sec_pages_added = 0

        def _append_page(blocks_list: List[Dict[str, Any]], is_exp_break: bool) -> None:
            nonlocal sec_pages_added, logical_counter
            is_first_in_sec = sec_pages_added == 0
            if is_first_in_sec and sec_start is not None:
                logical_counter = max(1, int(sec_start))
            else:
                logical_counter += 1
            is_suppressed = (is_first_in_sec and sec_suppress_first) or (sec_fmt in ("none", "gobble"))
            fmt_label = "" if is_suppressed else format_page_number(logical_counter, sec_fmt)
            pages.append({
                "page_number": len(pages) + 1,
                "logical_page_number": logical_counter,
                "page_number_format": sec_fmt,
                "formatted_page_number": fmt_label,
                "suppress_page_number": is_suppressed,
                "orientation": orient,
                "section_index": sec_idx,
                "section_reason": sec_reason,
                "is_section_start": sec_idx > 0 and is_first_in_sec,
                "is_explicit_break": is_exp_break,
                "blocks": blocks_list,
            })
            sec_pages_added += 1

        for ch_idx, chunk_lines in enumerate(explicit_chunks):
            blocks = _group_lines_into_blocks(chunk_lines)
            if not blocks:
                if sec_pages_added == 0 and ch_idx == 0:
                    _append_page([], False)
                continue

            cur_blocks: List[Dict[str, Any]] = []
            cur_weight = 0
            first_of_chunk = True

            for blk in blocks:
                w = int(blk.get("weight", 20))
                if cur_blocks and (cur_weight + w > page_budget):
                    _append_page(cur_blocks, ch_idx > 0 and first_of_chunk)
                    first_of_chunk = False
                    cur_blocks = [blk]
                    cur_weight = w
                else:
                    cur_blocks.append(blk)
                    cur_weight += w

            if cur_blocks:
                _append_page(cur_blocks, ch_idx > 0 and first_of_chunk)

        sec_end_page = len(pages)
        orientation_sections.append({
            "section_index": sec_idx,
            "orientation": orient,
            "page_number_format": sec_fmt,
            "page_number_start": sec_start,
            "suppress_first_page": sec_suppress_first,
            "start_page": sec_start_page,
            "end_page": sec_end_page,
            "page_count": max(1, sec_end_page - sec_start_page + 1),
        })

    if not pages:
        pages.append({
            "page_number": 1,
            "logical_page_number": 1,
            "page_number_format": "arabic",
            "formatted_page_number": "1",
            "suppress_page_number": False,
            "orientation": "portrait",
            "section_index": 0,
            "section_reason": "initial",
            "is_section_start": False,
            "is_explicit_break": False,
            "blocks": [],
        })
        orientation_sections = [{
            "section_index": 0,
            "orientation": "portrait",
            "page_number_format": "arabic",
            "page_number_start": None,
            "suppress_first_page": False,
            "start_page": 1,
            "end_page": 1,
            "page_count": 1,
        }]

    total_pages = len(pages)
    for idx, p in enumerate(pages, start=1):
        p["page_number"] = idx
        p["total_pages"] = total_pages

    return {
        "page_count": total_pages,
        "paper_size": canon_paper,
        "margins_mm": (m_top, m_right, m_bottom, m_left),
        "orientation_sections": orientation_sections,
        "page_orientations": [p["orientation"] for p in pages],
        "page_numbers_formatted": [p["formatted_page_number"] for p in pages],
        "has_custom_numbering": has_custom_numbering,
        "word_count": _count_prose_words(markdown_text),
        "pages": pages,
    }


def _format_inline_safe(text: str, pal: Dict[str, str]) -> str:
    """Format inline Markdown & CriticMarkup safely with strict XSS neutralization."""
    if not text:
        return ""

    protected: List[str] = []

    def _stash(fragment: str) -> str:
        idx = len(protected)
        protected.append(fragment)
        return f"MWPWCINL{idx}TOK"

    s = text

    # 1. Protect inline code `...` (strictly HTML-escaped)
    s = re.sub(
        r"`([^`\n]+?)`",
        lambda m: _stash(f"<code>{html.escape(m.group(1), quote=False)}</code>"),
        s,
    )

    # 2. Protect CriticMarkup comments {>>...<<} & [^comment: ...]
    def _critic_comment_repl(m: re.Match) -> str:
        inner = _sanitize_plain_field(m.group(1))
        return _stash(
            '<span class="mw-track-comment mw-critic-comment" data-critic="comment" '
            f'style="background-color:{pal["cmt_bg"]};color:{pal["cmt_fg"]};'
            f'border:1px solid {pal["cmt_border"]};padding:1px 6px;border-radius:4px;font-size:8.5pt;">'
            f"&#128172; {html.escape(inner, quote=False)}</span>"
        )

    s = re.sub(r"\{>>(.*?)<<\}", _critic_comment_repl, s, flags=re.DOTALL)
    s = re.sub(r"\[\^comment:\s*(.*?)\]", _critic_comment_repl, s)

    # 3. Protect CriticMarkup substitutions {~~old~>new~~} before ~~strike~~
    def _critic_sub_repl(m: re.Match) -> str:
        old_clean = _strip_unsafe_html_fragment(m.group(1))
        new_clean = _strip_unsafe_html_fragment(m.group(2))
        return _stash(
            f'<del class="mw-track-del mw-del" data-critic="sub-del" '
            f'style="background-color:{pal["del_bg"]};color:{pal["del_fg"]};text-decoration:line-through;'
            f'padding:1px 3px;border-radius:2px;">{old_clean}</del>'
            f'<ins class="mw-track-ins mw-ins" data-critic="sub-ins" '
            f'style="background-color:{pal["ins_bg"]};color:{pal["ins_fg"]};text-decoration:underline;'
            f'padding:1px 3px;border-radius:2px;">{new_clean}</ins>'
        )

    s = re.sub(r"\{~~(.*?)~>(.*?)~~\}", _critic_sub_repl, s, flags=re.DOTALL)

    # 4. Protect CriticMarkup insertions {++...++}
    def _critic_ins_repl(m: re.Match) -> str:
        inner_clean = _strip_unsafe_html_fragment(m.group(1))
        return _stash(
            f'<ins class="mw-track-ins mw-ins" data-critic="ins" '
            f'style="background-color:{pal["ins_bg"]};color:{pal["ins_fg"]};text-decoration:underline;'
            f'padding:1px 3px;border-radius:2px;">{inner_clean}</ins>'
        )

    s = re.sub(r"\{\+\+(.*?)\+\+\}", _critic_ins_repl, s, flags=re.DOTALL)

    # 5. Protect CriticMarkup deletions {--...--}
    def _critic_del_repl(m: re.Match) -> str:
        inner_clean = _strip_unsafe_html_fragment(m.group(1))
        return _stash(
            f'<del class="mw-track-del mw-del" data-critic="del" '
            f'style="background-color:{pal["del_bg"]};color:{pal["del_fg"]};text-decoration:line-through;'
            f'padding:1px 3px;border-radius:2px;">{inner_clean}</del>'
        )

    s = re.sub(r"\{--(.*?)--\}", _critic_del_repl, s, flags=re.DOTALL)

    # 6. Inline Markdown images ![alt](url) with strict URL scheme guard
    def _inline_img_repl(m: re.Match) -> str:
        alt_txt = _sanitize_plain_field(m.group(1))
        raw_url = m.group(2).strip()
        if not _StrictHTMLSanitizerParser.is_safe_url(raw_url):
            return _stash(f'<span class="mw-blocked-image">[{html.escape(alt_txt or "Blocked image")}]</span>')
        return _stash(
            '<span class="mw-resizable mw-resizable-inline-img" data-resizable="image" data-width-pct="50" style="width:50%;">'
            f'<img src="{html.escape(raw_url, quote=True)}" alt="{html.escape(alt_txt, quote=True)}" class="mw-canvas-img" />'
            '<span class="mw-resize-handle mw-resize-handle-e" data-resize-handle="e"></span>'
            "</span>"
        )

    s = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", _inline_img_repl, s)

    # 7. Inline Markdown links [label](url) with strict URL scheme guard
    def _inline_link_repl(m: re.Match) -> str:
        label_clean = _strip_unsafe_html_fragment(m.group(1))
        raw_url = m.group(2).strip()
        if not _StrictHTMLSanitizerParser.is_safe_url(raw_url):
            return _stash(f'<span class="mw-blocked-link">{label_clean}</span>')
        return _stash(
            f'<a href="{html.escape(raw_url, quote=True)}" rel="noopener noreferrer">{label_clean}</a>'
        )

    s = re.sub(r"(?<!\!)\[([^\]]+)\]\(([^)]+)\)", _inline_link_repl, s)

    # 8. Sanitize remaining text against raw HTML/XSS tags (<script>, <img onerror=...>, <iframe>, <svg>, etc.)
    s = _strip_unsafe_html_fragment(s)

    # 9. Standard Markdown emphasis, footnotes, and highlights
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"__(.+?)__", r"<u>\1</u>", s)
    s = re.sub(r"~~(.+?)~~", r"<s>\1</s>", s)
    s = re.sub(r"==(.+?)==", r'<mark class="mw-highlight">\1</mark>', s)
    s = re.sub(r"~([a-zA-Z0-9]+)~", r"<sub>\1</sub>", s)
    s = re.sub(r"\^([a-zA-Z0-9]+)\^", r"<sup>\1</sup>", s)
    s = re.sub(r"\[\^([0-9a-zA-Z_-]+)\]", r'<sup class="mw-footnote-ref">[\1]</sup>', s)

    # 10. Restore protected trusted HTML fragments
    for idx, frag in enumerate(protected):
        s = s.replace(f"MWPWCINL{idx}TOK", frag)

    return s


def _render_block_html(blk: Dict[str, Any], pal: Dict[str, str]) -> str:
    btype = blk["type"]
    if btype == "heading":
        lvl = max(1, min(6, int(blk["level"])))
        return f"<h{lvl}>{_format_inline_safe(blk['text'], pal)}</h{lvl}>"

    if btype == "paragraph":
        return f"<p>{_format_inline_safe(blk['text'], pal)}</p>"

    if btype == "blockquote":
        return f"<blockquote>{_format_inline_safe(blk['text'], pal)}</blockquote>"

    if btype == "hr":
        return "<hr />"

    if btype == "ul":
        lis = "".join(f"<li>{_format_inline_safe(it, pal)}</li>" for it in blk["items"])
        return f"<ul>{lis}</ul>"

    if btype == "ol":
        lis = "".join(f"<li>{_format_inline_safe(it, pal)}</li>" for it in blk["items"])
        return f"<ol>{lis}</ol>"

    if btype == "code":
        lang = re.sub(r"[^a-zA-Z0-9_\-+]", "", str(blk.get("lang") or ""))
        code_body = "\n".join(blk.get("lines") or [])
        if lang.lower() == "mermaid":
            try:
                from ..export.mermaid_renderer import MermaidRenderer
                mmd_theme = "sepia" if pal["mode"] == "sepia" else "light"
                svg_markup = MermaidRenderer.render_svg(code_body, theme=mmd_theme)
                return (
                    '<figure class="mw-resizable mw-resizable-figure mw-mermaid-figure" '
                    'data-resizable="image" data-width-pct="92" style="width:92%;">'
                    f'<div class="mw-mermaid-svg">{svg_markup}</div>'
                    '<span class="mw-resize-handle mw-resize-handle-e" data-resize-handle="e" title="Drag to resize"></span>'
                    '<span class="mw-resize-handle mw-resize-handle-se" data-resize-handle="se" title="Drag to resize"></span>'
                    '<span class="mw-resize-badge">92%</span>'
                    "</figure>"
                )
            except Exception as exc:
                log_suppressed(_logger, "Mermaid SVG rendering failed inside PaginatedWordCanvas; showing code block", exc)
        cls_attr = f' class="language-{lang}"' if lang else ""
        return f'<pre data-lang="{html.escape(lang, quote=True)}"><code{cls_attr}>{html.escape(code_body, quote=False)}</code></pre>'

    if btype == "figure":
        raw_src = str(blk.get("src") or "").strip()
        alt_txt = _sanitize_plain_field(str(blk.get("alt") or ""))
        cap_txt = _sanitize_plain_field(str(blk.get("caption") or ""))
        width_pct = max(20, min(100, int(blk.get("width_pct", 80))))
        if not _StrictHTMLSanitizerParser.is_safe_url(raw_src):
            return (
                '<figure class="mw-resizable mw-resizable-figure mw-figure-blocked" '
                f'data-resizable="image" data-width-pct="{width_pct}" style="width:{width_pct}%;">'
                f'<div class="mw-blocked-image">[Blocked unsafe image URL: {html.escape(alt_txt or "figure")}]</div>'
                "</figure>"
            )
        cap_html = f'<figcaption class="mw-figure-caption">{html.escape(cap_txt, quote=False)}</figcaption>' if cap_txt else ""
        return (
            '<figure class="mw-resizable mw-resizable-figure" '
            f'data-resizable="image" data-width-pct="{width_pct}" '
            f'data-src="{html.escape(raw_src, quote=True)}" style="width:{width_pct}%;">'
            f'<img src="{html.escape(raw_src, quote=True)}" alt="{html.escape(alt_txt, quote=True)}" class="mw-canvas-img" />'
            f"{cap_html}"
            '<span class="mw-resize-handle mw-resize-handle-e" data-resize-handle="e" title="Drag to resize figure"></span>'
            '<span class="mw-resize-handle mw-resize-handle-se" data-resize-handle="se" title="Drag to resize figure"></span>'
            f'<span class="mw-resize-badge">{width_pct}%</span>'
            "</figure>"
        )

    if btype == "table":
        rows = blk.get("rows") or []

        def _split_canvas_pipe_row(row_text: str) -> List[str]:
            inner = row_text.strip()
            if inner.startswith("|"):
                inner = inner[1:]
            if inner.endswith("|"):
                inner = inner[:-1]
            out_cells: List[str] = []
            buf: List[str] = []
            bracket_depth = 0
            brace_depth = 0
            idx = 0
            n = len(inner)
            while idx < n:
                ch = inner[idx]
                if ch == "\\" and idx + 1 < n and inner[idx + 1] == "|":
                    buf.append("|")
                    idx += 2
                    continue
                if ch == "[":
                    bracket_depth += 1
                    buf.append(ch)
                elif ch == "]" and bracket_depth > 0:
                    bracket_depth -= 1
                    buf.append(ch)
                elif ch == "{":
                    brace_depth += 1
                    buf.append(ch)
                elif ch == "}" and brace_depth > 0:
                    brace_depth -= 1
                    buf.append(ch)
                elif ch == "|" and bracket_depth == 0 and brace_depth == 0:
                    out_cells.append("".join(buf).strip())
                    buf = []
                else:
                    buf.append(ch)
                idx += 1
            out_cells.append("".join(buf).strip())
            return out_cells

        def _render_canvas_table_cell(raw_cell: str, cell_tag: str) -> str:
            m_diag = re.fullmatch(r"\[\[\s*diag\s*:\s*([^|\]]+)\|\s*([^\]]+)\s*\]\]", raw_cell.strip(), flags=re.IGNORECASE)
            if not m_diag:
                m_diag = re.fullmatch(
                    r"\\diagbox(?:\[[^\]]*\])?\s*\{([^{}]*)\}\s*\{([^{}]*)\}",
                    raw_cell.strip(),
                )
            if m_diag:
                d_row = _format_inline_safe(m_diag.group(1).strip(), pal)
                d_col = _format_inline_safe(m_diag.group(2).strip(), pal)
                return (
                    f'<{cell_tag} class="mw-diag-cell" style="position:relative;padding:6px 8px;min-width:96px;'
                    f'background:linear-gradient(to top right, transparent calc(50% - 1px), {pal["paper_border"]} 50%, transparent calc(50% + 1px));">'
                    f'<div style="text-align:right;font-size:0.85em;">{d_col}</div>'
                    f'<div style="text-align:left;font-size:0.85em;">{d_row}</div>'
                    f"</{cell_tag}>"
                )
            return f"<{cell_tag}>{_format_inline_safe(raw_cell, pal)}</{cell_tag}>"

        t_parts = ['<table class="mw-word-table">']
        is_first = True
        for row_str in rows:
            cells = _split_canvas_pipe_row(row_str)
            if all(set(c).issubset({"-", ":", " "}) for c in cells):
                continue
            tag = "th" if is_first else "td"
            row_cells = "".join(_render_canvas_table_cell(c, tag) for c in cells)
            if is_first:
                t_parts.append(f"<thead><tr>{row_cells}</tr></thead><tbody>")
            else:
                t_parts.append(f"<tr>{row_cells}</tr>")
            is_first = False
        if not is_first:
            t_parts.append("</tbody>")
        t_parts.append("</table>")
        table_markup = "".join(t_parts)
        return (
            '<div class="mw-resizable mw-resizable-table" data-resizable="table" '
            'data-width-pct="100" style="width:100%;">'
            f"{table_markup}"
            '<span class="mw-resize-handle mw-resize-handle-e" data-resize-handle="e" title="Drag to resize table"></span>'
            '<span class="mw-resize-badge">100%</span>'
            "</div>"
        )

    return ""


def _build_top_ruler_html(
    spec: Dict[str, Any],
    margins_mm: Tuple[float, float, float, float],
    active_orientation: str = "portrait",
) -> str:
    """Build interactive top cm/in margin ruler HTML with shaded margin zones and draggable guides."""
    _, m_right, _, m_left = margins_mm
    is_land = active_orientation == "landscape"
    unit = spec["ruler_unit"]
    sheet_w_mm = spec["height_mm"] if is_land else spec["width_mm"]
    total_units = spec["ruler_total_landscape"] if is_land else spec["ruler_total_portrait"]

    left_pct = round(max(2.0, min(42.0, (m_left / sheet_w_mm) * 100.0)), 2)
    right_pct = round(max(2.0, min(42.0, (m_right / sheet_w_mm) * 100.0)), 2)
    width_css = spec["css_landscape_w"] if is_land else spec["css_portrait_w"]

    ticks: List[str] = []
    major_count = int(math.floor(total_units))
    for u in range(0, major_count + 1):
        pct = round((u / total_units) * 100.0, 2)
        ticks.append(
            f'<span class="mw-ruler-tick mw-ruler-tick-major" style="left:{pct}%;">'
            f'<span class="mw-ruler-label">{u}</span></span>'
        )
        half_u = u + 0.5
        if half_u < total_units:
            hpct = round((half_u / total_units) * 100.0, 2)
            ticks.append(f'<span class="mw-ruler-tick mw-ruler-tick-half" style="left:{hpct}%;"></span>')

    return (
        '<div class="mw-ruler-bar" role="region" aria-label="Page margin ruler">'
        f'<div class="mw-top-ruler" id="mwTopRuler" data-unit="{html.escape(unit, quote=True)}" '
        f'data-paper="{html.escape(spec["label"], quote=True)}" '
        f'data-sheet-width-mm="{sheet_w_mm:.1f}" '
        f'data-margin-left-mm="{m_left:.1f}" data-margin-right-mm="{m_right:.1f}" '
        f'style="width:{width_css};">'
        f'<div class="mw-ruler-margin-left" style="width:{left_pct}%;"></div>'
        f'<div class="mw-ruler-margin-right" style="width:{right_pct}%;"></div>'
        f'<div class="mw-ruler-ticks">{"".join(ticks)}</div>'
        f'<button type="button" class="mw-margin-handle mw-margin-handle-left" '
        f'data-margin-side="left" style="left:{left_pct}%;" '
        f'title="Drag left margin ({m_left:.1f} mm)"></button>'
        f'<button type="button" class="mw-margin-handle mw-margin-handle-right" '
        f'data-margin-side="right" style="right:{right_pct}%;" '
        f'title="Drag right margin ({m_right:.1f} mm)"></button>'
        f'<span class="mw-ruler-unit-tag">{html.escape(spec["label"])} ({html.escape(unit)}) &bull; '
        f'L:{m_left:.1f}mm R:{m_right:.1f}mm</span>'
        "</div>"
        "</div>"
    )


def _render_header_footer_bar(
    template: str,
    *,
    region: str,
    page_num: int,
    total_pages: int,
    title: str,
    author: str,
    editable: bool,
    formatted_page_num: Optional[str] = None,
    page_num_format: str = "arabic",
    suppress_page_number: bool = False,
    has_custom_numbering: bool = False,
) -> str:
    """Render a live editable page header or footer honoring per-section numbering and title-page suppression."""
    clean_tpl = _sanitize_plain_field(template)
    clean_title = _sanitize_plain_field(title) or "Document"
    clean_author = _sanitize_plain_field(author)
    ce_attr = ' contenteditable="true"' if editable else ""

    if region == "header":
        if suppress_page_number:
            return (
                f'<header class="mw-page-header mw-page-header-suppressed" '
                f'data-region="header" data-page="{page_num}" data-suppressed="true">'
                '<div class="mw-header-editable"></div>'
                "</header>"
            )
        expanded = (
            DocxEngine.render_headers_footers(
                clean_tpl,
                page_num=page_num,
                total_pages=total_pages,
                title=clean_title,
                author=clean_author,
            )
            if clean_tpl
            else ""
        )
        return (
            f'<header class="mw-page-header" data-region="header" data-page="{page_num}">'
            f'<div class="mw-header-editable"{ce_attr} data-placeholder="Click to edit running header...">'
            f"{html.escape(expanded, quote=False)}</div>"
            "</header>"
        )

    # Footer: suppress page number completely on unnumbered title page or fmt="none"
    if suppress_page_number:
        return (
            f'<footer class="mw-page-footer mw-page-footer-suppressed" '
            f'data-region="footer" data-page="{page_num}" '
            f'data-page-label="" data-page-format="{html.escape(page_num_format, quote=True)}" '
            'data-suppressed="true">'
            '<div class="mw-footer-editable"></div>'
            "</footer>"
        )

    if has_custom_numbering:
        disp_num = formatted_page_num if formatted_page_num is not None else format_page_number(page_num, page_num_format)
        page_counter = disp_num
        if clean_tpl:
            has_page_tok = ("{PAGE}" in clean_tpl) or ("{NUMPAGES}" in clean_tpl)
            tpl_sub = clean_tpl.replace("{PAGE}", disp_num)
            expanded_ftr = DocxEngine.render_headers_footers(
                tpl_sub,
                page_num=page_num,
                total_pages=total_pages,
                title=clean_title,
                author=clean_author,
            )
            if has_page_tok:
                return (
                    f'<footer class="mw-page-footer" data-region="footer" data-page="{page_num}" '
                    f'data-page-label="{html.escape(page_counter, quote=True)}" '
                    f'data-page-format="{html.escape(page_num_format, quote=True)}">'
                    f'<div class="mw-footer-editable"{ce_attr}>{html.escape(expanded_ftr, quote=False)}</div>'
                    "</footer>"
                )
            return (
                f'<footer class="mw-page-footer" data-region="footer" data-page="{page_num}" '
                f'data-page-label="{html.escape(page_counter, quote=True)}" '
                f'data-page-format="{html.escape(page_num_format, quote=True)}">'
                f'<div class="mw-footer-editable"{ce_attr}>{html.escape(expanded_ftr, quote=False)}</div>'
                f'<span class="mw-page-number">{html.escape(page_counter, quote=False)}</span>'
                "</footer>"
            )
        return (
            f'<footer class="mw-page-footer" data-region="footer" data-page="{page_num}" '
            f'data-page-label="{html.escape(page_counter, quote=True)}" '
            f'data-page-format="{html.escape(page_num_format, quote=True)}">'
            f'<div class="mw-footer-editable"{ce_attr} data-placeholder="Click to edit running footer..."></div>'
            f'<span class="mw-page-number">{html.escape(page_counter, quote=False)}</span>'
            "</footer>"
        )

    # Default legacy numbering (`Page X of Y`)
    page_counter = f"Page {page_num} of {total_pages}"
    if clean_tpl:
        has_page_tok = ("{PAGE}" in clean_tpl) or ("{NUMPAGES}" in clean_tpl)
        expanded_ftr = DocxEngine.render_headers_footers(
            clean_tpl,
            page_num=page_num,
            total_pages=total_pages,
            title=clean_title,
            author=clean_author,
        )
        if has_page_tok:
            return (
                f'<footer class="mw-page-footer" data-region="footer" data-page="{page_num}" '
                f'data-page-label="{html.escape(page_counter, quote=True)}">'
                f'<div class="mw-footer-editable"{ce_attr}>{html.escape(expanded_ftr, quote=False)}</div>'
                "</footer>"
            )
        return (
            f'<footer class="mw-page-footer" data-region="footer" data-page="{page_num}" '
            f'data-page-label="{html.escape(page_counter, quote=True)}">'
            f'<div class="mw-footer-editable"{ce_attr}>{html.escape(expanded_ftr, quote=False)}</div>'
            f'<span class="mw-page-number">{html.escape(page_counter, quote=False)}</span>'
            "</footer>"
        )

    return (
        f'<footer class="mw-page-footer" data-region="footer" data-page="{page_num}" '
        f'data-page-label="{html.escape(page_counter, quote=True)}">'
        f'<div class="mw-footer-editable"{ce_attr} data-placeholder="Click to edit running footer..."></div>'
        f'<span class="mw-page-number">{html.escape(page_counter, quote=False)}</span>'
        "</footer>"
    )


_INTERACTIVE_CANVAS_JS = r"""
(function () {
  "use strict";
  var state = {
    marginsMm: { left: 25, right: 25 },
    resizedWidths: {},
    headerText: "",
    footerText: ""
  };

  function emitState(kind, detail) {
    window.__mwWordCanvasState = state;
    try {
      document.dispatchEvent(new CustomEvent("mw-word-canvas-change", { detail: { kind: kind, data: detail } }));
    } catch (e) {
      /* ignore headless DOM Event limitations */
    }
  }

  // 1. Live Header & Footer Cross-Page Synchronization
  function wireHeadersAndFooters() {
    var headers = document.querySelectorAll(".mw-header-editable");
    headers.forEach(function (el) {
      el.addEventListener("input", function () {
        var val = el.textContent || "";
        state.headerText = val;
        headers.forEach(function (other) {
          if (other !== el) {
            other.textContent = val;
          }
        });
        emitState("header", val);
      });
    });

    var footers = document.querySelectorAll(".mw-footer-editable");
    footers.forEach(function (el) {
      el.addEventListener("input", function () {
        var val = el.textContent || "";
        state.footerText = val;
        footers.forEach(function (other) {
          if (other !== el) {
            other.textContent = val;
          }
        });
        emitState("footer", val);
      });
    });
  }

  // 2. Drag-Resizable Figures & Tables with Live Width Sync
  function wireResizableBlocks() {
    var resizables = document.querySelectorAll(".mw-resizable");
    resizables.forEach(function (box, idx) {
      var handles = box.querySelectorAll(".mw-resize-handle");
      handles.forEach(function (handle) {
        handle.addEventListener("pointerdown", function (ev) {
          ev.preventDefault();
          var parent = box.parentElement;
          if (!parent) { return; }
          var parentRect = parent.getBoundingClientRect();
          var startX = ev.clientX;
          var startW = box.getBoundingClientRect().width;
          var parentW = Math.max(120, parentRect.width);
          box.classList.add("mw-resizing");

          function onMove(moveEv) {
            var dx = moveEv.clientX - startX;
            var pct = Math.round(Math.max(20, Math.min(100, ((startW + dx) / parentW) * 100)));
            box.style.width = pct + "%";
            box.setAttribute("data-width-pct", String(pct));
            var badge = box.querySelector(".mw-resize-badge");
            if (badge) { badge.textContent = pct + "%"; }
            state.resizedWidths[idx] = pct;
          }

          function onUp() {
            box.classList.remove("mw-resizing");
            window.removeEventListener("pointermove", onMove);
            window.removeEventListener("pointerup", onUp);
            emitState("resize", { index: idx, widthPct: state.resizedWidths[idx] || 100 });
          }

          window.addEventListener("pointermove", onMove);
          window.addEventListener("pointerup", onUp);
        });
      });
    });
  }

  // 3. Interactive Top Margin Ruler Guides
  function wireMarginRuler() {
    var ruler = document.getElementById("mwTopRuler");
    if (!ruler) { return; }
    var sheetWidthMm = parseFloat(ruler.getAttribute("data-sheet-width-mm") || "210");
    state.marginsMm.left = parseFloat(ruler.getAttribute("data-margin-left-mm") || "25");
    state.marginsMm.right = parseFloat(ruler.getAttribute("data-margin-right-mm") || "25");

    var handles = ruler.querySelectorAll(".mw-margin-handle");
    handles.forEach(function (handle) {
      handle.addEventListener("pointerdown", function (ev) {
        ev.preventDefault();
        var side = handle.getAttribute("data-margin-side");
        var rRect = ruler.getBoundingClientRect();
        if (rRect.width <= 0) { return; }

        function onMove(moveEv) {
          var rel = side === "left"
            ? (moveEv.clientX - rRect.left) / rRect.width
            : (rRect.right - moveEv.clientX) / rRect.width;
          var pct = Math.max(4, Math.min(38, rel * 100));
          var mm = Math.round(((pct / 100) * sheetWidthMm) * 10) / 10;
          if (side === "left") {
            state.marginsMm.left = mm;
            handle.style.left = pct.toFixed(2) + "%";
            var zoneL = ruler.querySelector(".mw-ruler-margin-left");
            if (zoneL) { zoneL.style.width = pct.toFixed(2) + "%"; }
            document.documentElement.style.setProperty("--mw-margin-left", mm + "mm");
          } else {
            state.marginsMm.right = mm;
            handle.style.right = pct.toFixed(2) + "%";
            var zoneR = ruler.querySelector(".mw-ruler-margin-right");
            if (zoneR) { zoneR.style.width = pct.toFixed(2) + "%"; }
            document.documentElement.style.setProperty("--mw-margin-right", mm + "mm");
          }
          var tag = ruler.querySelector(".mw-ruler-unit-tag");
          if (tag) {
            var paper = ruler.getAttribute("data-paper") || "A4";
            var unit = ruler.getAttribute("data-unit") || "cm";
            tag.textContent = paper + " (" + unit + ") \u2022 L:" + state.marginsMm.left + "mm R:" + state.marginsMm.right + "mm";
          }
        }

        function onUp() {
          window.removeEventListener("pointermove", onMove);
          window.removeEventListener("pointerup", onUp);
          emitState("margins", state.marginsMm);
        }

        window.addEventListener("pointermove", onMove);
        window.addEventListener("pointerup", onUp);
      });
    });
  }

  window.__mwWordCanvas = {
    getState: function () { return state; }
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
      wireHeadersAndFooters();
      wireResizableBlocks();
      wireMarginRuler();
    });
  } else {
    wireHeadersAndFooters();
    wireResizableBlocks();
    wireMarginRuler();
  }
})();
"""


def build_paginated_word_html(
    markdown_text: str,
    paper: str = "A4",
    margins_mm: Union[None, float, int, Sequence[float], Dict[str, float]] = (25.0, 25.0, 25.0, 25.0),
    header: str = "",
    footer: str = "",
    *,
    title: str = "Document",
    author: str = "",
    theme_name: str = "light",
    show_ruler: bool = True,
    editable: bool = True,
    words_per_page_portrait: int = 420,
    words_per_page_landscape: int = 520,
) -> str:
    """
    Generate a complete 100% offline HTML5/CSS3 paginated print-layout Word canvas.

    Features true A4 (`210mm x 297mm`) and US Letter (`8.5in x 11in`) sheets with
    drop-shadow page breaks, an interactive cm/in top margin ruler, live editable
    headers and footers with `Page X of Y` numbering, mid-document Portrait <->
    Landscape sheet dimension swaps, drag-resizable figures/tables, CriticMarkup
    redlines, strict XSS sanitization, and Light / Dark / Book Sepia desk framing.
    """
    analysis = analyze_paginated_document(
        markdown_text,
        paper=paper,
        margins_mm=margins_mm,
        words_per_page_portrait=words_per_page_portrait,
        words_per_page_landscape=words_per_page_landscape,
    )
    canon_paper = analysis["paper_size"]
    spec = PAPER_SPECS[canon_paper]
    m_top, m_right, m_bottom, m_left = analysis["margins_mm"]
    pal = _canvas_theme_palette(theme_name)
    pages = analysis["pages"]
    total_pages = analysis["page_count"]
    has_custom_numbering = bool(analysis.get("has_custom_numbering", False))
    safe_title = _sanitize_plain_field(title) or "Document"

    ruler_html = (
        _build_top_ruler_html(spec, (m_top, m_right, m_bottom, m_left), pages[0]["orientation"])
        if show_ruler
        else ""
    )

    page_fragments: List[str] = []
    ce_body = ' contenteditable="true"' if editable else ""

    for idx, pg in enumerate(pages):
        orient = pg["orientation"]
        page_num = pg["page_number"]
        pg_fmt = str(pg.get("page_number_format") or "arabic")
        pg_disp = str(pg.get("formatted_page_number") or "")
        pg_suppressed = bool(pg.get("suppress_page_number", False))
        is_land = orient == "landscape"
        orient_cls = "mw-page-landscape" if is_land else "mw-page-portrait"
        w_css = spec["css_landscape_w"] if is_land else spec["css_portrait_w"]
        h_css = spec["css_landscape_h"] if is_land else spec["css_portrait_h"]

        if idx > 0:
            if pg["is_section_start"]:
                if pg.get("section_reason") == "page_number":
                    gap_cls = "mw-section-break-landscape" if is_land else "mw-section-break-portrait"
                    fmt_names = {
                        "roman": "Roman (i, ii, ...)",
                        "Roman": "Upper Roman (I, II, ...)",
                        "arabic": "Arabic (1, 2, ...)",
                        "alph": "Lower Letter (a, b, ...)",
                        "Alph": "Upper Letter (A, B, ...)",
                        "none": "Unnumbered",
                    }
                    gap_lbl = f"Section Break: Page Numbering ({fmt_names.get(pg_fmt, pg_fmt)})"
                else:
                    gap_cls = "mw-section-break-landscape" if is_land else "mw-section-break-portrait"
                    gap_lbl = (
                        "Section Break: Landscape Page"
                        if is_land
                        else "Section Break: Portrait Page"
                    )
                page_fragments.append(
                    f'<div class="mw-page-break-gap {gap_cls}" data-section-orientation="{orient}">'
                    f"<span>&#9472;&#9472; {gap_lbl} &#9472;&#9472;</span></div>"
                )
            else:
                break_lbl = (
                    f"Page Break &bull; {pg_disp}"
                    if (has_custom_numbering and pg_disp)
                    else f"Page Break &bull; Page {page_num} of {total_pages}"
                )
                page_fragments.append(
                    f'<div class="mw-page-break-gap" data-break-before-page="{page_num}">'
                    f"<span>{break_lbl}</span></div>"
                )

        hdr_html = _render_header_footer_bar(
            header,
            region="header",
            page_num=page_num,
            total_pages=total_pages,
            title=safe_title,
            author=author,
            editable=editable,
            formatted_page_num=pg_disp,
            page_num_format=pg_fmt,
            suppress_page_number=pg_suppressed,
            has_custom_numbering=has_custom_numbering,
        )
        ftr_html = _render_header_footer_bar(
            footer,
            region="footer",
            page_num=page_num,
            total_pages=total_pages,
            title=safe_title,
            author=author,
            editable=editable,
            formatted_page_num=pg_disp,
            page_num_format=pg_fmt,
            suppress_page_number=pg_suppressed,
            has_custom_numbering=has_custom_numbering,
        )

        body_blocks = [_render_block_html(b, pal) for b in pg["blocks"]]
        body_inner = "\n".join(b for b in body_blocks if b) or '<p class="mw-empty-page-placeholder"></p>'
        orient_badge = "Landscape" if is_land else "Portrait"
        pill_num = ("Unnumbered" if pg_suppressed else pg_disp) if has_custom_numbering else f"{page_num}/{total_pages}"

        page_fragments.append(
            f'<section class="mw-page-sheet {spec["css_class"]} {orient_cls}" '
            f'data-paper="{html.escape(canon_paper, quote=True)}" '
            f'data-orientation="{orient}" '
            f'data-page-number="{page_num}" data-total-pages="{total_pages}" '
            f'data-page-format="{html.escape(pg_fmt, quote=True)}" '
            f'data-formatted-page="{html.escape(pg_disp, quote=True)}" '
            f'style="width:{w_css};min-height:{h_css};">'
            f'<div class="mw-margin-guide mw-margin-guide-left" aria-hidden="true"></div>'
            f'<div class="mw-margin-guide mw-margin-guide-right" aria-hidden="true"></div>'
            f'<div class="mw-sheet-meta-pill" aria-hidden="true">'
            f'{html.escape(canon_paper)} &bull; {orient_badge} &bull; {html.escape(pill_num)}</div>'
            f"{hdr_html}"
            f'<div class="mw-page-body" data-region="body" data-page="{page_num}"{ce_body}>'
            f"{body_inner}"
            "</div>"
            f"{ftr_html}"
            "</section>"
        )

    pages_html = "\n".join(page_fragments)
    script_tag = f"<script>\n{_INTERACTIVE_CANVAS_JS}\n</script>" if editable else ""

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="{pal['mode']}" data-paper="{html.escape(canon_paper, quote=True)}">
<head>
<meta charset="utf-8">
<title>{html.escape(safe_title, quote=False)} — Paginated Print Layout</title>
<style>
:root {{
    --mw-margin-top: {m_top}mm;
    --mw-margin-right: {m_right}mm;
    --mw-margin-bottom: {m_bottom}mm;
    --mw-margin-left: {m_left}mm;
    --mw-desk-bg: {pal['desk_bg']};
    --mw-paper-bg: {pal['paper_bg']};
    --mw-paper-fg: {pal['paper_fg']};
    --mw-paper-border: {pal['paper_border']};
    --mw-accent: {pal['accent']};
}}
@page {{
    size: {spec['page_css_portrait']};
    margin: {m_top}mm {m_right}mm {m_bottom}mm {m_left}mm;
}}
@page mwLandscapePage {{
    size: {spec['page_css_landscape']};
    margin: {m_top}mm {m_right}mm {m_bottom}mm {m_left}mm;
}}
* {{ box-sizing: border-box; }}
html, body {{
    margin: 0;
    padding: 0;
    background-color: {pal['desk_bg']};
    color: {pal['paper_fg']};
    font-family: "Calibri", "Aptos", "Segoe UI", Arial, sans-serif;
    -webkit-font-smoothing: antialiased;
}}
.mw-canvas-desk {{
    min-height: 100vh;
    padding: 0 24px 48px 24px;
    background-color: {pal['desk_bg']};
}}
.mw-ruler-bar {{
    position: sticky;
    top: 0;
    z-index: 20;
    background-color: {pal['ruler_bg']};
    border-bottom: 1px solid {pal['ruler_border']};
    padding: 6px 0;
    margin: 0 -24px 20px -24px;
    display: flex;
    justify-content: center;
    overflow-x: auto;
}}
.mw-top-ruler {{
    position: relative;
    height: 26px;
    background-color: {pal['ruler_bg']};
    border: 1px solid {pal['ruler_border']};
    border-radius: 3px;
    user-select: none;
    overflow: hidden;
}}
.mw-ruler-margin-left, .mw-ruler-margin-right {{
    position: absolute;
    top: 0;
    bottom: 0;
    background-color: {pal['ruler_margin_bg']};
    pointer-events: none;
}}
.mw-ruler-margin-left {{ left: 0; border-right: 1px dashed {pal['ruler_handle']}; }}
.mw-ruler-margin-right {{ right: 0; border-left: 1px dashed {pal['ruler_handle']}; }}
.mw-ruler-ticks {{
    position: absolute;
    inset: 0;
    pointer-events: none;
}}
.mw-ruler-tick {{
    position: absolute;
    bottom: 0;
    width: 1px;
    background-color: {pal['ruler_fg']};
    opacity: 0.65;
}}
.mw-ruler-tick-major {{ height: 11px; }}
.mw-ruler-tick-half {{ height: 6px; opacity: 0.45; }}
.mw-ruler-label {{
    position: absolute;
    top: -12px;
    left: 2px;
    font-size: 9px;
    color: {pal['ruler_fg']};
    font-family: "Consolas", monospace;
}}
.mw-margin-handle {{
    position: absolute;
    top: 2px;
    width: 10px;
    height: 20px;
    margin-left: -5px;
    background-color: {pal['ruler_handle']};
    border: none;
    border-radius: 2px;
    cursor: ew-resize;
    opacity: 0.85;
    padding: 0;
}}
.mw-margin-handle-right {{ margin-left: 0; margin-right: -5px; }}
.mw-margin-handle:hover {{ opacity: 1; }}
.mw-ruler-unit-tag {{
    position: absolute;
    right: 6px;
    top: 2px;
    font-size: 9px;
    font-weight: 600;
    color: {pal['ruler_fg']};
    background-color: {pal['ruler_bg']};
    padding: 0 4px;
    border-radius: 2px;
    pointer-events: none;
}}
.mw-sheet-stack {{
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 18px;
}}
.mw-page-sheet {{
    position: relative;
    background-color: {pal['paper_bg']};
    color: {pal['paper_fg']};
    border: 1px solid {pal['paper_border']};
    box-shadow: {pal['paper_shadow']};
    padding: var(--mw-margin-top) var(--mw-margin-right) var(--mw-margin-bottom) var(--mw-margin-left);
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    font-size: 11pt;
    line-height: 1.5;
    page-break-after: always;
    transition: width 0.15s ease;
}}
.mw-paper-a4.mw-page-portrait {{ width: 210mm; min-height: 297mm; }}
.mw-paper-a4.mw-page-landscape {{ width: 297mm; min-height: 210mm; page: mwLandscapePage; }}
.mw-paper-letter.mw-page-portrait {{ width: 8.5in; min-height: 11in; }}
.mw-paper-letter.mw-page-landscape {{ width: 11in; min-height: 8.5in; page: mwLandscapePage; }}
.mw-paper-legal.mw-page-portrait {{ width: 8.5in; min-height: 14in; }}
.mw-paper-legal.mw-page-landscape {{ width: 14in; min-height: 8.5in; page: mwLandscapePage; }}
.mw-margin-guide {{
    position: absolute;
    top: 0;
    bottom: 0;
    width: 0;
    border-left: 1px dotted {pal['paper_border']};
    opacity: 0.45;
    pointer-events: none;
}}
.mw-margin-guide-left {{ left: var(--mw-margin-left); }}
.mw-margin-guide-right {{ right: var(--mw-margin-right); }}
.mw-sheet-meta-pill {{
    position: absolute;
    top: 4mm;
    right: 6mm;
    font-size: 7.5pt;
    color: {pal['paper_muted']};
    opacity: 0.72;
    user-select: none;
    pointer-events: none;
}}
.mw-page-header {{
    border-bottom: 1px solid {pal['table_border']};
    padding-bottom: 4px;
    margin-bottom: 12px;
    min-height: 18px;
    font-size: 9pt;
    color: {pal['paper_muted']};
    text-align: right;
}}
.mw-page-footer {{
    border-top: 1px solid {pal['table_border']};
    padding-top: 6px;
    margin-top: 18px;
    min-height: 20px;
    font-size: 9pt;
    color: {pal['paper_muted']};
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
}}
.mw-header-editable, .mw-footer-editable {{
    outline: none;
    min-height: 14px;
    flex: 1;
}}
.mw-header-editable:empty::before, .mw-footer-editable:empty::before {{
    content: attr(data-placeholder);
    opacity: 0.45;
    font-style: italic;
}}
.mw-page-number {{
    font-weight: 600;
    white-space: nowrap;
}}
.mw-page-body {{
    flex: 1;
    outline: none;
}}
.mw-page-break-gap {{
    font-size: 8.5pt;
    font-weight: 600;
    color: {pal['ruler_fg']};
    letter-spacing: 0.04em;
    padding: 4px 14px;
    border-radius: 999px;
    background-color: {pal['ruler_bg']};
    border: 1px dashed {pal['ruler_border']};
}}
.mw-section-break-landscape {{
    background-color: {pal['land_bg']};
    color: {pal['land_fg']};
    border-color: {pal['land_border']};
}}
.mw-section-break-portrait {{
    background-color: {pal['port_bg']};
    color: {pal['port_fg']};
    border-color: {pal['port_border']};
}}
h1 {{ font-family: "Georgia", serif; font-size: 20pt; color: {pal['heading_h1']}; margin: 0 0 10px 0; }}
h2 {{ font-family: "Georgia", serif; font-size: 15pt; color: {pal['heading_h2']}; margin: 18px 0 8px 0; border-bottom: 1px solid {pal['table_border']}; padding-bottom: 3px; }}
h3 {{ font-family: "Georgia", serif; font-size: 12.5pt; color: {pal['heading_h3']}; margin: 14px 0 6px 0; }}
h4, h5, h6 {{ font-family: "Georgia", serif; color: {pal['heading_h2']}; margin: 12px 0 6px 0; }}
p {{ margin: 0 0 9pt 0; text-align: justify; }}
blockquote {{
    margin: 12px 0 12px 24px;
    padding: 4px 12px;
    border-left: 3px solid {pal['accent']};
    color: {pal['paper_muted']};
    font-style: italic;
}}
ul, ol {{ margin: 0 0 10pt 0; padding-left: 26px; }}
li {{ margin-bottom: 4pt; }}
code {{
    font-family: "Consolas", "Courier New", monospace;
    background-color: {pal['code_bg']};
    padding: 1px 4px;
    border-radius: 3px;
    font-size: 9.5pt;
}}
pre {{
    background-color: {pal['code_bg']};
    border: 1px solid {pal['table_border']};
    padding: 10px;
    border-radius: 4px;
    overflow-x: auto;
    font-family: "Consolas", "Courier New", monospace;
    font-size: 9pt;
}}
.mw-resizable {{
    position: relative;
    margin: 14px auto;
    max-width: 100%;
    min-width: 20%;
    border: 1px dashed transparent;
    border-radius: 4px;
    transition: border-color 0.12s ease;
}}
.mw-resizable:hover, .mw-resizable.mw-resizing {{
    border-color: {pal['accent']};
}}
.mw-resizable-figure {{
    text-align: center;
    padding: 6px;
}}
.mw-canvas-img {{
    max-width: 100%;
    height: auto;
    display: block;
    margin: 0 auto;
}}
.mw-figure-caption {{
    margin-top: 6px;
    font-size: 9.5pt;
    color: {pal['paper_muted']};
    font-style: italic;
}}
.mw-resize-handle {{
    position: absolute;
    background-color: {pal['accent']};
    border-radius: 2px;
    opacity: 0.75;
    z-index: 5;
}}
.mw-resize-handle-e {{
    top: 50%;
    right: -5px;
    width: 8px;
    height: 28px;
    margin-top: -14px;
    cursor: ew-resize;
}}
.mw-resize-handle-se {{
    right: -5px;
    bottom: -5px;
    width: 10px;
    height: 10px;
    cursor: nwse-resize;
}}
.mw-resize-badge {{
    position: absolute;
    top: 2px;
    right: 6px;
    font-size: 8pt;
    font-family: "Consolas", monospace;
    background-color: {pal['ruler_bg']};
    color: {pal['ruler_fg']};
    border: 1px solid {pal['ruler_border']};
    border-radius: 3px;
    padding: 0 4px;
    pointer-events: none;
}}
.mw-word-table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 9.5pt;
}}
.mw-word-table th, .mw-word-table td {{
    border: 1px solid {pal['table_border']};
    padding: 6px 8px;
    text-align: left;
}}
.mw-word-table th {{
    background-color: {pal['table_head_bg']};
    font-weight: 600;
}}
.mw-word-table tr:nth-child(even) td {{
    background-color: {pal['table_stripe_bg']};
}}
.mw-track-ins, ins.mw-ins {{
    background-color: {pal['ins_bg']};
    color: {pal['ins_fg']};
    text-decoration: underline;
    padding: 1px 3px;
    border-radius: 2px;
}}
.mw-track-del, del.mw-del {{
    background-color: {pal['del_bg']};
    color: {pal['del_fg']};
    text-decoration: line-through;
    padding: 1px 3px;
    border-radius: 2px;
}}
.mw-highlight {{
    background-color: #fef08a;
    color: #1e293b;
    padding: 1px 3px;
    border-radius: 2px;
}}
.mw-footnote-ref {{
    color: {pal['accent']};
    font-weight: 600;
}}
@media print {{
    .mw-ruler-bar, .mw-page-break-gap, .mw-sheet-meta-pill, .mw-resize-handle, .mw-resize-badge, .mw-margin-guide {{
        display: none !important;
    }}
    .mw-canvas-desk {{ padding: 0; background: #ffffff; }}
    .mw-page-sheet {{ box-shadow: none; border: none; margin: 0; }}
}}
</style>
</head>
<body>
<div class="mw-canvas-desk" data-theme="{pal['mode']}">
{ruler_html}
<div class="mw-sheet-stack" id="mwSheetStack">
{pages_html}
</div>
</div>
{script_tag}
</body>
</html>
"""


class PaginatedWordCanvas(QWidget):
    """
    Interactive Paginated Print-Layout Word Canvas widget.

    Mounts `QWebEngineView` when `can_use_webengine()` is True and degrades
    cleanly to a scrollable `QTextBrowser` / headless widget under offscreen
    QPA or headless CI environments without ever crashing.
    """

    markdown_edited = Signal(str)
    page_metrics_changed = Signal(dict)

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.setObjectName("PaginatedWordCanvas")

        self._markdown: str = ""
        self._paper: str = "A4"
        self._margins_mm: Tuple[float, float, float, float] = (25.0, 25.0, 25.0, 25.0)
        self._header: str = ""
        self._footer: str = ""
        self._title: str = "Document"
        self._author: str = ""
        self._theme_mode: str = "light"
        self._last_html: str = ""
        self._metrics: Dict[str, Any] = {
            "page_count": 1,
            "paper_size": "A4",
            "orientation_sections": [
                {"section_index": 0, "orientation": "portrait", "start_page": 1, "end_page": 1, "page_count": 1}
            ],
            "page_orientations": ["portrait"],
            "word_count": 0,
            "margins_mm": (25.0, 25.0, 25.0, 25.0),
        }
        self._uses_webengine: bool = False
        self._viewport: Any = None

        self._build_ui()
        self.apply_theme("light")
        self.set_markdown("")

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Compact print-layout telemetry strip
        self.info_bar = QFrame(self)
        self.info_bar.setObjectName("PaginatedCanvasInfoBar")
        bar_layout = QHBoxLayout(self.info_bar)
        bar_layout.setContentsMargins(10, 4, 10, 4)
        bar_layout.setSpacing(10)

        self.lbl_paper_info = QLabel("Paper: A4 (210x297mm) | Margins: 25/25/25/25mm", self.info_bar)
        self.lbl_page_metrics = QLabel("Pages: 1 | Words: 0 | Sections: Portrait", self.info_bar)
        self.lbl_backend_badge = QLabel("", self.info_bar)
        bar_layout.addWidget(self.lbl_paper_info)
        bar_layout.addStretch(1)
        bar_layout.addWidget(self.lbl_page_metrics)
        bar_layout.addWidget(self.lbl_backend_badge)
        layout.addWidget(self.info_bar)

        # Viewport: QWebEngineView only when can_use_webengine() is True; QTextBrowser otherwise
        if QT_AVAILABLE and can_use_webengine() and QWebEngineView is not None:
            try:
                self._viewport = QWebEngineView(self)
                self._uses_webengine = True
            except Exception as exc:
                log_suppressed(
                    _logger,
                    "PaginatedWordCanvas QWebEngineView init failed; falling back to QTextBrowser",
                    exc,
                )
                self._viewport = QTextBrowser(self)
                self._uses_webengine = False
        else:
            self._viewport = QTextBrowser(self)
            self._uses_webengine = False

        if hasattr(self._viewport, "setOpenExternalLinks"):
            self._viewport.setOpenExternalLinks(False)
        self._viewport.setObjectName("PaginatedCanvasViewport")
        layout.addWidget(self._viewport, 1)

        self.lbl_backend_badge.setText(
            "WebEngine Print Canvas" if self._uses_webengine else "Rich Paper Canvas"
        )

    def is_using_webengine(self) -> bool:
        """Return True if the active viewport is a live Chromium `QWebEngineView`."""
        return bool(self._uses_webengine)

    def get_markdown(self) -> str:
        """Return the current Markdown source displayed by the canvas."""
        return self._markdown

    def get_html(self) -> str:
        """Return the most recently generated full paginated print-layout HTML."""
        return self._last_html

    def get_page_metrics(self) -> Dict[str, Any]:
        """Return a defensive copy of the active page & section metrics dictionary."""
        out = dict(self._metrics)
        out["orientation_sections"] = [dict(s) for s in self._metrics.get("orientation_sections", [])]
        out["page_orientations"] = list(self._metrics.get("page_orientations", []))
        return out

    def set_markdown(
        self,
        md: str,
        paper: str = "A4",
        margins_mm: Tuple[float, float, float, float] = (25, 25, 25, 25),
        header: str = "",
        footer: str = "",
        *,
        title: Optional[str] = None,
        author: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Render Markdown onto paginated sheets, update telemetry, and emit `page_metrics_changed`."""
        self._markdown = str(md or "")
        self._paper = normalize_paper_size(paper)
        self._margins_mm = normalize_margins_mm(margins_mm)
        self._header = str(header or "")
        self._footer = str(footer or "")
        if title is not None:
            self._title = str(title)
        if author is not None:
            self._author = str(author)

        analysis = analyze_paginated_document(
            self._markdown,
            paper=self._paper,
            margins_mm=self._margins_mm,
        )
        self._metrics = {
            "page_count": analysis["page_count"],
            "paper_size": analysis["paper_size"],
            "orientation_sections": analysis["orientation_sections"],
            "page_orientations": analysis["page_orientations"],
            "page_numbers_formatted": analysis["page_numbers_formatted"],
            "has_custom_numbering": analysis["has_custom_numbering"],
            "word_count": analysis["word_count"],
            "margins_mm": analysis["margins_mm"],
        }

        self._last_html = build_paginated_word_html(
            self._markdown,
            paper=self._paper,
            margins_mm=self._margins_mm,
            header=self._header,
            footer=self._footer,
            title=self._title,
            author=self._author,
            theme_name=self._theme_mode,
        )

        self._render_to_viewport(self._last_html)
        self._refresh_info_bar()

        metrics_copy = self.get_page_metrics()
        self.page_metrics_changed.emit(metrics_copy)
        return metrics_copy

    def notify_markdown_edited(self, new_md: str) -> None:
        """Apply an interactive edit originating from the canvas and emit `markdown_edited`."""
        updated = str(new_md or "")
        self.set_markdown(
            updated,
            paper=self._paper,
            margins_mm=self._margins_mm,
            header=self._header,
            footer=self._footer,
        )
        self.markdown_edited.emit(updated)

    def _render_to_viewport(self, full_html: str) -> None:
        if self._viewport is None:
            return
        try:
            if self._uses_webengine and hasattr(self._viewport, "setHtml"):
                self._viewport.setHtml(full_html)
            elif hasattr(self._viewport, "setHtml"):
                # Strip <script> blocks for QTextBrowser to prevent any Qt RichText warnings
                browser_html = re.sub(r"<script\b[^>]*>.*?</script>", "", full_html, flags=re.DOTALL | re.IGNORECASE)
                self._viewport.setHtml(browser_html)
        except Exception as exc:
            log_suppressed(_logger, "PaginatedWordCanvas viewport setHtml failed", exc)

    def _refresh_info_bar(self) -> None:
        mt, mr, mb, ml = self._margins_mm
        spec = PAPER_SPECS[self._paper]
        dim_lbl = f"{spec['css_portrait_w']} x {spec['css_portrait_h']}"
        self.lbl_paper_info.setText(
            f"Paper: {self._paper} ({dim_lbl}) | Margins: {mt:g}/{mr:g}/{mb:g}/{ml:g} mm"
        )
        sec_labels = " -> ".join(
            s["orientation"].capitalize() for s in self._metrics.get("orientation_sections", [])
        ) or "Portrait"
        self.lbl_page_metrics.setText(
            f"Pages: {self._metrics['page_count']} | Words: {self._metrics['word_count']:,} | Flow: {sec_labels}"
        )

    def apply_theme(self, theme_name: Union[str, bool]) -> str:
        """Apply Light, Dark, or Book Sepia desk & chrome theme while keeping sheets crisp."""
        if isinstance(theme_name, bool):
            self._theme_mode = normalize_theme_mode(mode=None, dark=theme_name)
        else:
            self._theme_mode = normalize_theme_mode(
                mode=str(theme_name or "light"),
                dark=(str(theme_name or "").strip().lower() == "dark"),
            )
        is_dark = self._theme_mode == "dark"
        t = get_theme_tokens(is_dark, mode=self._theme_mode)
        pal = _canvas_theme_palette(self._theme_mode)

        self.info_bar.setStyleSheet(
            f"QFrame#PaginatedCanvasInfoBar {{ background-color: {t['surface']}; "
            f"border-bottom: 1px solid {t['divider']}; }}"
            f"QFrame#PaginatedCanvasInfoBar QLabel {{ color: {t['text_muted']}; "
            f"font-size: 11px; background: transparent; }}"
        )
        self.lbl_backend_badge.setStyleSheet(
            f"color: {t['accent_hover'] if is_dark else t['accent']}; "
            f"background-color: {t['accent_subtle']}; padding: 1px 7px; "
            f"border-radius: 4px; font-size: 10px; font-weight: 600;"
        )
        if self._viewport is not None and hasattr(self._viewport, "setStyleSheet"):
            self._viewport.setStyleSheet(
                f"background-color: {pal['desk_bg']}; border: none;"
            )

        # Re-render HTML with updated desk/paper framing
        self._last_html = build_paginated_word_html(
            self._markdown,
            paper=self._paper,
            margins_mm=self._margins_mm,
            header=self._header,
            footer=self._footer,
            title=self._title,
            author=self._author,
            theme_name=self._theme_mode,
        )
        self._render_to_viewport(self._last_html)
        return self._theme_mode

    def shutdown(self) -> None:
        """Cleanly detach viewport state before widget destruction."""
        self._viewport = None


__all__ = [
    "PAPER_SPECS",
    "MARGIN_PRESETS_MM",
    "int_to_roman",
    "int_to_alph",
    "format_page_number",
    "normalize_paper_size",
    "normalize_margins_mm",
    "analyze_paginated_document",
    "build_paginated_word_html",
    "PaginatedWordCanvas",
]
