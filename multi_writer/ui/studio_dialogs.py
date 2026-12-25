"""
Multi-Writer — Studio Shell: Secondary Editorial Panes & Modal Dialogs
==============================================================================
Module:       multi_writer.ui.studio_dialogs
Layer:        Desktop UI — SeedOutline / ThreadLine / CadenceMeter / Orthograph
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`os`, `datetime`); `multi_writer.core.*`,
              `multi_writer.ui.headless_qt`

Purpose:
    Houses cohesive secondary panes and editorial dialogs modularized out of
    `main_window.py`: SeedOutline wizard, Dual Split Editor, Knowledge Graph,
    ThreadLine Chronology Timeline, CadenceMeter Word Frequency & Deadline
    Scheduler, Review Comments, and Orthograph Readability Linter dialogs.

Security & Rootless Invariants:
    - Strictly offline, LGPLv3 `PySide6`-first via `headless_qt` stubs with
      AnchorWAL atomic persistence for all dialog saves.

Key Exports:
    - `SnowflakeWizardDialog`, `DualSplitEditorPane`, `KnowledgeGraphDialog`,
      `ChronologyTimelineDialog`, `WordFrequencyDialog`,
      `ReviewCommentsDialog`, `ReadabilityLinterDialog`,
      `DeadlineSchedulerDialog`
"""

import os
import re
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from ..analysis.readability_linter import ReadabilityStyleLinter
from ..core.chronology import (
    ChronologyEngine,
    TimelineEvent,
    WordFrequencyAnalyzer,
    WritingLogTracker,
)
from ..core.knowledge_graph import KnowledgeGraphEngine
from ..core.logging_utils import get_logger, log_suppressed
from ..core.project import MultiWriterProject
from ..core.review_comments import ReviewManager
from ..core.snowflake_wizard import SnowflakeWizard
from .headless_qt import (
    QT_AVAILABLE,
    QTSVG_AVAILABLE,
    QtCore,
    QtGui,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSvgRenderer,
    QSvgWidget,
    Qt,
    QTextBrowser,
    QtWebEngineWidgets,
    QVBoxLayout,
    QWidget,
    can_use_webengine,
)
from .theme import get_theme_tokens, normalize_theme_mode

_logger = get_logger("ui.studio_dialogs")


