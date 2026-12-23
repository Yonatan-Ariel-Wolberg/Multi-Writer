"""
Wave M Tests — Rich Multi-Tier Booktabs TableExporter, Engine Consolidation,
Permissive Packaging, Notices, CI & Local Verification Runner.

Covers:
  1. `TableFormatSpec` & `TableExporter` multi-tier `header_groups`, `panels` /
     `export_multi_panel_table`, `bold_best_cols` (max/min + ties + NaN/text),
     `bold_cells`, `highlight_rows`, and `table_notes` across LaTeX (including
     optional `pdflatex -no-shell-escape` compile check), HTML5, Markdown,
     native ISO/IEC 29500 `.docx` (`gridSpan`, `#EDF2F7`, `#E8F5E9`, `w:tblHeader`,
     `w:cantSplit`, `TableNote`, `audit_openxml_compliance`), and native `.xlsx`
     (delegating to `XlsxExporter` with `<mergeCells>` & fills).
  2. `WritingQualityEngine` unified single-pass proofreading facade across
     `academic_gb`, `academic_us`, and `creative` profiles plus custom
     `terminology_terms`.
  3. `HighPerformanceTextIndexer` honest pure-Python BM25 inverted index with
     ZERO fake Rust FFI stubs (`_detect_rust_accelerator` removed).
  4. `SlideDeckExporter.parse_slides()` <-> `PptxExporter.markdown_to_slides()`
     unified slide-break & speaker-notes parity plus safe fallback.
  5. `pyproject.toml`, `THIRD_PARTY_NOTICES.md`, `.github/workflows/ci.yml`
     (`yaml.safe_load` + Wave M registrations + Actions cost gate),
     executable `scripts/run_local_ci.sh` (`bash -n`), and AST check verifying
     0 silent `except ...: pass`, 0 direct `PyQt`, and 0 `eval`/`exec`.
"""

from __future__ import annotations

import ast
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from unittest import mock

try:
    import yaml
except ImportError:
    yaml = None

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from docx import Document

from multi_writer.analysis.writing_quality import WritingQualityEngine, audit_document
from multi_writer.core.rust_accelerator import HighPerformanceTextIndexer
from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.data_studio.table_exporter import TableExporter, TableFormatSpec
from multi_writer.data_studio.xlsx_export import XlsxExporter
from multi_writer.export.pptx_export import PptxExporter
from multi_writer.export.quarto_slides import SlideDeckExporter
from multiwriter.auditor.openxml_compliance import audit_openxml_compliance

W_URI = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_URI}}}"
SS_URI = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
SS = f"{{{SS_URI}}}"


def _sample_benchmark_panels():
    panel_a = TabularDataset(
        name="PanelA",
        columns=["Model", "Recall", "Precision", "F1", "Runtime_s"],
        rows=[
            ["ExomeDepth", 0.812, 0.720, 0.763, 42.5],
            ["GATK-gCNV", 0.918, 0.841, 0.878, 128.0],
            ["CatBoost Ensemble", 0.954, 0.892, 0.922, 18.4],
        ],
    )
    panel_b = TabularDataset(
        name="PanelB",
        columns=["Model", "Recall", "Precision", "F1", "Runtime_s"],
        rows=[
            ["Baseline Tie A", 0.954, "NaN", 0.810, 18.4],
            ["Legacy Caller", "N/A", 0.650, 0.701, 95.2],
        ],
    )
    return [
        ("Panel A: Autosomal Benchmarks (P = 5,927)", panel_a),
        ("Panel B: Cross-Cohort Generalisation", panel_b),
    ]


