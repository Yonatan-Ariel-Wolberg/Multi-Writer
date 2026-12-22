"""
Multi-Writer — Scrivener Index Card Corkboard View
======================================================================
Module:       multi_writer.scrivener.corkboard
Layer:        Scrivener
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: optional PySide6 (or PyQt6) via multi_writer.ui.qt_compat;
              multi_writer.core.project

Purpose:
    Renders child Binder items of a selected folder as interactive visual
    index cards (IndexCardWidget) inside a responsive zoomable grid
    (CorkboardView), supporting inline synopsis editing, diagonal status
    stamps, status/label filtering, and drag-and-drop reordering synced to
    Binder order.

Key Invariants & Design Notes:
    - PySide6-first via qt_compat with zero direct PyQt6 imports and full
      headless fallback shims.
    - Escapes titles/stamps/tooltips via html.escape and uses plain-text
      synopsis editors to prevent HTML injection; debounces synopsis saves
      (400 ms) and flushes pending edits before folder switches; isolates
      card drags with a dedicated MIME type.
"""

import html
from typing import List, Optional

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
    QApplication = QtWidgets.QApplication
    QWidget = QtWidgets.QWidget
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QLabel = QtWidgets.QLabel
    QScrollArea = QtWidgets.QScrollArea
    QFrame = QtWidgets.QFrame
    QTextEdit = QtWidgets.QTextEdit
    QGridLayout = QtWidgets.QGridLayout
    QPushButton = QtWidgets.QPushButton
    QComboBox = QtWidgets.QComboBox
    Qt = QtCore.Qt
    QTimer = QtCore.QTimer
    QMimeData = QtCore.QMimeData
    QPoint = QtCore.QPoint
    QDrag = QtGui.QDrag
    QPainter = QtGui.QPainter
    QColor = QtGui.QColor
    QFont = QtGui.QFont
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

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._text = str(args[0]) if args and isinstance(args[0], str) else ""
            self._stylesheet = ""
            self._tooltip = ""
            self._width = 0
            self._height = 0
            self._items = []
            self._blocked = False
            self.textChanged = _DummySignal()
            self.clicked = _DummySignal()
            self.currentTextChanged = _DummySignal()

        def setContentsMargins(self, *a, **k): pass
        def addWidget(self, *a, **k): pass
        def addLayout(self, *a, **k): pass
        def addStretch(self, *a, **k): pass
        def setStyleSheet(self, css="", *a, **k): self._stylesheet = str(css)
        def styleSheet(self): return self._stylesheet
        def setFixedSize(self, w, h):
            self._width = int(w)
            self._height = int(h)
        def setFixedWidth(self, w): self._width = int(w)
        def width(self): return self._width
        def height(self): return self._height
        def setCursor(self, *a, **k): pass
        def setAcceptDrops(self, *a, **k): pass
        def setFrameShape(self, *a, **k): pass
        def setWordWrap(self, *a, **k): pass
        def setText(self, txt): self._text = str(txt)
        def text(self): return self._text
        def setToolTip(self, txt): self._tooltip = str(txt)
        def setWidgetResizable(self, *a, **k): pass
        def setAlignment(self, *a, **k): pass
        def setSpacing(self, *a, **k): pass
        def setWidget(self, *a, **k): pass
        def setPlaceholderText(self, *a, **k): pass
        def setPlainText(self, txt): self._text = str(txt)
        def toPlainText(self): return self._text
        def setVisible(self, *a, **k): pass
        def blockSignals(self, b): self._blocked = bool(b)
        def addItems(self, items):
            self._items.extend(items)
            if self._items and not self._text:
                self._text = self._items[0]
        def setCurrentText(self, txt):
            self._text = str(txt)
            if not self._blocked:
                self.currentTextChanged.emit(self._text)
        def currentText(self): return self._text
        def count(self): return 0
        def takeAt(self, *a, **k): return None
        def deleteLater(self): pass

    QWidget = _DummyWidget
    QVBoxLayout = _DummyWidget
    QHBoxLayout = _DummyWidget
    QLabel = _DummyWidget
    QScrollArea = _DummyWidget
    QFrame = _DummyWidget
    QTextEdit = _DummyWidget
    QGridLayout = _DummyWidget
    QPushButton = _DummyWidget
    QComboBox = _DummyWidget

    class _DummyQt:
        class CursorShape:
            PointingHandCursor = None

        class AlignmentFlag:
            AlignTop = 0
            AlignLeft = 0
            AlignCenter = 0

        class MouseButton:
            LeftButton = 1

        class DropAction:
            MoveAction = 1

    Qt = _DummyQt

    class _DummyFrameShape:
        StyledPanel = None

    QFrame.Shape = _DummyFrameShape

    class _DummyTimer:
        def __init__(self, *args, **kwargs):
            self._cbs = []
            self._active = False

            class _TimeoutSig:
                def __init__(self, timer): self._timer = timer
                def connect(self, cb): self._timer._cbs.append(cb)

            self.timeout = _TimeoutSig(self)

        def setSingleShot(self, *a): pass
        def setInterval(self, *a): pass
        def start(self, *a): self._active = True
        def stop(self): self._active = False
        def isActive(self): return self._active

    QTimer = _DummyTimer

