"""
Scrivener-style Outliner View.
Multi-column tabular overview of document hierarchy, word targets, progress bars, and metadata.
"""

from typing import Optional, List
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QTableWidget, QTableWidgetItem, 
                             QHeaderView, QProgressBar, QLabel, QHBoxLayout)
from PyQt6.QtCore import Qt, pyqtSignal
from ..core.project import MultiWriterProject, BinderItem


class OutlinerView(QWidget):
    open_document_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project: Optional[MultiWriterProject] = None
        self.item_id_map: List[str] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        header = QHBoxLayout()
        self.lbl_title = QLabel("<b>Manuscript Outliner</b>")
        header.addWidget(self.lbl_title)
        header.addStretch()
        layout.addLayout(header)

        self.table = QTableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels([
            "Title", "Synopsis", "Status", "Label", "Word Count", "Target / Progress"
        ])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.itemDoubleClicked.connect(self._on_double_click)
        self.table.itemChanged.connect(self._on_item_changed)

        layout.addWidget(self.table)

    def populate(self, project: MultiWriterProject, root_folder_id: Optional[str] = None):
        self.project = project
        self.item_id_map.clear()
        self.table.blockSignals(True)
        self.table.setRowCount(0)

        if root_folder_id and root_folder_id in project.items:
            items_to_show = project.get_all_descendant_ids(root_folder_id)
        else:
            items_to_show = []
            for r_id in project.root_item_ids:
                items_to_show.append(r_id)
                items_to_show.extend(project.get_all_descendant_ids(r_id))

        row = 0
        for item_id in items_to_show:
            if item_id not in project.items:
                continue
            item = project.items[item_id]
            words = project.get_word_count(item_id) if item.type != "folder" else 0

            self.table.insertRow(row)
            self.item_id_map.append(item_id)

            prefix = "📁 " if item.type == "folder" else "📄 "
            t_item = QTableWidgetItem(f"{prefix}{item.title}")
            t_item.setFlags(t_item.flags() & ~Qt.ItemFlag.ItemIsEditable)

            s_item = QTableWidgetItem(item.synopsis)
            stat_item = QTableWidgetItem(item.status)
            lbl_item = QTableWidgetItem(item.label)
            w_item = QTableWidgetItem(str(words) if item.type != "folder" else "-")
            w_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            self.table.setItem(row, 0, t_item)
            self.table.setItem(row, 1, s_item)
            self.table.setItem(row, 2, stat_item)
            self.table.setItem(row, 3, lbl_item)
            self.table.setItem(row, 4, w_item)

            if item.target_words > 0 and item.type != "folder":
                prog_bar = QProgressBar()
                pct = min(100, int((words / item.target_words) * 100))
                prog_bar.setValue(pct)
                prog_bar.setFormat(f"{pct}% ({item.target_words}w)")
                self.table.setCellWidget(row, 5, prog_bar)
            else:
                p_item = QTableWidgetItem("-")
                p_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, 5, p_item)

            row += 1

        self.table.blockSignals(False)

    def _on_item_changed(self, table_item: QTableWidgetItem):
        row = table_item.row()
        col = table_item.column()
        if not self.project or row < 0 or row >= len(self.item_id_map):
            return
        item_id = self.item_id_map[row]
        if item_id not in self.project.items:
            return
        binder_item = self.project.items[item_id]
        val = table_item.text().strip()
        if col == 1:
            binder_item.synopsis = val
        elif col == 2:
            binder_item.status = val
        elif col == 3:
            binder_item.label = val
        else:
            return
        self.project._dirty = True
        self.project.save()

    def _on_double_click(self, table_item):
        row = table_item.row()
        if 0 <= row < len(self.item_id_map):
            doc_id = self.item_id_map[row]
            self.open_document_requested.emit(doc_id)
