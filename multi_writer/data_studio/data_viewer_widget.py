"""
Data Studio GUI Widget.
Provides an interactive Excel/TSV/CSV spreadsheet viewer and Tableau-style visual analytics builder.
Integrates directly with Markdown and LaTeX manuscript editors.
"""

import os
import ast
import json
import logging
import math
import time
import uuid
from typing import Optional, List, Dict, Any
from ..core.recovery import atomic_write
from .dataset import TabularDataset, TabularDataLoader, ColumnMetadata, safe_eval_arithmetic
from .table_exporter import TableExporter
from .plotter import TableauPlotterEngine, PlotConfig
from .story_analytics import StoryAnalyticsExtractor
from .stat_engine import RLibrary, StataEngine, StatisticaEngine, ExcelEngine, StatDistributions
from .math_prog import MatrixEngine, SimplexLPSolver, OptimizeEngine

logger = logging.getLogger(__name__)

try:
    from PyQt6.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, 
        QTableWidget, QTableWidgetItem, QComboBox, QLineEdit, 
        QSplitter, QTabWidget, QFileDialog, QMessageBox, QCheckBox,
        QGroupBox, QFormLayout, QTextBrowser, QTextEdit, QHeaderView, QInputDialog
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
            self._signals_blocked = False
            self._current_text = args[0] if (args and isinstance(args[0], str)) else ""
            self._stylesheet = ""
            self._html = ""
            self._items = []
            self._cells = {}
            self._rows = 0
            self._cols = 0
            self._row = -1
            self._col = -1
            self._checked = False
        def __getattr__(self, name):
            if name.startswith("_"):
                raise AttributeError(name)
            if name.endswith("Changed") or name in ("clicked", "currentTextChanged", "returnPressed"):
                if name not in self._signals:
                    self._signals[name] = pyqtSignal()
                return self._signals[name]
            return lambda *a, **k: self
        def setContentsMargins(self, *a, **k): pass
        def setSpacing(self, *a, **k): pass
        def addWidget(self, *a, **k): pass
        def addLayout(self, *a, **k): pass
        def addStretch(self, *a, **k): pass
        def setStyleSheet(self, css="", *a, **k): self._stylesheet = str(css)
        def styleSheet(self): return self._stylesheet
        def setPlaceholderText(self, *a, **k): pass
        def clear(self):
            self._items.clear()
            self._cells.clear()
            self._rows = 0
            self._cols = 0
            self._current_text = ""
        def addItems(self, items, *a, **k):
            for it in items:
                self.addItem(it)
        def addItem(self, item, *a, **k):
            self._items.append(str(item))
            if not self._current_text:
                self._current_text = str(item)
        def setCurrentText(self, text):
            new_val = str(text)
            changed = (new_val != self._current_text)
            self._current_text = new_val
            if changed and not self._signals_blocked and "currentTextChanged" in self._signals:
                self._signals["currentTextChanged"].emit(new_val)
        def currentText(self):
            return self._current_text
        def count(self):
            return len(self._items)
        def itemText(self, idx):
            return self._items[idx] if 0 <= idx < len(self._items) else ""
        def currentData(self): return None
        def text(self): return getattr(self, "_current_text", "")
        def setText(self, text, *a, **k):
            new_val = str(text)
            changed = (new_val != self._current_text)
            self._current_text = new_val
            if changed and not self._signals_blocked and "textChanged" in self._signals:
                self._signals["textChanged"].emit(new_val)
        def toPlainText(self): return getattr(self, "_current_text", "")
        def setPlainText(self, text, *a, **k): self._current_text = str(text)
        def isChecked(self): return getattr(self, "_checked", True)
        def setChecked(self, val):
            new_val = bool(val)
            changed = (new_val != self._checked)
            self._checked = new_val
            if changed and not self._signals_blocked and "stateChanged" in self._signals:
                self._signals["stateChanged"].emit(2 if new_val else 0)
        def setRowCount(self, count): self._rows = int(count)
        def setColumnCount(self, count): self._cols = int(count)
        def rowCount(self): return self._rows
        def columnCount(self): return self._cols
        def setHorizontalHeaderLabels(self, labels): self._hlabels = list(labels)
        def setItem(self, row, col, item):
            self._cells[(row, col)] = item
            if hasattr(item, "_row"):
                item._row = row
                item._col = col
        def item(self, row, col): return self._cells.get((row, col))
        def row(self): return getattr(self, "_row", -1)
        def column(self): return getattr(self, "_col", -1)
        def currentRow(self): return getattr(self, "_current_row", -1)
        def currentColumn(self): return getattr(self, "_current_col", -1)
        def horizontalHeader(self):
            class _H:
                def setSectionResizeMode(self, *a, **k): pass
            return _H()
        def setSelectionBehavior(self, *a): pass
        def setHtml(self, html_str, *a, **k): self._html = str(html_str)
        def blockSignals(self, block): self._signals_blocked = bool(block)
        def setVisible(self, *a): pass
        def setFont(self, *a): pass
        def setReadOnly(self, *a): pass
        def setAlternatingRowColors(self, *a): pass
        def setOpenExternalLinks(self, *a): pass
        def setSizes(self, *a): pass
        def addTab(self, *a, **k): pass
        def setCurrentIndex(self, *a): pass
        def addRow(self, *a, **k): pass
        def setToolTip(self, *a): pass
        def setTextAlignment(self, *a): pass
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
        class StandardButton:
            Yes = 1
            No = 0
        @staticmethod
        def information(*a, **k): pass
        @staticmethod
        def warning(*a, **k): pass
        @staticmethod
        def critical(*a, **k): pass
        @staticmethod
        def question(*a, **k): return QMessageBox.StandardButton.No
    QCheckBox = _DummyWidget
    QGroupBox = _DummyWidget
    QFormLayout = _DummyWidget
    QTextBrowser = _DummyWidget
    QTextEdit = _DummyWidget
    class QFont:
        def __init__(self, *a, **k): pass
    class QColor:
        def __init__(self, *a, **k): pass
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
            def disconnect(self, cb=None):
                if cb is None:
                    self._cbs.clear()
                elif cb in self._cbs:
                    self._cbs.remove(cb)
            def emit(self, *a, **k):
                for cb in list(self._cbs): cb(*a, **k)
        return _Signal()


