"""
Multi-Writer — Reference Library & Citation Audit Tab UI
======================================================================
Module:       multi_writer.references.ui_tab
Layer:        References
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: optional PySide6 (or PyQt6) via multi_writer.ui.qt_compat;
              multi_writer.references.manager

Purpose:
    Implements the full Zotero/Mendeley/JabRef-style Reference Library tab
    with live search, multi-style bibliography previews, an editable raw
    BibTeX inspector, manuscript-wide citation auditing, PDF annotation
    extraction into Research Notes, and opt-in DOI/PMID/arXiv/ISBN lookup.

Key Invariants & Design Notes:
    - Air-gap safety by default: `chk_allow_network` starts unchecked and both
      UI handlers and `fetch_identifier_metadata` enforce explicit opt-in
      before performing any external HTTPS query.
    - PySide6-first via qt_compat with zero direct PyQt6 imports and dynamic
      headless widget shims; all library updates persist atomically via
      ReferenceManager.save().
    - Supports Light, Dark, and Book Sepia (#faf4e6 / #f5eedf) themes via
      `get_theme_tokens()`, locks table cells with `NoEditTriggers`, and
      auto-focuses the Audit & Notes tab whenever audit/PDF/lookup runs.
"""

import os
from typing import Any, Dict, List, Optional

from ..core.logging_utils import get_logger, log_suppressed
from ..ui.theme import get_theme_tokens, normalize_theme_mode
from .manager import (
    ReferenceItem,
    ReferenceManager,
    audit_project_citations,
    extract_pdf_annotations,
    fetch_identifier_metadata,
    format_pdf_annotations_markdown,
)

from ..ui.qt_compat import (
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    QtWidgets,
    QtCore,
    QtGui,
    Signal,
    pyqtSignal,
)

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None and QtGui is not None:
    QAbstractItemView = QtWidgets.QAbstractItemView
    QCheckBox = QtWidgets.QCheckBox
    QComboBox = QtWidgets.QComboBox
    QDialog = QtWidgets.QDialog
    QFileDialog = QtWidgets.QFileDialog
    QFormLayout = QtWidgets.QFormLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QHeaderView = QtWidgets.QHeaderView
    QLabel = QtWidgets.QLabel
    QLineEdit = QtWidgets.QLineEdit
    QMessageBox = QtWidgets.QMessageBox
    QPushButton = QtWidgets.QPushButton
    QSplitter = QtWidgets.QSplitter
    QTableWidget = QtWidgets.QTableWidget
    QTableWidgetItem = QtWidgets.QTableWidgetItem
    QTabWidget = QtWidgets.QTabWidget
    QTextEdit = QtWidgets.QTextEdit
    QVBoxLayout = QtWidgets.QVBoxLayout
    QWidget = QtWidgets.QWidget
    Qt = QtCore.Qt
    QFont = QtGui.QFont
