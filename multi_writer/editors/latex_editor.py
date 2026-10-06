"""
Dedicated Offline Overleaf-Compatible LaTeX Editor Module for Multi-Writer.
Features:
- Preamble Manager with standard Overleaf libraries (amsmath, booktabs, graphicx, hyperref, tikz, etc.)
- Customizable LaTeX styling, syntax highlighting, and formatting toolbars
- Image insertion and figure/subfigure generator
- Table creation and publication-grade table correction engine (booktabs, column alignment, Markdown/CSV to LaTeX)
- Two-way interaction and synchronization with Markdown Editor
"""

import os
import re
from typing import Optional, Dict, List, Any, Tuple


class LaTeXPreambleManager:
    """Manages LaTeX document preambles, libraries, and class configurations."""

    STANDARD_PACKAGES = [
        "utf8 inputenc",
        "amsmath,amsfonts,amssymb,mathtools",
        "graphicx",
        "hyperref",
        "booktabs",
        "cite",
        "xcolor",
        "geometry",
        "float",
        "caption",
        "subcaption",
        "array",
        "tabularx",
        "listings",
        "tikz",
        "microtype",
        "enumitem",
        "setspace",
    ]

    DOCUMENT_CLASSES = ["article", "report", "book", "letter", "beamer"]

    @classmethod
    def get_default_preamble(cls, title: str = "Manuscript", author: str = "Author",
                             doc_class: str = "article", font_size: str = "11pt",
                             paper: str = "a4paper", margins: str = "1in",
                             line_spacing: str = "singlespacing") -> str:
        lines = [
            f"\\documentclass[{font_size},{paper}]{{{doc_class}}}",
            "\\usepackage[utf8]{inputenc}",
            "\\usepackage{amsmath,amsfonts,amssymb,mathtools}",
            "\\usepackage{graphicx}",
            "\\usepackage{hyperref}",
            "\\usepackage{booktabs}",
            "\\usepackage{cite}",
            "\\usepackage{xcolor}",
            f"\\usepackage[margin={margins}]{{geometry}}",
            "\\usepackage{float}",
            "\\usepackage{caption}",
            "\\usepackage{subcaption}",
            "\\usepackage{array}",
            "\\usepackage{tabularx}",
            "\\usepackage{listings}",
            "\\usepackage{tikz}",
            "\\usepackage{microtype}",
            "\\usepackage{enumitem}",
            "\\usepackage{setspace}",
            f"\\{line_spacing}",
            "",
            f"\\title{{{title}}}",
            f"\\author{{{author}}}",
            "\\date{\\today}",
            "",
            "\\begin{document}",
            "\\maketitle",
            ""
        ]
        return "\n".join(lines)

    @classmethod
    def wrap_body(cls, body_content: str, title: str = "Manuscript", author: str = "Author",
                  doc_class: str = "article", font_size: str = "11pt", paper: str = "a4paper",
                  margins: str = "1in", bib_file: Optional[str] = "references.bib") -> str:
        """Wraps document body into a complete compile-ready Overleaf document."""
        preamble = cls.get_default_preamble(title=title, author=author, doc_class=doc_class,
                                            font_size=font_size, paper=paper, margins=margins)
        lines = [preamble, body_content.strip()]
        if bib_file:
            bib_stem = os.path.splitext(bib_file)[0]
            lines.extend([
                "",
                "\\bibliographystyle{plain}",
                f"\\bibliography{{{bib_stem}}}"
            ])
        lines.append("\n\\end{document}\n")
        return "\n".join(lines)

    @classmethod
    def extract_body(cls, full_tex: str) -> str:
        """Extracts document body text between \\begin{document} and \\end{document}."""
        m = re.search(r'\\begin\{document\}(.*?)\\end\{document\}', full_tex, flags=re.DOTALL)
        if m:
            body = m.group(1)
            # Remove maketitle
            body = re.sub(r'\\maketitle\s*', '', body)
            # Remove bibliography commands
            body = re.sub(r'\\bibliographystyle\{[^}]+\}\s*', '', body)
            body = re.sub(r'\\bibliography\{[^}]+\}\s*', '', body)
            return body.strip()
        return full_tex.strip()

    @classmethod
    def update_preamble(cls, full_tex: str, title: Optional[str] = None,
                        author: Optional[str] = None, doc_class: Optional[str] = None) -> str:
        """Updates document title, author, or class in existing LaTeX content."""
        tex = full_tex
        if title:
            if re.search(r'\\title\{[^}]*\}', tex):
                tex = re.sub(r'\\title\{[^}]*\}', lambda m: f"\\title{{{title}}}", tex, count=1)
            else:
                tex = f"\\title{{{title}}}\n" + tex
        if author:
            if re.search(r'\\author\{[^}]*\}', tex):
                tex = re.sub(r'\\author\{[^}]*\}', lambda m: f"\\author{{{author}}}", tex, count=1)
            else:
                tex = f"\\author{{{author}}}\n" + tex
        if doc_class:
            tex = re.sub(
                r'\\documentclass(\[[^\]]*\])?\{[^}]+\}',
                lambda m: f"\\documentclass{m.group(1) or ''}{{{doc_class}}}",
                tex, count=1
            )
        return tex


