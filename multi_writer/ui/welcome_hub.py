"""
Multi-Writer — Calm Editorial Quick-Start Welcome Hub Dialog
======================================================================
Module:       multi_writer.ui.welcome_hub
Layer:        Desktop UI
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (os, typing); multi_writer.core.logging_utils;
              multi_writer.ui.{focus_presets, headless_qt, theme};
              lazy multi_writer.core.i18n & multi_writer.ui.accessibility

Purpose:
    Provides a distraction-free, editorial `WelcomeHubDialog` giving new and
    returning authors immediate orientation without visual clutter:
      - Multi-Writer offline status badge:
        `100% Offline • Zero Telemetry • Commercial-Safe MIT`
      - 1-click Workspace Focus Preset cards (all 5 curated presets)
      - 5 Quick-Start Project Templates:
          1. PhD Thesis
          2. Journal Article
          3. Novel Manuscript
          4. Data & SQL Notebook
          5. Executive Report & Slides
      - Recent Projects quick-open list
      - "Show on startup" checkbox

Key Invariants & Design Notes:
    - 100% headless-safe and real PySide6-safe via `headless_qt` + `Signal`.
    - Emits clean signals (`preset_selected`, `template_selected`,
      `open_recent_requested`, `show_on_startup_changed`) and supports direct
      callback hooks.
    - Full 3-theme parity (`light` Warm Paper, `dark` Midnight Slate, `sepia`
      Book Sepia) and live 6-locale compatibility (`retranslate_widget_tree`).
    - Zero silent `except ...: pass` handlers and zero external network calls.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from .focus_presets import (
    DEFAULT_FOCUS_PRESET_ID,
    FOCUS_PRESET_LIST,
    FocusPreset,
    FocusPresetManager,
)
from .headless_qt import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
    Qt,
    Signal,
)
from .theme import get_theme_tokens, normalize_theme_mode

_logger = get_logger("ui.welcome_hub")

OFFLINE_STATUS_BADGE_TEXT: str = "100% Offline • Zero Telemetry • Commercial-Safe MIT"

QUICK_START_TEMPLATES: Tuple[Dict[str, str], ...] = (
    {
        "id": "phd_thesis",
        "title": "PhD Thesis",
        "subtitle": "Multi-chapter LaTeX & Word dissertation scaffold with BibTeX & tables.",
        "project_template": "academic",
        "gallery_template_id": "academic_thesis",
        "recommended_preset": "academic_latex",
    },
    {
        "id": "journal_article",
        "title": "Journal Article",
        "subtitle": "IMRaD peer-reviewed manuscript with citations, equations, and diff view.",
        "project_template": "academic",
        "gallery_template_id": "academic_article",
        "recommended_preset": "academic_latex",
    },
    {
        "id": "novel_manuscript",
        "title": "Novel Manuscript",
        "subtitle": "Chapter/scene binder, Scrivenings, corkboard cards, timeline & cast.",
        "project_template": "novel",
        "gallery_template_id": "fiction_novel",
        "recommended_preset": "novel_scrivener",
    },
    {
        "id": "data_sql_notebook",
        "title": "Data & SQL Notebook",
        "subtitle": "Reproducible Data Studio spreadsheets, offline SQLite, and notebooks.",
        "project_template": "academic",
        "gallery_template_id": "technical_report",
        "recommended_preset": "data_sql_notebooks",
    },
    {
        "id": "executive_report_slides",
        "title": "Executive Report & Slides",
        "subtitle": "Board-ready Word report synchronized with a PowerPoint slide deck.",
        "project_template": "empty",
        "gallery_template_id": "business_report",
        "recommended_preset": "office_suite",
    },
)


class WelcomeHubDialog(QDialog):
    """Calm, editorial Quick-Start Welcome Hub for Focus Presets, Templates & Recent Projects."""

    preset_selected = Signal(str)
    template_selected = Signal(str)
    open_recent_requested = Signal(str)
    show_on_startup_changed = Signal(bool)

    def __init__(
        self,
        *,
        recent_projects: Optional[Sequence[str]] = None,
        active_preset: str = DEFAULT_FOCUS_PRESET_ID,
        show_on_startup: bool = True,
        dark: bool = False,
        mode: Optional[str] = None,
        locale: Optional[str] = None,
        close_on_select: bool = False,
        on_preset_selected: Optional[Callable[[str], Any]] = None,
        on_template_selected: Optional[Callable[[str], Any]] = None,
        on_open_recent: Optional[Callable[[str], Any]] = None,
        on_show_on_startup_changed: Optional[Callable[[bool], Any]] = None,
        on_open_shortcuts: Optional[Callable[[], Any]] = None,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self._theme_mode: str = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme: bool = self._theme_mode == "dark"
        self._locale: str = str(locale or "en").strip().lower() or "en"
        self._close_on_select: bool = bool(close_on_select)
        self._on_open_shortcuts = on_open_shortcuts

        self.active_preset_id: str = (
            FocusPresetManager.resolve_preset_id(active_preset)
            if FocusPresetManager.is_valid_preset(active_preset)
            else DEFAULT_FOCUS_PRESET_ID
        )
        self.selected_preset_id: Optional[str] = None
        self.selected_template_id: Optional[str] = None
        self.selected_recent_path: Optional[str] = None

        self._recent_projects: List[str] = [str(p) for p in (recent_projects or []) if str(p).strip()]
        self.preset_cards: Dict[str, QPushButton] = {}
        self.template_buttons: Dict[str, QPushButton] = {}

        self.setObjectName("WelcomeHubDialog")
        self.setWindowTitle("Welcome to Multi-Writer — Quick-Start Hub")
        self.resize(820, 610)

        self._init_ui(show_on_startup=bool(show_on_startup))

        if callable(on_preset_selected):
            self.preset_selected.connect(on_preset_selected)
        if callable(on_template_selected):
            self.template_selected.connect(on_template_selected)
        if callable(on_open_recent):
            self.open_recent_requested.connect(on_open_recent)
        if callable(on_show_on_startup_changed):
            self.show_on_startup_changed.connect(on_show_on_startup_changed)

        self.apply_theme(dark=self._is_dark_theme, mode=self._theme_mode)
        if self._locale and self._locale != "en":
            self.retranslate_ui(self._locale)
        self._apply_accessibility()

    def _init_ui(self, *, show_on_startup: bool) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(14)

        # 1. Editorial Header & Offline Status Badge
        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(3)

        self.lbl_title = QLabel("Multi-Writer", self)
        self.lbl_title.setObjectName("WelcomeHubTitle")
        self.lbl_subtitle = QLabel(
            "Choose a calm workspace focus preset, launch a starter template, or reopen a recent manuscript.",
            self,
        )
        self.lbl_subtitle.setObjectName("WelcomeHubSubtitle")
        title_col.addWidget(self.lbl_title)
        title_col.addWidget(self.lbl_subtitle)
        header_row.addLayout(title_col, 1)

        self.offline_badge = QLabel(OFFLINE_STATUS_BADGE_TEXT, self)
        self.offline_badge.setObjectName("WelcomeOfflineBadge")
        self.offline_badge.setToolTip(
            "Multi-Writer runs 100% locally with zero cloud telemetry under the MIT license."
        )
        header_row.addWidget(self.offline_badge)
        root.addLayout(header_row)

        # Scrollable main body for comfortable 1366x768 rendering
        self.scroll_area = QScrollArea(self)
        self.scroll_area.setObjectName("WelcomeHubScrollArea")
        self.scroll_area.setWidgetResizable(True)
        body_widget = QWidget(self.scroll_area)
        body_layout = QVBoxLayout(body_widget)
        body_layout.setContentsMargins(2, 4, 2, 4)
        body_layout.setSpacing(14)

        # 2. Workspace Focus Presets (5 1-Click Cards)
        self.lbl_presets_heading = QLabel("Workspace Focus Presets", body_widget)
        self.lbl_presets_heading.setObjectName("WelcomeSectionHeading")
        body_layout.addWidget(self.lbl_presets_heading)

        preset_row_top = QHBoxLayout()
        preset_row_top.setSpacing(10)
        preset_row_bottom = QHBoxLayout()
        preset_row_bottom.setSpacing(10)

        for idx, preset in enumerate(FOCUS_PRESET_LIST):
            card_btn = self._create_preset_card(preset, body_widget)
            self.preset_cards[preset.id] = card_btn
            if idx < 3:
                preset_row_top.addWidget(card_btn, 1)
            else:
                preset_row_bottom.addWidget(card_btn, 1)

        body_layout.addLayout(preset_row_top)
        body_layout.addLayout(preset_row_bottom)

        # 3. Quick-Start Project Templates & Recent Projects (Two-Column Split)
        lower_row = QHBoxLayout()
        lower_row.setSpacing(14)

        # Left: Quick-Start Project Templates (5 templates)
        templates_frame = QFrame(body_widget)
        templates_frame.setObjectName("WelcomeTemplatesCard")
        templates_layout = QVBoxLayout(templates_frame)
        templates_layout.setContentsMargins(12, 10, 12, 10)
        templates_layout.setSpacing(6)

        self.lbl_templates_heading = QLabel("Quick-Start Project Templates", templates_frame)
        self.lbl_templates_heading.setObjectName("WelcomeSectionHeading")
        templates_layout.addWidget(self.lbl_templates_heading)

        for tmpl in QUICK_START_TEMPLATES:
            tid = tmpl["id"]
            btn = QPushButton(f"{tmpl['title']}  —  {tmpl['subtitle']}", templates_frame)
            btn.setObjectName(f"WelcomeTemplateBtn_{tid}")
            btn.setProperty("templateId", tid)
            btn.setToolTip(f"Start a new {tmpl['title']} project ({tmpl['subtitle']})")
            btn.clicked.connect(lambda _checked=False, t_id=tid: self.select_template(t_id))
            templates_layout.addWidget(btn)
            self.template_buttons[tid] = btn

        templates_layout.addStretch(1)
        lower_row.addWidget(templates_frame, 3)

        # Right: Recent Projects Quick-Open List
        recent_frame = QFrame(body_widget)
        recent_frame.setObjectName("WelcomeRecentCard")
        recent_layout = QVBoxLayout(recent_frame)
        recent_layout.setContentsMargins(12, 10, 12, 10)
        recent_layout.setSpacing(6)

        self.lbl_recent_heading = QLabel("Recent Projects", recent_frame)
        self.lbl_recent_heading.setObjectName("WelcomeSectionHeading")
        recent_layout.addWidget(self.lbl_recent_heading)

        self.recent_list = QListWidget(recent_frame)
        self.recent_list.setObjectName("WelcomeRecentList")
        self.recent_list.setToolTip("Double-click a recent project to open it immediately")
        if hasattr(self.recent_list, "itemDoubleClicked"):
            self.recent_list.itemDoubleClicked.connect(lambda _item=None: self.open_selected_recent())
        recent_layout.addWidget(self.recent_list, 1)

        self.btn_open_recent = QPushButton("Open Selected Project", recent_frame)
        self.btn_open_recent.setObjectName("WelcomeOpenRecentBtn")
        self.btn_open_recent.setToolTip("Open the highlighted recent project")
        self.btn_open_recent.clicked.connect(lambda _checked=False: self.open_selected_recent())
        recent_layout.addWidget(self.btn_open_recent)

        lower_row.addWidget(recent_frame, 2)
        body_layout.addLayout(lower_row, 1)

        self.scroll_area.setWidget(body_widget)
        root.addWidget(self.scroll_area, 1)

        # 4. Footer: Show on Startup Checkbox + Shortcuts + Close
        footer_row = QHBoxLayout()
        footer_row.setContentsMargins(0, 4, 0, 0)
        footer_row.setSpacing(10)

        self.chk_show_on_startup = QCheckBox("Show on startup", self)
        self.chk_show_on_startup.setObjectName("WelcomeShowOnStartupCheck")
        self.chk_show_on_startup.setChecked(show_on_startup)
        self.chk_show_on_startup.setToolTip("Display the Quick-Start Welcome Hub when Multi-Writer launches")
        self.chk_show_on_startup.toggled.connect(self._on_show_on_startup_toggled)
        footer_row.addWidget(self.chk_show_on_startup)

        footer_row.addStretch(1)

        self.btn_shortcuts = QPushButton("Keyboard Shortcuts (F1)", self)
        self.btn_shortcuts.setObjectName("WelcomeShortcutsBtn")
        self.btn_shortcuts.setProperty("variant", "subtle")
        self.btn_shortcuts.setToolTip("Open the searchable Keyboard Shortcut Cheat-Sheet")
        self.btn_shortcuts.clicked.connect(self._on_shortcuts_clicked)
        footer_row.addWidget(self.btn_shortcuts)

        self.btn_close = QPushButton("Continue to Workspace", self)
        self.btn_close.setObjectName("WelcomeContinueBtn")
        self.btn_close.setProperty("variant", "primary")
        self.btn_close.setToolTip("Dismiss Welcome Hub and continue writing")
        self.btn_close.clicked.connect(lambda _checked=False: self.accept())
        footer_row.addWidget(self.btn_close)

        root.addLayout(footer_row)
        self.set_recent_projects(self._recent_projects)
        self._sync_preset_card_checks()

    def _create_preset_card(self, preset: FocusPreset, parent: Any) -> QPushButton:
        tabs_preview = (
            "All 14 studio tabs visible"
            if preset.show_all_tabs
            else " · ".join(preset.visible_tabs[:4]) + ("…" if len(preset.visible_tabs) > 4 else "")
        )
        btn = QPushButton(f"{preset.label}\n{tabs_preview}", parent)
        btn.setObjectName(f"WelcomePresetCard_{preset.id}")
        btn.setCheckable(True)
        btn.setProperty("class", "preset-pill")
        btn.setProperty("presetId", preset.id)
        btn.setToolTip(f"{preset.label}: {preset.description}")
        btn.clicked.connect(lambda _checked=False, pid=preset.id: self.select_preset(pid))
        return btn

    def _sync_preset_card_checks(self) -> None:
        for pid, btn in self.preset_cards.items():
            if hasattr(btn, "setChecked"):
                btn.setChecked(pid == self.active_preset_id)

    def set_recent_projects(self, paths: Sequence[str]) -> None:
        """Populate the Recent Projects list cleanly."""
        self._recent_projects = [str(p) for p in (paths or []) if str(p).strip()]
        self.recent_list.clear()
        if not self._recent_projects:
            placeholder = QListWidgetItem("(No recent projects yet)")
            placeholder.setData(Qt.ItemDataRole.UserRole, "")
            self.recent_list.addItem(placeholder)
            self.btn_open_recent.setEnabled(False)
            return

        for path in self._recent_projects:
            name = os.path.basename(os.path.normpath(path)) or path
            item = QListWidgetItem(f"{name}\n{path}")
            item.setData(Qt.ItemDataRole.UserRole, path)
            self.recent_list.addItem(item)
        self.recent_list.setCurrentRow(0)
        self.btn_open_recent.setEnabled(True)

    def select_preset(self, preset_id: str) -> str:
        """Select a Workspace Focus Preset card and emit `preset_selected`."""
        canonical = FocusPresetManager.resolve_preset_id(preset_id)
        self.active_preset_id = canonical
        self.selected_preset_id = canonical
        self._sync_preset_card_checks()
        self.preset_selected.emit(canonical)
        if self._close_on_select:
            self.accept()
        return canonical

    def select_template(self, template_id: str) -> str:
        """Select a Quick-Start Project Template and emit `template_selected`."""
        valid_ids = {t["id"] for t in QUICK_START_TEMPLATES}
        clean_id = str(template_id or "").strip()
        if clean_id not in valid_ids:
            raise ValueError(f"Unknown quick-start template {template_id!r}")
        self.selected_template_id = clean_id
        self.template_selected.emit(clean_id)
        if self._close_on_select:
            self.accept()
        return clean_id

    def open_selected_recent(self) -> Optional[str]:
        """Emit `open_recent_requested` for the currently highlighted recent project."""
        item = self.recent_list.currentItem() if hasattr(self.recent_list, "currentItem") else None
        if item is None:
            return None
        path = str(item.data(Qt.ItemDataRole.UserRole) or "").strip()
        if not path:
            return None
        self.selected_recent_path = path
        self.open_recent_requested.emit(path)
        if self._close_on_select:
            self.accept()
        return path

    def show_on_startup_enabled(self) -> bool:
        """Return whether the 'Show on startup' checkbox is checked."""
        return bool(self.chk_show_on_startup.isChecked())

    def _on_show_on_startup_toggled(self, checked: bool) -> None:
        self.show_on_startup_changed.emit(bool(checked))

    def _on_shortcuts_clicked(self, _checked: bool = False) -> None:
        if callable(self._on_open_shortcuts):
            self._on_open_shortcuts()

    def apply_theme(self, dark: Optional[bool] = None, mode: Optional[str] = None) -> str:
        """Apply Light (Warm Paper), Dark (Midnight Slate), or Book Sepia tokens."""
        resolved_dark = self._is_dark_theme if dark is None else bool(dark)
        self._theme_mode = normalize_theme_mode(mode=mode, dark=resolved_dark)
        self._is_dark_theme = self._theme_mode == "dark"
        t = get_theme_tokens(dark=self._is_dark_theme, mode=self._theme_mode)
        focus_ring = t["accent_hover"] if self._is_dark_theme else t["accent"]

        self.setStyleSheet(
            f"QDialog#WelcomeHubDialog {{ background-color: {t['surface']}; color: {t['text']}; }}\n"
            f"QLabel#WelcomeHubTitle {{ font-size: 20px; font-weight: 700; color: {t['text']}; }}\n"
            f"QLabel#WelcomeHubSubtitle {{ font-size: 12px; color: {t['text_muted']}; }}\n"
            f"QLabel#WelcomeSectionHeading {{ font-size: 12px; font-weight: 700; color: {t['text_muted']}; "
            f"text-transform: uppercase; letter-spacing: 0.5px; }}\n"
            f"QLabel#WelcomeOfflineBadge {{ background-color: {t['accent_subtle']}; color: {t['selection_text']}; "
            f"border: 1px solid {t['border']}; border-radius: 12px; padding: 5px 12px; "
            f"font-size: 11px; font-weight: 600; }}\n"
            f"QFrame#WelcomeTemplatesCard, QFrame#WelcomeRecentCard {{ background-color: {t['card_bg']}; "
            f"border: 1px solid {t['card_border']}; border-radius: 10px; }}\n"
            f"QPushButton[class=\"preset-pill\"] {{ background-color: {t['card_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['card_border']}; border-radius: 10px; padding: 10px 12px; "
            f"text-align: left; font-size: 12px; font-weight: 600; }}\n"
            f"QPushButton[class=\"preset-pill\"]:hover {{ background-color: {t['hover_bg']}; "
            f"border-color: {t['accent']}; }}\n"
            f"QPushButton[class=\"preset-pill\"]:checked {{ background-color: {t['accent_subtle']}; "
            f"color: {t['selection_text']}; border: 2px solid {focus_ring}; }}\n"
            f"QPushButton[class=\"preset-pill\"]:focus {{ border: 2px solid {focus_ring}; }}\n"
            f"QListWidget#WelcomeRecentList {{ background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 6px; padding: 4px; }}\n"
        )
        return self._theme_mode

    def retranslate_ui(self, locale: Optional[str] = None) -> Dict[str, Any]:
        """Retranslate dialog controls cleanly via `multi_writer.core.i18n.retranslate_widget_tree`."""
        try:
            from ..core.i18n import get_locale, retranslate_widget_tree

            target = str(locale or get_locale() or "en").strip().lower()
            self._locale = target
            return retranslate_widget_tree(self, target)
        except Exception as exc:
            log_suppressed(_logger, "Failed retranslating WelcomeHubDialog", exc)
            return {"locale": self._locale, "total_updated": 0}

    def _apply_accessibility(self) -> None:
        try:
            from .accessibility import apply_accessibility_metadata

            apply_accessibility_metadata(self)
        except Exception as exc:
            log_suppressed(_logger, "Failed applying accessibility metadata to WelcomeHubDialog", exc)


__all__ = [
    "OFFLINE_STATUS_BADGE_TEXT",
    "QUICK_START_TEMPLATES",
    "WelcomeHubDialog",
]