class TestRichMultiTierTableExporter(unittest.TestCase):
    """Tests TableFormatSpec and multi-panel rich rendering across all export targets."""

    def test_backwards_compatibility_basic_exports(self):
        ds = TabularDataset(
            name="Simple",
            columns=["Method", "Score"],
            rows=[["A_1 & B%", 0.91], ["C\\D", 0.85]],
        )
        self.assertEqual(TableExporter.escape_latex(r"a\b & 50% {x}_1"), r"a\textbackslash{}b \& 50\% \{x\}\_1")
        md = TableExporter.to_markdown(ds)
        self.assertIn("| Method | Score |", md)
        self.assertIn("---:", md)

        tex = TableExporter.to_latex(ds, caption="Cap", label="tab:cap")
        tex_bt = TableExporter.to_latex_booktabs(ds, caption="Cap", label="tab:cap")
        self.assertEqual(tex, tex_bt)
        self.assertIn(r"\toprule", tex)
        self.assertIn(r"\bottomrule", tex)
        self.assertNotIn(r"\begin{threeparttable}", tex)

        csv_out = TableExporter.to_csv(ds)
        self.assertIn("Method,Score", csv_out)
        tsv_out = TableExporter.to_tsv(ds)
        self.assertIn("Method\tScore", tsv_out)

    def test_rich_latex_multipanel_superheaders_bold_ties_highlight_and_threeparttable(self):
        panels = _sample_benchmark_panels()
        spec = TableFormatSpec(
            header_groups=[("Accuracy Metrics", 2, 4), ("Cost", 5, 5)],
            bold_best_cols={"Recall": "max", "Precision": "max", "Runtime_s": "min"},
            bold_cells={(2, 0)},
            highlight_rows=[2],
            table_notes=[
                "Best values per column are highlighted in bold (ties both bolded; NaN/N/A skipped).",
                "Row shading denotes the primary CatBoost ensemble configuration.",
            ],
        )

        tex = TableExporter.export_multi_panel_table(
            panels,
            fmt="latex",
            spec=spec,
            caption="Multi-Panel Benchmark Summary",
            label="tab:waveM_bench",
        )

        # Required booktabs / threeparttable / rowcolor / super-header / panel constructs
        self.assertIn(r"\usepackage{threeparttable}", tex)
        self.assertIn(r"\begin{threeparttable}", tex)
        self.assertIn(r"\begin{tablenotes}", tex)
        self.assertIn(r"\footnotesize", tex)
        self.assertIn(r"\item Best values per column", tex)
        self.assertIn(r"\end{tablenotes}", tex)
        self.assertIn(r"\end{threeparttable}", tex)
        self.assertIn(r"\multicolumn{3}{c}{\textbf{Accuracy Metrics}}", tex)
        self.assertIn(r"\cmidrule(lr){2-4}", tex)
        self.assertIn(r"\multicolumn{5}{l}{\textbf{Panel A: Autosomal Benchmarks (P = 5,927)}}", tex)
        self.assertIn(r"\multicolumn{5}{l}{\textbf{Panel B: Cross-Cohort Generalisation}}", tex)
        self.assertIn(r"\rowcolor{rowhl} \textbf{CatBoost Ensemble}", tex)

        # Tie support for Recall=0.954 (2 rows) and Runtime_s=18.4 (2 rows)
        self.assertEqual(tex.count(r"\textbf{0.954}"), 2)
        self.assertEqual(tex.count(r"\textbf{18.4}"), 2)
        # NaN / N/A skipped -> Precision max is 0.892 (1 row)
        self.assertEqual(tex.count(r"\textbf{0.892}"), 1)
        self.assertNotIn(r"\textbf{NaN}", tex)
        self.assertNotIn(r"\textbf{N/A}", tex)

        # Live pdflatex compilation check when pdflatex + booktabs + xcolor are available
        pdflatex_bin = shutil.which("pdflatex")
        kpse_bin = shutil.which("kpsewhich")
        has_booktabs = (
            bool(kpse_bin)
            and subprocess.run([kpse_bin, "booktabs.sty"], capture_output=True, check=False).returncode == 0
            and subprocess.run([kpse_bin, "xcolor.sty"], capture_output=True, check=False).returncode == 0
            and subprocess.run([kpse_bin, "colortbl.sty"], capture_output=True, check=False).returncode == 0
        )
        if pdflatex_bin and has_booktabs:
            has_tpt = (
                subprocess.run([kpse_bin, "threeparttable.sty"], capture_output=True, check=False).returncode == 0
            )
            tpt_preamble = (
                "\\usepackage{threeparttable}\n"
                if has_tpt
                else (
                    "\\newenvironment{threeparttable}{}{}\n"
                    "\\newenvironment{tablenotes}{\\begin{itemize}}{\\end{itemize}}\n"
                )
            )
            with tempfile.TemporaryDirectory(prefix="mw_waveM_tex_") as tmp_dir:
                tex_doc = (
                    "\\documentclass{article}\n"
                    "\\usepackage{booktabs}\n"
                    f"{tpt_preamble}"
                    "\\usepackage[table]{xcolor}\n"
                    "\\definecolor{rowhl}{HTML}{E8F5E9}\n"
                    "\\begin{document}\n"
                    f"{tex}\n"
                    "\\end{document}\n"
                )
                tex_file = os.path.join(tmp_dir, "table_probe.tex")
                with open(tex_file, "w", encoding="utf-8") as fh:
                    fh.write(tex_doc)
                proc = subprocess.run(
                    [pdflatex_bin, "-no-shell-escape", "-interaction=nonstopmode", "table_probe.tex"],
                    cwd=tmp_dir,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"pdflatex failed (rc={proc.returncode}):\n{proc.stdout[-1500:]}\n{proc.stderr}",
                )
                pdf_file = os.path.join(tmp_dir, "table_probe.pdf")
                self.assertTrue(os.path.isfile(pdf_file) and os.path.getsize(pdf_file) > 1000)

    def test_rich_html_and_markdown_exports(self):
        panels = _sample_benchmark_panels()
        spec = TableFormatSpec(
            header_groups=[("Accuracy Metrics", 2, 4)],
            bold_best_cols={"Recall": "max", "Runtime_s": "min"},
            highlight_rows=[2],
            table_notes=["Footnote A: simulated benchmark values."],
        )

        html_out = TableExporter.export_multi_panel_table(
            panels, fmt="html", spec=spec, caption="HTML Benchmark", standalone=True
        )
        self.assertIn("<!DOCTYPE html>", html_out)
        self.assertIn('colspan="3"', html_out)
        self.assertIn("Accuracy Metrics", html_out)
        self.assertIn("#EDF2F7", html_out)
        self.assertIn("#003366", html_out)
        self.assertIn("#E8F5E9", html_out)
        self.assertIn("<strong>0.954</strong>", html_out)
        self.assertIn("<strong>18.4</strong>", html_out)
        self.assertIn("<footer", html_out)
        self.assertIn("Footnote A: simulated benchmark values.", html_out)

        md_out = TableExporter.export_multi_panel_table(panels, fmt="markdown", spec=spec)
        self.assertIn("Accuracy Metrics", md_out)
        self.assertIn("**Panel A: Autosomal Benchmarks (P = 5,927)**", md_out)
        self.assertIn("**Panel B: Cross-Cohort Generalisation**", md_out)
        self.assertIn("**0.954**", md_out)
        self.assertIn("*Footnote A: simulated benchmark values.*", md_out)

    def test_rich_docx_export_ooxml_structure_and_compliance(self):
        panels = _sample_benchmark_panels()
        spec = TableFormatSpec(
            header_groups=[("Accuracy Metrics", 2, 4)],
            bold_best_cols={"Recall": "max", "Runtime_s": "min"},
            highlight_rows=[2],
            table_notes=["Note 1: Bold indicates optimal value per column."],
        )

        with tempfile.TemporaryDirectory(prefix="mw_waveM_docx_") as tmp_dir:
            out_docx = os.path.join(tmp_dir, "rich_table.docx")
            saved = TableExporter.export_multi_panel_table(
                panels,
                fmt="docx",
                output_path=out_docx,
                spec=spec,
                caption="Table 1: Multi-Panel Benchmark",
            )
            self.assertEqual(saved, out_docx)
            self.assertTrue(os.path.isfile(out_docx))

            # Full ISO/IEC 29500 OpenXML compliance gate
            ox = audit_openxml_compliance(out_docx)
            self.assertTrue(ox["passed"], f"OpenXML compliance failed: {ox['findings']}")
            self.assertEqual(ox["data_tables"], 1)

            with zipfile.ZipFile(out_docx, "r") as zf:
                self.assertIsNone(zf.testzip())
                doc_xml = zf.read("word/document.xml").decode("utf-8")

            root = ET.fromstring(doc_xml)
            tbl = root.find(f".//{W}tbl")
            self.assertIsNotNone(tbl)

            # DXA tblW + fixed layout + tblGrid reconciliation
            tblPr = tbl.find(f"{W}tblPr")
            tw = tblPr.find(f"{W}tblW")
            self.assertEqual(tw.get(f"{W}type"), "dxa")
            tw_val = int(tw.get(f"{W}w", "0"))
            self.assertGreater(tw_val, 4000)
            self.assertEqual(tblPr.find(f"{W}tblLayout").get(f"{W}type"), "fixed")
            gcols = tbl.findall(f"./{W}tblGrid/{W}gridCol")
            self.assertEqual(len(gcols), 5)
            self.assertEqual(sum(int(gc.get(f"{W}w", "0")) for gc in gcols), tw_val)

            # Repeating header rows (<w:tblHeader/>) and anti-split (<w:cantSplit/>) on every row
            trs = tbl.findall(f"./{W}tr")
            self.assertEqual(len(trs), 9)  # super_header + header + Panel A + 3 rows + Panel B + 2 rows
            for tr in trs:
                self.assertIsNotNone(tr.find(f"./{W}trPr/{W}cantSplit"))
            self.assertIsNotNone(trs[0].find(f"./{W}trPr/{W}tblHeader"))
            self.assertIsNotNone(trs[1].find(f"./{W}trPr/{W}tblHeader"))

            # <w:gridSpan> for Accuracy Metrics (span=3) and Panel banners (span=5)
            grid_spans = [el.get(f"{W}val") for el in tbl.findall(f".//{W}gridSpan")]
            self.assertIn("3", grid_spans)
            self.assertIn("5", grid_spans)

            # Shading fills: #003366 headers, #EDF2F7 panels, #E8F5E9 highlight row
            fills = {el.get(f"{W}fill") for el in tbl.findall(f".//{W}shd")}
            self.assertIn("003366", fills)
            self.assertIn("EDF2F7", fills)
            self.assertIn("E8F5E9", fills)

            # Italic TableNote paragraph rendered below table
            note_styles = [
                p.find(f"./{W}pPr/{W}pStyle").get(f"{W}val")
                for p in root.findall(f".//{W}body/{W}p")
                if p.find(f"./{W}pPr/{W}pStyle") is not None
            ]
            self.assertIn("TableNote", note_styles)
            self.assertIn("Note 1: Bold indicates optimal value per column.", doc_xml)

            # Also verify bytes return mode & embedding into an existing python-docx Document
            combined_ds, panel_entries = TableExporter.build_multi_panel_dataset(panels)
            spec_with_panels = TableFormatSpec(
                header_groups=spec.header_groups,
                panels=panel_entries,
                bold_best_cols=spec.bold_best_cols,
                highlight_rows=spec.highlight_rows,
                table_notes=spec.table_notes,
            )
            raw_bytes = TableExporter.to_docx_table(combined_ds, output_path=None, spec=spec_with_panels)
            self.assertIsInstance(raw_bytes, bytes)
            self.assertTrue(raw_bytes.startswith(b"PK"))

            existing_doc = Document()
            existing_doc.add_heading("Results Chapter", level=1)
            TableExporter.to_docx_table(combined_ds, doc=existing_doc, spec=spec_with_panels)
            self.assertEqual(len(existing_doc.tables), 1)

    def test_rich_xlsx_export_delegates_to_xlsx_exporter_with_merges_and_fills(self):
        panels = _sample_benchmark_panels()
        spec = TableFormatSpec(
            header_groups=[("Accuracy Metrics", 2, 4)],
            bold_best_cols={"Recall": "max", "Runtime_s": "min"},
            highlight_rows=[2],
            table_notes=["Excel footnote line."],
        )

        with tempfile.TemporaryDirectory(prefix="mw_waveM_xlsx_") as tmp_dir:
            out_xlsx = os.path.join(tmp_dir, "rich_table.xlsx")
            with mock.patch.object(
                XlsxExporter, "export_sheets_to_xlsx", wraps=XlsxExporter.export_sheets_to_xlsx
            ) as spy_xlsx:
                saved = TableExporter.export_multi_panel_table(
                    panels,
                    fmt="xlsx",
                    output_path=out_xlsx,
                    spec=spec,
                    sheet_name="Benchmarks",
                )
                self.assertEqual(spy_xlsx.call_count, 1)

            self.assertEqual(saved, out_xlsx)
            self.assertTrue(os.path.isfile(out_xlsx))

            with zipfile.ZipFile(out_xlsx, "r") as zf:
                self.assertIsNone(zf.testzip())
                styles_xml = zf.read("xl/styles.xml").decode("utf-8")
                sheet_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")

            # Publication fills present in styles.xml
            self.assertIn("FF003366", styles_xml)
            self.assertIn("FFEDF2F7", styles_xml)
            self.assertIn("FFE8F5E9", styles_xml)

            # <mergeCells> present for header_groups (B1:D1), Panel A (A3:E3), Panel B (A7:E7), Note (A10:E10)
            ws_root = ET.fromstring(sheet_xml)
            merges = [el.get("ref") for el in ws_root.findall(f".//{SS}mergeCell")]
            self.assertIn("B1:D1", merges)
            self.assertIn("A3:E3", merges)
            self.assertIn("A7:E7", merges)
            self.assertIn("A10:E10", merges)

            # Verify XlsxExporter.import_xlsx_sheets round-trips cleanly without error
            reimported = XlsxExporter.import_xlsx_sheets(out_xlsx)
            self.assertIn("Benchmarks", reimported)
            flat_text = " ".join(str(cell) for row in reimported["Benchmarks"]["rows"] for cell in row)
            self.assertIn("Panel A: Autosomal Benchmarks", flat_text)
            self.assertIn("Excel footnote line.", flat_text)


