r"""
Multi-Writer — PodiumStage: Pure-Python MIT OOXML `.pptx` Export & Import Engine
==============================================================================
Module:       multi_writer.export.pptx_export
Layer:        Exporters — PodiumStage (ISO/IEC 29500 `.pptx`)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (`base64`, `dataclasses`, `datetime`, `html`,
              `io`, `os`, `re`, `struct`, `tempfile`, `typing`,
              `xml.etree.ElementTree`, `zipfile`, `zlib`); optional
              `multiwriter.docx_engine.svg_vector`, `mermaid_renderer`

Purpose:
    Provides PodiumStage's zero-dependency ISO/IEC 29500 PresentationML (`.pptx`)
    deck compiler, Markdown <-> Slides converter, and `.pptx` importer with 6
    layouts, 3 themes, 16:9/4:3 ratios, `<a:tbl>` tables, speaker notes, and
    paired 600-DPI PNG + native `<asvg:svgBlip>` vector SVG embedding.

Security & Rootless Invariants:
    - Pure-stdlib offline XML emitter sanitizing XML 1.0 control bytes,
      enforcing `os.path.realpath` containment on local images when `base_dir`
      is given, writing atomically via AnchorWAL `atomic_write_bytes`, and
      logging all recoverable fallbacks via `log_suppressed`.

Key Exports:
    - `ASVG_NS`, `A_NS`, `P14_NS`, `P_NS`, `R_NS`, `SVG_CONTENT_TYPE`,
      `SVG_EXT_URI`, `VALID_LAYOUTS`, `VALID_TRANSITIONS`
    - `SlideItem`, `PptxExporter`
"""

from __future__ import annotations

import base64
import datetime
import html as html_mod
import io
import os
import posixpath
import re
import struct
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import zlib
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape as xml_escape

from ..analysis.grammar import (
    DEFAULT_ENGLISH_LOCALE,
    SUPPORTED_ENGLISH_LOCALES,
    normalize_english_locale,
)
from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write_bytes

_logger = get_logger("export.pptx_export")


# ==============================================================================
# OOXML Namespaces & Constants
# ==============================================================================

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
P14_NS = "http://schemas.microsoft.com/office/powerpoint/2010/main"
ASVG_NS = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
DC_NS = "http://purl.org/dc/elements/1.1/"
DCTERMS_NS = "http://purl.org/dc/terms/"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
EP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
VT_NS = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"

REL_OFFICE_DOC = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
REL_CORE_PROPS = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
REL_EXT_PROPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties"
REL_SLIDE_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster"
REL_SLIDE_LAYOUT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
REL_NOTES_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster"
REL_NOTES_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide"
REL_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
REL_THEME = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"
REL_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"

SVG_EXT_URI = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"
SVG_CONTENT_TYPE = "image/svg+xml"

EMU_PER_INCH = 914400
ASPECT_DIMENSIONS_EMU: Dict[str, Tuple[int, int, str]] = {
    # 13.333333 in x 7.5 in (PowerPoint 2016+ standard 16:9 widescreen)
    "16:9": (12192000, 6858000, "custom"),
    # 10.0 in x 7.5 in (Standard 4:3)
    "4:3": (9144000, 6858000, "screen4x3"),
}

VALID_LAYOUTS: Tuple[str, ...] = (
    "title",
    "title_content",
    "two_column",
    "figure",
    "table",
    "blank",
)

VALID_TRANSITIONS: Tuple[str, ...] = (
    "none",
    "fade",
    "push",
    "wipe",
    "cut",
    "split",
)

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"
_MAX_PPTX_IMAGE_BYTES = 50 * 1024 * 1024
_SUPPORTED_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".svg"})
_REMOTE_URI_PREFIXES = ("http://", "https://", "data:", "file://", "ftp://")
_XML_ILLEGAL_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\ud800-\udfff\ufffe\uffff]"
)
_XML_XXE_RE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_XML_XXE_TEXT_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


def _assert_no_xml_xxe(xml_bytes: bytes, member_name: str = "XML") -> None:
    """Fail-closed guard blocking XML <!DOCTYPE / <!ENTITY (XXE & Billion-Laughs) across UTF-8/16/32 + NUL-stripped bytes."""
    if not xml_bytes:
        return
    if _XML_XXE_RE.search(xml_bytes):
        raise ValueError(
            f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in PPTX member {member_name!r}."
        )
    if b"\x00" in xml_bytes and _XML_XXE_RE.search(xml_bytes.replace(b"\x00", b"")):
        raise ValueError(
            f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in PPTX member {member_name!r}."
        )
    for enc in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
        if _XML_XXE_TEXT_RE.search(xml_bytes.decode(enc, errors="replace")):
            raise ValueError(
                f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in PPTX member {member_name!r}."
            )
        if enc.startswith("utf-16") and len(xml_bytes) > 1:
            if _XML_XXE_TEXT_RE.search(xml_bytes[1:].decode(enc, errors="replace")):
                raise ValueError(
                    f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in PPTX member {member_name!r}."
                )

_FENCE_OPEN_RE = re.compile(r"^[ \t]*(?P<fence>`{3,}|~{3,})[ \t]*(?P<lang>[^\s`~]*)[ \t]*$")
_SLIDE_RULE_RE = re.compile(r"^[ \t]*---+[ \t]*$")
_HEADING_RE = re.compile(r"^[ \t]*(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_LAYOUT_COMMENT_RE = re.compile(r"<!--\s*layout\s*:\s*([a-zA-Z0-9_\-]+)\s*-->", re.IGNORECASE)
_TRANSITION_COMMENT_RE = re.compile(
    r"<!--\s*transition\s*:\s*([a-zA-Z0-9_\-]+)(?:\s+(\d+)\s*ms)?\s*-->",
    re.IGNORECASE,
)
_BULLET_REVEAL_COMMENT_RE = re.compile(
    r"<!--\s*bullet[_\s-]?reveal\s*:\s*(true|false|1|0|yes|no)\s*-->",
    re.IGNORECASE,
)
_NOTES_COMMENT_RE = re.compile(r"<!--\s*(?:speaker\s+)?notes?\s*:(.*?)-->", re.IGNORECASE | re.DOTALL)
_NOTE_LINE_RE = re.compile(r"^[ \t]*(?:>[ \t]*)?(?:Speaker[ \t]+)?Notes?[ \t]*:[ \t]*(.*)$", re.IGNORECASE)
_MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\n]+)\)")
_TABLE_SEP_RE = re.compile(r"^[ \t]*\|?(?:[ \t]*:?-{2,}:?[ \t]*\|)+[ \t]*:?-{2,}:?[ \t]*\|?[ \t]*$")
_BULLET_LINE_RE = re.compile(r"^([ \t]*)[-*+][ \t]+(.*)$")
_ORDERED_LINE_RE = re.compile(r"^([ \t]*)\d+[.)][ \t]+(.*)$")
_COL_SPLIT_RE = re.compile(r"(?m)^[ \t]*(?:<!--\s*col(?:umn)?\s*-->|:::[ \t]*col(?:umn)?[ \t]*|\|\|\|)[ \t]*$", re.IGNORECASE)
_INLINE_TOKEN_RE = re.compile(
    r"(`[^`\n]+`|\*\*\*[^*\n]+?\*\*\*|\*\*[^*\n]+?\*\*|(?<![A-Za-z0-9_])__[^_\n]+?__(?![A-Za-z0-9_])|"
    r"\*[^*\n]+?\*|(?<![A-Za-z0-9_])_[^_\n]+?_(?![A-Za-z0-9_])|\[[^\]]+\]\([^)]+\))"
)


# ==============================================================================
# Shared Data Model
# ==============================================================================

@dataclass
class SlideItem:
    """Structured representation of a single presentation slide."""

    title: str
    body_markdown: str = ""
    speaker_notes: str = ""
    layout: str = "title_content"  # "title" | "title_content" | "two_column" | "figure" | "table" | "blank"
    image_path: str = ""
    table_data: Optional[List[List[str]]] = None
    subtitle: str = ""
    transition: str = "none"  # "none" | "fade" | "push" | "wipe" | "cut" | "split"
    transition_ms: int = 500
    bullet_reveal: bool = False

    def __post_init__(self) -> None:
        self.title = str(self.title or "")
        self.body_markdown = str(self.body_markdown or "")
        self.speaker_notes = str(self.speaker_notes or "")
        layout_norm = str(self.layout or "title_content").strip().lower()
        self.layout = layout_norm if layout_norm in VALID_LAYOUTS else "title_content"
        self.image_path = str(self.image_path or "").strip()
        self.subtitle = str(self.subtitle or "")
        if self.table_data is not None:
            self.table_data = [
                [str(cell) for cell in row]
                for row in self.table_data
                if isinstance(row, (list, tuple))
            ]
        trans_norm = str(self.transition or "none").strip().lower()
        self.transition = trans_norm if trans_norm in VALID_TRANSITIONS else "none"
        try:
            ms_val = int(self.transition_ms)
        except (TypeError, ValueError) as exc:
            log_suppressed(_logger, "Invalid slide transition_ms coerced to 500", exc)
            ms_val = 500
        self.transition_ms = max(100, min(10000, ms_val))
        self.bullet_reveal = bool(self.bullet_reveal)


# ==============================================================================
# Low-Level XML, Image & Path Safety Helpers
# ==============================================================================

def _clean_xml_text(value: Any) -> str:
    """Strip XML 1.0 illegal control characters from arbitrary string values."""
    if value is None:
        return ""
    return _XML_ILLEGAL_RE.sub("", str(value))


def _xesc(value: Any) -> str:
    """Escape XML text safely after stripping illegal control bytes."""
    return xml_escape(_clean_xml_text(value))


def _xattr(value: Any) -> str:
    """Escape XML attribute value safely (including quotes)."""
    return xml_escape(_clean_xml_text(value), {'"': "&quot;", "'": "&apos;"})


def _hex6(color: str, fallback: str = "1E293B") -> str:
    """Normalize a hex color string to 6 uppercase hex digits (without `#`)."""
    raw = str(color or "").strip().lstrip("#")
    if len(raw) == 3 and all(c in "0123456789abcdefABCDEF" for c in raw):
        raw = "".join(c * 2 for c in raw)
    if len(raw) == 6 and all(c in "0123456789abcdefABCDEF" for c in raw):
        return raw.upper()
    return fallback


def _is_within_root(candidate_path: str, root_dir: str) -> bool:
    """Return True iff `candidate_path` resolves (following symlinks) inside `root_dir`."""
    if not candidate_path or not root_dir or "\x00" in candidate_path:
        return False
    try:
        real_root = os.path.realpath(os.path.abspath(root_dir))
        real_cand = os.path.realpath(os.path.abspath(candidate_path))
        return os.path.commonpath([real_root, real_cand]) == real_root
    except (ValueError, OSError) as exc:
        log_suppressed(_logger, f"PPTX path containment check failed for {candidate_path!r}", exc)
        return False


def _make_minimal_png_bytes(width: int = 320, height: int = 200, rgb: Tuple[int, int, int] = (241, 245, 249)) -> bytes:
    """Create a valid pure-Python RGB PNG image (zero external deps fallback)."""
    w = max(16, min(int(width), 1200))
    h = max(16, min(int(height), 1200))
    r, g, b = (max(0, min(255, int(c))) for c in rgb)
    border_rgb = (max(0, r - 60), max(0, g - 60), max(0, b - 40))

    raw_rows = bytearray()
    top_bottom = bytes(border_rgb) * w
    mid_row = bytes(border_rgb) * 2 + bytes((r, g, b)) * max(0, w - 4) + bytes(border_rgb) * 2
    for y in range(h):
        raw_rows.append(0)  # PNG filter type 0 (None)
        if y < 2 or y >= h - 2:
            raw_rows.extend(top_bottom)
        else:
            raw_rows.extend(mid_row)

    def _chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return _PNG_MAGIC + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _probe_image_dimensions(img_bytes: bytes, ext: str) -> Tuple[int, int]:
    """Read pixel `(width, height)` from PNG/JPEG/SVG bytes with stdlib-only parsing."""
    ext_low = ext.lower().lstrip(".")
    try:
        if ext_low == "png" and len(img_bytes) >= 24 and img_bytes[:8] == _PNG_MAGIC:
            w, h = struct.unpack(">II", img_bytes[16:24])
            if w > 0 and h > 0:
                return int(w), int(h)
        if ext_low in ("jpg", "jpeg") and img_bytes[:3] == _JPEG_MAGIC:
            idx = 2
            n = len(img_bytes)
            while idx + 4 < n:
                while idx < n and img_bytes[idx] == 0xFF:
                    idx += 1
                if idx >= n:
                    break
                marker = img_bytes[idx]
                idx += 1
                if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                    continue
                if idx + 2 > n:
                    break
                seg_len = struct.unpack(">H", img_bytes[idx : idx + 2])[0]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    if idx + 7 <= n:
                        h, w = struct.unpack(">HH", img_bytes[idx + 3 : idx + 7])
                        if w > 0 and h > 0:
                            return int(w), int(h)
                    break
                if seg_len < 2:
                    break
                idx += seg_len
        if ext_low == "svg":
            root = ET.fromstring(img_bytes)
            vb = root.attrib.get("viewBox") or root.attrib.get("viewbox")
            if vb:
                parts = [float(p) for p in vb.replace(",", " ").split()[:4]]
                if len(parts) == 4 and parts[2] > 0 and parts[3] > 0:
                    return max(1, int(round(parts[2]))), max(1, int(round(parts[3])))
            w_m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)", root.attrib.get("width", ""))
            h_m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)", root.attrib.get("height", ""))
            if w_m and h_m and float(w_m.group(1)) > 0 and float(h_m.group(1)) > 0:
                return max(1, int(round(float(w_m.group(1))))), max(1, int(round(float(h_m.group(1)))))
    except Exception as exc:
        log_suppressed(_logger, f"Failed probing dimensions for .{ext_low} image; using 16:10 default", exc)
    return 960, 600


