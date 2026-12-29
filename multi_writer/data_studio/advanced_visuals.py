"""
Multi-Writer — ChromaPlot Advanced: 3D, Geospatial, Big-Data Datashader/Hexbin,
Force-Directed Networks, Genomic Circos, Polar, Ternary, Broken Axes & Zero-CDN
Interactive HTML5 Engine.
==============================================================================
Module:       multi_writer.data_studio.advanced_visuals
Layer:        Data Studio — ChromaPlot Advanced Scientific Visualisation
License:      Proprietary — All Rights Reserved (Copyright (c) 2026 Yonatan Ariel Wolberg)
Dependencies: Python stdlib + optional `matplotlib` / `numpy` (zero extra deps,
              zero external CDNs, zero dynamic code evaluation).
"""

from __future__ import annotations

import datetime as _dt
import html as _html
import io
import json
import math
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..core.logging_utils import get_logger, log_suppressed

_logger = get_logger("data_studio.advanced_visuals")

try:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    from matplotlib import patches as mpatches
    from matplotlib.path import Path as MplPath
    from matplotlib.ticker import FuncFormatter
    from mpl_toolkits.mplot3d import Axes3D  # noqa: F401
    import numpy as np

    _MPL_OK = True
except Exception as _mpl_exc:
    log_suppressed(_logger, "Matplotlib/NumPy unavailable for advanced_visuals", _mpl_exc)
    mdates = None  # type: ignore[assignment]
    plt = None  # type: ignore[assignment]
    mpatches = None  # type: ignore[assignment]
    MplPath = None  # type: ignore[assignment]
    FuncFormatter = None  # type: ignore[assignment]
    np = None  # type: ignore[assignment]
    _MPL_OK = False


ADVANCED_CHART_KINDS: Tuple[str, ...] = (
    "scatter3d",
    "surface3d",
    "wireframe3d",
    "mesh3d",
    "choropleth",
    "geo_scatter",
    "geo_map",
    "datashader",
    "density2d",
    "hexbin",
    "network",
    "force_graph",
    "polar",
    "circos",
    "ternary",
    "broken_axis",
    "range_bar",
    "kpi_cards",
    "schematic",
)

_OKABE_ITO = [
    "#0072B2", "#E69F00", "#009E73", "#D55E00",
    "#56B4E9", "#CC79A7", "#F0E442", "#000000",
]

_PALETTES: Dict[str, List[str]] = {
    "okabe_ito": _OKABE_ITO,
    "thesis": [
        "#0B3C5D", "#157A75", "#B82925", "#C99018",
        "#8B9EB3", "#7B32B3", "#3B7EA1", "#475569",
    ],
    "nature": [
        "#E64B35", "#4DBBD5", "#00A087", "#3C5488",
        "#F39B7F", "#8491B4", "#91D1C2", "#DC0000",
    ],
    "science": [
        "#3B4992", "#EE0000", "#008B45", "#631879",
        "#008280", "#BB0021", "#5F559B", "#A20056",
    ],
    "academic_navy": [
        "#1B365D", "#2B6CB0", "#0F766E", "#B45309",
        "#5B21B6", "#2C5282", "#9B2C2C", "#475569",
    ],
    "viridis": [
        "#440154", "#443983", "#31688E", "#21918C",
        "#35B779", "#90D743", "#FDE725", "#2A788E",
    ],
}


def _resolve_palette(spec: Dict[str, Any], parent_palette: Optional[str] = None) -> List[str]:
    raw = spec.get("palette") or parent_palette or "okabe_ito"
    if isinstance(raw, list) and raw:
        return [str(c) for c in raw]
    key = str(raw).strip().lower().replace("-", "_")
    return list(_PALETTES.get(key, _OKABE_ITO))

_BUILTIN_GEO_REGIONS: List[Tuple[str, str, List[Tuple[float, float]]]] = [
    ("NA", "North America", [(-165, 65), (-135, 70), (-95, 72), (-60, 52), (-75, 35), (-82, 24), (-97, 25), (-105, 19), (-84, 9), (-112, 28), (-125, 49), (-150, 60)]),
    ("SA", "South America", [(-79, 9), (-62, 10), (-35, -6), (-39, -18), (-53, -34), (-68, -55), (-74, -46), (-71, -18), (-81, -5)]),
    ("EU", "Europe", [(-9, 37), (-9, 43), (-4, 48), (3, 51), (10, 58), (28, 70), (42, 66), (40, 45), (28, 41), (15, 38), (2, 42)]),
    ("AF", "Africa", [(-17, 15), (-6, 36), (11, 37), (32, 31), (43, 12), (51, 11), (41, -2), (39, -15), (33, -26), (20, -35), (15, -26), (12, -6), (9, 4), (-8, 5)]),
    ("ZAF", "South Africa", [(17, -29), (20, -25), (29, -22), (33, -27), (28, -33), (19, -34.5)]),
    ("KEN", "Kenya", [(34, 4.5), (41, 4.0), (41, -1.5), (39, -4.5), (34, -1.0)]),
    ("NGA", "Nigeria", [(3, 6.5), (3, 13.5), (14, 13.0), (12, 6.0), (7, 4.5)]),
    ("AS", "Asia", [(42, 42), (55, 68), (105, 74), (170, 66), (142, 53), (130, 35), (121, 23), (105, 10), (98, 16), (88, 22), (77, 8), (67, 25), (56, 26), (45, 13), (36, 31)]),
    ("AU", "Oceania", [(114, -22), (130, -12), (143, -11), (153, -28), (148, -38), (137, -35), (115, -34)]),
]

_GRCH38_CHROMS: List[Tuple[str, float]] = [
    ("chr1", 248.96), ("chr2", 242.19), ("chr3", 198.30), ("chr4", 190.21),
    ("chr5", 181.54), ("chr6", 170.81), ("chr7", 159.35), ("chr8", 145.14),
    ("chr9", 138.39), ("chr10", 133.80), ("chr11", 135.09), ("chr12", 133.28),
    ("chr13", 114.36), ("chr14", 107.04), ("chr15", 101.99), ("chr16", 90.34),
    ("chr17", 83.26), ("chr18", 80.37), ("chr19", 58.62), ("chr20", 64.44),
    ("chr21", 46.71), ("chr22", 50.82), ("chrX", 156.04), ("chrY", 57.23),
]


UNIVERSAL_PIPELINE_KEYS: Tuple[str, ...] = (
    "x_scale",
    "y_scale",
    "x_tick_format",
    "y_tick_format",
    "linthresh",
    "confidence_bands",
    "shaded_regions",
    "trendlines",
    "trendline",
    "n_badges",
    "legend_position",
    "hatch",
    "hatches",
    "linestyle",
    "marker",
    "inset_zoom",
    "subtitle",
    "footnote",
    "alt",
    "description",
    "transparent",
    "error_bars",
    "significance_brackets",
    "reference_lines",
    "annotations",
)


def _series_has_advanced_opts(spec: Dict[str, Any]) -> bool:
    for s in list(spec.get("series") or []):
        if isinstance(s, dict) and any(
            s.get(k) is not None
            for k in (
                "color", "colors", "linestyle", "marker", "markersize", "linewidth",
                "hatch", "hatches", "value_labels", "yerr", "y_err", "yerr_low",
                "yerr_high", "xerr_low", "xerr_high", "y_axis", "point_labels",
            )
        ):
            return True
    return False


def is_advanced_chart_spec(spec: Dict[str, Any]) -> bool:
    """Return True if a declarative JSON chart spec targets an advanced engine, broken axis, rich multipanel, or universal cross-chart layer."""
    kind = str(spec.get("kind") or spec.get("chart_type") or "").strip().lower().replace("-", "_")
    if kind in ADVANCED_CHART_KINDS:
        return True
    if spec.get("panels"):
        if any(
            spec.get(k) is not None
            for k in (
                "width_ratios", "height_ratios", "shared_legend", "hspace", "wspace",
                "subtitle", "footnote", "transparent", "palette",
            )
        ):
            return True
        for p in list(spec.get("panels") or []):
            if isinstance(p, dict) and (
                is_advanced_chart_spec(p)
                or any(p.get(k) is not None for k in ("row", "col", "rowspan", "colspan", "panel_label", "colors", "value_labels", "right_y_label", "xlim", "ylim", "x_ticks", "y_ticks", "x_tick_rotation", "invert_y", "colormap"))
            ):
                return True
        return False
    if any(spec.get(k) is not None for k in ("broken_y", "right_y_label", "colors", "value_labels", "xlim", "ylim", "x_ticks", "y_ticks", "x_tick_rotation", "invert_y", "colormap", "shared_legend")):
        return True
    if any(spec.get(k) is not None for k in UNIVERSAL_PIPELINE_KEYS):
        return True
    if _series_has_advanced_opts(spec):
        return True
    return False


def _validate_finite_array(vals: Sequence[Any], name: str, max_len: int = 2_000_000) -> "np.ndarray":
    if len(vals) == 0:
        raise ValueError(f"Advanced chart field '{name}' cannot be empty.")
    if len(vals) > max_len:
        raise ValueError(f"Advanced chart field '{name}' exceeds safety cap ({max_len}).")
    arr = np.asarray(vals, dtype=float)
    if not np.all(np.isfinite(arr)):
        raise ValueError(f"Advanced chart field '{name}' contains non-finite values.")
    return arr


def _project_geo(lon: float, lat: float, proj: str) -> Optional[Tuple[float, float]]:
    if proj == "mercator":
        lat_r = math.radians(max(-80.0, min(80.0, lat)))
        my = math.log(math.tan(math.pi / 4.0 + lat_r * 0.5))
        max_y = math.log(math.tan(math.pi / 4.0 + math.radians(80.0) * 0.5))
        return (lon / 180.0, (my / max_y) * 0.60)
    if proj == "robinson":
        lat_r = math.radians(max(-90.0, min(90.0, lat)))
        sx = 0.8487 * (max(0.0, math.cos(lat_r)) ** 0.45)
        return ((lon / 180.0) * sx, (lat / 180.0) * 1.04)
    if proj == "orthographic":
        lon0 = math.radians(20.0)
        lat0 = 0.0
        lam = math.radians(lon)
        phi = math.radians(lat)
        cos_c = math.sin(lat0) * math.sin(phi) + math.cos(lat0) * math.cos(phi) * math.cos(lam - lon0)
        if cos_c < 0.0:
            return None
        gx = math.cos(phi) * math.sin(lam - lon0)
        gy = math.cos(lat0) * math.sin(phi) - math.sin(lat0) * math.cos(phi) * math.cos(lam - lon0)
        return (gx, gy)
    return (lon, lat)


def _render_3d(fig: Any, spec: Dict[str, Any], kind: str) -> None:
    ax = fig.add_subplot(111, projection="3d")
    azim = float(spec.get("azim", -52.0))
    elev = float(spec.get("elev", 26.0))
    ax.view_init(elev=elev, azim=azim)
    title = str(spec.get("title") or "").strip()
    if title:
        ax.set_title(title, fontsize=12, fontweight="bold", pad=12)
    ax.set_xlabel(str(spec.get("x_label") or "X"), fontsize=9.5)
    ax.set_ylabel(str(spec.get("y_label") or "Y"), fontsize=9.5)
    ax.set_zlabel(str(spec.get("z_label") or "Z"), fontsize=9.5)

    if kind == "scatter3d":
        xs = _validate_finite_array(spec.get("x") or [], "x")
        ys = _validate_finite_array(spec.get("y") or [], "y")
        zs = _validate_finite_array(spec.get("z") or [], "z")
        if not (len(xs) == len(ys) == len(zs)):
            raise ValueError("scatter3d requires equal-length x, y, z arrays.")
        sc = ax.scatter(xs, ys, zs, c=zs, cmap="viridis", s=34, alpha=0.88, edgecolors="#FFFFFF", linewidths=0.4)
        fig.colorbar(sc, ax=ax, shrink=0.65, pad=0.10, label=str(spec.get("z_label") or "Z"))
        return

    z_raw = spec.get("z") if spec.get("z") is not None else spec.get("z_grid")
    if not isinstance(z_raw, list) or len(z_raw) < 2:
        raise ValueError(f"{kind} requires a 2D numeric 'z' matrix (>= 2x2).")
    z_mat = _validate_finite_array(z_raw, "z")
    if z_mat.ndim != 2 or z_mat.shape[0] < 2 or z_mat.shape[1] < 2:
        raise ValueError(f"{kind} requires a 2D 'z' matrix with shape >= (2, 2).")
    ny, nx = z_mat.shape
    x_grid = np.linspace(0.0, 1.0, nx)
    y_grid = np.linspace(0.0, 1.0, ny)
    xx, yy = np.meshgrid(x_grid, y_grid)
    if kind == "wireframe3d":
        ax.plot_wireframe(xx, yy, z_mat, color="#0072B2", linewidth=1.0)
    else:
        surf = ax.plot_surface(xx, yy, z_mat, cmap="viridis", edgecolor="#FFFFFF" if kind == "mesh3d" else "none", linewidth=0.35, alpha=0.92)
        fig.colorbar(surf, ax=ax, shrink=0.65, pad=0.10, label=str(spec.get("z_label") or "Z"))


def _render_geo(fig: Any, spec: Dict[str, Any]) -> None:
    ax = fig.add_subplot(111)
    proj = str(spec.get("projection") or "equirectangular").strip().lower()
    title = str(spec.get("title") or "").strip()
    if title:
        ax.set_title(title, fontsize=12, fontweight="bold", pad=10)

    vals_map: Dict[str, float] = {}
    raw_vals = spec.get("values")
    if isinstance(raw_vals, dict):
        for k, v in raw_vals.items():
            fv = float(v)
            if math.isfinite(fv):
                vals_map[str(k).upper()] = fv
    vmin = min(vals_map.values()) if vals_map else 0.0
    vmax = max(vals_map.values()) if vals_map else 1.0
    cmap = plt.get_cmap("viridis")

    if proj == "orthographic":
        globe = mpatches.Circle((0.0, 0.0), 1.0, facecolor="#E0F2FE", edgecolor="#334155", linewidth=1.2)
        ax.add_patch(globe)
        ax.set_xlim(-1.12, 1.12)
        ax.set_ylim(-1.12, 1.12)
    else:
        ax.set_facecolor("#EFF6FF")
        if proj == "equirectangular":
            ax.set_xlim(-182, 182)
            ax.set_ylim(-90, 90)
            ax.set_xlabel("Longitude (°)")
            ax.set_ylabel("Latitude (°)")
            ax.grid(True, linestyle="--", alpha=0.45, color="#94A3B8")
        elif proj == "robinson":
            ax.set_xlim(-0.92, 0.92)
            ax.set_ylim(-0.56, 0.56)
            ax.set_xticks([])
            ax.set_yticks([])
        else:
            ax.set_xlim(-1.05, 1.05)
            ax.set_ylim(-0.65, 0.65)
            ax.set_xticks([])
            ax.set_yticks([])

    for code, name, coords in _BUILTIN_GEO_REGIONS:
        projected = [p for lon, lat in coords if (p := _project_geo(lon, lat, proj)) is not None]
        if len(projected) < 3:
            continue
        val_found = vals_map.get(code)
        if val_found is None:
            val_found = vals_map.get(name.upper())
        if val_found is None and code == "AU":
            val_found = vals_map.get("AUSTRALIA")
        if val_found is not None:
            t = (val_found - vmin) / max(1e-9, vmax - vmin)
            fill = cmap(max(0.0, min(1.0, t)))
        else:
            fill = "#E2E8F0"
        poly = mpatches.Polygon(projected, closed=True, facecolor=fill, edgecolor="#334155", linewidth=0.85)
        ax.add_patch(poly)

    for pi, pt in enumerate(spec.get("points") or []):
        lon = float(pt.get("lon", 0.0))
        lat = float(pt.get("lat", 0.0))
        sz = max(20.0, min(220.0, float(pt.get("size", 5.5)) * 12.0))
        p_xy = _project_geo(lon, lat, proj)
        if p_xy is None:
            continue
        col = _OKABE_ITO[pi % len(_OKABE_ITO)]
        ax.scatter([p_xy[0]], [p_xy[1]], s=sz, color=col, edgecolors="#FFFFFF", linewidths=0.8, zorder=5)
        lbl = str(pt.get("label") or "").strip()
        if lbl:
            ax.annotate(lbl, p_xy, xytext=(5, 4), textcoords="offset points", fontsize=8.5, fontweight="bold", color="#0F172A")

    if vals_map:
        sm = plt.cm.ScalarMappable(cmap=cmap, norm=plt.Normalize(vmin=vmin, vmax=vmax))
        sm.set_array([])
        fig.colorbar(sm, ax=ax, shrink=0.78, pad=0.03, label=str(spec.get("value_label") or "Value"))
    ax.set_aspect("equal", adjustable="box")


