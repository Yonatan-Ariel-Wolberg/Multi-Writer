"""
Multi-Writer — VectorPlot & FlowSketch: Offline Interactive SVG Annotator
==============================================================================
Module:       multi_writer.data_studio.svg_annotator
Layer:        Data Studio — VectorPlot / FlowSketch SVG Editor
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (dataclasses, html, importlib, json, math, os, re,
              shutil, subprocess, tempfile, xml.etree.ElementTree);
              `multi_writer.data_studio.plotter`; optional
              `multiwriter.docx_engine.svg_vector`, LGPLv3 `PySide6` via `qt_compat`

Purpose:
    Provides an offline pure-MIT vector figure annotation model
    (`AnnotationLayer`, `SvgAnnotationCanvas`) and interactive Qt6 widget
    (`SvgAnnotatorWidget`) for polishing VectorPlot/FlowSketch journal figures
    with arrows, Bezier curves, panel badges, scale bars, 7 scientific vector
    stencils, layer alignment, and `.svg`/600-DPI `.png`/vector `.pdf` export.

Security & Rootless Invariants:
    - Every exported SVG passes `ET.fromstring()` validation; strips illegal
      XML 1.0 control bytes, XML-escapes user text, scrubs `<script>`/`on*`
      handlers from loaded base SVGs, and uses SafeLedger atomic writes.
    - Zero dynamic code evaluation, LGPLv3 `PySide6`-first via `qt_compat`.

Key Exports:
    - `SVG_NS`, `XLINK_NS`, `PX_PER_MM`, `JOURNAL_CANVAS_PRESETS`,
      `SUPPORTED_PRIMITIVES`, `ALIGN_MODES`, `SCIENTIFIC_STENCILS`
    - `mm_to_px`, `px_to_mm`, `list_scientific_stencils`,
      `render_stencil_svg_elements`, `detect_inkscape`,
      `build_inkscape_handoff_cmd`
    - `AnnotationLayer`, `SvgAnnotationCanvas`, `SvgAnnotatorWidget`
"""

from __future__ import annotations

import copy
import html
import importlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write
from ..ui.qt_compat import QT_AVAILABLE, QT_BINDING, QtCore, QtGui, QtWidgets, Signal
from ..ui.theme import get_theme_tokens, normalize_theme_mode
from .plotter import TableauPlotterEngine

_logger = get_logger("data_studio.svg_annotator")

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"

ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)

PX_PER_MM = 96.0 / 25.4  # CSS standard 96 px/in = 3.779527559 px/mm

# Journal-standard physical figure presets: preset_key -> (width_mm, height_mm)
JOURNAL_CANVAS_PRESETS: Dict[str, Tuple[float, float]] = {
    "85mm": (85.0, 65.0),
    "120mm": (120.0, 85.0),
    "170mm": (170.0, 110.0),
    "180x220mm": (180.0, 220.0),
}

SUPPORTED_PRIMITIVES: Tuple[str, ...] = (
    "arrow",
    "bezier",
    "text",
    "panel_badge",
    "rect",
    "ellipse",
    "scale_bar",
    "stencil",
    "group",
)

ALIGN_MODES: Tuple[str, ...] = (
    "left",
    "center",
    "right",
    "top",
    "middle",
    "bottom",
    "distribute_h",
    "distribute_v",
)

DEFAULT_FONT_FAMILY = "DejaVu Sans, Liberation Sans, Helvetica, Arial, sans-serif"

_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_RGB_COLOR_RE = re.compile(r"^rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}(?:\s*,\s*(?:0|1|0?\.\d+))?\s*\)$")
_NAMED_COLOR_RE = re.compile(r"^[a-zA-Z]{3,24}$")
_DASHARRAY_RE = re.compile(r"^[0-9.,\s]+$")
_FONT_WEIGHT_RE = re.compile(r"^(?:normal|bold|bolder|lighter|[1-9]00)$")
_TEXT_ANCHOR_ALLOWED = frozenset({"start", "middle", "end"})
_DIM_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(px|pt|in|mm|cm)?\s*$", re.IGNORECASE)
_SVG_ALLOWED_NS = "http://www.w3.org/2000/svg"
_UNSAFE_SVG_TAGS = frozenset({
    "script", "style", "iframe", "object", "embed", "applet", "foreignobject",
    "animate", "set", "animatetransform", "animatemotion", "animatecolor",
    "discard", "mpath", "handler", "listener", "meta", "link", "base",
    "img", "source", "video", "audio", "track", "form", "input", "button",
    "textarea", "select", "frame", "frameset", "picture",
    "body", "html", "head", "table", "thead", "tbody", "tfoot", "tr", "td", "th",
})
_SVG_BLOCKED_ATTRS = frozenset({
    "srcset", "poster", "ping", "codebase", "archive",
    "longdesc", "usemap", "dynsrc", "lowsrc",
    "base", "manifest", "profile", "background",
})
_UNSAFE_HREF_RE = re.compile(
    r"^(?:javascript|vbscript|file|http|https|ftp|data:text/html|data:image/svg\+xml|data:application)",
    re.IGNORECASE,
)
_SAFE_RASTER_DATA_URI_RE = re.compile(
    r"^data:image/(?:png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=\s]+$",
    re.IGNORECASE,
)
_DTD_OR_ENTITY_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_DTD_OR_ENTITY_BYTES_RE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_CSS_HEX_ESCAPE_RE = re.compile(r"\\([0-9a-fA-F]{1,6})[ \t\r\n\f]?")
_CSS_CHAR_ESCAPE_RE = re.compile(r"\\([^\r\n\f0-9a-fA-F])")
_CSS_COMMENT_RE = re.compile(r"/\*[\s\S]*?\*/")
_UNSAFE_CSS_STYLE_RE = re.compile(
    r"(?:@import\b|javascript\s*:|vbscript\s*:|data\s*:\s*text/html|data\s*:\s*image/svg\+xml|"
    r"expression\s*\(|behavior\s*:|-moz-binding\s*:|"
    r"(?<![A-Za-z0-9_-])(?:-(?:webkit|moz|o|ms)-)?(?:src|image|image-set|cross-fade|element)\s*\(|"
    r"url\s*\(\s*(?:['\"]\s*(?![\s#])|(?![\s'\"#])))",
    re.IGNORECASE,
)
_SVG_PRESENTATION_URL_ATTRS = frozenset({
    "filter", "fill", "stroke", "clip-path", "mask", "mask-image",
    "marker", "marker-start", "marker-mid", "marker-end",
    "cursor", "shape-inside", "shape-subtract", "offset-path",
    "background", "background-image", "list-style", "list-style-image",
    "border-image", "border-image-source", "content",
})
_SVG_ATTR_URL_FUNC_HINT_RE = re.compile(
    r"(?:url|src|image|image-set|cross-fade|element|expression)\s*\(|"
    r"(?:javascript|vbscript)\s*:|"
    r"data\s*:\s*(?:text/html|image/svg\+xml)",
    re.IGNORECASE,
)
_MAX_SVG_INPUT_BYTES = 25 * 1024 * 1024  # 25 MiB cap against DoS/Billion-Laughs
_MAX_CANVAS_DIM_MM = 1e6
_MAX_LAYER_COORD = 1e6


def _require_bounded_coord(
    val: Any,
    name: str,
    *,
    min_val: Optional[float] = None,
    max_abs: float = _MAX_LAYER_COORD,
) -> float:
    """Validate finite non-bool numeric coordinate/dimension with ``abs(v) <= 1e6``."""
    if isinstance(val, bool) or val is None:
        raise ValueError(f"{name} must be a finite numeric value with |{name}| <= {max_abs:g}, got {val!r}")
    try:
        fv = float(val)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be a finite numeric value with |{name}| <= {max_abs:g}, got {val!r}") from exc
    if not math.isfinite(fv) or abs(fv) > max_abs:
        raise ValueError(f"{name} must be finite with |{name}| <= {max_abs:g}, got {val!r}")
    if min_val is not None and fv < min_val:
        fv = min_val
    return fv


def _require_bounded_points(pts: Sequence[Any], name: str) -> List[Tuple[float, float]]:
    out: List[Tuple[float, float]] = []
    for idx, pt in enumerate(pts):
        if not isinstance(pt, (tuple, list)) or len(pt) < 2:
            raise ValueError(f"{name}[{idx}] must be a (x, y) coordinate pair, got {pt!r}")
        px = _require_bounded_coord(pt[0], f"{name}[{idx}].x")
        py = _require_bounded_coord(pt[1], f"{name}[{idx}].y")
        out.append((px, py))
    return out


def _strip_svg_css_comments_linear(css: str) -> str:
    """Strictly O(N) CSS ``/* ... */`` comment stripper (truncates trailing unclosed ``/*`` immediately)."""
    if "/*" not in css:
        return css
    out: List[str] = []
    pos = 0
    n = len(css)
    while pos < n:
        start = css.find("/*", pos)
        if start == -1:
            out.append(css[pos:])
            break
        out.append(css[pos:start])
        end = css.find("*/", start + 2)
        if end == -1:
            break
        pos = end + 2
    return "".join(out)


def _assert_no_xml_xxe(xml_bytes: bytes, member_name: str = "SVG") -> None:
    """Fail-closed guard blocking XML <!DOCTYPE / <!ENTITY (XXE & Billion-Laughs) across all encodings."""
    if not xml_bytes:
        return
    if _DTD_OR_ENTITY_BYTES_RE.search(xml_bytes):
        raise ValueError(
            f"Base SVG ({member_name!r}) containing <!DOCTYPE> or <!ENTITY> declarations is rejected for security."
        )
    if b"\x00" in xml_bytes and _DTD_OR_ENTITY_BYTES_RE.search(xml_bytes.replace(b"\x00", b"")):
        raise ValueError(
            f"Base SVG ({member_name!r}) containing <!DOCTYPE> or <!ENTITY> declarations is rejected for security."
        )
    for enc in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
        decoded = xml_bytes.decode(enc, errors="replace")
        if _DTD_OR_ENTITY_RE.search(decoded):
            raise ValueError(
                f"Base SVG ({member_name!r}) containing <!DOCTYPE> or <!ENTITY> declarations is rejected for security."
            )
        if enc.startswith("utf-16") and len(xml_bytes) > 1:
            if _DTD_OR_ENTITY_RE.search(xml_bytes[1:].decode(enc, errors="replace")):
                raise ValueError(
                    f"Base SVG ({member_name!r}) containing <!DOCTYPE> or <!ENTITY> declarations is rejected for security."
                )


def _normalize_svg_css(css: str) -> str:
    s = str(css or "")
    for _ in range(4):
        prev = s
        s = _strip_svg_css_comments_linear(s)

        def _dec_hex(m: re.Match) -> str:
            cp = int(m.group(1), 16)
            if cp == 0 or cp > 0x10FFFF or (0xD800 <= cp <= 0xDFFF):
                return "\ufffd"
            return chr(cp)

        s = _CSS_HEX_ESCAPE_RE.sub(_dec_hex, s)
        s = _CSS_CHAR_ESCAPE_RE.sub(r"\1", s)
        s = _XML_CTRL_RE.sub("", s)
        if s == prev:
            break
    return s


def _sanitize_svg_inline_style(style_val: str) -> str:
    norm = _normalize_svg_css(style_val)
    if not norm.strip():
        return ""
    safe_decls = [d.strip() for d in norm.split(";") if d.strip() and not _UNSAFE_CSS_STYLE_RE.search(d)]
    joined = "; ".join(safe_decls)
    return "" if _UNSAFE_CSS_STYLE_RE.search(joined) else joined


def mm_to_px(mm: float) -> float:
    """Convert millimetres to CSS 96-DPI SVG pixels."""
    return float(mm) * PX_PER_MM


def px_to_mm(px: float) -> float:
    """Convert CSS 96-DPI SVG pixels to millimetres."""
    return float(px) / PX_PER_MM


def _clean_xml_text(text: Any) -> str:
    """Strip illegal XML 1.0 control characters from user-supplied text."""
    return _XML_CTRL_RE.sub("", str(text if text is not None else ""))


def _escape_xml(text: Any) -> str:
    """Escape text safely for XML attribute and text-node interpolation."""
    return html.escape(_clean_xml_text(text), quote=True)


def _safe_color(color: Optional[str], fallback: str = "#1e293b") -> str:
    """Validate an SVG color token against strict hex/rgb/named allowlists."""
    if color is None:
        return fallback
    val = str(color).strip()
    if not val:
        return fallback
    low = val.lower()
    if low in ("none", "transparent", "currentcolor"):
        return low
    if _HEX_COLOR_RE.fullmatch(val) or _RGB_COLOR_RE.fullmatch(val) or _NAMED_COLOR_RE.fullmatch(val):
        return val
    return fallback


def _safe_dasharray(raw: Optional[str]) -> str:
    """Validate an SVG stroke-dasharray string."""
    if not raw:
        return ""
    val = str(raw).strip()
    if not val or val.lower() == "none":
        return ""
    return val if _DASHARRAY_RE.fullmatch(val) else ""


def _safe_font_weight(raw: Optional[str]) -> str:
    val = str(raw or "normal").strip().lower()
    return val if _FONT_WEIGHT_RE.fullmatch(val) else "normal"


def _safe_font_family(raw: Optional[str]) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9,\-\s_]", "", _clean_xml_text(raw or DEFAULT_FONT_FAMILY)).strip()
    return cleaned or DEFAULT_FONT_FAMILY


def _safe_text_anchor(raw: Optional[str]) -> str:
    val = str(raw or "start").strip().lower()
    return val if val in _TEXT_ANCHOR_ALLOWED else "start"


def _clamp_opacity(val: Any, default: float = 1.0) -> float:
    try:
        f = float(val)
        if not math.isfinite(f):
            return default
        return max(0.0, min(1.0, f))
    except (TypeError, ValueError) as exc:
        log_suppressed(_logger, f"Invalid opacity value {val!r}; using default {default}", exc)
        return default


def _dim_to_px(raw_val: Optional[str]) -> Optional[float]:
    """Parse an SVG dimension attribute into CSS 96-DPI pixels."""
    if not raw_val:
        return None
    m = _DIM_RE.match(str(raw_val))
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "px").lower()
    if val <= 0:
        return None
    if unit == "px":
        return val
    if unit == "mm":
        return val * PX_PER_MM
    if unit == "cm":
        return val * 10.0 * PX_PER_MM
    if unit == "in":
        return val * 96.0
    if unit == "pt":
        return val * (96.0 / 72.0)
    return val


def _dim_to_mm(raw_val: Optional[str]) -> Optional[float]:
    """Parse an SVG dimension attribute into physical millimetres."""
    px = _dim_to_px(raw_val)
    return px_to_mm(px) if px is not None else None


def _strip_ns(tag: str) -> str:
    s = tag.rsplit("}", 1)[-1] if "}" in tag else tag
    return s.rsplit(":", 1)[-1] if ":" in s else s


def _xml_ns_uri(tag: str) -> str:
    if isinstance(tag, str) and tag.startswith("{"):
        end_b = tag.find("}")
        if end_b != -1:
            return tag[1:end_b].strip()
    return ""


# =============================================================================
# 7 Built-in 100% MIT Original Clean-Room Scientific Vector Stencils
# =============================================================================
# Each stencil renders clean geometric primitives within normalized 0..100 x 0..100.

def _stencil_dna_helix(stroke: str, fill: str, sw: float) -> str:
    accent = "#D55E00" if stroke.lower() != "#d55e00" else "#0072B2"
    rungs = []
    # Base-pair rungs computed along twin helical strands
    rung_specs = [
        (14, 34, 66),
        (26, 22, 78),
        (38, 30, 70),
        (50, 44, 56),
        (62, 30, 70),
        (74, 22, 78),
        (86, 34, 66),
    ]
    for ry, x_left, x_right in rung_specs:
        rungs.append(
            f'<line x1="{x_left:.1f}" y1="{ry:.1f}" x2="{x_right:.1f}" y2="{ry:.1f}" '
            f'stroke="{stroke}" stroke-width="{max(1.2, sw * 0.8):.2f}" stroke-linecap="round"/>'
        )
        rungs.append(f'<circle cx="{x_left:.1f}" cy="{ry:.1f}" r="2.6" fill="{stroke}"/>')
        rungs.append(f'<circle cx="{x_right:.1f}" cy="{ry:.1f}" r="2.6" fill="{accent}"/>')
    return (
        "".join(rungs)
        + f'<path d="M 38 6 C 12 24, 12 38, 50 50 C 88 62, 88 76, 62 94" '
        f'fill="none" stroke="{stroke}" stroke-width="{max(2.2, sw * 1.4):.2f}" stroke-linecap="round"/>'
        + f'<path d="M 62 6 C 88 24, 88 38, 50 50 C 12 62, 12 76, 38 94" '
        f'fill="none" stroke="{accent}" stroke-width="{max(2.2, sw * 1.4):.2f}" stroke-linecap="round"/>'
    )


def _stencil_chromosome(stroke: str, fill: str, sw: float) -> str:
    band_fill = stroke
    body_fill = fill if fill not in ("none", "transparent") else "#dbeafe"
    return (
        # Left sister chromatid (p-arm + q-arm)
        f'<path d="M 28 10 C 20 10, 18 22, 24 34 L 38 46 L 22 66 C 16 78, 20 92, 30 92 '
        f'C 38 92, 42 82, 46 66 L 48 54 L 46 34 C 42 18, 36 10, 28 10 Z" '
        f'fill="{body_fill}" stroke="{stroke}" stroke-width="{sw:.2f}" stroke-linejoin="round"/>'
        # Right sister chromatid (p-arm + q-arm)
        f'<path d="M 72 10 C 80 10, 82 22, 76 34 L 62 46 L 78 66 C 84 78, 80 92, 70 92 '
        f'C 62 92, 58 82, 54 66 L 52 54 L 54 34 C 58 18, 64 10, 72 10 Z" '
        f'fill="{body_fill}" stroke="{stroke}" stroke-width="{sw:.2f}" stroke-linejoin="round"/>'
        # Centromere constriction disc
        f'<ellipse cx="50" cy="49" rx="9" ry="5.5" fill="{stroke}" fill-opacity="0.85"/>'
        # G-banding cytobands on arms
        f'<line x1="25" y1="24" x2="40" y2="24" stroke="{band_fill}" stroke-width="3.0" stroke-linecap="round"/>'
        f'<line x1="60" y1="24" x2="75" y2="24" stroke="{band_fill}" stroke-width="3.0" stroke-linecap="round"/>'
        f'<line x1="26" y1="68" x2="42" y2="68" stroke="{band_fill}" stroke-width="3.2" stroke-linecap="round"/>'
        f'<line x1="58" y1="68" x2="74" y2="68" stroke="{band_fill}" stroke-width="3.2" stroke-linecap="round"/>'
        f'<line x1="24" y1="80" x2="38" y2="80" stroke="{band_fill}" stroke-width="2.6" stroke-linecap="round"/>'
        f'<line x1="62" y1="80" x2="76" y2="80" stroke="{band_fill}" stroke-width="2.6" stroke-linecap="round"/>'
    )


