"""
Multi-Writer — Schematica: SmartArt Visual Gallery (Pure-Python Vector SVG)
==============================================================================
Module:       multi_writer.export.flowsketch_smartart
Layer:        Exporters — Schematica (Publication Vector Diagrams)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (dataclasses, html, math, re, typing,
              xml.etree.ElementTree); multi_writer.core.logging_utils

Purpose:
    Converts Markdown bullet-outline text into 9 publication-grade,
    zoom-infinite vector SVG SmartArt diagrams completely offline with 4
    colorblind-aware publication palettes (`okabe_ito`, `viridis`,
    `academic_navy`, `monochrome`):
      1. `chevron_process`   — Interlocking chevron arrows with numbered badges
      2. `circular_cycle`    — Circular node ring with curved SVG arc arrows
      3. `pyramid`           — Stacked proportional triangle/trapezoid tiers
      4. `inverted_funnel`   — Attrition/discovery funnel with proportional tiers
      5. `venn_diagram`      — Overlapping translucent 2-set & 3-set Venn circles
      6. `matrix_2x2`        — Styled 2x2 quadrant / SWOT matrix with accents
      7. `radial_hub`        — Central hub with radial spoke nodes & connectors
      8. `concentric_target` — Concentric target rings with leader callouts
      9. `pillar_cards`      — Vertical accent-bar SmartArt pillar/list cards

Security & Rootless Invariants:
    - Strictly offline, rootless, pure-stdlib: zero external binaries, zero
      network calls, and zero dynamic code evaluation.
    - Every emitted SVG strips illegal XML 1.0 control bytes and lone UTF-16
      surrogates, XSS-escapes all text/attributes (`html.escape(..., quote=True)`),
      and passes a fail-closed `xml.etree.ElementTree.fromstring()` check.
    - Width and height viewBox bounds are clamped (`480..2400` / `200..2400`).

Key Exports:
    - `SMARTART_PALETTES`, `SMARTART_LAYOUT_SPECS`, `SmartArtItem`
    - `parse_smartart_outline`, `list_smartart_layouts`,
      `list_smartart_palettes`, `render_smartart_svg`
"""

from __future__ import annotations

import html
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from ..core.logging_utils import get_logger

_logger = get_logger("export.flowsketch_smartart")

SVG_NS = "http://www.w3.org/2000/svg"
FONT_FAMILY = (
    "DejaVu Sans, Liberation Sans, -apple-system, BlinkMacSystemFont, "
    "Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
)

# XML 1.0 illegal control chars (excluding TAB 0x09, LF 0x0A, CR 0x0D)
_INVALID_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f]")
_METRIC_TAIL_RE = re.compile(
    r"^(?P<head>.+?)\s*(?:\((?P<paren>[^()]{1,24})\)|\[(?P<brack>[^\[\]]{1,24})\])\s*$"
)
_NUMERIC_EXTRACT_RE = re.compile(r"(\d[\d,]*(?:\.\d+)?)")


# ---------------------------------------------------------------------------
# Publication Color Palettes (4 Curated Palettes)
# ---------------------------------------------------------------------------

SMARTART_PALETTES: Dict[str, Dict[str, Any]] = {
    "okabe_ito": {
        "name": "Okabe-Ito (Colorblind-Safe)",
        "bg": "#FFFFFF",
        "surface": "#F8FAFC",
        "border": "#CBD5E1",
        "title": "#0F172A",
        "text": "#1E293B",
        "muted": "#475569",
        "connector": "#475569",
        "colors": (
            "#0072B2",  # Blue
            "#E69F00",  # Orange
            "#009E73",  # Bluish green
            "#CC79A7",  # Reddish purple
            "#56B4E9",  # Sky blue
            "#D55E00",  # Vermillion
            "#F0E442",  # Yellow
            "#334155",  # Charcoal slate
        ),
    },
    "viridis": {
        "name": "Viridis (Perceptually Uniform)",
        "bg": "#FFFFFF",
        "surface": "#F8FAFC",
        "border": "#CBD5E1",
        "title": "#140B29",
        "text": "#1E293B",
        "muted": "#475569",
        "connector": "#3B528B",
        "colors": (
            "#440154",
            "#3B528B",
            "#21918C",
            "#5EC962",
            "#FDE725",
            "#482878",
            "#2C728E",
            "#90D743",
        ),
    },
    "academic_navy": {
        "name": "Academic Navy (Journal Print)",
        "bg": "#FFFFFF",
        "surface": "#F8FAFC",
        "border": "#CBD5E1",
        "title": "#0F2942",
        "text": "#1E293B",
        "muted": "#4A5568",
        "connector": "#2C5282",
        "colors": (
            "#1B365D",
            "#2B6CB0",
            "#0F766E",
            "#B45309",
            "#5B21B6",
            "#2C5282",
            "#9B2C2C",
            "#475569",
        ),
    },
    "monochrome": {
        "name": "Monochrome (Grayscale Print)",
        "bg": "#FFFFFF",
        "surface": "#F9FAFB",
        "border": "#D1D5DB",
        "title": "#111827",
        "text": "#1F2937",
        "muted": "#4B5563",
        "connector": "#374151",
        "colors": (
            "#111827",
            "#374151",
            "#4B5563",
            "#6B7280",
            "#9CA3AF",
            "#1F2937",
            "#52525B",
            "#D1D5DB",
        ),
    },
}


SMARTART_LAYOUT_SPECS: Dict[str, Dict[str, str]] = {
    "chevron_process": {
        "id": "chevron_process",
        "name": "Chevron Process",
        "category": "process",
        "description": "Interlocking chevron arrows with numbered badges for linear multi-stage workflows.",
    },
    "circular_cycle": {
        "id": "circular_cycle",
        "name": "Circular Cycle",
        "category": "cycle",
        "description": "Circular ring of nodes linked by curved SVG arc arrows for iterative feedback loops.",
    },
    "pyramid": {
        "id": "pyramid",
        "name": "Proportional Pyramid",
        "category": "hierarchy",
        "description": "Stacked proportional triangle and trapezoid tiers for hierarchical taxonomies.",
    },
    "inverted_funnel": {
        "id": "inverted_funnel",
        "name": "Inverted Attrition Funnel",
        "category": "funnel",
        "description": "Discovery/attrition funnel with proportional trapezoid tiers, counts, and retention flow.",
    },
    "venn_diagram": {
        "id": "venn_diagram",
        "name": "Venn Diagram (2-Set & 3-Set)",
        "category": "relationship",
        "description": "Overlapping translucent 2-set or 3-set Venn circles with explicit intersection labels.",
    },
    "matrix_2x2": {
        "id": "matrix_2x2",
        "name": "2x2 Quadrant / SWOT Matrix",
        "category": "matrix",
        "description": "Styled 2x2 grid with colored corner accents, quadrant badges, and axis labels.",
    },
    "radial_hub": {
        "id": "radial_hub",
        "name": "Radial Hub & Spokes",
        "category": "relationship",
        "description": "Central hub circle with evenly distributed radial spoke nodes and connecting lines.",
    },
    "concentric_target": {
        "id": "concentric_target",
        "name": "Concentric Target Rings",
        "category": "hierarchy",
        "description": "Concentric bull's-eye target rings with collision-free horizontal leader callouts.",
    },
    "pillar_cards": {
        "id": "pillar_cards",
        "name": "Pillar Accent Cards",
        "category": "list",
        "description": "Vertical accent-bar SmartArt pillar cards with vector badges, headers, and bullet points.",
    },
}


# ---------------------------------------------------------------------------
# Data Model & Outline Parser
# ---------------------------------------------------------------------------


@dataclass
class SmartArtItem:
    """Normalized SmartArt node parsed from simple bullet-outline text or dicts."""

    title: str
    subtitle: str = ""
    children: List[str] = field(default_factory=list)
    metric: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "title": self.title,
            "subtitle": self.subtitle,
            "children": list(self.children),
            "metric": self.metric,
        }