class _FallbackScriveningsWidget(QWidget):
    """Minimal headless/fallback widget if ScriveningsEditor is not yet loaded."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._project = None
        self._folder_id = None
        self.loaded_item_ids: List[str] = []
        self._scenes: Dict[str, str] = {}
        self._is_dirty = False
        self.last_theme_dark: Optional[bool] = None

    def set_project(self, project: Any, folder_id: Optional[str] = None):
        self._project = project
        self._folder_id = folder_id

    def load_folder(self, project: Any, folder_id: Optional[str] = None):
        self._project = project
        self._folder_id = folder_id
        self.loaded_item_ids = []
        self._scenes.clear()
        if project is not None:
            for iid, it in project.items.items():
                if it.type == "text":
                    self.loaded_item_ids.append(iid)
                    self._scenes[iid] = project.get_text(iid)

    def get_scene_content(self, item_id: str) -> Optional[str]:
        return self._scenes.get(item_id)

    def update_scene_content(self, item_id: str, new_text: str) -> bool:
        if item_id in self._scenes or item_id in self.loaded_item_ids:
            self._scenes[item_id] = str(new_text or "")
            return True
        return False

    def save_changes(self):
        self._is_dirty = False

    def apply_theme(self, dark: bool, mode: Optional[str] = None):
        self.last_theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self.last_theme_dark = (self.last_theme_mode == "dark")


class SnowflakeWizardDialog(QDialog):
    """Modal structuring dialog around SnowflakeWizard that syncs blueprints into the Binder."""

    def __init__(
        self,
        project: Optional[MultiWriterProject],
        on_synced: Optional[Any] = None,
        dark: bool = False,
        mode: Optional[str] = None,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.project = project
        self._on_synced = on_synced
        self._theme_mode: str = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme: bool = (self._theme_mode == "dark")
        self.snowflake_path = (
            os.path.join(project.root_dir, "snowflake.json") if project else ""
        )
        if self.snowflake_path and os.path.isfile(self.snowflake_path):
            try:
                self.wizard = SnowflakeWizard.load(self.snowflake_path)
            except Exception as exc:
                log_suppressed(_logger, f"Failed loading snowflake.json from {self.snowflake_path}", exc)
                self.wizard = SnowflakeWizard()
        else:
            self.wizard = SnowflakeWizard()

        self.setWindowTitle("Snowflake Structuring Wizard")
        self.resize(680, 560)
        self._init_ui()
        self._load_fields()
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)

        form = QFormLayout()
        self.txt_logline = QLineEdit()
        self.txt_logline.setPlaceholderText("Step 1: One-sentence premise / logline...")
        form.addRow("Step 1 — Logline:", self.txt_logline)

        self.txt_setup = QLineEdit()
        self.txt_setup.setPlaceholderText("Setup...")
        form.addRow("Step 2 — Setup:", self.txt_setup)

        self.txt_d1 = QLineEdit()
        self.txt_d1.setPlaceholderText("Major Disaster 1...")
        form.addRow("Disaster 1:", self.txt_d1)

        self.txt_d2 = QLineEdit()
        self.txt_d2.setPlaceholderText("Major Disaster 2...")
        form.addRow("Disaster 2:", self.txt_d2)

        self.txt_d3 = QLineEdit()
        self.txt_d3.setPlaceholderText("Major Disaster 3...")
        form.addRow("Disaster 3:", self.txt_d3)

        self.txt_climax = QLineEdit()
        self.txt_climax.setPlaceholderText("Climax & Resolution...")
        form.addRow("Climax:", self.txt_climax)

        layout.addLayout(form)

        layout.addWidget(QLabel("<b>Step 4 — One-Page Synopsis:</b>"))
        self.txt_synopsis = QPlainTextEdit()
        self.txt_synopsis.setPlaceholderText("Expand your three-disaster arc into a full synopsis...")
        self.txt_synopsis.setMaximumHeight(100)
        layout.addWidget(self.txt_synopsis)

        # Quick Step 3 Character adder
        char_row = QHBoxLayout()
        self.txt_char_name = QLineEdit()
        self.txt_char_name.setPlaceholderText("Character name...")
        self.txt_char_goal = QLineEdit()
        self.txt_char_goal.setPlaceholderText("Story goal...")
        btn_add_char = QPushButton("+ Character")
        btn_add_char.clicked.connect(lambda _checked=False: self._add_character())
        char_row.addWidget(self.txt_char_name, 1)
        char_row.addWidget(self.txt_char_goal, 1)
        char_row.addWidget(btn_add_char)
        layout.addLayout(char_row)

        # Quick Step 6 Scene adder
        scene_row = QHBoxLayout()
        self.txt_scene_ch = QLineEdit()
        self.txt_scene_ch.setPlaceholderText("Chapter (e.g. Chapter 1)")
        self.txt_scene_title = QLineEdit()
        self.txt_scene_title.setPlaceholderText("Scene title...")
        btn_add_scene = QPushButton("+ Scene")
        btn_add_scene.clicked.connect(lambda _checked=False: self._add_scene())
        scene_row.addWidget(self.txt_scene_ch, 1)
        scene_row.addWidget(self.txt_scene_title, 1)
        scene_row.addWidget(btn_add_scene)
        layout.addLayout(scene_row)

        self.lbl_counts = QLabel("")
        layout.addWidget(self.lbl_counts)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_sync = QPushButton("Save & Sync to Binder")
        self.btn_sync.setProperty("variant", "primary")
        self.btn_sync.clicked.connect(lambda _checked=False: self.sync_to_binder())
        btn_row.addWidget(self.btn_sync)

        btn_close = QPushButton("Close")
        btn_close.clicked.connect(lambda _checked=False: self.close())
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

    def _load_fields(self) -> None:
        self.txt_logline.setText(self.wizard.logline)
        self.txt_setup.setText(self.wizard.setup)
        self.txt_d1.setText(self.wizard.disaster_1)
        self.txt_d2.setText(self.wizard.disaster_2)
        self.txt_d3.setText(self.wizard.disaster_3)
        self.txt_climax.setText(self.wizard.climax_resolution)
        self.txt_synopsis.setPlainText(self.wizard.full_synopsis)
        self._refresh_counts()

    def _refresh_counts(self) -> None:
        self.lbl_counts.setText(
            f"Blueprint contains {len(self.wizard.characters)} character(s) and {len(self.wizard.scenes)} scene(s)."
        )

    def _add_character(self) -> None:
        name = self.txt_char_name.text().strip()
        if not name:
            return
        self.wizard.add_character(name=name, goal=self.txt_char_goal.text().strip())
        self.txt_char_name.setText("")
        self.txt_char_goal.setText("")
        self._refresh_counts()

    def _add_scene(self) -> None:
        title = self.txt_scene_title.text().strip()
        if not title:
            return
        chap = self.txt_scene_ch.text().strip() or "Chapter 1"
        self.wizard.add_scene(chapter_title=chap, scene_title=title)
        self.txt_scene_title.setText("")
        self._refresh_counts()

    def sync_to_binder(self) -> bool:
        self.wizard.logline = self.txt_logline.text().strip()
        self.wizard.setup = self.txt_setup.text().strip()
        self.wizard.disaster_1 = self.txt_d1.text().strip()
        self.wizard.disaster_2 = self.txt_d2.text().strip()
        self.wizard.disaster_3 = self.txt_d3.text().strip()
        self.wizard.climax_resolution = self.txt_climax.text().strip()
        self.wizard.full_synopsis = self.txt_synopsis.toPlainText().strip()
        if not self.project:
            return False
        if self.snowflake_path:
            self.wizard.save(self.snowflake_path)
        if callable(self._on_synced):
            self._on_synced(self.wizard)
        else:
            self.wizard.sync_to_project_binder(self.project)
        self.lbl_counts.setText(
            f"Synced {len(self.wizard.characters)} character(s) and {len(self.wizard.scenes)} scene(s) to Binder."
        )
        return True

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        self.setStyleSheet(
            f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
            f"QLabel {{ color: {t['text']}; background: transparent; }}"
            f"QLineEdit, QPlainTextEdit {{ background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; padding: 4px 8px; }}"
        )
        self.lbl_counts.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px; font-weight: 600;")


_INLINE_SVG_RE = re.compile(r"<svg\b[\s\S]*?</svg>", re.IGNORECASE)


def _extract_inline_svg(html_text: str) -> Optional[str]:
    """Return the first embedded `<svg>...</svg>` block inside an HTML document, if any."""
    if not html_text:
        return None
    m = _INLINE_SVG_RE.search(html_text)
    return m.group(0) if m else None


def _apply_sepia_html_override(html_text: str, tokens: Dict[str, str]) -> str:
    """Tint light-mode HTML/SVG viewer documents to warm Book Sepia parchment tokens."""
    if not html_text:
        return html_text
    override = (
        "<style id=\"mw-sepia-override\">"
        f"html, body {{ background: {tokens['bg']} !important; color: {tokens['text']} !important; }}"
        f".bar, .header, .panel, .card, .lane, table, th, td {{ "
        f"background-color: {tokens['surface']} !important; color: {tokens['text']} !important; "
        f"border-color: {tokens['border']} !important; }}"
        f".stage, svg {{ background: {tokens['editor_bg']} !important; }}"
        "</style>"
    )
    if "</head>" in html_text:
        return html_text.replace("</head>", override + "</head>", 1)
    return override + html_text


class _SvgCapableHtmlView(QWidget):
    """
    WebEngine-free HTML/SVG viewer widget.
    When an HTML document embeds `<svg>...</svg>` and `QtSvg` (`QSvgWidget` or
    `QSvgRenderer` -> `QPixmap`) is available, renders vector SVG crisply instead
    of falling back to Qt's SVG-stripping `QTextBrowser`. Pure HTML documents
    continue to render in the internal `QTextBrowser`.
    """

    def __init__(self, parent: Any = None):
        super().__init__(parent)
        self._last_html: str = ""
        self._last_svg: Optional[str] = None
        self._render_backend: str = "text_browser"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._svg_scroll = QScrollArea(self)
        if hasattr(self._svg_scroll, "setWidgetResizable"):
            self._svg_scroll.setWidgetResizable(True)
        self._svg_widget: Any = None
        self._svg_label: Any = None
        if QTSVG_AVAILABLE and QSvgWidget is not None:
            try:
                self._svg_widget = QSvgWidget()
                self._svg_scroll.setWidget(self._svg_widget)
            except Exception as exc:
                log_suppressed(_logger, "QSvgWidget initialization failed; falling back to QSvgRenderer/QLabel", exc)
                self._svg_widget = None
        if self._svg_widget is None:
            self._svg_label = QLabel()
            if hasattr(self._svg_label, "setAlignment") and hasattr(Qt, "AlignmentFlag"):
                self._svg_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._svg_scroll.setWidget(self._svg_label)
        self._svg_scroll.setVisible(False)
        layout.addWidget(self._svg_scroll, 1)

        self._text_browser = QTextBrowser(self)
        if hasattr(self._text_browser, "setOpenExternalLinks"):
            self._text_browser.setOpenExternalLinks(False)
        layout.addWidget(self._text_browser, 1)

    def _try_render_svg(self, svg_markup: str) -> bool:
        svg_bytes = svg_markup.encode("utf-8")
        if self._svg_widget is not None and hasattr(self._svg_widget, "load"):
            try:
                payload = QtCore.QByteArray(svg_bytes) if (QT_AVAILABLE and QtCore is not None and hasattr(QtCore, "QByteArray")) else svg_bytes
                self._svg_widget.load(payload)
                self._svg_scroll.setVisible(True)
                self._text_browser.setVisible(False)
                self._render_backend = "qtsvg_widget"
                return True
            except Exception as exc:
                log_suppressed(_logger, "QSvgWidget.load failed; attempting QSvgRenderer fallback", exc)

        if QTSVG_AVAILABLE and QSvgRenderer is not None and QT_AVAILABLE and QtGui is not None and QtCore is not None:
            try:
                qbytes = QtCore.QByteArray(svg_bytes) if hasattr(QtCore, "QByteArray") else svg_bytes
                renderer = QSvgRenderer(qbytes)
                if hasattr(renderer, "isValid") and renderer.isValid():
                    size = renderer.defaultSize() if hasattr(renderer, "defaultSize") else None
                    w = max(640, int(size.width())) if (size is not None and hasattr(size, "width") and size.width() > 0) else 900
                    h = max(420, int(size.height())) if (size is not None and hasattr(size, "height") and size.height() > 0) else 600
                    pixmap = QtGui.QPixmap(w, h)
                    pixmap.fill(QtCore.Qt.GlobalColor.transparent)
                    painter = QtGui.QPainter(pixmap)
                    try:
                        renderer.render(painter)
                    finally:
                        painter.end()
                    if self._svg_label is not None and hasattr(self._svg_label, "setPixmap"):
                        self._svg_label.setPixmap(pixmap)
                    self._svg_scroll.setVisible(True)
                    self._text_browser.setVisible(False)
                    self._render_backend = "qtsvg_renderer"
                    return True
            except Exception as exc:
                log_suppressed(_logger, "QSvgRenderer -> QPixmap fallback failed", exc)
        return False

    def setHtml(self, html_text: str) -> None:
        self._last_html = str(html_text or "")
        svg_markup = _extract_inline_svg(self._last_html)
        self._last_svg = svg_markup
        if svg_markup and self._try_render_svg(svg_markup):
            return
        self._svg_scroll.setVisible(False)
        self._text_browser.setVisible(True)
        self._text_browser.setHtml(self._last_html)
        self._render_backend = "text_browser"

    def setPlainText(self, text: str) -> None:
        self._last_html = str(text or "")
        self._last_svg = None
        self._svg_scroll.setVisible(False)
        self._text_browser.setVisible(True)
        self._text_browser.setPlainText(self._last_html)
        self._render_backend = "text_browser"

    def toHtml(self) -> str:
        return self._last_html

    def toPlainText(self) -> str:
        return self._text_browser.toPlainText() if hasattr(self._text_browser, "toPlainText") else self._last_html

    def setStyleSheet(self, ss: str) -> None:
        super().setStyleSheet(ss)
        if hasattr(self._text_browser, "setStyleSheet"):
            self._text_browser.setStyleSheet(ss)
        if hasattr(self._svg_scroll, "setStyleSheet"):
            self._svg_scroll.setStyleSheet(ss)


def _create_html_view_widget(parent: Any = None) -> Tuple[Any, bool]:
    """
    Creates a QWebEngineView ONLY when `can_use_webengine()` is True (never under
    `QT_QPA_PLATFORM=offscreen` or headless mode); otherwise returns `_SvgCapableHtmlView`
    which renders inline `<svg>` via `QtSvg` (`QSvgWidget` / `QSvgRenderer` -> `QPixmap`)
    whenever QtSvg is installed and falls back cleanly to `QTextBrowser` for pure HTML.
    """
    if QT_AVAILABLE and can_use_webengine() and QtWebEngineWidgets is not None:
        view = QtWebEngineWidgets.QWebEngineView(parent)
        return view, True
    return _SvgCapableHtmlView(parent), False


def _set_html_view_content(view: Any, is_webengine: bool, html_text: str) -> None:
    if hasattr(view, "setHtml"):
        view.setHtml(html_text)
    elif hasattr(view, "setPlainText"):
        view.setPlainText(html_text)
    view._last_html = html_text


class DualSplitEditorPane(QFrame):
    """
    Synchronized read/edit secondary manuscript pane for side-by-side chapter,
    research-note, or active-document split editing.
    """

    SYNC_ACTIVE_SENTINEL = "__SYNC_ACTIVE__"

    def __init__(
        self,
        on_text_changed: Optional[Any] = None,
        on_doc_selected: Optional[Any] = None,
        on_save_clicked: Optional[Any] = None,
        on_close_clicked: Optional[Any] = None,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.setObjectName("DualSplitEditorPane")
        self._on_text_changed_cb = on_text_changed
        self._on_doc_selected_cb = on_doc_selected
        self._on_save_cb = on_save_clicked
        self._on_close_cb = on_close_clicked
        self._is_dark_theme: bool = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.header = QFrame(self)
        hdr_layout = QHBoxLayout(self.header)
        hdr_layout.setContentsMargins(8, 5, 8, 5)
        hdr_layout.setSpacing(6)

        self.lbl_title = QLabel("Split Pane:")
        hdr_layout.addWidget(self.lbl_title)

        self.cb_doc = QComboBox()
        self.cb_doc.setToolTip("Choose active-document live sync or another Binder chapter/note")
        self.cb_doc.currentIndexChanged.connect(self._handle_doc_selected)
        hdr_layout.addWidget(self.cb_doc, 1)

        self.btn_save = QPushButton("Save Pane")
        self.btn_save.setProperty("variant", "subtle")
        self.btn_save.clicked.connect(lambda: self._on_save_cb() if callable(self._on_save_cb) else None)
        hdr_layout.addWidget(self.btn_save)

        self.btn_close = QPushButton("✕")
        self.btn_close.setProperty("variant", "subtle")
        self.btn_close.setToolTip("Close Split Editor")
        self.btn_close.clicked.connect(lambda: self._on_close_cb() if callable(self._on_close_cb) else None)
        hdr_layout.addWidget(self.btn_close)

        layout.addWidget(self.header)

        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("Side-by-side manuscript / research notes editor...")
        self.editor.textChanged.connect(self._handle_text_changed)
        layout.addWidget(self.editor, 1)

        self.apply_theme(False)

    def _handle_doc_selected(self, *_args) -> None:
        if callable(self._on_doc_selected_cb):
            self._on_doc_selected_cb(self.selected_doc_id())

    def _handle_text_changed(self, *_args) -> None:
        if callable(self._on_text_changed_cb):
            self._on_text_changed_cb()

    def populate_documents(
        self,
        project: Optional[MultiWriterProject],
        selected_id: Optional[str] = None,
    ) -> None:
        target = selected_id or self.selected_doc_id() or self.SYNC_ACTIVE_SENTINEL
        self.cb_doc.blockSignals(True)
        try:
            self.cb_doc.clear()
            self.cb_doc.addItem("Sync Active Document", self.SYNC_ACTIVE_SENTINEL)
            if project and getattr(project, "items", None):
                trash_id = project.get_trash_folder_id() if hasattr(project, "get_trash_folder_id") else None
                for iid, item in project.items.items():
                    if item.type in ("folder", "trash"):
                        continue
                    if trash_id and hasattr(project, "is_descendant") and project.is_descendant(trash_id, iid):
                        continue
                    self.cb_doc.addItem(f"{item.title}", iid)
            idx = self.cb_doc.findData(target)
            self.cb_doc.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self.cb_doc.blockSignals(False)

    def selected_doc_id(self) -> str:
        val = self.cb_doc.currentData()
        return str(val) if val else self.SYNC_ACTIVE_SENTINEL

    def set_text(self, text: str) -> None:
        self.editor.blockSignals(True)
        try:
            self.editor.setPlainText(str(text or ""))
        finally:
            self.editor.blockSignals(False)

    def get_text(self) -> str:
        return self.editor.toPlainText()

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        self.setStyleSheet(
            f"QFrame#DualSplitEditorPane {{ background-color: {t['surface']}; border-left: 1px solid {t['divider']}; }}"
        )
        self.lbl_title.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px; font-weight: 600;")
        self.cb_doc.setStyleSheet(
            f"background-color: {t['input_bg']}; color: {t['text']}; border: 1px solid {t['border']}; border-radius: 5px; padding: 3px 8px;"
        )
        self.editor.setStyleSheet(
            f"background-color: {t['editor_bg']}; color: {t['text']}; border: none; padding: 16px 22px; "
            f"selection-background-color: {t['selection_bg']}; selection-color: {t['selection_text']};"
        )


class KnowledgeGraphDialog(QDialog):
    """Offline Obsidian/Logseq-style Bidirectional Knowledge Graph & Visual Canvas Studio Dialog."""

    def __init__(
        self,
        project: MultiWriterProject,
        ref_manager: Any = None,
        initial_mode: str = "graph",
        dark: bool = True,
        theme_mode: Optional[str] = None,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.project = project
        self.ref_manager = ref_manager
        self.engine = KnowledgeGraphEngine(project, ref_manager=ref_manager)
        self.mode: str = "canvas" if str(initial_mode).lower() == "canvas" else "graph"
        self._theme_mode: str = normalize_theme_mode(mode=theme_mode, dark=dark)
        self._is_dark_theme: bool = (self._theme_mode == "dark")
        self.last_html: str = ""

        self.setWindowTitle("Knowledge Graph & Visual Canvas")
        self.resize(960, 680)
        self._init_ui()
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        bar = QHBoxLayout()
        self.lbl_summary = QLabel("")
        bar.addWidget(self.lbl_summary, 1)

        self.btn_mode_graph = QPushButton("Knowledge Graph")
        self.btn_mode_graph.clicked.connect(lambda _checked=False: self.set_mode("graph"))
        bar.addWidget(self.btn_mode_graph)

        self.btn_mode_canvas = QPushButton("Visual Canvas")
        self.btn_mode_canvas.clicked.connect(lambda _checked=False: self.set_mode("canvas"))
        bar.addWidget(self.btn_mode_canvas)

        self.btn_populate_canvas = QPushButton("Populate Canvas")
        self.btn_populate_canvas.clicked.connect(lambda _checked=False: self.populate_and_save_canvas())
        bar.addWidget(self.btn_populate_canvas)

        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(lambda _checked=False: self.close())
        bar.addWidget(self.btn_close)
        layout.addLayout(bar)

        self.viewer, self._uses_webengine = _create_html_view_widget(self)
        layout.addWidget(self.viewer, 1)

    def set_mode(self, mode: str) -> str:
        self.mode = "canvas" if str(mode).lower() == "canvas" else "graph"
        return self.refresh_view()

    def populate_and_save_canvas(self) -> str:
        self.engine.populate_canvas_from_graph()
        saved = self.engine.save_canvas()
        self.mode = "canvas"
        self.refresh_view()
        return saved

    def get_node_insights(self, item_id: str) -> Dict[str, Any]:
        return {
            "outgoing": self.engine.get_outgoing_links(item_id),
            "backlinks": self.engine.get_backlinks(item_id),
            "unlinked_mentions": self.engine.get_unlinked_mentions(item_id),
        }

    def refresh_view(self) -> str:
        self.engine.rebuild()
        if self.mode == "canvas":
            if not self.engine.canvas_nodes and self.engine.nodes:
                self.engine.populate_canvas_from_graph()
            html_doc = self.engine.render_canvas_html(dark=self._is_dark_theme)
        else:
            html_doc = self.engine.render_graph_html(dark=self._is_dark_theme)
        if getattr(self, "_theme_mode", "light") == "sepia":
            html_doc = _apply_sepia_html_override(html_doc, get_theme_tokens(False, mode="sepia"))
        self.last_html = html_doc
        _set_html_view_content(self.viewer, self._uses_webengine, html_doc)
        self.lbl_summary.setText(
            f"Nodes: {len(self.engine.nodes)} • Links: {len(self.engine.edges)} • "
            f"Canvas Cards: {len(self.engine.canvas_nodes)} • Unresolved: {len(self.engine.unresolved_links)}"
        )
        return html_doc

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        self.setStyleSheet(f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}")
        self.lbl_summary.setStyleSheet(f"color: {t['text']}; font-weight: 600;")
        if hasattr(self.viewer, "setStyleSheet"):
            self.viewer.setStyleSheet(
                f"background-color: {t['editor_bg']}; color: {t['text']}; border: 1px solid {t['border']};"
            )
        self.refresh_view()


class ChronologyTimelineDialog(QDialog):
    """Aeon-Style Chronology Timeline, Character Ages & Paradox Checker Studio Dialog."""

    def __init__(
        self,
        project: MultiWriterProject,
        dark: bool = True,
        mode: Optional[str] = None,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.project = project
        self.engine = ChronologyEngine(project)
        self._theme_mode: str = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme: bool = (self._theme_mode == "dark")
        self.last_html: str = ""
        self.last_paradoxes: List[Dict[str, Any]] = []

        self.setWindowTitle("Aeon Chronology Timeline & Paradox Checker")
        self.resize(960, 680)
        self._init_ui()
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Quick add-event toolbar
        add_row = QHBoxLayout()
        self.txt_title = QLineEdit()
        self.txt_title.setPlaceholderText("Event title...")
        add_row.addWidget(self.txt_title, 2)

        self.txt_date = QLineEdit()
        self.txt_date.setPlaceholderText("Date (YYYY-MM-DD or Era Year)")
        add_row.addWidget(self.txt_date, 1)

        self.txt_thread = QLineEdit()
        self.txt_thread.setPlaceholderText("Thread (Main)")
        add_row.addWidget(self.txt_thread, 1)

        self.txt_participants = QLineEdit()
        self.txt_participants.setPlaceholderText("Participants (comma-separated)")
        add_row.addWidget(self.txt_participants, 1)

        self.txt_location = QLineEdit()
        self.txt_location.setPlaceholderText("Location")
        add_row.addWidget(self.txt_location, 1)

        self.btn_add_event = QPushButton("+ Add Event")
        self.btn_add_event.setProperty("variant", "primary")
        self.btn_add_event.clicked.connect(lambda _checked=False: self._on_add_event_clicked())
        add_row.addWidget(self.btn_add_event)
        layout.addLayout(add_row)

        self.lbl_paradox_summary = QLabel("")
        layout.addWidget(self.lbl_paradox_summary)

        self.viewer, self._uses_webengine = _create_html_view_widget(self)
        layout.addWidget(self.viewer, 1)

        footer = QHBoxLayout()
        self.btn_check_paradoxes = QPushButton("Re-Check Paradoxes")
        self.btn_check_paradoxes.clicked.connect(lambda _checked=False: self.refresh_timeline())
        footer.addWidget(self.btn_check_paradoxes)
        footer.addStretch(1)
        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(lambda _checked=False: self.close())
        footer.addWidget(self.btn_close)
        layout.addLayout(footer)

    def _on_add_event_clicked(self) -> None:
        title = self.txt_title.text().strip()
        if not title:
            return
        participants = [p.strip() for p in self.txt_participants.text().split(",") if p.strip()]
        loc = self.txt_location.text().strip()
        self.add_timeline_event(
            title=title,
            start_date=self.txt_date.text().strip() or "2026-01-01",
            thread=self.txt_thread.text().strip() or "Main",
            participants=participants,
            locations=[loc] if loc else [],
        )
        self.txt_title.setText("")

    def add_timeline_event(
        self,
        title: str,
        start_date: Any,
        *,
        thread: str = "Main",
        participants: Optional[List[str]] = None,
        locations: Optional[List[str]] = None,
        time_of_day: str = "",
        duration_minutes: int = 0,
        depends_on: Optional[List[str]] = None,
    ) -> TimelineEvent:
        ev = TimelineEvent(
            title=title,
            start_date=start_date,
            thread=thread,
            participants=participants or [],
            locations=locations or [],
            time_of_day=time_of_day,
            duration_minutes=duration_minutes,
            depends_on=depends_on or [],
        )
        self.engine.add_event(ev, auto_save=True)
        self.refresh_timeline()
        return ev

    def check_paradoxes(self) -> List[Dict[str, Any]]:
        self.last_paradoxes = self.engine.detect_paradoxes()
        return list(self.last_paradoxes)

    def refresh_timeline(self) -> str:
        self.last_paradoxes = self.engine.detect_paradoxes()
        html_doc = self.engine.render_timeline_html(
            dark=self._is_dark_theme,
            title=f"{self.project.title} — Chronology Timeline",
        )
        if getattr(self, "_theme_mode", "light") == "sepia":
            html_doc = _apply_sepia_html_override(html_doc, get_theme_tokens(False, mode="sepia"))
        self.last_html = html_doc
        _set_html_view_content(self.viewer, self._uses_webengine, html_doc)
        self.lbl_paradox_summary.setText(
            f"Events: {len(self.engine.events)} • Threads: {len(self.engine.build_thread_lanes())} • "
            f"Paradoxes Detected: {len(self.last_paradoxes)}"
        )
        return html_doc

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        self.setStyleSheet(
            f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
            f"QLineEdit {{ background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; padding: 4px 8px; }}"
        )
        if hasattr(self.viewer, "setStyleSheet"):
            self.viewer.setStyleSheet(
                f"background-color: {t['editor_bg']}; color: {t['text']}; border: 1px solid {t['border']};"
            )
        self.lbl_paradox_summary.setStyleSheet(
            f"color: {t['danger'] if self.last_paradoxes else t['success']}; font-weight: 600;"
        )
        self.refresh_timeline()


class WordFrequencyDialog(QDialog):
    """Manuskript-Style Word & N-Gram Frequency / Repetition Heatmap Studio Dialog."""

    def __init__(
        self,
        project: MultiWriterProject,
        dark: bool = True,
        mode: Optional[str] = None,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.project = project
        self._theme_mode: str = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme: bool = (self._theme_mode == "dark")
        self.last_analysis: Dict[str, Any] = {}
        self.last_html: str = ""

        self.setWindowTitle("Manuskript Word-Frequency & Repetition Heatmap")
        self.resize(860, 620)
        self._init_ui()
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        ctrl = QHBoxLayout()
        self.lbl_stats = QLabel("")
        ctrl.addWidget(self.lbl_stats, 1)

        self.chk_stopwords = QCheckBox("Include Stopwords")
        self.chk_stopwords.setChecked(False)
        self.chk_stopwords.toggled.connect(lambda _c=False: self.refresh_analysis())
        ctrl.addWidget(self.chk_stopwords)

        self.btn_refresh = QPushButton("Refresh")
        # Wrap clicked(bool=False) so Qt never passes top_n=False (0) and wipes the heatmap!
        self.btn_refresh.clicked.connect(lambda _checked=False: self.refresh_analysis())
        ctrl.addWidget(self.btn_refresh)

        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(lambda _checked=False: self.close())
        ctrl.addWidget(self.btn_close)
        layout.addLayout(ctrl)

        self.viewer, self._uses_webengine = _create_html_view_widget(self)
        layout.addWidget(self.viewer, 1)

    def refresh_analysis(self, top_n: int = 30) -> Dict[str, Any]:
        self.last_analysis = WordFrequencyAnalyzer.analyze_project_frequencies(
            self.project,
            top_n=top_n,
            include_stopwords=bool(self.chk_stopwords.isChecked()),
        )
        html_doc = WordFrequencyAnalyzer.render_heatmap_html(
            self.last_analysis,
            dark=self._is_dark_theme,
        )
        if getattr(self, "_theme_mode", "light") == "sepia":
            html_doc = _apply_sepia_html_override(html_doc, get_theme_tokens(False, mode="sepia"))
        self.last_html = html_doc
        _set_html_view_content(self.viewer, self._uses_webengine, self.last_html)
        self.lbl_stats.setText(
            f"Total Words: {self.last_analysis.get('total_words', 0):,} • "
            f"Unique: {self.last_analysis.get('unique_words', 0):,} • "
            f"Overused Words: {len(self.last_analysis.get('overused_words', []))} • "
            f"Repeated Bigrams: {len(self.last_analysis.get('overused_bigrams', []))}"
        )
        return self.last_analysis

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        self.setStyleSheet(f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}")
        self.lbl_stats.setStyleSheet(f"color: {t['text']}; font-weight: 600;")
        self.chk_stopwords.setStyleSheet(f"color: {t['text']};")
        if hasattr(self.viewer, "setStyleSheet"):
            self.viewer.setStyleSheet(
                f"background-color: {t['editor_bg']}; color: {t['text']}; border: 1px solid {t['border']};"
            )
        self.refresh_analysis()


class ReviewCommentsDialog(QDialog):
    """Margin Comments & Track Changes Review Studio Dialog backed by ReviewManager."""

    def __init__(
        self,
        project: MultiWriterProject,
        doc_id: Optional[str] = None,
        dark: bool = True,
        default_author: Optional[str] = None,
        mode: Optional[str] = None,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.project = project
        self.doc_id = doc_id
        self.default_author = (default_author or "").strip() or None
        self.manager = ReviewManager(project.root_dir)
        self._theme_mode: str = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme: bool = (self._theme_mode == "dark")

        self.setWindowTitle("Margin Comments & Track Changes")
        self.resize(740, 580)
        self._init_ui()
        self.refresh_lists()
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.lbl_header = QLabel("<b>Margin Comments & Tracked Revisions</b>")
        layout.addWidget(self.lbl_header)

        add_cmt_row = QHBoxLayout()
        self.txt_comment_quote = QLineEdit()
        self.txt_comment_quote.setPlaceholderText("Anchored quote (optional)")
        add_cmt_row.addWidget(self.txt_comment_quote, 1)

        self.txt_comment_body = QLineEdit()
        self.txt_comment_body.setPlaceholderText("Add margin comment...")
        add_cmt_row.addWidget(self.txt_comment_body, 2)

        self.btn_add_comment = QPushButton("+ Comment")
        self.btn_add_comment.setProperty("variant", "primary")
        self.btn_add_comment.clicked.connect(lambda _checked=False: self._on_add_comment_clicked())
        add_cmt_row.addWidget(self.btn_add_comment)
        layout.addLayout(add_cmt_row)

        self.list_comments = QListWidget()
        layout.addWidget(self.list_comments, 1)

        cmt_actions = QHBoxLayout()
        self.btn_resolve_comment = QPushButton("Resolve Selected")
        self.btn_resolve_comment.clicked.connect(lambda _checked=False: self._on_resolve_selected_comment())
        cmt_actions.addWidget(self.btn_resolve_comment)
        cmt_actions.addStretch(1)
        layout.addLayout(cmt_actions)

        self.lbl_changes = QLabel("<b>Tracked Changes (Insertions / Deletions):</b>")
        layout.addWidget(self.lbl_changes)

        self.list_changes = QListWidget()
        layout.addWidget(self.list_changes, 1)

        chg_actions = QHBoxLayout()
        self.btn_accept_change = QPushButton("Accept Change")
        self.btn_accept_change.clicked.connect(lambda _checked=False: self._on_accept_selected_change())
        chg_actions.addWidget(self.btn_accept_change)

        self.btn_reject_change = QPushButton("Reject Change")
        self.btn_reject_change.clicked.connect(lambda _checked=False: self._on_reject_selected_change())
        chg_actions.addWidget(self.btn_reject_change)

        chg_actions.addStretch(1)
        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(lambda _checked=False: self.close())
        chg_actions.addWidget(self.btn_close)
        layout.addLayout(chg_actions)

    def _on_add_comment_clicked(self) -> None:
        body = self.txt_comment_body.text().strip()
        if not body:
            return
        self.add_comment(body, quote=self.txt_comment_quote.text().strip())
        self.txt_comment_body.setText("")
        self.txt_comment_quote.setText("")

    def _on_resolve_selected_comment(self) -> None:
        item = self.list_comments.currentItem()
        if item is not None:
            cid = item.data(Qt.ItemDataRole.UserRole)
            if cid:
                self.resolve_comment(str(cid), resolved=True)

    def _on_accept_selected_change(self) -> None:
        item = self.list_changes.currentItem()
        if item is not None:
            chid = item.data(Qt.ItemDataRole.UserRole)
            if chid:
                self.accept_change(str(chid))

    def _on_reject_selected_change(self) -> None:
        item = self.list_changes.currentItem()
        if item is not None:
            chid = item.data(Qt.ItemDataRole.UserRole)
            if chid:
                self.reject_change(str(chid))

    def add_comment(
        self,
        text: str,
        *,
        quote: str = "",
        line_no: int = 1,
        author: Optional[str] = None,
        doc_id: Optional[str] = None,
    ):
        target_doc = doc_id or self.doc_id or "active"
        eff_author = (
            (author or "").strip()
            or self.default_author
            or getattr(self.project, "author", None)
            or "Author"
        )
        cmt = self.manager.add_comment(target_doc, author=eff_author, text=text, quote=quote, line_no=line_no)
        self.refresh_lists()
        return cmt

    def resolve_comment(self, comment_id: str, resolved: bool = True):
        res = self.manager.resolve_comment(comment_id, resolved=resolved)
        self.refresh_lists()
        return res

    def record_track_change(
        self,
        change_type: str,
        text: str,
        *,
        line_no: int = 1,
        author: Optional[str] = None,
        doc_id: Optional[str] = None,
    ):
        target_doc = doc_id or self.doc_id or "active"
        eff_author = (
            (author or "").strip()
            or self.default_author
            or getattr(self.project, "author", None)
            or "Author"
        )
        chg = self.manager.record_change(target_doc, change_type, text, author=eff_author, line_no=line_no)
        self.refresh_lists()
        return chg

    def accept_change(self, change_id: str):
        res = self.manager.accept_change(change_id)
        self.refresh_lists()
        return res

    def reject_change(self, change_id: str):
        res = self.manager.reject_change(change_id)
        self.refresh_lists()
        return res

    def refresh_lists(self) -> None:
        self.list_comments.clear()
        for c in self.manager.list_comments(doc_id=self.doc_id):
            badge = "[RESOLVED] " if c.resolved else ""
            li = QListWidgetItem(f"{badge}L{c.line_no} ({c.author}): {c.text}")
            li.setData(Qt.ItemDataRole.UserRole, c.id)
            self.list_comments.addItem(li)

        self.list_changes.clear()
        for ch in self.manager.list_changes(doc_id=self.doc_id):
            tag = "INS" if ch.change_type == "ins" else "DEL"
            li = QListWidgetItem(f"[{tag} · {ch.status.upper()}] L{ch.line_no} ({ch.author}): {ch.text}")
            li.setData(Qt.ItemDataRole.UserRole, ch.id)
            self.list_changes.addItem(li)

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        self.setStyleSheet(
            f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
            f"QLineEdit {{ background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; padding: 4px 8px; }}"
        )
        list_css = f"background-color: {t['input_bg']}; color: {t['text']}; border: 1px solid {t['border']};"
        self.list_comments.setStyleSheet(list_css)
        self.list_changes.setStyleSheet(list_css)
        self.lbl_header.setStyleSheet(f"color: {t['text']};")
        self.lbl_changes.setStyleSheet(f"color: {t['text']};")


class ReadabilityLinterDialog(QDialog):
    """Hemingway / Vale Readability & Style-Rule Linter Studio Dialog."""

    def __init__(
        self,
        project: Optional[MultiWriterProject],
        text: str = "",
        dark: bool = True,
        mode: Optional[str] = None,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.project = project
        self.source_text = text or ""
        self.linter = ReadabilityStyleLinter(
            project_root=getattr(project, "root_dir", None) if project else None
        )
        self.last_report: Dict[str, Any] = {}
        self._theme_mode: str = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme: bool = (self._theme_mode == "dark")

        self.setWindowTitle("Hemingway / Vale Readability & Style Linter")
        self.resize(720, 560)
        self._init_ui()
        self.run_lint()
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        top = QHBoxLayout()
        top.addWidget(QLabel("Spelling Lock:"))
        self.cb_spelling = QComboBox()
        self.cb_spelling.addItem("British English (en-GB)", "en-GB")
        self.cb_spelling.addItem("American English (en-US)", "en-US")
        self.cb_spelling.addItem("Off", "off")
        self.cb_spelling.currentIndexChanged.connect(lambda _i=0: self.run_lint())
        top.addWidget(self.cb_spelling)

        self.btn_run = QPushButton("Re-Scan")
        self.btn_run.setProperty("variant", "primary")
        self.btn_run.clicked.connect(lambda: self.run_lint())
        top.addWidget(self.btn_run)
        top.addStretch(1)
        layout.addLayout(top)

        self.lbl_metrics = QLabel("")
        layout.addWidget(self.lbl_metrics)

        self.txt_report = QPlainTextEdit()
        self.txt_report.setReadOnly(True)
        layout.addWidget(self.txt_report, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.close)
        btn_row.addWidget(self.btn_close)
        layout.addLayout(btn_row)

    def run_lint(
        self,
        text: Optional[str] = None,
        spelling_standard: Optional[str] = None,
    ) -> Dict[str, Any]:
        target_text = self.source_text if text is None else str(text)
        std = spelling_standard if spelling_standard is not None else str(self.cb_spelling.currentData() or "en-GB")
        report = self.linter.analyze_text(target_text, spelling_standard=std)
        self.last_report = report

        self.lbl_metrics.setText(
            f"Flesch Ease: {report['flesch_reading_ease']:.1f} • "
            f"FK Grade: {report['flesch_kincaid_grade']:.1f} • "
            f"Gunning Fog: {report['gunning_fog']:.1f} • "
            f"Words: {report['words']:,} • Highlights: {report['total_highlights']}"
        )
        lines = [f"Spelling Lock: {report.get('spelling_standard') or 'Off'}"]
        counts = report.get("category_counts") or {}
        if counts:
            lines.append("Category Breakdown: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
        lines.append("")
        highlights = report.get("highlights") or []
        if not highlights:
            lines.append("PASS — No readability or style warnings detected.")
        else:
            for idx, h in enumerate(highlights[:60], 1):
                lines.append(
                    f"{idx}. [L{h['line_no']} · {h['category']}] {h['suggestion']} (\"{h['excerpt']}\")"
                )
        self.txt_report.setPlainText("\n".join(lines))
        return report

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        self.setStyleSheet(
            f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
            f"QComboBox {{ background-color: {t['input_bg']}; color: {t['text']}; border: 1px solid {t['border']}; }}"
        )
        self.lbl_metrics.setStyleSheet(f"color: {t['text']}; font-weight: 600;")
        self.txt_report.setStyleSheet(
            f"background-color: {t['input_bg']}; color: {t['text']}; border: 1px solid {t['border']};"
        )


class DeadlineSchedulerDialog(QDialog):
    """Writing Log & Deadline Word-Goal Scheduler Studio Dialog backed by WritingLogTracker."""

    def __init__(
        self,
        project: MultiWriterProject,
        tracker: Optional[WritingLogTracker] = None,
        deadline_iso: str = "",
        writing_days_per_week: int = 5,
        on_updated: Optional[Any] = None,
        dark: bool = True,
        mode: Optional[str] = None,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.project = project
        self.tracker = tracker or WritingLogTracker(project.root_dir)
        self._on_updated = on_updated
        self._theme_mode: str = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme: bool = (self._theme_mode == "dark")
        self.last_plan: Dict[str, Any] = {}

        default_deadline = deadline_iso or (date.today() + timedelta(days=30)).isoformat()
        self.setWindowTitle("Deadline Word-Goal Scheduler")
        self.resize(560, 420)
        self._init_ui(default_deadline, writing_days_per_week)
        self.compute_plan()
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    def _init_ui(self, default_deadline: str, writing_days_per_week: int) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        form = QFormLayout()
        self.spin_target = QSpinBox()
        self.spin_target.setRange(100, 1000000)
        self.spin_target.setValue(max(1000, int(getattr(self.project, "target_word_count", 50000) or 50000)))
        form.addRow("Target Word Count:", self.spin_target)

        self.txt_deadline = QLineEdit()
        self.txt_deadline.setText(default_deadline)
        self.txt_deadline.setPlaceholderText("YYYY-MM-DD")
        form.addRow("Deadline (YYYY-MM-DD):", self.txt_deadline)

        self.spin_days_per_week = QSpinBox()
        self.spin_days_per_week.setRange(1, 7)
        self.spin_days_per_week.setValue(max(1, min(7, int(writing_days_per_week))))
        form.addRow("Writing Days / Week:", self.spin_days_per_week)
        layout.addLayout(form)

        self.txt_plan = QPlainTextEdit()
        self.txt_plan.setReadOnly(True)
        layout.addWidget(self.txt_plan, 1)

        btn_row = QHBoxLayout()
        self.btn_log_today = QPushButton("Log Today's Words")
        self.btn_log_today.clicked.connect(lambda: self.log_today_words())
        btn_row.addWidget(self.btn_log_today)

        self.btn_calc = QPushButton("Recalculate Plan")
        self.btn_calc.setProperty("variant", "primary")
        self.btn_calc.clicked.connect(lambda: self.compute_plan())
        btn_row.addWidget(self.btn_calc)

        btn_row.addStretch(1)
        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.close)
        btn_row.addWidget(self.btn_close)
        layout.addLayout(btn_row)

    def log_today_words(
        self,
        total_words: Optional[int] = None,
        date_str: Optional[str] = None,
    ) -> Dict[str, Any]:
        words = int(total_words) if total_words is not None else self.project.get_manuscript_total_words()
        entry = self.tracker.record_daily_words(words, date_str=date_str)
        self.compute_plan()
        return entry

    def compute_plan(self, today_iso: Optional[str] = None) -> Dict[str, Any]:
        current_words = self.project.get_manuscript_total_words()
        target_words = int(self.spin_target.value())
        deadline = self.txt_deadline.text().strip() or (date.today() + timedelta(days=30)).isoformat()
        wdpw = int(self.spin_days_per_week.value())
        try:
            plan = self.tracker.calculate_deadline_plan(
                current_words=current_words,
                target_words=target_words,
                deadline_iso=deadline,
                writing_days_per_week=wdpw,
                today_iso=today_iso,
            )
            self.last_plan = plan
            self.project.target_word_count = target_words
            lines = [
                f"Current Manuscript: {current_words:,} / {target_words:,} words",
                f"Remaining Words: {plan['remaining_words']:,}",
                f"Writing Days Left: {plan['writing_days_left']} ({plan['calendar_days_left']} calendar days)",
                f"Required Daily Quota: {plan['words_per_writing_day']:,} words / writing day",
                f"Average Daily Pace: {plan['average_daily_pace']:,.1f} words/day • Streak: {plan['streak_days']} day(s)",
                f"Status: {plan['status_text']}",
            ]
            self.txt_plan.setPlainText("\n".join(lines))
            if callable(self._on_updated):
                self._on_updated(deadline, wdpw, plan)
            return plan
        except Exception as exc:
            self.txt_plan.setPlainText(f"Invalid deadline date ({deadline}): {exc}")
            return {}

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        self.setStyleSheet(
            f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
            f"QLineEdit, QSpinBox {{ background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; }}"
        )
        self.txt_plan.setStyleSheet(
            f"background-color: {t['input_bg']}; color: {t['text']}; border: 1px solid {t['border']};"
        )
