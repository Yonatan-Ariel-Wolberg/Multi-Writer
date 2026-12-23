r"""
Multi-Writer — PressForge & Typeset Studio: Zero-TeX Pure-Python PDF 1.4 Engine
==============================================================================
Module:       multi_writer.core.native_pdf_fallback
Layer:        Core — PressForge / Typeset Studio (Zero-TeX PDF Fallback)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (dataclasses, datetime, os, re, typing, zlib);
              multi_writer.core.{logging_utils,recovery}

Purpose:
    Generates 100% standards-compliant `%PDF-1.4` multi-page documents directly
    from Markdown completely offline with zero external TeX engines or office
    suites required:
      - Multi-page pagination with widow/orphan heading guards and proportional
        Helvetica/Courier line wrapping.
      - Structured typography: H1..H4 headings, paragraphs, lists, blockquotes,
        fenced code blocks, horizontal rules, and TabulaPress-style Booktabs
        tables (`\toprule` 1.2 pt, `\midrule` 0.6 pt, `\bottomrule` 1.2 pt,
        with automatic header repetition across page breaks).
      - Academic Roman (`i, ii, ...`) frontmatter vs Arabic (`1, 2, ...`)
        mainmatter pagination emitted both in footers and structurally in PDF
        `/PageLabels`.
      - Clickable hierarchical PDF `/Outlines` bookmark tree (`/Dest [page /XYZ]`).

Security & Rootless Invariants:
    - Strictly offline, rootless, pure-stdlib: zero external executables, zero
      network calls, zero dynamic code evaluation, and atomic SafeLedger writes.
    - Every emitted PDF begins with `%PDF-1.4` plus the ISO 32000 binary marker
      and terminates with exact 20-byte `xref` offsets, `trailer`, `startxref`,
      and `%%EOF`.
    - All control characters are stripped prior to WinAnsi/UTF-16BE string
      encoding to prevent PDF syntax injection.

Key Exports:
    - `PAGE_SIZES`
    - `markdown_to_native_pdf_bytes`
    - `write_native_pdf`
"""

from __future__ import annotations

import datetime
import os
import re
import zlib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from .logging_utils import get_logger
from .recovery import atomic_write_bytes

_logger = get_logger("core.native_pdf_fallback")

PAGE_SIZES: Dict[str, Tuple[float, float]] = {
    "a4": (595.28, 841.89),
    "letter": (612.0, 792.0),
}

_FRONTMATTER_HEADINGS = frozenset({
    "abstract",
    "declaration",
    "dedication",
    "acknowledgements",
    "acknowledgments",
    "preface",
    "foreword",
    "table of contents",
    "contents",
    "list of figures",
    "list of tables",
    "list of abbreviations",
    "abbreviations",
    "nomenclature",
    "glossary",
    "executive summary",
})

# Standard Type1 Helvetica character width factors (fraction of font size)
_NARROW_CHARS = set("ijltIfr.,:;'!|()[]` ")
_WIDE_CHARS = set("mwMWQGDO@#%&")


