"""
Multi-Writer — Tableau-Style Publication Visual Analytics Plotter
======================================================================
Module:       multi_writer.data_studio.plotter
Layer:        Data Studio
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib; internal dataset, recovery, stat_engine, table_exporter; optional cairosvg, rsvg-convert, Pillow

Purpose:
    Generates publication-grade offline vector SVG figures and 600-DPI lossless
    PNG exports across 19 chart families (general analytics, biostatistics,
    survival curves, ROC/PR calibration, faceted small multiples, and A/B/C/D
    multi-panel layouts) plus Markdown and Overleaf LaTeX figure snippets.

Key Invariants & Design Notes:
    - Vector-first SVG output with colorblind-safe Okabe-Ito and Viridis
      palettes, physical mm/in dimension resolution at 96 CSS DPI, and explicit
      zero-baseline / negative-bar coordinate clamping so negative values render
      cleanly without invalid negative SVG rect dimensions.
    - 600-DPI PNG export cascades cairosvg -> rsvg-convert -> pure-Python
      Pillow primitive rasterizer (embedding exact pHYs DPI metadata) and uses
      atomic_write / atomic_write_bytes for crash-safe disk output.
    - LaTeX figure generation defaults .svg paths to .pdf for pdflatex/Overleaf
      compatibility and escapes captions via TableExporter.escape_latex(); zero
      eval()/exec() and zero direct PyQt6 imports.
"""

import base64
import math
import html
import io
import os
import re
import shutil
import struct
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zlib
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass, field
from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write, atomic_write_bytes
from ..core.security import PathSecurity
from .dataset import TabularDataset
from .publication_plotter import (
    AnnotationSpec,
    PanelSpec,
    PublicationPlotConfig,
    PublicationPlotterEngine,
    ReferenceLineSpec,
)
from .table_exporter import TableExporter

_logger = get_logger("data_studio.plotter")
_SVG_PATH_TOKEN_RE = re.compile(
    r"[MmLlHhVvAaCcSsQqTtZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
)
_LAYOUT_PRESET_GRID_RE = re.compile(r"^(\d+)\s*[x×]\s*(\d+)")
_SVG_ID_ATTR_RE = re.compile(r'\bid="([^"]+)"')
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _safe_dpi(dpi: Any, default: int = 300) -> int:
    if isinstance(dpi, bool) or dpi is None:
        return default
    try:
        fv = float(dpi)
        if not math.isfinite(fv) or fv <= 0:
            return default
        return max(72, min(1200, int(round(fv))))
    except (TypeError, ValueError, OverflowError):
        return default


def _safe_pos_float(val: Any, default: float, lo: float, hi: float) -> float:
    if isinstance(val, bool) or val is None:
        return default
    try:
        fv = float(val)
        if not math.isfinite(fv) or fv <= 0:
            return default
        return max(lo, min(hi, fv))
    except (TypeError, ValueError, OverflowError):
        return default


_PLOTTER_UNSAFE_SVG_TAGS = frozenset({
    "script", "foreignobject", "iframe", "object", "embed", "applet",
    "animate", "set", "animatetransform", "animatemotion", "animatecolor",
    "mpath", "handler", "listener", "meta", "link", "base",
})
_PLOTTER_UNSAFE_CSS_RE = re.compile(r"(?:url\s*\(|@import|expression\s*\(|javascript\s*:)", re.IGNORECASE)
_PLOTTER_SAFE_DATA_IMG_RE = re.compile(
    r"^data:image/(?:png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=\s]+$",
    re.IGNORECASE,
)


def _sanitize_svg_string(svg_text: str) -> str:
    """Rejects DTD/ENTITY declarations and scrubs active script/foreignObject/event/URI vectors via XML AST."""
    s = str(svg_text or "")
    if len(s.encode("utf-8", errors="ignore")) > 25 * 1024 * 1024:
        raise ValueError("SVG input exceeds 25 MiB safety limit.")
    if re.search(r"<!\s*ENTITY\b|<!\s*DOCTYPE[^>]*\[", s, flags=re.IGNORECASE):
        raise ValueError("SVG input containing <!ENTITY> or internal <!DOCTYPE> subset is rejected.")
    # Reject raw DOCTYPE declarations too (prevent XXE/DTD ambiguity)
    if re.search(r"<!\s*DOCTYPE\b", s, flags=re.IGNORECASE):
        raise ValueError("SVG input containing <!DOCTYPE> declaration is rejected.")
    try:
        ET.register_namespace("", "http://www.w3.org/2000/svg")
        ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
        root = ET.fromstring(s.encode("utf-8"))
    except ET.ParseError:
        return s

    def _local(tag: str) -> str:
        return tag.split("}", 1)[-1].lower() if isinstance(tag, str) else ""

    def _href_ok(val: str) -> bool:
        compact = re.sub(r"[\x00-\x20]+", "", str(val or "")).strip()
        if not compact or compact.startswith("#"):
            return True
        return bool(_PLOTTER_SAFE_DATA_IMG_RE.match(compact))

    def _scrub(elem: ET.Element) -> None:
        for child in list(elem):
            if _local(child.tag) in _PLOTTER_UNSAFE_SVG_TAGS:
                elem.remove(child)
            else:
                _scrub(child)
        for attr in list(elem.attrib.keys()):
            aname = _local(attr)
            aval = str(elem.attrib.get(attr, "") or "")
            if aname.startswith("on"):
                del elem.attrib[attr]
            elif aname == "href" and not _href_ok(aval):
                del elem.attrib[attr]
            elif aname == "style" and _PLOTTER_UNSAFE_CSS_RE.search(aval):
                del elem.attrib[attr]

    _scrub(root)
    return ET.tostring(root, encoding="unicode")


def _inject_png_phys_chunk(png_bytes: bytes, dpi: int) -> bytes:
    """Insert or replace a PNG ``pHYs`` chunk encoding exact pixels-per-meter for ``dpi``."""
    if not png_bytes or not png_bytes.startswith(_PNG_SIGNATURE) or len(png_bytes) < 33:
        return png_bytes

    safe_dpi = _safe_dpi(dpi, default=300)
    ppm = max(1, int(round(float(safe_dpi) / 0.0254)))
    phys_data = struct.pack(">IIB", ppm, ppm, 1)
    phys_type = b"pHYs"
    phys_crc = zlib.crc32(phys_type + phys_data) & 0xFFFFFFFF
    phys_chunk = (
        struct.pack(">I", len(phys_data))
        + phys_type
        + phys_data
        + struct.pack(">I", phys_crc)
    )

    out_parts: List[bytes] = [_PNG_SIGNATURE]
    pos = len(_PNG_SIGNATURE)
    total = len(png_bytes)
    inserted = False

    while pos + 12 <= total:
        length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        ctype = png_bytes[pos + 4 : pos + 8]
        chunk_end = pos + 12 + length
        if chunk_end > total:
            return png_bytes
        if ctype == b"pHYs":
            if not inserted:
                out_parts.append(phys_chunk)
                inserted = True
        elif ctype in (b"IDAT", b"IEND") and not inserted:
            out_parts.append(phys_chunk)
            inserted = True
            out_parts.append(png_bytes[pos:chunk_end])
        else:
            out_parts.append(png_bytes[pos:chunk_end])
        pos = chunk_end

    if pos != total or not inserted:
        return png_bytes
    return b"".join(out_parts)


def _ensure_png_dpi_chunk(png_path: str, dpi: int) -> bool:
    """Guarantee that ``png_path`` carries a valid ``pHYs`` chunk matching ``dpi``."""
    try:
        with open(png_path, "rb") as fh:
            raw = fh.read()
        patched = _inject_png_phys_chunk(raw, dpi)
        if patched != raw:
            atomic_write_bytes(png_path, patched)
        return patched.startswith(_PNG_SIGNATURE) and b"pHYs" in patched
    except Exception as exc:
        log_suppressed(_logger, f"Failed ensuring PNG pHYs DPI metadata on {png_path!r}", exc)
        return False

JOURNAL_WIDTH_PRESETS_MM: Dict[str, Tuple[float, float]] = {
    "Single Column (85mm)": (85.0, 65.0),
    "1.5 Column (120mm)": (120.0, 85.0),
    "Double Column (170mm)": (170.0, 120.0),
    "Full Page (180x220mm)": (180.0, 220.0),
}


def resolve_panel_grid(layout_preset: str, panel_count: int) -> Tuple[int, int]:
    """
    Resolves a layout preset ('auto', '1x2', '1x3', '2x1', '2x2', '2x3', '3x2',
    or full UI label such as '2x2 (4-Panel Grid)') into a ``(rows, cols)`` tuple
    guaranteed to accommodate at least ``panel_count`` panels.
    """
    n = max(1, int(panel_count))
    raw = str(layout_preset or "auto").strip().lower().replace("×", "x")
    m = _LAYOUT_PRESET_GRID_RE.match(raw)
    if m:
        preset_rows = max(1, int(m.group(1)))
        preset_cols = max(1, int(m.group(2)))
        rows = max(preset_rows, int(math.ceil(n / float(preset_cols))))
        return rows, preset_cols

    if n == 1:
        return 1, 1
    if n == 2:
        return 1, 2
    if n == 3:
        return 1, 3
    if n == 4:
        return 2, 2
    if n <= 6:
        return 2, 3
    cols = int(math.ceil(math.sqrt(n)))
    rows = int(math.ceil(n / float(cols)))
    return rows, cols
_NAMED_SVG_COLORS: Dict[str, Tuple[int, int, int]] = {
    "white": (255, 255, 255),
    "black": (0, 0, 0),
    "red": (220, 38, 38),
    "blue": (37, 99, 235),
    "green": (22, 163, 74),
    "gray": (100, 116, 139),
    "grey": (100, 116, 139),
    "orange": (234, 88, 12),
    "yellow": (234, 179, 8),
    "purple": (147, 51, 234),
}


@dataclass
class PlotConfig:
    chart_type: str = "bar"  # bar, horizontal_bar, line, area, scatter, histogram, box, pie, donut, heatmap, violin, box_jitter, forest, kaplan_meier, volcano, roc_pr, bland_altman, annotated_heatmap, faceted, multi_panel
    x_col: str = ""
    y_col: Optional[str] = None
    color_col: Optional[str] = None  # Hue / Dimension grouping
    agg_func: str = "sum"  # 'sum', 'mean', 'median', 'count', 'min', 'max'
    title: str = "Visual Analytics"
    x_label: Optional[str] = None
    y_label: Optional[str] = None
    palette: str = "tableau10"
    width: int = 760
    height: int = 440
    show_grid: bool = True
    show_legend: bool = True
    show_labels: bool = False
    show_error_bars: bool = False
    error_col: Optional[str] = None
    significance_brackets: Optional[List[Dict[str, Any]]] = None
    width_mm: Optional[float] = None
    height_mm: Optional[float] = None
    width_in: Optional[float] = None
    height_in: Optional[float] = None
    facet_col: Optional[str] = None
    extra_options: Dict[str, Any] = field(default_factory=dict)