class TestWritingQualityEngineConsolidation(unittest.TestCase):
    """Tests unified WritingQualityEngine orchestrating all 5 editorial analyzers."""

    def test_academic_gb_vs_academic_us_and_terminology_enforcement(self):
        sample = (
            "We analyze the color of the WES sample in order to confirm the the results.\n"
            "The cohort was evaluated by scientists using a teh mispelled token.\n"
            "Further QZXV metrics showed QZXV stability across batches.\n"
        )

        # Works directly on class AND via instance
        rep_gb = WritingQualityEngine.audit_document(
            sample,
            style_profile="academic_gb",
            terminology_terms={"WES": "ES", "QZXV": "QZXV"},
        )
        rep_us = WritingQualityEngine().audit_document(
            "We analyse the colour of the cohort cleanly.",
            style_profile="academic_us",
        )

        required_keys = {
            "score",
            "grade",
            "issues",
            "readability",
            "grammar_hits",
            "spelling_hits",
            "terminology_hits",
            "passive_ratio",
            "entities",
            "summary",
        }
        self.assertTrue(required_keys.issubset(rep_gb.keys()))
        self.assertGreaterEqual(rep_gb["score"], 0.0)
        self.assertLessEqual(rep_gb["score"], 100.0)
        self.assertIn(rep_gb["grade"], {"A", "B", "C", "D", "F"})
        self.assertGreater(rep_gb["passive_ratio"], 0.0)

        # Grammar, spelling, and terminology hits all populated in ONE unified report
        self.assertGreater(len(rep_gb["grammar_hits"]), 0)
        self.assertGreater(len(rep_gb["spelling_hits"]), 0)
        self.assertGreater(len(rep_gb["terminology_hits"]), 0)
        # WES -> ES preferred-term rule fired
        self.assertTrue(
            any("ES" in h["message"] and "WES" in h["message"] for h in rep_gb["terminology_hits"])
        )
        # GB lock caught US spelling 'analyze' / 'color'
        self.assertTrue(
            any("en-GB" in h["message"] for h in rep_gb["terminology_hits"] + rep_gb["issues"])
        )
        # US lock caught UK spelling 'analyse' / 'colour'
        self.assertTrue(
            any("en-US" in h["message"] for h in rep_us["terminology_hits"] + rep_us["issues"])
        )

    def test_creative_profile_entity_extraction_and_empty_document_handling(self):
        creative_prose = (
            "Elena Vance hurried through Neo City towards The Archive Tower "
            "before Cyberdyne Corp sealed the outer gate."
        )
        rep = audit_document(creative_prose, style_profile="creative")
        self.assertEqual(rep["style_profile"], "creative")
        entities = rep["entities"]
        self.assertTrue(
            bool(entities["characters"]) or bool(entities["locations"]) or bool(entities["organizations"])
        )
        self.assertIn("Score", rep["summary"])

        empty_rep = WritingQualityEngine.audit_document("", style_profile="academic_gb")
        self.assertEqual(empty_rep["score"], 100.0)
        self.assertEqual(empty_rep["grade"], "A")
        self.assertEqual(empty_rep["issues"], [])
        self.assertEqual(empty_rep["passive_ratio"], 0.0)