def _fit_box_emu(
    img_w: int,
    img_h: int,
    box_x: int,
    box_y: int,
    box_w: int,
    box_h: int,
) -> Tuple[int, int, int, int]:
    """Fit `(img_w, img_h)` proportionally inside `(box_x, box_y, box_w, box_h)` centered."""
    iw = max(1.0, float(img_w))
    ih = max(1.0, float(img_h))
    bw = max(1.0, float(box_w))
    bh = max(1.0, float(box_h))
    scale = min(bw / iw, bh / ih)
    final_w = max(EMU_PER_INCH // 2, int(round(iw * scale)))
    final_h = max(EMU_PER_INCH // 2, int(round(ih * scale)))
    off_x = box_x + max(0, (box_w - final_w) // 2)
    off_y = box_y + max(0, (box_h - final_h) // 2)
    return off_x, off_y, final_w, final_h


def _read_valid_svg_bytes(svg_path: str) -> Optional[bytes]:
    """Read, validate, and strictly sanitize an `.svg` file via fail-closed multi-encoding XXE + unified SVG sanitizer."""
    try:
        if not svg_path or not os.path.isfile(svg_path):
            return None
        fsize = os.path.getsize(svg_path)
        if fsize <= 0 or fsize > _MAX_PPTX_IMAGE_BYTES:
            return None
        with open(svg_path, "rb") as fh:
            raw = fh.read(_MAX_PPTX_IMAGE_BYTES + 1)
        if len(raw) > _MAX_PPTX_IMAGE_BYTES:
            return None
        # Fail-closed multi-encoding XXE / DTD / ENTITY rejection (UTF-8, UTF-16LE/BE, UTF-32LE/BE, NUL-stripped)
        _assert_no_xml_xxe(raw, os.path.basename(svg_path))
        # Delegate to the unified hardened SVG sanitizer (blocks SMIL, <script>, <foreignObject>,
        # <handler>/<listener>, on*, CSS escapes/comments, src()/image()/image-set()/cross-fade()/element(),
        # and external url(...)/href across all presentation attributes and resource tags).
        from .odt_export import _sanitize_odt_svg_bytes

        cleaned = _sanitize_odt_svg_bytes(raw)
        if not cleaned:
            return None
        # Unconditionally strip any <style>, foreign-namespace elements, and base/manifest/profile/background attrs
        root = ET.fromstring(cleaned)
        svg_ns = "http://www.w3.org/2000/svg"
        root_ns = root.tag[1 : root.tag.find("}")] if root.tag.startswith("{") and "}" in root.tag else ""
        local_root = root.tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower()
        if local_root != "svg" or (root_ns and root_ns != svg_ns):
            return None
        removed_nodes = False
        _pptx_blocked_attrs = frozenset({"base", "manifest", "profile", "background"})

        def _strip_style_and_foreign(el: ET.Element) -> None:
            nonlocal removed_nodes
            for ak in list(el.attrib.keys()):
                alk = ak.rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower()
                if alk in _pptx_blocked_attrs:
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
    except Exception as exc:
        log_suppressed(_logger, f"Invalid SVG file {svg_path!r}", exc)
        return None


def _rasterize_svg_bytes_to_png_bytes(svg_bytes: bytes, dpi: int = 600) -> bytes:
    """Convert SVG bytes into high-DPI PNG bytes via `svg_vector.rasterize_svg_to_png` or pure-Python fallback."""
    tmp_ctx: Optional[tempfile.TemporaryDirectory] = None
    try:
        tmp_ctx = tempfile.TemporaryDirectory(prefix="mw_pptx_svg_")
        svg_tmp = os.path.join(tmp_ctx.name, "vector.svg")
        png_tmp = os.path.join(tmp_ctx.name, "fallback.png")
        with open(svg_tmp, "wb") as fh:
            fh.write(svg_bytes)

        try:
            from multiwriter.docx_engine.svg_vector import rasterize_svg_to_png

            if rasterize_svg_to_png(svg_tmp, png_tmp, dpi=dpi) and os.path.isfile(png_tmp):
                with open(png_tmp, "rb") as fh_p:
                    png_data = fh_p.read()
                if png_data.startswith(_PNG_MAGIC) and len(png_data) >= 64:
                    return png_data
        except Exception as exc:
            log_suppressed(_logger, "multiwriter.docx_engine.svg_vector.rasterize_svg_to_png unavailable/failed", exc)

        # Fallback: try MermaidRenderer.svg_to_png if available
        try:
            from .mermaid_renderer import MermaidRenderer

            out_p = MermaidRenderer.svg_to_png(svg_tmp, png_tmp, dpi=dpi)
            if out_p and os.path.isfile(out_p):
                with open(out_p, "rb") as fh_p:
                    png_data = fh_p.read()
                if png_data.startswith(_PNG_MAGIC) and len(png_data) >= 64:
                    return png_data
        except Exception as exc:
            log_suppressed(_logger, "MermaidRenderer.svg_to_png fallback unavailable/failed", exc)
    except Exception as exc:
        log_suppressed(_logger, "Temporary SVG rasterization staging failed", exc)
    finally:
        if tmp_ctx is not None:
            try:
                tmp_ctx.cleanup()
            except OSError as exc:
                log_suppressed(_logger, "Failed cleaning up temporary PPTX SVG raster dir", exc)

    vw, vh = _probe_image_dimensions(svg_bytes, "svg")
    return _make_minimal_png_bytes(width=min(max(vw, 320), 1200), height=min(max(vh, 200), 900))


def _resolve_image_asset(
    raw_target: str,
    base_dir: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Resolve an image target cleanly, enforcing strict `os.path.realpath` containment when `base_dir` is given.

    Returns `(primary_path, svg_vector_path)`:
      - For `.svg`: returns `(real_svg, real_svg)`.
      - For `.png`/`.jpg`/`.jpeg` with a contained sibling `.svg`: returns `(real_img, real_sibling_svg)`.
      - For `.png`/`.jpg`/`.jpeg` without sibling `.svg`: returns `(real_img, None)`.
      - Blocks remote URIs, null bytes, `..` traversal, and escaping symlinks.
    """
    cleaned = (raw_target or "").strip().strip('"').strip("'")
    if not cleaned or "\x00" in cleaned:
        return None, None
    low = cleaned.lower()
    if low.startswith(_REMOTE_URI_PREFIXES):
        return None, None

    norm_slashes = cleaned.replace("\\", "/")
    parts = [p for p in norm_slashes.split("/") if p]
    if ".." in parts:
        _logger.warning("Blocked parent-traversal slide image path (LFI protection): %r", raw_target)
        return None, None

    is_abs = os.path.isabs(cleaned) or bool(re.match(r"^[A-Za-z]:", cleaned))

    # Fail closed on local filesystem reads whenever base_dir is None (blocks LFI in export & preview)
    if base_dir is None:
        _logger.warning("Blocked local slide image read with base_dir=None (LFI protection): %r", raw_target)
        return None, None

    real_root = os.path.realpath(os.path.abspath(base_dir))
    cand = cleaned if is_abs else os.path.join(real_root, norm_slashes)
    if not _is_within_root(cand, real_root):
        _logger.warning("Blocked out-of-root slide image path (LFI protection): %r", raw_target)
        return None, None
    if not os.path.isfile(cand):
        return None, None
    _, ext = os.path.splitext(cand)
    ext_low = ext.lower()
    if ext_low not in _SUPPORTED_IMAGE_EXTS:
        return None, None
    real_primary = os.path.realpath(cand)
    if ext_low == ".svg":
        return real_primary, real_primary
    sib_svg = os.path.splitext(cand)[0] + ".svg"
    if _is_within_root(sib_svg, real_root) and os.path.isfile(sib_svg):
        return real_primary, os.path.realpath(sib_svg)
    return real_primary, None


# ==============================================================================
# Markdown Inline & Block Parsing Helpers
# ==============================================================================

def _parse_inline_runs(text: str) -> List[Dict[str, Any]]:
    """Tokenize inline Markdown (`**bold**`, `*italic*`, `***bi***`, `` `code` ``, `[text](url)`) into run specs."""
    if not text:
        return [{"text": "", "bold": False, "italic": False, "code": False, "link": False}]
    runs: List[Dict[str, Any]] = []
    pos = 0
    for m in _INLINE_TOKEN_RE.finditer(text):
        if m.start() > pos:
            runs.append({
                "text": text[pos : m.start()],
                "bold": False,
                "italic": False,
                "code": False,
                "link": False,
            })
        tok = m.group(0)
        if tok.startswith("`") and tok.endswith("`") and len(tok) >= 2:
            runs.append({"text": tok[1:-1], "bold": False, "italic": False, "code": True, "link": False})
        elif tok.startswith("***") and tok.endswith("***") and len(tok) > 6:
            runs.append({"text": tok[3:-3], "bold": True, "italic": True, "code": False, "link": False})
        elif (tok.startswith("**") and tok.endswith("**") or tok.startswith("__") and tok.endswith("__")) and len(tok) > 4:
            runs.append({"text": tok[2:-2], "bold": True, "italic": False, "code": False, "link": False})
        elif (tok.startswith("*") and tok.endswith("*") or tok.startswith("_") and tok.endswith("_")) and len(tok) > 2:
            runs.append({"text": tok[1:-1], "bold": False, "italic": True, "code": False, "link": False})
        elif tok.startswith("[") and "](" in tok and tok.endswith(")"):
            lbl = tok[1 : tok.index("](")]
            runs.append({"text": lbl, "bold": False, "italic": False, "code": False, "link": True})
        else:
            runs.append({"text": tok, "bold": False, "italic": False, "code": False, "link": False})
        pos = m.end()
    if pos < len(text):
        runs.append({"text": text[pos:], "bold": False, "italic": False, "code": False, "link": False})
    return runs or [{"text": text, "bold": False, "italic": False, "code": False, "link": False}]


def _split_md_table_row(line: str) -> List[str]:
    """Split a Markdown pipe-table row into stripped cell strings."""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    cells: List[str] = []
    buf: List[str] = []
    escaped = False
    for ch in stripped:
        if escaped:
            buf.append(ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == "|":
            cells.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    cells.append("".join(buf).strip())
    return cells


def _extract_tables_from_markdown(text: str) -> Tuple[str, Optional[List[List[str]]]]:
    """Extract the first Markdown pipe table outside code fences, returning `(remaining_md, table_data)`."""
    if not text:
        return "", None
    lines = text.splitlines()
    out_lines: List[str] = []
    table_rows: Optional[List[List[str]]] = None
    in_fence = False
    fence_char = ""
    fence_len = 0
    i = 0
    n = len(lines)

    while i < n:
        ln = lines[i]
        m_fence = _FENCE_OPEN_RE.match(ln)
        if not in_fence and m_fence:
            in_fence = True
            fence_char = m_fence.group("fence")[0]
            fence_len = len(m_fence.group("fence"))
            out_lines.append(ln)
            i += 1
            continue
        if in_fence:
            stripped_f = ln.strip()
            if stripped_f.startswith(fence_char * fence_len) and set(stripped_f) == {fence_char}:
                in_fence = False
            out_lines.append(ln)
            i += 1
            continue

        if (
            table_rows is None
            and i + 1 < n
            and "|" in ln
            and _TABLE_SEP_RE.match(lines[i + 1])
        ):
            header = _split_md_table_row(ln)
            if len(header) >= 2:
                rows: List[List[str]] = [header]
                i += 2
                while i < n and "|" in lines[i] and lines[i].strip() and not _FENCE_OPEN_RE.match(lines[i]):
                    row_cells = _split_md_table_row(lines[i])
                    if len(row_cells) < len(header):
                        row_cells.extend([""] * (len(header) - len(row_cells)))
                    elif len(row_cells) > len(header):
                        row_cells = row_cells[: len(header)]
                    rows.append(row_cells)
                    i += 1
                table_rows = rows
                continue

        out_lines.append(ln)
        i += 1

    return "\n".join(out_lines).strip(), table_rows


def _extract_mermaid_and_code_blocks(
    body_md: str,
) -> Tuple[str, List[str], List[Tuple[str, str]]]:
    """Separate fenced ```mermaid blocks and other fenced code blocks from Markdown body.

    Returns `(prose_markdown, mermaid_blocks, code_blocks)` where `code_blocks` is `[(lang, code), ...]`.
    """
    if not body_md:
        return "", [], []
    lines = body_md.splitlines()
    prose_lines: List[str] = []
    mermaid_blocks: List[str] = []
    code_blocks: List[Tuple[str, str]] = []

    in_fence = False
    fence_char = ""
    fence_len = 0
    fence_lang = ""
    fence_buf: List[str] = []

    for ln in lines:
        if not in_fence:
            m = _FENCE_OPEN_RE.match(ln)
            if m:
                in_fence = True
                fence_char = m.group("fence")[0]
                fence_len = len(m.group("fence"))
                fence_lang = (m.group("lang") or "").strip().lower()
                fence_buf = []
                continue
            prose_lines.append(ln)
        else:
            st = ln.strip()
            if st.startswith(fence_char * fence_len) and set(st) == {fence_char}:
                content = "\n".join(fence_buf)
                if fence_lang == "mermaid":
                    if content.strip():
                        mermaid_blocks.append(content.strip())
                else:
                    code_blocks.append((fence_lang, content))
                in_fence = False
                fence_buf = []
            else:
                fence_buf.append(ln)

    if in_fence and fence_buf:
        content = "\n".join(fence_buf)
        if fence_lang == "mermaid":
            mermaid_blocks.append(content.strip())
        else:
            code_blocks.append((fence_lang, content))

    return "\n".join(prose_lines).strip(), mermaid_blocks, code_blocks


def _strip_yaml_frontmatter(md_text: str) -> Tuple[Dict[str, str], str]:
    """Strip leading YAML frontmatter (`--- ... ---`) only if all non-blank lines are `key: value` pairs."""
    lines = md_text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, md_text
    end_idx = -1
    for idx in range(1, min(len(lines), 40)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx <= 1:
        return {}, md_text

    meta: Dict[str, str] = {}
    for ln in lines[1:end_idx]:
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"^([a-zA-Z0-9_\-]+)\s*:\s*(.*)$", s)
        if not m:
            return {}, md_text
        meta[m.group(1).lower()] = m.group(2).strip().strip('"').strip("'")

    if not meta:
        return {}, md_text
    return meta, "\n".join(lines[end_idx + 1 :]).lstrip("\n")


def _extract_image_target_from_md_paren(raw_paren: str) -> str:
    """Extract clean file path from Markdown image target `path/to/img.png \"optional title\"`."""
    s = (raw_paren or "").strip()
    if s.startswith("<") and ">" in s:
        return s[1 : s.index(">")].strip()
    # Strip trailing optional quoted title
    m = re.match(r'^(.+?)\s+(?:"[^"]*"|\'[^\']*\')\s*$', s)
    if m:
        return m.group(1).strip()
    return s


# ==============================================================================
# OOXML Slide / Package Emitters
# ==============================================================================

def _build_runs_xml(
    text: str,
    font_body: str,
    font_mono: str,
    size_pt: float,
    color_hex: str,
    accent_hex: str,
    code_hex: str,
    force_bold: bool = False,
    force_italic: bool = False,
    lang: str = DEFAULT_ENGLISH_LOCALE,
) -> str:
    """Compile inline Markdown text into DrawingML `<a:r>` elements."""
    norm_lang = _xattr(normalize_english_locale(lang))
    sz = max(600, int(round(size_pt * 100)))
    runs = _parse_inline_runs(text)
    parts: List[str] = []
    for run in runs:
        r_txt = _clean_xml_text(run["text"])
        if not r_txt and len(runs) > 1:
            continue
        is_bold = force_bold or bool(run["bold"])
        is_italic = force_italic or bool(run["italic"])
        is_code = bool(run["code"])
        is_link = bool(run["link"])
        b_attr = ' b="1"' if is_bold else ""
        i_attr = ' i="1"' if is_italic else ""
        u_attr = ' u="sng"' if is_link else ""
        r_color = code_hex if is_code else (accent_hex if is_link else color_hex)
        r_font = font_mono if is_code else font_body
        r_sz = max(600, int(round((size_pt * 0.92) * 100))) if is_code else sz
        parts.append(
            f'<a:r>'
            f'<a:rPr lang="{norm_lang}" sz="{r_sz}"{b_attr}{i_attr}{u_attr} dirty="0">'
            f'<a:solidFill><a:srgbClr val="{_hex6(r_color)}"/></a:solidFill>'
            f'<a:latin typeface="{_xattr(r_font)}"/>'
            f'<a:cs typeface="{_xattr(r_font)}"/>'
            f'</a:rPr>'
            f'<a:t>{_xesc(r_txt)}</a:t>'
            f'</a:r>'
        )
    if not parts:
        parts.append(f'<a:endParaRPr lang="{norm_lang}" sz="{sz}"/>')
    return "".join(parts)


def _build_body_paragraphs_xml(
    body_text: str,
    theme_spec: Dict[str, str],
    base_size_pt: float = 17.0,
    lang: str = DEFAULT_ENGLISH_LOCALE,
) -> str:
    """Convert Markdown prose/bullets/headings into DrawingML `<a:p>` elements."""
    norm_lang = normalize_english_locale(lang)
    norm_lang_attr = _xattr(norm_lang)
    if not body_text.strip():
        return f'<a:p><a:endParaRPr lang="{norm_lang_attr}" sz="{int(base_size_pt * 100)}"/></a:p>'

    font_body = theme_spec["font_body"]
    font_heading = theme_spec["font_heading"]
    font_mono = theme_spec["font_mono"]
    text_hex = _hex6(theme_spec["text"])
    accent_hex = _hex6(theme_spec["accent"])
    code_hex = _hex6(theme_spec["code_text"])
    muted_hex = _hex6(theme_spec["muted"])

    paragraphs: List[str] = []
    for raw_line in body_text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue

        # Sub-headings inside body
        m_h = _HEADING_RE.match(raw_line)
        if m_h:
            lvl_h = len(m_h.group(1))
            h_txt = m_h.group(2).strip()
            h_sz = base_size_pt + (4.0 if lvl_h <= 2 else 2.0)
            runs_xml = _build_runs_xml(
                h_txt,
                font_heading,
                font_mono,
                h_sz,
                accent_hex,
                accent_hex,
                code_hex,
                force_bold=True,
                lang=norm_lang,
            )
            paragraphs.append(
                f'<a:p>'
                f'<a:pPr><a:spcBef><a:spcPts val="600"/></a:spcBef>'
                f'<a:spcAft><a:spcPts val="300"/></a:spcAft><a:buNone/></a:pPr>'
                f'{runs_xml}'
                f'</a:p>'
            )
            continue

        # Blockquote line
        if stripped.startswith(">"):
            q_txt = stripped.lstrip(">").strip()
            runs_xml = _build_runs_xml(
                q_txt,
                font_body,
                font_mono,
                max(13.0, base_size_pt - 1.0),
                muted_hex,
                accent_hex,
                code_hex,
                force_italic=True,
                lang=norm_lang,
            )
            paragraphs.append(
                f'<a:p>'
                f'<a:pPr marL="342900"><a:spcAft><a:spcPts val="400"/></a:spcAft><a:buNone/></a:pPr>'
                f'{runs_xml}'
                f'</a:p>'
            )
            continue

        # Unordered bullet list
        m_b = _BULLET_LINE_RE.match(raw_line)
        if m_b:
            indent_spaces = len(m_b.group(1).replace("\t", "    "))
            lvl = min(3, indent_spaces // 2)
            mar_l = 285750 + lvl * 285750
            b_char = "•" if lvl == 0 else ("◦" if lvl == 1 else "▪")
            item_sz = max(12.0, base_size_pt - lvl * 1.5)
            runs_xml = _build_runs_xml(
                m_b.group(2).strip(),
                font_body,
                font_mono,
                item_sz,
                text_hex,
                accent_hex,
                code_hex,
                lang=norm_lang,
            )
            paragraphs.append(
                f'<a:p>'
                f'<a:pPr lvl="{lvl}" marL="{mar_l}" indent="-228600">'
                f'<a:spcAft><a:spcPts val="400"/></a:spcAft>'
                f'<a:buClr><a:srgbClr val="{accent_hex}"/></a:buClr>'
                f'<a:buFont typeface="Arial"/>'
                f'<a:buChar char="{b_char}"/>'
                f'</a:pPr>'
                f'{runs_xml}'
                f'</a:p>'
            )
            continue

        # Ordered numbered list
        m_o = _ORDERED_LINE_RE.match(raw_line)
        if m_o:
            indent_spaces = len(m_o.group(1).replace("\t", "    "))
            lvl = min(3, indent_spaces // 2)
            mar_l = 342900 + lvl * 285750
            item_sz = max(12.0, base_size_pt - lvl * 1.5)
            runs_xml = _build_runs_xml(
                m_o.group(2).strip(),
                font_body,
                font_mono,
                item_sz,
                text_hex,
                accent_hex,
                code_hex,
                lang=norm_lang,
            )
            paragraphs.append(
                f'<a:p>'
                f'<a:pPr lvl="{lvl}" marL="{mar_l}" indent="-285750">'
                f'<a:spcAft><a:spcPts val="400"/></a:spcAft>'
                f'<a:buClr><a:srgbClr val="{accent_hex}"/></a:buClr>'
                f'<a:buAutoNum type="arabicPeriod"/>'
                f'</a:pPr>'
                f'{runs_xml}'
                f'</a:p>'
            )
            continue

        # Standard paragraph
        runs_xml = _build_runs_xml(
            stripped,
            font_body,
            font_mono,
            base_size_pt,
            text_hex,
            accent_hex,
            code_hex,
            lang=norm_lang,
        )
        paragraphs.append(
            f'<a:p>'
            f'<a:pPr><a:spcAft><a:spcPts val="500"/></a:spcAft><a:buNone/></a:pPr>'
            f'{runs_xml}'
            f'</a:p>'
        )

    if not paragraphs:
        return f'<a:p><a:endParaRPr lang="{norm_lang_attr}" sz="{int(base_size_pt * 100)}"/></a:p>'
    return "".join(paragraphs)


def _build_text_shape_xml(
    shape_id: int,
    name: str,
    x: int,
    y: int,
    cx: int,
    cy: int,
    paragraphs_xml: str,
    *,
    ph_type: Optional[str] = None,
    fill_hex: Optional[str] = None,
    border_hex: Optional[str] = None,
    anchor: str = "t",
    prst: str = "rect",
) -> str:
    """Build a DrawingML `<p:sp>` text box shape with optional placeholder tag, fill, and border."""
    ph_xml = f'<p:ph type="{_xattr(ph_type)}"/>' if ph_type else ""
    fill_xml = (
        f'<a:solidFill><a:srgbClr val="{_hex6(fill_hex)}"/></a:solidFill>'
        if fill_hex
        else "<a:noFill/>"
    )
    ln_xml = (
        f'<a:ln w="12700"><a:solidFill><a:srgbClr val="{_hex6(border_hex)}"/></a:solidFill></a:ln>'
        if border_hex
        else "<a:ln><a:noFill/></a:ln>"
    )
    return (
        f'<p:sp>'
        f'<p:nvSpPr>'
        f'<p:cNvPr id="{shape_id}" name="{_xattr(name)}"/>'
        f'<p:cNvSpPr txBox="1"/>'
        f'<p:nvPr>{ph_xml}</p:nvPr>'
        f'</p:nvSpPr>'
        f'<p:spPr>'
        f'<a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        f'<a:prstGeom prst="{_xattr(prst)}"><a:avLst/></a:prstGeom>'
        f'{fill_xml}'
        f'{ln_xml}'
        f'</p:spPr>'
        f'<p:txBody>'
        f'<a:bodyPr wrap="square" lIns="114300" tIns="68580" rIns="114300" bIns="68580" anchor="{_xattr(anchor)}"/>'
        f'<a:lstStyle/>'
        f'{paragraphs_xml}'
        f'</p:txBody>'
        f'</p:sp>'
    )


def _build_code_card_xml(
    shape_id: int,
    x: int,
    y: int,
    cx: int,
    cy: int,
    code_text: str,
    theme_spec: Dict[str, str],
    lang: str = "",
    text_lang: str = DEFAULT_ENGLISH_LOCALE,
) -> str:
    """Build a styled monospace fenced code block shape."""
    norm_lang_attr = _xattr(normalize_english_locale(text_lang))
    font_mono = theme_spec["font_mono"]
    code_bg = _hex6(theme_spec["code_bg"])
    code_fg = _hex6(theme_spec["code_text"])
    border_hex = _hex6(theme_spec["border"])
    muted_hex = _hex6(theme_spec["muted"])

    lines = code_text.splitlines() or [""]
    # Scale font neatly for longer code blocks so text fits cleanly
    font_pt = 12.0 if len(lines) <= 10 else (10.5 if len(lines) <= 16 else 9.0)
    sz = int(round(font_pt * 100))

    p_xml: List[str] = []
    if lang:
        p_xml.append(
            f'<a:p><a:pPr><a:spcAft><a:spcPts val="200"/></a:spcAft><a:buNone/></a:pPr>'
            f'<a:r><a:rPr lang="{norm_lang_attr}" sz="900" b="1">'
            f'<a:solidFill><a:srgbClr val="{muted_hex}"/></a:solidFill>'
            f'<a:latin typeface="{_xattr(font_mono)}"/>'
            f'</a:rPr><a:t>{_xesc(lang.upper())}</a:t></a:r></a:p>'
        )

    for ln in lines[:28]:
        safe_ln = _clean_xml_text(ln)
        if safe_ln:
            p_xml.append(
                f'<a:p><a:pPr><a:buNone/></a:pPr>'
                f'<a:r><a:rPr lang="{norm_lang_attr}" sz="{sz}" dirty="0">'
                f'<a:solidFill><a:srgbClr val="{code_fg}"/></a:solidFill>'
                f'<a:latin typeface="{_xattr(font_mono)}"/>'
                f'<a:cs typeface="{_xattr(font_mono)}"/>'
                f'</a:rPr><a:t>{_xesc(safe_ln)}</a:t></a:r></a:p>'
            )
        else:
            p_xml.append(f'<a:p><a:pPr><a:buNone/></a:pPr><a:endParaRPr lang="{norm_lang_attr}" sz="{sz}"/></a:p>')

    return _build_text_shape_xml(
        shape_id=shape_id,
        name=f"CodeBlock_{lang or 'text'}",
        x=x,
        y=y,
        cx=cx,
        cy=cy,
        paragraphs_xml="".join(p_xml),
        fill_hex=code_bg,
        border_hex=border_hex,
        anchor="t",
        prst="roundRect",
    )


def _build_table_frame_xml(
    shape_id: int,
    x: int,
    y: int,
    cx: int,
    cy: int,
    table_data: Sequence[Sequence[str]],
    theme_spec: Dict[str, str],
    lang: str = DEFAULT_ENGLISH_LOCALE,
) -> str:
    """Build a native OOXML `<p:graphicFrame>` containing a styled `<a:tbl>` table."""
    norm_lang_attr = _xattr(normalize_english_locale(lang))
    clean_rows = [list(r) for r in table_data if r]
    if not clean_rows:
        return ""
    num_cols = max(len(r) for r in clean_rows)
    if num_cols <= 0:
        return ""
    norm_rows = [
        [str(r[c]) if c < len(r) else "" for c in range(num_cols)]
        for r in clean_rows
    ]

    # Compute proportional column widths that ALWAYS sum strictly to cx (even on many-column tables)
    col_weights: List[float] = []
    for c in range(num_cols):
        max_len = max(len(row[c]) for row in norm_rows)
        col_weights.append(float(max(6, min(42, max_len))))
    total_w = sum(col_weights) or float(num_cols)
    min_col_w = min(457200, max(91440, cx // max(1, num_cols)))
    col_emus = [max(min_col_w, int(round(cx * (w / total_w)))) for w in col_weights]
    cur_sum = sum(col_emus)
    if cur_sum > cx and cur_sum > 0:
        scale_c = cx / float(cur_sum)
        col_emus = [max(1, int(round(w * scale_c))) for w in col_emus]
    diff = cx - sum(col_emus)
    col_emus[-1] = max(1, col_emus[-1] + diff)

    num_rows = len(norm_rows)
    row_h = max(320000, min(640000, cy // max(1, num_rows)))
    actual_cy = row_h * num_rows

    font_body = theme_spec["font_body"]
    font_heading = theme_spec["font_heading"]
    hdr_bg = _hex6(theme_spec["table_header_bg"])
    hdr_fg = _hex6(theme_spec["table_header_text"])
    row_bg = _hex6(theme_spec["surface"])
    stripe_bg = _hex6(theme_spec["table_stripe_bg"])
    text_fg = _hex6(theme_spec["text"])
    border_hex = _hex6(theme_spec["border"])

    font_sz = 1200 if num_rows <= 7 and num_cols <= 6 else (1050 if num_rows <= 11 else 950)

    def _border_xml(tag: str) -> str:
        return (
            f'<a:{tag} w="9525" cap="flat" cmpd="sng" algn="ctr">'
            f'<a:solidFill><a:srgbClr val="{border_hex}"/></a:solidFill>'
            f'</a:{tag}>'
        )

    grid_xml = "".join(f'<a:gridCol w="{w}"/>' for w in col_emus)
    rows_xml_parts: List[str] = []
    for r_idx, row in enumerate(norm_rows):
        is_hdr = r_idx == 0
        fill_c = hdr_bg if is_hdr else (stripe_bg if r_idx % 2 == 0 else row_bg)
        fg_c = hdr_fg if is_hdr else text_fg
        face = font_heading if is_hdr else font_body
        b_attr = ' b="1"' if is_hdr else ""
        cells_xml: List[str] = []
        for cell_txt in row:
            safe_cell = _clean_xml_text(cell_txt)
            run_inner = (
                f'<a:r>'
                f'<a:rPr lang="{norm_lang_attr}" sz="{font_sz}"{b_attr} dirty="0">'
                f'<a:solidFill><a:srgbClr val="{fg_c}"/></a:solidFill>'
                f'<a:latin typeface="{_xattr(face)}"/>'
                f'</a:rPr>'
                f'<a:t>{_xesc(safe_cell)}</a:t>'
                f'</a:r>'
                if safe_cell
                else f'<a:endParaRPr lang="{norm_lang_attr}" sz="{font_sz}"/>'
            )
            cells_xml.append(
                f'<a:tc>'
                f'<a:txBody>'
                f'<a:bodyPr/>'
                f'<a:lstStyle/>'
                f'<a:p><a:pPr algn="l"><a:buNone/></a:pPr>{run_inner}</a:p>'
                f'</a:txBody>'
                f'<a:tcPr marL="91440" marR="91440" marT="45720" marB="45720" anchor="ctr">'
                f'{_border_xml("lnL")}{_border_xml("lnR")}{_border_xml("lnT")}{_border_xml("lnB")}'
                f'<a:solidFill><a:srgbClr val="{fill_c}"/></a:solidFill>'
                f'</a:tcPr>'
                f'</a:tc>'
            )
        rows_xml_parts.append(f'<a:tr h="{row_h}">{"".join(cells_xml)}</a:tr>')

    return (
        f'<p:graphicFrame>'
        f'<p:nvGraphicFramePr>'
        f'<p:cNvPr id="{shape_id}" name="Table {shape_id}"/>'
        f'<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr>'
        f'<p:nvPr/>'
        f'</p:nvGraphicFramePr>'
        f'<p:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{actual_cy}"/></p:xfrm>'
        f'<a:graphic>'
        f'<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">'
        f'<a:tbl>'
        f'<a:tblPr firstRow="1" bandRow="1"/>'
        f'<a:tblGrid>{grid_xml}</a:tblGrid>'
        f'{"".join(rows_xml_parts)}'
        f'</a:tbl>'
        f'</a:graphicData>'
        f'</a:graphic>'
        f'</p:graphicFrame>'
    )


def _build_picture_xml(
    shape_id: int,
    name: str,
    descr: str,
    x: int,
    y: int,
    cx: int,
    cy: int,
    raster_rid: str,
    svg_rid: Optional[str] = None,
) -> str:
    """Build an OOXML `<p:pic>` picture element with optional `<asvg:svgBlip>` vector upgrade."""
    if svg_rid:
        blip_inner = (
            f'<a:blip r:embed="{_xattr(raster_rid)}">'
            f'<a:extLst>'
            f'<a:ext uri="{SVG_EXT_URI}">'
            f'<asvg:svgBlip xmlns:asvg="{ASVG_NS}" r:embed="{_xattr(svg_rid)}"/>'
            f'</a:ext>'
            f'</a:extLst>'
            f'</a:blip>'
        )
    else:
        blip_inner = f'<a:blip r:embed="{_xattr(raster_rid)}"/>'

    return (
        f'<p:pic>'
        f'<p:nvPicPr>'
        f'<p:cNvPr id="{shape_id}" name="{_xattr(name)}" descr="{_xattr(descr)}"/>'
        f'<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr>'
        f'<p:nvPr/>'
        f'</p:nvPicPr>'
        f'<p:blipFill>'
        f'{blip_inner}'
        f'<a:stretch><a:fillRect/></a:stretch>'
        f'</p:blipFill>'
        f'<p:spPr>'
        f'<a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        f'</p:spPr>'
        f'</p:pic>'
    )


def _build_accent_bar_xml(shape_id: int, name: str, x: int, y: int, cx: int, cy: int, fill_hex: str) -> str:
    """Build a thin decorative accent rectangle shape (no text body)."""
    return (
        f'<p:sp>'
        f'<p:nvSpPr>'
        f'<p:cNvPr id="{shape_id}" name="{_xattr(name)}"/>'
        f'<p:cNvSpPr/>'
        f'<p:nvPr/>'
        f'</p:nvSpPr>'
        f'<p:spPr>'
        f'<a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        f'<a:solidFill><a:srgbClr val="{_hex6(fill_hex)}"/></a:solidFill>'
        f'<a:ln><a:noFill/></a:ln>'
        f'</p:spPr>'
        f'</p:sp>'
    )


def _build_notes_slide_xml(notes_text: str, lang: str = DEFAULT_ENGLISH_LOCALE) -> str:
    """Build a valid OOXML `ppt/notesSlides/notesSlide{N}.xml` part for speaker notes."""
    norm_lang_attr = _xattr(normalize_english_locale(lang))
    clean_notes = _clean_xml_text(notes_text).strip()
    if clean_notes:
        p_parts = []
        for ln in clean_notes.splitlines():
            if ln:
                p_parts.append(
                    f'<a:p><a:r><a:rPr lang="{norm_lang_attr}" sz="1200" dirty="0"/>'
                    f'<a:t>{_xesc(ln)}</a:t></a:r></a:p>'
                )
            else:
                p_parts.append(f'<a:p><a:endParaRPr lang="{norm_lang_attr}" sz="1200"/></a:p>')
        notes_paras = "".join(p_parts)
    else:
        notes_paras = f'<a:p><a:endParaRPr lang="{norm_lang_attr}" sz="1200"/></a:p>'

    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<p:notes xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}">'
        f'<p:cSld>'
        f'<p:spTree>'
        f'<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        f'<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
        f'<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        f'<p:sp>'
        f'<p:nvSpPr><p:cNvPr id="2" name="Slide Image Placeholder 1"/>'
        f'<p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr>'
        f'<p:nvPr><p:ph type="sldImg"/></p:nvPr></p:nvSpPr>'
        f'<p:spPr><a:xfrm><a:off x="685800" y="685800"/><a:ext cx="5486400" cy="3086100"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
        f'</p:sp>'
        f'<p:sp>'
        f'<p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder 2"/>'
        f'<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        f'<p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>'
        f'<p:spPr><a:xfrm><a:off x="685800" y="4114800"/><a:ext cx="5486400" cy="4114800"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
        f'<p:txBody><a:bodyPr/><a:lstStyle/>{notes_paras}</p:txBody>'
        f'</p:sp>'
        f'</p:spTree>'
        f'</p:cSld>'
        f'<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'
        f'</p:notes>'
    )


def _build_theme_xml(theme_key: str, theme_spec: Dict[str, str]) -> str:
    """Build a standards-compliant DrawingML `ppt/theme/theme1.xml` matching the active theme."""
    bg = _hex6(theme_spec["bg"])
    surface = _hex6(theme_spec["surface"])
    text = _hex6(theme_spec["text"])
    muted = _hex6(theme_spec["muted"])
    accent = _hex6(theme_spec["accent"])
    accent_alt = _hex6(theme_spec["accent_alt"])
    font_h = _xattr(theme_spec["font_heading"])
    font_b = _xattr(theme_spec["font_body"])
    t_name = _xattr(theme_spec.get("label", theme_key))

    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<a:theme xmlns:a="{A_NS}" name="{t_name}">'
        f'<a:themeElements>'
        f'<a:clrScheme name="{t_name}">'
        f'<a:dk1><a:srgbClr val="{text}"/></a:dk1>'
        f'<a:lt1><a:srgbClr val="{bg}"/></a:lt1>'
        f'<a:dk2><a:srgbClr val="{muted}"/></a:dk2>'
        f'<a:lt2><a:srgbClr val="{surface}"/></a:lt2>'
        f'<a:accent1><a:srgbClr val="{accent}"/></a:accent1>'
        f'<a:accent2><a:srgbClr val="{accent_alt}"/></a:accent2>'
        f'<a:accent3><a:srgbClr val="009E73"/></a:accent3>'
        f'<a:accent4><a:srgbClr val="E69F00"/></a:accent4>'
        f'<a:accent5><a:srgbClr val="CC79A7"/></a:accent5>'
        f'<a:accent6><a:srgbClr val="56B4E9"/></a:accent6>'
        f'<a:hlink><a:srgbClr val="{accent}"/></a:hlink>'
        f'<a:folHlink><a:srgbClr val="{accent_alt}"/></a:folHlink>'
        f'</a:clrScheme>'
        f'<a:fontScheme name="{t_name}">'
        f'<a:majorFont><a:latin typeface="{font_h}"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont>'
        f'<a:minorFont><a:latin typeface="{font_b}"/><a:ea typeface=""/><a:cs typeface=""/></a:minorFont>'
        f'</a:fontScheme>'
        f'<a:fmtScheme name="MultiWriter">'
        f'<a:fillStyleLst>'
        f'<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
        f'<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
        f'<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
        f'</a:fillStyleLst>'
        f'<a:lnStyleLst>'
        f'<a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
        f'<a:ln w="19050"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
        f'<a:ln w="28575"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
        f'</a:lnStyleLst>'
        f'<a:effectStyleLst>'
        f'<a:effectStyle><a:effectLst/></a:effectStyle>'
        f'<a:effectStyle><a:effectLst/></a:effectStyle>'
        f'<a:effectStyle><a:effectLst/></a:effectStyle>'
        f'</a:effectStyleLst>'
        f'<a:bgFillStyleLst>'
        f'<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
        f'<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
        f'<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
        f'</a:bgFillStyleLst>'
        f'</a:fmtScheme>'
        f'</a:themeElements>'
        f'<a:objectDefaults/>'
        f'<a:extraClrSchemeLst/>'
        f'</a:theme>'
    )


def _build_slide_master_xml() -> str:
    """Build `ppt/slideMasters/slideMaster1.xml`."""
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<p:sldMaster xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}">'
        f'<p:cSld>'
        f'<p:bg><p:bgRef idx="1001"><a:schemeClr val="bg1"/></p:bgRef></p:bg>'
        f'<p:spTree>'
        f'<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        f'<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
        f'<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        f'</p:spTree>'
        f'</p:cSld>'
        f'<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
        f'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
        f'<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>'
        f'<p:txStyles>'
        f'<p:titleStyle><a:lvl1pPr><a:defRPr sz="3200" b="1"/></a:lvl1pPr></p:titleStyle>'
        f'<p:bodyStyle><a:lvl1pPr><a:defRPr sz="1800"/></a:lvl1pPr></p:bodyStyle>'
        f'<p:otherStyle><a:lvl1pPr><a:defRPr sz="1400"/></a:lvl1pPr></p:otherStyle>'
        f'</p:txStyles>'
        f'</p:sldMaster>'
    )


def _build_slide_layout_xml() -> str:
    """Build `ppt/slideLayouts/slideLayout1.xml`."""
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<p:sldLayout xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}" type="blank" preserve="1">'
        f'<p:cSld name="Blank">'
        f'<p:spTree>'
        f'<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        f'<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
        f'<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        f'</p:spTree>'
        f'</p:cSld>'
        f'<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'
        f'</p:sldLayout>'
    )


def _build_notes_master_xml() -> str:
    """Build `ppt/notesMasters/notesMaster1.xml`."""
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<p:notesMaster xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}">'
        f'<p:cSld>'
        f'<p:bg><p:bgRef idx="1001"><a:schemeClr val="bg1"/></p:bgRef></p:bg>'
        f'<p:spTree>'
        f'<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        f'<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
        f'<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        f'</p:spTree>'
        f'</p:cSld>'
        f'<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
        f'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
        f'<p:notesStyle><a:lvl1pPr><a:defRPr sz="1200"/></a:lvl1pPr></p:notesStyle>'
        f'</p:notesMaster>'
    )


def _build_rels_xml(relationships: Sequence[Tuple[str, str, str]]) -> str:
    """Build an OPC `.rels` XML document from `(rId, rel_type, target)` tuples."""
    items = "".join(
        f'<Relationship Id="{_xattr(rid)}" Type="{_xattr(rtype)}" Target="{_xattr(target)}"/>'
        for rid, rtype, target in relationships
    )
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{PKG_REL_NS}">{items}</Relationships>'
    )


def _build_core_props_xml(title: str, author: str) -> str:
    """Build `docProps/core.xml` metadata."""
    now_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<cp:coreProperties xmlns:cp="{CP_NS}" xmlns:dc="{DC_NS}" '
        f'xmlns:dcterms="{DCTERMS_NS}" xmlns:xsi="{XSI_NS}">'
        f'<dc:title>{_xesc(title or "Presentation")}</dc:title>'
        f'<dc:creator>{_xesc(author or "Multi-Writer")}</dc:creator>'
        f'<cp:lastModifiedBy>{_xesc(author or "Multi-Writer")}</cp:lastModifiedBy>'
        f'<dcterms:created xsi:type="dcterms:W3CDTF">{now_iso}</dcterms:created>'
        f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now_iso}</dcterms:modified>'
        f'</cp:coreProperties>'
    )


