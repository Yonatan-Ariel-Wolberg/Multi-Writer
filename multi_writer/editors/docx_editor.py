"""
Full-Featured Microsoft Word (.docx) Editor and Paginated Live Preview.
Provides side-by-side editing, formatting ribbon, Word document layout preview,
and direct bidirectional saving to .docx.
"""

import os
import re
import html
from typing import Optional, Dict, Any, List

from ..export.docx_export import DocxEngine
from ..core.entity_bible import LocalSystemLanguageManager

try:
    from PyQt6.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
        QTextEdit, QSplitter, QComboBox, QFileDialog, QMessageBox,
        QToolBar, QFontComboBox, QSpinBox, QMenu, QTabWidget, QDialog,
        QGridLayout, QGroupBox, QLineEdit, QCheckBox,
        QScrollArea, QFrame, QSizePolicy,
    )
    from PyQt6.QtCore import Qt, pyqtSignal, QTimer
    from PyQt6.QtGui import QFont, QTextCursor
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False

    class QTextCursor:
        class MoveOperation:
            Left = 1
            StartOfBlock = 11

        class MoveMode:
            MoveAnchor = 0
            KeepAnchor = 1

    class QFont:
        def __init__(self, family="Calibri", size=11, *a, **k):
            self._family = family
            self._size = int(size)

        def setPointSize(self, pt):
            self._size = int(pt)

        def pointSize(self):
            return self._size

    class _DummyDocument:
        def setDocumentMargin(self, *a, **k):
            pass

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._signals = {}
            self._signals_blocked = False
            self._text = ""
            self._html = ""
            self._font = QFont("Calibri", 11)
            self._visible = True
            self._checked = False
            self._stylesheet = ""
            self._current_text = ""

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
        def setCurrentText(self, t): self._current_text = str(t)
        def currentText(self): return self._current_text
        def setSizes(self, *a, **k): pass
        def setPlainText(self, t):
            self._text = str(t)
            if not self._signals_blocked and "textChanged" in self._signals:
                self._signals["textChanged"].emit()
        def toPlainText(self): return self._text
        def append(self, t): self._text = (self._text + "\n" + str(t)) if self._text else str(t)
        def setHtml(self, h): self._html = str(h)
        def toHtml(self): return self._html
        def setReadOnly(self, *a, **k): pass
        def setPlaceholderText(self, *a, **k): pass
        def setVisible(self, v): self._visible = bool(v)
        def isVisible(self): return self._visible
        def isChecked(self): return self._checked
        def setChecked(self, v): self._checked = bool(v)
        def setText(self, t): self._text = str(t)
        def text(self): return self._text
        def setFont(self, f): self._font = f
        def font(self): return self._font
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
            class _C:
                def hasSelection(self): return False
                def selectedText(self): return ""
                def insertText(self, *a): pass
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
    QFileDialog = _DummyWidget
    QMessageBox = _DummyWidget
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


class WordPreviewRenderer:
    """Renders document content into a realistic Microsoft Word page preview."""

    @classmethod
    def render(cls, markdown_text: str, title: str = "Document",
               dark_mode: Optional[bool] = None) -> str:
        # Convert markdown text to clean HTML
        html_body = cls._markdown_to_word_html(markdown_text)

        if dark_mode is True:
            desk_bg = "#0f172a"
            page_border = "#334155"
            page_shadow = "0 8px 28px rgba(0, 0, 0, 0.48), 0 2px 6px rgba(0, 0, 0, 0.30)"
        else:
            desk_bg = "#e2e8f0"
            page_border = "#cbd5e1"
            page_shadow = "0 4px 15px rgba(0, 0, 0, 0.08), 0 1px 3px rgba(0, 0, 0, 0.05)"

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
            background-color: #ffffff;
            background: #ffffff;
            width: 100%;
            max-width: 750px;
            min-height: 1000px;
            padding: 64px 64px 64px 64px; /* 1-inch Word margins */
            box-shadow: {page_shadow};
            border: 1px solid {page_border};
            box-sizing: border-box;
            color: #1e293b;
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
    </style>
