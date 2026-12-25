"""
Multi-Writer — ChromaPlot & Bookwright: Multi-Scale Vector & Print Medium Presets
==============================================================================
Module:       multi_writer.data_studio.vector_scale_presets
Layer:        Data Studio — ChromaPlot / Bookwright / PodiumStage
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (dataclasses, math, os, re, struct, typing,
              xml.etree.ElementTree); multi_writer.core.logging_utils

Purpose:
    Enforces multi-scale print and presentation graphics fidelity across all 7
    physical media spanning from 85 x 55 mm business cards up to 841 x 1,189 mm
    ISO A0 conference posters:
      - Zoom-in fidelity (400%–3,200%): pure vector SVG with
        `preserveAspectRatio="xMidYMid meet"`, `shape-rendering="geometricPrecision"`,
        Type-42 TrueType PDF (`pdf.fonttype=42`), and 600-DPI lossless PNG fallbacks.
      - Zoom-out optical legibility: enforced physical dimensions, optional
        3 mm print bleed boxes with crop-guide metadata, minimum body/title
        font-size and stroke-width optical floor auditing, and pure-stdlib
        external bitmap effective-DPI preflight (PNG/JPEG/GIF/BMP).

Security & Rootless Invariants:
    - Strictly offline, rootless, pure-stdlib: zero GUI toolkit imports, zero
      dynamic code evaluation, and explicit error logging via `log_suppressed`.
    - Hard `50 MiB` SVG payload limit (`_MAX_SVG_BYTES`) and fail-closed
      rejection of XML `<!DOCTYPE>` / `<!ENTITY>` XXE declarations before parse.
    - All numeric inputs reject booleans, NaN, Inf, and non-positive values.

Key Exports:
    - `PhysicalMediumPreset`, `PHYSICAL_MEDIUM_PRESETS`, `MEDIUM_PRESET_ALIASES`
    - `SvgOpticalViolation`, `SvgOpticalAuditReport`, `EffectiveDpiReport`
    - `get_medium_preset`, `list_medium_presets`, `scale_svg_for_medium`
    - `audit_svg_optical_legibility`, `read_image_dimensions`,
      `check_effective_raster_dpi`, `apply_medium_preset_rcparams`
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import os
import re
import struct
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import xml.etree.ElementTree as ET

from ..core.logging_utils import get_logger, log_suppressed

_logger = get_logger("data_studio.vector_scale_presets")

_SVG_NS = "http://www.w3.org/2000/svg"
_XLINK_NS = "http://www.w3.org/1999/xlink"
_MAX_SVG_BYTES = 50 * 1024 * 1024
_MAX_RASTER_AXIS_PX = 100_000
_MAX_RASTER_TOTAL_PIXELS = 1_000_000_000
_MM_PER_INCH = 25.4
_PT_PER_INCH = 72.0
_CSS_PX_PER_INCH = 96.0
_PT_PER_MM = _PT_PER_INCH / _MM_PER_INCH  # 2.834645669291339
_MM_PER_PT = _MM_PER_INCH / _PT_PER_INCH

_DANGEROUS_SVG_TAGS = frozenset({
    "script", "foreignobject", "iframe", "object", "embed", "applet",
    "handler", "listener", "set", "animate", "animatecolor",
    "animatetransform", "animatemotion", "discard",
    "img", "source", "video", "audio", "track", "link", "meta", "base",
    "form", "input", "button", "textarea", "select", "frame", "frameset", "picture",
    "body", "html", "head", "table", "thead", "tbody", "tfoot", "tr", "td", "th",
})
_SVG_BLOCKED_ATTRS = frozenset({
    "srcset", "poster", "ping", "codebase", "archive",
    "longdesc", "usemap", "dynsrc", "lowsrc",
    "base", "manifest", "profile", "background",
})
_CSS_HEX_ESCAPE_RE = re.compile(r"\\([0-9a-fA-F]{1,6})[ \t\r\n\f]?")
_CSS_CHAR_ESCAPE_RE = re.compile(r"\\([^\r\n\f0-9a-fA-F])")
_CSS_COMMENT_RE = re.compile(r"/\*[\s\S]*?\*/")
_DANGEROUS_CSS_STYLE_RE = re.compile(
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
_SAFE_RASTER_DATA_URI_RE = re.compile(
    r"^data:image/(?:png|jpeg|jpg|gif|webp);base64,[A-Za-z0-9+/=\s]+$",
    re.IGNORECASE,
)

_XXE_RE = re.compile(r"<!\s*(?:ENTITY|DOCTYPE)\b", re.IGNORECASE)
_XXE_BYTES_RE = re.compile(rb"<!\s*(?:ENTITY|DOCTYPE)\b", re.IGNORECASE)
_MAX_VIEWBOX_COORD = 1e9
_CSS_LENGTH_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-zA-Z%]*)\s*$"
)
_CSS_FONT_SHORTHAND_SIZE_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])(\d+(?:\.\d+)?|\.\d+)\s*(pt|px|mm|cm|in|pc|em|rem|%)(?:\s*/\s*[0-9.a-zA-Z%]+)?(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_TRANSFORM_OP_RE = re.compile(r"([a-zA-Z]+)\s*\(([^)]*)\)")
_CSS_RULE_RE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_STROKED_SHAPE_TAGS = frozenset({
    "path", "line", "polyline", "polygon", "rect", "circle", "ellipse", "use",
})
_TITLE_HINT_RE = re.compile(r"\b(?:title|headline|suptitle|heading|banner)\b", re.IGNORECASE)


def _require_pos_finite(value: Any, name: str) -> float:
    """Validate that ``value`` is a finite strictly positive float (rejecting bool/NaN/Inf)."""
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{name} must be a positive finite number, got {value!r}")
    try:
        fv = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be a positive finite number, got {value!r}") from exc
    if not math.isfinite(fv) or fv <= 0.0:
        raise ValueError(f"{name} must be > 0 and finite, got {value!r}")
    return fv


def _local_tag(tag: str) -> str:
    """Return lowercase local XML element name stripped of Clark or colon namespace prefix."""
    if not isinstance(tag, str):
        return ""
    s = tag.rsplit("}", 1)[-1] if "}" in tag else tag
    return s.rsplit(":", 1)[-1].lower()


def _xml_ns_uri(tag: str) -> str:
    """Extract XML namespace URI from a Clark-notation tag ``{uri}local`` (or empty string if unnamespaced)."""
    if isinstance(tag, str) and tag.startswith("{"):
        end_b = tag.find("}")
        if end_b != -1:
            return tag[1:end_b].strip()
    return ""


@dataclass(frozen=True)
class PhysicalMediumPreset:
    """Physical geometry, bleed, typography, stroke, and raster DPI specification for a target medium."""

    medium_id: str
    display_name: str
    category: str
    width_mm: float
    height_mm: float
    bleed_mm: float
    min_body_font_pt: float
    min_title_font_pt: float
    min_stroke_pt: float
    raster_target_dpi: int
    min_effective_dpi: int
    viewing_distance_m: float = 0.35
    full_page_width_mm: Optional[float] = None
    full_page_height_mm: Optional[float] = None
    notes: str = ""

    @property
    def width_in(self) -> float:
        return self.width_mm / _MM_PER_INCH

    @property
    def height_in(self) -> float:
        return self.height_mm / _MM_PER_INCH

    @property
    def width_with_bleed_mm(self) -> float:
        return self.width_mm + 2.0 * self.bleed_mm

    @property
    def height_with_bleed_mm(self) -> float:
        return self.height_mm + 2.0 * self.bleed_mm

    @property
    def width_with_bleed_in(self) -> float:
        return self.width_with_bleed_mm / _MM_PER_INCH

    @property
    def height_with_bleed_in(self) -> float:
        return self.height_with_bleed_mm / _MM_PER_INCH

    @property
    def aspect_ratio(self) -> float:
        return self.width_mm / self.height_mm

    @property
    def recommended_data_linewidth_pt(self) -> float:
        return round(max(self.min_stroke_pt * 1.6, self.min_stroke_pt + 0.4), 2)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "medium_id": self.medium_id,
            "display_name": self.display_name,
            "category": self.category,
            "width_mm": self.width_mm,
            "height_mm": self.height_mm,
            "width_in": round(self.width_in, 4),
            "height_in": round(self.height_in, 4),
            "bleed_mm": self.bleed_mm,
            "width_with_bleed_mm": self.width_with_bleed_mm,
            "height_with_bleed_mm": self.height_with_bleed_mm,
            "full_page_width_mm": self.full_page_width_mm,
            "full_page_height_mm": self.full_page_height_mm,
            "min_body_font_pt": self.min_body_font_pt,
            "min_title_font_pt": self.min_title_font_pt,
            "min_stroke_pt": self.min_stroke_pt,
            "raster_target_dpi": self.raster_target_dpi,
            "min_effective_dpi": self.min_effective_dpi,
            "viewing_distance_m": self.viewing_distance_m,
            "notes": self.notes,
        }


PHYSICAL_MEDIUM_PRESETS: Dict[str, PhysicalMediumPreset] = {
    "business_card": PhysicalMediumPreset(
        medium_id="business_card",
        display_name="Business Card (ISO/IEC 7810 / EU 85 x 55 mm)",
        category="print_card",
        width_mm=85.0,
        height_mm=55.0,
        bleed_mm=3.0,
        min_body_font_pt=6.5,
        min_title_font_pt=8.5,
        min_stroke_pt=0.5,
        raster_target_dpi=600,
        min_effective_dpi=300,
        viewing_distance_m=0.30,
        notes="Hand-held offset/digital print with 3 mm full-bleed trim margin.",
    ),
    "journal_single_col": PhysicalMediumPreset(
        medium_id="journal_single_col",
        display_name="Journal Single Column (89 x 68 mm)",
        category="journal",
        width_mm=89.0,
        height_mm=68.0,
        bleed_mm=0.0,
        min_body_font_pt=7.0,
        min_title_font_pt=9.0,
        min_stroke_pt=0.5,
        raster_target_dpi=600,
        min_effective_dpi=300,
        viewing_distance_m=0.35,
        notes="Nature / Bioinformatics / AJHG single-column figure plate.",
    ),
    "journal_double_col": PhysicalMediumPreset(
        medium_id="journal_double_col",
        display_name="Journal Double Column (183 x 120 mm)",
        category="journal",
        width_mm=183.0,
        height_mm=120.0,
        bleed_mm=0.0,
        min_body_font_pt=7.5,
        min_title_font_pt=10.0,
        min_stroke_pt=0.6,
        raster_target_dpi=600,
        min_effective_dpi=300,
        viewing_distance_m=0.35,
        notes="Full two-column journal spread for multi-panel scientific composites.",
    ),
    "a4_thesis": PhysicalMediumPreset(
        medium_id="a4_thesis",
        display_name="A4 Thesis Printable Plate (160 x 110 mm on 210 x 297 mm)",
        category="thesis",
        width_mm=160.0,
        height_mm=110.0,
        bleed_mm=0.0,
        full_page_width_mm=210.0,
        full_page_height_mm=297.0,
        min_body_font_pt=8.0,
        min_title_font_pt=11.0,
        min_stroke_pt=0.75,
        raster_target_dpi=600,
        min_effective_dpi=300,
        viewing_distance_m=0.40,
        notes="ISO A4 dissertation text-block plate (25 mm margins on 210 x 297 mm page).",
    ),
    "slide_16x9": PhysicalMediumPreset(
        medium_id="slide_16x9",
        display_name="Widescreen 16:9 Presentation Slide (338.67 x 190.5 mm)",
        category="presentation",
        width_mm=338.67,
        height_mm=190.5,
        bleed_mm=0.0,
        min_body_font_pt=14.0,
        min_title_font_pt=24.0,
        min_stroke_pt=1.25,
        raster_target_dpi=300,
        min_effective_dpi=150,
        viewing_distance_m=2.50,
        notes="13.33 x 7.50 in widescreen PowerPoint / Beamer auditorium projection.",
    ),
    "iso_a1_poster": PhysicalMediumPreset(
        medium_id="iso_a1_poster",
        display_name="ISO A1 Conference Poster (594 x 841 mm)",
        category="poster",
        width_mm=594.0,
        height_mm=841.0,
        bleed_mm=3.0,
        min_body_font_pt=20.0,
        min_title_font_pt=56.0,
        min_stroke_pt=1.5,
        raster_target_dpi=300,
        min_effective_dpi=150,
        viewing_distance_m=1.20,
        notes="ISO A1 portrait conference poster with 3 mm bleed margin.",
    ),
    "iso_a0_poster": PhysicalMediumPreset(
        medium_id="iso_a0_poster",
        display_name="ISO A0 Conference Poster (841 x 1189 mm)",
        category="poster",
        width_mm=841.0,
        height_mm=1189.0,
        bleed_mm=3.0,
        min_body_font_pt=24.0,
        min_title_font_pt=72.0,
        min_stroke_pt=2.0,
        raster_target_dpi=300,
        min_effective_dpi=150,
        viewing_distance_m=1.50,
        notes="ISO A0 large-format conference poster legible at 1.5 m viewing distance with 3 mm bleed.",
    ),
}

MEDIUM_PRESET_ALIASES: Dict[str, str] = {
    "card": "business_card",
    "business-card": "business_card",
    "single_col": "journal_single_col",
    "journal_1col": "journal_single_col",
    "nature_single": "journal_single_col",
    "double_col": "journal_double_col",
    "journal_2col": "journal_double_col",
    "nature_double": "journal_double_col",
    "a4": "a4_thesis",
    "thesis": "a4_thesis",
    "a4_plate": "a4_thesis",
    "slide": "slide_16x9",
    "slides": "slide_16x9",
    "16x9": "slide_16x9",
    "beamer_16x9": "slide_16x9",
    "pptx_16x9": "slide_16x9",
    "a1": "iso_a1_poster",
    "a1_poster": "iso_a1_poster",
    "poster_a1": "iso_a1_poster",
    "a0": "iso_a0_poster",
    "a0_poster": "iso_a0_poster",
    "poster_a0": "iso_a0_poster",
}


def get_medium_preset(medium_id: str) -> PhysicalMediumPreset:
    """Resolve a canonical medium ID or common alias into its ``PhysicalMediumPreset``."""
    raw = str(medium_id or "").strip().lower().replace(" ", "_")
    canonical = MEDIUM_PRESET_ALIASES.get(raw, raw)
    preset = PHYSICAL_MEDIUM_PRESETS.get(canonical)
    if preset is None:
        valid = ", ".join(PHYSICAL_MEDIUM_PRESETS.keys())
        raise ValueError(f"Unknown physical medium preset {medium_id!r}. Valid presets: {valid}")
    return preset


def list_medium_presets() -> List[PhysicalMediumPreset]:
    """Return all 7 registered physical medium presets ordered from business card to ISO A0 poster."""
    return list(PHYSICAL_MEDIUM_PRESETS.values())


# ==============================================================================
# Audit & Preflight Report Dataclasses
# ==============================================================================

@dataclass
class SvgOpticalViolation:
    """Single optical legibility violation (undersized text or hairline stroke)."""

    kind: str  # "font_size" | "title_font_size" | "stroke_width"
    element_tag: str
    element_id: str
    observed_pt: float
    required_min_pt: float
    detail: str
    severity: str = "FAIL"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "element_tag": self.element_tag,
            "element_id": self.element_id,
            "observed_pt": round(self.observed_pt, 3),
            "required_min_pt": round(self.required_min_pt, 3),
            "detail": self.detail,
            "severity": self.severity,
        }


@dataclass
class SvgOpticalAuditReport:
    """Optical typography and stroke-width legibility report for an SVG on a target medium."""

    medium_id: str
    status: str  # "PASS" | "WARN" | "FAIL"
    passed: bool
    min_body_font_pt: float
    min_title_font_pt: float
    min_stroke_pt: float
    observed_min_font_pt: Optional[float]
    observed_max_font_pt: Optional[float]
    observed_min_stroke_pt: Optional[float]
    text_elements_checked: int
    stroked_elements_checked: int
    font_violations: List[SvgOpticalViolation] = field(default_factory=list)
    stroke_violations: List[SvgOpticalViolation] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def violations(self) -> List[SvgOpticalViolation]:
        return list(self.font_violations) + list(self.stroke_violations)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "medium_id": self.medium_id,
            "status": self.status,
            "passed": self.passed,
            "min_body_font_pt": self.min_body_font_pt,
            "min_title_font_pt": self.min_title_font_pt,
            "min_stroke_pt": self.min_stroke_pt,
            "observed_min_font_pt": (
                round(self.observed_min_font_pt, 3) if self.observed_min_font_pt is not None else None
            ),
            "observed_max_font_pt": (
                round(self.observed_max_font_pt, 3) if self.observed_max_font_pt is not None else None
            ),
            "observed_min_stroke_pt": (
                round(self.observed_min_stroke_pt, 3) if self.observed_min_stroke_pt is not None else None
            ),
            "text_elements_checked": self.text_elements_checked,
            "stroked_elements_checked": self.stroked_elements_checked,
            "font_violations": [v.to_dict() for v in self.font_violations],
            "stroke_violations": [v.to_dict() for v in self.stroke_violations],
            "warnings": list(self.warnings),
        }


@dataclass
class EffectiveDpiReport:
    """Effective physical resolution report for an external raster bitmap placed onto a target medium."""

    medium_id: str
    image_format: str
    width_px: int
    height_px: int
    placed_width_mm: float
    placed_height_mm: float
    effective_dpi_x: float
    effective_dpi_y: float
    effective_dpi: float
    min_effective_dpi: int
    target_dpi: int
    status: str  # "PASS" | "WARN" | "FAIL"
    passed: bool
    is_optimal: bool
    aspect_distortion_ratio: float
    message: str
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "medium_id": self.medium_id,
            "image_format": self.image_format,
            "width_px": self.width_px,
            "height_px": self.height_px,
            "placed_width_mm": round(self.placed_width_mm, 3),
            "placed_height_mm": round(self.placed_height_mm, 3),
            "effective_dpi_x": round(self.effective_dpi_x, 2),
            "effective_dpi_y": round(self.effective_dpi_y, 2),
            "effective_dpi": round(self.effective_dpi, 2),
            "min_effective_dpi": self.min_effective_dpi,
            "target_dpi": self.target_dpi,
            "status": self.status,
            "passed": self.passed,
            "is_optimal": self.is_optimal,
            "aspect_distortion_ratio": round(self.aspect_distortion_ratio, 4),
            "message": self.message,
            "warnings": list(self.warnings),
        }


# ==============================================================================
# SVG Parsing, Physical Scaling & Optical Legibility Auditing
# ==============================================================================

def _parse_css_length(raw: Optional[str]) -> Optional[Tuple[float, str]]:
    """Parse a CSS/SVG length token into ``(numeric_value, lowercase_unit)`` or ``None``."""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    m = _CSS_LENGTH_RE.match(s)
    if not m:
        return None
    try:
        val = float(m.group(1))
    except (ValueError, OverflowError):
        return None
    if not math.isfinite(val) or val < 0.0:
        return None
    return val, m.group(2).lower()


def _length_to_css_px(raw: Optional[str]) -> Optional[float]:
    """Convert an SVG root width/height attribute to CSS pixels (96 DPI), or None."""
    parsed = _parse_css_length(raw)
    if parsed is None:
        return None
    val, unit = parsed
    if val <= 0.0:
        return None
    if unit in ("", "px"):
        return val
    if unit == "pt":
        return val * (_CSS_PX_PER_INCH / _PT_PER_INCH)
    if unit == "pc":
        return val * 12.0 * (_CSS_PX_PER_INCH / _PT_PER_INCH)
    if unit == "in":
        return val * _CSS_PX_PER_INCH
    if unit == "mm":
        return val * (_CSS_PX_PER_INCH / _MM_PER_INCH)
    if unit == "cm":
        return val * 10.0 * (_CSS_PX_PER_INCH / _MM_PER_INCH)
    return None


def _length_to_mm_if_physical(raw: Optional[str]) -> Optional[float]:
    """Convert an explicit physical length (mm/cm/in/pt/pc) to mm; return None for px/unitless."""
    parsed = _parse_css_length(raw)
    if parsed is None:
        return None
    val, unit = parsed
    if val <= 0.0:
        return None
    if unit == "mm":
        return val
    if unit == "cm":
        return val * 10.0
    if unit == "in":
        return val * _MM_PER_INCH
    if unit == "pt":
        return val * _MM_PER_PT
    if unit == "pc":
        return val * 12.0 * _MM_PER_PT
    return None


def _parse_viewbox(raw: Optional[str]) -> Optional[Tuple[float, float, float, float]]:
    """Parse an SVG ``viewBox`` attribute into ``(min_x, min_y, width, height)``."""
    if not raw:
        return None
    parts = [p for p in re.split(r"[\s,]+", str(raw).strip()) if p]
    if len(parts) != 4:
        return None
    try:
        vals = [float(p) for p in parts]
    except (ValueError, OverflowError):
        return None
    if not all(math.isfinite(v) for v in vals):
        return None
    min_x, min_y, w, h = vals
    if w <= 0.0 or h <= 0.0:
        return None
    return (min_x, min_y, w, h)


def _strip_css_comments_linear(css: str) -> str:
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


def _normalize_css_for_security(css: str) -> str:
    """Strip CSS comments in O(N) time and decode CSS backslash/hex escapes to defeat obfuscation."""
    s = str(css or "")
    for _ in range(4):
        prev = s
        s = _strip_css_comments_linear(s)

        def _dec_hex(m: re.Match) -> str:
            cp = int(m.group(1), 16)
            if cp == 0 or cp > 0x10FFFF or (0xD800 <= cp <= 0xDFFF):
                return "\ufffd"
            return chr(cp)

        s = _CSS_HEX_ESCAPE_RE.sub(_dec_hex, s)
        s = _CSS_CHAR_ESCAPE_RE.sub(r"\1", s)
        s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s)
        if s == prev:
            break
    return s


def _sanitize_css_inline(style_val: str) -> str:
    """Sanitize inline CSS `style="..."` declarations."""
    norm = _normalize_css_for_security(style_val)
    if not norm.strip():
        return ""
    safe_decls = [
        d.strip()
        for d in norm.split(";")
        if d.strip() and not _DANGEROUS_CSS_STYLE_RE.search(d)
    ]
    joined = "; ".join(safe_decls)
    return "" if _DANGEROUS_CSS_STYLE_RE.search(joined) else joined


def _sanitize_css_stylesheet(css_text: str) -> str:
    """Sanitize an embedded `<style>` stylesheet block in O(N) time while keeping safe presentation rules."""
    norm = _normalize_css_for_security(css_text)
    if not norm.strip() or "{" not in norm or "}" not in norm:
        return ""
    norm = re.sub(r"@import\b[^;\n]*(?:;|$)", "", norm, flags=re.IGNORECASE)
    out_rules: List[str] = []
    pos = 0
    n = len(norm)
    while pos < n:
        open_b = norm.find("{", pos)
        if open_b == -1:
            break
        close_b = norm.find("}", open_b + 1)
        if close_b == -1:
            break
        inner_open = norm.rfind("{", open_b + 1, close_b)
        if inner_open != -1:
            sel_start = norm.rfind("{", pos, inner_open) + 1
            open_b = inner_open
        else:
            sel_start = pos
        sel_raw = norm[sel_start:open_b]
        if "@" in sel_raw:
            sel_raw = sel_raw.rsplit("@", 1)[-1]
        sel = sel_raw.strip()
        body = norm[open_b + 1 : close_b]
        pos = close_b + 1
        if not sel or _DANGEROUS_CSS_STYLE_RE.search(sel):
            continue
        safe_decls = _sanitize_css_inline(body)
        if safe_decls:
            out_rules.append(f"{sel} {{{safe_decls}}}")
    result = "\n".join(out_rules).strip()
    return "" if _DANGEROUS_CSS_STYLE_RE.search(result) else result


def _assert_no_svg_xxe(xml_bytes: bytes) -> None:
    """Reject <!DOCTYPE / <!ENTITY across raw, NUL-stripped, and UTF-8/16/32 encodings."""
    if not xml_bytes:
        return
    if _XXE_BYTES_RE.search(xml_bytes):
        raise ValueError("SVG input containing <!DOCTYPE> or <!ENTITY> declarations is rejected.")
    if b"\x00" in xml_bytes and _XXE_BYTES_RE.search(xml_bytes.replace(b"\x00", b"")):
        raise ValueError("SVG input containing <!DOCTYPE> or <!ENTITY> declarations is rejected.")
    for enc in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
        if _XXE_RE.search(xml_bytes.decode(enc, errors="replace")):
            raise ValueError("SVG input containing <!DOCTYPE> or <!ENTITY> declarations is rejected.")


def _sanitize_svg_tree(root: ET.Element) -> ET.Element:
    """
    Sanitize an SVG ElementTree in-place to eliminate active XSS vectors:
      - Removes dangerous executable/embedded/SMIL/event elements (``script``,
        ``foreignObject``, ``iframe``, ``object``, ``embed``, ``applet``, ``handler``,
        ``listener``, ``set``, ``animate``, ``animateColor``, ``animateTransform``,
        ``animateMotion``, ``discard``) regardless of XML namespace prefix.
      - Strips all ``on*`` event-handler attributes (case-insensitive).
      - Strips any ``href`` / ``xlink:href`` / ``src`` attribute whose stripped lowercase
        scheme is not ``#``, ``http://``, or ``https://``.
      - Sanitizes BOTH ``<style>`` element text AND inline ``style`` attributes after
        decoding CSS hex/backslash escapes and stripping ``/*...*/`` comments.
    """
    def _clean_elem(elem: ET.Element) -> None:
        # Remove foreign-namespace elements, dangerous child elements, and sanitize <style> elements
        for child in list(elem):
            if not isinstance(child.tag, str):
                elem.remove(child)
                continue
            child_ns = _xml_ns_uri(child.tag)
            if child_ns and child_ns != _SVG_NS:
                elem.remove(child)
                continue
            ctag = _local_tag(child.tag)
            if ctag in _DANGEROUS_SVG_TAGS:
                elem.remove(child)
            elif ctag == "style":
                raw_css = "".join(child.itertext())
                for sub in list(child):
                    child.remove(sub)
                clean_css = _sanitize_css_stylesheet(raw_css)
                if clean_css:
                    child.text = clean_css
                else:
                    elem.remove(child)
            else:
                _clean_elem(child)

        # Sanitize attributes on this element
        elem_tag = _local_tag(elem.tag)
        for attr_key in list(elem.attrib.keys()):
            attr_local = _local_tag(attr_key)
            if attr_local.startswith("on") or attr_local in _SVG_BLOCKED_ATTRS:
                del elem.attrib[attr_key]
                continue
            if attr_local in ("href", "src", "action", "formaction"):
                raw_val = elem.attrib.get(attr_key, "")
                # Collapse control chars/whitespace to neutralize obfuscated schemes like "java\tscript:"
                norm_val = re.sub(r"[\x00-\x20\x7f]+", "", str(raw_val)).lower()
                allowed = False
                if attr_local == "href":
                    if elem_tag == "a":
                        allowed = (
                            norm_val.startswith("#")
                            or norm_val.startswith("http://")
                            or norm_val.startswith("https://")
                        )
                    elif elem_tag in ("image", "feimage"):
                        allowed = norm_val.startswith("#") or bool(
                            _SAFE_RASTER_DATA_URI_RE.match(norm_val)
                        )
                    else:
                        # <use> and all other elements allow internal #fragment refs ONLY
                        allowed = norm_val.startswith("#")
                if not allowed:
                    del elem.attrib[attr_key]
                continue
            if attr_local == "style":
                style_val = str(elem.attrib.get(attr_key, ""))
                clean_style = _sanitize_css_inline(style_val)
                if clean_style:
                    elem.attrib[attr_key] = clean_style
                else:
                    del elem.attrib[attr_key]
                continue
            raw_attr_val = str(elem.attrib.get(attr_key, ""))
            if (
                attr_local in _SVG_PRESENTATION_URL_ATTRS
                or "(" in raw_attr_val
                or "\\" in raw_attr_val
                or "/*" in raw_attr_val
                or ":" in raw_attr_val
            ):
                norm_attr = _normalize_css_for_security(raw_attr_val)
                if attr_local in _SVG_PRESENTATION_URL_ATTRS:
                    if _DANGEROUS_CSS_STYLE_RE.search(norm_attr):
                        del elem.attrib[attr_key]
                        continue
                elif (
                    _SVG_ATTR_URL_FUNC_HINT_RE.search(norm_attr)
                    and _DANGEROUS_CSS_STYLE_RE.search(norm_attr)
                ):
                    del elem.attrib[attr_key]
                    continue

    _clean_elem(root)
    return root


def _parse_svg_root(svg_text: str) -> ET.Element:
    """Safely parse & XSS-sanitize SVG XML rejecting XXE/DTD payloads and verifying root ``<svg>``."""
    if not isinstance(svg_text, str) or not svg_text.strip():
        raise ValueError("svg_text must be a non-empty SVG XML string.")
    encoded = svg_text.encode("utf-8", errors="strict")
    if len(encoded) > _MAX_SVG_BYTES:
        raise ValueError(f"SVG payload exceeds maximum safety limit ({_MAX_SVG_BYTES} bytes).")
    _assert_no_svg_xxe(encoded)
    if _XXE_RE.search(svg_text):
        raise ValueError("SVG input containing <!DOCTYPE> or <!ENTITY> declarations is rejected.")

    ET.register_namespace("", _SVG_NS)
    ET.register_namespace("xlink", _XLINK_NS)
    ET.register_namespace("dc", "http://purl.org/dc/elements/1.1/")
    ET.register_namespace("cc", "http://creativecommons.org/ns#")
    ET.register_namespace("rdf", "http://www.w3.org/1999/02/22-rdf-syntax-ns#")

    try:
        root = ET.fromstring(encoded)
    except ET.ParseError as exc:
        raise ValueError(f"Malformed SVG XML: {exc}") from exc

    root_ns = _xml_ns_uri(root.tag)
    if _local_tag(root.tag) != "svg" or (root_ns and root_ns != _SVG_NS):
        raise ValueError(f"Expected root <svg> element in SVG namespace, got <{root.tag}>.")
    return _sanitize_svg_tree(root)


def _parse_inline_style(style_str: Optional[str]) -> Dict[str, str]:
    """Parse an SVG/CSS inline ``style="..."`` string into lowercase key/value pairs."""
    out: Dict[str, str] = {}
    if not style_str:
        return out
    for decl in str(style_str).split(";"):
        if ":" not in decl:
            continue
        k, v = decl.split(":", 1)
        key = k.strip().lower()
        val = re.sub(r"\s*!important\s*$", "", v.strip(), flags=re.IGNORECASE)
        if key:
            out[key] = val
    return out


def _extract_css_rules(root: ET.Element) -> List[Tuple[str, Dict[str, str]]]:
    """Extract simple tag/class/id CSS declarations from embedded ``<style>`` blocks in O(N) time."""
    rules: List[Tuple[str, Dict[str, str]]] = []
    for elem in root.iter():
        if _local_tag(elem.tag) != "style":
            continue
        css_text = _strip_css_comments_linear("".join(elem.itertext()))
        if "{" not in css_text or "}" not in css_text:
            continue
        pos = 0
        n = len(css_text)
        while pos < n:
            open_b = css_text.find("{", pos)
            if open_b == -1:
                break
            close_b = css_text.find("}", open_b + 1)
            if close_b == -1:
                break
            inner_open = css_text.rfind("{", open_b + 1, close_b)
            if inner_open != -1:
                sel_start = css_text.rfind("{", pos, inner_open) + 1
                open_b = inner_open
            else:
                sel_start = pos
            sel_group = css_text[sel_start:open_b]
            body = css_text[open_b + 1 : close_b]
            pos = close_b + 1
            selectors = [s.strip() for s in sel_group.split(",") if s.strip()]
            decls = _parse_inline_style(body)
            if not decls:
                continue
            for sel in selectors:
                rules.append((sel, decls))
    return rules


def _match_css_rules(elem: ET.Element, rules: Sequence[Tuple[str, Dict[str, str]]]) -> Dict[str, str]:
    """Match simple tag, ``.class``, ``tag.class``, and ``#id`` selectors against ``elem``."""
    if not rules:
        return {}
    tag = _local_tag(elem.tag)
    eid = str(elem.attrib.get("id", "")).strip()
    classes = set(str(elem.attrib.get("class", "")).split())
    matched: Dict[str, str] = {}
    for sel, decls in rules:
        if " " in sel or ">" in sel or "+" in sel or "~" in sel:
            # Handle simple descendant tail token defensively
            tail = re.split(r"[\s>+~]+", sel)[-1].strip()
        else:
            tail = sel
        if not tail:
            continue
        ok = False
        if tail == "*":
            ok = True
        elif tail.startswith("#"):
            ok = bool(eid and tail[1:] == eid)
        elif tail.startswith("."):
            ok = tail[1:] in classes
        elif "." in tail:
            t_part, c_part = tail.split(".", 1)
            ok = (t_part.lower() == tag) and (c_part in classes)
        else:
            ok = tail.lower() == tag
        if ok:
            matched.update(decls)
    return matched


