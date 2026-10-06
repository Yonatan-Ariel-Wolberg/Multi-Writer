"""
Citation Quick Picker Dialog (Zotero / Mendeley citation insertion).
Allows searching references and inserting formatted keys into the active editor.
"""

from typing import Optional
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLineEdit, 
                             QListWidget, QListWidgetItem, QPushButton, 
                             QRadioButton, QButtonGroup, QLabel)
from PyQt6.QtCore import Qt, pyqtSignal
from .manager import ReferenceManager, ReferenceItem


class CitationPickerDialog(QDialog):
    citation_selected = pyqtSignal(str)

    def __init__(self, manager: ReferenceManager, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.setWindowTitle("Insert Citation (Zotero / Mendeley)")
        self.resize(550, 420)

        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("<b>Search Reference Library:</b>"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search by author, title, year, or key...")
        self.search_input.textChanged.connect(self._filter_list)
        layout.addWidget(self.search_input)

        self.list_widget = QListWidget()
        self.list_widget.itemDoubleClicked.connect(self._on_item_double_click)
        layout.addWidget(self.list_widget)

        # Citation Format Selector
        fmt_layout = QHBoxLayout()
        fmt_layout.addWidget(QLabel("<b>Format:</b>"))
        self.bg = QButtonGroup(self)
        self.rb_pandoc = QRadioButton("Markdown [@key]")
        self.rb_pandoc.setChecked(True)
        self.rb_latex = QRadioButton("LaTeX \\cite{key}")
        self.rb_apa = QRadioButton("In-text (Author, Year)")

        self.bg.addButton(self.rb_pandoc, 1)
        self.bg.addButton(self.rb_latex, 2)
        self.bg.addButton(self.rb_apa, 3)

        fmt_layout.addWidget(self.rb_pandoc)
        fmt_layout.addWidget(self.rb_latex)
        fmt_layout.addWidget(self.rb_apa)
        fmt_layout.addStretch()
        layout.addLayout(fmt_layout)

        # Buttons
        btn_layout = QHBoxLayout()
        self.btn_insert = QPushButton("Insert Citation")
        self.btn_insert.clicked.connect(self._on_insert)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.clicked.connect(self.reject)

        btn_layout.addStretch()
        btn_layout.addWidget(self.btn_cancel)
        btn_layout.addWidget(self.btn_insert)
        layout.addLayout(btn_layout)

        self._filter_list("")

    def _filter_list(self, query: str):
        self.list_widget.clear()
        results = self.manager.search(query)
        for ref in results:
            text = f"[{ref.citekey}] {ref.authors_display} ({ref.year}) - {ref.title}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, ref.citekey)
            self.list_widget.addItem(item)

    def _get_formatted_citation(self, citekey: str) -> str:
        if self.rb_latex.isChecked():
            return f"\\cite{{{citekey}}}"
        elif self.rb_apa.isChecked():
            return self.manager.format_citation(citekey, style="apa")
        return f"[@{citekey}]"

    def _on_insert(self):
        item = self.list_widget.currentItem()
        if item:
            citekey = item.data(Qt.ItemDataRole.UserRole)
            self.citation_selected.emit(self._get_formatted_citation(citekey))
            self.accept()

    def _on_item_double_click(self, item):
        citekey = item.data(Qt.ItemDataRole.UserRole)
        self.citation_selected.emit(self._get_formatted_citation(citekey))
        self.accept()