def _stencil_cell(stroke: str, fill: str, sw: float) -> str:
    cyto_fill = fill if fill not in ("none", "transparent") else "#e0f2fe"
    return (
        # Outer & inner lipid bilayer membrane
        f'<ellipse cx="50" cy="50" rx="45" ry="40" fill="{cyto_fill}" fill-opacity="0.7" '
        f'stroke="{stroke}" stroke-width="{max(2.0, sw * 1.2):.2f}"/>'
        f'<ellipse cx="50" cy="50" rx="41" ry="36" fill="none" stroke="{stroke}" '
        f'stroke-width="{max(0.9, sw * 0.55):.2f}" stroke-dasharray="4,2"/>'
        # Nucleus + nucleolus
        f'<circle cx="44" cy="46" r="16" fill="{stroke}" fill-opacity="0.22" '
        f'stroke="{stroke}" stroke-width="{sw:.2f}"/>'
        f'<circle cx="46" cy="44" r="6" fill="{stroke}" fill-opacity="0.72"/>'
        # Endoplasmic reticulum / Golgi cisternae arcs
        f'<path d="M 24 62 C 30 74, 48 76, 60 68" fill="none" stroke="{stroke}" stroke-width="{max(1.2, sw * 0.8):.2f}" stroke-linecap="round"/>'
        f'<path d="M 28 68 C 36 78, 50 80, 62 74" fill="none" stroke="{stroke}" stroke-width="{max(1.2, sw * 0.8):.2f}" stroke-linecap="round"/>'
        # Mitochondrion with internal cristae
        f'<ellipse cx="73" cy="37" rx="11" ry="6" fill="#fde68a" fill-opacity="0.85" '
        f'stroke="#b45309" stroke-width="{max(1.2, sw * 0.75):.2f}"/>'
        f'<polyline points="65,37 68,34 71,40 74,34 77,40 80,37" fill="none" '
        f'stroke="#b45309" stroke-width="1.2" stroke-linejoin="round"/>'
        # Secondary vesicle / ribosome dots
        f'<circle cx="24" cy="34" r="3" fill="{stroke}" fill-opacity="0.65"/>'
        f'<circle cx="71" cy="60" r="3.5" fill="#009E73" fill-opacity="0.75"/>'
    )


def _stencil_pipeline_node(stroke: str, fill: str, sw: float) -> str:
    card_fill = fill if fill not in ("none", "transparent") else "#f8fafc"
    return (
        # Main workflow process box
        f'<rect x="14" y="18" width="72" height="64" rx="10" ry="10" '
        f'fill="{card_fill}" stroke="{stroke}" stroke-width="{max(1.8, sw):.2f}"/>'
        # Process header bar
        f'<rect x="14" y="18" width="72" height="18" rx="8" ry="8" '
        f'fill="{stroke}" fill-opacity="0.88"/>'
        # Input & output channel ports
        f'<circle cx="14" cy="54" r="6" fill="#ffffff" stroke="{stroke}" stroke-width="{sw:.2f}"/>'
        f'<circle cx="86" cy="54" r="6" fill="#009E73" stroke="{stroke}" stroke-width="{sw:.2f}"/>'
        # Internal data-flow chevrons & status bars
        f'<polyline points="34,47 44,54 34,61" fill="none" stroke="{stroke}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<polyline points="48,47 58,54 48,61" fill="none" stroke="{stroke}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<line x1="28" y1="71" x2="72" y2="71" stroke="{stroke}" stroke-width="2.2" stroke-opacity="0.45" stroke-linecap="round"/>'
    )


def _stencil_database(stroke: str, fill: str, sw: float) -> str:
    body_fill = fill if fill not in ("none", "transparent") else "#e0f2fe"
    return (
        # Cylinder body
        f'<path d="M 16 22 L 16 78 C 16 86, 31 92, 50 92 C 69 92, 84 86, 84 78 L 84 22 Z" '
        f'fill="{body_fill}" stroke="{stroke}" stroke-width="{max(1.8, sw):.2f}" stroke-linejoin="round"/>'
        # Top cap ellipse
        f'<ellipse cx="50" cy="22" rx="34" ry="11" fill="#ffffff" stroke="{stroke}" stroke-width="{max(1.8, sw):.2f}"/>'
        f'<ellipse cx="50" cy="22" rx="22" ry="6" fill="{stroke}" fill-opacity="0.22"/>'
        # Mid-body disc rings
        f'<path d="M 16 42 C 16 50, 31 55, 50 55 C 69 55, 84 50, 84 42" '
        f'fill="none" stroke="{stroke}" stroke-width="{max(1.4, sw * 0.85):.2f}"/>'
        f'<path d="M 16 61 C 16 69, 31 74, 50 74 C 69 74, 84 69, 84 61" '
        f'fill="none" stroke="{stroke}" stroke-width="{max(1.4, sw * 0.85):.2f}"/>'
    )


def _stencil_cohort_icon(stroke: str, fill: str, sw: float) -> str:
    body_fill = fill if fill not in ("none", "transparent") else "#dbeafe"
    return (
        # Left flanking cohort member
        f'<circle cx="24" cy="36" r="10" fill="{body_fill}" stroke="{stroke}" stroke-width="{sw:.2f}"/>'
        f'<path d="M 8 76 C 8 59, 15 52, 24 52 C 33 52, 40 59, 40 76 Z" '
        f'fill="{body_fill}" stroke="{stroke}" stroke-width="{sw:.2f}" stroke-linejoin="round"/>'
        # Right flanking cohort member
        f'<circle cx="76" cy="36" r="10" fill="{body_fill}" stroke="{stroke}" stroke-width="{sw:.2f}"/>'
        f'<path d="M 60 76 C 60 59, 67 52, 76 52 C 85 52, 92 59, 92 76 Z" '
        f'fill="{body_fill}" stroke="{stroke}" stroke-width="{sw:.2f}" stroke-linejoin="round"/>'
        # Central foreground proband figure
        f'<circle cx="50" cy="30" r="13" fill="{stroke}" fill-opacity="0.25" stroke="{stroke}" stroke-width="{max(2.0, sw * 1.1):.2f}"/>'
        f'<path d="M 28 84 C 28 62, 37 52, 50 52 C 63 52, 72 62, 72 84 Z" '
        f'fill="{stroke}" fill-opacity="0.25" stroke="{stroke}" stroke-width="{max(2.0, sw * 1.1):.2f}" stroke-linejoin="round"/>'
    )


def _stencil_microscope(stroke: str, fill: str, sw: float) -> str:
    body_fill = fill if fill not in ("none", "transparent") else "#e2e8f0"
    return (
        # Base plate
        f'<rect x="16" y="84" width="68" height="10" rx="4" ry="4" '
        f'fill="{stroke}" fill-opacity="0.85"/>'
        # Curved C-arm support
        f'<path d="M 62 84 C 78 72, 80 46, 62 34" fill="none" '
        f'stroke="{stroke}" stroke-width="{max(4.5, sw * 2.4):.2f}" stroke-linecap="round"/>'
        # Angled optical body tube & eyepiece
        f'<polygon points="44,12 58,18 46,52 32,46" fill="{body_fill}" '
        f'stroke="{stroke}" stroke-width="{sw:.2f}" stroke-linejoin="round"/>'
        f'<line x1="46" y1="10" x2="60" y2="16" stroke="{stroke}" stroke-width="4.2" stroke-linecap="round"/>'
        # Objective turret lens
        f'<rect x="33" y="49" width="12" height="11" rx="2" fill="{stroke}" fill-opacity="0.75"/>'
        # Specimen stage & condenser light
        f'<rect x="20" y="66" width="44" height="5.5" rx="2" fill="{stroke}"/>'
        f'<circle cx="42" cy="78" r="4.5" fill="#f59e0b" stroke="{stroke}" stroke-width="1.3"/>'
        # Focus knob on arm
        f'<circle cx="71" cy="58" r="6" fill="#ffffff" stroke="{stroke}" stroke-width="{sw:.2f}"/>'
    )


SCIENTIFIC_STENCILS: Dict[str, Dict[str, Any]] = {
    "dna_helix": {
        "label": "DNA Double Helix",
        "category": "Genomics",
        "license": "MIT",
        "renderer": _stencil_dna_helix,
    },
    "chromosome": {
        "label": "Metaphase Chromosome",
        "category": "Cytogenetics",
        "license": "MIT",
        "renderer": _stencil_chromosome,
    },
    "cell": {
        "label": "Eukaryotic Cell",
        "category": "Cell Biology",
        "license": "MIT",
        "renderer": _stencil_cell,
    },
    "pipeline_node": {
        "label": "Workflow Pipeline Node",
        "category": "Bioinformatics",
        "license": "MIT",
        "renderer": _stencil_pipeline_node,
    },
    "database": {
        "label": "Relational / Cohort Database",
        "category": "Data Engineering",
        "license": "MIT",
        "renderer": _stencil_database,
    },
    "cohort_icon": {
        "label": "Clinical Cohort / Trio",
        "category": "Clinical",
        "license": "MIT",
        "renderer": _stencil_cohort_icon,
    },
    "microscope": {
        "label": "Optical Microscope",
        "category": "Laboratory",
        "license": "MIT",
        "renderer": _stencil_microscope,
    },
}


def list_scientific_stencils() -> List[str]:
    """Return ordered list of built-in MIT scientific vector stencil keys."""
    return list(SCIENTIFIC_STENCILS.keys())


def render_stencil_svg_elements(
    stencil_name: str,
    x: float,
    y: float,
    width: float,
    height: float,
    *,
    stroke: str = "#0072B2",
    fill: str = "#e0f2fe",
    stroke_width: float = 1.8,
) -> str:
    """Render one of the 7 built-in MIT scientific stencils as an SVG ``<g>`` fragment."""
    key = str(stencil_name or "").strip().lower()
    spec = SCIENTIFIC_STENCILS.get(key)
    if spec is None:
        raise ValueError(
            f"Unknown scientific stencil {stencil_name!r}. "
            f"Available stencils: {', '.join(SCIENTIFIC_STENCILS.keys())}"
        )
    safe_s = _safe_color(stroke, "#0072B2")
    safe_f = _safe_color(fill, "#e0f2fe")
    w = max(4.0, float(width))
    h = max(4.0, float(height))
    sx = w / 100.0
    sy = h / 100.0
    sw = max(0.5, float(stroke_width))
    inner = spec["renderer"](safe_s, safe_f, sw)
    return (
        f'<g class="mw-stencil" data-stencil="{_escape_xml(key)}" '
        f'transform="translate({float(x):.2f},{float(y):.2f}) scale({sx:.4f},{sy:.4f})">'
        f"{inner}</g>"
    )


# =============================================================================
# Optional Local Inkscape Handoff Helpers
# =============================================================================

def detect_inkscape() -> Optional[str]:
    """Locate local Inkscape executable on PATH (returns None when absent)."""
    path_env = os.environ.get("PATH", "")
    if not path_env:
        return None
    found = shutil.which("inkscape", path=path_env)
    if found:
        return found
    for candidate in ("/usr/bin/inkscape", "/usr/local/bin/inkscape", "/opt/homebrew/bin/inkscape"):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def build_inkscape_handoff_cmd(svg_path: str, inkscape_bin: Optional[str] = None) -> List[str]:
    """Build a safe subprocess argv list to open an SVG file in local Inkscape."""
    raw = str(svg_path or "").strip()
    if not raw or "\x00" in raw:
        raise ValueError("Invalid SVG path for Inkscape handoff.")
    exe = inkscape_bin or detect_inkscape() or "inkscape"
    return [str(exe), os.path.abspath(raw)]


# =============================================================================
# Base SVG Sanitization & ViewBox Parsing
# =============================================================================

def _is_safe_svg_href(val: str, *, elem_tag: str = "", attr_local: str = "href") -> bool:
    """
    Element-scoped SVG URI allowlist after stripping whitespace/control chars:
      - ``<a>`` ``href``: ``#fragment``, ``http://``, ``https://``
      - ``<image>`` / ``<feImage>`` ``href``: ``#fragment`` or verified raster ``data:image/(png|jpeg|gif|webp);base64,...``
      - ``<use>`` and all other elements: ``#fragment`` ONLY
      - ``src`` / ``action`` / ``formaction``: always rejected
    """
    collapsed = re.sub(r"[\x00-\x20\x7f]+", "", str(val or ""))
    if not collapsed:
        return False
    low = collapsed.lower()
    if attr_local != "href":
        return False
    tag = str(elem_tag or "").strip().lower()
    if tag == "a":
        return low.startswith("#") or low.startswith("http://") or low.startswith("https://")
    if tag in ("image", "feimage"):
        return low.startswith("#") or bool(_SAFE_RASTER_DATA_URI_RE.match(collapsed))
    # <use> and all other SVG elements allow internal #fragment references only
    return low.startswith("#")


def _scrub_svg_elem_attrs(elem: ET.Element, elem_local: str) -> None:
    """Sanitize attributes on a single SVG element: on* handlers, href/src, style, and URL-bearing presentation attributes."""
    for attr_name in list(elem.attrib.keys()):
        attr_local = _strip_ns(attr_name).lower()
        attr_val = str(elem.attrib.get(attr_name, ""))
        if attr_local.startswith("on") or attr_local in _SVG_BLOCKED_ATTRS:
            del elem.attrib[attr_name]
        elif attr_local in ("href", "src", "action", "formaction"):
            if not _is_safe_svg_href(attr_val, elem_tag=elem_local, attr_local=attr_local):
                del elem.attrib[attr_name]
        elif attr_local == "style":
            clean_style = _sanitize_svg_inline_style(attr_val)
            if clean_style:
                elem.attrib[attr_name] = clean_style
            else:
                del elem.attrib[attr_name]
        elif (
            attr_local in _SVG_PRESENTATION_URL_ATTRS
            or "(" in attr_val
            or "\\" in attr_val
            or "/*" in attr_val
            or ":" in attr_val
        ):
            norm_val = _normalize_svg_css(attr_val)
            if attr_local in _SVG_PRESENTATION_URL_ATTRS:
                if _UNSAFE_CSS_STYLE_RE.search(norm_val):
                    del elem.attrib[attr_name]
            elif (
                _SVG_ATTR_URL_FUNC_HINT_RE.search(norm_val)
                and _UNSAFE_CSS_STYLE_RE.search(norm_val)
            ):
                del elem.attrib[attr_name]


def _scrub_svg_tree(elem: ET.Element) -> None:
    """Recursively remove foreign-namespace elements, dangerous tags (<script>, <style>, SMIL, <foreignObject>, XHTML tags), event handlers, and unsafe URIs."""
    for child in list(elem):
        if not isinstance(child.tag, str):
            elem.remove(child)
            continue
        child_ns = _xml_ns_uri(child.tag)
        if child_ns and child_ns != _SVG_ALLOWED_NS:
            elem.remove(child)
            continue
        local = _strip_ns(child.tag).lower()
        if local in _UNSAFE_SVG_TAGS:
            elem.remove(child)
            continue
        _scrub_svg_elem_attrs(child, local)
        _scrub_svg_tree(child)


def _parse_and_sanitize_base_svg(
    svg_text: str,
) -> Tuple[str, Tuple[float, float, float, float], Optional[float], Optional[float]]:
    """
    Parse, validate, and sanitize a base SVG string.
    Rejects XML DTD/ENTITY declarations (Billion Laughs / XXE) and oversized inputs.
    Returns ``(nested_svg_xml, (vb_x, vb_y, vb_w, vb_h), width_mm, height_mm)``.
    """
    cleaned = str(svg_text or "").strip()
    if not cleaned:
        raise ValueError("Base SVG content is empty.")
    raw_bytes = cleaned.encode("utf-8")
    if len(raw_bytes) > _MAX_SVG_INPUT_BYTES:
        raise ValueError(f"Base SVG exceeds maximum allowed size ({_MAX_SVG_INPUT_BYTES} bytes).")
    _assert_no_xml_xxe(raw_bytes, "base_svg")
    if _DTD_OR_ENTITY_RE.search(cleaned):
        raise ValueError("Base SVG containing <!DOCTYPE> or <!ENTITY> declarations is rejected for security.")
    try:
        root = ET.fromstring(raw_bytes)
    except ET.ParseError as exc:
        raise ValueError(f"Malformed base SVG XML: {exc}") from exc
    root_ns = _xml_ns_uri(root.tag)
    if _strip_ns(root.tag).lower() != "svg" or (root_ns and root_ns != _SVG_ALLOWED_NS):
        raise ValueError(f"Expected <svg> root element in SVG namespace, got <{root.tag}>.")

    # Scrub root attributes & subtree
    _scrub_svg_elem_attrs(root, "svg")
    _scrub_svg_tree(root)

    vb_attr = root.attrib.get("viewBox") or root.attrib.get("viewbox")
    w_attr = root.attrib.get("width")
    h_attr = root.attrib.get("height")
    w_mm = _dim_to_mm(w_attr)
    h_mm = _dim_to_mm(h_attr)

    vb_x, vb_y, vb_w, vb_h = 0.0, 0.0, 0.0, 0.0
    if vb_attr:
        try:
            parts = [float(p) for p in vb_attr.replace(",", " ").split()[:4]]
            if len(parts) == 4 and all(math.isfinite(p) for p in parts) and parts[2] > 0 and parts[3] > 0:
                vb_x, vb_y, vb_w, vb_h = parts[0], parts[1], min(50000.0, parts[2]), min(50000.0, parts[3])
        except (ValueError, OverflowError) as exc:
            log_suppressed(_logger, "Malformed SVG viewBox in base SVG; falling back to defaults", exc)

    if vb_w <= 0 or vb_h <= 0:
        w_px = _dim_to_px(w_attr) or 640.0
        h_px = _dim_to_px(h_attr) or 420.0
        if not math.isfinite(w_px) or w_px <= 0:
            w_px = 640.0
        if not math.isfinite(h_px) or h_px <= 0:
            h_px = 420.0
        vb_x, vb_y, vb_w, vb_h = 0.0, 0.0, min(50000.0, w_px), min(50000.0, h_px)

    if w_mm is None or h_mm is None or not (math.isfinite(w_mm) and math.isfinite(h_mm) and w_mm > 0 and h_mm > 0):
        w_mm = px_to_mm(vb_w)
        h_mm = px_to_mm(vb_h)

    # Extract serialized children so we can mount inside a clean nested <svg>
    inner_parts: List[str] = []
    for child in list(root):
        inner_parts.append(ET.tostring(child, encoding="unicode"))
    inner_xml = "".join(inner_parts)
    return inner_xml, (vb_x, vb_y, vb_w, vb_h), w_mm, h_mm


