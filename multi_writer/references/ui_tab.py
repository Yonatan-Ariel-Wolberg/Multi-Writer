"""
Full Reference Library View (Zotero & Mendeley interface).
Table view with live search, bibliography generator, metadata inspector, and BibTeX sync.
"""

from typing import Optional
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QTableWidget, 
                             QTableWidgetItem, QHeaderView, QLineEdit, QPushButton, 
                             QSplitter, QTextEdit, QLabel, QFileDialog, QMessageBox, 
                             QComboBox, QDialog, QFormLayout)
from PyQt6.QtCore import Qt, pyqtSignal
from .manager import ReferenceManager, ReferenceItem


class ReferenceLibraryTab(QWidget):
    insert_citation_to_editor = pyqtSignal(str)

    def __init__(self, manager: ReferenceManager, parent=None):
        super().__init__(parent)
        self.manager = manager

        layout = QVBoxLayout(self)

        # Toolbar
        toolbar = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search reference library...")
        self.search_input.textChanged.connect(self._refresh_table)

        self.btn_import = QPushButton("📥 Import Library...")
        self.btn_import.setToolTip("Import from Zotero, Mendeley, BibTeX (.bib), RIS (.ris), or CSL-JSON (.json)")
        self.btn_import.clicked.connect(self._import_library)

        self.btn_auto_zotero = QPushButton("⚡ Auto-Detect Zotero")
        self.btn_auto_zotero.setToolTip("Scan local machine for Zotero SQLite library and import automatically")
        self.btn_auto_zotero.clicked.connect(self._auto_detect_zotero)

        self.btn_export_bib = QPushButton("📤 Export .bib")
        self.btn_export_bib.clicked.connect(self._export_bib)
        self.btn_add_ref = QPushButton("➕ Add Entry")
        self.btn_add_ref.clicked.connect(self._add_entry_dialog)
        self.btn_insert = QPushButton("📋 Insert [@key]")
        self.btn_insert.clicked.connect(self._insert_active_citation)

        toolbar.addWidget(self.search_input)
        toolbar.addWidget(self.btn_import)
        toolbar.addWidget(self.btn_auto_zotero)
        toolbar.addWidget(self.btn_export_bib)
        toolbar.addWidget(self.btn_add_ref)
        toolbar.addWidget(self.btn_insert)
        layout.addLayout(toolbar)

        # Splitter: Table on left, Details on right
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Table
        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["CiteKey", "Authors", "Year", "Title", "Journal / Publisher"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        splitter.addWidget(self.table)

        # Details Panel
        details_widget = QWidget()
        details_layout = QVBoxLayout(details_widget)
        details_layout.addWidget(QLabel("<b>Reference Details:</b>"))

        self.txt_details = QTextEdit()
        self.txt_details.setReadOnly(True)
        details_layout.addWidget(self.txt_details)

        # Bibliography Style Preview
        bib_preview_header = QHBoxLayout()
        bib_preview_header.addWidget(QLabel("<b>Style Preview:</b>"))
        self.cb_style = QComboBox()
        self.cb_style.addItems(["APA 7th", "IEEE", "Chicago", "Harvard", "Nature", "Vancouver", "MLA 9th"])
        self.cb_style.currentTextChanged.connect(self._update_preview)
        bib_preview_header.addWidget(self.cb_style)
        details_layout.addLayout(bib_preview_header)

        self.txt_style_preview = QTextEdit()
        self.txt_style_preview.setMaximumHeight(90)
        self.txt_style_preview.setReadOnly(True)
        details_layout.addWidget(self.txt_style_preview)

        splitter.addWidget(details_widget)
        splitter.setSizes([600, 350])
        layout.addWidget(splitter)

        self.active_keys = []
        self._refresh_table()

    def _refresh_table(self):
        query = self.search_input.text()
        refs = self.manager.search(query)
        self.table.setRowCount(0)
        self.active_keys.clear()

        for row, ref in enumerate(refs):
            self.table.insertRow(row)
            self.active_keys.append(ref.citekey)

            k_item = QTableWidgetItem(ref.citekey)
            a_item = QTableWidgetItem(ref.authors_display)
            y_item = QTableWidgetItem(ref.year)
            y_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            t_item = QTableWidgetItem(ref.title)
            j_item = QTableWidgetItem(ref.journal or ref.booktitle or ref.publisher)

            self.table.setItem(row, 0, k_item)
            self.table.setItem(row, 1, a_item)
            self.table.setItem(row, 2, y_item)
            self.table.setItem(row, 3, t_item)
            self.table.setItem(row, 4, j_item)

    def _on_row_selected(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        row = rows[0].row()
        if 0 <= row < len(self.active_keys):
            key = self.active_keys[row]
            ref = self.manager.get(key)
            if ref:
                details = f"CiteKey: {ref.citekey}\n"
                details += f"Type: {ref.entry_type}\n"
                details += f"Title: {ref.title}\n"
                details += f"Authors: {', '.join(ref.authors)}\n"
                details += f"Year: {ref.year}\n"
                if ref.journal: details += f"Journal: {ref.journal}\n"
                if ref.volume: details += f"Volume: {ref.volume} ({ref.number})\n"
                if ref.pages: details += f"Pages: {ref.pages}\n"
                if ref.doi: details += f"DOI: {ref.doi}\n"
                if ref.url: details += f"URL: {ref.url}\n"
                if ref.abstract: details += f"\nAbstract:\n{ref.abstract}\n"
                self.txt_details.setPlainText(details)
                self._update_preview()

    def _update_preview(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        row = rows[0].row()
        if 0 <= row < len(self.active_keys):
            key = self.active_keys[row]
            txt = self.cb_style.currentText().lower()
            if "apa" in txt: style = "apa"
            elif "ieee" in txt: style = "ieee"
            elif "chicago" in txt: style = "chicago"
            elif "harvard" in txt: style = "harvard"
            elif "nature" in txt: style = "nature"
            elif "vancouver" in txt: style = "vancouver"
            elif "mla" in txt: style = "mla"
            else: style = "apa"
            preview = self.manager.format_bibliography_entry(key, style=style)
            self.txt_style_preview.setMarkdown(preview)

    def _insert_active_citation(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        row = rows[0].row()
        if 0 <= row < len(self.active_keys):
            key = self.active_keys[row]
            self.insert_citation_to_editor.emit(f" [@{key}] ")

    def _import_library(self):
        filters = (
            "All Supported Formats (*.bib *.ris *.json *.sqlite);;"
            "BibTeX Files (*.bib);;"
            "RIS Format - Mendeley/Zotero (*.ris);;"
            "CSL-JSON (*.json);;"
            "Zotero / Mendeley Database (*.sqlite);;"
            "All Files (*)"
        )
        path, _ = QFileDialog.getOpenFileName(self, "Import Reference Library", "", filters)
        if path:
            count = self.manager.import_auto(path)
            self.manager.save()
            self._refresh_table()
            QMessageBox.information(
                self, "Import Successful",
                f"Successfully loaded {count} references into library from:\n{path}"
            )

    def _auto_detect_zotero(self):
        zotero_path = self.manager.auto_detect_zotero_sqlite()
        if not zotero_path:
            QMessageBox.warning(
                self, "Zotero Not Found",
                "Could not automatically detect a local Zotero database.\n"
                "Please use 'Import Library...' and select your zotero.sqlite file manually."
            )
            return

        reply = QMessageBox.question(
            self, "Zotero Library Detected",
            f"Found local Zotero database at:\n{zotero_path}\n\nImport all references now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            count = self.manager.import_zotero_sqlite(zotero_path)
            self.manager.save()
            self._refresh_table()
            QMessageBox.information(
                self, "Zotero Sync Complete",
                f"Successfully imported {count} references from your local Zotero library!"
            )

    def _import_bib(self):
        self._import_library()

    def _export_bib(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export BibTeX File", "references.bib", "BibTeX Files (*.bib)")
        if path:
            self.manager.export_bibtex(path)
            QMessageBox.information(self, "Exported", f"Library successfully exported to:\n{path}")

    def _add_entry_dialog(self):
        diag = QDialog(self)
        diag.setWindowTitle("Add New Reference")
        form = QFormLayout(diag)

        k_in = QLineEdit()
        t_in = QLineEdit()
        a_in = QLineEdit()
        a_in.setPlaceholderText("Author One and Author Two")
        y_in = QLineEdit()
        j_in = QLineEdit()

        form.addRow("CiteKey:", k_in)
        form.addRow("Title:", t_in)
        form.addRow("Authors:", a_in)
        form.addRow("Year:", y_in)
        form.addRow("Journal/Publisher:", j_in)

        btn_box = QHBoxLayout()
        btn_save = QPushButton("Save")
        btn_save.clicked.connect(diag.accept)
        btn_box.addWidget(btn_save)
        form.addRow(btn_box)

        if diag.exec() == QDialog.DialogCode.Accepted:
            k = k_in.text().strip()
            if not k:
                return
            authors = [a.strip() for a in a_in.text().split(" and ")] if a_in.text() else []
            item = ReferenceItem(
                citekey=k,
                title=t_in.text().strip(),
                authors=authors,
                year=y_in.text().strip(),
                journal=j_in.text().strip()
            )
            self.manager.add(item)
            self.manager.save()
            self._refresh_table()
