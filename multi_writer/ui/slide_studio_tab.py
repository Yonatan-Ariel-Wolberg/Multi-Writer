r"""
Multi-Writer — Offline Visual Slide Deck Studio Tab (.pptx / Markdown)
======================================================================
Module:       multi_writer.ui.slide_studio_tab
Layer:        Desktop UI
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: multi_writer.export.pptx_export, multi_writer.ui.{headless_qt,
              qt_compat, theme}, multi_writer.core.logging_utils

Purpose:
    Provides an offline 3-pane PowerPoint / LibreOffice Impress slide deck
    authoring studio inside Multi-Writer:
      - Top Toolbar: Presentation Theme (`Academic Light`, `Midnight Dark`,
        `Editorial Sepia`), Aspect Ratio (`16:9`, `4:3`), `Export .pptx`,
        `Import .pptx`, and `Push to Manuscript`.
      - Left Pane: Slide outline/thumbnail sorter (`QListWidget`) with
        `+ Slide`, `Duplicate`, `Move Up`, `Move Down`, `Delete`, and
        `Sync from Manuscript`.
      - Center Pane: Live HTML/SVG scaled 16:9 (or 4:3) slide canvas preview
        alongside structured Title, Subtitle, Layout selector, Image Picker,
        and Markdown Body controls.
      - Bottom Pane: Speaker Notes editor with live slide counter and word
        count telemetry.

Key Invariants & Design Notes:
    - Full Light (`"light"`), Dark (`"dark"`), and Book Sepia (`"sepia"`) UI
      theming via `apply_theme(theme_name)` using `get_theme_tokens()`.
    - Runs identically under PySide6 (LGPLv3), PyQt6, and headless CI mode
      via `multi_writer.ui.headless_qt` + `multi_writer.ui.qt_compat`.
    - Zero silent `except ...: pass` handlers; recovered failures are logged
      with `log_suppressed`.
"""

from __future__ import annotations

import copy
import os
import re
import shutil
import tempfile
from typing import Any, Dict, List, Optional, Sequence

from ..core.logging_utils import get_logger, log_suppressed
from ..data_studio.smart_diagrams import DIAGRAM_METADATA, DIAGRAM_TYPES, SmartDiagramEngine
from ..export.pptx_export import PptxExporter, SlideItem, VALID_LAYOUTS, VALID_TRANSITIONS
from .headless_qt import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTextBrowser,
    QWidget,
    Qt,
    QVBoxLayout,
)
from .qt_compat import Signal
from .theme import get_theme_tokens, normalize_theme_mode

_logger = get_logger("ui.slide_studio_tab")

_LAYOUT_LABELS: Dict[str, str] = {
    "title": "Title Slide",
    "title_content": "Title & Content",
    "two_column": "Two Columns",
    "figure": "Figure / Diagram",
    "table": "Data Table",
    "blank": "Blank Canvas",
}

_THEME_CHOICES: List[tuple] = [
    ("Academic Light", "academic_light"),
    ("Midnight Dark", "midnight_dark"),
    ("Editorial Sepia", "editorial_sepia"),
]

_ASPECT_CHOICES: List[str] = ["16:9", "4:3"]

_TRANSITION_LABELS: Dict[str, str] = {
    "none": "None",
    "fade": "Fade",
    "push": "Push",
    "wipe": "Wipe",
    "cut": "Cut",
    "split": "Split",
}


def _count_words(text: str) -> int:
    """Count whitespace-separated lexical word tokens safely."""
    if not text:
        return 0
    return len(re.findall(r"\b\w+\b", text))


