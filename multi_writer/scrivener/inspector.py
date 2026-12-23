"""
Multi-Writer — Scrivener Inspector Dock Panel
======================================================================
Module:       multi_writer.scrivener.inspector
Layer:        Scrivener
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: optional PySide6 (or PyQt6) via multi_writer.ui.qt_compat;
              multi_writer.core.{project,chronology}

Purpose:
    Implements the 6-tab right-hand Inspector dock widget for active Binder
    items: Synopsis & Document Notes, Status/Label/Targets progress, full
    yWriter 7/8 dramatic & chronometry metadata, Scrivener Document Bookmarks,
    Manuskript 4-Stage Summary Progression, and versioned Snapshots.

Key Invariants & Design Notes:
    - PySide6-first via qt_compat with zero direct PyQt6 imports and headless
      dummy-widget shims for automated testing.
    - Blocks signals across all 26 bound widgets during `load_item()` hydration
      to prevent spurious dirty flags; mirrors primary `location`, `story_time`,
      and `duration_minutes` into `extended_metadata.json` for lossless
      yWriter and Manuskript round-trips.
"""

import re
from typing import Any, Dict, List, Optional

from ..ui.qt_compat import (
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    QtWidgets,
    QtCore,
    Signal,
    pyqtSignal,
)

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None:
    QDockWidget = QtWidgets.QDockWidget
    QWidget = QtWidgets.QWidget
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QFormLayout = QtWidgets.QFormLayout
    QLabel = QtWidgets.QLabel
    QLineEdit = QtWidgets.QLineEdit
    QTextEdit = QtWidgets.QTextEdit
    QComboBox = QtWidgets.QComboBox
    QSpinBox = QtWidgets.QSpinBox
    QCheckBox = QtWidgets.QCheckBox
    QPushButton = QtWidgets.QPushButton
    QListWidget = QtWidgets.QListWidget
    QListWidgetItem = QtWidgets.QListWidgetItem
    QTabWidget = QtWidgets.QTabWidget
    QInputDialog = QtWidgets.QInputDialog
    QMessageBox = QtWidgets.QMessageBox
    QProgressBar = QtWidgets.QProgressBar
    QScrollArea = QtWidgets.QScrollArea
    Qt = QtCore.Qt
else:

    class _DummySignal:
        def __init__(self):
            self._cbs = []

        def connect(self, cb):
            self._cbs.append(cb)

        def emit(self, *a, **k):
            for cb in list(self._cbs):
                cb(*a, **k)

    class _DummySignalDescriptor:
        def __set_name__(self, owner, name):
            self._attr = f"_sig_{name}"

        def __get__(self, instance, owner=None):
            if instance is None:
                return self
            sig = instance.__dict__.get(self._attr)
            if sig is None:
                sig = _DummySignal()
                instance.__dict__[self._attr] = sig
            return sig

    def pyqtSignal(*args, **kwargs):
        return _DummySignalDescriptor()

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._enabled = True
            self._blocked = False
            self._text = ""
            self._value = 0
            self._checked = False
            self._items = []
            self._current_row = -1
            self._stylesheet = ""
            self.textChanged = _DummySignal()
            self.currentTextChanged = _DummySignal()
            self.valueChanged = _DummySignal()
            self.toggled = _DummySignal()
            self.clicked = _DummySignal()
            self.itemDoubleClicked = _DummySignal()

        def setAllowedAreas(self, *a): pass
        def setContentsMargins(self, *a): pass
        def addWidget(self, *a): pass
        def addLayout(self, *a): pass
        def addStretch(self, *a): pass
        def addRow(self, *a): pass
        def addTab(self, *a): pass
        def setWidget(self, *a): pass
        def setWidgetResizable(self, *a): pass
        def setMaximumHeight(self, *a): pass
        def setPlaceholderText(self, *a): pass
        def setStyleSheet(self, ss: str = ""): self._stylesheet = str(ss)
        def styleSheet(self) -> str: return self._stylesheet
        def setEnabled(self, val): self._enabled = bool(val)
        def isEnabled(self): return self._enabled
        def blockSignals(self, b): self._blocked = bool(b)
        def setPlainText(self, txt):
            self._text = str(txt)
            if not self._blocked:
                self.textChanged.emit()
        def toPlainText(self): return self._text
        def setText(self, txt):
            self._text = str(txt)
            if not self._blocked:
                self.textChanged.emit(self._text)
        def text(self): return self._text
        def addItems(self, items):
            self._items.extend(items)
            if self._items and not self._text:
                self._text = self._items[0]
        def setCurrentText(self, txt):
            self._text = str(txt)
            if not self._blocked:
                self.currentTextChanged.emit(self._text)
        def currentText(self): return self._text
        def setRange(self, lo, hi):
            self._min, self._max = lo, hi
        def setSingleStep(self, step): pass
        def setValue(self, val):
            self._value = int(val)
            if not self._blocked:
                self.valueChanged.emit(self._value)
        def value(self): return self._value
        def setChecked(self, val):
            self._checked = bool(val)
            if not self._blocked:
                self.toggled.emit(self._checked)
        def isChecked(self): return self._checked
        def clear(self):
            self._items.clear()
            self._current_row = -1
        def addItem(self, it): self._items.append(it)
        def count(self): return len(self._items)
        def item(self, idx):
            return self._items[idx] if 0 <= idx < len(self._items) else None
        def setCurrentRow(self, r): self._current_row = int(r)
        def currentItem(self):
            if 0 <= self._current_row < len(self._items):
                return self._items[self._current_row]
            return None

    class QListWidgetItem:
        def __init__(self, text=""):
            self._text = text
            self._data = {}

        def text(self): return self._text
        def setData(self, role, val): self._data[role] = val
        def data(self, role): return self._data.get(role)

    class QDockWidget(_DummyWidget): pass
    class QWidget(_DummyWidget): pass
    class QVBoxLayout(_DummyWidget): pass
    class QHBoxLayout(_DummyWidget): pass
    class QFormLayout(_DummyWidget): pass
    class QLabel(_DummyWidget): pass
    class QLineEdit(_DummyWidget): pass
    class QTextEdit(_DummyWidget): pass
    class QComboBox(_DummyWidget): pass
    class QSpinBox(_DummyWidget): pass
    class QCheckBox(_DummyWidget): pass
    class QPushButton(_DummyWidget): pass
    class QListWidget(_DummyWidget): pass
    class QTabWidget(_DummyWidget): pass
    class QProgressBar(_DummyWidget): pass
    class QScrollArea(_DummyWidget): pass

    class QInputDialog:
        @staticmethod
        def getText(*a, **k): return ("", False)

    class QMessageBox:
        class StandardButton:
            Yes = 1
            No = 2

        @staticmethod
        def question(*a, **k): return 2

        @staticmethod
        def warning(*a, **k): pass

    class Qt:
        class DockWidgetArea:
            RightDockWidgetArea = 1
            LeftDockWidgetArea = 2

        class ItemDataRole:
            UserRole = 256

