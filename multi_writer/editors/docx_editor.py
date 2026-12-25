"""
Multi-Writer — CodexPage & BlueprintShelf: Rich `.docx` Editor & Mail Merge
==============================================================================
Module:       multi_writer.editors.docx_editor
Layer:        Editors — CodexPage / BlueprintShelf (`.docx`/`.odt` Compatibility)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (os, re, html); optional LGPLv3 `PySide6` via
              `qt_compat`; `docx_export`, `entity_bible`

Purpose:
    Provides CodexPage's ribbon-equipped rich layout editor (`DocxEditorTab`),
    paginated preview (`WordPreviewRenderer`), bidirectional `.docx` WYSIWYG
    conversion, BlueprintShelf batch mail-merge dialog (`MailMergeDialog`), tracked
    changes, footnotes, tables, and local readability diagnostics.

Security & Rootless Invariants:
    - Uses LGPLv3 `PySide6`-first `qt_compat` with full headless stubs so
      document operations, footnotes (`max + 1`), and mail merge run cleanly
      without a display server or network access.

Key Exports:
    - `markdown_to_wysiwyg_html`, `wysiwyg_html_to_markdown`,
      `WordPreviewRenderer`, `MailMergeDialog`, `DocxEditorTab`
"""

import csv
import datetime
import os
import pathlib
import re
import html
import shutil
import tempfile
import zipfile
from html.parser import HTMLParser
from typing import Optional, Dict, Any, List, Tuple, Union

from ..core.recovery import _fsync_directory

from ..export.docx_export import (
    DocxEngine,
    accept_all_changes,
    extract_docx_comments,
    list_tracked_changes,
    reject_all_changes,
    render_mail_merge,
    resolve_change_at,
)
from ..export.odt_export import OdtExporter
from ..core.entity_bible import LocalSystemLanguageManager
from ..core.logging_utils import get_logger, log_suppressed
from ..core.template_library import FigureTemplateGallery, TableTemplateGallery
from ..core.typography_symbols import (
    FONT_SIZE_LABELS,
    FONT_SIZE_SCALE_PT,
    SIL_OFL_FONT_CATALOG,
    CodeBlockDialog,
    SymbolEntry,
    SymbolPickerDialog,
    format_font_size_label,
    format_symbol_for_editor,
    get_font_families,
    parse_custom_font_size,
)
from ..ui.theme import get_theme_tokens, normalize_theme_mode
from ..utils.syntax_highlighter import (
    CODE_BLOCK_FONT_SIZE_PT,
    format_markdown_code_block,
    format_markdown_inline_code,
)
from .libreoffice_bridge import LibreOfficeBridge
from .paginated_word_canvas import (
    MARGIN_PRESETS_MM,
    PaginatedWordCanvas,
    normalize_margins_mm,
    normalize_paper_size,
)

_logger = get_logger("editors.docx_editor")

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
    QHBoxLayout = QtWidgets.QHBoxLayout
    QPushButton = QtWidgets.QPushButton
    QLabel = QtWidgets.QLabel
    QTextEdit = QtWidgets.QTextEdit
    QTextBrowser = QtWidgets.QTextBrowser
    QStackedWidget = QtWidgets.QStackedWidget
    QSplitter = QtWidgets.QSplitter
    QComboBox = QtWidgets.QComboBox
    QFileDialog = QtWidgets.QFileDialog
    QMessageBox = QtWidgets.QMessageBox
    QToolBar = QtWidgets.QToolBar
    QFontComboBox = QtWidgets.QFontComboBox
    QSpinBox = QtWidgets.QSpinBox
    QMenu = QtWidgets.QMenu
    QTabWidget = QtWidgets.QTabWidget
    QDialog = QtWidgets.QDialog
    QGridLayout = QtWidgets.QGridLayout
    QGroupBox = QtWidgets.QGroupBox
    QLineEdit = QtWidgets.QLineEdit
    QCheckBox = QtWidgets.QCheckBox
    QListWidget = QtWidgets.QListWidget
    QListWidgetItem = QtWidgets.QListWidgetItem
    QScrollArea = QtWidgets.QScrollArea
    QFrame = QtWidgets.QFrame
    QSizePolicy = QtWidgets.QSizePolicy
    QColorDialog = QtWidgets.QColorDialog
    Qt = QtCore.Qt
    QTimer = QtCore.QTimer
    QFont = QtGui.QFont
    QTextCursor = QtGui.QTextCursor
    QColor = QtGui.QColor
    QTextCharFormat = QtGui.QTextCharFormat
