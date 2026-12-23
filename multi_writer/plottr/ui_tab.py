"""
Multi-Writer — Plottr Visual Timeline Tab UI
======================================================================
Module:       multi_writer.plottr.ui_tab
Layer:        Plottr
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: optional PySide6 (or PyQt6) via multi_writer.ui.qt_compat;
              multi_writer.plottr.timeline, multi_writer.core.{project,recovery}

Purpose:
    Provides the interactive 2D Plottr matrix workspace tab (Plotlines x
    Story Beats) with template gallery, live multi-facet filter bar, card
    drag-and-drop reordering, color pickers, Series Bible JSON import/export,
    standalone HTML/SVG and Markdown exports, and bidirectional Binder linking.

Key Invariants & Design Notes:
    - PySide6-first via qt_compat with zero direct PyQt6 imports and full
      headless dummy-widget fallbacks for CI/unit testing without a display.
    - All timeline saves write atomically to `project.plottr_file`; switching
      projects resets in-memory state when `plottr.json` is absent so data
      never leaks across projects.
    - Supports Light, Dark, and Book Sepia (#faf4e6 / #f5eedf) themes via
      `get_theme_tokens()`, and handles Qt6 drag-and-drop non-destructively via
      CopyAction + deferred QTimer refresh so Qt never wipes swapped cells.
"""

import json
import os
from typing import Dict, List, Optional, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from ..ui.theme import get_theme_tokens, normalize_theme_mode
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
    QColorDialog = QtWidgets.QColorDialog
    QComboBox = QtWidgets.QComboBox
    QDialog = QtWidgets.QDialog
    QFileDialog = QtWidgets.QFileDialog
    QFormLayout = QtWidgets.QFormLayout
    QFrame = QtWidgets.QFrame
    QHBoxLayout = QtWidgets.QHBoxLayout
    QHeaderView = QtWidgets.QHeaderView
    QInputDialog = QtWidgets.QInputDialog
    QLabel = QtWidgets.QLabel
    QLineEdit = QtWidgets.QLineEdit
    QMessageBox = QtWidgets.QMessageBox
    QPushButton = QtWidgets.QPushButton
    QScrollArea = QtWidgets.QScrollArea
    QTableWidget = QtWidgets.QTableWidget
    QTableWidgetItem = QtWidgets.QTableWidgetItem
    QTextEdit = QtWidgets.QTextEdit
    QVBoxLayout = QtWidgets.QVBoxLayout
    QWidget = QtWidgets.QWidget
    Qt = QtCore.Qt
    QTimer = QtCore.QTimer
    QBrush = QtGui.QBrush
    QColor = QtGui.QColor
