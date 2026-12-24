"""
Multi-Writer — FlowSketch: Pure-MIT Vector Smart Diagrams Engine
==============================================================================
Module:       multi_writer.data_studio.smart_diagrams
Layer:        Data Studio — FlowSketch Diagrams
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (dataclasses, io, math, os, re, struct, tempfile,
              typing, xml.etree.ElementTree, xml.sax.saxutils, zlib);
              optional Pillow / `cairosvg` / `multiwriter.docx_engine.svg_vector`

Purpose:
    Generates 100% offline vector SVG Smart Diagrams across 7 canonical
    families (`process_chevron`, `cycle`, `hierarchy`, `pyramid`, `venn`,
    `matrix_2x2`, `timeline`) with Okabe-Ito palettes, 600-DPI `pHYs` PNG
    export, and native `<asvg:svgBlip>` SlideCraft (`.pptx`) / Folio Canvas
    (`.docx`) embedding helpers.

Security & Rootless Invariants:
    - Strictly offline pure-stdlib SVG synthesis: strips illegal XML 1.0
      control bytes, XML-escapes every user string, and validates well-formed
      XML via `ET.fromstring()` before returning.

Key Exports:
    - `DIAGRAM_METADATA`, `DIAGRAM_TYPES`, `PALETTES`, `SVG_NS`,
      `SmartDiagramEngine`, `SmartDiagramSpec`, `export_smart_diagram_png`,
      `list_smart_diagram_types`, `render_smart_diagram`
"""

from __future__ import annotations

from dataclasses import dataclass, field
import io
import math
import os
import re
import struct
import tempfile
import textwrap
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape
import zlib

from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write_bytes

_logger = get_logger("data_studio.smart_diagrams")

SVG_NS = "http://www.w3.org/2000/svg"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_XML_ILLEGAL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

DIAGRAM_TYPES: Tuple[str, ...] = (
    "process_chevron",
    "cycle",
    "hierarchy",
    "pyramid",
    "venn",
    "matrix_2x2",
    "timeline",
)

DIAGRAM_METADATA: Dict[str, Dict[str, Any]] = {
    "process_chevron": {
        "label": "Process Chevron",
        "description": "Linear left-to-right interlocking workflow stages.",
        "default_title": "Workflow Pipeline",
        "default_items": [
            {"label": "Ingest", "detail": "Raw reads & QC"},
            {"label": "Normalize", "detail": "Depth & GC correction"},
            {"label": "Call Variants", "detail": "Multi-caller consensus"},
            {"label": "Prioritize", "detail": "ML scoring & ACMG"},
        ],
    },
    "cycle": {
        "label": "Iterative Cycle",
        "description": "Circular continuous-improvement loop with directional arcs.",
        "default_title": "Iterative Validation Cycle",
        "default_items": [
            {"label": "Hypothesize", "detail": "Define criteria"},
            {"label": "Execute", "detail": "Run benchmark"},
            {"label": "Audit", "detail": "Verify invariants"},
            {"label": "Refine", "detail": "Calibrate model"},
        ],
    },
    "hierarchy": {
        "label": "Hierarchy Tree",
        "description": "Top-down organizational or taxonomic tree diagram.",
        "default_title": "System Architecture Hierarchy",
        "default_items": [
            {"label": "Multi-Writer Core", "detail": "Offline Studio"},
            {"label": "Writing Engines", "detail": "LaTeX / DOCX / MD", "parent": 0},
            {"label": "Data Studio", "detail": "SQL / ETL / Plots", "parent": 0},
            {"label": "Slide & Notebook", "detail": "PPTX / Jupyter", "parent": 0},
            {"label": "OMML Math", "detail": "Bidirectional", "parent": 1},
            {"label": "Smart Diagrams", "detail": "Pure-MIT SVG", "parent": 2},
        ],
    },
    "pyramid": {
        "label": "Tiered Pyramid",
        "description": "Stacked hierarchy or evidence funnel from apex to base.",
        "default_title": "Clinical Evidence Pyramid",
        "default_items": [
            {"label": "Pathogenic (Tier 1)", "detail": "Confirmed actionable variants"},
            {"label": "Likely Pathogenic", "detail": "High-confidence candidates"},
            {"label": "VUS Review", "detail": "MDT triage & segregation"},
            {"label": "Population Baseline", "detail": "Cohort IAF & QC filters"},
        ],
    },
    "venn": {
        "label": "Venn Diagram (2/3-Set)",
        "description": "Overlapping 2-set or 3-set circles with intersection labels.",
        "default_title": "Multi-Caller Concordance",
        "default_items": [
            {"label": "Read Depth", "detail": "ExomeDepth / gCNV"},
            {"label": "Split-Read", "detail": "SvABA Assembly"},
            {"label": "ML Consensus", "detail": "CatBoost Classifier"},
        ],
    },
    "matrix_2x2": {
        "label": "2x2 Strategic Matrix",
        "description": "Four-quadrant matrix with labeled horizontal and vertical axes.",
        "default_title": "Impact vs. Effort Matrix",
        "default_items": [
            {"label": "Quick Wins", "detail": "High impact, low effort"},
            {"label": "Major Initiatives", "detail": "High impact, high effort"},
            {"label": "Fill-Ins", "detail": "Low impact, low effort"},
            {"label": "Reconsider", "detail": "Low impact, high effort"},
        ],
    },
    "timeline": {
        "label": "Milestone Timeline",
        "description": "Horizontal chronological milestone track with alternating cards.",
        "default_title": "Research Roadmap",
        "default_items": [
            {"label": "Q1 2025", "detail": "Cohort ingestion & QC"},
            {"label": "Q3 2025", "detail": "Multi-caller benchmarking"},
            {"label": "Q1 2026", "detail": "CatBoost cross-validation"},
            {"label": "Q4 2026", "detail": "Clinical sign-out & thesis"},
        ],
    },
}

# Okabe-Ito colorblind-safe palette (Nature Methods 2011) + editorial palettes
PALETTES: Dict[str, Dict[str, Any]] = {
    "okabe_ito": {
        "label": "Okabe-Ito (Colorblind-Safe)",
        "bg": "#FFFFFF",
        "surface": "#F8FAFC",
        "text": "#1E293B",
        "muted": "#475569",
        "border": "#CBD5E1",
        "arrow": "#334155",
        "series": [
            "#0072B2",  # Blue
            "#009E73",  # Bluish green
            "#E69F00",  # Orange
            "#D55E00",  # Vermillion
            "#CC79A7",  # Reddish purple
            "#56B4E9",  # Sky blue
            "#0F766E",  # Deep teal
        ],
        "text_on_series": [
            "#FFFFFF",
            "#FFFFFF",
            "#1E293B",
            "#FFFFFF",
            "#FFFFFF",
            "#0F172A",
            "#FFFFFF",
        ],
    },
    "academic_light": {
        "label": "Academic Editorial Light",
        "bg": "#FDFCF9",
        "surface": "#F4F2EC",
        "text": "#1E2430",
        "muted": "#5B6475",
        "border": "#D6D1C6",
        "arrow": "#3B4A62",
        "series": [
            "#2B64A8",
            "#1F845A",
            "#994C24",
            "#6B46C1",
            "#0E7490",
            "#B45309",
            "#475569",
        ],
        "text_on_series": [
            "#FFFFFF",
            "#FFFFFF",
            "#FFFFFF",
            "#FFFFFF",
            "#FFFFFF",
            "#FFFFFF",
            "#FFFFFF",
        ],
    },
    "midnight_dark": {
        "label": "Midnight Dark",
        "bg": "#141821",
        "surface": "#1E2534",
        "text": "#E6ECF5",
        "muted": "#9AA7BD",
        "border": "#334155",
        "arrow": "#94A3B8",
        "series": [
            "#3B82F6",
            "#10B981",
            "#F59E0B",
            "#EF4444",
            "#A855F7",
            "#06B6D4",
            "#EC4899",
        ],
        "text_on_series": [
            "#FFFFFF",
            "#052E16",
            "#1E293B",
            "#FFFFFF",
            "#FFFFFF",
            "#083344",
            "#FFFFFF",
        ],
    },
    "editorial_sepia": {
        "label": "Editorial Book Sepia",
        "bg": "#FAF4E6",
        "surface": "#F2E9D5",
        "text": "#2F251B",
        "muted": "#6E5D4B",
        "border": "#D4C6AB",
        "arrow": "#5C4938",
        "series": [
            "#994C24",
            "#2C7A51",
            "#2B64A8",
            "#8A5A12",
            "#7B3F61",
            "#4D6B7A",
            "#6D4C41",
        ],
        "text_on_series": [
            "#FAF4E6",
            "#FAF4E6",
            "#FAF4E6",
            "#FAF4E6",
            "#FAF4E6",
            "#FAF4E6",
            "#FAF4E6",
        ],
    },
}


