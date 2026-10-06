"""
Scrivener Project Binder Widget.
Hierarchical tree of Manuscript folders, chapters, scenes, research notes, and trash.
"""

from typing import Optional, Dict
from PyQt6.QtWidgets import (QTreeWidget, QTreeWidgetItem, QMenu, QInputDialog, 
                             QMessageBox, QAbstractItemView)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QAction
from ..core.project import MultiWriterProject, BinderItem


class BinderTreeWidget(QTreeWidget):
    item_selected = pyqtSignal(str)   # item_id
    folder_selected = pyqtSignal(str) # folder_id

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project: Optional[MultiWriterProject] = None
        self.setHeaderLabels(["Project Binder"])
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._open_context_menu)
        self.itemClicked.connect(self._on_item_clicked)

        # Allow internal drag & drop
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    def load_project(self, project: MultiWriterProject):
        self.project = project
        self.clear()

        # Build tree starting from root_item_ids
        for root_id in project.root_item_ids:
            self._add_tree_node(None, root_id)

        self.expandAll()

    def _add_tree_node(self, parent_widget_item: Optional[QTreeWidgetItem], item_id: str):
        if not self.project or item_id not in self.project.items:
            return

        item = self.project.items[item_id]
        node = QTreeWidgetItem()
        node.setData(0, Qt.ItemDataRole.UserRole, item_id)

        # Set title with icon prefix
        icon = "📄 "
        if item.type == "folder":
            icon = "📁 "
        elif item.type == "character":
            icon = "👤 "
        elif item.type == "location":
            icon = "🏰 "
        elif item.type == "trash":
            icon = "🗑️ "

        node.setText(0, f"{icon}{item.title}")

        if parent_widget_item is None:
            self.addTopLevelItem(node)
        else:
            parent_widget_item.addChild(node)

        # Recursively add children
        for child_id in item.children:
            self._add_tree_node(node, child_id)

    def _on_item_clicked(self, tree_item: QTreeWidgetItem, col: int):
        item_id = tree_item.data(0, Qt.ItemDataRole.UserRole)
        if not self.project or item_id not in self.project.items:
            return
        item = self.project.items[item_id]
        if item.type == "folder":
            self.folder_selected.emit(item_id)
        else:
            self.item_selected.emit(item_id)

    def _open_context_menu(self, position):
        curr = self.itemAt(position)
        menu = QMenu()

        act_add_doc = menu.addAction("📄 New Document")
        act_add_folder = menu.addAction("📁 New Folder")
        menu.addSeparator()
        act_rename = menu.addAction("✏️ Rename")
        act_delete = menu.addAction("🗑️ Move to Trash")

        action = menu.exec(self.viewport().mapToGlobal(position))
        if not self.project:
            return

        parent_id = curr.data(0, Qt.ItemDataRole.UserRole) if curr else None

        if action == act_add_doc:
            title, ok = QInputDialog.getText(self, "New Document", "Document Title:")
            if ok and title.strip():
                item = self.project.add_item(title.strip(), item_type="text", parent_id=parent_id)
                self.project.save()
                self.load_project(self.project)
                self.item_selected.emit(item.id)

        elif action == act_add_folder:
            title, ok = QInputDialog.getText(self, "New Folder", "Folder Title:")
            if ok and title.strip():
                self.project.add_item(title.strip(), item_type="folder", parent_id=parent_id)
                self.project.save()
                self.load_project(self.project)

        elif action == act_rename and curr:
            item_id = curr.data(0, Qt.ItemDataRole.UserRole)
            old_title = self.project.items[item_id].title
            title, ok = QInputDialog.getText(self, "Rename Item", "New Title:", text=old_title)
            if ok and title.strip():
                self.project.items[item_id].title = title.strip()
                self.project.save()
                self.load_project(self.project)

        elif action == act_delete and curr:
            item_id = curr.data(0, Qt.ItemDataRole.UserRole)
            self.project.delete_item(item_id)
            self.project.save()
            self.load_project(self.project)