else:

    class _BoundSignal:
        def __init__(self):
            self._cbs = []

        def connect(self, cb):
            self._cbs.append(cb)

        def disconnect(self, cb=None):
            if cb is None:
                self._cbs.clear()
            elif cb in self._cbs:
                self._cbs.remove(cb)

        def emit(self, *a, **k):
            for cb in list(self._cbs):
                cb(*a, **k)

    class _SignalDescriptor:
        # Allocate one _BoundSignal per widget instance so headless tests never leak callbacks across tabs
        def __init__(self):
            self._attr = None
            self._direct = _BoundSignal()

        def __set_name__(self, owner, name):
            self._attr = f"__sig_{name}"

        def __get__(self, instance, owner=None):
            if instance is None:
                return self
            sig = instance.__dict__.get(self._attr)
            if sig is None:
                sig = _BoundSignal()
                instance.__dict__[self._attr] = sig
            return sig

        def connect(self, cb):
            self._direct.connect(cb)

        def emit(self, *a, **k):
            self._direct.emit(*a, **k)

    def pyqtSignal(*args, **kwargs):
        return _SignalDescriptor()

    class _DummyHeader:
        def setSectionResizeMode(self, *a):
            pass

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._text = str(args[0]) if args and isinstance(args[0], str) else ""
            self._stylesheet = ""
            self._items: List[str] = []
            self._cells: Dict[Tuple[int, int], "QTableWidgetItem"] = {}
            self._rows = 0
            self._cols = 0
            self._current_row = -1
            self._current_col = -1
            self._signals_blocked = False
            self._visible = True
            self.clicked = _BoundSignal()
            self.itemDoubleClicked = _BoundSignal()
            self.currentTextChanged = _BoundSignal()
            self.textChanged = _BoundSignal()

        def setWindowTitle(self, *a): pass
        def resize(self, *a): pass
        def setContentsMargins(self, *a): pass
        def setSpacing(self, *a): pass
        def setObjectName(self, *a): pass
        def setToolTip(self, *a): pass
        def setStyleSheet(self, css="", *a): self._stylesheet = str(css)
        def styleSheet(self): return self._stylesheet
        def setAlternatingRowColors(self, *a): pass
        def addWidget(self, *a): pass
        def addLayout(self, *a): pass
        def addStretch(self, *a): pass
        def addRow(self, *a): pass
        def setPlaceholderText(self, *a): pass
        def setVisible(self, v): self._visible = bool(v)
        def isVisible(self): return self._visible
        def setWidget(self, *a): pass
        def setWidgetResizable(self, *a): pass
        def setFrameShape(self, *a): pass
        def setVerticalScrollBarPolicy(self, *a): pass
        def setHorizontalScrollBarPolicy(self, *a): pass
        def setFixedHeight(self, *a): pass
        def setMinimumWidth(self, *a): pass
        def setMaximumWidth(self, *a): pass
        def setDragEnabled(self, *a): pass
        def setAcceptDrops(self, *a): pass
        def setDropIndicatorShown(self, *a): pass
        def setDragDropMode(self, *a): pass
        def setDefaultDropAction(self, *a): pass
        def setSelectionMode(self, *a): pass
        def setSelectionBehavior(self, *a): pass
        def blockSignals(self, b): self._signals_blocked = bool(b)
        def setPlainText(self, txt): self._text = str(txt)
        def toPlainText(self): return self._text
        def setText(self, txt):
            self._text = str(txt)
            if not self._signals_blocked:
                self.textChanged.emit(self._text)
        def text(self): return self._text
        def addItem(self, item, *a):
            self._items.append(str(item))
            if not self._text:
                self._text = str(item)
        def addItems(self, items):
            self._items.extend(str(i) for i in items)
            if self._items and not self._text:
                self._text = self._items[0]
        def count(self): return len(self._items)
        def itemText(self, idx): return self._items[idx] if 0 <= idx < len(self._items) else ""
        def findText(self, txt):
            try:
                return self._items.index(str(txt))
            except ValueError:
                return -1
        def setCurrentIndex(self, idx):
            if 0 <= idx < len(self._items):
                self._text = self._items[idx]
                if not self._signals_blocked:
                    self.currentTextChanged.emit(self._text)
        def currentIndex(self):
            return self.findText(self._text)
        def setCurrentText(self, txt):
            self._text = str(txt)
            if not self._signals_blocked:
                self.currentTextChanged.emit(self._text)
        def currentText(self): return self._text
        def clear(self):
            self._cells.clear()
            self._items.clear()
            self._text = ""
        def setRowCount(self, r): self._rows = r
        def setColumnCount(self, c): self._cols = c
        def rowCount(self): return self._rows
        def columnCount(self): return self._cols
        def currentRow(self): return self._current_row
        def currentColumn(self): return self._current_col
        def setCurrentCell(self, r, c):
            self._current_row = r
            self._current_col = c
        def setHorizontalHeaderLabels(self, labels): self._hlabels = list(labels)
        def setVerticalHeaderLabels(self, labels): self._vlabels = list(labels)
        def horizontalHeader(self): return _DummyHeader()
        def setItem(self, r, c, it):
            it._row = r
            it._col = c
            self._cells[(r, c)] = it
        def item(self, r, c): return self._cells.get((r, c))
        def setVerticalHeaderItem(self, r, it):
            self._vheaders = getattr(self, "_vheaders", {})
            self._vheaders[r] = it
        def verticalHeaderItem(self, r):
            return getattr(self, "_vheaders", {}).get(r)
        def accept(self): pass
        def reject(self): pass
        def rowAt(self, y): return int(y)
        def columnAt(self, x): return int(x)

    class QTableWidgetItem:
        def __init__(self, text=""):
            self._text = str(text)
            self._flags = 1
            self._bg = None
            self._fg = None
            self._tooltip = ""
            self._row = 0
            self._col = 0
            self._data: Dict[int, object] = {}

        def text(self): return self._text
        def row(self): return self._row
        def column(self): return self._col
        def setToolTip(self, tip): self._tooltip = str(tip)
        def toolTip(self): return self._tooltip
        def setBackground(self, brush): self._bg = brush
        def setForeground(self, brush): self._fg = brush
        def background(self): return self._bg
        def foreground(self): return self._fg
        def flags(self): return self._flags
        def setFlags(self, f): self._flags = f
        def setData(self, role, val): self._data[role] = val
        def data(self, role): return self._data.get(role)

    class QWidget(_DummyWidget): pass
    class QVBoxLayout(_DummyWidget): pass
    class QHBoxLayout(_DummyWidget): pass
    class QTableWidget(_DummyWidget): pass
    class QPushButton(_DummyWidget): pass
    class QComboBox(_DummyWidget): pass
    class QLabel(_DummyWidget): pass
    class QScrollArea(_DummyWidget): pass

    class QFrame(_DummyWidget):
        class Shape:
            NoFrame = 0

    class QDialog(_DummyWidget):
        class DialogCode:
            Accepted = 1
            Rejected = 0

        def exec(self): return 0

    class QTimer:
        @staticmethod
        def singleShot(_ms, callback):
            if callable(callback):
                callback()

    class QFormLayout(_DummyWidget): pass
    class QLineEdit(_DummyWidget): pass
    class QTextEdit(_DummyWidget): pass

    class QHeaderView:
        class ResizeMode:
            ResizeToContents = 0

    class QAbstractItemView:
        class DragDropMode:
            InternalMove = 4
            DragDrop = 3

        class SelectionMode:
            SingleSelection = 1

        class SelectionBehavior:
            SelectItems = 0

    class QInputDialog:
        @staticmethod
        def getText(*a, **k): return ("", False)

        @staticmethod
        def getItem(*a, **k): return ("", False)

    class QFileDialog:
        @staticmethod
        def getSaveFileName(*a, **k): return ("", "")

        @staticmethod
        def getOpenFileName(*a, **k): return ("", "")

    class QMessageBox:
        class StandardButton:
            Yes = 1
            No = 2

        @staticmethod
        def information(*a, **k): pass

        @staticmethod
        def warning(*a, **k): pass

        @staticmethod
        def critical(*a, **k): pass

        @staticmethod
        def question(*a, **k): return 2

    class QColor:
        def __init__(self, color="", *a):
            self._color = str(color)

        def name(self):
            return self._color

        def isValid(self):
            return bool(self._color)

    class QColorDialog:
        @staticmethod
        def getColor(initial=None, parent=None, title=""):
            return initial if isinstance(initial, QColor) else QColor("")

    class QBrush:
        def __init__(self, color=None, *a):
            self._color = color

        def color(self):
            return self._color

    class Qt:
        class ItemFlag:
            ItemIsEditable = 1

        class ItemDataRole:
            UserRole = 256

        class ScrollBarPolicy:
            ScrollBarAsNeeded = 0
            ScrollBarAlwaysOff = 1

        class DropAction:
            IgnoreAction = 0
            CopyAction = 1
            MoveAction = 2

from .timeline import (
    DEFAULT_CARD_COLOR,
    DEFAULT_PLOTLINE_COLOR,
    PLOTTR_COLOR_PALETTE,
    PLOTTR_TEMPLATES,
    PlotTimelineData,
    Plotline,
    SceneCard,
    SeriesBible,
    StoryBeatColumn,
)
from ..core.project import MultiWriterProject
from ..core.recovery import atomic_write

logger = get_logger("plottr.ui_tab")


def _contrasting_fg(hex_color: str, dark_theme: bool) -> str:
    """Computes high-contrast text color (#ffffff or #0f172a) for a hex background."""
    c = (hex_color or "").strip().lstrip("#")
    if len(c) == 6:
        try:
            r = int(c[0:2], 16)
            g = int(c[2:4], 16)
            b = int(c[4:6], 16)
            # ITU-R BT.601 relative luminance keeps card text legible over arbitrary custom hex backgrounds
            lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
            return "#0f172a" if lum > 0.58 else "#ffffff"
        except ValueError as exc:
            log_suppressed(logger, f"Invalid hex color '{hex_color}' in _contrasting_fg", exc)
    return "#f8fafc" if dark_theme else "#0f172a"