def _render_datashader_or_hexbin(fig: Any, spec: Dict[str, Any], kind: str) -> None:
    ax = fig.add_subplot(111)
    xs = _validate_finite_array(spec.get("x") or [], "x")
    ys = _validate_finite_array(spec.get("y") or [], "y")
    if len(xs) != len(ys):
        raise ValueError(f"{kind} requires equal-length x and y arrays.")
    title = str(spec.get("title") or "").strip()
    if title:
        ax.set_title(title, fontsize=12, fontweight="bold", pad=10)
    ax.set_xlabel(str(spec.get("x_label") or "X"), fontsize=10)
    ax.set_ylabel(str(spec.get("y_label") or "Y"), fontsize=10)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    if kind == "hexbin":
        gridsize = max(5, min(60, int(spec.get("gridsize", 18))))
        hb = ax.hexbin(xs, ys, gridsize=gridsize, cmap="viridis", bins="log", mincnt=1)
        fig.colorbar(hb, ax=ax, label="log10(Count)")
        return

    gw = max(16, min(512, int(spec.get("grid_w", 180))))
    gh = max(16, min(512, int(spec.get("grid_h", 120))))
    hist, xedges, yedges = np.histogram2d(xs, ys, bins=[gw, gh])
    density = np.log1p(hist.T)
    masked = np.ma.masked_where(hist.T == 0, density)
    cmap = plt.get_cmap("viridis").with_extremes(bad="#FFFFFF")
    im = ax.imshow(
        masked,
        origin="lower",
        extent=[float(xedges[0]), float(xedges[-1]), float(yedges[0]), float(yedges[-1])],
        aspect="auto",
        cmap=cmap,
        interpolation="nearest",
    )
    fig.colorbar(im, ax=ax, label="log(1 + Density)")
    apply_universal_plot_layers(fig, ax, spec, is_cartesian=True)


def _parse_x_values(raw: Sequence[Any]) -> Tuple["np.ndarray", bool]:
    """Parse numeric or ISO-8601 date strings to float coordinates (matplotlib date numbers if dates)."""
    if not raw:
        return np.asarray([], dtype=float), False
    if isinstance(raw[0], str):
        parsed_dates: List[float] = []
        for s in raw:
            st = str(s).strip()
            parts = st.replace("/", "-").split("-")
            if len(parts) == 2:
                st = f"{parts[0]}-{parts[1]}-01"
            dt_obj = _dt.date.fromisoformat(st[:10])
            parsed_dates.append(float(mdates.date2num(dt_obj)))
        return np.asarray(parsed_dates, dtype=float), True
    return _validate_finite_array(raw, "x"), False


def _make_tick_formatter(fmt_spec: str) -> Optional[Any]:
    raw = str(fmt_spec or "").strip().lower()
    if not raw or raw == "auto":
        return None
    if raw.startswith("fixed:"):
        try:
            nd = max(0, min(6, int(raw.split(":", 1)[1])))
        except ValueError:
            nd = 2
        return FuncFormatter(lambda v, _p, _n=nd: f"{v:.{_n}f}")
    if raw == "si":
        def _si(v: float, _pos: Any) -> str:
            av = abs(v)
            if av >= 1e9:
                return f"{v / 1e9:.1f}G"
            if av >= 1e6:
                return f"{v / 1e6:.1f}M"
            if av >= 1e3:
                return f"{v / 1e3:.1f}k"
            if 0.0 < av < 1e-2:
                return f"{v * 1e3:.1f}m"
            return f"{v:g}"
        return FuncFormatter(_si)
    if raw in ("sci", "scientific"):
        def _sci(v: float, _pos: Any) -> str:
            if abs(v) < 1e-12:
                return "0"
            exp = int(math.floor(math.log10(abs(v))))
            mant = v / (10.0 ** exp)
            return f"${mant:.1f} \\times 10^{{{exp}}}$"
        return FuncFormatter(_sci)
    if raw in ("percent", "%", "pct"):
        def _pct(v: float, _pos: Any) -> str:
            val = v * 100.0 if abs(v) <= 2.5 else v
            return f"{val:.0f}%" if abs(val - round(val)) < 1e-4 else f"{val:.1f}%"
        return FuncFormatter(_pct)
    if raw in ("date", "datetime") and mdates is not None:
        return mdates.DateFormatter("%Y-%m-%d")
    return None


def _normalize_linestyle(ls: str) -> str:
    m = {"solid": "-", "-": "-", "dashed": "--", "--": "--", "dotted": ":", ":": ":", "dashdot": "-.", "-.": "-."}
    return m.get(str(ls or "").strip().lower(), "-")


def _normalize_marker(mk: str) -> str:
    m = {
        "circle": "o", "o": "o", "square": "s", "s": "s",
        "triangle": "^", "^": "^", "v": "v", "diamond": "D", "d": "D",
        "star": "*", "*": "*", "plus": "P", "+": "+", "p": "P",
        "cross": "x", "x": "x", "none": "", "": "",
    }
    return m.get(str(mk or "").strip().lower(), "o")


