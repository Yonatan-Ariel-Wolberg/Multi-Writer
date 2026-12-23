"""
Multi-Writer — Offline Jupyter (.ipynb) & RStudio Notebook Studio UI Tab
======================================================================
Module:       multi_writer.data_studio.notebook_tab
Layer:        Data Studio
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib; multi_writer.data_studio.notebook_kernel;
              optional PySide6 / PyQt6 via ui.qt_compat

Purpose:
    Implements ``NotebookStudioTab(QWidget)``, an offline, zero-socket
    computational notebook workspace combining JupyterLab-style interactive
    Python/R/SQL/Markdown cells with an RStudio-style Variable / Environment
    Explorer dock pane and Light / Dark / Book Sepia editorial theming.

Key Invariants & Design Notes:
    - Lazy kernel startup: ``__init__`` NEVER spawns Python or R subprocesses so
      application startup stays instant; kernels launch on first cell execution.
    - Clean subprocess lifecycle: ``shutdown_kernels()``, ``shutdown()``, and
      ``closeEvent()`` terminate all kernel workers and remove temporary session
      directories cleanly without orphan processes.
    - Full headless Qt compatibility via ``ui.qt_compat`` + structured headless
      shims so unit tests and CI validate cell execution, environment table
      population, and 3-theme parity with or without PySide6/X11.
    - Zero silent ``except ...: pass`` handlers and zero in-process ``eval()``
      or ``exec()`` calls.
"""

from __future__ import annotations

import base64
import html as html_lib
import os
import re
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Set

from ..core.logging_utils import get_logger, log_suppressed
from ..ui.qt_compat import (
    QT_AVAILABLE,
    QtCore,
    QtGui,
    QtWidgets,
    Signal,
)
from ..ui.theme import get_theme_tokens, normalize_theme_mode
from .notebook_kernel import (
    NotebookCell,
    NotebookDebugger,
    NotebookDocument,
    PersistentPythonKernel,
    PersistentRKernel,
    discover_local_environments,
    render_outputs_to_html,
)

_logger = get_logger("data_studio.notebook_tab")

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None and QtGui is not None:
    QWidget = QtWidgets.QWidget
    QFrame = QtWidgets.QFrame
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QSplitter = QtWidgets.QSplitter
    QScrollArea = QtWidgets.QScrollArea
    QLabel = QtWidgets.QLabel
    QPushButton = QtWidgets.QPushButton
    QComboBox = QtWidgets.QComboBox
    QCheckBox = QtWidgets.QCheckBox
    QSpinBox = QtWidgets.QSpinBox
    QDoubleSpinBox = QtWidgets.QDoubleSpinBox
    QPlainTextEdit = QtWidgets.QPlainTextEdit
    QTextBrowser = QtWidgets.QTextBrowser
    QTableWidget = QtWidgets.QTableWidget
    QTableWidgetItem = QtWidgets.QTableWidgetItem
    QHeaderView = QtWidgets.QHeaderView
    QFileDialog = QtWidgets.QFileDialog
    QMessageBox = QtWidgets.QMessageBox
    QSizePolicy = QtWidgets.QSizePolicy
    Qt = QtCore.Qt
    QFont = QtGui.QFont
    QPixmap = QtGui.QPixmap
