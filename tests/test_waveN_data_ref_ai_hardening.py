"""
Multi-Writer — Wave N Hardening Test Suite (Data Studio, References & Offline AI)
================================================================================
Covers every Wave N CRIT and HIGH hardening fix across the 15 owned modules:
  1. CalcWorkbook & TabularDataset sparse range caps, non-finite guards, depth guards
  2. TableExporter thesis-grade LaTeX options, Unicode escaping, DOCX/MD/XLSX safety
  3. SQL Studio DuckDB/SQLite sandboxing, Notebook Kernel isolation/XSS, XLSX safety
  4. StatEngine NaN/Inf/binary-indicator guards, Plotter/PublicationPlotter/SVG XSS
  5. Zotero v6/v7/v8 & Mendeley locked-DB snapshots, SSRF/XXE, CSL escaping & 2024a/b, PDF safety
  6. OfflineAI 30x redirect & StrictAirGapPolicy, RAM NaN/Inf, hallucination guard, Skills tokens/YAML
"""

from __future__ import annotations

import ast
import http.server
import io
import json
import math
import os
import pathlib
import re
import socketserver
import sqlite3
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
import zlib
from unittest import mock

from multi_writer.ai.offline_ai import (
    LocalAIConfig,
    OfflineAIEngine,
    _normalize_mapreduce_documents,
    audit_ai_response_numbers,
    build_safe_ai_opener,
    build_tracked_change_patch,
    check_ram_budget_for_tier,
)
from multi_writer.ai.skills import (
    BUILTIN_SKILLS,
    OfflineAISkill,
    SkillRegistry,
    _precheck_citation_highlight_entailment,
    _precheck_latex_biblatex_auditor,
    _precheck_reviewer_rebuttal_drafter,
    estimate_token_count,
    parse_custom_skill_markdown,
)
from multi_writer.core.security import AirGapBlockedError, SecurityError, StrictAirGapPolicy
from multi_writer.data_studio.calc_workbook import (
    MAX_FORMULA_DEPTH,
    MAX_RANGE_CELLS,
    CalcWorkbook,
)
from multi_writer.data_studio.dataset import TabularDataLoader, TabularDataset
from multi_writer.data_studio.notebook_kernel import (
    NotebookDocument,
    PersistentPythonKernel,
    ReactiveWidgetRegistry,
    render_outputs_to_html,
)
from multi_writer.data_studio.plotter import (
    PlotConfig,
    TableauPlotterEngine,
    _sanitize_svg_string,
)
from multi_writer.data_studio.publication_plotter import (
    PublicationPlotConfig,
    PublicationPlotterEngine,
)
from multi_writer.data_studio.sql_studio import (
    OfflineSqlEngine,
    attach_parquet_duckdb,
)
from multi_writer.data_studio.stat_engine import (
    BiostatsEngine,
    ExcelEngine,
    RLibrary,
    StataEngine,
    StatisticaEngine,
)
from multi_writer.data_studio.svg_annotator import (
    AnnotationLayer,
    SvgAnnotationCanvas,
)
from multi_writer.data_studio.table_exporter import (
    TableExporter,
    TableFormatSpec,
)
from multi_writer.data_studio.xlsx_export import XlsxExporter
from multi_writer.references.csl_engine import OfflineCslEngine
from multi_writer.references.manager import (
    ReferenceItem,
    ReferenceManager,
    _http_get_text,
    _validate_public_https_url,
)
from multi_writer.references.pdf_reader import (
    EncryptedPdfError,
    LocalPdfDocument,
    _fallback_extract_pdf_pages_pure_python,
    format_highlight_quote,
)


class _RedirectHandler(http.server.BaseHTTPRequestHandler):
    redirect_target = "http://169.254.169.254/latest/meta-data/"

    def do_GET(self):
        self.send_response(302)
        self.send_header("Location", self.redirect_target)
        self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length:
            self.rfile.read(length)
        self.send_response(302)
        self.send_header("Location", self.redirect_target)
        self.end_headers()

    def log_message(self, format, *args):
        return None


# ==============================================================================
# 1. CalcWorkbook & TabularDataset Hardening
# ==============================================================================

class TestWaveNCalcAndDatasetHardening(unittest.TestCase):
    def test_calc_workbook_sparse_huge_range_fast_and_dense_cap(self):
        wb = CalcWorkbook()
        sh = wb.get_sheet("Sheet1")
        sh.set_cell_by_ref("A1", 10)
        sh.set_cell_by_ref("B2", 25)
        sh.set_cell_by_ref("ZZ50000", 5)

        t0 = time.monotonic()
        sh.set_cell_by_ref("C1", "=SUM(A1:ZZ99999)")
        val = wb.evaluate_formula("=SUM(A1:ZZ99999)", sh)
        elapsed = time.monotonic() - t0
        self.assertEqual(val, 40.0)
        self.assertLess(elapsed, 2.0)

        # Dense 2D range exceeding MAX_RANGE_CELLS must return #RANGE! cleanly
        dense_res = wb.evaluate_formula("=INDEX(A1:ZZ5000, 1, 1)", sh)
        self.assertEqual(dense_res, "#RANGE!")
        self.assertEqual(MAX_RANGE_CELLS, 50_000)

    def test_calc_workbook_non_finite_round_int_casts_and_if_depth(self):
        wb = CalcWorkbook()
        sh = wb.get_sheet("Sheet1")
        sh.set_cell_by_ref("A1", float("inf"))
        sh.set_cell_by_ref("A2", float("nan"))
        sh.set_cell_by_ref("A3", 3.14159)

        self.assertEqual(wb.evaluate_formula("=ROUNDUP(A1, 2)", sh), "#NUM!")
        self.assertEqual(wb.evaluate_formula("=ROUNDDOWN(A1, 2)", sh), "#NUM!")
        self.assertEqual(wb.evaluate_formula("=ROUND(A2, 2)", sh), "#NUM!")
        self.assertEqual(wb.evaluate_formula("=ROUNDUP(A3, A1)", sh), "#NUM!")
        self.assertEqual(wb.evaluate_formula("=LEFT(\"hello\", A1)", sh), "#NUM!")
        self.assertEqual(wb.evaluate_formula("=CHOOSE(A2, 1, 2)", sh), "#NUM!")

        # Deeply nested IF must hit MAX_FORMULA_DEPTH safely instead of RecursionError
        deep_if = "1"
        for _ in range(MAX_FORMULA_DEPTH + 40):
            deep_if = f"IF(1=1, {deep_if}, 0)"
        res = wb.evaluate_formula("=" + deep_if, sh)
        self.assertIn(res, ("#REF!", "#VALUE!", "#NUM!", "#ERROR!"))

        # A0 invalid coordinate guard
        with self.assertRaises(ValueError):
            sh.set_cell_by_ref("A0", 123)

    def test_dataset_huge_range_formula_and_csv_excel_sqlite_guards(self):
        ds = TabularDataset("T", ["A", "B"], [[10, 20], [30, 40]])
        t0 = time.monotonic()
        total = ds.evaluate_cell_formula("=SUM(A1:ZZ99999)")
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertEqual(total, 100.0)

        # CSV UTF-8 BOM + NUL stripping + ragged rows
        ds_csv = TabularDataLoader.load_csv_string("\ufeffcol1,col2\n1\x00\n2,3,4\n")
        self.assertEqual(ds_csv.columns[0], "col1")
        self.assertEqual(len(ds_csv.rows), 2)
        self.assertEqual(len(ds_csv.rows[0]), len(ds_csv.columns))

        # SQLite non-finite limit guard
        with tempfile.TemporaryDirectory(prefix="mw_wN_ds_") as td:
            db_path = os.path.join(td, "sample.sqlite")
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE items (x INTEGER)")
            conn.execute("INSERT INTO items VALUES (1), (2)")
            conn.commit()
            conn.close()
            with self.assertRaises(ValueError):
                TabularDataLoader.load_sqlite_table(db_path, "items", limit=float("inf"))  # type: ignore[arg-type]


