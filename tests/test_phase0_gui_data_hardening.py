"""
Phase 0 Hardening Verification Suite for GUI, Editors, Exporters, and Data Studio.
Covers verified defects D01, D03, D05, D06, D07, D09, D13, D14, D15:
- Zero unrestricted eval()/exec() in data_studio/ and exponentiation DoS blocking
- Scientifically accurate Jacobi eigenvalues, Two-Phase Simplex LP, Modified Gram-Schmidt QR,
  exact incomplete beta/gamma pt/pf/pchisq, paired t-test, perfect-fit lm, 3x3 PCA, Stata skew/kurtosis
- CalcWorkbook topological DAG, cycle detection, compound expressions, $A$1 refs, CORREL, SUMIF,
  ROUNDUP/ROUNDDOWN negative semantics, DATEDIF, goal_seek/export_xlsx without double ==
- TabularDataset boolean .xlsx serialization and safe formula AST evaluator
- KNIME CSVReaderNode, LinearRegressionNode pair alignment, JoinerNode outer key preservation,
  MissingValueHandlerNode median + text-column safety
- TableExporter LaTeX backslash escaping, TableauPlotterEngine LaTeX/negative-bar/scatter fixes,
  DashboardEngine & AssetShelf HTML escaping, StoryAnalytics Trash/Research exclusion
- PreviewRenderer + LaTeXMathRenderer + mermaid.min.js XSS closure & sequential equation numbering
- LaTeX editor math-tool index parity, OfflinePDFCompiler hardening (-no-shell-escape, --, engine),
  hyperref placement at end of preamble
- DocxEditor empty-doc readability guard & +1 footnote numbering
- ManuscriptExporter fenced code protection, Overleaf single-wrap, Quarto hardening
- DocxEngine pipe-table export, non-duplicating XML import, empty-doc stats, mail_merge sanitization
- MainWindow & AntigravityDock AST & runtime hardening checks
"""

import ast
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.qt_test_helpers import cleanup_widget, ensure_qapplication

_QT_APP = None


def _ensure_qt_app():
    """Initialize and retain a singleton offscreen QApplication via qt_compat (PySide6/PyQt6 safe)."""
    global _QT_APP
    _QT_APP = ensure_qapplication()
    return _QT_APP


