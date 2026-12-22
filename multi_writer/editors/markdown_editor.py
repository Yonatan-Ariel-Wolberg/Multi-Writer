"""
Overleaf / Markdown Split-Pane Live Editor.
Synchronized editor and rendered preview with LaTeX math, citations, and Mermaid diagrams.
"""

import hashlib
import json
import os
import re
from typing import Optional, Dict

try:
    from PyQt6.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QPlainTextEdit,
        QPushButton, QSplitter, QLabel, QComboBox,
        QTextBrowser, QMenu, QToolBar, QFileDialog,
        QScrollArea, QFrame, QSizePolicy,
    )
    from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QUrl
    from PyQt6.QtGui import QFont, QTextCursor, QColor
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False

    class _DummyDocument:
        def setDocumentMargin(self, *a, **k):
            pass

    class _DummyPage:
        def runJavaScript(self, *a, **k):
            pass

        def setBackgroundColor(self, *a, **k):
            pass

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._signals = {}
            self._text = ""
            self._font = QFont("Consolas", 11)
            self._visible = True
            self._stylesheet = ""

        def __getattr__(self, name):
            if name.endswith("Changed") or name in (
                "clicked", "timeout", "request_citation_picker", "send_to_latex", "text_changed"
            ):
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
        def setStyleSheet(self, s): self._stylesheet = str(s)
        def styleSheet(self): return self._stylesheet
        def setObjectName(self, *a, **k): pass
        def setToolTip(self, *a, **k): pass
        def addItems(self, *a, **k): pass
        def setSizes(self, *a, **k): pass
        def setFont(self, f): self._font = f
        def font(self): return self._font
        def setPlaceholderText(self, *a, **k): pass
        def blockSignals(self, *a, **k): pass
        def setPlainText(self, t): self._text = str(t)
        def toPlainText(self): return self._text
        def setHtml(self, *a, **k): pass
        def setOpenExternalLinks(self, *a, **k): pass
        def setText(self, *a, **k): pass
        def setVisible(self, v): self._visible = bool(v)
        def isVisible(self): return self._visible
        def setWidget(self, *a, **k): pass
        def setWidgetResizable(self, *a, **k): pass
        def setFrameShape(self, *a, **k): pass
        def setFrameShadow(self, *a, **k): pass
        def setVerticalScrollBarPolicy(self, *a, **k): pass
        def setHorizontalScrollBarPolicy(self, *a, **k): pass
        def setFixedHeight(self, *a, **k): pass
        def setMaximumHeight(self, *a, **k): pass
        def setMinimumHeight(self, *a, **k): pass
        def setMinimumWidth(self, *a, **k): pass
        def setFixedWidth(self, *a, **k): pass
        def setSizePolicy(self, *a, **k): pass
        def undo(self): pass
        def redo(self): pass
        def cut(self): pass
        def copy(self): pass
        def paste(self): pass
        def selectAll(self): pass
        def document(self): return _DummyDocument()
        def page(self): return _DummyPage()

        def verticalScrollBar(self):
            class _VBar:
                def value(self): return 0
                def setValue(self, *a): pass
            return _VBar()

        def textCursor(self):
            class _Cursor:
                def hasSelection(self): return False
                def selectedText(self): return ""
                def insertText(self, *a): pass
                def movePosition(self, *a, **k): pass
            return _Cursor()

        def setTextCursor(self, *a): pass

    QWidget = _DummyWidget
    QVBoxLayout = _DummyWidget
    QHBoxLayout = _DummyWidget
    QPlainTextEdit = _DummyWidget
    QPushButton = _DummyWidget
    QSplitter = _DummyWidget
    QLabel = _DummyWidget
    QComboBox = _DummyWidget
    QTextBrowser = _DummyWidget
    QMenu = _DummyWidget
    QToolBar = _DummyWidget
    QFileDialog = _DummyWidget
    QScrollArea = _DummyWidget

    class QFrame(_DummyWidget):
        class Shape:
            NoFrame = 0
            VLine = 5

        class Shadow:
            Sunken = 0x0030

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

    class _DummyFont:
        def __init__(self, family="Consolas", size=11, *a, **k):
            self._family = family
            self._size = size

        class StyleHint:
            Monospace = 0

        def setStyleHint(self, *a): pass
        def setPointSize(self, pt): self._size = int(pt)
        def pointSize(self): return self._size

    QFont = _DummyFont

    class QColor:
        def __init__(self, *a, **k): pass

    class _DummyCursor:
        class MoveOperation:
            Left = 0

        class MoveMode:
            MoveAnchor = 0

    QTextCursor = _DummyCursor

    class _DummyTimer:
        def __init__(self, *args, **kwargs):
            self.timeout = pyqtSignal()
        def setSingleShot(self, *a): pass
        def setInterval(self, *a): pass
        def start(self, *a): pass
        def stop(self): pass

    QTimer = _DummyTimer

    class QUrl:
        def __init__(self, *a): pass

    def pyqtSignal(*args, **kwargs):
        class _Signal:
            def __init__(self): self._cbs = []
            def connect(self, cb): self._cbs.append(cb)
            def emit(self, *a, **k):
                for cb in self._cbs: cb(*a, **k)
        return _Signal()

