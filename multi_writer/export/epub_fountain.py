r"""
Multi-Writer — PressForge & SceneScript: EPUB 3 Book & `.fountain` Engine
==============================================================================
Module:       multi_writer.export.epub_fountain
Layer:        Exporters — PressForge (`.epub`) / SceneScript (`.fountain`)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (`zipfile`, `zlib`, `struct`, `html`, `re`,
              `textwrap`, `uuid`, `datetime`); `multi_writer.utils.syntax_highlighter`

Purpose:
    Implements two pure-Python publishing engines completely offline:
    PressForge's OCF 3.2 / EPUB 3.2 book builder (`Epub3Exporter`) with
    chapter themes, drop caps, frontmatter/backmatter, and device trim preview,
    plus SceneScript's `.fountain` 1.1 screenplay parser (`FountainParser`) and
    Courier 12 pt PDF-1.4 exporter (`FountainExporter`).

Security & Rootless Invariants:
    - Pure-stdlib, offline, rootless; writes EPUB 3.2 `mimetype` first and
      uncompressed (`ZIP_STORED`), shields inline code before HTML escaping to
      guarantee valid XHTML5, and emits exact 10-digit PDF-1.4 `xref` offsets.

Key Exports:
    - `Epub3Exporter`, `render_book_device_preview_html`
    - `FountainElement`, `FountainDocument`, `FountainParser`, `FountainExporter`
"""

import datetime
import html
import io
import math
import os
import re
import secrets
import struct
import textwrap
import unicodedata
import uuid
import xml.etree.ElementTree as ET
import zipfile
import zlib
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write_bytes
from ..utils.syntax_highlighter import format_inline_code_html, highlight_to_html
from .mermaid_renderer import MermaidRenderer

_logger = get_logger("export.epub_fountain")

_MAX_EPUB_IMAGE_BYTES = 50 * 1024 * 1024
_XML_ILLEGAL_CHARS_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\ud800-\udfff\ufffe\uffff]"
)
_INLINE_IMG_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
_INLINE_CITE_RE = re.compile(r"\[([^\[\]\n]*(?<![A-Za-z0-9_.])@[A-Za-z0-9_][^\[\]\n]*)\]")
_INLINE_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_CITE_KEYS_RE = re.compile(r"(?<![A-Za-z0-9_.])@([A-Za-z0-9_][A-Za-z0-9_:\-.]*)")


def _strip_xml_illegal(text: Any) -> str:
    """Strip XML 1.0 illegal control chars, C1 controls, noncharacters, and lone surrogates."""
    if text is None:
        return ""
    return _XML_ILLEGAL_CHARS_RE.sub("", str(text))


def _xml_escape(text: Any, *, quote: bool = True) -> str:
    """Strip XML 1.0 illegal code points and escape XML/HTML metacharacters."""
    return html.escape(_strip_xml_illegal(text), quote=quote)


def _sanitize_svg_bytes(raw_bytes: bytes) -> bytes:
    """
    Fail-closed multi-encoding XXE + unified hardened SVG sanitizer for EPUB assets.
    Blocks DTD/ENTITY across UTF-8/16/32 & NUL-stripped payloads, unconditionally strips
    <style>, SMIL (<animate*>/<set>/<discard>), <script>, <foreignObject>, <handler>/<listener>,
    on* handlers, CSS escapes/comments, src()/image()/image-set()/cross-fade()/element(),
    and external url(...)/href across all presentation attributes.
    """
    if not raw_bytes or not isinstance(raw_bytes, (bytes, bytearray, memoryview)):
        return b""
    raw = bytes(raw_bytes)
    if len(raw) > _MAX_EPUB_IMAGE_BYTES:
        return b""
    try:
        from .odt_export import _assert_no_xml_xxe, _sanitize_odt_svg_bytes

        _assert_no_xml_xxe(raw, "epub_svg")
        cleaned = _sanitize_odt_svg_bytes(raw)
        if not cleaned:
            return b""
        root = ET.fromstring(cleaned)
        svg_ns = "http://www.w3.org/2000/svg"
        root_ns = root.tag[1 : root.tag.find("}")] if root.tag.startswith("{") and "}" in root.tag else ""
        local_root = root.tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower()
        if local_root != "svg" or (root_ns and root_ns != svg_ns):
            return b""
        removed_nodes = False
        _epub_blocked_attrs = frozenset({"base", "manifest", "profile", "background"})

        def _strip_style_and_foreign(el: ET.Element) -> None:
            nonlocal removed_nodes
            for ak in list(el.attrib.keys()):
                alk = ak.rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower()
                if alk in _epub_blocked_attrs:
                    del el.attrib[ak]
                    removed_nodes = True
            for ch in list(el):
                if not isinstance(ch.tag, str):
                    el.remove(ch)
                    removed_nodes = True
                    continue
                ch_ns = ch.tag[1 : ch.tag.find("}")] if ch.tag.startswith("{") and "}" in ch.tag else ""
                if ch_ns and ch_ns != svg_ns:
                    el.remove(ch)
                    removed_nodes = True
                    continue
                ltag = ch.tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower()
                if ltag == "style":
                    el.remove(ch)
                    removed_nodes = True
                else:
                    _strip_style_and_foreign(ch)

        _strip_style_and_foreign(root)
        if removed_nodes:
            ET.register_namespace("", svg_ns)
            ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
            return ET.tostring(root, encoding="utf-8", xml_declaration=False)
        return cleaned
    except (ValueError, ET.ParseError) as exc:
        log_suppressed(_logger, "Rejected unsafe or malformed SVG during EPUB sanitization", exc)
        return b""


# =============================================================================
# 1. VELLUM / ATTICUS-CLASS EPUB 3 BOOK BUILDER
# =============================================================================

EPUB_CHAPTER_STYLES: Dict[str, Dict[str, Any]] = {
    "classic": {
        "label": "Classic Literary",
        "font_body": 'Georgia, "Palatino Linotype", "Book Antiqua", serif',
        "font_heading": 'Georgia, "Times New Roman", serif',
        "accent": "#4a3728",
        "ornament": "✦",
        "text_align": "justify",
        "heading_align": "center",
        "chapter_border": "1px solid #d6cbb8",
        "dropcap_color": "#4a3728",
    },
    "modern": {
        "label": "Modern Editorial",
        "font_body": '"Charter", Georgia, serif',
        "font_heading": '"Helvetica Neue", Arial, sans-serif',
        "accent": "#1d4ed8",
        "ornament": "━━━",
        "text_align": "left",
        "heading_align": "left",
        "chapter_border": "3px solid #1d4ed8",
        "dropcap_color": "#1d4ed8",
    },
    "minimal": {
        "label": "Minimal Swiss",
        "font_body": 'system-ui, -apple-system, "Segoe UI", Helvetica, Arial, sans-serif',
        "font_heading": 'system-ui, -apple-system, "Segoe UI", Helvetica, Arial, sans-serif',
        "accent": "#334155",
        "ornament": "—",
        "text_align": "left",
        "heading_align": "left",
        "chapter_border": "1px solid #cbd5e1",
        "dropcap_color": "#0f172a",
    },
    "academic": {
        "label": "Academic Monograph",
        "font_body": '"Times New Roman", Georgia, serif',
        "font_heading": 'Georgia, "Times New Roman", serif',
        "accent": "#1e3a8a",
        "ornament": "§",
        "text_align": "justify",
        "heading_align": "left",
        "chapter_border": "1px solid #94a3b8",
        "dropcap_color": "#1e3a8a",
    },
}

SCENE_BREAK_GLYPHS: Tuple[str, ...] = ("* * *", "❦", "— ◆ —", "✦ ✦ ✦", "§")

BOOK_DEVICE_PROFILES: Dict[str, Dict[str, Any]] = {
    "paperback_6x9": {
        "label": "6×9 Trade Paperback",
        "width_px": 576,
        "min_height_px": 864,
        "padding": "64px 58px 68px 66px",
        "paper_bg": "#fdfbf7",
        "ink": "#1f2937",
        "bezel_bg": "#cbd5e1",
        "bezel_radius": "4px",
        "bezel_pad": "18px",
        "font_size": "11.5pt",
        "line_height": "1.55",
        "footer_hint": "6×9 in Trim · Page 1",
    },
    "kindle": {
        "label": "Kindle E-Reader",
        "width_px": 460,
        "min_height_px": 640,
        "padding": "34px 30px 42px 30px",
        "paper_bg": "#f3f2ec",
        "ink": "#18181b",
        "bezel_bg": "#1f2937",
        "bezel_radius": "22px",
        "bezel_pad": "26px 22px 46px 22px",
        "font_size": "12pt",
        "line_height": "1.6",
        "footer_hint": "Loc 1 of 412 · 1%",
    },
    "tablet": {
        "label": "Tablet (iPad / 10-inch)",
        "width_px": 680,
        "min_height_px": 880,
        "padding": "48px 56px 52px 56px",
        "paper_bg": "#ffffff",
        "ink": "#0f172a",
        "bezel_bg": "#0f172a",
        "bezel_radius": "26px",
        "bezel_pad": "22px",
        "font_size": "12pt",
        "line_height": "1.62",
        "footer_hint": "Tablet Reader · Chapter 1",
    },
    "phone": {
        "label": "Smartphone (Mobile Reader)",
        "width_px": 375,
        "min_height_px": 667,
        "padding": "26px 20px 36px 20px",
        "paper_bg": "#ffffff",
        "ink": "#0f172a",
        "bezel_bg": "#111827",
        "bezel_radius": "34px",
        "bezel_pad": "32px 14px 32px 14px",
        "font_size": "11pt",
        "line_height": "1.58",
        "footer_hint": "Mobile · 1 min left in chapter",
    },
}


def _generate_minimal_cover_png(width: int = 320, height: int = 480, rgb: Tuple[int, int, int] = (30, 58, 138)) -> bytes:
    """Generates a valid pure-Python RGB PNG cover image with zero external dependencies."""
    try:
        wf = float(width)
        hf = float(height)
        w = max(16, min(2048, int(round(wf)))) if math.isfinite(wf) else 320
        h = max(16, min(2048, int(round(hf)))) if math.isfinite(hf) else 480
    except (TypeError, ValueError):
        w, h = 320, 480
    r, g, b = [max(0, min(255, int(c))) for c in rgb]
    border_rgb = (min(255, r + 40), min(255, g + 45), min(255, b + 55))
    # Build uncompressed RGB scanlines (leading 0x00 filter byte per row) for zlib IDAT framing
    raw_rows = bytearray()
    for y in range(h):
        raw_rows.append(0)  # filter type 0 (None)
        is_border_y = (y < 18 or y >= h - 18 or 24 <= y <= 27 or h - 28 <= y <= h - 25)
        for x in range(w):
            is_border_x = (x < 18 or x >= w - 18 or 24 <= x <= 27 or w - 28 <= x <= w - 25)
            if is_border_y or is_border_x:
                raw_rows.extend(border_rgb)
            else:
                raw_rows.extend((r, g, b))

    # Emit big-endian PNG chunk: [4-byte length][4-byte ASCII type][payload][4-byte CRC-32]
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", idat)
        + _chunk(b"IEND", b"")
    )


def _normalize_chapters(
    chapters: Union[str, Sequence[Union[Dict[str, Any], Tuple[str, str]]]]
) -> List[Dict[str, Any]]:
    """Normalizes string, (title, body) tuples, or dicts into structured chapter dicts (fence-aware)."""
    if isinstance(chapters, str):
        raw_text = chapters.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not raw_text:
            return [{"title": "Chapter 1", "content": ""}]
        normalized: List[Dict[str, Any]] = []
        cur_title: Optional[str] = None
        cur_lines: List[str] = []
        in_fence = False
        fence_char = ""
        fence_len = 0

        for line in raw_text.split("\n"):
            stripped = line.strip()
            m_f = re.match(r"^(`{3,}|~{3,})", stripped)
            if m_f:
                tok = m_f.group(1)
                if not in_fence:
                    in_fence = True
                    fence_char = tok[0]
                    fence_len = len(tok)
                elif tok[0] == fence_char and len(tok) >= fence_len and stripped == fence_char * len(tok):
                    in_fence = False
                cur_lines.append(line)
                continue
            if not in_fence and re.match(r"^#\s+\S", line):
                if cur_title is not None or "\n".join(cur_lines).strip():
                    normalized.append({
                        "title": cur_title or f"Chapter {len(normalized) + 1}",
                        "content": "\n".join(cur_lines).strip(),
                    })
                cur_title = line[1:].strip()
                cur_lines = []
                continue
            cur_lines.append(line)

        if cur_title is not None or "\n".join(cur_lines).strip():
            normalized.append({
                "title": cur_title or f"Chapter {len(normalized) + 1}",
                "content": "\n".join(cur_lines).strip(),
            })
        return normalized or [{"title": "Chapter 1", "content": raw_text}]

    out: List[Dict[str, Any]] = []
    for idx, ch in enumerate(chapters or [], 1):
        if isinstance(ch, dict):
            out.append({
                "title": str(ch.get("title") or f"Chapter {idx}"),
                "subtitle": str(ch.get("subtitle") or ""),
                "epigraph": str(ch.get("epigraph") or ""),
                "content": str(ch.get("content") or ch.get("body") or ch.get("text") or ""),
            })
        elif isinstance(ch, (tuple, list)) and len(ch) >= 2:
            out.append({
                "title": str(ch[0] or f"Chapter {idx}"),
                "subtitle": "",
                "epigraph": "",
                "content": str(ch[1] or ""),
            })
        else:
            out.append({"title": f"Chapter {idx}", "subtitle": "", "epigraph": "", "content": str(ch)})
    return out


