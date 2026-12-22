"""
Plottr Visual Timeline UI Component.
Interactive 2D matrix of Plotlines (rows) vs Chapters/Beats (columns) with Scene Cards
and full atomic JSON persistence to `project.plottr_file`.
"""

import os
import json
import logging
from typing import Optional, Tuple
try:
    from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QTableWidget,
                                 QTableWidgetItem, QPushButton, QComboBox, QLabel,
                                 QInputDialog, QDialog, QFormLayout, QLineEdit,
                                 QTextEdit, QMessageBox, QHeaderView)
    from PyQt6.QtCore import Qt, pyqtSignal
    from PyQt6.QtGui import QColor, QBrush
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False

    class _DummySignal:
        def __init__(self): self._cbs = []
        def connect(self, cb): self._cbs.append(cb)
        def emit(self, *a, **k):
            for cb in list(self._cbs): cb(*a, **k)

    def pyqtSignal(*args, **kwargs):
        return _DummySignal()

    class _DummyHeader:
        def setSectionResizeMode(self, *a): pass

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._text = str(args[0]) if args and isinstance(args[0], str) else ""
            self._stylesheet = ""
            self._items = []
            self._cells = {}
            self._rows = 0
            self._cols = 0
            self.clicked = _DummySignal()
            self.itemDoubleClicked = _DummySignal()
        def setWindowTitle(self, *a): pass
        def resize(self, *a): pass
        def setContentsMargins(self, *a): pass
        def setSpacing(self, *a): pass
        def setStyleSheet(self, css="", *a): self._stylesheet = str(css)
        def styleSheet(self): return self._stylesheet
        def setAlternatingRowColors(self, *a): pass
        def addWidget(self, *a): pass
        def addLayout(self, *a): pass
        def addStretch(self, *a): pass
        def addRow(self, *a): pass
        def setPlaceholderText(self, *a): pass
        def setPlainText(self, txt): self._text = str(txt)
        def toPlainText(self): return self._text
        def text(self): return self._text
        def addItems(self, items):
            self._items.extend(items)
            if self._items and not self._text:
                self._text = self._items[0]
        def setCurrentText(self, txt): self._text = str(txt)
        def currentText(self): return self._text
        def clear(self): self._cells.clear()
        def setRowCount(self, r): self._rows = r
        def setColumnCount(self, c): self._cols = c
        def rowCount(self): return self._rows
        def columnCount(self): return self._cols
        def setHorizontalHeaderLabels(self, labels): self._hlabels = list(labels)
        def setVerticalHeaderLabels(self, labels): self._vlabels = list(labels)
        def horizontalHeader(self): return _DummyHeader()
        def setItem(self, r, c, it): self._cells[(r, c)] = it
        def item(self, r, c): return self._cells.get((r, c))
        def accept(self): pass

    class QTableWidgetItem:
        def __init__(self, text=""):
            self._text = str(text)
            self._flags = 1
            self._bg = None
            self._fg = None
        def text(self): return self._text
        def setToolTip(self, *a): pass
        def setBackground(self, brush): self._bg = brush
        def setForeground(self, brush): self._fg = brush
        def background(self): return self._bg
        def foreground(self): return self._fg
        def flags(self): return self._flags
        def setFlags(self, f): self._flags = f

    class QWidget(_DummyWidget): pass
    class QVBoxLayout(_DummyWidget): pass
    class QHBoxLayout(_DummyWidget): pass
    class QTableWidget(_DummyWidget): pass
    class QPushButton(_DummyWidget): pass
    class QComboBox(_DummyWidget): pass
    class QLabel(_DummyWidget): pass
    class QDialog(_DummyWidget):
        class DialogCode:
            Accepted = 1
        def exec(self): return 0
    class QFormLayout(_DummyWidget): pass
    class QLineEdit(_DummyWidget): pass
    class QTextEdit(_DummyWidget): pass
    class QHeaderView:
        class ResizeMode:
            ResizeToContents = 0
    class QInputDialog:
        @staticmethod
        def getText(*a, **k): return ("", False)
    class QMessageBox:
        class StandardButton:
            Yes = 1
            No = 2
        @staticmethod
        def information(*a, **k): pass
        @staticmethod
        def question(*a, **k): return 2
    class QColor:
        def __init__(self, color="", *a):
            self._color = str(color)
        def name(self):
            return self._color
    class QBrush:
        def __init__(self, color=None, *a):
            self._color = color
        def color(self):
            return self._color
    class Qt:
        class ItemFlag:
            ItemIsEditable = 1

from .timeline import PlotTimelineData, Plotline, StoryBeatColumn, SceneCard
from ..core.project import MultiWriterProject
from ..core.recovery import atomic_write