def _strip_xml_ctrl(text: Any) -> str:
    s = str(text if text is not None else "")
    s = re.sub(r"[\ud800-\udfff]", "\ufffd", s)
    return _INVALID_XML_CTRL_RE.sub("", s)


def _esc(text: Any) -> str:
    """Strictly XML/HTML-escape text for safe embedding inside SVG elements and attributes."""
    return html.escape(_strip_xml_ctrl(text), quote=True)


def _strip_inline_md(s: str) -> str:
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"__([^_]+)__", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    return s.strip()


def _split_title_subtitle_metric(raw_line: str) -> Tuple[str, str, str]:
    """Parse optional `Title: Subtitle` or `Title | Subtitle` and trailing `(metric)`/`[metric]`."""
    text = _strip_inline_md(_strip_xml_ctrl(raw_line)).strip()
    metric = ""
    m_met = _METRIC_TAIL_RE.match(text)
    if m_met:
        cand = (m_met.group("paren") or m_met.group("brack") or "").strip()
        # Treat as metric if it contains a digit or n=/% symbol
        if any(ch.isdigit() for ch in cand) or "%" in cand or cand.lower().startswith("n="):
            metric = cand
            text = m_met.group("head").strip()

    subtitle = ""
    if " | " in text:
        head, tail = text.split(" | ", 1)
        text, subtitle = head.strip(), tail.strip()
    elif ": " in text:
        head, tail = text.split(": ", 1)
        if len(head.strip()) <= 44 and tail.strip():
            text, subtitle = head.strip(), tail.strip()

    # Check metric inside title if not found at tail
    if not metric:
        m_met2 = _METRIC_TAIL_RE.match(text)
        if m_met2:
            cand2 = (m_met2.group("paren") or m_met2.group("brack") or "").strip()
            if any(ch.isdigit() for ch in cand2) or "%" in cand2:
                metric = cand2
                text = m_met2.group("head").strip()

    return text or "Item", subtitle, metric


def parse_smartart_outline(text: str) -> List[SmartArtItem]:
    """
    Parse simple bullet-outline text into a list of `SmartArtItem` nodes.

    Supported formats:
      - Unordered bullets (`- `, `* `, `+ `) and numbered lists (`1. `, `1) `)
      - Indented sub-bullets (`  - Sub-point`) attached to the preceding top-level item
      - Inline `Title: Subtitle` or `Title | Subtitle` syntax
      - Trailing numeric badges like `Screened Cohorts (n=1,200)` or `Filtered [420]`
      - Plain non-bulleted lines (treated as top-level items)
    """
    raw = _strip_xml_ctrl(text).replace("\r\n", "\n").replace("\r", "\n")
    items: List[SmartArtItem] = []
    min_top_indent: Optional[int] = None
    has_bullet_lines = any(
        re.match(r"^\s*(?:[-*+]|\d+[.)])\s+\S", ln) for ln in raw.splitlines()
    )

    for raw_line in raw.splitlines():
        if not raw_line.strip():
            continue
        stripped = raw_line.strip()
        if stripped.startswith("<!--") and stripped.endswith("-->"):
            continue
        # Skip declarative SmartArt metadata lines such as `@layout: pillar_cards`, `@palette: okabe_ito`, `@label: ...`
        if re.match(r"^@[a-zA-Z_][a-zA-Z0-9_-]*\s*:", stripped):
            continue
        if stripped.startswith("#"):
            # Skip single-# diagram title header when bullet items follow; otherwise treat headings as items
            if has_bullet_lines and stripped.startswith("# ") and not stripped.startswith("##"):
                continue
            clean_h = stripped.lstrip("#").strip()
            if clean_h:
                t, sub, met = _split_title_subtitle_metric(clean_h)
                items.append(SmartArtItem(title=t, subtitle=sub, metric=met))
            continue

        expanded = raw_line.replace("\t", "  ")
        indent = len(expanded) - len(expanded.lstrip(" "))
        content = expanded.lstrip(" ")

        m_bullet = re.match(r"^(?:[-*+]|\d+[.)])\s+(.*)$", content)
        is_bullet = bool(m_bullet)
        body = _strip_inline_md(m_bullet.group(1).strip() if m_bullet else content.strip())
        if not body:
            continue

        if min_top_indent is None:
            min_top_indent = indent

        is_child = items and (indent >= min_top_indent + 2)
        if is_child:
            items[-1].children.append(body)
        else:
            if indent < min_top_indent and is_bullet:
                min_top_indent = indent
            t, sub, met = _split_title_subtitle_metric(body)
            items.append(SmartArtItem(title=t, subtitle=sub, metric=met))

    return items


def _coerce_items(outline_or_items: Union[str, Sequence[Any]]) -> List[SmartArtItem]:
    if isinstance(outline_or_items, str):
        items = parse_smartart_outline(outline_or_items)
    elif isinstance(outline_or_items, Sequence):
        items = []
        for elem in outline_or_items:
            if isinstance(elem, SmartArtItem):
                items.append(elem)
            elif isinstance(elem, dict):
                t = _strip_xml_ctrl(elem.get("title") or elem.get("label") or "Item").strip() or "Item"
                sub = _strip_xml_ctrl(elem.get("subtitle") or elem.get("description") or "").strip()
                met = _strip_xml_ctrl(elem.get("metric") or elem.get("count") or elem.get("value") or "").strip()
                raw_ch = elem.get("children") or elem.get("bullets") or []
                ch = [_strip_xml_ctrl(c).strip() for c in raw_ch if _strip_xml_ctrl(c).strip()] if isinstance(raw_ch, (list, tuple)) else []
                items.append(SmartArtItem(title=t, subtitle=sub, children=ch, metric=met))
            else:
                t, sub, met = _split_title_subtitle_metric(str(elem))
                items.append(SmartArtItem(title=t, subtitle=sub, metric=met))
    else:
        raise TypeError("outline_or_items must be an outline string or a sequence of items.")

    if not items:
        return [
            SmartArtItem(title="Stage 1", subtitle="Outline item"),
            SmartArtItem(title="Stage 2", subtitle="Outline item"),
            SmartArtItem(title="Stage 3", subtitle="Outline item"),
        ]
    return items


# ---------------------------------------------------------------------------
# Color & Typography Utilities
# ---------------------------------------------------------------------------


def _hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return (15, 23, 42)
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return (15, 23, 42)


def _contrast_text(hex_color: str) -> str:
    """Choose dark slate or crisp white text using WCAG 2.1 relative luminance."""
    r, g, b = _hex_to_rgb(hex_color)

    # Piecewise sRGB gamma-expansion (IEC 61966-2-1) before ITU-R BT.709 luminance weighting.
    def _lin(v: int) -> float:
        c = v / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    lum = 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)
    return "#0F172A" if lum > 0.44 else "#FFFFFF"


def _tint_hex(hex_color: str, white_mix: float = 0.88) -> str:
    """Blend a hex color toward white for soft card backgrounds."""
    r, g, b = _hex_to_rgb(hex_color)
    m = max(0.0, min(1.0, float(white_mix)))
    nr = int(round(r * (1.0 - m) + 255.0 * m))
    ng = int(round(g * (1.0 - m) + 255.0 * m))
    nb = int(round(b * (1.0 - m) + 255.0 * m))
    return f"#{nr:02X}{ng:02X}{nb:02X}"


def _wrap_text(text: str, max_chars: int, max_lines: int = 3) -> List[str]:
    clean = re.sub(r"\s+", " ", _strip_xml_ctrl(text)).strip()
    if not clean:
        return []
    limit = max(6, int(max_chars))
    words = clean.split(" ")
    lines: List[str] = []
    cur = ""
    for w in words:
        if len(w) > limit and not cur:
            lines.append(w[: max(3, limit - 1)] + "…")
            continue
        cand = f"{cur} {w}".strip() if cur else w
        if len(cand) <= limit:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = w[: max(3, limit - 1)] + "…" if len(w) > limit else w
        if len(lines) >= max_lines:
            cur = ""
            break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    if len(lines) == max_lines and len(" ".join(lines)) < len(clean) - 2:
        last = lines[-1]
        if not last.endswith("…"):
            lines[-1] = (last[: max(1, limit - 1)].rstrip() + "…")
    return lines