def _build_app_props_xml(slide_count: int, notes_count: int, aspect: str) -> str:
    """Build `docProps/app.xml` extended properties."""
    pres_fmt = "Widescreen" if aspect == "16:9" else "On-screen Show (4:3)"
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Properties xmlns="{EP_NS}" xmlns:vt="{VT_NS}">'
        f'<Application>Multi-Writer Slide Studio</Application>'
        f'<PresentationFormat>{_xesc(pres_fmt)}</PresentationFormat>'
        f'<Slides>{int(slide_count)}</Slides>'
        f'<Notes>{int(notes_count)}</Notes>'
        f'<HiddenSlides>0</HiddenSlides>'
        f'<ScaleCrop>false</ScaleCrop>'
        f'<LinksUpToDate>false</LinksUpToDate>'
        f'<SharedDoc>false</SharedDoc>'
        f'<HyperlinksChanged>false</HyperlinksChanged>'
        f'<AppVersion>16.0000</AppVersion>'
        f'</Properties>'
    )


def _build_content_types_xml(
    slide_count: int,
    media_exts: Dict[str, str],
) -> str:
    """Build `[Content_Types].xml` declaring all package parts and embedded media MIME types."""
    defaults = [
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
    ]
    for ext_k in sorted(media_exts):
        defaults.append(
            f'<Default Extension="{_xattr(ext_k)}" ContentType="{_xattr(media_exts[ext_k])}"/>'
        )

    overrides = [
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '<Override PartName="/ppt/notesMasters/notesMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"/>',
        '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>',
        '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>',
        '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>',
    ]
    for idx in range(1, slide_count + 1):
        overrides.append(
            f'<Override PartName="/ppt/slides/slide{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        )
        overrides.append(
            f'<Override PartName="/ppt/notesSlides/notesSlide{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>'
        )

    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Types xmlns="{CT_NS}">{"".join(defaults)}{"".join(overrides)}</Types>'
    )