def apply_universal_plot_layers(
    fig: Any,
    ax: Any,
    spec: Dict[str, Any],
    *,
    is_cartesian: bool = True,
    is_datetime_x: bool = False,
    is_multipanel: bool = False,
    extra_legend_ax: Optional[Any] = None,
) -> None:
    """Apply all 4 universal cross-chart pipeline layers to any Matplotlib figure/axes:
    1) symlog/logit/log2/datetime scales & SI/sci/percent/fixed/date tick formatters
    2) shaded_regions, confidence_bands, error_bars, OLS trendlines (+ R^2), reference_lines (x/y/diag),
       significance_brackets, n_badges, auto-repelled annotations, inset_zoom
    3) legend_position (auto/top/bottom/right/left/inside/none)
    4) subtitle, caption/footnote, transparent background
    """
    transparent = bool(spec.get("transparent", False))
    if transparent:
        fig.patch.set_facecolor("none")
        fig.patch.set_alpha(0.0)
        ax.set_facecolor("none")

    if is_cartesian:
        linthresh = max(1e-9, float(spec.get("linthresh", 1.0)))
        x_sc = str(spec.get("x_scale") or ("log" if spec.get("log_x") else ("datetime" if is_datetime_x else "linear"))).strip().lower()
        y_sc = str(spec.get("y_scale") or ("log" if spec.get("log_y") else "linear")).strip().lower()
        for axis_name, sc in (("x", x_sc), ("y", y_sc)):
            setter = ax.set_xscale if axis_name == "x" else ax.set_yscale
            if sc in ("log", "log10"):
                setter("log", base=10)
            elif sc == "log2":
                setter("log", base=2)
            elif sc == "symlog":
                setter("symlog", linthresh=linthresh)
            elif sc == "logit":
                setter("logit")
        if x_sc in ("datetime", "date", "time") or is_datetime_x:
            ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))
            fig.autofmt_xdate(rotation=25)
        xfmt = _make_tick_formatter(str(spec.get("x_tick_format") or ""))
        yfmt = _make_tick_formatter(str(spec.get("y_tick_format") or ""))
        if xfmt is not None:
            ax.xaxis.set_major_formatter(xfmt)
        if yfmt is not None:
            ax.yaxis.set_major_formatter(yfmt)

        xlim = spec.get("xlim")
        if isinstance(xlim, (list, tuple)) and len(xlim) == 2:
            ax.set_xlim(float(xlim[0]), float(xlim[1]))
        ylim = spec.get("ylim")
        if isinstance(ylim, (list, tuple)) and len(ylim) == 2:
            ax.set_ylim(float(ylim[0]), float(ylim[1]))

        if isinstance(spec.get("x_ticks"), list):
            ax.set_xticks([float(v) for v in spec["x_ticks"]])
        if isinstance(spec.get("x_ticklabels"), list):
            rot = float(spec.get("x_tick_rotation", 0.0))
            ha_t = "right" if rot >= 20.0 else "center"
            ax.set_xticklabels([str(v) for v in spec["x_ticklabels"]], rotation=rot, ha=ha_t, fontsize=float(spec.get("x_tick_fontsize", 8.5)))
        elif spec.get("x_tick_rotation"):
            rot = float(spec.get("x_tick_rotation", 0.0))
            for lbl_t in ax.get_xticklabels():
                lbl_t.set_rotation(rot)
                lbl_t.set_ha("right" if rot >= 20.0 else "center")
        if isinstance(spec.get("y_ticks"), list):
            ax.set_yticks([float(v) for v in spec["y_ticks"]])
        if isinstance(spec.get("y_ticklabels"), list):
            ax.set_yticklabels([str(v) for v in spec["y_ticklabels"]], fontsize=float(spec.get("y_tick_fontsize", 8.5)))
        if bool(spec.get("invert_y", False)) and not ax.yaxis_inverted():
            ax.invert_yaxis()

        # Shaded regions
        for reg in list(spec.get("shaded_regions") or []):
            axis_r = str(reg.get("axis") or "y").strip().lower()
            lo_r, hi_r = float(reg.get("min", 0.0)), float(reg.get("max", 1.0))
            col = str(reg.get("color") or "#10B981")
            alpha = max(0.03, min(0.65, float(reg.get("alpha", 0.14))))
            lbl = str(reg.get("label") or "").strip()
            if axis_r == "x":
                ax.axvspan(lo_r, hi_r, color=col, alpha=alpha, zorder=0)
                if lbl:
                    lcol = str(reg.get("label_color") or ("#475569" if col.upper() in ("#E2E8F0", "#F1F5F9", "#ECFDF5", "#FEF9C3") else col))
                    ax.text(0.5 * (lo_r + hi_r), ax.get_ylim()[1] - 0.02 * (ax.get_ylim()[1] - ax.get_ylim()[0]), lbl, ha="center", va="top", fontsize=8.2, fontweight="bold", color=lcol, zorder=5)
            else:
                ax.axhspan(lo_r, hi_r, color=col, alpha=alpha, zorder=0)
                if lbl:
                    lcol = str(reg.get("label_color") or ("#475569" if col.upper() in ("#E2E8F0", "#F1F5F9", "#ECFDF5", "#FEF9C3") else col))
                    ax.text(ax.get_xlim()[1], hi_r, f" {lbl}", ha="right", va="top", fontsize=8.2, fontweight="bold", color=lcol, zorder=5)

        # Confidence bands
        for bi, band in enumerate(list(spec.get("confidence_bands") or [])):
            ylo = _validate_finite_array(band.get("y_low") or band.get("low") or [], "y_low")
            yhi = _validate_finite_array(band.get("y_high") or band.get("high") or [], "y_high")
            bx_raw = band.get("x")
            bx = _parse_x_values(bx_raw)[0] if bx_raw is not None else np.arange(len(ylo), dtype=float)
            if len(bx) == len(ylo) == len(yhi):
                col = str(band.get("color") or _OKABE_ITO[bi % len(_OKABE_ITO)])
                alpha = max(0.04, min(0.7, float(band.get("alpha", 0.20))))
                ax.fill_between(bx, ylo, yhi, color=col, alpha=alpha, edgecolor="none", zorder=1)

        # Standalone symmetric/asymmetric error bars
        for eb in list(spec.get("error_bars") or []):
            if not isinstance(eb, dict):
                continue
            xv = float(eb.get("x", 0.0))
            yv = float(eb.get("y", 0.0))
            col = str(eb.get("color") or "#1E293B")
            ysym = abs(float(eb.get("yerr", 0.0)))
            ylo = abs(float(eb.get("yerr_low", ysym)))
            yhi = abs(float(eb.get("yerr_high", ysym)))
            xsym = abs(float(eb.get("xerr", 0.0)))
            xlo = abs(float(eb.get("xerr_low", xsym)))
            xhi = abs(float(eb.get("xerr_high", xsym)))
            ax.errorbar(
                [xv], [yv],
                yerr=[[ylo], [yhi]] if (ylo > 0 or yhi > 0) else None,
                xerr=[[xlo], [xhi]] if (xlo > 0 or xhi > 0) else None,
                fmt="none", ecolor=col, elinewidth=1.2, capsize=3.5, zorder=5,
            )

        # OLS Trendlines
        trends = list(spec.get("trendlines") or [])
        if not trends and bool(spec.get("trendline", False)):
            s_list = list(spec.get("series") or [])
            if s_list and isinstance(s_list[0], dict):
                s0 = s_list[0]
                ty_raw = s0.get("y") if s0.get("y") is not None else s0.get("values")
                if ty_raw:
                    tx_raw = s0.get("x") if s0.get("x") is not None else list(range(len(ty_raw)))
                    trends.append({"x": tx_raw, "y": ty_raw, "color": "#D55E00", "show_eq": True, "show_r2": True})
        s_list_all = list(spec.get("series") or [])
        for ti, tr in enumerate(trends):
            if not isinstance(tr, dict):
                continue
            tx_raw = tr.get("x")
            ty_raw = tr.get("y")
            if ty_raw is None:
                sidx = int(tr.get("series_index", 0) or 0)
                if 0 <= sidx < len(s_list_all) and isinstance(s_list_all[sidx], dict):
                    ssrc = s_list_all[sidx]
                    ty_raw = ssrc.get("y") if ssrc.get("y") is not None else ssrc.get("values")
                    if tx_raw is None:
                        tx_raw = ssrc.get("x") if ssrc.get("x") is not None else list(range(len(ty_raw or [])))
            if not ty_raw:
                continue
            tx, _ = _parse_x_values(tx_raw if tx_raw is not None else list(range(len(ty_raw))))
            ty = _validate_finite_array(ty_raw, "trend_y")
            if len(tx) >= 2 and len(tx) == len(ty) and float(np.ptp(tx)) > 1e-12:
                slope, intercept = np.polyfit(tx, ty, 1)
                preds = slope * tx + intercept
                ss_res = float(np.sum((ty - preds) ** 2))
                ss_tot = float(np.sum((ty - float(np.mean(ty))) ** 2))
                r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-12 else 1.0
                col = str(tr.get("color") or _OKABE_ITO[(ti + 1) % len(_OKABE_ITO)])
                xline = np.linspace(float(np.min(tx)), float(np.max(tx)), 40)
                ax.plot(xline, slope * xline + intercept, color=col, linestyle="--", linewidth=1.7, zorder=4)
                if tr.get("show_eq", True) or tr.get("show_r2", True):
                    eq = f"y = {slope:.2f}x + {intercept:.2f} (R² = {r2:.3f})"
                    ax.text(0.02, 0.96 - ti * 0.07, eq, transform=ax.transAxes, fontsize=8.5, fontweight="bold", color=col, va="top")

        # Reference lines (x, y, diag y=mx+b)
        xlo_ax, xhi_ax = ax.get_xlim()
        ylo_ax, yhi_ax = ax.get_ylim()
        for ref in list(spec.get("reference_lines") or []):
            ax_r = str(ref.get("axis") or "y").strip().lower()
            col = str(ref.get("color") or "#DC2626")
            ls = _normalize_linestyle(str(ref.get("linestyle") or "dashed"))
            lw = float(ref.get("linewidth", 1.35))
            lbl = str(ref.get("label") or "").strip()
            in_leg = bool(ref.get("in_legend", False))
            leg_lbl = lbl if in_leg else None
            ref_pill = {"boxstyle": "round,pad=0.18", "facecolor": "#FFFFFF", "edgecolor": "none", "alpha": 0.88}
            if ax_r in ("diag", "diagonal", "identity"):
                sl = float(ref.get("slope", 1.0))
                ic = float(ref.get("intercept", 0.0))
                xd = np.linspace(xlo_ax, xhi_ax, 20)
                ax.plot(xd, sl * xd + ic, color=col, linestyle=ls, linewidth=lw, label=leg_lbl, zorder=3)
                if lbl and not in_leg:
                    ax.text(xhi_ax, sl * xhi_ax + ic, f" {lbl}", ha="right", va="bottom", fontsize=7.8, fontweight="bold", color=col, bbox=ref_pill, zorder=6)
            elif ax_r == "x":
                xv = float(ref.get("value", 0.0))
                ax.axvline(xv, color=col, linestyle=ls, linewidth=lw, label=leg_lbl, zorder=3)
                if lbl and not in_leg:
                    va_r = "top" if not ax.yaxis_inverted() else "bottom"
                    y_txt = yhi_ax - 0.03 * (yhi_ax - ylo_ax) if not ax.yaxis_inverted() else yhi_ax + 0.03 * (ylo_ax - yhi_ax)
                    ax.text(xv + 0.01 * (xhi_ax - xlo_ax), y_txt, lbl, ha="left", va=va_r, fontsize=7.8, fontweight="bold", color=col, bbox=ref_pill, zorder=6)
            else:
                yv = float(ref.get("value", 0.0))
                ax.axhline(yv, color=col, linestyle=ls, linewidth=lw, label=leg_lbl, zorder=3)
                if lbl and not in_leg:
                    ax.text(xhi_ax - 0.01 * (xhi_ax - xlo_ax), yv, lbl, ha="right", va="bottom", fontsize=7.8, fontweight="bold", color=col, bbox=ref_pill, zorder=6)

        # Significance brackets
        for bi, br in enumerate(list(spec.get("significance_brackets") or [])):
            x1, x2 = float(br.get("x1", 0.0)), float(br.get("x2", 1.0))
            yb = float(br.get("y", yhi_ax * 0.92))
            span_y = max(1e-6, yhi_ax - ylo_ax)
            yb_eff = yb + bi * 0.05 * span_y
            tick_h = 0.025 * span_y
            ax.plot([x1, x1, x2, x2], [yb_eff - tick_h, yb_eff, yb_eff, yb_eff - tick_h], color="#1E293B", linewidth=1.2, zorder=6)
            ax.text(0.5 * (x1 + x2), yb_eff + 0.008 * span_y, str(br.get("label") or "*"), ha="center", va="bottom", fontsize=9.0, fontweight="bold", color="#1E293B", zorder=6)

        # n= sample-size badges
        badges = list(spec.get("n_badges") or [])
        for bi, bg in enumerate(badges):
            if isinstance(bg, str):
                bx = float(bi)
                by = ylo_ax + 0.04 * max(1e-6, yhi_ax - ylo_ax)
                btxt = bg
            elif isinstance(bg, dict):
                bx = float(bg.get("x", bi))
                by = float(bg.get("y", ylo_ax + 0.04 * max(1e-6, yhi_ax - ylo_ax)))
                btxt = str(bg.get("label") or (f"n={bg['n']}" if bg.get("n") is not None else ""))
            else:
                continue
            if btxt:
                ax.text(
                    bx, by, btxt, ha="center", va="bottom", fontsize=8.0, fontweight="bold", color="#334155",
                    bbox={"boxstyle": "round,pad=0.22", "facecolor": "#F8FAFC", "edgecolor": "#CBD5E1", "linewidth": 0.7, "alpha": 0.92},
                    zorder=6,
                )

        # Annotations: explicit positioned/boxed callouts + auto-repelled leader annotations
        anns = [a for a in list(spec.get("annotations") or []) if isinstance(a, dict) and str(a.get("text") or "").strip()]
        auto_anns: List[Dict[str, Any]] = []
        for a in anns:
            txt = str(a["text"]).strip()
            is_explicit = (a.get("xytext") is not None) or (a.get("box") is not None) or (a.get("arrow") is False) or (str(a.get("xycoords") or "") == "axes")
            if not is_explicit:
                auto_anns.append(a)
                continue
            fs = float(a.get("fontsize", 8.0))
            tcol = str(a.get("text_color") or a.get("color") or "#0F172A")
            ha_a = str(a.get("ha") or "left")
            va_a = str(a.get("va") or "center")
            fw_a = "bold" if a.get("bold", True) else "normal"
            fst_a = "italic" if a.get("italic", False) else "normal"
            bbox_d = None
            if a.get("box", False):
                bbox_d = {
                    "boxstyle": "round,pad=0.32",
                    "facecolor": str(a.get("bg_color") or "#F8FAFC"),
                    "edgecolor": str(a.get("border_color") or tcol),
                    "linewidth": float(a.get("border_width", 1.1)),
                    "alpha": float(a.get("alpha", 0.94)),
                }
            has_target = a.get("x") is not None and a.get("y") is not None
            want_arrow = bool(a.get("arrow", has_target and a.get("xytext") is not None))
            xycoords = str(a.get("xycoords") or ("axes fraction" if (not has_target and a.get("xytext") is not None) else "data"))
            if xycoords == "axes":
                xycoords = "axes fraction"
            textcoords = str(a.get("textcoords") or ("axes fraction" if a.get("xytext") is not None and not a.get("xytext_data", False) else "data"))
            if textcoords == "axes":
                textcoords = "axes fraction"
            if want_arrow and has_target and isinstance(a.get("xytext"), (list, tuple)) and len(a["xytext"]) == 2:
                acol = str(a.get("arrow_color") or a.get("border_color") or tcol)
                ax.annotate(
                    txt,
                    xy=(float(a["x"]), float(a["y"])),
                    xycoords="data",
                    xytext=(float(a["xytext"][0]), float(a["xytext"][1])),
                    textcoords=textcoords,
                    fontsize=fs, fontweight=fw_a, fontstyle=fst_a, color=tcol,
                    ha=ha_a, va=va_a, bbox=bbox_d,
                    arrowprops={"arrowstyle": "->", "color": acol, "lw": 1.25, "connectionstyle": str(a.get("connectionstyle") or "arc3,rad=0.0")},
                    zorder=8,
                )
            elif isinstance(a.get("xytext"), (list, tuple)) and len(a["xytext"]) == 2:
                tr = ax.transAxes if textcoords == "axes fraction" else ax.transData
                ax.text(
                    float(a["xytext"][0]), float(a["xytext"][1]), txt,
                    transform=tr, fontsize=fs, fontweight=fw_a, fontstyle=fst_a,
                    color=tcol, ha=ha_a, va=va_a, bbox=bbox_d, zorder=8,
                )
            elif has_target:
                tr = ax.transAxes if xycoords == "axes fraction" else ax.transData
                ax.text(
                    float(a["x"]), float(a["y"]), txt,
                    transform=tr, fontsize=fs, fontweight=fw_a, fontstyle=fst_a,
                    color=tcol, ha=ha_a, va=va_a, bbox=bbox_d, zorder=8,
                )

        if auto_anns:
            xspan = max(1e-9, abs(xhi_ax - xlo_ax))
            yspan = max(1e-9, abs(yhi_ax - ylo_ax))
            nodes: List[List[Any]] = []
            for a in auto_anns:
                axv = float(a.get("x", 0.5 * (xlo_ax + xhi_ax)))
                ayv = float(a.get("y", 0.5 * (ylo_ax + yhi_ax)))
                txt = str(a["text"]).strip()
                fx = max(0.02, min(0.95, (axv - xlo_ax) / xspan))
                fy = max(0.02, min(0.95, (ayv - ylo_ax) / yspan))
                bw = min(0.40, max(0.10, len(txt) * 0.013 + 0.04))
                nodes.append([axv, ayv, min(0.96 - bw, fx + 0.04), min(0.93, fy + 0.06), bw, txt])
            bh = 0.065
            for _ in range(25):
                for i in range(len(nodes)):
                    for j in range(i + 1, len(nodes)):
                        xi, yi, wi = nodes[i][2], nodes[i][3], nodes[i][4]
                        xj, yj, wj = nodes[j][2], nodes[j][3], nodes[j][4]
                        ox = min(xi + wi, xj + wj) - max(xi, xj)
                        oy = min(yi + bh, yj + bh) - max(yi, yj)
                        if ox > 0 and oy > 0:
                            push = min(0.04, oy * 0.55 + 0.01)
                            if yi <= yj:
                                nodes[i][3] = max(0.04, nodes[i][3] - push)
                                nodes[j][3] = min(0.94, nodes[j][3] + push)
                            else:
                                nodes[i][3] = min(0.94, nodes[i][3] + push)
                                nodes[j][3] = max(0.04, nodes[j][3] - push)
            for axv, ayv, lx, ly, _bw, txt in nodes:
                ax.annotate(
                    txt, xy=(axv, ayv), xytext=(lx, ly), textcoords="axes fraction",
                    fontsize=8.5, fontweight="bold", color="#0F172A",
                    arrowprops={"arrowstyle": "->", "color": "#475569", "lw": 0.9},
                    zorder=7,
                )

        # Inset zoom magnifier box
        iz = spec.get("inset_zoom")
        if isinstance(iz, dict):
            xr = iz.get("x_range")
            if not (isinstance(xr, list) and len(xr) == 2):
                x0v = iz.get("x_min") if iz.get("x_min") is not None else iz.get("xmin")
                x1v = iz.get("x_max") if iz.get("x_max") is not None else iz.get("xmax")
                xr = [x0v, x1v] if (x0v is not None and x1v is not None) else None
            yr = iz.get("y_range")
            if not (isinstance(yr, list) and len(yr) == 2):
                y0v = iz.get("y_min") if iz.get("y_min") is not None else iz.get("ymin")
                y1v = iz.get("y_max") if iz.get("y_max") is not None else iz.get("ymax")
                yr = [y0v, y1v] if (y0v is not None and y1v is not None) else None
            if isinstance(xr, list) and isinstance(yr, list) and len(xr) == 2 and len(yr) == 2:
                pos_str = str(iz.get("position") or "").strip().lower()
                pos_box = {
                    "bottom_right": [0.55, 0.08, 0.40, 0.38],
                    "lower_right": [0.55, 0.08, 0.40, 0.38],
                    "bottom_left": [0.05, 0.08, 0.40, 0.38],
                    "lower_left": [0.05, 0.08, 0.40, 0.38],
                    "top_left": [0.05, 0.54, 0.40, 0.38],
                    "upper_left": [0.05, 0.54, 0.40, 0.38],
                }.get(pos_str, [0.55, 0.52, 0.40, 0.40])
                box = iz.get("box") if isinstance(iz.get("box"), list) and len(iz["box"]) == 4 else pos_box
                bx, by, bw, bh_box = [float(v) for v in box]
                use_y = (1.0 - by - bh_box) if (isinstance(iz.get("box"), list) and by < 0.35) else by
                axins = ax.inset_axes([max(0.02, min(0.75, bx)), max(0.05, min(0.65, use_y)), max(0.18, min(0.50, bw)), max(0.18, min(0.50, bh_box))])
                axins.set_xlim(float(min(xr)), float(max(xr)))
                axins.set_ylim(float(min(yr)), float(max(yr)))
                for si, s in enumerate(list(spec.get("series") or [])):
                    if isinstance(s, dict):
                        sy_raw = s.get("y") if s.get("y") is not None else s.get("values")
                        if sy_raw:
                            sy = _validate_finite_array(sy_raw, "inset_y")
                            sx = _parse_x_values(s["x"])[0] if s.get("x") is not None else np.arange(len(sy), dtype=float)
                            col = _OKABE_ITO[si % len(_OKABE_ITO)]
                            axins.plot(sx, sy, color=col, linewidth=1.3, marker="o", markersize=2.8)
                axins.set_title(str(iz.get("title") or "Zoom"), fontsize=8.0, fontweight="bold", pad=2)
                axins.tick_params(labelsize=7.0)
                ax.indicate_inset_zoom(axins, edgecolor="#334155", linewidth=0.9)

        # Legend position
        lpos = str(spec.get("legend_position") or "auto").strip().lower()
        handles, labels_leg = ax.get_legend_handles_labels()
        if extra_legend_ax is not None:
            h2, l2 = extra_legend_ax.get_legend_handles_labels()
            handles = list(handles) + list(h2)
            labels_leg = list(labels_leg) + list(l2)
        if handles and lpos != "none":
            lframe = bool(spec.get("legend_frame", True))
            lfs = float(spec.get("legend_fontsize", 8.0))
            lncol = int(spec.get("legend_ncol", 0) or 0)
            kw_leg: Dict[str, Any] = {"frameon": lframe, "fontsize": lfs}
            if lframe:
                kw_leg["facecolor"] = "#FFFFFF"
                kw_leg["edgecolor"] = "#CBD5E1"
                kw_leg["framealpha"] = 0.92
            if lpos == "top":
                eff_ncol = lncol or min(4, len(handles))
                # Shrink ncol if labels are very long so top legend wraps cleanly instead of clipping horizontally
                tot_ch = sum(len(str(lb)) + 5 for lb in labels_leg)
                if not lncol and tot_ch > 90 and len(handles) >= 3:
                    eff_ncol = min(2, len(handles))
                n_leg_rows = max(1, math.ceil(len(handles) / max(1, eff_ncol)))
                ax.legend(handles, labels_leg, loc="lower center", bbox_to_anchor=(0.5, 1.015), ncol=eff_ncol, **kw_leg)
                cur_title = ax.get_title()
                if cur_title:
                    ax.set_title(cur_title, fontsize=10.2 if is_multipanel else 11.5, fontweight="bold", pad=12 + 16 * n_leg_rows, loc=str(spec.get("title_loc") or "center"))
            elif lpos == "bottom":
                ax.legend(handles, labels_leg, loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=lncol or min(4, len(handles)), **kw_leg)
            elif lpos == "right":
                ax.legend(handles, labels_leg, loc="center left", bbox_to_anchor=(1.02, 0.5), ncol=lncol or 1, **kw_leg)
            elif lpos in ("left", "upper_left"):
                ax.legend(handles, labels_leg, loc="upper left", ncol=lncol or 1, **kw_leg)
            elif lpos == "upper_right":
                ax.legend(handles, labels_leg, loc="upper right", ncol=lncol or 1, **kw_leg)
            elif lpos == "lower_left":
                ax.legend(handles, labels_leg, loc="lower left", ncol=lncol or 1, **kw_leg)
            elif lpos == "lower_right":
                ax.legend(handles, labels_leg, loc="lower right", ncol=lncol or 1, **kw_leg)
            else:
                ax.legend(handles, labels_leg, loc="best", ncol=lncol or 1, **kw_leg)

    # Subtitle & Footnote / Caption across ALL chart kinds
    if not is_multipanel:
        subtitle = str(spec.get("subtitle") or "").strip()
        if subtitle:
            is_top_leg = str(spec.get("legend_position") or "").strip().lower() == "top"
            fig.suptitle(str(spec.get("title") or ""), fontsize=12.5, fontweight="bold", y=0.995 if is_top_leg else 0.99)
            ax.set_title(subtitle, fontsize=9.2, color="#475569", fontweight="normal", pad=20 if is_top_leg else 8)
        footnote = str(spec.get("footnote") or spec.get("caption") or "").strip()
        if footnote:
            fig.subplots_adjust(bottom=0.13)
            fig.text(0.02, 0.008, footnote, fontsize=8.0, style="italic", color="#475569", ha="left", va="bottom")