class TestPurePythonBM25IndexerConsolidation(unittest.TestCase):
    """Tests honest pure-Python HighPerformanceTextIndexer with zero fake Rust FFI stubs."""

    def test_zero_fake_rust_ffi_stub_and_bm25_search_accuracy(self):
        src = (REPO_ROOT / "multi_writer" / "core" / "rust_accelerator.py").read_text(encoding="utf-8")
        self.assertNotIn("_detect_rust_accelerator", src)
        self.assertNotIn("multi_writer_core_rs", src)
        self.assertFalse(hasattr(HighPerformanceTextIndexer, "_detect_rust_accelerator"))

        idx = HighPerformanceTextIndexer()
        self.assertFalse(idx.use_rust)
        self.assertEqual(idx.backend, "pure_python")

        idx.index_documents(
            {
                "ch1": "Exome sequencing copy number variation detection using read depth models.",
                "ch2": "CatBoost gradient boosting improves precision and calibration on rare deletions.",
                "ch3": "Creative dialogue pacing across narrative chapters.",
            }
        )
        hits = idx.search("CatBoost calibration deletions")
        self.assertEqual(hits[0][0], "ch2")
        self.assertGreater(hits[0][1], 0.0)

        # Re-indexing evicts stale tokens and updates stats cleanly
        idx.index_document("ch2", "Purely creative narrative arc.")
        self.assertEqual(idx.search("CatBoost"), [])
        idx.remove_document("ch3")
        stats = idx.get_stats()
        self.assertEqual(stats["backend"], "pure_python")
        self.assertEqual(stats["total_docs"], 2)

        idx.clear()
        self.assertEqual(idx.search("exome"), [])
        self.assertEqual(idx.get_stats()["total_docs"], 0)