def _transform_scale_factor(transform_str: Optional[str]) -> float:
    """Compute effective geometric scale factor from an SVG ``transform`` attribute."""
    if not transform_str:
        return 1.0
    factor = 1.0
    for m in _TRANSFORM_OP_RE.finditer(str(transform_str)):
        op = m.group(1).lower()
        nums_raw = [p for p in re.split(r"[\s,]+", m.group(2).strip()) if p]
        try:
            nums = [float(x) for x in nums_raw]
        except (ValueError, OverflowError):
            continue
        if not all(math.isfinite(x) for x in nums):
            continue
        if op == "scale" and nums:
            sx = abs(nums[0])
            sy = abs(nums[1]) if len(nums) >= 2 else sx
            # Use the smaller axis scale conservatively so anisotropic squashing
            # still catches shrunken text or hairline strokes below the floor.
            s = min(sx, sy) if (sx > 0.0 and sy > 0.0) else max(sx, sy)
            if s > 0.0:
                factor *= s
        elif op == "matrix" and len(nums) >= 4:
            # Extract X/Y column-vector Euclidean norms from the 2x2 linear submatrix [a c; b d].
            a, b, c, d = nums[0], nums[1], nums[2], nums[3]
            sx = math.hypot(a, b)
            sy = math.hypot(c, d)
            s = min(sx, sy) if (sx > 0.0 and sy > 0.0) else max(sx, sy)
            if s > 0.0:
                factor *= s
    return factor