class TableCorrectionEngine:
    """
    Engine for creating, correcting, and normalizing publication-grade LaTeX tables.
    Fixes malformed tables, missing row terminators, unbalanced column delimiters,
    and converts Markdown/CSV tables into publication-grade booktabs LaTeX code.
    """

    @classmethod
    def correct_table(cls, raw_latex: str, use_booktabs: bool = True,
                      caption: Optional[str] = None, label: Optional[str] = None) -> str:
        """
        Corrects and standardizes a LaTeX tabular/table environment:
        1. Balances '&' alignment delimiters across all rows.
        2. Fixes missing '\\\\' line breaks.
        3. Normalizes column specifiers (e.g. 'c c c').
        4. Injects publication-grade \\toprule, \\midrule, and \\bottomrule.
        5. Wraps in standard table environment with caption and label if needed.
        """
        text = raw_latex.strip()

        # Extract caption and label if present
        m_cap = re.search(r'\\caption\{([^}]+)\}', text)
        if m_cap and not caption:
            caption = m_cap.group(1)
        m_lbl = re.search(r'\\label\{([^}]+)\}', text)
        if m_lbl and not label:
            label = m_lbl.group(1)

        # Extract content inside tabular
        m_tab = re.search(r'\\begin\{tabular\}\s*\{([^}]+)\}(.*?)\\end\{tabular\}', text, flags=re.DOTALL)
        if m_tab:
            col_spec = m_tab.group(1).strip()
            tab_body = m_tab.group(2).strip()
        else:
            # Table fragment without tabular wrapper
            col_spec = ""
            tab_body = text

        # Clean rules to reapply cleanly
        cleaned_body = re.sub(r'\\(toprule|midrule|bottomrule|hline)\s*', '', tab_body)

        # Split into raw lines / rows
        raw_rows = [r.strip() for r in re.split(r'\\\\', cleaned_body) if r.strip()]
        if not raw_rows:
            return raw_latex

        # Parse cells in each row
        parsed_rows = []
        max_cols = 1
        for r in raw_rows:
            cells = [c.strip() for c in r.split('&')]
            max_cols = max(max_cols, len(cells))
            parsed_rows.append(cells)

        # Rebalance rows so each has exactly max_cols cells
        balanced_rows = []
        for cells in parsed_rows:
            while len(cells) < max_cols:
                cells.append("")
            balanced_rows.append(cells)

        # Derive / correct column specifier
        if not col_spec or len(re.findall(r'[lcrpmb]', col_spec)) != max_cols:
            col_spec = " ".join(["c"] * max_cols)

        # Format rows cleanly
        formatted_rows = []
        for i, cells in enumerate(balanced_rows):
            row_str = " & ".join(cells) + " \\\\"
            formatted_rows.append(f"  {row_str}")

        lines = [
            "\\begin{table}[htbp]",
            "  \\centering"
        ]
        if caption:
            lines.append(f"  \\caption{{{caption}}}")
        if label:
            lines.append(f"  \\label{{{label}}}")

        lines.append(f"  \\begin{{tabular}}{{{col_spec}}}")
        if use_booktabs:
            lines.append("    \\toprule")
            if formatted_rows:
                lines.append(f"  {formatted_rows[0].strip()}")
                lines.append("    \\midrule")
                for r in formatted_rows[1:]:
                    lines.append(f"  {r.strip()}")
            lines.append("    \\bottomrule")
        else:
            lines.append("    \\hline")
            for r in formatted_rows:
                lines.append(f"  {r.strip()}")
                lines.append("    \\hline")

        lines.append("  \\end{tabular}")
        lines.append("\\end{table}")

        return "\n".join(lines)

    @classmethod
    def convert_markdown_table_to_latex(cls, md_table: str, use_booktabs: bool = True,
                                        caption: str = "Summary Table", label: str = "tab:summary") -> str:
        """Converts a Markdown pipe table into publication-grade LaTeX."""
        lines = [l.strip() for l in md_table.strip().split("\n") if l.strip()]
        if not lines:
            return ""

        header_cells = []
        alignments = []
        data_rows = []

        for i, line in enumerate(lines):
            if not line.startswith("|") and "|" not in line:
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]

            if i == 0:
                header_cells = cells
            elif i == 1 and all(set(c).issubset({"-", ":", " "}) for c in cells):
                for c in cells:
                    s = c.strip()
                    if s.startswith(":") and s.endswith(":"):
                        alignments.append("c")
                    elif s.endswith(":"):
                        alignments.append("r")
                    else:
                        alignments.append("l")
            else:
                data_rows.append(cells)

        num_cols = len(header_cells)
        if num_cols == 0 and data_rows:
            num_cols = len(data_rows[0])
            header_cells = [f"Col {j+1}" for j in range(num_cols)]

        if not alignments:
            alignments = ["l"] * num_cols
        while len(alignments) < num_cols:
            alignments.append("c")

        col_spec = " ".join(alignments[:num_cols])

        out = [
            "\\begin{table}[htbp]",
            "  \\centering",
            f"  \\caption{{{caption}}}",
            f"  \\label{{{label}}}",
            f"  \\begin{{tabular}}{{{col_spec}}}"
        ]

        if use_booktabs:
            out.append("    \\toprule")
            out.append(f"    {' & '.join(header_cells)} \\\\")
            out.append("    \\midrule")
            for row in data_rows:
                while len(row) < num_cols:
                    row.append("")
                out.append(f"    {' & '.join(row[:num_cols])} \\\\")
            out.append("    \\bottomrule")
        else:
            out.append("    \\hline")
            out.append(f"    {' & '.join(header_cells)} \\\\")
            out.append("    \\hline")
            for row in data_rows:
                while len(row) < num_cols:
                    row.append("")
                out.append(f"    {' & '.join(row[:num_cols])} \\\\")
            out.append("    \\hline")

        out.append("  \\end{tabular}")
        out.append("\\end{table}")

        return "\n".join(out)

    @classmethod
    def convert_csv_to_latex(cls, csv_text: str, delimiter: str = ",",
                             use_booktabs: bool = True, caption: str = "Data Table",
                             label: str = "tab:data") -> str:
        """Converts raw CSV or TSV data into publication-ready LaTeX table."""
        lines = [l.strip() for l in csv_text.strip().split("\n") if l.strip()]
        if not lines:
            return ""

        rows = []
        max_cols = 1
        for line in lines:
            cells = [c.strip().strip('"') for c in line.split(delimiter)]
            max_cols = max(max_cols, len(cells))
            rows.append(cells)

        header = rows[0]
        data = rows[1:] if len(rows) > 1 else []

        col_spec = " ".join(["l"] + ["c"] * (max_cols - 1))
        out = [
            "\\begin{table}[htbp]",
            "  \\centering",
            f"  \\caption{{{caption}}}",
            f"  \\label{{{label}}}",
            f"  \\begin{{tabular}}{{{col_spec}}}"
        ]

        if use_booktabs:
            out.append("    \\toprule")
            while len(header) < max_cols: header.append("")
            out.append(f"    {' & '.join(header[:max_cols])} \\\\")
            out.append("    \\midrule")
            for r in data:
                while len(r) < max_cols: r.append("")
                out.append(f"    {' & '.join(r[:max_cols])} \\\\")
            out.append("    \\bottomrule")
        else:
            out.append("    \\hline")
            while len(header) < max_cols: header.append("")
            out.append(f"    {' & '.join(header[:max_cols])} \\\\")
            out.append("    \\hline")
            for r in data:
                while len(r) < max_cols: r.append("")
                out.append(f"    {' & '.join(r[:max_cols])} \\\\")
            out.append("    \\hline")

        out.append("  \\end{tabular}")
        out.append("\\end{table}")

        return "\n".join(out)

    @classmethod
    def generate_blank_table(cls, rows: int = 3, cols: int = 3,
                             headers: Optional[List[str]] = None,
                             use_booktabs: bool = True,
                             caption: str = "Summary of Results",
                             label: str = "tab:results") -> str:
        """Generates an empty template table with the specified row and column counts."""
        if not headers:
            headers = [f"Header {i+1}" for i in range(cols)]
        while len(headers) < cols:
            headers.append(f"Header {len(headers)+1}")
        headers = headers[:cols]

        col_spec = " ".join(["c"] * cols)
        lines = [
            "\\begin{table}[htbp]",
            "  \\centering",
            f"  \\caption{{{caption}}}",
            f"  \\label{{{label}}}",
            f"  \\begin{{tabular}}{{{col_spec}}}"
        ]
        if use_booktabs:
            lines.append("    \\toprule")
            lines.append(f"    {' & '.join(headers)} \\\\")
            lines.append("    \\midrule")
            for r in range(rows):
                row_cells = [f"Data ({r+1},{c+1})" for c in range(cols)]
                lines.append(f"    {' & '.join(row_cells)} \\\\")
            lines.append("    \\bottomrule")
        else:
            lines.append("    \\hline")
            lines.append(f"    {' & '.join(headers)} \\\\")
            lines.append("    \\hline")
            for r in range(rows):
                row_cells = [f"Data ({r+1},{c+1})" for c in range(cols)]
                lines.append(f"    {' & '.join(row_cells)} \\\\")
            lines.append("    \\hline")
        lines.append("  \\end{tabular}")
        lines.append("\\end{table}")
        return "\n".join(lines)