def _clean_text(value: Any) -> str:
    """Strip illegal XML 1.0 control bytes."""
    if value is None:
        return ""
    return _XML_ILLEGAL_RE.sub("", str(value))


def _esc(value: Any) -> str:
    """Escape XML text and quotes strictly (100% XSS-safe)."""
    return xml_escape(_clean_text(value), {'"': "&quot;", "'": "&apos;"})


def _wrap_lines(text: str, width: int = 18, max_lines: int = 3) -> List[str]:
    """Deterministically wrap short diagram labels into at most `max_lines` lines."""
    clean = " ".join(_clean_text(text).split())
    if not clean:
        return []
    lines = textwrap.wrap(clean, width=max(6, int(width)), break_long_words=True, break_on_hyphens=True)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        if len(lines[-1]) > 3:
            lines[-1] = lines[-1][:-1].rstrip() + "..."
    return lines


def _svg_multiline_text(
    x: float,
    y: float,
    lines: Sequence[str],
    *,
    fill: str,
    font_size: float = 13.0,
    font_weight: str = "600",
    anchor: str = "middle",
    line_height: float = 1.25,
    font_family: str = "DejaVu Sans, Segoe UI, Arial, sans-serif",
) -> str:
    """Emit a vertically centered `<text>` element with `<tspan>` children."""
    clean_lines = [ln for ln in lines if ln]
    if not clean_lines:
        return ""
    step = font_size * line_height
    start_y = y - ((len(clean_lines) - 1) * step) / 2.0
    parts = [
        f'<text x="{x:.1f}" y="{start_y:.1f}" fill="{_esc(fill)}" '
        f'font-family="{_esc(font_family)}" font-size="{font_size:.1f}" '
        f'font-weight="{_esc(font_weight)}" text-anchor="{_esc(anchor)}" '
        f'dominant-baseline="central">'
    ]
    for idx, ln in enumerate(clean_lines):
        dy_attr = "" if idx == 0 else f' dy="{step:.1f}"'
        parts.append(f'<tspan x="{x:.1f}"{dy_attr}>{_esc(ln)}</tspan>')
    parts.append("</text>")
    return "".join(parts)


def _normalize_items(
    diagram_type: str,
    items: Optional[Sequence[Union[str, Dict[str, Any]]]],
) -> List[Dict[str, Any]]:
    """Normalize string or dict items into uniform `{'label', 'detail', 'parent', 'date'}` dicts."""
    raw_list: Sequence[Any] = (
        items if items is not None and len(items) > 0 else DIAGRAM_METADATA[diagram_type]["default_items"]
    )
    out: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw_list):
        if isinstance(item, dict):
            lbl = _clean_text(item.get("label") or item.get("title") or item.get("name") or f"Item {idx + 1}").strip()
            det = _clean_text(item.get("detail") or item.get("description") or item.get("subtitle") or "").strip()
            parent = item.get("parent")
            date_lbl = _clean_text(item.get("date") or item.get("stage") or "").strip()
            out.append({"label": lbl or f"Item {idx + 1}", "detail": det, "parent": parent, "date": date_lbl})
        else:
            raw_s = _clean_text(item).strip()
            if ":" in raw_s and not raw_s.lower().startswith(("http:", "https:")):
                head, tail = raw_s.split(":", 1)
                out.append({"label": head.strip() or f"Item {idx + 1}", "detail": tail.strip(), "parent": None, "date": ""})
            else:
                out.append({"label": raw_s or f"Item {idx + 1}", "detail": "", "parent": None, "date": ""})
    return out


def _resolve_palette(palette: Optional[str]) -> Dict[str, Any]:
    key = str(palette or "okabe_ito").strip().lower()
    alias = {
        "light": "academic_light",
        "dark": "midnight_dark",
        "sepia": "editorial_sepia",
        "okabe-ito": "okabe_ito",
        "okabe_ito": "okabe_ito",
    }
    resolved = alias.get(key, key)
    return PALETTES.get(resolved, PALETTES["okabe_ito"])


def _series_color(pal: Dict[str, Any], idx: int) -> Tuple[str, str]:
    series = pal["series"]
    fg = pal["text_on_series"]
    i = idx % len(series)
    return series[i], fg[i]


def _ensure_png_phys_chunk(png_bytes: bytes, dpi: int = 600) -> bytes:
    """Ensure a valid PNG `pHYs` chunk encoding exact `dpi` pixels/meter directly after `IHDR`."""
    if not png_bytes.startswith(_PNG_MAGIC) or len(png_bytes) < 33:
        return png_bytes

    ppm = max(1, int(round(float(dpi) / 0.0254)))  # 600 DPI -> 23622 pixels/meter
    phys_payload = struct.pack(">IIB", ppm, ppm, 1)  # unit=1 (meter)
    phys_crc = zlib.crc32(b"pHYs" + phys_payload) & 0xFFFFFFFF
    phys_chunk = struct.pack(">I", len(phys_payload)) + b"pHYs" + phys_payload + struct.pack(">I", phys_crc)

    out = bytearray(_PNG_MAGIC)
    pos = 8
    n = len(png_bytes)
    inserted = False

    while pos + 12 <= n:
        chunk_len = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        chunk_type = png_bytes[pos + 4 : pos + 8]
        chunk_end = pos + 12 + chunk_len
        if chunk_end > n:
            return png_bytes
        if chunk_type == b"pHYs":
            # Replace existing pHYs with target DPI pHYs
            if not inserted:
                out.extend(phys_chunk)
                inserted = True
        else:
            out.extend(png_bytes[pos:chunk_end])
            if chunk_type == b"IHDR" and not inserted:
                out.extend(phys_chunk)
                inserted = True
        pos = chunk_end

    if pos < n:
        out.extend(png_bytes[pos:])
    return bytes(out)