def _extract_font_size_token(props: Dict[str, str]) -> Optional[str]:
    """Extract a CSS font-size length token from ``font-size`` or ``font`` shorthand."""
    fs = props.get("font-size")
    if fs:
        return fs
    shorthand = props.get("font")
    if shorthand:
        m = _CSS_FONT_SHORTHAND_SIZE_RE.search(shorthand)
        if m:
            return f"{m.group(1)}{m.group(2)}"
    return None


def _length_to_effective_pt(
    token: str,
    *,
    pt_per_uu: float,
    phys_scale_ratio: float,
    transform_scale: float,
    parent_font_pt: float = 12.0,
) -> Optional[float]:
    """Convert an SVG font-size or stroke-width token into physical rendered typographic points."""
    parsed = _parse_css_length(token)
    if parsed is None:
        return None
    val, unit = parsed
    if unit == "pt":
        return val * phys_scale_ratio * transform_scale
    if unit == "pc":
        return val * 12.0 * phys_scale_ratio * transform_scale
    if unit == "in":
        return val * _PT_PER_INCH * phys_scale_ratio * transform_scale
    if unit == "mm":
        return val * _PT_PER_MM * phys_scale_ratio * transform_scale
    if unit == "cm":
        return val * 10.0 * _PT_PER_MM * phys_scale_ratio * transform_scale
    if unit in ("em", "rem"):
        return val * parent_font_pt * transform_scale
    if unit == "%":
        return (val / 100.0) * parent_font_pt * transform_scale
    # Unitless SVG user units or 'px' (including Matplotlib's pt-scaled user-space 'px')
    return val * pt_per_uu * transform_scale


