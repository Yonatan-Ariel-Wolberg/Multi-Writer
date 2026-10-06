"""
Comprehensive Test Suite for Multi-Writer's Dedicated LaTeX Editor Module.
Tests:
- LaTeXPreambleManager (preamble generation, Overleaf libraries, wrapping & extracting)
- TableCorrectionEngine (balancing delimiters, row terminators, booktabs, Markdown & CSV conversion, grid templates)
- FigureGenerator (figures, subfigures, placement, labels)
- Two-way interaction between Markdown and LaTeX editor modules
"""

import unittest
from multi_writer.editors.latex_editor import (
    LaTeXPreambleManager,
    TableCorrectionEngine,
    FigureGenerator
)
from multi_writer.export.exporter import ManuscriptExporter


class TestLaTeXEditorModule(unittest.TestCase):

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


if __name__ == '__main__':
    unittest.main()
