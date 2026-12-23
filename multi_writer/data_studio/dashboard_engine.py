"""
Multi-Writer — Reactive Offline KPI Dashboard Engine
======================================================================
Module:       multi_writer.data_studio.dashboard_engine
Layer:        Data Studio
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only

Purpose:
    Provides an offline Superset/Shiny-inspired reactive dashboard model
    (``ReactiveDashboard``, ``KpiCard``, ``ControlSlice``) over ``TabularDataset``.
    Re-evaluates slice filters and dependent KPI targets whenever control values
    change, and renders a self-contained HTML dashboard with zero CDN dependencies.

Key Invariants & Design Notes:
    - All dynamic fields (dashboard title, KPI titles/formatted values/deltas,
      slice names/options, table headers, and cell contents) are sanitized via
      ``html.escape`` to eliminate XSS in rendered HTML dashboards.
    - Slider slice filtering explicitly excludes ``bool`` values before
      ``float()`` coercion because ``bool`` subclasses ``int`` in Python.
    - Pure-Python rendering embeds inline CSS and previews up to 20 filtered rows
      so generated HTML files work identically in offline browsers and Qt views.
"""

import html
import json
import math
from typing import List, Dict, Any, Optional, Callable, Union
from ..core.logging_utils import get_logger, log_suppressed
from .dataset import TabularDataset

_logger = get_logger("data_studio.dashboard_engine")


