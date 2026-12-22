"""
Multi-Writer — Visual Side-by-Side Manuscript Diff Viewer
======================================================================
Module:       multi_writer.editors.diff_viewer
Layer:        Editors
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (difflib, html, os); optional PySide6 via multi_writer.ui.qt_compat

Purpose:
    Renders theme-aware, side-by-side HTML diffs comparing project Binder
    chapters, versioned snapshots, or external manuscript drafts using Python's
    `difflib` with inline word-level change highlighting.

Key Invariants & Design Notes:
    - Guards `QWebEngineView` instantiation behind `can_use_webengine()` so
      offscreen/headless test runs fall back cleanly to `QTextBrowser` without
      crashing Chromium's GPU process; disables remote URLs and popup windows.
    - Traverses Binder chapters in deterministic DFS order while excluding Trash.
"""

import difflib
import html
import os
from typing import Any, List, Optional, Tuple

from ..ui.qt_compat import (
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    WEBENGINE_AVAILABLE,
    QtWidgets,
    QtCore,
    QtGui,
    QtWebEngineWidgets,
    QtWebEngineCore,
    can_use_webengine,
)

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None and QtGui is not None:
    QWidget = QtWidgets.QWidget
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QPushButton = QtWidgets.QPushButton
    QFileDialog = QtWidgets.QFileDialog
    QLabel = QtWidgets.QLabel
    QTextBrowser = QtWidgets.QTextBrowser
    QScrollArea = QtWidgets.QScrollArea
    QFrame = QtWidgets.QFrame
    QComboBox = QtWidgets.QComboBox
    Qt = QtCore.Qt
    QColor = QtGui.QColor
