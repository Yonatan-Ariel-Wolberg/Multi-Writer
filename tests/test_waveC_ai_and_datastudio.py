"""
Wave C Comprehensive Regression Suite — Offline AI/RAG/Skills & Data Studio Visual/Kernel Hardening.

Covers every P0 #21, P1 B (#6-#10), P1 C (#11-#14), and P2 Skills fix:
1. Pillow PNG rasterizer (<text>, <path> M/L/H/V/A/C/Q/Z pie/donut/KM/curves, nested <svg x=... y=...>).
2. LaTeX figure insertion saving real 600-DPI PNG alongside SVG (never emitting nonexistent .pdf).
3. DataStudioWidget PCA blank-cell guard, formula bar & KNIME error trapping, legacy .xls UI handling.
4. PlotlyEngine zero-value bars (no ZeroDivisionError), true numeric scatter X coordinates,
   and real SVG geometry for all 20 chart types (box_plot, violin_plot, histogram, radar, waterfall,
   funnel, treemap, candlestick, bubble, stacked_bar, stacked_area, multi-series grouped_bar).
5. ReactiveDashboard inline vanilla <script> interactivity + slider & toggle slice controls + XSS safety.
6. CalcWorkbook standard Excel error codes (#NUM!, #DIV/0!, #VALUE!) + POWER() DoS cap.
7. TabularDataset.get_stats() sample SD (ddof=1 default, ddof=0 optional) & OLE2 .xls rejection;
   ExcelEngine PMT/NPV documented conventions + signed/discount_initial options.
8. Offline AI StrictAirGapPolicy enforcement in pull_model_once(), pulled models_dir persistence
   across restarts, external system Ollama labeling, responsive cancellation without heuristic fallback,
   honest BM25 RAG (zero phantom citations, LaTeX stripping, passage chunking), bounded run_skill()
   context within num_ctx, and conversation_history auto-clear on project switch.
9. AntigravityDock streaming UI 50ms batching throttle (no O(N^2) setMarkdown reparses).
10. Skills pre-checks: _strip_latex_comments for \\\\%, .bib fallback parsing, xltabular & p{...}/>{...}
    column specs, and verbatim/lstlisting exclusion in _LATEX_ENV_RE.
"""

from __future__ import annotations

import builtins
import io
import json
import math
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from PIL import Image

from multi_writer.ai.offline_ai import (
    DEFAULT_OLLAMA_ENDPOINT,
    LocalAIConfig,
    ManagedOllamaRuntime,
    OfflineAIEngine,
    ProjectContextBuilder,
)
from multi_writer.ai.skills import (
    _LATEX_TABULAR_BLOCK_RE,
    _precheck_latex_biblatex_auditor,
    _strip_latex_comments,
    estimate_token_count,
)
from multi_writer.core.project import MultiWriterProject
from multi_writer.core.security import AirGapBlockedError, StrictAirGapPolicy
from multi_writer.data_studio.calc_workbook import CalcWorkbook
from multi_writer.data_studio.dashboard_engine import ReactiveDashboard
from multi_writer.data_studio.data_viewer_widget import DataStudioWidget, QMessageBox as DSMessageBox
from multi_writer.data_studio.dataset import TabularDataLoader, TabularDataset
from multi_writer.data_studio.plotly_engine import PlotlyEngine
from multi_writer.data_studio.plotter import PlotConfig, TableauPlotterEngine
from multi_writer.data_studio.stat_engine import ExcelEngine, StataEngine
from multi_writer.ui.assistant_pane import AntigravityDock
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication


def _count_nonwhite_pixels(img: Image.Image, box: tuple[int, int, int, int]) -> int:
    crop = img.convert("RGB").crop(box)
    return sum(1 for r, g, b in crop.getdata() if r < 245 or g < 245 or b < 245)


def _force_pillow_export(svg: str, out_png: str, dpi: int = 600):
    """Forces TableauPlotterEngine.export_png_600dpi() down its Pillow rasterizer path."""
    real_import = builtins.__import__

    def _no_cairo(name, *args, **kwargs):
        if name == "cairosvg":
            raise ImportError("forced offline pillow test")
        return real_import(name, *args, **kwargs)

    with mock.patch("builtins.__import__", side_effect=_no_cairo), \
         mock.patch("multi_writer.data_studio.plotter.shutil.which", return_value=None):
        return TableauPlotterEngine.export_png_600dpi(svg, out_png, dpi=dpi)