class TestDataStudioSecurityAndMath(unittest.TestCase):
    """D01, D07, D13: RCE elimination, DoS prevention, and exact math/stats."""

    def test_zero_eval_or_exec_calls_in_data_studio(self):
        ds_dir = os.path.join(REPO_ROOT, "multi_writer", "data_studio")
        offenders = []
        for fname in sorted(os.listdir(ds_dir)):
            if not fname.endswith(".py"):
                continue
            fpath = os.path.join(ds_dir, fname)
            with open(fpath, "r", encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), filename=fpath)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    if node.func.id in ("eval", "exec"):
                        offenders.append(f"{fname}:{node.lineno}:{node.func.id}()")
        self.assertEqual(offenders, [], f"Forbidden eval/exec found in data_studio: {offenders}")

    def test_data_viewer_widget_headless_instantiation_and_no_rce(self):
        _ensure_qt_app()
        from multi_writer.data_studio.data_viewer_widget import DataStudioWidget

        widget = DataStudioWidget()
        try:
            self.assertIsNotNone(widget)
            # Ensure filtered-row index tracking exists
            self.assertTrue(hasattr(widget, "_filtered_row_indices"))
        finally:
            cleanup_widget(widget)

    def test_dataset_safe_formula_blocks_exponentiation_dos_and_fixes_bool_xlsx(self):
        from multi_writer.data_studio.dataset import TabularDataset, TabularDataLoader

        ds = TabularDataset(
            name="BoolTest",
            columns=["flag", "val"],
            rows=[[True, 10], [False, 20]],
        )
        # Boolean must NOT be misclassified as numeric
        meta_flag = ds.get_stats("flag")
        self.assertEqual(meta_flag.data_type, "boolean")

        # Formula DoS attempt must NOT execute 9**9**9 or hang
        res = ds.evaluate_cell_formula("=9**9**9")
        self.assertEqual(res, "#ERROR!")

        # Valid arithmetic formula works
        self.assertAlmostEqual(float(ds.evaluate_cell_formula("=10 + 5 * 2")), 20.0, places=6)

        # Excel .xlsx export must encode booleans with t="b" and 1/0, not raw <v>True</v>
        with tempfile.TemporaryDirectory() as td:
            xlsx_path = os.path.join(td, "bools.xlsx")
            TabularDataLoader.save_excel(ds, xlsx_path)
            with zipfile.ZipFile(xlsx_path, "r") as zf:
                sheet_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertIn('t="b"', sheet_xml)
            self.assertNotIn("<v>True</v>", sheet_xml)
            self.assertNotIn("<v>False</v>", sheet_xml)

    def test_calc_workbook_dag_compound_refs_correl_sumif_rounding_datedif_goalseek(self):
        from multi_writer.data_studio.calc_workbook import CalcWorkbook

        wb = CalcWorkbook()
        s = wb.get_sheet("Sheet1")
        # 1. Dependency-order DAG: A1 references B1 defined later
        s.set_cell_by_ref("A1", None, formula="=B1 + 1")
        s.set_cell_by_ref("B1", None, formula="=10 * 2")
        wb.evaluate_all()
        self.assertAlmostEqual(float(s.get_cell_by_ref("A1").value), 21.0, places=6)

        # 2. Cycle detection does not hang
        s.set_cell_by_ref("C1", None, formula="=D1 + 1")
        s.set_cell_by_ref("D1", None, formula="=C1 + 1")
        wb.evaluate_all()
        self.assertIn("CYCLE", str(s.get_cell_by_ref("C1").value).upper())

        # 3. Absolute $A$1 refs, compound expressions, and exponentiation DoS block
        wb2 = CalcWorkbook()
        s2 = wb2.get_sheet("Sheet1")
        s2.set_cell_by_ref("A1", 10)
        s2.set_cell_by_ref("A2", 20)
        s2.set_cell_by_ref("B1", 5)
        s2.set_cell_by_ref("B2", 15)
        s2.set_cell_by_ref("C1", None, formula="=$A$1 + $B$2")
        s2.set_cell_by_ref("C2", None, formula="=SUM(A1:A2)+SUM(B1:B2)")
        s2.set_cell_by_ref("C3", None, formula="=2*SUM(A1:A2)")
        s2.set_cell_by_ref("C4", None, formula="=9**9**9")
        wb2.evaluate_all()
        self.assertAlmostEqual(float(s2.get_cell_by_ref("C1").value), 25.0, places=6)
        self.assertAlmostEqual(float(s2.get_cell_by_ref("C2").value), 50.0, places=6)
        self.assertAlmostEqual(float(s2.get_cell_by_ref("C3").value), 60.0, places=6)
        self.assertEqual(s2.get_cell_by_ref("C4").value, "#ERROR!")

        # 4. CORREL with negative numbers (symmetric parabola -> exact 0.0)
        wb3 = CalcWorkbook()
        s3 = wb3.get_sheet("Sheet1")
        pts = [(-2, 4), (-1, 1), (0, 0), (1, 1), (2, 4)]
        for i, (x, y) in enumerate(pts, 1):
            s3.set_cell_by_ref(f"A{i}", x)
            s3.set_cell_by_ref(f"B{i}", y)
        s3.set_cell_by_ref("C1", None, formula="=CORREL(A1:A5, B1:B5)")
        wb3.evaluate_all()
        self.assertAlmostEqual(float(s3.get_cell_by_ref("C1").value), 0.0, places=6)

        # 5. SUMIF alignment with None slot -> 30.0 (not 1009.0!)
        wb4 = CalcWorkbook()
        s4 = wb4.get_sheet("Sheet1")
        s4.set_cell_by_ref("A1", "A")
        s4.set_cell_by_ref("B1", 10)
        s4.set_cell_by_ref("A2", None)
        s4.set_cell_by_ref("B2", 999)
        s4.set_cell_by_ref("A3", "A")
        s4.set_cell_by_ref("B3", 20)
        s4.set_cell_by_ref("C1", None, formula='=SUMIF(A1:A3, "A", B1:B3)')
        wb4.evaluate_all()
        self.assertAlmostEqual(float(s4.get_cell_by_ref("C1").value), 30.0, places=6)

        # 6. ROUNDUP / ROUNDDOWN for negative numbers & DATEDIF
        wb5 = CalcWorkbook()
        s5 = wb5.get_sheet("Sheet1")
        s5.set_cell_by_ref("A1", None, formula="=ROUNDUP(-3.1, 0)")
        s5.set_cell_by_ref("A2", None, formula="=ROUNDDOWN(-3.9, 0)")
        s5.set_cell_by_ref("A3", None, formula='=DATEDIF("2024-12-31", "2025-01-01", "Y")')
        s5.set_cell_by_ref("A4", None, formula='=DATEDIF("2024-12-31", "2025-01-01", "D")')
        wb5.evaluate_all()
        self.assertAlmostEqual(float(s5.get_cell_by_ref("A1").value), -4.0, places=6)
        self.assertAlmostEqual(float(s5.get_cell_by_ref("A2").value), -3.0, places=6)
        self.assertEqual(int(s5.get_cell_by_ref("A3").value), 0)
        self.assertEqual(int(s5.get_cell_by_ref("A4").value), 1)

        # 7. goal_seek without double-== corruption
        wb6 = CalcWorkbook()
        s6 = wb6.get_sheet("Sheet1")
        s6.set_cell_by_ref("A1", 1.0)
        s6.set_cell_by_ref("B1", None, formula="=A1 * 3")
        wb6.evaluate_all()
        solved = wb6.goal_seek("Sheet1", "B1", 15.0, "A1")
        self.assertAlmostEqual(float(solved), 5.0, places=3)

    def test_math_prog_jacobi_simplex_and_qr(self):
        from multi_writer.data_studio.math_prog import MatrixEngine, SimplexLPSolver

        # 1. Exact Jacobi eigenvalues for [[2,1],[1,3]]
        evals, _ = MatrixEngine.eigenvalues_symmetric([[2.0, 1.0], [1.0, 3.0]])
        evals_sorted = sorted(evals, reverse=True)
        expected = [(5.0 + math.sqrt(5.0)) / 2.0, (5.0 - math.sqrt(5.0)) / 2.0]
        self.assertAlmostEqual(evals_sorted[0], expected[0], places=5)
        self.assertAlmostEqual(evals_sorted[1], expected[1], places=5)

        # 2. Simplex maximize=True -> fun = +12.0 (NOT -12.0!)
        res_max = SimplexLPSolver.solve(c=[3.0, 2.0], a_ub=[[1.0, 1.0]], b_ub=[4.0], maximize=True)
        self.assertEqual(res_max.status, "OPTIMAL")
        self.assertAlmostEqual(res_max.fun, 12.0, places=4)
        self.assertAlmostEqual(res_max.x[0], 4.0, places=4)

        # 3. Simplex equality constraint min x+y s.t. x+y == 5
        res_eq = SimplexLPSolver.solve(c=[1.0, 1.0], a_eq=[[1.0, 1.0]], b_eq=[5.0], maximize=False)
        self.assertEqual(res_eq.status, "OPTIMAL")
        self.assertAlmostEqual(res_eq.fun, 5.0, places=4)
        self.assertAlmostEqual(res_eq.x[0] + res_eq.x[1], 5.0, places=4)

        # 4. Simplex infeasible detection
        res_inf = SimplexLPSolver.solve(
            c=[1.0, 1.0],
            a_ub=[[1.0, 1.0]],
            b_ub=[2.0],
            a_eq=[[1.0, 1.0]],
            b_eq=[5.0],
            maximize=False,
        )
        self.assertEqual(res_inf.status, "INFEASIBLE")

        # 5. Modified Gram-Schmidt QR orthogonality
        A = [[1.0, 1.0, 1.0], [1e-4, 0.0, 0.0], [0.0, 1e-4, 0.0], [0.0, 0.0, 1e-4]]
        Q, R = MatrixEngine.qr_decomposition(A)
        QTQ = MatrixEngine.multiply(MatrixEngine.transpose(Q), Q)
        for i in range(3):
            for j in range(3):
                target = 1.0 if i == j else 0.0
                self.assertAlmostEqual(QTQ[i][j], target, places=6)

    def test_stat_engine_exact_distributions_ttest_lm_pca(self):
        from multi_writer.data_studio.stat_engine import StatDistributions, RLibrary, StatisticaEngine

        # Student-t: t=12.7062047, df=1 -> exact two-tailed p = 0.0500
        cdf_t = StatDistributions.pt(12.7062047364, df=1)
        two_tail_p = 2.0 * (1.0 - cdf_t)
        self.assertAlmostEqual(two_tail_p, 0.05, places=4)

        # Verify against scipy.stats when available
        import importlib.util
        if importlib.util.find_spec("scipy") is not None:
            from scipy import stats as sp_stats
            self.assertAlmostEqual(StatDistributions.pt(2.5706, df=5), float(sp_stats.t.cdf(2.5706, 5)), places=5)
            self.assertAlmostEqual(StatDistributions.pf(161.45, 1, 1), float(sp_stats.f.cdf(161.45, 1, 1)), places=5)
            self.assertAlmostEqual(StatDistributions.pchisq(10.8276, 1), float(sp_stats.chi2.cdf(10.8276, 1)), places=5)

        # Paired t-test alignment with None values: true aligned pairs are (10,10), (30,30), (40,40) -> diff=0
        t_res = RLibrary.t_test([10.0, None, 30.0, 40.0], [10.0, 100.0, 30.0, 40.0], paired=True)
        self.assertAlmostEqual(t_res.get("t_statistic", t_res.get("statistic", 0.0)), 0.0, places=6)

        # Perfect-fit lm must NOT report F=0, p=1
        from multi_writer.data_studio.dataset import TabularDataset
        lm_ds = TabularDataset("LM", ["x", "y"], [[1.0, 2.0], [2.0, 4.0], [3.0, 6.0], [4.0, 8.0]])
        lm_res = RLibrary.lm("y ~ x", lm_ds)
        self.assertGreater(lm_res.r_squared, 0.9999)
        self.assertLess(lm_res.f_p_value, 1e-4)

        # 3x3 PCA eigenvalue accuracy vs numpy.linalg.eigvalsh
        if importlib.util.find_spec("numpy") is not None:
            import numpy as np
            X = [
                [1.0, 2.1, 3.0],
                [2.0, 3.9, 6.2],
                [3.0, 6.2, 8.8],
                [4.0, 7.8, 12.1],
                [5.0, 10.1, 15.0],
            ]
            pca_res = StatisticaEngine.pca(X)
            arr = np.array(X)
            corr = np.corrcoef(arr, rowvar=False)
            exact_eigs = sorted(np.linalg.eigvalsh(corr), reverse=True)
            got_eigs = sorted(pca_res["eigenvalues"], reverse=True)
            for g, e in zip(got_eigs, exact_eigs):
                self.assertAlmostEqual(g, float(e), places=4)

    def test_knime_pipeline_csv_linreg_joiner_missing_values(self):
        from multi_writer.data_studio.knime_pipeline import (
            CSVReaderNode, LinearRegressionNode, JoinerNode, MissingValueHandlerNode
        )
        from multi_writer.data_studio.dataset import TabularDataset

        # 1. CSVReaderNode actually reads filepath
        with tempfile.TemporaryDirectory() as td:
            csv_p = os.path.join(td, "sample.csv")
            with open(csv_p, "w", encoding="utf-8") as fh:
                fh.write("x,y\n10,20\n30,40\n")
            node = CSVReaderNode("csv1", config={"filepath": csv_p})
            out = node.execute([])
            self.assertEqual(out.columns, ["x", "y"])
            self.assertEqual(len(out.rows), 2)
            self.assertEqual(float(out.rows[0][0]), 10.0)

        # 2. LinearRegressionNode keeps (x, y) pairs aligned when y is invalid
        ds_lr = TabularDataset(
            name="LRTest",
            columns=["x", "y"],
            rows=[[1, "bad"], [2, 4], [3, 6], [4, 8], [5, 10]],
        )
        lr_node = LinearRegressionNode("lr1", config={"feature_column": "x", "target_column": "y"})
        lr_node.execute([ds_lr])
        self.assertAlmostEqual(lr_node.coefficients[0], 2.0, places=6)
        self.assertAlmostEqual(lr_node.intercept, 0.0, places=6)
        self.assertAlmostEqual(lr_node.r_squared, 1.0, places=6)

        # 3. JoinerNode preserves right join key on right/full outer join
        left = TabularDataset("Left", ["k", "lval"], [["a", 1]])
        right = TabularDataset("Right", ["k", "rval"], [["a", 10], ["c", 30]])
        joiner = JoinerNode("j1", config={"left_key": "k", "right_key": "k", "join_type": "outer"})
        joined = joiner.execute([left, right])
        k_idx = joined.columns.index("k")
        keys = [r[k_idx] for r in joined.rows]
        self.assertIn("c", keys)

        # 4. MissingValueHandlerNode supports median and skips text cols for mean
        ds_mv = TabularDataset(
            name="MVTest",
            columns=["num", "label"],
            rows=[[1.0, "ok"], [None, None], [3.0, "hi"], [100.0, "bye"]],
        )
        med_node = MissingValueHandlerNode("mv1", config={"strategy": "median"})
        out_med = med_node.execute([ds_mv])
        self.assertAlmostEqual(float(out_med.rows[1][0]), 3.0, places=6)
        self.assertNotEqual(out_med.rows[1][1], 0.0)

    def test_table_exporter_plotter_dashboard_story_analytics_asset_shelf(self):
        from multi_writer.data_studio.table_exporter import TableExporter
        from multi_writer.data_studio.plotter import TableauPlotterEngine
        from multi_writer.data_studio.dataset import TabularDataset
        from multi_writer.data_studio.dashboard_engine import ReactiveDashboard, KpiCard
        from multi_writer.data_studio.story_analytics import StoryAnalyticsExtractor
        import multi_writer.data_studio as ds_pkg

        # TableExporter backslash escaping must NOT turn a\b into a\textbackslash\{\}b
        esc = TableExporter.escape_latex(r"a\b & 50% {x}")
        self.assertIn(r"\textbackslash{}", esc)
        self.assertNotIn(r"\textbackslash\{\}", esc)
        self.assertIn(r"\&", esc)
        self.assertIn(r"\%", esc)

        # Plotter LaTeX export must use LaTeX escaping (no &amp;) and .pdf (not .svg)
        fig_tex = TableauPlotterEngine.to_latex_figure(
            image_path="figures/chart.svg", caption="Sales & Profit 100%", label="fig:sales"
        )
        self.assertNotIn("&amp;", fig_tex)
        self.assertIn(r"\&", fig_tex)
        self.assertIn("figures/chart.pdf", fig_tex)
        self.assertNotIn(".svg}", fig_tex)

        # Dashboard HTML escapes KPI values
        ds = TabularDataset("DashDS", ["val"], [[10]])
        dash = ReactiveDashboard(name="<script>alert(1)</script>", base_dataset=ds)
        dash.add_kpi(title="<b>KPI</b>", calculation=lambda d: 10.0, format_pattern="<img src=x onerror=1>{:,.1f}")
        dash_html = dash.render_html_dashboard()
        self.assertNotIn("<script>alert(1)</script>", dash_html)
        self.assertNotIn("<img src=x onerror=1>", dash_html)

        # Negative-only bar chart draws inside positive viewport coordinates
        from multi_writer.data_studio.plotter import PlotConfig
        neg_ds = TabularDataset("Neg", ["cat", "val"], [["A", -10], ["B", -25], ["C", -5]])
        neg_svg = TableauPlotterEngine.render_svg(
            neg_ds, PlotConfig(chart_type="bar", x_col="cat", y_col="val", title="Neg Bars")
        )
        ys = [float(m) for m in re.findall(r'<rect[^>]*\by="([^"]+)"', neg_svg)]
        self.assertTrue(len(ys) >= 3)
        self.assertTrue(all(y >= 0.0 for y in ys), f"Negative rect y coordinates: {ys}")

        # Asset shelf HTML escaping & SameFileError guard in source
        shelf_path = os.path.join(REPO_ROOT, "multi_writer", "data_studio", "asset_shelf.py")
        with open(shelf_path, "r", encoding="utf-8") as fh:
            shelf_src = fh.read()
        self.assertIn("html.escape", shelf_src)
        self.assertIn("SameFileError", shelf_src)

        # StoryAnalytics handles None pov_character and excludes Trash/Research
        class DummyItem:
            def __init__(self, id, title, type="text", parent_id=None, pov=None, words=100, tension=5):
                self.id = id
                self.title = title
                self.type = type
                self.parent_id = parent_id
                self.pov_character = pov
                self.word_count = words
                self.tension_rating = tension
                self.children = []

        class DummyProject:
            def __init__(self):
                self.title = "Test Novel"
                draft = DummyItem("f_draft", "Draft", type="folder")
                trash = DummyItem("f_trash", "Trash", type="folder")
                s1 = DummyItem("s1", "Scene 1", parent_id="f_draft", pov=None, words=200)
                s2 = DummyItem("s2", "Deleted Scene", parent_id="f_trash", pov="Ghost", words=500)
                draft.children = ["s1"]
                trash.children = ["s2"]
                self.items = {"f_draft": draft, "f_trash": trash, "s1": s1, "s2": s2}
                self.root_ids = ["f_draft", "f_trash"]

            def get_text(self, item_id):
                return "word " * self.items[item_id].word_count

            def get_word_count(self, item_id):
                return self.items[item_id].word_count

        pov_ds = StoryAnalyticsExtractor.extract_pov_balance_dataset(DummyProject())
        pov_names = [r[0] for r in pov_ds.rows]
        self.assertNotIn("Ghost", pov_names)

        # Deprecation note present in data_studio.__init__
        self.assertIn("DuckDB", ds_pkg.__doc__ or "")