# ==============================================================================
# 2. TableExporter Thesis Parity & Output Safety
# ==============================================================================

class TestWaveNTableExporterHardening(unittest.TestCase):
    def _sample_ds(self) -> TabularDataset:
        return TabularDataset(
            "CohortBench",
            ["Cohort", "Metric", "Value", "Ref"],
            [
                ["Cohort A", "Sensitivity ≤ 95% ± 1.2%", "0.942 × 10²", r"See \cite{smith2024} and \ref{fig:roc}"],
                ["Cohort A", "Specificity ≥ 99%†‡§", "0.991", r"Danger \write18{id}"],
                ["[leading] Cohort B", "F1 Score", "0.960", r"See \eqref{eq:f1}"],
            ],
        )

    def test_thesis_grade_latex_tabularx_longtable_landscape_multirow_refs_unicode(self):
        ds = self._sample_ds()
        spec = TableFormatSpec(
            table_env="tabularx",
            col_spec=r"l X c l",
            landscape=True,
            header_groups=[("Metrics", 2, 4)],
            row_spans=[(0, 0, 2)],
            multirow_headers=True,
            preserve_latex_refs=True,
            table_notes=[r"Thresholds with \cite{jones2023} and ≤ ≥ † ‡ § ± ×."],
            caption="Benchmark Performance",
            label="tab:bench} \\write18{evil",
        )
        tex = TableExporter.to_latex(ds, spec=spec)
        self.assertIn(r"\begin{landscape}", tex)
        self.assertIn(r"\end{landscape}", tex)
        self.assertIn(r"\begin{tabularx}{\textwidth}{l X c l}", tex)
        self.assertIn(r"\multicolumn{3}{c}{\textbf{Metrics}}", tex)
        self.assertIn(r"\multirow{2}{*}{Cohort A}", tex)
        self.assertIn(r"\multirow{2}{*}{\textbf{Cohort}}", tex)
        self.assertIn(r"\cite{smith2024}", tex)
        self.assertIn(r"\ref{fig:roc}", tex)
        self.assertIn(r"\eqref{eq:f1}", tex)
        self.assertIn(r"\textbackslash{}write18", tex)
        self.assertIn(r"$\le$", tex)
        self.assertIn(r"$\ge$", tex)
        self.assertIn(r"\textdagger{}", tex)
        self.assertIn(r"\textdaggerdbl{}", tex)
        self.assertIn(r"\S{}", tex)
        self.assertIn(r"$\pm$", tex)
        self.assertIn(r"$\times$", tex)
        self.assertIn(r"\begin{tablenotes}", tex)
        self.assertIn(r"\cite{jones2023}", tex)
        # Leading '[' in col 0 must be braced as {[} so LaTeX does not misparse row spacing
        self.assertIn("{[}leading] Cohort B", tex)
        # Label injection sanitized
        self.assertNotIn(r"\write18{evil", tex)

        # Longtable mode check
        spec_lt = TableFormatSpec(use_longtable=True, caption="Long Results", label="tab:long")
        tex_lt = TableExporter.to_latex(ds, spec=spec_lt)
        self.assertIn(r"\begin{longtable}", tex_lt)
        self.assertIn(r"\endfirsthead", tex_lt)
        self.assertIn(r"\endhead", tex_lt)

    def test_docx_control_chars_wide_40col_markdown_xss_xlsx_formulas_and_nonfinite_spec(self):
        # 40-column dataset with XML 1.0 control chars and formula-looking strings
        cols = [f"C{i}" for i in range(40)]
        row0 = ["=SUM(A1:A10)", "val\x00\x0b\x0cbad"] + [f"v{i}" for i in range(2, 40)]
        wide_ds = TabularDataset("Wide40", cols, [row0])

        with tempfile.TemporaryDirectory(prefix="mw_wN_tbl_") as td:
            docx_path = os.path.join(td, "wide.docx")
            TableExporter.to_docx_table(wide_ds, output_path=docx_path)
            with zipfile.ZipFile(docx_path, "r") as zf:
                doc_xml = zf.read("word/document.xml").decode("utf-8")
            # Every DXA gridCol / tcW width must be strictly positive (no negative widths!)
            widths = [int(m) for m in re.findall(r'w:w="(-?\d+)"', doc_xml)]
            self.assertTrue(len(widths) >= 40)
            self.assertTrue(all(w > 0 for w in widths), f"Found non-positive DXA widths: {widths[:10]}")
            self.assertNotIn("\x00", doc_xml)
            self.assertNotIn("\x0b", doc_xml)

            # XLSX must NOT auto-promote raw '=SUM(...)' cell strings to live <f> formulas
            xlsx_path = os.path.join(td, "safe.xlsx")
            TableExporter.to_xlsx_table(wide_ds, output_path=xlsx_path)
            with zipfile.ZipFile(xlsx_path, "r") as zf:
                sheet_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertNotIn("<f>", sheet_xml)

        # Markdown XSS & HTML comment breakout prevention
        xss_ds = TabularDataset(
            "Xss",
            ["Header\nLine2", "Body"],
            [["<script>alert(1)</script>", "safe"]],
        )
        md = TableExporter.to_markdown(
            xss_ds,
            short_caption="Break ---> <script>evil()</script>",
            caption="Cap",
        )
        self.assertNotIn("<script>", md.lower())
        self.assertNotIn("--->", md)

        # Non-finite indices in TableFormatSpec normalizers must never crash
        bad_spec = TableFormatSpec(
            header_groups=[(float("inf"), 1, "Bad")],  # type: ignore[list-item]
            highlight_rows=[float("nan"), 0],  # type: ignore[list-item]
            bold_cells=[(float("inf"), 0)],  # type: ignore[list-item]
            row_spans=[(float("nan"), 0, 2)],  # type: ignore[list-item]
        )
        out = TableExporter.to_latex(xss_ds, spec=bad_spec)
        self.assertIn(r"\begin{tabular}", out)

        # export_multi_panel_table(fmt=None) must not crash with AttributeError (falls back cleanly to latex)
        mp_out = TableExporter.export_multi_panel_table([("P1", xss_ds)], fmt=None)  # type: ignore[arg-type]
        self.assertIsInstance(mp_out, str)
        self.assertIn(r"\begin{tabular}", mp_out)


