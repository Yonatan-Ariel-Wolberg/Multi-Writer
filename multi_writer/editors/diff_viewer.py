"""
Visual Manuscript Diff Viewer (Legal and revision tracking).
Displays side-by-side comparison of drafts and snapshots with theme-aware HTML highlighting.
"""

import difflib
import html
import os
from typing import Optional

try:
    from PyQt6.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
        QFileDialog, QLabel, QTextBrowser, QScrollArea, QFrame,
    )
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QColor
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False

    class _DummyPage:
        def setBackgroundColor(self, *a, **k): pass

    class _DummySignal:
        def __init__(self): self._cbs = []
        def connect(self, cb): self._cbs.append(cb)
        def emit(self, *a, **k):
            for cb in self._cbs: cb(*a, **k)

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._signals = {}
            self._html = ""
            self._text = ""
            self._stylesheet = ""

        def __getattr__(self, name):
            if name in ("clicked",):
                if name not in self._signals:
                    self._signals[name] = _DummySignal()
                return self._signals[name]
            return lambda *a, **k: self

        def setContentsMargins(self, *a, **k): pass
        def setSpacing(self, *a, **k): pass
        def addWidget(self, *a, **k): pass
        def addLayout(self, *a, **k): pass
        def addStretch(self, *a, **k): pass
        def setStyleSheet(self, s): self._stylesheet = str(s)
        def styleSheet(self): return self._stylesheet
        def setObjectName(self, *a, **k): pass
        def setToolTip(self, *a, **k): pass
        def setText(self, t): self._text = str(t)
        def text(self): return self._text
        def setHtml(self, h): self._html = str(h)
        def toHtml(self): return self._html
        def setWidget(self, *a, **k): pass
        def setWidgetResizable(self, *a, **k): pass
        def setFrameShape(self, *a, **k): pass
        def setVerticalScrollBarPolicy(self, *a, **k): pass
        def setHorizontalScrollBarPolicy(self, *a, **k): pass
        def setFixedHeight(self, *a, **k): pass
        def setMinimumWidth(self, *a, **k): pass
        def page(self): return _DummyPage()

    QWidget = _DummyWidget
    QVBoxLayout = _DummyWidget
    QHBoxLayout = _DummyWidget
    QPushButton = _DummyWidget
    QFileDialog = _DummyWidget
    QLabel = _DummyWidget
    QTextBrowser = _DummyWidget
    QScrollArea = _DummyWidget

    class QFrame(_DummyWidget):
        class Shape:
            NoFrame = 0

    class _DummyQt:
        class ScrollBarPolicy:
            ScrollBarAsNeeded = 0
            ScrollBarAlwaysOff = 1

    Qt = _DummyQt

    class QColor:
        def __init__(self, *a, **k): pass

try:
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    WEBENGINE_AVAILABLE = True
except ImportError:
    WEBENGINE_AVAILABLE = False


