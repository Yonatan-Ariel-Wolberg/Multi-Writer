"""
Character & World-Building Dossier Studio.
Structured character sheets, role tracking, and world bible integrated with Scrivener Binder.
"""

from typing import Optional, Dict, Any, List
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QListWidget, 
                             QListWidgetItem, QFormLayout, QLineEdit, QTextEdit, 
                             QComboBox, QPushButton, QSplitter, QLabel, QMessageBox)
from PyQt6.QtCore import Qt, pyqtSignal
from ..core.project import MultiWriterProject


class CharacterDossierTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.project: Optional[MultiWriterProject] = None
        self.current_char_id: Optional[str] = None

        layout = QVBoxLayout(self)

        # Toolbar
        tb = QHBoxLayout()
        self.lbl_head = QLabel("<b>Character & World-Building Bible:</b>")
        tb.addWidget(self.lbl_head)

        self.btn_new_char = QPushButton("➕ New Character")
        self.btn_new_char.clicked.connect(self._add_character)
        self.btn_new_place = QPushButton("🏰 New Location")
        self.btn_new_place.clicked.connect(self._add_location)
        self.btn_save_sheet = QPushButton("💾 Save Sheet")
        self.btn_save_sheet.clicked.connect(self._save_sheet)

        tb.addWidget(self.btn_new_char)
        tb.addWidget(self.btn_new_place)
        tb.addStretch()
        tb.addWidget(self.btn_save_sheet)
        layout.addLayout(tb)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left list
        self.list_entities = QListWidget()
        self.list_entities.itemSelectionChanged.connect(self._on_item_selected)
        splitter.addWidget(self.list_entities)

        # Right Form
        form_widget = QWidget()
        form_layout = QFormLayout(form_widget)

        self.name_in = QLineEdit()
        self.role_in = QComboBox()
        self.role_in.addItems(["Protagonist", "Antagonist", "Mentor", "Sidekick", "Love Interest", "Foil", "Minor", "Location / Setting"])

        self.goal_in = QLineEdit()
        self.goal_in.setPlaceholderText("External Want (Tangible objective)")

        self.flaw_in = QLineEdit()
        self.flaw_in.setPlaceholderText("Internal Need / Fatal Flaw / Fear")

        self.bio_in = QTextEdit()
        self.bio_in.setPlaceholderText("Physical appearance, backstory, personality, voice...")

        self.relations_in = QTextEdit()
        self.relations_in.setPlaceholderText("Key relationships, conflicts, and dynamic...")

        form_layout.addRow("Entity Name:", self.name_in)
        form_layout.addRow("Narrative Role:", self.role_in)
        form_layout.addRow("Goal / Want:", self.goal_in)
        form_layout.addRow("Need / Flaw:", self.flaw_in)
        form_layout.addRow("Biography & Details:", self.bio_in)
        form_layout.addRow("Relationships:", self.relations_in)

        splitter.addWidget(form_widget)
        splitter.setSizes([260, 640])
        layout.addWidget(splitter)

    def load_project(self, project: MultiWriterProject):
        self.project = project
        self.list_entities.clear()
        for item_id, item in project.items.items():
            if item.type in ["character", "location"]:
                icon = "👤 " if item.type == "character" else "🏰 "
                list_item = QListWidgetItem(f"{icon}{item.title}")
                list_item.setData(Qt.ItemDataRole.UserRole, item_id)
                self.list_entities.addItem(list_item)

        if self.list_entities.count() > 0:
            self.list_entities.setCurrentRow(0)

    def _on_item_selected(self):
        item = self.list_entities.currentItem()
        if not item or not self.project:
            return
        item_id = item.data(Qt.ItemDataRole.UserRole)
        self.current_char_id = item_id

        doc_item = self.project.items.get(item_id)
        if not doc_item:
            return

        text = self.project.get_text(item_id)
        self.name_in.setText(doc_item.title)
        self.bio_in.setPlainText(text)

    def _add_character(self):
        if not self.project:
            return
        # Find characters folder
        folder_id = None
        for i_id, it in self.project.items.items():
            if it.title == "Characters":
                folder_id = i_id
                break
        doc = self.project.add_item("New Character", item_type="character", parent_id=folder_id)
        self.load_project(self.project)

    def _add_location(self):
        if not self.project:
            return
        folder_id = None
        for i_id, it in self.project.items.items():
            if "Location" in it.title or "World" in it.title:
                folder_id = i_id
                break
        doc = self.project.add_item("New Location", item_type="location", parent_id=folder_id)
        self.load_project(self.project)

    def _save_sheet(self):
        if not self.project or not self.current_char_id:
            return
        item = self.project.items.get(self.current_char_id)
        if not item:
            return

        item.title = self.name_in.text().strip() or item.title
        content = f"# {item.title}\n\n"
        content += f"- **Role**: {self.role_in.currentText()}\n"
        if self.goal_in.text():
            content += f"- **Goal**: {self.goal_in.text()}\n"
        if self.flaw_in.text():
            content += f"- **Flaw/Need**: {self.flaw_in.text()}\n"
        content += f"\n## Description & Notes\n\n{self.bio_in.toPlainText()}\n\n"
        if self.relations_in.toPlainText():
            content += f"## Relationships\n\n{self.relations_in.toPlainText()}\n"

        self.project.save_text(self.current_char_id, content)
        self.project.save()
        self.load_project(self.project)
        QMessageBox.information(self, "Saved", f"Sheet for '{item.title}' successfully saved!")
