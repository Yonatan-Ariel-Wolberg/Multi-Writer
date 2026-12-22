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
from typing import List, Dict, Any, Optional, Callable, Union
from .dataset import TabularDataset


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
                            except (ValueError, TypeError):
                                pass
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

    def render_html_dashboard(self) -> str:
        """
        Renders a 100% offline, responsive HTML dashboard with KPI cards and interactive controls.
        """
        cards_html = []
        for card in self.kpi_cards:
            delta_prefix = "+" if card.delta_percent > 0 else ""
            delta_color = "#10b981" if card.status == "positive" else ("#ef4444" if card.status == "negative" else "#64748b")
            arrow = "▲" if card.delta_percent > 0 else ("▼" if card.delta_percent < 0 else "—")
            target_str = f"Target: {card.target:,.1f}" if card.target is not None else ""

            # Escape every interpolated field (including formatted_value, which can
            # inherit untrusted markup from custom format_pattern strings) to block XSS.
            cards_html.append(f"""
            <div style="background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 20px; min-width: 200px; flex: 1;">
                <div style="color: #94a3b8; font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 8px;">
                    {html.escape(str(card.title))}
                </div>
                <div style="color: #f8fafc; font-size: 26px; font-weight: 700; margin-bottom: 6px;">
                    {html.escape(str(card.formatted_value()))}
                </div>
                <div style="display: flex; align-items: center; justify-content: space-between; font-size: 11px;">
                    <span style="color: {delta_color}; font-weight: 600;">
                        {arrow} {delta_prefix}{html.escape(str(card.delta_percent))}%
                    </span>
                    <span style="color: #64748b;">{html.escape(target_str)}</span>
                </div>
            </div>
            """)

        slices_html = []
        for s in self.slices:
            if s.slice_type == "dropdown":
                opts_html = "".join(f'<option value="{html.escape(str(opt))}">{html.escape(str(opt))}</option>' for opt in s.options)
                slices_html.append(f"""
                <div style="display: flex; flex-direction: column; gap: 4px;">
                    <label style="color: #94a3b8; font-size: 11px; font-weight: 600;">{html.escape(s.name)}</label>
                    <select style="background: #0f172a; color: #f8fafc; border: 1px solid #334155; border-radius: 6px; padding: 6px 10px; font-size: 12px;">
                        {opts_html}
                    </select>
                </div>
                """)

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
            gap: 16px;
            background: #1e293b;
            padding: 14px 20px;
            border-radius: 10px;
            margin-bottom: 24px;
            align-items: center;
            border: 1px solid #334155;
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

    <div style="background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 20px;">
        <h4 style="margin: 0 0 12px 0; font-size: 14px; color: #cbd5e1;">Filtered Data View ({len(self.filtered_dataset.rows)} records)</h4>
        <div style="overflow-x: auto;">
            <table class="data-table">
                <thead>
                    <tr>{"".join(f"<th>{html.escape(str(c))}</th>" for c in self.filtered_dataset.columns)}</tr>
                </thead>
                <tbody>
                    {"".join(f"<tr>{''.join(f'<td>{html.escape(str(v))}</td>' for v in row)}</tr>" for row in self.filtered_dataset.rows[:20])}
                </tbody>
            </table>
        </div>
    </div>
</body>
</html>
"""