class TableauPlotterEngine:
    """
    Tableau & ggplot2-inspired publication visual analytics plotter.
    Pure offline vector SVG & 600-DPI PNG renderer with colorblind-safe Okabe-Ito & Viridis palettes.
    """

    JOURNAL_WIDTH_PRESETS_MM: Dict[str, Tuple[float, float]] = JOURNAL_WIDTH_PRESETS_MM
    resolve_panel_grid = staticmethod(resolve_panel_grid)

    PALETTES = {
        "okabe_ito": [
            "#E69F00", "#56B4E9", "#009E73", "#F0E442",
            "#0072B2", "#D55E00", "#CC79A7", "#000000"
        ],
        "okabe-ito": [
            "#E69F00", "#56B4E9", "#009E73", "#F0E442",
            "#0072B2", "#D55E00", "#CC79A7", "#000000"
        ],
        "nature": [
            "#E64B35", "#4DBBD5", "#00A087", "#3C5488",
            "#F39B7F", "#8491B4", "#91D1C2", "#DC0000", "#7E6148", "#B09C85"
        ],
        "science": [
            "#3B4992", "#EE0000", "#008B45", "#631879",
            "#008280", "#BB0021", "#5F559B", "#A20056", "#808180", "#1B1919"
        ],
        "bioinformatics": [
            "#0072B2", "#D55E00", "#009E73", "#CC79A7",
            "#E69F00", "#56B4E9", "#3C5488", "#8491B4"
        ],
        "tableau10": [
            "#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f",
            "#edc949", "#af7aa1", "#ff9da7", "#9c755f", "#bab0ab"
        ],
        "viridis": [
            "#440154", "#482878", "#3e4a89", "#31688e", "#26828e",
            "#1f9e89", "#35b779", "#6ece58", "#b5de2b", "#fde725"
        ],
        "sunset": [
            "#f3722c", "#f8961e", "#f9844a", "#f9c74f", "#90be6d",
            "#43aa8b", "#4d908e", "#577590", "#277da1"
        ],
        "emerald": [
            "#059669", "#10b981", "#34d399", "#6ee7b7", "#047857",
            "#065f46", "#022c22"
        ],
        "slate": [
            "#3b82f6", "#6366f1", "#8b5cf6", "#ec4899", "#f43f5e",
            "#06b6d4", "#14b8a6", "#10b981", "#84cc16", "#eab308"
        ]
    }

    @classmethod
    def get_colors(cls, palette_name: str, count: int) -> List[str]:
        key = (palette_name or "tableau10").strip().lower().replace(" ", "_")
        base = cls.PALETTES.get(key, cls.PALETTES["tableau10"])
        colors = []
        for i in range(max(1, count)):
            colors.append(base[i % len(base)])
        return colors[:count]

    @classmethod
    def _resolve_dimensions(cls, config: PlotConfig) -> Tuple[int, int, Optional[str], Optional[str]]:
        """Resolves viewBox (w, h) plus optional physical SVG width/height strings (mm or in)."""
        if config.width_mm is not None and config.height_mm is not None:
            w_mm = _safe_pos_float(config.width_mm, 170.0, 20.0, 1000.0)
            h_mm = _safe_pos_float(config.height_mm, 110.0, 20.0, 1000.0)
            w = max(240, min(4000, int(round(w_mm * 96.0 / 25.4))))
            h = max(180, min(4000, int(round(h_mm * 96.0 / 25.4))))
            return w, h, f"{w_mm:.2f}mm", f"{h_mm:.2f}mm"
        if config.width_in is not None and config.height_in is not None:
            w_in = _safe_pos_float(config.width_in, 6.7, 1.0, 40.0)
            h_in = _safe_pos_float(config.height_in, 4.3, 1.0, 40.0)
            w = max(240, min(4000, int(round(w_in * 96.0))))
            h = max(180, min(4000, int(round(h_in * 96.0))))
            return w, h, f"{w_in:.2f}in", f"{h_in:.2f}in"
        w = int(round(_safe_pos_float(config.width, 760.0, 160.0, 4000.0)))
        h = int(round(_safe_pos_float(config.height, 440.0, 120.0, 4000.0)))
        return w, h, None, None

    @classmethod
    def render_svg(cls, dataset: TabularDataset, config: PlotConfig, backend: str = "auto") -> str:
        """
        Dispatches plot creation based on chart type.
        Routes through ``PublicationPlotterEngine`` (Matplotlib / optional Seaborn)
        whenever Matplotlib is installed unless ``backend="stdlib"`` is explicitly requested.
        """
        use_mpl = (str(backend or "auto").strip().lower() != "stdlib") and PublicationPlotterEngine.is_available()
        if use_mpl:
            try:
                return PublicationPlotterEngine.render_svg(dataset, config)
            except Exception as exc:
                log_suppressed(_logger, "Matplotlib PublicationPlotterEngine failed; falling back to stdlib SVG", exc)

        c_type = (config.chart_type or "bar").strip().lower().replace(" ", "_")
        if c_type == "bar":
            return cls._render_bar_chart(dataset, config)
        elif c_type == "horizontal_bar":
            return cls._render_horizontal_bar(dataset, config)
        elif c_type == "line":
            return cls._render_line_chart(dataset, config)
        elif c_type == "area":
            return cls._render_area_chart(dataset, config)
        elif c_type == "scatter":
            return cls._render_scatter_chart(dataset, config)
        elif c_type == "histogram":
            return cls._render_histogram(dataset, config)
        elif c_type == "box":
            return cls._render_box_plot(dataset, config)
        elif c_type in ("pie", "donut"):
            return cls._render_pie_chart(dataset, config, is_donut=(c_type == "donut"))
        elif c_type == "heatmap":
            return cls._render_heatmap(dataset, config)
        elif c_type in ("violin", "violin_plot"):
            return cls._render_violin_plot(dataset, config)
        elif c_type in ("box_jitter", "box_+_jitter", "box_jitter_plot"):
            return cls._render_box_jitter_plot(dataset, config)
        elif c_type in ("forest", "forest_plot"):
            return cls._render_forest_plot(dataset, config)
        elif c_type in ("kaplan_meier", "kaplan-meier", "survival", "kaplan_meier_survival"):
            return cls._render_kaplan_meier_plot(dataset, config)
        elif c_type in ("volcano", "volcano_plot"):
            return cls._render_volcano_plot(dataset, config)
        elif c_type in ("roc_pr", "roc", "pr", "roc_/_pr", "roc_pr_curve"):
            return cls._render_roc_pr_plot(dataset, config)
        elif c_type in ("bland_altman", "bland-altman", "bland_altman_plot"):
            return cls._render_bland_altman_plot(dataset, config)
        elif c_type in ("annotated_heatmap",):
            return cls._render_annotated_heatmap(dataset, config)
        elif c_type in ("faceted", "small_multiples", "faceted_small_multiples"):
            return cls._render_faceted_small_multiples(dataset, config)
        elif c_type in ("multi_panel", "multi-panel", "multi_panel_figure"):
            return cls._render_auto_multi_panel(dataset, config)
        else:
            return cls._render_bar_chart(dataset, config)

    # -------------------------------------------------------------
    # 1. Bar Chart
    # -------------------------------------------------------------
    @classmethod
    def _render_bar_chart(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h, _, _ = cls._resolve_dimensions(config)
        margin_left, margin_right = 75, 40
        # Reserve vertical headroom above the plot frame for stacked significance brackets
        extra_top = 26 * len(config.significance_brackets or [])
        margin_top, margin_bottom = 55 + min(78, extra_top), 65

        plot_w = w - margin_left - margin_right
        plot_h = h - margin_top - margin_bottom

        x_col = config.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = config.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else x_col)

        # Aggregate data: Group by x_col
        agg_data = dataset.aggregate(x_col, y_col, config.agg_func)
        if not agg_data:
            return cls._empty_svg(w, h, "No data available for Bar Chart")

        categories = list(agg_data.keys())[:25]  # Limit to 25 bars for readability
        values = [agg_data[c] for c in categories]

        # Optional per-category error bars (from config.error_col or auto SD across group rows)
        err_map: Dict[str, float] = {}
        if config.show_error_bars or config.error_col:
            if config.error_col and config.error_col in dataset.columns:
                err_map = dataset.aggregate(x_col, config.error_col, "mean")
            else:
                for cat in categories:
                    sub = dataset.filter_rows(lambda r, c=cat: str(r.get(x_col)) == str(c))
                    gvals = sub.get_numeric_values(y_col)
                    if len(gvals) >= 2:
                        gm = sum(gvals) / len(gvals)
                        err_map[cat] = math.sqrt(sum((v - gm) ** 2 for v in gvals) / (len(gvals) - 1))
                    else:
                        err_map[cat] = 0.0

        # Include +/-error bounds in scale range and anchor zero inside [min_val, max_val]
        # so error whiskers never clip and positive/negative bars share an explicit zero baseline
        val_hi = [v + abs(err_map.get(c, 0.0)) for c, v in zip(categories, values)]
        val_lo = [v - abs(err_map.get(c, 0.0)) for c, v in zip(categories, values)]
        max_val = max(0.0, max(val_hi)) if val_hi else 1.0
        min_val = min(0.0, min(val_lo)) if val_lo else 0.0
        val_range = (max_val - min_val) if (max_val - min_val) > 0 else 1.0
        zero_y = margin_top + plot_h * (max_val / val_range)

        colors = cls.get_colors(config.palette, len(categories))
        bar_slot = plot_w / len(categories)
        bar_w = max(4, bar_slot * 0.7)

        # SVG Generation
        svg_parts = [cls._svg_header(w, h, config.title, config=config)]
        # Background gridlines
        if config.show_grid:
            svg_parts.append(cls._render_y_grid(margin_left, margin_top, plot_w, plot_h, min_val, max_val))

        cat_centers: Dict[str, float] = {}
        # Bars
        for idx, (cat, val) in enumerate(zip(categories, values)):
            x = margin_left + idx * bar_slot + (bar_slot - bar_w) / 2
            cx = x + bar_w / 2
            cat_centers[cat] = cx
            # SVG <rect> requires non-negative height: positive bars rise above zero_y, while
            # negative bars hang downward from zero_y with magnitude norm_h = |val|/val_range*plot_h
            norm_h = (abs(val) / val_range) * plot_h
            if val >= 0:
                y = zero_y - norm_h
            else:
                y = zero_y

            col = colors[idx]
            svg_parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{norm_h:.1f}" '
                f'fill="{col}" rx="3" opacity="0.9">'
                f'<title>{html.escape(cat)}: {val:,.2f}</title></rect>'
            )

            # Error bar whisker clamped to [margin_top, margin_top + plot_h] so extreme SDs stay in-frame
            err = abs(err_map.get(cat, 0.0))
            if err > 0.0:
                y_val = margin_top + plot_h - ((val - min_val) / val_range) * plot_h
                y_top_e = max(margin_top, margin_top + plot_h - ((val + err - min_val) / val_range) * plot_h)
                y_bot_e = min(margin_top + plot_h, margin_top + plot_h - ((val - err - min_val) / val_range) * plot_h)
                cap = min(8.0, bar_w * 0.28)
                svg_parts.append(
                    f'<g class="error-bar" stroke="#0f172a" stroke-width="1.5">'
                    f'<line x1="{cx:.1f}" y1="{y_top_e:.1f}" x2="{cx:.1f}" y2="{y_bot_e:.1f}"/>'
                    f'<line x1="{cx - cap:.1f}" y1="{y_top_e:.1f}" x2="{cx + cap:.1f}" y2="{y_top_e:.1f}"/>'
                    f'<line x1="{cx - cap:.1f}" y1="{y_bot_e:.1f}" x2="{cx + cap:.1f}" y2="{y_bot_e:.1f}"/>'
                    f'</g>'
                )

            # Bar Label: place above positive bars or below negative bars, clamped within safe frame bounds
            if config.show_labels:
                lbl_y = max(margin_top + 10, y - 5) if val >= 0 else min(margin_top + plot_h + 12, y + norm_h + 12)
                svg_parts.append(
                    f'<text x="{cx:.1f}" y="{lbl_y:.1f}" font-size="10" '
                    f'text-anchor="middle" fill="#475569">{val:,.1f}</text>'
                )

            # Category X Label
            lbl_cat = cat if len(cat) <= 12 else cat[:10] + "…"
            rot = ' transform="rotate(-30, ' + f'{cx:.1f}, {margin_top + plot_h + 18})"' if len(cat) > 6 else ""
            svg_parts.append(
                f'<text x="{cx:.1f}" y="{margin_top + plot_h + 18}" font-size="11" '
                f'text-anchor="middle" fill="#64748b"{rot}>{html.escape(lbl_cat)}</text>'
            )

        # Optional Significance Brackets (* / ** / ***)
        if config.significance_brackets:
            svg_parts.append(cls._render_significance_brackets(config.significance_brackets, cat_centers, margin_top - 8))

        # Axis lines & titles (zero baseline + bottom axis)
        svg_parts.append(f'<line x1="{margin_left}" y1="{zero_y:.1f}" x2="{margin_left + plot_w}" y2="{zero_y:.1f}" stroke="#94a3b8" stroke-width="1.5"/>')
        if abs(zero_y - (margin_top + plot_h)) > 1.0:
            svg_parts.append(f'<line x1="{margin_left}" y1="{margin_top + plot_h}" x2="{margin_left + plot_w}" y2="{margin_top + plot_h}" stroke="#cbd5e1" stroke-width="1"/>')
        x_title = config.x_label or x_col
        y_title = config.y_label or f"{config.agg_func.capitalize()}({y_col})"
        svg_parts.append(f'<text x="{margin_left + plot_w/2}" y="{h - 10}" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">{html.escape(x_title)}</text>')
        svg_parts.append(f'<text x="18" y="{margin_top + plot_h/2}" transform="rotate(-90, 18, {margin_top + plot_h/2})" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">{html.escape(y_title)}</text>')
        svg_parts.append('</svg>')
        return "\n".join(svg_parts)

    # -------------------------------------------------------------
    # 2. Horizontal Bar Chart
    # -------------------------------------------------------------
    @classmethod
    def _render_horizontal_bar(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h = config.width, config.height
        margin_left, margin_right = 110, 45
        margin_top, margin_bottom = 50, 45
        plot_w = w - margin_left - margin_right
        plot_h = h - margin_top - margin_bottom

        x_col = config.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = config.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else x_col)

        agg_data = dataset.aggregate(x_col, y_col, config.agg_func)
        categories = list(agg_data.keys())[:15]
        if not categories:
            return cls._empty_svg(w, h, "No data available for Horizontal Bar Chart")
        values = [agg_data[c] for c in categories]
        max_val = max(0.0, max(values))
        min_val = min(0.0, min(values))
        val_range = (max_val - min_val) if (max_val - min_val) > 0 else 1.0
        zero_x = margin_left + ((-min_val) / val_range) * plot_w

        colors = cls.get_colors(config.palette, len(categories))
        slot_h = plot_h / len(categories)
        bar_h = max(6, slot_h * 0.65)

        svg_parts = [cls._svg_header(w, h, config.title)]
        # Vertical grid
        for i in range(5):
            pct = i / 4.0
            gx = margin_left + pct * plot_w
            g_val = min_val + val_range * pct
            svg_parts.append(f'<line x1="{gx:.1f}" y1="{margin_top}" x2="{gx:.1f}" y2="{margin_top + plot_h}" stroke="#e2e8f0" stroke-dasharray="3,3"/>')
            svg_parts.append(f'<text x="{gx:.1f}" y="{margin_top + plot_h + 16}" font-size="10" text-anchor="middle" fill="#94a3b8">{g_val:,.1f}</text>')

        for idx, (cat, val) in enumerate(zip(categories, values)):
            y = margin_top + idx * slot_h + (slot_h - bar_h) / 2
            # Negative horizontal bars shift origin left to zero_x - bw so SVG width remains non-negative
            bw = (abs(val) / val_range) * plot_w
            bx = zero_x if val >= 0 else (zero_x - bw)
            col = colors[idx]

            svg_parts.append(
                f'<rect x="{bx:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{bar_h:.1f}" '
                f'fill="{col}" rx="3" opacity="0.9">'
                f'<title>{html.escape(cat)}: {val:,.2f}</title></rect>'
            )
            cat_short = cat if len(cat) <= 14 else cat[:12] + "…"
            svg_parts.append(
                f'<text x="{margin_left - 8}" y="{y + bar_h/2 + 4:.1f}" font-size="11" '
                f'text-anchor="end" fill="#475569">{html.escape(cat_short)}</text>'
            )
            if config.show_labels:
                # Clamp negative bar label X inside plot area so it never collides with Y-axis category text
                lbl_x = (bx + bw + 6) if val >= 0 else max(margin_left + 4, bx - 6)
                svg_parts.append(
                    f'<text x="{lbl_x:.1f}" y="{y + bar_h/2 + 4:.1f}" font-size="10" '
                    f'fill="#64748b">{val:,.1f}</text>'
                )

        svg_parts.append(f'<line x1="{zero_x:.1f}" y1="{margin_top}" x2="{zero_x:.1f}" y2="{margin_top + plot_h}" stroke="#94a3b8" stroke-width="1.5"/>')
        svg_parts.append('</svg>')
        return "\n".join(svg_parts)

    # -------------------------------------------------------------
    # 3. Line Chart
    # -------------------------------------------------------------
    @classmethod
    def _render_line_chart(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h = config.width, config.height
        margin_left, margin_right = 75, 45
        margin_top, margin_bottom = 55, 65
        plot_w = w - margin_left - margin_right
        plot_h = h - margin_top - margin_bottom

        x_col = config.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = config.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else x_col)

        # Multi-series check if color_col specified
        if config.color_col and config.color_col in dataset.columns and config.color_col != x_col:
            return cls._render_multi_line_chart(dataset, config)

        agg_data = dataset.aggregate(x_col, y_col, config.agg_func)
        categories = list(agg_data.keys())[:30]
        values = [agg_data[c] for c in categories]
        if not values:
            return cls._empty_svg(w, h, "No data for Line Chart")

        max_val = max(values)
        min_val = min(0.0, min(values))
        val_range = (max_val - min_val) if (max_val - min_val) > 0 else 1.0

        step_x = plot_w / (len(categories) - 1 if len(categories) > 1 else 1)
        points = []
        for i, val in enumerate(values):
            px = margin_left + i * step_x
            py = margin_top + plot_h - ((val - min_val) / val_range) * plot_h
            points.append((px, py, categories[i], val))

        svg_parts = [cls._svg_header(w, h, config.title)]
        if config.show_grid:
            svg_parts.append(cls._render_y_grid(margin_left, margin_top, plot_w, plot_h, min_val, max_val))

        # Path definition
        pts_str = " ".join(f"{p[0]:.1f},{p[1]:.1f}" for p in points)
        color = cls.get_colors(config.palette, 1)[0]
        svg_parts.append(f'<polyline points="{pts_str}" fill="none" stroke="{color}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>')

        # Data markers
        for px, py, cat, val in points:
            svg_parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4" fill="#ffffff" stroke="{color}" stroke-width="2"><title>{html.escape(cat)}: {val:,.2f}</title></circle>')
            lbl_cat = cat if len(cat) <= 10 else cat[:8] + "…"
            svg_parts.append(f'<text x="{px:.1f}" y="{margin_top + plot_h + 18}" font-size="10" text-anchor="middle" fill="#64748b">{html.escape(lbl_cat)}</text>')

        svg_parts.append(f'<line x1="{margin_left}" y1="{margin_top + plot_h}" x2="{margin_left + plot_w}" y2="{margin_top + plot_h}" stroke="#94a3b8" stroke-width="1.5"/>')
        svg_parts.append('</svg>')
        return "\n".join(svg_parts)

    @classmethod
    def _render_multi_line_chart(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h = config.width, config.height
        margin_left, margin_right = 75, 140  # Extra right space for legend
        margin_top, margin_bottom = 55, 65
        plot_w = w - margin_left - margin_right
        plot_h = h - margin_top - margin_bottom

        x_col = config.x_col
        y_col = config.y_col or x_col
        hue_col = config.color_col

        # Prefer numeric sort on X labels so values like "2" and "10" order numerically, not lexicographically
        raw_x_vals = list(dict.fromkeys(str(v) for v in dataset.get_column_values(x_col) if v is not None))
        try:
            x_vals = sorted(raw_x_vals, key=lambda s: float(s.replace(",", "")))
        except ValueError:
            x_vals = sorted(raw_x_vals)
        x_vals = x_vals[:30]
        hues = sorted(list(set(str(v) for v in dataset.get_column_values(hue_col) if v is not None)))[:6]

        series_data: Dict[str, Dict[str, float]] = {hue: {} for hue in hues}
        all_vals = []
        for hue in hues:
            sub = dataset.filter_rows(lambda r, h=hue: str(r.get(hue_col)) == h)
            agg = sub.aggregate(x_col, y_col, config.agg_func)
            series_data[hue] = agg
            all_vals.extend(agg.values())

        if not all_vals or not x_vals:
            return cls._empty_svg(w, h, "No data for Multi-Line Chart")

        max_val = max(all_vals)
        min_val = min(0.0, min(all_vals))
        val_range = (max_val - min_val) if (max_val - min_val) > 0 else 1.0
        step_x = plot_w / (len(x_vals) - 1 if len(x_vals) > 1 else 1)

        colors = cls.get_colors(config.palette, len(hues))
        svg_parts = [cls._svg_header(w, h, config.title)]
        if config.show_grid:
            svg_parts.append(cls._render_y_grid(margin_left, margin_top, plot_w, plot_h, min_val, max_val))

        # Render lines per hue without imputing missing (hue, x) points as 0.0
        for h_idx, hue in enumerate(hues):
            col = colors[h_idx]
            pts = []
            for i, xv in enumerate(x_vals):
                if xv not in series_data[hue]:
                    continue
                val = series_data[hue][xv]
                px = margin_left + i * step_x
                py = margin_top + plot_h - ((val - min_val) / val_range) * plot_h
                pts.append((px, py, xv, val))

            if len(pts) >= 2:
                pts_str = " ".join(f"{p[0]:.1f},{p[1]:.1f}" for p in pts)
                svg_parts.append(f'<polyline points="{pts_str}" fill="none" stroke="{col}" stroke-width="2.5"/>')
            for px, py, xv, val in pts:
                svg_parts.append(
                    f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.5" fill="#ffffff" stroke="{col}" stroke-width="2">'
                    f'<title>{html.escape(hue)} ({html.escape(xv)}): {val:,.2f}</title></circle>'
                )
            # Legend item
            leg_y = margin_top + h_idx * 22
            svg_parts.append(f'<rect x="{w - 125}" y="{leg_y}" width="12" height="12" fill="{col}" rx="2"/>')
            svg_parts.append(f'<text x="{w - 105}" y="{leg_y + 10}" font-size="11" fill="#334155">{html.escape(hue[:12])}</text>')

        # X-axis ticks
        tick_step = max(1, len(x_vals) // 10)
        for i, xv in enumerate(x_vals):
            if i % tick_step == 0 or i == len(x_vals) - 1:
                px = margin_left + i * step_x
                lbl_x = xv if len(xv) <= 10 else xv[:8] + "…"
                svg_parts.append(f'<text x="{px:.1f}" y="{margin_top + plot_h + 18}" font-size="10" text-anchor="middle" fill="#64748b">{html.escape(lbl_x)}</text>')
        svg_parts.append(f'<line x1="{margin_left}" y1="{margin_top + plot_h}" x2="{margin_left + plot_w}" y2="{margin_top + plot_h}" stroke="#94a3b8" stroke-width="1.5"/>')

        svg_parts.append('</svg>')
        return "\n".join(svg_parts)

    # -------------------------------------------------------------
    # 4. Area Chart
    # -------------------------------------------------------------
    @classmethod
    def _render_area_chart(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h = config.width, config.height
        margin_left, margin_right = 75, 45
        margin_top, margin_bottom = 55, 65
        plot_w = w - margin_left - margin_right
        plot_h = h - margin_top - margin_bottom

        x_col = config.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = config.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else x_col)

        agg_data = dataset.aggregate(x_col, y_col, config.agg_func)
        categories = list(agg_data.keys())[:30]
        values = [agg_data[c] for c in categories]
        if not values:
            return cls._empty_svg(w, h, "No data for Area Chart")

        max_val = max(values)
        min_val = min(0.0, min(values))
        val_range = (max_val - min_val) if (max_val - min_val) > 0 else 1.0

        step_x = plot_w / (len(categories) - 1 if len(categories) > 1 else 1)
        pts = []
        for i, val in enumerate(values):
            px = margin_left + i * step_x
            py = margin_top + plot_h - ((val - min_val) / val_range) * plot_h
            pts.append((px, py))

        color = cls.get_colors(config.palette, 1)[0]
        svg_parts = [cls._svg_header(w, h, config.title)]
        if config.show_grid:
            svg_parts.append(cls._render_y_grid(margin_left, margin_top, plot_w, plot_h, min_val, max_val))

        # Filled area path
        poly_pts = [f"{pts[0][0]:.1f},{margin_top + plot_h}"]
        poly_pts.extend(f"{p[0]:.1f},{p[1]:.1f}" for p in pts)
        poly_pts.append(f"{pts[-1][0]:.1f},{margin_top + plot_h}")

        svg_parts.append(f'<polygon points="{" ".join(poly_pts)}" fill="{color}" fill-opacity="0.3"/>')
        svg_parts.append(f'<polyline points="{" ".join(f"{p[0]:.1f},{p[1]:.1f}" for p in pts)}" fill="none" stroke="{color}" stroke-width="2.5"/>')
        svg_parts.append('</svg>')
        return "\n".join(svg_parts)

    # -------------------------------------------------------------
    # 5. Scatter Plot
    # -------------------------------------------------------------
    @classmethod
    def _render_scatter_chart(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h = config.width, config.height
        margin_left, margin_right = 75, 45
        margin_top, margin_bottom = 55, 65
        plot_w = w - margin_left - margin_right
        plot_h = h - margin_top - margin_bottom

        x_col = config.x_col
        y_col = config.y_col
        if not x_col or not y_col or x_col not in dataset.columns or y_col not in dataset.columns:
            return cls._empty_svg(w, h, "Valid X and Y columns required for Scatter Plot")

        x_idx = dataset.columns.index(x_col)
        y_idx = dataset.columns.index(y_col)

        def _parse_num(val: Any) -> Optional[float]:
            # Reject bool explicitly because bool subclasses int in Python; strip thousands commas
            if val is None or isinstance(val, bool):
                return None
            try:
                fv = float(str(val).replace(",", "").strip()) if isinstance(val, str) else float(val)
                return fv if math.isfinite(fv) else None
            except (ValueError, TypeError):
                return None

        # Pair-align (x, y) on each row so missing/bad entries never desynchronize coordinates
        is_x_num = dataset.col_types.get(x_col) == "numeric"
        num_pairs: List[Tuple[float, float]] = []
        cat_pairs: List[Tuple[str, float]] = []

        for r in dataset.rows:
            if x_idx >= len(r) or y_idx >= len(r):
                continue
            yv = _parse_num(r[y_idx])
            if yv is None:
                continue
            rx = r[x_idx]
            if rx is None or rx == "":
                continue
            if is_x_num:
                xv = _parse_num(rx)
                if xv is not None:
                    num_pairs.append((xv, yv))
            else:
                cat_pairs.append((str(rx), yv))

        active_ys = [p[1] for p in (num_pairs if is_x_num else cat_pairs)]
        if not active_ys:
            return cls._empty_svg(w, h, "Numeric Y measure required for Scatter Plot")

        color = cls.get_colors(config.palette, 1)[0]
        y_min, y_max = min(active_ys), max(active_ys)
        y_range = (y_max - y_min) if (y_max - y_min) > 0 else 1.0

        svg_parts = [cls._svg_header(w, h, config.title)]
        if config.show_grid:
            svg_parts.append(cls._render_y_grid(margin_left, margin_top, plot_w, plot_h, y_min, y_max))

        if is_x_num:
            x_min = min(p[0] for p in num_pairs)
            x_max = max(p[0] for p in num_pairs)
            x_range = (x_max - x_min) if (x_max - x_min) > 0 else 1.0
            for xv, yv in num_pairs:
                cx = margin_left + ((xv - x_min) / x_range) * plot_w
                cy = margin_top + plot_h - ((yv - y_min) / y_range) * plot_h
                svg_parts.append(
                    f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4.5" fill="{color}" fill-opacity="0.75" '
                    f'stroke="#ffffff" stroke-width="1"><title>({xv:,.2f}, {yv:,.2f})</title></circle>'
                )
            for i in range(5):
                pct = i / 4.0
                tx = margin_left + pct * plot_w
                tv = x_min + pct * (x_max - x_min)
                svg_parts.append(f'<text x="{tx:.1f}" y="{margin_top + plot_h + 18}" font-size="10" text-anchor="middle" fill="#64748b">{tv:,.1f}</text>')
        else:
            cats = list(dict.fromkeys(p[0] for p in cat_pairs))
            cat_map = {c: i for i, c in enumerate(cats)}
            slot_w = plot_w / (len(cats) if cats else 1)
            for c_val, yv in cat_pairs:
                c_idx = cat_map.get(c_val, 0)
                cx = margin_left + c_idx * slot_w + slot_w / 2
                cy = margin_top + plot_h - ((yv - y_min) / y_range) * plot_h
                svg_parts.append(
                    f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="5" fill="{color}" fill-opacity="0.8" '
                    f'stroke="#ffffff" stroke-width="1"><title>{html.escape(c_val)}: {yv:,.2f}</title></circle>'
                )
            for idx, c in enumerate(cats):
                cx = margin_left + idx * slot_w + slot_w / 2
                svg_parts.append(f'<text x="{cx:.1f}" y="{margin_top + plot_h + 18}" font-size="10" text-anchor="middle" fill="#64748b">{html.escape(c[:10])}</text>')

        # Labels
        svg_parts.append(f'<text x="{margin_left + plot_w/2}" y="{h - 10}" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">{html.escape(x_col)}</text>')
        svg_parts.append(f'<text x="18" y="{margin_top + plot_h/2}" transform="rotate(-90, 18, {margin_top + plot_h/2})" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">{html.escape(y_col)}</text>')
        svg_parts.append('</svg>')
        return "\n".join(svg_parts)

    # -------------------------------------------------------------
    # 6. Histogram
    # -------------------------------------------------------------
    @classmethod
    def _render_histogram(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h = config.width, config.height
        margin_left, margin_right = 75, 40
        margin_top, margin_bottom = 55, 65
        plot_w = w - margin_left - margin_right
        plot_h = h - margin_top - margin_bottom

        x_col = config.x_col or (dataset.columns[0] if dataset.columns else "")
        nums = dataset.get_numeric_values(x_col)
        if not nums and config.y_col:
            nums = dataset.get_numeric_values(config.y_col)
            x_col = config.y_col
        if not nums:
            return cls._empty_svg(w, h, "Numeric column required for Histogram")

        # Binning (Sturges' Rule) with overflow/subnormal-safe scaled bin width
        nums = [v for v in nums if math.isfinite(v)]
        if not nums:
            return cls._empty_svg(w, h, "Finite numeric column required for Histogram")
        num_bins = min(20, max(5, int(math.ceil(math.log2(len(nums)) + 1))))
        min_v, max_v = min(nums), max(nums)
        bin_width = (max_v / float(num_bins)) - (min_v / float(num_bins))

        if not math.isfinite(bin_width) or bin_width <= 0.0:
            # Degenerate constant or subnormal span: fold safely into 1 bin without ZeroDivisionError
            num_bins = 1
            bins = [len(nums)]
            bin_width = 0.0
        else:
            bins = [0] * num_bins
            for val in nums:
                raw_ratio = (val / bin_width) - (min_v / bin_width) if not math.isfinite(val - min_v) else ((val - min_v) / bin_width)
                if not math.isfinite(raw_ratio):
                    idx = num_bins - 1 if val >= max_v else 0
                else:
                    idx = int(raw_ratio)
                idx = max(0, min(num_bins - 1, idx))
                bins[idx] += 1

        max_count = max(bins)
        color = cls.get_colors(config.palette, 1)[0]
        slot_w = plot_w / num_bins

        svg_parts = [cls._svg_header(w, h, config.title)]
        if config.show_grid:
            svg_parts.append(cls._render_y_grid(margin_left, margin_top, plot_w, plot_h, 0, max_count))

        for idx, count in enumerate(bins):
            x = margin_left + idx * slot_w
            norm_h = (count / max_count) * plot_h if max_count > 0 else 0
            y = margin_top + plot_h - norm_h
            b_start = min_v + idx * bin_width
            b_end = b_start + bin_width

            svg_parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{slot_w - 2:.1f}" height="{norm_h:.1f}" '
                f'fill="{color}" rx="2" opacity="0.85">'
                f'<title>[{b_start:.1f} - {b_end:.1f}]: {count} items</title></rect>'
            )
            if config.show_labels and count > 0:
                svg_parts.append(f'<text x="{x + slot_w/2:.1f}" y="{y - 4:.1f}" font-size="10" text-anchor="middle" fill="#475569">{count}</text>')

            if idx % 2 == 0:
                svg_parts.append(f'<text x="{x:.1f}" y="{margin_top + plot_h + 16}" font-size="10" text-anchor="middle" fill="#64748b">{b_start:.1f}</text>')

        svg_parts.append('</svg>')
        return "\n".join(svg_parts)

    # -------------------------------------------------------------
    # 7. Box Plot
    # -------------------------------------------------------------
    @classmethod
    def _render_box_plot(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h = config.width, config.height
        margin_left, margin_right = 75, 45
        margin_top, margin_bottom = 55, 65
        plot_w = w - margin_left - margin_right
        plot_h = h - margin_top - margin_bottom

        x_col = config.x_col
        y_col = config.y_col or x_col
        # Group by x_col if categorical, otherwise single box
        groups = {}
        if x_col != y_col and config.x_col in dataset.columns:
            for cat in set(dataset.get_column_values(x_col)):
                if cat is not None:
                    sub = dataset.filter_rows(lambda r, c=cat: str(r.get(x_col)) == str(c))
                    vals = sub.get_numeric_values(y_col)
                    if vals:
                        groups[str(cat)] = sorted(vals)
        else:
            nums = dataset.get_numeric_values(y_col)
            if nums:
                groups[y_col] = sorted(nums)

        if not groups:
            return cls._empty_svg(w, h, "No numeric distribution for Box Plot")

        all_vals = [v for g in groups.values() for v in g]
        min_v, max_v = min(all_vals), max(all_vals)
        val_range = (max_v - min_v) if (max_v - min_v) > 0 else 1.0

        cats = list(groups.keys())[:10]
        slot_w = plot_w / len(cats)
        box_w = min(60, slot_w * 0.5)
        colors = cls.get_colors(config.palette, len(cats))

        svg_parts = [cls._svg_header(w, h, config.title)]
        if config.show_grid:
            svg_parts.append(cls._render_y_grid(margin_left, margin_top, plot_w, plot_h, min_v, max_v))

        for idx, cat in enumerate(cats):
            s = groups[cat]
            n = len(s)
            q1 = s[int(n * 0.25)]
            median = s[int(n * 0.5)]
            q3 = s[int(n * 0.75)]
            iqr = q3 - q1
            # Clamp Tukey 1.5*IQR fences to observed extrema so whiskers never extend past data bounds
            low_whisker = max(s[0], q1 - 1.5 * iqr)
            high_whisker = min(s[-1], q3 + 1.5 * iqr)

            def to_y(val):
                return margin_top + plot_h - ((val - min_v) / val_range) * plot_h

            cx = margin_left + idx * slot_w + slot_w / 2
            y_q1 = to_y(q1)
            y_q3 = to_y(q3)
            y_med = to_y(median)
            y_low = to_y(low_whisker)
            y_high = to_y(high_whisker)

            # Whisker lines
            svg_parts.append(f'<line x1="{cx}" y1="{y_low}" x2="{cx}" y2="{y_high}" stroke="#64748b" stroke-width="1.5" stroke-dasharray="3,3"/>')
            svg_parts.append(f'<line x1="{cx - box_w/3}" y1="{y_low}" x2="{cx + box_w/3}" y2="{y_low}" stroke="#64748b" stroke-width="1.5"/>')
            svg_parts.append(f'<line x1="{cx - box_w/3}" y1="{y_high}" x2="{cx + box_w/3}" y2="{y_high}" stroke="#64748b" stroke-width="1.5"/>')

            # Box (IQR)
            svg_parts.append(
                f'<rect x="{cx - box_w/2:.1f}" y="{y_q3:.1f}" width="{box_w:.1f}" height="{abs(y_q1 - y_q3):.1f}" '
                f'fill="{colors[idx]}" fill-opacity="0.4" stroke="{colors[idx]}" stroke-width="2" rx="2"/>'
            )
            # Median line
            svg_parts.append(f'<line x1="{cx - box_w/2:.1f}" y1="{y_med:.1f}" x2="{cx + box_w/2:.1f}" y2="{y_med:.1f}" stroke="#0f172a" stroke-width="2.5"/>')
            # Label
            svg_parts.append(f'<text x="{cx:.1f}" y="{margin_top + plot_h + 18}" font-size="11" text-anchor="middle" fill="#475569">{html.escape(cat[:10])}</text>')

        svg_parts.append('</svg>')
        return "\n".join(svg_parts)

    # -------------------------------------------------------------
    # 8. Pie / Donut Chart
    # -------------------------------------------------------------
    @classmethod
    def _render_pie_chart(cls, dataset: TabularDataset, config: PlotConfig, is_donut: bool = False) -> str:
        w, h = config.width, config.height
        cx, cy = w / 2 - 40, h / 2 + 10
        radius = min(w, h) * 0.35
        inner_r = radius * 0.55 if is_donut else 0.0

        x_col = config.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = config.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else x_col)

        agg = dataset.aggregate(x_col, y_col, config.agg_func)
        items = sorted(
            [(k, float(v)) for k, v in agg.items() if math.isfinite(float(v)) and float(v) > 0.0],
            key=lambda x: x[1],
            reverse=True,
        )[:8]
        total = sum(v for _, v in items)
        if total <= 0 or not math.isfinite(total):
            return cls._empty_svg(w, h, "Positive total values required for Pie Chart")

        colors = cls.get_colors(config.palette, len(items))
        svg_parts = [cls._svg_header(w, h, config.title)]

        current_angle = 0.0
        for idx, (cat, val) in enumerate(items):
            pct = val / total
            col = colors[idx]
            if len(items) == 1 or pct >= 0.999999:
                # Single 100% wedge: SVG A-arc start==end renders nothing, so draw exact circles
                if inner_r > 0:
                    svg_parts.append(
                        f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{radius:.2f}" fill="{col}" stroke="#ffffff" stroke-width="2">'
                        f'<title>{html.escape(cat)}: {val:,.2f} (100.0%)</title></circle>'
                    )
                    svg_parts.append(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{inner_r:.2f}" fill="#ffffff"/>')
                else:
                    svg_parts.append(
                        f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{radius:.2f}" fill="{col}" stroke="#ffffff" stroke-width="2">'
                        f'<title>{html.escape(cat)}: {val:,.2f} (100.0%)</title></circle>'
                    )
            else:
                angle_span = pct * 2 * math.pi
                start_angle = current_angle
                end_angle = current_angle + angle_span
                current_angle = end_angle

                x1 = cx + radius * math.cos(start_angle)
                y1 = cy + radius * math.sin(start_angle)
                x2 = cx + radius * math.cos(end_angle)
                y2 = cy + radius * math.sin(end_angle)

                large_arc = 1 if angle_span > math.pi else 0
                if inner_r > 0:
                    ix1 = cx + inner_r * math.cos(end_angle)
                    iy1 = cy + inner_r * math.sin(end_angle)
                    ix2 = cx + inner_r * math.cos(start_angle)
                    iy2 = cy + inner_r * math.sin(start_angle)
                    path_d = f"M {x1:.2f} {y1:.2f} A {radius} {radius} 0 {large_arc} 1 {x2:.2f} {y2:.2f} L {ix1:.2f} {iy1:.2f} A {inner_r} {inner_r} 0 {large_arc} 0 {ix2:.2f} {iy2:.2f} Z"
                else:
                    path_d = f"M {cx:.2f} {cy:.2f} L {x1:.2f} {y1:.2f} A {radius} {radius} 0 {large_arc} 1 {x2:.2f} {y2:.2f} Z"
                svg_parts.append(f'<path d="{path_d}" fill="{col}" stroke="#ffffff" stroke-width="2"><title>{html.escape(cat)}: {val:,.2f} ({pct*100:.1f}%)</title></path>')

            # Legend
            leg_y = 65 + idx * 22
            svg_parts.append(f'<rect x="{w - 140}" y="{leg_y}" width="12" height="12" fill="{col}" rx="2"/>')
            svg_parts.append(f'<text x="{w - 120}" y="{leg_y + 10}" font-size="11" fill="#334155">{html.escape(cat[:10])} ({pct*100:.1f}%)</text>')

        svg_parts.append('</svg>')
        return "\n".join(svg_parts)

    # -------------------------------------------------------------
    # 9. Heatmap
    # -------------------------------------------------------------
    @classmethod
    def _render_heatmap(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h = config.width, config.height
        margin_left, margin_right = 110, 50
        margin_top, margin_bottom = 55, 65
        plot_w = w - margin_left - margin_right
        plot_h = h - margin_top - margin_bottom

        x_col = config.x_col
        y_col = config.y_col
        measure = config.color_col

        row_h, col_h, matrix = dataset.cross_tabulate(x_col, y_col, measure, config.agg_func)
        if not matrix or not row_h or not col_h:
            return cls._empty_svg(w, h, "Cross-tabulation dimensions required for Heatmap")

        row_h = row_h[:12]
        col_h = col_h[:12]
        all_vals = [matrix[r][c] for r in range(len(row_h)) for c in range(len(col_h))]
        min_v, max_v = min(all_vals), max(all_vals)
        val_range = (max_v - min_v) if (max_v - min_v) > 0 else 1.0

        cell_w = plot_w / len(col_h)
        cell_h = plot_h / len(row_h)
        svg_parts = [cls._svg_header(w, h, config.title)]

        for r_idx, rh in enumerate(row_h):
            for c_idx, ch in enumerate(col_h):
                val = matrix[r_idx][c_idx]
                intensity = (val - min_v) / val_range
                # Blue-teal heat interpolation: rgba(14, 116, 144, intensity)
                opacity = max(0.1, intensity)
                x = margin_left + c_idx * cell_w
                y = margin_top + r_idx * cell_h

                svg_parts.append(
                    f'<rect x="{x:.1f}" y="{y:.1f}" width="{cell_w - 2:.1f}" height="{cell_h - 2:.1f}" '
                    f'fill="#0284c7" fill-opacity="{opacity:.2f}" rx="2">'
                    f'<title>{html.escape(rh)} x {html.escape(ch)}: {val:,.2f}</title></rect>'
                )
                if config.show_labels:
                    svg_parts.append(f'<text x="{x + cell_w/2:.1f}" y="{y + cell_h/2 + 4:.1f}" font-size="9" text-anchor="middle" fill="#0f172a">{val:,.1f}</text>')

        # Headers
        for r_idx, rh in enumerate(row_h):
            y = margin_top + r_idx * cell_h + cell_h / 2 + 4
            svg_parts.append(f'<text x="{margin_left - 8}" y="{y:.1f}" font-size="10" text-anchor="end" fill="#64748b">{html.escape(rh[:12])}</text>')

        for c_idx, ch in enumerate(col_h):
            x = margin_left + c_idx * cell_w + cell_w / 2
            svg_parts.append(f'<text x="{x:.1f}" y="{margin_top + plot_h + 16}" font-size="10" text-anchor="middle" fill="#64748b">{html.escape(ch[:10])}</text>')

        svg_parts.append('</svg>')
        return "\n".join(svg_parts)

    # -------------------------------------------------------------
    # 10-19. Publication-Grade Biostatistics & Scientific SVG Charts
    # -------------------------------------------------------------
    @staticmethod
    def _pvalue_to_stars(p: float) -> str:
        if p < 0.001:
            return "***"
        if p < 0.01:
            return "**"
        if p < 0.05:
            return "*"
        return "ns"

    @classmethod
    def _render_significance_brackets(
        cls,
        brackets: List[Dict[str, Any]],
        cat_to_x: Dict[str, float],
        base_y: float,
        step_y: float = 20.0,
    ) -> str:
        """Draws publication significance brackets (* / ** / *** / ns) between named groups."""
        parts: List[str] = []
        drawn = 0
        for br in brackets or []:
            g1 = str(br.get("group1", ""))
            g2 = str(br.get("group2", ""))
            if g1 not in cat_to_x or g2 not in cat_to_x:
                continue
            x1, x2 = cat_to_x[g1], cat_to_x[g2]
            if x1 > x2:
                x1, x2 = x2, x1
            # Stack successive brackets upward while clamping y >= 36 so annotations never overlap the title
            y = max(36.0, base_y - drawn * step_y)
            tick = 6.0
            label = br.get("label")
            if not label and "p_value" in br:
                label = cls._pvalue_to_stars(float(br["p_value"]))
            label = str(label or "*")
            parts.append(
                f'<g class="sig-bracket">'
                f'<path d="M {x1:.1f} {y + tick:.1f} L {x1:.1f} {y:.1f} L {x2:.1f} {y:.1f} L {x2:.1f} {y + tick:.1f}" '
                f'fill="none" stroke="#0f172a" stroke-width="1.3"/>'
                f'<text x="{(x1 + x2)/2:.1f}" y="{y - 3:.1f}" font-size="11" font-weight="700" '
                f'text-anchor="middle" fill="#0f172a">{html.escape(label)}</text>'
                f'</g>'
            )
            drawn += 1
        return "\n".join(parts)

    @staticmethod
    def _extract_grouped_numeric(dataset: TabularDataset, x_col: str, y_col: str) -> Dict[str, List[float]]:
        groups: Dict[str, List[float]] = {}
        if x_col and x_col != y_col and x_col in dataset.columns and y_col in dataset.columns:
            seen: List[str] = []
            for v in dataset.get_column_values(x_col):
                if v is not None and str(v) != "" and str(v) not in seen:
                    seen.append(str(v))
            for cat in seen[:12]:
                sub = dataset.filter_rows(lambda r, c=cat: str(r.get(x_col)) == c)
                vals = sub.get_numeric_values(y_col)
                if vals:
                    groups[cat] = sorted(vals)
        elif y_col in dataset.columns:
            vals = dataset.get_numeric_values(y_col)
            if vals:
                groups[y_col] = sorted(vals)
        return groups

    @staticmethod
    def _gaussian_kde(vals: List[float], grid: List[float]) -> List[float]:
        n = len(vals)
        if n == 0:
            return [0.0 for _ in grid]
        mean = sum(vals) / n
        sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / max(1, n - 1)) if n > 1 else 0.0
        # Silverman's rule-of-thumb bandwidth with span fallback so constant groups (sd == 0) never divide by zero
        span = (max(vals) - min(vals)) if n > 1 else 1.0
        bw = max(1e-4, 1.06 * (sd if sd > 0 else max(0.1, span * 0.25)) * (n ** -0.2))
        inv_bw = 1.0 / bw
        norm = 1.0 / (n * bw * math.sqrt(2.0 * math.pi))
        dens: List[float] = []
        for g in grid:
            s = 0.0
            for v in vals:
                u = (g - v) * inv_bw
                s += math.exp(-0.5 * u * u)
            dens.append(s * norm)
        return dens

    @staticmethod
    def _viridis_rgb(t: float) -> Tuple[int, int, int]:
        """Interpolates colorblind-safe Viridis colormap for t in [0, 1]."""
        stops = [
            (0.00, (68, 1, 84)),
            (0.25, (59, 82, 139)),
            (0.50, (33, 145, 140)),
            (0.75, (94, 201, 98)),
            (1.00, (253, 231, 37)),
        ]
        tc = max(0.0, min(1.0, float(t)))
        for i in range(len(stops) - 1):
            t0, c0 = stops[i]
            t1, c1 = stops[i + 1]
            if t0 <= tc <= t1:
                u = (tc - t0) / max(1e-9, t1 - t0)
                return (
                    int(round(c0[0] + u * (c1[0] - c0[0]))),
                    int(round(c0[1] + u * (c1[1] - c0[1]))),
                    int(round(c0[2] + u * (c1[2] - c0[2]))),
                )
        return stops[-1][1]

    # 10. Violin Plot
    @classmethod
    def _render_violin_plot(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h, _, _ = cls._resolve_dimensions(config)
        extra_top = 24 * len(config.significance_brackets or [])
        ml, mr, mt, mb = 75, 45, 55 + min(72, extra_top), 65
        pw, ph = w - ml - mr, h - mt - mb

        x_col = config.x_col
        y_col = config.y_col or x_col
        groups = cls._extract_grouped_numeric(dataset, x_col, y_col)
        if not groups:
            return cls._empty_svg(w, h, "Numeric values required for Violin Plot")

        all_v = [v for g in groups.values() for v in g]
        min_v, max_v = min(all_v), max(all_v)
        pad = (max_v - min_v) * 0.08 if max_v > min_v else 1.0
        lo_v, hi_v = min_v - pad, max_v + pad
        span = max(1e-9, hi_v - lo_v)

        cats = list(groups.keys())[:10]
        slot_w = pw / len(cats)
        half_w = min(46.0, slot_w * 0.38)
        colors = cls.get_colors(config.palette or "okabe_ito", len(cats))

        def to_y(v: float) -> float:
            return mt + ph - ((v - lo_v) / span) * ph

        svg_parts = [cls._svg_header(w, h, config.title, config=config)]
        if config.show_grid:
            svg_parts.append(cls._render_y_grid(ml, mt, pw, ph, lo_v, hi_v))

        cat_centers: Dict[str, float] = {}
        n_grid = 28
        for idx, cat in enumerate(cats):
            s = groups[cat]
            cx = ml + idx * slot_w + slot_w / 2.0
            cat_centers[cat] = cx
            g_lo, g_hi = min(s), max(s)
            # Pad degenerate zero-variance groups so a flat distribution still renders a visible KDE silhouette
            if g_hi == g_lo:
                g_lo -= 0.5
                g_hi += 0.5
            grid = [g_lo + (g_hi - g_lo) * (k / float(n_grid - 1)) for k in range(n_grid)]
            dens = cls._gaussian_kde(s, grid)
            max_d = max(dens) or 1.0

            # Mirror KDE symmetrically around cx (reversed left edge closes the polygon cleanly)
            right_pts = [(cx + (d / max_d) * half_w, to_y(gv)) for gv, d in zip(grid, dens)]
            left_pts = [(cx - (d / max_d) * half_w, to_y(gv)) for gv, d in zip(reversed(grid), reversed(dens))]
            poly = " ".join(f"{px:.1f},{py:.1f}" for px, py in (right_pts + left_pts))
            col = colors[idx]
            svg_parts.append(
                f'<polygon points="{poly}" fill="{col}" fill-opacity="0.45" stroke="{col}" stroke-width="1.8">'
                f'<title>{html.escape(cat)} (n={len(s)})</title></polygon>'
            )

            # Inner IQR bar & white median dot
            n = len(s)
            q1 = s[int(n * 0.25)]
            med = s[int(n * 0.50)]
            q3 = s[int(n * 0.75)]
            svg_parts.append(
                f'<line x1="{cx:.1f}" y1="{to_y(q1):.1f}" x2="{cx:.1f}" y2="{to_y(q3):.1f}" stroke="#0f172a" stroke-width="4.5" stroke-linecap="round"/>'
            )
            svg_parts.append(
                f'<circle cx="{cx:.1f}" cy="{to_y(med):.1f}" r="3.5" fill="#ffffff" stroke="#0f172a" stroke-width="1.5"/>'
            )
            svg_parts.append(
                f'<text x="{cx:.1f}" y="{mt + ph + 18}" font-size="11" text-anchor="middle" fill="#475569">{html.escape(cat[:12])}</text>'
            )

        if config.significance_brackets:
            svg_parts.append(cls._render_significance_brackets(config.significance_brackets, cat_centers, mt - 8))

        svg_parts.append(f'<line x1="{ml}" y1="{mt + ph}" x2="{ml + pw}" y2="{mt + ph}" stroke="#94a3b8" stroke-width="1.5"/>')
        svg_parts.append(f'<text x="{ml + pw/2}" y="{h - 10}" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">{html.escape(config.x_label or x_col)}</text>')
        svg_parts.append(f'<text x="18" y="{mt + ph/2}" transform="rotate(-90, 18, {mt + ph/2})" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">{html.escape(config.y_label or y_col)}</text>')
        svg_parts.append("</svg>")
        return "\n".join(svg_parts)

    # 11. Box + Jitter Plot
    @classmethod
    def _render_box_jitter_plot(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h, _, _ = cls._resolve_dimensions(config)
        extra_top = 24 * len(config.significance_brackets or [])
        ml, mr, mt, mb = 75, 45, 55 + min(72, extra_top), 65
        pw, ph = w - ml - mr, h - mt - mb

        x_col = config.x_col
        y_col = config.y_col or x_col
        groups = cls._extract_grouped_numeric(dataset, x_col, y_col)
        if not groups:
            return cls._empty_svg(w, h, "Numeric values required for Box + Jitter Plot")

        all_v = [v for g in groups.values() for v in g]
        min_v, max_v = min(all_v), max(all_v)
        span = max(1e-9, max_v - min_v)
        cats = list(groups.keys())[:10]
        slot_w = pw / len(cats)
        box_w = min(56.0, slot_w * 0.48)
        colors = cls.get_colors(config.palette or "okabe_ito", len(cats))

        def to_y(v: float) -> float:
            return mt + ph - ((v - min_v) / span) * ph

        svg_parts = [cls._svg_header(w, h, config.title, config=config)]
        if config.show_grid:
            svg_parts.append(cls._render_y_grid(ml, mt, pw, ph, min_v, max_v))

        cat_centers: Dict[str, float] = {}
        for idx, cat in enumerate(cats):
            s = groups[cat]
            n = len(s)
            q1, med, q3 = s[int(n * 0.25)], s[int(n * 0.5)], s[int(n * 0.75)]
            iqr = q3 - q1
            lo_w, hi_w = max(s[0], q1 - 1.5 * iqr), min(s[-1], q3 + 1.5 * iqr)
            cx = ml + idx * slot_w + slot_w / 2.0
            cat_centers[cat] = cx
            col = colors[idx]

            svg_parts.append(f'<line x1="{cx:.1f}" y1="{to_y(lo_w):.1f}" x2="{cx:.1f}" y2="{to_y(hi_w):.1f}" stroke="#64748b" stroke-width="1.5"/>')
            svg_parts.append(f'<line x1="{cx - box_w/3:.1f}" y1="{to_y(lo_w):.1f}" x2="{cx + box_w/3:.1f}" y2="{to_y(lo_w):.1f}" stroke="#64748b" stroke-width="1.5"/>')
            svg_parts.append(f'<line x1="{cx - box_w/3:.1f}" y1="{to_y(hi_w):.1f}" x2="{cx + box_w/3:.1f}" y2="{to_y(hi_w):.1f}" stroke="#64748b" stroke-width="1.5"/>')
            svg_parts.append(
                f'<rect x="{cx - box_w/2:.1f}" y="{to_y(q3):.1f}" width="{box_w:.1f}" height="{max(1.0, abs(to_y(q1) - to_y(q3))):.1f}" '
                f'fill="{col}" fill-opacity="0.28" stroke="{col}" stroke-width="2" rx="2"/>'
            )
            svg_parts.append(f'<line x1="{cx - box_w/2:.1f}" y1="{to_y(med):.1f}" x2="{cx + box_w/2:.1f}" y2="{to_y(med):.1f}" stroke="#0f172a" stroke-width="2.5"/>')

            # Deterministic golden-ratio Weyl sequence yields low-discrepancy jitter with reproducible SVG diffs
            for pi, val in enumerate(s):
                frac = ((pi * 0.61803398875) % 1.0) - 0.5
                jx = cx + frac * (box_w * 0.72)
                jy = to_y(val)
                svg_parts.append(
                    f'<circle class="jitter-pt" cx="{jx:.1f}" cy="{jy:.1f}" r="3.2" fill="{col}" fill-opacity="0.82" '
                    f'stroke="#ffffff" stroke-width="0.9"><title>{html.escape(cat)}: {val:,.3f}</title></circle>'
                )

            svg_parts.append(f'<text x="{cx:.1f}" y="{mt + ph + 18}" font-size="11" text-anchor="middle" fill="#475569">{html.escape(cat[:12])}</text>')

        if config.significance_brackets:
            svg_parts.append(cls._render_significance_brackets(config.significance_brackets, cat_centers, mt - 8))

        svg_parts.append(f'<line x1="{ml}" y1="{mt + ph}" x2="{ml + pw}" y2="{mt + ph}" stroke="#94a3b8" stroke-width="1.5"/>')
        svg_parts.append("</svg>")
        return "\n".join(svg_parts)

    # 12. Forest Plot (Effect Size + 95% CI + Null Line)
    @classmethod
    def _render_forest_plot(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h, _, _ = cls._resolve_dimensions(config)
        ml, mr, mt, mb = 140, 155, 55, 55
        pw, ph = max(160, w - ml - mr), max(120, h - mt - mb)

        label_col = config.x_col if config.x_col in dataset.columns else (dataset.columns[0] if dataset.columns else "")
        est_col = config.y_col if (config.y_col and config.y_col in dataset.columns) else (
            next((c for c in dataset.columns if c != label_col and dataset.col_types.get(c) == "numeric"), "")
        )
        opts = config.extra_options or {}
        lo_col = opts.get("lower_col") or next((c for c in dataset.columns if any(k in c.lower() for k in ("lower", "ci_low", "ci_lo", "lcl"))), None)
        hi_col = opts.get("upper_col") or next((c for c in dataset.columns if any(k in c.lower() for k in ("upper", "ci_high", "ci_hi", "ucl"))), None)
        se_col = opts.get("se_col") or next((c for c in dataset.columns if c.lower() in ("se", "std_err", "stderr")), None)

        if not label_col or not est_col:
            return cls._empty_svg(w, h, "Label and Effect Size columns required for Forest Plot")

        li = dataset.columns.index(label_col)
        ei = dataset.columns.index(est_col)
        loi = dataset.columns.index(lo_col) if lo_col in dataset.columns else -1
        hii = dataset.columns.index(hi_col) if hi_col in dataset.columns else -1
        sei = dataset.columns.index(se_col) if se_col in dataset.columns else -1

        entries: List[Tuple[str, float, float, float]] = []
        for r in dataset.rows[:25]:
            lbl = str(r[li]) if li < len(r) and r[li] is not None else ""
            est = TabularDataset._to_float_or_none(r[ei] if ei < len(r) else None)
            if est is None:
                continue
            lo = TabularDataset._to_float_or_none(r[loi]) if (loi >= 0 and loi < len(r)) else None
            hi = TabularDataset._to_float_or_none(r[hii]) if (hii >= 0 and hii < len(r)) else None
            if lo is None or hi is None:
                se = TabularDataset._to_float_or_none(r[sei]) if (sei >= 0 and sei < len(r)) else abs(est) * 0.15
                se = se if se is not None else 0.1
                lo, hi = est - 1.96 * se, est + 1.96 * se
            entries.append((lbl, est, min(lo, est), max(hi, est)))

        if not entries:
            return cls._empty_svg(w, h, "No numeric effect estimates available for Forest Plot")

        # Auto-select null line at 1.0 for strictly positive ratio measures (OR/HR/RR), else 0.0 for differences
        null_val = opts.get("null_value")
        if null_val is None:
            is_ratio = any(k in est_col.lower() for k in ("or", "hr", "rr", "ratio"))
            null_val = 1.0 if (is_ratio and all(e[2] > 0 for e in entries)) else 0.0
        null_val = float(null_val)

        x_min = min(min(e[2] for e in entries), null_val)
        x_max = max(max(e[3] for e in entries), null_val)
        pad = (x_max - x_min) * 0.12 if x_max > x_min else 1.0
        x_min -= pad
        x_max += pad
        x_span = max(1e-9, x_max - x_min)

        def to_x(v: float) -> float:
            return ml + ((v - x_min) / x_span) * pw

        color = cls.get_colors(config.palette or "okabe_ito", 1)[0]
        slot_h = ph / len(entries)
        svg_parts = [cls._svg_header(w, h, config.title, config=config)]

        # Vertical grid & X ticks
        for i in range(5):
            pct = i / 4.0
            vx = x_min + pct * x_span
            px = ml + pct * pw
            svg_parts.append(f'<line x1="{px:.1f}" y1="{mt}" x2="{px:.1f}" y2="{mt + ph}" stroke="#f1f5f9"/>')
            svg_parts.append(f'<text x="{px:.1f}" y="{mt + ph + 18}" font-size="10" text-anchor="middle" fill="#64748b">{vx:.2f}</text>')

        # Null reference line
        nx = to_x(null_val)
        svg_parts.append(f'<line class="null-line" x1="{nx:.1f}" y1="{mt}" x2="{nx:.1f}" y2="{mt + ph}" stroke="#dc2626" stroke-width="1.5" stroke-dasharray="5,4"/>')

        for idx, (lbl, est, lo, hi) in enumerate(entries):
            cy = mt + idx * slot_h + slot_h / 2.0
            x_est, x_lo, x_hi = to_x(est), to_x(lo), to_x(hi)
            svg_parts.append(f'<line x1="{x_lo:.1f}" y1="{cy:.1f}" x2="{x_hi:.1f}" y2="{cy:.1f}" stroke="#334155" stroke-width="2"/>')
            svg_parts.append(f'<line x1="{x_lo:.1f}" y1="{cy - 4:.1f}" x2="{x_lo:.1f}" y2="{cy + 4:.1f}" stroke="#334155" stroke-width="1.5"/>')
            svg_parts.append(f'<line x1="{x_hi:.1f}" y1="{cy - 4:.1f}" x2="{x_hi:.1f}" y2="{cy + 4:.1f}" stroke="#334155" stroke-width="1.5"/>')
            svg_parts.append(
                f'<rect x="{x_est - 4.5:.1f}" y="{cy - 4.5:.1f}" width="9" height="9" fill="{color}" stroke="#0f172a" stroke-width="1">'
                f'<title>{html.escape(lbl)}: {est:.3f} (95% CI {lo:.3f} to {hi:.3f})</title></rect>'
            )
            svg_parts.append(f'<text x="{ml - 10}" y="{cy + 4:.1f}" font-size="11" text-anchor="end" fill="#1e293b">{html.escape(lbl[:18])}</text>')
            svg_parts.append(f'<text x="{ml + pw + 10}" y="{cy + 4:.1f}" font-size="10" fill="#475569">{est:.2f} [{lo:.2f}, {hi:.2f}]</text>')

        svg_parts.append(f'<line x1="{ml}" y1="{mt + ph}" x2="{ml + pw}" y2="{mt + ph}" stroke="#94a3b8" stroke-width="1.5"/>')
        svg_parts.append(f'<text x="{ml + pw/2}" y="{h - 10}" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">{html.escape(config.x_label or est_col)} (95% CI)</text>')
        svg_parts.append("</svg>")
        return "\n".join(svg_parts)

    # 13. Kaplan-Meier Survival Curve
    @classmethod
    def _render_kaplan_meier_plot(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        from .stat_engine import kaplan_meier, log_rank_test

        w, h, _, _ = cls._resolve_dimensions(config)
        ml, mr, mt, mb = 72, 130, 55, 60
        pw, ph = w - ml - mr, h - mt - mb

        time_col = config.x_col if config.x_col in dataset.columns else (dataset.columns[0] if dataset.columns else "")
        event_col = config.y_col if (config.y_col and config.y_col in dataset.columns) else (
            dataset.columns[1] if len(dataset.columns) > 1 else ""
        )
        grp_col = config.color_col if (config.color_col and config.color_col in dataset.columns) else None
        if not time_col or not event_col:
            return cls._empty_svg(w, h, "Time (X) and Event (Y) columns required for Kaplan-Meier")

        ti = dataset.columns.index(time_col)
        ei = dataset.columns.index(event_col)
        gi = dataset.columns.index(grp_col) if grp_col else -1

        strata: Dict[str, Tuple[List[float], List[int]]] = {}
        for r in dataset.rows:
            t_val = TabularDataset._to_float_or_none(r[ti] if ti < len(r) else None)
            e_raw = r[ei] if ei < len(r) else None
            if t_val is None or e_raw is None:
                continue
            e_int = 1 if str(e_raw).strip().lower() in ("1", "true", "yes", "event", "1.0") else 0
            g_name = str(r[gi]) if (gi >= 0 and gi < len(r) and r[gi] is not None) else "Cohort"
            strata.setdefault(g_name, ([], []))
            strata[g_name][0].append(t_val)
            strata[g_name][1].append(e_int)

        if not strata:
            return cls._empty_svg(w, h, "No valid survival (time, event) observations")

        km_curves = {g: kaplan_meier(ts, es) for g, (ts, es) in strata.items()}
        max_t = max(max(c["times"]) for c in km_curves.values()) or 1.0
        colors = cls.get_colors(config.palette or "okabe_ito", len(km_curves))

        def to_x(t: float) -> float:
            return ml + (t / max_t) * pw

        def to_y(s: float) -> float:
            return mt + ph - max(0.0, min(1.0, s)) * ph

        svg_parts = [cls._svg_header(w, h, config.title, config=config)]
        if config.show_grid:
            svg_parts.append(cls._render_y_grid(ml, mt, pw, ph, 0.0, 1.0))

        for i in range(5):
            tv = max_t * (i / 4.0)
            svg_parts.append(f'<text x="{to_x(tv):.1f}" y="{mt + ph + 18}" font-size="10" text-anchor="middle" fill="#64748b">{tv:.1f}</text>')

        for g_idx, (g_name, km) in enumerate(km_curves.items()):
            col = colors[g_idx]
            times_k = km["times"]
            surv_k = km["survival"]
            lo_k = km["ci_lower"]
            hi_k = km["ci_upper"]
            cens_k = km["n_censored"]

            # Right-continuous Kaplan-Meier step path (horizontal hold H, then vertical drop V at event times)
            # with matching step-shaped Greenwood 95% confidence band vertices
            step_pts: List[str] = [f"M {to_x(times_k[0]):.1f} {to_y(surv_k[0]):.1f}"]
            ci_upper_pts: List[Tuple[float, float]] = [(to_x(times_k[0]), to_y(hi_k[0]))]
            ci_lower_pts: List[Tuple[float, float]] = [(to_x(times_k[0]), to_y(lo_k[0]))]
            for j in range(1, len(times_k)):
                px, py = to_x(times_k[j]), to_y(surv_k[j])
                prev_py_hi, prev_py_lo = to_y(hi_k[j - 1]), to_y(lo_k[j - 1])
                step_pts.append(f"H {px:.1f} V {py:.1f}")
                ci_upper_pts.append((px, prev_py_hi))
                ci_upper_pts.append((px, to_y(hi_k[j])))
                ci_lower_pts.append((px, prev_py_lo))
                ci_lower_pts.append((px, to_y(lo_k[j])))

            ribbon = " ".join(f"{x:.1f},{y:.1f}" for x, y in (ci_upper_pts + list(reversed(ci_lower_pts))))
            svg_parts.append(f'<polygon points="{ribbon}" fill="{col}" fill-opacity="0.14"/>')
            svg_parts.append(f'<path class="km-curve" d="{" ".join(step_pts)}" fill="none" stroke="{col}" stroke-width="2.4"/>')

            # Censoring '+' ticks
            for j in range(1, len(times_k)):
                if cens_k[j] > 0:
                    cx, cy = to_x(times_k[j]), to_y(surv_k[j])
                    svg_parts.append(f'<line x1="{cx:.1f}" y1="{cy - 4:.1f}" x2="{cx:.1f}" y2="{cy + 4:.1f}" stroke="{col}" stroke-width="1.6"/>')

            # Legend
            ly = mt + 10 + g_idx * 22
            svg_parts.append(f'<line x1="{ml + pw + 12}" y1="{ly}" x2="{ml + pw + 28}" y2="{ly}" stroke="{col}" stroke-width="2.5"/>')
            svg_parts.append(f'<text x="{ml + pw + 34}" y="{ly + 4}" font-size="11" fill="#334155">{html.escape(g_name[:12])}</text>')

        # Log-rank p-value annotation when exactly 2 groups
        if len(strata) == 2:
            keys = list(strata.keys())
            lr = log_rank_test(strata[keys[0]][0], strata[keys[0]][1], strata[keys[1]][0], strata[keys[1]][1])
            svg_parts.append(
                f'<text x="{ml + 12}" y="{mt + ph - 12}" font-size="11" font-weight="600" fill="#0f172a">'
                f'Log-rank p = {lr["p_value"]:.4g}</text>'
            )

        svg_parts.append(f'<line x1="{ml}" y1="{mt + ph}" x2="{ml + pw}" y2="{mt + ph}" stroke="#94a3b8" stroke-width="1.5"/>')
        svg_parts.append(f'<text x="{ml + pw/2}" y="{h - 10}" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">{html.escape(config.x_label or time_col)}</text>')
        svg_parts.append(f'<text x="18" y="{mt + ph/2}" transform="rotate(-90, 18, {mt + ph/2})" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">Survival Probability</text>')
        svg_parts.append("</svg>")
        return "\n".join(svg_parts)

    # 14. Volcano Plot (log2FC vs -log10 p with thresholds)
    @classmethod
    def _render_volcano_plot(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h, _, _ = cls._resolve_dimensions(config)
        ml, mr, mt, mb = 72, 120, 55, 62
        pw, ph = w - ml - mr, h - mt - mb

        fc_col = config.x_col if config.x_col in dataset.columns else ""
        p_col = config.y_col if (config.y_col and config.y_col in dataset.columns) else ""
        if not fc_col or not p_col:
            num_cols = [c for c in dataset.columns if dataset.col_types.get(c) == "numeric"]
            fc_col = fc_col or (num_cols[0] if num_cols else "")
            p_col = p_col or (num_cols[1] if len(num_cols) > 1 else "")
        if not fc_col or not p_col:
            return cls._empty_svg(w, h, "log2FC (X) and p-value (Y) columns required for Volcano Plot")

        lbl_col = config.color_col if (config.color_col and config.color_col in dataset.columns) else next(
            (c for c in dataset.columns if dataset.col_types.get(c) == "text"), None
        )
        fci = dataset.columns.index(fc_col)
        pi = dataset.columns.index(p_col)
        li = dataset.columns.index(lbl_col) if lbl_col else -1

        opts = config.extra_options or {}
        fc_thresh = float(opts.get("fc_threshold", 1.0))
        p_thresh = float(opts.get("p_threshold", 0.05))
        neglog_thresh = -math.log10(max(1e-300, p_thresh))

        pts: List[Tuple[float, float, str, str]] = []
        for r in dataset.rows:
            fc = TabularDataset._to_float_or_none(r[fci] if fci < len(r) else None)
            pv = TabularDataset._to_float_or_none(r[pi] if pi < len(r) else None)
            if fc is None or pv is None or pv <= 0:
                continue
            # Clamp p-value floor at 1e-300 before -log10 to prevent math domain errors on extreme GWAS hits
            nl_p = -math.log10(max(1e-300, min(1.0, pv)))
            lbl = str(r[li]) if (li >= 0 and li < len(r) and r[li] is not None) else ""
            if nl_p >= neglog_thresh and fc >= fc_thresh:
                status = "Up"
            elif nl_p >= neglog_thresh and fc <= -fc_thresh:
                status = "Down"
            else:
                status = "NS"
            pts.append((fc, nl_p, status, lbl))

        if not pts:
            return cls._empty_svg(w, h, "No valid (log2FC, p-value) rows for Volcano Plot")

        max_abs_fc = max(abs(p[0]) for p in pts)
        x_lim = max(fc_thresh * 1.25, max_abs_fc * 1.1)
        y_max = max(neglog_thresh * 1.25, max(p[1] for p in pts) * 1.1)

        def to_x(v: float) -> float:
            return ml + ((v + x_lim) / (2.0 * x_lim)) * pw

        def to_y(v: float) -> float:
            return mt + ph - (v / y_max) * ph

        status_colors = {"Up": "#D55E00", "Down": "#0072B2", "NS": "#94a3b8"}
        svg_parts = [cls._svg_header(w, h, config.title, config=config)]
        if config.show_grid:
            svg_parts.append(cls._render_y_grid(ml, mt, pw, ph, 0.0, y_max))

        # Threshold lines
        yt = to_y(neglog_thresh)
        svg_parts.append(f'<line x1="{ml}" y1="{yt:.1f}" x2="{ml + pw}" y2="{yt:.1f}" stroke="#475569" stroke-width="1.2" stroke-dasharray="4,4"/>')
        for sign in (-1.0, 1.0):
            xt = to_x(sign * fc_thresh)
            svg_parts.append(f'<line x1="{xt:.1f}" y1="{mt}" x2="{xt:.1f}" y2="{mt + ph}" stroke="#475569" stroke-width="1.2" stroke-dasharray="4,4"/>')

        for fc, nl_p, status, lbl in pts:
            cx, cy = to_x(fc), to_y(nl_p)
            col = status_colors[status]
            svg_parts.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4" fill="{col}" fill-opacity="0.8" stroke="#ffffff" stroke-width="0.6">'
                f'<title>{html.escape(lbl or status)}: log2FC={fc:.2f}, -log10(p)={nl_p:.2f}</title></circle>'
            )

        # Label top 5 significant hits
        sig_top = sorted([p for p in pts if p[2] != "NS" and p[3]], key=lambda t: t[1], reverse=True)[:5]
        for fc, nl_p, _, lbl in sig_top:
            svg_parts.append(f'<text x="{to_x(fc) + 6:.1f}" y="{to_y(nl_p) - 4:.1f}" font-size="9.5" font-weight="600" fill="#0f172a">{html.escape(lbl[:14])}</text>')

        # Legend
        for li_idx, (st, col) in enumerate(status_colors.items()):
            cnt = sum(1 for p in pts if p[2] == st)
            ly = mt + 14 + li_idx * 22
            svg_parts.append(f'<circle cx="{ml + pw + 18}" cy="{ly}" r="4.5" fill="{col}"/>')
            svg_parts.append(f'<text x="{ml + pw + 28}" y="{ly + 4}" font-size="11" fill="#334155">{st} ({cnt})</text>')

        for i in range(5):
            xv = -x_lim + (i / 4.0) * (2.0 * x_lim)
            svg_parts.append(f'<text x="{to_x(xv):.1f}" y="{mt + ph + 18}" font-size="10" text-anchor="middle" fill="#64748b">{xv:.1f}</text>')
        svg_parts.append(f'<line x1="{ml}" y1="{mt + ph}" x2="{ml + pw}" y2="{mt + ph}" stroke="#94a3b8" stroke-width="1.5"/>')
        svg_parts.append(f'<text x="{ml + pw/2}" y="{h - 10}" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">{html.escape(config.x_label or fc_col)}</text>')
        svg_parts.append(f'<text x="18" y="{mt + ph/2}" transform="rotate(-90, 18, {mt + ph/2})" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">-log10({html.escape(p_col)})</text>')
        svg_parts.append("</svg>")
        return "\n".join(svg_parts)

    # 15. Dual ROC / Precision-Recall Curve
    @classmethod
    def _render_roc_pr_plot(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        from .stat_engine import roc_pr_calibration_metrics

        w, h, _, _ = cls._resolve_dimensions(config)
        x_col = config.x_col if config.x_col in dataset.columns else ""
        y_col = config.y_col if (config.y_col and config.y_col in dataset.columns) else ""
        if not x_col or not y_col:
            return cls._empty_svg(w, h, "Binary label (X) and predicted probability (Y) required for ROC/PR")

        xi = dataset.columns.index(x_col)
        yi = dataset.columns.index(y_col)
        y_true: List[int] = []
        y_prob: List[float] = []
        for r in dataset.rows:
            vx = TabularDataset._to_float_or_none(r[xi] if xi < len(r) else None)
            vy = TabularDataset._to_float_or_none(r[yi] if yi < len(r) else None)
            if vx is None or vy is None:
                continue
            y_true.append(1 if vx >= 0.5 else 0)
            y_prob.append(max(0.0, min(1.0, vy)))

        if len(set(y_true)) < 2:
            return cls._empty_svg(w, h, "ROC/PR Curve requires both positive (1) and negative (0) labels")

        metrics = roc_pr_calibration_metrics(y_true, y_prob)
        cols = cls.get_colors(config.palette or "okabe_ito", 2)
        c_roc, c_pr = cols[0], cols[1] if len(cols) > 1 else cols[0]

        gap = 64
        ml, mr, mt, mb = 60, 30, 62, 58
        panel_w = max(120.0, (w - ml - mr - gap) / 2.0)
        panel_h = max(120.0, h - mt - mb)

        svg_parts = [cls._svg_header(w, h, config.title, config=config)]

        # Left Panel: ROC Curve
        rx0 = ml
        svg_parts.append(f'<rect x="{rx0:.1f}" y="{mt}" width="{panel_w:.1f}" height="{panel_h:.1f}" fill="#f8fafc" stroke="#cbd5e1"/>')
        svg_parts.append(f'<line x1="{rx0:.1f}" y1="{mt + panel_h:.1f}" x2="{rx0 + panel_w:.1f}" y2="{mt:.1f}" stroke="#94a3b8" stroke-dasharray="4,4"/>')
        roc_pts = " ".join(
            f"{rx0 + fpr * panel_w:.1f},{mt + panel_h - tpr * panel_h:.1f}"
            for fpr, tpr in zip(metrics["roc_curve"]["fpr"], metrics["roc_curve"]["tpr"])
        )
        svg_parts.append(f'<polyline points="{roc_pts}" fill="none" stroke="{c_roc}" stroke-width="2.5"/>')
        svg_parts.append(f'<text x="{rx0 + panel_w/2:.1f}" y="{mt - 10}" text-anchor="middle" font-size="12" font-weight="700" fill="#1e293b">ROC Curve (AUC = {metrics["roc_auc"]:.3f})</text>')
        svg_parts.append(f'<text x="{rx0 + panel_w/2:.1f}" y="{mt + panel_h + 32}" text-anchor="middle" font-size="11" fill="#475569">False Positive Rate</text>')
        svg_parts.append(f'<text x="{rx0 - 38:.1f}" y="{mt + panel_h/2:.1f}" transform="rotate(-90, {rx0 - 38:.1f}, {mt + panel_h/2:.1f})" text-anchor="middle" font-size="11" fill="#475569">True Positive Rate</text>')

        # Right Panel: PR Curve (chance baseline equals class prevalence, unlike ROC's 0.5 diagonal)
        px0 = ml + panel_w + gap
        svg_parts.append(f'<rect x="{px0:.1f}" y="{mt}" width="{panel_w:.1f}" height="{panel_h:.1f}" fill="#f8fafc" stroke="#cbd5e1"/>')
        prev_y = mt + panel_h - metrics["prevalence"] * panel_h
        svg_parts.append(f'<line x1="{px0:.1f}" y1="{prev_y:.1f}" x2="{px0 + panel_w:.1f}" y2="{prev_y:.1f}" stroke="#94a3b8" stroke-dasharray="4,4"/>')
        pr_pts = " ".join(
            f"{px0 + rec * panel_w:.1f},{mt + panel_h - prec * panel_h:.1f}"
            for rec, prec in zip(metrics["pr_curve"]["recall"], metrics["pr_curve"]["precision"])
        )
        svg_parts.append(f'<polyline points="{pr_pts}" fill="none" stroke="{c_pr}" stroke-width="2.5"/>')
        svg_parts.append(f'<text x="{px0 + panel_w/2:.1f}" y="{mt - 10}" text-anchor="middle" font-size="12" font-weight="700" fill="#1e293b">PR Curve (AP = {metrics["pr_auc"]:.3f})</text>')
        svg_parts.append(f'<text x="{px0 + panel_w/2:.1f}" y="{mt + panel_h + 32}" text-anchor="middle" font-size="11" fill="#475569">Recall</text>')
        svg_parts.append(f'<text x="{px0 - 38:.1f}" y="{mt + panel_h/2:.1f}" transform="rotate(-90, {px0 - 38:.1f}, {mt + panel_h/2:.1f})" text-anchor="middle" font-size="11" fill="#475569">Precision</text>')

        # Calibration summary footer
        svg_parts.append(
            f'<text x="{w/2:.1f}" y="{h - 8}" text-anchor="middle" font-size="10.5" fill="#475569">'
            f'Brier Score = {metrics["brier_score"]:.4f}  |  ECE = {metrics["ece"]:.4f}  |  N = {metrics["n_obs"]}</text>'
        )
        svg_parts.append("</svg>")
        return "\n".join(svg_parts)

    # 16. Bland-Altman Agreement Plot
    @classmethod
    def _render_bland_altman_plot(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h, _, _ = cls._resolve_dimensions(config)
        ml, mr, mt, mb = 75, 115, 55, 62
        pw, ph = w - ml - mr, h - mt - mb

        x_col = config.x_col if config.x_col in dataset.columns else ""
        y_col = config.y_col if (config.y_col and config.y_col in dataset.columns) else ""
        if not x_col or not y_col:
            return cls._empty_svg(w, h, "Two numeric measurement columns (X, Y) required for Bland-Altman Plot")

        xi, yi = dataset.columns.index(x_col), dataset.columns.index(y_col)
        means: List[float] = []
        diffs: List[float] = []
        for r in dataset.rows:
            a = TabularDataset._to_float_or_none(r[xi] if xi < len(r) else None)
            b = TabularDataset._to_float_or_none(r[yi] if yi < len(r) else None)
            if a is not None and b is not None:
                means.append(0.5 * (a + b))
                diffs.append(a - b)
        if len(diffs) < 2:
            return cls._empty_svg(w, h, "At least 2 paired numeric rows required for Bland-Altman Plot")

        bias = sum(diffs) / len(diffs)
        sd = math.sqrt(sum((d - bias) ** 2 for d in diffs) / (len(diffs) - 1))
        loa_hi = bias + 1.96 * sd
        loa_lo = bias - 1.96 * sd

        x_min, x_max = min(means), max(means)
        x_span = max(1e-9, x_max - x_min)
        y_min = min(min(diffs), loa_lo) - 0.15 * max(1e-6, loa_hi - loa_lo)
        y_max = max(max(diffs), loa_hi) + 0.15 * max(1e-6, loa_hi - loa_lo)
        y_span = max(1e-9, y_max - y_min)

        def to_x(v: float) -> float:
            return ml + ((v - x_min) / x_span) * pw

        def to_y(v: float) -> float:
            return mt + ph - ((v - y_min) / y_span) * ph

        color = cls.get_colors(config.palette or "okabe_ito", 1)[0]
        svg_parts = [cls._svg_header(w, h, config.title, config=config)]
        if config.show_grid:
            svg_parts.append(cls._render_y_grid(ml, mt, pw, ph, y_min, y_max))

        # LoA band + lines
        y_hi, y_lo, y_bias = to_y(loa_hi), to_y(loa_lo), to_y(bias)
        svg_parts.append(f'<rect x="{ml}" y="{y_hi:.1f}" width="{pw}" height="{max(1.0, y_lo - y_hi):.1f}" fill="#38bdf8" fill-opacity="0.09"/>')
        svg_parts.append(f'<line x1="{ml}" y1="{y_bias:.1f}" x2="{ml + pw}" y2="{y_bias:.1f}" stroke="#0284c7" stroke-width="2"/>')
        svg_parts.append(f'<line x1="{ml}" y1="{y_hi:.1f}" x2="{ml + pw}" y2="{y_hi:.1f}" stroke="#dc2626" stroke-width="1.5" stroke-dasharray="5,4"/>')
        svg_parts.append(f'<line x1="{ml}" y1="{y_lo:.1f}" x2="{ml + pw}" y2="{y_lo:.1f}" stroke="#dc2626" stroke-width="1.5" stroke-dasharray="5,4"/>')

        svg_parts.append(f'<text x="{ml + pw + 6}" y="{y_bias + 4:.1f}" font-size="10" fill="#0284c7">Mean: {bias:.2f}</text>')
        svg_parts.append(f'<text x="{ml + pw + 6}" y="{y_hi + 4:.1f}" font-size="10" fill="#dc2626">+1.96SD: {loa_hi:.2f}</text>')
        svg_parts.append(f'<text x="{ml + pw + 6}" y="{y_lo + 4:.1f}" font-size="10" fill="#dc2626">-1.96SD: {loa_lo:.2f}</text>')

        for m, d in zip(means, diffs):
            svg_parts.append(
                f'<circle cx="{to_x(m):.1f}" cy="{to_y(d):.1f}" r="4.2" fill="{color}" fill-opacity="0.8" stroke="#ffffff" stroke-width="0.9">'
                f'<title>Mean={m:.2f}, Diff={d:.2f}</title></circle>'
            )

        svg_parts.append(f'<line x1="{ml}" y1="{mt + ph}" x2="{ml + pw}" y2="{mt + ph}" stroke="#94a3b8" stroke-width="1.5"/>')
        svg_parts.append(f'<text x="{ml + pw/2}" y="{h - 10}" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">Mean of {html.escape(x_col)} &amp; {html.escape(y_col)}</text>')
        svg_parts.append(f'<text x="18" y="{mt + ph/2}" transform="rotate(-90, 18, {mt + ph/2})" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">{html.escape(x_col)} - {html.escape(y_col)}</text>')
        svg_parts.append("</svg>")
        return "\n".join(svg_parts)

    # 17. Annotated Heatmap (Viridis + Contrast-Aware Labels + Colorbar)
    @classmethod
    def _render_annotated_heatmap(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h, _, _ = cls._resolve_dimensions(config)
        ml, mr, mt, mb = 110, 88, 55, 65
        pw, ph = w - ml - mr, h - mt - mb

        x_col = config.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = config.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else x_col)
        measure = config.color_col

        row_h, col_h, matrix = dataset.cross_tabulate(x_col, y_col, measure, config.agg_func)
        if not matrix or not row_h or not col_h:
            return cls._empty_svg(w, h, "Cross-tabulation dimensions required for Annotated Heatmap")

        row_h = row_h[:14]
        col_h = col_h[:14]
        all_vals = [matrix[r][c] for r in range(len(row_h)) for c in range(len(col_h))]
        min_v, max_v = min(all_vals), max(all_vals)
        span = (max_v - min_v) if (max_v - min_v) > 0 else 1.0
        cw, ch = pw / len(col_h), ph / len(row_h)

        svg_parts = [cls._svg_header(w, h, config.title, config=config)]
        svg_parts.append(
            '<defs><linearGradient id="viridis-cb" x1="0" y1="1" x2="0" y2="0">'
            '<stop offset="0%" stop-color="#440154"/><stop offset="25%" stop-color="#3b528b"/>'
            '<stop offset="50%" stop-color="#21918c"/><stop offset="75%" stop-color="#5ec962"/>'
            '<stop offset="100%" stop-color="#fde725"/></linearGradient></defs>'
        )

        for r_idx, rh in enumerate(row_h):
            for c_idx, ch_lbl in enumerate(col_h):
                val = matrix[r_idx][c_idx]
                t = (val - min_v) / span
                rr, gg, bb = cls._viridis_rgb(t)
                hex_c = f"#{rr:02x}{gg:02x}{bb:02x}"
                # ITU-R BT.601 perceived luminance flips cell text dark/light for WCAG contrast across Viridis
                luminance = 0.299 * rr + 0.587 * gg + 0.114 * bb
                txt_col = "#0f172a" if luminance > 140 else "#f8fafc"
                x = ml + c_idx * cw
                y = mt + r_idx * ch
                svg_parts.append(
                    f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(1.0, cw - 1.5):.1f}" height="{max(1.0, ch - 1.5):.1f}" '
                    f'fill="{hex_c}" rx="2"><title>{html.escape(rh)} x {html.escape(ch_lbl)}: {val:,.2f}</title></rect>'
                )
                svg_parts.append(
                    f'<text x="{x + cw/2:.1f}" y="{y + ch/2 + 4:.1f}" font-size="10" font-weight="600" '
                    f'text-anchor="middle" fill="{txt_col}">{val:,.1f}</text>'
                )

        for r_idx, rh in enumerate(row_h):
            svg_parts.append(f'<text x="{ml - 8}" y="{mt + r_idx * ch + ch/2 + 4:.1f}" font-size="10.5" text-anchor="end" fill="#475569">{html.escape(rh[:14])}</text>')
        for c_idx, ch_lbl in enumerate(col_h):
            svg_parts.append(f'<text x="{ml + c_idx * cw + cw/2:.1f}" y="{mt + ph + 18}" font-size="10.5" text-anchor="middle" fill="#475569">{html.escape(ch_lbl[:12])}</text>')

        # Colorbar
        cb_x = ml + pw + 18
        svg_parts.append(f'<rect x="{cb_x:.1f}" y="{mt}" width="16" height="{ph:.1f}" fill="url(#viridis-cb)" stroke="#cbd5e1"/>')
        svg_parts.append(f'<text x="{cb_x + 22:.1f}" y="{mt + 10}" font-size="10" fill="#475569">{max_v:,.1f}</text>')
        svg_parts.append(f'<text x="{cb_x + 22:.1f}" y="{mt + ph/2 + 4:.1f}" font-size="10" fill="#475569">{(min_v + max_v)/2:,.1f}</text>')
        svg_parts.append(f'<text x="{cb_x + 22:.1f}" y="{mt + ph:.1f}" font-size="10" fill="#475569">{min_v:,.1f}</text>')
        svg_parts.append("</svg>")
        return "\n".join(svg_parts)

    # 18. Faceted Small Multiples
    @classmethod
    def _render_faceted_small_multiples(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h, _, _ = cls._resolve_dimensions(config)
        facet_col = config.facet_col or config.color_col or next(
            (c for c in dataset.columns if c != config.x_col and dataset.col_types.get(c) != "numeric"),
            dataset.columns[0] if dataset.columns else "",
        )
        x_col = config.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = config.y_col or next((c for c in dataset.columns if dataset.col_types.get(c) == "numeric"), x_col)
        if not facet_col or facet_col not in dataset.columns:
            return cls._empty_svg(w, h, "Facet column required for Small Multiples")

        facets = list(dict.fromkeys(str(v) for v in dataset.get_column_values(facet_col) if v is not None and str(v) != ""))[:9]
        if not facets:
            return cls._empty_svg(w, h, "No facet categories found")

        ncols = min(3, max(1, int(math.ceil(math.sqrt(len(facets))))))
        nrows = int(math.ceil(len(facets) / float(ncols)))
        pad_x, pad_y = 26.0, 26.0
        mt = 52.0
        cell_w = (w - pad_x * (ncols + 1)) / ncols
        cell_h = (h - mt - pad_y * (nrows + 1)) / nrows

        # Share a single global Y-scale across all facets so bar heights remain comparable between panels
        facet_aggs: Dict[str, Dict[str, float]] = {}
        global_max = 0.0
        for fval in facets:
            sub = dataset.filter_rows(lambda r, fv=fval: str(r.get(facet_col)) == fv)
            agg = sub.aggregate(x_col, y_col, config.agg_func)
            facet_aggs[fval] = agg
            if agg:
                global_max = max(global_max, max(agg.values()))
        global_max = global_max or 1.0

        colors = cls.get_colors(config.palette or "okabe_ito", len(facets))
        svg_parts = [cls._svg_header(w, h, config.title, config=config)]

        for idx, fval in enumerate(facets):
            r_i, c_i = divmod(idx, ncols)
            fx = pad_x + c_i * (cell_w + pad_x)
            fy = mt + pad_y * r_i + r_i * cell_h
            svg_parts.append(
                f'<rect x="{fx:.1f}" y="{fy:.1f}" width="{cell_w:.1f}" height="{cell_h:.1f}" '
                f'fill="#f8fafc" stroke="#cbd5e1" rx="4"/>'
                f'<text x="{fx + cell_w/2:.1f}" y="{fy + 16:.1f}" font-size="11" font-weight="700" '
                f'text-anchor="middle" fill="#1e293b">{html.escape(fval[:18])}</text>'
            )
            agg = facet_aggs[fval]
            cats = list(agg.keys())[:10]
            if not cats:
                continue
            inner_x, inner_y = fx + 12.0, fy + 26.0
            inner_w, inner_h = max(20.0, cell_w - 24.0), max(20.0, cell_h - 46.0)
            slot = inner_w / len(cats)
            bw = max(3.0, slot * 0.68)
            col = colors[idx]
            for bi, cat in enumerate(cats):
                val = max(0.0, agg[cat])
                bh = (val / global_max) * inner_h
                bx = inner_x + bi * slot + (slot - bw) / 2.0
                by = inner_y + inner_h - bh
                svg_parts.append(
                    f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="{col}" rx="2">'
                    f'<title>{html.escape(fval)} | {html.escape(cat)}: {val:,.2f}</title></rect>'
                )
            svg_parts.append(f'<line x1="{inner_x:.1f}" y1="{inner_y + inner_h:.1f}" x2="{inner_x + inner_w:.1f}" y2="{inner_y + inner_h:.1f}" stroke="#94a3b8" stroke-width="1"/>')

        svg_parts.append("</svg>")
        return "\n".join(svg_parts)

    # 19. Multi-Panel Publication Figure (A / B / C / D)
    @staticmethod
    def _normalize_panel_entry(
        item: Any,
        idx: int,
        panel_labels: Optional[List[str]] = None,
    ) -> Tuple[str, str, str, str]:
        """Normalizes a panel item into ``(badge_label, svg_str, title, panel_subtitle)``."""
        default_lbl = chr(ord("A") + (idx % 26))
        lbl = default_lbl
        panel_svg = ""
        panel_title = ""
        panel_sub = ""

        if isinstance(item, dict):
            lbl = str(item.get("label") or default_lbl).strip() or default_lbl
            panel_svg = str(item.get("svg") or "")
            panel_title = str(item.get("title") or "").strip()
            panel_sub = str(item.get("subtitle") or "").strip()
        elif isinstance(item, tuple):
            if len(item) >= 3:
                lbl = str(item[0] or default_lbl).strip() or default_lbl
                panel_svg = str(item[1] or "")
                panel_sub = str(item[2] or "").strip()
                panel_title = panel_sub
            elif len(item) == 2:
                lbl = str(item[0] or default_lbl).strip() or default_lbl
                panel_svg = str(item[1] or "")
            elif len(item) == 1:
                panel_svg = str(item[0] or "")
        else:
            panel_svg = str(item or "")

        if panel_labels is not None and idx < len(panel_labels):
            override = str(panel_labels[idx] or "").strip()
            if override:
                lbl = override

        return lbl, panel_svg, panel_title, panel_sub

    @staticmethod
    def _namespace_inner_svg_ids(inner_svg: str, prefix: str) -> str:
        """Scopes local SVG ``id="..."`` references inside a nested panel to avoid gradient collisions."""
        found_ids = list(dict.fromkeys(_SVG_ID_ATTR_RE.findall(inner_svg)))
        if not found_ids:
            return inner_svg
        scoped = inner_svg
        for orig_id in found_ids:
            new_id = f"{prefix}{orig_id}"
            scoped = scoped.replace(f'id="{orig_id}"', f'id="{new_id}"')
            scoped = scoped.replace(f"url(#{orig_id})", f"url(#{new_id})")
            scoped = scoped.replace(f'href="#{orig_id}"', f'href="#{new_id}"')
        return scoped

    @classmethod
    def render_multi_panel_svg(
        cls,
        panels: List[Any],
        cols: int = 2,
        title: str = "Multi-Panel Publication Figure",
        panel_width: int = 440,
        panel_height: int = 300,
        width_mm: Optional[float] = None,
        height_mm: Optional[float] = None,
        layout_preset: Optional[str] = None,
        journal_size: Optional[str] = None,
        panel_labels: Optional[List[str]] = None,
        subtitle: Optional[str] = None,
        backend: str = "auto",
    ) -> str:
        """
        Composes multiple panels into a publication-ready multi-panel figure
        labeled A, B, C, D, ... (or custom badge labels).
        When ``panels`` contains ``PanelSpec`` objects and Matplotlib is available,
        delegates directly to ``PublicationPlotterEngine.render_multi_panel`` using
        asymmetric ``GridSpec`` layout; for pre-rendered SVG strings/tuples/dicts,
        composes them into cleanly namespaced nested ``<svg>`` viewports.
        """
        if not panels:
            return cls._empty_svg(760, 440, "No panels provided for Multi-Panel Figure")

        use_mpl = (str(backend or "auto").strip().lower() != "stdlib") and PublicationPlotterEngine.is_available()
        if use_mpl and all(isinstance(p, PanelSpec) for p in panels):
            eff_w_mm = width_mm
            eff_h_mm = height_mm
            if eff_w_mm is None and eff_h_mm is None and journal_size:
                dims = cls.JOURNAL_WIDTH_PRESETS_MM.get(str(journal_size).strip())
                if dims is not None:
                    eff_w_mm, eff_h_mm = dims
            eff_w_mm = float(eff_w_mm) if eff_w_mm else 170.0
            eff_h_mm = float(eff_h_mm) if eff_h_mm else 125.0
            eff_layout = layout_preset or f"{int(math.ceil(len(panels) / float(max(1, int(cols)))))}x{max(1, int(cols))}"
            specs = list(panels)
            if panel_labels:
                specs = [
                    PanelSpec(
                        dataset=p.dataset,
                        config=p.config,
                        label=panel_labels[i] if i < len(panel_labels) else p.label,
                        row=p.row,
                        col=p.col,
                        rowspan=p.rowspan,
                        colspan=p.colspan,
                        post_plot_hook=p.post_plot_hook,
                    )
                    for i, p in enumerate(specs)
                ]
            return str(
                PublicationPlotterEngine.render_multi_panel(
                    specs,
                    layout=eff_layout,
                    width_mm=eff_w_mm,
                    height_mm=eff_h_mm,
                    suptitle=title or "",
                    output_format="svg",
                )
            )

        if layout_preset:
            nrows, ncols = resolve_panel_grid(layout_preset, len(panels))
        else:
            ncols = max(1, min(int(cols), len(panels)))
            nrows = int(math.ceil(len(panels) / float(ncols)))

        resolved_w_mm = width_mm
        resolved_h_mm = height_mm
        if resolved_w_mm is None and resolved_h_mm is None and journal_size:
            preset_dims = cls.JOURNAL_WIDTH_PRESETS_MM.get(str(journal_size).strip())
            if preset_dims is None:
                key_low = str(journal_size).strip().lower()
                for k, dims in cls.JOURNAL_WIDTH_PRESETS_MM.items():
                    if k.lower() == key_low:
                        preset_dims = dims
                        break
            if preset_dims is not None:
                resolved_w_mm, resolved_h_mm = preset_dims

        gap = 20
        top_title_h = 38 if title else 12
        clean_subtitle = str(subtitle).strip() if subtitle else ""
        subtitle_bar_h = 30 if clean_subtitle else 0
        total_w = ncols * panel_width + (ncols + 1) * gap
        total_h = top_title_h + nrows * panel_height + (nrows + 1) * gap + subtitle_bar_h

        cfg = PlotConfig(
            title=title,
            width=total_w,
            height=total_h,
            width_mm=resolved_w_mm,
            height_mm=resolved_h_mm,
        )
        svg_parts = [cls._svg_header(total_w, total_h, title, config=cfg)]
        svg_parts.append(f'<g class="multi-panel-grid" data-rows="{nrows}" data-cols="{ncols}">')

        for idx, item in enumerate(panels):
            lbl, panel_svg, _, panel_sub = cls._normalize_panel_entry(item, idx, panel_labels=panel_labels)
            panel_svg = _sanitize_svg_string(panel_svg)

            r_i, c_i = divmod(idx, ncols)
            px = gap + c_i * (panel_width + gap)
            py = top_title_h + gap + r_i * (panel_height + gap)

            # Strip outer <svg> wrapper and nest inside a child <svg viewBox=...> viewport so each panel's
            # internal coordinate space scales cleanly without colliding across A/B/C/D tiles
            m_vb = re.search(r'viewBox="([^"]+)"', panel_svg)
            vb = m_vb.group(1) if m_vb else f"0 0 {panel_width} {panel_height}"
            inner = re.sub(r"^.*?<svg[^>]*>", "", panel_svg, count=1, flags=re.DOTALL)
            inner = re.sub(r"</svg>\s*$", "", inner, count=1)
            inner = re.sub(r"<metadata\b[^>]*>.*?</metadata>", "", inner, flags=re.DOTALL | re.IGNORECASE)
            inner = cls._namespace_inner_svg_ids(inner, f"p{idx}_")

            panel_sub_h = 22 if panel_sub else 0
            inner_h = max(40, panel_height - panel_sub_h)
            badge_w = max(24, min(140, 12 + len(lbl) * 9))

            panel_markup = [
                f'<g class="figure-panel" data-panel="{html.escape(lbl)}">',
                f'<rect x="{px}" y="{py}" width="{panel_width}" height="{panel_height}" fill="#ffffff" stroke="#e2e8f0" rx="4"/>',
                f'<svg x="{px}" y="{py}" width="{panel_width}" height="{inner_h}" viewBox="{html.escape(vb)}">{inner}</svg>',
                f'<rect x="{px + 6}" y="{py + 6}" width="{badge_w}" height="24" fill="#ffffff" fill-opacity="0.92" stroke="#cbd5e1" stroke-width="1" rx="4"/>',
                f'<text class="panel-badge" x="{px + 6 + badge_w / 2.0:.1f}" y="{py + 23}" font-size="15" font-weight="800" text-anchor="middle" fill="#0f172a">{html.escape(lbl)}</text>',
            ]
            if panel_sub:
                sub_y = py + panel_height - panel_sub_h
                panel_markup.append(
                    f'<rect x="{px + 1}" y="{sub_y}" width="{panel_width - 2}" height="{panel_sub_h - 1}" fill="#f8fafc" rx="2"/>'
                )
                panel_markup.append(
                    f'<line x1="{px}" y1="{sub_y}" x2="{px + panel_width}" y2="{sub_y}" stroke="#e2e8f0" stroke-width="1"/>'
                )
                panel_markup.append(
                    f'<text class="panel-subtitle" x="{px + panel_width / 2.0:.1f}" y="{py + panel_height - 7}" '
                    f'font-size="10.5" font-weight="600" text-anchor="middle" fill="#475569">{html.escape(panel_sub[:60])}</text>'
                )
            panel_markup.append("</g>")
            svg_parts.append("".join(panel_markup))

        svg_parts.append("</g>")

        if clean_subtitle:
            bar_y = total_h - subtitle_bar_h - 4
            svg_parts.append(
                f'<g class="figure-subtitle-bar">'
                f'<rect x="{gap}" y="{bar_y}" width="{total_w - 2 * gap}" height="24" fill="#f8fafc" stroke="#e2e8f0" rx="4"/>'
                f'<text class="figure-subtitle" x="{total_w / 2.0:.1f}" y="{bar_y + 16}" font-size="11" '
                f'text-anchor="middle" fill="#475569">{html.escape(clean_subtitle)}</text>'
                f'</g>'
            )

        svg_parts.append("</svg>")
        return "\n".join(svg_parts)

    @classmethod
    def export_multi_panel_latex_subfigures(
        cls,
        panels: List[Any],
        output_dir: str,
        stem: str = "composite_fig",
        cols: int = 2,
        main_caption: str = "Composite Multi-Panel Figure",
        main_label: str = "fig:composite",
        dpi: int = 600,
        rel_dir: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Writes every panel's vector ``.svg`` AND high-resolution ``.png`` (default 600 DPI)
        into ``output_dir`` using symlink-safe path containment, and generates both an
        Overleaf-ready LaTeX ``subcaption`` figure block (never emitting nonexistent ``.pdf``
        paths) and a matching Markdown summary block.
        """
        if not panels:
            return {"latex": "", "markdown": "", "files": [], "panel_count": 0}

        os.makedirs(output_dir, exist_ok=True)
        real_out_dir = os.path.realpath(output_dir)

        safe_stem = PathSecurity.sanitize_filename(stem or "composite_fig")
        safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", safe_stem).strip("_") or "composite_fig"
        ncols = max(1, int(cols))
        target_dpi = max(72, int(dpi))

        if ncols == 1:
            sub_width = "0.95"
        elif ncols == 2:
            sub_width = "0.48"
        elif ncols == 3:
            sub_width = "0.31"
        else:
            sub_width = f"{max(0.18, round((0.96 - 0.02 * (ncols - 1)) / float(ncols), 2)):.2f}"

        clean_rel_dir = ""
        if rel_dir:
            clean_rel_dir = str(rel_dir).replace("\\", "/").strip("/")

        safe_main_label = re.sub(r"[\r\n{}]+", "", str(main_label or "fig:composite")).strip() or "fig:composite"
        safe_main_caption = cls.escape_latex(str(main_caption or "Composite Multi-Panel Figure"))

        written_files: List[str] = []
        used_slugs: set = set()
        subfig_blocks: List[str] = []
        md_lines: List[str] = [f"\n### {str(main_caption or 'Composite Multi-Panel Figure').strip()}\n"]

        for idx, item in enumerate(panels):
            lbl, panel_svg, panel_title, panel_sub = cls._normalize_panel_entry(item, idx)
            caption_raw = panel_title or panel_sub or f"Panel {lbl}"
            slug_lbl = re.sub(r"[^a-zA-Z0-9_-]+", "_", lbl.lower()).strip("_") or f"p{idx + 1}"
            if slug_lbl in used_slugs:
                slug_lbl = f"{slug_lbl}_{idx + 1}"
            used_slugs.add(slug_lbl)

            svg_name = PathSecurity.sanitize_filename(f"{safe_stem}_panel_{slug_lbl}.svg")
            png_name = PathSecurity.sanitize_filename(f"{safe_stem}_panel_{slug_lbl}.png")
            svg_path = PathSecurity.safe_join(real_out_dir, svg_name)
            png_path = PathSecurity.safe_join(real_out_dir, png_name)

            cls.save_plot_svg(panel_svg, svg_path)
            cls.export_png_600dpi(panel_svg, png_path, dpi=target_dpi)
            written_files.extend([svg_path, png_path])

            tex_img_ref = f"{clean_rel_dir}/{png_name}" if clean_rel_dir else png_name
            md_img_ref = f"{clean_rel_dir}/{png_name}" if clean_rel_dir else png_name
            sub_cap = cls.escape_latex(caption_raw)
            sub_lbl = f"{safe_main_label}_{slug_lbl}"

            sub_block = (
                f"  \\begin{{subfigure}}[b]{{{sub_width}\\textwidth}}\n"
                f"    \\centering\n"
                f"    \\includegraphics[width=\\linewidth]{{{tex_img_ref}}}\n"
                f"    \\caption{{{sub_cap}}}\n"
                f"    \\label{{{sub_lbl}}}\n"
                f"  \\end{{subfigure}}"
            )
            is_last = (idx == len(panels) - 1)
            is_row_end = ((idx + 1) % ncols == 0)
            if not is_last:
                if is_row_end:
                    sub_block += "\n  \\par\\medskip"
                else:
                    sub_block += "\n  \\hfill"
            subfig_blocks.append(sub_block)

            md_lines.append(f"![Panel {lbl}: {caption_raw}]({md_img_ref})")
            md_lines.append(f"*({lbl}) {caption_raw}*\n")

        latex_block = (
            "\n% Requires \\usepackage{graphicx} and \\usepackage{subcaption}\n"
            "\\begin{figure}[htbp]\n"
            "  \\centering\n"
            + "\n".join(subfig_blocks)
            + "\n"
            f"  \\caption{{{safe_main_caption}}}\n"
            f"  \\label{{{safe_main_label}}}\n"
            "\\end{figure}\n"
        )
        markdown_block = "\n".join(md_lines)

        return {
            "latex": latex_block,
            "markdown": markdown_block,
            "files": written_files,
            "panel_count": len(panels),
        }

    @classmethod
    def _render_auto_multi_panel(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        """Auto-generates a 4-panel (A/B/C/D) publication overview from a single dataset."""
        x_col = config.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = config.y_col or next((c for c in dataset.columns if dataset.col_types.get(c) == "numeric"), x_col)
        pal = config.palette or "okabe_ito"
        p_a = cls._render_bar_chart(dataset, PlotConfig("bar", x_col, y_col, agg_func=config.agg_func, title="Comparison", palette=pal, width=420, height=280))
        p_b = cls._render_box_jitter_plot(dataset, PlotConfig("box_jitter", x_col, y_col, title="Distribution", palette=pal, width=420, height=280))
        p_c = cls._render_histogram(dataset, PlotConfig("histogram", y_col, y_col, title="Histogram", palette=pal, width=420, height=280))
        p_d = cls._render_violin_plot(dataset, PlotConfig("violin", x_col, y_col, title="Density", palette=pal, width=420, height=280))
        return cls.render_multi_panel_svg(
            [("A", p_a), ("B", p_b), ("C", p_c), ("D", p_d)],
            cols=2,
            title=config.title,
            width_mm=config.width_mm,
            height_mm=config.height_mm,
        )

    # -------------------------------------------------------------
    # Helper Components
    # -------------------------------------------------------------
    @classmethod
    def _svg_header(cls, w: int, h: int, title: str, config: Optional[PlotConfig] = None) -> str:
        w_attr, h_attr = "100%", "100%"
        if config is not None:
            _, _, phys_w, phys_h = cls._resolve_dimensions(config)
            if phys_w and phys_h:
                w_attr, h_attr = phys_w, phys_h
        title_el = (
            f'<text x="{w/2}" y="28" font-size="15" font-weight="700" fill="#1e293b" text-anchor="middle">{html.escape(title)}</text>'
            if title else ""
        )
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'viewBox="0 0 {w} {h}" width="{w_attr}" height="{h_attr}" '
            f'style="background: #ffffff; font-family: -apple-system, BlinkMacSystemFont, \'Segoe UI\', Roboto, Helvetica, Arial, sans-serif;">\n'
            f'{title_el}'
        )

    @classmethod
    def _render_y_grid(cls, ml: float, mt: float, pw: float, ph: float, min_v: float, max_v: float) -> str:
        parts = []
        for i in range(5):
            pct = i / 4.0
            gy = mt + ph - pct * ph
            val = min_v + pct * (max_v - min_v)
            parts.append(f'<line x1="{ml}" y1="{gy:.1f}" x2="{ml + pw}" y2="{gy:.1f}" stroke="#f1f5f9" stroke-width="1"/>')
            parts.append(f'<text x="{ml - 8}" y="{gy + 4:.1f}" font-size="10" text-anchor="end" fill="#94a3b8">{val:,.1f}</text>')
        return "\n".join(parts)

    @classmethod
    def _empty_svg(cls, w: int, h: int, msg: str) -> str:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="100%" height="100%" style="background:#f8fafc;">'
            f'<text x="{w/2}" y="{h/2}" font-size="14" fill="#94a3b8" text-anchor="middle">{html.escape(msg)}</text>'
            f'</svg>'
        )

    # -------------------------------------------------------------
    # Editor Integration & High-Resolution Export Helpers (SVG + 600-DPI PNG)
    # -------------------------------------------------------------
    @classmethod
    def save_plot_svg(cls, svg_content: str, file_path: str):
        """Atomically saves SVG vector plot to filesystem."""
        atomic_write(file_path, svg_content, encoding="utf-8")

    export_svg = save_plot_svg

    @staticmethod
    def _parse_svg_color(
        col_str: Optional[str],
        opacity: float = 1.0,
        fallback: Optional[Tuple[int, int, int, int]] = (30, 41, 59, 255),
    ) -> Optional[Tuple[int, int, int, int]]:
        if not col_str:
            return None
        c = col_str.strip()
        low = c.lower()
        if low in ("none", "transparent") or low.startswith("url("):
            return None
        alpha_scale = max(0.0, min(1.0, float(opacity)))
        if c.startswith("#"):
            hx = c[1:]
            try:
                if len(hx) == 3:
                    r, g, b = int(hx[0] * 2, 16), int(hx[1] * 2, 16), int(hx[2] * 2, 16)
                    return (r, g, b, int(round(255 * alpha_scale)))
                if len(hx) == 6:
                    r, g, b = int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)
                    return (r, g, b, int(round(255 * alpha_scale)))
            except ValueError as exc:
                log_suppressed(_logger, f"Invalid hex SVG color '{c}'", exc)
                return fallback
        if low.startswith("rgb(") or low.startswith("rgba("):
            m = re.match(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)", low)
            if m:
                r = max(0, min(255, int(round(float(m.group(1))))))
                g = max(0, min(255, int(round(float(m.group(2))))))
                b = max(0, min(255, int(round(float(m.group(3))))))
                a = float(m.group(4)) if m.group(4) is not None else 1.0
                return (r, g, b, int(round(255 * max(0.0, min(1.0, a * alpha_scale)))))
        if low in _NAMED_SVG_COLORS:
            r, g, b = _NAMED_SVG_COLORS[low]
            return (r, g, b, int(round(255 * alpha_scale)))
        if fallback is None:
            return None
        return (fallback[0], fallback[1], fallback[2], int(round(fallback[3] * alpha_scale)))

    @staticmethod
    def _sample_svg_arc(
        x1: float,
        y1: float,
        rx: float,
        ry: float,
        phi_deg: float,
        large_arc: int,
        sweep: int,
        x2: float,
        y2: float,
    ) -> List[Tuple[float, float]]:
        """W3C SVG F.6.5/F.6.6 endpoint-to-center elliptical arc tessellation."""
        if (abs(x1 - x2) < 1e-9 and abs(y1 - y2) < 1e-9) or rx == 0.0 or ry == 0.0:
            return [(x2, y2)]
        rx, ry = abs(rx), abs(ry)
        phi = math.radians(phi_deg)
        cos_p, sin_p = math.cos(phi), math.sin(phi)

        dx2 = (x1 - x2) * 0.5
        dy2 = (y1 - y2) * 0.5
        x1p = cos_p * dx2 + sin_p * dy2
        y1p = -sin_p * dx2 + cos_p * dy2

        lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
        if lam > 1.0:
            root_l = math.sqrt(lam)
            rx *= root_l
            ry *= root_l

        rx2, ry2 = rx * rx, ry * ry
        x1p2, y1p2 = x1p * x1p, y1p * y1p
        den = rx2 * y1p2 + ry2 * x1p2
        num = max(0.0, rx2 * ry2 - den)
        coef = math.sqrt(num / den) if den > 1e-12 else 0.0
        if bool(large_arc) == bool(sweep):
            coef = -coef

        cxp = coef * (rx * y1p / ry)
        cyp = coef * (-ry * x1p / rx)
        cx = cos_p * cxp - sin_p * cyp + (x1 + x2) * 0.5
        cy = sin_p * cxp + cos_p * cyp + (y1 + y2) * 0.5

        def _vec_angle(ux: float, uy: float, vx: float, vy: float) -> float:
            return math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)

        ux, uy = (x1p - cxp) / rx, (y1p - cyp) / ry
        vx, vy = (-x1p - cxp) / rx, (-y1p - cyp) / ry
        theta1 = math.atan2(uy, ux)
        dtheta = _vec_angle(ux, uy, vx, vy)
        if not sweep and dtheta > 0:
            dtheta -= 2.0 * math.pi
        elif sweep and dtheta < 0:
            dtheta += 2.0 * math.pi

        steps = max(12, int(math.ceil(abs(dtheta) / (math.pi / 24.0))))
        pts: List[Tuple[float, float]] = []
        for k in range(1, steps + 1):
            t = theta1 + dtheta * (k / float(steps))
            ct, st = math.cos(t), math.sin(t)
            px = cx + cos_p * rx * ct - sin_p * ry * st
            py = cy + sin_p * rx * ct + cos_p * ry * st
            pts.append((px, py))
        return pts

    @classmethod
    def _parse_svg_path_subpaths(cls, d_str: str) -> List[Tuple[List[Tuple[float, float]], bool]]:
        """Parses SVG <path d='...'> into tessellated polylines supporting M/L/H/V/A/C/S/Q/T/Z."""
        tokens = _SVG_PATH_TOKEN_RE.findall(d_str or "")
        if not tokens:
            return []

        subpaths: List[Tuple[List[Tuple[float, float]], bool]] = []
        curr_pts: List[Tuple[float, float]] = []
        cx = cy = sx = sy = 0.0
        last_ctrl_c: Optional[Tuple[float, float]] = None
        last_ctrl_q: Optional[Tuple[float, float]] = None
        cmd = ""
        idx = 0
        n = len(tokens)

        def _is_cmd(tok: str) -> bool:
            return len(tok) == 1 and tok.isalpha()

        def _next_float() -> float:
            nonlocal idx
            val = float(tokens[idx])
            idx += 1
            return val if math.isfinite(val) else 0.0

        def _next_arc_flag() -> int:
            """Parses a single-bit W3C SVG arc flag ('0' or '1'), splitting compact tokens like '01'."""
            nonlocal idx, n
            tok = tokens[idx]
            if tok in ("0", "1"):
                idx += 1
                return int(tok)
            if len(tok) >= 2 and tok[0] in ("0", "1"):
                flag_bit = int(tok[0])
                remainder = tok[1:]
                tokens[idx] = remainder
                return flag_bit
            val = _next_float()
            return 1 if int(round(val)) != 0 else 0

        while idx < n:
            prev_idx = idx
            if _is_cmd(tokens[idx]):
                cmd = tokens[idx]
                idx += 1
            if not cmd:
                break

            if cmd in ("M", "m"):
                if curr_pts:
                    subpaths.append((curr_pts, False))
                    curr_pts = []
                first = True
                while idx + 1 < n and not _is_cmd(tokens[idx]) and not _is_cmd(tokens[idx + 1]):
                    nx, ny = _next_float(), _next_float()
                    if cmd == "m":
                        nx += cx
                        ny += cy
                    cx, cy = nx, ny
                    if first:
                        sx, sy = cx, cy
                        curr_pts.append((cx, cy))
                        first = False
                    else:
                        curr_pts.append((cx, cy))
                last_ctrl_c = last_ctrl_q = None

            elif cmd in ("L", "l"):
                while idx + 1 < n and not _is_cmd(tokens[idx]) and not _is_cmd(tokens[idx + 1]):
                    nx, ny = _next_float(), _next_float()
                    if cmd == "l":
                        nx += cx
                        ny += cy
                    cx, cy = nx, ny
                    curr_pts.append((cx, cy))
                last_ctrl_c = last_ctrl_q = None

            elif cmd in ("H", "h"):
                while idx < n and not _is_cmd(tokens[idx]):
                    nx = _next_float()
                    cx = (cx + nx) if cmd == "h" else nx
                    curr_pts.append((cx, cy))
                last_ctrl_c = last_ctrl_q = None

            elif cmd in ("V", "v"):
                while idx < n and not _is_cmd(tokens[idx]):
                    ny = _next_float()
                    cy = (cy + ny) if cmd == "v" else ny
                    curr_pts.append((cx, cy))
                last_ctrl_c = last_ctrl_q = None

            elif cmd in ("A", "a"):
                # W3C SVG 1.1 arc grammar allows compact flag syntax like "A10 10 0 01 20 20"
                # (where "01" is a single token representing large-arc=0, sweep=1).
                while idx < n and not _is_cmd(tokens[idx]):
                    arc_start_idx = idx
                    if idx + 2 >= n or _is_cmd(tokens[idx + 1]) or _is_cmd(tokens[idx + 2]):
                        break
                    rx = _next_float()
                    ry = _next_float()
                    rot = _next_float()
                    if idx >= n or _is_cmd(tokens[idx]):
                        break
                    large_arc = _next_arc_flag()
                    if idx >= n or _is_cmd(tokens[idx]):
                        break
                    sweep = _next_arc_flag()
                    if idx + 1 >= n or _is_cmd(tokens[idx]) or _is_cmd(tokens[idx + 1]):
                        break
                    ex, ey = _next_float(), _next_float()
                    if cmd == "a":
                        ex += cx
                        ey += cy
                    arc_pts = cls._sample_svg_arc(cx, cy, rx, ry, rot, large_arc, sweep, ex, ey)
                    curr_pts.extend(arc_pts)
                    cx, cy = ex, ey
                    if idx <= arc_start_idx:
                        break
                last_ctrl_c = last_ctrl_q = None

            elif cmd in ("C", "c"):
                while idx + 5 < n and not _is_cmd(tokens[idx]):
                    x1, y1 = _next_float(), _next_float()
                    x2, y2 = _next_float(), _next_float()
                    ex, ey = _next_float(), _next_float()
                    if cmd == "c":
                        x1, y1 = cx + x1, cy + y1
                        x2, y2 = cx + x2, cy + y2
                        ex, ey = cx + ex, cy + ey
                    steps = 18
                    for k in range(1, steps + 1):
                        t = k / float(steps)
                        u = 1.0 - t
                        px = (u ** 3) * cx + 3 * (u ** 2) * t * x1 + 3 * u * (t ** 2) * x2 + (t ** 3) * ex
                        py = (u ** 3) * cy + 3 * (u ** 2) * t * y1 + 3 * u * (t ** 2) * y2 + (t ** 3) * ey
                        curr_pts.append((px, py))
                    last_ctrl_c = (x2, y2)
                    last_ctrl_q = None
                    cx, cy = ex, ey

            elif cmd in ("S", "s"):
                while idx + 3 < n and not _is_cmd(tokens[idx]):
                    x1, y1 = (2 * cx - last_ctrl_c[0], 2 * cy - last_ctrl_c[1]) if last_ctrl_c else (cx, cy)
                    x2, y2 = _next_float(), _next_float()
                    ex, ey = _next_float(), _next_float()
                    if cmd == "s":
                        x2, y2 = cx + x2, cy + y2
                        ex, ey = cx + ex, cy + ey
                    steps = 18
                    for k in range(1, steps + 1):
                        t = k / float(steps)
                        u = 1.0 - t
                        px = (u ** 3) * cx + 3 * (u ** 2) * t * x1 + 3 * u * (t ** 2) * x2 + (t ** 3) * ex
                        py = (u ** 3) * cy + 3 * (u ** 2) * t * y1 + 3 * u * (t ** 2) * y2 + (t ** 3) * ey
                        curr_pts.append((px, py))
                    last_ctrl_c = (x2, y2)
                    last_ctrl_q = None
                    cx, cy = ex, ey

            elif cmd in ("Q", "q"):
                while idx + 3 < n and not _is_cmd(tokens[idx]):
                    qx, qy = _next_float(), _next_float()
                    ex, ey = _next_float(), _next_float()
                    if cmd == "q":
                        qx, qy = cx + qx, cy + qy
                        ex, ey = cx + ex, cy + ey
                    steps = 14
                    for k in range(1, steps + 1):
                        t = k / float(steps)
                        u = 1.0 - t
                        px = (u * u) * cx + 2 * u * t * qx + (t * t) * ex
                        py = (u * u) * cy + 2 * u * t * qy + (t * t) * ey
                        curr_pts.append((px, py))
                    last_ctrl_q = (qx, qy)
                    last_ctrl_c = None
                    cx, cy = ex, ey

            elif cmd in ("T", "t"):
                while idx + 1 < n and not _is_cmd(tokens[idx]):
                    qx, qy = (2 * cx - last_ctrl_q[0], 2 * cy - last_ctrl_q[1]) if last_ctrl_q else (cx, cy)
                    ex, ey = _next_float(), _next_float()
                    if cmd == "t":
                        ex, ey = cx + ex, cy + ey
                    steps = 14
                    for k in range(1, steps + 1):
                        t = k / float(steps)
                        u = 1.0 - t
                        px = (u * u) * cx + 2 * u * t * qx + (t * t) * ex
                        py = (u * u) * cy + 2 * u * t * qy + (t * t) * ey
                        curr_pts.append((px, py))
                    last_ctrl_q = (qx, qy)
                    last_ctrl_c = None
                    cx, cy = ex, ey

            elif cmd in ("Z", "z"):
                if curr_pts:
                    subpaths.append((curr_pts, True))
                    curr_pts = []
                cx, cy = sx, sy
                last_ctrl_c = last_ctrl_q = None
                cmd = ""
            else:
                idx += 1

            # Strict loop progress invariant: truncated trailing coordinates for any
            # command (M/L/A/C/S/Q/T) must never spin indefinitely.
            if idx <= prev_idx:
                break

        if curr_pts:
            subpaths.append((curr_pts, False))
        return subpaths

    @staticmethod
    def _load_pillow_font(size_px: int):
        from PIL import ImageFont

        sz = max(8, min(144, int(round(size_px))))
        ttf_candidates = (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "C:/Windows/Fonts/arial.ttf",
        )
        for path in ttf_candidates:
            if os.path.isfile(path):
                try:
                    return ImageFont.truetype(path, sz)
                except OSError as exc:
                    log_suppressed(_logger, f"Could not load TrueType font '{path}'", exc)
        try:
            return ImageFont.load_default(size=sz)
        except TypeError:
            return ImageFont.load_default()

    @classmethod
    def export_pdf(cls, dataset: TabularDataset, config: PlotConfig, file_path: str) -> Dict[str, Any]:
        """Exports a publication vector PDF with Type-42 TrueType fonts via ``PublicationPlotterEngine``."""
        return PublicationPlotterEngine.export_pdf(dataset, config, file_path)

    @classmethod
    def _rasterize_svg_pillow(
        cls,
        svg_content: str,
        render_w: int,
        render_h: int,
        vb_x: float,
        vb_y: float,
        vb_w: float,
        vb_h: float,
    ):
        """Pure-Python Pillow SVG rasterizer supporting CSS styles, <use>/<defs>, embedded PNG <image>, text, paths, and nested <svg>."""
        from PIL import Image, ImageDraw

        img = Image.new("RGBA", (render_w, render_h), (255, 255, 255, 255))
        draw = ImageDraw.Draw(img, "RGBA")
        font_cache: Dict[int, Any] = {}
        defs_paths: Dict[str, str] = {}
        defs_images: Dict[str, ET.Element] = {}

        def _get_font(size_px: int):
            sz = max(8, min(144, int(round(size_px))))
            if sz not in font_cache:
                font_cache[sz] = cls._load_pillow_font(sz)
            return font_cache[sz]

        def _parse_style(style_str: Optional[str]) -> Dict[str, str]:
            parsed: Dict[str, str] = {}
            if not style_str:
                return parsed
            for part in str(style_str).split(";"):
                if ":" not in part:
                    continue
                k, v = part.split(":", 1)
                k = k.strip().lower()
                v = v.strip()
                if k and v:
                    parsed[k] = v
            return parsed

        def _num_attr(attrib: Dict[str, str], key: str, default: float = 0.0) -> float:
            raw = attrib.get(key)
            if raw is None:
                return default
            m = re.match(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+))", str(raw))
            return float(m.group(1)) if m else default

        def _parse_viewbox(vb_str: Optional[str], default_w: float, default_h: float) -> Tuple[float, float, float, float]:
            if vb_str:
                nums = [float(p) for p in vb_str.replace(",", " ").split()[:4]]
                if len(nums) == 4 and nums[2] > 0 and nums[3] > 0:
                    return nums[0], nums[1], nums[2], nums[3]
            return 0.0, 0.0, max(1.0, default_w), max(1.0, default_h)

        def _collect_defs(root_node: ET.Element) -> None:
            for el in root_node.iter():
                etag = el.tag.split("}")[-1]
                eid = el.attrib.get("id")
                if not eid:
                    continue
                if etag == "path" and "d" in el.attrib:
                    defs_paths[eid] = el.attrib["d"]
                elif etag == "image":
                    defs_images[eid] = el

        def _apply_transform(tf_str: str, tx: float, ty: float, sx: float, sy: float) -> Tuple[float, float, float, float]:
            if not tf_str:
                return tx, ty, sx, sy
            cur_tx, cur_ty, cur_sx, cur_sy = tx, ty, sx, sy
            for m in re.finditer(r"(translate|scale|matrix)\(([^)]+)\)", tf_str):
                op = m.group(1)
                nums = [float(v) for v in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", m.group(2))]
                if op == "translate" and len(nums) >= 1:
                    dx = nums[0]
                    dy = nums[1] if len(nums) >= 2 else 0.0
                    cur_tx += dx * cur_sx
                    cur_ty += dy * cur_sy
                elif op == "scale" and len(nums) >= 1:
                    fx = nums[0]
                    fy = nums[1] if len(nums) >= 2 else fx
                    cur_sx *= fx
                    cur_sy *= fy
                elif op == "matrix" and len(nums) == 6:
                    a, _b, _c, d, e, f = nums
                    cur_tx += e * cur_sx
                    cur_ty += f * cur_sy
                    cur_sx *= a
                    cur_sy *= d
            return cur_tx, cur_ty, cur_sx, cur_sy

        def _render_text_node(
            el: ET.Element,
            tx: float,
            ty: float,
            sx: float,
            sy: float,
            inherited: Dict[str, str],
        ) -> None:
            parts: List[str] = []
            if el.text:
                parts.append(el.text)
            for child in el:
                ctag = child.tag.split("}")[-1]
                if ctag != "title":
                    if child.text:
                        parts.append(child.text)
                if child.tail:
                    parts.append(child.tail)
            txt = "".join(parts).strip()
            if not txt:
                return

            st = _parse_style(el.attrib.get("style"))
            tf_str = el.attrib.get("transform", "")
            tx_loc, ty_loc, sx_loc, sy_loc = _apply_transform(tf_str, tx, ty, sx, sy)
            local_x = _num_attr(el.attrib, "x", 0.0)
            local_y = _num_attr(el.attrib, "y", 0.0)
            px = tx_loc + local_x * sx_loc
            py = ty_loc + local_y * sy_loc

            fsize_raw = st.get("font-size") or el.attrib.get("font-size") or inherited.get("font-size")
            if fsize_raw is None and "font" in st:
                mf = re.search(r"(\d+(?:\.\d+)?)\s*(?:px|pt)", st["font"])
                if mf:
                    fsize_raw = mf.group(1)
            fsize = _num_attr({"v": fsize_raw or "11"}, "v", 11.0)
            scale_avg = min(abs(sx_loc), abs(sy_loc))
            font = _get_font(int(round(fsize * scale_avg)))

            opacity = _num_attr(st if "opacity" in st else el.attrib, "opacity", _num_attr(inherited, "opacity", 1.0))
            fill_op = _num_attr(st if "fill-opacity" in st else el.attrib, "fill-opacity", _num_attr(inherited, "fill-opacity", 1.0))
            fill_str = st.get("fill") or el.attrib.get("fill") or inherited.get("fill") or "#1e293b"
            color = cls._parse_svg_color(fill_str, opacity=opacity * fill_op, fallback=(30, 41, 59, 255))
            if not color:
                return

            anchor = (st.get("text-anchor") or el.attrib.get("text-anchor") or inherited.get("text-anchor") or "start").strip().lower()
            bbox = draw.textbbox((0, 0), txt, font=font)
            tw = max(1, bbox[2] - bbox[0])
            th = max(1, bbox[3] - bbox[1])

            m_rot = re.search(
                r"rotate\(\s*([-+]?[\d.]+)(?:\s*[,\s]\s*([-+]?[\d.]+)\s*[,\s]\s*([-+]?[\d.]+))?\s*\)",
                tf_str,
            )
            if m_rot:
                deg = float(m_rot.group(1))
                rcx = tx + float(m_rot.group(2)) * sx if m_rot.group(2) is not None else px
                rcy = ty + float(m_rot.group(3)) * sy if m_rot.group(3) is not None else py
                pad_px = 6
                patch = Image.new("RGBA", (tw + pad_px * 2, th + pad_px * 2), (0, 0, 0, 0))
                pdraw = ImageDraw.Draw(patch, "RGBA")
                pdraw.text((pad_px - bbox[0], pad_px - bbox[1]), txt, font=font, fill=color)
                rotated = patch.rotate(-deg, resample=Image.BICUBIC, expand=True)
                paste_x = int(round(rcx - rotated.width / 2.0))
                paste_y = int(round(rcy - rotated.height / 2.0))
                src_x = max(0, -paste_x)
                src_y = max(0, -paste_y)
                dst_x = max(0, paste_x)
                dst_y = max(0, paste_y)
                if dst_x < img.width and dst_y < img.height and src_x < rotated.width and src_y < rotated.height:
                    img.alpha_composite(rotated, dest=(dst_x, dst_y), source=(src_x, src_y))
                return

            if anchor == "middle":
                dx = px - tw / 2.0 - bbox[0]
            elif anchor == "end":
                dx = px - tw - bbox[0]
            else:
                dx = px - bbox[0]
            dy = py - th * 0.82 - bbox[1]
            draw.text((dx, dy), txt, font=font, fill=color)

        def _render_embedded_image(el: ET.Element, tx: float, ty: float, sx: float, sy: float) -> None:
            href = el.attrib.get("{http://www.w3.org/1999/xlink}href") or el.attrib.get("href") or ""
            if not href.startswith("data:image/"):
                return
            comma = href.find(",")
            if comma < 0:
                return
            try:
                raw_b = base64.b64decode(href[comma + 1 :])
                sub_im = Image.open(io.BytesIO(raw_b)).convert("RGBA")
                iw = _num_attr(el.attrib, "width", float(sub_im.width))
                ih = _num_attr(el.attrib, "height", float(sub_im.height))
                ix = _num_attr(el.attrib, "x", 0.0)
                iy = _num_attr(el.attrib, "y", 0.0)
                p0x, p0y = tx + ix * sx, ty + iy * sy
                p1x, p1y = tx + (ix + iw) * sx, ty + (iy + ih) * sy
                x_lo, x_hi = int(round(min(p0x, p1x))), int(round(max(p0x, p1x)))
                y_lo, y_hi = int(round(min(p0y, p1y))), int(round(max(p0y, p1y)))
                tw = max(1, x_hi - x_lo)
                th = max(1, y_hi - y_lo)
                if sy < 0:
                    sub_im = sub_im.transpose(Image.FLIP_TOP_BOTTOM)
                resized = sub_im.resize((tw, th), Image.BILINEAR)
                src_x = max(0, -x_lo)
                src_y = max(0, -y_lo)
                dst_x = max(0, x_lo)
                dst_y = max(0, y_lo)
                if dst_x < img.width and dst_y < img.height and src_x < resized.width and src_y < resized.height:
                    img.alpha_composite(resized, dest=(dst_x, dst_y), source=(src_x, src_y))
            except Exception as img_exc:
                log_suppressed(_logger, "Embedded SVG <image> decode skipped", img_exc)

        def _walk(
            node: ET.Element,
            tx: float,
            ty: float,
            sx: float,
            sy: float,
            inherited: Dict[str, str],
            is_root: bool = False,
        ) -> None:
            tag = node.tag.split("}")[-1]
            if tag in ("defs", "title", "desc", "style", "metadata", "clipPath", "linearGradient", "radialGradient"):
                return

            cur_tx, cur_ty, cur_sx, cur_sy = tx, ty, sx, sy
            cur_inh = dict(inherited)
            st = _parse_style(node.attrib.get("style"))
            for prop in ("fill", "stroke", "stroke-width", "opacity", "fill-opacity", "stroke-opacity", "font-size", "text-anchor"):
                if prop in node.attrib:
                    cur_inh[prop] = node.attrib[prop]
                if prop in st:
                    cur_inh[prop] = st[prop]

            tf_str = node.attrib.get("transform", "")
            if tf_str and tag != "text":
                cur_tx, cur_ty, cur_sx, cur_sy = _apply_transform(tf_str, cur_tx, cur_ty, cur_sx, cur_sy)

            if tag == "svg" and not is_root:
                nx = _num_attr(node.attrib, "x", 0.0)
                ny = _num_attr(node.attrib, "y", 0.0)
                nw = _num_attr(node.attrib, "width", vb_w)
                nh = _num_attr(node.attrib, "height", vb_h)
                cvx, cvy, cvw, cvh = _parse_viewbox(node.attrib.get("viewBox"), nw, nh)
                new_sx = cur_sx * (nw / max(1e-6, cvw))
                new_sy = cur_sy * (nh / max(1e-6, cvh))
                new_tx = cur_tx + nx * cur_sx - cvx * new_sx
                new_ty = cur_ty + ny * cur_sy - cvy * new_sy
                for child in node:
                    _walk(child, new_tx, new_ty, new_sx, new_sy, cur_inh, is_root=False)
                return

            if tag in ("svg", "g"):
                for child in node:
                    _walk(child, cur_tx, cur_ty, cur_sx, cur_sy, cur_inh, is_root=False)
                return

            if tag == "image":
                _render_embedded_image(node, cur_tx, cur_ty, cur_sx, cur_sy)
                return

            opacity = _num_attr(cur_inh, "opacity", 1.0)
            fill_op = _num_attr(cur_inh, "fill-opacity", 1.0)
            stroke_op = _num_attr(cur_inh, "stroke-opacity", 1.0)
            fill_attr = st.get("fill") if "fill" in st else (node.attrib.get("fill") if "fill" in node.attrib else inherited.get("fill"))
            stroke_attr = st.get("stroke") if "stroke" in st else (node.attrib.get("stroke") if "stroke" in node.attrib else inherited.get("stroke"))
            fill = cls._parse_svg_color(fill_attr, opacity=opacity * fill_op, fallback=None)
            stroke = cls._parse_svg_color(stroke_attr, opacity=opacity * stroke_op, fallback=None)
            sw_raw = _num_attr(cur_inh, "stroke-width", 1.2)
            sw = max(1, int(round(sw_raw * min(abs(cur_sx), abs(cur_sy)))))

            if tag == "use":
                ref_raw = node.attrib.get("{http://www.w3.org/1999/xlink}href") or node.attrib.get("href") or ""
                ref_id = ref_raw.lstrip("#")
                ux = _num_attr(node.attrib, "x", 0.0)
                uy = _num_attr(node.attrib, "y", 0.0)
                u_tx = cur_tx + ux * cur_sx
                u_ty = cur_ty + uy * cur_sy
                if ref_id in defs_paths:
                    for raw_pts, closed in cls._parse_svg_path_subpaths(defs_paths[ref_id]):
                        pts = [(u_tx + px * cur_sx, u_ty + py * cur_sy) for px, py in raw_pts]
                        if fill and len(pts) >= 3:
                            draw.polygon(pts, fill=fill)
                        if stroke and len(pts) >= 2:
                            line_pts = pts + [pts[0]] if closed else pts
                            draw.line(line_pts, fill=stroke, width=sw)
                elif ref_id in defs_images:
                    _render_embedded_image(defs_images[ref_id], u_tx, u_ty, cur_sx, cur_sy)
                return

            if tag == "rect":
                x = cur_tx + _num_attr(node.attrib, "x", 0.0) * cur_sx
                y = cur_ty + _num_attr(node.attrib, "y", 0.0) * cur_sy
                rw = _num_attr(node.attrib, "width", 0.0) * cur_sx
                rh = _num_attr(node.attrib, "height", 0.0) * cur_sy
                if abs(rw) > 0 and abs(rh) > 0 and (fill or stroke):
                    x0, x1 = sorted([x, x + rw])
                    y0, y1 = sorted([y, y + rh])
                    draw.rectangle([x0, y0, x1, y1], fill=fill, outline=stroke, width=sw if stroke else 0)
            elif tag == "circle":
                cx = cur_tx + _num_attr(node.attrib, "cx", 0.0) * cur_sx
                cy = cur_ty + _num_attr(node.attrib, "cy", 0.0) * cur_sy
                r = _num_attr(node.attrib, "r", 3.0) * min(abs(cur_sx), abs(cur_sy))
                if r > 0 and (fill or stroke):
                    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill, outline=stroke, width=sw if stroke else 0)
            elif tag == "ellipse":
                cx = cur_tx + _num_attr(node.attrib, "cx", 0.0) * cur_sx
                cy = cur_ty + _num_attr(node.attrib, "cy", 0.0) * cur_sy
                rx = _num_attr(node.attrib, "rx", 3.0) * abs(cur_sx)
                ry = _num_attr(node.attrib, "ry", 3.0) * abs(cur_sy)
                if rx > 0 and ry > 0 and (fill or stroke):
                    draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=fill, outline=stroke, width=sw if stroke else 0)
            elif tag == "line":
                x1 = cur_tx + _num_attr(node.attrib, "x1", 0.0) * cur_sx
                y1 = cur_ty + _num_attr(node.attrib, "y1", 0.0) * cur_sy
                x2 = cur_tx + _num_attr(node.attrib, "x2", 0.0) * cur_sx
                y2 = cur_ty + _num_attr(node.attrib, "y2", 0.0) * cur_sy
                if stroke:
                    draw.line([x1, y1, x2, y2], fill=stroke, width=sw)
            elif tag in ("polyline", "polygon"):
                pts_raw = node.attrib.get("points", "").strip().split()
                pts = []
                for token in pts_raw:
                    if "," in token:
                        px_s, py_s = token.split(",", 1)
                        pts.append((cur_tx + float(px_s) * cur_sx, cur_ty + float(py_s) * cur_sy))
                if len(pts) >= 2:
                    if tag == "polygon" and len(pts) >= 3:
                        if fill:
                            draw.polygon(pts, fill=fill)
                        if stroke:
                            draw.line(pts + [pts[0]], fill=stroke, width=sw)
                    elif stroke:
                        draw.line(pts, fill=stroke, width=sw)
            elif tag == "path":
                d_str = node.attrib.get("d", "")
                subpaths = cls._parse_svg_path_subpaths(d_str)
                for raw_pts, closed in subpaths:
                    pts = [(cur_tx + px * cur_sx, cur_ty + py * cur_sy) for px, py in raw_pts]
                    if fill and len(pts) >= 3:
                        draw.polygon(pts, fill=fill)
                    if stroke and len(pts) >= 2:
                        line_pts = pts + [pts[0]] if closed else pts
                        draw.line(line_pts, fill=stroke, width=sw)
            elif tag == "text":
                _render_text_node(node, cur_tx, cur_ty, cur_sx, cur_sy, cur_inh)

        try:
            safe_svg = _sanitize_svg_string(svg_content)
            root = ET.fromstring(safe_svg)
            _collect_defs(root)
            init_sx = render_w / max(1.0, vb_w)
            init_sy = render_h / max(1.0, vb_h)
            init_tx = -vb_x * init_sx
            init_ty = -vb_y * init_sy
            _walk(root, init_tx, init_ty, init_sx, init_sy, {}, is_root=True)
        except Exception as exc:
            log_suppressed(_logger, "Pillow SVG rasterizer encountered malformed SVG markup", exc)

        return img

    _ensure_png_dpi_chunk = staticmethod(_ensure_png_dpi_chunk)

    @classmethod
    def export_png_600dpi(
        cls,
        svg_content: str,
        file_path: str,
        dpi: int = 600,
        width_mm: Optional[float] = None,
        height_mm: Optional[float] = None,
        *,
        dataset: Optional[TabularDataset] = None,
        config: Optional[PlotConfig] = None,
    ) -> Dict[str, Any]:
        """
        Exports a vector figure as a 600-DPI lossless PNG file with exact ``pHYs`` DPI metadata.
        When ``dataset`` and ``config`` are supplied and Matplotlib is available, renders
        natively at full DPI via ``PublicationPlotterEngine``; otherwise rasterizes ``svg_content``
        via cairosvg -> rsvg-convert -> inkscape -> Pillow pure-Python fallback.
        """
        target_dpi = _safe_dpi(dpi, default=600)
        if dataset is not None and config is not None and PublicationPlotterEngine.is_available():
            cfg = PublicationPlotConfig.from_plot_config(config)
            if width_mm is not None and height_mm is not None:
                cfg.width_mm = _safe_pos_float(width_mm, 170.0, 20.0, 1000.0)
                cfg.height_mm = _safe_pos_float(height_mm, 110.0, 20.0, 1000.0)
            return PublicationPlotterEngine.export_png(dataset, cfg, file_path, dpi=target_dpi)
        svg_content = _sanitize_svg_string(svg_content or "")
        m_vb = re.search(r'viewBox="([^"]+)"', svg_content)
        vb_x, vb_y, vb_w, vb_h = 0.0, 0.0, 760.0, 440.0
        if m_vb:
            try:
                parts = [float(p) for p in m_vb.group(1).replace(",", " ").split()[:4]]
                if len(parts) == 4 and all(math.isfinite(p) for p in parts) and parts[2] > 0 and parts[3] > 0:
                    vb_x, vb_y, vb_w, vb_h = parts[0], parts[1], min(10000.0, parts[2]), min(10000.0, parts[3])
            except (ValueError, OverflowError) as exc:
                log_suppressed(_logger, "Malformed SVG viewBox; using defaults", exc)

        if width_mm is not None and height_mm is not None:
            w_mm = _safe_pos_float(width_mm, 170.0, 20.0, 1000.0)
            h_mm = _safe_pos_float(height_mm, 110.0, 20.0, 1000.0)
            px_w = max(64, min(8192, int(round(w_mm / 25.4 * target_dpi))))
            px_h = max(64, min(8192, int(round(h_mm / 25.4 * target_dpi))))
        else:
            scale = target_dpi / 96.0
            px_w = max(64, min(8192, int(round(vb_w * scale))))
            px_h = max(64, min(8192, int(round(vb_h * scale))))

        # 1. CairoSVG backend
        try:
            import cairosvg  # type: ignore

            png_bytes = cairosvg.svg2png(
                bytestring=svg_content.encode("utf-8"),
                output_width=px_w,
                output_height=px_h,
                dpi=target_dpi,
            )
            atomic_write_bytes(file_path, png_bytes)
            _ensure_png_dpi_chunk(file_path, target_dpi)
            return {"path": file_path, "dpi": target_dpi, "width_px": px_w, "height_px": px_h, "backend": "cairosvg"}
        except Exception as exc:
            log_suppressed(_logger, "cairosvg unavailable; falling back for PNG export", exc)

        # 2. rsvg-convert CLI backend
        rsvg_bin = shutil.which("rsvg-convert")
        if rsvg_bin:
            try:
                with tempfile.NamedTemporaryFile(suffix=".svg", mode="w", encoding="utf-8", delete=False) as tf:
                    tf.write(svg_content)
                    tmp_svg = tf.name
                try:
                    proc = subprocess.run(
                        [rsvg_bin, "-d", str(target_dpi), "-p", str(target_dpi), "-w", str(px_w), "-h", str(px_h), tmp_svg],
                        capture_output=True,
                        timeout=30,
                    )
                    if proc.returncode == 0 and proc.stdout.startswith(_PNG_SIGNATURE):
                        atomic_write_bytes(file_path, proc.stdout)
                        _ensure_png_dpi_chunk(file_path, target_dpi)
                        return {"path": file_path, "dpi": target_dpi, "width_px": px_w, "height_px": px_h, "backend": "rsvg-convert"}
                finally:
                    if os.path.exists(tmp_svg):
                        os.remove(tmp_svg)
            except Exception as exc:
                log_suppressed(_logger, "rsvg-convert failed; falling back for PNG export", exc)

        # 3. Inkscape CLI backend
        inkscape_bin = shutil.which("inkscape")
        if inkscape_bin:
            try:
                with tempfile.NamedTemporaryFile(suffix=".svg", mode="w", encoding="utf-8", delete=False) as tf:
                    tf.write(svg_content)
                    tmp_svg = tf.name
                tmp_png = tmp_svg[:-4] + ".png"
                try:
                    proc = subprocess.run(
                        [
                            inkscape_bin,
                            "--export-type=png",
                            f"--export-dpi={target_dpi}",
                            f"--export-width={px_w}",
                            f"--export-height={px_h}",
                            f"--export-filename={tmp_png}",
                            tmp_svg,
                        ],
                        capture_output=True,
                        timeout=60,
                    )
                    if proc.returncode == 0 and os.path.isfile(tmp_png):
                        with open(tmp_png, "rb") as pfh:
                            ink_bytes = pfh.read()
                        if ink_bytes.startswith(_PNG_SIGNATURE):
                            atomic_write_bytes(file_path, ink_bytes)
                            _ensure_png_dpi_chunk(file_path, target_dpi)
                            return {"path": file_path, "dpi": target_dpi, "width_px": px_w, "height_px": px_h, "backend": "inkscape"}
                finally:
                    for tmp_p in (tmp_svg, tmp_png):
                        if os.path.exists(tmp_p):
                            try:
                                os.remove(tmp_p)
                            except OSError as rm_exc:
                                log_suppressed(_logger, f"Failed removing temporary inkscape file {tmp_p!r}", rm_exc)
            except Exception as exc:
                log_suppressed(_logger, "inkscape failed; falling back to Pillow rasterizer", exc)

        # 4. Pillow pure-Python SVG rasterizer (text + paths + nested <svg>) with exact 600-DPI pHYs metadata
        max_dim = 2400
        if max(px_w, px_h) > max_dim:
            ratio = max_dim / float(max(px_w, px_h))
            render_w = max(64, int(round(px_w * ratio)))
            render_h = max(64, int(round(px_h * ratio)))
        else:
            render_w, render_h = px_w, px_h

        img = cls._rasterize_svg_pillow(svg_content, render_w, render_h, vb_x, vb_y, vb_w, vb_h)

        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="PNG", dpi=(target_dpi, target_dpi))
        atomic_write_bytes(file_path, buf.getvalue())
        _ensure_png_dpi_chunk(file_path, target_dpi)
        return {
            "path": file_path,
            "dpi": target_dpi,
            "width_px": render_w,
            "height_px": render_h,
            "backend": "pillow",
        }

    @classmethod
    def to_markdown_figure(cls, image_path: str, caption: str = "Analytics Plot", label: str = "fig:plot") -> str:
        """Generates Markdown snippet embedding the plot."""
        return f"\n![{caption}]({image_path})\n*{caption}*\n"

    @classmethod
    def escape_latex(cls, text: str) -> str:
        """Escapes LaTeX special characters cleanly (delegates to TableExporter.escape_latex)."""
        return TableExporter.escape_latex(text)

    @classmethod
    def to_latex_figure(
        cls,
        image_path: str,
        caption: str = "Analytics Plot",
        label: str = "fig:plot",
        width_ratio: float = 0.85,
        prefer_pdf: bool = True,
        base_dir: Optional[str] = None,
    ) -> str:
        """
        Generates an Overleaf/pdflatex figure snippet with proper LaTeX escaping.
        When ``image_path`` ends with ``.svg``, verifies sibling files on disk (relative to
        ``base_dir`` when supplied) so an existing ``.png`` or ``.svg`` is NEVER rewritten to
        a nonexistent ``.pdf``.
        """
        clean_path = image_path.replace("\\", "/")
        svg_note = ""
        if clean_path.lower().endswith(".svg"):
            disk_svg = os.path.join(base_dir, clean_path) if base_dir else clean_path
            disk_pdf = disk_svg[:-4] + ".pdf"
            disk_png = disk_svg[:-4] + ".png"
            has_pdf = os.path.isfile(disk_pdf)
            has_png = os.path.isfile(disk_png)
            has_svg = os.path.isfile(disk_svg)
            if prefer_pdf:
                if has_pdf:
                    clean_path = clean_path[:-4] + ".pdf"
                elif has_png:
                    clean_path = clean_path[:-4] + ".png"
                elif has_svg:
                    svg_note = "  % Note: convert .svg to .png or .pdf (or use \\includesvg) for pdflatex/Overleaf compatibility\n"
                else:
                    # Pure template string without files on disk (legacy unit-test compatibility)
                    clean_path = clean_path[:-4] + ".pdf"
            else:
                if has_png and not has_svg:
                    clean_path = clean_path[:-4] + ".png"
                else:
                    svg_note = "  % Note: convert .svg to .pdf or .png (or use \\includesvg) for pdflatex/Overleaf compatibility\n"
        safe_caption = cls.escape_latex(caption)
        # Strip line breaks from \label{} so multiline titles cannot inject raw TeX lines
        safe_label = str(label).replace("\n", " ").replace("\r", " ").strip()
        return (
            f"\n\\begin{{figure}}[htbp]\n"
            f"  \\centering\n"
            f"{svg_note}"
            f"  \\includegraphics[width={width_ratio:.2f}\\linewidth]{{{clean_path}}}\n"
            f"  \\caption{{{safe_caption}}}\n"
            f"  \\label{{{safe_label}}}\n"
            f"\\end{{figure}}\n"
        )