def _svg_text_block(
    lines: Sequence[str],
    x: float,
    y: float,
    *,
    font_size: float = 13.0,
    line_height: float = 1.25,
    fill: str = "#0F172A",
    font_weight: str = "400",
    anchor: str = "middle",
    vertical_center: bool = True,
) -> str:
    if not lines:
        return ""
    step = font_size * line_height
    if vertical_center:
        # Shift baseline by +0.35em so multi-line <tspan> blocks center visually on y
        # without relying on dominant-baseline (inconsistently supported in vector converters).
        start_y = y - ((len(lines) - 1) * step) / 2.0 + (font_size * 0.35)
    else:
        start_y = y
    parts: List[str] = [
        f'<text x="{x:.1f}" y="{start_y:.1f}" text-anchor="{anchor}" '
        f'font-family="{FONT_FAMILY}" font-size="{font_size:.1f}" '
        f'font-weight="{font_weight}" fill="{fill}">'
    ]
    for idx, ln in enumerate(lines):
        if idx == 0:
            parts.append(f'<tspan x="{x:.1f}" dy="0">{_esc(ln)}</tspan>')
        else:
            parts.append(f'<tspan x="{x:.1f}" dy="{step:.1f}">{_esc(ln)}</tspan>')
    parts.append("</text>")
    return "".join(parts)


def _parse_numeric_metric(item: SmartArtItem) -> Optional[float]:
    for src in (item.metric, item.subtitle, item.title):
        if not src:
            continue
        m = _NUMERIC_EXTRACT_RE.search(src)
        if m:
            try:
                val = float(m.group(1).replace(",", ""))
                if val > 0:
                    return val
            except ValueError:
                continue
    return None


# ---------------------------------------------------------------------------
# SVG Envelope & Layout Renderers (All 9 SmartArt Layouts)
# ---------------------------------------------------------------------------


def _wrap_svg(
    body: str,
    width: int,
    height: int,
    palette: Dict[str, Any],
    *,
    title: str = "",
    layout_id: str = "",
    extra_defs: str = "",
) -> str:
    title_block = ""
    if title.strip():
        title_block = (
            f'<text x="{width / 2:.1f}" y="38.0" text-anchor="middle" '
            f'font-family="{FONT_FAMILY}" font-size="20" font-weight="700" '
            f'fill="{palette["title"]}">{_esc(title.strip())}</text>'
            f'<line x1="{width * 0.36:.1f}" y1="49.0" x2="{width * 0.64:.1f}" y2="49.0" '
            f'stroke="{palette["colors"][0]}" stroke-width="2.2" stroke-linecap="round"/>'
        )
    accessible_title = title.strip() or SMARTART_LAYOUT_SPECS.get(layout_id, {}).get("name", "Schematica Diagram")
    svg = (
        f'<svg xmlns="{SVG_NS}" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" '
        f'data-flowsketch-layout="{_esc(layout_id)}">'
        f"<title>{_esc(accessible_title)}</title>"
        f"<defs>{extra_defs}</defs>"
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="12" fill="{palette["bg"]}"/>'
        f"{title_block}"
        f"{body}"
        f"</svg>"
    )
    # Fail-closed XML well-formedness self-check
    ET.fromstring(svg)
    return svg


def _render_chevron_process(
    items: List[SmartArtItem], palette: Dict[str, Any], title: str, width: int, height: Optional[int]
) -> str:
    colors = palette["colors"]
    n = max(1, min(len(items), 8))
    used = items[:n]
    top_y = 72.0 if title.strip() else 36.0
    h = int(height or (300 if title.strip() else 260))
    margin_x = 34.0
    avail_w = width - 2 * margin_x
    arrow_depth = min(28.0, avail_w / (n * 4.5))
    gap = 6.0
    step_w = (avail_w - gap * (n - 1)) / n
    chev_h = min(158.0, h - top_y - 40.0)
    cy = top_y + chev_h / 2.0

    elems: List[str] = []
    for i, item in enumerate(used):
        col = colors[i % len(colors)]
        fg = _contrast_text(col)
        x0 = margin_x + i * (step_w + gap)
        x1 = x0 + step_w
        notch = arrow_depth if i > 0 else 0.0
        tip = arrow_depth * 0.95

        if i == 0:
            pts = [
                (x0, top_y),
                (x1 - tip, top_y),
                (x1, cy),
                (x1 - tip, top_y + chev_h),
                (x0, top_y + chev_h),
            ]
        else:
            pts = [
                (x0, top_y),
                (x1 - tip, top_y),
                (x1, cy),
                (x1 - tip, top_y + chev_h),
                (x0, top_y + chev_h),
                (x0 + notch, cy),
            ]
        pts_str = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
        elems.append(
            f'<polygon points="{pts_str}" fill="{col}" stroke="{palette["bg"]}" '
            f'stroke-width="2" stroke-linejoin="round"/>'
        )

        cx = x0 + notch * 0.5 + (step_w - notch * 0.5 - tip * 0.45) / 2.0
        badge_y = top_y + 26.0
        elems.append(
            f'<circle cx="{cx:.1f}" cy="{badge_y:.1f}" r="14" fill="{palette["bg"]}" '
            f'fill-opacity="0.92" stroke="{col}" stroke-width="2"/>'
        )
        elems.append(
            f'<text x="{cx:.1f}" y="{badge_y + 4.5:.1f}" text-anchor="middle" '
            f'font-family="{FONT_FAMILY}" font-size="12" font-weight="700" fill="{col}">{i + 1}</text>'
        )

        max_c = max(9, int((step_w - notch - tip * 0.5) / 7.5))
        t_lines = _wrap_text(item.title, max_c, max_lines=2)
        elems.append(
            _svg_text_block(
                t_lines, cx, top_y + 66.0, font_size=13.5, fill=fg, font_weight="700"
            )
        )
        sub_txt = item.subtitle or (item.children[0] if item.children else item.metric)
        if sub_txt:
            s_lines = _wrap_text(sub_txt, max_c + 2, max_lines=3)
            elems.append(
                _svg_text_block(
                    s_lines, cx, top_y + 114.0, font_size=11.0, fill=fg, font_weight="400"
                )
            )

    return _wrap_svg("".join(elems), width, h, palette, title=title, layout_id="chevron_process")