def scale_svg_for_medium(
    svg_text: str,
    medium_id: str,
    include_bleed: bool = False,
) -> str:
    """
    Normalize an SVG document to exact physical dimensions for ``medium_id``.

    Enforces:
      - Exact physical ``width="<W>mm"`` and ``height="<H>mm"`` on root ``<svg>``.
      - Preserved (or derived) ``viewBox`` with lossless vector coordinates.
      - ``preserveAspectRatio="xMidYMid meet"`` and ``shape-rendering="geometricPrecision"``.
      - Optional full-bleed expansion (+``bleed_mm`` on each side) with non-intrusive
        trim/bleed crop-guide metadata group (``data-role="print-guide"``).
    """
    preset = get_medium_preset(medium_id)
    root = _parse_svg_root(svg_text)

    # Remove any prior Multi-Writer bleed/crop overlay so repeated calls are idempotent
    ns_prefix = f"{{{_SVG_NS}}}" if root.tag.startswith("{") else ""
    for child in list(root):
        if child.attrib.get("id") == "mw-bleed-crop-guides":
            root.remove(child)

    # Resolve or derive base viewBox (undoing any prior bleed expansion if re-scaling)
    raw_vb_attr = root.attrib.get("viewBox")
    vb = _parse_viewbox(raw_vb_attr)
    if raw_vb_attr is not None and str(raw_vb_attr).strip() and vb is None:
        raise ValueError(
            f"Invalid or overflowing SVG viewBox attribute {raw_vb_attr!r}: "
            "values must be finite with strictly positive width and height."
        )
    if vb is None:
        raw_w = root.attrib.get("width")
        raw_h = root.attrib.get("height")
        w_px = _length_to_css_px(raw_w)
        h_px = _length_to_css_px(raw_h)
        for dim_name, raw_dim, px_val in (("width", raw_w, w_px), ("height", raw_h, h_px)):
            if px_val is not None and (not math.isfinite(px_val) or px_val <= 0.0 or px_val > _MAX_VIEWBOX_COORD):
                raise ValueError(
                    f"SVG {dim_name}={raw_dim!r} overflows safe viewBox bounds (<= {_MAX_VIEWBOX_COORD:g})."
                )
            if raw_dim is not None and str(raw_dim).strip() and px_val is None:
                # Reject explicit inf/nan/overflowing numeric lengths instead of silently swallowing
                if re.search(r"(?:inf|nan|e[+-]?\d{2,})", str(raw_dim), re.IGNORECASE):
                    raise ValueError(f"SVG {dim_name}={raw_dim!r} is non-finite or out of safe bounds.")
        if w_px is None or h_px is None:
            w_px = preset.width_mm * (_CSS_PX_PER_INCH / _MM_PER_INCH)
            h_px = preset.height_mm * (_CSS_PX_PER_INCH / _MM_PER_INCH)
        if not (math.isfinite(w_px) and math.isfinite(h_px) and 0.0 < w_px <= _MAX_VIEWBOX_COORD and 0.0 < h_px <= _MAX_VIEWBOX_COORD):
            raise ValueError(f"Computed SVG pixel dimensions ({w_px!r}, {h_px!r}) exceed safe bounds.")
        vb = (0.0, 0.0, w_px, h_px)

    # If the SVG was previously expanded with bleed by scale_svg_for_medium, restore trim viewBox first
    prev_bleed_raw = root.attrib.get("data-bleed-mm")
    prev_trim_w_raw = root.attrib.get("data-trim-width-mm")
    prev_trim_h_raw = root.attrib.get("data-trim-height-mm")
    if prev_bleed_raw and prev_trim_w_raw and prev_trim_h_raw:
        try:
            pb = float(prev_bleed_raw)
            ptw = float(prev_trim_w_raw)
            pth = float(prev_trim_h_raw)
            if math.isfinite(pb) and pb > 0.0 and ptw > 0.0 and pth > 0.0:
                minx, miny, vbw, vbh = vb
                trim_vbw = vbw * (ptw / (ptw + 2.0 * pb))
                trim_vbh = vbh * (pth / (pth + 2.0 * pb))
                vb = (
                    minx + 0.5 * (vbw - trim_vbw),
                    miny + 0.5 * (vbh - trim_vbh),
                    trim_vbw,
                    trim_vbh,
                )
        except (ValueError, OverflowError) as exc:
            log_suppressed(_logger, "Ignoring non-numeric prior bleed metadata on SVG", exc)

    minx, miny, vbw, vbh = vb
    if (
        not all(math.isfinite(v) for v in (minx, miny, vbw, vbh))
        or vbw <= 0.0
        or vbh <= 0.0
        or vbw > _MAX_VIEWBOX_COORD
        or vbh > _MAX_VIEWBOX_COORD
        or abs(minx) > _MAX_VIEWBOX_COORD
        or abs(miny) > _MAX_VIEWBOX_COORD
    ):
        raise ValueError(
            f"SVG viewBox ({minx!r}, {miny!r}, {vbw!r}, {vbh!r}) must be finite, positive, and <= {_MAX_VIEWBOX_COORD:g}."
        )
    bleed_applied = preset.bleed_mm if (include_bleed and preset.bleed_mm > 0.0) else 0.0
    target_w_mm = preset.width_mm + 2.0 * bleed_applied
    target_h_mm = preset.height_mm + 2.0 * bleed_applied

    if bleed_applied > 0.0:
        # Convert physical bleed (mm) into SVG user units proportionally along X and Y
        # so existing trim artwork remains centered at its exact physical scale.
        bleed_vb_x = vbw * (bleed_applied / preset.width_mm)
        bleed_vb_y = vbh * (bleed_applied / preset.height_mm)
        out_minx = minx - bleed_vb_x
        out_miny = miny - bleed_vb_y
        out_vbw = vbw + 2.0 * bleed_vb_x
        out_vbh = vbh + 2.0 * bleed_vb_y
    else:
        out_minx, out_miny, out_vbw, out_vbh = minx, miny, vbw, vbh

    if (
        not all(math.isfinite(v) for v in (out_minx, out_miny, out_vbw, out_vbh))
        or out_vbw <= 0.0
        or out_vbh <= 0.0
        or out_vbw > _MAX_VIEWBOX_COORD
        or out_vbh > _MAX_VIEWBOX_COORD
        or abs(out_minx) > _MAX_VIEWBOX_COORD
        or abs(out_miny) > _MAX_VIEWBOX_COORD
    ):
        raise ValueError(
            f"Scaled SVG viewBox ({out_minx!r}, {out_miny!r}, {out_vbw!r}, {out_vbh!r}) overflows safe bounds."
        )

    root.attrib["width"] = f"{target_w_mm:.2f}mm"
    root.attrib["height"] = f"{target_h_mm:.2f}mm"
    root.attrib["viewBox"] = f"{out_minx:.4f} {out_miny:.4f} {out_vbw:.4f} {out_vbh:.4f}"
    root.attrib["preserveAspectRatio"] = "xMidYMid meet"
    root.attrib["shape-rendering"] = "geometricPrecision"
    root.attrib["data-medium"] = preset.medium_id
    root.attrib["data-bleed-mm"] = f"{bleed_applied:.2f}"
    root.attrib["data-trim-width-mm"] = f"{preset.width_mm:.2f}"
    root.attrib["data-trim-height-mm"] = f"{preset.height_mm:.2f}"

    if bleed_applied > 0.0:
        # Add print bleed boundary + corner trim crop marks tagged as print-guide metadata
        stroke_uu = max(0.25, (0.25 * _MM_PER_PT) * (vbw / preset.width_mm))
        mark_len_x = bleed_vb_x * 0.75
        mark_len_y = bleed_vb_y * 0.75
        guide_g = ET.SubElement(
            root,
            f"{ns_prefix}g",
            {
                "id": "mw-bleed-crop-guides",
                "data-role": "print-guide",
                "data-medium": preset.medium_id,
                "data-bleed-mm": f"{bleed_applied:.2f}",
                "data-trim-width-mm": f"{preset.width_mm:.2f}",
                "data-trim-height-mm": f"{preset.height_mm:.2f}",
            },
        )
        # Outer bleed box + trim box metadata rectangles
        ET.SubElement(
            guide_g,
            f"{ns_prefix}rect",
            {
                "class": "mw-bleed-box",
                "x": f"{out_minx:.4f}",
                "y": f"{out_miny:.4f}",
                "width": f"{out_vbw:.4f}",
                "height": f"{out_vbh:.4f}",
                "fill": "none",
                "stroke": "#CC79A7",
                "stroke-width": f"{stroke_uu:.4f}",
                "stroke-dasharray": f"{stroke_uu * 4.0:.4f},{stroke_uu * 3.0:.4f}",
                "opacity": "0.65",
            },
        )
        ET.SubElement(
            guide_g,
            f"{ns_prefix}rect",
            {
                "class": "mw-trim-box",
                "x": f"{minx:.4f}",
                "y": f"{miny:.4f}",
                "width": f"{vbw:.4f}",
                "height": f"{vbh:.4f}",
                "fill": "none",
                "stroke": "#0072B2",
                "stroke-width": f"{stroke_uu:.4f}",
                "opacity": "0.55",
            },
        )
        # 8 corner crop ticks sitting strictly inside the bleed gutter (never over trim artwork)
        x0, y0 = minx, miny
        x1, y1 = minx + vbw, miny + vbh
        crop_segments = (
            (x0 - mark_len_x, y0, x0, y0),
            (x0, y0 - mark_len_y, x0, y0),
            (x1, y0, x1 + mark_len_x, y0),
            (x1, y0 - mark_len_y, x1, y0),
            (x0 - mark_len_x, y1, x0, y1),
            (x0, y1, x0, y1 + mark_len_y),
            (x1, y1, x1 + mark_len_x, y1),
            (x1, y1, x1, y1 + mark_len_y),
        )
        for cx1, cy1, cx2, cy2 in crop_segments:
            ET.SubElement(
                guide_g,
                f"{ns_prefix}line",
                {
                    "class": "mw-crop-mark",
                    "x1": f"{cx1:.4f}",
                    "y1": f"{cy1:.4f}",
                    "x2": f"{cx2:.4f}",
                    "y2": f"{cy2:.4f}",
                    "stroke": "#111827",
                    "stroke-width": f"{stroke_uu:.4f}",
                },
            )

    xml_out = ET.tostring(root, encoding="unicode")
    if not xml_out.startswith("<?xml"):
        xml_out = '<?xml version="1.0" encoding="utf-8"?>\n' + xml_out
    return xml_out


