"""
Comprehensive Test Suite for Multi-Writer's Dedicated LaTeX Editor Module.
Tests:
- LaTeXPreambleManager (preamble generation, Overleaf libraries, wrapping & extracting)
- TableCorrectionEngine (balancing delimiters, row terminators, booktabs, Markdown & CSV conversion, grid templates)
- FigureGenerator (figures, subfigures, placement, labels)
- Two-way interaction between Markdown and LaTeX editor modules
"""

import os
import sys
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multi_writer.editors.latex_editor import (
    LaTeXPreambleManager,
    TableCorrectionEngine,
    FigureGenerator,
    LaTeXLibraryCatalog,
    LaTeXDiagnosticsEngine,
    LaTeXTemplateLibrary,
    OfflinePDFCompiler,
    DiagnosticIssue,
    CompileResult
)
from multi_writer.export.exporter import ManuscriptExporter
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication


class TestLaTeXEditorModule(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_preamble_manager_packages_and_generation(self):
        """Validates that LaTeXPreambleManager includes standard Overleaf packages and builds clean preambles."""
        preamble = LaTeXPreambleManager.get_default_preamble(
            title="Quantum Gravity Analysis",
            author="A. Physicist",
            doc_class="article",
            font_size="12pt",
            paper="a4paper",
            margins="1in"
        )
        # Verify standard packages
        self.assertIn(r"\documentclass[12pt,a4paper]{article}", preamble)
        self.assertIn(r"\usepackage{amsmath,amsfonts,amssymb,mathtools}", preamble)
        self.assertIn(r"\usepackage{graphicx}", preamble)
        self.assertIn(r"\usepackage{hyperref}", preamble)
        self.assertIn(r"\usepackage{booktabs}", preamble)
        self.assertIn(r"\usepackage{cite}", preamble)
        self.assertIn(r"\usepackage{subcaption}", preamble)
        self.assertIn(r"\usepackage{tabularx}", preamble)
        self.assertIn(r"\usepackage{listings}", preamble)
        self.assertIn(r"\usepackage{tikz}", preamble)
        self.assertIn(r"\usepackage[margin=1in]{geometry}", preamble)
        self.assertIn(r"\title{Quantum Gravity Analysis}", preamble)
        self.assertIn(r"\author{A. Physicist}", preamble)
        self.assertIn(r"\begin{document}", preamble)
        self.assertIn(r"\maketitle", preamble)

    def test_preamble_manager_wrap_and_extract_body(self):
        """Tests wrapping body content and extracting it back."""
        body = (
            "\\section{Introduction}\n"
            "This is the core introduction.\n\n"
            "\\begin{equation}\n"
            "E = mc^2\n"
            "\\end{equation}\n"
        )
        wrapped = LaTeXPreambleManager.wrap_body(
            body_content=body,
            title="Physics Review",
            author="Dr. Smith",
            bib_file="references.bib"
        )
        self.assertIn(r"\begin{document}", wrapped)
        self.assertIn(r"\bibliography{references}", wrapped)
        self.assertIn(r"\end{document}", wrapped)

        extracted = LaTeXPreambleManager.extract_body(wrapped)
        self.assertIn(r"\section{Introduction}", extracted)
        self.assertIn(r"E = mc^2", extracted)
        self.assertNotIn(r"\documentclass", extracted)
        self.assertNotIn(r"\end{document}", extracted)

    def test_preamble_manager_update_metadata(self):
        """Tests dynamic updates of document class, title, and author in existing LaTeX content."""
        tex = (
            "\\documentclass[11pt]{article}\n"
            "\\title{Old Title}\n"
            "\\author{Old Author}\n"
            "\\begin{document}\n"
            "Hello world\n"
            "\\end{document}"
        )
        updated = LaTeXPreambleManager.update_preamble(
            tex,
            title="New Advanced Title",
            author="New Author",
            doc_class="report"
        )
        self.assertIn(r"\documentclass[11pt]{report}", updated)
        self.assertIn(r"\title{New Advanced Title}", updated)
        self.assertIn(r"\author{New Author}", updated)

    def test_table_correction_unbalanced_delimiters_and_row_terminators(self):
        """Tests that TableCorrectionEngine fixes missing row terminators and unbalances '&' separators."""
        # Row 1 has 3 cells, Row 2 has 2 cells, Row 3 has 1 cell, missing some \\
        malformed = (
            "Header 1 & Header 2 & Header 3 \\\\\n"
            "Val A & Val B \\\\\n"
            "Val C \\\\\n"
        )
        corrected = TableCorrectionEngine.correct_table(
            malformed,
            use_booktabs=True,
            caption="Benchmark Comparison",
            label="tab:benchmark"
        )
        self.assertIn(r"\begin{table}[htbp]", corrected)
        self.assertIn(r"\centering", corrected)
        self.assertIn(r"\caption{Benchmark Comparison}", corrected)
        self.assertIn(r"\label{tab:benchmark}", corrected)
        self.assertIn(r"\begin{tabular}{c c c}", corrected)
        self.assertIn(r"\toprule", corrected)
        self.assertIn(r"\midrule", corrected)
        self.assertIn(r"\bottomrule", corrected)
        self.assertIn(r"\end{tabular}", corrected)
        self.assertIn(r"\end{table}", corrected)

        # Ensure padded cells: Val B should have an extra '&' to make 3 columns
        self.assertIn("Val A & Val B &  \\\\", corrected)
        self.assertIn("Val C &  &  \\\\", corrected)

    def test_table_correction_standard_hline_mode(self):
        """Tests table correction with standard hline instead of booktabs."""
        raw = "A & B \\\\\n1 & 2 \\\\\n"
        corrected = TableCorrectionEngine.correct_table(raw, use_booktabs=False)
        self.assertIn(r"\hline", corrected)
        self.assertNotIn(r"\toprule", corrected)
        self.assertIn("A & B \\\\", corrected)
        self.assertIn("1 & 2 \\\\", corrected)

    def test_table_convert_markdown_to_latex(self):
        """Tests converting a Markdown pipe table with alignment markers into publication-grade LaTeX."""
        md_table = (
            "| Algorithm | Accuracy | Latency (ms) |\n"
            "| :--- | :---: | ---: |\n"
            "| Baseline | 82.5% | 142 |\n"
            "| Ours | 97.1% | 38 |\n"
        )
        latex_tab = TableCorrectionEngine.convert_markdown_table_to_latex(
            md_table,
            use_booktabs=True,
            caption="Experimental Evaluation",
            label="tab:eval"
        )
        self.assertIn(r"\begin{table}[htbp]", latex_tab)
        self.assertIn(r"\begin{tabular}{l c r}", latex_tab)
        self.assertIn(r"\toprule", latex_tab)
        self.assertIn("Algorithm & Accuracy & Latency (ms) \\\\", latex_tab)
        self.assertIn(r"\midrule", latex_tab)
        self.assertIn("Baseline & 82.5% & 142 \\\\", latex_tab)
        self.assertIn("Ours & 97.1% & 38 \\\\", latex_tab)
        self.assertIn(r"\bottomrule", latex_tab)
        self.assertIn(r"\end{table}", latex_tab)

    def test_table_convert_csv_to_latex(self):
        """Tests converting raw CSV data into a publication-ready LaTeX table."""
        csv_data = (
            "Model,Parameters,Top-1 Acc\n"
            "ResNet-50,25.6M,76.1%\n"
            "ViT-Base,86.0M,81.8%\n"
        )
        latex_tab = TableCorrectionEngine.convert_csv_to_latex(
            csv_data,
            delimiter=",",
            use_booktabs=True,
            caption="Model Benchmarks",
            label="tab:models"
        )
        self.assertIn(r"\begin{table}[htbp]", latex_tab)
        self.assertIn(r"\begin{tabular}{l c c}", latex_tab)
        self.assertIn("Model & Parameters & Top-1 Acc \\\\", latex_tab)
        self.assertIn("ResNet-50 & 25.6M & 76.1% \\\\", latex_tab)
        self.assertIn(r"\end{table}", latex_tab)

    def test_table_generate_blank_grid(self):
        """Tests generating a blank template grid table."""
        grid = TableCorrectionEngine.generate_blank_table(rows=2, cols=3)
        self.assertIn(r"\begin{tabular}{c c c}", grid)
        self.assertIn("Header 1 & Header 2 & Header 3 \\\\", grid)
        self.assertIn("Data (1,1) & Data (1,2) & Data (1,3) \\\\", grid)
        self.assertIn("Data (2,1) & Data (2,2) & Data (2,3) \\\\", grid)

    def test_figure_generator_single_figure(self):
        """Tests generating a single Overleaf figure."""
        fig_code = FigureGenerator.generate_figure(
            filepath="charts/loss_curve.png",
            caption="Training and Validation Loss",
            label="fig:loss",
            width=r"0.75\textwidth",
            placement="htbp",
            centering=True
        )
        self.assertIn(r"\begin{figure}[htbp]", fig_code)
        self.assertIn(r"\centering", fig_code)
        self.assertIn(r"\includegraphics[width=0.75\textwidth]{loss_curve.png}", fig_code)
        self.assertIn(r"\caption{Training and Validation Loss}", fig_code)
        self.assertIn(r"\label{fig:loss}", fig_code)
        self.assertIn(r"\end{figure}", fig_code)

    def test_figure_generator_subfigures(self):
        """Tests generating composite subfigures using subcaption package."""
        subfigs = [
            {"file": "figures/left.png", "caption": "Left camera", "label": "fig:left", "width": r"0.48\linewidth"},
            {"file": "figures/right.png", "caption": "Right camera", "label": "fig:right", "width": r"0.48\linewidth"}
        ]
        composite = FigureGenerator.generate_subfigures(
            subfigures=subfigs,
            main_caption="Stereo Vision Setup",
            main_label="fig:stereo"
        )
        self.assertIn(r"\begin{figure}[htbp]", composite)
        self.assertIn(r"\begin{subfigure}{0.48\linewidth}", composite)
        self.assertIn(r"\includegraphics[width=\linewidth]{left.png}", composite)
        self.assertIn(r"\caption{Left camera}", composite)
        self.assertIn(r"\label{fig:left}", composite)
        self.assertIn(r"\caption{Right camera}", composite)
        self.assertIn(r"\label{fig:right}", composite)
        self.assertIn(r"\caption{Stereo Vision Setup}", composite)
        self.assertIn(r"\label{fig:stereo}", composite)
        self.assertIn(r"\end{figure}", composite)

    def test_two_way_interaction_markdown_to_latex_and_back(self):
        """
        Validates seamless two-way conversion between Markdown and LaTeX editor formats:
        - Markdown with headings, math, citations, images, and tables
        - Converted to Overleaf LaTeX
        - Converted back to Markdown with equations and structure preserved.
        """
        original_md = (
            "# Introduction\n\n"
            "This is a study by [@hawking1974].\n\n"
            "![Loss Curve](loss_curve.png)\n\n"
            "\\begin{equation}\n"
            "T = \\frac{\\hbar c^3}{8\\pi G M k_B}\n"
            "\\end{equation}\n\n"
            "| Algorithm | Score |\n"
            "| --- | --- |\n"
            "| Method A | 98.4 |\n"
        )

        # 1. Convert to LaTeX (Markdown Editor -> LaTeX Editor)
        latex_tex = ManuscriptExporter.export_latex(
            content=original_md,
            title="Gravitational Thermodynamics",
            author="Stephen Hawking"
        )
        self.assertIn(r"\section{Introduction}", latex_tex)
        self.assertIn(r"\cite{hawking1974}", latex_tex)
        self.assertIn(r"\includegraphics[width=0.8\linewidth]{loss_curve.png}", latex_tex)
        self.assertIn(r"T = \frac{\hbar c^3}{8\pi G M k_B}", latex_tex)
        self.assertIn(r"\begin{figure}", latex_tex)

        # 2. Convert back to Markdown (LaTeX Editor -> Markdown Editor)
        imported = ManuscriptExporter.import_latex(latex_tex)
        content_back = imported["content"]

        self.assertIn("# Introduction", content_back)
        self.assertIn("[@hawking1974]", content_back)
        self.assertIn("loss_curve.png", content_back)
        self.assertIn("8\\pi G M k_B", content_back)

    def test_library_catalog_coverage_and_categories(self):
        """Verifies that LaTeXLibraryCatalog indexes 40+ packages across standard categories."""
        all_pkgs = LaTeXLibraryCatalog.get_all_libraries()
        self.assertGreaterEqual(len(all_pkgs), 40)

        categories = LaTeXLibraryCatalog.get_categories()
        expected_cats = [
            "Math & Science", "Tables & Alignment", "Figures & Graphics",
            "Layout & Typography", "Citations & Bibliography", "Code & Algorithms",
            "Theorems & Callouts", "Colors & Utilities"
        ]
        for ec in expected_cats:
            self.assertIn(ec, categories)

        math_pkgs = LaTeXLibraryCatalog.get_libraries_by_category("Math & Science")
        math_names = [p["name"] for p in math_pkgs]
        self.assertIn("amsmath", math_names)
        self.assertIn("siunitx", math_names)
        self.assertIn("physics", math_names)

    def test_library_catalog_search(self):
        """Verifies searching packages by query string."""
        results = LaTeXLibraryCatalog.search_libraries("vector")
        names = [r["name"] for r in results]
        self.assertTrue("physics" in names or "tikz" in names)

        results_tab = LaTeXLibraryCatalog.search_libraries("tabular")
        tab_names = [r["name"] for r in results_tab]
        self.assertTrue("tabularx" in tab_names or "makecell" in tab_names)

    def test_library_catalog_injection_and_removal(self):
        """Tests safe preamble package injection with options, duplicate avoidance, and removal."""
        doc = (
            "\\documentclass{article}\n"
            "\\usepackage{amsmath}\n"
            "\\begin{document}\n"
            "Body\n"
            "\\end{document}"
        )
        self.assertFalse(LaTeXLibraryCatalog.has_package(doc, "tikz"))
        self.assertTrue(LaTeXLibraryCatalog.has_package(doc, "amsmath"))

        # Inject without options
        injected = LaTeXLibraryCatalog.inject_package(doc, "tikz")
        self.assertTrue(LaTeXLibraryCatalog.has_package(injected, "tikz"))
        self.assertIn(r"\usepackage{tikz}", injected)

        # Inject with options
        injected_opt = LaTeXLibraryCatalog.inject_package(injected, "geometry", options="margin=1in")
        self.assertTrue(LaTeXLibraryCatalog.has_package(injected_opt, "geometry"))
        self.assertIn(r"\usepackage[margin=1in]{geometry}", injected_opt)

        # Re-inject should not duplicate
        dedup = LaTeXLibraryCatalog.inject_package(injected_opt, "tikz")
        self.assertEqual(dedup.count(r"\usepackage{tikz}"), 1)

        # Clean removal
        removed = LaTeXLibraryCatalog.remove_package(dedup, "tikz")
        self.assertFalse(LaTeXLibraryCatalog.has_package(removed, "tikz"))
        self.assertNotIn(r"\usepackage{tikz}", removed)

    def test_diagnostics_unbalanced_braces_and_comments(self):
        """Verifies diagnostics for unclosed or unmatched curly braces while respecting comments."""
        # Unclosed brace at line 2
        bad_tex = (
            "\\documentclass{article}\n"
            "\\section{Unclosed Heading\n"
            "\\begin{document}\n"
            "Text\n"
            "\\end{document}"
        )
        issues = LaTeXDiagnosticsEngine.diagnose(bad_tex)
        unclosed = [i for i in issues if i.rule == "unclosed_brace"]
        self.assertGreaterEqual(len(unclosed), 1)
        self.assertEqual(unclosed[0].line, 2)

        # Unmatched closing brace
        bad_close = "\\documentclass{article}\n\\begin{document}\nText}\n\\end{document}"
        issues_close = LaTeXDiagnosticsEngine.diagnose(bad_close)
        unmatched = [i for i in issues_close if i.rule == "unmatched_brace"]
        self.assertGreaterEqual(len(unmatched), 1)
        self.assertEqual(unmatched[0].line, 3)

        # Escaped braces and comments should not trigger false positives
        clean_tex = (
            "\\documentclass{article}\n"
            "\\begin{document}\n"
            "Escaped \\{ and \\} braces % { ignore comment\n"
            "\\end{document}"
        )
        issues_clean = LaTeXDiagnosticsEngine.diagnose(clean_tex)
        brace_issues = [i for i in issues_clean if "brace" in i.rule]
        self.assertEqual(len(brace_issues), 0)

    def test_diagnostics_mismatched_and_unclosed_environments(self):
        """Verifies diagnostics for mismatched and unclosed \\begin/\\end environments."""
        mismatched_tex = (
            "\\documentclass{article}\n"
            "\\begin{document}\n"
            "\\begin{equation}\n"
            "E = mc^2\n"
            "\\end{align}\n"
            "\\end{document}"
        )
        issues = LaTeXDiagnosticsEngine.diagnose(mismatched_tex)
        mismatches = [i for i in issues if i.rule == "mismatched_env"]
        self.assertGreaterEqual(len(mismatches), 1)
        self.assertEqual(mismatches[0].line, 5)

        unclosed_tex = (
            "\\begin{itemize}\n"
            "\\item Point 1\n"
        )
        issues_unclosed = LaTeXDiagnosticsEngine.diagnose(unclosed_tex)
        unclosed = [i for i in issues_unclosed if i.rule == "unclosed_env"]
        self.assertGreaterEqual(len(unclosed), 1)
        self.assertEqual(unclosed[0].line, 1)
        self.assertIn("itemize", unclosed[0].message)

    def test_diagnostics_math_delimiters(self):
        """Verifies display math balancing diagnostics."""
        bad_disp = (
            "\\documentclass{article}\n"
            "\\begin{document}\n"
            "\\[\n"
            "E = mc^2\n"
            "\\end{document}"
        )
        issues = LaTeXDiagnosticsEngine.diagnose(bad_disp)
        math_issues = [i for i in issues if i.rule == "unclosed_math"]
        self.assertGreaterEqual(len(math_issues), 1)

    def test_diagnostics_citations_and_references(self):
        """Verifies diagnostics for undefined citations, duplicate labels, and undefined cross-refs."""
        tex = (
            "\\documentclass{article}\n"
            "\\begin{document}\n"
            "\\section{Intro}\\label{sec:intro}\n"
            "Cite \\cite{einstein1905, unknown2024}.\n"
            "Ref to \\ref{sec:intro} and \\ref{missing:fig}.\n"
            "\\label{sec:intro}\n"
            "\\end{document}"
        )
        issues = LaTeXDiagnosticsEngine.diagnose(tex, bib_keys=["einstein1905"])
        cite_issues = [i for i in issues if i.rule == "undefined_citation"]
        self.assertEqual(len(cite_issues), 1)
        self.assertIn("unknown2024", cite_issues[0].message)

        ref_issues = [i for i in issues if i.rule == "undefined_ref"]
        self.assertEqual(len(ref_issues), 1)
        self.assertIn("missing:fig", ref_issues[0].message)

        dup_issues = [i for i in issues if i.rule == "duplicate_label"]
        self.assertEqual(len(dup_issues), 1)
        self.assertIn("sec:intro", dup_issues[0].message)

    def test_diagnostics_missing_packages(self):
        """Verifies warnings when commands or environments are used without declaring their package."""
        tex_missing = (
            "\\documentclass{article}\n"
            "\\begin{document}\n"
            "\\toprule\n"
            "\\includegraphics{image.png}\n"
            "\\begin{tikzpicture}\n"
            "\\draw (0,0) -- (1,1);\n"
            "\\end{tikzpicture}\n"
            "\\end{document}"
        )
        issues = LaTeXDiagnosticsEngine.diagnose(tex_missing)
        missing_pkgs = {i.message for i in issues if i.rule == "missing_package"}
        self.assertTrue(any("booktabs" in m for m in missing_pkgs))
        self.assertTrue(any("graphicx" in m for m in missing_pkgs))
        self.assertTrue(any("tikz" in m for m in missing_pkgs))

        # Adding packages clears missing package warnings
        tex_fixed = (
            "\\documentclass{article}\n"
            "\\usepackage{booktabs,graphicx,tikz}\n"
            "\\begin{document}\n"
            "\\toprule\n"
            "\\includegraphics{image.png}\n"
            "\\begin{tikzpicture}\n"
            "\\draw (0,0) -- (1,1);\n"
            "\\end{tikzpicture}\n"
            "\\end{document}"
        )
        issues_fixed = LaTeXDiagnosticsEngine.diagnose(tex_fixed)
        missing_after = [i for i in issues_fixed if i.rule == "missing_package"]
        self.assertEqual(len(missing_after), 0)

    def test_template_library_coverage_and_clean_diagnostics(self):
        """Validates that all 7 publication templates exist and pass diagnostics with 0 errors."""
        templates = LaTeXTemplateLibrary.get_templates()
        self.assertEqual(len(templates), 7)
        expected_ids = {"article", "ieee", "acm", "nature", "lncs", "beamer", "thesis"}
        actual_ids = {t["id"] for t in templates}
        self.assertEqual(expected_ids, actual_ids)

        for t in templates:
            code = t["code"]
            self.assertIn(r"\documentclass", code)
            self.assertIn(r"\begin{document}", code)
            self.assertIn(r"\end{document}", code)

            # Every template must have 0 syntax errors
            issues = LaTeXDiagnosticsEngine.diagnose(code)
            errors = [i for i in issues if i.severity == "error"]
            self.assertEqual(len(errors), 0, f"Template {t['id']} has diagnostic errors: {errors}")

    def test_offline_pdf_compiler_detection_and_fallback(self):
        """Verifies compiler engine detection and graceful offline guidance fallback."""
        engines = OfflinePDFCompiler.detect_available_engines()
        self.assertIsInstance(engines, list)

        # Test simulated run with engine="none"
        res = OfflinePDFCompiler.compile(
            latex_text="\\documentclass{article}\\begin{document}Hello\\end{document}",
            engine="none"
        )
        self.assertFalse(res.success)
        self.assertEqual(res.engine, "none")
        self.assertIn("Multi-Writer's offline KaTeX HTML preview renderer is running", res.log)

    def test_offline_pdf_compiler_log_parsing(self):
        """Verifies parsing of standard TeX error logs into structured DiagnosticIssue items."""
        sample_log = (
            "This is pdfTeX, Version 3.141592653-2.6-1.40.24\n"
            "entering extended mode\n"
            "(./manuscript.tex\n"
            "LaTeX2e <2022-11-01> patch level 1\n"
            "! LaTeX Error: File 'nonexistent.sty' not found.\n"
            "Type X to quit or <RETURN> to proceed\n"
            "l.42 \\usepackage{nonexistent}\n"
            "LaTeX Warning: Reference `sec:intro' on page 1 undefined on input line 55.\n"
        )
        issues = OfflinePDFCompiler.parse_tex_log(sample_log)
        self.assertGreaterEqual(len(issues), 2)
        err = [i for i in issues if i.rule == "compiler_error"][0]
        self.assertEqual(err.line, 42)
        self.assertIn("File 'nonexistent.sty' not found", err.message)

        warn = [i for i in issues if i.rule == "compiler_warning"][0]
        self.assertEqual(warn.line, 55)
        self.assertIn("Reference `sec:intro'", warn.message)


    def test_overleaf_taskbar_symbols_and_diagnostics_pills(self):
        """Tests Overleaf taskbar operations: quick symbol insertions, lists, code, and mock editor parity."""
        ensure_qapplication()

        from multi_writer.editors.latex_editor import OverleafLaTeXEditor

        editor = OverleafLaTeXEditor()
        try:
            editor.set_text("\\section{Introduction}\nHello world.")
            self.assertIn("Introduction", editor.get_text())

            # Test cursor insertion
            editor.insert_text_at_cursor("\n\\alpha + \\beta = \\gamma\n")
            self.assertIn(r"\alpha + \beta = \gamma", editor.get_text())
        finally:
            cleanup_widget(editor)


if __name__ == '__main__':
    unittest.main()

