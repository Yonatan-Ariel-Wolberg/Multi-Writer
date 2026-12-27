"""
Multi-Writer — ChromaPlot: Matplotlib & Seaborn Publication Figure Engine
==============================================================================
Module:       multi_writer.data_studio.publication_plotter
Layer:        Data Studio — ChromaPlot Publication Graphics
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: `matplotlib` (PSF/BSD), `numpy` (BSD-3); optional `seaborn`,
              `scipy`, `pandas` (BSD-3)

Purpose:
    Produces crisp multi-panel publication figures across 27+ scientific chart
    families and 7 physical media presets (Business Card -> ISO A0 Poster) as
    vector SVG (`svg.fonttype='none'`), Type-42 TrueType PDF (`pdf.fonttype=42`),
    lossless 600-DPI PNG (`pHYs` chunk), LaTeX `subcaption` snippets, and
    reproducible standalone Python plotting scripts.

Security & Rootless Invariants:
    - Rootless headless bootstrap (`MPLBACKEND=Agg` + writable `MPLCONFIGDIR`
      fallback); closes every Matplotlib `Figure` in a `finally:` block.
    - Zero Type-3 bitmap fonts, zero dynamic code evaluation, zero direct GUI
      imports, and explicit error logging everywhere.

Key Exports:
    - `MATPLOTLIB_AVAILABLE`, `SEABORN_AVAILABLE`, `SCIPY_AVAILABLE`,
      `PHYSICAL_MEDIUM_PRESETS`, `PhysicalMediumPreset`
    - `AnnotationSpec`, `PanelSpec`, `ReferenceLineSpec`,
      `PublicationPlotConfig`, `PublicationPlotterEngine`
    - `apply_medium_preset_rcparams`, `audit_svg_optical_legibility`,
      `check_effective_raster_dpi`, `derive_short_caption`,
      `format_figure_caption_markup`, `get_medium_preset`
"""

from __future__ import annotations

import datetime
import html
import io
import json
import math
import os
import re
import struct
import tempfile
import textwrap
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write, atomic_write_bytes
from ..core.security import PathSecurity
from .dataset import TabularDataset
from .table_exporter import TableExporter
from .vector_scale_presets import (
    PHYSICAL_MEDIUM_PRESETS,
    PhysicalMediumPreset,
    apply_medium_preset_rcparams,
    audit_svg_optical_legibility,
    check_effective_raster_dpi,
    get_medium_preset,
    scale_svg_for_medium,
)

_logger = get_logger("data_studio.publication_plotter")
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_LAYOUT_GRID_RE = re.compile(r"^(\d+)\s*[x×]\s*(\d+)")


def _configure_headless_matplotlib() -> None:
    """Configure non-interactive Agg backend and writable MPLCONFIGDIR before importing Matplotlib."""
    os.environ.setdefault("MPLBACKEND", "Agg")
    cfg_dir = os.environ.get("MPLCONFIGDIR")
    writable = False
    if cfg_dir:
        try:
            os.makedirs(cfg_dir, exist_ok=True)
            writable = os.access(cfg_dir, os.W_OK)
        except OSError as exc:
            log_suppressed(_logger, f"Configured MPLCONFIGDIR {cfg_dir!r} is not writable", exc)
            writable = False
    else:
        default_dir = os.path.join(os.path.expanduser("~"), ".config", "matplotlib")
        if os.path.isdir(default_dir) and os.access(default_dir, os.W_OK):
            writable = True

    if not writable:
        uid = os.getuid() if hasattr(os, "getuid") else os.getpid()
        fallback = os.path.join(tempfile.gettempdir(), f"mw_mplconfig_{uid}")
        try:
            os.makedirs(fallback, exist_ok=True)
            if os.access(fallback, os.W_OK):
                os.environ["MPLCONFIGDIR"] = fallback
            else:
                os.environ["MPLCONFIGDIR"] = tempfile.mkdtemp(prefix="mw_mplconfig_")
        except OSError as exc:
            log_suppressed(_logger, "Falling back to unique temp MPLCONFIGDIR", exc)
            os.environ["MPLCONFIGDIR"] = tempfile.mkdtemp(prefix="mw_mplconfig_")


_configure_headless_matplotlib()

try:
    import matplotlib
    matplotlib.use("Agg", force=False)
    import matplotlib.gridspec as gridspec
    import matplotlib.patches as mpatches
    import matplotlib.path as mpath
    import matplotlib.pyplot as plt
    from matplotlib import colors as mcolors
    import numpy as np

    MATPLOTLIB_AVAILABLE = True
except Exception as _mpl_exc:
    log_suppressed(_logger, "Matplotlib/NumPy unavailable for PublicationPlotterEngine", _mpl_exc)
    matplotlib = None  # type: ignore
    gridspec = None  # type: ignore
    mpatches = None  # type: ignore
    mpath = None  # type: ignore
    plt = None  # type: ignore
    mcolors = None  # type: ignore
    np = None  # type: ignore
    MATPLOTLIB_AVAILABLE = False

try:
    import seaborn as sns  # type: ignore

    SEABORN_AVAILABLE = True
except Exception as _sns_exc:
    log_suppressed(_logger, "Optional seaborn not installed; using native Matplotlib statistical rendering", _sns_exc)
    sns = None  # type: ignore
    SEABORN_AVAILABLE = False

try:
    from scipy import stats as scipy_stats  # type: ignore

    SCIPY_AVAILABLE = True
except Exception as _sp_exc:
    log_suppressed(_logger, "Optional scipy.stats unavailable; using NumPy/stdlib statistical fallbacks", _sp_exc)
    scipy_stats = None  # type: ignore
    SCIPY_AVAILABLE = False


def _safe_dpi(dpi: Any, default: int = 300) -> int:
    """Validates a finite positive DPI clamped to [72, 1200] (guards NaN/Inf OverflowError)."""
    if isinstance(dpi, bool) or dpi is None:
        return default
    try:
        fv = float(dpi)
        if not math.isfinite(fv) or fv <= 0:
            return default
        return max(72, min(1200, int(round(fv))))
    except (TypeError, ValueError, OverflowError):
        return default


def _safe_pos_dim(val: Any, default: float, lo: float, hi: float) -> float:
    """Validates a finite positive physical dimension clamped to [lo, hi]."""
    if isinstance(val, bool) or val is None:
        return default
    try:
        fv = float(val)
        if not math.isfinite(fv) or fv <= 0:
            return default
        return max(lo, min(hi, fv))
    except (TypeError, ValueError, OverflowError):
        return default


def _inject_png_phys_chunk(png_bytes: bytes, dpi: int) -> bytes:
    """Insert or replace PNG ``pHYs`` chunk encoding exact pixels-per-meter for ``dpi``."""
    if not png_bytes or not png_bytes.startswith(_PNG_SIGNATURE) or len(png_bytes) < 33:
        return png_bytes
    safe_dpi = _safe_dpi(dpi, default=300)
    ppm = max(1, int(round(float(safe_dpi) / 0.0254)))
    phys_data = struct.pack(">IIB", ppm, ppm, 1)
    phys_type = b"pHYs"
    phys_crc = zlib.crc32(phys_type + phys_data) & 0xFFFFFFFF
    phys_chunk = struct.pack(">I", len(phys_data)) + phys_type + phys_data + struct.pack(">I", phys_crc)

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


def resolve_gridspec_dimensions(layout: str, panel_count: int) -> Tuple[int, int]:
    """Resolve layout presets ('auto', '1x2', '2x2', '2x3', etc.) into ``(nrows, ncols)``."""
    n = max(1, int(panel_count))
    raw = str(layout or "auto").strip().lower().replace("×", "x")
    m = _LAYOUT_GRID_RE.match(raw)
    if m:
        r_req = max(1, int(m.group(1)))
        c_req = max(1, int(m.group(2)))
        return max(r_req, int(math.ceil(n / float(c_req)))), c_req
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


# ==============================================================================
# Publication Specification Dataclasses
# ==============================================================================

@dataclass
class AnnotationSpec:
    x: Any
    y: float
    text: str
    xytext: Optional[Tuple[Any, float]] = None
    arrow: bool = True
    color: str = "#1F2937"
    fontsize: float = 8.5
    fontweight: str = "normal"
    ha: str = "left"


@dataclass
class ReferenceLineSpec:
    axis: str = "y"  # "y" | "x"
    value: float = 0.0
    label: str = ""
    color: str = "#DC2626"
    linestyle: str = "--"
    linewidth: float = 1.2
    span_end: Optional[float] = None
    alpha: float = 0.15


@dataclass
class PanelSpec:
    dataset: TabularDataset
    config: Any  # PublicationPlotConfig or PlotConfig
    label: str = "A"
    row: Optional[int] = None
    col: Optional[int] = None
    rowspan: int = 1
    colspan: int = 1
    post_plot_hook: Optional[Callable[[Any, Any], None]] = None


@dataclass
class PublicationPlotConfig:
    """
    Compatible superset of ``PlotConfig`` adding publication typography, journal
    presets, themes, annotations, reference lines/bands, log/secondary axes,
    Gantt/Sankey/Manhattan/Q-Q/CI column bindings, and post-plot customization hooks.
    """
    chart_type: str = "bar"
    x_col: str = ""
    y_col: Optional[str] = None
    color_col: Optional[str] = None
    agg_func: str = "sum"
    title: str = "Visual Analytics"
    subtitle: str = ""
    short_caption: str = ""
    caption: str = ""
    x_label: Optional[str] = None
    y_label: Optional[str] = None
    palette: str = "okabe_ito"
    width: int = 760
    height: int = 440
    show_grid: bool = True
    show_legend: bool = True
    show_labels: bool = False
    label_fmt: str = "{:.2g}"
    show_error_bars: bool = False
    error_col: Optional[str] = None
    significance_brackets: Optional[List[Dict[str, Any]]] = None
    annotations: List[AnnotationSpec] = field(default_factory=list)
    reference_lines: List[ReferenceLineSpec] = field(default_factory=list)
    ci_low_col: Optional[str] = None
    ci_high_col: Optional[str] = None
    start_col: Optional[str] = None
    end_col: Optional[str] = None
    source_col: Optional[str] = None
    target_col: Optional[str] = None
    value_col: Optional[str] = None
    chr_col: Optional[str] = None
    pval_col: Optional[str] = None
    log_x: bool = False
    log_y: bool = False
    xlim: Optional[Tuple[float, float]] = None
    ylim: Optional[Tuple[float, float]] = None
    tick_rotation: Optional[float] = None
    secondary_y_col: Optional[str] = None
    secondary_y_label: Optional[str] = None
    theme: str = "light"  # "light" | "dark" | "sepia"
    journal_preset: Optional[str] = None
    medium_preset: Optional[str] = None
    include_bleed: bool = False
    width_mm: Optional[float] = None
    height_mm: Optional[float] = None
    width_in: Optional[float] = None
    height_in: Optional[float] = None
    dpi: int = 600
    facet_col: Optional[str] = None
    extra_options: Dict[str, Any] = field(default_factory=dict)
    post_plot_hook: Optional[Callable[[Any, Any], None]] = None

    @classmethod
    def from_plot_config(cls, cfg: Any) -> "PublicationPlotConfig":
        """Upcast a legacy ``PlotConfig`` (or copy a ``PublicationPlotConfig``) safely."""
        if isinstance(cfg, cls):
            return cfg
        extra = dict(getattr(cfg, "extra_options", None) or {})
        raw_annots = extra.get("annotations") or []
        annots: List[AnnotationSpec] = []
        for a in raw_annots:
            if isinstance(a, AnnotationSpec):
                annots.append(a)
            elif isinstance(a, dict) and "x" in a and "y" in a and "text" in a:
                annots.append(AnnotationSpec(**a))
        raw_refs = extra.get("reference_lines") or []
        refs: List[ReferenceLineSpec] = []
        for r in raw_refs:
            if isinstance(r, ReferenceLineSpec):
                refs.append(r)
            elif isinstance(r, dict):
                refs.append(ReferenceLineSpec(**r))
        return cls(
            chart_type=getattr(cfg, "chart_type", "bar"),
            x_col=getattr(cfg, "x_col", ""),
            y_col=getattr(cfg, "y_col", None),
            color_col=getattr(cfg, "color_col", None),
            agg_func=getattr(cfg, "agg_func", "sum"),
            title=getattr(cfg, "title", "Visual Analytics"),
            subtitle=str(extra.get("subtitle", "") or ""),
            short_caption=str(getattr(cfg, "short_caption", "") or extra.get("short_caption", "") or ""),
            caption=str(getattr(cfg, "caption", "") or extra.get("caption", "") or ""),
            x_label=getattr(cfg, "x_label", None),
            y_label=getattr(cfg, "y_label", None),
            palette=getattr(cfg, "palette", "tableau10"),
            width=int(getattr(cfg, "width", 760)),
            height=int(getattr(cfg, "height", 440)),
            show_grid=bool(getattr(cfg, "show_grid", True)),
            show_legend=bool(getattr(cfg, "show_legend", True)),
            show_labels=bool(getattr(cfg, "show_labels", False)),
            label_fmt=str(extra.get("label_fmt", "{:.2g}")),
            show_error_bars=bool(getattr(cfg, "show_error_bars", False)),
            error_col=getattr(cfg, "error_col", None),
            significance_brackets=getattr(cfg, "significance_brackets", None),
            annotations=annots,
            reference_lines=refs,
            ci_low_col=extra.get("ci_low_col"),
            ci_high_col=extra.get("ci_high_col"),
            start_col=extra.get("start_col"),
            end_col=extra.get("end_col"),
            source_col=extra.get("source_col"),
            target_col=extra.get("target_col"),
            value_col=extra.get("value_col"),
            chr_col=extra.get("chr_col"),
            pval_col=extra.get("pval_col"),
            log_x=bool(extra.get("log_x", False)),
            log_y=bool(extra.get("log_y", False)),
            xlim=extra.get("xlim"),
            ylim=extra.get("ylim"),
            tick_rotation=extra.get("tick_rotation"),
            secondary_y_col=extra.get("secondary_y_col"),
            secondary_y_label=extra.get("secondary_y_label"),
            theme=str(extra.get("theme", "light") or "light"),
            journal_preset=extra.get("journal_preset"),
            medium_preset=getattr(cfg, "medium_preset", None) or extra.get("medium_preset"),
            include_bleed=bool(getattr(cfg, "include_bleed", False) or extra.get("include_bleed", False)),
            width_mm=getattr(cfg, "width_mm", None),
            height_mm=getattr(cfg, "height_mm", None),
            width_in=getattr(cfg, "width_in", None),
            height_in=getattr(cfg, "height_in", None),
            dpi=int(extra.get("dpi", 600)),
            facet_col=getattr(cfg, "facet_col", None),
            extra_options=extra,
            post_plot_hook=extra.get("post_plot_hook"),
        )


# ==============================================================================
# PublicationPlotterEngine
# ==============================================================================