class TestQuartoSlidesUnifiedParserParity(unittest.TestCase):
    """Tests SlideDeckExporter.parse_slides() parity with PptxExporter.markdown_to_slides()."""

    def test_slide_breaks_and_notes_parity_between_quarto_and_pptx(self):
        md_rules = (
            "## Background\n"
            "- High false positives in single callers\n"
            "- Multi-caller consensus improves recall\n\n"
            "Note: Mention DDD-UK benchmark.\n\n"
            "---\n\n"
            "## Code Example\n"
            "```python\n"
            "# --- not a slide break\n"
            "## not a heading\n"
            "print('ok')\n"
            "```\n\n"
            "<!-- notes: Walk through Python snippet slowly. -->\n\n"
            "---\n\n"
            "## Summary\n"
            "| Metric | Value |\n"
            "| --- | --- |\n"
            "| F1 | 0.94 |\n"
        )

        pptx_slides = PptxExporter.markdown_to_slides(md_rules)
        _, quarto_slides = SlideDeckExporter.parse_slides(md_rules)

        self.assertEqual(len(quarto_slides), len(pptx_slides))
        self.assertEqual([s.title for s in quarto_slides], [s.title for s in pptx_slides])
        self.assertEqual([s.notes for s in quarto_slides], [s.speaker_notes for s in pptx_slides])

        # Verify Beamer & Reveal both preserve the table and code fence from unified parse
        beamer_tex = SlideDeckExporter.export_beamer(md_rules, include_notes=True)
        self.assertIn(r"\begin{frame}[fragile]{Code Example}", beamer_tex)
        self.assertIn(r"\note{Mention DDD-UK benchmark.}", beamer_tex)
        self.assertIn(r"\begin{tabular}", beamer_tex)

        reveal_html = SlideDeckExporter.export_reveal_html(md_rules, theme="dark")
        self.assertIn("Walk through Python snippet slowly.", reveal_html)
        self.assertIn('<table class="slide-table">', reveal_html)

    def test_quarto_notes_div_latex_section_and_safe_fallback(self):
        mixed = (
            "## Intro\n"
            "Point 1\n\n"
            "::: {.notes}\n"
            "Quarto native note.\n"
            ":::\n\n"
            "---\n\n"
            "\\section{Clinical Impact}\n"
            "- Diagnosed rare pathogenic deletions\n"
        )
        _, slides = SlideDeckExporter.parse_slides(mixed)
        self.assertEqual([s.title for s in slides], ["Intro", "Clinical Impact"])
        self.assertEqual(slides[0].notes, "Quarto native note.")

        # Verify safe fallback if pptx_export import fails
        with mock.patch.dict(sys.modules, {"multi_writer.export.pptx_export": None}):
            _, fb_slides = SlideDeckExporter.parse_slides(mixed)
        self.assertEqual([s.title for s in fb_slides], ["Intro", "Clinical Impact"])
        self.assertEqual(fb_slides[0].notes, "Quarto native note.")


