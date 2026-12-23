"""
Multi-Writer — Scrivener Project Binder Tree Widget
======================================================================
Module:       multi_writer.scrivener.binder
Layer:        Scrivener
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: optional PySide6 (or PyQt6) via multi_writer.ui.qt_compat;
              multi_writer.core.{project,chronology}

Purpose:
    Implements the hierarchical Scrivener-style Project Binder tree with
    safe drag-and-drop reparenting, Smart and Static Collections filtering,
    document Split/Merge, bulk Status/Label metadata updates, and Trash
    origin tracking with one-click Restore and Empty Trash actions.

Key Invariants & Design Notes:
    - PySide6-first via qt_compat with zero direct PyQt6 imports and per-instance
      descriptor signals for leak-free headless testing.
    - Non-container items ('text') can never receive child items; intra-folder
      downward drops compensate for source removal index shift to avoid off-by-one
      placement; Trash moves record `trash_previous_parents` before reparenting.
"""

import time
from typing import Any, Dict, List, Optional, Set, Tuple

from ..ui.qt_compat import (
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    QtWidgets,
    QtCore,
    QtGui,
    Signal,
    pyqtSignal,
)

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None and QtGui is not None:
    QTreeWidget = QtWidgets.QTreeWidget
    QTreeWidgetItem = QtWidgets.QTreeWidgetItem
    QMenu = QtWidgets.QMenu
    QInputDialog = QtWidgets.QInputDialog
    QMessageBox = QtWidgets.QMessageBox
    QAbstractItemView = QtWidgets.QAbstractItemView
    Qt = QtCore.Qt
    QIcon = QtGui.QIcon
    QAction = QtGui.QAction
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
        # Allocate per-instance signal objects in headless mode so widgets never share callback lists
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

    class QTreeWidgetItem:
        def __init__(self):
            self._data = {}
            self._text = {}
            self._children = []
            self._parent = None
            self._hidden = False
            self._expanded = True
            self._selected = False

        def setData(self, col, role, val):
            self._data[(col, role)] = val

        def data(self, col, role):
            return self._data.get((col, role))

        def setText(self, col, text):
            self._text[col] = text

        def text(self, col):
            return self._text.get(col, "")

        def addChild(self, child):
            child._parent = self
            self._children.append(child)

        def childCount(self) -> int:
            return len(self._children)

        def child(self, index: int):
            return self._children[index]

        def parent(self):
            return self._parent

        def setHidden(self, hidden: bool):
            self._hidden = bool(hidden)

        def isHidden(self) -> bool:
            return self._hidden

        def setExpanded(self, expanded: bool):
            self._expanded = bool(expanded)

        def isExpanded(self) -> bool:
            return self._expanded

        def setSelected(self, selected: bool):
            self._selected = bool(selected)

        def isSelected(self) -> bool:
            return self._selected

    class QTreeWidget:
        def __init__(self, parent=None):
            self._top_items = []
            self._current = None
            self._visible = True
            self.customContextMenuRequested = _DummySignal()
            self.itemClicked = _DummySignal()

        def setHeaderLabels(self, *a):
            pass

        def setHeaderHidden(self, *a):
            pass

        def setIndentation(self, *a):
            pass

        def setAnimated(self, *a):
            pass

        def setContextMenuPolicy(self, *a):
            pass

        def setDragDropMode(self, *a):
            pass

        def setDefaultDropAction(self, *a):
            pass

        def setSelectionMode(self, *a):
            pass

        def clear(self):
            self._top_items.clear()
            self._current = None

        def addTopLevelItem(self, node):
            self._top_items.append(node)

        def topLevelItemCount(self) -> int:
            return len(self._top_items)

        def topLevelItem(self, index: int):
            return self._top_items[index]

        def expandAll(self):
            pass

        def currentItem(self):
            return self._current

        def setCurrentItem(self, item):
            self._current = item
            if item is not None:
                item.setSelected(True)

        def selectedItems(self):
            selected = []

            def _walk(node):
                if node.isSelected():
                    selected.append(node)
                for i in range(node.childCount()):
                    _walk(node.child(i))

            for top in self._top_items:
                _walk(top)
            if not selected and self._current is not None:
                return [self._current]
            return selected

        def itemAt(self, pos):
            return None

        def dropEvent(self, event):
            pass

        def setVisible(self, vis: bool):
            self._visible = bool(vis)

        def isVisible(self) -> bool:
            return self._visible

        def setStyleSheet(self, ss: str = ""):
            self._stylesheet = str(ss)

        def styleSheet(self) -> str:
            return getattr(self, "_stylesheet", "")

        def viewport(self):
            class _VP:
                def mapToGlobal(self, pos):
                    return pos

            return _VP()

    class QAbstractItemView:
        class DragDropMode:
            InternalMove = 1

        class SelectionMode:
            ExtendedSelection = 3

    class Qt:
        class ContextMenuPolicy:
            CustomContextMenu = 1

        class DropAction:
            MoveAction = 1

        class ItemDataRole:
            UserRole = 256

    class QMenu:
        def __init__(self, title="", parent=None):
            self._title = title
            self._actions = []
            self._submenus = []

        def addAction(self, text):
            token = (self._title, text)
            self._actions.append(token)
            return token

        def addMenu(self, title):
            sub = QMenu(title, parent=self)
            self._submenus.append(sub)
            return sub

        def addSeparator(self):
            pass

        def exec(self, *a):
            return None

    class QInputDialog:
        @staticmethod
        def getText(*a, **k):
            return ("", False)

        @staticmethod
        def getInt(*a, **k):
            return (0, False)

    class QMessageBox:
        class StandardButton:
            Yes = 1
            No = 2

        @staticmethod
        def question(*a, **k):
            return 1

    class QIcon:
        pass

    class QAction:
        pass

