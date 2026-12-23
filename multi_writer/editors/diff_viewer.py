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
    - Supports Light, Dark, and Book Sepia (#faf4e6 / #f5eedf) themes via
      `get_theme_tokens()` with zero hardcoded accents over Sepia.
"""

import difflib
import html
import os
import re
from typing import Any, List, Optional, Tuple

MAX_HTMLDIFF_LINES: int = 2000
MAX_HTMLDIFF_CHARS: int = 500_000
_DIFF_COMPACT_THRESHOLD_LINES: int = 300
_CTRL_SENTINEL_RE = re.compile(r"[\x00\x01]")

from ..core.logging_utils import get_logger, log_suppressed
from ..ui.theme import get_theme_tokens, normalize_theme_mode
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
    QMessageBox = QtWidgets.QMessageBox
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

    class QMessageBox(_DummyWidget):
        @staticmethod
        def information(*a, **k): pass
        @staticmethod
        def warning(*a, **k): pass
        @staticmethod
        def critical(*a, **k): pass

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

_logger = get_logger("editors.diff_viewer")


class ManuscriptDiffViewer(QWidget):
    """Side-by-side HTML manuscript revision diff viewer with project chapter/snapshot awareness and 3-theme support."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._is_dark_theme: bool = True
        self._theme_mode: str = "dark"
        self._has_diff: bool = False
        self._last_html: str = ""
        self._project: Any = None
        self._active_doc_id: Optional[str] = None

        self.orig_text: str = ""
        self.rev_text: str = ""
        self._orig_loaded: bool = False
        self._rev_loaded: bool = False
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
        self.btn_compare_selected.clicked.connect(lambda _checked=False: self.compare_selected())
        pb.addWidget(self.btn_compare_selected)

        self.btn_refresh_sources = QPushButton("↻ Refresh")
        self.btn_refresh_sources.setToolTip("Refresh project chapters and snapshots list")
        self.btn_refresh_sources.clicked.connect(lambda _checked=False: self.refresh_sources())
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
        self.btn_load_orig.clicked.connect(lambda _checked=False: self._select_original())

        self.btn_load_rev = QPushButton("📂 Select Revised Draft")
        self.btn_load_rev.clicked.connect(lambda _checked=False: self._select_revised())

        self.btn_compare = QPushButton("⚡ Compare Files")
        self.btn_compare.setObjectName("DiffCompareButton")
        self.btn_compare.clicked.connect(lambda _checked=False: self._compare_files())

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
            except Exception as exc:
                log_suppressed(_logger, "DiffViewer QWebEngineView init failed; falling back to QTextBrowser", exc)
                self.viewer = QTextBrowser()
            else:
                try:
                    # Enforce offline sandbox: block JS, remote URLs, popups, and native plugins
                    if QWebEngineSettings is not None:
                        settings = self.viewer.settings()
                        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, False)
                        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
                        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
                        settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, False)
                except Exception as exc:
                    log_suppressed(_logger, "DiffViewer QWebEngineSettings hardening failed", exc)
        else:
            self.viewer = QTextBrowser()

        layout.addWidget(self.viewer)
        self.refresh_sources()
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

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
        """Applies Dark, Light, or Book Sepia (#faf4e6 / #f5eedf) styling via get_theme_tokens."""
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(dark=self._is_dark_theme, mode=self._theme_mode)

        bar_bg = t["surface"]
        bar_alt = t["bg"] if self._theme_mode == "sepia" else t["surface_alt"]
        bar_border = t["border"]
        btn_bg = t["input_bg"]
        btn_hover = t["hover_bg"]
        btn_border = t["border"]
        text_fg = t["text"]
        viewer_bg = t["editor_bg"] if self._theme_mode == "sepia" else ("#0f172a" if self._is_dark_theme else "#ffffff")
        scroll_handle = t["scroll_handle"]
        accent = t["accent"]
        accent_hover = t["accent_hover"]
        accent_pressed = t["accent_pressed"]

        self.setStyleSheet(
            f"ManuscriptDiffViewer, QWidget {{ background-color: {t['bg']}; color: {text_fg}; }}"
        )

        self.project_bar_scroll.setStyleSheet(
            f"QScrollArea#DiffProjectBarScroll {{ background-color: {bar_alt}; border: none; border-bottom: 1px solid {bar_border}; }}"
            f"QScrollArea#DiffProjectBarScroll QScrollBar:horizontal {{ height: 4px; background: transparent; }}"
            f"QScrollArea#DiffProjectBarScroll QScrollBar::handle:horizontal {{ background: {scroll_handle}; border-radius: 2px; }}"
        )
        if hasattr(self.project_bar_scroll, "viewport"):
            try:
                self.project_bar_scroll.viewport().setStyleSheet(f"background-color: {bar_alt};")
            except Exception as exc:
                log_suppressed(_logger, "DiffViewer project_bar_scroll viewport theme failed", exc)
        self.project_bar_widget.setStyleSheet(
            f"QWidget#DiffProjectBar {{ background-color: {bar_alt}; color: {text_fg}; }}"
            f"QWidget#DiffProjectBar QLabel {{ color: {text_fg}; background: transparent; font-size: 11px; }}"
            f"QWidget#DiffProjectBar QComboBox {{ background-color: {btn_bg}; color: {text_fg}; "
            f"border: 1px solid {btn_border}; border-radius: 5px; padding: 2px 8px; font-size: 11px; max-height: 25px; }}"
            f"QWidget#DiffProjectBar QPushButton {{ background-color: {btn_bg}; color: {text_fg}; "
            f"border: 1px solid {btn_border}; border-radius: 5px; padding: 3px 9px; font-size: 11px; max-height: 25px; }}"
            f"QWidget#DiffProjectBar QPushButton:hover {{ background-color: {btn_hover}; }}"
            f"QWidget#DiffProjectBar QPushButton#DiffCompareButton {{ background-color: {accent}; color: #ffffff; "
            f"border: 1px solid {accent_pressed}; font-weight: 600; }}"
            f"QWidget#DiffProjectBar QPushButton#DiffCompareButton:hover {{ background-color: {accent_hover}; }}"
        )

        self.toolbar_scroll.setStyleSheet(
            f"QScrollArea#DiffToolbarScroll {{ background-color: {bar_bg}; border: none; border-bottom: 1px solid {bar_border}; }}"
            f"QScrollArea#DiffToolbarScroll QScrollBar:horizontal {{ height: 4px; background: transparent; }}"
            f"QScrollArea#DiffToolbarScroll QScrollBar::handle:horizontal {{ background: {scroll_handle}; border-radius: 2px; }}"
        )
        if hasattr(self.toolbar_scroll, "viewport"):
            try:
                self.toolbar_scroll.viewport().setStyleSheet(f"background-color: {bar_bg};")
            except Exception as exc:
                log_suppressed(_logger, "DiffViewer toolbar_scroll viewport theme failed", exc)
        self.toolbar_widget.setStyleSheet(
            f"QWidget#DiffToolbar {{ background-color: {bar_bg}; color: {text_fg}; }}"
            f"QWidget#DiffToolbar QLabel {{ color: {text_fg}; background: transparent; font-size: 11px; }}"
            f"QWidget#DiffToolbar QPushButton {{ background-color: {btn_bg}; color: {text_fg}; "
            f"border: 1px solid {btn_border}; border-radius: 5px; padding: 3px 9px; font-size: 11px; max-height: 25px; }}"
            f"QWidget#DiffToolbar QPushButton:hover {{ background-color: {btn_hover}; }}"
            f"QWidget#DiffToolbar QPushButton#DiffCompareButton {{ background-color: {accent}; color: #ffffff; "
            f"border: 1px solid {accent_pressed}; font-weight: 600; }}"
            f"QWidget#DiffToolbar QPushButton#DiffCompareButton:hover {{ background-color: {accent_hover}; }}"
        )

        if QWebEngineView is not None and isinstance(self.viewer, QWebEngineView):
            try:
                self.viewer.page().setBackgroundColor(QColor(viewer_bg))
            except Exception as exc:
                log_suppressed(_logger, "DiffViewer WebEngine setBackgroundColor failed", exc)
        else:
            self.viewer.setStyleSheet(
                f"QTextBrowser {{ background-color: {viewer_bg}; color: {text_fg}; border: none; }}"
            )

        if self._has_diff:
            self._render_diff_html()
        else:
            self._render_empty_state()

    def _render_empty_state(self) -> None:
        theme_mode = getattr(self, "_theme_mode", "dark" if self._is_dark_theme else "light")
        t = get_theme_tokens(dark=self._is_dark_theme, mode=theme_mode)
        if theme_mode == "sepia":
            page_bg = t["editor_bg"]
            card_bg = t["surface"]
            card_border = t["border"]
            title_fg = t["text"]
            body_fg = t["text"]
            muted_fg = t["text_muted"]
            badge_bg = t["accent_subtle"]
            badge_fg = t["accent"]
        elif self._is_dark_theme:
            page_bg = "#0f172a"
            card_bg = t["surface"]
            card_border = t["border"]
            title_fg = t["text"]
            body_fg = t["text"]
            muted_fg = t["text_muted"]
            badge_bg = t["accent_subtle"]
            badge_fg = t["accent_hover"]
        else:
            page_bg = "#ffffff"
            card_bg = t["surface"]
            card_border = t["border"]
            title_fg = t["text"]
            body_fg = t["text"]
            muted_fg = t["text_muted"]
            badge_bg = t["accent_subtle"]
            badge_fg = t["accent"]

        status_parts = []
        if self._orig_loaded or self.orig_text:
            status_parts.append(f"Original loaded: <b>{html.escape(self.orig_title)}</b>")
        if self._rev_loaded or self.rev_text:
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

    @staticmethod
    def _sanitize_diff_text(text: str) -> str:
        """Strip leading UTF-8 BOM, normalize CRLF/CR, and neutralize difflib \\x00/\\x01 sentinels."""
        s = str(text or "")
        if s.startswith("\ufeff"):
            s = s[1:]
        s = s.replace("\r\n", "\n").replace("\r", "\n")
        # Python difflib._mdiff uses \x00 and \x01 as internal span markers; escape them safely
        s = _CTRL_SENTINEL_RE.sub(lambda m: f"\\x{ord(m.group(0)):02x}", s)
        return s

    @staticmethod
    def _build_compact_unified_html(
        orig_lines: List[str],
        rev_lines: List[str],
        safe_orig_title: str,
        safe_rev_title: str,
        notice: str,
    ) -> str:
        """Fast O(N) unified-diff HTML fallback when documents exceed HtmlDiff size caps."""
        udiff = list(
            difflib.unified_diff(
                orig_lines[:MAX_HTMLDIFF_LINES],
                rev_lines[:MAX_HTMLDIFF_LINES],
                fromfile=safe_orig_title,
                tofile=safe_rev_title,
                lineterm="",
                n=3,
            )
        )
        rows = [
            f'<tr><th class="diff_header" colspan="2">{safe_orig_title} &rarr; {safe_rev_title}</th></tr>',
            f'<tr><td colspan="2"><i>{html.escape(notice)}</i></td></tr>',
        ]
        for ln in udiff[:MAX_HTMLDIFF_LINES]:
            esc = html.escape(ln)
            if ln.startswith("+") and not ln.startswith("+++"):
                rows.append(f'<tr><td class="diff_next">+</td><td class="diff_add">{esc}</td></tr>')
            elif ln.startswith("-") and not ln.startswith("---"):
                rows.append(f'<tr><td class="diff_next">-</td><td class="diff_sub">{esc}</td></tr>')
            elif ln.startswith("@@"):
                rows.append(f'<tr><td class="diff_next">@</td><td class="diff_chg">{esc}</td></tr>')
            else:
                rows.append(f'<tr><td class="diff_next">&nbsp;</td><td>{esc}</td></tr>')
        if not udiff:
            rows.append('<tr><td colspan="2">No textual differences detected.</td></tr>')
        return '<table class="diff" cellspacing="0" cellpadding="0"><tbody>' + "".join(rows) + "</tbody></table>"

    def _render_diff_html(self) -> None:
        safe_orig_title = html.escape(str(self.orig_title or "Original"), quote=True)
        safe_rev_title = html.escape(str(self.rev_title or "Revised"), quote=True)

        norm_orig = self._sanitize_diff_text(self.orig_text)
        norm_rev = self._sanitize_diff_text(self.rev_text)
        orig_lines = norm_orig.splitlines()
        rev_lines = norm_rev.splitlines()

        total_chars = len(norm_orig) + len(norm_rev)
        max_lines = max(len(orig_lines), len(rev_lines))

        if norm_orig == norm_rev:
            table_html = (
                '<table class="diff" cellspacing="0" cellpadding="0"><tbody>'
                f'<tr><th class="diff_header">{safe_orig_title}</th>'
                f'<th class="diff_header">{safe_rev_title}</th></tr>'
                '<tr><td colspan="2"><i>No differences — both drafts are identical.</i></td></tr>'
                '</tbody></table>'
            )
        elif max_lines > MAX_HTMLDIFF_LINES or total_chars > MAX_HTMLDIFF_CHARS:
            notice = (
                f"Large diff capped for responsiveness ({len(orig_lines):,} vs {len(rev_lines):,} lines, "
                f"{total_chars:,} chars; showing compact unified diff up to {MAX_HTMLDIFF_LINES:,} lines)."
            )
            table_html = self._build_compact_unified_html(
                orig_lines, rev_lines, safe_orig_title, safe_rev_title, notice
            )
        else:
            use_context = max_lines > _DIFF_COMPACT_THRESHOLD_LINES
            differ = difflib.HtmlDiff(wrapcolumn=None)
            table_html = differ.make_table(
                orig_lines,
                rev_lines,
                fromdesc=safe_orig_title,
                todesc=safe_rev_title,
                context=use_context,
                numlines=3,
            )

        theme_mode = getattr(self, "_theme_mode", "dark" if self._is_dark_theme else "light")
        t = get_theme_tokens(dark=self._is_dark_theme, mode=theme_mode)
        if theme_mode == "sepia":
            page_bg = t["editor_bg"]
            text_fg = t["text"]
            table_border = t["border"]
            row_border = t["bg"]
            header_bg = t["bg"]
            header_fg = t["text"]
            lineno_fg = t["text_muted"]
            next_bg = t["surface"]
            next_fg = t["text_muted"]
            add_bg = "#e4efe5"
            add_fg = t["success"]
            chg_bg = "#f6ebd2"
            chg_fg = t["warning"]
            sub_bg = "#f5dfdf"
            sub_fg = t["danger"]
            legend_bg = t["bg"]
        elif self._is_dark_theme:
            page_bg = "#0f172a"
            text_fg = t["text"]
            table_border = t["border"]
            row_border = t["surface"]
            header_bg = t["surface"]
            header_fg = t["text"]
            lineno_fg = t["text_muted"]
            next_bg = t["surface"]
            next_fg = t["text_muted"]
            add_bg = "#064e3b"
            add_fg = "#a7f3d0"
            chg_bg = "#713f12"
            chg_fg = "#fef08a"
            sub_bg = "#7f1d1d"
            sub_fg = "#fecaca"
            legend_bg = t["surface"]
        else:
            page_bg = "#ffffff"
            text_fg = t["text"]
            table_border = t["border"]
            row_border = t["surface_alt"]
            header_bg = t["surface_alt"]
            header_fg = t["text"]
            lineno_fg = t["text_muted"]
            next_bg = t["surface"]
            next_fg = t["text_muted"]
            add_bg = "#dcfce7"
            add_fg = "#166534"
            chg_bg = "#fef9c3"
            chg_fg = "#854d0e"
            sub_bg = "#fee2e2"
            sub_fg = "#991b1b"
            legend_bg = t["surface"]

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
        self.orig_text = original_text if original_text is not None else ""
        self.rev_text = revised_text if revised_text is not None else ""
        self._orig_loaded = True
        self._rev_loaded = True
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
            try:
                with open(p, "r", encoding="utf-8-sig", errors="replace") as f:
                    self.orig_text = f.read()
                self._orig_loaded = True
                self.orig_title = self._display_filename(p)
                self.btn_load_orig.setText(f"Original: {self.orig_title}")
                if not self._has_diff:
                    self._render_empty_state()
            except Exception as exc:
                log_suppressed(_logger, f"DiffViewer failed to open original draft {p}", exc)
                QMessageBox.critical(self, "File Read Error", f"Could not read original draft:\n{exc}")

    def _select_revised(self):
        p, _ = QFileDialog.getOpenFileName(self, "Select Revised Draft")
        if p:
            try:
                with open(p, "r", encoding="utf-8-sig", errors="replace") as f:
                    self.rev_text = f.read()
                self._rev_loaded = True
                self.rev_title = self._display_filename(p)
                self.btn_load_rev.setText(f"Revised: {self.rev_title}")
                if not self._has_diff:
                    self._render_empty_state()
            except Exception as exc:
                log_suppressed(_logger, f"DiffViewer failed to open revised draft {p}", exc)
                QMessageBox.critical(self, "File Read Error", f"Could not read revised draft:\n{exc}")

    def _compare_files(self):
        if (self._orig_loaded or self.orig_text) and (self._rev_loaded or self.rev_text):
            self.set_diff(
                self.orig_text,
                self.rev_text,
                original_title=self.orig_title,
                revised_title=self.rev_title,
            )
        else:
            self._render_empty_state()
