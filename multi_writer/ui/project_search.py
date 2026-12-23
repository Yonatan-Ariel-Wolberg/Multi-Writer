"""
Multi-Writer — Atlas Explorer & QuillBinder: Project-Wide Search & Replace
==============================================================================
Module:       multi_writer.ui.project_search
Layer:        Desktop UI — Project-Wide Search & Atomic Replace
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`re`); `multi_writer.core.project`,
              `multi_writer.ui.theme`; optional LGPLv3 `PySide6` via `qt_compat`

Purpose:
    Provides the pure-Python project search/replace engine (`search_project`,
    `replace_in_project`) and modal dialog (`ProjectSearchDialog`) scanning
    all non-trash QuillBinder chapters, synopses, and notes in DFS order.

Security & Rootless Invariants:
    - Strictly excludes Trash and Trash descendants (`is_descendant`) and
      persists replacements atomically via `project.save_text()` / `save()`.

Key Exports:
    - `search_project`, `replace_in_project`, `ProjectSearchDialog`
"""

import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..core.project import MultiWriterProject, BinderItem
from .theme import get_theme_tokens

from .qt_compat import (
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    QtWidgets,
    QtCore,
    Signal,
    pyqtSignal,
)

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None:
    QDialog = QtWidgets.QDialog
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QLineEdit = QtWidgets.QLineEdit
    QCheckBox = QtWidgets.QCheckBox
    QPushButton = QtWidgets.QPushButton
    QLabel = QtWidgets.QLabel
    QListWidget = QtWidgets.QListWidget
    QListWidgetItem = QtWidgets.QListWidgetItem
    QMessageBox = QtWidgets.QMessageBox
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

    def pyqtSignal(*args, **kwargs):
        return _DummySignal()

    class _HeadlessWidget:
        def __init__(self, *a, **k):
            self._visible = True
            self._stylesheet = ""
            self._props: Dict[str, Any] = {}
            self._tooltip = ""
            self._title = ""

        def setWindowTitle(self, t: str):
            self._title = str(t)

        def resize(self, *a):
            pass

        def setProperty(self, name: str, val: Any):
            self._props[name] = val

        def setStyleSheet(self, ss: str):
            self._stylesheet = str(ss)

        def setToolTip(self, tip: str):
            self._tooltip = str(tip)

        def setContentsMargins(self, *a):
            pass

        def setSpacing(self, *a):
            pass

        def addWidget(self, *a, **k):
            pass

        def addLayout(self, *a, **k):
            pass

        def addStretch(self, *a):
            pass

        def close(self):
            self._visible = False

        def exec(self):
            return 0

    class QDialog(_HeadlessWidget):
        pass

    class QVBoxLayout(_HeadlessWidget):
        pass

    class QHBoxLayout(_HeadlessWidget):
        pass

    class QLineEdit(_HeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._text = ""
            self._placeholder = ""
            self.returnPressed = _DummySignal()
            self.textChanged = _DummySignal()

        def setText(self, text: str):
            self._text = str(text)
            self.textChanged.emit(self._text)

        def text(self) -> str:
            return self._text

        def setPlaceholderText(self, text: str):
            self._placeholder = str(text)

        def setClearButtonEnabled(self, *a):
            pass

        def setFocus(self):
            pass

    class QCheckBox(_HeadlessWidget):
        def __init__(self, text: str = "", *a, **k):
            super().__init__(*a, **k)
            self._text = str(text)
            self._checked = False
            self.toggled = _DummySignal()

        def setChecked(self, val: bool):
            self._checked = bool(val)
            self.toggled.emit(self._checked)

        def isChecked(self) -> bool:
            return self._checked

    class QPushButton(_HeadlessWidget):
        def __init__(self, text: str = "", *a, **k):
            super().__init__(*a, **k)
            self._text = str(text)
            self.clicked = _DummySignal()

        def click(self):
            self.clicked.emit(False)

    class QLabel(_HeadlessWidget):
        def __init__(self, text: str = "", *a, **k):
            super().__init__(*a, **k)
            self._text = str(text)

        def setText(self, text: str):
            self._text = str(text)

        def text(self) -> str:
            return self._text

    class QListWidgetItem:
        def __init__(self, text: str = ""):
            self._text = str(text)
            self._data: Dict[Any, Any] = {}

        def text(self) -> str:
            return self._text

        def setData(self, role: Any, val: Any):
            self._data[role] = val

        def data(self, role: Any) -> Any:
            return self._data.get(role)

    class QListWidget(_HeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._items: List[QListWidgetItem] = []
            self._current_row: int = -1
            self.itemDoubleClicked = _DummySignal()

        def clear(self):
            self._items.clear()
            self._current_row = -1

        def addItem(self, item: Any):
            if isinstance(item, str):
                item = QListWidgetItem(item)
            self._items.append(item)

        def count(self) -> int:
            return len(self._items)

        def item(self, row: int) -> Optional[QListWidgetItem]:
            if 0 <= row < len(self._items):
                return self._items[row]
            return None

        def setCurrentRow(self, row: int):
            if 0 <= row < len(self._items):
                self._current_row = row

        def currentItem(self) -> Optional[QListWidgetItem]:
            return self.item(self._current_row)

    class QMessageBox:
        class StandardButton:
            Yes = 1
            No = 2

        @staticmethod
        def question(*a, **k):
            return QMessageBox.StandardButton.Yes

        @staticmethod
        def information(*a, **k):
            pass

    class Qt:
        class ItemDataRole:
            UserRole = 256


# ==============================================================================
# Pure-Python Project Search & Replace Engine
# ==============================================================================


def _iter_non_trash_items(project: MultiWriterProject) -> List[BinderItem]:
    """Return all non-trash BinderItems in deterministic Binder DFS order."""
    if not project or not getattr(project, "items", None):
        return []

    trash_id = project.get_trash_folder_id() if hasattr(project, "get_trash_folder_id") else None
    ordered: List[BinderItem] = []
    visited = set()

    def _walk(item_id: str) -> None:
        if item_id in visited or item_id not in project.items:
            return
        item = project.items[item_id]
        if item.type == "trash" or (trash_id and item_id == trash_id):
            visited.add(item_id)
            return
        if trash_id and hasattr(project, "is_descendant") and project.is_descendant(trash_id, item_id):
            visited.add(item_id)
            return
        visited.add(item_id)
        ordered.append(item)
        for child_id in getattr(item, "children", []):
            _walk(child_id)

    for root_id in getattr(project, "root_item_ids", []):
        _walk(root_id)
    # Catch any orphaned non-trash items not reachable from root_item_ids
    for item_id in list(project.items.keys()):
        if item_id not in visited:
            _walk(item_id)

    return ordered


def _make_preview(line: str, pattern: re.Pattern, max_len: int = 120) -> str:
    """Create a concise single-line snippet centered around the first match."""
    stripped = line.strip()
    if len(stripped) <= max_len:
        return stripped
    match = pattern.search(stripped)
    if not match:
        return stripped[: max_len - 1] + "…"
    half = max_len // 2
    start = max(0, match.start() - half)
    end = min(len(stripped), start + max_len)
    snippet = stripped[start:end]
    if start > 0:
        snippet = "…" + snippet
    if end < len(stripped):
        snippet = snippet + "…"
    return snippet


def search_project(
    project: MultiWriterProject,
    query: str,
    *,
    case_sensitive: bool = False,
    include_synopses: bool = True,
    include_notes: bool = True,
) -> List[Dict[str, Any]]:
    """
    Search across all non-trash Binder items' text (docs/<id>.md), synopses, and notes.
    Returns a list of match records: {item_id, title, field, line_no, preview, count}.
    """
    if not project or not query:
        return []

    flags = 0 if case_sensitive else re.IGNORECASE
    pat = re.compile(re.escape(query), flags)
    results: List[Dict[str, Any]] = []

    for item in _iter_non_trash_items(project):
        # 1. Document body text
        if item.type != "folder":
            body = project.get_text(item.id) or ""
            if body:
                for line_no, line in enumerate(body.splitlines(), start=1):
                    hits = pat.findall(line)
                    if hits:
                        results.append(
                            {
                                "item_id": item.id,
                                "title": item.title,
                                "field": "text",
                                "line_no": line_no,
                                "preview": _make_preview(line, pat),
                                "count": len(hits),
                            }
                        )

        # 2. Synopsis
        if include_synopses and item.synopsis:
            for line_no, line in enumerate(item.synopsis.splitlines(), start=1):
                hits = pat.findall(line)
                if hits:
                    results.append(
                        {
                            "item_id": item.id,
                            "title": item.title,
                            "field": "synopsis",
                            "line_no": line_no,
                            "preview": _make_preview(line, pat),
                            "count": len(hits),
                        }
                    )

        # 3. Notes
        if include_notes and item.notes:
            for line_no, line in enumerate(item.notes.splitlines(), start=1):
                hits = pat.findall(line)
                if hits:
                    results.append(
                        {
                            "item_id": item.id,
                            "title": item.title,
                            "field": "notes",
                            "line_no": line_no,
                            "preview": _make_preview(line, pat),
                            "count": len(hits),
                        }
                    )

    return results


def replace_in_project(
    project: MultiWriterProject,
    query: str,
    replacement: str,
    *,
    case_sensitive: bool = False,
    item_ids: Optional[Iterable[str]] = None,
    include_synopses: bool = False,
    include_notes: bool = False,
) -> Dict[str, int]:
    """
    Replace literal occurrences of `query` with `replacement` across non-trash Binder items
    using atomic project.save_text() and project.save().
    Returns a dict mapping {item_id: replacement_count} for modified items.
    """
    if not project or not query:
        return {}

    allowed_ids = set(item_ids) if item_ids is not None else None
    flags = 0 if case_sensitive else re.IGNORECASE
    pat = re.compile(re.escape(query), flags)
    counts: Dict[str, int] = {}
    any_meta_changed = False

    for item in _iter_non_trash_items(project):
        if allowed_ids is not None and item.id not in allowed_ids:
            continue

        item_total = 0

        if item.type != "folder":
            old_text = project.get_text(item.id) or ""
            if old_text:
                new_text, n_text = pat.subn(lambda _m: replacement, old_text)
                if n_text > 0:
                    project.save_text(item.id, new_text)
                    item_total += n_text

        if include_synopses and item.synopsis:
            new_syn, n_syn = pat.subn(lambda _m: replacement, item.synopsis)
            if n_syn > 0:
                item.synopsis = new_syn
                any_meta_changed = True
                item_total += n_syn

        if include_notes and item.notes:
            new_notes, n_notes = pat.subn(lambda _m: replacement, item.notes)
            if n_notes > 0:
                item.notes = new_notes
                any_meta_changed = True
                item_total += n_notes

        if item_total > 0:
            counts[item.id] = item_total

    if counts:
        if any_meta_changed or hasattr(project, "mark_dirty"):
            project.mark_dirty()
        project.save()

    return counts


# ==============================================================================
# Project-Wide Search & Replace Dialog
# ==============================================================================


class ProjectSearchDialog(QDialog):
    """Modal/modeless dialog for searching and replacing across all project Binder items."""

    jump_to_item = pyqtSignal(str, int)  # (item_id, line_no)
    project_modified = pyqtSignal()

    def __init__(self, project: Optional[MultiWriterProject] = None, parent: Any = None):
        super().__init__(parent)
        self.project: Optional[MultiWriterProject] = project
        self._results: List[Dict[str, Any]] = []
        self._is_dark_theme: bool = True

        self.setWindowTitle("Project-Wide Search & Replace")
        self.resize(740, 500)
        self._init_ui()
        self.apply_theme(dark=True)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Row 1: Search bar & options
        search_row = QHBoxLayout()
        search_row.setSpacing(6)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search across all chapters, synopses, and notes...")
        if hasattr(self.search_input, "setClearButtonEnabled"):
            self.search_input.setClearButtonEnabled(True)
        self.search_input.returnPressed.connect(lambda: self.run_search())
        search_row.addWidget(self.search_input, 1)

        self.chk_case = QCheckBox("Case sensitive")
        search_row.addWidget(self.chk_case)

        self.chk_synopses = QCheckBox("Synopses")
        self.chk_synopses.setChecked(True)
        search_row.addWidget(self.chk_synopses)

        self.chk_notes = QCheckBox("Notes")
        self.chk_notes.setChecked(True)
        search_row.addWidget(self.chk_notes)

        self.btn_search = QPushButton("Search")
        self.btn_search.setProperty("variant", "primary")
        self.btn_search.clicked.connect(lambda: self.run_search())
        search_row.addWidget(self.btn_search)

        layout.addLayout(search_row)

        # Row 2: Replace bar
        replace_row = QHBoxLayout()
        replace_row.setSpacing(6)

        self.replace_input = QLineEdit()
        self.replace_input.setPlaceholderText("Replace with...")
        replace_row.addWidget(self.replace_input, 1)

        self.btn_replace_all = QPushButton("Replace All in Project")
        self.btn_replace_all.setToolTip("Replace all matches across every matching non-trash document")
        self.btn_replace_all.clicked.connect(lambda: self.run_replace_all(confirm=True))
        replace_row.addWidget(self.btn_replace_all)

        layout.addLayout(replace_row)

        # Summary label
        self.lbl_summary = QLabel("Enter a search term and press Search.")
        layout.addWidget(self.lbl_summary)

        # Results list (double-click jumps directly to item & line)
        self.results_list = QListWidget()
        self.results_list.itemDoubleClicked.connect(self._on_result_double_clicked)
        layout.addWidget(self.results_list, 1)

        # Bottom action buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        self.btn_jump = QPushButton("Open Selected")
        self.btn_jump.setProperty("variant", "primary")
        self.btn_jump.clicked.connect(lambda: self.jump_to_selected())
        btn_row.addWidget(self.btn_jump)

        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.close)
        btn_row.addWidget(self.btn_close)

        layout.addLayout(btn_row)

    def set_project(self, project: Optional[MultiWriterProject]) -> None:
        self.project = project
        self._results = []
        self.results_list.clear()

    def run_search(self) -> List[Dict[str, Any]]:
        """Execute project-wide search and populate the results list."""
        self.results_list.clear()
        self._results = []

        query = self.search_input.text()
        if not self.project or not query:
            self.lbl_summary.setText("Enter a search term to search across the project.")
            return []

        self._results = search_project(
            self.project,
            query,
            case_sensitive=self.chk_case.isChecked(),
            include_synopses=self.chk_synopses.isChecked(),
            include_notes=self.chk_notes.isChecked(),
        )

        total_hits = sum(r["count"] for r in self._results)
        unique_items = len({r["item_id"] for r in self._results})

        for entry in self._results:
            badge = f"[{entry['field']}]" if entry["field"] != "text" else f"L{entry['line_no']}"
            label = f"{entry['title']} ({badge}) — {entry['preview']}"
            list_item = QListWidgetItem(label)
            list_item.setData(Qt.ItemDataRole.UserRole, (entry["item_id"], entry["line_no"]))
            self.results_list.addItem(list_item)

        if self._results:
            self.lbl_summary.setText(
                f"Found {total_hits} match(es) across {unique_items} item(s). Double-click a result to open."
            )
        else:
            self.lbl_summary.setText(f"No matches found for '{query}'.")
        return list(self._results)

    def run_replace_all(self, confirm: bool = True) -> Dict[str, int]:
        """Replace all occurrences across the project with optional confirmation dialog."""
        query = self.search_input.text()
        replacement = self.replace_input.text()
        if not self.project or not query:
            self.lbl_summary.setText("Enter a search term before replacing.")
            return {}

        if confirm:
            preview_matches = search_project(
                self.project,
                query,
                case_sensitive=self.chk_case.isChecked(),
                include_synopses=self.chk_synopses.isChecked(),
                include_notes=self.chk_notes.isChecked(),
            )
            if not preview_matches:
                self.lbl_summary.setText(f"No matches found for '{query}'.")
                return {}
            est_hits = sum(r["count"] for r in preview_matches)
            est_docs = len({r["item_id"] for r in preview_matches})
            resp = QMessageBox.question(
                self,
                "Confirm Project-Wide Replace",
                f"Replace {est_hits} occurrence(s) of '{query}' with '{replacement}' "
                f"across {est_docs} item(s)?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if resp != QMessageBox.StandardButton.Yes:
                return {}

        replaced = replace_in_project(
            self.project,
            query,
            replacement,
            case_sensitive=self.chk_case.isChecked(),
            include_synopses=self.chk_synopses.isChecked(),
            include_notes=self.chk_notes.isChecked(),
        )
        total_replaced = sum(replaced.values())
        if total_replaced > 0:
            self.project_modified.emit()
            self.run_search()
            self.lbl_summary.setText(
                f"Replaced {total_replaced} occurrence(s) across {len(replaced)} document(s)."
            )
        else:
            self.lbl_summary.setText(f"No replaceable matches found for '{query}'.")
        return replaced

    def _on_result_double_clicked(self, list_item: Any) -> None:
        if list_item is None:
            return
        payload = list_item.data(Qt.ItemDataRole.UserRole)
        if isinstance(payload, tuple) and len(payload) == 2:
            self.jump_to_item.emit(str(payload[0]), int(payload[1]))

    def jump_to_selected(self) -> Optional[Tuple[str, int]]:
        curr = self.results_list.currentItem()
        if curr is None:
            return None
        payload = curr.data(Qt.ItemDataRole.UserRole)
        if isinstance(payload, tuple) and len(payload) == 2:
            res = (str(payload[0]), int(payload[1]))
            self.jump_to_item.emit(res[0], res[1])
            return res
        return None

    def apply_theme(self, dark: bool) -> None:
        self._is_dark_theme = bool(dark)
        t = get_theme_tokens(self._is_dark_theme)
        self.lbl_summary.setStyleSheet(f"color: {t['text_muted']}; font-size: 12px;")