def _detect_strict_image_mime_and_ext(data: bytes) -> Optional[Tuple[str, str]]:
    """Strictly validates image magic bytes (PNG/JPEG/GIF/WebP/SVG) without trusting filename extensions."""
    if not data:
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", ".jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif", ".gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", ".webp"
    head_txt = data[:1024].lstrip()
    if head_txt.startswith(b"<svg") or (head_txt.startswith(b"<?xml") and b"<svg" in data[:2048]):
        return "image/svg+xml", ".svg"
    return None


def _detect_image_mime_and_ext(data: bytes, hint_path: str = "") -> Tuple[str, str]:
    """Detects image MIME type and canonical file extension from magic bytes (with extension fallback)."""
    detected = _detect_strict_image_mime_and_ext(data)
    if detected is not None:
        return detected
    ext = os.path.splitext(hint_path or "")[1].lower()
    ext_map = {
        ".jpg": ("image/jpeg", ".jpg"),
        ".jpeg": ("image/jpeg", ".jpg"),
        ".png": ("image/png", ".png"),
        ".gif": ("image/gif", ".gif"),
        ".webp": ("image/webp", ".webp"),
        ".svg": ("image/svg+xml", ".svg"),
    }
    return ext_map.get(ext, ("image/png", ".png"))


def _is_safe_epub_url(raw_url: str) -> bool:
    """Blocks executable URI schemes (`javascript:`, `vbscript:`, unsafe `data:`) in EPUB XHTML."""
    cleaned = _strip_xml_illegal(raw_url)
    compact = re.sub(r"[\x00-\x20\x7f]+", "", html.unescape(cleaned)).lower()
    if not compact:
        return False
    if compact.startswith(("javascript:", "vbscript:", "data:")):
        return False
    m_scheme = re.match(r"^([a-z][a-z0-9+.\-]*):", compact)
    if m_scheme and m_scheme.group(1) not in ("http", "https", "mailto"):
        return False
    return True