from ..core.project import MultiWriterProject, BinderItem
from ..core.chronology import hydrate_project_metadata, persist_project_metadata
from ..ui.theme import get_theme_tokens, normalize_theme_mode


class BinderTreeWidget(QTreeWidget):
    item_selected = pyqtSignal(str)      # item_id
    folder_selected = pyqtSignal(str)    # folder_id
    project_changed = pyqtSignal()       # structural mutation (add/rename/delete/reorder/bulk)
    collection_changed = pyqtSignal(str) # active collection rule or name

    CONTAINER_TYPES = frozenset({"folder", "trash"})
    STATUS_OPTIONS = ("To Do", "In Progress", "First Draft", "Revised", "Final")
    LABEL_OPTIONS = ("None", "Idea", "Chapter", "Scene", "Important", "Research")
    BUILTIN_COLLECTIONS = (
        ("All Documents", "all"),
        ("To Do", "status:To Do"),
        ("In Progress", "status:In Progress"),
        ("First Draft", "status:First Draft"),
        ("Revised", "status:Revised"),
        ("Final", "status:Final"),
        ("Unused Scenes", "unused"),
        ("Recently Modified", "modified_recent"),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project: Optional[MultiWriterProject] = None
        self._active_filter: str = ""
        self._active_collection: str = "all"
        self.setHeaderLabels(["Project Binder"])
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._open_context_menu)
        self.itemClicked.connect(self._on_item_clicked)

        # Allow multi-selection (for Merge & Bulk Set) and internal drag & drop
        if hasattr(self, "setSelectionMode") and hasattr(QAbstractItemView, "SelectionMode"):
            self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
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

        new_parent_id = target_data.parent_id
        if new_parent_id and new_parent_id in project.items:
            siblings = project.items[new_parent_id].children
        else:
            new_parent_id = None
            siblings = project.root_item_ids

        if target_id not in siblings:
            return (new_parent_id, None)

        raw_target_idx = siblings.index(target_id)
        if source_data.parent_id == new_parent_id and source_id in siblings:
            old_idx = siblings.index(source_id)
            # Moving downward within the same parent removes source first (shifting target left by 1),
            # so returning raw_target_idx places source immediately after target without an off-by-one skip
            if old_idx < raw_target_idx:
                return (new_parent_id, raw_target_idx)

        return (new_parent_id, raw_target_idx + 1)

    def dropEvent(self, event):
        source_item = self.currentItem()
        if not source_item or not self.project:
            super().dropEvent(event)
            return

        source_id = source_item.data(0, Qt.ItemDataRole.UserRole)
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        target_item = self.itemAt(pos)
        target_id = target_item.data(0, Qt.ItemDataRole.UserRole) if target_item else None

        drop_res = self.compute_drop_target(self.project, source_id, target_id)
        if drop_res is None:
            event.ignore()
            return

        new_parent_id, target_index = drop_res
        try:
            trash_id = self.project.get_trash_folder_id()
            # Record original parent BEFORE moving into Trash so restore_from_trash can return it cleanly
            if trash_id and new_parent_id == trash_id:
                self._record_trash_origin(source_id)
            self.project.move_item(source_id, new_parent_id, index=target_index)
            self.project.save()
            persist_project_metadata(self.project)
            self.load_project(self.project)
            self.project_changed.emit()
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
        self.project_changed.emit()
        return True

    def load_project(self, project: MultiWriterProject):
        # Reset filter/collection state only when switching projects; keep active views across same-project reloads
        if project is not self.project:
            self._active_filter = ""
            self._active_collection = "all"
        self.project = project
        hydrate_project_metadata(project)
        self.clear()

        for root_id in project.root_item_ids:
            self._add_tree_node(None, root_id)

        self.expandAll()
        if self._active_collection and self._active_collection != "all":
            self.filter_by_collection(self._active_collection)
        if self._active_filter:
            self.filter_items(self._active_filter)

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

    def filter_items(self, query: str) -> int:
        """
        Case-insensitive filter showing matching items and their ancestor folders.
        Empty query restores all items to visible. Returns total visible item count.
        """
        cleaned = (query or "").strip().lower()
        self._active_filter = query or ""

        def _filter_node(node: QTreeWidgetItem) -> Tuple[bool, int]:
            # Post-order traversal evaluates children first so ancestor folders stay visible and expanded
            any_child_visible = False
            child_visible_count = 0
            for idx in range(node.childCount()):
                ch_vis, ch_cnt = _filter_node(node.child(idx))
                if ch_vis:
                    any_child_visible = True
                child_visible_count += ch_cnt

            if not cleaned:
                node.setHidden(False)
                if node.childCount() > 0:
                    node.setExpanded(True)
                return True, 1 + child_visible_count

            item_id = node.data(0, Qt.ItemDataRole.UserRole)
            if self.project and item_id in self.project.items:
                title_lower = self.project.items[item_id].title.lower()
            else:
                title_lower = node.text(0).lower()

            self_match = cleaned in title_lower
            visible = self_match or any_child_visible
            node.setHidden(not visible)
            if any_child_visible:
                node.setExpanded(True)
            return visible, (1 if visible else 0) + child_visible_count

        total_visible = 0
        for i in range(self.topLevelItemCount()):
            _, count = _filter_node(self.topLevelItem(i))
            total_visible += count
        return total_visible

    # ------------------------------------------------------------------
    # Smart & Static Collections (Scrivener Pro)
    # ------------------------------------------------------------------

    def _get_custom_collections(self) -> Dict[str, Dict[str, Any]]:
        if not self.project:
            return {}
        if not isinstance(getattr(self.project, "custom_collections", None), dict):
            hydrate_project_metadata(self.project)
        if not isinstance(getattr(self.project, "custom_collections", None), dict):
            self.project.custom_collections = {}
        return self.project.custom_collections

    def create_static_collection(self, name: str, item_ids: Optional[List[str]] = None) -> Dict[str, Any]:
        """Creates or updates a saved Static Collection of explicit binder item IDs."""
        if not self.project:
            raise ValueError("No project loaded.")
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Collection name cannot be empty.")
        valid_ids = [iid for iid in dict.fromkeys(item_ids or []) if iid in self.project.items]
        col = {"name": clean_name, "type": "static", "item_ids": valid_ids}
        collections = self._get_custom_collections()
        collections[clean_name] = col
        persist_project_metadata(self.project)
        self.project_changed.emit()
        return dict(col)

    def create_smart_collection(self, name: str, rule: str) -> Dict[str, Any]:
        """Creates or updates a saved Smart Collection rule (e.g. 'status:First Draft')."""
        if not self.project:
            raise ValueError("No project loaded.")
        clean_name = (name or "").strip()
        clean_rule = (rule or "").strip()
        if not clean_name or not clean_rule:
            raise ValueError("Smart collection requires both a name and a rule.")
        col = {"name": clean_name, "type": "smart", "rule": clean_rule}
        collections = self._get_custom_collections()
        collections[clean_name] = col
        persist_project_metadata(self.project)
        self.project_changed.emit()
        return dict(col)

    def add_to_collection(self, name: str, item_id: str) -> bool:
        """Adds an item ID to an existing static collection."""
        if not self.project or item_id not in self.project.items:
            return False
        collections = self._get_custom_collections()
        col = collections.get(name)
        if not col or col.get("type") != "static":
            return False
        ids = col.setdefault("item_ids", [])
        if item_id not in ids:
            ids.append(item_id)
            persist_project_metadata(self.project)
            self.project_changed.emit()
        return True

    def remove_from_collection(self, name: str, item_id: str) -> bool:
        """Removes an item ID from an existing static collection."""
        if not self.project:
            return False
        collections = self._get_custom_collections()
        col = collections.get(name)
        if not col or col.get("type") != "static":
            return False
        ids = col.get("item_ids", [])
        if item_id in ids:
            ids.remove(item_id)
            persist_project_metadata(self.project)
            self.project_changed.emit()
            return True
        return False

    def delete_collection(self, name: str) -> bool:
        if not self.project:
            return False
        collections = self._get_custom_collections()
        if name in collections:
            del collections[name]
            persist_project_metadata(self.project)
            self.project_changed.emit()
            return True
        return False

    def list_collections(self) -> Dict[str, Dict[str, Any]]:
        """Returns combined built-in smart collections and saved custom collections."""
        out: Dict[str, Dict[str, Any]] = {}
        for title, rule in self.BUILTIN_COLLECTIONS:
            out[title] = {"name": title, "type": "smart", "rule": rule, "builtin": True}
        for cname, cdata in self._get_custom_collections().items():
            entry = dict(cdata)
            entry["builtin"] = False
            out[cname] = entry
        return out

    def _evaluate_collection_matches(
        self,
        rule: str,
        recent_hours: float = 24.0,
        _seen_rules: Optional[Set[str]] = None,
    ) -> Set[str]:
        if not self.project:
            return set()
        raw = (rule or "all").strip()
        low = raw.lower()
        seen = set(_seen_rules or set())

        if not raw or low == "all":
            return set(self.project.items.keys())

        collections = self._get_custom_collections()
        # Support explicit 'collection:<name>' or bare saved collection name
        col_name = None
        if low.startswith("collection:"):
            col_name = raw.split(":", 1)[1].strip()
        elif raw in collections:
            col_name = raw

        if col_name is not None:
            col = collections.get(col_name)
            if not col:
                return set()
            if col.get("type") == "static":
                return {
                    iid for iid in col.get("item_ids", [])
                    if iid in self.project.items and not self.project.is_in_trash(iid)
                }
            sub_rule = str(col.get("rule", "all")).strip()
            # Cycle guard prevents infinite recursion if two saved smart collections reference each other
            if sub_rule in seen:
                return set()
            seen.add(sub_rule)
            return self._evaluate_collection_matches(sub_rule, recent_hours=recent_hours, _seen_rules=seen)

        matched: Set[str] = set()
        cutoff = time.time() - max(0.0, float(recent_hours)) * 3600.0

        for iid, item in self.project.items.items():
            if item.type == "trash" or self.project.is_in_trash(iid):
                continue
            if low.startswith("status:"):
                target_status = raw.split(":", 1)[1].strip().lower()
                if item.type != "folder" and (item.status or "").strip().lower() == target_status:
                    matched.add(iid)
            elif low.startswith("label:"):
                target_label = raw.split(":", 1)[1].strip().lower()
                if item.type != "folder" and (item.label or "").strip().lower() == target_label:
                    matched.add(iid)
            elif low.startswith("pov:"):
                target_pov = raw.split(":", 1)[1].strip().lower()
                if (item.pov_character or "").strip().lower() == target_pov:
                    matched.add(iid)
            elif low == "unused":
                if bool(getattr(item, "is_unused", False)):
                    matched.add(iid)
            elif low == "modified_recent":
                if item.type != "folder" and float(getattr(item, "updated_at", 0.0) or 0.0) >= cutoff:
                    matched.add(iid)

        return matched

    def filter_by_collection(self, rule: str, recent_hours: float = 24.0) -> List[str]:
        """
        Filters the Binder tree by a Smart or Static Collection rule:
        'all', 'status:<Status>', 'label:<Label>', 'unused', 'modified_recent',
        'pov:<Name>', 'collection:<CustomName>', or a saved custom collection name.
        Returns the ordered list of matching item IDs.
        """
        self._active_collection = (rule or "all").strip() or "all"
        if not self.project:
            return []

        is_all = self._active_collection.lower() == "all"
        matched_set = self._evaluate_collection_matches(self._active_collection, recent_hours=recent_hours)
        matched_ordered: List[str] = []

        def _apply_node(node: QTreeWidgetItem) -> bool:
            item_id = node.data(0, Qt.ItemDataRole.UserRole)
            self_match = True if is_all else (item_id in matched_set)
            if self_match and item_id in self.project.items:
                matched_ordered.append(item_id)

            any_child_visible = False
            for idx in range(node.childCount()):
                if _apply_node(node.child(idx)):
                    any_child_visible = True

            visible = is_all or self_match or any_child_visible
            node.setHidden(not visible)
            if any_child_visible or is_all:
                node.setExpanded(True)
            return visible

        for i in range(self.topLevelItemCount()):
            _apply_node(self.topLevelItem(i))

        self.collection_changed.emit(self._active_collection)
        return matched_ordered

    # ------------------------------------------------------------------
    # Split, Merge, Bulk Metadata, and Trash Restore / Empty
    # ------------------------------------------------------------------

    def get_selected_item_ids(self) -> List[str]:
        ids: List[str] = []
        if hasattr(self, "selectedItems"):
            for node in self.selectedItems():
                iid = node.data(0, Qt.ItemDataRole.UserRole)
                if iid and iid not in ids:
                    ids.append(iid)
        if not ids:
            curr = self.currentItem()
            if curr is not None:
                iid = curr.data(0, Qt.ItemDataRole.UserRole)
                if iid:
                    ids.append(iid)
        return ids

    def split_selected_item(
        self,
        split_index: Optional[int] = None,
        marker: Optional[str] = None,
        new_title: Optional[str] = None,
        item_id: Optional[str] = None,
    ) -> Optional[Tuple[BinderItem, BinderItem]]:
        """
        Splits the selected (or explicit `item_id`) text document at `split_index`
        or at a text `marker` (e.g. '<!-- SPLIT -->') into two consecutive siblings.
        """
        if not self.project:
            return None
        target_id = item_id
        if not target_id:
            curr = self.currentItem()
            target_id = curr.data(0, Qt.ItemDataRole.UserRole) if curr else None
        if not target_id or target_id not in self.project.items:
            return None

        orig = self.project.items[target_id]
        if orig.type in self.CONTAINER_TYPES:
            return None

        full_text = self.project.get_text(target_id)
        if split_index is None and marker:
            pos = full_text.find(marker)
            if pos < 0:
                return None
            # Strip delimiter before delegating to project.split_item so neither half retains the raw marker
            part1 = full_text[:pos].rstrip()
            part2 = full_text[pos + len(marker):].lstrip()
            self.project.save_text(target_id, part1 + part2)
            split_index = len(part1)
        elif split_index is None:
            split_index = len(full_text) // 2

        clamped_idx = max(0, min(len(self.project.get_text(target_id)), int(split_index)))
        second_title = (new_title or "").strip() or f"{orig.title} (Part 2)"
        part_one, part_two = self.project.split_item(target_id, clamped_idx, new_title=second_title)
        self.project.save()
        self.load_project(self.project)
        self.select_item_by_id(part_two.id)
        self.project_changed.emit()
        self.item_selected.emit(part_two.id)
        return (part_one, part_two)

    def merge_selected_items(
        self,
        item_ids: Optional[List[str]] = None,
        merged_title: Optional[str] = None,
        divider: str = "\n\n***\n\n",
    ) -> Optional[BinderItem]:
        """
        Merges two or more selected (or explicitly specified) non-container documents
        into the first item and removes the merged-in items.
        """
        if not self.project:
            return None
        candidate_ids = list(item_ids) if item_ids is not None else self.get_selected_item_ids()
        # Preserve selection order while deduplicating and excluding folders/trash from text merges
        valid_ids = [
            iid for iid in dict.fromkeys(candidate_ids)
            if iid in self.project.items and self.project.items[iid].type not in self.CONTAINER_TYPES
        ]
        if len(valid_ids) < 2:
            return None

        merged_item = self.project.merge_items(valid_ids, merged_title=merged_title, divider=divider)
        self.project.save()
        persist_project_metadata(self.project)
        self.load_project(self.project)
        self.select_item_by_id(merged_item.id)
        self.project_changed.emit()
        self.item_selected.emit(merged_item.id)
        return merged_item

    def bulk_update_metadata(
        self,
        item_ids: List[str],
        status: Optional[str] = None,
        label: Optional[str] = None,
        is_unused: Optional[bool] = None,
    ) -> int:
        """
        Applies status, label, and/or unused flag updates across multiple binder items atomically.
        Returns the number of modified items.
        """
        if not self.project or not item_ids:
            return 0
        updated = 0
        now = time.time()
        for iid in dict.fromkeys(item_ids):
            if iid not in self.project.items:
                continue
            item = self.project.items[iid]
            if item.type == "trash":
                continue
            changed = False
            if status is not None:
                item.status = str(status)
                changed = True
            if label is not None:
                item.label = str(label)
                changed = True
            if is_unused is not None:
                item.is_unused = bool(is_unused)
                changed = True
            if changed:
                item.updated_at = now
                updated += 1

        if updated > 0:
            self.project.mark_dirty()
            self.project.save()
            self.load_project(self.project)
            self.project_changed.emit()
        return updated

    def _record_trash_origin(self, item_id: str) -> None:
        if not self.project or item_id not in self.project.items:
            return
        if not isinstance(getattr(self.project, "trash_previous_parents", None), dict):
            self.project.trash_previous_parents = {}
        item = self.project.items[item_id]
        trash_id = self.project.get_trash_folder_id()
        if item.parent_id != trash_id and not self.project.is_in_trash(item_id):
            self.project.trash_previous_parents[item_id] = item.parent_id

    def restore_from_trash(
        self,
        item_id: str,
        target_parent_id: Optional[str] = None,
    ) -> bool:
        """
        Restores a trashed binder item back to its original parent folder (or `target_parent_id`,
        Manuscript/Draft folder, or project root if the original parent no longer exists).
        """
        if not self.project or item_id not in self.project.items:
            return False
        item = self.project.items[item_id]
        if item.type == "trash" or not self.project.is_in_trash(item_id):
            return False

        hydrate_project_metadata(self.project)
        origins = getattr(self.project, "trash_previous_parents", {})
        dest_parent: Optional[str] = None
        resolved_dest = False

        # Priority order: explicit target -> remembered non-trashed origin -> Manuscript/Draft root -> project root
        if target_parent_id and target_parent_id in self.project.items and not self.project.is_in_trash(target_parent_id):
            dest_parent = target_parent_id
            resolved_dest = True
        elif item_id in origins:
            saved_parent = origins.get(item_id)
            if saved_parent is None:
                dest_parent = None
                resolved_dest = True
            elif saved_parent in self.project.items and not self.project.is_in_trash(saved_parent):
                dest_parent = saved_parent
                resolved_dest = True

        if not resolved_dest:
            # Fallback to Manuscript / Draft root folder when saved origin is missing or itself in Trash
            for rid in self.project.root_item_ids:
                cand = self.project.items.get(rid)
                if (
                    cand
                    and cand.type == "folder"
                    and not self.project.is_in_trash(rid)
                    and cand.title.strip().lower() in ("manuscript", "draft", "paper draft")
                ):
                    dest_parent = cand.id
                    break

        self.project.move_item(item_id, dest_parent)
        if isinstance(origins, dict):
            origins.pop(item_id, None)
        self.project.save()
        persist_project_metadata(self.project)
        self.load_project(self.project)
        self.select_item_by_id(item_id)
        self.project_changed.emit()
        return True

    def empty_trash(self) -> int:
        """Permanently deletes all items inside the Trash folder. Returns deleted item count."""
        if not self.project:
            return 0
        trash_id = self.project.get_trash_folder_id()
        if not trash_id or trash_id not in self.project.items:
            return 0

        # Snapshot children before iterating because delete_item mutates the Trash folder's children list
        trash_children = list(self.project.items[trash_id].children)
        if not trash_children:
            return 0

        descendants_count = 0
        origins = getattr(self.project, "trash_previous_parents", {})
        for cid in trash_children:
            if cid in self.project.items:
                desc_ids = [cid] + self.project.get_all_descendant_ids(cid)
                descendants_count += len(desc_ids)
                for did in desc_ids:
                    if isinstance(origins, dict):
                        origins.pop(did, None)
                self.project.delete_item(cid, permanent=True)

        self.project.save()
        persist_project_metadata(self.project)
        self.load_project(self.project)
        self.project_changed.emit()
        return descendants_count

    def select_item_by_id(self, item_id: str) -> bool:
        """Select the tree node matching item_id if present."""
        def _find(node: QTreeWidgetItem) -> Optional[QTreeWidgetItem]:
            if node.data(0, Qt.ItemDataRole.UserRole) == item_id:
                return node
            for idx in range(node.childCount()):
                found = _find(node.child(idx))
                if found is not None:
                    return found
            return None

        for i in range(self.topLevelItemCount()):
            match = _find(self.topLevelItem(i))
            if match is not None:
                self.setCurrentItem(match)
                return True
        return False

    # ------------------------------------------------------------------
    # Public Action Helpers (usable from Binder Header Toolbar & Context Menu)
    # ------------------------------------------------------------------

    def prompt_add_document(self, target_item: Optional[QTreeWidgetItem] = None) -> Optional[BinderItem]:
        """Prompt for a title and add a new text document using safe parent resolution."""
        if not self.project:
            return None
        # Guard against QPushButton.clicked(bool) / QAction.triggered(bool) passing a checked flag as target_item
        if isinstance(target_item, bool):
            target_item = None
        curr = target_item if target_item is not None else self.currentItem()
        selected_id = curr.data(0, Qt.ItemDataRole.UserRole) if curr else None
        parent_id = self.resolve_parent_for_new_child(self.project, selected_id)

        title, ok = QInputDialog.getText(self, "New Document", "Document Title:")
        if ok and title and title.strip():
            item = self.project.add_item(title.strip(), item_type="text", parent_id=parent_id)
            self.project.save()
            self.load_project(self.project)
            self.select_item_by_id(item.id)
            self.project_changed.emit()
            self.item_selected.emit(item.id)
            return item
        return None

    def prompt_add_folder(self, target_item: Optional[QTreeWidgetItem] = None) -> Optional[BinderItem]:
        """Prompt for a title and add a new folder using safe parent resolution."""
        if not self.project:
            return None
        if isinstance(target_item, bool):
            target_item = None
        curr = target_item if target_item is not None else self.currentItem()
        selected_id = curr.data(0, Qt.ItemDataRole.UserRole) if curr else None
        parent_id = self.resolve_parent_for_new_child(self.project, selected_id)

        title, ok = QInputDialog.getText(self, "New Folder", "Folder Title:")
        if ok and title and title.strip():
            folder = self.project.add_item(title.strip(), item_type="folder", parent_id=parent_id)
            self.project.save()
            self.load_project(self.project)
            self.select_item_by_id(folder.id)
            self.project_changed.emit()
            return folder
        return None

    def prompt_rename_selected(self, target_item: Optional[QTreeWidgetItem] = None) -> bool:
        """Prompt to rename the currently selected binder item."""
        if not self.project:
            return False
        if isinstance(target_item, bool):
            target_item = None
        curr = target_item if target_item is not None else self.currentItem()
        if not curr:
            return False
        item_id = curr.data(0, Qt.ItemDataRole.UserRole)
        if not item_id or item_id not in self.project.items:
            return False
        old_title = self.project.items[item_id].title
        title, ok = QInputDialog.getText(self, "Rename Item", "New Title:", text=old_title)
        if ok and title and title.strip():
            return self.rename_item(item_id, title.strip())
        return False

    def prompt_delete_selected(self, target_item: Optional[QTreeWidgetItem] = None) -> bool:
        """Move the currently selected binder item to Trash (or permanently delete with confirmation)."""
        if not self.project:
            return False
        if isinstance(target_item, bool):
            target_item = None
        curr = target_item if target_item is not None else self.currentItem()
        if not curr:
            return False
        item_id = curr.data(0, Qt.ItemDataRole.UserRole)
        if not item_id or item_id not in self.project.items:
            return False
        item = self.project.items[item_id]
        if item.type == "trash":
            return False

        trash_id = self.project.get_trash_folder_id()
        will_permanently_delete = (trash_id is None) or bool(
            hasattr(self.project, "is_in_trash") and self.project.is_in_trash(item_id)
        )
        if will_permanently_delete:
            reason = (
                "This project does not have a Trash folder."
                if trash_id is None
                else "This item is already inside the Trash."
            )
            confirm = QMessageBox.question(
                self,
                "Confirm Permanent Deletion",
                f"{reason}\n\nPermanently delete '{item.title}' (and any child items)? This cannot be undone.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if confirm != QMessageBox.StandardButton.Yes:
                return False

        self._record_trash_origin(item_id)
        self.project.delete_item(item_id)
        self.project.save()
        persist_project_metadata(self.project)
        self.load_project(self.project)
        self.project_changed.emit()
        return True

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        """Apply cohesive Light, Dark, or Book Sepia palette tokens to the Binder tree."""
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        self.setStyleSheet(
            f"QTreeWidget {{ background-color: {t['surface']}; color: {t['text']}; "
            f"border: none; outline: none; }}"
            f"QTreeWidget::item {{ padding: 5px 8px; border-radius: 5px; color: {t['text']}; }}"
            f"QTreeWidget::item:hover {{ background-color: {t['hover_bg']}; }}"
            f"QTreeWidget::item:selected {{ background-color: {t['selection_bg']}; color: {t['selection_text']}; }}"
        )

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
        curr_id = curr.data(0, Qt.ItemDataRole.UserRole) if curr else None
        selected_ids = self.get_selected_item_ids()
        if curr_id and curr_id not in selected_ids:
            selected_ids = [curr_id] + selected_ids

        menu = QMenu()
        act_add_doc = menu.addAction("📄 New Document")
        act_add_folder = menu.addAction("📁 New Folder")
        menu.addSeparator()

        act_split = None
        act_merge = None
        if self.project and curr_id in self.project.items and self.project.items[curr_id].type not in self.CONTAINER_TYPES:
            act_split = menu.addAction("✂️ Split Document")
        if len(selected_ids) >= 2:
            act_merge = menu.addAction("🔗 Merge Selected Documents")

        # Bulk Set Status / Label submenus
        status_actions: Dict[Any, str] = {}
        label_actions: Dict[Any, str] = {}
        if selected_ids:
            sub_status = menu.addMenu("🏷️ Set Status")
            for st in self.STATUS_OPTIONS:
                status_actions[sub_status.addAction(st)] = st
            sub_label = menu.addMenu("🔖 Set Label")
            for lb in self.LABEL_OPTIONS:
                label_actions[sub_label.addAction(lb)] = lb

        # Collections filter submenu
        collection_actions: Dict[Any, str] = {}
        sub_cols = menu.addMenu("📚 Collections")
        for title, rule in self.BUILTIN_COLLECTIONS:
            collection_actions[sub_cols.addAction(title)] = rule
        for cname in self._get_custom_collections().keys():
            collection_actions[sub_cols.addAction(f"★ {cname}")] = cname

        menu.addSeparator()
        act_rename = menu.addAction("✏️ Rename")

        act_restore = None
        act_empty_trash = None
        act_delete = None
        is_trash_folder = bool(self.project and curr_id in self.project.items and self.project.items[curr_id].type == "trash")
        is_trashed_item = bool(self.project and curr_id and self.project.is_in_trash(curr_id) and not is_trash_folder)

        if is_trashed_item:
            act_restore = menu.addAction("♻️ Restore from Trash")
        if is_trash_folder or is_trashed_item:
            act_empty_trash = menu.addAction("🔥 Empty Trash")
        if not is_trash_folder:
            act_delete = menu.addAction("🗑️ Move to Trash")

        action = menu.exec(self.viewport().mapToGlobal(position))
        if not self.project or action is None:
            return

        if action == act_add_doc:
            self.prompt_add_document(target_item=curr)
        elif action == act_add_folder:
            self.prompt_add_folder(target_item=curr)
        elif act_split is not None and action == act_split and curr_id:
            self.split_selected_item(item_id=curr_id)
        elif act_merge is not None and action == act_merge:
            self.merge_selected_items(selected_ids)
        elif action in status_actions:
            self.bulk_update_metadata(selected_ids, status=status_actions[action])
        elif action in label_actions:
            self.bulk_update_metadata(selected_ids, label=label_actions[action])
        elif action in collection_actions:
            self.filter_by_collection(collection_actions[action])
        elif action == act_rename and curr:
            self.prompt_rename_selected(target_item=curr)
        elif act_restore is not None and action == act_restore and curr_id:
            self.restore_from_trash(curr_id)
        elif act_empty_trash is not None and action == act_empty_trash:
            self.empty_trash()
        elif act_delete is not None and action == act_delete and curr:
            self.prompt_delete_selected(target_item=curr)