def _render_schematic(ax: Any, spec: Dict[str, Any]) -> None:
    """Render a declarative publication architecture / workflow / genomic-track schematic onto `ax`."""
    vw = float(spec.get("view_width") or spec.get("width") or 900.0)
    vh = float(spec.get("view_height") or spec.get("height") or 620.0)
    ax.set_xlim(0.0, vw)
    ax.set_ylim(vh, 0.0)
    ax.axis("off")
    bg = str(spec.get("bg") or "#FFFFFF")
    ax.set_facecolor(bg)
    # Match SVG viewBox proportional font scaling so Matplotlib text matches hey-ho's exact box fit
    fig_w_pt = float(ax.figure.get_figwidth()) * 72.0 if ax.figure is not None else 648.0
    pt_scale = max(0.54, min(0.84, (fig_w_pt / max(200.0, vw)) * 0.80))

    # 1. Background zones / containers
    for z in list(spec.get("zones") or []):
        zx, zy, zw, zh = float(z["x"]), float(z["y"]), float(z["w"]), float(z["h"])
        rx = float(z.get("rx", 6.0))
        ls = "--" if z.get("dashed", False) else "-"
        rect = mpatches.FancyBboxPatch(
            (zx, zy), zw, zh,
            boxstyle=f"round,pad=0,rounding_size={rx}",
            facecolor=str(z.get("fill") or "#F4F8FB"),
            edgecolor=str(z.get("border") or "#94A3B8"),
            linewidth=float(z.get("border_width", 1.1)),
            linestyle=ls,
            zorder=1,
        )
        ax.add_patch(rect)
        ztitle = str(z.get("title") or "").strip()
        if ztitle:
            if z.get("header_bar", False):
                hb_h = float(z.get("header_h", 24.0))
                hb = mpatches.FancyBboxPatch(
                    (zx, zy), zw, hb_h,
                    boxstyle=f"round,pad=0,rounding_size={min(rx, 4.0)}",
                    facecolor=str(z.get("header_fill") or "#0B3C5D"),
                    edgecolor="none",
                    zorder=2,
                )
                ax.add_patch(hb)
                ax.text(
                    zx + 10.0, zy + hb_h * 0.5, ztitle,
                    fontsize=float(z.get("title_size", 9.0)) * pt_scale, fontweight="bold",
                    color=str(z.get("title_color") or "#FFFFFF"),
                    ha="left", va="center", zorder=3,
                )
            else:
                ax.text(
                    zx + 10.0, zy + 14.0, ztitle,
                    fontsize=float(z.get("title_size", 9.0)) * pt_scale, fontweight="bold",
                    color=str(z.get("title_color") or "#0B3C5D"),
                    ha="left", va="center", zorder=3,
                )

    # 2. Dividers (horizontal or vertical dashed rules with optional centered label pill)
    for d in list(spec.get("dividers") or []):
        x1, y1, x2, y2 = float(d["x1"]), float(d["y1"]), float(d["x2"]), float(d["y2"])
        col = str(d.get("color") or "#94A3B8")
        ls = "--" if d.get("dashed", True) else "-"
        ax.plot([x1, x2], [y1, y2], color=col, linestyle=ls, linewidth=float(d.get("width", 1.4)), zorder=3)
        dlbl = str(d.get("label") or "").strip()
        if dlbl:
            mx = float(d.get("label_x", 0.5 * (x1 + x2)))
            my = float(d.get("label_y", 0.5 * (y1 + y2)))
            ax.text(
                mx, my, dlbl,
                fontsize=float(d.get("fontsize", 8.0)) * pt_scale, fontweight="bold",
                color=str(d.get("label_color") or col), ha="center", va="center",
                bbox={"boxstyle": "round,pad=0.22", "facecolor": str(d.get("label_bg") or "#FFFFFF"), "edgecolor": "none"},
                zorder=5,
            )

    # 3. Genomic / reference tracks
    for tr in list(spec.get("tracks") or []):
        x1, y1, x2, y2 = float(tr["x1"]), float(tr["y1"]), float(tr["x2"]), float(tr["y2"])
        col = str(tr.get("color") or "#475569")
        ls = "--" if tr.get("dashed", False) else "-"
        ax.plot([x1, x2], [y1, y2], color=col, linestyle=ls, linewidth=float(tr.get("width", 2.4)), zorder=3)
        if tr.get("ticks"):
            for tx in tr["ticks"]:
                ax.plot([float(tx), float(tx)], [y1 - 5.0, y1 + 5.0], color=col, linewidth=1.3, zorder=4)

    # 4. Simple bars / genomic intervals
    for b in list(spec.get("bars") or []):
        bx, by, bw, bh = float(b["x"]), float(b["y"]), float(b["w"]), float(b["h"])
        rx = float(b.get("rx", 2.5))
        ls = "--" if b.get("dashed", False) else "-"
        rect = mpatches.FancyBboxPatch(
            (bx, by), bw, bh,
            boxstyle=f"round,pad=0,rounding_size={rx}",
            facecolor=str(b.get("fill") or "#EBF3FA"),
            edgecolor=str(b.get("border") or "#0B3C5D"),
            linewidth=float(b.get("border_width", 1.3)),
            linestyle=ls,
            zorder=4,
        )
        ax.add_patch(rect)
        blbl = str(b.get("label") or "").strip()
        if blbl:
            ax.text(
                bx + bw * 0.5, by + bh * 0.5, blbl,
                fontsize=float(b.get("fontsize", 8.0)) * pt_scale,
                fontweight="bold" if b.get("bold", False) else "normal",
                color=str(b.get("text_color") or "#0F172A"),
                ha="center", va="center", zorder=5,
            )

    # 5. Structured node boxes (optional top accent strip or full header banner + multiline body + badge)
    for box in list(spec.get("boxes") or []):
        bx, by, bw, bh = float(box["x"]), float(box["y"]), float(box["w"]), float(box["h"])
        rx = float(box.get("rx", 4.5))
        ls = "--" if box.get("dashed", False) else "-"
        bcol = str(box.get("border") or "#0B3C5D")
        fcol = str(box.get("fill") or "#FFFFFF")
        rect = mpatches.FancyBboxPatch(
            (bx, by), bw, bh,
            boxstyle=f"round,pad=0,rounding_size={rx}",
            facecolor=fcol, edgecolor=bcol,
            linewidth=float(box.get("border_width", 1.3)), linestyle=ls, zorder=4,
        )
        ax.add_patch(rect)
        # Optional colored top accent bar
        top_bar = box.get("top_bar")
        content_top = by
        if top_bar:
            tb_h = float(box.get("top_bar_h", 4.5))
            ax.add_patch(mpatches.Rectangle((bx + 0.6, by + 0.6), bw - 1.2, tb_h, facecolor=str(top_bar), edgecolor="none", zorder=5))
            content_top = by + tb_h
        header = str(box.get("header") or "").strip()
        if header:
            hh = float(box.get("header_h", 22.0))
            ax.add_patch(mpatches.Rectangle((bx + 0.5, by + 0.5), bw - 1.0, hh, facecolor=str(box.get("header_fill") or "#0B3C5D"), edgecolor="none", zorder=5))
            ax.text(
                bx + bw * 0.5, by + hh * 0.5 + 0.5, header,
                fontsize=float(box.get("title_size", 8.5)) * pt_scale, fontweight="bold",
                color=str(box.get("header_color") or "#FFFFFF"),
                ha="center", va="center", zorder=6,
            )
            content_top = by + hh
        # Optional pill badge in top-right
        badge = str(box.get("badge") or "").strip()
        if badge:
            bg_w = max(48.0, len(badge) * 5.2 + 10.0)
            ax.add_patch(mpatches.FancyBboxPatch(
                (bx + bw - bg_w - 8.0, by + 7.0), bg_w, 16.0,
                boxstyle="round,pad=0,rounding_size=3",
                facecolor=str(box.get("badge_fill") or "#0B3C5D"), edgecolor="none", zorder=6,
            ))
            ax.text(
                bx + bw - bg_w * 0.5 - 8.0, by + 15.0, badge,
                fontsize=7.2 * pt_scale, fontweight="bold", color="#FFFFFF", ha="center", va="center", zorder=7,
            )
        title_b = str(box.get("title") or "").strip()
        lines_b = [str(ln) for ln in (box.get("lines") or [])]
        align_b = str(box.get("align") or "center")
        tx = bx + (bw * 0.5 if align_b == "center" else (10.0 if align_b == "left" else bw - 10.0))
        tcol_b = str(box.get("title_color") or box.get("text_color") or "#0B3C5D")
        bcol_t = str(box.get("body_color") or box.get("text_color") or "#1E293B")
        tsize = float(box.get("title_size", 8.6)) * pt_scale
        bsize = float(box.get("body_size", 7.4)) * pt_scale
        avail_h = (by + bh) - content_top
        if title_b and lines_b:
            body_txt = "\n".join(lines_b)
            ax.text(tx, content_top + avail_h * 0.28, title_b, fontsize=tsize, fontweight="bold", color=tcol_b, ha=align_b, va="center", zorder=6)
            ax.text(tx, content_top + avail_h * 0.68, body_txt, fontsize=bsize, color=bcol_t, ha=align_b, va="center", linespacing=1.28, zorder=6)
        elif title_b:
            ax.text(tx, content_top + avail_h * 0.5, title_b, fontsize=tsize, fontweight="bold", color=tcol_b, ha=align_b, va="center", linespacing=1.25, zorder=6)
        elif lines_b:
            ax.text(tx, content_top + avail_h * 0.5, "\n".join(lines_b), fontsize=bsize, color=bcol_t, ha=align_b, va="center", linespacing=1.28, zorder=6)

    # 6. Orthogonal / polyline arrows
    for ar in list(spec.get("arrows") or []):
        pts = list(ar.get("points") or [])
        if len(pts) < 2:
            continue
        col = str(ar.get("color") or "#0B3C5D")
        lw = float(ar.get("width", 1.6))
        ls = "--" if ar.get("dashed", False) else "-"
        if len(pts) > 2:
            xs = [float(p[0]) for p in pts[:-1]]
            ys = [float(p[1]) for p in pts[:-1]]
            ax.plot(xs, ys, color=col, linewidth=lw, linestyle=ls, solid_joinstyle="miter", zorder=6)
        p_prev, p_end = pts[-2], pts[-1]
        if ar.get("head", True):
            ax.annotate(
                "",
                xy=(float(p_end[0]), float(p_end[1])),
                xytext=(float(p_prev[0]), float(p_prev[1])),
                arrowprops={"arrowstyle": "-|>", "color": col, "lw": lw, "linestyle": ls, "mutation_scale": 10},
                zorder=7,
            )
        else:
            ax.plot([float(p_prev[0]), float(p_end[0])], [float(p_prev[1]), float(p_end[1])], color=col, linewidth=lw, linestyle=ls, zorder=6)
        albl = str(ar.get("label") or "").strip()
        if albl:
            lx = float(ar.get("label_x", 0.5 * (float(pts[0][0]) + float(pts[-1][0]))))
            ly = float(ar.get("label_y", 0.5 * (float(pts[0][1]) + float(pts[-1][1]))))
            ax.text(
                lx, ly, albl,
                fontsize=float(ar.get("fontsize", 7.6)) * pt_scale, fontweight="bold",
                color=str(ar.get("label_color") or col), ha="center", va="center",
                bbox={"boxstyle": "round,pad=0.22", "facecolor": str(ar.get("label_bg") or "#FFFFFF"), "edgecolor": str(ar.get("label_border") or col), "linewidth": 0.9},
                zorder=8,
            )

    # 7. Mini embedded comparison table
    mt = spec.get("mini_table")
    if isinstance(mt, dict):
        tx, ty, tw, th = float(mt["x"]), float(mt["y"]), float(mt["w"]), float(mt["h"])
        ax.add_patch(mpatches.FancyBboxPatch((tx, ty), tw, th, boxstyle="round,pad=0,rounding_size=3", facecolor="#FFFFFF", edgecolor=str(mt.get("border") or "#94A3B8"), linewidth=0.9, zorder=5))
        headers = list(mt.get("headers") or [])
        rows = list(mt.get("rows") or [])
        n_cols = max(1, len(headers))
        cw_fracs = list(mt.get("col_widths") or [1.0 / n_cols] * n_cols)
        cw_sum = sum(cw_fracs) or 1.0
        col_xs = [tx]
        for f in cw_fracs:
            col_xs.append(col_xs[-1] + tw * (f / cw_sum))
        top_y = ty
        if mt.get("title"):
            ax.text(tx + tw * 0.5, ty + 11.0, str(mt["title"]), fontsize=8.4 * pt_scale, fontweight="bold", color="#0B3C5D", ha="center", va="center", zorder=6)
            top_y += 20.0
        n_rows_tot = len(rows) + (1 if headers else 0)
        rh = ((ty + th) - top_y) / max(1, n_rows_tot)
        if headers:
            ax.add_patch(mpatches.Rectangle((tx + 0.5, top_y), tw - 1.0, rh, facecolor=str(mt.get("header_fill") or "#EBF3FA"), edgecolor="none", zorder=5))
            for ci, htxt in enumerate(headers):
                ax.text(col_xs[ci] + 4.0, top_y + rh * 0.5, str(htxt), fontsize=7.6 * pt_scale, fontweight="bold", color="#0B3C5D", ha="left", va="center", zorder=6)
            top_y += rh
        for ri, row in enumerate(rows):
            ry = top_y + ri * rh
            if ri > 0:
                ax.plot([tx + 2.0, tx + tw - 2.0], [ry, ry], color="#E2E8F0", linewidth=0.6, zorder=5)
            for ci, cell in enumerate(row[:n_cols]):
                is_last = ri == len(rows) - 1
                ax.text(
                    col_xs[ci] + 4.0, ry + rh * 0.5, str(cell),
                    fontsize=7.3 * pt_scale, fontweight="bold" if (ci == 0 or is_last) else "normal",
                    color="#157A75" if is_last else "#1E293B", ha="left", va="center", zorder=6,
                )

    # 8. Standalone text labels
    for tx_item in list(spec.get("texts") or []):
        ax.text(
            float(tx_item["x"]), float(tx_item["y"]), str(tx_item.get("text") or ""),
            fontsize=float(tx_item.get("size", 8.5)) * pt_scale,
            fontweight="bold" if tx_item.get("bold", False) else "normal",
            fontstyle="italic" if tx_item.get("italic", False) else "normal",
            color=str(tx_item.get("color") or "#0F172A"),
            ha=str(tx_item.get("align") or "center"),
            va=str(tx_item.get("va") or "center"),
            zorder=7,
        )


