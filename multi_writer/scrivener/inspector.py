"""
Scrivener-style Inspector Panel (Dock Widget).
Provides Synopsis, Document Notes, Status/Label Metadata, Targets,
yWriter Dramatic Scene Metadata (Goal/Conflict/Outcome/POV/Location/Tension/Unused), and Snapshots.
"""

from typing import Optional
try:
    from PyQt6.QtWidgets import (QDockWidget, QWidget, QVBoxLayout, QHBoxLayout,
                                 QFormLayout, QLabel, QLineEdit, QTextEdit, QComboBox,
                                 QSpinBox, QCheckBox, QPushButton, QListWidget,
                                 QListWidgetItem, QTabWidget, QInputDialog,
                                 QMessageBox, QProgressBar)
    from PyQt6.QtCore import Qt, pyqtSignal
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False

    class _DummySignal:
        def __init__(self):
            self._cbs = []
        def connect(self, cb):
            self._cbs.append(cb)
        def emit(self, *a, **k):
            for cb in list(self._cbs):
                cb(*a, **k)

    def pyqtSignal(*args, **kwargs):
        return _DummySignal()

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._enabled = True
            self._blocked = False
            self._text = ""
            self._value = 0
            self._checked = False
            self._items = []
            self._current_row = -1
            self.textChanged = _DummySignal()
            self.currentTextChanged = _DummySignal()
            self.valueChanged = _DummySignal()
            self.toggled = _DummySignal()
            self.clicked = _DummySignal()

        def setAllowedAreas(self, *a): pass
        def setContentsMargins(self, *a): pass
        def addWidget(self, *a): pass
        def addLayout(self, *a): pass
        def addStretch(self, *a): pass
        def addRow(self, *a): pass
        def addTab(self, *a): pass
        def setWidget(self, *a): pass
        def setMaximumHeight(self, *a): pass
        def setPlaceholderText(self, *a): pass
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
        def currentItem(self):
            if 0 <= self._current_row < len(self._items):
                return self._items[self._current_row]
            return None

    class QListWidgetItem:
        def __init__(self, text=""):
            self._text = text
            self._data = {}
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