class SlideDeckStudioTab(QWidget):
    """3-pane offline PowerPoint/Impress slide authoring studio widget."""

    slides_synced_to_markdown = Signal(str)
    status_message = Signal(str)
    sync_from_manuscript_requested = Signal()

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.setObjectName("SlideDeckStudioTab")

        self._slides: List[SlideItem] = [
            SlideItem(
                title="Presentation Title",
                subtitle="Subtitle or Author / Affiliation",
                body_markdown="",
                speaker_notes="Introduce the key objective of this presentation.",
                layout="title",
            )
        ]
        self._current_index: int = 0
        self._base_dir: Optional[str] = None
        self._deck_title: str = "Presentation"
        self._deck_author: str = ""
        self._slide_theme: str = "academic_light"
        self._aspect_ratio: str = "16:9"
        self._ui_theme_mode: str = "light"
        self._loading_form: bool = False
        self._last_preview_html: str = ""
        self._smart_diagram_tmp_dir: Optional[str] = None
        self._smart_diagram_counter: int = 0

        self._build_ui()
        self._refresh_slide_list(select_index=0)
        self.apply_theme("light")

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(6)

        # ---- Top Toolbar ----
        self.toolbar_frame = QFrame(self)
        self.toolbar_frame.setObjectName("SlideStudioToolbar")
        tb_layout = QHBoxLayout(self.toolbar_frame)
        tb_layout.setContentsMargins(8, 6, 8, 6)
        tb_layout.setSpacing(8)

        lbl_theme = QLabel("Theme:", self.toolbar_frame)
        self.cb_theme = QComboBox(self.toolbar_frame)
        self.cb_theme.setObjectName("SlideThemeCombo")
        for label, key in _THEME_CHOICES:
            self.cb_theme.addItem(label, key)
        self.cb_theme.currentIndexChanged.connect(self._on_slide_theme_changed)

        lbl_aspect = QLabel("Aspect:", self.toolbar_frame)
        self.cb_aspect = QComboBox(self.toolbar_frame)
        self.cb_aspect.setObjectName("SlideAspectCombo")
        for ratio in _ASPECT_CHOICES:
            self.cb_aspect.addItem(ratio, ratio)
        self.cb_aspect.currentIndexChanged.connect(self._on_aspect_changed)

        self.btn_export_pptx = QPushButton("Export .pptx", self.toolbar_frame)
        self.btn_export_pptx.setObjectName("SlideExportBtn")
        self.btn_export_pptx.clicked.connect(self._on_export_pptx_clicked)

        self.btn_import_pptx = QPushButton("Import .pptx", self.toolbar_frame)
        self.btn_import_pptx.setObjectName("SlideImportBtn")
        self.btn_import_pptx.clicked.connect(self._on_import_pptx_clicked)

        self.btn_push_manuscript = QPushButton("Push to Manuscript", self.toolbar_frame)
        self.btn_push_manuscript.setObjectName("SlidePushBtn")
        self.btn_push_manuscript.clicked.connect(self._on_push_to_manuscript_clicked)

        tb_layout.addWidget(lbl_theme)
        tb_layout.addWidget(self.cb_theme)
        tb_layout.addWidget(lbl_aspect)
        tb_layout.addWidget(self.cb_aspect)
        tb_layout.addStretch(1)
        tb_layout.addWidget(self.btn_import_pptx)
        tb_layout.addWidget(self.btn_export_pptx)
        tb_layout.addWidget(self.btn_push_manuscript)
        root_layout.addWidget(self.toolbar_frame)

        # ---- Main Horizontal Splitter (Left Sorter | Center + Bottom) ----
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.main_splitter.setChildrenCollapsible(False)

        # Left Pane: Slide Outline / Thumbnail Sorter
        self.left_pane = QFrame(self.main_splitter)
        self.left_pane.setObjectName("SlideOutlinePane")
        left_layout = QVBoxLayout(self.left_pane)
        left_layout.setContentsMargins(6, 6, 6, 6)
        left_layout.setSpacing(6)

        self.lbl_slides_header = QLabel("Slide Deck Outline", self.left_pane)
        self.lbl_slides_header.setObjectName("SlidePaneTitle")
        left_layout.addWidget(self.lbl_slides_header)

        sorter_row1 = QHBoxLayout()
        sorter_row1.setSpacing(4)
        self.btn_add_slide = QPushButton("+ Slide", self.left_pane)
        self.btn_add_slide.clicked.connect(self._on_add_slide_clicked)
        self.btn_duplicate_slide = QPushButton("Duplicate", self.left_pane)
        self.btn_duplicate_slide.clicked.connect(self._on_duplicate_slide_clicked)
        sorter_row1.addWidget(self.btn_add_slide)
        sorter_row1.addWidget(self.btn_duplicate_slide)
        left_layout.addLayout(sorter_row1)

        sorter_row2 = QHBoxLayout()
        sorter_row2.setSpacing(4)
        self.btn_move_up = QPushButton("Move Up", self.left_pane)
        self.btn_move_up.clicked.connect(self._on_move_up_clicked)
        self.btn_move_down = QPushButton("Move Down", self.left_pane)
        self.btn_move_down.clicked.connect(self._on_move_down_clicked)
        self.btn_delete_slide = QPushButton("Delete", self.left_pane)
        self.btn_delete_slide.clicked.connect(self._on_delete_slide_clicked)
        sorter_row2.addWidget(self.btn_move_up)
        sorter_row2.addWidget(self.btn_move_down)
        sorter_row2.addWidget(self.btn_delete_slide)
        left_layout.addLayout(sorter_row2)

        self.btn_sync_from_manuscript = QPushButton("Sync from Manuscript", self.left_pane)
        self.btn_sync_from_manuscript.clicked.connect(self._on_sync_from_manuscript_clicked)
        left_layout.addWidget(self.btn_sync_from_manuscript)

        self.slide_list = QListWidget(self.left_pane)
        self.slide_list.setObjectName("SlideSorterList")
        self.slide_list.itemClicked.connect(self._on_slide_item_clicked)
        if hasattr(self.slide_list, "currentRowChanged"):
            self.slide_list.currentRowChanged.connect(self._on_slide_row_changed)
        left_layout.addWidget(self.slide_list)
        self.main_splitter.addWidget(self.left_pane)

        # Right/Center Vertical Splitter (Center Preview+Editor | Bottom Speaker Notes)
        self.right_splitter = QSplitter(Qt.Orientation.Vertical, self.main_splitter)
        self.right_splitter.setChildrenCollapsible(False)

        # Center Pane: Live 16:9 Preview + Structured Slide Editor
        self.center_pane = QFrame(self.right_splitter)
        self.center_pane.setObjectName("SlideCenterPane")
        center_layout = QVBoxLayout(self.center_pane)
        center_layout.setContentsMargins(6, 6, 6, 6)
        center_layout.setSpacing(6)

        self.center_inner_splitter = QSplitter(Qt.Orientation.Horizontal, self.center_pane)
        self.center_inner_splitter.setChildrenCollapsible(False)

        # Live Canvas Preview Panel
        self.preview_container = QFrame(self.center_inner_splitter)
        self.preview_container.setObjectName("SlideCanvasFrame")
        prev_layout = QVBoxLayout(self.preview_container)
        prev_layout.setContentsMargins(4, 4, 4, 4)
        prev_layout.setSpacing(4)
        self.lbl_preview_title = QLabel("Live Slide Canvas Preview", self.preview_container)
        self.lbl_preview_title.setObjectName("SlidePaneTitle")
        prev_layout.addWidget(self.lbl_preview_title)
        self.preview_browser = QTextBrowser(self.preview_container)
        self.preview_browser.setObjectName("SlidePreviewBrowser")
        self.preview_browser.setOpenExternalLinks(False)
        prev_layout.addWidget(self.preview_browser)
        self.center_inner_splitter.addWidget(self.preview_container)

        # Structured Slide Controls Panel
        self.editor_container = QFrame(self.center_inner_splitter)
        self.editor_container.setObjectName("SlideControlsFrame")
        ed_layout = QVBoxLayout(self.editor_container)
        ed_layout.setContentsMargins(6, 4, 6, 4)
        ed_layout.setSpacing(6)

        self.lbl_editor_title = QLabel("Slide Content & Structure", self.editor_container)
        self.lbl_editor_title.setObjectName("SlidePaneTitle")
        ed_layout.addWidget(self.lbl_editor_title)

        form = QFormLayout()
        form.setSpacing(6)

        self.title_edit = QLineEdit(self.editor_container)
        self.title_edit.setPlaceholderText("Slide heading...")
        self.title_edit.textChanged.connect(self._on_form_field_changed)
        form.addRow("Title:", self.title_edit)

        self.subtitle_edit = QLineEdit(self.editor_container)
        self.subtitle_edit.setPlaceholderText("Optional subtitle or takeaway...")
        self.subtitle_edit.textChanged.connect(self._on_form_field_changed)
        form.addRow("Subtitle:", self.subtitle_edit)

        self.layout_combo = QComboBox(self.editor_container)
        for lay_key in VALID_LAYOUTS:
            self.layout_combo.addItem(_LAYOUT_LABELS.get(lay_key, lay_key), lay_key)
        self.layout_combo.currentIndexChanged.connect(self._on_form_field_changed)
        form.addRow("Layout:", self.layout_combo)

        trans_row = QHBoxLayout()
        trans_row.setSpacing(6)
        self.transition_combo = QComboBox(self.editor_container)
        self.transition_combo.setObjectName("SlideTransitionCombo")
        for tr_key in VALID_TRANSITIONS:
            self.transition_combo.addItem(_TRANSITION_LABELS.get(tr_key, tr_key.title()), tr_key)
        self.transition_combo.currentIndexChanged.connect(self._on_form_field_changed)

        self.transition_ms_spin = QSpinBox(self.editor_container)
        self.transition_ms_spin.setObjectName("SlideTransitionMsSpin")
        self.transition_ms_spin.setRange(100, 10000)
        self.transition_ms_spin.setValue(500)
        if hasattr(self.transition_ms_spin, "setSuffix"):
            self.transition_ms_spin.setSuffix(" ms")
        if hasattr(self.transition_ms_spin, "valueChanged"):
            self.transition_ms_spin.valueChanged.connect(self._on_form_field_changed)

        self.bullet_reveal_check = QCheckBox("Bullet-by-Bullet Click Reveal", self.editor_container)
        self.bullet_reveal_check.setObjectName("SlideBulletRevealCheck")
        if hasattr(self.bullet_reveal_check, "toggled"):
            self.bullet_reveal_check.toggled.connect(self._on_form_field_changed)
        elif hasattr(self.bullet_reveal_check, "stateChanged"):
            self.bullet_reveal_check.stateChanged.connect(self._on_form_field_changed)

        trans_row.addWidget(self.transition_combo)
        trans_row.addWidget(self.transition_ms_spin)
        trans_row.addWidget(self.bullet_reveal_check)
        form.addRow("Transition:", trans_row)

        img_row = QHBoxLayout()
        img_row.setSpacing(4)
        self.image_path_edit = QLineEdit(self.editor_container)
        self.image_path_edit.setPlaceholderText("Optional .svg, .png, or .jpg path...")
        self.image_path_edit.textChanged.connect(self._on_form_field_changed)
        self.btn_pick_image = QPushButton("Pick Image", self.editor_container)
        self.btn_pick_image.clicked.connect(self._on_pick_image_clicked)
        img_row.addWidget(self.image_path_edit)
        img_row.addWidget(self.btn_pick_image)
        form.addRow("Image:", img_row)

        diag_row = QHBoxLayout()
        diag_row.setSpacing(4)
        self.smart_diagram_combo = QComboBox(self.editor_container)
        self.smart_diagram_combo.setObjectName("SlideSmartDiagramCombo")
        for diag_key in DIAGRAM_TYPES:
            self.smart_diagram_combo.addItem(DIAGRAM_METADATA[diag_key]["label"], diag_key)
        self.btn_insert_smart_diagram = QPushButton("Insert Smart Diagram", self.editor_container)
        self.btn_insert_smart_diagram.setObjectName("SlideInsertSmartDiagramBtn")
        self.btn_insert_smart_diagram.clicked.connect(self._on_insert_smart_diagram_clicked)
        diag_row.addWidget(self.smart_diagram_combo)
        diag_row.addWidget(self.btn_insert_smart_diagram)
        form.addRow("Smart Diagram:", diag_row)

        ed_layout.addLayout(form)

        lbl_body = QLabel("Markdown Body (bullets, **bold**, tables, or ```mermaid):", self.editor_container)
        ed_layout.addWidget(lbl_body)

        self.body_edit = QPlainTextEdit(self.editor_container)
        self.body_edit.setObjectName("SlideBodyEditor")
        self.body_edit.setPlaceholderText("- Key point 1\n- Key point 2\n\n| Metric | Value |\n| --- | --- |\n| F1 | 0.94 |")
        self.body_edit.textChanged.connect(self._on_form_field_changed)
        ed_layout.addWidget(self.body_edit)

        self.center_inner_splitter.addWidget(self.editor_container)
        self.center_inner_splitter.setSizes([520, 420])
        center_layout.addWidget(self.center_inner_splitter)
        self.right_splitter.addWidget(self.center_pane)

        # Bottom Pane: Speaker Notes + Slide Counter / Word Count
        self.bottom_pane = QFrame(self.right_splitter)
        self.bottom_pane.setObjectName("SlideNotesPane")
        bot_layout = QVBoxLayout(self.bottom_pane)
        bot_layout.setContentsMargins(6, 6, 6, 6)
        bot_layout.setSpacing(4)

        notes_hdr = QHBoxLayout()
        self.lbl_notes_title = QLabel("Speaker Notes", self.bottom_pane)
        self.lbl_notes_title.setObjectName("SlidePaneTitle")
        self.stats_label = QLabel("Slide 1 / 1  ·  0 words", self.bottom_pane)
        self.stats_label.setObjectName("SlideStatsLabel")
        notes_hdr.addWidget(self.lbl_notes_title)
        notes_hdr.addStretch(1)
        notes_hdr.addWidget(self.stats_label)
        bot_layout.addLayout(notes_hdr)

        self.notes_edit = QPlainTextEdit(self.bottom_pane)
        self.notes_edit.setObjectName("SlideNotesEditor")
        self.notes_edit.setPlaceholderText("Add presenter cues, timing targets, and key talking points...")
        self.notes_edit.setMaximumHeight(160)
        self.notes_edit.textChanged.connect(self._on_form_field_changed)
        bot_layout.addWidget(self.notes_edit)

        self.right_splitter.addWidget(self.bottom_pane)
        self.right_splitter.setSizes([460, 140])

        self.main_splitter.addWidget(self.right_splitter)
        self.main_splitter.setSizes([240, 960])
        root_layout.addWidget(self.main_splitter)

    # ------------------------------------------------------------------
    # Public Shared Interface Contract
    # ------------------------------------------------------------------

    def load_from_markdown(self, md_text: str, base_dir: Optional[str] = None) -> int:
        """Load slides from Markdown text into the studio and return slide count."""
        self._base_dir = os.path.abspath(base_dir) if base_dir else None
        parsed = PptxExporter.markdown_to_slides(md_text)
        if parsed:
            self._slides = parsed
            if parsed[0].title:
                self._deck_title = parsed[0].title
        else:
            self._slides = [
                SlideItem(
                    title="Slide 1",
                    body_markdown="",
                    speaker_notes="",
                    layout="title",
                )
            ]
        self._refresh_slide_list(select_index=0)
        count = len(self._slides)
        self.status_message.emit(f"Loaded {count} slide(s) from Markdown.")
        return count

    def get_slides(self) -> List[SlideItem]:
        """Flush active editor controls and return a defensive copy of the slide deck."""
        self._flush_form_to_current_slide()
        return [copy.deepcopy(s) for s in self._slides]

    def to_markdown(self) -> str:
        """Serialize the current slide deck back to clean slide Markdown."""
        self._flush_form_to_current_slide()
        return PptxExporter.slides_to_markdown(self._slides)

    def export_pptx_to(self, output_path: str, theme: Optional[str] = None) -> str:
        """Export the current slide deck to an OOXML `.pptx` file and return `output_path`."""
        self._flush_form_to_current_slide()
        eff_theme = theme if theme is not None else self._slide_theme
        deck_title = self._slides[0].title if (self._slides and self._slides[0].title) else self._deck_title
        out = PptxExporter.export_pptx(
            slides=self._slides,
            output_path=output_path,
            title=deck_title or "Presentation",
            author=self._deck_author,
            theme=eff_theme,
            aspect=self._aspect_ratio,
            base_dir=self._base_dir,
        )
        self.status_message.emit(f"Exported {len(self._slides)} slide(s) to {out}")
        return out

    def import_pptx_from(self, pptx_path: str) -> int:
        """Import an existing `.pptx` file into the studio and return slide count."""
        imported = PptxExporter.import_pptx(pptx_path)
        self._base_dir = os.path.dirname(os.path.abspath(pptx_path))
        if imported:
            self._slides = imported
            if imported[0].title:
                self._deck_title = imported[0].title
        else:
            self._slides = [SlideItem(title="Imported Slide 1", layout="title_content")]
        self._refresh_slide_list(select_index=0)
        count = len(self._slides)
        self.status_message.emit(f"Imported {count} slide(s) from {os.path.basename(pptx_path)}")
        return count

    def apply_theme(self, theme_name: Any = "light", mode: Optional[str] = None) -> None:
        """Apply Light (`'light'`), Dark (`'dark'`), or Book Sepia (`'sepia'`) styling to the tab."""
        if isinstance(theme_name, bool):
            ui_mode = normalize_theme_mode(mode=mode, dark=theme_name)
        else:
            raw_key = str(theme_name or mode or "light").strip().lower()
            alias_ui = {
                "light": "light",
                "academic_light": "light",
                "dark": "dark",
                "midnight_dark": "dark",
                "sepia": "sepia",
                "editorial_sepia": "sepia",
            }
            ui_mode = alias_ui.get(raw_key, normalize_theme_mode(mode=raw_key, dark=False))

        self._ui_theme_mode = ui_mode
        tokens = get_theme_tokens(dark=(ui_mode == "dark"), mode=ui_mode)

        qss = (
            f"#SlideDeckStudioTab {{ background: {tokens['bg']}; color: {tokens['text']}; }}\n"
            f"#SlideStudioToolbar, #SlideOutlinePane, #SlideCenterPane, #SlideNotesPane, "
            f"#SlideCanvasFrame, #SlideControlsFrame {{\n"
            f"  background: {tokens['surface']};\n"
            f"  border: 1px solid {tokens['border']};\n"
            f"  border-radius: 6px;\n"
            f"  color: {tokens['text']};\n"
            f"}}\n"
            f"#SlidePaneTitle {{ font-weight: 600; color: {tokens['text']}; }}\n"
            f"#SlideStatsLabel {{ color: {tokens['text_muted']}; font-size: 12px; }}\n"
            f"#SlideDeckStudioTab QLineEdit, #SlideDeckStudioTab QPlainTextEdit, "
            f"#SlideDeckStudioTab QListWidget, #SlideDeckStudioTab QComboBox, "
            f"#SlideDeckStudioTab QTextBrowser {{\n"
            f"  background: {tokens['input_bg']};\n"
            f"  color: {tokens['text']};\n"
            f"  border: 1px solid {tokens['border']};\n"
            f"  border-radius: 4px;\n"
            f"  padding: 4px 6px;\n"
            f"}}\n"
            f"#SlideDeckStudioTab QListWidget::item:selected {{\n"
            f"  background: {tokens['selection_bg']};\n"
            f"  color: {tokens['selection_text']};\n"
            f"}}\n"
            f"#SlideDeckStudioTab QPushButton {{\n"
            f"  background: {tokens['surface_alt']};\n"
            f"  color: {tokens['text']};\n"
            f"  border: 1px solid {tokens['border']};\n"
            f"  border-radius: 4px;\n"
            f"  padding: 4px 10px;\n"
            f"}}\n"
            f"#SlideDeckStudioTab QPushButton:hover {{\n"
            f"  background: {tokens['hover_bg']};\n"
            f"  border-color: {tokens['accent']};\n"
            f"}}\n"
            f"#SlideExportBtn, #SlidePushBtn {{\n"
            f"  background: {tokens['accent']};\n"
            f"  color: #ffffff;\n"
            f"  border-color: {tokens['accent']};\n"
            f"}}\n"
        )
        self.setStyleSheet(qss)
        self._update_preview_and_stats()

    # ------------------------------------------------------------------
    # Slide Deck Manipulation API
    # ------------------------------------------------------------------

    def select_slide(self, index: int) -> None:
        """Select slide `index`, flushing edits from the previous slide and refreshing preview."""
        if not self._slides:
            return
        clamped = max(0, min(int(index), len(self._slides) - 1))
        if clamped != self._current_index:
            self._flush_form_to_current_slide()
        self._current_index = clamped
        prev_loading = self._loading_form
        self._loading_form = True
        try:
            self.slide_list.setCurrentRow(clamped)
        finally:
            self._loading_form = prev_loading
        self._load_current_slide_into_form()

    def add_slide(self, title: Optional[str] = None, layout: str = "title_content") -> int:
        """Append or insert a new slide after the current selection and return its index."""
        self._flush_form_to_current_slide()
        new_num = len(self._slides) + 1
        new_slide = SlideItem(
            title=title if title is not None else f"Slide {new_num}",
            body_markdown="- Key point 1\n- Key point 2",
            speaker_notes="",
            layout=layout,
        )
        insert_at = min(len(self._slides), self._current_index + 1) if self._slides else 0
        self._slides.insert(insert_at, new_slide)
        self._refresh_slide_list(select_index=insert_at)
        self.status_message.emit(f"Added slide {insert_at + 1}: {new_slide.title}")
        return insert_at

    def duplicate_current_slide(self) -> int:
        """Duplicate the currently selected slide directly below it and return the new index."""
        self._flush_form_to_current_slide()
        if not self._slides:
            return self.add_slide()
        src = self._slides[self._current_index]
        clone = copy.deepcopy(src)
        clone.title = f"{src.title} (Copy)" if src.title else "Slide Copy"
        insert_at = self._current_index + 1
        self._slides.insert(insert_at, clone)
        self._refresh_slide_list(select_index=insert_at)
        self.status_message.emit(f"Duplicated slide {self._current_index} -> {insert_at + 1}")
        return insert_at

    def move_current_slide_up(self) -> int:
        """Move the currently selected slide one position earlier and return its new index."""
        self._flush_form_to_current_slide()
        idx = self._current_index
        if idx <= 0 or idx >= len(self._slides):
            return idx
        self._slides[idx - 1], self._slides[idx] = self._slides[idx], self._slides[idx - 1]
        self._refresh_slide_list(select_index=idx - 1)
        self.status_message.emit(f"Moved slide to position {idx}")
        return idx - 1

    def move_current_slide_down(self) -> int:
        """Move the currently selected slide one position later and return its new index."""
        self._flush_form_to_current_slide()
        idx = self._current_index
        if idx < 0 or idx >= len(self._slides) - 1:
            return idx
        self._slides[idx + 1], self._slides[idx] = self._slides[idx], self._slides[idx + 1]
        self._refresh_slide_list(select_index=idx + 1)
        self.status_message.emit(f"Moved slide to position {idx + 2}")
        return idx + 1

    def delete_current_slide(self) -> int:
        """Delete the currently selected slide (keeping at least one blank slide) and return active index."""
        self._flush_form_to_current_slide()
        if not self._slides:
            return 0
        if len(self._slides) == 1:
            self._slides[0] = SlideItem(title="Slide 1", layout="title")
            self._refresh_slide_list(select_index=0)
            self.status_message.emit("Cleared last remaining slide.")
            return 0
        del self._slides[self._current_index]
        new_idx = min(self._current_index, len(self._slides) - 1)
        self._refresh_slide_list(select_index=new_idx)
        self.status_message.emit(f"Deleted slide; {len(self._slides)} slide(s) remaining.")
        return new_idx

    def push_to_markdown(self) -> str:
        """Serialize the deck to Markdown and emit `slides_synced_to_markdown`."""
        md = self.to_markdown()
        self.slides_synced_to_markdown.emit(md)
        self.status_message.emit(f"Synced {len(self._slides)} slide(s) to manuscript Markdown.")
        return md

    def set_slide_theme(self, theme_key: str) -> None:
        """Set the presentation slide export/preview theme (`academic_light`, `midnight_dark`, `editorial_sepia`)."""
        resolved_key, _spec = PptxExporter.resolve_theme(theme_key)
        self._slide_theme = resolved_key
        idx = self.cb_theme.findData(resolved_key)
        if idx >= 0 and idx != self.cb_theme.currentIndex():
            self.cb_theme.setCurrentIndex(idx)
        self._update_preview_and_stats()

    def set_aspect_ratio(self, aspect: str) -> None:
        """Set the presentation aspect ratio (`16:9` or `4:3`)."""
        ratio = aspect if aspect in _ASPECT_CHOICES else "16:9"
        self._aspect_ratio = ratio
        idx = self.cb_aspect.findData(ratio)
        if idx >= 0 and idx != self.cb_aspect.currentIndex():
            self.cb_aspect.setCurrentIndex(idx)
        self._update_preview_and_stats()

    def set_slide_transition(self, transition: str, transition_ms: int = 500) -> None:
        """Set transition style (`none`/`fade`/`push`/`wipe`/`cut`/`split`) and duration on active slide."""
        norm = str(transition or "none").strip().lower()
        if norm not in VALID_TRANSITIONS:
            norm = "none"
        ms_val = max(100, min(10000, int(transition_ms)))
        tr_idx = self.transition_combo.findData(norm)
        if tr_idx >= 0:
            self.transition_combo.setCurrentIndex(tr_idx)
        self.transition_ms_spin.setValue(ms_val)
        self._flush_form_to_current_slide()
        self._update_preview_and_stats()

    def set_bullet_reveal(self, enabled: bool) -> None:
        """Enable or disable click-triggered bullet-by-bullet reveal on the active slide."""
        self.bullet_reveal_check.setChecked(bool(enabled))
        self._flush_form_to_current_slide()
        self._update_preview_and_stats()

    def insert_smart_diagram(
        self,
        diagram_type: Optional[str] = None,
        *,
        title: Optional[str] = None,
        items: Optional[Sequence[Any]] = None,
        palette: Optional[str] = None,
        output_dir: Optional[str] = None,
    ) -> str:
        """Generate a pure-MIT vector Smart Diagram SVG and attach it to the active slide."""
        self._flush_form_to_current_slide()
        chosen = diagram_type or str(self.smart_diagram_combo.currentData() or "process_chevron")
        if chosen not in DIAGRAM_TYPES:
            chosen = "process_chevron"

        slide = self._slides[self._current_index] if self._slides else SlideItem(title="Diagram", layout="figure")
        eff_title = title if title is not None else (slide.title or DIAGRAM_METADATA[chosen]["default_title"])
        eff_palette = palette or (
            "midnight_dark"
            if self._slide_theme == "midnight_dark"
            else ("editorial_sepia" if self._slide_theme == "editorial_sepia" else "okabe_ito")
        )

        # Derive diagram items from slide bullets if explicit items were not provided
        eff_items = list(items) if items is not None else None
        if eff_items is None and slide.body_markdown.strip():
            extracted = [
                re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", ln).strip()
                for ln in slide.body_markdown.splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
            if len(extracted) >= 2:
                eff_items = extracted[:8]

        svg_str = SmartDiagramEngine.render_svg(
            chosen,
            items=eff_items,
            title=eff_title,
            palette=eff_palette,
        )

        target_dir = output_dir or self._base_dir
        if not target_dir:
            if not self._smart_diagram_tmp_dir or not os.path.isdir(self._smart_diagram_tmp_dir):
                self._smart_diagram_tmp_dir = tempfile.mkdtemp(prefix="mw_slide_diagrams_")
            target_dir = self._smart_diagram_tmp_dir

        self._smart_diagram_counter += 1
        stem = f"smart_{chosen}_{self._smart_diagram_counter}"
        svg_path = os.path.join(target_dir, f"{stem}.svg")
        SmartDiagramEngine.export_svg(svg_str, svg_path)

        if self._slides and 0 <= self._current_index < len(self._slides):
            slide.image_path = svg_path
            if not slide.body_markdown.strip() and slide.layout in ("title_content", "blank"):
                slide.layout = "figure"
            self._load_current_slide_into_form()

        self.status_message.emit(f"Inserted Smart Diagram ({DIAGRAM_METADATA[chosen]['label']}) into slide.")
        return svg_path

    def shutdown(self) -> None:
        """Cleanly flush state and remove temporary Smart Diagram staging dir prior to disposal."""
        try:
            self._flush_form_to_current_slide()
        except Exception as exc:
            log_suppressed(_logger, "Failed flushing slide editor state during shutdown", exc)
        tmp_dir = self._smart_diagram_tmp_dir
        self._smart_diagram_tmp_dir = None
        if tmp_dir and os.path.isdir(tmp_dir):
            try:
                shutil.rmtree(tmp_dir)
            except OSError as exc:
                log_suppressed(_logger, f"Failed cleaning up temporary slide diagram dir {tmp_dir}", exc)

    # ------------------------------------------------------------------
    # Internal Synchronization & Event Handlers
    # ------------------------------------------------------------------

    def _format_outline_label(self, idx: int, slide: SlideItem) -> str:
        title_str = (slide.title or f"Slide {idx + 1}").strip()
        if len(title_str) > 34:
            title_str = title_str[:31] + "..."
        notes_flag = " [N]" if slide.speaker_notes.strip() else ""
        return f"{idx + 1:02d}. {title_str} ({slide.layout}){notes_flag}"

    def _refresh_slide_list(self, select_index: Optional[int] = None) -> None:
        prev_loading = self._loading_form
        self._loading_form = True
        try:
            self.slide_list.clear()
            for idx, slide in enumerate(self._slides):
                item = QListWidgetItem(self._format_outline_label(idx, slide))
                item.setData(Qt.ItemDataRole.UserRole, idx)
                self.slide_list.addItem(item)
            if self._slides:
                target = self._current_index if select_index is None else int(select_index)
                target = max(0, min(target, len(self._slides) - 1))
                self._current_index = target
                self.slide_list.setCurrentRow(target)
        finally:
            self._loading_form = prev_loading
        self._load_current_slide_into_form()

    def _load_current_slide_into_form(self) -> None:
        if not self._slides or not (0 <= self._current_index < len(self._slides)):
            return
        slide = self._slides[self._current_index]
        self._loading_form = True
        try:
            self.title_edit.setText(slide.title)
            self.subtitle_edit.setText(slide.subtitle)
            lay_idx = self.layout_combo.findData(slide.layout)
            if lay_idx >= 0:
                self.layout_combo.setCurrentIndex(lay_idx)
            tr_idx = self.transition_combo.findData(slide.transition)
            if tr_idx >= 0:
                self.transition_combo.setCurrentIndex(tr_idx)
            self.transition_ms_spin.setValue(int(slide.transition_ms))
            self.bullet_reveal_check.setChecked(bool(slide.bullet_reveal))
            self.image_path_edit.setText(slide.image_path)
            self.body_edit.setPlainText(slide.body_markdown)
            self.notes_edit.setPlainText(slide.speaker_notes)
        finally:
            self._loading_form = False
        self._update_preview_and_stats()

    def _flush_form_to_current_slide(self) -> None:
        if self._loading_form or not self._slides or not (0 <= self._current_index < len(self._slides)):
            return
        slide = self._slides[self._current_index]
        slide.title = self.title_edit.text()
        slide.subtitle = self.subtitle_edit.text()
        lay_data = self.layout_combo.currentData()
        if isinstance(lay_data, str) and lay_data in VALID_LAYOUTS:
            slide.layout = lay_data
        tr_data = self.transition_combo.currentData()
        if isinstance(tr_data, str) and tr_data in VALID_TRANSITIONS:
            slide.transition = tr_data
        slide.transition_ms = max(100, min(10000, int(self.transition_ms_spin.value())))
        slide.bullet_reveal = bool(self.bullet_reveal_check.isChecked())
        slide.image_path = self.image_path_edit.text().strip()
        slide.body_markdown = self.body_edit.toPlainText()
        slide.speaker_notes = self.notes_edit.toPlainText()

        # Keep outline item label synchronized
        list_item = self.slide_list.item(self._current_index)
        if list_item is not None:
            new_lbl = self._format_outline_label(self._current_index, slide)
            if hasattr(list_item, "setText"):
                list_item.setText(new_lbl)
            elif hasattr(list_item, "_text"):
                list_item._text = new_lbl

    def _update_preview_and_stats(self) -> None:
        if not self._slides or not (0 <= self._current_index < len(self._slides)):
            self.stats_label.setText("Slide 0 / 0  ·  0 words")
            return
        slide = self._slides[self._current_index]
        total = len(self._slides)
        preview_html = PptxExporter.render_slide_preview_html(
            slide=slide,
            theme=self._slide_theme,
            aspect=self._aspect_ratio,
            slide_num=self._current_index + 1,
            total_slides=total,
            base_dir=self._base_dir,
        )
        self._last_preview_html = preview_html
        self.preview_browser.setHtml(preview_html)

        slide_words = (
            _count_words(slide.title)
            + _count_words(slide.subtitle)
            + _count_words(slide.body_markdown)
        )
        notes_words = _count_words(slide.speaker_notes)
        deck_words = sum(
            _count_words(s.title) + _count_words(s.subtitle) + _count_words(s.body_markdown)
            for s in self._slides
        )
        self.stats_label.setText(
            f"Slide {self._current_index + 1} / {total}  ·  "
            f"{slide_words} slide words ({notes_words} notes)  ·  {deck_words} deck words"
        )

    # ---- Qt Slot Wrappers (click(bool=False) safe) ----

    def _on_form_field_changed(self, *_args: Any) -> None:
        if self._loading_form:
            return
        self._flush_form_to_current_slide()
        self._update_preview_and_stats()

    def _on_slide_item_clicked(self, item: Any) -> None:
        if self._loading_form or item is None:
            return
        idx = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(idx, int):
            self.select_slide(idx)

    def _on_slide_row_changed(self, row: int) -> None:
        if self._loading_form:
            return
        if isinstance(row, int) and 0 <= row < len(self._slides):
            self.select_slide(row)

    def _on_slide_theme_changed(self, *_args: Any) -> None:
        key = self.cb_theme.currentData()
        if isinstance(key, str) and key in PptxExporter.THEMES:
            self._slide_theme = key
            self._update_preview_and_stats()

    def _on_aspect_changed(self, *_args: Any) -> None:
        ratio = self.cb_aspect.currentData()
        if isinstance(ratio, str) and ratio in _ASPECT_CHOICES:
            self._aspect_ratio = ratio
            self._update_preview_and_stats()

    def _on_add_slide_clicked(self, _checked: bool = False) -> None:
        self.add_slide()

    def _on_duplicate_slide_clicked(self, _checked: bool = False) -> None:
        self.duplicate_current_slide()

    def _on_move_up_clicked(self, _checked: bool = False) -> None:
        self.move_current_slide_up()

    def _on_move_down_clicked(self, _checked: bool = False) -> None:
        self.move_current_slide_down()

    def _on_delete_slide_clicked(self, _checked: bool = False) -> None:
        self.delete_current_slide()

    def _on_sync_from_manuscript_clicked(self, _checked: bool = False) -> None:
        self.sync_from_manuscript_requested.emit()
        self.status_message.emit("Requested slide sync from active manuscript.")

    def _on_push_to_manuscript_clicked(self, _checked: bool = False) -> None:
        self.push_to_markdown()

    def _on_pick_image_clicked(self, _checked: bool = False) -> None:
        try:
            start_dir = self._base_dir or os.getcwd()
            path, _flt = QFileDialog.getOpenFileName(
                self,
                "Select Slide Figure / Image",
                start_dir,
                "Images (*.svg *.png *.jpg *.jpeg);;All Files (*)",
            )
            if path:
                self.image_path_edit.setText(path)
        except Exception as exc:
            log_suppressed(_logger, "Image picker dialog failed in SlideDeckStudioTab", exc)

    def _on_insert_smart_diagram_clicked(self, _checked: bool = False) -> None:
        try:
            self.insert_smart_diagram()
        except Exception as exc:
            log_suppressed(_logger, "Smart Diagram insertion failed in SlideDeckStudioTab", exc)
            QMessageBox.warning(self, "Smart Diagram Error", f"Could not insert Smart Diagram:\n{exc}")

    def _on_export_pptx_clicked(self, _checked: bool = False) -> None:
        try:
            start_dir = self._base_dir or os.getcwd()
            default_path = os.path.join(start_dir, "presentation.pptx")
            out_path, _flt = QFileDialog.getSaveFileName(
                self,
                "Export PowerPoint Presentation (.pptx)",
                default_path,
                "PowerPoint Presentation (*.pptx)",
            )
            if not out_path:
                return
            if not out_path.lower().endswith(".pptx"):
                out_path += ".pptx"
            self.export_pptx_to(out_path)
        except Exception as exc:
            log_suppressed(_logger, "Interactive .pptx export failed", exc)
            QMessageBox.warning(self, "PowerPoint Export Error", f"Could not export .pptx:\n{exc}")

    def _on_import_pptx_clicked(self, _checked: bool = False) -> None:
        try:
            start_dir = self._base_dir or os.getcwd()
            in_path, _flt = QFileDialog.getOpenFileName(
                self,
                "Import PowerPoint Presentation (.pptx)",
                start_dir,
                "PowerPoint Presentation (*.pptx)",
            )
            if not in_path:
                return
            self.import_pptx_from(in_path)
        except Exception as exc:
            log_suppressed(_logger, "Interactive .pptx import failed", exc)
            QMessageBox.warning(self, "PowerPoint Import Error", f"Could not import .pptx:\n{exc}")


__all__ = ["SlideDeckStudioTab"]