else:
    class _HeadlessSignalObj:
        def __init__(self) -> None:
            self._cbs: List[Any] = []

        def connect(self, cb: Any) -> None:
            if callable(cb) and cb not in self._cbs:
                self._cbs.append(cb)

        def disconnect(self, cb: Any = None) -> None:
            if cb is None:
                self._cbs.clear()
            elif cb in self._cbs:
                self._cbs.remove(cb)

        def emit(self, *args: Any, **kwargs: Any) -> None:
            for cb in list(self._cbs):
                cb(*args, **kwargs)

    class _HeadlessWidget:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self._parent = kwargs.get("parent", args[0] if (args and not isinstance(args[0], str)) else None)
            self._text = str(args[0]) if (args and isinstance(args[0], str)) else ""
            self._html = ""
            self._stylesheet = ""
            self._object_name = ""
            self._visible = True
            self._enabled = True
            self._tooltip = ""
            self._children: List[Any] = []
            self._signals: Dict[str, _HeadlessSignalObj] = {}
            self._props: Dict[str, Any] = {}
            self._layout: Any = None
            self._min_h = 0
            self._max_h = 16777215
            self._pixmap: Any = None

        def __getattr__(self, name: str) -> Any:
            if name.startswith("_"):
                raise AttributeError(name)
            if name in ("clicked", "textChanged", "currentChanged", "cellClicked"):
                sig = self._signals.get(name)
                if sig is None:
                    sig = _HeadlessSignalObj()
                    self._signals[name] = sig
                return sig
            return lambda *a, **k: self

        def setObjectName(self, name: str) -> None:
            self._object_name = str(name)

        def objectName(self) -> str:
            return self._object_name

        def setStyleSheet(self, css: str = "") -> None:
            self._stylesheet = str(css or "")

        def styleSheet(self) -> str:
            return self._stylesheet

        def setToolTip(self, tip: str) -> None:
            self._tooltip = str(tip or "")

        def toolTip(self) -> str:
            return self._tooltip

        def setEnabled(self, enabled: bool) -> None:
            self._enabled = bool(enabled)

        def isEnabled(self) -> bool:
            return self._enabled

        def setVisible(self, vis: bool) -> None:
            self._visible = bool(vis)

        def isVisible(self) -> bool:
            return self._visible

        def show(self) -> None:
            self._visible = True

        def hide(self) -> None:
            self._visible = False

        def setText(self, text: str) -> None:
            self._text = str(text or "")

        def text(self) -> str:
            return self._text

        def setPlainText(self, text: str) -> None:
            self._text = str(text or "")

        def toPlainText(self) -> str:
            return self._text

        def setHtml(self, html_str: str) -> None:
            self._html = str(html_str or "")

        def toHtml(self) -> str:
            return self._html

        def setLayout(self, lay: Any) -> None:
            self._layout = lay

        def layout(self) -> Any:
            return self._layout

        def setWidget(self, w: Any) -> None:
            self._children = [w]

        def addWidget(self, w: Any, *a: Any, **k: Any) -> None:
            self._children.append(w)

        def insertWidget(self, idx: int, w: Any, *a: Any, **k: Any) -> None:
            self._children.insert(idx, w)

        def removeWidget(self, w: Any) -> None:
            if w in self._children:
                self._children.remove(w)

        def addLayout(self, lay: Any, *a: Any, **k: Any) -> None:
            self._children.append(lay)

        def addStretch(self, *a: Any, **k: Any) -> None:
            return None

        def setContentsMargins(self, *a: Any) -> None:
            return None

        def setSpacing(self, *a: Any) -> None:
            return None

        def setSizes(self, *a: Any) -> None:
            return None

        def setMinimumHeight(self, h: int) -> None:
            self._min_h = int(h)

        def setMaximumHeight(self, h: int) -> None:
            self._max_h = int(h)

        def setFixedHeight(self, h: int) -> None:
            self._min_h = int(h)
            self._max_h = int(h)

        def setPixmap(self, pm: Any) -> None:
            self._pixmap = pm

        def setParent(self, parent: Any) -> None:
            self._parent = parent

        def deleteLater(self) -> None:
            return None

        def close(self) -> bool:
            ev = type("_Ev", (), {"accept": lambda s: None, "ignore": lambda s: None})()
            self.closeEvent(ev)
            return True

        def closeEvent(self, event: Any) -> None:
            if hasattr(event, "accept"):
                event.accept()

        def click(self) -> None:
            sig = self._signals.get("clicked")
            if sig is not None:
                sig.emit(False)

    class _HeadlessTableItem:
        def __init__(self, text: str = "") -> None:
            self._text = str(text or "")
            self._flags = 0

        def text(self) -> str:
            return self._text

        def setText(self, text: str) -> None:
            self._text = str(text or "")

        def setFlags(self, flags: Any) -> None:
            self._flags = flags

        def flags(self) -> Any:
            return self._flags

    class _HeadlessTableWidget(_HeadlessWidget):
        def __init__(self, rows: int = 0, cols: int = 0, parent: Any = None) -> None:
            super().__init__(parent=parent)
            self._rows = int(rows)
            self._cols = int(cols)
            self._cells: Dict[tuple, _HeadlessTableItem] = {}
            self._hlabels: List[str] = []

        def setRowCount(self, rows: int) -> None:
            self._rows = int(rows)

        def rowCount(self) -> int:
            return self._rows

        def setColumnCount(self, cols: int) -> None:
            self._cols = int(cols)

        def columnCount(self) -> int:
            return self._cols

        def setHorizontalHeaderLabels(self, labels: List[str]) -> None:
            self._hlabels = [str(x) for x in labels]

        def horizontalHeaderLabels(self) -> List[str]:
            return list(self._hlabels)

        def setItem(self, row: int, col: int, item: _HeadlessTableItem) -> None:
            self._cells[(int(row), int(col))] = item

        def item(self, row: int, col: int) -> Optional[_HeadlessTableItem]:
            return self._cells.get((int(row), int(col)))

        def clearContents(self) -> None:
            self._cells.clear()

        def horizontalHeader(self) -> Any:
            return _HeadlessWidget()

        def verticalHeader(self) -> Any:
            return _HeadlessWidget()

    class _HeadlessFrame(_HeadlessWidget):
        class Shape:
            StyledPanel = 1
            NoFrame = 0

    class _HeadlessHeaderView:
        class ResizeMode:
            Stretch = 1
            ResizeToContents = 3
            Interactive = 0

    class _HeadlessQt:
        class Orientation:
            Horizontal = 1
            Vertical = 2

        class AlignmentFlag:
            AlignTop = 1
            AlignLeft = 2
            AlignCenter = 4

        class ItemFlag:
            ItemIsEditable = 2

    class _HeadlessSizePolicy:
        class Policy:
            Expanding = 7
            Preferred = 5
            Minimum = 1

    class _HeadlessFileDialog:
        @staticmethod
        def getOpenFileName(*a: Any, **k: Any) -> tuple:
            return ("", "")

        @staticmethod
        def getSaveFileName(*a: Any, **k: Any) -> tuple:
            return ("", "")

    class _HeadlessMessageBox:
        @staticmethod
        def warning(*a: Any, **k: Any) -> None:
            return None

        @staticmethod
        def information(*a: Any, **k: Any) -> None:
            return None

        @staticmethod
        def critical(*a: Any, **k: Any) -> None:
            return None

    class _HeadlessFont:
        def __init__(self, family: str = "monospace", point_size: int = 10) -> None:
            self._family = family
            self._size = point_size

    class _HeadlessPixmap:
        def loadFromData(self, _data: bytes) -> bool:
            return False

        def isNull(self) -> bool:
            return True

    class _HeadlessComboBox(_HeadlessWidget):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self._items: List[tuple] = []
            self._index: int = -1
            self.currentIndexChanged = _HeadlessSignalObj()

        def clear(self) -> None:
            self._items.clear()
            self._index = -1

        def addItem(self, text: str, data: Any = None) -> None:
            self._items.append((str(text), data))
            if self._index == -1:
                self._index = 0

        def count(self) -> int:
            return len(self._items)

        def itemText(self, idx: int) -> str:
            return self._items[idx][0] if 0 <= idx < len(self._items) else ""

        def itemData(self, idx: int) -> Any:
            return self._items[idx][1] if 0 <= idx < len(self._items) else None

        def currentIndex(self) -> int:
            return self._index

        def currentText(self) -> str:
            return self.itemText(self._index)

        def currentData(self) -> Any:
            return self.itemData(self._index)

        def findData(self, val: Any) -> int:
            for i, (_t, d) in enumerate(self._items):
                if d == val:
                    return i
            return -1

        def setCurrentIndex(self, idx: int) -> None:
            if 0 <= idx < len(self._items) and idx != self._index:
                self._index = idx
                self.currentIndexChanged.emit(idx)

    class _HeadlessCheckBox(_HeadlessWidget):
        def __init__(self, text: str = "", parent: Any = None) -> None:
            super().__init__(text, parent=parent)
            self._checked = False
            self.toggled = _HeadlessSignalObj()

        def isChecked(self) -> bool:
            return self._checked

        def setChecked(self, val: bool) -> None:
            b = bool(val)
            if b != self._checked:
                self._checked = b
                self.toggled.emit(b)

    class _HeadlessSpinBox(_HeadlessWidget):
        def __init__(self, parent: Any = None) -> None:
            super().__init__(parent=parent)
            self._val: float = 0
            self._min: float = -1e9
            self._max: float = 1e9
            self._step: float = 1
            self.valueChanged = _HeadlessSignalObj()

        def setRange(self, lo: float, hi: float) -> None:
            self._min = lo
            self._max = hi

        def setSingleStep(self, st: float) -> None:
            self._step = st

        def setValue(self, val: float) -> None:
            clamped = max(self._min, min(self._max, val))
            if clamped != self._val:
                self._val = clamped
                self.valueChanged.emit(clamped)

        def value(self) -> float:
            return self._val

    QWidget = _HeadlessWidget
    QFrame = _HeadlessFrame
    QVBoxLayout = _HeadlessWidget
    QHBoxLayout = _HeadlessWidget
    QSplitter = _HeadlessWidget
    QScrollArea = _HeadlessWidget
    QLabel = _HeadlessWidget
    QPushButton = _HeadlessWidget
    QComboBox = _HeadlessComboBox
    QCheckBox = _HeadlessCheckBox
    QSpinBox = _HeadlessSpinBox
    QDoubleSpinBox = _HeadlessSpinBox
    QPlainTextEdit = _HeadlessWidget
    QTextBrowser = _HeadlessWidget
    QTableWidget = _HeadlessTableWidget
    QTableWidgetItem = _HeadlessTableItem
    QHeaderView = _HeadlessHeaderView
    QFileDialog = _HeadlessFileDialog
    QMessageBox = _HeadlessMessageBox
    QSizePolicy = _HeadlessSizePolicy
    Qt = _HeadlessQt
    QFont = _HeadlessFont
    QPixmap = _HeadlessPixmap