# ==============================================================================
# 3. SQL Studio, Notebook Kernel & XLSX Export Hardening
# ==============================================================================

class TestWaveNSqlNotebookXlsxHardening(unittest.TestCase):
    def test_sql_studio_duckdb_sandbox_sqlite_multistmt_rw_attach_and_inf_limits(self):
        # DuckDB query sandbox blocks COPY TO / ATTACH / INSTALL / LOAD even before running
        with tempfile.TemporaryDirectory(prefix="mw_wN_sql_") as td:
            fake_pq = os.path.join(td, "data.parquet")
            pathlib.Path(fake_pq).write_bytes(b"PAR1")
            for hostile_q in (
                "COPY (SELECT 1) TO '/tmp/pwn.csv'",
                "ATTACH '/tmp/x.db' AS x",
                "INSTALL httpfs; LOAD httpfs",
                "SELECT 1; DROP TABLE t",
            ):
                res = attach_parquet_duckdb(fake_pq, query=hostile_q)
                self.assertFalse(res["ok"])
                self.assertTrue(
                    "blocked" in res["error"].lower()
                    or "only single" in res["error"].lower()
                    or "not installed" in res["error"].lower(),
                    f"Unexpected DuckDB response for {hostile_q!r}: {res}",
                )

            eng = OfflineSqlEngine(read_only=False)
            try:
                eng.register_dataset("nums", TabularDataset("nums", ["x"], [[1], [2], [3]]))
                # RW sandbox must still block SQLite ATTACH on arbitrary disk path
                rw_attach = eng.execute_query(f"ATTACH DATABASE '{os.path.join(td, 'escape.db')}' AS ext")
                self.assertFalse(rw_attach["ok"])
                self.assertIn("not authorized", rw_attach["error"].lower())

                # Multi-statement SQLite Warning handled cleanly (returns ok=False instead of raising)
                multi_res = eng.execute_query("SELECT 1; SELECT 2")
                self.assertFalse(multi_res["ok"])

                # Inf / NaN page & limit guards: cleanly rejected (no OverflowError/crash)
                paged_inf = eng.execute_query_paged("SELECT * FROM nums", page=float("inf"), page_size=float("nan"))  # type: ignore[arg-type]
                self.assertFalse(paged_inf["ok"])
                self.assertIn("finite", paged_inf["error"].lower())

                # Trailing SQL '-- comment' works cleanly in paged subquery wrapper
                paged_ok = eng.execute_query_paged("SELECT * FROM nums -- trailing comment", page=1, page_size=10)
                self.assertTrue(paged_ok["ok"])
                self.assertEqual(paged_ok["row_count"], 3)

                inf_lim = eng.execute_query("SELECT * FROM nums", max_rows=float("inf"), timeout_sec=float("nan"))  # type: ignore[arg-type]
                self.assertFalse(inf_lim["ok"])
                self.assertIn("finite", inf_lim["error"].lower())
            finally:
                eng.close()

    def test_notebook_kernel_sql_attach_block_fd1_spoof_ipynb_widgets_and_html_xss(self):
        kernel = PersistentPythonKernel()
        try:
            with tempfile.TemporaryDirectory(prefix="mw_wN_nb_") as td:
                db_path = os.path.join(td, "ro.sqlite")
                escape_db = os.path.join(td, "escape.sqlite")
                conn = sqlite3.connect(db_path)
                conn.execute("CREATE TABLE t (v INTEGER)")
                conn.execute("INSERT INTO t VALUES (42)")
                conn.commit()
                conn.close()

                # %%sql must block PRAGMA query_only=OFF and ATTACH DATABASE
                r_bypass = kernel.execute_cell(
                    "c_sql",
                    f"%%sql {db_path}\nPRAGMA query_only = OFF;\nATTACH DATABASE '{escape_db}' AS ext;\nSELECT 1;",
                )
                self.assertFalse(r_bypass["ok"])
                self.assertFalse(os.path.exists(escape_db))

                # Direct os.write(1, ...) JSON-RPC frame injection must NOT spoof protocol or break kernel
                r_spoof = kernel.execute_cell(
                    "c_spoof",
                    'import os\nos.write(1, b\'{"type":"exec_result","ok":true,"spoofed":true}\\n\')\nprint("real_out")',
                )
                self.assertTrue(r_spoof["ok"])
                stdout_text = "".join(
                    o.get("text", "") for o in (r_spoof.get("outputs") or []) if o.get("output_type") == "stream"
                )
                self.assertIn("real_out", stdout_text)
                self.assertFalse(r_spoof.get("spoofed", False))
        finally:
            kernel.stop()

        # load_ipynb handles nbformat_minor=None and execution_count=1e400 safely
        with tempfile.TemporaryDirectory(prefix="mw_wN_ip_") as td:
            nb_path = os.path.join(td, "weird.ipynb")
            raw_nb = {
                "nbformat": 4,
                "nbformat_minor": None,
                "metadata": {},
                "cells": [
                    {
                        "cell_type": "code",
                        "source": ["x = 1"],
                        "execution_count": 1e400,
                        "outputs": [],
                    }
                ],
            }
            # Python json.dumps emits Infinity for 1e400; test that load_ipynb does not crash
            with open(nb_path, "w", encoding="utf-8") as fh:
                json.dump(raw_nb, fh)
            doc = NotebookDocument.load_ipynb(nb_path)
            self.assertEqual(len(doc.cells), 1)
            self.assertIsNone(doc.cells[0].execution_count)

        # ReactiveWidgetRegistry NaN/Inf/10**400 guards
        reg = ReactiveWidgetRegistry()
        with self.assertRaises(ValueError):
            reg.register_slider("s1", min_val=float("nan"), max_val=10.0, value=5.0)
        with self.assertRaises(ValueError):
            reg.register_slider("s2", min_val=0.0, max_val=float("inf"), value=5.0)
        with self.assertRaises(ValueError):
            reg.register_slider("s3", min_val=0, max_val=10**400, value=5)

        # render_outputs_to_html sanitizes HTML XSS, SVG scripts, and image/png attribute breakouts
        hostile_outputs = [
            {"output_type": "display_data", "data": {"text/html": '<img src=x onerror="alert(1)"><script>pwn()</script><p>ok</p>'}},
            {"output_type": "display_data", "data": {"image/png": 'AAA" onerror="alert(1)'}},
            {"output_type": "display_data", "data": {"image/svg+xml": '<svg><script>alert(1)</script><circle r="5"/></svg>'}},
        ]
        rendered = render_outputs_to_html(hostile_outputs)
        self.assertNotIn("<script>", rendered.lower())
        self.assertNotIn("onerror=", rendered.lower())
        self.assertIn("<p>ok</p>", rendered)

    def test_xlsx_export_no_auto_formula_zz5000_oom_ctrl_sheets_and_inf_ysplit(self):
        with tempfile.TemporaryDirectory(prefix="mw_wN_xlsx_") as td:
            # 1. Plain '=1+1' string must NOT become <f> unless allow_inline_formulas=True
            out_path = os.path.join(td, "no_formula.xlsx")
            XlsxExporter.export_sheets_to_xlsx(
                {
                    "Bad\x00Name'": {
                        "columns": ["A", "B"],
                        "rows": [["=CMD|' /C calc'!A0", "1,2,3"]],
                        "freeze_rows": float("inf"),
                    }
                },
                out_path,
            )
            with zipfile.ZipFile(out_path, "r") as zf:
                sxml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
                wbxml = zf.read("xl/workbook.xml").decode("utf-8")
            self.assertNotIn("<f>", sxml)
            self.assertNotIn('ySplit="inf"', sxml.lower())
            self.assertNotIn("\x00", wbxml)
            # "1,2,3" must be preserved as text, not parsed as numeric 123, and no formulas created
            imported = XlsxExporter.import_xlsx_raw(out_path)
            first_sheet = next(iter(imported.values()))
            self.assertEqual(first_sheet["cells"][(1, 1)], "1,2,3")
            self.assertEqual(first_sheet["formulas"], {})

            # 2. 1-cell ZZ5000 bomb must be blocked on import instead of OOM allocating 3.5M cells
            bomb_path = os.path.join(td, "zz5000_bomb.xlsx")
            with zipfile.ZipFile(bomb_path, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(
                    "xl/workbook.xml",
                    '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                    '<sheets><sheet name="S1" sheetId="1" r:id="rId1"/></sheets></workbook>',
                )
                zf.writestr(
                    "xl/_rels/workbook.xml.rels",
                    '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
                    '</Relationships>',
                )
                zf.writestr(
                    "xl/worksheets/sheet1.xml",
                    '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    '<sheetData><row r="5000"><c r="ZZ5000" t="n"><v>1</v></c></row></sheetData></worksheet>',
                )
            with self.assertRaises(ValueError):
                XlsxExporter.import_xlsx_sheets(bomb_path)


# ==============================================================================
# 4. StatEngine, Plotter, PublicationPlotter & SVG Annotator Hardening
# ==============================================================================

class TestWaveNStatsPlotterSvgHardening(unittest.TestCase):
    def test_stat_engine_nan_inf_and_binary_indicator_guards(self):
        # t_test(mu=NaN) MUST raise ValueError and NEVER return p_value == 0.0
        with self.assertRaises(ValueError):
            RLibrary.t_test([1.0, 2.0, 3.0], mu=float("nan"))
        with self.assertRaises(ValueError):
            RLibrary.t_test([1.0, 2.0, 3.0], mu=float("inf"))

        # kaplan_meier / log_rank_test / roc_pr_calibration_metrics filter NaN events instead of bool(nan)==True
        km = BiostatsEngine.kaplan_meier([1.0, 2.0, 3.0, 4.0], [1, float("nan"), 0, 1])  # type: ignore[list-item]
        self.assertEqual(km["n_total"], 3)
        self.assertEqual(sum(km["n_events"]), 2)

        lr = BiostatsEngine.log_rank_test([1, 2, 3], [1, float("nan"), 0], [2, 4, 5], [1, 0, 1])  # type: ignore[list-item]
        self.assertTrue(math.isfinite(lr["p_value"]))

        roc = BiostatsEngine.roc_pr_calibration_metrics(
            [1, 0, float("nan"), 1, 0],  # type: ignore[list-item]
            [0.9, 0.1, 0.8, 0.7, 0.2],
        )
        self.assertEqual(roc["n_obs"], 4)

        # NON_FINITE_INT_CAST guards in fisher_exact_2x2, clopper_pearson_ci, bootstrap_ci
        with self.assertRaises(ValueError):
            BiostatsEngine.fisher_exact_2x2(float("inf"), 1, 1, 1)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            BiostatsEngine.clopper_pearson_ci(float("nan"), 10)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            BiostatsEngine.bootstrap_ci([1.0, 2.0, 3.0], lambda xs: sum(xs) / len(xs), n_boot=float("inf"))  # type: ignore[arg-type]

        # process_capability zero-variance outside spec limits -> -inf Cpk, 1e6 PPM
        cap = StatisticaEngine.process_capability([10.0, 10.0, 10.0], usl=5.0, lsl=1.0)
        self.assertEqual(cap["PPM_defective"], 1_000_000.0)
        self.assertEqual(cap["cpk"], float("-inf"))

        # ExcelEngine.VLOOKUP rejects col_index < 1 (no Python row[-1] wraparound!)
        self.assertIsNone(ExcelEngine.VLOOKUP("a", [["a", 1]], 0))
        self.assertIsNone(ExcelEngine.VLOOKUP("a", [["a", 1]], -1))

        # StataEngine.summarize ignores NaN/Inf cleanly
        s = StataEngine.summarize([1.0, 2.0, float("nan"), float("inf"), 3.0])
        self.assertEqual(s["obs"], 3)

    def test_plotter_compact_arc_no_hang_subnormal_hist_and_pub_plotter_guards(self):
        # Compact W3C SVG arc flags ("01") MUST terminate immediately (previously infinite loop!)
        t0 = time.monotonic()
        subpaths = TableauPlotterEngine._parse_svg_path_subpaths("M 0 0 A10 10 0 01 20 20")
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertGreaterEqual(len(subpaths), 1)

        # Subnormal histogram span must not raise ZeroDivisionError
        ds_sub = TabularDataset("Sub", ["v"], [[0.0], [1e-323], [0.0]])
        cfg = PlotConfig(chart_type="histogram", x_col="v", y_col="v", width=400, height=300)
        svg = TableauPlotterEngine.render_svg(ds_sub, cfg)
        self.assertIn("<svg", svg)

        # PublicationPlotter NaN/Inf DPI & dimensions guarded + <!-- lof: --> comment breakout escaped
        ds_bar = TabularDataset("Bar", ["k", "v"], [["A", 1.0], ["B", 2.0]])
        pcfg = PublicationPlotConfig(
            chart_type="bar",
            x_col="k",
            y_col="v",
            width_mm=float("nan"),
            height_mm=float("inf"),
        )
        png_bytes = PublicationPlotterEngine.render_png_bytes(ds_bar, pcfg, dpi=float("inf"))  # type: ignore[arg-type]
        self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

        lof_md = PublicationPlotterEngine.format_figure_caption_markup(
            "Break ---> <script>alert(1)</script>",
            "Full caption",
            fmt="markdown",
        )
        self.assertNotIn("--->", lof_md)
        self.assertNotIn("<script>", lof_md.lower())

    def test_svg_annotator_blocks_all_5_xss_bypasses_and_billion_laughs(self):
        # 1. Billion Laughs / ENTITY DTD bomb blocked
        billion_laughs = (
            '<?xml version="1.0"?>'
            '<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]>'
            '<svg xmlns="http://www.w3.org/2000/svg"><text>&lol2;</text></svg>'
        )
        canvas = SvgAnnotationCanvas()
        with self.assertRaises(ValueError):
            canvas.load_base_svg(billion_laughs)
        with self.assertRaises(ValueError):
            _sanitize_svg_string(billion_laughs)

        # 2-5. <style>, <animate>, data:image/svg+xml, java&#x09;script:, and from_json base_svg_inner XSS
        hostile_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            'width="100" height="100" viewBox="0 0 100 100">'
            '<style>body{background:url(javascript:alert(1))}</style>'
            '<animate attributeName="href" to="javascript:alert(1)"/>'
            '<image xlink:href="data:image/svg+xml;base64,PHN2Zz48c2NyaXB0PmFsZXJ0KDEpPC9zY3JpcHQ+PC9zdmc+" width="10" height="10"/>'
            '<a xlink:href="java&#x09;script:alert(1)"><rect width="10" height="10" onclick="alert(1)"/></a>'
            '</svg>'
        )
        canvas.load_base_svg(hostile_svg)
        exported = canvas.export_svg()
        low = exported.lower()
        self.assertNotIn("<style", low)
        self.assertNotIn("<animate", low)
        self.assertNotIn("data:image/svg+xml", low)
        self.assertNotIn("javascript:", low)
        self.assertNotIn("onclick=", low)

        # 5. from_json base_svg_inner injection must also be scrubbed
        poisoned_json = json.dumps({
            "width_mm": 120.0,
            "height_mm": 80.0,
            "base_svg_inner": '<script>alert("from_json")</script><rect width="10" height="10" onload="pwn()"/>',
            "layers": [],
        })
        restored = SvgAnnotationCanvas.from_json(poisoned_json)
        restored_svg = restored.export_svg()
        self.assertNotIn("<script", restored_svg.lower())
        self.assertNotIn("onload=", restored_svg.lower())

        # NaN/Inf layer fields guarded and unknown keys filtered cleanly
        lyr = AnnotationLayer.from_dict({"layer_id": "l1", "kind": "rect", "x": float("nan"), "unknown_extra": 123})
        self.assertTrue(math.isfinite(lyr.x))