# =============================================================================
# AnnotationLayer & SvgAnnotationCanvas Model
# =============================================================================

@dataclass
class AnnotationLayer:
    """Single vector annotation primitive or grouped container on an ``SvgAnnotationCanvas``."""

    layer_id: str
    kind: str
    name: str = ""
    x: float = 0.0
    y: float = 0.0
    width: float = 80.0
    height: float = 40.0
    x2: Optional[float] = None
    y2: Optional[float] = None
    control_points: List[Tuple[float, float]] = field(default_factory=list)
    points: List[Tuple[float, float]] = field(default_factory=list)
    text: str = ""
    stencil_name: str = ""
    stroke: str = "#1e293b"
    stroke_width: float = 2.0
    dasharray: str = ""
    fill: str = "none"
    fill_opacity: float = 1.0
    stroke_opacity: float = 1.0
    opacity: float = 1.0
    rx: float = 3.0
    font_size: float = 12.0
    font_weight: str = "normal"
    font_family: str = DEFAULT_FONT_FAMILY
    text_anchor: str = "start"
    text_color: str = "#0f172a"
    pill_bg: Optional[str] = None
    pill_padding: float = 5.0
    backing_box: bool = True
    backing_fill: str = "#ffffff"
    backing_stroke: str = "#cbd5e1"
    tick_count: int = 5
    unit: str = "µm"
    arrowhead_size: float = 8.0
    closed: bool = False
    rotation: float = 0.0
    visible: bool = True
    locked: bool = False
    z_index: int = 0
    children: List["AnnotationLayer"] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.kind = str(self.kind or "rect").strip().lower()
        if self.kind not in SUPPORTED_PRIMITIVES:
            raise ValueError(
                f"Unsupported layer kind {self.kind!r}; expected one of {SUPPORTED_PRIMITIVES}"
            )
        if not self.name:
            if self.kind == "stencil" and self.stencil_name:
                self.name = f"Stencil: {self.stencil_name}"
            elif self.kind == "panel_badge":
                self.name = f"Panel {self.text or 'A'}"
            else:
                self.name = f"{self.kind.replace('_', ' ').title()} ({self.layer_id})"
        self.x = _require_bounded_coord(self.x, "x")
        self.y = _require_bounded_coord(self.y, "y")
        self.width = _require_bounded_coord(self.width, "width", min_val=1.0)
        self.height = _require_bounded_coord(self.height, "height", min_val=1.0)
        if self.kind == "arrow":
            if self.x2 is None:
                self.x2 = _require_bounded_coord(self.x + self.width, "x2")
            else:
                self.x2 = _require_bounded_coord(self.x2, "x2")
            if self.y2 is None:
                self.y2 = _require_bounded_coord(self.y + self.height, "y2")
            else:
                self.y2 = _require_bounded_coord(self.y2, "y2")
        else:
            if self.x2 is not None:
                self.x2 = _require_bounded_coord(self.x2, "x2")
            if self.y2 is not None:
                self.y2 = _require_bounded_coord(self.y2, "y2")
        self.control_points = _require_bounded_points(self.control_points, "control_points")
        self.points = _require_bounded_points(self.points, "points")
        self.stroke_width = _require_bounded_coord(self.stroke_width, "stroke_width", min_val=0.2)
        self.font_size = _require_bounded_coord(self.font_size, "font_size", min_val=4.0)
        self.rx = _require_bounded_coord(self.rx, "rx")
        self.pill_padding = _require_bounded_coord(self.pill_padding, "pill_padding")
        self.arrowhead_size = _require_bounded_coord(self.arrowhead_size, "arrowhead_size")
        self.rotation = _require_bounded_coord(self.rotation, "rotation")
        self.tick_count = max(2, int(_require_bounded_coord(self.tick_count, "tick_count", min_val=2.0, max_abs=1000.0)))
        self.fill_opacity = _clamp_opacity(self.fill_opacity, 1.0)
        self.stroke_opacity = _clamp_opacity(self.stroke_opacity, 1.0)
        self.opacity = _clamp_opacity(self.opacity, 1.0)

    def bounding_box(self) -> Tuple[float, float, float, float]:
        """Return ``(min_x, min_y, max_x, max_y)`` in canvas pixel coordinates."""
        if self.kind == "group" and self.children:
            boxes = [c.bounding_box() for c in self.children]
            return (
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            )
        if self.kind == "arrow":
            ex = self.x2 if self.x2 is not None else self.x + self.width
            ey = self.y2 if self.y2 is not None else self.y + self.height
            xs = [self.x, ex] + [p[0] for p in self.control_points]
            ys = [self.y, ey] + [p[1] for p in self.control_points]
            return (min(xs), min(ys), max(xs), max(ys))
        if self.kind == "bezier" and (self.points or self.control_points):
            all_pts = list(self.points) + list(self.control_points)
            xs = [p[0] for p in all_pts]
            ys = [p[1] for p in all_pts]
            return (min(xs), min(ys), max(xs), max(ys))
        return (self.x, self.y, self.x + self.width, self.y + self.height)

    def translate(self, dx: float, dy: float) -> None:
        """Translate this layer (and all nested children if grouped) by ``(dx, dy)``."""
        dx_f = _require_bounded_coord(dx, "dx")
        dy_f = _require_bounded_coord(dy, "dy")
        nx = _require_bounded_coord(self.x + dx_f, "x")
        ny = _require_bounded_coord(self.y + dy_f, "y")
        nx2 = _require_bounded_coord(self.x2 + dx_f, "x2") if self.x2 is not None else None
        ny2 = _require_bounded_coord(self.y2 + dy_f, "y2") if self.y2 is not None else None
        new_cps = [
            (_require_bounded_coord(px + dx_f, "control_points.x"), _require_bounded_coord(py + dy_f, "control_points.y"))
            for px, py in self.control_points
        ]
        new_pts = [
            (_require_bounded_coord(px + dx_f, "points.x"), _require_bounded_coord(py + dy_f, "points.y"))
            for px, py in self.points
        ]
        self.x, self.y = nx, ny
        self.x2, self.y2 = nx2, ny2
        self.control_points = new_cps
        self.points = new_pts
        for child in self.children:
            child.translate(dx_f, dy_f)

    def resize(self, new_width: float, new_height: float) -> None:
        """Resize this layer (and proportionally scale paths/children) to ``(new_width, new_height)``."""
        nw = _require_bounded_coord(new_width, "new_width", min_val=1.0)
        nh = _require_bounded_coord(new_height, "new_height", min_val=1.0)
        min_x, min_y, max_x, max_y = self.bounding_box()
        old_w = max(1e-6, max_x - min_x)
        old_h = max(1e-6, max_y - min_y)
        sx = nw / old_w
        sy = nh / old_h

        if self.kind == "group" and self.children:
            for child in self.children:
                c_min_x, c_min_y, c_max_x, c_max_y = child.bounding_box()
                cw = max(1.0, c_max_x - c_min_x)
                ch = max(1.0, c_max_y - c_min_y)
                target_cx = min_x + (c_min_x - min_x) * sx
                target_cy = min_y + (c_min_y - min_y) * sy
                child.translate(target_cx - c_min_x, target_cy - c_min_y)
                child.resize(cw * sx, ch * sy)
            self.x, self.y, self.width, self.height = min_x, min_y, nw, nh
            return

        if self.kind == "arrow":
            ex = self.x2 if self.x2 is not None else self.x + self.width
            ey = self.y2 if self.y2 is not None else self.y + self.height
            self.x = min_x + (self.x - min_x) * sx
            self.y = min_y + (self.y - min_y) * sy
            self.x2 = min_x + (ex - min_x) * sx
            self.y2 = min_y + (ey - min_y) * sy
            self.control_points = [
                (min_x + (px - min_x) * sx, min_y + (py - min_y) * sy)
                for px, py in self.control_points
            ]
            self.width, self.height = nw, nh
            return

        if self.kind == "bezier" and self.points:
            self.points = [
                (min_x + (px - min_x) * sx, min_y + (py - min_y) * sy)
                for px, py in self.points
            ]
            self.control_points = [
                (min_x + (px - min_x) * sx, min_y + (py - min_y) * sy)
                for px, py in self.control_points
            ]
            self.x, self.y, self.width, self.height = min_x, min_y, nw, nh
            return

        self.width = nw
        self.height = nh

    def snap(self, step_px: float) -> None:
        """Snap all geometric coordinates of this layer to the nearest ``step_px`` grid multiple."""
        if isinstance(step_px, bool) or step_px is None:
            raise ValueError("step_px must be a finite strictly positive number.")
        step = float(step_px)
        if not math.isfinite(step) or step <= 0:
            raise ValueError("step_px must be finite and strictly positive.")

        def _q(v: float) -> float:
            fv = float(v)
            if not math.isfinite(fv):
                return 0.0
            return round(fv / step) * step

        self.x = _q(self.x)
        self.y = _q(self.y)
        self.width = max(step, _q(self.width)) if self.width >= step * 0.5 else max(1.0, _q(self.width))
        self.height = max(step, _q(self.height)) if self.height >= step * 0.5 else max(1.0, _q(self.height))
        if self.x2 is not None:
            self.x2 = _q(self.x2)
        if self.y2 is not None:
            self.y2 = _q(self.y2)
        if self.control_points:
            self.control_points = [(_q(px), _q(py)) for px, py in self.control_points]
        if self.points:
            self.points = [(_q(px), _q(py)) for px, py in self.points]
        for child in self.children:
            child.snap(step)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize layer into a JSON-compatible dictionary."""
        return {
            "layer_id": self.layer_id,
            "kind": self.kind,
            "name": self.name,
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
            "x2": self.x2,
            "y2": self.y2,
            "control_points": [list(pt) for pt in self.control_points],
            "points": [list(pt) for pt in self.points],
            "text": self.text,
            "stencil_name": self.stencil_name,
            "stroke": self.stroke,
            "stroke_width": self.stroke_width,
            "dasharray": self.dasharray,
            "fill": self.fill,
            "fill_opacity": self.fill_opacity,
            "stroke_opacity": self.stroke_opacity,
            "opacity": self.opacity,
            "rx": self.rx,
            "font_size": self.font_size,
            "font_weight": self.font_weight,
            "font_family": self.font_family,
            "text_anchor": self.text_anchor,
            "text_color": self.text_color,
            "pill_bg": self.pill_bg,
            "pill_padding": self.pill_padding,
            "backing_box": self.backing_box,
            "backing_fill": self.backing_fill,
            "backing_stroke": self.backing_stroke,
            "tick_count": self.tick_count,
            "unit": self.unit,
            "arrowhead_size": self.arrowhead_size,
            "closed": self.closed,
            "rotation": self.rotation,
            "visible": self.visible,
            "locked": self.locked,
            "z_index": self.z_index,
            "children": [c.to_dict() for c in self.children],
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AnnotationLayer":
        """Deserialize an ``AnnotationLayer`` from a dictionary, ignoring unknown future keys and non-finite numbers."""
        from dataclasses import fields as _dc_fields

        allowed = {f.name for f in _dc_fields(cls)}
        raw = {k: v for k, v in dict(data).items() if k in allowed}

        def _clean_pt_list(pts_in: Any) -> List[Tuple[float, float]]:
            out_pts: List[Tuple[float, float]] = []
            if isinstance(pts_in, (list, tuple)):
                for pt in pts_in:
                    if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                        if isinstance(pt[0], bool) or isinstance(pt[1], bool):
                            continue
                        try:
                            px, py = float(pt[0]), float(pt[1])
                            if (
                                math.isfinite(px)
                                and math.isfinite(py)
                                and abs(px) <= _MAX_LAYER_COORD
                                and abs(py) <= _MAX_LAYER_COORD
                            ):
                                out_pts.append((px, py))
                        except (TypeError, ValueError, OverflowError):
                            log_suppressed(_logger, "Skipping non-numeric annotation point", ValueError(str(pt)))
            return out_pts

        raw["control_points"] = _clean_pt_list(raw.get("control_points", []))
        raw["points"] = _clean_pt_list(raw.get("points", []))
        raw["children"] = [cls.from_dict(c) for c in raw.get("children", []) if isinstance(c, dict)]

        float_defaults = {
            "x": 0.0, "y": 0.0, "width": 0.0, "height": 0.0,
            "x2": 0.0, "y2": 0.0, "stroke_width": 2.0,
            "fill_opacity": 1.0, "stroke_opacity": 1.0, "opacity": 1.0,
            "rx": 0.0, "font_size": 12.0, "pill_padding": 4.0,
            "arrowhead_size": 8.0, "rotation": 0.0,
        }
        for fname, fdef in float_defaults.items():
            if fname in raw:
                if fname in ("x2", "y2") and raw[fname] is None:
                    continue
                if isinstance(raw[fname], bool):
                    raw[fname] = fdef
                    continue
                try:
                    fv = float(raw[fname])
                    raw[fname] = fv if (math.isfinite(fv) and abs(fv) <= _MAX_LAYER_COORD) else fdef
                except (TypeError, ValueError, OverflowError):
                    raw[fname] = fdef

        for iname, idef in (("z_index", 0), ("tick_count", 5)):
            if iname in raw:
                if isinstance(raw[iname], bool):
                    raw[iname] = idef
                    continue
                try:
                    zf = float(raw[iname])
                    raw[iname] = int(zf) if (math.isfinite(zf) and abs(zf) <= 1000.0) else idef
                except (TypeError, ValueError, OverflowError):
                    raw[iname] = idef
        return cls(**raw)


class SvgAnnotationCanvas:
    """
    Pure-Python MIT vector figure annotation canvas.

    Supports loading any Matplotlib/Mermaid SVG as a locked/toggleable base layer
    or starting from journal-sized blank presets, manipulating vector primitives,
    scientific stencils, groups, snapping, alignment, and exporting valid XML SVG,
    600-DPI ``pHYs`` PNG, vector PDF, or Inkscape handoff commands.
    """

    def __init__(
        self,
        preset: str = "170mm",
        *,
        width_mm: Optional[float] = None,
        height_mm: Optional[float] = None,
        width_px: Optional[float] = None,
        height_px: Optional[float] = None,
        background: str = "#ffffff",
        transparent_background: bool = False,
    ) -> None:
        def _validate_canvas_dim(raw_val: Any, name: str, max_val: float) -> float:
            if isinstance(raw_val, bool):
                raise ValueError(f"{name} must be a positive finite number <= {max_val:g}, got {raw_val!r}")
            try:
                fv = float(raw_val)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"{name} must be a positive finite number <= {max_val:g}, got {raw_val!r}") from exc
            if not math.isfinite(fv) or fv <= 0.0 or fv > max_val:
                raise ValueError(f"{name} must be finite and in (0, {max_val:g}], got {raw_val!r}")
            return fv

        if width_mm is not None:
            _w_mm = _validate_canvas_dim(width_mm, "width_mm", _MAX_CANVAS_DIM_MM)
        if height_mm is not None:
            _h_mm = _validate_canvas_dim(height_mm, "height_mm", _MAX_CANVAS_DIM_MM)
        if width_px is not None:
            _w_px = _validate_canvas_dim(width_px, "width_px", _MAX_CANVAS_DIM_MM * PX_PER_MM)
        if height_px is not None:
            _h_px = _validate_canvas_dim(height_px, "height_px", _MAX_CANVAS_DIM_MM * PX_PER_MM)

        if width_mm is not None and height_mm is not None:
            self.width_mm = max(10.0, _w_mm)
            self.height_mm = max(10.0, _h_mm)
            self.width_px = mm_to_px(self.width_mm)
            self.height_px = mm_to_px(self.height_mm)
            self.preset = "custom"
        elif width_px is not None and height_px is not None:
            self.width_px = max(32.0, _w_px)
            self.height_px = max(32.0, _h_px)
            self.width_mm = px_to_mm(self.width_px)
            self.height_mm = px_to_mm(self.height_px)
            self.preset = "custom"
        else:
            self.width_mm = 170.0
            self.height_mm = 110.0
            self.width_px = mm_to_px(self.width_mm)
            self.height_px = mm_to_px(self.height_mm)
            self.preset = "170mm"
            self.apply_canvas_preset(preset)

        self.background: str = _safe_color(background, "#ffffff")
        self.transparent_background: bool = bool(transparent_background)

        # Optional locked/toggleable base SVG layer
        self._base_svg_inner: Optional[str] = None
        self._base_svg_viewbox: Tuple[float, float, float, float] = (0.0, 0.0, self.width_px, self.height_px)
        self.base_name: str = "Base Figure"
        self.base_visible: bool = True
        self.base_locked: bool = True

        self._layers: List[AnnotationLayer] = []
        self._next_id_counter: int = 1

    def apply_canvas_preset(self, preset: str) -> Tuple[float, float]:
        """Resize the blank/composite canvas to one of the standard journal presets."""
        key = str(preset or "170mm").strip()
        if key not in JOURNAL_CANVAS_PRESETS:
            raise ValueError(
                f"Unknown canvas preset {preset!r}. Expected one of {tuple(JOURNAL_CANVAS_PRESETS.keys())}"
            )
        w_mm, h_mm = JOURNAL_CANVAS_PRESETS[key]
        self.preset = key
        self.width_mm = w_mm
        self.height_mm = h_mm
        self.width_px = mm_to_px(w_mm)
        self.height_px = mm_to_px(h_mm)
        return (self.width_mm, self.height_mm)

    @property
    def has_base_svg(self) -> bool:
        return self._base_svg_inner is not None

    def load_base_svg(
        self,
        svg_source: str,
        *,
        is_path: Optional[bool] = None,
        name: str = "Base Figure",
        locked: bool = True,
        adopt_dimensions: bool = True,
    ) -> Dict[str, Any]:
        """Load an existing SVG string or file path as a locked/toggleable base layer."""
        if isinstance(svg_source, (bytes, bytearray)):
            raw_bytes = bytes(svg_source)
            if not raw_bytes.strip():
                raise ValueError("svg_source must be a non-empty SVG string, bytes, or file path.")
            if len(raw_bytes) > _MAX_SVG_INPUT_BYTES:
                raise ValueError(
                    f"Base SVG exceeds maximum allowed size of {_MAX_SVG_INPUT_BYTES} bytes."
                )
            _assert_no_xml_xxe(raw_bytes, name)
            if raw_bytes.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
                svg_markup = raw_bytes.decode("utf-32", errors="replace")
            elif raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
                svg_markup = raw_bytes.decode("utf-16", errors="replace")
            else:
                svg_markup = raw_bytes.decode("utf-8-sig", errors="replace")
        else:
            raw = str(svg_source or "").strip()
            if not raw:
                raise ValueError("svg_source must be a non-empty SVG string or file path.")

            load_from_disk = is_path
            if load_from_disk is None:
                load_from_disk = (not raw.lstrip().startswith("<")) and os.path.isfile(raw)

            if load_from_disk:
                if os.path.getsize(raw) > _MAX_SVG_INPUT_BYTES:
                    raise ValueError(
                        f"Base SVG file exceeds maximum allowed size of {_MAX_SVG_INPUT_BYTES} bytes."
                    )
                with open(raw, "rb") as fh:
                    raw_bytes = fh.read(_MAX_SVG_INPUT_BYTES + 1)
                if len(raw_bytes) > _MAX_SVG_INPUT_BYTES:
                    raise ValueError(
                        f"Base SVG file exceeds maximum allowed size of {_MAX_SVG_INPUT_BYTES} bytes."
                    )
                _assert_no_xml_xxe(raw_bytes, raw)
                if raw_bytes.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
                    svg_markup = raw_bytes.decode("utf-32", errors="replace")
                elif raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
                    svg_markup = raw_bytes.decode("utf-16", errors="replace")
                elif b"\x00" in raw_bytes[:64]:
                    # Un-BOM'd UTF-16/UTF-32 file
                    svg_markup = raw_bytes.decode("utf-16-le", errors="replace")
                else:
                    svg_markup = raw_bytes.decode("utf-8-sig", errors="replace")
                if name == "Base Figure":
                    name = os.path.basename(raw)
            else:
                svg_markup = raw

        inner_xml, vb, w_mm, h_mm = _parse_and_sanitize_base_svg(svg_markup)
        self._base_svg_inner = inner_xml
        self._base_svg_viewbox = vb
        self.base_name = _clean_xml_text(name) or "Base Figure"
        self.base_visible = True
        self.base_locked = bool(locked)

        if adopt_dimensions:
            self.width_px = max(32.0, float(vb[2]))
            self.height_px = max(32.0, float(vb[3]))
            self.width_mm = max(10.0, float(w_mm if w_mm is not None else px_to_mm(self.width_px)))
            self.height_mm = max(10.0, float(h_mm if h_mm is not None else px_to_mm(self.height_px)))

        return {
            "name": self.base_name,
            "viewBox": vb,
            "width_mm": self.width_mm,
            "height_mm": self.height_mm,
            "width_px": self.width_px,
            "height_px": self.height_px,
            "locked": self.base_locked,
            "visible": self.base_visible,
        }

    def load_svg(
        self,
        svg_source: str,
        *,
        is_path: Optional[bool] = None,
        name: str = "Base Figure",
        locked: bool = True,
        adopt_dimensions: bool = True,
    ) -> Dict[str, Any]:
        """Alias for ``load_base_svg`` supporting ergonomic SVG loading."""
        return self.load_base_svg(
            svg_source,
            is_path=is_path,
            name=name,
            locked=locked,
            adopt_dimensions=adopt_dimensions,
        )

    def clear_base_svg(self) -> None:
        self._base_svg_inner = None

    def set_base_visible(self, visible: bool) -> bool:
        self.base_visible = bool(visible)
        return self.base_visible

    def toggle_base_visibility(self) -> bool:
        self.base_visible = not self.base_visible
        return self.base_visible

    def set_base_locked(self, locked: bool) -> bool:
        self.base_locked = bool(locked)
        return self.base_locked

    # ------------------------------------------------------------------
    # Layer CRUD & Convenience Primitive Builders
    # ------------------------------------------------------------------

    def _allocate_id(self, prefix: str = "layer") -> str:
        existing = {layer.layer_id for layer in self._layers}
        while True:
            cand = f"{prefix}_{self._next_id_counter}"
            self._next_id_counter += 1
            if cand not in existing:
                return cand

    def _reindex_z(self) -> None:
        """Assign contiguous 0..N-1 z_index values matching current bottom-to-top list order."""
        for idx, lyr in enumerate(self._layers):
            lyr.z_index = idx

    def _normalize_z_indices(self) -> None:
        self._reindex_z()

    def add_layer(
        self,
        layer: Optional[AnnotationLayer] = None,
        **kwargs: Any,
    ) -> AnnotationLayer:
        """Add an ``AnnotationLayer`` (or construct one from kwargs) at the top z-index."""
        if layer is None:
            kind = str(kwargs.get("kind", "rect")).strip().lower()
            lid = kwargs.pop("layer_id", None) or self._allocate_id(kind)
            layer = AnnotationLayer(layer_id=lid, **kwargs)
        else:
            if not layer.layer_id or any(l.layer_id == layer.layer_id for l in self._layers):
                layer.layer_id = self._allocate_id(layer.kind)
        layer.z_index = len(self._layers)
        self._layers.append(layer)
        self._reindex_z()
        return layer

    def add_arrow(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        control_points: Optional[Sequence[Tuple[float, float]]] = None,
        stroke: str = "#D55E00",
        stroke_width: float = 2.2,
        dasharray: str = "",
        arrowhead_size: float = 8.0,
        name: str = "",
    ) -> AnnotationLayer:
        """Add a callout arrow (straight, quadratic Bezier with 1 CP, or cubic Bezier with 2 CPs)."""
        fx1 = _require_bounded_coord(x1, "x1")
        fy1 = _require_bounded_coord(y1, "y1")
        fx2 = _require_bounded_coord(x2, "x2")
        fy2 = _require_bounded_coord(y2, "y2")
        cps = _require_bounded_points(control_points or [], "control_points")
        w = max(1.0, min(_MAX_LAYER_COORD, abs(fx2 - fx1)))
        h = max(1.0, min(_MAX_LAYER_COORD, abs(fy2 - fy1)))
        return self.add_layer(
            kind="arrow",
            x=fx1,
            y=fy1,
            x2=fx2,
            y2=fy2,
            width=w,
            height=h,
            control_points=cps,
            stroke=stroke,
            stroke_width=stroke_width,
            dasharray=dasharray,
            arrowhead_size=arrowhead_size,
            name=name,
        )

    def add_bezier(
        self,
        points: Sequence[Tuple[float, float]],
        control_points: Optional[Sequence[Tuple[float, float]]] = None,
        *,
        stroke: str = "#0072B2",
        stroke_width: float = 2.0,
        fill: str = "none",
        fill_opacity: float = 0.15,
        dasharray: str = "",
        closed: bool = False,
        name: str = "",
    ) -> AnnotationLayer:
        """Add a smooth/freehand cubic Bezier path (``M ... C ...``)."""
        pts = _require_bounded_points(points, "points")
        if len(pts) < 2:
            raise ValueError("Bezier layer requires at least 2 anchor points.")
        cps = _require_bounded_points(control_points or [], "control_points")
        xs = [p[0] for p in pts] + [p[0] for p in cps]
        ys = [p[1] for p in pts] + [p[1] for p in cps]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        return self.add_layer(
            kind="bezier",
            x=min_x,
            y=min_y,
            width=max(1.0, min(_MAX_LAYER_COORD, max_x - min_x)),
            height=max(1.0, min(_MAX_LAYER_COORD, max_y - min_y)),
            points=pts,
            control_points=cps,
            stroke=stroke,
            stroke_width=stroke_width,
            fill=fill,
            fill_opacity=fill_opacity,
            dasharray=dasharray,
            closed=closed,
            name=name,
        )

    def add_text(
        self,
        x: float,
        y: float,
        text: str,
        *,
        font_size: float = 12.0,
        font_weight: str = "normal",
        color: str = "#0f172a",
        pill_bg: Optional[str] = None,
        pill_padding: float = 5.0,
        text_anchor: str = "start",
        width: Optional[float] = None,
        height: Optional[float] = None,
        name: str = "",
    ) -> AnnotationLayer:
        """Add an XML-escaped publication text annotation with optional pill background."""
        fx = _require_bounded_coord(x, "x")
        fy = _require_bounded_coord(y, "y")
        fs = _require_bounded_coord(font_size, "font_size", min_val=4.0)
        pp = _require_bounded_coord(pill_padding, "pill_padding")
        est_w = (
            _require_bounded_coord(width, "width", min_val=1.0)
            if width is not None
            else min(_MAX_LAYER_COORD, max(30.0, len(str(text)) * fs * 0.6 + pp * 2))
        )
        est_h = (
            _require_bounded_coord(height, "height", min_val=1.0)
            if height is not None
            else min(_MAX_LAYER_COORD, max(16.0, fs * 1.4 + pp * 2))
        )
        return self.add_layer(
            kind="text",
            x=fx,
            y=fy,
            width=est_w,
            height=est_h,
            text=str(text),
            font_size=fs,
            font_weight=font_weight,
            text_color=color,
            pill_bg=pill_bg,
            pill_padding=pp,
            text_anchor=text_anchor,
            name=name,
        )

    def add_panel_badge(
        self,
        label: str = "A",
        x: float = 10.0,
        y: float = 10.0,
        *,
        size: float = 24.0,
        font_size: float = 15.0,
        backing_box: bool = True,
        backing_fill: str = "#ffffff",
        backing_stroke: str = "#cbd5e1",
        color: str = "#0f172a",
        name: str = "",
    ) -> AnnotationLayer:
        """Add a bold journal panel badge (``A``/``B``/``C``/``D``) with optional white backing box."""
        fx = _require_bounded_coord(x, "x")
        fy = _require_bounded_coord(y, "y")
        fsz = _require_bounded_coord(size, "size", min_val=14.0)
        ffs = _require_bounded_coord(font_size, "font_size", min_val=4.0)
        return self.add_layer(
            kind="panel_badge",
            x=fx,
            y=fy,
            width=fsz,
            height=fsz,
            text=str(label or "A"),
            font_size=ffs,
            font_weight="bold",
            text_color=color,
            backing_box=backing_box,
            backing_fill=backing_fill,
            backing_stroke=backing_stroke,
            name=name or f"Panel {label}",
        )

    def add_rect(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        *,
        stroke: str = "#0072B2",
        stroke_width: float = 1.8,
        dasharray: str = "",
        fill: str = "#0072B2",
        fill_opacity: float = 0.12,
        rx: float = 3.0,
        name: str = "",
    ) -> AnnotationLayer:
        """Add a highlight rectangle callout."""
        return self.add_layer(
            kind="rect",
            x=_require_bounded_coord(x, "x"),
            y=_require_bounded_coord(y, "y"),
            width=_require_bounded_coord(width, "width", min_val=1.0),
            height=_require_bounded_coord(height, "height", min_val=1.0),
            stroke=stroke,
            stroke_width=stroke_width,
            dasharray=dasharray,
            fill=fill,
            fill_opacity=fill_opacity,
            rx=rx,
            name=name,
        )

    def add_ellipse(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        *,
        stroke: str = "#D55E00",
        stroke_width: float = 1.8,
        dasharray: str = "",
        fill: str = "#D55E00",
        fill_opacity: float = 0.12,
        name: str = "",
    ) -> AnnotationLayer:
        """Add a highlight circle/ellipse callout."""
        return self.add_layer(
            kind="ellipse",
            x=_require_bounded_coord(x, "x"),
            y=_require_bounded_coord(y, "y"),
            width=_require_bounded_coord(width, "width", min_val=1.0),
            height=_require_bounded_coord(height, "height", min_val=1.0),
            stroke=stroke,
            stroke_width=stroke_width,
            dasharray=dasharray,
            fill=fill,
            fill_opacity=fill_opacity,
            name=name,
        )

    def add_scale_bar(
        self,
        x: float,
        y: float,
        width: float = 80.0,
        *,
        label: str = "100 µm",
        tick_count: int = 5,
        stroke: str = "#0f172a",
        stroke_width: float = 2.0,
        font_size: float = 10.0,
        height: float = 22.0,
        name: str = "",
    ) -> AnnotationLayer:
        """Add a calibrated scientific scale bar with ticks and unit label."""
        return self.add_layer(
            kind="scale_bar",
            x=_require_bounded_coord(x, "x"),
            y=_require_bounded_coord(y, "y"),
            width=_require_bounded_coord(width, "width", min_val=20.0),
            height=_require_bounded_coord(height, "height", min_val=14.0),
            text=str(label),
            unit=str(label),
            tick_count=max(2, int(_require_bounded_coord(tick_count, "tick_count", min_val=2.0, max_abs=1000.0))),
            stroke=stroke,
            stroke_width=stroke_width,
            font_size=font_size,
            text_color=stroke,
            name=name or f"Scale Bar ({label})",
        )

    def add_stencil(
        self,
        stencil_name: str,
        x: float,
        y: float,
        width: float = 64.0,
        height: float = 64.0,
        *,
        stroke: str = "#0072B2",
        fill: str = "#e0f2fe",
        stroke_width: float = 1.8,
        name: str = "",
    ) -> AnnotationLayer:
        """Add one of the 7 built-in MIT original clean-room scientific stencils."""
        key = str(stencil_name or "").strip().lower()
        if key not in SCIENTIFIC_STENCILS:
            raise ValueError(
                f"Unknown stencil {stencil_name!r}. Choose from: {', '.join(SCIENTIFIC_STENCILS.keys())}"
            )
        return self.add_layer(
            kind="stencil",
            stencil_name=key,
            x=_require_bounded_coord(x, "x"),
            y=_require_bounded_coord(y, "y"),
            width=_require_bounded_coord(width, "width", min_val=8.0),
            height=_require_bounded_coord(height, "height", min_val=8.0),
            stroke=stroke,
            fill=fill,
            stroke_width=stroke_width,
            name=name or SCIENTIFIC_STENCILS[key]["label"],
        )

    def get_layer(self, layer_id: str) -> Optional[AnnotationLayer]:
        for lyr in self._layers:
            if lyr.layer_id == layer_id:
                return lyr
        return None

    def list_layers(self) -> List[AnnotationLayer]:
        """Return layers ordered by ascending z-index."""
        self._normalize_z_indices()
        return list(self._layers)

    def _require_layer(self, layer_id: str) -> AnnotationLayer:
        lyr = self.get_layer(layer_id)
        if lyr is None:
            raise KeyError(f"Annotation layer {layer_id!r} not found.")
        return lyr

    def edit_layer(self, layer_id: str, *, force: bool = False, **updates: Any) -> AnnotationLayer:
        """Update editable properties of an existing layer."""
        lyr = self._require_layer(layer_id)
        non_meta_keys = set(updates.keys()) - {"locked", "visible"}
        if lyr.locked and not force and non_meta_keys:
            raise PermissionError(f"Layer {layer_id!r} is locked.")
        editable = {
            "name", "x", "y", "width", "height", "x2", "y2", "control_points", "points",
            "text", "stencil_name", "stroke", "stroke_width", "dasharray", "fill",
            "fill_opacity", "stroke_opacity", "opacity", "rx", "font_size", "font_weight",
            "font_family", "text_anchor", "text_color", "pill_bg", "pill_padding",
            "backing_box", "backing_fill", "backing_stroke", "tick_count", "unit",
            "arrowhead_size", "closed", "rotation", "visible", "locked", "metadata",
        }
        for key, val in updates.items():
            if key not in editable:
                raise ValueError(f"Unsupported layer attribute {key!r}.")
            if key == "stencil_name" and val and str(val).lower() not in SCIENTIFIC_STENCILS:
                raise ValueError(f"Unknown stencil {val!r}.")
            if key in ("fill_opacity", "stroke_opacity", "opacity"):
                val = _clamp_opacity(val)
            elif key in ("x", "y", "rx", "rotation", "pill_padding", "arrowhead_size"):
                val = _require_bounded_coord(val, key)
            elif key in ("width", "height"):
                val = _require_bounded_coord(val, key, min_val=1.0)
            elif key in ("x2", "y2") and val is not None:
                val = _require_bounded_coord(val, key)
            elif key == "stroke_width":
                val = _require_bounded_coord(val, key, min_val=0.2)
            elif key == "font_size":
                val = _require_bounded_coord(val, key, min_val=4.0)
            elif key == "tick_count":
                val = max(2, int(_require_bounded_coord(val, key, min_val=2.0, max_abs=1000.0)))
            elif key in ("control_points", "points"):
                val = _require_bounded_points(val, key)
            setattr(lyr, key, val)
        return lyr

    def move_layer(self, layer_id: str, dx: float, dy: float) -> AnnotationLayer:
        """Translate a layer by ``(dx, dy)`` canvas pixels."""
        lyr = self._require_layer(layer_id)
        if lyr.locked:
            raise PermissionError(f"Layer {layer_id!r} is locked.")
        lyr.translate(dx, dy)
        return lyr

    def resize_layer(self, layer_id: str, width: float, height: float) -> AnnotationLayer:
        """Resize a layer to ``(width, height)`` canvas pixels."""
        lyr = self._require_layer(layer_id)
        if lyr.locked:
            raise PermissionError(f"Layer {layer_id!r} is locked.")
        lyr.resize(width, height)
        return lyr

    def delete_layer(self, layer_id: str) -> bool:
        """Remove a layer from the canvas."""
        for idx, lyr in enumerate(self._layers):
            if lyr.layer_id == layer_id:
                del self._layers[idx]
                self._normalize_z_indices()
                return True
        return False

    def toggle_visibility(self, layer_id: str, visible: Optional[bool] = None) -> bool:
        """Toggle or explicitly set visibility for a layer."""
        lyr = self._require_layer(layer_id)
        lyr.visible = (not lyr.visible) if visible is None else bool(visible)
        return lyr.visible

    # ------------------------------------------------------------------
    # Z-Order, Grouping, Snapping & Alignment
    # ------------------------------------------------------------------

    def bring_forward(self, layer_id: str) -> int:
        """Move layer one step higher in z-order and return its new z_index."""
        self._normalize_z_indices()
        idx = next((i for i, l in enumerate(self._layers) if l.layer_id == layer_id), -1)
        if idx < 0:
            raise KeyError(f"Annotation layer {layer_id!r} not found.")
        if idx < len(self._layers) - 1:
            self._layers[idx], self._layers[idx + 1] = self._layers[idx + 1], self._layers[idx]
            self._normalize_z_indices()
        return self._require_layer(layer_id).z_index

    def send_backward(self, layer_id: str) -> int:
        """Move layer one step lower in z-order and return its new z_index."""
        self._normalize_z_indices()
        idx = next((i for i, l in enumerate(self._layers) if l.layer_id == layer_id), -1)
        if idx < 0:
            raise KeyError(f"Annotation layer {layer_id!r} not found.")
        if idx > 0:
            self._layers[idx], self._layers[idx - 1] = self._layers[idx - 1], self._layers[idx]
            self._normalize_z_indices()
        return self._require_layer(layer_id).z_index

    def bring_to_front(self, layer_id: str) -> int:
        self._normalize_z_indices()
        lyr = self._require_layer(layer_id)
        self._layers = [l for l in self._layers if l.layer_id != layer_id] + [lyr]
        self._normalize_z_indices()
        return lyr.z_index

    def send_to_back(self, layer_id: str) -> int:
        self._normalize_z_indices()
        lyr = self._require_layer(layer_id)
        self._layers = [lyr] + [l for l in self._layers if l.layer_id != layer_id]
        self._normalize_z_indices()
        return lyr.z_index

    def group_layers(self, layer_ids: Sequence[str], name: str = "Group") -> AnnotationLayer:
        """Combine 2+ layers into a single composite ``group`` layer preserving child z-order."""
        self._normalize_z_indices()
        unique_ids = list(dict.fromkeys(layer_ids))
        if len(unique_ids) < 2:
            raise ValueError("group_layers requires at least 2 distinct layer IDs.")
        id_set = set(unique_ids)
        members = [l for l in self._layers if l.layer_id in id_set]
        if len(members) != len(unique_ids):
            missing = id_set - {m.layer_id for m in members}
            raise KeyError(f"Cannot group missing layer(s): {sorted(missing)}")
        locked_members = [m.layer_id for m in members if m.locked]
        if locked_members:
            raise ValueError(f"Cannot group locked layer(s): {locked_members}")

        boxes = [m.bounding_box() for m in members]
        min_x = min(b[0] for b in boxes)
        min_y = min(b[1] for b in boxes)
        max_x = max(b[2] for b in boxes)
        max_y = max(b[3] for b in boxes)
        insert_pos = max(m.z_index for m in members)

        remaining = [l for l in self._layers if l.layer_id not in id_set]
        grp = AnnotationLayer(
            layer_id=self._allocate_id("group"),
            kind="group",
            name=name or "Group",
            x=min_x,
            y=min_y,
            width=max(1.0, max_x - min_x),
            height=max(1.0, max_y - min_y),
            children=members,
            z_index=insert_pos,
        )
        # Insert group at relative position corresponding to topmost member
        pos = min(len(remaining), max(0, insert_pos - len(members) + 1))
        remaining.insert(pos, grp)
        self._layers = remaining
        self._normalize_z_indices()
        return grp

    def ungroup_layer(self, group_layer_id: str) -> List[AnnotationLayer]:
        """Dissolve a ``group`` layer back into its top-level member layers."""
        self._normalize_z_indices()
        idx = next((i for i, l in enumerate(self._layers) if l.layer_id == group_layer_id), -1)
        if idx < 0:
            raise KeyError(f"Group layer {group_layer_id!r} not found.")
        grp = self._layers[idx]
        if grp.kind != "group":
            raise ValueError(f"Layer {group_layer_id!r} is kind={grp.kind!r}, not 'group'.")
        restored = list(grp.children)
        self._layers = self._layers[:idx] + restored + self._layers[idx + 1 :]
        self._normalize_z_indices()
        return restored

    def snap_to_grid(
        self,
        step_px: float = 10.0,
        layer_ids: Optional[Sequence[str]] = None,
    ) -> int:
        """Snap target (or all unlocked) layers to the nearest ``step_px`` grid interval."""
        step = float(step_px)
        if step <= 0:
            raise ValueError("step_px must be strictly positive.")
        targets = (
            [self._require_layer(lid) for lid in layer_ids]
            if layer_ids is not None
            else list(self._layers)
        )
        snapped = 0
        for lyr in targets:
            if not lyr.locked:
                lyr.snap(step)
                snapped += 1
        return snapped

    def align_layers(
        self,
        mode: str,
        layer_ids: Optional[Sequence[str]] = None,
    ) -> List[AnnotationLayer]:
        """
        Align or distribute target (or all unlocked) layers.

        Supported modes: ``left``, ``center``, ``right``, ``top``, ``middle``,
        ``bottom``, ``distribute_h``, ``distribute_v``.
        """
        op = str(mode or "").strip().lower()
        if op not in ALIGN_MODES:
            raise ValueError(f"Unknown alignment mode {mode!r}; expected one of {ALIGN_MODES}")

        targets = (
            [self._require_layer(lid) for lid in layer_ids]
            if layer_ids is not None
            else [l for l in self._layers if not l.locked]
        )
        targets = [l for l in targets if not l.locked]
        if len(targets) < 2:
            return targets

        boxes = [(lyr, lyr.bounding_box()) for lyr in targets]

        if op == "left":
            anchor = min(b[0] for _, b in boxes)
            for lyr, b in boxes:
                lyr.translate(anchor - b[0], 0.0)
        elif op == "right":
            anchor = max(b[2] for _, b in boxes)
            for lyr, b in boxes:
                lyr.translate(anchor - b[2], 0.0)
        elif op == "center":
            anchor = 0.5 * (min(b[0] for _, b in boxes) + max(b[2] for _, b in boxes))
            for lyr, b in boxes:
                cx = 0.5 * (b[0] + b[2])
                lyr.translate(anchor - cx, 0.0)
        elif op == "top":
            anchor = min(b[1] for _, b in boxes)
            for lyr, b in boxes:
                lyr.translate(0.0, anchor - b[1])
        elif op == "bottom":
            anchor = max(b[3] for _, b in boxes)
            for lyr, b in boxes:
                lyr.translate(0.0, anchor - b[3])
        elif op == "middle":
            anchor = 0.5 * (min(b[1] for _, b in boxes) + max(b[3] for _, b in boxes))
            for lyr, b in boxes:
                cy = 0.5 * (b[1] + b[3])
                lyr.translate(0.0, anchor - cy)
        elif op == "distribute_h":
            if len(boxes) >= 3:
                ordered = sorted(boxes, key=lambda item: item[1][0])
                first_min = ordered[0][1][0]
                last_max = ordered[-1][1][2]
                total_w = sum(b[2] - b[0] for _, b in ordered)
                gap = (last_max - first_min - total_w) / float(len(ordered) - 1)
                cursor = first_min
                for lyr, b in ordered:
                    bw = b[2] - b[0]
                    lyr.translate(cursor - b[0], 0.0)
                    cursor += bw + gap
        elif op == "distribute_v":
            if len(boxes) >= 3:
                ordered = sorted(boxes, key=lambda item: item[1][1])
                first_min = ordered[0][1][1]
                last_max = ordered[-1][1][3]
                total_h = sum(b[3] - b[1] for _, b in ordered)
                gap = (last_max - first_min - total_h) / float(len(ordered) - 1)
                cursor = first_min
                for lyr, b in ordered:
                    bh = b[3] - b[1]
                    lyr.translate(0.0, cursor - b[1])
                    cursor += bh + gap

        return targets

    # ------------------------------------------------------------------
    # SVG Rendering & Export Pipeline
    # ------------------------------------------------------------------

    @staticmethod
    def _build_bezier_d(layer: AnnotationLayer) -> str:
        """Construct a smooth cubic Bezier ``M ... C ...`` path string."""
        pts = list(layer.points)
        if not pts:
            pts = [
                (layer.x, layer.y + layer.height),
                (layer.x + layer.width, layer.y),
            ]
        if len(pts) == 1:
            return f"M {pts[0][0]:.2f} {pts[0][1]:.2f}"

        cps = list(layer.control_points)
        segs: List[str] = [f"M {pts[0][0]:.2f} {pts[0][1]:.2f}"]

        # Explicit cubic control points: 2 control points per segment
        expected_cps = 2 * (len(pts) - 1)
        if len(cps) >= expected_cps:
            for i in range(len(pts) - 1):
                c1 = cps[2 * i]
                c2 = cps[2 * i + 1]
                p2 = pts[i + 1]
                segs.append(
                    f"C {c1[0]:.2f} {c1[1]:.2f}, {c2[0]:.2f} {c2[1]:.2f}, {p2[0]:.2f} {p2[1]:.2f}"
                )
        else:
            # Catmull-Rom to cubic Bezier conversion for smooth freehand curves
            n = len(pts)
            for i in range(n - 1):
                p0 = pts[max(0, i - 1)]
                p1 = pts[i]
                p2 = pts[i + 1]
                p3 = pts[min(n - 1, i + 2)]
                c1x = p1[0] + (p2[0] - p0[0]) / 6.0
                c1y = p1[1] + (p2[1] - p0[1]) / 6.0
                c2x = p2[0] - (p3[0] - p1[0]) / 6.0
                c2y = p2[1] - (p3[1] - p1[1]) / 6.0
                segs.append(
                    f"C {c1x:.2f} {c1y:.2f}, {c2x:.2f} {c2y:.2f}, {p2[0]:.2f} {p2[1]:.2f}"
                )

        if layer.closed:
            segs.append("Z")
        return " ".join(segs)

    def _collect_arrow_markers(self, layers: Iterable[AnnotationLayer], markers: Dict[str, Tuple[str, float]]) -> None:
        for lyr in layers:
            if not lyr.visible:
                continue
            if lyr.kind == "group":
                self._collect_arrow_markers(lyr.children, markers)
            elif lyr.kind == "arrow":
                col = _safe_color(lyr.stroke, "#D55E00")
                sz = max(4.0, float(lyr.arrowhead_size))
                mid = self._marker_id(col, sz)
                markers[mid] = (col, sz)

    @staticmethod
    def _marker_id(color: str, size: float) -> str:
        safe_key = re.sub(r"[^a-zA-Z0-9]+", "_", color).strip("_") or "ink"
        try:
            sf = float(size)
            if not math.isfinite(sf) or sf <= 0:
                sf = 8.0
        except (TypeError, ValueError, OverflowError):
            sf = 8.0
        sf = max(1.0, min(200.0, sf))
        return f"mw-arrow-{safe_key}-{int(round(sf * 10))}"

    def _render_layer_svg(self, layer: AnnotationLayer) -> str:
        if not layer.visible:
            return ""

        lid_esc = _escape_xml(layer.layer_id)
        name_esc = _escape_xml(layer.name)
        kind_esc = _escape_xml(layer.kind)
        op_attr = f' opacity="{layer.opacity:.3f}"' if layer.opacity < 0.999 else ""

        rot_attr = ""
        if abs(layer.rotation) > 1e-4:
            b0, b1, b2, b3 = layer.bounding_box()
            cx = 0.5 * (b0 + b2)
            cy = 0.5 * (b1 + b3)
            rot_attr = f' transform="rotate({layer.rotation:.2f} {cx:.2f} {cy:.2f})"'

        stroke = _safe_color(layer.stroke, "#1e293b")
        fill = _safe_color(layer.fill, "none")
        dash = _safe_dasharray(layer.dasharray)
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""

        if layer.kind == "group":
            inner = "".join(self._render_layer_svg(child) for child in layer.children)
            return (
                f'<g id="{lid_esc}" data-layer-kind="group" data-layer-name="{name_esc}"'
                f'{op_attr}{rot_attr}>{inner}</g>'
            )

        if layer.kind == "arrow":
            ex = layer.x2 if layer.x2 is not None else layer.x + layer.width
            ey = layer.y2 if layer.y2 is not None else layer.y + layer.height
            mid = self._marker_id(stroke, max(4.0, float(layer.arrowhead_size)))
            if len(layer.control_points) == 1:
                c1 = layer.control_points[0]
                d_str = f"M {layer.x:.2f} {layer.y:.2f} Q {c1[0]:.2f} {c1[1]:.2f}, {ex:.2f} {ey:.2f}"
                geom = (
                    f'<path d="{d_str}" fill="none" stroke="{stroke}" '
                    f'stroke-width="{layer.stroke_width:.2f}" stroke-opacity="{layer.stroke_opacity:.3f}" '
                    f'stroke-linecap="round"{dash_attr} marker-end="url(#{mid})"/>'
                )
            elif len(layer.control_points) >= 2:
                c1, c2 = layer.control_points[0], layer.control_points[1]
                d_str = (
                    f"M {layer.x:.2f} {layer.y:.2f} "
                    f"C {c1[0]:.2f} {c1[1]:.2f}, {c2[0]:.2f} {c2[1]:.2f}, {ex:.2f} {ey:.2f}"
                )
                geom = (
                    f'<path d="{d_str}" fill="none" stroke="{stroke}" '
                    f'stroke-width="{layer.stroke_width:.2f}" stroke-opacity="{layer.stroke_opacity:.3f}" '
                    f'stroke-linecap="round"{dash_attr} marker-end="url(#{mid})"/>'
                )
            else:
                geom = (
                    f'<line x1="{layer.x:.2f}" y1="{layer.y:.2f}" x2="{ex:.2f}" y2="{ey:.2f}" '
                    f'stroke="{stroke}" stroke-width="{layer.stroke_width:.2f}" '
                    f'stroke-opacity="{layer.stroke_opacity:.3f}" stroke-linecap="round"'
                    f'{dash_attr} marker-end="url(#{mid})"/>'
                )
            return (
                f'<g id="{lid_esc}" data-layer-kind="{kind_esc}" data-layer-name="{name_esc}"'
                f'{op_attr}{rot_attr}>{geom}</g>'
            )

        if layer.kind == "bezier":
            d_str = self._build_bezier_d(layer)
            geom = (
                f'<path d="{d_str}" fill="{fill}" fill-opacity="{layer.fill_opacity:.3f}" '
                f'stroke="{stroke}" stroke-width="{layer.stroke_width:.2f}" '
                f'stroke-opacity="{layer.stroke_opacity:.3f}" stroke-linecap="round" '
                f'stroke-linejoin="round"{dash_attr}/>'
            )
            return (
                f'<g id="{lid_esc}" data-layer-kind="{kind_esc}" data-layer-name="{name_esc}"'
                f'{op_attr}{rot_attr}>{geom}</g>'
            )

        if layer.kind == "text":
            txt_col = _safe_color(layer.text_color, "#0f172a")
            fw = _safe_font_weight(layer.font_weight)
            ff = _safe_font_family(layer.font_family)
            anchor = _safe_text_anchor(layer.text_anchor)
            escaped_text = _escape_xml(layer.text)
            parts: List[str] = []
            pad = max(1.0, float(layer.pill_padding))
            if layer.pill_bg:
                pill_fill = _safe_color(layer.pill_bg, "#ffffff")
                rx = max(4.0, layer.height * 0.35)
                parts.append(
                    f'<rect x="{layer.x:.2f}" y="{layer.y:.2f}" '
                    f'width="{layer.width:.2f}" height="{layer.height:.2f}" '
                    f'rx="{rx:.2f}" ry="{rx:.2f}" fill="{pill_fill}" '
                    f'fill-opacity="{layer.fill_opacity:.3f}" stroke="{stroke}" '
                    f'stroke-width="0.9" stroke-opacity="0.45"/>'
                )
            if anchor == "middle":
                tx = layer.x + layer.width * 0.5
            elif anchor == "end":
                tx = layer.x + layer.width - pad
            else:
                tx = layer.x + (pad if layer.pill_bg else 0.0)
            ty = layer.y + (layer.height * 0.5 + layer.font_size * 0.35 if layer.pill_bg else layer.font_size)
            parts.append(
                f'<text x="{tx:.2f}" y="{ty:.2f}" fill="{txt_col}" '
                f'font-family="{ff}" font-size="{layer.font_size:.2f}" '
                f'font-weight="{fw}" text-anchor="{anchor}">{escaped_text}</text>'
            )
            return (
                f'<g id="{lid_esc}" data-layer-kind="{kind_esc}" data-layer-name="{name_esc}"'
                f'{op_attr}{rot_attr}>{"".join(parts)}</g>'
            )

        if layer.kind == "panel_badge":
            txt_col = _safe_color(layer.text_color, "#0f172a")
            ff = _safe_font_family(layer.font_family)
            escaped_label = _escape_xml(layer.text or "A")
            parts = []
            if layer.backing_box:
                bf = _safe_color(layer.backing_fill, "#ffffff")
                bs = _safe_color(layer.backing_stroke, "#cbd5e1")
                parts.append(
                    f'<rect x="{layer.x:.2f}" y="{layer.y:.2f}" '
                    f'width="{layer.width:.2f}" height="{layer.height:.2f}" '
                    f'rx="3.0" ry="3.0" fill="{bf}" fill-opacity="0.94" '
                    f'stroke="{bs}" stroke-width="0.9"/>'
                )
            cx = layer.x + layer.width * 0.5
            cy = layer.y + layer.height * 0.5 + layer.font_size * 0.36
            parts.append(
                f'<text x="{cx:.2f}" y="{cy:.2f}" fill="{txt_col}" '
                f'font-family="{ff}" font-size="{layer.font_size:.2f}" '
                f'font-weight="bold" text-anchor="middle">{escaped_label}</text>'
            )
            return (
                f'<g id="{lid_esc}" data-layer-kind="{kind_esc}" data-layer-name="{name_esc}" '
                f'data-panel="{escaped_label}"{op_attr}{rot_attr}>{"".join(parts)}</g>'
            )

        if layer.kind == "rect":
            geom = (
                f'<rect x="{layer.x:.2f}" y="{layer.y:.2f}" '
                f'width="{layer.width:.2f}" height="{layer.height:.2f}" '
                f'rx="{max(0.0, float(layer.rx)):.2f}" ry="{max(0.0, float(layer.rx)):.2f}" '
                f'fill="{fill}" fill-opacity="{layer.fill_opacity:.3f}" '
                f'stroke="{stroke}" stroke-width="{layer.stroke_width:.2f}" '
                f'stroke-opacity="{layer.stroke_opacity:.3f}"{dash_attr}/>'
            )
            return (
                f'<g id="{lid_esc}" data-layer-kind="{kind_esc}" data-layer-name="{name_esc}"'
                f'{op_attr}{rot_attr}>{geom}</g>'
            )

        if layer.kind == "ellipse":
            cx = layer.x + layer.width * 0.5
            cy = layer.y + layer.height * 0.5
            rx = layer.width * 0.5
            ry = layer.height * 0.5
            geom = (
                f'<ellipse cx="{cx:.2f}" cy="{cy:.2f}" rx="{rx:.2f}" ry="{ry:.2f}" '
                f'fill="{fill}" fill-opacity="{layer.fill_opacity:.3f}" '
                f'stroke="{stroke}" stroke-width="{layer.stroke_width:.2f}" '
                f'stroke-opacity="{layer.stroke_opacity:.3f}"{dash_attr}/>'
            )
            return (
                f'<g id="{lid_esc}" data-layer-kind="{kind_esc}" data-layer-name="{name_esc}"'
                f'{op_attr}{rot_attr}>{geom}</g>'
            )

        if layer.kind == "scale_bar":
            bar_y = layer.y + max(6.0, layer.height * 0.35)
            x_end = layer.x + layer.width
            ticks = max(2, int(layer.tick_count))
            tick_elems = [
                f'<line x1="{layer.x:.2f}" y1="{bar_y:.2f}" x2="{x_end:.2f}" y2="{bar_y:.2f}" '
                f'stroke="{stroke}" stroke-width="{layer.stroke_width:.2f}" stroke-linecap="square"/>'
            ]
            for ti in range(ticks):
                tx = layer.x + (layer.width * ti / float(ticks - 1))
                t_len = 6.0 if (ti == 0 or ti == ticks - 1) else 3.5
                tick_elems.append(
                    f'<line x1="{tx:.2f}" y1="{bar_y - t_len:.2f}" x2="{tx:.2f}" y2="{bar_y + t_len * 0.4:.2f}" '
                    f'stroke="{stroke}" stroke-width="{max(1.0, layer.stroke_width * 0.8):.2f}"/>'
                )
            lbl = _escape_xml(layer.text or layer.unit or "100 µm")
            txt_col = _safe_color(layer.text_color, stroke)
            ff = _safe_font_family(layer.font_family)
            tick_elems.append(
                f'<text x="{layer.x + layer.width * 0.5:.2f}" y="{bar_y + layer.font_size + 4.0:.2f}" '
                f'fill="{txt_col}" font-family="{ff}" font-size="{layer.font_size:.2f}" '
                f'font-weight="600" text-anchor="middle">{lbl}</text>'
            )
            return (
                f'<g id="{lid_esc}" data-layer-kind="{kind_esc}" data-layer-name="{name_esc}"'
                f'{op_attr}{rot_attr}>{"".join(tick_elems)}</g>'
            )

        if layer.kind == "stencil":
            stencil_xml = render_stencil_svg_elements(
                layer.stencil_name,
                layer.x,
                layer.y,
                layer.width,
                layer.height,
                stroke=stroke,
                fill=fill,
                stroke_width=layer.stroke_width,
            )
            return (
                f'<g id="{lid_esc}" data-layer-kind="{kind_esc}" data-layer-name="{name_esc}"'
                f'{op_attr}{rot_attr}>{stencil_xml}</g>'
            )

        return ""

    def export_svg(self, output_path: Optional[str] = None) -> str:
        """
        Compile the canvas (base SVG + ordered visible annotation layers) into
        strictly valid XML ``<svg>`` verified via ``xml.etree.ElementTree.fromstring``.
        """
        self._normalize_z_indices()

        markers: Dict[str, Tuple[str, float]] = {}
        self._collect_arrow_markers(self._layers, markers)

        defs_items: List[str] = []
        for mid, (col, sz) in sorted(markers.items()):
            defs_items.append(
                f'<marker id="{mid}" viewBox="0 0 10 10" refX="8.5" refY="5" '
                f'markerWidth="{sz:.2f}" markerHeight="{sz:.2f}" orient="auto-start-reverse">'
                f'<path d="M 0 1.2 L 9.5 5 L 0 8.8 z" fill="{col}"/>'
                f"</marker>"
            )
        defs_xml = f"<defs>{''.join(defs_items)}</defs>" if defs_items else ""

        bg_xml = ""
        if not self.transparent_background:
            bg_xml = (
                f'<rect id="mw-canvas-bg" x="0" y="0" width="{self.width_px:.2f}" '
                f'height="{self.height_px:.2f}" fill="{_safe_color(self.background, "#ffffff")}"/>'
            )

        base_xml = ""
        if self._base_svg_inner is not None and self.base_visible:
            vb_x, vb_y, vb_w, vb_h = self._base_svg_viewbox
            base_xml = (
                f'<g id="mw-base-svg-layer" data-layer-kind="base_svg" '
                f'data-layer-name="{_escape_xml(self.base_name)}" '
                f'data-locked="{"true" if self.base_locked else "false"}">'
                f'<svg x="0" y="0" width="{self.width_px:.2f}" height="{self.height_px:.2f}" '
                f'viewBox="{vb_x:.4f} {vb_y:.4f} {vb_w:.4f} {vb_h:.4f}" '
                f'preserveAspectRatio="xMidYMid meet">'
                f"{self._base_svg_inner}</svg></g>"
            )

        ann_xml = "".join(self._render_layer_svg(lyr) for lyr in self._layers if lyr.visible)

        svg_str = (
            f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="{SVG_NS}" xmlns:xlink="{XLINK_NS}" '
            f'width="{self.width_mm:.2f}mm" height="{self.height_mm:.2f}mm" '
            f'viewBox="0 0 {self.width_px:.2f} {self.height_px:.2f}">'
            f"{defs_xml}{bg_xml}{base_xml}"
            f'<g id="mw-annotations-layer">{ann_xml}</g>'
            f"</svg>"
        )

        # Hard XML well-formedness verification
        ET.fromstring(svg_str.encode("utf-8"))

        if output_path:
            atomic_write(output_path, svg_str, encoding="utf-8")

        return svg_str

    def export_png_600dpi(self, output_path: str, dpi: int = 600) -> str:
        """
        Export the annotated figure as a 600-DPI lossless PNG with exact ``pHYs`` chunk
        using ``TableauPlotterEngine.export_png_600dpi``.
        """
        abs_out = os.path.abspath(output_path)
        svg_str = self.export_svg()
        try:
            dpi_f = float(dpi)
            safe_dpi = max(72, min(1200, int(round(dpi_f)))) if math.isfinite(dpi_f) and dpi_f > 0 else 600
        except (TypeError, ValueError, OverflowError):
            safe_dpi = 600
        TableauPlotterEngine.export_png_600dpi(
            svg_str,
            abs_out,
            dpi=safe_dpi,
            width_mm=self.width_mm,
            height_mm=self.height_mm,
        )
        return abs_out

    def export_pdf(self, output_path: str) -> bool:
        """
        Export the annotated figure to vector PDF via ``multiwriter.docx_engine.svg_vector.convert_svg_to_pdf``.
        Returns ``False`` gracefully when no local vector SVG->PDF converter is installed.
        """
        abs_out = os.path.abspath(output_path)
        svg_str = self.export_svg()
        tmp_svg: Optional[str] = None
        try:
            fd, tmp_svg = tempfile.mkstemp(prefix=".mw_ann_", suffix=".svg")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(svg_str)
            from multiwriter.docx_engine.svg_vector import convert_svg_to_pdf

            return bool(convert_svg_to_pdf(tmp_svg, abs_out))
        except Exception as exc:
            log_suppressed(_logger, f"SVG annotator PDF export failed for {abs_out!r}", exc)
            return False
        finally:
            if tmp_svg and os.path.exists(tmp_svg):
                try:
                    os.unlink(tmp_svg)
                except OSError as rm_exc:
                    log_suppressed(_logger, f"Failed removing temporary SVG {tmp_svg!r}", rm_exc)

    @staticmethod
    def detect_inkscape() -> Optional[str]:
        return detect_inkscape()

    @staticmethod
    def build_inkscape_handoff_cmd(svg_path: str, inkscape_bin: Optional[str] = None) -> List[str]:
        return build_inkscape_handoff_cmd(svg_path, inkscape_bin=inkscape_bin)

    def to_json(self) -> str:
        """Serialize canvas state and layers to JSON."""
        payload = {
            "preset": self.preset,
            "width_mm": self.width_mm,
            "height_mm": self.height_mm,
            "width_px": self.width_px,
            "height_px": self.height_px,
            "background": self.background,
            "transparent_background": self.transparent_background,
            "base_name": self.base_name,
            "base_visible": self.base_visible,
            "base_locked": self.base_locked,
            "base_svg_inner": self._base_svg_inner,
            "base_svg_viewbox": list(self._base_svg_viewbox),
            "layers": [lyr.to_dict() for lyr in self.list_layers()],
        }
        return json.dumps(payload, indent=2)

    @classmethod
    def from_json(cls, json_str: str) -> "SvgAnnotationCanvas":
        """Reconstruct a canvas from ``to_json()`` output, sanitizing any embedded base SVG."""
        data = json.loads(json_str)

        def _fin_dim(raw_v: Any, default_v: float) -> float:
            try:
                fv = float(raw_v)
                return fv if (math.isfinite(fv) and 1.0 <= fv <= 50000.0) else default_v
            except (TypeError, ValueError, OverflowError):
                return default_v

        canvas = cls(
            width_mm=_fin_dim(data.get("width_mm", 170.0), 170.0),
            height_mm=_fin_dim(data.get("height_mm", 110.0), 110.0),
            background=str(data.get("background", "#ffffff")),
            transparent_background=bool(data.get("transparent_background", False)),
        )
        canvas.preset = str(data.get("preset", "custom"))
        canvas.width_px = _fin_dim(data.get("width_px", canvas.width_px), canvas.width_px)
        canvas.height_px = _fin_dim(data.get("height_px", canvas.height_px), canvas.height_px)
        canvas.base_name = str(data.get("base_name", "Base Figure"))
        canvas.base_visible = bool(data.get("base_visible", True))
        canvas.base_locked = bool(data.get("base_locked", True))
        raw_inner = data.get("base_svg_inner")
        if raw_inner:
            wrapped = f'<svg xmlns="{SVG_NS}" xmlns:xlink="{XLINK_NS}">{raw_inner}</svg>'
            sanitized_inner, _, _, _ = _parse_and_sanitize_base_svg(wrapped)
            canvas._base_svg_inner = sanitized_inner
        else:
            canvas._base_svg_inner = None
        vb = data.get("base_svg_viewbox")
        if isinstance(vb, list) and len(vb) == 4:
            try:
                vb_nums = [float(x) for x in vb]
                if all(math.isfinite(x) for x in vb_nums) and vb_nums[2] > 0 and vb_nums[3] > 0:
                    canvas._base_svg_viewbox = (vb_nums[0], vb_nums[1], vb_nums[2], vb_nums[3])
            except (TypeError, ValueError, OverflowError) as exc:
                log_suppressed(_logger, "Invalid base_svg_viewbox in from_json; using default", exc)

        def _z_key(item: Any) -> int:
            if not isinstance(item, dict):
                return 0
            try:
                zv = float(item.get("z_index", 0))
                return int(zv) if math.isfinite(zv) else 0
            except (TypeError, ValueError, OverflowError):
                return 0

        raw_layers = sorted(data.get("layers", []), key=_z_key)
        for lyr_d in raw_layers:
            if isinstance(lyr_d, dict):
                canvas.add_layer(AnnotationLayer.from_dict(lyr_d))
        return canvas


# =============================================================================
# Qt6 + Headless Interactive Editor Widget (SvgAnnotatorWidget)
# =============================================================================

def _load_qt_svg_classes() -> Tuple[Any, Any]:
    """Dynamically probe QtSvg / QtSvgWidgets via active QT_BINDING without direct PyQt imports."""
    if not QT_AVAILABLE:
        return None, None
    prefix = QT_BINDING if QT_BINDING in ("PySide6", "PyQt6") else "PySide6"
    svg_renderer = None
    svg_widget = None
    try:
        mod_svg = importlib.import_module(f"{prefix}.QtSvg")
        svg_renderer = getattr(mod_svg, "QSvgRenderer", None)
    except ImportError as exc:
        log_suppressed(_logger, f"{prefix}.QtSvg unavailable", exc)
    try:
        mod_svgw = importlib.import_module(f"{prefix}.QtSvgWidgets")
        svg_widget = getattr(mod_svgw, "QSvgWidget", None)
    except ImportError as exc:
        log_suppressed(_logger, f"{prefix}.QtSvgWidgets unavailable", exc)
    return svg_renderer, svg_widget


_QSvgRenderer, _QSvgWidget = _load_qt_svg_classes()

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None and QtGui is not None:
    _QWidget = QtWidgets.QWidget
    _QVBoxLayout = QtWidgets.QVBoxLayout
    _QHBoxLayout = QtWidgets.QHBoxLayout
    _QFormLayout = QtWidgets.QFormLayout
    _QGroupBox = QtWidgets.QGroupBox
    _QLabel = QtWidgets.QLabel
    _QPushButton = QtWidgets.QPushButton
    _QCheckBox = QtWidgets.QCheckBox
    _QComboBox = QtWidgets.QComboBox
    _QLineEdit = QtWidgets.QLineEdit
    _QDoubleSpinBox = QtWidgets.QDoubleSpinBox
    _QTreeWidget = QtWidgets.QTreeWidget
    _QTreeWidgetItem = QtWidgets.QTreeWidgetItem
    _QSplitter = QtWidgets.QSplitter
    _QScrollArea = QtWidgets.QScrollArea
    _QTextBrowser = QtWidgets.QTextBrowser
    _QFileDialog = QtWidgets.QFileDialog
    _QMessageBox = QtWidgets.QMessageBox
    _QHeaderView = QtWidgets.QHeaderView
    _QAbstractItemView = QtWidgets.QAbstractItemView
    _Qt = QtCore.Qt
    _QByteArray = QtCore.QByteArray
    _QPixmap = QtGui.QPixmap
    _QPainter = QtGui.QPainter
    _QColor = QtGui.QColor
else:
    class _HeadlessSignal:
        def __init__(self) -> None:
            self._cbs: List[Any] = []

        def connect(self, cb: Any) -> None:
            if callable(cb) and cb not in self._cbs:
                self._cbs.append(cb)

        def emit(self, *args: Any, **kwargs: Any) -> None:
            for cb in list(self._cbs):
                cb(*args, **kwargs)

    class _HeadlessTreeItem:
        def __init__(self, values: Optional[Sequence[str]] = None) -> None:
            self._values = [str(v) for v in (values or [])]
            self._data: Dict[Tuple[int, int], Any] = {}
            self._selected = False

        def text(self, col: int = 0) -> str:
            return self._values[col] if 0 <= col < len(self._values) else ""

        def setData(self, col: int, role: int, value: Any) -> None:
            self._data[(col, role)] = value

        def data(self, col: int, role: int) -> Any:
            return self._data.get((col, role))

        def setSelected(self, val: bool) -> None:
            self._selected = bool(val)

        def isSelected(self) -> bool:
            return self._selected

    class _HeadlessWidget:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self._signals: Dict[str, _HeadlessSignal] = {}
            self._stylesheet: str = ""
            self._text: str = args[0] if (args and isinstance(args[0], str)) else ""
            self._html: str = ""
            self._checked: bool = False
            self._enabled: bool = True
            self._tooltip: str = ""
            self._value: float = 0.0
            self._combo_items: List[str] = []
            self._combo_idx: int = -1
            self._top_items: List[_HeadlessTreeItem] = []
            self._current_item: Optional[_HeadlessTreeItem] = None

        def __getattr__(self, name: str) -> Any:
            if name.startswith("_"):
                raise AttributeError(name)
            if name in (
                "clicked",
                "toggled",
                "stateChanged",
                "currentTextChanged",
                "currentIndexChanged",
                "itemSelectionChanged",
                "valueChanged",
                "textChanged",
            ):
                if name not in self._signals:
                    self._signals[name] = _HeadlessSignal()
                return self._signals[name]
            return lambda *a, **k: self

        def setStyleSheet(self, css: str = "") -> None:
            self._stylesheet = str(css)

        def styleSheet(self) -> str:
            return self._stylesheet

        def setText(self, txt: str) -> None:
            self._text = str(txt)

        def text(self) -> str:
            return self._text

        def setHtml(self, markup: str) -> None:
            self._html = str(markup)

        def toHtml(self) -> str:
            return self._html

        def setChecked(self, val: bool) -> None:
            self._checked = bool(val)

        def isChecked(self) -> bool:
            return self._checked

        def setEnabled(self, val: bool) -> None:
            self._enabled = bool(val)

        def isEnabled(self) -> bool:
            return self._enabled

        def setToolTip(self, tip: str) -> None:
            self._tooltip = str(tip)

        def toolTip(self) -> str:
            return self._tooltip

        def setValue(self, val: float) -> None:
            self._value = float(val)

        def value(self) -> float:
            return self._value

        def setRange(self, lo: float, hi: float) -> None:
            self._range = (lo, hi)

        def setSingleStep(self, step: float) -> None:
            self._step = step

        def setDecimals(self, n: int) -> None:
            self._decimals = int(n)

        def addItem(self, label: str, userData: Any = None) -> None:
            self._combo_items.append(str(label))
            if self._combo_idx < 0:
                self._combo_idx = 0
                self._text = self._combo_items[0]

        def addItems(self, items: Sequence[str]) -> None:
            for it in items:
                self.addItem(str(it))

        def count(self) -> int:
            return len(self._combo_items)

        def itemText(self, idx: int) -> str:
            return self._combo_items[idx] if 0 <= idx < len(self._combo_items) else ""

        def currentText(self) -> str:
            if 0 <= self._combo_idx < len(self._combo_items):
                return self._combo_items[self._combo_idx]
            return self._text

        def setCurrentText(self, val: str) -> None:
            s = str(val)
            self._text = s
            if s in self._combo_items:
                self._combo_idx = self._combo_items.index(s)
            if "currentTextChanged" in self._signals:
                self._signals["currentTextChanged"].emit(s)

        def clear(self) -> None:
            self._top_items.clear()
            self._current_item = None

        def addTopLevelItem(self, item: _HeadlessTreeItem) -> None:
            self._top_items.append(item)

        def topLevelItemCount(self) -> int:
            return len(self._top_items)

        def topLevelItem(self, idx: int) -> Optional[_HeadlessTreeItem]:
            return self._top_items[idx] if 0 <= idx < len(self._top_items) else None

        def setCurrentItem(self, item: Optional[_HeadlessTreeItem]) -> None:
            self._current_item = item
            if item is not None:
                item.setSelected(True)

        def currentItem(self) -> Optional[_HeadlessTreeItem]:
            return self._current_item

        def selectedItems(self) -> List[_HeadlessTreeItem]:
            sel = [it for it in self._top_items if it.isSelected()]
            if not sel and self._current_item is not None:
                return [self._current_item]
            return sel

        def header(self) -> Any:
            return self

        def close(self) -> bool:
            return True

    class _HeadlessFileDialog:
        @staticmethod
        def getOpenFileName(*a: Any, **k: Any) -> Tuple[str, str]:
            return ("", "")

        @staticmethod
        def getSaveFileName(*a: Any, **k: Any) -> Tuple[str, str]:
            return ("", "")

    class _HeadlessMessageBox:
        @staticmethod
        def information(*a: Any, **k: Any) -> None:
            return None

        @staticmethod
        def warning(*a: Any, **k: Any) -> None:
            return None

    class _HeadlessHeaderView:
        class ResizeMode:
            Interactive = 0
            Stretch = 1
            ResizeToContents = 2

    class _HeadlessAbstractItemView:
        class SelectionMode:
            ExtendedSelection = 3

    class _HeadlessQt:
        class Orientation:
            Horizontal = 1
            Vertical = 2

        class AlignmentFlag:
            AlignCenter = 0x0084

        class ItemDataRole:
            UserRole = 256

    _QWidget = _HeadlessWidget
    _QVBoxLayout = _HeadlessWidget
    _QHBoxLayout = _HeadlessWidget
    _QFormLayout = _HeadlessWidget
    _QGroupBox = _HeadlessWidget
    _QLabel = _HeadlessWidget
    _QPushButton = _HeadlessWidget
    _QCheckBox = _HeadlessWidget
    _QComboBox = _HeadlessWidget
    _QLineEdit = _HeadlessWidget
    _QDoubleSpinBox = _HeadlessWidget
    _QTreeWidget = _HeadlessWidget
    _QTreeWidgetItem = _HeadlessTreeItem
    _QSplitter = _HeadlessWidget
    _QScrollArea = _HeadlessWidget
    _QTextBrowser = _HeadlessWidget
    _QFileDialog = _HeadlessFileDialog
    _QMessageBox = _HeadlessMessageBox
    _QHeaderView = _HeadlessHeaderView
    _QAbstractItemView = _HeadlessAbstractItemView
    _Qt = _HeadlessQt
    _QByteArray = bytes
    _QPixmap = None
    _QPainter = None
    _QColor = None


class SvgAnnotatorWidget(_QWidget):
    """
    Interactive offline SVG Figure Annotator widget with layer tree, primitive &
    7-stencil toolbar, property inspector, live SVG preview, export actions, and
    full Light / Dark / Book Sepia theme parity.
    """

    figure_exported = Signal(str)

    def __init__(self, parent: Any = None, canvas: Optional[SvgAnnotationCanvas] = None) -> None:
        super().__init__(parent)
        self.canvas: SvgAnnotationCanvas = canvas if canvas is not None else SvgAnnotationCanvas("170mm")
        self._theme_mode: str = "light"
        self._badge_counter: int = 0
        self.last_svg: str = ""
        self._svg_label: Any = None
        self._svg_widget: Any = None
        self._preview_browser: Any = None

        self._build_ui()
        self.apply_theme("light")
        self.refresh_all()

    def _build_ui(self) -> None:
        root = _QVBoxLayout(self)

        # ---- Top Canvas & Primitive Toolbar ----
        top_bar = _QHBoxLayout()
        self.lbl_preset = _QLabel("Canvas:")
        self.cb_canvas_preset = _QComboBox()
        self.cb_canvas_preset.addItems(list(JOURNAL_CANVAS_PRESETS.keys()))
        if self.canvas.preset in JOURNAL_CANVAS_PRESETS:
            self.cb_canvas_preset.setCurrentText(self.canvas.preset)
        self.cb_canvas_preset.currentTextChanged.connect(self._on_preset_changed)

        self.btn_load_base = _QPushButton("Load Base SVG...")
        self.btn_load_base.clicked.connect(self._on_browse_base_svg)
        self.chk_base_visible = _QCheckBox("Show Base Layer")
        self.chk_base_visible.setChecked(self.canvas.base_visible)
        self.chk_base_visible.toggled.connect(self._on_toggle_base_visible)

        self.btn_inkscape = _QPushButton("Open in Inkscape")
        ink_path = detect_inkscape()
        self.btn_inkscape.setEnabled(ink_path is not None)
        self.btn_inkscape.setToolTip(
            f"Hand off SVG to {ink_path}" if ink_path else "Install Inkscape locally to enable handoff"
        )
        self.btn_inkscape.clicked.connect(self._on_open_inkscape)

        for w in (self.lbl_preset, self.cb_canvas_preset, self.btn_load_base, self.chk_base_visible, self.btn_inkscape):
            top_bar.addWidget(w)
        root.addLayout(top_bar)

        # ---- Primitive & Scientific Stencil Toolbar ----
        prim_bar = _QHBoxLayout()
        self.btn_add_arrow = _QPushButton("+ Arrow")
        self.btn_add_arrow.clicked.connect(lambda _checked=False: self.add_primitive("arrow"))
        self.btn_add_bezier = _QPushButton("+ Bézier")
        self.btn_add_bezier.clicked.connect(lambda _checked=False: self.add_primitive("bezier"))
        self.btn_add_text = _QPushButton("+ Text")
        self.btn_add_text.clicked.connect(lambda _checked=False: self.add_primitive("text"))
        self.btn_add_badge = _QPushButton("+ Panel Badge")
        self.btn_add_badge.clicked.connect(lambda _checked=False: self.add_primitive("panel_badge"))
        self.btn_add_rect = _QPushButton("+ Rect")
        self.btn_add_rect.clicked.connect(lambda _checked=False: self.add_primitive("rect"))
        self.btn_add_ellipse = _QPushButton("+ Ellipse")
        self.btn_add_ellipse.clicked.connect(lambda _checked=False: self.add_primitive("ellipse"))
        self.btn_add_scale = _QPushButton("+ Scale Bar")
        self.btn_add_scale.clicked.connect(lambda _checked=False: self.add_primitive("scale_bar"))

        self.cb_stencil = _QComboBox()
        self.cb_stencil.addItems(list_scientific_stencils())
        self.btn_add_stencil = _QPushButton("+ Stencil")
        self.btn_add_stencil.clicked.connect(lambda _checked=False: self.add_primitive("stencil"))

        for w in (
            self.btn_add_arrow,
            self.btn_add_bezier,
            self.btn_add_text,
            self.btn_add_badge,
            self.btn_add_rect,
            self.btn_add_ellipse,
            self.btn_add_scale,
            self.cb_stencil,
            self.btn_add_stencil,
        ):
            prim_bar.addWidget(w)
        root.addLayout(prim_bar)

        # ---- Center 3-Column Splitter: Layer Tree | Live SVG Preview | Property Inspector ----
        splitter = _QSplitter(_Qt.Orientation.Horizontal)

        # Left: Layer Tree & Arrangement Controls
        left_panel = _QWidget()
        left_layout = _QVBoxLayout(left_panel)
        self.grp_layers = _QGroupBox("Layers")
        lyr_inner = _QVBoxLayout(self.grp_layers)
        self.layer_tree = _QTreeWidget()
        self.layer_tree.setColumnCount(4)
        self.layer_tree.setHeaderLabels(["Layer", "Type", "Vis", "Z"])
        self.layer_tree.setSelectionMode(_QAbstractItemView.SelectionMode.ExtendedSelection)
        self.layer_tree.itemSelectionChanged.connect(self._on_layer_selection_changed)
        lyr_inner.addWidget(self.layer_tree)

        z_row = _QHBoxLayout()
        self.btn_bring_fwd = _QPushButton("Forward")
        self.btn_bring_fwd.clicked.connect(self._on_bring_forward)
        self.btn_send_bwd = _QPushButton("Backward")
        self.btn_send_bwd.clicked.connect(self._on_send_backward)
        self.btn_toggle_vis = _QPushButton("Vis")
        self.btn_toggle_vis.clicked.connect(self._on_toggle_layer_vis)
        self.btn_delete_layer = _QPushButton("Delete")
        self.btn_delete_layer.clicked.connect(self._on_delete_layer)
        for w in (self.btn_bring_fwd, self.btn_send_bwd, self.btn_toggle_vis, self.btn_delete_layer):
            z_row.addWidget(w)
        lyr_inner.addLayout(z_row)

        grp_row = _QHBoxLayout()
        self.btn_group = _QPushButton("Group")
        self.btn_group.clicked.connect(self._on_group_selected)
        self.btn_ungroup = _QPushButton("Ungroup")
        self.btn_ungroup.clicked.connect(self._on_ungroup_selected)
        self.spin_grid_step = _QDoubleSpinBox()
        self.spin_grid_step.setRange(1.0, 200.0)
        self.spin_grid_step.setValue(10.0)
        self.btn_snap_grid = _QPushButton("Snap Grid")
        self.btn_snap_grid.clicked.connect(self._on_snap_grid)
        for w in (self.btn_group, self.btn_ungroup, self.spin_grid_step, self.btn_snap_grid):
            grp_row.addWidget(w)
        lyr_inner.addLayout(grp_row)

        align_row = _QHBoxLayout()
        self.cb_align_mode = _QComboBox()
        self.cb_align_mode.addItems(list(ALIGN_MODES))
        self.btn_align = _QPushButton("Align")
        self.btn_align.clicked.connect(self._on_align_selected)
        align_row.addWidget(self.cb_align_mode)
        align_row.addWidget(self.btn_align)
        lyr_inner.addLayout(align_row)

        left_layout.addWidget(self.grp_layers)
        splitter.addWidget(left_panel)

        # Center: Live SVG Preview
        self.preview_scroll = _QScrollArea()
        self.preview_scroll.setWidgetResizable(True)
        if QT_AVAILABLE and _QSvgRenderer is not None and _QPixmap is not None and _QPainter is not None:
            self._svg_label = _QLabel()
            self._svg_label.setAlignment(_Qt.AlignmentFlag.AlignCenter)
            self.preview_scroll.setWidget(self._svg_label)
        elif QT_AVAILABLE and _QSvgWidget is not None:
            self._svg_widget = _QSvgWidget()
            self.preview_scroll.setWidget(self._svg_widget)
        else:
            self._preview_browser = _QTextBrowser()
            self.preview_scroll.setWidget(self._preview_browser)
        splitter.addWidget(self.preview_scroll)

        # Right: Property Inspector
        self.grp_inspector = _QGroupBox("Property Inspector")
        insp_form = _QFormLayout(self.grp_inspector)

        self.spin_x = _QDoubleSpinBox()
        self.spin_x.setRange(-2000.0, 4000.0)
        self.spin_y = _QDoubleSpinBox()
        self.spin_y.setRange(-2000.0, 4000.0)
        self.spin_w = _QDoubleSpinBox()
        self.spin_w.setRange(1.0, 4000.0)
        self.spin_w.setValue(80.0)
        self.spin_h = _QDoubleSpinBox()
        self.spin_h.setRange(1.0, 4000.0)
        self.spin_h.setValue(40.0)

        self.txt_label = _QLineEdit()
        self.txt_stroke = _QLineEdit("#1e293b")
        self.txt_fill = _QLineEdit("none")
        self.spin_stroke_width = _QDoubleSpinBox()
        self.spin_stroke_width.setRange(0.2, 40.0)
        self.spin_stroke_width.setValue(2.0)
        self.spin_font_size = _QDoubleSpinBox()
        self.spin_font_size.setRange(4.0, 96.0)
        self.spin_font_size.setValue(12.0)
        self.cb_font_weight = _QComboBox()
        self.cb_font_weight.addItems(["normal", "bold", "600", "700"])
        self.chk_pill_bg = _QCheckBox("Pill Background")

        self.btn_apply_props = _QPushButton("Apply Properties")
        self.btn_apply_props.clicked.connect(lambda _checked=False: self.apply_inspector_properties())

        insp_form.addRow("X (px):", self.spin_x)
        insp_form.addRow("Y (px):", self.spin_y)
        insp_form.addRow("Width (px):", self.spin_w)
        insp_form.addRow("Height (px):", self.spin_h)
        insp_form.addRow("Text / Label:", self.txt_label)
        insp_form.addRow("Stroke Color:", self.txt_stroke)
        insp_form.addRow("Fill Color:", self.txt_fill)
        insp_form.addRow("Stroke Width:", self.spin_stroke_width)
        insp_form.addRow("Font Size (pt):", self.spin_font_size)
        insp_form.addRow("Font Weight:", self.cb_font_weight)
        insp_form.addRow("", self.chk_pill_bg)
        insp_form.addRow("", self.btn_apply_props)
        splitter.addWidget(self.grp_inspector)

        splitter.setSizes([250, 520, 260])
        root.addWidget(splitter)

        # ---- Bottom Export & Manuscript Insertion Bar ----
        bottom_bar = _QHBoxLayout()
        self.lbl_status = _QLabel("Ready — 100% offline SVG Figure Annotator")
        self.btn_export_svg = _QPushButton("Export SVG")
        self.btn_export_svg.clicked.connect(self._on_export_svg_dialog)
        self.btn_export_png = _QPushButton("Export 600-DPI PNG")
        self.btn_export_png.clicked.connect(self._on_export_png_dialog)
        self.btn_export_pdf = _QPushButton("Export PDF")
        self.btn_export_pdf.clicked.connect(self._on_export_pdf_dialog)
        self.btn_insert_manuscript = _QPushButton("Insert into Manuscript")
        self.btn_insert_manuscript.clicked.connect(self._on_insert_manuscript)

        for w in (
            self.lbl_status,
            self.btn_export_svg,
            self.btn_export_png,
            self.btn_export_pdf,
            self.btn_insert_manuscript,
        ):
            bottom_bar.addWidget(w)
        root.addLayout(bottom_bar)

    # ------------------------------------------------------------------
    # Public Widget API
    # ------------------------------------------------------------------

    def load_base_svg(self, svg_source: str, *, is_path: Optional[bool] = None, name: str = "Base Figure") -> Dict[str, Any]:
        info = self.canvas.load_base_svg(svg_source, is_path=is_path, name=name)
        self.chk_base_visible.setChecked(self.canvas.base_visible)
        self.lbl_status.setText(f"Loaded base SVG: {info['name']} ({info['width_mm']:.1f} x {info['height_mm']:.1f} mm)")
        self.refresh_all()
        return info

    def load_svg(self, svg_source: str, *, is_path: Optional[bool] = None, name: str = "Base Figure") -> Dict[str, Any]:
        """Alias for ``load_base_svg`` used by ``SuiteTabsMixin.open_svg_figure_annotator``."""
        return self.load_base_svg(svg_source, is_path=is_path, name=name)

    def add_primitive(self, kind: str) -> AnnotationLayer:
        """Add a default primitive of ``kind`` to the canvas and refresh UI."""
        offset = (len(self.canvas.list_layers()) % 6) * 18.0
        if kind == "arrow":
            lyr = self.canvas.add_arrow(40.0 + offset, 40.0 + offset, 150.0 + offset, 90.0 + offset)
        elif kind == "bezier":
            lyr = self.canvas.add_bezier(
                [(30.0 + offset, 110.0), (95.0 + offset, 45.0), (170.0 + offset, 110.0)]
            )
        elif kind == "text":
            lyr = self.canvas.add_text(50.0 + offset, 50.0 + offset, "Figure Callout", pill_bg="#f8fafc")
        elif kind == "panel_badge":
            letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
            lbl = letters[self._badge_counter % len(letters)]
            self._badge_counter += 1
            lyr = self.canvas.add_panel_badge(lbl, 12.0 + offset, 12.0)
        elif kind == "rect":
            lyr = self.canvas.add_rect(50.0 + offset, 50.0 + offset, 110.0, 65.0, dasharray="5,3")
        elif kind == "ellipse":
            lyr = self.canvas.add_ellipse(70.0 + offset, 60.0 + offset, 90.0, 60.0)
        elif kind == "scale_bar":
            lyr = self.canvas.add_scale_bar(30.0 + offset, max(24.0, self.canvas.height_px - 42.0), 80.0, label="100 µm")
        elif kind == "stencil":
            st_key = self.cb_stencil.currentText() or "dna_helix"
            lyr = self.canvas.add_stencil(st_key, 60.0 + offset, 55.0 + offset, 64.0, 64.0)
        else:
            raise ValueError(f"Unsupported primitive {kind!r}")
        self.lbl_status.setText(f"Added {lyr.kind}: {lyr.name}")
        self.refresh_all(select_layer_id=lyr.layer_id)
        return lyr

    def selected_layer_ids(self) -> List[str]:
        ids: List[str] = []
        for item in self.layer_tree.selectedItems():
            lid = item.data(0, _Qt.ItemDataRole.UserRole)
            if lid and lid != "__base__":
                ids.append(str(lid))
        return ids

    def apply_inspector_properties(self) -> Optional[AnnotationLayer]:
        ids = self.selected_layer_ids()
        if not ids:
            return None
        lid = ids[0]
        lyr = self.canvas.get_layer(lid)
        if lyr is None or lyr.locked:
            return None
        dx = float(self.spin_x.value()) - lyr.x
        dy = float(self.spin_y.value()) - lyr.y
        if abs(dx) > 1e-6 or abs(dy) > 1e-6:
            self.canvas.move_layer(lid, dx, dy)
        nw = float(self.spin_w.value())
        nh = float(self.spin_h.value())
        if abs(nw - lyr.width) > 1e-6 or abs(nh - lyr.height) > 1e-6:
            self.canvas.resize_layer(lid, nw, nh)
        updates: Dict[str, Any] = {
            "text": self.txt_label.text(),
            "stroke": self.txt_stroke.text() or lyr.stroke,
            "fill": self.txt_fill.text() or lyr.fill,
            "stroke_width": float(self.spin_stroke_width.value()),
            "font_size": float(self.spin_font_size.value()),
            "font_weight": self.cb_font_weight.currentText() or "normal",
            "pill_bg": "#f8fafc" if self.chk_pill_bg.isChecked() else None,
        }
        updated = self.canvas.edit_layer(lid, **updates)
        self.refresh_all(select_layer_id=lid)
        return updated

    def export_svg_to_file(self, output_path: str) -> str:
        svg_str = self.canvas.export_svg(output_path=output_path)
        self.last_svg = svg_str
        self.lbl_status.setText(f"Exported SVG: {os.path.basename(output_path)}")
        self.figure_exported.emit(os.path.abspath(output_path))
        return os.path.abspath(output_path)

    def export_png_to_file(self, output_path: str, dpi: int = 600) -> str:
        saved = self.canvas.export_png_600dpi(output_path, dpi=dpi)
        self.lbl_status.setText(f"Exported {dpi}-DPI PNG: {os.path.basename(saved)}")
        self.figure_exported.emit(saved)
        return saved

    def insert_into_manuscript(self, output_path: Optional[str] = None) -> str:
        """
        Export the annotated SVG to ``output_path`` (or a deterministic temp SVG file
        when omitted) and emit ``figure_exported(path)`` for manuscript insertion.
        """
        if isinstance(output_path, str) and output_path.strip():
            target_path = os.path.abspath(output_path)
        else:
            out_dir = os.path.join(tempfile.gettempdir(), "mw_annotated_figures")
            os.makedirs(out_dir, exist_ok=True)
            target_path = os.path.join(out_dir, f"annotated_figure_{os.getpid()}_{id(self)}.svg")
        svg_str = self.canvas.export_svg(output_path=target_path)
        self.last_svg = svg_str
        self.lbl_status.setText(f"Figure ready for manuscript insertion: {os.path.basename(target_path)}")
        self.figure_exported.emit(target_path)
        return target_path

    def _on_insert_manuscript(self, _checked: bool = False) -> None:
        self.insert_into_manuscript()

    def refresh_all(self, select_layer_id: Optional[str] = None) -> None:
        self._refresh_layer_tree(select_layer_id=select_layer_id)
        self._refresh_preview()

    def _refresh_layer_tree(self, select_layer_id: Optional[str] = None) -> None:
        if hasattr(self.layer_tree, "blockSignals"):
            self.layer_tree.blockSignals(True)
        try:
            self.layer_tree.clear()
            target_item = None
            for lyr in reversed(self.canvas.list_layers()):
                vis_mark = "On" if lyr.visible else "Off"
                it = _QTreeWidgetItem([lyr.name, lyr.kind, vis_mark, str(lyr.z_index)])
                it.setData(0, _Qt.ItemDataRole.UserRole, lyr.layer_id)
                self.layer_tree.addTopLevelItem(it)
                if select_layer_id and lyr.layer_id == select_layer_id:
                    target_item = it

            if self.canvas.has_base_svg:
                base_vis = "On" if self.canvas.base_visible else "Off"
                base_it = _QTreeWidgetItem([self.canvas.base_name, "base_svg", base_vis, "base"])
                base_it.setData(0, _Qt.ItemDataRole.UserRole, "__base__")
                self.layer_tree.addTopLevelItem(base_it)

            if target_item is not None:
                self.layer_tree.setCurrentItem(target_item)
                self._populate_inspector_from_layer(self.canvas.get_layer(select_layer_id or ""))
        finally:
            if hasattr(self.layer_tree, "blockSignals"):
                self.layer_tree.blockSignals(False)

    def _refresh_preview(self) -> None:
        try:
            self.last_svg = self.canvas.export_svg()
        except Exception as exc:
            log_suppressed(_logger, "Live SVG preview generation failed", exc)
            return

        if not QT_AVAILABLE:
            if self._preview_browser is not None:
                self._preview_browser.setHtml(self.last_svg)
            return

        svg_bytes = self.last_svg.encode("utf-8")
        if self._svg_label is not None and _QSvgRenderer is not None and _QPixmap is not None and _QPainter is not None:
            try:
                renderer = _QSvgRenderer(_QByteArray(svg_bytes))
                if renderer.isValid():
                    w = max(240, int(round(self.canvas.width_px)))
                    h = max(160, int(round(self.canvas.height_px)))
                    pm = _QPixmap(w, h)
                    pm.fill(_QColor("#ffffff"))
                    painter = _QPainter(pm)
                    try:
                        renderer.render(painter)
                    finally:
                        painter.end()
                    self._svg_label.setPixmap(pm)
                    return
            except Exception as exc:
                log_suppressed(_logger, "QSvgRenderer live preview failed", exc)

        if self._svg_widget is not None:
            try:
                self._svg_widget.load(_QByteArray(svg_bytes))
                return
            except Exception as exc:
                log_suppressed(_logger, "QSvgWidget live preview failed", exc)

        if self._preview_browser is not None:
            self._preview_browser.setHtml(
                f"<div style='padding:12px;font-family:sans-serif;'>"
                f"<h4>SVG Figure Canvas ({self.canvas.width_mm:.1f} x {self.canvas.height_mm:.1f} mm)</h4>"
                f"<p>{len(self.canvas.list_layers())} annotation layer(s), {len(self.last_svg):,} bytes valid XML.</p>"
                f"</div>"
            )

    def _populate_inspector_from_layer(self, lyr: Optional[AnnotationLayer]) -> None:
        if lyr is None:
            return
        self.spin_x.setValue(lyr.x)
        self.spin_y.setValue(lyr.y)
        self.spin_w.setValue(lyr.width)
        self.spin_h.setValue(lyr.height)
        self.txt_label.setText(lyr.text)
        self.txt_stroke.setText(lyr.stroke)
        self.txt_fill.setText(lyr.fill)
        self.spin_stroke_width.setValue(lyr.stroke_width)
        self.spin_font_size.setValue(lyr.font_size)
        self.cb_font_weight.setCurrentText(lyr.font_weight)
        self.chk_pill_bg.setChecked(bool(lyr.pill_bg))

    # ------------------------------------------------------------------
    # Internal Slot Handlers
    # ------------------------------------------------------------------

    def _on_preset_changed(self, preset: str) -> None:
        if preset in JOURNAL_CANVAS_PRESETS:
            self.canvas.apply_canvas_preset(preset)
            self.refresh_all()

    def _on_browse_base_svg(self, _checked: bool = False) -> None:
        path, _ = _QFileDialog.getOpenFileName(self, "Load Base SVG Figure", "", "SVG Files (*.svg)")
        if path:
            try:
                self.load_base_svg(path, is_path=True)
            except Exception as exc:
                log_suppressed(_logger, f"Failed loading base SVG {path!r}", exc)
                _QMessageBox.warning(self, "Load SVG Error", f"Could not load SVG:\n{exc}")

    def _on_toggle_base_visible(self, checked: bool) -> None:
        self.canvas.set_base_visible(checked)
        self.refresh_all()

    def _on_layer_selection_changed(self) -> None:
        ids = self.selected_layer_ids()
        if ids:
            self._populate_inspector_from_layer(self.canvas.get_layer(ids[0]))

    def _on_bring_forward(self, _checked: bool = False) -> None:
        ids = self.selected_layer_ids()
        if ids:
            self.canvas.bring_forward(ids[0])
            self.refresh_all(select_layer_id=ids[0])

    def _on_send_backward(self, _checked: bool = False) -> None:
        ids = self.selected_layer_ids()
        if ids:
            self.canvas.send_backward(ids[0])
            self.refresh_all(select_layer_id=ids[0])

    def _on_toggle_layer_vis(self, _checked: bool = False) -> None:
        ids = self.selected_layer_ids()
        if ids:
            self.canvas.toggle_visibility(ids[0])
            self.refresh_all(select_layer_id=ids[0])

    def _on_delete_layer(self, _checked: bool = False) -> None:
        for lid in self.selected_layer_ids():
            self.canvas.delete_layer(lid)
        self.refresh_all()

    def _on_group_selected(self, _checked: bool = False) -> None:
        ids = self.selected_layer_ids()
        if len(ids) >= 2:
            grp = self.canvas.group_layers(ids)
            self.refresh_all(select_layer_id=grp.layer_id)

    def _on_ungroup_selected(self, _checked: bool = False) -> None:
        ids = self.selected_layer_ids()
        if ids:
            lyr = self.canvas.get_layer(ids[0])
            if lyr is not None and lyr.kind == "group":
                self.canvas.ungroup_layer(lyr.layer_id)
                self.refresh_all()

    def _on_snap_grid(self, _checked: bool = False) -> None:
        step = max(1.0, float(self.spin_grid_step.value()))
        ids = self.selected_layer_ids() or None
        self.canvas.snap_to_grid(step_px=step, layer_ids=ids)
        self.refresh_all()

    def _on_align_selected(self, _checked: bool = False) -> None:
        mode = self.cb_align_mode.currentText() or "left"
        ids = self.selected_layer_ids()
        self.canvas.align_layers(mode, layer_ids=ids if len(ids) >= 2 else None)
        self.refresh_all()

    def _on_export_svg_dialog(self, _checked: bool = False) -> None:
        path, _ = _QFileDialog.getSaveFileName(self, "Export Annotated SVG", "figure_annotated.svg", "SVG Files (*.svg)")
        if path:
            self.export_svg_to_file(path)

    def _on_export_png_dialog(self, _checked: bool = False) -> None:
        path, _ = _QFileDialog.getSaveFileName(self, "Export 600-DPI PNG", "figure_annotated_600dpi.png", "PNG Files (*.png)")
        if path:
            self.export_png_to_file(path, dpi=600)

    def _on_export_pdf_dialog(self, _checked: bool = False) -> None:
        path, _ = _QFileDialog.getSaveFileName(self, "Export Vector PDF", "figure_annotated.pdf", "PDF Files (*.pdf)")
        if path:
            ok = self.canvas.export_pdf(path)
            self.lbl_status.setText(
                f"Exported PDF: {os.path.basename(path)}"
                if ok
                else "PDF export unavailable (install rsvg-convert, cairosvg, or inkscape)"
            )

    def _on_open_inkscape(self, _checked: bool = False) -> None:
        ink = detect_inkscape()
        if not ink:
            _QMessageBox.information(self, "Inkscape Not Found", "Install local Inkscape to enable SVG handoff.")
            return
        try:
            fd, tmp_svg = tempfile.mkstemp(prefix="mw_annotator_", suffix=".svg")
            os.close(fd)
            self.canvas.export_svg(output_path=tmp_svg)
            cmd = build_inkscape_handoff_cmd(tmp_svg, inkscape_bin=ink)
            subprocess.Popen(cmd)
            self.lbl_status.setText(f"Opened in Inkscape: {os.path.basename(tmp_svg)}")
        except Exception as exc:
            log_suppressed(_logger, "Inkscape handoff launch failed", exc)
            _QMessageBox.warning(self, "Inkscape Handoff Error", str(exc))

    def apply_theme(self, theme_name: Any = "light", *, dark: Optional[bool] = None, mode: Optional[str] = None) -> None:
        """Apply Light, Dark, or Book Sepia design tokens across every control."""
        if mode is not None:
            resolved = normalize_theme_mode(mode=mode, dark=bool(dark))
        elif isinstance(theme_name, bool):
            resolved = normalize_theme_mode(mode=None, dark=theme_name)
        else:
            resolved = normalize_theme_mode(mode=str(theme_name or "light"), dark=bool(dark))

        self._theme_mode = resolved
        t = get_theme_tokens(dark=(resolved == "dark"), mode=resolved)

        self.setStyleSheet(
            f"SvgAnnotatorWidget, QWidget {{ background-color: {t['bg']}; color: {t['text']}; }}"
        )
        group_css = (
            f"QGroupBox {{ background-color: {t['surface']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; margin-top: 8px; padding: 6px; font-weight: bold; }}"
        )
        self.grp_layers.setStyleSheet(group_css)
        self.grp_inspector.setStyleSheet(group_css)

        input_css = (
            f"background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; padding: 3px 6px;"
        )
        for inp in (
            self.cb_canvas_preset,
            self.cb_stencil,
            self.cb_align_mode,
            self.cb_font_weight,
            self.spin_grid_step,
            self.spin_x,
            self.spin_y,
            self.spin_w,
            self.spin_h,
            self.spin_stroke_width,
            self.spin_font_size,
            self.txt_label,
            self.txt_stroke,
            self.txt_fill,
        ):
            inp.setStyleSheet(input_css)

        self.layer_tree.setStyleSheet(
            f"QTreeWidget {{ background-color: {t['editor_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; "
            f"selection-background-color: {t['selection_bg']}; selection-color: {t['selection_text']}; }}"
            f"QHeaderView::section {{ background-color: {t['surface_alt']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; padding: 4px; font-weight: bold; }}"
        )
        self.preview_scroll.setStyleSheet(
            f"background-color: {t['editor_bg']}; border: 1px solid {t['border']}; border-radius: 4px;"
        )
        self.lbl_status.setStyleSheet(
            f"background-color: {t['surface']}; color: {t['text_muted']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; padding: 4px 8px;"
        )

        primary_btn = (
            f"QPushButton {{ background-color: {t['accent']}; color: #ffffff; font-weight: bold; "
            f"border: 1px solid {t['accent']}; border-radius: 4px; padding: 5px 10px; }}"
            f"QPushButton:hover {{ background-color: {t['accent_hover']}; }}"
        )
        secondary_btn = (
            f"QPushButton {{ background-color: {t['surface_alt']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; padding: 4px 8px; }}"
            f"QPushButton:hover {{ background-color: {t['hover_bg']}; }}"
        )
        self.btn_insert_manuscript.setStyleSheet(primary_btn)
        self.btn_export_svg.setStyleSheet(primary_btn)
        for btn in (
            self.btn_load_base,
            self.btn_inkscape,
            self.btn_add_arrow,
            self.btn_add_bezier,
            self.btn_add_text,
            self.btn_add_badge,
            self.btn_add_rect,
            self.btn_add_ellipse,
            self.btn_add_scale,
            self.btn_add_stencil,
            self.btn_bring_fwd,
            self.btn_send_bwd,
            self.btn_toggle_vis,
            self.btn_delete_layer,
            self.btn_group,
            self.btn_ungroup,
            self.btn_snap_grid,
            self.btn_align,
            self.btn_apply_props,
            self.btn_export_png,
            self.btn_export_pdf,
        ):
            btn.setStyleSheet(secondary_btn)

    def shutdown(self) -> None:
        """Clean teardown hook compatible with ``tests.qt_test_helpers.cleanup_widget``."""
        self.last_svg = ""


__all__ = [
    "SVG_NS",
    "XLINK_NS",
    "PX_PER_MM",
    "JOURNAL_CANVAS_PRESETS",
    "SUPPORTED_PRIMITIVES",
    "ALIGN_MODES",
    "SCIENTIFIC_STENCILS",
    "mm_to_px",
    "px_to_mm",
    "list_scientific_stencils",
    "render_stencil_svg_elements",
    "detect_inkscape",
    "build_inkscape_handoff_cmd",
    "AnnotationLayer",
    "SvgAnnotationCanvas",
    "SvgAnnotatorWidget",
]
