"""
Visual Manuscript Diff Viewer (Legal and revision tracking).
Displays side-by-side comparison of drafts and snapshots with HTML highlighting.
"""

import difflib
from typing import Optional
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, 
                             QFileDialog, QLabel, QTextBrowser)
from PyQt6.QtCore import Qt

try:
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    WEBENGINE_AVAILABLE = True
except ImportError:
    WEBENGINE_AVAILABLE = False


class ManuscriptDiffViewer(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)

        # Toolbar
        tb = QHBoxLayout()
        self.lbl_info = QLabel("<b>Side-by-Side Manuscript Diff:</b>")
        tb.addWidget(self.lbl_info)

        self.btn_load_orig = QPushButton("Select Original Draft")
        self.btn_load_orig.clicked.connect(self._select_original)
        self.btn_load_rev = QPushButton("Select Revised Draft")
        self.btn_load_rev.clicked.connect(self._select_revised)
        self.btn_compare = QPushButton("⚡ Compare")
        self.btn_compare.clicked.connect(self._compare_files)

        tb.addWidget(self.btn_load_orig)
        tb.addWidget(self.btn_load_rev)
        tb.addWidget(self.btn_compare)
        tb.addStretch()
        layout.addLayout(tb)

        self.orig_text = ""
        self.rev_text = ""

        if WEBENGINE_AVAILABLE:
            self.viewer = QWebEngineView()
        else:
            self.viewer = QTextBrowser()

        layout.addWidget(self.viewer)

    def set_diff(self, original_text: str, revised_text: str,
                 original_title: str = "Original", revised_title: str = "Revised"):
        orig_lines = original_text.splitlines(keepends=True)
        rev_lines = revised_text.splitlines(keepends=True)

        differ = difflib.HtmlDiff(wrapcolumn=80)
        html_diff = differ.make_file(
            orig_lines, rev_lines,
            fromdesc=original_title,
            todesc=revised_title,
            context=False
        )

        styled_html = f"""
        <html>
        <head>
            <style>
                body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; font-size: 13px; }}
                table.diff {{ border-collapse: collapse; width: 100%; border: 1px solid #cbd5e1; }}
                td {{ padding: 4px 8px; font-family: monospace; }}
                .diff_header {{ background-color: #f1f5f9; color: #64748b; font-weight: bold; text-align: right; width: 40px; }}
                .diff_next {{ background-color: #e2e8f0; }}
                .diff_add {{ background-color: #dcfce7; color: #166534; font-weight: bold; }}
                .diff_chg {{ background-color: #fef9c3; color: #854d0e; }}
                .diff_sub {{ background-color: #fee2e2; color: #991b1b; text-decoration: line-through; }}
            </style>
        </head>
        <body>
            {html_diff}
        </body>
        </html>
        """
        self.viewer.setHtml(styled_html)

    def _select_original(self):
        p, _ = QFileDialog.getOpenFileName(self, "Select Original Draft")
        if p:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                self.orig_text = f.read()
            self.btn_load_orig.setText(f"Original: {p.split('/')[-1]}")

    def _select_revised(self):
        p, _ = QFileDialog.getOpenFileName(self, "Select Revised Draft")
        if p:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                self.rev_text = f.read()
            self.btn_load_rev.setText(f"Revised: {p.split('/')[-1]}")

    def _compare_files(self):
        if self.orig_text and self.rev_text:
            self.set_diff(self.orig_text, self.rev_text)
