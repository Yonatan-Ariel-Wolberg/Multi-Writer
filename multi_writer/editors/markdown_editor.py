"""
Overleaf / Markdown Split-Pane Live Editor.
Synchronized editor and rendered preview with LaTeX math, citations, and Mermaid diagrams.
"""

from typing import Optional, Dict
try:
    from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPlainTextEdit, 
                                 QPushButton, QSplitter, QLabel, QComboBox, 
                                 QTextBrowser, QMenu, QToolBar, QFileDialog)
    from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QUrl
    from PyQt6.QtGui import QFont, QTextCursor
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False
    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._signals = {}
            self._text = ""
        def __getattr__(self, name):
            if name.endswith("Changed") or name in ("clicked", "timeout", "request_citation_picker", "send_to_latex", "text_changed"):
                if name not in self._signals:
                    self._signals[name] = pyqtSignal()
                return self._signals[name]
            return lambda *a, **k: self
        def setContentsMargins(self, *a, **k): pass
        def setSpacing(self, *a, **k): pass
        def addWidget(self, *a, **k): pass
        def addLayout(self, *a, **k): pass
        def addStretch(self, *a, **k): pass
        def setStyleSheet(self, *a, **k): pass
        def setToolTip(self, *a, **k): pass
        def addItems(self, *a, **k): pass
        def setSizes(self, *a, **k): pass
        def setFont(self, *a, **k): pass
        def setPlaceholderText(self, *a, **k): pass
        def blockSignals(self, *a, **k): pass
        def setPlainText(self, t): self._text = str(t)
        def toPlainText(self): return self._text
        def setHtml(self, *a, **k): pass
        def setOpenExternalLinks(self, *a, **k): pass
        def setText(self, *a, **k): pass
        def setVisible(self, *a, **k): pass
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
    class _DummyQt:
        class Orientation:
            Horizontal = 0
            Vertical = 1
    Qt = _DummyQt
    class _DummyFont:
        def __init__(self, *a, **k): pass
        class StyleHint:
            Monospace = 0
        def setStyleHint(self, *a): pass
    QFont = _DummyFont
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

# Try importing QWebEngineView for rich browser rendering
try:
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    WEBENGINE_AVAILABLE = True
except ImportError:
    WEBENGINE_AVAILABLE = False


class OverleafMarkdownEditor(QWidget):
    text_changed = pyqtSignal()
    request_citation_picker = pyqtSignal()
    send_to_latex = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.references_dict: Dict[str, str] = {}
        self.view_mode = "split"  # 'split', 'editor', 'preview'

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Toolbar
        self.toolbar = QHBoxLayout()
        self.toolbar.setContentsMargins(4, 4, 4, 4)

        # Formatting actions
        btn_bold = QPushButton("𝐁")
        btn_bold.setToolTip("Bold (**text**)")
        btn_bold.clicked.connect(lambda: self._wrap_selection("**", "**"))

        btn_italic = QPushButton("𝐼")
        btn_italic.setToolTip("Italic (*text*)")
        btn_italic.clicked.connect(lambda: self._wrap_selection("*", "*"))

        btn_math = QPushButton("∑ 𝑓(𝑥)")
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

        btn_send_latex = QPushButton("🔬 Send to LaTeX")
        btn_send_latex.setToolTip("Convert this Markdown document to LaTeX and open in LaTeX Editor")
        btn_send_latex.clicked.connect(self._emit_send_to_latex)

        self.cb_view = QComboBox()
        self.cb_view.addItems(["Split View (Overleaf)", "Editor Only", "Preview Only"])
        self.cb_view.currentTextChanged.connect(self._on_view_mode_changed)

        self.toolbar.addWidget(btn_bold)
        self.toolbar.addWidget(btn_italic)
        self.toolbar.addWidget(btn_math)
        self.toolbar.addWidget(btn_cite)
        self.toolbar.addWidget(btn_image)
        self.toolbar.addWidget(btn_diagram)
        self.toolbar.addWidget(btn_table)
        self.toolbar.addWidget(btn_send_latex)
        self.toolbar.addStretch()
        self.toolbar.addWidget(self.cb_view)
        layout.addLayout(self.toolbar)

        # Splitter (Editor on left, Live Preview on right)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)

        # Editor
        self.editor = QPlainTextEdit()
        font = QFont("Consolas", 11)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.editor.setFont(font)
        self.editor.setPlaceholderText("Write your manuscript, LaTeX math, or markdown notes here...")
        self.editor.textChanged.connect(self._on_text_modified)
        self.splitter.addWidget(self.editor)

        # Live Preview: WebEngine if available, fallback to QTextBrowser
        if WEBENGINE_AVAILABLE:
            self.preview_view = QWebEngineView()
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

        self._last_rendered_hash = None
        self.splitter.addWidget(self.preview_view)
        self.splitter.setSizes([550, 550])
        layout.addWidget(self.splitter)

        # Status Bar / Metrics Bar
        self.stats_bar = QHBoxLayout()
        self.stats_bar.setContentsMargins(6, 3, 6, 3)
        self.lbl_stats = QLabel("Words: 0 | Chars: 0 | Reading: 0.0 min | Grade: 0.0")
        self.lbl_stats.setStyleSheet("color: #64748b; font-size: 11px;")
        self.stats_bar.addWidget(self.lbl_stats)
        self.stats_bar.addStretch()
        layout.addLayout(self.stats_bar)

        # Debounced preview timer (250ms)
        self.preview_timer = QTimer()
        self.preview_timer.setSingleShot(True)
        self.preview_timer.timeout.connect(self._update_preview)

        # Debounced heavy readability stats timer (500ms)
        self.stats_timer = QTimer()
        self.stats_timer.setSingleShot(True)
        self.stats_timer.timeout.connect(self._update_full_stats)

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
        txt = (f"Words: {stats['words']:,} | Chars: {stats['characters']:,} | "
               f"Reading: {stats['reading_time_min']} min | Grade: {stats['flesch_kincaid_grade']} | Fog: {stats['gunning_fog']}")
        self.lbl_stats.setText(txt)

    def _update_stats(self):
        self._update_full_stats()

    def _update_preview(self):
        md = self.editor.toPlainText()
        import hashlib
        import json
        import re
        content_hash = hashlib.sha256((md + str(len(self.references_dict))).encode('utf-8')).hexdigest()
        if content_hash == getattr(self, '_last_rendered_hash', None):
            return
        self._last_rendered_hash = content_hash

        html_content = PreviewRenderer.render(md, title="Manuscript Preview", references=self.references_dict)

        if WEBENGINE_AVAILABLE and isinstance(self.preview_view, QWebEngineView):
            if not getattr(self, '_web_page_loaded', False):
                self.preview_view.setHtml(html_content)
                self._web_page_loaded = True
            else:
                m = re.search(r'<body>(.*?)</body>', html_content, flags=re.DOTALL)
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
        diag = ("\n```mermaid\n"
                "graph TD\n"
                "    A[Hypothesis] --> B(Experiment)\n"
                "    B --> C{Statistically Significant?}\n"
                "    C -- Yes --> D[Publish Findings]\n"
                "    C -- No --> E[Refine Hypothesis]\n"
                "```\n")
        self.insert_text_at_cursor(diag)

    def _insert_table(self):
        tbl = ("\n| Variable | Definition | Value |\n"
               "| --- | --- | --- |\n"
               "| $\\alpha$ | Significance Threshold | 0.05 |\n"
               "| $\\beta$ | Power Factor | 0.80 |\n\n")
        self.insert_text_at_cursor(tbl)

    def _insert_image(self):
        try:
            import os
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

