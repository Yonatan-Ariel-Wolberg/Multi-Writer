"""
Wave K Comprehensive Regression Suite — Slides Transitions/Animations & Smart Diagrams,
Notebook bdb Debugger/Reactive Widgets/Env Discovery, Visual No-Code ETL & Recipes,
Commercial Zero-Telemetry Diagnostics/Offline License/CycloneDX 1.5 Zero-GPL SBOM,
and SuiteTabsMixin Shell Wiring + Live Multilingual Retranslation.
"""

from __future__ import annotations

import ast
import datetime
import hashlib
import json
import os
import pathlib
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.core.commercial_ops import (
    OfflineLicenseVerifier,
    export_sanitized_diagnostics_zip,
)
from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.data_studio.knime_pipeline import (
    ComputeColumnNode,
    KnimePipeline,
    MergeColumnsNode,
    PivotWideNode,
    RegexExtractNode,
    SplitColumnNode,
    TypeCastNode,
    UnpivotMeltNode,
    VisualETLPipeline,
    safe_eval_row_expression,
)
from multi_writer.data_studio.notebook_kernel import (
    NotebookDebugger,
    PersistentPythonKernel,
    ReactiveWidgetRegistry,
    discover_local_environments,
    mw_checkbox,
    mw_dropdown,
    mw_slider,
)
from multi_writer.data_studio.notebook_tab import NotebookStudioTab
from multi_writer.data_studio.smart_diagrams import (
    DIAGRAM_TYPES,
    PALETTES,
    SmartDiagramEngine,
    SmartDiagramSpec,
    render_smart_diagram,
)
from multi_writer.export.pptx_export import (
    ASVG_NS,
    P14_NS,
    P_NS,
    PptxExporter,
    SlideItem,
    VALID_TRANSITIONS,
)
from multi_writer.ui.slide_studio_tab import SlideDeckStudioTab
from tests.qt_test_helpers import (
    cleanup_mainwindow,
    cleanup_widget,
    ensure_qapplication,
)


def _read_png_phys_chunk(png_bytes: bytes):
    """Parse PNG chunks and return (ppu_x, ppu_y, unit) from pHYs chunk, or None."""
    if not png_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    pos = 8
    n = len(png_bytes)
    while pos + 12 <= n:
        length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        ctype = png_bytes[pos + 4 : pos + 8]
        data = png_bytes[pos + 8 : pos + 8 + length]
        if ctype == b"pHYs" and length == 9:
            return struct.unpack(">IIB", data)
        pos += 12 + length
    return None