class TestPackagingNoticesCIAndAstHygiene(unittest.TestCase):
    """Verifies pyproject.toml, THIRD_PARTY_NOTICES.md, ci.yml, run_local_ci.sh, and AST hygiene."""

    def test_pyproject_permissive_scientific_extras(self):
        txt = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        for pkg in ('"matplotlib>=3.9.0"', '"seaborn>=0.13.0"', '"pandas>=2.1.0"'):
            # Must appear in BOTH analytics and full optional-dependencies
            self.assertGreaterEqual(txt.count(pkg), 2, f"{pkg} must appear in both analytics and full extras")

    def test_third_party_notices_scientific_stack(self):
        notices = (REPO_ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        for tok in ("Matplotlib", "PSF-based", "Seaborn", "NumPy", "SciPy", "Pandas", "BSD-3-Clause"):
            self.assertIn(tok, notices, f"THIRD_PARTY_NOTICES.md missing attribution token: {tok}")

    def test_ci_yaml_valid_and_waveM_registered_with_cost_guard(self):
        ci_text = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        if yaml is not None:
            parsed = yaml.safe_load(ci_text)
            self.assertIsInstance(parsed, dict)
            triggers = parsed.get("on", parsed.get(True, {}))
            self.assertIn("v*", triggers["push"]["tags"])
            unit_job = parsed["jobs"]["unit-and-parity-matrix"]
            self.assertEqual(
                unit_job.get("if"),
                "matrix.os == 'ubuntu-latest' || github.event_name == 'workflow_dispatch' || startsWith(github.ref, 'refs/tags/v')",
            )
            self.assertEqual(
                set(unit_job["strategy"]["matrix"]["os"]),
                {"ubuntu-latest", "windows-latest", "macos-latest"},
            )

        for required_tok in (
            "matplotlib numpy scipy pandas",
            "tests/test_hotfix_docx_visual_fidelity.py",
            "tests/test_waveM_publication_plotter.py",
            "tests/test_waveM_rich_tables_and_consolidation.py",
        ):
            self.assertIn(required_tok, ci_text, f"ci.yml missing required token: {required_tok}")

    def test_local_ci_script_executable_and_valid_bash(self):
        script = REPO_ROOT / "scripts" / "run_local_ci.sh"
        self.assertTrue(script.is_file(), "scripts/run_local_ci.sh missing")
        if os.name == "posix":
            self.assertTrue(os.access(script, os.X_OK), "scripts/run_local_ci.sh must be executable (+x)")
            proc = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, f"bash -n failed on run_local_ci.sh: {proc.stderr}")

        body = script.read_text(encoding="utf-8")
        for tok in (
            "scripts/verify_lockfile.py",
            "py_compile",
            "unittest discover -s tests",
            "node --check",
            "sw.js",
            "mermaid.min.js",
            "index.html",
            "benchmark_denet.py --quick",
        ):
            self.assertIn(tok, body)

    def test_ast_zero_silent_except_pass_zero_pyqt_zero_eval_exec(self):
        owned_py = [
            "multi_writer/data_studio/table_exporter.py",
            "multi_writer/analysis/writing_quality.py",
            "multi_writer/core/rust_accelerator.py",
            "multi_writer/export/quarto_slides.py",
            "tests/test_waveM_rich_tables_and_consolidation.py",
        ]
        for rel in owned_py:
            full = REPO_ROOT / rel
            src = full.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=str(full))
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                        self.fail(f"Silent `except ...: pass` found in {rel}:{node.lineno}")
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    if node.func.id in ("eval", "exec"):
                        self.fail(f"Forbidden `{node.func.id}()` call in {rel}:{node.lineno}")
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                    for mod_name in names:
                        if mod_name.startswith("PyQt"):
                            self.fail(f"Direct PyQt import found in {rel}:{node.lineno}")


if __name__ == "__main__":
    unittest.main()