class PublicationPlotterEngine:
    """
    Matplotlib + optional Seaborn publication-grade scientific visualization engine.
    Implements 27+ scientific chart families, asymmetric GridSpec multi-panel layouts,
    Type-42 vector PDF / SVG / 600-DPI PNG export, and runnable Python code generation.
    """

    CHART_FAMILIES: Tuple[str, ...] = (
        "bar",
        "horizontal_bar",
        "line",
        "area",
        "scatter",
        "histogram",
        "box",
        "violin",
        "box_jitter",
        "raincloud",
        "lollipop",
        "dumbbell",
        "pie",
        "donut",
        "heatmap",
        "annotated_heatmap",
        "forest",
        "kaplan_meier",
        "volcano",
        "roc_pr",
        "bland_altman",
        "faceted",
        "gantt",
        "upset",
        "sankey",
        "manhattan",
        "qq",
    )

    PALETTES: Dict[str, List[str]] = {
        "okabe_ito": [
            "#E69F00", "#56B4E9", "#009E73", "#F0E442",
            "#0072B2", "#D55E00", "#CC79A7", "#000000",
        ],
        "okabe-ito": [
            "#E69F00", "#56B4E9", "#009E73", "#F0E442",
            "#0072B2", "#D55E00", "#CC79A7", "#000000",
        ],
        "nature": [
            "#E64B35", "#4DBBD5", "#00A087", "#3C5488",
            "#F39B7F", "#8491B4", "#91D1C2", "#DC0000", "#7E6148", "#B09C85",
        ],
        "science": [
            "#3B4992", "#EE0000", "#008B45", "#631879",
            "#008280", "#BB0021", "#5F559B", "#A20056", "#808180", "#1B1919",
        ],
        "bioinformatics": [
            "#0072B2", "#D55E00", "#009E73", "#CC79A7",
            "#E69F00", "#56B4E9", "#3C5488", "#8491B4",
        ],
        "viridis": [
            "#440154", "#482878", "#3e4a89", "#31688e", "#26828e",
            "#1f9e89", "#35b779", "#6ece58", "#b5de2b", "#fde725",
        ],
        "tableau10": [
            "#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f",
            "#edc949", "#af7aa1", "#ff9da7", "#9c755f", "#bab0ab",
        ],
        "sunset": [
            "#f3722c", "#f8961e", "#f9844a", "#f9c74f", "#90be6d",
            "#43aa8b", "#4d908e", "#577590", "#277da1",
        ],
        "emerald": [
            "#059669", "#10b981", "#34d399", "#6ee7b7", "#047857",
            "#065f46", "#022c22",
        ],
        "slate": [
            "#3b82f6", "#6366f1", "#8b5cf6", "#ec4899", "#f43f5e",
            "#06b6d4", "#14b8a6", "#10b981", "#84cc16", "#eab308",
        ],
    }

    JOURNAL_PRESETS_MM: Dict[str, Tuple[float, float]] = {
        "Single Column (85mm)": (85.0, 65.0),
        "1.5 Column (120mm)": (120.0, 85.0),
        "Double Column (170mm)": (170.0, 120.0),
        "Full Page (180x220mm)": (180.0, 220.0),
        "nature_single": (89.0, 68.0),
        "nature_double": (183.0, 128.0),
        "bioinformatics_single": (86.0, 66.0),
        "bioinformatics_double": (178.0, 125.0),
        "ajhg_double": (174.0, 125.0),
        "genome_medicine_double": (170.0, 125.0),
    }

    MEDIUM_PRESETS: Dict[str, PhysicalMediumPreset] = PHYSICAL_MEDIUM_PRESETS

    THEMES: Dict[str, Dict[str, str]] = {
        "light": {
            "fig_bg": "#FFFFFF",
            "ax_bg": "#FFFFFF",
            "text": "#1E293B",
            "muted": "#475569",
            "spine": "#475569",
            "grid": "#E2E8F0",
            "neutral": "#94A3B8",
        },
        "dark": {
            "fig_bg": "#0F172A",
            "ax_bg": "#1E293B",
            "text": "#F8FAFC",
            "muted": "#CBD5E1",
            "spine": "#94A3B8",
            "grid": "#334155",
            "neutral": "#64748B",
        },
        "sepia": {
            "fig_bg": "#FAF4E6",
            "ax_bg": "#FFFDF7",
            "text": "#2F251B",
            "muted": "#5C4D3C",
            "spine": "#7C6A56",
            "grid": "#E6DAC2",
            "neutral": "#8C7A65",
        },
    }

    _CANONICAL_HEX_CASE: Dict[str, str] = {
        "#e69f00": "#E69F00",
        "#56b4e9": "#56B4E9",
        "#009e73": "#009E73",
        "#f0e442": "#F0E442",
        "#0072b2": "#0072B2",
        "#d55e00": "#D55E00",
        "#cc79a7": "#CC79A7",
    }

    @classmethod
    def is_available(cls) -> bool:
        return bool(MATPLOTLIB_AVAILABLE and plt is not None and np is not None)

    @classmethod
    def get_theme_tokens(cls, theme: str = "light") -> Dict[str, str]:
        key = str(theme or "light").strip().lower()
        return cls.THEMES.get(key, cls.THEMES["light"])

    @classmethod
    def get_colors(cls, palette_name: str, count: int) -> List[str]:
        key = (palette_name or "okabe_ito").strip().lower().replace(" ", "_")
        base = cls.PALETTES.get(key, cls.PALETTES["okabe_ito"])
        n = max(1, int(count))
        return [base[i % len(base)] for i in range(n)][:count]

    @classmethod
    def apply_medium_preset_rcparams(
        cls,
        medium_id: str,
        *,
        theme: str = "light",
        dpi: Optional[int] = None,
        include_bleed: bool = False,
    ) -> Dict[str, Any]:
        """Build multi-scale Matplotlib ``rcParams`` for a physical target medium preset."""
        return apply_medium_preset_rcparams(
            medium_id,
            theme_tokens=cls.get_theme_tokens(theme),
            dpi=dpi,
            include_bleed=include_bleed,
        )

    @classmethod
    def _build_rc_params(
        cls,
        theme: str = "light",
        dpi: int = 600,
        medium_preset: Optional[str] = None,
    ) -> Dict[str, Any]:
        t = cls.get_theme_tokens(theme)
        rc: Dict[str, Any] = {
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "svg.fonttype": "none",
            "figure.constrained_layout.use": True,
            "figure.facecolor": t["fig_bg"],
            "axes.facecolor": t["ax_bg"],
            "axes.edgecolor": t["spine"],
            "axes.labelcolor": t["text"],
            "axes.titlecolor": t["text"],
            "text.color": t["text"],
            "xtick.color": t["muted"],
            "ytick.color": t["muted"],
            "grid.color": t["grid"],
            "grid.linewidth": 0.65,
            "grid.linestyle": "-",
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.linewidth": 0.85,
            "xtick.major.width": 0.75,
            "ytick.major.width": 0.75,
            "xtick.major.size": 3.5,
            "ytick.major.size": 3.5,
            "font.family": "sans-serif",
            "font.sans-serif": ["DejaVu Sans", "Liberation Sans", "Helvetica", "Arial", "sans-serif"],
            "axes.titlesize": 10.5,
            "axes.titleweight": "bold",
            "axes.labelsize": 9.0,
            "xtick.labelsize": 8.0,
            "ytick.labelsize": 8.0,
            "legend.fontsize": 7.8,
            "legend.frameon": False,
            "savefig.dpi": _safe_dpi(dpi, default=600),
            "savefig.facecolor": t["fig_bg"],
        }
        if medium_preset:
            rc.update(
                apply_medium_preset_rcparams(
                    medium_preset,
                    theme_tokens=t,
                    dpi=_safe_dpi(dpi, default=600),
                )
            )
        return rc

    @classmethod
    def _resolve_figsize_in(cls, cfg: PublicationPlotConfig) -> Tuple[float, float, Optional[str], Optional[str]]:
        """Resolve Matplotlib figure size in inches plus optional SVG physical mm/in attributes."""
        w_mm = cfg.width_mm
        h_mm = cfg.height_mm
        if (w_mm is None or h_mm is None) and cfg.medium_preset:
            preset = get_medium_preset(cfg.medium_preset)
            w_mm = preset.width_mm
            h_mm = preset.height_mm
        if (w_mm is None or h_mm is None) and cfg.journal_preset:
            preset_key = str(cfg.journal_preset).strip()
            dims = cls.JOURNAL_PRESETS_MM.get(preset_key)
            if dims is None:
                low = preset_key.lower()
                for k, v in cls.JOURNAL_PRESETS_MM.items():
                    if k.lower() == low:
                        dims = v
                        break
            if dims is not None:
                w_mm, h_mm = dims
        if w_mm is not None and h_mm is not None:
            wm = _safe_pos_dim(w_mm, 170.0, 20.0, 2000.0)
            hm = _safe_pos_dim(h_mm, 110.0, 20.0, 2000.0)
            return (
                max(2.0, wm / 25.4),
                max(1.5, hm / 25.4),
                f"{wm:.2f}mm",
                f"{hm:.2f}mm",
            )
        if cfg.width_in is not None and cfg.height_in is not None:
            wi = _safe_pos_dim(cfg.width_in, 6.7, 1.0, 80.0)
            hi = _safe_pos_dim(cfg.height_in, 4.3, 1.0, 80.0)
            return (
                max(2.0, wi),
                max(1.5, hi),
                f"{wi:.2f}in",
                f"{hi:.2f}in",
            )
        w_px = _safe_pos_dim(cfg.width, 760.0, 200.0, 4000.0)
        h_px = _safe_pos_dim(cfg.height, 440.0, 160.0, 4000.0)
        return (
            max(3.2, w_px / 96.0),
            max(2.2, h_px / 96.0),
            None,
            None,
        )

    @staticmethod
    def _to_float(val: Any) -> Optional[float]:
        if val is None or isinstance(val, bool):
            return None
        if isinstance(val, (int, float)):
            fv = float(val)
            return fv if math.isfinite(fv) else None
        s = str(val).replace(",", "").strip()
        if not s:
            return None
        try:
            fv = float(s)
            return fv if math.isfinite(fv) else None
        except ValueError:
            return None

    @classmethod
    def _parse_date_or_num(cls, val: Any) -> Tuple[Optional[float], bool]:
        """Parse numeric coordinate OR ISO date string (YYYY-MM-DD) returning ``(float_val, is_date)``."""
        fv = cls._to_float(val)
        if fv is not None:
            return fv, False
        s = str(val or "").strip()
        if not s:
            return None, False
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m"):
            try:
                dt = datetime.datetime.strptime(s[:19], fmt)
                return float(dt.toordinal()), True
            except ValueError:
                continue
        return None, False

    @staticmethod
    def _format_val(val: float, fmt: str = "{:.2g}") -> str:
        try:
            return fmt.format(val)
        except Exception as exc:
            log_suppressed(_logger, f"Label format {fmt!r} failed for {val!r}", exc)
            return f"{val:.2f}"

    @staticmethod
    def _normalize_chart_key(raw: str) -> str:
        key = str(raw or "bar").strip().lower().replace("-", "_").replace(" ", "_")
        aliases = {
            "bar_chart": "bar",
            "horizontal_bar_chart": "horizontal_bar",
            "line_chart": "line",
            "area_chart": "area",
            "scatter_plot": "scatter",
            "box_plot": "box",
            "pie_chart": "pie",
            "donut_chart": "donut",
            "violin_plot": "violin",
            "box_+_jitter": "box_jitter",
            "box_+_jitter_plot": "box_jitter",
            "box_jitter_plot": "box_jitter",
            "raincloud_plot": "raincloud",
            "lollipop_chart": "lollipop",
            "dumbbell_plot": "dumbbell",
            "forest_plot": "forest",
            "kaplan_meier_survival": "kaplan_meier",
            "survival": "kaplan_meier",
            "volcano_plot": "volcano",
            "roc": "roc_pr",
            "pr": "roc_pr",
            "roc_/_pr": "roc_pr",
            "roc_/_pr_curve": "roc_pr",
            "roc_pr_curve": "roc_pr",
            "bland_altman_plot": "bland_altman",
            "small_multiples": "faceted",
            "faceted_small_multiples": "faceted",
            "staggered_gantt": "gantt",
            "gantt_chart": "gantt",
            "upset_plot": "upset",
            "sankey_flow": "sankey",
            "sankey_diagram": "sankey",
            "manhattan_plot": "manhattan",
            "q_q_plot": "qq",
            "qq_plot": "qq",
            "multi_panel_figure": "multi_panel",
        }
        return aliases.get(key, key)

    @staticmethod
    def _first_matching_col(dataset: TabularDataset, candidates: Sequence[str], exclude: Sequence[str] = ()) -> Optional[str]:
        ex = set(exclude)
        lower_map = {c.lower(): c for c in dataset.columns if c not in ex}
        for cand in candidates:
            if cand in lower_map:
                return lower_map[cand]
        for cand in candidates:
            for lc, orig in lower_map.items():
                if cand in lc:
                    return orig
        return None

    @staticmethod
    def _numeric_cols(dataset: TabularDataset) -> List[str]:
        return [c for c in dataset.columns if dataset.col_types.get(c) == "numeric"]

    @staticmethod
    def _categorical_cols(dataset: TabularDataset) -> List[str]:
        return [c for c in dataset.columns if dataset.col_types.get(c) != "numeric"]

    @classmethod
    def _apply_despine_and_grid(cls, ax: Any, cfg: PublicationPlotConfig, grid_axis: str = "y") -> None:
        t = cls.get_theme_tokens(cfg.theme)
        preset = get_medium_preset(cfg.medium_preset) if cfg.medium_preset else None
        spine_lw = preset.min_stroke_pt if preset is not None else 0.85
        grid_lw = preset.min_stroke_pt if preset is not None else 0.65
        tick_sz = preset.min_body_font_pt if preset is not None else 8.0
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        for sp in ("left", "bottom"):
            ax.spines[sp].set_color(t["spine"])
            ax.spines[sp].set_linewidth(spine_lw)
        ax.set_facecolor(t["ax_bg"])
        ax.tick_params(colors=t["muted"], labelsize=tick_sz, width=spine_lw)
        if cfg.show_grid and grid_axis:
            ax.grid(True, axis=grid_axis, color=t["grid"], linewidth=grid_lw, alpha=0.85)
            ax.set_axisbelow(True)
        else:
            ax.grid(False)

    @classmethod
    def _set_titles(cls, ax: Any, cfg: PublicationPlotConfig, panel_label: Optional[str] = None) -> None:
        t = cls.get_theme_tokens(cfg.theme)
        preset = get_medium_preset(cfg.medium_preset) if cfg.medium_preset else None
        title_sz = preset.min_title_font_pt if preset is not None else 10.2
        panel_sz = round(preset.min_title_font_pt * 1.05, 2) if preset is not None else 11.5
        title_txt = str(cfg.title or "").strip()
        sub_txt = str(cfg.subtitle or "").strip()
        # Wrap long titles proportionally to the axis physical width so they NEVER clip off margins
        fig = ax.get_figure()
        ax_w_in = 5.5
        if fig is not None:
            try:
                fw, _fh = fig.get_size_inches()
                pos = ax.get_position()
                ax_w_in = max(1.8, float(fw) * max(0.28, float(pos.width)))
            except Exception:
                ax_w_in = 5.5
        wrap_chars = max(26, min(72, int(round((ax_w_in * 72.0) / max(6.0, title_sz * 0.56)))))
        if title_txt and "\n" not in title_txt and len(title_txt) > wrap_chars:
            title_txt = textwrap.fill(title_txt, width=wrap_chars)
        if sub_txt and "\n" not in sub_txt and len(sub_txt) > wrap_chars:
            sub_txt = textwrap.fill(sub_txt, width=wrap_chars)
        full_title = f"{title_txt}\n{sub_txt}" if (title_txt and sub_txt) else (title_txt or sub_txt)
        if full_title:
            pad_pt = 26.0 if getattr(ax, "_mw_top_legend", False) else 10.0
            ax.set_title(
                full_title,
                fontsize=title_sz,
                fontweight="bold",
                color=t["text"],
                pad=pad_pt,
                loc="left" if panel_label else "center",
            )
        if panel_label:
            lbl_y = 1.11 if getattr(ax, "_mw_top_legend", False) else 1.04
            ax.text(
                -0.06,
                lbl_y,
                panel_label,
                transform=ax.transAxes,
                fontsize=panel_sz,
                fontweight="bold",
                color=t["text"],
                va="bottom",
                ha="right",
            )

    @classmethod
    def _enforce_medium_preset_floors(cls, fig: Any, medium_preset: Optional[str]) -> None:
        """Promote any sub-floor text or non-zero vector strokes on ``fig`` to the medium's optical floors."""
        if not medium_preset or fig is None:
            return
        preset = get_medium_preset(medium_preset)
        min_body = preset.min_body_font_pt
        min_title = preset.min_title_font_pt
        min_stroke = preset.min_stroke_pt

        def _bump_text(txt_obj: Any, floor_pt: float) -> None:
            if txt_obj is None or not hasattr(txt_obj, "get_fontsize"):
                return
            try:
                cur = float(txt_obj.get_fontsize())
                if math.isfinite(cur) and cur < floor_pt:
                    txt_obj.set_fontsize(floor_pt)
            except Exception as exc:
                log_suppressed(_logger, "Could not enforce text optical floor", exc)

        suptitle_obj = getattr(fig, "_suptitle", None)
        if suptitle_obj is not None:
            _bump_text(suptitle_obj, min_title)
        for ft in getattr(fig, "texts", []) or []:
            _bump_text(ft, min_body)

        for ax in getattr(fig, "axes", []) or []:
            _bump_text(ax.title, min_title)
            _bump_text(ax.xaxis.label, min_body)
            _bump_text(ax.yaxis.label, min_body)
            existing_tick_sz = [
                float(lbl.get_fontsize())
                for lbl in list(ax.get_xticklabels()) + list(ax.get_yticklabels())
                if math.isfinite(float(lbl.get_fontsize()))
            ]
            eff_tick_sz = (
                min(existing_tick_sz)
                if existing_tick_sz and min(existing_tick_sz) >= min_body
                else min_body
            )
            ax.tick_params(axis="both", which="both", labelsize=eff_tick_sz, width=min_stroke)
            for lbl in list(ax.get_xticklabels()) + list(ax.get_yticklabels()):
                _bump_text(lbl, min_body)
            for t_artist in getattr(ax, "texts", []) or []:
                _bump_text(t_artist, min_body)
            leg = ax.get_legend()
            if leg is not None:
                _bump_text(leg.get_title(), min_body)
                for lt in leg.get_texts():
                    _bump_text(lt, min_body)
            for spine in ax.spines.values():
                if spine.get_visible():
                    lw = float(spine.get_linewidth() or 0.0)
                    if 0.0 < lw < min_stroke:
                        spine.set_linewidth(min_stroke)
            for ln in (
                list(ax.lines)
                + list(ax.get_xticklines())
                + list(ax.get_yticklines())
                + list(ax.get_xgridlines())
                + list(ax.get_ygridlines())
            ):
                lw = float(ln.get_linewidth() or 0.0)
                if 0.0 < lw < min_stroke:
                    ln.set_linewidth(min_stroke)
            for patch in ax.patches:
                lw = float(patch.get_linewidth() or 0.0)
                if 0.0 < lw < min_stroke:
                    patch.set_linewidth(min_stroke)
            for coll in ax.collections:
                lws = coll.get_linewidths()
                if lws is not None and len(lws) > 0:
                    bumped = [max(float(v), min_stroke) if float(v) > 0.0 else 0.0 for v in lws]
                    coll.set_linewidths(bumped)

    @classmethod
    def _apply_overlays(
        cls,
        fig: Any,
        ax: Any,
        dataset: TabularDataset,
        cfg: PublicationPlotConfig,
        category_positions: Optional[Dict[str, float]] = None,
    ) -> None:
        """Apply universal overlays: log scales, limits, tick rotation, reference lines/bands,
        significance brackets, annotations, secondary Y-axis, and post_plot_hook(fig, ax)."""
        t = cls.get_theme_tokens(cfg.theme)
        cat_pos = category_positions or {}

        # 1. Log scales (guard against non-positive values)
        if cfg.log_x:
            try:
                xmin, xmax = ax.get_xlim()
                if xmax > 0:
                    ax.set_xscale("log")
                    if xmin <= 0:
                        ax.set_xlim(left=max(1e-6, xmax * 1e-4))
            except Exception as exc:
                log_suppressed(_logger, "Could not apply log X scale", exc)
        if cfg.log_y:
            try:
                ymin, ymax = ax.get_ylim()
                if ymax > 0:
                    ax.set_yscale("log")
                    if ymin <= 0:
                        ax.set_ylim(bottom=max(1e-6, ymax * 1e-4))
            except Exception as exc:
                log_suppressed(_logger, "Could not apply log Y scale", exc)

        # 2. Explicit limits
        if cfg.xlim is not None and len(cfg.xlim) == 2:
            ax.set_xlim(float(cfg.xlim[0]), float(cfg.xlim[1]))
        if cfg.ylim is not None and len(cfg.ylim) == 2:
            ax.set_ylim(float(cfg.ylim[0]), float(cfg.ylim[1]))

        # 3. Tick rotation
        if cfg.tick_rotation is not None:
            rot = float(cfg.tick_rotation)
            ha = "right" if rot > 0 else ("left" if rot < 0 else "center")
            for lbl in ax.get_xticklabels():
                lbl.set_rotation(rot)
                lbl.set_ha(ha)

        # 4. Reference lines & shaded bands
        for ref in cfg.reference_lines or []:
            if not isinstance(ref, ReferenceLineSpec):
                continue
            axis_name = str(ref.axis or "y").strip().lower()
            if ref.span_end is not None:
                lo, hi = sorted([float(ref.value), float(ref.span_end)])
                if axis_name == "x":
                    art = ax.axvspan(lo, hi, color=ref.color, alpha=float(ref.alpha), zorder=1)
                else:
                    art = ax.axhspan(lo, hi, color=ref.color, alpha=float(ref.alpha), zorder=1)
                art.set_gid("ref-span")
                if ref.label:
                    if axis_name == "x":
                        yl = ax.get_ylim()
                        ax.text((lo + hi) / 2.0, yl[1] - 0.04 * (yl[1] - yl[0]), ref.label, color=ref.color, fontsize=7.5, ha="center", va="top")
                    else:
                        xl = ax.get_xlim()
                        ax.text(xl[1] - 0.02 * (xl[1] - xl[0]), (lo + hi) / 2.0, ref.label, color=ref.color, fontsize=7.5, ha="right", va="center")
            else:
                if axis_name == "x":
                    ln = ax.axvline(float(ref.value), color=ref.color, linestyle=ref.linestyle, linewidth=float(ref.linewidth), zorder=3)
                    ln.set_gid("ref-line")
                    if ref.label:
                        yl = ax.get_ylim()
                        ax.text(float(ref.value), yl[1] - 0.03 * (yl[1] - yl[0]), f" {ref.label}", color=ref.color, fontsize=7.8, ha="left", va="top", fontweight="semibold")
                else:
                    ln = ax.axhline(float(ref.value), color=ref.color, linestyle=ref.linestyle, linewidth=float(ref.linewidth), zorder=3)
                    ln.set_gid("ref-line")
                    if ref.label:
                        xl = ax.get_xlim()
                        ax.text(xl[1], float(ref.value), f" {ref.label}", color=ref.color, fontsize=7.8, ha="right", va="bottom", fontweight="semibold")

        # 5. Statistical significance brackets (* / ** / *** / p=...)
        if cfg.significance_brackets:
            ylo, yhi = ax.get_ylim()
            yspan = max(1e-9, yhi - ylo)
            step = 0.095 * yspan
            drawn = 0
            for idx, br in enumerate(cfg.significance_brackets):
                if not isinstance(br, dict):
                    continue
                g1 = br.get("group1", br.get("x1"))
                g2 = br.get("group2", br.get("x2"))
                x1 = cat_pos.get(str(g1), cls._to_float(g1))
                x2 = cat_pos.get(str(g2), cls._to_float(g2))
                if x1 is None or x2 is None:
                    continue
                pv = br.get("p_value")
                lbl = str(br.get("label") or "").strip()
                if not lbl and pv is not None:
                    pf = float(pv)
                    if pf < 0.001:
                        lbl = "***"
                    elif pf < 0.01:
                        lbl = "**"
                    elif pf < 0.05:
                        lbl = "*"
                    else:
                        lbl = f"p={pf:.2g}"
                lbl = lbl or "ns"
                yb = yhi + (0.04 + drawn * 0.11) * yspan
                tip = 0.025 * yspan
                line_b, = ax.plot([x1, x1, x2, x2], [yb - tip, yb, yb, yb - tip], color=t["text"], linewidth=1.05, clip_on=False)
                line_b.set_gid("sig-bracket")
                txt_b = ax.text((x1 + x2) / 2.0, yb + 0.012 * yspan, lbl, ha="center", va="bottom", fontsize=8.5, fontweight="bold", color=t["text"])
                txt_b.set_gid("sig-bracket")
                drawn += 1
            if drawn > 0:
                ax.set_ylim(ylo, yhi + (0.14 + drawn * 0.11) * yspan)

        # 6. Arbitrary ax.annotate callouts with arrows
        for ann in cfg.annotations or []:
            if not isinstance(ann, AnnotationSpec):
                continue
            ax_x = cat_pos.get(str(ann.x), cls._to_float(ann.x))
            if ax_x is None:
                continue
            ax_y = float(ann.y)
            if ann.xytext is not None:
                tx = cat_pos.get(str(ann.xytext[0]), cls._to_float(ann.xytext[0]))
                xytext = (ax_x if tx is None else tx, float(ann.xytext[1]))
                textcoords = "data"
            else:
                xytext = (14.0, 14.0)
                textcoords = "offset points"
            arrowprops = (
                {"arrowstyle": "->", "color": ann.color, "lw": 0.9, "connectionstyle": "arc3,rad=0.12"}
                if ann.arrow
                else None
            )
            a_obj = ax.annotate(
                str(ann.text),
                xy=(ax_x, ax_y),
                xytext=xytext,
                textcoords=textcoords,
                fontsize=float(ann.fontsize),
                fontweight=ann.fontweight,
                color=ann.color,
                ha=ann.ha,
                va="bottom",
                arrowprops=arrowprops,
            )
            a_obj.set_gid("mw-annotation")

        # 7. Secondary Y-axis overlay
        if cfg.secondary_y_col and cfg.secondary_y_col in dataset.columns:
            x_col = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
            if x_col and x_col in dataset.columns:
                sec_agg = dataset.aggregate(x_col, cfg.secondary_y_col, cfg.agg_func)
                if sec_agg:
                    ax2 = ax.twinx()
                    ax2.spines["top"].set_visible(False)
                    ax2.spines["right"].set_visible(True)
                    ax2.spines["right"].set_color("#D55E00")
                    sec_xs: List[float] = []
                    sec_ys: List[float] = []
                    for idx, (k, v) in enumerate(sec_agg.items()):
                        px = cat_pos.get(str(k), cls._to_float(k))
                        sec_xs.append(float(idx) if px is None else float(px))
                        sec_ys.append(float(v))
                    ax2.plot(sec_xs, sec_ys, color="#D55E00", marker="D", markersize=4.2, linewidth=1.6, linestyle="-", label=cfg.secondary_y_col)
                    ax2.set_ylabel(cfg.secondary_y_label or cfg.secondary_y_col, color="#D55E00", fontsize=8.8)
                    ax2.tick_params(axis="y", colors="#D55E00", labelsize=8.0)

        # 8. User post_plot_hook(fig, ax)
        if callable(cfg.post_plot_hook):
            cfg.post_plot_hook(fig, ax)

    # ==========================================================================
    # Core Chart Dispatch (Single-Axis & Compound Sub-GridSpec Slots)
    # ==========================================================================

    @classmethod
    def _render_into_slot(
        cls,
        fig: Any,
        subplot_spec: Any,
        dataset: TabularDataset,
        cfg: PublicationPlotConfig,
        *,
        panel_label: Optional[str] = None,
        panel_idx: Optional[int] = None,
        panel_hook: Optional[Callable[[Any, Any], None]] = None,
    ) -> Any:
        """Render any of the 27+ chart families cleanly into a GridSpec slot."""
        ctype = cls._normalize_chart_key(cfg.chart_type)

        # Compound multi-axes chart types use subplot_spec.subgridspec(...)
        if ctype == "upset":
            primary_ax = cls._plot_upset(fig, subplot_spec, dataset, cfg, panel_label=panel_label, panel_idx=panel_idx)
            if callable(cfg.post_plot_hook):
                cfg.post_plot_hook(fig, primary_ax)
            if callable(panel_hook):
                panel_hook(fig, primary_ax)
            return primary_ax
        if ctype == "roc_pr":
            primary_ax = cls._plot_roc_pr(fig, subplot_spec, dataset, cfg, panel_label=panel_label, panel_idx=panel_idx)
            if callable(cfg.post_plot_hook):
                cfg.post_plot_hook(fig, primary_ax)
            if callable(panel_hook):
                panel_hook(fig, primary_ax)
            return primary_ax
        if ctype == "faceted":
            primary_ax = cls._plot_faceted(fig, subplot_spec, dataset, cfg, panel_label=panel_label, panel_idx=panel_idx)
            if callable(cfg.post_plot_hook):
                cfg.post_plot_hook(fig, primary_ax)
            if callable(panel_hook):
                panel_hook(fig, primary_ax)
            return primary_ax

        ax = fig.add_subplot(subplot_spec)
        if panel_idx is not None:
            ax.set_gid(f"mw_panel_{panel_idx}")

        dispatch: Dict[str, Callable[..., Dict[str, float]]] = {
            "bar": cls._plot_bar,
            "grouped_bar": cls._plot_bar,
            "stacked_bar": cls._plot_stacked_bar,
            "horizontal_bar": cls._plot_horizontal_bar,
            "line": cls._plot_line,
            "area": cls._plot_area,
            "scatter": cls._plot_scatter,
            "histogram": cls._plot_histogram,
            "box": cls._plot_box,
            "violin": cls._plot_violin,
            "box_jitter": cls._plot_box_jitter,
            "raincloud": cls._plot_raincloud,
            "lollipop": cls._plot_lollipop,
            "dumbbell": cls._plot_dumbbell,
            "pie": cls._plot_pie,
            "donut": cls._plot_donut,
            "heatmap": cls._plot_heatmap,
            "annotated_heatmap": cls._plot_annotated_heatmap,
            "forest": cls._plot_forest,
            "kaplan_meier": cls._plot_kaplan_meier,
            "volcano": cls._plot_volcano,
            "bland_altman": cls._plot_bland_altman,
            "gantt": cls._plot_gantt,
            "sankey": cls._plot_sankey,
            "manhattan": cls._plot_manhattan,
            "qq": cls._plot_qq,
        }
        plot_fn = dispatch.get(ctype, cls._plot_bar)
        cat_positions = plot_fn(fig, ax, dataset, cfg) or {}
        cls._set_titles(ax, cfg, panel_label=panel_label)
        cls._apply_overlays(fig, ax, dataset, cfg, category_positions=cat_positions)
        if callable(panel_hook):
            panel_hook(fig, ax)
        return ax

    @classmethod
    def _draw_empty_notice(cls, ax: Any, cfg: PublicationPlotConfig, msg: str) -> Dict[str, float]:
        t = cls.get_theme_tokens(cfg.theme)
        ax.set_facecolor(t["ax_bg"])
        ax.set_xticks([])
        ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_visible(False)
        ax.text(0.5, 0.5, msg, transform=ax.transAxes, ha="center", va="center", color=t["muted"], fontsize=9.5)
        return {}

    # ------------------------------------------------------------------
    # 1. Bar Chart
    # ------------------------------------------------------------------
    @classmethod
    def _plot_bar(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="y")
        x_col = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = cfg.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else x_col)
        if not x_col or x_col not in dataset.columns:
            return cls._draw_empty_notice(ax, cfg, "No data available for Bar Chart")

        t = cls.get_theme_tokens(cfg.theme)
        hue_col = cfg.color_col if (cfg.color_col and cfg.color_col in dataset.columns and cfg.color_col != x_col and cfg.color_col != y_col) else None

        if hue_col:
            cats = list(dict.fromkeys(str(v) for v in dataset.get_column_values(x_col) if v is not None))[:20]
            hues = list(dict.fromkeys(str(v) for v in dataset.get_column_values(hue_col) if v is not None))[:8]
            if not cats or not hues:
                return cls._draw_empty_notice(ax, cfg, "No grouped data for Bar Chart")
            colors = cls.get_colors(cfg.palette, len(hues))
            x_idx = np.arange(len(cats), dtype=float)
            group_w = 0.78 / max(1, len(hues))
            for h_i, h_val in enumerate(hues):
                sub = dataset.filter_rows(lambda r, hv=h_val: str(r.get(hue_col)) == hv)
                agg = sub.aggregate(x_col, y_col, cfg.agg_func)
                vals = [float(agg.get(c, 0.0)) for c in cats]
                offs = x_idx + (h_i - (len(hues) - 1) / 2.0) * group_w
                bars = ax.bar(offs, vals, width=group_w * 0.92, color=colors[h_i], alpha=0.92, edgecolor="none", label=h_val)
                for b in bars:
                    b.set_gid("mw_bar")
                if cfg.show_labels:
                    for bx, bv in zip(offs, vals):
                        va = "bottom" if bv >= 0 else "top"
                        ax.text(bx, bv, cls._format_val(bv, cfg.label_fmt), ha="center", va=va, fontsize=7.2, color=t["text"])
            ax.axhline(0.0, color=t["spine"], linewidth=0.85)
            ax.set_xticks(x_idx)
            max_cat_len = max((len(c) for c in cats), default=0)
            rot = 25 if (len(cats) > 4 or max_cat_len > 11) else 0
            ax.set_xticklabels(cats, rotation=rot, ha="right" if rot else "center")
            if cfg.show_legend:
                leg = ax.legend(
                    loc="lower center",
                    bbox_to_anchor=(0.5, 1.01),
                    ncol=min(len(hues), 4),
                    frameon=False,
                    fontsize=7.6,
                    columnspacing=0.8,
                    handletextpad=0.35,
                )
                if leg is not None and hasattr(leg, "set_in_layout"):
                    leg.set_in_layout(False)
                ax._mw_top_legend = True
            # Add clean top headroom so value labels never touch top edge
            ymin, ymax = ax.get_ylim()
            if ymax > 0:
                ax.set_ylim(ymin, ymax * 1.12)
            ax.set_xlabel(cfg.x_label or x_col)
            ax.set_ylabel(cfg.y_label or y_col)
            return {c: float(i) for i, c in enumerate(cats)}

        agg_data = dataset.aggregate(x_col, y_col, cfg.agg_func)
        if not agg_data:
            return cls._draw_empty_notice(ax, cfg, "No data available for Bar Chart")
        cats = list(agg_data.keys())[:25]
        vals = [float(agg_data[c]) for c in cats]
        colors = cls.get_colors(cfg.palette, len(cats))
        x_idx = np.arange(len(cats), dtype=float)

        errs: Optional[List[float]] = None
        if cfg.show_error_bars or cfg.error_col:
            errs = []
            if cfg.error_col and cfg.error_col in dataset.columns:
                emap = dataset.aggregate(x_col, cfg.error_col, "mean")
                errs = [abs(float(emap.get(c, 0.0))) for c in cats]
            else:
                for cat in cats:
                    sub = dataset.filter_rows(lambda r, c=cat: str(r.get(x_col)) == str(c))
                    gvals = sub.get_numeric_values(y_col)
                    if len(gvals) >= 2:
                        errs.append(float(np.std(gvals, ddof=1)))
                    else:
                        errs.append(0.0)

        bars = ax.bar(x_idx, vals, width=0.66, color=colors, alpha=0.92, edgecolor="none")
        for b in bars:
            b.set_gid("mw_bar")

        if errs is not None and any(e > 0 for e in errs):
            eb = ax.errorbar(
                x_idx,
                vals,
                yerr=errs,
                fmt="none",
                ecolor=t["text"],
                elinewidth=1.2,
                capsize=3.5,
                capthick=1.1,
                zorder=4,
            )
            for child in eb.get_children():
                child.set_gid("error-bar")

        if cfg.show_labels:
            pad = max(1e-6, (max(vals) - min(0.0, min(vals))) * 0.025)
            for i, bv in enumerate(vals):
                e_off = errs[i] if errs else 0.0
                if bv >= 0:
                    ax.text(x_idx[i], bv + e_off + pad, cls._format_val(bv, cfg.label_fmt), ha="center", va="bottom", fontsize=7.8, color=t["text"])
                else:
                    ax.text(x_idx[i], bv - e_off - pad, cls._format_val(bv, cfg.label_fmt), ha="center", va="top", fontsize=7.8, color=t["text"])

        ax.axhline(0.0, color=t["spine"], linewidth=0.9)
        ax.set_xticks(x_idx)
        max_len = max((len(c) for c in cats), default=0)
        rot = 25 if (len(cats) > 5 or max_len > 12) else 0
        ax.set_xticklabels(cats, rotation=rot, ha="right" if rot else "center")
        ax.set_xlabel(cfg.x_label or x_col)
        ax.set_ylabel(cfg.y_label or y_col)
        ymin, ymax = ax.get_ylim()
        if ymax > 0 and cfg.show_labels:
            ax.set_ylim(ymin, ymax * 1.12)
        return {c: float(i) for i, c in enumerate(cats)}

    # ------------------------------------------------------------------
    # 1b. Stacked Bar Chart
    # ------------------------------------------------------------------
    @classmethod
    def _plot_stacked_bar(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="y")
        x_col = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = cfg.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else x_col)
        hue_col = cfg.color_col if (cfg.color_col and cfg.color_col in dataset.columns) else None
        if not x_col or not hue_col:
            return cls._plot_bar(fig, ax, dataset, cfg)
        cats = list(dict.fromkeys(str(v) for v in dataset.get_column_values(x_col) if v is not None))[:20]
        hues = list(dict.fromkeys(str(v) for v in dataset.get_column_values(hue_col) if v is not None))[:8]
        if not cats or not hues:
            return cls._draw_empty_notice(ax, cfg, "No data available for Stacked Bar Chart")
        colors = cls.get_colors(cfg.palette, len(hues))
        x_idx = np.arange(len(cats), dtype=float)
        bottom = np.zeros(len(cats), dtype=float)
        for h_i, h_val in enumerate(hues):
            sub = dataset.filter_rows(lambda r, hv=h_val: str(r.get(hue_col)) == hv)
            agg = sub.aggregate(x_col, y_col, cfg.agg_func)
            vals = np.array([max(0.0, float(agg.get(c, 0.0))) for c in cats], dtype=float)
            bars = ax.bar(x_idx, vals, width=0.62, bottom=bottom, color=colors[h_i], alpha=0.92, label=h_val)
            for b in bars:
                b.set_gid("mw_bar")
            bottom = bottom + vals
        ax.set_xticks(x_idx)
        max_len = max((len(c) for c in cats), default=0)
        rot = 25 if (len(cats) > 4 or max_len > 11) else 0
        ax.set_xticklabels(cats, rotation=rot, ha="right" if rot else "center")
        if cfg.show_legend:
            leg = ax.legend(
                loc="lower center",
                bbox_to_anchor=(0.5, 1.01),
                ncol=min(len(hues), 3),
                frameon=False,
                fontsize=7.6,
                columnspacing=0.9,
                handletextpad=0.4,
            )
            if leg is not None and hasattr(leg, "set_in_layout"):
                leg.set_in_layout(False)
            ax._mw_top_legend = True
        ax.set_xlabel(cfg.x_label or x_col)
        ax.set_ylabel(cfg.y_label or y_col)
        return {c: float(i) for i, c in enumerate(cats)}

    # ------------------------------------------------------------------
    # 2. Horizontal Bar Chart
    # ------------------------------------------------------------------
    @classmethod
    def _plot_horizontal_bar(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="x")
        x_col = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = cfg.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else x_col)
        agg = dataset.aggregate(x_col, y_col, cfg.agg_func)
        if not agg:
            return cls._draw_empty_notice(ax, cfg, "No data available for Horizontal Bar Chart")
        cats = list(agg.keys())[:20]
        vals = [float(agg[c]) for c in cats]
        colors = cls.get_colors(cfg.palette, len(cats))
        y_idx = np.arange(len(cats), dtype=float)
        bars = ax.barh(y_idx, vals, height=0.66, color=colors, alpha=0.92, edgecolor="none")
        for b in bars:
            b.set_gid("mw_bar")
        ax.axvline(0.0, color=cls.get_theme_tokens(cfg.theme)["spine"], linewidth=0.9)
        ax.set_yticks(y_idx)
        ax.set_yticklabels(cats)
        ax.invert_yaxis()
        if cfg.show_labels:
            t = cls.get_theme_tokens(cfg.theme)
            span = max(1e-6, max(abs(v) for v in vals))
            for i, bv in enumerate(vals):
                ha = "left" if bv >= 0 else "right"
                dx = 0.02 * span if bv >= 0 else -0.02 * span
                ax.text(bv + dx, y_idx[i], cls._format_val(bv, cfg.label_fmt), va="center", ha=ha, fontsize=7.8, color=t["text"])
        ax.set_xlabel(cfg.y_label or f"{cfg.agg_func.capitalize()}({y_col})")
        ax.set_ylabel(cfg.x_label or x_col)
        return {c: float(i) for i, c in enumerate(cats)}

    # ------------------------------------------------------------------
    # 3. Line Chart (with optional 95% CI shaded ribbon)
    # ------------------------------------------------------------------
    @classmethod
    def _plot_line(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="y")
        x_col = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = cfg.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else x_col)
        if not x_col or x_col not in dataset.columns:
            return cls._draw_empty_notice(ax, cfg, "No data available for Line Chart")

        t = cls.get_theme_tokens(cfg.theme)
        hue_col = cfg.color_col if (cfg.color_col and cfg.color_col in dataset.columns and cfg.color_col != x_col) else None
        is_x_num = dataset.col_types.get(x_col) == "numeric"

        def _plot_one_series(sub_ds: TabularDataset, color: str, label: Optional[str]) -> Dict[str, float]:
            grouped_y: Dict[str, List[float]] = {}
            grouped_lo: Dict[str, List[float]] = {}
            grouped_hi: Dict[str, List[float]] = {}
            ci_lo_c = cfg.ci_low_col if (cfg.ci_low_col and cfg.ci_low_col in sub_ds.columns) else None
            ci_hi_c = cfg.ci_high_col if (cfg.ci_high_col and cfg.ci_high_col in sub_ds.columns) else None
            xi = sub_ds.columns.index(x_col)
            yi = sub_ds.columns.index(y_col) if y_col in sub_ds.columns else xi
            loi = sub_ds.columns.index(ci_lo_c) if ci_lo_c else -1
            hii = sub_ds.columns.index(ci_hi_c) if ci_hi_c else -1

            for r in sub_ds.rows:
                if xi >= len(r) or yi >= len(r):
                    continue
                rx = r[xi]
                yv = cls._to_float(r[yi])
                if rx is None or str(rx) == "" or yv is None:
                    continue
                k = str(rx)
                grouped_y.setdefault(k, []).append(yv)
                if loi >= 0 and loi < len(r):
                    lv = cls._to_float(r[loi])
                    if lv is not None:
                        grouped_lo.setdefault(k, []).append(lv)
                if hii >= 0 and hii < len(r):
                    hv = cls._to_float(r[hii])
                    if hv is not None:
                        grouped_hi.setdefault(k, []).append(hv)

            if not grouped_y:
                return {}

            keys = list(grouped_y.keys())
            if is_x_num:
                keys.sort(key=lambda s: cls._to_float(s) or 0.0)
                xs = np.array([cls._to_float(k) or 0.0 for k in keys], dtype=float)
            else:
                xs = np.arange(len(keys), dtype=float)

            agg_fn_name = (cfg.agg_func or "mean").lower()
            ys = []
            lo_arr: List[Optional[float]] = []
            hi_arr: List[Optional[float]] = []
            for k in keys:
                arr = np.array(grouped_y[k], dtype=float)
                if agg_fn_name == "sum":
                    val = float(np.sum(arr))
                elif agg_fn_name == "median":
                    val = float(np.median(arr))
                elif agg_fn_name == "min":
                    val = float(np.min(arr))
                elif agg_fn_name == "max":
                    val = float(np.max(arr))
                elif agg_fn_name == "count":
                    val = float(len(arr))
                else:
                    val = float(np.mean(arr))
                ys.append(val)
                if k in grouped_lo and k in grouped_hi:
                    lo_arr.append(float(np.mean(grouped_lo[k])))
                    hi_arr.append(float(np.mean(grouped_hi[k])))
                elif len(arr) >= 2 and agg_fn_name in ("mean", "median"):
                    sem = float(np.std(arr, ddof=1) / math.sqrt(len(arr)))
                    lo_arr.append(val - 1.96 * sem)
                    hi_arr.append(val + 1.96 * sem)
                else:
                    lo_arr.append(None)
                    hi_arr.append(None)

            ax.plot(xs, ys, color=color, linewidth=2.0, marker="o", markersize=4.5, markerfacecolor=t["ax_bg"], markeredgewidth=1.6, label=label)
            if all(v is not None for v in lo_arr) and all(v is not None for v in hi_arr):
                ribbon = ax.fill_between(xs, [float(v) for v in lo_arr], [float(v) for v in hi_arr], color=color, alpha=0.18, linewidth=0)
                ribbon.set_gid("ci-ribbon")
            if cfg.show_labels:
                for px, py in zip(xs, ys):
                    ax.text(px, py, cls._format_val(py, cfg.label_fmt), ha="center", va="bottom", fontsize=7.5, color=t["text"])
            if not is_x_num:
                ax.set_xticks(xs)
                ax.set_xticklabels(keys, rotation=22 if len(keys) > 6 else 0, ha="right" if len(keys) > 6 else "center")
            return {k: float(px) for k, px in zip(keys, xs)}

        cat_pos: Dict[str, float] = {}
        if hue_col:
            hues = list(dict.fromkeys(str(v) for v in dataset.get_column_values(hue_col) if v is not None))[:8]
            colors = cls.get_colors(cfg.palette, len(hues))
            for idx, hv in enumerate(hues):
                sub = dataset.filter_rows(lambda r, h=hv: str(r.get(hue_col)) == h)
                pos_map = _plot_one_series(sub, colors[idx], hv)
                cat_pos.update(pos_map)
            if cfg.show_legend and hues:
                ax.legend(title=hue_col, frameon=False, fontsize=7.8)
        else:
            col = cls.get_colors(cfg.palette, 1)[0]
            cat_pos = _plot_one_series(dataset, col, None)

        if not cat_pos:
            return cls._draw_empty_notice(ax, cfg, "No data for Line Chart")
        ax.set_xlabel(cfg.x_label or x_col)
        ax.set_ylabel(cfg.y_label or y_col)
        return cat_pos

    # ------------------------------------------------------------------
    # 4. Area Chart
    # ------------------------------------------------------------------
    @classmethod
    def _plot_area(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="y")
        x_col = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = cfg.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else x_col)
        agg = dataset.aggregate(x_col, y_col, cfg.agg_func)
        if not agg:
            return cls._draw_empty_notice(ax, cfg, "No data for Area Chart")
        cats = list(agg.keys())[:30]
        vals = [float(agg[c]) for c in cats]
        xs = np.arange(len(cats), dtype=float)
        color = cls.get_colors(cfg.palette, 1)[0]
        ax.fill_between(xs, 0.0, vals, color=color, alpha=0.28)
        ax.plot(xs, vals, color=color, linewidth=2.0)
        ax.set_xticks(xs)
        ax.set_xticklabels(cats, rotation=22 if len(cats) > 6 else 0, ha="right" if len(cats) > 6 else "center")
        ax.set_xlabel(cfg.x_label or x_col)
        ax.set_ylabel(cfg.y_label or y_col)
        return {c: float(i) for i, c in enumerate(cats)}

    # ------------------------------------------------------------------
    # 5. Scatter Plot (with optional hue, bubble size, and OLS regline)
    # ------------------------------------------------------------------
    @classmethod
    def _plot_scatter(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="both")
        x_col = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = cfg.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else x_col)
        if not x_col or not y_col or x_col not in dataset.columns or y_col not in dataset.columns:
            return cls._draw_empty_notice(ax, cfg, "Valid X and Y columns required for Scatter Plot")

        xi = dataset.columns.index(x_col)
        yi = dataset.columns.index(y_col)
        hue_col = cfg.color_col if (cfg.color_col and cfg.color_col in dataset.columns) else None
        hi = dataset.columns.index(hue_col) if hue_col else -1
        size_col = cfg.extra_options.get("size_col")
        si = dataset.columns.index(size_col) if (size_col and size_col in dataset.columns) else -1
        is_x_num = dataset.col_types.get(x_col) == "numeric"

        cats_seen: List[str] = []
        pts: List[Tuple[float, float, str, float]] = []
        for r in dataset.rows:
            if xi >= len(r) or yi >= len(r):
                continue
            yv = cls._to_float(r[yi])
            if yv is None or r[xi] is None or str(r[xi]) == "":
                continue
            if is_x_num:
                xv = cls._to_float(r[xi])
                if xv is None:
                    continue
            else:
                cs = str(r[xi])
                if cs not in cats_seen:
                    cats_seen.append(cs)
                xv = float(cats_seen.index(cs))
            hv = str(r[hi]) if (hi >= 0 and hi < len(r) and r[hi] is not None) else "_all"
            sv = cls._to_float(r[si]) if (si >= 0 and si < len(r)) else None
            pts.append((xv, yv, hv, 36.0 if sv is None else max(16.0, min(260.0, abs(sv) * 6.0))))

        if not pts:
            return cls._draw_empty_notice(ax, cfg, "Numeric Y measure required for Scatter Plot")

        t = cls.get_theme_tokens(cfg.theme)
        hues = list(dict.fromkeys(p[2] for p in pts))
        colors = cls.get_colors(cfg.palette, len(hues))
        for idx, hv in enumerate(hues):
            sub = [p for p in pts if p[2] == hv]
            sx = np.array([p[0] for p in sub], dtype=float)
            sy = np.array([p[1] for p in sub], dtype=float)
            ss = np.array([p[3] for p in sub], dtype=float)
            ax.scatter(sx, sy, s=ss, color=colors[idx], alpha=0.82, edgecolors=t["ax_bg"], linewidths=0.7, label=None if hv == "_all" else hv)

        if is_x_num and cfg.extra_options.get("regline") and len(pts) >= 3:
            all_x = np.array([p[0] for p in pts], dtype=float)
            all_y = np.array([p[1] for p in pts], dtype=float)
            if SEABORN_AVAILABLE and sns is not None:
                sns.regplot(x=all_x, y=all_y, ax=ax, scatter=False, color=t["text"], line_kws={"linewidth": 1.4, "linestyle": "--"})
            else:
                slope, intercept = np.polyfit(all_x, all_y, 1)
                x_grid = np.linspace(float(np.min(all_x)), float(np.max(all_x)), 80)
                ax.plot(x_grid, slope * x_grid + intercept, color=t["text"], linestyle="--", linewidth=1.3)

        if not is_x_num and cats_seen:
            ax.set_xticks(np.arange(len(cats_seen), dtype=float))
            ax.set_xticklabels(cats_seen, rotation=22 if len(cats_seen) > 5 else 0, ha="right" if len(cats_seen) > 5 else "center")
        if hue_col and cfg.show_legend and len(hues) > 1:
            ax.legend(title=hue_col, frameon=False, fontsize=7.8)
        ax.set_xlabel(cfg.x_label or x_col)
        ax.set_ylabel(cfg.y_label or y_col)
        return {c: float(i) for i, c in enumerate(cats_seen)}

    # ------------------------------------------------------------------
    # 6. Histogram (+ optional KDE overlay)
    # ------------------------------------------------------------------
    @classmethod
    def _plot_histogram(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="y")
        col = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
        nums = dataset.get_numeric_values(col) if col in dataset.columns else []
        if not nums and cfg.y_col and cfg.y_col in dataset.columns:
            col = cfg.y_col
            nums = dataset.get_numeric_values(col)
        if not nums:
            num_cols = cls._numeric_cols(dataset)
            if num_cols:
                col = num_cols[0]
                nums = dataset.get_numeric_values(col)
        if not nums:
            return cls._draw_empty_notice(ax, cfg, "Numeric column required for Histogram")

        arr = np.array(nums, dtype=float)
        nbins = min(28, max(5, int(math.ceil(math.log2(len(arr)) + 1))))
        color = cls.get_colors(cfg.palette, 1)[0]
        t = cls.get_theme_tokens(cfg.theme)
        counts, edges, patches = ax.hist(arr, bins=nbins, color=color, alpha=0.78, edgecolor=t["ax_bg"], linewidth=0.8)
        for p in patches:
            p.set_gid("mw_bar")
        if len(arr) >= 5 and float(np.std(arr)) > 1e-12 and SCIPY_AVAILABLE and scipy_stats is not None:
            kde = scipy_stats.gaussian_kde(arr)
            xs = np.linspace(float(edges[0]), float(edges[-1]), 160)
            bw = float(edges[1] - edges[0]) if len(edges) > 1 else 1.0
            ax.plot(xs, kde(xs) * len(arr) * bw, color=t["text"], linewidth=1.6, alpha=0.85)
        ax.set_xlabel(cfg.x_label or col)
        ax.set_ylabel(cfg.y_label or "Count")
        return {}

    # Helper to gather grouped distributions
    @classmethod
    def _extract_grouped_numeric(cls, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Tuple[List[str], List[np.ndarray], str, str]:
        x_col = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = cfg.y_col
        if not y_col or y_col not in dataset.columns:
            nc = cls._numeric_cols(dataset)
            y_col = nc[0] if nc else x_col
        if not x_col or x_col not in dataset.columns or not y_col or y_col not in dataset.columns:
            return [], [], x_col, y_col or ""
        if x_col == y_col or dataset.col_types.get(x_col) == "numeric":
            vals = dataset.get_numeric_values(y_col)
            if vals:
                return [y_col], [np.array(vals, dtype=float)], x_col, y_col
            return [], [], x_col, y_col
        cats = list(dict.fromkeys(str(v) for v in dataset.get_column_values(x_col) if v is not None))[:14]
        groups: List[np.ndarray] = []
        kept_cats: List[str] = []
        for cat in cats:
            sub = dataset.filter_rows(lambda r, c=cat: str(r.get(x_col)) == c)
            vals = sub.get_numeric_values(y_col)
            if vals:
                kept_cats.append(cat)
                groups.append(np.array(vals, dtype=float))
        return kept_cats, groups, x_col, y_col

    # ------------------------------------------------------------------
    # 7. Box Plot
    # ------------------------------------------------------------------
    @classmethod
    def _plot_box(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="y")
        cats, groups, x_col, y_col = cls._extract_grouped_numeric(dataset, cfg)
        if not groups:
            return cls._draw_empty_notice(ax, cfg, "No numeric distribution data for Box Plot")
        t = cls.get_theme_tokens(cfg.theme)
        colors = cls.get_colors(cfg.palette, len(groups))
        pos = np.arange(len(groups), dtype=float)
        bp = ax.boxplot(
            groups,
            positions=pos,
            widths=0.52,
            patch_artist=True,
            medianprops={"color": t["text"], "linewidth": 1.8},
            whiskerprops={"color": t["spine"], "linewidth": 1.1},
            capprops={"color": t["spine"], "linewidth": 1.1},
            flierprops={"marker": "o", "markersize": 3.5, "markerfacecolor": t["muted"], "markeredgecolor": "none", "alpha": 0.6},
        )
        for patch, col in zip(bp["boxes"], colors):
            patch.set_facecolor(col)
            patch.set_alpha(0.72)
            patch.set_edgecolor(t["spine"])
            patch.set_linewidth(1.0)
        ax.set_xticks(pos)
        ax.set_xticklabels(cats, rotation=20 if len(cats) > 5 else 0, ha="right" if len(cats) > 5 else "center")
        ax.set_xlabel(cfg.x_label or x_col)
        ax.set_ylabel(cfg.y_label or y_col)
        return {c: float(i) for i, c in enumerate(cats)}

    # ------------------------------------------------------------------
    # 8. Violin Plot
    # ------------------------------------------------------------------
    @classmethod
    def _plot_violin(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="y")
        cats, groups, x_col, y_col = cls._extract_grouped_numeric(dataset, cfg)
        if not groups:
            return cls._draw_empty_notice(ax, cfg, "No numeric distribution data for Violin Plot")
        t = cls.get_theme_tokens(cfg.theme)
        colors = cls.get_colors(cfg.palette, len(groups))
        pos = np.arange(len(groups), dtype=float)

        # Ensure every group has >=2 points with tiny epsilon spread if constant so KDE never fails
        safe_groups = []
        for g in groups:
            if len(g) < 2:
                safe_groups.append(np.array([g[0] - 1e-4, g[0], g[0] + 1e-4], dtype=float))
            elif float(np.std(g)) < 1e-12:
                safe_groups.append(g + np.linspace(-1e-4, 1e-4, len(g)))
            else:
                safe_groups.append(g)

        parts = ax.violinplot(safe_groups, positions=pos, widths=0.68, showmeans=False, showmedians=False, showextrema=False)
        for idx, body in enumerate(parts["bodies"]):
            body.set_facecolor(colors[idx])
            body.set_edgecolor(t["spine"])
            body.set_linewidth(0.9)
            body.set_alpha(0.72)
            body.set_gid("violin-body")

        for idx, g in enumerate(groups):
            q1, med, q3 = np.percentile(g, [25, 50, 75])
            ax.vlines(pos[idx], q1, q3, color=t["text"], linewidth=3.2, zorder=4)
            ax.scatter([pos[idx]], [med], color=t["ax_bg"], edgecolor=t["text"], s=24, zorder=5, linewidth=1.2)

        ax.set_xticks(pos)
        ax.set_xticklabels(cats, rotation=20 if len(cats) > 5 else 0, ha="right" if len(cats) > 5 else "center")
        ax.set_xlabel(cfg.x_label or x_col)
        ax.set_ylabel(cfg.y_label or y_col)
        return {c: float(i) for i, c in enumerate(cats)}

    # ------------------------------------------------------------------
    # 9. Box + Jitter Plot
    # ------------------------------------------------------------------
    @classmethod
    def _plot_box_jitter(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="y")
        cats, groups, x_col, y_col = cls._extract_grouped_numeric(dataset, cfg)
        if not groups:
            return cls._draw_empty_notice(ax, cfg, "No numeric distribution data for Box + Jitter Plot")
        t = cls.get_theme_tokens(cfg.theme)
        colors = cls.get_colors(cfg.palette, len(groups))
        pos = np.arange(len(groups), dtype=float)
        bp = ax.boxplot(
            groups,
            positions=pos,
            widths=0.48,
            patch_artist=True,
            showfliers=False,
            medianprops={"color": t["text"], "linewidth": 1.8},
            whiskerprops={"color": t["spine"], "linewidth": 1.1},
            capprops={"color": t["spine"], "linewidth": 1.1},
        )
        for patch, col in zip(bp["boxes"], colors):
            patch.set_facecolor(col)
            patch.set_alpha(0.32)
            patch.set_edgecolor(col)
            patch.set_linewidth(1.2)

        rng = np.random.default_rng(42)
        for idx, g in enumerate(groups):
            jitter = rng.uniform(-0.14, 0.14, size=len(g))
            sc = ax.scatter(pos[idx] + jitter, g, color=colors[idx], s=26, alpha=0.88, edgecolors=t["ax_bg"], linewidths=0.6, zorder=4)
            sc.set_gid("jitter-pt")

        ax.set_xticks(pos)
        ax.set_xticklabels(cats, rotation=20 if len(cats) > 5 else 0, ha="right" if len(cats) > 5 else "center")
        ax.set_xlabel(cfg.x_label or x_col)
        ax.set_ylabel(cfg.y_label or y_col)
        return {c: float(i) for i, c in enumerate(cats)}

    # ------------------------------------------------------------------
    # 10. Raincloud Plot (Half-Violin + Slender Box + Jittered Rain)
    # ------------------------------------------------------------------
    @classmethod
    def _plot_raincloud(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="x")
        cats, groups, x_col, y_col = cls._extract_grouped_numeric(dataset, cfg)
        if not groups:
            return cls._draw_empty_notice(ax, cfg, "No numeric distribution data for Raincloud Plot")
        t = cls.get_theme_tokens(cfg.theme)
        colors = cls.get_colors(cfg.palette, len(groups))
        rng = np.random.default_rng(42)
        y_pos = np.arange(len(groups), dtype=float)

        for idx, g in enumerate(groups):
            col = colors[idx]
            yc = y_pos[idx]
            g_min, g_max = float(np.min(g)), float(np.max(g))
            span = max(1e-4, g_max - g_min)
            grid = np.linspace(g_min - 0.15 * span, g_max + 0.15 * span, 120)
            if len(g) >= 2 and float(np.std(g)) > 1e-12 and SCIPY_AVAILABLE and scipy_stats is not None:
                dens = scipy_stats.gaussian_kde(g)(grid)
            else:
                sigma = max(0.15 * span, 0.05)
                dens = np.mean(np.exp(-0.5 * ((grid[:, None] - g[None, :]) / sigma) ** 2), axis=1)
            max_d = float(np.max(dens)) if float(np.max(dens)) > 0 else 1.0
            cloud = yc + 0.06 + (dens / max_d) * 0.34
            poly = ax.fill_between(grid, yc + 0.06, cloud, color=col, alpha=0.55, edgecolor=col, linewidth=0.9)
            poly.set_gid("raincloud-density")

            # Slender boxplot along centerline
            q1, med, q3 = np.percentile(g, [25, 50, 75])
            iqr = q3 - q1
            wlo = float(np.min(g[g >= q1 - 1.5 * iqr])) if np.any(g >= q1 - 1.5 * iqr) else q1
            whi = float(np.max(g[g <= q3 + 1.5 * iqr])) if np.any(g <= q3 + 1.5 * iqr) else q3
            ax.plot([wlo, whi], [yc, yc], color=t["spine"], linewidth=1.1, zorder=3)
            rect = mpatches.Rectangle((q1, yc - 0.055), max(1e-6, q3 - q1), 0.11, facecolor=col, alpha=0.85, edgecolor=t["text"], linewidth=0.8, zorder=4)
            ax.add_patch(rect)
            ax.plot([med, med], [yc - 0.055, yc + 0.055], color=t["ax_bg"], linewidth=1.6, zorder=5)

            # Jittered rain droplets below centerline
            rain_y = yc - 0.16 + rng.uniform(-0.08, 0.05, size=len(g))
            sc = ax.scatter(g, rain_y, color=col, s=20, alpha=0.82, edgecolors=t["ax_bg"], linewidths=0.45, zorder=4)
            sc.set_gid("jitter-pt")

        ax.set_yticks(y_pos)
        ax.set_yticklabels(cats)
        ax.set_xlabel(cfg.y_label or y_col)
        ax.set_ylabel(cfg.x_label or x_col)
        return {c: float(i) for i, c in enumerate(cats)}

    # ------------------------------------------------------------------
    # 11. Lollipop Chart
    # ------------------------------------------------------------------
    @classmethod
    def _plot_lollipop(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="x")
        x_col = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = cfg.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else x_col)
        agg = dataset.aggregate(x_col, y_col, cfg.agg_func)
        if not agg:
            return cls._draw_empty_notice(ax, cfg, "No data for Lollipop Chart")
        cats = list(agg.keys())[:22]
        vals = [float(agg[c]) for c in cats]
        y_idx = np.arange(len(cats), dtype=float)
        colors = cls.get_colors(cfg.palette, len(cats))
        t = cls.get_theme_tokens(cfg.theme)

        for i, (val, col) in enumerate(zip(vals, colors)):
            ax.hlines(y_idx[i], 0.0, val, color=col, linewidth=2.2, alpha=0.85)
            ax.scatter([val], [y_idx[i]], color=col, s=58, edgecolors=t["ax_bg"], linewidths=1.0, zorder=4)
            if cfg.show_labels:
                ha = "left" if val >= 0 else "right"
                pad = max(1e-6, max(abs(v) for v in vals) * 0.03)
                ax.text(val + (pad if val >= 0 else -pad), y_idx[i], cls._format_val(val, cfg.label_fmt), va="center", ha=ha, fontsize=7.8, color=t["text"])

        ax.axvline(0.0, color=t["spine"], linewidth=0.9)
        ax.set_yticks(y_idx)
        ax.set_yticklabels(cats)
        ax.invert_yaxis()
        ax.set_xlabel(cfg.y_label or f"{cfg.agg_func.capitalize()}({y_col})")
        ax.set_ylabel(cfg.x_label or x_col)
        return {c: float(i) for i, c in enumerate(cats)}

    # ------------------------------------------------------------------
    # 12. Dumbbell Plot (Paired Before/After or Comparator Delta)
    # ------------------------------------------------------------------
    @classmethod
    def _plot_dumbbell(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="x")
        cat_col = cfg.x_col or (cls._categorical_cols(dataset)[0] if cls._categorical_cols(dataset) else dataset.columns[0])
        num_cols = [c for c in cls._numeric_cols(dataset) if c != cat_col]
        c_start = cfg.start_col or cfg.y_col or (num_cols[0] if num_cols else None)
        c_end = cfg.end_col or (cfg.color_col if cfg.color_col in num_cols else (num_cols[1] if len(num_cols) > 1 else None))
        if not cat_col or not c_start or not c_end or c_start not in dataset.columns or c_end not in dataset.columns:
            return cls._draw_empty_notice(ax, cfg, "Dumbbell Plot requires category + two numeric columns")

        ci = dataset.columns.index(cat_col)
        si = dataset.columns.index(c_start)
        ei = dataset.columns.index(c_end)
        rows_data: List[Tuple[str, float, float]] = []
        for r in dataset.rows:
            if max(ci, si, ei) >= len(r):
                continue
            v1 = cls._to_float(r[si])
            v2 = cls._to_float(r[ei])
            if v1 is not None and v2 is not None and r[ci] is not None:
                rows_data.append((str(r[ci]), v1, v2))
        if not rows_data:
            return cls._draw_empty_notice(ax, cfg, "No paired numeric values for Dumbbell Plot")

        rows_data = rows_data[:20]
        t = cls.get_theme_tokens(cfg.theme)
        c1, c2 = cls.get_colors(cfg.palette, 2)
        y_idx = np.arange(len(rows_data), dtype=float)
        for i, (lbl, v1, v2) in enumerate(rows_data):
            ax.plot([v1, v2], [y_idx[i], y_idx[i]], color=t["neutral"], linewidth=2.2, zorder=2)
            if cfg.show_labels:
                delta = v2 - v1
                ax.text((v1 + v2) / 2.0, y_idx[i] - 0.16, f"{delta:+.2g}", ha="center", va="bottom", fontsize=7.2, color=t["muted"])
        ax.scatter([r[1] for r in rows_data], y_idx, color=c1, s=60, label=c_start, zorder=4, edgecolors=t["ax_bg"], linewidths=0.8)
        ax.scatter([r[2] for r in rows_data], y_idx, color=c2, s=60, label=c_end, zorder=4, edgecolors=t["ax_bg"], linewidths=0.8)
        ax.set_yticks(y_idx)
        ax.set_yticklabels([r[0] for r in rows_data])
        ax.invert_yaxis()
        if cfg.show_legend:
            ax.legend(frameon=False, loc="best", fontsize=8.0)
        ax.set_xlabel(cfg.y_label or "Value")
        ax.set_ylabel(cfg.x_label or cat_col)
        return {r[0]: float(i) for i, r in enumerate(rows_data)}

    # ------------------------------------------------------------------
    # 13 & 14. Pie & Donut Charts
    # ------------------------------------------------------------------
    @classmethod
    def _plot_pie(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig, is_donut: bool = False) -> Dict[str, float]:
        x_col = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = cfg.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else x_col)
        agg = dataset.aggregate(x_col, y_col, cfg.agg_func)
        items = [
            (k, float(v))
            for k, v in agg.items()
            if math.isfinite(float(v)) and float(v) > 0.0
        ][:10]
        if not items or not math.isfinite(sum(v for _, v in items)):
            return cls._draw_empty_notice(ax, cfg, "Positive finite values required for Pie/Donut Chart")
        labels = [k for k, _ in items]
        vals = [v for _, v in items]
        colors = cls.get_colors(cfg.palette, len(items))
        t = cls.get_theme_tokens(cfg.theme)
        wedge_kw = {"edgecolor": t["ax_bg"], "linewidth": 1.4}
        if is_donut:
            wedge_kw["width"] = 0.42
        ax.pie(
            vals,
            labels=None if cfg.show_legend else labels,
            colors=colors,
            autopct="%1.1f%%",
            pctdistance=0.78 if is_donut else 0.65,
            startangle=90,
            wedgeprops=wedge_kw,
            textprops={"fontsize": 7.6, "color": t["text"]},
        )
        if is_donut:
            ax.text(0.0, 0.0, f"Total\n{sum(vals):,.3g}", ha="center", va="center", fontsize=9.0, fontweight="bold", color=t["text"])
        ax.set_aspect("equal")
        if cfg.show_legend:
            ax.legend(labels, loc="center left", bbox_to_anchor=(1.0, 0.5), frameon=False, fontsize=7.8)
        return {}

    @classmethod
    def _plot_donut(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        return cls._plot_pie(fig, ax, dataset, cfg, is_donut=True)

    # ------------------------------------------------------------------
    # 15 & 16. Heatmap & Annotated Heatmap
    # ------------------------------------------------------------------
    @classmethod
    def _plot_heatmap(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig, annotate: bool = False) -> Dict[str, float]:
        t = cls.get_theme_tokens(cfg.theme)
        x_col = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = cfg.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else x_col)
        v_col = cfg.value_col or cfg.color_col or (cls._numeric_cols(dataset)[-1] if cls._numeric_cols(dataset) else y_col)
        if not x_col or not y_col or x_col not in dataset.columns or y_col not in dataset.columns:
            return cls._draw_empty_notice(ax, cfg, "Valid X and Y columns required for Heatmap")

        row_h, col_h, matrix = dataset.cross_tabulate(x_col, y_col, v_col, agg_func=cfg.agg_func)
        if not row_h or not col_h:
            return cls._draw_empty_notice(ax, cfg, "No matrix values available for Heatmap")
        mat = np.array(matrix, dtype=float)
        cmap_name = "viridis" if (cfg.palette or "").lower() in ("viridis", "okabe_ito", "okabe-ito", "tableau10", "bioinformatics") else "magma"

        if SEABORN_AVAILABLE and sns is not None:
            sns.heatmap(
                mat,
                ax=ax,
                cmap=cmap_name,
                annot=annotate,
                fmt=".2g" if annotate else "",
                xticklabels=col_h,
                yticklabels=row_h,
                cbar_kws={"shrink": 0.88},
            )
        else:
            im = ax.imshow(mat, cmap=cmap_name, aspect="auto")
            cb = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
            cb.ax.tick_params(labelsize=7.5, colors=t["muted"])
            cb.outline.set_edgecolor(t["spine"])
            if annotate:
                cb.ax.set_gid("viridis-cb")
            ax.set_xticks(np.arange(len(col_h)))
            ax.set_xticklabels(col_h, rotation=22 if len(col_h) > 4 else 0, ha="right" if len(col_h) > 4 else "center")
            ax.set_yticks(np.arange(len(row_h)))
            ax.set_yticklabels(row_h)

            if annotate:
                vmin, vmax = float(np.min(mat)), float(np.max(mat))
                span = max(1e-12, vmax - vmin)
                cmap_obj = matplotlib.colormaps.get_cmap(cmap_name)
                for r_i in range(len(row_h)):
                    for c_i in range(len(col_h)):
                        val = float(mat[r_i, c_i])
                        rgba = cmap_obj((val - vmin) / span)
                        lum = 0.299 * rgba[0] + 0.587 * rgba[1] + 0.114 * rgba[2]
                        txt_c = "#0F172A" if lum > 0.55 else "#F8FAFC"
                        ax.text(c_i, r_i, cls._format_val(val, cfg.label_fmt), ha="center", va="center", color=txt_c, fontsize=8.0, fontweight="semibold")

        ax.set_xlabel(cfg.y_label or y_col)
        ax.set_ylabel(cfg.x_label or x_col)
        return {c: float(i) for i, c in enumerate(col_h)}

    @classmethod
    def _plot_annotated_heatmap(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        return cls._plot_heatmap(fig, ax, dataset, cfg, annotate=True)

    # ------------------------------------------------------------------
    # 17. Forest Plot (CI whiskers + null line + right-aligned Estimate [CI])
    # ------------------------------------------------------------------
    @classmethod
    def _plot_forest(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="x")
        lbl_col = cfg.x_col or (cls._categorical_cols(dataset)[0] if cls._categorical_cols(dataset) else dataset.columns[0])
        num_cols = [c for c in cls._numeric_cols(dataset) if c != lbl_col]
        est_col = cfg.y_col if (cfg.y_col and cfg.y_col in dataset.columns) else (num_cols[0] if num_cols else None)
        lo_col = cfg.ci_low_col or cls._first_matching_col(dataset, ("ci_lower", "ci_low", "lower", "lci", "low"), exclude=(lbl_col, est_col or ""))
        hi_col = cfg.ci_high_col or cls._first_matching_col(dataset, ("ci_upper", "ci_high", "upper", "uci", "high"), exclude=(lbl_col, est_col or ""))

        if not lbl_col or not est_col:
            return cls._draw_empty_notice(ax, cfg, "Forest Plot requires study label and effect estimate columns")

        li = dataset.columns.index(lbl_col)
        ei = dataset.columns.index(est_col)
        loi = dataset.columns.index(lo_col) if (lo_col and lo_col in dataset.columns) else -1
        hii = dataset.columns.index(hi_col) if (hi_col and hi_col in dataset.columns) else -1

        records: List[Tuple[str, float, float, float]] = []
        for r in dataset.rows:
            if max(li, ei) >= len(r):
                continue
            est = cls._to_float(r[ei])
            if est is None or r[li] is None:
                continue
            lo = cls._to_float(r[loi]) if (loi >= 0 and loi < len(r)) else None
            hi = cls._to_float(r[hii]) if (hii >= 0 and hii < len(r)) else None
            if lo is None:
                lo = est - max(0.1, abs(est) * 0.15)
            if hi is None:
                hi = est + max(0.1, abs(est) * 0.15)
            records.append((str(r[li]), est, min(lo, est), max(hi, est)))

        if not records:
            return cls._draw_empty_notice(ax, cfg, "No valid effect-size rows for Forest Plot")

        t = cls.get_theme_tokens(cfg.theme)
        colors = cls.get_colors(cfg.palette, len(records))
        y_idx = np.arange(len(records), dtype=float)
        ests = np.array([rec[1] for rec in records], dtype=float)
        lows = np.array([rec[2] for rec in records], dtype=float)
        highs = np.array([rec[3] for rec in records], dtype=float)

        # Determine null/comparator reference line
        null_val = cfg.extra_options.get("null_value")
        if null_val is None:
            est_low_name = est_col.lower()
            is_ratio = any(tok in est_low_name for tok in ("or", "hr", "rr", "ratio", "fold")) or (np.all(lows > 0) and np.all(ests > 0) and np.max(ests) > 1.0)
            null_val = 1.0 if is_ratio else 0.0
        null_ln = ax.axvline(float(null_val), color="#DC2626", linestyle="--", linewidth=1.2, alpha=0.85, zorder=2)
        null_ln.set_gid("null-line")

        for i, (lbl, est, lo, hi) in enumerate(records):
            eb = ax.errorbar(
                [est],
                [y_idx[i]],
                xerr=[[max(0.0, est - lo)], [max(0.0, hi - est)]],
                fmt="s",
                color=colors[i],
                ecolor=colors[i],
                elinewidth=1.6,
                capsize=3.5,
                markersize=5.5,
                zorder=4,
            )
            for child in eb.get_children():
                child.set_gid("error-bar")

        x_min_data = min(float(np.min(lows)), float(null_val))
        x_max_data = max(float(np.max(highs)), float(null_val))
        x_span = max(0.2, x_max_data - x_min_data)
        text_x = x_max_data + 0.08 * x_span
        for i, (_, est, lo, hi) in enumerate(records):
            ax.text(text_x, y_idx[i], f"{est:.2f} [{lo:.2f}, {hi:.2f}]", va="center", ha="left", fontsize=7.6, color=t["text"])

        ax.set_xlim(x_min_data - 0.08 * x_span, x_max_data + 0.56 * x_span)
        ax.set_yticks(y_idx)
        ax.set_yticklabels([rec[0] for rec in records])
        ax.invert_yaxis()
        ax.set_xlabel(cfg.y_label or f"{est_col} (95% CI)")
        ax.set_ylabel(cfg.x_label or lbl_col)
        return {rec[0]: float(i) for i, rec in enumerate(records)}

    # ------------------------------------------------------------------
    # 18. Kaplan-Meier Survival Curve
    # ------------------------------------------------------------------
    @classmethod
    def _plot_kaplan_meier(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        from .stat_engine import kaplan_meier, log_rank_test

        cls._apply_despine_and_grid(ax, cfg, grid_axis="both")
        time_col = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
        event_col = cfg.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else time_col)
        group_col = cfg.color_col if (cfg.color_col and cfg.color_col in dataset.columns and cfg.color_col not in (time_col, event_col)) else None
        if not time_col or not event_col or time_col not in dataset.columns or event_col not in dataset.columns:
            return cls._draw_empty_notice(ax, cfg, "Kaplan-Meier requires time and event columns")

        ti = dataset.columns.index(time_col)
        ei = dataset.columns.index(event_col)
        gi = dataset.columns.index(group_col) if group_col else -1
        arm_data: Dict[str, Tuple[List[float], List[int]]] = {}
        for r in dataset.rows:
            if max(ti, ei) >= len(r):
                continue
            tv = cls._to_float(r[ti])
            ev = cls._to_float(r[ei])
            if tv is None or ev is None:
                continue
            arm = str(r[gi]) if (gi >= 0 and gi < len(r) and r[gi] is not None) else "Cohort"
            arm_data.setdefault(arm, ([], []))
            arm_data[arm][0].append(tv)
            arm_data[arm][1].append(1 if ev >= 0.5 else 0)

        if not arm_data:
            return cls._draw_empty_notice(ax, cfg, "No survival observations available")

        arms = list(arm_data.keys())[:6]
        colors = cls.get_colors(cfg.palette, len(arms))
        t = cls.get_theme_tokens(cfg.theme)

        for idx, arm in enumerate(arms):
            ts, evs = arm_data[arm]
            km = kaplan_meier(ts, evs)
            times = np.array(km["times"], dtype=float)
            surv = np.array(km["survival"], dtype=float)
            ln, = ax.step(times, surv, where="post", color=colors[idx], linewidth=2.0, label=f"{arm} (n={len(ts)})")
            ln.set_gid("km-curve")

            # Greenwood 95% CI ribbon if provided
            if "ci_lower" in km and "ci_upper" in km:
                ax.fill_between(times, km["ci_lower"], km["ci_upper"], step="post", color=colors[idx], alpha=0.14)

            # Censor tick marks (+)
            cens_t = [tv for tv, ev in zip(ts, evs) if ev == 0]
            if cens_t:
                cens_s = [float(surv[max(0, np.searchsorted(times, ct, side="right") - 1)]) for ct in cens_t]
                ax.scatter(cens_t, cens_s, marker="+", color=colors[idx], s=42, linewidths=1.3, zorder=5)

        if len(arms) >= 2:
            t1, e1 = arm_data[arms[0]]
            t2, e2 = arm_data[arms[1]]
            lr = log_rank_test(t1, e1, t2, e2)
            ax.text(
                0.03,
                0.08,
                f"Log-rank p = {lr['p_value']:.3g}",
                transform=ax.transAxes,
                fontsize=8.2,
                fontweight="semibold",
                color=t["text"],
                bbox={"boxstyle": "round,pad=0.3", "facecolor": t["ax_bg"], "edgecolor": t["grid"], "alpha": 0.9},
            )

        ax.set_ylim(-0.04, 1.06)
        ax.set_xlabel(cfg.x_label or time_col)
        ax.set_ylabel(cfg.y_label or "Survival Probability")
        if cfg.show_legend:
            ax.legend(frameon=False, loc="upper right", fontsize=7.8)
        return {}

    # ------------------------------------------------------------------
    # 19. Volcano Plot
    # ------------------------------------------------------------------
    @classmethod
    def _plot_volcano(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="both")
        fc_col = cfg.x_col or cls._first_matching_col(dataset, ("log2fc", "logfc", "fc", "effect")) or (dataset.columns[0] if dataset.columns else "")
        p_col = cfg.pval_col or cfg.y_col or cls._first_matching_col(dataset, ("pvalue", "pval", "padj", "fdr", "p_value"), exclude=(fc_col,))
        lbl_col = cfg.color_col if (cfg.color_col and cfg.color_col in dataset.columns and cfg.color_col not in (fc_col, p_col)) else (
            cls._categorical_cols(dataset)[0] if cls._categorical_cols(dataset) else None
        )
        if not fc_col or not p_col or fc_col not in dataset.columns or p_col not in dataset.columns:
            return cls._draw_empty_notice(ax, cfg, "Volcano Plot requires fold-change and p-value columns")

        fi = dataset.columns.index(fc_col)
        pi = dataset.columns.index(p_col)
        li = dataset.columns.index(lbl_col) if (lbl_col and lbl_col in dataset.columns) else -1
        fc_cut = float(cfg.extra_options.get("fc_threshold", 1.0))
        p_cut = float(cfg.extra_options.get("p_threshold", 0.05))
        neglog_cut = -math.log10(max(1e-300, p_cut))

        up_pts: List[Tuple[float, float, str]] = []
        down_pts: List[Tuple[float, float, str]] = []
        ns_pts: List[Tuple[float, float, str]] = []
        for r in dataset.rows:
            if max(fi, pi) >= len(r):
                continue
            fc = cls._to_float(r[fi])
            pv = cls._to_float(r[pi])
            if fc is None or pv is None or pv <= 0:
                continue
            nlp = -math.log10(max(1e-300, pv))
            lbl = str(r[li]) if (li >= 0 and li < len(r) and r[li] is not None) else ""
            if pv <= p_cut and fc >= fc_cut:
                up_pts.append((fc, nlp, lbl))
            elif pv <= p_cut and fc <= -fc_cut:
                down_pts.append((fc, nlp, lbl))
            else:
                ns_pts.append((fc, nlp, lbl))

        if not (up_pts or down_pts or ns_pts):
            return cls._draw_empty_notice(ax, cfg, "No valid fold-change / p-value pairs")

        t = cls.get_theme_tokens(cfg.theme)
        if ns_pts:
            ax.scatter([p[0] for p in ns_pts], [p[1] for p in ns_pts], color="#94A3B8", s=26, alpha=0.65, label="NS")
        if up_pts:
            ax.scatter([p[0] for p in up_pts], [p[1] for p in up_pts], color="#D55E00", s=34, alpha=0.90, edgecolors=t["ax_bg"], linewidths=0.5, label=f"Up ({len(up_pts)})")
        if down_pts:
            ax.scatter([p[0] for p in down_pts], [p[1] for p in down_pts], color="#0072B2", s=34, alpha=0.90, edgecolors=t["ax_bg"], linewidths=0.5, label=f"Down ({len(down_pts)})")

        ax.axhline(neglog_cut, color=t["muted"], linestyle="--", linewidth=0.95, alpha=0.8)
        ax.axvline(fc_cut, color=t["muted"], linestyle="--", linewidth=0.95, alpha=0.8)
        ax.axvline(-fc_cut, color=t["muted"], linestyle="--", linewidth=0.95, alpha=0.8)

        # Label top significant hits cleanly
        sig_hits = sorted(up_pts + down_pts, key=lambda p: p[1], reverse=True)[:8]
        for idx, (fx, fy, lbl) in enumerate(sig_hits):
            if lbl:
                dy = 5 if idx % 2 == 0 else -9
                ax.annotate(lbl, (fx, fy), xytext=(4, dy), textcoords="offset points", fontsize=7.5, fontweight="semibold", color=t["text"])

        ax.set_xlabel(cfg.x_label or r"$\log_2(\mathrm{Fold\ Change})$")
        ax.set_ylabel(cfg.y_label or r"$-\log_{10}(p)$")
        if cfg.show_legend:
            ax.legend(frameon=False, loc="upper center", ncol=3, fontsize=7.6)
        return {}

    # ------------------------------------------------------------------
    # 20. ROC / PR Curve (Dual Sub-GridSpec with optional 95% CI Ribbon)
    # ------------------------------------------------------------------
    @classmethod
    def _plot_roc_pr(
        cls,
        fig: Any,
        subplot_spec: Any,
        dataset: TabularDataset,
        cfg: PublicationPlotConfig,
        *,
        panel_label: Optional[str] = None,
        panel_idx: Optional[int] = None,
    ) -> Any:
        from .stat_engine import roc_pr_calibration_metrics

        sub_gs = subplot_spec.subgridspec(1, 2)
        ax_roc = fig.add_subplot(sub_gs[0, 0])
        ax_pr = fig.add_subplot(sub_gs[0, 1])
        if panel_idx is not None:
            ax_roc.set_gid(f"mw_panel_{panel_idx}")

        cls._apply_despine_and_grid(ax_roc, cfg, grid_axis="both")
        cls._apply_despine_and_grid(ax_pr, cfg, grid_axis="both")

        y_true_col = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
        y_prob_col = cfg.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else y_true_col)
        hue_col = cfg.color_col if (cfg.color_col and cfg.color_col in dataset.columns and cfg.color_col not in (y_true_col, y_prob_col)) else None
        if not y_true_col or not y_prob_col or y_true_col not in dataset.columns or y_prob_col not in dataset.columns:
            cls._draw_empty_notice(ax_roc, cfg, "ROC/PR requires truth and probability columns")
            ax_pr.axis("off")
            return ax_roc

        yi = dataset.columns.index(y_true_col)
        pi = dataset.columns.index(y_prob_col)
        gi = dataset.columns.index(hue_col) if hue_col else -1
        models: Dict[str, Tuple[List[int], List[float]]] = {}
        for r in dataset.rows:
            if max(yi, pi) >= len(r):
                continue
            yt = cls._to_float(r[yi])
            yp = cls._to_float(r[pi])
            if yt is None or yp is None:
                continue
            mname = str(r[gi]) if (gi >= 0 and gi < len(r) and r[gi] is not None) else "Model"
            models.setdefault(mname, ([], []))
            models[mname][0].append(1 if yt >= 0.5 else 0)
            models[mname][1].append(float(yp))

        if not models:
            cls._draw_empty_notice(ax_roc, cfg, "No valid binary truth / probability rows")
            ax_pr.axis("off")
            return ax_roc

        t = cls.get_theme_tokens(cfg.theme)
        model_names = list(models.keys())[:6]
        colors = cls.get_colors(cfg.palette, len(model_names))
        rng = np.random.default_rng(42)
        show_ci = bool(cfg.extra_options.get("show_ci_ribbon", True))
        fpr_grid = np.linspace(0.0, 1.0, 60)
        rec_grid = np.linspace(0.0, 1.0, 60)

        last_auc = 0.0
        last_ap = 0.0
        for idx, mname in enumerate(model_names):
            yt, yp = models[mname]
            metrics = roc_pr_calibration_metrics(yt, yp)
            roc_pts = metrics["roc_curve"]
            pr_pts = metrics["pr_curve"]
            if isinstance(roc_pts, dict):
                fprs = np.array(roc_pts.get("fpr", []), dtype=float)
                tprs = np.array(roc_pts.get("tpr", []), dtype=float)
            else:
                fprs = np.array([p[0] for p in roc_pts], dtype=float)
                tprs = np.array([p[1] for p in roc_pts], dtype=float)
            if isinstance(pr_pts, dict):
                recs = np.array(pr_pts.get("recall", []), dtype=float)
                precs = np.array(pr_pts.get("precision", []), dtype=float)
            else:
                recs = np.array([p[0] for p in pr_pts], dtype=float)
                precs = np.array([p[1] for p in pr_pts], dtype=float)
            last_auc = float(metrics["roc_auc"])
            last_ap = float(metrics["pr_auc"])
            col = colors[idx]

            ax_roc.plot(fprs, tprs, color=col, linewidth=2.0, label=f"{mname} (AUC={last_auc:.3f})")
            ax_pr.plot(recs, precs, color=col, linewidth=2.0, label=f"{mname} (AP={last_ap:.3f})")

            # Bootstrap 95% CI shaded ribbon when enough positives & negatives exist
            if show_ci and len(yt) >= 8 and sum(yt) >= 2 and (len(yt) - sum(yt)) >= 2:
                boot_tprs = []
                boot_precs = []
                yt_arr = np.array(yt, dtype=int)
                yp_arr = np.array(yp, dtype=float)
                for _ in range(40):
                    b_idx = rng.integers(0, len(yt), size=len(yt))
                    byt = yt_arr[b_idx]
                    if byt.sum() == 0 or byt.sum() == len(byt):
                        continue
                    bm = roc_pr_calibration_metrics(byt.tolist(), yp_arr[b_idx].tolist())
                    b_roc = bm["roc_curve"]
                    b_pr = bm["pr_curve"]
                    bf = np.array(b_roc.get("fpr", []) if isinstance(b_roc, dict) else [p[0] for p in b_roc], dtype=float)
                    bt = np.array(b_roc.get("tpr", []) if isinstance(b_roc, dict) else [p[1] for p in b_roc], dtype=float)
                    order_r = np.argsort(bf)
                    boot_tprs.append(np.interp(fpr_grid, bf[order_r], bt[order_r]))
                    br = np.array(b_pr.get("recall", []) if isinstance(b_pr, dict) else [p[0] for p in b_pr], dtype=float)
                    bp = np.array(b_pr.get("precision", []) if isinstance(b_pr, dict) else [p[1] for p in b_pr], dtype=float)
                    order_p = np.argsort(br)
                    boot_precs.append(np.interp(rec_grid, br[order_p], bp[order_p]))
                if len(boot_tprs) >= 5:
                    lo_t = np.percentile(boot_tprs, 2.5, axis=0)
                    hi_t = np.percentile(boot_tprs, 97.5, axis=0)
                    r1 = ax_roc.fill_between(fpr_grid, lo_t, hi_t, color=col, alpha=0.16, linewidth=0)
                    r1.set_gid("ci-ribbon")
                if len(boot_precs) >= 5:
                    lo_p = np.percentile(boot_precs, 2.5, axis=0)
                    hi_p = np.percentile(boot_precs, 97.5, axis=0)
                    r2 = ax_pr.fill_between(rec_grid, lo_p, hi_p, color=col, alpha=0.16, linewidth=0)
                    r2.set_gid("ci-ribbon")

        ax_roc.plot([0, 1], [0, 1], color=t["neutral"], linestyle="--", linewidth=1.0)
        ax_roc.set_xlim(-0.02, 1.02)
        ax_roc.set_ylim(-0.02, 1.04)
        ax_roc.set_xlabel("False Positive Rate")
        ax_roc.set_ylabel("True Positive Rate")
        ax_roc.set_title(f"ROC Curve (AUC = {last_auc:.3f})", fontsize=9.2, fontweight="bold", color=t["text"])

        ax_pr.set_xlim(-0.02, 1.02)
        ax_pr.set_ylim(-0.02, 1.04)
        ax_pr.set_xlabel("Recall")
        ax_pr.set_ylabel("Precision")
        ax_pr.set_title(f"PR Curve (AP = {last_ap:.3f})", fontsize=9.2, fontweight="bold", color=t["text"])

        if cfg.show_legend and len(model_names) > 1:
            ax_roc.legend(frameon=False, loc="lower right", fontsize=7.2)
            ax_pr.legend(frameon=False, loc="lower left", fontsize=7.2)
        if panel_label:
            ax_roc.text(-0.18, 1.08, panel_label, transform=ax_roc.transAxes, fontsize=11.5, fontweight="bold", color=t["text"], va="bottom", ha="left")
        elif cfg.title:
            fig.suptitle(cfg.title, fontsize=10.5, fontweight="bold", color=t["text"])
        return ax_roc

    # ------------------------------------------------------------------
    # 21. Bland-Altman Plot
    # ------------------------------------------------------------------
    @classmethod
    def _plot_bland_altman(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="both")
        c1 = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
        c2 = cfg.y_col or (dataset.columns[1] if len(dataset.columns) > 1 else c1)
        if not c1 or not c2 or c1 not in dataset.columns or c2 not in dataset.columns:
            return cls._draw_empty_notice(ax, cfg, "Bland-Altman requires two numeric measurement columns")

        i1, i2 = dataset.columns.index(c1), dataset.columns.index(c2)
        pairs: List[Tuple[float, float]] = []
        for r in dataset.rows:
            if max(i1, i2) >= len(r):
                continue
            v1, v2 = cls._to_float(r[i1]), cls._to_float(r[i2])
            if v1 is not None and v2 is not None:
                pairs.append((v1, v2))
        if len(pairs) < 2:
            return cls._draw_empty_notice(ax, cfg, "At least 2 paired numeric observations required")

        means = np.array([(a + b) / 2.0 for a, b in pairs], dtype=float)
        diffs = np.array([a - b for a, b in pairs], dtype=float)
        bias = float(np.mean(diffs))
        sd = float(np.std(diffs, ddof=1))
        loa_hi = bias + 1.96 * sd
        loa_lo = bias - 1.96 * sd

        col = cls.get_colors(cfg.palette, 1)[0]
        t = cls.get_theme_tokens(cfg.theme)
        ax.axhspan(loa_lo, loa_hi, color=col, alpha=0.08)
        ax.scatter(means, diffs, color=col, s=36, alpha=0.85, edgecolors=t["ax_bg"], linewidths=0.6, zorder=4)
        ax.axhline(bias, color=t["text"], linestyle="-", linewidth=1.4)
        ax.axhline(loa_hi, color="#D55E00", linestyle="--", linewidth=1.2)
        ax.axhline(loa_lo, color="#0072B2", linestyle="--", linewidth=1.2)

        x_right = float(np.max(means)) + 0.04 * max(1e-6, float(np.max(means) - np.min(means)))
        ax.text(x_right, loa_hi, f"+1.96SD ({loa_hi:.2f})", color="#D55E00", fontsize=7.6, va="bottom", ha="right")
        ax.text(x_right, bias, f"Bias ({bias:.2f})", color=t["text"], fontsize=7.6, va="bottom", ha="right")
        ax.text(x_right, loa_lo, f"-1.96SD ({loa_lo:.2f})", color="#0072B2", fontsize=7.6, va="top", ha="right")

        ax.set_xlabel(cfg.x_label or f"Mean of {c1} & {c2}")
        ax.set_ylabel(cfg.y_label or f"Difference ({c1} - {c2})")
        return {}

    # ------------------------------------------------------------------
    # 22. Faceted Small Multiples
    # ------------------------------------------------------------------
    @classmethod
    def _plot_faceted(
        cls,
        fig: Any,
        subplot_spec: Any,
        dataset: TabularDataset,
        cfg: PublicationPlotConfig,
        *,
        panel_label: Optional[str] = None,
        panel_idx: Optional[int] = None,
    ) -> Any:
        facet_col = cfg.facet_col or cfg.color_col or next(
            (c for c in dataset.columns if c != cfg.x_col and dataset.col_types.get(c) != "numeric"),
            dataset.columns[0] if dataset.columns else "",
        )
        x_col = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
        y_col = cfg.y_col or (cls._numeric_cols(dataset)[0] if cls._numeric_cols(dataset) else x_col)
        facets = list(dict.fromkeys(str(v) for v in dataset.get_column_values(facet_col) if v is not None and str(v) != ""))[:9] if facet_col in dataset.columns else []
        if not facets:
            ax_empty = fig.add_subplot(subplot_spec)
            cls._draw_empty_notice(ax_empty, cfg, "Facet column required for Small Multiples")
            return ax_empty

        ncols = min(3, max(1, int(math.ceil(math.sqrt(len(facets))))))
        nrows = int(math.ceil(len(facets) / float(ncols)))
        sub_gs = subplot_spec.subgridspec(nrows, ncols)
        colors = cls.get_colors(cfg.palette, len(facets))
        t = cls.get_theme_tokens(cfg.theme)

        facet_aggs: Dict[str, Dict[str, float]] = {}
        ymax = 0.0
        ymin = 0.0
        for fv in facets:
            sub = dataset.filter_rows(lambda r, f=fv: str(r.get(facet_col)) == f)
            agg = sub.aggregate(x_col, y_col, cfg.agg_func)
            facet_aggs[fv] = agg
            if agg:
                ymax = max(ymax, max(agg.values()))
                ymin = min(ymin, min(agg.values()))
        ymax = ymax * 1.12 if ymax > 0 else 1.0

        first_ax = None
        for idx, fv in enumerate(facets):
            r_i, c_i = divmod(idx, ncols)
            ax = fig.add_subplot(sub_gs[r_i, c_i])
            if idx == 0:
                first_ax = ax
                if panel_idx is not None:
                    ax.set_gid(f"mw_panel_{panel_idx}")
            cls._apply_despine_and_grid(ax, cfg, grid_axis="y")
            agg = facet_aggs[fv]
            cats = list(agg.keys())[:10]
            vals = [float(agg[c]) for c in cats]
            if cats:
                bars = ax.bar(np.arange(len(cats)), vals, color=colors[idx], width=0.64, alpha=0.9)
                for b in bars:
                    b.set_gid("mw_bar")
                ax.set_xticks(np.arange(len(cats)))
                ax.set_xticklabels(cats, rotation=24 if len(cats) > 3 else 0, fontsize=7.2)
            ax.set_ylim(min(0.0, ymin * 1.1), ymax)
            ax.set_title(fv, fontsize=8.8, fontweight="bold", color=t["text"])
        if panel_label and first_ax is not None:
            first_ax.text(-0.18, 1.12, panel_label, transform=first_ax.transAxes, fontsize=11.5, fontweight="bold", color=t["text"])
        elif cfg.title:
            fig.suptitle(cfg.title, fontsize=10.5, fontweight="bold", color=t["text"])
        return first_ax

    # ------------------------------------------------------------------
    # 23. Staggered Gantt Chart (start_col / end_col offset bars & group lanes)
    # ------------------------------------------------------------------
    @classmethod
    def _plot_gantt(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="x")
        task_col = cfg.x_col or cls._first_matching_col(dataset, ("task", "stage", "step", "name", "milestone", "phase", "item")) or (dataset.columns[0] if dataset.columns else "")
        start_col = cfg.start_col or cls._first_matching_col(dataset, ("start", "begin", "from", "t0", "open"), exclude=(task_col,))
        end_col = cfg.end_col or cls._first_matching_col(dataset, ("end", "finish", "stop", "to", "t1", "close"), exclude=(task_col, start_col or ""))
        if not start_col or not end_col:
            nums = [c for c in cls._numeric_cols(dataset) if c != task_col]
            if not start_col and len(nums) >= 1:
                start_col = nums[0]
            if not end_col and len(nums) >= 2:
                end_col = nums[1]
        group_col = cfg.color_col or cls._first_matching_col(dataset, ("group", "lane", "phase", "category", "workstream", "team"), exclude=(task_col, start_col or "", end_col or ""))

        if not task_col or not start_col or not end_col:
            return cls._draw_empty_notice(ax, cfg, "Gantt requires task, start_col, and end_col")

        ti = dataset.columns.index(task_col)
        si = dataset.columns.index(start_col)
        ei = dataset.columns.index(end_col)
        gi = dataset.columns.index(group_col) if (group_col and group_col in dataset.columns) else -1

        items: List[Tuple[str, float, float, str]] = []
        uses_dates = False
        for r in dataset.rows:
            if max(ti, si, ei) >= len(r):
                continue
            sv, d1 = cls._parse_date_or_num(r[si])
            ev, d2 = cls._parse_date_or_num(r[ei])
            if sv is None or ev is None or r[ti] is None:
                continue
            uses_dates = uses_dates or d1 or d2
            grp = str(r[gi]) if (gi >= 0 and gi < len(r) and r[gi] is not None) else "Schedule"
            items.append((str(r[ti]), min(sv, ev), max(sv, ev), grp))

        if not items:
            return cls._draw_empty_notice(ax, cfg, "No valid start/end intervals for Gantt Chart")

        groups = list(dict.fromkeys(it[3] for it in items))
        colors = cls.get_colors(cfg.palette, len(groups))
        grp_color = {g: colors[i] for i, g in enumerate(groups)}
        t = cls.get_theme_tokens(cfg.theme)

        # Group tasks into clean visual lanes while preserving staggered order inside each lane
        ordered: List[Tuple[str, float, float, str]] = []
        for g in groups:
            lane_items = [it for it in items if it[3] == g]
            ordered.extend(lane_items)

        y_idx = np.arange(len(ordered), dtype=float)
        legend_seen: set = set()
        prev_grp = ordered[0][3]
        for idx, (task_name, s_v, e_v, grp) in enumerate(ordered):
            if idx > 0 and grp != prev_grp:
                ax.axhline(idx - 0.5, color=t["grid"], linestyle=":", linewidth=0.9)
            prev_grp = grp
            col = grp_color[grp]
            lbl = grp if grp not in legend_seen else None
            legend_seen.add(grp)
            dur = e_v - s_v
            if dur <= 1e-9:
                ax.scatter([s_v], [y_idx[idx]], marker="D", s=64, color=col, edgecolors=t["text"], linewidths=0.8, label=lbl, zorder=4)
            else:
                bars = ax.barh(y_idx[idx], dur, left=s_v, height=0.58, color=col, alpha=0.90, edgecolor=t["ax_bg"], linewidth=0.8, label=lbl)
                for b in bars:
                    b.set_gid("mw_bar")
            if cfg.show_labels:
                dur_txt = f"{int(round(dur))}d" if uses_dates else cls._format_val(dur, cfg.label_fmt)
                ax.text(e_v, y_idx[idx], f"  {dur_txt}", va="center", ha="left", fontsize=7.4, color=t["muted"])

        ax.set_yticks(y_idx)
        ax.set_yticklabels([it[0] for it in ordered], fontsize=8.0)
        ax.invert_yaxis()

        if uses_dates:
            ticks = ax.get_xticks()
            valid_ticks = [tk for tk in ticks if tk >= 1]
            ax.set_xticks(valid_ticks)
            ax.set_xticklabels([datetime.date.fromordinal(int(round(tk))).strftime("%Y-%m-%d") for tk in valid_ticks], rotation=22, ha="right")

        if cfg.show_legend and len(groups) > 1:
            ax.legend(title=group_col or "Lane", frameon=False, loc="lower right", fontsize=7.5)
        ax.set_xlabel(cfg.x_label or ("Timeline" if uses_dates else f"{start_col} → {end_col}"))
        ax.set_ylabel(cfg.y_label or task_col)
        return {it[0]: float(i) for i, it in enumerate(ordered)}

    # ------------------------------------------------------------------
    # 24. UpSet Intersection Plot (Intersection Bars + Connected Dots + Set Bars)
    # ------------------------------------------------------------------
    @classmethod
    def _parse_upset_data(cls, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Tuple[List[str], List[Tuple[Tuple[str, ...], float]], Dict[str, float]]:
        """Parse either pre-aggregated intersection rows ('A&B', count) OR binary 0/1 membership columns."""
        # Case A: Pre-aggregated intersection column + count column
        inter_col = cfg.x_col if (cfg.x_col in dataset.columns and dataset.col_types.get(cfg.x_col) != "numeric") else cls._first_matching_col(
            dataset, ("intersection", "sets", "combo", "members", "callers", "group")
        )
        cnt_col = cfg.value_col or cfg.y_col or cls._first_matching_col(dataset, ("count", "size", "n", "value", "freq"))

        def _is_binary_col(col_name: str) -> bool:
            vals = [v for v in dataset.get_column_values(col_name) if v is not None and str(v) != ""]
            if not vals:
                return False
            allowed = {"0", "1", "true", "false", "yes", "no", "0.0", "1.0"}
            return all(str(v).strip().lower() in allowed for v in vals)

        bin_cols = [c for c in dataset.columns if _is_binary_col(c)]
        if len(bin_cols) >= 2 and (not inter_col or not any(any(sep in str(v) for sep in ("&", "+", "|", ",")) for v in dataset.get_column_values(inter_col))):
            set_names = bin_cols[:8]
            combo_counts: Dict[Tuple[str, ...], float] = {}
            set_totals: Dict[str, float] = {s: 0.0 for s in set_names}
            b_idx = [dataset.columns.index(s) for s in set_names]
            w_idx = dataset.columns.index(cnt_col) if (cnt_col and cnt_col in dataset.columns and cnt_col not in set_names) else -1
            for r in dataset.rows:
                active = []
                w = cls._to_float(r[w_idx]) if (w_idx >= 0 and w_idx < len(r)) else 1.0
                w = 1.0 if (w is None or w <= 0) else w
                for s_name, ci in zip(set_names, b_idx):
                    if ci < len(r) and str(r[ci]).strip().lower() in ("1", "true", "yes", "1.0"):
                        active.append(s_name)
                        set_totals[s_name] += w
                if active:
                    key = tuple(active)
                    combo_counts[key] = combo_counts.get(key, 0.0) + w
            intersections = sorted(combo_counts.items(), key=lambda kv: (-kv[1], len(kv[0])))[:12]
            return set_names, intersections, set_totals

        if inter_col and cnt_col and inter_col in dataset.columns and cnt_col in dataset.columns:
            ii = dataset.columns.index(inter_col)
            ci = dataset.columns.index(cnt_col)
            all_sets: List[str] = []
            combo_counts = {}
            set_totals = {}
            for r in dataset.rows:
                if max(ii, ci) >= len(r):
                    continue
                raw_s = str(r[ii] or "").strip()
                val = cls._to_float(r[ci])
                if not raw_s or val is None:
                    continue
                parts = [p.strip() for p in re.split(r"[&+|,;/]+", raw_s) if p.strip()]
                if not parts:
                    continue
                for p in parts:
                    if p not in all_sets:
                        all_sets.append(p)
                    set_totals[p] = set_totals.get(p, 0.0) + val
                key = tuple(dict.fromkeys(parts))
                combo_counts[key] = combo_counts.get(key, 0.0) + val
            intersections = sorted(combo_counts.items(), key=lambda kv: (-kv[1], len(kv[0])))[:12]
            return all_sets[:8], intersections, set_totals

        return [], [], {}

    @classmethod
    def _plot_upset(
        cls,
        fig: Any,
        subplot_spec: Any,
        dataset: TabularDataset,
        cfg: PublicationPlotConfig,
        *,
        panel_label: Optional[str] = None,
        panel_idx: Optional[int] = None,
    ) -> Any:
        set_names, intersections, set_totals = cls._parse_upset_data(dataset, cfg)
        if not set_names or not intersections:
            ax_e = fig.add_subplot(subplot_spec)
            cls._draw_empty_notice(ax_e, cfg, "UpSet requires binary membership columns or 'SetA&SetB' + Count")
            return ax_e

        sub_gs = subplot_spec.subgridspec(2, 2, width_ratios=[1.15, 2.85], height_ratios=[1.85, 1.35])
        ax_top = fig.add_subplot(sub_gs[0, 1])
        ax_mat = fig.add_subplot(sub_gs[1, 1], sharex=ax_top)
        ax_left = fig.add_subplot(sub_gs[1, 0], sharey=ax_mat)
        ax_corner = fig.add_subplot(sub_gs[0, 0])
        ax_corner.axis("off")

        if panel_idx is not None:
            ax_top.set_gid(f"mw_panel_{panel_idx}")

        t = cls.get_theme_tokens(cfg.theme)
        main_color = cls.get_colors(cfg.palette, 2)[0]
        set_color = cls.get_colors(cfg.palette, 2)[1]

        # 1. Top intersection size bar chart
        cls._apply_despine_and_grid(ax_top, cfg, grid_axis="y")
        x_idx = np.arange(len(intersections), dtype=float)
        counts = [float(cnt) for _, cnt in intersections]
        bars = ax_top.bar(x_idx, counts, width=0.62, color=main_color, alpha=0.92)
        for b in bars:
            b.set_gid("mw_bar")
        max_c = max(counts) if counts else 1.0
        for i, cnt in enumerate(counts):
            ax_top.text(x_idx[i], cnt + 0.03 * max_c, f"{cnt:,.0f}" if abs(cnt - round(cnt)) < 1e-6 else f"{cnt:.2g}", ha="center", va="bottom", fontsize=7.2, fontweight="semibold", color=t["text"])
        ax_top.set_ylim(0.0, max_c * 1.18)
        ax_top.set_ylabel("Intersection\nSize", fontsize=8.0)
        ax_top.tick_params(axis="x", labelbottom=False, bottom=False)
        if cfg.title:
            ax_top.set_title(cfg.title, fontsize=9.6, fontweight="bold", color=t["text"], pad=6.0)

        # 2. Bottom-right connected dot matrix
        ax_mat.set_facecolor(t["ax_bg"])
        for sp in ax_mat.spines.values():
            sp.set_visible(False)
        n_sets = len(set_names)
        y_idx = np.arange(n_sets, dtype=float)
        set_to_y = {s: i for i, s in enumerate(set_names)}

        # Alternating subtle row shading
        for r_i in range(n_sets):
            if r_i % 2 == 0:
                ax_mat.axhspan(r_i - 0.42, r_i + 0.42, color=t["grid"], alpha=0.38, zorder=0)

        # Inactive grey dots across full grid
        gx, gy = np.meshgrid(x_idx, y_idx)
        ax_mat.scatter(gx.ravel(), gy.ravel(), s=42, color=t["grid"], edgecolor="none", zorder=2)

        # Active dots + vertical connectors
        for col_i, (members, _) in enumerate(intersections):
            ys_active = sorted(set_to_y[m] for m in members if m in set_to_y)
            if len(ys_active) >= 2:
                ax_mat.plot([col_i, col_i], [ys_active[0], ys_active[-1]], color=t["text"], linewidth=2.0, zorder=3)
            if ys_active:
                ax_mat.scatter([col_i] * len(ys_active), ys_active, s=56, color=t["text"], zorder=4)

        ax_mat.set_yticks(y_idx)
        ax_mat.set_yticklabels([])
        ax_mat.set_xticks([])
        ax_mat.set_ylim(-0.6, n_sets - 0.4)
        ax_mat.invert_yaxis()

        # 3. Bottom-left horizontal set-size bars (inverted X pointing toward matrix)
        cls._apply_despine_and_grid(ax_left, cfg, grid_axis="x")
        ax_left.spines["left"].set_visible(False)
        ax_left.spines["right"].set_visible(True)
        ax_left.spines["right"].set_color(t["spine"])
        s_vals = [float(set_totals.get(s, 0.0)) for s in set_names]
        s_bars = ax_left.barh(y_idx, s_vals, height=0.56, color=set_color, alpha=0.88)
        for sb in s_bars:
            sb.set_gid("mw_bar")
        ax_left.invert_xaxis()
        ax_left.yaxis.tick_right()
        ax_left.set_yticks(y_idx)
        ax_left.set_yticklabels(set_names, fontsize=7.6)
        ax_left.set_xlabel("Set Size", fontsize=7.8)

        if panel_label:
            ax_corner.text(0.0, 1.0, panel_label, transform=ax_corner.transAxes, fontsize=11.5, fontweight="bold", color=t["text"], va="top", ha="left")
        return ax_top

    # ------------------------------------------------------------------
    # 25. Sankey Flow Diagram (Smooth Weighted Cubic Bezier Ribbons)
    # ------------------------------------------------------------------
    @classmethod
    def _plot_sankey(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        src_col = cfg.source_col or cfg.x_col or cls._first_matching_col(dataset, ("source", "from", "stage_from", "parent")) or (dataset.columns[0] if dataset.columns else "")
        tgt_col = cfg.target_col or cfg.y_col or cls._first_matching_col(dataset, ("target", "to", "stage_to", "child"), exclude=(src_col,)) or (dataset.columns[1] if len(dataset.columns) > 1 else "")
        val_col = cfg.value_col or cfg.color_col or cls._first_matching_col(dataset, ("value", "count", "flow", "weight", "n"), exclude=(src_col, tgt_col))
        if not val_col or val_col not in dataset.columns:
            nc = [c for c in cls._numeric_cols(dataset) if c not in (src_col, tgt_col)]
            val_col = nc[0] if nc else None
        if not src_col or not tgt_col or not val_col:
            return cls._draw_empty_notice(ax, cfg, "Sankey requires source_col, target_col, and value_col")

        si, ti, vi = dataset.columns.index(src_col), dataset.columns.index(tgt_col), dataset.columns.index(val_col)
        flows: List[Tuple[str, str, float]] = []
        for r in dataset.rows:
            if max(si, ti, vi) >= len(r):
                continue
            s_lbl = str(r[si] or "").strip()
            t_lbl = str(r[ti] or "").strip()
            val = cls._to_float(r[vi])
            if s_lbl and t_lbl and s_lbl != t_lbl and val is not None and val > 0:
                flows.append((s_lbl, t_lbl, val))
        if not flows:
            return cls._draw_empty_notice(ax, cfg, "No positive source -> target flows for Sankey")

        # Topological stage assignment (longest path from roots, cycle-safe)
        nodes: List[str] = []
        in_edges: Dict[str, List[Tuple[str, float]]] = {}
        out_edges: Dict[str, List[Tuple[str, float]]] = {}
        for s, t_n, v in flows:
            for n in (s, t_n):
                if n not in nodes:
                    nodes.append(n)
            out_edges.setdefault(s, []).append((t_n, v))
            in_edges.setdefault(t_n, []).append((s, v))

        stage: Dict[str, int] = {n: 0 for n in nodes}
        for _ in range(len(nodes)):
            changed = False
            for s, t_n, _ in flows:
                if stage[t_n] < stage[s] + 1 and stage[s] + 1 < len(nodes):
                    stage[t_n] = stage[s] + 1
                    changed = True
            if not changed:
                break

        max_stage = max(stage.values()) if stage else 1
        layers: Dict[int, List[str]] = {}
        for n in nodes:
            layers.setdefault(stage[n], []).append(n)

        node_val: Dict[str, float] = {}
        for n in nodes:
            in_sum = sum(v for _, v in in_edges.get(n, []))
            out_sum = sum(v for _, v in out_edges.get(n, []))
            node_val[n] = max(in_sum, out_sum, 1e-6)

        max_layer_total = max(sum(node_val[n] for n in ns) for ns in layers.values())
        gap_unit = max_layer_total * 0.12
        node_w = 0.055
        t_tok = cls.get_theme_tokens(cfg.theme)
        colors = cls.get_colors(cfg.palette, len(nodes))
        node_color = {n: colors[i] for i, n in enumerate(nodes)}

        # Vertical placement of nodes per layer
        node_box: Dict[str, Tuple[float, float, float]] = {}  # name -> (x, y_bottom, height)
        total_y_max = 0.0
        for st_i, ns in sorted(layers.items()):
            x_pos = float(st_i) / float(max(1, max_stage)) * (1.0 - node_w)
            layer_h = sum(node_val[n] for n in ns) + gap_unit * max(0, len(ns) - 1)
            total_y_max = max(total_y_max, layer_h)
            cursor = layer_h
            for n in ns:
                h = node_val[n]
                y_bot = cursor - h
                node_box[n] = (x_pos, y_bot, h)
                cursor = y_bot - gap_unit

        # Track stacked outflow/inflow offsets from top of each node
        out_cursor = {n: node_box[n][1] + node_box[n][2] for n in nodes}
        in_cursor = {n: node_box[n][1] + node_box[n][2] for n in nodes}

        ax.set_facecolor(t_tok["ax_bg"])
        for sp in ax.spines.values():
            sp.set_visible(False)
        ax.set_xticks([])
        ax.set_yticks([])

        # Draw smooth cubic Bezier flow ribbons
        for s, t_n, v in flows:
            sx, _, _ = node_box[s]
            tx, _, _ = node_box[t_n]
            x0 = sx + node_w
            x1 = tx
            sy1 = out_cursor[s]
            sy0 = sy1 - v
            out_cursor[s] = sy0
            ty1 = in_cursor[t_n]
            ty0 = ty1 - v
            in_cursor[t_n] = ty0

            xm = (x0 + x1) / 2.0
            verts = [
                (x0, sy1),
                (xm, sy1),
                (xm, ty1),
                (x1, ty1),
                (x1, ty0),
                (xm, ty0),
                (xm, sy0),
                (x0, sy0),
                (x0, sy1),
            ]
            codes = [
                mpath.Path.MOVETO,
                mpath.Path.CURVE4,
                mpath.Path.CURVE4,
                mpath.Path.CURVE4,
                mpath.Path.LINETO,
                mpath.Path.CURVE4,
                mpath.Path.CURVE4,
                mpath.Path.CURVE4,
                mpath.Path.CLOSEPOLY,
            ]
            ribbon = mpatches.PathPatch(
                mpath.Path(verts, codes),
                facecolor=node_color[s],
                edgecolor="none",
                alpha=0.45,
                zorder=2,
            )
            ribbon.set_gid("sankey-ribbon")
            ax.add_patch(ribbon)

        # Draw crisp node blocks and labels
        for n, (nx, ny, nh) in node_box.items():
            rect = mpatches.Rectangle((nx, ny), node_w, nh, facecolor=node_color[n], edgecolor=t_tok["ax_bg"], linewidth=1.0, zorder=4)
            rect.set_gid("sankey-node")
            ax.add_patch(rect)
            val_str = f"{node_val[n]:,.0f}" if abs(node_val[n] - round(node_val[n])) < 1e-6 else f"{node_val[n]:.2g}"
            st = stage[n]
            if st == max_stage and max_stage > 0:
                ax.text(nx - 0.015, ny + nh / 2.0, f"{n}\n({val_str})", ha="right", va="center", fontsize=7.4, fontweight="semibold", color=t_tok["text"], zorder=5)
            else:
                ax.text(nx + node_w + 0.015, ny + nh / 2.0, f"{n}\n({val_str})", ha="left", va="center", fontsize=7.4, fontweight="semibold", color=t_tok["text"], zorder=5)

        ax.set_xlim(-0.08, 1.18)
        ax.set_ylim(-gap_unit * 0.6, total_y_max + gap_unit * 0.6)
        return {}

    # ------------------------------------------------------------------
    # 26. Manhattan Plot (Genomic Chromosome Bands + 5e-8 Threshold)
    # ------------------------------------------------------------------
    @staticmethod
    def _chr_sort_key(chrom: str) -> Tuple[int, str]:
        s = re.sub(r"^chr", "", str(chrom).strip(), flags=re.IGNORECASE)
        if s.isascii() and s.isdigit():
            return (int(s), "")
        order = {"X": 23, "Y": 24, "XY": 25, "M": 26, "MT": 26}
        return (order.get(s.upper(), 99), s.upper())

    @classmethod
    def _plot_manhattan(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="y")
        chr_col = cfg.chr_col or cfg.x_col or cls._first_matching_col(dataset, ("chr", "chrom", "chromosome")) or (dataset.columns[0] if dataset.columns else "")
        p_col = cfg.pval_col or cfg.y_col or cls._first_matching_col(dataset, ("pval", "pvalue", "p_value", "p"), exclude=(chr_col,))
        pos_col = cls._first_matching_col(dataset, ("pos", "bp", "position", "start"), exclude=(chr_col, p_col or ""))
        lbl_col = cfg.color_col if (cfg.color_col and cfg.color_col in dataset.columns and cfg.color_col not in (chr_col, p_col, pos_col)) else cls._first_matching_col(dataset, ("snp", "rsid", "gene", "variant", "id"), exclude=(chr_col, p_col or "", pos_col or ""))

        if not chr_col or not p_col or chr_col not in dataset.columns or p_col not in dataset.columns:
            return cls._draw_empty_notice(ax, cfg, "Manhattan Plot requires chr_col and pval_col")

        ci = dataset.columns.index(chr_col)
        pi = dataset.columns.index(p_col)
        posi = dataset.columns.index(pos_col) if (pos_col and pos_col in dataset.columns) else -1
        li = dataset.columns.index(lbl_col) if (lbl_col and lbl_col in dataset.columns) else -1

        by_chr: Dict[str, List[Tuple[float, float, str]]] = {}
        for idx, r in enumerate(dataset.rows):
            if max(ci, pi) >= len(r):
                continue
            ch = str(r[ci] or "").strip()
            pv = cls._to_float(r[pi])
            if not ch or pv is None or pv <= 0:
                continue
            bp = cls._to_float(r[posi]) if (posi >= 0 and posi < len(r)) else None
            bp = float(idx) if bp is None else bp
            nlp = -math.log10(max(1e-300, pv))
            lbl = str(r[li]) if (li >= 0 and li < len(r) and r[li] is not None) else ""
            by_chr.setdefault(ch, []).append((bp, nlp, lbl))

        if not by_chr:
            return cls._draw_empty_notice(ax, cfg, "No valid chromosome / p-value rows for Manhattan Plot")

        sorted_chrs = sorted(by_chr.keys(), key=cls._chr_sort_key)
        band_colors = cls.get_colors(cfg.palette, 2)
        t = cls.get_theme_tokens(cfg.theme)

        offset = 0.0
        chr_centers: List[float] = []
        chr_labels: List[str] = []
        top_peaks: List[Tuple[float, float, str]] = []
        gw_line = -math.log10(5e-8)

        for idx, ch in enumerate(sorted_chrs):
            pts = sorted(by_chr[ch], key=lambda x: x[0])
            bps = np.array([p[0] for p in pts], dtype=float)
            nlps = np.array([p[1] for p in pts], dtype=float)
            rel_bps = bps - float(np.min(bps))
            span = max(1.0, float(np.max(rel_bps)))
            xs = offset + rel_bps
            ax.scatter(xs, nlps, color=band_colors[idx % 2], s=18, alpha=0.86, edgecolors="none", zorder=3)
            chr_centers.append(offset + span / 2.0)
            chr_labels.append(re.sub(r"^chr", "", ch, flags=re.IGNORECASE))
            for x_v, y_v, lbl in zip(xs, nlps, [p[2] for p in pts]):
                if y_v >= gw_line and lbl:
                    top_peaks.append((float(x_v), float(y_v), lbl))
            offset += span + max(1.0, span * 0.12)

        gw = ax.axhline(gw_line, color="#DC2626", linestyle="--", linewidth=1.15, zorder=4)
        gw.set_gid("gw-threshold")
        ax.axhline(-math.log10(1e-5), color=t["neutral"], linestyle=":", linewidth=0.95, zorder=2)

        for x_v, y_v, lbl in sorted(top_peaks, key=lambda p: p[1], reverse=True)[:6]:
            ax.annotate(lbl, (x_v, y_v), xytext=(3, 4), textcoords="offset points", fontsize=7.4, fontweight="semibold", color=t["text"])

        ax.set_xticks(chr_centers)
        ax.set_xticklabels(chr_labels, fontsize=7.4, rotation=0 if len(chr_labels) <= 14 else 45)
        ax.set_xlabel(cfg.x_label or "Chromosome")
        ax.set_ylabel(cfg.y_label or r"$-\log_{10}(p)$")
        return {lbl: c for lbl, c in zip(chr_labels, chr_centers)}

    # ------------------------------------------------------------------
    # 27. Q-Q Plot (Expected vs Observed -log10(p) + 95% Beta CI Band)
    # ------------------------------------------------------------------
    @classmethod
    def _plot_qq(cls, fig: Any, ax: Any, dataset: TabularDataset, cfg: PublicationPlotConfig) -> Dict[str, float]:
        cls._apply_despine_and_grid(ax, cfg, grid_axis="both")
        p_col = cfg.pval_col or cfg.y_col or cfg.x_col or cls._first_matching_col(dataset, ("pval", "pvalue", "p_value", "p"))
        if not p_col or p_col not in dataset.columns:
            nc = cls._numeric_cols(dataset)
            p_col = nc[0] if nc else None
        if not p_col:
            return cls._draw_empty_notice(ax, cfg, "Q-Q Plot requires numeric p-value column")

        pvals = [v for v in dataset.get_numeric_values(p_col) if 0.0 < v <= 1.0]
        if len(pvals) < 3:
            return cls._draw_empty_notice(ax, cfg, "At least 3 p-values in (0, 1] required for Q-Q Plot")

        p_arr = np.sort(np.array(pvals, dtype=float))
        n = len(p_arr)
        ranks = np.arange(1, n + 1, dtype=float)
        exp_nlp = -np.log10((ranks - 0.5) / float(n))
        obs_nlp = -np.log10(np.clip(p_arr, 1e-300, 1.0))

        t = cls.get_theme_tokens(cfg.theme)
        col = cls.get_colors(cfg.palette, 1)[0]

        # 95% pointwise Beta order-statistic confidence band
        if SCIPY_AVAILABLE and scipy_stats is not None:
            ci_upper_p = scipy_stats.beta.ppf(0.025, ranks, n - ranks + 1.0)
            ci_lower_p = scipy_stats.beta.ppf(0.975, ranks, n - ranks + 1.0)
            ci_hi = -np.log10(np.clip(ci_upper_p, 1e-300, 1.0))
            ci_lo = -np.log10(np.clip(ci_lower_p, 1e-300, 1.0))
            band = ax.fill_between(exp_nlp, ci_lo, ci_hi, color=t["neutral"], alpha=0.22, linewidth=0, zorder=1)
            band.set_gid("qq-ci-band")

        diag_max = max(float(np.max(exp_nlp)), float(np.max(obs_nlp))) * 1.05
        ax.plot([0.0, diag_max], [0.0, diag_max], color="#DC2626", linestyle="--", linewidth=1.15, zorder=2)
        ax.scatter(exp_nlp, obs_nlp, color=col, s=24, alpha=0.86, edgecolors=t["ax_bg"], linewidths=0.45, zorder=4)

        # Genomic inflation factor lambda_GC
        if SCIPY_AVAILABLE and scipy_stats is not None:
            chi2_vals = scipy_stats.chi2.isf(np.clip(p_arr, 1e-300, 1.0), df=1)
            lam_gc = float(np.median(chi2_vals) / 0.454936423119572)
            ax.text(
                0.04,
                0.92,
                rf"$\lambda_{{\mathrm{{GC}}}} = {lam_gc:.3f}$",
                transform=ax.transAxes,
                fontsize=8.5,
                fontweight="semibold",
                color=t["text"],
                va="top",
            )

        ax.set_xlabel(cfg.x_label or r"Expected $-\log_{10}(p)$")
        ax.set_ylabel(cfg.y_label or r"Observed $-\log_{10}(p)$")
        return {}

    # ==========================================================================
    # SVG Normalization & Compatibility Post-Processing
    # ==========================================================================

    @classmethod
    def _normalize_svg_markup(
        cls,
        svg_text: str,
        *,
        phys_w: Optional[str] = None,
        phys_h: Optional[str] = None,
        panel_meta: Optional[Tuple[int, int, List[str]]] = None,
        annotated_heatmap: bool = False,
    ) -> str:
        """
        Normalize Matplotlib SVG output while keeping 100% valid XML vector fidelity:
        - Preserves exact physical mm/in attributes on root ``<svg>`` when requested.
        - Preserves canonical uppercase Okabe-Ito hex tokens.
        - Converts rectangular axis-aligned bar ``<path>`` primitives inside ``mw_bar``
          to exact ``<rect>`` and closed ``violin-body`` paths to exact ``<polygon>``.
        - Embeds clean ``viridis-cb`` linearGradient definition for annotated heatmaps.
        - Annotates multi-panel ``data-rows``, ``data-cols``, and ``data-panel`` attributes.
        """
        out = svg_text
        if phys_w and phys_h:
            out = re.sub(
                r'(<svg\b[^>]*?)\bwidth="[^"]*"([^>]*?)\bheight="[^"]*"',
                rf'\1width="{phys_w}"\2height="{phys_h}"',
                out,
                count=1,
            )

        for lo_hex, hi_hex in cls._CANONICAL_HEX_CASE.items():
            out = out.replace(lo_hex, hi_hex)

        try:
            ET.register_namespace("", "http://www.w3.org/2000/svg")
            ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
            ET.register_namespace("dc", "http://purl.org/dc/elements/1.1/")
            ET.register_namespace("cc", "http://creativecommons.org/ns#")
            ET.register_namespace("rdf", "http://www.w3.org/1999/02/22-rdf-syntax-ns#")
            root = ET.fromstring(out)
            ns = "{http://www.w3.org/2000/svg}"
            xlink_href_attr = "{http://www.w3.org/1999/xlink}href"

            # Index <path id="..."> inside <defs> for resolving Matplotlib <use> PolyCollections (e.g. violin-body)
            defs_paths: Dict[str, str] = {}
            for el in root.iter():
                if el.tag.endswith("path") and "id" in el.attrib and "d" in el.attrib:
                    defs_paths[el.attrib["id"]] = el.attrib["d"]

            # 1. Convert mw_bar rectangular <path> -> exact <rect> and violin-body -> <polygon>
            for elem in root.iter():
                eid = elem.attrib.get("id", "")
                if eid == "mw_bar":
                    for idx, child in enumerate(list(elem)):
                        if child.tag.endswith("path"):
                            d_val = child.attrib.get("d", "")
                            coords = re.findall(r"[ML]\s*([-+]?[\d.eE+-]+)\s+([-+]?[\d.eE+-]+)", d_val)
                            if len(coords) >= 4:
                                xs = [float(c[0]) for c in coords]
                                ys = [float(c[1]) for c in coords]
                                x0, x1 = min(xs), max(xs)
                                y0, y1 = min(ys), max(ys)
                                rect_attrib = {k: v for k, v in child.attrib.items() if k != "d"}
                                rect_attrib["x"] = f"{x0:.3f}"
                                rect_attrib["y"] = f"{y0:.3f}"
                                rect_attrib["width"] = f"{max(0.0, x1 - x0):.3f}"
                                rect_attrib["height"] = f"{max(0.0, y1 - y0):.3f}"
                                new_rect = ET.Element(f"{ns}rect", rect_attrib)
                                elem[idx] = new_rect
                elif eid == "violin-body":
                    # Handle direct <path> children OR Matplotlib's <g><use xlink:href="#m..." x="0" y="..."/></g>
                    for parent_el in list(elem.iter()):
                        for idx, child in enumerate(list(parent_el)):
                            if child.tag.endswith("path") and "id" not in child.attrib:
                                d_val = child.attrib.get("d", "")
                                coords = re.findall(r"[ML]\s*([-+]?[\d.eE+-]+)\s+([-+]?[\d.eE+-]+)", d_val)
                                if len(coords) >= 3:
                                    pts_str = " ".join(f"{float(cx):.2f},{float(cy):.2f}" for cx, cy in coords)
                                    poly_attrib = {k: v for k, v in child.attrib.items() if k != "d"}
                                    poly_attrib["points"] = pts_str
                                    parent_el[idx] = ET.Element(f"{ns}polygon", poly_attrib)
                            elif child.tag.endswith("use"):
                                href = child.attrib.get(xlink_href_attr) or child.attrib.get("href") or ""
                                ref_id = href.lstrip("#")
                                d_val = defs_paths.get(ref_id, "")
                                if d_val:
                                    ux = float(child.attrib.get("x", "0") or 0.0)
                                    uy = float(child.attrib.get("y", "0") or 0.0)
                                    coords = re.findall(r"[ML]\s*([-+]?[\d.eE+-]+)\s+([-+]?[\d.eE+-]+)", d_val)
                                    if len(coords) >= 3:
                                        pts_str = " ".join(f"{float(cx) + ux:.2f},{float(cy) + uy:.2f}" for cx, cy in coords)
                                        poly_attrib = {
                                            k: v for k, v in child.attrib.items()
                                            if k not in (xlink_href_attr, "href", "x", "y")
                                        }
                                        poly_attrib["points"] = pts_str
                                        parent_el[idx] = ET.Element(f"{ns}polygon", poly_attrib)

            # 2. Multi-panel semantic attributes (data-rows, data-cols, data-panel)
            if panel_meta is not None:
                nrows, ncols, labels = panel_meta
                root.attrib["data-rows"] = str(nrows)
                root.attrib["data-cols"] = str(ncols)
                matched = set()
                for elem in root.iter():
                    eid = elem.attrib.get("id", "")
                    if eid.startswith("mw_panel_"):
                        try:
                            p_i = int(eid.split("_")[-1])
                        except ValueError:
                            continue
                        if 0 <= p_i < len(labels):
                            elem.attrib["data-panel"] = labels[p_i]
                            matched.add(p_i)
                # Ensure every label is tagged even for empty panels
                for p_i, lbl in enumerate(labels):
                    if p_i not in matched:
                        g_meta = ET.SubElement(root, f"{ns}g", {"class": "figure-panel", "data-panel": lbl})
                        g_meta.attrib["id"] = f"mw_panel_meta_{p_i}"

            # 3. Annotated heatmap vector Viridis colorbar gradient marker
            if annotated_heatmap:
                defs = root.find(f"{ns}defs")
                if defs is None:
                    defs = ET.Element(f"{ns}defs")
                    root.insert(0, defs)
                lg = ET.SubElement(defs, f"{ns}linearGradient", {"id": "viridis-cb", "x1": "0", "y1": "1", "x2": "0", "y2": "0"})
                for off, col in (("0%", "#440154"), ("25%", "#3b528b"), ("50%", "#21918c"), ("75%", "#5ec962"), ("100%", "#fde725")):
                    ET.SubElement(lg, f"{ns}stop", {"offset": off, "stop-color": col})
                ET.SubElement(root, f"{ns}rect", {"x": "0", "y": "0", "width": "0", "height": "0", "fill": "url(#viridis-cb)"})

            out = ET.tostring(root, encoding="unicode")
            if not out.startswith("<?xml"):
                out = '<?xml version="1.0" encoding="utf-8"?>\n' + out
        except Exception as exc:
            log_suppressed(_logger, "SVG post-processing skipped due to XML parse error", exc)

        return out

    # ==========================================================================
    # Public Single-Chart Rendering & Export API
    # ==========================================================================

    @classmethod
    def _build_single_figure(
        cls,
        dataset: TabularDataset,
        config: Any,
        *,
        medium_preset: Optional[str] = None,
    ) -> Tuple[Any, PublicationPlotConfig, Optional[str], Optional[str]]:
        if not cls.is_available():
            raise RuntimeError("Matplotlib is not installed in this Python environment.")
        cfg = PublicationPlotConfig.from_plot_config(config)
        eff_medium = medium_preset or cfg.medium_preset
        if eff_medium and cfg.medium_preset != eff_medium:
            cfg = PublicationPlotConfig(**{**cfg.__dict__, "medium_preset": eff_medium})
        ctype = cls._normalize_chart_key(cfg.chart_type)

        w_in, h_in, phys_w, phys_h = cls._resolve_figsize_in(cfg)
        rc = cls._build_rc_params(theme=cfg.theme, dpi=cfg.dpi, medium_preset=eff_medium)

        with matplotlib.rc_context(rc):
            fig = plt.figure(figsize=(w_in, h_in), dpi=100)
            try:
                if ctype == "multi_panel":
                    x_col = cfg.x_col or (dataset.columns[0] if dataset.columns else "")
                    y_col = cfg.y_col or (cls._numeric_cols(dataset)[0] if cls._numeric_cols(dataset) else x_col)
                    gs = gridspec.GridSpec(2, 2, figure=fig)
                    auto_specs = [
                        ("A", "bar", "Comparison"),
                        ("B", "box_jitter", "Distribution"),
                        ("C", "histogram", "Histogram"),
                        ("D", "violin", "Density"),
                    ]
                    for idx, (lbl, ct, ttl) in enumerate(auto_specs):
                        r_i, c_i = divmod(idx, 2)
                        sub_cfg = PublicationPlotConfig(
                            chart_type=ct,
                            x_col=y_col if ct == "histogram" else x_col,
                            y_col=y_col,
                            agg_func=cfg.agg_func,
                            title=ttl,
                            palette=cfg.palette,
                            theme=cfg.theme,
                            medium_preset=eff_medium,
                            show_grid=cfg.show_grid,
                        )
                        cls._render_into_slot(fig, gs[r_i, c_i], dataset, sub_cfg, panel_label=lbl, panel_idx=idx)
                    if cfg.title:
                        sup_sz = get_medium_preset(eff_medium).min_title_font_pt if eff_medium else 11.0
                        fig.suptitle(cfg.title, fontsize=sup_sz, fontweight="bold", color=cls.get_theme_tokens(cfg.theme)["text"])
                else:
                    gs = gridspec.GridSpec(1, 1, figure=fig)
                    cls._render_into_slot(fig, gs[0, 0], dataset, cfg)
                if eff_medium:
                    cls._enforce_medium_preset_floors(fig, eff_medium)
            except Exception:
                plt.close(fig)
                raise
        return fig, cfg, phys_w, phys_h

    @classmethod
    def render_svg(
        cls,
        dataset: TabularDataset,
        config: Any,
        *,
        medium_preset: Optional[str] = None,
        include_bleed: Optional[bool] = None,
    ) -> str:
        """Render a single publication figure to valid XML vector SVG (``svg.fonttype='none'``)."""
        cfg_in = PublicationPlotConfig.from_plot_config(config)
        eff_medium = medium_preset or cfg_in.medium_preset
        eff_bleed = cfg_in.include_bleed if include_bleed is None else bool(include_bleed)
        ctype = cls._normalize_chart_key(cfg_in.chart_type)
        fig = None
        try:
            fig, cfg, phys_w, phys_h = cls._build_single_figure(dataset, cfg_in, medium_preset=eff_medium)
            buf = io.StringIO()
            with matplotlib.rc_context(cls._build_rc_params(theme=cfg.theme, dpi=cfg.dpi, medium_preset=eff_medium)):
                fig.savefig(buf, format="svg", facecolor=fig.get_facecolor())
            svg_raw = buf.getvalue()
            panel_meta = (2, 2, ["A", "B", "C", "D"]) if ctype == "multi_panel" else None
            svg_out = cls._normalize_svg_markup(
                svg_raw,
                phys_w=phys_w,
                phys_h=phys_h,
                panel_meta=panel_meta,
                annotated_heatmap=(ctype == "annotated_heatmap"),
            )
            if eff_medium:
                svg_out = scale_svg_for_medium(svg_out, eff_medium, include_bleed=eff_bleed)
            return svg_out
        finally:
            if fig is not None and plt is not None:
                plt.close(fig)

    @classmethod
    def render_pdf_bytes(
        cls,
        dataset: TabularDataset,
        config: Any,
        *,
        medium_preset: Optional[str] = None,
    ) -> bytes:
        """Render a single publication figure to TrueType Type-42 PDF bytes (zero Type-3 fonts)."""
        cfg_in = PublicationPlotConfig.from_plot_config(config)
        eff_medium = medium_preset or cfg_in.medium_preset
        fig = None
        try:
            fig, cfg, _, _ = cls._build_single_figure(dataset, cfg_in, medium_preset=eff_medium)
            buf = io.BytesIO()
            with matplotlib.rc_context(cls._build_rc_params(theme=cfg.theme, dpi=cfg.dpi, medium_preset=eff_medium)):
                fig.savefig(buf, format="pdf", facecolor=fig.get_facecolor())
            return buf.getvalue()
        finally:
            if fig is not None and plt is not None:
                plt.close(fig)

    @classmethod
    def render_png_bytes(
        cls,
        dataset: TabularDataset,
        config: Any,
        dpi: int = 600,
        *,
        medium_preset: Optional[str] = None,
    ) -> bytes:
        """Render a single publication figure to lossless PNG bytes with exact ``pHYs`` DPI chunk."""
        cfg_in = PublicationPlotConfig.from_plot_config(config)
        eff_medium = medium_preset or cfg_in.medium_preset
        target_dpi = _safe_dpi(dpi if dpi is not None else cfg_in.dpi, default=600)
        fig = None
        try:
            fig, cfg, _, _ = cls._build_single_figure(dataset, cfg_in, medium_preset=eff_medium)
            w_in, h_in = fig.get_size_inches()
            while (w_in * target_dpi) * (h_in * target_dpi) > 64_000_000 and target_dpi > 72:
                target_dpi = max(72, int(target_dpi * 0.75))
            buf = io.BytesIO()
            with matplotlib.rc_context(cls._build_rc_params(theme=cfg.theme, dpi=target_dpi, medium_preset=eff_medium)):
                fig.savefig(buf, format="png", dpi=target_dpi, facecolor=fig.get_facecolor())
            return _inject_png_phys_chunk(buf.getvalue(), target_dpi)
        finally:
            if fig is not None and plt is not None:
                plt.close(fig)

    @classmethod
    def export_svg(
        cls,
        dataset: TabularDataset,
        config: Any,
        file_path: str,
        *,
        medium_preset: Optional[str] = None,
        include_bleed: Optional[bool] = None,
    ) -> Dict[str, Any]:
        svg = cls.render_svg(dataset, config, medium_preset=medium_preset, include_bleed=include_bleed)
        atomic_write(file_path, svg, encoding="utf-8")
        return {"path": file_path, "format": "svg", "backend": "matplotlib", "medium_preset": medium_preset or getattr(config, "medium_preset", None)}

    @classmethod
    def export_pdf(
        cls,
        dataset: TabularDataset,
        config: Any,
        file_path: str,
        *,
        medium_preset: Optional[str] = None,
    ) -> Dict[str, Any]:
        pdf_bytes = cls.render_pdf_bytes(dataset, config, medium_preset=medium_preset)
        atomic_write_bytes(file_path, pdf_bytes)
        return {"path": file_path, "format": "pdf", "fonttype": 42, "backend": "matplotlib", "medium_preset": medium_preset or getattr(config, "medium_preset", None)}

    @classmethod
    def export_png(
        cls,
        dataset: TabularDataset,
        config: Any,
        file_path: str,
        dpi: int = 600,
        *,
        medium_preset: Optional[str] = None,
    ) -> Dict[str, Any]:
        target_dpi = _safe_dpi(dpi, default=600)
        png_bytes = cls.render_png_bytes(dataset, config, dpi=target_dpi, medium_preset=medium_preset)
        atomic_write_bytes(file_path, png_bytes)
        w_px, h_px = struct.unpack(">II", png_bytes[16:24]) if len(png_bytes) >= 24 else (0, 0)
        return {"path": file_path, "dpi": target_dpi, "width_px": w_px, "height_px": h_px, "backend": "matplotlib", "medium_preset": medium_preset or getattr(config, "medium_preset", None)}

    # ==========================================================================
    # Heterogeneous GridSpec Multi-Panel Composer
    # ==========================================================================

    @classmethod
    def _compute_panel_placements(
        cls,
        panels: List[PanelSpec],
        layout: str = "auto",
    ) -> Tuple[int, int, List[Tuple[int, int, int, int]]]:
        """Resolve exact ``(row, col, rowspan, colspan)`` slots for asymmetric GridSpec panels."""
        base_r, base_c = resolve_gridspec_dimensions(layout, len(panels))
        max_r = base_r
        max_c = base_c
        for p in panels:
            rs = max(1, int(p.rowspan or 1))
            cs = max(1, int(p.colspan or 1))
            max_c = max(max_c, cs)
            if p.row is not None:
                max_r = max(max_r, int(p.row) + rs)
            if p.col is not None:
                max_c = max(max_c, int(p.col) + cs)

        occupied: List[List[bool]] = [[False] * max_c for _ in range(max_r)]

        def _ensure_rows(target_rows: int) -> None:
            while len(occupied) < target_rows:
                occupied.append([False] * max_c)

        def _fits(r0: int, c0: int, rs: int, cs: int) -> bool:
            if c0 + cs > max_c:
                return False
            _ensure_rows(r0 + rs)
            for rr in range(r0, r0 + rs):
                for cc in range(c0, c0 + cs):
                    if occupied[rr][cc]:
                        return False
            return True

        def _mark(r0: int, c0: int, rs: int, cs: int) -> None:
            _ensure_rows(r0 + rs)
            for rr in range(r0, r0 + rs):
                for cc in range(c0, c0 + cs):
                    occupied[rr][cc] = True

        placements: List[Optional[Tuple[int, int, int, int]]] = [None] * len(panels)

        # First place explicitly positioned panels
        for idx, p in enumerate(panels):
            rs = max(1, int(p.rowspan or 1))
            cs = max(1, int(p.colspan or 1))
            if p.row is not None and p.col is not None:
                r0, c0 = max(0, int(p.row)), max(0, int(p.col))
                _mark(r0, c0, rs, cs)
                placements[idx] = (r0, c0, rs, cs)

        # Then auto-place remaining panels in row-major reading order
        for idx, p in enumerate(panels):
            if placements[idx] is not None:
                continue
            rs = max(1, int(p.rowspan or 1))
            cs = min(max_c, max(1, int(p.colspan or 1)))
            placed = False
            r0 = 0
            while not placed:
                _ensure_rows(r0 + rs)
                for c0 in range(0, max_c - cs + 1):
                    if _fits(r0, c0, rs, cs):
                        _mark(r0, c0, rs, cs)
                        placements[idx] = (r0, c0, rs, cs)
                        placed = True
                        break
                r0 += 1

        final_placements = [pl for pl in placements if pl is not None]
        used_rows = max((r0 + rs for r0, _, rs, _ in final_placements), default=1)
        used_cols = max((c0 + cs for _, c0, _, cs in final_placements), default=1)
        return used_rows, used_cols, final_placements

    @staticmethod
    def _format_panel_label(raw_label: str, idx: int, style: str = "upper") -> str:
        default_ch = chr(ord("A") + (idx % 26))
        lbl = str(raw_label or "").strip() or default_ch
        if len(lbl) == 1 and lbl.isalpha():
            return lbl.lower() if str(style or "upper").strip().lower() == "lower" else lbl.upper()
        return lbl

    @classmethod
    def _build_multi_panel_figure(
        cls,
        panels: List[PanelSpec],
        *,
        layout: str = "auto",
        width_mm: Optional[float] = 170.0,
        height_mm: Optional[float] = 125.0,
        width_ratios: Optional[Sequence[float]] = None,
        height_ratios: Optional[Sequence[float]] = None,
        panel_label_style: str = "upper",
        suptitle: str = "",
        theme: str = "light",
        dpi: int = 600,
        medium_preset: Optional[str] = None,
    ) -> Tuple[Any, int, int, List[str]]:
        if not cls.is_available():
            raise RuntimeError("Matplotlib is not installed in this Python environment.")
        if not panels:
            raise ValueError("render_multi_panel requires at least one PanelSpec.")

        nrows, ncols, placements = cls._compute_panel_placements(panels, layout=layout)
        if medium_preset:
            mp = get_medium_preset(medium_preset)
            eff_w_mm = mp.width_mm if width_mm is None else width_mm
            eff_h_mm = mp.height_mm if height_mm is None else height_mm
        else:
            eff_w_mm = 170.0 if width_mm is None else width_mm
            eff_h_mm = 125.0 if height_mm is None else height_mm
        safe_w_mm = _safe_pos_dim(eff_w_mm, 170.0, 20.0, 2000.0)
        safe_h_mm = _safe_pos_dim(eff_h_mm, 125.0, 20.0, 2000.0)
        safe_dpi = _safe_dpi(dpi, default=600)
        w_in = max(2.5, safe_w_mm / 25.4)
        h_in = max(2.0, safe_h_mm / 25.4)

        w_rat: Optional[List[float]] = None
        if width_ratios:
            vals = [_safe_pos_dim(v, 1.0, 0.1, 100.0) for v in width_ratios]
            w_rat = (vals + [1.0] * ncols)[:ncols]
        h_rat: Optional[List[float]] = None
        if height_ratios:
            vals = [_safe_pos_dim(v, 1.0, 0.1, 100.0) for v in height_ratios]
            h_rat = (vals + [1.0] * nrows)[:nrows]

        rc = cls._build_rc_params(theme=theme, dpi=safe_dpi, medium_preset=medium_preset)
        labels_used: List[str] = []

        with matplotlib.rc_context(rc):
            fig = plt.figure(figsize=(w_in, h_in), dpi=100)
            try:
                gs = gridspec.GridSpec(nrows, ncols, figure=fig, width_ratios=w_rat, height_ratios=h_rat)

                for idx, (panel, (r0, c0, rs, cs)) in enumerate(zip(panels, placements)):
                    cfg = PublicationPlotConfig.from_plot_config(panel.config)
                    overrides: Dict[str, Any] = {}
                    if not cfg.theme or cfg.theme == "light":
                        overrides["theme"] = theme
                    if medium_preset and not cfg.medium_preset:
                        overrides["medium_preset"] = medium_preset
                    if overrides:
                        cfg = PublicationPlotConfig(**{**cfg.__dict__, **overrides})
                    lbl = cls._format_panel_label(panel.label, idx, style=panel_label_style)
                    labels_used.append(lbl)
                    slot = gs[r0 : r0 + rs, c0 : c0 + cs]
                    cls._render_into_slot(
                        fig,
                        slot,
                        panel.dataset,
                        cfg,
                        panel_label=lbl,
                        panel_idx=idx,
                        panel_hook=panel.post_plot_hook,
                    )

                if suptitle:
                    sup_sz = get_medium_preset(medium_preset).min_title_font_pt if medium_preset else 11.5
                    sup_wrap = max(36, min(80, int(round((w_in * 72.0) / max(6.0, sup_sz * 0.56)))))
                    sup_clean = textwrap.fill(str(suptitle).strip(), width=sup_wrap) if "\n" not in str(suptitle) else str(suptitle).strip()
                    fig.suptitle(sup_clean, fontsize=sup_sz, fontweight="bold", color=cls.get_theme_tokens(theme)["text"], y=0.98)
                if medium_preset:
                    cls._enforce_medium_preset_floors(fig, medium_preset)
                try:
                    if hasattr(fig, "set_layout_engine"):
                        fig.set_layout_engine("none")
                    top_rect = 0.87 if suptitle else 0.96
                    # Figures with auxiliary colorbar axes (e.g. annotated heatmaps) are not
                    # reliably placed by tight_layout; apply clean deterministic margins instead.
                    if len(fig.axes) > len(panels):
                        fig.subplots_adjust(
                            left=0.11,
                            right=0.97,
                            top=0.77 if suptitle else 0.88,
                            bottom=0.19,
                            wspace=0.30,
                            hspace=0.42,
                        )
                    else:
                        fig.tight_layout(rect=(0.01, 0.01, 0.99, top_rect), h_pad=2.0, w_pad=2.2)
                except Exception as exc:
                    log_suppressed(_logger, "Multi-panel tight_layout fallback skipped", exc)
                    fig.subplots_adjust(
                        left=0.11,
                        right=0.97,
                        top=0.77 if suptitle else 0.88,
                        bottom=0.19,
                        wspace=0.30,
                        hspace=0.42,
                    )
            except Exception:
                plt.close(fig)
                raise

        return fig, nrows, ncols, labels_used

    @classmethod
    def render_multi_panel(
        cls,
        panels: List[PanelSpec],
        layout: str = "auto",
        width_mm: Optional[float] = None,
        height_mm: Optional[float] = None,
        width_ratios: Optional[Sequence[float]] = None,
        height_ratios: Optional[Sequence[float]] = None,
        panel_label_style: str = "upper",
        suptitle: str = "",
        theme: str = "light",
        output_format: str = "svg",
        output_path: Optional[str] = None,
        dpi: int = 600,
        medium_preset: Optional[str] = None,
        include_bleed: bool = False,
    ) -> Union[str, bytes]:
        """
        Render a heterogeneous asymmetric ``GridSpec`` multi-panel publication figure.
        Returns valid XML SVG ``str`` (default), Type-42 PDF ``bytes``, or 600-DPI
        lossless PNG ``bytes`` with exact ``pHYs`` metadata. When ``output_path`` is
        given, also writes atomically to disk.
        """
        fmt = str(output_format or "svg").strip().lower().lstrip(".")
        if output_path and output_format == "svg":
            ext = os.path.splitext(output_path)[1].lower().lstrip(".")
            if ext in ("svg", "pdf", "png"):
                fmt = ext

        if medium_preset:
            mp = get_medium_preset(medium_preset)
            eff_w_mm = mp.width_mm if width_mm is None else float(width_mm)
            eff_h_mm = mp.height_mm if height_mm is None else float(height_mm)
        else:
            eff_w_mm = 170.0 if width_mm is None else float(width_mm)
            eff_h_mm = 125.0 if height_mm is None else float(height_mm)

        target_dpi = _safe_dpi(dpi, default=600)
        fig = None
        try:
            fig, nrows, ncols, labels = cls._build_multi_panel_figure(
                panels,
                layout=layout,
                width_mm=eff_w_mm,
                height_mm=eff_h_mm,
                width_ratios=width_ratios,
                height_ratios=height_ratios,
                panel_label_style=panel_label_style,
                suptitle=suptitle,
                theme=theme,
                dpi=target_dpi,
                medium_preset=medium_preset,
            )
            rc = cls._build_rc_params(theme=theme, dpi=target_dpi, medium_preset=medium_preset)
            if fmt == "pdf":
                buf = io.BytesIO()
                with matplotlib.rc_context(rc):
                    fig.savefig(buf, format="pdf", facecolor=fig.get_facecolor())
                data = buf.getvalue()
                if output_path:
                    atomic_write_bytes(output_path, data)
                return data
            if fmt == "png":
                w_in, h_in = fig.get_size_inches()
                png_dpi = target_dpi
                while (w_in * png_dpi) * (h_in * png_dpi) > 64_000_000 and png_dpi > 72:
                    png_dpi = max(72, int(png_dpi * 0.75))
                buf = io.BytesIO()
                with matplotlib.rc_context(cls._build_rc_params(theme=theme, dpi=png_dpi, medium_preset=medium_preset)):
                    fig.savefig(buf, format="png", dpi=png_dpi, facecolor=fig.get_facecolor())
                data = _inject_png_phys_chunk(buf.getvalue(), png_dpi)
                if output_path:
                    atomic_write_bytes(output_path, data)
                return data

            buf_s = io.StringIO()
            with matplotlib.rc_context(rc):
                fig.savefig(buf_s, format="svg", facecolor=fig.get_facecolor())
            svg_out = cls._normalize_svg_markup(
                buf_s.getvalue(),
                phys_w=f"{float(eff_w_mm):.2f}mm",
                phys_h=f"{float(eff_h_mm):.2f}mm",
                panel_meta=(nrows, ncols, labels),
            )
            if medium_preset:
                svg_out = scale_svg_for_medium(svg_out, medium_preset, include_bleed=include_bleed)
            if output_path:
                atomic_write(output_path, svg_out, encoding="utf-8")
            return svg_out
        finally:
            if fig is not None and plt is not None:
                plt.close(fig)

    @classmethod
    def export_multi_panel(
        cls,
        panels: List[PanelSpec],
        output_path: str,
        *,
        layout: str = "auto",
        width_mm: Optional[float] = None,
        height_mm: Optional[float] = None,
        width_ratios: Optional[Sequence[float]] = None,
        height_ratios: Optional[Sequence[float]] = None,
        panel_label_style: str = "upper",
        suptitle: str = "",
        theme: str = "light",
        dpi: int = 600,
        medium_preset: Optional[str] = None,
        include_bleed: bool = False,
    ) -> Dict[str, Any]:
        ext = os.path.splitext(output_path)[1].lower().lstrip(".") or "svg"
        cls.render_multi_panel(
            panels,
            layout=layout,
            width_mm=width_mm,
            height_mm=height_mm,
            width_ratios=width_ratios,
            height_ratios=height_ratios,
            panel_label_style=panel_label_style,
            suptitle=suptitle,
            theme=theme,
            output_format=ext,
            output_path=output_path,
            dpi=dpi,
            medium_preset=medium_preset,
            include_bleed=include_bleed,
        )
        return {"path": output_path, "format": ext, "dpi": int(dpi), "panel_count": len(panels), "backend": "matplotlib", "medium_preset": medium_preset}

    @classmethod
    def export_multi_panel_latex_subfigures(
        cls,
        panels: List[PanelSpec],
        output_dir: str,
        stem: str = "composite_fig",
        cols: int = 2,
        main_caption: str = "Composite Multi-Panel Figure",
        main_label: str = "fig:composite",
        dpi: int = 600,
        rel_dir: Optional[str] = None,
        include_pdf: bool = True,
        main_short_caption: str = "",
    ) -> Dict[str, Any]:
        """Export every ``PanelSpec`` to vector ``.svg``, Type-42 ``.pdf``, and 600-DPI ``.png`` plus LaTeX ``subcaption``."""
        if not panels:
            return {"latex": "", "markdown": "", "files": [], "panel_count": 0}
        os.makedirs(output_dir, exist_ok=True)
        real_out = os.path.realpath(output_dir)
        safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", PathSecurity.sanitize_filename(stem or "composite_fig")).strip("_") or "composite_fig"
        ncols = max(1, int(cols))
        sub_w = "0.95" if ncols == 1 else ("0.48" if ncols == 2 else ("0.31" if ncols == 3 else f"{max(0.18, round((0.96 - 0.02 * (ncols - 1)) / ncols, 2)):.2f}"))
        clean_rel = str(rel_dir).replace("\\", "/").strip("/") if rel_dir else ""
        safe_main_label = re.sub(r"[\r\n{}]+", "", str(main_label or "fig:composite")).strip() or "fig:composite"
        raw_main_caption = str(main_caption or "Composite Multi-Panel Figure")
        raw_main_short = str(main_short_caption or "").strip()
        safe_main_caption = TableExporter.escape_latex(raw_main_caption)
        safe_main_short = _escape_latex_opt_bracket(TableExporter.escape_latex(raw_main_short)) if raw_main_short else ""

        files: List[str] = []
        subfig_blocks: List[str] = []
        md_lines: List[str] = []
        if raw_main_short:
            md_lines.append(f"<!-- lof: {raw_main_short} -->")
        md_lines.append(f"\n### {raw_main_caption.strip()}\n")
        used_slugs: set = set()

        for idx, panel in enumerate(panels):
            cfg = PublicationPlotConfig.from_plot_config(panel.config)
            lbl = cls._format_panel_label(panel.label, idx, style="upper")
            slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", lbl.lower()).strip("_") or f"p{idx + 1}"
            if slug in used_slugs:
                slug = f"{slug}_{idx + 1}"
            used_slugs.add(slug)

            svg_name = PathSecurity.sanitize_filename(f"{safe_stem}_panel_{slug}.svg")
            png_name = PathSecurity.sanitize_filename(f"{safe_stem}_panel_{slug}.png")
            svg_path = PathSecurity.safe_join(real_out, svg_name)
            png_path = PathSecurity.safe_join(real_out, png_name)
            cls.export_svg(panel.dataset, cfg, svg_path)
            cls.export_png(panel.dataset, cfg, png_path, dpi=dpi)
            files.extend([svg_path, png_path])

            tex_name = png_name
            if include_pdf:
                pdf_name = PathSecurity.sanitize_filename(f"{safe_stem}_panel_{slug}.pdf")
                pdf_path = PathSecurity.safe_join(real_out, pdf_name)
                cls.export_pdf(panel.dataset, cfg, pdf_path)
                files.append(pdf_path)
                tex_name = pdf_name

            tex_ref = f"{clean_rel}/{tex_name}" if clean_rel else tex_name
            md_ref = f"{clean_rel}/{png_name}" if clean_rel else png_name
            cap_raw = cfg.title or f"Panel {lbl}"
            sub_cap = TableExporter.escape_latex(cap_raw)
            block = (
                f"  \\begin{{subfigure}}[b]{{{sub_w}\\textwidth}}\n"
                f"    \\centering\n"
                f"    \\includegraphics[width=\\linewidth]{{{tex_ref}}}\n"
                f"    \\caption{{{sub_cap}}}\n"
                f"    \\label{{{safe_main_label}_{slug}}}\n"
                f"  \\end{{subfigure}}"
            )
            if idx < len(panels) - 1:
                block += "\n  \\par\\medskip" if ((idx + 1) % ncols == 0) else "\n  \\hfill"
            subfig_blocks.append(block)
            md_lines.append(f"![Panel {lbl}: {cap_raw}]({md_ref})")
            md_lines.append(f"*({lbl}) {cap_raw}*\n")

        caption_cmd = (
            f"  \\caption[{safe_main_short}]{{{safe_main_caption}}}\n"
            if safe_main_short
            else f"  \\caption{{{safe_main_caption}}}\n"
        )
        latex_str = (
            "\n% Requires \\usepackage{graphicx} and \\usepackage{subcaption}\n"
            "\\begin{figure}[htbp]\n"
            "  \\centering\n"
            + "\n".join(subfig_blocks)
            + "\n"
            + caption_cmd
            + f"  \\label{{{safe_main_label}}}\n"
            "\\end{figure}\n"
        )
        return {"latex": latex_str, "markdown": "\n".join(md_lines), "files": files, "panel_count": len(panels)}

    # ==========================================================================
    # Standalone Runnable Matplotlib + Seaborn Python Code Generator
    # ==========================================================================

    @classmethod
    def _serialize_dataset_literal(cls, dataset: TabularDataset, max_rows: int = 500) -> str:
        cols = list(dataset.columns)
        rows = []
        for r in dataset.rows[:max_rows]:
            clean_r = []
            for v in r:
                if isinstance(v, float) and not math.isfinite(v):
                    clean_r.append(None)
                elif isinstance(v, (str, int, float, bool)) or v is None:
                    clean_r.append(v)
                else:
                    clean_r.append(str(v))
            rows.append(clean_r)
        return json.dumps({"columns": cols, "rows": rows}, indent=2, ensure_ascii=False)

    @classmethod
    def _emit_plot_body_lines(cls, var_prefix: str, ax_expr: str, cfg: PublicationPlotConfig) -> List[str]:
        """Emit clean, idiomatic Matplotlib/Seaborn Python statements for a chart panel."""
        ctype = cls._normalize_chart_key(cfg.chart_type)
        colors = cls.get_colors(cfg.palette, 8)
        x_col = cfg.x_col or ""
        y_col = cfg.y_col or ""
        lines = [
            f"{var_prefix}_cols = {var_prefix}_data['columns']",
            f"{var_prefix}_rows = {var_prefix}_data['rows']",
            f"{var_prefix}_palette = {colors!r}",
            f"def _col_{var_prefix}(name):",
            f"    idx = {var_prefix}_cols.index(name) if name in {var_prefix}_cols else 0",
            f"    return [r[idx] for r in {var_prefix}_rows if idx < len(r)]",
        ]

        if ctype == "horizontal_bar":
            lines += [
                f"xs_{var_prefix} = [str(v) for v in _col_{var_prefix}({x_col!r})]",
                f"ys_{var_prefix} = [float(v) for v in _col_{var_prefix}({(y_col or x_col)!r})]",
                f"{ax_expr}.barh(xs_{var_prefix}, ys_{var_prefix}, color={var_prefix}_palette[:len(xs_{var_prefix})], alpha=0.92)",
                f"{ax_expr}.invert_yaxis()",
            ]
        elif ctype in ("line", "area"):
            lines += [
                f"xs_{var_prefix} = _col_{var_prefix}({x_col!r})",
                f"ys_{var_prefix} = [float(v) for v in _col_{var_prefix}({(y_col or x_col)!r})]",
                f"{ax_expr}.plot(range(len(xs_{var_prefix})), ys_{var_prefix}, color={var_prefix}_palette[0], marker='o', linewidth=2.0)",
                f"{ax_expr}.set_xticks(range(len(xs_{var_prefix})))",
                f"{ax_expr}.set_xticklabels([str(v) for v in xs_{var_prefix}], rotation=20, ha='right')",
            ]
            if ctype == "area":
                lines.append(f"{ax_expr}.fill_between(range(len(xs_{var_prefix})), 0, ys_{var_prefix}, color={var_prefix}_palette[0], alpha=0.25)")
        elif ctype == "scatter":
            lines += [
                f"xs_{var_prefix} = [float(v) for v in _col_{var_prefix}({x_col!r})]",
                f"ys_{var_prefix} = [float(v) for v in _col_{var_prefix}({(y_col or x_col)!r})]",
                f"{ax_expr}.scatter(xs_{var_prefix}, ys_{var_prefix}, color={var_prefix}_palette[0], s=42, alpha=0.82, edgecolors='white')",
            ]
        elif ctype == "histogram":
            lines += [
                f"vals_{var_prefix} = [float(v) for v in _col_{var_prefix}({(x_col or y_col)!r}) if v is not None]",
                f"{ax_expr}.hist(vals_{var_prefix}, bins=min(24, max(5, len(vals_{var_prefix}) // 2)), color={var_prefix}_palette[0], alpha=0.82, edgecolor='white')",
            ]
        elif ctype == "gantt":
            sc = cfg.start_col or "Start"
            ec = cfg.end_col or "End"
            lines += [
                f"tasks_{var_prefix} = [str(v) for v in _col_{var_prefix}({x_col!r})]",
                f"starts_{var_prefix} = [float(v) for v in _col_{var_prefix}({sc!r})]",
                f"ends_{var_prefix} = [float(v) for v in _col_{var_prefix}({ec!r})]",
                f"durs_{var_prefix} = [max(0.0, e - s) for s, e in zip(starts_{var_prefix}, ends_{var_prefix})]",
                f"{ax_expr}.barh(range(len(tasks_{var_prefix})), durs_{var_prefix}, left=starts_{var_prefix}, height=0.58, color=[{var_prefix}_palette[i % len({var_prefix}_palette)] for i in range(len(tasks_{var_prefix}))], alpha=0.92)",
                f"{ax_expr}.set_yticks(range(len(tasks_{var_prefix})))",
                f"{ax_expr}.set_yticklabels(tasks_{var_prefix})",
                f"{ax_expr}.invert_yaxis()",
            ]
        elif ctype == "forest":
            lo_c = cfg.ci_low_col or "ci_lower"
            hi_c = cfg.ci_high_col or "ci_upper"
            lines += [
                f"lbls_{var_prefix} = [str(v) for v in _col_{var_prefix}({x_col!r})]",
                f"ests_{var_prefix} = np.array([float(v) for v in _col_{var_prefix}({(y_col or x_col)!r})])",
                f"los_{var_prefix} = np.array([float(v) for v in _col_{var_prefix}({lo_c!r})]) if {lo_c!r} in {var_prefix}_cols else ests_{var_prefix} * 0.85",
                f"his_{var_prefix} = np.array([float(v) for v in _col_{var_prefix}({hi_c!r})]) if {hi_c!r} in {var_prefix}_cols else ests_{var_prefix} * 1.15",
                f"y_pos_{var_prefix} = np.arange(len(lbls_{var_prefix}))",
                f"{ax_expr}.axvline(1.0 if np.all(ests_{var_prefix} > 0) else 0.0, color='#DC2626', linestyle='--', linewidth=1.2)",
                f"{ax_expr}.errorbar(ests_{var_prefix}, y_pos_{var_prefix}, xerr=[np.maximum(0, ests_{var_prefix} - los_{var_prefix}), np.maximum(0, his_{var_prefix} - ests_{var_prefix})], fmt='s', color={var_prefix}_palette[0], capsize=3.5)",
                f"{ax_expr}.set_yticks(y_pos_{var_prefix})",
                f"{ax_expr}.set_yticklabels(lbls_{var_prefix})",
                f"{ax_expr}.invert_yaxis()",
            ]
        elif ctype == "volcano":
            p_c = cfg.pval_col or y_col or "pvalue"
            lines += [
                f"fc_{var_prefix} = np.array([float(v) for v in _col_{var_prefix}({x_col!r})])",
                f"pv_{var_prefix} = np.clip(np.array([float(v) for v in _col_{var_prefix}({p_c!r})]), 1e-300, 1.0)",
                f"nlp_{var_prefix} = -np.log10(pv_{var_prefix})",
                f"cols_{var_prefix} = ['#D55E00' if (f >= 1.0 and p <= 0.05) else ('#0072B2' if (f <= -1.0 and p <= 0.05) else '#94A3B8') for f, p in zip(fc_{var_prefix}, pv_{var_prefix})]",
                f"{ax_expr}.scatter(fc_{var_prefix}, nlp_{var_prefix}, c=cols_{var_prefix}, s=34, alpha=0.88)",
                f"{ax_expr}.axhline(-np.log10(0.05), color='#64748B', linestyle='--', linewidth=1.0)",
                f"{ax_expr}.axvline(1.0, color='#64748B', linestyle='--', linewidth=1.0)",
                f"{ax_expr}.axvline(-1.0, color='#64748B', linestyle='--', linewidth=1.0)",
            ]
        elif ctype == "qq":
            p_c = cfg.pval_col or y_col or x_col
            lines += [
                f"pv_{var_prefix} = np.sort(np.clip([float(v) for v in _col_{var_prefix}({p_c!r}) if v is not None and float(v) > 0], 1e-300, 1.0))",
                f"n_{var_prefix} = len(pv_{var_prefix})",
                f"exp_{var_prefix} = -np.log10((np.arange(1, n_{var_prefix} + 1) - 0.5) / max(1, n_{var_prefix}))",
                f"obs_{var_prefix} = -np.log10(pv_{var_prefix})",
                f"mx_{var_prefix} = max(float(np.max(exp_{var_prefix})), float(np.max(obs_{var_prefix}))) * 1.05",
                f"{ax_expr}.plot([0, mx_{var_prefix}], [0, mx_{var_prefix}], color='#DC2626', linestyle='--', linewidth=1.2)",
                f"{ax_expr}.scatter(exp_{var_prefix}, obs_{var_prefix}, color={var_prefix}_palette[0], s=26, alpha=0.86)",
            ]
        else:
            # Generic bar / categorical summary fallback that always runs cleanly
            lines += [
                f"xs_{var_prefix} = [str(v) for v in _col_{var_prefix}({x_col!r})]",
                f"raw_y_{var_prefix} = _col_{var_prefix}({(y_col or x_col)!r})",
                f"ys_{var_prefix} = []",
                f"for _v in raw_y_{var_prefix}:",
                f"    try:",
                f"        ys_{var_prefix}.append(float(_v))",
                f"    except (ValueError, TypeError):",
                f"        ys_{var_prefix}.append(1.0)",
                f"{ax_expr}.bar(range(len(xs_{var_prefix})), ys_{var_prefix}, color=[{var_prefix}_palette[i % len({var_prefix}_palette)] for i in range(len(xs_{var_prefix}))], alpha=0.92)",
                f"{ax_expr}.set_xticks(range(len(xs_{var_prefix})))",
                f"{ax_expr}.set_xticklabels(xs_{var_prefix}, rotation=20, ha='right')",
            ]

        if cfg.title:
            lines.append(f"{ax_expr}.set_title({cfg.title!r}, fontsize=10.5, fontweight='bold')")
        if cfg.x_label or x_col:
            lines.append(f"{ax_expr}.set_xlabel({(cfg.x_label or x_col)!r})")
        if cfg.y_label or y_col:
            lines.append(f"{ax_expr}.set_ylabel({(cfg.y_label or y_col)!r})")
        if cfg.log_x:
            lines.append(f"{ax_expr}.set_xscale('log')")
        if cfg.log_y:
            lines.append(f"{ax_expr}.set_yscale('log')")
        for ref in cfg.reference_lines or []:
            if ref.span_end is not None:
                fn = "axvspan" if ref.axis == "x" else "axhspan"
                lines.append(f"{ax_expr}.{fn}({float(ref.value)!r}, {float(ref.span_end)!r}, color={ref.color!r}, alpha={float(ref.alpha)!r})")
            else:
                fn = "axvline" if ref.axis == "x" else "axhline"
                lines.append(f"{ax_expr}.{fn}({float(ref.value)!r}, color={ref.color!r}, linestyle={ref.linestyle!r}, linewidth={float(ref.linewidth)!r})")
        for ann in cfg.annotations or []:
            ax_x_val = cls._to_float(ann.x)
            if ax_x_val is not None:
                lines.append(
                    f"{ax_expr}.annotate({ann.text!r}, xy=({ax_x_val!r}, {float(ann.y)!r}), "
                    f"xytext=(10, 10), textcoords='offset points', fontsize={float(ann.fontsize)!r}, "
                    f"color={ann.color!r}, arrowprops=dict(arrowstyle='->', color={ann.color!r}) if {bool(ann.arrow)!r} else None)"
                )
        if cfg.show_grid:
            lines.append(f"{ax_expr}.grid(True, axis='y', alpha=0.5, linewidth=0.65)")
            lines.append(f"{ax_expr}.set_axisbelow(True)")
        return lines

    @classmethod
    def generate_python_code(
        cls,
        dataset: TabularDataset,
        config: Any,
        output_prefix: str = "publication_figure",
    ) -> str:
        """Emit a self-contained, runnable Matplotlib (+ optional Seaborn) Python script."""
        cfg = PublicationPlotConfig.from_plot_config(config)
        w_in, h_in, _, _ = cls._resolve_figsize_in(cfg)
        t = cls.get_theme_tokens(cfg.theme)
        data_json = cls._serialize_dataset_literal(dataset)
        body = cls._emit_plot_body_lines("p0", "ax", cfg)
        safe_prefix = re.sub(r"[^a-zA-Z0-9_.-]+", "_", str(output_prefix or "publication_figure")).strip("_") or "publication_figure"

        rc_base = cls._build_rc_params(theme=cfg.theme, dpi=int(cfg.dpi), medium_preset=cfg.medium_preset)
        header = [
            "#!/usr/bin/env python3",
            '"""Self-contained Matplotlib/Seaborn publication figure script generated by Multi-Writer."""',
            "import json",
            "import os",
            "import tempfile",
            "",
            "os.environ.setdefault('MPLBACKEND', 'Agg')",
            "if not os.environ.get('MPLCONFIGDIR'):",
            "    os.environ['MPLCONFIGDIR'] = tempfile.mkdtemp(prefix='mw_mpl_')",
            "",
            "import matplotlib",
            "import matplotlib.pyplot as plt",
            "import numpy as np",
            "try:",
            "    import seaborn as sns",
            "except ImportError:",
            "    sns = None",
            "",
            "matplotlib.rcParams.update({",
            "    'pdf.fonttype': 42,",
            "    'ps.fonttype': 42,",
            "    'svg.fonttype': 'none',",
            "    'figure.constrained_layout.use': True,",
            f"    'figure.facecolor': {t['fig_bg']!r},",
            f"    'axes.facecolor': {t['ax_bg']!r},",
            f"    'axes.edgecolor': {t['spine']!r},",
            f"    'axes.labelcolor': {t['text']!r},",
            f"    'text.color': {t['text']!r},",
            "    'axes.spines.top': False,",
            "    'axes.spines.right': False,",
            "    'font.family': 'sans-serif',",
            "    'font.sans-serif': ['DejaVu Sans', 'Helvetica', 'Arial', 'sans-serif'],",
            f"    'font.size': {float(rc_base.get('font.size', rc_base['axes.labelsize']))!r},",
            f"    'axes.titlesize': {float(rc_base['axes.titlesize'])!r},",
            f"    'axes.labelsize': {float(rc_base['axes.labelsize'])!r},",
            f"    'xtick.labelsize': {float(rc_base['xtick.labelsize'])!r},",
            f"    'ytick.labelsize': {float(rc_base['ytick.labelsize'])!r},",
            f"    'axes.linewidth': {float(rc_base['axes.linewidth'])!r},",
            "})",
            "",
            f"p0_data = json.loads({data_json!r})",
            "",
            f"fig, ax = plt.subplots(figsize=({w_in:.3f}, {h_in:.3f}))",
            "try:",
        ]
        footer = [
            f"    fig.savefig({(safe_prefix + '.svg')!r}, format='svg')",
            f"    fig.savefig({(safe_prefix + '.pdf')!r}, format='pdf')",
            f"    fig.savefig({(safe_prefix + '.png')!r}, format='png', dpi={int(cfg.dpi)})",
            "finally:",
            "    plt.close(fig)",
            "",
        ]
        indented_body = ["    " + ln for ln in body]
        return "\n".join(header + indented_body + footer)

    @classmethod
    def generate_multi_panel_python_code(
        cls,
        panels: List[PanelSpec],
        layout: str = "auto",
        width_mm: float = 170.0,
        height_mm: float = 125.0,
        width_ratios: Optional[Sequence[float]] = None,
        height_ratios: Optional[Sequence[float]] = None,
        panel_label_style: str = "upper",
        suptitle: str = "",
        theme: str = "light",
        output_prefix: str = "composite_figure",
        dpi: int = 600,
    ) -> str:
        """Emit a self-contained runnable GridSpec multi-panel Matplotlib Python script."""
        if not panels:
            raise ValueError("generate_multi_panel_python_code requires at least one PanelSpec.")
        nrows, ncols, placements = cls._compute_panel_placements(panels, layout=layout)
        w_in, h_in = max(2.5, float(width_mm) / 25.4), max(2.0, float(height_mm) / 25.4)
        t = cls.get_theme_tokens(theme)
        safe_prefix = re.sub(r"[^a-zA-Z0-9_.-]+", "_", str(output_prefix or "composite_figure")).strip("_") or "composite_figure"

        lines = [
            "#!/usr/bin/env python3",
            '"""Self-contained GridSpec multi-panel publication figure script generated by Multi-Writer."""',
            "import json",
            "import os",
            "import tempfile",
            "",
            "os.environ.setdefault('MPLBACKEND', 'Agg')",
            "if not os.environ.get('MPLCONFIGDIR'):",
            "    os.environ['MPLCONFIGDIR'] = tempfile.mkdtemp(prefix='mw_mpl_')",
            "",
            "import matplotlib",
            "import matplotlib.gridspec as gridspec",
            "import matplotlib.pyplot as plt",
            "import numpy as np",
            "",
            "matplotlib.rcParams.update({",
            "    'pdf.fonttype': 42,",
            "    'ps.fonttype': 42,",
            "    'svg.fonttype': 'none',",
            "    'figure.constrained_layout.use': True,",
            f"    'figure.facecolor': {t['fig_bg']!r},",
            f"    'axes.facecolor': {t['ax_bg']!r},",
            f"    'axes.edgecolor': {t['spine']!r},",
            f"    'axes.labelcolor': {t['text']!r},",
            f"    'text.color': {t['text']!r},",
            "    'axes.spines.top': False,",
            "    'axes.spines.right': False,",
            "})",
            "",
            f"fig = plt.figure(figsize=({w_in:.3f}, {h_in:.3f}))",
            f"gs = gridspec.GridSpec({nrows}, {ncols}, figure=fig, width_ratios={list(width_ratios) if width_ratios else None!r}, height_ratios={list(height_ratios) if height_ratios else None!r})",
            "try:",
        ]

        for idx, (panel, (r0, c0, rs, cs)) in enumerate(zip(panels, placements)):
            cfg = PublicationPlotConfig.from_plot_config(panel.config)
            lbl = cls._format_panel_label(panel.label, idx, style=panel_label_style)
            var = f"p{idx}"
            data_json = cls._serialize_dataset_literal(panel.dataset)
            lines.append(f"    # Panel {lbl}")
            lines.append(f"    {var}_data = json.loads({data_json!r})")
            lines.append(f"    ax_{var} = fig.add_subplot(gs[{r0}:{r0 + rs}, {c0}:{c0 + cs}])")
            for stmt in cls._emit_plot_body_lines(var, f"ax_{var}", cfg):
                lines.append("    " + stmt)
            lines.append(f"    ax_{var}.text(-0.10, 1.06, {lbl!r}, transform=ax_{var}.transAxes, fontsize=11.5, fontweight='bold')")

        if suptitle:
            lines.append(f"    fig.suptitle({suptitle!r}, fontsize=11.5, fontweight='bold')")
        lines += [
            f"    fig.savefig({(safe_prefix + '.svg')!r}, format='svg')",
            f"    fig.savefig({(safe_prefix + '.pdf')!r}, format='pdf')",
            f"    fig.savefig({(safe_prefix + '.png')!r}, format='png', dpi={int(dpi)})",
            "finally:",
            "    plt.close(fig)",
            "",
        ]
        return "\n".join(lines)


def _escape_latex_opt_bracket(escaped_text: str) -> str:
    """Protect literal square brackets inside LaTeX optional arguments ``\\caption[...]``."""
    return escaped_text.replace("[", "{[}").replace("]", "{]}")


def derive_short_caption(full_caption: str, max_chars: int = 120) -> str:
    """
    Derive a clean first-sentence List of Figures / List of Tables short heading
    when an explicit ``short_caption`` is left blank.
    """
    clean = re.sub(r"\s+", " ", str(full_caption or "")).strip()
    if not clean:
        return ""
    first_sent = re.split(r"(?<=[.!?])\s+", clean, maxsplit=1)[0].strip()
    # Strip trailing sentence period for crisp LOF/LOT heading style
    heading = first_sent.rstrip(".").strip() or clean
    if len(heading) > max_chars:
        cut = heading[:max_chars].rsplit(" ", 1)[0].strip()
        heading = (cut or heading[:max_chars]).rstrip(" ,;:-") + "..."
    return heading


def format_figure_caption_markup(
    short_caption: str,
    full_caption: str,
    label: str = "",
    image_path: str = "",
    fmt: str = "latex",
) -> Union[str, Dict[str, Any]]:
    """
    Format paired List of Figures (LOF) short heading + full detailed figure
    caption across LaTeX, Markdown, and Word OpenXML ``TC`` field metadata.

    Supported formats (``fmt``):
        - ``"latex"``: emits ``\\begin{figure}[htbp]...\\caption[Short Heading]{Full Detailed Caption}\\label{...}\\end{figure}``
        - ``"markdown"``: emits ``<!-- lof: Short Heading -->\\n![Short Heading](path)\\n*Figure: Full Detailed Caption*``
        - ``"docx_tc"``: returns structured dict + valid OOXML XML for hidden Word
          ``TC "Short Heading" \\f F \\l "1"`` field + visible full caption paragraph.
    """
    clean_full = re.sub(r"\s+", " ", str(full_caption or "")).strip()
    clean_short = re.sub(r"\s+", " ", str(short_caption or "")).strip()
    if not clean_short and clean_full:
        clean_short = derive_short_caption(clean_full)
    if not clean_full and clean_short:
        clean_full = clean_short

    clean_label = re.sub(r"[\r\n{}]+", "", str(label or "")).strip()
    clean_path = str(image_path or "").replace("\\", "/").strip()
    mode = str(fmt or "latex").strip().lower()

    if mode in ("latex", "tex"):
        tex_short = _escape_latex_opt_bracket(TableExporter.escape_latex(clean_short))
        tex_full = TableExporter.escape_latex(clean_full)
        lines = [r"\begin{figure}[htbp]", r"  \centering"]
        if clean_path:
            lines.append(f"  \\includegraphics[width=0.92\\linewidth]{{{clean_path}}}")
        lines.append(f"  \\caption[{tex_short}]{{{tex_full}}}")
        if clean_label:
            lines.append(f"  \\label{{{clean_label}}}")
        lines.append(r"\end{figure}")
        return "\n".join(lines)

    if mode in ("markdown", "md"):
        safe_short_comment = clean_short.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        while "--" in safe_short_comment:
            safe_short_comment = safe_short_comment.replace("--", "-")
        safe_short_comment = safe_short_comment.strip("-").strip()
        safe_alt = clean_short.replace("]", r"\]").replace("<", "&lt;").replace(">", "&gt;")
        safe_full_md = clean_full.replace("<", "&lt;").replace(">", "&gt;")
        out_lines = [
            f"<!-- lof: {safe_short_comment} -->",
            f"![{safe_alt}]({clean_path})",
            f"*Figure: {safe_full_md}*",
        ]
        return "\n".join(out_lines)

    if mode in ("docx_tc", "docx", "word"):
        w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        escaped_tc = clean_short.replace("\\", "\\\\").replace('"', '\\"')
        tc_instruction = f'TC "{escaped_tc}" \\f F \\l "1"'
        tc_xml_escaped = html.escape(tc_instruction, quote=False)
        full_xml_escaped = html.escape(clean_full, quote=False)
        tc_field_xml = (
            f'<w:r xmlns:w="{w_ns}"><w:rPr><w:vanish/></w:rPr><w:fldChar w:fldCharType="begin"/></w:r>'
            f'<w:r xmlns:w="{w_ns}"><w:rPr><w:vanish/></w:rPr>'
            f'<w:instrText xml:space="preserve"> {tc_xml_escaped} </w:instrText></w:r>'
            f'<w:r xmlns:w="{w_ns}"><w:rPr><w:vanish/></w:rPr><w:fldChar w:fldCharType="end"/></w:r>'
        )
        caption_paragraph_xml = (
            f'<w:p xmlns:w="{w_ns}">'
            f'<w:pPr><w:pStyle w:val="Caption"/><w:keepNext/><w:widowControl/></w:pPr>'
            f'<w:r><w:rPr><w:vanish/></w:rPr><w:fldChar w:fldCharType="begin"/></w:r>'
            f'<w:r><w:rPr><w:vanish/></w:rPr><w:instrText xml:space="preserve"> {tc_xml_escaped} </w:instrText></w:r>'
            f'<w:r><w:rPr><w:vanish/></w:rPr><w:fldChar w:fldCharType="end"/></w:r>'
            f'<w:r><w:t xml:space="preserve">{full_xml_escaped}</w:t></w:r>'
            f"</w:p>"
        )
        return {
            "short_caption": clean_short,
            "full_caption": clean_full,
            "label": clean_label,
            "image_path": clean_path,
            "list_id": "F",
            "level": 1,
            "tc_instruction": tc_instruction,
            "tc_field_xml": tc_field_xml,
            "caption_paragraph_xml": caption_paragraph_xml,
        }

    raise ValueError(f"Unsupported figure caption markup format: {fmt!r} (expected 'latex', 'markdown', or 'docx_tc')")


PublicationPlotterEngine.format_figure_caption_markup = staticmethod(format_figure_caption_markup)  # type: ignore[attr-defined]


__all__ = [
    "MATPLOTLIB_AVAILABLE",
    "PHYSICAL_MEDIUM_PRESETS",
    "SEABORN_AVAILABLE",
    "SCIPY_AVAILABLE",
    "AnnotationSpec",
    "PanelSpec",
    "PhysicalMediumPreset",
    "PublicationPlotConfig",
    "PublicationPlotterEngine",
    "ReferenceLineSpec",
    "apply_medium_preset_rcparams",
    "audit_svg_optical_legibility",
    "check_effective_raster_dpi",
    "derive_short_caption",
    "format_figure_caption_markup",
    "get_medium_preset",
    "resolve_gridspec_dimensions",
    "scale_svg_for_medium",
]