def _split_md_table_row(line: str) -> List[str]:
    """Split a Markdown pipe-table row respecting inline backtick spans and escaped `\\|` pipes."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith(r"\|"):
        s = s[:-1]
    cells: List[str] = []
    cur: List[str] = []
    in_code = False
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and not in_code and i + 1 < n and s[i + 1] == "|":
            cur.append("|")
            i += 2
            continue
        if ch == "`":
            in_code = not in_code
            cur.append(ch)
            i += 1
            continue
        if ch == "|" and not in_code:
            cells.append("".join(cur).strip())
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    cells.append("".join(cur).strip())
    return cells


def _inline_md_to_xhtml(
    text: str,
    *,
    image_resolver: Optional[Callable[[str], str]] = None,
) -> str:
    """
    Balanced stack-based inline Markdown -> strictly valid XHTML5 converter.

    Guarantees well-formed, properly nested XML even on adversarial overlapping
    emphasis such as `__under *ital__ end*` (unclosed inner markers unwind cleanly
    as literal text rather than emitting mismatched tags). Supports:
    - Inline `` `code` `` pills (protected verbatim)
    - `***bold italic***` / `___bold italic___` -> `<strong><em>...</em></strong>`
    - `**bold**` / `__bold__` -> `<strong>...</strong>`
    - `*italic*` / `_italic_` -> `<em>...</em>` (respecting intraword `snake_case`)
    - Images `![alt](src)` -> `<img src="..." alt="..." class="inline-image"/>`
    - Links `[label](url)` -> `<a href="...">...</a>` (with recursive label formatting)
    - Pandoc citations `[@key1; @key2]` -> `<span class="citation">[key1; key2]</span>`
    """
    src = _strip_xml_illegal(text)
    n = len(src)

    # Stack frames: (delim, open_tags_html, close_tags_html, parts_list)
    stack: List[Tuple[str, str, str, List[str]]] = [("", "", "", [])]

    def _append(fragment: str) -> None:
        stack[-1][3].append(fragment)

    def _is_intraword_underscore(idx: int, length: int) -> bool:
        prev_alnum = idx > 0 and src[idx - 1].isalnum()
        next_pos = idx + length
        next_alnum = next_pos < n and src[next_pos].isalnum()
        return prev_alnum and next_alnum

    i = 0
    while i < n:
        ch = src[i]

        # 1. Backslash escape for Markdown punctuation
        if ch == "\\" and i + 1 < n and src[i + 1] in "*_`[]()\\!":
            _append(html.escape(src[i + 1], quote=True))
            i += 2
            continue

        # 2. Inline code `...` (content verbatim, zero emphasis/link parsing inside)
        if ch == "`":
            end_bt = src.find("`", i + 1)
            if end_bt > i + 1:
                _append(_strip_xml_illegal(format_inline_code_html(src[i + 1:end_bt], dark=False)))
                i = end_bt + 1
                continue
            _append("`")
            i += 1
            continue

        # 3. Inline image ![alt](src)
        if ch == "!" and i + 1 < n and src[i + 1] == "[":
            m_img = _INLINE_IMG_RE.match(src, i)
            if m_img:
                raw_alt = m_img.group(1).strip()
                raw_src = m_img.group(2).strip()
                resolved_src = image_resolver(raw_src) if image_resolver else raw_src
                if resolved_src and _is_safe_epub_url(resolved_src):
                    _append(
                        f'<img src="{_xml_escape(resolved_src)}" '
                        f'alt="{_xml_escape(raw_alt)}" class="inline-image"/>'
                    )
                else:
                    _append(_xml_escape(raw_alt or raw_src))
                i = m_img.end()
                continue

        # 4. Pandoc citations [@key1; @key2] (linear-time guard via close-bracket check)
        if ch == "[":
            close_br = src.find("]", i + 1)
            if close_br > i + 1 and "\n" not in src[i + 1:close_br]:
                if "@" in src[i + 1:close_br]:
                    m_cite = _INLINE_CITE_RE.match(src, i)
                    if m_cite:
                        keys = _CITE_KEYS_RE.findall(m_cite.group(1))
                        if keys:
                            joined = "; ".join(keys)
                            _append(f'<span class="citation">[{_xml_escape(joined)}]</span>')
                            i = m_cite.end()
                            continue

                # 5. Inline link [label](url)
                if close_br + 1 < n and src[close_br + 1] == "(":
                    m_link = _INLINE_LINK_RE.match(src, i)
                    if m_link:
                        raw_label = m_link.group(1)
                        raw_url = m_link.group(2).strip()
                        inner_xhtml = _inline_md_to_xhtml(raw_label, image_resolver=image_resolver)
                        if _is_safe_epub_url(raw_url):
                            _append(f'<a href="{_xml_escape(raw_url)}">{inner_xhtml}</a>')
                        else:
                            _append(inner_xhtml)
                        i = m_link.end()
                        continue

        # 6. Emphasis delimiters: ***, ___, **, __, *, _
        if ch in ("*", "_"):
            run_len = 1
            while i + run_len < n and src[i + run_len] == ch and run_len < 3:
                run_len += 1
            delim = ch * run_len

            # Respect CommonMark intraword underscore rule (`sample_id_01` stays literal)
            if ch == "_" and _is_intraword_underscore(i, run_len):
                _append(delim)
                i += run_len
                continue

            # Check if an open frame on the stack matches this exact delimiter
            match_idx = None
            for s_idx in range(len(stack) - 1, 0, -1):
                if stack[s_idx][0] == delim:
                    match_idx = s_idx
                    break

            can_close = match_idx is not None and (i > 0 and not src[i - 1].isspace())
            if can_close and match_idx is not None:
                # Unwind any unclosed inner delimiters above `match_idx` as literal text
                # so overlapping spans like `__under *ital__ end*` NEVER emit mismatched tags!
                while len(stack) - 1 > match_idx:
                    u_delim, _uo, _uc, u_parts = stack.pop()
                    stack[-1][3].append(html.escape(u_delim, quote=True) + "".join(u_parts))

                m_delim, open_t, close_t, m_parts = stack.pop()
                inner_content = "".join(m_parts)
                if inner_content:
                    stack[-1][3].append(f"{open_t}{inner_content}{close_t}")
                else:
                    stack[-1][3].append(html.escape(m_delim + delim, quote=True))
                i += run_len
                continue

            # Can open a new emphasis frame only if followed by a non-whitespace character
            can_open = (i + run_len < n) and (not src[i + run_len].isspace())
            if can_open:
                if run_len == 3:
                    open_t, close_t = "<strong><em>", "</em></strong>"
                elif run_len == 2:
                    open_t, close_t = "<strong>", "</strong>"
                else:
                    open_t, close_t = "<em>", "</em>"
                stack.append((delim, open_t, close_t, []))
                i += run_len
                continue

            _append(html.escape(delim, quote=True))
            i += run_len
            continue

        _append(html.escape(ch, quote=True))
        i += 1

    # Unwind any unclosed delimiters remaining at end-of-text as literal text
    while len(stack) > 1:
        u_delim, _uo, _uc, u_parts = stack.pop()
        stack[-1][3].append(html.escape(u_delim, quote=True) + "".join(u_parts))

    return "".join(stack[0][3])


def _apply_dropcap_to_xhtml(rendered_xhtml: str) -> Optional[str]:
    """
    Injects `<span class="dropcap">...</span>` around the first visible alphanumeric
    character of already-rendered XHTML5 without breaking leading `<a>`, `<strong>`,
    or `<em>` tags (and never modifying `<code>` or `<img/>`).
    """
    if not rendered_xhtml:
        return None
    pos = 0
    n = len(rendered_xhtml)
    while pos < n and rendered_xhtml[pos] == "<":
        m_tag = re.match(r"<(a\b[^>]*|strong|em)>", rendered_xhtml[pos:])
        if m_tag:
            pos += m_tag.end()
            continue
        return None

    tail = rendered_xhtml[pos:]
    m_first = re.match(
        r'^((?:\s|&quot;|&#x27;|["\'“‘(])*)([A-Za-z0-9])(.*)$',
        tail,
        flags=re.DOTALL,
    )
    if not m_first:
        return None
    lead, first_ch, rest = m_first.group(1), m_first.group(2), m_first.group(3)
    return f'{rendered_xhtml[:pos]}<span class="dropcap">{lead}{first_ch}</span>{rest}'


def _markdown_chapter_to_xhtml(
    markdown_text: str,
    *,
    drop_caps: bool = True,
    scene_break: str = "* * *",
    image_resolver: Optional[Callable[[str], str]] = None,
    mermaid_resolver: Optional[Callable[[str], Optional[Tuple[str, str]]]] = None,
) -> str:
    """Converts chapter Markdown prose into strictly valid XHTML5 paragraphs, tables, figures, Mermaid diagrams, headings, lists, quotes, code blocks, and scene breaks."""
    lines = _strip_xml_illegal(markdown_text).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    safe_scene_break = _strip_xml_illegal(scene_break)
    blocks: List[str] = []
    para_buf: List[str] = []
    in_ul = False
    in_ol = False
    in_code = False
    code_lang = ""
    code_lines: List[str] = []
    first_para_emitted = False

    def _emit_code_or_mermaid(raw_body: str, lang: str) -> None:
        clean_body = _strip_xml_illegal(raw_body)
        clean_lang = _strip_xml_illegal(lang)
        if clean_lang.strip().lower() == "mermaid" and mermaid_resolver is not None:
            resolved = mermaid_resolver(clean_body)
            if resolved is not None:
                href_or_svg, alt_text = resolved
                if href_or_svg.lstrip().startswith("<svg"):
                    blocks.append(f'<figure class="epub-figure epub-mermaid">{_strip_xml_illegal(href_or_svg)}</figure>')
                else:
                    blocks.append(
                        '<figure class="epub-figure epub-mermaid">'
                        f'<img src="{_xml_escape(href_or_svg)}" '
                        f'alt="{_xml_escape(alt_text or "Mermaid diagram")}"/>'
                        '</figure>'
                    )
                return
        blocks.append(
            _strip_xml_illegal(
                highlight_to_html(
                    clean_body,
                    clean_lang,
                    dark=False,
                    include_language_badge=bool(clean_lang),
                )
            )
        )

    def _flush_para():
        nonlocal first_para_emitted
        if not para_buf:
            return
        raw_text = " ".join(l.strip() for l in para_buf if l.strip()).strip()
        para_buf.clear()
        if not raw_text:
            return
        rendered = _inline_md_to_xhtml(raw_text, image_resolver=image_resolver)
        if drop_caps and not first_para_emitted:
            first_para_emitted = True
            dc_html = _apply_dropcap_to_xhtml(rendered)
            if dc_html is not None:
                blocks.append(f'<p class="first-paragraph">{dc_html}</p>')
                return
        blocks.append(f"<p>{rendered}</p>")

    def _close_lists():
        nonlocal in_ul, in_ol
        if in_ul:
            blocks.append("</ul>")
            in_ul = False
        if in_ol:
            blocks.append("</ol>")
            in_ol = False

    i = 0
    n_lines = len(lines)
    while i < n_lines:
        line = lines[i]
        s = line.strip()

        # Fenced code blocks (```lang ... ```) rendered via Mermaid SVG or offline XHTML5 syntax highlighter
        if s.startswith("```"):
            _flush_para()
            _close_lists()
            if in_code:
                in_code = False
                _emit_code_or_mermaid("\n".join(code_lines), code_lang)
                code_lines = []
                code_lang = ""
            else:
                in_code = True
                code_lang = s[3:].strip()
                code_lines = []
            i += 1
            continue

        if in_code:
            code_lines.append(line)
            i += 1
            continue

        if not s:
            _flush_para()
            _close_lists()
            i += 1
            continue

        # Markdown pipe table -> semantic XHTML5 <table><thead><tbody>
        if (
            s.startswith("|")
            and s.endswith("|")
            and i + 1 < n_lines
            and re.match(r"^\|[\s:\-|]+\|$", lines[i + 1].strip())
        ):
            _flush_para()
            _close_lists()
            headers = _split_md_table_row(s)
            i += 2
            rows: List[List[str]] = []
            while i < n_lines and lines[i].strip().startswith("|") and lines[i].strip().endswith("|"):
                rows.append(_split_md_table_row(lines[i]))
                i += 1
            ncols = max(1, len(headers))
            th_html = "".join(
                f"<th>{_inline_md_to_xhtml(h, image_resolver=image_resolver)}</th>"
                for h in headers
            )
            tr_html_parts: List[str] = []
            for row in rows:
                padded = row + [""] * (ncols - len(row))
                tds = "".join(
                    f"<td>{_inline_md_to_xhtml(c, image_resolver=image_resolver)}</td>"
                    for c in padded[:ncols]
                )
                tr_html_parts.append(f"    <tr>{tds}</tr>")
            tbody_html = "\n".join(tr_html_parts)
            blocks.append(
                '<table class="epub-table">\n'
                f"  <thead>\n    <tr>{th_html}</tr>\n  </thead>\n"
                f"  <tbody>\n{tbody_html}\n  </tbody>\n"
                "</table>"
            )
            continue

        # Standalone block figure `![Caption](path)`
        m_fig = re.fullmatch(r"!\[([^\]]*)\]\(([^)\s]+)\)", s)
        if m_fig:
            _flush_para()
            _close_lists()
            cap_raw = m_fig.group(1).strip()
            raw_src = m_fig.group(2).strip()
            resolved_src = image_resolver(raw_src) if image_resolver else raw_src
            if resolved_src and _is_safe_epub_url(resolved_src):
                cap_xhtml = _inline_md_to_xhtml(cap_raw, image_resolver=image_resolver) if cap_raw else ""
                figcap = f"<figcaption>{cap_xhtml}</figcaption>" if cap_xhtml else ""
                blocks.append(
                    '<figure class="epub-figure">'
                    f'<img src="{_xml_escape(resolved_src)}" alt="{_xml_escape(cap_raw)}"/>'
                    f"{figcap}</figure>"
                )
            else:
                blocks.append(f"<p>{_xml_escape(cap_raw or raw_src)}</p>")
            i += 1
            continue

        # Scene break markers
        if s in ("***", "---", "* * *", "###", "❦", "— ◆ —") or re.fullmatch(r"(\*\s*){3,}|(-\s*){3,}", s):
            _flush_para()
            _close_lists()
            blocks.append(f'<div class="scene-break" aria-hidden="true">{_xml_escape(safe_scene_break)}</div>')
            i += 1
            continue

        if s.startswith("### "):
            _flush_para()
            _close_lists()
            blocks.append(f"<h4>{_inline_md_to_xhtml(s[4:], image_resolver=image_resolver)}</h4>")
        elif s.startswith("## "):
            _flush_para()
            _close_lists()
            blocks.append(f"<h3>{_inline_md_to_xhtml(s[3:], image_resolver=image_resolver)}</h3>")
        elif s.startswith("# "):
            _flush_para()
            _close_lists()
            blocks.append(f"<h2>{_inline_md_to_xhtml(s[2:], image_resolver=image_resolver)}</h2>")
        elif s.startswith("> "):
            _flush_para()
            _close_lists()
            blocks.append(f"<blockquote><p>{_inline_md_to_xhtml(s[2:], image_resolver=image_resolver)}</p></blockquote>")
        elif s.startswith("- ") or s.startswith("* "):
            _flush_para()
            if in_ol:
                blocks.append("</ol>")
                in_ol = False
            if not in_ul:
                blocks.append("<ul>")
                in_ul = True
            blocks.append(f"  <li>{_inline_md_to_xhtml(s[2:], image_resolver=image_resolver)}</li>")
        elif re.match(r"^\d+\.\s+", s):
            _flush_para()
            if in_ul:
                blocks.append("</ul>")
                in_ul = False
            if not in_ol:
                blocks.append("<ol>")
                in_ol = True
            item_txt = re.sub(r"^\d+\.\s+", "", s)
            blocks.append(f"  <li>{_inline_md_to_xhtml(item_txt, image_resolver=image_resolver)}</li>")
        else:
            _close_lists()
            para_buf.append(s)
        i += 1

    if in_code and code_lines:
        _emit_code_or_mermaid("\n".join(code_lines), code_lang)
    _flush_para()
    _close_lists()
    return "\n".join(blocks)


class Epub3Exporter:
    """
    Pure-Python clean-room EPUB 3 exporter & multi-device book preview engine.
    Produces 100% OCF 3.2 / EPUB 3.2 compliant `.epub` ZIP archives.
    """

    STYLES = EPUB_CHAPTER_STYLES
    DEVICES = BOOK_DEVICE_PROFILES

    @classmethod
    def build_stylesheet(cls, style: str = "classic", drop_caps: bool = True) -> str:
        st_key = (style or "classic").strip().lower()
        spec = cls.STYLES.get(st_key, cls.STYLES["classic"])
        dropcap_css = (
            ".dropcap {\n"
            "  float: left;\n"
            f"  font-family: {spec['font_heading']};\n"
            "  font-size: 3.35em;\n"
            "  line-height: 0.82;\n"
            "  padding: 0.08em 0.14em 0 0;\n"
            f"  color: {spec['dropcap_color']};\n"
            "  font-weight: 700;\n"
            "}\n"
            "p.first-paragraph { text-indent: 0; }\n"
        ) if drop_caps else ".dropcap { font-weight: inherit; }\n"

        return (
            "@charset \"UTF-8\";\n"
            "body {\n"
            f"  font-family: {spec['font_body']};\n"
            "  line-height: 1.6;\n"
            "  color: #1f2937;\n"
            "  margin: 1.2em 1.4em;\n"
            "}\n"
            "header.chapter-header {\n"
            f"  text-align: {spec['heading_align']};\n"
            "  margin: 2.2em 0 1.8em 0;\n"
            "  padding-bottom: 0.9em;\n"
            f"  border-bottom: {spec['chapter_border']};\n"
            "}\n"
            ".chapter-number {\n"
            f"  font-family: {spec['font_heading']};\n"
            "  font-size: 0.85em;\n"
            "  letter-spacing: 0.18em;\n"
            "  text-transform: uppercase;\n"
            f"  color: {spec['accent']};\n"
            "  margin-bottom: 0.35em;\n"
            "}\n"
            ".chapter-ornament {\n"
            "  font-size: 1.1em;\n"
            f"  color: {spec['accent']};\n"
            "  margin: 0.35em 0;\n"
            "}\n"
            "h1, h2, h3, h4 {\n"
            f"  font-family: {spec['font_heading']};\n"
            f"  color: {spec['accent']};\n"
            "  page-break-after: avoid;\n"
            "}\n"
            "header.chapter-header h1 {\n"
            "  font-size: 1.85em;\n"
            "  margin: 0.2em 0;\n"
            "}\n"
            ".chapter-subtitle {\n"
            "  font-style: italic;\n"
            "  color: #4b5563;\n"
            "  margin-top: 0.35em;\n"
            "}\n"
            "blockquote.epigraph {\n"
            "  font-style: italic;\n"
            "  margin: 0 2em 1.5em 2em;\n"
            "  color: #4b5563;\n"
            "  border-left: none;\n"
            "  text-align: center;\n"
            "}\n"
            "p {\n"
            f"  text-align: {spec['text_align']};\n"
            "  margin: 0 0 0.75em 0;\n"
            "  text-indent: 1.2em;\n"
            "}\n"
            "h1 + p, h2 + p, h3 + p, .scene-break + p, blockquote + p {\n"
            "  text-indent: 0;\n"
            "}\n"
            + dropcap_css
            + ".scene-break {\n"
            "  text-align: center;\n"
            "  margin: 1.6em 0;\n"
            "  letter-spacing: 0.25em;\n"
            f"  color: {spec['accent']};\n"
            "  font-size: 1.05em;\n"
            "}\n"
            "blockquote {\n"
            "  margin: 1.1em 1.6em;\n"
            "  padding-left: 1em;\n"
            f"  border-left: 3px solid {spec['accent']};\n"
            "  font-style: italic;\n"
            "  color: #374151;\n"
            "}\n"
            "code, code.mw-inline-code {\n"
            "  font-family: ui-monospace, 'Consolas', 'Courier New', monospace;\n"
            "  font-size: 0.9em;\n"
            "  background: #f1f5f9;\n"
            "  color: #1e293b;\n"
            "  border: 1px solid #cbd5e1;\n"
            "  border-radius: 4px;\n"
            "  padding: 0.1em 0.35em;\n"
            "}\n"
            ".mw-code-block pre, .mw-code-block code {\n"
            "  border: none;\n"
            "  background: transparent;\n"
            "  padding: 0;\n"
            "}\n"
            ".frontmatter-page, .backmatter-page {\n"
            "  margin-top: 3em;\n"
            "}\n"
            ".title-page {\n"
            "  text-align: center;\n"
            "  margin-top: 22%;\n"
            "}\n"
            ".title-page h1 { font-size: 2.3em; margin-bottom: 0.4em; }\n"
            ".title-page .book-subtitle { font-size: 1.2em; font-style: italic; color: #4b5563; }\n"
            ".title-page .book-author { font-size: 1.25em; margin-top: 2em; letter-spacing: 0.08em; }\n"
            ".title-page .book-publisher { font-size: 0.9em; margin-top: 4em; color: #6b7280; }\n"
            ".dedication-page { text-align: center; font-style: italic; margin-top: 30%; }\n"
            ".copyright-page p { text-indent: 0; font-size: 0.88em; color: #4b5563; text-align: left; }\n"
            "table.epub-table { width: 100%; border-collapse: collapse; margin: 1.1em 0; font-size: 0.92em; }\n"
            "table.epub-table th, table.epub-table td { border: 1px solid #cbd5e1; padding: 0.45em 0.65em; text-align: left; }\n"
            "table.epub-table th { background: #f1f5f9; font-weight: 700; }\n"
            "figure.epub-figure { text-align: center; margin: 1.2em 0; }\n"
            "figure.epub-figure img, img.inline-image { max-width: 100%; height: auto; }\n"
            "figure.epub-figure figcaption { font-size: 0.88em; color: #4b5563; margin-top: 0.4em; font-style: italic; }\n"
            ".citation { font-size: 0.92em; color: #1e3a8a; }\n"
        )

    @classmethod
    def _wrap_xhtml5(cls, doc_title: str, body_html: str, language: str = "en", epub_type: str = "") -> str:
        et_attr = f' epub:type="{_xml_escape(epub_type)}"' if epub_type else ""
        lang_esc = _xml_escape(language or "en")
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            "<!DOCTYPE html>\n"
            '<html xmlns="http://www.w3.org/1999/xhtml" '
            'xmlns:epub="http://www.idpf.org/2007/ops" '
            f'xml:lang="{lang_esc}" lang="{lang_esc}">\n'
            "<head>\n"
            '  <meta charset="UTF-8"/>\n'
            f"  <title>{_xml_escape(doc_title)}</title>\n"
            '  <link rel="stylesheet" type="text/css" href="styles.css"/>\n'
            "</head>\n"
            f"<body{et_attr}>\n"
            f"{_strip_xml_illegal(body_html)}\n"
            "</body>\n"
            "</html>\n"
        )

    @classmethod
    def export_epub(
        cls,
        chapters: Union[str, Sequence[Union[Dict[str, Any], Tuple[str, str]]]],
        output_path: str,
        *,
        title: str = "Untitled Book",
        subtitle: str = "",
        author: str = "Author",
        language: str = "en",
        identifier: Optional[str] = None,
        publisher: str = "Multi-Writer Press",
        description: str = "",
        style: str = "classic",
        drop_caps: bool = True,
        scene_break: str = "* * *",
        frontmatter: Optional[Dict[str, Any]] = None,
        backmatter: Optional[Dict[str, Any]] = None,
        cover_png: Optional[Union[str, bytes]] = None,
        asset_base_dir: Optional[str] = None,
    ) -> str:
        """
        Generates a 100% standards-compliant EPUB 3 `.epub` archive on disk atomically.
        `mimetype` is guaranteed uncompressed (`ZIP_STORED`) as the very first archive member.
        Local images referenced in chapters are packaged into `OEBPS/images/` and declared
        in the OPF manifest.
        """
        if not output_path.lower().endswith(".epub"):
            output_path += ".epub"

        st_key = (style or "classic").strip().lower()
        if st_key not in cls.STYLES:
            raise ValueError(f"Unsupported EPUB style {style!r}; expected one of {sorted(cls.STYLES)}")
        style_spec = cls.STYLES[st_key]

        title = _strip_xml_illegal(title) or "Untitled Book"
        subtitle = _strip_xml_illegal(subtitle)
        author = _strip_xml_illegal(author) or "Author"
        language = _strip_xml_illegal(language) or "en"
        publisher = _strip_xml_illegal(publisher) or "Multi-Writer Press"
        description = _strip_xml_illegal(description)
        scene_break = _strip_xml_illegal(scene_break)
        book_uid = _strip_xml_illegal(identifier) if identifier else f"urn:uuid:{uuid.uuid4()}"
        if not book_uid:
            book_uid = f"urn:uuid:{uuid.uuid4()}"
        modified_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        year_now = datetime.date.today().year

        norm_chapters = _normalize_chapters(chapters)
        fm = dict(frontmatter) if frontmatter is not None else {"title_page": True, "copyright": True}
        bm = dict(backmatter) if backmatter is not None else {}

        # Optional cover image bytes + accurate MIME/extension detection (PNG/JPEG/GIF/WebP/SVG)
        cover_bytes: Optional[bytes] = None
        cover_hint = ""
        if isinstance(cover_png, (bytes, bytearray)):
            if len(cover_png) <= _MAX_EPUB_IMAGE_BYTES:
                cover_bytes = bytes(cover_png)
        elif isinstance(cover_png, str) and cover_png.strip():
            if cover_png.strip().lower() == "auto":
                cover_bytes = _generate_minimal_cover_png()
                cover_hint = "cover.png"
            elif os.path.isfile(cover_png):
                try:
                    if os.path.getsize(cover_png) <= _MAX_EPUB_IMAGE_BYTES:
                        cover_hint = cover_png
                        with open(cover_png, "rb") as fh:
                            cover_bytes = fh.read(_MAX_EPUB_IMAGE_BYTES + 1)
                        if len(cover_bytes) > _MAX_EPUB_IMAGE_BYTES:
                            cover_bytes = None
                except OSError as exc:
                    log_suppressed(_logger, f"Could not read EPUB cover {cover_png}", exc)

        cover_mime = "image/png"
        cover_href = "images/cover.png"
        if cover_bytes is not None:
            cover_mime, cover_ext = _detect_image_mime_and_ext(cover_bytes, hint_path=cover_hint)
            if cover_mime == "image/svg+xml":
                sanitized_cov = _sanitize_svg_bytes(cover_bytes)
                if sanitized_cov:
                    cover_bytes = sanitized_cov
                else:
                    cover_bytes = None
            if cover_bytes is not None:
                cover_href = f"images/cover{cover_ext}"

        # Track packaged local images referenced by chapter Markdown: key -> (item_id, href, mime, data)
        packaged_images: Dict[str, Tuple[str, str, str, bytes]] = {}
        mermaid_counter = [0]
        base_search_dir = os.path.realpath(os.path.abspath(asset_base_dir)) if asset_base_dir else None

        def _render_and_package_mermaid(mermaid_code: str) -> Optional[Tuple[str, str]]:
            try:
                svg_str = MermaidRenderer.render_svg(mermaid_code, theme="light")
                svg_bytes = _sanitize_svg_bytes(svg_str.encode("utf-8"))
                if not svg_bytes:
                    return None
                mermaid_counter[0] += 1
                idx_m = mermaid_counter[0]
                item_id = f"mermaid_{idx_m:03d}"
                href = f"images/{item_id}.svg"
                key = f"__mermaid__:{item_id}"
                packaged_images[key] = (item_id, href, "image/svg+xml", svg_bytes)
                return (href, "Mermaid diagram")
            except Exception as exc:
                log_suppressed(_logger, "Failed rendering Mermaid diagram for EPUB chapter", exc)
                return None

        def _resolve_and_package_image(raw_src: str) -> str:
            cleaned = _strip_xml_illegal(raw_src).strip()
            if not cleaned or not _is_safe_epub_url(cleaned):
                return ""
            if cleaned.lower().startswith(("http://", "https://")):
                return cleaned
            # Fail closed on local filesystem image reads unless asset_base_dir was explicitly provided
            if not base_search_dir:
                return ""
            cand = cleaned if os.path.isabs(cleaned) else os.path.join(base_search_dir, cleaned)
            try:
                real_cand = os.path.realpath(cand)
                if os.path.commonpath([base_search_dir, real_cand]) != base_search_dir:
                    return ""
            except ValueError:
                return ""
            if not os.path.isfile(real_cand):
                return ""
            if real_cand in packaged_images:
                return packaged_images[real_cand][1]
            try:
                if os.path.getsize(real_cand) > _MAX_EPUB_IMAGE_BYTES:
                    return ""
                with open(real_cand, "rb") as fh:
                    img_bytes = fh.read(_MAX_EPUB_IMAGE_BYTES + 1)
                if len(img_bytes) > _MAX_EPUB_IMAGE_BYTES:
                    return ""
                detected = _detect_strict_image_mime_and_ext(img_bytes)
                if detected is None:
                    return ""
                mime, ext = detected
                if mime == "image/svg+xml":
                    img_bytes = _sanitize_svg_bytes(img_bytes)
                    if not img_bytes:
                        return ""
                idx_num = len(packaged_images) + 1
                item_id = f"img_{idx_num:03d}"
                href = f"images/{item_id}{ext}"
                packaged_images[real_cand] = (item_id, href, mime, img_bytes)
                return href
            except OSError as exc:
                log_suppressed(_logger, f"Could not package EPUB image {real_cand}", exc)
                return ""

        # Collect ordered spine items: (id, href, nav_label, xhtml_content, epub_type)
        spine_docs: List[Tuple[str, str, str, str, str]] = []

        if cover_bytes is not None:
            cover_body = (
                '<section class="cover-page" style="text-align:center; margin:0; padding:0;">'
                f'<img src="{html.escape(cover_href, quote=True)}" alt="Book Cover" style="max-width:100%; height:auto;"/>'
                "</section>"
            )
            spine_docs.append((
                "cover", "cover.xhtml", "Cover",
                cls._wrap_xhtml5("Cover", cover_body, language=language, epub_type="cover"),
                "cover",
            ))

        # Automated Frontmatter
        if fm.get("title_page", True):
            sub_html = f'<p class="book-subtitle">{_xml_escape(subtitle)}</p>' if subtitle else ""
            tp_body = (
                '<section class="frontmatter-page title-page">'
                f"<h1>{_xml_escape(title)}</h1>"
                f"{sub_html}"
                f'<div class="chapter-ornament">{_xml_escape(style_spec["ornament"])}</div>'
                f'<p class="book-author">{_xml_escape(author)}</p>'
                f'<p class="book-publisher">{_xml_escape(publisher)}</p>'
                "</section>"
            )
            spine_docs.append((
                "front_title", "front_title.xhtml", "Title Page",
                cls._wrap_xhtml5("Title Page", tp_body, language=language, epub_type="titlepage"),
                "titlepage",
            ))

        cp_val = fm.get("copyright", True)
        if cp_val:
            cp_text = (
                _strip_xml_illegal(cp_val)
                if isinstance(cp_val, str) and cp_val.strip()
                else f"Copyright © {year_now} {author}. All rights reserved. Published by {publisher}."
            )
            cp_body = (
                '<section class="frontmatter-page copyright-page">'
                "<h2>Copyright</h2>"
                f"<p>{_xml_escape(cp_text)}</p>"
                f"<p>Identifier: {_xml_escape(book_uid)}</p>"
                "</section>"
            )
            spine_docs.append((
                "front_copyright", "front_copyright.xhtml", "Copyright",
                cls._wrap_xhtml5("Copyright", cp_body, language=language, epub_type="copyright-page"),
                "copyright-page",
            ))

        ded_val = fm.get("dedication")
        if ded_val and str(ded_val).strip():
            ded_body = (
                '<section class="frontmatter-page dedication-page">'
                f"<p>{_xml_escape(str(ded_val).strip())}</p>"
                "</section>"
            )
            spine_docs.append((
                "front_dedication", "front_dedication.xhtml", "Dedication",
                cls._wrap_xhtml5("Dedication", ded_body, language=language, epub_type="dedication"),
                "dedication",
            ))

        # Main Chapters
        for idx, ch in enumerate(norm_chapters, 1):
            ch_id = f"chapter_{idx:03d}"
            ch_href = f"{ch_id}.xhtml"
            ch_title = _strip_xml_illegal(ch["title"]) or f"Chapter {idx}"
            ch_sub = _strip_xml_illegal(ch.get("subtitle", ""))
            ch_epi = _strip_xml_illegal(ch.get("epigraph", ""))

            header_parts = [
                '<header class="chapter-header">',
                f'  <div class="chapter-number">Chapter {idx}</div>',
                f'  <div class="chapter-ornament" aria-hidden="true">{_xml_escape(style_spec["ornament"])}</div>',
                f"  <h1>{_xml_escape(ch_title)}</h1>",
            ]
            if ch_sub:
                header_parts.append(f'  <div class="chapter-subtitle">{_xml_escape(ch_sub)}</div>')
            header_parts.append("</header>")
            if ch_epi:
                header_parts.append(f'<blockquote class="epigraph"><p>{_xml_escape(ch_epi)}</p></blockquote>')

            prose_xhtml = _markdown_chapter_to_xhtml(
                ch["content"],
                drop_caps=drop_caps,
                scene_break=scene_break,
                image_resolver=_resolve_and_package_image,
                mermaid_resolver=_render_and_package_mermaid,
            )
            ch_body = f'<section class="chapter" id="{ch_id}">\n' + "\n".join(header_parts) + "\n" + prose_xhtml + "\n</section>"
            spine_docs.append((
                ch_id, ch_href, ch_title,
                cls._wrap_xhtml5(ch_title, ch_body, language=language, epub_type="bodymatter chapter"),
                "chapter",
            ))

        # Automated Backmatter
        ack_val = bm.get("acknowledgments") or bm.get("acknowledgements")
        if ack_val and str(ack_val).strip():
            ack_body = (
                '<section class="backmatter-page acknowledgments">'
                "<h1>Acknowledgments</h1>"
                + _markdown_chapter_to_xhtml(
                    str(ack_val),
                    drop_caps=False,
                    scene_break=scene_break,
                    image_resolver=_resolve_and_package_image,
                    mermaid_resolver=_render_and_package_mermaid,
                )
                + "</section>"
            )
            spine_docs.append((
                "back_acknowledgments", "back_acknowledgments.xhtml", "Acknowledgments",
                cls._wrap_xhtml5("Acknowledgments", ack_body, language=language, epub_type="acknowledgments"),
                "acknowledgments",
            ))

        about_val = bm.get("about_author") or bm.get("about_the_author")
        if about_val and str(about_val).strip():
            about_body = (
                '<section class="backmatter-page about-author">'
                "<h1>About the Author</h1>"
                + _markdown_chapter_to_xhtml(
                    str(about_val),
                    drop_caps=False,
                    scene_break=scene_break,
                    image_resolver=_resolve_and_package_image,
                    mermaid_resolver=_render_and_package_mermaid,
                )
                + "</section>"
            )
            spine_docs.append((
                "back_about_author", "back_about_author.xhtml", "About the Author",
                cls._wrap_xhtml5("About the Author", about_body, language=language, epub_type="afterword"),
                "afterword",
            ))

        # EPUB 3.2 mandates a non-empty spine: synthesize a minimal content document if chapters=[] and frontmatter off
        if not spine_docs:
            empty_body = f'<section class="chapter" id="content_001"><h1>{_xml_escape(title)}</h1></section>'
            spine_docs.append((
                "content_001", "content_001.xhtml", title,
                cls._wrap_xhtml5(title, empty_body, language=language, epub_type="bodymatter"),
                "chapter",
            ))

        # Container XML
        container_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
            "  <rootfiles>\n"
            '    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>\n'
            "  </rootfiles>\n"
            "</container>\n"
        )

        # EPUB 3 nav.xhtml
        nav_items = "\n".join(
            f'      <li><a href="{_xml_escape(href)}">{_xml_escape(label)}</a></li>'
            for _id, href, label, _xhtml, _et in spine_docs
        )
        first_chapter_href = next((href for _id, href, _lbl, _x, et in spine_docs if et == "chapter"), spine_docs[0][1])
        nav_xhtml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            "<!DOCTYPE html>\n"
            '<html xmlns="http://www.w3.org/1999/xhtml" '
            'xmlns:epub="http://www.idpf.org/2007/ops" '
            f'xml:lang="{_xml_escape(language)}" lang="{_xml_escape(language)}">\n'
            "<head>\n"
            '  <meta charset="UTF-8"/>\n'
            "  <title>Table of Contents</title>\n"
            '  <link rel="stylesheet" type="text/css" href="styles.css"/>\n'
            "</head>\n"
            "<body>\n"
            '  <nav epub:type="toc" id="toc">\n'
            "    <h1>Table of Contents</h1>\n"
            "    <ol>\n"
            f"{nav_items}\n"
            "    </ol>\n"
            "  </nav>\n"
            '  <nav epub:type="landmarks" hidden="hidden">\n'
            "    <ol>\n"
            f'      <li><a epub:type="bodymatter" href="{_xml_escape(first_chapter_href)}">Start of Content</a></li>\n'
            "    </ol>\n"
            "  </nav>\n"
            "</body>\n"
            "</html>\n"
        )

        # Legacy EPUB 2 / Kindle toc.ncx retained alongside EPUB 3 nav.xhtml for older e-readers
        ncx_points = "\n".join(
            f'    <navPoint id="navPoint-{order}" playOrder="{order}">\n'
            f"      <navLabel><text>{_xml_escape(label)}</text></navLabel>\n"
            f'      <content src="{_xml_escape(href)}"/>\n'
            "    </navPoint>"
            for order, (_id, href, label, _x, _et) in enumerate(spine_docs, 1)
        )
        toc_ncx = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
            "  <head>\n"
            f'    <meta name="dtb:uid" content="{_xml_escape(book_uid)}"/>\n'
            '    <meta name="dtb:depth" content="1"/>\n'
            '    <meta name="dtb:totalPageCount" content="0"/>\n'
            '    <meta name="dtb:maxPageNumber" content="0"/>\n'
            "  </head>\n"
            f"  <docTitle><text>{_xml_escape(title)}</text></docTitle>\n"
            "  <navMap>\n"
            f"{ncx_points}\n"
            "  </navMap>\n"
            "</ncx>\n"
        )

        # Package OPF 3.0
        manifest_items = [
            '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
            '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
            '    <item id="css" href="styles.css" media-type="text/css"/>',
        ]
        if cover_bytes is not None:
            manifest_items.append(
                f'    <item id="cover-image" href="{_xml_escape(cover_href)}" '
                f'media-type="{_xml_escape(cover_mime)}" properties="cover-image"/>'
            )
        for img_id, img_href, img_mime, _img_bytes in packaged_images.values():
            manifest_items.append(
                f'    <item id="{_xml_escape(img_id)}" href="{_xml_escape(img_href)}" media-type="{_xml_escape(img_mime)}"/>'
            )
        for doc_id, href, _lbl, _x, _et in spine_docs:
            manifest_items.append(
                f'    <item id="{_xml_escape(doc_id)}" href="{_xml_escape(href)}" media-type="application/xhtml+xml"/>'
            )

        spine_items = "\n".join(
            f'    <itemref idref="{_xml_escape(doc_id)}"/>' for doc_id, _href, _lbl, _x, _et in spine_docs
        )

        desc_meta = f"    <dc:description>{_xml_escape(description)}</dc:description>\n" if description else ""
        cover_meta = '    <meta name="cover" content="cover-image"/>\n' if cover_bytes is not None else ""
        content_opf = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="pub-id">\n'
            '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
            f'    <dc:identifier id="pub-id">{_xml_escape(book_uid)}</dc:identifier>\n'
            f"    <dc:title>{_xml_escape(title)}</dc:title>\n"
            f"    <dc:creator>{_xml_escape(author)}</dc:creator>\n"
            f"    <dc:language>{_xml_escape(language)}</dc:language>\n"
            f"    <dc:publisher>{_xml_escape(publisher)}</dc:publisher>\n"
            f"{desc_meta}"
            f'    <meta property="dcterms:modified">{modified_iso}</meta>\n'
            f"{cover_meta}"
            "  </metadata>\n"
            "  <manifest>\n"
            + "\n".join(manifest_items) + "\n"
            "  </manifest>\n"
            '  <spine toc="ncx">\n'
            f"{spine_items}\n"
            "  </spine>\n"
            "</package>\n"
        )

        styles_css = cls.build_stylesheet(style=st_key, drop_caps=drop_caps)

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            # OCF 3.2 Requirement: mimetype MUST be first entry, stored uncompressed, exact ASCII bytes
            mime_info = zipfile.ZipInfo("mimetype")
            mime_info.compress_type = zipfile.ZIP_STORED
            zf.writestr(mime_info, b"application/epub+zip")

            zf.writestr("META-INF/container.xml", container_xml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("OEBPS/content.opf", content_opf.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("OEBPS/nav.xhtml", nav_xhtml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("OEBPS/toc.ncx", toc_ncx.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("OEBPS/styles.css", styles_css.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)

            if cover_bytes is not None:
                comp_type = zipfile.ZIP_DEFLATED if cover_mime == "image/svg+xml" else zipfile.ZIP_STORED
                zf.writestr(f"OEBPS/{cover_href}", cover_bytes, compress_type=comp_type)

            for _img_id, img_href, img_mime, img_bytes in packaged_images.values():
                comp_type = zipfile.ZIP_DEFLATED if img_mime == "image/svg+xml" else zipfile.ZIP_STORED
                zf.writestr(f"OEBPS/{img_href}", img_bytes, compress_type=comp_type)

            for _doc_id, href, _lbl, xhtml_str, _et in spine_docs:
                zf.writestr(f"OEBPS/{href}", xhtml_str.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)

        # Verify-before-overwrite: confirm ZIP integrity and strict XML well-formedness on every XML/XHTML part
        epub_payload = buf.getvalue()
        with zipfile.ZipFile(io.BytesIO(epub_payload), "r") as check_zf:
            bad = check_zf.testzip()
            if bad is not None:
                raise ValueError(f"Generated EPUB failed ZIP integrity check on member: {bad}")
            for member_name in check_zf.namelist():
                if member_name.lower().endswith((".xml", ".opf", ".ncx", ".xhtml", ".svg")):
                    ET.fromstring(check_zf.read(member_name))

        atomic_write_bytes(output_path, epub_payload)
        return output_path

    @classmethod
    def render_book_device_preview_html(
        cls,
        chapters: Union[str, Sequence[Union[Dict[str, Any], Tuple[str, str]]]],
        *,
        device: str = "paperback_6x9",
        style: str = "classic",
        title: str = "Untitled Book",
        author: str = "Author",
        drop_caps: bool = True,
        scene_break: str = "* * *",
        dark: bool = False,
    ) -> str:
        """
        Renders a standalone HTML5 book trim previewer for 'paperback_6x9', 'kindle',
        'tablet', or 'phone' devices with ornamental chapter headers and drop caps.
        """
        dev_key = (device or "paperback_6x9").strip().lower()
        if dev_key not in cls.DEVICES:
            raise ValueError(f"Unsupported book preview device {device!r}; expected one of {sorted(cls.DEVICES)}")
        st_key = (style or "classic").strip().lower()
        if st_key not in cls.STYLES:
            raise ValueError(f"Unsupported EPUB style {style!r}; expected one of {sorted(cls.STYLES)}")

        dev = cls.DEVICES[dev_key]
        st = cls.STYLES[st_key]
        norm_chapters = _normalize_chapters(chapters)
        book_css = cls.build_stylesheet(style=st_key, drop_caps=drop_caps)

        desk_bg = "#0f172a" if dark else "#e2e8f0"
        badge_fg = "#e2e8f0" if dark else "#334155"

        def _preview_mermaid_inline(mermaid_code: str) -> Optional[Tuple[str, str]]:
            try:
                svg_str = MermaidRenderer.render_svg(mermaid_code, theme="light")
                return (svg_str, "Mermaid diagram")
            except Exception as exc:
                log_suppressed(_logger, "Failed rendering Mermaid diagram for EPUB device preview", exc)
                return None

        chapter_sections: List[str] = []
        for idx, ch in enumerate(norm_chapters, 1):
            prose = _markdown_chapter_to_xhtml(
                ch["content"],
                drop_caps=drop_caps,
                scene_break=scene_break,
                mermaid_resolver=_preview_mermaid_inline,
            )
            chapter_sections.append(
                f'<article class="preview-chapter" data-chapter="{idx}">'
                '<header class="chapter-header">'
                f'<div class="chapter-number">Chapter {idx}</div>'
                f'<div class="chapter-ornament">{html.escape(st["ornament"])}</div>'
                f'<h1>{html.escape(ch["title"])}</h1>'
                "</header>"
                f"{prose}"
                "</article>"
            )

        return (
            "<!DOCTYPE html>\n"
            '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            f"<title>{html.escape(title)} — {html.escape(dev['label'])} Preview</title>\n"
            "<style>\n"
            f"{book_css}\n"
            f"html, body {{ background: {desk_bg}; margin: 0; padding: 24px 12px; display: flex; flex-direction: column; align-items: center; }}\n"
            f".device-caption {{ font-family: system-ui, sans-serif; font-size: 12px; font-weight: 600; color: {badge_fg}; margin-bottom: 12px; }}\n"
            f".device-frame {{ background: {dev['bezel_bg']}; padding: {dev['bezel_pad']}; border-radius: {dev['bezel_radius']}; box-shadow: 0 18px 40px rgba(0,0,0,0.32); }}\n"
            f".book-viewport {{ width: {dev['width_px']}px; min-height: {dev['min_height_px']}px; background: {dev['paper_bg']}; color: {dev['ink']}; "
            f"padding: {dev['padding']}; box-sizing: border-box; font-size: {dev['font_size']}; line-height: {dev['line_height']}; border-radius: 3px; }}\n"
            ".running-header { display: flex; justify-content: space-between; font-size: 0.78em; color: #6b7280; letter-spacing: 0.06em; text-transform: uppercase; margin-bottom: 1.4em; }\n"
            ".device-footer { text-align: center; font-size: 0.78em; color: #6b7280; margin-top: 2em; padding-top: 0.8em; border-top: 1px solid #e5e7eb; }\n"
            "</style>\n</head>\n<body>\n"
            f'<div class="device-caption" data-device="{dev_key}" data-style="{st_key}">'
            f'{html.escape(dev["label"])} · {html.escape(st["label"])}</div>\n'
            f'<div class="device-frame device-{dev_key}">\n'
            '  <div class="book-viewport">\n'
            f'    <div class="running-header"><span>{html.escape(author)}</span><span>{html.escape(title)}</span></div>\n'
            + "\n".join(chapter_sections) + "\n"
            f'    <div class="device-footer">{html.escape(dev["footer_hint"])}</div>\n'
            "  </div>\n"
            "</div>\n"
            "</body>\n</html>\n"
        )


def render_book_device_preview_html(
    chapters: Union[str, Sequence[Union[Dict[str, Any], Tuple[str, str]]]],
    *,
    device: str = "paperback_6x9",
    style: str = "classic",
    title: str = "Untitled Book",
    author: str = "Author",
    drop_caps: bool = True,
    scene_break: str = "* * *",
    dark: bool = False,
) -> str:
    """Module-level convenience wrapper for Epub3Exporter.render_book_device_preview_html."""
    return Epub3Exporter.render_book_device_preview_html(
        chapters,
        device=device,
        style=style,
        title=title,
        author=author,
        drop_caps=drop_caps,
        scene_break=scene_break,
        dark=dark,
    )


# =============================================================================
# 2. FOUNTAIN SCREENPLAY PARSER & COURIER 12PT PDF-1.4 EXPORTER
# =============================================================================

@dataclass
class FountainElement:
    """Single parsed element in a Fountain screenplay."""
    type: str  # scene_heading, action, character, dialogue, parenthetical, dual_dialogue, transition, centered, note, section, synopsis, page_break, lyric
    text: str = ""
    scene_number: str = ""
    depth: int = 0
    dual: bool = False
    preserve_case: bool = False
    left: List["FountainElement"] = field(default_factory=list)
    right: List["FountainElement"] = field(default_factory=list)


@dataclass
class FountainDocument:
    """Complete parsed Fountain screenplay AST."""
    title_page: Dict[str, str] = field(default_factory=dict)
    elements: List[FountainElement] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    sections: List[FountainElement] = field(default_factory=list)
    synopses: List[FountainElement] = field(default_factory=list)


class FountainParser:
    """
    Pure-Python clean-room parser for the open Fountain 1.1 screenplay markup format.
    Supports Title Page metadata, Scene Headings, Action, Character cues, Dialogue
    (including Fountain 1.1 double-space continuation), Parentheticals, Dual Dialogue (^),
    Transitions, Centered (>...<), Notes ([[...]]), Sections (#), Synopses (=),
    Page Breaks (===), and Lyrics (~).
    """

    SCENE_HEADING_RE = re.compile(
        r"^(?:INT\.?/EXT\.?|EXT\.?/INT\.?|I/E\.?|INT\.?|EXT\.?|EST\.?)(?:\s|$)",
        re.IGNORECASE,
    )
    SCENE_NUMBER_RE = re.compile(r"\s*#([A-Za-z0-9.\-]+)#\s*$")
    TITLE_KEY_RE = re.compile(r"^([A-Za-z][A-Za-z0-9 _\-]{0,30}):\s*(.*)$")
    NOTE_RE = re.compile(r"\[\[(.*?)\]\]", re.DOTALL)
    STANDARD_TITLE_KEYS = frozenset({
        "title", "credit", "author", "authors", "source", "notes",
        "draft date", "date", "contact", "copyright", "revision",
        "version", "subtitle", "episode", "series",
    })
    TRANSITION_FIRST_LINE_RE = re.compile(
        r"^(?:FADE\s+IN|FADE\s+OUT|IRIS\s+IN|IRIS\s+OUT|INTERCUT|MONTAGE|.*?\bTO):$",
        re.IGNORECASE,
    )

    @classmethod
    def _is_character_cue(cls, line: str, prev_blank: bool, next_line: Optional[str]) -> bool:
        # Fountain 1.1 spec: a character cue must follow a blank line, precede dialogue/parenthetical,
        # and either start with '@' (forced) or be all-uppercase outside parenthetical extensions.
        s = line.strip()
        if not prev_blank or not s or not (next_line and next_line.strip()):
            return False
        if s.startswith("@"):
            return True
        if s.startswith((".", "!", ">", "#", "=", "~")):
            return False
        if cls.SCENE_HEADING_RE.match(s):
            return False
        if s.endswith("TO:") or s in ("FADE IN:", "FADE OUT.", "CUT TO BLACK."):
            return False
        # Strip trailing dual-dialogue caret and parenthetical extensions like (V.O.)
        core = s[:-1].strip() if s.endswith("^") else s
        core_no_ext = re.sub(r"\s*\([^)]*\)\s*", " ", core).strip() if "(" in core else core
        if not core_no_ext:
            return False
        has_alpha = any(ch.isalpha() for ch in core_no_ext)
        return has_alpha and core_no_ext == core_no_ext.upper()

    @classmethod
    def parse(cls, text: str) -> FountainDocument:
        doc = FountainDocument()
        raw = (text or "").replace("\r\n", "\n").replace("\r", "\n")

        # 1. Extract Title Page metadata ONLY if document begins with genuine title-page key: value block
        #    (NEVER swallow standard screenplay transitions like `FADE IN:` or `CUT TO:` on line 1!)
        lines = raw.split("\n")
        body_start_idx = 0
        first_stripped = lines[0].strip() if lines else ""
        if lines and cls.TITLE_KEY_RE.match(lines[0]) and not cls.TRANSITION_FIRST_LINE_RE.match(first_stripped):
            cur_key: Optional[str] = None
            idx = 0
            saw_transition_line = False
            while idx < len(lines):
                ln = lines[idx]
                if not ln.strip():
                    body_start_idx = idx + 1
                    break
                if cls.TRANSITION_FIRST_LINE_RE.match(ln.strip()):
                    saw_transition_line = True
                    break
                m_kv = cls.TITLE_KEY_RE.match(ln)
                if m_kv and not ln.startswith((" ", "\t")):
                    cur_key = m_kv.group(1).strip().lower()
                    val = m_kv.group(2).strip()
                    doc.title_page[cur_key] = val
                elif cur_key is not None and (ln.startswith(("   ", "\t")) or ln.startswith("  ")):
                    extra = ln.strip()
                    if doc.title_page[cur_key]:
                        doc.title_page[cur_key] += "\n" + extra
                    else:
                        doc.title_page[cur_key] = extra
                else:
                    # Not actually a title page block; treat whole text as script body
                    doc.title_page.clear()
                    body_start_idx = 0
                    break
                idx += 1
            else:
                body_start_idx = len(lines)

            # Reject candidate header if it hit a transition or contains zero non-empty metadata values
            has_non_empty_value = any(bool(v.strip()) for v in doc.title_page.values())
            has_known_key = any(k in cls.STANDARD_TITLE_KEYS for k in doc.title_page)
            if saw_transition_line or not has_non_empty_value or (not has_known_key and len(doc.title_page) == 1):
                doc.title_page.clear()
                body_start_idx = 0

        body_lines = lines[body_start_idx:]

        # 2. Extract block / inline [[notes]] while recording them in doc.notes & elements
        cleaned_lines: List[str] = []
        body_str = "\n".join(body_lines)
        # Strip boneyard /* ... */ in strictly O(N) time
        if "/*" in body_str:
            by_parts: List[str] = []
            pos_by = 0
            n_by = len(body_str)
            while pos_by < n_by:
                s_by = body_str.find("/*", pos_by)
                if s_by == -1:
                    by_parts.append(body_str[pos_by:])
                    break
                e_by = body_str.find("*/", s_by + 2)
                if e_by == -1:
                    by_parts.append(body_str[pos_by:])
                    break
                by_parts.append(body_str[pos_by:s_by])
                pos_by = e_by + 2
            body_str = "".join(by_parts)

        # Replace standalone/inline [[notes]] with per-call nonced sentinel tokens in strictly O(N) time
        note_prefix = f"%%FOUNTAIN_NOTE_{secrets.token_hex(6)}_"
        while note_prefix in body_str:
            note_prefix = f"%%FOUNTAIN_NOTE_{secrets.token_hex(6)}_"
        note_tokens: Dict[str, str] = {}
        if "[[" in body_str:
            nt_parts: List[str] = []
            pos_nt = 0
            n_nt = len(body_str)
            while pos_nt < n_nt:
                s_nt = body_str.find("[[", pos_nt)
                if s_nt == -1:
                    nt_parts.append(body_str[pos_nt:])
                    break
                e_nt = body_str.find("]]", s_nt + 2)
                if e_nt == -1:
                    nt_parts.append(body_str[pos_nt:])
                    break
                nt_parts.append(body_str[pos_nt:s_nt])
                note_txt = body_str[s_nt + 2 : e_nt].strip()
                doc.notes.append(note_txt)
                tok = f"{note_prefix}{len(note_tokens)}%%"
                note_tokens[tok] = note_txt
                nt_parts.append(tok)
                pos_nt = e_nt + 2
            body_str = "".join(nt_parts)
        note_tok_re = re.compile(re.escape(note_prefix) + r"\d+%%") if note_tokens else None
        cleaned_lines = body_str.split("\n")

        # 3. Line-by-line screenplay AST parsing
        elements: List[FountainElement] = []
        i = 0
        n = len(cleaned_lines)
        while i < n:
            raw_ln = cleaned_lines[i]
            s = raw_ln.strip()
            prev_blank = (i == 0) or (not cleaned_lines[i - 1].strip())
            next_ln = cleaned_lines[i + 1] if (i + 1) < n else None
            next_blank = (next_ln is None) or (not next_ln.strip())

            if not s:
                i += 1
                continue

            # Standalone note element
            if s in note_tokens:
                elements.append(FountainElement(type="note", text=note_tokens[s]))
                i += 1
                continue

            # Inline note stripping (notes already captured in doc.notes) — strictly O(N) single-pass lookup
            if note_tok_re is not None and note_prefix in s:
                def _pop_inline_note(m: re.Match) -> str:
                    tok = m.group(0)
                    ntxt = note_tokens.get(tok)
                    if ntxt is not None:
                        elements.append(FountainElement(type="note", text=ntxt))
                        return ""
                    return tok

                s = note_tok_re.sub(_pop_inline_note, s).strip()
                if not s:
                    i += 1
                    continue

            # Page break ===
            if s[0] == "=" and len(s) >= 3 and s.strip("=") == "":
                elements.append(FountainElement(type="page_break", text=""))
                i += 1
                continue

            # Section # ...
            if s[0] == "#":
                m_sec = re.match(r"^(#{1,6})\s*(.+)$", s)
                if m_sec:
                    sec_el = FountainElement(type="section", text=m_sec.group(2).strip(), depth=len(m_sec.group(1)))
                    elements.append(sec_el)
                    doc.sections.append(sec_el)
                    i += 1
                    continue

            # Synopsis = ...
            if s.startswith("=") and not s.startswith("==="):
                syn_el = FountainElement(type="synopsis", text=s[1:].strip())
                elements.append(syn_el)
                doc.synopses.append(syn_el)
                i += 1
                continue

            # Centered > ... <
            if s.startswith(">") and s.endswith("<") and len(s) >= 2:
                elements.append(FountainElement(type="centered", text=s[1:-1].strip()))
                i += 1
                continue

            # Forced Transition > ...
            if s.startswith(">") and not s.endswith("<"):
                elements.append(FountainElement(type="transition", text=s[1:].strip()))
                i += 1
                continue

            # Lyric ~ ...
            if s.startswith("~"):
                elements.append(FountainElement(type="lyric", text=s[1:].strip()))
                i += 1
                continue

            # Forced Action ! ...
            if s.startswith("!"):
                elements.append(FountainElement(type="action", text=s[1:].strip()))
                i += 1
                continue

            # Scene Heading (forced .HEADING or INT./EXT.)
            if (s.startswith(".") and len(s) > 1 and not s.startswith("..")) or (prev_blank and cls.SCENE_HEADING_RE.match(s)):
                heading = s[1:].strip() if s.startswith(".") else s
                scene_num = ""
                m_sn = cls.SCENE_NUMBER_RE.search(heading)
                if m_sn:
                    scene_num = m_sn.group(1)
                    heading = heading[:m_sn.start()].strip()
                elements.append(FountainElement(type="scene_heading", text=heading.upper(), scene_number=scene_num))
                i += 1
                continue

            # Standard Transition (UPPERCASE ending in TO: surrounded by blank lines, or FADE OUT.)
            if prev_blank and next_blank and (
                (s.endswith("TO:") and s == s.upper() and any(c.isalpha() for c in s))
                or s in ("FADE IN:", "FADE OUT.", "CUT TO BLACK.")
            ):
                elements.append(FountainElement(type="transition", text=s))
                i += 1
                continue

            # Character + Dialogue / Parenthetical block
            if cls._is_character_cue(s, prev_blank, next_ln):
                forced_char = s.startswith("@")
                raw_char = s[1:].strip() if forced_char else s
                is_dual = raw_char.endswith("^")
                char_name = raw_char[:-1].strip() if is_dual else raw_char

                block: List[FountainElement] = [
                    FountainElement(type="character", text=char_name, dual=is_dual, preserve_case=forced_char)
                ]
                i += 1
                while i < n:
                    d_raw = cleaned_lines[i]
                    d_s = d_raw.strip()
                    if not d_s:
                        # Fountain 1.1: a line of two or more spaces continues the dialogue block
                        if (
                            len(d_raw) >= 2
                            and d_raw.strip(" ") == ""
                            and (i + 1) < n
                            and cleaned_lines[i + 1].strip()
                        ):
                            if block and block[-1].type == "dialogue":
                                block[-1].text += "\n"
                            i += 1
                            continue
                        break
                    # Strip any inline notes captured — strictly O(N) C-speed single-pass strip
                    if note_tok_re is not None and note_prefix in d_s:
                        d_s = note_tok_re.sub("", d_s).strip()
                        if not d_s:
                            i += 1
                            continue
                    if d_s.startswith("(") and d_s.endswith(")"):
                        block.append(FountainElement(type="parenthetical", text=d_s))
                    else:
                        if block and block[-1].type == "dialogue":
                            block[-1].text += "\n" + d_s
                        else:
                            block.append(FountainElement(type="dialogue", text=d_s))
                    i += 1

                if is_dual:
                    # Dual dialogue ('^') retroactively pairs this speaker block side-by-side with the
                    # immediately preceding character/parenthetical/dialogue block (skipping intervening notes).
                    intervening_notes: List[FountainElement] = []
                    while elements and elements[-1].type == "note":
                        intervening_notes.insert(0, elements.pop())
                    left_block: List[FountainElement] = []
                    while elements and elements[-1].type in ("dialogue", "parenthetical", "character"):
                        popped = elements.pop()
                        left_block.insert(0, popped)
                        if popped.type == "character":
                            break
                    elements.extend(intervening_notes)
                    if left_block:
                        elements.append(FountainElement(
                            type="dual_dialogue",
                            text=f"{left_block[0].text} / {char_name}",
                            dual=True,
                            left=left_block,
                            right=block,
                        ))
                    else:
                        elements.extend(block)
                else:
                    elements.extend(block)
                continue

            # Default: Action paragraph (coalesce consecutive non-blank lines)
            action_lines = [s]
            i += 1
            while i < n and cleaned_lines[i].strip():
                nxt = cleaned_lines[i].strip()
                if nxt in note_tokens or nxt.startswith(("#", "=", ">", ".")):
                    break
                if note_tok_re is not None and note_prefix in nxt:
                    nxt = note_tok_re.sub("", nxt).strip()
                if nxt:
                    action_lines.append(nxt)
                i += 1
            elements.append(FountainElement(type="action", text="\n".join(action_lines)))

        doc.elements = elements
        return doc


def _strip_fountain_emphasis(text: str) -> str:
    s = re.sub(r"\*\*\*([^*]+?)\*\*\*", r"\1", text)
    s = re.sub(r"\*\*([^*]+?)\*\*", r"\1", s)
    s = re.sub(r"\*([^*]+?)\*", r"\1", s)
    s = re.sub(r"_([^_]+?)_", r"\1", s)
    return s


def _fountain_inline_html(text: str) -> str:
    s = _xml_escape(text)
    s = re.sub(r"\*\*\*([^*]+?)\*\*\*", r"<strong><em>\1</em></strong>", s)
    s = re.sub(r"\*\*([^*]+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\*([^*]+?)\*", r"<em>\1</em>", s)
    s = re.sub(r"_([^_]+?)_", r"<u>\1</u>", s)
    return s.replace("\n", "<br/>")


def _pdf_safe_text(text: str) -> bytes:
    """Encodes text safely into WinAnsi/cp1252 PDF string literal bytes with escaped parens/backslashes."""
    # Strip C0/C1/DEL control chars so raw newlines/NULs never break PDF content streams
    cleaned = re.sub(r"[\t\r\n]+", " ", _strip_xml_illegal(text))
    # Transliterate Unicode smart punctuation and common non-WinAnsi symbols before cp1252 encoding
    repl = (
        cleaned.replace("\u2014", "--")
        .replace("\u2013", "-")
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2026", "...")
        .replace("\u00a0", " ")
        .replace("\u2212", "-")
        .replace("\u2264", "<=")
        .replace("\u2265", ">=")
        .replace("\u2260", "!=")
        .replace("\u2192", "->")
        .replace("\u2190", "<-")
        .replace("\u2248", "~")
        .replace("\u2022", "*")
    )
    try:
        raw = repl.encode("cp1252")
    except UnicodeEncodeError:
        norm_chars: List[str] = []
        for ch in repl:
            try:
                ch.encode("cp1252")
                norm_chars.append(ch)
            except UnicodeEncodeError:
                decomposed = unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode("ascii")
                norm_chars.append(decomposed if decomposed else "?")
        raw = "".join(norm_chars).encode("cp1252", errors="replace")
    out = bytearray()
    for b in raw:
        if b in (ord("\\"), ord("("), ord(")")):
            out.append(ord("\\"))
        out.append(b)
    return bytes(out)


class FountainExporter:
    """
    Exports parsed Fountain screenplays to:
    1. Formatted Courier 12pt Hollywood screenplay HTML preview.
    2. Valid pure-Python PDF-1.4 standard 1-page-per-minute Courier 12pt screenplay PDF.
    """

    # Industry US Letter Courier 12pt metrics (72 pt = 1 inch, char width = 7.2 pt)
    PAGE_W = 612.0
    PAGE_H = 792.0
    TOP_Y = 720.0        # 1.0 in top margin
    BOTTOM_Y = 72.0      # 1.0 in bottom margin
    LINE_H = 12.0        # 12 pt leading -> 54 lines/page (~1 min/page)
    CHAR_W = 7.2         # Courier 12pt fixed advance

    X_ACTION = 108.0     # 1.5 in left margin
    X_DIALOGUE = 180.0   # 2.5 in left margin
    X_PAREN = 223.0      # 3.1 in left margin
    X_CHAR = 266.0       # 3.7 in left margin
    X_RIGHT_EDGE = 540.0 # 7.5 in (1.0 in right margin)

    @classmethod
    def _ensure_doc(cls, doc_or_text: Union[FountainDocument, str]) -> FountainDocument:
        if isinstance(doc_or_text, FountainDocument):
            return doc_or_text
        return FountainParser.parse(str(doc_or_text or ""))

    @classmethod
    def export_html(
        cls,
        doc_or_text: Union[FountainDocument, str],
        *,
        dark: bool = False,
        include_notes: bool = False,
    ) -> str:
        """Exports a Fountain screenplay to a clean Courier 12pt industry-formatted HTML preview."""
        doc = cls._ensure_doc(doc_or_text)
        desk_bg = "#0f172a" if dark else "#e2e8f0"
        title_str = doc.title_page.get("title", "Screenplay")

        parts: List[str] = []
        if doc.title_page:
            tp_lines = ['<section class="title-page">']
            if doc.title_page.get("title"):
                tp_lines.append(f'<div class="tp-title">{_fountain_inline_html(doc.title_page["title"].upper())}</div>')
            if doc.title_page.get("credit"):
                tp_lines.append(f'<div class="tp-credit">{_fountain_inline_html(doc.title_page["credit"])}</div>')
            if doc.title_page.get("author") or doc.title_page.get("authors"):
                auth = doc.title_page.get("author") or doc.title_page.get("authors") or ""
                tp_lines.append(f'<div class="tp-author">{_fountain_inline_html(auth)}</div>')
            if doc.title_page.get("source"):
                tp_lines.append(f'<div class="tp-source">{_fountain_inline_html(doc.title_page["source"])}</div>')
            footer_meta = []
            for k in ("draft date", "contact", "copyright"):
                if doc.title_page.get(k):
                    footer_meta.append(f'<div>{_fountain_inline_html(doc.title_page[k])}</div>')
            if footer_meta:
                tp_lines.append(f'<div class="tp-footer">{"".join(footer_meta)}</div>')
            tp_lines.append("</section><hr class=\"page-break\"/>")
            parts.append("\n".join(tp_lines))

        def _render_sub_block(items: List[FountainElement]) -> str:
            out_s = []
            for sub in items:
                if sub.type == "character":
                    cls_attr = "dual-character preserve-case" if sub.preserve_case else "dual-character"
                    out_s.append(f'<div class="{cls_attr}">{_fountain_inline_html(sub.text)}</div>')
                elif sub.type == "parenthetical":
                    out_s.append(f'<div class="dual-paren">{_fountain_inline_html(sub.text)}</div>')
                elif sub.type == "dialogue":
                    out_s.append(f'<div class="dual-dialogue-text">{_fountain_inline_html(sub.text)}</div>')
            return "".join(out_s)

        for el in doc.elements:
            if el.type == "scene_heading":
                num_span = f'<span class="scene-num">{html.escape(el.scene_number)}</span> ' if el.scene_number else ""
                parts.append(f'<div class="scene-heading">{num_span}{_fountain_inline_html(el.text)}</div>')
            elif el.type == "action":
                parts.append(f'<div class="action">{_fountain_inline_html(el.text)}</div>')
            elif el.type == "character":
                cls_attr = "character preserve-case" if el.preserve_case else "character"
                parts.append(f'<div class="{cls_attr}">{_fountain_inline_html(el.text)}</div>')
            elif el.type == "parenthetical":
                parts.append(f'<div class="parenthetical">{_fountain_inline_html(el.text)}</div>')
            elif el.type == "dialogue":
                parts.append(f'<div class="dialogue">{_fountain_inline_html(el.text)}</div>')
            elif el.type == "dual_dialogue":
                parts.append(
                    '<div class="dual-dialogue">'
                    f'<div class="dual-col">{_render_sub_block(el.left)}</div>'
                    f'<div class="dual-col">{_render_sub_block(el.right)}</div>'
                    "</div>"
                )
            elif el.type == "transition":
                parts.append(f'<div class="transition">{_fountain_inline_html(el.text)}</div>')
            elif el.type == "centered":
                parts.append(f'<div class="centered">{_fountain_inline_html(el.text)}</div>')
            elif el.type == "lyric":
                parts.append(f'<div class="lyric">{_fountain_inline_html(el.text)}</div>')
            elif el.type == "page_break":
                parts.append('<hr class="page-break"/>')
            elif el.type == "note" and include_notes:
                parts.append(f'<div class="note">[[{_fountain_inline_html(el.text)}]]</div>')
            elif el.type == "section" and include_notes:
                parts.append(f'<div class="section">{"#" * max(1, el.depth)} {_fountain_inline_html(el.text)}</div>')
            elif el.type == "synopsis" and include_notes:
                parts.append(f'<div class="synopsis">= {_fountain_inline_html(el.text)}</div>')

        return (
            "<!DOCTYPE html>\n"
            '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            f"<title>{html.escape(title_str)} — Fountain Screenplay</title>\n"
            "<style>\n"
            f"body {{ background: {desk_bg}; margin: 0; padding: 24px 12px; display: flex; justify-content: center; }}\n"
            ".screenplay-page { width: 8.5in; min-height: 11in; background: #ffffff; color: #111827; "
            "font-family: 'Courier Prime', 'Courier New', Courier, monospace; font-size: 12pt; line-height: 1.05; "
            "padding: 1in 1in 1in 1.5in; box-sizing: border-box; box-shadow: 0 10px 30px rgba(0,0,0,0.22); }\n"
            ".title-page { text-align: center; padding: 2.2in 0 1.4in 0; }\n"
            ".tp-title { font-weight: bold; text-decoration: underline; margin-bottom: 18pt; }\n"
            ".tp-credit, .tp-author, .tp-source { margin-bottom: 12pt; }\n"
            ".tp-footer { text-align: left; margin-top: 2in; font-size: 11pt; }\n"
            ".scene-heading { font-weight: bold; text-transform: uppercase; margin: 18pt 0 10pt 0; }\n"
            ".action { margin: 0 0 12pt 0; }\n"
            ".character { margin: 12pt 0 0 2.2in; text-transform: uppercase; }\n"
            ".preserve-case { text-transform: none !important; }\n"
            ".parenthetical { margin: 0 0 0 1.6in; width: 2.2in; }\n"
            ".dialogue { margin: 0 0 10pt 1.0in; width: 3.5in; }\n"
            ".dual-dialogue { display: flex; gap: 0.4in; margin: 12pt 0; }\n"
            ".dual-col { flex: 1; }\n"
            ".dual-character { text-align: center; text-transform: uppercase; margin-bottom: 2pt; }\n"
            ".dual-paren { text-align: center; font-style: italic; }\n"
            ".transition { text-align: right; text-transform: uppercase; margin: 12pt 0; }\n"
            ".centered { text-align: center; margin: 12pt 0; }\n"
            ".lyric { font-style: italic; margin: 6pt 0 6pt 1.0in; }\n"
            ".note { background: #fef3c7; color: #92400e; padding: 4px 8px; margin: 8pt 0; font-size: 10pt; }\n"
            ".page-break { border: none; border-top: 1px dashed #94a3b8; margin: 24pt 0; }\n"
            "</style>\n</head>\n<body>\n"
            '<div class="screenplay-page">\n'
            + "\n".join(parts) + "\n"
            "</div>\n</body>\n</html>\n"
        )

    @classmethod
    def _layout_pages(
        cls,
        doc: FountainDocument,
        *,
        include_title_page: bool = True,
    ) -> List[List[Tuple[float, float, str, str]]]:
        """
        Lays out screenplay elements into exact Courier 12pt PDF pages.
        Each page is a list of `(x, y, font_key, text)` drawing instructions.
        Font keys: 'F1'=Courier, 'F2'=Courier-Bold, 'F3'=Courier-Oblique.
        """
        pages: List[List[Tuple[float, float, str, str]]] = []

        # Optional Title Page (unnumbered, standard WGA layout)
        if include_title_page and doc.title_page:
            tp_ops: List[Tuple[float, float, str, str]] = []
            y_center = 504.0  # ~4 inches from top
            for key, font_k, uppercase in (
                ("title", "F2", True),
                ("credit", "F1", False),
                ("author", "F1", False),
                ("authors", "F1", False),
                ("source", "F1", False),
            ):
                val = doc.title_page.get(key)
                if not val:
                    continue
                for line in str(val).split("\n"):
                    txt = _strip_fountain_emphasis(line.strip())
                    if uppercase:
                        txt = txt.upper()
                    x_pos = max(cls.X_ACTION, (cls.PAGE_W - len(txt) * cls.CHAR_W) / 2.0)
                    tp_ops.append((x_pos, y_center, font_k, txt))
                    y_center -= cls.LINE_H
                y_center -= cls.LINE_H

            y_bot = 144.0
            for key in ("draft date", "contact", "copyright"):
                val = doc.title_page.get(key)
                if not val:
                    continue
                for line in str(val).split("\n"):
                    txt = _strip_fountain_emphasis(line.strip())
                    tp_ops.append((cls.X_ACTION, y_bot, "F1", txt))
                    y_bot -= cls.LINE_H
                y_bot -= cls.LINE_H * 0.5

            if tp_ops:
                pages.append(tp_ops)

        # Script body pages
        cur_page: List[Tuple[float, float, str, str]] = []
        y = cls.TOP_Y
        script_page_num = 1

        def _new_script_page():
            nonlocal cur_page, y, script_page_num
            if cur_page:
                pages.append(cur_page)
            cur_page = []
            script_page_num += 1
            y = cls.TOP_Y
            # Academy/WGA convention: page numbers top-right starting on page 2
            num_txt = f"{script_page_num}."
            cur_page.append((cls.X_RIGHT_EDGE - len(num_txt) * cls.CHAR_W, cls.PAGE_H - 36.0, "F1", num_txt))

        def _ensure_space(lines_needed: int):
            if y - (lines_needed * cls.LINE_H) < cls.BOTTOM_Y and cur_page:
                _new_script_page()

        def _draw_wrapped(text: str, x: float, width_chars: int, font_k: str = "F1", blank_after: int = 0):
            nonlocal y
            clean = _strip_fountain_emphasis(text)
            wrapped_lines: List[str] = []
            for raw_l in clean.split("\n"):
                wl = textwrap.wrap(raw_l, width=width_chars, break_long_words=True) or [""]
                wrapped_lines.extend(wl)
            for wl in wrapped_lines:
                if y < cls.BOTTOM_Y:
                    _new_script_page()
                cur_page.append((x, y, font_k, wl))
                y -= cls.LINE_H
            y -= blank_after * cls.LINE_H

        for el in doc.elements:
            if el.type in ("note", "section", "synopsis"):
                continue  # Non-printing screenplay markup

            if el.type == "page_break":
                if cur_page:
                    _new_script_page()
                continue

            if el.type == "scene_heading":
                _ensure_space(3)
                if cur_page and y < cls.TOP_Y:
                    y -= cls.LINE_H
                label = f"{el.scene_number}  {el.text}" if el.scene_number else el.text
                _draw_wrapped(label.upper(), cls.X_ACTION, 60, font_k="F2", blank_after=1)

            elif el.type == "action":
                _draw_wrapped(el.text, cls.X_ACTION, 60, font_k="F1", blank_after=1)

            elif el.type == "character":
                _ensure_space(3)
                char_txt = el.text if el.preserve_case else el.text.upper()
                _draw_wrapped(char_txt, cls.X_CHAR, 38, font_k="F1", blank_after=0)

            elif el.type == "parenthetical":
                _draw_wrapped(el.text, cls.X_PAREN, 25, font_k="F1", blank_after=0)

            elif el.type == "dialogue":
                _draw_wrapped(el.text, cls.X_DIALOGUE, 35, font_k="F1", blank_after=1)

            elif el.type == "dual_dialogue":
                def _flatten_dual_col(items: List[FountainElement]) -> List[Tuple[str, str, int]]:
                    # (text, font, extra_indent_pt)
                    col_rows: List[Tuple[str, str, int]] = []
                    for sub in items:
                        clean = _strip_fountain_emphasis(sub.text)
                        if sub.type == "character":
                            c_label = clean if sub.preserve_case else clean.upper()
                            col_rows.append((c_label, "F1", 36))
                        elif sub.type == "parenthetical":
                            for wl in (textwrap.wrap(clean, width=20) or [clean]):
                                col_rows.append((wl, "F1", 18))
                        elif sub.type == "dialogue":
                            for raw_l in clean.split("\n"):
                                for wl in (textwrap.wrap(raw_l, width=24) or [""]):
                                    col_rows.append((wl, "F1", 0))
                    return col_rows

                # Side-by-side dual dialogue columns: left block starts at 118 pt, right block at 338 pt
                left_rows = _flatten_dual_col(el.left)
                right_rows = _flatten_dual_col(el.right)
                max_rows = max(len(left_rows), len(right_rows))
                _ensure_space(max_rows + 1)
                for r_i in range(max_rows):
                    if y < cls.BOTTOM_Y:
                        _new_script_page()
                    if r_i < len(left_rows):
                        txt_l, fk_l, ind_l = left_rows[r_i]
                        cur_page.append((118.0 + ind_l, y, fk_l, txt_l))
                    if r_i < len(right_rows):
                        txt_r, fk_r, ind_r = right_rows[r_i]
                        cur_page.append((338.0 + ind_r, y, fk_r, txt_r))
                    y -= cls.LINE_H
                y -= cls.LINE_H

            elif el.type == "transition":
                _ensure_space(2)
                txt = _strip_fountain_emphasis(el.text).upper()
                x_tr = max(396.0, cls.X_RIGHT_EDGE - len(txt) * cls.CHAR_W)
                if y < cls.BOTTOM_Y:
                    _new_script_page()
                cur_page.append((x_tr, y, "F1", txt))
                y -= 2 * cls.LINE_H

            elif el.type == "centered":
                for raw_l in _strip_fountain_emphasis(el.text).split("\n"):
                    for wl in (textwrap.wrap(raw_l, width=56) or [""]):
                        if y < cls.BOTTOM_Y:
                            _new_script_page()
                        x_c = max(cls.X_ACTION, cls.X_ACTION + (432.0 - len(wl) * cls.CHAR_W) / 2.0)
                        cur_page.append((x_c, y, "F1", wl))
                        y -= cls.LINE_H
                y -= cls.LINE_H

            elif el.type == "lyric":
                _draw_wrapped(el.text, cls.X_DIALOGUE, 38, font_k="F3", blank_after=1)

        if cur_page or not pages:
            pages.append(cur_page)

        return pages

    @classmethod
    def estimate_page_count(
        cls,
        doc_or_text: Union[FountainDocument, str],
        *,
        include_title_page: bool = False,
    ) -> int:
        """Estimates screenplay length in standard 1-page-per-minute Courier 12pt pages."""
        doc = cls._ensure_doc(doc_or_text)
        return len(cls._layout_pages(doc, include_title_page=include_title_page))

    @classmethod
    def build_screenplay_pdf_bytes(
        cls,
        doc_or_text: Union[FountainDocument, str],
        *,
        include_title_page: bool = True,
    ) -> Tuple[bytes, int]:
        """Builds a valid pure-Python PDF-1.4 document with Courier 12pt standard screenplay layout."""
        doc = cls._ensure_doc(doc_or_text)
        pages = cls._layout_pages(doc, include_title_page=include_title_page)

        # PDF object ID allocation:
        # 1: Catalog
        # 2: Pages
        # 3: Font F1 (Courier)
        # 4: Font F2 (Courier-Bold)
        # 5: Font F3 (Courier-Oblique)
        # 6: Info dict
        # 7..(6+2*N): alternating Content stream & Page dict per page
        objects: List[Tuple[int, bytes]] = []

        font_f1 = b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"
        font_f2 = b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold /Encoding /WinAnsiEncoding >>"
        font_f3 = b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Oblique /Encoding /WinAnsiEncoding >>"

        title_meta = _pdf_safe_text(doc.title_page.get("title", "Screenplay"))
        author_meta = _pdf_safe_text(doc.title_page.get("author", doc.title_page.get("authors", "")))
        info_obj = (
            b"<< /Title (" + title_meta + b") /Author (" + author_meta
            + b") /Creator (Multi-Writer Fountain Screenplay Engine) >>"
        )

        page_obj_ids: List[int] = []
        page_pairs: List[Tuple[int, bytes, int, bytes]] = []
        next_id = 7
        for ops in pages:
            content_id = next_id
            page_id = next_id + 1
            next_id += 2
            page_obj_ids.append(page_id)

            stream_lines = [b"BT"]
            cur_font = None
            for x_pt, y_pt, fk, txt in ops:
                if fk != cur_font:
                    stream_lines.append(f"/{fk} 12 Tf".encode("ascii"))
                    cur_font = fk
                safe_bytes = _pdf_safe_text(txt)
                stream_lines.append(
                    f"1 0 0 1 {x_pt:.2f} {y_pt:.2f} Tm (".encode("ascii") + safe_bytes + b") Tj"
                )
            stream_lines.append(b"ET\n")
            stream_data = b"\n".join(stream_lines)
            content_obj = (
                f"<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
                + stream_data
                + b"endstream"
            )
            page_obj = (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {int(cls.PAGE_W)} {int(cls.PAGE_H)}] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
            ).encode("ascii")
            page_pairs.append((content_id, content_obj, page_id, page_obj))

        kids_ref = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
        catalog_obj = b"<< /Type /Catalog /Pages 2 0 R >>"
        pages_obj = f"<< /Type /Pages /Kids [ {kids_ref} ] /Count {len(page_obj_ids)} >>".encode("ascii")

        objects.append((1, catalog_obj))
        objects.append((2, pages_obj))
        objects.append((3, font_f1))
        objects.append((4, font_f2))
        objects.append((5, font_f3))
        objects.append((6, info_obj))
        for c_id, c_obj, p_id, p_obj in page_pairs:
            objects.append((c_id, c_obj))
            objects.append((p_id, p_obj))

        # Assemble PDF-1.4 byte stream: binary comment line flags 8-bit content; xref uses exact 10-digit offsets
        buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets: Dict[int, int] = {}
        for obj_id, obj_body in objects:
            offsets[obj_id] = len(buf)
            buf.extend(f"{obj_id} 0 obj\n".encode("ascii"))
            buf.extend(obj_body)
            buf.extend(b"\nendobj\n")

        xref_offset = len(buf)
        total_objs = len(objects) + 1
        buf.extend(f"xref\n0 {total_objs}\n".encode("ascii"))
        buf.extend(b"0000000000 65535 f \n")
        for obj_id in range(1, total_objs):
            buf.extend(f"{offsets[obj_id]:010d} 00000 n \n".encode("ascii"))

        buf.extend(
            f"trailer\n<< /Size {total_objs} /Root 1 0 R /Info 6 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n".encode("ascii")
        )
        return bytes(buf), len(pages)

    @classmethod
    def export_screenplay_pdf(
        cls,
        doc_or_text: Union[FountainDocument, str],
        output_path: str,
        *,
        include_title_page: bool = True,
    ) -> str:
        """Writes a standard 1-page-per-minute Courier 12pt screenplay PDF to `output_path` atomically."""
        if not output_path.lower().endswith(".pdf"):
            output_path += ".pdf"
        pdf_bytes, _page_count = cls.build_screenplay_pdf_bytes(
            doc_or_text,
            include_title_page=include_title_page,
        )
        atomic_write_bytes(output_path, pdf_bytes)
        return output_path