def audit_svg_optical_legibility(
    svg_text: str,
    medium_id: str,
) -> SvgOpticalAuditReport:
    """
    Audit every rendered text label and non-zero stroked vector element in ``svg_text``
    against the minimum typography and stroke-width optical floors of ``medium_id``.

    Accounts for:
      - ``viewBox``-to-physical-mm scaling under ``preserveAspectRatio="xMidYMid meet"``
      - Explicit physical units (``pt``, ``mm``, ``cm``, ``in``, ``pc``) plus physical
        canvas downscale/upscale ratios when root physical dimensions differ from target
      - Matplotlib CSS ``style="font: ...px ..."`` and inline/inherited ``font-size`` &
        ``stroke-width`` attributes, embedded ``<style>`` rules, and ancestor ``transform``
        scale matrices.
    """
    preset = get_medium_preset(medium_id)
    root = _parse_svg_root(svg_text)

    # Determine effective physical canvas target (accounting for bleed metadata if present)
    bleed_mm = 0.0
    raw_bleed = root.attrib.get("data-bleed-mm")
    if raw_bleed:
        try:
            bf = float(raw_bleed)
            if math.isfinite(bf) and bf > 0.0:
                bleed_mm = bf
        except (ValueError, OverflowError):
            bleed_mm = 0.0

    target_w_mm = preset.width_mm + 2.0 * bleed_mm
    target_h_mm = preset.height_mm + 2.0 * bleed_mm

    geometry_errors: List[str] = []
    raw_vb = root.attrib.get("viewBox")
    vb = _parse_viewbox(raw_vb)
    if raw_vb is not None and vb is None:
        geometry_errors.append(
            f"Invalid or non-positive SVG viewBox attribute {raw_vb!r}: "
            "viewBox width and height must be finite and strictly positive."
        )
    elif vb is not None and any(abs(v) > _MAX_VIEWBOX_COORD for v in vb):
        geometry_errors.append(
            f"SVG viewBox attribute {raw_vb!r} exceeds safe coordinate ceiling ({_MAX_VIEWBOX_COORD:g})."
        )
        vb = None

    for dim_attr in ("width", "height"):
        raw_dim = root.attrib.get(dim_attr)
        if raw_dim is None:
            continue
        s_dim = str(raw_dim).strip()
        m_dim = _CSS_LENGTH_RE.match(s_dim)
        if not m_dim:
            geometry_errors.append(
                f"Invalid SVG root {dim_attr} attribute {raw_dim!r}: expected a positive finite length."
            )
            continue
        try:
            dim_val = float(m_dim.group(1))
        except (ValueError, OverflowError):
            geometry_errors.append(
                f"Non-finite SVG root {dim_attr} attribute {raw_dim!r}."
            )
            continue
        if not math.isfinite(dim_val) or dim_val <= 0.0:
            geometry_errors.append(
                f"Non-positive SVG root {dim_attr} attribute {raw_dim!r}: "
                "physical/canvas dimensions must be finite and strictly positive."
            )
            continue
        if dim_val > _MAX_VIEWBOX_COORD:
            geometry_errors.append(
                f"SVG root {dim_attr} attribute {raw_dim!r} exceeds safe coordinate ceiling ({_MAX_VIEWBOX_COORD:g})."
            )
            continue
        px_chk = _length_to_css_px(raw_dim)
        mm_chk = _length_to_mm_if_physical(raw_dim)
        if (px_chk is not None and (not math.isfinite(px_chk) or px_chk > _MAX_VIEWBOX_COORD)) or (
            mm_chk is not None and (not math.isfinite(mm_chk) or mm_chk > _MAX_VIEWBOX_COORD)
        ):
            geometry_errors.append(
                f"Converted SVG root {dim_attr} attribute {raw_dim!r} exceeds safe coordinate ceiling ({_MAX_VIEWBOX_COORD:g})."
            )

    if vb is not None:
        _, _, vbw, vbh = vb
        # Under preserveAspectRatio="xMidYMid meet", the limiting axis dictates the
        # physical mm-per-user-unit ratio; multiply by 72/25.4 (~2.8346) to obtain pt/uu.
        mm_per_uu = min(target_w_mm / vbw, target_h_mm / vbh)
        pt_per_uu = mm_per_uu * _PT_PER_MM
    else:
        pt_per_uu = _PT_PER_INCH / _CSS_PX_PER_INCH  # 0.75 pt per CSS px

    # Compute physical downscale/upscale ratio for explicit physical font/stroke units (e.g. '4pt')
    svg_w_mm = _length_to_mm_if_physical(root.attrib.get("width"))
    svg_h_mm = _length_to_mm_if_physical(root.attrib.get("height"))
    if svg_w_mm is not None and svg_h_mm is not None:
        phys_scale_ratio = min(target_w_mm / svg_w_mm, target_h_mm / svg_h_mm)
    else:
        phys_scale_ratio = 1.0

    css_rules = _extract_css_rules(root)
    font_violations: List[SvgOpticalViolation] = []
    stroke_violations: List[SvgOpticalViolation] = []
    warnings: List[str] = list(geometry_errors)
    observed_fonts: List[float] = []
    observed_strokes: List[float] = []
    text_checked = 0
    stroke_checked = 0
    tol = 1e-3  # floating-point rounding tolerance (0.001 pt)

    def _walk(
        elem: ET.Element,
        inherited: Dict[str, str],
        cum_scale: float,
        parent_font_pt: float,
    ) -> None:
        nonlocal text_checked, stroke_checked
        tag = _local_tag(elem.tag)
        if tag in ("defs", "metadata", "title", "desc", "style", "clippath", "mask"):
            return
        if elem.attrib.get("data-role") == "print-guide":
            return

        # Merge inherited CSS <- stylesheet rules <- presentation attrs <- inline style
        merged = dict(inherited)
        merged.update(_match_css_rules(elem, css_rules))
        for attr_name in (
            "font-size", "font", "stroke", "stroke-width", "stroke-opacity",
            "opacity", "display", "visibility",
        ):
            if attr_name in elem.attrib:
                merged[attr_name] = str(elem.attrib[attr_name]).strip()
        merged.update(_parse_inline_style(elem.attrib.get("style")))

        if merged.get("display", "").lower() == "none" or merged.get("visibility", "").lower() == "hidden":
            return
        try:
            if "opacity" in merged and float(merged["opacity"]) <= 0.0:
                return
        except (ValueError, OverflowError):
            log_suppressed(_logger, f"Ignoring non-numeric SVG opacity {merged.get('opacity')!r}", ValueError("opacity"))

        local_scale = cum_scale * _transform_scale_factor(elem.attrib.get("transform"))

        cur_font_pt = parent_font_pt
        fs_tok = _extract_font_size_token(merged)
        if fs_tok is not None:
            resolved_fs = _length_to_effective_pt(
                fs_tok,
                pt_per_uu=pt_per_uu,
                phys_scale_ratio=phys_scale_ratio,
                transform_scale=local_scale,
                parent_font_pt=parent_font_pt,
            )
            if resolved_fs is not None and resolved_fs > 0.0:
                cur_font_pt = resolved_fs

        eid = str(elem.attrib.get("id", "")).strip()
        eclass = str(elem.attrib.get("class", "")).strip()
        erole = str(elem.attrib.get("data-role", "")).strip().lower()

        if tag in ("text", "tspan"):
            txt_content = "".join(elem.itertext()).strip()
            # Avoid double-checking <text> when all text sits solely inside child <tspan> with own font-size
            has_direct_text = bool((elem.text or "").strip())
            has_child_tspan = any(_local_tag(c.tag) == "tspan" for c in elem)
            if txt_content and (tag == "tspan" or has_direct_text or not has_child_tspan):
                text_checked += 1
                observed_fonts.append(cur_font_pt)
                is_title = (
                    erole == "title"
                    or bool(_TITLE_HINT_RE.search(eid))
                    or bool(_TITLE_HINT_RE.search(eclass))
                )
                snippet = txt_content[:40]
                if is_title and cur_font_pt + tol < preset.min_title_font_pt:
                    font_violations.append(
                        SvgOpticalViolation(
                            kind="title_font_size",
                            element_tag=tag,
                            element_id=eid or eclass or "(unnamed)",
                            observed_pt=cur_font_pt,
                            required_min_pt=preset.min_title_font_pt,
                            detail=(
                                f"Title text {snippet!r} renders at {cur_font_pt:.2f} pt, "
                                f"below {preset.medium_id} title floor ({preset.min_title_font_pt:.2f} pt)."
                            ),
                            severity="FAIL",
                        )
                    )
                elif cur_font_pt + tol < preset.min_body_font_pt:
                    font_violations.append(
                        SvgOpticalViolation(
                            kind="font_size",
                            element_tag=tag,
                            element_id=eid or eclass or "(unnamed)",
                            observed_pt=cur_font_pt,
                            required_min_pt=preset.min_body_font_pt,
                            detail=(
                                f"Text {snippet!r} renders at {cur_font_pt:.2f} pt, "
                                f"below {preset.medium_id} body floor ({preset.min_body_font_pt:.2f} pt)."
                            ),
                            severity="FAIL",
                        )
                    )

        if tag in _STROKED_SHAPE_TAGS:
            # Skip zero-area invisible helper rects (e.g. gradient anchor rects)
            if tag == "rect" and elem.attrib.get("width") == "0" and elem.attrib.get("height") == "0":
                return
            stroke_val = merged.get("stroke", "").strip().lower()
            stroke_visible = bool(stroke_val and stroke_val not in ("none", "transparent"))
            if stroke_visible:
                try:
                    if "stroke-opacity" in merged and float(merged["stroke-opacity"]) <= 0.0:
                        stroke_visible = False
                except (ValueError, OverflowError):
                    log_suppressed(_logger, "Ignoring non-numeric stroke-opacity", ValueError("stroke-opacity"))
            if stroke_visible:
                sw_tok = merged.get("stroke-width", "1")
                sw_pt = _length_to_effective_pt(
                    sw_tok,
                    pt_per_uu=pt_per_uu,
                    phys_scale_ratio=phys_scale_ratio,
                    transform_scale=local_scale,
                    parent_font_pt=cur_font_pt,
                )
                if sw_pt is not None and sw_pt > 0.0:
                    stroke_checked += 1
                    observed_strokes.append(sw_pt)
                    if sw_pt + tol < preset.min_stroke_pt:
                        stroke_violations.append(
                            SvgOpticalViolation(
                                kind="stroke_width",
                                element_tag=tag,
                                element_id=eid or eclass or "(unnamed)",
                                observed_pt=sw_pt,
                                required_min_pt=preset.min_stroke_pt,
                                detail=(
                                    f"Vector <{tag}> stroke renders at {sw_pt:.3f} pt, "
                                    f"below {preset.medium_id} hairline floor ({preset.min_stroke_pt:.2f} pt)."
                                ),
                                severity="FAIL",
                            )
                        )

        for child in elem:
            _walk(child, merged, local_scale, cur_font_pt)

    _walk(root, {}, 1.0, 12.0)

    if text_checked == 0:
        warnings.append(
            "No live <text> elements found (text may be outlined as vector <path> glyphs or omitted)."
        )

    if font_violations or stroke_violations or geometry_errors:
        status = "FAIL"
        passed = False
    elif warnings:
        status = "PASS"
        passed = True
    else:
        status = "PASS"
        passed = True

    return SvgOpticalAuditReport(
        medium_id=preset.medium_id,
        status=status,
        passed=passed,
        min_body_font_pt=preset.min_body_font_pt,
        min_title_font_pt=preset.min_title_font_pt,
        min_stroke_pt=preset.min_stroke_pt,
        observed_min_font_pt=min(observed_fonts) if observed_fonts else None,
        observed_max_font_pt=max(observed_fonts) if observed_fonts else None,
        observed_min_stroke_pt=min(observed_strokes) if observed_strokes else None,
        text_elements_checked=text_checked,
        stroked_elements_checked=stroke_checked,
        font_violations=font_violations,
        stroke_violations=stroke_violations,
        warnings=warnings,
    )


