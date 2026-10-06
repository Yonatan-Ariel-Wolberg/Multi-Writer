"""
Unit tests for text analytics, grammar check, NLP fallback, DOCX engine, and HTML preview.
"""

import os
import tempfile
import unittest
from multi_writer.analysis.stats import compute_text_statistics
from multi_writer.analysis.grammar import OfflineGrammarChecker
from multi_writer.analysis.nlp_context import LocalEntityTracker
from multi_writer.editors.live_preview import PreviewRenderer
from multi_writer.export.docx_export import DocxEngine
from multi_writer.export.exporter import ManuscriptExporter


class TestAnalysisAndExport(unittest.TestCase):
    def test_text_statistics(self):
        sample = ("The quick brown fox jumps over the lazy dog. "
                  "Academic research requires careful empirical validation.")
        stats = compute_text_statistics(sample)
        self.assertEqual(stats["words"], 15)
        self.assertEqual(stats["sentences"], 2)
        self.assertTrue(stats["reading_time_min"] > 0)
        self.assertTrue(stats["flesch_reading_ease"] >= 0)

    def test_offline_grammar_rules(self):
        checker = OfflineGrammarChecker()
        bad_text = ("This is the the problem , and it was observed by scientists. It is basically wrong. "
                    "In order to achieve the end result, your going to loose the match. "
                    "At the end of the day, we must think outside the box.")
        issues = checker.check(bad_text)
        rule_ids = [i.rule_id for i in issues]

        self.assertIn("REPEATED_WORD", rule_ids)
        self.assertIn("SPACE_BEFORE_PUNCT", rule_ids)
        self.assertIn("PASSIVE_VOICE", rule_ids)
        self.assertIn("WEASEL_WORD", rule_ids)
        self.assertIn("WORDINESS", rule_ids)
        self.assertIn("CONFUSED_WORD", rule_ids)
        self.assertIn("CLICHE", rule_ids)

        report = checker.generate_manuscript_report(bad_text)
        self.assertIn("clarity_score", report)
        self.assertIn("category_breakdown", report)
        self.assertTrue(report["total_issues"] >= 6)

    def test_nlp_fallback_extraction(self):
        tracker = LocalEntityTracker()
        text = "Alex Vance walked towards The Archive Tower in Neo City while working for Cyberdyne Corp."
        res = tracker.analyze(text)

        self.assertTrue(len(res["characters"]) > 0 or len(res["locations"]) > 0 or len(res["organizations"]) > 0)

    def test_live_preview_renderer(self):
        md = ("# Heading 1\n\n"
              "Euler's identity is $e^{i\\pi} + 1 = 0$.\n\n"
              "$$\\int_0^1 x^2 dx = \\frac{1}{3}$$\n\n"
              "```mermaid\ngraph LR\nA --> B\n```\n\n"
              "As shown in [@einstein1905].")

        html_out = PreviewRenderer.render(md, title="Test", references={"einstein1905": "Relativity paper"})
        self.assertTrue("Euler's identity" in html_out or "Euler&#x27;s identity" in html_out)
        self.assertIn("katex-inline-math", html_out)
        self.assertIn("katex-display-math", html_out)
        self.assertIn("mermaid", html_out)
        self.assertIn("citation-badge", html_out)

    def test_docx_export_and_import(self):
        tmp_docx = tempfile.NamedTemporaryFile(delete=False, suffix=".docx")
        tmp_docx.close()

        md = "# Project Alpha\n\nThis is paragraph one.\n\n- Point 1\n- Point 2\n"
        try:
            DocxEngine.export_docx(md, tmp_docx.name, title="Project Alpha", author="Researcher")
            self.assertTrue(os.path.exists(tmp_docx.name))

            if DocxEngine.is_available():
                imported_md = DocxEngine.import_docx(tmp_docx.name)
                self.assertIn("Project Alpha", imported_md)
                self.assertIn("This is paragraph one", imported_md)
        finally:
            if os.path.exists(tmp_docx.name):
                os.remove(tmp_docx.name)

    def test_latex_export(self):
        tmp_tex = tempfile.NamedTemporaryFile(delete=False, suffix=".tex")
        tmp_tex.close()

        md = "# Methodology\n\nWe define $x$ as follows.\n"
        try:
            ManuscriptExporter.export_latex(md, tmp_tex.name, title="Paper", author="Author")
            with open(tmp_tex.name, "r", encoding="utf-8") as f:
                content = f.read()
            self.assertIn("\\documentclass", content)
            self.assertIn("\\section{Methodology}", content)
            self.assertIn("\\end{document}", content)
        finally:
            if os.path.exists(tmp_tex.name):
                os.remove(tmp_tex.name)

    def test_latex_math_equation_environments(self):
        raw_md = (
            "# Physics Paper\n\n"
            "Newton's formula is $F = ma$.\n\n"
            "\\begin{equation}\n"
            "x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}\n"
            "\\end{equation}\n\n"
            "\\begin{align}\n"
            "E &= mc^2 \\\\\n"
            "p &= \\hbar k\n"
            "\\end{align}\n\n"
            "\\[ \\int_0^\\infty e^{-x} dx = 1 \\]\n"
        )
        html_out = PreviewRenderer.render(raw_md, title="Physics")
        # Ensure KaTeX classes are preserved for progressive enhancement
        self.assertIn("katex-inline-math", html_out)
        self.assertIn("katex-display-math", html_out)
        # Ensure pure-HTML offline equation elements are generated
        self.assertIn("mw-frac", html_out)  # fraction table
        self.assertIn("&plusmn;", html_out)  # plus-minus symbol
        self.assertIn("&radic;", html_out)  # square root
        self.assertIn("hbar", html_out)     # hbar symbol
        self.assertIn("&int;", html_out)    # integral
        self.assertIn("&infin;", html_out)  # infinity

    def test_overleaf_roundtrip_package(self):
        from multi_writer.references.manager import ReferenceManager, ReferenceItem
        
        mgr = ReferenceManager()
        mgr.add(ReferenceItem(
            citekey="hawking1974",
            title="Black hole explosions?",
            authors=["S. W. Hawking"],
            year="1974",
            journal="Nature"
        ))

        original_md = (
            "# Black Hole Thermodynamics\n\n"
            "As demonstrated by [@hawking1974]:\n\n"
            "\\begin{equation}\n"
            "T = \\frac{\\hbar c^3}{8\\pi G M k_B}\n"
            "\\end{equation}\n\n"
            "- First law\n"
            "- Generalized second law\n"
        )

        tmp_zip = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
        tmp_zip.close()

        try:
            # 1. Export Overleaf package (.zip)
            ManuscriptExporter.export_overleaf_package(
                original_md, tmp_zip.name,
                title="Black Holes", author="S. Hawking",
                ref_manager=mgr
            )
            self.assertTrue(os.path.exists(tmp_zip.name))
            self.assertTrue(os.path.getsize(tmp_zip.name) > 0)

            # 2. Import Overleaf package back
            new_mgr = ReferenceManager()
            imported = ManuscriptExporter.import_overleaf_package(tmp_zip.name, ref_manager=new_mgr)

            self.assertEqual(imported["title"], "Black Holes")
            self.assertEqual(imported["author"], "S. Hawking")
            self.assertEqual(imported["references_imported"], 1)
            self.assertIn("hawking1974", new_mgr.references)

            # 3. Verify equations and citations preserved in markdown
            imported_content = imported["content"]
            self.assertIn("\\begin{equation}", imported_content)
            self.assertIn("T = \\frac{\\hbar c^3}{8\\pi G M k_B}", imported_content)
            self.assertIn("[@hawking1974]", imported_content)
            self.assertIn("Black Hole Thermodynamics", imported_content)
        finally:
            if os.path.exists(tmp_zip.name):
                os.remove(tmp_zip.name)


if __name__ == "__main__":
    unittest.main()
