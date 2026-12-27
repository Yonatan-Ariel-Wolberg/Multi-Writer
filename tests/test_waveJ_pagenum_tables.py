"""
Wave J Test Suite — Per-Section Page Numbering (i..N -> 1..N), Diagonal Table
Headers (\\diagbox), LOF/LOT Short Captions + Dot-Leader TC Fields, and the
Visual Complex Table Builder Dialog.
"""

from __future__ import annotations

import ast
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from multi_writer.editors.paginated_word_canvas import (
    PaginatedWordCanvas,
    analyze_paginated_document,
    build_paginated_word_html,
    format_page_number,
    int_to_alph,
    int_to_roman,
)
from multi_writer.export.docx_export import DocxEngine
from multi_writer.export.exporter import ManuscriptExporter
from multi_writer.export.odt_export import OdtExporter
from multi_writer.ui.table_builder_dialog import ComplexTableBuilderDialog, ComplexTableModel
from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
from multiwriter.compiler import compile_overleaf_docx
from multiwriter.parser.latex_ast import (
    extract_latex_short_caption,
    parse_latex_document,
    parse_latex_table_block_rich,
    parse_latex_to_runs,
)
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
ODF_STYLE_NS = "{urn:oasis:names:tc:opendocument:xmlns:style:1.0}"
ODF_FO_NS = "{urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0}"
ODF_TEXT_NS = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"

OWNED_FILES = [
    os.path.join(ROOT_DIR, "multiwriter", "parser", "latex_ast.py"),
    os.path.join(ROOT_DIR, "multiwriter", "docx_engine", "builder.py"),
    os.path.join(ROOT_DIR, "multiwriter", "compiler.py"),
    os.path.join(ROOT_DIR, "multi_writer", "export", "docx_export.py"),
    os.path.join(ROOT_DIR, "multi_writer", "export", "odt_export.py"),
    os.path.join(ROOT_DIR, "multi_writer", "export", "exporter.py"),
    os.path.join(ROOT_DIR, "multi_writer", "editors", "paginated_word_canvas.py"),
    os.path.join(ROOT_DIR, "multi_writer", "ui", "table_builder_dialog.py"),
    os.path.join(ROOT_DIR, "tests", "test_waveJ_pagenum_tables.py"),
]


def _read_docx_xmls(docx_path: str) -> tuple[str, dict[str, str]]:
    with zipfile.ZipFile(docx_path, "r") as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
        footers = {
            name: zf.read(name).decode("utf-8", errors="replace")
            for name in zf.namelist()
            if name.startswith("word/footer")
        }
    return doc_xml, footers


def _extract_pg_num_types(doc_xml: str) -> list[tuple[str, str | None]]:
    root = ET.fromstring(doc_xml)
    found: list[tuple[str, str | None]] = []
    for elem in root.findall(f".//{W_NS}pgNumType"):
        found.append((elem.attrib.get(f"{W_NS}fmt", ""), elem.attrib.get(f"{W_NS}start")))
    return found


class TestWaveJPageNumberingAndComplexTables(unittest.TestCase):
    """Comprehensive verification for Wave J Page Numbering, LOF/LOT & Complex Tables."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._qapp = ensure_qapplication()

    def test_01_dynamic_roman_and_alpha_page_number_formatting(self) -> None:
        """Roman and alphabetic converters handle arbitrary 1..3999 dynamically (never hardcoded to xi)."""
        roman_cases = [
            (1, "i", "I"),
            (4, "iv", "IV"),
            (9, "ix", "IX"),
            (11, "xi", "XI"),
            (12, "xii", "XII"),
            (14, "xiv", "XIV"),
            (19, "xix", "XIX"),
            (42, "xlii", "XLII"),
            (99, "xcix", "XCIX"),
            (444, "cdxliv", "CDXLIV"),
            (1999, "mcmxcix", "MCMXCIX"),
            (3999, "mmmcmxcix", "MMMCMXCIX"),
        ]
        for num, low, up in roman_cases:
            self.assertEqual(int_to_roman(num, uppercase=False), low)
            self.assertEqual(int_to_roman(num, uppercase=True), up)
            self.assertEqual(format_page_number(num, "roman"), low)
            self.assertEqual(format_page_number(num, "Roman"), up)

        self.assertEqual(int_to_alph(1, uppercase=False), "a")
        self.assertEqual(int_to_alph(26, uppercase=False), "z")
        self.assertEqual(int_to_alph(27, uppercase=False), "aa")
        self.assertEqual(int_to_alph(28, uppercase=True), "AB")
        self.assertEqual(format_page_number(1, "arabic"), "1")
        self.assertEqual(format_page_number(15, "arabic"), "15")
        self.assertEqual(format_page_number(3, "Alph"), "C")
        self.assertEqual(format_page_number(5, "none"), "")
        self.assertEqual(format_page_number(5, "gobble"), "")

    def test_02_latex_ast_parses_page_numbering_and_diagbox(self) -> None:
        """LaTeX AST emits structured page_numbering nodes and diagbox cell metadata without leaks."""
        tex = r"""