def _render_panel_into_ax(
    fig: Any,
    ax: Any,
    spec: Dict[str, Any],
    kind: str,
    *,
    is_multipanel: bool = False,
    parent_palette: Optional[str] = None,
) -> None:
    """Render any publication 2D chart, forest, heatmap, range_bar, kpi_cards, or schematic into `ax`."""
    if kind == "schematic":
        _render_schematic(ax, spec)
        return

    pal = _resolve_palette(spec, parent_palette)

    if kind == "kpi_cards":
        ax.axis("off")
        ax.set_xlim(0.0, 1.0)
        ax.set_ylim(0.0, 1.0)
        hdr = str(spec.get("header_text") or spec.get("title") or "").strip()
        hbg = str(spec.get("header_bg") or "#0B3C5D")
        top_y = 0.98
        cards = list(spec.get("cards") or [])
        n_c = max(1, len(cards))
        if hdr:
            ax.add_patch(mpatches.FancyBboxPatch((0.0, 0.78), 1.0, 0.20, boxstyle="round,pad=0,rounding_size=0.02", facecolor=hbg, edgecolor="none"))
            hdr_fs = 6.0 if (len(hdr) > 48 and n_c >= 5) else (7.1 if len(hdr) > 48 else 8.2)
            ax.text(0.015, 0.88, hdr, fontsize=hdr_fs, fontweight="bold", color="#FFFFFF", ha="left", va="center", clip_on=True)
            top_y = 0.72
        gap = 0.018
        cw = (1.0 - gap * (n_c - 1)) / n_c
        card_y = 0.18 if spec.get("footer_text") else 0.06
        card_h = top_y - card_y
        val_fs = 9.4 if n_c >= 5 else 10.4
        lbl_fs = 6.7 if n_c >= 5 else 7.4
        sub_fs = 5.8 if n_c >= 5 else 6.4
        for ci, card in enumerate(cards):
            cx = ci * (cw + gap)
            acc = str(card.get("accent") or pal[ci % len(pal)])
            ax.add_patch(mpatches.FancyBboxPatch((cx, card_y), cw, card_h, boxstyle="round,pad=0,rounding_size=0.02", facecolor="#F8FAFC", edgecolor=acc, linewidth=1.2))
            ax.text(cx + cw * 0.5, card_y + card_h * 0.67, str(card.get("value") or ""), fontsize=val_fs, fontweight="bold", color=str(card.get("value_color") or acc), ha="center", va="center")
            ax.text(cx + cw * 0.5, card_y + card_h * 0.37, str(card.get("label") or ""), fontsize=lbl_fs, fontweight="bold", color="#1E293B", ha="center", va="center")
            if card.get("sublabel"):
                ax.text(cx + cw * 0.5, card_y + card_h * 0.15, str(card["sublabel"]), fontsize=sub_fs, color="#64748B", ha="center", va="center")
        if spec.get("footer_text"):
            ax.text(0.5, 0.05, str(spec["footer_text"]), fontsize=6.7, color="#475569", ha="center", va="center")
        return

    if kind in ("heatmap", "annotated_heatmap"):
        mat = np.asarray(spec.get("matrix") or spec.get("values") or [[0.0]], dtype=float)
        cmap_name = str(spec.get("colormap") or "viridis")
        vmin = float(spec["vmin"]) if spec.get("vmin") is not None else float(np.nanmin(mat))
        vmax = float(spec["vmax"]) if spec.get("vmax") is not None else float(np.nanmax(mat))
        im = ax.imshow(mat, cmap=cmap_name, vmin=vmin, vmax=vmax, aspect=str(spec.get("aspect") or "auto"), interpolation="nearest")
        title = str(spec.get("title") or "").strip()
        if title:
            ax.set_title(title, fontsize=10.5 if is_multipanel else 11.5, fontweight="bold", pad=8)
        if spec.get("x_label"):
            ax.set_xlabel(str(spec["x_label"]), fontsize=9.2)
        if spec.get("y_label"):
            ax.set_ylabel(str(spec["y_label"]), fontsize=9.2)
        row_labels = list(spec.get("row_labels") or [])
        col_labels = list(spec.get("col_labels") or [])
        if row_labels and len(row_labels) == mat.shape[0]:
            ax.set_yticks(np.arange(mat.shape[0]))
            ax.set_yticklabels(row_labels, fontsize=float(spec.get("y_tick_fontsize", 8.0)))
        if col_labels and len(col_labels) == mat.shape[1]:
            ax.set_xticks(np.arange(mat.shape[1]))
            ax.set_xticklabels(col_labels, fontsize=float(spec.get("x_tick_fontsize", 8.0)))
        if bool(spec.get("annotate", mat.size <= 120)):
            fmt = str(spec.get("fmt") or ".3f")
            mid = 0.5 * (vmin + vmax)
            for ri in range(mat.shape[0]):
                for ci in range(mat.shape[1]):
                    v = float(mat[ri, ci])
                    if math.isfinite(v):
                        txt_c = "#FFFFFF" if v >= mid else "#0F172A"
                        ax.text(ci, ri, format(v, fmt), ha="center", va="center", fontsize=7.5, fontweight="bold", color=txt_c)
        # Optional horizontal block separator bands across heatmap
        for sep_y in list(spec.get("row_separators") or []):
            ax.axhline(float(sep_y), color="#FFFFFF", linewidth=2.6, zorder=4)
        # Optional coloured left-edge row-group accent strips outside the heatmap frame
        row_groups = list(spec.get("row_groups") or [])
        if row_groups:
            from matplotlib.transforms import blended_transform_factory
            g_trans = blended_transform_factory(ax.transAxes, ax.transData)
            for rg in row_groups:
                g_start = float(rg.get("start", 0)) - 0.45
                g_end = float(rg.get("end", g_start)) + 0.45
                g_col = str(rg.get("color") or "#0B3C5D")
                ax.plot([-0.024, -0.024], [g_start, g_end], color=g_col, linewidth=4.2, solid_capstyle="butt", transform=g_trans, clip_on=False, zorder=6)
            ax.tick_params(axis="y", pad=9)
        if bool(spec.get("colorbar", True)):
            cb = fig.colorbar(im, ax=ax, shrink=0.86, pad=0.03)
            if spec.get("colorbar_label"):
                cb.set_label(str(spec["colorbar_label"]), fontsize=8.5)
            cb.ax.tick_params(labelsize=7.5)
        apply_universal_plot_layers(fig, ax, spec, is_cartesian=True, is_multipanel=is_multipanel)
        return

    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    is_horiz = kind in ("horizontal_bar", "hbar", "range_bar", "forest")
    if spec.get("show_grid", True):
        ax.grid(True, axis="x" if is_horiz else "y", linestyle="--", alpha=0.35, color="#CBD5E1")
    title = str(spec.get("title") or "").strip()
    if title and (is_multipanel or not spec.get("subtitle")):
        is_top_leg = str(spec.get("legend_position") or "").strip().lower() == "top"
        ax.set_title(title, fontsize=10.2 if is_multipanel else 11.5, fontweight="bold", pad=28 if is_top_leg else 8, loc=str(spec.get("title_loc") or "center"))
    if spec.get("x_label"):
        ax.set_xlabel(str(spec["x_label"]), fontsize=9.2, fontweight="bold")
    if spec.get("y_label"):
        ax.set_ylabel(str(spec["y_label"]), fontsize=9.2, fontweight="bold")
    ax.tick_params(labelsize=8.2)

    is_dt_x = False
    extra_leg_ax: Optional[Any] = None
    top_hatches = [str(h) for h in (spec.get("hatches") or [])]
    top_hatch = str(spec.get("hatch") or "")
    top_ls = str(spec.get("linestyle") or "solid")
    top_mk = str(spec.get("marker") or "")

    if kind in ("horizontal_bar", "hbar"):
        cats = [str(c) for c in (spec.get("categories") or [])]
        series_raw = list(spec.get("series") or [])
        if not series_raw and spec.get("values") is not None:
            series_raw = [{
                "name": "Value",
                "values": spec["values"],
                "colors": spec.get("colors"),
                "color": spec.get("color"),
                "value_labels": spec.get("value_labels"),
                "value_label_color": spec.get("value_label_color"),
            }]
        n_s = max(1, len(series_raw))
        n_c = max(len(cats), max((len(s.get("values") or s.get("y") or []) for s in series_raw), default=1))
        if not cats:
            cats = [f"Item {i + 1}" for i in range(n_c)]
        y_idx = np.arange(n_c, dtype=float)
        bar_h = float(spec.get("bar_width", 0.74)) / n_s
        is_log_x = str(spec.get("x_scale") or "").lower() in ("log", "log10")
        # Parse optional overlay_markers (e.g. AU-ROC diamonds over PR-AUC horizontal bars)
        om_raw = spec.get("overlay_markers")
        overlay_marker_sets: List[Dict[str, Any]] = []
        if isinstance(om_raw, dict):
            overlay_marker_sets = [om_raw]
        elif isinstance(om_raw, list):
            overlay_marker_sets = [m for m in om_raw if isinstance(m, dict)]

        for si, s in enumerate(series_raw):
            vals = _validate_finite_array(s.get("values") if s.get("values") is not None else (s.get("y") or []), "values")
            per_bar_cols = s.get("colors") if isinstance(s.get("colors"), list) else None
            base_col = str(s.get("color") or pal[si % len(pal)])
            cols = [str(per_bar_cols[bi]) if (per_bar_cols and bi < len(per_bar_cols)) else base_col for bi in range(len(vals))]
            offs = y_idx + (si - (n_s - 1) * 0.5) * bar_h
            lbl = str(s.get("name") or f"Series {si + 1}") if (n_s > 1 or s.get("name") not in (None, "", "Value")) else None
            ax.barh(offs, vals, height=bar_h * 0.90, color=cols, edgecolor=str(s.get("edge_color") or "#1E293B"), linewidth=0.5, label=lbl, zorder=3)
            vlbls = s.get("value_labels")
            if isinstance(vlbls, list):
                xlim_s = spec.get("xlim")
                xspan_est = abs(float(xlim_s[1]) - float(xlim_s[0])) if (isinstance(xlim_s, list) and len(xlim_s) == 2) else max(1e-6, float(np.max(np.abs(vals))))
                has_refs = bool(spec.get("reference_lines"))
                v_bbox = {"boxstyle": "round,pad=0.14", "facecolor": "#FFFFFF", "edgecolor": "none", "alpha": 0.86} if has_refs else None
                for bi, (yv_b, xv_b) in enumerate(zip(offs, vals)):
                    if bi >= len(vlbls) or not str(vlbls[bi]):
                        continue
                    vtxt = str(vlbls[bi])
                    tcol_v = str(s.get("value_label_color") or cols[bi])
                    eff_x = float(xv_b)
                    extra_pad = 0.015 * xspan_est
                    if si == 0 and overlay_marker_sets:
                        for om in overlay_marker_sets:
                            mvals = om.get("values") or []
                            if bi < len(mvals) and mvals[bi] is not None and math.isfinite(float(mvals[bi])):
                                if float(mvals[bi]) > eff_x:
                                    eff_x = float(mvals[bi])
                                    extra_pad = 0.032 * xspan_est
                    if is_log_x:
                        tx_pos = max(eff_x, 1e-6) * 1.15
                        ha_v = "left"
                    elif xv_b >= 0:
                        tx_pos = eff_x + extra_pad
                        ha_v = "left"
                    else:
                        tx_pos = xv_b - 0.015 * xspan_est
                        ha_v = "right"
                    ax.text(tx_pos, yv_b, vtxt, ha=ha_v, va="center", fontsize=7.6, fontweight="bold", color=tcol_v, bbox=v_bbox, zorder=6)
        for om in overlay_marker_sets:
            mvals = _validate_finite_array(om.get("values") or [], "overlay_markers.values")
            mcol = str(om.get("color") or "#0F172A")
            mk = _normalize_marker(str(om.get("marker") or "D")) or "D"
            msz = float(om.get("size", 5.5)) ** 2
            mlbl = str(om.get("name") or "").strip() or None
            ax.scatter(mvals[: len(y_idx)], y_idx[: len(mvals)], marker=mk, s=msz, color=mcol, edgecolors="#FFFFFF", linewidths=0.7, label=mlbl, zorder=5)
        ax.set_yticks(y_idx)
        ax.set_yticklabels(cats, fontsize=float(spec.get("y_tick_fontsize", 8.2)))
        if spec.get("invert_y", True):
            ax.invert_yaxis()
    elif kind == "range_bar":
        rows = list(spec.get("rows") or [])
        cats = [str(r.get("label") or f"Row {i + 1}") for i, r in enumerate(rows)]
        y_idx = np.arange(len(rows), dtype=float)
        for ri, r in enumerate(rows):
            lo, hi = float(r.get("low", 0.0)), float(r.get("high", 1.0))
            col = str(r.get("color") or pal[ri % len(pal)])
            ax.barh([ri], [max(0.01, hi - lo)], left=[lo], height=0.54, color=col, edgecolor="#1E293B", linewidth=0.8, zorder=3)
            if r.get("mid") is not None:
                mv = float(r["mid"])
                ax.plot([mv, mv], [ri - 0.24, ri + 0.24], color="#FFFFFF", linewidth=2.2, zorder=4)
            txt = str(r.get("text") or "").strip()
            if txt:
                ax.text(hi + 0.22, ri, txt, ha="left", va="center", fontsize=7.8, fontweight="bold", color=str(r.get("text_color") or col), zorder=5)
        ax.set_yticks(y_idx)
        ax.set_yticklabels(cats, fontsize=float(spec.get("y_tick_fontsize", 8.2)))
        if spec.get("invert_y", True):
            ax.invert_yaxis()
    elif kind == "forest":
        series_f = list(spec.get("series") or [])
        rows_f = list(spec.get("rows") or spec.get("forest_rows") or [])
        if series_f:
            cats = [str(c) for c in (spec.get("categories") or [])]
            n_r = len(cats)
            y_idx = np.arange(n_r, dtype=float)
            n_s = len(series_f)
            step = 0.56 / max(1, n_s)
            default_mks = ["o", "s", "D", "^"]
            for si, s in enumerate(series_f):
                ests = _validate_finite_array(s.get("estimates") or s.get("values") or [], "estimates")
                clos = _validate_finite_array(s.get("ci_low") or ests, "ci_low")
                chis = _validate_finite_array(s.get("ci_high") or ests, "ci_high")
                col = str(s.get("color") or pal[si % len(pal)])
                mk = _normalize_marker(str(s.get("marker") or default_mks[si % len(default_mks)]))
                offs = y_idx + (si - (n_s - 1) * 0.5) * step
                ax.errorbar(
                    ests, offs,
                    xerr=[np.maximum(0.0, ests - clos), np.maximum(0.0, chis - ests)],
                    fmt=mk or "o", color=col, ecolor=col, elinewidth=1.7, capsize=3.5, markersize=5.2,
                    label=str(s.get("name") or f"Series {si + 1}"), zorder=4,
                )
            ax.set_yticks(y_idx)
            ax.set_yticklabels([] if spec.get("hide_y_labels") else cats, fontsize=8.2)
        else:
            cats = [str(r.get("label") or f"Row {i + 1}") for i, r in enumerate(rows_f)]
            y_idx = np.arange(len(rows_f), dtype=float)
            for ri, r in enumerate(rows_f):
                est = float(r.get("estimate", 0.0))
                lo = float(r.get("ci_low", est))
                hi = float(r.get("ci_high", est))
                col = str(r.get("color") or pal[0])
                mk = _normalize_marker(str(r.get("marker") or "o"))
                ax.errorbar(
                    [est], [ri], xerr=[[max(0.0, est - lo)], [max(0.0, hi - est)]],
                    fmt=mk or "o", color=col, ecolor=col, elinewidth=1.8, capsize=3.8, markersize=5.6, zorder=4,
                )
                tlbl = str(r.get("text_label") or "").strip()
                if tlbl:
                    ax.text(est, ri - 0.32, tlbl, ha="center", va="bottom", fontsize=7.6, fontweight="bold", color=str(r.get("text_color") or col), zorder=6)
            ax.set_yticks(y_idx)
            ax.set_yticklabels([] if spec.get("hide_y_labels") else cats, fontsize=8.2)
        if spec.get("null_value") is not None:
            ax.axvline(float(spec["null_value"]), color="#64748B", linestyle="--", linewidth=1.0, zorder=2)
        if spec.get("invert_y", True):
            ax.invert_yaxis()
    elif kind in ("bar", "grouped_bar", "stacked_bar"):
        cats = [str(c) for c in (spec.get("categories") or [])]
        series_raw = list(spec.get("series") or [])
        if not series_raw and spec.get("values") is not None:
            series_raw = [{
                "name": "Value",
                "values": spec["values"],
                "colors": spec.get("colors"),
                "color": spec.get("color"),
                "value_labels": spec.get("value_labels"),
                "yerr_low": spec.get("yerr_low"),
                "yerr_high": spec.get("yerr_high"),
                "y_err": spec.get("error_bars"),
            }]
        n_s = max(1, len(series_raw))
        n_c = max(len(cats), max((len(s.get("values") or s.get("y") or []) for s in series_raw), default=1))
        if not cats:
            cats = [f"Item {i + 1}" for i in range(n_c)]
        x_idx = np.arange(n_c, dtype=float)
        width = float(spec.get("bar_width", 0.78)) / (1 if kind == "stacked_bar" else n_s)
        bottoms = np.zeros(n_c, dtype=float)
        is_log_y = str(spec.get("y_scale") or "").lower() in ("log", "log10")
        for si, s in enumerate(series_raw):
            vals = _validate_finite_array(s.get("values") if s.get("values") is not None else (s.get("y") or []), "values")
            per_bar_cols = s.get("colors") if isinstance(s.get("colors"), list) else None
            base_col = str(s.get("color") or pal[si % len(pal)])
            cols = [str(per_bar_cols[bi]) if (per_bar_cols and bi < len(per_bar_cols)) else base_col for bi in range(len(vals))]
            offs = x_idx if kind == "stacked_bar" else (x_idx + (si - (n_s - 1) * 0.5) * width)
            lbl = str(s.get("name") or f"Series {si + 1}") if (n_s > 1 or s.get("name") not in (None, "", "Value")) else None
            ht = str(s.get("hatch") or top_hatch)
            s_hatches = s.get("hatches") if isinstance(s.get("hatches"), list) else top_hatches
            def_ew = 0.0 if n_c > 30 else 0.55
            bars = ax.bar(
                offs, vals, width=width * (0.98 if n_c > 30 else 0.92),
                bottom=bottoms if kind == "stacked_bar" else None,
                color=cols, edgecolor="none" if (n_c > 30 and not s.get("edge_color")) else str(s.get("edge_color") or "#1E293B"), linewidth=float(s.get("edge_width", def_ew)),
                label=lbl, zorder=3,
            )
            for bi, bar in enumerate(bars):
                bh = str(s_hatches[bi]) if (n_s == 1 and bi < len(s_hatches) and s_hatches[bi]) else ht
                if bh:
                    bar.set_hatch(bh)
            ylo = s.get("yerr_low")
            yhi = s.get("yerr_high")
            ysym = s.get("y_err") if isinstance(s.get("y_err"), list) else (s.get("yerr") if isinstance(s.get("yerr"), list) else None)
            err_top = np.zeros(len(vals), dtype=float)
            if ylo is not None and yhi is not None:
                ax.errorbar(offs, vals, yerr=[ylo, yhi], fmt="none", ecolor="#0F172A", elinewidth=1.4, capsize=3.8, zorder=5)
                err_top = np.asarray(yhi, dtype=float)
            elif ysym is not None and len(ysym) == len(vals):
                ax.errorbar(offs, vals, yerr=ysym, fmt="none", ecolor="#0F172A", elinewidth=1.4, capsize=3.8, zorder=5)
                err_top = np.asarray(ysym, dtype=float)
            vlbls = s.get("value_labels")
            if isinstance(vlbls, list):
                ymax_est = max(1e-6, float(np.max(vals + err_top)))
                v_fs = 6.6 if (n_s >= 2 and n_c >= 3) else 7.4
                has_refs = bool(spec.get("reference_lines"))
                v_bbox = {"boxstyle": "round,pad=0.14", "facecolor": "#FFFFFF", "edgecolor": "none", "alpha": 0.86} if has_refs else None
                for bi, (xv_b, yv_b) in enumerate(zip(offs, vals)):
                    if bi >= len(vlbls) or not str(vlbls[bi]):
                        continue
                    tcol_v = str(s.get("value_label_color") or cols[bi])
                    ty_pos = (max(yv_b, 1e-6) * 1.15) if is_log_y else (yv_b + err_top[bi] + 0.025 * ymax_est)
                    ax.text(xv_b, ty_pos, str(vlbls[bi]), ha="center", va="bottom", fontsize=v_fs, fontweight="bold", color=tcol_v, bbox=v_bbox, zorder=6)
            if kind == "stacked_bar":
                bottoms = bottoms + vals
        if not spec.get("x_ticks") and len(cats) <= 30:
            ax.set_xticks(x_idx)
            rot = float(spec.get("x_tick_rotation", 0.0))
            ax.set_xticklabels(cats, rotation=rot, ha="right" if rot >= 20.0 else "center", fontsize=float(spec.get("x_tick_fontsize", 8.0)))
    elif kind in ("violin", "box", "box_jitter", "raincloud"):
        groups = list(spec.get("groups") or [])
        data = [_validate_finite_array(g.get("values") or [], "group_values") for g in groups]
        labels_g = [str(g.get("label") or g.get("name") or f"G{i + 1}") for i, g in enumerate(groups)]
        pos = np.arange(len(data), dtype=float)
        if kind in ("violin", "raincloud"):
            parts = ax.violinplot(data, positions=pos, showmeans=False, showmedians=True)
            for bi, body in enumerate(parts["bodies"]):
                body.set_facecolor(pal[bi % len(pal)])
                body.set_alpha(0.55)
        if kind in ("box", "box_jitter", "raincloud"):
            ax.boxplot(data, positions=pos, widths=0.22, patch_artist=True)
        ax.set_xticks(pos)
        ax.set_xticklabels(labels_g)
    elif kind in ("histogram", "hist"):
        vals = _validate_finite_array(spec.get("values") or spec.get("x") or [], "values")
        bins = max(3, min(100, int(spec.get("bins", 15))))
        ax.hist(vals, bins=bins, color=pal[0], alpha=0.82, edgecolor="#FFFFFF", hatch=top_hatch or None)
    else:
        series_raw = list(spec.get("series") or [])
        if not series_raw and spec.get("y") is not None:
            series_raw = [{"name": "Series 1", "x": spec.get("x"), "y": spec["y"]}]
        has_right = any(str(s.get("y_axis") or "left").lower() == "right" for s in series_raw)
        ax_r = ax.twinx() if has_right else None
        if ax_r is not None:
            ax_r.spines["top"].set_visible(False)
            extra_leg_ax = ax_r
            if spec.get("right_y_label"):
                ax_r.set_ylabel(str(spec["right_y_label"]), fontsize=9.2, fontweight="bold", color=str(spec.get("right_y_color") or "#B82925"))
            if str(spec.get("right_y_scale") or "").lower() in ("log", "log10"):
                ax_r.set_yscale("log", base=10)
            rylim = spec.get("right_ylim")
            if isinstance(rylim, (list, tuple)) and len(rylim) == 2:
                ax_r.set_ylim(float(rylim[0]), float(rylim[1]))
            if spec.get("right_y_color"):
                ax_r.tick_params(axis="y", colors=str(spec["right_y_color"]), labelsize=8.0)
            else:
                ax_r.tick_params(axis="y", labelsize=8.0)

        default_mks = ["o", "s", "^", "D", "x"]
        for si, s in enumerate(series_raw):
            ys = _validate_finite_array(s.get("y") if s.get("y") is not None else (s.get("values") or []), "y")
            if s.get("x") is not None:
                xs, dt_flag = _parse_x_values(s["x"])
                is_dt_x = is_dt_x or dt_flag
            else:
                xs = np.arange(len(ys), dtype=float)
            target_ax = ax_r if (ax_r is not None and str(s.get("y_axis") or "left").lower() == "right") else ax
            col = str(s.get("color") or pal[si % len(pal)])
            ls = _normalize_linestyle(str(s.get("linestyle") or top_ls))
            mk_raw = s.get("marker") if "marker" in s else (top_mk if top_mk else default_mks[si % len(default_mks)])
            mk = _normalize_marker(str(mk_raw))
            ms = float(s.get("markersize", 5.2))
            lw = float(s.get("linewidth", 2.0))
            alpha_s = float(s.get("alpha", 0.92))
            ec_s = str(s.get("edge_color") or "#FFFFFF")
            lbl = str(s.get("name")) if s.get("name") not in (None, "") else None
            s_kind = str(s.get("kind") or kind).strip().lower()
            if s_kind == "scatter":
                pcols = s.get("colors") if isinstance(s.get("colors"), list) else col
                mk_eff = mk or "o"
                scat_kw: Dict[str, Any] = {
                    "color": pcols,
                    "marker": mk_eff,
                    "s": ms * ms * 1.6,
                    "alpha": alpha_s,
                    "linewidths": 1.2 if mk_eff in ("+", "x", "1", "2", "3", "4", "|", "_") else 0.7,
                    "label": lbl,
                    "zorder": int(s.get("zorder", 4)),
                }
                if mk_eff not in ("+", "x", "1", "2", "3", "4", "|", "_"):
                    scat_kw["edgecolors"] = ec_s
                target_ax.scatter(xs, ys, **scat_kw)
            elif s_kind in ("area", "stacked_area"):
                target_ax.fill_between(xs, 0.0, ys, color=col, alpha=0.30, zorder=2)
                target_ax.plot(xs, ys, color=col, linestyle=ls, linewidth=lw, label=lbl, zorder=3)
            else:
                mfc = "none" if s.get("hollow", False) else col
                target_ax.plot(xs, ys, color=col, linestyle=ls, marker=mk or None, markersize=ms, markerfacecolor=mfc, markeredgecolor=ec_s if not s.get("hollow", False) else col, markeredgewidth=0.9, linewidth=lw, alpha=alpha_s, label=lbl, zorder=int(s.get("zorder", 3)))
            ylo = s.get("yerr_low")
            yhi = s.get("yerr_high")
            ysym = s.get("y_err") if isinstance(s.get("y_err"), list) else (s.get("yerr") if isinstance(s.get("yerr"), list) else None)
            if ylo is not None and yhi is not None:
                target_ax.errorbar(xs, ys, yerr=[ylo, yhi], fmt="none", ecolor=col, elinewidth=1.2, capsize=3.2, alpha=0.85, zorder=4)
            elif ysym is not None and len(ysym) == len(ys):
                target_ax.errorbar(xs, ys, yerr=ysym, fmt="none", ecolor=col, elinewidth=1.2, capsize=3.2, alpha=0.85, zorder=4)
            plbls = s.get("point_labels")
            if isinstance(plbls, list):
                for xi_p, yi_p, pt_txt in zip(xs, ys, plbls):
                    if str(pt_txt):
                        target_ax.annotate(str(pt_txt), (xi_p, yi_p), xytext=(0, 6), textcoords="offset points", ha="center", va="bottom", fontsize=7.5, fontweight="bold", color=col, zorder=6)

    apply_universal_plot_layers(fig, ax, spec, is_cartesian=True, is_datetime_x=is_dt_x, is_multipanel=is_multipanel, extra_legend_ax=extra_leg_ax)


