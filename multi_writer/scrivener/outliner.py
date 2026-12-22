"""
Multi-Writer — Scrivener Tabular Outliner View
======================================================================
Module:       multi_writer.scrivener.outliner
Layer:        Scrivener
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: optional PySide6 (or PyQt6) via multi_writer.ui.qt_compat;
              multi_writer.core.{project,chronology}

Purpose:
    Provides the 12-column Scrivener-style manuscript Outliner table with a
    toggleable Column Chooser menu, typed column sorting, inline QComboBox
    cell editors (Status, Label, Action/Reaction), target word progress bars,
    direct cell editing, and Move Up/Down or drag-reorder synced to Binder.

Key Invariants & Design Notes:
    - PySide6-first via qt_compat with zero direct PyQt6 imports and full
      headless dummy-widget shims.
    - Intercepts QTableWidget.sortItems() to run a pure-Python typed sort that
      re-populates rows and keeps `self.item_id_map` plus cell widgets 100%
      synchronized; suppresses Qt's implicit sort on `setSortingEnabled(True)`
      so initial Binder hierarchy order is never scrambled.
"""

from typing import Any, Dict, List, Optional, Tuple, Union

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
    QWidget = QtWidgets.QWidget
    QVBoxLayout = QtWidgets.QVBoxLayout
    QTableWidget = QtWidgets.QTableWidget
    QTableWidgetItem = QtWidgets.QTableWidgetItem
    QHeaderView = QtWidgets.QHeaderView
    QProgressBar = QtWidgets.QProgressBar
    QLabel = QtWidgets.QLabel
    QHBoxLayout = QtWidgets.QHBoxLayout
    QComboBox = QtWidgets.QComboBox
    QPushButton = QtWidgets.QPushButton
    QMenu = QtWidgets.QMenu
    QAbstractItemView = QtWidgets.QAbstractItemView
    Qt = QtCore.Qt
    QAction = QtGui.QAction
