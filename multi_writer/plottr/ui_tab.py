"""
Plottr Visual Timeline UI Component.
Interactive 2D matrix of Plotlines (rows) vs Chapters/Beats (columns) with Scene Cards.
"""

from typing import Optional
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QTableWidget, 
                             QTableWidgetItem, QPushButton, QComboBox, QLabel, 
                             QInputDialog, QDialog, QFormLayout, QLineEdit, 
                             QTextEdit, QMessageBox, QHeaderView)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QBrush
from .timeline import PlotTimelineData, Plotline, StoryBeatColumn, SceneCard
from ..core.project import MultiWriterProject


class SceneCardDialog(QDialog):
    def __init__(self, card: Optional[SceneCard] = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Plottr Scene Card")
        self.resize(450, 350)
        self.card = card or SceneCard()

        layout = QFormLayout(self)

        self.title_in = QLineEdit(self.card.title)
        self.desc_in = QTextEdit()
        self.desc_in.setPlainText(self.card.description)
        self.chars_in = QLineEdit(", ".join(self.card.characters))
        self.chars_in.setPlaceholderText("Comma-separated character names")
        self.places_in = QLineEdit(", ".join(self.card.places))
        self.places_in.setPlaceholderText("Comma-separated locations")

        layout.addRow("Scene Title:", self.title_in)
        layout.addRow("Beat Description:", self.desc_in)
        layout.addRow("Characters:", self.chars_in)
        layout.addRow("Locations:", self.places_in)

        btns = QHBoxLayout()
        btn_save = QPushButton("Save Card")
        btn_save.clicked.connect(self.accept)
        btn_del = QPushButton("Delete Card")
        btn_del.clicked.connect(self._on_delete)
        self.deleted = False

        btns.addWidget(btn_del)
        btns.addStretch()
        btns.addWidget(btn_save)
        layout.addRow(btns)

    def _on_delete(self):
        self.deleted = True
        self.accept()

    def get_card(self) -> SceneCard:
        self.card.title = self.title_in.text().strip() or "Untitled Scene"
        self.card.description = self.desc_in.toPlainText().strip()
        self.card.characters = [c.strip() for c in self.chars_in.text().split(",") if c.strip()]
        self.card.places = [p.strip() for p in self.places_in.text().split(",") if p.strip()]
        return self.card


class PlottrTimelineTab(QWidget):
    open_binder_scene = pyqtSignal(str)

    def __init__(self, data: Optional[PlotTimelineData] = None, parent=None):
        super().__init__(parent)
        self.data = data or PlotTimelineData.create_template("save_the_cat")
        self.project: Optional[MultiWriterProject] = None

        layout = QVBoxLayout(self)

        # Toolbar
        tb = QHBoxLayout()
        self.lbl_title = QLabel("<b>Plottr Narrative Timeline:</b>")
        tb.addWidget(self.lbl_title)

        self.btn_add_line = QPushButton("➕ Add Plotline")
        self.btn_add_line.clicked.connect(self._add_plotline)
        self.btn_add_col = QPushButton("➕ Add Chapter/Beat")
        self.btn_add_col.clicked.connect(self._add_column)

        self.cb_template = QComboBox()
        self.cb_template.addItems([
            "Templates: Save the Cat (15 Beats)",
            "Templates: Hero's Journey (12 Stages)",
            "Templates: Academic IMRaD",
            "Templates: Blank 5 Chapters"
        ])
        self.btn_apply_template = QPushButton("Apply Template")
        self.btn_apply_template.clicked.connect(self._apply_template)

        self.btn_sync = QPushButton("⚡ Sync Cards to Binder")
        self.btn_sync.clicked.connect(self._sync_to_binder)

        tb.addWidget(self.btn_add_line)
        tb.addWidget(self.btn_add_col)
        tb.addWidget(self.cb_template)
        tb.addWidget(self.btn_apply_template)
        tb.addStretch()
        tb.addWidget(self.btn_sync)
        layout.addLayout(tb)

        # Matrix
        self.table = QTableWidget()
        self.table.itemDoubleClicked.connect(self._on_cell_double_click)
        layout.addWidget(self.table)

        self._refresh_matrix()

    def set_project(self, project: MultiWriterProject):
        self.project = project

    def _refresh_matrix(self):
        self.table.clear()
        self.table.setRowCount(len(self.data.plotlines))
        self.table.setColumnCount(len(self.data.columns))

        # Headers
        self.table.setHorizontalHeaderLabels([c.title for c in self.data.columns])
        self.table.setVerticalHeaderLabels([p.title for p in self.data.plotlines])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)

        for r_idx, line in enumerate(self.data.plotlines):
            for c_idx, col in enumerate(self.data.columns):
                card = self.data.get_card(line.id, col.id)
                if card:
                    item = QTableWidgetItem(f"{card.title}\n{card.description[:40]}...")
                    item.setToolTip(f"{card.title}\n\n{card.description}")
                    # Card background tint
                    item.setBackground(QBrush(QColor("#eff6ff")))
                else:
                    item = QTableWidgetItem("+ Add Scene")
                    item.setForeground(QBrush(QColor("#9ca3af")))
                self.table.setItem(r_idx, c_idx, item)

    def _on_cell_double_click(self, table_item):
        r = table_item.row()
        c = table_item.column()
        if 0 <= r < len(self.data.plotlines) and 0 <= c < len(self.data.columns):
            line = self.data.plotlines[r]
            col = self.data.columns[c]
            card = self.data.get_card(line.id, col.id)

            diag = SceneCardDialog(card, self)
            if diag.exec() == QDialog.DialogCode.Accepted:
                if diag.deleted:
                    self.data.remove_card(line.id, col.id)
                else:
                    updated = diag.get_card()
                    self.data.set_card(line.id, col.id, updated)
                self._refresh_matrix()

    def _add_plotline(self):
        title, ok = QInputDialog.getText(self, "New Plotline", "Plotline name (e.g., Subplot B, Mystery):")
        if ok and title.strip():
            self.data.add_plotline(title.strip())
            self._refresh_matrix()

    def _add_column(self):
        title, ok = QInputDialog.getText(self, "New Chapter / Beat", "Beat or Chapter title:")
        if ok and title.strip():
            self.data.add_column(title.strip())
            self._refresh_matrix()

    def _apply_template(self):
        txt = self.cb_template.currentText()
        if "Save the Cat" in txt:
            tmpl = "save_the_cat"
        elif "Hero's Journey" in txt:
            tmpl = "heros_journey"
        elif "IMRaD" in txt:
            tmpl = "academic_imrad"
        else:
            tmpl = "blank"

        self.data = PlotTimelineData.create_template(tmpl)
        self._refresh_matrix()

    def _sync_to_binder(self):
        if not self.project:
            QMessageBox.information(self, "Notice", "Open a project first to sync cards to Binder.")
            return

        # Find or create a Plottr Scenes folder in binder
        plot_folder_id = None
        for i_id, item in self.project.items.items():
            if item.title == "Plottr Scenes":
                plot_folder_id = i_id
                break

        if not plot_folder_id:
            folder = self.project.add_item("Plottr Scenes", item_type="folder")
            plot_folder_id = folder.id

        created_count = 0
        for key, card in self.data.cards.items():
            if not card.binder_item_id or card.binder_item_id not in self.project.items:
                doc = self.project.add_item(card.title, item_type="text",
                                            parent_id=plot_folder_id,
                                            synopsis=card.description)
                card.binder_item_id = doc.id
                content = f"# {card.title}\n\n**Synopsis**: {card.description}\n\n"
                if card.characters:
                    content += f"**Characters**: {', '.join(card.characters)}\n\n"
                if card.places:
                    content += f"**Setting**: {', '.join(card.places)}\n\n"
                self.project.save_text(doc.id, content)
                created_count += 1

        self.project.save()
        QMessageBox.information(self, "Sync Complete", f"Successfully synced {created_count} scene cards into your Scrivener Binder!")