def _render_universal_cartesian(fig: Any, spec: Dict[str, Any], kind: str) -> None:
    """Render any single-panel 2D Cartesian chart through the unified cross-chart pipeline."""
    ax = fig.add_subplot(111)
    _render_panel_into_ax(fig, ax, spec, kind, is_multipanel=False)


def _render_multipanel(fig: Any, spec: Dict[str, Any]) -> None:
    """Render asymmetric or uniform multi-panel publication figures via Matplotlib GridSpec."""
    from matplotlib.lines import Line2D

    panels_raw = list(spec.get("panels") or [])
    if not panels_raw:
        raise ValueError("multipanel requires a non-empty 'panels' array.")
    cols = max(1, int(spec.get("cols") or spec.get("columns") or (1 if len(panels_raw) == 1 else 2)))

    # Place panels (honoring explicit row/col/rowspan/colspan or auto-packing)
    occupied: List[List[bool]] = []
    placements: List[Tuple[int, int, int, int]] = []
    for p in panels_raw:
        rs = max(1, int(p.get("rowspan", 1)))
        cs = max(1, min(cols, int(p.get("colspan", 1))))
        if p.get("row") is not None and p.get("col") is not None:
            r0 = int(p["row"])
            c0 = min(int(p["col"]), max(0, cols - cs))
        else:
            r0, c0 = 0, 0
            found = False
            for r in range(128):
                while len(occupied) < r + rs:
                    occupied.append([False] * cols)
                for c in range(cols - cs + 1):
                    if all(not occupied[rr][cc] for rr in range(r, r + rs) for cc in range(c, c + cs)):
                        r0, c0 = r, c
                        found = True
                        break
                if found:
                    break
        while len(occupied) < r0 + rs:
            occupied.append([False] * cols)
        for rr in range(r0, r0 + rs):
            for cc in range(c0, c0 + cs):
                occupied[rr][cc] = True
        placements.append((r0, c0, rs, cs))

    nrows = max(r + rs for r, _, rs, _ in placements)
    w_rats = list(spec.get("width_ratios") or [1.0] * cols)
    h_rats = list(spec.get("height_ratios") or [1.0] * nrows)
    if len(w_rats) < cols:
        w_rats += [1.0] * (cols - len(w_rats))
    if len(h_rats) < nrows:
        h_rats += [1.0] * (nrows - len(h_rats))

    has_title = bool(str(spec.get("title") or "").strip())
    shared_leg = list(spec.get("shared_legend") or [])
    sleg_pos = str(spec.get("shared_legend_pos") or "top").strip().lower()
    has_foot = bool(str(spec.get("footnote") or spec.get("caption") or "").strip())
    foot_str = str(spec.get("footnote") or spec.get("caption") or "").strip()
    foot_lines = foot_str.count("\n") + 1 if foot_str else 0
    top_row_has_top_leg = any(
        r0 == 0 and str(p.get("legend_position") or "").strip().lower() == "top"
        for p, (r0, _, _, _) in zip(panels_raw, placements)
    )
    lower_row_has_top_leg = any(
        r0 > 0 and str(p.get("legend_position") or "").strip().lower() == "top"
        for p, (r0, _, _, _) in zip(panels_raw, placements)
    )
    top_m = 0.94 - (0.055 if has_title else 0.0) - (0.085 if (shared_leg and sleg_pos == "top") else 0.0)
    if top_row_has_top_leg and not has_title and not (shared_leg and sleg_pos == "top"):
        top_m = min(top_m, 0.88)
    bot_m = 0.06 + (0.075 if (shared_leg and sleg_pos == "bottom") else 0.0) + (0.042 + 0.022 * max(0, foot_lines - 1) if has_foot else 0.0)
    eff_hspace = float(spec.get("hspace", 0.42))
    if nrows > 1 and (lower_row_has_top_leg or any("\n" in str(p.get("title") or "") for p in panels_raw)):
        eff_hspace = max(eff_hspace, 0.50)

    gs = fig.add_gridspec(
        nrows, cols,
        width_ratios=w_rats[:cols],
        height_ratios=h_rats[:nrows],
        hspace=eff_hspace,
        wspace=float(spec.get("wspace", 0.30)),
        top=top_m,
        bottom=bot_m,
        left=float(spec.get("left", 0.08)),
        right=float(spec.get("right", 0.96)),
    )

    parent_pal = spec.get("palette")
    letter_idx = 0
    for p, (r0, c0, rs, cs) in zip(panels_raw, placements):
        ax = fig.add_subplot(gs[r0 : r0 + rs, c0 : c0 + cs])
        p_kind = str(p.get("kind") or p.get("chart_type") or "bar").strip().lower().replace("-", "_")
        _render_panel_into_ax(fig, ax, p, p_kind, is_multipanel=True, parent_palette=parent_pal if isinstance(parent_pal, str) else None)
        if "panel_label" in p:
            plbl = str(p["panel_label"]).strip()
        else:
            p_title = str(p.get("title") or "").strip()
            auto_l = chr(ord("A") + (letter_idx % 26))
            letter_idx += 1
            plbl = "" if (p_title.startswith(f"{auto_l} ") or p_title.startswith(f"{auto_l}.") or p_title.startswith(f"{auto_l}:")) else auto_l
        if plbl:
            ax.text(-0.08, 1.07, plbl, transform=ax.transAxes, fontsize=11.5, fontweight="bold", color="#0F172A", ha="left", va="bottom")

    if has_title:
        fig.suptitle(str(spec["title"]).strip(), fontsize=12.0, fontweight="bold", y=0.985)
    if shared_leg:
        leg_handles = []
        for item in shared_leg:
            col = str(item.get("color") or "#0B3C5D")
            lbl = str(item.get("name") or "")
            if item.get("linestyle") or item.get("marker"):
                ls = _normalize_linestyle(str(item.get("linestyle") or "solid"))
                mk = _normalize_marker(str(item.get("marker") or ""))
                leg_handles.append(Line2D([0], [0], color=col, linestyle=ls, marker=mk or None, linewidth=2.2, markersize=5.5, label=lbl))
            else:
                leg_handles.append(mpatches.Patch(facecolor=col, edgecolor="#1E293B", linewidth=0.5, label=lbl))
        y_leg = (0.985 if not has_title else 0.945) if sleg_pos == "top" else (0.045 if has_foot else 0.015)
        loc_leg = "upper center" if sleg_pos == "top" else "lower center"
        fig.legend(handles=leg_handles, loc=loc_leg, bbox_to_anchor=(0.5, y_leg), ncol=min(4, len(leg_handles)), frameon=True, facecolor="#FFFFFF", edgecolor="#CBD5E1", fontsize=8.5)
    if has_foot:
        f_txt = str(spec.get("footnote") or spec.get("caption")).strip()
        max_fl = max((len(ln) for ln in f_txt.splitlines()), default=0)
        f_fs = 6.7 if max_fl > 135 else (7.2 if max_fl > 105 else 7.7)
        fig.text(0.02, 0.008, f_txt, fontsize=f_fs, style="italic", color="#475569", ha="left", va="bottom", linespacing=1.22)


def inject_svg_accessibility(svg_text: str, spec: Dict[str, Any]) -> str:
    """Inject ARIA role='img', aria-labelledby, <title>, and <desc> into exported SVG XML."""
    # Strip Matplotlib's benign W3C SVG 1.1 DOCTYPE prolog so strict XXE-hardened OOXML
    # consumers (e.g. svg_vector.embed_svg_blip_in_docx_run) accept the exported vector SVG natively.
    svg_text = re.sub(
        r"<!DOCTYPE\s+svg\s+PUBLIC\s+\"-//W3C//DTD\s+SVG\s+[\d.]+//EN\"\s+\"https?://www\.w3\.org/Graphics/SVG/[\d.]+/DTD/svg\d+\.dtd\">\s*",
        "",
        svg_text,
        count=1,
        flags=re.IGNORECASE,
    )
    if 'role="img"' in svg_text and "<title " in svg_text:
        return svg_text
    kind = str(spec.get("kind") or spec.get("chart_type") or "chart").strip()
    title = str(spec.get("title") or f"ChromaPlot {kind} figure").strip()
    desc = str(spec.get("alt") or spec.get("description") or spec.get("subtitle") or f"Publication scientific {kind} visualisation: {title}").strip()
    t_esc = _html.escape(title, quote=True)
    d_esc = _html.escape(desc, quote=True)
    return re.sub(
        r"(<svg\b[^>]*)(>)",
        lambda m: (
            f'{m.group(1)} role="img" aria-labelledby="mw-title mw-desc"{m.group(2)}'
            f'\n <title id="mw-title">{t_esc}</title>'
            f'\n <desc id="mw-desc">{d_esc}</desc>'
        ),
        svg_text,
        count=1,
    )


def _render_network(fig: Any, spec: Dict[str, Any]) -> None:
    ax = fig.add_subplot(111)
    nodes_raw = list(spec.get("nodes") or [])[:500]
    edges_raw = list(spec.get("edges") or [])
    if not nodes_raw:
        raise ValueError("network requires a non-empty 'nodes' array.")
    id_map: Dict[str, int] = {}
    labels: List[str] = []
    explicit_groups: List[Optional[int]] = []
    for i, nd in enumerate(nodes_raw):
        nid = str(nd.get("id") or f"n{i}")
        id_map[nid] = i
        labels.append(str(nd.get("label") or nid))
        explicit_groups.append(int(nd["group"]) if nd.get("group") is not None else None)

    n = len(nodes_raw)
    adj: List[List[int]] = [[] for _ in range(n)]
    edges: List[Tuple[int, int, float]] = []
    for e in edges_raw:
        s = str(e.get("source") or e.get("from") or "")
        t = str(e.get("target") or e.get("to") or "")
        if s in id_map and t in id_map and id_map[s] != id_map[t]:
            si, ti = id_map[s], id_map[t]
            wt = max(0.2, min(8.0, float(e.get("weight", 1.0))))
            edges.append((si, ti, wt))
            adj[si].append(ti)
            adj[ti].append(si)

    # Label-propagation community detection
    comm = list(range(n))
    for _ in range(8):
        for i in range(n):
            if not adj[i]:
                continue
            counts: Dict[int, int] = {}
            for nb in adj[i]:
                counts[comm[nb]] = counts.get(comm[nb], 0) + 1
            comm[i] = max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]
    uniq: Dict[int, int] = {}
    groups = [
        explicit_groups[i] if explicit_groups[i] is not None else uniq.setdefault(comm[i], len(uniq))
        for i in range(n)
    ]

    # Deterministic Fruchterman-Reingold force layout
    angles = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
    pos = np.column_stack([np.cos(angles), np.sin(angles)]) * 0.8
    k = math.sqrt(4.0 / max(1, n))
    iters = 40 if n > 120 else 75
    for it in range(iters):
        temp = 0.25 * (1.0 - it / float(iters))
        disp = np.zeros_like(pos)
        for i in range(n):
            delta = pos[i] - pos
            dist = np.hypot(delta[:, 0], delta[:, 1])
            dist[i] = 1.0
            dist = np.maximum(dist, 0.02)
            rep = (k * k) / (dist * dist)
            rep[i] = 0.0
            disp[i] += np.sum(delta * rep[:, None], axis=0)
        for si, ti, wt in edges:
            dvec = pos[si] - pos[ti]
            dist = max(0.02, float(np.hypot(dvec[0], dvec[1])))
            att = (dist / k) * math.sqrt(wt)
            disp[si] -= dvec * att
            disp[ti] += dvec * att
        disp -= pos * 0.08
        norms = np.maximum(1e-6, np.hypot(disp[:, 0], disp[:, 1]))
        pos += (disp / norms[:, None]) * np.minimum(norms, temp)[:, None]

    for si, ti, wt in edges:
        ax.plot([pos[si, 0], pos[ti, 0]], [pos[si, 1], pos[ti, 1]], color="#64748B", alpha=0.55, linewidth=min(3.8, 0.8 + wt * 0.5), zorder=1)
    for i in range(n):
        col = _OKABE_ITO[groups[i] % len(_OKABE_ITO)]
        sz = min(520.0, 110.0 + len(adj[i]) * 45.0)
        ax.scatter([pos[i, 0]], [pos[i, 1]], s=sz, color=col, edgecolors="#FFFFFF", linewidths=1.2, zorder=3)
        ax.annotate(labels[i], (pos[i, 0], pos[i, 1]), xytext=(0, 8), textcoords="offset points", ha="center", fontsize=8.5, fontweight="bold", color="#0F172A", zorder=4)

    title = str(spec.get("title") or "").strip()
    if title:
        ax.set_title(title, fontsize=12, fontweight="bold", pad=10)
    ax.axis("off")