class FigureGenerator:
    """Generates standard Overleaf figures and subfigures with captions, placement, and labels."""

    @classmethod
    def generate_figure(cls, filepath: str, caption: str = "Figure description",
                        label: str = "fig:example", width: str = r"0.8\linewidth",
                        placement: str = "htbp", centering: bool = True) -> str:
        filename = os.path.basename(filepath)
        center_cmd = "  \\centering\n" if centering else ""
        return (
            f"\\begin{{figure}}[{placement}]\n"
            f"{center_cmd}"
            f"  \\includegraphics[width={width}]{{{filename}}}\n"
            f"  \\caption{{{caption}}}\n"
            f"  \\label{{{label}}}\n"
            f"\\end{{figure}}"
        )

    @classmethod
    def generate_subfigures(cls, subfigures: List[Dict[str, str]],
                            main_caption: str = "Composite Figure",
                            main_label: str = "fig:composite",
                            placement: str = "htbp") -> str:
        """
        Creates composite figure with multiple subfigures using subcaption package.
        Each entry in subfigures: {'file': '...', 'caption': '...', 'label': '...', 'width': '0.45\\linewidth'}
        """
        lines = [
            f"\\begin{{figure}}[{placement}]",
            "  \\centering"
        ]
        for sub in subfigures:
            w = sub.get("width", r"0.48\linewidth")
            fn = os.path.basename(sub.get("file", "image.png"))
            cap = sub.get("caption", "Subfigure")
            lbl = sub.get("label", "fig:sub")
            lines.extend([
                f"  \\begin{{subfigure}}{{{w}}}",
                "    \\centering",
                f"    \\includegraphics[width=\\linewidth]{{{fn}}}",
                f"    \\caption{{{cap}}}",
                f"    \\label{{{lbl}}}",
                "  \\end{subfigure}\\hfill"
            ])

        lines.extend([
            f"  \\caption{{{main_caption}}}",
            f"  \\label{{{main_label}}}",
            "\\end{figure}"
        ])
        return "\n".join(lines)


# GUI Components (PyQt6-dependent)
try:
    from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPlainTextEdit,
                                 QPushButton, QSplitter, QLabel, QComboBox,
                                 QTextBrowser, QDialog, QFormLayout, QLineEdit,
                                 QFileDialog, QMessageBox, QCheckBox, QSpinBox,
                                 QTabWidget, QMenu)
    from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QRegularExpression
    from PyQt6.QtGui import (QFont, QTextCursor, QSyntaxHighlighter,
                             QTextCharFormat, QColor, QAction)
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False