def _fallback_pure_png(width: int, height: int, dpi: int = 600) -> bytes:
    """Create a clean stdlib-only RGB PNG with 600-DPI `pHYs` chunk if Pillow/cairosvg are absent."""
    w = max(64, min(int(width), 1600))
    h = max(64, min(int(height), 1200))
    raw_rows = bytearray()
    border = bytes((0, 114, 178)) * w
    mid = bytes((0, 114, 178)) * 3 + bytes((255, 255, 255)) * max(0, w - 6) + bytes((0, 114, 178)) * 3
    for y in range(h):
        raw_rows.append(0)
        if y < 3 or y >= h - 3:
            raw_rows.extend(border)
        else:
            raw_rows.extend(mid)

    def _chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    base_png = _PNG_MAGIC + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    return _ensure_png_phys_chunk(base_png, dpi=dpi)


@dataclass
class SmartDiagramSpec:
    """Declarative specification for a pure-MIT vector Smart Diagram."""

    diagram_type: str = "process_chevron"
    title: str = ""
    items: List[Union[str, Dict[str, Any]]] = field(default_factory=list)
    palette: str = "okabe_ito"
    width: int = 840
    height: int = 480
    subtitle: str = ""
    axis_x: Tuple[str, str] = ("Low Effort", "High Effort")
    axis_y: Tuple[str, str] = ("Low Impact", "High Impact")
    intersections: Dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        dt = str(self.diagram_type or "process_chevron").strip().lower()
        if dt not in DIAGRAM_TYPES:
            raise ValueError(
                f"Unsupported Smart Diagram type {self.diagram_type!r}; "
                f"expected one of {', '.join(DIAGRAM_TYPES)}"
            )
        self.diagram_type = dt
        self.width = max(360, min(2400, int(self.width or 840)))
        self.height = max(240, min(1800, int(self.height or 480)))
        self.title = _clean_text(self.title)
        self.subtitle = _clean_text(self.subtitle)
        if not isinstance(self.items, list):
            self.items = list(self.items or [])
        if not isinstance(self.intersections, dict):
            self.intersections = {}