def _render_polar(fig: Any, spec: Dict[str, Any]) -> None:
    ax = fig.add_subplot(111, projection="polar")
    theta_deg = _validate_finite_array(spec.get("theta") or [], "theta")
    radii = _validate_finite_array(spec.get("r") if spec.get("r") is not None else (spec.get("values") or []), "r")
    if len(theta_deg) != len(radii):
        raise ValueError("polar requires equal-length theta and r arrays.")
    theta_rad = np.deg2rad(theta_deg)
    mode = str(spec.get("mode") or "line").strip().lower()
    if mode in ("rose", "bar"):
        width = (2.0 * math.pi / max(4, len(radii))) * 0.82
        cols = [_OKABE_ITO[i % len(_OKABE_ITO)] for i in range(len(radii))]
        ax.bar(theta_rad, radii, width=width, color=cols, alpha=0.78, edgecolor="#FFFFFF", linewidth=0.8)
    elif mode == "scatter":
        ax.scatter(theta_rad, radii, color=_OKABE_ITO[0], s=42, alpha=0.85)
    else:
        ax.plot(theta_rad, radii, color=_OKABE_ITO[0], linewidth=2.0, marker="o", markersize=4.5)
    ax.set_theta_zero_location("N")
    ax.set_theta_direction(-1)
    title = str(spec.get("title") or "").strip()
    if title:
        ax.set_title(title, fontsize=12, fontweight="bold", pad=16)


def _render_circos(fig: Any, spec: Dict[str, Any]) -> None:
    ax = fig.add_subplot(111)
    raw_chrs = spec.get("chromosomes") or []
    chroms: List[Tuple[str, float]] = [
        (str(c.get("name") or c.get("chr")), float(c.get("length", 100.0)))
        for c in raw_chrs
        if (c.get("name") or c.get("chr")) and float(c.get("length", 0.0)) > 0
    ] or list(_GRCH38_CHROMS)

    gap_rad = 0.018
    total_len = sum(l for _, l in chroms)
    avail = max(1.0, 2.0 * math.pi - gap_rad * len(chroms))
    r_outer, r_inner, r_track, r_chord = 1.0, 0.88, 0.74, 0.67
    chr_arc: Dict[str, Tuple[float, float, float]] = {}
    ang = math.pi / 2.0

    for ci, (cname, clen) in enumerate(chroms):
        sweep = (clen / total_len) * avail
        a1, a2 = ang - sweep, ang
        col = _OKABE_ITO[ci % len(_OKABE_ITO)]
        wedge = mpatches.Wedge(
            (0.0, 0.0), r_outer, math.degrees(a1), math.degrees(a2),
            width=r_outer - r_inner, facecolor=col, edgecolor="#FFFFFF", linewidth=0.8,
        )
        ax.add_patch(wedge)
        amid = 0.5 * (a1 + a2)
        ax.text(
            (r_outer + 0.09) * math.cos(amid), (r_outer + 0.09) * math.sin(amid),
            cname, ha="center", va="center", fontsize=7.5, fontweight="bold", color="#0F172A",
        )
        chr_arc[cname] = (a2, sweep, clen)
        ang = a1 - gap_rad

    # Reference track ring
    ring = mpatches.Circle((0.0, 0.0), r_track, fill=False, edgecolor="#CBD5E1", linestyle="--", linewidth=0.7)
    ax.add_patch(ring)

    track = list(spec.get("track") or [])
    if track:
        max_v = max((abs(float(t.get("value", 0.0))) for t in track), default=1.0) or 1.0
        for t in track:
            cname = str(t.get("chr") or "")
            if cname not in chr_arc:
                continue
            a_start, sweep, clen = chr_arc[cname]
            pos = float(t.get("pos", 0.0))
            val = float(t.get("value", 0.0))
            a = a_start - max(0.0, min(1.0, pos / clen)) * sweep
            rp = r_track + max(-1.0, min(1.0, val / max_v)) * (r_inner - r_track) * 0.72
            ax.scatter([rp * math.cos(a)], [rp * math.sin(a)], s=20, color=_OKABE_ITO[0] if val >= 0 else _OKABE_ITO[3], zorder=4)

    for li, lnk in enumerate(spec.get("links") or []):
        c1, c2 = str(lnk.get("chr1") or ""), str(lnk.get("chr2") or "")
        if c1 not in chr_arc or c2 not in chr_arc:
            continue
        s1, w1, l1 = chr_arc[c1]
        s2, w2, l2 = chr_arc[c2]
        a1 = s1 - max(0.0, min(1.0, float(lnk.get("pos1", 0.0)) / l1)) * w1
        a2 = s2 - max(0.0, min(1.0, float(lnk.get("pos2", 0.0)) / l2)) * w2
        p1 = (r_chord * math.cos(a1), r_chord * math.sin(a1))
        p2 = (r_chord * math.cos(a2), r_chord * math.sin(a2))
        path = MplPath([p1, (0.0, 0.0), p2], [MplPath.MOVETO, MplPath.CURVE3, MplPath.CURVE3])
        col = str(lnk.get("color") or _OKABE_ITO[li % len(_OKABE_ITO)])
        ax.add_patch(mpatches.PathPatch(path, facecolor="none", edgecolor=col, alpha=0.68, linewidth=1.7))

    ax.set_xlim(-1.24, 1.24)
    ax.set_ylim(-1.24, 1.24)
    ax.set_aspect("equal")
    ax.axis("off")
    title = str(spec.get("title") or "").strip()
    if title:
        ax.set_title(title, fontsize=12, fontweight="bold", pad=8)


def _render_ternary(fig: Any, spec: Dict[str, Any]) -> None:
    ax = fig.add_subplot(111)
    pts = list(spec.get("points") or [])
    if not pts:
        raise ValueError("ternary requires a non-empty 'points' [{a, b, c}] array.")
    h_tri = math.sqrt(3.0) / 2.0
    va, vb, vc = (0.5, h_tri), (0.0, 0.0), (1.0, 0.0)

    def _xy(a: float, b: float, c: float) -> Tuple[float, float]:
        s = max(1e-9, a + b + c)
        na, nb, nc = a / s, b / s, c / s
        return (na * va[0] + nb * vb[0] + nc * vc[0], na * va[1] + nb * vb[1] + nc * vc[1])

    for k in range(1, 5):
        f = k / 5.0
        for p1, p2 in [
            (_xy(f, 1.0 - f, 0.0), _xy(f, 0.0, 1.0 - f)),
            (_xy(0.0, f, 1.0 - f), _xy(1.0 - f, f, 0.0)),
            (_xy(1.0 - f, 0.0, f), _xy(0.0, 1.0 - f, f)),
        ]:
            ax.plot([p1[0], p2[0]], [p1[1], p2[1]], color="#CBD5E1", linestyle="--", linewidth=0.7)

    tri = mpatches.Polygon([va, vb, vc], closed=True, fill=False, edgecolor="#1E293B", linewidth=1.6)
    ax.add_patch(tri)
    ax.text(va[0], va[1] + 0.04, str(spec.get("a_label") or "A"), ha="center", va="bottom", fontsize=11, fontweight="bold")
    ax.text(vb[0] - 0.03, vb[1] - 0.03, str(spec.get("b_label") or "B"), ha="right", va="top", fontsize=11, fontweight="bold")
    ax.text(vc[0] + 0.03, vc[1] - 0.03, str(spec.get("c_label") or "C"), ha="left", va="top", fontsize=11, fontweight="bold")

    grp_map: Dict[str, List[Tuple[float, float]]] = {}
    for p in pts:
        g = str(p.get("group") or "Data")
        grp_map.setdefault(g, []).append(_xy(max(0.0, float(p.get("a", 0.0))), max(0.0, float(p.get("b", 0.0))), max(0.0, float(p.get("c", 0.0)))))
    for gi, (gname, coords) in enumerate(grp_map.items()):
        col = _OKABE_ITO[gi % len(_OKABE_ITO)]
        ax.scatter([c[0] for c in coords], [c[1] for c in coords], s=44, color=col, label=gname, alpha=0.88, edgecolors="#FFFFFF", linewidths=0.7, zorder=4)
    if len(grp_map) > 1:
        ax.legend(frameon=False, loc="upper right", fontsize=8.5)
    ax.set_xlim(-0.14, 1.14)
    ax.set_ylim(-0.12, h_tri + 0.14)
    ax.set_aspect("equal")
    ax.axis("off")
    title = str(spec.get("title") or "").strip()
    if title:
        ax.set_title(title, fontsize=12, fontweight="bold", pad=8)


def _render_broken_axis(fig: Any, spec: Dict[str, Any]) -> None:
    cats = [str(c) for c in (spec.get("categories") or [])]
    vals = _validate_finite_array(spec.get("values") or [], "values")
    if not cats:
        cats = [f"Item {i + 1}" for i in range(len(vals))]
    br = spec.get("broken_y")
    if not isinstance(br, (list, tuple)) or len(br) != 2:
        hi = float(np.max(vals))
        lo = float(np.median(vals))
        br = [lo * 1.6, hi * 0.7]
    b_lo, b_hi = float(br[0]), float(br[1])
    ymax = max(b_hi * 1.15, float(np.max(vals)) * 1.08)

    gs = fig.add_gridspec(2, 1, height_ratios=[1.0, 1.3], hspace=0.10)
    ax_top = fig.add_subplot(gs[0])
    ax_bot = fig.add_subplot(gs[1], sharex=ax_top)
    x_idx = np.arange(len(vals))
    cols = [_OKABE_ITO[i % len(_OKABE_ITO)] for i in range(len(vals))]
    ax_top.bar(x_idx, vals, width=0.62, color=cols, alpha=0.92)
    ax_bot.bar(x_idx, vals, width=0.62, color=cols, alpha=0.92)
    ax_top.set_ylim(b_hi, ymax)
    ax_bot.set_ylim(0.0, b_lo)
    ax_top.spines["bottom"].set_visible(False)
    ax_top.spines["top"].set_visible(False)
    ax_top.spines["right"].set_visible(False)
    ax_bot.spines["top"].set_visible(False)
    ax_bot.spines["right"].set_visible(False)
    ax_top.tick_params(axis="x", which="both", bottom=False, labelbottom=False)
    ax_bot.set_xticks(x_idx)
    ax_bot.set_xticklabels(cats)
    # Crisp diagonal axis break ticks `//`
    d = 0.015
    kwargs = {"transform": ax_top.transAxes, "color": "#1E293B", "clip_on": False, "linewidth": 1.3}
    ax_top.plot((-d, +d), (-d, +d), **kwargs)
    kwargs["transform"] = ax_bot.transAxes
    ax_bot.plot((-d, +d), (1 - d, 1 + d), **kwargs)
    if spec.get("title"):
        ax_top.set_title(str(spec["title"]), fontsize=12, fontweight="bold", pad=10)
    if spec.get("x_label"):
        ax_bot.set_xlabel(str(spec["x_label"]), fontsize=10)
    if spec.get("y_label"):
        fig.supylabel(str(spec["y_label"]), fontsize=10)


def render_advanced_chart(
    spec: Dict[str, Any],
    *,
    svg_path: Optional[str] = None,
    pdf_path: Optional[str] = None,
    png_path: Optional[str] = None,
    dpi: int = 600,
) -> str:
    """Render an advanced chart spec via Matplotlib/NumPy to SVG text and optional PDF/PNG files."""
    if not _MPL_OK:
        raise RuntimeError("Matplotlib + NumPy are required for advanced_visuals rendering.")
    kind = str(spec.get("kind") or spec.get("chart_type") or "broken_axis").strip().lower().replace("-", "_")
    if kind not in ADVANCED_CHART_KINDS and not spec.get("panels") and spec.get("broken_y") is not None:
        kind = "broken_axis"

    if spec.get("width") is not None and spec.get("height") is not None:
        w_in = max(4.5, min(16.0, float(spec["width"]) / 96.0))
        h_in = max(3.4, min(16.0, float(spec["height"]) / 96.0))
    else:
        w_in = max(4.5, min(14.0, float(spec.get("width_mm", 180.0)) / 25.4))
        h_in = max(3.6, min(12.0, float(spec.get("height_mm", 125.0)) / 25.4))
    transparent = bool(spec.get("transparent", False))
    bg_face = "none" if transparent else "#FFFFFF"
    rc = {
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans", "Liberation Sans", "Arial"],
    }
    with matplotlib.rc_context(rc):
        fig = plt.figure(figsize=(w_in, h_in), dpi=100, facecolor=bg_face)
        try:
            if kind in ("multipanel", "multi_panel") or spec.get("panels"):
                _render_multipanel(fig, spec)
            elif kind in ("scatter3d", "surface3d", "wireframe3d", "mesh3d"):
                _render_3d(fig, spec, kind)
            elif kind in ("choropleth", "geo_scatter", "geo_map"):
                _render_geo(fig, spec)
            elif kind in ("datashader", "density2d", "hexbin"):
                _render_datashader_or_hexbin(fig, spec, kind)
            elif kind in ("network", "force_graph"):
                _render_network(fig, spec)
            elif kind == "polar":
                _render_polar(fig, spec)
            elif kind == "circos":
                _render_circos(fig, spec)
            elif kind == "ternary":
                _render_ternary(fig, spec)
            elif kind in ("broken_axis", "broken_y") or spec.get("broken_y") is not None:
                _render_broken_axis(fig, spec)
            else:
                _render_universal_cartesian(fig, spec, kind)

            if transparent:
                fig.patch.set_facecolor("none")
                fig.patch.set_alpha(0.0)
                for ax_item in fig.axes:
                    ax_item.set_facecolor("none")

            buf = io.StringIO()
            fig.savefig(buf, format="svg", bbox_inches="tight", facecolor=bg_face, transparent=transparent, metadata={"Creator": "Multi-Writer ChromaPlot"})
            svg_text = inject_svg_accessibility(buf.getvalue(), spec)
            if svg_path:
                os.makedirs(os.path.dirname(os.path.abspath(svg_path)), exist_ok=True)
                with open(svg_path, "w", encoding="utf-8") as fh:
                    fh.write(svg_text)
            if pdf_path:
                os.makedirs(os.path.dirname(os.path.abspath(pdf_path)), exist_ok=True)
                fig.savefig(pdf_path, format="pdf", bbox_inches="tight", facecolor=bg_face, transparent=transparent)
            if png_path:
                os.makedirs(os.path.dirname(os.path.abspath(png_path)), exist_ok=True)
                fig.savefig(png_path, format="png", dpi=max(72, min(1200, int(dpi))), bbox_inches="tight", facecolor=bg_face, transparent=transparent)
            return svg_text
        finally:
            plt.close(fig)