else:

    class _DummySignal:
        def __init__(self):
            self._cbs = []

        def connect(self, cb):
            self._cbs.append(cb)

        def emit(self, *a, **k):
            for cb in list(self._cbs):
                cb(*a, **k)

    class _DummySignalDescriptor:
        def __set_name__(self, owner, name):
            self._attr = f"_sig_{name}"

        def __get__(self, instance, owner=None):
            if instance is None:
                return self
            sig = instance.__dict__.get(self._attr)
            if sig is None:
                sig = _DummySignal()
                instance.__dict__[self._attr] = sig
            return sig

    def pyqtSignal(*args, **kwargs):
        return _DummySignalDescriptor()

    class QWidget:
        def __init__(self, *args, **kwargs):
            self._text = str(args[0]) if args and isinstance(args[0], str) else ""
            self._stylesheet = ""
            self._blocked = False
            self.clicked = _DummySignal()

        def setContentsMargins(self, *a, **k): pass
        def setSpacing(self, *a, **k): pass
        def addWidget(self, *a, **k): pass
        def addLayout(self, *a, **k): pass
        def addStretch(self, *a, **k): pass
        def setStyleSheet(self, css="", *a, **k): self._stylesheet = str(css)
        def styleSheet(self): return self._stylesheet
        def setText(self, txt): self._text = str(txt)
        def text(self): return self._text
        def setToolTip(self, *a, **k): pass
        def setFixedWidth(self, *a, **k): pass
        def setMenu(self, *a, **k): pass
        def blockSignals(self, b): self._blocked = bool(b)

    class QVBoxLayout(QWidget): pass
    class QHBoxLayout(QWidget): pass
    class QLabel(QWidget): pass
    class QPushButton(QWidget): pass

    class QComboBox(QWidget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._items: List[str] = []
            self.currentTextChanged = _DummySignal()

        def addItems(self, items):
            self._items.extend(items)
            if self._items and not self._text:
                self._text = self._items[0]

        def addItem(self, item):
            self._items.append(str(item))

        def findText(self, txt):
            return self._items.index(txt) if txt in self._items else -1

        def setCurrentText(self, txt):
            self._text = str(txt)
            if not self._blocked:
                self.currentTextChanged.emit(self._text)

        def currentText(self):
            return self._text

    class QAction:
        def __init__(self, text="", parent=None):
            self._text = text
            self._checkable = False
            self._checked = False
            self.toggled = _DummySignal()

        def setCheckable(self, b): self._checkable = bool(b)
        def setChecked(self, b): self._checked = bool(b)
        def isChecked(self): return self._checked

    class QMenu(QWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._actions = []

        def addAction(self, act):
            self._actions.append(act)
            return act

    class QProgressBar(QWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._val = 0
            self._fmt = ""

        def setValue(self, v): self._val = int(v)
        def value(self): return self._val
        def setFormat(self, f): self._fmt = str(f)

    class _DummyHeader:
        def __init__(self):
            self.sectionClicked = _DummySignal()

        def setSectionResizeMode(self, *a, **k): pass
        def setSectionsClickable(self, *a, **k): pass

    class QHeaderView:
        class ResizeMode:
            ResizeToContents = 0
            Stretch = 1

    class QAbstractItemView:
        class DragDropMode:
            InternalMove = 1

        class SelectionMode:
            SingleSelection = 1

    class QTableWidget(QWidget):
        class SelectionBehavior:
            SelectRows = 0

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._col_count = 0
            self._row_count = 0
            self._headers: List[str] = []
            self._items: Dict[Tuple[int, int], Any] = {}
            self._cell_widgets: Dict[Tuple[int, int], Any] = {}
            self._hidden_cols: Dict[int, bool] = {}
            self._sorting_enabled = False
            self._current_row = -1
            self._header = _DummyHeader()
            self.itemDoubleClicked = _DummySignal()
            self.itemChanged = _DummySignal()

        def setColumnCount(self, n): self._col_count = int(n)
        def columnCount(self): return self._col_count
        def setHorizontalHeaderLabels(self, labels): self._headers = list(labels)
        def horizontalHeader(self): return self._header
        def setSelectionBehavior(self, *a): pass
        def setSelectionMode(self, *a): pass
        def setAlternatingRowColors(self, *a): pass
        def setDragEnabled(self, *a): pass
        def setAcceptDrops(self, *a): pass
        def setDragDropMode(self, *a): pass
        def setDefaultDropAction(self, *a): pass
        def setSortingEnabled(self, enabled: bool): self._sorting_enabled = bool(enabled)
        def isSortingEnabled(self): return self._sorting_enabled
        def setColumnHidden(self, col: int, hidden: bool): self._hidden_cols[int(col)] = bool(hidden)
        def isColumnHidden(self, col: int) -> bool: return bool(self._hidden_cols.get(int(col), False))
        def setRowCount(self, n):
            self._row_count = int(n)
            if self._row_count == 0:
                self._items.clear()
                self._cell_widgets.clear()
                self._current_row = -1
        def rowCount(self): return self._row_count
        def insertRow(self, r):
            self._row_count = max(self._row_count + 1, int(r) + 1)
        def setItem(self, r, c, it):
            it._row = int(r)
            it._col = int(c)
            self._items[(int(r), int(c))] = it
        def item(self, r, c):
            return self._items.get((int(r), int(c)))
        def setCellWidget(self, r, c, widget):
            self._cell_widgets[(int(r), int(c))] = widget
        def cellWidget(self, r, c):
            return self._cell_widgets.get((int(r), int(c)))
        def currentRow(self): return self._current_row
        def selectRow(self, r): self._current_row = int(r)

    class QTableWidgetItem:
        def __init__(self, text=""):
            self._text = str(text)
            self._flags = 1
            self._row = 0
            self._col = 0
            self._data: Dict[int, Any] = {}

        def text(self): return self._text
        def setText(self, txt): self._text = str(txt)
        def row(self): return self._row
        def column(self): return self._col
        def flags(self): return self._flags
        def setFlags(self, f): self._flags = f
        def setTextAlignment(self, *a): pass
        def setData(self, role, val): self._data[role] = val
        def data(self, role): return self._data.get(role)

    class Qt:
        class ItemFlag:
            ItemIsEditable = 1

        class AlignmentFlag:
            AlignCenter = 0

        class ItemDataRole:
            UserRole = 256

        class DropAction:
            MoveAction = 1

        class SortOrder:
            AscendingOrder = 0
            DescendingOrder = 1

from ..core.project import MultiWriterProject, BinderItem
from ..core.chronology import (
    _clamp_rating,
    get_item_custom_metadata,
    hydrate_project_metadata,
    persist_project_metadata,
)


class _ReorderableTableWidget(QTableWidget):
    """QTableWidget subclass that forwards internal row drops and column sorts to OutlinerView."""
    row_dropped = pyqtSignal(int, int)  # source_row, target_row

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._sort_callback = None

    def sortItems(self, column: int, order=None):
        # Intercept Qt's native lexicographic sort so pure-Python typed sorting keeps item_id_map and cell widgets aligned
        if self._sort_callback is not None:
            ascending = True
            if order is not None and hasattr(Qt, "SortOrder"):
                ascending = (order == Qt.SortOrder.AscendingOrder)
            self._sort_callback(column, ascending)
            return
        if PYQT_AVAILABLE:
            super().sortItems(column, order)

    def dropEvent(self, event):
        if not PYQT_AVAILABLE:
            return
        src_row = self.currentRow()
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        tgt_row = self.rowAt(pos.y())
        if src_row >= 0 and tgt_row >= 0 and src_row != tgt_row:
            self.row_dropped.emit(src_row, tgt_row)
            event.accept()
            return
        event.ignore()


class OutlinerView(QWidget):
    open_document_requested = pyqtSignal(str)
    item_changed = pyqtSignal(str, str, str)
    order_changed = pyqtSignal(str, list)  # parent_id ("" for root), new_order

    ALL_COLUMNS: List[Tuple[str, str]] = [
        ("title", "Title"),
        ("synopsis", "Synopsis"),
        ("status", "Status"),
        ("label", "Label"),
        ("word_count", "Word Count"),
        ("target_progress", "Target / Progress"),
        ("pov", "POV"),
        ("location", "Location"),
        ("tension", "Tension"),
        ("action_reaction", "Action/Reaction"),
        ("story_date", "Story Date"),
        ("goal", "Goal"),
    ]
    STATUS_OPTIONS = ("To Do", "In Progress", "First Draft", "Revised", "Final")
    LABEL_OPTIONS = ("None", "Idea", "Chapter", "Scene", "Important", "Research")
    ACTION_REACTION_OPTIONS = ("Action", "Reaction")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project: Optional[MultiWriterProject] = None
        self.root_folder_id: Optional[str] = None
        self.item_id_map: List[str] = []
        self._is_dark_theme: bool = True
        self._visible_columns: Dict[str, bool] = {key: True for key, _ in self.ALL_COLUMNS}
        self._sort_state: Tuple[Optional[int], bool] = (None, True)
        self._is_sorting: bool = False
        self._suppress_auto_sort: bool = False
        self._column_actions: Dict[str, Any] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        header = QHBoxLayout()
        self.lbl_title = QLabel("<b>Manuscript Outliner</b>")
        header.addWidget(self.lbl_title)
        header.addStretch()

        self.btn_move_up = QPushButton("▲ Up")
        self.btn_move_up.setToolTip("Move selected row up in Binder order")
        self.btn_move_up.clicked.connect(lambda _checked=False: self.move_row_up())
        header.addWidget(self.btn_move_up)

        self.btn_move_down = QPushButton("▼ Down")
        self.btn_move_down.setToolTip("Move selected row down in Binder order")
        self.btn_move_down.clicked.connect(lambda _checked=False: self.move_row_down())
        header.addWidget(self.btn_move_down)

        self.btn_columns = QPushButton("Columns ▾")
        self.btn_columns.setToolTip("Show or hide Outliner columns")
        self._columns_menu = QMenu(self)
        for col_key, col_label in self.ALL_COLUMNS:
            act = QAction(col_label, self)
            act.setCheckable(True)
            act.setChecked(True)
            act.toggled.connect(lambda checked, k=col_key: self.set_column_visible(k, checked))
            self._columns_menu.addAction(act)
            self._column_actions[col_key] = act
        self.btn_columns.setMenu(self._columns_menu)
        header.addWidget(self.btn_columns)

        self.lbl_hint = QLabel("Double-click any row to open in editor")
        header.addWidget(self.lbl_hint)
        layout.addLayout(header)

        self.table = _ReorderableTableWidget()
        self.table.setColumnCount(len(self.ALL_COLUMNS))
        self.table.setHorizontalHeaderLabels([lbl for _, lbl in self.ALL_COLUMNS])

        for col_idx, (col_key, _) in enumerate(self.ALL_COLUMNS):
            mode = (
                QHeaderView.ResizeMode.Stretch
                if col_key == "synopsis"
                else QHeaderView.ResizeMode.ResizeToContents
            )
            self.table.horizontalHeader().setSectionResizeMode(col_idx, mode)

        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        if hasattr(self.table, "setAlternatingRowColors"):
            self.table.setAlternatingRowColors(True)
        if hasattr(self.table, "setDragEnabled"):
            self.table.setDragEnabled(True)
        if hasattr(self.table, "setAcceptDrops"):
            self.table.setAcceptDrops(True)
        if hasattr(self.table, "setDragDropMode") and hasattr(QAbstractItemView, "DragDropMode"):
            self.table.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        if hasattr(self.table, "setDefaultDropAction") and hasattr(Qt, "DropAction"):
            self.table.setDefaultDropAction(Qt.DropAction.MoveAction)

        # Sorting enabled via sortItems -> pure-Python sort_by_column (keeps item_id_map synced!)
        # Guard setSortingEnabled(True) because Qt immediately triggers an implicit sort on column 0 otherwise
        self.table._sort_callback = self._on_table_sort_items
        self._suppress_auto_sort = True
        try:
            self.table.setSortingEnabled(True)
        finally:
            self._suppress_auto_sort = False
        hdr = self.table.horizontalHeader()
        if hasattr(hdr, "setSectionsClickable"):
            hdr.setSectionsClickable(True)
        # In headless mode Qt's header-to-sortItems link doesn't exist, so wire sectionClicked directly
        if not PYQT_AVAILABLE and hasattr(hdr, "sectionClicked"):
            hdr.sectionClicked.connect(self._on_header_clicked)

        self.table.row_dropped.connect(self.reorder_row)
        self.table.itemDoubleClicked.connect(self._on_double_click)
        self.table.itemChanged.connect(self._on_item_changed)

        layout.addWidget(self.table)
        self.apply_theme(self._is_dark_theme)

    # ------------------------------------------------------------------
    # Column Resolution & Column Chooser
    # ------------------------------------------------------------------

    @classmethod
    def _resolve_column_index(cls, column: Union[int, str]) -> Optional[int]:
        if isinstance(column, int):
            return column if 0 <= column < len(cls.ALL_COLUMNS) else None
        norm = str(column or "").strip().lower()
        for idx, (key, label) in enumerate(cls.ALL_COLUMNS):
            if norm == key or norm == label.lower():
                return idx
        return None

    def set_column_visible(self, column: Union[int, str], visible: bool) -> bool:
        """Shows or hides an Outliner column by index, internal key, or display header."""
        idx = self._resolve_column_index(column)
        if idx is None:
            return False
        col_key = self.ALL_COLUMNS[idx][0]
        self._visible_columns[col_key] = bool(visible)
        self.table.setColumnHidden(idx, not bool(visible))
        act = self._column_actions.get(col_key)
        # Sync menu checkbox only when out of parity to avoid infinite QAction.toggled recursion
        if act is not None and act.isChecked() != bool(visible):
            act.setChecked(bool(visible))
        return True

    def toggle_column(self, column: Union[int, str]) -> Optional[bool]:
        idx = self._resolve_column_index(column)
        if idx is None:
            return None
        col_key = self.ALL_COLUMNS[idx][0]
        new_vis = not self._visible_columns.get(col_key, True)
        self.set_column_visible(idx, new_vis)
        return new_vis

    def get_visible_columns(self) -> List[str]:
        """Returns display labels of all currently visible columns in column order."""
        return [
            label
            for key, label in self.ALL_COLUMNS
            if self._visible_columns.get(key, True)
        ]

    # ------------------------------------------------------------------
    # Theme
    # ------------------------------------------------------------------

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        """Applies cohesive Dark, Light, or Book Sepia styling to the outliner header and table."""
        self._theme_mode = "sepia" if str(mode or "").strip().lower() == "sepia" else ("dark" if dark else "light")
        self._is_dark_theme = (self._theme_mode == "dark")
        if self._theme_mode == "sepia":
            self.lbl_title.setStyleSheet("color: #2f251b; font-size: 13px;")
            self.lbl_hint.setStyleSheet("color: #7c6d5a; font-size: 11px;")
            self.table.setStyleSheet("""
                QTableWidget {
                    background-color: #faf4e6;
                    alternate-background-color: #f5eedf;
                    color: #2f251b;
                    gridline-color: #d4c6ab;
                    border: 1px solid #d4c6ab;
                    border-radius: 6px;
                    selection-background-color: #e6d8be;
                    selection-color: #2f251b;
                }
                QHeaderView::section {
                    background-color: #eee6d4;
                    color: #2f251b;
                    border: 1px solid #d4c6ab;
                    padding: 5px 8px;
                    font-weight: bold;
                }
                QTableCornerButton::section {
                    background-color: #eee6d4;
                    border: 1px solid #d4c6ab;
                }
            """)
        elif self._is_dark_theme:
            self.lbl_title.setStyleSheet("color: #f8fafc; font-size: 13px;")
            self.lbl_hint.setStyleSheet("color: #94a3b8; font-size: 11px;")
            self.table.setStyleSheet("""
                QTableWidget {
                    background-color: #0f172a;
                    alternate-background-color: #162033;
                    color: #f8fafc;
                    gridline-color: #334155;
                    border: 1px solid #334155;
                    border-radius: 6px;
                    selection-background-color: #3730a3;
                    selection-color: #ffffff;
                }
                QHeaderView::section {
                    background-color: #1e293b;
                    color: #e2e8f0;
                    border: 1px solid #334155;
                    padding: 5px 8px;
                    font-weight: bold;
                }
                QTableCornerButton::section {
                    background-color: #1e293b;
                    border: 1px solid #334155;
                }
            """)
        else:
            self.lbl_title.setStyleSheet("color: #0f172a; font-size: 13px;")
            self.lbl_hint.setStyleSheet("color: #64748b; font-size: 11px;")
            self.table.setStyleSheet("""
                QTableWidget {
                    background-color: #ffffff;
                    alternate-background-color: #f8fafc;
                    color: #0f172a;
                    gridline-color: #e2e8f0;
                    border: 1px solid #cbd5e1;
                    border-radius: 6px;
                    selection-background-color: #dbeafe;
                    selection-color: #0f172a;
                }
                QHeaderView::section {
                    background-color: #f1f5f9;
                    color: #1e293b;
                    border: 1px solid #cbd5e1;
                    padding: 5px 8px;
                    font-weight: bold;
                }
                QTableCornerButton::section {
                    background-color: #f1f5f9;
                    border: 1px solid #cbd5e1;
                }
            """)

    # ------------------------------------------------------------------
    # Populate & Inline Cell Widgets
    # ------------------------------------------------------------------

    def populate(
        self,
        project: MultiWriterProject,
        root_folder_id: Optional[str] = None,
        explicit_item_ids: Optional[List[str]] = None,
    ):
        self.project = project
        self.root_folder_id = root_folder_id
        hydrate_project_metadata(project)

        if explicit_item_ids is not None:
            items_to_show = [iid for iid in explicit_item_ids if iid in project.items]
        elif root_folder_id and root_folder_id in project.items:
            items_to_show = project.get_all_descendant_ids(root_folder_id)
        else:
            items_to_show = []
            for r_id in project.root_item_ids:
                items_to_show.append(r_id)
                items_to_show.extend(project.get_all_descendant_ids(r_id))

        self.item_id_map.clear()
        # Block signals and disable sorting during row construction so Qt neither fires edits nor re-sorts mid-loop
        self.table.blockSignals(True)
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)

        row = 0
        for item_id in items_to_show:
            if item_id not in project.items:
                continue
            item = project.items[item_id]
            cm = get_item_custom_metadata(project, item_id)
            words = project.get_word_count(item_id) if item.type != "folder" else 0
            action_reaction = str(cm.get("action_reaction") or "Action")
            story_date = str(cm.get("story_date") or "")

            self.table.insertRow(row)
            self.item_id_map.append(item_id)

            prefix = "📁 " if item.type == "folder" else "📄 "
            t_item = QTableWidgetItem(f"{prefix}{item.title}")
            t_item.setFlags(t_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            t_item.setData(Qt.ItemDataRole.UserRole, item_id)

            s_item = QTableWidgetItem(item.synopsis)
            stat_item = QTableWidgetItem(item.status)
            lbl_item = QTableWidgetItem(item.label)
            w_item = QTableWidgetItem(str(words) if item.type != "folder" else "-")
            w_item.setFlags(w_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            w_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            pov_item = QTableWidgetItem(item.pov_character)
            loc_item = QTableWidgetItem(item.location)
            ten_item = QTableWidgetItem(str(item.tension_rating))
            ten_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            ar_item = QTableWidgetItem(action_reaction)
            date_item = QTableWidgetItem(story_date)
            goal_item = QTableWidgetItem(item.goal)

            # Populate backing QTableWidgetItems even for combo columns so headless/programmatic table reads work
            self.table.setItem(row, 0, t_item)
            self.table.setItem(row, 1, s_item)
            self.table.setItem(row, 2, stat_item)
            self.table.setItem(row, 3, lbl_item)
            self.table.setItem(row, 4, w_item)
            self.table.setItem(row, 6, pov_item)
            self.table.setItem(row, 7, loc_item)
            self.table.setItem(row, 8, ten_item)
            self.table.setItem(row, 9, ar_item)
            self.table.setItem(row, 10, date_item)
            self.table.setItem(row, 11, goal_item)

            # Inline Status QComboBox
            cb_status = QComboBox()
            cb_status.addItems(list(self.STATUS_OPTIONS))
            if item.status and cb_status.findText(item.status) < 0:
                cb_status.addItem(item.status)
            cb_status.blockSignals(True)
            cb_status.setCurrentText(item.status)
            cb_status.blockSignals(False)
            # Capture loop variables via default args (iid=item_id, r=row) to avoid Python late-binding closure bugs
            cb_status.currentTextChanged.connect(
                lambda val, iid=item_id, r=row: self._on_inline_combo_changed(iid, "status", val, r, 2)
            )
            self.table.setCellWidget(row, 2, cb_status)

            # Inline Label QComboBox
            cb_label = QComboBox()
            cb_label.addItems(list(self.LABEL_OPTIONS))
            if item.label and cb_label.findText(item.label) < 0:
                cb_label.addItem(item.label)
            cb_label.blockSignals(True)
            cb_label.setCurrentText(item.label)
            cb_label.blockSignals(False)
            cb_label.currentTextChanged.connect(
                lambda val, iid=item_id, r=row: self._on_inline_combo_changed(iid, "label", val, r, 3)
            )
            self.table.setCellWidget(row, 3, cb_label)

            # Inline Action/Reaction QComboBox
            cb_ar = QComboBox()
            cb_ar.addItems(list(self.ACTION_REACTION_OPTIONS))
            cb_ar.blockSignals(True)
            cb_ar.setCurrentText(action_reaction if action_reaction in self.ACTION_REACTION_OPTIONS else "Action")
            cb_ar.blockSignals(False)
            cb_ar.currentTextChanged.connect(
                lambda val, iid=item_id, r=row: self._on_inline_combo_changed(iid, "action_reaction", val, r, 9)
            )
            self.table.setCellWidget(row, 9, cb_ar)

            # Target / Progress cell
            if item.target_words > 0 and item.type != "folder":
                prog_bar = QProgressBar()
                pct = min(100, int((words / item.target_words) * 100))
                prog_bar.setValue(pct)
                prog_bar.setFormat(f"{pct}% ({item.target_words}w)")
                self.table.setCellWidget(row, 5, prog_bar)
            else:
                p_item = QTableWidgetItem("-")
                p_item.setFlags(p_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                p_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, 5, p_item)

            row += 1

        # Re-apply column visibility state and re-enable sorting cleanly without auto-resorting Binder order
        for col_idx, (col_key, _) in enumerate(self.ALL_COLUMNS):
            self.table.setColumnHidden(col_idx, not self._visible_columns.get(col_key, True))

        self._suppress_auto_sort = True
        try:
            self.table.setSortingEnabled(True)
        finally:
            self._suppress_auto_sort = False
        self.table.blockSignals(False)

    def _on_inline_combo_changed(self, item_id: str, field: str, val: str, row: int, col: int) -> None:
        if not self.project or item_id not in self.project.items:
            return
        binder_item = self.project.items[item_id]
        if field == "status":
            binder_item.status = val
        elif field == "label":
            binder_item.label = val
        elif field == "action_reaction":
            cm = get_item_custom_metadata(self.project, item_id)
            cm["action_reaction"] = val
            persist_project_metadata(self.project)
        else:
            return

        cell_item = self.table.item(row, col)
        # Mirror combo change onto the hidden backing QTableWidgetItem without re-triggering _on_item_changed
        if cell_item is not None:
            self.table.blockSignals(True)
            cell_item.setText(val)
            self.table.blockSignals(False)

        self.project.mark_dirty()
        self.project.save()
        self.item_changed.emit(item_id, field, val)

    # ------------------------------------------------------------------
    # Sorting (Pure-Python + Header Click Synchronized with item_id_map)
    # ------------------------------------------------------------------

    def _on_table_sort_items(self, col_idx: int, ascending: bool) -> None:
        if self._is_sorting or self._suppress_auto_sort:
            return
        self.sort_by_column(col_idx, ascending=ascending)

    def _on_header_clicked(self, col_idx: int) -> None:
        if self._is_sorting:
            return
        prev_col, prev_asc = self._sort_state
        ascending = (not prev_asc) if prev_col == col_idx else True
        self.sort_by_column(col_idx, ascending=ascending)

    def sort_by_column(self, column: Union[int, str], ascending: bool = True) -> List[str]:
        """
        Pure-Python typed column sort that keeps `self.item_id_map` and table rows
        100% synchronized across both headless and PyQt6 modes.
        """
        if not self.project or not self.item_id_map:
            return list(self.item_id_map)
        idx = self._resolve_column_index(column)
        if idx is None:
            return list(self.item_id_map)
        col_key = self.ALL_COLUMNS[idx][0]

        def _key_fn(item_id: str):
            item = self.project.items[item_id]
            cm = get_item_custom_metadata(self.project, item_id)
            if col_key == "title":
                return (item.title or "").lower()
            if col_key == "synopsis":
                return (item.synopsis or "").lower()
            if col_key == "status":
                return (item.status or "").lower()
            if col_key == "label":
                return (item.label or "").lower()
            if col_key == "word_count":
                # Sentinel -1 groups folders cleanly outside numeric scene word counts
                return self.project.get_word_count(item_id) if item.type != "folder" else -1
            if col_key == "target_progress":
                if item.target_words > 0 and item.type != "folder":
                    return self.project.get_word_count(item_id) / float(item.target_words)
                return -1.0
            if col_key == "pov":
                return (item.pov_character or "").lower()
            if col_key == "location":
                return (item.location or "").lower()
            if col_key == "tension":
                return int(item.tension_rating)
            if col_key == "action_reaction":
                return str(cm.get("action_reaction") or "Action").lower()
            if col_key == "story_date":
                return str(cm.get("story_date") or "")
            if col_key == "goal":
                return (item.goal or "").lower()
            return (item.title or "").lower()

        sorted_ids = sorted(self.item_id_map, key=_key_fn, reverse=not bool(ascending))
        self._sort_state = (idx, bool(ascending))
        # Guard against re-entrant sort callbacks while populate() re-enables table sorting
        self._is_sorting = True
        try:
            self.populate(self.project, root_folder_id=self.root_folder_id, explicit_item_ids=sorted_ids)
        finally:
            self._is_sorting = False
        return list(self.item_id_map)

    # ------------------------------------------------------------------
    # Move Row Up / Down & Drag-Reorder Synced to Binder Order
    # ------------------------------------------------------------------

    def move_row_up(self, row: Optional[int] = None) -> bool:
        """Moves the selected (or explicit `row`) item up by 1 position among its Binder siblings."""
        return self._move_row_delta(row, delta=-1)

    def move_row_down(self, row: Optional[int] = None) -> bool:
        """Moves the selected (or explicit `row`) item down by 1 position among its Binder siblings."""
        return self._move_row_delta(row, delta=+1)

    def _move_row_delta(self, row: Optional[int], delta: int) -> bool:
        if not self.project or not self.item_id_map:
            return False
        target_row = self.table.currentRow() if row is None else int(row)
        if target_row < 0 or target_row >= len(self.item_id_map):
            return False

        item_id = self.item_id_map[target_row]
        item = self.project.items.get(item_id)
        if item is None:
            return False

        parent_id = item.parent_id
        siblings = (
            self.project.items[parent_id].children
            if (parent_id and parent_id in self.project.items)
            else self.project.root_item_ids
        )
        if item_id not in siblings:
            return False

        old_idx = siblings.index(item_id)
        new_idx = old_idx + delta
        if new_idx < 0 or new_idx >= len(siblings):
            return False

        # Mutate canonical Binder order via project.move_item and repopulate so Binder/Corkboard/Outliner stay synced
        self.project.move_item(item_id, parent_id, index=new_idx)
        self.project.save()
        self.populate(self.project, root_folder_id=self.root_folder_id)
        if item_id in self.item_id_map:
            self.table.selectRow(self.item_id_map.index(item_id))

        new_order = list(
            self.project.items[parent_id].children
            if (parent_id and parent_id in self.project.items)
            else self.project.root_item_ids
        )
        self.order_changed.emit(parent_id or "", new_order)
        return True

    def reorder_row(self, source_row: int, target_row: int) -> bool:
        """Reorders `source_row` to `target_row`'s Binder position (supports drag-reorder)."""
        if not self.project or not self.item_id_map:
            return False
        if not (0 <= source_row < len(self.item_id_map)) or not (0 <= target_row < len(self.item_id_map)):
            return False
        if source_row == target_row:
            return False

        source_id = self.item_id_map[source_row]
        target_id = self.item_id_map[target_row]
        source_item = self.project.items.get(source_id)
        target_item = self.project.items.get(target_id)
        if not source_item or not target_item:
            return False

        try:
            if source_item.parent_id == target_item.parent_id:
                parent_id = target_item.parent_id
                siblings = (
                    self.project.items[parent_id].children
                    if (parent_id and parent_id in self.project.items)
                    else self.project.root_item_ids
                )
                target_idx = siblings.index(target_id)
                self.project.move_item(source_id, parent_id, index=target_idx)
            elif target_item.type == "folder":
                parent_id = target_id
                self.project.move_item(source_id, parent_id)
            else:
                parent_id = target_item.parent_id
                siblings = (
                    self.project.items[parent_id].children
                    if (parent_id and parent_id in self.project.items)
                    else self.project.root_item_ids
                )
                target_idx = siblings.index(target_id)
                self.project.move_item(source_id, parent_id, index=target_idx)
        except ValueError:
            return False

        self.project.save()
        self.populate(self.project, root_folder_id=self.root_folder_id)
        if source_id in self.item_id_map:
            self.table.selectRow(self.item_id_map.index(source_id))
        new_order = list(
            self.project.items[parent_id].children
            if (parent_id and parent_id in self.project.items)
            else self.project.root_item_ids
        )
        self.order_changed.emit(parent_id or "", new_order)
        return True

    # ------------------------------------------------------------------
    # Direct Cell Edits & Double-Click
    # ------------------------------------------------------------------

    def _on_item_changed(self, table_item: QTableWidgetItem):
        row = table_item.row()
        col = table_item.column()
        if not self.project or row < 0 or row >= len(self.item_id_map):
            return
        item_id = self.item_id_map[row]
        if item_id not in self.project.items:
            return
        binder_item = self.project.items[item_id]
        val = table_item.text().strip()
        persist_ext = False

        if col == 0:
            if val:
                binder_item.title = val
                self.item_changed.emit(item_id, "title", val)
            else:
                return
        elif col == 1:
            binder_item.synopsis = val
            self.item_changed.emit(item_id, "synopsis", val)
        elif col == 2:
            binder_item.status = val
            self.item_changed.emit(item_id, "status", val)
        elif col == 3:
            binder_item.label = val
            self.item_changed.emit(item_id, "label", val)
        elif col == 6:
            binder_item.pov_character = val
            self.item_changed.emit(item_id, "pov", val)
        elif col == 7:
            binder_item.location = val
            self.item_changed.emit(item_id, "location", val)
        elif col == 8:
            clamped = _clamp_rating(val, default=binder_item.tension_rating)
            binder_item.tension_rating = clamped
            self.item_changed.emit(item_id, "tension", str(clamped))
        elif col == 9:
            cm = get_item_custom_metadata(self.project, item_id)
            cm["action_reaction"] = val or "Action"
            persist_ext = True
            self.item_changed.emit(item_id, "action_reaction", cm["action_reaction"])
        elif col == 10:
            cm = get_item_custom_metadata(self.project, item_id)
            cm["story_date"] = val
            persist_ext = True
            self.item_changed.emit(item_id, "story_date", val)
        elif col == 11:
            binder_item.goal = val
            self.item_changed.emit(item_id, "goal", val)
        else:
            return

        self.project.mark_dirty()
        self.project.save()
        # Flush extended_metadata.json only when an extended column (action_reaction/story_date) changed
        if persist_ext:
            persist_project_metadata(self.project)

    def _on_double_click(self, table_item):
        row = table_item.row()
        if 0 <= row < len(self.item_id_map):
            doc_id = self.item_id_map[row]
            if self.project and doc_id in self.project.items and self.project.items[doc_id].type == "folder":
                return
            self.open_document_requested.emit(doc_id)