# ==============================================================================
# Pure-Stdlib Raster Binary Header Reader & Effective-DPI Preflight
# ==============================================================================

_PNG_SIG = b"\x89PNG\r\n\x1a\n"
_JPEG_SOF_MARKERS = frozenset({
    0xC0, 0xC1, 0xC2, 0xC3,
    0xC5, 0xC6, 0xC7,
    0xC9, 0xCA, 0xCB,
    0xCD, 0xCE, 0xCF,
})


def _validate_raster_dimensions(w: int, h: int, fmt: str) -> Tuple[int, int, str]:
    """Validate raster dimensions against strict positive bounds and pixel/axis DoS caps."""
    if w <= 0 or h <= 0:
        raise ValueError(f"Invalid {fmt} dimensions: {w}x{h} (must be strictly positive)")
    if w > _MAX_RASTER_AXIS_PX or h > _MAX_RASTER_AXIS_PX:
        raise ValueError(
            f"Invalid {fmt} dimensions: {w}x{h} exceeds maximum axis cap ({_MAX_RASTER_AXIS_PX} px)"
        )
    if w * h > _MAX_RASTER_TOTAL_PIXELS:
        raise ValueError(
            f"Invalid {fmt} dimensions: {w}x{h} ({w * h:,} px) exceeds maximum total pixel cap "
            f"({_MAX_RASTER_TOTAL_PIXELS:,} px)"
        )
    return int(w), int(h), fmt