def _safe_json_for_script(obj: Any) -> str:
    """Serializes JSON safely for inline <script> embedding without HTML/tag breakouts."""
    raw = json.dumps(obj, ensure_ascii=True, default=str)
    return (
        raw.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


class KpiCard:
    """Represents an interactive KPI metric card with target, trend delta, and status."""
    def __init__(self, title: str, calculation: Callable[[TabularDataset], float],
                 target: Optional[float] = None, format_pattern: str = "{:,.1f}",
                 invert_trend: bool = False):
        self.title: str = title
        self.calculation: Callable[[TabularDataset], float] = calculation
        self.target: Optional[float] = target
        self.format_pattern: str = format_pattern
        self.invert_trend: bool = invert_trend
        self.current_value: float = 0.0
        self.delta_percent: float = 0.0
        self.status: str = "neutral"  # 'positive', 'negative', 'neutral'

    def recalculate(self, dataset: TabularDataset):
        try:
            self.current_value = float(self.calculation(dataset))
        except Exception:
            self.current_value = 0.0

        if self.target is not None and self.target != 0:
            # Divide by abs(target) so delta sign stays intuitive even for negative targets.
            self.delta_percent = round(((self.current_value - self.target) / abs(self.target)) * 100.0, 1)
            is_better = self.current_value >= self.target
            if self.invert_trend:
                # For lower-is-better KPIs (e.g. error rate, latency), invert polarity.
                is_better = not is_better
            self.status = "positive" if is_better else "negative"
        else:
            self.delta_percent = 0.0
            self.status = "neutral"

    def formatted_value(self) -> str:
        try:
            return self.format_pattern.format(self.current_value)
        except Exception:
            return str(round(self.current_value, 2))


class ControlSlice:
    """Represents an interactive filtering slice (dropdown, range slider, toggle)."""
    def __init__(self, name: str, slice_type: str, column: str,
                 current_value: Any = None, options: Optional[List[Any]] = None,
                 min_val: float = 0.0, max_val: float = 100.0):
        self.name: str = name
        self.slice_type: str = slice_type  # 'dropdown', 'slider', 'toggle'
        self.column: str = column
        self.current_value: Any = current_value
        self.options: List[Any] = options or []
        self.min_val: float = min_val
        self.max_val: float = max_val


class ReactiveDashboard:
    """
    Reactive dashboard combining KPI cards, control slices, and tabular data.
    Auto-updates dependent metric cards and slices upon user filter changes.
    """
    def __init__(self, name: str = "Executive Dashboard", base_dataset: Optional[TabularDataset] = None):
        self.name: str = name
        self.base_dataset: TabularDataset = base_dataset or TabularDataset(name="Data", columns=[], rows=[])
        self.filtered_dataset: TabularDataset = self.base_dataset
        self.kpi_cards: List[KpiCard] = []
        self.slices: List[ControlSlice] = []

    def add_kpi(self, title: str, calculation: Callable[[TabularDataset], float],
                target: Optional[float] = None, format_pattern: str = "{:,.1f}",
                invert_trend: bool = False) -> KpiCard:
        card = KpiCard(title, calculation, target, format_pattern, invert_trend)
        self.kpi_cards.append(card)
        card.recalculate(self.filtered_dataset)
        return card

    def add_slice(self, name: str, slice_type: str, column: str,
                  current_value: Any = None, options: Optional[List[Any]] = None,
                  min_val: float = 0.0, max_val: float = 100.0) -> ControlSlice:
        if options is None and column in self.base_dataset.columns:
            # Extract unique non-null values safely across mixed types
            col_idx = self.base_dataset.columns.index(column)
            uniq_raw = set(
                row[col_idx]
                for row in self.base_dataset.rows
                if col_idx < len(row) and row[col_idx] is not None
            )
            # Sort via str(v) because columns can contain mixed int/float/str values
            # that raise TypeError under direct '<' comparison in Python 3.
            uniq = sorted(uniq_raw, key=lambda v: str(v))
            options = ["(All)"] + uniq
            if current_value is None and options:
                current_value = options[0]

        slice_obj = ControlSlice(name, slice_type, column, current_value, options, min_val, max_val)
        self.slices.append(slice_obj)
        return slice_obj

    def set_slice_value(self, slice_name: str, value: Any):
        """Sets slice filter value and triggers reactive recalculation."""
        for s in self.slices:
            if s.name == slice_name:
                s.current_value = value
                break
        self._recalculate()

    def _recalculate(self):
        """Re-filters dataset through all active slices and updates KPI cards."""
        rows = list(self.base_dataset.rows)
        cols = list(self.base_dataset.columns)

        for s in self.slices:
            if s.column not in cols:
                continue
            col_idx = cols.index(s.column)
            if s.slice_type == "dropdown":
                if s.current_value and s.current_value != "(All)":
                    rows = [r for r in rows if col_idx < len(r) and str(r[col_idx]) == str(s.current_value)]
            elif s.slice_type == "slider":
                if s.current_value is not None:
                    try:
                        thresh = float(s.current_value)
                    except (ValueError, TypeError):
                        continue
                    filtered_rows = []
                    for r in rows:
                        # Exclude bool before float() because Python's bool subclasses int (True -> 1.0).
                        if col_idx < len(r) and r[col_idx] is not None and not isinstance(r[col_idx], bool):
                            try:
                                if float(r[col_idx]) >= thresh:
                                    filtered_rows.append(r)
                            except (ValueError, TypeError) as exc:
                                log_suppressed(_logger, f"Skipping non-numeric slider value in column '{s.column}'", exc)
                    rows = filtered_rows
            elif s.slice_type == "toggle":
                if s.current_value is not None:
                    want = bool(s.current_value)
                    # Normalize common CSV/Excel string boolean tokens alongside Python bools.
                    truthy = ("true", "1", "yes")
                    falsy = ("false", "0", "no")
                    rows = [
                        r for r in rows
                        if col_idx < len(r) and r[col_idx] is not None
                        and str(r[col_idx]).strip().lower() in (truthy if want else falsy)
                    ]

        self.filtered_dataset = TabularDataset(name=self.base_dataset.name, columns=cols, rows=rows)
        for card in self.kpi_cards:
            card.recalculate(self.filtered_dataset)

    def _infer_kpi_js_spec(self, card: KpiCard) -> Dict[str, Any]:
        """Infers live client-side aggregation metadata (count/mean/sum/min/max) for a KPI card."""
        title_low = str(card.title or "").strip().lower()
        cols = list(self.base_dataset.columns)
        agg = "count"
        col_idx = -1

        if any(k in title_low for k in ("record", "count", "rows")):
            agg = "count"
        else:
            if any(k in title_low for k in ("mean", "avg", "average")):
                agg = "mean"
            elif any(k in title_low for k in ("sum", "total")):
                agg = "sum"
            elif "min" in title_low:
                agg = "min"
            elif "max" in title_low:
                agg = "max"
            else:
                agg = "sum"

            for ci, col_name in enumerate(cols):
                if col_name and col_name.lower() in title_low:
                    col_idx = ci
                    break
            if col_idx < 0:
                for ci, col_name in enumerate(cols):
                    if self.base_dataset.col_types.get(col_name) == "numeric":
                        col_idx = ci
                        break
            if col_idx < 0:
                agg = "count"

        return {
            "title": str(card.title),
            "agg": agg,
            "col_idx": col_idx,
            "target": card.target,
            "invert_trend": bool(card.invert_trend),
            "initial_formatted": str(card.formatted_value()),
            "initial_value": card.current_value if math.isfinite(card.current_value) else 0.0,
            "is_currency": "$" in str(card.format_pattern),
            "is_percent": "%" in str(card.format_pattern),
            "decimals": 0 if ",.0f" in str(card.format_pattern) else (2 if ",.2f" in str(card.format_pattern) else 1),
        }

    def render_html_dashboard(self) -> str:
        """
        Renders a 100% offline, responsive, interactive HTML dashboard with KPI cards,
        live dropdown/slider/toggle controls, filtered table, and inline SVG chart.
        """
        cards_html = []
        kpi_specs = []
        for idx, card in enumerate(self.kpi_cards):
            delta_prefix = "+" if card.delta_percent > 0 else ""
            delta_color = "#10b981" if card.status == "positive" else ("#ef4444" if card.status == "negative" else "#64748b")
            arrow = "▲" if card.delta_percent > 0 else ("▼" if card.delta_percent < 0 else "—")
            target_str = f"Target: {card.target:,.1f}" if card.target is not None else ""
            kpi_specs.append(self._infer_kpi_js_spec(card))

            # Escape every interpolated field (including formatted_value, which can
            # inherit untrusted markup from custom format_pattern strings) to block XSS.
            cards_html.append(f"""
            <div class="mw-kpi-card" data-kpi-idx="{idx}" style="background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 20px; min-width: 200px; flex: 1;">
                <div style="color: #94a3b8; font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 8px;">
                    {html.escape(str(card.title))}
                </div>
                <div class="mw-kpi-val" style="color: #f8fafc; font-size: 26px; font-weight: 700; margin-bottom: 6px;">
                    {html.escape(str(card.formatted_value()))}
                </div>
                <div style="display: flex; align-items: center; justify-content: space-between; font-size: 11px;">
                    <span class="mw-kpi-delta" style="color: {delta_color}; font-weight: 600;">
                        {arrow} {delta_prefix}{html.escape(str(card.delta_percent))}%
                    </span>
                    <span style="color: #64748b;">{html.escape(target_str)}</span>
                </div>
            </div>
            """)

        slices_html = []
        slices_meta = []
        cols = list(self.base_dataset.columns)
        for s_idx, s in enumerate(self.slices):
            col_idx = cols.index(s.column) if s.column in cols else -1
            slices_meta.append({
                "idx": s_idx,
                "name": str(s.name),
                "type": str(s.slice_type),
                "column": str(s.column),
                "col_idx": col_idx,
                "current_value": s.current_value,
                "min_val": float(s.min_val),
                "max_val": float(s.max_val),
            })
            if s.slice_type == "dropdown":
                opts_html = "".join(
                    f'<option value="{html.escape(str(opt))}"{" selected" if str(opt) == str(s.current_value) else ""}>'
                    f'{html.escape(str(opt))}</option>'
                    for opt in s.options
                )
                slices_html.append(f"""
                <div style="display: flex; flex-direction: column; gap: 4px;">
                    <label style="color: #94a3b8; font-size: 11px; font-weight: 600;">{html.escape(s.name)}</label>
                    <select class="mw-slice-control" data-slice-idx="{s_idx}" data-slice-type="dropdown" data-col-idx="{col_idx}" style="background: #0f172a; color: #f8fafc; border: 1px solid #334155; border-radius: 6px; padding: 6px 10px; font-size: 12px;">
                        {opts_html}
                    </select>
                </div>
                """)
            elif s.slice_type == "slider":
                cur_v = s.min_val if s.current_value is None else float(s.current_value)
                span = max(1e-6, float(s.max_val) - float(s.min_val))
                step = 1 if span >= 20 else round(span / 100.0, 4) or 0.01
                slices_html.append(f"""
                <div style="display: flex; flex-direction: column; gap: 4px; min-width: 170px;">
                    <label style="color: #94a3b8; font-size: 11px; font-weight: 600;">
                        {html.escape(s.name)} (&ge; <span id="mw-slider-val-{s_idx}">{cur_v:g}</span>)
                    </label>
                    <input type="range" class="mw-slice-control" data-slice-idx="{s_idx}" data-slice-type="slider" data-col-idx="{col_idx}" min="{float(s.min_val):g}" max="{float(s.max_val):g}" step="{step:g}" value="{cur_v:g}" style="accent-color: #6366f1; cursor: pointer;" />
                </div>
                """)
            elif s.slice_type == "toggle":
                checked_attr = " checked" if bool(s.current_value) else ""
                active_mode = "strict" if s.current_value is not None else "opt"
                slices_html.append(f"""
                <div style="display: flex; align-items: center; gap: 8px; padding-top: 14px;">
                    <label style="display: inline-flex; align-items: center; gap: 6px; color: #cbd5e1; font-size: 12px; font-weight: 600; cursor: pointer;">
                        <input type="checkbox" class="mw-slice-control" data-slice-idx="{s_idx}" data-slice-type="toggle" data-col-idx="{col_idx}" data-toggle-mode="{active_mode}"{checked_attr} style="accent-color: #10b981; width: 15px; height: 15px; cursor: pointer;" />
                        <span>{html.escape(s.name)}</span>
                    </label>
                </div>
                """)

        # Identify first numeric & first categorical column for the live inline SVG chart
        chart_cat_idx = next(
            (i for i, c in enumerate(cols) if self.base_dataset.col_types.get(c) != "numeric"),
            0 if cols else -1,
        )
        chart_num_idx = next(
            (i for i, c in enumerate(cols) if self.base_dataset.col_types.get(c) == "numeric"),
            -1,
        )

        # Embed base dataset safely (capped at 5,000 rows to keep standalone HTML lightweight)
        embedded_payload = _safe_json_for_script({
            "columns": cols,
            "rows": [
                [
                    (None if (isinstance(v, float) and not math.isfinite(v)) else v)
                    for v in row
                ]
                for row in self.base_dataset.rows[:5000]
            ],
            "kpis": kpi_specs,
            "slices": slices_meta,
            "chart": {"cat_idx": chart_cat_idx, "num_idx": chart_num_idx},
        })

        return f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>{html.escape(self.name)} - Multi-Writer Superset Dashboard</title>
    <style>
        body {{
            background: #0b1120;
            color: #f8fafc;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            margin: 0;
            padding: 24px;
        }}
        .header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid #1e293b;
            padding-bottom: 16px;
            margin-bottom: 24px;
        }}
        .kpi-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
            gap: 16px;
            margin-bottom: 24px;
        }}
        .slices-bar {{
            display: flex;
            flex-wrap: wrap;
            gap: 16px;
            background: #1e293b;
            padding: 14px 20px;
            border-radius: 10px;
            margin-bottom: 24px;
            align-items: center;
            border: 1px solid #334155;
        }}
        .chart-card {{
            background: #1e293b;
            border: 1px solid #334155;
            border-radius: 12px;
            padding: 16px 20px;
            margin-bottom: 24px;
        }}
        .data-table {{
            width: 100%;
            border-collapse: collapse;
            font-size: 12px;
            background: #1e293b;
            border-radius: 8px;
            overflow: hidden;
            border: 1px solid #334155;
        }}
        .data-table th, .data-table td {{
            padding: 10px 14px;
            text-align: left;
            border-bottom: 1px solid #334155;
        }}
        .data-table th {{
            background: #0f172a;
            color: #94a3b8;
            font-weight: 600;
        }}
        .data-table tr:hover {{
            background: #243248;
        }}
    </style>