class InspectorPanel(QDockWidget):
    """Right-side dock panel inspecting active document metadata, synopsis, yWriter scene fields, and snapshots."""
    document_modified = pyqtSignal(str)
    compare_snapshot_requested = pyqtSignal(str, str, str)  # doc_id, snap_text, current_text

    def __init__(self, parent=None):
        super().__init__("Inspector", parent)
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.LeftDockWidgetArea)

        self.project: Optional[MultiWriterProject] = None
        self.current_item_id: Optional[str] = None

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

        # Tab 3: Scene / yWriter Dramatic Metadata
        tab_scene = QWidget()
        scene_layout = QFormLayout(tab_scene)

        self.txt_pov = QLineEdit()
        self.txt_pov.setPlaceholderText("POV character name...")
        self.txt_pov.textChanged.connect(self._on_pov_changed)
        scene_layout.addRow("POV Character:", self.txt_pov)

        self.txt_location = QLineEdit()
        self.txt_location.setPlaceholderText("Scene setting / location...")
        self.txt_location.textChanged.connect(self._on_location_changed)
        scene_layout.addRow("Location:", self.txt_location)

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

        self.sp_tension = QSpinBox()
        self.sp_tension.setRange(1, 10)
        self.sp_tension.setValue(5)
        self.sp_tension.valueChanged.connect(self._on_tension_changed)
        scene_layout.addRow("Tension (1-10):", self.sp_tension)

        self.chk_unused = QCheckBox("Unused (exclude from compile & word count)")
        self.chk_unused.toggled.connect(self._on_unused_changed)
        scene_layout.addRow("", self.chk_unused)

        self.tabs.addTab(tab_scene, "Scene")

        # Tab 4: Snapshots (Version Control)
        tab_snaps = QWidget()
        snap_layout = QVBoxLayout(tab_snaps)

        snap_btns = QHBoxLayout()
        self.btn_take_snap = QPushButton("📸 Take Snapshot")
        self.btn_take_snap.clicked.connect(self._take_snapshot)
        snap_btns.addWidget(self.btn_take_snap)
        snap_layout.addLayout(snap_btns)

        self.list_snapshots = QListWidget()
        snap_layout.addWidget(self.list_snapshots)

        action_btns = QHBoxLayout()
        self.btn_restore_snap = QPushButton("Restore")
        self.btn_restore_snap.clicked.connect(self._restore_snapshot)
        self.btn_diff_snap = QPushButton("Compare Diff")
        self.btn_diff_snap.clicked.connect(self._compare_snapshot)
        action_btns.addWidget(self.btn_diff_snap)
        action_btns.addWidget(self.btn_restore_snap)
        snap_layout.addLayout(action_btns)

        self.tabs.addTab(tab_snaps, "Snapshots")

        layout.addWidget(self.tabs)
        self.setWidget(container)

    def load_item(self, project: MultiWriterProject, item_id: str):
        self.project = project
        self.current_item_id = item_id

        if item_id not in project.items:
            self.setEnabled(False)
            return

        self.setEnabled(True)
        item = project.items[item_id]

        widgets = (
            self.txt_synopsis, self.txt_notes, self.cb_status, self.cb_label,
            self.sp_target, self.txt_pov, self.txt_location, self.txt_goal,
            self.txt_conflict, self.txt_outcome, self.sp_tension, self.chk_unused,
        )
        for w in widgets:
            w.blockSignals(True)

        self.txt_synopsis.setPlainText(item.synopsis)
        self.txt_notes.setPlainText(item.notes)
        self.cb_status.setCurrentText(item.status)
        self.cb_label.setCurrentText(item.label)
        self.sp_target.setValue(item.target_words)

        self.txt_pov.setText(item.pov_character)
        self.txt_location.setText(item.location)
        self.txt_goal.setText(item.goal)
        self.txt_conflict.setText(item.conflict)
        self.txt_outcome.setText(item.outcome)
        self.sp_tension.setValue(item.tension_rating)
        self.chk_unused.setChecked(item.is_unused)

        for w in widgets:
            w.blockSignals(False)

        self.update_progress()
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

    def _on_location_changed(self, val=None):
        item = self._active_item()
        if item is not None:
            item.location = self.txt_location.text() if val is None else str(val)
            self.project.mark_dirty()

    def _on_tension_changed(self, val):
        item = self._active_item()
        if item is not None:
            item.tension_rating = max(1, min(10, int(val)))
            self.project.mark_dirty()

    def _on_unused_changed(self, checked):
        item = self._active_item()
        if item is not None:
            item.is_unused = bool(checked)
            self.project.mark_dirty()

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
            self.project.take_snapshot(self.current_item_id, note=note)
            self._refresh_snapshots()

    def _restore_snapshot(self):
        curr = self.list_snapshots.currentItem()
        if not curr or not self.project or not self.current_item_id:
            return
        snap_id = curr.data(Qt.ItemDataRole.UserRole)
        confirm = QMessageBox.question(
            self, "Restore Snapshot",
            "Are you sure you want to restore this snapshot? Current draft will be automatically backed up first.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if confirm == QMessageBox.StandardButton.Yes:
            restored = self.project.restore_snapshot(self.current_item_id, snap_id)
            if restored:
                self.document_modified.emit(self.current_item_id)
                self._refresh_snapshots()
            else:
                QMessageBox.warning(
                    self, "Snapshot Restore Failed",
                    "The selected snapshot file is missing or corrupt. Your live document was left untouched."
                )

    def _compare_snapshot(self):
        curr = self.list_snapshots.currentItem()
        if not curr or not self.project or not self.current_item_id:
            return
        snap_id = curr.data(Qt.ItemDataRole.UserRole)
        snap_text = self.project.get_snapshot_text(self.current_item_id, snap_id)
        current_text = self.project.get_text(self.current_item_id)
        self.compare_snapshot_requested.emit(self.current_item_id, snap_text, current_text)