def _render_circular_cycle(
    items: List[SmartArtItem], palette: Dict[str, Any], title: str, width: int, height: Optional[int]
) -> str:
    colors = palette["colors"]
    n = max(2, min(len(items), 8))
    used = items[:n] if len(items) >= 2 else [items[0], SmartArtItem(title="Iterate", subtitle="Refine")]
    h = int(height or 540)
    cx = width / 2.0
    cy = (h + (56.0 if title.strip() else 16.0)) / 2.0
    ring_r = min(width, h - 80) * 0.34
    node_rx = min(84.0, max(56.0, (2.0 * math.pi * ring_r) / (n * 2.55)))
    node_ry = min(44.0, node_rx * 0.62)

    defs = (
        f'<marker id="fs-cycle-arrow" viewBox="0 0 10 10" refX="8.5" refY="5" '
        f'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        f'<path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="{palette["connector"]}"/>'
        f"</marker>"
    )

    elems: List[str] = []
    # Subtle dashed guide ring + central badge
    elems.append(
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{ring_r:.1f}" fill="none" '
        f'stroke="{palette["border"]}" stroke-width="1.5" stroke-dasharray="4 5"/>'
    )
    center_r = max(44.0, ring_r * 0.36)
    elems.append(
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{center_r:.1f}" fill="{palette["surface"]}" '
        f'stroke="{colors[0]}" stroke-width="2.2"/>'
    )
    center_lbl = _wrap_text(title.strip() or "Cycle", 12, max_lines=2)
    elems.append(
        _svg_text_block(center_lbl, cx, cy, font_size=12.5, fill=palette["title"], font_weight="700")
    )

    angles = [-math.pi / 2.0 + (2.0 * math.pi * i) / n for i in range(n)]
    # Curved SVG arc arrows between consecutive nodes
    ang_pad = min(0.36, (math.pi / n) * 0.42)
    for i in range(n):
        a0 = angles[i] + ang_pad
        a1 = angles[(i + 1) % n] - ang_pad
        if a1 <= a0:
            a1 += 2.0 * math.pi
        sx = cx + ring_r * math.cos(a0)
        sy = cy + ring_r * math.sin(a0)
        ex = cx + ring_r * math.cos(a1)
        ey = cy + ring_r * math.sin(a1)
        large_arc = 1 if (a1 - a0) > math.pi else 0
        elems.append(
            f'<path d="M {sx:.1f} {sy:.1f} A {ring_r:.1f} {ring_r:.1f} 0 {large_arc} 1 {ex:.1f} {ey:.1f}" '
            f'fill="none" stroke="{palette["connector"]}" stroke-width="2.6" '
            f'marker-end="url(#fs-cycle-arrow)"/>'
        )

    # Nodes
    for i, item in enumerate(used):
        col = colors[i % len(colors)]
        fg = _contrast_text(col)
        nx = cx + ring_r * math.cos(angles[i])
        ny = cy + ring_r * math.sin(angles[i])
        rx = node_rx
        ry = node_ry
        elems.append(
            f'<rect x="{nx - rx:.1f}" y="{ny - ry:.1f}" width="{rx * 2:.1f}" height="{ry * 2:.1f}" '
            f'rx="14" fill="{col}" stroke="{palette["bg"]}" stroke-width="2.5"/>'
        )
        max_c = max(10, int((rx * 1.8) / 7.2))
        t_lines = _wrap_text(item.title, max_c, max_lines=2)
        sub = item.subtitle or (item.children[0] if item.children else "")
        if sub:
            elems.append(
                _svg_text_block(t_lines, nx, ny - 10.0, font_size=12.5, fill=fg, font_weight="700")
            )
            elems.append(
                _svg_text_block(
                    _wrap_text(sub, max_c + 2, max_lines=1),
                    nx,
                    ny + 16.0,
                    font_size=10.0,
                    fill=fg,
                    font_weight="400",
                )
            )
        else:
            elems.append(
                _svg_text_block(t_lines, nx, ny, font_size=12.5, fill=fg, font_weight="700")
            )

    return _wrap_svg("".join(elems), width, h, palette, title=title, layout_id="circular_cycle", extra_defs=defs)


def _render_pyramid(
    items: List[SmartArtItem], palette: Dict[str, Any], title: str, width: int, height: Optional[int]
) -> str:
    colors = palette["colors"]
    n = max(2, min(len(items), 7))
    used = items[:n] if len(items) >= 2 else [items[0], SmartArtItem(title="Foundation")]
    h = int(height or max(440, 110 + n * 74))
    top_y = 76.0 if title.strip() else 36.0
    bot_y = h - 34.0
    pyr_h = bot_y - top_y
    gap = 5.0
    tier_h = (pyr_h - gap * (n - 1)) / n

    # Place pyramid slightly left when subtitles/children exist for clean right-side descriptions
    has_details = any(it.subtitle or it.children or it.metric for it in used)
    cx = width * (0.37 if has_details else 0.50)
    base_half_w = min(width * (0.29 if has_details else 0.40), 330.0)

    elems: List[str] = []
    for i, item in enumerate(used):
        col = colors[i % len(colors)]
        fg = _contrast_text(col)
        y0 = top_y + i * (tier_h + gap)
        y1 = y0 + tier_h
        frac_top = (y0 - top_y) / pyr_h
        frac_bot = (y1 - top_y) / pyr_h
        hw_top = base_half_w * frac_top
        hw_bot = base_half_w * frac_bot

        if i == 0:
            pts = [(cx, y0), (cx + hw_bot, y1), (cx - hw_bot, y1)]
        else:
            pts = [(cx - hw_top, y0), (cx + hw_top, y0), (cx + hw_bot, y1), (cx - hw_bot, y1)]
        pts_str = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
        elems.append(
            f'<polygon points="{pts_str}" fill="{col}" stroke="{palette["bg"]}" '
            f'stroke-width="2" stroke-linejoin="round"/>'
        )

        mid_y = (y0 + y1) / 2.0 + (tier_h * 0.14 if i == 0 else 0.0)
        avail_chars = max(8, int((hw_bot * 1.45) / 7.5))
        t_lines = _wrap_text(item.title, avail_chars, max_lines=2)
        elems.append(
            _svg_text_block(
                t_lines, cx, mid_y, font_size=12.5 if i > 0 else 11.5, fill=fg, font_weight="700"
            )
        )

        if has_details:
            edge_x = cx + (hw_top + hw_bot) / 2.0 + 6.0
            card_x = cx + base_half_w + 32.0
            card_w = max(160.0, width - card_x - 28.0)
            elems.append(
                f'<line x1="{edge_x:.1f}" y1="{(y0 + y1) / 2.0:.1f}" '
                f'x2="{card_x:.1f}" y2="{(y0 + y1) / 2.0:.1f}" '
                f'stroke="{col}" stroke-width="1.8" stroke-dasharray="3 3"/>'
            )
            elems.append(
                f'<rect x="{card_x:.1f}" y="{y0 + 2:.1f}" width="{card_w:.1f}" '
                f'height="{max(28.0, tier_h - 4):.1f}" rx="8" fill="{_tint_hex(col, 0.90)}" '
                f'stroke="{col}" stroke-width="1.4"/>'
            )
            detail_parts = [p for p in (item.metric, item.subtitle, "; ".join(item.children[:2])) if p]
            detail_txt = " — ".join(detail_parts) if detail_parts else item.title
            d_lines = _wrap_text(detail_txt, max(16, int(card_w / 7.2)), max_lines=2)
            elems.append(
                _svg_text_block(
                    d_lines,
                    card_x + 12.0,
                    (y0 + y1) / 2.0,
                    font_size=11.5,
                    fill=palette["text"],
                    font_weight="500",
                    anchor="start",
                )
            )

    return _wrap_svg("".join(elems), width, h, palette, title=title, layout_id="pyramid")