\documentclass{book}
\begin{document}
\thispagestyle{empty}
Title Page Content

\frontmatter
\pagenumbering{roman}
\setcounter{page}{5}
\chapter*{Abstract}
Front matter prose.

\mainmatter
\chapter{Introduction}
Main body prose.

\backmatter
\pagenumbering{Roman}
\setcounter{page}{14}
Appendix prose.

\begin{table}[htbp]
\caption[Diagnostic Accuracy]{Diagnostic accuracy across exome cohorts.}
\begin{tabular}{lcc}
\toprule
\diagbox[width=4cm]{Method}{Metric} & Precision & Recall \\
\midrule
CatBoost & 0.96 & 0.94 \\
\bottomrule
\end{tabular}
\end{table}
\end{document}
"""
        elements = parse_latex_document(tex)
        pg_nodes = [e for e in elements if e.get("type") == "page_numbering"]
        self.assertGreaterEqual(len(pg_nodes), 4)

        self.assertTrue(any(n.get("suppress_first_page") is True for n in pg_nodes))
        self.assertTrue(
            any(n.get("fmt") == "roman" and n.get("start") == 5 for n in pg_nodes),
            f"Expected coalesced roman start=5 node in {pg_nodes}",
        )
        self.assertTrue(
            any(n.get("fmt") == "arabic" and n.get("start") == 1 for n in pg_nodes),
            f"Expected mainmatter arabic start=1 node in {pg_nodes}",
        )
        self.assertTrue(
            any(n.get("fmt") == "Roman" and n.get("start") == 14 for n in pg_nodes),
            f"Expected upper Roman start=14 node in {pg_nodes}",
        )

        tables = [parse_latex_table_block_rich(e["content"]) for e in elements if e.get("type") == "table"]
        self.assertEqual(len(tables), 1)
        tb = tables[0]
        self.assertIsNotNone(tb)
        self.assertIn((0, 0), tb.diag_cells)
        self.assertEqual(tb.diag_cells[(0, 0)]["diag_row"], "Method")
        self.assertEqual(tb.diag_cells[(0, 0)]["diag_col"], "Metric")
        self.assertNotIn("\\diagbox", tb.rows[0][0][0])

        # Inline run parser also formats \diagbox cleanly with zero raw command leak
        runs = parse_latex_to_runs(r"\diagbox{Caller}{Metric}")
        joined = "".join(r.get("text", "") if isinstance(r, dict) else getattr(r, "text", "") for r in runs)
        self.assertIn("Metric / Caller", joined)
        self.assertNotIn("\\diagbox", joined)

    def test_03_latex_to_docx_per_section_page_numbering_and_openxml_compliance(self) -> None:
        """LaTeX \\thispagestyle{empty} + \\frontmatter + \\mainmatter + \\pagenumbering compile to valid OOXML."""
        tex = r"""
\documentclass[12pt]{report}
\title{Exome CNV Analysis Workflow}
\author{Yonatan Ariel Wolberg}
\begin{document}
\thispagestyle{empty}
\begin{titlepage}
\centering
\textbf{EXOME CNV ANALYSIS WORKFLOW}
\end{titlepage}

\frontmatter
\chapter*{Abstract}
Front matter text numbered in dynamic lowercase Roman numerals.

\mainmatter
\chapter{Introduction}
Main body text restarting cleanly at Arabic numeral 1.

\pagenumbering{Roman}
\setcounter{page}{14}
\chapter*{Supplementary Front}
Uppercase Roman section starting at XIV.

