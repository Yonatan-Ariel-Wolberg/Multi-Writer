"""
Wave F Comprehensive Verification Suite — Offline SQL Studio, Native .xlsx
Formula Workbook, Safe Calculated Fields, Visual Pivot Tables & Tableau Shelves.
"""

from __future__ import annotations

import ast
import hashlib
import os
import pathlib
import sqlite3
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multi_writer.data_studio.calc_workbook import CalcWorkbook
from multi_writer.data_studio.data_viewer_widget import DataStudioWidget
from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.data_studio.sql_studio import OfflineSqlEngine, SqlStudioPanel
from multi_writer.data_studio.xlsx_export import XlsxExporter
from multi_writer.ui.theme import get_theme_tokens
from tests.qt_test_helpers import cleanup_widget, emit_button_clicked_false, ensure_qapplication


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _create_sample_sqlite_db(path: str) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute("CREATE TABLE samples (sample_id TEXT PRIMARY KEY, cohort TEXT, f1 REAL, calls INTEGER)")
        conn.executemany(
            "INSERT INTO samples VALUES (?, ?, ?, ?)",
            [
                ("S1", "DDD-UK", 0.91, 14),
                ("S2", "DDD-UK", 0.87, 19),
                ("S3", "DDD-Africa", 0.93, 11),
                ("S4", "1KGP-AFR", 0.85, 22),
            ],
        )
        conn.commit()
    finally:
        conn.close()


def _make_sales_dataset() -> TabularDataset:
    return TabularDataset(
        "ClinicalMetrics",
        ["Region", "Caller", "Unit Price", "Cost", "Qty", "Note"],
        [
            ["North", "CANOES", 100.0, 60.0, 2, "ok"],
            ["North", "ExomeDepth", 150.0, 90.0, 4, ""],
            ["North", "CANOES", 200.0, 110.0, 3, "good"],
            ["South", "CANOES", 120.0, 80.0, 5, None],
            ["South", "ExomeDepth", 180.0, 100.0, 2, "high"],
            ["South", "ExomeDepth", 240.0, 120.0, 6, "top"],
        ],
    )


