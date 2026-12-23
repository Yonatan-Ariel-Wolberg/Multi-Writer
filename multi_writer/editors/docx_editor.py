"""
Multi-Writer — Microsoft Word (.docx) Rich Editor & Paginated Preview
======================================================================
Module:       multi_writer.editors.docx_editor
Layer:        Editors
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (os, re, html); optional PySide6 via qt_compat; docx_export; entity_bible

Purpose:
    Provides a ribbon-equipped Microsoft Word (.docx) authoring tab with
    paginated paper preview, bidirectional `.docx` import/export, track-changes
    formatting, footnotes, tables, and local readability diagnostics.

Key Invariants & Design Notes:
    - Uses `multi_writer.ui.qt_compat` (PySide6-first LGPLv3) with complete
      headless widget stubs so document actions, readability dialogs, and
      footnote numbering run identically without a display server.
    - Computes next footnote indices via `max(existing) + 1` (strictly +1 per
      insert) and safely handles empty documents in readability statistics.
"""

import os
import re
import html
from html.parser import HTMLParser
from typing import Optional, Dict, Any, List

from ..export.docx_export import DocxEngine
from ..core.entity_bible import LocalSystemLanguageManager
from ..core.logging_utils import get_logger, log_suppressed
from ..core.template_library import FigureTemplateGallery, TableTemplateGallery
from ..ui.theme import get_theme_tokens, normalize_theme_mode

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
            self._size = int(pt)

        def pointSize(self):
            return self._size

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

    QWidget = _DummyWidget
    QVBoxLayout = _DummyWidget
    QHBoxLayout = _DummyWidget
    QPushButton = _DummyWidget
    QLabel = _DummyWidget
    QTextEdit = _DummyWidget
    QSplitter = _DummyWidget
    QComboBox = _DummyWidget
    class QFileDialog(_DummyWidget):
        @staticmethod
        def getOpenFileName(*a, **k): return "", ""

        @staticmethod
        def getSaveFileName(*a, **k): return "", ""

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
        if self._span_stack and self._span_stack[-1][0] in ("comment", "bookmark"):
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
            # Parse review comment / bookmark spans cleanly before Qt inline CSS formatting
            compact_style = style.replace(" ", "")
            is_comment_span = (
                "mw-comment" in cls_name
                or "data-mw-comment" in attr_map
                or ("#fef3c7" in compact_style and "#92400e" in compact_style)
                or "rgb(254,243,199)" in compact_style
            )
            is_bookmark_span = (
                "mw-bookmark" in cls_name
                or "data-mw-bookmark" in attr_map
                or "#6366f1" in compact_style
                or "rgb(99,102,241)" in compact_style
            )
            if is_comment_span:
                self._span_stack.append(("comment", "", []))
                return
            if is_bookmark_span:
                self._span_stack.append(("bookmark", attr_map.get("id", "").strip(), []))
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
                if kind == "comment":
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
    return (
        '<html><head><meta charset="utf-8"><style>'
        f'body {{ font-family: "Calibri", "Segoe UI", Arial, sans-serif; font-size: 11pt; color: {body_fg}; background-color: {body_bg}; line-height: 1.5; }}'
        f'h1 {{ font-family: "Georgia", serif; font-size: 20pt; color: {h1_fg}; font-weight: 600; }}'
        f'h2 {{ font-family: "Georgia", serif; font-size: 16pt; color: {h2_fg}; font-weight: 600; }}'
        f'h3 {{ font-family: "Georgia", serif; font-size: 13pt; color: {h3_fg}; font-weight: 600; }}'
        'blockquote { margin-left: 24px; color: #475569; font-style: italic; }'
        'table { border-collapse: collapse; width: 100%; }'
        'th, td { border: 1px solid #cbd5e1; padding: 6px 8px; }'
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
            font-family: "Consolas", monospace;
            background: #f1f5f9;
            padding: 2px 4px;
            border-radius: 3px;
            font-size: 9.5pt;
        }}
        pre {{
            background: #f8fafc;
            border: 1px solid #e2e8f0;
            padding: 10px;
            border-radius: 4px;
            font-family: "Consolas", monospace;
            font-size: 9.5pt;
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
                out.append(cls._render_html_table(table_rows))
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
                out.append(f"<li>{cls._format_inline(s[2:])}</li>")
                continue
            elif in_ul:
                in_ul = False
                out.append("</ul>")

            if re.match(r'^\d+\.\s', s):
                if not in_ol:
                    in_ol = True
                    out.append("<ol>")
                item_txt = re.sub(r'^\d+\.\s', '', s)
                out.append(f"<li>{cls._format_inline(item_txt)}</li>")
                continue
            elif in_ol:
                in_ol = False
                out.append("</ol>")

            # Headings
            if s.startswith("### "):
                out.append(f"<h3>{cls._format_inline(s[4:])}</h3>")
            elif s.startswith("## "):
                out.append(f"<h2>{cls._format_inline(s[3:])}</h2>")
            elif s.startswith("# "):
                out.append(f"<h1>{cls._format_inline(s[2:])}</h1>")
            elif s.startswith("> "):
                out.append(f"<blockquote>{cls._format_inline(s[2:])}</blockquote>")
            elif s:
                out.append(f"<p>{cls._format_inline(s)}</p>")

        if in_code:
            out.append(_render_code_html(code_buf, code_lang))
        if in_table and table_rows:
            out.append(cls._render_html_table(table_rows))
        if in_ul:
            out.append("</ul>")
        if in_ol:
            out.append("</ol>")

        return "\n".join(out)

    @classmethod
    def _render_html_table(cls, rows: List[str]) -> str:
        if not rows:
            return ""
        html_tbl = ["<table>"]
        is_first = True
        for r in rows:
            cells = [c.strip() for c in r.split("|")[1:-1]]
            if all(set(c).issubset({'-', ':', ' '}) for c in cells):
                continue  # Divider line
            tag = "th" if is_first else "td"
            row_html = "".join(f"<{tag}>{cls._format_inline(c)}</{tag}>" for c in cells)
            html_tbl.append(f"<tr>{row_html}</tr>")
            is_first = False
        html_tbl.append("</table>")
        return "\n".join(html_tbl)

    @classmethod
    def _format_inline(cls, text: str) -> str:
        s = html.escape(text)
        # Protect inline code, math, comments, and bookmarks BEFORE inline Markdown regexes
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
        # Review comments [^comment: text] with machine-readable class/data attrs for lossless WYSIWYG round-trip
        s = re.sub(
            r'\[\^comment:\s*(.*?)\]',
            lambda m: _stash(
                '<span class="mw-comment" data-mw-comment="1" '
                'style="background-color: #fef3c7; color: #92400e; border: 1px solid #fde68a; '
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
        # Track changes additions {++text++}
        s = re.sub(r'\{\+\+(.*?)\+\+\}', r'<ins style="background-color: #dcfce7; color: #166534; text-decoration: underline; padding: 1px 3px; border-radius: 2px;">\1</ins>', s)
        # Track changes deletions {--text--}
        s = re.sub(r'\{--(.*?)--\}', r'<del style="background-color: #fee2e2; color: #991b1b; text-decoration: line-through; padding: 1px 3px; border-radius: 2px;">\1</del>', s)

        for idx, frag in enumerate(protected):
            s = s.replace(f"\uE000MWWPINL{idx}\uE001", frag)
        return s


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
    MAX_FONT_SIZE = 28

    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_filepath: Optional[str] = None
        self.current_filename: str = "Document.docx"
        self._bound_binder_item_id: Optional[str] = None
        self._loading_document: bool = False
        self._is_dirty: bool = False
        self._is_dark_theme: bool = True
        self._font_family: str = "Calibri"
        self._font_size: int = self.DEFAULT_FONT_SIZE
        self._uses_shared_find_bar: bool = False
        self._edit_mode: str = "Markdown Source"
        self._page_margins_in: Dict[str, float] = {"top": 1.0, "right": 1.0, "bottom": 1.0, "left": 1.0}
        self._header_text: str = ""
        self._footer_text: str = ""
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

        btn_odt = QPushButton("📄 .odt")
        btn_odt.setToolTip("Export as LibreOffice Writer OpenDocument Text")
        btn_odt.clicked.connect(self._export_odt)
        file_ribbon.addWidget(btn_odt)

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

        # Font Family & Size
        self.cb_font = QComboBox()
        self.cb_font.addItems(["Calibri", "Aptos", "Arial", "Times New Roman", "Georgia", "Garamond", "Consolas"])
        self.cb_font.currentTextChanged.connect(self._set_font_family)
        home_layout.addWidget(self.cb_font)

        self.cb_font_size = QComboBox()
        self.cb_font_size.addItems(["9 pt", "10 pt", "11 pt", "12 pt", "14 pt", "16 pt", "18 pt", "24 pt", "32 pt"])
        self.cb_font_size.setCurrentText("11 pt")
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
        self.cb_page_size.addItems(["Letter (8.5 x 11 in)", "A4 (210 x 297 mm)", "Legal (8.5 x 14 in)"])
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

        btn_track = QPushButton("⚡ Track Changes")
        btn_track.setToolTip("Toggle Track Changes Mode")
        btn_track.clicked.connect(self._toggle_track_changes)
        review_layout.addWidget(btn_track)

        btn_accept = QPushButton("✓ Accept")
        btn_accept.setToolTip("Accept all tracked changes")
        btn_accept.clicked.connect(self._accept_track_changes)
        review_layout.addWidget(btn_accept)

        btn_reject = QPushButton("✗ Reject")
        btn_reject.setToolTip("Reject all tracked changes")
        btn_reject.clicked.connect(self._reject_track_changes)
        review_layout.addWidget(btn_reject)

        btn_comment = QPushButton("💬 Comment")
        btn_comment.setToolTip("Insert Reviewer Comment")
        btn_comment.clicked.connect(self._insert_comment)
        review_layout.addWidget(btn_comment)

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

        ps_layout.addWidget(QLabel("Margins:"))
        self.cb_bar_margins = QComboBox()
        self.cb_bar_margins.addItems([
            "Normal (1.0 in)", "Narrow (0.5 in)", "Moderate (0.75 in)", "Academic (1.25 in)", "Wide (1.5 in)"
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

        # 3. Main Workspace Splitter
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.editor)

        # Right: Live Paginated Word Preview
        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        self.splitter.addWidget(self.preview)

        self.splitter.setSizes([600, 600])
        self._main_layout.addWidget(self.splitter)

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
            self.editor.setFont(QFont(self._font_family, self._font_size))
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
        self.status_bar_widget.setStyleSheet(
            f"QWidget#DocxStatsBar {{ background-color: {bar_bg}; border-top: 1px solid {bar_border}; }}"
        )
        self.lbl_stats.setStyleSheet(f"color: {muted_fg}; font-size: 11px; background: transparent;")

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
        self._font_size = min(self.MAX_FONT_SIZE, self._font_size + max(1, int(step)))
        self._apply_editor_font()
        return self._font_size

    def zoom_out(self, step: int = 1) -> int:
        self._font_size = max(self.MIN_FONT_SIZE, self._font_size - max(1, int(step)))
        self._apply_editor_font()
        return self._font_size

    def zoom_reset(self) -> int:
        self._font_size = self.DEFAULT_FONT_SIZE
        self._apply_editor_font()
        return self._font_size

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

    def _on_view_changed(self, mode: str):
        if "Split" in mode:
            self.editor.setVisible(True)
            self.preview.setVisible(True)
            self.splitter.setSizes([600, 600])
        elif "Editor" in mode:
            self.editor.setVisible(True)
            self.preview.setVisible(False)
        elif "Preview" in mode:
            self.editor.setVisible(False)
            self.preview.setVisible(True)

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

    def _open_docx(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Word Document", "", "Word Documents (*.docx *.doc);;All Files (*)"
        )
        if not path:
            return

        try:
            content = DocxEngine.import_docx(path)
            meta = DocxEngine.extract_docx_comments_and_revisions(path)
            self._loading_document = True
            try:
                self._bound_binder_item_id = None
                self.loaded_review_metadata = meta
                if meta.get("headers"):
                    self.set_header_text(meta["headers"][0])
                if meta.get("footers"):
                    self.set_footer_text(meta["footers"][0])
                if meta.get("page_margins_in"):
                    self.set_page_margins(meta["page_margins_in"])
                if hasattr(self, "lbl_review_badge"):
                    n_c = len(meta.get("comments", []))
                    n_r = len(meta.get("revisions", []))
                    self.lbl_review_badge.setText(f"Review: {n_c}c / {n_r}r")
                self.set_text(content)
                self.current_filepath = path
                self.current_filename = os.path.basename(path)
                self.lbl_title.setText(f"<b>DOCX: {html.escape(self.current_filename)}</b>")
                self._is_dirty = False
            finally:
                self._loading_document = False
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

    def _write_docx(self, target_path: str):
        text = self.get_text()
        try:
            title = os.path.splitext(os.path.basename(target_path))[0]
            saved = DocxEngine.export_docx(
                text,
                target_path,
                title=title,
                page_margins_in=self.get_page_margins(),
                header_text=self.get_header_text() or None,
                footer_text=self.get_footer_text() or None,
            )
            self.current_filepath = saved
            # Detach from any previously bound Binder chapter so edits to this external standalone .docx
            # never emit document_edited back into the Binder.
            self._bound_binder_item_id = None
            self.current_filename = os.path.basename(saved)
            self.lbl_title.setText(f"<b>DOCX: {html.escape(self.current_filename)}</b>")
            self._is_dirty = False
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
        try:
            self._font_family = font_name
            if getattr(self, "_edit_mode", "Markdown Source") == "WYSIWYG Rich Text" and hasattr(self.editor, "setFontFamily"):
                self.editor.setFontFamily(font_name)
            else:
                self._apply_editor_font()
        except Exception as exc:
            log_suppressed(_logger, "Could not set DOCX font family", exc)

    def _set_font_size(self, size_str: str):
        try:
            pt = int(size_str.replace("pt", "").strip())
            self._font_size = max(self.MIN_FONT_SIZE, min(self.MAX_FONT_SIZE, pt))
            if getattr(self, "_edit_mode", "Markdown Source") == "WYSIWYG Rich Text" and hasattr(self.editor, "setFontPointSize"):
                self.editor.setFontPointSize(float(self._font_size))
            else:
                self._apply_editor_font()
        except Exception as exc:
            log_suppressed(_logger, "Could not set DOCX font size", exc)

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
        self._insert_special_char("—")

    def _on_margin_changed(self, mode: str):
        m = re.search(r"(\d+(?:\.\d+)?)", str(mode or ""))
        if m:
            val = float(m.group(1))
            self._page_margins_in = {"top": val, "right": val, "bottom": val, "left": val}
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

    def _export_odt(self):
        default_name = self.current_filename.rsplit(".", 1)[0] + ".odt"
        path, _ = QFileDialog.getSaveFileName(self, "Export LibreOffice Document", default_name, "ODF Text (*.odt)")
        if not path:
            return
        if not path.endswith(".odt"):
            path += ".odt"
        try:
            saved = DocxEngine.export_odt(self.get_text(), path, title=self.current_filename.replace(".docx", ""))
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

    def _toggle_track_changes(self):
        cursor = self.editor.textCursor()
        sel = cursor.selectedText()
        if sel:
            cursor.insertText(f"{{++{sel}++}}")
        else:
            cursor.insertText("{++added text++}")

    def _accept_track_changes(self):
        txt = self.get_text()
        cleaned = DocxEngine.apply_track_changes(txt, mode="accept_all")
        self.set_text(cleaned)
        QMessageBox.information(self, "Track Changes", "All tracked insertions accepted and deletions removed.")

    def _reject_track_changes(self):
        txt = self.get_text()
        cleaned = DocxEngine.apply_track_changes(txt, mode="reject_all")
        self.set_text(cleaned)
        QMessageBox.information(self, "Track Changes", "All tracked changes reverted.")

    def _insert_comment(self):
        cursor = self.editor.textCursor()
        cursor.insertText(" [^comment: Reviewer feedback here] ")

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