def _count_xml_paragraphs(paragraphs_xml: str) -> int:
    """Count emitted DrawingML `<a:p>` elements inside a text body."""
    if not paragraphs_xml:
        return 0
    return paragraphs_xml.count("<a:p>") + paragraphs_xml.count("<a:p ")


def _transition_speed_token(transition_ms: int) -> str:
    """Map millisecond duration to ECMA-376 `<p:transition spd>` token (`fast`/`med`/`slow`)."""
    ms = max(100, min(10000, int(transition_ms)))
    if ms <= 350:
        return "fast"
    if ms <= 850:
        return "med"
    return "slow"


def _build_transition_xml(transition: str, transition_ms: int = 500) -> str:
    """Emit spec-compliant OOXML `<p:transition>` XML for a slide (empty string for `'none'`)."""
    kind = str(transition or "none").strip().lower()
    if kind not in VALID_TRANSITIONS or kind == "none":
        return ""
    ms = max(100, min(10000, int(transition_ms)))
    spd = _transition_speed_token(ms)
    inner_map: Dict[str, str] = {
        "fade": "<p:fade/>",
        "push": '<p:push dir="l"/>',
        "wipe": '<p:wipe dir="r"/>',
        "cut": "<p:cut/>",
        "split": '<p:split orient="horz" dir="out"/>',
    }
    inner_xml = inner_map[kind]
    return (
        f'<p:transition xmlns:p14="{P14_NS}" spd="{spd}" p14:dur="{ms}" advClick="1">'
        f"{inner_xml}"
        f"</p:transition>"
    )


def _build_bullet_reveal_timing_xml(targets: Sequence[Tuple[int, int]]) -> str:
    """Emit spec-compliant OOXML `<p:timing>` click-triggered bullet-by-bullet reveal XML.

    Generates `<p:tnLst>` clickEffect appear animations per paragraph index `<p:pRg st="i" end="i"/>`
    alongside `<p:bldLst><p:bldP spid="..." grpId="0" build="p"/></p:bldLst>`.
    """
    valid_targets = [(int(spid), max(1, int(pcount))) for spid, pcount in targets if int(spid) > 0]
    if not valid_targets:
        valid_targets = [(2, 1)]

    next_cid = 3
    click_pars: List[str] = []
    bld_items: List[str] = []

    for spid, pcount in valid_targets:
        bld_items.append(f'<p:bldP spid="{spid}" grpId="0" build="p"/>')
        for p_idx in range(pcount):
            c_outer = next_cid
            c_mid = next_cid + 1
            c_click = next_cid + 2
            c_set = next_cid + 3
            next_cid += 4
            click_pars.append(
                f"<p:par>"
                f'<p:cTn id="{c_outer}" fill="hold">'
                f'<p:stCondLst><p:cond delay="indefinite"/></p:stCondLst>'
                f"<p:childTnLst>"
                f"<p:par>"
                f'<p:cTn id="{c_mid}" fill="hold">'
                f'<p:stCondLst><p:cond delay="0"/></p:stCondLst>'
                f"<p:childTnLst>"
                f"<p:par>"
                f'<p:cTn id="{c_click}" presetID="1" presetClass="entr" presetSubtype="0" '
                f'fill="hold" grpId="0" nodeType="clickEffect">'
                f'<p:stCondLst><p:cond delay="0"/></p:stCondLst>'
                f"<p:childTnLst>"
                f"<p:set>"
                f"<p:cBhvr>"
                f'<p:cTn id="{c_set}" dur="1" fill="hold">'
                f'<p:stCondLst><p:cond delay="0"/></p:stCondLst>'
                f"</p:cTn>"
                f"<p:tgtEl>"
                f'<p:spTgt spid="{spid}">'
                f'<p:txEl><p:pRg st="{p_idx}" end="{p_idx}"/></p:txEl>'
                f"</p:spTgt>"
                f"</p:tgtEl>"
                f"<p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst>"
                f"</p:cBhvr>"
                f'<p:to><p:strVal val="visible"/></p:to>'
                f"</p:set>"
                f"</p:childTnLst>"
                f"</p:cTn>"
                f"</p:par>"
                f"</p:childTnLst>"
                f"</p:cTn>"
                f"</p:par>"
                f"</p:childTnLst>"
                f"</p:cTn>"
                f"</p:par>"
            )

    return (
        f"<p:timing>"
        f"<p:tnLst>"
        f"<p:par>"
        f'<p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot">'
        f"<p:childTnLst>"
        f'<p:seq concurrent="1" nextAc="seek">'
        f'<p:cTn id="2" dur="indefinite" nodeType="mainSeq">'
        f'<p:childTnLst>{"".join(click_pars)}</p:childTnLst>'
        f"</p:cTn>"
        f'<p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>'
        f'<p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>'
        f"</p:seq>"
        f"</p:childTnLst>"
        f"</p:cTn>"
        f"</p:par>"
        f"</p:tnLst>"
        f'<p:bldLst>{"".join(bld_items)}</p:bldLst>'
        f"</p:timing>"
    )


def _split_two_columns(text: str) -> Tuple[str, str]:
    """Split body Markdown into `(left_column, right_column)` for `two_column` slides."""
    if not text.strip():
        return "", ""
    parts = _COL_SPLIT_RE.split(text, maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) <= 1:
        return text.strip(), ""
    mid = (len(lines) + 1) // 2
    return "\n".join(lines[:mid]).strip(), "\n".join(lines[mid:]).strip()


# ==============================================================================
# PptxExporter Public Engine
# ==============================================================================