def _render_inverted_funnel(
    items: List[SmartArtItem], palette: Dict[str, Any], title: str, width: int, height: Optional[int]
) -> str:
    colors = palette["colors"]
    n = max(2, min(len(items), 8))
    used = items[:n] if len(items) >= 2 else [items[0], SmartArtItem(title="Retained", metric="50%")]
    h = int(height or max(440, 110 + n * 70))
    top_y = 76.0 if title.strip() else 36.0
    bot_y = h - 36.0
    funnel_h = bot_y - top_y
    gap = 6.0
    tier_h = (funnel_h - gap * (n - 1)) / n

    cx = width * 0.44
    max_half_w = min(width * 0.36, 330.0)
    min_half_w = max(58.0, max_half_w * 0.24)

    # Use parsed numeric counts proportionally when monotonically tapering, else smooth linear taper
    nums = [_parse_numeric_metric(it) for it in used]
    if all(v is not None for v in nums) and nums[0] and nums[0] > 0:
        max_val = max(v for v in nums if v is not None)
        ratios = [max(0.24, min(1.0, (v or 0.0) / max_val)) for v in nums]
    else:
        ratios = [1.0 - (0.72 * i / max(1, n)) for i in range(n)]

    elems: List[str] = []
    for i, item in enumerate(used):
        col = colors[i % len(colors)]
        fg = _contrast_text(col)
        y0 = top_y + i * (tier_h + gap)
        y1 = y0 + tier_h
        hw_top = max(min_half_w, max_half_w * ratios[i])
        next_ratio = ratios[i + 1] if (i + 1 < n) else max(0.20, ratios[i] * 0.72)
        hw_bot = max(min_half_w * 0.85, max_half_w * min(ratios[i], next_ratio))

        pts = [(cx - hw_top, y0), (cx + hw_top, y0), (cx + hw_bot, y1), (cx - hw_bot, y1)]
        pts_str = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
        elems.append(
            f'<polygon points="{pts_str}" fill="{col}" stroke="{palette["bg"]}" '
            f'stroke-width="2" stroke-linejoin="round"/>'
        )
        mid_y = (y0 + y1) / 2.0
        avail_c = max(10, int((hw_bot * 1.75) / 7.4))
        t_lines = _wrap_text(item.title, avail_c, max_lines=2)
        elems.append(
            _svg_text_block(t_lines, cx, mid_y, font_size=13.0, fill=fg, font_weight="700")
        )

        # Right-hand metric & retention pill
        badge_x = cx + max_half_w + 26.0
        badge_w = max(130.0, width - badge_x - 24.0)
        edge_x = cx + (hw_top + hw_bot) / 2.0 + 4.0
        elems.append(
            f'<line x1="{edge_x:.1f}" y1="{mid_y:.1f}" x2="{badge_x:.1f}" y2="{mid_y:.1f}" '
            f'stroke="{col}" stroke-width="1.6"/>'
        )
        elems.append(
            f'<rect x="{badge_x:.1f}" y="{y0 + 5:.1f}" width="{badge_w:.1f}" '
            f'height="{max(26.0, tier_h - 10):.1f}" rx="8" fill="{_tint_hex(col, 0.90)}" '
            f'stroke="{col}" stroke-width="1.4"/>'
        )
        metric_str = item.metric or (f"Step {i + 1}" if not item.subtitle else item.subtitle)
        extra_str = item.subtitle if (item.metric and item.subtitle) else (item.children[0] if item.children else "")
        if extra_str:
            elems.append(
                _svg_text_block(
                    _wrap_text(metric_str, max(14, int(badge_w / 7.6)), max_lines=1),
                    badge_x + 12.0,
                    mid_y - 8.0,
                    font_size=12.0,
                    fill=palette["title"],
                    font_weight="700",
                    anchor="start",
                )
            )
            elems.append(
                _svg_text_block(
                    _wrap_text(extra_str, max(16, int(badge_w / 6.8)), max_lines=1),
                    badge_x + 12.0,
                    mid_y + 10.0,
                    font_size=10.5,
                    fill=palette["muted"],
                    font_weight="400",
                    anchor="start",
                )
            )
        else:
            elems.append(
                _svg_text_block(
                    _wrap_text(metric_str, max(15, int(badge_w / 7.5)), max_lines=2),
                    badge_x + 12.0,
                    mid_y,
                    font_size=12.0,
                    fill=palette["title"],
                    font_weight="700",
                    anchor="start",
                )
            )

    return _wrap_svg("".join(elems), width, h, palette, title=title, layout_id="inverted_funnel")


def _render_venn_diagram(
    items: List[SmartArtItem], palette: Dict[str, Any], title: str, width: int, height: Optional[int]
) -> str:
    colors = palette["colors"]
    # Extract optional explicit intersection/overlap label if supplied as a dedicated item
    set_items: List[SmartArtItem] = []
    explicit_center = ""
    for it in items:
        low_t = it.title.lower()
        if any(k in low_t for k in ("overlap", "intersect", "shared", "common", "consensus")) and len(set_items) >= 2:
            explicit_center = it.subtitle or (it.children[0] if it.children else it.title)
        else:
            set_items.append(it)

    if len(set_items) < 2:
        set_items = (set_items + [SmartArtItem(title="Set B", subtitle="Distinct elements")])[:2]

    is_three = len(set_items) >= 3
    used = set_items[:3] if is_three else set_items[:2]
    h = int(height or (540 if is_three else 440))
    cx = width / 2.0
    cy = (h + (54.0 if title.strip() else 12.0)) / 2.0

    elems: List[str] = []
    if not is_three:
        # 2-Set Overlapping Venn
        r = min(width * 0.21, (h - 110) * 0.42)
        dx = r * 0.56
        centers = [(cx - dx, cy), (cx + dx, cy)]
        label_offsets = [(-r * 0.40, 0.0), (r * 0.40, 0.0)]
        for i, (px, py) in enumerate(centers):
            col = colors[i % len(colors)]
            elems.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{r:.1f}" '
                f'fill="{col}" fill-opacity="0.30" stroke="{col}" stroke-width="3"/>'
            )
        for i, item in enumerate(used):
            px, py = centers[i]
            ox, oy = label_offsets[i]
            lx, ly = px + ox, py + oy
            elems.append(
                _svg_text_block(
                    _wrap_text(item.title, 15, max_lines=2),
                    lx,
                    ly - 14.0,
                    font_size=14.5,
                    fill=palette["title"],
                    font_weight="700",
                )
            )
            detail = item.subtitle or (", ".join(item.children[:2])) or item.metric
            if detail:
                elems.append(
                    _svg_text_block(
                        _wrap_text(detail, 17, max_lines=3),
                        lx,
                        ly + 18.0,
                        font_size=11.0,
                        fill=palette["text"],
                        font_weight="400",
                    )
                )
        inter_label = explicit_center or "A ∩ B"
        inter_lines = _wrap_text(inter_label, 18, max_lines=2)
        max_len = max((len(ln) for ln in inter_lines), default=5)
        pill_w = min(r * 1.25, max(124.0, max_len * 7.6 + 24.0))
        pill_h = 46.0 if len(inter_lines) > 1 else 36.0
        elems.append(
            f'<rect x="{cx - pill_w / 2.0:.1f}" y="{cy - pill_h / 2.0:.1f}" '
            f'width="{pill_w:.1f}" height="{pill_h:.1f}" rx="10" '
            f'fill="{palette["bg"]}" fill-opacity="0.88" stroke="{palette["border"]}" stroke-width="1.2"/>'
        )
        elems.append(
            _svg_text_block(
                inter_lines,
                cx,
                cy,
                font_size=12.0,
                fill=palette["title"],
                font_weight="700",
            )
        )
    else:
        # 3-Set Equilateral Overlapping Venn
        r = min(width * 0.175, (h - 110) * 0.32)
        d = r * 0.56
        centers = [
            (cx, cy - d * 0.92),                             # Top
            (cx - d * 0.96, cy + d * 0.68),                  # Bottom-left
            (cx + d * 0.96, cy + d * 0.68),                  # Bottom-right
        ]
        label_pos = [
            (cx, cy - d * 0.92 - r * 0.36),
            (cx - d * 0.96 - r * 0.36, cy + d * 0.68 + r * 0.24),
            (cx + d * 0.96 + r * 0.36, cy + d * 0.68 + r * 0.24),
        ]
        for i, (px, py) in enumerate(centers):
            col = colors[i % len(colors)]
            elems.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{r:.1f}" '
                f'fill="{col}" fill-opacity="0.28" stroke="{col}" stroke-width="3"/>'
            )
        for i, item in enumerate(used):
            lx, ly = label_pos[i]
            elems.append(
                _svg_text_block(
                    _wrap_text(item.title, 14, max_lines=2),
                    lx,
                    ly - 8.0,
                    font_size=13.5,
                    fill=palette["title"],
                    font_weight="700",
                )
            )
            detail = item.subtitle or (", ".join(item.children[:2])) or item.metric
            if detail:
                elems.append(
                    _svg_text_block(
                        _wrap_text(detail, 16, max_lines=2),
                        lx,
                        ly + 18.0,
                        font_size=10.5,
                        fill=palette["text"],
                        font_weight="400",
                    )
                )
        # Pairwise intersection markers
        pairs = [
            ((centers[0][0] + centers[1][0]) / 2.0 - 12.0, (centers[0][1] + centers[1][1]) / 2.0 - 6.0, "1 ∩ 2"),
            ((centers[0][0] + centers[2][0]) / 2.0 + 12.0, (centers[0][1] + centers[2][1]) / 2.0 - 6.0, "1 ∩ 3"),
            ((centers[1][0] + centers[2][0]) / 2.0, (centers[1][1] + centers[2][1]) / 2.0 + 26.0, "2 ∩ 3"),
        ]
        for px, py, plbl in pairs:
            elems.append(
                _svg_text_block([plbl], px, py, font_size=10.5, fill=palette["muted"], font_weight="700")
            )
        # Triple center intersection pill
        center_y = cy + d * 0.14
        inter_label = explicit_center or "All 3"
        elems.append(
            f'<rect x="{cx - 46:.1f}" y="{center_y - 18:.1f}" width="92" height="36" rx="9" '
            f'fill="{palette["bg"]}" fill-opacity="0.90" stroke="{palette["title"]}" stroke-width="1.3"/>'
        )
        elems.append(
            _svg_text_block(
                _wrap_text(inter_label, 12, max_lines=2),
                cx,
                center_y,
                font_size=11.5,
                fill=palette["title"],
                font_weight="700",
            )
        )

    return _wrap_svg("".join(elems), width, h, palette, title=title, layout_id="venn_diagram")


