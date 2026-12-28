"""Regression tests for granular per-front-matter splitting, full-thesis static TOC/LOF/LOT,
and inline-math en-dash normalization across Overleaf `.zip` thesis replication.
"""

from __future__ import annotations

import os
import re
import tempfile
import unittest
import zipfile

from multiwriter.cli import _split_latex_thesis_to_chapter_docxs
from multiwriter.compiler import compile_overleaf_docx
from multiwriter.parser.math_extractor import parse_math_to_runs


class TestGranularFrontmatterSplit(unittest.TestCase):
    """Verify per-front-matter DOCXs, zero empty LOF/LOT, zero broken PAGEREF, and math en-dashes."""

    def test_inline_math_text_endash_conversion(self) -> None:
        runs = parse_math_to_runs(r"0.6931\text{--}0.7346")
        joined = "".join(r.get("text", "") for r in runs)
        self.assertEqual(joined, "0.6931–0.7346")
        self.assertNotIn("--", joined)

    def test_split_frontmatter_zip_emits_each_section_with_full_indices(self) -> None:
        png_1x1 = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\xd7c\xf8\xcf\xc0"
            b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        main_tex = (
            "\\documentclass[11pt,a4paper]{report}\n"
            "\\begin{document}\n"
            "\\begin{titlepage}\n"
            "\\includegraphics[width=0.4\\textwidth]{images/logo.png}\n"
            "\\textbf{\\MakeUppercase{Doctoral Thesis Title}}\n"
            "\\end{titlepage}\n"
            "\\pagenumbering{roman}\n"
            "\\chapter*{Declaration}\n"
            "I declare this work is my own.\n"
            "\\chapter*{Abstract}\n"
            "Range $0.6931\\text{--}0.7346$ MCC across $26\\text{--}29$ CNVs.\n"
            "\\tableofcontents\n"
            "\\listoffigures\n"
            "\\listoftables\n"
            "\\renewcommand{\\nomname}{Nomenclature}\n"
            "\\printnomenclature\n"
            "\\nomenclature{CNV}{Copy Number Variation}\n"
            "\\pagenumbering{arabic}\n"
            "\\chapter{Introduction}\\label{ch:intro}\n"
            "\\begin{figure}\\includegraphics{images/logo.png}"
            "\\caption[Logo short]{Logo full caption.}\\label{fig:logo}\\end{figure}\n"
            "\\begin{table}\\caption[Summary short]{Summary full caption.}\\label{tab:sum}\n"
            "\\begin{tabular}{ll}\\toprule Metric & Value \\\\\\midrule F2 & 0.8253 \\\\\\bottomrule\\end{tabular}\n"
            "\\end{table}\n"
            "\\appendix\n"
            "\\chapter{Governance}\\label{app:gov}\n"
            "Ethics clearance text.\n"
            "\\end{document}\n"
        )
        with tempfile.TemporaryDirectory(prefix="mw_fm_split_") as tmp:
            zpath = os.path.join(tmp, "thesis.zip")
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("main.tex", main_tex)
                zf.writestr("images/logo.png", png_1x1)

            full_docx = os.path.join(tmp, "full.docx")
            full_res = compile_overleaf_docx(source_path=zpath, output_docx=full_docx)
            with zipfile.ZipFile(full_docx) as zf:
                full_xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
            self.assertIn("0.6931–0.7346", full_xml)
            self.assertNotIn("0.6931--0.7346", full_xml)

            out_dir = os.path.join(tmp, "parts")
            emitted = _split_latex_thesis_to_chapter_docxs(
                zpath,
                out_dir,
                split_frontmatter=True,
                full_toc_entries=full_res.get("toc_entries"),
                full_lof_entries=full_res.get("lof_entries"),
                full_lot_entries=full_res.get("lot_entries"),
            )
            names = [os.path.basename(item["docx_path"]) for item in emitted]
            self.assertTrue(any(n.startswith("00a_title_page") for n in names), names)
            self.assertTrue(any(n.startswith("00b_declaration") for n in names), names)
            self.assertTrue(any(n.startswith("00c_abstract") for n in names), names)
            self.assertTrue(any(n.startswith("00d_table_of_contents") for n in names), names)
            self.assertTrue(any(n.startswith("00e_list_of_figures") for n in names), names)
            self.assertTrue(any(n.startswith("00f_list_of_tables") for n in names), names)
            self.assertTrue(any(n.startswith("00g_nomenclature") for n in names), names)
            self.assertTrue(any(n.startswith("01_chapter_1") for n in names), names)
            self.assertTrue(any(n.startswith("02_appendix_a") for n in names), names)

            lof_path = next(item["docx_path"] for item in emitted if "list_of_figures" in item["docx_path"])
            with zipfile.ZipFile(lof_path) as zf:
                lof_xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
            self.assertIn("Logo short", lof_xml)
            self.assertNotIn("No figures in this section", lof_xml)
            self.assertNotIn("PAGEREF", lof_xml)

            lot_path = next(item["docx_path"] for item in emitted if "list_of_tables" in item["docx_path"])
            with zipfile.ZipFile(lot_path) as zf:
                lot_xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
            self.assertIn("Summary short", lot_xml)
            self.assertNotIn("No tables in this section", lot_xml)
            self.assertNotIn("PAGEREF", lot_xml)

            toc_path = next(item["docx_path"] for item in emitted if "table_of_contents" in item["docx_path"])
            with zipfile.ZipFile(toc_path) as zf:
                toc_xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
            self.assertIn("Introduction", toc_xml)
            self.assertIsNone(re.search(r'TOC\s+\\o', toc_xml))

            nom_path = next(item["docx_path"] for item in emitted if "nomenclature" in item["docx_path"])
            with zipfile.ZipFile(nom_path) as zf:
                nom_xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
            self.assertIn("Copy Number Variation", nom_xml)


if __name__ == "__main__":
    unittest.main()