class TestPptxTransitionsBulletRevealAndSmartDiagrams(unittest.TestCase):
    """Tests PPTX OOXML <p:transition>, <p:timing> bullet reveal, round-trip, and Smart Diagrams."""

    def test_pptx_transitions_and_bullet_reveal_xml_and_roundtrip(self):
        slides = [
            SlideItem(
                title="Opening",
                subtitle="Wave K Presentation",
                layout="title",
                transition="fade",
                transition_ms=500,
                bullet_reveal=False,
            ),
            SlideItem(
                title="Key Findings",
                body_markdown="- First finding\n- Second finding\n- Third finding",
                layout="title_content",
                transition="push",
                transition_ms=250,
                bullet_reveal=True,
            ),
            SlideItem(
                title="Methods Wipe",
                body_markdown="- Step A\n- Step B",
                layout="title_content",
                transition="wipe",
                transition_ms=1100,
                bullet_reveal=True,
            ),
            SlideItem(
                title="Cut Transition",
                body_markdown="Quick cut slide.",
                layout="title_content",
                transition="cut",
                transition_ms=300,
                bullet_reveal=False,
            ),
            SlideItem(
                title="Split Transition",
                body_markdown="- Left item\n- Right item",
                layout="title_content",
                transition="split",
                transition_ms=650,
                bullet_reveal=True,
            ),
            SlideItem(
                title="No Transition",
                body_markdown="Plain static slide.",
                layout="title_content",
                transition="none",
                bullet_reveal=False,
            ),
        ]

        with tempfile.TemporaryDirectory(prefix="mw_wavek_pptx_") as td:
            out_pptx = os.path.join(td, "transitions.pptx")
            PptxExporter.export_pptx(slides, out_pptx, title="Wave K Transitions")

            with zipfile.ZipFile(out_pptx, "r") as zf:
                self.assertIsNone(zf.testzip())

                # Slide 1: fade (med, 500ms), no timing
                s1 = ET.fromstring(zf.read("ppt/slides/slide1.xml"))
                tr1 = s1.find(f"{{{P_NS}}}transition")
                self.assertIsNotNone(tr1)
                self.assertEqual(tr1.attrib.get("spd"), "med")
                self.assertEqual(tr1.attrib.get("advClick"), "1")
                self.assertEqual(tr1.attrib.get(f"{{{P14_NS}}}dur"), "500")
                self.assertIsNotNone(tr1.find(f"{{{P_NS}}}fade"))
                self.assertIsNone(s1.find(f"{{{P_NS}}}timing"))

                # Slide 2: push (fast, 250ms) + bullet reveal <p:timing> + <p:bldP build="p">
                s2 = ET.fromstring(zf.read("ppt/slides/slide2.xml"))
                tr2 = s2.find(f"{{{P_NS}}}transition")
                self.assertIsNotNone(tr2)
                self.assertEqual(tr2.attrib.get("spd"), "fast")
                self.assertIsNotNone(tr2.find(f"{{{P_NS}}}push"))
                tm2 = s2.find(f"{{{P_NS}}}timing")
                self.assertIsNotNone(tm2)
                bld_p = tm2.find(f".//{{{P_NS}}}bldLst/{{{P_NS}}}bldP")
                self.assertIsNotNone(bld_p)
                self.assertEqual(bld_p.attrib.get("build"), "p")
                prgs = tm2.findall(f".//{{{P_NS}}}pRg")
                self.assertEqual(len(prgs), 3)

                # Slide 3: wipe (slow, 1100ms)
                s3 = ET.fromstring(zf.read("ppt/slides/slide3.xml"))
                tr3 = s3.find(f"{{{P_NS}}}transition")
                self.assertIsNotNone(tr3)
                self.assertEqual(tr3.attrib.get("spd"), "slow")
                self.assertIsNotNone(tr3.find(f"{{{P_NS}}}wipe"))

                # Slide 4: cut
                s4 = ET.fromstring(zf.read("ppt/slides/slide4.xml"))
                self.assertIsNotNone(s4.find(f"{{{P_NS}}}transition/{{{P_NS}}}cut"))

                # Slide 5: split
                s5 = ET.fromstring(zf.read("ppt/slides/slide5.xml"))
                self.assertIsNotNone(s5.find(f"{{{P_NS}}}transition/{{{P_NS}}}split"))

                # Slide 6: none -> no <p:transition>, no <p:timing>
                s6 = ET.fromstring(zf.read("ppt/slides/slide6.xml"))
                self.assertIsNone(s6.find(f"{{{P_NS}}}transition"))
                self.assertIsNone(s6.find(f"{{{P_NS}}}timing"))

            # Round-trip import preserves transitions, durations, and bullet_reveal flags
            imported = PptxExporter.import_pptx(out_pptx)
            self.assertEqual(len(imported), 6)
            expected = [
                ("fade", 500, False),
                ("push", 250, True),
                ("wipe", 1100, True),
                ("cut", 300, False),
                ("split", 650, True),
                ("none", 500, False),
            ]
            for idx, (exp_tr, exp_ms, exp_rev) in enumerate(expected):
                self.assertEqual(imported[idx].transition, exp_tr, f"Slide {idx + 1} transition mismatch")
                self.assertEqual(imported[idx].transition_ms, exp_ms, f"Slide {idx + 1} transition_ms mismatch")
                self.assertEqual(imported[idx].bullet_reveal, exp_rev, f"Slide {idx + 1} bullet_reveal mismatch")

    def test_all_seven_smart_diagram_families_xss_and_600dpi_png(self):
        self.assertEqual(len(DIAGRAM_TYPES), 7)
        xss_payload = '<script>alert("xss")</script> & \'quoted\''

        for dtype in DIAGRAM_TYPES:
            with self.subTest(diagram_type=dtype):
                items = [
                    {"label": f"Stage 1 {xss_payload}", "detail": "Detail <alpha> & beta"},
                    {"label": "Stage 2", "detail": "Second detail", "parent": 0},
                    {"label": "Stage 3", "detail": "Third detail", "parent": 0},
                    {"label": "Stage 4", "detail": "Fourth detail", "parent": 1},
                ]
                svg = render_smart_diagram(
                    dtype,
                    items=items,
                    title=f"Title {xss_payload}",
                    subtitle=f"Sub {xss_payload}",
                    palette="okabe_ito",
                    axis_x=("Low <X>", "High & X"),
                    axis_y=("Low <Y>", "High & Y"),
                    intersections={"AB": "A&B", "ABC": "<Core>"},
                )
                root = ET.fromstring(svg.encode("utf-8"))
                self.assertTrue(root.tag.endswith("svg"))
                self.assertEqual(root.attrib.get("data-diagram-type"), dtype)
                # Ensure zero <script> elements were injected
                script_nodes = [el for el in root.iter() if el.tag.lower().endswith("script")]
                self.assertEqual(script_nodes, [], f"XSS <script> tag leaked in {dtype}")
                self.assertNotIn("<script>", svg.lower())
                self.assertIn("&lt;script&gt;", svg)

        # Also test 2-set Venn and all editorial palettes
        svg_venn2 = SmartDiagramEngine.render_spec(
            SmartDiagramSpec(
                diagram_type="venn",
                title="2-Set Overlap",
                items=["Cohort A", "Cohort B"],
                intersections={"AB": "n=42"},
                palette="editorial_sepia",
            )
        )
        ET.fromstring(svg_venn2.encode("utf-8"))
        self.assertIn("n=42", svg_venn2)
        self.assertGreaterEqual(len(PALETTES), 4)

        # Test 600-DPI PNG export + pHYs chunk verification + PPTX <asvg:svgBlip> integration
        with tempfile.TemporaryDirectory(prefix="mw_wavek_smart_") as td:
            svg_chevron = render_smart_diagram("process_chevron", title="Genomic Pipeline")
            png_path = os.path.join(td, "chevron_600dpi.png")
            SmartDiagramEngine.export_png_600dpi(svg_chevron, png_path, dpi=600)
            self.assertTrue(os.path.isfile(png_path))
            raw_png = pathlib.Path(png_path).read_bytes()
            phys = _read_png_phys_chunk(raw_png)
            self.assertIsNotNone(phys, "Exported PNG missing pHYs DPI chunk")
            ppu_x, ppu_y, unit = phys
            self.assertEqual(unit, 1)
            self.assertEqual(ppu_x, 23622)
            self.assertEqual(ppu_y, 23622)

            # SlideDeckStudioTab headless Qt test: transition + bullet reveal + Insert Smart Diagram
            ensure_qapplication()
            tab = SlideDeckStudioTab()
            try:
                tab.add_slide("Pipeline Overview", layout="title_content")
                tab.set_slide_transition("wipe", 700)
                tab.set_bullet_reveal(True)
                svg_file = tab.insert_smart_diagram("cycle", output_dir=td)
                self.assertTrue(os.path.isfile(svg_file))
                slides_out = tab.get_slides()
                active = slides_out[tab._current_index]
                self.assertEqual(active.transition, "wipe")
                self.assertEqual(active.transition_ms, 700)
                self.assertTrue(active.bullet_reveal)
                self.assertEqual(active.image_path, svg_file)

                pptx_path = os.path.join(td, "smart_deck.pptx")
                tab._base_dir = td
                tab.export_pptx_to(pptx_path)
                with zipfile.ZipFile(pptx_path, "r") as zf:
                    s2_xml = zf.read("ppt/slides/slide2.xml").decode("utf-8")
                    self.assertIn(ASVG_NS, s2_xml)
                    self.assertIn("svgBlip", s2_xml)
                    self.assertIn("<p:wipe", s2_xml)
                    self.assertIn("<p:timing>", s2_xml)
            finally:
                cleanup_widget(tab)