class TestWaveFOfflineSqlEngine(unittest.TestCase):
    """Tests OfflineSqlEngine strict read-only lock, multi-dataset SQL, CTEs, windows, and guards."""

    def test_strict_readonly_lock_rejects_mutations_and_preserves_sha256(self):
        with tempfile.TemporaryDirectory(prefix="mw_wF_sql_ro_") as td:
            db_path = os.path.join(td, "clinical_benchmark.sqlite")
            _create_sample_sqlite_db(db_path)
            before_sha = _sha256_file(db_path)

            with OfflineSqlEngine(read_only=True) as eng:
                alias = eng.attach_sqlite_db(db_path, read_only=True)
                self.assertTrue(alias)

                # SELECT succeeds cleanly
                sel = eng.execute_query(f"SELECT sample_id, cohort, f1 FROM {alias}.samples ORDER BY sample_id")
                self.assertTrue(sel["ok"], sel.get("error"))
                self.assertEqual(sel["row_count"], 4)
                self.assertEqual(sel["columns"], ["sample_id", "cohort", "f1"])

                # Every mutation and PRAGMA bypass attempt MUST fail
                for mut_sql in (
                    f"INSERT INTO {alias}.samples VALUES ('S9', 'Hack', 0.1, 1)",
                    f"UPDATE {alias}.samples SET f1 = 0.0 WHERE sample_id = 'S1'",
                    f"DELETE FROM {alias}.samples WHERE sample_id = 'S1'",
                    f"DROP TABLE {alias}.samples",
                    f"ALTER TABLE {alias}.samples ADD COLUMN hacked TEXT",
                    "PRAGMA query_only = OFF",
                    "CREATE TABLE injected (x INT)",
                ):
                    res = eng.execute_query(mut_sql)
                    self.assertFalse(res["ok"], f"Mutation unexpectedly succeeded in read-only mode: {mut_sql}")
                    self.assertTrue(res["error"])

                # Confirm schema introspection reports attached DB, table, columns, and row count
                schema = eng.get_schema()
                attached_entry = [d for d in schema if d["database"] == alias]
                self.assertEqual(len(attached_entry), 1)
                self.assertTrue(attached_entry[0]["read_only"])
                self.assertEqual(attached_entry[0]["tables"][0]["name"], "samples")
                self.assertEqual(attached_entry[0]["tables"][0]["row_count"], 4)

            after_sha = _sha256_file(db_path)
            self.assertEqual(before_sha, after_sha, "Read-only SQLite file SHA-256 changed!")

    def test_explicit_rw_sandbox_allows_writes_only_when_opted_in(self):
        with tempfile.TemporaryDirectory(prefix="mw_wF_sql_rw_") as td:
            db_path = os.path.join(td, "sandbox.db")
            _create_sample_sqlite_db(db_path)

            with OfflineSqlEngine(read_only=False) as eng:
                alias = eng.attach_sqlite_db(db_path, read_only=False)
                ins = eng.execute_query(f"INSERT INTO {alias}.samples VALUES ('S5', 'Sandbox', 0.99, 7)")
                self.assertTrue(ins["ok"], ins.get("error"))
                chk = eng.execute_query(f"SELECT COUNT(*) AS n FROM {alias}.samples")
                self.assertTrue(chk["ok"])
                self.assertEqual(chk["rows"][0][0], 5)

    def test_in_memory_multidataset_join_cte_window_having_explain_timeout_and_rowcap(self):
        ds_callers = TabularDataset(
            "callers",
            ["caller_id", "caller_name", "paradigm"],
            [
                [1, "CANOES", "HMM"],
                [2, "ExomeDepth", "BetaBinomial"],
                [3, "GATK-gCNV", "Bayesian"],
            ],
        )
        ds_scores = TabularDataset(
            "scores",
            ["caller_id", "cohort", "f1", "precision"],
            [
                [1, "DDD-UK", 0.86, 0.88],
                [2, "DDD-UK", 0.91, 0.92],
                [3, "DDD-UK", 0.95, 0.96],
                [1, "DDD-Africa", 0.80, 0.82],
                [2, "DDD-Africa", 0.88, 0.89],
                [3, "DDD-Africa", 0.92, 0.94],
            ],
        )

        with OfflineSqlEngine(read_only=True, timeout_sec=5.0, max_rows=100) as eng:
            t1 = eng.register_dataset("callers", ds_callers)
            t2 = eng.register_dataset("scores", ds_scores)
            self.assertEqual(t1, "callers")
            self.assertEqual(t2, "scores")

            # JOIN + CTE + Window Function RANK() OVER
            sql = """
            WITH joined AS (
                SELECT c.caller_name, c.paradigm, s.cohort, s.f1
                FROM callers c
                JOIN scores s ON c.caller_id = s.caller_id
            )
            SELECT
                cohort,
                caller_name,
                f1,
                RANK() OVER (PARTITION BY cohort ORDER BY f1 DESC) AS cohort_rank
            FROM joined
            ORDER BY cohort, cohort_rank
            """
            res = eng.execute_query(sql)
            self.assertTrue(res["ok"], res.get("error"))
            self.assertEqual(res["row_count"], 6)
            self.assertFalse(res["truncated"])
            self.assertGreaterEqual(res["elapsed_ms"], 0.0)
            # Top-ranked caller in DDD-Africa is GATK-gCNV with rank 1
            self.assertEqual(res["rows"][0][0], "DDD-Africa")
            self.assertEqual(res["rows"][0][1], "GATK-gCNV")
            self.assertEqual(res["rows"][0][3], 1)

            # GROUP BY + HAVING
            grp = eng.execute_query(
                "SELECT caller_id, AVG(f1) AS mean_f1 FROM scores GROUP BY caller_id HAVING AVG(f1) > 0.85 ORDER BY mean_f1 DESC"
            )
            self.assertTrue(grp["ok"], grp.get("error"))
            self.assertEqual(grp["row_count"], 2)
            self.assertEqual(grp["rows"][0][0], 3)

            # EXPLAIN QUERY PLAN
            plan = eng.explain_query(sql)
            self.assertTrue(plan["ok"], plan.get("error"))
            self.assertGreaterEqual(plan["row_count"], 1)

            # Row-cap truncation guard
            big_ds = TabularDataset("many_rows", ["idx", "val"], [[i, i * 2] for i in range(40)])
            eng.register_dataset("many_rows", big_ds)
            capped = eng.execute_query("SELECT idx, val FROM many_rows ORDER BY idx", max_rows=10)
            self.assertTrue(capped["ok"])
            self.assertEqual(capped["row_count"], 10)
            self.assertTrue(capped["truncated"])

            # Timeout progress-handler guard on infinite recursive CTE
            inf_sql = (
                "WITH RECURSIVE cnt(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM cnt) "
                "SELECT COUNT(*) FROM cnt"
            )
            t_res = eng.execute_query(inf_sql, timeout_sec=0.05)
            self.assertFalse(t_res["ok"])
            self.assertIn("timed out", (t_res["error"] or "").lower())

            # Clean SQL error reporting
            bad = eng.execute_query("SELECT * FROM does_not_exist_table_xyz")
            self.assertFalse(bad["ok"])
            self.assertIn("no such table", (bad["error"] or "").lower())