class _PlottrMatrixTable(QTableWidget):
    """QTableWidget supporting non-destructive drag-and-drop scene card movement across plotlines & beats."""

    def __init__(self, on_card_dropped=None, parent=None):
        super().__init__(parent)
        self._on_card_dropped = on_card_dropped
        self._drag_origin: Optional[Tuple[int, int]] = None
        try:
            self.setDragEnabled(True)
            self.setAcceptDrops(True)
            self.setDropIndicatorShown(True)
            # Use DragDrop + CopyAction (NOT InternalMove/MoveAction) so Qt6's QAbstractItemView::startDrag
            # never executes clearOrRemove() to wipe the swapped source cell after dropEvent returns.
            self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
            if hasattr(self, "setDefaultDropAction") and hasattr(Qt, "DropAction"):
                self.setDefaultDropAction(Qt.DropAction.CopyAction)
            self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        except Exception as exc:
            log_suppressed(logger, "PlottrMatrixTable drag-and-drop initialization failed", exc)

    def startDrag(self, supportedActions):  # pragma: no cover - real Qt6 drag path
        # Capture source cell before Qt starts dragging so dropEvent can swap in PlotTimelineData
        self._drag_origin = (self.currentRow(), self.currentColumn())
        if PYQT_AVAILABLE:
            super().startDrag(Qt.DropAction.CopyAction)

    def dropEvent(self, event):
        if self._drag_origin is not None and self._on_card_dropped is not None:
            # Qt6 uses QDropEvent.position() (QPointF); fall back to legacy pos() for compatibility
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            dst_row = self.rowAt(pos.y())
            dst_col = self.columnAt(pos.x())
            src_row, src_col = self._drag_origin
            self._drag_origin = None
            if dst_row >= 0 and dst_col >= 0 and (src_row != dst_row or src_col != dst_col):
                # Never let Qt execute MoveAction/clearOrRemove() or synchronous table.clear() inside dropEvent;
                # use CopyAction and defer _refresh_matrix() to QTimer.singleShot(0, ...) under real Qt6.
                if hasattr(Qt, "DropAction") and hasattr(event, "setDropAction"):
                    event.setDropAction(Qt.DropAction.CopyAction)
                event.accept()
                self._on_card_dropped(src_row, src_col, dst_row, dst_col, defer_refresh=PYQT_AVAILABLE)
                return
        # Reject Qt's built-in table item overwrite so PlotTimelineData remains the single source of truth
        if hasattr(event, "ignore"):
            event.ignore()