# ==============================================================================
# 5. References Manager, CSL Engine & PDF Reader Hardening
# ==============================================================================

class TestWaveNReferencesHardening(unittest.TestCase):
    def test_zotero_v7_v8_creators_mendeley_deletion_pending_and_locked_db_snapshot(self):
        with tempfile.TemporaryDirectory(prefix="mw_wN_ref_") as td:
            # Zotero v7/v8 schema (creators has firstName/lastName directly, NO creatorData table!)
            zdb = os.path.join(td, "zotero_v7.sqlite")
            conn = sqlite3.connect(zdb)
            conn.executescript("""
                CREATE TABLE itemTypes (itemTypeID INTEGER PRIMARY KEY, typeName TEXT);
                CREATE TABLE items (itemID INTEGER PRIMARY KEY, itemTypeID INTEGER, key TEXT);
                CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
                CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value TEXT);
                CREATE TABLE itemData (itemID INTEGER, fieldID INTEGER, valueID INTEGER);
                CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT, fieldMode INTEGER DEFAULT 0);
                CREATE TABLE itemCreators (itemID INTEGER, creatorID INTEGER, orderIndex INTEGER);
                CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY);

                INSERT INTO itemTypes VALUES (1, 'journalArticle');
                INSERT INTO items VALUES (10, 1, 'ABCD1234');
                INSERT INTO fields VALUES (1, 'title'), (2, 'date'), (3, 'DOI');
                INSERT INTO itemDataValues VALUES (1, 'Exome CNV Calling'), (2, '2024-06-15'), (3, '10.1000/test');
                INSERT INTO itemData VALUES (10, 1, 1), (10, 2, 2), (10, 3, 3);
                INSERT INTO creators VALUES (1, 'Jane', 'Doe', 0), (2, '', 'Genome Consortium', 1);
                INSERT INTO itemCreators VALUES (10, 1, 0), (10, 2, 1);
            """)
            conn.commit()
            # Hold an active write lock to simulate live running Zotero desktop!
            conn.execute("BEGIN IMMEDIATE")
            try:
                mgr = ReferenceManager()
                count = mgr.import_zotero_sqlite(zdb)
                self.assertEqual(count, 1)
                item = next(iter(mgr.references.values()))
                self.assertEqual(item.title, "Exome CNV Calling")
                self.assertIn("Doe, Jane", item.authors)
                self.assertIn("Genome Consortium", item.authors)
                self.assertEqual(item.year, "2024")
            finally:
                conn.rollback()
                conn.close()

            # Mendeley SQLite with deletionPending = 'false' / 0 / 'true' / 1
            mdb = os.path.join(td, "mendeley.sqlite")
            mconn = sqlite3.connect(mdb)
            mconn.executescript("""
                CREATE TABLE Documents (
                    id INTEGER PRIMARY KEY, title TEXT, year INTEGER, publication TEXT,
                    doi TEXT, citationKey TEXT, type TEXT, deletionPending TEXT
                );
                CREATE TABLE DocumentContributors (documentId INTEGER, firstNames TEXT, lastName TEXT);
                INSERT INTO Documents VALUES (1, 'Kept Paper A', 2023, 'Bioinf', '10.1/a', 'keptA', 'JournalArticle', 'false');
                INSERT INTO Documents VALUES (2, 'Kept Paper B', 2024, 'AJHG', '10.1/b', 'keptB', 'JournalArticle', '0');
                INSERT INTO Documents VALUES (3, 'Deleted Paper', 2022, 'Trash', '10.1/c', 'delC', 'JournalArticle', 'true');
                INSERT INTO DocumentContributors VALUES (1, 'Alice', 'Smith'), (2, 'Bob', 'Ng');
            """)
            mconn.commit()
            mconn.close()

            mmgr = ReferenceManager()
            mcount = mmgr.import_mendeley_sqlite(mdb)
            self.assertEqual(mcount, 2)
            titles = {r.title for r in mmgr.references.values()}
            self.assertEqual(titles, {"Kept Paper A", "Kept Paper B"})

    def test_reference_manager_ssrf_file_redirect_and_arxiv_xxe_blocked(self):
        # file:// and private IPs blocked
        with self.assertRaises((ValueError, SecurityError)):
            _validate_public_https_url("file:///etc/passwd")
        with self.assertRaises((ValueError, SecurityError)):
            _validate_public_https_url("https://127.0.0.1/secret")
        with self.assertRaises((ValueError, SecurityError)):
            _validate_public_https_url("https://169.254.169.254/latest/meta-data/")
        with self.assertRaises((ValueError, SecurityError)):
            _validate_public_https_url("http://api.crossref.org/works/10.1000/x")

        # arXiv XXE payload blocked even if network returned XML with <!ENTITY
        mgr = ReferenceManager()
        xxe_xml = (
            '<?xml version="1.0"?><!DOCTYPE feed [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            '<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>&xxe;</title></entry></feed>'
        )
        prev = StrictAirGapPolicy.is_enabled()
        try:
            StrictAirGapPolicy.set_enabled(False)
            with mock.patch("multi_writer.references.manager._http_get_text", return_value=xxe_xml):
                with self.assertRaises((ValueError, SecurityError)):
                    mgr.fetch_identifier_metadata("arXiv:2401.00001", allow_network=True)
        finally:
            StrictAirGapPolicy.set_enabled(prev)

    def test_csl_engine_html_single_escaping_and_year_suffix_disambiguation(self):
        eng = OfflineCslEngine()
        eng.load_style("apa-7th")
        r1 = ReferenceItem(
            citekey="smith2024a",
            title="Alpha Study & <Analysis>",
            authors=["Smith, Jane"],
            year="2024",
            journal="Nature Genetics",
        )
        r2 = ReferenceItem(
            citekey="smith2024b",
            title="Beta Study",
            authors=["Smith, Jane"],
            year="2024",
            journal="Genome Medicine",
        )
        # HTML formatting must NOT triple-escape <em> into &amp;lt;em&amp;gt;
        bib_html = eng.format_bibliography([r1, r2], output_format="html")
        self.assertEqual(len(bib_html), 2)
        self.assertIn("<em>Nature Genetics</em>", bib_html[0])
        self.assertNotIn("&amp;lt;em&amp;gt;", bib_html[0])
        self.assertIn("&lt;Analysis&gt;", bib_html[0])

        # Year-suffix disambiguation: 2024a / 2024b in bibliography and citations
        self.assertIn("2024a", bib_html[0])
        self.assertIn("2024b", bib_html[1])
        cite = eng.format_citation([r1, r2], output_format="plain")
        self.assertIn("2024a", cite)
        self.assertIn("2024b", cite)

    def test_pdf_reader_zip_bomb_encrypted_pdf_and_latex_write18_escaping(self):
        with tempfile.TemporaryDirectory(prefix="mw_wN_pdf_") as td:
            # 1. FlateDecode zip bomb capped cleanly (must not OOM)
            bomb_raw = b"A" * (5 * 1024 * 1024)
            bomb_compressed = zlib.compress(bomb_raw, level=9)
            fake_pdf = (
                b"%PDF-1.4\n1 0 obj\n<< /Filter /FlateDecode /Length "
                + str(len(bomb_compressed)).encode()
                + b" >>\nstream\n"
                + bomb_compressed
                + b"\nendstream\nendobj\n%%EOF\n"
            )
            bomb_path = os.path.join(td, "bomb.pdf")
            pathlib.Path(bomb_path).write_bytes(fake_pdf)
            t0 = time.monotonic()
            with self.assertRaises(ValueError):
                _fallback_extract_pdf_pages_pure_python(bomb_path)
            self.assertLess(time.monotonic() - t0, 2.0)

            # 2. Encrypted PDF must raise EncryptedPdfError (refuse silent ciphertext garbage)
            enc_pdf = b"%PDF-1.5\n1 0 obj\n<< /Encrypt 2 0 R >>\nendobj\n%%EOF\n"
            enc_path = os.path.join(td, "locked.pdf")
            pathlib.Path(enc_path).write_bytes(enc_pdf)
            with self.assertRaises(EncryptedPdfError):
                _fallback_extract_pdf_pages_pure_python(enc_path)
            with self.assertRaises(EncryptedPdfError):
                LocalPdfDocument(enc_path).load()

        # 3. LaTeX quote escaping blocks \write18 in quote, citekey, and note
        tex_q = format_highlight_quote(
            r"Result \write18{rm -rf /} #1 $x$ 50% & _a_ ^b^ ~c~",
            citekey=r"bad}\write18{id",
            page=3,
            fmt="latex",
            note=r"Note \input{/etc/passwd}",
            include_note=True,
        )
        self.assertNotIn(r"\write18{", tex_q)
        self.assertNotIn(r"\input{", tex_q)
        self.assertIn(r"\textbackslash{}write18", tex_q)