from ..core.project import MultiWriterProject, BinderItem


# Custom MIME type isolates index-card reorder drags from ordinary text drops in synopsis QTextEdits
CARD_MIME_TYPE = "application/x-multiwriter-card-id"


class IndexCardWidget(QFrame):
    """Visual index card for a manuscript scene or chapter with diagonal status stamp and drag-reorder."""
    card_clicked = pyqtSignal(str)
    synopsis_changed = pyqtSignal(str, str)
    reorder_requested = pyqtSignal(str, str)  # dragged_item_id, target_item_id

    BASE_WIDTH = 260
    BASE_HEIGHT = 200
    STATUS_COLORS = {
        "To Do": "#ef4444",
        "In Progress": "#f59e0b",
        "First Draft": "#3b82f6",
        "Revised": "#8b5cf6",
        "Final": "#10b981",
    }

    def __init__(
        self,
        item: BinderItem,
        word_count: int,
        parent=None,
        dark: bool = True,
        scale: float = 1.0,
        show_stamp: bool = True,
    ):
        super().__init__(parent)
        self.item = item
        self._is_dark_theme: bool = bool(dark)
        self._scale: float = 1.0
        self.card_width: int = self.BASE_WIDTH
        self.card_height: int = self.BASE_HEIGHT
        self.show_status_stamp: bool = bool(show_stamp)
        self._stamp_text: str = (item.status or "To Do").strip().upper()
        self._drag_start_pos = None

        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAcceptDrops(True)

        self._status_color = self.STATUS_COLORS.get(item.status, "#64748b")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        # Header (strictly HTML-escaped title + diagonal status stamp badge)
        header = QHBoxLayout()
        safe_title = html.escape(item.title or "Untitled")
        self.lbl_title = QLabel(f"<b>{safe_title}</b>")
        self.lbl_title.setWordWrap(True)
        header.addWidget(self.lbl_title)
        header.addStretch()

        safe_stamp = html.escape(self._stamp_text)
        self.lbl_stamp = QLabel(safe_stamp)
        self.lbl_stamp.setVisible(self.show_status_stamp)
        header.addWidget(self.lbl_stamp)
        layout.addLayout(header)

        # Synopsis Editor (plain text mode prevents HTML rendering in synopsis)
        self.txt_synopsis = QTextEdit()
        self.txt_synopsis.setPlaceholderText("Synopsis / Scene Goal...")
        self.txt_synopsis.setPlainText(item.synopsis or "")
        self.txt_synopsis.setToolTip(html.escape(item.synopsis or ""))
        self.txt_synopsis.textChanged.connect(self._on_synopsis_edit)
        layout.addWidget(self.txt_synopsis)

        # Footer (Word count, Label tag, & HTML-escaped Status)
        footer = QHBoxLayout()
        target_str = f" / {item.target_words}" if item.target_words > 0 else ""
        self.lbl_words = QLabel(f"<small>{word_count}{target_str} words</small>")

        safe_status = html.escape(item.status or "To Do")
        self.lbl_status = QLabel(f"<small><b>{safe_status}</b></small>")

        footer.addWidget(self.lbl_words)
        footer.addStretch()
        footer.addWidget(self.lbl_status)
        layout.addLayout(footer)

        self.apply_scale(scale)
        self.apply_theme(self._is_dark_theme)

    def apply_scale(self, scale: float) -> None:
        """Resizes index card cleanly within [0.6, 1.8] zoom bounds."""
        clamped = max(0.6, min(1.8, float(scale)))
        self._scale = round(clamped, 2)
        self.card_width = int(round(self.BASE_WIDTH * self._scale))
        self.card_height = int(round(self.BASE_HEIGHT * self._scale))
        self.setFixedSize(self.card_width, self.card_height)

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        """Applies Dark Slate, Light Ivory, or Book Sepia index card styling."""
        self._theme_mode = "sepia" if str(mode or "").strip().lower() == "sepia" else ("dark" if dark else "light")
        self._is_dark_theme = (self._theme_mode == "dark")
        status_color = self._status_color
        if self._theme_mode == "sepia":
            self.setStyleSheet(f"""
                IndexCardWidget {{
                    background-color: #faf4e6;
                    border: 1px solid #d4c6ab;
                    border-top: 5px solid {status_color};
                    border-radius: 6px;
                }}
                IndexCardWidget:hover {{
                    border-color: #994c24;
                    background-color: #fffaf0;
                }}
                QLabel {{
                    color: #2f251b;
                    background: transparent;
                }}
            """)
            self.lbl_title.setStyleSheet("color: #2f251b; background: transparent; font-size: 13px;")
            self.lbl_stamp.setStyleSheet(
                f"color: {status_color}; border: 1px solid {status_color}; "
                "border-radius: 3px; padding: 1px 5px; font-size: 9px; font-weight: 700; "
                "letter-spacing: 0.6px; background: rgba(245, 238, 223, 0.85);"
            )
            self.txt_synopsis.setStyleSheet("""
                QTextEdit {
                    background-color: #f5eedf;
                    border: 1px solid #d4c6ab;
                    border-radius: 4px;
                    color: #2f251b;
                    font-size: 12px;
                    padding: 4px;
                }
            """)
            self.lbl_words.setStyleSheet("color: #7c6d5a; background: transparent;")
            self.lbl_status.setStyleSheet(f"color: {status_color}; background: transparent;")
        elif self._is_dark_theme:
            self.setStyleSheet(f"""
                IndexCardWidget {{
                    background-color: #1e293b;
                    border: 1px solid #334155;
                    border-top: 5px solid {status_color};
                    border-radius: 6px;
                }}
                IndexCardWidget:hover {{
                    border-color: #6366f1;
                    background-color: #253349;
                }}
                QLabel {{
                    color: #f8fafc;
                    background: transparent;
                }}
            """)
            self.lbl_title.setStyleSheet("color: #f8fafc; background: transparent; font-size: 13px;")
            self.lbl_stamp.setStyleSheet(
                f"color: {status_color}; border: 1px solid {status_color}; "
                "border-radius: 3px; padding: 1px 5px; font-size: 9px; font-weight: 700; "
                "letter-spacing: 0.6px; background: rgba(15, 23, 42, 0.55);"
            )
            self.txt_synopsis.setStyleSheet("""
                QTextEdit {
                    background-color: #0f172a;
                    border: 1px solid #334155;
                    border-radius: 4px;
                    color: #cbd5e1;
                    font-size: 12px;
                    padding: 4px;
                }
            """)
            self.lbl_words.setStyleSheet("color: #94a3b8; background: transparent;")
            self.lbl_status.setStyleSheet(f"color: {status_color}; background: transparent;")
        else:
            self.setStyleSheet(f"""
                IndexCardWidget {{
                    background-color: #fffdf5;
                    border: 1px solid #d1d5db;
                    border-top: 5px solid {status_color};
                    border-radius: 6px;
                }}
                IndexCardWidget:hover {{
                    border-color: #3b82f6;
                    background-color: #ffffff;
                }}
                QLabel {{
                    color: #0f172a;
                    background: transparent;
                }}
            """)
            self.lbl_title.setStyleSheet("color: #0f172a; background: transparent; font-size: 13px;")
            self.lbl_stamp.setStyleSheet(
                f"color: {status_color}; border: 1px solid {status_color}; "
                "border-radius: 3px; padding: 1px 5px; font-size: 9px; font-weight: 700; "
                "letter-spacing: 0.6px; background: rgba(255, 255, 255, 0.7);"
            )
            self.txt_synopsis.setStyleSheet("""
                QTextEdit {
                    background-color: #ffffff;
                    border: 1px solid #e5e7eb;
                    border-radius: 4px;
                    color: #334155;
                    font-size: 12px;
                    padding: 4px;
                }
            """)
            self.lbl_words.setStyleSheet("color: #64748b; background: transparent;")
            self.lbl_status.setStyleSheet(f"color: {status_color}; background: transparent;")

    def paintEvent(self, event):
        if not PYQT_AVAILABLE:
            return
        super().paintEvent(event)
        if not self.show_status_stamp or not self._stamp_text:
            return
        # Paint translucent diagonal watermark over card; always end() QPainter in finally to prevent Qt warnings
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            color = QColor(self._status_color)
            color.setAlpha(34 if self._is_dark_theme else 30)
            painter.setPen(color)
            font = QFont("Sans Serif", max(11, int(15 * self._scale)), QFont.Weight.Bold)
            painter.setFont(font)
            painter.save()
            painter.translate(self.width() / 2.0, self.height() / 2.0)
            painter.rotate(-22.0)
            painter.drawText(-110, -14, 220, 28, int(Qt.AlignmentFlag.AlignCenter), self._stamp_text)
            painter.restore()
        finally:
            painter.end()

    def mousePressEvent(self, event):
        if PYQT_AVAILABLE and event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        if PYQT_AVAILABLE:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not PYQT_AVAILABLE or self._drag_start_pos is None:
            return
        cur_pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        # Require platform startDragDistance so clicks/double-clicks never trigger accidental card drags
        if (cur_pos - self._drag_start_pos).manhattanLength() < QApplication.startDragDistance():
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(CARD_MIME_TYPE, self.item.id.encode("utf-8"))
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.MoveAction)
        self._drag_start_pos = None

    def dragEnterEvent(self, event):
        if PYQT_AVAILABLE and event.mimeData().hasFormat(CARD_MIME_TYPE):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not PYQT_AVAILABLE or not event.mimeData().hasFormat(CARD_MIME_TYPE):
            return
        raw = bytes(event.mimeData().data(CARD_MIME_TYPE)).decode("utf-8", errors="ignore")
        # Delegate reordering to CorkboardView so project.move_item remains the single source of truth
        if raw and raw != self.item.id:
            self.reorder_requested.emit(raw, self.item.id)
            event.acceptProposedAction()

    def mouseDoubleClickEvent(self, event):
        self.card_clicked.emit(self.item.id)

    def _on_synopsis_edit(self):
        new_text = self.txt_synopsis.toPlainText()
        self.item.synopsis = new_text
        self.synopsis_changed.emit(self.item.id, new_text)