class SmartDiagramEngine:
    """Pure-MIT vector Smart Diagrams generator (SVG + 600-DPI PNG + OOXML svgBlip)."""

    DIAGRAM_TYPES = DIAGRAM_TYPES
    PALETTES = PALETTES

    @classmethod
    def list_diagram_types(cls) -> List[Dict[str, Any]]:
        """Return structured metadata for all 7 supported Smart Diagram families."""
        return [
            {
                "key": key,
                "label": DIAGRAM_METADATA[key]["label"],
                "description": DIAGRAM_METADATA[key]["description"],
                "default_title": DIAGRAM_METADATA[key]["default_title"],
                "default_items": list(DIAGRAM_METADATA[key]["default_items"]),
            }
            for key in DIAGRAM_TYPES
        ]

    @classmethod
    def render_spec(cls, spec: SmartDiagramSpec) -> str:
        """Render a `SmartDiagramSpec` into a valid, XSS-escaped vector `<svg>` string."""
        return cls.render_svg(
            spec.diagram_type,
            items=spec.items,
            title=spec.title,
            subtitle=spec.subtitle,
            palette=spec.palette,
            width=spec.width,
            height=spec.height,
            axis_x=spec.axis_x,
            axis_y=spec.axis_y,
            intersections=spec.intersections,
        )

    @classmethod
    def render_svg(
        cls,
        diagram_type: Union[str, SmartDiagramSpec],
        items: Optional[Sequence[Union[str, Dict[str, Any]]]] = None,
        *,
        title: str = "",
        subtitle: str = "",
        palette: str = "okabe_ito",
        width: int = 840,
        height: int = 480,
        axis_x: Optional[Tuple[str, str]] = None,
        axis_y: Optional[Tuple[str, str]] = None,
        intersections: Optional[Dict[str, str]] = None,
    ) -> str:
        """Render any of the 7 Smart Diagram families into well-formed, XSS-escaped SVG XML."""
        if isinstance(diagram_type, SmartDiagramSpec):
            return cls.render_spec(diagram_type)

        dtype = str(diagram_type or "process_chevron").strip().lower()
        if dtype not in DIAGRAM_TYPES:
            raise ValueError(
                f"Unsupported Smart Diagram type {diagram_type!r}; "
                f"expected one of {', '.join(DIAGRAM_TYPES)}"
            )

        w = max(360, min(2400, int(width or 840)))
        h = max(240, min(1800, int(height or 480)))
        pal = _resolve_palette(palette)
        norm_items = _normalize_items(dtype, items)
        eff_title = _clean_text(title).strip() or DIAGRAM_METADATA[dtype]["default_title"]
        eff_subtitle = _clean_text(subtitle).strip()

        header_h = 74.0 if eff_subtitle else 56.0
        body_y = header_h + 10.0
        body_h = max(140.0, h - body_y - 24.0)

        arrow_col = pal["arrow"]
        defs = (
            f"<defs>"
            f'<marker id="mw-arrow" viewBox="0 0 10 10" refX="8.5" refY="5" '
            f'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M 0 1 L 10 5 L 0 9 z" fill="{_esc(arrow_col)}"/>'
            f"</marker>"
            f'<filter id="mw-shadow" x="-6%" y="-6%" width="112%" height="116%">'
            f'<feDropShadow dx="0" dy="2" stdDeviation="2.2" flood-color="#0F172A" flood-opacity="0.10"/>'
            f"</filter>"
            f"</defs>"
        )

        chrome: List[str] = [
            f'<rect x="0" y="0" width="{w}" height="{h}" rx="10" fill="{_esc(pal["bg"])}" '
            f'stroke="{_esc(pal["border"])}" stroke-width="1.5"/>',
            f'<text x="{w / 2.0:.1f}" y="32.0" fill="{_esc(pal["text"])}" '
            f'font-family="DejaVu Sans, Segoe UI, Arial, sans-serif" font-size="20" '
            f'font-weight="700" text-anchor="middle">{_esc(eff_title)}</text>',
        ]
        if eff_subtitle:
            chrome.append(
                f'<text x="{w / 2.0:.1f}" y="54.0" fill="{_esc(pal["muted"])}" '
                f'font-family="DejaVu Sans, Segoe UI, Arial, sans-serif" font-size="12.5" '
                f'font-weight="400" text-anchor="middle">{_esc(eff_subtitle)}</text>'
            )

        if dtype == "process_chevron":
            body_svg = cls._render_process_chevron(norm_items, w, body_y, body_h, pal)
        elif dtype == "cycle":
            body_svg = cls._render_cycle(norm_items, w, body_y, body_h, pal, eff_title)
        elif dtype == "hierarchy":
            body_svg = cls._render_hierarchy(norm_items, w, body_y, body_h, pal)
        elif dtype == "pyramid":
            body_svg = cls._render_pyramid(norm_items, w, body_y, body_h, pal)
        elif dtype == "venn":
            body_svg = cls._render_venn(norm_items, w, body_y, body_h, pal, intersections or {})
        elif dtype == "matrix_2x2":
            body_svg = cls._render_matrix_2x2(
                norm_items,
                w,
                body_y,
                body_h,
                pal,
                axis_x or ("Low Effort", "High Effort"),
                axis_y or ("Low Impact", "High Impact"),
            )
        else:
            body_svg = cls._render_timeline(norm_items, w, body_y, body_h, pal)

        svg = (
            f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="{SVG_NS}" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'role="img" aria-label="{_esc(eff_title)}" data-diagram-type="{_esc(dtype)}">\n'
            f"{defs}\n"
            f'<g class="mw-smart-diagram" data-type="{_esc(dtype)}">\n'
            f'{"".join(chrome)}\n'
            f"{body_svg}\n"
            f"</g>\n"
            f"</svg>\n"
        )
        # Hard invariant: verify well-formed XML before returning
        ET.fromstring(svg.encode("utf-8"))
        return svg

    # ------------------------------------------------------------------
    # 7 Vector Diagram Family Renderers
    # ------------------------------------------------------------------

    @staticmethod
    def _render_process_chevron(
        items: List[Dict[str, Any]],
        w: int,
        top: float,
        body_h: float,
        pal: Dict[str, Any],
    ) -> str:
        n = max(1, min(len(items), 8))
        shown = items[:n]
        pad_x = 34.0
        gap = 10.0
        tip = min(26.0, max(14.0, (w - 2 * pad_x) / (n * 6.0)))
        avail_w = w - 2 * pad_x - gap * (n - 1)
        chev_w = avail_w / n
        chev_h = min(150.0, body_h * 0.44)
        cy = top + body_h * 0.36
        y0 = cy - chev_h / 2.0
        y1 = cy + chev_h / 2.0

        parts: List[str] = ['<g class="diagram-process-chevron">']
        for idx, item in enumerate(shown):
            x0 = pad_x + idx * (chev_w + gap)
            x1 = x0 + chev_w
            fill, fg = _series_color(pal, idx)
            if idx == 0:
                pts = f"{x0:.1f},{y0:.1f} {x1 - tip:.1f},{y0:.1f} {x1:.1f},{cy:.1f} {x1 - tip:.1f},{y1:.1f} {x0:.1f},{y1:.1f}"
            else:
                pts = (
                    f"{x0:.1f},{y0:.1f} {x1 - tip:.1f},{y0:.1f} {x1:.1f},{cy:.1f} "
                    f"{x1 - tip:.1f},{y1:.1f} {x0:.1f},{y1:.1f} {x0 + tip:.1f},{cy:.1f}"
                )
            parts.append(
                f'<polygon points="{pts}" fill="{_esc(fill)}" stroke="{_esc(pal["bg"])}" '
                f'stroke-width="2" filter="url(#mw-shadow)"/>'
            )
            center_x = x0 + chev_w * (0.47 if idx == 0 else 0.52)
            # Step badge
            parts.append(
                f'<circle cx="{center_x:.1f}" cy="{y0 + 24.0:.1f}" r="13" fill="{_esc(pal["bg"])}" fill-opacity="0.22"/>'
                f'<text x="{center_x:.1f}" y="{y0 + 24.0:.1f}" fill="{_esc(fg)}" '
                f'font-family="DejaVu Sans, Arial, sans-serif" font-size="11" font-weight="700" '
                f'text-anchor="middle" dominant-baseline="central">{idx + 1:02d}</text>'
            )
            wrap_w = max(9, int((chev_w - tip * 1.4) / 8.5))
            lbl_lines = _wrap_lines(item["label"], width=wrap_w, max_lines=2)
            parts.append(
                _svg_multiline_text(center_x, cy + 12.0, lbl_lines, fill=fg, font_size=13.0, font_weight="700")
            )
            # Optional detail card directly underneath each chevron
            if item["detail"]:
                card_y = y1 + 18.0
                card_h = min(96.0, max(54.0, (top + body_h) - card_y - 6.0))
                parts.append(
                    f'<rect x="{x0 + 4.0:.1f}" y="{card_y:.1f}" width="{max(40.0, chev_w - 8.0):.1f}" '
                    f'height="{card_h:.1f}" rx="6" fill="{_esc(pal["surface"])}" '
                    f'stroke="{_esc(fill)}" stroke-width="1.4"/>'
                )
                det_lines = _wrap_lines(item["detail"], width=max(10, int((chev_w - 18.0) / 7.0)), max_lines=3)
                parts.append(
                    _svg_multiline_text(
                        x0 + chev_w / 2.0,
                        card_y + card_h / 2.0,
                        det_lines,
                        fill=pal["text"],
                        font_size=11.0,
                        font_weight="400",
                    )
                )
        parts.append("</g>")
        return "\n".join(parts)

    @staticmethod
    def _render_cycle(
        items: List[Dict[str, Any]],
        w: int,
        top: float,
        body_h: float,
        pal: Dict[str, Any],
        hub_title: str,
    ) -> str:
        n = max(2, min(len(items), 8))
        shown = items[:n]
        cx = w / 2.0
        cy = top + body_h / 2.0
        orbit_rx = min(w * 0.31, body_h * 0.44 + 48.0)
        orbit_ry = min(body_h * 0.34, 138.0)
        node_w = max(112.0, min(156.0, (w * 0.56) / max(2.2, n * 0.65)))
        node_h = 62.0

        parts: List[str] = ['<g class="diagram-cycle">']
        # Central hub
        hub_r = min(56.0, orbit_ry * 0.46)
        parts.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{hub_r:.1f}" '
            f'fill="{_esc(pal["surface"])}" stroke="{_esc(pal["border"])}" stroke-width="2"/>'
        )
        hub_lines = _wrap_lines(hub_title, width=12, max_lines=3)
        parts.append(_svg_multiline_text(cx, cy, hub_lines, fill=pal["text"], font_size=11.5, font_weight="700"))

        angles = [(-math.pi / 2.0) + (2.0 * math.pi * i / n) for i in range(n)]
        centers = [(cx + orbit_rx * math.cos(a), cy + orbit_ry * math.sin(a)) for a in angles]

        # Directional curved arcs between consecutive nodes
        for i in range(n):
            a1 = angles[i]
            a2 = angles[(i + 1) % n]
            span = (a2 - a1) % (2.0 * math.pi)
            trim = min(0.32, span * 0.28)
            sa = a1 + trim
            ea = a1 + span - trim
            sx = cx + orbit_rx * math.cos(sa)
            sy = cy + orbit_ry * math.sin(sa)
            ex = cx + orbit_rx * math.cos(ea)
            ey = cy + orbit_ry * math.sin(ea)
            mid_a = a1 + span / 2.0
            ctrl_x = cx + (orbit_rx * 1.14) * math.cos(mid_a)
            ctrl_y = cy + (orbit_ry * 1.14) * math.sin(mid_a)
            parts.append(
                f'<path d="M {sx:.1f} {sy:.1f} Q {ctrl_x:.1f} {ctrl_y:.1f} {ex:.1f} {ey:.1f}" '
                f'fill="none" stroke="{_esc(pal["arrow"])}" stroke-width="2.4" '
                f'marker-end="url(#mw-arrow)"/>'
            )

        # Nodes on top of arcs
        for idx, (item, (nx, ny)) in enumerate(zip(shown, centers)):
            fill, fg = _series_color(pal, idx)
            parts.append(
                f'<rect x="{nx - node_w / 2.0:.1f}" y="{ny - node_h / 2.0:.1f}" '
                f'width="{node_w:.1f}" height="{node_h:.1f}" rx="12" '
                f'fill="{_esc(fill)}" stroke="{_esc(pal["bg"])}" stroke-width="2" filter="url(#mw-shadow)"/>'
            )
            lbl_lines = _wrap_lines(item["label"], width=max(10, int(node_w / 8.5)), max_lines=2)
            if item["detail"]:
                parts.append(
                    _svg_multiline_text(nx, ny - 10.0, lbl_lines, fill=fg, font_size=12.5, font_weight="700")
                )
                det_lines = _wrap_lines(item["detail"], width=max(12, int(node_w / 7.2)), max_lines=2)
                parts.append(
                    _svg_multiline_text(nx, ny + 14.0, det_lines, fill=fg, font_size=10.0, font_weight="400")
                )
            else:
                parts.append(
                    _svg_multiline_text(nx, ny, lbl_lines, fill=fg, font_size=12.5, font_weight="700")
                )

        parts.append("</g>")
        return "\n".join(parts)

    @staticmethod
    def _render_hierarchy(
        items: List[Dict[str, Any]],
        w: int,
        top: float,
        body_h: float,
        pal: Dict[str, Any],
    ) -> str:
        n = max(1, min(len(items), 12))
        shown = items[:n]

        # Build parent pointers (use explicit integer/string parent if provided, else balanced tree)
        parents: List[Optional[int]] = [None] * n
        label_to_idx = {it["label"].lower(): i for i, it in enumerate(shown)}
        has_explicit = any(it.get("parent") is not None for it in shown[1:])

        for i in range(1, n):
            raw_p = shown[i].get("parent")
            if has_explicit:
                if isinstance(raw_p, int) and 0 <= raw_p < n and raw_p != i:
                    parents[i] = raw_p
                elif isinstance(raw_p, str) and raw_p.strip().lower() in label_to_idx:
                    cand = label_to_idx[raw_p.strip().lower()]
                    parents[i] = cand if cand != i else 0
                else:
                    parents[i] = 0
            else:
                # Default 2- or 3-tier hierarchy: node 0 is root, next up to 3 are tier 1, rest under tier 1
                if i <= min(3, n - 1):
                    parents[i] = 0
                else:
                    tier1_count = min(3, n - 1)
                    parents[i] = 1 + ((i - 4) % max(1, tier1_count))

        # Assign depth safely (breaking any accidental cycles)
        depths: List[int] = [0] * n
        for i in range(n):
            seen = {i}
            cur = parents[i]
            d = 0
            while cur is not None and cur not in seen and d < 5:
                seen.add(cur)
                d += 1
                cur = parents[cur]
            depths[i] = d

        levels: Dict[int, List[int]] = {}
        for i, d in enumerate(depths):
            levels.setdefault(d, []).append(i)

        num_levels = max(1, len(levels))
        level_keys = sorted(levels.keys())
        row_step = body_h / num_levels
        box_h = min(64.0, max(44.0, row_step * 0.56))

        positions: Dict[int, Tuple[float, float, float]] = {}
        for row_idx, lvl in enumerate(level_keys):
            idxs = levels[lvl]
            count = len(idxs)
            pad_x = 36.0
            usable = w - 2 * pad_x
            slot_w = usable / max(1, count)
            box_w = min(190.0, max(96.0, slot_w - 18.0))
            cy = top + row_idx * row_step + row_step * 0.48
            for pos_i, node_idx in enumerate(idxs):
                cx = pad_x + slot_w * (pos_i + 0.5)
                positions[node_idx] = (cx, cy, box_w)

        parts: List[str] = ['<g class="diagram-hierarchy">']
        # Orthogonal elbow connectors first
        for i in range(n):
            p = parents[i]
            if p is None or p not in positions or i not in positions:
                continue
            px, py, _pw = positions[p]
            cx, cy, _cw = positions[i]
            y_start = py + box_h / 2.0
            y_end = cy - box_h / 2.0
            y_mid = (y_start + y_end) / 2.0
            parts.append(
                f'<path d="M {px:.1f} {y_start:.1f} L {px:.1f} {y_mid:.1f} '
                f'L {cx:.1f} {y_mid:.1f} L {cx:.1f} {y_end:.1f}" '
                f'fill="none" stroke="{_esc(pal["arrow"])}" stroke-width="2"/>'
            )

        # Draw node boxes
        for i in range(n):
            cx, cy, bw = positions[i]
            fill, fg = _series_color(pal, depths[i])
            parts.append(
                f'<rect x="{cx - bw / 2.0:.1f}" y="{cy - box_h / 2.0:.1f}" '
                f'width="{bw:.1f}" height="{box_h:.1f}" rx="8" '
                f'fill="{_esc(fill)}" stroke="{_esc(pal["bg"])}" stroke-width="1.8" filter="url(#mw-shadow)"/>'
            )
            lbl_lines = _wrap_lines(shown[i]["label"], width=max(10, int(bw / 8.5)), max_lines=2)
            if shown[i]["detail"]:
                parts.append(_svg_multiline_text(cx, cy - 9.0, lbl_lines, fill=fg, font_size=12.0, font_weight="700"))
                det_lines = _wrap_lines(shown[i]["detail"], width=max(12, int(bw / 7.0)), max_lines=1)
                parts.append(_svg_multiline_text(cx, cy + 13.0, det_lines, fill=fg, font_size=10.0, font_weight="400"))
            else:
                parts.append(_svg_multiline_text(cx, cy, lbl_lines, fill=fg, font_size=12.5, font_weight="700"))

        parts.append("</g>")
        return "\n".join(parts)

    @staticmethod
    def _render_pyramid(
        items: List[Dict[str, Any]],
        w: int,
        top: float,
        body_h: float,
        pal: Dict[str, Any],
    ) -> str:
        n = max(2, min(len(items), 7))
        shown = items[:n]
        has_details = any(bool(it["detail"]) for it in shown)
        pyr_cx = w * (0.37 if has_details else 0.50)
        base_half_w = min(w * (0.30 if has_details else 0.39), 270.0)
        pyr_top = top + 12.0
        pyr_h = body_h - 24.0
        tier_gap = 5.0
        tier_h = (pyr_h - tier_gap * (n - 1)) / n

        parts: List[str] = ['<g class="diagram-pyramid">']
        for idx, item in enumerate(shown):
            y0 = pyr_top + idx * (tier_h + tier_gap)
            y1 = y0 + tier_h
            frac0 = idx / float(n)
            frac1 = (idx + 1) / float(n)
            hw0 = base_half_w * frac0
            hw1 = base_half_w * frac1
            fill, fg = _series_color(pal, idx)
            if idx == 0:
                pts = f"{pyr_cx:.1f},{y0:.1f} {pyr_cx + hw1:.1f},{y1:.1f} {pyr_cx - hw1:.1f},{y1:.1f}"
            else:
                pts = (
                    f"{pyr_cx - hw0:.1f},{y0:.1f} {pyr_cx + hw0:.1f},{y0:.1f} "
                    f"{pyr_cx + hw1:.1f},{y1:.1f} {pyr_cx - hw1:.1f},{y1:.1f}"
                )
            parts.append(
                f'<polygon points="{pts}" fill="{_esc(fill)}" stroke="{_esc(pal["bg"])}" '
                f'stroke-width="1.8" filter="url(#mw-shadow)"/>'
            )
            mid_y = (y0 + y1) / 2.0 + (6.0 if idx == 0 else 0.0)
            inner_w = max(8, int(((hw0 + hw1) * 0.85) / 8.0))
            lbl_lines = _wrap_lines(item["label"], width=inner_w, max_lines=2)
            parts.append(
                _svg_multiline_text(pyr_cx, mid_y, lbl_lines, fill=fg, font_size=12.0 if idx > 0 else 10.5, font_weight="700")
            )

            if has_details:
                edge_x = pyr_cx + ((hw0 + hw1) / 2.0) + 6.0
                card_x = pyr_cx + base_half_w + 34.0
                card_w = max(140.0, w - card_x - 28.0)
                cy_line = (y0 + y1) / 2.0
                parts.append(
                    f'<line x1="{edge_x:.1f}" y1="{cy_line:.1f}" x2="{card_x:.1f}" y2="{cy_line:.1f}" '
                    f'stroke="{_esc(fill)}" stroke-width="2" stroke-dasharray="4 3"/>'
                    f'<rect x="{card_x:.1f}" y="{y0 + 3.0:.1f}" width="{card_w:.1f}" '
                    f'height="{max(28.0, tier_h - 6.0):.1f}" rx="6" fill="{_esc(pal["surface"])}" '
                    f'stroke="{_esc(fill)}" stroke-width="1.5"/>'
                )
                callout_txt = f"{item['label']}: {item['detail']}" if item["detail"] else item["label"]
                c_lines = _wrap_lines(callout_txt, width=max(14, int((card_w - 18.0) / 6.8)), max_lines=2)
                parts.append(
                    _svg_multiline_text(
                        card_x + 10.0,
                        cy_line,
                        c_lines,
                        fill=pal["text"],
                        font_size=11.0,
                        font_weight="500",
                        anchor="start",
                    )
                )

        parts.append("</g>")
        return "\n".join(parts)

    @staticmethod
    def _render_venn(
        items: List[Dict[str, Any]],
        w: int,
        top: float,
        body_h: float,
        pal: Dict[str, Any],
        intersections: Dict[str, str],
    ) -> str:
        # 2-set if <= 2 items, else 3-set
        is_two = len(items) <= 2
        shown = items[:2] if is_two else items[:3]
        if len(shown) == 1:
            shown = shown + [{"label": "Set B", "detail": "", "parent": None, "date": ""}]

        cx = w / 2.0
        cy = top + body_h / 2.0 + (8.0 if not is_two else 0.0)
        r = min(w * 0.21, body_h * (0.40 if is_two else 0.32))

        parts: List[str] = ['<g class="diagram-venn">']
        if is_two:
            dx = r * 0.62
            circles = [
                (cx - dx, cy, shown[0], 0, cx - dx - r * 0.32, cy),
                (cx + dx, cy, shown[1], 1, cx + dx + r * 0.32, cy),
            ]
        else:
            dx = r * 0.62
            dy_top = r * 0.42
            dy_bot = r * 0.56
            circles = [
                (cx - dx, cy - dy_top * 0.55, shown[0], 0, cx - dx - r * 0.26, cy - dy_top * 0.72),
                (cx + dx, cy - dy_top * 0.55, shown[1], 1, cx + dx + r * 0.26, cy - dy_top * 0.72),
                (cx, cy + dy_bot, shown[2], 2, cx, cy + dy_bot + r * 0.38),
            ]

        for x, y, _it, cidx, _lx, _ly in circles:
            fill, _fg = _series_color(pal, cidx)
            parts.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" '
                f'fill="{_esc(fill)}" fill-opacity="0.34" stroke="{_esc(fill)}" stroke-width="2.5"/>'
            )

        for _x, _y, it, _cidx, lx, ly in circles:
            lbl_lines = _wrap_lines(it["label"], width=14, max_lines=2)
            parts.append(_svg_multiline_text(lx, ly - (7.0 if it["detail"] else 0.0), lbl_lines, fill=pal["text"], font_size=13.0, font_weight="700"))
            if it["detail"]:
                det_lines = _wrap_lines(it["detail"], width=16, max_lines=2)
                parts.append(_svg_multiline_text(lx, ly + 15.0, det_lines, fill=pal["muted"], font_size=10.5, font_weight="400"))

        # Intersection annotations
        if is_two:
            center_lbl = intersections.get("AB") or intersections.get("center") or "Shared"
            parts.append(
                _svg_multiline_text(cx, cy, _wrap_lines(center_lbl, width=12, max_lines=2), fill=pal["text"], font_size=12.0, font_weight="700")
            )
        else:
            ab_lbl = intersections.get("AB", "")
            ac_lbl = intersections.get("AC", "")
            bc_lbl = intersections.get("BC", "")
            abc_lbl = intersections.get("ABC") or intersections.get("center") or "Core"
            if ab_lbl:
                parts.append(_svg_multiline_text(cx, cy - r * 0.52, _wrap_lines(ab_lbl, width=10, max_lines=2), fill=pal["text"], font_size=10.5, font_weight="600"))
            if ac_lbl:
                parts.append(_svg_multiline_text(cx - r * 0.45, cy + r * 0.24, _wrap_lines(ac_lbl, width=10, max_lines=2), fill=pal["text"], font_size=10.5, font_weight="600"))
            if bc_lbl:
                parts.append(_svg_multiline_text(cx + r * 0.45, cy + r * 0.24, _wrap_lines(bc_lbl, width=10, max_lines=2), fill=pal["text"], font_size=10.5, font_weight="600"))
            parts.append(
                _svg_multiline_text(cx, cy + r * 0.04, _wrap_lines(abc_lbl, width=10, max_lines=2), fill=pal["text"], font_size=12.0, font_weight="700")
            )

        parts.append("</g>")
        return "\n".join(parts)

    @staticmethod
    def _render_matrix_2x2(
        items: List[Dict[str, Any]],
        w: int,
        top: float,
        body_h: float,
        pal: Dict[str, Any],
        axis_x: Tuple[str, str],
        axis_y: Tuple[str, str],
    ) -> str:
        shown = list(items[:4])
        while len(shown) < 4:
            shown.append({"label": f"Quadrant {len(shown) + 1}", "detail": "", "parent": None, "date": ""})

        margin_l = 92.0
        margin_r = 34.0
        margin_t = 12.0
        margin_b = 46.0
        grid_x = margin_l
        grid_y = top + margin_t
        grid_w = max(200.0, w - margin_l - margin_r)
        grid_h = max(140.0, body_h - margin_t - margin_b)
        gap = 12.0
        cell_w = (grid_w - gap) / 2.0
        cell_h = (grid_h - gap) / 2.0

        parts: List[str] = ['<g class="diagram-matrix-2x2">']
        # Axes with arrowheads
        ax_x_y = grid_y + grid_h + 14.0
        ax_y_x = grid_x - 16.0
        parts.append(
            f'<line x1="{grid_x:.1f}" y1="{ax_x_y:.1f}" x2="{grid_x + grid_w:.1f}" y2="{ax_x_y:.1f}" '
            f'stroke="{_esc(pal["arrow"])}" stroke-width="2.2" marker-end="url(#mw-arrow)"/>'
            f'<line x1="{ax_y_x:.1f}" y1="{grid_y + grid_h:.1f}" x2="{ax_y_x:.1f}" y2="{grid_y:.1f}" '
            f'stroke="{_esc(pal["arrow"])}" stroke-width="2.2" marker-end="url(#mw-arrow)"/>'
        )
        # Axis pole labels
        x_lo, x_hi = (_clean_text(axis_x[0]), _clean_text(axis_x[1])) if len(axis_x) >= 2 else ("Low", "High")
        y_lo, y_hi = (_clean_text(axis_y[0]), _clean_text(axis_y[1])) if len(axis_y) >= 2 else ("Low", "High")
        parts.append(
            f'<text x="{grid_x + cell_w / 2.0:.1f}" y="{ax_x_y + 20.0:.1f}" fill="{_esc(pal["muted"])}" '
            f'font-family="DejaVu Sans, Arial, sans-serif" font-size="11.5" font-weight="600" text-anchor="middle">{_esc(x_lo)}</text>'
            f'<text x="{grid_x + cell_w + gap + cell_w / 2.0:.1f}" y="{ax_x_y + 20.0:.1f}" fill="{_esc(pal["muted"])}" '
            f'font-family="DejaVu Sans, Arial, sans-serif" font-size="11.5" font-weight="600" text-anchor="middle">{_esc(x_hi)}</text>'
            f'<text x="{ax_y_x - 12.0:.1f}" y="{grid_y + cell_h / 2.0:.1f}" fill="{_esc(pal["muted"])}" '
            f'font-family="DejaVu Sans, Arial, sans-serif" font-size="11.5" font-weight="600" text-anchor="end" '
            f'dominant-baseline="central">{_esc(y_hi)}</text>'
            f'<text x="{ax_y_x - 12.0:.1f}" y="{grid_y + cell_h + gap + cell_h / 2.0:.1f}" fill="{_esc(pal["muted"])}" '
            f'font-family="DejaVu Sans, Arial, sans-serif" font-size="11.5" font-weight="600" text-anchor="end" '
            f'dominant-baseline="central">{_esc(y_lo)}</text>'
        )

        # 4 Quadrant cards: [Top-Left, Top-Right, Bottom-Left, Bottom-Right]
        coords = [
            (grid_x, grid_y),
            (grid_x + cell_w + gap, grid_y),
            (grid_x, grid_y + cell_h + gap),
            (grid_x + cell_w + gap, grid_y + cell_h + gap),
        ]
        for idx, (item, (qx, qy)) in enumerate(zip(shown, coords)):
            fill, fg = _series_color(pal, idx)
            parts.append(
                f'<rect x="{qx:.1f}" y="{qy:.1f}" width="{cell_w:.1f}" height="{cell_h:.1f}" rx="10" '
                f'fill="{_esc(pal["surface"])}" stroke="{_esc(fill)}" stroke-width="2" filter="url(#mw-shadow)"/>'
                f'<rect x="{qx:.1f}" y="{qy:.1f}" width="{cell_w:.1f}" height="34" rx="10" fill="{_esc(fill)}"/>'
                f'<rect x="{qx:.1f}" y="{qy + 22.0:.1f}" width="{cell_w:.1f}" height="12" fill="{_esc(fill)}"/>'
            )
            hdr_lines = _wrap_lines(item["label"], width=max(14, int((cell_w - 20.0) / 8.0)), max_lines=1)
            parts.append(
                _svg_multiline_text(qx + cell_w / 2.0, qy + 17.0, hdr_lines, fill=fg, font_size=12.5, font_weight="700")
            )
            det_text = item["detail"] or f"Quadrant {idx + 1}"
            det_lines = _wrap_lines(det_text, width=max(16, int((cell_w - 24.0) / 7.2)), max_lines=4)
            parts.append(
                _svg_multiline_text(
                    qx + cell_w / 2.0,
                    qy + 34.0 + (cell_h - 34.0) / 2.0,
                    det_lines,
                    fill=pal["text"],
                    font_size=11.5,
                    font_weight="400",
                )
            )

        parts.append("</g>")
        return "\n".join(parts)

    @staticmethod
    def _render_timeline(
        items: List[Dict[str, Any]],
        w: int,
        top: float,
        body_h: float,
        pal: Dict[str, Any],
    ) -> str:
        n = max(2, min(len(items), 8))
        shown = items[:n]
        pad_x = 68.0
        track_y = top + body_h / 2.0
        x_start = pad_x
        x_end = w - pad_x

        parts: List[str] = ['<g class="diagram-timeline">']
        # Central horizontal track arrow
        parts.append(
            f'<line x1="{x_start - 20.0:.1f}" y1="{track_y:.1f}" x2="{x_end + 24.0:.1f}" y2="{track_y:.1f}" '
            f'stroke="{_esc(pal["arrow"])}" stroke-width="3.2" marker-end="url(#mw-arrow)"/>'
        )

        step_x = (x_end - x_start) / max(1, n - 1)
        card_w = min(172.0, max(106.0, step_x * 1.15))
        card_h = min(92.0, body_h * 0.34)
        stem_h = 26.0

        for idx, item in enumerate(shown):
            mx = x_start + idx * step_x
            fill, fg = _series_color(pal, idx)
            above = (idx % 2) == 0

            # Stem line & milestone circle
            stem_y2 = track_y - stem_h if above else track_y + stem_h
            parts.append(
                f'<line x1="{mx:.1f}" y1="{track_y:.1f}" x2="{mx:.1f}" y2="{stem_y2:.1f}" '
                f'stroke="{_esc(fill)}" stroke-width="2.2"/>'
                f'<circle cx="{mx:.1f}" cy="{track_y:.1f}" r="11" fill="{_esc(fill)}" '
                f'stroke="{_esc(pal["bg"])}" stroke-width="2.5"/>'
                f'<text x="{mx:.1f}" y="{track_y:.1f}" fill="{_esc(fg)}" '
                f'font-family="DejaVu Sans, Arial, sans-serif" font-size="10" font-weight="700" '
                f'text-anchor="middle" dominant-baseline="central">{idx + 1}</text>'
            )

            # Callout card clamped horizontally inside canvas
            cx_card = max(20.0 + card_w / 2.0, min(w - 20.0 - card_w / 2.0, mx))
            card_y = (stem_y2 - card_h) if above else stem_y2
            parts.append(
                f'<rect x="{cx_card - card_w / 2.0:.1f}" y="{card_y:.1f}" width="{card_w:.1f}" '
                f'height="{card_h:.1f}" rx="8" fill="{_esc(pal["surface"])}" '
                f'stroke="{_esc(fill)}" stroke-width="1.8" filter="url(#mw-shadow)"/>'
            )
            badge = item["date"] or item["label"]
            detail = item["detail"] if not item["date"] else f"{item['label']} — {item['detail']}".strip(" —")
            parts.append(
                _svg_multiline_text(
                    cx_card,
                    card_y + (22.0 if detail else card_h / 2.0),
                    _wrap_lines(badge, width=max(10, int(card_w / 8.5)), max_lines=1),
                    fill=fill,
                    font_size=12.0,
                    font_weight="700",
                )
            )
            if detail:
                parts.append(
                    _svg_multiline_text(
                        cx_card,
                        card_y + 24.0 + (card_h - 24.0) / 2.0,
                        _wrap_lines(detail, width=max(12, int((card_w - 14.0) / 7.0)), max_lines=3),
                        fill=pal["text"],
                        font_size=10.5,
                        font_weight="400",
                    )
                )

        parts.append("</g>")
        return "\n".join(parts)

    # ------------------------------------------------------------------
    # Vector SVG, 600-DPI PNG (`pHYs`), Slide & DOCX `<asvg:svgBlip>` Export
    # ------------------------------------------------------------------

    @classmethod
    def export_svg(cls, svg_or_spec: Union[str, SmartDiagramSpec], output_path: str) -> str:
        """Atomically save a Smart Diagram as a UTF-8 `.svg` file."""
        svg_str = cls.render_spec(svg_or_spec) if isinstance(svg_or_spec, SmartDiagramSpec) else str(svg_or_spec)
        ET.fromstring(svg_str.encode("utf-8"))
        abs_out = os.path.abspath(output_path)
        atomic_write_bytes(abs_out, svg_str.encode("utf-8"))
        return abs_out

    @classmethod
    def export_png_600dpi(
        cls,
        svg_or_spec: Union[str, SmartDiagramSpec],
        output_path: str,
        dpi: int = 600,
    ) -> str:
        """Rasterize a Smart Diagram SVG into a crisp 600-DPI PNG guaranteed to contain a `pHYs` chunk."""
        svg_str = cls.render_spec(svg_or_spec) if isinstance(svg_or_spec, SmartDiagramSpec) else str(svg_or_spec)
        root = ET.fromstring(svg_str.encode("utf-8"))
        try:
            dpi_f = float(dpi) if not isinstance(dpi, bool) else 600.0
            target_dpi = max(72, min(1200, int(dpi_f))) if math.isfinite(dpi_f) else 600
        except (ValueError, TypeError, OverflowError) as exc:
            log_suppressed(_logger, f"Invalid Smart Diagram DPI {dpi!r}; defaulting to 600", exc)
            target_dpi = 600
        abs_out = os.path.abspath(output_path)

        png_bytes: Optional[bytes] = None
        tmp_ctx: Optional[tempfile.TemporaryDirectory] = None
        try:
            tmp_ctx = tempfile.TemporaryDirectory(prefix="mw_smart_diag_")
            svg_tmp = os.path.join(tmp_ctx.name, "diagram.svg")
            png_tmp = os.path.join(tmp_ctx.name, "diagram.png")
            with open(svg_tmp, "wb") as fh:
                fh.write(svg_str.encode("utf-8"))

            try:
                from multiwriter.docx_engine.svg_vector import rasterize_svg_to_png

                if rasterize_svg_to_png(svg_tmp, png_tmp, dpi=target_dpi) and os.path.isfile(png_tmp):
                    with open(png_tmp, "rb") as pf:
                        cand = pf.read()
                    if cand.startswith(_PNG_MAGIC) and len(cand) >= 64:
                        png_bytes = cand
            except Exception as exc:
                log_suppressed(_logger, "svg_vector.rasterize_svg_to_png unavailable for Smart Diagram PNG", exc)
        except Exception as exc:
            log_suppressed(_logger, "Smart Diagram temporary PNG staging failed", exc)
        finally:
            if tmp_ctx is not None:
                try:
                    tmp_ctx.cleanup()
                except OSError as exc:
                    log_suppressed(_logger, "Failed cleaning Smart Diagram temp dir", exc)

        if png_bytes is None:
            def _safe_svg_px(raw_attr: Any, default_px: int) -> int:
                try:
                    cleaned = re.sub(
                        r"(?:px|pt|mm|cm|in)$", "", str(raw_attr or "").strip(), flags=re.IGNORECASE
                    ).strip()
                    fv = float(cleaned)
                    if not math.isfinite(fv) or fv <= 0.0:
                        return default_px
                    return max(1, min(16384, int(fv)))
                except (ValueError, TypeError, OverflowError) as exc:
                    log_suppressed(_logger, f"Invalid fallback SVG dimension {raw_attr!r}", exc)
                    return default_px

            w = _safe_svg_px(root.attrib.get("width", "840"), 840)
            h = _safe_svg_px(root.attrib.get("height", "480"), 480)
            png_bytes = _fallback_pure_png(w, h, dpi=target_dpi)

        # Guarantee PNG `pHYs` metadata chunk matches exact target DPI (e.g. 600 DPI -> 23622 ppm)
        png_with_phys = _ensure_png_phys_chunk(png_bytes, dpi=target_dpi)
        atomic_write_bytes(abs_out, png_with_phys)
        return abs_out

    @classmethod
    def save_slide_asset(
        cls,
        svg_or_spec: Union[str, SmartDiagramSpec],
        out_dir: str,
        stem: str = "smart_diagram",
        dpi: int = 600,
    ) -> Dict[str, str]:
        """Write paired `.svg` + 600-DPI `.png` assets for native `<asvg:svgBlip>` slide/DOCX embedding."""
        safe_stem = re.sub(r"[^A-Za-z0-9_\-]+", "_", str(stem or "smart_diagram")).strip("_") or "smart_diagram"
        os.makedirs(out_dir, exist_ok=True)
        svg_path = os.path.join(out_dir, f"{safe_stem}.svg")
        png_path = os.path.join(out_dir, f"{safe_stem}.png")
        cls.export_svg(svg_or_spec, svg_path)
        cls.export_png_600dpi(svg_or_spec, png_path, dpi=dpi)
        return {"svg_path": os.path.abspath(svg_path), "png_path": os.path.abspath(png_path)}

    @classmethod
    def embed_in_docx_run(
        cls,
        run: Any,
        svg_or_spec: Union[str, SmartDiagramSpec],
        width_inches: float = 6.0,
        dpi: int = 600,
    ) -> bool:
        """Embed a Smart Diagram in a `python-docx` run as 600-DPI PNG + native `<asvg:svgBlip>` SVG."""
        svg_str = cls.render_spec(svg_or_spec) if isinstance(svg_or_spec, SmartDiagramSpec) else str(svg_or_spec)
        with tempfile.TemporaryDirectory(prefix="mw_smart_docx_") as td:
            assets = cls.save_slide_asset(svg_str, td, stem="smart_diagram", dpi=dpi)
            from multiwriter.docx_engine.svg_vector import embed_svg_blip_in_docx_run

            return bool(
                embed_svg_blip_in_docx_run(
                    run,
                    assets["svg_path"],
                    assets["png_path"],
                    width_inches=float(width_inches),
                )
            )