else:

    class _DummySignal:
        def __init__(self):
            self._cbs = []

        def connect(self, cb):
            self._cbs.append(cb)

        def disconnect(self, cb=None):
            if cb is None:
                self._cbs.clear()
            elif cb in self._cbs:
                self._cbs.remove(cb)

        def emit(self, *args, **kwargs):
            for cb in list(self._cbs):
                cb(*args, **kwargs)

    def pyqtSignal(*_args, **_kwargs):
        return _DummySignal()

    class _DummyModelIndex:
        def __init__(self, row_idx: int):
            self._row = row_idx

        def row(self) -> int:
            return self._row

    class _DummySelectionModel:
        def __init__(self, owner):
            self._owner = owner

        def selectedRows(self):
            r = getattr(self._owner, "_selected_row", -1)
            return [_DummyModelIndex(r)] if r >= 0 else []

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._signals: Dict[str, _DummySignal] = {}
            self._text = args[0] if (args and isinstance(args[0], str)) else ""
            self._stylesheet = ""
            self._items: List[str] = []
            self._cells: Dict[tuple, Any] = {}
            self._rows = 0
            self._cols = 0
            self._selected_row = -1
            self._checked = False
            self._tabs: List[tuple] = []
            self._current_index: int = 0
            self._edit_triggers: Any = None

        def __getattr__(self, name: str):
            # Auto-stub signals and layout setters so headless unit tests exercise full tab workflows
            if name.startswith("_"):
                raise AttributeError(name)
            if name.endswith("Changed") or name in ("clicked", "returnPressed"):
                if name not in self._signals:
                    self._signals[name] = _DummySignal()
                return self._signals[name]
            return lambda *a, **k: self

        def setStyleSheet(self, css: str = ""):
            self._stylesheet = str(css)

        def styleSheet(self) -> str:
            return self._stylesheet

        def text(self) -> str:
            return self._text

        def setText(self, val: str):
            self._text = str(val)

        def toPlainText(self) -> str:
            return self._text

        def setPlainText(self, val: str):
            self._text = str(val)

        def setMarkdown(self, val: str):
            self._text = str(val)

        def isChecked(self) -> bool:
            return bool(self._checked)

        def setChecked(self, val: bool):
            self._checked = bool(val)

        def addItems(self, items):
            for it in items:
                self._items.append(str(it))
            if self._items and not self._text:
                self._text = self._items[0]

        def currentText(self) -> str:
            return self._text or (self._items[0] if self._items else "")

        def setCurrentText(self, val: str):
            self._text = str(val)

        def setRowCount(self, n: int):
            self._rows = int(n)
            if n == 0:
                self._cells.clear()

        def rowCount(self) -> int:
            return self._rows

        def setColumnCount(self, n: int):
            self._cols = int(n)

        def insertRow(self, r: int):
            self._rows = max(self._rows, int(r) + 1)

        def setItem(self, r: int, c: int, item: Any):
            self._cells[(r, c)] = item

        def item(self, r: int, c: int):
            return self._cells.get((r, c))

        def selectRow(self, r: int):
            self._selected_row = int(r)
            if "itemSelectionChanged" in self._signals:
                self._signals["itemSelectionChanged"].emit()

        def selectionModel(self):
            return _DummySelectionModel(self)

        def setEditTriggers(self, triggers):
            self._edit_triggers = triggers

        def editTriggers(self):
            return self._edit_triggers

        def addTab(self, widget, label=""):
            self._tabs.append((widget, str(label)))
            return len(self._tabs) - 1

        def setCurrentIndex(self, idx: int):
            self._current_index = int(idx)

        def currentIndex(self) -> int:
            return int(self._current_index)

        def accept(self):
            pass

        def reject(self):
            pass

        def horizontalHeader(self):
            class _H:
                def setSectionResizeMode(self, *a, **k):
                    pass

            return _H()

    QWidget = _DummyWidget
    QVBoxLayout = _DummyWidget
    QHBoxLayout = _DummyWidget
    QLineEdit = _DummyWidget
    QPushButton = _DummyWidget
    QSplitter = _DummyWidget
    QTextEdit = _DummyWidget
    QLabel = _DummyWidget
    QComboBox = _DummyWidget
    QCheckBox = _DummyWidget
    QTabWidget = _DummyWidget
    QFormLayout = _DummyWidget
    QTableWidgetItem = _DummyWidget

    class QAbstractItemView:
        class EditTrigger:
            NoEditTriggers = 0

    class QTableWidget(_DummyWidget):
        class SelectionBehavior:
            SelectRows = 0

    class QHeaderView(_DummyWidget):
        class ResizeMode:
            ResizeToContents = 0
            Stretch = 1

    class QDialog(_DummyWidget):
        class DialogCode:
            Accepted = 1
            Rejected = 0

        def exec(self):
            return QDialog.DialogCode.Rejected

    class QFileDialog(_DummyWidget):
        @staticmethod
        def getOpenFileName(*_a, **_k):
            return ("", "")

        @staticmethod
        def getSaveFileName(*_a, **_k):
            return ("", "")

    class QMessageBox(_DummyWidget):
        class StandardButton:
            Yes = 1
            No = 0

        @staticmethod
        def information(*_a, **_k):
            pass

        @staticmethod
        def warning(*_a, **_k):
            pass

        @staticmethod
        def critical(*_a, **_k):
            pass

        @staticmethod
        def question(*_a, **_k):
            return QMessageBox.StandardButton.No

    class QFont:
        def __init__(self, *_a, **_k):
            pass

    class Qt:
        class Orientation:
            Horizontal = 1
            Vertical = 2

        class AlignmentFlag:
            AlignCenter = 0


_logger = get_logger("references.ui_tab")


