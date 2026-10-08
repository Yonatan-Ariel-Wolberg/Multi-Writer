"""
Data Studio GUI Widget.
Provides an interactive Excel/TSV/CSV spreadsheet viewer and Tableau-style visual analytics builder.
Integrates directly with Markdown and LaTeX manuscript editors.
"""

import os
import time
import uuid
from typing import Optional, List, Dict, Any
from .dataset import TabularDataset, TabularDataLoader, ColumnMetadata
from .table_exporter import TableExporter
from .plotter import TableauPlotterEngine, PlotConfig
from .story_analytics import StoryAnalyticsExtractor

try:
    from PyQt6.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, 
        QTableWidget, QTableWidgetItem, QComboBox, QLineEdit, 
        QSplitter, QTabWidget, QFileDialog, QMessageBox, QCheckBox,
        QGroupBox, QFormLayout, QTextBrowser, QHeaderView, QInputDialog
    )
    from PyQt6.QtCore import Qt, pyqtSignal
    from PyQt6.QtGui import QFont, QColor
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False
    class QInputDialog:
        @staticmethod
        def getText(*a, **k): return ("", False)
    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._signals = {}
            self._current_text = ""
            self._items = []
        def __getattr__(self, name):
            if name.startswith("_"):
                raise AttributeError(name)
            if name.endswith("Changed") or name in ("clicked", "currentTextChanged", "returnPressed"):
                if name not in self._signals:
                    self._signals[name] = pyqtSignal()
                return self._signals[name]
            return lambda *a, **k: self
        def setContentsMargins(self, *a, **k): pass
        def addWidget(self, *a, **k): pass
        def addLayout(self, *a, **k): pass
        def addStretch(self, *a, **k): pass
        def setStyleSheet(self, *a, **k): pass
        def setPlaceholderText(self, *a, **k): pass
        def clear(self):
            self._items.clear()
            self._current_text = ""
        def addItems(self, items, *a, **k):
            for it in items:
                self.addItem(it)
        def addItem(self, item, *a, **k):
            self._items.append(str(item))
            if not self._current_text:
                self._current_text = str(item)
        def setCurrentText(self, text):
            self._current_text = str(text)
        def currentText(self):
            return self._current_text
        def count(self):
            return len(self._items)
        def itemText(self, idx):
            return self._items[idx] if 0 <= idx < len(self._items) else ""
        def currentData(self): return None
        def text(self): return getattr(self, "_current_text", "")
        def setText(self, text, *a, **k): self._current_text = str(text)
        def isChecked(self): return True
        def setRowCount(self, *a): pass
        def setColumnCount(self, *a): pass
        def setHorizontalHeaderLabels(self, *a): pass
        def setItem(self, *a): pass
        def horizontalHeader(self):
            class _H:
                def setSectionResizeMode(self, *a, **k): pass
            return _H()
        def setSelectionBehavior(self, *a): pass
        def setHtml(self, *a, **k): pass
        def blockSignals(self, *a): pass
    QWidget = _DummyWidget
    QVBoxLayout = _DummyWidget
    QHBoxLayout = _DummyWidget
    QLabel = _DummyWidget
    QPushButton = _DummyWidget
    class QTableWidget(_DummyWidget):
        class SelectionBehavior:
            SelectRows = 0
            SelectColumns = 1
            SelectItems = 2
    QTableWidgetItem = _DummyWidget
    QComboBox = _DummyWidget
    QLineEdit = _DummyWidget
    QSplitter = _DummyWidget
    QTabWidget = _DummyWidget
    QFileDialog = _DummyWidget
    class QMessageBox(_DummyWidget):
        @staticmethod
        def information(*a, **k): pass
        @staticmethod
        def warning(*a, **k): pass
        @staticmethod
        def critical(*a, **k): pass
    QCheckBox = _DummyWidget
    QGroupBox = _DummyWidget
    QFormLayout = _DummyWidget
    QTextBrowser = _DummyWidget
    class QHeaderView(_DummyWidget):
        class ResizeMode:
            Interactive = 0
            Stretch = 1
            Fixed = 2
            ResizeToContents = 3
    class _DummyQt:
        class AlignmentFlag:
            AlignCenter = 0
            AlignRight = 0
            AlignLeft = 0
            AlignVCenter = 0
        class SelectionBehavior:
            SelectRows = 0
        class Orientation:
            Horizontal = 1
            Vertical = 2
    Qt = _DummyQt
    def pyqtSignal(*args, **kwargs):
        class _Signal:
            def __init__(self): self._cbs = []
            def connect(self, cb): self._cbs.append(cb)
            def emit(self, *a, **k):
                for cb in self._cbs: cb(*a, **k)
        return _Signal()