class DataStudioWidget(QWidget):
    """
    Main Data Studio component.
    Combines Excel/CSV grid inspection with Tableau-style visual analytics plotting.
    """
    insert_markdown_requested = pyqtSignal(str)
    insert_latex_requested = pyqtSignal(str)
    insert_docx_requested = pyqtSignal(str)
    pin_to_shelf_requested = pyqtSignal(object)
    dataset_loaded = pyqtSignal(str)
    data_modified = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.dataset: Optional[TabularDataset] = None
        self.current_file_path: Optional[str] = None
        self.project_path: Optional[str] = None
        self.project: Optional[Any] = None
        self._filtered_row_indices: List[int] = []
        self._last_rendered_svg: str = ""
        self._last_math_report: str = ""
        self._is_dirty: bool = False
        self._is_populating: bool = False
        self._is_restoring: bool = False
        self._is_dark_theme: bool = True
        self._init_ui()
        self.apply_theme(self._is_dark_theme)
        self._is_dirty = False

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(6)

        # Compact Two-Row Top Control Ribbon (prevents wide horizontal overflow on 1080p/125%-DPI screens)
        ribbon_row1 = QHBoxLayout()
        ribbon_row1.setSpacing(6)

        btn_open = QPushButton("📂 Open Dataset...")
        btn_open.setToolTip("Open Excel (.xlsx), CSV, or TSV file")
        btn_open.setStyleSheet("background-color: #2563eb; color: white; font-weight: bold; padding: 4px 10px; border-radius: 4px;")
        btn_open.clicked.connect(self._on_open_file_dialog)
        ribbon_row1.addWidget(btn_open)

        btn_arc = QPushButton("🎭 Story Arc")
        btn_arc.setToolTip("Extract and plot dramatic tension pacing arc across all manuscript scenes")
        btn_arc.setStyleSheet("background-color: #7c3aed; color: white; font-weight: bold; padding: 4px 10px; border-radius: 4px;")
        btn_arc.clicked.connect(self._on_load_story_arc)
        ribbon_row1.addWidget(btn_arc)

        btn_pov = QPushButton("👥 POV Balance")
        btn_pov.setToolTip("Extract and plot Point-of-View word distribution across characters")
        btn_pov.setStyleSheet("background-color: #0284c7; color: white; font-weight: bold; padding: 4px 10px; border-radius: 4px;")
        btn_pov.clicked.connect(self._on_load_pov_balance)
        ribbon_row1.addWidget(btn_pov)

        self.lbl_sheet = QLabel("Sheet:")
        self.cb_sheets = QComboBox()
        self.cb_sheets.currentTextChanged.connect(self._on_sheet_changed)
        ribbon_row1.addWidget(self.lbl_sheet)
        ribbon_row1.addWidget(self.cb_sheets)

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("🔍 Filter dataset rows...")
        self.txt_search.textChanged.connect(self._on_search_filter)
        ribbon_row1.addWidget(self.txt_search)

        main_layout.addLayout(ribbon_row1)

        ribbon_row2 = QHBoxLayout()
        ribbon_row2.setSpacing(6)

        btn_pin_table = QPushButton("📌 Pin Table")
        btn_pin_table.setToolTip("Save this table to the Figures & Tables Shelf")
        btn_pin_table.setStyleSheet("background-color: #d97706; color: white; font-weight: bold; padding: 4px 10px; border-radius: 4px;")
        btn_pin_table.clicked.connect(self._on_pin_table_to_shelf)
        ribbon_row2.addWidget(btn_pin_table)

        btn_insert_md = QPushButton("📋 Insert Markdown")
        btn_insert_md.setToolTip("Insert data table into active Markdown manuscript")
        btn_insert_md.clicked.connect(self._on_insert_as_markdown)
        ribbon_row2.addWidget(btn_insert_md)

        btn_insert_latex = QPushButton("📄 Insert LaTeX")
        btn_insert_latex.setToolTip("Insert publication-grade booktabs table into LaTeX editor")
        btn_insert_latex.clicked.connect(self._on_insert_as_latex)
        ribbon_row2.addWidget(btn_insert_latex)

        ribbon_row2.addStretch()
        main_layout.addLayout(ribbon_row2)

        # Dataset Status Banner
        self.lbl_status = QLabel("No dataset loaded. Click 'Open Dataset...' to load Excel, TSV, or CSV data.")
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
        self.grid.currentCellChanged.connect(self._on_cell_selected)
        tbl_layout.addWidget(self.grid)

        # Column stats bar
        self.lbl_col_stats = QLabel("Select a column to inspect data type and statistical summary.")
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
        self.cb_chart_type.currentTextChanged.connect(self._on_plot_config_changed)
        form.addRow("📊 Chart Type:", self.cb_chart_type)

        self.cb_x_col = QComboBox()
        self.cb_x_col.currentTextChanged.connect(self._on_plot_config_changed)
        form.addRow("Columns (X-Axis):", self.cb_x_col)

        self.cb_y_col = QComboBox()
        self.cb_y_col.currentTextChanged.connect(self._on_plot_config_changed)
        form.addRow("Rows (Y-Measure):", self.cb_y_col)

        self.cb_color_col = QComboBox()
        self.cb_color_col.currentTextChanged.connect(self._on_plot_config_changed)
        form.addRow("Color / Breakdown:", self.cb_color_col)

        self.cb_agg = QComboBox()
        self.cb_agg.addItems(["Sum", "Mean", "Median", "Count", "Min", "Max"])
        self.cb_agg.currentTextChanged.connect(self._on_plot_config_changed)
        form.addRow("Aggregation:", self.cb_agg)

        self.cb_palette = QComboBox()
        self.cb_palette.addItems(["Tableau10", "Viridis", "Sunset", "Emerald", "Slate"])
        self.cb_palette.currentTextChanged.connect(self._on_plot_config_changed)
        form.addRow("Color Palette:", self.cb_palette)

        self.txt_title = QLineEdit("Dynamic Visual Analytics")
        self.txt_title.textChanged.connect(self._on_plot_config_changed)
        form.addRow("Chart Title:", self.txt_title)

        self.chk_grid = QCheckBox("Show Gridlines")
        self.chk_grid.setChecked(True)
        self.chk_grid.stateChanged.connect(self._on_plot_config_changed)
        form.addRow("", self.chk_grid)

        self.chk_labels = QCheckBox("Show Value Labels")
        self.chk_labels.setChecked(False)
        self.chk_labels.stateChanged.connect(self._on_plot_config_changed)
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
        splitter.addWidget(self.plot_preview)

        splitter.setSizes([300, 600])
        plot_layout.addWidget(splitter)
        self.tabs.addTab(self.tab_plot, "🎨 Tableau Plot Studio")

        # Tab 3: Advanced Mathematical Programming & Statistical Studio (R, Stata, Statistica, Excel, LP)
        self.tab_math = QWidget()
        math_layout = QVBoxLayout(self.tab_math)
        math_layout.setContentsMargins(4, 4, 4, 4)
        math_layout.setSpacing(6)

        # Top Control Ribbon for Math & Stats Studio (compact two-row layout to avoid overflow)
        math_ribbon_row1 = QHBoxLayout()
        math_ribbon_row1.setSpacing(6)

        lbl_mode = QLabel("<b>Analytics Engine:</b>")
        math_ribbon_row1.addWidget(lbl_mode)

        self.cb_math_preset = QComboBox()
        self.cb_math_preset.addItems([
            "R Linear Regression (lm: y ~ x1 + x2)",
            "Stata Robust OLS (regress y x, robust)",
            "Stata Summary Statistics (summarize, detail)",
            "R Welch Two-Sample t-test (t.test)",
            "R One-Way ANOVA (anova: group, measure)",
            "Statistica Six Sigma Process Capability (Cp, Cpk)",
            "Statistica Shewhart X-bar & R Control Chart",
            "Statistica Principal Component Analysis (PCA)",
            "Excel Financial Analysis (PMT & NPV)",
            "Linear Programming Simplex (Min c^T x s.t. Ax <= b)",
            "Matrix Equation Linear Solver (A x = b)",
            "Custom Mathematical Script (Python REPL)"
        ])
        self.cb_math_preset.currentTextChanged.connect(self._on_math_preset_changed)
        math_ribbon_row1.addWidget(self.cb_math_preset)

        btn_run_math = QPushButton("▶ Run Model")
        btn_run_math.setToolTip("Execute statistical analysis or mathematical model")
        btn_run_math.setStyleSheet("background-color: #059669; color: white; font-weight: bold; padding: 4px 10px; border-radius: 4px;")
        btn_run_math.clicked.connect(self._on_run_math_analytics)
        math_ribbon_row1.addWidget(btn_run_math)

        math_ribbon_row1.addStretch()
        math_layout.addLayout(math_ribbon_row1)

        math_ribbon_row2 = QHBoxLayout()
        math_ribbon_row2.setSpacing(6)

        btn_pin_math = QPushButton("📌 Pin Report")
        btn_pin_math.setToolTip("Save this statistical summary report to the Figures & Tables Shelf")
        btn_pin_math.setStyleSheet("background-color: #d97706; color: white; font-weight: bold; padding: 4px 10px; border-radius: 4px;")
        btn_pin_math.clicked.connect(self._on_pin_math_report_to_shelf)
        math_ribbon_row2.addWidget(btn_pin_math)

        btn_insert_math_latex = QPushButton("📄 Insert LaTeX")
        btn_insert_math_latex.clicked.connect(self._on_insert_math_latex)
        math_ribbon_row2.addWidget(btn_insert_math_latex)

        btn_insert_math_md = QPushButton("📋 Insert MD")
        btn_insert_math_md.clicked.connect(self._on_insert_math_md)
        math_ribbon_row2.addWidget(btn_insert_math_md)

        btn_insert_math_docx = QPushButton("📝 Insert Word")
        btn_insert_math_docx.clicked.connect(self._on_insert_math_docx)
        math_ribbon_row2.addWidget(btn_insert_math_docx)

        math_ribbon_row2.addStretch()
        math_layout.addLayout(math_ribbon_row2)

        # Splitter: Left Formula/Script Input, Right Formatted Statistical Output
        math_splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left Container: Script & Parameters
        left_box = QWidget()
        left_layout = QVBoxLayout(left_box)
        left_layout.setContentsMargins(0, 0, 0, 0)
        lbl_params = QLabel("<b>Model Formula & Parameters:</b>")
        left_layout.addWidget(lbl_params)

        self.txt_math_input = QTextEdit()
        self.txt_math_input.setFont(QFont("Consolas", 10))
        self.txt_math_input.setPlaceholderText("Enter formula or parameters (e.g., y ~ x1 + x2)...")
        left_layout.addWidget(self.txt_math_input)
        math_splitter.addWidget(left_box)

        # Right Container: Results Output
        right_box = QWidget()
        right_layout = QVBoxLayout(right_box)
        right_layout.setContentsMargins(0, 0, 0, 0)
        lbl_res = QLabel("<b>Statistical & Mathematical Output:</b>")
        right_layout.addWidget(lbl_res)

        self.txt_math_output = QTextEdit()
        self.txt_math_output.setReadOnly(True)
        self.txt_math_output.setFont(QFont("Consolas", 10))
        right_layout.addWidget(self.txt_math_output)
        math_splitter.addWidget(right_box)

        math_splitter.setSizes([350, 650])
        math_layout.addWidget(math_splitter)
        self.tabs.addTab(self.tab_math, "🧮 Math & Stats Studio")

        main_layout.addWidget(self.tabs)

    def _wrap_plot_html(self, svg: str) -> str:
        """Wraps an SVG figure with a theme-aware desk surround and clean paper card frame."""
        is_dark = getattr(self, "_is_dark_theme", True)
        if is_dark:
            body_bg = "#0f172a"
            frame_border = "#334155"
            shadow = "0 4px 12px rgba(0,0,0,0.45)"
        else:
            body_bg = "#f8fafc"
            frame_border = "#e2e8f0"
            shadow = "0 4px 6px -1px rgba(0,0,0,0.1)"
        return f"""
        <html>
        <body style="margin:0; padding:12px; background:{body_bg}; display:flex; align-items:center; justify-content:center;">
            <div style="background:#ffffff; border:1px solid {frame_border}; border-radius:8px; box-shadow:{shadow}; padding:10px;">
                {svg}
            </div>
        </body>
        </html>
        """

    def apply_theme(self, dark: bool) -> None:
        """Synchronizes Data Studio surfaces, stats bar, plot surround, and math console with Dark/Light mode."""
        self._is_dark_theme = bool(dark)
        if self._is_dark_theme:
            if hasattr(self, "lbl_status"):
                self.lbl_status.setStyleSheet("color: #94a3b8; font-size: 11px;")
            if hasattr(self, "lbl_col_stats"):
                self.lbl_col_stats.setStyleSheet(
                    "background-color: #1e293b; border: 1px solid #334155; padding: 4px 8px; "
                    "border-radius: 4px; color: #cbd5e1; font-size: 11px;"
                )
            if hasattr(self, "plot_preview"):
                self.plot_preview.setStyleSheet(
                    "background-color: #0f172a; border: 1px solid #334155; border-radius: 6px; color: #cbd5e1;"
                )
            if hasattr(self, "txt_math_output"):
                self.txt_math_output.setStyleSheet(
                    "background-color: #0f172a; color: #f8fafc; border: 1px solid #334155; border-radius: 4px;"
                )
        else:
            if hasattr(self, "lbl_status"):
                self.lbl_status.setStyleSheet("color: #64748b; font-size: 11px;")
            if hasattr(self, "lbl_col_stats"):
                self.lbl_col_stats.setStyleSheet(
                    "background-color: #f8fafc; border: 1px solid #e2e8f0; padding: 4px 8px; "
                    "border-radius: 4px; color: #475569; font-size: 11px;"
                )
            if hasattr(self, "plot_preview"):
                self.plot_preview.setStyleSheet(
                    "background-color: #f8fafc; border: 1px solid #cbd5e1; border-radius: 6px; color: #0f172a;"
                )
            if hasattr(self, "txt_math_output"):
                self.txt_math_output.setStyleSheet(
                    "background-color: #f8fafc; color: #0f172a; border: 1px solid #cbd5e1; border-radius: 4px;"
                )

        if getattr(self, "_last_rendered_svg", "") and hasattr(self, "plot_preview"):
            self.plot_preview.setHtml(self._wrap_plot_html(self._last_rendered_svg))

    def _mark_dirty(self):
        """Marks the Data Studio workspace dirty and notifies listeners unless restoring/populating."""
        if getattr(self, "_is_restoring", False) or getattr(self, "_is_populating", False):
            return
        self._is_dirty = True
        if hasattr(self, "data_modified"):
            self.data_modified.emit()

    def _on_plot_config_changed(self, *_args):
        """Handles interactive chart configuration edits."""
        self._render_current_plot()
        if not getattr(self, "_is_restoring", False) and not getattr(self, "_is_populating", False):
            self._mark_dirty()

    def _safe_combo_text(self, attr: str, default: str = "") -> str:
        widget = getattr(self, attr, None)
        if widget is not None and hasattr(widget, "currentText"):
            return str(widget.currentText())
        return default

    def _safe_line_text(self, attr: str, default: str = "") -> str:
        widget = getattr(self, attr, None)
        if widget is not None and hasattr(widget, "text"):
            return str(widget.text())
        return default

    def _safe_check_state(self, attr: str, default: bool = False) -> bool:
        widget = getattr(self, attr, None)
        if widget is not None and hasattr(widget, "isChecked"):
            return bool(widget.isChecked())
        return default

    def get_workspace_state(self) -> Dict[str, Any]:
        """Captures full serializable Data Studio state for project persistence."""
        plot_config = {
            "chart_type": self._safe_combo_text("cb_chart_type", "Bar Chart"),
            "x_col": self._safe_combo_text("cb_x_col", ""),
            "y_col": self._safe_combo_text("cb_y_col", "(None)"),
            "color_col": self._safe_combo_text("cb_color_col", "(None)"),
            "agg_func": self._safe_combo_text("cb_agg", "Sum"),
            "palette": self._safe_combo_text("cb_palette", "Tableau10"),
            "title": self._safe_line_text("txt_title", "Dynamic Visual Analytics"),
            "show_grid": self._safe_check_state("chk_grid", True),
            "show_labels": self._safe_check_state("chk_labels", False),
        }
        return {
            "schema_version": 1,
            "updated_at": time.time(),
            "current_file_path": self.current_file_path,
            "filter_text": self._safe_line_text("txt_search", ""),
            "dataset": self.dataset.to_dict() if self.dataset is not None else None,
            "plot_config": plot_config,
            "last_math_report": getattr(self, "_last_math_report", ""),
        }

    def _apply_plot_config(self, plot_cfg: Dict[str, Any]) -> None:
        combo_fields = (
            ("chart_type", "cb_chart_type"),
            ("x_col", "cb_x_col"),
            ("y_col", "cb_y_col"),
            ("color_col", "cb_color_col"),
            ("agg_func", "cb_agg"),
            ("palette", "cb_palette"),
        )
        for key, attr in combo_fields:
            val = plot_cfg.get(key)
            cb = getattr(self, attr, None)
            if cb is not None and isinstance(val, str) and val:
                cb.blockSignals(True)
                cb.setCurrentText(val)
                cb.blockSignals(False)

        title = plot_cfg.get("title")
        if isinstance(title, str) and hasattr(self, "txt_title"):
            self.txt_title.blockSignals(True)
            self.txt_title.setText(title)
            self.txt_title.blockSignals(False)

        show_grid = plot_cfg.get("show_grid")
        if isinstance(show_grid, bool) and hasattr(self, "chk_grid"):
            self.chk_grid.blockSignals(True)
            self.chk_grid.setChecked(show_grid)
            self.chk_grid.blockSignals(False)

        show_labels = plot_cfg.get("show_labels")
        if isinstance(show_labels, bool) and hasattr(self, "chk_labels"):
            self.chk_labels.blockSignals(True)
            self.chk_labels.setChecked(show_labels)
            self.chk_labels.blockSignals(False)

    def _reset_workspace_state(self) -> None:
        """Clears active dataset, grid, filter, plot preview, math output, and dirty state."""
        prev_restoring = getattr(self, "_is_restoring", False)
        self._is_restoring = True
        try:
            self.dataset = None
            self.current_file_path = None
            self._filtered_row_indices = []
            self._last_rendered_svg = ""
            self._last_math_report = ""
            self._is_dirty = False

            if hasattr(self, "grid"):
                self.grid.blockSignals(True)
                self.grid.clear()
                self.grid.setRowCount(0)
                self.grid.setColumnCount(0)
                self.grid.blockSignals(False)

            if hasattr(self, "txt_search"):
                self.txt_search.blockSignals(True)
                self.txt_search.setText("")
                self.txt_search.blockSignals(False)

            if hasattr(self, "cb_sheets"):
                self.cb_sheets.blockSignals(True)
                self.cb_sheets.clear()
                self.cb_sheets.blockSignals(False)
                self.cb_sheets.setVisible(False)
            if hasattr(self, "lbl_sheet"):
                self.lbl_sheet.setVisible(False)

            for cb_name in ("cb_x_col", "cb_y_col", "cb_color_col"):
                cb = getattr(self, cb_name, None)
                if cb is not None:
                    cb.blockSignals(True)
                    cb.clear()
                    cb.blockSignals(False)

            self._apply_plot_config({
                "chart_type": "Bar Chart",
                "agg_func": "Sum",
                "palette": "Tableau10",
                "title": "Dynamic Visual Analytics",
                "show_grid": True,
                "show_labels": False,
            })

            if hasattr(self, "plot_preview"):
                self.plot_preview.setHtml("")
            if hasattr(self, "txt_math_output"):
                self.txt_math_output.setPlainText("")
            if hasattr(self, "lbl_status"):
                self.lbl_status.setText("No dataset loaded. Click 'Open Dataset...' to load Excel, TSV, or CSV data.")
            if hasattr(self, "lbl_col_stats"):
                self.lbl_col_stats.setText("Select a column to inspect data type and statistical summary.")
        finally:
            self._is_restoring = prev_restoring

    def save_to_project(self, project_root: Optional[str] = None) -> Optional[str]:
        """
        Atomically persists the Data Studio workspace (`workspace.json` and human-readable
        `active_dataset.csv`) under `<project_root>/data_studio/`.
        """
        root = project_root or self.project_path or getattr(self.project, "root_dir", None)
        if not root:
            return None

        ds_dir = os.path.join(os.path.abspath(root), "data_studio")
        workspace_path = os.path.join(ds_dir, "workspace.json")
        csv_path = os.path.join(ds_dir, "active_dataset.csv")

        has_dataset = self.dataset is not None
        has_math = bool(getattr(self, "_last_math_report", "").strip())
        has_existing = os.path.exists(workspace_path)
        if not has_dataset and not has_math and not has_existing:
            self._is_dirty = False
            return None

        state = self.get_workspace_state()
        atomic_write(workspace_path, json.dumps(state, indent=2, ensure_ascii=False))

        if self.dataset is not None:
            TabularDataLoader.save_csv(self.dataset, csv_path)
        elif os.path.exists(csv_path):
            try:
                os.remove(csv_path)
            except OSError:
                pass

        self._is_dirty = False
        if self.dataset is not None and hasattr(self, "lbl_status"):
            self.lbl_status.setText(
                f"<b>{self.dataset.name}</b>: {self.dataset.row_count:,} rows × {self.dataset.col_count} columns | "
                f"Path: {self.current_file_path or 'Project Workspace'}"
            )
        return workspace_path

    def load_from_project(self, project_root: Optional[str] = None) -> bool:
        """
        Resets current state cleanly and restores Data Studio workspace from
        `<project_root>/data_studio/workspace.json` if present.
        """
        self._reset_workspace_state()

        root = project_root or self.project_path or getattr(self.project, "root_dir", None)
        if not root:
            return False

        workspace_path = os.path.join(os.path.abspath(root), "data_studio", "workspace.json")
        if not os.path.isfile(workspace_path):
            return False

        try:
            with open(workspace_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            logger.warning("Failed to read Data Studio workspace %s: %s", workspace_path, exc)
            self._is_dirty = False
            return False

        if not isinstance(data, dict):
            logger.warning("Malformed Data Studio workspace in %s: expected JSON object", workspace_path)
            self._is_dirty = False
            return False

        self._is_restoring = True
        try:
            saved_path = data.get("current_file_path")
            if saved_path is not None and not isinstance(saved_path, str):
                saved_path = None

            ds_payload = data.get("dataset")
            if isinstance(ds_payload, dict):
                ds = TabularDataset.from_dict(ds_payload)
                self.load_dataset(ds, file_path=saved_path)
            else:
                self.current_file_path = saved_path

            plot_cfg = data.get("plot_config")
            if isinstance(plot_cfg, dict):
                self._apply_plot_config(plot_cfg)

            filter_text = data.get("filter_text")
            if isinstance(filter_text, str):
                if hasattr(self, "txt_search"):
                    self.txt_search.blockSignals(True)
                    self.txt_search.setText(filter_text)
                    self.txt_search.blockSignals(False)
                if filter_text.strip() and self.dataset is not None:
                    self._on_search_filter(filter_text)

            last_report = data.get("last_math_report")
            if isinstance(last_report, str):
                self._last_math_report = last_report
                if hasattr(self, "txt_math_output"):
                    self.txt_math_output.setPlainText(last_report)

            if self.dataset is not None:
                self._render_current_plot()

            self._is_dirty = False
            return True
        except Exception as exc:
            logger.warning("Failed to restore Data Studio workspace from %s: %s", workspace_path, exc)
            self._reset_workspace_state()
            return False
        finally:
            self._is_restoring = False

    def set_project(self, project: Any):
        """Binds the active project and automatically loads its saved Data Studio workspace."""
        self.project = project
        self.project_path = getattr(project, "root_dir", None) if project is not None else None
        self.load_from_project()

    def sort_by_column(self, col_name: str, ascending: bool = True) -> bool:
        """Sorts the active dataset by column, refreshes views, and marks workspace modified."""
        if not self.dataset or col_name not in self.dataset.columns:
            return False
        self.dataset = self.dataset.sort_by(col_name, ascending=ascending)
        search_q = self.txt_search.text().strip() if hasattr(self, "txt_search") else ""
        if search_q:
            self._on_search_filter(search_q)
        else:
            self._populate_grid(self.dataset)
        self._render_current_plot()
        self._mark_dirty()
        return True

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

        if not getattr(self, "_is_restoring", False):
            self._mark_dirty()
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

    def _populate_grid(self, dataset: TabularDataset, row_indices: Optional[List[int]] = None):
        self._is_populating = True
        self._filtered_row_indices = (
            list(row_indices) if row_indices is not None else list(range(dataset.row_count))
        )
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

    def _map_grid_row_to_dataset(self, grid_row: int) -> int:
        """Maps a visible (possibly filtered) grid row index to the underlying dataset row index."""
        indices = getattr(self, "_filtered_row_indices", None)
        if indices is not None and 0 <= grid_row < len(indices):
            return indices[grid_row]
        return grid_row

    def _on_cell_changed(self, item):
        if getattr(self, '_is_populating', False) or not self.dataset:
            return
        grid_row = item.row()
        row = self._map_grid_row_to_dataset(grid_row)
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

        self._mark_dirty()
        self.lbl_status.setText(
            f"<b>{self.dataset.name}* (Unsaved Changes)</b>: {self.dataset.row_count:,} rows × {self.dataset.col_count} columns"
        )
        self._render_current_plot()

    def _on_add_row(self):
        if not self.dataset:
            return
        curr = self.grid.currentRow()
        insert_idx = (self._map_grid_row_to_dataset(curr) + 1) if curr >= 0 else self.dataset.row_count
        self.dataset.add_row(at_index=insert_idx)
        search_q = self.txt_search.text().strip() if hasattr(self, "txt_search") else ""
        if search_q:
            self._on_search_filter(search_q)
        else:
            self._populate_grid(self.dataset)
        self._mark_dirty()

    def _on_delete_row(self):
        if not self.dataset or self.dataset.row_count == 0:
            return
        curr = self.grid.currentRow()
        if curr >= 0:
            target_row = self._map_grid_row_to_dataset(curr)
            self.dataset.delete_row(target_row)
            search_q = self.txt_search.text().strip() if hasattr(self, "txt_search") else ""
            if search_q:
                self._on_search_filter(search_q)
            else:
                self._populate_grid(self.dataset)
            self._mark_dirty()

    def _on_add_column(self):
        if not self.dataset:
            return
        col_name, ok = QInputDialog.getText(self, "Add Column", "Enter column name:")
        if ok and col_name.strip():
            self.dataset.add_column(col_name.strip())
            self._populate_grid(self.dataset)
            self._update_shelves(self.dataset)
            self._mark_dirty()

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
                self._mark_dirty()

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
            if self.project_path or getattr(self.project, "root_dir", None):
                self.save_to_project()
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
        self._last_rendered_svg = svg
        self.plot_preview.setHtml(self._wrap_plot_html(svg))

    def _on_search_filter(self, query: str):
        if not self.dataset:
            return
        q = query.strip().lower()
        if not q:
            self._populate_grid(self.dataset)
            return

        matching_indices: List[int] = []
        filtered_rows: List[List[Any]] = []
        for idx, r in enumerate(self.dataset.rows):
            if any(q in str(v).lower() for v in r if v is not None):
                matching_indices.append(idx)
                filtered_rows.append(r)

        filtered = TabularDataset(f"{self.dataset.name} (Filtered)", self.dataset.columns, filtered_rows)
        self._populate_grid(filtered, row_indices=matching_indices)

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
        latex_fig = TableauPlotterEngine.to_latex_figure(f"figures/{filename}", caption, label, prefer_pdf=True)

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

    def _on_math_preset_changed(self):
        preset = self.cb_math_preset.currentText()
        cols = self.dataset.columns if self.dataset else ["Y", "X1", "X2"]
        num_cols = [c for c in cols if self.dataset and self.dataset.col_types.get(c) == "numeric"] or cols
        y_col = num_cols[-1] if num_cols else "Y"
        x_cols = num_cols[:-1] if len(num_cols) > 1 else num_cols

        if "R Linear Regression" in preset:
            self.txt_math_input.setText(f"{y_col} ~ {' + '.join(x_cols[:3])}")
        elif "Stata Robust OLS" in preset:
            self.txt_math_input.setText(f"{y_col} ~ {' + '.join(x_cols[:3])}")
        elif "Stata Summary Statistics" in preset:
            self.txt_math_input.setText(y_col)
        elif "R Welch Two-Sample t-test" in preset:
            self.txt_math_input.setText(f"x = {num_cols[0] if num_cols else 'X1'}\ny = {num_cols[1] if len(num_cols) > 1 else 'X2'}")
        elif "R One-Way ANOVA" in preset:
            self.txt_math_input.setText(f"group = {cols[0]}\nmeasure = {y_col}")
        elif "Statistica Six Sigma Process Capability" in preset:
            vals = self.dataset.get_numeric_values(y_col) if self.dataset else [10]
            m = sum(vals) / len(vals) if vals else 10.0
            self.txt_math_input.setText(f"variable = {y_col}\nUSL = {m + 3:.1f}\nLSL = {m - 3:.1f}")
        elif "Statistica Shewhart X-bar & R" in preset:
            self.txt_math_input.setText(f"variable = {y_col}\nsubgroup_size = 5")
        elif "Statistica Principal Component Analysis" in preset:
            self.txt_math_input.setText(f"variables = {', '.join(num_cols[:5])}")
        elif "Excel Financial Analysis" in preset:
            self.txt_math_input.setText("rate = 0.05 / 12\nnper = 360\npv = 250000\ncash_flows = [-250000, 15000, 20000, 30000, 45000, 60000]")
        elif "Linear Programming Simplex" in preset:
            self.txt_math_input.setText(
                "# Minimize: c^T x  subject to: A_ub x <= b_ub, x >= 0\n"
                "c = [-3.0, -2.0]\n"
                "A_ub = [[1.0, 1.0], [2.0, 1.0]]\n"
                "b_ub = [4.0, 5.0]"
            )
        elif "Matrix Equation Linear Solver" in preset:
            self.txt_math_input.setText(
                "# Solve A x = b\n"
                "A = [[4.0, 7.0], [2.0, 6.0]]\n"
                "b = [19.0, 14.0]"
            )
        elif "Custom Mathematical Script" in preset:
            self.txt_math_input.setText(
                "# Safe Literal / Arithmetic Calculator (arbitrary code execution disabled)\n"
                "# Enter either a numeric arithmetic expression (e.g., (12.5 + 7.5) / 4)\n"
                "# or JSON / key = literal parameters, or select a structured preset above.\n"
                "(12.5 + 7.5) / 4"
            )

    @staticmethod
    def _parse_safe_value(val_str: str) -> Any:
        """Parses a single parameter value safely via ast.literal_eval or bounded arithmetic (never eval/exec)."""
        s = val_str.strip()
        if not s:
            return ""
        try:
            return ast.literal_eval(s)
        except (ValueError, SyntaxError):
            pass
        try:
            return safe_eval_arithmetic(s)
        except (ValueError, ZeroDivisionError, OverflowError, SyntaxError):
            pass
        return s

    @classmethod
    def _parse_safe_params(cls, raw_input: str) -> Dict[str, Any]:
        """
        Safely parses JSON objects or line-oriented 'key = literal' assignments.
        Strictly rejects arbitrary code execution.
        """
        text = (raw_input or "").strip()
        if not text:
            return {}
        if text.startswith("{"):
            parsed = json.loads(text)
            if not isinstance(parsed, dict):
                raise ValueError("JSON parameter input must be an object mapping keys to values.")
            return parsed

        params: Dict[str, Any] = {}
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            key = k.strip()
            if key:
                params[key] = cls._parse_safe_value(v)
        return params

    def _on_run_math_analytics(self):
        preset = self.cb_math_preset.currentText()
        raw_input = self.txt_math_input.toPlainText().strip()
        report = ""

        try:
            if "R Linear Regression" in preset:
                if not self.dataset:
                    raise ValueError("No dataset loaded.")
                formula = raw_input or f"{self.dataset.columns[1]} ~ {self.dataset.columns[0]}"
                res = RLibrary.lm(formula, self.dataset)
                report = res.summary()

            elif "Stata Robust OLS" in preset:
                if not self.dataset:
                    raise ValueError("No dataset loaded.")
                formula = raw_input or f"{self.dataset.columns[1]} ~ {self.dataset.columns[0]}"
                res = StataEngine.regress_robust(formula, self.dataset)
                report = res.summary()

            elif "Stata Summary Statistics" in preset:
                if not self.dataset:
                    raise ValueError("No dataset loaded.")
                var_name = raw_input.strip() or self.dataset.columns[0]
                vals = self.dataset.get_numeric_values(var_name)
                s = StataEngine.summarize(vals, detail=True)
                report = (
                    f"================================================================================\n"
                    f"Stata Summary Statistics for: {var_name}\n"
                    f"================================================================================\n"
                    f"Obs: {s['obs']:,} | Mean: {s['mean']:.4f} | Std. Dev: {s['std_dev']:.4f} | Variance: {s['variance']:.4f}\n"
                    f"Skewness: {s['skewness']:.4f} | Kurtosis: {s['kurtosis']:.4f}\n"
                    f"--------------------------------------------------------------------------------\n"
                    f"Percentiles:  1%: {s['p1']:.2f}   5%: {s['p5']:.2f}  10%: {s['p10']:.2f}  25%: {s['p25']:.2f}\n"
                    f"             50% (Median): {s['p50']:.2f}   75%: {s['p75']:.2f}  90%: {s['p90']:.2f}  99%: {s['p99']:.2f}\n"
                    f"Smallest 4: {s['smallest']}\n"
                    f"Largest 4:  {s['largest']}\n"
                    f"================================================================================"
                )

            elif "R Welch Two-Sample t-test" in preset:
                if not self.dataset:
                    raise ValueError("No dataset loaded.")
                params = self._parse_safe_params(raw_input)
                col_x = str(params.get("x", self.dataset.columns[0]))
                col_y = str(params.get("y", self.dataset.columns[1] if len(self.dataset.columns) > 1 else self.dataset.columns[0]))
                vx = self.dataset.get_numeric_values(col_x)
                vy = self.dataset.get_numeric_values(col_y)
                tt = RLibrary.t_test(vx, vy)
                report = (
                    f"================================================================================\n"
                    f"R Welch Two-Sample t-test: '{col_x}' vs '{col_y}'\n"
                    f"================================================================================\n"
                    f"t = {tt['t_statistic']:.4f}, df = {tt['df']:.2f}, p-value = {tt['p_value']:.4e}\n"
                    f"Mean of x ({col_x}): {tt['mean_x']:.4f}\n"
                    f"Mean of y ({col_y}): {tt['mean_y']:.4f}\n"
                    f"Mean difference:    {tt['mean_difference']:.4f}\n"
                    f"Conclusion: {'Statistically significant (p < 0.05)' if tt['p_value'] < 0.05 else 'Not statistically significant (p >= 0.05)'}\n"
                    f"================================================================================"
                )

            elif "R One-Way ANOVA" in preset:
                params = self._parse_safe_params(raw_input)
                if "groups" in params and isinstance(params["groups"], (list, tuple)):
                    group_lists = [list(g) for g in params["groups"]]
                    title_desc = f"{len(group_lists)} literal groups"
                else:
                    if not self.dataset:
                        raise ValueError("No dataset loaded (or supply literal 'groups = [[...], [...]]').")
                    grp_col = str(params.get("group", self.dataset.columns[0]))
                    meas_col = str(params.get("measure", self.dataset.columns[-1]))
                    if grp_col not in self.dataset.columns or meas_col not in self.dataset.columns:
                        raise ValueError(f"Columns '{grp_col}' and/or '{meas_col}' not found in dataset.")
                    g_idx = self.dataset.columns.index(grp_col)
                    m_idx = self.dataset.columns.index(meas_col)
                    grouped: Dict[str, List[float]] = {}
                    for r in self.dataset.rows:
                        if g_idx < len(r) and m_idx < len(r) and r[g_idx] is not None and r[m_idx] is not None:
                            if isinstance(r[m_idx], bool):
                                continue
                            try:
                                fv = float(str(r[m_idx]).replace(",", "").strip())
                                if math.isfinite(fv):
                                    grouped.setdefault(str(r[g_idx]), []).append(fv)
                            except (ValueError, TypeError):
                                continue
                    group_lists = [vals for vals in grouped.values() if vals]
                    title_desc = f"'{meas_col}' by '{grp_col}' ({len(group_lists)} groups)"

                anova = RLibrary.aov(*group_lists)
                report = (
                    f"================================================================================\n"
                    f"R One-Way ANOVA: {title_desc}\n"
                    f"================================================================================\n"
                    f"Between Groups: SS = {anova['ss_between']:.4f}, df = {anova['df_between']}, MS = {anova['ms_between']:.4f}\n"
                    f"Within Groups:  SS = {anova['ss_within']:.4f}, df = {anova['df_within']}, MS = {anova['ms_within']:.4f}\n"
                    f"F-statistic = {anova['f_statistic']:.4f}, p-value = {anova['p_value']:.4e}\n"
                    f"Conclusion: {'Statistically significant group difference (p < 0.05)' if anova['p_value'] < 0.05 else 'No statistically significant group difference (p >= 0.05)'}\n"
                    f"================================================================================"
                )

            elif "Statistica Six Sigma Process Capability" in preset:
                if not self.dataset:
                    raise ValueError("No dataset loaded.")
                params = self._parse_safe_params(raw_input)
                var_name = str(params.get("variable", self.dataset.columns[0]))
                usl = float(params.get("USL", 100))
                lsl = float(params.get("LSL", 0))
                vals = self.dataset.get_numeric_values(var_name)
                cap = StatisticaEngine.process_capability(vals, usl=usl, lsl=lsl)
                report = (
                    f"================================================================================\n"
                    f"Statistica Six Sigma Process Capability: {var_name}\n"
                    f"================================================================================\n"
                    f"Specifications: LSL = {cap['LSL']:.2f}, USL = {cap['USL']:.2f}\n"
                    f"Process Mean:   {cap['mean']:.4f}, Process Sigma: {cap['sigma']:.4f} (n = {cap['n']})\n"
                    f"--------------------------------------------------------------------------------\n"
                    f"Cp:   {cap['Cp']:.4f}  (Potential capability)\n"
                    f"Cpk:  {cap['Cpk']:.4f}  (Actual capability)\n"
                    f"Cpu:  {cap['Cpu']:.4f}, Cpl: {cap['Cpl']:.4f}\n"
                    f"Expected Non-Conformance: {cap['PPM_defective']:.1f} PPM (Parts Per Million)\n"
                    f"Quality Status: {'World Class (Cpk >= 1.67)' if cap['Cpk'] >= 1.67 else 'Acceptable (Cpk >= 1.33)' if cap['Cpk'] >= 1.33 else 'Marginal / Inadequate (Cpk < 1.33)'}\n"
                    f"================================================================================"
                )

            elif "Statistica Shewhart X-bar & R" in preset:
                if not self.dataset:
                    raise ValueError("No dataset loaded.")
                params = self._parse_safe_params(raw_input)
                var_name = str(params.get("variable", self.dataset.columns[0]))
                sz = int(params.get("subgroup_size", 5))
                vals = self.dataset.get_numeric_values(var_name)
                spc = StatisticaEngine.xbar_r_chart(vals, subgroup_size=sz)
                report = (
                    f"================================================================================\n"
                    f"Statistica Statistical Quality Control (SQC): X-bar & R Chart for {var_name}\n"
                    f"================================================================================\n"
                    f"Subgroups: {spc['num_subgroups']} (size = {spc['subgroup_size']})\n"
                    f"X-bar Chart Limits:  UCL = {spc['xbar_ucl']:.4f} | Center Line (X̄̄) = {spc['x_double_bar']:.4f} | LCL = {spc['xbar_lcl']:.4f}\n"
                    f"R Chart Limits:      UCL = {spc['r_ucl']:.4f} | Center Line (R̄) = {spc['r_bar']:.4f} | LCL = {spc['r_lcl']:.4f}\n"
                    f"Out of Control (X-bar): {len(spc['out_of_control_xbar'])} points {spc['out_of_control_xbar']}\n"
                    f"Out of Control (R):     {len(spc['out_of_control_r'])} points {spc['out_of_control_r']}\n"
                    f"Process State: {'In Statistical Control' if not spc['out_of_control_xbar'] and not spc['out_of_control_r'] else 'Out of Statistical Control (Special Causes Detected)'}\n"
                    f"================================================================================"
                )

            elif "Statistica Principal Component Analysis" in preset:
                if not self.dataset:
                    raise ValueError("No dataset loaded.")
                params = self._parse_safe_params(raw_input)
                raw_vars = params.get("variables", ", ".join(self.dataset.columns[:4]))
                if isinstance(raw_vars, (list, tuple)):
                    chosen = [str(v).strip() for v in raw_vars if str(v).strip() in self.dataset.columns]
                else:
                    chosen = [v.strip() for v in str(raw_vars).split(",") if v.strip() in self.dataset.columns]
                matrix = [[float(r[self.dataset.columns.index(c)]) for c in chosen] for r in self.dataset.rows]
                pca_res = StatisticaEngine.pca(matrix, var_names=chosen)
                report_lines = [
                    "================================================================================",
                    f"Statistica Principal Component Analysis (PCA): {len(chosen)} Variables",
                    "================================================================================",
                    f"{'Component':<12} {'Eigenvalue':>12} {'% Variance':>14} {'Cumulative %':>14}",
                    "--------------------------------------------------------------------------------"
                ]
                for idx, ev in enumerate(pca_res['eigenvalues']):
                    report_lines.append(
                        f"PC{idx+1:<10} {ev:>12.4f} {pca_res['variance_explained'][idx]*100:>13.2f}% {pca_res['cumulative_variance'][idx]*100:>13.2f}%"
                    )
                report_lines.append("--------------------------------------------------------------------------------")
                report_lines.append("Factor Loadings:")
                for r_idx, v_name in enumerate(chosen):
                    loads = "  ".join(f"{pca_res['loadings'][r_idx][c]:>8.4f}" for c in range(min(4, len(chosen))))
                    report_lines.append(f"{v_name:<16} {loads}")
                report_lines.append("================================================================================")
                report = "\n".join(report_lines)

            elif "Excel Financial Analysis" in preset:
                params = self._parse_safe_params(raw_input)
                rate = float(params.get("rate", 0.05 / 12))
                discount_rate = float(params.get("discount_rate", rate))
                nper = int(params.get("nper", 360))
                pv = float(params.get("pv", 250000))
                cfs = params.get("cash_flows", [-250000, 15000, 20000, 30000, 45000, 60000])
                if not isinstance(cfs, (list, tuple)) or not cfs:
                    raise ValueError("cash_flows must be a non-empty list of numbers.")
                cfs_num = [float(x) for x in cfs]
                pmt = ExcelEngine.PMT(rate, nper, pv)
                npv = cfs_num[0] + sum(val / ((1.0 + discount_rate) ** t) for t, val in enumerate(cfs_num[1:], 1))
                irr = ExcelEngine.IRR(cfs_num)
                report = (
                    f"================================================================================\n"
                    f"Excel Financial Modeling & Valuation Analysis\n"
                    f"================================================================================\n"
                    f"Loan Payment (PMT):        ${abs(pmt):,.2f} per period (Rate={rate*100:.2f}%, nper={nper})\n"
                    f"Total Loan Cost:           ${abs(pmt)*nper:,.2f} (Total Interest = ${abs(pmt)*nper - pv:,.2f})\n"
                    f"--------------------------------------------------------------------------------\n"
                    f"Cash Flows:                {cfs_num}\n"
                    f"Net Present Value (NPV):   ${npv:,.2f} (Discount Rate = {discount_rate*100:.2f}%)\n"
                    f"Internal Rate of Return:   {irr*100:.2f}%\n"
                    f"Decision Rule:             {'Accept Project (NPV > 0 and IRR > Discount Rate)' if npv > 0 else 'Reject Project (NPV <= 0)'}\n"
                    f"================================================================================"
                )

            elif "Linear Programming Simplex" in preset:
                params = self._parse_safe_params(raw_input)
                c = params.get("c", [-3.0, -2.0])
                a_ub = params.get("A_ub", params.get("a_ub", [[1.0, 1.0], [2.0, 1.0]]))
                b_ub = params.get("b_ub", [4.0, 5.0])
                a_eq = params.get("A_eq", params.get("a_eq"))
                b_eq = params.get("b_eq")
                maximize = bool(params.get("maximize", False))
                sol = SimplexLPSolver.solve(
                    c=c, a_ub=a_ub, b_ub=b_ub, a_eq=a_eq, b_eq=b_eq, maximize=maximize
                )
                report = (
                    f"================================================================================\n"
                    f"Linear Programming Solution (Primal Two-Phase Simplex)\n"
                    f"================================================================================\n"
                    f"Optimization Status:  {sol.status}\n"
                    f"Iterations:           {sol.iterations}\n"
                    f"Optimal Objective:    {sol.fun:.6f}\n"
                    f"Optimal Variables:    {', '.join(f'x_{i+1} = {val:.6f}' for i, val in enumerate(sol.x))}\n"
                    f"Slack Variables:      {', '.join(f's_{i+1} = {val:.6f}' for i, val in enumerate(sol.slack))}\n"
                    f"Shadow Prices (Dual): {', '.join(f'y_{i+1} = {val:.6f}' for i, val in enumerate(sol.shadow_prices))}\n"
                    f"================================================================================"
                )

            elif "Matrix Equation Linear Solver" in preset:
                params = self._parse_safe_params(raw_input)
                A = params.get("A", [[4.0, 7.0], [2.0, 6.0]])
                b = params.get("b", [19.0, 14.0])
                x = MatrixEngine.solve_linear_system(A, b)
                det = MatrixEngine.determinant(A)
                inv = MatrixEngine.inverse(A)
                report = (
                    f"================================================================================\n"
                    f"Linear System Solution (A x = b)\n"
                    f"================================================================================\n"
                    f"Solution Vector x:   {', '.join(f'x_{i+1} = {val:.6f}' for i, val in enumerate(x))}\n"
                    f"Determinant det(A):  {det:.6f}\n"
                    f"Matrix Inverse A^-1: {inv}\n"
                    f"================================================================================"
                )

            else:
                # Safe mode: NEVER execute arbitrary Python code. Support literal arithmetic or JSON/key-value inspection.
                cleaned_lines = [
                    ln.strip() for ln in raw_input.splitlines()
                    if ln.strip() and not ln.strip().startswith("#")
                ]
                expr_candidate = " ".join(cleaned_lines)
                if not expr_candidate:
                    report = (
                        "Safe Mode: Arbitrary Python code execution is disabled.\n"
                        "Enter a numeric arithmetic expression (e.g., (12.5 + 7.5) / 4), "
                        "a JSON / key=literal block, or choose one of the built-in statistical presets above."
                    )
                else:
                    try:
                        val = safe_eval_arithmetic(expr_candidate)
                        report = (
                            "================================================================================\n"
                            "Safe Arithmetic Expression Result\n"
                            "================================================================================\n"
                            f"Expression: {expr_candidate}\n"
                            f"Result:     {val}\n"
                            "================================================================================"
                        )
                    except (ValueError, ZeroDivisionError, OverflowError, SyntaxError):
                        try:
                            parsed = self._parse_safe_params(raw_input)
                            if parsed:
                                report = (
                                    "================================================================================\n"
                                    "Safe Parameter Inspection (Arbitrary Code Execution Disabled)\n"
                                    "================================================================================\n"
                                    f"Parsed literal parameters: {json.dumps(parsed, indent=2, default=str)}\n"
                                    "Select a structured preset (R, Stata, Statistica, Excel, Simplex, Matrix) "
                                    "or run external reproducible Python/R/Quarto scripts outside the UI.\n"
                                    "================================================================================"
                                )
                            else:
                                report = (
                                    "Safe Mode: Arbitrary Python code execution is disabled for security.\n"
                                    "Use a structured preset above, a pure arithmetic expression (+, -, *, /), "
                                    "or JSON/key=literal inputs."
                                )
                        except Exception:
                            report = (
                                "Safe Mode: Arbitrary Python code execution is disabled for security.\n"
                                "Use a structured preset above, a pure arithmetic expression (+, -, *, /), "
                                "or JSON/key=literal inputs."
                            )

        except Exception as e:
            report = f"❌ Execution Error: {str(e)}"

        self._last_math_report = report
        self.txt_math_output.setPlainText(report)
        self._mark_dirty()

    def _on_pin_math_report_to_shelf(self):
        if not self._last_math_report:
            return
        from .asset_shelf import ShelfAsset
        preset = self.cb_math_preset.currentText().split("(")[0].strip()
        asset_id = f"stat_report_{str(uuid.uuid4())[:6]}"
        latex_verbatim = (
            f"\\begin{{table}}[htbp]\n  \\centering\n  \\caption{{{preset} Statistical Report}}\n"
            f"  \\label{{tab:{asset_id}}}\n"
            f"\\begin{{verbatim}}\n{self._last_math_report}\n\\end{{verbatim}}\n\\end{{table}}"
        )
        asset = ShelfAsset(
            id=asset_id,
            title=f"Statistical Report: {preset}",
            caption=f"Analysis report ({preset})",
            label=f"tab:{asset_id}",
            asset_type="table_latex",
            file_path="",
            content=latex_verbatim,
            created_at=time.time()
        )
        self.pin_to_shelf_requested.emit(asset)
        if hasattr(self, "isVisible") and self.isVisible():
            try:
                QMessageBox.information(self, "Asset Shelf", f"Pinned '{preset}' statistical report to Figures & Tables Shelf!")
            except Exception:
                pass

    def _on_insert_math_latex(self):
        if not self._last_math_report:
            return
        code = f"\n\\begin{{verbatim}}\n{self._last_math_report}\n\\end{{verbatim}}\n"
        self.insert_latex_requested.emit(code)

    def _on_insert_math_md(self):
        if not self._last_math_report:
            return
        code = f"\n```text\n{self._last_math_report}\n```\n"
        self.insert_markdown_requested.emit(code)

    def _on_insert_math_docx(self):
        if not self._last_math_report:
            return
        code = f"\n```text\n{self._last_math_report}\n```\n"
        self.insert_docx_requested.emit(code)
