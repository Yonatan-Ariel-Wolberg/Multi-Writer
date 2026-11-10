"""
Unit Tests for Multi-Writer's Advanced Suites:
1. Advanced DOCX & LibreOffice ODT Engine (Pure-Python OOXML, ODT, TOC, Readability, Track Changes)
2. Data Studio (CalcWorkbook with 40+ formulas, Reactive Dashboard, Plotly 20+ charts, KNIME DAG pipeline)
3. Multi-Writer Core (Snowflake Wizard, Split/Merge scenes, Typewriter tracker, BM25 Indexer)
4. LaTeX Overleaf & TeXstudio Suite (Structure Parser, TeX Log Bad-Box Inspector, Wizards, BibTeX Autocomplete)
"""

import os
import tempfile
import unittest

from multi_writer.export.docx_export import DocxEngine
from multi_writer.data_studio.calc_workbook import CalcWorkbook, CalcSheet, col_to_index, index_to_col
from multi_writer.data_studio.dashboard_engine import ReactiveDashboard, KpiCard, ControlSlice
from multi_writer.data_studio.plotly_engine import PlotlyEngine
from multi_writer.data_studio.knime_pipeline import (
    KnimePipeline, CSVReaderNode, RowFilterNode, ColumnFilterNode,
    MathFormulaNode, NormalizerNode, GroupByAggregatorNode
)
from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.core.project import MultiWriterProject
from multi_writer.core.snowflake_wizard import SnowflakeWizard
from multi_writer.editors.typewriter_mode import TypewriterSprintTracker
from multi_writer.core.rust_accelerator import HighPerformanceTextIndexer
from multi_writer.editors.latex_editor import (
    LaTeXStructureParser, TeXLogInspector, LaTeXWizards, LaTeXAutoCompleteEngine
)


