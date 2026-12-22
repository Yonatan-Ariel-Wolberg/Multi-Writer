"""
Multi-Writer — Quick Citation Picker Dialog
======================================================================
Module:       multi_writer.references.picker
Layer:        References
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: optional PySide6 (or PyQt6) via multi_writer.ui.qt_compat;
              multi_writer.references.manager

Purpose:
    Implements the modal quick-citation picker dialog triggered from the main
    editor to search the project's ReferenceManager library and insert a
    formatted citation key (Pandoc Markdown, LaTeX, or inline APA).

Key Invariants & Design Notes:
    - PySide6-first via qt_compat with zero direct PyQt6 imports and headless
      dummy widgets so dialog filtering and signal emission can be unit-tested
      without an X11/Wayland display server.
    - Stores raw citekeys in Qt.ItemDataRole.UserRole rather than parsing
      display labels, preventing breakage on titles containing brackets.
"""

from typing import Optional
from ..ui.qt_compat import (
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    QtWidgets,
    QtCore,
    Signal,
    pyqtSignal,
)
from .manager import ReferenceManager, ReferenceItem

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None:
    QDialog = QtWidgets.QDialog
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QLineEdit = QtWidgets.QLineEdit
    QListWidget = QtWidgets.QListWidget
    QListWidgetItem = QtWidgets.QListWidgetItem
    QPushButton = QtWidgets.QPushButton
    QRadioButton = QtWidgets.QRadioButton
    QButtonGroup = QtWidgets.QButtonGroup
    QLabel = QtWidgets.QLabel
    Qt = QtCore.Qt
else:
    # Minimal headless shims mirror QDialog/QListWidget/QRadioButton APIs for display-free CI tests
    class _DummyItem:
        def __init__(self, text=""):
            self._text = str(text)
            self._data = {}

        def text(self):
            return self._text

        def setData(self, role, value):
            self._data[role] = value

        def data(self, role):
            return self._data.get(role)

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._text = str(args[0]) if args and isinstance(args[0], str) else ""
            self._checked = False
            self._items = []
            self._current = None
            self.textChanged = pyqtSignal(str)
            self.itemDoubleClicked = pyqtSignal(object)
            self.clicked = pyqtSignal()

        def setWindowTitle(self, *a): pass
        def resize(self, *a): pass
        def addWidget(self, *a): pass
        def addLayout(self, *a): pass
        def addStretch(self, *a): pass
        def addButton(self, *a): pass
        def setPlaceholderText(self, *a): pass
        def setChecked(self, val): self._checked = bool(val)
        def isChecked(self): return self._checked
        def clear(self):
            self._items.clear()
            self._current = None
        def addItem(self, item):
            self._items.append(item)
            if self._current is None:
                self._current = item
        def currentItem(self): return self._current
        def accept(self): pass
        def reject(self): pass

    class _DummyQt:
        class ItemDataRole:
            UserRole = 256

    QDialog = _DummyWidget
    QVBoxLayout = _DummyWidget
    QHBoxLayout = _DummyWidget
    QLineEdit = _DummyWidget
    QListWidget = _DummyWidget
    QListWidgetItem = _DummyItem
    QPushButton = _DummyWidget
    QRadioButton = _DummyWidget
    QButtonGroup = _DummyWidget
    QLabel = _DummyWidget
    Qt = _DummyQt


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
            # Stash raw citekey in UserRole so extraction never depends on parsing formatted display text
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
            # Emit selected citation before accept() so editor slots process it prior to dialog teardown
            self.citation_selected.emit(self._get_formatted_citation(citekey))
            self.accept()

    def _on_item_double_click(self, item):
        citekey = item.data(Qt.ItemDataRole.UserRole)
        self.citation_selected.emit(self._get_formatted_citation(citekey))
        self.accept()
