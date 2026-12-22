"""
Comprehensive Unit Tests for Multi-Writer Data Studio & Tableau Visual Analytics.
Tests:
- TabularDataLoader (CSV, TSV, and zero-dependency OpenXML .xlsx parsing)
- TabularDataset (Type inference, statistical profiling, sorting, filtering, aggregations, cross-tabulation)
- TableExporter (Markdown pipe tables, publication-ready Overleaf LaTeX booktabs tables)
- TableauPlotterEngine (Tableau-style Bar, Line, Scatter, Area, Histogram, Box, Pie/Donut, Heatmap SVG generation)
- Editor Integration (Markdown and LaTeX figure and table insertions)
- DataStudioWidget (Headless-safe GUI component)
"""

import os
import zipfile
import tempfile
import unittest
from multi_writer.data_studio.dataset import TabularDataset, TabularDataLoader, ColumnMetadata
from multi_writer.data_studio.table_exporter import TableExporter
from multi_writer.data_studio.plotter import TableauPlotterEngine, PlotConfig
from multi_writer.data_studio.data_viewer_widget import DataStudioWidget


class TestDataStudio(unittest.TestCase):

    def setUp(self):
        self.sample_csv = (
            "Department,Employees,Budget,Quarter,Active\n"
            "Engineering,150,1250000.50,2026-Q1,True\n"
            "Marketing,45,450000.00,2026-Q1,True\n"
            "Research,80,950000.75,2026-Q1,False\n"
            "Sales,120,800000.00,2026-Q1,True\n"
            "Support,60,300000.00,2026-Q1,True\n"
        )
        self.sample_tsv = (
            "Experiment\tYield\tTemperature\tValid\n"
            "Run_A\t85.4\t24.5\tYes\n"
            "Run_B\t92.1\t26.0\tYes\n"
            "Run_C\t78.3\t22.1\tNo\n"
            "Run_D\t94.8\t27.5\tYes\n"
        )

    # -------------------------------------------------------------
    # 1. Dataset Parsing & Type Inference
    # -------------------------------------------------------------
    def test_csv_and_tsv_parsing(self):
        ds_csv = TabularDataLoader.load_csv_string(self.sample_csv, name="CompanyDept")
        self.assertEqual(ds_csv.row_count, 5)
        self.assertEqual(ds_csv.col_count, 5)
        self.assertEqual(ds_csv.columns, ["Department", "Employees", "Budget", "Quarter", "Active"])
        self.assertEqual(ds_csv.col_types["Department"], "text")
        self.assertEqual(ds_csv.col_types["Employees"], "numeric")
        self.assertEqual(ds_csv.col_types["Budget"], "numeric")
        self.assertEqual(ds_csv.col_types["Active"], "boolean")

        ds_tsv = TabularDataLoader.load_csv_string(self.sample_tsv, delimiter="\t", name="LabRuns")
        self.assertEqual(ds_tsv.row_count, 4)
        self.assertEqual(ds_tsv.col_count, 4)
        self.assertEqual(ds_tsv.col_types["Yield"], "numeric")
        self.assertEqual(ds_tsv.col_types["Temperature"], "numeric")

    def test_file_loading_auto_detection(self):
        with tempfile.NamedTemporaryFile(suffix=".csv", mode="w", encoding="utf-8", delete=False) as f:
            f.write(self.sample_csv)
            csv_path = f.name

        with tempfile.NamedTemporaryFile(suffix=".tsv", mode="w", encoding="utf-8", delete=False) as f:
            f.write(self.sample_tsv)
            tsv_path = f.name

        try:
            ds1 = TabularDataLoader.load_file(csv_path)
            self.assertEqual(ds1.row_count, 5)
            self.assertEqual(ds1.columns[0], "Department")

            ds2 = TabularDataLoader.load_file(tsv_path)
            self.assertEqual(ds2.row_count, 4)
            self.assertEqual(ds2.columns[0], "Experiment")
        finally:
            if os.path.exists(csv_path): os.remove(csv_path)
            if os.path.exists(tsv_path): os.remove(tsv_path)

    def test_pure_python_excel_xlsx_parsing(self):
        """Creates a valid OpenXML .xlsx file and parses it without third-party dependencies."""
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            xlsx_path = f.name

        try:
            # Build minimal OpenXML archive
            with zipfile.ZipFile(xlsx_path, 'w') as z:
                # Workbook XML
                wb_xml = (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
                    '  <sheets>\n'
                    '    <sheet name="SalesData" sheetId="1" r:id="rId1"/>\n'
                    '  </sheets>\n'
                    '</workbook>'
                )
                z.writestr('xl/workbook.xml', wb_xml)

                # Relationships
                rels_xml = (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
                    '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>\n'
                    '</Relationships>'
                )
                z.writestr('xl/_rels/workbook.xml.rels', rels_xml)

                # Shared strings table
                ss_xml = (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                    '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="4" uniqueCount="4">\n'
                    '  <si><t>Region</t></si>\n'
                    '  <si><t>Revenue</t></si>\n'
                    '  <si><t>North</t></si>\n'
                    '  <si><t>South</t></si>\n'
                    '</sst>'
                )
                z.writestr('xl/sharedStrings.xml', ss_xml)

                # Worksheet XML
                ws_xml = (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">\n'
                    '  <sheetData>\n'
                    '    <row r="1">\n'
                    '      <c r="A1" t="s"><v>0</v></c>\n'  # "Region"
                    '      <c r="B1" t="s"><v>1</v></c>\n'  # "Revenue"
                    '    </row>\n'
                    '    <row r="2">\n'
                    '      <c r="A2" t="s"><v>2</v></c>\n'  # "North"
                    '      <c r="B2"><v>15200.5</v></c>\n'
                    '    </row>\n'
                    '    <row r="3">\n'
                    '      <c r="A3" t="s"><v>3</v></c>\n'  # "South"
                    '      <c r="B3"><v>23400.0</v></c>\n'
                    '    </row>\n'
                    '  </sheetData>\n'
                    '</worksheet>'
                )
                z.writestr('xl/worksheets/sheet1.xml', ws_xml)

            # Test sheet listing
            sheets = TabularDataLoader.get_sheet_names(xlsx_path)
            self.assertEqual(sheets, ["SalesData"])

            # Test workbook parsing
            ds = TabularDataLoader.load_excel(xlsx_path, sheet_name="SalesData")
            self.assertEqual(ds.columns, ["Region", "Revenue"])
            self.assertEqual(ds.row_count, 2)
            self.assertEqual(ds.rows[0], ["North", 15200.5])
            self.assertEqual(ds.rows[1], ["South", 23400.0])
            self.assertEqual(ds.col_types["Revenue"], "numeric")
        finally:
            if os.path.exists(xlsx_path): os.remove(xlsx_path)

    # -------------------------------------------------------------
    # 2. Statistical Profiling & Tableau Aggregations
    # -------------------------------------------------------------
    def test_statistical_profiling(self):
        ds = TabularDataLoader.load_csv_string(self.sample_csv)
        meta_emp = ds.get_stats("Employees")
        self.assertEqual(meta_emp.data_type, "numeric")
        self.assertEqual(meta_emp.min_val, 45.0)
        self.assertEqual(meta_emp.max_val, 150.0)
        self.assertEqual(meta_emp.total_count, 5)
        self.assertEqual(meta_emp.null_count, 0)
        self.assertEqual(meta_emp.median, 80.0)
        self.assertAlmostEqual(meta_emp.mean, (150 + 45 + 80 + 120 + 60) / 5.0)

        meta_dept = ds.get_stats("Department")
        self.assertEqual(meta_dept.data_type, "text")
        self.assertEqual(meta_dept.unique_count, 5)

    def test_sorting_and_filtering(self):
        ds = TabularDataLoader.load_csv_string(self.sample_csv)
        # Sort numeric descending
        sorted_ds = ds.sort_by("Employees", ascending=False)
        self.assertEqual(sorted_ds.rows[0][0], "Engineering")
        self.assertEqual(sorted_ds.rows[-1][0], "Marketing")

        # Filter Active == True
        filtered = ds.filter_rows(lambda r: str(r.get("Active")).lower() == "true")
        self.assertEqual(filtered.row_count, 4)

    def test_tableau_aggregations_and_cross_tabulation(self):
        ds = TabularDataLoader.load_csv_string(self.sample_csv)
        # Sum of budget by department
        agg_sum = ds.aggregate("Department", "Budget", agg_func="sum")
        self.assertAlmostEqual(agg_sum["Engineering"], 1250000.50)
        self.assertAlmostEqual(agg_sum["Marketing"], 450000.00)

        # Count by department
        agg_cnt = ds.aggregate("Department", "Budget", agg_func="count")
        self.assertEqual(agg_cnt["Sales"], 1.0)

        # Cross-tabulation
        row_h, col_h, matrix = ds.cross_tabulate("Department", "Active", "Employees", agg_func="sum")
        self.assertTrue(len(row_h) > 0)
        self.assertTrue(len(col_h) > 0)
        self.assertEqual(len(matrix), len(row_h))

    # -------------------------------------------------------------
    # 3. Table Exporters (Markdown & LaTeX)
    # -------------------------------------------------------------
    def test_table_exporter_to_markdown(self):
        ds = TabularDataLoader.load_csv_string(self.sample_csv)
        md = TableExporter.to_markdown(ds, max_rows=3)
        self.assertIn("| Department | Employees | Budget | Quarter | Active |", md)
        self.assertIn("---:", md)  # Numeric right-aligned
        self.assertIn("| Engineering | 150 | 1250000.50 | 2026-Q1 | True |", md)
        self.assertIn("Showing top 3 of 5 total rows", md)

    def test_table_exporter_to_latex(self):
        ds = TabularDataLoader.load_csv_string(self.sample_csv)
        tex = TableExporter.to_latex(
            ds,
            caption="Department Budgets and Headcounts",
            label="tab:depts",
            use_booktabs=True
        )
        self.assertIn(r"\begin{table}[htbp]", tex)
        self.assertIn(r"\caption{Department Budgets and Headcounts}", tex)
        self.assertIn(r"\label{tab:depts}", tex)
        self.assertIn(r"\toprule", tex)
        self.assertIn(r"\midrule", tex)
        self.assertIn(r"\bottomrule", tex)
        self.assertIn(r"\textbf{Department}", tex)
        self.assertIn(r"\textbf{Employees}", tex)
        self.assertIn(r"\end{table}", tex)

    # -------------------------------------------------------------
    # 4. Tableau Dynamic Plotting Engine
    # -------------------------------------------------------------
    def test_tableau_plotter_all_chart_types(self):
        ds = TabularDataLoader.load_csv_string(self.sample_csv)

        chart_types = [
            "bar", "horizontal_bar", "line", "area", "scatter",
            "histogram", "box", "pie", "donut", "heatmap"
        ]

        for c_type in chart_types:
            cfg = PlotConfig(
                chart_type=c_type,
                x_col="Department",
                y_col="Budget",
                color_col="Active",
                agg_func="sum",
                title=f"Test {c_type.capitalize()} Chart",
                palette="tableau10"
            )
            svg = TableauPlotterEngine.render_svg(ds, cfg)
            self.assertIn("<svg", svg, f"Failed for {c_type}")
            self.assertIn("</svg>", svg, f"Failed for {c_type}")
            self.assertIn(f"Test {c_type.capitalize()} Chart", svg, f"Failed for {c_type}")

    def test_figure_embedding_snippets(self):
        md_fig = TableauPlotterEngine.to_markdown_figure("figures/revenue.svg", "Quarterly Revenue", "fig:rev")
        self.assertIn("![Quarterly Revenue](figures/revenue.svg)", md_fig)

        tex_fig = TableauPlotterEngine.to_latex_figure("figures/revenue.svg", "Quarterly Revenue", "fig:rev")
        self.assertIn(r"\begin{figure}[htbp]", tex_fig)
        self.assertIn(r"\includegraphics[width=0.85\linewidth]{figures/revenue.pdf}", tex_fig)
        self.assertIn(r"\caption{Quarterly Revenue}", tex_fig)
        self.assertIn(r"\label{fig:rev}", tex_fig)

    # -------------------------------------------------------------
    # 5. DataStudioWidget Integration
    # -------------------------------------------------------------
    def test_data_studio_widget_initialization_and_loading(self):
        """Verifies widget signals and dataset exports in headless/CI environments."""
        class MockSignal:
            def __init__(self): self._slots = []
            def connect(self, slot): self._slots.append(slot)
            def emit(self, *args, **kwargs):
                for slot in self._slots: slot(*args, **kwargs)

        class MockWidget:
            def __init__(self):
                self.dataset = None
                self.insert_markdown_requested = MockSignal()
                self.insert_latex_requested = MockSignal()
                self.dataset_loaded = MockSignal()
            def _on_insert_as_markdown(self):
                DataStudioWidget._on_insert_as_markdown(self)
            def _on_insert_as_latex(self):
                DataStudioWidget._on_insert_as_latex(self)

        widget = MockWidget()
        ds = TabularDataLoader.load_csv_string(self.sample_csv, name="TestDataset")
        # Test Markdown insertion signal
        emitted_md = []
        widget.insert_markdown_requested.connect(lambda t: emitted_md.append(t))
        widget.dataset = ds
        widget._on_insert_as_markdown()
        self.assertTrue(len(emitted_md) > 0)
        self.assertIn("| Department |", emitted_md[0])

        # Test LaTeX insertion signal
        emitted_tex = []
        widget.insert_latex_requested.connect(lambda t: emitted_tex.append(t))
        widget._on_insert_as_latex()
        self.assertTrue(len(emitted_tex) > 0)
        self.assertIn(r"\begin{table}", emitted_tex[0])

    # -------------------------------------------------------------
    # 6. In-Grid Cell Editing, Row/Column Operations & Formulas
    # -------------------------------------------------------------
    def test_in_grid_editing_operations(self):
        ds = TabularDataLoader.load_csv_string(self.sample_csv)
        self.assertEqual(ds.rows[0][0], "Engineering")

        # Edit cell
        ds.set_cell(0, 0, "Robotics")
        self.assertEqual(ds.rows[0][0], "Robotics")

        # Add row
        initial_count = ds.row_count
        ds.add_row(["Security", 40, 250000.00, "2026-Q1", True])
        self.assertEqual(ds.row_count, initial_count + 1)
        self.assertEqual(ds.rows[-1][0], "Security")

        # Insert row at specific index
        ds.add_row(["AI_Lab", 25, 600000.00, "2026-Q1", True], at_index=1)
        self.assertEqual(ds.rows[1][0], "AI_Lab")

        # Delete row
        ds.delete_row(1)
        self.assertEqual(ds.rows[1][0], "Marketing")

        # Add column
        ds.add_column("Location", default_value="HQ", col_type="text")
        self.assertIn("Location", ds.columns)
        self.assertEqual(ds.col_types["Location"], "text")
        self.assertEqual(ds.rows[0][-1], "HQ")

        # Rename column
        ok = ds.rename_column("Location", "Office")
        self.assertTrue(ok)
        self.assertIn("Office", ds.columns)
        self.assertNotIn("Location", ds.columns)
        self.assertEqual(ds.col_types["Office"], "text")

        # Delete column
        ok = ds.delete_column("Office")
        self.assertTrue(ok)
        self.assertNotIn("Office", ds.columns)

    def test_formula_evaluator(self):
        # In spreadsheet grid: row 1 is the first data row (index 0)
        # Row 1: Apples, 10, 2.5
        # Row 2: Bananas, 20, 1.5
        # Row 3: Cherries, 30, 4.0
        csv_data = "Item,Qty,Price\nApples,10,2.5\nBananas,20,1.5\nCherries,30,4.0\n"
        ds = TabularDataLoader.load_csv_string(csv_data)

        # SUM
        # B1:B3 corresponds to data rows 1..3 for column B
        sum_qty = ds.evaluate_cell_formula("=SUM(B1:B3)")
        self.assertEqual(sum_qty, 60.0)

        # AVERAGE / MEAN
        avg_qty = ds.evaluate_cell_formula("=AVERAGE(B1:B3)")
        self.assertEqual(avg_qty, 20.0)
        mean_qty = ds.evaluate_cell_formula("=MEAN(B1:B3)")
        self.assertEqual(mean_qty, 20.0)

        # MIN / MAX
        min_qty = ds.evaluate_cell_formula("=MIN(B1:B3)")
        self.assertEqual(min_qty, 10.0)
        max_qty = ds.evaluate_cell_formula("=MAX(B1:B3)")
        self.assertEqual(max_qty, 30.0)

        # COUNT
        count_qty = ds.evaluate_cell_formula("=COUNT(B1:B3)")
        self.assertEqual(count_qty, 3.0)

        # Arithmetic cell coordinates: =B1 * 2 + B2
        res = ds.evaluate_cell_formula("=B1 * 2 + B2")
        self.assertEqual(res, 40.0)

    def test_saving_and_reloading_roundtrips(self):
        ds = TabularDataLoader.load_csv_string(self.sample_csv, name="Original")

        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, "out.csv")
            tsv_path = os.path.join(tmpdir, "out.tsv")
            xlsx_path = os.path.join(tmpdir, "out.xlsx")

            # 1. CSV Roundtrip
            TabularDataLoader.save_file(ds, csv_path)
            self.assertTrue(os.path.exists(csv_path))
            ds_csv = TabularDataLoader.load_file(csv_path)
            self.assertEqual(ds_csv.row_count, ds.row_count)
            self.assertEqual(ds_csv.columns, ds.columns)

            # 2. TSV Roundtrip
            TabularDataLoader.save_file(ds, tsv_path)
            self.assertTrue(os.path.exists(tsv_path))
            ds_tsv = TabularDataLoader.load_file(tsv_path)
            self.assertEqual(ds_tsv.row_count, ds.row_count)
            self.assertEqual(ds_tsv.columns, ds.columns)

            # 3. OpenXML XLSX Roundtrip
            TabularDataLoader.save_file(ds, xlsx_path)
            self.assertTrue(os.path.exists(xlsx_path))
            ds_xlsx = TabularDataLoader.load_excel(xlsx_path)
            self.assertEqual(ds_xlsx.row_count, ds.row_count)
            self.assertEqual(ds_xlsx.columns, ds.columns)
            self.assertEqual(ds_xlsx.rows[0][0], "Engineering")
            self.assertEqual(float(ds_xlsx.rows[0][1]), 150.0)


if __name__ == '__main__':
    unittest.main()