class ReferenceLibraryTab(QWidget):
    insert_citation_to_editor = pyqtSignal(str)
    insert_note_to_research = pyqtSignal(str)

    def __init__(self, manager: ReferenceManager, parent=None, project: Optional[Any] = None):
        super().__init__(parent)
        self.manager = manager
        self.project = project
        self._is_dark_theme: bool = True
        self._theme_mode: str = "dark"
        self._last_audit_result: Optional[Dict[str, Any]] = None
        self._last_pdf_notes: str = ""
        self._selected_citekey: Optional[str] = None
        self._audit_tab_index: int = 2

        layout = QVBoxLayout(self)

        # Row 1: Primary Library Toolbar
        toolbar = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search reference library...")
        self.search_input.textChanged.connect(self._refresh_table)

        self.btn_import = QPushButton("Import Library...")
        self.btn_import.setToolTip("Import from Zotero, Mendeley, BibTeX (.bib), RIS (.ris), or CSL-JSON (.json)")
        self.btn_import.clicked.connect(lambda _checked=False: self._import_library())

        self.btn_auto_zotero = QPushButton("Auto-Detect Zotero")
        self.btn_auto_zotero.setToolTip("Scan local machine for Zotero SQLite library and import automatically")
        self.btn_auto_zotero.clicked.connect(lambda _checked=False: self._auto_detect_zotero())

        self.btn_export_bib = QPushButton("Export .bib")
        self.btn_export_bib.clicked.connect(lambda _checked=False: self._export_bib())

        self.btn_add_ref = QPushButton("Add Entry")
        self.btn_add_ref.clicked.connect(lambda _checked=False: self._add_entry_dialog())

        self.btn_insert = QPushButton("Insert [@key]")
        self.btn_insert.clicked.connect(lambda _checked=False: self._insert_active_citation())

        toolbar.addWidget(self.search_input)
        toolbar.addWidget(self.btn_import)
        toolbar.addWidget(self.btn_auto_zotero)
        toolbar.addWidget(self.btn_export_bib)
        toolbar.addWidget(self.btn_add_ref)
        toolbar.addWidget(self.btn_insert)
        layout.addLayout(toolbar)

        # Row 2: JabRef / Zotero Pro Toolbar (Citation Audit, PDF Notes, Opt-In DOI/PMID Lookup)
        pro_bar = QHBoxLayout()

        self.btn_citation_audit = QPushButton("Citation Audit")
        self.btn_citation_audit.setToolTip("Scan all manuscript chapters for missing and uncited references")
        self.btn_citation_audit.clicked.connect(lambda _checked=False: self._on_citation_audit_clicked())

        self.btn_extract_pdf = QPushButton("Extract PDF Notes")
        self.btn_extract_pdf.setToolTip("Extract PDF /Highlight & /Text annotations into Markdown Research Notes")
        self.btn_extract_pdf.clicked.connect(lambda _checked=False: self._on_extract_pdf_clicked())

        self.txt_lookup_id = QLineEdit()
        self.txt_lookup_id.setPlaceholderText("DOI / PMID / arXiv / ISBN (opt-in lookup)...")

        self.chk_allow_network = QCheckBox("Allow Network Lookup")
        # Air-gapped default: require deliberate opt-in before querying external scholarly registries
        self.chk_allow_network.setChecked(False)
        self.chk_allow_network.setToolTip("Air-gapped by default. Check to allow live CrossRef/Europe PMC/arXiv queries.")

        self.btn_lookup_id = QPushButton("Lookup DOI/PMID")
        self.btn_lookup_id.setToolTip("Fetch metadata & retraction status (requires opt-in checkbox)")
        self.btn_lookup_id.clicked.connect(lambda _checked=False: self._on_lookup_identifier_clicked())

        pro_bar.addWidget(self.btn_citation_audit)
        pro_bar.addWidget(self.btn_extract_pdf)
        pro_bar.addWidget(self.txt_lookup_id)
        pro_bar.addWidget(self.chk_allow_network)
        pro_bar.addWidget(self.btn_lookup_id)
        layout.addLayout(pro_bar)

        # Splitter: Table on left, Inspector Tabs on right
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
        # Prevent unpersisted in-place table edits; edits belong in Raw BibTeX or Add Entry dialogs
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        splitter.addWidget(self.table)

        # Right-hand Inspector Tabs: Details & Preview | Raw BibTeX Editor | Audit & PDF Notes
        self.inspector_tabs = QTabWidget()

        # Tab A: Reference Details + Style Preview
        details_widget = QWidget()
        details_layout = QVBoxLayout(details_widget)
        details_layout.addWidget(QLabel("<b>Reference Details:</b>"))

        self.txt_details = QTextEdit()
        self.txt_details.setReadOnly(True)
        details_layout.addWidget(self.txt_details)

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
        self.inspector_tabs.addTab(details_widget, "Details")

        # Tab B: Raw BibTeX Editor
        bibtex_widget = QWidget()
        bibtex_layout = QVBoxLayout(bibtex_widget)
        bibtex_layout.addWidget(QLabel("<b>Raw BibTeX Source (Editable):</b>"))
        self.txt_raw_bibtex = QTextEdit()
        self.txt_raw_bibtex.setFont(QFont("Consolas", 10))
        bibtex_layout.addWidget(self.txt_raw_bibtex)

        self.btn_apply_bibtex = QPushButton("Save Raw BibTeX")
        self.btn_apply_bibtex.clicked.connect(lambda _checked=False: self.apply_raw_bibtex())
        bibtex_layout.addWidget(self.btn_apply_bibtex)
        self.inspector_tabs.addTab(bibtex_widget, "Raw BibTeX")

        # Tab C: Citation Audit & PDF Reading Notes Output
        audit_widget = QWidget()
        audit_layout = QVBoxLayout(audit_widget)
        audit_layout.addWidget(QLabel("<b>Citation Audit & PDF Notes:</b>"))
        self.txt_audit_output = QTextEdit()
        self.txt_audit_output.setReadOnly(True)
        audit_layout.addWidget(self.txt_audit_output)

        self.btn_send_notes = QPushButton("Send PDF Notes to Research")
        self.btn_send_notes.clicked.connect(lambda _checked=False: self._emit_pdf_notes())
        audit_layout.addWidget(self.btn_send_notes)
        tab_idx = self.inspector_tabs.addTab(audit_widget, "Audit & Notes")
        if isinstance(tab_idx, int) and tab_idx >= 0:
            self._audit_tab_index = tab_idx

        splitter.addWidget(self.inspector_tabs)
        splitter.setSizes([580, 380])
        layout.addWidget(splitter)

        # Parallel index mapping visual table rows to citekeys cleanly in both Qt and headless modes
        self.active_keys: List[str] = []
        self._refresh_table()
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    def _focus_audit_tab(self) -> None:
        """Switches the right-hand inspector to Tab C (Audit & Notes) when audit/PDF/lookup writes output."""
        if hasattr(self, "inspector_tabs") and hasattr(self.inspector_tabs, "setCurrentIndex"):
            self.inspector_tabs.setCurrentIndex(getattr(self, "_audit_tab_index", 2))

    def set_project(self, project: Any) -> None:
        """Binds active manuscript project for manuscript-wide citation auditing."""
        self.project = project

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        """Synchronizes ReferenceLibraryTab surfaces with Dark, Light, or Book Sepia (#faf4e6 / #f5eedf) mode."""
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(dark=self._is_dark_theme, mode=self._theme_mode)

        if self._theme_mode == "sepia":
            ed_bg = t["editor_bg"]
            in_bg = t["input_bg"]
            tbl_bg = t["editor_bg"]
        elif self._is_dark_theme:
            ed_bg = "#0f172a"
            in_bg = t["surface"]
            tbl_bg = "#0f172a"
        else:
            ed_bg = "#ffffff"
            in_bg = "#ffffff"
            tbl_bg = "#ffffff"

        self.setStyleSheet(
            f"ReferenceLibraryTab, QWidget {{ background-color: {t['bg']}; color: {t['text']}; }}"
        )
        editor_css = f"background-color: {ed_bg}; color: {t['text']}; border: 1px solid {t['border']}; border-radius: 4px;"
        input_css = f"background-color: {in_bg}; color: {t['text']}; border: 1px solid {t['border']}; border-radius: 4px; padding: 3px 6px;"
        table_css = (
            f"QTableWidget {{ background-color: {tbl_bg}; color: {t['text']}; gridline-color: {t['border']}; "
            f"border: 1px solid {t['border']}; selection-background-color: {t['selection_bg']}; "
            f"selection-color: {t['selection_text']}; }}"
            f"QHeaderView::section {{ background-color: {t['surface_alt']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; padding: 4px 8px; font-weight: bold; }}"
        )

        for w in (self.txt_details, self.txt_style_preview, self.txt_raw_bibtex, self.txt_audit_output):
            w.setStyleSheet(editor_css)
        for w in (self.search_input, self.txt_lookup_id, self.cb_style):
            w.setStyleSheet(input_css)
        self.table.setStyleSheet(table_css)

    def _refresh_table(self, *_args):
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
            self._selected_citekey = key
            ref = self.manager.get(key)
            if ref:
                details = f"CiteKey: {ref.citekey}\n"
                details += f"Type: {ref.entry_type}\n"
                details += f"Title: {ref.title}\n"
                details += f"Authors: {', '.join(ref.authors)}\n"
                details += f"Year: {ref.year}\n"
                if ref.journal:
                    details += f"Journal: {ref.journal}\n"
                if ref.volume:
                    details += f"Volume: {ref.volume} ({ref.number})\n"
                if ref.pages:
                    details += f"Pages: {ref.pages}\n"
                if ref.doi:
                    details += f"DOI: {ref.doi}\n"
                if ref.url:
                    details += f"URL: {ref.url}\n"
                if ref.tags:
                    details += f"Tags: {', '.join(ref.tags)}\n"
                if ref.notes:
                    details += f"Notes: {ref.notes}\n"
                if ref.abstract:
                    details += f"\nAbstract:\n{ref.abstract}\n"
                self.txt_details.setPlainText(details)
                self.txt_raw_bibtex.setPlainText(ref.to_bibtex())
                self._update_preview()

    def _update_preview(self, *_args):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        row = rows[0].row()
        if 0 <= row < len(self.active_keys):
            key = self.active_keys[row]
            txt = self.cb_style.currentText().lower()
            if "apa" in txt:
                style = "apa"
            elif "ieee" in txt:
                style = "ieee"
            elif "chicago" in txt:
                style = "chicago"
            elif "harvard" in txt:
                style = "harvard"
            elif "nature" in txt:
                style = "nature"
            elif "vancouver" in txt:
                style = "vancouver"
            elif "mla" in txt:
                style = "mla"
            else:
                style = "apa"
            preview = self.manager.format_bibliography_entry(key, style=style)
            self.txt_style_preview.setMarkdown(preview)

    def apply_raw_bibtex(self) -> Optional[ReferenceItem]:
        """Parses the Raw BibTeX Editor text and saves updates to the ReferenceManager."""
        raw_bib = self.txt_raw_bibtex.toPlainText().strip()
        if not raw_bib:
            return None
        try:
            # Pass previous citekey so editing the key in raw BibTeX replaces rather than duplicates the entry
            updated = self.manager.update_from_bibtex(self._selected_citekey, raw_bib)
            self._selected_citekey = updated.citekey if updated else self._selected_citekey
            self.manager.save()
            self._refresh_table()
            return updated
        except Exception as exc:
            QMessageBox.warning(self, "Invalid BibTeX", f"Could not save BibTeX entry:\n{exc}")
            return None

    def run_citation_audit(self, project: Optional[Any] = None) -> Dict[str, Any]:
        """Runs a manuscript-wide citation audit and displays the report in the Audit & Notes tab."""
        target_proj = project if project is not None else self.project
        if target_proj is None:
            report_text = "No active manuscript project bound. Open a project to audit citations."
            self.txt_audit_output.setPlainText(report_text)
            self._focus_audit_tab()
            return {
                "cited_keys": [],
                "missing_keys": [],
                "uncited_library_keys": sorted(self.manager.references.keys()),
                "per_chapter_counts": {},
                "total_citations": 0,
                "chapter_details": [],
            }

        audit = audit_project_citations(target_proj, self.manager)
        self._last_audit_result = audit

        lines = [
            "=== Manuscript-Wide Citation Audit ===",
            f"Total Citation Occurrences: {audit['total_citations']}",
            f"Unique Cited Keys ({len(audit['cited_keys'])}): {', '.join(audit['cited_keys']) or '(none)'}",
            f"Missing from Library ({len(audit['missing_keys'])}): {', '.join(audit['missing_keys']) or '(none)'}",
            f"Uncited Library Keys ({len(audit['uncited_library_keys'])}): {', '.join(audit['uncited_library_keys']) or '(none)'}",
            "",
            "--- Per-Chapter Citation Counts ---",
        ]
        for ch_title, counts in audit["per_chapter_counts"].items():
            if counts:
                summary = ", ".join(f"{k} ({v})" for k, v in sorted(counts.items()))
            else:
                summary = "(no citations)"
            lines.append(f"  {ch_title}: {summary}")

        self.txt_audit_output.setPlainText("\n".join(lines))
        self._focus_audit_tab()
        return audit

    def _on_citation_audit_clicked(self):
        self.run_citation_audit()

    def extract_pdf_notes(self, pdf_path: Optional[str] = None) -> List[Dict[str, Any]]:
        """Extracts PDF highlights & text annotations and formats them into Research Notes."""
        path = pdf_path
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Select Annotated PDF", "", "PDF Files (*.pdf);;All Files (*)")
        if not path:
            return []
        try:
            annots = extract_pdf_annotations(path)
            md_notes = format_pdf_annotations_markdown(annots, source_title=os.path.basename(path))
            self._last_pdf_notes = md_notes
            self.txt_audit_output.setPlainText(md_notes)
            self._focus_audit_tab()
            if annots:
                self.insert_note_to_research.emit(md_notes)
            return annots
        except Exception as exc:
            log_suppressed(_logger, f"Failed to extract PDF annotations from {path}", exc)
            QMessageBox.warning(self, "PDF Annotation Error", f"Failed to extract annotations:\n{exc}")
            return []

    def _on_extract_pdf_clicked(self):
        self.extract_pdf_notes()

    def _emit_pdf_notes(self):
        if self._last_pdf_notes:
            self.insert_note_to_research.emit(self._last_pdf_notes)

    def lookup_identifier(
        self,
        identifier: Optional[str] = None,
        *,
        allow_network: Optional[bool] = None,
        add_to_library: bool = True,
    ) -> Dict[str, Any]:
        """
        Opt-in DOI/PMID/arXiv/ISBN lookup. Strictly enforces air-gap guard unless
        ``allow_network=True`` or the UI checkbox ``chk_allow_network`` is checked.
        """
        ident = (identifier if identifier is not None else self.txt_lookup_id.text()).strip()
        net_allowed = self.chk_allow_network.isChecked() if allow_network is None else bool(allow_network)
        res = fetch_identifier_metadata(ident, allow_network=net_allowed)

        if add_to_library and isinstance(res.get("item"), ReferenceItem):
            item = res["item"]
            # Re-disambiguate against live library keys so fetched entries never overwrite existing refs
            item.citekey = self.manager._make_unique_citekey(item.citekey)
            res["citekey"] = item.citekey
            self.manager.add(item)
            self.manager.save()
            self._refresh_table()

        status_lines = [
            f"=== Identifier Lookup ({res['source']}) ===",
            f"Identifier: {res['identifier_type'].upper()} {res['identifier']}",
            f"CiteKey:    {res['citekey']}",
            f"Title:      {res['title']}",
            f"Authors:    {', '.join(res['authors'])}",
            f"Year:       {res['year']}",
            f"Retracted:  {'YES — ' + res['retraction_notice'] if res['retracted'] else 'No retraction detected'}",
        ]
        self.txt_audit_output.setPlainText("\n".join(status_lines))
        self._focus_audit_tab()
        return res

    def _on_lookup_identifier_clicked(self):
        ident = self.txt_lookup_id.text().strip()
        if not ident:
            QMessageBox.information(self, "Identifier Lookup", "Enter a DOI, PMID, arXiv ID, or ISBN first.")
            return
        if not self.chk_allow_network.isChecked():
            # Surface a clear UI gate before fetch_identifier_metadata's PermissionError boundary
            QMessageBox.warning(
                self,
                "Air-Gap Mode Active",
                "Network lookup is disabled by default.\n"
                "Check 'Allow Network Lookup' to explicitly opt in to CrossRef / Europe PMC / arXiv queries.",
            )
            return
        try:
            res = self.lookup_identifier(ident, allow_network=True, add_to_library=True)
            if res.get("retracted"):
                QMessageBox.warning(
                    self,
                    "Retraction Warning",
                    f"WARNING: This publication appears RETRACTED!\n{res.get('retraction_notice', '')}",
                )
        except Exception as exc:
            QMessageBox.warning(self, "Lookup Failed", f"Identifier lookup failed:\n{exc}")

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
            try:
                count = self.manager.import_auto(path)
                self.manager.save()
                self._refresh_table()
                QMessageBox.information(
                    self, "Import Successful",
                    f"Successfully loaded {count} references into library from:\n{path}"
                )
            except Exception as exc:
                log_suppressed(_logger, f"Failed to import reference library from {path}", exc)
                QMessageBox.critical(self, "Import Error", f"Failed to import reference library:\n{exc}")

    def _auto_detect_zotero(self):
        try:
            zotero_path = self.manager.auto_detect_zotero_sqlite()
        except Exception as exc:
            log_suppressed(_logger, "Zotero auto-detect failed", exc)
            QMessageBox.critical(self, "Zotero Error", f"Failed to scan for Zotero library:\n{exc}")
            return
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
            try:
                count = self.manager.import_zotero_sqlite(zotero_path)
                self.manager.save()
                self._refresh_table()
                QMessageBox.information(
                    self, "Zotero Sync Complete",
                    f"Successfully imported {count} references from your local Zotero library!"
                )
            except Exception as exc:
                log_suppressed(_logger, f"Failed to import Zotero SQLite {zotero_path}", exc)
                QMessageBox.critical(self, "Zotero Import Error", f"Failed to import Zotero library:\n{exc}")

    def _import_bib(self):
        self._import_library()

    def _export_bib(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export BibTeX File", "references.bib", "BibTeX Files (*.bib)")
        if path:
            try:
                self.manager.export_bibtex(path)
                QMessageBox.information(self, "Exported", f"Library successfully exported to:\n{path}")
            except Exception as exc:
                log_suppressed(_logger, f"Failed to export BibTeX to {path}", exc)
                QMessageBox.critical(self, "Export Error", f"Failed to export BibTeX file:\n{exc}")

    def _build_add_entry_dialog(self):
        """Constructs the 3-theme-styled Add Reference dialog with Save and Cancel buttons."""
        diag = QDialog(self)
        diag.setWindowTitle("Add New Reference")
        t = get_theme_tokens(dark=self._is_dark_theme, mode=getattr(self, "_theme_mode", None))
        diag.setStyleSheet(
            f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
            f"QLabel {{ color: {t['text']}; background: transparent; }}"
            f"QLineEdit {{ background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; padding: 4px 6px; }}"
            f"QPushButton {{ background-color: {t['surface_alt']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; padding: 5px 12px; }}"
            f"QPushButton:hover {{ background-color: {t['hover_bg']}; border-color: {t['accent']}; }}"
        )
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
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(lambda _checked=False: diag.reject())
        btn_save = QPushButton("Save")
        btn_save.setStyleSheet(
            f"QPushButton {{ background-color: {t['accent']}; color: #ffffff; "
            f"border: 1px solid {t['accent_pressed']}; border-radius: 5px; padding: 5px 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {t['accent_hover']}; }}"
        )
        btn_save.clicked.connect(lambda _checked=False: diag.accept())
        btn_box.addStretch()
        btn_box.addWidget(btn_cancel)
        btn_box.addWidget(btn_save)
        form.addRow(btn_box)

        diag._fields = (k_in, t_in, a_in, y_in, j_in)
        diag._btn_save = btn_save
        diag._btn_cancel = btn_cancel
        return diag

    def _add_entry_dialog(self):
        diag = self._build_add_entry_dialog()
        k_in, t_in, a_in, y_in, j_in = diag._fields

        if diag.exec() == QDialog.DialogCode.Accepted:
            k = k_in.text().strip()
            if not k:
                return
            authors = [a.strip() for a in a_in.text().split(" and ") if a.strip()] if a_in.text() else []
            item = ReferenceItem(
                citekey=k,
                title=t_in.text().strip(),
                authors=authors,
                year=y_in.text().strip(),
                journal=j_in.text().strip()
            )
            try:
                self.manager.add(item)
                self.manager.save()
                self._refresh_table()
            except Exception as exc:
                log_suppressed(_logger, f"Failed to save new reference entry '{k}'", exc)
                QMessageBox.critical(self, "Save Error", f"Failed to save reference entry:\n{exc}")
