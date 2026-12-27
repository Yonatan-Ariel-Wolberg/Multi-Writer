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
)

_OKABE_ITO = [
    "#0072B2", "#E69F00", "#009E73", "#D55E00",
    "#56B4E9", "#CC79A7", "#F0E442", "#000000",
]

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


def is_advanced_chart_spec(spec: Dict[str, Any]) -> bool:
    """Return True if a declarative JSON chart spec targets an advanced engine, broken axis, or universal cross-chart layer."""
    if spec.get("panels"):
        return False
    kind = str(spec.get("kind") or spec.get("chart_type") or "").strip().lower().replace("-", "_")
    if kind in ADVANCED_CHART_KINDS:
        return True
    if spec.get("broken_y") is not None:
        return True
    if any(spec.get(k) is not None for k in UNIVERSAL_PIPELINE_KEYS):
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
    m = {"circle": "o", "o": "o", "square": "s", "s": "s", "triangle": "^", "^": "^", "diamond": "D", "d": "D", "cross": "x", "x": "x", "none": ""}
    return m.get(str(mk or "").strip().lower(), "o")


def apply_universal_plot_layers(fig: Any, ax: Any, spec: Dict[str, Any], *, is_cartesian: bool = True, is_datetime_x: bool = False) -> None:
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
                    ax.text(0.5 * (lo_r + hi_r), ax.get_ylim()[1], lbl, ha="center", va="top", fontsize=8.5, fontweight="bold", color=col)
            else:
                ax.axhspan(lo_r, hi_r, color=col, alpha=alpha, zorder=0)
                if lbl:
                    ax.text(ax.get_xlim()[1], hi_r, f" {lbl}", ha="right", va="top", fontsize=8.5, fontweight="bold", color=col)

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
            lbl = str(ref.get("label") or "").strip()
            if ax_r in ("diag", "diagonal", "identity"):
                sl = float(ref.get("slope", 1.0))
                ic = float(ref.get("intercept", 0.0))
                xd = np.linspace(xlo_ax, xhi_ax, 20)
                ax.plot(xd, sl * xd + ic, color=col, linestyle=ls, linewidth=1.3, zorder=3)
                if lbl:
                    ax.text(xhi_ax, sl * xhi_ax + ic, f" {lbl}", ha="right", va="bottom", fontsize=8.5, fontweight="bold", color=col)
            elif ax_r == "x":
                xv = float(ref.get("value", 0.0))
                ax.axvline(xv, color=col, linestyle=ls, linewidth=1.3, zorder=3)
                if lbl:
                    ax.text(xv, yhi_ax, f" {lbl}", ha="left", va="top", fontsize=8.5, fontweight="bold", color=col)
            else:
                yv = float(ref.get("value", 0.0))
                ax.axhline(yv, color=col, linestyle=ls, linewidth=1.3, zorder=3)
                if lbl:
                    ax.text(xhi_ax, yv, f"{lbl} ", ha="right", va="bottom", fontsize=8.5, fontweight="bold", color=col)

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

        # Auto-repelled annotations (25 deterministic pairwise bounding-box repulsion passes)
        anns = [a for a in list(spec.get("annotations") or []) if isinstance(a, dict) and str(a.get("text") or "").strip()]
        if anns:
            xspan = max(1e-9, xhi_ax - xlo_ax)
            yspan = max(1e-9, yhi_ax - ylo_ax)
            nodes: List[List[Any]] = []
            for a in anns:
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
                    fontsize=8.8, fontweight="bold", color="#0F172A",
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
        if handles and lpos != "none":
            if lpos == "top":
                ax.legend(frameon=False, loc="lower center", bbox_to_anchor=(0.5, 1.02), ncol=min(4, len(handles)), fontsize=8.5)
            elif lpos == "bottom":
                ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=min(4, len(handles)), fontsize=8.5)
            elif lpos == "right":
                ax.legend(frameon=False, loc="center left", bbox_to_anchor=(1.02, 0.5), fontsize=8.5)
            elif lpos == "left":
                ax.legend(frameon=False, loc="upper left", fontsize=8.5)
            else:
                ax.legend(frameon=False, loc="best", fontsize=8.5)

    # Subtitle & Footnote / Caption across ALL chart kinds
    subtitle = str(spec.get("subtitle") or "").strip()
    if subtitle:
        is_top_leg = str(spec.get("legend_position") or "").strip().lower() == "top"
        fig.suptitle(str(spec.get("title") or ""), fontsize=12.5, fontweight="bold", y=0.995 if is_top_leg else 0.99)
        ax.set_title(subtitle, fontsize=9.2, color="#475569", fontweight="normal", pad=20 if is_top_leg else 8)
    footnote = str(spec.get("footnote") or spec.get("caption") or "").strip()
    if footnote:
        fig.text(0.02, 0.005, footnote, fontsize=8.2, style="italic", color="#475569", ha="left", va="bottom")