class DataStudioWidget(QWidget):
    """
    Main Data Studio component.
    Combines Excel/CSV grid inspection with Tableau-style visual analytics plotting.
    """
    insert_markdown_requested = pyqtSignal(str)
    insert_latex_requested = pyqtSignal(str)
    pin_to_shelf_requested = pyqtSignal(object)
    dataset_loaded = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.dataset: Optional[TabularDataset] = None
        self.current_file_path: Optional[str] = None
        self.project_path: Optional[str] = None
        self.project: Optional[Any] = None
        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(6)

        # Top Control Ribbon
        ribbon = QHBoxLayout()
        ribbon.setSpacing(8)

        btn_open = QPushButton("📂 Open Dataset...")
        btn_open.setToolTip("Open Excel (.xlsx), CSV, or TSV file")
        btn_open.setStyleSheet("background-color: #2563eb; color: white; font-weight: bold; padding: 5px 12px; border-radius: 4px;")
        btn_open.clicked.connect(self._on_open_file_dialog)
        ribbon.addWidget(btn_open)

        btn_arc = QPushButton("🎭 Story Arc")
        btn_arc.setToolTip("Extract and plot dramatic tension pacing arc across all manuscript scenes")
        btn_arc.setStyleSheet("background-color: #7c3aed; color: white; font-weight: bold; padding: 5px 11px; border-radius: 4px;")
        btn_arc.clicked.connect(self._on_load_story_arc)
        ribbon.addWidget(btn_arc)

        btn_pov = QPushButton("👥 POV Balance")
        btn_pov.setToolTip("Extract and plot Point-of-View word distribution across characters")
        btn_pov.setStyleSheet("background-color: #0284c7; color: white; font-weight: bold; padding: 5px 11px; border-radius: 4px;")
        btn_pov.clicked.connect(self._on_load_pov_balance)
        ribbon.addWidget(btn_pov)

        self.lbl_sheet = QLabel("Sheet:")
        self.cb_sheets = QComboBox()
        self.cb_sheets.currentTextChanged.connect(self._on_sheet_changed)
        ribbon.addWidget(self.lbl_sheet)
        ribbon.addWidget(self.cb_sheets)

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("🔍 Filter dataset rows...")
        self.txt_search.textChanged.connect(self._on_search_filter)
        ribbon.addWidget(self.txt_search)

        ribbon.addStretch()

        btn_pin_table = QPushButton("📌 Pin Table to Shelf")
        btn_pin_table.setToolTip("Save this table to the Figures & Tables Shelf")
        btn_pin_table.setStyleSheet("background-color: #d97706; color: white; font-weight: bold; padding: 5px 10px; border-radius: 4px;")
        btn_pin_table.clicked.connect(self._on_pin_table_to_shelf)
        ribbon.addWidget(btn_pin_table)

        btn_insert_md = QPushButton("📋 Insert as Markdown")
        btn_insert_md.setToolTip("Insert data table into active Markdown manuscript")
        btn_insert_md.clicked.connect(self._on_insert_as_markdown)
        ribbon.addWidget(btn_insert_md)

        btn_insert_latex = QPushButton("📄 Insert as LaTeX")
        btn_insert_latex.setToolTip("Insert publication-grade booktabs table into LaTeX editor")
        btn_insert_latex.clicked.connect(self._on_insert_as_latex)
        ribbon.addWidget(btn_insert_latex)

        main_layout.addLayout(ribbon)

        # Dataset Status Banner
        self.lbl_status = QLabel("No dataset loaded. Click 'Open Dataset...' to load Excel, TSV, or CSV data.")
        self.lbl_status.setStyleSheet("color: #64748b; font-size: 11px;")
        main_layout.addWidget(self.lbl_status)

        # Main Workspace Tabs
        self.tabs = QTabWidget()

        # Tab 1: Spreadsheet Table Viewer
        self.tab_table = QWidget()
        tbl_layout = QVBoxLayout(self.tab_table)
        tbl_layout.setContentsMargins(0, 4, 0, 0)

        # Grid Edit Toolbar
        edit_bar = QHBoxLayout()
        edit_bar.setSpacing(6)

        btn_add_row = QPushButton("➕ Add Row")
        btn_add_row.setToolTip("Add new row to table")
        btn_add_row.clicked.connect(self._on_add_row)
        edit_bar.addWidget(btn_add_row)

        btn_del_row = QPushButton("➖ Delete Row")
        btn_del_row.setToolTip("Delete currently selected row")
        btn_del_row.clicked.connect(self._on_delete_row)
        edit_bar.addWidget(btn_del_row)

        btn_add_col = QPushButton("➕ Add Column")
        btn_add_col.setToolTip("Add new column to table")
        btn_add_col.clicked.connect(self._on_add_column)
        edit_bar.addWidget(btn_add_col)

        btn_del_col = QPushButton("➖ Delete Column")
        btn_del_col.setToolTip("Delete currently selected column")
        btn_del_col.clicked.connect(self._on_delete_column)
        edit_bar.addWidget(btn_del_col)

        edit_bar.addStretch()

        btn_save = QPushButton("💾 Save Dataset")
        btn_save.setToolTip("Save changes to disk (.csv, .tsv, .xlsx)")
        btn_save.setStyleSheet("background-color: #2563eb; color: white; font-weight: bold; padding: 4px 10px; border-radius: 4px;")
        btn_save.clicked.connect(self._on_save_dataset)
        edit_bar.addWidget(btn_save)

        btn_save_as = QPushButton("💾 Save As...")
        btn_save_as.clicked.connect(self._on_save_dataset_as)
        edit_bar.addWidget(btn_save_as)

        tbl_layout.addLayout(edit_bar)

        self.grid = QTableWidget()
        self.grid.setAlternatingRowColors(True)
        self.grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.grid.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.grid.itemChanged.connect(self._on_cell_changed)
        tbl_layout.addWidget(self.grid)

        # Column stats bar
        self.lbl_col_stats = QLabel("Select a column to inspect data type and statistical summary.")
        self.lbl_col_stats.setStyleSheet("background: #f8fafc; border: 1px solid #e2e8f0; padding: 4px 8px; border-radius: 4px; color: #475569; font-size: 11px;")
        tbl_layout.addWidget(self.lbl_col_stats)

        self.tabs.addTab(self.tab_table, "📋 Spreadsheet Grid")

        # Tab 2: Tableau Visual Studio
        self.tab_plot = QWidget()
        plot_layout = QHBoxLayout(self.tab_plot)
        plot_layout.setContentsMargins(0, 4, 0, 0)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: Tableau Shelf Configuration Panel
        shelf_widget = QWidget()
        shelf_layout = QVBoxLayout(shelf_widget)
        shelf_layout.setContentsMargins(4, 4, 4, 4)

        form_box = QGroupBox("Tableau Visual Shelves")
        form = QFormLayout(form_box)

        self.cb_chart_type = QComboBox()
        self.cb_chart_type.addItems([
            "Bar Chart", "Horizontal Bar", "Line Chart", "Area Chart",
            "Scatter Plot", "Histogram", "Box Plot", "Pie Chart", "Donut Chart", "Heatmap"
        ])
        self.cb_chart_type.currentTextChanged.connect(self._render_current_plot)
        form.addRow("📊 Chart Type:", self.cb_chart_type)

        self.cb_x_col = QComboBox()
        self.cb_x_col.currentTextChanged.connect(self._render_current_plot)
        form.addRow("Columns (X-Axis):", self.cb_x_col)

        self.cb_y_col = QComboBox()
        self.cb_y_col.currentTextChanged.connect(self._render_current_plot)
        form.addRow("Rows (Y-Measure):", self.cb_y_col)

        self.cb_color_col = QComboBox()
        self.cb_color_col.currentTextChanged.connect(self._render_current_plot)
        form.addRow("Color / Breakdown:", self.cb_color_col)

        self.cb_agg = QComboBox()
        self.cb_agg.addItems(["Sum", "Mean", "Median", "Count", "Min", "Max"])
        self.cb_agg.currentTextChanged.connect(self._render_current_plot)
        form.addRow("Aggregation:", self.cb_agg)

        self.cb_palette = QComboBox()
        self.cb_palette.addItems(["Tableau10", "Viridis", "Sunset", "Emerald", "Slate"])
        self.cb_palette.currentTextChanged.connect(self._render_current_plot)
        form.addRow("Color Palette:", self.cb_palette)

        self.txt_title = QLineEdit("Dynamic Visual Analytics")
        self.txt_title.textChanged.connect(self._render_current_plot)
        form.addRow("Chart Title:", self.txt_title)

        self.chk_grid = QCheckBox("Show Gridlines")
        self.chk_grid.setChecked(True)
        self.chk_grid.stateChanged.connect(self._render_current_plot)
        form.addRow("", self.chk_grid)

        self.chk_labels = QCheckBox("Show Value Labels")
        self.chk_labels.setChecked(False)
        self.chk_labels.stateChanged.connect(self._render_current_plot)
        form.addRow("", self.chk_labels)

        shelf_layout.addWidget(form_box)

        # Plot Action Buttons
        btn_plot_insert = QPushButton("📊 Insert Plot into Manuscript")
        btn_plot_insert.setStyleSheet("background-color: #059669; color: white; font-weight: bold; padding: 6px 12px; border-radius: 4px;")
        btn_plot_insert.clicked.connect(self._on_insert_plot_to_editor)
        shelf_layout.addWidget(btn_plot_insert)

        btn_pin_plot = QPushButton("📌 Pin Plot to Asset Shelf")
        btn_pin_plot.setStyleSheet("background-color: #d97706; color: white; font-weight: bold; padding: 6px 12px; border-radius: 4px;")
        btn_pin_plot.setToolTip("Save this visualization to the Figures & Tables Shelf for easy 1-click insertion anytime")
        btn_pin_plot.clicked.connect(self._on_pin_plot_to_shelf)
        shelf_layout.addWidget(btn_pin_plot)

        btn_save_svg = QPushButton("💾 Save Plot as SVG...")
        btn_save_svg.clicked.connect(self._on_save_svg_dialog)
        shelf_layout.addWidget(btn_save_svg)

        shelf_layout.addStretch()
        splitter.addWidget(shelf_widget)

        # Right: Live Interactive SVG Plot View
        self.plot_preview = QTextBrowser()
        self.plot_preview.setOpenExternalLinks(False)
        self.plot_preview.setStyleSheet("background: #ffffff; border: 1px solid #cbd5e1; border-radius: 6px;")
        splitter.addWidget(self.plot_preview)

        splitter.setSizes([300, 600])
        plot_layout.addWidget(splitter)
        self.tabs.addTab(self.tab_plot, "🎨 Tableau Plot Studio")

        main_layout.addWidget(self.tabs)

    def set_project(self, project: Any):
        """Binds the active project for story arc and dramatic analytics extraction."""
        self.project = project
        if hasattr(project, "root_dir"):
            self.project_path = project.root_dir

    def _on_load_story_arc(self):
        if not getattr(self, "project", None):
            QMessageBox.information(self, "Story Arc", "No active manuscript project loaded. Open a project first.")
            return
        self.load_story_arc(self.project)

    def _on_load_pov_balance(self):
        if not getattr(self, "project", None):
            QMessageBox.information(self, "POV Balance", "No active manuscript project loaded. Open a project first.")
            return
        self.load_pov_balance(self.project)

    def load_story_arc(self, project: Any):
        """Extracts and renders the dramatic pacing curve across all manuscript scenes."""
        ds = StoryAnalyticsExtractor.extract_scene_arc_dataset(project)
        self.load_dataset(ds, file_path=None)
        self.cb_chart_type.setCurrentText("Line Chart")
        self.cb_x_col.setCurrentText("Scene_Order")
        self.cb_y_col.setCurrentText("Tension")
        if "Chapter" in ds.columns:
            self.cb_color_col.setCurrentText("Chapter")
        self.cb_palette.setCurrentText("Tableau10")
        self.txt_title.setText(f"{getattr(project, 'title', 'Manuscript')} — Dramatic Pacing Arc")
        self.chk_grid.setChecked(True)
        self.chk_labels.setChecked(True)
        self.tabs.setCurrentIndex(1)
        self._render_current_plot()

    def load_pov_balance(self, project: Any):
        """Extracts and renders the POV word distribution across characters."""
        ds = StoryAnalyticsExtractor.extract_pov_balance_dataset(project)
        self.load_dataset(ds, file_path=None)
        items_in_cb = [self.cb_chart_type.itemText(i) for i in range(self.cb_chart_type.count())]
        self.cb_chart_type.setCurrentText("Donut Chart" if "Donut Chart" in items_in_cb else "Pie Chart")
        self.cb_x_col.setCurrentText("POV_Character")
        self.cb_y_col.setCurrentText("Total_Words")
        self.cb_palette.setCurrentText("Tableau10")
        self.txt_title.setText(f"{getattr(project, 'title', 'Manuscript')} — POV Word Balance")
        self.tabs.setCurrentIndex(1)
        self._render_current_plot()

    def load_dataset(self, dataset: TabularDataset, file_path: Optional[str] = None):
        """Loads a TabularDataset into both the Grid viewer and Tableau visual studio."""
        self.dataset = dataset
        self.current_file_path = file_path

        # Update status
        self.lbl_status.setText(
            f"<b>{dataset.name}</b>: {dataset.row_count:,} rows × {dataset.col_count} columns | "
            f"Path: {file_path or 'In-Memory'}"
        )

        # Populate Grid
        self._populate_grid(dataset)

        # Update Tableau shelves
        self._update_shelves(dataset)

        # Render default plot
        self._render_current_plot()

        if file_path:
            self.dataset_loaded.emit(file_path)

    def load_file(self, file_path: str):
        """Loads dataset from file path with automatic format detection."""
        if not os.path.isfile(file_path):
            return

        ext = os.path.splitext(file_path)[1].lower()
        if ext in (".xlsx", ".xlsm"):
            sheets = TabularDataLoader.get_sheet_names(file_path)
            self.cb_sheets.blockSignals(True)
            self.cb_sheets.clear()
            self.cb_sheets.addItems(sheets)
            self.cb_sheets.blockSignals(False)
            self.lbl_sheet.setVisible(True)
            self.cb_sheets.setVisible(True)
            dataset = TabularDataLoader.load_excel(file_path, sheet_name=sheets[0] if sheets else None)
        else:
            self.lbl_sheet.setVisible(False)
            self.cb_sheets.setVisible(False)
            dataset = TabularDataLoader.load_file(file_path)

        self.load_dataset(dataset, file_path=file_path)

    def _populate_grid(self, dataset: TabularDataset):
        self._is_populating = True
        self.grid.blockSignals(True)
        self.grid.clear()
        self.grid.setRowCount(dataset.row_count)
        self.grid.setColumnCount(dataset.col_count)

        headers = []
        for col in dataset.columns:
            t = dataset.col_types.get(col, "text")
            icon = "# " if t == "numeric" else ("📅 " if t == "date" else "Aa ")
            headers.append(f"{icon}{col}")
        self.grid.setHorizontalHeaderLabels(headers)

        for r_idx, row in enumerate(dataset.rows):
            for c_idx, col in enumerate(dataset.columns):
                val = row[c_idx] if c_idx < len(row) and row[c_idx] is not None else ""
                item = QTableWidgetItem(str(val))
                if dataset.col_types.get(col) == "numeric":
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.grid.setItem(r_idx, c_idx, item)

        self.grid.blockSignals(False)
        self._is_populating = False
        self.grid.currentCellChanged.connect(self._on_cell_selected)

    def _on_cell_changed(self, item):
        if getattr(self, '_is_populating', False) or not self.dataset:
            return
        row = item.row()
        col = item.column()
        raw_text = item.text().strip()

        if raw_text.startswith("="):
            res = self.dataset.evaluate_cell_formula(raw_text)
            self.dataset.set_cell(row, col, res)
            self._is_populating = True
            item.setText(str(res))
            self._is_populating = False
        else:
            self.dataset.set_cell(row, col, raw_text)

        self._is_dirty = True
        self.lbl_status.setText(
            f"<b>{self.dataset.name}* (Unsaved Changes)</b>: {self.dataset.row_count:,} rows × {self.dataset.col_count} columns"
        )
        self._render_current_plot()

    def _on_add_row(self):
        if not self.dataset:
            return
        curr = self.grid.currentRow()
        insert_idx = curr + 1 if curr >= 0 else self.dataset.row_count
        self.dataset.add_row(at_index=insert_idx)
        self._populate_grid(self.dataset)
        self._is_dirty = True

    def _on_delete_row(self):
        if not self.dataset or self.dataset.row_count == 0:
            return
        curr = self.grid.currentRow()
        if curr >= 0:
            self.dataset.delete_row(curr)
            self._populate_grid(self.dataset)
            self._is_dirty = True

    def _on_add_column(self):
        if not self.dataset:
            return
        col_name, ok = QInputDialog.getText(self, "Add Column", "Enter column name:")
        if ok and col_name.strip():
            self.dataset.add_column(col_name.strip())
            self._populate_grid(self.dataset)
            self._update_shelves(self.dataset)
            self._is_dirty = True

    def _on_delete_column(self):
        if not self.dataset or self.dataset.col_count <= 1:
            return
        curr = self.grid.currentColumn()
        if 0 <= curr < len(self.dataset.columns):
            col_name = self.dataset.columns[curr]
            reply = QMessageBox.question(
                self, "Delete Column", f"Delete column '{col_name}'?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.Yes:
                self.dataset.delete_column(col_name)
                self._populate_grid(self.dataset)
                self._update_shelves(self.dataset)
                self._is_dirty = True

    def _on_save_dataset(self):
        if not self.dataset:
            return
        if self.current_file_path:
            self._save_to_path(self.current_file_path)
        else:
            self._on_save_dataset_as()

    def _on_save_dataset_as(self):
        if not self.dataset:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Dataset", f"{self.dataset.name}.csv",
            "CSV Files (*.csv);;Excel Files (*.xlsx);;TSV Files (*.tsv);;All Files (*)"
        )
        if path:
            self._save_to_path(path)

    def _save_to_path(self, target_path: str):
        try:
            TabularDataLoader.save_file(self.dataset, target_path)
            self.current_file_path = target_path
            self._is_dirty = False
            self.lbl_status.setText(
                f"<b>{self.dataset.name}</b>: Saved successfully to {os.path.basename(target_path)}!"
            )
            QMessageBox.information(self, "Saved", f"Dataset saved successfully to:\n{target_path}")
        except Exception as e:
            QMessageBox.critical(self, "Save Error", f"Failed to save dataset:\n{e}")

    def _on_cell_selected(self, row: int, col: int):
        if not self.dataset or col < 0 or col >= len(self.dataset.columns):
            return
        col_name = self.dataset.columns[col]
        meta = self.dataset.get_stats(col_name)
        self.lbl_col_stats.setText(f"<b>{col_name}</b>: {meta.summary_string()}")

    def _update_shelves(self, dataset: TabularDataset):
        cols = dataset.columns
        for cb in (self.cb_x_col, self.cb_y_col, self.cb_color_col):
            cb.blockSignals(True)
            cb.clear()

        self.cb_x_col.addItems(cols)
        self.cb_y_col.addItems(["(None)"] + cols)
        self.cb_color_col.addItems(["(None)"] + cols)

        # Smart defaults: first categorical for X, first numeric for Y
        num_cols = [c for c in cols if dataset.col_types.get(c) == "numeric"]
        cat_cols = [c for c in cols if dataset.col_types.get(c) != "numeric"]

        if cat_cols:
            self.cb_x_col.setCurrentText(cat_cols[0])
        elif cols:
            self.cb_x_col.setCurrentText(cols[0])

        if num_cols:
            self.cb_y_col.setCurrentText(num_cols[0])
        elif len(cols) > 1:
            self.cb_y_col.setCurrentText(cols[1])

        for cb in (self.cb_x_col, self.cb_y_col, self.cb_color_col):
            cb.blockSignals(False)

    def _render_current_plot(self):
        if not self.dataset:
            return

        c_type_map = {
            "Bar Chart": "bar",
            "Horizontal Bar": "horizontal_bar",
            "Line Chart": "line",
            "Area Chart": "area",
            "Scatter Plot": "scatter",
            "Histogram": "histogram",
            "Box Plot": "box",
            "Pie Chart": "pie",
            "Donut Chart": "donut",
            "Heatmap": "heatmap"
        }
        chart_key = c_type_map.get(self.cb_chart_type.currentText(), "bar")
        x_c = self.cb_x_col.currentText()
        y_c = self.cb_y_col.currentText()
        color_c = self.cb_color_col.currentText()

        config = PlotConfig(
            chart_type=chart_key,
            x_col=x_c,
            y_col=None if y_c in ("(None)", "") else y_c,
            color_col=None if color_c in ("(None)", "") else color_c,
            agg_func=self.cb_agg.currentText().lower(),
            title=self.txt_title.text().strip() or "Visual Analytics",
            palette=self.cb_palette.currentText().lower(),
            show_grid=self.chk_grid.isChecked(),
            show_labels=self.chk_labels.isChecked(),
            width=680,
            height=400
        )

        svg = TableauPlotterEngine.render_svg(self.dataset, config)
        html_wrapper = f"""
        <html>
        <body style="margin:0; padding:10px; background:#f8fafc; display:flex; align-items:center; justify-content:center;">
            <div style="background:#ffffff; border-radius:8px; box-shadow:0 4px 6px -1px rgba(0,0,0,0.1); padding:10px;">
                {svg}
            </div>
        </body>
        </html>
        """
        self.plot_preview.setHtml(html_wrapper)
        self._last_rendered_svg = svg

    def _on_search_filter(self, query: str):
        if not self.dataset:
            return
        q = query.strip().lower()
        if not q:
            self._populate_grid(self.dataset)
            return

        filtered = self.dataset.filter_rows(
            lambda r: any(q in str(v).lower() for v in r.values() if v is not None)
        )
        self._populate_grid(filtered)

    def _on_sheet_changed(self, sheet_name: str):
        if self.current_file_path and sheet_name:
            ds = TabularDataLoader.load_excel(self.current_file_path, sheet_name=sheet_name)
            self.load_dataset(ds, self.current_file_path)

    def _on_open_file_dialog(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Dataset File",
            "",
            "Spreadsheets & Data (*.csv *.tsv *.xlsx *.xls *.txt);;CSV Files (*.csv);;Excel Files (*.xlsx *.xls);;All Files (*)"
        )
        if file_path:
            self.load_file(file_path)

    def _on_insert_as_markdown(self):
        if not self.dataset:
            return
        md_table = TableExporter.to_markdown(self.dataset, max_rows=25)
        self.insert_markdown_requested.emit(md_table)

    def _on_insert_as_latex(self):
        if not self.dataset:
            return
        caption = f"{self.dataset.name} Summary"
        label = f"tab:{self.dataset.name.lower().replace(' ', '_')}"
        latex_table = TableExporter.to_latex(self.dataset, max_rows=25, caption=caption, label=label)
        self.insert_latex_requested.emit(latex_table)

    def _on_insert_plot_to_editor(self):
        if not hasattr(self, '_last_rendered_svg') or not self._last_rendered_svg:
            return

        # Determine target assets directory
        assets_dir = os.path.join(self.project_path or ".", "figures")
        os.makedirs(assets_dir, exist_ok=True)
        filename = f"plot_{self.cb_chart_type.currentText().lower().replace(' ', '_')}.svg"
        full_path = os.path.join(assets_dir, filename)

        TableauPlotterEngine.save_plot_svg(self._last_rendered_svg, full_path)

        caption = self.txt_title.text().strip() or "Visual Analytics Plot"
        label = f"fig:{filename.replace('.svg', '')}"

        md_fig = TableauPlotterEngine.to_markdown_figure(f"figures/{filename}", caption, label)
        latex_fig = TableauPlotterEngine.to_latex_figure(f"figures/{filename}", caption, label)

        self.insert_markdown_requested.emit(md_fig)
        self.insert_latex_requested.emit(latex_fig)

    def _on_save_svg_dialog(self):
        if not hasattr(self, '_last_rendered_svg') or not self._last_rendered_svg:
            return
        file_path, _ = QFileDialog.getSaveFileName(self, "Save Plot as SVG", "plot.svg", "SVG Files (*.svg)")
        if file_path:
            TableauPlotterEngine.save_plot_svg(self._last_rendered_svg, file_path)

    def _on_pin_plot_to_shelf(self):
        if not hasattr(self, '_last_rendered_svg') or not self._last_rendered_svg:
            return
        from .asset_shelf import ShelfAsset
        title = self.txt_title.text().strip() or "Visual Analytics Plot"
        chart_slug = self.cb_chart_type.currentText().lower().replace(' ', '_')
        asset_id = f"plot_{chart_slug}_{str(uuid.uuid4())[:6]}"
        filename = f"{asset_id}.svg"

        if self.project_path:
            assets_dir = os.path.join(self.project_path, "figures")
            os.makedirs(assets_dir, exist_ok=True)
            full_path = os.path.join(assets_dir, filename)
            TableauPlotterEngine.save_plot_svg(self._last_rendered_svg, full_path)
            rel_path = f"figures/{filename}"
        else:
            rel_path = f"figures/{filename}"

        asset = ShelfAsset(
            id=asset_id,
            title=title,
            caption=f"{title} ({self.cb_chart_type.currentText()})",
            label=f"fig:{chart_slug}",
            asset_type="figure_svg",
            file_path=rel_path,
            content=self._last_rendered_svg,
            created_at=time.time()
        )
        self.pin_to_shelf_requested.emit(asset)
        if hasattr(self, "isVisible") and self.isVisible():
            try:
                QMessageBox.information(self, "Asset Shelf", f"Pinned '{title}' to Figures & Tables Shelf!")
            except Exception:
                pass

    def _on_pin_table_to_shelf(self):
        if not self.dataset:
            return
        from .asset_shelf import ShelfAsset
        name = self.dataset.name or "Dataset"
        table_slug = name.lower().replace(' ', '_').replace('-', '_')
        asset_id = f"tab_{table_slug}_{str(uuid.uuid4())[:6]}"
        latex_code = TableExporter.to_latex(self.dataset, max_rows=30, caption=f"{name} Summary", label=f"tab:{table_slug}")
        asset = ShelfAsset(
            id=asset_id,
            title=f"Table: {name}",
            caption=f"Tabular summary for {name}",
            label=f"tab:{table_slug}",
            asset_type="table_latex",
            file_path="",
            content=latex_code,
            created_at=time.time()
        )
        self.pin_to_shelf_requested.emit(asset)
        if hasattr(self, "isVisible") and self.isVisible():
            try:
                QMessageBox.information(self, "Asset Shelf", f"Pinned '{name}' table to Figures & Tables Shelf!")
            except Exception:
                pass