class TestWaveFNativeXlsxFormulaEngine(unittest.TestCase):
    """Tests pure-Python MIT OOXML .xlsx multi-sheet formula export/import & CalcWorkbook wiring."""

    def test_export_sheets_to_xlsx_formulas_freeze_styles_conditional_and_roundtrip(self):
        sheets = {
            "Summary": {
                "columns": ["Metric", "Value", "Flag"],
                "rows": [
                    ["Recall", 0.92, True],
                    ["Precision", 0.96, True],
                    ["Total", 1.88, False],
                    ["Average", 0.94, True],
                ],
                "formulas": {
                    (2, 1): "=SUM(B2:B3)",
                    (3, 1): "=AVERAGE(B2:B3)",
                },
                "col_widths": [18.0, 14.0, 10.0],
            },
            "Notes": {
                "columns": ["Key", "Comment"],
                "rows": [
                    ["Cohort", "DDD-UK & DDD-Africa <GRCh38>"],
                    ["Status", "Certified"],
                ],
            },
        }
        cond_rules = {
            "Summary": [{"sqref": "B2:B5", "type": "gt", "threshold": 0.9, "color": "#dcfce7"}]
        }

        with tempfile.TemporaryDirectory(prefix="mw_wF_xlsx_") as td:
            out_path = os.path.join(td, "benchmark_report.xlsx")
            saved = XlsxExporter.export_sheets_to_xlsx(
                sheets, out_path, freeze_header=True, conditional_rules=cond_rules
            )
            self.assertEqual(saved, out_path)
            self.assertTrue(os.path.isfile(out_path))

            # Verify valid OOXML ZIP structure & every XML file parses cleanly
            with zipfile.ZipFile(out_path, "r") as zf:
                names = set(zf.namelist())
                for req in (
                    "[Content_Types].xml",
                    "_rels/.rels",
                    "xl/workbook.xml",
                    "xl/_rels/workbook.xml.rels",
                    "xl/styles.xml",
                    "xl/sharedStrings.xml",
                    "xl/worksheets/sheet1.xml",
                    "xl/worksheets/sheet2.xml",
                ):
                    self.assertIn(req, names, f"Missing required OOXML part: {req}")
                    ET.fromstring(zf.read(req))

                sheet1_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
                self.assertIn("<f>SUM(B2:B3)</f>", sheet1_xml)
                self.assertIn("<v>1.88</v>", sheet1_xml)
                self.assertIn("<f>AVERAGE(B2:B3)</f>", sheet1_xml)
                self.assertIn("<v>0.94</v>", sheet1_xml)
                self.assertIn('ySplit="1"', sheet1_xml)
                self.assertIn('state="frozen"', sheet1_xml)
                self.assertIn("<conditionalFormatting", sheet1_xml)
                self.assertIn('operator="greaterThan"', sheet1_xml)
                self.assertIn('t="b"', sheet1_xml)

            # Full import_xlsx_sheets round-trip preserves live formulas, values, and booleans
            imported = XlsxExporter.import_xlsx_sheets(out_path)
            self.assertEqual(list(imported.keys()), ["Summary", "Notes"])
            s1 = imported["Summary"]
            self.assertEqual(s1["columns"], ["Metric", "Value", "Flag"])
            self.assertEqual(len(s1["rows"]), 4)
            self.assertAlmostEqual(float(s1["rows"][2][1]), 1.88, places=6)
            self.assertIs(s1["rows"][0][2], True)
            self.assertIs(s1["rows"][2][2], False)
            self.assertEqual(s1["formulas"].get((2, 1)), "=SUM(B2:B3)")
            self.assertEqual(s1["formulas"].get((3, 1)), "=AVERAGE(B2:B3)")
            self.assertEqual(imported["Notes"]["rows"][0][1], "DDD-UK & DDD-Africa <GRCh38>")

    def test_calc_workbook_multisheet_xlsx_export_import_and_pivot(self):
        wb = CalcWorkbook("GenomicsWB")
        s1 = wb.get_sheet("Sheet1")
        s1.set_cell(0, 0, "Sample")
        s1.set_cell(0, 1, "Score")
        s1.set_cell(1, 0, "P1")
        s1.set_cell(1, 1, 10)
        s1.set_cell(2, 0, "P2")
        s1.set_cell(2, 1, 20)
        s1.set_cell(3, 0, "P3")
        s1.set_cell(3, 1, 30)
        s1.set_cell(4, 0, "Total")
        s1.set_cell(4, 1, None, formula="=SUM(B2:B4)")
        s1.set_cell(5, 0, "Mean")
        s1.set_cell(5, 1, None, formula="=AVERAGE(B2:B4)")
        s1.add_conditional_rule("gt", 15, "#dcfce7")

        s2 = wb.add_sheet("CrossSheet")
        s2.set_cell(0, 0, "Metric")
        s2.set_cell(0, 1, "Computed")
        s2.set_cell(1, 0, "DoubleTotal")
        s2.set_cell(1, 1, None, formula="=Sheet1!B5*2")
        wb.evaluate_all()

        self.assertAlmostEqual(float(s1.get_value(4, 1)), 60.0, places=6)
        self.assertAlmostEqual(float(s1.get_value(5, 1)), 20.0, places=6)
        self.assertAlmostEqual(float(s2.get_value(1, 1)), 120.0, places=6)

        with tempfile.TemporaryDirectory(prefix="mw_wF_wb_") as td:
            xlsx_path = os.path.join(td, "calc_wb.xlsx")
            saved = wb.export_xlsx(xlsx_path)
            self.assertEqual(saved, xlsx_path)
            self.assertTrue(os.path.isfile(xlsx_path))

            with zipfile.ZipFile(xlsx_path, "r") as zf:
                xml1 = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
                xml2 = zf.read("xl/worksheets/sheet2.xml").decode("utf-8")
                self.assertIn("<f>SUM(B2:B4)</f>", xml1)
                self.assertIn("<v>60.0</v>", xml1)
                self.assertIn("<f>AVERAGE(B2:B4)</f>", xml1)
                self.assertIn("<v>20.0</v>", xml1)
                self.assertIn('state="frozen"', xml1)
                self.assertIn("<f>Sheet1!B5*2</f>", xml2)
                self.assertIn("<v>120.0</v>", xml2)

            # Import back into CalcWorkbook and re-evaluate cleanly
            reloaded = CalcWorkbook.import_xlsx(xlsx_path)
            self.assertEqual(list(reloaded.sheets.keys()), ["Sheet1", "CrossSheet"])
            self.assertEqual(reloaded.get_sheet("Sheet1").get_cell(4, 1).formula, "=SUM(B2:B4)")
            self.assertEqual(reloaded.get_sheet("CrossSheet").get_cell(1, 1).formula, "=Sheet1!B5*2")
            reloaded.get_sheet("Sheet1").set_cell(1, 1, 40)
            reloaded.evaluate_all()
            self.assertAlmostEqual(float(reloaded.get_sheet("Sheet1").get_value(4, 1)), 90.0, places=6)
            self.assertAlmostEqual(float(reloaded.get_sheet("CrossSheet").get_value(1, 1)), 180.0, places=6)

        # Also verify CalcWorkbook.build_pivot_table
        wb_piv = CalcWorkbook.from_dataset(_make_sales_dataset())
        src_name = next(iter(wb_piv.sheets.keys()))
        piv_sheet = wb_piv.build_pivot_table(src_name, "Region", "Unit Price", columns_col="Caller", agg="mean")
        self.assertIn(piv_sheet.name, wb_piv.sheets)
        self.assertEqual(piv_sheet.get_value(0, 0), "Region")
        self.assertIn("Grand Total", piv_sheet.to_matrix()[0])

    def test_export_datasets_to_xlsx_and_zip_slip_guard(self):
        ds1 = _make_sales_dataset()
        ds2 = TabularDataset("Tiny", ["K", "V"], [["A", 1], ["B", 2]])
        with tempfile.TemporaryDirectory(prefix="mw_wF_ds_xlsx_") as td:
            out_p = os.path.join(td, "multi_ds.xlsx")
            XlsxExporter.export_datasets_to_xlsx({"Sales": ds1, "Tiny": ds2}, out_p)
            imp = XlsxExporter.import_xlsx_sheets(out_p)
            self.assertEqual(list(imp.keys()), ["Sales", "Tiny"])
            self.assertEqual(len(imp["Sales"]["rows"]), 6)
            self.assertEqual(imp["Tiny"]["rows"], [["A", 1], ["B", 2]])

            # Malicious Zip-Slip relationship target MUST raise ValueError
            evil_xlsx = os.path.join(td, "evil.xlsx")
            with zipfile.ZipFile(evil_xlsx, "w") as zf:
                zf.writestr(
                    "xl/workbook.xml",
                    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                    '<sheets><sheet name="S1" sheetId="1" r:id="rId1"/></sheets></workbook>',
                )
                zf.writestr(
                    "xl/_rels/workbook.xml.rels",
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                    'Target="../../etc/passwd"/></Relationships>',
                )
            with self.assertRaises(ValueError):
                XlsxExporter.import_xlsx_sheets(evil_xlsx)