def read_image_dimensions(image_bytes: bytes) -> Tuple[int, int, str]:
    """
    Pure-stdlib binary header parser extracting ``(width_px, height_px, format_name)``
    from PNG (``IHDR``), JPEG (``SOF0``/``SOF2``/SOF*), GIF (``GIF87a``/``GIF89a``),
    or BMP (``BITMAPINFOHEADER`` / ``BITMAPCOREHEADER``) bytes.
    Enforces strict raster axis (<= 100,000 px) and total pixel (<= 1,000,000,000 px) caps.
    """
    if isinstance(image_bytes, (bytearray, memoryview)):
        data = bytes(image_bytes)
    elif isinstance(image_bytes, bytes):
        data = image_bytes
    else:
        raise TypeError(f"Expected bytes-like raster image data, got {type(image_bytes).__name__}")

    n = len(data)
    if n < 10:
        raise ValueError("Image data is too short to contain a valid raster header.")

    # 1. PNG (IHDR chunk at bytes 12..24)
    if data.startswith(_PNG_SIG):
        if n < 24 or data[12:16] != b"IHDR":
            raise ValueError("Malformed PNG header: missing IHDR chunk.")
        w, h = struct.unpack(">II", data[16:24])
        return _validate_raster_dimensions(w, h, "PNG")

    # 2. GIF (GIF87a / GIF89a logical screen descriptor at bytes 6..10)
    if data[:6] in (b"GIF87a", b"GIF89a"):
        w, h = struct.unpack("<HH", data[6:10])
        return _validate_raster_dimensions(w, h, "GIF")

    # 3. BMP (BM header + DIB header at offset 14)
    if data[:2] == b"BM":
        if n < 22:
            raise ValueError("Truncated BMP header.")
        dib_size = struct.unpack("<I", data[14:18])[0]
        if dib_size == 12:
            w, h = struct.unpack("<HH", data[18:22])
        else:
            if n < 26:
                raise ValueError("Truncated BMP BITMAPINFOHEADER.")
            w, raw_h = struct.unpack("<ii", data[18:26])
            if raw_h == -(1 << 31):
                raise ValueError(f"Invalid BMP dimensions: {w}x{raw_h} (signed 32-bit height overflow)")
            h = abs(raw_h)
        return _validate_raster_dimensions(w, h, "BMP")

    # 4. JPEG (FF D8 ... scan marker segments for SOF0/SOF2/SOF*)
    if data[:2] == b"\xff\xd8":
        pos = 2
        while pos < n:
            # Find next 0xFF marker prefix
            while pos < n and data[pos] != 0xFF:
                pos += 1
            while pos < n and data[pos] == 0xFF:
                pos += 1
            if pos >= n:
                break
            marker = data[pos]
            pos += 1
            # Standalone markers without length field (RST0..7, SOI, EOI, TEM)
            if marker == 0x00 or marker == 0x01 or (0xD0 <= marker <= 0xD8):
                continue
            if marker == 0xD9 or marker == 0xDA:  # EOI or Start Of Scan
                break
            if pos + 2 > n:
                raise ValueError("Truncated JPEG segment length.")
            seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
            if seg_len < 2 or pos + seg_len > n:
                raise ValueError(f"Invalid JPEG segment length {seg_len} at offset {pos}.")
            if marker in _JPEG_SOF_MARKERS:
                if seg_len < 7 or pos + 7 > n:
                    raise ValueError("Truncated JPEG SOF frame header.")
                h, w = struct.unpack(">HH", data[pos + 3 : pos + 7])
                return _validate_raster_dimensions(w, h, "JPEG")
            pos += seg_len
        raise ValueError("JPEG stream missing SOF0/SOF2 frame dimension header.")

    raise ValueError("Unsupported or unrecognized raster image format (expected PNG, JPEG, GIF, or BMP).")


