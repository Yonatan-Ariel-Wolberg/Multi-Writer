"""
DOCX Document Editor and Importer Tab.
Enables opening, editing, formatting, and exporting Microsoft Word (.docx) documents.
"""

import os
from typing import Optional
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, 
                             QFileDialog, QMessageBox, QLabel, QTextEdit)
from PyQt6.QtCore import Qt, pyqtSignal
from ..export.docx_export import DocxEngine


class DocxEditorTab(QWidget):
    import_to_binder_requested = pyqtSignal(str, str) # title, content

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)

        # Toolbar
        tb = QHBoxLayout()
        self.lbl_title = QLabel("<b>DOCX Document Workspace:</b>")
        tb.addWidget(self.lbl_title)

        self.btn_open = QPushButton("📂 Open .docx File")
        self.btn_open.clicked.connect(self._open_docx)
        self.btn_import_binder = QPushButton("📥 Import into Binder")
        self.btn_import_binder.clicked.connect(self._import_binder)
        self.btn_save = QPushButton("💾 Export to .docx")
        self.btn_save.clicked.connect(self._export_docx)

        tb.addWidget(self.btn_open)
        tb.addWidget(self.btn_import_binder)
        tb.addWidget(self.btn_save)
        tb.addStretch()
        layout.addLayout(tb)

        self.editor = QTextEdit()
        self.editor.setPlaceholderText("Import a .docx file or write manuscript content here to export as Word...")
        layout.addWidget(self.editor)

        self.current_filename = "Document.docx"

    def _open_docx(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open Word Document", "", "Word Documents (*.docx)")
        if not path:
            return

        try:
            content = DocxEngine.import_docx(path)
            self.editor.setPlainText(content)
            self.current_filename = os.path.basename(path)
            self.lbl_title.setText(f"<b>DOCX: {self.current_filename}</b>")
            QMessageBox.information(self, "Loaded", f"Successfully extracted text and styles from {self.current_filename}!")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to open DOCX:\n{e}")

    def _import_binder(self):
        text = self.editor.toPlainText().strip()
        if not text:
            QMessageBox.warning(self, "Empty", "No text in editor to import.")
            return
        title = self.current_filename.replace(".docx", "")
        self.import_to_binder_requested.emit(title, text)
        QMessageBox.information(self, "Imported", f"'{title}' has been added to your Binder manuscript!")

    def _export_docx(self):
        text = self.editor.toPlainText().strip()
        if not text:
            QMessageBox.warning(self, "Empty", "Editor is empty.")
            return

        path, _ = QFileDialog.getSaveFileName(self, "Export Word Document", self.current_filename, "Word Documents (*.docx)")
        if not path:
            return

        try:
            saved = DocxEngine.export_docx(text, path, title=self.current_filename.replace(".docx", ""))
            QMessageBox.information(self, "Exported", f"Successfully exported to:\n{saved}")
        except Exception as e:
            QMessageBox.critical(self, "Export Error", f"Failed to export DOCX:\n{e}")
