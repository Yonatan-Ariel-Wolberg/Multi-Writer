"""
Scrivener Project Binder Widget.
Hierarchical tree of Manuscript folders, chapters, scenes, research notes, and trash.
"""

from typing import Optional, Tuple
try:
    from PyQt6.QtWidgets import (QTreeWidget, QTreeWidgetItem, QMenu, QInputDialog,
                                 QMessageBox, QAbstractItemView)
    from PyQt6.QtCore import Qt, pyqtSignal
    from PyQt6.QtGui import QIcon, QAction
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

    class QTreeWidgetItem:
        def __init__(self):
            self._data = {}
            self._text = {}
            self._children = []
        def setData(self, col, role, val): self._data[(col, role)] = val
        def data(self, col, role): return self._data.get((col, role))
        def setText(self, col, text): self._text[col] = text
        def text(self, col): return self._text.get(col, "")
        def addChild(self, child): self._children.append(child)

    class QTreeWidget:
        def __init__(self, parent=None):
            self._top_items = []
            self._current = None
            self.customContextMenuRequested = _DummySignal()
            self.itemClicked = _DummySignal()
        def setHeaderLabels(self, *a): pass
        def setContextMenuPolicy(self, *a): pass
        def setDragDropMode(self, *a): pass
        def setDefaultDropAction(self, *a): pass
        def clear(self): self._top_items.clear()
        def addTopLevelItem(self, node): self._top_items.append(node)
        def expandAll(self): pass
        def currentItem(self): return self._current
        def itemAt(self, pos): return None
        def dropEvent(self, event): pass
        def viewport(self):
            class _VP:
                def mapToGlobal(self, pos): return pos
            return _VP()

    class QAbstractItemView:
        class DragDropMode:
            InternalMove = 1

    class Qt:
        class ContextMenuPolicy:
            CustomContextMenu = 1
        class DropAction:
            MoveAction = 1
        class ItemDataRole:
            UserRole = 256

    class QMenu:
        def addAction(self, text): return text
        def addSeparator(self): pass
        def exec(self, *a): return None

    class QInputDialog:
        @staticmethod
        def getText(*a, **k): return ("", False)

    class QMessageBox: pass
    class QIcon: pass
    class QAction: pass

from ..core.project import MultiWriterProject, BinderItem


class BinderTreeWidget(QTreeWidget):
    item_selected = pyqtSignal(str)   # item_id
    folder_selected = pyqtSignal(str) # folder_id

    CONTAINER_TYPES = frozenset({"folder", "trash"})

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

    @classmethod
    def resolve_parent_for_new_child(
        cls,
        project: MultiWriterProject,
        selected_item_id: Optional[str],
    ) -> Optional[str]:
        """
        Resolves the parent folder ID when creating a new document/folder in the Binder.
        Forbids nesting children underneath 'text' (or other non-container) items by
        placing the new item as a sibling under the selected item's parent folder instead.
        """
        if not selected_item_id or selected_item_id not in project.items:
            return None
        selected = project.items[selected_item_id]
        if selected.type == "folder":
            return selected_item_id
        # Non-folder items (e.g. 'text', 'character', 'location', 'research') cannot own children
        return selected.parent_id

    @classmethod
    def compute_drop_target(
        cls,
        project: MultiWriterProject,
        source_id: str,
        target_id: Optional[str],
    ) -> Optional[Tuple[Optional[str], Optional[int]]]:
        """
        Computes (new_parent_id, target_index) for drag-and-drop without downward off-by-one shift
        and without permitting children to be nested under non-container ('text') items.
        Returns None when the drop is a no-op or invalid.
        """
        if not source_id or source_id not in project.items:
            return None
        if target_id == source_id:
            return None

        source_data = project.items[source_id]

        if target_id is None:
            return (None, None)

        target_data = project.items.get(target_id)
        if not target_data:
            return None

        if target_data.type in cls.CONTAINER_TYPES:
            return (target_id, None)

        # Dropping onto a non-container item (e.g. 'text'): insert as sibling directly AFTER target_id
        new_parent_id = target_data.parent_id
        if new_parent_id and new_parent_id in project.items:
            siblings = project.items[new_parent_id].children
        else:
            new_parent_id = None
            siblings = project.root_item_ids

        if target_id not in siblings:
            return (new_parent_id, None)

        raw_target_idx = siblings.index(target_id)
        # When moving downward within the SAME parent, move_item() removes source_id first,
        # which shifts target_id left by 1 -> inserting at raw_target_idx places source right AFTER target!
        if source_data.parent_id == new_parent_id and source_id in siblings:
            old_idx = siblings.index(source_id)
            if old_idx < raw_target_idx:
                return (new_parent_id, raw_target_idx)

        return (new_parent_id, raw_target_idx + 1)

    def dropEvent(self, event):
        source_item = self.currentItem()
        if not source_item or not self.project:
            super().dropEvent(event)
            return

        source_id = source_item.data(0, Qt.ItemDataRole.UserRole)
        pos = event.position().toPoint() if hasattr(event, 'position') else event.pos()
        target_item = self.itemAt(pos)
        target_id = target_item.data(0, Qt.ItemDataRole.UserRole) if target_item else None

        drop_res = self.compute_drop_target(self.project, source_id, target_id)
        if drop_res is None:
            event.ignore()
            return

        new_parent_id, target_index = drop_res
        try:
            self.project.move_item(source_id, new_parent_id, index=target_index)
            self.project.save()
            self.load_project(self.project)
            event.accept()
        except Exception:
            event.ignore()

    def rename_item(self, item_id: str, new_title: str) -> bool:
        """Renames a binder item, explicitly marking the project dirty before saving."""
        clean = (new_title or "").strip()
        if not self.project or not clean or item_id not in self.project.items:
            return False
        self.project.items[item_id].title = clean
        self.project.mark_dirty()
        self.project.save()
        self.load_project(self.project)
        return True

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

        selected_id = curr.data(0, Qt.ItemDataRole.UserRole) if curr else None
        parent_id = self.resolve_parent_for_new_child(self.project, selected_id)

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
                self.rename_item(item_id, title.strip())

        elif action == act_delete and curr:
            item_id = curr.data(0, Qt.ItemDataRole.UserRole)
            self.project.delete_item(item_id)
            self.project.save()
            self.load_project(self.project)
