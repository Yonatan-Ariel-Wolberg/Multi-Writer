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

    def test_latex_math_syntax_validator(self):
        from multi_writer.editors.latex_math import LaTeXMathRenderer

        # 1. Unclosed environment
        bad_env_tex = r"""
        \begin{equation}
        E = mc^2
        """
        errors = LaTeXMathRenderer.validate_syntax(bad_env_tex)
        self.assertTrue(len(errors) > 0)
        self.assertIn("Unclosed LaTeX environment", errors[0]["message"])

        # 2. Mismatched environment
        mismatched_tex = r"""
        \begin{equation}
        a = b
        \end{align}
        """
        errors2 = LaTeXMathRenderer.validate_syntax(mismatched_tex)
        self.assertTrue(any("Mismatched environment" in e["message"] for e in errors2))

        # 3. Missing closing brace
        bad_brace_tex = r"""
        \begin{equation}
        x = \frac{a+b}{c
        \end{equation}
        """
        errors3 = LaTeXMathRenderer.validate_syntax(bad_brace_tex)
        self.assertTrue(any("Missing closing brace" in e["message"] for e in errors3))

        # 4. Perfectly valid equation
        clean_tex = r"""
        \begin{equation}
        x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}
        \end{equation}
        """
        errors4 = LaTeXMathRenderer.validate_syntax(clean_tex)
        self.assertEqual(len(errors4), 0)

    def test_gunning_fog_and_ari_readability(self):
        text = (
            "The quintessential characteristic of academic discourse involves the continuous articulation "
            "of multidimensional hypotheses. Comprehension demands substantial cognitive engagement."
        )
        stats = compute_text_statistics(text)
        self.assertIn("gunning_fog", stats)
        self.assertIn("automated_readability_index", stats)
        self.assertTrue(stats["gunning_fog"] > 10.0)
        self.assertTrue(stats["automated_readability_index"] > 5.0)

    def test_latex_math_matrices_and_cases(self):
        from multi_writer.editors.latex_math import LaTeXMathRenderer

        tex = r"""
        \begin{vmatrix}
        a & b \\
        c & d
        \end{vmatrix}

        \begin{cases}
        x & \text{if } x > 0 \\
        -x & \text{otherwise}
        \end{cases}

        $\binom{n}{k}$
        """
        clean_text, entries = LaTeXMathRenderer.extract_math_blocks(tex)
        self.assertEqual(len(entries), 3)

        # Check vmatrix
        vmat_html = LaTeXMathRenderer.render_to_html(entries[0])
        self.assertIn("|", vmat_html)
        self.assertIn("<table", vmat_html)

        # Check cases
        cases_html = LaTeXMathRenderer.render_to_html(entries[1])
        self.assertIn("&#123;", cases_html)

        # Check binomial
        binom_html = LaTeXMathRenderer.render_to_html(entries[2])
        self.assertIn("mw-binom", binom_html)

    def test_grammar_exact_offsets_no_drift(self):
        checker = OfflineGrammarChecker()
        # Text with multiple spaces and newlines between sentences
        text = "This is a clean sentence.   \n\n  It is in the on at to for with by from of that there.   \n\nAnother short sentence."
        issues = checker.check(text)
        sticky_issues = [i for i in issues if i.rule_id == "STICKY_SENTENCE"]
        self.assertTrue(len(sticky_issues) >= 1)
        # Verify the offset points exactly to the sticky sentence text
        sticky = sticky_issues[0]
        extracted = text[sticky.offset:sticky.offset + sticky.length]
        self.assertTrue(extracted.startswith("It is in the on at"))

    def test_docx_styled_runs(self):
        from multi_writer.export.docx_export import DocxEngine
        if not DocxEngine.is_available():
            return

        import docx
        doc = docx.Document()
        p = doc.add_paragraph()
        DocxEngine._add_styled_runs(p, "This is **bold text**, this is *italic text*, and `code snippet` here.")
        
        # Check that runs were created with appropriate styling flags
        bold_runs = [r for r in p.runs if r.bold]
        italic_runs = [r for r in p.runs if r.italic]
        code_runs = [r for r in p.runs if r.font.name == "Consolas"]

        self.assertEqual(len(bold_runs), 1)
        self.assertEqual(bold_runs[0].text, "bold text")
        self.assertEqual(len(italic_runs), 1)
        self.assertEqual(italic_runs[0].text, "italic text")
        self.assertEqual(len(code_runs), 1)
        self.assertEqual(code_runs[0].text, "code snippet")


if __name__ == "__main__":
    unittest.main()