# ==============================================================================
# 6. Offline AI & Skills Hardening
# ==============================================================================

class TestWaveNOfflineAIAndSkillsHardening(unittest.TestCase):
    def test_http_30x_redirect_to_non_loopback_blocked(self):
        # Spin up a real ephemeral localhost server returning 302 -> http://169.254.169.254/...
        class _ReusableServer(socketserver.TCPServer):
            allow_reuse_address = True

        srv = _ReusableServer(("127.0.0.1", 0), _RedirectHandler)
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            opener = build_safe_ai_opener(allow_remote=False)
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/tags")
            with self.assertRaises(SecurityError):
                opener.open(req, timeout=3.0)

            eng = OfflineAIEngine(
                LocalAIConfig(
                    backend="ollama",
                    endpoint=f"http://127.0.0.1:{port}",
                    allow_remote=False,
                    timeout_seconds=3.0,
                )
            )
            with self.assertRaises(SecurityError):
                eng.check_local_model_status()
        finally:
            srv.shutdown()
            srv.server_close()

    def test_strict_airgap_enforced_and_ram_budget_rejects_nan_inf(self):
        prev = StrictAirGapPolicy.is_enabled()
        try:
            StrictAirGapPolicy.set_enabled(True)
            # allow_remote=False -> SecurityError on non-loopback
            with self.assertRaises(SecurityError):
                OfflineAIEngine.validate_endpoint_url("https://api.example.org", allow_remote=False)
            # allow_remote=True while StrictAirGapPolicy is locked -> AirGapBlockedError
            with self.assertRaises(AirGapBlockedError):
                OfflineAIEngine.validate_endpoint_url("https://api.example.org", allow_remote=True)
            # Credentials and query strings rejected even on loopback
            with self.assertRaises(SecurityError):
                OfflineAIEngine.validate_endpoint_url("http://user:pass@127.0.0.1:11434")
        finally:
            StrictAirGapPolicy.set_enabled(prev)

        # RAM budget MUST reject NaN/Inf/negative instead of returning allowed=True
        for bad_ram in (float("nan"), float("inf"), float("-inf"), -4.0, 0.0):
            with self.assertRaises(ValueError):
                check_ram_budget_for_tier("workstation_32gb", total_ram_gb=bad_ram)
        with self.assertRaises(ValueError):
            check_ram_budget_for_tier("eco", total_ram_gb=16.0, ram_ceiling_ratio=float("nan"))
        with self.assertRaises(ValueError):
            check_ram_budget_for_tier("eco", total_ram_gb=16.0, min_headroom_gb=float("inf"))
        # ram_ceiling_ratio=0.0 must NOT silently fall back to 0.40
        zero_res = check_ram_budget_for_tier("eco", total_ram_gb=16.0, ram_ceiling_ratio=0.0)
        self.assertFalse(zero_res["allowed"])

        # LocalAIConfig non-finite ints must not raise OverflowError
        cfg = LocalAIConfig(max_threads=float("inf"), num_ctx=float("nan"), num_predict=float("inf"))  # type: ignore[arg-type]
        opts = cfg.build_safe_ollama_options()
        self.assertEqual(opts["num_thread"], 2)
        self.assertEqual(opts["num_ctx"], 2048)
        self.assertEqual(opts["num_predict"], 512)

        # Single-string wrap in _normalize_mapreduce_documents
        norm = _normalize_mapreduce_documents("Hello")
        self.assertEqual(len(norm), 1)
        self.assertEqual(norm[0]["text"], "Hello")

    def test_audit_ai_response_numbers_hardened_against_all_false_passes(self):
        # 1. Unit-glued hallucinated numbers (500mg, 10000bp, 999GB, 50x) caught
        r_unit = audit_ai_response_numbers(
            "Administered 500mg across 10000bp with 999GB storage at 50x depth.",
            "The cohort included 100 samples.",
        )
        self.assertFalse(r_unit["passed"])
        self.assertGreaterEqual(len(r_unit["ungrounded_numbers"]), 4)

        # 2. Tiny scientific notation (1.2e-8 vs 0) must NOT collapse to 0.0 and false-pass
        r_sci = audit_ai_response_numbers(
            "Achieved p = 1.2e-8 and q = 9.9e-25.",
            "There were 0 failed libraries.",
        )
        self.assertFalse(r_sci["passed"])
        self.assertIn("1.2e-8", r_sci["ungrounded_numbers"])
        self.assertIn("9.9e-25", r_sci["ungrounded_numbers"])

        # 3. Cross-unit percentage vs raw count & p-value -> % conflation blocked
        r_pct_to_count = audit_ai_response_numbers("Enrolled 95 patients.", "Sensitivity was 95%.")
        self.assertFalse(r_pct_to_count["passed"])
        self.assertIn("95", r_pct_to_count["ungrounded_numbers"])

        r_pval_to_pct = audit_ai_response_numbers("Mortality was 5%.", "Statistical significance at p = 0.05.")
        self.assertFalse(r_pval_to_pct["passed"])
        self.assertIn("5%", r_pval_to_pct["ungrounded_numbers"])

        # 4. Unverified structural references like Table 42 / p. 999999 flagged
        r_struct = audit_ai_response_numbers("See Table 42 on p. 999999.", "Only 10 samples were tested.")
        self.assertFalse(r_struct["passed"])
        self.assertIn("42", r_struct["ungrounded_numbers"])
        self.assertIn("999999", r_struct["ungrounded_numbers"])

        # 5. Source calendar year must NOT ground a hallucinated patient count
        r_year = audit_ai_response_numbers("The cohort included 2024 patients.", "Smith et al. (2024) studied 50 samples.")
        self.assertFalse(r_year["passed"])
        self.assertIn("2024", r_year["ungrounded_numbers"])

        # Grounded valid response still passes
        r_ok = audit_ai_response_numbers(
            "1. Across 505 samples, sensitivity was 94.2% with 12 callers.",
            "Evaluated 505 samples with 0.942 sensitivity (94.2%) and 12 callers.",
        )
        self.assertTrue(r_ok["passed"])

        # CRLF normalization in build_tracked_change_patch
        self.assertEqual(build_tracked_change_patch("line1\r\nline2", "line1\nline2"), "line1\nline2")

    def test_skills_estimate_token_count_yaml_injection_nan_temp_and_linear_scanners(self):
        # estimate_token_count('A' * 100_000) must enforce len(text)//4 floor (>= 25_000)
        self.assertGreaterEqual(estimate_token_count("A" * 100_000), 25_000)
        self.assertEqual(estimate_token_count(""), 0)
        for skill in BUILTIN_SKILLS:
            self.assertLess(estimate_token_count(skill.system_prompt), 220)

        # YAML frontmatter \r / \u2028 injection sanitized & NaN temperature never becomes 2.0
        sk = OfflineAISkill(
            skill_id="custom_safe",
            name="Safe\r---\ntemperature: 2.0",
            description="Desc\u2028injected: true",
            system_prompt="Be concise.",
            temperature=float("nan"),
            max_predict=float("inf"),  # type: ignore[arg-type]
            builtin=False,
        )
        md = sk.to_markdown()
        self.assertNotIn("\r", md)
        self.assertNotIn("\u2028", md)
        parsed = parse_custom_skill_markdown(md, "custom_safe")
        self.assertAlmostEqual(parsed.temperature, 0.25, places=3)
        self.assertEqual(parsed.max_predict, 420)

        parsed_nan = parse_custom_skill_markdown("---\ntemperature: nan\nmax_predict: inf\n---\nPrompt", "x")
        self.assertAlmostEqual(parsed_nan.temperature, 0.25, places=3)
        self.assertEqual(parsed_nan.max_predict, 420)

        # Linear-time CriticMarkup scanner (no quadratic hang on repeated unclosed {>>)
        t0 = time.monotonic()
        res_reb = _precheck_reviewer_rebuttal_drafter({
            "binder": {"chapters": [{"id": "c1", "title": "Ch1", "text": "{>> " * 2000}], "research_notes": []},
            "active_doc_id": "c1",
        })
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertEqual(res_reb["metrics"]["critic_comment_count"], 0)

        # Entailment ignores trivial stopwords like "with"/"that"/"from"
        ent = _precheck_citation_highlight_entailment({
            "binder": {"chapters": [{"id": "c1", "title": "Ch1", "text": "Quantum gravity with that from [@ref1]."}]},
            "references": [{"citekey": "ref1", "title": "Botany with that from forests", "abstract": "", "notes": "", "highlights": []}],
        })
        self.assertEqual(ent["metrics"]["low_overlap_claims"], 1)

        # Mixed-case custom skill delete works safely
        with tempfile.TemporaryDirectory(prefix="mw_wN_sk_") as td:
            sk_dir = os.path.join(td, "ai_skills")
            os.makedirs(sk_dir, exist_ok=True)
            mixed = os.path.join(sk_dir, "MyCustomSkill.md")
            pathlib.Path(mixed).write_text("---\nname: Mixed\n---\nHello", encoding="utf-8")
            self.assertTrue(SkillRegistry.delete_custom_skill(td, "mycustomskill"))
            self.assertFalse(os.path.exists(mixed))