from .live_preview import PreviewRenderer
from ..analysis.stats import compute_text_statistics

# Lazy/defensive FindReplaceBar import
try:
    from ..ui.find_replace import FindReplaceBar
except Exception:
    FindReplaceBar = None

# Try importing QWebEngineView for rich browser rendering
try:
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    WEBENGINE_AVAILABLE = True
except ImportError:
    WEBENGINE_AVAILABLE = False


def _resolve_find_replace_bar():
    global FindReplaceBar
    if FindReplaceBar is None:
        try:
            from ..ui.find_replace import FindReplaceBar as _FRB
            FindReplaceBar = _FRB
        except Exception:
            return None
    return FindReplaceBar


class OverleafMarkdownEditor(QWidget):
    text_changed = pyqtSignal()
    request_citation_picker = pyqtSignal()
    send_to_latex = pyqtSignal(str)

    DEFAULT_FONT_SIZE = 11
    MIN_FONT_SIZE = 8
    MAX_FONT_SIZE = 28

    def __init__(self, parent=None):
        super().__init__(parent)
        self.references_dict: Dict[str, str] = {}
        self.view_mode = "split"  # 'split', 'editor', 'preview'
        self._is_dark_theme: bool = True
        self._font_size: int = self.DEFAULT_FONT_SIZE
        self._last_rendered_hash = None
        self._web_page_loaded = False

        self._main_layout = QVBoxLayout(self)
        self._main_layout.setContentsMargins(0, 0, 0, 0)
        self._main_layout.setSpacing(0)

        # Compact, horizontally scrollable single-row toolbar (zero min-width bloat)
        self.toolbar_scroll = QScrollArea()
        self.toolbar_scroll.setObjectName("MarkdownToolbarScroll")
        self.toolbar_scroll.setWidgetResizable(True)
        self.toolbar_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.toolbar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.toolbar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.toolbar_scroll.setFixedHeight(36)
        self.toolbar_scroll.setMinimumWidth(0)

        self.toolbar_container = QWidget()
        self.toolbar_container.setObjectName("MarkdownToolbar")
        self.toolbar = QHBoxLayout(self.toolbar_container)
        self.toolbar.setContentsMargins(6, 2, 6, 2)
        self.toolbar.setSpacing(4)

        # Formatting actions
        btn_bold = QPushButton("𝐁")
        btn_bold.setToolTip("Bold (**text**)")
        btn_bold.setFixedWidth(28)
        btn_bold.clicked.connect(lambda: self._wrap_selection("**", "**"))

        btn_italic = QPushButton("𝐼")
        btn_italic.setToolTip("Italic (*text*)")
        btn_italic.setFixedWidth(28)
        btn_italic.clicked.connect(lambda: self._wrap_selection("*", "*"))

        btn_math = QPushButton("∑ Math")
        btn_math.setToolTip("Insert LaTeX Math ($...$)")
        btn_math.clicked.connect(self._insert_math)

        btn_cite = QPushButton("📎 @Cite")
        btn_cite.setToolTip("Insert Citation (Ctrl+Shift+C)")
        btn_cite.clicked.connect(self.request_citation_picker.emit)

        btn_image = QPushButton("🖼️ Image")
        btn_image.setToolTip("Insert Markdown Image (![alt](path))")
        btn_image.clicked.connect(self._insert_image)

        btn_diagram = QPushButton("📊 Mermaid")
        btn_diagram.setToolTip("Insert Mermaid Diagram")
        btn_diagram.clicked.connect(self._insert_mermaid)

        btn_table = QPushButton("▦ Table")
        btn_table.setToolTip("Insert Markdown Table")
        btn_table.clicked.connect(self._insert_table)

        btn_find = QPushButton("🔍 Find")
        btn_find.setToolTip("Find & Replace (Ctrl+F / Ctrl+H)")
        btn_find.clicked.connect(lambda: self.open_find(False))

        btn_send_latex = QPushButton("🔬 To LaTeX")
        btn_send_latex.setToolTip("Convert this Markdown document to LaTeX and open in LaTeX Editor")
        btn_send_latex.clicked.connect(self._emit_send_to_latex)

        self.cb_view = QComboBox()
        self.cb_view.addItems(["Split View (Overleaf)", "Editor Only", "Preview Only"])
        self.cb_view.currentTextChanged.connect(self._on_view_mode_changed)

        self.toolbar.addWidget(btn_bold)
        self.toolbar.addWidget(btn_italic)
        self.toolbar.addWidget(self._make_divider())
        self.toolbar.addWidget(btn_math)
        self.toolbar.addWidget(btn_cite)
        self.toolbar.addWidget(btn_image)
        self.toolbar.addWidget(btn_diagram)
        self.toolbar.addWidget(btn_table)
        self.toolbar.addWidget(self._make_divider())
        self.toolbar.addWidget(btn_find)
        self.toolbar.addWidget(btn_send_latex)
        self.toolbar.addStretch()
        self.toolbar.addWidget(self.cb_view)

        self.toolbar_scroll.setWidget(self.toolbar_container)
        self._main_layout.addWidget(self.toolbar_scroll)

        # Editor
        self.editor = QPlainTextEdit()
        self._apply_editor_font()
        try:
            self.editor.document().setDocumentMargin(12)
        except Exception:
            pass
        self.editor.setPlaceholderText("Write your manuscript, LaTeX math, or markdown notes here...")
        self.editor.textChanged.connect(self._on_text_modified)

        # Inline Find & Replace Bar (attached to self.editor)
        self.find_bar = None
        frb_cls = _resolve_find_replace_bar()
        if frb_cls is not None:
            try:
                self.find_bar = frb_cls(editor=self.editor, parent=self)
                self._main_layout.addWidget(self.find_bar)
            except Exception:
                self.find_bar = None

        # Splitter (Editor on left, Live Preview on right)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.editor)

        # Live Preview: WebEngine on desktop when available; QTextBrowser in offscreen/CI or fallback
        use_webengine = (
            WEBENGINE_AVAILABLE
            and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
        )
        if use_webengine:
            try:
                self.preview_view = QWebEngineView()
            except Exception:
                self.preview_view = QTextBrowser()
                self.preview_view.setOpenExternalLinks(True)
            else:
                try:
                    from PyQt6.QtWebEngineCore import QWebEngineSettings
                    settings = self.preview_view.settings()
                    settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
                    settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
                    settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, False)
                except Exception:
                    pass
        else:
            self.preview_view = QTextBrowser()
            self.preview_view.setOpenExternalLinks(True)

        self.splitter.addWidget(self.preview_view)
        self.splitter.setSizes([550, 550])
        self._main_layout.addWidget(self.splitter)

        # Status Bar / Metrics Bar
        self.stats_bar_widget = QWidget()
        self.stats_bar_widget.setObjectName("MarkdownStatsBar")
        self.stats_bar = QHBoxLayout(self.stats_bar_widget)
        self.stats_bar.setContentsMargins(8, 3, 8, 3)
        self.lbl_stats = QLabel("Words: 0 | Chars: 0 | Reading: 0.0 min | Grade: 0.0")
        self.stats_bar.addWidget(self.lbl_stats)
        self.stats_bar.addStretch()
        self._main_layout.addWidget(self.stats_bar_widget)

        # Debounced preview timer (250ms)
        self.preview_timer = QTimer()
        self.preview_timer.setSingleShot(True)
        self.preview_timer.timeout.connect(self._update_preview)

        # Debounced heavy readability stats timer (500ms)
        self.stats_timer = QTimer()
        self.stats_timer.setSingleShot(True)
        self.stats_timer.timeout.connect(self._update_full_stats)

        self.apply_theme(self._is_dark_theme)

    @staticmethod
    def _make_divider() -> QFrame:
        div = QFrame()
        div.setFrameShape(QFrame.Shape.VLine)
        div.setFixedWidth(1)
        div.setFixedHeight(18)
        return div

    def _apply_editor_font(self) -> None:
        font = QFont("Consolas", self._font_size)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.editor.setFont(font)

    def apply_theme(self, dark: bool) -> None:
        """Applies cohesive Dark or Light theme to toolbar, editor, find bar, stats bar, and live preview."""
        self._is_dark_theme = bool(dark)

        if self._is_dark_theme:
            bar_bg = "#111827"
            bar_border = "#1f2937"
            btn_bg = "#1f2937"
            btn_hover = "#374151"
            btn_border = "#334155"
            text_fg = "#e2e8f0"
            muted_fg = "#94a3b8"
            editor_bg = "#0f172a"
            editor_fg = "#f1f5f9"
            preview_bg = "#0f172a"
            scroll_handle = "#334155"
        else:
            bar_bg = "#f8fafc"
            bar_border = "#e2e8f0"
            btn_bg = "#ffffff"
            btn_hover = "#e2e8f0"
            btn_border = "#cbd5e1"
            text_fg = "#0f172a"
            muted_fg = "#64748b"
            editor_bg = "#ffffff"
            editor_fg = "#0f172a"
            preview_bg = "#ffffff"
            scroll_handle = "#cbd5e1"

        self.toolbar_scroll.setStyleSheet(
            f"QScrollArea#MarkdownToolbarScroll {{ background-color: {bar_bg}; border: none; border-bottom: 1px solid {bar_border}; }}"
            f"QScrollArea#MarkdownToolbarScroll QScrollBar:horizontal {{ height: 4px; background: transparent; }}"
            f"QScrollArea#MarkdownToolbarScroll QScrollBar::handle:horizontal {{ background: {scroll_handle}; border-radius: 2px; }}"
        )
        if hasattr(self.toolbar_scroll, "viewport"):
            try:
                self.toolbar_scroll.viewport().setStyleSheet(f"background-color: {bar_bg};")
            except Exception:
                pass
        self.toolbar_container.setStyleSheet(
            f"QWidget#MarkdownToolbar {{ background-color: {bar_bg}; color: {text_fg}; }}"
            f"QWidget#MarkdownToolbar QPushButton {{ background-color: {btn_bg}; color: {text_fg}; "
            f"border: 1px solid {btn_border}; border-radius: 5px; padding: 2px 7px; font-size: 11px; max-height: 24px; }}"
            f"QWidget#MarkdownToolbar QPushButton:hover {{ background-color: {btn_hover}; }}"
            f"QWidget#MarkdownToolbar QComboBox {{ background-color: {btn_bg}; color: {text_fg}; "
            f"border: 1px solid {btn_border}; border-radius: 5px; padding: 2px 7px; font-size: 11px; max-height: 24px; }}"
            f"QWidget#MarkdownToolbar QFrame {{ background-color: {bar_border}; border: none; }}"
        )
        self.editor.setStyleSheet(
            f"QPlainTextEdit {{ background-color: {editor_bg}; color: {editor_fg}; "
            f"border: none; padding: 6px; selection-background-color: #4f46e5; selection-color: #ffffff; }}"
        )
        self.stats_bar_widget.setStyleSheet(
            f"QWidget#MarkdownStatsBar {{ background-color: {bar_bg}; border-top: 1px solid {bar_border}; }}"
        )
        self.lbl_stats.setStyleSheet(f"color: {muted_fg}; font-size: 11px; background: transparent;")

        if self.find_bar is not None and hasattr(self.find_bar, "apply_theme"):
            try:
                self.find_bar.apply_theme(self._is_dark_theme)
            except Exception:
                pass

        if WEBENGINE_AVAILABLE and isinstance(self.preview_view, QWebEngineView):
            try:
                self.preview_view.page().setBackgroundColor(QColor(preview_bg))
            except Exception:
                pass
        else:
            self.preview_view.setStyleSheet(
                f"QTextBrowser {{ background-color: {preview_bg}; color: {text_fg}; border: none; }}"
            )

        # Force full HTML re-render with updated theme palette
        self._last_rendered_hash = None
        self._web_page_loaded = False
        self._update_preview()

    def open_find(self, show_replace: bool = False) -> None:
        """Opens the inline Find & Replace bar attached to the Markdown editor."""
        if self.find_bar is None:
            frb_cls = _resolve_find_replace_bar()
            if frb_cls is not None:
                try:
                    self.find_bar = frb_cls(editor=self.editor, parent=self)
                    self._main_layout.insertWidget(1, self.find_bar)
                    if hasattr(self.find_bar, "apply_theme"):
                        self.find_bar.apply_theme(self._is_dark_theme)
                except Exception:
                    self.find_bar = None
        if self.find_bar is not None and hasattr(self.find_bar, "open_find"):
            self.find_bar.open_find(show_replace=show_replace)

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

    def set_references(self, refs: Dict[str, str]):
        self.references_dict = refs
        self._update_preview()

    def set_text(self, text: str):
        self.editor.blockSignals(True)
        self.editor.setPlainText(text)
        self.editor.blockSignals(False)
        self._web_page_loaded = False
        self._update_preview()
        self._update_full_stats()

    def get_text(self) -> str:
        return self.editor.toPlainText()

    def insert_text_at_cursor(self, text: str):
        cursor = self.editor.textCursor()
        cursor.insertText(text)
        self.editor.setTextCursor(cursor)

    def _on_text_modified(self):
        self.preview_timer.start(250)
        self.stats_timer.start(500)
        # Fast non-blocking word & char count immediately
        txt = self.editor.toPlainText()
        words = len(txt.split()) if txt else 0
        chars = len(txt)
        self.lbl_stats.setText(f"Words: {words:,} | Chars: {chars:,} | Updating metrics...")
        self.text_changed.emit()

    def _update_full_stats(self):
        stats = compute_text_statistics(self.editor.toPlainText())
        txt = (
            f"Words: {stats['words']:,} | Chars: {stats['characters']:,} | "
            f"Reading: {stats['reading_time_min']} min | Grade: {stats['flesch_kincaid_grade']} | Fog: {stats['gunning_fog']}"
        )
        self.lbl_stats.setText(txt)

    def _update_stats(self):
        self._update_full_stats()

    def _update_preview(self):
        md = self.editor.toPlainText()
        content_hash = hashlib.sha256(
            f"{md}|{len(self.references_dict)}|{self._is_dark_theme}".encode("utf-8")
        ).hexdigest()
        if content_hash == getattr(self, "_last_rendered_hash", None):
            return
        self._last_rendered_hash = content_hash

        html_content = PreviewRenderer.render(
            md,
            title="Manuscript Preview",
            references=self.references_dict,
            dark_mode=self._is_dark_theme,
        )

        if WEBENGINE_AVAILABLE and isinstance(self.preview_view, QWebEngineView):
            if not getattr(self, "_web_page_loaded", False):
                self.preview_view.setHtml(html_content)
                self._web_page_loaded = True
            else:
                m = re.search(r"<body>(.*?)</body>", html_content, flags=re.DOTALL)
                body_content = m.group(1) if m else html_content
                js_patch = f"""
                (function() {{
                    var scrollY = window.scrollY || document.documentElement.scrollTop || 0;
                    document.body.innerHTML = {json.dumps(body_content)};
                    window.scrollTo(0, scrollY);
                    if (window.mermaid && typeof window.mermaid.run === 'function') {{
                        window.mermaid.run();
                    }}
                }})();
                """
                self.preview_view.page().runJavaScript(js_patch)
        else:
            vbar = self.preview_view.verticalScrollBar()
            old_scroll = vbar.value()
            self.preview_view.setHtml(html_content)
            vbar.setValue(old_scroll)

    def _on_view_mode_changed(self, mode_str: str):
        if "Split" in mode_str:
            self.editor.setVisible(True)
            self.preview_view.setVisible(True)
            self.splitter.setSizes([500, 500])
        elif "Editor" in mode_str:
            self.editor.setVisible(True)
            self.preview_view.setVisible(False)
        elif "Preview" in mode_str:
            self.editor.setVisible(False)
            self.preview_view.setVisible(True)

    def _wrap_selection(self, prefix: str, suffix: str):
        cursor = self.editor.textCursor()
        if cursor.hasSelection():
            selected = cursor.selectedText()
            cursor.insertText(f"{prefix}{selected}{suffix}")
        else:
            cursor.insertText(f"{prefix}text{suffix}")
        self.editor.setTextCursor(cursor)

    def _insert_math(self):
        cursor = self.editor.textCursor()
        if cursor.hasSelection():
            selected = cursor.selectedText()
            cursor.insertText(f"${selected}$")
        else:
            cursor.insertText("\n$$\\lim_{n \\to \\infty} \\sum_{i=1}^n \\frac{1}{i} = \\ln(n) + \\gamma$$\n")
        self.editor.setTextCursor(cursor)

    def _insert_mermaid(self):
        diag = (
            "\n```mermaid\n"
            "graph TD\n"
            "    A[Hypothesis] --> B(Experiment)\n"
            "    B --> C{Statistically Significant?}\n"
            "    C -- Yes --> D[Publish Findings]\n"
            "    C -- No --> E[Refine Hypothesis]\n"
            "```\n"
        )
        self.insert_text_at_cursor(diag)

    def _insert_table(self):
        tbl = (
            "\n| Variable | Definition | Value |\n"
            "| --- | --- | --- |\n"
            "| $\\alpha$ | Significance Threshold | 0.05 |\n"
            "| $\\beta$ | Power Factor | 0.80 |\n\n"
        )
        self.insert_text_at_cursor(tbl)

    def _insert_image(self):
        try:
            path, _ = QFileDialog.getOpenFileName(
                self, "Select Image File", "",
                "Images (*.png *.jpg *.jpeg *.svg *.gif *.bmp *.pdf);;All Files (*)"
            )
            if path:
                filename = os.path.basename(path)
                stem = os.path.splitext(filename)[0].replace("_", " ").title()
                self.insert_text_at_cursor(f"\n![{stem}]({filename})\n")
            else:
                self.insert_text_at_cursor("\n![Figure description](image.png)\n")
        except Exception:
            self.insert_text_at_cursor("\n![Figure description](image.png)\n")

    def _emit_send_to_latex(self):
        text = self.get_text()
        if text.strip():
            self.send_to_latex.emit(text)

    def load_latex(self, latex_text: str):
        """Converts incoming LaTeX manuscript to Markdown and loads it into the editor."""
        from ..export.exporter import ManuscriptExporter
        parsed = ManuscriptExporter.import_latex(latex_text)
        self.set_text(parsed.get("content", ""))


MarkdownEditorTab = OverleafMarkdownEditor
MarkdownEditor = OverleafMarkdownEditor