class TestAdvancedDocxAndOdt(unittest.TestCase):

    def test_pure_python_ooxml_docx_roundtrip(self):
        """Verifies pure-Python OOXML docx export and import without third-party python-docx."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_docx = os.path.join(tmp_dir, "PureDocx.docx")
            source_md = (
                "# Research Overview\n\n"
                "This study examines pure Python Office Open XML generation.\n\n"
                "## Methodology\n\n"
                "| Sample | Control | Value |\n"
                "| :--- | :--- | :--- |\n"
                "| Group A | Positive | 42 |\n"
                "| Group B | Negative | 18 |\n\n"
                "---pagebreak---\n\n"
                "### Conclusion\n\n"
                "- Finding 1\n"
                "- Finding 2\n"
            )

            # Export via pure-Python OOXML
            saved_path = DocxEngine._export_via_pure_docx(source_md, out_docx, title="Research Overview", author="Dr. Scientist", bibliography=None)
            self.assertTrue(os.path.exists(saved_path))
            self.assertTrue(os.path.getsize(saved_path) > 100)

            # Import back via XML
            imported_md = DocxEngine._import_via_xml(saved_path)
            self.assertIn("# Research Overview", imported_md)
            self.assertIn("## Methodology", imported_md)
            self.assertIn("Group A", imported_md)

    def test_pure_python_odt_libreoffice_roundtrip(self):
        """Verifies pure-Python OpenDocument Text (.odt) export and import for LibreOffice Writer."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_odt = os.path.join(tmp_dir, "LibreOfficeDoc.odt")
            source_md = (
                "# LibreOffice Article\n\n"
                "Paragraph typeset for LibreOffice Writer.\n\n"
                "## Section One\n\n"
                "| ID | Score |\n"
                "| :--- | :--- |\n"
                "| 101 | 95.5 |\n"
            )

            saved_path = DocxEngine.export_odt(source_md, out_odt, title="LibreOffice Article", author="Author Name")
            self.assertTrue(os.path.exists(saved_path))
            self.assertTrue(os.path.getsize(saved_path) > 100)

            # Import back from ODT
            imported_md = DocxEngine.import_odt(saved_path)
            self.assertIn("# LibreOffice Article", imported_md)
            self.assertIn("101", imported_md)

    def test_table_of_contents_generator(self):
        """Verifies hierarchical TOC generation with dot leaders and page estimation."""
        doc_md = (
            "# Introduction\n\n"
            "This is the first chapter.\n\n"
            "## Background\n\n"
            "Historical context goes here.\n\n"
            "### Prior Art\n\n"
            "Review of existing literature.\n\n"
            "# Results\n\n"
            "Experimental findings.\n"
        )
        toc = DocxEngine.generate_toc(doc_md, max_depth=3, dot_leader=True)
        self.assertIn("## Table of Contents", toc)
        self.assertIn("Introduction", toc)
        self.assertIn("Background", toc)
        self.assertIn("Prior Art", toc)
        self.assertIn("Results", toc)
        self.assertIn("....", toc)  # Dot leader

    def test_readability_metrics_calculation(self):
        """Verifies Flesch Reading Ease, Flesch-Kincaid Grade Level, and Gunning Fog calculation."""
        sample_text = (
            "The quick brown fox jumps over the lazy dog. Scientific inquiries require "
            "rigorous experimental methodologies to validate empirical hypotheses. "
            "Simple explanations often provide the most profound insights."
        )
        stats = DocxEngine.calculate_readability(sample_text)
        self.assertGreater(stats["words"], 0)
        self.assertGreater(stats["sentences"], 0)
        self.assertGreater(stats["syllables"], 0)
        self.assertIsInstance(stats["flesch_reading_ease"], float)
        self.assertIsInstance(stats["flesch_kincaid_grade"], float)
        self.assertIsInstance(stats["gunning_fog"], float)
        self.assertGreater(stats["reading_time_min"], 0.0)

    def test_track_changes_and_find_replace(self):
        """Verifies Track Changes review modes (show, accept, reject) and Find & Replace."""
        text = "Original {++inserted novel++} text with {--deleted phrase--} here."

        # Accept all
        accepted = DocxEngine.apply_track_changes(text, mode="accept_all")
        self.assertIn("inserted novel", accepted)
        self.assertNotIn("deleted phrase", accepted)
        self.assertNotIn("{++", accepted)

        # Reject all
        rejected = DocxEngine.apply_track_changes(text, mode="reject_all")
        self.assertNotIn("inserted novel", rejected)
        self.assertIn("deleted phrase", rejected)

        # Find and replace
        rep_text, count = DocxEngine.find_and_replace("The cat sat on the cat mat.", "cat", "dog", match_case=False)
        self.assertEqual(count, 2)
        self.assertEqual(rep_text, "The dog sat on the dog mat.")