def _render_matrix_2x2(
    items: List[SmartArtItem], palette: Dict[str, Any], title: str, width: int, height: Optional[int]
) -> str:
    colors = palette["colors"]
    # Extract optional X-Axis / Y-Axis directives if present
    x_axis = "External / Dimension X →"
    y_axis = "↑ Internal / Dimension Y"
    quads: List[SmartArtItem] = []
    for it in items:
        low = it.title.lower()
        if low in ("x-axis", "x axis", "xaxis") and it.subtitle:
            x_axis = it.subtitle
        elif low in ("y-axis", "y axis", "yaxis") and it.subtitle:
            y_axis = it.subtitle
        else:
            quads.append(it)
    defaults = [
        SmartArtItem(title="Strengths"),
        SmartArtItem(title="Weaknesses"),
        SmartArtItem(title="Opportunities"),
        SmartArtItem(title="Threats"),
    ]
    while len(quads) < 4:
        quads.append(defaults[len(quads)])
    quads = quads[:4]

    h = int(height or 540)
    top_y = 78.0 if title.strip() else 36.0
    left_x = 64.0
    right_pad = 34.0
    bottom_pad = 50.0
    gap = 14.0
    grid_w = width - left_x - right_pad
    grid_h = h - top_y - bottom_pad
    cell_w = (grid_w - gap) / 2.0
    cell_h = (grid_h - gap) / 2.0

    elems: List[str] = []
    # Axis labels
    y_mid = top_y + grid_h / 2.0
    elems.append(
        f'<text x="26.0" y="{y_mid:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 26.0 {y_mid:.1f})" '
        f'font-family="{FONT_FAMILY}" font-size="12.5" font-weight="700" '
        f'fill="{palette["muted"]}">{_esc(y_axis)}</text>'
    )
    elems.append(
        f'<text x="{left_x + grid_w / 2.0:.1f}" y="{h - 18.0:.1f}" text-anchor="middle" '
        f'font-family="{FONT_FAMILY}" font-size="12.5" font-weight="700" '
        f'fill="{palette["muted"]}">{_esc(x_axis)}</text>'
    )

    # 2x2 Quadrant Cards with colored corner accents
    positions = [
        (left_x, top_y, "Q1"),
        (left_x + cell_w + gap, top_y, "Q2"),
        (left_x, top_y + cell_h + gap, "Q3"),
        (left_x + cell_w + gap, top_y + cell_h + gap, "Q4"),
    ]
    for idx, ((qx, qy, qtag), item) in enumerate(zip(positions, quads)):
        col = colors[idx % len(colors)]
        fg = _contrast_text(col)
        bg_tint = _tint_hex(col, 0.92)
        elems.append(
            f'<rect x="{qx:.1f}" y="{qy:.1f}" width="{cell_w:.1f}" height="{cell_h:.1f}" '
            f'rx="12" fill="{bg_tint}" stroke="{col}" stroke-width="2"/>'
        )
        # Top accent stripe & corner wedge
        elems.append(
            f'<path d="M {qx + 12:.1f} {qy:.1f} H {qx + cell_w - 12:.1f} '
            f'Q {qx + cell_w:.1f} {qy:.1f} {qx + cell_w:.1f} {qy + 12:.1f} '
            f'V {qy + 38:.1f} H {qx:.1f} V {qy + 12:.1f} '
            f'Q {qx:.1f} {qy:.1f} {qx + 12:.1f} {qy:.1f} Z" fill="{col}"/>'
        )
        # Corner badge
        elems.append(
            f'<rect x="{qx + cell_w - 44:.1f}" y="{qy + 8:.1f}" width="32" height="22" '
            f'rx="6" fill="{palette["bg"]}" fill-opacity="0.90"/>'
        )
        elems.append(
            f'<text x="{qx + cell_w - 28:.1f}" y="{qy + 23.0:.1f}" text-anchor="middle" '
            f'font-family="{FONT_FAMILY}" font-size="11" font-weight="700" fill="{col}">{qtag}</text>'
        )
        # Quadrant Title
        elems.append(
            _svg_text_block(
                _wrap_text(item.title, max(14, int((cell_w - 64) / 8.0)), max_lines=1),
                qx + 16.0,
                qy + 20.0,
                font_size=14.0,
                fill=fg,
                font_weight="700",
                anchor="start",
            )
        )
        # Bullets / subtitle inside quadrant
        body_lines: List[str] = []
        if item.subtitle:
            body_lines.append(item.subtitle)
        for ch in item.children[:5]:
            body_lines.append(f"• {ch}")
        if not body_lines and item.metric:
            body_lines.append(item.metric)
        cur_y = qy + 60.0
        max_c = max(20, int((cell_w - 32) / 6.9))
        for btxt in body_lines:
            wrapped = _wrap_text(btxt, max_c, max_lines=2)
            for wln in wrapped:
                if cur_y > qy + cell_h - 14.0:
                    break
                elems.append(
                    f'<text x="{qx + 16.0:.1f}" y="{cur_y:.1f}" text-anchor="start" '
                    f'font-family="{FONT_FAMILY}" font-size="12.0" fill="{palette["text"]}">'
                    f"{_esc(wln)}</text>"
                )
                cur_y += 18.0
            cur_y += 4.0

    return _wrap_svg("".join(elems), width, h, palette, title=title, layout_id="matrix_2x2")