</head>
<body>
    <div class="header">
        <h2 style="margin: 0; font-size: 20px;">{html.escape(self.name)}</h2>
        <span style="font-size: 12px; color: #64748b;">Multi-Writer Reactive Engine • Pure-Python Offline</span>
    </div>

    <div class="slices-bar">
        <span style="color: #6366f1; font-weight: 700; font-size: 12px;">FILTERS:</span>
        {"".join(slices_html) if slices_html else '<span style="color: #64748b; font-size: 12px;">No active slices configured</span>'}
    </div>

    <div class="kpi-grid">
        {"".join(cards_html)}
    </div>

    <div class="chart-card" id="mw-chart-card" style="display: {"block" if chart_num_idx >= 0 else "none"};">
        <h4 style="margin: 0 0 10px 0; font-size: 14px; color: #cbd5e1;">Live Filtered Distribution</h4>
        <div id="mw-live-chart"></div>
    </div>

    <div style="background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 20px;">
        <h4 id="mw-records-heading" style="margin: 0 0 12px 0; font-size: 14px; color: #cbd5e1;">Filtered Data View ({len(self.filtered_dataset.rows)} records)</h4>
        <div style="overflow-x: auto;">
            <table class="data-table">
                <thead>
                    <tr>{"".join(f"<th>{html.escape(str(c))}</th>" for c in self.filtered_dataset.columns)}</tr>
                </thead>
                <tbody id="mw-table-body">
                    {"".join(f"<tr>{''.join(f'<td>{html.escape(str(v))}</td>' for v in row)}</tr>" for row in self.filtered_dataset.rows[:20])}
                </tbody>
            </table>
        </div>
    </div>
    <script>
    (function() {{
        const DATA = {embedded_payload};
        const controls = Array.prototype.slice.call(document.querySelectorAll('.mw-slice-control'));
        const tbody = document.getElementById('mw-table-body');
        const heading = document.getElementById('mw-records-heading');
        const chartHost = document.getElementById('mw-live-chart');

        function toNum(v) {{
            if (v === null || v === undefined || typeof v === 'boolean' || v === '') return NaN;
            return Number(String(v).replace(/,/g, ''));
        }}

        function fmtNum(val, spec) {{
            const dec = spec.decimals || 0;
            const fixed = Number(val || 0).toLocaleString(undefined, {{
                minimumFractionDigits: dec,
                maximumFractionDigits: dec
            }});
            if (spec.is_currency) return '$' + fixed;
            if (spec.is_percent) return fixed + '%';
            return fixed;
        }}

        function renderChart(rows) {{
            if (!chartHost || DATA.chart.num_idx < 0) return;
            const ci = DATA.chart.cat_idx;
            const ni = DATA.chart.num_idx;
            const groups = {{}};
            const order = [];
            rows.forEach(function(r) {{
                const key = (ci >= 0 && ci < r.length && r[ci] !== null && r[ci] !== undefined) ? String(r[ci]) : 'All';
                const num = (ni < r.length) ? toNum(r[ni]) : NaN;
                if (!Number.isFinite(num)) return;
                if (!(key in groups)) {{
                    groups[key] = 0;
                    order.push(key);
                }}
                groups[key] += num;
            }});
            while (chartHost.firstChild) chartHost.removeChild(chartHost.firstChild);
            if (!order.length) {{
                const msg = document.createElement('div');
                msg.style.color = '#64748b';
                msg.style.fontSize = '12px';
                msg.textContent = 'No numeric rows match active filters.';
                chartHost.appendChild(msg);
                return;
            }}
            const keys = order.slice(0, 12);
            const vals = keys.map(function(k) {{ return groups[k]; }});
            const maxVal = Math.max.apply(null, vals.map(Math.abs).concat([1e-6]));
            const W = 640, H = 190, padL = 42, padB = 30, padT = 18, padR = 16;
            const pw = W - padL - padR, ph = H - padT - padB;
            const ns = 'http://www.w3.org/2000/svg';
            const svg = document.createElementNS(ns, 'svg');
            svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
            svg.setAttribute('width', '100%');
            svg.setAttribute('height', String(H));
            const palette = ['#6366f1', '#06b6d4', '#10b981', '#f59e0b', '#f43f5e', '#8b5cf6'];
            const slot = pw / keys.length;
            const bw = Math.max(8, slot * 0.65);
            keys.forEach(function(k, idx) {{
                const v = vals[idx];
                const bh = Math.max(2, (Math.abs(v) / maxVal) * ph);
                const x = padL + idx * slot + (slot - bw) / 2;
                const y = padT + ph - bh;
                const rect = document.createElementNS(ns, 'rect');
                rect.setAttribute('x', x.toFixed(1));
                rect.setAttribute('y', y.toFixed(1));
                rect.setAttribute('width', bw.toFixed(1));
                rect.setAttribute('height', bh.toFixed(1));
                rect.setAttribute('rx', '3');
                rect.setAttribute('fill', palette[idx % palette.length]);
                svg.appendChild(rect);
                const lbl = document.createElementNS(ns, 'text');
                lbl.setAttribute('x', (x + bw / 2).toFixed(1));
                lbl.setAttribute('y', String(H - 8));
                lbl.setAttribute('text-anchor', 'middle');
                lbl.setAttribute('fill', '#94a3b8');
                lbl.setAttribute('font-size', '10');
                lbl.textContent = k.length > 10 ? k.slice(0, 9) + '…' : k;
                svg.appendChild(lbl);
            }});
            chartHost.appendChild(svg);
        }}

        function applyFilters() {{
            let filtered = DATA.rows.slice();
            controls.forEach(function(ctrl) {{
                const stype = ctrl.getAttribute('data-slice-type');
                const colIdx = parseInt(ctrl.getAttribute('data-col-idx'), 10);
                const sIdx = ctrl.getAttribute('data-slice-idx');
                if (isNaN(colIdx) || colIdx < 0) return;
                if (stype === 'dropdown') {{
                    const val = ctrl.value;
                    if (val && val !== '(All)') {{
                        filtered = filtered.filter(function(r) {{
                            return colIdx < r.length && String(r[colIdx]) === val;
                        }});
                    }}
                }} else if (stype === 'slider') {{
                    const thresh = parseFloat(ctrl.value);
                    const badge = document.getElementById('mw-slider-val-' + sIdx);
                    if (badge) badge.textContent = String(thresh);
                    if (!isNaN(thresh)) {{
                        filtered = filtered.filter(function(r) {{
                            if (colIdx >= r.length) return false;
                            const num = toNum(r[colIdx]);
                            return Number.isFinite(num) && num >= thresh;
                        }});
                    }}
                }} else if (stype === 'toggle') {{
                    const want = Boolean(ctrl.checked);
                    const mode = ctrl.getAttribute('data-toggle-mode');
                    if (want || mode === 'strict') {{
                        const truthy = ['true', '1', 'yes'];
                        const falsy = ['false', '0', 'no'];
                        const allowed = want ? truthy : falsy;
                        filtered = filtered.filter(function(r) {{
                            if (colIdx >= r.length || r[colIdx] === null || r[colIdx] === undefined) return false;
                            return allowed.indexOf(String(r[colIdx]).trim().toLowerCase()) !== -1;
                        }});
                    }}
                }}
            }});

            if (heading) {{
                heading.textContent = 'Filtered Data View (' + filtered.length + ' records)';
            }}
            if (tbody) {{
                while (tbody.firstChild) tbody.removeChild(tbody.firstChild);
                filtered.slice(0, 20).forEach(function(row) {{
                    const tr = document.createElement('tr');
                    row.forEach(function(cell) {{
                        const td = document.createElement('td');
                        td.textContent = (cell === null || cell === undefined) ? '' : String(cell);
                        tr.appendChild(td);
                    }});
                    tbody.appendChild(tr);
                }});
            }}

            const kpiCards = document.querySelectorAll('.mw-kpi-card');
            kpiCards.forEach(function(el) {{
                const kIdx = parseInt(el.getAttribute('data-kpi-idx'), 10);
                const spec = DATA.kpis[kIdx];
                if (!spec) return;
                let val = 0;
                if (spec.agg === 'count') {{
                    val = filtered.length;
                }} else {{
                    const nums = filtered
                        .map(function(r) {{ return spec.col_idx < r.length ? toNum(r[spec.col_idx]) : NaN; }})
                        .filter(Number.isFinite);
                    if (nums.length) {{
                        if (spec.agg === 'sum') val = nums.reduce(function(a, b) {{ return a + b; }}, 0);
                        else if (spec.agg === 'mean') val = nums.reduce(function(a, b) {{ return a + b; }}, 0) / nums.length;
                        else if (spec.agg === 'min') val = Math.min.apply(null, nums);
                        else if (spec.agg === 'max') val = Math.max.apply(null, nums);
                    }}
                }}
                const valEl = el.querySelector('.mw-kpi-val');
                if (valEl) valEl.textContent = fmtNum(val, spec);
                const deltaEl = el.querySelector('.mw-kpi-delta');
                if (deltaEl && spec.target !== null && spec.target !== undefined && spec.target !== 0) {{
                    const pct = Math.round(((val - spec.target) / Math.abs(spec.target)) * 1000) / 10;
                    let better = val >= spec.target;
                    if (spec.invert_trend) better = !better;
                    deltaEl.style.color = better ? '#10b981' : '#ef4444';
                    const arrow = pct > 0 ? '▲' : (pct < 0 ? '▼' : '—');
                    deltaEl.textContent = arrow + ' ' + (pct > 0 ? '+' : '') + pct + '%';
                }}
            }});

            renderChart(filtered);
        }}

        controls.forEach(function(ctrl) {{
            ctrl.addEventListener('input', applyFilters);
            ctrl.addEventListener('change', applyFilters);
        }});
        renderChart(DATA.rows);
    }})();
    </script>
</body>
</html>
"""