else:

    class _DummyPage:
        def setBackgroundColor(self, *a, **k): pass

    class _DummySignal:
        def __init__(self): self._cbs = []
        def connect(self, cb): self._cbs.append(cb)
        def emit(self, *a, **k):
            for cb in list(self._cbs): cb(*a, **k)

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._signals = {}
            self._html = ""
            self._text = ""
            self._stylesheet = ""
            self._signals_blocked = False

        def __getattr__(self, name):
            if name in ("clicked", "currentIndexChanged", "currentTextChanged"):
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
        def blockSignals(self, b): self._signals_blocked = bool(b)
        def viewport(self): return self
        def page(self): return _DummyPage()

    class _DummyComboBox(_DummyWidget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._entries: List[Tuple[str, Any]] = []
            self._index: int = -1

        def clear(self):
            self._entries.clear()
            self._index = -1

        def addItem(self, text: str, userData: Any = None):
            self._entries.append((str(text), userData))
            if self._index == -1:
                self._index = 0

        def addItems(self, items):
            for it in items:
                self.addItem(str(it), None)

        def count(self) -> int:
            return len(self._entries)

        def itemText(self, idx: int) -> str:
            if 0 <= idx < len(self._entries):
                return self._entries[idx][0]
            return ""

        def itemData(self, idx: int) -> Any:
            if 0 <= idx < len(self._entries):
                return self._entries[idx][1]
            return None

        def currentIndex(self) -> int:
            return self._index

        def setCurrentIndex(self, idx: int):
            if 0 <= idx < len(self._entries):
                self._index = idx
                if not self._signals_blocked and "currentIndexChanged" in self._signals:
                    self._signals["currentIndexChanged"].emit(idx)

        def currentText(self) -> str:
            return self.itemText(self._index)

        def currentData(self) -> Any:
            return self.itemData(self._index)

    QWidget = _DummyWidget
    QVBoxLayout = _DummyWidget
    QHBoxLayout = _DummyWidget
    QPushButton = _DummyWidget
    QFileDialog = _DummyWidget
    QLabel = _DummyWidget
    QTextBrowser = _DummyWidget
    QScrollArea = _DummyWidget
    QComboBox = _DummyComboBox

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

QWebEngineView = (
    QtWebEngineWidgets.QWebEngineView
    if (WEBENGINE_AVAILABLE and QtWebEngineWidgets is not None)
    else None
)
QWebEngineSettings = (
    QtWebEngineCore.QWebEngineSettings
    if (WEBENGINE_AVAILABLE and QtWebEngineCore is not None)
    else None
)


class ManuscriptDiffViewer(QWidget):
    """Side-by-side HTML manuscript revision diff viewer with project chapter/snapshot awareness and dark/light theme support."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._is_dark_theme: bool = True
        self._has_diff: bool = False
        self._last_html: str = ""
        self._project: Any = None
        self._active_doc_id: Optional[str] = None

        self.orig_text: str = ""
        self.rev_text: str = ""
        self.orig_title: str = "Original"
        self.rev_title: str = "Revised"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Row 1: Project Chapters & Snapshots Comparison Bar
        self.project_bar_scroll = QScrollArea()
        self.project_bar_scroll.setObjectName("DiffProjectBarScroll")
        self.project_bar_scroll.setWidgetResizable(True)
        self.project_bar_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.project_bar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.project_bar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.project_bar_scroll.setFixedHeight(38)
        self.project_bar_scroll.setMinimumWidth(0)

        self.project_bar_widget = QWidget()
        self.project_bar_widget.setObjectName("DiffProjectBar")
        pb = QHBoxLayout(self.project_bar_widget)
        pb.setContentsMargins(10, 3, 10, 3)
        pb.setSpacing(6)

        self.lbl_left = QLabel("<b>Left:</b>")
        pb.addWidget(self.lbl_left)

        self.cb_left_source = QComboBox()
        self.cb_left_source.setMinimumWidth(180)
        pb.addWidget(self.cb_left_source)

        self.lbl_right = QLabel("<b>Right:</b>")
        pb.addWidget(self.lbl_right)

        self.cb_right_source = QComboBox()
        self.cb_right_source.setMinimumWidth(180)
        pb.addWidget(self.cb_right_source)

        self.btn_compare_selected = QPushButton("⇄ Compare Selected")
        self.btn_compare_selected.setObjectName("DiffCompareButton")
        self.btn_compare_selected.setToolTip("Compare the selected project chapters, snapshots, or external drafts")
        self.btn_compare_selected.clicked.connect(self.compare_selected)
        pb.addWidget(self.btn_compare_selected)

        self.btn_refresh_sources = QPushButton("↻ Refresh")
        self.btn_refresh_sources.setToolTip("Refresh project chapters and snapshots list")
        self.btn_refresh_sources.clicked.connect(self.refresh_sources)
        pb.addWidget(self.btn_refresh_sources)

        pb.addStretch()
        self.project_bar_scroll.setWidget(self.project_bar_widget)
        layout.addWidget(self.project_bar_scroll)

        # Row 2: External File Comparison Toolbar (backward-compatible)
        self.toolbar_scroll = QScrollArea()
        self.toolbar_scroll.setObjectName("DiffToolbarScroll")
        self.toolbar_scroll.setWidgetResizable(True)
        self.toolbar_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.toolbar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.toolbar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.toolbar_scroll.setFixedHeight(36)
        self.toolbar_scroll.setMinimumWidth(0)

        self.toolbar_widget = QWidget()
        self.toolbar_widget.setObjectName("DiffToolbar")
        tb = QHBoxLayout(self.toolbar_widget)
        tb.setContentsMargins(10, 3, 10, 3)
        tb.setSpacing(8)

        self.lbl_info = QLabel("<b>External Files:</b>")
        tb.addWidget(self.lbl_info)

        self.btn_load_orig = QPushButton("📂 Select Original Draft")
        self.btn_load_orig.clicked.connect(self._select_original)

        self.btn_load_rev = QPushButton("📂 Select Revised Draft")
        self.btn_load_rev.clicked.connect(self._select_revised)

        self.btn_compare = QPushButton("⚡ Compare Files")
        self.btn_compare.setObjectName("DiffCompareButton")
        self.btn_compare.clicked.connect(self._compare_files)

        tb.addWidget(self.btn_load_orig)
        tb.addWidget(self.btn_load_rev)
        tb.addWidget(self.btn_compare)
        tb.addStretch()

        self.toolbar_scroll.setWidget(self.toolbar_widget)
        layout.addWidget(self.toolbar_scroll)

        # Offscreen WebEngine guard: instantiate QWebEngineView only on a real display;
        # under QT_QPA_PLATFORM=offscreen or missing Addons, fall back safely to QTextBrowser
        use_webengine = can_use_webengine() and QWebEngineView is not None
        if use_webengine:
            try:
                self.viewer = QWebEngineView()
            except Exception:
                self.viewer = QTextBrowser()
            else:
                try:
                    # Enforce offline sandbox: block remote URLs, popups, and native plugins
                    if QWebEngineSettings is not None:
                        settings = self.viewer.settings()
                        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
                        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
                        settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, False)
                except Exception:
                    pass
        else:
            self.viewer = QTextBrowser()

        layout.addWidget(self.viewer)
        self.refresh_sources()
        self.apply_theme(self._is_dark_theme)

    # ------------------------------------------------------------------
    # Project & Snapshot Source Integration
    # ------------------------------------------------------------------

    def set_project(self, project: Any) -> None:
        """Bind a MultiWriterProject so Diff Viewer can compare project chapters and snapshots."""
        self._project = project
        if self._active_doc_id and (
            project is None or self._active_doc_id not in getattr(project, "items", {})
        ):
            self._active_doc_id = None
        self.refresh_sources()

    def set_active_document(self, item_id: Optional[str]) -> None:
        """Set the active Binder document so its snapshots appear in Left/Right comparison pickers."""
        self._active_doc_id = item_id
        self.refresh_sources()

    def _collect_project_documents(self) -> List[Tuple[str, str]]:
        """Collects non-trash document (item_id, title) pairs in Binder DFS order."""
        proj = self._project
        if proj is None or not hasattr(proj, "items"):
            return []

        docs: List[Tuple[str, str]] = []
        visited = set()
        items = getattr(proj, "items", {})
        is_in_trash = getattr(proj, "is_in_trash", None)

        def _walk(item_id: str) -> None:
            if item_id in visited or item_id not in items:
                return
            visited.add(item_id)
            item = items[item_id]
            if callable(is_in_trash) and is_in_trash(item_id):
                return
            item_type = getattr(item, "type", "text")
            if item_type == "trash":
                return
            if item_type != "folder":
                docs.append((item_id, str(getattr(item, "title", item_id))))
            for child_id in getattr(item, "children", []) or []:
                _walk(child_id)

        root_ids = getattr(proj, "root_item_ids", None)
        if root_ids:
            for rid in root_ids:
                _walk(rid)
        for iid in list(items.keys()):
            if iid not in visited:
                _walk(iid)
        return docs

    def refresh_sources(self) -> None:
        """Populate cb_left_source and cb_right_source with project chapters, snapshots, and External File."""
        entries: List[Tuple[str, Tuple[Any, ...]]] = []

        # 1. Project chapters / text documents
        docs = self._collect_project_documents()
        for item_id, title in docs:
            entries.append((f"📄 {title}", ("doc", item_id, title)))

        # 2. Snapshots of the active document (plus any document if active has none)
        proj = self._project
        snap_doc_id = self._active_doc_id
        if proj is not None and snap_doc_id and hasattr(proj, "list_snapshots"):
            active_item = getattr(proj, "items", {}).get(snap_doc_id)
            active_title = str(getattr(active_item, "title", snap_doc_id)) if active_item else str(snap_doc_id)
            try:
                snaps = proj.list_snapshots(snap_doc_id) or []
            except Exception:
                snaps = []
            for snap in snaps:
                snap_id = snap.get("id", "")
                if not snap_id:
                    continue
                date_str = snap.get("date_str") or snap_id
                note = (snap.get("note") or "").strip()
                suffix = f" — {note}" if note else ""
                label = f"📸 Snapshot: {active_title} ({date_str}{suffix})"
                display_title = f"{active_title} [Snapshot {date_str}]"
                entries.append((label, ("snap", snap_doc_id, snap_id, display_title)))

        # 3. External File fallback option
        entries.append(("External File...", ("external",)))

        for cb in (self.cb_left_source, self.cb_right_source):
            cb.blockSignals(True)
            cb.clear()
            for label, payload in entries:
                cb.addItem(label, payload)
            cb.blockSignals(False)

        # Smart default selection: latest snapshot vs active doc, or first two docs
        snap_indices = [i for i, (_, p) in enumerate(entries) if p[0] == "snap"]
        doc_indices = [i for i, (_, p) in enumerate(entries) if p[0] == "doc"]
        active_doc_idx = next(
            (i for i, (_, p) in enumerate(entries) if p[0] == "doc" and p[1] == self._active_doc_id),
            None,
        )

        if snap_indices and active_doc_idx is not None:
            self.cb_left_source.setCurrentIndex(snap_indices[0])
            self.cb_right_source.setCurrentIndex(active_doc_idx)
        elif len(doc_indices) >= 2:
            left_idx = doc_indices[0]
            right_idx = active_doc_idx if (active_doc_idx is not None and active_doc_idx != left_idx) else doc_indices[1]
            self.cb_left_source.setCurrentIndex(left_idx)
            self.cb_right_source.setCurrentIndex(right_idx)
        elif doc_indices:
            self.cb_left_source.setCurrentIndex(doc_indices[0])
            self.cb_right_source.setCurrentIndex(doc_indices[0])

    def _resolve_source_payload(self, payload: Any, side: str) -> Optional[Tuple[str, str]]:
        if not payload or not isinstance(payload, tuple):
            return None
        kind = payload[0]
        if kind == "doc":
            item_id, title = payload[1], payload[2]
            if self._project is None:
                return None
            return (self._project.get_text(item_id), str(title))
        if kind == "snap":
            item_id, snap_id, title = payload[1], payload[2], payload[3]
            if self._project is None:
                return None
            return (self._project.get_snapshot_text(item_id, snap_id), str(title))
        if kind == "external":
            if side == "left":
                return (self.orig_text, self.orig_title)
            return (self.rev_text, self.rev_title)
        return None

    def compare_selected(self) -> bool:
        """Compare the currently selected Left and Right sources and render the diff."""
        left_res = self._resolve_source_payload(self.cb_left_source.currentData(), side="left")
        right_res = self._resolve_source_payload(self.cb_right_source.currentData(), side="right")
        if left_res is None or right_res is None:
            self._render_empty_state()
            return False
        left_text, left_title = left_res
        right_text, right_title = right_res
        self.set_diff(
            left_text,
            right_text,
            original_title=left_title,
            revised_title=right_title,
        )
        return True

    # ------------------------------------------------------------------
    # Theme & Rendering
    # ------------------------------------------------------------------

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        """Applies Dark, Light, or Book Sepia styling to toolbar, diff viewer surface, and rendered HTML."""
        self._theme_mode = "sepia" if str(mode or "").strip().lower() == "sepia" else ("dark" if dark else "light")
        self._is_dark_theme = (self._theme_mode == "dark")

        if self._theme_mode == "sepia":
            bar_bg = "#f5eedf"
            bar_alt = "#eee6d4"
            bar_border = "#d4c6ab"
            btn_bg = "#faf4e6"
            btn_hover = "#e6d8be"
            btn_border = "#d4c6ab"
            text_fg = "#2f251b"
            viewer_bg = "#faf4e6"
            scroll_handle = "#bda988"
        elif self._is_dark_theme:
            bar_bg = "#111827"
            bar_alt = "#1e293b"
            bar_border = "#1f2937"
            btn_bg = "#1f2937"
            btn_hover = "#374151"
            btn_border = "#334155"
            text_fg = "#f8fafc"
            viewer_bg = "#0f172a"
            scroll_handle = "#334155"
        else:
            bar_bg = "#f8fafc"
            bar_alt = "#f1f5f9"
            bar_border = "#e2e8f0"
            btn_bg = "#ffffff"
            btn_hover = "#e2e8f0"
            btn_border = "#cbd5e1"
            text_fg = "#0f172a"
            viewer_bg = "#ffffff"
            scroll_handle = "#cbd5e1"

        self.project_bar_scroll.setStyleSheet(
            f"QScrollArea#DiffProjectBarScroll {{ background-color: {bar_alt}; border: none; border-bottom: 1px solid {bar_border}; }}"
            f"QScrollArea#DiffProjectBarScroll QScrollBar:horizontal {{ height: 4px; background: transparent; }}"
            f"QScrollArea#DiffProjectBarScroll QScrollBar::handle:horizontal {{ background: {scroll_handle}; border-radius: 2px; }}"
        )
        if hasattr(self.project_bar_scroll, "viewport"):
            try:
                self.project_bar_scroll.viewport().setStyleSheet(f"background-color: {bar_alt};")
            except Exception:
                pass
        self.project_bar_widget.setStyleSheet(
            f"QWidget#DiffProjectBar {{ background-color: {bar_alt}; color: {text_fg}; }}"
            f"QWidget#DiffProjectBar QLabel {{ color: {text_fg}; background: transparent; font-size: 11px; }}"
            f"QWidget#DiffProjectBar QComboBox {{ background-color: {btn_bg}; color: {text_fg}; "
            f"border: 1px solid {btn_border}; border-radius: 5px; padding: 2px 8px; font-size: 11px; max-height: 25px; }}"
            f"QWidget#DiffProjectBar QPushButton {{ background-color: {btn_bg}; color: {text_fg}; "
            f"border: 1px solid {btn_border}; border-radius: 5px; padding: 3px 9px; font-size: 11px; max-height: 25px; }}"
            f"QWidget#DiffProjectBar QPushButton:hover {{ background-color: {btn_hover}; }}"
            f"QWidget#DiffProjectBar QPushButton#DiffCompareButton {{ background-color: #4f46e5; color: #ffffff; "
            f"border: 1px solid #4338ca; font-weight: 600; }}"
            f"QWidget#DiffProjectBar QPushButton#DiffCompareButton:hover {{ background-color: #4338ca; }}"
        )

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
            f"QWidget#DiffToolbar QLabel {{ color: {text_fg}; background: transparent; font-size: 11px; }}"
            f"QWidget#DiffToolbar QPushButton {{ background-color: {btn_bg}; color: {text_fg}; "
            f"border: 1px solid {btn_border}; border-radius: 5px; padding: 3px 9px; font-size: 11px; max-height: 25px; }}"
            f"QWidget#DiffToolbar QPushButton:hover {{ background-color: {btn_hover}; }}"
            f"QWidget#DiffToolbar QPushButton#DiffCompareButton {{ background-color: #4f46e5; color: #ffffff; "
            f"border: 1px solid #4338ca; font-weight: 600; }}"
            f"QWidget#DiffToolbar QPushButton#DiffCompareButton:hover {{ background-color: #4338ca; }}"
        )

        if QWebEngineView is not None and isinstance(self.viewer, QWebEngineView):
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
        if getattr(self, "_theme_mode", None) == "sepia":
            page_bg = "#faf4e6"
            card_bg = "#f5eedf"
            card_border = "#d4c6ab"
            title_fg = "#2f251b"
            body_fg = "#524333"
            muted_fg = "#7c6d5a"
            badge_bg = "#eee6d4"
            badge_fg = "#994c24"
        elif self._is_dark_theme:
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
            <li>Choose any two project chapters or saved <b>Snapshots</b> from the <b>Left</b> and <b>Right</b> dropdowns above and click <b>Compare Selected</b>.</li>
            <li>Or load two external draft files below and click <b>Compare Files</b>.</li>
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

        if getattr(self, "_theme_mode", None) == "sepia":
            page_bg = "#faf4e6"
            text_fg = "#2f251b"
            table_border = "#d4c6ab"
            row_border = "#eee6d4"
            header_bg = "#eee6d4"
            header_fg = "#2f251b"
            lineno_fg = "#7c6d5a"
            next_bg = "#f5eedf"
            next_fg = "#7c6d5a"
            add_bg = "#e4efe5"
            add_fg = "#245c3c"
            chg_bg = "#f6ebd2"
            chg_fg = "#7a5315"
            sub_bg = "#f5dfdf"
            sub_fg = "#8f2c2c"
            legend_bg = "#eee6d4"
        elif self._is_dark_theme:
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