def _render_radial_hub(
    items: List[SmartArtItem], palette: Dict[str, Any], title: str, width: int, height: Optional[int]
) -> str:
    colors = palette["colors"]
    if len(items) >= 2:
        hub_item = items[0]
        spokes = items[1:9]
    else:
        hub_item = SmartArtItem(title=title.strip() or items[0].title, subtitle=items[0].subtitle)
        spokes = [SmartArtItem(title=ch) for ch in items[0].children[:8]] or [
            SmartArtItem(title="Node A"),
            SmartArtItem(title="Node B"),
            SmartArtItem(title="Node C"),
        ]

    h = int(height or 540)
    cx = width / 2.0
    cy = (h + (54.0 if title.strip() else 14.0)) / 2.0
    orbit_r = min(width * 0.33, (h - 90) * 0.36)
    hub_r = max(56.0, min(74.0, orbit_r * 0.38))
    spoke_rx = max(62.0, min(88.0, orbit_r * 0.44))
    spoke_ry = 34.0

    elems: List[str] = []
    n = len(spokes)
    angles = [-math.pi / 2.0 + (2.0 * math.pi * i) / n for i in range(n)]

    # Connecting spoke lines first (underneath nodes)
    for i, ang in enumerate(angles):
        col = colors[(i + 1) % len(colors)]
        sx = cx + hub_r * math.cos(ang)
        sy = cy + hub_r * math.sin(ang)
        ex = cx + orbit_r * math.cos(ang)
        ey = cy + orbit_r * math.sin(ang)
        elems.append(
            f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" '
            f'stroke="{col}" stroke-width="3" stroke-linecap="round"/>'
        )
        elems.append(
            f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="4.5" fill="{col}"/>'
        )

    # Central Hub
    hub_col = colors[0]
    hub_fg = _contrast_text(hub_col)
    elems.append(
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{hub_r + 6:.1f}" fill="{_tint_hex(hub_col, 0.82)}"/>'
    )
    elems.append(
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{hub_r:.1f}" fill="{hub_col}" '
        f'stroke="{palette["bg"]}" stroke-width="3"/>'
    )
    elems.append(
        _svg_text_block(
            _wrap_text(hub_item.title, 13, max_lines=3),
            cx,
            cy - (6.0 if hub_item.subtitle else 0.0),
            font_size=13.5,
            fill=hub_fg,
            font_weight="700",
        )
    )
    if hub_item.subtitle:
        elems.append(
            _svg_text_block(
                _wrap_text(hub_item.subtitle, 15, max_lines=1),
                cx,
                cy + 24.0,
                font_size=10.0,
                fill=hub_fg,
                font_weight="400",
            )
        )

    # Spoke Nodes
    for i, (ang, sp) in enumerate(zip(angles, spokes)):
        col = colors[(i + 1) % len(colors)]
        nx = cx + orbit_r * math.cos(ang)
        ny = cy + orbit_r * math.sin(ang)
        elems.append(
            f'<rect x="{nx - spoke_rx:.1f}" y="{ny - spoke_ry:.1f}" '
            f'width="{spoke_rx * 2:.1f}" height="{spoke_ry * 2:.1f}" rx="12" '
            f'fill="{_tint_hex(col, 0.90)}" stroke="{col}" stroke-width="2.4"/>'
        )
        # Left vertical pill accent
        elems.append(
            f'<rect x="{nx - spoke_rx + 5:.1f}" y="{ny - spoke_ry + 8:.1f}" '
            f'width="5" height="{spoke_ry * 2 - 16:.1f}" rx="2.5" fill="{col}"/>'
        )
        max_c = max(12, int((spoke_rx * 1.7) / 7.1))
        sub = sp.subtitle or (sp.children[0] if sp.children else sp.metric)
        elems.append(
            _svg_text_block(
                _wrap_text(sp.title, max_c, max_lines=2),
                nx + 4.0,
                ny - (8.0 if sub else 0.0),
                font_size=12.0,
                fill=palette["title"],
                font_weight="700",
            )
        )
        if sub:
            elems.append(
                _svg_text_block(
                    _wrap_text(sub, max_c + 2, max_lines=1),
                    nx + 4.0,
                    ny + 14.0,
                    font_size=10.0,
                    fill=palette["muted"],
                    font_weight="400",
                )
            )

    return _wrap_svg("".join(elems), width, h, palette, title=title, layout_id="radial_hub")


def _render_concentric_target(
    items: List[SmartArtItem], palette: Dict[str, Any], title: str, width: int, height: Optional[int]
) -> str:
    colors = palette["colors"]
    n = max(2, min(len(items), 7))
    used = items[:n] if len(items) >= 2 else [items[0], SmartArtItem(title="Outer Layer")]
    h = int(height or max(460, 110 + n * 66))
    top_y = 72.0 if title.strip() else 32.0
    cy = top_y + (h - top_y - 24.0) / 2.0
    cx = width * 0.30
    max_r = min(width * 0.24, (h - top_y - 46.0) / 2.0)
    min_r = max(30.0, max_r * 0.24)

    # Outer-to-inner ordering: index 0 is innermost core OR outermost?
    # Draw largest circles first so inner rings sit cleanly on top.
    # Convention: items[0] = Core (innermost) ... items[-1] = Outer ring (outermost).
    radii = [min_r + (max_r - min_r) * (i / max(1, n - 1)) for i in range(n)]

    elems: List[str] = []
    # Draw rings from outermost (n-1) down to innermost (0)
    for i in range(n - 1, -1, -1):
        col = colors[i % len(colors)]
        r = radii[i]
        elems.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" '
            f'fill="{_tint_hex(col, 0.16 if i == 0 else 0.72 - min(0.45, i * 0.08))}" '
            f'stroke="{col}" stroke-width="2.6"/>'
        )

    # Core center label inside ring 0
    core_col = colors[0]
    elems.append(
        _svg_text_block(
            _wrap_text(used[0].title, 10, max_lines=2),
            cx,
            cy,
            font_size=11.0,
            fill=_contrast_text(_tint_hex(core_col, 0.16)),
            font_weight="700",
        )
    )

    # Leader callouts neatly stacked vertically on the right side (zero overlap!)
    callout_x = cx + max_r + 68.0
    callout_w = max(190.0, width - callout_x - 28.0)
    avail_h = h - top_y - 42.0
    slot_h = avail_h / n
    for i, item in enumerate(used):
        col = colors[i % len(colors)]
        r = radii[i]
        # Anchor point on the right-side band of ring i
        band_r = r * 0.55 if i == 0 else (radii[i - 1] + r) / 2.0
        # Spread angles gently from -55 deg to +55 deg
        ang = math.radians(-50.0 + (100.0 * i / max(1, n - 1)))
        ax = cx + band_r * math.cos(ang)
        ay = cy + band_r * math.sin(ang)
        target_y = top_y + 18.0 + slot_h * (i + 0.5)
        elbow_x = cx + max_r + 24.0 + (i % 2) * 14.0

        elems.append(
            f'<polyline points="{ax:.1f},{ay:.1f} {elbow_x:.1f},{target_y:.1f} {callout_x:.1f},{target_y:.1f}" '
            f'fill="none" stroke="{col}" stroke-width="2" stroke-linejoin="round"/>'
        )
        elems.append(
            f'<circle cx="{ax:.1f}" cy="{ay:.1f}" r="4.2" fill="{col}" stroke="{palette["bg"]}" stroke-width="1.5"/>'
        )
        box_h = min(56.0, max(36.0, slot_h - 10.0))
        elems.append(
            f'<rect x="{callout_x:.1f}" y="{target_y - box_h / 2.0:.1f}" width="{callout_w:.1f}" '
            f'height="{box_h:.1f}" rx="8" fill="{_tint_hex(col, 0.91)}" stroke="{col}" stroke-width="1.6"/>'
        )
        elems.append(
            f'<rect x="{callout_x:.1f}" y="{target_y - box_h / 2.0:.1f}" width="6" '
            f'height="{box_h:.1f}" rx="3" fill="{col}"/>'
        )
        max_c = max(18, int((callout_w - 28) / 7.2))
        sub = item.subtitle or (item.children[0] if item.children else item.metric)
        elems.append(
            _svg_text_block(
                _wrap_text(item.title, max_c, max_lines=1),
                callout_x + 16.0,
                target_y - (8.0 if sub else 0.0),
                font_size=12.5,
                fill=palette["title"],
                font_weight="700",
                anchor="start",
            )
        )
        if sub:
            elems.append(
                _svg_text_block(
                    _wrap_text(sub, max_c + 4, max_lines=1),
                    callout_x + 16.0,
                    target_y + 11.0,
                    font_size=10.8,
                    fill=palette["muted"],
                    font_weight="400",
                    anchor="start",
                )
            )

    return _wrap_svg("".join(elems), width, h, palette, title=title, layout_id="concentric_target")