class TestWaveFCalculatedFieldsAndPivotTables(unittest.TestCase):
    """Tests safe AST calculated fields (accuracy + security) and all 6 pivot aggregations."""

    def test_add_calculated_field_all_operators_and_pure_functions(self):
        ds = _make_sales_dataset()

        # Bracket refs + arithmetic (+ - * / // % **) + ROUND + IF short-circuit
        ds.add_calculated_field("Revenue", "[Unit Price] * Qty")
        ds.add_calculated_field("MarginPct", "IF([Unit Price] > 0, ROUND(([Unit Price] - Cost) / [Unit Price] * 100, 2), 0)")
        ds.add_calculated_field("Tier", "IF([Unit Price] >= 180 and Qty >= 2, UPPER(Region), LOWER(Region))")
        ds.add_calculated_field("NoteSafe", "COALESCE(Note, 'missing')")
        ds.add_calculated_field("NoteLen", "LEN(NoteSafe)")
        ds.add_calculated_field("MathCombo", "ROUND(SQRT(ABS(-16)) + LOG10(100) + LOG(1) + (Qty ** 2) + (Qty // 2) + (Qty % 2), 4)")
        ds.add_calculated_field("MinMaxDiff", "MAX([Unit Price], Cost) - MIN([Unit Price], Cost)")

        self.assertAlmostEqual(float(ds.get_column_values("Revenue")[0]), 200.0, places=6)
        self.assertAlmostEqual(float(ds.get_column_values("MarginPct")[0]), 40.0, places=6)
        self.assertEqual(ds.get_column_values("Tier")[0], "north")
        self.assertEqual(ds.get_column_values("Tier")[2], "NORTH")
        self.assertEqual(ds.get_column_values("NoteSafe")[1], "missing")
        self.assertEqual(ds.get_column_values("NoteSafe")[3], "missing")
        self.assertEqual(ds.get_column_values("NoteLen")[1], 7)
        # Row 0: Qty=2 -> sqrt(16)=4 + log10(100)=2 + log(1)=0 + 4 + 1 + 0 = 11.0
        self.assertAlmostEqual(float(ds.get_column_values("MathCombo")[0]), 11.0, places=4)
        self.assertAlmostEqual(float(ds.get_column_values("MinMaxDiff")[0]), 40.0, places=6)

        # Short-circuit IF avoids ZeroDivisionError when denominator is 0
        zero_ds = TabularDataset("Z", ["Num", "Denom"], [[10, 0], [10, 2]])
        zero_ds.add_calculated_field("Ratio", "IF(Denom != 0, Num / Denom, -1)")
        self.assertEqual(zero_ds.get_column_values("Ratio"), [-1, 5.0])

        # Exponentiation DoS does not hang and safely produces None
        zero_ds.add_calculated_field("HugePow", "9 ** 9 ** 9")
        self.assertEqual(zero_ds.get_column_values("HugePow"), [None, None])

    def test_add_calculated_field_rejects_all_injection_attacks(self):
        ds = _make_sales_dataset()
        hostile_payloads = [
            "__import__('os').system('echo pwned')",
            "open('/etc/passwd').read()",
            "().__class__.__bases__[0].__subclasses__()",
            "(lambda x: x)(1)",
            "[x for x in range(5)]",
            "eval('1 + 1')",
            "exec('import os')",
            "Region.upper()",
            "__builtins__",
            "Qty[0]",
            "[Unknown Column] + 1",
            "ABS(x=1)",
        ]
        for payload in hostile_payloads:
            with self.assertRaises(ValueError, msg=f"Hostile payload was NOT rejected: {payload!r}"):
                ds.add_calculated_field("Injected", payload)

    def test_build_pivot_table_across_all_six_aggregations(self):
        ds = _make_sales_dataset()
        # North CANOES: Unit Price [100, 200]; North ExomeDepth: [150]
        # South CANOES: [120]; South ExomeDepth: [180, 240]
        expected_north_canoes = {
            "sum": 300.0,
            "mean": 150.0,
            "count": 2.0,
            "min": 100.0,
            "max": 200.0,
            "median": 150.0,
        }
        expected_grand_total = {
            "sum": 990.0,
            "mean": 165.0,
            "count": 6.0,
            "min": 100.0,
            "max": 240.0,
            "median": 165.0,  # sorted: [100, 120, 150, 180, 200, 240] -> (150+180)/2
        }

        for agg_name in ("sum", "mean", "count", "min", "max", "median"):
            piv = ds.build_pivot_table("Region", "Unit Price", columns_col="Caller", agg=agg_name, include_totals=True)
            self.assertEqual(piv.columns, ["Region", "CANOES", "ExomeDepth", "Grand Total"])
            self.assertEqual(piv.row_count, 3)  # North, South, Grand Total
            north_row = piv.rows[0]
            total_row = piv.rows[2]
            self.assertEqual(north_row[0], "North")
            self.assertAlmostEqual(float(north_row[1]), expected_north_canoes[agg_name], places=6)
            self.assertEqual(total_row[0], "Grand Total")
            self.assertAlmostEqual(float(total_row[3]), expected_grand_total[agg_name], places=6)

            # Also test 1D pivot (columns_col=None, include_totals=False)
            piv_1d = ds.build_pivot_table("Region", "Unit Price", columns_col=None, agg=agg_name, include_totals=False)
            self.assertEqual(piv_1d.row_count, 2)
            self.assertEqual(piv_1d.columns[0], "Region")