# ==============================================================================
# 7. AST Hygiene & Zero-PHI Contract Across All 16 Owned Files
# ==============================================================================

class TestWaveNOwnedFilesAstAndPrivacyHygiene(unittest.TestCase):
    def test_zero_silent_except_pass_and_zero_phi_tokens(self):
        repo_root = pathlib.Path(__file__).resolve().parents[1]
        owned = [
            "multi_writer/data_studio/calc_workbook.py",
            "multi_writer/data_studio/dataset.py",
            "multi_writer/data_studio/sql_studio.py",
            "multi_writer/data_studio/stat_engine.py",
            "multi_writer/data_studio/table_exporter.py",
            "multi_writer/data_studio/plotter.py",
            "multi_writer/data_studio/publication_plotter.py",
            "multi_writer/data_studio/svg_annotator.py",
            "multi_writer/data_studio/notebook_kernel.py",
            "multi_writer/data_studio/xlsx_export.py",
            "multi_writer/references/manager.py",
            "multi_writer/references/csl_engine.py",
            "multi_writer/references/pdf_reader.py",
            "multi_writer/ai/offline_ai.py",
            "multi_writer/ai/skills.py",
            "tests/test_waveN_data_ref_ai_hardening.py",
        ]
        forbidden_re = re.compile("|".join(["EG" + "AF", "EG" + "AN", "D3" + "S"]))
        for rel in owned:
            src = (repo_root / rel).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    self.assertFalse(
                        len(node.body) == 1 and isinstance(node.body[0], ast.Pass),
                        f"Silent except:pass found at {rel}:{node.lineno}",
                    )
            self.assertIsNone(
                forbidden_re.search(src),
                f"Forbidden identifier string detected in {rel}",
            )


if __name__ == "__main__":
    unittest.main()
