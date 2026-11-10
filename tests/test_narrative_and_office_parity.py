"""
Comprehensive Unit Tests for Narrative Hierarchy (Chapter/Scene breakdown)
and Office Parity Suites (LibreOffice Writer/Calc, Word, Excel, Superset, KNIME, Overleaf).
"""

import os
import shutil
import tempfile
import unittest

from multi_writer.core.project import MultiWriterProject, BinderItem
from multi_writer.core.chapter_scene_manager import ChapterSceneManager, ChapterFragment, SceneFragment
from multi_writer.export.docx_export import DocxEngine
from multi_writer.data_studio.calc_workbook import CalcWorkbook, CalcSheet
from multi_writer.data_studio.knime_pipeline import (
    KnimePipeline, CSVReaderNode, RowFilterNode, ColumnFilterNode,
    MathFormulaNode, NormalizerNode, GroupByAggregatorNode,
    JoinerNode, MissingValueHandlerNode, DuplicateRemoverNode,
    StringManipulatorNode, LinearRegressionNode
)
from multi_writer.data_studio.dataset import TabularDataset


class TestNarrativeAndOfficeParity(unittest.TestCase):

    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="mw_narrative_test_")
        self.project = MultiWriterProject(self.test_dir)
        self.project.initialize_new(title="Test Novel", template="novel")

    def tearDown(self):
        if os.path.exists(self.test_dir):
            shutil.rmtree(self.test_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # 1. Chapter and Scene Management
    # -------------------------------------------------------------------------
    def test_detect_chapters_and_scenes_markdown(self):
        raw_text = """
# Chapter 1: The Gathering
The council had assembled in the high tower.
> POV: Arthur | Goal: Form the alliance | Conflict: Distrust | Tension: 7

Arthur gazed across the marble table.

***

The rain began to fall heavily on the glass dome.
> POV: Guinevere | Goal: Mediate peace | Conflict: Arthur's pride | Tension: 6

Guinevere adjusted her cloak.

# Chapter 2: The March
The legions marched at dawn.
        """
        chapters = ChapterSceneManager.detect_chapters_and_scenes(raw_text)
        self.assertEqual(len(chapters), 2)
        self.assertEqual(chapters[0].title, "Chapter 1: The Gathering")
        self.assertEqual(len(chapters[0].scenes), 2)
        self.assertEqual(chapters[0].scenes[0].pov_character, "Arthur")
        self.assertEqual(chapters[0].scenes[0].tension_rating, 7)
        self.assertEqual(chapters[0].scenes[1].pov_character, "Guinevere")
        self.assertEqual(chapters[1].title, "Chapter 2: The March")
        self.assertEqual(len(chapters[1].scenes), 1)

    def test_detect_chapters_latex(self):
        latex_text = r"""
\chapter{Introduction to Quantum Gravitation}
In this chapter we review the canonical quantization of spacetime.

\section{Historical Background}
Early formulations by Wheeler and DeWitt.

\chapter{Path Integrals in Curved Space}
We consider Euclidean metrics on compact manifolds.
        """
        chapters = ChapterSceneManager.detect_chapters_and_scenes(latex_text)
        self.assertEqual(len(chapters), 2)
        self.assertEqual(chapters[0].title, "Introduction to Quantum Gravitation")
        self.assertEqual(chapters[1].title, "Path Integrals in Curved Space")

    def test_import_and_split_project_binder(self):
        manuscript_text = """
# Chapter 1: The Beginning
Scene one starts with mystery.
***
Scene two escalates the stakes.

# Chapter 2: The Climax
The final confrontation unfolds.
        """
        created_chaps = ChapterSceneManager.import_text_as_chapters_and_scenes(
            self.project, manuscript_text
        )
        self.assertEqual(len(created_chaps), 2)

        # Verify items in project
        chap1_item = self.project.items[created_chaps[0]]
        self.assertEqual(chap1_item.type, "folder")
        self.assertEqual(len(chap1_item.children), 2)

        scene1_item = self.project.items[chap1_item.children[0]]
        self.assertEqual(scene1_item.type, "text")
        self.assertIn("Scene one starts with mystery", self.project.get_text(scene1_item.id))

    def test_split_and_merge_chapter_scenes(self):
        # Create a single chapter with continuous text
        chap = self.project.add_item("Chapter 3", item_type="text")
        full_text = "Part A: Journey begins.\n\n***\n\nPart B: Encounter in forest.\n\n***\n\nPart C: Reaching castle."
        self.project.save_text(chap.id, full_text)

        # Split into child scenes
        scene_ids = ChapterSceneManager.split_chapter_into_scenes(self.project, chap.id)
        self.assertEqual(len(scene_ids), 3)
        self.assertEqual(chap.type, "folder")
        self.assertEqual(len(chap.children), 3)
        self.assertIn("Journey begins", self.project.get_text(scene_ids[0]))

        # Now merge them back into a single chapter
        merged = ChapterSceneManager.merge_scenes_into_chapter(self.project, chap.id, scene_ids)
        self.assertEqual(merged.type, "text")
        self.assertIn("Part A", self.project.get_text(merged.id))
        self.assertIn("Part C", self.project.get_text(merged.id))

    def test_latex_multi_chapter_split_and_compile(self):
        doc = r"""\documentclass{book}
\usepackage{amsmath}
\title{Astrophysics}
\begin{document}
\maketitle

\chapter{Stellar Interiors}
Energy transport by radiation and convection.

\chapter{Black Hole Dynamics}
The event horizon and Hawking temperature.

\end{document}"""
        split_res = ChapterSceneManager.split_latex_into_chapters(doc)
        self.assertIn(r"\documentclass{book}", split_res["preamble"])
        self.assertEqual(len(split_res["chapters"]), 2)
        self.assertEqual(split_res["chapters"][0]["title"], "Stellar Interiors")
        self.assertEqual(split_res["chapters"][1]["title"], "Black Hole Dynamics")

        # Compile back
        recompiled = ChapterSceneManager.compile_latex_project(split_res, use_include=True)
        self.assertIn(r"\include{chapter_stellar_interiors}", recompiled)
        self.assertIn(r"\include{chapter_black_hole_dynamics}", recompiled)
        self.assertIn(r"\end{document}", recompiled)

    # -------------------------------------------------------------------------
    # 2. DOCX, ODT & LibreOffice Writer Parity
    # -------------------------------------------------------------------------
    def test_extract_footnotes_and_endnotes(self):
        text = """
As demonstrated in classical mechanics[^1], energy is conserved.
Furthermore, general relativity confirms this principle[^endnote-1].

[^1]: Newton, I. (1687) Principia Mathematica.
[^endnote-1]: Einstein, A. (1915) Die Feldgleichungen der Gravitation.
        """
        body, fts, ends = DocxEngine.extract_footnotes_and_endnotes(text)
        self.assertIn("1", fts)
        self.assertIn("Newton", fts["1"])
        self.assertIn("endnote-1", ends)
        self.assertIn("Einstein", ends["endnote-1"])
        self.assertNotIn("[^1]:", body)

    def test_mail_merge_engine(self):
        template = "Dear <<title>> <<name>>,\nYour account balance for {{month}} is ${{balance}}.\n{{#if vip}}Thank you for being a Gold VIP member!{{/if}}"
        records = [
            {"title": "Dr.", "name": "Hawking", "month": "October", "balance": "0.00", "vip": "True"},
            {"title": "Prof.", "name": "Feynman", "month": "November", "balance": "42.50", "vip": "False"}
        ]
        merged = DocxEngine.mail_merge(template, records)
        self.assertEqual(len(merged), 2)
        self.assertIn("Dear Dr. Hawking", merged[0])
        self.assertIn("Gold VIP member", merged[0])
        self.assertIn("Dear Prof. Feynman", merged[1])
        self.assertNotIn("Gold VIP member", merged[1])

    def test_advanced_readability_metrics(self):
        sample = "The fundamental consequence of the theory of special relativity is the equivalence of inertial mass and electrostatic or gravitational energy. This formulation changed theoretical physics fundamentally."
        metrics = DocxEngine.calculate_readability(sample)
        self.assertIn("coleman_liau", metrics)
        self.assertIn("automated_readability_index", metrics)
        self.assertIn("smog_index", metrics)
        self.assertGreater(metrics["coleman_liau"], 0)
        self.assertGreater(metrics["automated_readability_index"], 0)

    # -------------------------------------------------------------------------
    # 3. LibreOffice Calc & Excel Parity: Pivot Tables & Goal Seek
    # -------------------------------------------------------------------------
    def test_calc_pivot_table_generation(self):
        wb = CalcWorkbook("TestWB")
        sheet = wb.sheets["Sheet1"]

        # Populate sales dataset
        data = [
            ["Region", "Category", "Sales"],
            ["North", "Electronics", 100],
            ["North", "Furniture", 50],
            ["South", "Electronics", 200],
            ["South", "Furniture", 80],
            ["North", "Electronics", 150]
        ]
        for r, row in enumerate(data):
            for c, val in enumerate(row):
                sheet.set_cell(r, c, val)

        pivot = wb.create_pivot_table(
            source_sheet_name="Sheet1",
            row_field="Region",
            col_field="Category",
            value_field="Sales",
            agg_func="SUM"
        )

        self.assertIsNotNone(pivot)
        self.assertEqual(pivot.get_value(0, 0), "Region")
        # Check that Grand Total row exists
        found_gt = False
        for r in range(pivot.max_row):
            if pivot.get_value(r, 0) == "Grand Total":
                found_gt = True
                break
        self.assertTrue(found_gt)

    def test_calc_goal_seek_solver(self):
        wb = CalcWorkbook("GoalSeekWB")
        sheet = wb.sheets["Sheet1"]

        # Formula: C1 = A1 * 2 + 10. Solve for A1 such that C1 = 50 (Expected A1 = 20)
        sheet.set_cell(0, 0, 5)  # A1 = 5 initially
        sheet.set_cell(0, 2, 0, formula="A1 * 2 + 10")  # C1

        solved_val = wb.goal_seek("Sheet1", target_cell_ref="C1", target_value=50.0, changing_cell_ref="A1")
        self.assertAlmostEqual(solved_val, 20.0, places=1)
        self.assertAlmostEqual(float(sheet.get_value(0, 0)), 20.0, places=1)

    def test_calc_additional_formulas(self):
        wb = CalcWorkbook("FormulaWB")
        sheet = wb.sheets["Sheet1"]

        # Date functions
        d_today = wb.evaluate_formula("=TODAY()", sheet)
        self.assertRegex(d_today, r"^\d{4}-\d{2}-\d{2}$")

        date_val = wb.evaluate_formula("=DATE(2026, 10, 8)", sheet)
        self.assertEqual(date_val, "2026-10-08")
        self.assertEqual(wb.evaluate_formula(f'=YEAR("{date_val}")', sheet), 2026)

        # Text functions
        sub_val = wb.evaluate_formula('=SUBSTITUTE("Hello World", "World", "Universe")', sheet)
        self.assertEqual(sub_val, "Hello Universe")

        prop_val = wb.evaluate_formula('=PROPER("quantum physics")', sheet)
        self.assertEqual(prop_val, "Quantum Physics")

        # Math functions
        ceil_val = wb.evaluate_formula("=CEILING(4.2, 1)", sheet)
        self.assertEqual(ceil_val, 5.0)

        floor_val = wb.evaluate_formula("=FLOOR(4.8, 1)", sheet)
        self.assertEqual(floor_val, 4.0)

        # Logic functions
        ifs_val = wb.evaluate_formula("=IFS(10 > 20, 1, 5 < 10, 42)", sheet)
        self.assertEqual(ifs_val, 42)

    # -------------------------------------------------------------------------
    # 4. KNIME Advanced Data Pipeline Nodes
    # -------------------------------------------------------------------------
    def test_knime_joiner_and_regression_nodes(self):
        pipeline = KnimePipeline("AdvancedWorkflow")

        # Table 1: Students
        ds1 = TabularDataset("Students", ["ID", "Name", "HoursStudied"], [
            [1, "Alice", 10],
            [2, "Bob", 5],
            [3, "Charlie", 15],
            [4, "Dana", 2]
        ])
        # Table 2: Exam Scores
        ds2 = TabularDataset("Scores", ["ID", "Score"], [
            [1, 95],
            [2, 70],
            [3, 98],
            [4, 55]
        ])

        reader1 = CSVReaderNode("r1", "Reader1", config={"dataset": ds1})
        reader2 = CSVReaderNode("r2", "Reader2", config={"dataset": ds2})
        joiner = JoinerNode("j1", "Joiner", config={"left_key": "ID", "right_key": "ID", "join_type": "inner"})
        regress = LinearRegressionNode("reg1", "Regression", config={"feature_column": "HoursStudied", "target_column": "Score"})

        pipeline.add_node(reader1)
        pipeline.add_node(reader2)
        pipeline.add_node(joiner)
        pipeline.add_node(regress)

        pipeline.connect("r1", "j1")
        pipeline.connect("r2", "j1")
        pipeline.connect("j1", "reg1")

        outputs = pipeline.execute()
        joined_ds = outputs["j1"]
        self.assertEqual(len(joined_ds.rows), 4)
        self.assertIn("HoursStudied", joined_ds.columns)
        self.assertIn("Score", joined_ds.columns)

        reg_ds = outputs["reg1"]
        self.assertIn("Pred_Score", reg_ds.columns)
        self.assertGreater(regress.r_squared, 0.8)  # Strong correlation expected


if __name__ == "__main__":
    unittest.main()