else:

    class QTextCursor:
        class MoveOperation:
            Left = 1
            StartOfBlock = 11

        class MoveMode:
            MoveAnchor = 0
            KeepAnchor = 1

    class QFont:
        class Weight:
            Normal = 400
            Bold = 700

        def __init__(self, family="Calibri", size=11, *a, **k):
            self._family = family
            self._size = int(size)

        def setPointSize(self, pt):
            self._size = float(pt)

        def setPointSizeF(self, pt):
            self._size = float(pt)

        def pointSize(self):
            return int(round(self._size))

        def pointSizeF(self):
            return float(self._size)

        def family(self):
            return self._family

    class QColor:
        def __init__(self, color="#000000", *a):
            self._color = str(color)

        def name(self):
            return self._color

        def isValid(self):
            return bool(self._color)

    class QColorDialog:
        @staticmethod
        def getColor(initial=None, parent=None, title=""):
            return initial if isinstance(initial, QColor) else QColor("")

    class QTextCharFormat:
        def __init__(self):
            self._weight = QFont.Weight.Normal
            self._italic = False
            self._underline = False
            self._strike = False
            self._point_size = 11.0
            self._bg = None
            self._fg = None

        def setFontWeight(self, w): self._weight = w
        def setFontItalic(self, v): self._italic = bool(v)
        def setFontUnderline(self, v): self._underline = bool(v)
        def setFontStrikeOut(self, v): self._strike = bool(v)
        def fontStrikeOut(self): return self._strike
        def setFontPointSize(self, pt): self._point_size = float(pt)
        def fontPointSize(self): return self._point_size
        def setFontFamily(self, fam): self._family = str(fam)
        def setFontFamilies(self, fams): self._family = str(fams[0]) if fams else "Consolas"
        def fontFamily(self): return getattr(self, "_family", "")
        def setForeground(self, c): self._fg = c
        def setBackground(self, c): self._bg = c

    class _DummyDocument:
        def setDocumentMargin(self, *a, **k):
            pass

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._signals = {}
            self._signals_blocked = False
            self._text = str(args[0]) if (args and isinstance(args[0], str)) else ""
            self._html = ""
            self._font = QFont("Calibri", 11)
            self._visible = True
            self._checked = False
            self._stylesheet = ""
            self._current_text = ""
            self._font_weight = QFont.Weight.Normal
            self._font_italic = False
            self._font_underline = False
            self._font_point_size = 11.0
            self._alignment = 1
            self._text_color = QColor("#1e293b")
            self._char_format = QTextCharFormat()

        def __getattr__(self, name):
            if name.endswith("Changed") or name in ("clicked", "timeout"):
                if name not in self._signals:
                    self._signals[name] = pyqtSignal()
                return self._signals[name]
            return lambda *a, **k: self

        def setContentsMargins(self, *a, **k): pass
        def setSpacing(self, *a, **k): pass
        def addWidget(self, *a, **k): pass
        def insertWidget(self, *a, **k): pass
        def addLayout(self, *a, **k): pass
        def addStretch(self, *a, **k): pass
        def addTab(self, *a, **k): pass
        def setStyleSheet(self, s): self._stylesheet = str(s)
        def styleSheet(self): return self._stylesheet
        def setObjectName(self, *a, **k): pass
        def setToolTip(self, *a, **k): pass
        def addItems(self, items):
            if items and not self._current_text:
                self._current_text = str(items[0])
        def addItem(self, text, *a, **k):
            if not self._current_text:
                self._current_text = str(text)
        def setCurrentText(self, t):
            self._current_text = str(t)
            if not self._signals_blocked and "currentTextChanged" in self._signals:
                self._signals["currentTextChanged"].emit(self._current_text)
        def currentText(self): return self._current_text
        def setSizes(self, *a, **k): pass
        def setPlainText(self, t):
            self._text = str(t)
            if not self._signals_blocked and "textChanged" in self._signals:
                self._signals["textChanged"].emit()
        def toPlainText(self): return self._text
        def append(self, t): self._text = (self._text + "\n" + str(t)) if self._text else str(t)
        def setHtml(self, h):
            self._html = str(h)
            if not self._signals_blocked and "textChanged" in self._signals:
                self._signals["textChanged"].emit()
        def toHtml(self): return self._html
        def setReadOnly(self, *a, **k): pass
        def setPlaceholderText(self, *a, **k): pass
        def setVisible(self, v): self._visible = bool(v)
        def isVisible(self): return self._visible
        def isChecked(self): return self._checked
        def setChecked(self, v): self._checked = bool(v)
        def setText(self, t):
            self._text = str(t)
            if not self._signals_blocked and "textChanged" in self._signals:
                self._signals["textChanged"].emit(self._text)
        def text(self): return self._text
        def click(self):
            if getattr(self, "_checkable", False):
                self._checked = not self._checked
            if "clicked" in self._signals:
                self._signals["clicked"].emit(self._checked)
        def setFont(self, f): self._font = f
        def font(self): return self._font
        def setFontWeight(self, w): self._font_weight = w
        def fontWeight(self): return self._font_weight
        def setFontItalic(self, v): self._font_italic = bool(v)
        def fontItalic(self): return self._font_italic
        def setFontUnderline(self, v): self._font_underline = bool(v)
        def fontUnderline(self): return self._font_underline
        def setFontPointSize(self, pt): self._font_point_size = float(pt)
        def fontPointSize(self): return self._font_point_size
        def setAlignment(self, a): self._alignment = a
        def alignment(self): return self._alignment
        def setTextColor(self, c): self._text_color = c
        def textColor(self): return self._text_color
        def setFontFamily(self, fam): self._font = QFont(fam, int(self._font_point_size))
        def mergeCurrentCharFormat(self, fmt): self._char_format = fmt
        def currentCharFormat(self): return self._char_format
        def setFocus(self): pass
        def blockSignals(self, b): self._signals_blocked = bool(b)
        def setWidget(self, *a, **k): pass
        def setWidgetResizable(self, *a, **k): pass
        def setFrameShape(self, *a, **k): pass
        def setVerticalScrollBarPolicy(self, *a, **k): pass
        def setHorizontalScrollBarPolicy(self, *a, **k): pass
        def setFixedHeight(self, *a, **k): pass
        def setMaximumHeight(self, *a, **k): pass
        def setMinimumHeight(self, *a, **k): pass
        def setMinimumWidth(self, *a, **k): pass
        def setMaximumWidth(self, *a, **k): pass
        def setSizePolicy(self, *a, **k): pass
        def undo(self): pass
        def redo(self): pass
        def cut(self): pass
        def copy(self): pass
        def paste(self): pass
        def selectAll(self): pass
        def document(self): return _DummyDocument()

        def verticalScrollBar(self):
            class _V:
                def value(self): return 0
                def setValue(self, *a): pass
            return _V()

        def textCursor(self):
            owner = self

            class _C:
                def hasSelection(self): return False
                def selectedText(self): return ""
                def insertText(self, t=""):
                    owner._text += str(t)
                    if not owner._signals_blocked and "textChanged" in owner._signals:
                        owner._signals["textChanged"].emit()
                def insertHtml(self, h=""):
                    frag = str(h)
                    if "</body>" in owner._html:
                        owner._html = owner._html.replace("</body>", f"{frag}</body>", 1)
                    else:
                        owner._html += frag
                    if not owner._signals_blocked and "textChanged" in owner._signals:
                        owner._signals["textChanged"].emit()
                def movePosition(self, *a, **k): pass
            return _C()

        def setTextCursor(self, *a): pass
        def setCheckable(self, v): self._checkable = bool(v)
        def isCheckable(self): return bool(getattr(self, "_checkable", False))
        def setEnabled(self, v): self._enabled = bool(v)
        def isEnabled(self): return bool(getattr(self, "_enabled", True))
        def setWindowTitle(self, t): self._window_title = str(t)
        def resize(self, *a): pass
        def accept(self): self._accepted = True
        def reject(self): self._accepted = False
        def exec(self): return 0

    class _DummyListWidgetItem:
        def __init__(self, text: str = ""):
            self._text = str(text)
            self._data: Dict[Any, Any] = {}

        def text(self) -> str:
            return self._text

        def setText(self, t: str):
            self._text = str(t)

        def setData(self, role: Any, val: Any):
            self._data[role] = val

        def data(self, role: Any) -> Any:
            return self._data.get(role)

    class _DummyListWidget(_DummyWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._items: List[_DummyListWidgetItem] = []
            self._row: int = -1

        def clear(self):
            self._items.clear()
            self._row = -1

        def addItem(self, item):
            if isinstance(item, str):
                item = _DummyListWidgetItem(item)
            self._items.append(item)
            if self._row == -1:
                self._row = 0

        def count(self) -> int:
            return len(self._items)

        def item(self, row: int):
            if 0 <= row < len(self._items):
                return self._items[row]
            return None

        def currentRow(self) -> int:
            return self._row

        def setCurrentRow(self, row: int):
            if -1 <= row < len(self._items):
                self._row = row

    class _DummyComboBox(_DummyWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._entries: List[Tuple[str, Any]] = []
            self._idx: int = -1
            self._editable: bool = False

        def setEditable(self, b: bool):
            self._editable = bool(b)

        def isEditable(self) -> bool:
            return self._editable

        def clear(self):
            self._entries.clear()
            self._idx = -1
            self._current_text = ""

        def addItems(self, items):
            for it in items:
                self.addItem(str(it), it)

        def addItem(self, text, userData=None):
            self._entries.append((str(text), userData))
            if self._idx == -1:
                self._idx = 0
                self._current_text = str(text)

        def count(self) -> int:
            return len(self._entries)

        def itemText(self, idx: int) -> str:
            if 0 <= idx < len(self._entries):
                return self._entries[idx][0]
            return ""

        def findText(self, text: str) -> int:
            t_s = str(text)
            for i, (lbl, _d) in enumerate(self._entries):
                if lbl == t_s:
                    return i
            return -1

        def currentIndex(self) -> int:
            return self._idx

        def setCurrentIndex(self, idx: int):
            if 0 <= idx < len(self._entries):
                self._idx = idx
                self._current_text = self._entries[idx][0]

        def setCurrentText(self, t):
            t_str = str(t)
            for i, (lbl, _d) in enumerate(self._entries):
                if lbl == t_str:
                    self._idx = i
                    break
            super().setCurrentText(t_str)

        def currentData(self):
            if 0 <= self._idx < len(self._entries):
                return self._entries[self._idx][1]
            return None

        def itemData(self, idx: int):
            if 0 <= idx < len(self._entries):
                return self._entries[idx][1]
            return None

        def findData(self, val) -> int:
            for i, (_lbl, d) in enumerate(self._entries):
                if d == val:
                    return i
            return -1

    class _DummyStackedWidget(_DummyWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._widgets: List[Any] = []
            self._cur_idx: int = -1

        def addWidget(self, w):
            self._widgets.append(w)
            if self._cur_idx == -1:
                self._cur_idx = 0
            return len(self._widgets) - 1

        def count(self) -> int:
            return len(self._widgets)

        def currentIndex(self) -> int:
            return self._cur_idx

        def currentWidget(self):
            if 0 <= self._cur_idx < len(self._widgets):
                return self._widgets[self._cur_idx]
            return None

        def setCurrentIndex(self, idx: int):
            if 0 <= idx < len(self._widgets):
                self._cur_idx = idx

        def setCurrentWidget(self, w):
            for i, item in enumerate(self._widgets):
                if item is w:
                    self._cur_idx = i
                    return

    QWidget = _DummyWidget
    QVBoxLayout = _DummyWidget
    QHBoxLayout = _DummyWidget
    QPushButton = _DummyWidget
    QLabel = _DummyWidget
    QTextEdit = _DummyWidget
    QTextBrowser = _DummyWidget
    QStackedWidget = _DummyStackedWidget
    QSplitter = _DummyWidget
    QComboBox = _DummyComboBox
    class QFileDialog(_DummyWidget):
        @staticmethod
        def getOpenFileName(*a, **k): return "", ""

        @staticmethod
        def getSaveFileName(*a, **k): return "", ""

        @staticmethod
        def getExistingDirectory(*a, **k): return ""

    class QMessageBox(_DummyWidget):
        @staticmethod
        def information(*a, **k): return None

        @staticmethod
        def warning(*a, **k): return None

        @staticmethod
        def critical(*a, **k): return None

        @staticmethod
        def question(*a, **k): return None
    QToolBar = _DummyWidget
    QFontComboBox = _DummyWidget
    QSpinBox = _DummyWidget
    QMenu = _DummyWidget
    QTabWidget = _DummyWidget
    QDialog = _DummyWidget
    QGridLayout = _DummyWidget
    QGroupBox = _DummyWidget
    QLineEdit = _DummyWidget
    QCheckBox = _DummyWidget
    QListWidget = _DummyListWidget
    QListWidgetItem = _DummyListWidgetItem
    QScrollArea = _DummyWidget

    class QFrame(_DummyWidget):
        class Shape:
            NoFrame = 0
            VLine = 5

    class QSizePolicy:
        class Policy:
            Fixed = 0
            Minimum = 1
            Preferred = 5
            Expanding = 7
            Ignored = 13

    class _DummyQt:
        class Orientation:
            Horizontal = 0
            Vertical = 1

        class AlignmentFlag:
            AlignLeft = 1
            AlignRight = 2
            AlignHCenter = 4
            AlignCenter = 4
            AlignJustify = 8

        class ScrollBarPolicy:
            ScrollBarAsNeeded = 0
            ScrollBarAlwaysOff = 1
            ScrollBarAlwaysOn = 2

    Qt = _DummyQt

    class QTimer:
        def __init__(self, *args, **kwargs):
            self.timeout = pyqtSignal()
        def setSingleShot(self, *a): pass
        def setInterval(self, *a): pass
        def start(self, *a): pass
        def stop(self): pass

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

        def disconnect(self, cb=None):
            self._direct.disconnect(cb)

        def emit(self, *a, **k):
            self._direct.emit(*a, **k)

    def pyqtSignal(*args, **kwargs):
        return _SignalDescriptor()


# Lazy/defensive FindReplaceBar import
try:
    from ..ui.find_replace import FindReplaceBar
except Exception:
    FindReplaceBar = None


def _resolve_find_replace_bar():
    global FindReplaceBar
    if FindReplaceBar is None:
        try:
            from ..ui.find_replace import FindReplaceBar as _FRB
            FindReplaceBar = _FRB
        except Exception:
            return None
    return FindReplaceBar


_SECTION_BREAK_MD_RE = re.compile(
    r"^<!--\s*section\s*:\s*(landscape|portrait)\s*-->$",
    re.IGNORECASE,
)
_SECTION_BREAK_BANNER_RE = re.compile(
    r"^(?:\*\*|__)?──\s*Section\s+Break:\s*(Landscape|Portrait)\s+Page\s*──(?:\*\*|__)?$",
    re.IGNORECASE,
)


def _review_theme_colors(theme_mode: Optional[str]) -> Dict[str, str]:
    """Return high-contrast Track Changes (green-underline ins / red-strikethrough del) & comment palette for Light, Dark, and Book Sepia."""
    mode = normalize_theme_mode(mode=theme_mode, dark=(str(theme_mode or "").strip().lower() == "dark"))
    if mode == "sepia":
        return {
            "ins_bg": "#e6f2e1",
            "ins_fg": "#1e5631",
            "ins_border": "#86b88e",
            "del_bg": "#f8e4dc",
            "del_fg": "#8b2c1d",
            "del_border": "#d89b89",
            "cmt_bg": "#f6eccb",
            "cmt_fg": "#7c4a12",
            "cmt_border": "#d6b972",
            "drawer_ins_bg": "#e6f2e1",
            "drawer_ins_fg": "#1e5631",
            "drawer_del_bg": "#f8e4dc",
            "drawer_del_fg": "#8b2c1d",
            "drawer_cmt_bg": "#f6eccb",
            "drawer_cmt_fg": "#7c4a12",
        }
    if mode == "dark":
        return {
            "ins_bg": "#dcfce7",
            "ins_fg": "#15803d",
            "ins_border": "#4ade80",
            "del_bg": "#fee2e2",
            "del_fg": "#b91c1c",
            "del_border": "#f87171",
            "cmt_bg": "#fef3c7",
            "cmt_fg": "#92400e",
            "cmt_border": "#f59e0b",
            "drawer_ins_bg": "#14532d",
            "drawer_ins_fg": "#86efac",
            "drawer_del_bg": "#7f1d1d",
            "drawer_del_fg": "#fca5a5",
            "drawer_cmt_bg": "#78350f",
            "drawer_cmt_fg": "#fde68a",
        }
    return {
        "ins_bg": "#dcfce7",
        "ins_fg": "#166534",
        "ins_border": "#86efac",
        "del_bg": "#fee2e2",
        "del_fg": "#991b1b",
        "del_border": "#fca5a5",
        "cmt_bg": "#fef3c7",
        "cmt_fg": "#92400e",
        "cmt_border": "#fde68a",
        "drawer_ins_bg": "#dcfce7",
        "drawer_ins_fg": "#166534",
        "drawer_del_bg": "#fee2e2",
        "drawer_del_fg": "#991b1b",
        "drawer_cmt_bg": "#fef3c7",
        "drawer_cmt_fg": "#92400e",
    }


def _section_break_theme_colors(theme_mode: Optional[str], orientation: str) -> Dict[str, str]:
    """Return high-contrast section-break banner colors for Light, Dark, and Book Sepia themes."""
    mode = normalize_theme_mode(mode=theme_mode, dark=(str(theme_mode or "").strip().lower() == "dark"))
    is_land = str(orientation or "").strip().lower() == "landscape"
    if mode == "sepia":
        if is_land:
            return {"bg": "#f3ead8", "border": "#994c24", "fg": "#7c3a18"}
        return {"bg": "#ede2cc", "border": "#6b5340", "fg": "#4a3728"}
    if mode == "dark":
        if is_land:
            return {"bg": "#1e293b", "border": "#3b82f6", "fg": "#93c5fd"}
        return {"bg": "#132a2e", "border": "#14b8a6", "fg": "#5eead4"}
    if is_land:
        return {"bg": "#eff6ff", "border": "#2563eb", "fg": "#1d4ed8"}
    return {"bg": "#f0fdfa", "border": "#0d9488", "fg": "#0f766e"}


def _build_section_break_html(orientation: str, theme_mode: Optional[str] = "light") -> str:
    """Build a clearly styled, machine-recoverable visual section-break banner block."""
    orient = "landscape" if str(orientation or "").strip().lower() == "landscape" else "portrait"
    label = (
        "── Section Break: Landscape Page ──"
        if orient == "landscape"
        else "── Section Break: Portrait Page ──"
    )
    pal = _section_break_theme_colors(theme_mode, orient)
    return (
        f'<div class="section-break section-break-{orient}" '
        f'data-section-orientation="{orient}" '
        f'style="border-top: 2px dashed {pal["border"]}; border-bottom: 2px dashed {pal["border"]}; '
        f'background-color: {pal["bg"]}; color: {pal["fg"]}; text-align: center; '
        f'padding: 6px 12px; margin: 16px 0; font-weight: 600; font-size: 9pt; '
        f'letter-spacing: 0.04em; border-radius: 4px;">'
        f"{html.escape(label)}</div>"
    )


class _WysiwygHtmlToMarkdownParser(HTMLParser):
    """Clean-room HTML -> Markdown converter tailored for Qt QTextEdit WYSIWYG HTML output."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._skip_section_break_depth = 0
        self._blocks: List[str] = []
        self._cur: List[str] = []
        self._in_pre = False
        self._pre_lang = ""
        self._list_stack: List[str] = []
        self._ol_counters: List[int] = []
        self._in_blockquote = False
        self._in_table = False
        self._table_rows: List[List[str]] = []
        self._cur_row: List[str] = []
        self._cur_cell: List[str] = []
        self._in_cell = False
        self._inline_close_stack: List[str] = []
        self._span_stack: List[Tuple[str, str, List[str]]] = []
        self._href_stack: List[Optional[str]] = []
        self._heading_prefix = ""

    def _emit(self, txt: str):
        if self._skip_section_break_depth > 0:
            return
        if self._span_stack and self._span_stack[-1][0] in ("comment", "critic_comment", "bookmark"):
            self._span_stack[-1][2].append(txt)
            return
        if self._in_cell:
            self._cur_cell.append(txt)
        else:
            self._cur.append(txt)

    def _flush_block(self):
        text = "".join(self._cur)
        self._cur = []
        if self._in_pre:
            return
        text = text.strip()
        if not text:
            self._heading_prefix = ""
            return
        m_sb = _SECTION_BREAK_BANNER_RE.match(text)
        if m_sb:
            self._heading_prefix = ""
            self._blocks.append(f"<!-- section:{m_sb.group(1).lower()} -->")
            return
        if self._heading_prefix:
            self._blocks.append(f"{self._heading_prefix}{text}")
            self._heading_prefix = ""
        elif self._in_blockquote:
            self._blocks.append(f"> {text}")
        else:
            self._blocks.append(text)

    def handle_starttag(self, tag: str, attrs):
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        style = attr_map.get("style", "").lower()

        if t in ("head", "style", "script", "title"):
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if self._skip_section_break_depth > 0:
            if t not in ("br", "hr", "img", "input", "meta", "link"):
                self._skip_section_break_depth += 1
            return

        cls_name = attr_map.get("class", "").lower()
        if t in ("div", "p"):
            sec_orient = attr_map.get("data-section-orientation", "").strip().lower()
            if not sec_orient:
                if "section-break-landscape" in cls_name:
                    sec_orient = "landscape"
                elif "section-break-portrait" in cls_name:
                    sec_orient = "portrait"
            if sec_orient in ("landscape", "portrait"):
                self._flush_block()
                self._blocks.append(f"<!-- section:{sec_orient} -->")
                self._skip_section_break_depth = 1
                return

        if t == "div" and "page-break" in cls_name:
            self._flush_block()
            self._blocks.append("---pagebreak---")
            return

        if t in ("h1", "h2", "h3", "h4"):
            self._flush_block()
            self._heading_prefix = "#" * int(t[1]) + " "
        elif t in ("p", "div"):
            self._flush_block()
            # Detect Qt heading font-sizes emitted on <p>
            m_pt = re.search(r"font-size\s*:\s*(\d+(?:\.\d+)?)\s*pt", style)
            if m_pt and ("font-weight:600" in style.replace(" ", "") or "font-weight:700" in style.replace(" ", "") or "font-weight:bold" in style.replace(" ", "")):
                pt = float(m_pt.group(1))
                if pt >= 20:
                    self._heading_prefix = "# "
                elif pt >= 15:
                    self._heading_prefix = "## "
                elif pt >= 13:
                    self._heading_prefix = "### "
        elif t == "br":
            self._emit("\n")
        elif t == "blockquote":
            self._flush_block()
            self._in_blockquote = True
        elif t == "pre":
            self._flush_block()
            self._in_pre = True
            self._pre_lang = attr_map.get("data-lang", "").strip()
            self._cur = []
        elif t == "code" and self._in_pre:
            if not self._pre_lang:
                for tok in cls_name.split():
                    if tok.startswith("language-"):
                        self._pre_lang = tok[len("language-"):].strip()
                        break
        elif t == "ul":
            self._flush_block()
            self._list_stack.append("ul")
        elif t == "ol":
            self._flush_block()
            self._list_stack.append("ol")
            self._ol_counters.append(0)
        elif t == "li":
            self._flush_block()
            if self._list_stack and self._list_stack[-1] == "ol":
                self._ol_counters[-1] += 1
                self._emit(f"{self._ol_counters[-1]}. ")
            else:
                self._emit("- ")
        elif t == "table":
            self._flush_block()
            self._in_table = True
            self._table_rows = []
        elif t == "tr":
            self._cur_row = []
        elif t in ("th", "td"):
            self._in_cell = True
            self._cur_cell = []
        elif t in ("b", "strong"):
            self._emit("**")
            self._inline_close_stack.append("**")
        elif t in ("i", "em"):
            self._emit("*")
            self._inline_close_stack.append("*")
        elif t == "u":
            self._emit("__")
            self._inline_close_stack.append("__")
        elif t in ("s", "strike"):
            self._emit("~~")
            self._inline_close_stack.append("~~")
        elif t == "ins":
            self._emit("{++")
            self._inline_close_stack.append("++}")
        elif t == "del":
            self._emit("{--")
            self._inline_close_stack.append("--}")
        elif t == "mark":
            self._emit("==")
            self._inline_close_stack.append("==")
        elif t == "code" and not self._in_pre:
            self._emit("`")
            self._inline_close_stack.append("`")
        elif t == "sub":
            self._emit("~")
            self._inline_close_stack.append("~")
        elif t == "sup":
            self._emit("^")
            self._inline_close_stack.append("^")
        elif t == "a":
            href = attr_map.get("href", "").strip()
            if href:
                self._href_stack.append(href)
                self._emit("[")
            else:
                self._href_stack.append(None)
        elif t == "span":
            # Parse review comment / bookmark / tracked-change spans cleanly before Qt inline CSS formatting
            compact_style = style.replace(" ", "")
            is_critic_comment_span = (
                "mw-critic-comment" in cls_name
                or "data-mw-critic-comment" in attr_map
            )
            is_comment_span = (
                "mw-comment" in cls_name
                or "data-mw-comment" in attr_map
                or ("#fef3c7" in compact_style and "#92400e" in compact_style)
                or ("#f6eccb" in compact_style and "#7c4a12" in compact_style)
                or "rgb(254,243,199)" in compact_style
            )
            is_bookmark_span = (
                "mw-bookmark" in cls_name
                or "data-mw-bookmark" in attr_map
                or "#6366f1" in compact_style
                or "rgb(99,102,241)" in compact_style
            )
            is_tracked_ins_span = (
                "mw-ins" in cls_name
                or (
                    "text-decoration:underline" in compact_style
                    and any(c in compact_style for c in ("#166534", "#15803d", "#1e5631", "#dcfce7", "#e6f2e1", "rgb(22,101,52)"))
                )
            )
            is_tracked_del_span = (
                "mw-del" in cls_name
                or (
                    "text-decoration:line-through" in compact_style
                    and any(c in compact_style for c in ("#991b1b", "#b91c1c", "#8b2c1d", "#fee2e2", "#f8e4dc", "rgb(153,27,27)"))
                )
            )
            if is_critic_comment_span:
                self._span_stack.append(("critic_comment", "", []))
                return
            if is_comment_span:
                self._span_stack.append(("comment", "", []))
                return
            if is_bookmark_span:
                self._span_stack.append(("bookmark", attr_map.get("id", "").strip(), []))
                return
            if is_tracked_ins_span:
                self._emit("{++")
                self._span_stack.append(("normal", "++}", []))
                return
            if is_tracked_del_span:
                self._emit("{--")
                self._span_stack.append(("normal", "--}", []))
                return
            # Parse Qt QTextEdit inline CSS formatting on regular <span>
            markers = []
            if not self._heading_prefix:
                is_mono = any(f in compact_style for f in ("consolas", "courier", "monospace"))
                if is_mono and not self._in_pre:
                    markers.append("`")
                else:
                    if "font-weight:700" in compact_style or "font-weight:600" in compact_style or "font-weight:bold" in compact_style:
                        markers.append("**")
                    if "font-style:italic" in compact_style:
                        markers.append("*")
                    if "text-decoration:underline" in compact_style:
                        markers.append("__")
                    if "text-decoration:line-through" in compact_style:
                        markers.append("~~")
            closer = "".join(reversed(markers)) if markers else ""
            if markers:
                self._emit("".join(markers))
            self._span_stack.append(("normal", closer, []))

    def handle_endtag(self, tag: str):
        t = tag.lower()
        if t in ("head", "style", "script", "title"):
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth > 0:
            return
        if self._skip_section_break_depth > 0:
            self._skip_section_break_depth = max(0, self._skip_section_break_depth - 1)
            return

        if t in ("h1", "h2", "h3", "h4", "p", "div", "li"):
            self._flush_block()
        elif t == "blockquote":
            self._flush_block()
            self._in_blockquote = False
        elif t == "pre":
            code_txt = "".join(self._cur).strip("\n")
            lang_tag = self._pre_lang
            self._cur = []
            self._in_pre = False
            self._pre_lang = ""
            self._blocks.append(f"```{lang_tag}\n{code_txt}\n```")
        elif t == "ul":
            if self._list_stack:
                self._list_stack.pop()
        elif t == "ol":
            if self._list_stack:
                self._list_stack.pop()
            if self._ol_counters:
                self._ol_counters.pop()
        elif t in ("th", "td"):
            self._in_cell = False
            self._cur_row.append("".join(self._cur_cell).strip())
            self._cur_cell = []
        elif t == "tr":
            if self._cur_row:
                self._table_rows.append(self._cur_row)
            self._cur_row = []
        elif t == "table":
            self._in_table = False
            if self._table_rows:
                ncols = max(len(r) for r in self._table_rows)
                lines = []
                for idx, row in enumerate(self._table_rows):
                    padded = row + [""] * (ncols - len(row))
                    lines.append("| " + " | ".join(padded) + " |")
                    if idx == 0:
                        lines.append("| " + " | ".join(["---"] * ncols) + " |")
                self._blocks.append("\n".join(lines))
            self._table_rows = []
        elif t == "span":
            if self._span_stack:
                kind, meta_val, buf = self._span_stack.pop()
                if kind == "critic_comment":
                    inner = "".join(buf).strip()
                    inner = re.sub(r"^💬\s*", "", inner).strip()
                    if inner:
                        self._emit(f"{{>>{inner}<<}}")
                elif kind == "comment":
                    inner = "".join(buf).strip()
                    inner = re.sub(r"^💬\s*", "", inner).strip()
                    if inner:
                        self._emit(f"[^comment: {inner}]")
                elif kind == "bookmark":
                    inner = "".join(buf).strip()
                    inner = re.sub(r"^🔖\s*", "", inner).strip()
                    anchor_id = meta_val or inner
                    if anchor_id:
                        self._emit(f"{{#{anchor_id}}}")
                else:
                    if meta_val:
                        self._emit(meta_val)
        elif t in ("b", "strong", "i", "em", "u", "s", "strike", "ins", "del", "mark", "sub", "sup"):
            if self._inline_close_stack:
                closer = self._inline_close_stack.pop()
                if closer:
                    self._emit(closer)
        elif t == "code" and not self._in_pre:
            if self._inline_close_stack:
                self._emit(self._inline_close_stack.pop())
        elif t == "a":
            href = self._href_stack.pop() if self._href_stack else None
            if href is not None:
                self._emit(f"]({href})" if href else "]")

    def handle_data(self, data: str):
        if self._skip_depth > 0 or self._skip_section_break_depth > 0:
            return
        if self._in_pre:
            self._cur.append(data)
            return
        if not data:
            return
        # Collapse pure-indentation newlines between block tags
        if not data.strip() and not self._cur and not self._in_cell:
            return
        cleaned = re.sub(r"\s+", " ", data) if "\n" in data else data
        self._emit(cleaned)

    def get_markdown(self) -> str:
        self._flush_block()
        md = "\n\n".join(b for b in self._blocks if b.strip())
        # Normalize footnote superscripts ^[1]^ -> [^1]
        md = re.sub(r"\^\[(\d+)\]\^", r"[^\1]", md)
        return _clean_wysiwyg_visual_markers(md).strip()


def _clean_wysiwyg_visual_markers(md_text: str) -> str:
    """
    Ensures preview-only comment/bookmark/section-break visual banners are never
    irreversibly baked into Markdown/Binder prose if Qt strips tag metadata.
    """
    if not md_text:
        return ""
    cleaned = md_text
    # Restore bold-wrapped or bare visual bookmark badge '🔖 sec-id' -> '{#sec-id}'
    cleaned = re.sub(r"\*\*🔖\s*([a-zA-Z0-9_-]+)\*\*", r"{#\1}", cleaned)
    cleaned = re.sub(r"🔖\s*([a-zA-Z0-9_-]+)", r"{#\1}", cleaned)
    # Restore visual section-break banner lines back to canonical Markdown markers
    cleaned = re.sub(
        r"(?im)^[ \t]*(?:\*\*|__)?──\s*Section\s+Break:\s*(Landscape|Portrait)\s+Page\s*──(?:\*\*|__)?[ \t]*$",
        lambda m: f"<!-- section:{m.group(1).lower()} -->",
        cleaned,
    )
    # Strip leaked visual-only comment icon prefix if a comment span lost its attributes
    cleaned = re.sub(r"(^|[\s(>])💬\s+", r"\1", cleaned)
    return cleaned


def markdown_to_wysiwyg_html(markdown_text: str, theme_mode: Optional[str] = "light") -> str:
    """Converts Markdown manuscript text into clean editable HTML for Qt QTextEdit WYSIWYG mode."""
    norm_theme = normalize_theme_mode(mode=theme_mode, dark=(str(theme_mode or "").strip().lower() == "dark"))
    body_html = WordPreviewRenderer._markdown_to_word_html(markdown_text or "", theme_mode=norm_theme)
    body_fg = "#2f251b" if norm_theme == "sepia" else "#1e293b"
    body_bg = "#faf4e6" if norm_theme == "sepia" else "#ffffff"
    h1_fg = "#7c3a18" if norm_theme == "sepia" else "#1e3a8a"
    h2_fg = "#994c24" if norm_theme == "sepia" else "#1e40af"
    h3_fg = "#b45309" if norm_theme == "sepia" else "#3b82f6"
    rv = _review_theme_colors(norm_theme)
    return (
        '<html><head><meta charset="utf-8"><style>'
        f'body {{ font-family: "Calibri", "Segoe UI", Arial, sans-serif; font-size: 11pt; color: {body_fg}; background-color: {body_bg}; line-height: 1.5; }}'
        f'h1 {{ font-family: "Georgia", serif; font-size: 20pt; color: {h1_fg}; font-weight: 600; }}'
        f'h2 {{ font-family: "Georgia", serif; font-size: 16pt; color: {h2_fg}; font-weight: 600; }}'
        f'h3 {{ font-family: "Georgia", serif; font-size: 13pt; color: {h3_fg}; font-weight: 600; }}'
        'blockquote { margin-left: 24px; color: #475569; font-style: italic; }'
        'table { border-collapse: collapse; width: 100%; }'
        'th, td { border: 1px solid #cbd5e1; padding: 6px 8px; }'
        f'ins, .mw-ins {{ background-color: {rv["ins_bg"]}; color: {rv["ins_fg"]}; text-decoration: underline; padding: 1px 3px; border-radius: 2px; }}'
        f'del, .mw-del {{ background-color: {rv["del_bg"]}; color: {rv["del_fg"]}; text-decoration: line-through; padding: 1px 3px; border-radius: 2px; }}'
        '</style></head><body>'
        + body_html
        + "</body></html>"
    )


def wysiwyg_html_to_markdown(html_text: str) -> str:
    """Converts QTextEdit WYSIWYG HTML cleanly back into Markdown source."""
    if not html_text or not html_text.strip():
        return ""
    parser = _WysiwygHtmlToMarkdownParser()
    parser.feed(html_text)
    parser.close()
    return parser.get_markdown()


class WordPreviewRenderer:
    """Renders document content into a realistic Microsoft Word page preview."""

    @classmethod
    def render(
        cls,
        markdown_text: str,
        title: str = "Document",
        dark_mode: Optional[bool] = None,
        header_text: Optional[str] = None,
        footer_text: Optional[str] = None,
        page_margins_in: Optional[Dict[str, float]] = None,
        theme_mode: Optional[str] = None,
    ) -> str:
        norm_theme = normalize_theme_mode(mode=theme_mode, dark=bool(dark_mode))
        # Convert markdown text to clean HTML
        html_body = cls._markdown_to_word_html(markdown_text, theme_mode=norm_theme)

        if norm_theme == "sepia":
            desk_bg = "#ebe1cc"
            page_bg = "#faf4e6"
            page_fg = "#2f251b"
            page_border = "#d4c6ab"
            page_shadow = "0 4px 16px rgba(68, 45, 22, 0.14), 0 1px 3px rgba(68, 45, 22, 0.08)"
        elif norm_theme == "dark":
            desk_bg = "#0f172a"
            page_bg = "#ffffff"
            page_fg = "#1e293b"
            page_border = "#334155"
            page_shadow = "0 8px 28px rgba(0, 0, 0, 0.48), 0 2px 6px rgba(0, 0, 0, 0.30)"
        else:
            desk_bg = "#e2e8f0"
            page_bg = "#ffffff"
            page_fg = "#1e293b"
            page_border = "#cbd5e1"
            page_shadow = "0 4px 15px rgba(0, 0, 0, 0.08), 0 1px 3px rgba(0, 0, 0, 0.05)"

        sb_land = _section_break_theme_colors(norm_theme, "landscape")
        sb_port = _section_break_theme_colors(norm_theme, "portrait")

        m = page_margins_in or {}
        pad_t = int(round(float(m.get("top", 1.0)) * 64))
        pad_r = int(round(float(m.get("right", 1.0)) * 64))
        pad_b = int(round(float(m.get("bottom", 1.0)) * 64))
        pad_l = int(round(float(m.get("left", 1.0)) * 64))

        hdr_html = ""
        if header_text and header_text.strip():
            rendered_hdr = DocxEngine.render_headers_footers(header_text, page_num=1, total_pages=1, title=title)
            hdr_html = (
                '<div class="word-running-header" style="text-align: right; color: #64748b; '
                'font-size: 9pt; border-bottom: 1px solid #e2e8f0; padding-bottom: 6px; margin-bottom: 18px;">'
                f'{html.escape(rendered_hdr)}</div>'
            )

        ftr_html = ""
        if footer_text and footer_text.strip():
            rendered_ftr = DocxEngine.render_headers_footers(footer_text, page_num=1, total_pages=1, title=title)
            ftr_html = (
                '<div class="word-running-footer" style="text-align: center; color: #64748b; '
                'font-size: 9pt; border-top: 1px solid #e2e8f0; padding-top: 8px; margin-top: 28px;">'
                f'{html.escape(rendered_ftr)}</div>'
            )

        return f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>{html.escape(title)} - Word Preview</title>
    <style>
        html, body {{
            background-color: {desk_bg};
            margin: 0;
            padding: 20px 14px;
            font-family: "Calibri", "Aptos", "Segoe UI", Arial, sans-serif;
            display: flex;
            justify-content: center;
        }}
        .word-page {{
            background-color: {page_bg};
            background: {page_bg};
            width: 100%;
            max-width: 750px;
            min-height: 1000px;
            padding: {pad_t}px {pad_r}px {pad_b}px {pad_l}px; /* Word margins */
            box-shadow: {page_shadow};
            border: 1px solid {page_border};
            box-sizing: border-box;
            color: {page_fg};
            line-height: 1.5;
            font-size: 11pt;
        }}
        h1 {{
            font-family: "Georgia", "Calibri", serif;
            font-size: 22pt;
            color: #1e3a8a; /* Word Primary Blue */
            margin-top: 0;
            margin-bottom: 12px;
            font-weight: 600;
        }}
        h2 {{
            font-family: "Georgia", "Calibri", serif;
            font-size: 16pt;
            color: #1e40af;
            border-bottom: 1px solid #e2e8f0;
            padding-bottom: 4px;
            margin-top: 24px;
            margin-bottom: 10px;
            font-weight: 600;
        }}
        h3 {{
            font-family: "Georgia", "Calibri", serif;
            font-size: 13pt;
            color: #3b82f6;
            margin-top: 18px;
            margin-bottom: 8px;
            font-weight: 600;
        }}
        p {{
            margin-top: 0;
            margin-bottom: 10pt;
            text-align: justify;
        }}
        blockquote {{
            margin: 14px 0 14px 28px;
            padding-left: 14px;
            border-left: 3px solid #3b82f6;
            color: #475569;
            font-style: italic;
        }}
        ul, ol {{
            margin-top: 0;
            margin-bottom: 10pt;
            padding-left: 28px;
        }}
        li {{
            margin-bottom: 4pt;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
            margin: 16px 0;
            font-size: 10pt;
        }}
        th, td {{
            border: 1px solid #cbd5e1;
            padding: 7px 10px;
            text-align: left;
        }}
        th {{
            background-color: #f8fafc;
            color: #1e293b;
            font-weight: 600;
        }}
        tr:nth-child(even) {{
            background-color: #f8fafc;
        }}
        code {{
            font-family: "Consolas", "JetBrains Mono", "Courier New", monospace;
            background: #f1f5f9;
            padding: 2px 4px;
            border-radius: 3px;
            font-size: 10pt;
        }}
        pre {{
            background: #f1f5f9;
            border: 1px solid #cbd5e1;
            border-left: 3px solid #0284c7;
            padding: 10px 12px;
            border-radius: 4px;
            font-family: "Consolas", "JetBrains Mono", "Courier New", monospace;
            font-size: 10pt;
            line-height: 1.15;
            white-space: pre;
            overflow-x: auto;
        }}
        .page-break {{
            border-top: 1px dashed #94a3b8;
            margin: 30px 0;
            text-align: center;
        }}
        .page-break::after {{
            content: "Page Break";
            background: #f1f5f9;
            color: #64748b;
            padding: 0 8px;
            font-size: 9pt;
            position: relative;
            top: -9px;
        }}
        .section-break {{
            margin: 22px 0;
            padding: 7px 14px;
            text-align: center;
            font-size: 9pt;
            font-weight: 600;
            letter-spacing: 0.04em;
            border-radius: 4px;
        }}
        .section-break-landscape {{
            background-color: {sb_land['bg']};
            color: {sb_land['fg']};
            border-top: 2px dashed {sb_land['border']};
            border-bottom: 2px dashed {sb_land['border']};
        }}
        .section-break-portrait {{
            background-color: {sb_port['bg']};
            color: {sb_port['fg']};
            border-top: 2px dashed {sb_port['border']};
            border-bottom: 2px dashed {sb_port['border']};
        }}
        ins, .mw-ins {{
            background-color: {_review_theme_colors(norm_theme)['ins_bg']};
            color: {_review_theme_colors(norm_theme)['ins_fg']};
            text-decoration: underline;
            padding: 1px 3px;
            border-radius: 2px;
        }}
        del, .mw-del {{
            background-color: {_review_theme_colors(norm_theme)['del_bg']};
            color: {_review_theme_colors(norm_theme)['del_fg']};
            text-decoration: line-through;
            padding: 1px 3px;
            border-radius: 2px;
        }}
    </style>
</head>
<body>
    <div class="word-page">
        {hdr_html}
        {html_body}
        {ftr_html}
    </div>
</body>
</html>
"""

    @classmethod
    def _markdown_to_word_html(cls, md: str, theme_mode: Optional[str] = "light") -> str:
        lines = md.split("\n")
        out = []
        in_table = False
        table_rows = []
        in_ul = False
        in_ol = False
        in_code = False
        code_buf = []
        code_lang = ""

        def _render_code_html(buf: List[str], lang: str) -> str:
            escaped_code = html.escape("\n".join(buf))
            clean_lang = (lang or "").strip()
            if clean_lang:
                esc_lang = html.escape(clean_lang)
                return f'<pre data-lang="{esc_lang}"><code class="language-{esc_lang}">{escaped_code}</code></pre>'
            return f"<pre><code>{escaped_code}</code></pre>"

        for line in lines:
            s = line.strip()

            # Code block
            if s.startswith("```"):
                if in_code:
                    in_code = False
                    out.append(_render_code_html(code_buf, code_lang))
                    code_buf = []
                    code_lang = ""
                else:
                    in_code = True
                    code_buf = []
                    code_lang = s[3:].strip()
                continue
            if in_code:
                code_buf.append(line)
                continue

            # Table handling
            if s.startswith("|") and s.endswith("|"):
                if not in_table:
                    in_table = True
                    table_rows = []
                table_rows.append(s)
                continue
            elif in_table:
                in_table = False
                out.append(cls._render_html_table(table_rows, theme_mode=theme_mode))
                table_rows = []

            # Multi-column block
            if s.startswith("::: columns"):
                m_c = re.search(r'\d+', s)
                num_cols = int(m_c.group(0)) if m_c else 2
                out.append(f'<div style="column-count: {num_cols}; column-gap: 28px; margin: 16px 0;">')
                continue
            elif s == ":::":
                out.append('</div>')
                continue

            # Mid-document Portrait <-> Landscape Section Breaks
            sec_m = _SECTION_BREAK_MD_RE.match(s)
            if sec_m:
                if in_ul:
                    in_ul = False
                    out.append("</ul>")
                if in_ol:
                    in_ol = False
                    out.append("</ol>")
                out.append(_build_section_break_html(sec_m.group(1).lower(), theme_mode=theme_mode))
                continue

            # Page Break
            if s in ("---pagebreak---", "<!-- pagebreak -->", "***pagebreak***"):
                out.append('<div class="page-break"></div>')
                continue

            # Lists
            if s.startswith("- ") or s.startswith("* "):
                if not in_ul:
                    in_ul = True
                    out.append("<ul>")
                out.append(f"<li>{cls._format_inline(s[2:], theme_mode=theme_mode)}</li>")
                continue
            elif in_ul:
                in_ul = False
                out.append("</ul>")

            if re.match(r'^\d+\.\s', s):
                if not in_ol:
                    in_ol = True
                    out.append("<ol>")
                item_txt = re.sub(r'^\d+\.\s', '', s)
                out.append(f"<li>{cls._format_inline(item_txt, theme_mode=theme_mode)}</li>")
                continue
            elif in_ol:
                in_ol = False
                out.append("</ol>")

            # Headings
            if s.startswith("### "):
                out.append(f"<h3>{cls._format_inline(s[4:], theme_mode=theme_mode)}</h3>")
            elif s.startswith("## "):
                out.append(f"<h2>{cls._format_inline(s[3:], theme_mode=theme_mode)}</h2>")
            elif s.startswith("# "):
                out.append(f"<h1>{cls._format_inline(s[2:], theme_mode=theme_mode)}</h1>")
            elif s.startswith("> "):
                out.append(f"<blockquote>{cls._format_inline(s[2:], theme_mode=theme_mode)}</blockquote>")
            elif s:
                out.append(f"<p>{cls._format_inline(s, theme_mode=theme_mode)}</p>")

        if in_code:
            out.append(_render_code_html(code_buf, code_lang))
        if in_table and table_rows:
            out.append(cls._render_html_table(table_rows, theme_mode=theme_mode))
        if in_ul:
            out.append("</ul>")
        if in_ol:
            out.append("</ol>")

        return "\n".join(out)

    @classmethod
    def _render_html_table(cls, rows: List[str], theme_mode: Optional[str] = "light") -> str:
        if not rows:
            return ""
        html_tbl = ["<table>"]
        is_first = True
        for r in rows:
            cells = [c.strip() for c in r.split("|")[1:-1]]
            if all(set(c).issubset({'-', ':', ' '}) for c in cells):
                continue  # Divider line
            tag = "th" if is_first else "td"
            row_html = "".join(f"<{tag}>{cls._format_inline(c, theme_mode=theme_mode)}</{tag}>" for c in cells)
            html_tbl.append(f"<tr>{row_html}</tr>")
            is_first = False
        html_tbl.append("</table>")
        return "\n".join(html_tbl)

    @classmethod
    def _format_inline(cls, text: str, theme_mode: Optional[str] = "light") -> str:
        rv = _review_theme_colors(theme_mode)
        s = html.escape(text)
        # Protect inline code, math, CriticMarkup redlines/comments, and bookmarks BEFORE emphasis regexes
        protected: List[str] = []

        def _stash(html_fragment: str) -> str:
            idx = len(protected)
            protected.append(html_fragment)
            return f"\uE000MWWPINL{idx}\uE001"

        # Inline code `code` first so *, _, ~, ^ inside code are never formatted
        s = re.sub(r'`([^`\n]+?)`', lambda m: _stash(f"<code>{m.group(1)}</code>"), s)
        # Inline math ($...$ and \(...\)) so *, _, ^ inside math stay untouched
        s = re.sub(r'(?<![\\\$])\$[^\$\n]+?(?<!\\)\$(?!\$)', lambda m: _stash(m.group(0)), s)
        s = re.sub(r'\\\(.*?\\\)', lambda m: _stash(m.group(0)), s)
        # CriticMarkup inline comments {>>Author: comment<<}
        s = re.sub(
            r'\{&gt;&gt;(.*?)&lt;&lt;\}',
            lambda m: _stash(
                '<span class="mw-critic-comment" data-mw-critic-comment="1" '
                f'style="background-color: {rv["cmt_bg"]}; color: {rv["cmt_fg"]}; '
                f'border: 1px solid {rv["cmt_border"]}; padding: 1px 6px; border-radius: 4px; '
                f'font-size: 8.5pt;">💬 {m.group(1)}</span>'
            ),
            s,
        )
        # CriticMarkup substitutions {~~old~>new~~} (must run before ~~strike~~!)
        s = re.sub(
            r'\{~~(.*?)~&gt;(.*?)~~\}',
            lambda m: _stash(
                f'<del class="mw-del" style="background-color: {rv["del_bg"]}; color: {rv["del_fg"]}; '
                f'text-decoration: line-through; padding: 1px 3px; border-radius: 2px;">{m.group(1)}</del>'
                f'<ins class="mw-ins" style="background-color: {rv["ins_bg"]}; color: {rv["ins_fg"]}; '
                f'text-decoration: underline; padding: 1px 3px; border-radius: 2px;">{m.group(2)}</ins>'
            ),
            s,
        )
        # Track changes additions {++text++}
        s = re.sub(
            r'\{\+\+(.*?)\+\+\}',
            lambda m: _stash(
                f'<ins class="mw-ins" style="background-color: {rv["ins_bg"]}; color: {rv["ins_fg"]}; '
                f'text-decoration: underline; padding: 1px 3px; border-radius: 2px;">{m.group(1)}</ins>'
            ),
            s,
        )
        # Track changes deletions {--text--}
        s = re.sub(
            r'\{--(.*?)--\}',
            lambda m: _stash(
                f'<del class="mw-del" style="background-color: {rv["del_bg"]}; color: {rv["del_fg"]}; '
                f'text-decoration: line-through; padding: 1px 3px; border-radius: 2px;">{m.group(1)}</del>'
            ),
            s,
        )
        # Review comments [^comment: text] with machine-readable class/data attrs for lossless WYSIWYG round-trip
        s = re.sub(
            r'\[\^comment:\s*(.*?)\]',
            lambda m: _stash(
                '<span class="mw-comment" data-mw-comment="1" '
                f'style="background-color: {rv["cmt_bg"]}; color: {rv["cmt_fg"]}; '
                f'border: 1px solid {rv["cmt_border"]}; '
                f'padding: 1px 6px; border-radius: 4px; font-size: 8.5pt;">💬 {m.group(1)}</span>'
            ),
            s,
        )
        # Bookmarks {#anchor} with machine-readable class/data attrs for lossless WYSIWYG round-trip
        s = re.sub(
            r'\{#([a-zA-Z0-9_-]+)\}',
            lambda m: _stash(
                f'<span class="mw-bookmark" data-mw-bookmark="1" id="{m.group(1)}" '
                f'style="color: #6366f1; font-weight: bold; font-size: 8.5pt;">🔖 {m.group(1)}</span>'
            ),
            s,
        )
        # Bold **text**
        s = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', s)
        # Italic *text*
        s = re.sub(r'(?<!\*)\*([^*]+?)\*(?!\*)', r'<i>\1</i>', s)
        # Underline <u>text</u> or __text__
        s = re.sub(r'__(.+?)__', r'<u>\1</u>', s)
        # Strikethrough ~~text~~
        s = re.sub(r'~~(.+?)~~', r'<s>\1</s>', s)
        # Highlight ==text==
        s = re.sub(r'==(.+?)==', r'<mark style="background-color: #fef08a; padding: 1px 3px; border-radius: 2px;">\1</mark>', s)
        # Subscript ~text~
        s = re.sub(r'~([a-zA-Z0-9]+)~', r'<sub>\1</sub>', s)
        # Superscript ^text^
        s = re.sub(r'\^([a-zA-Z0-9]+)\^', r'<sup>\1</sup>', s)
        # Footnotes [^1]
        s = re.sub(r'\[\^([0-9]+)\]', r'<sup style="color: #2563eb; font-weight: bold;">[\1]</sup>', s)

        for idx, frag in enumerate(protected):
            s = s.replace(f"\uE000MWWPINL{idx}\uE001", frag)
        return s


class MailMergeDialog(QDialog):
    """Offline Mail Merge dialog supporting CSV/TSV loading, live {{field}} preview, and batch .docx/.odt/.md export."""

    def __init__(
        self,
        template_md: str = "",
        records: Optional[List[Dict[str, Any]]] = None,
        parent=None,
        dark: bool = True,
        mode: Optional[str] = None,
    ):
        super().__init__(parent)
        self.template_md: str = str(template_md or "")
        self._records: List[Dict[str, Any]] = []
        self._current_index: int = 0
        self.exported_files: List[str] = []
        self._theme_mode: str = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme: bool = self._theme_mode == "dark"

        self.setWindowTitle("Mail Merge — Batch Document Generator")
        self.resize(680, 560)
        self._init_ui()
        if records:
            self.set_records(records)
        else:
            self._update_preview_ui()
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Row 1: CSV/TSV source loader
        src_row = QHBoxLayout()
        src_row.setSpacing(6)
        self.btn_load_csv = QPushButton("📂 Load CSV / TSV...")
        self.btn_load_csv.clicked.connect(lambda _c=False: self._browse_csv())
        src_row.addWidget(self.btn_load_csv)
        self.lbl_source_info = QLabel("No records loaded.")
        src_row.addWidget(self.lbl_source_info, 1)
        layout.addLayout(src_row)

        # Row 2: Record preview navigation
        nav_row = QHBoxLayout()
        nav_row.setSpacing(6)
        self.btn_prev_record = QPushButton("◀ Prev")
        self.btn_prev_record.clicked.connect(lambda _c=False: self.prev_record())
        nav_row.addWidget(self.btn_prev_record)

        self.lbl_record_nav = QLabel("Record 0 of 0")
        nav_row.addWidget(self.lbl_record_nav)

        self.btn_next_record = QPushButton("Next ▶")
        self.btn_next_record.clicked.connect(lambda _c=False: self.next_record())
        nav_row.addWidget(self.btn_next_record)
        nav_row.addStretch()
        layout.addLayout(nav_row)

        # Live substituted preview
        layout.addWidget(QLabel("<b>Live {{field}} Substitution Preview:</b>"))
        self.preview_edit = QTextEdit()
        self.preview_edit.setReadOnly(True)
        layout.addWidget(self.preview_edit, 1)

        # Export options row
        opt_row = QHBoxLayout()
        opt_row.setSpacing(6)
        opt_row.addWidget(QLabel("Format:"))
        self.cb_format = QComboBox()
        self.cb_format.addItem("Word Document (.docx)", "docx")
        self.cb_format.addItem("LibreOffice OpenDocument (.odt)", "odt")
        self.cb_format.addItem("Markdown (.md)", "md")
        opt_row.addWidget(self.cb_format)

        opt_row.addWidget(QLabel("Filename Field:"))
        self.cb_filename_field = QComboBox()
        self.cb_filename_field.addItem("(Auto: record_001)", None)
        opt_row.addWidget(self.cb_filename_field, 1)
        layout.addLayout(opt_row)

        # Output directory row
        out_row = QHBoxLayout()
        out_row.setSpacing(6)
        out_row.addWidget(QLabel("Output Folder:"))
        self.ed_output_dir = QLineEdit()
        self.ed_output_dir.setPlaceholderText("Choose destination folder for batch export...")
        out_row.addWidget(self.ed_output_dir, 1)
        self.btn_browse_out = QPushButton("Browse...")
        self.btn_browse_out.clicked.connect(lambda _c=False: self._browse_output_dir())
        out_row.addWidget(self.btn_browse_out)
        layout.addLayout(out_row)

        self.lbl_status = QLabel("Load a CSV/TSV or provide records to preview & batch export.")
        layout.addWidget(self.lbl_status)

        # Action buttons
        act_row = QHBoxLayout()
        act_row.addStretch()
        self.btn_export_batch = QPushButton("🚀 Batch Export")
        self.btn_export_batch.clicked.connect(lambda _c=False: self._on_export_clicked())
        act_row.addWidget(self.btn_export_batch)

        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(lambda _c=False: self.close())
        act_row.addWidget(self.btn_close)
        layout.addLayout(act_row)

    def _browse_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Load Mail Merge Data", "", "CSV/TSV Files (*.csv *.tsv);;All Files (*)"
        )
        if not path:
            return
        try:
            count = self.load_csv_file(path)
            self.lbl_status.setText(f"Loaded {count} record(s) from {os.path.basename(path)}.")
        except Exception as exc:
            log_suppressed(_logger, f"Failed loading mail merge CSV/TSV {path!r}", exc)
            self.lbl_status.setText(f"Error loading data: {exc}")

    def _browse_output_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select Output Directory")
        if chosen:
            self.ed_output_dir.setText(chosen)

    def load_csv_file(self, filepath: str) -> int:
        """Load Mail Merge records from a local CSV or TSV file."""
        if not filepath or not os.path.isfile(filepath):
            raise FileNotFoundError(f"Mail merge data file not found: {filepath}")
        with open(filepath, "r", encoding="utf-8-sig", newline="") as fh:
            sample = fh.read(4096)
            fh.seek(0)
            if filepath.lower().endswith(".tsv"):
                delimiter = "\t"
            else:
                delimiter = "\t" if ("\t" in sample and sample.count("\t") >= sample.count(",")) else ","
                try:
                    dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
                    delimiter = dialect.delimiter
                except csv.Error as exc:
                    log_suppressed(_logger, f"CSV sniffer fallback to {delimiter!r} for {filepath!r}", exc)
            reader = csv.DictReader(fh, delimiter=delimiter)
            records = [
                {str(k).strip(): ("" if v is None else str(v)) for k, v in row.items() if k is not None}
                for row in reader
            ]
        count = self.set_records(records)
        self.lbl_source_info.setText(f"{os.path.basename(filepath)} ({count} record(s))")
        return count

    def set_records(self, records: List[Dict[str, Any]]) -> int:
        """Load a list of record dicts into the dialog, refreshing field options and live preview."""
        self._records = [dict(r) for r in (records or []) if isinstance(r, dict)]
        self._current_index = 0
        self.cb_filename_field.clear()
        self.cb_filename_field.addItem("(Auto: record_001)", None)
        seen_keys: List[str] = []
        for rec in self._records:
            for k in rec.keys():
                ks = str(k)
                if ks not in seen_keys:
                    seen_keys.append(ks)
                    self.cb_filename_field.addItem(ks, ks)
        self.lbl_source_info.setText(f"{len(self._records)} record(s) ready")
        self._update_preview_ui()
        return len(self._records)

    def get_records(self) -> List[Dict[str, Any]]:
        return [dict(r) for r in self._records]

    def preview_record(self, index: int) -> str:
        """Render and display live `{{field}}` substitution for record `index` (0-based)."""
        if not self._records:
            self._current_index = 0
            self.lbl_record_nav.setText("Record 0 of 0")
            self.preview_edit.setPlainText(self.template_md)
            return self.template_md
        clamped = max(0, min(len(self._records) - 1, int(index)))
        self._current_index = clamped
        rendered = DocxEngine.mail_merge(self.template_md, [self._records[clamped]])[0]
        self.lbl_record_nav.setText(f"Record {clamped + 1} of {len(self._records)}")
        self.preview_edit.setPlainText(rendered)
        return rendered

    def _update_preview_ui(self) -> None:
        self.preview_record(self._current_index)

    def next_record(self) -> str:
        return self.preview_record(self._current_index + 1)

    def prev_record(self) -> str:
        return self.preview_record(self._current_index - 1)

    def get_selected_format(self) -> str:
        data = self.cb_format.currentData() if hasattr(self.cb_format, "currentData") else None
        if data:
            return str(data)
        txt = (self.cb_format.currentText() or "docx").lower()
        if ".odt" in txt:
            return "odt"
        if ".md" in txt:
            return "md"
        return "docx"

    def set_selected_format(self, fmt: str) -> None:
        norm = (fmt or "docx").strip().lower()
        if hasattr(self.cb_format, "findData"):
            idx = self.cb_format.findData(norm)
            if idx >= 0:
                self.cb_format.setCurrentIndex(idx)

    def get_filename_field(self) -> Optional[str]:
        val = self.cb_filename_field.currentData() if hasattr(self.cb_filename_field, "currentData") else None
        return str(val) if val else None

    def set_filename_field(self, field_name: Optional[str]) -> None:
        if hasattr(self.cb_filename_field, "findData"):
            idx = self.cb_filename_field.findData(field_name)
            if idx >= 0:
                self.cb_filename_field.setCurrentIndex(idx)

    def run_batch_export(
        self,
        output_dir: Optional[str] = None,
        fmt: Optional[str] = None,
        filename_field: Optional[str] = None,
    ) -> List[str]:
        """Batch-export all loaded records to `.docx`, `.odt`, or `.md` using `render_mail_merge`."""
        target_dir = (output_dir if output_dir is not None else self.ed_output_dir.text()).strip()
        if not target_dir:
            raise ValueError("Please choose an output folder before exporting.")
        if not self._records:
            raise ValueError("No records loaded for Mail Merge.")
        target_fmt = fmt or self.get_selected_format()
        fn_field = filename_field if filename_field is not None else self.get_filename_field()
        created = render_mail_merge(
            self.template_md,
            self._records,
            target_dir,
            fmt=target_fmt,
            filename_field=fn_field,
        )
        self.exported_files = created
        self.lbl_status.setText(f"Exported {len(created)} {target_fmt.upper()} file(s) to {target_dir}")
        return created

    def _on_export_clicked(self) -> None:
        try:
            self.run_batch_export()
        except Exception as exc:
            log_suppressed(_logger, "Mail Merge batch export failed", exc)
            self.lbl_status.setText(f"Export error: {exc}")

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = self._theme_mode == "dark"
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        self.setStyleSheet(
            f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
            f"QLabel {{ color: {t['text']}; background: transparent; }}"
            f"QLineEdit, QComboBox, QTextEdit {{ background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; padding: 4px; }}"
            f"QPushButton {{ background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; padding: 4px 10px; }}"
            f"QPushButton:hover {{ background-color: {t['hover_bg']}; }}"
        )


class DocxEditorTab(QWidget):
    """
    Full-featured Microsoft Word (.docx) Editor.
    Features:
    - Split-pane Word editor and realistic paginated Word document preview
    - Formatting ribbon (Headings, Bold, Italic, Lists, Tables, Page Breaks)
    - Direct import and bidirectional saving to .docx
    - Import to Binder manuscript
    - Word count & page estimates
    """
    import_to_binder_requested = pyqtSignal(str, str)
    document_edited = pyqtSignal(str, str)
    send_to_latex = pyqtSignal(str)
    send_to_markdown = pyqtSignal(str)
    template_gallery_requested = pyqtSignal()

    DEFAULT_FONT_SIZE = 11
    MIN_FONT_SIZE = 8
    MAX_FONT_SIZE = 72

    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_filepath: Optional[str] = None
        self.current_filename: str = "Document.docx"
        self._bound_binder_item_id: Optional[str] = None
        self._loading_document: bool = False
        self._is_dirty: bool = False
        self._is_dark_theme: bool = True
        self._font_family: str = "Calibri"
        self._font_size: float = float(self.DEFAULT_FONT_SIZE)
        self._uses_shared_find_bar: bool = False
        self._edit_mode: str = "Markdown Source"
        self._view_mode: str = "Edit Flow"
        self._paper_size: str = "A4"
        self._page_margins_mm: Tuple[float, float, float, float] = (25.0, 25.0, 25.0, 25.0)
        self._page_margins_in: Dict[str, float] = {
            "top": round(25.0 / 25.4, 4),
            "right": round(25.0 / 25.4, 4),
            "bottom": round(25.0 / 25.4, 4),
            "left": round(25.0 / 25.4, 4),
        }
        self._header_text: str = ""
        self._footer_text: str = ""
        self._track_changes_enabled: bool = False
        self._margin_comments: List[Dict[str, Any]] = []
        self._review_drawer_visible: bool = False
        self._lo_temp_dir: Optional[str] = None
        self._last_libreoffice_result: Optional[Dict[str, Any]] = None
        self._syncing_from_canvas: bool = False
        self.loaded_review_metadata: Dict[str, Any] = {
            "comments": [], "insertions": [], "deletions": [], "revisions": [], "footnotes": {}
        }

        self._init_ui()

    @staticmethod
    def _wrap_in_hscroll(widget: QWidget, object_name: str, fixed_height: int = 36) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setObjectName(object_name)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setFixedHeight(fixed_height)
        scroll.setMinimumWidth(0)
        scroll.setWidget(widget)
        return scroll

    def _init_ui(self):
        self._main_layout = QVBoxLayout(self)
        self._main_layout.setContentsMargins(0, 0, 0, 0)
        self._main_layout.setSpacing(0)

        # 1. Top File & Action Ribbon (horizontally scrollable, zero width bloat)
        self.file_ribbon_widget = QWidget()
        self.file_ribbon_widget.setObjectName("DocxFileRibbon")
        file_ribbon = QHBoxLayout(self.file_ribbon_widget)
        file_ribbon.setContentsMargins(8, 4, 8, 4)
        file_ribbon.setSpacing(6)

        self.lbl_title = QLabel("<b>DOCX: Untitled.docx</b>")
        file_ribbon.addWidget(self.lbl_title)

        btn_open = QPushButton("📂 Open .docx")
        btn_open.clicked.connect(self._open_docx)
        file_ribbon.addWidget(btn_open)

        self.btn_save = QPushButton("💾 Save .docx")
        self.btn_save.setObjectName("DocxPrimarySaveBtn")
        self.btn_save.clicked.connect(self._save_docx)
        file_ribbon.addWidget(self.btn_save)

        btn_save_as = QPushButton("💾 Save As...")
        btn_save_as.clicked.connect(self._save_as_docx)
        file_ribbon.addWidget(btn_save_as)

        self.btn_export_odt = QPushButton("📄 .odt")
        self.btn_export_odt.setToolTip("Export as LibreOffice Writer OpenDocument Text (.odt)")
        self.btn_export_odt.clicked.connect(self._export_odt)
        file_ribbon.addWidget(self.btn_export_odt)

        self.btn_open_odt = QPushButton("📂 Open .odt")
        self.btn_open_odt.setToolTip("Import LibreOffice Writer OpenDocument Text (.odt)")
        self.btn_open_odt.clicked.connect(self._open_odt)
        file_ribbon.addWidget(self.btn_open_odt)

        btn_rtf = QPushButton("📄 .rtf")
        btn_rtf.setToolTip("Export as Rich Text Format")
        btn_rtf.clicked.connect(self._export_rtf)
        file_ribbon.addWidget(btn_rtf)

        btn_binder = QPushButton("📥 To Binder")
        btn_binder.setToolTip("Import document directly into manuscript Binder tree")
        btn_binder.clicked.connect(lambda _checked=False: self._import_binder())
        file_ribbon.addWidget(btn_binder)

        self.btn_templates = QPushButton("📑 Templates")
        self.btn_templates.setToolTip("Open Cross-Editor Template Library (Journals, Manuals, CV, Letters, Tables & Figures)")
        self.btn_templates.clicked.connect(lambda _checked=False: self.template_gallery_requested.emit())
        file_ribbon.addWidget(self.btn_templates)

        file_ribbon.addStretch()

        self.cb_view_mode = QComboBox()
        self.cb_view_mode.setObjectName("DocxViewModeSwitcher")
        self.cb_view_mode.addItems([
            "Edit Flow",
            "Paginated Print Layout",
            "LibreOffice 1:1 Print Preview",
        ])
        self.cb_view_mode.setCurrentText("Edit Flow")
        self.cb_view_mode.setToolTip(
            "Switch between Edit Flow, Paginated Print Layout (A4/Letter sheets), and LibreOffice 1:1 Print Preview"
        )
        self.cb_view_mode.currentTextChanged.connect(self._on_view_mode_changed)
        file_ribbon.addWidget(self.cb_view_mode)

        self.btn_libreoffice_render = QPushButton("🖨 LibreOffice 1:1 Render")
        self.btn_libreoffice_render.setObjectName("DocxLibreOfficeRenderBtn")
        self.btn_libreoffice_render.setToolTip(
            "Render a local 1:1 PDF print preview via optional user-installed LibreOffice (soffice)"
        )
        self.btn_libreoffice_render.clicked.connect(
            lambda _checked=False: self._on_libreoffice_render_clicked()
        )
        file_ribbon.addWidget(self.btn_libreoffice_render)

        self.cb_edit_mode = QComboBox()
        self.cb_edit_mode.addItems(["Markdown Source", "WYSIWYG Rich Text"])
        self.cb_edit_mode.setCurrentText("Markdown Source")
        self.cb_edit_mode.setToolTip("Switch between Markdown Source and visual WYSIWYG Rich Text page canvas")
        self.cb_edit_mode.currentTextChanged.connect(self._on_edit_mode_changed)
        file_ribbon.addWidget(self.cb_edit_mode)

        self.cb_view = QComboBox()
        self.cb_view.addItems(["Split View (Editor + Word Preview)", "Editor Only", "Word Preview Only"])
        self.cb_view.currentTextChanged.connect(self._on_view_changed)
        file_ribbon.addWidget(self.cb_view)

        self.file_ribbon_scroll = self._wrap_in_hscroll(
            self.file_ribbon_widget, "DocxFileRibbonScroll", fixed_height=38
        )
        self._main_layout.addWidget(self.file_ribbon_scroll)

        # 2. Microsoft Word Multi-Tab Ribbon Taskbar (compact, theme-aware, scrollable per tab)
        self.ribbon_tabs = QTabWidget()
        self.ribbon_tabs.setObjectName("DocxRibbonTabs")
        self.ribbon_tabs.setMaximumHeight(76)
        self.ribbon_tabs.setMinimumWidth(0)
        self._ribbon_tab_scrolls = []

        # Tab 1: Home Ribbon
        tab_home = QWidget()
        tab_home.setObjectName("DocxRibbonTabContent")
        home_layout = QHBoxLayout(tab_home)
        home_layout.setContentsMargins(6, 2, 6, 2)
        home_layout.setSpacing(4)

        # Font Family (SIL OFL 1.1 + Office Metric Aliases) & Full 8-72 pt Editable Size Scale
        self.cb_font = QComboBox()
        self.cb_font.setObjectName("DocxFontCombo")
        self.cb_font.setToolTip("Select SIL OFL 1.1 / Apache-2.0 Commercial-Safe Font Family")
        self.cb_font.addItems(get_font_families(include_aliases=True))
        self.cb_font.setCurrentText(self._font_family)
        self.cb_font.currentTextChanged.connect(self._set_font_family)
        home_layout.addWidget(self.cb_font)

        self.cb_font_size = QComboBox()
        self.cb_font_size.setObjectName("DocxFontSizeCombo")
        self.cb_font_size.setToolTip("Font Size (8–72 pt, editable for custom sizes)")
        self.cb_font_size.setEditable(True)
        self.cb_font_size.addItems(list(FONT_SIZE_LABELS))
        self.cb_font_size.setCurrentText(format_font_size_label(self._font_size))
        self.cb_font_size.currentTextChanged.connect(self._set_font_size)
        home_layout.addWidget(self.cb_font_size)

        btn_bold = QPushButton("𝐁")
        btn_bold.setToolTip("Bold (**text**)")
        btn_bold.clicked.connect(lambda: self._wrap_selection("**", "**"))
        home_layout.addWidget(btn_bold)

        btn_italic = QPushButton("𝐼")
        btn_italic.setToolTip("Italic (*text*)")
        btn_italic.clicked.connect(lambda: self._wrap_selection("*", "*"))
        home_layout.addWidget(btn_italic)

        btn_underline = QPushButton("𝐔")
        btn_underline.setToolTip("Underline (__text__)")
        btn_underline.clicked.connect(lambda: self._wrap_selection("__", "__"))
        home_layout.addWidget(btn_underline)

        btn_strike = QPushButton("S̶")
        btn_strike.setToolTip("Strikethrough (~~text~~)")
        btn_strike.clicked.connect(lambda: self._wrap_selection("~~", "~~"))
        home_layout.addWidget(btn_strike)

        btn_highlight = QPushButton("🟨")
        btn_highlight.setToolTip("Highlight (==text==)")
        btn_highlight.clicked.connect(lambda: self._wrap_selection("==", "=="))
        home_layout.addWidget(btn_highlight)

        self.btn_inline_code = QPushButton("` Inline Code")
        self.btn_inline_code.setObjectName("DocxInlineCodeBtn")
        self.btn_inline_code.setToolTip("Insert or wrap selection as 10 pt Monospace Inline Code")
        self.btn_inline_code.clicked.connect(lambda _c=False: self.insert_inline_code())
        home_layout.addWidget(self.btn_inline_code)

        self.btn_code_block = QPushButton("💻 Code Block")
        self.btn_code_block.setObjectName("DocxCodeBlockBtn")
        self.btn_code_block.setToolTip("Insert 10 pt Monospace Shaded Code Block (40+ Languages)")
        self.btn_code_block.clicked.connect(lambda _c=False: self.insert_code_block())
        home_layout.addWidget(self.btn_code_block)

        self.btn_symbol_picker = QPushButton("Ω Symbols")
        self.btn_symbol_picker.setObjectName("DocxSymbolPickerBtn")
        self.btn_symbol_picker.setToolTip("Open Unified 360+ 12-Category Symbol Picker")
        self.btn_symbol_picker.clicked.connect(lambda _c=False: self.open_symbol_picker(show_modal=True))
        home_layout.addWidget(self.btn_symbol_picker)

        btn_sub = QPushButton("X₂")
        btn_sub.setToolTip("Subscript (~text~)")
        btn_sub.clicked.connect(lambda: self._wrap_selection("~", "~"))
        home_layout.addWidget(btn_sub)

        btn_sup = QPushButton("X²")
        btn_sup.setToolTip("Superscript (^text^)")
        btn_sup.clicked.connect(lambda: self._wrap_selection("^", "^"))
        home_layout.addWidget(btn_sup)

        # Paragraph List
        btn_bullet = QPushButton("• Bullet")
        btn_bullet.setToolTip("Bullet List")
        btn_bullet.clicked.connect(self._insert_bullet)
        home_layout.addWidget(btn_bullet)

        btn_number = QPushButton("1. Number")
        btn_number.setToolTip("Numbered List")
        btn_number.clicked.connect(self._insert_number)
        home_layout.addWidget(btn_number)

        # Styles Gallery
        self.cb_style = QComboBox()
        self.cb_style.addItems(["Normal Text", "Heading 1", "Heading 2", "Heading 3", "Quote Block", "Code Block"])
        self.cb_style.currentTextChanged.connect(self._apply_style)
        home_layout.addWidget(self.cb_style)

        btn_find_toggle = QPushButton("🔍 Find/Replace")
        btn_find_toggle.setToolTip("Toggle Find & Replace Bar (Ctrl+F / Ctrl+H)")
        btn_find_toggle.clicked.connect(self._toggle_find_replace)
        home_layout.addWidget(btn_find_toggle)

        home_layout.addStretch()
        scroll_home = self._wrap_in_hscroll(tab_home, "DocxRibbonTabScroll", fixed_height=36)
        self._ribbon_tab_scrolls.append(scroll_home)
        self.ribbon_tabs.addTab(scroll_home, "🏠 Home")

        # Tab 2: Insert Ribbon
        tab_insert = QWidget()
        tab_insert.setObjectName("DocxRibbonTabContent")
        insert_layout = QHBoxLayout(tab_insert)
        insert_layout.setContentsMargins(6, 2, 6, 2)
        insert_layout.setSpacing(4)

        btn_pagebreak = QPushButton("📄 Page Break")
        btn_pagebreak.setToolTip("Insert Word Page Break (---pagebreak---)")
        btn_pagebreak.clicked.connect(self._insert_page_break)
        insert_layout.addWidget(btn_pagebreak)

        self.btn_landscape_break = QPushButton("↔ Landscape Break")
        self.btn_landscape_break.setObjectName("DocxLandscapeBreakBtn")
        self.btn_landscape_break.setToolTip(
            "Insert Landscape Section Break (<!-- section:landscape -->)"
        )
        self.btn_landscape_break.clicked.connect(
            lambda _checked=False: self.insert_landscape_break()
        )
        insert_layout.addWidget(self.btn_landscape_break)

        self.btn_portrait_break = QPushButton("↕ Portrait Break")
        self.btn_portrait_break.setObjectName("DocxPortraitBreakBtn")
        self.btn_portrait_break.setToolTip(
            "Insert Portrait Section Break (<!-- section:portrait -->)"
        )
        self.btn_portrait_break.clicked.connect(
            lambda _checked=False: self.insert_portrait_break()
        )
        insert_layout.addWidget(self.btn_portrait_break)

        btn_table = QPushButton("▦ 3x3 Table")
        btn_table.setToolTip("Insert 3x3 Table")
        btn_table.clicked.connect(self._insert_table)
        insert_layout.addWidget(btn_table)

        btn_table4 = QPushButton("▦ 4x4 Table")
        btn_table4.setToolTip("Insert 4x4 Table")
        btn_table4.clicked.connect(lambda: self._insert_table_grid(4, 4))
        insert_layout.addWidget(btn_table4)

        btn_link = QPushButton("🔗 Link")
        btn_link.setToolTip("Insert Hyperlink")
        btn_link.clicked.connect(self._insert_link)
        insert_layout.addWidget(btn_link)

        btn_footnote = QPushButton("[^] Footnote")
        btn_footnote.setToolTip("Insert Word Footnote Reference")
        btn_footnote.clicked.connect(self._insert_footnote)
        insert_layout.addWidget(btn_footnote)

        btn_citation = QPushButton("📎 Citation")
        btn_citation.setToolTip("Insert Citation Reference")
        btn_citation.clicked.connect(self._insert_citation)
        insert_layout.addWidget(btn_citation)

        btn_toc = QPushButton("📑 TOC")
        btn_toc.setToolTip("Insert Table of Contents with dot leaders")
        btn_toc.clicked.connect(self._insert_toc)
        insert_layout.addWidget(btn_toc)

        btn_bm = QPushButton("🔖 Bookmark")
        btn_bm.setToolTip("Insert Bookmark {#id}")
        btn_bm.clicked.connect(self._insert_bookmark)
        insert_layout.addWidget(btn_bm)

        btn_xref = QPushButton("🔗 Cross-Ref")
        btn_xref.setToolTip("Insert Cross-Reference [See](#id)")
        btn_xref.clicked.connect(self._insert_crossref)
        insert_layout.addWidget(btn_xref)

        btn_symbols_dlg = QPushButton("Ω Symbols...")
        btn_symbols_dlg.setToolTip("Open Microsoft Word Special Characters Dialog")
        btn_symbols_dlg.clicked.connect(self._show_special_characters_dialog)
        insert_layout.addWidget(btn_symbols_dlg)

        for sym, tip in [
            ("—", "Em-dash (Alt+0151)"), ("–", "En-dash (Alt+0150)"), ("“ ”", "Smart Quotes"),
            ("…", "Ellipsis"), ("©", "Copyright"), ("®", "Registered"), ("™", "Trademark"), ("°", "Degree")
        ]:
            b_s = QPushButton(sym)
            b_s.setToolTip(tip)
            b_s.setMaximumWidth(32)
            b_s.clicked.connect(lambda _, s=sym: self._insert_special_char(s))
            insert_layout.addWidget(b_s)

        insert_layout.addStretch()
        scroll_insert = self._wrap_in_hscroll(tab_insert, "DocxRibbonTabScroll", fixed_height=36)
        self._ribbon_tab_scrolls.append(scroll_insert)
        self.ribbon_tabs.addTab(scroll_insert, "➕ Insert")

        # Tab 3: Layout Ribbon
        tab_layout = QWidget()
        tab_layout.setObjectName("DocxRibbonTabContent")
        layout_ribbon = QHBoxLayout(tab_layout)
        layout_ribbon.setContentsMargins(6, 2, 6, 2)
        layout_ribbon.setSpacing(6)

        lbl_margin = QLabel("Margins:")
        self.cb_margins = QComboBox()
        self.cb_margins.addItems(["Normal (1.0 inch)", "Narrow (0.5 inch)", "Moderate (0.75 inch)", "Wide (1.5 inch)"])
        self.cb_margins.currentTextChanged.connect(self._on_margin_changed)
        layout_ribbon.addWidget(lbl_margin)
        layout_ribbon.addWidget(self.cb_margins)

        lbl_orient = QLabel("Orientation:")
        self.cb_orient = QComboBox()
        self.cb_orient.addItems(["Portrait", "Landscape"])
        layout_ribbon.addWidget(lbl_orient)
        layout_ribbon.addWidget(self.cb_orient)

        self.btn_layout_landscape_break = QPushButton("↔ Landscape Break")
        self.btn_layout_landscape_break.setObjectName("DocxLandscapeBreakBtn")
        self.btn_layout_landscape_break.setToolTip(
            "Insert Mid-Document Landscape Section Break (<!-- section:landscape -->)"
        )
        self.btn_layout_landscape_break.clicked.connect(
            lambda _checked=False: self.insert_landscape_break()
        )
        layout_ribbon.addWidget(self.btn_layout_landscape_break)

        self.btn_layout_portrait_break = QPushButton("↕ Portrait Break")
        self.btn_layout_portrait_break.setObjectName("DocxPortraitBreakBtn")
        self.btn_layout_portrait_break.setToolTip(
            "Insert Mid-Document Portrait Section Break (<!-- section:portrait -->)"
        )
        self.btn_layout_portrait_break.clicked.connect(
            lambda _checked=False: self.insert_portrait_break()
        )
        layout_ribbon.addWidget(self.btn_layout_portrait_break)

        lbl_size = QLabel("Size:")
        self.cb_page_size = QComboBox()
        self.cb_page_size.addItems(["A4 (210 x 297 mm)", "Letter (8.5 x 11 in)", "Legal (8.5 x 14 in)"])
        self.cb_page_size.currentTextChanged.connect(self._on_paper_size_changed)
        layout_ribbon.addWidget(lbl_size)
        layout_ribbon.addWidget(self.cb_page_size)

        lbl_cols = QLabel("Columns:")
        self.cb_columns = QComboBox()
        self.cb_columns.addItems(["1 Column", "2 Columns", "3 Columns"])
        self.cb_columns.currentTextChanged.connect(self._on_columns_changed)
        layout_ribbon.addWidget(lbl_cols)
        layout_ribbon.addWidget(self.cb_columns)

        layout_ribbon.addStretch()
        scroll_layout = self._wrap_in_hscroll(tab_layout, "DocxRibbonTabScroll", fixed_height=36)
        self._ribbon_tab_scrolls.append(scroll_layout)
        self.ribbon_tabs.addTab(scroll_layout, "📐 Layout")

        # Tab 4: Review & Language Ribbon
        tab_review = QWidget()
        tab_review.setObjectName("DocxRibbonTabContent")
        review_layout = QHBoxLayout(tab_review)
        review_layout.setContentsMargins(6, 2, 6, 2)
        review_layout.setSpacing(5)

        lbl_lang = QLabel("<b>Proofing Language:</b>")
        self.cb_languages = QComboBox()
        installed_langs = LocalSystemLanguageManager.detect_installed_languages()
        for l_item in installed_langs:
            self.cb_languages.addItem(f"{l_item['tag']} ({l_item['source']})", l_item["tag"])
        self.cb_languages.currentTextChanged.connect(self._on_language_changed)
        review_layout.addWidget(lbl_lang)
        review_layout.addWidget(self.cb_languages)

        self.btn_track_changes = QPushButton("⚡ Track Changes")
        self.btn_track_changes.setObjectName("DocxTrackChangesBtn")
        if hasattr(self.btn_track_changes, "setCheckable"):
            self.btn_track_changes.setCheckable(True)
        self.btn_track_changes.setToolTip("Toggle Track Changes Mode & Review Drawer")
        self.btn_track_changes.clicked.connect(lambda checked=False: self._toggle_track_changes(checked))
        review_layout.addWidget(self.btn_track_changes)

        self.btn_mark_ins = QPushButton("+ Track Ins")
        self.btn_mark_ins.setToolTip("Wrap selection as tracked insertion {++text++}")
        self.btn_mark_ins.clicked.connect(lambda _c=False: self.mark_selection_insertion())
        review_layout.addWidget(self.btn_mark_ins)

        self.btn_mark_del = QPushButton("- Track Del")
        self.btn_mark_del.setToolTip("Wrap selection as tracked deletion {--text--}")
        self.btn_mark_del.clicked.connect(lambda _c=False: self.mark_selection_deletion())
        review_layout.addWidget(self.btn_mark_del)

        self.btn_accept_all = QPushButton("✓ Accept All")
        self.btn_accept_all.setToolTip("Accept all tracked changes")
        self.btn_accept_all.clicked.connect(lambda _c=False: self._accept_track_changes())
        review_layout.addWidget(self.btn_accept_all)

        self.btn_reject_all = QPushButton("✗ Reject All")
        self.btn_reject_all.setToolTip("Reject all tracked changes")
        self.btn_reject_all.clicked.connect(lambda _c=False: self._reject_track_changes())
        review_layout.addWidget(self.btn_reject_all)

        self.btn_add_comment = QPushButton("💬 Comment")
        self.btn_add_comment.setToolTip("Insert Margin Comment synced to word/comments.xml")
        self.btn_add_comment.clicked.connect(lambda _c=False: self._insert_comment())
        review_layout.addWidget(self.btn_add_comment)

        self.btn_review_drawer = QPushButton("📋 Review Drawer")
        self.btn_review_drawer.setToolTip("Show/hide Redlines & Margin Comments Review Drawer")
        self.btn_review_drawer.clicked.connect(lambda _c=False: self.toggle_review_drawer())
        review_layout.addWidget(self.btn_review_drawer)

        btn_readability = QPushButton("📖 Readability")
        btn_readability.setToolTip("Open Document Readability & Formula Inspector")
        btn_readability.clicked.connect(self._show_readability_dialog)
        review_layout.addWidget(btn_readability)

        btn_word_count = QPushButton("📊 Stats")
        btn_word_count.clicked.connect(self._show_word_count_dialog)
        review_layout.addWidget(btn_word_count)

        review_layout.addStretch()
        scroll_review = self._wrap_in_hscroll(tab_review, "DocxRibbonTabScroll", fixed_height=36)
        self._ribbon_tab_scrolls.append(scroll_review)
        self.ribbon_tabs.addTab(scroll_review, "🔍 Review & Language")

        # Tab 5: Mailings Ribbon (Mail Merge)
        tab_mailings = QWidget()
        tab_mailings.setObjectName("DocxRibbonTabContent")
        mail_layout = QHBoxLayout(tab_mailings)
        mail_layout.setContentsMargins(6, 2, 6, 2)
        mail_layout.setSpacing(5)

        self.btn_mail_merge = QPushButton("✉ Mail Merge...")
        self.btn_mail_merge.setToolTip("Open Mail Merge Dialog to load CSV/TSV records and batch-export .docx/.odt/.md")
        self.btn_mail_merge.clicked.connect(lambda _c=False: self._open_mail_merge_modal())
        mail_layout.addWidget(self.btn_mail_merge)

        mail_layout.addWidget(QLabel("Field:"))
        self.ed_merge_field = QLineEdit()
        self.ed_merge_field.setPlaceholderText("RecipientName")
        self.ed_merge_field.setMaximumWidth(140)
        mail_layout.addWidget(self.ed_merge_field)

        self.btn_insert_merge_field = QPushButton("+ Insert {{Field}}")
        self.btn_insert_merge_field.setToolTip("Insert Mail Merge placeholder at cursor")
        self.btn_insert_merge_field.clicked.connect(lambda _c=False: self._insert_merge_field_placeholder())
        mail_layout.addWidget(self.btn_insert_merge_field)

        mail_layout.addStretch()
        scroll_mail = self._wrap_in_hscroll(tab_mailings, "DocxRibbonTabScroll", fixed_height=36)
        self._ribbon_tab_scrolls.append(scroll_mail)
        self.ribbon_tabs.addTab(scroll_mail, "✉ Mailings")

        self._main_layout.addWidget(self.ribbon_tabs)

        # 2b. Compact Scrollable Styles, Margins, Header/Footer & Footnotes Bar
        self.page_setup_widget = QWidget()
        self.page_setup_widget.setObjectName("DocxPageSetupBar")
        ps_layout = QHBoxLayout(self.page_setup_widget)
        ps_layout.setContentsMargins(8, 2, 8, 2)
        ps_layout.setSpacing(6)

        ps_layout.addWidget(QLabel("Style:"))
        self.cb_quick_style = QComboBox()
        self.cb_quick_style.addItems(["Normal Text", "Heading 1", "Heading 2", "Heading 3", "Quote Block"])
        self.cb_quick_style.currentTextChanged.connect(self._apply_style)
        ps_layout.addWidget(self.cb_quick_style)

        for lbl, al, tip in [
            ("⬅", "left", "Align Left"),
            ("⬌", "center", "Align Center"),
            ("➡", "right", "Align Right"),
            ("☰", "justify", "Justify"),
        ]:
            b_al = QPushButton(lbl)
            b_al.setToolTip(tip)
            b_al.setMaximumWidth(28)
            b_al.clicked.connect(lambda _, a=al: self.set_paragraph_alignment(a))
            ps_layout.addWidget(b_al)

        self.btn_text_color = QPushButton("A🎨")
        self.btn_text_color.setToolTip("Text Color (WYSIWYG Rich Text)")
        self.btn_text_color.clicked.connect(self._pick_text_color)
        ps_layout.addWidget(self.btn_text_color)

        ps_layout.addWidget(QLabel("Paper:"))
        self.cb_paper_size = QComboBox()
        self.cb_paper_size.setObjectName("DocxPaperSizeCombo")
        self.cb_paper_size.addItems(["A4", "US Letter"])
        self.cb_paper_size.setCurrentText("A4")
        self.cb_paper_size.setToolTip("Select physical sheet paper size (A4 210x297mm or US Letter 8.5x11in)")
        self.cb_paper_size.currentTextChanged.connect(self._on_paper_size_changed)
        ps_layout.addWidget(self.cb_paper_size)

        ps_layout.addWidget(QLabel("Margins:"))
        self.cb_bar_margins = QComboBox()
        self.cb_bar_margins.setObjectName("DocxMarginPresetCombo")
        self.cb_bar_margins.addItems([
            "Standard 25mm",
            "Narrow 12.7mm",
            "Academic Thesis 25/25/25/20mm",
            "Normal (1.0 in)",
            "Narrow (0.5 in)",
            "Moderate (0.75 in)",
            "Academic (1.25 in)",
            "Wide (1.5 in)",
        ])
        self.cb_bar_margins.currentTextChanged.connect(self._on_margin_changed)
        ps_layout.addWidget(self.cb_bar_margins)

        ps_layout.addWidget(QLabel("Header:"))
        self.ed_header_text = QLineEdit()
        self.ed_header_text.setPlaceholderText("{TITLE} — Running Header")
        self.ed_header_text.setMaximumWidth(160)
        self.ed_header_text.textChanged.connect(self._on_header_footer_changed)
        ps_layout.addWidget(self.ed_header_text)

        ps_layout.addWidget(QLabel("Footer:"))
        self.ed_footer_text = QLineEdit()
        self.ed_footer_text.setPlaceholderText("Page {PAGE} of {NUMPAGES}")
        self.ed_footer_text.setMaximumWidth(160)
        self.ed_footer_text.textChanged.connect(self._on_header_footer_changed)
        ps_layout.addWidget(self.ed_footer_text)

        self.btn_bar_footnote = QPushButton("[^] Footnote")
        self.btn_bar_footnote.setToolTip("Insert native OOXML footnote reference & definition")
        self.btn_bar_footnote.clicked.connect(self._insert_footnote)
        ps_layout.addWidget(self.btn_bar_footnote)

        self.lbl_footnotes_badge = QLabel("Notes: 0")
        ps_layout.addWidget(self.lbl_footnotes_badge)

        self.lbl_review_badge = QLabel("Review: 0")
        ps_layout.addWidget(self.lbl_review_badge)

        ps_layout.addStretch()
        self.page_setup_scroll = self._wrap_in_hscroll(
            self.page_setup_widget, "DocxPageSetupScroll", fixed_height=34
        )
        self._main_layout.addWidget(self.page_setup_scroll)

        # Left: Document Editor (created before FindReplaceBar so bar attaches cleanly)
        self.editor = QTextEdit()
        self._apply_editor_font()
        try:
            self.editor.document().setDocumentMargin(12)
        except Exception as exc:
            log_suppressed(_logger, "Could not set DOCX editor document margin", exc)
        self.editor.setPlaceholderText("Write your Word manuscript here or open a .docx file...")
        self.editor.textChanged.connect(self._on_text_modified)

        # Inline Find & Replace Bar (shared FindReplaceBar if available, themed fallback otherwise)
        frb_cls = _resolve_find_replace_bar()
        if frb_cls is not None:
            try:
                self.find_bar = frb_cls(editor=self.editor, parent=self)
                self._uses_shared_find_bar = True
            except Exception:
                self._uses_shared_find_bar = False
                self._build_fallback_find_bar()
        else:
            self._uses_shared_find_bar = False
            self._build_fallback_find_bar()
        self._main_layout.addWidget(self.find_bar)

        # 3. Main Workspace Stack (Edit Flow | Paginated Print Layout | LibreOffice 1:1 Print Preview)
        self.workspace_stack = QStackedWidget()
        self.workspace_stack.setObjectName("DocxWorkspaceStack")

        # Mode 0: Edit Flow Splitter (Editor + Live Word Preview + Review Drawer)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.editor)

        # Right: Live Paginated Word Preview
        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        self.splitter.addWidget(self.preview)

        # Far-right collapsible Redlines & Margin Comments Review Drawer
        self.review_drawer = self._build_review_drawer()
        self.review_drawer.setVisible(False)
        self.splitter.addWidget(self.review_drawer)

        self.splitter.setSizes([600, 600, 0])
        self.workspace_stack.addWidget(self.splitter)

        # Mode 1: Interactive Paginated Print-Layout Word Canvas
        self.paginated_canvas = PaginatedWordCanvas(self)
        self.paginated_canvas.markdown_edited.connect(self._on_canvas_markdown_edited)
        self.paginated_canvas.page_metrics_changed.connect(self._on_canvas_page_metrics_changed)
        self.workspace_stack.addWidget(self.paginated_canvas)

        # Mode 2: Optional Local LibreOffice 1:1 Print Preview Panel
        self.libreoffice_preview_panel = self._build_libreoffice_preview_panel()
        self.workspace_stack.addWidget(self.libreoffice_preview_panel)

        self.workspace_stack.setCurrentIndex(0)
        self._main_layout.addWidget(self.workspace_stack)

        # 4. Status & Word Metrics Bar
        self.status_bar_widget = QWidget()
        self.status_bar_widget.setObjectName("DocxStatsBar")
        self.status_bar = QHBoxLayout(self.status_bar_widget)
        self.status_bar.setContentsMargins(8, 3, 8, 3)
        self.lbl_stats = QLabel("Words: 0 | Chars: 0 | Pages: 0.0 (est.)")
        self.status_bar.addWidget(self.lbl_stats)
        self.status_bar.addStretch()
        self._main_layout.addWidget(self.status_bar_widget)

        # Debounced preview timer
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(250)
        self.preview_timer.timeout.connect(self._update_preview)

        self.apply_theme(self._is_dark_theme)

    def _build_review_drawer(self) -> QWidget:
        """Build the collapsible side Redlines & Margin Comments Review Drawer."""
        drawer = QWidget()
        drawer.setObjectName("DocxReviewDrawer")
        drawer.setMinimumWidth(240)
        d_layout = QVBoxLayout(drawer)
        d_layout.setContentsMargins(8, 8, 8, 8)
        d_layout.setSpacing(6)

        hdr = QHBoxLayout()
        self.lbl_review_drawer_title = QLabel("<b>Redlines & Comments</b>")
        hdr.addWidget(self.lbl_review_drawer_title)
        hdr.addStretch()
        self.lbl_review_drawer_summary = QLabel("0 changes | 0 comments")
        hdr.addWidget(self.lbl_review_drawer_summary)
        btn_close_drawer = QPushButton("✕")
        btn_close_drawer.setMaximumWidth(24)
        btn_close_drawer.setToolTip("Hide Review Drawer")
        btn_close_drawer.clicked.connect(lambda _c=False: self.toggle_review_drawer(False))
        hdr.addWidget(btn_close_drawer)
        d_layout.addLayout(hdr)

        # Tracked Changes list & Accept/Reject buttons
        d_layout.addWidget(QLabel("<b>Tracked Changes ({++ins++} / {--del--} / {~~sub~~}):</b>"))
        self.changes_list = QListWidget()
        self.changes_list.setObjectName("DocxChangesList")
        d_layout.addWidget(self.changes_list, 1)

        ch_btns = QHBoxLayout()
        ch_btns.setSpacing(4)
        self.btn_drawer_accept = QPushButton("✓ Accept")
        self.btn_drawer_accept.clicked.connect(lambda _c=False: self._accept_selected_change())
        ch_btns.addWidget(self.btn_drawer_accept)

        self.btn_drawer_reject = QPushButton("✗ Reject")
        self.btn_drawer_reject.clicked.connect(lambda _c=False: self._reject_selected_change())
        ch_btns.addWidget(self.btn_drawer_reject)
        d_layout.addLayout(ch_btns)

        ch_bulk = QHBoxLayout()
        ch_bulk.setSpacing(4)
        self.btn_drawer_accept_all = QPushButton("✓ Accept All")
        self.btn_drawer_accept_all.clicked.connect(lambda _c=False: self.accept_all_tracked_changes())
        ch_bulk.addWidget(self.btn_drawer_accept_all)

        self.btn_drawer_reject_all = QPushButton("✗ Reject All")
        self.btn_drawer_reject_all.clicked.connect(lambda _c=False: self.reject_all_tracked_changes())
        ch_bulk.addWidget(self.btn_drawer_reject_all)
        d_layout.addLayout(ch_bulk)

        # Threaded Margin Comments list & Add / Reply / Resolve controls
        d_layout.addWidget(QLabel("<b>Margin Comments (synced to word/comments.xml):</b>"))
        self.comments_list = QListWidget()
        self.comments_list.setObjectName("DocxCommentsList")
        d_layout.addWidget(self.comments_list, 1)

        cmt_in_row = QHBoxLayout()
        cmt_in_row.setSpacing(4)
        self.ed_comment_author = QLineEdit()
        self.ed_comment_author.setText("Reviewer")
        self.ed_comment_author.setPlaceholderText("Author")
        self.ed_comment_author.setMaximumWidth(95)
        cmt_in_row.addWidget(self.ed_comment_author)

        self.ed_comment_text = QLineEdit()
        self.ed_comment_text.setPlaceholderText("Comment or reply text...")
        cmt_in_row.addWidget(self.ed_comment_text, 1)
        d_layout.addLayout(cmt_in_row)

        cmt_btns = QHBoxLayout()
        cmt_btns.setSpacing(4)
        self.btn_drawer_add_comment = QPushButton("💬 Add Comment")
        self.btn_drawer_add_comment.clicked.connect(lambda _c=False: self._on_drawer_add_comment())
        cmt_btns.addWidget(self.btn_drawer_add_comment)

        self.btn_drawer_reply_comment = QPushButton("↩ Reply")
        self.btn_drawer_reply_comment.clicked.connect(lambda _c=False: self._on_drawer_reply_comment())
        cmt_btns.addWidget(self.btn_drawer_reply_comment)

        self.btn_drawer_resolve_comment = QPushButton("✔ Resolve")
        self.btn_drawer_resolve_comment.clicked.connect(lambda _c=False: self._on_drawer_resolve_comment())
        cmt_btns.addWidget(self.btn_drawer_resolve_comment)
        d_layout.addLayout(cmt_btns)

        return drawer

    def _build_libreoffice_preview_panel(self) -> QWidget:
        """Build the optional local LibreOffice (`soffice`) 1:1 Print Preview panel with graceful fallback."""
        panel = QWidget()
        panel.setObjectName("DocxLibreOfficePanel")
        p_layout = QVBoxLayout(panel)
        p_layout.setContentsMargins(0, 0, 0, 0)
        p_layout.setSpacing(0)

        self.lo_header_bar = QWidget()
        self.lo_header_bar.setObjectName("DocxLibreOfficeHeaderBar")
        hdr = QHBoxLayout(self.lo_header_bar)
        hdr.setContentsMargins(10, 6, 10, 6)
        hdr.setSpacing(8)

        self.lbl_libreoffice_status = QLabel("LibreOffice 1:1 Print Preview")
        hdr.addWidget(self.lbl_libreoffice_status, 1)

        self.btn_lo_panel_render = QPushButton("🖨 LibreOffice 1:1 Render")
        self.btn_lo_panel_render.clicked.connect(lambda _c=False: self.render_libreoffice_1to1())
        hdr.addWidget(self.btn_lo_panel_render)

        self.btn_lo_switch_canvas = QPushButton("📄 Switch to Paginated Print Layout")
        self.btn_lo_switch_canvas.clicked.connect(
            lambda _c=False: self.set_view_mode("Paginated Print Layout")
        )
        hdr.addWidget(self.btn_lo_switch_canvas)
        p_layout.addWidget(self.lo_header_bar)

        self.libreoffice_preview_browser = QTextBrowser()
        self.libreoffice_preview_browser.setObjectName("DocxLibreOfficePreviewBrowser")
        if hasattr(self.libreoffice_preview_browser, "setOpenExternalLinks"):
            self.libreoffice_preview_browser.setOpenExternalLinks(False)
        p_layout.addWidget(self.libreoffice_preview_browser, 1)

        self._refresh_libreoffice_status_banner()
        return panel

    def _render_libreoffice_notice_html(self, title: str, message: str, detail: str = "") -> str:
        """Render a clean themed notice inside the LibreOffice 1:1 Preview panel."""
        mode = getattr(self, "_theme_mode", "dark" if self._is_dark_theme else "light")
        t = get_theme_tokens(self._is_dark_theme, mode=mode)
        detail_html = (
            f'<p style="color:{t["text_muted"]};font-size:10pt;margin-top:8px;">'
            f"{html.escape(detail)}</p>"
            if detail
            else ""
        )
        return (
            f'<html><body style="background:{t["bg"]};color:{t["text"]};'
            f'font-family:Calibri,Segoe UI,Arial,sans-serif;padding:28px;">'
            f'<div style="max-width:660px;margin:18px auto;background:{t["surface"]};'
            f'border:1px solid {t["border"]};border-radius:10px;padding:22px 26px;">'
            f'<h2 style="margin:0 0 10px 0;color:{t["accent"]};">{html.escape(title)}</h2>'
            f'<p style="margin:0;line-height:1.55;font-size:11pt;">{html.escape(message)}</p>'
            f"{detail_html}"
            "</div></body></html>"
        )

    def _refresh_libreoffice_status_banner(self) -> None:
        detected = LibreOfficeBridge.detect_libreoffice()
        if detected:
            if hasattr(self, "lbl_libreoffice_status"):
                self.lbl_libreoffice_status.setText(
                    f"LibreOffice detected ({os.path.basename(detected)}) — Click 'LibreOffice 1:1 Render' to preview."
                )
            if not getattr(self, "_last_libreoffice_result", None) and hasattr(self, "libreoffice_preview_browser"):
                self.libreoffice_preview_browser.setHtml(
                    self._render_libreoffice_notice_html(
                        "LibreOffice 1:1 Print Preview Ready",
                        "Click 'LibreOffice 1:1 Render' to export the current manuscript to a local isolated-profile PDF and rasterize 1:1 print pages.",
                        detail=f"Detected local binary: {detected}",
                    )
                )
        else:
            if hasattr(self, "lbl_libreoffice_status"):
                self.lbl_libreoffice_status.setText(
                    "LibreOffice (soffice) not installed — Graceful fallback active."
                )
            if hasattr(self, "libreoffice_preview_browser"):
                self.libreoffice_preview_browser.setHtml(
                    self._render_libreoffice_notice_html(
                        "LibreOffice (soffice) Not Installed Locally",
                        LibreOfficeBridge.UNAVAILABLE_NOTICE,
                        detail="100% Offline: Multi-Writer never downloads binaries or contacts remote servers.",
                    )
                )

    def _on_libreoffice_render_clicked(self) -> None:
        self.set_view_mode("LibreOffice 1:1 Print Preview")
        self.render_libreoffice_1to1()

    def render_libreoffice_1to1(
        self,
        output_dir: Optional[str] = None,
        timeout_sec: int = 60,
    ) -> Dict[str, Any]:
        """
        Export the active document to a temporary `.docx` and invoke local LibreOffice
        (`soffice`) for a 1:1 PDF/PNG print preview, degrading gracefully when unavailable.
        """
        if output_dir:
            work_dir = os.path.abspath(output_dir)
            os.makedirs(work_dir, exist_ok=True)
        else:
            if not self._lo_temp_dir or not os.path.isdir(self._lo_temp_dir):
                self._lo_temp_dir = tempfile.mkdtemp(prefix="mw_docx_lo_preview_")
            work_dir = self._lo_temp_dir

        base_stem = re.sub(
            r"[^a-zA-Z0-9_-]",
            "_",
            os.path.splitext(self.current_filename or "Document")[0],
        ) or "Document"
        temp_docx = os.path.join(work_dir, f"{base_stem}.docx")

        try:
            DocxEngine.export_docx(
                self.get_text(),
                temp_docx,
                title=base_stem,
                author="Author",
                comments=self._collect_export_comments(self.get_text()),
                page_margins_in=self.get_page_margins(),
                header_text=self.get_header_text() or None,
                footer_text=self.get_footer_text() or None,
            )
        except Exception as exc:
            log_suppressed(_logger, "Temporary DOCX staging failed before LibreOffice 1:1 render", exc)
            err_res = {
                "ok": False,
                "pdf_path": None,
                "page_count": 0,
                "engine": "libreoffice",
                "available": LibreOfficeBridge.is_available(),
                "png_pages": [],
                "error": f"Failed to prepare temporary DOCX for preview: {exc}",
            }
            self._last_libreoffice_result = err_res
            if hasattr(self, "lbl_libreoffice_status"):
                self.lbl_libreoffice_status.setText(err_res["error"])
            if hasattr(self, "libreoffice_preview_browser"):
                self.libreoffice_preview_browser.setHtml(
                    self._render_libreoffice_notice_html("LibreOffice 1:1 Preview Error", err_res["error"])
                )
            return err_res

        res = LibreOfficeBridge.render_docx_to_pdf_1to1(
            temp_docx,
            work_dir,
            timeout_sec=timeout_sec,
        )
        res = dict(res)
        res["png_pages"] = []

        if not res.get("ok"):
            self._last_libreoffice_result = res
            err_msg = str(res.get("error") or LibreOfficeBridge.UNAVAILABLE_NOTICE)
            if hasattr(self, "lbl_libreoffice_status"):
                if res.get("available") is False:
                    self.lbl_libreoffice_status.setText(
                        "LibreOffice (soffice) not installed — Use Paginated Print Layout or install LibreOffice."
                    )
                else:
                    self.lbl_libreoffice_status.setText(f"LibreOffice render failed: {err_msg}")
            if hasattr(self, "libreoffice_preview_browser"):
                heading = (
                    "LibreOffice (soffice) Not Installed Locally"
                    if res.get("available") is False
                    else "LibreOffice 1:1 Render Unavailable"
                )
                self.libreoffice_preview_browser.setHtml(
                    self._render_libreoffice_notice_html(heading, err_msg)
                )
            return res

        pdf_path = str(res.get("pdf_path") or "")
        png_dir = os.path.join(work_dir, "png_pages")
        png_pages = LibreOfficeBridge.render_pdf_pages_to_png(pdf_path, png_dir, dpi=150, max_pages=20)
        res["png_pages"] = png_pages
        self._last_libreoffice_result = res

        pg_cnt = int(res.get("page_count") or len(png_pages) or 1)
        if hasattr(self, "lbl_libreoffice_status"):
            self.lbl_libreoffice_status.setText(
                f"LibreOffice 1:1 Print Preview: {pg_cnt} page(s) rendered ({os.path.basename(pdf_path)})"
            )

        if hasattr(self, "libreoffice_preview_browser"):
            mode = getattr(self, "_theme_mode", "dark" if self._is_dark_theme else "light")
            t = get_theme_tokens(self._is_dark_theme, mode=mode)
            if png_pages:
                cards = []
                for p_idx, png_fp in enumerate(png_pages, start=1):
                    img_uri = pathlib.Path(os.path.abspath(png_fp)).as_uri()
                    cards.append(
                        f'<div style="margin:14px auto;text-align:center;">'
                        f'<div style="font-size:9pt;color:{t["text_muted"]};margin-bottom:4px;">'
                        f'Page {p_idx} of {pg_cnt}</div>'
                        f'<img src="{html.escape(img_uri, quote=True)}" '
                        f'style="max-width:96%;border:1px solid {t["border"]};background:#ffffff;" />'
                        "</div>"
                    )
                self.libreoffice_preview_browser.setHtml(
                    f'<html><body style="background:{t["bg"]};color:{t["text"]};padding:16px;">'
                    + "\n".join(cards)
                    + "</body></html>"
                )
            else:
                self.libreoffice_preview_browser.setHtml(
                    self._render_libreoffice_notice_html(
                        f"LibreOffice 1:1 PDF Rendered ({pg_cnt} page(s))",
                        f"PDF saved to: {pdf_path}",
                        detail="Install local pdftoppm or Ghostscript (gs) to rasterize inline PNG page previews.",
                    )
                )
        return res

    def _build_fallback_find_bar(self):
        self.find_bar = QWidget()
        self.find_bar.setObjectName("DocxFallbackFindBar")
        find_layout = QHBoxLayout(self.find_bar)
        find_layout.setContentsMargins(8, 3, 8, 3)
        find_layout.setSpacing(6)
        self.find_input = QLineEdit()
        self.find_input.setPlaceholderText("Find...")
        self.replace_input = QLineEdit()
        self.replace_input.setPlaceholderText("Replace with...")
        btn_find_next = QPushButton("Find Next")
        btn_find_next.clicked.connect(self._find_next)
        btn_rep = QPushButton("Replace")
        btn_rep.clicked.connect(self._do_replace)
        btn_rep_all = QPushButton("Replace All")
        btn_rep_all.clicked.connect(self._do_replace_all)
        self.cb_case = QCheckBox("Case")
        self.cb_whole = QCheckBox("Word")
        self.cb_regex = QCheckBox("Regex")
        self.lbl_find_status = QLabel("")

        find_layout.addWidget(QLabel("Find:"))
        find_layout.addWidget(self.find_input)
        find_layout.addWidget(QLabel("Replace:"))
        find_layout.addWidget(self.replace_input)
        find_layout.addWidget(btn_find_next)
        find_layout.addWidget(btn_rep)
        find_layout.addWidget(btn_rep_all)
        find_layout.addWidget(self.cb_case)
        find_layout.addWidget(self.cb_whole)
        find_layout.addWidget(self.cb_regex)
        find_layout.addWidget(self.lbl_find_status)
        find_layout.addStretch()
        self.find_bar.setVisible(False)

    def _apply_editor_font(self) -> None:
        try:
            pt = float(getattr(self, "_font_size", self.DEFAULT_FONT_SIZE))
            f = QFont(self._font_family, int(round(pt)))
            if hasattr(f, "setPointSizeF"):
                f.setPointSizeF(pt)
            self.editor.setFont(f)
        except Exception as exc:
            log_suppressed(_logger, "Could not apply DOCX editor font", exc)

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        """Applies cohesive Dark, Light, or Sepia editorial theme across Word ribbon, editor, find bar, and paper desk."""
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)

        bar_bg = t["surface"]
        bar_border = t["divider"]
        pane_bg = t["surface"]
        pane_border = t["divider"]
        tab_fg = t["text_muted"]
        tab_hover = t["hover_bg"]
        accent_border = t["accent"]
        title_fg = t["accent_hover"] if self._is_dark_theme else t["accent"]
        btn_bg = t["input_bg"]
        btn_hover = t["hover_bg"]
        btn_border = t["border"]
        text_fg = t["text"]
        muted_fg = t["text_muted"]
        editor_bg = t["editor_bg"]
        editor_fg = t["text"]
        desk_bg = t["bg"]
        scroll_handle = t["scroll_handle"]

        scroll_qss = (
            f"QScrollArea {{ background-color: transparent; border: none; }}"
            f"QScrollArea QScrollBar:horizontal {{ height: 4px; background: transparent; }}"
            f"QScrollArea QScrollBar::handle:horizontal {{ background: {scroll_handle}; border-radius: 2px; }}"
        )
        self.file_ribbon_scroll.setStyleSheet(
            f"QScrollArea#DocxFileRibbonScroll {{ background-color: {bar_bg}; border: none; border-bottom: 1px solid {bar_border}; }}"
            f"QScrollArea#DocxFileRibbonScroll QScrollBar:horizontal {{ height: 4px; background: transparent; }}"
            f"QScrollArea#DocxFileRibbonScroll QScrollBar::handle:horizontal {{ background: {scroll_handle}; border-radius: 2px; }}"
        )
        if hasattr(self.file_ribbon_scroll, "viewport"):
            try:
                self.file_ribbon_scroll.viewport().setStyleSheet(f"background-color: {bar_bg};")
            except Exception as exc:
                log_suppressed(_logger, "Could not theme DOCX file ribbon viewport", exc)
        self.file_ribbon_widget.setStyleSheet(
            f"QWidget#DocxFileRibbon {{ background-color: {bar_bg}; color: {text_fg}; }}"
            f"QWidget#DocxFileRibbon QPushButton {{ background-color: transparent; color: {text_fg}; "
            f"border: 1px solid {btn_border}; border-radius: 5px; padding: 3px 9px; font-size: 11px; max-height: 26px; }}"
            f"QWidget#DocxFileRibbon QPushButton:hover {{ background-color: {btn_hover}; }}"
            f"QWidget#DocxFileRibbon QPushButton#DocxPrimarySaveBtn {{ background-color: {t['accent']}; color: #ffffff; "
            f"border: 1px solid {t['accent']}; font-weight: 600; }}"
            f"QWidget#DocxFileRibbon QPushButton#DocxPrimarySaveBtn:hover {{ background-color: {t['accent_hover']}; }}"
            f"QWidget#DocxFileRibbon QComboBox {{ background-color: {btn_bg}; color: {text_fg}; "
            f"border: 1px solid {btn_border}; border-radius: 5px; padding: 2px 8px; font-size: 11px; max-height: 26px; }}"
        )
        self.lbl_title.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {title_fg}; background: transparent;")

        sb_land = _section_break_theme_colors(self._theme_mode, "landscape")
        sb_port = _section_break_theme_colors(self._theme_mode, "portrait")

        self.ribbon_tabs.setStyleSheet(f"""
            QTabWidget#DocxRibbonTabs::pane {{
                border: none;
                border-top: 1px solid {bar_border};
                background-color: {pane_bg};
                border-bottom: 1px solid {pane_border};
            }}
            QTabWidget#DocxRibbonTabs > QTabBar::tab {{
                background-color: transparent;
                color: {tab_fg};
                padding: 5px 14px;
                margin-right: 2px;
                font-weight: 500;
                font-size: 11px;
                border: none;
                border-bottom: 2px solid transparent;
            }}
            QTabWidget#DocxRibbonTabs > QTabBar::tab:hover {{
                background-color: {tab_hover};
                color: {text_fg};
            }}
            QTabWidget#DocxRibbonTabs > QTabBar::tab:selected {{
                background-color: transparent;
                color: {title_fg};
                font-weight: 600;
                border-bottom: 2px solid {accent_border};
            }}
            QWidget#DocxRibbonTabContent {{
                background-color: {pane_bg};
                color: {text_fg};
            }}
            QWidget#DocxRibbonTabContent QLabel {{
                color: {muted_fg};
                background: transparent;
                font-size: 11px;
            }}
            QWidget#DocxRibbonTabContent QPushButton {{
                background-color: transparent;
                color: {text_fg};
                border: 1px solid transparent;
                border-radius: 5px;
                padding: 3px 8px;
                font-size: 11px;
                max-height: 25px;
            }}
            QWidget#DocxRibbonTabContent QPushButton:hover {{
                background-color: {btn_hover};
                border-color: {btn_border};
            }}
            QWidget#DocxRibbonTabContent QPushButton#DocxLandscapeBreakBtn {{
                background-color: {sb_land['bg']};
                color: {sb_land['fg']};
                border: 1px dashed {sb_land['border']};
                font-weight: 600;
            }}
            QWidget#DocxRibbonTabContent QPushButton#DocxPortraitBreakBtn {{
                background-color: {sb_port['bg']};
                color: {sb_port['fg']};
                border: 1px dashed {sb_port['border']};
                font-weight: 600;
            }}
            QWidget#DocxRibbonTabContent QComboBox {{
                background-color: {btn_bg};
                color: {text_fg};
                border: 1px solid {btn_border};
                border-radius: 5px;
                padding: 2px 7px;
                font-size: 11px;
                max-height: 25px;
            }}
        """)
        for sc in getattr(self, "_ribbon_tab_scrolls", []):
            sc.setStyleSheet(scroll_qss)
            if hasattr(sc, "viewport"):
                try:
                    sc.viewport().setStyleSheet(f"background-color: {pane_bg};")
                except Exception as exc:
                    log_suppressed(_logger, "Could not theme DOCX ribbon tab viewport", exc)

        if self._uses_shared_find_bar and hasattr(self.find_bar, "apply_theme"):
            try:
                self.find_bar.apply_theme(self._is_dark_theme, mode=self._theme_mode)
            except TypeError:
                self.find_bar.apply_theme(self._is_dark_theme)
            except Exception as exc:
                log_suppressed(_logger, "Could not theme DOCX find bar", exc)
        elif not self._uses_shared_find_bar and hasattr(self, "find_bar"):
            self.find_bar.setStyleSheet(
                f"QWidget#DocxFallbackFindBar {{ background-color: {bar_bg}; color: {text_fg}; "
                f"border-bottom: 1px solid {bar_border}; }}"
                f"QWidget#DocxFallbackFindBar QLabel {{ color: {text_fg}; background: transparent; font-size: 11px; }}"
                f"QWidget#DocxFallbackFindBar QLineEdit {{ background-color: {btn_bg}; color: {text_fg}; "
                f"border: 1px solid {btn_border}; border-radius: 5px; padding: 2px 6px; }}"
                f"QWidget#DocxFallbackFindBar QPushButton {{ background-color: {btn_bg}; color: {text_fg}; "
                f"border: 1px solid {btn_border}; border-radius: 5px; padding: 2px 8px; font-size: 11px; }}"
            )
            if hasattr(self, "lbl_find_status"):
                self.lbl_find_status.setStyleSheet(f"color: {muted_fg}; font-size: 11px; background: transparent;")

        if hasattr(self, "page_setup_scroll"):
            self.page_setup_scroll.setStyleSheet(
                f"QScrollArea#DocxPageSetupScroll {{ background-color: {bar_bg}; border: none; border-bottom: 1px solid {bar_border}; }}"
                f"QScrollArea#DocxPageSetupScroll QScrollBar:horizontal {{ height: 4px; background: transparent; }}"
                f"QScrollArea#DocxPageSetupScroll QScrollBar::handle:horizontal {{ background: {scroll_handle}; border-radius: 2px; }}"
            )
            if hasattr(self.page_setup_scroll, "viewport"):
                try:
                    self.page_setup_scroll.viewport().setStyleSheet(f"background-color: {bar_bg};")
                except Exception as exc:
                    log_suppressed(_logger, "Could not theme DOCX page setup viewport", exc)
        if hasattr(self, "page_setup_widget"):
            self.page_setup_widget.setStyleSheet(
                f"QWidget#DocxPageSetupBar {{ background-color: {bar_bg}; color: {text_fg}; }}"
                f"QWidget#DocxPageSetupBar QLabel {{ color: {muted_fg}; background: transparent; font-size: 11px; }}"
                f"QWidget#DocxPageSetupBar QPushButton, QWidget#DocxPageSetupBar QComboBox, QWidget#DocxPageSetupBar QLineEdit {{"
                f" background-color: {btn_bg}; color: {text_fg}; border: 1px solid {btn_border};"
                f" border-radius: 5px; padding: 2px 7px; font-size: 11px; max-height: 24px; }}"
            )

        self._apply_editor_canvas_style(editor_bg, editor_fg, pane_border)
        if self.is_wysiwyg_mode():
            cur_md = self.get_text()
            self._loading_document = True
            try:
                self.editor.blockSignals(True)
                self.editor.setHtml(markdown_to_wysiwyg_html(cur_md, theme_mode=self._theme_mode))
                self.editor.blockSignals(False)
            finally:
                self._loading_document = False
        # Desk surround around crisp Word paper sheet
        self.preview.setStyleSheet(f"QTextEdit {{ background-color: {desk_bg}; border: none; }}")

        if hasattr(self, "review_drawer"):
            rv = _review_theme_colors(self._theme_mode)
            self.review_drawer.setStyleSheet(
                f"QWidget#DocxReviewDrawer {{ background-color: {pane_bg}; color: {text_fg}; "
                f"border-left: 1px solid {bar_border}; }}"
                f"QWidget#DocxReviewDrawer QLabel {{ color: {text_fg}; background: transparent; font-size: 11px; }}"
                f"QWidget#DocxReviewDrawer QListWidget {{ background-color: {btn_bg}; color: {text_fg}; "
                f"border: 1px solid {btn_border}; border-radius: 5px; font-size: 11px; }}"
                f"QWidget#DocxReviewDrawer QLineEdit {{ background-color: {btn_bg}; color: {text_fg}; "
                f"border: 1px solid {btn_border}; border-radius: 5px; padding: 3px 6px; font-size: 11px; }}"
                f"QWidget#DocxReviewDrawer QPushButton {{ background-color: {btn_bg}; color: {text_fg}; "
                f"border: 1px solid {btn_border}; border-radius: 5px; padding: 3px 7px; font-size: 11px; }}"
                f"QWidget#DocxReviewDrawer QPushButton:hover {{ background-color: {btn_hover}; }}"
            )
            if hasattr(self, "lbl_review_drawer_summary"):
                self.lbl_review_drawer_summary.setStyleSheet(
                    f"color: {rv['drawer_ins_fg']}; background-color: {rv['drawer_ins_bg']}; "
                    f"padding: 2px 6px; border-radius: 4px; font-size: 10px; font-weight: 600;"
                )
            if hasattr(self, "btn_track_changes"):
                if getattr(self, "_track_changes_enabled", False):
                    self.btn_track_changes.setStyleSheet(
                        f"background-color: {rv['drawer_ins_bg']}; color: {rv['drawer_ins_fg']}; "
                        f"border: 1px solid {rv['ins_border']}; font-weight: 600; border-radius: 5px; padding: 3px 8px;"
                    )
                else:
                    self.btn_track_changes.setStyleSheet("")

        self.status_bar_widget.setStyleSheet(
            f"QWidget#DocxStatsBar {{ background-color: {bar_bg}; border-top: 1px solid {bar_border}; }}"
        )
        self.lbl_stats.setStyleSheet(f"color: {muted_fg}; font-size: 11px; background: transparent;")

        if hasattr(self, "paginated_canvas"):
            self.paginated_canvas.apply_theme(self._theme_mode)

        if hasattr(self, "libreoffice_preview_panel"):
            self.libreoffice_preview_panel.setStyleSheet(
                f"QWidget#DocxLibreOfficePanel {{ background-color: {desk_bg}; color: {text_fg}; }}"
                f"QWidget#DocxLibreOfficeHeaderBar {{ background-color: {bar_bg}; border-bottom: 1px solid {bar_border}; }}"
                f"QWidget#DocxLibreOfficeHeaderBar QLabel {{ color: {text_fg}; font-size: 11px; background: transparent; }}"
                f"QWidget#DocxLibreOfficeHeaderBar QPushButton {{ background-color: {btn_bg}; color: {text_fg}; "
                f"border: 1px solid {btn_border}; border-radius: 5px; padding: 3px 9px; font-size: 11px; }}"
                f"QWidget#DocxLibreOfficeHeaderBar QPushButton:hover {{ background-color: {btn_hover}; }}"
            )
            if hasattr(self, "libreoffice_preview_browser"):
                self.libreoffice_preview_browser.setStyleSheet(
                    f"QTextBrowser#DocxLibreOfficePreviewBrowser {{ background-color: {desk_bg}; color: {text_fg}; border: none; }}"
                )
            if not (getattr(self, "_last_libreoffice_result", None) or {}).get("ok"):
                self._refresh_libreoffice_status_banner()

        self._update_preview()

    def _apply_editor_canvas_style(self, editor_bg: str, editor_fg: str, border_col: str) -> None:
        t = get_theme_tokens(self._is_dark_theme, mode=getattr(self, "_theme_mode", None))
        if getattr(self, "_edit_mode", "Markdown Source") == "WYSIWYG Rich Text":
            paper_bg = "#faf4e6" if getattr(self, "_theme_mode", None) == "sepia" else "#ffffff"
            paper_fg = "#2f251b" if getattr(self, "_theme_mode", None) == "sepia" else "#23262c"
            self.editor.setStyleSheet(
                f"QTextEdit {{ background-color: {paper_bg}; color: {paper_fg}; border: 1px solid {border_col}; "
                f"padding: 28px 36px; selection-background-color: {t['selection_bg']}; selection-color: {t['selection_text']}; }}"
            )
        else:
            self.editor.setStyleSheet(
                f"QTextEdit {{ background-color: {editor_bg}; color: {editor_fg}; border: none; padding: 18px 28px; "
                f"selection-background-color: {t['selection_bg']}; selection-color: {t['selection_text']}; }}"
            )

    def get_edit_mode(self) -> str:
        return getattr(self, "_edit_mode", "Markdown Source")

    def is_wysiwyg_mode(self) -> bool:
        return self.get_edit_mode() == "WYSIWYG Rich Text"

    def set_edit_mode(self, mode: str) -> str:
        """Toggles cleanly between 'Markdown Source' and 'WYSIWYG Rich Text' with lossless HTML<->Markdown sync."""
        target = "WYSIWYG Rich Text" if "wysiwyg" in str(mode).lower() else "Markdown Source"
        current = self.get_edit_mode()
        if target == current:
            return current

        # Read current content before changing mode flag
        current_md = self.get_text()
        self._loading_document = True
        try:
            self._edit_mode = target
            if hasattr(self, "cb_edit_mode"):
                self.cb_edit_mode.blockSignals(True)
                self.cb_edit_mode.setCurrentText(target)
                self.cb_edit_mode.blockSignals(False)

            self.editor.blockSignals(True)
            if target == "WYSIWYG Rich Text":
                theme_mode = getattr(self, "_theme_mode", "dark" if self._is_dark_theme else "light")
                self.editor.setHtml(markdown_to_wysiwyg_html(current_md, theme_mode=theme_mode))
            else:
                self.editor.setPlainText(current_md)
            self.editor.blockSignals(False)
        finally:
            self._loading_document = False

        t = get_theme_tokens(self._is_dark_theme, mode=getattr(self, "_theme_mode", None))
        self._apply_editor_canvas_style(t["editor_bg"], t["text"], t["divider"])
        self._update_preview()
        self._update_stats()
        return self._edit_mode

    def _on_edit_mode_changed(self, mode: str):
        self.set_edit_mode(mode)

    def get_view_mode(self) -> str:
        """Return active workspace view mode: `'Edit Flow'`, `'Paginated Print Layout'`, or `'LibreOffice 1:1 Print Preview'`."""
        return getattr(self, "_view_mode", "Edit Flow")

    def set_view_mode(self, mode: str) -> str:
        """Switch cleanly between `'Edit Flow'`, `'Paginated Print Layout'`, and `'LibreOffice 1:1 Print Preview'`."""
        raw = str(mode or "Edit Flow").strip().lower()
        if "libreoffice" in raw or "1:1" in raw:
            canonical = "LibreOffice 1:1 Print Preview"
            idx = 2
        elif "paginated" in raw or "print layout" in raw or "canvas" in raw:
            canonical = "Paginated Print Layout"
            idx = 1
        else:
            canonical = "Edit Flow"
            idx = 0

        self._view_mode = canonical
        if hasattr(self, "cb_view_mode"):
            self.cb_view_mode.blockSignals(True)
            self.cb_view_mode.setCurrentText(canonical)
            self.cb_view_mode.blockSignals(False)
        if hasattr(self, "workspace_stack"):
            self.workspace_stack.setCurrentIndex(idx)

        if idx == 1:
            self._sync_paginated_canvas()
        elif idx == 2:
            self._refresh_libreoffice_status_banner()
        return self._view_mode

    def _on_view_mode_changed(self, mode: str) -> None:
        self.set_view_mode(mode)

    def get_paper_size(self) -> str:
        """Return active canonical paper size (`'A4'`, `'US Letter'`, or `'Legal'`)."""
        return getattr(self, "_paper_size", "A4")

    def set_paper_size(self, paper: str) -> str:
        """Update paper size (`'A4'` / `'US Letter'`) across ribbon selectors and Paginated Print Layout."""
        canon = normalize_paper_size(paper)
        self._paper_size = canon
        if hasattr(self, "cb_paper_size"):
            self.cb_paper_size.blockSignals(True)
            self.cb_paper_size.setCurrentText("US Letter" if canon == "US Letter" else "A4")
            self.cb_paper_size.blockSignals(False)
        if hasattr(self, "cb_page_size"):
            ribbon_map = {
                "A4": "A4 (210 x 297 mm)",
                "US Letter": "Letter (8.5 x 11 in)",
                "Legal": "Legal (8.5 x 14 in)",
            }
            self.cb_page_size.blockSignals(True)
            self.cb_page_size.setCurrentText(ribbon_map.get(canon, "A4 (210 x 297 mm)"))
            self.cb_page_size.blockSignals(False)
        self._update_preview()
        return self._paper_size

    def _on_paper_size_changed(self, paper_label: str) -> None:
        self.set_paper_size(paper_label)

    def get_page_margins_mm(self) -> Tuple[float, float, float, float]:
        """Return `(top, right, bottom, left)` page margins in millimetres."""
        return tuple(getattr(self, "_page_margins_mm", (25.0, 25.0, 25.0, 25.0)))

    def set_page_margins_mm(
        self,
        margins_mm: Union[float, int, Tuple[float, float, float, float], List[float], Dict[str, float]],
    ) -> Tuple[float, float, float, float]:
        """Set `(top, right, bottom, left)` page margins in mm, syncing inch margins and previews."""
        mt, mr, mb, ml = normalize_margins_mm(margins_mm)
        self._page_margins_mm = (mt, mr, mb, ml)
        self._page_margins_in = {
            "top": round(mt / 25.4, 4),
            "right": round(mr / 25.4, 4),
            "bottom": round(mb / 25.4, 4),
            "left": round(ml / 25.4, 4),
        }
        self._update_preview()
        return self._page_margins_mm

    def set_margin_preset(self, preset_name: str) -> Tuple[float, float, float, float]:
        """Apply a named margin preset (`Standard 25mm`, `Narrow 12.7mm`, `Academic Thesis 25/25/25/20mm`, etc.)."""
        key = str(preset_name or "").strip()
        if hasattr(self, "cb_bar_margins") and key in MARGIN_PRESETS_MM:
            self.cb_bar_margins.blockSignals(True)
            self.cb_bar_margins.setCurrentText(key)
            self.cb_bar_margins.blockSignals(False)
        self._on_margin_changed(key)
        return self.get_page_margins_mm()

    def _sync_paginated_canvas(self) -> Optional[Dict[str, Any]]:
        """Push current text, paper size, mm margins, and headers/footers to `PaginatedWordCanvas`."""
        if not hasattr(self, "paginated_canvas"):
            return None
        return self.paginated_canvas.set_markdown(
            self.get_text(),
            paper=self.get_paper_size(),
            margins_mm=self.get_page_margins_mm(),
            header=self.get_header_text(),
            footer=self.get_footer_text(),
            title=self.current_filename,
        )

    def _on_canvas_markdown_edited(self, new_md: str) -> None:
        if getattr(self, "_syncing_from_canvas", False):
            return
        self._syncing_from_canvas = True
        try:
            self.set_text(new_md)
            bound_id = getattr(self, "_bound_binder_item_id", None)
            if bound_id and not getattr(self, "current_filepath", None):
                self.document_edited.emit(bound_id, self._extract_clean_markdown(new_md))
        finally:
            self._syncing_from_canvas = False

    def _on_canvas_page_metrics_changed(self, metrics: Dict[str, Any]) -> None:
        if not hasattr(self, "lbl_stats") or not isinstance(metrics, dict):
            return
        if self.get_view_mode() == "Paginated Print Layout":
            words = int(metrics.get("word_count", 0))
            pages = int(metrics.get("page_count", 1))
            paper = str(metrics.get("paper_size", self.get_paper_size()))
            secs = len(metrics.get("orientation_sections") or [])
            self.lbl_stats.setText(
                f"Words: {words:,} | Pages: {pages} ({paper}, {secs} section{'s' if secs != 1 else ''})"
            )

    def shutdown(self) -> None:
        """Stop background timers, detach canvas viewport, and remove temporary LibreOffice staging directories."""
        if hasattr(self, "preview_timer") and hasattr(self.preview_timer, "stop"):
            self.preview_timer.stop()
        if hasattr(self, "paginated_canvas") and hasattr(self.paginated_canvas, "shutdown"):
            self.paginated_canvas.shutdown()
        tmp_dir = getattr(self, "_lo_temp_dir", None)
        if tmp_dir and os.path.isdir(tmp_dir):
            try:
                shutil.rmtree(tmp_dir)
            except OSError as exc:
                log_suppressed(_logger, f"Could not remove LibreOffice preview temp dir {tmp_dir!r}", exc)
            self._lo_temp_dir = None

    def get_page_margins(self) -> Dict[str, float]:
        return dict(getattr(self, "_page_margins_in", {"top": 1.0, "right": 1.0, "bottom": 1.0, "left": 1.0}))

    def set_page_margins(self, margins: Any) -> Dict[str, float]:
        if isinstance(margins, (int, float)):
            v = max(0.25, float(margins))
            self._page_margins_in = {"top": v, "right": v, "bottom": v, "left": v}
        elif isinstance(margins, dict):
            cur = self.get_page_margins()
            for side in ("top", "right", "bottom", "left"):
                if side in margins and margins[side] is not None:
                    cur[side] = max(0.25, float(margins[side]))
            self._page_margins_in = cur
        m_in = self._page_margins_in
        self._page_margins_mm = normalize_margins_mm((
            m_in["top"] * 25.4,
            m_in["right"] * 25.4,
            m_in["bottom"] * 25.4,
            m_in["left"] * 25.4,
        ))
        self._update_preview()
        return self.get_page_margins()

    def get_header_text(self) -> str:
        if hasattr(self, "ed_header_text"):
            return self.ed_header_text.text().strip()
        return getattr(self, "_header_text", "")

    def set_header_text(self, text: str) -> None:
        self._header_text = str(text or "")
        if hasattr(self, "ed_header_text"):
            self.ed_header_text.blockSignals(True)
            self.ed_header_text.setText(self._header_text)
            self.ed_header_text.blockSignals(False)
        self._update_preview()

    def get_footer_text(self) -> str:
        if hasattr(self, "ed_footer_text"):
            return self.ed_footer_text.text().strip()
        return getattr(self, "_footer_text", "")

    def set_footer_text(self, text: str) -> None:
        self._footer_text = str(text or "")
        if hasattr(self, "ed_footer_text"):
            self.ed_footer_text.blockSignals(True)
            self.ed_footer_text.setText(self._footer_text)
            self.ed_footer_text.blockSignals(False)
        self._update_preview()

    def _on_header_footer_changed(self, *_args):
        self._header_text = self.get_header_text()
        self._footer_text = self.get_footer_text()
        self._update_preview()

    def set_paragraph_alignment(self, align: str) -> None:
        a = (align or "left").strip().lower()
        mapping = {
            "left": Qt.AlignmentFlag.AlignLeft,
            "center": Qt.AlignmentFlag.AlignCenter,
            "right": Qt.AlignmentFlag.AlignRight,
            "justify": Qt.AlignmentFlag.AlignJustify,
        }
        flag = mapping.get(a, Qt.AlignmentFlag.AlignLeft)
        if hasattr(self.editor, "setAlignment"):
            self.editor.setAlignment(flag)

    def set_text_color(self, color_hex: str) -> None:
        c = QColor(color_hex)
        if c.isValid() and hasattr(self.editor, "setTextColor"):
            self.editor.setTextColor(c)

    def _pick_text_color(self) -> None:
        chosen = QColorDialog.getColor(QColor("#1e3a8a"), self, "Choose Text Color")
        if chosen and hasattr(chosen, "isValid") and chosen.isValid():
            self.set_text_color(chosen.name())

    def set_document_text(self, text: str, title: str = "Active Document",
                          binder_item_id: Optional[str] = None) -> None:
        """Loads active manuscript content from the Binder into Word Studio seamlessly (two-way bound when binder_item_id is given)."""
        clean_title = (title or "Active Document").strip() or "Active Document"
        self._loading_document = True
        try:
            self._bound_binder_item_id = binder_item_id
            self.current_filepath = None
            if not clean_title.lower().endswith(".docx"):
                self.current_filename = f"{clean_title}.docx"
            else:
                self.current_filename = clean_title
            self.lbl_title.setText(f"<b>DOCX: {html.escape(self.current_filename)}</b>")
            self.set_text(text or "")
            self._is_dirty = False
        finally:
            self._loading_document = False

    def load_markdown_content(self, text: str, title: str = "Active Document",
                              binder_item_id: Optional[str] = None) -> None:
        """Alias for set_document_text() allowing MainWindow Binder-to-DOCX sync."""
        self.set_document_text(text, title=title, binder_item_id=binder_item_id)

    def open_find(self, show_replace: bool = False) -> None:
        """Opens inline Find & Replace bar attached to the Word editor."""
        if not self._uses_shared_find_bar:
            frb_cls = _resolve_find_replace_bar()
            if frb_cls is not None:
                try:
                    new_bar = frb_cls(editor=self.editor, parent=self)
                    if hasattr(new_bar, "apply_theme"):
                        new_bar.apply_theme(self._is_dark_theme)
                    if hasattr(self.find_bar, "setVisible"):
                        self.find_bar.setVisible(False)
                    self.find_bar = new_bar
                    self._uses_shared_find_bar = True
                    self._main_layout.insertWidget(2, self.find_bar)
                except Exception as exc:
                    log_suppressed(_logger, "Could not attach shared FindReplaceBar to DOCX editor", exc)
        if self._uses_shared_find_bar and hasattr(self.find_bar, "open_find"):
            self.find_bar.open_find(show_replace=show_replace)
        else:
            self.find_bar.setVisible(True)
            if hasattr(self, "find_input") and hasattr(self.find_input, "setFocus"):
                self.find_input.setFocus()

    def zoom_in(self, step: int = 1) -> int:
        self._font_size = float(min(self.MAX_FONT_SIZE, int(round(self._font_size)) + max(1, int(step))))
        self._apply_editor_font()
        return int(round(self._font_size))

    def zoom_out(self, step: int = 1) -> int:
        self._font_size = float(max(self.MIN_FONT_SIZE, int(round(self._font_size)) - max(1, int(step))))
        self._apply_editor_font()
        return int(round(self._font_size))

    def zoom_reset(self) -> int:
        self._font_size = float(self.DEFAULT_FONT_SIZE)
        self._apply_editor_font()
        return int(round(self._font_size))

    def undo(self) -> None:
        if hasattr(self.editor, "undo"):
            self.editor.undo()

    def redo(self) -> None:
        if hasattr(self.editor, "redo"):
            self.editor.redo()

    def cut(self) -> None:
        if hasattr(self.editor, "cut"):
            self.editor.cut()

    def copy(self) -> None:
        if hasattr(self.editor, "copy"):
            self.editor.copy()

    def paste(self) -> None:
        if hasattr(self.editor, "paste"):
            self.editor.paste()

    def select_all(self) -> None:
        if hasattr(self.editor, "selectAll"):
            self.editor.selectAll()

    def set_text(self, text: str, *, preserve_undo: bool = False):
        new_text = text or ""
        if self.get_text() == new_text:
            return
        self.editor.blockSignals(True)
        if getattr(self, "_edit_mode", "Markdown Source") == "WYSIWYG Rich Text":
            theme_mode = getattr(self, "_theme_mode", "dark" if self._is_dark_theme else "light")
            self.editor.setHtml(markdown_to_wysiwyg_html(new_text, theme_mode=theme_mode))
        else:
            replaced_via_cursor = False
            if preserve_undo and hasattr(self.editor, "textCursor"):
                try:
                    cursor = self.editor.textCursor()
                    if hasattr(cursor, "beginEditBlock") and hasattr(cursor, "select") and QTextCursor is not None:
                        cursor.beginEditBlock()
                        cursor.select(QTextCursor.SelectionType.Document)
                        cursor.insertText(new_text)
                        cursor.endEditBlock()
                        replaced_via_cursor = True
                except Exception:
                    replaced_via_cursor = False
            if not replaced_via_cursor:
                self.editor.setPlainText(new_text)
        self.editor.blockSignals(False)
        self._update_preview()
        self._update_stats()

    @staticmethod
    def _extract_clean_markdown(text: str) -> str:
        """Strips leaked visual-only preview marker prefixes (💬/🔖) while preserving Markdown syntax."""
        return _clean_wysiwyg_visual_markers(text or "")

    def get_text(self) -> str:
        if getattr(self, "_edit_mode", "Markdown Source") == "WYSIWYG Rich Text":
            raw_html = self.editor.toHtml() if hasattr(self.editor, "toHtml") else ""
            if raw_html and raw_html.strip():
                return self._extract_clean_markdown(wysiwyg_html_to_markdown(raw_html))
        return self.editor.toPlainText()

    def _on_text_modified(self):
        if getattr(self, "_loading_document", False):
            return
        self._is_dirty = True
        self.preview_timer.start(250)
        self._update_stats()
        bound_id = getattr(self, "_bound_binder_item_id", None)
        # Never emit Binder sync updates when editing an external standalone .docx file
        if bound_id and not getattr(self, "current_filepath", None):
            self.document_edited.emit(bound_id, self._extract_clean_markdown(self.get_text()))

    def _update_stats(self):
        if getattr(self, "_edit_mode", "Markdown Source") == "WYSIWYG Rich Text":
            txt = DocxEditorTab.get_text(self)
        else:
            txt = self.editor.toPlainText()
        words = len(txt.split()) if txt else 0
        chars = len(txt)
        pages = max(1.0, words / 250.0) if words > 0 else 0.0
        self.lbl_stats.setText(f"Words: {words:,} | Chars: {chars:,} | Pages: ~{pages:.1f} pages (Word standard)")
        if hasattr(self, "lbl_footnotes_badge"):
            _, fts, ends = DocxEngine.extract_footnotes_and_endnotes(txt or "")
            self.lbl_footnotes_badge.setText(f"Notes: {len(fts) + len(ends)}")
        if hasattr(self, "changes_list") and hasattr(self, "comments_list"):
            self.refresh_review_drawer()

    def _update_preview(self):
        txt = self.get_text()
        theme_mode = getattr(self, "_theme_mode", "dark" if getattr(self, "_is_dark_theme", True) else "light")
        html_preview = WordPreviewRenderer.render(
            txt,
            title=self.current_filename,
            dark_mode=getattr(self, "_is_dark_theme", True),
            header_text=self.get_header_text() or None,
            footer_text=self.get_footer_text() or None,
            page_margins_in=self.get_page_margins(),
            theme_mode=theme_mode,
        )
        vbar = self.preview.verticalScrollBar()
        old_val = vbar.value()
        self.preview.setHtml(html_preview)
        vbar.setValue(old_val)
        if not getattr(self, "_syncing_from_canvas", False):
            self._sync_paginated_canvas()

    def _on_view_changed(self, mode: str):
        drawer_w = 280 if getattr(self, "_review_drawer_visible", False) else 0
        if "Split" in mode:
            self.editor.setVisible(True)
            self.preview.setVisible(True)
            self.splitter.setSizes([520 if drawer_w else 600, 520 if drawer_w else 600, drawer_w])
        elif "Editor" in mode:
            self.editor.setVisible(True)
            self.preview.setVisible(False)
            self.splitter.setSizes([900, 0, drawer_w])
        elif "Preview" in mode:
            self.editor.setVisible(False)
            self.preview.setVisible(True)
            self.splitter.setSizes([0, 900, drawer_w])

    def _wrap_selection(self, before: str, after: str):
        if getattr(self, "_edit_mode", "Markdown Source") == "WYSIWYG Rich Text":
            if before == "**" and hasattr(self.editor, "setFontWeight"):
                cur_w = self.editor.fontWeight() if hasattr(self.editor, "fontWeight") else QFont.Weight.Normal
                self.editor.setFontWeight(
                    QFont.Weight.Normal if cur_w >= QFont.Weight.Bold else QFont.Weight.Bold
                )
                return
            if before == "*" and hasattr(self.editor, "setFontItalic"):
                cur_i = self.editor.fontItalic() if hasattr(self.editor, "fontItalic") else False
                self.editor.setFontItalic(not cur_i)
                return
            if before == "__" and hasattr(self.editor, "setFontUnderline"):
                cur_u = self.editor.fontUnderline() if hasattr(self.editor, "fontUnderline") else False
                self.editor.setFontUnderline(not cur_u)
                return
            if before == "~~" and hasattr(self.editor, "mergeCurrentCharFormat"):
                fmt = QTextCharFormat()
                cur_s = self.editor.currentCharFormat().fontStrikeOut() if hasattr(self.editor, "currentCharFormat") else False
                fmt.setFontStrikeOut(not cur_s)
                self.editor.mergeCurrentCharFormat(fmt)
                return

        cursor = self.editor.textCursor()
        sel = cursor.selectedText()
        if sel:
            cursor.insertText(f"{before}{sel}{after}")
        else:
            cursor.insertText(f"{before}{after}")
            try:
                cursor.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.MoveAnchor, len(after))
                self.editor.setTextCursor(cursor)
            except Exception as exc:
                log_suppressed(_logger, "Could not reposition cursor after DOCX selection wrap", exc)

    def _apply_style(self, style_name: str):
        if getattr(self, "_edit_mode", "Markdown Source") == "WYSIWYG Rich Text":
            size_map = {"Heading 1": 22.0, "Heading 2": 16.0, "Heading 3": 13.0, "Normal Text": float(self._font_size)}
            pt = size_map.get(style_name, float(self._font_size))
            if hasattr(self.editor, "setFontPointSize"):
                self.editor.setFontPointSize(pt)
            if hasattr(self.editor, "setFontWeight"):
                self.editor.setFontWeight(
                    QFont.Weight.Bold if style_name.startswith("Heading") else QFont.Weight.Normal
                )
            if hasattr(self.editor, "setFontItalic"):
                self.editor.setFontItalic(style_name == "Quote Block")
            return

        if style_name == "Heading 1":
            self._insert_prefix("# ")
        elif style_name == "Heading 2":
            self._insert_prefix("## ")
        elif style_name == "Heading 3":
            self._insert_prefix("### ")
        elif style_name == "Quote Block":
            self._insert_prefix("> ")

    def _insert_prefix(self, prefix: str):
        cursor = self.editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
        cursor.insertText(prefix)

    def _insert_bullet(self):
        cursor = self.editor.textCursor()
        cursor.insertText("\n- Bullet item\n")

    def _insert_number(self):
        cursor = self.editor.textCursor()
        cursor.insertText("\n1. Numbered item\n")

    def _insert_table(self):
        tbl = (
            "\n| Header 1 | Header 2 | Header 3 |\n"
            "| :--- | :--- | :--- |\n"
            "| Item A | Value 1 | Details |\n"
            "| Item B | Value 2 | Details |\n"
        )
        cursor = self.editor.textCursor()
        cursor.insertText(tbl)

    def insert_text_at_cursor(self, text: str) -> None:
        """Insert plain/Markdown text cleanly at the active Word editor cursor."""
        if not text:
            return
        cursor = self.editor.textCursor()
        cursor.insertText(str(text))
        if hasattr(self.editor, "setTextCursor"):
            self.editor.setTextCursor(cursor)

    def insert_table_template(self, template_id: str) -> str:
        """Insert a publication Markdown Table template from TableTemplateGallery at the cursor."""
        snippet = TableTemplateGallery.get_template(str(template_id or ""), fmt="markdown")
        if not snippet:
            return ""
        self.insert_text_at_cursor(f"\n{snippet}\n")
        return snippet

    def insert_figure_template(self, template_id: str) -> str:
        """Insert a publication Markdown Figure template from FigureTemplateGallery at the cursor."""
        snippet = FigureTemplateGallery.get_template(str(template_id or ""), fmt="markdown")
        if not snippet:
            return ""
        self.insert_text_at_cursor(f"\n{snippet}\n")
        return snippet

    def _insert_page_break(self):
        cursor = self.editor.textCursor()
        cursor.insertText("\n---pagebreak---\n")

    def insert_section_break(self, orientation: str) -> str:
        """Insert a Portrait <-> Landscape section break in Markdown Source or WYSIWYG Rich Text mode."""
        orient = "landscape" if str(orientation or "").strip().lower() == "landscape" else "portrait"
        marker = f"<!-- section:{orient} -->"
        if self.is_wysiwyg_mode():
            theme_mode = getattr(self, "_theme_mode", "dark" if self._is_dark_theme else "light")
            badge_html = _build_section_break_html(orient, theme_mode=theme_mode)
            cursor = self.editor.textCursor()
            if hasattr(cursor, "insertHtml"):
                cursor.insertHtml(f"{badge_html}<p></p>")
            else:
                current_html = self.editor.toHtml() if hasattr(self.editor, "toHtml") else ""
                if "</body>" in current_html:
                    updated = current_html.replace("</body>", f"{badge_html}<p></p></body>", 1)
                else:
                    updated = f"{current_html}{badge_html}<p></p>"
                self.editor.setHtml(updated)
            if hasattr(self.editor, "setTextCursor"):
                self.editor.setTextCursor(cursor)
        else:
            cursor = self.editor.textCursor()
            cursor.insertText(f"\n\n{marker}\n\n")
            if hasattr(self.editor, "setTextCursor"):
                self.editor.setTextCursor(cursor)
        self._update_preview()
        return marker

    def insert_landscape_break(self, _checked: bool = False) -> str:
        """Insert a mid-document Landscape section break synced to `<!-- section:landscape -->`."""
        return self.insert_section_break("landscape")

    def insert_portrait_break(self, _checked: bool = False) -> str:
        """Insert a mid-document Portrait section break synced to `<!-- section:portrait -->`."""
        return self.insert_section_break("portrait")

    _OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    _XML_XXE_RE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)

    @classmethod
    def _validate_archive_safe_before_open(
        cls,
        path: str,
        *,
        required_member: str = "word/document.xml",
        max_files: int = 2000,
        max_member_bytes: int = 50 * 1024 * 1024,
        max_total_bytes: int = 150 * 1024 * 1024,
    ) -> None:
        """
        Pre-flight Zip-Bomb, Zip-Slip, OLE2-magic, and Billion-Laughs XML Entity Expansion
        guard run BEFORE `python-docx` / `lxml` / `ET` ever parse an untrusted archive.
        """
        abs_path = os.path.abspath(path)
        if not os.path.isfile(abs_path):
            raise FileNotFoundError(f"Document file not found: {path}")
        fsize = os.path.getsize(abs_path)
        if fsize == 0:
            raise ValueError(f"Document file is empty (0 bytes): {path}")

        with open(abs_path, "rb") as fh:
            head = fh.read(8192)

        if head.startswith(cls._OLE2_MAGIC):
            if b"E\x00n\x00c\x00r\x00y\x00p\x00t\x00e\x00d\x00P\x00a\x00c\x00k\x00a\x00g\x00e" in head or b"EncryptedPackage" in head:
                raise ValueError(
                    "Password-protected/encrypted Word document detected (OLE2 EncryptedPackage); "
                    "decrypt in Word before importing."
                )
            raise ValueError(
                "Legacy binary Word document (OLE2 .doc/.dot) detected; use Universal Import "
                "or convert to .docx."
            )

        if not zipfile.is_zipfile(abs_path):
            raise ValueError(f"Invalid or corrupted OOXML/ODF archive (not a valid ZIP): {path}")

        with zipfile.ZipFile(abs_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > max_files:
                raise ValueError(
                    f"Zip-Bomb protection: archive contains {len(infos)} entries (limit: {max_files})."
                )
            names = {info.filename.replace("\\", "/") for info in infos}
            if required_member and required_member not in names:
                raise ValueError(
                    f"Malformed archive: required entry {required_member!r} missing from {os.path.basename(abs_path)!r}."
                )

            total_streamed = 0
            for info in infos:
                norm_name = info.filename.replace("\\", "/")
                unix_mode = (info.external_attr >> 16) & 0o170000
                if unix_mode == 0o120000:
                    raise ValueError(f"Zip-Slip protection: symlink entry {info.filename!r} rejected.")
                if (
                    "\x00" in norm_name
                    or norm_name.startswith("/")
                    or (len(norm_name) >= 2 and norm_name[1] == ":")
                    or any(p == ".." for p in norm_name.split("/"))
                ):
                    raise ValueError(f"Zip-Slip protection: unsafe member path {info.filename!r} rejected.")
                if info.file_size > max_member_bytes:
                    raise ValueError(
                        f"Zip-Bomb protection: archive member {info.filename!r} exceeds {max_member_bytes} bytes."
                    )

                is_xml_member = norm_name.lower().endswith((".xml", ".rels"))
                member_bytes = 0
                xml_chunks: List[bytes] = []
                with zf.open(info, "r") as src:
                    while True:
                        chunk = src.read(65536)
                        if not chunk:
                            break
                        member_bytes += len(chunk)
                        total_streamed += len(chunk)
                        if member_bytes > max_member_bytes:
                            raise ValueError(
                                f"Zip-Bomb protection: streamed member {info.filename!r} exceeded {max_member_bytes} bytes."
                            )
                        if total_streamed > max_total_bytes:
                            raise ValueError(
                                f"Zip-Bomb protection: total uncompressed archive size exceeded {max_total_bytes} bytes."
                            )
                        if is_xml_member:
                            xml_chunks.append(chunk)
                if is_xml_member and xml_chunks:
                    xml_raw = b"".join(xml_chunks)
                    if cls._XML_XXE_RE.search(xml_raw):
                        raise ValueError(
                            f"XML Entity Expansion / XXE protection: forbidden DOCTYPE/ENTITY declaration in {info.filename!r}."
                        )

    def import_docx(self, path: str, *, preserve_redlines: bool = True) -> str:
        """Import a `.docx` file after strict Zip-Bomb / Billion-Laughs validation."""
        self._validate_archive_safe_before_open(path, required_member="word/document.xml")
        content = DocxEngine.import_docx(path, preserve_redlines=preserve_redlines)
        meta = DocxEngine.extract_docx_comments_and_revisions(path)
        self._loading_document = True
        try:
            self._bound_binder_item_id = None
            self.loaded_review_metadata = meta
            self._margin_comments = [
                {
                    "id": str(c.get("id", idx)),
                    "author": str(c.get("author") or "Reviewer"),
                    "date": str(c.get("date") or ""),
                    "text": str(c.get("text") or ""),
                    "quoted_text": str(c.get("quoted_text") or c.get("anchor_text") or ""),
                    "resolved": False,
                    "replies": [],
                }
                for idx, c in enumerate(meta.get("comments", []))
            ]
            if meta.get("headers"):
                self.set_header_text(meta["headers"][0])
            if meta.get("footers"):
                self.set_footer_text(meta["footers"][0])
            if meta.get("page_margins_in"):
                self.set_page_margins(meta["page_margins_in"])
            self.set_text(content)
            self.current_filepath = path
            self.current_filename = os.path.basename(path)
            self.lbl_title.setText(f"<b>DOCX: {html.escape(self.current_filename)}</b>")
            self._is_dirty = False
            self.refresh_review_drawer()
        finally:
            self._loading_document = False
        return content

    def _open_docx(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Word Document", "", "Word Documents (*.docx *.doc);;All Files (*)"
        )
        if not path:
            return

        try:
            self.import_docx(path, preserve_redlines=True)
            if hasattr(self, "isVisible") and self.isVisible():
                QMessageBox.information(self, "Loaded", f"Loaded {self.current_filename} with full formatting!")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to open DOCX:\n{e}")

    def _save_docx(self):
        if self.current_filepath:
            self._write_docx(self.current_filepath)
        else:
            self._save_as_docx()

    def _save_as_docx(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Word Document", self.current_filename, "Word Documents (*.docx)"
        )
        if not path:
            return
        if not path.endswith(".docx"):
            path += ".docx"
        self._write_docx(path)

    def _collect_export_comments(self, md_text: str) -> Optional[List[Dict[str, Any]]]:
        """Collect unresolved structured margin comments not already embedded inline in `md_text`."""
        inline_texts = set()
        for m in re.finditer(r"\{>>(.*?)<<\}", md_text or "", re.DOTALL):
            inner = m.group(1).strip()
            if ":" in inner:
                inner = inner.split(":", 1)[1].strip()
            inline_texts.add(inner)
        for m in re.finditer(r"\[\^comment:\s*(.*?)\]", md_text or ""):
            inline_texts.add(m.group(1).strip())

        export_list: List[Dict[str, Any]] = []
        for c in getattr(self, "_margin_comments", []):
            if c.get("resolved"):
                continue
            base_txt = str(c.get("text") or "").strip()
            if not base_txt:
                continue
            replies = c.get("replies") or []
            if base_txt in inline_texts and not replies:
                continue
            full_txt = base_txt
            if replies:
                reply_chunks = [
                    f"[Reply — {r.get('author', 'Reviewer')}: {r.get('text', '')}]"
                    for r in replies
                    if str(r.get("text") or "").strip()
                ]
                if reply_chunks:
                    full_txt = f"{base_txt} " + " ".join(reply_chunks)
            export_list.append({
                "author": str(c.get("author") or "Reviewer"),
                "date": str(c.get("date") or ""),
                "text": full_txt,
                "anchor": str(c.get("quoted_text") or c.get("anchor") or ""),
            })
        return export_list or None

    def export_docx(
        self,
        target_path: str,
        *,
        title: Optional[str] = None,
        author: str = "Author",
    ) -> str:
        """
        Crash-safe atomic `.docx` export: writes into a same-directory temp file,
        fsyncs and verifies ZIP integrity (`word/document.xml`), then atomically
        replaces `target_path` + fsyncs parent directory so mid-write failures
        NEVER truncate or corrupt an existing `.docx`.
        """
        text = self.get_text()
        abs_target = os.path.abspath(target_path)
        target_dir = os.path.dirname(abs_target)
        os.makedirs(target_dir, exist_ok=True)
        doc_title = title or os.path.splitext(os.path.basename(abs_target))[0]
        extra_comments = self._collect_export_comments(text)

        fd, tmp_path = tempfile.mkstemp(prefix=".mw_docx_", suffix=".tmp.docx", dir=target_dir)
        os.close(fd)
        try:
            DocxEngine.export_docx(
                text,
                tmp_path,
                title=doc_title,
                author=author,
                comments=extra_comments,
                page_margins_in=self.get_page_margins(),
                header_text=self.get_header_text() or None,
                footer_text=self.get_footer_text() or None,
            )
            # Verify temp .docx integrity & fsync before atomically replacing target_path
            with zipfile.ZipFile(tmp_path, "r") as zchk:
                if zchk.testzip() is not None or "word/document.xml" not in zchk.namelist():
                    raise IOError("Staged .docx archive failed integrity verification before commit.")
            with open(tmp_path, "rb+") as fh:
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, abs_target)
            _fsync_directory(target_dir)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError as rm_exc:
                    log_suppressed(_logger, f"Failed removing staged temp docx {tmp_path!r}", rm_exc)
            raise

        self.current_filepath = abs_target
        # Detach from any previously bound Binder chapter so edits to this external standalone .docx
        # never emit document_edited back into the Binder.
        self._bound_binder_item_id = None
        self.current_filename = os.path.basename(abs_target)
        self.lbl_title.setText(f"<b>DOCX: {html.escape(self.current_filename)}</b>")
        self._is_dirty = False
        return abs_target

    def _write_docx(self, target_path: str):
        try:
            saved = self.export_docx(target_path)
            QMessageBox.information(self, "Saved", f"Document saved successfully to:\n{saved}")
        except Exception as e:
            QMessageBox.critical(self, "Save Error", f"Failed to save DOCX:\n{e}")

    def _import_binder(self):
        text = self.get_text().strip()
        if not text:
            QMessageBox.warning(self, "Empty", "No text in editor to import.")
            return
        title = self.current_filename.replace(".docx", "")
        self.import_to_binder_requested.emit(title, text)
        QMessageBox.information(self, "Imported", f"'{title}' has been added to your Binder manuscript!")

    def _set_font_family(self, font_name: str):
        self.set_font_family(font_name)

    def set_font_family(self, font_name: str) -> str:
        """Select a commercial-safe SIL OFL 1.1 / Office font family for the DOCX editor."""
        clean = str(font_name or "").strip() or "Calibri"
        try:
            self._font_family = clean
            if hasattr(self, "cb_font") and self.cb_font is not None:
                self.cb_font.blockSignals(True)
                self.cb_font.setCurrentText(clean)
                self.cb_font.blockSignals(False)
            if getattr(self, "_edit_mode", "Markdown Source") == "WYSIWYG Rich Text" and hasattr(self.editor, "setFontFamily"):
                self.editor.setFontFamily(clean)
            else:
                self._apply_editor_font()
        except Exception as exc:
            log_suppressed(_logger, "Could not set DOCX font family", exc)
        return self._font_family

    def get_font_family(self) -> str:
        return getattr(self, "_font_family", "Calibri")

    def _set_font_size(self, size_str: str):
        try:
            self.set_font_size(size_str)
        except ValueError as exc:
            log_suppressed(_logger, f"Ignored invalid DOCX font size {size_str!r}", exc)

    def set_font_size(self, size: Any) -> float:
        """Apply a standard (8-72 pt) or custom point size to the DOCX editor."""
        pt = parse_custom_font_size(size, min_pt=4.0, max_pt=200.0)
        self._font_size = pt
        if hasattr(self, "cb_font_size") and self.cb_font_size is not None:
            self.cb_font_size.blockSignals(True)
            self.cb_font_size.setCurrentText(format_font_size_label(pt))
            self.cb_font_size.blockSignals(False)
        try:
            if getattr(self, "_edit_mode", "Markdown Source") == "WYSIWYG Rich Text" and hasattr(self.editor, "setFontPointSize"):
                self.editor.setFontPointSize(float(self._font_size))
            else:
                self._apply_editor_font()
        except Exception as exc:
            log_suppressed(_logger, "Could not apply DOCX font size", exc)
        return self._font_size

    def get_font_size(self) -> float:
        return float(getattr(self, "_font_size", self.DEFAULT_FONT_SIZE))

    def insert_inline_code(self, code: Optional[str] = None) -> str:
        """Apply 10 pt monospace inline code formatting (WYSIWYG) or insert Markdown inline code span."""
        if self.is_wysiwyg_mode():
            fmt = QTextCharFormat()
            if hasattr(fmt, "setFontFamily"):
                fmt.setFontFamily("Consolas")
            elif hasattr(fmt, "setFontFamilies"):
                fmt.setFontFamilies(["Consolas", "JetBrains Mono", "Courier New"])
            fmt.setFontPointSize(float(CODE_BLOCK_FONT_SIZE_PT))
            fmt.setBackground(QColor("#f1f5f9"))
            if hasattr(self.editor, "mergeCurrentCharFormat"):
                self.editor.mergeCurrentCharFormat(fmt)
            cursor = self.editor.textCursor()
            raw = code if code is not None else (cursor.selectedText() if hasattr(cursor, "selectedText") and cursor.selectedText() else "code")
            esc = html.escape(str(raw))
            frag = (
                f'<code style="font-family: Consolas, \'JetBrains Mono\', monospace; '
                f'font-size: {CODE_BLOCK_FONT_SIZE_PT}pt; background-color: #f1f5f9;">{esc}</code>'
            )
            if hasattr(cursor, "insertHtml"):
                cursor.insertHtml(frag)
            else:
                cursor.insertText(str(raw))
            self._update_preview()
            return format_markdown_inline_code(str(raw))

        cursor = self.editor.textCursor()
        if code is not None:
            snippet = format_markdown_inline_code(code)
        else:
            sel = cursor.selectedText() if hasattr(cursor, "selectedText") else ""
            snippet = format_markdown_inline_code(sel or "code")
        cursor.insertText(snippet)
        if hasattr(self.editor, "setTextCursor"):
            self.editor.setTextCursor(cursor)
        self._update_preview()
        return snippet

    def open_code_block_dialog(
        self,
        *,
        default_language: str = "python",
        initial_code: str = "",
    ) -> CodeBlockDialog:
        """Instantiate a searchable 40-language CodeBlockDialog configured for DOCX."""
        return CodeBlockDialog(
            self,
            mode="docx",
            default_language=default_language,
            initial_code=initial_code,
        )

    def insert_code_block(
        self,
        language: Optional[str] = None,
        code: Optional[str] = None,
    ) -> str:
        """Insert a 10 pt monospace shaded code block preserving whitespace (opens 40-lang picker if `language` is None)."""
        chosen_lang = language
        chosen_code = code
        if chosen_lang is None:
            dlg = self.open_code_block_dialog(initial_code=chosen_code or "")
            if PYQT_AVAILABLE and hasattr(self, "isVisible") and self.isVisible():
                accepted_val = getattr(QDialog, "DialogCode", None)
                acc = accepted_val.Accepted if accepted_val is not None else 1
                if dlg.exec() != acc:
                    return ""
                chosen_lang = dlg.get_language()
                chosen_code = dlg.get_code()
            else:
                chosen_lang = dlg.get_language()
                chosen_code = chosen_code if chosen_code is not None else (dlg.get_code() or "# code")

        code_body = chosen_code if chosen_code is not None else "# code"
        block_md = format_markdown_code_block(code_body, chosen_lang)
        if self.is_wysiwyg_mode():
            esc_lang = html.escape(str(chosen_lang or ""))
            esc_code = html.escape(code_body)
            block_html = (
                f'<pre data-lang="{esc_lang}" style="font-family: Consolas, \'JetBrains Mono\', \'Courier New\', monospace; '
                f'font-size: {CODE_BLOCK_FONT_SIZE_PT}pt; line-height: 1.15; background-color: #f1f5f9; '
                f'border: 1px solid #cbd5e1; border-left: 3px solid #0284c7; padding: 10px 12px; white-space: pre;">'
                f'<code class="language-{esc_lang}">{esc_code}</code></pre><p></p>'
            )
            cursor = self.editor.textCursor()
            if hasattr(cursor, "insertHtml"):
                cursor.insertHtml(block_html)
            else:
                cursor.insertText(f"\n{block_md}\n")
        else:
            self.insert_text_at_cursor(f"\n{block_md}\n")
        self._update_preview()
        return block_md

    def open_symbol_picker(self, *, show_modal: bool = False) -> SymbolPickerDialog:
        """Open the unified 360+ 12-Category Symbol Picker wired to insert Unicode glyphs into DOCX."""
        dlg = SymbolPickerDialog(self, mode="docx")
        dlg.entry_selected.connect(self.insert_symbol)
        if show_modal and PYQT_AVAILABLE and hasattr(dlg, "exec"):
            dlg.exec()
        return dlg

    def insert_symbol(self, entry: Any) -> str:
        """Insert a `SymbolEntry` (or raw symbol string) as a Unicode glyph into the DOCX editor."""
        rendered = format_symbol_for_editor(entry, mode="docx")
        if rendered:
            self._insert_special_char(rendered)
        return rendered

    def _insert_table_grid(self, rows: int, cols: int):
        header_row = "| " + " | ".join(f"Header {c+1}" for c in range(cols)) + " |"
        sep_row = "| " + " | ".join(":---" for _ in range(cols)) + " |"
        data_rows = ["| " + " | ".join(f"Item {r+1},{c+1}" for c in range(cols)) + " |" for r in range(rows - 1)]
        tbl = "\n" + "\n".join([header_row, sep_row] + data_rows) + "\n"
        cursor = self.editor.textCursor()
        cursor.insertText(tbl)

    def _insert_link(self):
        cursor = self.editor.textCursor()
        sel = cursor.selectedText() or "Link Text"
        cursor.insertText(f"[{sel}](https://example.com)")

    def _insert_footnote(self):
        cursor = self.editor.textCursor()
        txt = self.get_text()
        # Scan highest existing [^N] marker so every insertion increments strictly by +1
        existing_nums = [int(n) for n in re.findall(r'\[\^([0-9]+)\]', txt)]
        next_num = (max(existing_nums) + 1) if existing_nums else 1
        cursor.insertText(f"[^{next_num}]")
        self.editor.append(f"\n[^{next_num}]: Footnote text here.")

    def _insert_citation(self):
        cursor = self.editor.textCursor()
        cursor.insertText("[@citation_key]")

    def _insert_special_char(self, char: str):
        cursor = self.editor.textCursor()
        cursor.insertText(char)

    def _show_special_characters_dialog(self):
        self.open_symbol_picker(show_modal=True)

    def _on_margin_changed(self, mode: str):
        label = str(mode or "").strip()
        if label in MARGIN_PRESETS_MM:
            self.set_page_margins_mm(MARGIN_PRESETS_MM[label])
            return
        quad = re.search(r"(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)\s*mm", label, re.IGNORECASE)
        if quad:
            self.set_page_margins_mm(tuple(float(quad.group(i)) for i in range(1, 5)))
            return
        single_mm = re.search(r"(\d+(?:\.\d+)?)\s*mm", label, re.IGNORECASE)
        if single_mm:
            self.set_page_margins_mm(float(single_mm.group(1)))
            return
        m = re.search(r"(\d+(?:\.\d+)?)", label)
        if m:
            val = float(m.group(1))
            self._page_margins_in = {"top": val, "right": val, "bottom": val, "left": val}
            self._page_margins_mm = normalize_margins_mm(val * 25.4)
        self._update_preview()

    def _on_language_changed(self, lang_tag: str):
        self._update_stats()

    def _show_word_count_dialog(self):
        txt = self.get_text()
        words = len(txt.split()) if txt else 0
        chars = len(txt)
        pages = max(1.0, words / 250.0) if words > 0 else 0.0
        paras = len([p for p in txt.split("\n\n") if p.strip()])
        lines = len(txt.splitlines())
        msg = (
            f"<b>Document Statistics:</b><br><br>"
            f"<b>Pages:</b> ~{pages:.1f} pages (Word standard)<br>"
            f"<b>Words:</b> {words:,}<br>"
            f"<b>Characters:</b> {chars:,}<br>"
            f"<b>Paragraphs:</b> {paras:,}<br>"
            f"<b>Lines:</b> {lines:,}<br>"
            f"<b>Proofing Language:</b> {self.cb_languages.currentText() if hasattr(self, 'cb_languages') else 'English'}"
        )
        if hasattr(self, "isVisible") and self.isVisible():
            QMessageBox.information(self, "Word Count & Proofing", msg)

    def export_odt(
        self,
        output_path: str,
        *,
        title: Optional[str] = None,
        author: str = "",
        base_dir: Optional[str] = None,
    ) -> str:
        """Export current document to a native OASIS ODF 1.2 `.odt` file via `OdtExporter`."""
        doc_title = title or os.path.splitext(self.current_filename)[0] or "Document"
        return OdtExporter.export_odt(
            self.get_text(),
            output_path,
            title=doc_title,
            author=author,
            base_dir=base_dir,
        )

    def import_odt(self, odt_path: str) -> str:
        """Import an OASIS ODF 1.2 `.odt` file after strict Zip-Bomb / Billion-Laughs validation."""
        self._validate_archive_safe_before_open(odt_path, required_member="content.xml")
        content = OdtExporter.import_odt(odt_path)
        self._loading_document = True
        try:
            self._bound_binder_item_id = None
            self._margin_comments = []
            self.set_text(content)
            self.current_filepath = odt_path
            self.current_filename = os.path.basename(odt_path)
            self.lbl_title.setText(f"<b>ODT: {html.escape(self.current_filename)}</b>")
            self._is_dirty = False
            self.refresh_review_drawer()
        finally:
            self._loading_document = False
        return content

    def _open_odt(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open LibreOffice OpenDocument", "", "ODF Text (*.odt);;All Files (*)"
        )
        if not path:
            return
        try:
            self.import_odt(path)
            if hasattr(self, "isVisible") and self.isVisible():
                QMessageBox.information(self, "Loaded", f"Loaded {self.current_filename} cleanly!")
        except Exception as e:
            QMessageBox.critical(self, "Import Error", f"Failed to open .odt:\n{e}")

    def _export_odt(self):
        default_name = self.current_filename.rsplit(".", 1)[0] + ".odt"
        path, _ = QFileDialog.getSaveFileName(self, "Export LibreOffice Document", default_name, "ODF Text (*.odt)")
        if not path:
            return
        if not path.endswith(".odt"):
            path += ".odt"
        try:
            saved = self.export_odt(path)
            QMessageBox.information(self, "Exported", f"Successfully exported LibreOffice Writer document to:\n{saved}")
        except Exception as e:
            QMessageBox.critical(self, "Export Error", f"Failed to export .odt:\n{e}")

    def _export_rtf(self):
        default_name = self.current_filename.rsplit(".", 1)[0] + ".rtf"
        path, _ = QFileDialog.getSaveFileName(self, "Export Rich Text Document", default_name, "Rich Text Format (*.rtf)")
        if not path:
            return
        if not path.endswith(".rtf"):
            path += ".rtf"
        try:
            saved = DocxEngine.export_rtf(self.get_text(), path, title=self.current_filename.replace(".docx", ""))
            QMessageBox.information(self, "Exported", f"Successfully exported RTF document to:\n{saved}")
        except Exception as e:
            QMessageBox.critical(self, "Export Error", f"Failed to export .rtf:\n{e}")

    def _insert_toc(self):
        toc = DocxEngine.generate_toc(self.get_text(), max_depth=3, dot_leader=True)
        cursor = self.editor.textCursor()
        cursor.insertText(toc + "\n")

    def _insert_bookmark(self):
        cursor = self.editor.textCursor()
        cursor.insertText("{#section-bookmark}")

    def _insert_crossref(self):
        cursor = self.editor.textCursor()
        cursor.insertText("[See Section](#section-bookmark)")

    def _on_columns_changed(self, col_text: str):
        if "2" in col_text:
            self._wrap_selection("\n::: columns 2\n", "\n:::\n")
        elif "3" in col_text:
            self._wrap_selection("\n::: columns 3\n", "\n:::\n")

    def _toggle_find_replace(self):
        if self._uses_shared_find_bar and hasattr(self.find_bar, "open_find"):
            if hasattr(self.find_bar, "isVisible") and self.find_bar.isVisible() and hasattr(self.find_bar, "close_bar"):
                self.find_bar.close_bar()
            else:
                self.find_bar.open_find(show_replace=True)
            return
        vis = not self.find_bar.isVisible()
        self.find_bar.setVisible(vis)
        if vis and hasattr(self, "find_input") and hasattr(self.find_input, "setFocus"):
            self.find_input.setFocus()

    def _find_next(self):
        if self._uses_shared_find_bar and hasattr(self.find_bar, "find_next"):
            return self.find_bar.find_next()
        query = self.find_input.text() if hasattr(self.find_input, "text") else ""
        if not query:
            return
        txt = self.get_text()
        flags = 0 if self.cb_case.isChecked() else re.IGNORECASE
        pat = query if self.cb_regex.isChecked() else re.escape(query)
        if self.cb_whole.isChecked():
            pat = rf"\b{pat}\b"
        matches = list(re.finditer(pat, txt, flags=flags))
        count = len(matches)
        self.lbl_find_status.setText(f"{count} match{'es' if count != 1 else ''} found")

    def _do_replace(self):
        if self._uses_shared_find_bar and hasattr(self.find_bar, "replace_one"):
            return self.find_bar.replace_one()
        query = self.find_input.text() if hasattr(self.find_input, "text") else ""
        rep = self.replace_input.text() if hasattr(self.replace_input, "text") else ""
        if not query:
            return
        txt = self.get_text()
        flags = 0 if self.cb_case.isChecked() else re.IGNORECASE
        pat = query if self.cb_regex.isChecked() else re.escape(query)
        if self.cb_whole.isChecked():
            pat = rf"\b{pat}\b"
        new_txt, count = re.subn(pat, rep, txt, count=1, flags=flags)
        if count > 0:
            self.set_text(new_txt)
            self.lbl_find_status.setText("1 match replaced")

    def _do_replace_all(self):
        if self._uses_shared_find_bar and hasattr(self.find_bar, "replace_all"):
            return self.find_bar.replace_all()
        query = self.find_input.text() if hasattr(self.find_input, "text") else ""
        rep = self.replace_input.text() if hasattr(self.replace_input, "text") else ""
        if not query:
            return
        txt = self.get_text()
        case = self.cb_case.isChecked() if hasattr(self.cb_case, "isChecked") else False
        word = self.cb_whole.isChecked() if hasattr(self.cb_whole, "isChecked") else False
        regex = self.cb_regex.isChecked() if hasattr(self.cb_regex, "isChecked") else False
        new_txt, count = DocxEngine.find_and_replace(txt, query, rep, match_case=case, whole_word=word, is_regex=regex)
        self.set_text(new_txt)
        self.lbl_find_status.setText(f"Replaced {count} occurrence{'s' if count != 1 else ''}")

    # -------------------------------------------------------------------------
    # Track Changes, Redlines & Margin Comments Review Drawer + Mail Merge
    # -------------------------------------------------------------------------
    def is_track_changes_enabled(self) -> bool:
        return bool(getattr(self, "_track_changes_enabled", False))

    def set_track_changes_enabled(self, enabled: bool) -> bool:
        """Toggle Track Changes mode on/off, updating ribbon visuals and Review Drawer visibility."""
        self._track_changes_enabled = bool(enabled)
        if hasattr(self, "btn_track_changes"):
            self.btn_track_changes.blockSignals(True)
            self.btn_track_changes.setChecked(self._track_changes_enabled)
            self.btn_track_changes.setText(
                "⚡ Track Changes: ON" if self._track_changes_enabled else "⚡ Track Changes"
            )
            self.btn_track_changes.blockSignals(False)
            rv = _review_theme_colors(getattr(self, "_theme_mode", "dark" if self._is_dark_theme else "light"))
            if self._track_changes_enabled:
                self.btn_track_changes.setStyleSheet(
                    f"background-color: {rv['drawer_ins_bg']}; color: {rv['drawer_ins_fg']}; "
                    f"border: 1px solid {rv['ins_border']}; font-weight: 600; border-radius: 5px; padding: 3px 8px;"
                )
            else:
                self.btn_track_changes.setStyleSheet("")
        if self._track_changes_enabled:
            self.toggle_review_drawer(True)
        return self._track_changes_enabled

    def toggle_review_drawer(self, visible: Optional[bool] = None) -> bool:
        """Show or hide the Redlines & Margin Comments Review Drawer."""
        target = (not getattr(self, "_review_drawer_visible", False)) if visible is None else bool(visible)
        self._review_drawer_visible = target
        if hasattr(self, "review_drawer"):
            self.review_drawer.setVisible(target)
        if hasattr(self, "splitter"):
            self.splitter.setSizes([520, 520, 280] if target else [600, 600, 0])
        if target:
            self.refresh_review_drawer()
        return self._review_drawer_visible

    def get_tracked_changes(self) -> List[Dict[str, Any]]:
        """Return all CriticMarkup redlines (`{++ins++}`, `{--del--}`, `{~~old~>new~~}`) in current text."""
        return list_tracked_changes(self.get_text())

    def get_margin_comments(self) -> List[Dict[str, Any]]:
        """Return combined list of structured margin comments + inline `{>>...<<}` / `[^comment: ...]` annotations."""
        combined: List[Dict[str, Any]] = [dict(c) for c in getattr(self, "_margin_comments", [])]
        seen = {
            (str(c.get("author", "")).strip().lower(), str(c.get("text", "")).strip())
            for c in combined
        }
        txt = self.get_text()
        for m in re.finditer(r"\{>>(.*?)<<\}", txt or "", re.DOTALL):
            raw = m.group(1).strip()
            if ":" in raw and not raw.lower().startswith(("http", "https")):
                c_auth, c_txt = [part.strip() for part in raw.split(":", 1)]
            else:
                c_auth, c_txt = "Reviewer", raw
            key = (c_auth.lower(), c_txt)
            if c_txt and key not in seen:
                seen.add(key)
                combined.append({
                    "id": f"inline_{len(combined)}",
                    "author": c_auth,
                    "date": "",
                    "text": c_txt,
                    "quoted_text": "",
                    "resolved": False,
                    "replies": [],
                    "inline": True,
                })
        for m in re.finditer(r"\[\^comment:\s*(.*?)\]", txt or ""):
            c_txt = m.group(1).strip()
            key = ("reviewer", c_txt)
            if c_txt and key not in seen:
                seen.add(key)
                combined.append({
                    "id": f"inline_{len(combined)}",
                    "author": "Reviewer",
                    "date": "",
                    "text": c_txt,
                    "quoted_text": "",
                    "resolved": False,
                    "replies": [],
                    "inline": True,
                })
        return combined

    def refresh_review_drawer(self) -> Dict[str, int]:
        """Refresh the Redlines & Margin Comments Review Drawer lists and status counters."""
        changes = self.get_tracked_changes()
        comments = self.get_margin_comments()

        if hasattr(self, "changes_list"):
            self.changes_list.clear()
            for ch in changes:
                tag = {"ins": "[+INS]", "del": "[-DEL]", "sub": "[~SUB]"}.get(ch["type"], "[CHG]")
                snippet = (ch["text"] or "").replace("\n", " ")[:48]
                self.changes_list.addItem(f"{tag} L{ch['line']}: {snippet}")

        if hasattr(self, "comments_list"):
            self.comments_list.clear()
            for c in comments:
                status_tag = "[Resolved]" if c.get("resolved") else "[Open]"
                n_rep = len(c.get("replies") or [])
                rep_tag = f" ({n_rep} repl{'y' if n_rep == 1 else 'ies'})" if n_rep else ""
                quote_bit = f' on "{c["quoted_text"][:22]}"' if c.get("quoted_text") else ""
                body_snip = str(c.get("text") or "").replace("\n", " ")[:52]
                self.comments_list.addItem(f"{status_tag} {c.get('author', 'Reviewer')}{quote_bit}: {body_snip}{rep_tag}")

        n_ch = len(changes)
        n_cm = len(comments)
        if hasattr(self, "lbl_review_drawer_summary"):
            self.lbl_review_drawer_summary.setText(f"{n_ch} change{'s' if n_ch != 1 else ''} | {n_cm} comment{'s' if n_cm != 1 else ''}")
        if hasattr(self, "lbl_review_badge"):
            self.lbl_review_badge.setText(f"Review: {n_cm}c / {n_ch}r")
        return {"changes": n_ch, "comments": n_cm}

    def mark_selection_insertion(self, fallback_text: str = "added text") -> str:
        """Wrap current selection (or insert fallback) as a tracked insertion `{++...++}`."""
        cursor = self.editor.textCursor()
        sel = cursor.selectedText()
        payload = f"{{++{sel or fallback_text}++}}"
        cursor.insertText(payload)
        self._update_preview()
        self.refresh_review_drawer()
        return payload

    def mark_selection_deletion(self, fallback_text: str = "deleted text") -> str:
        """Wrap current selection (or insert fallback) as a tracked deletion `{--...--}`."""
        cursor = self.editor.textCursor()
        sel = cursor.selectedText()
        payload = f"{{--{sel or fallback_text}--}}"
        cursor.insertText(payload)
        self._update_preview()
        self.refresh_review_drawer()
        return payload

    def mark_selection_substitution(self, old_text: str, new_text: str) -> str:
        """Insert a CriticMarkup substitution `{~~old~>new~~}` at the active cursor."""
        payload = f"{{~~{old_text}~>{new_text}~~}}"
        cursor = self.editor.textCursor()
        cursor.insertText(payload)
        self._update_preview()
        self.refresh_review_drawer()
        return payload

    def accept_change_at(self, index: int) -> str:
        """Accept ONLY the tracked change at 0-based `index` and refresh preview & drawer."""
        updated = resolve_change_at(self.get_text(), index, accept=True)
        self.set_text(updated)
        self.refresh_review_drawer()
        bound_id = getattr(self, "_bound_binder_item_id", None)
        if bound_id and not getattr(self, "current_filepath", None):
            self.document_edited.emit(bound_id, self._extract_clean_markdown(updated))
        return updated

    def reject_change_at(self, index: int) -> str:
        """Reject ONLY the tracked change at 0-based `index` and refresh preview & drawer."""
        updated = resolve_change_at(self.get_text(), index, accept=False)
        self.set_text(updated)
        self.refresh_review_drawer()
        bound_id = getattr(self, "_bound_binder_item_id", None)
        if bound_id and not getattr(self, "current_filepath", None):
            self.document_edited.emit(bound_id, self._extract_clean_markdown(updated))
        return updated

    def accept_all_tracked_changes(self) -> str:
        """Accept all tracked insertions, deletions, and substitutions in the editor."""
        updated = accept_all_changes(self.get_text())
        self.set_text(updated)
        self.refresh_review_drawer()
        bound_id = getattr(self, "_bound_binder_item_id", None)
        if bound_id and not getattr(self, "current_filepath", None):
            self.document_edited.emit(bound_id, self._extract_clean_markdown(updated))
        return updated

    def reject_all_tracked_changes(self) -> str:
        """Reject all tracked changes in the editor, restoring original prose."""
        updated = reject_all_changes(self.get_text())
        self.set_text(updated)
        self.refresh_review_drawer()
        bound_id = getattr(self, "_bound_binder_item_id", None)
        if bound_id and not getattr(self, "current_filepath", None):
            self.document_edited.emit(bound_id, self._extract_clean_markdown(updated))
        return updated

    def _accept_selected_change(self) -> None:
        if not hasattr(self, "changes_list"):
            return
        row = self.changes_list.currentRow()
        if row < 0 and self.changes_list.count() > 0:
            row = 0
        if row >= 0:
            try:
                self.accept_change_at(row)
            except IndexError as exc:
                log_suppressed(_logger, "Tracked change index out of bounds on accept", exc)

    def _reject_selected_change(self) -> None:
        if not hasattr(self, "changes_list"):
            return
        row = self.changes_list.currentRow()
        if row < 0 and self.changes_list.count() > 0:
            row = 0
        if row >= 0:
            try:
                self.reject_change_at(row)
            except IndexError as exc:
                log_suppressed(_logger, "Tracked change index out of bounds on reject", exc)

    def add_margin_comment(
        self,
        text: str,
        author: str = "Reviewer",
        quoted_text: str = "",
        insert_inline: bool = False,
    ) -> Dict[str, Any]:
        """Add a threaded margin comment synced to `word/comments.xml` on `.docx` export."""
        clean_txt = str(text or "").strip()
        clean_author = str(author or "Reviewer").strip() or "Reviewer"
        now_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        entry = {
            "id": str(len(self._margin_comments)),
            "author": clean_author,
            "date": now_iso,
            "text": clean_txt,
            "quoted_text": str(quoted_text or "").strip(),
            "resolved": False,
            "replies": [],
        }
        self._margin_comments.append(entry)
        if insert_inline and clean_txt:
            cursor = self.editor.textCursor()
            cursor.insertText(f" {{>>{clean_author}: {clean_txt}<<}} ")
        self.refresh_review_drawer()
        self._update_preview()
        return entry

    def reply_to_comment(self, index: int, text: str, author: str = "Reviewer") -> Dict[str, Any]:
        """Append a threaded reply to margin comment at `index`."""
        if index < 0 or index >= len(self._margin_comments):
            raise IndexError(f"Margin comment index {index} out of range.")
        now_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        reply = {
            "author": str(author or "Reviewer").strip() or "Reviewer",
            "text": str(text or "").strip(),
            "date": now_iso,
        }
        self._margin_comments[index].setdefault("replies", []).append(reply)
        self.refresh_review_drawer()
        return self._margin_comments[index]

    def resolve_comment(self, index: int, resolved: Optional[bool] = True) -> Dict[str, Any]:
        """Mark (or toggle) a margin comment as resolved."""
        if index < 0 or index >= len(self._margin_comments):
            raise IndexError(f"Margin comment index {index} out of range.")
        cur = bool(self._margin_comments[index].get("resolved", False))
        self._margin_comments[index]["resolved"] = (not cur) if resolved is None else bool(resolved)
        self.refresh_review_drawer()
        return self._margin_comments[index]

    def _on_drawer_add_comment(self) -> None:
        author = self.ed_comment_author.text().strip() if hasattr(self, "ed_comment_author") else "Reviewer"
        text = self.ed_comment_text.text().strip() if hasattr(self, "ed_comment_text") else ""
        if not text:
            return
        cursor = self.editor.textCursor()
        quoted = cursor.selectedText().strip() if hasattr(cursor, "selectedText") else ""
        self.add_margin_comment(text, author=author or "Reviewer", quoted_text=quoted, insert_inline=False)
        if hasattr(self, "ed_comment_text"):
            self.ed_comment_text.setText("")

    def _on_drawer_reply_comment(self) -> None:
        if not hasattr(self, "comments_list"):
            return
        row = self.comments_list.currentRow()
        if row < 0 and self._margin_comments:
            row = 0
        text = self.ed_comment_text.text().strip() if hasattr(self, "ed_comment_text") else ""
        author = self.ed_comment_author.text().strip() if hasattr(self, "ed_comment_author") else "Reviewer"
        if text and 0 <= row < len(self._margin_comments):
            self.reply_to_comment(row, text, author=author or "Reviewer")
            if hasattr(self, "ed_comment_text"):
                self.ed_comment_text.setText("")

    def _on_drawer_resolve_comment(self) -> None:
        if not hasattr(self, "comments_list"):
            return
        row = self.comments_list.currentRow()
        if row < 0 and self._margin_comments:
            row = 0
        if 0 <= row < len(self._margin_comments):
            self.resolve_comment(row, resolved=None)

    def _toggle_track_changes(self, checked: Optional[bool] = None):
        target = (not self._track_changes_enabled) if checked is None else bool(checked)
        self.set_track_changes_enabled(target)

    def _accept_track_changes(self):
        self.accept_all_tracked_changes()
        if hasattr(self, "isVisible") and self.isVisible():
            QMessageBox.information(self, "Track Changes", "All tracked insertions accepted and deletions removed.")

    def _reject_track_changes(self):
        self.reject_all_tracked_changes()
        if hasattr(self, "isVisible") and self.isVisible():
            QMessageBox.information(self, "Track Changes", "All tracked changes reverted.")

    def _insert_comment(self):
        author = self.ed_comment_author.text().strip() if hasattr(self, "ed_comment_author") else "Reviewer"
        self.add_margin_comment("Reviewer feedback here", author=author or "Reviewer", insert_inline=True)
        self.toggle_review_drawer(True)

    def _insert_merge_field_placeholder(self) -> str:
        field_name = self.ed_merge_field.text().strip() if hasattr(self, "ed_merge_field") else ""
        field_name = re.sub(r"[^A-Za-z0-9_]", "", field_name) or "Field"
        token = f"{{{{{field_name}}}}}"
        self.insert_text_at_cursor(token)
        return token

    def open_mail_merge_dialog(
        self,
        records: Optional[List[Dict[str, Any]]] = None,
    ) -> MailMergeDialog:
        """Create and return a themed `MailMergeDialog` initialized with the active document template."""
        dlg = MailMergeDialog(
            template_md=self.get_text(),
            records=records,
            parent=self,
            dark=self._is_dark_theme,
            mode=getattr(self, "_theme_mode", None),
        )
        return dlg

    def _open_mail_merge_modal(self) -> None:
        dlg = self.open_mail_merge_dialog()
        if hasattr(dlg, "exec"):
            dlg.exec()

    def _show_readability_dialog(self):
        stats = DocxEngine.calculate_readability(self.get_text())
        ease = stats["flesch_reading_ease"]
        grade = stats["flesch_kincaid_grade"]
        fog = stats["gunning_fog"]
        r_time = stats["reading_time_min"]
        s_time = stats["speaking_time_min"]

        ease_desc = "Very Easy" if ease >= 80 else ("Standard" if ease >= 60 else ("Difficult" if ease >= 30 else "Very Difficult"))
        msg = (
            f"<b>Document Readability & Diagnostics</b><br><br>"
            f"• <b>Flesch Reading Ease:</b> {ease} ({ease_desc})<br>"
            f"• <b>Flesch-Kincaid Grade:</b> Grade {grade}<br>"
            f"• <b>Gunning Fog Index:</b> {fog}<br>"
            f"• <b>Estimated Reading Time:</b> ~{r_time} min (@ 200 wpm)<br>"
            f"• <b>Estimated Speaking Time:</b> ~{s_time} min (@ 130 wpm)<br><br>"
            f"<b>Metrics:</b><br>"
            f"• Words: {stats.get('words', 0):,} | Sentences: {stats.get('sentences', 0):,}<br>"
            f"• Avg Words/Sentence: {stats.get('avg_words_per_sentence', 0.0)}<br>"
            f"• Syllables: {stats.get('syllables', 0):,} | Complex Words: {stats.get('complex_words', 0):,}<br>"
            f"• Characters: {stats.get('characters', 0):,} (without spaces: {stats.get('characters_no_spaces', 0):,})"
        )
        if hasattr(self, "isVisible") and self.isVisible():
            QMessageBox.information(self, "Readability Inspector", msg)


DocxEditor = DocxEditorTab