class CorkboardView(QWidget):
    """Grid container for displaying, filtering, scaling, and reordering index cards."""
    open_document_requested = pyqtSignal(str)
    synopsis_changed = pyqtSignal(str, str)
    order_changed = pyqtSignal(str, list)  # parent_folder_id, new_children_order

    STATUS_FILTER_OPTIONS = ("All Statuses", "To Do", "In Progress", "First Draft", "Revised", "Final")
    LABEL_FILTER_OPTIONS = ("All Labels", "None", "Idea", "Chapter", "Scene", "Important", "Research")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project: Optional[MultiWriterProject] = None
        self.current_parent_id: Optional[str] = None
        self._is_dark_theme: bool = True
        self._card_scale: float = 1.0
        self._status_filter: str = "All Statuses"
        self._label_filter: str = "All Labels"
        self._cards: List[IndexCardWidget] = []
        self._empty_label: Optional[QLabel] = None

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(8)

        # Toolbar: Folder title, Status/Label filter bar, Zoom controls, Hint
        self.toolbar = QHBoxLayout()
        self.lbl_folder = QLabel("<b>Corkboard</b>")
        self.toolbar.addWidget(self.lbl_folder)
        self.toolbar.addStretch()

        self.cb_filter_status = QComboBox()
        self.cb_filter_status.addItems(list(self.STATUS_FILTER_OPTIONS))
        self.cb_filter_status.currentTextChanged.connect(self._on_filter_changed)
        self.toolbar.addWidget(self.cb_filter_status)

        self.cb_filter_label = QComboBox()
        self.cb_filter_label.addItems(list(self.LABEL_FILTER_OPTIONS))
        self.cb_filter_label.currentTextChanged.connect(self._on_filter_changed)
        self.toolbar.addWidget(self.cb_filter_label)

        self.btn_zoom_out = QPushButton("−")
        self.btn_zoom_out.setFixedWidth(28)
        self.btn_zoom_out.setToolTip("Smaller Index Cards")
        self.btn_zoom_out.clicked.connect(lambda _checked=False: self.set_card_scale(self._card_scale - 0.15))
        self.toolbar.addWidget(self.btn_zoom_out)

        self.lbl_zoom = QLabel("100%")
        self.toolbar.addWidget(self.lbl_zoom)

        self.btn_zoom_in = QPushButton("+")
        self.btn_zoom_in.setFixedWidth(28)
        self.btn_zoom_in.setToolTip("Larger Index Cards")
        self.btn_zoom_in.clicked.connect(lambda _checked=False: self.set_card_scale(self._card_scale + 0.15))
        self.toolbar.addWidget(self.btn_zoom_in)

        self.lbl_hint = QLabel("Double-click to open • Drag cards to reorder")
        self.toolbar.addWidget(self.lbl_hint)
        main_layout.addLayout(self.toolbar)

        # Scroll Area
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.container = QWidget()
        self.grid = QGridLayout(self.container)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.grid.setSpacing(16)
        self.grid.setContentsMargins(12, 12, 12, 12)
        self.scroll.setWidget(self.container)

        # Debounce synopsis keystrokes by 400 ms to avoid rewriting project.json on every character typed
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(400)
        self.save_timer.timeout.connect(self._save_project)

        main_layout.addWidget(self.scroll)
        self._show_empty_state(
            "Select a folder in the Binder or add child documents to view them as index cards."
        )
        self.apply_theme(self._is_dark_theme)

    def _style_empty_label(self) -> None:
        if self._empty_label is None:
            return
        if self._is_dark_theme:
            self._empty_label.setStyleSheet(
                "color: #94a3b8; background: transparent; padding: 24px; font-size: 13px;"
            )
        else:
            self._empty_label.setStyleSheet(
                "color: #64748b; background: transparent; padding: 24px; font-size: 13px;"
            )

    def _show_empty_state(self, message: str) -> None:
        self._empty_label = QLabel(f"<i>{html.escape(message)}</i>")
        self._empty_label.setWordWrap(True)
        self._style_empty_label()
        self.grid.addWidget(self._empty_label, 0, 0)

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        """Applies cohesive Dark, Light, or Book Sepia styling to the corkboard surface and all index cards."""
        self._theme_mode = "sepia" if str(mode or "").strip().lower() == "sepia" else ("dark" if dark else "light")
        self._is_dark_theme = (self._theme_mode == "dark")
        if self._theme_mode == "sepia":
            self.lbl_folder.setStyleSheet("color: #2f251b; font-size: 13px;")
            self.lbl_zoom.setStyleSheet("color: #7c6d5a; font-size: 11px;")
            self.lbl_hint.setStyleSheet("color: #7c6d5a; font-size: 11px;")
            self.scroll.setStyleSheet(
                "QScrollArea { background-color: #f5eedf; border: 1px solid #d4c6ab; border-radius: 6px; }"
            )
            self.container.setStyleSheet("background-color: #f5eedf;")
        elif self._is_dark_theme:
            self.lbl_folder.setStyleSheet("color: #f8fafc; font-size: 13px;")
            self.lbl_zoom.setStyleSheet("color: #cbd5e1; font-size: 11px;")
            self.lbl_hint.setStyleSheet("color: #94a3b8; font-size: 11px;")
            self.scroll.setStyleSheet(
                "QScrollArea { background-color: #0f172a; border: 1px solid #334155; border-radius: 6px; }"
            )
            self.container.setStyleSheet("background-color: #0f172a;")
        else:
            self.lbl_folder.setStyleSheet("color: #0f172a; font-size: 13px;")
            self.lbl_zoom.setStyleSheet("color: #475569; font-size: 11px;")
            self.lbl_hint.setStyleSheet("color: #64748b; font-size: 11px;")
            self.scroll.setStyleSheet(
                "QScrollArea { background-color: #f8fafc; border: 1px solid #cbd5e1; border-radius: 6px; }"
            )
            self.container.setStyleSheet("background-color: #f8fafc;")

        self._style_empty_label()
        for card in self._cards:
            card.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    def set_card_scale(self, scale: float) -> float:
        """Sets index card zoom scale in [0.6, 1.8], resizes cards, and re-flows the grid."""
        clamped = round(max(0.6, min(1.8, float(scale))), 2)
        self._card_scale = clamped
        self.lbl_zoom.setText(f"{int(round(clamped * 100))}%")
        for card in self._cards:
            card.apply_scale(clamped)
        if self.project and self.current_parent_id:
            self._render_cards()
        return self._card_scale

    def set_filters(
        self,
        status: Optional[str] = None,
        label: Optional[str] = None,
    ) -> int:
        """Filters visible index cards by status and/or label. Returns visible card count."""
        if status is not None:
            self._status_filter = status.strip() or "All Statuses"
            self.cb_filter_status.blockSignals(True)
            self.cb_filter_status.setCurrentText(self._status_filter)
            self.cb_filter_status.blockSignals(False)
        if label is not None:
            self._label_filter = label.strip() or "All Labels"
            self.cb_filter_label.blockSignals(True)
            self.cb_filter_label.setCurrentText(self._label_filter)
            self.cb_filter_label.blockSignals(False)
        self._render_cards()
        return len(self._cards)

    def _on_filter_changed(self, _val=None):
        self._status_filter = self.cb_filter_status.currentText() or "All Statuses"
        self._label_filter = self.cb_filter_label.currentText() or "All Labels"
        self._render_cards()

    def move_card(self, item_id: str, new_index: int) -> bool:
        """
        Reorders a card inside the current folder (`project.move_item` / `folder.children`),
        persists the project, refreshes the corkboard grid, and emits `order_changed`.
        """
        if not self.project or not self.current_parent_id:
            return False
        if self.current_parent_id not in self.project.items:
            return False
        folder = self.project.items[self.current_parent_id]
        if item_id not in folder.children:
            return False

        clamped_idx = max(0, min(len(folder.children) - 1, int(new_index)))
        self.project.move_item(item_id, self.current_parent_id, index=clamped_idx)
        self.project.save()
        self._render_cards()
        self.order_changed.emit(self.current_parent_id, list(folder.children))
        return True

    def _on_card_reorder_requested(self, source_id: str, target_id: str) -> None:
        if not self.project or not self.current_parent_id:
            return
        folder = self.project.items.get(self.current_parent_id)
        if not folder or target_id not in folder.children:
            return
        self.move_card(source_id, folder.children.index(target_id))

    def set_folder(self, project: MultiWriterProject, folder_id: str):
        # Flush any debounced synopsis edit before tearing down current cards to prevent data loss on switch
        if hasattr(self, "save_timer") and self.save_timer.isActive():
            self.save_timer.stop()
            self._save_project()

        self.project = project
        self.current_parent_id = folder_id
        self._render_cards()

    def _clear_grid(self) -> None:
        self._cards.clear()
        self._empty_label = None
        while self.grid.count():
            item = self.grid.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

    def _render_cards(self) -> None:
        self._clear_grid()

        if not self.project or not self.current_parent_id or self.current_parent_id not in self.project.items:
            self.lbl_folder.setText("<b>Corkboard</b>")
            self._show_empty_state(
                "Select a folder in the Binder to view its documents as index cards."
            )
            return

        folder = self.project.items[self.current_parent_id]
        safe_folder_title = html.escape(folder.title or "Folder")
        all_children = [self.project.items[cid] for cid in folder.children if cid in self.project.items]

        if not all_children:
            self.lbl_folder.setText(f"<b>Corkboard: {safe_folder_title}</b> (0 items)")
            self._show_empty_state(
                f"No child documents in '{folder.title or 'Folder'}' yet. "
                "Add scenes or sections from the Binder sidebar to see them here as index cards."
            )
            return

        filtered_children: List[BinderItem] = []
        st_filter = (self._status_filter or "All Statuses").strip().lower()
        lb_filter = (self._label_filter or "All Labels").strip().lower()
        for child in all_children:
            if st_filter not in ("", "all", "all statuses"):
                if (child.status or "").strip().lower() != st_filter:
                    continue
            if lb_filter not in ("", "all", "all labels"):
                if (child.label or "").strip().lower() != lb_filter:
                    continue
            filtered_children.append(child)

        if len(filtered_children) == len(all_children):
            self.lbl_folder.setText(f"<b>Corkboard: {safe_folder_title}</b> ({len(all_children)} items)")
        else:
            self.lbl_folder.setText(
                f"<b>Corkboard: {safe_folder_title}</b> ({len(filtered_children)} / {len(all_children)} items)"
            )

        if not filtered_children:
            self._show_empty_state("No index cards match the active Status/Label filter.")
            return

        # Scale column count inversely with zoom (1..5 cols) so zoomed-in cards reflow instead of clipping
        cols = max(1, min(5, int(round(3.0 / self._card_scale))))
        for idx, child in enumerate(filtered_children):
            words = self.project.get_word_count(child.id)
            card = IndexCardWidget(
                child,
                words,
                dark=self._is_dark_theme,
                scale=self._card_scale,
            )
            card.card_clicked.connect(self.open_document_requested.emit)
            card.synopsis_changed.connect(self._on_card_synopsis_changed)
            card.reorder_requested.connect(self._on_card_reorder_requested)
            self._cards.append(card)
            row = idx // cols
            col = idx % cols
            self.grid.addWidget(card, row, col)

    def _on_card_synopsis_changed(self, item_id: str, new_text: str):
        if self.project and item_id in self.project.items:
            self.project.items[item_id].synopsis = new_text
            self.project.mark_dirty()
            self.save_timer.start(400)
        self.synopsis_changed.emit(item_id, new_text)

    def _save_project(self):
        if self.project:
            self.project.save()