class TestDataStudioAdvanced(unittest.TestCase):

    def test_calc_workbook_formulas_and_ranges(self):
        """Verifies CalcWorkbook formula evaluation for SUM, AVERAGE, IF, VLOOKUP, INDEX/MATCH, ROUND."""
        wb = CalcWorkbook("TestWB")
        sheet = wb.get_sheet("Sheet1")

        # Set up numerical data in A1:A5
        sheet.set_cell_by_ref("A1", 10)
        sheet.set_cell_by_ref("A2", 20)
        sheet.set_cell_by_ref("A3", 30)
        sheet.set_cell_by_ref("A4", 40)
        sheet.set_cell_by_ref("A5", 50)

        # Set up formula cells in B1:B5
        sheet.set_cell_by_ref("B1", None, "=SUM(A1:A5)")
        sheet.set_cell_by_ref("B2", None, "=AVERAGE(A1:A5)")
        sheet.set_cell_by_ref("B3", None, "=MIN(A1:A5)")
        sheet.set_cell_by_ref("B4", None, "=MAX(A1:A5)")
        sheet.set_cell_by_ref("B5", None, "=COUNT(A1:A5)")

        wb.evaluate_all()

        self.assertEqual(sheet.get_value(0, 1), 150.0)  # SUM = 150
        self.assertEqual(sheet.get_value(1, 1), 30.0)   # AVERAGE = 30
        self.assertEqual(sheet.get_value(2, 1), 10.0)   # MIN = 10
        self.assertEqual(sheet.get_value(3, 1), 50.0)   # MAX = 50
        self.assertEqual(sheet.get_value(4, 1), 5)      # COUNT = 5

        # Test IF, ROUND, CONCATENATE
        sheet.set_cell_by_ref("C1", None, '=IF(B1>100, "High", "Low")')
        sheet.set_cell_by_ref("C2", None, "=ROUND(3.14159, 2)")
        sheet.set_cell_by_ref("C3", None, '=CONCATENATE("Multi", "-", "Writer")')

        wb.evaluate_all()
        self.assertEqual(sheet.get_value(0, 2), "High")
        self.assertEqual(sheet.get_value(1, 2), 3.14)
        self.assertEqual(sheet.get_value(2, 2), "Multi-Writer")

    def test_calc_workbook_ods_export(self):
        """Verifies pure-Python ODS export for LibreOffice Calc."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_ods = os.path.join(tmp_dir, "Spreadsheet.ods")
            wb = CalcWorkbook("Finance")
            s = wb.get_sheet("Revenue")
            s.set_cell(0, 0, "Quarter")
            s.set_cell(0, 1, "Revenue")
            s.set_cell(1, 0, "Q1")
            s.set_cell(1, 1, 125000)
            s.set_cell(2, 0, "Q2")
            s.set_cell(2, 1, 142000)

            saved = wb.export_ods(out_ods)
            self.assertTrue(os.path.exists(saved))
            self.assertTrue(os.path.getsize(saved) > 100)

    def test_reactive_dashboard_and_slices(self):
        """Verifies ReactiveDashboard KPI calculation and dynamic filtering."""
        ds = TabularDataset(
            name="Sales",
            columns=["Region", "Product", "Revenue"],
            rows=[
                ["North", "Widget", 100],
                ["North", "Gadget", 200],
                ["South", "Widget", 150],
                ["South", "Gadget", 250],
            ]
        )
        dash = ReactiveDashboard("Executive View", base_dataset=ds)
        dash.add_kpi("Total Revenue", lambda d: sum(float(r[2]) for r in d.rows), target=500.0)
        dash.add_slice("Region Filter", "dropdown", "Region")

        self.assertEqual(dash.kpi_cards[0].current_value, 700.0)
        self.assertEqual(dash.kpi_cards[0].status, "positive")

        # Filter to North only
        dash.set_slice_value("Region Filter", "North")
        self.assertEqual(dash.kpi_cards[0].current_value, 300.0)
        self.assertEqual(len(dash.filtered_dataset.rows), 2)

    def test_plotly_interactive_engine(self):
        """Verifies PlotlyEngine chart generation and LaTeX pgfplots exporter."""
        html_bar = PlotlyEngine.render_interactive_chart(
            "bar",
            {"labels": ["Q1", "Q2", "Q3"], "values": [10, 20, 30]},
            title="Quarterly Growth"
        )
        self.assertIn("Quarterly Growth", html_bar)
        self.assertIn("<svg", html_bar)

        latex_tikz = PlotlyEngine.generate_latex_pgfplots(
            "line",
            {"x": [1, 2, 3], "y": [10, 15, 25]},
            caption="Experiment Trajectory"
        )
        self.assertIn(r"\begin{tikzpicture}", latex_tikz)
        self.assertIn(r"\begin{axis}", latex_tikz)

    def test_knime_pipeline_dag_execution(self):
        """Verifies KNIME DAG workflow execution across CSV reader, filter, math formula, and aggregator."""
        raw_ds = TabularDataset(
            name="RawInput",
            columns=["Category", "Value"],
            rows=[["A", 10], ["A", 20], ["B", 30], ["B", 40], ["C", 5]]
        )
        pipeline = KnimePipeline("Data Processing Workflow")

        # 1. Ingest
        n_reader = CSVReaderNode("node_1", config={"dataset": raw_ds})
        # 2. Filter Value >= 10
        n_filter = RowFilterNode("node_2", config={"column": "Value", "operator": ">=", "value": 10})
        # 3. Double Value
        n_math = MathFormulaNode("node_3", config={"new_column_name": "Doubled", "formula": lambda r, c: float(r[1]) * 2})
        # 4. Group by Category and sum Doubled
        n_group = GroupByAggregatorNode("node_4", config={"group_by": "Category", "aggregate_column": "Doubled", "function": "sum"})

        pipeline.add_node(n_reader)
        pipeline.add_node(n_filter)
        pipeline.add_node(n_math)
        pipeline.add_node(n_group)

        pipeline.connect("node_1", "node_2")
        pipeline.connect("node_2", "node_3")
        pipeline.connect("node_3", "node_4")

        outputs = pipeline.execute()

        final_ds = outputs["node_4"]
        self.assertEqual(len(final_ds.rows), 2)  # A and B (C was filtered out)
        # Category A doubled sum: (10*2) + (20*2) = 60
        row_a = [r for r in final_ds.rows if r[0] == "A"][0]
        self.assertEqual(row_a[1], 60.0)


class TestCoreStoryAndLaTeX(unittest.TestCase):

    def test_split_and_merge_scenes_in_project(self):
        """Verifies splitting document at cursor and merging scenes in MultiWriterProject."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            proj = MultiWriterProject(tmp_dir)
            proj.initialize_new("Novel", template="novel")

            item = proj.add_item("Chapter 1", item_type="text")
            proj.save_text(item.id, "Part One text here. Part Two text continues.")

            # Split at character index 20
            orig_item, new_item = proj.split_item(item.id, split_index=20, new_title="Chapter 1 - Scene 2")
            self.assertEqual(orig_item.title, "Chapter 1")
            self.assertEqual(new_item.title, "Chapter 1 - Scene 2")
            self.assertIn("Part One", proj.get_text(orig_item.id))
            self.assertIn("Part Two", proj.get_text(new_item.id))

            # Merge back
            merged = proj.merge_items([orig_item.id, new_item.id], merged_title="Merged Chapter 1")
            self.assertEqual(merged.id, orig_item.id)
            self.assertIn("***", proj.get_text(merged.id))
            self.assertNotIn(new_item.id, proj.items)

    def test_snowflake_wizard_sync_to_binder(self):
        """Verifies Manuskript Snowflake Wizard steps and syncing directly into Binder."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            proj = MultiWriterProject(tmp_dir)
            proj.initialize_new("Epic Novel", template="novel")

            wizard = SnowflakeWizard()
            wizard.logline = "A young physicist discovers a temporal paradox threatening the galaxy."
            wizard.setup = "Protagonist studies quantum anomalies."
            wizard.disaster_1 = "The collider breaches spacetime."
            wizard.add_character("Elena Vance", role="Protagonist", ambition="Unify physics", goal="Close rift")

            wizard.add_scene("Chapter 1", "The Anomaly", pov="Elena Vance", goal="Calibrate detector", tension=6)
            wizard.add_scene("Chapter 1", "The Breach", pov="Elena Vance", goal="Contain reactor", tension=9)

            # Sync to binder
            wizard.sync_to_project_binder(proj)

            titles = [it.title for it in proj.items.values()]
            self.assertIn("Chapter 1", titles)
            self.assertIn("The Anomaly", titles)
            self.assertIn("The Breach", titles)

    def test_typewriter_tracker_and_high_perf_indexer(self):
        """Verifies Typewriter sprint velocity tracker and BM25 text indexer."""
        tracker = TypewriterSprintTracker(target_minutes=25, goal_words=200)
        tracker.start_sprint(initial_words=100)
        tracker.update_words(180)
        self.assertEqual(tracker.get_words_written(), 80)
        self.assertEqual(tracker.get_progress_percent(), 40.0)

        # High Performance Indexer
        indexer = HighPerformanceTextIndexer()
        indexer.index_document("doc_1", "The quantum singularity warped gravity across spacetime.")
        indexer.index_document("doc_2", "A mysterious stranger arrived at the tavern in the rain.")

        results = indexer.search("quantum gravity")
        self.assertTrue(len(results) > 0)
        self.assertEqual(results[0][0], "doc_1")

    def test_latex_structure_parser_and_tex_log_inspector(self):
        """Verifies LaTeXStructureParser and TeXLogInspector bad-box analyzer."""
        tex_source = (
            "\\chapter{Quantum Mechanics}\n"
            "Intro paragraph.\n\n"
            "\\section{Schrodinger Equation}\n"
            "\\label{sec:schrodinger}\n"
            "\\begin{equation}\n"
            "i\\hbar\\frac{\\partial}{\\partial t}\\Psi = \\hat{H}\\Psi\n"
            "\\end{equation}\n\n"
            "\\begin{figure}[htbp]\n"
            "  \\caption{Potential Well}\n"
            "\\end{figure}\n"
        )
        items = LaTeXStructureParser.parse_structure(tex_source)
        types = [it.item_type for it in items]
        self.assertIn("chapter", types)
        self.assertIn("section", types)
        self.assertIn("equation", types)
        self.assertIn("figure", types)

        # TeX log parsing (Errors, Warnings, Bad Boxes)
        mock_log = (
            "This is pdfTeX, Version 3.141592653\n"
            "LaTeX Warning: Reference `sec:intro' on page 1 undefined on input line 24.\n"
            "Overfull \\hbox (18.42pt too wide) in paragraph at lines 45--50\n"
            "! Undefined control sequence.\n"
            "l.62 \\nonexistentmacro\n"
        )
        parsed_log = TeXLogInspector.parse_log(mock_log)
        self.assertEqual(len(parsed_log["warnings"]), 1)
        self.assertEqual(len(parsed_log["bad_boxes"]), 1)
        self.assertEqual(parsed_log["bad_boxes"][0]["pt_overflow"], 18.42)
        self.assertEqual(len(parsed_log["errors"]), 1)
        self.assertEqual(parsed_log["errors"][0]["line"], 62)

    def test_latex_wizards_and_autocomplete(self):
        """Verifies LaTeX matrix, table, and Beamer frame wizards and BibTeX autocompletion."""
        matrix_code = LaTeXWizards.generate_matrix(rows=2, cols=2, style="pmatrix")
        self.assertIn(r"\begin{pmatrix}", matrix_code)
        self.assertIn(r"\end{pmatrix}", matrix_code)

        table_code = LaTeXWizards.generate_table(rows=3, cols=2, booktabs=True)
        self.assertIn(r"\toprule", table_code)
        self.assertIn(r"\bottomrule", table_code)

        beamer_frame = LaTeXWizards.generate_beamer_frame("Key Results", pause=True)
        self.assertIn(r"\begin{frame}{Key Results}", beamer_frame)
        self.assertIn(r"\pause", beamer_frame)

        # Autocomplete
        bib_sample = (
            "@article{einstein1905,\n"
            "  author = {Albert Einstein},\n"
            "  title = {On the Electrodynamics of Moving Bodies},\n"
            "  year = {1905}\n"
            "}\n"
        )
        keys = LaTeXAutoCompleteEngine.extract_bib_keys(bib_sample)
        self.assertEqual(len(keys), 1)
        self.assertEqual(keys[0]["key"], "einstein1905")
        self.assertIn("Einstein", keys[0]["author"])


if __name__ == '__main__':
    unittest.main()