def check_effective_raster_dpi(
    image_bytes_or_dims: Union[bytes, bytearray, memoryview, Tuple[int, int], Sequence[int], os.PathLike[str], str],
    placed_width_mm: float,
    placed_height_mm: float,
    medium_id: str,
) -> EffectiveDpiReport:
    """
    Compute effective physical DPI (``px / (mm / 25.4)``) for an external bitmap placed
    at ``placed_width_mm x placed_height_mm`` on ``medium_id`` and flag PASS/WARN/FAIL.

    Thresholds:
      - ``FAIL`` (``passed=False``): ``effective_dpi < preset.min_effective_dpi``
        (e.g. ``< 300 DPI`` on business card / journal / A4 thesis, or ``< 150 DPI``
        on 16:9 slides / ISO A1 / ISO A0 posters).
      - ``WARN`` (``passed=True, is_optimal=False``): meets minimum floor but below
        ``preset.raster_target_dpi`` (or aspect distortion > 15%).
      - ``PASS`` (``passed=True, is_optimal=True``): meets or exceeds
        ``preset.raster_target_dpi`` with uniform aspect scaling.
    """
    preset = get_medium_preset(medium_id)
    pw_mm = _require_pos_finite(placed_width_mm, "placed_width_mm")
    ph_mm = _require_pos_finite(placed_height_mm, "placed_height_mm")

    if isinstance(image_bytes_or_dims, (bytes, bytearray, memoryview)):
        w_px, h_px, img_fmt = read_image_dimensions(bytes(image_bytes_or_dims))
    elif isinstance(image_bytes_or_dims, (os.PathLike, str)):
        path_str = os.fspath(image_bytes_or_dims)
        with open(path_str, "rb") as fh:
            w_px, h_px, img_fmt = read_image_dimensions(fh.read())
    elif isinstance(image_bytes_or_dims, (tuple, list)) and len(image_bytes_or_dims) == 2:
        w_f = _require_pos_finite(image_bytes_or_dims[0], "width_px")
        h_f = _require_pos_finite(image_bytes_or_dims[1], "height_px")
        w_px, h_px, img_fmt = _validate_raster_dimensions(int(round(w_f)), int(round(h_f)), "DIMENSIONS")
    else:
        raise TypeError(
            "image_bytes_or_dims must be image bytes, a file path, or a (width_px, height_px) pair."
        )

    # Effective physical DPI along each axis = pixels / (placed_mm / 25.4);
    # the lower axis governs print sharpness, and max/min detects aspect distortion.
    eff_x = float(w_px) / (pw_mm / _MM_PER_INCH)
    eff_y = float(h_px) / (ph_mm / _MM_PER_INCH)
    eff_dpi = min(eff_x, eff_y)
    max_dpi = max(eff_x, eff_y)
    aspect_ratio_dist = max_dpi / eff_dpi if eff_dpi > 0.0 else float("inf")

    warnings: List[str] = []
    if aspect_ratio_dist > 1.15:
        warnings.append(
            f"Non-uniform aspect scaling detected ({aspect_ratio_dist:.2f}x: "
            f"{eff_x:.1f} DPI X vs {eff_y:.1f} DPI Y)."
        )
    if img_fmt == "JPEG":
        warnings.append(
            "External bitmap is lossy JPEG; prefer lossless PNG (>=600 DPI) or vector SVG/PDF for line art."
        )

    if eff_dpi < float(preset.min_effective_dpi):
        status = "FAIL"
        passed = False
        is_optimal = False
        message = (
            f"FAIL: {w_px}x{h_px} px {img_fmt} placed at {pw_mm:.1f}x{ph_mm:.1f} mm on "
            f"{preset.medium_id} yields {eff_dpi:.1f} effective DPI (< {preset.min_effective_dpi} DPI floor); "
            f"will appear visibly blurry."
        )
    elif eff_dpi < float(preset.raster_target_dpi) or aspect_ratio_dist > 1.15:
        status = "WARN"
        passed = True
        is_optimal = False
        message = (
            f"WARN: {w_px}x{h_px} px {img_fmt} placed at {pw_mm:.1f}x{ph_mm:.1f} mm on "
            f"{preset.medium_id} yields {eff_dpi:.1f} effective DPI "
            f"(meets {preset.min_effective_dpi} DPI floor, below {preset.raster_target_dpi} DPI optimal target)."
        )
    else:
        status = "PASS"
        passed = True
        is_optimal = True
        message = (
            f"PASS: {w_px}x{h_px} px {img_fmt} placed at {pw_mm:.1f}x{ph_mm:.1f} mm on "
            f"{preset.medium_id} yields {eff_dpi:.1f} effective DPI (>= {preset.raster_target_dpi} DPI target)."
        )

    return EffectiveDpiReport(
        medium_id=preset.medium_id,
        image_format=img_fmt,
        width_px=w_px,
        height_px=h_px,
        placed_width_mm=pw_mm,
        placed_height_mm=ph_mm,
        effective_dpi_x=eff_x,
        effective_dpi_y=eff_y,
        effective_dpi=eff_dpi,
        min_effective_dpi=preset.min_effective_dpi,
        target_dpi=preset.raster_target_dpi,
        status=status,
        passed=passed,
        is_optimal=is_optimal,
        aspect_distortion_ratio=aspect_ratio_dist,
        message=message,
        warnings=warnings,
    )


# ==============================================================================
# Matplotlib rcParams Builder for Physical Media
# ==============================================================================

def apply_medium_preset_rcparams(
    medium_id: str,
    *,
    theme_tokens: Optional[Dict[str, str]] = None,
    dpi: Optional[int] = None,
    include_bleed: bool = False,
) -> Dict[str, Any]:
    """
    Build a Matplotlib ``rcParams`` dictionary enforcing both zoom-in vector purity
    (``pdf.fonttype=42``, ``ps.fonttype=42``, ``svg.fonttype='none'``) and zoom-out
    optical typography/stroke floors for ``medium_id``.
    """
    preset = get_medium_preset(medium_id)
    w_in = preset.width_with_bleed_in if include_bleed else preset.width_in
    h_in = preset.height_with_bleed_in if include_bleed else preset.height_in

    if dpi is not None and not isinstance(dpi, bool):
        try:
            dpi_val = float(dpi)
            save_dpi = max(72, min(1200, int(round(dpi_val)))) if math.isfinite(dpi_val) and dpi_val > 0 else preset.raster_target_dpi
        except (TypeError, ValueError, OverflowError):
            save_dpi = preset.raster_target_dpi
    else:
        save_dpi = preset.raster_target_dpi

    body_pt = preset.min_body_font_pt
    label_pt = round(max(body_pt * 1.1, body_pt + 0.5), 2)
    title_pt = preset.min_title_font_pt
    stroke_pt = preset.min_stroke_pt
    data_lw = preset.recommended_data_linewidth_pt

    rc: Dict[str, Any] = {
        # Zoom-in vector font integrity (zero Type-3 bitmaps)
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        # True physical canvas dimensions
        "figure.figsize": [round(w_in, 4), round(h_in, 4)],
        "figure.constrained_layout.use": True,
        # Zoom-out typography optical floors
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans", "Liberation Sans", "Helvetica", "Arial", "sans-serif"],
        "font.size": body_pt,
        "axes.titlesize": title_pt,
        "axes.titleweight": "bold",
        "figure.titlesize": round(title_pt * 1.05, 2),
        "axes.labelsize": label_pt,
        "axes.labelweight": "bold",
        "xtick.labelsize": body_pt,
        "ytick.labelsize": body_pt,
        "legend.fontsize": body_pt,
        "legend.title_fontsize": label_pt,
        "legend.frameon": False,
        # Zoom-out stroke optical floors (prevent sub-pixel hairline dropout)
        "lines.linewidth": data_lw,
        "axes.linewidth": stroke_pt,
        "grid.linewidth": stroke_pt,
        "patch.linewidth": stroke_pt,
        "xtick.major.width": stroke_pt,
        "ytick.major.width": stroke_pt,
        "xtick.major.size": round(max(3.0, stroke_pt * 3.5), 2),
        "ytick.major.size": round(max(3.0, stroke_pt * 3.5), 2),
        "axes.spines.top": False,
        "axes.spines.right": False,
        # Archival raster target DPI
        "savefig.dpi": save_dpi,
    }

    if isinstance(theme_tokens, dict):
        if "fig_bg" in theme_tokens:
            rc["figure.facecolor"] = theme_tokens["fig_bg"]
            rc["savefig.facecolor"] = theme_tokens["fig_bg"]
        if "ax_bg" in theme_tokens:
            rc["axes.facecolor"] = theme_tokens["ax_bg"]
        if "spine" in theme_tokens:
            rc["axes.edgecolor"] = theme_tokens["spine"]
        if "text" in theme_tokens:
            rc["axes.labelcolor"] = theme_tokens["text"]
            rc["axes.titlecolor"] = theme_tokens["text"]
            rc["text.color"] = theme_tokens["text"]
        if "muted" in theme_tokens:
            rc["xtick.color"] = theme_tokens["muted"]
            rc["ytick.color"] = theme_tokens["muted"]
        if "grid" in theme_tokens:
            rc["grid.color"] = theme_tokens["grid"]

    return rc


__all__ = [
    "EffectiveDpiReport",
    "MEDIUM_PRESET_ALIASES",
    "PHYSICAL_MEDIUM_PRESETS",
    "PhysicalMediumPreset",
    "SvgOpticalAuditReport",
    "SvgOpticalViolation",
    "apply_medium_preset_rcparams",
    "audit_svg_optical_legibility",
    "check_effective_raster_dpi",
    "get_medium_preset",
    "list_medium_presets",
    "read_image_dimensions",
    "scale_svg_for_medium",
]
