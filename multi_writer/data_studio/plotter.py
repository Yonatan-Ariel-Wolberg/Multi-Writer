"""
Tableau-Style Dynamic Visual Analytics and Offline Plotting Engine.
Produces publication-grade standalone vector SVG and raster plots with zero external dependencies.
Supports Bar, Line, Scatter, Area, Histogram, Box Plot, Pie/Donut, and Heatmaps.
"""

import math
import html
import os
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass, field
from .dataset import TabularDataset
from .table_exporter import TableExporter


@dataclass
class PlotConfig:
    chart_type: str = "bar"  # 'bar', 'horizontal_bar', 'line', 'area', 'scatter', 'histogram', 'box', 'pie', 'heatmap'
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


class TableauPlotterEngine:
    """
    Tableau-inspired visual analytics plotter.
    Pure offline vector SVG renderer with professional styling and typography.
    """

    PALETTES = {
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
        base = cls.PALETTES.get(palette_name.lower(), cls.PALETTES["tableau10"])
        colors = []
        for i in range(count):
            colors.append(base[i % len(base)])
        return colors

    @classmethod
    def render_svg(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        """Dispatches plot creation based on chart type."""
        c_type = config.chart_type.lower()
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
        else:
            return cls._render_bar_chart(dataset, config)

    # -------------------------------------------------------------
    # 1. Bar Chart
    # -------------------------------------------------------------
    @classmethod
    def _render_bar_chart(cls, dataset: TabularDataset, config: PlotConfig) -> str:
        w, h = config.width, config.height
        margin_left, margin_right = 75, 40
        margin_top, margin_bottom = 55, 65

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
        max_val = max(0.0, max(values)) if values else 1.0
        min_val = min(0.0, min(values)) if values else 0.0
        val_range = (max_val - min_val) if (max_val - min_val) > 0 else 1.0
        zero_y = margin_top + plot_h * (max_val / val_range)

        colors = cls.get_colors(config.palette, len(categories))
        bar_slot = plot_w / len(categories)
        bar_w = max(4, bar_slot * 0.7)

        # SVG Generation
        svg_parts = [cls._svg_header(w, h, config.title)]
        # Background gridlines
        if config.show_grid:
            svg_parts.append(cls._render_y_grid(margin_left, margin_top, plot_w, plot_h, min_val, max_val))

        # Bars
        for idx, (cat, val) in enumerate(zip(categories, values)):
            x = margin_left + idx * bar_slot + (bar_slot - bar_w) / 2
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

            # Bar Label
            if config.show_labels:
                lbl_y = max(margin_top + 10, y - 5) if val >= 0 else min(margin_top + plot_h + 12, y + norm_h + 12)
                svg_parts.append(
                    f'<text x="{x + bar_w/2:.1f}" y="{lbl_y:.1f}" font-size="10" '
                    f'text-anchor="middle" fill="#475569">{val:,.1f}</text>'
                )

            # Category X Label
            lbl_cat = cat if len(cat) <= 12 else cat[:10] + "…"
            rot = ' transform="rotate(-30, ' + f'{x + bar_w/2:.1f}, {margin_top + plot_h + 18})"' if len(cat) > 6 else ""
            svg_parts.append(
                f'<text x="{x + bar_w/2:.1f}" y="{margin_top + plot_h + 18}" font-size="11" '
                f'text-anchor="middle" fill="#64748b"{rot}>{html.escape(lbl_cat)}</text>'
            )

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

        # Binning (Sturges' Rule)
        num_bins = min(20, max(5, int(math.ceil(math.log2(len(nums)) + 1))))
        min_v, max_v = min(nums), max(nums)
        bin_width = (max_v - min_v) / num_bins if (max_v - min_v) > 0 else 1.0

        bins = [0] * num_bins
        for val in nums:
            idx = int((val - min_v) / bin_width)
            if idx >= num_bins:
                idx = num_bins - 1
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
        items = sorted(agg.items(), key=lambda x: x[1], reverse=True)[:8]
        total = sum(v for _, v in items)
        if total <= 0:
            return cls._empty_svg(w, h, "Zero total values for Pie Chart")

        colors = cls.get_colors(config.palette, len(items))
        svg_parts = [cls._svg_header(w, h, config.title)]

        current_angle = 0.0
        for idx, (cat, val) in enumerate(items):
            pct = val / total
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

            col = colors[idx]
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
    # Helper Components
    # -------------------------------------------------------------
    @classmethod
    def _svg_header(cls, w: int, h: int, title: str) -> str:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="100%" height="100%" '
            f'style="background: #ffffff; font-family: -apple-system, BlinkMacSystemFont, \'Segoe UI\', Roboto, Helvetica, Arial, sans-serif;">\n'
            f'<text x="{w/2}" y="28" font-size="15" font-weight="700" fill="#1e293b" text-anchor="middle">{html.escape(title)}</text>'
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
    # Editor Integration Helpers
    # -------------------------------------------------------------
    @classmethod
    def save_plot_svg(cls, svg_content: str, file_path: str):
        """Saves SVG vector plot to filesystem."""
        os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(svg_content)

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
    ) -> str:
        """Generates Overleaf LaTeX figure environment snippet with proper LaTeX escaping."""
        clean_path = image_path.replace('\\', '/')
        svg_note = ""
        if clean_path.lower().endswith(".svg"):
            if prefer_pdf:
                clean_path = clean_path[:-4] + ".pdf"
            else:
                svg_note = "  % Note: convert .svg to .pdf or .png (or use \\includesvg) for pdflatex/Overleaf compatibility\n"
        safe_caption = cls.escape_latex(caption)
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