class TestWaveFQtAndHeadlessUI(unittest.TestCase):
    """Tests SqlStudioPanel, DataStudioWidget integration, Tableau shelves, Pivot UI, and 3 themes."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_sql_studio_panel_ui_signals_exports_and_themes(self):
        with tempfile.TemporaryDirectory(prefix="mw_wF_panel_") as td:
            panel = SqlStudioPanel()
            try:
                db_path = os.path.join(td, "clinical.db")
                _create_sample_sqlite_db(db_path)
                before_sha = _sha256_file(db_path)

                alias = panel.attach_sqlite_db(db_path, read_only=True)
                ds = _make_sales_dataset()
                synced = panel.sync_datasets({"sales": ds})
                self.assertIn("sales", synced)
                self.assertGreaterEqual(panel.schema_tree.topLevelItemCount(), 2)

                panel.txt_sql_editor.setPlainText(
                    f"SELECT cohort, COUNT(*) AS n, AVG(f1) AS avg_f1 FROM {alias}.samples GROUP BY cohort ORDER BY avg_f1 DESC"
                )
                res = panel.run_query()
                self.assertTrue(res["ok"], res.get("error"))
                self.assertEqual(panel.results_table.rowCount(), 3)

                plan = panel.explain_query()
                self.assertTrue(plan["ok"])

                # Signal emissions: dataset_created & insert_table_requested
                created_events = []
                latex_events = []
                panel.dataset_created.connect(lambda n, d: created_events.append((n, d)))
                panel.insert_table_requested.connect(lambda tex: latex_events.append(tex))

                # Re-run SELECT so _last_dataset holds query rows
                panel.run_query(f"SELECT cohort, f1 FROM {alias}.samples")
                panel.send_result_to_plot()
                self.assertEqual(len(created_events), 1)
                self.assertEqual(created_events[0][1].row_count, 4)

                tex = panel.export_booktabs_latex()
                self.assertIn(r"\toprule", tex)
                self.assertEqual(len(latex_events), 1)

                csv_out = os.path.join(td, "sql_out.csv")
                xlsx_out = os.path.join(td, "sql_out.xlsx")
                self.assertTrue(os.path.isfile(panel.export_result_csv(csv_out)))
                self.assertTrue(os.path.isfile(panel.export_result_xlsx(xlsx_out)))

                # Verify read-only SHA-256 unchanged
                drop_res = panel.run_query(f"DROP TABLE {alias}.samples")
                self.assertFalse(drop_res["ok"])
                self.assertEqual(_sha256_file(db_path), before_sha)

                # Theme parity across Light, Dark, Book Sepia
                for mode in ("light", "dark", "sepia"):
                    tokens = get_theme_tokens(dark=(mode == "dark"), mode=mode)
                    panel.apply_theme(mode)
                    self.assertIn(tokens["bg"], panel.styleSheet())
                    if mode == "sepia":
                        self.assertIn("#faf4e6", panel.txt_sql_editor.styleSheet().lower())
                        self.assertIn("#f5eedf", panel.lbl_sql_status.styleSheet().lower())
            finally:
                panel.shutdown()
                cleanup_widget(panel)

    def test_data_studio_widget_sql_pivot_tableau_shelves_xlsx_and_themes(self):
        widget = DataStudioWidget()
        try:
            ds = _make_sales_dataset()
            widget.load_dataset(ds)

            # 1. SQL Studio tab auto-synced active dataset & routes query results to Plot Studio
            self.assertIn("ClinicalMetrics", widget.sql_studio_panel.engine.registered_tables)
            res = widget.sql_studio_panel.run_query(
                "SELECT Region, SUM(Qty) AS total_qty FROM ClinicalMetrics GROUP BY Region ORDER BY Region"
            )
            self.assertTrue(res["ok"], res.get("error"))
            self.assertEqual(res["row_count"], 2)

            latex_emitted = []
            widget.insert_latex_requested.connect(lambda tex: latex_emitted.append(tex))
            widget.sql_studio_panel.export_booktabs_latex()
            self.assertEqual(len(latex_emitted), 1)
            self.assertIn(r"\toprule", latex_emitted[0])

            # 2. Pivot Table Builder tab
            widget.load_dataset(ds)
            piv = widget.build_visual_pivot("Region", "Unit Price", columns_col="Caller", agg="mean", include_totals=True)
            self.assertIsNotNone(piv)
            self.assertEqual(widget.pivot_grid.rowCount(), 3)
            self.assertEqual(widget.pivot_grid.columnCount(), 4)

            widget.export_pivot_booktabs()
            self.assertEqual(len(latex_emitted), 2)

            with tempfile.TemporaryDirectory(prefix="mw_wF_dsw_") as td:
                piv_xlsx = os.path.join(td, "pivot.xlsx")
                self.assertTrue(os.path.isfile(widget.export_pivot_xlsx(piv_xlsx)))
                multi_xlsx = os.path.join(td, "multisheet.xlsx")
                self.assertTrue(os.path.isfile(widget.export_multisheet_xlsx(multi_xlsx)))
                imp = XlsxExporter.import_xlsx_sheets(multi_xlsx)
                self.assertIn("Pivot_Table", imp)

            # 3. Tableau Pill Shelves + Calculated Field Editor
            widget.load_dataset(ds)
            widget.txt_calc_field_name.setText("Profit")
            widget.txt_calc_field_formula.setText("([Unit Price] - Cost) * Qty")
            emit_button_clicked_false(widget.btn_add_calc_field)
            self.assertIn("Profit", widget.dataset.columns)
            self.assertAlmostEqual(float(widget.dataset.get_column_values("Profit")[0]), 80.0, places=6)

            # Assign pills programmatically & via click-to-assign fallback
            self.assertTrue(widget.assign_field_to_shelf("x", "Caller"))
            self.assertTrue(widget.assign_field_to_shelf("y", "Profit"))
            self.assertTrue(widget.assign_field_to_shelf("color", "Region"))
            self.assertTrue(widget.assign_field_to_shelf("size", "Qty"))
            self.assertTrue(widget.assign_field_to_shelf("filter", "Region == North"))
            self.assertEqual(widget.shelf_x.get_pill(), "Caller")
            self.assertEqual(widget.shelf_y.get_pill(), "Profit")
            self.assertEqual(widget.shelf_color.get_pill(), "Region")
            self.assertEqual(widget.shelf_size.get_pill(), "Qty")
            self.assertIn("<svg", widget.last_svg)

            # Hostile calculated field via UI button does not crash or mutate columns
            cols_before = list(widget.dataset.columns)
            widget.txt_calc_field_name.setText("Hack")
            widget.txt_calc_field_formula.setText("__import__('os').system('id')")
            emit_button_clicked_false(widget.btn_add_calc_field)
            self.assertEqual(widget.dataset.columns, cols_before)
            self.assertIn("Error:", widget.lbl_calc_field_status.text())

            # Plot Pivot switches to Plot Studio & renders SVG cleanly
            widget.build_visual_pivot("Region", "Unit Price", columns_col="Caller", agg="sum")
            plotted = widget.plot_pivot_table()
            self.assertIsNotNone(plotted)
            self.assertEqual(widget.tabs.currentIndex(), 1)
            self.assertIn("<svg", widget.last_svg)

            # 4. Full Light, Dark, and Book Sepia theme parity
            for mode in ("light", "dark", "sepia"):
                tokens = get_theme_tokens(dark=(mode == "dark"), mode=mode)
                widget.apply_theme(dark=(mode == "dark"), mode=mode)
                self.assertIn(tokens["bg"], widget.sql_studio_panel.styleSheet())
                self.assertIn(tokens["border"], widget.pivot_grid.styleSheet())
                self.assertIn(tokens["surface"], widget.pill_shelves_group.styleSheet())
                self.assertIn(tokens["surface"], widget.calc_field_group.styleSheet())
                if mode == "sepia":
                    self.assertIn("#faf4e6", widget.pivot_grid.styleSheet().lower())
                    self.assertIn("#faf4e6", widget.sql_studio_panel.txt_sql_editor.styleSheet().lower())
        finally:
            cleanup_widget(widget)


class TestWaveFASTHygieneAndSecurityContract(unittest.TestCase):
    """AST audits enforcing 0 silent except:pass, 0 eval/exec, and 0 direct PyQt6 imports."""

    OWNED_FILES = (
        "multi_writer/data_studio/sql_studio.py",
        "multi_writer/data_studio/xlsx_export.py",
        "multi_writer/data_studio/calc_workbook.py",
        "multi_writer/data_studio/dataset.py",
        "multi_writer/data_studio/data_viewer_widget.py",
        "tests/test_waveF_sql_excel_tableau.py",
    )

    def test_zero_silent_except_pass_in_all_owned_files(self):
        for rel in self.OWNED_FILES:
            src = (pathlib.Path(REPO_ROOT) / rel).read_text("utf-8")
            tree = ast.parse(src, filename=rel)
            hits = [
                n.lineno
                for n in ast.walk(tree)
                if isinstance(n, ast.ExceptHandler)
                and len(n.body) == 1
                and isinstance(n.body[0], ast.Pass)
            ]
            self.assertEqual(hits, [], f"Silent except: pass found in {rel} at lines {hits}")

    def test_zero_eval_exec_or_direct_pyqt6_in_owned_runtime_modules(self):
        for rel in self.OWNED_FILES[:-1]:
            src = (pathlib.Path(REPO_ROOT) / rel).read_text("utf-8")
            tree = ast.parse(src, filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(
                        node.func.id,
                        ("eval", "exec"),
                        f"Forbidden {node.func.id}() found in {rel}:{node.lineno}",
                    )
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertFalse(
                            alias.name == "PyQt6" or alias.name.startswith("PyQt6."),
                            f"Direct PyQt6 import in {rel}:{node.lineno}",
                        )
                if isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    self.assertFalse(
                        mod == "PyQt6" or mod.startswith("PyQt6."),
                        f"Direct PyQt6 import in {rel}:{node.lineno}",
                    )


if __name__ == "__main__":
    unittest.main()
