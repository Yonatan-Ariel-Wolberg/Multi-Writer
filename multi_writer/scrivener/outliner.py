"""
Scrivener-style Outliner View.
Multi-column tabular overview of document hierarchy, word targets, progress bars, and metadata.
"""

from typing import Optional, List, Dict, Any

try:
    from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QTableWidget, QTableWidgetItem,
                                 QHeaderView, QProgressBar, QLabel, QHBoxLayout)
    from PyQt6.QtCore import Qt, pyqtSignal
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False
    class QWidget:
        def __init__(self, *args, **kwargs):
            self._text = str(args[0]) if args and isinstance(args[0], str) else ""
            self._stylesheet = ""
        def setContentsMargins(self, *a, **k): pass
        def setSpacing(self, *a, **k): pass
        def addWidget(self, *a, **k): pass
        def addLayout(self, *a, **k): pass
        def addStretch(self, *a, **k): pass
        def setStyleSheet(self, css="", *a, **k): self._stylesheet = str(css)
        def styleSheet(self): return self._stylesheet
        def setText(self, txt): self._text = str(txt)
        def text(self): return self._text
    class QVBoxLayout(QWidget): pass
    class QHBoxLayout(QWidget): pass
    class QLabel(QWidget): pass
    class QProgressBar(QWidget):
        def setValue(self, v): pass
        def setFormat(self, f): pass
    class _DummyHeader:
        def setSectionResizeMode(self, *a, **k): pass
    class QHeaderView:
        class ResizeMode:
            ResizeToContents = 0
            Stretch = 0
    class QTableWidget(QWidget):
        class SelectionBehavior:
            SelectRows = 0
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.itemDoubleClicked = pyqtSignal()
            self.itemChanged = pyqtSignal()
        def setColumnCount(self, *a): pass
        def setHorizontalHeaderLabels(self, *a): pass
        def horizontalHeader(self): return _DummyHeader()
        def setSelectionBehavior(self, *a): pass
        def setAlternatingRowColors(self, *a): pass
        def blockSignals(self, *a): pass
        def setRowCount(self, *a): pass
        def insertRow(self, *a): pass
        def setItem(self, *a): pass
        def setCellWidget(self, *a): pass
    class QTableWidgetItem:
        def __init__(self, text=""):
            self._text = str(text)
            self._flags = 1
        def text(self): return self._text
        def row(self): return 0
        def column(self): return 0
        def flags(self): return self._flags
        def setFlags(self, f): self._flags = f
        def setTextAlignment(self, *a): pass
    class Qt:
        class ItemFlag:
            ItemIsEditable = 1
        class AlignmentFlag:
            AlignCenter = 0
    def pyqtSignal(*args, **kwargs):
        class _Signal:
            def __init__(self): self._cbs = []
            def connect(self, cb): self._cbs.append(cb)
            def emit(self, *a, **k):
                for cb in self._cbs: cb(*a, **k)
        return _Signal()

from ..core.project import MultiWriterProject, BinderItem


class OutlinerView(QWidget):
    open_document_requested = pyqtSignal(str)
    item_changed = pyqtSignal(str, str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project: Optional[MultiWriterProject] = None
        self.item_id_map: List[str] = []
        self._is_dark_theme: bool = True

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        header = QHBoxLayout()
        self.lbl_title = QLabel("<b>Manuscript Outliner</b>")
        self.lbl_hint = QLabel("Double-click any row to open in editor")
        header.addWidget(self.lbl_title)
        header.addStretch()
        header.addWidget(self.lbl_hint)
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
        if hasattr(self.table, "setAlternatingRowColors"):
            self.table.setAlternatingRowColors(True)
        self.table.itemDoubleClicked.connect(self._on_double_click)
        self.table.itemChanged.connect(self._on_item_changed)

        layout.addWidget(self.table)
        self.apply_theme(self._is_dark_theme)

    def apply_theme(self, dark: bool) -> None:
        """Applies cohesive Dark or Light styling to the outliner header and table."""
        self._is_dark_theme = bool(dark)
        if self._is_dark_theme:
            self.lbl_title.setStyleSheet("color: #f8fafc; font-size: 13px;")
            self.lbl_hint.setStyleSheet("color: #94a3b8; font-size: 11px;")
            self.table.setStyleSheet("""
                QTableWidget {
                    background-color: #0f172a;
                    alternate-background-color: #162033;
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
            self.lbl_title.setStyleSheet("color: #0f172a; font-size: 13px;")
            self.lbl_hint.setStyleSheet("color: #64748b; font-size: 11px;")
            self.table.setStyleSheet("""
                QTableWidget {
                    background-color: #ffffff;
                    alternate-background-color: #f8fafc;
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
            w_item.setFlags(w_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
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
                p_item.setFlags(p_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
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
        if col == 0:
            if val:
                binder_item.title = val
                self.item_changed.emit(item_id, "title", val)
            else:
                return
        elif col == 1:
            binder_item.synopsis = val
            self.item_changed.emit(item_id, "synopsis", val)
        elif col == 2:
            binder_item.status = val
            self.item_changed.emit(item_id, "status", val)
        elif col == 3:
            binder_item.label = val
            self.item_changed.emit(item_id, "label", val)
        else:
            return
        self.project.mark_dirty()
        self.project.save()

    def _on_double_click(self, table_item):
        row = table_item.row()
        if 0 <= row < len(self.item_id_map):
            doc_id = self.item_id_map[row]
            if self.project and doc_id in self.project.items and self.project.items[doc_id].type == "folder":
                return
            self.open_document_requested.emit(doc_id)