logger = logging.getLogger(__name__)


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
        self.link_action: Optional[str] = None

        link_label = "🔗 Open Linked Chapter" if self.card.binder_item_id else "🔗 Create & Link Chapter"
        self.btn_link_chapter = QPushButton(link_label)
        self.btn_link_chapter.clicked.connect(self._on_link_chapter)

        btns.addWidget(btn_del)
        btns.addWidget(self.btn_link_chapter)
        btns.addStretch()
        btns.addWidget(btn_save)
        layout.addRow(btns)

    def _on_delete(self):
        self.deleted = True
        self.accept()

    def _on_link_chapter(self):
        self.link_action = "open" if self.card.binder_item_id else "create"
        self.accept()

    def get_card(self) -> SceneCard:
        self.card.title = self.title_in.text().strip() or "Untitled Scene"
        self.card.description = self.desc_in.toPlainText().strip()
        self.card.characters = [c.strip() for c in self.chars_in.text().split(",") if c.strip()]
        self.card.places = [p.strip() for p in self.places_in.text().split(",") if p.strip()]
        return self.card


class PlottrTimelineTab(QWidget):
    open_binder_scene = pyqtSignal(str)
    open_binder_item_requested = pyqtSignal(str)
    create_linked_scene_requested = pyqtSignal(str, str)  # (title, synopsis)

    def __init__(self, data: Optional[PlotTimelineData] = None, parent=None):
        super().__init__(parent)
        self.data = data or PlotTimelineData.create_template("save_the_cat")
        self.project: Optional[MultiWriterProject] = None
        self._is_dark_theme: bool = True
        self._last_edited_cell: Optional[Tuple[str, str]] = None
        self._last_edited_card: Optional[SceneCard] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # Toolbar
        tb = QHBoxLayout()
        tb.setSpacing(6)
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

        self.apply_theme(self._is_dark_theme)

    def apply_theme(self, dark: bool) -> None:
        """Applies cohesive Dark or Light styling to the timeline matrix and re-renders cells."""
        self._is_dark_theme = bool(dark)
        if self._is_dark_theme:
            self.lbl_title.setStyleSheet("color: #f8fafc;")
            self.table.setStyleSheet("""
                QTableWidget {
                    background-color: #0f172a;
                    color: #f8fafc;
                    gridline-color: #334155;
                    border: 1px solid #334155;
                    border-radius: 6px;
                    selection-background-color: #3730a3;
                    selection-color: #ffffff;
                }
                QHeaderView::section {
                    background-color: #1e293b;
                    color: #e2e8f0;
                    border: 1px solid #334155;
                    padding: 5px 8px;
                    font-weight: bold;
                }
                QTableCornerButton::section {
                    background-color: #1e293b;
                    border: 1px solid #334155;
                }
            """)
        else:
            self.lbl_title.setStyleSheet("color: #0f172a;")
            self.table.setStyleSheet("""
                QTableWidget {
                    background-color: #ffffff;
                    color: #0f172a;
                    gridline-color: #e2e8f0;
                    border: 1px solid #cbd5e1;
                    border-radius: 6px;
                    selection-background-color: #dbeafe;
                    selection-color: #0f172a;
                }
                QHeaderView::section {
                    background-color: #f1f5f9;
                    color: #1e293b;
                    border: 1px solid #cbd5e1;
                    padding: 5px 8px;
                    font-weight: bold;
                }
                QTableCornerButton::section {
                    background-color: #f1f5f9;
                    border: 1px solid #cbd5e1;
                }
            """)
        self._refresh_matrix()

    def set_project(self, project: Optional[MultiWriterProject]):
        """
        Attaches a project and loads its `plottr.json` timeline data.
        Starts with a clean, fresh timeline if `plottr.json` does not exist so
        data from a previous project NEVER leaks across projects.
        """
        self.project = project
        if project is not None and getattr(project, "plottr_file", None) and os.path.isfile(project.plottr_file):
            try:
                with open(project.plottr_file, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                self.data = PlotTimelineData.from_dict(raw)
            except Exception as exc:
                logger.warning("Failed to load plottr.json from %s: %s", project.plottr_file, exc)
                self.data = PlotTimelineData()
        else:
            # Start fresh with zero cross-project leakage
            self.data = PlotTimelineData()

        self._refresh_matrix()

    def save_to_project(self) -> bool:
        """Atomically saves the current Plottr timeline to `project.plottr_file`."""
        if not self.project or not getattr(self.project, "plottr_file", None):
            return False
        payload = json.dumps(self.data.to_dict(), indent=2)
        atomic_write(self.project.plottr_file, payload)
        return True

    def _refresh_matrix(self):
        self.table.clear()
        self.table.setRowCount(len(self.data.plotlines))
        self.table.setColumnCount(len(self.data.columns))

        self.table.setHorizontalHeaderLabels([c.title for c in self.data.columns])
        self.table.setVerticalHeaderLabels([p.title for p in self.data.plotlines])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)

        is_dark = getattr(self, "_is_dark_theme", True)
        card_bg = QColor("#1e3a5f") if is_dark else QColor("#eff6ff")
        card_fg = QColor("#f8fafc") if is_dark else QColor("#0f172a")
        empty_bg = QColor("#0f172a") if is_dark else QColor("#ffffff")
        empty_fg = QColor("#64748b") if is_dark else QColor("#94a3b8")

        for r_idx, line in enumerate(self.data.plotlines):
            for c_idx, col in enumerate(self.data.columns):
                card = self.data.get_card(line.id, col.id)
                if card:
                    preview = (card.description[:40] + "...") if len(card.description) > 40 else card.description
                    linked_prefix = "🔗 " if card.binder_item_id else ""
                    title_line = f"{linked_prefix}{card.title}"
                    item = QTableWidgetItem(f"{title_line}\n{preview}" if preview else title_line)
                    tooltip_suffix = "\n[Linked to Binder Chapter]" if card.binder_item_id else ""
                    item.setToolTip(f"{card.title}\n\n{card.description}{tooltip_suffix}")
                    item.setBackground(QBrush(card_bg))
                    item.setForeground(QBrush(card_fg))
                else:
                    item = QTableWidgetItem("+ Add Scene")
                    item.setBackground(QBrush(empty_bg))
                    item.setForeground(QBrush(empty_fg))
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(r_idx, c_idx, item)

    def bind_last_card_to_item(self, item_id: str) -> bool:
        """Binds the most recently edited/requested scene card to a Binder item ID and refreshes."""
        clean_id = str(item_id or "").strip()
        if not clean_id:
            return False
        target_card = self._last_edited_card
        if target_card is None and self._last_edited_cell is not None:
            line_id, col_id = self._last_edited_cell
            target_card = self.data.get_card(line_id, col_id)
        if target_card is None:
            return False
        target_card.binder_item_id = clean_id
        if self.project:
            self.project.mark_dirty()
            self.save_to_project()
        self._refresh_matrix()
        return True

    def request_open_or_create_for_cell(self, row: int, col: int) -> bool:
        """Programmatically opens the linked Binder chapter or requests creation for a cell's card."""
        if not (0 <= row < len(self.data.plotlines) and 0 <= col < len(self.data.columns)):
            return False
        line = self.data.plotlines[row]
        column = self.data.columns[col]
        card = self.data.get_card(line.id, column.id)
        if card is None:
            return False
        self._last_edited_cell = (line.id, column.id)
        self._last_edited_card = card
        if card.binder_item_id:
            self.open_binder_item_requested.emit(card.binder_item_id)
            self.open_binder_scene.emit(card.binder_item_id)
        else:
            self.create_linked_scene_requested.emit(card.title, card.description)
        return True

    def _on_cell_double_click(self, table_item):
        r = table_item.row()
        c = table_item.column()
        if 0 <= r < len(self.data.plotlines) and 0 <= c < len(self.data.columns):
            line = self.data.plotlines[r]
            col = self.data.columns[c]
            card = self.data.get_card(line.id, col.id)
            self._last_edited_cell = (line.id, col.id)

            diag = SceneCardDialog(card, self)
            if diag.exec() == QDialog.DialogCode.Accepted:
                if diag.deleted:
                    self.data.remove_card(line.id, col.id)
                    self._last_edited_card = None
                    if self.project:
                        self.project.mark_dirty()
                    self._refresh_matrix()
                else:
                    updated = diag.get_card()
                    self.data.set_card(line.id, col.id, updated)
                    self._last_edited_card = updated
                    if self.project:
                        self.project.mark_dirty()
                    self._refresh_matrix()
                    if diag.link_action == "open" and updated.binder_item_id:
                        self.open_binder_item_requested.emit(updated.binder_item_id)
                        self.open_binder_scene.emit(updated.binder_item_id)
                    elif diag.link_action == "create":
                        self.create_linked_scene_requested.emit(updated.title, updated.description)

    def _add_plotline(self):
        title, ok = QInputDialog.getText(self, "New Plotline", "Plotline name (e.g., Subplot B, Mystery):")
        if ok and title.strip():
            self.data.add_plotline(title.strip())
            if self.project:
                self.project.mark_dirty()
            self._refresh_matrix()

    def _add_column(self):
        title, ok = QInputDialog.getText(self, "New Chapter / Beat", "Beat or Chapter title:")
        if ok and title.strip():
            self.data.add_column(title.strip())
            if self.project:
                self.project.mark_dirty()
            self._refresh_matrix()

    def _apply_template(self):
        # Always confirm before wiping existing scene cards
        if self.data.cards:
            confirm = QMessageBox.question(
                self,
                "Replace Existing Timeline?",
                f"Your timeline currently has {len(self.data.cards)} scene card(s). "
                "Applying a template will replace them. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if confirm != QMessageBox.StandardButton.Yes:
                return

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
        if self.project:
            self.project.mark_dirty()
        self._refresh_matrix()

    def _sync_to_binder(self):
        if not self.project:
            QMessageBox.information(self, "Notice", "Open a project first to sync cards to Binder.")
            return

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

        self.save_to_project()
        self.project.save()
        self._refresh_matrix()
        QMessageBox.information(self, "Sync Complete", f"Successfully synced {created_count} scene cards into your Scrivener Binder!")