def _to_roman(num: int) -> str:
    """Convert a positive integer (1..3999) into lowercase Roman numerals (`i, ii, ...`)."""
    n = max(1, min(3999, int(num)))
    table = (
        (1000, "m"), (900, "cm"), (500, "d"), (400, "cd"),
        (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
        (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"),
    )
    parts: List[str] = []
    for val, sym in table:
        while n >= val:
            parts.append(sym)
            n -= val
    return "".join(parts)


def _approx_text_width(text: str, font_size: float, *, monospace: bool = False) -> float:
    if monospace:
        return len(text) * font_size * 0.60
    total = 0.0
    for ch in text:
        if ch in _NARROW_CHARS:
            total += 0.30
        elif ch in _WIDE_CHARS:
            total += 0.78
        elif ch.isupper():
            total += 0.64
        else:
            total += 0.52
    return total * font_size


def _sanitize_winansi(text: str) -> str:
    """Transliterate common academic typography characters safely into WinAnsi/Latin-1."""
    replacements = {
        "\u2014": "--",   # em-dash
        "\u2013": "-",    # en-dash
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "-",    # bullet
        "\u2026": "...",  # ellipsis
        "\u00a0": " ",    # nbsp
        "\u2212": "-",    # minus
        "\u00d7": "x",    # multiply
        "\u2264": "<=",
        "\u2265": ">=",
        "\u00b1": "+/-",
        "\u2192": "->",
        "\u2190": "<-",
    }
    out = str(text or "")
    for src, dst in replacements.items():
        if src in out:
            out = out.replace(src, dst)
    out = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", out)
    # Encode as cp1252 with '?' replacement for out-of-range glyphs in standard Type1 fonts
    return out.encode("cp1252", errors="replace").decode("cp1252")


def _pdf_escape_str(text: str) -> bytes:
    """Format a PDF literal string `(...)` with proper WinAnsi encoding and escaping."""
    raw = _sanitize_winansi(text).encode("cp1252", errors="replace")
    out = bytearray(b"(")
    for b in raw:
        # Escape PDF literal string delimiters and emit 3-digit octal for non-ASCII WinAnsi bytes.
        if b in (ord("\\"), ord("("), ord(")")):
            out.append(ord("\\"))
            out.append(b)
        elif b < 32 or b > 126:
            out.extend(f"\\{b:03o}".encode("ascii"))
        else:
            out.append(b)
    out.append(ord(")"))
    return bytes(out)


def _pdf_unicode_str(text: str) -> bytes:
    """Format a PDF string for `/Info` and `/Outlines` (ASCII literal or UTF-16BE hex string)."""
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(text or ""))
    try:
        clean.encode("ascii")
        return _pdf_escape_str(clean)
    except UnicodeEncodeError:
        # ISO 32000-1 §7.9.2.2: Unicode text strings begin with UTF-16BE BOM (FE FF).
        utf16 = b"\xfe\xff" + clean.encode("utf-16-be")
        return b"<" + utf16.hex().upper().encode("ascii") + b">"


def _strip_inline_md(text: str) -> str:
    s = str(text or "")
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"__([^_]+)__", r"\1", s)
    s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"\1", s)
    return s.strip()


def _wrap_pdf_lines(text: str, max_width: float, font_size: float, *, monospace: bool = False) -> List[str]:
    clean = _sanitize_winansi(text)
    if not clean:
        return [""]
    words = clean.split(" ") if not monospace else [clean]
    if monospace:
        max_chars = max(12, int(max_width / (font_size * 0.60)))
        return [clean[i : i + max_chars] for i in range(0, len(clean), max_chars)] or [""]

    lines: List[str] = []
    cur = ""
    for word in words:
        cand = f"{cur} {word}".strip() if cur else word
        if _approx_text_width(cand, font_size) <= max_width:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            if _approx_text_width(word, font_size) > max_width:
                # Hard-split overly long unbroken token
                piece = ""
                for ch in word:
                    if _approx_text_width(piece + ch, font_size) > max_width and piece:
                        lines.append(piece)
                        piece = ch
                    else:
                        piece += ch
                cur = piece
            else:
                cur = word
    if cur:
        lines.append(cur)
    return lines or [""]


# ---------------------------------------------------------------------------
# Markdown Block Parser
# ---------------------------------------------------------------------------


@dataclass
class _PdfBlock:
    kind: str  # heading | paragraph | list_item | code | blockquote | table | rule | section_mode | pagebreak
    text: str = ""
    level: int = 0
    rows: List[List[str]] = field(default_factory=list)
    mode: str = ""  # "roman" | "arabic"


_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")