def render_smart_diagram(
    diagram_type: str,
    items: Optional[Sequence[Union[str, Dict[str, Any]]]] = None,
    *,
    title: str = "",
    subtitle: str = "",
    palette: str = "okabe_ito",
    width: int = 840,
    height: int = 480,
    axis_x: Optional[Tuple[str, str]] = None,
    axis_y: Optional[Tuple[str, str]] = None,
    intersections: Optional[Dict[str, str]] = None,
) -> str:
    """Convenience function rendering any of the 7 Smart Diagram families into vector SVG."""
    return SmartDiagramEngine.render_svg(
        diagram_type,
        items=items,
        title=title,
        subtitle=subtitle,
        palette=palette,
        width=width,
        height=height,
        axis_x=axis_x,
        axis_y=axis_y,
        intersections=intersections,
    )


def export_smart_diagram_png(
    svg_or_spec: Union[str, SmartDiagramSpec],
    output_path: str,
    dpi: int = 600,
) -> str:
    """Convenience function exporting a Smart Diagram SVG/spec to a 600-DPI PNG with `pHYs`."""
    return SmartDiagramEngine.export_png_600dpi(svg_or_spec, output_path, dpi=dpi)


def list_smart_diagram_types() -> List[Dict[str, Any]]:
    """Return metadata for all 7 supported Smart Diagram families."""
    return SmartDiagramEngine.list_diagram_types()


__all__ = [
    "DIAGRAM_METADATA",
    "DIAGRAM_TYPES",
    "PALETTES",
    "SVG_NS",
    "SmartDiagramEngine",
    "SmartDiagramSpec",
    "export_smart_diagram_png",
    "list_smart_diagram_types",
    "render_smart_diagram",
]
