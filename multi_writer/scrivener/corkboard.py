"""
Scrivener-style Corkboard View.
Renders child documents as visual index cards with synopses, status pins, and word counts.
"""

import html
from typing import List, Callable, Optional
try:
    from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                                 QScrollArea, QFrame, QTextEdit, QGridLayout,
                                 QPushButton, QComboBox)
    from PyQt6.QtCore import Qt, pyqtSignal, QTimer
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False
    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._text = str(args[0]) if args and isinstance(args[0], str) else ""
            self.textChanged = self._sig()
        def _sig(self):
            class _Sig:
                def __init__(self): self._cbs = []
                def connect(self, cb): self._cbs.append(cb)
                def emit(self, *a, **k):
                    for cb in self._cbs: cb(*a, **k)
            return _Sig()
        def setContentsMargins(self, *a, **k): pass
        def addWidget(self, *a, **k): pass
        def addLayout(self, *a, **k): pass
        def addStretch(self, *a, **k): pass
        def setStyleSheet(self, *a, **k): pass
        def setFixedSize(self, *a, **k): pass
        def setCursor(self, *a, **k): pass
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
    def pyqtSignal(*args, **kwargs):
        class _Signal:
            def __init__(self): self._cbs = []
            def connect(self, cb): self._cbs.append(cb)
            def emit(self, *a, **k):
                for cb in self._cbs: cb(*a, **k)
        return _Signal()
from ..core.project import MultiWriterProject, BinderItem


class IndexCardWidget(QFrame):
    """Visual index card for a manuscript scene or chapter."""
    card_clicked = pyqtSignal(str)
    synopsis_changed = pyqtSignal(str, str)

    def __init__(self, item: BinderItem, word_count: int, parent=None):
        super().__init__(parent)
        self.item = item
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setFixedSize(260, 200)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        status_colors = {
            "To Do": "#ef4444",
            "In Progress": "#f59e0b",
            "First Draft": "#3b82f6",
            "Revised": "#8b5cf6",
            "Final": "#10b981",
        }
        status_color = status_colors.get(item.status, "#64748b")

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
                color: #1f2937;
            }}
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)

        # Header (strictly HTML-escaped title to prevent rich-text/HTML injection in QLabel)
        header = QHBoxLayout()
        safe_title = html.escape(item.title or "Untitled")
        self.lbl_title = QLabel(f"<b>{safe_title}</b>")
        self.lbl_title.setWordWrap(True)
        header.addWidget(self.lbl_title)
        layout.addLayout(header)

        # Synopsis Editor (plain text mode prevents HTML rendering in synopsis)
        self.txt_synopsis = QTextEdit()
        self.txt_synopsis.setPlaceholderText("Synopsis / Scene Goal...")
        self.txt_synopsis.setPlainText(item.synopsis or "")
        self.txt_synopsis.setToolTip(html.escape(item.synopsis or ""))
        self.txt_synopsis.setStyleSheet("""
            QTextEdit {
                background: transparent;
                border: none;
                color: #4b5563;
                font-size: 12px;
            }
        """)
        self.txt_synopsis.textChanged.connect(self._on_synopsis_edit)
        layout.addWidget(self.txt_synopsis)

        # Footer (Word count & HTML-escaped Status)
        footer = QHBoxLayout()
        target_str = f" / {item.target_words}" if item.target_words > 0 else ""
        self.lbl_words = QLabel(f"<small>{word_count}{target_str} words</small>")
        self.lbl_words.setStyleSheet("color: #6b7280;")

        safe_status = html.escape(item.status or "To Do")
        self.lbl_status = QLabel(f"<small><b>{safe_status}</b></small>")
        self.lbl_status.setStyleSheet(f"color: {status_color};")

        footer.addWidget(self.lbl_words)
        footer.addStretch()
        footer.addWidget(self.lbl_status)
        layout.addLayout(footer)

    def mouseDoubleClickEvent(self, event):
        self.card_clicked.emit(self.item.id)

    def _on_synopsis_edit(self):
        new_text = self.txt_synopsis.toPlainText()
        self.item.synopsis = new_text
        self.synopsis_changed.emit(self.item.id, new_text)


class CorkboardView(QWidget):
    """Grid container for displaying index cards."""
    open_document_requested = pyqtSignal(str)
    synopsis_changed = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project: Optional[MultiWriterProject] = None
        self.current_parent_id: Optional[str] = None

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)

        # Toolbar
        self.toolbar = QHBoxLayout()
        self.lbl_folder = QLabel("<b>Corkboard</b>")
        self.toolbar.addWidget(self.lbl_folder)
        self.toolbar.addStretch()
        main_layout.addLayout(self.toolbar)

        # Scroll Area
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.container = QWidget()
        self.grid = QGridLayout(self.container)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.grid.setSpacing(16)
        self.scroll.setWidget(self.container)

        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(400)
        self.save_timer.timeout.connect(self._save_project)

        main_layout.addWidget(self.scroll)

    def set_folder(self, project: MultiWriterProject, folder_id: str):
        if hasattr(self, 'save_timer') and self.save_timer.isActive():
            self.save_timer.stop()
            self._save_project()

        self.project = project
        self.current_parent_id = folder_id

        # Clear existing cards
        while self.grid.count():
            item = self.grid.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        if folder_id not in project.items:
            return

        folder = project.items[folder_id]
        safe_folder_title = html.escape(folder.title or "Folder")
        self.lbl_folder.setText(f"<b>Corkboard: {safe_folder_title}</b> ({len(folder.children)} items)")

        cols = 3
        for idx, child_id in enumerate(folder.children):
            if child_id in project.items:
                child = project.items[child_id]
                words = project.get_word_count(child.id)
                card = IndexCardWidget(child, words)
                card.card_clicked.connect(self.open_document_requested.emit)
                card.synopsis_changed.connect(self._on_card_synopsis_changed)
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