class TestNotebookDebuggerReactiveWidgetsAndEnvs(unittest.TestCase):
    """Tests NotebookDebugger, reactive widgets, local env discovery, and NotebookStudioTab wiring."""

    def test_notebook_debugger_breakpoints_steps_locals_and_timeout(self):
        dbg = NotebookDebugger()
        dbg.set_breakpoint(3)
        dbg.set_breakpoint(5)
        self.assertEqual(dbg.get_breakpoints(), [3, 5])

        code = (
            "a = 10\n"
            "b = 20\n"
            "c = a + b\n"
            "print('sum=', c)\n"
            "d = c * 2\n"
        )
        res = dbg.run_debug(code, namespace={})
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(res["step_count"], 5)
        self.assertIn(3, res["breakpoints_hit"])
        self.assertIn(5, res["breakpoints_hit"])
        self.assertIn("sum= 30", res["stdout"])
        self.assertEqual(res["final_locals"].get("d"), "60")

        # Traverse with step_over and continue_to_breakpoint
        dbg.reset_cursor()
        f0 = dbg.current_frame()
        self.assertIsNotNone(f0)
        self.assertEqual(f0["lineno"], 1)

        f1 = dbg.step_over()
        self.assertIsNotNone(f1)
        self.assertEqual(f1["lineno"], 2)

        bp1 = dbg.continue_to_breakpoint()
        self.assertIsNotNone(bp1)
        self.assertEqual(bp1["lineno"], 3)
        self.assertEqual(bp1["event"], "breakpoint")

        bp2 = dbg.continue_to_breakpoint()
        self.assertIsNotNone(bp2)
        self.assertEqual(bp2["lineno"], 5)
        self.assertIn("sum= 30", bp2["stdout"])

        # Clear breakpoints & test infinite-loop timeout/max_steps guard (must return quickly)
        dbg.clear_breakpoints()
        self.assertEqual(dbg.get_breakpoints(), [])
        loop_res = dbg.run_debug("i = 0\nwhile True:\n    i += 1\n", timeout_sec=0.15, max_steps=50)
        self.assertTrue(loop_res["timed_out"] or loop_res["truncated"])
        self.assertLessEqual(loop_res["step_count"], 50)

    def test_reactive_widgets_registry_and_kernel_dependent_rerun(self):
        # 1. Standalone registry API
        reg = ReactiveWidgetRegistry()
        self.assertEqual(mw_slider("k", 1, 10, 4, step=1, registry=reg), 4)
        self.assertEqual(mw_dropdown("mode", ["fast", "accurate"], "fast", registry=reg), "fast")
        self.assertIs(mw_checkbox("normalize", False, registry=reg), False)

        reg.set_value("k", 9)
        reg.set_value("mode", "accurate")
        reg.set_value("normalize", True)
        self.assertEqual(mw_slider("k", 1, 10, 4, step=1, registry=reg), 9)
        self.assertEqual(mw_dropdown("mode", ["fast", "accurate"], "fast", registry=reg), "accurate")
        self.assertIs(mw_checkbox("normalize", False, registry=reg), True)

        # 2. Live PersistentPythonKernel dependent cell re-execution
        kernel = PersistentPythonKernel()
        try:
            r1 = kernel.execute_cell(
                "cell_widgets",
                (
                    "scale = mw_slider('scale', 1, 10, 2, step=1)\n"
                    "label = mw_dropdown('label', ['A', 'B'], 'A')\n"
                    "flag = mw_checkbox('flag', False)\n"
                    "out = f'{label}:{scale * 10}:{flag}'\n"
                    "print(out)\n"
                ),
            )
            self.assertTrue(r1["ok"], r1.get("error"))
            self.assertIn("A:20:False", r1["outputs"][0]["text"])
            self.assertIn("scale", kernel.get_widgets())
            self.assertIn("label", kernel.get_widgets())
            self.assertIn("flag", kernel.get_widgets())

            # Updating slider programmatically re-executes dependent cell automatically!
            reruns = kernel.update_widget_and_rerun("scale", 7)
            self.assertEqual(len(reruns), 1)
            self.assertEqual(reruns[0]["cell_id"], "cell_widgets")
            self.assertIn("A:70:False", reruns[0]["result"]["outputs"][0]["text"])

            reruns2 = kernel.update_widget_and_rerun("flag", True)
            self.assertIn("A:70:True", reruns2[0]["result"]["outputs"][0]["text"])
        finally:
            kernel.stop()

    def test_discover_local_environments_and_notebook_tab_ui(self):
        with tempfile.TemporaryDirectory(prefix="mw_wavek_envs_") as td:
            # Create mock local .venv, conda env, and Rscript executables
            venv_py = pathlib.Path(td) / ".venv" / "bin" / "python3"
            conda_py = pathlib.Path(td) / "envs" / "genomics" / "bin" / "python"
            r_bin = pathlib.Path(td) / "bin" / "Rscript"
            for exe, ver_out in (
                (venv_py, "Python 3.11.9"),
                (conda_py, "Python 3.12.2"),
                (r_bin, "R scripting front-end version 4.4.1"),
            ):
                exe.parent.mkdir(parents=True, exist_ok=True)
                exe.write_text(f"#!/bin/sh\necho '{ver_out}'\n", encoding="utf-8")
                exe.chmod(exe.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

            envs = discover_local_environments(search_roots=[td])
            self.assertGreaterEqual(len(envs), 4)
            for item in envs:
                self.assertEqual(set(item.keys()), {"name", "kind", "executable", "version"})
            kinds = {e["kind"] for e in envs}
            self.assertIn("python", kinds)
            self.assertIn("venv", kinds)
            self.assertIn("conda", kinds)
            self.assertIn("r", kinds)

            # Verify NotebookStudioTab wires debugger, reactive widgets & env picker cleanly
            ensure_qapplication()
            tab = NotebookStudioTab()
            try:
                tab.add_cell(
                    "code",
                    "python",
                    "mult = mw_slider('mult', 1, 20, 3, step=1)\nval = mult * 5\nprint(val)\n",
                )
                tab.toggle_breakpoint(2, cell_index=0)
                self.assertEqual(tab.get_breakpoints(0), [2])
                dbg_res = tab.debug_cell(0)
                self.assertTrue(dbg_res["ok"])
                self.assertIn(2, dbg_res["breakpoints_hit"])
                step_frame = tab.debug_step_over()
                self.assertIsNotNone(step_frame)
                self.assertGreaterEqual(tab.locals_inspector_table.rowCount(), 1)

                # Run cell to populate reactive widget bar, then update widget value
                run_res = tab.run_cell(0)
                self.assertTrue(run_res["ok"])
                self.assertIn("mult", tab._widget_controls)
                reruns = tab.set_widget_value("mult", 9)
                self.assertEqual(len(reruns), 1)
                self.assertIn("45", reruns[0]["result"]["outputs"][0]["text"])

                # Local environment picker refresh
                discovered = tab.refresh_local_environments(search_roots=[td])
                self.assertGreaterEqual(tab.env_picker_combo.count(), len(discovered))
            finally:
                tab.shutdown_kernels()
                cleanup_widget(tab)


class TestVisualNoCodeEtlPipelineAndRecipes(unittest.TestCase):
    """Tests all 10 Power-Query visual ETL transforms + Python/Pandas & SQL recipe generation."""

    def test_all_ten_etl_transforms_and_recipes(self):
        src = TabularDataset(
            name="samples",
            columns=["sample_id", "full_name", "tag", "score_str", "q1", "q2"],
            rows=[
                ["S01", "Alice,Smith", "gene=BRCA1;tier=1", "85.5", 10, 20],
                ["S01", "Alice,Smith", "gene=BRCA1;tier=1", "85.5", 10, 20],  # duplicate
                ["S02", "Bob,Jones", "gene=TP53;tier=2", "42.0", 5, 15],
                ["S03", "Cara,Lee", "gene=MLH1;tier=1", "91.0", 12, 18],
            ],
        )
        cohort_meta = TabularDataset(
            name="cohort_meta",
            columns=["sample_id", "site"],
            rows=[
                ["S01", "Johannesburg"],
                ["S03", "Cape Town"],
                ["S04", "Durban"],
            ],
        )

        # Chain 8 transforms + join on one pipeline
        pipe = (
            VisualETLPipeline("Clinical ETL")
            .set_source(src)
            .deduplicate(subset_columns=["sample_id"])
            .type_cast("score_str", "float")
            .filter_rows("score_str", ">=", 50.0)
            .split_column("full_name", delimiter=",", new_columns=["first_name", "last_name"])
            .merge_columns(["first_name", "last_name"], new_column="display_name", separator=" ")
            .regex_extract("tag", r"gene=([A-Z0-9]+)", new_column="gene")
            .compute_column("total_q", "round(q1 + q2 + [score_str] / 10, 2)")
            .join_tables(cohort_meta, left_key="sample_id", right_key="sample_id", join_type="left")
        )

        out = pipe.run()
        self.assertEqual(out.row_count, 2)
        self.assertIn("display_name", out.columns)
        self.assertIn("gene", out.columns)
        self.assertIn("total_q", out.columns)
        self.assertIn("site", out.columns)

        by_id = {
            r[out.columns.index("sample_id")]: {c: r[i] for i, c in enumerate(out.columns)}
            for r in out.rows
        }
        self.assertEqual(by_id["S01"]["display_name"], "Alice Smith")
        self.assertEqual(by_id["S01"]["gene"], "BRCA1")
        self.assertAlmostEqual(by_id["S01"]["total_q"], 38.55, places=2)
        self.assertEqual(by_id["S01"]["site"], "Johannesburg")
        self.assertEqual(by_id["S03"]["gene"], "MLH1")
        self.assertEqual(by_id["S03"]["site"], "Cape Town")

        # Verify export_python_recipe() is syntactically valid Python
        py_recipe = pipe.export_python_recipe()
        ast.parse(py_recipe)
        self.assertIn("def run_etl_pipeline", py_recipe)
        self.assertIn("drop_duplicates", py_recipe)
        self.assertIn("pd.merge", py_recipe)

        # Verify export_sql_recipe() emits clean CTE SQL
        sql_recipe = pipe.export_sql_recipe(table_name="clinical_samples")
        self.assertIn("WITH", sql_recipe)
        self.assertIn('"clinical_samples"', sql_recipe)
        self.assertIn("LEFT JOIN", sql_recipe)
        self.assertIn("REGEXP_EXTRACT", sql_recipe)

        # Test transforms #5 & #6: unpivot_melt -> pivot_wide round-trip
        wide_ds = TabularDataset(
            name="metrics_wide",
            columns=["sample", "recall", "precision"],
            rows=[
                ["S01", 0.92, 0.88],
                ["S02", 0.85, 0.91],
            ],
        )
        melt_pivot_pipe = (
            KnimePipeline("Melt & Pivot")
            .set_source(wide_ds)
            .unpivot_melt(id_vars=["sample"], value_vars=["recall", "precision"], var_name="metric", value_name="val")
            .pivot_wide(index_col="sample", columns_col="metric", values_col="val", aggfunc="first")
        )
        pivoted = melt_pivot_pipe.run()
        self.assertEqual(pivoted.columns, ["sample", "recall", "precision"])
        self.assertEqual(pivoted.row_count, 2)
        self.assertAlmostEqual(pivoted.rows[0][1], 0.92)
        self.assertAlmostEqual(pivoted.rows[1][2], 0.91)
        ast.parse(melt_pivot_pipe.export_python_recipe())
        self.assertIn("UNION ALL", melt_pivot_pipe.export_sql_recipe("metrics_wide"))

        # Test join_tables inner / right / outer semantics
        for jtype, exp_rows in (("inner", 2), ("left", 2), ("right", 3), ("outer", 3)):
            jpipe = KnimePipeline(f"Join_{jtype}").set_source(
                TabularDataset("L", ["id", "x"], [["1", 10], ["2", 20]])
            ).join_tables(
                TabularDataset("R", ["id", "y"], [["1", 100], ["2", 200], ["3", 300]]),
                left_key="id",
                join_type=jtype,
            )
            jres = jpipe.run()
            self.assertEqual(jres.row_count, exp_rows, f"Unexpected row count for {jtype} join")

    def test_compute_column_ast_security_blocks_unsafe_constructs(self):
        row = {"a": 4, "b": 2}
        self.assertEqual(safe_eval_row_expression("a * b + 1", row), 9)
        self.assertEqual(safe_eval_row_expression("'hi' if a > b else 'lo'", row), "hi")
        for bad_expr in (
            "9 ** 9 ** 9",
            "__import__('os').system('id')",
            "a.__class__",
            "open('/etc/passwd')",
        ):
            with self.assertRaises((ValueError, NameError, SyntaxError)):
                safe_eval_row_expression(bad_expr, row)


class TestCommercialOpsZeroGplSbomAndSuiteWiring(unittest.TestCase):
    """Tests sanitized diagnostics ZIP, OfflineLicenseVerifier, CycloneDX 1.5 SBOM, and SuiteTabsMixin."""

    def test_export_sanitized_diagnostics_zip_redacts_all_sensitive_tokens(self):
        # Construct realistic synthetic sensitive tokens (Luhn-valid SA ID, EGAF, /home/ywolberg, ghp_ token)
        from multi_writer.core.vault_privacy import PrivacyPreflightScanner

        raw_home = "/home/ywolberg/clinical_project/cohort.tsv"
        raw_egaf = "EGAF00009876543"
        raw_sa_id = "9001015009086"  # valid YYMMDD + Luhn check digit (sum=40)
        self.assertTrue(PrivacyPreflightScanner.is_valid_sa_id(raw_sa_id))
        raw_ghp = "ghp_AbCdEfGhIjKlMnOpQrStUvWxYz123456"
        raw_email = "researcher.private@wits.ac.za"

        with tempfile.TemporaryDirectory(prefix="mw_wavek_diag_") as td:
            out_zip = os.path.join(td, "support_diagnostics.zip")
            res = export_sanitized_diagnostics_zip(
                out_zip,
                log_lines=[
                    f"Loaded cohort from {raw_home}",
                    f"Sample {raw_egaf} patient ID {raw_sa_id}",
                    f"Auth header token={raw_ghp} contact {raw_email}",
                ],
                extra_info={
                    "project_path": raw_home,
                    "sample_accession": raw_egaf,
                    "national_id": raw_sa_id,
                    "token": raw_ghp,
                },
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["privacy_status"], "CLEAN")
            self.assertGreaterEqual(res["redactions_applied"], 8)
            self.assertTrue(os.path.isfile(out_zip))

            with zipfile.ZipFile(out_zip, "r") as zf:
                self.assertIsNone(zf.testzip())
                names = set(zf.namelist())
                self.assertIn("MANIFEST.json", names)
                manifest = json.loads(zf.read("MANIFEST.json").decode("utf-8"))
                self.assertEqual(manifest["privacy_status"], "CLEAN")

                # Verify EVERY member's SHA-256 matches MANIFEST.json and ZERO raw secrets leaked
                for rel_member, meta in manifest["files"].items():
                    self.assertIn(rel_member, names)
                    blob = zf.read(rel_member)
                    self.assertEqual(hashlib.sha256(blob).hexdigest(), meta["sha256"])
                    text = blob.decode("utf-8", errors="replace")
                    for forbidden in (raw_home, "/home/ywolberg", raw_egaf, raw_sa_id, raw_ghp, raw_email):
                        self.assertNotIn(
                            forbidden,
                            text,
                            f"Sensitive string {forbidden!r} leaked inside {rel_member}!",
                        )

    def test_offline_license_verifier_oss_default_and_signed_hmac_verification(self):
        # Default OSS_MODE = True ALWAYS unlocks with zero network/telemetry
        self.assertTrue(OfflineLicenseVerifier.OSS_MODE)
        oss_verifier = OfflineLicenseVerifier()
        oss_res = oss_verifier.verify_key("INVALID-OR-EMPTY")
        self.assertTrue(oss_res["licensed"])
        self.assertEqual(oss_res["edition"], "Open-Source MIT")
        self.assertTrue(oss_res["oss_mode"])

        # Commercial offline HMAC verification when oss_mode=False
        secret = b"mw-offline-test-signing-key-2027!"
        verifier = OfflineLicenseVerifier(secret=secret, oss_mode=False)

        key = OfflineLicenseVerifier.generate_key(
            holder="University of the Witwatersrand",
            tier="institution",
            expires_utc="2030-12-31T23:59:59Z",
            secret=secret,
            features=["slides", "notebooks", "etl"],
        )
        self.assertTrue(key.startswith("MW-PRO-"))

        ok_res = verifier.verify_key(
            key,
            now_utc=datetime.datetime(2026, 6, 1, tzinfo=datetime.timezone.utc),
        )
        self.assertTrue(ok_res["licensed"])
        self.assertEqual(ok_res["tier"], "institution")
        self.assertEqual(ok_res["holder"], "University of the Witwatersrand")
        self.assertEqual(ok_res["features"], ["slides", "notebooks", "etl"])

        # Expired check
        exp_res = verifier.verify_key(
            key,
            now_utc=datetime.datetime(2032, 1, 1, tzinfo=datetime.timezone.utc),
        )
        self.assertFalse(exp_res["licensed"])
        self.assertIn("expired", exp_res["reason"].lower())

        # Tampered signature & payload rejection
        tampered_sig = key[:-1] + ("0" if key[-1] != "0" else "1")
        self.assertFalse(verifier.verify_key(tampered_sig)["licensed"])
        prefix, rest = key.split(".", 1)
        tampered_payload = prefix[:-1] + ("A" if prefix[-1] != "A" else "B") + "." + rest
        self.assertFalse(verifier.verify_key(tampered_payload)["licensed"])
        self.assertFalse(OfflineLicenseVerifier(secret=b"wrong-secret-key!", oss_mode=False).verify_key(key)["licensed"])

    def test_zero_gpl_sbom_script_cli_pass_and_violation_detection(self):
        script_path = REPO_ROOT / "scripts" / "audit_zero_gpl_sbom.py"
        self.assertTrue(script_path.is_file())

        with tempfile.TemporaryDirectory(prefix="mw_wavek_sbom_") as td:
            out_sbom = os.path.join(td, "sbom.cdx.json")
            proc = subprocess.run(
                [sys.executable, str(script_path), "--check", "--out", out_sbom],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"SBOM check failed:\n{proc.stdout}\n{proc.stderr}")
            self.assertTrue(os.path.isfile(out_sbom))

            sbom = json.loads(pathlib.Path(out_sbom).read_text(encoding="utf-8"))
            self.assertEqual(sbom.get("bomFormat"), "CycloneDX")
            self.assertEqual(sbom.get("specVersion"), "1.5")
            self.assertGreater(len(sbom.get("components") or []), 5)
            self.assertIn("metadata", sbom)
            self.assertIn("dependencies", sbom)

            # Negative test: introduce PyQt6 into a synthetic repo -> MUST exit non-zero!
            bad_repo = pathlib.Path(td) / "bad_repo"
            (bad_repo / "multi_writer").mkdir(parents=True)
            (bad_repo / "requirements.txt").write_text("PyQt6>=6.6.0\n", encoding="utf-8")
            (bad_repo / "multi_writer" / "bad_mod.py").write_text("import fitz\n", encoding="utf-8")

            bad_proc = subprocess.run(
                [sys.executable, str(script_path), "--check", "--repo-root", str(bad_repo)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(bad_proc.returncode, 0, "SBOM check MUST fail when PyQt6/PyMuPDF is introduced")
            self.assertIn("PyQt6", bad_proc.stderr)

    def test_suite_tabs_mixin_waveK_lazy_actions_and_live_language_retranslation(self):
        ensure_qapplication()
        from multi_writer.ui.main_window import MultiWriterApp

        with tempfile.TemporaryDirectory(prefix="mw_wavek_shell_") as td:
            win = MultiWriterApp(project_path=td)
            try:
                # 1. Command Palette contains all Wave K entries
                entries = win.build_command_palette_entries()
                by_id = {e["id"]: e for e in entries}
                for cid in (
                    "insert:smart_diagram",
                    "tool:offline_grammar",
                    "tool:offline_dictation",
                    "tool:tex_cache_manager",
                    "tool:support_diagnostics",
                ):
                    self.assertIn(cid, by_id, f"Missing Wave K Command Palette ID: {cid}")

                # 2. Smart Diagram dialog (non-blocking headless check)
                dlg = win.open_smart_diagram_dialog(exec_dialog=False, diagram_type="pyramid")
                self.assertIsNotNone(dlg)
                svg = dlg.render_current_svg()
                ET.fromstring(svg.encode("utf-8"))
                cleanup_widget(dlg)

                # 3. Export support diagnostics via SuiteTabsMixin
                diag_zip = os.path.join(td, "diag.zip")
                d_res = win.export_support_diagnostics(
                    output_zip_path=diag_zip,
                    log_lines=["User path /home/alice/file.md"],
                    show_dialog=False,
                )
                self.assertTrue(d_res["ok"])
                self.assertTrue(os.path.isfile(diag_zip))

                # 4. Lazy sibling Wave K hooks execute cleanly without crashing
                gram_res = win.run_offline_grammar_check(text="An university is here.", show_dialog=False)
                self.assertIsInstance(gram_res, dict)
                dict_res = win.open_offline_dictation(show_dialog=False)
                self.assertIsInstance(dict_res, dict)
                tex_res = win.open_tex_cache_manager(show_dialog=False)
                self.assertIsInstance(tex_res, dict)

                # 5. Live language switching: es -> ar (RTL) -> en (lossless restore)
                def _menu_titles():
                    mb = win.menuBar()
                    menus = (
                        list(mb._menus)
                        if hasattr(mb, "_menus")
                        else [a.menu() for a in mb.actions() if hasattr(a, "menu") and a.menu() is not None]
                    )
                    return [m.title().replace("&", "").strip() for m in menus]

                def _tab_titles():
                    return [str(win.tabs.tabText(i)) for i in range(win.tabs.count())]

                orig_menus = _menu_titles()
                orig_tabs = _tab_titles()

                self.assertEqual(win.switch_ui_language("es", persist=False), "es")
                es_menus = _menu_titles()
                es_tabs = _tab_titles()
                self.assertNotEqual(es_menus, orig_menus, "Spanish switch must retranslate menus live")
                self.assertNotEqual(es_tabs, orig_tabs, "Spanish switch must retranslate tabs live")

                self.assertEqual(win.switch_ui_language("ar", persist=False), "ar")
                self.assertEqual(getattr(win, "_mw_layout_direction", None), "rtl")
                ar_menus = _menu_titles()
                ar_tabs = _tab_titles()
                self.assertNotEqual(ar_menus, orig_menus, "Arabic switch must retranslate menus live")
                self.assertNotEqual(ar_tabs, orig_tabs, "Arabic switch must retranslate tabs live")

                self.assertEqual(win.switch_ui_language("en", persist=False), "en")
                self.assertEqual(getattr(win, "_mw_layout_direction", None), "ltr")
                self.assertEqual(_menu_titles(), orig_menus, "English restore must restore all menu titles exactly")
                self.assertEqual(_tab_titles(), orig_tabs, "English restore must restore all tab titles exactly")
            finally:
                cleanup_mainwindow(win)

    def test_ast_hygiene_zero_silent_except_pass_and_zero_pyqt6_across_all_owned_files(self):
        owned = (
            "multi_writer/export/pptx_export.py",
            "multi_writer/ui/slide_studio_tab.py",
            "multi_writer/data_studio/smart_diagrams.py",
            "multi_writer/data_studio/notebook_kernel.py",
            "multi_writer/data_studio/notebook_tab.py",
            "multi_writer/data_studio/knime_pipeline.py",
            "multi_writer/core/commercial_ops.py",
            "scripts/audit_zero_gpl_sbom.py",
            "multi_writer/ui/suite_tabs_mixin.py",
            "tests/test_waveK_slides_dbg_etl_ops.py",
        )
        silent_excepts = []
        pyqt_imports = []
        eval_exec_calls = []

        for rel in owned:
            p = REPO_ROOT / rel
            self.assertTrue(p.is_file(), f"Missing owned file: {rel}")
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    body = node.body
                    if len(body) == 1 and isinstance(body[0], ast.Pass):
                        silent_excepts.append(f"{rel}:{node.lineno}")
                if isinstance(node, ast.Import):
                    for a in node.names:
                        if a.name.startswith(("PyQt6", "PyQt5")):
                            pyqt_imports.append(f"{rel}:{node.lineno}:{a.name}")
                if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith(("PyQt6", "PyQt5")):
                    pyqt_imports.append(f"{rel}:{node.lineno}:{node.module}")
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("eval", "exec"):
                    eval_exec_calls.append(f"{rel}:{node.lineno}:{node.func.id}")

        self.assertEqual(silent_excepts, [], f"Silent except...pass handlers found: {silent_excepts}")
        self.assertEqual(pyqt_imports, [], f"Forbidden PyQt imports found: {pyqt_imports}")
        self.assertEqual(eval_exec_calls, [], f"Forbidden eval/exec calls found: {eval_exec_calls}")


if __name__ == "__main__":
    unittest.main()
