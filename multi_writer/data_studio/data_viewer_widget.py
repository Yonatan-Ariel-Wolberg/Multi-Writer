"""
Multi-Writer — Data Studio Interactive GUI Workspace Widget
======================================================================
Module:       multi_writer.data_studio.data_viewer_widget
Layer:        Data Studio
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib; optional PySide6 / PyQt6 via ui.qt_compat;
              optional external Rscript binary for opt-in R script execution

Purpose:
    Implements ``DataStudioWidget``, the central 7-tab interactive workspace
    combining a spreadsheet grid editor, Tableau-style SVG visual analytics
    builder, statistical/mathematical programming console (R/Stata/Statistica/
    Biostats/Excel/LP), multi-sheet Calc workbook, reactive KPI dashboard,
    KNIME DAG pipeline runner, and opt-in isolated Python/R script runner.
    Integrates directly with Markdown, LaTeX, Word (.docx), and the Asset Shelf.

Key Invariants & Design Notes:
    - Qt compatibility flows exclusively through ``ui.qt_compat`` (zero direct
      ``PyQt6`` imports) with full ``_DummyWidget`` headless shims so tests and
      non-GUI workflows can instantiate and exercise all tabs without a display.
    - Filtered-row edits map visible grid rows back to canonical dataset indices
      via ``_filtered_row_indices`` and ``_map_grid_row_to_dataset`` so editing,
      inserting, or deleting rows under an active search query mutates the exact
      backing row without index corruption.
    - Zero ``eval()``/``exec()``: Math/Stats parameters use ``ast.literal_eval``
      and ``safe_eval_arithmetic``; local Python/R execution is opt-in only,
      runs in an isolated ``tempfile`` directory via ``subprocess.run``, and
      never executes untrusted code in-process.
    - Re-entrancy flags (``_is_populating``, ``_is_restoring``) and Qt
      ``blockSignals`` prevent spurious dirty-state flips and recursive redraws
      during programmatic grid updates and project workspace restoration.
    - Supports Light, Dark, and Book Sepia (#faf4e6 / #f5eedf) themes via
      ``get_theme_tokens()``, renders inline SVG/dashboards through
      ``QWebEngineView`` or ``QtSvg`` instead of stripping shapes in
      ``QTextBrowser``, and executes local Python/R scripts on a cancellable
      air-gapped ``QThread`` worker with automatic ``TemporaryDirectory`` cleanup.
"""

import os
import ast
import html as html_lib
import importlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from typing import Optional, List, Dict, Any
from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write
from ..ui.theme import get_theme_tokens, normalize_theme_mode
from .dataset import TabularDataset, TabularDataLoader, ColumnMetadata, safe_eval_arithmetic
from .table_exporter import TableExporter, TableFormatSpec
from .plotter import (
    JOURNAL_WIDTH_PRESETS_MM,
    PlotConfig,
    TableauPlotterEngine,
    resolve_panel_grid,
)
from .publication_plotter import (
    AnnotationSpec,
    PanelSpec,
    PublicationPlotConfig,
    PublicationPlotterEngine,
    ReferenceLineSpec,
    format_figure_caption_markup,
)
from .story_analytics import StoryAnalyticsExtractor
from .stat_engine import (
    RLibrary,
    StataEngine,
    StatisticaEngine,
    ExcelEngine,
    StatDistributions,
    BiostatsEngine,
)
from .calc_workbook import CalcWorkbook, CalcSheet
from .dashboard_engine import ReactiveDashboard
from .sql_studio import OfflineSqlEngine, SqlStudioPanel
from .xlsx_export import XlsxExporter
from .knime_pipeline import (
    KnimePipeline,
    CSVReaderNode,
    RowFilterNode,
    ColumnFilterNode,
    NormalizerNode,
    GroupByAggregatorNode,
    MissingValueHandlerNode,
    DuplicateRemoverNode,
)

logger = get_logger("data_studio.data_viewer_widget")

from ..ui.qt_compat import (
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    WEBENGINE_AVAILABLE,
    QT_BINDING,
    QtWidgets,
    QtCore,
    QtGui,
    QtWebEngineWidgets,
    QtWebEngineCore,
    Signal,
    pyqtSignal,
    can_use_webengine,
)


def _load_qt_svg_classes():
    """Dynamically probe QtSvg / QtSvgWidgets for the active Qt6 binding without hard dependency."""
    if not QT_AVAILABLE:
        return None, None
    prefixes = [QT_BINDING] if QT_BINDING in ("PySide6", "PyQt6") else ["PySide6", "PyQt6"]
    svg_renderer = None
    svg_widget = None
    for prefix in prefixes:
        if svg_renderer is None:
            try:
                mod_svg = importlib.import_module(f"{prefix}.QtSvg")
                svg_renderer = getattr(mod_svg, "QSvgRenderer", None)
            except ImportError as exc:
                log_suppressed(logger, f"{prefix}.QtSvg unavailable", exc)
        if svg_widget is None:
            try:
                mod_svgw = importlib.import_module(f"{prefix}.QtSvgWidgets")
                svg_widget = getattr(mod_svgw, "QSvgWidget", None)
            except ImportError as exc:
                log_suppressed(logger, f"{prefix}.QtSvgWidgets unavailable", exc)
    return svg_renderer, svg_widget


QSvgRenderer, QSvgWidget = _load_qt_svg_classes()
QWebEngineView = (
    QtWebEngineWidgets.QWebEngineView
    if (WEBENGINE_AVAILABLE and QtWebEngineWidgets is not None)
    else None
)
QWebEngineSettings = (
    QtWebEngineCore.QWebEngineSettings
    if (WEBENGINE_AVAILABLE and QtWebEngineCore is not None)
    else None
)

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None and QtGui is not None:
    QWidget = QtWidgets.QWidget
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QLabel = QtWidgets.QLabel
    QPushButton = QtWidgets.QPushButton
    QTableWidget = QtWidgets.QTableWidget
    QTableWidgetItem = QtWidgets.QTableWidgetItem
    QListWidget = QtWidgets.QListWidget
    QComboBox = QtWidgets.QComboBox
    QLineEdit = QtWidgets.QLineEdit
    QSplitter = QtWidgets.QSplitter
    QTabWidget = QtWidgets.QTabWidget
    QFileDialog = QtWidgets.QFileDialog
    QMessageBox = QtWidgets.QMessageBox
    QCheckBox = QtWidgets.QCheckBox
    QGroupBox = QtWidgets.QGroupBox
    QFormLayout = QtWidgets.QFormLayout
    QTextBrowser = QtWidgets.QTextBrowser
    QTextEdit = QtWidgets.QTextEdit
    QHeaderView = QtWidgets.QHeaderView
    QInputDialog = QtWidgets.QInputDialog
    QScrollArea = QtWidgets.QScrollArea
    QStackedLayout = QtWidgets.QStackedLayout
    Qt = QtCore.Qt
    QThread = QtCore.QThread
    QByteArray = QtCore.QByteArray
    QMimeData = QtCore.QMimeData
    QFont = QtGui.QFont
    QColor = QtGui.QColor
    QPixmap = QtGui.QPixmap
    QPainter = QtGui.QPainter
    QDrag = QtGui.QDrag