</head>
<body>
    <div class="word-page">
        {html_body}
    </div>
</body>
</html>
"""

    @classmethod
    def _markdown_to_word_html(cls, md: str) -> str:
        lines = md.split("\n")
        out = []
        in_table = False
        table_rows = []
        in_ul = False
        in_ol = False
        in_code = False
        code_buf = []

        for line in lines:
            s = line.strip()

            # Code block
            if s.startswith("```"):
                if in_code:
                    in_code = False
                    out.append(f"<pre><code>{html.escape(chr(10).join(code_buf))}</code></pre>")
                    code_buf = []
                else:
                    in_code = True
                    code_buf = []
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
        # Bold **text**
        s = re.sub(r'\*\*(.*?)\*\*', r'<b>\1</b>', s)
        # Italic *text*
        s = re.sub(r'\*(.*?)\*', r'<i>\1</i>', s)
        # Underline <u>text</u> or __text__
        s = re.sub(r'__(.*?)__', r'<u>\1</u>', s)
        # Strikethrough ~~text~~
        s = re.sub(r'~~(.*?)~~', r'<s>\1</s>', s)
        # Highlight ==text==
        s = re.sub(r'==(.*?)==', r'<mark style="background-color: #fef08a; padding: 1px 3px; border-radius: 2px;">\1</mark>', s)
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
        # Review comments [^comment: text]
        s = re.sub(r'\[\^comment:\s*(.*?)\]', r'<span style="background-color: #fef3c7; color: #92400e; border: 1px solid #fde68a; padding: 1px 6px; border-radius: 4px; font-size: 8.5pt;">💬 \1</span>', s)
        # Bookmarks {#anchor}
        s = re.sub(r'\{#([a-zA-Z0-9_-]+)\}', r'<span id="\1" style="color: #6366f1; font-weight: bold; font-size: 8.5pt;">🔖 \1</span>', s)
        # Inline code `code`
        s = re.sub(r'`(.*?)`', r'<code>\1</code>', s)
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
        btn_binder.clicked.connect(self._import_binder)
        file_ribbon.addWidget(btn_binder)

        file_ribbon.addStretch()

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

        # Left: Document Editor (created before FindReplaceBar so bar attaches cleanly)
        self.editor = QTextEdit()
        self._apply_editor_font()
        try:
            self.editor.document().setDocumentMargin(12)
        except Exception:
            pass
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
        except Exception:
            pass

    def apply_theme(self, dark: bool) -> None:
        """Applies cohesive Dark or Light theme to Word ribbon, title, editor, find bar, and paper preview desk."""
        self._is_dark_theme = bool(dark)

        if self._is_dark_theme:
            bar_bg = "#111827"
            bar_border = "#1f2937"
            pane_bg = "#1e293b"
            pane_border = "#334155"
            tab_bg = "#111827"
            tab_fg = "#94a3b8"
            tab_hover = "#1f2937"
            tab_sel_bg = "#2563eb"
            tab_sel_fg = "#ffffff"
            accent_border = "#3b82f6"
            title_fg = "#93c5fd"
            btn_bg = "#0f172a"
            btn_hover = "#334155"
            btn_border = "#334155"
            text_fg = "#f1f5f9"
            muted_fg = "#94a3b8"
            editor_bg = "#0f172a"
            editor_fg = "#f1f5f9"
            desk_bg = "#0f172a"
            scroll_handle = "#334155"
        else:
            bar_bg = "#f8fafc"
            bar_border = "#e2e8f0"
            pane_bg = "#f8fafc"
            pane_border = "#cbd5e1"
            tab_bg = "#e2e8f0"
            tab_fg = "#1e293b"
            tab_hover = "#cbd5e1"
            tab_sel_bg = "#2b579a"
            tab_sel_fg = "#ffffff"
            accent_border = "#2b579a"
            title_fg = "#1e3a8a"
            btn_bg = "#ffffff"
            btn_hover = "#e2e8f0"
            btn_border = "#cbd5e1"
            text_fg = "#0f172a"
            muted_fg = "#64748b"
            editor_bg = "#ffffff"
            editor_fg = "#0f172a"
            desk_bg = "#e2e8f0"
            scroll_handle = "#cbd5e1"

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
            except Exception:
                pass
        self.file_ribbon_widget.setStyleSheet(
            f"QWidget#DocxFileRibbon {{ background-color: {bar_bg}; color: {text_fg}; }}"
            f"QWidget#DocxFileRibbon QPushButton {{ background-color: {btn_bg}; color: {text_fg}; "
            f"border: 1px solid {btn_border}; border-radius: 5px; padding: 3px 9px; font-size: 11px; max-height: 26px; }}"
            f"QWidget#DocxFileRibbon QPushButton:hover {{ background-color: {btn_hover}; }}"
            f"QWidget#DocxFileRibbon QPushButton#DocxPrimarySaveBtn {{ background-color: #2563eb; color: #ffffff; "
            f"border: 1px solid #1d4ed8; font-weight: 600; }}"
            f"QWidget#DocxFileRibbon QPushButton#DocxPrimarySaveBtn:hover {{ background-color: #1d4ed8; }}"
            f"QWidget#DocxFileRibbon QComboBox {{ background-color: {btn_bg}; color: {text_fg}; "
            f"border: 1px solid {btn_border}; border-radius: 5px; padding: 2px 8px; font-size: 11px; max-height: 26px; }}"
        )
        self.lbl_title.setStyleSheet(f"font-size: 13px; font-weight: 700; color: {title_fg}; background: transparent;")

        self.ribbon_tabs.setStyleSheet(f"""
            QTabWidget#DocxRibbonTabs::pane {{
                border-top: 2px solid {accent_border};
                background-color: {pane_bg};
                border-bottom: 1px solid {pane_border};
            }}
            QTabWidget#DocxRibbonTabs > QTabBar::tab {{
                background-color: {tab_bg};
                color: {tab_fg};
                padding: 4px 12px;
                margin-right: 2px;
                font-weight: 600;
                font-size: 11px;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
            }}
            QTabWidget#DocxRibbonTabs > QTabBar::tab:hover {{
                background-color: {tab_hover};
                color: {text_fg};
            }}
            QTabWidget#DocxRibbonTabs > QTabBar::tab:selected {{
                background-color: {tab_sel_bg};
                color: {tab_sel_fg};
            }}
            QWidget#DocxRibbonTabContent {{
                background-color: {pane_bg};
                color: {text_fg};
            }}
            QWidget#DocxRibbonTabContent QLabel {{
                color: {text_fg};
                background: transparent;
                font-size: 11px;
            }}
            QWidget#DocxRibbonTabContent QPushButton {{
                background-color: {btn_bg};
                color: {text_fg};
                border: 1px solid {btn_border};
                border-radius: 4px;
                padding: 2px 7px;
                font-size: 11px;
                max-height: 25px;
            }}
            QWidget#DocxRibbonTabContent QPushButton:hover {{
                background-color: {btn_hover};
            }}
            QWidget#DocxRibbonTabContent QComboBox {{
                background-color: {btn_bg};
                color: {text_fg};
                border: 1px solid {btn_border};
                border-radius: 4px;
                padding: 2px 6px;
                font-size: 11px;
                max-height: 25px;
            }}
        """)
        for sc in getattr(self, "_ribbon_tab_scrolls", []):
            sc.setStyleSheet(scroll_qss)
            if hasattr(sc, "viewport"):
                try:
                    sc.viewport().setStyleSheet(f"background-color: {pane_bg};")
                except Exception:
                    pass

        if self._uses_shared_find_bar and hasattr(self.find_bar, "apply_theme"):
            try:
                self.find_bar.apply_theme(self._is_dark_theme)
            except Exception:
                pass
        elif not self._uses_shared_find_bar and hasattr(self, "find_bar"):
            self.find_bar.setStyleSheet(
                f"QWidget#DocxFallbackFindBar {{ background-color: {bar_bg}; color: {text_fg}; "
                f"border-bottom: 1px solid {bar_border}; }}"
                f"QWidget#DocxFallbackFindBar QLabel {{ color: {text_fg}; background: transparent; font-size: 11px; }}"
                f"QWidget#DocxFallbackFindBar QLineEdit {{ background-color: {btn_bg}; color: {text_fg}; "
                f"border: 1px solid {btn_border}; border-radius: 4px; padding: 2px 6px; }}"
                f"QWidget#DocxFallbackFindBar QPushButton {{ background-color: {btn_bg}; color: {text_fg}; "
                f"border: 1px solid {btn_border}; border-radius: 4px; padding: 2px 8px; font-size: 11px; }}"
            )
            if hasattr(self, "lbl_find_status"):
                self.lbl_find_status.setStyleSheet(f"color: {muted_fg}; font-size: 11px; background: transparent;")

        self.editor.setStyleSheet(
            f"QTextEdit {{ background-color: {editor_bg}; color: {editor_fg}; border: none; padding: 8px; "
            f"selection-background-color: #4f46e5; selection-color: #ffffff; }}"
        )
        # Desk surround around crisp white Word page
        self.preview.setStyleSheet(f"QTextEdit {{ background-color: {desk_bg}; border: none; }}")
        self.status_bar_widget.setStyleSheet(
            f"QWidget#DocxStatsBar {{ background-color: {bar_bg}; border-top: 1px solid {bar_border}; }}"
        )
        self.lbl_stats.setStyleSheet(f"color: {muted_fg}; font-size: 11px; background: transparent;")

        self._update_preview()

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
                except Exception:
                    pass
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

    def set_text(self, text: str):
        self.editor.blockSignals(True)
        self.editor.setPlainText(text)
        self.editor.blockSignals(False)
        self._update_preview()
        self._update_stats()

    def get_text(self) -> str:
        return self.editor.toPlainText()

    def _on_text_modified(self):
        if getattr(self, "_loading_document", False):
            return
        self._is_dirty = True
        self.preview_timer.start(250)
        self._update_stats()
        bound_id = getattr(self, "_bound_binder_item_id", None)
        if bound_id:
            self.document_edited.emit(bound_id, self.editor.toPlainText())

    def _update_stats(self):
        txt = self.editor.toPlainText()
        words = len(txt.split()) if txt else 0
        chars = len(txt)
        pages = max(1.0, words / 250.0) if words > 0 else 0.0
        self.lbl_stats.setText(f"Words: {words:,} | Chars: {chars:,} | Pages: ~{pages:.1f} pages (Word standard)")

    def _update_preview(self):
        txt = self.editor.toPlainText()
        html_preview = WordPreviewRenderer.render(
            txt,
            title=self.current_filename,
            dark_mode=getattr(self, "_is_dark_theme", True),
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
        cursor = self.editor.textCursor()
        sel = cursor.selectedText()
        if sel:
            cursor.insertText(f"{before}{sel}{after}")
        else:
            cursor.insertText(f"{before}{after}")
            try:
                cursor.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.MoveAnchor, len(after))
                self.editor.setTextCursor(cursor)
            except Exception:
                pass

    def _apply_style(self, style_name: str):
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

    def _insert_page_break(self):
        cursor = self.editor.textCursor()
        cursor.insertText("\n---pagebreak---\n")

    def _open_docx(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Word Document", "", "Word Documents (*.docx *.doc);;All Files (*)"
        )
        if not path:
            return

        try:
            content = DocxEngine.import_docx(path)
            self._loading_document = True
            try:
                self._bound_binder_item_id = None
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
            saved = DocxEngine.export_docx(text, target_path, title=title)
            self.current_filepath = saved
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
            self._apply_editor_font()
        except Exception:
            pass

    def _set_font_size(self, size_str: str):
        try:
            pt = int(size_str.replace("pt", "").strip())
            self._font_size = max(self.MIN_FONT_SIZE, min(self.MAX_FONT_SIZE, pt))
            self._apply_editor_font()
        except Exception:
            pass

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