class PptxExporter:
    """Pure-Python MIT OOXML `.pptx` exporter, importer, Markdown bridge, and previewer."""

    MAX_PPTX_FILES = 2_000
    MAX_PPTX_MEMBER_BYTES = 50 * 1024 * 1024     # 50 MB per single XML/media member
    MAX_PPTX_TOTAL_BYTES = 100 * 1024 * 1024     # 100 MB cumulative archive ceiling
    MAX_PPTX_COMPRESSION_RATIO = 100.0

    @classmethod
    def _validate_pptx_archive(
        cls,
        zf: zipfile.ZipFile,
        *,
        total_budget: Optional[List[int]] = None,
        return_xml_cache: bool = False,
    ) -> Optional[Dict[str, bytes]]:
        """Enforce Zip-Slip, symlink, duplicate-path, Zip-Bomb, and multi-encoding XML XXE guards on an incoming `.pptx`."""
        try:
            infos = zf.infolist()
        except (
            zipfile.BadZipFile,
            zipfile.LargeZipFile,
            zlib.error,
            UnicodeDecodeError,
            EOFError,
            RuntimeError,
            NotImplementedError,
            struct.error,
            OSError,
        ) as exc:
            raise ValueError(f"Corrupt PPTX archive directory: {exc}") from exc
        if len(infos) > cls.MAX_PPTX_FILES:
            raise ValueError(
                f"PPTX archive contains too many entries ({len(infos)} > {cls.MAX_PPTX_FILES})."
            )
        total_claimed = 0
        seen_norm_paths: set = set()
        xml_cache: Dict[str, bytes] = {}
        eff_budget = total_budget if total_budget is not None else [0]
        for info in infos:
            raw_name = info.filename
            if "\x00" in raw_name:
                raise ValueError(f"Unsafe NUL byte in PPTX archive member: {raw_name!r}")
            if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                raise ValueError(f"Unsafe symlink entry in PPTX archive: {raw_name!r}")
            norm_slashes = raw_name.replace("\\", "/")
            if norm_slashes.startswith("/") or re.match(r"^[A-Za-z]:", norm_slashes):
                raise ValueError(f"Zip-Slip blocked (absolute archive path): {raw_name!r}")
            segments = [seg for seg in norm_slashes.split("/") if seg]
            if ".." in segments or (segments and posixpath.normpath("/".join(segments)).startswith("..")):
                raise ValueError(f"Zip-Slip blocked (parent traversal path): {raw_name!r}")
            if not info.is_dir():
                dup_key = posixpath.normpath(norm_slashes).lstrip("/").lower()
                if dup_key in seen_norm_paths:
                    raise ValueError(f"Duplicate ZIP archive member blocked in PPTX: {raw_name!r}")
                seen_norm_paths.add(dup_key)
            if info.file_size > cls.MAX_PPTX_MEMBER_BYTES:
                raise ValueError(
                    f"PPTX member {raw_name!r} exceeds safe member limit ({info.file_size} bytes)."
                )
            total_claimed += max(0, info.file_size)
            if total_claimed > cls.MAX_PPTX_TOTAL_BYTES:
                raise ValueError(
                    f"PPTX archive uncompressed size exceeds safe total limit ({cls.MAX_PPTX_TOTAL_BYTES} bytes)."
                )
            if info.file_size > 256 * 1024 and info.compress_size > 0:
                ratio = info.file_size / float(info.compress_size)
                if ratio > cls.MAX_PPTX_COMPRESSION_RATIO:
                    raise ValueError(
                        f"Zip-Bomb suspected in PPTX member {raw_name!r} (compression ratio {ratio:.1f}x)."
                    )
            if not info.is_dir() and raw_name.lower().endswith((".xml", ".rels")):
                xml_cache[raw_name] = cls._read_zip_member_bounded(
                    zf, raw_name, total_budget=eff_budget, force_xxe_check=True
                )
        return xml_cache if return_xml_cache else None

    @classmethod
    def _read_zip_member_bounded(
        cls,
        zf: zipfile.ZipFile,
        member: str,
        max_bytes: Optional[int] = None,
        total_budget: Optional[List[int]] = None,
        *,
        force_xxe_check: bool = False,
    ) -> bytes:
        """Stream-read a PPTX archive member enforcing per-member, cumulative, ratio, and multi-encoding XML XXE caps."""
        cap = cls.MAX_PPTX_MEMBER_BYTES if max_bytes is None else int(max_bytes)
        try:
            info = zf.getinfo(member)
        except KeyError as exc:
            raise ValueError(f"Missing PPTX archive member {member!r}: {exc}") from exc
        if info.file_size > cap:
            raise ValueError(f"PPTX member {member!r} exceeds safe byte limit ({cap} bytes).")
        chunks: List[bytes] = []
        total = 0
        try:
            with zf.open(info, "r") as stream:
                while True:
                    buf = stream.read(65536)
                    if not buf:
                        break
                    total += len(buf)
                    if total > cap:
                        raise ValueError(
                            f"PPTX member {member!r} exceeded streaming decompression limit ({cap} bytes)."
                        )
                    if total_budget is not None:
                        total_budget[0] += len(buf)
                        if total_budget[0] > cls.MAX_PPTX_TOTAL_BYTES:
                            raise ValueError(
                                f"PPTX archive exceeded cumulative decompression limit ({cls.MAX_PPTX_TOTAL_BYTES} bytes)."
                            )
                    if total > 256 * 1024 and info.compress_size > 0:
                        if (total / float(info.compress_size)) > cls.MAX_PPTX_COMPRESSION_RATIO:
                            raise ValueError(
                                f"Zip-Bomb suspected during streaming read of PPTX member {member!r}."
                            )
                    chunks.append(buf)
        except ValueError:
            raise
        except (
            zipfile.BadZipFile,
            zipfile.LargeZipFile,
            zlib.error,
            UnicodeDecodeError,
            EOFError,
            RuntimeError,
            NotImplementedError,
            struct.error,
            OSError,
        ) as exc:
            raise ValueError(f"Corrupt or unreadable PPTX archive member {member!r}: {exc}") from exc
        data = b"".join(chunks)
        if force_xxe_check or member.lower().endswith((".xml", ".rels")):
            _assert_no_xml_xxe(data, member)
        return data

    THEMES: Dict[str, Dict[str, str]] = {
        "academic_light": {
            "label": "Academic Light",
            "bg": "#FDFCF9",
            "surface": "#F4F2EC",
            "text": "#1E2430",
            "muted": "#5B6475",
            "accent": "#2B64A8",
            "accent_alt": "#1F845A",
            "border": "#D6D1C6",
            "code_bg": "#EFECE4",
            "code_text": "#1B3B6F",
            "table_header_bg": "#2B64A8",
            "table_header_text": "#FFFFFF",
            "table_stripe_bg": "#EAE6DC",
            "font_heading": "Calibri",
            "font_body": "Calibri",
            "font_mono": "Consolas",
            "mermaid_theme": "light",
        },
        "midnight_dark": {
            "label": "Midnight Dark",
            "bg": "#141821",
            "surface": "#1C2230",
            "text": "#E6ECF5",
            "muted": "#95A2B8",
            "accent": "#5899F5",
            "accent_alt": "#34C78E",
            "border": "#2E374B",
            "code_bg": "#0F131B",
            "code_text": "#93C5FD",
            "table_header_bg": "#244374",
            "table_header_text": "#F1F5F9",
            "table_stripe_bg": "#212838",
            "font_heading": "Calibri",
            "font_body": "Calibri",
            "font_mono": "Consolas",
            "mermaid_theme": "dark",
        },
        "editorial_sepia": {
            "label": "Editorial Sepia",
            "bg": "#FAF4E6",
            "surface": "#F2E9D5",
            "text": "#2F251B",
            "muted": "#72614F",
            "accent": "#994C24",
            "accent_alt": "#2C7A51",
            "border": "#D4C6AB",
            "code_bg": "#EFE4CE",
            "code_text": "#6B2E12",
            "table_header_bg": "#994C24",
            "table_header_text": "#FAF4E6",
            "table_stripe_bg": "#EAE0CA",
            "font_heading": "Georgia",
            "font_body": "Georgia",
            "font_mono": "Consolas",
            "mermaid_theme": "sepia",
        },
    }

    @classmethod
    def resolve_theme(cls, theme: Optional[str]) -> Tuple[str, Dict[str, str]]:
        """Normalize a theme name (accepting UI aliases `light`/`dark`/`sepia`) to `(key, spec)`."""
        alias_map = {
            "light": "academic_light",
            "academic_light": "academic_light",
            "academic light": "academic_light",
            "dark": "midnight_dark",
            "midnight_dark": "midnight_dark",
            "midnight dark": "midnight_dark",
            "sepia": "editorial_sepia",
            "editorial_sepia": "editorial_sepia",
            "editorial sepia": "editorial_sepia",
        }
        key = alias_map.get(str(theme or "academic_light").strip().lower(), "academic_light")
        return key, cls.THEMES[key]

    # ------------------------------------------------------------------
    # 1. Markdown <-> Slides Conversion
    # ------------------------------------------------------------------

    @classmethod
    def markdown_to_slides(cls, markdown_text: str) -> List[SlideItem]:
        """Convert Markdown text into a list of `SlideItem` objects.

        Splits on `---` horizontal slide rules when present (ignoring rules inside
        fenced code blocks), or falls back to splitting on `# ` / `## ` headers.
        Extracts `Note:` / `<!-- notes: ... -->` speaker notes, GFM Markdown tables,
        and `![alt](path)` images cleanly.
        """
        raw = str(markdown_text or "").replace("\r\n", "\n").replace("\r", "\n")
        if not raw.strip():
            return []

        frontmatter, content = _strip_yaml_frontmatter(raw)
        if not content.strip():
            if frontmatter.get("title"):
                return [
                    SlideItem(
                        title=frontmatter.get("title", "Presentation"),
                        subtitle=frontmatter.get("subtitle", frontmatter.get("author", "")),
                        layout="title",
                    )
                ]
            return []

        chunks = cls._split_markdown_into_chunks(content)
        slides: List[SlideItem] = []

        for idx, chunk in enumerate(chunks):
            item = cls._parse_slide_chunk(chunk, slide_idx=idx)
            if item is not None:
                slides.append(item)

        if frontmatter.get("title") and slides and slides[0].layout != "title":
            # Prepend a title card only if frontmatter title differs from first slide title
            if slides[0].title.strip().lower() != frontmatter["title"].strip().lower():
                slides.insert(
                    0,
                    SlideItem(
                        title=frontmatter["title"],
                        subtitle=frontmatter.get("subtitle", frontmatter.get("author", "")),
                        layout="title",
                    ),
                )

        return slides

    @classmethod
    def _split_markdown_into_chunks(cls, text: str) -> List[str]:
        """Split Markdown outside fenced code blocks by `---` rules or `# `/`## ` headers."""
        lines = text.splitlines()
        has_rule = False
        in_fence = False
        fence_char = ""
        fence_len = 0

        for ln in lines:
            if not in_fence:
                m_f = _FENCE_OPEN_RE.match(ln)
                if m_f:
                    in_fence = True
                    fence_char = m_f.group("fence")[0]
                    fence_len = len(m_f.group("fence"))
                    continue
                if _SLIDE_RULE_RE.match(ln):
                    has_rule = True
                    break
            else:
                st = ln.strip()
                if st.startswith(fence_char * fence_len) and set(st) == {fence_char}:
                    in_fence = False

        chunks: List[str] = []
        buf: List[str] = []
        in_fence = False
        fence_char = ""
        fence_len = 0

        for ln in lines:
            if not in_fence:
                m_f = _FENCE_OPEN_RE.match(ln)
                if m_f:
                    in_fence = True
                    fence_char = m_f.group("fence")[0]
                    fence_len = len(m_f.group("fence"))
                    buf.append(ln)
                    continue

                if has_rule:
                    if _SLIDE_RULE_RE.match(ln):
                        joined = "\n".join(buf).strip()
                        if joined:
                            chunks.append(joined)
                        buf = []
                        continue
                else:
                    m_h = _HEADING_RE.match(ln)
                    if m_h and len(m_h.group(1)) <= 2:
                        joined = "\n".join(buf).strip()
                        if joined:
                            chunks.append(joined)
                        buf = [ln]
                        continue
                buf.append(ln)
            else:
                st = ln.strip()
                if st.startswith(fence_char * fence_len) and set(st) == {fence_char}:
                    in_fence = False
                buf.append(ln)

        tail = "\n".join(buf).strip()
        if tail:
            chunks.append(tail)
        return chunks

    @classmethod
    def _parse_slide_chunk(cls, chunk: str, slide_idx: int) -> Optional[SlideItem]:
        """Parse a single slide Markdown chunk into a `SlideItem`."""
        if not chunk.strip():
            return None

        explicit_layout: Optional[str] = None
        m_lay = _LAYOUT_COMMENT_RE.search(chunk)
        if m_lay:
            cand_lay = m_lay.group(1).strip().lower()
            if cand_lay in VALID_LAYOUTS:
                explicit_layout = cand_lay
            chunk = _LAYOUT_COMMENT_RE.sub("", chunk).strip()

        slide_transition = "none"
        slide_transition_ms = 500
        m_trans = _TRANSITION_COMMENT_RE.search(chunk)
        if m_trans:
            cand_trans = m_trans.group(1).strip().lower()
            if cand_trans in VALID_TRANSITIONS:
                slide_transition = cand_trans
            if m_trans.group(2):
                try:
                    slide_transition_ms = max(100, min(10000, int(m_trans.group(2))))
                except ValueError as exc:
                    log_suppressed(_logger, "Invalid transition ms in Markdown comment", exc)
            chunk = _TRANSITION_COMMENT_RE.sub("", chunk).strip()

        slide_bullet_reveal = False
        m_rev = _BULLET_REVEAL_COMMENT_RE.search(chunk)
        if m_rev:
            slide_bullet_reveal = m_rev.group(1).strip().lower() in ("true", "1", "yes")
            chunk = _BULLET_REVEAL_COMMENT_RE.sub("", chunk).strip()

        notes_parts: List[str] = []

        # 1. Extract <!-- notes: ... --> outside code fences
        chunk = cls._extract_comment_notes_outside_fences(chunk, notes_parts)

        # 2. Walk lines outside code fences to extract headings, Note: blocks, and images
        lines = chunk.splitlines()
        title = ""
        title_level = 0
        subtitle = ""
        image_path = ""
        body_lines: List[str] = []

        in_fence = False
        fence_char = ""
        fence_len = 0
        collecting_note = False

        for ln in lines:
            if not in_fence:
                m_f = _FENCE_OPEN_RE.match(ln)
                if m_f:
                    collecting_note = False
                    in_fence = True
                    fence_char = m_f.group("fence")[0]
                    fence_len = len(m_f.group("fence"))
                    body_lines.append(ln)
                    continue

                if collecting_note:
                    if not ln.strip():
                        collecting_note = False
                        continue
                    if _HEADING_RE.match(ln) or _MD_IMAGE_RE.search(ln):
                        collecting_note = False
                    else:
                        notes_parts.append(ln.strip())
                        continue

                m_note = _NOTE_LINE_RE.match(ln)
                if m_note:
                    first_note = m_note.group(1).strip()
                    if first_note:
                        notes_parts.append(first_note)
                    collecting_note = True
                    continue

                # Extract title (first # or ## heading before any non-blank body content)
                has_body = any(b.strip() for b in body_lines)
                m_h = _HEADING_RE.match(ln)
                if m_h and not title and not has_body:
                    h_lvl = len(m_h.group(1))
                    if h_lvl <= 3:
                        title = m_h.group(2).strip()
                        title_level = h_lvl
                        continue

                # Extract subtitle if immediate sub-heading right after title (ignoring blank lines)
                if m_h and title and not subtitle and not has_body:
                    h_lvl = len(m_h.group(1))
                    if h_lvl > title_level and h_lvl <= 4:
                        subtitle = m_h.group(2).strip()
                        continue

                # Extract first Markdown image outside code fences
                m_img = _MD_IMAGE_RE.search(ln)
                if m_img and not image_path:
                    image_path = _extract_image_target_from_md_paren(m_img.group(2))
                    rem = (ln[: m_img.start()] + ln[m_img.end() :]).strip()
                    if rem:
                        body_lines.append(rem)
                    continue

                body_lines.append(ln)
            else:
                st = ln.strip()
                if st.startswith(fence_char * fence_len) and set(st) == {fence_char}:
                    in_fence = False
                body_lines.append(ln)

        raw_body = "\n".join(body_lines).strip()
        body_no_tbl, table_data = _extract_tables_from_markdown(raw_body)
        speaker_notes = "\n".join(p for p in notes_parts if p).strip()

        # Infer layout if not explicitly annotated
        if explicit_layout is not None:
            layout = explicit_layout
        else:
            prose_only, mermaid_blocks, code_blocks = _extract_mermaid_and_code_blocks(body_no_tbl)
            has_col_split = bool(_COL_SPLIT_RE.search(body_no_tbl))
            if has_col_split:
                layout = "two_column"
            elif table_data and not prose_only and not image_path and not mermaid_blocks and not code_blocks:
                layout = "table"
            elif (image_path or mermaid_blocks) and not prose_only and not table_data and not code_blocks:
                layout = "figure"
            elif (
                slide_idx == 0
                and title_level == 1
                and not table_data
                and not image_path
                and not mermaid_blocks
                and not code_blocks
                and (not prose_only or len(prose_only.splitlines()) <= 2 and not _BULLET_LINE_RE.match(prose_only))
            ):
                layout = "title"
                if prose_only and not subtitle:
                    subtitle = prose_only.replace("\n", " — ").strip()
                    body_no_tbl = ""
            elif not title and not subtitle and (body_no_tbl or image_path or table_data):
                layout = "blank"
            else:
                layout = "title_content"

        if not title and layout != "blank":
            title = f"Slide {slide_idx + 1}"

        return SlideItem(
            title=title,
            body_markdown=body_no_tbl,
            speaker_notes=speaker_notes,
            layout=layout,
            image_path=image_path,
            table_data=table_data,
            subtitle=subtitle,
            transition=slide_transition,
            transition_ms=slide_transition_ms,
            bullet_reveal=slide_bullet_reveal,
        )

    @staticmethod
    def _extract_comment_notes_outside_fences(chunk: str, notes_parts: List[str]) -> str:
        """Extract `<!-- notes: ... -->` blocks while leaving fenced code untouched."""
        lines = chunk.splitlines(keepends=True)
        segments: List[Tuple[bool, str]] = []
        in_fence = False
        fence_char = ""
        fence_len = 0
        buf: List[str] = []

        for ln in lines:
            if not in_fence:
                m_f = _FENCE_OPEN_RE.match(ln)
                if m_f:
                    if buf:
                        segments.append((False, "".join(buf)))
                        buf = []
                    in_fence = True
                    fence_char = m_f.group("fence")[0]
                    fence_len = len(m_f.group("fence"))
                    buf.append(ln)
                    continue
                buf.append(ln)
            else:
                buf.append(ln)
                st = ln.strip()
                if st.startswith(fence_char * fence_len) and set(st) == {fence_char}:
                    segments.append((True, "".join(buf)))
                    buf = []
                    in_fence = False
        if buf:
            segments.append((in_fence, "".join(buf)))

        rebuilt: List[str] = []
        for is_fenced, seg_text in segments:
            if is_fenced:
                rebuilt.append(seg_text)
            else:
                def _grab(match: re.Match) -> str:
                    note_body = match.group(1).strip()
                    if note_body:
                        notes_parts.append(note_body)
                    return ""

                rebuilt.append(_NOTES_COMMENT_RE.sub(_grab, seg_text))
        return "".join(rebuilt)

    @classmethod
    def slides_to_markdown(cls, slides: Sequence[SlideItem]) -> str:
        """Serialize a sequence of `SlideItem` objects back into clean slide Markdown."""
        blocks: List[str] = []
        for idx, slide in enumerate(slides):
            parts: List[str] = []
            if slide.layout in ("two_column", "blank") or (slide.layout == "title" and idx > 0):
                parts.append(f"<!-- layout: {slide.layout} -->")
            if slide.transition != "none":
                parts.append(f"<!-- transition: {slide.transition} {slide.transition_ms}ms -->")
            if slide.bullet_reveal:
                parts.append("<!-- bullet_reveal: true -->")

            if slide.title:
                if slide.layout == "title":
                    parts.append(f"# {slide.title}")
                else:
                    parts.append(f"## {slide.title}")

            if slide.subtitle:
                sub_prefix = "## " if slide.layout == "title" else "### "
                parts.append(f"{sub_prefix}{slide.subtitle}")

            if slide.body_markdown.strip():
                parts.append(slide.body_markdown.strip())

            if slide.image_path:
                alt = slide.title or f"Figure {idx + 1}"
                parts.append(f"![{alt}]({slide.image_path})")

            if slide.table_data:
                clean_rows = [r for r in slide.table_data if r]
                if clean_rows:
                    ncols = max(len(r) for r in clean_rows)
                    hdr = [str(clean_rows[0][c]) if c < len(clean_rows[0]) else "" for c in range(ncols)]
                    sep = ["---"] * ncols
                    tbl_lines = [
                        "| " + " | ".join(h.replace("|", "\\|") for h in hdr) + " |",
                        "| " + " | ".join(sep) + " |",
                    ]
                    for row in clean_rows[1:]:
                        vals = [
                            (str(row[c]) if c < len(row) else "").replace("|", "\\|")
                            for c in range(ncols)
                        ]
                        tbl_lines.append("| " + " | ".join(vals) + " |")
                    parts.append("\n".join(tbl_lines))

            if slide.speaker_notes.strip():
                notes_clean = slide.speaker_notes.strip().replace("-->", "--&gt;")
                parts.append(f"<!-- notes: {notes_clean} -->")

            blocks.append("\n\n".join(p for p in parts if p))

        return "\n\n---\n\n".join(blocks) + ("\n" if blocks else "")

    # ------------------------------------------------------------------
    # 2. Pure-Python OOXML .pptx Compiler
    # ------------------------------------------------------------------

    @classmethod
    def export_markdown_to_pptx(
        cls,
        markdown_text: str,
        output_path: str,
        title: str = "Presentation",
        author: str = "",
        theme: str = "academic_light",
        base_dir: Optional[str] = None,
        aspect: str = "16:9",
        lang: str = DEFAULT_ENGLISH_LOCALE,
    ) -> str:
        """Parse Markdown text into slides and export a standards-compliant `.pptx` file."""
        slides = cls.markdown_to_slides(markdown_text)
        if not slides:
            slides = [SlideItem(title=title or "Presentation", subtitle=author, layout="title")]
        return cls.export_pptx(
            slides=slides,
            output_path=output_path,
            title=title,
            author=author,
            theme=theme,
            aspect=aspect,
            base_dir=base_dir,
            lang=lang,
        )

    @classmethod
    def export_pptx(
        cls,
        slides: Sequence[SlideItem],
        output_path: str,
        title: str = "Presentation",
        author: str = "",
        theme: str = "academic_light",
        aspect: str = "16:9",
        base_dir: Optional[str] = None,
        lang: str = DEFAULT_ENGLISH_LOCALE,
    ) -> str:
        """Compile a sequence of `SlideItem` objects into a standards-compliant OOXML `.pptx` file."""
        if not output_path or not str(output_path).strip():
            raise ValueError("Output path must not be empty.")
        if os.path.isdir(output_path):
            raise ValueError(f"Output path is a directory: {output_path!r}")
        norm_lang = normalize_english_locale(lang)
        slide_list = list(slides) if slides else [
            SlideItem(title=title or "Presentation", subtitle=author, layout="title")
        ]
        theme_key, theme_spec = cls.resolve_theme(theme)
        aspect_key = aspect if aspect in ASPECT_DIMENSIONS_EMU else "16:9"
        slide_w, slide_h, sz_type = ASPECT_DIMENSIONS_EMU[aspect_key]

        media_parts: Dict[str, bytes] = {}
        media_exts: Dict[str, str] = {}
        media_counter = [0]

        def _register_media(data: bytes, ext: str, prefix: str = "image") -> str:
            media_counter[0] += 1
            ext_low = ext.lower().lstrip(".")
            if ext_low == "jpg":
                ext_low = "jpeg"
            fname = f"{prefix}{media_counter[0]}.{ext_low}"
            member_path = f"ppt/media/{fname}"
            media_parts[member_path] = data
            mime_map = {
                "png": "image/png",
                "jpeg": "image/jpeg",
                "svg": SVG_CONTENT_TYPE,
            }
            media_exts[ext_low] = mime_map.get(ext_low, "application/octet-stream")
            return f"../media/{fname}"

        slide_xml_map: Dict[int, str] = {}
        slide_rels_map: Dict[int, str] = {}
        notes_xml_map: Dict[int, str] = {}
        notes_rels_map: Dict[int, str] = {}
        non_empty_notes_count = 0

        total_slides = len(slide_list)
        for idx, slide in enumerate(slide_list, start=1):
            if slide.speaker_notes.strip():
                non_empty_notes_count += 1
            s_xml, s_rels = cls._compile_single_slide(
                slide=slide,
                slide_num=idx,
                total_slides=total_slides,
                slide_w=slide_w,
                slide_h=slide_h,
                theme_spec=theme_spec,
                base_dir=base_dir,
                register_media=_register_media,
                lang=norm_lang,
            )
            slide_xml_map[idx] = s_xml
            slide_rels_map[idx] = s_rels
            notes_xml_map[idx] = _build_notes_slide_xml(slide.speaker_notes, lang=norm_lang)
            notes_rels_map[idx] = _build_rels_xml([
                ("rId1", REL_NOTES_MASTER, "../notesMasters/notesMaster1.xml"),
                ("rId2", REL_SLIDE, f"../slides/slide{idx}.xml"),
            ])

        # Build presentation.xml & presentation.xml.rels
        pres_rels: List[Tuple[str, str, str]] = [
            ("rId1", REL_SLIDE_MASTER, "slideMasters/slideMaster1.xml"),
            ("rId2", REL_NOTES_MASTER, "notesMasters/notesMaster1.xml"),
            ("rId3", REL_THEME, "theme/theme1.xml"),
        ]
        sld_id_items: List[str] = []
        for idx in range(1, total_slides + 1):
            rid = f"rId{idx + 3}"
            pres_rels.append((rid, REL_SLIDE, f"slides/slide{idx}.xml"))
            sld_id_items.append(f'<p:sldId id="{255 + idx}" r:id="{rid}"/>')

        sz_type_attr = f' type="{sz_type}"' if sz_type != "custom" else ""
        presentation_xml = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:presentation xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}" saveSubsetFonts="1">'
            f'<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
            f'<p:notesMasterIdLst><p:notesMasterId r:id="rId2"/></p:notesMasterIdLst>'
            f'<p:sldIdLst>{"".join(sld_id_items)}</p:sldIdLst>'
            f'<p:sldSz cx="{slide_w}" cy="{slide_h}"{sz_type_attr}/>'
            f'<p:notesSz cx="6858000" cy="9144000"/>'
            f'</p:presentation>'
        )

        # Assemble ZIP archive in memory and persist atomically
        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", _build_content_types_xml(total_slides, media_exts))
            zf.writestr(
                "_rels/.rels",
                _build_rels_xml([
                    ("rId1", REL_OFFICE_DOC, "ppt/presentation.xml"),
                    ("rId2", REL_CORE_PROPS, "docProps/core.xml"),
                    ("rId3", REL_EXT_PROPS, "docProps/app.xml"),
                ]),
            )
            zf.writestr("docProps/core.xml", _build_core_props_xml(title, author))
            zf.writestr("docProps/app.xml", _build_app_props_xml(total_slides, non_empty_notes_count, aspect_key))
            zf.writestr("ppt/presentation.xml", presentation_xml)
            zf.writestr("ppt/_rels/presentation.xml.rels", _build_rels_xml(pres_rels))
            zf.writestr("ppt/theme/theme1.xml", _build_theme_xml(theme_key, theme_spec))
            zf.writestr("ppt/slideMasters/slideMaster1.xml", _build_slide_master_xml())
            zf.writestr(
                "ppt/slideMasters/_rels/slideMaster1.xml.rels",
                _build_rels_xml([
                    ("rId1", REL_SLIDE_LAYOUT, "../slideLayouts/slideLayout1.xml"),
                    ("rId2", REL_THEME, "../theme/theme1.xml"),
                ]),
            )
            zf.writestr("ppt/slideLayouts/slideLayout1.xml", _build_slide_layout_xml())
            zf.writestr(
                "ppt/slideLayouts/_rels/slideLayout1.xml.rels",
                _build_rels_xml([
                    ("rId1", REL_SLIDE_MASTER, "../slideMasters/slideMaster1.xml"),
                ]),
            )
            zf.writestr("ppt/notesMasters/notesMaster1.xml", _build_notes_master_xml())
            zf.writestr(
                "ppt/notesMasters/_rels/notesMaster1.xml.rels",
                _build_rels_xml([
                    ("rId1", REL_THEME, "../theme/theme1.xml"),
                ]),
            )

            for idx in range(1, total_slides + 1):
                zf.writestr(f"ppt/slides/slide{idx}.xml", slide_xml_map[idx])
                zf.writestr(f"ppt/slides/_rels/slide{idx}.xml.rels", slide_rels_map[idx])
                zf.writestr(f"ppt/notesSlides/notesSlide{idx}.xml", notes_xml_map[idx])
                zf.writestr(f"ppt/notesSlides/_rels/notesSlide{idx}.xml.rels", notes_rels_map[idx])

            for media_path, media_bytes in media_parts.items():
                zf.writestr(media_path, media_bytes)

        # Verify-before-overwrite: check ZIP CRC integrity and parse every XML/rels part before replacing disk file
        pptx_payload = zip_buf.getvalue()
        with zipfile.ZipFile(io.BytesIO(pptx_payload), "r") as check_zf:
            bad_member = check_zf.testzip()
            if bad_member is not None:
                raise ValueError(f"Generated PPTX failed ZIP integrity check on member: {bad_member}")
            for member_name in check_zf.namelist():
                if member_name.lower().endswith((".xml", ".rels")):
                    ET.fromstring(check_zf.read(member_name))

        atomic_write_bytes(output_path, pptx_payload)
        return output_path

    @classmethod
    def _prepare_visual_media(
        cls,
        slide: SlideItem,
        mermaid_blocks: List[str],
        theme_spec: Dict[str, str],
        base_dir: Optional[str],
        register_media: Any,
        slide_rels: List[Tuple[str, str, str]],
        next_rid: List[int],
    ) -> Optional[Tuple[str, Optional[str], int, int, str]]:
        """Resolve an image or Mermaid diagram into `(raster_rid, svg_rid, img_w, img_h, descr)`."""
        # 1. Explicit slide image_path takes priority when present and valid
        if slide.image_path:
            primary_path, svg_path = _resolve_image_asset(slide.image_path, base_dir=base_dir)
            if primary_path:
                _, ext = os.path.splitext(primary_path)
                ext_low = ext.lower().lstrip(".")
                descr = os.path.basename(primary_path)
                if ext_low == "svg":
                    svg_bytes = _read_valid_svg_bytes(primary_path)
                    if svg_bytes:
                        png_bytes = _rasterize_svg_bytes_to_png_bytes(svg_bytes, dpi=600)
                        w, h = _probe_image_dimensions(png_bytes, "png")
                        png_target = register_media(png_bytes, "png", prefix="image")
                        svg_target = register_media(svg_bytes, "svg", prefix="image_vec_")
                        rid_png = f"rId{next_rid[0]}"
                        next_rid[0] += 1
                        rid_svg = f"rId{next_rid[0]}"
                        next_rid[0] += 1
                        slide_rels.append((rid_png, REL_IMAGE, png_target))
                        slide_rels.append((rid_svg, REL_IMAGE, svg_target))
                        return rid_png, rid_svg, w, h, descr
                else:
                    try:
                        if os.path.getsize(primary_path) > _MAX_PPTX_IMAGE_BYTES:
                            return None
                        with open(primary_path, "rb") as fh:
                            raw_img = fh.read(_MAX_PPTX_IMAGE_BYTES + 1)
                        if not raw_img or len(raw_img) > _MAX_PPTX_IMAGE_BYTES:
                            return None
                        # Enforce magic-byte validation so non-images renamed .png/.jpg are rejected
                        if ext_low == "png" and not raw_img.startswith(_PNG_MAGIC):
                            return None
                        if ext_low in ("jpg", "jpeg") and not raw_img.startswith(_JPEG_MAGIC):
                            return None
                        if raw_img:
                            w, h = _probe_image_dimensions(raw_img, ext_low)
                            raster_target = register_media(raw_img, ext_low, prefix="image")
                            rid_raster = f"rId{next_rid[0]}"
                            next_rid[0] += 1
                            slide_rels.append((rid_raster, REL_IMAGE, raster_target))

                            rid_svg: Optional[str] = None
                            if svg_path:
                                svg_bytes = _read_valid_svg_bytes(svg_path)
                                if svg_bytes:
                                    svg_target = register_media(svg_bytes, "svg", prefix="image_vec_")
                                    rid_svg = f"rId{next_rid[0]}"
                                    next_rid[0] += 1
                                    slide_rels.append((rid_svg, REL_IMAGE, svg_target))
                            return rid_raster, rid_svg, w, h, descr
                    except OSError as exc:
                        log_suppressed(_logger, f"Failed reading slide image {primary_path!r}", exc)

        # 2. Render first fenced ```mermaid diagram via MermaidRenderer.render_svg
        if mermaid_blocks:
            try:
                from .mermaid_renderer import MermaidRenderer

                m_theme = theme_spec.get("mermaid_theme", "light")
                svg_xml = MermaidRenderer.render_svg(mermaid_blocks[0], theme=m_theme)
                if svg_xml and "<svg" in svg_xml:
                    svg_bytes = svg_xml.encode("utf-8")
                    png_bytes = _rasterize_svg_bytes_to_png_bytes(svg_bytes, dpi=600)
                    w, h = _probe_image_dimensions(png_bytes, "png")
                    png_target = register_media(png_bytes, "png", prefix="mermaid")
                    svg_target = register_media(svg_bytes, "svg", prefix="mermaid_vec_")
                    rid_png = f"rId{next_rid[0]}"
                    next_rid[0] += 1
                    rid_svg = f"rId{next_rid[0]}"
                    next_rid[0] += 1
                    slide_rels.append((rid_png, REL_IMAGE, png_target))
                    slide_rels.append((rid_svg, REL_IMAGE, svg_target))
                    return rid_png, rid_svg, w, h, "Mermaid Vector Diagram"
            except Exception as exc:
                log_suppressed(_logger, "Failed rendering Mermaid diagram for PPTX slide", exc)

        return None

    @classmethod
    def _compile_single_slide(
        cls,
        slide: SlideItem,
        slide_num: int,
        total_slides: int,
        slide_w: int,
        slide_h: int,
        theme_spec: Dict[str, str],
        base_dir: Optional[str],
        register_media: Any,
        lang: str = DEFAULT_ENGLISH_LOCALE,
    ) -> Tuple[str, str]:
        """Compile a single `SlideItem` into `(slide_xml, slide_rels_xml)`."""
        norm_lang = normalize_english_locale(lang)
        norm_lang_attr = _xattr(norm_lang)
        bg_hex = _hex6(theme_spec["bg"])
        accent_hex = _hex6(theme_spec["accent"])
        text_hex = _hex6(theme_spec["text"])
        muted_hex = _hex6(theme_spec["muted"])
        font_h = theme_spec["font_heading"]
        font_b = theme_spec["font_body"]
        font_m = theme_spec["font_mono"]

        slide_rels: List[Tuple[str, str, str]] = [
            ("rId1", REL_SLIDE_LAYOUT, "../slideLayouts/slideLayout1.xml"),
            ("rId2", REL_NOTES_SLIDE, f"../notesSlides/notesSlide{slide_num}.xml"),
        ]
        next_rid = [3]
        shape_id = [2]

        def _next_sid() -> int:
            sid = shape_id[0]
            shape_id[0] += 1
            return sid

        # Parse inline tables if slide.table_data was not explicitly provided
        body_src = slide.body_markdown
        table_data = slide.table_data
        if table_data is None and "|" in body_src:
            body_src, parsed_tbl = _extract_tables_from_markdown(body_src)
            if parsed_tbl:
                table_data = parsed_tbl

        prose_md, mermaid_blocks, code_blocks = _extract_mermaid_and_code_blocks(body_src)

        effective_image_path = slide.image_path
        if not effective_image_path and prose_md:
            m_inline_img = _MD_IMAGE_RE.search(prose_md)
            if m_inline_img:
                effective_image_path = _extract_image_target_from_md_paren(m_inline_img.group(2))
                prose_md = (prose_md[: m_inline_img.start()] + prose_md[m_inline_img.end() :]).strip()

        slide_for_media = slide if effective_image_path == slide.image_path else SlideItem(
            title=slide.title,
            body_markdown=prose_md,
            speaker_notes=slide.speaker_notes,
            layout=slide.layout,
            image_path=effective_image_path,
            table_data=table_data,
            subtitle=slide.subtitle,
        )
        visual_media = cls._prepare_visual_media(
            slide=slide_for_media,
            mermaid_blocks=mermaid_blocks,
            theme_spec=theme_spec,
            base_dir=base_dir,
            register_media=register_media,
            slide_rels=slide_rels,
            next_rid=next_rid,
        )

        shapes: List[str] = []
        body_anim_targets: List[Tuple[int, int]] = []
        fallback_text_sid: Optional[int] = None

        def _append_body_shape(
            name: str,
            x: int,
            y: int,
            cx: int,
            cy: int,
            md_text: str,
            *,
            base_size_pt: float,
        ) -> None:
            sid = _next_sid()
            p_xml = _build_body_paragraphs_xml(md_text, theme_spec, base_size_pt=base_size_pt, lang=norm_lang)
            shapes.append(
                _build_text_shape_xml(
                    sid, name, x, y, cx, cy, p_xml, ph_type="body",
                )
            )
            p_cnt = _count_xml_paragraphs(p_xml)
            if p_cnt > 0:
                body_anim_targets.append((sid, p_cnt))

        margin_x = int(round(slide_w * 0.055))
        content_w = slide_w - 2 * margin_x
        footer_y = slide_h - 365760

        layout = slide.layout

        if layout == "title":
            # Hero left accent strip + centered title + subtitle
            shapes.append(_build_accent_bar_xml(_next_sid(), "AccentBar", 0, 0, 182880, slide_h, accent_hex))
            title_y = int(round(slide_h * 0.28))
            title_h = int(round(slide_h * 0.22))
            title_p = (
                f'<a:p><a:pPr algn="l"><a:buNone/></a:pPr>'
                f'{_build_runs_xml(slide.title or "Presentation", font_h, font_m, 40.0, text_hex, accent_hex, text_hex, force_bold=True, lang=norm_lang)}'
                f'</a:p>'
            )
            t_sid = _next_sid()
            fallback_text_sid = fallback_text_sid or t_sid
            shapes.append(
                _build_text_shape_xml(
                    t_sid, "Title", margin_x + 182880, title_y, content_w - 182880, title_h,
                    title_p, ph_type="ctrTitle", anchor="b",
                )
            )
            # Horizontal divider accent under title
            shapes.append(
                _build_accent_bar_xml(
                    _next_sid(), "TitleRule", margin_x + 182880, title_y + title_h + 91440,
                    int(round(content_w * 0.28)), 54864, accent_hex,
                )
            )
            if slide.subtitle:
                sub_p = (
                    f'<a:p><a:pPr algn="l"><a:buNone/></a:pPr>'
                    f'{_build_runs_xml(slide.subtitle, font_b, font_m, 20.0, muted_hex, accent_hex, muted_hex, lang=norm_lang)}'
                    f'</a:p>'
                )
                shapes.append(
                    _build_text_shape_xml(
                        _next_sid(), "Subtitle", margin_x + 182880, title_y + title_h + 228600,
                        content_w - 182880, int(round(slide_h * 0.16)), sub_p, ph_type="subTitle",
                    )
                )
            if prose_md:
                _append_body_shape(
                    "Content",
                    margin_x + 182880,
                    int(round(slide_h * 0.72)),
                    content_w - 182880,
                    int(round(slide_h * 0.18)),
                    prose_md,
                    base_size_pt=14.0,
                )
            if visual_media:
                r_rid, s_rid, iw, ih, descr = visual_media
                px, py, pcx, pcy = _fit_box_emu(
                    iw, ih, int(round(slide_w * 0.62)), int(round(slide_h * 0.22)),
                    int(round(slide_w * 0.32)), int(round(slide_h * 0.56)),
                )
                shapes.append(_build_picture_xml(_next_sid(), "Picture 1", descr, px, py, pcx, pcy, r_rid, s_rid))
        else:
            # Top accent bar + header for non-blank layouts
            content_top = margin_x
            if layout != "blank":
                shapes.append(_build_accent_bar_xml(_next_sid(), "TopAccent", 0, 0, slide_w, 73152, accent_hex))
                header_y = 228600
                header_h = 685800
                if slide.title:
                    title_p = (
                        f'<a:p><a:pPr algn="l"><a:buNone/></a:pPr>'
                        f'{_build_runs_xml(slide.title, font_h, font_m, 28.0, text_hex, accent_hex, text_hex, force_bold=True, lang=norm_lang)}'
                        f'</a:p>'
                    )
                    t_sid = _next_sid()
                    fallback_text_sid = fallback_text_sid or t_sid
                    shapes.append(
                        _build_text_shape_xml(
                            t_sid, "Title", margin_x, header_y, content_w, header_h,
                            title_p, ph_type="title", anchor="ctr",
                        )
                    )
                content_top = header_y + header_h + 45720
                if slide.subtitle:
                    sub_h = 365760
                    sub_p = (
                        f'<a:p><a:pPr algn="l"><a:buNone/></a:pPr>'
                        f'{_build_runs_xml(slide.subtitle, font_b, font_m, 14.0, muted_hex, accent_hex, muted_hex, lang=norm_lang)}'
                        f'</a:p>'
                    )
                    shapes.append(
                        _build_text_shape_xml(
                            _next_sid(), "Subtitle", margin_x, content_top, content_w, sub_h,
                            sub_p, ph_type="subTitle",
                        )
                    )
                    content_top += sub_h + 45720
                shapes.append(
                    _build_accent_bar_xml(
                        _next_sid(), "HeaderDivider", margin_x, content_top, content_w, 18288,
                        _hex6(theme_spec["border"]),
                    )
                )
                content_top += 137160
            elif slide.title:
                # Blank layout with explicit title renders title cleanly without chrome rule
                title_p = (
                    f'<a:p><a:pPr algn="l"><a:buNone/></a:pPr>'
                    f'{_build_runs_xml(slide.title, font_h, font_m, 24.0, text_hex, accent_hex, text_hex, force_bold=True, lang=norm_lang)}'
                    f'</a:p>'
                )
                t_sid = _next_sid()
                fallback_text_sid = fallback_text_sid or t_sid
                shapes.append(
                    _build_text_shape_xml(
                        t_sid, "Title", margin_x, margin_x, content_w, 548640, title_p, ph_type="title",
                    )
                )
                content_top = margin_x + 640080

            avail_h = max(1828800, footer_y - content_top - 137160)

            if layout == "two_column":
                gap = 274320
                col_w = (content_w - gap) // 2
                left_x = margin_x
                right_x = margin_x + col_w + gap
                if visual_media or table_data or code_blocks:
                    if prose_md:
                        _append_body_shape("ColumnLeft", left_x, content_top, col_w, avail_h, prose_md, base_size_pt=16.0)
                    if visual_media:
                        r_rid, s_rid, iw, ih, descr = visual_media
                        px, py, pcx, pcy = _fit_box_emu(iw, ih, right_x, content_top, col_w, avail_h)
                        shapes.append(_build_picture_xml(_next_sid(), "Picture 1", descr, px, py, pcx, pcy, r_rid, s_rid))
                    elif table_data:
                        shapes.append(_build_table_frame_xml(_next_sid(), right_x, content_top, col_w, avail_h, table_data, theme_spec, lang=norm_lang))
                    elif code_blocks:
                        code_lang, code = code_blocks[0]
                        shapes.append(_build_code_card_xml(_next_sid(), right_x, content_top, col_w, avail_h, code, theme_spec, code_lang, text_lang=norm_lang))
                else:
                    left_md, right_md = _split_two_columns(prose_md)
                    _append_body_shape("ColumnLeft", left_x, content_top, col_w, avail_h, left_md, base_size_pt=16.0)
                    if right_md:
                        _append_body_shape("ColumnRight", right_x, content_top, col_w, avail_h, right_md, base_size_pt=16.0)

            elif layout == "figure":
                fig_h = avail_h if not prose_md else int(round(avail_h * 0.78))
                if visual_media:
                    r_rid, s_rid, iw, ih, descr = visual_media
                    px, py, pcx, pcy = _fit_box_emu(iw, ih, margin_x, content_top, content_w, fig_h)
                    shapes.append(_build_picture_xml(_next_sid(), "Picture 1", descr, px, py, pcx, pcy, r_rid, s_rid))
                if prose_md:
                    cap_y = content_top + fig_h + 91440 if visual_media else content_top
                    cap_h = max(457200, avail_h - (cap_y - content_top))
                    _append_body_shape("Content", margin_x, cap_y, content_w, cap_h, prose_md, base_size_pt=14.0)

            elif layout == "table":
                tbl_h = avail_h if not prose_md else int(round(avail_h * 0.72))
                if table_data:
                    shapes.append(_build_table_frame_xml(_next_sid(), margin_x, content_top, content_w, tbl_h, table_data, theme_spec, lang=norm_lang))
                if prose_md:
                    note_y = content_top + tbl_h + 91440 if table_data else content_top
                    note_h = max(457200, avail_h - (note_y - content_top))
                    _append_body_shape("Content", margin_x, note_y, content_w, note_h, prose_md, base_size_pt=14.0)

            else:
                # "title_content" or "blank": intelligently balance prose + visual/table/code
                has_secondary = bool(visual_media or table_data or code_blocks)
                if prose_md and has_secondary:
                    gap = 228600
                    if visual_media:
                        left_w = int(round(content_w * 0.48))
                        right_w = content_w - left_w - gap
                        _append_body_shape("Content", margin_x, content_top, left_w, avail_h, prose_md, base_size_pt=16.0)
                        r_rid, s_rid, iw, ih, descr = visual_media
                        px, py, pcx, pcy = _fit_box_emu(iw, ih, margin_x + left_w + gap, content_top, right_w, avail_h)
                        shapes.append(_build_picture_xml(_next_sid(), "Picture 1", descr, px, py, pcx, pcy, r_rid, s_rid))
                    else:
                        top_h = int(round(avail_h * 0.42))
                        bot_y = content_top + top_h + 137160
                        bot_h = max(914400, avail_h - top_h - 137160)
                        _append_body_shape("Content", margin_x, content_top, content_w, top_h, prose_md, base_size_pt=16.0)
                        if table_data:
                            shapes.append(_build_table_frame_xml(_next_sid(), margin_x, bot_y, content_w, bot_h, table_data, theme_spec, lang=norm_lang))
                        elif code_blocks:
                            code_lang, code = code_blocks[0]
                            shapes.append(_build_code_card_xml(_next_sid(), margin_x, bot_y, content_w, bot_h, code, theme_spec, code_lang, text_lang=norm_lang))
                elif visual_media:
                    r_rid, s_rid, iw, ih, descr = visual_media
                    px, py, pcx, pcy = _fit_box_emu(iw, ih, margin_x, content_top, content_w, avail_h)
                    shapes.append(_build_picture_xml(_next_sid(), "Picture 1", descr, px, py, pcx, pcy, r_rid, s_rid))
                elif table_data:
                    shapes.append(_build_table_frame_xml(_next_sid(), margin_x, content_top, content_w, avail_h, table_data, theme_spec, lang=norm_lang))
                elif code_blocks:
                    code_lang, code = code_blocks[0]
                    shapes.append(_build_code_card_xml(_next_sid(), margin_x, content_top, content_w, avail_h, code, theme_spec, code_lang, text_lang=norm_lang))
                elif prose_md:
                    _append_body_shape("Content", margin_x, content_top, content_w, avail_h, prose_md, base_size_pt=17.5)

        # Subtle footer slide counter (except on blank slides)
        if layout != "blank":
            num_p = (
                f'<a:p><a:pPr algn="r"><a:buNone/></a:pPr>'
                f'<a:r><a:rPr lang="{norm_lang_attr}" sz="1000" dirty="0">'
                f'<a:solidFill><a:srgbClr val="{muted_hex}"/></a:solidFill>'
                f'<a:latin typeface="{_xattr(font_b)}"/>'
                f'</a:rPr><a:t>{slide_num} / {total_slides}</a:t></a:r></a:p>'
            )
            shapes.append(
                _build_text_shape_xml(
                    _next_sid(), "SlideNumber", slide_w - margin_x - 1371600, footer_y,
                    1371600, 274320, num_p, ph_type="sldNum", anchor="ctr",
                )
            )

        transition_xml = _build_transition_xml(slide.transition, slide.transition_ms)
        timing_xml = ""
        if slide.bullet_reveal:
            eff_targets = body_anim_targets or ([(fallback_text_sid, 1)] if fallback_text_sid else [])
            if eff_targets:
                timing_xml = _build_bullet_reveal_timing_xml(eff_targets)

        slide_xml = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:sld xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}">'
            f'<p:cSld>'
            f'<p:bg><p:bgPr><a:solidFill><a:srgbClr val="{bg_hex}"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>'
            f'<p:spTree>'
            f'<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            f'<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            f'<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            f'{"".join(shapes)}'
            f'</p:spTree>'
            f'</p:cSld>'
            f'<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'
            f'{transition_xml}'
            f'{timing_xml}'
            f'</p:sld>'
        )
        return slide_xml, _build_rels_xml(slide_rels)

    # ------------------------------------------------------------------
    # 3. Pure-Python OOXML .pptx Importer
    # ------------------------------------------------------------------

    @classmethod
    def import_pptx(cls, pptx_path: str) -> List[SlideItem]:
        """Parse an OOXML `.pptx` file into structured `SlideItem` objects.

        Orders slides strictly by `ppt/presentation.xml` `<p:sldIdLst>` (falling back
        to natural numeric order if absent), extracting titles, subtitles, body
        bullets/paragraphs/code blocks, native `<a:tbl>` tables, and per-slide
        `notesSlide*.xml` speaker notes.
        """
        if not pptx_path or not os.path.isfile(pptx_path):
            raise FileNotFoundError(f"PPTX file not found: {pptx_path}")

        slides: List[SlideItem] = []
        try:
            zf_ctx = zipfile.ZipFile(pptx_path, "r")
        except (
            zipfile.BadZipFile,
            zipfile.LargeZipFile,
            zlib.error,
            UnicodeDecodeError,
            EOFError,
            RuntimeError,
            NotImplementedError,
            struct.error,
            OSError,
        ) as exc:
            raise ValueError(f"Corrupt or unreadable PPTX archive {os.path.basename(pptx_path)!r}: {exc}") from exc

        try:
            with zf_ctx as zf:
                total_budget = [0]
                xml_cache = cls._validate_pptx_archive(zf, total_budget=total_budget, return_xml_cache=True) or {}
                names = set(zf.namelist())
                ordered_slide_paths = cls._resolve_ordered_slide_paths(
                    zf, names, total_budget=total_budget, xml_cache=xml_cache
                )

                for idx, slide_member in enumerate(ordered_slide_paths, start=1):
                    if slide_member not in names:
                        continue
                    slide_bytes = (
                        xml_cache[slide_member]
                        if slide_member in xml_cache
                        else cls._read_zip_member_bounded(
                            zf, slide_member, total_budget=total_budget, force_xxe_check=True
                        )
                    )
                    _assert_no_xml_xxe(slide_bytes, slide_member)
                    try:
                        slide_root = ET.fromstring(slide_bytes)
                    except ET.ParseError as exc:
                        raise ValueError(f"Malformed XML in PPTX slide {slide_member!r}: {exc}") from exc

                    notes_text = cls._extract_notes_for_slide(
                        zf, names, slide_member, total_budget=total_budget, xml_cache=xml_cache
                    )
                    item = cls._parse_imported_slide_xml(slide_root, notes_text=notes_text, slide_idx=idx)
                    slides.append(item)
        except ValueError:
            raise
        except (
            zipfile.BadZipFile,
            zipfile.LargeZipFile,
            zlib.error,
            UnicodeDecodeError,
            ET.ParseError,
            EOFError,
            RuntimeError,
            NotImplementedError,
            struct.error,
            OSError,
        ) as exc:
            raise ValueError(f"Corrupt or unreadable PPTX archive {os.path.basename(pptx_path)!r}: {exc}") from exc

        return slides

    @staticmethod
    def _normalize_zip_rel_target(base_part: str, target: str) -> str:
        """Resolve a relative OPC relationship target against `base_part` into a normalized ZIP path."""
        clean_t = str(target or "").replace("\\", "/").strip()
        if clean_t.startswith("/"):
            return clean_t.lstrip("/")
        base_dir = os.path.dirname(base_part)
        combined = os.path.normpath(os.path.join(base_dir, clean_t)).replace("\\", "/")
        return combined.lstrip("/")

    @classmethod
    def _resolve_ordered_slide_paths(
        cls,
        zf: zipfile.ZipFile,
        names: set,
        total_budget: Optional[List[int]] = None,
        xml_cache: Optional[Dict[str, bytes]] = None,
    ) -> List[str]:
        """Determine exact slide ZIP paths ordered by `ppt/presentation.xml` `<p:sldIdLst>`."""
        pres_path = "ppt/presentation.xml"
        pres_rels_path = "ppt/_rels/presentation.xml.rels"
        ordered: List[str] = []

        def _get_bytes(member: str) -> bytes:
            if xml_cache is not None and member in xml_cache:
                raw = xml_cache[member]
            else:
                raw = cls._read_zip_member_bounded(zf, member, total_budget=total_budget, force_xxe_check=True)
            _assert_no_xml_xxe(raw, member)
            return raw

        if pres_path in names and pres_rels_path in names:
            try:
                rels_root = ET.fromstring(_get_bytes(pres_rels_path))
                rid_to_target: Dict[str, str] = {}
                for rel in rels_root:
                    if rel.tag.endswith("Relationship"):
                        if (rel.attrib.get("TargetMode") or "").strip().lower() == "external":
                            continue
                        rid = rel.attrib.get("Id", "")
                        tgt = rel.attrib.get("Target", "")
                        if rid and tgt:
                            rid_to_target[rid] = cls._normalize_zip_rel_target(pres_path, tgt)

                pres_root = ET.fromstring(_get_bytes(pres_path))
                sld_id_lst = pres_root.find(f"{{{P_NS}}}sldIdLst")
                if sld_id_lst is not None:
                    for sld_id in sld_id_lst.findall(f"{{{P_NS}}}sldId"):
                        rid = sld_id.attrib.get(f"{{{R_NS}}}id") or sld_id.attrib.get("r:id", "")
                        target = rid_to_target.get(rid)
                        if target and target in names:
                            ordered.append(target)
            except ET.ParseError as exc:
                raise ValueError(f"Malformed XML in PPTX presentation metadata: {exc}") from exc

        if ordered:
            return ordered

        # Fallback: natural numeric order over ppt/slides/slide*.xml
        def _slide_sort_key(path: str) -> Tuple[int, str]:
            m = re.search(r"slide(\d+)\.xml$", path)
            return (int(m.group(1)) if m else 999999, path)

        return sorted(
            (n for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml")),
            key=_slide_sort_key,
        )

    @classmethod
    def _extract_notes_for_slide(
        cls,
        zf: zipfile.ZipFile,
        names: set,
        slide_member: str,
        total_budget: Optional[List[int]] = None,
        xml_cache: Optional[Dict[str, bytes]] = None,
    ) -> str:
        """Locate and parse the matching `notesSlide*.xml` speaker notes for `slide_member`."""
        slide_dir = os.path.dirname(slide_member)
        slide_base = os.path.basename(slide_member)
        rels_member = f"{slide_dir}/_rels/{slide_base}.rels"
        if rels_member not in names:
            return ""

        def _get_bytes(member: str) -> bytes:
            if xml_cache is not None and member in xml_cache:
                raw = xml_cache[member]
            else:
                raw = cls._read_zip_member_bounded(zf, member, total_budget=total_budget, force_xxe_check=True)
            _assert_no_xml_xxe(raw, member)
            return raw

        try:
            rels_root = ET.fromstring(_get_bytes(rels_member))
        except ET.ParseError as exc:
            raise ValueError(f"Malformed XML in PPTX slide rels {rels_member!r}: {exc}") from exc

        notes_target: Optional[str] = None
        for rel in rels_root:
            if not rel.tag.endswith("Relationship"):
                continue
            if (rel.attrib.get("TargetMode") or "").strip().lower() == "external":
                continue
            rtype = rel.attrib.get("Type", "")
            if rtype.endswith("/notesSlide") or rtype == REL_NOTES_SLIDE:
                cand = cls._normalize_zip_rel_target(slide_member, rel.attrib.get("Target", ""))
                if cand in names:
                    notes_target = cand
                    break

        if not notes_target:
            return ""

        try:
            notes_root = ET.fromstring(_get_bytes(notes_target))
        except ET.ParseError as exc:
            raise ValueError(f"Malformed XML in PPTX notes {notes_target!r}: {exc}") from exc

        lines: List[str] = []
        for sp in notes_root.iter(f"{{{P_NS}}}sp"):
            ph = sp.find(f".//{{{P_NS}}}ph")
            ph_type = ph.attrib.get("type", "") if ph is not None else ""
            if ph_type in ("sldImg", "sldNum", "hdr", "ftr", "dt"):
                continue
            tx_body = sp.find(f"{{{P_NS}}}txBody")
            if tx_body is None:
                continue
            for p_el in tx_body.findall(f"{{{A_NS}}}p"):
                p_txt = "".join(t.text or "" for t in p_el.iter(f"{{{A_NS}}}t"))
                lines.append(p_txt)

        return "\n".join(lines).strip()

    @classmethod
    def _parse_imported_slide_xml(cls, slide_root: ET.Element, notes_text: str, slide_idx: int) -> SlideItem:
        """Extract `SlideItem` fields from a parsed `ppt/slides/slide*.xml` element tree."""
        title = ""
        subtitle = ""
        is_center_title = False
        body_sections: List[str] = []
        col_blocks: List[str] = []
        table_data: Optional[List[List[str]]] = None
        has_picture = False

        # Parse OOXML <p:transition> and <p:timing> for lossless round-trip
        parsed_transition = "none"
        parsed_transition_ms = 500
        trans_el = slide_root.find(f"{{{P_NS}}}transition")
        if trans_el is not None:
            for t_child in list(trans_el):
                t_local = t_child.tag.split("}", 1)[-1].lower()
                if t_local in VALID_TRANSITIONS and t_local != "none":
                    parsed_transition = t_local
                    break
            raw_dur = trans_el.attrib.get(f"{{{P14_NS}}}dur") or trans_el.attrib.get("dur")
            if raw_dur:
                try:
                    parsed_transition_ms = max(100, min(10000, int(raw_dur)))
                except ValueError as exc:
                    log_suppressed(_logger, "Failed parsing transition p14:dur", exc)
            else:
                spd_map = {"fast": 250, "med": 500, "slow": 1000}
                parsed_transition_ms = spd_map.get(str(trans_el.attrib.get("spd", "med")).lower(), 500)

        parsed_bullet_reveal = False
        timing_el = slide_root.find(f"{{{P_NS}}}timing")
        if timing_el is not None:
            bld_p = timing_el.find(f".//{{{P_NS}}}bldP")
            p_rg = timing_el.find(f".//{{{P_NS}}}pRg")
            if (bld_p is not None and bld_p.attrib.get("build", "p") == "p") or p_rg is not None:
                parsed_bullet_reveal = True

        sp_tree = slide_root.find(f"{{{P_NS}}}cSld/{{{P_NS}}}spTree")
        if sp_tree is None:
            return SlideItem(
                title=f"Slide {slide_idx}",
                speaker_notes=notes_text,
                transition=parsed_transition,
                transition_ms=parsed_transition_ms,
                bullet_reveal=parsed_bullet_reveal,
            )

        def _flatten_sp_tree(container: ET.Element, depth: int = 0) -> List[ET.Element]:
            if depth > 12:
                return []
            flat: List[ET.Element] = []
            for ch in list(container):
                loc = ch.tag.split("}", 1)[-1]
                if loc == "grpSp":
                    flat.extend(_flatten_sp_tree(ch, depth + 1))
                else:
                    flat.append(ch)
            return flat

        for child in _flatten_sp_tree(sp_tree):
            local = child.tag.split("}", 1)[-1]

            if local == "pic":
                has_picture = True
                continue

            if local == "graphicFrame":
                tbl_el = child.find(f".//{{{A_NS}}}tbl")
                if tbl_el is not None and table_data is None:
                    rows: List[List[str]] = []
                    for tr in tbl_el.findall(f"{{{A_NS}}}tr"):
                        row_vals: List[str] = []
                        for tc in tr.findall(f"{{{A_NS}}}tc"):
                            cell_paras: List[str] = []
                            for p_el in tc.findall(f".//{{{A_NS}}}p"):
                                pt = "".join(t.text or "" for t in p_el.iter(f"{{{A_NS}}}t")).strip()
                                if pt:
                                    cell_paras.append(pt)
                            row_vals.append(" ".join(cell_paras))
                        if row_vals:
                            rows.append(row_vals)
                    if rows:
                        table_data = rows
                continue

            if local != "sp":
                continue

            c_nv = child.find(f"{{{P_NS}}}nvSpPr/{{{P_NS}}}cNvPr")
            sp_name = c_nv.attrib.get("name", "") if c_nv is not None else ""
            ph = child.find(f"{{{P_NS}}}nvSpPr/{{{P_NS}}}nvPr/{{{P_NS}}}ph")
            ph_type = ph.attrib.get("type", "") if ph is not None else ""

            if ph_type in ("sldNum", "ftr", "dt", "hdr") or sp_name in ("SlideNumber", "AccentBar", "TopAccent", "TitleRule", "HeaderDivider"):
                continue

            tx_body = child.find(f"{{{P_NS}}}txBody")
            if tx_body is None:
                continue

            if ph_type in ("title", "ctrTitle") or (not title and sp_name.lower() == "title"):
                t_lines = [
                    "".join(t.text or "" for t in p_el.iter(f"{{{A_NS}}}t")).strip()
                    for p_el in tx_body.findall(f"{{{A_NS}}}p")
                ]
                joined_t = " ".join(x for x in t_lines if x).strip()
                if joined_t:
                    title = joined_t
                    if ph_type == "ctrTitle":
                        is_center_title = True
                continue

            if ph_type == "subTitle" or (not subtitle and sp_name.lower() == "subtitle"):
                s_lines = [
                    "".join(t.text or "" for t in p_el.iter(f"{{{A_NS}}}t")).strip()
                    for p_el in tx_body.findall(f"{{{A_NS}}}p")
                ]
                joined_s = " ".join(x for x in s_lines if x).strip()
                if joined_s:
                    subtitle = joined_s
                continue

            if sp_name.startswith("CodeBlock_"):
                lang = sp_name[len("CodeBlock_") :]
                lang_clean = "" if lang == "text" else lang
                code_lines = [
                    "".join(t.text or "" for t in p_el.iter(f"{{{A_NS}}}t"))
                    for p_el in tx_body.findall(f"{{{A_NS}}}p")
                ]
                if lang_clean and code_lines and code_lines[0].strip().lower() == lang_clean.lower():
                    code_lines = code_lines[1:]
                body_sections.append(f"```{lang_clean}\n" + "\n".join(code_lines) + "\n```")
                continue

            extracted_md = cls._extract_txbody_markdown(tx_body)
            if extracted_md:
                if sp_name in ("ColumnLeft", "ColumnRight"):
                    col_blocks.append(extracted_md)
                else:
                    body_sections.append(extracted_md)

        if len(col_blocks) >= 2:
            body_markdown = "\n\n<!-- col -->\n\n".join(col_blocks)
        else:
            all_parts = col_blocks + body_sections
            body_markdown = "\n\n".join(p for p in all_parts if p).strip()

        if is_center_title and not body_markdown and not table_data:
            layout = "title"
        elif len(col_blocks) >= 2:
            layout = "two_column"
        elif table_data and not body_markdown:
            layout = "table"
        elif has_picture and not body_markdown and not table_data:
            layout = "figure"
        elif not title and not subtitle:
            layout = "blank"
        else:
            layout = "title_content"

        if not title and layout != "blank":
            title = f"Slide {slide_idx}"

        return SlideItem(
            title=title,
            body_markdown=body_markdown,
            speaker_notes=notes_text,
            layout=layout,
            image_path="",
            table_data=table_data,
            subtitle=subtitle,
            transition=parsed_transition,
            transition_ms=parsed_transition_ms,
            bullet_reveal=parsed_bullet_reveal,
        )

    @staticmethod
    def _extract_txbody_markdown(tx_body: ET.Element) -> str:
        """Convert a DrawingML `<p:txBody>` back into clean Markdown lines."""
        md_lines: List[str] = []
        auto_num = 0
        for p_el in tx_body.findall(f"{{{A_NS}}}p"):
            p_pr = p_el.find(f"{{{A_NS}}}pPr")
            lvl = 0
            is_bullet = False
            is_ordered = False
            if p_pr is not None:
                try:
                    lvl = max(0, int(p_pr.attrib.get("lvl", "0")))
                except ValueError:
                    lvl = 0
                has_bu_none = p_pr.find(f"{{{A_NS}}}buNone") is not None
                has_bu_char = p_pr.find(f"{{{A_NS}}}buChar") is not None
                has_bu_auto = p_pr.find(f"{{{A_NS}}}buAutoNum") is not None
                if not has_bu_none:
                    if has_bu_auto:
                        is_ordered = True
                    elif has_bu_char:
                        is_bullet = True

            run_chunks: List[str] = []
            for r_el in list(p_el):
                rloc = r_el.tag.split("}", 1)[-1]
                if rloc == "br":
                    run_chunks.append("\n")
                    continue
                if rloc != "r":
                    continue
                t_el = r_el.find(f"{{{A_NS}}}t")
                txt = t_el.text if (t_el is not None and t_el.text is not None) else ""
                if not txt:
                    continue
                r_pr = r_el.find(f"{{{A_NS}}}rPr")
                is_b = r_pr is not None and r_pr.attrib.get("b") in ("1", "true")
                is_i = r_pr is not None and r_pr.attrib.get("i") in ("1", "true")
                latin = r_pr.find(f"{{{A_NS}}}latin") if r_pr is not None else None
                face = (latin.attrib.get("typeface", "") if latin is not None else "").lower()
                is_mono = any(k in face for k in ("consolas", "mono", "courier"))

                if txt.strip():
                    lead = txt[: len(txt) - len(txt.lstrip())]
                    trail = txt[len(txt.rstrip()) :]
                    core = txt.strip()
                    if is_mono and not is_b and not is_i:
                        run_chunks.append(f"{lead}`{core}`{trail}")
                    elif is_b and is_i:
                        run_chunks.append(f"{lead}***{core}***{trail}")
                    elif is_b:
                        run_chunks.append(f"{lead}**{core}**{trail}")
                    elif is_i:
                        run_chunks.append(f"{lead}*{core}*{trail}")
                    else:
                        run_chunks.append(txt)
                else:
                    run_chunks.append(txt)

            line_text = "".join(run_chunks).strip()
            if not line_text:
                continue

            indent = "  " * lvl
            if is_ordered:
                auto_num += 1
                md_lines.append(f"{indent}{auto_num}. {line_text}")
            elif is_bullet:
                auto_num = 0
                md_lines.append(f"{indent}- {line_text}")
            else:
                auto_num = 0
                md_lines.append(line_text)

        return "\n".join(md_lines).strip()

    # ------------------------------------------------------------------
    # 4. Live HTML/SVG Slide Canvas Preview Renderer (for Slide Studio UI)
    # ------------------------------------------------------------------

    @classmethod
    def render_slide_preview_html(
        cls,
        slide: SlideItem,
        theme: str = "academic_light",
        aspect: str = "16:9",
        slide_num: int = 1,
        total_slides: int = 1,
        base_dir: Optional[str] = None,
    ) -> str:
        """Render a self-contained offline HTML5/SVG preview card for `SlideDeckStudioTab`."""
        _tkey, spec = cls.resolve_theme(theme)
        is_43 = aspect == "4:3"
        card_w = "560px" if is_43 else "680px"
        card_min_h = "420px" if is_43 else "382px"

        body_src = slide.body_markdown
        table_data = slide.table_data
        if table_data is None and "|" in body_src:
            body_src, parsed_tbl = _extract_tables_from_markdown(body_src)
            if parsed_tbl:
                table_data = parsed_tbl
        prose_md, mermaid_blocks, code_blocks = _extract_mermaid_and_code_blocks(body_src)

        def _inline_html(txt: str) -> str:
            out: List[str] = []
            for r in _parse_inline_runs(txt):
                esc = html_mod.escape(str(r["text"]))
                if r["code"]:
                    out.append(
                        f'<code style="background:{spec["code_bg"]};color:{spec["code_text"]};'
                        f'padding:1px 4px;border-radius:3px;font-family:monospace;">{esc}</code>'
                    )
                elif r["bold"] and r["italic"]:
                    out.append(f"<b><i>{esc}</i></b>")
                elif r["bold"]:
                    out.append(f"<b>{esc}</b>")
                elif r["italic"]:
                    out.append(f"<i>{esc}</i>")
                elif r["link"]:
                    out.append(f'<span style="color:{spec["accent"]};text-decoration:underline;">{esc}</span>')
                else:
                    out.append(esc)
            return "".join(out)

        def _prose_html(md_txt: str) -> str:
            if not md_txt.strip():
                return ""
            blocks: List[str] = []
            in_ul = False
            for ln in md_txt.splitlines():
                s = ln.strip()
                if not s:
                    if in_ul:
                        blocks.append("</ul>")
                        in_ul = False
                    continue
                m_b = _BULLET_LINE_RE.match(ln)
                m_o = _ORDERED_LINE_RE.match(ln)
                if m_b or m_o:
                    if not in_ul:
                        blocks.append('<ul style="margin:6px 0 6px 20px;padding:0;">')
                        in_ul = True
                    item_txt = (m_b.group(2) if m_b else m_o.group(2)).strip()
                    blocks.append(f'<li style="margin:4px 0;">{_inline_html(item_txt)}</li>')
                else:
                    if in_ul:
                        blocks.append("</ul>")
                        in_ul = False
                    blocks.append(f'<p style="margin:6px 0;">{_inline_html(s)}</p>')
            if in_ul:
                blocks.append("</ul>")
            return "".join(blocks)

        visual_html = ""
        if slide.image_path:
            p_path, s_path = _resolve_image_asset(slide.image_path, base_dir=base_dir)
            if s_path:
                svg_bytes = _read_valid_svg_bytes(s_path)
                if svg_bytes:
                    b64 = base64.b64encode(svg_bytes).decode("ascii")
                    visual_html = (
                        f'<div style="text-align:center;margin:8px 0;">'
                        f'<img src="data:image/svg+xml;base64,{b64}" '
                        f'style="max-width:100%;max-height:210px;border:1px solid {spec["border"]};border-radius:4px;"/>'
                        f'</div>'
                    )
            elif p_path:
                try:
                    with open(p_path, "rb") as fh:
                        img_b = fh.read()
                    ext_l = os.path.splitext(p_path)[1].lower().lstrip(".")
                    mime = "image/jpeg" if ext_l in ("jpg", "jpeg") else "image/png"
                    b64 = base64.b64encode(img_b).decode("ascii")
                    visual_html = (
                        f'<div style="text-align:center;margin:8px 0;">'
                        f'<img src="data:{mime};base64,{b64}" '
                        f'style="max-width:100%;max-height:210px;border:1px solid {spec["border"]};border-radius:4px;"/>'
                        f'</div>'
                    )
                except OSError as exc:
                    log_suppressed(_logger, f"Failed loading preview image {p_path!r}", exc)
            else:
                visual_html = (
                    f'<div style="padding:10px;border:1px dashed {spec["border"]};color:{spec["muted"]};'
                    f'text-align:center;font-size:12px;">Image: {html_mod.escape(slide.image_path)}</div>'
                )
        elif mermaid_blocks:
            try:
                from .mermaid_renderer import MermaidRenderer

                svg_str = MermaidRenderer.render_svg(
                    mermaid_blocks[0], theme=spec.get("mermaid_theme", "light")
                )
                b64 = base64.b64encode(svg_str.encode("utf-8")).decode("ascii")
                visual_html = (
                    f'<div style="text-align:center;margin:8px 0;">'
                    f'<img src="data:image/svg+xml;base64,{b64}" '
                    f'style="max-width:100%;max-height:210px;border:1px solid {spec["border"]};border-radius:4px;"/>'
                    f'</div>'
                )
            except Exception as exc:
                log_suppressed(_logger, "Failed rendering Mermaid preview SVG", exc)

        table_html = ""
        if table_data:
            rows_h: List[str] = []
            for r_i, row in enumerate(table_data):
                bg_r = spec["table_header_bg"] if r_i == 0 else (spec["table_stripe_bg"] if r_i % 2 == 0 else spec["surface"])
                fg_r = spec["table_header_text"] if r_i == 0 else spec["text"]
                tag = "th" if r_i == 0 else "td"
                cells_h = "".join(
                    f'<{tag} style="border:1px solid {spec["border"]};padding:5px 8px;text-align:left;">'
                    f'{html_mod.escape(str(c))}</{tag}>'
                    for c in row
                )
                rows_h.append(f'<tr style="background:{bg_r};color:{fg_r};">{cells_h}</tr>')
            table_html = (
                f'<table style="width:100%;border-collapse:collapse;font-size:12px;margin:8px 0;">'
                f'{"".join(rows_h)}</table>'
            )

        code_html = ""
        if code_blocks:
            lang, code = code_blocks[0]
            code_html = (
                f'<pre style="background:{spec["code_bg"]};color:{spec["code_text"]};'
                f'border:1px solid {spec["border"]};border-radius:4px;padding:8px 10px;'
                f'font-family:monospace;font-size:11px;white-space:pre-wrap;margin:8px 0;">'
                f'{html_mod.escape(code)}</pre>'
            )

        title_esc = html_mod.escape(slide.title or "")
        sub_esc = html_mod.escape(slide.subtitle or "")

        muted_color = spec["muted"]
        if slide.layout == "title":
            sub_block = (
                f'<div style="color:{muted_color};font-size:16px;margin-bottom:12px;">{sub_esc}</div>'
                if sub_esc
                else ""
            )
            inner_html = (
                f'<div style="border-left:8px solid {spec["accent"]};padding:48px 28px 36px 28px;'
                f'min-height:{card_min_h};box-sizing:border-box;">'
                f'<h1 style="margin:0 0 12px 0;font-size:28px;color:{spec["text"]};">{title_esc}</h1>'
                f'<div style="width:120px;height:4px;background:{spec["accent"]};margin:0 0 16px 0;"></div>'
                f'{sub_block}'
                f'{_prose_html(prose_md)}{visual_html}'
                f'</div>'
            )
        else:
            header_html = ""
            if slide.layout != "blank":
                sub_block = (
                    f'<div style="font-size:12px;color:{muted_color};margin-top:2px;">{sub_esc}</div>'
                    if sub_esc
                    else ""
                )
                header_html = (
                    f'<div style="height:5px;background:{spec["accent"]};"></div>'
                    f'<div style="padding:14px 22px 8px 22px;border-bottom:1px solid {spec["border"]};">'
                    f'<div style="font-size:20px;font-weight:700;color:{spec["text"]};">{title_esc}</div>'
                    f'{sub_block}'
                    f'</div>'
                )
            if slide.layout == "two_column" and not (visual_html or table_html or code_html):
                l_md, r_md = _split_two_columns(prose_md)
                body_content = (
                    f'<table style="width:100%;border-collapse:collapse;"><tr>'
                    f'<td style="width:50%;vertical-align:top;padding-right:10px;">{_prose_html(l_md)}</td>'
                    f'<td style="width:50%;vertical-align:top;padding-left:10px;">{_prose_html(r_md)}</td>'
                    f'</tr></table>'
                )
            else:
                body_content = f'{_prose_html(prose_md)}{visual_html}{table_html}{code_html}'

            fx_badges: List[str] = []
            if slide.transition != "none":
                fx_badges.append(f"Transition: {slide.transition} ({slide.transition_ms}ms)")
            if slide.bullet_reveal:
                fx_badges.append("Click Bullet Reveal")
            fx_suffix = f" · {' · '.join(fx_badges)}" if fx_badges else ""
            inner_html = (
                f'{header_html}'
                f'<div style="padding:14px 22px 24px 22px;font-size:13px;line-height:1.45;">'
                f'{body_content}'
                f'</div>'
                f'<div style="text-align:right;padding:4px 16px 10px 16px;font-size:10px;color:{spec["muted"]};">'
                f'{slide_num} / {total_slides} ({html_mod.escape(aspect)} · {html_mod.escape(slide.layout)}{html_mod.escape(fx_suffix)})'
                f'</div>'
            )

        return (
            f'<!DOCTYPE html><html><body style="margin:0;padding:12px;background:transparent;'
            f'font-family:{spec["font_body"]},Segoe UI,Arial,sans-serif;">'
            f'<div style="max-width:{card_w};min-height:{card_min_h};margin:0 auto;'
            f'background:{spec["bg"]};color:{spec["text"]};'
            f'border:1px solid {spec["border"]};border-radius:6px;overflow:hidden;">'
            f'{inner_html}'
            f'</div></body></html>'
        )


__all__ = [
    "SUPPORTED_ENGLISH_LOCALES",
    "DEFAULT_ENGLISH_LOCALE",
    "normalize_english_locale",
    "ASVG_NS",
    "A_NS",
    "P14_NS",
    "P_NS",
    "R_NS",
    "SVG_CONTENT_TYPE",
    "SVG_EXT_URI",
    "VALID_LAYOUTS",
    "VALID_TRANSITIONS",
    "SlideItem",
    "PptxExporter",
]