else:
    # Headless Qt compatibility shims: mirror signal-blocking, cell storage, and
    # combo/tab state so CI tests and non-GUI scripts can instantiate and exercise
    # DataStudioWidget without PySide6/PyQt6 or an active X11/Wayland display.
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
            self._enabled = True
        def __getattr__(self, name):
            if name.startswith("_"):
                raise AttributeError(name)
            if name.endswith("Changed") or name in ("clicked", "currentTextChanged", "returnPressed"):
                if name not in self._signals:
                    self._signals[name] = pyqtSignal()
                return self._signals[name]
            return lambda *a, **k: self
        def setEnabled(self, enabled): self._enabled = bool(enabled)
        def isEnabled(self): return bool(self._enabled)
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
        def setPlainText(self, text, *a, **k):
            new_val = str(text)
            changed = (new_val != self._current_text)
            self._current_text = new_val
            if changed and not self._signals_blocked and "textChanged" in self._signals:
                self._signals["textChanged"].emit()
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
        def addTab(self, widget, label="", *a, **k):
            if not hasattr(self, "_tabs"):
                self._tabs = []
            self._tabs.append((widget, str(label)))
        def tabText(self, idx):
            tabs = getattr(self, "_tabs", [])
            return tabs[idx][1] if 0 <= idx < len(tabs) else ""
        def tabCount(self):
            return len(getattr(self, "_tabs", []))
        def setCurrentIndex(self, idx, *a):
            self._current_index = int(idx)
        def setCurrentWidget(self, widget):
            tabs = getattr(self, "_tabs", [])
            for idx, (w, _lbl) in enumerate(tabs):
                if w is widget:
                    self._current_index = idx
                    return
        def currentIndex(self):
            return getattr(self, "_current_index", 0)
        def widget(self, idx):
            tabs = getattr(self, "_tabs", [])
            return tabs[idx][0] if 0 <= idx < len(tabs) else None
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

    class _DummyListItem:
        def __init__(self, text: str = ""):
            self._text = str(text)
            self._data = {}
        def text(self) -> str:
            return self._text
        def setData(self, role, value):
            self._data[role] = value
        def data(self, role):
            return self._data.get(role)

    class QListWidget(_DummyWidget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._current_row = -1
            self._item_objs = []
        def clear(self):
            super().clear()
            self._current_row = -1
            self._item_objs.clear()
        def addItem(self, item, *a, **k):
            if isinstance(item, _DummyListItem):
                self._item_objs.append(item)
                self._items.append(item.text())
            else:
                txt = item.text() if hasattr(item, "text") else str(item)
                self._item_objs.append(_DummyListItem(txt))
                self._items.append(txt)
        def item(self, row, col=None):
            if 0 <= int(row) < len(self._item_objs):
                return self._item_objs[int(row)]
            return None
        def currentItem(self):
            return self.item(self._current_row)
        def currentRow(self):
            return self._current_row
        def setCurrentRow(self, row):
            r = int(row)
            if -1 <= r < len(self._items):
                changed = (r != self._current_row)
                self._current_row = r
                if changed and not self._signals_blocked and "currentRowChanged" in self._signals:
                    self._signals["currentRowChanged"].emit(r)

    class QTabWidget(_DummyWidget):
        def count(self):
            return len(getattr(self, "_tabs", []))

    QComboBox = _DummyWidget
    QLineEdit = _DummyWidget
    QSplitter = _DummyWidget
    QFileDialog = _DummyWidget
    QMimeData = None
    QDrag = None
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
    QScrollArea = _DummyWidget
    QStackedLayout = _DummyWidget
    QThread = object
    QByteArray = bytes
    QPixmap = None
    QPainter = None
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


_SVG_FRAGMENT_RE = re.compile(r"<svg\b[^>]*>.*?</svg>", flags=re.DOTALL | re.IGNORECASE)


def _extract_svg_fragment(markup: str) -> str:
    """Extracts the first `<svg>...</svg>` element from wrapped HTML or raw SVG markup."""
    if not markup:
        return ""
    m = _SVG_FRAGMENT_RE.search(markup)
    return m.group(0) if m else ""


def _build_airgap_script_env(mpl_dir: str) -> Dict[str, str]:
    """Constructs an air-gapped environment dictionary blocking proxy/network egress and GUI backends."""
    env = os.environ.copy()
    env["NO_PROXY"] = "*"
    env["no_proxy"] = "*"
    for proxy_var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        env[proxy_var] = ""
    env["MPLBACKEND"] = "Agg"
    env["MPLCONFIGDIR"] = mpl_dir
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _execute_local_script_core(
    script_src: str,
    *,
    is_r: bool,
    dataset: Optional[TabularDataset],
    project_path: Optional[str],
    timeout: int = 15,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """
    Executes an opt-in Python/R script inside a self-cleaning TemporaryDirectory with air-gap env
    and cooperative cancellation, collecting generated SVG/PNG figures before cleanup.
    """
    from .asset_shelf import ShelfAsset

    if is_r:
        rscript_bin = shutil.which("Rscript")
        if not rscript_bin:
            return {
                "executed": False,
                "blocked": False,
                "cancelled": False,
                "returncode": -1,
                "stdout": "",
                "stderr": "Rscript binary not found on PATH.",
                "pinned_assets": [],
            }

    with tempfile.TemporaryDirectory(prefix="mw_ds_runner_") as run_dir:
        if dataset is not None:
            TabularDataLoader.save_csv(dataset, os.path.join(run_dir, "dataset.csv"))

        mpl_dir = os.path.join(run_dir, ".mplconfig")
        os.makedirs(mpl_dir, exist_ok=True)
        env = _build_airgap_script_env(mpl_dir)

        if is_r:
            script_path = os.path.join(run_dir, "analysis.R")
            atomic_write(script_path, script_src + "\n")
            cmd = [rscript_bin, "--vanilla", script_path]
        else:
            script_path = os.path.join(run_dir, "analysis.py")
            atomic_write(script_path, script_src + "\n")
            cmd = [sys.executable, script_path]

        proc = None
        cancelled = False
        rc, stdout, stderr = -1, "", ""
        deadline = time.monotonic() + max(1, int(timeout))
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=run_dir,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    try:
                        proc.terminate()
                        proc.wait(timeout=1.5)
                    except Exception as term_exc:
                        log_suppressed(logger, "Script terminate failed; escalating to kill", term_exc)
                        try:
                            proc.kill()
                        except Exception as kill_exc:
                            log_suppressed(logger, "Script kill failed", kill_exc)
                    rc, stdout, stderr = -1, "", "Script execution cancelled by user."
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    try:
                        proc.kill()
                    except Exception as kill_exc:
                        log_suppressed(logger, "Timed-out script kill failed", kill_exc)
                    stdout_p, stderr_p = proc.communicate()
                    rc, stdout, stderr = -1, stdout_p or "", f"Script timed out after {timeout}s.\n{stderr_p or ''}".strip()
                    break
                try:
                    stdout_p, stderr_p = proc.communicate(timeout=min(0.15, remaining))
                    rc, stdout, stderr = proc.returncode, stdout_p or "", stderr_p or ""
                    break
                except subprocess.TimeoutExpired:
                    continue
        except Exception as exc:
            log_suppressed(logger, "Local script subprocess execution failed", exc)
            rc, stdout, stderr = -1, "", f"Execution error: {exc}"

        pinned_assets: List[ShelfAsset] = []
        if not cancelled:
            for fname in sorted(os.listdir(run_dir)):
                low = fname.lower()
                if not (low.endswith(".svg") or low.endswith(".png")):
                    continue
                fpath = os.path.join(run_dir, fname)
                if not os.path.isfile(fpath):
                    continue
                asset_id = f"script_{os.path.splitext(fname)[0]}_{uuid.uuid4().hex[:6]}"
                asset_type = "figure_svg" if low.endswith(".svg") else "figure_png"
                content = ""
                if asset_type == "figure_svg":
                    try:
                        with open(fpath, "r", encoding="utf-8", errors="replace") as fh:
                            content = fh.read()
                    except OSError as read_exc:
                        log_suppressed(logger, f"Failed reading generated SVG {fpath}", read_exc)
                        content = ""

                dest_rel = f"figures/{fname}"
                if project_path:
                    fig_dir = os.path.join(project_path, "figures")
                    os.makedirs(fig_dir, exist_ok=True)
                    dest_full = os.path.join(fig_dir, f"{asset_id}{os.path.splitext(fname)[1]}")
                    shutil.copy2(fpath, dest_full)
                    dest_rel = f"figures/{os.path.basename(dest_full)}"

                asset = ShelfAsset(
                    id=asset_id,
                    title=f"Script Output: {fname}",
                    caption=f"Generated by local {'R' if is_r else 'Python'} runner ({fname})",
                    label=f"fig:{os.path.splitext(fname)[0]}",
                    asset_type=asset_type,
                    file_path=dest_rel,
                    content=content,
                    created_at=time.time(),
                )
                pinned_assets.append(asset)

        return {
            "executed": not cancelled,
            "blocked": False,
            "cancelled": cancelled,
            "returncode": rc,
            "stdout": stdout,
            "stderr": stderr,
            "pinned_assets": pinned_assets,
        }


if PYQT_AVAILABLE:

    class _LocalScriptWorker(QThread):
        """Cancellable background QThread running opt-in local Python/R scripts off the GUI thread."""
        finished_result = Signal(object)

        def __init__(
            self,
            script_src: str,
            *,
            is_r: bool,
            dataset: Optional[TabularDataset],
            project_path: Optional[str],
            timeout: int = 15,
            parent=None,
        ):
            super().__init__(parent)
            self._script_src = script_src
            self._is_r = is_r
            self._dataset = dataset
            self._project_path = project_path
            self._timeout = timeout
            self._cancel_event = threading.Event()

        def cancel(self) -> None:
            self._cancel_event.set()
            self.requestInterruption()

        def run(self) -> None:
            res = _execute_local_script_core(
                self._script_src,
                is_r=self._is_r,
                dataset=self._dataset,
                project_path=self._project_path,
                timeout=self._timeout,
                cancel_event=self._cancel_event,
            )
            self.finished_result.emit(res)

else:

    class _LocalScriptWorker:
        """Headless stub mirror of _LocalScriptWorker for non-Qt environments."""

        def __init__(self, *args, **kwargs):
            self._cancel_event = threading.Event()

        def cancel(self) -> None:
            self._cancel_event.set()

        def isRunning(self) -> bool:
            return False


class _SvgHtmlPreviewWidget(QWidget):
    """
    Real-Qt SVG & HTML preview surface that avoids QTextBrowser's <svg>/<script> stripping.
    Backend priority:
      1. QWebEngineView (when `can_use_webengine()` is True) — full inline SVG + interactive HTML/CSS/JS
      2. QtSvg (`QSvgRenderer` -> HiDPI `QPixmap` in `QLabel`, or `QSvgWidget`) + `QTextBrowser` HTML stack
      3. Informative `QTextBrowser` fallback (when neither QtWebEngine nor QtSvg is installed)
      4. Headless dummy surface (when `not QT_AVAILABLE`)
    """

    def __init__(self, parent=None, *, prefer_svg: bool = True):
        super().__init__(parent)
        self._html: str = ""
        self._svg: str = ""
        self._stylesheet: str = ""
        self._prefer_svg: bool = prefer_svg
        self._web_view = None
        self._svg_scroll = None
        self._svg_label = None
        self._svg_widget = None
        self._text_browser = None
        self._stack = None
        self.backend_name: str = "headless"

        if not QT_AVAILABLE:
            return

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        if can_use_webengine() and QWebEngineView is not None:
            try:
                wv = QWebEngineView(self)
                if QWebEngineSettings is not None:
                    try:
                        settings = wv.settings()
                        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
                        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
                        settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, False)
                    except Exception as settings_exc:
                        log_suppressed(logger, "DataStudio WebEngine sandbox settings warning", settings_exc)
                self._web_view = wv
                self.backend_name = "webengine"
                layout.addWidget(wv)
                return
            except Exception as web_exc:
                log_suppressed(logger, "DataStudio QWebEngineView init failed; falling back to QtSvg/QTextBrowser", web_exc)

        self._stack = QStackedLayout()
        layout.addLayout(self._stack)

        self._text_browser = QTextBrowser(self)
        self._text_browser.setOpenExternalLinks(False)
        self._stack.addWidget(self._text_browser)

        if QSvgRenderer is not None or QSvgWidget is not None:
            self._svg_scroll = QScrollArea(self)
            self._svg_scroll.setWidgetResizable(True)
            if QSvgRenderer is not None and QPixmap is not None and QPainter is not None:
                self._svg_label = QLabel(self._svg_scroll)
                self._svg_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self._svg_scroll.setWidget(self._svg_label)
            elif QSvgWidget is not None:
                self._svg_widget = QSvgWidget(self._svg_scroll)
                self._svg_scroll.setWidget(self._svg_widget)
            self._stack.addWidget(self._svg_scroll)
            self.backend_name = "qtsvg"
        else:
            self.backend_name = "textbrowser"

    def setOpenExternalLinks(self, enabled: bool) -> None:
        if self._text_browser is not None and hasattr(self._text_browser, "setOpenExternalLinks"):
            self._text_browser.setOpenExternalLinks(bool(enabled))

    def setStyleSheet(self, css: str = "") -> None:
        self._stylesheet = str(css)
        if QT_AVAILABLE:
            super().setStyleSheet(self._stylesheet)
            if self._text_browser is not None:
                self._text_browser.setStyleSheet(self._stylesheet)
            if self._svg_scroll is not None:
                self._svg_scroll.setStyleSheet(self._stylesheet)
            if self._web_view is not None:
                m = re.search(r"background-color\s*:\s*(#[0-9a-fA-F]{6})", self._stylesheet)
                if m:
                    try:
                        self._web_view.page().setBackgroundColor(QColor(m.group(1)))
                    except Exception as exc:
                        log_suppressed(logger, "DataStudio WebEngine setBackgroundColor warning", exc)

    def styleSheet(self) -> str:
        if QT_AVAILABLE:
            return super().styleSheet() or self._stylesheet
        return self._stylesheet

    def set_svg(self, svg: str, html_wrapper: str = "") -> None:
        """Displays an inline SVG plot using WebEngine, QtSvg QSvgRenderer/QSvgWidget, or informative fallback."""
        self._svg = str(svg or "")
        self._html = str(html_wrapper or self._svg)
        if not QT_AVAILABLE:
            return
        if self._web_view is not None:
            self._web_view.setHtml(self._html)
            return
        if self._svg and self._svg_scroll is not None:
            svg_bytes = self._svg.encode("utf-8")
            if self._svg_label is not None and QSvgRenderer is not None:
                try:
                    renderer = QSvgRenderer(QByteArray(svg_bytes))
                    if renderer.isValid():
                        sz = renderer.defaultSize()
                        w = max(320, sz.width() if sz.width() > 0 else 680)
                        h = max(200, sz.height() if sz.height() > 0 else 400)
                        dpr = 2.0
                        pm = QPixmap(int(w * dpr), int(h * dpr))
                        pm.setDevicePixelRatio(dpr)
                        pm.fill(QColor("#ffffff"))
                        painter = QPainter(pm)
                        try:
                            renderer.render(painter)
                        finally:
                            painter.end()
                        self._svg_label.setPixmap(pm)
                        self._stack.setCurrentWidget(self._svg_scroll)
                        return
                except Exception as exc:
                    log_suppressed(logger, "QtSvg QSvgRenderer pixmap render failed", exc)
            if self._svg_widget is not None:
                try:
                    self._svg_widget.load(QByteArray(svg_bytes))
                    self._stack.setCurrentWidget(self._svg_scroll)
                    return
                except Exception as exc:
                    log_suppressed(logger, "QSvgWidget load failed", exc)

        # Informative fallback if neither QtWebEngine nor QtSvg can render the SVG
        if self._text_browser is not None:
            if self._svg:
                title_m = re.search(r"<text[^>]*>(.*?)</text>", self._svg, flags=re.DOTALL | re.IGNORECASE)
                chart_heading = html_lib.escape(title_m.group(1).strip()) if title_m else "SVG Visualization"
                shapes = len(re.findall(r"<(?:rect|circle|path|line|polygon|polyline)\b", self._svg, flags=re.IGNORECASE))
                fallback = (
                    f"<div style='padding:16px; font-family:sans-serif;'>"
                    f"<h3>{chart_heading}</h3>"
                    f"<p><b>Vector SVG generated</b> ({len(self._svg):,} bytes, {shapes} vector primitives).</p>"
                    f"<p>Inline SVG preview requires <code>QtWebEngineWidgets</code> or <code>QtSvg</code>. "
                    f"Use <b>Save Plot as SVG...</b>, <b>Export 600-DPI PNG...</b>, or <b>Pin Plot to Asset Shelf</b> "
                    f"to inspect or embed this figure at full vector fidelity.</p></div>"
                )
                self._text_browser.setHtml(fallback)
            else:
                self._text_browser.setHtml("")
            if self._stack is not None:
                self._stack.setCurrentWidget(self._text_browser)

    def setHtml(self, html_str: str) -> None:
        self._html = str(html_str or "")
        svg_frag = _extract_svg_fragment(self._html)
        if svg_frag and self._prefer_svg and self.backend_name != "webengine":
            self.set_svg(svg_frag, html_wrapper=self._html)
            return
        self._svg = svg_frag
        if not QT_AVAILABLE:
            return
        if self._web_view is not None:
            self._web_view.setHtml(self._html)
        elif self._text_browser is not None:
            self._text_browser.setHtml(self._html)
            if self._stack is not None:
                self._stack.setCurrentWidget(self._text_browser)

    def set_dashboard_html(self, full_html: str, fallback_html: str) -> None:
        """Displays full interactive HTML in QWebEngineView or QTextDocument-safe table HTML otherwise."""
        self._html = str(full_html or "")
        if not QT_AVAILABLE:
            return
        if self._web_view is not None:
            self._web_view.setHtml(self._html)
        elif self._text_browser is not None:
            self._text_browser.setHtml(str(fallback_html or self._html))
            if self._stack is not None:
                self._stack.setCurrentWidget(self._text_browser)

    def get_rendered_html(self) -> str:
        return self._html

    def get_rendered_svg(self) -> str:
        return self._svg


_FIELD_PILL_MIME = "application/x-mw-field-pill"


class _FieldPillListWidget(QListWidget):
    """Draggable column pill list for Tableau-style shelves (with keyboard/headless fallback)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._column_names: List[str] = []
        if QT_AVAILABLE:
            self.setDragEnabled(True)
            self.setMaximumHeight(96)

    def set_columns(self, columns: List[str], col_types: Optional[Dict[str, str]] = None) -> None:
        self._column_names = list(columns)
        self.clear()
        types_map = col_types or {}
        for col in self._column_names:
            ctype = types_map.get(col, "text")
            badge = "#" if ctype == "numeric" else ("D" if ctype == "date" else "Abc")
            self.addItem(f"[{badge}] {col}")
        if self._column_names:
            self.setCurrentRow(0)

    def selected_column(self) -> str:
        row = self.currentRow()
        if 0 <= row < len(self._column_names):
            return self._column_names[row]
        return self._column_names[0] if self._column_names else ""

    def startDrag(self, supportedActions):  # noqa: N802 (Qt override)
        if not QT_AVAILABLE or QDrag is None or QMimeData is None:
            return
        col_name = self.selected_column()
        if not col_name:
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(_FIELD_PILL_MIME, QByteArray(col_name.encode("utf-8")))
        mime.setText(col_name)
        drag.setMimeData(mime)
        drag.exec()


class _FieldShelfDropBox(QWidget):
    """Tableau-style pill shelf accepting drag-and-drop column pills and click clear."""

    def __init__(self, shelf_key: str, label: str, on_assign, parent=None):
        super().__init__(parent)
        self.shelf_key: str = shelf_key
        self.label: str = label
        self._on_assign = on_assign
        self._assigned_col: str = ""
        if QT_AVAILABLE:
            self.setAcceptDrops(True)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(4)
        self.lbl_name = QLabel(f"<b>{label}:</b>")
        lay.addWidget(self.lbl_name)
        self.lbl_pill = QLabel("(Drop field pill or click →)")
        lay.addWidget(self.lbl_pill)
        lay.addStretch()
        self.btn_clear = QPushButton("×")
        self.btn_clear.setToolTip(f"Clear {label} shelf")
        self.btn_clear.clicked.connect(lambda _checked=False: self.clear_pill())
        lay.addWidget(self.btn_clear)

    def set_pill(self, col_name: str) -> None:
        clean = str(col_name or "").strip()
        if clean in ("", "(None)"):
            self._assigned_col = ""
            self.lbl_pill.setText("(Drop field pill or click →)")
        else:
            self._assigned_col = clean
            self.lbl_pill.setText(f"[ {clean} ]")

    def get_pill(self) -> str:
        return self._assigned_col

    def clear_pill(self) -> None:
        self.set_pill("")
        if callable(self._on_assign):
            self._on_assign(self.shelf_key, "")

    def dragEnterEvent(self, event):  # noqa: N802 (Qt override)
        if QT_AVAILABLE and event.mimeData().hasFormat(_FIELD_PILL_MIME):
            event.acceptProposedAction()
        elif QT_AVAILABLE and event.mimeData().hasText():
            event.acceptProposedAction()

    def dropEvent(self, event):  # noqa: N802 (Qt override)
        if not QT_AVAILABLE:
            return
        md = event.mimeData()
        if md.hasFormat(_FIELD_PILL_MIME):
            col_name = bytes(md.data(_FIELD_PILL_MIME)).decode("utf-8", errors="replace").strip()
        else:
            col_name = md.text().strip()
        if col_name and callable(self._on_assign):
            self._on_assign(self.shelf_key, col_name)
            event.acceptProposedAction()


class DataStudioWidget(QWidget):
    """
    Main Data Studio component.
    Combines Excel/CSV grid inspection with Tableau-style visual analytics plotting.
    """
    insert_markdown_requested = pyqtSignal(str)
    insert_latex_requested = pyqtSignal(str)
    insert_docx_requested = pyqtSignal(str)
    insert_plot_requested = pyqtSignal(str, str)  # (md_snippet, latex_snippet)
    pin_to_shelf_requested = pyqtSignal(object)
    open_code_requested = pyqtSignal(str)
    dataset_loaded = pyqtSignal(str)
    data_modified = pyqtSignal()
    script_finished = pyqtSignal(dict)

    _CHART_TYPE_MAP = {
        "Bar Chart": "bar",
        "Horizontal Bar": "horizontal_bar",
        "Line Chart": "line",
        "Area Chart": "area",
        "Scatter Plot": "scatter",
        "Histogram": "histogram",
        "Box Plot": "box",
        "Pie Chart": "pie",
        "Donut Chart": "donut",
        "Heatmap": "heatmap",
        "Violin Plot": "violin",
        "Box + Jitter Plot": "box_jitter",
        "Raincloud Plot": "raincloud",
        "Lollipop Chart": "lollipop",
        "Dumbbell Plot": "dumbbell",
        "Forest Plot": "forest",
        "Kaplan-Meier Survival": "kaplan_meier",
        "Volcano Plot": "volcano",
        "ROC / PR Curve": "roc_pr",
        "Bland-Altman Plot": "bland_altman",
        "Annotated Heatmap": "annotated_heatmap",
        "Faceted Small Multiples": "faceted",
        "Staggered Gantt": "gantt",
        "UpSet Plot": "upset",
        "Sankey Flow": "sankey",
        "Manhattan Plot": "manhattan",
        "Q-Q Plot": "qq",
        "Multi-Panel Figure": "multi_panel",
    }

    _COMPOSER_LAYOUT_PRESETS = [
        ("Auto", "auto"),
        ("1x2 (Side-by-Side)", "1x2"),
        ("1x3 (3-Panel Strip)", "1x3"),
        ("2x1 (Stacked)", "2x1"),
        ("2x2 (4-Panel Grid)", "2x2"),
        ("2x3 (6-Panel Grid)", "2x3"),
        ("3x2 (6-Panel Tall)", "3x2"),
    ]
    _COMPOSER_SIZE_OPTIONS = [
        "Default (Auto px)",
        "Single Column (85mm)",
        "1.5 Column (120mm)",
        "Double Column (170mm)",
        "Full Page (180x220mm)",
    ]

    @property
    def last_svg(self) -> str:
        """Active rendered SVG markup in Plot Studio (aliases ``_last_rendered_svg``)."""
        return self._last_rendered_svg

    @last_svg.setter
    def last_svg(self, value: str) -> None:
        self._last_rendered_svg = str(value or "")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.dataset: Optional[TabularDataset] = None
        self.current_file_path: Optional[str] = None
        self.project_path: Optional[str] = None
        self.project: Optional[Any] = None
        # Maps each visible grid row back to its canonical index in self.dataset.rows
        # so edits/deletions while a search filter is active mutate the true backing row.
        self._filtered_row_indices: List[int] = []
        self._last_rendered_svg: str = ""
        self._last_plot_config: Optional[PublicationPlotConfig] = None
        self._last_math_report: str = ""
        self._panel_tray: List[Dict[str, Any]] = []
        self._panel_tray_auto_labels: List[bool] = []
        self._composer_expanded: bool = True
        self._is_dirty: bool = False
        # Re-entrancy guards suppress spurious dirty flags and recursive itemChanged
        # callbacks during programmatic grid population and workspace restoration.
        self._is_populating: bool = False
        self._is_populating_wb: bool = False
        self._is_restoring: bool = False
        self._is_dark_theme: bool = True
        self._theme_mode: str = "dark"
        self._unified_insert_handler_bound: bool = False
        self.workbook: CalcWorkbook = CalcWorkbook("Workbook")
        self.dashboard: Optional[ReactiveDashboard] = None
        self.knime_pipeline: KnimePipeline = KnimePipeline("Data Studio DAG")
        self._knime_steps: List[Dict[str, Any]] = []
        self._last_knime_output: Optional[TabularDataset] = None
        self._last_script_result: Optional[Dict[str, Any]] = None
        self._script_worker: Optional[Any] = None
        self._retired_script_workers: List[Any] = []
        self._loaded_datasets: Dict[str, TabularDataset] = {}
        self._last_pivot_dataset: Optional[TabularDataset] = None
        self._shelf_assignments: Dict[str, str] = {"x": "", "y": "", "color": "", "size": "", "filter": ""}
        self._init_ui()
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)
        self._is_dirty = False

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(6)

        # Compact Two-Row Top Control Ribbon (prevents wide horizontal overflow on 1080p/125%-DPI screens)
        ribbon_row1 = QHBoxLayout()
        ribbon_row1.setSpacing(6)

        self.btn_open = QPushButton("📂 Open Dataset...")
        self.btn_open.setToolTip("Open Excel (.xlsx), CSV, or TSV file")
        self.btn_open.clicked.connect(lambda _checked=False: self._on_open_file_dialog())
        ribbon_row1.addWidget(self.btn_open)

        self.btn_arc = QPushButton("🎭 Story Arc")
        self.btn_arc.setToolTip("Extract and plot dramatic tension pacing arc across all manuscript scenes")
        self.btn_arc.clicked.connect(lambda _checked=False: self._on_load_story_arc())
        ribbon_row1.addWidget(self.btn_arc)

        self.btn_pov = QPushButton("👥 POV Balance")
        self.btn_pov.setToolTip("Extract and plot Point-of-View word distribution across characters")
        self.btn_pov.clicked.connect(lambda _checked=False: self._on_load_pov_balance())
        ribbon_row1.addWidget(self.btn_pov)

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

        self.btn_pin_table = QPushButton("📌 Pin Table")
        self.btn_pin_table.setToolTip("Save this table to the Figures & Tables Shelf")
        self.btn_pin_table.clicked.connect(lambda _checked=False: self._on_pin_table_to_shelf())
        ribbon_row2.addWidget(self.btn_pin_table)

        btn_insert_md = QPushButton("📋 Insert Markdown")
        btn_insert_md.setToolTip("Insert data table into active Markdown manuscript")
        btn_insert_md.clicked.connect(lambda _checked=False: self._on_insert_as_markdown())
        ribbon_row2.addWidget(btn_insert_md)

        btn_insert_latex = QPushButton("📄 Insert LaTeX")
        btn_insert_latex.setToolTip("Insert publication-grade booktabs table into LaTeX editor")
        btn_insert_latex.clicked.connect(lambda _checked=False: self._on_insert_as_latex())
        ribbon_row2.addWidget(btn_insert_latex)

        self.btn_export_xlsx = QPushButton("📊 Export Multi-Sheet .xlsx")
        self.btn_export_xlsx.setToolTip("Export workbook/datasets/pivot tables to native multi-sheet OOXML .xlsx with live formulas")
        self.btn_export_xlsx.clicked.connect(lambda _checked=False: self._on_export_multisheet_xlsx_dialog())
        ribbon_row2.addWidget(self.btn_export_xlsx)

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
        btn_add_row.clicked.connect(lambda _checked=False: self._on_add_row())
        edit_bar.addWidget(btn_add_row)

        btn_del_row = QPushButton("➖ Delete Row")
        btn_del_row.setToolTip("Delete currently selected row")
        btn_del_row.clicked.connect(lambda _checked=False: self._on_delete_row())
        edit_bar.addWidget(btn_del_row)

        btn_add_col = QPushButton("➕ Add Column")
        btn_add_col.setToolTip("Add new column to table")
        btn_add_col.clicked.connect(lambda _checked=False: self._on_add_column())
        edit_bar.addWidget(btn_add_col)

        btn_del_col = QPushButton("➖ Delete Column")
        btn_del_col.setToolTip("Delete currently selected column")
        btn_del_col.clicked.connect(lambda _checked=False: self._on_delete_column())
        edit_bar.addWidget(btn_del_col)

        edit_bar.addStretch()

        self.btn_save = QPushButton("💾 Save Dataset")
        self.btn_save.setToolTip("Save changes to disk (.csv, .tsv, .xlsx)")
        self.btn_save.clicked.connect(lambda _checked=False: self._on_save_dataset())
        edit_bar.addWidget(self.btn_save)

        btn_save_as = QPushButton("💾 Save As...")
        btn_save_as.clicked.connect(lambda _checked=False: self._on_save_dataset_as())
        edit_bar.addWidget(btn_save_as)

        tbl_layout.addLayout(edit_bar)

        # Data Wrangling Toolbar (Join, Pivot, Melt, Calc Col, Impute, Undo/Redo, SQLite RO)
        wrangle_bar = QHBoxLayout()
        wrangle_bar.setSpacing(6)

        self.btn_wrangle_join = QPushButton("🔗 Join...")
        self.btn_wrangle_join.setToolTip("Relational join (inner/left/full) with another CSV/TSV/XLSX table")
        self.btn_wrangle_join.clicked.connect(lambda _checked=False: self._on_wrangle_join_dialog())
        wrangle_bar.addWidget(self.btn_wrangle_join)

        self.btn_wrangle_pivot = QPushButton("🔀 Pivot...")
        self.btn_wrangle_pivot.setToolTip("Pivot long table to wide format")
        self.btn_wrangle_pivot.clicked.connect(lambda _checked=False: self._on_wrangle_pivot_dialog())
        wrangle_bar.addWidget(self.btn_wrangle_pivot)

        self.btn_wrangle_melt = QPushButton("📉 Melt...")
        self.btn_wrangle_melt.setToolTip("Unpivot wide columns into tidy long format")
        self.btn_wrangle_melt.clicked.connect(lambda _checked=False: self._on_wrangle_melt_dialog())
        wrangle_bar.addWidget(self.btn_wrangle_melt)

        self.btn_wrangle_calc = QPushButton("fx Calc Col...")
        self.btn_wrangle_calc.setToolTip("Add safe arithmetic calculated column (zero eval)")
        self.btn_wrangle_calc.clicked.connect(lambda _checked=False: self._on_wrangle_calc_dialog())
        wrangle_bar.addWidget(self.btn_wrangle_calc)

        self.btn_wrangle_impute = QPushButton("🩹 Impute...")
        self.btn_wrangle_impute.setToolTip("Impute missing values (mean/median/mode/constant)")
        self.btn_wrangle_impute.clicked.connect(lambda _checked=False: self._on_wrangle_impute_dialog())
        wrangle_bar.addWidget(self.btn_wrangle_impute)

        self.btn_wrangle_undo = QPushButton("↩ Undo")
        self.btn_wrangle_undo.clicked.connect(lambda _checked=False: self.wrangle_undo())
        wrangle_bar.addWidget(self.btn_wrangle_undo)

        self.btn_wrangle_redo = QPushButton("↪ Redo")
        self.btn_wrangle_redo.clicked.connect(lambda _checked=False: self.wrangle_redo())
        wrangle_bar.addWidget(self.btn_wrangle_redo)

        self.btn_load_sqlite = QPushButton("🗄 Load SQLite (RO)...")
        self.btn_load_sqlite.setToolTip("Open a SQLite table strictly in read-only mode (mode=ro)")
        self.btn_load_sqlite.clicked.connect(lambda _checked=False: self._on_load_sqlite_dialog())
        wrangle_bar.addWidget(self.btn_load_sqlite)

        wrangle_bar.addStretch()
        tbl_layout.addLayout(wrangle_bar)

        # Dedicated LOT Short Heading + Full Detailed Table Caption Controls
        table_cap_bar = QHBoxLayout()
        table_cap_bar.setSpacing(6)
        table_cap_bar.addWidget(QLabel("LOT Short Heading:"))
        self.txt_table_short_caption = QLineEdit()
        self.txt_table_short_caption.setPlaceholderText("Concise List of Tables (LOT) heading")
        self.txt_table_short_caption.setToolTip("Short heading used in Word LOT (TC field), LaTeX \\caption[Short]{...}, and Markdown <!-- lot: ... -->")
        self.txt_table_short_caption.textChanged.connect(lambda _t="": self._on_caption_input_changed())
        table_cap_bar.addWidget(self.txt_table_short_caption)

        table_cap_bar.addWidget(QLabel("Full Table Caption:"))
        self.txt_table_full_caption = QLineEdit()
        self.txt_table_full_caption.setPlaceholderText("Full detailed table caption for manuscript body")
        self.txt_table_full_caption.setToolTip("Detailed table caption emitted in LaTeX, Markdown, and Word exports")
        self.txt_table_full_caption.textChanged.connect(lambda _t="": self._on_caption_input_changed())
        table_cap_bar.addWidget(self.txt_table_full_caption)

        self.btn_copy_table_latex = QPushButton("📋 Copy Table Markup")
        self.btn_copy_table_latex.setToolTip("Copy LaTeX table markup with \\caption[LOT Short Heading]{Full Detailed Table Caption}")
        self.btn_copy_table_latex.clicked.connect(lambda _checked=False: self.copy_table_markup("latex"))
        table_cap_bar.addWidget(self.btn_copy_table_latex)

        self.btn_export_table_docx = QPushButton("📝 Export Table .docx")
        self.btn_export_table_docx.setToolTip("Export native booktabs Word .docx table with LOT TC field and full caption")
        self.btn_export_table_docx.clicked.connect(lambda _checked=False: self._on_export_table_docx_dialog())
        table_cap_bar.addWidget(self.btn_export_table_docx)
        tbl_layout.addLayout(table_cap_bar)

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

        # Tab 2: Publication Plotter (Matplotlib / Seaborn)
        self.tab_plot = QWidget()
        plot_layout = QHBoxLayout(self.tab_plot)
        plot_layout.setContentsMargins(0, 4, 0, 0)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: Publication Plotter Configuration Panel
        shelf_widget = QWidget()
        shelf_layout = QVBoxLayout(shelf_widget)
        shelf_layout.setContentsMargins(4, 4, 4, 4)

        self.plot_form_group = QGroupBox("Publication Plotter (Matplotlib / Seaborn)")
        form = QFormLayout(self.plot_form_group)

        self.cb_chart_type = QComboBox()
        self.cb_chart_type.addItems(list(self._CHART_TYPE_MAP.keys()))
        self.cb_chart_type.currentTextChanged.connect(self._on_plot_config_changed)
        form.addRow("📊 Chart Family:", self.cb_chart_type)

        self.cb_x_col = QComboBox()
        self.cb_x_col.currentTextChanged.connect(self._on_plot_config_changed)
        form.addRow("Columns (X-Axis):", self.cb_x_col)

        self.cb_y_col = QComboBox()
        self.cb_y_col.currentTextChanged.connect(self._on_plot_config_changed)
        form.addRow("Rows (Y-Measure):", self.cb_y_col)

        self.cb_color_col = QComboBox()
        self.cb_color_col.currentTextChanged.connect(self._on_plot_config_changed)
        form.addRow("Color / Breakdown:", self.cb_color_col)

        self.cb_size_col = QComboBox()
        self.cb_size_col.currentTextChanged.connect(self._on_plot_config_changed)
        form.addRow("Size:", self.cb_size_col)

        self.txt_plot_filter = QLineEdit()
        self.txt_plot_filter.setPlaceholderText("e.g. Cohort == DDD-UK  or  Score > 0.8")
        self.txt_plot_filter.textChanged.connect(self._on_plot_config_changed)
        form.addRow("Filter:", self.txt_plot_filter)

        self.cb_agg = QComboBox()
        self.cb_agg.addItems(["Sum", "Mean", "Median", "Count", "Min", "Max"])
        self.cb_agg.currentTextChanged.connect(self._on_plot_config_changed)
        form.addRow("Aggregation:", self.cb_agg)

        self.cb_palette = QComboBox()
        self.cb_palette.addItems([
            "Tableau10", "Okabe-Ito", "Nature", "Science", "Bioinformatics",
            "Viridis", "Sunset", "Emerald", "Slate",
        ])
        self.cb_palette.currentTextChanged.connect(self._on_plot_config_changed)
        form.addRow("Color Palette:", self.cb_palette)

        self.txt_title = QLineEdit("Dynamic Visual Analytics")
        self.txt_title.textChanged.connect(self._on_plot_config_changed)
        form.addRow("Chart Title:", self.txt_title)

        self.txt_subtitle = QLineEdit()
        self.txt_subtitle.setPlaceholderText("Optional subtitle (supports LaTeX $...$)")
        self.txt_subtitle.textChanged.connect(self._on_plot_config_changed)
        form.addRow("Subtitle:", self.txt_subtitle)

        self.txt_fig_short_caption = QLineEdit()
        self.txt_fig_short_caption.setPlaceholderText("Concise List of Figures (LOF) heading")
        self.txt_fig_short_caption.setToolTip("Short heading for LaTeX \\caption[Short]{Full}, Markdown <!-- lof: ... -->, and Word TC field")
        self.txt_fig_short_caption.textChanged.connect(self._on_plot_config_changed)
        form.addRow("LOF Short Heading:", self.txt_fig_short_caption)

        self.txt_fig_full_caption = QLineEdit()
        self.txt_fig_full_caption.setPlaceholderText("Full detailed figure caption for manuscript body")
        self.txt_fig_full_caption.setToolTip("Detailed caption emitted in LaTeX, Markdown, and Word TC metadata")
        self.txt_fig_full_caption.textChanged.connect(self._on_plot_config_changed)
        form.addRow("Full Figure Caption:", self.txt_fig_full_caption)

        self.txt_ref_lines = QLineEdit()
        self.txt_ref_lines.setPlaceholderText("y=0.05:Threshold; x=1.0:Null; y=0.2..0.8:Band")
        self.txt_ref_lines.setToolTip("Reference lines or bands: axis=val[:Label] or axis=v1..v2[:Label] separated by ';'")
        self.txt_ref_lines.textChanged.connect(self._on_plot_config_changed)
        form.addRow("Ref Lines/Bands:", self.txt_ref_lines)

        self.txt_annotations = QLineEdit()
        self.txt_annotations.setPlaceholderText("x=2.0,y=5.0:Top Hit")
        self.txt_annotations.setToolTip("Callout annotations: x=<val>,y=<val>:<text> separated by ';'")
        self.txt_annotations.textChanged.connect(self._on_plot_config_changed)
        form.addRow("Annotations:", self.txt_annotations)

        self.chk_grid = QCheckBox("Show Gridlines")
        self.chk_grid.setChecked(True)
        self.chk_grid.stateChanged.connect(self._on_plot_config_changed)
        form.addRow("", self.chk_grid)

        self.chk_labels = QCheckBox("Show Value Labels")
        self.chk_labels.setChecked(False)
        self.chk_labels.stateChanged.connect(self._on_plot_config_changed)
        form.addRow("", self.chk_labels)

        self.chk_error_bars = QCheckBox("Show Error Bars (SD)")
        self.chk_error_bars.setChecked(False)
        self.chk_error_bars.stateChanged.connect(self._on_plot_config_changed)
        form.addRow("", self.chk_error_bars)

        log_row = QHBoxLayout()
        log_row.setSpacing(8)
        self.chk_log_x = QCheckBox("Log X")
        self.chk_log_x.setChecked(False)
        self.chk_log_x.stateChanged.connect(self._on_plot_config_changed)
        log_row.addWidget(self.chk_log_x)
        self.chk_log_y = QCheckBox("Log Y")
        self.chk_log_y.setChecked(False)
        self.chk_log_y.stateChanged.connect(self._on_plot_config_changed)
        log_row.addWidget(self.chk_log_y)
        log_row.addStretch()
        form.addRow("Log Axes:", log_row)

        shelf_layout.addWidget(self.plot_form_group)

        # Tableau-Style Draggable Field Pills & Drop Shelves (plus click-to-assign for keyboard/headless users)
        self.pill_shelves_group = QGroupBox("Tableau Field Pills & Drop Shelves")
        ps_layout = QVBoxLayout(self.pill_shelves_group)
        ps_layout.setContentsMargins(6, 6, 6, 6)
        ps_layout.setSpacing(4)

        self.lst_field_pills = _FieldPillListWidget()
        ps_layout.addWidget(self.lst_field_pills)

        pill_assign_row = QHBoxLayout()
        pill_assign_row.setSpacing(4)
        self.btn_assign_x = QPushButton("→ X")
        self.btn_assign_x.setToolTip("Assign selected field pill to Columns (X) shelf")
        self.btn_assign_x.clicked.connect(lambda _checked=False: self._assign_selected_pill("x"))
        pill_assign_row.addWidget(self.btn_assign_x)

        self.btn_assign_y = QPushButton("→ Y")
        self.btn_assign_y.setToolTip("Assign selected field pill to Rows (Y) shelf")
        self.btn_assign_y.clicked.connect(lambda _checked=False: self._assign_selected_pill("y"))
        pill_assign_row.addWidget(self.btn_assign_y)

        self.btn_assign_color = QPushButton("→ Color")
        self.btn_assign_color.setToolTip("Assign selected field pill to Color / Group shelf")
        self.btn_assign_color.clicked.connect(lambda _checked=False: self._assign_selected_pill("color"))
        pill_assign_row.addWidget(self.btn_assign_color)

        self.btn_assign_size = QPushButton("→ Size")
        self.btn_assign_size.setToolTip("Assign selected field pill to Size shelf")
        self.btn_assign_size.clicked.connect(lambda _checked=False: self._assign_selected_pill("size"))
        pill_assign_row.addWidget(self.btn_assign_size)

        self.btn_assign_filter = QPushButton("→ Filter")
        self.btn_assign_filter.setToolTip("Assign selected field pill to Filter shelf")
        self.btn_assign_filter.clicked.connect(lambda _checked=False: self._assign_selected_pill("filter"))
        pill_assign_row.addWidget(self.btn_assign_filter)
        ps_layout.addLayout(pill_assign_row)

        self.shelf_x = _FieldShelfDropBox("x", "Columns (X)", self.assign_field_to_shelf)
        self.shelf_y = _FieldShelfDropBox("y", "Rows (Y)", self.assign_field_to_shelf)
        self.shelf_color = _FieldShelfDropBox("color", "Color / Group", self.assign_field_to_shelf)
        self.shelf_size = _FieldShelfDropBox("size", "Size", self.assign_field_to_shelf)
        self.shelf_filter = _FieldShelfDropBox("filter", "Filter", self.assign_field_to_shelf)
        for sh in (self.shelf_x, self.shelf_y, self.shelf_color, self.shelf_size, self.shelf_filter):
            ps_layout.addWidget(sh)
        shelf_layout.addWidget(self.pill_shelves_group)

        # Safe AST Calculated Field Editor (zero eval/exec)
        self.calc_field_group = QGroupBox("Calculated Field Editor")
        cf_layout = QVBoxLayout(self.calc_field_group)
        cf_layout.setContentsMargins(6, 6, 6, 6)
        cf_layout.setSpacing(4)
        self.txt_calc_field_name = QLineEdit()
        self.txt_calc_field_name.setPlaceholderText("New field name (e.g. MarginPct)")
        cf_layout.addWidget(self.txt_calc_field_name)

        self.txt_calc_field_formula = QLineEdit()
        self.txt_calc_field_formula.setPlaceholderText("IF([Sales] > 0, ROUND(([Sales]-[Cost])/[Sales]*100, 2), 0)")
        cf_layout.addWidget(self.txt_calc_field_formula)

        self.btn_add_calc_field = QPushButton("➕ Add Calculated Field")
        self.btn_add_calc_field.setToolTip("Evaluate safe AST calculated field (supports IF, ABS, ROUND, LOG, LOG10, SQRT, MIN, MAX, LEN, UPPER, LOWER, COALESCE)")
        self.btn_add_calc_field.clicked.connect(lambda _checked=False: self._on_add_calculated_field_clicked())
        cf_layout.addWidget(self.btn_add_calc_field)

        self.lbl_calc_field_status = QLabel("Safe AST evaluator (zero eval/exec). Reference columns as [Name] or Name.")
        cf_layout.addWidget(self.lbl_calc_field_status)
        shelf_layout.addWidget(self.calc_field_group)

        # Plot Action Buttons
        self.btn_plot_insert = QPushButton("📊 Insert Plot into Manuscript")
        self.btn_plot_insert.clicked.connect(lambda _checked=False: self._on_insert_plot_to_editor())
        shelf_layout.addWidget(self.btn_plot_insert)

        self.btn_copy_fig_markup = QPushButton("📋 Copy Figure Markup (LOF)")
        self.btn_copy_fig_markup.setToolTip("Copy LaTeX figure markup with \\caption[LOF Short Heading]{Full Detailed Figure Caption}")
        self.btn_copy_fig_markup.clicked.connect(lambda _checked=False: self.copy_figure_markup("latex"))
        shelf_layout.addWidget(self.btn_copy_fig_markup)

        self.btn_pin_plot = QPushButton("📌 Pin Plot to Asset Shelf")
        self.btn_pin_plot.setToolTip("Save this visualization to the Figures & Tables Shelf for easy 1-click insertion anytime")
        self.btn_pin_plot.clicked.connect(lambda _checked=False: self._on_pin_plot_to_shelf())
        shelf_layout.addWidget(self.btn_pin_plot)

        btn_save_svg = QPushButton("💾 Save Plot as SVG...")
        btn_save_svg.clicked.connect(lambda _checked=False: self._on_save_svg_dialog())
        shelf_layout.addWidget(btn_save_svg)

        self.btn_save_png600 = QPushButton("🖼 Export 600-DPI PNG...")
        self.btn_save_png600.setToolTip("Export publication-grade 600-DPI lossless PNG")
        self.btn_save_png600.clicked.connect(lambda _checked=False: self._on_save_png_600dpi_dialog())
        shelf_layout.addWidget(self.btn_save_png600)

        self.btn_save_pdf = QPushButton("📑 Export Vector PDF (Type-42)...")
        self.btn_save_pdf.setToolTip("Export publication vector PDF with Type-42 TrueType fonts")
        self.btn_save_pdf.clicked.connect(lambda _checked=False: self._on_save_pdf_dialog())
        shelf_layout.addWidget(self.btn_save_pdf)

        self.btn_open_mpl_code = QPushButton("🐍 Open Editable Matplotlib Code")
        self.btn_open_mpl_code.setToolTip("Generate runnable Matplotlib/Seaborn Python code and open for editing")
        self.btn_open_mpl_code.clicked.connect(lambda _checked=False: self.open_editable_matplotlib_code())
        shelf_layout.addWidget(self.btn_open_mpl_code)

        # Collapsible/Compact Interactive Multi-Panel Figure Composer Drawer
        self.composer_group = QGroupBox("Multi-Panel Figure Composer (Mix Any Plots into A/B/C/D)")
        composer_outer = QVBoxLayout(self.composer_group)
        composer_outer.setContentsMargins(6, 6, 6, 6)
        composer_outer.setSpacing(5)

        composer_hdr = QHBoxLayout()
        composer_hdr.setSpacing(6)
        self.lbl_composer_count = QLabel("0 panels in tray")
        composer_hdr.addWidget(self.lbl_composer_count)
        composer_hdr.addStretch()
        self.btn_toggle_composer = QPushButton("▾ Hide")
        self.btn_toggle_composer.setToolTip("Collapse or expand the Multi-Panel Figure Composer")
        self.btn_toggle_composer.clicked.connect(lambda _checked=False: self._toggle_composer_drawer())
        composer_hdr.addWidget(self.btn_toggle_composer)
        composer_outer.addLayout(composer_hdr)

        self.composer_body = QWidget()
        composer_body_layout = QVBoxLayout(self.composer_body)
        composer_body_layout.setContentsMargins(0, 2, 0, 0)
        composer_body_layout.setSpacing(5)

        self.btn_composer_add = QPushButton("➕ Add Current Plot")
        self.btn_composer_add.setToolTip("Capture active plot into the multi-panel tray as next panel (A, B, C, D...)")
        self.btn_composer_add.clicked.connect(lambda _checked=False: self.add_current_plot_to_composer())
        composer_body_layout.addWidget(self.btn_composer_add)

        self.lst_composer_panels = QListWidget()
        self.lst_composer_panels.setMaximumHeight(112)
        composer_body_layout.addWidget(self.lst_composer_panels)

        tray_btn_row = QHBoxLayout()
        tray_btn_row.setSpacing(4)
        self.btn_composer_up = QPushButton("↑ Up")
        self.btn_composer_up.setToolTip("Move selected panel earlier")
        self.btn_composer_up.clicked.connect(lambda _checked=False: self.move_composer_panel(-1))
        tray_btn_row.addWidget(self.btn_composer_up)

        self.btn_composer_down = QPushButton("↓ Down")
        self.btn_composer_down.setToolTip("Move selected panel later")
        self.btn_composer_down.clicked.connect(lambda _checked=False: self.move_composer_panel(+1))
        tray_btn_row.addWidget(self.btn_composer_down)

        self.btn_composer_remove = QPushButton("✕ Remove")
        self.btn_composer_remove.setToolTip("Remove selected panel from tray")
        self.btn_composer_remove.clicked.connect(lambda _checked=False: self.remove_selected_composer_panel())
        tray_btn_row.addWidget(self.btn_composer_remove)

        self.btn_composer_clear = QPushButton("Clear")
        self.btn_composer_clear.setToolTip("Remove all panels from tray")
        self.btn_composer_clear.clicked.connect(lambda _checked=False: self.clear_composer_panels())
        tray_btn_row.addWidget(self.btn_composer_clear)
        composer_body_layout.addLayout(tray_btn_row)

        composer_opts = QFormLayout()
        composer_opts.setContentsMargins(0, 2, 0, 2)
        composer_opts.setSpacing(4)
        self.cb_composer_layout = QComboBox()
        self.cb_composer_layout.addItems([lbl for lbl, _ in self._COMPOSER_LAYOUT_PRESETS])
        self.cb_composer_layout.currentTextChanged.connect(self._on_composer_option_changed)
        composer_opts.addRow("Grid Layout:", self.cb_composer_layout)

        self.cb_composer_size = QComboBox()
        self.cb_composer_size.addItems(list(self._COMPOSER_SIZE_OPTIONS))
        self.cb_composer_size.currentTextChanged.connect(self._on_composer_option_changed)
        composer_opts.addRow("Journal Size:", self.cb_composer_size)

        span_row = QHBoxLayout()
        span_row.setSpacing(4)
        span_row.addWidget(QLabel("RowSpan:"))
        self.cb_panel_rowspan = QComboBox()
        self.cb_panel_rowspan.addItems(["1", "2", "3"])
        self.cb_panel_rowspan.setToolTip("GridSpec row span for next added panel")
        span_row.addWidget(self.cb_panel_rowspan)
        span_row.addWidget(QLabel("ColSpan:"))
        self.cb_panel_colspan = QComboBox()
        self.cb_panel_colspan.addItems(["1", "2", "3"])
        self.cb_panel_colspan.setToolTip("GridSpec column span for next added panel")
        span_row.addWidget(self.cb_panel_colspan)
        composer_opts.addRow("GridSpec Span:", span_row)
        composer_body_layout.addLayout(composer_opts)

        self.btn_composer_compose = QPushButton("🧩 Compose Multi-Panel")
        self.btn_composer_compose.setToolTip("Combine all tray panels into a live A/B/C/D publication composite figure")
        self.btn_composer_compose.clicked.connect(lambda _checked=False: self.compose_custom_multi_panel())
        composer_body_layout.addWidget(self.btn_composer_compose)

        self.btn_composer_insert_latex = QPushButton("📑 Insert LaTeX Subfigures")
        self.btn_composer_insert_latex.setToolTip("Export panel SVG+600-DPI PNG files into figures/ and insert subcaption LaTeX or Markdown")
        self.btn_composer_insert_latex.clicked.connect(lambda _checked=False: self.insert_composer_as_latex_subfigures())
        composer_body_layout.addWidget(self.btn_composer_insert_latex)

        self.lbl_composer_status = QLabel("Add plots from any chart type or dataset, then click Compose Multi-Panel.")
        composer_body_layout.addWidget(self.lbl_composer_status)

        composer_outer.addWidget(self.composer_body)
        shelf_layout.addWidget(self.composer_group)

        shelf_layout.addStretch()
        self._shelf_scroll = QScrollArea()
        self._shelf_scroll.setWidgetResizable(True)
        self._shelf_scroll.setWidget(shelf_widget)
        splitter.addWidget(self._shelf_scroll)

        # Right: Live Interactive SVG Plot View (QWebEngineView -> QtSvg -> informative fallback)
        self.plot_preview = _SvgHtmlPreviewWidget(self, prefer_svg=True)
        self.plot_preview.setOpenExternalLinks(False)
        splitter.addWidget(self.plot_preview)

        splitter.setSizes([300, 600])
        plot_layout.addWidget(splitter)
        self.tabs.addTab(self.tab_plot, "🎨 Publication Plotter (Matplotlib / Seaborn)")

        # Tab 3: Statistical Tests & Biostatistics Studio (R, Stata, Biostats, Statistica)
        self.tab_math = QWidget()
        math_layout = QVBoxLayout(self.tab_math)
        math_layout.setContentsMargins(4, 4, 4, 4)
        math_layout.setSpacing(6)

        # Top Control Ribbon for Statistical Tests Studio (compact two-row layout to avoid overflow)
        math_ribbon_row1 = QHBoxLayout()
        math_ribbon_row1.setSpacing(6)

        lbl_mode = QLabel("<b>Statistical Engine:</b>")
        math_ribbon_row1.addWidget(lbl_mode)

        self.cb_math_preset = QComboBox()
        self.cb_math_preset.addItems([
            "R Linear Regression (lm: y ~ x1 + x2)",
            "Stata Robust OLS (regress y x, robust)",
            "Stata Summary Statistics (summarize, detail)",
            "R Welch Two-Sample t-test (t.test)",
            "R One-Way ANOVA (anova: group, measure)",
            "Biostats Mann-Whitney U Test",
            "Biostats Kruskal-Wallis H Test",
            "Biostats Fisher Exact 2x2 & Clopper-Pearson CI",
            "Biostats Logistic Regression (IRLS)",
            "Biostats Kaplan-Meier & Log-Rank Survival",
            "Biostats ROC / PR / Brier / ECE Calibration",
            "Statistica Six Sigma Process Capability (Cp, Cpk)",
            "Statistica Shewhart X-bar & R Control Chart",
            "Statistica Principal Component Analysis (PCA)",
            "Safe Arithmetic Expression Calculator",
        ])
        self.cb_math_preset.currentTextChanged.connect(self._on_math_preset_changed)
        math_ribbon_row1.addWidget(self.cb_math_preset)

        self.btn_run_math = QPushButton("▶ Run Model")
        self.btn_run_math.setToolTip("Execute statistical analysis or mathematical model")
        self.btn_run_math.clicked.connect(lambda _checked=False: self._on_run_math_analytics())
        math_ribbon_row1.addWidget(self.btn_run_math)

        math_ribbon_row1.addStretch()
        math_layout.addLayout(math_ribbon_row1)

        math_ribbon_row2 = QHBoxLayout()
        math_ribbon_row2.setSpacing(6)

        self.btn_pin_math = QPushButton("📌 Pin Report")
        self.btn_pin_math.setToolTip("Save this statistical summary report to the Figures & Tables Shelf")
        self.btn_pin_math.clicked.connect(lambda _checked=False: self._on_pin_math_report_to_shelf())
        math_ribbon_row2.addWidget(self.btn_pin_math)

        btn_insert_math_latex = QPushButton("📄 Insert LaTeX")
        btn_insert_math_latex.clicked.connect(lambda _checked=False: self._on_insert_math_latex())
        math_ribbon_row2.addWidget(btn_insert_math_latex)

        btn_insert_math_md = QPushButton("📋 Insert MD")
        btn_insert_math_md.clicked.connect(lambda _checked=False: self._on_insert_math_md())
        math_ribbon_row2.addWidget(btn_insert_math_md)

        btn_insert_math_docx = QPushButton("📝 Insert Word")
        btn_insert_math_docx.clicked.connect(lambda _checked=False: self._on_insert_math_docx())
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
        self.tabs.addTab(self.tab_math, "📊 Statistical Tests Studio")

        # Tab 4: Multi-Sheet Workbook (calc_workbook.py)
        self.tab_workbook = QWidget()
        wb_layout = QVBoxLayout(self.tab_workbook)
        wb_layout.setContentsMargins(4, 4, 4, 4)
        wb_layout.setSpacing(6)

        wb_bar = QHBoxLayout()
        wb_bar.addWidget(QLabel("<b>Sheet:</b>"))
        self.cb_wb_sheets = QComboBox()
        self.cb_wb_sheets.addItems(list(self.workbook.sheets.keys()))
        self.cb_wb_sheets.currentTextChanged.connect(self._on_wb_sheet_changed)
        wb_bar.addWidget(self.cb_wb_sheets)

        self.btn_wb_add_sheet = QPushButton("➕ Add Sheet")
        self.btn_wb_add_sheet.clicked.connect(lambda _checked=False: self._on_wb_add_sheet())
        wb_bar.addWidget(self.btn_wb_add_sheet)

        self.btn_wb_sync_ds = QPushButton("📥 Import Active Dataset")
        self.btn_wb_sync_ds.clicked.connect(lambda _checked=False: self.sync_dataset_to_workbook())
        wb_bar.addWidget(self.btn_wb_sync_ds)

        self.btn_wb_recalc = QPushButton("⚡ Recalculate DAG")
        self.btn_wb_recalc.clicked.connect(lambda _checked=False: self.recalculate_workbook())
        wb_bar.addWidget(self.btn_wb_recalc)

        self.btn_wb_export_ods = QPushButton("💾 Export .ods")
        self.btn_wb_export_ods.clicked.connect(lambda _checked=False: self._on_wb_export_ods())
        wb_bar.addWidget(self.btn_wb_export_ods)

        self.btn_wb_export_xlsx = QPushButton("📊 Export .xlsx")
        self.btn_wb_export_xlsx.setToolTip("Export multi-sheet workbook to native OOXML .xlsx preserving live formulas")
        self.btn_wb_export_xlsx.clicked.connect(lambda _checked=False: self._on_wb_export_xlsx())
        wb_bar.addWidget(self.btn_wb_export_xlsx)

        wb_bar.addStretch()
        wb_layout.addLayout(wb_bar)

        wb_formula_bar = QHBoxLayout()
        wb_formula_bar.addWidget(QLabel("<b>Cell/Formula (e.g. C1 =SUM(A1:B1)):</b>"))
        self.txt_wb_formula = QLineEdit()
        self.txt_wb_formula.setPlaceholderText("A1 = 10   or   B1 =SUM(A1:A5)")
        wb_formula_bar.addWidget(self.txt_wb_formula)
        self.btn_wb_set_cell = QPushButton("Apply Formula")
        self.btn_wb_set_cell.clicked.connect(lambda _checked=False: self._on_wb_apply_formula_bar())
        wb_formula_bar.addWidget(self.btn_wb_set_cell)
        wb_layout.addLayout(wb_formula_bar)

        self.wb_grid = QTableWidget()
        self.wb_grid.setAlternatingRowColors(True)
        self.wb_grid.itemChanged.connect(self._on_wb_cell_changed)
        wb_layout.addWidget(self.wb_grid)
        self.tabs.addTab(self.tab_workbook, "📗 Multi-Sheet Workbook")

        # Tab 5: Interactive Dashboard (dashboard_engine.py)
        self.tab_dashboard = QWidget()
        dash_layout = QVBoxLayout(self.tab_dashboard)
        dash_layout.setContentsMargins(4, 4, 4, 4)
        dash_layout.setSpacing(6)

        dash_bar = QHBoxLayout()
        dash_bar.addWidget(QLabel("<b>Filter Slice Column:</b>"))
        self.cb_dash_slice_col = QComboBox()
        self.cb_dash_slice_col.currentTextChanged.connect(self._on_dashboard_slice_col_changed)
        dash_bar.addWidget(self.cb_dash_slice_col)

        dash_bar.addWidget(QLabel("<b>Value:</b>"))
        self.cb_dash_slice_val = QComboBox()
        self.cb_dash_slice_val.currentTextChanged.connect(self._on_dashboard_slice_val_changed)
        dash_bar.addWidget(self.cb_dash_slice_val)

        self.btn_dash_refresh = QPushButton("🔄 Build Dashboard")
        self.btn_dash_refresh.clicked.connect(lambda _checked=False: self.build_dashboard())
        dash_bar.addWidget(self.btn_dash_refresh)

        self.btn_dash_export = QPushButton("💾 Export Offline HTML...")
        self.btn_dash_export.clicked.connect(lambda _checked=False: self._on_export_dashboard_html())
        dash_bar.addWidget(self.btn_dash_export)

        dash_bar.addStretch()
        dash_layout.addLayout(dash_bar)

        self.dashboard_preview = _SvgHtmlPreviewWidget(self, prefer_svg=False)
        self.dashboard_preview.setOpenExternalLinks(False)
        dash_layout.addWidget(self.dashboard_preview)
        self.tabs.addTab(self.tab_dashboard, "📊 Interactive Dashboard")

        # Tab 6: KNIME DAG Pipeline (knime_pipeline.py)
        self.tab_knime = QWidget()
        knime_layout = QVBoxLayout(self.tab_knime)
        knime_layout.setContentsMargins(4, 4, 4, 4)
        knime_layout.setSpacing(6)

        knime_bar = QHBoxLayout()
        knime_bar.addWidget(QLabel("<b>Add Pipeline Node:</b>"))
        self.cb_knime_node_type = QComboBox()
        self.cb_knime_node_type.addItems([
            "RowFilter", "Normalizer", "GroupBy", "MissingValueHandler", "DuplicateRemover", "ColumnFilter"
        ])
        knime_bar.addWidget(self.cb_knime_node_type)

        self.txt_knime_config = QLineEdit()
        self.txt_knime_config.setPlaceholderText('Node config JSON e.g. {"column": "Yield", "operator": ">", "value": 50}')
        knime_bar.addWidget(self.txt_knime_config)

        self.btn_knime_add = QPushButton("➕ Add Node")
        self.btn_knime_add.clicked.connect(lambda _checked=False: self._on_knime_add_node())
        knime_bar.addWidget(self.btn_knime_add)

        self.btn_knime_run = QPushButton("▶ Run DAG")
        self.btn_knime_run.clicked.connect(lambda _checked=False: self.run_knime_pipeline())
        knime_bar.addWidget(self.btn_knime_run)

        self.btn_knime_apply = QPushButton("📥 Load Output to Grid")
        self.btn_knime_apply.clicked.connect(lambda _checked=False: self._on_knime_load_output())
        knime_bar.addWidget(self.btn_knime_apply)

        self.btn_knime_clear = QPushButton("🗑 Clear DAG")
        self.btn_knime_clear.clicked.connect(lambda _checked=False: self.clear_knime_pipeline())
        knime_bar.addWidget(self.btn_knime_clear)
        knime_layout.addLayout(knime_bar)

        self.txt_knime_output = QTextEdit()
        self.txt_knime_output.setReadOnly(True)
        self.txt_knime_output.setFont(QFont("Consolas", 10))
        knime_layout.addWidget(self.txt_knime_output)
        self.tabs.addTab(self.tab_knime, "⛓ KNIME DAG Pipeline")

        # Tab 7: Opt-In Local Python / Rscript Runner (auto-pins outputs to Asset Shelf!)
        self.tab_script_runner = QWidget()
        scr_layout = QVBoxLayout(self.tab_script_runner)
        scr_layout.setContentsMargins(4, 4, 4, 4)
        scr_layout.setSpacing(6)

        scr_bar = QHBoxLayout()
        scr_bar.addWidget(QLabel("<b>Runtime:</b>"))
        self.cb_script_lang = QComboBox()
        self.cb_script_lang.addItems(["Python", "R (Rscript)"])
        scr_bar.addWidget(self.cb_script_lang)

        self.chk_allow_script_exec = QCheckBox("Allow Local Script Execution (Opt-In)")
        self.chk_allow_script_exec.setChecked(False)
        self.chk_allow_script_exec.setToolTip("Disabled by default for security. Check to run local Python/Rscript subprocesses.")
        scr_bar.addWidget(self.chk_allow_script_exec)

        self.btn_run_script = QPushButton("▶ Run & Pin Outputs")
        self.btn_run_script.clicked.connect(lambda _checked=False: self._on_run_local_script_clicked())
        scr_bar.addWidget(self.btn_run_script)

        self.btn_cancel_script = QPushButton("⏹ Cancel")
        self.btn_cancel_script.setEnabled(False)
        self.btn_cancel_script.clicked.connect(lambda _checked=False: self.cancel_local_script())
        scr_bar.addWidget(self.btn_cancel_script)
        scr_bar.addStretch()
        scr_layout.addLayout(scr_bar)

        scr_split = QSplitter(Qt.Orientation.Horizontal)
        self.txt_script_editor = QTextEdit()
        self.txt_script_editor.setFont(QFont("Consolas", 10))
        self.txt_script_editor.setPlaceholderText(
            "# Active dataset is exported to dataset.csv in the isolated run directory.\n"
            "# Any .png/.svg figures written to the working directory are auto-pinned to the Asset Shelf!\n"
            "import csv\nprint('Ready to analyze dataset.csv')"
        )
        self.txt_script_editor.textChanged.connect(self._on_script_editor_changed)
        scr_split.addWidget(self.txt_script_editor)

        self.txt_script_output = QTextEdit()
        self.txt_script_output.setReadOnly(True)
        self.txt_script_output.setFont(QFont("Consolas", 10))
        scr_split.addWidget(self.txt_script_output)
        scr_split.setSizes([450, 450])
        scr_layout.addWidget(scr_split)
        self.tabs.addTab(self.tab_script_runner, "🐍 Python / R Runner")

        # Tab 8: Offline SQL Studio (Strict Read-Only SQLite + In-Memory Datasets)
        self.sql_studio_panel = SqlStudioPanel(self)
        self.sql_studio_panel.dataset_created.connect(self._on_sql_dataset_created)
        self.sql_studio_panel.insert_table_requested.connect(self.insert_latex_requested.emit)
        self.tabs.addTab(self.sql_studio_panel, "🗄 SQL Studio")

        # Tab 9: Interactive Visual Pivot Table Builder
        self.tab_pivot = QWidget()
        piv_layout = QVBoxLayout(self.tab_pivot)
        piv_layout.setContentsMargins(4, 4, 4, 4)
        piv_layout.setSpacing(6)

        piv_bar1 = QHBoxLayout()
        piv_bar1.setSpacing(6)
        piv_bar1.addWidget(QLabel("<b>Rows:</b>"))
        self.cb_pivot_rows = QComboBox()
        self.cb_pivot_rows.currentTextChanged.connect(self._on_pivot_config_changed)
        piv_bar1.addWidget(self.cb_pivot_rows)

        piv_bar1.addWidget(QLabel("<b>Columns:</b>"))
        self.cb_pivot_cols = QComboBox()
        self.cb_pivot_cols.currentTextChanged.connect(self._on_pivot_config_changed)
        piv_bar1.addWidget(self.cb_pivot_cols)

        piv_bar1.addWidget(QLabel("<b>Values:</b>"))
        self.cb_pivot_vals = QComboBox()
        self.cb_pivot_vals.currentTextChanged.connect(self._on_pivot_config_changed)
        piv_bar1.addWidget(self.cb_pivot_vals)

        piv_bar1.addWidget(QLabel("<b>Aggregation:</b>"))
        self.cb_pivot_agg = QComboBox()
        self.cb_pivot_agg.addItems(["sum", "mean", "count", "min", "max", "median"])
        self.cb_pivot_agg.currentTextChanged.connect(self._on_pivot_config_changed)
        piv_bar1.addWidget(self.cb_pivot_agg)

        self.chk_pivot_totals = QCheckBox("Totals")
        self.chk_pivot_totals.setChecked(True)
        self.chk_pivot_totals.stateChanged.connect(self._on_pivot_config_changed)
        piv_bar1.addWidget(self.chk_pivot_totals)
        piv_bar1.addStretch()
        piv_layout.addLayout(piv_bar1)

        piv_bar2 = QHBoxLayout()
        piv_bar2.setSpacing(6)
        self.btn_pivot_build = QPushButton("▶ Build Pivot")
        self.btn_pivot_build.clicked.connect(lambda _checked=False: self.build_visual_pivot())
        piv_bar2.addWidget(self.btn_pivot_build)

        self.btn_pivot_plot = QPushButton("🎨 Plot Pivot")
        self.btn_pivot_plot.setToolTip("Send Pivot Table into Tableau Plot Studio for immediate charting")
        self.btn_pivot_plot.clicked.connect(lambda _checked=False: self.plot_pivot_table())
        piv_bar2.addWidget(self.btn_pivot_plot)

        self.btn_pivot_export_xlsx = QPushButton("📊 Export .xlsx")
        self.btn_pivot_export_xlsx.setToolTip("Export Pivot Table to native OOXML .xlsx")
        self.btn_pivot_export_xlsx.clicked.connect(lambda _checked=False: self._on_pivot_export_xlsx_dialog())
        piv_bar2.addWidget(self.btn_pivot_export_xlsx)

        self.btn_pivot_export_booktabs = QPushButton("📄 Export Booktabs")
        self.btn_pivot_export_booktabs.setToolTip("Insert Pivot Table as publication booktabs LaTeX")
        self.btn_pivot_export_booktabs.clicked.connect(lambda _checked=False: self.export_pivot_booktabs())
        piv_bar2.addWidget(self.btn_pivot_export_booktabs)
        piv_bar2.addStretch()
        piv_layout.addLayout(piv_bar2)

        self.lbl_pivot_status = QLabel("Load a dataset and select Rows, Columns, Values, and Aggregation.")
        piv_layout.addWidget(self.lbl_pivot_status)

        self.pivot_grid = QTableWidget()
        self.pivot_grid.setAlternatingRowColors(True)
        self.pivot_grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        piv_layout.addWidget(self.pivot_grid)
        self.tabs.addTab(self.tab_pivot, "🔀 Pivot Table Builder")

        main_layout.addWidget(self.tabs)

    def _on_script_editor_changed(self, *_args):
        self._mark_dirty()

    def _wrap_plot_html(self, svg: str) -> str:
        """Wraps an SVG figure with a 3-theme-aware desk surround and clean paper card frame."""
        theme_mode = normalize_theme_mode(mode=getattr(self, "_theme_mode", None), dark=getattr(self, "_is_dark_theme", True))
        t = get_theme_tokens(dark=(theme_mode == "dark"), mode=theme_mode)
        if theme_mode == "sepia":
            body_bg = t["surface"]
            frame_bg = "#fffcf5"
            frame_border = t["border"]
            shadow = "0 4px 10px rgba(47,37,27,0.12)"
        elif theme_mode == "dark":
            body_bg = "#0f172a"
            frame_bg = "#ffffff"
            frame_border = t["border"]
            shadow = "0 4px 12px rgba(0,0,0,0.45)"
        else:
            body_bg = "#f8fafc"
            frame_bg = "#ffffff"
            frame_border = t["border"]
            shadow = "0 4px 6px -1px rgba(0,0,0,0.1)"
        # Keep a crisp light paper frame around the SVG so dark-ink publication axes remain readable.
        return f"""
        <html>
        <body style="margin:0; padding:12px; background:{body_bg}; display:flex; align-items:center; justify-content:center;">
            <div style="background:{frame_bg}; border:1px solid {frame_border}; border-radius:8px; box-shadow:{shadow}; padding:10px;">
                {svg}
            </div>
        </body>
        </html>
        """

    def _render_dashboard_fallback_html(self, dash: ReactiveDashboard) -> str:
        """Renders a QTextDocument-safe HTML table summary of a ReactiveDashboard for non-WebEngine Qt."""
        theme_mode = normalize_theme_mode(mode=getattr(self, "_theme_mode", None), dark=getattr(self, "_is_dark_theme", True))
        t = get_theme_tokens(dark=(theme_mode == "dark"), mode=theme_mode)
        kpi_cells = []
        for card in dash.kpi_cards:
            kpi_cells.append(
                f"<td style='background:{t['card_bg']}; border:1px solid {t['border']}; padding:10px 14px;'>"
                f"<div style='color:{t['text_muted']}; font-size:10px; font-weight:bold;'>{html_lib.escape(str(card.title))}</div>"
                f"<div style='color:{t['text']}; font-size:18px; font-weight:bold; margin-top:4px;'>{html_lib.escape(str(card.formatted_value()))}</div>"
                f"</td>"
            )
        kpi_row = f"<table width='100%' cellspacing='6' cellpadding='0'><tr>{''.join(kpi_cells)}</tr></table>" if kpi_cells else ""
        hdrs = "".join(
            f"<th align='left' style='background:{t['surface_alt']}; color:{t['text']}; padding:6px 8px; border:1px solid {t['border']};'>"
            f"{html_lib.escape(str(c))}</th>"
            for c in dash.filtered_dataset.columns
        )
        rows = "".join(
            "<tr>" + "".join(
                f"<td style='padding:5px 8px; border:1px solid {t['border']}; color:{t['text']};'>{html_lib.escape(str(v))}</td>"
                for v in r
            ) + "</tr>"
            for r in dash.filtered_dataset.rows[:20]
        )
        return (
            f"<html><body style='background:{t['editor_bg']}; color:{t['text']}; font-family:sans-serif; padding:12px;'>"
            f"<h2 style='margin:0 0 8px 0; color:{t['text']};'>{html_lib.escape(dash.name)}</h2>"
            f"<p style='color:{t['text_muted']}; font-size:11px; margin:0 0 10px 0;'>"
            f"Filtered Data View ({len(dash.filtered_dataset.rows)} records)</p>"
            f"{kpi_row}"
            f"<table width='100%' cellspacing='0' cellpadding='0' style='border-collapse:collapse; margin-top:12px; font-size:11px;'>"
            f"<thead><tr>{hdrs}</tr></thead><tbody>{rows}</tbody></table>"
            f"</body></html>"
        )

    def apply_theme(self, dark: Any = True, mode: Optional[str] = None) -> None:
        """Synchronizes Data Studio surfaces, grids, inputs, buttons, and previews via get_theme_tokens (Light/Dark/Book Sepia #faf4e6 / #f5eedf)."""
        if isinstance(dark, str) and mode is None:
            mode = dark
            dark = (mode.strip().lower() == "dark")
        self._theme_mode = normalize_theme_mode(mode=mode, dark=bool(dark))
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(dark=self._is_dark_theme, mode=self._theme_mode)

        if self._theme_mode == "sepia":
            stats_bg = t["surface"]
            preview_bg = t["editor_bg"]
            box_bg = t["editor_bg"]
            grid_bg = t["editor_bg"]
            grid_alt = t["surface"]
            hdr_bg = t["bg"]
            input_bg = t["input_bg"]
        elif self._is_dark_theme:
            stats_bg = "#1e293b"
            preview_bg = "#0f172a"
            box_bg = "#0f172a"
            grid_bg = "#0f172a"
            grid_alt = t["surface"]
            hdr_bg = t["surface_alt"]
            input_bg = t["input_bg"]
        else:
            stats_bg = "#f8fafc"
            preview_bg = "#f8fafc"
            box_bg = "#f8fafc"
            grid_bg = "#ffffff"
            grid_alt = "#f8fafc"
            hdr_bg = t["surface_alt"]
            input_bg = t["input_bg"]

        self.setStyleSheet(
            f"DataStudioWidget, QWidget {{ background-color: {t['bg']}; color: {t['text']}; }}"
        )
        if hasattr(self, "lbl_status"):
            self.lbl_status.setStyleSheet(f"color: {t['text_muted']}; background: transparent; font-size: 11px;")
        if hasattr(self, "lbl_col_stats"):
            self.lbl_col_stats.setStyleSheet(
                f"background-color: {stats_bg}; border: 1px solid {t['border']}; padding: 4px 8px; "
                f"border-radius: 4px; color: {t['text']}; font-size: 11px;"
            )
        if hasattr(self, "plot_preview"):
            self.plot_preview.setStyleSheet(
                f"background-color: {preview_bg}; border: 1px solid {t['border']}; border-radius: 6px; color: {t['text']};"
            )
        box_css = f"background-color: {box_bg}; color: {t['text']}; border: 1px solid {t['border']}; border-radius: 4px;"
        for attr in ("txt_math_input", "txt_math_output", "dashboard_preview", "txt_knime_output", "txt_script_editor", "txt_script_output"):
            if hasattr(self, attr):
                getattr(self, attr).setStyleSheet(box_css)

        input_css = (
            f"background-color: {input_bg}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; padding: 3px 6px;"
        )
        for attr in (
            "txt_search",
            "txt_title",
            "txt_subtitle",
            "txt_fig_short_caption",
            "txt_fig_full_caption",
            "txt_table_short_caption",
            "txt_table_full_caption",
            "txt_ref_lines",
            "txt_annotations",
            "txt_wb_formula",
            "txt_knime_config",
            "txt_plot_filter",
            "txt_calc_field_name",
            "txt_calc_field_formula",
            "cb_size_col",
            "cb_panel_rowspan",
            "cb_panel_colspan",
            "cb_pivot_rows",
            "cb_pivot_cols",
            "cb_pivot_vals",
            "cb_pivot_agg",
        ):
            if hasattr(self, attr):
                getattr(self, attr).setStyleSheet(input_css)

        table_css = (
            f"QTableWidget {{ background-color: {grid_bg}; alternate-background-color: {grid_alt}; "
            f"color: {t['text']}; gridline-color: {t['border']}; border: 1px solid {t['border']}; "
            f"selection-background-color: {t['selection_bg']}; selection-color: {t['selection_text']}; }}"
            f"QHeaderView::section {{ background-color: {hdr_bg}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; padding: 4px 8px; font-weight: bold; }}"
        )
        for attr in ("grid", "wb_grid", "pivot_grid"):
            if hasattr(self, attr):
                getattr(self, attr).setStyleSheet(table_css)

        primary_btn = (
            f"QPushButton {{ background-color: {t['accent']}; color: #ffffff; font-weight: bold; "
            f"border: 1px solid {t['accent_pressed']}; padding: 4px 10px; border-radius: 4px; }}"
            f"QPushButton:hover {{ background-color: {t['accent_hover']}; }}"
        )
        success_btn = (
            f"QPushButton {{ background-color: {t['success']}; color: #ffffff; font-weight: bold; "
            f"border: 1px solid {t['border']}; padding: 4px 10px; border-radius: 4px; }}"
        )
        warn_btn = (
            f"QPushButton {{ background-color: {t['warning']}; color: #ffffff; font-weight: bold; "
            f"border: 1px solid {t['border']}; padding: 4px 10px; border-radius: 4px; }}"
        )
        subtle_btn = (
            f"QPushButton {{ background-color: {t['surface_alt']}; color: {t['text']}; font-weight: 600; "
            f"border: 1px solid {t['border']}; padding: 4px 10px; border-radius: 4px; }}"
            f"QPushButton:hover {{ background-color: {t['hover_bg']}; border-color: {t['accent']}; }}"
        )
        for attr in ("btn_open", "btn_save", "btn_composer_add", "btn_export_xlsx", "btn_add_calc_field"):
            if hasattr(self, attr):
                getattr(self, attr).setStyleSheet(primary_btn)
        for attr in (
            "btn_arc",
            "btn_pov",
            "btn_copy_table_latex",
            "btn_export_table_docx",
            "btn_copy_fig_markup",
            "btn_save_pdf",
            "btn_open_mpl_code",
            "btn_toggle_composer",
            "btn_composer_up",
            "btn_composer_down",
            "btn_composer_remove",
            "btn_composer_clear",
            "btn_wb_export_xlsx",
            "btn_pivot_export_xlsx",
            "btn_pivot_export_booktabs",
            "btn_assign_x",
            "btn_assign_y",
            "btn_assign_color",
            "btn_assign_size",
            "btn_assign_filter",
        ):
            if hasattr(self, attr):
                getattr(self, attr).setStyleSheet(subtle_btn)
        for attr in (
            "btn_plot_insert",
            "btn_run_math",
            "btn_knime_run",
            "btn_run_script",
            "btn_composer_compose",
            "btn_composer_insert_latex",
            "btn_pivot_build",
            "btn_pivot_plot",
        ):
            if hasattr(self, attr):
                getattr(self, attr).setStyleSheet(success_btn)
        for attr in ("btn_pin_table", "btn_pin_plot", "btn_pin_math"):
            if hasattr(self, attr):
                getattr(self, attr).setStyleSheet(warn_btn)

        group_css = (
            f"QGroupBox {{ background-color: {t['surface']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 6px; margin-top: 8px; padding-top: 10px; font-weight: 600; }}"
            f"QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; color: {t['text']}; }}"
        )
        for grp_attr in ("plot_form_group", "composer_group", "pill_shelves_group", "calc_field_group"):
            if hasattr(self, grp_attr):
                getattr(self, grp_attr).setStyleSheet(group_css)
        list_css = (
            f"QListWidget {{ background-color: {grid_bg}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; }}"
            f"QListWidget::item:selected {{ background-color: {t['selection_bg']}; color: {t['selection_text']}; }}"
        )
        for lst_attr in ("lst_composer_panels", "lst_field_pills"):
            if hasattr(self, lst_attr):
                getattr(self, lst_attr).setStyleSheet(list_css)
        shelf_css = (
            f"background-color: {input_bg}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px;"
        )
        for sh_attr in ("shelf_x", "shelf_y", "shelf_color", "shelf_size", "shelf_filter"):
            if hasattr(self, sh_attr):
                getattr(self, sh_attr).setStyleSheet(shelf_css)
        for attr in ("cb_composer_layout", "cb_composer_size"):
            if hasattr(self, attr):
                getattr(self, attr).setStyleSheet(input_css)
        for attr in ("lbl_composer_count", "lbl_composer_status", "lbl_calc_field_status", "lbl_pivot_status"):
            if hasattr(self, attr):
                getattr(self, attr).setStyleSheet(f"color: {t['text_muted']}; background: transparent; font-size: 11px;")
        if hasattr(self, "sql_studio_panel"):
            self.sql_studio_panel.apply_theme(self._theme_mode)
        if hasattr(self, "_shelf_scroll"):
            self._shelf_scroll.setStyleSheet(f"QScrollArea {{ background-color: {t['bg']}; border: none; }}")

        if getattr(self, "_last_rendered_svg", "") and hasattr(self, "plot_preview"):
            self.plot_preview.set_svg(self._last_rendered_svg, html_wrapper=self._wrap_plot_html(self._last_rendered_svg))
        if getattr(self, "dashboard", None) is not None and hasattr(self, "dashboard_preview"):
            full_html = self.dashboard.render_html_dashboard()
            self.dashboard_preview.set_dashboard_html(full_html, self._render_dashboard_fallback_html(self.dashboard))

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

    @staticmethod
    def _sanitize_json_val(val: Any) -> Any:
        if isinstance(val, float) and not math.isfinite(val):
            return None
        if isinstance(val, (str, int, float, bool)) or val is None:
            return val
        return str(val)

    def _serialize_workbook(self) -> Dict[str, Any]:
        """Serializes all CalcWorkbook sheets, cells, and formulas to JSON-safe dicts."""
        sheets_out: Dict[str, Any] = {}
        for s_name, sheet in self.workbook.sheets.items():
            cells = []
            for (r, c), cell in sorted(sheet._grid.items()):
                if cell.value is None and not cell.formula:
                    continue
                cells.append({
                    "row": int(r),
                    "col": int(c),
                    "value": self._sanitize_json_val(cell.value),
                    "formula": cell.formula,
                })
            sheets_out[s_name] = {
                "max_row": int(sheet.max_row),
                "max_col": int(sheet.max_col),
                "cells": cells,
            }
        return {
            "name": self.workbook.name,
            "active_sheet_name": self.workbook.active_sheet_name,
            "sheets": sheets_out,
        }

    def _has_workbook_content(self) -> bool:
        if list(self.workbook.sheets.keys()) != ["Sheet1"]:
            return True
        sh = self.workbook.sheets.get("Sheet1")
        if sh is None:
            return False
        return any((cell.value is not None or cell.formula) for cell in sh._grid.values())

    def _restore_workbook(self, payload: Any) -> None:
        if not isinstance(payload, dict):
            return
        sheets_map = payload.get("sheets")
        if not isinstance(sheets_map, dict) or not sheets_map:
            return
        wb = CalcWorkbook(str(payload.get("name") or "Workbook"))
        wb.sheets.clear()
        for s_name, s_data in sheets_map.items():
            if not isinstance(s_name, str) or not isinstance(s_data, dict):
                continue
            sheet = wb.add_sheet(s_name)
            for cell_d in s_data.get("cells") or []:
                if not isinstance(cell_d, dict):
                    continue
                try:
                    r = int(cell_d.get("row", 0))
                    c = int(cell_d.get("col", 0))
                    if r >= 0 and c >= 0:
                        sheet.set_cell(r, c, cell_d.get("value"), formula=cell_d.get("formula"))
                except (ValueError, TypeError) as exc:
                    log_suppressed(logger, f"Skipping malformed workbook cell in sheet '{s_name}'", exc)
        if not wb.sheets:
            wb.add_sheet("Sheet1")
        active_name = payload.get("active_sheet_name")
        wb.active_sheet_name = active_name if active_name in wb.sheets else next(iter(wb.sheets.keys()))
        self.workbook = wb
        if hasattr(self, "cb_wb_sheets"):
            self.cb_wb_sheets.blockSignals(True)
            self.cb_wb_sheets.clear()
            self.cb_wb_sheets.addItems(list(self.workbook.sheets.keys()))
            self.cb_wb_sheets.setCurrentText(self.workbook.active_sheet_name)
            self.cb_wb_sheets.blockSignals(False)
        self.workbook.evaluate_all()
        self._refresh_workbook_grid()

    def get_workspace_state(self) -> Dict[str, Any]:
        """Captures full serializable Data Studio state (dataset, plot, math, workbook, KNIME, script)."""
        plot_config = {
            "chart_type": self._safe_combo_text("cb_chart_type", "Bar Chart"),
            "x_col": self._safe_combo_text("cb_x_col", ""),
            "y_col": self._safe_combo_text("cb_y_col", "(None)"),
            "color_col": self._safe_combo_text("cb_color_col", "(None)"),
            "agg_func": self._safe_combo_text("cb_agg", "Sum"),
            "palette": self._safe_combo_text("cb_palette", "Tableau10"),
            "title": self._safe_line_text("txt_title", "Dynamic Visual Analytics"),
            "subtitle": self._safe_line_text("txt_subtitle", ""),
            "short_caption": self._safe_line_text("txt_fig_short_caption", ""),
            "caption": self._safe_line_text("txt_fig_full_caption", ""),
            "ref_lines": self._safe_line_text("txt_ref_lines", ""),
            "annotations": self._safe_line_text("txt_annotations", ""),
            "show_grid": self._safe_check_state("chk_grid", True),
            "show_labels": self._safe_check_state("chk_labels", False),
            "log_x": self._safe_check_state("chk_log_x", False),
            "log_y": self._safe_check_state("chk_log_y", False),
        }
        script_code = self.txt_script_editor.toPlainText() if hasattr(self, "txt_script_editor") else ""
        composer_panels = [
            {
                "label": str(p.get("label", "")),
                "title": str(p.get("title", "")),
                "chart_type": str(p.get("chart_type", "")),
                "svg": str(p.get("svg", "")),
                "dataset_name": str(p.get("dataset_name", "")),
                "rowspan": int(p.get("rowspan", 1)),
                "colspan": int(p.get("colspan", 1)),
            }
            for p in getattr(self, "_panel_tray", [])
            if isinstance(p, dict) and str(p.get("svg", "")).strip()
        ]
        return {
            "schema_version": 2,
            "updated_at": time.time(),
            "current_file_path": self.current_file_path,
            "filter_text": self._safe_line_text("txt_search", ""),
            "dataset": self.dataset.to_dict() if self.dataset is not None else None,
            "plot_config": plot_config,
            "table_short_caption": self._safe_line_text("txt_table_short_caption", ""),
            "table_full_caption": self._safe_line_text("txt_table_full_caption", ""),
            "last_math_report": getattr(self, "_last_math_report", ""),
            "workbook": self._serialize_workbook(),
            "knime_steps": [dict(s) for s in self._knime_steps],
            "script_editor": {
                "language": self._safe_combo_text("cb_script_lang", "Python"),
                "code": script_code,
            },
            "composer_panels": composer_panels,
            "composer_layout": self._safe_combo_text("cb_composer_layout", "Auto"),
            "composer_size": self._safe_combo_text("cb_composer_size", "Default (Auto px)"),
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

        for key, attr in (
            ("title", "txt_title"),
            ("subtitle", "txt_subtitle"),
            ("short_caption", "txt_fig_short_caption"),
            ("caption", "txt_fig_full_caption"),
            ("ref_lines", "txt_ref_lines"),
            ("annotations", "txt_annotations"),
        ):
            val_s = plot_cfg.get(key)
            w_line = getattr(self, attr, None)
            if isinstance(val_s, str) and w_line is not None:
                w_line.blockSignals(True)
                w_line.setText(val_s)
                w_line.blockSignals(False)

        for key, attr in (
            ("show_grid", "chk_grid"),
            ("show_labels", "chk_labels"),
            ("log_x", "chk_log_x"),
            ("log_y", "chk_log_y"),
        ):
            val_b = plot_cfg.get(key)
            w_chk = getattr(self, attr, None)
            if isinstance(val_b, bool) and w_chk is not None:
                w_chk.blockSignals(True)
                w_chk.setChecked(val_b)
                w_chk.blockSignals(False)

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
            self._panel_tray = []
            self._panel_tray_auto_labels = []
            self._is_dirty = False
            self.workbook = CalcWorkbook("Workbook")
            self.dashboard = None
            self._knime_steps = []
            self._last_knime_output = None
            self.knime_pipeline = KnimePipeline("Data Studio DAG")
            self._loaded_datasets = {}
            self._last_pivot_dataset = None
            self._shelf_assignments = {"x": "", "y": "", "color": "", "size": "", "filter": ""}
            if hasattr(self, "sql_studio_panel"):
                self.sql_studio_panel.engine.clear_datasets()
                self.sql_studio_panel._datasets_cache.clear()
                self.sql_studio_panel.refresh_schema_tree()

            if hasattr(self, "grid"):
                self.grid.blockSignals(True)
                self.grid.clear()
                self.grid.setRowCount(0)
                self.grid.setColumnCount(0)
                self.grid.blockSignals(False)

            if hasattr(self, "cb_wb_sheets"):
                self.cb_wb_sheets.blockSignals(True)
                self.cb_wb_sheets.clear()
                self.cb_wb_sheets.addItems(list(self.workbook.sheets.keys()))
                self.cb_wb_sheets.blockSignals(False)
            if hasattr(self, "wb_grid"):
                self.wb_grid.blockSignals(True)
                self.wb_grid.clear()
                self.wb_grid.setRowCount(0)
                self.wb_grid.setColumnCount(0)
                self.wb_grid.blockSignals(False)

            if hasattr(self, "txt_knime_output"):
                self.txt_knime_output.setPlainText("")
            if hasattr(self, "txt_script_editor"):
                self.txt_script_editor.blockSignals(True)
                self.txt_script_editor.setPlainText("")
                self.txt_script_editor.blockSignals(False)
            if hasattr(self, "txt_script_output"):
                self.txt_script_output.setPlainText("")
            if hasattr(self, "cb_script_lang"):
                self.cb_script_lang.blockSignals(True)
                self.cb_script_lang.setCurrentText("Python")
                self.cb_script_lang.blockSignals(False)
            if hasattr(self, "dashboard_preview"):
                self.dashboard_preview.setHtml("")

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

            for cb_name in (
                "cb_x_col",
                "cb_y_col",
                "cb_color_col",
                "cb_size_col",
                "cb_pivot_rows",
                "cb_pivot_cols",
                "cb_pivot_vals",
            ):
                cb = getattr(self, cb_name, None)
                if cb is not None:
                    cb.blockSignals(True)
                    cb.clear()
                    cb.blockSignals(False)

            if hasattr(self, "txt_plot_filter"):
                self.txt_plot_filter.blockSignals(True)
                self.txt_plot_filter.setText("")
                self.txt_plot_filter.blockSignals(False)
            if hasattr(self, "lst_field_pills"):
                self.lst_field_pills.set_columns([])
            for sh_attr in ("shelf_x", "shelf_y", "shelf_color", "shelf_size", "shelf_filter"):
                if hasattr(self, sh_attr):
                    getattr(self, sh_attr).set_pill("")
            if hasattr(self, "pivot_grid"):
                self.pivot_grid.blockSignals(True)
                self.pivot_grid.clear()
                self.pivot_grid.setRowCount(0)
                self.pivot_grid.setColumnCount(0)
                self.pivot_grid.blockSignals(False)
            if hasattr(self, "lbl_pivot_status"):
                self.lbl_pivot_status.setText("Load a dataset and select Rows, Columns, Values, and Aggregation.")

            self._apply_plot_config({
                "chart_type": "Bar Chart",
                "agg_func": "Sum",
                "palette": "Tableau10",
                "title": "Dynamic Visual Analytics",
                "subtitle": "",
                "short_caption": "",
                "caption": "",
                "ref_lines": "",
                "annotations": "",
                "show_grid": True,
                "show_labels": False,
                "log_x": False,
                "log_y": False,
            })
            for cap_attr in ("txt_table_short_caption", "txt_table_full_caption"):
                w_cap = getattr(self, cap_attr, None)
                if w_cap is not None:
                    w_cap.blockSignals(True)
                    w_cap.setText("")
                    w_cap.blockSignals(False)

            if hasattr(self, "plot_preview"):
                self.plot_preview.setHtml("")
            if hasattr(self, "cb_composer_layout"):
                self.cb_composer_layout.blockSignals(True)
                self.cb_composer_layout.setCurrentText("Auto")
                self.cb_composer_layout.blockSignals(False)
            if hasattr(self, "cb_composer_size"):
                self.cb_composer_size.blockSignals(True)
                self.cb_composer_size.setCurrentText("Default (Auto px)")
                self.cb_composer_size.blockSignals(False)
            self._refresh_composer_list(select_row=-1)
            if hasattr(self, "lbl_composer_status"):
                self.lbl_composer_status.setText("Add plots from any chart type or dataset, then click Compose Multi-Panel.")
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
        has_wb = self._has_workbook_content()
        has_knime = bool(self._knime_steps)
        has_script = bool(self.txt_script_editor.toPlainText().strip()) if hasattr(self, "txt_script_editor") else False
        has_composer = bool(getattr(self, "_panel_tray", []))
        has_existing = os.path.exists(workspace_path)
        if not has_dataset and not has_math and not has_wb and not has_knime and not has_script and not has_composer and not has_existing:
            self._is_dirty = False
            return None

        state = self.get_workspace_state()
        atomic_write(workspace_path, json.dumps(state, indent=2, ensure_ascii=False))

        if self.dataset is not None:
            TabularDataLoader.save_csv(self.dataset, csv_path)
        elif os.path.exists(csv_path):
            try:
                os.remove(csv_path)
            except OSError as exc:
                log_suppressed(logger, f"Failed removing stale CSV snapshot {csv_path}", exc)

        self._is_dirty = False
        if self.dataset is not None and hasattr(self, "lbl_status"):
            self.lbl_status.setText(
                f"<b>{self.dataset.name}</b>: {self.dataset.row_count:,} rows × {self.dataset.col_count} columns | "
                f"Path: {self.current_file_path or 'Project Workspace'}"
            )
        return workspace_path

    def restore_workspace_state(self, data: Any) -> bool:
        """Restores Data Studio state (dataset, plot config, filter, math, workbook, KNIME, script) from dict."""
        if not isinstance(data, dict):
            self._is_dirty = False
            return False

        self._reset_workspace_state()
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

            for key_c, attr_c in (
                ("table_short_caption", "txt_table_short_caption"),
                ("table_full_caption", "txt_table_full_caption"),
            ):
                val_c = data.get(key_c)
                w_c = getattr(self, attr_c, None)
                if isinstance(val_c, str) and w_c is not None:
                    w_c.blockSignals(True)
                    w_c.setText(val_c)
                    w_c.blockSignals(False)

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

            wb_payload = data.get("workbook")
            if isinstance(wb_payload, dict):
                self._restore_workbook(wb_payload)

            knime_steps = data.get("knime_steps")
            if isinstance(knime_steps, list):
                valid_steps = [
                    dict(s) for s in knime_steps
                    if isinstance(s, dict) and isinstance(s.get("type"), str)
                ]
                self._knime_steps = valid_steps
                if valid_steps:
                    self._render_knime_status()

            script_payload = data.get("script_editor")
            if isinstance(script_payload, dict):
                lang = script_payload.get("language")
                code = script_payload.get("code")
                if isinstance(lang, str) and lang and hasattr(self, "cb_script_lang"):
                    self.cb_script_lang.blockSignals(True)
                    self.cb_script_lang.setCurrentText(lang)
                    self.cb_script_lang.blockSignals(False)
                if isinstance(code, str) and hasattr(self, "txt_script_editor"):
                    self.txt_script_editor.blockSignals(True)
                    self.txt_script_editor.setPlainText(code)
                    self.txt_script_editor.blockSignals(False)

            comp_layout = data.get("composer_layout")
            if isinstance(comp_layout, str) and comp_layout and hasattr(self, "cb_composer_layout"):
                self.cb_composer_layout.blockSignals(True)
                self.cb_composer_layout.setCurrentText(comp_layout)
                self.cb_composer_layout.blockSignals(False)

            comp_size = data.get("composer_size")
            if isinstance(comp_size, str) and comp_size and hasattr(self, "cb_composer_size"):
                self.cb_composer_size.blockSignals(True)
                self.cb_composer_size.setCurrentText(comp_size)
                self.cb_composer_size.blockSignals(False)

            comp_panels = data.get("composer_panels")
            if isinstance(comp_panels, list):
                restored_tray: List[Dict[str, Any]] = []
                restored_auto: List[bool] = []
                for idx, entry in enumerate(comp_panels):
                    if not isinstance(entry, dict):
                        continue
                    svg_val = entry.get("svg")
                    if not isinstance(svg_val, str) or not svg_val.strip():
                        continue
                    expected_auto = chr(ord("A") + (idx % 26))
                    lbl_val = str(entry.get("label") or expected_auto).strip() or expected_auto
                    restored_tray.append({
                        "label": lbl_val,
                        "title": str(entry.get("title") or "Visual Analytics"),
                        "chart_type": str(entry.get("chart_type") or ""),
                        "svg": svg_val,
                        "dataset_name": str(entry.get("dataset_name") or ""),
                        "rowspan": max(1, int(entry.get("rowspan", 1))),
                        "colspan": max(1, int(entry.get("colspan", 1))),
                    })
                    restored_auto.append(lbl_val == expected_auto)
                self._panel_tray = restored_tray
                self._panel_tray_auto_labels = restored_auto
                self._refresh_composer_list(select_row=0 if restored_tray else -1)

            if self.dataset is not None:
                self._render_current_plot()

            self._is_dirty = False
            return True
        except Exception as exc:
            log_suppressed(logger, "Failed to restore Data Studio workspace state", exc)
            self._reset_workspace_state()
            return False
        finally:
            self._is_restoring = False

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

        return self.restore_workspace_state(data)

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

        # Track and auto-sync into Offline SQL Studio
        ds_key = dataset.name or "Dataset"
        self._loaded_datasets[ds_key] = dataset
        if hasattr(self, "sql_studio_panel"):
            self.sql_studio_panel.sync_datasets(self._loaded_datasets)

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

        try:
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
        except ValueError as exc:
            log_suppressed(logger, f"Unsupported or invalid dataset file {file_path}", exc)
            if hasattr(self, "lbl_status"):
                self.lbl_status.setText(f"<b>Unsupported file:</b> {html_lib.escape(str(exc))}")
            QMessageBox.warning(self, "Unsupported Format", str(exc))
        except Exception as exc:
            log_suppressed(logger, f"Failed to load dataset file {file_path}", exc)
            QMessageBox.critical(self, "Load Error", f"Failed to load dataset:\n{exc}")

    def _populate_grid(self, dataset: TabularDataset, row_indices: Optional[List[int]] = None):
        # Guard with both _is_populating and blockSignals so bulk cell insertion does
        # not emit per-cell itemChanged events or mark the workspace dirty.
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
            # Suppress itemChanged recursion while writing the evaluated value back.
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
        # Translate filtered grid selection to the backing dataset row before mutating.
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

    def _on_cell_selected(self, row: int = -1, col: int = -1, *_args):
        if not self.dataset or col < 0 or col >= len(self.dataset.columns):
            return
        col_name = self.dataset.columns[col]
        meta = self.dataset.get_stats(col_name)
        self.lbl_col_stats.setText(f"<b>{col_name}</b>: {meta.summary_string()}")

    def _update_shelves(self, dataset: TabularDataset):
        cols = dataset.columns
        all_cbs = [self.cb_x_col, self.cb_y_col, self.cb_color_col]
        for extra_attr in ("cb_size_col", "cb_pivot_rows", "cb_pivot_cols", "cb_pivot_vals"):
            cb_extra = getattr(self, extra_attr, None)
            if cb_extra is not None:
                all_cbs.append(cb_extra)
        for cb in all_cbs:
            cb.blockSignals(True)
            cb.clear()

        self.cb_x_col.addItems(cols)
        self.cb_y_col.addItems(["(None)"] + cols)
        self.cb_color_col.addItems(["(None)"] + cols)
        if hasattr(self, "cb_size_col"):
            self.cb_size_col.addItems(["(None)"] + cols)
        if hasattr(self, "cb_pivot_rows"):
            self.cb_pivot_rows.addItems(cols)
        if hasattr(self, "cb_pivot_cols"):
            self.cb_pivot_cols.addItems(["(None)"] + cols)
        if hasattr(self, "cb_pivot_vals"):
            self.cb_pivot_vals.addItems(cols)

        # Smart defaults: first categorical for X/Rows, first numeric for Y/Values
        num_cols = [c for c in cols if dataset.col_types.get(c) == "numeric"]
        cat_cols = [c for c in cols if dataset.col_types.get(c) != "numeric"]

        default_x = cat_cols[0] if cat_cols else (cols[0] if cols else "")
        default_y = num_cols[0] if num_cols else (cols[1] if len(cols) > 1 else "(None)")

        if default_x:
            self.cb_x_col.setCurrentText(default_x)
            if hasattr(self, "cb_pivot_rows"):
                self.cb_pivot_rows.setCurrentText(default_x)

        if default_y and default_y != "(None)":
            self.cb_y_col.setCurrentText(default_y)
            if hasattr(self, "cb_pivot_vals"):
                self.cb_pivot_vals.setCurrentText(default_y)
        elif cols and hasattr(self, "cb_pivot_vals"):
            self.cb_pivot_vals.setCurrentText(cols[0])

        if hasattr(self, "cb_pivot_cols"):
            self.cb_pivot_cols.setCurrentText("(None)")

        for cb in all_cbs:
            cb.blockSignals(False)

        if hasattr(self, "lst_field_pills"):
            self.lst_field_pills.set_columns(cols, dataset.col_types)
        self._sync_shelf_badges()

    def _sync_shelf_badges(self) -> None:
        """Synchronizes Tableau pill shelf badges with current combo/filter selections."""
        mapping = (
            ("x", "shelf_x", self._safe_combo_text("cb_x_col", "")),
            ("y", "shelf_y", self._safe_combo_text("cb_y_col", "")),
            ("color", "shelf_color", self._safe_combo_text("cb_color_col", "")),
            ("size", "shelf_size", self._safe_combo_text("cb_size_col", "")),
            ("filter", "shelf_filter", self._safe_line_text("txt_plot_filter", "")),
        )
        for key, attr, val in mapping:
            clean = "" if val in ("", "(None)") else val
            self._shelf_assignments[key] = clean
            if hasattr(self, attr):
                getattr(self, attr).set_pill(clean)

    def _assign_selected_pill(self, shelf_key: str) -> bool:
        if not hasattr(self, "lst_field_pills"):
            return False
        col_name = self.lst_field_pills.selected_column()
        if not col_name:
            return False
        return self.assign_field_to_shelf(shelf_key, col_name)

    def assign_field_to_shelf(self, shelf: str, column: str) -> bool:
        """Assigns (or clears) a dataset field on Tableau shelf 'x'|'y'|'color'|'size'|'filter'."""
        key = str(shelf or "").strip().lower()
        col = str(column or "").strip()
        if key not in ("x", "y", "color", "size", "filter"):
            return False
        if col and self.dataset is not None and col not in self.dataset.columns and key != "filter":
            return False

        if key == "x":
            if col:
                self.cb_x_col.setCurrentText(col)
        elif key == "y":
            self.cb_y_col.setCurrentText(col or "(None)")
        elif key == "color":
            self.cb_color_col.setCurrentText(col or "(None)")
        elif key == "size" and hasattr(self, "cb_size_col"):
            self.cb_size_col.setCurrentText(col or "(None)")
        elif key == "filter" and hasattr(self, "txt_plot_filter"):
            if not col:
                self.txt_plot_filter.setText("")
            elif any(op in col for op in ("==", "!=", ">=", "<=", ">", "<")):
                self.txt_plot_filter.setText(col)
            else:
                sample_val = ""
                if self.dataset is not None and col in self.dataset.columns:
                    vals = [v for v in self.dataset.get_column_values(col) if not TabularDataset._is_missing_value(v)]
                    if vals:
                        sample_val = str(vals[0])
                self.txt_plot_filter.setText(f"{col} == {sample_val}" if sample_val else col)

        self._sync_shelf_badges()
        self._render_current_plot()
        return True

    def _filter_dataset_for_plot(self, dataset: TabularDataset) -> TabularDataset:
        """Applies optional Plot Studio Filter shelf expression without mutating self.dataset."""
        expr = self._safe_line_text("txt_plot_filter", "").strip()
        if not expr:
            return dataset

        for op_sym in ("==", "!=", ">=", "<=", ">", "<"):
            if op_sym in expr:
                left, right = [p.strip() for p in expr.split(op_sym, 1)]
                col_name = left.strip("[]")
                if col_name not in dataset.columns:
                    return dataset
                rhs_clean = right.strip().strip('"').strip("'")
                rhs_num = TabularDataset._to_float_or_none(rhs_clean)

                def _pred(row_dict: Dict[str, Any], _c=col_name, _op=op_sym, _rs=rhs_clean, _rn=rhs_num) -> bool:
                    raw = row_dict.get(_c)
                    if _rn is not None:
                        lv = TabularDataset._to_float_or_none(raw)
                        if lv is None:
                            return False
                        if _op == "==": return lv == _rn
                        if _op == "!=": return lv != _rn
                        if _op == ">=": return lv >= _rn
                        if _op == "<=": return lv <= _rn
                        if _op == ">": return lv > _rn
                        if _op == "<": return lv < _rn
                    ls = "" if raw is None else str(raw).strip()
                    if _op == "==": return ls.lower() == _rs.lower()
                    if _op == "!=": return ls.lower() != _rs.lower()
                    if _op == ">=": return ls >= _rs
                    if _op == "<=": return ls <= _rs
                    if _op == ">": return ls > _rs
                    if _op == "<": return ls < _rs
                    return True

                filtered = dataset.filter_rows(_pred)
                return filtered if filtered.row_count > 0 else dataset

        q_low = expr.lower()
        filtered = dataset.filter_rows(
            lambda rd: any(q_low in str(v).lower() for v in rd.values() if v is not None)
        )
        return filtered if filtered.row_count > 0 else dataset

    def add_calculated_field(self, name: str, formula: str) -> TabularDataset:
        """Adds a safe AST-evaluated calculated field to the active dataset and refreshes all studio panels."""
        if not self.dataset:
            raise ValueError("No active dataset loaded.")
        self.dataset.add_calculated_field(name, formula, inplace=True)
        self._populate_grid(self.dataset)
        self._update_shelves(self.dataset)
        ds_key = self.dataset.name or "Dataset"
        self._loaded_datasets[ds_key] = self.dataset
        if hasattr(self, "sql_studio_panel"):
            self.sql_studio_panel.sync_datasets(self._loaded_datasets)
        self._render_current_plot()
        self._mark_dirty()
        if hasattr(self, "lbl_calc_field_status"):
            self.lbl_calc_field_status.setText(f"Added calculated field '{name}' ({self.dataset.row_count:,} rows).")
        return self.dataset

    def _on_add_calculated_field_clicked(self) -> None:
        if not self.dataset:
            if hasattr(self, "lbl_calc_field_status"):
                self.lbl_calc_field_status.setText("Load a dataset first before adding a calculated field.")
            return
        name = self._safe_line_text("txt_calc_field_name", "").strip()
        formula = self._safe_line_text("txt_calc_field_formula", "").strip()
        try:
            self.add_calculated_field(name, formula)
        except Exception as exc:
            log_suppressed(logger, f"Calculated field '{name}' rejected", exc)
            if hasattr(self, "lbl_calc_field_status"):
                self.lbl_calc_field_status.setText(f"Error: {exc}")
            if hasattr(self, "isVisible") and self.isVisible():
                QMessageBox.warning(self, "Calculated Field Error", str(exc))

    @staticmethod
    def _parse_reference_lines_spec(raw: str) -> List[ReferenceLineSpec]:
        """Parse concise semicolon-separated specs like 'y=0.05:Threshold; x=1..2:Window'."""
        specs: List[ReferenceLineSpec] = []
        for token in str(raw or "").split(";"):
            part = token.strip()
            if not part or "=" not in part:
                continue
            axis_raw, rest = part.split("=", 1)
            axis_name = axis_raw.strip().lower()
            if axis_name not in ("x", "y"):
                continue
            label = ""
            if ":" in rest:
                val_part, label = rest.split(":", 1)
                label = label.strip()
            else:
                val_part = rest
            val_part = val_part.strip()
            try:
                if ".." in val_part:
                    lo_s, hi_s = val_part.split("..", 1)
                    specs.append(ReferenceLineSpec(axis=axis_name, value=float(lo_s.strip()), span_end=float(hi_s.strip()), label=label))
                else:
                    specs.append(ReferenceLineSpec(axis=axis_name, value=float(val_part), label=label))
            except ValueError as exc:
                log_suppressed(logger, f"Ignoring malformed reference line spec {part!r}", exc)
        return specs

    @staticmethod
    def _parse_annotations_spec(raw: str) -> List[AnnotationSpec]:
        """Parse concise semicolon-separated specs like 'x=2.0,y=5.0:Top Hit'."""
        annots: List[AnnotationSpec] = []
        for token in str(raw or "").split(";"):
            part = token.strip()
            if not part or ":" not in part:
                continue
            coords_part, text = part.split(":", 1)
            text = text.strip()
            if not text:
                continue
            x_val: Any = None
            y_val: Optional[float] = None
            for kv in coords_part.split(","):
                if "=" not in kv:
                    continue
                k, v = kv.split("=", 1)
                k = k.strip().lower()
                v = v.strip()
                if k == "x":
                    try:
                        x_val = float(v)
                    except ValueError:
                        x_val = v
                elif k == "y":
                    try:
                        y_val = float(v)
                    except ValueError as exc:
                        log_suppressed(logger, f"Invalid annotation y value {v!r}", exc)
            if x_val is not None and y_val is not None:
                annots.append(AnnotationSpec(x=x_val, y=y_val, text=text))
        return annots

    def _build_active_plot_config(self) -> PublicationPlotConfig:
        """Build a PublicationPlotConfig reflecting all active Visualization tab controls."""
        chart_key = self._CHART_TYPE_MAP.get(self.cb_chart_type.currentText(), "bar")
        x_c = self.cb_x_col.currentText()
        y_c = self.cb_y_col.currentText()
        color_c = self.cb_color_col.currentText()
        size_c = self._safe_combo_text("cb_size_col", "(None)")
        extra_opts: Dict[str, Any] = {}
        if size_c not in ("(None)", ""):
            extra_opts["size_col"] = size_c
        filter_expr = self._safe_line_text("txt_plot_filter", "").strip()
        if filter_expr:
            extra_opts["filter_expr"] = filter_expr

        return PublicationPlotConfig(
            chart_type=chart_key,
            x_col=x_c,
            y_col=None if y_c in ("(None)", "") else y_c,
            color_col=None if color_c in ("(None)", "") else color_c,
            agg_func=self.cb_agg.currentText().lower(),
            title=self.txt_title.text().strip() or "Visual Analytics",
            subtitle=self._safe_line_text("txt_subtitle", "").strip(),
            short_caption=self._safe_line_text("txt_fig_short_caption", "").strip(),
            caption=self._safe_line_text("txt_fig_full_caption", "").strip(),
            palette=self.cb_palette.currentText().lower().replace("-", "_"),
            show_grid=self.chk_grid.isChecked(),
            show_labels=self.chk_labels.isChecked(),
            show_error_bars=self._safe_check_state("chk_error_bars", False),
            annotations=self._parse_annotations_spec(self._safe_line_text("txt_annotations", "")),
            reference_lines=self._parse_reference_lines_spec(self._safe_line_text("txt_ref_lines", "")),
            log_x=self._safe_check_state("chk_log_x", False),
            log_y=self._safe_check_state("chk_log_y", False),
            theme="light",
            width=680,
            height=400,
            extra_options=extra_opts,
        )

    def _render_current_plot(self):
        if not self.dataset:
            return

        plot_ds = self._filter_dataset_for_plot(self.dataset)
        config = self._build_active_plot_config()
        self._last_plot_config = config

        self._sync_shelf_badges()
        svg = TableauPlotterEngine.render_svg(plot_ds, config)
        self._last_rendered_svg = svg
        self.plot_preview.set_svg(svg, html_wrapper=self._wrap_plot_html(svg))

    def _on_search_filter(self, query: str = "", *_args):
        if not self.dataset:
            return
        q = str(query or "").strip().lower()
        if not q:
            self._populate_grid(self.dataset)
            return

        # Record original dataset indices alongside matching rows so cell edits and
        # row deletions in the filtered view map cleanly back to self.dataset.rows.
        matching_indices: List[int] = []
        filtered_rows: List[List[Any]] = []
        for idx, r in enumerate(self.dataset.rows):
            if any(q in str(v).lower() for v in r if v is not None):
                matching_indices.append(idx)
                filtered_rows.append(r)

        filtered = TabularDataset(f"{self.dataset.name} (Filtered)", self.dataset.columns, filtered_rows)
        self._populate_grid(filtered, row_indices=matching_indices)

    def _on_sheet_changed(self, sheet_name: str = "", *_args):
        if self.current_file_path and sheet_name:
            try:
                ds = TabularDataLoader.load_excel(self.current_file_path, sheet_name=sheet_name)
                self.load_dataset(ds, self.current_file_path)
            except Exception as exc:
                log_suppressed(logger, f"Failed loading Excel sheet '{sheet_name}' from {self.current_file_path}", exc)
                QMessageBox.critical(self, "Sheet Load Error", f"Failed to load sheet '{sheet_name}':\n{exc}")

    def _on_open_file_dialog(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Dataset File",
            "",
            "Spreadsheets & Data (*.csv *.tsv *.xlsx *.txt);;CSV Files (*.csv);;Excel Workbooks (*.xlsx);;All Files (*)"
        )
        if file_path:
            self.load_file(file_path)

    def _on_caption_input_changed(self) -> None:
        if not getattr(self, "_is_restoring", False) and not getattr(self, "_is_populating", False):
            self._mark_dirty()

    def _get_table_caption_pair(self) -> tuple:
        """Read LOT short heading and full detailed table caption safely (mock/headless-tolerant)."""
        w_short = getattr(self, "txt_table_short_caption", None)
        w_full = getattr(self, "txt_table_full_caption", None)
        short_cap = w_short.text().strip() if (w_short is not None and hasattr(w_short, "text")) else ""
        full_cap = w_full.text().strip() if (w_full is not None and hasattr(w_full, "text")) else ""
        return short_cap, full_cap

    def _get_figure_caption_pair(self) -> tuple:
        """Read LOF short heading and full detailed figure caption safely (mock/headless-tolerant)."""
        w_short = getattr(self, "txt_fig_short_caption", None)
        w_full = getattr(self, "txt_fig_full_caption", None)
        short_cap = w_short.text().strip() if (w_short is not None and hasattr(w_short, "text")) else ""
        full_cap = w_full.text().strip() if (w_full is not None and hasattr(w_full, "text")) else ""
        return short_cap, full_cap

    def get_table_export_markup(
        self,
        fmt: str = "latex",
        *,
        max_rows: Optional[int] = 25,
        output_path: Optional[str] = None,
    ) -> Any:
        """Generate LaTeX, Markdown, or native DOCX table export wired to LOT Short Heading & Full Caption inputs."""
        if not self.dataset:
            return "" if fmt != "docx" else b""
        short_cap, full_cap = self._get_table_caption_pair()
        eff_caption = full_cap or f"{self.dataset.name} Summary"
        label = f"tab:{self.dataset.name.lower().replace(' ', '_')}"
        spec = TableFormatSpec(
            short_caption=short_cap,
            caption=full_cap,
            label=label,
        )
        mode = str(fmt or "latex").strip().lower()
        if mode in ("markdown", "md"):
            if short_cap or full_cap:
                return TableExporter.export_markdown(
                    self.dataset,
                    max_rows=max_rows,
                    spec=spec,
                    caption=full_cap or None,
                    short_caption=short_cap or None,
                )
            return TableExporter.to_markdown(self.dataset, max_rows=max_rows)
        if mode in ("docx", "word"):
            return TableExporter.export_docx(
                self.dataset,
                output_path=output_path,
                spec=spec,
                caption=eff_caption,
                short_caption=short_cap or None,
                max_rows=max_rows,
            )
        return TableExporter.export_latex(
            self.dataset,
            max_rows=max_rows,
            caption=eff_caption,
            label=label,
            spec=spec,
            short_caption=short_cap or None,
        )

    def get_figure_caption_markup(
        self,
        fmt: str = "latex",
        *,
        image_path: Optional[str] = None,
        label: Optional[str] = None,
    ) -> Any:
        """Generate LaTeX, Markdown, or Word TC figure markup wired to LOF Short Heading & Full Figure Caption inputs."""
        slug = self._safe_combo_text("cb_chart_type", "bar").lower().replace(" ", "_")
        short_cap, full_cap = self._get_figure_caption_pair()
        title_fallback = self._safe_line_text("txt_title", "").strip() or "Visual Analytics Plot"
        eff_full = full_cap or title_fallback
        eff_label = label if label is not None else f"fig:plot_{slug}"
        eff_path = image_path if image_path is not None else f"figures/plot_{slug}.png"
        return format_figure_caption_markup(
            short_caption=short_cap,
            full_caption=eff_full,
            label=eff_label,
            image_path=eff_path,
            fmt=fmt,
        )

    @staticmethod
    def _copy_to_clipboard_headless_safe(text: str) -> bool:
        """Copy text to system clipboard when a Qt GUI app is active; safe no-op in headless mode."""
        if not QT_AVAILABLE or QtWidgets is None:
            return False
        try:
            app = QtWidgets.QApplication.instance()
            if app is not None and hasattr(app, "clipboard"):
                cb = app.clipboard()
                if cb is not None:
                    cb.setText(str(text))
                    return True
        except Exception as exc:
            log_suppressed(logger, "Clipboard copy skipped in headless environment", exc)
        return False

    def copy_table_markup(self, fmt: str = "latex") -> str:
        """Build table export markup using LOT Short Heading + Full Table Caption and copy to clipboard."""
        markup = str(self.get_table_export_markup(fmt=fmt) or "")
        self._last_copied_table_markup = markup
        if markup:
            self._copy_to_clipboard_headless_safe(markup)
        return markup

    def copy_figure_markup(self, fmt: str = "latex") -> Any:
        """Build figure export markup using LOF Short Heading + Full Figure Caption and copy to clipboard."""
        markup = self.get_figure_caption_markup(fmt=fmt)
        self._last_copied_figure_markup = markup
        if isinstance(markup, str) and markup:
            self._copy_to_clipboard_headless_safe(markup)
        elif isinstance(markup, dict):
            self._copy_to_clipboard_headless_safe(str(markup.get("caption_paragraph_xml", "")))
        return markup

    def _on_export_table_docx_dialog(self) -> Optional[str]:
        if not self.dataset:
            return None
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Native Word Table (.docx)",
            f"{self.dataset.name.lower().replace(' ', '_')}.docx",
            "Word Documents (*.docx)",
        )
        if not file_path:
            return None
        try:
            out = self.get_table_export_markup(fmt="docx", max_rows=None, output_path=file_path)
            if hasattr(self, "isVisible") and self.isVisible():
                QMessageBox.information(self, "Exported Word Table", f"Saved native Word .docx table:\n{file_path}")
            return str(out)
        except Exception as exc:
            log_suppressed(logger, f"Failed exporting Word table to {file_path}", exc)
            QMessageBox.critical(self, "DOCX Table Export Error", f"Failed to export Word table:\n{exc}")
            return None

    def _on_insert_as_markdown(self):
        if not self.dataset:
            return
        w_short = getattr(self, "txt_table_short_caption", None)
        w_full = getattr(self, "txt_table_full_caption", None)
        short_cap = w_short.text().strip() if (w_short is not None and hasattr(w_short, "text")) else ""
        full_cap = w_full.text().strip() if (w_full is not None and hasattr(w_full, "text")) else ""
        if short_cap or full_cap:
            md_table = TableExporter.to_markdown(
                self.dataset,
                max_rows=25,
                caption=full_cap or None,
                short_caption=short_cap or None,
            )
        else:
            md_table = TableExporter.to_markdown(self.dataset, max_rows=25)
        self.insert_markdown_requested.emit(md_table)

    def _on_insert_as_latex(self):
        if not self.dataset:
            return
        w_short = getattr(self, "txt_table_short_caption", None)
        w_full = getattr(self, "txt_table_full_caption", None)
        short_cap = w_short.text().strip() if (w_short is not None and hasattr(w_short, "text")) else ""
        full_cap = w_full.text().strip() if (w_full is not None and hasattr(w_full, "text")) else ""
        caption = full_cap or f"{self.dataset.name} Summary"
        label = f"tab:{self.dataset.name.lower().replace(' ', '_')}"
        latex_table = TableExporter.to_latex(
            self.dataset,
            max_rows=25,
            caption=caption,
            label=label,
            short_caption=short_cap or None,
        )
        self.insert_latex_requested.emit(latex_table)

    def _on_insert_plot_to_editor(self):
        if not hasattr(self, '_last_rendered_svg') or not self._last_rendered_svg:
            return

        # Determine target assets directory
        base_dir = self.project_path or "."
        assets_dir = os.path.join(base_dir, "figures")
        slug = self.cb_chart_type.currentText().lower().replace(' ', '_')
        svg_filename = f"plot_{slug}.svg"
        png_filename = f"plot_{slug}.png"
        svg_full_path = os.path.join(assets_dir, svg_filename)
        png_full_path = os.path.join(assets_dir, png_filename)
        try:
            os.makedirs(assets_dir, exist_ok=True)
            TableauPlotterEngine.save_plot_svg(self._last_rendered_svg, svg_full_path)
        except Exception as exc:
            log_suppressed(logger, f"Failed saving plot SVG before editor insert to {svg_full_path}", exc)
            QMessageBox.critical(self, "Plot Export Error", f"Failed to save plot SVG:\n{exc}")
            return

        # Also export a real 600-DPI PNG alongside the SVG so LaTeX \includegraphics
        # ALWAYS references an existing pdflatex/Overleaf-compatible file (never a missing .pdf).
        latex_rel_path = f"figures/{svg_filename}"
        try:
            TableauPlotterEngine.export_png_600dpi(self._last_rendered_svg, png_full_path, dpi=600)
            if os.path.isfile(png_full_path):
                latex_rel_path = f"figures/{png_filename}"
        except Exception as exc:
            log_suppressed(logger, f"600-DPI companion PNG export failed for {png_full_path}", exc)

        short_cap, full_cap = self._get_figure_caption_pair()
        caption = full_cap or self.txt_title.text().strip() or "Visual Analytics Plot"
        label = f"fig:plot_{slug}"

        if short_cap or full_cap:
            md_fig = str(
                format_figure_caption_markup(
                    short_caption=short_cap,
                    full_caption=caption,
                    label=label,
                    image_path=f"figures/{svg_filename}",
                    fmt="markdown",
                )
            )
            latex_fig = str(
                format_figure_caption_markup(
                    short_caption=short_cap,
                    full_caption=caption,
                    label=label,
                    image_path=latex_rel_path,
                    fmt="latex",
                )
            )
        else:
            md_fig = TableauPlotterEngine.to_markdown_figure(f"figures/{svg_filename}", caption, label)
            latex_fig = TableauPlotterEngine.to_latex_figure(
                latex_rel_path,
                caption,
                label,
                prefer_pdf=False,
                base_dir=base_dir,
            )

        # Unified insert seam: when MainWindow binds insert_plot_requested, emit ONCE so active
        # editor receives the right format without double-inserting or hijacking Markdown users to LaTeX.
        if getattr(self, "_unified_insert_handler_bound", False):
            self.insert_plot_requested.emit(md_fig, latex_fig)
        else:
            self.insert_markdown_requested.emit(md_fig)
            self.insert_latex_requested.emit(latex_fig)

    def _on_save_svg_dialog(self):
        if not hasattr(self, '_last_rendered_svg') or not self._last_rendered_svg:
            return
        file_path, _ = QFileDialog.getSaveFileName(self, "Save Plot as SVG", "plot.svg", "SVG Files (*.svg)")
        if file_path:
            try:
                TableauPlotterEngine.save_plot_svg(self._last_rendered_svg, file_path)
            except Exception as exc:
                log_suppressed(logger, f"Failed saving plot SVG to {file_path}", exc)
                QMessageBox.critical(self, "SVG Export Error", f"Failed to save SVG:\n{exc}")

    def _on_save_png_600dpi_dialog(self):
        if not hasattr(self, '_last_rendered_svg') or not self._last_rendered_svg:
            return
        file_path, _ = QFileDialog.getSaveFileName(self, "Export 600-DPI PNG", "plot_600dpi.png", "PNG Files (*.png)")
        if file_path:
            try:
                info = TableauPlotterEngine.export_png_600dpi(
                    self._last_rendered_svg,
                    file_path,
                    dpi=600,
                    dataset=self._filter_dataset_for_plot(self.dataset) if self.dataset is not None else None,
                    config=self._last_plot_config,
                )
                QMessageBox.information(
                    self, "Exported 600-DPI PNG",
                    f"Saved 600-DPI PNG ({info['width_px']}x{info['height_px']} px, {info['backend']}):\n{file_path}"
                )
            except Exception as exc:
                QMessageBox.critical(self, "PNG Export Error", f"Failed to export 600-DPI PNG:\n{exc}")

    def export_current_plot_pdf(self, file_path: str) -> Optional[Dict[str, Any]]:
        """Export the active publication plot as a Type-42 TrueType vector PDF."""
        if self.dataset is None or not PublicationPlotterEngine.is_available():
            return None
        cfg = self._last_plot_config or self._build_active_plot_config()
        plot_ds = self._filter_dataset_for_plot(self.dataset)
        return PublicationPlotterEngine.export_pdf(plot_ds, cfg, file_path)

    def _on_save_pdf_dialog(self) -> None:
        if self.dataset is None:
            return
        file_path, _ = QFileDialog.getSaveFileName(self, "Export Vector PDF (Type-42)", "publication_plot.pdf", "PDF Files (*.pdf)")
        if file_path:
            try:
                self.export_current_plot_pdf(file_path)
                QMessageBox.information(self, "Exported Vector PDF", f"Saved Type-42 vector PDF:\n{file_path}")
            except Exception as exc:
                log_suppressed(logger, f"Failed exporting vector PDF to {file_path}", exc)
                QMessageBox.critical(self, "PDF Export Error", f"Failed to export vector PDF:\n{exc}")

    def open_editable_matplotlib_code(self, multi_panel: bool = False) -> str:
        """
        Generate self-contained runnable Matplotlib/Seaborn Python code for the active
        figure (or multi-panel GridSpec tray), emit ``open_code_requested``, and load it
        into the local Python script editor for immediate customization.
        """
        code = ""
        if multi_panel and self._panel_tray:
            specs = self._build_tray_panel_specs()
            if specs:
                layout_key = self._composer_layout_key()
                size_text = self._safe_combo_text("cb_composer_size", "Default (Auto px)")
                w_mm, h_mm = JOURNAL_WIDTH_PRESETS_MM.get(size_text, (170.0, 125.0))
                code = PublicationPlotterEngine.generate_multi_panel_python_code(
                    specs,
                    layout=layout_key,
                    width_mm=w_mm,
                    height_mm=h_mm,
                    suptitle=self._safe_line_text("txt_title", "").strip(),
                )
        if not code:
            if self.dataset is None:
                return ""
            cfg = self._last_plot_config or self._build_active_plot_config()
            plot_ds = self._filter_dataset_for_plot(self.dataset)
            code = PublicationPlotterEngine.generate_python_code(plot_ds, cfg)

        if hasattr(self, "txt_script_editor"):
            self.txt_script_editor.setPlainText(code)
        if hasattr(self, "cb_script_lang"):
            self.cb_script_lang.setCurrentText("Python")
        self.open_code_requested.emit(code)
        return code

    # ==========================================================================
    # Interactive Custom Multi-Panel Figure Composer (Tab 2 Drawer)
    # ==========================================================================
    def _toggle_composer_drawer(self, expanded: Optional[bool] = None) -> bool:
        """Collapses or expands the Multi-Panel Figure Composer body inside Plot Studio."""
        self._composer_expanded = (not self._composer_expanded) if expanded is None else bool(expanded)
        if hasattr(self, "composer_body"):
            self.composer_body.setVisible(self._composer_expanded)
        if hasattr(self, "btn_toggle_composer"):
            self.btn_toggle_composer.setText("▾ Hide" if self._composer_expanded else "▸ Expand")
        return self._composer_expanded

    def _on_composer_option_changed(self, *_args) -> None:
        if not getattr(self, "_is_restoring", False) and not getattr(self, "_is_populating", False):
            self._mark_dirty()

    def _composer_layout_key(self) -> str:
        raw = self._safe_combo_text("cb_composer_layout", "Auto").strip()
        for label, key in self._COMPOSER_LAYOUT_PRESETS:
            if raw == label or raw.lower() == key:
                return key
        return raw.lower() or "auto"

    def _resequence_auto_composer_labels(self) -> None:
        """Keeps auto-assigned A/B/C/D labels in reading order while preserving custom user labels."""
        while len(self._panel_tray_auto_labels) < len(self._panel_tray):
            self._panel_tray_auto_labels.append(True)
        if len(self._panel_tray_auto_labels) > len(self._panel_tray):
            self._panel_tray_auto_labels = self._panel_tray_auto_labels[:len(self._panel_tray)]

        reserved = {
            str(entry.get("label", "")).strip()
            for entry, is_auto in zip(self._panel_tray, self._panel_tray_auto_labels)
            if not is_auto and str(entry.get("label", "")).strip()
        }
        next_idx = 0
        for entry, is_auto in zip(self._panel_tray, self._panel_tray_auto_labels):
            if not is_auto:
                continue
            cand = chr(ord("A") + (next_idx % 26))
            while cand in reserved and next_idx < 26:
                next_idx += 1
                cand = chr(ord("A") + (next_idx % 26))
            entry["label"] = cand
            next_idx += 1

    def _refresh_composer_list(self, select_row: Optional[int] = None) -> None:
        """Synchronizes ``self.lst_composer_panels`` and panel counter with ``self._panel_tray``."""
        count = len(self._panel_tray)
        if hasattr(self, "lbl_composer_count"):
            suffix = "panel" if count == 1 else "panels"
            self.lbl_composer_count.setText(f"{count} {suffix} in tray")
        if not hasattr(self, "lst_composer_panels"):
            return

        lst = self.lst_composer_panels
        prev_row = lst.currentRow()
        lst.blockSignals(True)
        lst.clear()
        for entry in self._panel_tray:
            lbl = entry.get("label", "?")
            ctype = entry.get("chart_type", "")
            title = entry.get("title", "Untitled Plot")
            ds_name = entry.get("dataset_name", "")
            rs = int(entry.get("rowspan", 1))
            cs = int(entry.get("colspan", 1))
            span_tag = f" ({rs}x{cs})" if (rs > 1 or cs > 1) else ""
            meta = f"{ctype} — {title}" if ctype else title
            if ds_name:
                meta = f"{meta} [{ds_name}]"
            lst.addItem(f"[{lbl}]{span_tag} {meta}")
        lst.blockSignals(False)

        target_row = prev_row if select_row is None else select_row
        if count == 0:
            lst.setCurrentRow(-1)
        elif 0 <= target_row < count:
            lst.setCurrentRow(target_row)
        else:
            lst.setCurrentRow(count - 1)

    def add_current_plot_to_composer(
        self,
        label: Optional[str] = None,
        rowspan: Optional[int] = None,
        colspan: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """Captures the active rendered plot (``self.last_svg`` + PanelSpec metadata) into ``self._panel_tray``."""
        if not self.last_svg and self.dataset is not None:
            self._render_current_plot()
        if not self.last_svg:
            if hasattr(self, "lbl_composer_status"):
                self.lbl_composer_status.setText("Render a plot first before adding it to the Multi-Panel Composer.")
            return None

        custom_label = str(label).strip() if (label is not None and str(label).strip()) else ""
        is_auto = not bool(custom_label)
        panel_label = custom_label or chr(ord("A") + (len(self._panel_tray) % 26))
        try:
            rs = max(1, int(rowspan if rowspan is not None else (self._safe_combo_text("cb_panel_rowspan", "1") or "1")))
        except ValueError:
            rs = 1
        try:
            cs = max(1, int(colspan if colspan is not None else (self._safe_combo_text("cb_panel_colspan", "1") or "1")))
        except ValueError:
            cs = 1

        cfg_snapshot = self._last_plot_config or (self._build_active_plot_config() if self.dataset is not None else None)
        ds_snapshot = self._filter_dataset_for_plot(self.dataset) if self.dataset is not None else None

        entry: Dict[str, Any] = {
            "label": panel_label,
            "title": self._safe_line_text("txt_title", "Visual Analytics").strip() or "Visual Analytics",
            "chart_type": self._safe_combo_text("cb_chart_type", "Bar Chart"),
            "svg": self.last_svg,
            "dataset_name": getattr(self.dataset, "name", "") if self.dataset is not None else "",
            "rowspan": rs,
            "colspan": cs,
            "dataset": ds_snapshot,
            "config": cfg_snapshot,
        }
        self._panel_tray.append(entry)
        self._panel_tray_auto_labels.append(is_auto)
        if is_auto:
            self._resequence_auto_composer_labels()

        self._refresh_composer_list(select_row=len(self._panel_tray) - 1)
        if hasattr(self, "lbl_composer_status"):
            self.lbl_composer_status.setText(
                f"Added Panel {entry['label']}: {entry['title']} ({entry['chart_type']}, span {rs}x{cs})."
            )
        self._mark_dirty()
        return entry

    def _build_tray_panel_specs(self) -> List[PanelSpec]:
        """Build PanelSpec list from tray entries that carry live dataset + config snapshots."""
        specs: List[PanelSpec] = []
        for entry in self._panel_tray:
            ds_obj = entry.get("dataset")
            cfg_obj = entry.get("config")
            if isinstance(ds_obj, TabularDataset) and cfg_obj is not None:
                specs.append(
                    PanelSpec(
                        dataset=ds_obj,
                        config=cfg_obj,
                        label=str(entry.get("label", "")),
                        rowspan=max(1, int(entry.get("rowspan", 1))),
                        colspan=max(1, int(entry.get("colspan", 1))),
                    )
                )
        return specs

    def move_composer_panel(self, delta: int, index: Optional[int] = None) -> bool:
        """Moves the selected (or indexed) panel up (``-1``) or down (``+1``) in the tray."""
        if len(self._panel_tray) < 2:
            return False
        row = int(index) if index is not None else (
            self.lst_composer_panels.currentRow() if hasattr(self, "lst_composer_panels") else -1
        )
        target = row + int(delta)
        if not (0 <= row < len(self._panel_tray)) or not (0 <= target < len(self._panel_tray)):
            return False

        while len(self._panel_tray_auto_labels) < len(self._panel_tray):
            self._panel_tray_auto_labels.append(True)

        self._panel_tray[row], self._panel_tray[target] = self._panel_tray[target], self._panel_tray[row]
        self._panel_tray_auto_labels[row], self._panel_tray_auto_labels[target] = (
            self._panel_tray_auto_labels[target],
            self._panel_tray_auto_labels[row],
        )
        self._resequence_auto_composer_labels()
        self._refresh_composer_list(select_row=target)
        if hasattr(self, "lbl_composer_status"):
            self.lbl_composer_status.setText(
                f"Moved '{self._panel_tray[target]['title']}' to position {target + 1} (Panel {self._panel_tray[target]['label']})."
            )
        self._mark_dirty()
        return True

    def remove_selected_composer_panel(self, index: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """Removes the currently selected (or indexed) panel from the composer tray."""
        if not self._panel_tray:
            return None
        row = int(index) if index is not None else (
            self.lst_composer_panels.currentRow() if hasattr(self, "lst_composer_panels") else -1
        )
        if not (0 <= row < len(self._panel_tray)):
            return None

        while len(self._panel_tray_auto_labels) < len(self._panel_tray):
            self._panel_tray_auto_labels.append(True)

        removed = self._panel_tray.pop(row)
        self._panel_tray_auto_labels.pop(row)
        self._resequence_auto_composer_labels()
        next_sel = min(row, len(self._panel_tray) - 1) if self._panel_tray else -1
        self._refresh_composer_list(select_row=next_sel)
        if hasattr(self, "lbl_composer_status"):
            self.lbl_composer_status.setText(f"Removed '{removed.get('title', 'panel')}' from tray.")
        self._mark_dirty()
        return removed

    def clear_composer_panels(self) -> None:
        """Clears all panels from the Multi-Panel Figure Composer tray."""
        self._panel_tray.clear()
        self._panel_tray_auto_labels.clear()
        self._refresh_composer_list(select_row=-1)
        if hasattr(self, "lbl_composer_status"):
            self.lbl_composer_status.setText("Composer tray cleared.")
        self._mark_dirty()

    def compose_custom_multi_panel(
        self,
        title: Optional[str] = None,
        subtitle: Optional[str] = None,
    ) -> str:
        """Composes all tray panels into a live multi-panel SVG preview and sets ``self.last_svg``."""
        if not self._panel_tray:
            if hasattr(self, "lbl_composer_status"):
                self.lbl_composer_status.setText("Add at least one plot to the tray before composing.")
            return ""

        layout_key = self._composer_layout_key()
        nrows, ncols = resolve_panel_grid(layout_key, len(self._panel_tray))
        size_text = self._safe_combo_text("cb_composer_size", "Default (Auto px)")
        width_mm, height_mm = JOURNAL_WIDTH_PRESETS_MM.get(size_text, (None, None))
        composite_title = (
            str(title).strip()
            if title is not None
            else (self._safe_line_text("txt_title", "").strip() or "Multi-Panel Composite Figure")
        )

        has_custom_spans = any(int(p.get("rowspan", 1)) > 1 or int(p.get("colspan", 1)) > 1 for p in self._panel_tray)
        specs = self._build_tray_panel_specs()
        if has_custom_spans and len(specs) == len(self._panel_tray) and PublicationPlotterEngine.is_available():
            composite_svg = str(
                PublicationPlotterEngine.render_multi_panel(
                    specs,
                    layout=layout_key,
                    width_mm=float(width_mm) if width_mm else 170.0,
                    height_mm=float(height_mm) if height_mm else 125.0,
                    suptitle=composite_title,
                    output_format="svg",
                )
            )
        else:
            composite_svg = TableauPlotterEngine.render_multi_panel_svg(
                self._panel_tray,
                cols=ncols,
                title=composite_title,
                width_mm=width_mm,
                height_mm=height_mm,
                layout_preset=layout_key,
                journal_size=size_text if size_text in JOURNAL_WIDTH_PRESETS_MM else None,
                subtitle=subtitle,
            )
        self.last_svg = composite_svg
        if hasattr(self, "plot_preview"):
            self.plot_preview.set_svg(composite_svg, html_wrapper=self._wrap_plot_html(composite_svg))
        if hasattr(self, "lbl_composer_status"):
            self.lbl_composer_status.setText(
                f"Composed {len(self._panel_tray)} panel(s) in {nrows}x{ncols} grid ({size_text})."
            )
        return composite_svg

    def insert_composer_as_latex_subfigures(
        self,
        stem: Optional[str] = None,
        main_caption: Optional[str] = None,
        main_label: Optional[str] = None,
        dpi: int = 600,
    ) -> Optional[Dict[str, Any]]:
        """
        Saves each tray panel's ``.svg`` and 600-DPI ``.png`` into ``<project>/figures/`` and
        emits ready-to-compile LaTeX ``subcaption`` + Markdown snippets via ``insert_plot_requested``.
        """
        if not self._panel_tray:
            if hasattr(self, "lbl_composer_status"):
                self.lbl_composer_status.setText("Add plots to the composer tray before inserting subfigures.")
            return None

        base_dir = self.project_path or getattr(self.project, "root_dir", None) or "."
        figures_dir = os.path.join(base_dir, "figures")
        layout_key = self._composer_layout_key()
        _, ncols = resolve_panel_grid(layout_key, len(self._panel_tray))

        caption = (
            str(main_caption).strip()
            if main_caption is not None
            else (self._safe_line_text("txt_title", "").strip() or "Composite Multi-Panel Figure")
        )
        if stem is not None and str(stem).strip():
            raw_stem = str(stem).strip()
        else:
            raw_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", caption.lower()).strip("_")[:40] or "composite_fig"
        label = (
            str(main_label).strip()
            if main_label is not None and str(main_label).strip()
            else f"fig:{raw_stem}"
        )

        try:
            result = TableauPlotterEngine.export_multi_panel_latex_subfigures(
                self._panel_tray,
                figures_dir,
                stem=raw_stem,
                cols=ncols,
                main_caption=caption,
                main_label=label,
                dpi=dpi,
                rel_dir="figures",
            )
        except Exception as exc:
            log_suppressed(logger, f"Failed exporting multi-panel LaTeX subfigures to {figures_dir}", exc)
            QMessageBox.critical(self, "Multi-Panel Export Error", f"Failed to export subfigures:\n{exc}")
            return None

        self.insert_plot_requested.emit(result["markdown"], result["latex"])
        if hasattr(self, "lbl_composer_status"):
            self.lbl_composer_status.setText(
                f"Inserted {result['panel_count']} subfigures ({len(result['files'])} files saved in figures/)."
            )
        return result

    def _on_pin_plot_to_shelf(self):
        if not hasattr(self, '_last_rendered_svg') or not self._last_rendered_svg:
            return
        from .asset_shelf import ShelfAsset
        title = self.txt_title.text().strip() or "Visual Analytics Plot"
        w_full = getattr(self, "txt_fig_full_caption", None)
        full_cap = w_full.text().strip() if (w_full is not None and hasattr(w_full, "text")) else ""
        chart_slug = self.cb_chart_type.currentText().lower().replace(' ', '_')
        asset_id = f"plot_{chart_slug}_{str(uuid.uuid4())[:6]}"
        filename = f"{asset_id}.svg"

        if self.project_path:
            try:
                assets_dir = os.path.join(self.project_path, "figures")
                os.makedirs(assets_dir, exist_ok=True)
                full_path = os.path.join(assets_dir, filename)
                TableauPlotterEngine.save_plot_svg(self._last_rendered_svg, full_path)
                rel_path = f"figures/{filename}"
            except Exception as exc:
                log_suppressed(logger, f"Failed saving pinned plot SVG to {self.project_path}", exc)
                QMessageBox.critical(self, "Pin Plot Error", f"Failed to save plot file:\n{exc}")
                return
        else:
            rel_path = f"figures/{filename}"

        asset = ShelfAsset(
            id=asset_id,
            title=title,
            caption=full_cap or f"{title} ({self.cb_chart_type.currentText()})",
            label=f"fig:{chart_slug}",
            asset_type="figure_svg",
            file_path=rel_path,
            content=self._last_rendered_svg,
            created_at=time.time()
        )
        self.pin_to_shelf_requested.emit(asset)
        # Gate modal dialogs on isVisible() so headless tests and programmatic calls never block.
        if hasattr(self, "isVisible") and self.isVisible():
            try:
                QMessageBox.information(self, "Asset Shelf", f"Pinned '{title}' to Figures & Tables Shelf!")
            except Exception as exc:
                log_suppressed(logger, "Asset Shelf confirmation dialog failed", exc)

    def _on_pin_table_to_shelf(self):
        if not self.dataset:
            return
        from .asset_shelf import ShelfAsset
        name = self.dataset.name or "Dataset"
        table_slug = name.lower().replace(' ', '_').replace('-', '_')
        asset_id = f"tab_{table_slug}_{str(uuid.uuid4())[:6]}"
        w_short = getattr(self, "txt_table_short_caption", None)
        w_full = getattr(self, "txt_table_full_caption", None)
        short_cap = w_short.text().strip() if (w_short is not None and hasattr(w_short, "text")) else ""
        full_cap = w_full.text().strip() if (w_full is not None and hasattr(w_full, "text")) else ""
        latex_code = TableExporter.to_latex(
            self.dataset,
            max_rows=30,
            caption=full_cap or f"{name} Summary",
            label=f"tab:{table_slug}",
            short_caption=short_cap or None,
        )
        asset = ShelfAsset(
            id=asset_id,
            title=short_cap or f"Table: {name}",
            caption=full_cap or f"Tabular summary for {name}",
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
            except Exception as exc:
                log_suppressed(logger, "Asset Shelf table confirmation dialog failed", exc)

    def _on_math_preset_changed(self, *_args):
        preset = self.cb_math_preset.currentText()
        cols = self.dataset.columns if self.dataset else ["Y", "X1", "X2"]
        num_cols = [c for c in cols if self.dataset and self.dataset.col_types.get(c) == "numeric"] or cols
        y_col = num_cols[-1] if num_cols else "Y"
        x_cols = num_cols[:-1] if len(num_cols) > 1 else num_cols

        if "R Linear Regression" in preset:
            self.txt_math_input.setPlainText(f"{y_col} ~ {' + '.join(x_cols[:3])}")
        elif "Stata Robust OLS" in preset:
            self.txt_math_input.setPlainText(f"{y_col} ~ {' + '.join(x_cols[:3])}")
        elif "Stata Summary Statistics" in preset:
            self.txt_math_input.setPlainText(y_col)
        elif "R Welch Two-Sample t-test" in preset:
            self.txt_math_input.setPlainText(f"x = {num_cols[0] if num_cols else 'X1'}\ny = {num_cols[1] if len(num_cols) > 1 else 'X2'}")
        elif "R One-Way ANOVA" in preset:
            self.txt_math_input.setPlainText(f"group = {cols[0]}\nmeasure = {y_col}")
        elif "Biostats Mann-Whitney" in preset:
            if self.dataset and len(num_cols) >= 2:
                self.txt_math_input.setPlainText(
                    f"# Mann-Whitney U non-parametric test (dataset column names or literal lists)\n"
                    f"x = {num_cols[0]}\ny = {num_cols[1]}"
                )
            else:
                self.txt_math_input.setPlainText(
                    "# Mann-Whitney U non-parametric test\n"
                    "x = [12.1, 14.3, 15.0, 13.8, 16.2]\n"
                    "y = [18.5, 20.1, 19.4, 21.0, 22.3]"
                )
        elif "Biostats Kruskal-Wallis" in preset:
            self.txt_math_input.setPlainText(
                "# Kruskal-Wallis H test across 3+ independent groups\n"
                "groups = [[10.2, 11.4, 12.1], [14.5, 15.8, 16.0], [19.1, 20.3, 21.5]]"
            )
        elif "Biostats Fisher Exact" in preset:
            self.txt_math_input.setPlainText(
                "# Fisher's Exact 2x2 table [[a, b], [c, d]] & Clopper-Pearson 95% CI\n"
                "a = 12\nb = 3\nc = 2\nd = 15"
            )
        elif "Biostats Logistic Regression" in preset:
            self.txt_math_input.setPlainText(
                "# Binary Logistic Regression via Iteratively Reweighted Least Squares (IRLS)\n"
                "X = [[1.0], [2.0], [3.0], [4.0], [5.0], [6.0]]\n"
                "y = [0, 0, 0, 1, 1, 1]"
            )
        elif "Biostats Kaplan-Meier" in preset:
            self.txt_math_input.setPlainText(
                "# Kaplan-Meier survival curves & Log-Rank test (1 = event, 0 = censored)\n"
                "t1 = [2, 4, 6, 8, 10]\ne1 = [1, 1, 0, 1, 1]\n"
                "t2 = [5, 8, 12, 16, 20]\ne2 = [1, 0, 1, 0, 1]"
            )
        elif "Biostats ROC / PR" in preset:
            self.txt_math_input.setPlainText(
                "# ROC-AUC, PR-AUC, Brier Score & Expected Calibration Error (ECE)\n"
                "y_true = [0, 0, 0, 1, 1, 1]\n"
                "y_prob = [0.08, 0.22, 0.35, 0.71, 0.86, 0.94]"
            )
        elif "Statistica Six Sigma Process Capability" in preset:
            vals = self.dataset.get_numeric_values(y_col) if self.dataset else [10]
            m = sum(vals) / len(vals) if vals else 10.0
            self.txt_math_input.setPlainText(f"variable = {y_col}\nUSL = {m + 3:.1f}\nLSL = {m - 3:.1f}")
        elif "Statistica Shewhart X-bar & R" in preset:
            self.txt_math_input.setPlainText(f"variable = {y_col}\nsubgroup_size = 5")
        elif "Statistica Principal Component Analysis" in preset:
            self.txt_math_input.setPlainText(f"variables = {', '.join(num_cols[:5])}")
        elif "Safe Arithmetic" in preset:
            self.txt_math_input.setPlainText(
                "# Safe Literal / Arithmetic Calculator (arbitrary code execution disabled)\n"
                "# Enter a numeric arithmetic expression (e.g., (12.5 + 7.5) / 4)\n"
                "# or JSON / key = literal parameters, or select a statistical test above.\n"
                "(12.5 + 7.5) / 4"
            )

    @staticmethod
    def _parse_safe_value(val_str: str) -> Any:
        """Parses a single parameter value safely via ast.literal_eval or bounded arithmetic (never eval/exec)."""
        s = val_str.strip()
        if not s:
            return ""
        # Try structured Python literals first (lists/matrices/numbers), then bounded
        # arithmetic (e.g. '0.05 / 12'), falling back to raw string — never eval/exec.
        try:
            return ast.literal_eval(s)
        except (ValueError, SyntaxError) as exc:
            log_suppressed(logger, "ast.literal_eval fell back to arithmetic parser", exc)
        try:
            return safe_eval_arithmetic(s)
        except (ValueError, ZeroDivisionError, OverflowError, SyntaxError) as exc:
            log_suppressed(logger, "safe_eval_arithmetic fell back to raw string", exc)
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

            elif "Biostats Mann-Whitney" in preset:
                params = self._parse_safe_params(raw_input)
                if "x" in params and isinstance(params["x"], list) and "y" in params and isinstance(params["y"], list):
                    vx, vy = params["x"], params["y"]
                else:
                    if not self.dataset:
                        raise ValueError("No dataset loaded.")
                    cx = str(params.get("x", self.dataset.columns[0]))
                    cy = str(params.get("y", self.dataset.columns[1] if len(self.dataset.columns) > 1 else self.dataset.columns[0]))
                    vx, vy = self.dataset.get_numeric_values(cx), self.dataset.get_numeric_values(cy)
                mw = BiostatsEngine.mann_whitney_u(vx, vy)
                report = (
                    f"=== Mann-Whitney U Test ===\n"
                    f"U = {mw['u_statistic']:.4f}, z = {mw['z_statistic']:.4f}, p = {mw['p_value']:.4e}\n"
                    f"Rank-biserial r = {mw['rank_biserial_r']:.4f} (n_x={mw['n_x']}, n_y={mw['n_y']})"
                )

            elif "Biostats Kruskal-Wallis" in preset:
                params = self._parse_safe_params(raw_input)
                groups = params.get("groups")
                if not groups:
                    raise ValueError("Supply groups = [[...], [...], [...]]")
                kw = BiostatsEngine.kruskal_wallis(*groups)
                report = (
                    f"=== Kruskal-Wallis H Test ===\n"
                    f"H = {kw['h_statistic']:.4f}, df = {kw['df']}, p = {kw['p_value']:.4e}, eps^2 = {kw['epsilon_squared']:.4f}"
                )

            elif "Biostats Fisher Exact" in preset:
                params = self._parse_safe_params(raw_input)
                a, b, c, d = int(params.get("a", 12)), int(params.get("b", 3)), int(params.get("c", 2)), int(params.get("d", 15))
                fe = BiostatsEngine.fisher_exact_2x2(a, b, c, d)
                cp = BiostatsEngine.clopper_pearson_ci(a, a + b)
                report = (
                    f"=== Fisher's Exact 2x2 Test ===\n"
                    f"Table: [[{a}, {b}], [{c}, {d}]] | OR = {fe['odds_ratio']:.4f}, p = {fe['p_value']:.4e}\n"
                    f"Row 1 Exact Clopper-Pearson 95% CI: {cp['proportion']:.4f} [{cp['lower']:.4f}, {cp['upper']:.4f}]"
                )

            elif "Biostats Logistic Regression" in preset:
                params = self._parse_safe_params(raw_input)
                lr = BiostatsEngine.logistic_regression_irls(params.get("X", [[1], [2], [3], [4], [5], [6]]), params.get("y", [0, 0, 0, 1, 1, 1]))
                report = f"=== Logistic Regression (IRLS) ===\nCoefficients: {lr['coefficients']}\nOdds Ratios: {lr['odds_ratios']}\np-values: {lr['p_values']}\nAIC: {lr['aic']:.4f}"

            elif "Biostats Kaplan-Meier" in preset:
                params = self._parse_safe_params(raw_input)
                t1, e1 = params.get("t1", [2, 4, 6, 8, 10]), params.get("e1", [1, 1, 0, 1, 1])
                t2, e2 = params.get("t2", [5, 8, 12, 16, 20]), params.get("e2", [1, 0, 1, 0, 1])
                km1 = BiostatsEngine.kaplan_meier(t1, e1)
                lr = BiostatsEngine.log_rank_test(t1, e1, t2, e2)
                report = f"=== Kaplan-Meier & Log-Rank Test ===\nGroup 1 Median Survival: {km1['median_survival']}\nLog-Rank chi2 = {lr['chi2_statistic']:.4f}, p = {lr['p_value']:.4e}"

            elif "Biostats ROC / PR" in preset:
                params = self._parse_safe_params(raw_input)
                m = BiostatsEngine.roc_pr_calibration_metrics(params.get("y_true", [0, 0, 1, 1]), params.get("y_prob", [0.1, 0.3, 0.7, 0.9]))
                report = (
                    f"=== ROC / PR / Calibration Metrics ===\n"
                    f"ROC-AUC = {m['roc_auc']:.4f} | PR-AUC = {m['pr_auc']:.4f} | Brier = {m['brier_score']:.4f} | ECE = {m['ece']:.4f}\n"
                    f"Confusion Matrix @ {m['threshold']}: {m['confusion_matrix']}"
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
                if len(chosen) < 2:
                    raise ValueError("PCA requires at least 2 valid numeric columns.")
                col_indices = [self.dataset.columns.index(c) for c in chosen]
                matrix = []
                skipped_rows = 0
                for r in self.dataset.rows:
                    parsed_row = []
                    row_ok = True
                    for ci in col_indices:
                        raw_v = r[ci] if ci < len(r) else None
                        fv = TabularDataset._to_float_or_none(raw_v)
                        if fv is None:
                            row_ok = False
                            break
                        parsed_row.append(fv)
                    if row_ok:
                        matrix.append(parsed_row)
                    else:
                        skipped_rows += 1
                if len(matrix) < 2:
                    raise ValueError(
                        f"PCA requires at least 2 complete numeric rows across {', '.join(chosen)} "
                        f"(found {len(matrix)} complete, skipped {skipped_rows} with blank/non-numeric cells)."
                    )
                pca_res = StatisticaEngine.pca(matrix, var_names=chosen)
                skip_note = f" | Skipped {skipped_rows} incomplete row(s)" if skipped_rows else ""
                report_lines = [
                    "================================================================================",
                    f"Statistica Principal Component Analysis (PCA): {len(chosen)} Variables (n={len(matrix)}{skip_note})",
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
            except Exception as exc:
                log_suppressed(logger, "Asset Shelf statistical report confirmation dialog failed", exc)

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

    # ==========================================================================
    # Data Wrangling Handlers (Join / Pivot / Melt / Calc / Impute / Undo / SQLite)
    # ==========================================================================
    def _refresh_after_wrangle(self) -> None:
        if not self.dataset:
            return
        self._populate_grid(self.dataset)
        self._update_shelves(self.dataset)
        self._render_current_plot()
        self._mark_dirty()

    def wrangle_join(self, other: TabularDataset, on: Any, how: str = "inner") -> Optional[TabularDataset]:
        if not self.dataset:
            return None
        self.dataset = self.dataset.join(other, on=on, how=how)
        self._refresh_after_wrangle()
        return self.dataset

    def wrangle_pivot(self, index: str, columns: str, values: str, agg: str = "mean") -> Optional[TabularDataset]:
        if not self.dataset:
            return None
        self.dataset = self.dataset.pivot(index=index, columns=columns, values=values, agg=agg)
        self._refresh_after_wrangle()
        return self.dataset

    def wrangle_melt(self, id_vars: List[str], value_vars: Optional[List[str]] = None) -> Optional[TabularDataset]:
        if not self.dataset:
            return None
        self.dataset = self.dataset.melt(id_vars=id_vars, value_vars=value_vars)
        self._refresh_after_wrangle()
        return self.dataset

    def wrangle_groupby(self, group_col: Any, agg_specs: Dict[str, Any]) -> Optional[TabularDataset]:
        if not self.dataset:
            return None
        self.dataset = self.dataset.group_by_agg(group_col, agg_specs)
        self._refresh_after_wrangle()
        return self.dataset

    def wrangle_calc_column(self, name: str, expr: str) -> Optional[TabularDataset]:
        if not self.dataset:
            return None
        self.dataset.add_calculated_column(name, expr, inplace=True)
        self._refresh_after_wrangle()
        return self.dataset

    def wrangle_impute(self, col: str, strategy: str = "mean", constant: Any = 0.0) -> Optional[TabularDataset]:
        if not self.dataset:
            return None
        self.dataset.impute_missing(col, strategy=strategy, constant=constant, inplace=True)
        self._refresh_after_wrangle()
        return self.dataset

    def wrangle_undo(self) -> bool:
        if not self.dataset or not self.dataset.undo():
            return False
        self._refresh_after_wrangle()
        return True

    def wrangle_redo(self) -> bool:
        if not self.dataset or not self.dataset.redo():
            return False
        self._refresh_after_wrangle()
        return True

    def load_sqlite_table(self, db_path: str, table_name: str) -> TabularDataset:
        """Loads a SQLite table strictly in read-only mode (mode=ro) into the active workspace."""
        ds = TabularDataLoader.load_sqlite_table(db_path, table_name)
        self.load_dataset(ds, file_path=None)
        return ds

    def _on_wrangle_join_dialog(self):
        if not self.dataset:
            return
        other_path, _ = QFileDialog.getOpenFileName(
            self, "Select Right Dataset to Join", "", "Data Files (*.csv *.tsv *.xlsx);;All Files (*)"
        )
        if not other_path:
            return
        key_spec, ok = QInputDialog.getText(self, "Join Key", "Enter key column (and optional ,how e.g. ID,left):")
        if not ok or not key_spec.strip():
            return
        parts = [p.strip() for p in key_spec.split(",")]
        on_col = parts[0]
        how = parts[1] if len(parts) > 1 else "inner"
        try:
            other_ds = TabularDataLoader.load_file(other_path)
            self.wrangle_join(other_ds, on=on_col, how=how)
        except Exception as exc:
            QMessageBox.warning(self, "Join Error", str(exc))

    def _on_wrangle_pivot_dialog(self):
        if not self.dataset:
            return
        spec, ok = QInputDialog.getText(self, "Pivot Table", "Enter index,columns,values[,agg] (e.g. Sample,Metric,Score,mean):")
        if not ok or not spec.strip():
            return
        parts = [p.strip() for p in spec.split(",")]
        if len(parts) < 3:
            return
        try:
            self.wrangle_pivot(parts[0], parts[1], parts[2], agg=parts[3] if len(parts) > 3 else "mean")
        except Exception as exc:
            QMessageBox.warning(self, "Pivot Error", str(exc))

    def _on_wrangle_melt_dialog(self):
        if not self.dataset:
            return
        spec, ok = QInputDialog.getText(self, "Melt Columns", "Enter comma-separated id_vars (e.g. Sample):")
        if not ok or not spec.strip():
            return
        id_vars = [p.strip() for p in spec.split(",") if p.strip()]
        try:
            self.wrangle_melt(id_vars)
        except Exception as exc:
            QMessageBox.warning(self, "Melt Error", str(exc))

    def _on_wrangle_calc_dialog(self):
        if not self.dataset:
            return
        spec, ok = QInputDialog.getText(self, "Calculated Column", "Enter NewCol = Expr (e.g. Margin = (Revenue - Cost) / Revenue):")
        if not ok or "=" not in spec:
            return
        name, expr = spec.split("=", 1)
        try:
            self.wrangle_calc_column(name.strip(), expr.strip())
        except Exception as exc:
            QMessageBox.warning(self, "Calculated Column Error", str(exc))

    def _on_wrangle_impute_dialog(self):
        if not self.dataset:
            return
        spec, ok = QInputDialog.getText(self, "Impute Missing", "Enter Column,Strategy (mean|median|mode|constant):")
        if not ok or not spec.strip():
            return
        parts = [p.strip() for p in spec.split(",")]
        col = parts[0]
        strat = parts[1] if len(parts) > 1 else "mean"
        try:
            self.wrangle_impute(col, strategy=strat)
        except Exception as exc:
            QMessageBox.warning(self, "Impute Error", str(exc))

    def _on_load_sqlite_dialog(self):
        db_path, _ = QFileDialog.getOpenFileName(
            self, "Open SQLite Database (Read-Only)", "", "SQLite Databases (*.sqlite *.db *.sqlite3);;All Files (*)"
        )
        if not db_path:
            return
        try:
            tables = TabularDataLoader.list_sqlite_tables(db_path)
            if not tables:
                QMessageBox.information(self, "SQLite", "No user tables found in database.")
                return
            tbl, ok = QInputDialog.getText(self, "Select Table", f"Available: {', '.join(tables[:10])}\nEnter table name:")
            if ok and tbl.strip():
                self.load_sqlite_table(db_path, tbl.strip())
        except Exception as exc:
            QMessageBox.warning(self, "SQLite Error", str(exc))

    # ==========================================================================
    # Tab 4: Multi-Sheet CalcWorkbook Integration
    # ==========================================================================
    def add_workbook_sheet(self, sheet_name: str) -> CalcSheet:
        sheet = self.workbook.add_sheet(sheet_name)
        self.workbook.active_sheet_name = sheet.name
        if hasattr(self, "cb_wb_sheets"):
            self.cb_wb_sheets.blockSignals(True)
            self.cb_wb_sheets.clear()
            self.cb_wb_sheets.addItems(list(self.workbook.sheets.keys()))
            self.cb_wb_sheets.setCurrentText(sheet.name)
            self.cb_wb_sheets.blockSignals(False)
        self._refresh_workbook_grid()
        self._mark_dirty()
        return sheet

    def sync_dataset_to_workbook(self, sheet_name: Optional[str] = None) -> Optional[CalcSheet]:
        if not self.dataset:
            return None
        target_name = sheet_name or self.cb_wb_sheets.currentText() or "Sheet1"
        sheet = self.workbook.get_sheet(target_name)
        sheet._grid.clear()
        sheet.max_row = 0
        sheet.max_col = 0
        for ci, col in enumerate(self.dataset.columns):
            sheet.set_cell(0, ci, col)
        for ri, row in enumerate(self.dataset.rows, start=1):
            for ci, val in enumerate(row):
                if isinstance(val, str) and val.startswith("="):
                    sheet.set_cell(ri, ci, None, formula=val)
                else:
                    sheet.set_cell(ri, ci, val)
        self.recalculate_workbook()
        self._mark_dirty()
        return sheet

    def recalculate_workbook(self) -> None:
        self.workbook.evaluate_all()
        self._refresh_workbook_grid()

    def _refresh_workbook_grid(self) -> None:
        sheet = self.workbook.get_sheet(self.workbook.active_sheet_name)
        mat = sheet.to_matrix()
        nrows = max(len(mat), 1)
        ncols = max(sheet.max_col, 1)
        self._is_populating_wb = True
        self.wb_grid.blockSignals(True)
        try:
            self.wb_grid.clear()
            self.wb_grid.setRowCount(nrows)
            self.wb_grid.setColumnCount(ncols)
            for r_i, row in enumerate(mat):
                for c_i, val in enumerate(row):
                    self.wb_grid.setItem(r_i, c_i, QTableWidgetItem("" if val is None else str(val)))
        finally:
            self.wb_grid.blockSignals(False)
            self._is_populating_wb = False

    def _on_wb_cell_changed(self, item) -> None:
        """Persists direct inline edits in the Multi-Sheet Workbook grid back into CalcSheet and recalculates DAG."""
        if getattr(self, "_is_populating_wb", False) or getattr(self, "_is_restoring", False) or item is None:
            return
        row = item.row()
        col = item.column()
        if row < 0 or col < 0:
            return
        raw = item.text().strip()
        sheet = self.workbook.get_sheet(self.workbook.active_sheet_name)
        if raw.startswith("="):
            sheet.set_cell(row, col, None, formula=raw)
        elif raw == "":
            sheet.set_cell(row, col, None, formula=None)
        else:
            sheet.set_cell(row, col, self._parse_safe_value(raw), formula=None)
        self.recalculate_workbook()
        self._mark_dirty()

    def _on_wb_sheet_changed(self, name: str = "", *_args):
        if name and name in self.workbook.sheets:
            self.workbook.active_sheet_name = name
            self._refresh_workbook_grid()

    def _on_wb_add_sheet(self):
        name, ok = QInputDialog.getText(self, "Add Sheet", "Enter new sheet name:")
        if ok and name.strip():
            self.add_workbook_sheet(name.strip())

    def _on_wb_apply_formula_bar(self):
        try:
            raw = self.txt_wb_formula.text().strip()
            if not raw:
                return
            parts = raw.split(None, 1)
            if len(parts) < 2:
                if "=" in raw:
                    left, right = raw.split("=", 1)
                    ref = left.strip()
                    expr = "=" + right.strip()
                else:
                    return
            else:
                ref, expr = parts[0].strip(), parts[1].strip()
            sheet = self.workbook.get_sheet(self.workbook.active_sheet_name)
            if expr.startswith("="):
                sheet.set_cell_by_ref(ref, None, formula=expr)
            else:
                sheet.set_cell_by_ref(ref, self._parse_safe_value(expr))
            self.recalculate_workbook()
            self._mark_dirty()
        except Exception as exc:
            log_suppressed(logger, "Workbook formula bar edit failed", exc)
            QMessageBox.warning(self, "Formula Error", str(exc))

    def _on_wb_export_ods(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export Workbook (.ods)", "workbook.ods", "OpenDocument Spreadsheet (*.ods)")
        if path:
            try:
                self.workbook.export_ods(path)
                QMessageBox.information(self, "Exported", f"Workbook exported to:\n{path}")
            except Exception as exc:
                log_suppressed(logger, f"Failed exporting workbook ODS to {path}", exc)
                QMessageBox.critical(self, "Export Error", f"Failed to export workbook:\n{exc}")

    def _on_wb_export_xlsx(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export Workbook (.xlsx)", "workbook.xlsx", "Excel Workbook (*.xlsx)")
        if path:
            try:
                saved = XlsxExporter.export_workbook_to_xlsx(self.workbook, path)
                QMessageBox.information(self, "Exported", f"Native formula workbook exported to:\n{saved}")
            except Exception as exc:
                log_suppressed(logger, f"Failed exporting workbook XLSX to {path}", exc)
                QMessageBox.critical(self, "Export Error", f"Failed to export .xlsx:\n{exc}")

    def export_multisheet_xlsx(self, output_path: str) -> str:
        """
        Exports active multi-sheet Data Studio state to native OOXML ``.xlsx``:
        preserves live ``CalcWorkbook`` formulas when workbook content exists,
        or exports all loaded datasets and latest Pivot Table as separate sheets.
        """
        if self._has_workbook_content():
            return XlsxExporter.export_workbook_to_xlsx(self.workbook, output_path)
        ds_map: Dict[str, TabularDataset] = {}
        if self._loaded_datasets:
            ds_map.update(self._loaded_datasets)
        elif self.dataset is not None:
            ds_map[self.dataset.name or "Dataset"] = self.dataset
        if self._last_pivot_dataset is not None:
            ds_map["Pivot_Table"] = self._last_pivot_dataset
        if not ds_map:
            return XlsxExporter.export_workbook_to_xlsx(self.workbook, output_path)
        return XlsxExporter.export_datasets_to_xlsx(ds_map, output_path)

    def _on_export_multisheet_xlsx_dialog(self):
        default_name = f"{(self.dataset.name if self.dataset else 'data_studio').replace(' ', '_')}.xlsx"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Multi-Sheet Excel Workbook", default_name, "Excel Workbooks (*.xlsx)"
        )
        if path:
            try:
                saved = self.export_multisheet_xlsx(path)
                QMessageBox.information(self, "Exported .xlsx", f"Multi-sheet Excel workbook saved to:\n{saved}")
            except Exception as exc:
                log_suppressed(logger, f"Failed exporting multi-sheet .xlsx to {path}", exc)
                QMessageBox.critical(self, "Export Error", f"Failed to export multi-sheet .xlsx:\n{exc}")

    # ==========================================================================
    # Tab 8 & 9: Offline SQL Studio & Visual Pivot Table Builder Helpers
    # ==========================================================================
    def open_sql_studio(self) -> None:
        """Switches active Data Studio sub-tab to Offline SQL Studio and syncs loaded datasets."""
        if hasattr(self, "sql_studio_panel"):
            if self._loaded_datasets:
                self.sql_studio_panel.sync_datasets(self._loaded_datasets)
            self.tabs.setCurrentWidget(self.sql_studio_panel)

    def _on_sql_dataset_created(self, name: str, dataset: Any) -> None:
        """Receives a SQL query result dataset from SqlStudioPanel and routes it into Plot Studio."""
        if not isinstance(dataset, TabularDataset):
            return
        if name and not dataset.name:
            dataset.name = str(name)
        self.load_dataset(dataset, file_path=None)
        self.tabs.setCurrentIndex(1)
        self._render_current_plot()

    def _on_pivot_config_changed(self, *_args) -> None:
        if getattr(self, "_is_populating", False) or getattr(self, "_is_restoring", False):
            return
        if self.dataset is not None:
            self.build_visual_pivot()

    def build_visual_pivot(
        self,
        index_col: Optional[str] = None,
        values_col: Optional[str] = None,
        columns_col: Optional[str] = None,
        agg: Optional[str] = None,
        include_totals: Optional[bool] = None,
    ) -> Optional[TabularDataset]:
        """Builds a live visual Pivot Table from the active dataset and populates ``self.pivot_grid``."""
        if not self.dataset:
            if hasattr(self, "lbl_pivot_status"):
                self.lbl_pivot_status.setText("Load a dataset before building a Pivot Table.")
            return None

        idx_c = index_col or self._safe_combo_text("cb_pivot_rows", "")
        val_c = values_col or self._safe_combo_text("cb_pivot_vals", "")
        col_c = (
            self._safe_combo_text("cb_pivot_cols", "(None)")
            if columns_col is None
            else columns_col
        )
        agg_fn = agg or self._safe_combo_text("cb_pivot_agg", "sum")
        totals = self._safe_check_state("chk_pivot_totals", True) if include_totals is None else bool(include_totals)

        if not idx_c or idx_c not in self.dataset.columns or not val_c or val_c not in self.dataset.columns:
            return None
        eff_col = None if col_c in ("", "(None)") else col_c

        try:
            piv_ds = self.dataset.build_pivot_table(
                index_col=idx_c,
                values_col=val_c,
                columns_col=eff_col,
                agg=agg_fn,
                include_totals=totals,
            )
        except Exception as exc:
            log_suppressed(logger, "Visual pivot build failed", exc)
            if hasattr(self, "lbl_pivot_status"):
                self.lbl_pivot_status.setText(f"Pivot Error: {exc}")
            return None

        self._last_pivot_dataset = piv_ds
        if hasattr(self, "pivot_grid"):
            self.pivot_grid.blockSignals(True)
            self.pivot_grid.clear()
            self.pivot_grid.setColumnCount(piv_ds.col_count)
            self.pivot_grid.setRowCount(piv_ds.row_count)
            self.pivot_grid.setHorizontalHeaderLabels(piv_ds.columns)
            for r_i, row in enumerate(piv_ds.rows):
                for c_i, val in enumerate(row):
                    txt = "" if val is None else (f"{val:.4g}" if isinstance(val, float) else str(val))
                    self.pivot_grid.setItem(r_i, c_i, QTableWidgetItem(txt))
            self.pivot_grid.blockSignals(False)

        if hasattr(self, "lbl_pivot_status"):
            col_desc = f" × {eff_col}" if eff_col else ""
            self.lbl_pivot_status.setText(
                f"Pivot ({agg_fn.upper()} of {val_c} by {idx_c}{col_desc}): "
                f"{piv_ds.row_count:,} row(s) × {piv_ds.col_count} col(s)."
            )
        return piv_ds

    def plot_pivot_table(self) -> Optional[TabularDataset]:
        """Sends the active Pivot Table (excluding Grand Total row) into Tableau Plot Studio."""
        piv = self._last_pivot_dataset or self.build_visual_pivot()
        if piv is None:
            return None
        plot_rows = [r for r in piv.rows if not (r and str(r[0]) == "Grand Total")]
        plot_cols = [c for c in piv.columns if c != "Grand Total"]
        keep_indices = [piv.columns.index(c) for c in plot_cols]
        clean_rows = [[r[i] if i < len(r) else None for i in keep_indices] for r in plot_rows]
        plot_ds = TabularDataset(piv.name, plot_cols, clean_rows)
        self.load_dataset(plot_ds, file_path=None)
        self.tabs.setCurrentIndex(1)
        self._render_current_plot()
        return plot_ds

    def export_pivot_xlsx(self, output_path: str) -> Optional[str]:
        """Exports the active Pivot Table to native OOXML ``.xlsx``."""
        piv = self._last_pivot_dataset or self.build_visual_pivot()
        if piv is None:
            return None
        return XlsxExporter.export_datasets_to_xlsx({"Pivot_Table": piv}, output_path)

    def _on_pivot_export_xlsx_dialog(self) -> None:
        piv = self._last_pivot_dataset or self.build_visual_pivot()
        if piv is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Pivot Table (.xlsx)", "pivot_table.xlsx", "Excel Files (*.xlsx)")
        if path:
            try:
                saved = self.export_pivot_xlsx(path)
                QMessageBox.information(self, "Exported Pivot", f"Pivot table exported to:\n{saved}")
            except Exception as exc:
                log_suppressed(logger, f"Failed exporting pivot XLSX to {path}", exc)
                QMessageBox.critical(self, "Export Error", str(exc))

    def export_pivot_booktabs(self) -> str:
        """Converts the active Pivot Table to Booktabs LaTeX and emits ``insert_latex_requested``."""
        piv = self._last_pivot_dataset or self.build_visual_pivot()
        if piv is None:
            return ""
        latex = TableExporter.to_latex(
            piv,
            max_rows=50,
            caption=f"Pivot Table Summary ({piv.name})",
            label="tab:pivot_summary",
        )
        self.insert_latex_requested.emit(latex)
        return latex

    # ==========================================================================
    # Tab 5: Interactive ReactiveDashboard Integration
    # ==========================================================================
    def build_dashboard(self, slice_col: Optional[str] = None) -> Optional[str]:
        if not self.dataset:
            return None
        dash = ReactiveDashboard(name=f"{self.dataset.name} — Executive Dashboard", base_dataset=self.dataset)
        dash.add_kpi("Total Records", lambda d: float(d.row_count), format_pattern="{:,.0f}")
        num_cols = [c for c in self.dataset.columns if self.dataset.col_types.get(c) == "numeric"]
        for nc in num_cols[:3]:
            dash.add_kpi(
                f"Mean {nc}",
                lambda d, col=nc: (sum(d.get_numeric_values(col)) / max(1, len(d.get_numeric_values(col)))),
                format_pattern="{:,.2f}",
            )

        cat_cols = [c for c in self.dataset.columns if self.dataset.col_types.get(c) != "numeric"]
        chosen_slice = slice_col or (
            self.cb_dash_slice_col.currentText()
            if hasattr(self, "cb_dash_slice_col") and self.cb_dash_slice_col.currentText() in self.dataset.columns
            else (cat_cols[0] if cat_cols else None)
        )
        if hasattr(self, "cb_dash_slice_col"):
            self.cb_dash_slice_col.blockSignals(True)
            self.cb_dash_slice_col.clear()
            self.cb_dash_slice_col.addItems(cat_cols or self.dataset.columns)
            if chosen_slice:
                self.cb_dash_slice_col.setCurrentText(chosen_slice)
            self.cb_dash_slice_col.blockSignals(False)

        if chosen_slice and chosen_slice in self.dataset.columns:
            sl = dash.add_slice(f"Filter {chosen_slice}", "dropdown", chosen_slice)
            if hasattr(self, "cb_dash_slice_val"):
                self.cb_dash_slice_val.blockSignals(True)
                self.cb_dash_slice_val.clear()
                self.cb_dash_slice_val.addItems([str(o) for o in sl.options])
                self.cb_dash_slice_val.blockSignals(False)

        self.dashboard = dash
        html_out = dash.render_html_dashboard()
        if hasattr(self, "dashboard_preview"):
            self.dashboard_preview.set_dashboard_html(html_out, self._render_dashboard_fallback_html(dash))
        return html_out

    def set_dashboard_slice(self, value: str) -> Optional[str]:
        if not self.dashboard or not self.dashboard.slices:
            return None
        self.dashboard.set_slice_value(self.dashboard.slices[0].name, value)
        html_out = self.dashboard.render_html_dashboard()
        if hasattr(self, "dashboard_preview"):
            self.dashboard_preview.set_dashboard_html(html_out, self._render_dashboard_fallback_html(self.dashboard))
        return html_out

    def _on_dashboard_slice_col_changed(self, col_name: str = "", *_args):
        if self.dataset and col_name in self.dataset.columns:
            self.build_dashboard(slice_col=col_name)

    def _on_dashboard_slice_val_changed(self, val: str = "", *_args):
        if self.dashboard and val:
            self.set_dashboard_slice(val)

    def _on_export_dashboard_html(self):
        if not self.dashboard:
            self.build_dashboard()
        if not self.dashboard:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Offline Dashboard", "dashboard.html", "HTML Files (*.html)")
        if path:
            try:
                atomic_write(path, self.dashboard.render_html_dashboard())
                QMessageBox.information(self, "Exported", f"Offline dashboard saved to:\n{path}")
            except Exception as exc:
                log_suppressed(logger, f"Failed exporting dashboard HTML to {path}", exc)
                QMessageBox.critical(self, "Export Error", f"Failed to export dashboard:\n{exc}")

    # ==========================================================================
    # Tab 6: KNIME DAG Pipeline Integration
    # ==========================================================================
    def add_knime_node(self, node_type: str, config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        step = {
            "id": f"node_{len(self._knime_steps) + 1}",
            "type": node_type,
            "config": dict(config or {}),
        }
        self._knime_steps.append(step)
        self._render_knime_status()
        self._mark_dirty()
        return step

    def clear_knime_pipeline(self) -> None:
        self._knime_steps.clear()
        self._last_knime_output = None
        self.knime_pipeline = KnimePipeline("Data Studio DAG")
        if hasattr(self, "txt_knime_output"):
            self.txt_knime_output.setPlainText("KNIME DAG cleared.")
        self._mark_dirty()

    def _render_knime_status(self) -> None:
        lines = ["=== KNIME DAG Pipeline Steps ==="]
        for idx, st in enumerate(self._knime_steps, start=1):
            lines.append(f"  {idx}. [{st['type']}] {json.dumps(st['config'])}")
        if hasattr(self, "txt_knime_output"):
            self.txt_knime_output.setPlainText("\n".join(lines))

    def _on_knime_add_node(self):
        ntype = self.cb_knime_node_type.currentText()
        raw_cfg = self.txt_knime_config.text().strip()
        try:
            cfg = self._parse_safe_params(raw_cfg) if raw_cfg else {}
        except Exception as exc:
            QMessageBox.warning(self, "Invalid Node Config", str(exc))
            return
        self.add_knime_node(ntype, cfg)

    def run_knime_pipeline(self) -> Optional[TabularDataset]:
        if not self.dataset:
            if hasattr(self, "txt_knime_output"):
                self.txt_knime_output.setPlainText("No active dataset loaded for KNIME DAG execution.")
            return None

        node_cls_map = {
            "RowFilter": RowFilterNode,
            "Normalizer": NormalizerNode,
            "GroupBy": GroupByAggregatorNode,
            "MissingValueHandler": MissingValueHandlerNode,
            "DuplicateRemover": DuplicateRemoverNode,
            "ColumnFilter": ColumnFilterNode,
        }

        try:
            pipe = KnimePipeline(f"DAG: {self.dataset.name}")
            src = CSVReaderNode("source", name="Active Dataset", config={"dataset": self.dataset})
            pipe.add_node(src)
            prev_id = "source"

            for st in self._knime_steps:
                cls = node_cls_map.get(st["type"])
                if cls is None:
                    continue
                node = cls(st["id"], name=st["type"], config=st["config"])
                pipe.add_node(node)
                pipe.connect(prev_id, st["id"])
                prev_id = st["id"]

            self.knime_pipeline = pipe
            outputs = pipe.execute()
            final_ds = outputs.get(prev_id, self.dataset)
            self._last_knime_output = final_ds

            summary = [
                f"=== KNIME DAG Executed ({len(pipe.nodes)} nodes) ===",
                f"Output Dataset: {final_ds.name} ({final_ds.row_count} rows x {final_ds.col_count} cols)",
                f"Columns: {', '.join(final_ds.columns)}",
            ]
            if hasattr(self, "txt_knime_output"):
                self.txt_knime_output.setPlainText("\n".join(summary))
            return final_ds
        except Exception as exc:
            log_suppressed(logger, "KNIME DAG pipeline execution failed", exc)
            if hasattr(self, "txt_knime_output"):
                self.txt_knime_output.setPlainText(f"❌ KNIME DAG Execution Error: {exc}")
            return None

    def _on_knime_load_output(self):
        if self._last_knime_output is not None:
            self.load_dataset(self._last_knime_output, file_path=None)

    # ==========================================================================
    # Tab 7: Opt-In Local Python / Rscript Runner (Auto-Pins to Asset Shelf!)
    # ==========================================================================
    def _finalize_script_result(self, res: Dict[str, Any]) -> Dict[str, Any]:
        pinned_assets = list(res.get("pinned_assets") or [])
        for asset in pinned_assets:
            self.pin_to_shelf_requested.emit(asset)

        rc = res.get("returncode", -1)
        stdout = res.get("stdout", "")
        stderr = res.get("stderr", "")
        out_text = f"=== Exit Code: {rc} ===\n{stdout}"
        if stderr.strip():
            out_text += f"\n--- stderr ---\n{stderr}"
        if pinned_assets:
            out_text += f"\n--- Auto-Pinned to Asset Shelf ({len(pinned_assets)}) ---\n" + "\n".join(
                f"  • {a.title} ({a.file_path})" for a in pinned_assets
            )
        if hasattr(self, "txt_script_output"):
            self.txt_script_output.setPlainText(out_text)
        if hasattr(self, "btn_run_script"):
            self.btn_run_script.setEnabled(True)
        if hasattr(self, "btn_cancel_script"):
            self.btn_cancel_script.setEnabled(False)

        self._last_script_result = res
        self.script_finished.emit(res)
        return res

    def _cleanup_script_worker(self, worker: Any) -> None:
        """Removes a completed script worker only after QThread::isRunning() is False to prevent SIGABRT."""
        if worker is None:
            return
        try:
            if hasattr(worker, "isRunning") and worker.isRunning() and hasattr(worker, "wait"):
                worker.wait(500)
            if hasattr(worker, "isRunning") and worker.isRunning():
                return
        except Exception as exc:
            log_suppressed(logger, "DataStudio script worker cleanup wait warning", exc)
            return
        if worker is self._script_worker:
            self._script_worker = None
        if worker in self._retired_script_workers:
            self._retired_script_workers.remove(worker)

    def _on_script_worker_finished(self, res: Dict[str, Any], worker: Any = None) -> None:
        if worker is not None and worker is self._script_worker:
            # Retain worker in _retired_script_workers until Qt's native QThread.finished completes
            if worker not in self._retired_script_workers:
                self._retired_script_workers.append(worker)
            self._script_worker = None
            self._cleanup_script_worker(worker)
        if isinstance(res, dict):
            self._finalize_script_result(res)

    def cancel_local_script(self) -> bool:
        """Cancels any active background local script QThread worker cleanly."""
        worker = getattr(self, "_script_worker", None)
        if worker is not None and hasattr(worker, "isRunning") and worker.isRunning():
            worker.cancel()
            if hasattr(self, "btn_cancel_script"):
                self.btn_cancel_script.setEnabled(False)
            if hasattr(self, "txt_script_output"):
                self.txt_script_output.setPlainText("Cancelling running script...")
            return True
        return False

    def shutdown(self, timeout_ms: int = 2000) -> None:
        """Gracefully cancels and waits on any running local script QThread workers."""
        workers = []
        if getattr(self, "_script_worker", None) is not None:
            workers.append(self._script_worker)
        workers.extend(list(getattr(self, "_retired_script_workers", [])))
        for w in workers:
            if w is None:
                continue
            try:
                if hasattr(w, "cancel"):
                    w.cancel()
                if hasattr(w, "isRunning") and w.isRunning() and hasattr(w, "wait"):
                    w.wait(int(timeout_ms))
            except Exception as exc:
                log_suppressed(logger, "DataStudio script worker shutdown wait warning", exc)
        self._script_worker = None
        self._retired_script_workers.clear()
        if hasattr(self, "sql_studio_panel"):
            self.sql_studio_panel.shutdown()

    def run_local_script(
        self,
        code: Optional[str] = None,
        language: Optional[str] = None,
        *,
        allow_execute: Optional[bool] = None,
        timeout: int = 15,
        blocking: bool = True,
    ) -> Dict[str, Any]:
        """
        Opt-in isolated subprocess runner for local Python or Rscript analytics.
        Strictly blocked unless ``allow_execute=True`` or ``chk_allow_script_exec`` is checked.
        Zero ``eval()`` or ``exec()``. Uses air-gapped proxy env and self-cleaning TemporaryDirectory.
        GUI clicks pass ``blocking=False`` to run on a cancellable QThread off the main GUI thread;
        headless mode or ``blocking=True`` executes synchronously and returns the completed result dict.
        """
        permitted = self._safe_check_state("chk_allow_script_exec", False) if allow_execute is None else bool(allow_execute)
        script_src = code if code is not None else self.txt_script_editor.toPlainText()
        lang_raw = (language or self._safe_combo_text("cb_script_lang", "Python")).strip().lower()
        is_r = lang_raw.startswith("r")

        if not permitted:
            msg = "Execution blocked: local script execution is disabled by default (check Opt-In box or pass allow_execute=True)."
            if hasattr(self, "txt_script_output"):
                self.txt_script_output.setPlainText(msg)
            res = {"executed": False, "blocked": True, "cancelled": False, "stdout": "", "stderr": msg, "pinned_assets": []}
            self._last_script_result = res
            return res

        # Snapshot dataset so background thread never races live GUI edits
        ds_snapshot = TabularDataset.from_dict(self.dataset.to_dict()) if self.dataset is not None else None

        if not blocking and PYQT_AVAILABLE:
            # Retire any prior running worker without dropping its Python ref before finished
            prev = self._script_worker
            if prev is not None and hasattr(prev, "isRunning") and prev.isRunning():
                prev.cancel()
                if prev not in self._retired_script_workers:
                    self._retired_script_workers.append(prev)
                prev.finished.connect(lambda w=prev: self._cleanup_script_worker(w))

            worker = _LocalScriptWorker(
                script_src,
                is_r=is_r,
                dataset=ds_snapshot,
                project_path=self.project_path,
                timeout=timeout,
                parent=self,
            )
            self._script_worker = worker
            worker.finished_result.connect(lambda res, w=worker: self._on_script_worker_finished(res, w))
            worker.finished.connect(lambda w=worker: self._cleanup_script_worker(w))
            if hasattr(self, "btn_run_script"):
                self.btn_run_script.setEnabled(False)
            if hasattr(self, "btn_cancel_script"):
                self.btn_cancel_script.setEnabled(True)
            if hasattr(self, "txt_script_output"):
                self.txt_script_output.setPlainText("Running local script in isolated background thread...")
            worker.start()
            return {"executed": False, "running": True, "blocked": False, "cancelled": False, "pinned_assets": []}

        res = _execute_local_script_core(
            script_src,
            is_r=is_r,
            dataset=ds_snapshot,
            project_path=self.project_path,
            timeout=timeout,
        )
        return self._finalize_script_result(res)

    def _on_run_local_script_clicked(self):
        self.run_local_script(blocking=not PYQT_AVAILABLE)


# Public alias matching module filename (`data_viewer_widget.py`)
DataViewerWidget = DataStudioWidget