def _render_universal_cartesian(fig: Any, spec: Dict[str, Any], kind: str) -> None:
    """Render any 2D Cartesian chart (bar, grouped_bar, line, scatter, area, histogram, violin, box, lollipop)
    through the unified cross-chart pipeline (scales, formatters, redundant encodings, overlays, inset_zoom)."""
    ax = fig.add_subplot(111)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(True, axis="y", linestyle="--", alpha=0.35, color="#CBD5E1")
    title = str(spec.get("title") or "").strip()
    if title and not spec.get("subtitle"):
        ax.set_title(title, fontsize=12, fontweight="bold", pad=10)
    if spec.get("x_label"):
        ax.set_xlabel(str(spec["x_label"]), fontsize=10)
    if spec.get("y_label"):
        ax.set_ylabel(str(spec["y_label"]), fontsize=10)

    is_dt_x = False
    top_hatches = [str(h) for h in (spec.get("hatches") or [])]
    top_hatch = str(spec.get("hatch") or "")
    top_ls = str(spec.get("linestyle") or "solid")
    top_mk = str(spec.get("marker") or "circle")

    if kind in ("bar", "grouped_bar", "horizontal_bar", "hbar"):
        cats = [str(c) for c in (spec.get("categories") or [])]
        series_raw = list(spec.get("series") or [])
        if not series_raw and spec.get("values") is not None:
            series_raw = [{"name": "Value", "values": spec["values"], "yerr_low": spec.get("yerr_low"), "yerr_high": spec.get("yerr_high"), "y_err": spec.get("error_bars")}]
        n_s = max(1, len(series_raw))
        n_c = max(len(cats), max((len(s.get("values") or s.get("y") or []) for s in series_raw), default=1))
        if not cats:
            cats = [f"Item {i + 1}" for i in range(n_c)]
        x_idx = np.arange(n_c, dtype=float)
        width = 0.78 / n_s
        for si, s in enumerate(series_raw):
            vals = _validate_finite_array(s.get("values") if s.get("values") is not None else (s.get("y") or []), "values")
            col = _OKABE_ITO[si % len(_OKABE_ITO)]
            offs = x_idx + (si - (n_s - 1) * 0.5) * width
            lbl = str(s.get("name") or f"Series {si + 1}") if n_s > 1 else None
            ht = str(s.get("hatch") or top_hatch)
            bars = ax.bar(offs, vals, width=width * 0.92, color=col, edgecolor="#FFFFFF", linewidth=0.8, label=lbl, zorder=3)
            for bi, bar in enumerate(bars):
                bh = top_hatches[bi] if (n_s == 1 and bi < len(top_hatches)) else ht
                if bh:
                    bar.set_hatch(bh)
            ylo = s.get("yerr_low")
            yhi = s.get("yerr_high")
            ysym = s.get("y_err") if isinstance(s.get("y_err"), list) else (s.get("yerr") if isinstance(s.get("yerr"), list) else None)
            if ylo is not None and yhi is not None:
                ax.errorbar(offs, vals, yerr=[ylo, yhi], fmt="none", ecolor="#1E293B", elinewidth=1.2, capsize=3.5, zorder=5)
            elif ysym is not None and len(ysym) == len(vals):
                ax.errorbar(offs, vals, yerr=ysym, fmt="none", ecolor="#1E293B", elinewidth=1.2, capsize=3.5, zorder=5)
        ax.set_xticks(x_idx)
        ax.set_xticklabels(cats)
    elif kind in ("violin", "box", "box_jitter", "raincloud"):
        groups = list(spec.get("groups") or [])
        data = [_validate_finite_array(g.get("values") or [], "group_values") for g in groups]
        labels_g = [str(g.get("label") or g.get("name") or f"G{i + 1}") for i, g in enumerate(groups)]
        pos = np.arange(len(data), dtype=float)
        if kind in ("violin", "raincloud"):
            parts = ax.violinplot(data, positions=pos, showmeans=False, showmedians=True)
            for bi, body in enumerate(parts["bodies"]):
                body.set_facecolor(_OKABE_ITO[bi % len(_OKABE_ITO)])
                body.set_alpha(0.55)
        if kind in ("box", "box_jitter", "raincloud"):
            ax.boxplot(data, positions=pos, widths=0.22, patch_artist=True)
        ax.set_xticks(pos)
        ax.set_xticklabels(labels_g)
    elif kind in ("histogram", "hist"):
        vals = _validate_finite_array(spec.get("values") or spec.get("x") or [], "values")
        bins = max(3, min(100, int(spec.get("bins", 15))))
        ax.hist(vals, bins=bins, color=_OKABE_ITO[0], alpha=0.82, edgecolor="#FFFFFF", hatch=top_hatch or None)
    else:
        series_raw = list(spec.get("series") or [])
        if not series_raw and spec.get("y") is not None:
            series_raw = [{"name": "Series 1", "x": spec.get("x"), "y": spec["y"]}]
        default_mks = ["o", "s", "^", "D", "x"]
        for si, s in enumerate(series_raw):
            ys = _validate_finite_array(s.get("y") if s.get("y") is not None else (s.get("values") or []), "y")
            if s.get("x") is not None:
                xs, dt_flag = _parse_x_values(s["x"])
                is_dt_x = is_dt_x or dt_flag
            else:
                xs = np.arange(len(ys), dtype=float)
            col = _OKABE_ITO[si % len(_OKABE_ITO)]
            ls = _normalize_linestyle(str(s.get("linestyle") or top_ls))
            mk = _normalize_marker(str(s.get("marker") or (top_mk if spec.get("marker") else default_mks[si % len(default_mks)])))
            lbl = str(s.get("name") or f"Series {si + 1}")
            if kind == "scatter":
                ax.scatter(xs, ys, color=col, marker=mk or "o", s=44, alpha=0.88, edgecolors="#FFFFFF", linewidths=0.5, label=lbl, zorder=3)
            elif kind in ("area", "stacked_area"):
                ax.fill_between(xs, 0.0, ys, color=col, alpha=0.32, zorder=2)
                ax.plot(xs, ys, color=col, linestyle=ls, linewidth=2.0, label=lbl, zorder=3)
            else:
                ax.plot(xs, ys, color=col, linestyle=ls, marker=mk or None, markersize=5.0, linewidth=2.0, label=lbl, zorder=3)
            ylo = s.get("yerr_low")
            yhi = s.get("yerr_high")
            ysym = s.get("y_err")
            if ylo is not None and yhi is not None:
                ax.errorbar(xs, ys, yerr=[ylo, yhi], fmt="none", ecolor=col, elinewidth=1.2, capsize=3.0, zorder=4)
            elif isinstance(ysym, list) and len(ysym) == len(ys):
                ax.errorbar(xs, ys, yerr=ysym, fmt="none", ecolor=col, elinewidth=1.2, capsize=3.0, zorder=4)

    apply_universal_plot_layers(fig, ax, spec, is_cartesian=True, is_datetime_x=is_dt_x)


def inject_svg_accessibility(svg_text: str, spec: Dict[str, Any]) -> str:
    """Inject ARIA role='img', aria-labelledby, <title>, and <desc> into exported SVG XML."""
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
    if kind not in ADVANCED_CHART_KINDS and spec.get("broken_y") is not None:
        kind = "broken_axis"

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
            if kind in ("scatter3d", "surface3d", "wireframe3d", "mesh3d"):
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