class ManuscriptDiffViewer(QWidget):
    """Side-by-side HTML manuscript revision diff viewer with dark/light theme support."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._is_dark_theme: bool = True
        self._has_diff: bool = False
        self._last_html: str = ""

        self.orig_text: str = ""
        self.rev_text: str = ""
        self.orig_title: str = "Original"
        self.rev_title: str = "Revised"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Compact scrollable toolbar
        self.toolbar_scroll = QScrollArea()
        self.toolbar_scroll.setObjectName("DiffToolbarScroll")
        self.toolbar_scroll.setWidgetResizable(True)
        self.toolbar_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.toolbar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.toolbar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.toolbar_scroll.setFixedHeight(40)
        self.toolbar_scroll.setMinimumWidth(0)

        self.toolbar_widget = QWidget()
        self.toolbar_widget.setObjectName("DiffToolbar")
        tb = QHBoxLayout(self.toolbar_widget)
        tb.setContentsMargins(10, 4, 10, 4)
        tb.setSpacing(8)

        self.lbl_info = QLabel("<b>Side-by-Side Manuscript Diff</b>")
        tb.addWidget(self.lbl_info)

        self.btn_load_orig = QPushButton("📂 Select Original Draft")
        self.btn_load_orig.clicked.connect(self._select_original)

        self.btn_load_rev = QPushButton("📂 Select Revised Draft")
        self.btn_load_rev.clicked.connect(self._select_revised)

        self.btn_compare = QPushButton("⚡ Compare")
        self.btn_compare.setObjectName("DiffCompareButton")
        self.btn_compare.clicked.connect(self._compare_files)

        tb.addWidget(self.btn_load_orig)
        tb.addWidget(self.btn_load_rev)
        tb.addWidget(self.btn_compare)
        tb.addStretch()

        self.toolbar_scroll.setWidget(self.toolbar_widget)
        layout.addWidget(self.toolbar_scroll)

        use_webengine = (
            WEBENGINE_AVAILABLE
            and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
        )
        if use_webengine:
            try:
                self.viewer = QWebEngineView()
            except Exception:
                self.viewer = QTextBrowser()
            else:
                try:
                    from PyQt6.QtWebEngineCore import QWebEngineSettings
                    settings = self.viewer.settings()
                    settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
                    settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
                    settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, False)
                except Exception:
                    pass
        else:
            self.viewer = QTextBrowser()

        layout.addWidget(self.viewer)
        self.apply_theme(self._is_dark_theme)

    def apply_theme(self, dark: bool) -> None:
        """Applies Dark or Light styling to toolbar, diff viewer surface, and rendered HTML."""
        self._is_dark_theme = bool(dark)

        if self._is_dark_theme:
            bar_bg = "#111827"
            bar_border = "#1f2937"
            btn_bg = "#1f2937"
            btn_hover = "#374151"
            btn_border = "#334155"
            text_fg = "#f8fafc"
            viewer_bg = "#0f172a"
            scroll_handle = "#334155"
        else:
            bar_bg = "#f8fafc"
            bar_border = "#e2e8f0"
            btn_bg = "#ffffff"
            btn_hover = "#e2e8f0"
            btn_border = "#cbd5e1"
            text_fg = "#0f172a"
            viewer_bg = "#ffffff"
            scroll_handle = "#cbd5e1"

        self.toolbar_scroll.setStyleSheet(
            f"QScrollArea#DiffToolbarScroll {{ background-color: {bar_bg}; border: none; border-bottom: 1px solid {bar_border}; }}"
            f"QScrollArea#DiffToolbarScroll QScrollBar:horizontal {{ height: 4px; background: transparent; }}"
            f"QScrollArea#DiffToolbarScroll QScrollBar::handle:horizontal {{ background: {scroll_handle}; border-radius: 2px; }}"
        )
        if hasattr(self.toolbar_scroll, "viewport"):
            try:
                self.toolbar_scroll.viewport().setStyleSheet(f"background-color: {bar_bg};")
            except Exception:
                pass
        self.toolbar_widget.setStyleSheet(
            f"QWidget#DiffToolbar {{ background-color: {bar_bg}; color: {text_fg}; }}"
            f"QWidget#DiffToolbar QLabel {{ color: {text_fg}; background: transparent; font-size: 12px; }}"
            f"QWidget#DiffToolbar QPushButton {{ background-color: {btn_bg}; color: {text_fg}; "
            f"border: 1px solid {btn_border}; border-radius: 5px; padding: 4px 10px; font-size: 11px; }}"
            f"QWidget#DiffToolbar QPushButton:hover {{ background-color: {btn_hover}; }}"
            f"QWidget#DiffToolbar QPushButton#DiffCompareButton {{ background-color: #4f46e5; color: #ffffff; "
            f"border: 1px solid #4338ca; font-weight: 600; }}"
            f"QWidget#DiffToolbar QPushButton#DiffCompareButton:hover {{ background-color: #4338ca; }}"
        )

        if WEBENGINE_AVAILABLE and isinstance(self.viewer, QWebEngineView):
            try:
                self.viewer.page().setBackgroundColor(QColor(viewer_bg))
            except Exception:
                pass
        else:
            self.viewer.setStyleSheet(
                f"QTextBrowser {{ background-color: {viewer_bg}; color: {text_fg}; border: none; }}"
            )

        if self._has_diff:
            self._render_diff_html()
        else:
            self._render_empty_state()

    def _render_empty_state(self) -> None:
        if self._is_dark_theme:
            page_bg = "#0f172a"
            card_bg = "#1e293b"
            card_border = "#334155"
            title_fg = "#f8fafc"
            body_fg = "#cbd5e1"
            muted_fg = "#94a3b8"
            badge_bg = "#1e1b4b"
            badge_fg = "#a5b4fc"
        else:
            page_bg = "#ffffff"
            card_bg = "#f8fafc"
            card_border = "#e2e8f0"
            title_fg = "#0f172a"
            body_fg = "#334155"
            muted_fg = "#64748b"
            badge_bg = "#eef2ff"
            badge_fg = "#4338ca"

        status_parts = []
        if self.orig_text:
            status_parts.append(f"Original loaded: <b>{html.escape(self.orig_title)}</b>")
        if self.rev_text:
            status_parts.append(f"Revised loaded: <b>{html.escape(self.rev_title)}</b>")
        status_note = (
            f"<p style='color:{badge_fg}; background:{badge_bg}; padding:8px 12px; border-radius:6px; margin-top:14px;'>"
            + " &nbsp;|&nbsp; ".join(status_parts)
            + "</p>"
        ) if status_parts else ""

        empty_html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
    html, body {{
        background-color: {page_bg};
        color: {body_fg};
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        margin: 0;
        padding: 36px 24px;
    }}
    .empty-card {{
        max-width: 620px;
        margin: 24px auto;
        background-color: {card_bg};
        border: 1px solid {card_border};
        border-radius: 10px;
        padding: 28px 32px;
    }}
    h2 {{
        margin: 0 0 10px 0;
        color: {title_fg};
        font-size: 18px;
    }}
    p {{
        margin: 0 0 12px 0;
        line-height: 1.6;
        font-size: 13.5px;
    }}
    ol {{
        margin: 10px 0 0 18px;
        padding: 0;
        line-height: 1.75;
        font-size: 13px;
        color: {muted_fg};
    }}
    li b {{
        color: {title_fg};
    }}
</style>
</head>
<body>
    <div class="empty-card">
        <h2>Compare Manuscript Drafts &amp; Snapshots</h2>
        <p>Inspect exact line-by-line additions, edits, and deletions side by side.</p>
        <ol>
            <li>Click <b>Select Original Draft</b> and <b>Select Revised Draft</b> above to load two files, or compare any saved <b>Snapshot</b> from the Inspector panel.</li>
            <li>Click <b>Compare</b> to highlight insertions, changes, and deletions across both drafts.</li>
        </ol>
        {status_note}
    </div>
</body>
</html>"""
        self._last_html = empty_html
        self.viewer.setHtml(empty_html)

    def _render_diff_html(self) -> None:
        orig_lines = self.orig_text.splitlines(keepends=True)
        rev_lines = self.rev_text.splitlines(keepends=True)

        differ = difflib.HtmlDiff(wrapcolumn=80)
        table_html = differ.make_table(
            orig_lines,
            rev_lines,
            fromdesc=self.orig_title,
            todesc=self.rev_title,
            context=False,
        )

        if self._is_dark_theme:
            page_bg = "#0f172a"
            text_fg = "#e2e8f0"
            table_border = "#334155"
            row_border = "#1e293b"
            header_bg = "#1e293b"
            header_fg = "#f8fafc"
            lineno_fg = "#94a3b8"
            next_bg = "#1e293b"
            next_fg = "#64748b"
            add_bg = "#064e3b"
            add_fg = "#a7f3d0"
            chg_bg = "#713f12"
            chg_fg = "#fef08a"
            sub_bg = "#7f1d1d"
            sub_fg = "#fecaca"
            legend_bg = "#1e293b"
        else:
            page_bg = "#ffffff"
            text_fg = "#1e293b"
            table_border = "#cbd5e1"
            row_border = "#f1f5f9"
            header_bg = "#f1f5f9"
            header_fg = "#0f172a"
            lineno_fg = "#64748b"
            next_bg = "#f8fafc"
            next_fg = "#64748b"
            add_bg = "#dcfce7"
            add_fg = "#166534"
            chg_bg = "#fef9c3"
            chg_fg = "#854d0e"
            sub_bg = "#fee2e2"
            sub_fg = "#991b1b"
            legend_bg = "#f8fafc"

        styled_html = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <style>
        html, body {{
            background-color: {page_bg};
            color: {text_fg};
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            font-size: 13px;
            margin: 0;
            padding: 12px;
        }}
        .legend {{
            display: flex;
            gap: 14px;
            align-items: center;
            background-color: {legend_bg};
            border: 1px solid {table_border};
            border-radius: 6px;
            padding: 6px 12px;
            margin-bottom: 10px;
            font-size: 12px;
        }}
        .pill {{
            padding: 2px 8px;
            border-radius: 4px;
            font-weight: 600;
            font-family: "JetBrains Mono", Consolas, monospace;
        }}
        table.diff {{
            border-collapse: collapse;
            width: 100%;
            border: 1px solid {table_border};
            background-color: {page_bg};
            table-layout: auto;
        }}
        th.diff_header {{
            background-color: {header_bg};
            color: {header_fg};
            border-bottom: 1px solid {table_border};
            padding: 7px 10px;
            text-align: left;
            font-weight: 600;
        }}
        td {{
            padding: 3px 8px;
            font-family: "JetBrains Mono", Consolas, "Courier New", monospace;
            font-size: 12.5px;
            color: {text_fg};
            border-bottom: 1px solid {row_border};
            vertical-align: top;
            white-space: pre-wrap;
        }}
        td.diff_header {{
            background-color: {header_bg};
            color: {lineno_fg};
            font-weight: 600;
            text-align: right;
            width: 42px;
            border-right: 1px solid {table_border};
        }}
        td.diff_next {{
            background-color: {next_bg};
            color: {next_fg};
            text-align: center;
            width: 22px;
        }}
        .diff_add {{
            background-color: {add_bg};
            color: {add_fg};
            font-weight: 600;
            border-radius: 2px;
            padding: 0 2px;
        }}
        .diff_chg {{
            background-color: {chg_bg};
            color: {chg_fg};
            border-radius: 2px;
            padding: 0 2px;
        }}
        .diff_sub {{
            background-color: {sub_bg};
            color: {sub_fg};
            text-decoration: line-through;
            border-radius: 2px;
            padding: 0 2px;
        }}
    </style>