def _render_simple_markdown_html(md_text: str, tokens: Dict[str, str]) -> str:
    """Lightweight stdlib Markdown-to-HTML renderer for notebook Markdown cells."""
    lines = str(md_text or "").replace("\r\n", "\n").split("\n")
    out: List[str] = [
        f"<style>"
        f"body {{ margin: 4px 6px; font-family: -apple-system, 'Segoe UI', sans-serif; "
        f"font-size: 13px; color: {tokens['text']}; background: {tokens['editor_bg']}; line-height: 1.5; }}"
        f"h1,h2,h3,h4 {{ margin: 6px 0 4px 0; color: {tokens['text']}; }}"
        f"code {{ background: {tokens['surface_alt']}; padding: 1px 4px; border-radius: 3px; "
        f"font-family: ui-monospace, Consolas, monospace; font-size: 12px; }}"
        f"blockquote {{ border-left: 3px solid {tokens['accent']}; margin: 4px 0; "
        f"padding: 2px 8px; color: {tokens['text_muted']}; }}"
        f"</style>"
    ]

    def _inline(text: str) -> str:
        esc = html_lib.escape(text)
        esc = re.sub(r"`([^`]+)`", r"<code>\1</code>", esc)
        esc = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", esc)
        esc = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", esc)
        return esc

    in_list = False
    for raw in lines:
        s = raw.strip()
        if not s:
            if in_list:
                out.append("</ul>")
                in_list = False
            continue
        hm = re.match(r"^(#{1,4})\s+(.*)$", s)
        if hm:
            if in_list:
                out.append("</ul>")
                in_list = False
            lvl = len(hm.group(1))
            out.append(f"<h{lvl}>{_inline(hm.group(2))}</h{lvl}>")
        elif s.startswith(("- ", "* ")):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_inline(s[2:])}</li>")
        elif s.startswith("> "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<blockquote>{_inline(s[2:])}</blockquote>")
        else:
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<p>{_inline(s)}</p>")
    if in_list:
        out.append("</ul>")
    return "".join(out)


class _NotebookCellCard(QFrame):
    """Interactive visual card for one notebook cell (header, editor, inline outputs)."""

    def __init__(
        self,
        cell: NotebookCell,
        index: int,
        owner: "NotebookStudioTab",
        tokens: Dict[str, str],
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.cell = cell
        self.index = index
        self._owner = owner
        self._tokens = dict(tokens)
        self._selected = False

        self.setObjectName("NotebookCellCard")
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        root.setSpacing(5)

        # Header bar: [n] | LANG badge | spacer | Run | Up | Down | Delete
        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(6)

        self.lbl_exec_count = QLabel(self._format_exec_label())
        self.lbl_exec_count.setObjectName("NotebookExecBadge")
        hdr.addWidget(self.lbl_exec_count)

        self.lbl_lang_badge = QLabel(self._format_lang_label())
        self.lbl_lang_badge.setObjectName("NotebookLangBadge")
        hdr.addWidget(self.lbl_lang_badge)

        hdr.addStretch(1)

        self.btn_run = QPushButton("Run")
        self.btn_run.setObjectName("NotebookCellRunBtn")
        self.btn_run.setToolTip("Execute this cell")
        self.btn_run.clicked.connect(lambda _checked=False: self._owner.run_cell(self.index))
        hdr.addWidget(self.btn_run)

        self.btn_up = QPushButton("Up")
        self.btn_up.setObjectName("NotebookCellMoveUpBtn")
        self.btn_up.setToolTip("Move cell up")
        self.btn_up.clicked.connect(lambda _checked=False: self._owner.move_cell_up(self.index))
        hdr.addWidget(self.btn_up)

        self.btn_down = QPushButton("Down")
        self.btn_down.setObjectName("NotebookCellMoveDownBtn")
        self.btn_down.setToolTip("Move cell down")
        self.btn_down.clicked.connect(lambda _checked=False: self._owner.move_cell_down(self.index))
        hdr.addWidget(self.btn_down)

        self.btn_delete = QPushButton("Delete")
        self.btn_delete.setObjectName("NotebookCellDeleteBtn")
        self.btn_delete.setToolTip("Delete this cell")
        self.btn_delete.clicked.connect(lambda _checked=False: self._owner.delete_cell(self.index))
        hdr.addWidget(self.btn_delete)

        root.addLayout(hdr)

        # Monospace code / markdown editor
        self.editor = QPlainTextEdit()
        self.editor.setObjectName("NotebookCellEditor")
        if QT_AVAILABLE:
            mono = QFont("Consolas", 10)
            mono.setStyleHint(QFont.StyleHint.Monospace)
            self.editor.setFont(mono)
        self.editor.setPlainText(cell.source)
        self.editor.setMinimumHeight(68)
        self.editor.setMaximumHeight(260)
        root.addWidget(self.editor)

        # Inline output renderer (rich HTML tables, SVG/PNG images, stdout/stderr/tracebacks)
        self.output_view = QTextBrowser()
        self.output_view.setObjectName("NotebookCellOutput")
        if QT_AVAILABLE:
            self.output_view.setOpenExternalLinks(False)
        self.output_view.setMinimumHeight(0)
        self.output_view.setMaximumHeight(320)
        root.addWidget(self.output_view)

        # Optional native QLabel pixmap preview for crisp inline PNG/SVG plots in Qt6
        self.media_label = QLabel()
        self.media_label.setObjectName("NotebookCellMedia")
        self.media_label.hide()
        root.addWidget(self.media_label)

        self.apply_theme(tokens)
        self.refresh_outputs()

    def _format_exec_label(self) -> str:
        if self.cell.cell_type == "markdown":
            return f"[MD #{self.index + 1}]"
        if self.cell.cell_type == "raw":
            return f"[RAW #{self.index + 1}]"
        if self.cell.execution_count is not None:
            return f"[{self.cell.execution_count}]"
        return "[ ]"

    def _format_lang_label(self) -> str:
        if self.cell.cell_type == "markdown":
            return "MARKDOWN"
        if self.cell.cell_type == "raw":
            return "RAW"
        return self.cell.language.upper()

    def set_index(self, new_index: int) -> None:
        self.index = int(new_index)
        self.lbl_exec_count.setText(self._format_exec_label())

    def set_selected(self, selected: bool) -> None:
        self._selected = bool(selected)
        self.apply_theme(self._tokens)

    def sync_source_to_cell(self) -> str:
        text = self.editor.toPlainText()
        self.cell.source = text
        return text

    def refresh_outputs(self) -> None:
        self.lbl_exec_count.setText(self._format_exec_label())
        self.lbl_lang_badge.setText(self._format_lang_label())

        if self.cell.cell_type == "markdown" and self.cell.outputs:
            rendered = _render_simple_markdown_html(self.cell.source, self._tokens)
            self.output_view.setHtml(rendered)
            self.output_view.show()
            self.media_label.hide()
            return

        if not self.cell.outputs:
            self.output_view.setHtml("")
            self.output_view.hide()
            self.media_label.hide()
            return

        html_out = render_outputs_to_html(self.cell.outputs, tokens=self._tokens)
        self.output_view.setHtml(html_out)
        self.output_view.show()

        # Populate native QPixmap preview when a real Qt binding has a PNG output
        shown_pixmap = False
        if QT_AVAILABLE:
            for out in self.cell.outputs:
                data = out.get("data") if isinstance(out, dict) else None
                if not isinstance(data, dict):
                    continue
                png_b64 = data.get("image/png")
                if isinstance(png_b64, str) and png_b64.strip():
                    try:
                        raw_bytes = base64.b64decode(png_b64.strip())
                        pm = QPixmap()
                        if pm.loadFromData(raw_bytes) and not pm.isNull():
                            if hasattr(pm, "width") and pm.width() > 680:
                                pm = pm.scaledToWidth(680, Qt.TransformationMode.SmoothTransformation)
                            self.media_label.setPixmap(pm)
                            self.media_label.show()
                            shown_pixmap = True
                            break
                    except Exception as exc:
                        log_suppressed(_logger, "Failed decoding inline PNG preview pixmap", exc)
        if not shown_pixmap:
            self.media_label.hide()

    def apply_theme(self, tokens: Dict[str, str]) -> None:
        self._tokens = dict(tokens)
        border_col = tokens["accent"] if self._selected else tokens["card_border"]
        self.setStyleSheet(
            f"QFrame#NotebookCellCard {{ background-color: {tokens['card_bg']}; "
            f"border: 1px solid {border_col}; border-radius: 6px; }}"
        )
        self.lbl_exec_count.setStyleSheet(
            f"color: {tokens['text_muted']}; font-family: ui-monospace, Consolas, monospace; "
            f"font-weight: 600; font-size: 11px; padding: 2px 4px;"
        )
        self.lbl_lang_badge.setStyleSheet(
            f"background-color: {tokens['accent_subtle']}; color: {tokens['accent']}; "
            f"border: 1px solid {tokens['border']}; border-radius: 3px; "
            f"font-size: 10px; font-weight: 700; padding: 1px 6px;"
        )
        btn_css = (
            f"QPushButton {{ background-color: {tokens['surface']}; color: {tokens['text']}; "
            f"border: 1px solid {tokens['border']}; border-radius: 4px; "
            f"padding: 2px 8px; font-size: 11px; }}"
            f"QPushButton:hover {{ background-color: {tokens['hover_bg']}; }}"
        )
        run_css = (
            f"QPushButton {{ background-color: {tokens['accent']}; color: #ffffff; "
            f"border: 1px solid {tokens['accent']}; border-radius: 4px; "
            f"padding: 2px 10px; font-size: 11px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {tokens['accent_hover']}; }}"
        )
        self.btn_run.setStyleSheet(run_css)
        self.btn_up.setStyleSheet(btn_css)
        self.btn_down.setStyleSheet(btn_css)
        self.btn_delete.setStyleSheet(btn_css)
        self.editor.setStyleSheet(
            f"QPlainTextEdit {{ background-color: {tokens['input_bg']}; color: {tokens['text']}; "
            f"border: 1px solid {tokens['border']}; border-radius: 4px; padding: 6px; "
            f"selection-background-color: {tokens['selection_bg']}; "
            f"selection-color: {tokens['selection_text']}; }}"
        )
        self.output_view.setStyleSheet(
            f"QTextBrowser {{ background-color: {tokens['editor_bg']}; color: {tokens['text']}; "
            f"border: 1px solid {tokens['divider']}; border-radius: 4px; padding: 4px; }}"
        )
        if self.cell.outputs:
            self.refresh_outputs()


class NotebookStudioTab(QWidget):
    """
    Offline Jupyter (.ipynb v4.5) & RStudio Notebook Studio workspace widget.

    Signals:
        insert_into_document(str): Emitted when exporting notebook Markdown +
            outputs into the active manuscript editor.
        status_message(str): Emitted on kernel execution, I/O, or status changes.
    """

    insert_into_document = Signal(str)
    status_message = Signal(str)

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.setObjectName("NotebookStudioTab")

        # Lazy kernels — ZERO subprocesses spawned during __init__!
        self._py_kernel = PersistentPythonKernel()
        self._r_kernel = PersistentRKernel()
        self.document = NotebookDocument(cells=[])
        self._current_path: Optional[str] = None
        self._selected_index: int = -1
        self._theme_mode: str = "light"
        self._tokens: Dict[str, str] = get_theme_tokens(dark=False, mode="light")
        self._cell_cards: List[_NotebookCellCard] = []
        self._py_variables: List[Dict[str, str]] = []
        self._r_variables: List[Dict[str, str]] = []
        self._debugger = NotebookDebugger()
        self._cell_breakpoints: Dict[str, Set[int]] = {}
        self._last_debug_result: Optional[Dict[str, Any]] = None
        self._reactive_widgets: Dict[str, Dict[str, Any]] = {}
        self._widget_controls: Dict[str, Any] = {}
        self._local_envs: List[Dict[str, str]] = [
            {
                "name": "Current Python",
                "kind": "python",
                "executable": os.path.abspath(sys.executable),
                "version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            }
        ]
        self._updating_env_combo: bool = False
        self._updating_widget_bar: bool = False

        self._build_ui()
        self.apply_theme("light")

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(6)

        # 1. Top Toolbar
        self.toolbar_frame = QFrame(self)
        self.toolbar_frame.setObjectName("NotebookToolbar")
        tb_lay = QHBoxLayout(self.toolbar_frame)
        tb_lay.setContentsMargins(6, 4, 6, 4)
        tb_lay.setSpacing(5)

        self.btn_add_python = QPushButton("+ Python")
        self.btn_add_python.clicked.connect(lambda _c=False: self.add_cell("code", "python", ""))
        tb_lay.addWidget(self.btn_add_python)

        self.btn_add_r = QPushButton("+ R")
        self.btn_add_r.clicked.connect(lambda _c=False: self.add_cell("code", "r", ""))
        tb_lay.addWidget(self.btn_add_r)

        self.btn_add_sql = QPushButton("+ SQL")
        self.btn_add_sql.clicked.connect(lambda _c=False: self.add_cell("code", "sql", ""))
        tb_lay.addWidget(self.btn_add_sql)

        self.btn_add_markdown = QPushButton("+ Markdown")
        self.btn_add_markdown.clicked.connect(lambda _c=False: self.add_cell("markdown", "python", ""))
        tb_lay.addWidget(self.btn_add_markdown)

        self.btn_run_cell = QPushButton("Run Cell")
        self.btn_run_cell.clicked.connect(lambda _c=False: self._run_selected_cell())
        tb_lay.addWidget(self.btn_run_cell)

        self.btn_run_all = QPushButton("Run All")
        self.btn_run_all.clicked.connect(lambda _c=False: self.run_all_cells())
        tb_lay.addWidget(self.btn_run_all)

        self.btn_restart_kernel = QPushButton("Restart Kernel")
        self.btn_restart_kernel.clicked.connect(lambda _c=False: self.restart_kernel())
        tb_lay.addWidget(self.btn_restart_kernel)

        tb_lay.addStretch(1)

        self.btn_open_ipynb = QPushButton("Open .ipynb")
        self.btn_open_ipynb.clicked.connect(lambda _c=False: self._prompt_open_ipynb())
        tb_lay.addWidget(self.btn_open_ipynb)

        self.btn_save_ipynb = QPushButton("Save .ipynb")
        self.btn_save_ipynb.clicked.connect(lambda _c=False: self._prompt_save_ipynb())
        tb_lay.addWidget(self.btn_save_ipynb)

        self.btn_export_manuscript = QPushButton("Export to Manuscript")
        self.btn_export_manuscript.clicked.connect(lambda _c=False: self.export_to_manuscript())
        tb_lay.addWidget(self.btn_export_manuscript)

        outer.addWidget(self.toolbar_frame)

        # 1b. Debugger & Local Environment Picker Toolbar
        self.debug_toolbar_frame = QFrame(self)
        self.debug_toolbar_frame.setObjectName("NotebookDebugToolbar")
        dbg_lay = QHBoxLayout(self.debug_toolbar_frame)
        dbg_lay.setContentsMargins(6, 4, 6, 4)
        dbg_lay.setSpacing(6)

        self.bp_line_spin = QSpinBox(self.debug_toolbar_frame)
        self.bp_line_spin.setObjectName("NotebookBreakpointLineSpin")
        self.bp_line_spin.setRange(1, 10000)
        self.bp_line_spin.setValue(1)
        if hasattr(self.bp_line_spin, "setPrefix"):
            self.bp_line_spin.setPrefix("Line ")
        dbg_lay.addWidget(self.bp_line_spin)

        self.btn_toggle_breakpoint = QPushButton("Toggle Breakpoint")
        self.btn_toggle_breakpoint.setObjectName("NotebookToggleBreakpointBtn")
        self.btn_toggle_breakpoint.clicked.connect(
            lambda _c=False: self.toggle_breakpoint(int(self.bp_line_spin.value()))
        )
        dbg_lay.addWidget(self.btn_toggle_breakpoint)

        self.btn_debug_cell = QPushButton("Debug Cell")
        self.btn_debug_cell.setObjectName("NotebookDebugCellBtn")
        self.btn_debug_cell.clicked.connect(lambda _c=False: self.debug_cell())
        dbg_lay.addWidget(self.btn_debug_cell)

        self.btn_debug_step = QPushButton("Step")
        self.btn_debug_step.setObjectName("NotebookDebugStepBtn")
        self.btn_debug_step.clicked.connect(lambda _c=False: self.debug_step_over())
        dbg_lay.addWidget(self.btn_debug_step)

        self.btn_debug_continue = QPushButton("Continue")
        self.btn_debug_continue.setObjectName("NotebookDebugContinueBtn")
        self.btn_debug_continue.clicked.connect(lambda _c=False: self.debug_continue())
        dbg_lay.addWidget(self.btn_debug_continue)

        dbg_lay.addStretch(1)

        self.lbl_env_picker = QLabel("Environment:")
        dbg_lay.addWidget(self.lbl_env_picker)

        self.env_picker_combo = QComboBox(self.debug_toolbar_frame)
        self.env_picker_combo.setObjectName("NotebookEnvPickerCombo")
        self._populate_env_picker_combo()
        self.env_picker_combo.currentIndexChanged.connect(self._on_env_picker_changed)
        dbg_lay.addWidget(self.env_picker_combo)

        self.btn_refresh_envs = QPushButton("Scan Envs")
        self.btn_refresh_envs.setObjectName("NotebookScanEnvsBtn")
        self.btn_refresh_envs.clicked.connect(lambda _c=False: self.refresh_local_environments())
        dbg_lay.addWidget(self.btn_refresh_envs)

        outer.addWidget(self.debug_toolbar_frame)

        # 1c. Declarative Reactive Widgets Bar (auto-populated by mw_slider/mw_dropdown/mw_checkbox)
        self.widget_bar_frame = QFrame(self)
        self.widget_bar_frame.setObjectName("NotebookReactiveWidgetBar")
        self.widget_bar_layout = QHBoxLayout(self.widget_bar_frame)
        self.widget_bar_layout.setContentsMargins(6, 4, 6, 4)
        self.widget_bar_layout.setSpacing(8)
        self.lbl_widgets_title = QLabel("Reactive Widgets:")
        self.lbl_widgets_title.setObjectName("NotebookWidgetsTitle")
        self.widget_bar_layout.addWidget(self.lbl_widgets_title)
        self.widget_bar_layout.addStretch(1)
        self.widget_bar_frame.hide()
        outer.addWidget(self.widget_bar_frame)

        # 2. Horizontal Splitter: Left/Center Cell Workbench | Right RStudio Variable Explorer
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setObjectName("NotebookMainSplitter")

        # Left/Center scrollable cell workbench
        self.cells_scroll = QScrollArea(self.splitter)
        self.cells_scroll.setObjectName("NotebookCellsScroll")
        if QT_AVAILABLE:
            self.cells_scroll.setWidgetResizable(True)
        self.cells_container = QWidget(self.cells_scroll)
        self.cells_container.setObjectName("NotebookCellsContainer")
        self.cells_layout = QVBoxLayout(self.cells_container)
        self.cells_layout.setContentsMargins(4, 4, 4, 4)
        self.cells_layout.setSpacing(8)

        self.lbl_empty_hint = QLabel(
            "Notebook Studio Ready — click + Python, + R, + SQL, or + Markdown to add a cell, or Open .ipynb."
        )
        self.lbl_empty_hint.setObjectName("NotebookEmptyHint")
        self.cells_layout.addWidget(self.lbl_empty_hint)
        self.cells_layout.addStretch(1)
        self.cells_scroll.setWidget(self.cells_container)
        self.splitter.addWidget(self.cells_scroll)

        # Right pane: RStudio-style Variable / Environment Explorer
        self.env_panel = QFrame(self.splitter)
        self.env_panel.setObjectName("NotebookEnvPanel")
        env_lay = QVBoxLayout(self.env_panel)
        env_lay.setContentsMargins(8, 8, 8, 8)
        env_lay.setSpacing(6)

        env_hdr = QHBoxLayout()
        env_hdr.setContentsMargins(0, 0, 0, 0)
        env_hdr.setSpacing(6)
        self.lbl_env_title = QLabel("Environment / Variables")
        self.lbl_env_title.setObjectName("NotebookEnvTitle")
        env_hdr.addWidget(self.lbl_env_title)
        env_hdr.addStretch(1)
        self.btn_clear_env = QPushButton("Clear / Restart")
        self.btn_clear_env.setObjectName("NotebookClearEnvBtn")
        self.btn_clear_env.clicked.connect(lambda _c=False: self.restart_kernel())
        env_hdr.addWidget(self.btn_clear_env)
        env_lay.addLayout(env_hdr)

        self.lbl_env_count = QLabel("0 variables (kernel idle)")
        self.lbl_env_count.setObjectName("NotebookEnvCount")
        env_lay.addWidget(self.lbl_env_count)

        self.env_table = QTableWidget(0, 4, self.env_panel)
        self.env_table.setObjectName("NotebookEnvTable")
        self.env_table.setHorizontalHeaderLabels(["Name", "Type", "Size", "Preview"])
        if QT_AVAILABLE:
            hdr_view = self.env_table.horizontalHeader()
            hdr_view.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            hdr_view.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
            hdr_view.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
            hdr_view.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
            self.env_table.verticalHeader().setVisible(False)
        env_lay.addWidget(self.env_table)

        # Debugger Locals Inspector inside right dock below Environment table
        self.lbl_locals_title = QLabel("Locals Inspector (Debugger)")
        self.lbl_locals_title.setObjectName("NotebookLocalsTitle")
        env_lay.addWidget(self.lbl_locals_title)

        self.lbl_debug_status = QLabel("Debugger idle (0 breakpoints)")
        self.lbl_debug_status.setObjectName("NotebookDebugStatus")
        env_lay.addWidget(self.lbl_debug_status)

        self.locals_inspector_table = QTableWidget(0, 2, self.env_panel)
        self.locals_inspector_table.setObjectName("NotebookLocalsInspectorTable")
        self.locals_inspector_table.setHorizontalHeaderLabels(["Variable", "Value"])
        if QT_AVAILABLE:
            loc_hdr = self.locals_inspector_table.horizontalHeader()
            loc_hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            loc_hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            self.locals_inspector_table.verticalHeader().setVisible(False)
        env_lay.addWidget(self.locals_inspector_table)

        self.splitter.addWidget(self.env_panel)
        self.splitter.setSizes([720, 320])
        outer.addWidget(self.splitter)

        # 3. Footer status strip
        self.lbl_status = QLabel("Kernel idle (lazy startup — zero background subprocesses)")
        self.lbl_status.setObjectName("NotebookStatusLabel")
        outer.addWidget(self.lbl_status)

    def _emit_status(self, message: str) -> None:
        self.lbl_status.setText(str(message))
        self.status_message.emit(str(message))

    def _sync_all_editors_to_document(self) -> None:
        for card in self._cell_cards:
            card.sync_source_to_cell()

    def _rebuild_cell_cards(self) -> None:
        for old_card in self._cell_cards:
            self.cells_layout.removeWidget(old_card)
            old_card.setParent(None)
            old_card.deleteLater()
        self._cell_cards.clear()

        for idx, cell in enumerate(self.document.cells):
            card = _NotebookCellCard(
                cell=cell,
                index=idx,
                owner=self,
                tokens=self._tokens,
                parent=self.cells_container,
            )
            # Insert before trailing stretch item
            self.cells_layout.insertWidget(idx + 1, card)
            self._cell_cards.append(card)

        self.lbl_empty_hint.setVisible(len(self._cell_cards) == 0)
        if self._cell_cards:
            target = min(max(self._selected_index, 0), len(self._cell_cards) - 1)
            self.select_cell(target)
        else:
            self._selected_index = -1

    def select_cell(self, index: int) -> None:
        """Highlight the active cell card by 0-based index."""
        if not self._cell_cards:
            self._selected_index = -1
            return
        clamped = min(max(int(index), 0), len(self._cell_cards) - 1)
        self._selected_index = clamped
        for idx, card in enumerate(self._cell_cards):
            card.set_selected(idx == clamped)

    def add_cell(
        self,
        cell_type: str = "code",
        language: str = "python",
        source: str = "",
    ) -> int:
        """Append a new cell to the notebook and return its 0-based index."""
        self._sync_all_editors_to_document()
        cell = NotebookCell(
            cell_type=str(cell_type or "code"),
            language=str(language or "python"),
            source=str(source or ""),
        )
        self.document.cells.append(cell)
        new_idx = len(self.document.cells) - 1
        card = _NotebookCellCard(
            cell=cell,
            index=new_idx,
            owner=self,
            tokens=self._tokens,
            parent=self.cells_container,
        )
        self.cells_layout.insertWidget(new_idx + 1, card)
        self._cell_cards.append(card)
        self.lbl_empty_hint.hide()
        self.select_cell(new_idx)
        self._emit_status(f"Added {cell.cell_type} ({cell.language}) cell #{new_idx + 1}")
        return new_idx

    def move_cell_up(self, index: int) -> int:
        """Move cell at ``index`` one position upward and return its new index."""
        if index <= 0 or index >= len(self.document.cells):
            return index
        self._sync_all_editors_to_document()
        cells = self.document.cells
        cells[index - 1], cells[index] = cells[index], cells[index - 1]
        self._selected_index = index - 1
        self._rebuild_cell_cards()
        self._emit_status(f"Moved cell to position #{index}")
        return index - 1

    def move_cell_down(self, index: int) -> int:
        """Move cell at ``index`` one position downward and return its new index."""
        if index < 0 or index >= len(self.document.cells) - 1:
            return index
        self._sync_all_editors_to_document()
        cells = self.document.cells
        cells[index], cells[index + 1] = cells[index + 1], cells[index]
        self._selected_index = index + 1
        self._rebuild_cell_cards()
        self._emit_status(f"Moved cell to position #{index + 2}")
        return index + 1

    def delete_cell(self, index: int) -> int:
        """Delete cell at ``index`` and return the remaining cell count."""
        if index < 0 or index >= len(self.document.cells):
            return len(self.document.cells)
        self._sync_all_editors_to_document()
        self.document.cells.pop(index)
        self._selected_index = min(index, len(self.document.cells) - 1)
        self._rebuild_cell_cards()
        self._emit_status(f"Deleted cell #{index + 1} ({len(self.document.cells)} remaining)")
        return len(self.document.cells)

    def _refresh_environment_table(self) -> None:
        combined = self.get_environment_variables()
        self.env_table.clearContents()
        self.env_table.setRowCount(len(combined))
        for row_idx, var in enumerate(combined):
            cols = (
                str(var.get("name", "")),
                str(var.get("type", "")),
                str(var.get("size", "")),
                str(var.get("preview", "")),
            )
            for col_idx, val in enumerate(cols):
                item = QTableWidgetItem(val)
                if QT_AVAILABLE:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.env_table.setItem(row_idx, col_idx, item)

        py_state = "Python active" if self._py_kernel.is_alive() else "Python idle"
        r_state = "R ready" if self._r_kernel.is_available() else "R unavailable"
        self.lbl_env_count.setText(f"{len(combined)} variable(s) | {py_state} | {r_state}")

    def get_environment_variables(self) -> List[Dict[str, str]]:
        """Return combined active environment variables across Python and R kernels."""
        merged: List[Dict[str, str]] = []
        for v in self._py_variables:
            merged.append(
                {
                    "name": str(v.get("name", "")),
                    "type": str(v.get("type", "")),
                    "size": str(v.get("size", "")),
                    "preview": str(v.get("preview", "")),
                }
            )
        py_names = {v["name"] for v in merged}
        for v in self._r_variables:
            name = str(v.get("name", ""))
            display_name = name if name not in py_names else f"{name} (R)"
            merged.append(
                {
                    "name": display_name,
                    "type": f"R:{v.get('type', '')}",
                    "size": str(v.get("size", "")),
                    "preview": str(v.get("preview", "")),
                }
            )
        return merged

    def _run_selected_cell(self) -> Optional[Dict[str, Any]]:
        if not self.document.cells:
            self._emit_status("No cells to execute.")
            return None
        idx = self._selected_index if 0 <= self._selected_index < len(self.document.cells) else 0
        return self.run_cell(idx)

    def run_cell(self, index: int, timeout_sec: float = 30.0) -> Dict[str, Any]:
        """Execute cell at 0-based ``index``, update inline outputs & variable explorer."""
        if index < 0 or index >= len(self.document.cells):
            raise IndexError(f"Notebook cell index {index} out of range (0..{len(self.document.cells) - 1})")

        self.select_cell(index)
        card = self._cell_cards[index]
        source = card.sync_source_to_cell()
        cell = self.document.cells[index]
        t0 = time.monotonic()

        if cell.cell_type == "markdown":
            rendered_html = _render_simple_markdown_html(source, self._tokens)
            out = {
                "output_type": "display_data",
                "data": {"text/html": rendered_html, "text/plain": source},
                "metadata": {},
            }
            cell.outputs = [out]
            cell.execution_count = None
            card.refresh_outputs()
            elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
            self._emit_status(f"Rendered Markdown cell #{index + 1} ({elapsed_ms:.1f} ms)")
            return {
                "ok": True,
                "execution_count": None,
                "outputs": list(cell.outputs),
                "variables": self.get_environment_variables(),
                "error": None,
                "elapsed_ms": elapsed_ms,
            }

        if cell.cell_type == "raw":
            out = {"output_type": "stream", "name": "stdout", "text": source}
            cell.outputs = [out] if source else []
            cell.execution_count = None
            card.refresh_outputs()
            elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
            self._emit_status(f"Displayed Raw cell #{index + 1}")
            return {
                "ok": True,
                "execution_count": None,
                "outputs": list(cell.outputs),
                "variables": self.get_environment_variables(),
                "error": None,
                "elapsed_ms": elapsed_ms,
            }

        # Executable code cell: Python / SQL / R
        if cell.language == "r":
            res = self._r_kernel.execute(source, timeout_sec=timeout_sec)
            self._r_variables = list(res.get("variables") or [])
        elif cell.language == "sql":
            code_to_run = source
            if not source.lstrip().lower().startswith("%%sql"):
                code_to_run = "%%sql\n" + source
            res = self._py_kernel.execute_cell(cell.cell_id, code_to_run, timeout_sec=timeout_sec)
            self._py_variables = list(res.get("variables") or [])
        else:
            res = self._py_kernel.execute_cell(cell.cell_id, source, timeout_sec=timeout_sec)
            self._py_variables = list(res.get("variables") or [])
            if isinstance(res.get("widgets"), dict):
                self._sync_reactive_widget_bar(res["widgets"])

        cell.execution_count = res.get("execution_count")
        cell.outputs = list(res.get("outputs") or [])
        card.refresh_outputs()
        self._refresh_environment_table()

        status_word = "OK" if res.get("ok") else "ERROR"
        self._emit_status(
            f"Cell [{cell.execution_count}] ({cell.language.upper()}) {status_word} "
            f"in {res.get('elapsed_ms', 0.0):.1f} ms — {len(self.get_environment_variables())} variable(s)"
        )
        return res

    # ------------------------------------------------------------------
    # Wave K: Step-Through Debugger, Reactive Widgets & Local Env Picker
    # ------------------------------------------------------------------

    def _active_cell_for_debug(self, cell_index: Optional[int] = None) -> Optional[NotebookCell]:
        if not self.document.cells:
            return None
        idx = (
            int(cell_index)
            if cell_index is not None
            else (self._selected_index if 0 <= self._selected_index < len(self.document.cells) else 0)
        )
        if 0 <= idx < len(self.document.cells):
            return self.document.cells[idx]
        return None

    def toggle_breakpoint(self, lineno: int, cell_index: Optional[int] = None) -> bool:
        """Toggle a 1-based line breakpoint on the selected/specified cell."""
        ln = max(1, int(lineno))
        cell = self._active_cell_for_debug(cell_index)
        key = cell.cell_id if cell is not None else "__global__"
        bps = self._cell_breakpoints.setdefault(key, set())
        if ln in bps:
            bps.remove(ln)
            active = False
        else:
            bps.add(ln)
            active = True
        self.lbl_debug_status.setText(
            f"Breakpoints ({len(bps)}): {', '.join(str(x) for x in sorted(bps)) or 'none'}"
        )
        self._emit_status(f"{'Set' if active else 'Cleared'} breakpoint at line {ln}")
        return active

    def get_breakpoints(self, cell_index: Optional[int] = None) -> List[int]:
        """Return sorted active 1-based breakpoints for the selected/specified cell."""
        cell = self._active_cell_for_debug(cell_index)
        key = cell.cell_id if cell is not None else "__global__"
        return sorted(self._cell_breakpoints.get(key, set()))

    def _refresh_locals_inspector(self, frame: Optional[Dict[str, Any]]) -> None:
        self.locals_inspector_table.clearContents()
        if not frame:
            self.locals_inspector_table.setRowCount(0)
            return
        snap = frame.get("locals_snapshot") or {}
        items = sorted(snap.items())
        self.locals_inspector_table.setRowCount(len(items))
        for r_idx, (k, v) in enumerate(items):
            for c_idx, txt in enumerate((str(k), str(v))):
                it = QTableWidgetItem(txt)
                if QT_AVAILABLE:
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.locals_inspector_table.setItem(r_idx, c_idx, it)
        self.lbl_debug_status.setText(
            f"Step {frame.get('step_index', 0) + 1} | Line {frame.get('lineno', '?')} ({frame.get('event', 'line')})"
        )

    def debug_cell(self, index: Optional[int] = None, timeout_sec: float = 5.0) -> Dict[str, Any]:
        """Run the active Python cell under `NotebookDebugger` and populate Locals Inspector."""
        if not self.document.cells:
            res = {"ok": False, "steps": [], "error": "No cells to debug.", "step_count": 0}
            self._last_debug_result = res
            return res
        idx = (
            int(index)
            if index is not None
            else (self._selected_index if 0 <= self._selected_index < len(self.document.cells) else 0)
        )
        self.select_cell(idx)
        source = self._cell_cards[idx].sync_source_to_cell()
        cell = self.document.cells[idx]

        self._debugger.clear_breakpoints()
        for bp in self.get_breakpoints(idx):
            self._debugger.set_breakpoint(bp)

        res = self._debugger.run_debug(source, namespace={}, timeout_sec=timeout_sec)
        self._last_debug_result = res
        cur = self._debugger.current_frame()
        self._refresh_locals_inspector(cur)
        self._emit_status(
            f"Debug cell #{idx + 1}: {res.get('step_count', 0)} step(s), "
            f"{len(res.get('breakpoints_hit', []))} breakpoint hit(s)"
        )
        return res

    def debug_step_over(self) -> Optional[Dict[str, Any]]:
        """Step to the next captured debugger frame and refresh Locals Inspector."""
        frame = self._debugger.step_over()
        if frame is not None:
            self._refresh_locals_inspector(frame)
            self._emit_status(f"Debugger stepped to line {frame.get('lineno')}")
        else:
            self._emit_status("Debugger reached end of trace.")
        return frame

    def debug_continue(self) -> Optional[Dict[str, Any]]:
        """Continue to the next captured breakpoint frame and refresh Locals Inspector."""
        frame = self._debugger.continue_to_breakpoint()
        if frame is not None:
            self._refresh_locals_inspector(frame)
            self._emit_status(f"Debugger continued to line {frame.get('lineno')} ({frame.get('event')})")
        else:
            self._emit_status("Debugger reached end of trace.")
        return frame

    def _sync_reactive_widget_bar(self, widgets_map: Dict[str, Dict[str, Any]]) -> None:
        self._reactive_widgets = {k: dict(v) for k, v in widgets_map.items()}
        self._updating_widget_bar = True
        try:
            for ctrl in list(self._widget_controls.values()):
                try:
                    self.widget_bar_layout.removeWidget(ctrl)
                    ctrl.setParent(None)
                    ctrl.deleteLater()
                except Exception as exc:
                    log_suppressed(_logger, "Failed clearing previous reactive widget control", exc)
            self._widget_controls.clear()

            if not self._reactive_widgets:
                self.widget_bar_frame.hide()
                return

            for wname in sorted(self._reactive_widgets.keys()):
                spec = self._reactive_widgets[wname]
                kind = str(spec.get("kind", ""))
                lbl = QLabel(f"{wname}:")
                self._widget_controls[f"__lbl_{wname}"] = lbl
                self.widget_bar_layout.addWidget(lbl)

                if kind == "checkbox":
                    chk = QCheckBox(wname, self.widget_bar_frame)
                    chk.setChecked(bool(spec.get("value", False)))
                    chk.toggled.connect(lambda val, n=wname: self._on_widget_control_changed(n, bool(val)))
                    self._widget_controls[wname] = chk
                    self.widget_bar_layout.addWidget(chk)
                elif kind == "dropdown":
                    cb = QComboBox(self.widget_bar_frame)
                    for opt in spec.get("options") or []:
                        cb.addItem(str(opt), opt)
                    cur_i = cb.findData(spec.get("value"))
                    if cur_i >= 0:
                        cb.setCurrentIndex(cur_i)
                    cb.currentIndexChanged.connect(
                        lambda _idx, c=cb, n=wname: self._on_widget_control_changed(n, c.currentData())
                    )
                    self._widget_controls[wname] = cb
                    self.widget_bar_layout.addWidget(cb)
                elif kind == "slider":
                    is_int = isinstance(spec.get("min_val"), int) and isinstance(spec.get("max_val"), int) and isinstance(spec.get("step"), int)
                    spin = QSpinBox(self.widget_bar_frame) if is_int else QDoubleSpinBox(self.widget_bar_frame)
                    spin.setRange(spec.get("min_val", 0), spec.get("max_val", 100))
                    if hasattr(spin, "setSingleStep"):
                        spin.setSingleStep(spec.get("step", 1))
                    spin.setValue(spec.get("value", spec.get("min_val", 0)))
                    spin.valueChanged.connect(lambda val, n=wname: self._on_widget_control_changed(n, val))
                    self._widget_controls[wname] = spin
                    self.widget_bar_layout.addWidget(spin)

            self.widget_bar_frame.show()
        finally:
            self._updating_widget_bar = False

    def _on_widget_control_changed(self, name: str, value: Any) -> None:
        if self._updating_widget_bar:
            return
        self.set_widget_value(name, value)

    def set_widget_value(self, name: str, value: Any, timeout_sec: float = 30.0) -> List[Dict[str, Any]]:
        """Update a reactive widget and re-execute all dependent cells cleanly."""
        self._sync_all_editors_to_document()
        cell_sources = {c.cell_id: c.source for c in self.document.cells if c.cell_type == "code"}
        rerun_entries = self._py_kernel.update_widget_and_rerun(
            name,
            value,
            cell_sources=cell_sources,
            timeout_sec=timeout_sec,
        )
        id_to_idx = {c.cell_id: i for i, c in enumerate(self.document.cells)}
        for entry in rerun_entries:
            cid = entry["cell_id"]
            res = entry["result"]
            idx = id_to_idx.get(cid)
            if idx is not None and idx < len(self._cell_cards):
                cell = self.document.cells[idx]
                cell.execution_count = res.get("execution_count")
                cell.outputs = list(res.get("outputs") or [])
                self._cell_cards[idx].refresh_outputs()
            self._py_variables = list(res.get("variables") or self._py_variables)
        self._refresh_environment_table()
        self._sync_reactive_widget_bar(self._py_kernel.get_widgets())
        self._emit_status(f"Widget '{name}'={value!r} -> re-executed {len(rerun_entries)} dependent cell(s)")
        return rerun_entries

    def _populate_env_picker_combo(self) -> None:
        self._updating_env_combo = True
        try:
            self.env_picker_combo.clear()
            for env in self._local_envs:
                label = f"{env['name']} ({env['kind']} {env['version']})"
                self.env_picker_combo.addItem(label, env["executable"])
        finally:
            self._updating_env_combo = False

    def refresh_local_environments(self, search_roots: Optional[Sequence[str]] = None) -> List[Dict[str, str]]:
        """Scan local Python/venv/uv/conda/Rscript environments and populate the picker."""
        self._local_envs = discover_local_environments(search_roots=search_roots)
        self._populate_env_picker_combo()
        self._emit_status(f"Discovered {len(self._local_envs)} local runtime environment(s)")
        return list(self._local_envs)

    def select_environment(self, executable: str) -> bool:
        """Select a local Python or R runtime executable for notebook cells."""
        target = os.path.abspath(str(executable or "").strip())
        if not target or not os.path.isfile(target):
            return False
        matched = next((e for e in self._local_envs if os.path.abspath(e["executable"]) == target), None)
        kind = matched["kind"] if matched else ("r" if os.path.basename(target).lower().startswith("rscript") else "python")
        if kind == "r":
            self._r_kernel.stop()
            self._r_kernel = PersistentRKernel(rscript_path=target)
        else:
            self._py_kernel.set_python_executable(target)
        idx = self.env_picker_combo.findData(target)
        if idx >= 0:
            self._updating_env_combo = True
            try:
                self.env_picker_combo.setCurrentIndex(idx)
            finally:
                self._updating_env_combo = False
        self._emit_status(f"Selected {kind} runtime: {os.path.basename(target)}")
        return True

    def _on_env_picker_changed(self, *_args: Any) -> None:
        if self._updating_env_combo:
            return
        exe = self.env_picker_combo.currentData()
        if isinstance(exe, str) and exe:
            self.select_environment(exe)

    def run_all_cells(self, timeout_sec: float = 30.0) -> List[Dict[str, Any]]:
        """Execute every cell in document order and return all execution result dicts."""
        results: List[Dict[str, Any]] = []
        for idx in range(len(self.document.cells)):
            results.append(self.run_cell(idx, timeout_sec=timeout_sec))
        ok_count = sum(1 for r in results if r.get("ok"))
        self._emit_status(f"Run All complete: {ok_count}/{len(results)} cells succeeded")
        return results

    def restart_kernel(self) -> None:
        """Restart active Python and R kernels cleanly and clear the Environment Explorer."""
        if self._py_kernel.is_alive():
            self._py_kernel.restart()
        else:
            self._py_kernel.stop()
        self._r_kernel.restart()
        self._py_variables = []
        self._r_variables = []
        self._sync_reactive_widget_bar({})
        self._refresh_environment_table()
        self._emit_status("Notebook kernels restarted — environment cleared")

    def shutdown_kernels(self) -> None:
        """Stop all kernel subprocesses and clean up temporary session directories."""
        try:
            self._py_kernel.stop()
        except Exception as exc:
            log_suppressed(_logger, "Failed stopping Python kernel", exc)
        try:
            self._r_kernel.stop()
        except Exception as exc:
            log_suppressed(_logger, "Failed stopping R kernel", exc)
        self._py_variables = []
        self._r_variables = []

    def shutdown(self) -> None:
        """Alias for ``shutdown_kernels()`` used by shared widget lifecycle cleanup helpers."""
        self.shutdown_kernels()

    def closeEvent(self, event: Any) -> None:
        """Guarantee zero leaked child processes when the widget or main window closes."""
        self.shutdown_kernels()
        super().closeEvent(event)

    def load_ipynb(self, path: str) -> int:
        """Load a Jupyter ``.ipynb`` file into the workbench and return the cell count."""
        doc = NotebookDocument.load_ipynb(path)
        self.document = doc
        self._current_path = os.path.abspath(str(path))
        self._selected_index = 0 if doc.cells else -1
        self._rebuild_cell_cards()
        self._emit_status(f"Loaded {len(doc.cells)} cell(s) from {os.path.basename(self._current_path)}")
        return len(doc.cells)

    def save_ipynb(self, path: str) -> str:
        """Sync editor edits and save the current notebook as nbformat 4.5 ``.ipynb``."""
        self._sync_all_editors_to_document()
        saved = self.document.save_ipynb(path)
        self._current_path = saved
        self._emit_status(f"Saved {len(self.document.cells)} cell(s) to {os.path.basename(saved)}")
        return saved

    def load_from_markdown(self, md_text: str) -> int:
        """Parse Markdown/Quarto text into interactive notebook cells and return cell count."""
        doc = NotebookDocument.from_markdown(md_text)
        self.document = doc
        self._selected_index = 0 if doc.cells else -1
        self._rebuild_cell_cards()
        self._emit_status(f"Loaded {len(doc.cells)} cell(s) from Markdown")
        return len(doc.cells)

    def to_markdown(self, include_outputs: bool = False) -> str:
        """Export the current notebook cells to clean Markdown/Quarto text."""
        self._sync_all_editors_to_document()
        return self.document.to_markdown(include_outputs=include_outputs)

    def export_to_manuscript(self) -> str:
        """Export Markdown + captured cell outputs and emit ``insert_into_document``."""
        md = self.to_markdown(include_outputs=True)
        self.insert_into_document.emit(md)
        self._emit_status(f"Exported {len(self.document.cells)} notebook cell(s) to manuscript")
        return md

    def _prompt_open_ipynb(self) -> None:
        path, _flt = QFileDialog.getOpenFileName(
            self,
            "Open Jupyter Notebook (.ipynb)",
            self._current_path or "",
            "Jupyter Notebooks (*.ipynb);;All Files (*)",
        )
        if not path:
            return
        try:
            self.load_ipynb(path)
        except Exception as exc:
            log_suppressed(_logger, f"Failed opening notebook {path}", exc)
            QMessageBox.warning(self, "Open Notebook Error", str(exc))

    def _prompt_save_ipynb(self) -> None:
        path, _flt = QFileDialog.getSaveFileName(
            self,
            "Save Jupyter Notebook (.ipynb)",
            self._current_path or "notebook.ipynb",
            "Jupyter Notebooks (*.ipynb);;All Files (*)",
        )
        if not path:
            return
        if not path.lower().endswith(".ipynb"):
            path = path + ".ipynb"
        try:
            self.save_ipynb(path)
        except Exception as exc:
            log_suppressed(_logger, f"Failed saving notebook {path}", exc)
            QMessageBox.warning(self, "Save Notebook Error", str(exc))

    def apply_theme(
        self,
        theme_name: str = "light",
        dark: Optional[bool] = None,
        mode: Optional[str] = None,
    ) -> None:
        """Apply Light, Dark, or Book Sepia editorial styling across the Notebook Studio UI."""
        raw_mode = mode if mode is not None else theme_name
        is_dark = bool(dark) if dark is not None else (str(raw_mode or "").strip().lower() == "dark")
        resolved = normalize_theme_mode(mode=raw_mode, dark=is_dark)
        self._theme_mode = resolved
        tokens = get_theme_tokens(dark=(resolved == "dark"), mode=resolved)
        self._tokens = tokens

        self.setStyleSheet(
            f"QWidget#NotebookStudioTab {{ background-color: {tokens['bg']}; color: {tokens['text']}; }}"
        )
        self.toolbar_frame.setStyleSheet(
            f"QFrame#NotebookToolbar {{ background-color: {tokens['surface']}; "
            f"border: 1px solid {tokens['border']}; border-radius: 6px; }}"
            f"QPushButton {{ background-color: {tokens['surface_alt']}; color: {tokens['text']}; "
            f"border: 1px solid {tokens['border']}; border-radius: 4px; padding: 4px 10px; font-size: 12px; }}"
            f"QPushButton:hover {{ background-color: {tokens['hover_bg']}; border-color: {tokens['accent']}; }}"
        )
        self.debug_toolbar_frame.setStyleSheet(
            f"QFrame#NotebookDebugToolbar {{ background-color: {tokens['surface']}; "
            f"border: 1px solid {tokens['border']}; border-radius: 6px; }}"
            f"QPushButton {{ background-color: {tokens['surface_alt']}; color: {tokens['text']}; "
            f"border: 1px solid {tokens['border']}; border-radius: 4px; padding: 3px 8px; font-size: 11.5px; }}"
            f"QComboBox, QSpinBox {{ background-color: {tokens['input_bg']}; color: {tokens['text']}; "
            f"border: 1px solid {tokens['border']}; border-radius: 4px; padding: 2px 6px; }}"
        )
        self.widget_bar_frame.setStyleSheet(
            f"QFrame#NotebookReactiveWidgetBar {{ background-color: {tokens['surface']}; "
            f"border: 1px solid {tokens['border']}; border-radius: 6px; }}"
        )
        self.locals_inspector_table.setStyleSheet(
            f"QTableWidget {{ background-color: {tokens['input_bg']}; color: {tokens['text']}; "
            f"gridline-color: {tokens['divider']}; border: 1px solid {tokens['border']}; font-size: 11.5px; }}"
        )
        self.lbl_locals_title.setStyleSheet(
            f"color: {tokens['text']}; font-weight: 700; font-size: 12px; margin-top: 6px;"
        )
        self.lbl_debug_status.setStyleSheet(
            f"color: {tokens['text_muted']}; font-size: 11px;"
        )
        self.btn_run_cell.setStyleSheet(
            f"QPushButton {{ background-color: {tokens['accent']}; color: #ffffff; "
            f"border: 1px solid {tokens['accent']}; border-radius: 4px; padding: 4px 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {tokens['accent_hover']}; }}"
        )
        self.cells_scroll.setStyleSheet(
            f"QScrollArea#NotebookCellsScroll {{ background-color: {tokens['editor_bg']}; "
            f"border: 1px solid {tokens['border']}; border-radius: 6px; }}"
        )
        self.cells_container.setStyleSheet(
            f"QWidget#NotebookCellsContainer {{ background-color: {tokens['editor_bg']}; }}"
        )
        self.lbl_empty_hint.setStyleSheet(
            f"color: {tokens['text_muted']}; font-size: 12.5px; padding: 18px;"
        )
        self.env_panel.setStyleSheet(
            f"QFrame#NotebookEnvPanel {{ background-color: {tokens['surface']}; "
            f"border: 1px solid {tokens['border']}; border-radius: 6px; }}"
        )
        self.lbl_env_title.setStyleSheet(
            f"color: {tokens['text']}; font-weight: 700; font-size: 12.5px;"
        )
        self.lbl_env_count.setStyleSheet(
            f"color: {tokens['text_muted']}; font-size: 11px;"
        )
        self.btn_clear_env.setStyleSheet(
            f"QPushButton {{ background-color: {tokens['surface_alt']}; color: {tokens['text']}; "
            f"border: 1px solid {tokens['border']}; border-radius: 4px; padding: 2px 8px; font-size: 11px; }}"
            f"QPushButton:hover {{ background-color: {tokens['hover_bg']}; }}"
        )
        self.env_table.setStyleSheet(
            f"QTableWidget {{ background-color: {tokens['input_bg']}; color: {tokens['text']}; "
            f"gridline-color: {tokens['divider']}; border: 1px solid {tokens['border']}; "
            f"selection-background-color: {tokens['selection_bg']}; "
            f"selection-color: {tokens['selection_text']}; font-size: 11.5px; }}"
            f"QHeaderView::section {{ background-color: {tokens['surface_alt']}; color: {tokens['text']}; "
            f"border: 1px solid {tokens['border']}; padding: 4px; font-weight: 600; }}"
        )
        self.lbl_status.setStyleSheet(
            f"color: {tokens['text_muted']}; font-size: 11px; padding: 2px 4px;"
        )

        for card in self._cell_cards:
            card.apply_theme(tokens)


__all__ = ["NotebookStudioTab"]