class TestPreviewXSSAndEditorsHardening(unittest.TestCase):
    """D03, D14: Preview XSS closure, mermaid escaping, LaTeX & DOCX editor fixes."""

    def test_preview_renderer_blocks_math_xss_and_numbers_equations_sequentially(self):
        from multi_writer.editors.live_preview import PreviewRenderer

        payload = "Hello $<img src=x onerror=alert(1)>$ world"
        rendered = PreviewRenderer.render(payload)
        self.assertNotIn("<img", rendered.lower())
        self.assertIn("&lt;img", rendered)

        # Display math XSS also blocked inside rendered body
        disp_payload = "$$\n<svg onload=alert(1)>\n$$"
        rendered_disp = PreviewRenderer.render(disp_payload)
        body_match = re.search(r"<body>(.*?)</body>", rendered_disp, flags=re.DOTALL | re.IGNORECASE)
        body_html = body_match.group(1) if body_match else rendered_disp
        self.assertNotIn("<svg", body_html.lower())
        self.assertIn("&lt;svg", body_html)

        # Sequential equation numbering (1), (2)
        eqs = (
            "\\begin{equation}\nE = mc^2\n\\end{equation}\n\n"
            "\\begin{equation}\nF = ma\n\\end{equation}\n"
        )
        eq_html = PreviewRenderer.render(eqs)
        self.assertIn("(1)", eq_html)
        self.assertIn("(2)", eq_html)

    def test_mermaid_min_js_escapes_all_labels_and_blocks_xss(self):
        mjs_path = os.path.join(REPO_ROOT, "multi_writer", "ui", "assets", "mermaid.min.js")
        with open(mjs_path, "r", encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("function escapeHtml", src)
        self.assertIn("escapeHtml(n.label)", src)
        self.assertIn("escapeHtml(e.label)", src)
        self.assertIn("escapeHtml(p)", src)
        self.assertIn("escapeHtml(m.text)", src)

        node_bin = shutil.which("node")
        if node_bin:
            js_probe = (
                "const fs=require('fs');"
                f"const code=fs.readFileSync({json.dumps(mjs_path)},'utf8');"
                "const els=[{textContent:'graph LR\\nA[<img src=x onerror=1>] -->|<b>hi</b>| B',parentNode:{replaceChild(n){this.out=n.innerHTML;}}}];"
                "const win={};global.document={readyState:'loading',addEventListener(){},querySelectorAll(){return els;},createElement(){return {style:{},innerHTML:''};}};"
                "new Function('window',code)(win);win.mermaid.run();"
                "const out=els[0].parentNode.out;"
                "if(/<img|<b\\b/i.test(out)){process.exit(2);}"
                "if(!out.includes('&lt;img')){process.exit(3);}"
            )
            proc = subprocess.run(
                [node_bin, "-e", js_probe],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(proc.returncode, 0, f"Node mermaid probe failed: {proc.stderr}")

    def test_latex_editor_math_dropdown_compiler_hardening_and_hyperref_last(self):
        _ensure_qt_app()
        from multi_writer.editors.latex_editor import (
            LaTeXPreambleManager, OverleafLaTeXEditor, OfflinePDFCompiler
        )

        # hyperref must be the final \usepackage in default preamble
        preamble = LaTeXPreambleManager.get_default_preamble()
        pkg_lines = [l.strip() for l in preamble.splitlines() if l.strip().startswith("\\usepackage")]
        self.assertIn("hyperref", pkg_lines[-1])

        # Math dropdown mapping parity (indices 5=Limit, 6=Vector, 7=pmatrix, 8=bmatrix, 9=cases, 10=align)
        self.assertEqual(len(OverleafLaTeXEditor.MATH_TOOL_ENTRIES), 11)
        expected_substrings = {
            1: "\\frac",
            2: "\\sqrt",
            3: "\\int_",
            4: "\\sum_",
            5: "\\lim_",
            6: "\\vec{v}",
            7: "pmatrix",
            8: "bmatrix",
            9: "\\begin{cases}",
            10: "\\begin{align}",
        }
        for idx, token in expected_substrings.items():
            ed = OverleafLaTeXEditor()
            ed._insert_math_tool(idx)
            self.assertIn(token, ed.get_text(), f"Math dropdown idx {idx} mismatch")

        # OfflinePDFCompiler passes selected engine, -no-shell-escape, --, and sanitizes job_name
        with tempfile.TemporaryDirectory() as td:
            with patch.object(OfflinePDFCompiler, "detect_available_engines", return_value=["pdflatex", "xelatex"]):
                with patch("multi_writer.editors.latex_editor.subprocess.run") as mock_run:
                    mock_run.return_value.stdout = ""
                    OfflinePDFCompiler.compile(
                        "\\documentclass{article}\\begin{document}ok\\end{document}",
                        engine="XeLaTeX",
                        output_dir=td,
                        job_name="--evil",
                    )
                    cmd = mock_run.call_args[0][0]
                    env = mock_run.call_args[1]["env"]
                    self.assertEqual(cmd[0], "xelatex")
                    self.assertIn("-no-shell-escape", cmd)
                    self.assertIn("--", cmd)
                    self.assertFalse(os.path.basename(cmd[-1]).startswith("-"))
                    self.assertEqual(env.get("openin_any"), "p")
                    self.assertEqual(env.get("openout_any"), "p")

    def test_docx_editor_empty_doc_readability_and_footnote_increment(self):
        from multi_writer.editors.docx_editor import DocxEditorTab
        from multi_writer.export.docx_export import DocxEngine

        # Empty-doc readability must include avg_words_per_sentence
        empty_stats = DocxEngine.calculate_readability("")
        self.assertEqual(empty_stats["avg_words_per_sentence"], 0.0)

        class MockCursor:
            def __init__(self, ed):
                self._ed = ed
            def insertText(self, t):
                self._ed._text += t

        class MockTextEdit:
            def __init__(self):
                self._text = ""
            def toPlainText(self):
                return self._text
            def textCursor(self):
                return MockCursor(self)
            def append(self, t):
                self._text += "\n" + t

        class MockDocxTab:
            def __init__(self):
                self.editor = MockTextEdit()
            def get_text(self):
                return self.editor.toPlainText()
            def isVisible(self):
                return False

        tab = MockDocxTab()
        # Empty-doc readability dialog must NOT raise KeyError
        DocxEditorTab._show_readability_dialog(tab)

        # Footnote numbering increments by +1 ([^1], [^2], [^3]), NOT +2!
        DocxEditorTab._insert_footnote(tab)
        DocxEditorTab._insert_footnote(tab)
        DocxEditorTab._insert_footnote(tab)
        txt = tab.get_text()
        self.assertIn("[^1]", txt)
        self.assertIn("[^2]", txt)
        self.assertIn("[^3]", txt)
        self.assertNotIn("[^4]", txt)
        self.assertNotIn("[^5]", txt)


class TestExportAndMainWindowHardening(unittest.TestCase):
    """D05, D06, D09, D13, D14: Exporters, DOCX tables/XML, MainWindow & AssistantPane."""

    def test_export_latex_preserves_fenced_code_and_overleaf_no_double_wrap(self):
        from multi_writer.export.exporter import ManuscriptExporter

        md = "# Code Demo\n\n```python\nx=1\n```\n\n```\ny=2\n```\n"
        tex = ManuscriptExporter.export_latex(md)
        self.assertIn("\\begin{lstlisting}[language=Python]\nx=1\n\\end{lstlisting}", tex)
        self.assertIn("\\begin{verbatim}\ny=2\n\\end{verbatim}", tex)
        self.assertIn("\\usepackage{listings}", tex)
        self.assertNotIn("\\texttt{python", tex)

        with tempfile.TemporaryDirectory() as td:
            zip_p = os.path.join(td, "overleaf.zip")
            raw_tex = "\\documentclass{article}\n\\begin{document}\nHello.\n\\end{document}\n"
            ManuscriptExporter.export_overleaf_package(raw_tex, zip_p)
            with zipfile.ZipFile(zip_p, "r") as zf:
                bundled = zf.read("main.tex").decode("utf-8")
            self.assertEqual(bundled.count("\\documentclass"), 1)

    def test_export_quarto_hardening(self):
        from multi_writer.export.exporter import ManuscriptExporter

        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                ManuscriptExporter.export_quarto("hi", os.path.join(td, "doc.--bad"))

            out_pdf = os.path.join(td, "paper.pdf")
            with patch("multi_writer.export.exporter.subprocess.run") as mock_run:
                ok = ManuscriptExporter.export_quarto("# Title\nBody", out_pdf)
                self.assertTrue(ok)
                cmd = mock_run.call_args[0][0]
                self.assertIn("--no-execute", cmd)
                self.assertIn("--", cmd)
                # Ensure no temp .qmd left next to output_path
                self.assertFalse(os.path.exists(out_pdf + ".temp.qmd"))

    def test_docx_export_tables_xml_non_duplication_and_mail_merge_sanitization(self):
        from multi_writer.export.docx_export import DocxEngine

        with tempfile.TemporaryDirectory() as td:
            docx_p = os.path.join(td, "tables.docx")
            md = "# Results\n\nBefore table.\n\n| Metric | Value |\n| --- | --- |\n| Precision | 0.99 |\n\nAfter table.\n"
            DocxEngine.export_docx(md, docx_p, title="Report", author="Author")

            if DocxEngine.is_available():
                import docx as pydocx
                doc = pydocx.Document(docx_p)
                self.assertEqual(len(doc.tables), 1)
                self.assertEqual(doc.tables[0].cell(0, 0).text.strip(), "Metric")
                self.assertEqual(doc.tables[0].cell(1, 1).text.strip(), "0.99")

            xml_md = DocxEngine._import_via_xml(docx_p)
            self.assertEqual(xml_md.count("Precision"), 1)
            self.assertEqual(xml_md.count("0.99"), 1)
            self.assertLess(xml_md.index("Before table"), xml_md.index("Precision"))
            self.assertLess(xml_md.index("Precision"), xml_md.index("After table"))

            merge_dir = os.path.join(td, "merge")
            created = DocxEngine.mail_merge_to_files(
                "Dear {{name}},",
                [{"name": "../../evil_escape"}],
                merge_dir,
                filename_pattern="{name}_{i}.docx",
            )
            self.assertEqual(len(created), 1)
            self.assertTrue(os.path.realpath(created[0]).startswith(os.path.realpath(merge_dir) + os.sep))

    def test_main_window_and_assistant_pane_ast_hardening(self):
        mw_path = os.path.join(REPO_ROOT, "multi_writer", "ui", "main_window.py")
        with open(mw_path, "r", encoding="utf-8") as fh:
            mw_src = fh.read()
        mw_tree = ast.parse(mw_src, filename=mw_path)

        imported = {
            alias.name
            for node in ast.walk(mw_tree)
            if isinstance(node, ast.Import)
            for alias in node.names
        }
        self.assertIn("re", imported)
        self.assertNotIn("authors_display()", mw_src)
        self.assertNotIn("docx_editor_tab", mw_src)
        self.assertNotIn("self.binder.populate(", mw_src)
        self.assertIn("self.docx_tab", mw_src)
        self.assertIn("_doc_editor_modes", mw_src)
        self.assertIn("save_debounce_timer", mw_src)
        self.assertIn("compile_overleaf_docx", mw_src)
        self.assertIn("save_to_project", mw_src)
        self.assertIn("asset_shelf.setVisible", mw_src)

        # Verify every self.inspector.load_item(...) call passes 2 arguments (project, item_id)
        load_item_calls = []
        for node in ast.walk(mw_tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "load_item"
            ):
                load_item_calls.append((node.lineno, len(node.args)))
        self.assertGreaterEqual(len(load_item_calls), 4)
        for lineno, argc in load_item_calls:
            self.assertEqual(argc, 2, f"main_window.py:{lineno} inspector.load_item called with {argc} args")

        # Verify assistant_pane.py removes QThread.terminate(), os.environ GEMINI_API_KEY, and wires btn_analyze
        ap_path = os.path.join(REPO_ROOT, "multi_writer", "ui", "assistant_pane.py")
        with open(ap_path, "r", encoding="utf-8") as fh:
            ap_src = fh.read()
        ast.parse(ap_src, filename=ap_path)
        self.assertNotIn(".terminate()", ap_src)
        self.assertIn("requestInterruption", ap_src)
        self.assertNotIn('os.environ["GEMINI_API_KEY"]', ap_src)
        self.assertIn("btn_analyze.clicked.connect", ap_src)


if __name__ == "__main__":
    unittest.main()