\pagenumbering{Alph}
\setcounter{page}{1}
\chapter*{Lettered Appendix}
Uppercase lettered section starting at A.
\end{document}
"""
        with tempfile.TemporaryDirectory() as tmp:
            tex_path = os.path.join(tmp, "main.tex")
            out_docx = os.path.join(tmp, "thesis.docx")
            with open(tex_path, "w", encoding="utf-8") as fh:
                fh.write(tex)

            compile_overleaf_docx(tex_path, out_docx)
            self.assertTrue(os.path.exists(out_docx))

            doc_xml, footers = _read_docx_xmls(out_docx)
            self.assertIn("titlePg", doc_xml)

            pg_types = _extract_pg_num_types(doc_xml)
            self.assertIn(("lowerRoman", "1"), pg_types)
            self.assertIn(("decimal", "1"), pg_types)
            self.assertIn(("upperRoman", "14"), pg_types)
            self.assertIn(("upperLetter", "1"), pg_types)

            self.assertTrue(any("PAGE" in fxml for fxml in footers.values()))
            for leaked in ("\\pagenumbering", "\\frontmatter", "\\mainmatter", "\\thispagestyle"):
                self.assertNotIn(leaked, doc_xml)

            audit = audit_openxml_compliance(out_docx)
            self.assertTrue(audit["passed"], f"OpenXML compliance failed: {audit['findings']}")

    def test_04_markdown_docx_roundtrip_both_python_docx_and_pure_xml(self) -> None:
        """Markdown page-numbering markers and [[diag:Row|Col]] round-trip cleanly via python-docx AND pure-Python XML."""
        md = (
            "<!-- section:titlepage-unnumbered -->\n"
            "# Thesis Cover\n\n"
            "Unnumbered title page block.\n\n"
            "<!-- section:page-number roman start=1 -->\n"
            "## Abstract\n\n"
            "Roman numbered front matter.\n\n"
            "<!-- section:page-number arabic start=1 -->\n"
            "## Chapter 1: Methods\n\n"
            "Main body starting at Arabic 1.\n\n"
            "| [[diag:Method|Metric]] | Precision | Recall |\n"
            "| :--- | :---: | :---: |\n"
            "| Ensemble | 0.94 | 0.91 |\n\n"
            "<!-- section:page-number Roman start=12 -->\n"
            "## Appendix Front\n\n"
            "Upper Roman starting at XII.\n\n"
            "<!-- section:page-number Alph start=1 -->\n"
            "## Appendix A\n\n"
            "Lettered appendix starting at A.\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            docx_py = os.path.join(tmp, "py_docx.docx")
            docx_pure = os.path.join(tmp, "pure_docx.docx")

            # Path A: python-docx exporter + importer
            DocxEngine._export_via_docx(md, docx_py, title="Wave J Test", author="Tester", bibliography=None)
            doc_xml_a, footers_a = _read_docx_xmls(docx_py)
            self.assertIn("titlePg", doc_xml_a)
            self.assertIn("tl2br", doc_xml_a)
            self.assertNotIn("[[diag:", doc_xml_a)
            pg_a = _extract_pg_num_types(doc_xml_a)
            self.assertIn(("lowerRoman", "1"), pg_a)
            self.assertIn(("decimal", "1"), pg_a)
            self.assertIn(("upperRoman", "12"), pg_a)
            self.assertIn(("upperLetter", "1"), pg_a)
            self.assertTrue(any("PAGE" in fx for fx in footers_a.values()))
            audit_a = audit_openxml_compliance(docx_py)
            self.assertTrue(audit_a["passed"], f"python-docx compliance failed: {audit_a['findings']}")

            imported_a = DocxEngine.import_docx(docx_py)
            self.assertIn("<!-- section:titlepage-unnumbered -->", imported_a)
            self.assertIn("<!-- section:page-number roman start=1 -->", imported_a)
            self.assertIn("<!-- section:page-number arabic start=1 -->", imported_a)
            self.assertIn("<!-- section:page-number Roman start=12 -->", imported_a)
            self.assertIn("<!-- section:page-number Alph start=1 -->", imported_a)

            # Path B: Pure-Python stdlib OOXML exporter + XML importer
            DocxEngine._export_via_pure_docx(md, docx_pure, title="Wave J Test", author="Tester", bibliography=None)
            doc_xml_b, footers_b = _read_docx_xmls(docx_pure)
            self.assertIn("titlePg", doc_xml_b)
            self.assertIn("tl2br", doc_xml_b)
            self.assertNotIn("[[diag:", doc_xml_b)
            pg_b = _extract_pg_num_types(doc_xml_b)
            self.assertIn(("lowerRoman", "1"), pg_b)
            self.assertIn(("decimal", "1"), pg_b)
            self.assertIn(("upperRoman", "12"), pg_b)
            self.assertIn(("upperLetter", "1"), pg_b)
            self.assertTrue(any("PAGE" in fx for fx in footers_b.values()))
            audit_b = audit_openxml_compliance(docx_pure)
            self.assertTrue(audit_b["passed"], f"pure-Python docx compliance failed: {audit_b['findings']}")

            imported_b = DocxEngine._import_via_xml(docx_pure)
            self.assertIn("<!-- section:titlepage-unnumbered -->", imported_b)
            self.assertIn("<!-- section:page-number roman start=1 -->", imported_b)
            self.assertIn("<!-- section:page-number arabic start=1 -->", imported_b)
            self.assertIn("<!-- section:page-number Roman start=12 -->", imported_b)
            self.assertIn("<!-- section:page-number Alph start=1 -->", imported_b)

    def test_05_markdown_odt_per_section_page_numbering_roundtrip(self) -> None:
        """Markdown page-numbering emits ODF 1.2 style:num-format & style:page-number and round-trips losslessly."""
        md = (
            "<!-- section:titlepage-unnumbered -->\n"
            "# Cover Sheet\n\n"
            "Unnumbered cover.\n\n"
            "<!-- section:page-number roman start=1 -->\n"
            "## Acknowledgements\n\n"
            "Roman front matter.\n\n"
            "<!-- section:page-number arabic start=1 -->\n"
            "## Chapter 1\n\n"
            "Arabic main body.\n\n"
            "<!-- section:page-number Roman start=12 -->\n"
            "## Supplementary List\n\n"
            "Upper Roman XII.\n\n"
            "<!-- section:page-number Alph start=1 -->\n"
            "## Appendix A\n\n"
            "Lettered appendix.\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            odt_path = os.path.join(tmp, "thesis.odt")
            OdtExporter.export_odt(md, odt_path, title="ODT Wave J", author="Tester")
            self.assertTrue(os.path.exists(odt_path))

            with zipfile.ZipFile(odt_path, "r") as zf:
                styles_xml = zf.read("styles.xml").decode("utf-8")
                content_xml = zf.read("content.xml").decode("utf-8")

            styles_root = ET.fromstring(styles_xml)
            num_formats = {
                el.attrib.get(f"{ODF_STYLE_NS}num-format")
                for el in styles_root.findall(f".//{ODF_STYLE_NS}page-layout-properties")
                if el.attrib.get(f"{ODF_STYLE_NS}num-format")
            }
            self.assertTrue({"i", "1", "I", "A"}.issubset(num_formats), f"Got ODF num-formats: {num_formats}")

            master_names = {
                el.attrib.get(f"{ODF_STYLE_NS}name")
                for el in styles_root.findall(f".//{ODF_STYLE_NS}master-page")
            }
            self.assertIn("TitlePage", master_names)

            content_root = ET.fromstring(content_xml)
            pg_starts = {
                el.attrib.get(f"{ODF_STYLE_NS}page-number")
                for el in content_root.findall(f".//{ODF_STYLE_NS}paragraph-properties")
                if el.attrib.get(f"{ODF_STYLE_NS}page-number")
            }
            self.assertIn("1", pg_starts)
            self.assertIn("12", pg_starts)

            roundtripped = OdtExporter.import_odt(odt_path)
            self.assertIn("<!-- section:titlepage-unnumbered -->", roundtripped)
            self.assertIn("<!-- section:page-number roman start=1 -->", roundtripped)
            self.assertIn("<!-- section:page-number arabic start=1 -->", roundtripped)
            self.assertIn("<!-- section:page-number Roman start=12 -->", roundtripped)
            self.assertIn("<!-- section:page-number Alph start=1 -->", roundtripped)

    def test_06_markdown_latex_page_numbering_and_diagbox_roundtrip(self) -> None:
        """Markdown <-> LaTeX exporter losslessly round-trips page numbering and converts [[diag:Row|Col]] -> \\diagbox."""
        md = (
            "<!-- section:titlepage-unnumbered -->\n"
            "# Cover\n\n"
            "<!-- section:page-number roman start=1 -->\n"
            "## Abstract\n\n"
            "Front matter text.\n\n"
            "<!-- section:page-number arabic start=1 -->\n"
            "## Results\n\n"
            "| [[diag:Method|Metric]] | Precision |\n"
            "| :--- | :---: |\n"
            "| CatBoost | 0.96 |\n\n"
            "<!-- section:page-number Roman start=12 -->\n"
            "## Plates\n\n"
            "<!-- section:page-number none -->\n"
            "## Colophon\n"
        )
        tex = ManuscriptExporter.export_latex(md, title="Roundtrip", author="Tester")
        self.assertIn("\\thispagestyle{empty}", tex)
        self.assertIn("\\pagenumbering{roman}", tex)
        self.assertIn("\\setcounter{page}{1}", tex)
        self.assertIn("\\pagenumbering{arabic}", tex)
        self.assertIn("\\pagenumbering{Roman}", tex)
        self.assertIn("\\setcounter{page}{12}", tex)
        self.assertIn("\\pagenumbering{gobble}", tex)
        self.assertIn("\\usepackage{diagbox}", tex)
        self.assertIn("\\diagbox{Method}{Metric}", tex)

        recovered = ManuscriptExporter.import_latex(tex)
        recovered_md = recovered["content"] if isinstance(recovered, dict) else str(recovered)
        self.assertIn("<!-- section:titlepage-unnumbered -->", recovered_md)
        self.assertIn("<!-- section:page-number roman start=1 -->", recovered_md)
        self.assertIn("<!-- section:page-number arabic start=1 -->", recovered_md)
        self.assertIn("<!-- section:page-number Roman start=12 -->", recovered_md)
        self.assertIn("<!-- section:page-number none -->", recovered_md)

    def test_07_paginated_word_canvas_dynamic_footers_three_themes(self) -> None:
        """PaginatedWordCanvas renders blank title page, dynamic Roman (x, xi, xii+), Arabic (1, 2), and Alph (A) across 3 themes."""
        # Long multi-paragraph front matter starting at 10 to prove dynamic > xi rendering (x, xi, xii, ...)
        long_para = " ".join(["Genomic copy number variation evaluation across exome cohorts."] * 70)
        md = (
            "<!-- section:titlepage-unnumbered -->\n"
            "# Doctoral Thesis Title\n\n"
            "University of the Witwatersrand\n\n"
            "<!-- section:page-number roman start=10 -->\n"
            "## Extended Front Matter\n\n"
            f"{long_para}\n\n{long_para}\n\n{long_para}\n\n"
            "<!-- section:page-number arabic start=1 -->\n"
            "## Chapter 1: Introduction\n\n"
            f"{long_para}\n\n{long_para}\n\n"
            "| [[diag:Method|Metric]] | F1 |\n"
            "| :--- | :---: |\n"
            "| CatBoost | 0.95 |\n\n"
            "<!-- section:page-number Alph start=1 -->\n"
            "## Appendix A\n\n"
            "Supplementary cohort protocols.\n"
        )
        metrics = analyze_paginated_document(md)
        sheets = metrics["pages"]
        self.assertGreaterEqual(len(sheets), 5)

        # Sheet 0 is unnumbered title page
        self.assertTrue(sheets[0]["suppress_page_number"])
        self.assertEqual(sheets[0]["formatted_page_number"], "")

        roman_labels = [s["formatted_page_number"] for s in sheets if s["page_number_format"] == "roman"]
        self.assertGreaterEqual(len(roman_labels), 3)
        self.assertEqual(roman_labels[:3], ["x", "xi", "xii"])

        arabic_labels = [
            s["formatted_page_number"]
            for s in sheets
            if s["page_number_format"] == "arabic" and not s["suppress_page_number"]
        ]
        self.assertGreaterEqual(len(arabic_labels), 2)
        self.assertEqual(arabic_labels[:2], ["1", "2"])

        alph_labels = [s["formatted_page_number"] for s in sheets if s["page_number_format"] == "Alph"]
        self.assertGreaterEqual(len(alph_labels), 1)
        self.assertEqual(alph_labels[0], "A")

        canvas = PaginatedWordCanvas()
        try:
            for theme in ("light", "dark", "sepia"):
                canvas.apply_theme(theme)
                html_out = build_paginated_word_html(md, theme_name=theme)
                self.assertIn('data-page-label="x"', html_out)
                self.assertIn('data-page-label="xii"', html_out)
                self.assertIn('data-page-label="1"', html_out)
                self.assertIn('data-page-label="A"', html_out)
                self.assertIn("mw-diag-cell", html_out)
                self.assertNotIn("[[diag:", html_out)
            canvas_metrics = canvas.set_markdown(md)
            self.assertTrue(canvas_metrics["has_custom_numbering"])
            self.assertEqual(canvas_metrics["page_numbers_formatted"][0], "")
            self.assertIn("xii", canvas_metrics["page_numbers_formatted"])
            self.assertIn("1", canvas_metrics["page_numbers_formatted"])
            self.assertIn("A", canvas_metrics["page_numbers_formatted"])
        finally:
            cleanup_widget(canvas)

    def test_08_latex_diagbox_to_docx_native_tl2br_zero_leaks(self) -> None:
        """\\diagbox{Method}{Metric} renders with native OOXML <w:tl2br/> and 0 leaked \\diagbox strings."""
        tex = r"""
