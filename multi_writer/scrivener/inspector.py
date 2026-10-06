"""
Scrivener-style Inspector Panel (Dock Widget).
Provides Synopsis, Document Notes, Status/Label Metadata, Targets, and Snapshots.
"""

from typing import Optional
from PyQt6.QtWidgets import (QDockWidget, QWidget, QVBoxLayout, QHBoxLayout, 
                             QLabel, QTextEdit, QComboBox, QSpinBox, 
                             QPushButton, QListWidget, QListWidgetItem,
                             QTabWidget, QInputDialog, QMessageBox, QProgressBar)
from PyQt6.QtCore import Qt, pyqtSignal
from ..core.project import MultiWriterProject, BinderItem


class InspectorPanel(QDockWidget):
    """Right-side dock panel inspecting active document metadata, synopsis, and snapshots."""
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

        # Tab 3: Snapshots (Version Control)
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

        # Block signals during loading
        self.txt_synopsis.blockSignals(True)
        self.txt_notes.blockSignals(True)
        self.cb_status.blockSignals(True)
        self.cb_label.blockSignals(True)
        self.sp_target.blockSignals(True)

        self.txt_synopsis.setPlainText(item.synopsis)
        self.txt_notes.setPlainText(item.notes)
        self.cb_status.setCurrentText(item.status)
        self.cb_label.setCurrentText(item.label)
        self.sp_target.setValue(item.target_words)

        self.txt_synopsis.blockSignals(False)
        self.txt_notes.blockSignals(False)
        self.cb_status.blockSignals(False)
        self.cb_label.blockSignals(False)
        self.sp_target.blockSignals(False)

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

    def _on_synopsis_changed(self):
        if self.project and self.current_item_id:
            self.project.items[self.current_item_id].synopsis = self.txt_synopsis.toPlainText()

    def _on_notes_changed(self):
        if self.project and self.current_item_id:
            self.project.items[self.current_item_id].notes = self.txt_notes.toPlainText()

    def _on_status_changed(self, val):
        if self.project and self.current_item_id:
            self.project.items[self.current_item_id].status = val

    def _on_label_changed(self, val):
        if self.project and self.current_item_id:
            self.project.items[self.current_item_id].label = val

    def _on_target_changed(self, val):
        if self.project and self.current_item_id:
            self.project.items[self.current_item_id].target_words = val
            self.update_progress()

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
        confirm = QMessageBox.question(self, "Restore Snapshot",
                                       "Are you sure you want to restore this snapshot? Current draft will be automatically backed up first.",
                                       QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if confirm == QMessageBox.StandardButton.Yes:
            self.project.restore_snapshot(self.current_item_id, snap_id)
            self.document_modified.emit(self.current_item_id)
            self._refresh_snapshots()

    def _compare_snapshot(self):
        curr = self.list_snapshots.currentItem()
        if not curr or not self.project or not self.current_item_id:
            return
        snap_id = curr.data(Qt.ItemDataRole.UserRole)
        snap_text = self.project.get_snapshot_text(self.current_item_id, snap_id)
        current_text = self.project.get_text(self.current_item_id)
        self.compare_snapshot_requested.emit(self.current_item_id, snap_text, current_text)