def _render_pillar_cards(
    items: List[SmartArtItem], palette: Dict[str, Any], title: str, width: int, height: Optional[int]
) -> str:
    colors = palette["colors"]
    n = max(1, min(len(items), 6))
    used = items[:n]
    h = int(height or 440)
    top_y = 76.0 if title.strip() else 34.0
    bot_pad = 30.0
    margin_x = 30.0
    gap = 16.0
    card_w = (width - 2 * margin_x - gap * (n - 1)) / n
    card_h = h - top_y - bot_pad
    header_h = 74.0

    # Minimal geometric SVG glyphs cycling cleanly across cards
    glyphs = (
        '<polygon points="0,-9 8,5 -8,5" fill="none" stroke="CURRENT" stroke-width="2"/>',
        '<circle cx="0" cy="0" r="8" fill="none" stroke="CURRENT" stroke-width="2"/>',
        '<rect x="-7" y="-7" width="14" height="14" rx="2" fill="none" stroke="CURRENT" stroke-width="2"/>',
        '<polygon points="0,-9 9,0 0,9 -9,0" fill="none" stroke="CURRENT" stroke-width="2"/>',
        '<polygon points="0,-9 8,-4 8,4 0,9 -8,4 -8,-4" fill="none" stroke="CURRENT" stroke-width="2"/>',
        '<path d="M -8 2 L -2 8 L 9 -6" fill="none" stroke="CURRENT" stroke-width="2.2" stroke-linecap="round"/>',
    )

    elems: List[str] = []
    for i, item in enumerate(used):
        col = colors[i % len(colors)]
        fg = _contrast_text(col)
        x0 = margin_x + i * (card_w + gap)
        # Card container
        elems.append(
            f'<rect x="{x0:.1f}" y="{top_y:.1f}" width="{card_w:.1f}" height="{card_h:.1f}" '
            f'rx="12" fill="{palette["surface"]}" stroke="{palette["border"]}" stroke-width="1.5"/>'
        )
        # Top colored header banner
        elems.append(
            f'<path d="M {x0 + 12:.1f} {top_y:.1f} H {x0 + card_w - 12:.1f} '
            f'Q {x0 + card_w:.1f} {top_y:.1f} {x0 + card_w:.1f} {top_y + 12:.1f} '
            f'V {top_y + header_h:.1f} H {x0:.1f} V {top_y + 12:.1f} '
            f'Q {x0:.1f} {top_y:.1f} {x0 + 12:.1f} {top_y:.1f} Z" fill="{col}"/>'
        )
        # Vertical left accent bar below header
        elems.append(
            f'<rect x="{x0 + 10:.1f}" y="{top_y + header_h + 14:.1f}" width="4.5" '
            f'height="{max(20.0, card_h - header_h - 28):.1f}" rx="2.2" fill="{col}"/>'
        )
        # Geometric icon badge in header
        icon_cx = x0 + card_w / 2.0
        icon_cy = top_y + 22.0
        elems.append(
            f'<circle cx="{icon_cx:.1f}" cy="{icon_cy:.1f}" r="14" '
            f'fill="{palette["bg"]}" fill-opacity="0.92"/>'
        )
        glyph = glyphs[i % len(glyphs)].replace("CURRENT", col)
        elems.append(f'<g transform="translate({icon_cx:.1f},{icon_cy:.1f})">{glyph}</g>')

        # Card header title
        max_hc = max(10, int((card_w - 20) / 7.5))
        elems.append(
            _svg_text_block(
                _wrap_text(item.title, max_hc, max_lines=2),
                icon_cx,
                top_y + 54.0,
                font_size=13.0,
                fill=fg,
                font_weight="700",
            )
        )

        # Card body: metric pill, subtitle, and bullet children
        cur_y = top_y + header_h + 28.0
        text_x = x0 + 24.0
        max_bc = max(12, int((card_w - 34) / 6.8))
        if item.metric:
            elems.append(
                f'<rect x="{text_x:.1f}" y="{cur_y - 12:.1f}" width="{min(card_w - 34, max(54.0, len(item.metric) * 8.0 + 18)):.1f}" '
                f'height="22" rx="6" fill="{_tint_hex(col, 0.85)}"/>'
            )
            elems.append(
                f'<text x="{text_x + 8:.1f}" y="{cur_y + 3:.1f}" font-family="{FONT_FAMILY}" '
                f'font-size="11.5" font-weight="700" fill="{col}">{_esc(item.metric)}</text>'
            )
            cur_y += 28.0

        entries: List[str] = []
        if item.subtitle:
            entries.append(item.subtitle)
        for ch in item.children[:6]:
            entries.append(f"• {ch}")
        if not entries:
            entries.append(f"Pillar {i + 1}")

        for entry in entries:
            for wln in _wrap_text(entry, max_bc, max_lines=8):
                if cur_y > top_y + card_h - 14.0:
                    break
                elems.append(
                    f'<text x="{text_x:.1f}" y="{cur_y:.1f}" text-anchor="start" '
                    f'font-family="{FONT_FAMILY}" font-size="11.8" fill="{palette["text"]}">'
                    f"{_esc(wln)}</text>"
                )
                cur_y += 17.5
            cur_y += 6.0

    return _wrap_svg("".join(elems), width, h, palette, title=title, layout_id="pillar_cards")


_LAYOUT_DISPATCH = {
    "chevron_process": _render_chevron_process,
    "circular_cycle": _render_circular_cycle,
    "pyramid": _render_pyramid,
    "inverted_funnel": _render_inverted_funnel,
    "venn_diagram": _render_venn_diagram,
    "matrix_2x2": _render_matrix_2x2,
    "radial_hub": _render_radial_hub,
    "concentric_target": _render_concentric_target,
    "pillar_cards": _render_pillar_cards,
}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def list_smartart_layouts() -> List[Dict[str, str]]:
    """Return metadata records for all 9 supported Schematica SmartArt SVG layouts."""
    return [dict(spec) for spec in SMARTART_LAYOUT_SPECS.values()]


def list_smartart_palettes() -> List[str]:
    """Return all 4 supported publication color palette identifiers."""
    return list(SMARTART_PALETTES.keys())


def _validate_finite_dimension(val: Any, name: str, lo: int, hi: int) -> int:
    """Validate finite strictly positive canvas dimension (rejecting bool, NaN, Inf, <= 0)."""
    if isinstance(val, bool) or val is None:
        raise ValueError(f"{name} must be a positive finite number, got {val!r}")
    try:
        fv = float(val)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be a positive finite number, got {val!r}") from exc
    if not math.isfinite(fv) or fv <= 0.0:
        raise ValueError(f"{name} must be finite and > 0, got {val!r}")
    return max(lo, min(hi, int(round(fv))))


def render_smartart_svg(
    layout: str,
    outline_or_items: Union[str, Sequence[Any]],
    palette: str = "okabe_ito",
    title: str = "",
    *,
    width: int = 960,
    height: Optional[int] = None,
) -> str:
    """
    Render a publication-ready, self-contained, XSS-escaped vector SVG SmartArt diagram.

    Args:
        layout: One of the 9 canonical layout keys from `list_smartart_layouts()`.
        outline_or_items: Simple bullet-outline text (`str`) or sequence of items/dicts.
        palette: One of `okabe_ito`, `viridis`, `academic_navy`, `monochrome`.
        title: Optional diagram header title rendered above the visual.
        width: Target SVG viewBox width in px (default 960, clamped to 480..2400).
        height: Optional explicit SVG viewBox height (clamped to 200..2400 if provided).

    Returns:
        Well-formed SVG XML string validated via `xml.etree.ElementTree.fromstring()`.
    """
    layout_key = str(layout or "").strip().lower()
    if layout_key not in _LAYOUT_DISPATCH:
        raise ValueError(
            f"Unsupported SmartArt layout {layout!r}. Valid layouts: {', '.join(_LAYOUT_DISPATCH.keys())}"
        )

    pal_key = str(palette or "okabe_ito").strip().lower()
    if pal_key not in SMARTART_PALETTES:
        raise ValueError(
            f"Unsupported SmartArt palette {palette!r}. Valid palettes: {', '.join(SMARTART_PALETTES.keys())}"
        )

    safe_w = _validate_finite_dimension(width, "width", 480, 2400)
    safe_h = _validate_finite_dimension(height, "height", 200, 2400) if height is not None else None
    items = _coerce_items(outline_or_items)
    renderer = _LAYOUT_DISPATCH[layout_key]
    return renderer(items, SMARTART_PALETTES[pal_key], _strip_xml_ctrl(title), safe_w, safe_h)


__all__ = [
    "SMARTART_PALETTES",
    "SMARTART_LAYOUT_SPECS",
    "SmartArtItem",
    "parse_smartart_outline",
    "list_smartart_layouts",
    "list_smartart_palettes",
    "render_smartart_svg",
]