if PYQT_AVAILABLE:
    class LaTeXSyntaxHighlighter(QSyntaxHighlighter):
        """Overleaf-style syntax highlighter for LaTeX source documents."""

        def __init__(self, document, dark: bool = True):
            super().__init__(document)
            self.dark = dark
            self._init_rules()

        def _init_rules(self):
            self.rules = []

            # 1. Commands: \section, \documentclass, etc.
            fmt_cmd = QTextCharFormat()
            fmt_cmd.setForeground(QColor("#38bdf8" if self.dark else "#0284c7"))
            fmt_cmd.setFontWeight(QFont.Weight.Bold)
            self.rules.append((QRegularExpression(r'\\[a-zA-Z]+'), fmt_cmd))

            # 2. Environments: \begin{...}, \end{...}
            fmt_env = QTextCharFormat()
            fmt_env.setForeground(QColor("#c084fc" if self.dark else "#9333ea"))
            fmt_env.setFontWeight(QFont.Weight.Bold)
            self.rules.append((QRegularExpression(r'\\(begin|end)\{[^}]+\}'), fmt_env))

            # 3. Math: $ ... $, $$ ... $$, \[ ... \]
            fmt_math = QTextCharFormat()
            fmt_math.setForeground(QColor("#34d399" if self.dark else "#059669"))
            self.rules.append((QRegularExpression(r'\$[^\$\n]*\$'), fmt_math))
            self.rules.append((QRegularExpression(r'\$\$.*?\$\$'), fmt_math))
            self.rules.append((QRegularExpression(r'\\\[.*?\\\]'), fmt_math))

            # 4. Braces & arguments: {...}
            fmt_arg = QTextCharFormat()
            fmt_arg.setForeground(QColor("#fbbf24" if self.dark else "#d97706"))
            self.rules.append((QRegularExpression(r'\{[^}]*\}'), fmt_arg))

            # 5. Options: [...]
            fmt_opt = QTextCharFormat()
            fmt_opt.setForeground(QColor("#f472b6" if self.dark else "#db2777"))
            self.rules.append((QRegularExpression(r'\[[^\]]*\]'), fmt_opt))

            # 6. Comments: % ...
            fmt_comm = QTextCharFormat()
            fmt_comm.setForeground(QColor("#64748b" if self.dark else "#94a3b8"))
            fmt_comm.setFontItalic(True)
            self.rules.append((QRegularExpression(r'%[^\n]*'), fmt_comm))

        def highlightBlock(self, text: str):
            for pattern, fmt in self.rules:
                match_iter = pattern.globalMatch(text)
                while match_iter.hasNext():
                    match = match_iter.next()
                    self.setFormat(match.capturedStart(), match.capturedLength(), fmt)


    class FigureDialog(QDialog):
        """Interactive Figure & Subfigure creation dialog with placement, width, and labels."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setWindowTitle("Insert Overleaf Figure / Subfigures")
            self.resize(520, 380)

            layout = QVBoxLayout(self)

            self.tab_widget = QTabWidget()

            # Tab 1: Single Figure
            tab_single = QWidget()
            form_single = QFormLayout(tab_single)

            path_row = QHBoxLayout()
            self.in_path = QLineEdit()
            self.in_path.setPlaceholderText("image.png or figures/chart.pdf")
            btn_browse = QPushButton("Browse...")
            btn_browse.clicked.connect(self._browse_image)
            path_row.addWidget(self.in_path)
            path_row.addWidget(btn_browse)
            form_single.addRow("Image File:", path_row)

            self.in_caption = QLineEdit("Experimental results and comparison")
            form_single.addRow("Caption:", self.in_caption)

            self.in_label = QLineEdit("fig:results")
            form_single.addRow("Label:", self.in_label)

            self.cb_width = QComboBox()
            self.cb_width.addItems([r"0.8\linewidth", r"1.0\textwidth", r"0.5\linewidth", r"10cm", r"6cm"])
            self.cb_width.setEditable(True)
            form_single.addRow("Width:", self.cb_width)

            self.cb_placement = QComboBox()
            self.cb_placement.addItems(["htbp", "h!", "t", "b", "p"])
            form_single.addRow("Placement:", self.cb_placement)

            self.chk_center = QCheckBox("Center Figure (\\centering)")
            self.chk_center.setChecked(True)
            form_single.addRow("", self.chk_center)

            self.tab_widget.addTab(tab_single, "🖼️ Single Figure")

            # Tab 2: Composite Subfigures
            tab_sub = QWidget()
            form_sub = QFormLayout(tab_sub)

            self.in_sub_cap = QLineEdit("Comparative Analysis Across Systems")
            form_sub.addRow("Main Caption:", self.in_sub_cap)
            self.in_sub_lbl = QLineEdit("fig:comparison")
            form_sub.addRow("Main Label:", self.in_sub_lbl)

            self.in_sub1_file = QLineEdit("subfig_a.png")
            form_sub.addRow("Subfigure 1 File:", self.in_sub1_file)
            self.in_sub1_cap = QLineEdit("Baseline Model")
            form_sub.addRow("Subfigure 1 Cap:", self.in_sub1_cap)
            self.in_sub1_lbl = QLineEdit("fig:sub_baseline")
            form_sub.addRow("Subfigure 1 Label:", self.in_sub1_lbl)

            self.in_sub2_file = QLineEdit("subfig_b.png")
            form_sub.addRow("Subfigure 2 File:", self.in_sub2_file)
            self.in_sub2_cap = QLineEdit("Proposed Architecture")
            form_sub.addRow("Subfigure 2 Cap:", self.in_sub2_cap)
            self.in_sub2_lbl = QLineEdit("fig:sub_proposed")
            form_sub.addRow("Subfigure 2 Label:", self.in_sub2_lbl)

            self.tab_widget.addTab(tab_sub, "👥 Composite Subfigures (Side-by-Side)")

            layout.addWidget(self.tab_widget)

            btn_box = QHBoxLayout()
            self.btn_insert = QPushButton("Insert Figure")
            self.btn_insert.clicked.connect(self.accept)
            self.btn_cancel = QPushButton("Cancel")
            self.btn_cancel.clicked.connect(self.reject)
            btn_box.addStretch()
            btn_box.addWidget(self.btn_cancel)
            btn_box.addWidget(self.btn_insert)
            layout.addLayout(btn_box)

        def _browse_image(self):
            path, _ = QFileDialog.getOpenFileName(
                self, "Select Image File", "",
                "Images (*.png *.jpg *.jpeg *.pdf *.eps *.svg);;All Files (*)"
            )
            if path:
                self.in_path.setText(os.path.basename(path))
                stem = os.path.splitext(os.path.basename(path))[0]
                self.in_label.setText(f"fig:{stem.lower()}")

        def get_latex_code(self) -> str:
            if self.tab_widget.currentIndex() == 1:
                # Subfigures mode
                subs = [
                    {
                        "file": self.in_sub1_file.text().strip() or "sub1.png",
                        "caption": self.in_sub1_cap.text().strip() or "Subfigure A",
                        "label": self.in_sub1_lbl.text().strip() or "fig:sub_a",
                        "width": r"0.48\linewidth"
                    },
                    {
                        "file": self.in_sub2_file.text().strip() or "sub2.png",
                        "caption": self.in_sub2_cap.text().strip() or "Subfigure B",
                        "label": self.in_sub2_lbl.text().strip() or "fig:sub_b",
                        "width": r"0.48\linewidth"
                    }
                ]
                return FigureGenerator.generate_subfigures(
                    subfigures=subs,
                    main_caption=self.in_sub_cap.text().strip() or "Composite Figure",
                    main_label=self.in_sub_lbl.text().strip() or "fig:composite"
                )
            else:
                return FigureGenerator.generate_figure(
                    filepath=self.in_path.text().strip() or "image.png",
                    caption=self.in_caption.text().strip() or "Figure description",
                    label=self.in_label.text().strip() or "fig:example",
                    width=self.cb_width.currentText().strip() or r"0.8\linewidth",
                    placement=self.cb_placement.currentText().strip() or "htbp",
                    centering=self.chk_center.isChecked()
                )


    class TableCorrectionDialog(QDialog):
        """Interactive Table Creation & Correction Dialog."""

        def __init__(self, initial_text: str = "", parent=None):
            super().__init__(parent)
            self.setWindowTitle("LaTeX Table Tool & Publication Corrector")
            self.resize(640, 520)

            layout = QVBoxLayout(self)

            layout.addWidget(QLabel("<b>Input LaTeX, Markdown, or CSV Table:</b>"))
            self.txt_input = QPlainTextEdit()
            self.txt_input.setPlaceholderText(
                "Paste malformed LaTeX table, Markdown (| a | b |), or CSV to format and standardize..."
            )
            if initial_text:
                self.txt_input.setPlainText(initial_text)
            layout.addWidget(self.txt_input)

            form = QFormLayout()
            self.in_caption = QLineEdit("Summary of Experimental Results")
            form.addRow("Caption:", self.in_caption)
            self.in_label = QLineEdit("tab:results")
            form.addRow("Label:", self.in_label)

            self.chk_booktabs = QCheckBox("Use Publication Booktabs (\\toprule, \\midrule, \\bottomrule)")
            self.chk_booktabs.setChecked(True)
            form.addRow("", self.chk_booktabs)
            layout.addLayout(form)

            # Actions Row 1
            btn_row = QHBoxLayout()
            btn_correct = QPushButton("⚡ Auto-Correct / Standardize Table")
            btn_correct.clicked.connect(self._run_correction)

            btn_template = QPushButton("▦ 3x3 Template")
            btn_template.clicked.connect(self._insert_template)

            lbl_grid = QLabel("New Grid:")
            self.spin_rows = QSpinBox()
            self.spin_rows.setRange(1, 20)
            self.spin_rows.setValue(3)
            self.spin_rows.setPrefix("Rows: ")

            self.spin_cols = QSpinBox()
            self.spin_cols.setRange(1, 15)
            self.spin_cols.setValue(3)
            self.spin_cols.setPrefix("Cols: ")

            btn_grid = QPushButton("Create Grid")
            btn_grid.clicked.connect(self._generate_custom_grid)

            btn_row.addWidget(btn_correct)
            btn_row.addWidget(btn_template)
            btn_row.addWidget(lbl_grid)
            btn_row.addWidget(self.spin_rows)
            btn_row.addWidget(self.spin_cols)
            btn_row.addWidget(btn_grid)
            btn_row.addStretch()
            layout.addLayout(btn_row)

            # Dialog action buttons
            btn_box = QHBoxLayout()
            self.btn_insert = QPushButton("Insert Table into Manuscript")
            self.btn_insert.clicked.connect(self.accept)
            self.btn_cancel = QPushButton("Cancel")
            self.btn_cancel.clicked.connect(self.reject)
            btn_box.addStretch()
            btn_box.addWidget(self.btn_cancel)
            btn_box.addWidget(self.btn_insert)
            layout.addLayout(btn_box)

        def _insert_template(self):
            template = (
                "Metric & Baseline & Proposed \\\\\n"
                "Accuracy & 84.2\\% & 96.5\\% \\\\\n"
                "Speed (ms) & 120 & 45 \\\\\n"
                "F1 Score & 0.82 & 0.95 \\\\"
            )
            self.txt_input.setPlainText(template)
            self._run_correction()

        def _generate_custom_grid(self):
            rows = self.spin_rows.value()
            cols = self.spin_cols.value()
            cap = self.in_caption.text().strip() or "Table"
            lbl = self.in_label.text().strip() or "tab:data"
            use_bt = self.chk_booktabs.isChecked()
            tbl = TableCorrectionEngine.generate_blank_table(
                rows=rows, cols=cols, use_booktabs=use_bt, caption=cap, label=lbl
            )
            self.txt_input.setPlainText(tbl)

        def _run_correction(self):
            raw = self.txt_input.toPlainText().strip()
            if not raw:
                return

            cap = self.in_caption.text().strip() or "Table"
            lbl = self.in_label.text().strip() or "tab:data"
            use_bt = self.chk_booktabs.isChecked()

            # Check if Markdown table
            if "|" in raw and any(line.strip().startswith("|") for line in raw.split("\n")):
                corrected = TableCorrectionEngine.convert_markdown_table_to_latex(
                    raw, use_booktabs=use_bt, caption=cap, label=lbl
                )
            elif "," in raw and "\\begin" not in raw and "&" not in raw:
                corrected = TableCorrectionEngine.convert_csv_to_latex(
                    raw, delimiter=",", use_booktabs=use_bt, caption=cap, label=lbl
                )
            else:
                corrected = TableCorrectionEngine.correct_table(
                    raw, use_booktabs=use_bt, caption=cap, label=lbl
                )

            self.txt_input.setPlainText(corrected)

        def get_latex_code(self) -> str:
            text = self.txt_input.toPlainText().strip()
            if "\\begin{tabular}" not in text and "\\begin{table}" not in text:
                self._run_correction()
                return self.txt_input.toPlainText().strip()
            return text


    class DocumentSettingsDialog(QDialog):
        """Overleaf Document Settings & Custom Preamble Configuration Dialog."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setWindowTitle("Overleaf Document Setup & Libraries")
            self.resize(460, 380)

            layout = QVBoxLayout(self)
            form = QFormLayout()

            self.in_title = QLineEdit("Academic Manuscript")
            form.addRow("Document Title:", self.in_title)

            self.in_author = QLineEdit("Author Name")
            form.addRow("Author(s):", self.in_author)

            self.cb_class = QComboBox()
            self.cb_class.addItems(["article", "report", "book", "beamer", "letter"])
            form.addRow("Document Class:", self.cb_class)

            self.cb_font = QComboBox()
            self.cb_font.addItems(["11pt", "10pt", "12pt"])
            form.addRow("Base Font Size:", self.cb_font)

            self.cb_paper = QComboBox()
            self.cb_paper.addItems(["a4paper", "letterpaper"])
            form.addRow("Paper Size:", self.cb_paper)

            self.cb_margin = QComboBox()
            self.cb_margin.addItems(["1in", "0.75in", "2cm", "2.5cm"])
            self.cb_margin.setEditable(True)
            form.addRow("Margins (Geometry):", self.cb_margin)

            self.cb_spacing = QComboBox()
            self.cb_spacing.addItems(["singlespacing", "onehalfspacing", "doublespacing"])
            form.addRow("Line Spacing:", self.cb_spacing)

            self.cb_bibstyle = QComboBox()
            self.cb_bibstyle.addItems(["plain", "alpha", "unsrt", "IEEEtran", "apalike"])
            form.addRow("BibTeX Style:", self.cb_bibstyle)

            layout.addLayout(form)

            btn_box = QHBoxLayout()
            self.btn_apply = QPushButton("Apply to Manuscript")
            self.btn_apply.clicked.connect(self.accept)
            self.btn_cancel = QPushButton("Cancel")
            self.btn_cancel.clicked.connect(self.reject)
            btn_box.addStretch()
            btn_box.addWidget(self.btn_cancel)
            btn_box.addWidget(self.btn_apply)
            layout.addLayout(btn_box)

        def get_preamble(self) -> str:
            return LaTeXPreambleManager.get_default_preamble(
                title=self.in_title.text().strip() or "Manuscript",
                author=self.in_author.text().strip() or "Author",
                doc_class=self.cb_class.currentText(),
                font_size=self.cb_font.currentText(),
                paper=self.cb_paper.currentText(),
                margins=self.cb_margin.currentText(),
                line_spacing=self.cb_spacing.currentText()
            )


    class OverleafLaTeXEditor(QWidget):
        """
        Dedicated Offline LaTeX Editor with full Overleaf-style toolbars, syntax highlighting,
        live split preview, figure/table builders, math helpers, and Markdown bidirectional bridging.
        """
        text_changed = pyqtSignal()
        send_to_markdown = pyqtSignal(str)
        request_citation_picker = pyqtSignal()

        def __init__(self, parent=None):
            super().__init__(parent)
            self.view_mode = "split"
            self.references_dict: Dict[str, str] = {}

            layout = QVBoxLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)

            # Top Formatting Toolbar
            self.toolbar = QHBoxLayout()
            self.toolbar.setContentsMargins(4, 4, 4, 4)

            # Sections dropdown
            self.cb_structure = QComboBox()
            self.cb_structure.addItems([
                "Insert Structure...",
                "Section (\\section)",
                "Subsection (\\subsection)",
                "Subsubsection (\\subsubsection)",
                "Paragraph (\\paragraph)",
                "Chapter (\\chapter)",
                "Appendix (\\appendix)"
            ])
            self.cb_structure.activated.connect(self._insert_structure)

            # Text styling buttons
            btn_bold = QPushButton("𝐁")
            btn_bold.setToolTip("Bold (\\textbf{...})")
            btn_bold.clicked.connect(lambda: self._wrap_selection(r"\textbf{", "}"))

            btn_italic = QPushButton("𝐼")
            btn_italic.setToolTip("Italic (\\textit{...})")
            btn_italic.clicked.connect(lambda: self._wrap_selection(r"\textit{", "}"))

            btn_underline = QPushButton("U̲")
            btn_underline.setToolTip("Underline (\\underline{...})")
            btn_underline.clicked.connect(lambda: self._wrap_selection(r"\underline{", "}"))

            btn_code = QPushButton("texttt")
            btn_code.setToolTip("Monospace (\\texttt{...})")
            btn_code.clicked.connect(lambda: self._wrap_selection(r"\texttt{", "}"))

            # Math buttons
            btn_inline_math = QPushButton("$...$")
            btn_inline_math.setToolTip("Inline Math ($...$)")
            btn_inline_math.clicked.connect(lambda: self._wrap_selection("$", "$"))

            btn_disp_math = QPushButton("\\[ \\]")
            btn_disp_math.setToolTip("Display Math (\\[...\\])")
            btn_disp_math.clicked.connect(self._insert_display_math)

            btn_eq_env = QPushButton("∑ Eq")
            btn_eq_env.setToolTip("Equation Environment (\\begin{equation})")
            btn_eq_env.clicked.connect(self._insert_equation_env)

            # Math tools dropdown
            self.cb_math = QComboBox()
            self.cb_math.addItems([
                "∑ Math Tools...",
                "Fraction (\\frac{a}{b})",
                "Square Root (\\sqrt{x})",
                "Integral (\\int_a^b)",
                "Summation (\\sum_i^n)",
                "Matrix (pmatrix)",
                "Matrix (bmatrix)",
                "Cases (\\begin{cases})",
                "Align (\\begin{align})"
            ])
            self.cb_math.activated.connect(self._insert_math_tool)

            # Figures & Tables
            btn_fig = QPushButton("🖼️ Figure")
            btn_fig.setToolTip("Insert Overleaf Figure / Subfigures")
            btn_fig.clicked.connect(self._show_figure_dialog)

            btn_table = QPushButton("▦ Table")
            btn_table.setToolTip("Create or Correct LaTeX Table")
            btn_table.clicked.connect(self._show_table_dialog)

            btn_cite = QPushButton("📎 \\cite")
            btn_cite.setToolTip("Insert Citation (\\cite{key})")
            btn_cite.clicked.connect(self.request_citation_picker.emit)

            # Overleaf Document Setup
            btn_settings = QPushButton("⚙️ Setup")
            btn_settings.setToolTip("Configure Overleaf Document Class, Packages & Margins")
            btn_settings.clicked.connect(self._show_document_settings)

            # Markdown conversion
            btn_to_md = QPushButton("📝 Convert to Markdown")
            btn_to_md.setToolTip("Convert this LaTeX document to Markdown and open in Markdown Editor")
            btn_to_md.clicked.connect(self._emit_send_to_markdown)

            self.cb_view = QComboBox()
            self.cb_view.addItems(["Split View (Overleaf)", "LaTeX Code Only", "Preview Only"])
            self.cb_view.currentTextChanged.connect(self._on_view_changed)

            self.toolbar.addWidget(self.cb_structure)
            self.toolbar.addWidget(btn_bold)
            self.toolbar.addWidget(btn_italic)
            self.toolbar.addWidget(btn_underline)
            self.toolbar.addWidget(btn_code)
            self.toolbar.addWidget(btn_inline_math)
            self.toolbar.addWidget(btn_disp_math)
            self.toolbar.addWidget(btn_eq_env)
            self.toolbar.addWidget(self.cb_math)
            self.toolbar.addWidget(btn_fig)
            self.toolbar.addWidget(btn_table)
            self.toolbar.addWidget(btn_cite)
            self.toolbar.addWidget(btn_settings)
            self.toolbar.addWidget(btn_to_md)
            self.toolbar.addStretch()
            self.toolbar.addWidget(self.cb_view)
            layout.addLayout(self.toolbar)

            # Central Splitter: Editor on Left, Live Rendered Preview on Right
            self.splitter = QSplitter(Qt.Orientation.Horizontal)

            self.editor = QPlainTextEdit()
            font = QFont("Consolas", 11)
            font.setStyleHint(QFont.StyleHint.Monospace)
            self.editor.setFont(font)
            self.editor.setPlaceholderText("Write your complete Overleaf-compatible LaTeX manuscript here...")
            self.highlighter = LaTeXSyntaxHighlighter(self.editor.document(), dark=True)
            self.editor.textChanged.connect(self._on_text_modified)
            self.splitter.addWidget(self.editor)

            # Preview
            self.preview_view = QTextBrowser()
            self.preview_view.setOpenExternalLinks(True)
            self.splitter.addWidget(self.preview_view)
            self.splitter.setSizes([600, 500])
            layout.addWidget(self.splitter)

            # Bottom Status Bar
            self.status_bar = QHBoxLayout()
            self.status_bar.setContentsMargins(6, 3, 6, 3)
            self.lbl_metrics = QLabel("LaTeX: 0 lines • 0 words • 0 equations • 0 figures • 0 tables")
            self.lbl_metrics.setStyleSheet("color: #64748b; font-size: 11px;")
            self.status_bar.addWidget(self.lbl_metrics)
            self.status_bar.addStretch()
            layout.addLayout(self.status_bar)

            # Debounced render timer (250ms)
            self.render_timer = QTimer()
            self.render_timer.setSingleShot(True)
            self.render_timer.timeout.connect(self._update_preview)

        def set_references(self, refs: Dict[str, str]):
            self.references_dict = refs
            self._update_preview()

        def set_text(self, text: str):
            self.editor.blockSignals(True)
            self.editor.setPlainText(text)
            self.editor.blockSignals(False)
            self._update_preview()
            self._update_metrics()

        def get_text(self) -> str:
            return self.editor.toPlainText()

        def insert_text_at_cursor(self, text: str):
            cursor = self.editor.textCursor()
            cursor.insertText(text)
            self.editor.setTextCursor(cursor)

        def load_markdown(self, md_text: str):
            """Converts incoming Markdown draft into Overleaf LaTeX manuscript."""
            from ..export.exporter import ManuscriptExporter
            tex = ManuscriptExporter.export_latex(md_text)
            self.set_text(tex)

        def _wrap_selection(self, before: str, after: str):
            cursor = self.editor.textCursor()
            sel = cursor.selectedText()
            if sel:
                cursor.insertText(f"{before}{sel}{after}")
            else:
                cursor.insertText(f"{before}{after}")
                cursor.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.MoveAnchor, len(after))
                self.editor.setTextCursor(cursor)

        def _insert_display_math(self):
            self.insert_text_at_cursor("\n\\[\n  E = mc^2\n\\]\n")

        def _insert_equation_env(self):
            eq = "\\begin{equation}\n  T = \\frac{\\hbar c^3}{8\\pi G M k_B}\n\\label{eq:hawking}\n\\end{equation}\n"
            self.insert_text_at_cursor(f"\n{eq}\n")

        def _insert_math_tool(self, idx: int):
            if idx == 0:
                return
            snippets = [
                "",
                "\\frac{numerator}{denominator}",
                "\\sqrt{x}",
                "\\int_{a}^{b} f(x) \\, dx",
                "\\sum_{i=1}^{n} x_i",
                "\\begin{pmatrix}\n  a & b \\\\\n  c & d\n\\end{pmatrix}",
                "\\begin{bmatrix}\n  1 & 0 \\\\\n  0 & 1\n\\end{bmatrix}",
                "\\begin{cases}\n  a & \\text{if } x > 0 \\\\\n  b & \\text{otherwise}\n\\end{cases}",
                "\\begin{align}\n  y &= ax + b \\\\\n  z &= cy + d\n\\end{align}"
            ]
            if idx < len(snippets):
                self.insert_text_at_cursor(f"\n{snippets[idx]}\n")
            self.cb_math.setCurrentIndex(0)

        def _insert_structure(self, idx: int):
            if idx == 0:
                return
            cmds = ["", "section", "subsection", "subsubsection", "paragraph", "chapter", "appendix"]
            cmd = cmds[idx]
            if cmd == "appendix":
                self.insert_text_at_cursor("\n\\appendix\n")
            else:
                self._wrap_selection(f"\\{cmd}{{", "}\n")
            self.cb_structure.setCurrentIndex(0)

        def _show_figure_dialog(self):
            diag = FigureDialog(self)
            if diag.exec() == QDialog.DialogCode.Accepted:
                code = diag.get_latex_code()
                self.insert_text_at_cursor(f"\n{code}\n")

        def _show_table_dialog(self):
            cursor = self.editor.textCursor()
            sel = cursor.selectedText().replace("\u2029", "\n")
            diag = TableCorrectionDialog(initial_text=sel, parent=self)
            if diag.exec() == QDialog.DialogCode.Accepted:
                code = diag.get_latex_code()
                if sel:
                    cursor.insertText(code)
                else:
                    self.insert_text_at_cursor(f"\n{code}\n")

        def _show_document_settings(self):
            diag = DocumentSettingsDialog(self)
            if diag.exec() == QDialog.DialogCode.Accepted:
                new_preamble = diag.get_preamble()
                current_text = self.get_text()
                if "\\begin{document}" in current_text:
                    body = LaTeXPreambleManager.extract_body(current_text)
                    doc_class = diag.cb_class.currentText()
                    font_size = diag.cb_font.currentText()
                    paper = diag.cb_paper.currentText()
                    margins = diag.cb_margin.currentText()
                    bib_style = diag.cb_bibstyle.currentText()
                    updated = LaTeXPreambleManager.wrap_body(
                        body_content=body,
                        title=diag.in_title.text().strip() or "Manuscript",
                        author=diag.in_author.text().strip() or "Author",
                        doc_class=doc_class,
                        font_size=font_size,
                        paper=paper,
                        margins=margins,
                        bib_file="references.bib"
                    )
                    self.set_text(updated)
                else:
                    self.set_text(new_preamble + "\n" + current_text + "\n\\end{document}\n")

        def _emit_send_to_markdown(self):
            text = self.get_text()
            if text.strip():
                self.send_to_markdown.emit(text)

        def _on_text_modified(self):
            self.render_timer.start(250)
            self._update_metrics()
            self.text_changed.emit()

        def _update_metrics(self):
            text = self.editor.toPlainText()
            lines = len(text.splitlines()) if text else 0
            words = len(re.findall(r'\b[a-zA-Z]+\b', text))
            eq_count = len(re.findall(r'\\begin\{(?:equation|align)', text)) + len(re.findall(r'\$\$|\\\[', text))
            fig_count = len(re.findall(r'\\begin\{figure\}', text))
            tab_count = len(re.findall(r'\\begin\{tabular\}', text))

            self.lbl_metrics.setText(
                f"LaTeX: {lines:,} lines • {words:,} words • {eq_count} equations • {fig_count} figures • {tab_count} tables"
            )

        def _update_preview(self):
            from ..export.exporter import ManuscriptExporter
            from .live_preview import PreviewRenderer

            latex_text = self.editor.toPlainText()
            if not latex_text.strip():
                self.preview_view.setHtml("<p style='color:#64748b; padding:20px;'>No LaTeX content to preview.</p>")
                return

            try:
                # Convert LaTeX to Markdown representation for fast KaTeX HTML rendering
                parsed = ManuscriptExporter.import_latex(latex_text)
                rendered_html = PreviewRenderer.render(
                    markdown_text=parsed["content"],
                    title=parsed.get("title", "Manuscript Preview"),
                    references=self.references_dict
                )
                self.preview_view.setHtml(rendered_html)
            except Exception:
                pass

        def _on_view_changed(self, mode_text: str):
            if "Split" in mode_text:
                self.editor.show()
                self.preview_view.show()
                self.splitter.setSizes([600, 500])
            elif "Code" in mode_text:
                self.editor.show()
                self.preview_view.hide()
            elif "Preview" in mode_text:
                self.editor.hide()
                self.preview_view.show()
                self._update_preview()
else:
    class OverleafLaTeXEditor:
        pass


LaTeXEditorTab = OverleafLaTeXEditor