</head>
<body>
    <div class="legend">
        <span><b>Legend:</b></span>
        <span class="pill diff_add">+ Added</span>
        <span class="pill diff_chg">~ Changed</span>
        <span class="pill diff_sub">- Deleted</span>
    </div>
    {table_html}
</body>
</html>"""
        self._last_html = styled_html
        self.viewer.setHtml(styled_html)

    def set_diff(self, original_text: str, revised_text: str,
                 original_title: str = "Original", revised_title: str = "Revised") -> None:
        self.orig_text = original_text
        self.rev_text = revised_text
        self.orig_title = original_title
        self.rev_title = revised_title
        self._has_diff = True
        self._render_diff_html()

    @staticmethod
    def _display_filename(path: str) -> str:
        name = os.path.basename(path)
        if "\\" in name and "/" not in path:
            name = os.path.basename(name.replace("\\", "/"))
        return name

    def _select_original(self):
        p, _ = QFileDialog.getOpenFileName(self, "Select Original Draft")
        if p:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                self.orig_text = f.read()
            self.orig_title = self._display_filename(p)
            self.btn_load_orig.setText(f"Original: {self.orig_title}")
            if not self._has_diff:
                self._render_empty_state()

    def _select_revised(self):
        p, _ = QFileDialog.getOpenFileName(self, "Select Revised Draft")
        if p:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                self.rev_text = f.read()
            self.rev_title = self._display_filename(p)
            self.btn_load_rev.setText(f"Revised: {self.rev_title}")
            if not self._has_diff:
                self._render_empty_state()

    def _compare_files(self):
        if self.orig_text and self.rev_text:
            self.set_diff(
                self.orig_text,
                self.rev_text,
                original_title=self.orig_title,
                revised_title=self.rev_title,
            )
        else:
            self._render_empty_state()