def _split_pipe_row(line: str) -> List[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [_strip_inline_md(cell.strip()) for cell in s.split("|")]


def _parse_markdown_blocks(md: str) -> List[_PdfBlock]:
    lines = str(md or "").replace("\r\n", "\n").replace("\r", "\n").splitlines()
    blocks: List[_PdfBlock] = []
    i = 0
    n = len(lines)

    while i < n:
        raw = lines[i]
        stripped = raw.strip()
        if not stripped:
            i += 1
            continue

        low = stripped.lower()
        # Explicit section numbering / pagination markers
        if low in ("<!-- frontmatter -->", "\\frontmatter", "<!-- page-numbering: roman -->"):
            blocks.append(_PdfBlock(kind="section_mode", mode="roman"))
            i += 1
            continue
        if low in ("<!-- mainmatter -->", "\\mainmatter", "<!-- page-numbering: arabic -->"):
            blocks.append(_PdfBlock(kind="section_mode", mode="arabic"))
            i += 1
            continue
        if low in ("<!-- pagebreak -->", "\\newpage", "\\clearpage"):
            blocks.append(_PdfBlock(kind="pagebreak"))
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            code_lines: List[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            blocks.append(_PdfBlock(kind="code", text="\n".join(code_lines)))
            continue

        # Headings (# .. ####)
        m_h = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if m_h:
            lvl = len(m_h.group(1))
            blocks.append(_PdfBlock(kind="heading", level=lvl, text=_strip_inline_md(m_h.group(2))))
            i += 1
            continue

        # Horizontal rule
        if re.fullmatch(r"(?:-{3,}|\*{3,}|_{3,})", stripped):
            blocks.append(_PdfBlock(kind="rule"))
            i += 1
            continue

        # Markdown Pipe Table
        if "|" in stripped and (i + 1 < n) and _TABLE_SEP_RE.match(lines[i + 1]):
            header = _split_pipe_row(stripped)
            rows = [header]
            i += 2
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append(_split_pipe_row(lines[i]))
                i += 1
            col_n = max(len(r) for r in rows)
            norm_rows = [r + [""] * (col_n - len(r)) for r in rows]
            blocks.append(_PdfBlock(kind="table", rows=norm_rows))
            continue

        # Blockquote
        if stripped.startswith(">"):
            q_lines: List[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(lines[i].strip().lstrip(">").strip())
                i += 1
            blocks.append(_PdfBlock(kind="blockquote", text=_strip_inline_md(" ".join(q_lines))))
            continue

        # Bullet / numbered list item
        m_li = re.match(r"^(\s*)(?:[-*+]|(\d+[.)]))\s+(.+)$", raw)
        if m_li:
            prefix = m_li.group(2) if m_li.group(2) else "-"
            blocks.append(_PdfBlock(kind="list_item", text=f"{prefix} {_strip_inline_md(m_li.group(3))}"))
            i += 1
            continue

        # Paragraph (accumulate consecutive plain lines)
        p_lines = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt.startswith(("#", "```", ">", "<!--", "\\frontmatter", "\\mainmatter", "\\newpage", "\\clearpage"))
                or re.match(r"^(?:[-*+]|\d+[.)])\s+", nxt)
                or re.fullmatch(r"(?:-{3,}|\*{3,}|_{3,})", nxt)
                or ("|" in nxt and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1]))
            ):
                break
            p_lines.append(nxt)
            i += 1
        blocks.append(_PdfBlock(kind="paragraph", text=_strip_inline_md(" ".join(p_lines))))

    return blocks


# ---------------------------------------------------------------------------
# PDF Page & Outline Builder
# ---------------------------------------------------------------------------


@dataclass
class _HeadingAnchor:
    title: str
    level: int
    page_index: int
    y_pt: float


@dataclass
class _PdfPage:
    section_mode: str  # "roman" | "arabic"
    section_page_num: int
    ops: List[bytes] = field(default_factory=list)