def _safe_json_for_script(obj: Any) -> str:
    return (
        json.dumps(obj, separators=(",", ":"))
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


_SVG_METADATA_RE = re.compile(r"<metadata>.*?</metadata>", re.DOTALL)


def _strip_svg_metadata(svg: str) -> str:
    return _SVG_METADATA_RE.sub("", svg)


def render_interactive_html(spec: Dict[str, Any], base_svg: str, *, frame_svgs: Optional[List[Tuple[str, str]]] = None) -> str:
    """Wrap any SVG/3D/multi-panel/animated chart in a zero-CDN XSS-safe interactive HTML5 viewer."""
    title = str(spec.get("title") or "ChromaPlot Interactive Figure")
    title_esc = _html.escape(title, quote=True)
    kind = str(spec.get("kind") or spec.get("chart_type") or "chart").strip().lower()
    is_3d = kind in ("scatter3d", "surface3d", "wireframe3d", "mesh3d")
    clean_base = _strip_svg_metadata(base_svg)
    frames_payload = [{"label": lbl, "svg": _strip_svg_metadata(svg)} for lbl, svg in (frame_svgs or [])]
    safe_spec = _safe_json_for_script(spec)
    safe_frames = _safe_json_for_script(frames_payload)
    anim_display = "flex" if frames_payload else "none"
    is_3d_js = "true" if is_3d else "false"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{title_esc}</title>
<style>
  :root {{ --bg:#f8fafc; --panel:#ffffff; --ink:#0f172a; --muted:#475569; --accent:#0072B2; --border:#cbd5e1; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--ink); }}
  .mw-bar {{ display:flex; flex-wrap:wrap; gap:8px; align-items:center; padding:10px 14px; background:var(--panel); border-bottom:1px solid var(--border); }}
  .mw-title {{ font-weight:700; font-size:14px; margin-right:auto; }}
  .mw-btn {{ border:1px solid var(--border); background:#fff; color:var(--ink); border-radius:6px; padding:5px 10px; font-size:12px; cursor:pointer; }}
  .mw-btn.active {{ background:var(--accent); color:#fff; border-color:var(--accent); }}
  .mw-stage {{ position:relative; width:100%; height:calc(100vh - 108px); min-height:420px; overflow:hidden; background:#fff; display:flex; align-items:center; justify-content:center; cursor:grab; }}
  .mw-stage.selecting {{ cursor:crosshair; }}
  .mw-stage svg {{ max-width:98%; max-height:98%; transform-origin:0 0; user-select:none; }}
  .mw-stage canvas {{ max-width:98%; max-height:98%; border:1px solid #e2e8f0; border-radius:6px; }}
  .mw-tip {{ position:fixed; pointer-events:none; background:rgba(15,23,42,0.92); color:#fff; padding:6px 9px; border-radius:6px; font-size:12px; display:none; z-index:40; }}
  .mw-stats {{ display:flex; flex-wrap:wrap; gap:14px; align-items:center; padding:8px 14px; font-size:12px; color:var(--muted); background:var(--panel); border-top:1px solid var(--border); }}
  .mw-sel-overlay {{ position:absolute; pointer-events:none; border:1.5px dashed var(--accent); background:rgba(0,114,178,0.12); display:none; }}
  .mw-brushed {{ stroke:#D55E00 !important; stroke-width:2.5px !important; opacity:1 !important; }}
  .mw-dim {{ opacity:0.22 !important; }}
</style>
</head>
<body>
<div class="mw-bar">
  <span class="mw-title">{title_esc}</span>
  <button class="mw-btn active" id="modePan">Pan / Zoom</button>
  <button class="mw-btn" id="modeBox">Box Select</button>
  <button class="mw-btn" id="modeLasso">Lasso</button>
  <button class="mw-btn" id="btnZoomIn">+</button>
  <button class="mw-btn" id="btnZoomOut">&minus;</button>
  <button class="mw-btn" id="btnReset">Reset</button>
  <button class="mw-btn" id="btnClear">Clear Selection</button>
  <button class="mw-btn" id="btnDlSvg">Export SVG</button>
  <button class="mw-btn" id="btnDlPng">Export PNG</button>
</div>
<div class="mw-stage" id="mwStage">
  <div id="mwSvgWrap">{clean_base}</div>
  <canvas id="mw3dCanvas" width="760" height="480" style="display:none;"></canvas>
  <div class="mw-sel-overlay" id="mwBoxRect"></div>
  <svg id="mwLassoOverlay" style="position:absolute;inset:0;width:100%;height:100%;pointer-events:none;display:none;"></svg>
</div>
<div class="mw-tip" id="mwTip"></div>
<div class="mw-stats">
  <span id="mwStatText">Offline zero-CDN ChromaPlot viewer ready.</span>
  <span style="display:{anim_display};gap:8px;align-items:center;margin-left:auto;">
    <button class="mw-btn" id="btnPlay">Play</button>
    <input type="range" id="frameSlider" min="0" max="0" value="0"/>
    <span id="frameLabel">Frame 1</span>
  </span>
</div>
<script>
(function() {{
  "use strict";
  const SPEC = {safe_spec};
  const FRAMES = {safe_frames};
  const IS_3D = {is_3d_js};
  const stage = document.getElementById("mwStage");
  const svgWrap = document.getElementById("mwSvgWrap");
  const tip = document.getElementById("mwTip");
  const statText = document.getElementById("mwStatText");
  const boxRect = document.getElementById("mwBoxRect");
  const lassoSvg = document.getElementById("mwLassoOverlay");
  const canvas3d = document.getElementById("mw3dCanvas");
  let mode = "pan", scale = 1, tx = 0, ty = 0, drag = false, sx = 0, sy = 0, ox = 0, oy = 0, lassoPts = [];

  function setMode(m) {{
    mode = m;
    ["modePan","modeBox","modeLasso"].forEach(id => document.getElementById(id).classList.remove("active"));
    document.getElementById(m === "pan" ? "modePan" : m === "box" ? "modeBox" : "modeLasso").classList.add("active");
    stage.classList.toggle("selecting", m !== "pan");
  }}
  document.getElementById("modePan").onclick = () => setMode("pan");
  document.getElementById("modeBox").onclick = () => setMode("box");
  document.getElementById("modeLasso").onclick = () => setMode("lasso");
  function applyTf() {{ const s = svgWrap.querySelector("svg"); if (s) s.style.transform = "translate(" + tx + "px," + ty + "px) scale(" + scale + ")"; }}
  document.getElementById("btnZoomIn").onclick = () => {{ scale = Math.min(12, scale * 1.25); applyTf(); }};
  document.getElementById("btnZoomOut").onclick = () => {{ scale = Math.max(0.25, scale / 1.25); applyTf(); }};
  document.getElementById("btnReset").onclick = () => {{ scale = 1; tx = 0; ty = 0; applyTf(); clearBrush(); }};

  function indexMarks() {{
    const svg = svgWrap.querySelector("svg");
    if (!svg) return [];
    const groups = svg.querySelectorAll("g[id^='mw_panel_'], g[id^='axes_']");
    const boxes = groups.length ? Array.from(groups) : [svg];
    const all = [];
    boxes.forEach((g, pi) => {{
      let idx = 0;
      g.querySelectorAll("circle, path[fill]:not([fill='none']), rect, polygon").forEach(el => {{
        el.dataset.mwPanel = String(pi);
        el.dataset.mwIdx = String(idx++);
        all.push(el);
      }});
    }});
    return all;
  }}
  function clearBrush() {{
    svgWrap.querySelectorAll(".mw-brushed,.mw-dim").forEach(el => el.classList.remove("mw-brushed","mw-dim"));
    statText.textContent = "Selection cleared.";
  }}
  document.getElementById("btnClear").onclick = clearBrush;
  function brush(sel) {{
    const all = indexMarks();
    if (!sel.length) {{ clearBrush(); return; }}
    const ids = new Set(sel.map(e => e.dataset.mwIdx));
    all.forEach(el => {{
      const hit = ids.has(el.dataset.mwIdx);
      el.classList.toggle("mw-brushed", hit);
      el.classList.toggle("mw-dim", !hit);
    }});
    statText.textContent = "Linked-brushed " + sel.length + " mark(s) (" + ids.size + " unique datum IDs across panels).";
  }}
  function pip(px, py, poly) {{
    let inside = false;
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {{
      const xi = poly[i][0], yi = poly[i][1], xj = poly[j][0], yj = poly[j][1];
      if (((yi > py) !== (yj > py)) && (px < (xj - xi) * (py - yi) / ((yj - yi) || 1e-9) + xi)) inside = !inside;
    }}
    return inside;
  }}
  stage.addEventListener("wheel", ev => {{ if (IS_3D) return; ev.preventDefault(); scale = Math.max(0.25, Math.min(12, scale * (ev.deltaY < 0 ? 1.15 : 0.87))); applyTf(); }}, {{ passive: false }});
  stage.addEventListener("mousemove", ev => {{
    const t = ev.target;
    if (!drag && t && t.dataset && t.dataset.mwIdx !== undefined) {{
      tip.textContent = "Panel " + t.dataset.mwPanel + " · Mark #" + t.dataset.mwIdx;
      tip.style.left = (ev.clientX + 12) + "px"; tip.style.top = (ev.clientY + 12) + "px"; tip.style.display = "block";
    }} else tip.style.display = "none";
    if (!drag || IS_3D) return;
    const r = stage.getBoundingClientRect();
    if (mode === "pan") {{ tx = ox + (ev.clientX - sx); ty = oy + (ev.clientY - sy); applyTf(); }}
    else if (mode === "box") {{
      boxRect.style.left = (Math.min(sx, ev.clientX) - r.left) + "px"; boxRect.style.top = (Math.min(sy, ev.clientY) - r.top) + "px";
      boxRect.style.width = Math.abs(ev.clientX - sx) + "px"; boxRect.style.height = Math.abs(ev.clientY - sy) + "px";
    }} else if (mode === "lasso") {{
      lassoPts.push([ev.clientX - r.left, ev.clientY - r.top]);
      lassoSvg.innerHTML = '<polyline fill="rgba(0,114,178,0.12)" stroke="#0072B2" stroke-width="1.5" points="' + lassoPts.map(p=>p.join(",")).join(" ") + '"/>';
    }}
  }});
  stage.addEventListener("mousedown", ev => {{
    if (IS_3D) return;
    drag = true; sx = ev.clientX; sy = ev.clientY; ox = tx; oy = ty;
    if (mode === "box") {{ boxRect.style.display = "block"; boxRect.style.width = "0px"; boxRect.style.height = "0px"; }}
    if (mode === "lasso") {{ const r = stage.getBoundingClientRect(); lassoPts = [[ev.clientX - r.left, ev.clientY - r.top]]; lassoSvg.style.display = "block"; }}
  }});
  window.addEventListener("mouseup", ev => {{
    if (!drag || IS_3D) return;
    drag = false;
    const r = stage.getBoundingClientRect();
    if (mode === "box") {{
      boxRect.style.display = "none";
      const x1 = Math.min(sx, ev.clientX), x2 = Math.max(sx, ev.clientX), y1 = Math.min(sy, ev.clientY), y2 = Math.max(sy, ev.clientY);
      brush(indexMarks().filter(el => {{ const b = el.getBoundingClientRect(); const cx = b.left + b.width/2, cy = b.top + b.height/2; return cx >= x1 && cx <= x2 && cy >= y1 && cy <= y2; }}));
    }} else if (mode === "lasso") {{
      lassoSvg.style.display = "none";
      brush(indexMarks().filter(el => {{ const b = el.getBoundingClientRect(); return pip(b.left + b.width/2 - r.left, b.top + b.height/2 - r.top, lassoPts); }}));
    }}
  }});
  if (FRAMES.length > 0) {{
    const sl = document.getElementById("frameSlider"), fl = document.getElementById("frameLabel"), bp = document.getElementById("btnPlay");
    sl.max = String(FRAMES.length - 1); let tm = null;
    function showF(i) {{ if (!FRAMES[i]) return; svgWrap.innerHTML = FRAMES[i].svg; fl.textContent = FRAMES[i].label; indexMarks(); applyTf(); }}
    sl.oninput = () => showF(parseInt(sl.value, 10));
    bp.onclick = () => {{ if (tm) {{ clearInterval(tm); tm = null; bp.textContent = "Play"; }} else {{ bp.textContent = "Pause"; tm = setInterval(() => {{ const n = (parseInt(sl.value,10)+1)%FRAMES.length; sl.value = String(n); showF(n); }}, 700); }} }};
    showF(0);
  }} else indexMarks();
  if (IS_3D && canvas3d) {{
    svgWrap.style.display = "none"; canvas3d.style.display = "block";
    const ctx = canvas3d.getContext("2d");
    let az = ((SPEC.azim !== undefined ? SPEC.azim : -52) * Math.PI) / 180, el = ((SPEC.elev !== undefined ? SPEC.elev : 26) * Math.PI) / 180, d3 = false, px0 = 0, py0 = 0;
    function proj3(nx, ny, nz) {{
      const x0 = nx - 0.5, y0 = ny - 0.5, z0 = nz - 0.5;
      const xr = x0 * Math.cos(az) - y0 * Math.sin(az), yr = x0 * Math.sin(az) + y0 * Math.cos(az);
      const yp = yr * Math.sin(el) + z0 * Math.cos(el), zp = yr * Math.cos(el) - z0 * Math.sin(el);
      const p = 2.6 / (2.6 - zp * 0.65);
      return [canvas3d.width * 0.5 + xr * 260 * p, canvas3d.height * 0.54 - yp * 260 * p, zp];
    }}
    function draw3d() {{
      ctx.fillStyle = "#ffffff"; ctx.fillRect(0, 0, canvas3d.width, canvas3d.height);
      if (Array.isArray(SPEC.x) && Array.isArray(SPEC.y) && Array.isArray(SPEC.z) && typeof SPEC.z[0] === "number") {{
        const xlo = Math.min(...SPEC.x), xhi = Math.max(...SPEC.x), ylo = Math.min(...SPEC.y), yhi = Math.max(...SPEC.y), zlo = Math.min(...SPEC.z), zhi = Math.max(...SPEC.z);
        SPEC.x.map((xv, i) => {{
          const nz = (SPEC.z[i] - zlo) / ((zhi - zlo) || 1);
          return [...proj3((xv - xlo) / ((xhi - xlo) || 1), (SPEC.y[i] - ylo) / ((yhi - ylo) || 1), nz), nz];
        }}).sort((a,b) => a[2] - b[2]).forEach(p => {{
          ctx.beginPath(); ctx.arc(p[0], p[1], 4.5, 0, Math.PI * 2);
          ctx.fillStyle = "hsl(" + Math.round(260 - p[3] * 210) + ",72%,45%)"; ctx.fill();
        }});
      }} else if (Array.isArray(SPEC.z) && Array.isArray(SPEC.z[0])) {{
        const nr = SPEC.z.length, nc = SPEC.z[0].length;
        let zlo = Infinity, zhi = -Infinity;
        SPEC.z.forEach(row => row.forEach(v => {{ if (v < zlo) zlo = v; if (v > zhi) zhi = v; }}));
        const quads = [];
        for (let r = 0; r < nr - 1; r++) for (let c = 0; c < nc - 1; c++) {{
          const corners = [[r,c],[r,c+1],[r+1,c+1],[r+1,c]].map(([rr,cc]) => {{
            const nz = (SPEC.z[rr][cc] - zlo) / ((zhi - zlo) || 1);
            return [...proj3(cc / Math.max(1, nc - 1), rr / Math.max(1, nr - 1), nz), nz];
          }});
          quads.push({{ pts: corners, depth: corners.reduce((a,p)=>a+p[2],0)/4, v: corners.reduce((a,p)=>a+p[3],0)/4 }});
        }}
        quads.sort((a,b) => a.depth - b.depth).forEach(q => {{
          ctx.beginPath(); ctx.moveTo(q.pts[0][0], q.pts[0][1]);
          for (let k = 1; k < 4; k++) ctx.lineTo(q.pts[k][0], q.pts[k][1]);
          ctx.closePath();
          if (SPEC.kind !== "wireframe3d") {{ ctx.fillStyle = "hsl(" + Math.round(260 - q.v * 210) + ",72%,52%)"; ctx.fill(); }}
          ctx.strokeStyle = "#1e293b"; ctx.lineWidth = 0.6; ctx.stroke();
        }});
      }}
      statText.textContent = "Interactive 3D Orbit — drag to rotate (azim=" + Math.round(az*180/Math.PI) + "°, elev=" + Math.round(el*180/Math.PI) + "°)";
    }}
    canvas3d.onmousedown = ev => {{ d3 = true; px0 = ev.clientX; py0 = ev.clientY; }};
    window.addEventListener("mousemove", ev => {{ if (!d3) return; az += (ev.clientX - px0) * 0.01; el = Math.max(-1.3, Math.min(1.3, el + (ev.clientY - py0) * 0.01)); px0 = ev.clientX; py0 = ev.clientY; draw3d(); }});
    window.addEventListener("mouseup", () => {{ d3 = false; }});
    draw3d();
  }}
  document.getElementById("btnDlSvg").onclick = () => {{ const s = svgWrap.querySelector("svg"); if (!s) return; const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([s.outerHTML], {{ type: "image/svg+xml" }})); a.download = "chromaplot.svg"; a.click(); }};
  document.getElementById("btnDlPng").onclick = () => {{
    if (IS_3D) {{ const a = document.createElement("a"); a.href = canvas3d.toDataURL("image/png"); a.download = "chromaplot_3d.png"; a.click(); return; }}
    const s = svgWrap.querySelector("svg"); if (!s) return;
    const url = URL.createObjectURL(new Blob([s.outerHTML], {{ type: "image/svg+xml;charset=utf-8" }}));
    const img = new Image();
    img.onload = () => {{ const c = document.createElement("canvas"); c.width = img.width * 2 || 1400; c.height = img.height * 2 || 920; const g = c.getContext("2d"); g.fillStyle = "#ffffff"; g.fillRect(0, 0, c.width, c.height); g.drawImage(img, 0, 0, c.width, c.height); URL.revokeObjectURL(url); const a = document.createElement("a"); a.href = c.toDataURL("image/png"); a.download = "chromaplot.png"; a.click(); }};
    img.src = url;
  }};
}})();
</script>
</body>
</html>
"""