\documentclass{article}
\usepackage{booktabs}
\usepackage{diagbox}
\begin{document}
\section{Benchmarks}
\begin{table}[htbp]
\caption{Cross-Cohort Performance Matrix}
\begin{tabular}{lcc}
\toprule
\diagbox{Method}{Metric} & Precision & Recall \\
\midrule
ExomeDepth & 0.89 & 0.85 \\
\diagbox[width=4cm]{Caller}{Cohort} & 0.94 & 0.92 \\
\bottomrule
\end{tabular}
\end{table}
\end{document}
"""
        with tempfile.TemporaryDirectory() as tmp:
            tex_path = os.path.join(tmp, "diag.tex")
            out_docx = os.path.join(tmp, "diag.docx")
            with open(tex_path, "w", encoding="utf-8") as fh:
                fh.write(tex)

            compile_overleaf_docx(tex_path, out_docx)
            doc_xml, _ = _read_docx_xmls(out_docx)
            self.assertIn("tl2br", doc_xml)
            self.assertIn("Metric / Method", doc_xml)
            self.assertIn("Cohort / Caller", doc_xml)
            self.assertNotIn("\\diagbox", doc_xml)

            audit = audit_openxml_compliance(out_docx)
            self.assertTrue(audit["passed"], f"Diagbox DOCX failed compliance: {audit['findings']}")

    def test_09_lof_lot_short_captions_dot_leaders_and_tc_fields(self) -> None:
        """LOF/LOT use concise short captions, right-aligned dot-leader tabs, Roman/Arabic pages, and hidden TC markers."""
        long_fig_tail = "ULTRA_UNIQUE_LONG_FIG_BODY_TAIL_THAT_MUST_NOT_APPEAR_IN_LOF_LISTING"
        long_tab_tail = "ULTRA_UNIQUE_LONG_TAB_BODY_TAIL_THAT_MUST_NOT_APPEAR_IN_LOT_LISTING"
        auto_tail = "SECOND_SENTENCE_AUTO_TRUNCATED_TAIL_EXCLUDED_FROM_LOF"

        # Direct unit check of extract_latex_short_caption
        short_explicit = extract_latex_short_caption(
            r"\caption[Multi-Caller Architecture]{Multi-Caller Architecture. " + long_fig_tail + "}"
        )
        self.assertEqual(short_explicit, "Multi-Caller Architecture")

        short_auto = extract_latex_short_caption(
            r"\caption{First concise sentence summarizing recall. " + auto_tail + ". Third detailed note.}"
        )
        self.assertIn("First concise sentence summarizing recall", short_auto)
        self.assertNotIn(auto_tail, short_auto)

        tex = (
            "\\documentclass{report}\n"
            "\\usepackage{booktabs}\n"
            "\\usepackage{tikz}\n"
            "\\begin{document}\n"
            "\\frontmatter\n"
            "\\tableofcontents\n"
            "\\listoffigures\n"
            "\\listoftables\n"
            "\\mainmatter\n"
            "\\chapter{Experimental Results}\n"
            "\\begin{figure}[htbp]\n"
            "\\begin{tikzpicture}\\node (a) {Input}; \\node (b) at (2,0) {Output}; \\draw (a) -- (b);\\end{tikzpicture}\n"
            f"\\caption[Multi-Caller Pipeline Architecture]{{Full detailed architecture caption. {long_fig_tail}.}}\n"
            "\\label{fig:arch}\n"
            "\\end{figure}\n"
            "\\begin{table}[htbp]\n"
            f"\\caption[Cohort CNV Accuracy Summary]{{Full 200-word caption describing every metric. {long_tab_tail}.}}\n"
            "\\label{tab:acc}\n"
            "\\begin{tabular}{lcc}\n"
            "\\toprule\n"
            "Method & Precision & Recall \\\\\n"
            "\\midrule\n"
            "CatBoost & 0.96 & 0.94 \\\\\n"
            "\\bottomrule\n"
            "\\end{tabular}\n"
            "\\end{table}\n"
            "\\end{document}\n"
        )
        aux_content = (
            "\\@writefile{toc}{\\contentsline {chapter}{\\numberline {1}Experimental Results}{1}{chapter.1}%\n}\n"
            "\\@writefile{lof}{\\contentsline {figure}{\\numberline {1.1}{\\ignorespaces Multi-Caller Pipeline Architecture}}{4}{figure.1.1}%\n}\n"
            "\\@writefile{lot}{\\contentsline {table}{\\numberline {1.1}{\\ignorespaces Cohort CNV Accuracy Summary}}{7}{table.1.1}%\n}\n"
            "\\newlabel{fig:arch}{{1.1}{4}{Multi-Caller Pipeline Architecture}{figure.1.1}{}}\n"
            "\\newlabel{tab:acc}{{1.1}{7}{Cohort CNV Accuracy Summary}{table.1.1}{}}\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tex_path = os.path.join(tmp, "main.tex")
            aux_path = os.path.join(tmp, "main.aux")
            out_docx = os.path.join(tmp, "thesis_lof_lot.docx")
            with open(tex_path, "w", encoding="utf-8") as fh:
                fh.write(tex)
            with open(aux_path, "w", encoding="utf-8") as fh:
                fh.write(aux_content)

            compile_overleaf_docx(tex_path, out_docx)
            doc_xml, _ = _read_docx_xmls(out_docx)
            root = ET.fromstring(doc_xml)

            # 1. Verify dot-leader right-aligned tabs exist in TOC/LOF/LOT entries
            dot_tabs = [
                t for t in root.findall(f".//{W_NS}tab")
                if t.attrib.get(f"{W_NS}val") == "right" and t.attrib.get(f"{W_NS}leader") == "dot"
            ]
            self.assertGreaterEqual(len(dot_tabs), 3, "Expected right-aligned dot-leader tabs on TOC/LOF/LOT entries")

            # 2. Verify TC field markers (hidden vanished) for both Figure (\f F) and Table (\f T)
            # AND zero-reset PAGEREF-anchored LOF/LOT (no self-resetting outer TOC \f F / \f T wrapper!)
            instr_texts = [el.text or "" for el in root.findall(f".//{W_NS}instrText")]
            fld_simple_instrs = [el.attrib.get(f"{W_NS}instr", "") for el in root.findall(f".//{W_NS}fldSimple")]
            self.assertTrue(
                any('TC "' in s and "\\f F" in s and "Multi-Caller Pipeline Architecture" in s for s in instr_texts),
                f"Expected Figure TC marker in {instr_texts}",
            )
            self.assertTrue(
                any('TC "' in s and "\\f T" in s and "Cohort CNV Accuracy Summary" in s for s in instr_texts),
                f"Expected Table TC marker in {instr_texts}",
            )
            self.assertFalse(any("\\f F" in s and "TOC" in s for s in instr_texts), "LOF must not use Word-resetting TOC \\f F")
            self.assertFalse(any("\\f T" in s and "TOC" in s for s in instr_texts), "LOT must not use Word-resetting TOC \\f T")
            self.assertTrue(any("PAGEREF" in s and "fig_1_1" in s for s in fld_simple_instrs), f"Missing LOF PAGEREF in {fld_simple_instrs}")
            self.assertTrue(any("PAGEREF" in s and "tab_1_1" in s for s in fld_simple_instrs), f"Missing LOT PAGEREF in {fld_simple_instrs}")

            # 3. Verify LOF/LOT paragraphs (those carrying dot-leader tabs) NEVER contain the long body caption tails
            for p in root.findall(f".//{W_NS}p"):
                has_dot = any(
                    t.attrib.get(f"{W_NS}leader") == "dot"
                    for t in p.findall(f".//{W_NS}tabs/{W_NS}tab")
                )
                if has_dot:
                    p_txt = "".join(t.text or "" for t in p.findall(f".//{W_NS}t"))
                    self.assertNotIn(long_fig_tail, p_txt)
                    self.assertNotIn(long_tab_tail, p_txt)

            # 4. Verify populated TOC/LOF/LOT fields do NOT carry dirty="true"
            toc_flds = [
                fc for fc in root.findall(f".//{W_NS}fldChar")
                if fc.attrib.get(f"{W_NS}fldCharType") == "begin" and fc.attrib.get(f"{W_NS}dirty") == "true"
            ]
            self.assertEqual(len(toc_flds), 0, "Populated TOC/LOF/LOT fields must not set dirty='true'")

            audit = audit_openxml_compliance(out_docx)
            self.assertTrue(audit["passed"], f"LOF/LOT DOCX failed compliance: {audit['findings']}")

    def test_10_complex_table_model_and_dialog_exports_and_themes(self) -> None:
        """ComplexTableModel & ComplexTableBuilderDialog support merge/split/diagbox/super-header/panel/footnotes across 3 themes and 4 export formats."""
        model = ComplexTableModel(rows=4, cols=4, caption="Exome CNV Ensemble Metrics", label="tab:cnv")
        dlg = ComplexTableBuilderDialog(theme_name="light", model=model)
        emitted: list[str] = []
        dlg.table_inserted.connect(lambda txt: emitted.append(txt))

        try:
            # Diagonal corner header
            self.assertTrue(dlg.toggle_diagonal_header(0, 0, diag_row="Method", diag_col="Metric"))
            self.assertTrue(model.get_cell(0, 0).is_diag)

            # Merge 2x2 data cells -> verify covered -> split -> re-merge
            rspan, cspan = dlg.merge_selected_cells((1, 1, 2, 2))
            self.assertEqual((rspan, cspan), (2, 2))
            self.assertTrue(model.is_covered(2, 2))
            self.assertTrue(dlg.split_selected_cell(2, 2))
            self.assertFalse(model.is_covered(2, 2))
            dlg.merge_selected_cells((1, 1, 2, 2))

            # Grouped super-header (\cmidrule), highlight row, panel banner, footnotes
            hdr_rows = dlg.add_grouped_super_header([(1, 2, "Discovery"), (3, 3, "Overall")])
            self.assertEqual(hdr_rows, 2)
            self.assertTrue(dlg.toggle_highlight_selected_row(2))
            panel_idx = dlg.add_panel_banner("Panel A: DDD-Africa Cohort", row_idx=2)
            self.assertIn(panel_idx, model.panel_rows)
            dlg.set_footnotes(["* Metrics evaluated on target-padded exome intervals.", "† CatBoost GroupKFold CV."])

            # 1. LaTeX Booktabs export
            latex = dlg.get_latex()
            for token in (
                "\\toprule",
                "\\midrule",
                "\\bottomrule",
                "\\multicolumn",
                "\\multirow",
                "\\cmidrule(lr)",
                "\\diagbox{Method}{Metric}",
                "\\begin{threeparttable}",
                "\\begin{tablenotes}",
                "\\rowcolor",
                "Panel A: DDD-Africa Cohort",
            ):
                self.assertIn(token, latex, f"Missing LaTeX token {token}")

            # 2. Markdown export
            md = dlg.get_markdown()
            self.assertIn("[[diag:Method|Metric]]", md)
            self.assertIn("Panel A: DDD-Africa Cohort", md)
            self.assertIn("GroupKFold CV", md)

            # 3. Themed HTML + SVG diagonal split line across Light / Dark / Book Sepia
            for theme in ("light", "dark", "sepia"):
                applied = dlg.apply_theme(theme)
                self.assertEqual(applied, theme)
                html_out = dlg.get_html()
                self.assertIn(f'data-theme="{theme}"', html_out)
                self.assertIn("<svg", html_out)
                self.assertIn("<line", html_out)
                self.assertIn("colspan=", html_out)
                self.assertIn("rowspan=", html_out)
                self.assertIn("Panel A: DDD-Africa Cohort", html_out)

            # 4. Word .docx export passing audit_openxml_compliance()
            with tempfile.TemporaryDirectory() as tmp:
                docx_out = os.path.join(tmp, "complex_table.docx")
                dlg.export_docx(docx_out)
                self.assertTrue(os.path.exists(docx_out))
                doc_xml, _ = _read_docx_xmls(docx_out)
                self.assertIn("gridSpan", doc_xml)
                self.assertIn("vMerge", doc_xml)
                self.assertIn("tl2br", doc_xml)
                self.assertIn("tblHeader", doc_xml)
                self.assertIn("cantSplit", doc_xml)
                self.assertIn("GroupKFold CV", doc_xml)
                audit = audit_openxml_compliance(docx_out)
                self.assertTrue(audit["passed"], f"Complex table DOCX failed compliance: {audit['findings']}")

            # 5. Insert signals
            dlg.insert_latex()
            dlg.insert_markdown()
            self.assertEqual(len(emitted), 2)
            self.assertIn("\\begin{table}", emitted[0])
            self.assertIn("[[diag:Method|Metric]]", emitted[1])
        finally:
            cleanup_widget(dlg)

    def test_11_static_ast_zero_silent_except_pass_and_clean_imports(self) -> None:
        """All 9 owned files have 0 silent `except ...: pass`, 0 direct PyQt imports, and 0 eval/exec calls."""
        silent_hits: list[str] = []
        forbidden_hits: list[str] = []

        for path in OWNED_FILES:
            with open(path, "r", encoding="utf-8") as fh:
                src = fh.read()
            tree = ast.parse(src, filename=path)
            rel = os.path.relpath(path, ROOT_DIR)

            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                        silent_hits.append(f"{rel}:{node.lineno}")
                if path.endswith("table_builder_dialog.py") or path.endswith("test_waveJ_pagenum_tables.py"):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            if alias.name.startswith(("PyQt5", "PyQt6")):
                                forbidden_hits.append(f"{rel}:{node.lineno} import {alias.name}")
                    elif isinstance(node, ast.ImportFrom):
                        mod = node.module or ""
                        if mod.startswith(("PyQt5", "PyQt6")):
                            forbidden_hits.append(f"{rel}:{node.lineno} from {mod}")
                    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                        if node.func.id in ("eval", "exec"):
                            forbidden_hits.append(f"{rel}:{node.lineno} call {node.func.id}()")

        self.assertEqual(silent_hits, [], f"Silent except...pass detected: {silent_hits}")
        self.assertEqual(forbidden_hits, [], f"Forbidden PyQt/eval/exec detected: {forbidden_hits}")


if __name__ == "__main__":
    unittest.main()