class _NativePdfComposer:
    """Multi-page PDF 1.4 layout engine with Booktabs tables, Roman/Arabic paging, and Outlines."""

    def __init__(
        self,
        title: str,
        author: str,
        *,
        page_w: float,
        page_h: float,
        initial_mode: str = "arabic",
    ) -> None:
        self.title = title or "Untitled Document"
        self.author = author or ""
        self.page_w = page_w
        self.page_h = page_h
        self.margin_l = 64.0
        self.margin_r = 64.0
        self.margin_t = 68.0
        self.margin_b = 64.0
        self.content_w = page_w - self.margin_l - self.margin_r

        self.pages: List[_PdfPage] = []
        self.headings: List[_HeadingAnchor] = []
        self._current_mode: str = initial_mode
        self._mode_counters: Dict[str, int] = {"roman": 0, "arabic": 0}
        # PDF user space has its origin at bottom-left, so the vertical cursor
        # starts near the top margin and decrements downward toward margin_b.
        self._y: float = page_h - self.margin_t
        self._new_page(mode=initial_mode)

    def _new_page(self, *, mode: Optional[str] = None) -> None:
        if mode is not None:
            self._current_mode = mode
        self._mode_counters[self._current_mode] += 1
        p = _PdfPage(
            section_mode=self._current_mode,
            section_page_num=self._mode_counters[self._current_mode],
        )
        self.pages.append(p)
        self._y = self.page_h - self.margin_t

    def _cur_ops(self) -> List[bytes]:
        return self.pages[-1].ops

    def _ensure_space(self, needed_pt: float) -> None:
        if self._y - needed_pt < self.margin_b:
            self._new_page()

    def _draw_text(
        self,
        x: float,
        y: float,
        text: str,
        *,
        font: str = "F1",
        size: float = 10.5,
        gray: float = 0.08,
    ) -> None:
        cmd = (
            f"BT /{font} {size:.2f} Tf {gray:.2f} g "
            f"1 0 0 1 {x:.2f} {y:.2f} Tm "
        ).encode("ascii") + _pdf_escape_str(text) + b" Tj ET"
        self._cur_ops().append(cmd)

    def _draw_line(
        self, x1: float, y1: float, x2: float, y2: float, *, width: float = 0.6, gray: float = 0.15
    ) -> None:
        cmd = (
            f"q {width:.2f} w {gray:.2f} G {x1:.2f} {y1:.2f} m "
            f"{x2:.2f} {y2:.2f} l S Q"
        ).encode("ascii")
        self._cur_ops().append(cmd)

    def _draw_rect(
        self, x: float, y: float, w: float, h: float, *, fill_gray: float = 0.95, stroke_gray: Optional[float] = None
    ) -> None:
        if stroke_gray is not None:
            cmd = (
                f"q {fill_gray:.2f} g {stroke_gray:.2f} G 0.50 w "
                f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re B Q"
            ).encode("ascii")
        else:
            cmd = (
                f"q {fill_gray:.2f} g {x:.2f} {y:.2f} {w:.2f} {h:.2f} re f Q"
            ).encode("ascii")
        self._cur_ops().append(cmd)

    def add_title_banner(self) -> None:
        t_lines = _wrap_pdf_lines(self.title, self.content_w, 20.0)
        for ln in t_lines:
            self._ensure_space(28.0)
            self._draw_text(self.margin_l, self._y, ln, font="F2", size=20.0, gray=0.05)
            self._y -= 25.0
        if self.author:
            self._ensure_space(18.0)
            self._draw_text(self.margin_l, self._y, self.author, font="F3", size=11.5, gray=0.30)
            self._y -= 18.0
        self._draw_line(self.margin_l, self._y, self.page_w - self.margin_r, self._y, width=1.0, gray=0.25)
        self._y -= 18.0

    def switch_section_mode(self, mode: str) -> None:
        if mode not in ("roman", "arabic"):
            return
        # If current page already has content, start a fresh page in the new numbering mode;
        # otherwise update the empty current page in place!
        if self.pages[-1].ops:
            self._new_page(mode=mode)
        else:
            old_mode = self.pages[-1].section_mode
            if old_mode != mode:
                self._mode_counters[old_mode] = max(0, self._mode_counters[old_mode] - 1)
                self._current_mode = mode
                self._mode_counters[mode] += 1
                self.pages[-1].section_mode = mode
                self.pages[-1].section_page_num = self._mode_counters[mode]

    def add_heading(self, level: int, text: str) -> None:
        sizes = {1: 16.0, 2: 13.5, 3: 11.8, 4: 10.8}
        size = sizes.get(level, 10.8)
        lead = size * 1.32
        lines = _wrap_pdf_lines(text, self.content_w, size)
        # Widow/orphan guard: keep heading together with at least 2 body lines below it
        self._ensure_space(10.0 + len(lines) * lead + 32.0)
        self._y -= 8.0 if level > 1 else 12.0
        anchor_y = min(self.page_h - 20.0, self._y + size)
        self.headings.append(
            _HeadingAnchor(
                title=text,
                level=max(1, min(4, level)),
                page_index=len(self.pages) - 1,
                y_pt=anchor_y,
            )
        )
        for ln in lines:
            self._draw_text(self.margin_l, self._y, ln, font="F2", size=size, gray=0.06)
            self._y -= lead
        if level == 1:
            self._draw_line(self.margin_l, self._y + 4.0, self.page_w - self.margin_r, self._y + 4.0, width=0.5, gray=0.65)
            self._y -= 6.0
        else:
            self._y -= 4.0

    def add_paragraph(self, text: str) -> None:
        size = 10.5
        lead = 14.5
        lines = _wrap_pdf_lines(text, self.content_w, size)
        for ln in lines:
            self._ensure_space(lead)
            self._draw_text(self.margin_l, self._y, ln, font="F1", size=size, gray=0.10)
            self._y -= lead
        self._y -= 6.0

    def add_list_item(self, text: str) -> None:
        size = 10.5
        lead = 14.2
        indent = 16.0
        lines = _wrap_pdf_lines(text, self.content_w - indent, size)
        for idx, ln in enumerate(lines):
            self._ensure_space(lead)
            x = self.margin_l + (8.0 if idx == 0 else indent)
            self._draw_text(x, self._y, ln, font="F1", size=size, gray=0.10)
            self._y -= lead
        self._y -= 3.0

    def add_blockquote(self, text: str) -> None:
        size = 10.0
        lead = 14.0
        indent = 18.0
        lines = _wrap_pdf_lines(text, self.content_w - indent - 6.0, size)
        self._ensure_space(len(lines) * lead + 8.0)
        y_top = self._y + 10.0
        for ln in lines:
            self._ensure_space(lead)
            self._draw_text(self.margin_l + indent, self._y, ln, font="F3", size=size, gray=0.25)
            self._y -= lead
        self._draw_line(self.margin_l + 6.0, y_top, self.margin_l + 6.0, self._y + 6.0, width=2.0, gray=0.45)
        self._y -= 6.0

    def add_code_block(self, code: str) -> None:
        size = 8.8
        lead = 11.8
        raw_lines = code.splitlines() or [""]
        wrapped: List[str] = []
        for rl in raw_lines:
            wrapped.extend(_wrap_pdf_lines(rl, self.content_w - 16.0, size, monospace=True))
        block_h = len(wrapped) * lead + 12.0
        if block_h < (self.page_h - self.margin_t - self.margin_b):
            self._ensure_space(block_h + 6.0)
            self._draw_rect(
                self.margin_l,
                self._y - block_h + 10.0,
                self.content_w,
                block_h,
                fill_gray=0.95,
                stroke_gray=0.82,
            )
            self._y -= 4.0
            for ln in wrapped:
                self._draw_text(self.margin_l + 8.0, self._y, ln, font="F4", size=size, gray=0.12)
                self._y -= lead
            self._y -= 10.0
        else:
            for ln in wrapped:
                self._ensure_space(lead)
                self._draw_text(self.margin_l + 8.0, self._y, ln, font="F4", size=size, gray=0.12)
                self._y -= lead
            self._y -= 8.0

    def add_booktabs_table(self, rows: List[List[str]]) -> None:
        """
        Render an authentic publication Booktabs-style table:
          - Heavy toprule (1.20 pt)
          - Bold header row
          - Medium midrule (0.60 pt)
          - Unboxed data rows (zero vertical gridlines)
          - Heavy bottomrule (1.20 pt)
          - Automatic header repeat across page breaks
        """
        if not rows:
            return
        col_n = max(1, max(len(r) for r in rows))
        col_w = self.content_w / col_n
        cell_pad = 5.0
        font_size = 9.5 if col_n <= 5 else 8.5
        lead = font_size * 1.30
        x_left = self.margin_l
        x_right = self.page_w - self.margin_r

        def _row_lines(row: List[str]) -> Tuple[List[List[str]], float]:
            wrapped_cols = [
                _wrap_pdf_lines(row[c] if c < len(row) else "", max(24.0, col_w - 2 * cell_pad), font_size)
                for c in range(col_n)
            ]
            max_ln = max(len(wc) for wc in wrapped_cols)
            return wrapped_cols, max_ln * lead + 6.0

        header_row = rows[0]
        header_wrapped, header_h = _row_lines(header_row)

        def _emit_table_header() -> None:
            # Booktabs \toprule (1.20 pt)
            self._draw_line(x_left, self._y + 4.0, x_right, self._y + 4.0, width=1.20, gray=0.05)
            self._y -= 8.0
            row_top = self._y
            for c_idx, cell_lines in enumerate(header_wrapped):
                cx = x_left + c_idx * col_w + cell_pad
                cy = row_top
                for ln in cell_lines:
                    self._draw_text(cx, cy, ln, font="F2", size=font_size, gray=0.05)
                    cy -= lead
            self._y = row_top - (header_h - 4.0)
            # Booktabs \midrule (0.60 pt)
            self._draw_line(x_left, self._y + 2.0, x_right, self._y + 2.0, width=0.60, gray=0.10)
            self._y -= 9.0

        self._ensure_space(header_h + 36.0)
        self._y -= 4.0
        _emit_table_header()

        for data_row in rows[1:]:
            wrapped_cols, row_h = _row_lines(data_row)
            if self._y - row_h - 10.0 < self.margin_b:
                # Close page fragment with bottomrule and continue cleanly on next page
                self._draw_line(x_left, self._y + 4.0, x_right, self._y + 4.0, width=1.20, gray=0.05)
                self._new_page()
                _emit_table_header()

            row_top = self._y
            for c_idx, cell_lines in enumerate(wrapped_cols):
                cx = x_left + c_idx * col_w + cell_pad
                cy = row_top
                for ln in cell_lines:
                    self._draw_text(cx, cy, ln, font="F1", size=font_size, gray=0.10)
                    cy -= lead
            self._y = row_top - row_h

        # Booktabs \bottomrule (1.20 pt)
        self._draw_line(x_left, self._y + 5.0, x_right, self._y + 5.0, width=1.20, gray=0.05)
        self._y -= 12.0

    def finalize_headers_and_footers(self) -> None:
        for idx, page in enumerate(self.pages):
            # Subtle running header on pages after page 0
            if idx > 0:
                hdr_y = self.page_h - 38.0
                short_title = self.title[:72] + ("..." if len(self.title) > 72 else "")
                hdr_cmd = (
                    f"BT /F3 8.50 Tf 0.45 g 1 0 0 1 {self.margin_l:.2f} {hdr_y:.2f} Tm "
                ).encode("ascii") + _pdf_escape_str(short_title) + b" Tj ET"
                rule_cmd = (
                    f"q 0.35 w 0.78 G {self.margin_l:.2f} {hdr_y - 5.0:.2f} m "
                    f"{self.page_w - self.margin_r:.2f} {hdr_y - 5.0:.2f} l S Q"
                ).encode("ascii")
                page.ops.insert(0, rule_cmd)
                page.ops.insert(0, hdr_cmd)

            # Footer page number (Roman `i, ii, ...` vs Arabic `1, 2, ...`)
            label = (
                _to_roman(page.section_page_num)
                if page.section_mode == "roman"
                else str(page.section_page_num)
            )
            lbl_w = _approx_text_width(label, 9.5)
            fx = (self.page_w - lbl_w) / 2.0
            fy = 34.0
            ftr_cmd = (
                f"BT /F1 9.50 Tf 0.30 g 1 0 0 1 {fx:.2f} {fy:.2f} Tm "
            ).encode("ascii") + _pdf_escape_str(label) + b" Tj ET"
            page.ops.append(ftr_cmd)

    def build_pdf_bytes(self, *, compress: bool = False) -> bytes:
        self.finalize_headers_and_footers()

        objects: Dict[int, bytes] = {}
        next_id = 1

        def alloc() -> int:
            nonlocal next_id
            oid = next_id
            next_id += 1
            return oid

        catalog_id = alloc()
        pages_id = alloc()
        f1_id = alloc()  # Helvetica
        f2_id = alloc()  # Helvetica-Bold
        f3_id = alloc()  # Helvetica-Oblique
        f4_id = alloc()  # Courier
        info_id = alloc()

        objects[f1_id] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
        objects[f2_id] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
        objects[f3_id] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Oblique /Encoding /WinAnsiEncoding >>"
        objects[f4_id] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"

        page_ids: List[int] = []
        for page in self.pages:
            content_id = alloc()
            page_id = alloc()
            page_ids.append(page_id)

            raw_stream = b"\n".join(page.ops) + b"\n"
            if compress:
                comp = zlib.compress(raw_stream, level=6)
                objects[content_id] = (
                    f"<< /Length {len(comp)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
                    + comp
                    + b"\nendstream"
                )
            else:
                objects[content_id] = (
                    f"<< /Length {len(raw_stream)} >>\nstream\n".encode("ascii")
                    + raw_stream
                    + b"endstream"
                )

            objects[page_id] = (
                f"<< /Type /Page /Parent {pages_id} 0 R "
                f"/MediaBox [0 0 {self.page_w:.2f} {self.page_h:.2f}] "
                f"/Resources << /Font << /F1 {f1_id} 0 R /F2 {f2_id} 0 R "
                f"/F3 {f3_id} 0 R /F4 {f4_id} 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
            ).encode("ascii")

        kids_str = " ".join(f"{pid} 0 R" for pid in page_ids)
        objects[pages_id] = f"<< /Type /Pages /Kids [{kids_str}] /Count {len(page_ids)} >>".encode("ascii")

        # Build /PageLabels number tree tracking every Roman <-> Arabic range transition
        page_label_nums: List[str] = []
        prev_mode: Optional[str] = None
        for idx, page in enumerate(self.pages):
            if page.section_mode != prev_mode:
                style_tok = "/r" if page.section_mode == "roman" else "/D"
                page_label_nums.append(f"{idx} << /S {style_tok} /St {page.section_page_num} >>")
                prev_mode = page.section_mode
        page_labels_entry = f"/PageLabels << /Nums [{' '.join(page_label_nums)}] >>"

        # Build clickable hierarchical /Outlines bookmark tree
        outlines_id = alloc()
        headings = self.headings or [
            _HeadingAnchor(title=self.title, level=1, page_index=0, y_pt=self.page_h - self.margin_t)
        ]

        # Build tree nodes preserving heading nesting (H2 under H1, H3 under H2, etc.)
        node_ids = [alloc() for _ in headings]
        parent_of: Dict[int, int] = {}
        children_of: Dict[int, List[int]] = {outlines_id: []}
        for nid in node_ids:
            children_of[nid] = []

        # Monotonic heading-level stack attaches each heading to the nearest
        # preceding lower-level ancestor (e.g. H2 -> H1, H3 -> H2, H1 -> root).
        stack: List[Tuple[int, int]] = [(0, outlines_id)]  # (heading_level, obj_id)
        for h, nid in zip(headings, node_ids):
            while len(stack) > 1 and stack[-1][0] >= h.level:
                stack.pop()
            parent_id = stack[-1][1]
            parent_of[nid] = parent_id
            children_of[parent_id].append(nid)
            stack.append((h.level, nid))

        def _total_descendants(oid: int) -> int:
            kids = children_of.get(oid, [])
            return len(kids) + sum(_total_descendants(k) for k in kids)

        # Populate individual outline item objects
        for h, nid in zip(headings, node_ids):
            pid = parent_of[nid]
            siblings = children_of[pid]
            pos = siblings.index(nid)
            prev_part = f" /Prev {siblings[pos - 1]} 0 R" if pos > 0 else ""
            next_part = f" /Next {siblings[pos + 1]} 0 R" if pos + 1 < len(siblings) else ""
            kids = children_of[nid]
            kids_part = ""
            if kids:
                kids_part = f" /First {kids[0]} 0 R /Last {kids[-1]} 0 R /Count {_total_descendants(nid)}"
            target_page_id = page_ids[min(h.page_index, len(page_ids) - 1)]
            dest_part = f" /Dest [{target_page_id} 0 R /XYZ 0 {h.y_pt:.2f} null]"
            objects[nid] = (
                b"<< /Title "
                + _pdf_unicode_str(h.title)
                + f" /Parent {pid} 0 R{prev_part}{next_part}{kids_part}{dest_part} >>".encode("ascii")
            )

        top_kids = children_of[outlines_id]
        objects[outlines_id] = (
            f"<< /Type /Outlines /First {top_kids[0]} 0 R /Last {top_kids[-1]} 0 R "
            f"/Count {_total_descendants(outlines_id)} >>"
        ).encode("ascii")

        # Catalog & Info
        objects[catalog_id] = (
            f"<< /Type /Catalog /Pages {pages_id} 0 R /Outlines {outlines_id} 0 R "
            f"/PageMode /UseOutlines {page_labels_entry} >>"
        ).encode("ascii")

        now_pdf = datetime.datetime.now(datetime.timezone.utc).strftime("D:%Y%m%d%H%M%SZ")
        objects[info_id] = (
            b"<< /Title " + _pdf_unicode_str(self.title)
            + b" /Author " + _pdf_unicode_str(self.author)
            + b" /Creator (Multi-Writer Native PDF 1.4 Fallback)"
            + b" /Producer (Multi-Writer Pure-Python PDF Engine)"
            + f" /CreationDate ({now_pdf}) >>".encode("ascii")
        )

        # Serialize PDF 1.4 with exact byte-offset cross-reference table:
        # 4 high-bit comment bytes signal binary payload per ISO 32000-1 §7.5.2.
        out = bytearray()
        out.extend(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets: Dict[int, int] = {}
        total_objs = next_id  # 1 .. next_id-1
        for oid in range(1, total_objs):
            # Capture exact 0-based byte offset BEFORE writing `oid 0 obj` for the xref table.
            offsets[oid] = len(out)
            out.extend(f"{oid} 0 obj\n".encode("ascii"))
            out.extend(objects[oid])
            out.extend(b"\nendobj\n")

        # ISO 32000-1 §7.5.4: every xref entry MUST be exactly 20 bytes
        # (`10-digit offset` + ` ` + `5-digit gen` + ` ` + `n|f` + ` \n`).
        xref_offset = len(out)
        out.extend(f"xref\n0 {total_objs}\n".encode("ascii"))
        out.extend(b"0000000000 65535 f \n")
        for oid in range(1, total_objs):
            out.extend(f"{offsets[oid]:010d} 00000 n \n".encode("ascii"))

        out.extend(
            (
                f"trailer\n<< /Size {total_objs} /Root {catalog_id} 0 R /Info {info_id} 0 R >>\n"
                f"startxref\n{xref_offset}\n%%EOF\n"
            ).encode("ascii")
        )
        return bytes(out)


# ---------------------------------------------------------------------------
# Public Entrypoints
# ---------------------------------------------------------------------------


def _is_frontmatter_heading(text: str) -> bool:
    norm = re.sub(r"\s+", " ", text.strip().lower())
    return norm in _FRONTMATTER_HEADINGS


def markdown_to_native_pdf_bytes(
    md: str,
    title: str = "Untitled Document",
    author: str = "",
    *,
    page_size: str = "a4",
    frontmatter_pages: Optional[int] = None,
    auto_roman_frontmatter: bool = True,
    compress: bool = False,
) -> bytes:
    """
    Convert Markdown into a standalone multi-page `%PDF-1.4` byte buffer using pure Python stdlib.

    Supports headings, paragraphs, lists, blockquotes, fenced code blocks, Booktabs-style
    ruled tables, Roman (`i, ii, ...`) vs Arabic (`1, 2, ...`) section page numbering, and
    a clickable hierarchical PDF `/Outlines` bookmark tree.
    """
    ps_key = str(page_size or "a4").strip().lower()
    if ps_key not in PAGE_SIZES:
        raise ValueError(f"Unsupported page_size {page_size!r}. Valid: {', '.join(PAGE_SIZES.keys())}")
    pw, ph = PAGE_SIZES[ps_key]

    blocks = _parse_markdown_blocks(md)
    has_explicit_mode = any(b.kind == "section_mode" for b in blocks)

    # Determine initial section numbering mode (Roman vs Arabic)
    initial_mode = "arabic"
    in_auto_frontmatter = False
    if frontmatter_pages is not None and frontmatter_pages > 0:
        initial_mode = "roman"
    elif has_explicit_mode:
        first_mode_blk = next(b for b in blocks if b.kind == "section_mode")
        if blocks and blocks[0].kind == "section_mode":
            initial_mode = first_mode_blk.mode
    elif auto_roman_frontmatter:
        first_heading = next((b for b in blocks if b.kind == "heading"), None)
        if first_heading is not None and _is_frontmatter_heading(first_heading.text):
            initial_mode = "roman"
            in_auto_frontmatter = True

    composer = _NativePdfComposer(
        title=title or "Untitled Document",
        author=author or "",
        page_w=pw,
        page_h=ph,
        initial_mode=initial_mode,
    )
    if title.strip() or author.strip():
        composer.add_title_banner()

    for blk in blocks:
        if blk.kind == "section_mode":
            in_auto_frontmatter = False
            composer.switch_section_mode(blk.mode)
        elif blk.kind == "pagebreak":
            composer._new_page()
        elif blk.kind == "heading":
            if in_auto_frontmatter and blk.level == 1 and not _is_frontmatter_heading(blk.text):
                in_auto_frontmatter = False
                composer.switch_section_mode("arabic")
            composer.add_heading(blk.level, blk.text)
        elif blk.kind == "paragraph":
            composer.add_paragraph(blk.text)
        elif blk.kind == "list_item":
            composer.add_list_item(blk.text)
        elif blk.kind == "blockquote":
            composer.add_blockquote(blk.text)
        elif blk.kind == "code":
            composer.add_code_block(blk.text)
        elif blk.kind == "table":
            composer.add_booktabs_table(blk.rows)
        elif blk.kind == "rule":
            composer._ensure_space(12.0)
            composer._draw_line(
                composer.margin_l,
                composer._y,
                composer.page_w - composer.margin_r,
                composer._y,
                width=0.6,
                gray=0.55,
            )
            composer._y -= 10.0

    # If explicit frontmatter_pages count was requested, re-label pages deterministically
    if frontmatter_pages is not None and frontmatter_pages >= 0:
        r_idx = 0
        a_idx = 0
        for p_i, p in enumerate(composer.pages):
            if p_i < frontmatter_pages:
                r_idx += 1
                p.section_mode = "roman"
                p.section_page_num = r_idx
            else:
                a_idx += 1
                p.section_mode = "arabic"
                p.section_page_num = a_idx

    return composer.build_pdf_bytes(compress=compress)


def write_native_pdf(
    md: str,
    out_path: Union[str, os.PathLike],
    title: str = "Untitled Document",
    author: str = "",
    **kwargs: Any,
) -> Dict[str, Any]:
    """Generate and atomically write a standalone PDF 1.4 file to `out_path`."""
    pdf_bytes = markdown_to_native_pdf_bytes(md, title=title, author=author, **kwargs)
    abs_out = os.path.abspath(os.fspath(out_path))
    parent = os.path.dirname(abs_out)
    if parent:
        os.makedirs(parent, exist_ok=True)
    atomic_write_bytes(abs_out, pdf_bytes)
    return {
        "out_path": abs_out,
        "byte_size": len(pdf_bytes),
        "title": title,
        "author": author,
    }


__all__ = [
    "PAGE_SIZES",
    "markdown_to_native_pdf_bytes",
    "write_native_pdf",
]