class SceneCardDialog(QDialog):
    def __init__(
        self,
        card: Optional[SceneCard] = None,
        parent=None,
        dark: bool = True,
        mode: Optional[str] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Edit Plottr Scene Card")
        self.resize(480, 420)
        self.card = card or SceneCard()
        self._theme_mode: str = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme: bool = (self._theme_mode == "dark")

        layout = QFormLayout(self)

        self.title_in = QLineEdit(self.card.title)
        self.desc_in = QTextEdit()
        self.desc_in.setPlainText(self.card.description)
        self.chars_in = QLineEdit(", ".join(self.card.characters))
        self.chars_in.setPlaceholderText("Comma-separated character names")
        self.places_in = QLineEdit(", ".join(self.card.places))
        self.places_in.setPlaceholderText("Comma-separated locations")
        self.tags_in = QLineEdit(", ".join(self.card.tags))
        self.tags_in.setPlaceholderText("Comma-separated tags (e.g., Clue, Foreshadowing)")
        self.act_in = QLineEdit(self.card.act)
        self.act_in.setPlaceholderText("e.g., Act 1, Act 2, Methods")
        self.color_in = QLineEdit(self.card.color or DEFAULT_CARD_COLOR)
        self.color_in.setPlaceholderText("#3b82f6")

        layout.addRow("Scene Title:", self.title_in)
        layout.addRow("Beat Description:", self.desc_in)
        layout.addRow("Characters:", self.chars_in)
        layout.addRow("Locations:", self.places_in)
        layout.addRow("Tags:", self.tags_in)
        layout.addRow("Act / Section:", self.act_in)
        layout.addRow("Card Color (Hex):", self.color_in)

        btns = QHBoxLayout()
        self.btn_save = QPushButton("Save Card")
        self.btn_save.clicked.connect(lambda _checked=False: self.accept())
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.clicked.connect(lambda _checked=False: self.reject())
        self.btn_del = QPushButton("Delete Card")
        self.btn_del.clicked.connect(lambda _checked=False: self._on_delete())
        self.deleted = False
        self.link_action: Optional[str] = None

        link_label = "🔗 Open Linked Chapter" if self.card.binder_item_id else "🔗 Create & Link Chapter"
        self.btn_link_chapter = QPushButton(link_label)
        self.btn_link_chapter.clicked.connect(lambda _checked=False: self._on_link_chapter())

        btns.addWidget(self.btn_del)
        btns.addWidget(self.btn_link_chapter)
        btns.addStretch()
        btns.addWidget(self.btn_cancel)
        btns.addWidget(self.btn_save)
        layout.addRow(btns)
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        """Applies cohesive Dark, Light, or Book Sepia (#faf4e6 / #f5eedf) styling to SceneCardDialog."""
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(dark=self._is_dark_theme, mode=self._theme_mode)
        self.setStyleSheet(
            f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
            f"QLabel {{ color: {t['text']}; background: transparent; }}"
            f"QLineEdit, QTextEdit {{ background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; padding: 4px 6px; }}"
            f"QPushButton {{ background-color: {t['surface_alt']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; padding: 5px 12px; }}"
            f"QPushButton:hover {{ background-color: {t['hover_bg']}; border-color: {t['accent']}; }}"
        )
        self.btn_save.setStyleSheet(
            f"QPushButton {{ background-color: {t['accent']}; color: #ffffff; "
            f"border: 1px solid {t['accent_pressed']}; border-radius: 5px; padding: 5px 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {t['accent_hover']}; }}"
        )

    def _on_delete(self):
        self.deleted = True
        self.accept()

    def _on_link_chapter(self):
        self.link_action = "open" if self.card.binder_item_id else "create"
        self.accept()

    def get_card(self) -> SceneCard:
        self.card.title = self.title_in.text().strip() or "Untitled Scene"
        self.card.description = self.desc_in.toPlainText().strip()
        self.card.characters = [c.strip() for c in self.chars_in.text().split(",") if c.strip()]
        self.card.places = [p.strip() for p in self.places_in.text().split(",") if p.strip()]
        self.card.tags = [t.strip() for t in self.tags_in.text().split(",") if t.strip()]
        self.card.act = self.act_in.text().strip() or "Act 1"
        raw_color = self.color_in.text().strip()
        # Reject malformed CSS color strings so QColor/SVG exports never receive invalid hex codes
        self.card.color = raw_color if raw_color.startswith("#") and len(raw_color) in (4, 7) else DEFAULT_CARD_COLOR
        return self.card


class PlottrTimelineTab(QWidget):
    open_binder_scene = pyqtSignal(str)
    open_binder_item_requested = pyqtSignal(str)
    create_linked_scene_requested = pyqtSignal(str, str)  # (title, synopsis)
    binder_changed = pyqtSignal()

    def __init__(self, data: Optional[PlotTimelineData] = None, parent=None):
        super().__init__(parent)
        self.data = data or PlotTimelineData.create_template("Save the Cat (15 Beats)")
        self.project: Optional[MultiWriterProject] = None
        self.series_bible: Optional[SeriesBible] = None
        self._is_dark_theme: bool = True
        self._theme_mode: str = "dark"
        self._last_edited_cell: Optional[Tuple[str, str]] = None
        self._last_edited_card: Optional[SceneCard] = None
        self._displayed_plotlines: List[Plotline] = []
        self._visible_cards: List[SceneCard] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # 1. Primary Action & Templates Gallery Toolbar (horizontally scrollable)
        self.toolbar_widget = QWidget()
        self.toolbar_widget.setObjectName("PlottrToolbar")
        tb = QHBoxLayout(self.toolbar_widget)
        tb.setContentsMargins(4, 2, 4, 2)
        tb.setSpacing(6)

        self.lbl_title = QLabel("<b>Plottr Narrative Timeline:</b>")
        tb.addWidget(self.lbl_title)

        self.btn_add_line = QPushButton("➕ Plotline")
        self.btn_add_line.clicked.connect(lambda _checked=False: self._add_plotline())
        self.btn_add_col = QPushButton("➕ Beat")
        self.btn_add_col.clicked.connect(lambda _checked=False: self._add_column())

        self.btn_plotline_color = QPushButton("🎨 Plotline Color")
        self.btn_plotline_color.setToolTip("Customize color for selected plotline")
        self.btn_plotline_color.clicked.connect(lambda _checked=False: self._pick_plotline_color())

        self.btn_move_card = QPushButton("⇄ Move Card")
        self.btn_move_card.setToolTip("Move selected scene card to another plotline or beat")
        self.btn_move_card.clicked.connect(lambda _checked=False: self._move_selected_card_dialog())

        self.cb_template = QComboBox()
        self.cb_template.addItems(list(PLOTTR_TEMPLATES.keys()) + ["Blank 5 Chapters"])
        self.cb_template.setCurrentText("Save the Cat (15 Beats)")
        self.btn_apply_template = QPushButton("Apply Template")
        self.btn_apply_template.clicked.connect(lambda _checked=False: self._apply_template())

        self.btn_series_export = QPushButton("📚 Export Series Bible")
        self.btn_series_export.clicked.connect(lambda _checked=False: self._export_series_bible_dialog())
        self.btn_series_import = QPushButton("📥 Import Series Bible")
        self.btn_series_import.clicked.connect(lambda _checked=False: self._import_series_bible_dialog())

        self.btn_export_html = QPushButton("🌐 Export HTML/SVG")
        self.btn_export_html.clicked.connect(lambda _checked=False: self._export_html_dialog())
        self.btn_export_md = QPushButton("📝 Export Outline")
        self.btn_export_md.clicked.connect(lambda _checked=False: self._export_markdown_dialog())

        self.btn_sync = QPushButton("⚡ Sync Cards to Binder")
        self.btn_sync.clicked.connect(lambda _checked=False: self._sync_to_binder())

        for w in (
            self.btn_add_line,
            self.btn_add_col,
            self.btn_plotline_color,
            self.btn_move_card,
            self.cb_template,
            self.btn_apply_template,
            self.btn_series_export,
            self.btn_series_import,
            self.btn_export_html,
            self.btn_export_md,
        ):
            tb.addWidget(w)
        tb.addStretch()
        tb.addWidget(self.btn_sync)

        self.toolbar_scroll = self._wrap_hscroll(self.toolbar_widget, "PlottrToolbarScroll", 38)
        layout.addWidget(self.toolbar_scroll)

        # 2. Multi-Facet Live Filter Bar (Plotline / Character / Tag / Search)
        self.filter_bar_widget = QWidget()
        self.filter_bar_widget.setObjectName("PlottrFilterBar")
        fb = QHBoxLayout(self.filter_bar_widget)
        fb.setContentsMargins(4, 2, 4, 2)
        fb.setSpacing(6)

        self.lbl_filter = QLabel("Filter:")
        fb.addWidget(self.lbl_filter)

        self.cb_filter_plotline = QComboBox()
        self.cb_filter_plotline.addItems(["All Plotlines"])
        self.cb_filter_plotline.currentTextChanged.connect(self._on_filter_changed)
        fb.addWidget(self.cb_filter_plotline)

        self.cb_filter_character = QComboBox()
        self.cb_filter_character.addItems(["All Characters"])
        self.cb_filter_character.currentTextChanged.connect(self._on_filter_changed)
        fb.addWidget(self.cb_filter_character)

        self.cb_filter_tag = QComboBox()
        self.cb_filter_tag.addItems(["All Tags"])
        self.cb_filter_tag.currentTextChanged.connect(self._on_filter_changed)
        fb.addWidget(self.cb_filter_tag)

        self.ed_filter_search = QLineEdit()
        self.ed_filter_search.setPlaceholderText("Search title, description, location, tag...")
        self.ed_filter_search.textChanged.connect(self._on_filter_changed)
        fb.addWidget(self.ed_filter_search)

        self.btn_clear_filters = QPushButton("Clear")
        self.btn_clear_filters.clicked.connect(lambda _checked=False: self.clear_filters(refresh=True))
        fb.addWidget(self.btn_clear_filters)

        self.lbl_filter_summary = QLabel("")
        fb.addWidget(self.lbl_filter_summary)
        fb.addStretch()

        self.filter_scroll = self._wrap_hscroll(self.filter_bar_widget, "PlottrFilterScroll", 36)
        layout.addWidget(self.filter_scroll)

        # 3. Matrix Table (drag-and-drop capable)
        self.table = _PlottrMatrixTable(on_card_dropped=self._on_table_card_dropped, parent=self)
        self.table.itemDoubleClicked.connect(self._on_cell_double_click)
        layout.addWidget(self.table)

        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    @staticmethod
    def _wrap_hscroll(widget: QWidget, object_name: str, height: int) -> QScrollArea:
        # Zero minimum width lets toolbars scroll horizontally instead of inflating the main window's min size
        sc = QScrollArea()
        sc.setObjectName(object_name)
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        sc.setFixedHeight(height)
        sc.setMinimumWidth(0)
        sc.setWidget(widget)
        return sc

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        """Applies cohesive Dark, Light, or Book Sepia (#faf4e6 / #f5eedf) styling via get_theme_tokens."""
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(dark=self._is_dark_theme, mode=self._theme_mode)

        bar_bg = t["surface"]
        border = t["border"]
        fg = t["text"]
        muted = t["text_muted"]
        ctrl_bg = t["input_bg"]
        hdr_bg = t["bg"] if self._theme_mode == "sepia" else t["surface_alt"]

        self.setStyleSheet(
            f"PlottrTimelineTab, QWidget {{ background-color: {t['bg']}; color: {fg}; }}"
        )
        self.lbl_title.setStyleSheet(f"color: {fg}; background: transparent;")
        self.table.setStyleSheet(f"""
            QTableWidget {{
                background-color: {t['editor_bg']};
                color: {fg};
                gridline-color: {border};
                border: 1px solid {border};
                border-radius: 6px;
                selection-background-color: {t['selection_bg']};
                selection-color: {t['selection_text']};
            }}
            QHeaderView::section {{
                background-color: {hdr_bg};
                color: {fg};
                border: 1px solid {border};
                padding: 5px 8px;
                font-weight: bold;
            }}
            QTableCornerButton::section {{
                background-color: {hdr_bg};
                border: 1px solid {border};
            }}
        """)

        bar_qss = (
            f"QWidget {{ background-color: {bar_bg}; color: {fg}; }}"
            f"QPushButton, QComboBox, QLineEdit {{ background-color: {ctrl_bg}; color: {fg}; "
            f"border: 1px solid {border}; border-radius: 4px; padding: 2px 7px; font-size: 11px; }}"
            f"QPushButton:hover {{ background-color: {t['hover_bg']}; border-color: {t['accent']}; }}"
        )
        self.toolbar_widget.setStyleSheet(bar_qss)
        self.filter_bar_widget.setStyleSheet(bar_qss)
        self.lbl_filter_summary.setStyleSheet(f"color: {muted}; background: transparent; font-size: 11px;")
        self._refresh_matrix()

    def set_project(self, project: Optional[MultiWriterProject]):
        """
        Attaches a project and loads its `plottr.json` timeline data.
        Starts with a clean, fresh timeline if `plottr.json` does not exist so
        data from a previous project NEVER leaks across projects.
        """
        self.project = project
        if project is not None and getattr(project, "plottr_file", None) and os.path.isfile(project.plottr_file):
            try:
                with open(project.plottr_file, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                self.data = PlotTimelineData.from_dict(raw)
            except Exception as exc:
                logger.warning("Failed to load plottr.json from %s: %s", project.plottr_file, exc)
                self.data = PlotTimelineData()
        else:
            self.data = PlotTimelineData()

        self.clear_filters(refresh=False)
        self._refresh_matrix()

    def save_to_project(self) -> bool:
        """Atomically saves the current Plottr timeline to `project.plottr_file`."""
        if not self.project or not getattr(self.project, "plottr_file", None):
            return False
        try:
            payload = json.dumps(self.data.to_dict(), indent=2)
            atomic_write(self.project.plottr_file, payload)
            return True
        except Exception as exc:
            log_suppressed(logger, f"Failed to save plottr.json to {self.project.plottr_file}", exc)
            return False

    # ------------------------------------------------------------------
    # Multi-Facet Filter Bar API
    # ------------------------------------------------------------------
    def _sync_filter_dropdowns(self) -> None:
        """Refreshes filter dropdown options from current timeline data without losing selections."""
        def _repopulate(cb: QComboBox, default_label: str, values: List[str]):
            cur = cb.currentText() or default_label
            # Block signals during dropdown rebuild to prevent cascading redundant matrix redraws
            cb.blockSignals(True)
            cb.clear()
            items = [default_label] + list(values)
            cb.addItems(items)
            if cur in items:
                cb.setCurrentText(cur)
            else:
                cb.setCurrentText(default_label)
            cb.blockSignals(False)

        _repopulate(self.cb_filter_plotline, "All Plotlines", [p.title for p in self.data.plotlines])
        _repopulate(self.cb_filter_character, "All Characters", self.data.all_characters())
        _repopulate(self.cb_filter_tag, "All Tags", self.data.all_tags())

    def get_active_filters(self) -> Dict[str, Optional[str]]:
        p_txt = (self.cb_filter_plotline.currentText() or "").strip()
        c_txt = (self.cb_filter_character.currentText() or "").strip()
        t_txt = (self.cb_filter_tag.currentText() or "").strip()
        s_txt = (self.ed_filter_search.text() or "").strip()
        return {
            "plotline": None if (not p_txt or p_txt == "All Plotlines") else p_txt,
            "character": None if (not c_txt or c_txt == "All Characters") else c_txt,
            "tag": None if (not t_txt or t_txt == "All Tags") else t_txt,
            "search": s_txt or None,
        }

    def set_filters(
        self,
        *,
        plotline: Optional[str] = None,
        character: Optional[str] = None,
        tag: Optional[str] = None,
        search: Optional[str] = None,
    ) -> List[SceneCard]:
        """Programmatically sets multi-facet filters, refreshes matrix, and returns visible SceneCards."""
        self._sync_filter_dropdowns()
        for cb, val, default_lbl in (
            (self.cb_filter_plotline, plotline, "All Plotlines"),
            (self.cb_filter_character, character, "All Characters"),
            (self.cb_filter_tag, tag, "All Tags"),
        ):
            cb.blockSignals(True)
            target = val if val else default_lbl
            if target and cb.findText(target) < 0:
                cb.addItem(target)
            cb.setCurrentText(target)
            cb.blockSignals(False)

        self.ed_filter_search.blockSignals(True)
        self.ed_filter_search.setText(search or "")
        self.ed_filter_search.blockSignals(False)
        self._refresh_matrix()
        return list(self._visible_cards)

    def clear_filters(self, refresh: bool = True) -> None:
        self.cb_filter_plotline.blockSignals(True)
        self.cb_filter_plotline.setCurrentText("All Plotlines")
        self.cb_filter_plotline.blockSignals(False)

        self.cb_filter_character.blockSignals(True)
        self.cb_filter_character.setCurrentText("All Characters")
        self.cb_filter_character.blockSignals(False)

        self.cb_filter_tag.blockSignals(True)
        self.cb_filter_tag.setCurrentText("All Tags")
        self.cb_filter_tag.blockSignals(False)

        self.ed_filter_search.blockSignals(True)
        self.ed_filter_search.setText("")
        self.ed_filter_search.blockSignals(False)

        if refresh:
            self._refresh_matrix()

    def get_visible_cards(self) -> List[SceneCard]:
        return list(self._visible_cards)

    def _on_filter_changed(self, *_args):
        self._refresh_matrix()

    # ------------------------------------------------------------------
    # Matrix Rendering
    # ------------------------------------------------------------------
    def _refresh_matrix(self):
        self._sync_filter_dropdowns()
        filters = self.get_active_filters()
        has_active_filter = any(v is not None for v in filters.values())

        plotlines_to_show = list(self.data.plotlines)
        if filters["plotline"]:
            pq = filters["plotline"].lower()
            plotlines_to_show = [
                p for p in self.data.plotlines
                if p.title.strip().lower() == pq or p.id.lower() == pq
            ]

        # Track filtered row mapping separately so double-clicks and drops map back to the true Plotline
        self._displayed_plotlines = plotlines_to_show
        self._visible_cards = []

        self.table.clear()
        self.table.setRowCount(len(plotlines_to_show))
        self.table.setColumnCount(len(self.data.columns))

        self.table.setHorizontalHeaderLabels([c.title for c in self.data.columns])
        self.table.setVerticalHeaderLabels([p.title for p in plotlines_to_show])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)

        is_dark = getattr(self, "_is_dark_theme", True)
        theme_mode = normalize_theme_mode(mode=getattr(self, "_theme_mode", None), dark=is_dark)
        t = get_theme_tokens(dark=is_dark, mode=theme_mode)
        if theme_mode == "sepia":
            default_card_bg = QColor(t["accent_subtle"])
            default_card_fg = QColor(t["text"])
            empty_bg = QColor(t["editor_bg"])
            empty_fg = QColor(t["text_muted"])
        elif is_dark:
            default_card_bg = QColor("#1e3a5f")
            default_card_fg = QColor("#f8fafc")
            empty_bg = QColor(t["editor_bg"])
            empty_fg = QColor(t["text_muted"])
        else:
            default_card_bg = QColor("#eff6ff")
            default_card_fg = QColor("#0f172a")
            empty_bg = QColor(t["editor_bg"])
            empty_fg = QColor(t["text_muted"])

        for r_idx, line in enumerate(plotlines_to_show):
            # Tint plotline vertical header with its custom color swatch when set
            vh_item = QTableWidgetItem(line.title)
            if line.color and line.color.lower() != DEFAULT_PLOTLINE_COLOR:
                vh_item.setBackground(QBrush(QColor(line.color)))
                vh_item.setForeground(QBrush(QColor(_contrasting_fg(line.color, is_dark))))
            self.table.setVerticalHeaderItem(r_idx, vh_item)

            for c_idx, col in enumerate(self.data.columns):
                card = self.data.get_card(line.id, col.id)
                matched = False
                if card is not None:
                    matched = self.data.card_matches_filter(
                        card,
                        line_id=line.id,
                        character=filters["character"],
                        tag=filters["tag"],
                        plotline=filters["plotline"],
                        search=filters["search"],
                    )

                if card and matched:
                    self._visible_cards.append(card)
                    preview = (card.description[:40] + "...") if len(card.description) > 40 else card.description
                    linked_prefix = "🔗 " if card.binder_item_id else ""
                    title_line = f"{linked_prefix}{card.title}"
                    tag_line = (" [" + ", ".join(card.tags[:3]) + "]") if card.tags else ""
                    body = f"{title_line}{tag_line}\n{preview}" if preview else f"{title_line}{tag_line}"
                    item = QTableWidgetItem(body)

                    tip_parts = [card.title]
                    if card.description:
                        tip_parts.append(card.description)
                    if card.characters:
                        tip_parts.append("Characters: " + ", ".join(card.characters))
                    if card.places:
                        tip_parts.append("Locations: " + ", ".join(card.places))
                    if card.tags:
                        tip_parts.append("Tags: " + ", ".join(card.tags))
                    if card.binder_item_id:
                        tip_parts.append("[Linked to Binder Chapter]")
                    item.setToolTip("\n\n".join(tip_parts))

                    # Preserve exact default theme colors when both card and plotline use defaults
                    custom_hex = None
                    if card.color and card.color.lower() != DEFAULT_CARD_COLOR:
                        custom_hex = card.color
                    elif line.color and line.color.lower() != DEFAULT_PLOTLINE_COLOR:
                        custom_hex = line.color

                    if custom_hex:
                        item.setBackground(QBrush(QColor(custom_hex)))
                        item.setForeground(QBrush(QColor(_contrasting_fg(custom_hex, is_dark))))
                    else:
                        item.setBackground(QBrush(default_card_bg))
                        item.setForeground(QBrush(default_card_fg))
                    item.setData(Qt.ItemDataRole.UserRole, card.id)
                else:
                    label = "·" if (card and has_active_filter) else "+ Add Scene"
                    item = QTableWidgetItem(label)
                    item.setBackground(QBrush(empty_bg))
                    item.setForeground(QBrush(empty_fg))
                # Keep cells non-editable so all card mutations go through SceneCardDialog validation
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(r_idx, c_idx, item)

        total_cards = len(self.data.cards)
        shown_cards = len(self._visible_cards)
        if has_active_filter:
            self.lbl_filter_summary.setText(f"Showing {shown_cards}/{total_cards} cards")
        else:
            self.lbl_filter_summary.setText(f"{total_cards} cards")

    # ------------------------------------------------------------------
    # Card Move / Drag-and-Drop & Plotline Color Picker
    # ------------------------------------------------------------------
    def move_card(self, card_id: str, target_plotline_id: str, target_beat_id: str, swap: bool = True) -> bool:
        """Moves a card across plotlines/beats and refreshes + persists."""
        ok = self.data.move_card(card_id, target_plotline_id, target_beat_id, swap=swap)
        if ok:
            if self.project:
                self.project.mark_dirty()
                self.save_to_project()
            self._refresh_matrix()
        return ok

    def _on_table_card_dropped(
        self,
        src_row: int,
        src_col: int,
        dst_row: int,
        dst_col: int,
        *,
        defer_refresh: bool = False,
    ) -> bool:
        if not (0 <= src_row < len(self._displayed_plotlines) and 0 <= dst_row < len(self._displayed_plotlines)):
            return False
        if not (0 <= src_col < len(self.data.columns) and 0 <= dst_col < len(self.data.columns)):
            return False
        src_line = self._displayed_plotlines[src_row]
        dst_line = self._displayed_plotlines[dst_row]
        src_col_obj = self.data.columns[src_col]
        dst_col_obj = self.data.columns[dst_col]
        card = self.data.get_card(src_line.id, src_col_obj.id)
        if card is None:
            return False
        ok = self.data.move_card(card.id, dst_line.id, dst_col_obj.id, swap=True)
        if ok:
            if self.project:
                self.project.mark_dirty()
                self.save_to_project()
            if defer_refresh and PYQT_AVAILABLE:
                QTimer.singleShot(0, self._refresh_matrix)
            else:
                self._refresh_matrix()
        return ok

    def _move_selected_card_dialog(self):
        row = self.table.currentRow()
        col = self.table.currentColumn()
        if not (0 <= row < len(self._displayed_plotlines) and 0 <= col < len(self.data.columns)):
            QMessageBox.information(self, "Move Card", "Select a scene card cell first to move it.")
            return
        src_line = self._displayed_plotlines[row]
        src_col = self.data.columns[col]
        card = self.data.get_card(src_line.id, src_col.id)
        if card is None:
            QMessageBox.information(self, "Move Card", "The selected cell has no scene card.")
            return

        line_titles = [p.title for p in self.data.plotlines]
        col_titles = [c.title for c in self.data.columns]
        dst_line_name, ok1 = QInputDialog.getItem(self, "Move Card — Plotline", "Target Plotline:", line_titles, 0, False)
        if not ok1 or dst_line_name not in line_titles:
            return
        dst_col_name, ok2 = QInputDialog.getItem(self, "Move Card — Beat", "Target Beat / Chapter:", col_titles, 0, False)
        if not ok2 or dst_col_name not in col_titles:
            return
        dst_line = self.data.plotlines[line_titles.index(dst_line_name)]
        dst_col = self.data.columns[col_titles.index(dst_col_name)]
        self.move_card(card.id, dst_line.id, dst_col.id, swap=True)

    def set_plotline_color(self, line_id: str, color: str) -> bool:
        """Sets a custom plotline color and refreshes the timeline UI."""
        ok = self.data.set_plotline_color(line_id, color)
        if ok:
            if self.project:
                self.project.mark_dirty()
                self.save_to_project()
            self._refresh_matrix()
        return ok

    def _pick_plotline_color(self):
        if not self._displayed_plotlines:
            return
        row = self.table.currentRow()
        if not (0 <= row < len(self._displayed_plotlines)):
            row = 0
        line = self._displayed_plotlines[row]
        chosen = QColorDialog.getColor(QColor(line.color), self, f"Pick Color for '{line.title}'")
        if chosen and hasattr(chosen, "isValid") and chosen.isValid():
            self.set_plotline_color(line.id, chosen.name())

    # ------------------------------------------------------------------
    # Binder Linking
    # ------------------------------------------------------------------
    def bind_last_card_to_item(self, item_id: str) -> bool:
        """Binds the most recently edited/requested scene card to a Binder item ID and refreshes."""
        clean_id = str(item_id or "").strip()
        if not clean_id:
            return False
        target_card = self._last_edited_card
        if target_card is None and self._last_edited_cell is not None:
            line_id, col_id = self._last_edited_cell
            target_card = self.data.get_card(line_id, col_id)
        if target_card is None:
            return False
        target_card.binder_item_id = clean_id
        if self.project:
            self.project.mark_dirty()
            self.save_to_project()
        self._refresh_matrix()
        return True

    def request_open_or_create_for_cell(self, row: int, col: int) -> bool:
        """Programmatically opens the linked Binder chapter or requests creation for a cell's card."""
        lines = self._displayed_plotlines or self.data.plotlines
        if not (0 <= row < len(lines) and 0 <= col < len(self.data.columns)):
            return False
        line = lines[row]
        column = self.data.columns[col]
        card = self.data.get_card(line.id, column.id)
        if card is None:
            return False
        self._last_edited_cell = (line.id, column.id)
        self._last_edited_card = card
        if card.binder_item_id:
            self.open_binder_item_requested.emit(card.binder_item_id)
            self.open_binder_scene.emit(card.binder_item_id)
        else:
            self.create_linked_scene_requested.emit(card.title, card.description)
        return True

    def _on_cell_double_click(self, table_item):
        r = table_item.row()
        c = table_item.column()
        lines = self._displayed_plotlines or self.data.plotlines
        if 0 <= r < len(lines) and 0 <= c < len(self.data.columns):
            line = lines[r]
            col = self.data.columns[c]
            card = self.data.get_card(line.id, col.id)
            self._last_edited_cell = (line.id, col.id)

            diag = SceneCardDialog(
                card,
                self,
                dark=self._is_dark_theme,
                mode=getattr(self, "_theme_mode", None),
            )
            if diag.exec() == QDialog.DialogCode.Accepted:
                if diag.deleted:
                    self.data.remove_card(line.id, col.id)
                    self._last_edited_card = None
                    if self.project:
                        self.project.mark_dirty()
                    self._refresh_matrix()
                else:
                    updated = diag.get_card()
                    self.data.set_card(line.id, col.id, updated)
                    self._last_edited_card = updated
                    if self.project:
                        self.project.mark_dirty()
                    self._refresh_matrix()
                    if diag.link_action == "open" and updated.binder_item_id:
                        self.open_binder_item_requested.emit(updated.binder_item_id)
                        self.open_binder_scene.emit(updated.binder_item_id)
                    elif diag.link_action == "create":
                        self.create_linked_scene_requested.emit(updated.title, updated.description)

    def _add_plotline(self):
        title, ok = QInputDialog.getText(self, "New Plotline", "Plotline name (e.g., Subplot B, Mystery):")
        if ok and title.strip():
            color = PLOTTR_COLOR_PALETTE[len(self.data.plotlines) % len(PLOTTR_COLOR_PALETTE)]
            self.data.add_plotline(title.strip(), color=color)
            if self.project:
                self.project.mark_dirty()
            self._refresh_matrix()

    def _add_column(self):
        title, ok = QInputDialog.getText(self, "New Chapter / Beat", "Beat or Chapter title:")
        if ok and title.strip():
            self.data.add_column(title.strip())
            if self.project:
                self.project.mark_dirty()
            self._refresh_matrix()

    def apply_template_by_name(self, template_name: str, confirm: bool = False) -> bool:
        """Applies a template from PLOTTR_TEMPLATES (with optional confirmation prompt if cards exist)."""
        if confirm and self.data.cards:
            choice = QMessageBox.question(
                self,
                "Replace Existing Timeline?",
                f"Your timeline currently has {len(self.data.cards)} scene card(s). "
                "Applying a template will replace them. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes:
                return False

        self.data.apply_template(template_name)
        self.clear_filters(refresh=False)
        if self.project:
            self.project.mark_dirty()
        self._refresh_matrix()
        return True

    def _apply_template(self):
        txt = self.cb_template.currentText()
        self.apply_template_by_name(txt, confirm=True)

    # ------------------------------------------------------------------
    # Series Bible & HTML/SVG / Markdown Exports
    # ------------------------------------------------------------------
    def export_series_bible(self, filepath: str, series_title: str = "Series Bible") -> SeriesBible:
        bible = self.series_bible or SeriesBible(series_title=series_title)
        bible.series_title = series_title or bible.series_title
        bible.series_timeline = PlotTimelineData.from_dict(self.data.to_dict())
        bible.import_entities_from_timeline(self.data)
        bible.export_json(filepath)
        self.series_bible = bible
        return bible

    def import_series_bible(self, filepath: str) -> SeriesBible:
        bible = SeriesBible.import_json(filepath)
        self.series_bible = bible
        if bible.series_timeline and (bible.series_timeline.plotlines or bible.series_timeline.columns):
            self.data = PlotTimelineData.from_dict(bible.series_timeline.to_dict())
            if self.project:
                self.project.mark_dirty()
            self._refresh_matrix()
        return bible

    def _export_series_bible_dialog(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Series Bible JSON", "series_bible.json", "Series Bible JSON (*.json)"
        )
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            title = getattr(self.project, "title", None) or "Series Bible"
            self.export_series_bible(path, series_title=title)
            QMessageBox.information(self, "Series Bible Exported", f"Series Bible saved to:\n{path}")
        except Exception as exc:
            log_suppressed(logger, f"Failed to export Series Bible to {path}", exc)
            QMessageBox.critical(self, "Export Error", f"Failed to export Series Bible:\n{exc}")

    def _import_series_bible_dialog(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Series Bible JSON", "", "Series Bible JSON (*.json);;All Files (*)"
        )
        if not path:
            return
        try:
            bible = self.import_series_bible(path)
            QMessageBox.information(
                self,
                "Series Bible Imported",
                f"Loaded '{bible.series_title}' ({len(bible.characters)} characters, "
                f"{len(bible.places)} locations, {len(bible.tags)} tags).",
            )
        except Exception as exc:
            log_suppressed(logger, f"Failed to import Series Bible from {path}", exc)
            QMessageBox.critical(self, "Import Error", f"Failed to import Series Bible:\n{exc}")

    def _export_html_dialog(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Timeline HTML/SVG", "timeline.html", "HTML Document (*.html)"
        )
        if not path:
            return
        if not path.lower().endswith(".html"):
            path += ".html"
        try:
            self.data.export_html_file(path, dark=self._is_dark_theme)
            QMessageBox.information(self, "Exported", f"Standalone HTML/SVG timeline saved to:\n{path}")
        except Exception as exc:
            log_suppressed(logger, f"Failed to export HTML/SVG timeline to {path}", exc)
            QMessageBox.critical(self, "Export Error", f"Failed to export HTML/SVG timeline:\n{exc}")

    def _export_markdown_dialog(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Markdown Outline", "plot_outline.md", "Markdown (*.md)"
        )
        if not path:
            return
        if not path.lower().endswith(".md"):
            path += ".md"
        try:
            self.data.export_markdown_file(path)
            QMessageBox.information(self, "Exported", f"Markdown outline saved to:\n{path}")
        except Exception as exc:
            log_suppressed(logger, f"Failed to export Markdown outline to {path}", exc)
            QMessageBox.critical(self, "Export Error", f"Failed to export Markdown outline:\n{exc}")

    def _sync_to_binder(self):
        if not self.project:
            QMessageBox.information(self, "Notice", "Open a project first to sync cards to Binder.")
            return

        folder_created = False
        plot_folder_id = None
        for i_id, item in self.project.items.items():
            if item.title == "Plottr Scenes":
                plot_folder_id = i_id
                break

        if not plot_folder_id:
            folder = self.project.add_item("Plottr Scenes", item_type="folder")
            plot_folder_id = folder.id
            folder_created = True

        created_count = 0
        for key, card in self.data.cards.items():
            # Idempotent sync: skip cards already linked to an existing Binder item; recreate if deleted
            if not card.binder_item_id or card.binder_item_id not in self.project.items:
                doc = self.project.add_item(
                    card.title,
                    item_type="text",
                    parent_id=plot_folder_id,
                    synopsis=card.description,
                )
                card.binder_item_id = doc.id
                content = f"# {card.title}\n\n**Synopsis**: {card.description}\n\n"
                if card.characters:
                    content += f"**Characters**: {', '.join(card.characters)}\n\n"
                if card.places:
                    content += f"**Setting**: {', '.join(card.places)}\n\n"
                if card.tags:
                    content += f"**Tags**: {', '.join(card.tags)}\n\n"
                self.project.save_text(doc.id, content)
                created_count += 1

        self.save_to_project()
        self.project.save()
        self._refresh_matrix()
        if created_count > 0 or folder_created:
            self.binder_changed.emit()
        QMessageBox.information(
            self,
            "Sync Complete",
            f"Successfully synced {created_count} scene cards into your Scrivener Binder!",
        )