from ..core.project import MultiWriterProject, BinderItem
from ..core.chronology import (
    _clamp_rating,
    get_item_custom_metadata,
    hydrate_project_metadata,
    persist_project_metadata,
)
from ..ui.theme import get_theme_tokens, normalize_theme_mode


def _split_csv_tags(raw: str) -> List[str]:
    return [tok.strip() for tok in (raw or "").split(",") if tok.strip()]


class InspectorPanel(QDockWidget):
    """Right-side dock panel inspecting active document metadata, yWriter fields, bookmarks, Manuskript summary, and snapshots."""
    document_modified = pyqtSignal(str)
    compare_snapshot_requested = pyqtSignal(str, str, str)  # doc_id, snap_text, current_text
    bookmark_activated = pyqtSignal(str)                    # target item_id or URL

    def __init__(self, parent=None):
        super().__init__("Inspector", parent)
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.LeftDockWidgetArea)

        self.project: Optional[MultiWriterProject] = None
        self.current_item_id: Optional[str] = None
        self._is_dark_theme: bool = True
        self._theme_mode: str = "dark"
        self._host_window: Optional[Any] = parent
        self._pre_snapshot_flush_cb: Optional[Any] = None
        self._author_provider: Optional[Any] = None

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 8, 8)

        self.tabs = QTabWidget()

        # Tab 1: Synopsis & Notes
        tab_notes = QWidget()
        notes_layout = QVBoxLayout(tab_notes)

        notes_layout.addWidget(QLabel("<b>Synopsis:</b>"))
        self.txt_synopsis = QTextEdit()
        self.txt_synopsis.setMaximumHeight(120)
        self.txt_synopsis.setPlaceholderText("Scene or chapter synopsis...")
        self.txt_synopsis.textChanged.connect(self._on_synopsis_changed)
        notes_layout.addWidget(self.txt_synopsis)

        notes_layout.addWidget(QLabel("<b>Document Notes:</b>"))
        self.txt_notes = QTextEdit()
        self.txt_notes.setPlaceholderText("Private thoughts, reminders, research links...")
        self.txt_notes.textChanged.connect(self._on_notes_changed)
        notes_layout.addWidget(self.txt_notes)

        self.tabs.addTab(tab_notes, "Notes")

        # Tab 2: Metadata & Targets
        tab_meta = QWidget()
        meta_layout = QVBoxLayout(tab_meta)

        meta_layout.addWidget(QLabel("<b>Status:</b>"))
        self.cb_status = QComboBox()
        self.cb_status.addItems(["To Do", "In Progress", "First Draft", "Revised", "Final"])
        self.cb_status.currentTextChanged.connect(self._on_status_changed)
        meta_layout.addWidget(self.cb_status)

        meta_layout.addWidget(QLabel("<b>Label:</b>"))
        self.cb_label = QComboBox()
        self.cb_label.addItems(["None", "Idea", "Chapter", "Scene", "Important", "Research"])
        self.cb_label.currentTextChanged.connect(self._on_label_changed)
        meta_layout.addWidget(self.cb_label)

        meta_layout.addWidget(QLabel("<b>Target Word Count:</b>"))
        self.sp_target = QSpinBox()
        self.sp_target.setRange(0, 1000000)
        self.sp_target.setSingleStep(250)
        self.sp_target.valueChanged.connect(self._on_target_changed)
        meta_layout.addWidget(self.sp_target)

        self.lbl_progress = QLabel("Progress: 0 / 0 words")
        self.progress_bar = QProgressBar()
        meta_layout.addWidget(self.lbl_progress)
        meta_layout.addWidget(self.progress_bar)
        meta_layout.addStretch()

        self.tabs.addTab(tab_meta, "Metadata")

        # Tab 3: Scene / Full yWriter 7/8 Dramatic & Chronometry Metadata
        scene_scroll = QScrollArea()
        scene_scroll.setWidgetResizable(True)
        tab_scene = QWidget()
        scene_layout = QFormLayout(tab_scene)

        self.txt_pov = QLineEdit()
        self.txt_pov.setPlaceholderText("POV character name...")
        self.txt_pov.textChanged.connect(self._on_pov_changed)
        scene_layout.addRow("POV Character:", self.txt_pov)

        self.txt_characters = QLineEdit()
        self.txt_characters.setPlaceholderText("Comma-separated characters in scene...")
        self.txt_characters.textChanged.connect(self._on_characters_changed)
        scene_layout.addRow("Characters:", self.txt_characters)

        self.txt_location = QLineEdit()
        self.txt_location.setPlaceholderText("Primary scene location...")
        self.txt_location.textChanged.connect(self._on_location_changed)
        scene_layout.addRow("Location:", self.txt_location)

        self.txt_locations = QLineEdit()
        self.txt_locations.setPlaceholderText("All scene locations (comma-separated)...")
        self.txt_locations.textChanged.connect(self._on_locations_changed)
        scene_layout.addRow("All Locations:", self.txt_locations)

        self.txt_items = QLineEdit()
        self.txt_items.setPlaceholderText("Props / items in scene (comma-separated)...")
        self.txt_items.textChanged.connect(self._on_items_changed)
        scene_layout.addRow("Items / Props:", self.txt_items)

        self.txt_story_date = QLineEdit()
        self.txt_story_date.setPlaceholderText("YYYY-MM-DD or custom era...")
        self.txt_story_date.textChanged.connect(self._on_story_date_changed)
        scene_layout.addRow("Story Date:", self.txt_story_date)

        self.txt_story_time = QLineEdit()
        self.txt_story_time.setPlaceholderText("HH:MM (e.g. 14:30)...")
        self.txt_story_time.textChanged.connect(self._on_story_time_changed)
        scene_layout.addRow("Story Time:", self.txt_story_time)

        self.sp_duration = QSpinBox()
        self.sp_duration.setRange(0, 525600)
        self.sp_duration.setSingleStep(5)
        self.sp_duration.valueChanged.connect(self._on_duration_changed)
        scene_layout.addRow("Duration (min):", self.sp_duration)

        self.cb_action_reaction = QComboBox()
        self.cb_action_reaction.addItems(["Action", "Reaction"])
        self.cb_action_reaction.currentTextChanged.connect(self._on_action_reaction_changed)
        scene_layout.addRow("Action / Reaction:", self.cb_action_reaction)

        self.txt_goal = QLineEdit()
        self.txt_goal.setPlaceholderText("Character's scene goal...")
        self.txt_goal.textChanged.connect(self._on_goal_changed)
        scene_layout.addRow("Goal:", self.txt_goal)

        self.txt_conflict = QLineEdit()
        self.txt_conflict.setPlaceholderText("Obstacle or conflict...")
        self.txt_conflict.textChanged.connect(self._on_conflict_changed)
        scene_layout.addRow("Conflict:", self.txt_conflict)

        self.txt_outcome = QLineEdit()
        self.txt_outcome.setPlaceholderText("Scene outcome / turn...")
        self.txt_outcome.textChanged.connect(self._on_outcome_changed)
        scene_layout.addRow("Outcome:", self.txt_outcome)

        self.sp_relevance = QSpinBox()
        self.sp_relevance.setRange(1, 10)
        self.sp_relevance.setValue(5)
        self.sp_relevance.valueChanged.connect(self._on_relevance_changed)
        scene_layout.addRow("Relevance (1-10):", self.sp_relevance)

        self.sp_tension = QSpinBox()
        self.sp_tension.setRange(1, 10)
        self.sp_tension.setValue(5)
        self.sp_tension.valueChanged.connect(self._on_tension_changed)
        scene_layout.addRow("Tension (1-10):", self.sp_tension)

        self.sp_humor = QSpinBox()
        self.sp_humor.setRange(1, 10)
        self.sp_humor.setValue(5)
        self.sp_humor.valueChanged.connect(self._on_humor_changed)
        scene_layout.addRow("Humor (1-10):", self.sp_humor)

        self.sp_quality = QSpinBox()
        self.sp_quality.setRange(1, 10)
        self.sp_quality.setValue(5)
        self.sp_quality.valueChanged.connect(self._on_quality_changed)
        scene_layout.addRow("Quality (1-10):", self.sp_quality)

        self.chk_unused = QCheckBox("Unused (exclude from compile & word count)")
        self.chk_unused.toggled.connect(self._on_unused_changed)
        scene_layout.addRow("", self.chk_unused)

        scene_scroll.setWidget(tab_scene)
        self.tabs.addTab(scene_scroll, "Scene")

        # Tab 4: Scrivener Document Bookmarks
        tab_bookmarks = QWidget()
        bm_layout = QVBoxLayout(tab_bookmarks)
        bm_layout.addWidget(QLabel("<b>Document Bookmarks (Linked Items / URLs):</b>"))

        self.txt_bookmark_title = QLineEdit()
        self.txt_bookmark_title.setPlaceholderText("Bookmark title (optional)...")
        bm_layout.addWidget(self.txt_bookmark_title)

        self.txt_bookmark_target = QLineEdit()
        self.txt_bookmark_target.setPlaceholderText("Binder item ID or https:// URL...")
        bm_layout.addWidget(self.txt_bookmark_target)

        bm_btns = QHBoxLayout()
        self.btn_add_bookmark = QPushButton("+ Add Bookmark")
        self.btn_add_bookmark.clicked.connect(self._on_add_bookmark_clicked)
        self.btn_remove_bookmark = QPushButton("Remove")
        self.btn_remove_bookmark.clicked.connect(self._on_remove_bookmark_clicked)
        self.btn_open_bookmark = QPushButton("Open")
        self.btn_open_bookmark.clicked.connect(self._on_open_bookmark_clicked)
        bm_btns.addWidget(self.btn_add_bookmark)
        bm_btns.addWidget(self.btn_open_bookmark)
        bm_btns.addWidget(self.btn_remove_bookmark)
        bm_layout.addLayout(bm_btns)

        self.list_bookmarks = QListWidget()
        self.list_bookmarks.itemDoubleClicked.connect(lambda _it=None: self._on_open_bookmark_clicked())
        bm_layout.addWidget(self.list_bookmarks)

        self.tabs.addTab(tab_bookmarks, "Bookmarks")

        # Tab 5: Manuskript 4-Stage Summary Progression
        summary_scroll = QScrollArea()
        summary_scroll.setWidgetResizable(True)
        tab_summary = QWidget()
        sum_layout = QVBoxLayout(tab_summary)

        sum_layout.addWidget(QLabel("<b>Stage 1 — One-Sentence Summary:</b>"))
        self.txt_summary_one_sentence = QTextEdit()
        self.txt_summary_one_sentence.setMaximumHeight(54)
        self.txt_summary_one_sentence.setPlaceholderText("Distill into a single punchy sentence...")
        self.txt_summary_one_sentence.textChanged.connect(self._on_summary_changed)
        sum_layout.addWidget(self.txt_summary_one_sentence)

        sum_layout.addWidget(QLabel("<b>Stage 2 — One-Paragraph Summary:</b>"))
        self.txt_summary_one_paragraph = QTextEdit()
        self.txt_summary_one_paragraph.setMaximumHeight(85)
        self.txt_summary_one_paragraph.setPlaceholderText("Expand into a cohesive paragraph...")
        self.txt_summary_one_paragraph.textChanged.connect(self._on_summary_changed)
        sum_layout.addWidget(self.txt_summary_one_paragraph)

        sum_layout.addWidget(QLabel("<b>Stage 3 — One-Page Summary:</b>"))
        self.txt_summary_one_page = QTextEdit()
        self.txt_summary_one_page.setMaximumHeight(110)
        self.txt_summary_one_page.setPlaceholderText("Outline key beats across one page...")
        self.txt_summary_one_page.textChanged.connect(self._on_summary_changed)
        sum_layout.addWidget(self.txt_summary_one_page)

        sum_layout.addWidget(QLabel("<b>Stage 4 — Full Summary:</b>"))
        self.txt_summary_full = QTextEdit()
        self.txt_summary_full.setPlaceholderText("Detailed narrative summary & beat progression...")
        self.txt_summary_full.textChanged.connect(self._on_summary_changed)
        sum_layout.addWidget(self.txt_summary_full)

        summary_scroll.setWidget(tab_summary)
        self.tabs.addTab(summary_scroll, "Summary")

        # Tab 6: Snapshots (Version Control)
        tab_snaps = QWidget()
        snap_layout = QVBoxLayout(tab_snaps)

        snap_btns = QHBoxLayout()
        self.btn_take_snap = QPushButton("📸 Take Snapshot")
        self.btn_take_snap.clicked.connect(lambda _checked=False: self._take_snapshot())
        snap_btns.addWidget(self.btn_take_snap)
        snap_layout.addLayout(snap_btns)

        self.list_snapshots = QListWidget()
        snap_layout.addWidget(self.list_snapshots)

        action_btns = QHBoxLayout()
        self.btn_restore_snap = QPushButton("Restore")
        self.btn_restore_snap.clicked.connect(lambda _checked=False: self._restore_snapshot())
        self.btn_diff_snap = QPushButton("Compare Diff")
        self.btn_diff_snap.clicked.connect(lambda _checked=False: self._compare_snapshot())
        action_btns.addWidget(self.btn_diff_snap)
        action_btns.addWidget(self.btn_restore_snap)
        snap_layout.addLayout(action_btns)

        self.tabs.addTab(tab_snaps, "Snapshots")

        layout.addWidget(self.tabs)
        self._container = container
        self.setWidget(container)

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        qss = (
            f"QDockWidget, QWidget {{ background-color: {t['surface']}; color: {t['text']}; }}"
            f"QLabel {{ color: {t['text']}; background: transparent; }}"
            f"QLineEdit, QTextEdit, QComboBox, QSpinBox, QListWidget {{ "
            f"background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; }}"
            f"QProgressBar {{ background-color: {t['surface_alt']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; }}"
            f"QProgressBar::chunk {{ background-color: {t['accent']}; border-radius: 4px; }}"
        )
        self.setStyleSheet(qss)
        if hasattr(self, "_container") and self._container is not None:
            self._container.setStyleSheet(qss)

    def _all_bound_widgets(self):
        return (
            self.txt_synopsis,
            self.txt_notes,
            self.cb_status,
            self.cb_label,
            self.sp_target,
            self.txt_pov,
            self.txt_characters,
            self.txt_location,
            self.txt_locations,
            self.txt_items,
            self.txt_story_date,
            self.txt_story_time,
            self.sp_duration,
            self.cb_action_reaction,
            self.txt_goal,
            self.txt_conflict,
            self.txt_outcome,
            self.sp_relevance,
            self.sp_tension,
            self.sp_humor,
            self.sp_quality,
            self.chk_unused,
            self.txt_summary_one_sentence,
            self.txt_summary_one_paragraph,
            self.txt_summary_one_page,
            self.txt_summary_full,
        )

    def load_item(self, project: MultiWriterProject, item_id: str):
        self.project = project
        self.current_item_id = item_id

        if item_id not in project.items:
            self.setEnabled(False)
            return

        self.setEnabled(True)
        # Hydrate extended_metadata.json before reading yWriter/Manuskript fields alongside core BinderItem attrs
        hydrate_project_metadata(project)
        item = project.items[item_id]
        cm = get_item_custom_metadata(project, item_id)

        widgets = self._all_bound_widgets()
        # Suppress change signals across all 26 controls so selecting an item never marks the project dirty
        for w in widgets:
            w.blockSignals(True)

        self.txt_synopsis.setPlainText(item.synopsis)
        self.txt_notes.setPlainText(item.notes)
        self.cb_status.setCurrentText(item.status)
        self.cb_label.setCurrentText(item.label)
        self.sp_target.setValue(item.target_words)

        self.txt_pov.setText(item.pov_character)
        self.txt_characters.setText(", ".join(item.characters_present))
        self.txt_location.setText(item.location)
        # Merge primary location with extended list while preserving order so both fields stay consistent
        all_locs = list(dict.fromkeys(([item.location] if item.location else []) + list(cm.get("locations", []) or [])))
        self.txt_locations.setText(", ".join(all_locs))
        self.txt_items.setText(", ".join(item.items))

        self.txt_story_date.setText(str(cm.get("story_date") or ""))
        self.txt_story_time.setText(item.in_universe_time)
        self.sp_duration.setValue(max(0, int(item.duration_minutes or 0)))
        self.cb_action_reaction.setCurrentText(str(cm.get("action_reaction") or "Action"))

        self.txt_goal.setText(item.goal)
        self.txt_conflict.setText(item.conflict)
        self.txt_outcome.setText(item.outcome)

        self.sp_relevance.setValue(_clamp_rating(cm.get("relevance_rating"), default=5))
        self.sp_tension.setValue(item.tension_rating)
        self.sp_humor.setValue(_clamp_rating(cm.get("humor_rating"), default=5))
        self.sp_quality.setValue(_clamp_rating(cm.get("quality_rating"), default=5))
        self.chk_unused.setChecked(item.is_unused)

        self.txt_summary_one_sentence.setPlainText(str(cm.get("summary_one_sentence") or ""))
        self.txt_summary_one_paragraph.setPlainText(str(cm.get("summary_one_paragraph") or ""))
        self.txt_summary_one_page.setPlainText(str(cm.get("summary_one_page") or ""))
        self.txt_summary_full.setPlainText(str(cm.get("summary_full") or ""))

        for w in widgets:
            w.blockSignals(False)

        self.update_progress()
        self._refresh_bookmarks()
        self._refresh_snapshots()

    def update_progress(self):
        if not self.project or not self.current_item_id:
            return
        words = self.project.get_word_count(self.current_item_id)
        target = self.sp_target.value()
        if target > 0:
            pct = min(100, int((words / target) * 100))
            self.progress_bar.setValue(pct)
            self.lbl_progress.setText(f"Progress: {words} / {target} words ({pct}%)")
        else:
            self.progress_bar.setValue(0)
            self.lbl_progress.setText(f"Current: {words} words (No target set)")

    def _active_item(self) -> Optional[BinderItem]:
        if self.project and self.current_item_id and self.current_item_id in self.project.items:
            return self.project.items[self.current_item_id]
        return None

    def _active_custom_metadata(self) -> Optional[Dict[str, Any]]:
        item = self._active_item()
        if item is None or self.project is None:
            return None
        return get_item_custom_metadata(self.project, item.id)

    def _persist_extended(self) -> None:
        if self.project is not None:
            self.project.mark_dirty()
            persist_project_metadata(self.project)

    # --- Notes & Core Metadata Handlers ---

    def _on_synopsis_changed(self):
        item = self._active_item()
        if item is not None:
            item.synopsis = self.txt_synopsis.toPlainText()
            self.project.mark_dirty()

    def _on_notes_changed(self):
        item = self._active_item()
        if item is not None:
            item.notes = self.txt_notes.toPlainText()
            self.project.mark_dirty()

    def _on_status_changed(self, val):
        item = self._active_item()
        if item is not None:
            item.status = val
            self.project.mark_dirty()

    def _on_label_changed(self, val):
        item = self._active_item()
        if item is not None:
            item.label = val
            self.project.mark_dirty()

    def _on_target_changed(self, val):
        item = self._active_item()
        if item is not None:
            item.target_words = int(val)
            self.project.mark_dirty()
            self.update_progress()

    # --- Scene / Extended yWriter Handlers ---

    def _on_goal_changed(self, val=None):
        item = self._active_item()
        if item is not None:
            item.goal = self.txt_goal.text() if val is None else str(val)
            self.project.mark_dirty()

    def _on_conflict_changed(self, val=None):
        item = self._active_item()
        if item is not None:
            item.conflict = self.txt_conflict.text() if val is None else str(val)
            self.project.mark_dirty()

    def _on_outcome_changed(self, val=None):
        item = self._active_item()
        if item is not None:
            item.outcome = self.txt_outcome.text() if val is None else str(val)
            self.project.mark_dirty()

    def _on_pov_changed(self, val=None):
        item = self._active_item()
        if item is not None:
            item.pov_character = self.txt_pov.text() if val is None else str(val)
            self.project.mark_dirty()

    def _on_characters_changed(self, val=None):
        item = self._active_item()
        if item is not None:
            raw = self.txt_characters.text() if val is None else str(val)
            item.characters_present = _split_csv_tags(raw)
            self.project.mark_dirty()

    def _on_location_changed(self, val=None):
        item = self._active_item()
        if item is not None:
            loc = self.txt_location.text() if val is None else str(val)
            item.location = loc
            cm = self._active_custom_metadata()
            if cm is not None:
                # Promote edited primary location to head of extended locations list without dropping secondary ones
                existing = [x for x in cm.get("locations", []) if x]
                if loc.strip():
                    if not existing:
                        cm["locations"] = [loc.strip()]
                    elif existing[0] != loc.strip():
                        cm["locations"] = [loc.strip()] + [x for x in existing if x != loc.strip()]
                self._persist_extended()
            else:
                self.project.mark_dirty()

    def _on_locations_changed(self, val=None):
        item = self._active_item()
        cm = self._active_custom_metadata()
        if item is not None and cm is not None:
            raw = self.txt_locations.text() if val is None else str(val)
            locs = _split_csv_tags(raw)
            cm["locations"] = locs
            if locs:
                # Mirror first entry back to primary location while blocking signals to avoid recursive loops
                item.location = locs[0]
                self.txt_location.blockSignals(True)
                self.txt_location.setText(locs[0])
                self.txt_location.blockSignals(False)
            self._persist_extended()

    def _on_items_changed(self, val=None):
        item = self._active_item()
        if item is not None:
            raw = self.txt_items.text() if val is None else str(val)
            item.items = _split_csv_tags(raw)
            self.project.mark_dirty()

    def _on_story_date_changed(self, val=None):
        cm = self._active_custom_metadata()
        if cm is not None:
            cm["story_date"] = (self.txt_story_date.text() if val is None else str(val)).strip()
            self._persist_extended()

    def _on_story_time_changed(self, val=None):
        item = self._active_item()
        cm = self._active_custom_metadata()
        if item is not None and cm is not None:
            t_str = (self.txt_story_time.text() if val is None else str(val)).strip()
            item.in_universe_time = t_str
            # Parse strict HH:MM into integer hour/minute for yWriter 7/8 XML export; clear on freeform text
            m = re.match(r"^(\d{1,2}):(\d{2})", t_str)
            if m:
                hr, mn = int(m.group(1)), int(m.group(2))
                if 0 <= hr <= 23 and 0 <= mn <= 59:
                    cm["story_hour"] = hr
                    cm["story_minute"] = mn
            else:
                cm["story_hour"] = None
                cm["story_minute"] = None
            self._persist_extended()

    def _on_duration_changed(self, val):
        item = self._active_item()
        cm = self._active_custom_metadata()
        if item is not None and cm is not None:
            total = max(0, int(val))
            item.duration_minutes = total
            # Decompose minutes into yWriter's (lasts_days, lasts_hours, lasts_minutes) triple for lossless export
            if total < 60:
                cm["lasts_days"] = 0
                cm["lasts_hours"] = 0
                cm["lasts_minutes"] = total
            else:
                days, rem = divmod(total, 1440)
                hours, mins = divmod(rem, 60)
                cm["lasts_days"] = days
                cm["lasts_hours"] = hours
                cm["lasts_minutes"] = mins
            self._persist_extended()

    def _on_action_reaction_changed(self, val):
        cm = self._active_custom_metadata()
        if cm is not None:
            cm["action_reaction"] = str(val or "Action")
            self._persist_extended()

    def _on_relevance_changed(self, val):
        cm = self._active_custom_metadata()
        if cm is not None:
            cm["relevance_rating"] = _clamp_rating(val, default=5)
            self._persist_extended()

    def _on_tension_changed(self, val):
        item = self._active_item()
        if item is not None:
            item.tension_rating = max(1, min(10, int(val)))
            self.project.mark_dirty()

    def _on_humor_changed(self, val):
        cm = self._active_custom_metadata()
        if cm is not None:
            cm["humor_rating"] = _clamp_rating(val, default=5)
            self._persist_extended()

    def _on_quality_changed(self, val):
        cm = self._active_custom_metadata()
        if cm is not None:
            cm["quality_rating"] = _clamp_rating(val, default=5)
            self._persist_extended()

    def _on_unused_changed(self, checked):
        item = self._active_item()
        if item is not None:
            item.is_unused = bool(checked)
            self.project.mark_dirty()

    # --- Scrivener Document Bookmarks API ---

    def add_bookmark(self, target: str, title: str = "") -> Optional[Dict[str, str]]:
        """Links a binder item ID or external URL as a Scrivener Document Bookmark."""
        cm = self._active_custom_metadata()
        clean_target = (target or "").strip()
        if cm is None or not clean_target:
            return None
        kind = "url" if clean_target.lower().startswith(("http://", "https://")) else "item"
        clean_title = (title or "").strip()
        if not clean_title and kind == "item" and self.project and clean_target in self.project.items:
            clean_title = self.project.items[clean_target].title
        record = {
            "target": clean_target,
            "title": clean_title or clean_target,
            "kind": kind,
        }
        bookmarks = cm.setdefault("bookmarks", [])
        # Replace any existing bookmark for the same target in-place so duplicates never accumulate
        bookmarks[:] = [b for b in bookmarks if b.get("target") != clean_target]
        bookmarks.append(record)
        self._persist_extended()
        self._refresh_bookmarks()
        return dict(record)

    def remove_bookmark(self, target: str) -> bool:
        cm = self._active_custom_metadata()
        if cm is None:
            return False
        bookmarks = cm.get("bookmarks", [])
        before = len(bookmarks)
        cm["bookmarks"] = [b for b in bookmarks if b.get("target") != target]
        if len(cm["bookmarks"]) < before:
            self._persist_extended()
            self._refresh_bookmarks()
            return True
        return False

    def get_bookmarks(self) -> List[Dict[str, str]]:
        cm = self._active_custom_metadata()
        if cm is None:
            return []
        return [dict(b) for b in cm.get("bookmarks", []) if isinstance(b, dict)]

    def _refresh_bookmarks(self):
        self.list_bookmarks.clear()
        for bm in self.get_bookmarks():
            prefix = "🔗 " if bm.get("kind") == "url" else "📄 "
            w_item = QListWidgetItem(f"{prefix}{bm.get('title', bm.get('target', ''))}")
            w_item.setData(Qt.ItemDataRole.UserRole, bm.get("target", ""))
            self.list_bookmarks.addItem(w_item)

    def _on_add_bookmark_clicked(self, _checked=False):
        target = self.txt_bookmark_target.text().strip()
        title = self.txt_bookmark_title.text().strip()
        if target:
            self.add_bookmark(target, title=title)
            self.txt_bookmark_target.setText("")
            self.txt_bookmark_title.setText("")

    def _on_remove_bookmark_clicked(self, _checked=False):
        curr = self.list_bookmarks.currentItem()
        if curr is not None:
            target = curr.data(Qt.ItemDataRole.UserRole)
            if target:
                self.remove_bookmark(target)

    def _on_open_bookmark_clicked(self, _checked=False):
        curr = self.list_bookmarks.currentItem()
        if curr is not None:
            target = curr.data(Qt.ItemDataRole.UserRole)
            if target:
                self.bookmark_activated.emit(str(target))

    # --- Manuskript 4-Stage Summary Progression API ---

    def _on_summary_changed(self):
        cm = self._active_custom_metadata()
        if cm is None:
            return
        cm["summary_one_sentence"] = self.txt_summary_one_sentence.toPlainText()
        cm["summary_one_paragraph"] = self.txt_summary_one_paragraph.toPlainText()
        cm["summary_one_page"] = self.txt_summary_one_page.toPlainText()
        cm["summary_full"] = self.txt_summary_full.toPlainText()
        self._persist_extended()

    def set_summary_stages(
        self,
        one_sentence: Optional[str] = None,
        one_paragraph: Optional[str] = None,
        one_page: Optional[str] = None,
        full: Optional[str] = None,
        project_level: bool = False,
    ) -> Dict[str, str]:
        """
        Updates Manuskript 4-Stage Summary Progression (1-sentence, 1-paragraph, 1-page, full)
        either on the currently inspected item (default) or on the project root (`project_level=True`),
        persisting atomically to `extended_metadata.json`.
        """
        if not self.project:
            return {"one_sentence": "", "one_paragraph": "", "one_page": "", "full": ""}

        if project_level:
            hydrate_project_metadata(self.project)
            ms = getattr(self.project, "manuskript_summary", None)
            if not isinstance(ms, dict):
                ms = {"one_sentence": "", "one_paragraph": "", "one_page": "", "full": ""}
                self.project.manuskript_summary = ms
            if one_sentence is not None:
                ms["one_sentence"] = str(one_sentence)
            if one_paragraph is not None:
                ms["one_paragraph"] = str(one_paragraph)
            if one_page is not None:
                ms["one_page"] = str(one_page)
            if full is not None:
                ms["full"] = str(full)
            self._persist_extended()
            return dict(ms)

        cm = self._active_custom_metadata()
        if cm is None:
            return {"one_sentence": "", "one_paragraph": "", "one_page": "", "full": ""}

        mapping = (
            ("summary_one_sentence", one_sentence, self.txt_summary_one_sentence),
            ("summary_one_paragraph", one_paragraph, self.txt_summary_one_paragraph),
            ("summary_one_page", one_page, self.txt_summary_one_page),
            ("summary_full", full, self.txt_summary_full),
        )
        for key, val, widget in mapping:
            if val is not None:
                cm[key] = str(val)
                # Sync UI widget under signal block so programmatic updates do not re-trigger _on_summary_changed
                widget.blockSignals(True)
                widget.setPlainText(str(val))
                widget.blockSignals(False)

        self._persist_extended()
        return self.get_summary_stages(project_level=False)

    def get_summary_stages(self, project_level: bool = False) -> Dict[str, str]:
        if not self.project:
            return {"one_sentence": "", "one_paragraph": "", "one_page": "", "full": ""}
        hydrate_project_metadata(self.project)
        if project_level:
            ms = getattr(self.project, "manuskript_summary", {})
            return {
                "one_sentence": str(ms.get("one_sentence", "")),
                "one_paragraph": str(ms.get("one_paragraph", "")),
                "one_page": str(ms.get("one_page", "")),
                "full": str(ms.get("full", "")),
            }
        cm = self._active_custom_metadata()
        if cm is None:
            return {"one_sentence": "", "one_paragraph": "", "one_page": "", "full": ""}
        return {
            "one_sentence": str(cm.get("summary_one_sentence", "")),
            "one_paragraph": str(cm.get("summary_one_paragraph", "")),
            "one_page": str(cm.get("summary_one_page", "")),
            "full": str(cm.get("summary_full", "")),
        }

    # --- Snapshots ---

    def set_snapshot_hooks(
        self,
        *,
        pre_flush: Optional[Any] = None,
        author_provider: Optional[Any] = None,
    ) -> None:
        """Register host callbacks to flush pending debounced writes and resolve active author."""
        self._pre_snapshot_flush_cb = pre_flush
        self._author_provider = author_provider

    def _flush_host_pending_writes(self) -> None:
        if callable(self._pre_snapshot_flush_cb):
            self._pre_snapshot_flush_cb()
            return
        host = getattr(self, "_host_window", None)
        if host is None and hasattr(self, "parent"):
            try:
                host = self.parent()
            except Exception:
                host = None
        if host is not None and hasattr(host, "_flush_pending_doc_write"):
            host._flush_pending_doc_write()

    def _resolve_active_author(self) -> Optional[str]:
        if callable(self._author_provider):
            return self._author_provider()
        host = getattr(self, "_host_window", None)
        if host is None and hasattr(self, "parent"):
            try:
                host = self.parent()
            except Exception:
                host = None
        if host is not None and hasattr(host, "get_active_author"):
            return host.get_active_author()
        if self.project is not None:
            return getattr(self.project, "author", None) or "Author"
        return None

    def _refresh_snapshots(self):
        self.list_snapshots.clear()
        if not self.project or not self.current_item_id:
            return
        snaps = self.project.list_snapshots(self.current_item_id)
        for s in snaps:
            note_str = f" - {s.get('note')}" if s.get('note') else ""
            item = QListWidgetItem(f"🕒 {s.get('date_str', 'Unknown')} ({s.get('words', 0)}w){note_str}")
            item.setData(Qt.ItemDataRole.UserRole, s.get('id'))
            self.list_snapshots.addItem(item)

    def _take_snapshot(self):
        if not self.project or not self.current_item_id:
            return
        note, ok = QInputDialog.getText(self, "New Snapshot", "Snapshot description / version note:")
        if ok:
            self._flush_host_pending_writes()
            author = self._resolve_active_author()
            try:
                self.project.take_snapshot(self.current_item_id, note=note, author=author)
            except TypeError:
                self.project.take_snapshot(self.current_item_id, note=note)
            self._refresh_snapshots()

    def _restore_snapshot(self):
        curr = self.list_snapshots.currentItem()
        if not curr or not self.project or not self.current_item_id:
            return
        snap_id = curr.data(Qt.ItemDataRole.UserRole)
        confirm = QMessageBox.question(
            self,
            "Restore Snapshot",
            "Are you sure you want to restore this snapshot? Current draft will be automatically backed up first.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if confirm == QMessageBox.StandardButton.Yes:
            # Flush any pending debounced edits BEFORE restore so the automatic pre-restore backup captures them
            self._flush_host_pending_writes()
            author = self._resolve_active_author()
            # Verify snapshot restore succeeded before emitting document_modified so corrupt snapshots leave draft intact
            try:
                restored = self.project.restore_snapshot(self.current_item_id, snap_id, author=author)
            except TypeError:
                restored = self.project.restore_snapshot(self.current_item_id, snap_id)
            if restored:
                self.document_modified.emit(self.current_item_id)
                self._refresh_snapshots()
            else:
                QMessageBox.warning(
                    self,
                    "Snapshot Restore Failed",
                    "The selected snapshot file is missing or corrupt. Your live document was left untouched.",
                )

    def _compare_snapshot(self):
        curr = self.list_snapshots.currentItem()
        if not curr or not self.project or not self.current_item_id:
            return
        snap_id = curr.data(Qt.ItemDataRole.UserRole)
        snap_text = self.project.get_snapshot_text(self.current_item_id, snap_id)
        try:
            current_text = self.project.get_text(self.current_item_id, update_cache=False)
        except TypeError:
            current_text = self.project.get_text(self.current_item_id)
        self.compare_snapshot_requested.emit(self.current_item_id, snap_text, current_text)