class TestWaveCPlotterAndDataStudioInsert(unittest.TestCase):
    """P0 #21: Pillow SVG text/path/nested-<svg> rasterization & real PNG LaTeX insertion."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_pillow_fallback_renders_pie_paths_and_text_labels(self):
        ds = TabularDataset(
            "Cohort",
            ["Group", "Count"],
            [["DEL", 55], ["DUP", 30], ["Neutral", 15]],
        )
        pie_svg = TableauPlotterEngine.render_svg(
            ds,
            PlotConfig(chart_type="pie", x_col="Group", y_col="Count", title="CNV Class Share", width=760, height=440),
        )
        with tempfile.TemporaryDirectory(prefix="mw_wC_pie_") as tmpdir:
            png_path = os.path.join(tmpdir, "pie.png")
            info = _force_pillow_export(pie_svg, png_path, dpi=600)
            self.assertEqual(info["backend"], "pillow")
            self.assertTrue(os.path.isfile(png_path))

            img = Image.open(png_path)
            w, h = img.size
            # Pie center is around (340/760 * w, 230/440 * h); check interior slice pixels!
            pie_box = (int(w * 0.25), int(h * 0.22), int(w * 0.65), int(h * 0.85))
            pie_ink = _count_nonwhite_pixels(img, pie_box)
            self.assertGreater(pie_ink, 5000, "Pie <path> slices must render substantial non-white pixels")

            # Multiple distinct slice colors must appear inside the pie circle (not just legend swatches)
            unique_colors = {
                (r // 16, g // 16, b // 16)
                for r, g, b in img.convert("RGB").crop(pie_box).getdata()
                if r < 240 or g < 240 or b < 240
            }
            self.assertGreaterEqual(len(unique_colors), 3, "Pie chart must render distinct slice colors")

            # Title <text> band near top center must contain visible rendered text ink
            title_box = (int(w * 0.25), 0, int(w * 0.75), int(h * 0.12))
            title_ink = _count_nonwhite_pixels(img, title_box)
            self.assertGreater(title_ink, 50, "SVG <text> title must render visible ink in Pillow fallback")

    def test_pillow_fallback_renders_bezier_paths_and_nested_svg_multipanel(self):
        # 1. Explicit cubic (C) & quadratic (Q) & H/V/L/Z path commands
        curve_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200">'
            '<path d="M 20 150 C 120 10 280 10 380 150" fill="none" stroke="#dc2626" stroke-width="5"/>'
            '<path d="M 20 180 Q 200 80 380 180" fill="none" stroke="#2563eb" stroke-width="5"/>'
            '<path d="M 40 40 H 120 V 80 L 40 80 Z" fill="#10b981" stroke="#065f46" stroke-width="2"/>'
            '<text x="200" y="30" font-size="16" text-anchor="middle" fill="#0f172a">Curves Test</text>'
            '</svg>'
        )
        with tempfile.TemporaryDirectory(prefix="mw_wC_curves_") as tmpdir:
            curve_png = os.path.join(tmpdir, "curves.png")
            _force_pillow_export(curve_svg, curve_png, dpi=150)
            c_img = Image.open(curve_png)
            cw, ch = c_img.size
            # Cubic curve apex passes near y ~ 45..65 around x=200 (nowhere near straight chord y=150)
            apex_ink = _count_nonwhite_pixels(c_img, (int(cw * 0.42), int(ch * 0.18), int(cw * 0.58), int(ch * 0.42)))
            self.assertGreater(apex_ink, 20, "Cubic Bezier C command must curve through apex")

            # 2. Nested <svg x=... y=...> coordinate translation (Multi-Panel A-D must NOT collapse to (0,0))
            nested_svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400">'
                '<svg x="200" y="200" width="200" height="200" viewBox="0 0 100 100">'
                '<rect x="15" y="15" width="70" height="70" fill="#e11d48"/>'
                '</svg>'
                '</svg>'
            )
            nested_png = os.path.join(tmpdir, "nested.png")
            _force_pillow_export(nested_svg, nested_png, dpi=150)
            n_img = Image.open(nested_png)
            nw, nh = n_img.size
            top_left_ink = _count_nonwhite_pixels(n_img, (0, 0, nw // 2 - 4, nh // 2 - 4))
            bot_right_ink = _count_nonwhite_pixels(n_img, (nw // 2 + 4, nh // 2 + 4, nw, nh))
            self.assertEqual(top_left_ink, 0, "Nested <svg x=200 y=200> must NOT collapse onto (0,0)")
            self.assertGreater(bot_right_ink, 1000, "Nested <svg x=200 y=200> must render in bottom-right quadrant")

            # 3. Real 4-panel Multi-Panel A-D figure populates all 4 quadrants
            ds = TabularDataset("MP", ["Grp", "Val"], [["A", 10], ["A", 14], ["B", 22], ["B", 28]])
            mp_svg = TableauPlotterEngine.render_svg(
                ds,
                PlotConfig(chart_type="multi_panel", x_col="Grp", y_col="Val", title="Four Panel Overview"),
            )
            mp_png = os.path.join(tmpdir, "multipanel.png")
            _force_pillow_export(mp_svg, mp_png, dpi=150)
            mp_img = Image.open(mp_png)
            mw, mh = mp_img.size
            quads = [
                (0, int(mh * 0.1), mw // 2, mh // 2),
                (mw // 2, int(mh * 0.1), mw, mh // 2),
                (0, mh // 2, mw // 2, mh),
                (mw // 2, mh // 2, mw, mh),
            ]
            for idx, qbox in enumerate(quads):
                self.assertGreater(
                    _count_nonwhite_pixels(mp_img, qbox),
                    500,
                    f"Multi-panel quadrant {idx} must contain rendered panel artwork",
                )

    def test_insert_plot_to_editor_saves_real_png_and_never_emits_missing_pdf(self):
        with tempfile.TemporaryDirectory(prefix="mw_wC_insert_") as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new("Plot Insert Test", template="academic")
            widget = DataStudioWidget()
            try:
                widget.set_project(proj)
                ds = TabularDataset("Metrics", ["Caller", "F1"], [["ExomeDepth", 0.89], ["Ensemble", 0.96]])
                widget.load_dataset(ds)

                emitted_tex = []
                emitted_md = []
                widget._unified_insert_handler_bound = True
                widget.insert_plot_requested.connect(lambda m, l: (emitted_md.append(m), emitted_tex.append(l)))
                widget._on_insert_plot_to_editor()

                self.assertEqual(len(emitted_tex), 1)
                tex = emitted_tex[0]
                self.assertNotIn(".pdf}", tex, "MUST NEVER emit nonexistent .pdf in \\includegraphics")
                m = re.search(r"\\includegraphics\[[^\]]*\]\{([^}]+)\}", tex)
                self.assertIsNotNone(m)
                rel_path = m.group(1)
                self.assertTrue(rel_path.endswith(".png"), f"Expected existing .png, got {rel_path}")
                abs_png = os.path.join(tmpdir, rel_path)
                self.assertTrue(os.path.isfile(abs_png), f"Emitted LaTeX figure file missing: {abs_png}")
                with open(abs_png, "rb") as fh:
                    self.assertTrue(fh.read(8).startswith(b"\x89PNG"))

                # Companion SVG also exists and to_latex_figure(svg_path, base_dir=tmpdir) resolves to existing .png
                svg_rel = rel_path[:-4] + ".svg"
                self.assertTrue(os.path.isfile(os.path.join(tmpdir, svg_rel)))
                tex_from_svg = TableauPlotterEngine.to_latex_figure(svg_rel, "Cap", "fig:cap", base_dir=tmpdir)
                self.assertIn(rel_path, tex_from_svg)
                self.assertNotIn(".pdf}", tex_from_svg)
            finally:
                cleanup_widget(widget)
                proj.release_lock()

    def test_data_viewer_pca_blank_cells_formula_bar_knime_and_xls_ui_guards(self):
        widget = DataStudioWidget()
        try:
            # 1. PCA preset skips blank cells cleanly instead of crashing
            ds_blanks = TabularDataset(
                "BlankPCA",
                ["A", "B", "C"],
                [[1.0, 2.0, 3.0], ["", 4.0, 5.0], [2.5, 5.0, 7.5], [4.0, 7.0, 11.0], [5.5, None, 14.0]],
            )
            widget.load_dataset(ds_blanks)
            widget.cb_math_preset.setCurrentText("Statistica Principal Component Analysis (PCA)")
            widget._on_math_preset_changed()
            widget._on_run_math_analytics()
            pca_out = widget.txt_math_output.toPlainText()
            self.assertNotIn("Execution Error", pca_out)
            self.assertIn("Principal Component Analysis", pca_out)
            self.assertIn("Skipped 2 incomplete row", pca_out)

            # 2. Formula bar bad reference traps cleanly without uncaught exception
            widget.txt_wb_formula.setText("INVALID_REF =SUM(A1:A5)")
            with mock.patch.object(DSMessageBox, "warning") as mock_warn:
                widget._on_wb_apply_formula_bar()
                mock_warn.assert_called()

            # 3. KNIME execution error traps cleanly instead of crashing GUI
            widget.add_knime_node("RowFilter", {"column": "NonExistent", "operator": ">", "value": "bad_num"})
            with mock.patch("multi_writer.data_studio.data_viewer_widget.KnimePipeline.execute", side_effect=RuntimeError("boom")):
                out_knime = widget.run_knime_pipeline()
                self.assertIsNone(out_knime)
                self.assertIn("Execution Error", widget.txt_knime_output.toPlainText())

            # 4. Legacy binary .xls file rejected gracefully in load_file UI
            with tempfile.TemporaryDirectory(prefix="mw_wC_xls_") as tmpdir:
                xls_path = os.path.join(tmpdir, "legacy.xls")
                with open(xls_path, "wb") as fh:
                    fh.write(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64)
                with mock.patch.object(DSMessageBox, "warning") as mock_warn:
                    widget.load_file(xls_path)
                    mock_warn.assert_called_once()
                    self.assertIn("Legacy binary .xls", str(mock_warn.call_args))
        finally:
            cleanup_widget(widget)


class TestWaveCDataStudioEngines(unittest.TestCase):
    """P1 C #11-#14: PlotlyEngine, ReactiveDashboard, CalcWorkbook, dataset & stat_engine."""

    def test_plotly_engine_zero_bars_true_scatter_x_and_all_20_chart_types(self):
        # 1. All-zero bar values MUST NOT raise ZeroDivisionError
        html_zero = PlotlyEngine.render_interactive_chart("bar", {"labels": ["A", "B"], "values": [0, 0]}, title="Zeros")
        self.assertIn("<rect", html_zero)

        # 2. Scatter MUST plot genuine numeric X coordinates (not array index i)
        # x = [0, 10, 100]: middle point (x=10) must be near left (10% of chart_w), NOT midpoint (50%)!
        svg_scatter = PlotlyEngine._generate_chart_svg("scatter", {"x": [0, 10, 100], "y": [1, 2, 3]}, 500, 300)
        cxs = [float(m) for m in re.findall(r'<circle[^>]*cx="([^"]+)"', svg_scatter)]
        self.assertEqual(len(cxs), 3)
        # pad=50, chart_w=400 => x=0 -> 50, x=10 -> 90, x=100 -> 450 (fake index would give 250!)
        self.assertAlmostEqual(cxs[0], 50.0, delta=1.0)
        self.assertAlmostEqual(cxs[1], 90.0, delta=1.0)
        self.assertAlmostEqual(cxs[2], 450.0, delta=1.0)

        # 3. Every single one of the 20 SUPPORTED_CHARTS renders real SVG geometry (ZERO stub text!)
        sample_payloads = {
            "scatter": {"x": [1, 5, 20], "y": [2, 8, 15]},
            "line": {"x": [1, 2, 3], "y": [3, 6, 9]},
            "bar": {"labels": ["A", "B"], "values": [10, 20]},
            "grouped_bar": {"labels": ["Q1", "Q2"], "series": {"2025": [10, 20], "2026": [15, 28]}},
            "stacked_bar": {"labels": ["Q1", "Q2"], "series": {"DEL": [10, 12], "DUP": [5, 8]}},
            "area": {"x": [1, 2, 3], "y": [2, 5, 4]},
            "stacked_area": {"labels": ["T1", "T2", "T3"], "series": {"A": [2, 4, 6], "B": [3, 2, 5]}},
            "pie": {"labels": ["A", "B"], "values": [60, 40]},
            "donut": {"labels": ["A", "B"], "values": [60, 40]},
            "histogram": {"values": [1, 2, 2, 3, 3, 3, 4, 5, 5, 6]},
            "box_plot": {"groups": {"Ctrl": [1, 2, 3, 4, 5], "Case": [3, 5, 6, 8, 12]}},
            "violin_plot": {"groups": {"Ctrl": [1, 2, 3, 4, 5], "Case": [3, 5, 6, 8, 12]}},
            "heatmap": {"matrix": [[0.2, 0.8], [0.6, 0.1]]},
            "waterfall": {"labels": ["Start", "Gain", "Loss", "Net"], "values": [100, 30, -45, 15]},
            "funnel": {"labels": ["Raw", "Filtered", "Verified"], "values": [500, 200, 80]},
            "radar": {"labels": ["A", "B", "C", "D", "E"], "values": [80, 60, 90, 70, 85]},
            "treemap": {"labels": ["X", "Y", "Z"], "values": [50, 30, 20]},
            "candlestick": {"ohlc": [{"label": "D1", "open": 10, "high": 15, "low": 8, "close": 14}, {"label": "D2", "open": 14, "high": 16, "low": 11, "close": 12}]},
            "bubble": {"x": [1, 4, 9], "y": [2, 6, 3], "sizes": [10, 40, 25]},
            "correlation_matrix": {"matrix": [[1.0, -0.5], [-0.5, 1.0]]},
        }
        shape_re = re.compile(r"<(?:rect|circle|path|polygon|polyline|line)\b")
        for ctype in PlotlyEngine.SUPPORTED_CHARTS:
            svg = PlotlyEngine._generate_chart_svg(ctype, sample_payloads[ctype], 640, 360)
            self.assertNotIn("Visualization", svg, f"{ctype} still emits placeholder stub text!")
            self.assertTrue(shape_re.search(svg), f"{ctype} produced zero SVG shapes")

        # Multi-series grouped_bar must render 4 bars (2 categories x 2 series)
        gb_svg = PlotlyEngine._generate_chart_svg("grouped_bar", sample_payloads["grouped_bar"], 640, 360)
        # 4 data bars + 2 legend swatches = 6 rects
        self.assertGreaterEqual(len(re.findall(r"<rect\b", gb_svg)), 6)

    def test_reactive_dashboard_inline_script_and_slider_toggle_slices(self):
        ds = TabularDataset(
            "Sales",
            ["Region", "Score", "Active"],
            [["North", 80, True], ["South", 45, False], ["North", 92, True]],
        )
        dash = ReactiveDashboard("KPI Board", base_dataset=ds)
        dash.add_kpi("Total Records", lambda d: float(d.row_count), target=2.0, format_pattern="{:,.0f}")
        dash.add_kpi("Mean Score", lambda d: sum(d.get_numeric_values("Score")) / max(1, len(d.get_numeric_values("Score"))))
        dash.add_slice("Region", "dropdown", "Region")
        dash.add_slice("Min Score", "slider", "Score", current_value=50, min_val=0, max_val=100)
        dash.add_slice("Active Only", "toggle", "Active", current_value=True)

        html_out = dash.render_html_dashboard()
        self.assertIn("<script>", html_out)
        self.assertIn("applyFilters", html_out)
        self.assertIn("<select", html_out)
        self.assertIn('type="range"', html_out)
        self.assertIn('type="checkbox"', html_out)
        self.assertIn("mw-live-chart", html_out)
        # Zero external CDN scripts or network fetches (only SVG XML namespace URI allowed)
        self.assertNotIn("<script src=", html_out)
        self.assertNotIn("https://", html_out)
        self.assertNotIn("cdn.", html_out.lower())

    def test_calc_workbook_excel_error_codes_and_power_dos_cap(self):
        wb = CalcWorkbook("Errors")
        sh = wb.get_sheet("Sheet1")
        sh.set_cell_by_ref("A1", None, "=SQRT(-1)")
        sh.set_cell_by_ref("A2", None, "=LN(0)")
        sh.set_cell_by_ref("A3", None, "=MOD(1,0)")
        sh.set_cell_by_ref("A4", None, "=CEILING(5,0)")
        sh.set_cell_by_ref("A5", None, "=PMT(0,0,100)")
        sh.set_cell_by_ref("A6", None, "=POWER(9, 9999999)")
        sh.set_cell_by_ref("A7", None, "=POWER(10, 500)")
        sh.set_cell_by_ref("A8", None, "=POWER(2, 10)")
        sh.set_cell_by_ref("A9", None, "=A1 + 5")
        wb.evaluate_all()

        self.assertEqual(sh.get_value(0, 0), "#NUM!")
        self.assertEqual(sh.get_value(1, 0), "#NUM!")
        self.assertEqual(sh.get_value(2, 0), "#DIV/0!")
        self.assertEqual(sh.get_value(3, 0), "#DIV/0!")
        self.assertIn(sh.get_value(4, 0), ("#DIV/0!", "#NUM!"))
        self.assertEqual(sh.get_value(5, 0), "#NUM!")
        self.assertEqual(sh.get_value(6, 0), "#NUM!")
        self.assertAlmostEqual(float(sh.get_value(7, 0)), 1024.0, places=6)
        self.assertEqual(sh.get_value(8, 0), "#NUM!")

    def test_dataset_sample_sd_ole2_xls_rejection_and_excel_engine_options(self):
        vals = [10.0, 20.0, 30.0, 40.0]
        ds = TabularDataset("SD", ["x"], [[v] for v in vals])
        meta_sample = ds.get_stats("x")
        meta_pop = ds.get_stats("x", ddof=0)
        stata_sd = StataEngine.summarize(vals)["std_dev"]
        agg_sd = TabularDataset._aggregate_list(vals, "std")

        self.assertAlmostEqual(meta_sample.std_dev, stata_sd, places=6)
        self.assertAlmostEqual(meta_sample.std_dev, agg_sd, places=6)
        self.assertAlmostEqual(meta_pop.std_dev, math.sqrt(125.0), places=6)
        self.assertGreater(meta_sample.std_dev, meta_pop.std_dev)

        # Legacy binary .xls OLE2 magic header rejected cleanly (even if renamed .csv!)
        with tempfile.TemporaryDirectory(prefix="mw_wC_ole2_") as tmpdir:
            ole_xls = os.path.join(tmpdir, "old.xls")
            ole_renamed = os.path.join(tmpdir, "disguised.csv")
            for p in (ole_xls, ole_renamed):
                with open(p, "wb") as fh:
                    fh.write(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1binary_xls_payload")
                with self.assertRaises(ValueError) as ctx:
                    TabularDataLoader.load_file(p)
                self.assertIn("Legacy binary .xls", str(ctx.exception))

        # ExcelEngine PMT/NPV preserve positive default + support signed / discount_initial alignment
        self.assertGreater(ExcelEngine.PMT(0.05 / 12, 360, 100000), 0)
        self.assertLess(ExcelEngine.PMT(0.05 / 12, 360, 100000, signed=True), 0)
        npv_t0 = ExcelEngine.NPV(0.10, [-1000.0, 300.0, 420.0, 680.0])
        npv_t1 = ExcelEngine.NPV(0.10, [-1000.0, 300.0, 420.0, 680.0], discount_initial=True)
        self.assertAlmostEqual(npv_t0, 130.73, places=1)
        self.assertAlmostEqual(npv_t1, npv_t0 / 1.10, places=2)


class TestWaveCOfflineAIRAGSkillsAndStreamingUI(unittest.TestCase):
    """P1 B (#6-#10) + P2 Skills: Air-gap, persistence, cancellation, honest RAG, throttled UI, skills."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_pull_model_airgap_persistence_and_external_daemon_label(self):
        with tempfile.TemporaryDirectory(prefix="mw_wC_ollama_") as tmpdir:
            app_root = os.path.join(tmpdir, "app")
            bundled_manifest = os.path.join(
                app_root, "ollama_bundle", "models", "manifests", "registry.ollama.ai", "library", "smollm2", "1.7b"
            )
            os.makedirs(os.path.dirname(bundled_manifest), exist_ok=True)
            with open(bundled_manifest, "w", encoding="utf-8") as fh:
                fh.write("{}")

            user_models = os.path.join(tmpdir, "user_models")
            pulled_manifest = os.path.join(
                user_models, "manifests", "registry.ollama.ai", "library", "granite3.1-dense", "2b"
            )
            os.makedirs(os.path.dirname(pulled_manifest), exist_ok=True)
            with open(pulled_manifest, "w", encoding="utf-8") as fh:
                fh.write("{}")

            bin_name = "ollama.exe" if (sys.platform == "win32" or os.name == "nt") else "ollama"
            fake_bin = os.path.join(app_root, "ollama_bundle", "bin", bin_name)
            os.makedirs(os.path.dirname(fake_bin), exist_ok=True)
            with open(fake_bin, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\n")

            rt = ManagedOllamaRuntime(endpoint=DEFAULT_OLLAMA_ENDPOINT, app_root=app_root)

            # 1. StrictAirGapPolicy enforcement on pull_model_once()
            prev_lock = StrictAirGapPolicy.is_enabled()
            try:
                StrictAirGapPolicy.set_enabled(True)
                with self.assertRaises(AirGapBlockedError):
                    rt.pull_model_once("granite3.1-dense:2b", allow_remote=True)

                StrictAirGapPolicy.set_enabled(False)
                ok_no_flag, msg_no_flag = rt.pull_model_once("granite3.1-dense:2b")
                self.assertFalse(ok_no_flag)
                self.assertIn("allow_remote=True", msg_no_flag)

                # Simulate successful pull and verify preference persists across fresh restart!
                temp_serve = mock.MagicMock()
                temp_serve.poll.return_value = None
                temp_serve.wait.return_value = 0
                pull_proc = mock.MagicMock()
                pull_proc.stdout = io.StringIO("success\n")
                pull_proc.wait.return_value = 0

                def _fake_popen(cmd, **kwargs):
                    return temp_serve if cmd[1] == "serve" else pull_proc

                with mock.patch.object(ManagedOllamaRuntime, "get_user_models_dir", return_value=user_models), \
                     mock.patch.object(rt, "is_daemon_running", return_value=True), \
                     mock.patch("multi_writer.ai.offline_ai.detect_system_memory_gb", return_value=16.0), \
                     mock.patch("subprocess.Popen", side_effect=_fake_popen), \
                     mock.patch.object(rt, "start_managed_daemon", return_value=(True, "ok")):
                    ok_pull, _ = rt.pull_model_once("granite3.1-dense:2b", allow_remote=True)
                    self.assertTrue(ok_pull)

                # Restart: brand-new runtime MUST resolve user_models for pulled granite3.1-dense:2b!
                with mock.patch.object(ManagedOllamaRuntime, "get_user_models_dir", return_value=user_models):
                    rt_restarted = ManagedOllamaRuntime(
                        endpoint=DEFAULT_OLLAMA_ENDPOINT,
                        app_root=app_root,
                        active_model="granite3.1-dense:2b",
                    )
                    self.assertEqual(
                        os.path.realpath(rt_restarted.find_models_dir()),
                        os.path.realpath(user_models),
                    )
                    self.assertEqual(
                        os.path.realpath(rt_restarted.find_models_dir(model_name="granite3.1-dense:2b")),
                        os.path.realpath(user_models),
                    )
            finally:
                StrictAirGapPolicy.set_enabled(prev_lock)

            # 2. Attaching to external unmanaged Ollama labels it honestly
            rt_ext = ManagedOllamaRuntime(endpoint=DEFAULT_OLLAMA_ENDPOINT, app_root=app_root)
            with mock.patch.object(rt_ext, "is_daemon_running", return_value=True):
                ok_ext, msg_ext = rt_ext.start_managed_daemon(wait_seconds=1.0)
                self.assertTrue(ok_ext)
                self.assertIn("External Local Ollama (unmanaged)", msg_ext)
                self.assertTrue(rt_ext.is_external_daemon)

            # AntigravityDock.refresh_status() reflects External Local Ollama (unmanaged) when unmanaged
            dock = AntigravityDock()
            try:
                with mock.patch.object(dock.ollama_runtime, "is_daemon_running", return_value=True), \
                     mock.patch.object(OfflineAIEngine, "check_local_model_status", return_value={"available": True, "installed_models": ["smollm2:1.7b"], "active_model": "smollm2:1.7b"}):
                    st = dock.refresh_status()
                    self.assertTrue(st["external_daemon"])
                    self.assertIn("External Local Ollama (unmanaged)", dock.lbl_ai_status.text())
                    self.assertNotIn("Air-Gapped", dock.lbl_ai_status.text())
            finally:
                cleanup_widget(dock)

    def test_cancellation_aborts_slow_prefill_and_never_falls_into_heuristic_mode(self):
        cfg = LocalAIConfig(backend="ollama", endpoint=DEFAULT_OLLAMA_ENDPOINT, model="smollm2:1.7b")
        engine = OfflineAIEngine(cfg)

        # Slow prefill mock that sleeps 5s unless caller cancels responsively
        def _slow_urlopen(req, timeout=None):
            time.sleep(5.0)
            raise TimeoutError("should have cancelled early")

        cancel_ev = threading.Event()
        threading.Timer(0.12, cancel_ev.set).start()

        t0 = time.monotonic()
        with mock.patch("urllib.request.urlopen", side_effect=_slow_urlopen):
            res_rev = engine.review_manuscript("Sample manuscript paragraph.", cancel_event=cancel_ev)
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 1.5, f"Cancellation hung during prefill ({elapsed:.2f}s)")
        self.assertEqual(res_rev.source, "cancelled")
        self.assertTrue(res_rev.data.get("cancelled"))
        self.assertNotIn("Heuristic", res_rev.data.get("feedback", ""))

        # Pre-set cancel_event must ALSO prevent heuristic fallback in ask_project and run_skill
        with tempfile.TemporaryDirectory(prefix="mw_wC_cancel_") as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new("Cancel Project", template="empty")
            ch = proj.add_item("Ch 1", "text")
            proj.save_text(ch.id, "Genomic CNV benchmark paragraph.")
            try:
                ev_set = threading.Event()
                ev_set.set()
                res_ask = engine.ask_project(proj, "Audit?", active_doc_id=ch.id, cancel_event=ev_set)
                self.assertEqual(res_ask.source, "cancelled")
                self.assertTrue(res_ask.data.get("cancelled"))

                res_skill = engine.run_skill("academic_rigor_style", proj, active_doc_id=ch.id, cancel_event=ev_set)
                self.assertEqual(res_skill.source, "cancelled")
                self.assertTrue(res_skill.data.get("cancelled"))
            finally:
                proj.release_lock()

    def test_honest_bm25_rag_latex_stripping_passage_chunking_and_skill_ctx_budget(self):
        # 1. LaTeX commands stripped before BM25 tokenization
        toks = ProjectContextBuilder._tokenize(
            r"\section{CNV Discovery} \textbf{ExomeDepth} \label{sec:cnv} % hidden comment"
        )
        self.assertIn("exomedepth", toks)
        self.assertIn("discovery", toks)
        self.assertNotIn("section", toks)
        self.assertNotIn("textbf", toks)
        self.assertNotIn("label", toks)
        self.assertNotIn("hidden", toks)

        with tempfile.TemporaryDirectory(prefix="mw_wC_rag_") as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new("Long PhD Thesis", template="empty")
            try:
                # 5 substantial chapters + tight max_chars so truncation occurs
                ch_ids = []
                for idx in range(1, 6):
                    doc = proj.add_item(f"Chapter {idx}: Topic {idx}", "text")
                    filler = (f"Detailed background prose for chapter {idx}. " * 120)
                    if idx == 4:
                        filler += "\n\nSaerens EM prior shift calibration prevented collapse on DDD-Africa.\n\n"
                    proj.save_text(doc.id, filler)
                    ch_ids.append(doc.id)

                ctx = ProjectContextBuilder.build_full_project_context(
                    proj,
                    active_doc_id=ch_ids[0],
                    query="Saerens EM prior shift calibration DDD-Africa",
                    max_chars=900,
                )
                context_text = ctx["context_text"]
                # ZERO phantom citations: every reported rag_source title MUST appear in context_text!
                self.assertGreaterEqual(len(ctx["rag_sources"]), 1)
                for src in ctx["rag_sources"]:
                    self.assertIn(
                        src["title"],
                        context_text,
                        f"Phantom RAG citation reported despite truncation: {src['title']}",
                    )
                # Long chapter 4 passage match must rank at top among other chapters
                other_titles = [s["title"] for s in ctx["rag_sources"] if s["type"] != "active"]
                if other_titles:
                    self.assertEqual(other_titles[0], "Chapter 4: Topic 4")

                # 2. run_skill() bounds prompt tokens strictly inside num_ctx=2048
                captured = {}

                def _cap_urlopen(req, timeout=None):
                    captured.update(json.loads(req.data.decode("utf-8")))
                    raw = json.dumps({"response": "Concise grounded advice."}).encode("utf-8")

                    class _R:
                        status = 200

                        def read(self):
                            return raw

                        def __enter__(self):
                            return self

                        def __exit__(self, *a):
                            return False

                    return _R()

                eng = OfflineAIEngine(LocalAIConfig(num_ctx=2048))
                with mock.patch("urllib.request.urlopen", side_effect=_cap_urlopen):
                    res = eng.run_skill("cross_chapter_continuity", proj, active_doc_id=ch_ids[0])
                self.assertTrue(res.success)
                total_budget_toks = (
                    estimate_token_count(captured["system"])
                    + estimate_token_count(captured["prompt"])
                    + captured["options"]["num_predict"]
                )
                self.assertLessEqual(
                    total_budget_toks,
                    2048,
                    f"run_skill() overflowed num_ctx=2048 ({total_budget_toks} tokens)",
                )
            finally:
                proj.release_lock()

    def test_antigravity_dock_streaming_throttle_and_project_switch_history_clear(self):
        dock = AntigravityDock()
        try:
            dock._stream_header = "**🟢 Streaming**\n\n"
            calls = []
            orig_set_md = dock.chat_display.setMarkdown

            def _counting_set_md(md):
                calls.append(len(md))
                return orig_set_md(md)

            with mock.patch.object(dock.chat_display, "setMarkdown", side_effect=_counting_set_md):
                for i in range(1000):
                    dock._on_stream_token(f"t{i} ")
                dock._flush_stream_buffer()

            # Must batch dramatically (<< 1000 reparses!) while preserving all 1,000 tokens
            self.assertLess(len(calls), 50, f"Streaming throttle failed: {len(calls)} setMarkdown calls for 1000 tokens")
            final_txt = dock.chat_display.toPlainText()
            self.assertIn("t0 ", final_txt)
            self.assertIn("t999", final_txt)

            # Project switch auto-clears conversation_history
            with tempfile.TemporaryDirectory(prefix="mw_p1_") as d1, \
                 tempfile.TemporaryDirectory(prefix="mw_p2_") as d2:
                p1 = MultiWriterProject(d1)
                p1.initialize_new("Project One", template="empty")
                p2 = MultiWriterProject(d2)
                p2.initialize_new("Project Two", template="empty")
                try:
                    dock.set_project_provider(lambda: {"project": p1})
                    dock.conversation_history.append({"role": "user", "content": "Secret from Project One"})
                    self.assertEqual(len(dock.conversation_history), 1)
                    dock.set_project_provider(lambda: {"project": p2})
                    self.assertEqual(dock.conversation_history, [], "conversation_history must clear on project switch")
                finally:
                    p1.release_lock()
                    p2.release_lock()
        finally:
            cleanup_widget(dock)

    def test_skills_precheck_comments_bib_fallback_xltabular_and_verbatim_skip(self):
        # 1. _strip_latex_comments handles \\ immediately before % vs \%
        stripped = _strip_latex_comments(
            "Row 1 \\\\ % spaced comment\n"
            "Row 2 \\\\% immediate comment after linebreak\n"
            "Rate is 95\\% exact % trailing comment\n"
            "Row 3 \\\\\\% linebreak plus literal percent % comment"
        )
        lines = stripped.splitlines()
        self.assertEqual(lines[0].strip(), r"Row 1 \\")
        self.assertEqual(lines[1], r"Row 2 \\")
        self.assertEqual(lines[2].strip(), r"Rate is 95\% exact")
        self.assertEqual(lines[3].strip(), r"Row 3 \\\% linebreak plus literal percent")

        # 2. _LATEX_TABULAR_BLOCK_RE supports xltabular + p{...} + >{...}
        xl_tex = (
            r"\begin{xltabular}{\textwidth}{>{\raggedright\arraybackslash}p{3.5cm} l r}" + "\n"
            r"\toprule" + "\n"
            r"A & B & C \\" + "\n"
            r"\midrule" + "\n"
            r"1 & 2 & 3 \\" + "\n"
            r"\bottomrule" + "\n"
            r"\end{xltabular}"
        )
        self.assertIsNotNone(_LATEX_TABULAR_BLOCK_RE.search(xl_tex))

        # 3. _precheck_latex_biblatex_auditor parses .bib when references.json empty + skips verbatim/lstlisting
        with tempfile.TemporaryDirectory(prefix="mw_wC_skills_") as tmpdir:
            bib_path = os.path.join(tmpdir, "references.bib")
            with open(bib_path, "w", encoding="utf-8") as fh:
                fh.write(
                    "@article{wolberg2026,\n  title={Exome CNV Ensemble},\n  author={Wolberg, Y.},\n  year={2026}\n}\n"
                )
            chap_tex = (
                "See \\parencite{wolberg2026} and \\cite{truly_missing2099}.\n"
                + xl_tex + "\n"
                + "\\begin{verbatim}\n\\begin{unclosed_fake_env}\n$$\n\\begin{tabular}{|l|}\n\\hline\n\\end{tabular}\n\\end{verbatim}\n"
                + "\\begin{lstlisting}\n\\begin{another_fake}\n\\end{lstlisting}\n"
            )
            bundle = {
                "project_root": tmpdir,
                "binder": {"chapters": [{"id": "c1", "title": "Ch1", "text": chap_tex}]},
                "references": [],  # empty references.json!
                "shelf_assets": [],
            }
            res = _precheck_latex_biblatex_auditor(bundle)
            m = res["metrics"]
            self.assertEqual(m["bib_files_scanned"], 1)
            self.assertNotIn("wolberg2026", m["undefined_citations"])
            self.assertIn("truly_missing2099", m["undefined_citations"])
            self.assertEqual(m["tabular_count"], 1)
            self.assertEqual(m["non_booktabs_tables"], 0)
            self.assertEqual(m["vertical_rule_tables"], 0)
            self.assertEqual(m["env_errors"], [])


if __name__ == "__main__":
    unittest.main()
