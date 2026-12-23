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
from typing import Any, Dict, List, Optional, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from ..ui.theme import get_theme_tokens, normalize_theme_mode
from .manager import (
    CollectionNode,
    ReferenceItem,
    ReferenceManager,
    audit_project_citations,
    clean_mendeley_bibtex,
    extract_pdf_annotations,
    fetch_identifier_metadata,
    format_pdf_annotations_markdown,
)
from .pdf_reader import LocalPdfReaderWidget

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
    QInputDialog = QtWidgets.QInputDialog
    QLabel = QtWidgets.QLabel
    QLineEdit = QtWidgets.QLineEdit
    QListWidget = QtWidgets.QListWidget
    QListWidgetItem = QtWidgets.QListWidgetItem
    QMessageBox = QtWidgets.QMessageBox
    QPushButton = QtWidgets.QPushButton
    QSplitter = QtWidgets.QSplitter
    QTableWidget = QtWidgets.QTableWidget
    QTableWidgetItem = QtWidgets.QTableWidgetItem
    QTabWidget = QtWidgets.QTabWidget
    QTextEdit = QtWidgets.QTextEdit
    QTreeWidget = QtWidgets.QTreeWidget
    QTreeWidgetItem = QtWidgets.QTreeWidgetItem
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
            if name.endswith("Changed") or name in ("clicked", "returnPressed", "itemClicked", "itemDoubleClicked"):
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

    class _DummyTreeWidgetItem:
        def __init__(self, labels=None):
            if isinstance(labels, (list, tuple)):
                self._texts = [str(x) for x in labels]
            elif labels is not None:
                self._texts = [str(labels)]
            else:
                self._texts = [""]
            self._data: Dict[tuple, Any] = {}
            self._children: List["_DummyTreeWidgetItem"] = []
            self._parent: Optional["_DummyTreeWidgetItem"] = None
            self._expanded: bool = True

        def text(self, col: int = 0) -> str:
            return self._texts[col] if 0 <= col < len(self._texts) else ""

        def setText(self, col: int, val: str) -> None:
            while len(self._texts) <= col:
                self._texts.append("")
            self._texts[col] = str(val)

        def setData(self, col: int, role: int, value: Any) -> None:
            self._data[(int(col), int(role))] = value

        def data(self, col: int, role: int) -> Any:
            return self._data.get((int(col), int(role)))

        def addChild(self, child: "_DummyTreeWidgetItem") -> None:
            child._parent = self
            self._children.append(child)

        def childCount(self) -> int:
            return len(self._children)

        def child(self, idx: int) -> Optional["_DummyTreeWidgetItem"]:
            return self._children[idx] if 0 <= idx < len(self._children) else None

        def parent(self) -> Optional["_DummyTreeWidgetItem"]:
            return self._parent

        def setExpanded(self, flag: bool) -> None:
            self._expanded = bool(flag)

    class _DummyTreeWidget(_DummyWidget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._top_items: List[_DummyTreeWidgetItem] = []
            self._current_item: Optional[_DummyTreeWidgetItem] = None

        def clear(self) -> None:
            self._top_items.clear()
            self._current_item = None

        def addTopLevelItem(self, item: _DummyTreeWidgetItem) -> None:
            self._top_items.append(item)

        def topLevelItemCount(self) -> int:
            return len(self._top_items)

        def topLevelItem(self, idx: int) -> Optional[_DummyTreeWidgetItem]:
            return self._top_items[idx] if 0 <= idx < len(self._top_items) else None

        def currentItem(self) -> Optional[_DummyTreeWidgetItem]:
            return self._current_item

        def setCurrentItem(self, item: Optional[_DummyTreeWidgetItem]) -> None:
            prev = self._current_item
            self._current_item = item
            if "currentItemChanged" in self._signals:
                self._signals["currentItemChanged"].emit(item, prev)

        def expandAll(self) -> None:
            pass

    class _DummyListWidget(_DummyWidget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._list_items: List[Any] = []
            self._current_row = -1

        def clear(self) -> None:
            self._list_items.clear()
            self._current_row = -1

        def addItem(self, item: Any) -> None:
            self._list_items.append(item)

        def count(self) -> int:
            return len(self._list_items)

        def item(self, row: int) -> Any:
            return self._list_items[row] if 0 <= row < len(self._list_items) else None

        def currentRow(self) -> int:
            return self._current_row

        def setCurrentRow(self, row: int) -> None:
            self._current_row = int(row)

    class QInputDialog:
        @staticmethod
        def getText(*_a, **_k):
            return ("", False)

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
    QTreeWidget = _DummyTreeWidget
    QTreeWidgetItem = _DummyTreeWidgetItem
    QListWidget = _DummyListWidget
    QListWidgetItem = _DummyWidget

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

        class ItemDataRole:
            UserRole = 256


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
        self._pdf_tab_index: int = 3
        self._active_filter: Tuple[str, str] = ("all", "")
        self._last_manager_id: int = id(manager)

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

        self.btn_clean_mendeley = QPushButton("Clean Import Mendeley .bib")
        self.btn_clean_mendeley.setToolTip(
            "Clean Mendeley BibTeX export corruptions (escaped chars, mangled DOIs, broken years/pages, duplicate keys) and import"
        )
        self.btn_clean_mendeley.clicked.connect(lambda _checked=False: self._on_clean_import_mendeley_clicked())

        self.btn_export_bib = QPushButton("Export .bib")
        self.btn_export_bib.clicked.connect(lambda _checked=False: self._export_bib())

        self.btn_export_ris = QPushButton("Export RIS")
        self.btn_export_ris.setToolTip("Export library to standard RIS (.ris) format")
        self.btn_export_ris.clicked.connect(lambda _checked=False: self._on_export_ris_clicked())

        self.btn_export_csl = QPushButton("Export CSL-JSON")
        self.btn_export_csl.setToolTip("Export library to standard CSL-JSON (.json) format")
        self.btn_export_csl.clicked.connect(lambda _checked=False: self._on_export_csl_json_clicked())

        self.btn_add_ref = QPushButton("Add Entry")
        self.btn_add_ref.clicked.connect(lambda _checked=False: self._add_entry_dialog())

        self.btn_insert = QPushButton("Insert [@key]")
        self.btn_insert.clicked.connect(lambda _checked=False: self._insert_active_citation())

        toolbar.addWidget(self.search_input)
        toolbar.addWidget(self.btn_import)
        toolbar.addWidget(self.btn_auto_zotero)
        toolbar.addWidget(self.btn_clean_mendeley)
        toolbar.addWidget(self.btn_export_bib)
        toolbar.addWidget(self.btn_export_ris)
        toolbar.addWidget(self.btn_export_csl)
        toolbar.addWidget(self.btn_add_ref)
        toolbar.addWidget(self.btn_insert)
        layout.addLayout(toolbar)

        # Row 2: JabRef / Zotero Pro Toolbar (Duplicates, Offline PDF Reader, Citation Audit, PDF Notes, Opt-In DOI/PMID Lookup)
        pro_bar = QHBoxLayout()

        self.btn_find_duplicates = QPushButton("Find & Merge Duplicates")
        self.btn_find_duplicates.setToolTip("Detect and merge duplicate references by DOI or title+year similarity")
        self.btn_find_duplicates.clicked.connect(lambda _checked=False: self._on_find_duplicates_clicked())

        self.btn_open_pdf_reader = QPushButton("Open PDF & Highlights")
        self.btn_open_pdf_reader.setToolTip("Open attached local PDF in offline reader & extract quote citations")
        self.btn_open_pdf_reader.clicked.connect(lambda _checked=False: self._on_open_pdf_reader_clicked())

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

        pro_bar.addWidget(self.btn_find_duplicates)
        pro_bar.addWidget(self.btn_open_pdf_reader)
        pro_bar.addWidget(self.btn_citation_audit)
        pro_bar.addWidget(self.btn_extract_pdf)
        pro_bar.addWidget(self.txt_lookup_id)
        pro_bar.addWidget(self.chk_allow_network)
        pro_bar.addWidget(self.btn_lookup_id)
        layout.addLayout(pro_bar)

        # 3-Pane Splitter: Collections & Tags Tree | Reference Table | Inspector Tabs
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left Pane: Zotero/Mendeley Collections & Tags Tree
        self.collections_panel = QWidget()
        col_layout = QVBoxLayout(self.collections_panel)
        col_layout.addWidget(QLabel("<b>Collections &amp; Tags</b>"))

        self.collections_tree_widget = QTreeWidget()
        self.collections_tree_widget.setHeaderHidden(True)
        self.collections_tree_widget.currentItemChanged.connect(self._on_tree_selection_changed)
        col_layout.addWidget(self.collections_tree_widget)

        col_btn_row1 = QHBoxLayout()
        self.btn_new_collection = QPushButton("+ Collection")
        self.btn_new_collection.setToolTip("Create a new collection (nested under selected collection if any)")
        self.btn_new_collection.clicked.connect(lambda _checked=False: self._on_new_collection_clicked())

        self.btn_rename_collection = QPushButton("Rename")
        self.btn_rename_collection.setToolTip("Rename selected collection")
        self.btn_rename_collection.clicked.connect(lambda _checked=False: self._on_rename_collection_clicked())
        col_btn_row1.addWidget(self.btn_new_collection)
        col_btn_row1.addWidget(self.btn_rename_collection)
        col_layout.addLayout(col_btn_row1)

        col_btn_row2 = QHBoxLayout()
        self.btn_delete_collection = QPushButton("Delete")
        self.btn_delete_collection.setToolTip("Delete selected collection (references remain in library)")
        self.btn_delete_collection.clicked.connect(lambda _checked=False: self._on_delete_collection_clicked())

        self.btn_assign_collection = QPushButton("Assign Selected")
        self.btn_assign_collection.setToolTip("Assign selected reference(s) to the selected collection")
        self.btn_assign_collection.clicked.connect(lambda _checked=False: self._on_assign_selected_clicked())
        col_btn_row2.addWidget(self.btn_delete_collection)
        col_btn_row2.addWidget(self.btn_assign_collection)
        col_layout.addLayout(col_btn_row2)

        splitter.addWidget(self.collections_panel)

        # Center Pane: Table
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

        # Right-hand Inspector Tabs: Details & Preview | Raw BibTeX Editor | Audit & Notes | PDF Reader
        self.inspector_tabs = QTabWidget()

        # Tab A (index 0): Reference Details + Style Preview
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

        # Tab B (index 1): Raw BibTeX Editor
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

        # Tab C (index 2): Citation Audit & PDF Reading Notes Output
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

        # Tab D (index 3): Embedded Offline PDF Reader & Highlight Extractor
        self.pdf_reader = LocalPdfReaderWidget(self)
        self.pdf_reader.quote_extracted.connect(self._on_pdf_quote_extracted)
        self.pdf_reader.annotation_saved.connect(self._on_pdf_annotation_saved)
        pdf_tab_idx = self.inspector_tabs.addTab(self.pdf_reader, "PDF Reader")
        if isinstance(pdf_tab_idx, int) and pdf_tab_idx >= 0:
            self._pdf_tab_index = pdf_tab_idx

        splitter.addWidget(self.inspector_tabs)
        splitter.setSizes([210, 440, 360])
        layout.addWidget(splitter)

        # Parallel index mapping visual table rows to citekeys cleanly in both Qt and headless modes
        self.active_keys: List[str] = []
        self.refresh_collections_tree()
        self._refresh_table()
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    def shutdown(self) -> None:
        """Releases temporary PDF reader resources cleanly on widget close."""
        if hasattr(self, "pdf_reader") and hasattr(self.pdf_reader, "shutdown"):
            self.pdf_reader.shutdown()

    def _focus_audit_tab(self) -> None:
        """Switches the right-hand inspector to Tab C (Audit & Notes) when audit/PDF/lookup writes output."""
        if hasattr(self, "inspector_tabs") and hasattr(self.inspector_tabs, "setCurrentIndex"):
            self.inspector_tabs.setCurrentIndex(getattr(self, "_audit_tab_index", 2))

    def set_project(self, project: Any) -> None:
        """Binds active manuscript project for manuscript-wide citation auditing."""
        self.project = project

    def apply_theme(self, dark: Any = True, mode: Optional[str] = None) -> None:
        """Synchronizes ReferenceLibraryTab surfaces with Dark, Light, or Book Sepia (#faf4e6 / #f5eedf) mode."""
        if isinstance(dark, str):
            raw_m = dark.strip().lower()
            resolved_mode = "sepia" if "sepia" in raw_m else ("dark" if "dark" in raw_m else "light")
            self._theme_mode = normalize_theme_mode(mode=resolved_mode)
        else:
            self._theme_mode = normalize_theme_mode(mode=mode, dark=bool(dark))
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(dark=self._is_dark_theme, mode=self._theme_mode)

        if self._theme_mode == "sepia":
            ed_bg = t["editor_bg"]
            in_bg = t["input_bg"]
            tbl_bg = t["editor_bg"]
            tree_bg = t["surface"]
        elif self._is_dark_theme:
            ed_bg = "#0f172a"
            in_bg = t["surface"]
            tbl_bg = "#0f172a"
            tree_bg = t["surface"]
        else:
            ed_bg = "#ffffff"
            in_bg = "#ffffff"
            tbl_bg = "#ffffff"
            tree_bg = t["surface"]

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
        tree_css = (
            f"QTreeWidget {{ background-color: {tree_bg}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; padding: 4px; }}"
            f"QTreeWidget::item:selected {{ background-color: {t['selection_bg']}; color: {t['selection_text']}; }}"
        )
        btn_css = (
            f"QPushButton {{ background-color: {t['surface_alt']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; padding: 4px 8px; }}"
            f"QPushButton:hover {{ background-color: {t['hover_bg']}; border-color: {t['accent']}; }}"
        )

        for w in (self.txt_details, self.txt_style_preview, self.txt_raw_bibtex, self.txt_audit_output):
            w.setStyleSheet(editor_css)
        for w in (self.search_input, self.txt_lookup_id, self.cb_style):
            w.setStyleSheet(input_css)
        self.table.setStyleSheet(table_css)
        self.collections_tree_widget.setStyleSheet(tree_css)
        for btn in (
            self.btn_new_collection,
            self.btn_rename_collection,
            self.btn_delete_collection,
            self.btn_assign_collection,
            self.btn_find_duplicates,
            self.btn_clean_mendeley,
            self.btn_export_ris,
            self.btn_export_csl,
            self.btn_open_pdf_reader,
        ):
            btn.setStyleSheet(btn_css)
        if hasattr(self, "pdf_reader") and hasattr(self.pdf_reader, "apply_theme"):
            self.pdf_reader.apply_theme(self._theme_mode)

    # ------------------------------------------------------------------
    # Collections & Tags Sidebar Tree
    # ------------------------------------------------------------------

    def refresh_collections_tree(self) -> None:
        """Rebuilds the left-hand Collections & Tags tree from `self.manager`."""
        tree = self.collections_tree_widget
        tree.clear()

        total_count = len(self.manager.references)
        unfiled_count = len(self.manager.get_unfiled_items())

        all_item = QTreeWidgetItem([f"All References ({total_count})"])
        all_item.setData(0, Qt.ItemDataRole.UserRole, ("all", ""))
        tree.addTopLevelItem(all_item)

        unfiled_item = QTreeWidgetItem([f"Unfiled ({unfiled_count})"])
        unfiled_item.setData(0, Qt.ItemDataRole.UserRole, ("unfiled", ""))
        tree.addTopLevelItem(unfiled_item)

        cols_root = QTreeWidgetItem(["Collections"])
        cols_root.setData(0, Qt.ItemDataRole.UserRole, ("collections_root", ""))
        tree.addTopLevelItem(cols_root)

        def _populate_children(parent_widget_item: Any, parent_cid: Optional[str], visited: set) -> None:
            children_nodes = sorted(
                (
                    node
                    for node in self.manager.collections_tree.values()
                    if node.parent_id == parent_cid and node.id not in visited
                ),
                key=lambda n: n.name.lower(),
            )
            for node in children_nodes:
                visited.add(node.id)
                cnt = len(self.manager.get_collection_items(node.id, recursive=True))
                child_item = QTreeWidgetItem([f"{node.name} ({cnt})"])
                child_item.setData(0, Qt.ItemDataRole.UserRole, ("collection", node.id))
                parent_widget_item.addChild(child_item)
                _populate_children(child_item, node.id, visited)
                child_item.setExpanded(True)

        _populate_children(cols_root, None, set())
        cols_root.setExpanded(True)

        tags_root = QTreeWidgetItem(["Tags"])
        tags_root.setData(0, Qt.ItemDataRole.UserRole, ("tags_root", ""))
        tree.addTopLevelItem(tags_root)
        for tag in self.manager.list_all_tags():
            cnt = len(self.manager.filter_by_tag(tag))
            tag_item = QTreeWidgetItem([f"#{tag} ({cnt})"])
            tag_item.setData(0, Qt.ItemDataRole.UserRole, ("tag", tag))
            tags_root.addChild(tag_item)
        tags_root.setExpanded(True)

    def set_library_filter(self, kind: str = "all", value: str = "") -> None:
        """Applies a Collections/Tags tree filter (`all`, `unfiled`, `collection`, `tag`) and refreshes table."""
        self._active_filter = (str(kind or "all"), str(value or ""))
        self._refresh_table()

    def _selected_tree_collection_id(self) -> Optional[str]:
        item = self.collections_tree_widget.currentItem()
        if item is None:
            return None
        payload = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(payload, (tuple, list)) and len(payload) == 2 and payload[0] == "collection":
            return str(payload[1])
        return None

    def _on_tree_selection_changed(self, current: Any, _previous: Any = None) -> None:
        if current is None:
            return
        payload = current.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(payload, (tuple, list)) or len(payload) != 2:
            return
        kind, val = str(payload[0]), str(payload[1])
        if kind in ("all", "unfiled", "collection", "tag"):
            self._active_filter = (kind, val)
            self._refresh_table()
        elif kind in ("collections_root", "tags_root"):
            self._active_filter = ("all", "")
            self._refresh_table()

    def create_collection(self, name: str, parent_id: Optional[str] = None) -> CollectionNode:
        """Creates a nested or root collection, persists atomically, and updates tree UI."""
        node = self.manager.create_collection(name, parent_id=parent_id)
        self.manager.save()
        self.refresh_collections_tree()
        return node

    def rename_collection(self, cid: str, new_name: str) -> Optional[CollectionNode]:
        """Renames an existing collection, persists atomically, and updates tree UI."""
        node = self.manager.rename_collection(cid, new_name)
        if node is not None:
            self.manager.save()
            self.refresh_collections_tree()
        return node

    def delete_collection(self, cid: str) -> bool:
        """Deletes a collection, resets filter if active, persists atomically, and refreshes UI."""
        deleted = self.manager.delete_collection(cid)
        if deleted:
            if self._active_filter == ("collection", cid):
                self._active_filter = ("all", "")
            self.manager.save()
            self.refresh_collections_tree()
            self._refresh_table()
        return deleted

    def assign_selected_to_collection(self, cid: str) -> int:
        """Assigns currently selected reference table row(s) (or `_selected_citekey`) to `cid`."""
        selected_keys: List[str] = []
        for idx in self.table.selectionModel().selectedRows():
            r = idx.row()
            if 0 <= r < len(self.active_keys):
                selected_keys.append(self.active_keys[r])
        if not selected_keys and self._selected_citekey and self._selected_citekey in self.manager.references:
            selected_keys.append(self._selected_citekey)
        assigned = 0
        for key in dict.fromkeys(selected_keys):
            if self.manager.assign_to_collection(key, cid):
                assigned += 1
        if assigned:
            self.manager.save()
            self.refresh_collections_tree()
            self._refresh_table()
        return assigned

    def _on_new_collection_clicked(self) -> None:
        parent_cid = self._selected_tree_collection_id()
        prompt_lbl = (
            f"New sub-collection under '{self.manager.collections_tree[parent_cid].name}':"
            if parent_cid and parent_cid in self.manager.collections_tree
            else "New collection name:"
        )
        name, ok = QInputDialog.getText(self, "New Collection", prompt_lbl)
        if ok and str(name or "").strip():
            try:
                self.create_collection(str(name).strip(), parent_id=parent_cid)
            except Exception as exc:
                log_suppressed(_logger, "Failed to create reference collection", exc)
                QMessageBox.warning(self, "Collection Error", f"Could not create collection:\n{exc}")

    def _on_rename_collection_clicked(self) -> None:
        cid = self._selected_tree_collection_id()
        if not cid or cid not in self.manager.collections_tree:
            QMessageBox.information(self, "Rename Collection", "Select a collection in the tree first.")
            return
        old_name = self.manager.collections_tree[cid].name
        echo_normal = getattr(getattr(QLineEdit, "EchoMode", None), "Normal", 0)
        new_name, ok = QInputDialog.getText(
            self,
            "Rename Collection",
            "New collection name:",
            echo_normal,
            old_name,
        )
        if ok and str(new_name or "").strip():
            try:
                self.rename_collection(cid, str(new_name).strip())
            except Exception as exc:
                log_suppressed(_logger, f"Failed to rename collection {cid}", exc)
                QMessageBox.warning(self, "Rename Error", f"Could not rename collection:\n{exc}")

    def _on_delete_collection_clicked(self) -> None:
        cid = self._selected_tree_collection_id()
        if not cid or cid not in self.manager.collections_tree:
            QMessageBox.information(self, "Delete Collection", "Select a collection in the tree first.")
            return
        cname = self.manager.collections_tree[cid].name
        reply = QMessageBox.question(
            self,
            "Delete Collection",
            f"Delete collection '{cname}' (and any sub-collections)?\nReferences will remain in All References.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.delete_collection(cid)

    def _on_assign_selected_clicked(self) -> None:
        cid = self._selected_tree_collection_id()
        if not cid or cid not in self.manager.collections_tree:
            QMessageBox.information(self, "Assign to Collection", "Select a target collection in the tree first.")
            return
        assigned = self.assign_selected_to_collection(cid)
        if assigned == 0:
            QMessageBox.information(self, "Assign to Collection", "Select one or more references in the table first.")

    def _refresh_table(self, *_args):
        if id(self.manager) != self._last_manager_id:
            self._last_manager_id = id(self.manager)
            self._active_filter = ("all", "")
            self.refresh_collections_tree()

        kind, val = self._active_filter
        if kind == "unfiled":
            base_refs = self.manager.get_unfiled_items()
        elif kind == "collection":
            if val in self.manager.collections_tree:
                base_refs = self.manager.get_collection_items(val, recursive=True)
            else:
                self._active_filter = ("all", "")
                base_refs = self.manager.all_items()
        elif kind == "tag":
            base_refs = self.manager.filter_by_tag(val)
        else:
            base_refs = self.manager.all_items()

        query = self.search_input.text().strip()
        if query:
            allowed_keys = {r.citekey for r in self.manager.search(query)}
            refs = [r for r in base_refs if r.citekey in allowed_keys]
        else:
            refs = base_refs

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
                if ref.collections:
                    col_names = [
                        self.manager.collections_tree[c].name
                        if c in self.manager.collections_tree else c
                        for c in ref.collections
                    ]
                    details += f"Collections: {', '.join(col_names)}\n"
                if ref.tags:
                    details += f"Tags: {', '.join(ref.tags)}\n"
                if ref.pdf_path:
                    details += f"PDF: {ref.pdf_path}\n"
                if ref.highlights:
                    details += f"Highlights: {len(ref.highlights)}\n"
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
            self.refresh_collections_tree()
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
            self.refresh_collections_tree()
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
                self.refresh_collections_tree()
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
                self.refresh_collections_tree()
                self._refresh_table()
                QMessageBox.information(
                    self, "Zotero Sync Complete",
                    f"Successfully imported {count} references from your local Zotero library!"
                )
            except Exception as exc:
                log_suppressed(_logger, f"Failed to import Zotero SQLite {zotero_path}", exc)
                QMessageBox.critical(self, "Zotero Import Error", f"Failed to import Zotero library:\n{exc}")

    # ------------------------------------------------------------------
    # Wave G: Mendeley Cleaner, Duplicate Merger, RIS/CSL-JSON & PDF Reader
    # ------------------------------------------------------------------

    def clean_import_mendeley_bibtex(self, filepath_or_content: str) -> Tuple[int, Dict[str, int]]:
        """Cleans Mendeley BibTeX export bugs, imports entries, saves, and reports repair counts."""
        count, stats = self.manager.import_mendeley_bibtex(filepath_or_content)
        self.manager.save()
        self.refresh_collections_tree()
        self._refresh_table()
        lines = [
            "=== Mendeley BibTeX Clean Import Report ===",
            f"Entries Imported:             {count}",
            f"Total Repairs Applied:        {stats.get('total_repairs', 0)}",
            f"  Escaped chars fixed:        {stats.get('escaped_chars_fixed', 0)}",
            f"  Mangled DOIs fixed:         {stats.get('mangled_dois_fixed', 0)}",
            f"  Double-braced fields fixed: {stats.get('double_braced_fields_fixed', 0)}",
            f"  Empty fields removed:       {stats.get('empty_fields_removed', 0)}",
            f"  Duplicate fields removed:   {stats.get('duplicate_fields_removed', 0)}",
            f"  Duplicate citekeys fixed:   {stats.get('duplicate_citekeys_fixed', 0)}",
        ]
        self.txt_audit_output.setPlainText("\n".join(lines))
        self._focus_audit_tab()
        return count, stats

    def _on_clean_import_mendeley_clicked(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Clean Import Mendeley BibTeX",
            "",
            "BibTeX Files (*.bib);;All Files (*)",
        )
        if not path:
            return
        try:
            count, stats = self.clean_import_mendeley_bibtex(path)
            QMessageBox.information(
                self,
                "Mendeley Clean Import Complete",
                f"Imported {count} references with {stats.get('total_repairs', 0)} Mendeley repair(s).",
            )
        except Exception as exc:
            log_suppressed(_logger, f"Failed clean Mendeley BibTeX import from {path}", exc)
            QMessageBox.critical(self, "Import Error", f"Failed to clean/import Mendeley BibTeX:\n{exc}")

    def _build_duplicates_dialog(self, groups: List[Dict[str, Any]]) -> Any:
        """Constructs a 3-theme-styled Duplicate Finder & Merger review dialog."""
        diag = QDialog(self)
        diag.setWindowTitle("Find & Merge Duplicate References")
        t = get_theme_tokens(dark=self._is_dark_theme, mode=getattr(self, "_theme_mode", None))
        diag.setStyleSheet(
            f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
            f"QLabel {{ color: {t['text']}; background: transparent; }}"
            f"QListWidget {{ background-color: {t['editor_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; }}"
            f"QPushButton {{ background-color: {t['surface_alt']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; padding: 5px 12px; }}"
        )
        v_layout = QVBoxLayout(diag)
        v_layout.addWidget(QLabel(f"<b>Detected {len(groups)} duplicate reference group(s):</b>"))
        lst = QListWidget()
        for grp in groups:
            prim = grp["primary_key"]
            dups = ", ".join(grp["duplicate_keys"])
            reason = grp["reason"]
            conf = grp["confidence"]
            lst.addItem(f"Keep [{prim}] <- merge [{dups}] ({reason}, {conf:.0%})")
        v_layout.addWidget(lst)

        btn_row = QHBoxLayout()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(lambda _checked=False: diag.reject())
        btn_merge = QPushButton("Merge All Duplicates")
        btn_merge.setStyleSheet(
            f"QPushButton {{ background-color: {t['accent']}; color: #ffffff; "
            f"border: 1px solid {t['accent_pressed']}; border-radius: 5px; padding: 5px 12px; font-weight: 600; }}"
        )
        btn_merge.clicked.connect(lambda _checked=False: diag.accept())
        btn_row.addStretch()
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_merge)
        v_layout.addLayout(btn_row)
        diag._btn_merge = btn_merge
        diag._btn_cancel = btn_cancel
        return diag

    def find_and_merge_duplicates(self, auto_merge: bool = False) -> List[Dict[str, Any]]:
        """Finds candidate duplicate clusters and optionally merges all clusters atomically."""
        groups = self.manager.find_duplicates()
        lines = [f"=== Duplicate Reference Scan ({len(groups)} group(s)) ==="]
        for grp in groups:
            lines.append(
                f"  Primary: {grp['primary_key']} | Merge: {', '.join(grp['duplicate_keys'])} "
                f"({grp['reason']}, confidence={grp['confidence']:.2f})"
            )
        if auto_merge and groups:
            merged_count = 0
            for grp in groups:
                if self.manager.merge_duplicates(grp["primary_key"], grp["duplicate_keys"]) is not None:
                    merged_count += len(grp["duplicate_keys"])
            lines.append(f"\nMerged {merged_count} duplicate record(s) into {len(groups)} primary reference(s).")
            self.refresh_collections_tree()
            self._refresh_table()
        elif not groups:
            lines.append("No duplicate references detected.")
        self.txt_audit_output.setPlainText("\n".join(lines))
        self._focus_audit_tab()
        return groups

    def _on_find_duplicates_clicked(self) -> None:
        groups = self.find_and_merge_duplicates(auto_merge=False)
        if not groups:
            QMessageBox.information(self, "Duplicate Finder", "No duplicate references were detected.")
            return
        diag = self._build_duplicates_dialog(groups)
        if diag.exec() == QDialog.DialogCode.Accepted:
            for grp in groups:
                self.manager.merge_duplicates(grp["primary_key"], grp["duplicate_keys"])
            self.refresh_collections_tree()
            self._refresh_table()
            QMessageBox.information(
                self,
                "Duplicates Merged",
                f"Successfully merged {len(groups)} duplicate reference group(s).",
            )

    def export_ris(self, output_path: Optional[str] = None, keys: Optional[List[str]] = None) -> str:
        """Exports references as standard RIS (writing atomically when `output_path` is provided)."""
        return self.manager.export_ris(keys=keys, output_path=output_path)

    def _on_export_ris_clicked(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export RIS File", "references.ris", "RIS Files (*.ris)")
        if not path:
            return
        try:
            self.export_ris(output_path=path)
            QMessageBox.information(self, "Exported RIS", f"Library exported to RIS:\n{path}")
        except Exception as exc:
            log_suppressed(_logger, f"Failed to export RIS to {path}", exc)
            QMessageBox.critical(self, "Export Error", f"Failed to export RIS file:\n{exc}")

    def export_csl_json(self, output_path: Optional[str] = None, keys: Optional[List[str]] = None) -> str:
        """Exports references as standard CSL-JSON (writing atomically when `output_path` is provided)."""
        return self.manager.export_csl_json(keys=keys, output_path=output_path)

    def _on_export_csl_json_clicked(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export CSL-JSON File",
            "references.csl.json",
            "CSL-JSON Files (*.json)",
        )
        if not path:
            return
        try:
            self.export_csl_json(output_path=path)
            QMessageBox.information(self, "Exported CSL-JSON", f"Library exported to CSL-JSON:\n{path}")
        except Exception as exc:
            log_suppressed(_logger, f"Failed to export CSL-JSON to {path}", exc)
            QMessageBox.critical(self, "Export Error", f"Failed to export CSL-JSON file:\n{exc}")

    def open_pdf_reader(self, citekey: Optional[str] = None, pdf_path: Optional[str] = None) -> int:
        """
        Opens a reference's local PDF inside the embedded `LocalPdfReaderWidget`
        tab and wires quote extraction directly back into the active editor.
        """
        target_key = citekey
        if not target_key:
            rows = self.table.selectionModel().selectedRows()
            if rows and 0 <= rows[0].row() < len(self.active_keys):
                target_key = self.active_keys[rows[0].row()]
            elif self._selected_citekey:
                target_key = self._selected_citekey

        ref = self.manager.get(target_key) if target_key else None
        resolved_pdf = pdf_path or (ref.pdf_path if ref is not None else "")
        if not resolved_pdf:
            resolved_pdf, _ = QFileDialog.getOpenFileName(
                self,
                "Select Local PDF for Reference",
                "",
                "PDF Files (*.pdf);;All Files (*)",
            )
        if not resolved_pdf:
            return 0
        if not os.path.isfile(resolved_pdf):
            QMessageBox.warning(self, "PDF Not Found", f"Local PDF file not found:\n{resolved_pdf}")
            return 0

        if ref is not None and ref.pdf_path != resolved_pdf:
            ref.pdf_path = resolved_pdf
            self.manager.save()

        pages = self.pdf_reader.load_pdf(
            resolved_pdf,
            citekey=ref.citekey if ref is not None else (target_key or ""),
            highlights=ref.highlights if ref is not None else None,
            reference_manager=self.manager,
        )
        self.inspector_tabs.setCurrentIndex(self._pdf_tab_index)
        return pages

    def _on_open_pdf_reader_clicked(self) -> None:
        try:
            self.open_pdf_reader()
        except Exception as exc:
            log_suppressed(_logger, "Failed opening local PDF reader", exc)
            QMessageBox.warning(self, "PDF Reader Error", f"Could not open local PDF:\n{exc}")

    def _on_pdf_quote_extracted(self, quote_citation: str) -> None:
        """Forwards extracted PDF highlight quote + citation directly into the active editor."""
        if quote_citation:
            self.insert_citation_to_editor.emit(quote_citation)

    def _on_pdf_annotation_saved(self, citekey: str, highlight_record: Dict[str, Any]) -> None:
        """Synchronizes saved PDF highlights back into the bound ReferenceItem and library storage."""
        if not citekey:
            return
        ref = self.manager.get(citekey)
        if ref is None:
            return
        hl_id = highlight_record.get("id")
        if not any(h.get("id") == hl_id for h in ref.highlights):
            ref.highlights.append(dict(highlight_record))
        self.manager.save()
        if self._selected_citekey == citekey:
            self._on_row_selected()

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
                self.refresh_collections_tree()
                self._refresh_table()
            except Exception as exc:
                log_suppressed(_logger, f"Failed to save new reference entry '{k}'", exc)
                QMessageBox.critical(self, "Save Error", f"Failed to save reference entry:\n{exc}")


# Backwards-compatible alias for Wave G callers referencing ReferenceManagerTab
ReferenceManagerTab = ReferenceLibraryTab
