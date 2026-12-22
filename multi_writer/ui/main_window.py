"""
Multi-Writer — Main Desktop Studio Shell & Workspace Coordinator
======================================================================
Module:       multi_writer.ui.main_window
Layer:        Desktop UI
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (os, re, sys, time, tempfile, pathlib); multi_writer.*; PySide6 via qt_compat

Purpose:
    Implements `MultiWriterApp` (`MainWindow`), the unified VS Code / Scrivener-
    grade studio shell coordinating the Activity Rail, Binder tree, Dual Split
    Editor, Markdown/LaTeX/Word editors, Corkboard, Outliner, Scrivenings,
    Plottr, Reference Library, Data Studio, Knowledge Graph, Review/Readability
    dialogs, and the Air-Gapped Offline AI dock.

Key Invariants & Design Notes:
    - Uses `multi_writer.ui.qt_compat` (PySide6-first LGPLv3) and routes every
      HTML/SVG modal viewer through `_create_html_view_widget()` guarded by
      `can_use_webengine()` so offscreen/CI sessions never instantiate WebEngine.
    - Coalesces keystrokes with an 800 ms `save_debounce_timer`, persists crash-
      recovery journals every 25 s, and runs a rolling 5-minute + on-save
      SHA-256 content-deduplicated `auto_version_timer` (retaining last 30).
    - Credits active co-author/reviewer identity (`get_active_author()`, stored
      in `QSettings`) across saves, snapshots, comments, and tracked changes.
    - Stops all Qt timers, flushes pending writes, clears committed recovery
      journals, and shuts down managed Ollama runtimes cleanly in `closeEvent`.
"""

import hashlib
import os
import re
import sys
import time
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from multi_writer.ui.qt_compat import (
    QtWidgets,
    QtCore,
    QtGui,
    QtWebEngineWidgets,
    Signal,
    pyqtSignal,
    Slot,
    pyqtSlot,
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    WEBENGINE_AVAILABLE,
    can_use_webengine,
)

if QT_AVAILABLE:
    QMainWindow = QtWidgets.QMainWindow
    QWidget = QtWidgets.QWidget
    QFrame = QtWidgets.QFrame
    QHBoxLayout = QtWidgets.QHBoxLayout
    QVBoxLayout = QtWidgets.QVBoxLayout
    QSplitter = QtWidgets.QSplitter
    QTabWidget = QtWidgets.QTabWidget
    QMenuBar = QtWidgets.QMenuBar
    QMenu = QtWidgets.QMenu
    QFileDialog = QtWidgets.QFileDialog
    QMessageBox = QtWidgets.QMessageBox
    QInputDialog = QtWidgets.QInputDialog
    QApplication = QtWidgets.QApplication
    QLineEdit = QtWidgets.QLineEdit
    QLabel = QtWidgets.QLabel
    QToolBar = QtWidgets.QToolBar
    QToolButton = QtWidgets.QToolButton
    QPushButton = QtWidgets.QPushButton
    QStatusBar = QtWidgets.QStatusBar
    QSizePolicy = QtWidgets.QSizePolicy
    QDialog = QtWidgets.QDialog
    QPlainTextEdit = QtWidgets.QPlainTextEdit
    QTextBrowser = QtWidgets.QTextBrowser
    QComboBox = QtWidgets.QComboBox
    QListWidget = QtWidgets.QListWidget
    QListWidgetItem = QtWidgets.QListWidgetItem
    QCheckBox = QtWidgets.QCheckBox
    QSpinBox = QtWidgets.QSpinBox
    QFormLayout = QtWidgets.QFormLayout
    Qt = QtCore.Qt
    QTimer = QtCore.QTimer
    QStandardPaths = QtCore.QStandardPaths
    QSettings = QtCore.QSettings
    QUrl = QtCore.QUrl
    QAction = getattr(QtGui, "QAction", None) or getattr(QtWidgets, "QAction")
    QKeySequence = QtGui.QKeySequence
    QIcon = QtGui.QIcon
    QDesktopServices = QtGui.QDesktopServices
else:
    class _DummySignal:
        def __init__(self):
            self._cbs = []

        def connect(self, cb):
            self._cbs.append(cb)

        def emit(self, *a, **k):
            for cb in list(self._cbs):
                cb(*a, **k)

    class _BaseHeadlessWidget:
        def __init__(self, *a, **k):
            self._visible = True
            self._object_name = ""
            self._stylesheet = ""
            self._props: Dict[str, Any] = {}
            self._tooltip = ""
            self._enabled = True
            self._signals_blocked = False

        def setObjectName(self, name: str):
            self._object_name = str(name)

        def objectName(self) -> str:
            return self._object_name

        def setProperty(self, name: str, val: Any):
            self._props[name] = val

        def property(self, name: str) -> Any:
            return self._props.get(name)

        def setStyleSheet(self, ss: str):
            self._stylesheet = str(ss)

        def styleSheet(self) -> str:
            return self._stylesheet

        def setToolTip(self, tip: str):
            self._tooltip = str(tip)

        def toolTip(self) -> str:
            return self._tooltip

        def setVisible(self, vis: bool):
            self._visible = bool(vis)

        def isVisible(self) -> bool:
            return self._visible

        def isHidden(self) -> bool:
            return not self._visible

        def show(self):
            self._visible = True

        def hide(self):
            self._visible = False

        def setEnabled(self, en: bool):
            self._enabled = bool(en)

        def isEnabled(self) -> bool:
            return self._enabled

        def blockSignals(self, val: bool) -> bool:
            prev = self._signals_blocked
            self._signals_blocked = bool(val)
            return prev

        def setFixedWidth(self, *a):
            pass

        def setMinimumWidth(self, *a):
            pass

        def setMaximumWidth(self, *a):
            pass

        def setFixedHeight(self, *a):
            pass

        def setMinimumHeight(self, *a):
            pass

        def setMaximumHeight(self, *a):
            pass

        def setFixedSize(self, *a):
            pass

        def setSizePolicy(self, *a):
            pass

        def setContentsMargins(self, *a):
            pass

        def setLayout(self, *a):
            pass

        def raise_(self):
            pass

        def setFocus(self):
            pass

    class QWidget(_BaseHeadlessWidget):
        pass

    class QFrame(_BaseHeadlessWidget):
        pass

    class QHBoxLayout:
        def __init__(self, *a, **k):
            pass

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

    class QVBoxLayout(QHBoxLayout):
        pass

    class QSplitter(_BaseHeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._widgets: List[Any] = []
            self._sizes: List[int] = [230, 1100]

        def addWidget(self, w):
            self._widgets.append(w)

        def setSizes(self, sizes):
            self._sizes = list(sizes)

        def sizes(self) -> List[int]:
            return list(self._sizes)

        def setStretchFactor(self, *a):
            pass

        def setCollapsible(self, *a):
            pass

        def setChildrenCollapsible(self, *a):
            pass

    class _DummyTabBar:
        def setExpanding(self, *a):
            pass

        def setElideMode(self, *a):
            pass

        def setDrawBase(self, *a):
            pass

    class QTabWidget(_BaseHeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._tabs: List[Tuple[Any, str]] = []
            self._tab_visible: Dict[int, bool] = {}
            self._current_index: int = -1
            self._tab_bar = _DummyTabBar()
            self.currentChanged = _DummySignal()

        def setDocumentMode(self, *a):
            pass

        def tabBar(self):
            return self._tab_bar

        def addTab(self, widget, label: str = "") -> int:
            idx = len(self._tabs)
            self._tabs.append((widget, str(label)))
            self._tab_visible[idx] = True
            if self._current_index == -1:
                self._current_index = 0
            return idx

        def count(self) -> int:
            return len(self._tabs)

        def widget(self, idx: int):
            if 0 <= idx < len(self._tabs):
                return self._tabs[idx][0]
            return None

        def tabText(self, idx: int) -> str:
            if 0 <= idx < len(self._tabs):
                return self._tabs[idx][1]
            return ""

        def indexOf(self, widget) -> int:
            for idx, (w, _lbl) in enumerate(self._tabs):
                if w is widget:
                    return idx
            return -1

        def setTabVisible(self, idx: int, visible: bool):
            if 0 <= idx < len(self._tabs):
                self._tab_visible[idx] = bool(visible)

        def isTabVisible(self, idx: int) -> bool:
            return bool(self._tab_visible.get(idx, False))

        def currentIndex(self) -> int:
            return self._current_index

        def currentWidget(self):
            return self.widget(self._current_index)

        def setCurrentIndex(self, idx: int):
            if 0 <= idx < len(self._tabs) and idx != self._current_index:
                self._current_index = idx
                self.currentChanged.emit(idx)

        def setCurrentWidget(self, widget):
            idx = self.indexOf(widget)
            if idx != -1:
                self.setCurrentIndex(idx)

    class QAction:
        def __init__(self, text: str = "", parent=None):
            self._text = str(text)
            self._checkable = False
            self._checked = False
            self._enabled = True
            self._shortcut = None
            self._tooltip = ""
            self.triggered = _DummySignal()

        def text(self) -> str:
            return self._text

        def setText(self, text: str):
            self._text = str(text)

        def setShortcut(self, sc):
            self._shortcut = sc

        def setToolTip(self, tip: str):
            self._tooltip = str(tip)

        def setCheckable(self, val: bool):
            self._checkable = bool(val)

        def isCheckable(self) -> bool:
            return self._checkable

        def setChecked(self, val: bool):
            self._checked = bool(val)

        def isChecked(self) -> bool:
            return self._checked

        def setEnabled(self, val: bool):
            self._enabled = bool(val)

        def isEnabled(self) -> bool:
            return self._enabled

    class QMenu:
        def __init__(self, title: str = "", parent=None):
            self._title = str(title)
            self._actions: List[Any] = []
            self._submenus: List["QMenu"] = []
            self._enabled = True

        def title(self) -> str:
            return self._title

        def addAction(self, action_or_text):
            if isinstance(action_or_text, str):
                act = QAction(action_or_text)
                self._actions.append(act)
                return act
            self._actions.append(action_or_text)
            return action_or_text

        def addMenu(self, title_or_menu):
            if isinstance(title_or_menu, QMenu):
                self._submenus.append(title_or_menu)
                return title_or_menu
            sub = QMenu(str(title_or_menu), self)
            self._submenus.append(sub)
            return sub

        def addSeparator(self):
            pass

        def clear(self):
            self._actions.clear()
            self._submenus.clear()

        def actions(self) -> List[Any]:
            return list(self._actions)

        def setEnabled(self, val: bool):
            self._enabled = bool(val)

    class QMenuBar:
        def __init__(self, *a, **k):
            self._menus: List[QMenu] = []

        def addMenu(self, title: str) -> QMenu:
            menu = QMenu(title, self)
            self._menus.append(menu)
            return menu

    class QToolBar(_BaseHeadlessWidget):
        def __init__(self, title: str = "", *a, **k):
            super().__init__(*a, **k)
            self._title = title
            self._actions: List[Any] = []
            self._widgets: List[Any] = []

        def setMovable(self, *a):
            pass

        def addAction(self, act):
            self._actions.append(act)
            return act

        def addWidget(self, w):
            self._widgets.append(w)
            return w

        def addSeparator(self):
            pass

    class QStatusBar(_BaseHeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._widgets: List[Any] = []

        def addWidget(self, w, *a):
            self._widgets.append(w)

        def addPermanentWidget(self, w, *a):
            self._widgets.append(w)

    class QToolButton(_BaseHeadlessWidget):
        class ToolButtonPopupMode:
            InstantPopup = 2

        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._text = ""
            self._checkable = False
            self._checked = False
            self._menu = None
            self.clicked = _DummySignal()

        def setText(self, text: str):
            self._text = str(text)

        def text(self) -> str:
            return self._text

        def setCheckable(self, val: bool):
            self._checkable = bool(val)

        def isCheckable(self) -> bool:
            return self._checkable

        def setChecked(self, val: bool):
            self._checked = bool(val)

        def isChecked(self) -> bool:
            return self._checked

        def setToolButtonStyle(self, *a):
            pass

        def setPopupMode(self, *a):
            pass

        def setMenu(self, menu):
            self._menu = menu

        def menu(self):
            return self._menu

        def click(self):
            if self._checkable:
                self._checked = not self._checked
            self.clicked.emit(self._checked)

    class QPushButton(_BaseHeadlessWidget):
        def __init__(self, text: str = "", *a, **k):
            super().__init__(*a, **k)
            self._text = str(text)
            self._checkable = False
            self._checked = False
            self.clicked = _DummySignal()

        def setText(self, text: str):
            self._text = str(text)

        def text(self) -> str:
            return self._text

        def setCheckable(self, val: bool):
            self._checkable = bool(val)

        def setChecked(self, val: bool):
            self._checked = bool(val)

        def isChecked(self) -> bool:
            return self._checked

        def click(self):
            self.clicked.emit(self._checked)

    class QLineEdit(_BaseHeadlessWidget):
        class EchoMode:
            Normal = 0
            Password = 2

        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._text = ""
            self._placeholder = ""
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

    class QLabel(_BaseHeadlessWidget):
        def __init__(self, text: str = "", *a, **k):
            super().__init__(*a, **k)
            self._text = str(text)

        def setText(self, text: str):
            self._text = str(text)

        def text(self) -> str:
            return self._text

    class QMainWindow(_BaseHeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._window_title = ""
            self._menu_bar = QMenuBar()
            self._status_bar = QStatusBar()
            self._toolbars: List[QToolBar] = []
            self._docks: List[Any] = []
            self._maximized = False
            self._fullscreen = False

        def setWindowTitle(self, title: str):
            self._window_title = str(title)

        def windowTitle(self) -> str:
            return self._window_title

        def resize(self, *a):
            pass

        def setCentralWidget(self, w):
            self._central = w

        def menuBar(self) -> QMenuBar:
            return self._menu_bar

        def statusBar(self) -> QStatusBar:
            return self._status_bar

        def addToolBar(self, title: str = "") -> QToolBar:
            tb = QToolBar(title, self)
            self._toolbars.append(tb)
            return tb

        def addDockWidget(self, area, dock):
            self._docks.append(dock)

        def tabifyDockWidget(self, first, second):
            pass

        def showFullScreen(self):
            self._fullscreen = True

        def showNormal(self):
            self._fullscreen = False
            self._maximized = False

        def showMaximized(self):
            self._maximized = True

        def isMaximized(self) -> bool:
            return self._maximized

        def saveGeometry(self) -> bytes:
            return b""

        def restoreGeometry(self, geom) -> bool:
            return bool(geom)

        def close(self):
            pass

        def closeEvent(self, event):
            pass

    class QMessageBox:
        class StandardButton:
            Yes = 1
            No = 2
            Save = 4
            Discard = 8
            Cancel = 16

        @staticmethod
        def critical(*a, **k):
            pass

        @staticmethod
        def warning(*a, **k):
            pass

        @staticmethod
        def information(*a, **k):
            pass

        @staticmethod
        def question(*a, **k):
            return QMessageBox.StandardButton.Discard

    class QInputDialog:
        @staticmethod
        def getText(*a, **k):
            return ("", False)

        @staticmethod
        def getInt(*a, **k):
            return (1000, False)

    class QDialog(_BaseHeadlessWidget):
        def setWindowTitle(self, *a):
            pass

        def resize(self, *a):
            pass

        def close(self):
            pass

        def accept(self):
            pass

        def reject(self):
            pass

        def exec(self):
            return 0

    class QPlainTextEdit(_BaseHeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._text = ""
            self._read_only = False
            self.textChanged = _DummySignal()

        def setPlainText(self, t: str):
            self._text = str(t)
            if not self._signals_blocked:
                self.textChanged.emit()

        def toPlainText(self) -> str:
            return self._text

        def setReadOnly(self, ro: bool):
            self._read_only = bool(ro)

        def isReadOnly(self) -> bool:
            return self._read_only

        def setPlaceholderText(self, *a):
            pass

        def setMaximumHeight(self, *a):
            pass

    class QTextBrowser(_BaseHeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._html = ""
            self._text = ""

        def setOpenExternalLinks(self, *a):
            pass

        def setHtml(self, h: str):
            self._html = str(h)
            self._text = str(h)

        def toHtml(self) -> str:
            return self._html

        def setPlainText(self, t: str):
            self._text = str(t)

        def toPlainText(self) -> str:
            return self._text

    class QComboBox(_BaseHeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._entries: List[Tuple[str, Any]] = []
            self._idx = -1
            self.currentIndexChanged = _DummySignal()
            self.currentTextChanged = _DummySignal()

        def clear(self):
            self._entries.clear()
            self._idx = -1

        def addItem(self, label: str, userData: Any = None):
            self._entries.append((str(label), userData))
            if self._idx == -1:
                self._idx = 0

        def count(self) -> int:
            return len(self._entries)

        def currentIndex(self) -> int:
            return self._idx

        def setCurrentIndex(self, idx: int):
            if 0 <= idx < len(self._entries):
                changed = idx != self._idx
                self._idx = idx
                if changed and not self._signals_blocked:
                    self.currentIndexChanged.emit(idx)
                    self.currentTextChanged.emit(self._entries[idx][0])

        def currentData(self) -> Any:
            if 0 <= self._idx < len(self._entries):
                return self._entries[self._idx][1]
            return None

        def currentText(self) -> str:
            if 0 <= self._idx < len(self._entries):
                return self._entries[self._idx][0]
            return ""

        def itemData(self, idx: int) -> Any:
            if 0 <= idx < len(self._entries):
                return self._entries[idx][1]
            return None

        def itemText(self, idx: int) -> str:
            if 0 <= idx < len(self._entries):
                return self._entries[idx][0]
            return ""

        def findData(self, val: Any) -> int:
            for i, (_lbl, d) in enumerate(self._entries):
                if d == val:
                    return i
            return -1

        def findText(self, text: str) -> int:
            for i, (lbl, _d) in enumerate(self._entries):
                if lbl == text:
                    return i
            return -1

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

    class QListWidget(_BaseHeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._items: List[QListWidgetItem] = []
            self._row = -1
            self.itemClicked = _DummySignal()
            self.itemDoubleClicked = _DummySignal()

        def clear(self):
            self._items.clear()
            self._row = -1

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
                self._row = row

        def currentItem(self) -> Optional[QListWidgetItem]:
            if 0 <= self._row < len(self._items):
                return self._items[self._row]
            return None

    class QCheckBox(_BaseHeadlessWidget):
        def __init__(self, text: str = "", *a, **k):
            super().__init__(*a, **k)
            self._text = str(text)
            self._checked = False
            self.toggled = _DummySignal()

        def text(self) -> str:
            return self._text

        def isChecked(self) -> bool:
            return self._checked

        def setChecked(self, val: bool):
            new_val = bool(val)
            changed = new_val != self._checked
            self._checked = new_val
            if changed and not self._signals_blocked:
                self.toggled.emit(self._checked)

    class QSpinBox(_BaseHeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._val = 0

        def setRange(self, *a):
            pass

        def setValue(self, v: int):
            self._val = int(v)

        def value(self) -> int:
            return self._val

    class QFormLayout(QHBoxLayout):
        def addRow(self, *a):
            pass

    class QFileDialog:
        @staticmethod
        def getExistingDirectory(*a, **k):
            return ""

        @staticmethod
        def getOpenFileName(*a, **k):
            return ("", "")

        @staticmethod
        def getSaveFileName(*a, **k):
            return ("", "")

    class QKeySequence:
        class StandardKey:
            Quit = 1
            Save = 2
            Open = 3
            New = 4
            Undo = 5
            Redo = 6
            Cut = 7
            Copy = 8
            Paste = 9
            SelectAll = 10
            Find = 11

        def __init__(self, *a, **k):
            pass

    class QIcon:
        def __init__(self, *a, **k):
            pass

    class Qt:
        class Orientation:
            Horizontal = 1
            Vertical = 2

        class DockWidgetArea:
            RightDockWidgetArea = 2
            LeftDockWidgetArea = 1

        class TextElideMode:
            ElideRight = 1

        class ToolButtonStyle:
            ToolButtonTextOnly = 0
            ToolButtonTextUnderIcon = 3

        class AlignmentFlag:
            AlignCenter = 4

        class ItemDataRole:
            UserRole = 256

    class QSizePolicy:
        class Policy:
            Fixed = 0
            Preferred = 5
            Expanding = 7

    class QTimer:
        def __init__(self, *a, **k):
            self.timeout = _DummySignal()
            self._single_shot = False
            self._active = False

        def setSingleShot(self, val: bool):
            self._single_shot = bool(val)

        def start(self, *a):
            self._active = True

        def stop(self):
            self._active = False

    class QStandardPaths:
        class StandardLocation:
            DocumentsLocation = 1
            HomeLocation = 2
            AppDataLocation = 3

        @staticmethod
        def writableLocation(*a):
            return ""

    class QSettings:
        """Per-instance in-memory QSettings stub for headless mode (zero global test bleed)."""

        def __init__(self, *a, **k):
            self._store: Dict[str, Any] = {}

        def value(self, key: str, defaultValue: Any = None, *a, **k) -> Any:
            return self._store.get(key, defaultValue)

        def setValue(self, key: str, val: Any) -> None:
            self._store[key] = val

        def sync(self) -> None:
            pass

    class QUrl:
        @staticmethod
        def fromLocalFile(path: str) -> str:
            return path

    class QDesktopServices:
        @staticmethod
        def openUrl(url: Any) -> bool:
            return False

    class QApplication:
        @staticmethod
        def instance():
            return None

        @staticmethod
        def focusWidget():
            return None


from ..core.project import MultiWriterProject, get_default_user_projects_dir, _is_program_files_path
from ..core.ywriter_io import YWriterIO
from ..core.knowledge_graph import KnowledgeGraphEngine
from ..core.chronology import (
    ChronologyEngine,
    TimelineEvent,
    WordFrequencyAnalyzer,
    WritingLogTracker,
)
from ..core.review_comments import ReviewManager
from ..references.manager import ReferenceManager
from ..plottr.timeline import PlotTimelineData
from ..analysis.graphs import ManuscriptAnalytics
from ..analysis.grammar import OfflineGrammarChecker
from ..analysis.readability_linter import ReadabilityStyleLinter
from ..export.exporter import ManuscriptExporter
from ..core.security import VaultEncryption, SecurityError
from ..core.recovery import CrashRecoveryJournal
from ..core.snowflake_wizard import SnowflakeWizard
from ..scrivener.binder import BinderTreeWidget
from .theme import (
    LIGHT_THEME,
    DARK_THEME,
    SEPIA_THEME,
    THEME_MODES,
    THEME_LABELS,
    get_theme_tokens,
    get_theme_stylesheet,
    normalize_theme_mode,
)
from .project_search import ProjectSearchDialog
from .compile_dialog import CompileDialog
from .assistant_pane import AntigravityDock

try:
    from ..scrivener.scrivenings import ScriveningsEditor
except ImportError:
    ScriveningsEditor = None

if PYQT_AVAILABLE:
    from ..scrivener.corkboard import CorkboardView
    from ..scrivener.outliner import OutlinerView
    from ..scrivener.inspector import InspectorPanel
    from ..scrivener.characters import CharacterDossierTab
    from ..editors.markdown_editor import OverleafMarkdownEditor
    from ..editors.latex_editor import OverleafLaTeXEditor
    from ..editors.diff_viewer import ManuscriptDiffViewer
    from ..editors.docx_viewer import DocxEditorTab
    from ..data_studio.data_viewer_widget import DataStudioWidget
    from ..data_studio.asset_shelf import FigureTableAssetShelfDock
    from ..references.ui_tab import ReferenceLibraryTab
    from ..references.picker import CitationPickerDialog
    from ..plottr.ui_tab import PlottrTimelineTab
    from .assistant_pane import LocalContextDock
else:
    class _HeadlessStubWidget:
        """Feature-complete headless stand-in for editor/panel/dock tabs when PyQt6 is absent."""

        def __init__(self, *a, **k):
            self._visible = True
            self._text = ""
            self._doc_title = ""
            self._bound_binder_item_id: Optional[str] = None
            self._typewriter_mode: bool = False
            self._project = None
            self._folder_id: Optional[str] = None
            self._active_doc_id: Optional[str] = None
            self._signals: Dict[str, _DummySignal] = {}
            self.manager = a[0] if a else None
            self.last_theme_dark: Optional[bool] = None
            self._is_dirty = False
            self.current_filepath: Optional[str] = None
            self._zoom_level = 0
            self._view_action = QAction("Panel")

        def __getattr__(self, name: str):
            if name.endswith(("_requested", "_changed", "_selected", "_modified")) or name in (
                "text_changed",
                "request_citation_picker",
                "send_to_latex",
                "send_to_markdown",
                "insert_citation_to_editor",
                "data_modified",
                "review_requested",
                "citation_selected",
                "document_edited",
                "entity_clicked",
                "content_modified",
            ):
                if name not in self._signals:
                    self._signals[name] = _DummySignal()
                return self._signals[name]
            return lambda *a, **k: None

        def setVisible(self, vis: bool):
            self._visible = bool(vis)

        def isVisible(self) -> bool:
            return self._visible

        def isHidden(self) -> bool:
            return not self._visible

        def show(self):
            self._visible = True

        def hide(self):
            self._visible = False

        def raise_(self):
            pass

        def set_text(self, text: str):
            self._text = str(text)

        def get_text(self) -> str:
            return self._text

        def set_document_text(
            self,
            text: str,
            title: str = "Active Document",
            binder_item_id: Optional[str] = None,
        ):
            self._text = str(text)
            self._doc_title = str(title)
            self._bound_binder_item_id = binder_item_id

        def load_markdown_content(
            self,
            text: str,
            title: str = "Active Document",
            binder_item_id: Optional[str] = None,
        ):
            self.set_document_text(text, title=title, binder_item_id=binder_item_id)

        def set_project(self, project: Any, folder_id: Optional[str] = None):
            self._project = project
            self._folder_id = folder_id

        def load_folder(self, project: Any, folder_id: Optional[str] = None):
            self._project = project
            self._folder_id = folder_id

        def set_folder(self, project: Any, folder_id: Optional[str] = None):
            self._project = project
            self._folder_id = folder_id

        def populate(self, project: Any, folder_id: Optional[str] = None):
            self._project = project
            self._folder_id = folder_id

        def set_active_document(self, item_id: Optional[str]):
            self._active_doc_id = item_id

        def set_typewriter_mode(self, enabled: bool):
            self._typewriter_mode = bool(enabled)

        def is_typewriter_mode(self) -> bool:
            return self._typewriter_mode

        def save_changes(self):
            self._is_dirty = False

        def insert_text_at_cursor(self, text: str):
            self._text += str(text)

        def apply_theme(self, dark: bool, mode: Optional[str] = None):
            self.last_theme_dark = bool(dark)
            self.last_theme_mode = mode

        def toggleViewAction(self) -> QAction:
            return self._view_action

        def zoom_in(self):
            self._zoom_level += 1

        def zoom_out(self):
            self._zoom_level -= 1

        def zoom_reset(self):
            self._zoom_level = 0

        def open_find(self, show_replace: bool = False):
            self._find_open = True
            self._find_show_replace = bool(show_replace)

        def exec(self):
            return 0

    CorkboardView = _HeadlessStubWidget
    OutlinerView = _HeadlessStubWidget
    InspectorPanel = _HeadlessStubWidget
    CharacterDossierTab = _HeadlessStubWidget
    OverleafMarkdownEditor = _HeadlessStubWidget
    OverleafLaTeXEditor = _HeadlessStubWidget
    ManuscriptDiffViewer = _HeadlessStubWidget
    DocxEditorTab = _HeadlessStubWidget
    DataStudioWidget = _HeadlessStubWidget
    FigureTableAssetShelfDock = _HeadlessStubWidget
    ReferenceLibraryTab = _HeadlessStubWidget
    CitationPickerDialog = _HeadlessStubWidget
    PlottrTimelineTab = _HeadlessStubWidget
    LocalContextDock = _HeadlessStubWidget


def _coerce_bool(value: Any, default: bool = False) -> bool:
    """Safely convert QSettings / INI string or native values into a strict bool."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    s = str(value).strip().lower()
    if s in ("true", "1", "yes", "on"):
        return True
    if s in ("false", "0", "no", "off", ""):
        return False
    return default


def _coerce_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class _FallbackScriveningsWidget(QWidget):
    """Minimal headless/fallback widget if ScriveningsEditor is not yet loaded."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._project = None
        self._folder_id = None
        self.loaded_item_ids: List[str] = []
        self._scenes: Dict[str, str] = {}
        self._is_dirty = False
        self.last_theme_dark: Optional[bool] = None

    def set_project(self, project: Any, folder_id: Optional[str] = None):
        self._project = project
        self._folder_id = folder_id

    def load_folder(self, project: Any, folder_id: Optional[str] = None):
        self._project = project
        self._folder_id = folder_id
        self.loaded_item_ids = []
        self._scenes.clear()
        if project is not None:
            for iid, it in project.items.items():
                if it.type == "text":
                    self.loaded_item_ids.append(iid)
                    self._scenes[iid] = project.get_text(iid)

    def get_scene_content(self, item_id: str) -> Optional[str]:
        return self._scenes.get(item_id)

    def update_scene_content(self, item_id: str, new_text: str) -> bool:
        if item_id in self._scenes or item_id in self.loaded_item_ids:
            self._scenes[item_id] = str(new_text or "")
            return True
        return False

    def save_changes(self):
        self._is_dirty = False

    def apply_theme(self, dark: bool, mode: Optional[str] = None):
        self.last_theme_dark = bool(dark)


class SnowflakeWizardDialog(QDialog):
    """Modal structuring dialog around SnowflakeWizard that syncs blueprints into the Binder."""

    def __init__(
        self,
        project: Optional[MultiWriterProject],
        on_synced: Optional[Any] = None,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.project = project
        self._on_synced = on_synced
        self.snowflake_path = (
            os.path.join(project.root_dir, "snowflake.json") if project else ""
        )
        if self.snowflake_path and os.path.isfile(self.snowflake_path):
            try:
                self.wizard = SnowflakeWizard.load(self.snowflake_path)
            except Exception:
                self.wizard = SnowflakeWizard()
        else:
            self.wizard = SnowflakeWizard()

        self.setWindowTitle("Snowflake Structuring Wizard")
        self.resize(680, 560)
        self._init_ui()
        self._load_fields()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)

        form = QFormLayout()
        self.txt_logline = QLineEdit()
        self.txt_logline.setPlaceholderText("Step 1: One-sentence premise / logline...")
        form.addRow("Step 1 — Logline:", self.txt_logline)

        self.txt_setup = QLineEdit()
        self.txt_setup.setPlaceholderText("Setup...")
        form.addRow("Step 2 — Setup:", self.txt_setup)

        self.txt_d1 = QLineEdit()
        self.txt_d1.setPlaceholderText("Major Disaster 1...")
        form.addRow("Disaster 1:", self.txt_d1)

        self.txt_d2 = QLineEdit()
        self.txt_d2.setPlaceholderText("Major Disaster 2...")
        form.addRow("Disaster 2:", self.txt_d2)

        self.txt_d3 = QLineEdit()
        self.txt_d3.setPlaceholderText("Major Disaster 3...")
        form.addRow("Disaster 3:", self.txt_d3)

        self.txt_climax = QLineEdit()
        self.txt_climax.setPlaceholderText("Climax & Resolution...")
        form.addRow("Climax:", self.txt_climax)

        layout.addLayout(form)

        layout.addWidget(QLabel("<b>Step 4 — One-Page Synopsis:</b>"))
        self.txt_synopsis = QPlainTextEdit()
        self.txt_synopsis.setPlaceholderText("Expand your three-disaster arc into a full synopsis...")
        self.txt_synopsis.setMaximumHeight(100)
        layout.addWidget(self.txt_synopsis)

        # Quick Step 3 Character adder
        char_row = QHBoxLayout()
        self.txt_char_name = QLineEdit()
        self.txt_char_name.setPlaceholderText("Character name...")
        self.txt_char_goal = QLineEdit()
        self.txt_char_goal.setPlaceholderText("Story goal...")
        btn_add_char = QPushButton("+ Character")
        btn_add_char.clicked.connect(self._add_character)
        char_row.addWidget(self.txt_char_name, 1)
        char_row.addWidget(self.txt_char_goal, 1)
        char_row.addWidget(btn_add_char)
        layout.addLayout(char_row)

        # Quick Step 6 Scene adder
        scene_row = QHBoxLayout()
        self.txt_scene_ch = QLineEdit()
        self.txt_scene_ch.setPlaceholderText("Chapter (e.g. Chapter 1)")
        self.txt_scene_title = QLineEdit()
        self.txt_scene_title.setPlaceholderText("Scene title...")
        btn_add_scene = QPushButton("+ Scene")
        btn_add_scene.clicked.connect(self._add_scene)
        scene_row.addWidget(self.txt_scene_ch, 1)
        scene_row.addWidget(self.txt_scene_title, 1)
        scene_row.addWidget(btn_add_scene)
        layout.addLayout(scene_row)

        self.lbl_counts = QLabel("")
        layout.addWidget(self.lbl_counts)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_sync = QPushButton("Save & Sync to Binder")
        self.btn_sync.setProperty("variant", "primary")
        self.btn_sync.clicked.connect(lambda: self.sync_to_binder())
        btn_row.addWidget(self.btn_sync)

        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.close)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

    def _load_fields(self) -> None:
        self.txt_logline.setText(self.wizard.logline)
        self.txt_setup.setText(self.wizard.setup)
        self.txt_d1.setText(self.wizard.disaster_1)
        self.txt_d2.setText(self.wizard.disaster_2)
        self.txt_d3.setText(self.wizard.disaster_3)
        self.txt_climax.setText(self.wizard.climax_resolution)
        self.txt_synopsis.setPlainText(self.wizard.full_synopsis)
        self._refresh_counts()

    def _refresh_counts(self) -> None:
        self.lbl_counts.setText(
            f"Blueprint contains {len(self.wizard.characters)} character(s) and {len(self.wizard.scenes)} scene(s)."
        )

    def _add_character(self) -> None:
        name = self.txt_char_name.text().strip()
        if not name:
            return
        self.wizard.add_character(name=name, goal=self.txt_char_goal.text().strip())
        self.txt_char_name.setText("")
        self.txt_char_goal.setText("")
        self._refresh_counts()

    def _add_scene(self) -> None:
        title = self.txt_scene_title.text().strip()
        if not title:
            return
        chap = self.txt_scene_ch.text().strip() or "Chapter 1"
        self.wizard.add_scene(chapter_title=chap, scene_title=title)
        self.txt_scene_title.setText("")
        self._refresh_counts()

    def sync_to_binder(self) -> bool:
        self.wizard.logline = self.txt_logline.text().strip()
        self.wizard.setup = self.txt_setup.text().strip()
        self.wizard.disaster_1 = self.txt_d1.text().strip()
        self.wizard.disaster_2 = self.txt_d2.text().strip()
        self.wizard.disaster_3 = self.txt_d3.text().strip()
        self.wizard.climax_resolution = self.txt_climax.text().strip()
        self.wizard.full_synopsis = self.txt_synopsis.toPlainText().strip()
        if not self.project:
            return False
        if self.snowflake_path:
            self.wizard.save(self.snowflake_path)
        if callable(self._on_synced):
            self._on_synced(self.wizard)
        else:
            self.wizard.sync_to_project_binder(self.project)
        self.lbl_counts.setText(
            f"Synced {len(self.wizard.characters)} character(s) and {len(self.wizard.scenes)} scene(s) to Binder."
        )
        return True


def _create_html_view_widget(parent: Any = None) -> Tuple[Any, bool]:
    """
    Creates a QWebEngineView ONLY when `can_use_webengine()` is True (never under
    `QT_QPA_PLATFORM=offscreen` or headless mode); otherwise returns QTextBrowser.
    """
    if QT_AVAILABLE and can_use_webengine() and QtWebEngineWidgets is not None:
        view = QtWebEngineWidgets.QWebEngineView(parent)
        return view, True
    browser = QTextBrowser(parent)
    if hasattr(browser, "setOpenExternalLinks"):
        browser.setOpenExternalLinks(False)
    return browser, False


def _set_html_view_content(view: Any, is_webengine: bool, html_text: str) -> None:
    if hasattr(view, "setHtml"):
        view.setHtml(html_text)
    elif hasattr(view, "setPlainText"):
        view.setPlainText(html_text)
    view._last_html = html_text


class DualSplitEditorPane(QFrame):
    """
    Synchronized read/edit secondary manuscript pane for side-by-side chapter,
    research-note, or active-document split editing.
    """

    SYNC_ACTIVE_SENTINEL = "__SYNC_ACTIVE__"

    def __init__(
        self,
        on_text_changed: Optional[Any] = None,
        on_doc_selected: Optional[Any] = None,
        on_save_clicked: Optional[Any] = None,
        on_close_clicked: Optional[Any] = None,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.setObjectName("DualSplitEditorPane")
        self._on_text_changed_cb = on_text_changed
        self._on_doc_selected_cb = on_doc_selected
        self._on_save_cb = on_save_clicked
        self._on_close_cb = on_close_clicked
        self._is_dark_theme: bool = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.header = QFrame(self)
        hdr_layout = QHBoxLayout(self.header)
        hdr_layout.setContentsMargins(8, 5, 8, 5)
        hdr_layout.setSpacing(6)

        self.lbl_title = QLabel("Split Pane:")
        hdr_layout.addWidget(self.lbl_title)

        self.cb_doc = QComboBox()
        self.cb_doc.setToolTip("Choose active-document live sync or another Binder chapter/note")
        self.cb_doc.currentIndexChanged.connect(self._handle_doc_selected)
        hdr_layout.addWidget(self.cb_doc, 1)

        self.btn_save = QPushButton("Save Pane")
        self.btn_save.setProperty("variant", "subtle")
        self.btn_save.clicked.connect(lambda: self._on_save_cb() if callable(self._on_save_cb) else None)
        hdr_layout.addWidget(self.btn_save)

        self.btn_close = QPushButton("✕")
        self.btn_close.setProperty("variant", "subtle")
        self.btn_close.setToolTip("Close Split Editor")
        self.btn_close.clicked.connect(lambda: self._on_close_cb() if callable(self._on_close_cb) else None)
        hdr_layout.addWidget(self.btn_close)

        layout.addWidget(self.header)

        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("Side-by-side manuscript / research notes editor...")
        self.editor.textChanged.connect(self._handle_text_changed)
        layout.addWidget(self.editor, 1)

        self.apply_theme(False)

    def _handle_doc_selected(self, *_args) -> None:
        if callable(self._on_doc_selected_cb):
            self._on_doc_selected_cb(self.selected_doc_id())

    def _handle_text_changed(self, *_args) -> None:
        if callable(self._on_text_changed_cb):
            self._on_text_changed_cb()

    def populate_documents(
        self,
        project: Optional[MultiWriterProject],
        selected_id: Optional[str] = None,
    ) -> None:
        target = selected_id or self.selected_doc_id() or self.SYNC_ACTIVE_SENTINEL
        self.cb_doc.blockSignals(True)
        try:
            self.cb_doc.clear()
            self.cb_doc.addItem("Sync Active Document", self.SYNC_ACTIVE_SENTINEL)
            if project and getattr(project, "items", None):
                trash_id = project.get_trash_folder_id() if hasattr(project, "get_trash_folder_id") else None
                for iid, item in project.items.items():
                    if item.type in ("folder", "trash"):
                        continue
                    if trash_id and hasattr(project, "is_descendant") and project.is_descendant(trash_id, iid):
                        continue
                    self.cb_doc.addItem(f"{item.title}", iid)
            idx = self.cb_doc.findData(target)
            self.cb_doc.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self.cb_doc.blockSignals(False)

    def selected_doc_id(self) -> str:
        val = self.cb_doc.currentData()
        return str(val) if val else self.SYNC_ACTIVE_SENTINEL

    def set_text(self, text: str) -> None:
        self.editor.blockSignals(True)
        try:
            self.editor.setPlainText(str(text or ""))
        finally:
            self.editor.blockSignals(False)

    def get_text(self) -> str:
        return self.editor.toPlainText()

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        self._is_dark_theme = bool(dark)
        t = get_theme_tokens(self._is_dark_theme, mode=mode)
        self.setStyleSheet(
            f"QFrame#DualSplitEditorPane {{ background-color: {t['surface']}; border-left: 1px solid {t['divider']}; }}"
        )
        self.lbl_title.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px; font-weight: 600;")
        self.cb_doc.setStyleSheet(
            f"background-color: {t['input_bg']}; color: {t['text']}; border: 1px solid {t['border']}; border-radius: 5px; padding: 3px 8px;"
        )
        self.editor.setStyleSheet(
            f"background-color: {t['editor_bg']}; color: {t['text']}; border: none; padding: 16px 22px; "
            f"selection-background-color: {t['selection_bg']}; selection-color: {t['selection_text']};"
        )


class CommandPaletteDialog(QDialog):
    """Minimalist Universal Command Palette (Ctrl+K) for 1-keystroke access to every feature & document."""

    def __init__(
        self,
        commands: List[Dict[str, Any]],
        dark: bool = False,
        mode: Optional[str] = "light",
        parent: Any = None,
    ):
        super().__init__(parent)
        self._all_commands: List[Dict[str, Any]] = list(commands or [])
        self._filtered_commands: List[Dict[str, Any]] = list(self._all_commands)
        self._is_dark_theme: bool = bool(dark)
        self._theme_mode: str = normalize_theme_mode(mode=mode, dark=dark)
        self.last_executed_id: Optional[str] = None

        self.setWindowTitle("Command Palette — Multi-Writer")
        self.resize(580, 440)
        self._init_ui()
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)
        self.filter_commands("")

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 12)
        layout.setSpacing(8)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Type a command, workspace, tool, or chapter name...")
        if hasattr(self.search_input, "setClearButtonEnabled"):
            self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self.filter_commands)
        if hasattr(self.search_input, "returnPressed"):
            self.search_input.returnPressed.connect(self.execute_selected)
        layout.addWidget(self.search_input)

        self.lbl_count = QLabel("")
        layout.addWidget(self.lbl_count)

        self.results_list = QListWidget()
        if hasattr(self.results_list, "itemDoubleClicked"):
            self.results_list.itemDoubleClicked.connect(lambda _item=None: self.execute_selected())
        if hasattr(self.results_list, "itemActivated"):
            self.results_list.itemActivated.connect(lambda _item=None: self.execute_selected())
        layout.addWidget(self.results_list, 1)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 2, 0, 0)
        self.lbl_hint = QLabel("Enter to run · Esc to close · Every feature stays 1 keystroke away")
        btn_row.addWidget(self.lbl_hint, 1)

        self.btn_run = QPushButton("Run")
        self.btn_run.setProperty("variant", "primary")
        self.btn_run.clicked.connect(self.execute_selected)
        btn_row.addWidget(self.btn_run)

        self.btn_close = QPushButton("Close")
        self.btn_close.setProperty("variant", "subtle")
        self.btn_close.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_close)
        layout.addLayout(btn_row)

        if hasattr(self.search_input, "setFocus"):
            self.search_input.setFocus()

    def filter_commands(self, query: str) -> List[Dict[str, Any]]:
        tokens = [tok for tok in str(query or "").strip().lower().split() if tok]
        scored: List[Tuple[int, int, Dict[str, Any]]] = []
        for idx, cmd in enumerate(self._all_commands):
            label = str(cmd.get("label", ""))
            category = str(cmd.get("category", ""))
            shortcut = str(cmd.get("shortcut", ""))
            keywords = str(cmd.get("keywords", ""))
            haystack = f"{label} {category} {shortcut} {keywords}".lower()
            if tokens and not all(tok in haystack for tok in tokens):
                continue
            rank = 0
            if tokens:
                low_label = label.lower()
                if low_label.startswith(tokens[0]):
                    rank = 0
                elif tokens[0] in low_label:
                    rank = 1
                else:
                    rank = 2
            scored.append((rank, idx, cmd))
        scored.sort(key=lambda entry: (entry[0], entry[1]))
        self._filtered_commands = [entry[2] for entry in scored]

        self.results_list.clear()
        for cmd in self._filtered_commands:
            cat = str(cmd.get("category", "Action"))
            lbl = str(cmd.get("label", ""))
            sc = str(cmd.get("shortcut", "") or "").strip()
            display = f"[{cat}]  {lbl}" + (f"   ({sc})" if sc else "")
            item = QListWidgetItem(display)
            if hasattr(item, "setData") and hasattr(Qt, "ItemDataRole"):
                item.setData(Qt.ItemDataRole.UserRole, cmd.get("id"))
            self.results_list.addItem(item)

        if self._filtered_commands and hasattr(self.results_list, "setCurrentRow"):
            self.results_list.setCurrentRow(0)

        total = len(self._all_commands)
        shown = len(self._filtered_commands)
        self.lbl_count.setText(f"{shown} of {total} commands" if tokens else f"{total} commands & documents available")
        return list(self._filtered_commands)

    def execute_command(self, cmd_id: str) -> bool:
        for cmd in self._all_commands:
            if cmd.get("id") == cmd_id:
                cb = cmd.get("callback")
                self.last_executed_id = cmd_id
                if hasattr(self, "accept"):
                    self.accept()
                if callable(cb):
                    cb()
                return True
        return False

    def execute_selected(self) -> bool:
        if not self._filtered_commands:
            return False
        row = self.results_list.currentRow() if hasattr(self.results_list, "currentRow") else 0
        if row < 0 or row >= len(self._filtered_commands):
            row = 0
        cmd = self._filtered_commands[row]
        return self.execute_command(str(cmd.get("id", "")))

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        self.setStyleSheet(
            f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
            f"QLineEdit {{ background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 7px; padding: 8px 12px; font-size: 13px; }}"
            f"QLineEdit:focus {{ border-color: {t['accent']}; }}"
            f"QListWidget {{ background-color: {t['editor_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['divider']}; border-radius: 7px; padding: 4px; outline: none; }}"
            f"QListWidget::item {{ padding: 7px 10px; border-radius: 5px; }}"
            f"QListWidget::item:selected {{ background-color: {t['selection_bg']}; color: {t['selection_text']}; }}"
        )
        self.lbl_count.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px; font-weight: 600;")
        self.lbl_hint.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")


class KnowledgeGraphDialog(QDialog):
    """Offline Obsidian/Logseq-style Bidirectional Knowledge Graph & Visual Canvas Studio Dialog."""

    def __init__(
        self,
        project: MultiWriterProject,
        ref_manager: Any = None,
        initial_mode: str = "graph",
        dark: bool = True,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.project = project
        self.ref_manager = ref_manager
        self.engine = KnowledgeGraphEngine(project, ref_manager=ref_manager)
        self.mode: str = "canvas" if str(initial_mode).lower() == "canvas" else "graph"
        self._is_dark_theme: bool = bool(dark)
        self.last_html: str = ""

        self.setWindowTitle("Knowledge Graph & Visual Canvas")
        self.resize(960, 680)
        self._init_ui()
        self.refresh_view()
        self.apply_theme(self._is_dark_theme)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        bar = QHBoxLayout()
        self.lbl_summary = QLabel("")
        bar.addWidget(self.lbl_summary, 1)

        self.btn_mode_graph = QPushButton("Knowledge Graph")
        self.btn_mode_graph.clicked.connect(lambda: self.set_mode("graph"))
        bar.addWidget(self.btn_mode_graph)

        self.btn_mode_canvas = QPushButton("Visual Canvas")
        self.btn_mode_canvas.clicked.connect(lambda: self.set_mode("canvas"))
        bar.addWidget(self.btn_mode_canvas)

        self.btn_populate_canvas = QPushButton("Populate Canvas")
        self.btn_populate_canvas.clicked.connect(self.populate_and_save_canvas)
        bar.addWidget(self.btn_populate_canvas)

        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.close)
        bar.addWidget(self.btn_close)
        layout.addLayout(bar)

        self.viewer, self._uses_webengine = _create_html_view_widget(self)
        layout.addWidget(self.viewer, 1)

    def set_mode(self, mode: str) -> str:
        self.mode = "canvas" if str(mode).lower() == "canvas" else "graph"
        return self.refresh_view()

    def populate_and_save_canvas(self) -> str:
        self.engine.populate_canvas_from_graph()
        saved = self.engine.save_canvas()
        self.mode = "canvas"
        self.refresh_view()
        return saved

    def get_node_insights(self, item_id: str) -> Dict[str, Any]:
        return {
            "outgoing": self.engine.get_outgoing_links(item_id),
            "backlinks": self.engine.get_backlinks(item_id),
            "unlinked_mentions": self.engine.get_unlinked_mentions(item_id),
        }

    def refresh_view(self) -> str:
        self.engine.rebuild()
        if self.mode == "canvas":
            if not self.engine.canvas_nodes and self.engine.nodes:
                self.engine.populate_canvas_from_graph()
            html_doc = self.engine.render_canvas_html(dark=self._is_dark_theme)
        else:
            html_doc = self.engine.render_graph_html(dark=self._is_dark_theme)
        self.last_html = html_doc
        _set_html_view_content(self.viewer, self._uses_webengine, html_doc)
        self.lbl_summary.setText(
            f"Nodes: {len(self.engine.nodes)} • Links: {len(self.engine.edges)} • "
            f"Canvas Cards: {len(self.engine.canvas_nodes)} • Unresolved: {len(self.engine.unresolved_links)}"
        )
        return html_doc

    def apply_theme(self, dark: bool) -> None:
        self._is_dark_theme = bool(dark)
        t = get_theme_tokens(self._is_dark_theme)
        self.lbl_summary.setStyleSheet(f"color: {t['text']}; font-weight: 600;")
        self.refresh_view()


class ChronologyTimelineDialog(QDialog):
    """Aeon-Style Chronology Timeline, Character Ages & Paradox Checker Studio Dialog."""

    def __init__(
        self,
        project: MultiWriterProject,
        dark: bool = True,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.project = project
        self.engine = ChronologyEngine(project)
        self._is_dark_theme: bool = bool(dark)
        self.last_html: str = ""
        self.last_paradoxes: List[Dict[str, Any]] = []

        self.setWindowTitle("Aeon Chronology Timeline & Paradox Checker")
        self.resize(960, 680)
        self._init_ui()
        self.refresh_timeline()
        self.apply_theme(self._is_dark_theme)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Quick add-event toolbar
        add_row = QHBoxLayout()
        self.txt_title = QLineEdit()
        self.txt_title.setPlaceholderText("Event title...")
        add_row.addWidget(self.txt_title, 2)

        self.txt_date = QLineEdit()
        self.txt_date.setPlaceholderText("Date (YYYY-MM-DD or Era Year)")
        add_row.addWidget(self.txt_date, 1)

        self.txt_thread = QLineEdit()
        self.txt_thread.setPlaceholderText("Thread (Main)")
        add_row.addWidget(self.txt_thread, 1)

        self.txt_participants = QLineEdit()
        self.txt_participants.setPlaceholderText("Participants (comma-separated)")
        add_row.addWidget(self.txt_participants, 1)

        self.txt_location = QLineEdit()
        self.txt_location.setPlaceholderText("Location")
        add_row.addWidget(self.txt_location, 1)

        self.btn_add_event = QPushButton("+ Add Event")
        self.btn_add_event.setProperty("variant", "primary")
        self.btn_add_event.clicked.connect(self._on_add_event_clicked)
        add_row.addWidget(self.btn_add_event)
        layout.addLayout(add_row)

        self.lbl_paradox_summary = QLabel("")
        layout.addWidget(self.lbl_paradox_summary)

        self.viewer, self._uses_webengine = _create_html_view_widget(self)
        layout.addWidget(self.viewer, 1)

        footer = QHBoxLayout()
        self.btn_check_paradoxes = QPushButton("Re-Check Paradoxes")
        self.btn_check_paradoxes.clicked.connect(self.refresh_timeline)
        footer.addWidget(self.btn_check_paradoxes)
        footer.addStretch(1)
        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.close)
        footer.addWidget(self.btn_close)
        layout.addLayout(footer)

    def _on_add_event_clicked(self) -> None:
        title = self.txt_title.text().strip()
        if not title:
            return
        participants = [p.strip() for p in self.txt_participants.text().split(",") if p.strip()]
        loc = self.txt_location.text().strip()
        self.add_timeline_event(
            title=title,
            start_date=self.txt_date.text().strip() or "2026-01-01",
            thread=self.txt_thread.text().strip() or "Main",
            participants=participants,
            locations=[loc] if loc else [],
        )
        self.txt_title.setText("")

    def add_timeline_event(
        self,
        title: str,
        start_date: Any,
        *,
        thread: str = "Main",
        participants: Optional[List[str]] = None,
        locations: Optional[List[str]] = None,
        time_of_day: str = "",
        duration_minutes: int = 0,
        depends_on: Optional[List[str]] = None,
    ) -> TimelineEvent:
        ev = TimelineEvent(
            title=title,
            start_date=start_date,
            thread=thread,
            participants=participants or [],
            locations=locations or [],
            time_of_day=time_of_day,
            duration_minutes=duration_minutes,
            depends_on=depends_on or [],
        )
        self.engine.add_event(ev, auto_save=True)
        self.refresh_timeline()
        return ev

    def check_paradoxes(self) -> List[Dict[str, Any]]:
        self.last_paradoxes = self.engine.detect_paradoxes()
        return list(self.last_paradoxes)

    def refresh_timeline(self) -> str:
        self.last_paradoxes = self.engine.detect_paradoxes()
        html_doc = self.engine.render_timeline_html(
            dark=self._is_dark_theme,
            title=f"{self.project.title} — Chronology Timeline",
        )
        self.last_html = html_doc
        _set_html_view_content(self.viewer, self._uses_webengine, html_doc)
        self.lbl_paradox_summary.setText(
            f"Events: {len(self.engine.events)} • Threads: {len(self.engine.build_thread_lanes())} • "
            f"Paradoxes Detected: {len(self.last_paradoxes)}"
        )
        return html_doc

    def apply_theme(self, dark: bool) -> None:
        self._is_dark_theme = bool(dark)
        t = get_theme_tokens(self._is_dark_theme)
        self.lbl_paradox_summary.setStyleSheet(
            f"color: {t['danger'] if self.last_paradoxes else t['success']}; font-weight: 600;"
        )
        self.refresh_timeline()


class WordFrequencyDialog(QDialog):
    """Manuskript-Style Word & N-Gram Frequency / Repetition Heatmap Studio Dialog."""

    def __init__(
        self,
        project: MultiWriterProject,
        dark: bool = True,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.project = project
        self._is_dark_theme: bool = bool(dark)
        self.last_analysis: Dict[str, Any] = {}
        self.last_html: str = ""

        self.setWindowTitle("Manuskript Word-Frequency & Repetition Heatmap")
        self.resize(860, 620)
        self._init_ui()
        self.refresh_analysis()
        self.apply_theme(self._is_dark_theme)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        ctrl = QHBoxLayout()
        self.lbl_stats = QLabel("")
        ctrl.addWidget(self.lbl_stats, 1)

        self.chk_stopwords = QCheckBox("Include Stopwords")
        self.chk_stopwords.setChecked(False)
        self.chk_stopwords.toggled.connect(lambda _c=False: self.refresh_analysis())
        ctrl.addWidget(self.chk_stopwords)

        self.btn_refresh = QPushButton("Refresh")
        self.btn_refresh.clicked.connect(self.refresh_analysis)
        ctrl.addWidget(self.btn_refresh)

        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.close)
        ctrl.addWidget(self.btn_close)
        layout.addLayout(ctrl)

        self.viewer, self._uses_webengine = _create_html_view_widget(self)
        layout.addWidget(self.viewer, 1)

    def refresh_analysis(self, top_n: int = 30) -> Dict[str, Any]:
        self.last_analysis = WordFrequencyAnalyzer.analyze_project_frequencies(
            self.project,
            top_n=top_n,
            include_stopwords=bool(self.chk_stopwords.isChecked()),
        )
        self.last_html = WordFrequencyAnalyzer.render_heatmap_html(
            self.last_analysis,
            dark=self._is_dark_theme,
        )
        _set_html_view_content(self.viewer, self._uses_webengine, self.last_html)
        self.lbl_stats.setText(
            f"Total Words: {self.last_analysis.get('total_words', 0):,} • "
            f"Unique: {self.last_analysis.get('unique_words', 0):,} • "
            f"Overused Words: {len(self.last_analysis.get('overused_words', []))} • "
            f"Repeated Bigrams: {len(self.last_analysis.get('overused_bigrams', []))}"
        )
        return self.last_analysis

    def apply_theme(self, dark: bool) -> None:
        self._is_dark_theme = bool(dark)
        t = get_theme_tokens(self._is_dark_theme)
        self.lbl_stats.setStyleSheet(f"color: {t['text']}; font-weight: 600;")
        self.chk_stopwords.setStyleSheet(f"color: {t['text']};")
        self.refresh_analysis()


class ReviewCommentsDialog(QDialog):
    """Margin Comments & Track Changes Review Studio Dialog backed by ReviewManager."""

    def __init__(
        self,
        project: MultiWriterProject,
        doc_id: Optional[str] = None,
        dark: bool = True,
        default_author: Optional[str] = None,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.project = project
        self.doc_id = doc_id
        self.default_author = (default_author or "").strip() or None
        self.manager = ReviewManager(project.root_dir)
        self._is_dark_theme: bool = bool(dark)

        self.setWindowTitle("Margin Comments & Track Changes")
        self.resize(740, 580)
        self._init_ui()
        self.refresh_lists()
        self.apply_theme(self._is_dark_theme)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.lbl_header = QLabel("<b>Margin Comments & Tracked Revisions</b>")
        layout.addWidget(self.lbl_header)

        add_cmt_row = QHBoxLayout()
        self.txt_comment_quote = QLineEdit()
        self.txt_comment_quote.setPlaceholderText("Anchored quote (optional)")
        add_cmt_row.addWidget(self.txt_comment_quote, 1)

        self.txt_comment_body = QLineEdit()
        self.txt_comment_body.setPlaceholderText("Add margin comment...")
        add_cmt_row.addWidget(self.txt_comment_body, 2)

        self.btn_add_comment = QPushButton("+ Comment")
        self.btn_add_comment.setProperty("variant", "primary")
        self.btn_add_comment.clicked.connect(self._on_add_comment_clicked)
        add_cmt_row.addWidget(self.btn_add_comment)
        layout.addLayout(add_cmt_row)

        self.list_comments = QListWidget()
        layout.addWidget(self.list_comments, 1)

        cmt_actions = QHBoxLayout()
        self.btn_resolve_comment = QPushButton("Resolve Selected")
        self.btn_resolve_comment.clicked.connect(self._on_resolve_selected_comment)
        cmt_actions.addWidget(self.btn_resolve_comment)
        cmt_actions.addStretch(1)
        layout.addLayout(cmt_actions)

        self.lbl_changes = QLabel("<b>Tracked Changes (Insertions / Deletions):</b>")
        layout.addWidget(self.lbl_changes)

        self.list_changes = QListWidget()
        layout.addWidget(self.list_changes, 1)

        chg_actions = QHBoxLayout()
        self.btn_accept_change = QPushButton("Accept Change")
        self.btn_accept_change.clicked.connect(self._on_accept_selected_change)
        chg_actions.addWidget(self.btn_accept_change)

        self.btn_reject_change = QPushButton("Reject Change")
        self.btn_reject_change.clicked.connect(self._on_reject_selected_change)
        chg_actions.addWidget(self.btn_reject_change)

        chg_actions.addStretch(1)
        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.close)
        chg_actions.addWidget(self.btn_close)
        layout.addLayout(chg_actions)

    def _on_add_comment_clicked(self) -> None:
        body = self.txt_comment_body.text().strip()
        if not body:
            return
        self.add_comment(body, quote=self.txt_comment_quote.text().strip())
        self.txt_comment_body.setText("")
        self.txt_comment_quote.setText("")

    def _on_resolve_selected_comment(self) -> None:
        item = self.list_comments.currentItem()
        if item is not None:
            cid = item.data(Qt.ItemDataRole.UserRole)
            if cid:
                self.resolve_comment(str(cid), resolved=True)

    def _on_accept_selected_change(self) -> None:
        item = self.list_changes.currentItem()
        if item is not None:
            chid = item.data(Qt.ItemDataRole.UserRole)
            if chid:
                self.accept_change(str(chid))

    def _on_reject_selected_change(self) -> None:
        item = self.list_changes.currentItem()
        if item is not None:
            chid = item.data(Qt.ItemDataRole.UserRole)
            if chid:
                self.reject_change(str(chid))

    def add_comment(
        self,
        text: str,
        *,
        quote: str = "",
        line_no: int = 1,
        author: Optional[str] = None,
        doc_id: Optional[str] = None,
    ):
        target_doc = doc_id or self.doc_id or "active"
        eff_author = (
            (author or "").strip()
            or self.default_author
            or getattr(self.project, "author", None)
            or "Author"
        )
        cmt = self.manager.add_comment(target_doc, author=eff_author, text=text, quote=quote, line_no=line_no)
        self.refresh_lists()
        return cmt

    def resolve_comment(self, comment_id: str, resolved: bool = True):
        res = self.manager.resolve_comment(comment_id, resolved=resolved)
        self.refresh_lists()
        return res

    def record_track_change(
        self,
        change_type: str,
        text: str,
        *,
        line_no: int = 1,
        author: Optional[str] = None,
        doc_id: Optional[str] = None,
    ):
        target_doc = doc_id or self.doc_id or "active"
        eff_author = (
            (author or "").strip()
            or self.default_author
            or getattr(self.project, "author", None)
            or "Author"
        )
        chg = self.manager.record_change(target_doc, change_type, text, author=eff_author, line_no=line_no)
        self.refresh_lists()
        return chg

    def accept_change(self, change_id: str):
        res = self.manager.accept_change(change_id)
        self.refresh_lists()
        return res

    def reject_change(self, change_id: str):
        res = self.manager.reject_change(change_id)
        self.refresh_lists()
        return res

    def refresh_lists(self) -> None:
        self.list_comments.clear()
        for c in self.manager.list_comments(doc_id=self.doc_id):
            badge = "[RESOLVED] " if c.resolved else ""
            li = QListWidgetItem(f"{badge}L{c.line_no} ({c.author}): {c.text}")
            li.setData(Qt.ItemDataRole.UserRole, c.id)
            self.list_comments.addItem(li)

        self.list_changes.clear()
        for ch in self.manager.list_changes(doc_id=self.doc_id):
            tag = "INS" if ch.change_type == "ins" else "DEL"
            li = QListWidgetItem(f"[{tag} · {ch.status.upper()}] L{ch.line_no} ({ch.author}): {ch.text}")
            li.setData(Qt.ItemDataRole.UserRole, ch.id)
            self.list_changes.addItem(li)

    def apply_theme(self, dark: bool) -> None:
        self._is_dark_theme = bool(dark)
        t = get_theme_tokens(self._is_dark_theme)
        list_css = f"background-color: {t['input_bg']}; color: {t['text']}; border: 1px solid {t['border']};"
        self.list_comments.setStyleSheet(list_css)
        self.list_changes.setStyleSheet(list_css)
        self.lbl_header.setStyleSheet(f"color: {t['text']};")
        self.lbl_changes.setStyleSheet(f"color: {t['text']};")


class ReadabilityLinterDialog(QDialog):
    """Hemingway / Vale Readability & Style-Rule Linter Studio Dialog."""

    def __init__(
        self,
        project: Optional[MultiWriterProject],
        text: str = "",
        dark: bool = True,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.project = project
        self.source_text = text or ""
        self.linter = ReadabilityStyleLinter(
            project_root=getattr(project, "root_dir", None) if project else None
        )
        self.last_report: Dict[str, Any] = {}
        self._is_dark_theme: bool = bool(dark)

        self.setWindowTitle("Hemingway / Vale Readability & Style Linter")
        self.resize(720, 560)
        self._init_ui()
        self.run_lint()
        self.apply_theme(self._is_dark_theme)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        top = QHBoxLayout()
        top.addWidget(QLabel("Spelling Lock:"))
        self.cb_spelling = QComboBox()
        self.cb_spelling.addItem("British English (en-GB)", "en-GB")
        self.cb_spelling.addItem("American English (en-US)", "en-US")
        self.cb_spelling.addItem("Off", "off")
        self.cb_spelling.currentIndexChanged.connect(lambda _i=0: self.run_lint())
        top.addWidget(self.cb_spelling)

        self.btn_run = QPushButton("Re-Scan")
        self.btn_run.setProperty("variant", "primary")
        self.btn_run.clicked.connect(lambda: self.run_lint())
        top.addWidget(self.btn_run)
        top.addStretch(1)
        layout.addLayout(top)

        self.lbl_metrics = QLabel("")
        layout.addWidget(self.lbl_metrics)

        self.txt_report = QPlainTextEdit()
        self.txt_report.setReadOnly(True)
        layout.addWidget(self.txt_report, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.close)
        btn_row.addWidget(self.btn_close)
        layout.addLayout(btn_row)

    def run_lint(
        self,
        text: Optional[str] = None,
        spelling_standard: Optional[str] = None,
    ) -> Dict[str, Any]:
        target_text = self.source_text if text is None else str(text)
        std = spelling_standard if spelling_standard is not None else str(self.cb_spelling.currentData() or "en-GB")
        report = self.linter.analyze_text(target_text, spelling_standard=std)
        self.last_report = report

        self.lbl_metrics.setText(
            f"Flesch Ease: {report['flesch_reading_ease']:.1f} • "
            f"FK Grade: {report['flesch_kincaid_grade']:.1f} • "
            f"Gunning Fog: {report['gunning_fog']:.1f} • "
            f"Words: {report['words']:,} • Highlights: {report['total_highlights']}"
        )
        lines = [f"Spelling Lock: {report.get('spelling_standard') or 'Off'}"]
        counts = report.get("category_counts") or {}
        if counts:
            lines.append("Category Breakdown: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
        lines.append("")
        highlights = report.get("highlights") or []
        if not highlights:
            lines.append("PASS — No readability or style warnings detected.")
        else:
            for idx, h in enumerate(highlights[:60], 1):
                lines.append(
                    f"{idx}. [L{h['line_no']} · {h['category']}] {h['suggestion']} (\"{h['excerpt']}\")"
                )
        self.txt_report.setPlainText("\n".join(lines))
        return report

    def apply_theme(self, dark: bool) -> None:
        self._is_dark_theme = bool(dark)
        t = get_theme_tokens(self._is_dark_theme)
        self.lbl_metrics.setStyleSheet(f"color: {t['text']}; font-weight: 600;")
        self.txt_report.setStyleSheet(
            f"background-color: {t['input_bg']}; color: {t['text']}; border: 1px solid {t['border']};"
        )


class DeadlineSchedulerDialog(QDialog):
    """Writing Log & Deadline Word-Goal Scheduler Studio Dialog backed by WritingLogTracker."""

    def __init__(
        self,
        project: MultiWriterProject,
        tracker: Optional[WritingLogTracker] = None,
        deadline_iso: str = "",
        writing_days_per_week: int = 5,
        on_updated: Optional[Any] = None,
        dark: bool = True,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.project = project
        self.tracker = tracker or WritingLogTracker(project.root_dir)
        self._on_updated = on_updated
        self._is_dark_theme: bool = bool(dark)
        self.last_plan: Dict[str, Any] = {}

        default_deadline = deadline_iso or (date.today() + timedelta(days=30)).isoformat()
        self.setWindowTitle("Deadline Word-Goal Scheduler")
        self.resize(560, 420)
        self._init_ui(default_deadline, writing_days_per_week)
        self.compute_plan()
        self.apply_theme(self._is_dark_theme)

    def _init_ui(self, default_deadline: str, writing_days_per_week: int) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        form = QFormLayout()
        self.spin_target = QSpinBox()
        self.spin_target.setRange(100, 1000000)
        self.spin_target.setValue(max(1000, int(getattr(self.project, "target_word_count", 50000) or 50000)))
        form.addRow("Target Word Count:", self.spin_target)

        self.txt_deadline = QLineEdit()
        self.txt_deadline.setText(default_deadline)
        self.txt_deadline.setPlaceholderText("YYYY-MM-DD")
        form.addRow("Deadline (YYYY-MM-DD):", self.txt_deadline)

        self.spin_days_per_week = QSpinBox()
        self.spin_days_per_week.setRange(1, 7)
        self.spin_days_per_week.setValue(max(1, min(7, int(writing_days_per_week))))
        form.addRow("Writing Days / Week:", self.spin_days_per_week)
        layout.addLayout(form)

        self.txt_plan = QPlainTextEdit()
        self.txt_plan.setReadOnly(True)
        layout.addWidget(self.txt_plan, 1)

        btn_row = QHBoxLayout()
        self.btn_log_today = QPushButton("Log Today's Words")
        self.btn_log_today.clicked.connect(lambda: self.log_today_words())
        btn_row.addWidget(self.btn_log_today)

        self.btn_calc = QPushButton("Recalculate Plan")
        self.btn_calc.setProperty("variant", "primary")
        self.btn_calc.clicked.connect(lambda: self.compute_plan())
        btn_row.addWidget(self.btn_calc)

        btn_row.addStretch(1)
        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.close)
        btn_row.addWidget(self.btn_close)
        layout.addLayout(btn_row)

    def log_today_words(
        self,
        total_words: Optional[int] = None,
        date_str: Optional[str] = None,
    ) -> Dict[str, Any]:
        words = int(total_words) if total_words is not None else self.project.get_manuscript_total_words()
        entry = self.tracker.record_daily_words(words, date_str=date_str)
        self.compute_plan()
        return entry

    def compute_plan(self, today_iso: Optional[str] = None) -> Dict[str, Any]:
        current_words = self.project.get_manuscript_total_words()
        target_words = int(self.spin_target.value())
        deadline = self.txt_deadline.text().strip() or (date.today() + timedelta(days=30)).isoformat()
        wdpw = int(self.spin_days_per_week.value())
        try:
            plan = self.tracker.calculate_deadline_plan(
                current_words=current_words,
                target_words=target_words,
                deadline_iso=deadline,
                writing_days_per_week=wdpw,
                today_iso=today_iso,
            )
            self.last_plan = plan
            self.project.target_word_count = target_words
            lines = [
                f"Current Manuscript: {current_words:,} / {target_words:,} words",
                f"Remaining Words: {plan['remaining_words']:,}",
                f"Writing Days Left: {plan['writing_days_left']} ({plan['calendar_days_left']} calendar days)",
                f"Required Daily Quota: {plan['words_per_writing_day']:,} words / writing day",
                f"Average Daily Pace: {plan['average_daily_pace']:,.1f} words/day • Streak: {plan['streak_days']} day(s)",
                f"Status: {plan['status_text']}",
            ]
            self.txt_plan.setPlainText("\n".join(lines))
            if callable(self._on_updated):
                self._on_updated(deadline, wdpw, plan)
            return plan
        except Exception as exc:
            self.txt_plan.setPlainText(f"Invalid deadline date ({deadline}): {exc}")
            return {}

    def apply_theme(self, dark: bool) -> None:
        self._is_dark_theme = bool(dark)
        t = get_theme_tokens(self._is_dark_theme)
        self.txt_plan.setStyleSheet(
            f"background-color: {t['input_bg']}; color: {t['text']}; border: 1px solid {t['border']};"
        )


class MultiWriterApp(QMainWindow):
    WORKSPACES: List[Tuple[str, str, str, str]] = [
        ("write", "Write", "✎", "Write & Edit — Markdown, LaTeX, Word, Scrivenings (Ctrl+1)"),
        ("plan", "Plan", "⊞", "Plan & Organize — Corkboard, Outliner, Timeline, Characters (Ctrl+2)"),
        ("cite", "Cite", "❝", "References & Citations — Zotero / Mendeley / BibTeX (Ctrl+3)"),
        ("data", "Data", "▤", "Data Studio & Visual Analytics (Ctrl+4)"),
        ("review", "Diff", "⇄", "Compare Versions & Snapshots (Ctrl+5)"),
    ]

    MAX_RECENT_PROJECTS: int = 8

    def __init__(self, project_path: Optional[str] = None):
        super().__init__()
        self.setWindowTitle("Multi-Writer — Offline Academic & Creative Studio")
        self.resize(1400, 900)
        self.is_dark_theme: bool = False
        self.theme_mode: str = "light"
        self.minimalist_mode: bool = True
        self.strict_airgap_enabled: bool = True
        self._theme_actions: Dict[str, Any] = {}
        self.is_focus_mode: bool = False
        self.is_typewriter_mode: bool = False
        self.is_split_editor_enabled: bool = False
        self.split_doc_id: Optional[str] = None
        self._split_syncing: bool = False
        self.binder_visible: bool = True
        self.inspector_visible: bool = False
        self.current_workspace: str = "write"
        self.editor_zoom_delta: int = 0
        self.session_start_words: int = 0
        self.session_goal_words: int = 1000
        self.auto_version_interval_ms: int = 300000
        self.auto_version_enabled: bool = True
        self._active_author: str = ""
        self.writing_log_tracker: Optional[WritingLogTracker] = None
        self.deadline_iso: str = ""
        self.writing_days_per_week: int = 5
        self._open_v130_dialogs: List[Any] = []
        self.recent_projects: List[str] = []
        self.last_save_message: str = ""
        self._switching_workspace: bool = False
        self._pre_focus_binder_visible: bool = True
        self._pre_focus_inspector_visible: bool = False
        self._planning_folder_id: Optional[str] = None
        self._scrivenings_folder_id: Optional[str] = None
        self._docx_dirty_doc_id: Optional[str] = None
        self._docx_latest_text: Dict[str, str] = {}
        self._syncing_document_views: bool = False
        self._doc_sync_hashes: Dict[str, str] = {}
        self._doc_latex_envelopes: Dict[str, Dict[str, Any]] = {}
        self._settings = self._create_settings()

        # Core project & data managers
        self.project: Optional[MultiWriterProject] = None
        self.ref_manager = ReferenceManager()
        self.active_doc_id: Optional[str] = None
        self._doc_editor_modes: Dict[str, str] = {}
        self._pending_save_doc_id: Optional[str] = None
        self._pending_save_text: Optional[str] = None
        self.grammar_checker = OfflineGrammarChecker()

        # Build UI & Menus
        self._init_ui()
        self._create_menus()
        self._restore_preferences()

        # Load or initialize project safely
        project_loaded = False
        if project_path:
            try:
                resolved_project_path = os.path.abspath(os.path.expanduser(project_path))
                if os.path.isdir(resolved_project_path) and os.path.exists(
                    os.path.join(resolved_project_path, "project.json")
                ):
                    project_loaded = bool(self.open_project(resolved_project_path))
                elif os.path.isdir(resolved_project_path):
                    project_loaded = bool(
                        self.create_new_project(
                            resolved_project_path,
                            title=os.path.basename(resolved_project_path) or "My Manuscript",
                            template="novel",
                        )
                    )
            except (PermissionError, OSError):
                project_loaded = False

        if not project_loaded:
            # Default working project in user Documents or home (never C:\Program Files)
            projects_root = get_default_user_projects_dir()
            default_dir = os.path.join(projects_root, "My_Manuscript")
            if os.path.exists(os.path.join(default_dir, "project.json")):
                try:
                    project_loaded = bool(self.open_project(default_dir))
                except Exception:
                    project_loaded = False

            if not project_loaded:
                project_loaded = bool(
                    self.create_new_project(default_dir, title="My New Manuscript", template="novel")
                )

        self.project_loaded = project_loaded
        if self.theme_mode == "sepia":
            self.set_theme_mode("sepia", persist=False)
        else:
            self.apply_theme(dark=self.is_dark_theme)
        self.set_minimalist_mode(self.minimalist_mode, persist=False)

    # ------------------------------------------------------------------
    # Preferences & Recent Projects Persistence (Rootless QSettings)
    # ------------------------------------------------------------------

    @staticmethod
    def _create_settings() -> Any:
        try:
            return QSettings("MultiWriterStudio", "Multi-Writer")
        except Exception:
            return None

    @classmethod
    def sanitize_recent_projects(cls, paths: Any, max_items: int = MAX_RECENT_PROJECTS) -> List[str]:
        """
        Filter recent project paths: strictly drop empty values, Windows Program Files paths,
        non-existent directories, and case-insensitive duplicates; cap at max_items.
        """
        if paths is None:
            return []
        if isinstance(paths, str):
            raw_list: Iterable[Any] = [paths]
        elif isinstance(paths, (list, tuple)):
            raw_list = paths
        else:
            return []

        cleaned: List[str] = []
        seen = set()
        for entry in raw_list:
            if not entry or not isinstance(entry, str):
                continue
            raw_str = entry.strip()
            if not raw_str or _is_program_files_path(raw_str):
                continue
            resolved = os.path.abspath(os.path.expanduser(raw_str))
            if _is_program_files_path(resolved):
                continue
            if not os.path.isdir(resolved):
                continue
            norm_key = os.path.normcase(resolved)
            if norm_key in seen:
                continue
            seen.add(norm_key)
            cleaned.append(resolved)
            if len(cleaned) >= max_items:
                break
        return cleaned

    def add_recent_project(self, path: str) -> None:
        """Prepend a valid user project directory to recent projects and persist cleanly."""
        if not path or _is_program_files_path(path):
            return
        resolved = os.path.abspath(os.path.expanduser(path))
        if _is_program_files_path(resolved) or not os.path.isdir(resolved):
            return
        self.recent_projects = self.sanitize_recent_projects(
            [resolved] + list(self.recent_projects),
            max_items=self.MAX_RECENT_PROJECTS,
        )
        self._rebuild_recent_projects_menu()
        self._save_preferences()

    def _restore_preferences(self) -> None:
        settings = getattr(self, "_settings", None)
        if settings is None:
            return
        try:
            legacy_dark = _coerce_bool(settings.value("ui/is_dark_theme", False), default=False)
            saved_mode = settings.value("ui/theme_mode", None)
            if saved_mode is not None and str(saved_mode).strip().lower() in THEME_MODES:
                self.theme_mode = normalize_theme_mode(mode=str(saved_mode))
            else:
                self.theme_mode = "dark" if legacy_dark else "light"
            self.is_dark_theme = (self.theme_mode == "dark")
            saved_binder = _coerce_bool(settings.value("ui/binder_visible", True), default=True)
            saved_inspector = _coerce_bool(settings.value("ui/inspector_visible", False), default=False)
            saved_minimalist = _coerce_bool(settings.value("ui/minimalist_mode", True), default=True)
            saved_airgap = _coerce_bool(settings.value("security/strict_airgap", True), default=True)
            saved_typewriter = _coerce_bool(settings.value("ui/typewriter_mode", False), default=False)
            saved_split = _coerce_bool(settings.value("ui/split_editor_enabled", False), default=False)
            self.auto_version_enabled = _coerce_bool(settings.value("writing/auto_version_enabled", True), default=True)
            self._active_author = str(settings.value("active_author", "") or "").strip()
            self.deadline_iso = str(settings.value("writing/deadline_iso", "") or "")
            self.writing_days_per_week = max(1, min(7, _coerce_int(settings.value("writing/days_per_week", 5), 5)))
            self.session_goal_words = max(
                50, _coerce_int(settings.value("writing/session_goal_words", 1000), 1000)
            )
            self.editor_zoom_delta = max(-4, min(14, _coerce_int(settings.value("ui/editor_zoom_delta", 0), 0)))
            raw_recent = settings.value("projects/recent", [])
            self.recent_projects = self.sanitize_recent_projects(raw_recent, max_items=self.MAX_RECENT_PROJECTS)

            geom = settings.value("ui/geometry", None)
            if geom and hasattr(self, "restoreGeometry"):
                try:
                    self.restoreGeometry(geom)
                except Exception:
                    pass
            if _coerce_bool(settings.value("ui/maximized", False), default=False) and hasattr(self, "showMaximized"):
                try:
                    self.showMaximized()
                except Exception:
                    pass

            if hasattr(self, "binder_panel"):
                self.set_binder_visible(saved_binder)
            else:
                self.binder_visible = saved_binder

            self.set_inspector_visible(saved_inspector)
            self.set_minimalist_mode(saved_minimalist, persist=False)
            self.set_strict_airgap_enabled(saved_airgap, persist=False)
            self.set_typewriter_mode(saved_typewriter, persist=False)
            if hasattr(self, "split_editor_pane"):
                self.toggle_split_editor(saved_split, persist=False)
            if hasattr(self, "auto_version_timer"):
                self.set_auto_version_enabled(self.auto_version_enabled, persist=False)

            if self.editor_zoom_delta != 0:
                self._apply_zoom_delta(self.editor_zoom_delta)

            self._rebuild_recent_projects_menu()
            self.update_session_goal_chip()
        except Exception:
            pass

    def _save_preferences(self) -> None:
        settings = getattr(self, "_settings", None)
        if settings is None:
            return
        try:
            settings.setValue("ui/theme_mode", str(self.theme_mode))
            settings.setValue("ui/is_dark_theme", bool(self.is_dark_theme))
            settings.setValue("ui/minimalist_mode", bool(self.minimalist_mode))
            settings.setValue("security/strict_airgap", bool(self.strict_airgap_enabled))
            settings.setValue("ui/binder_visible", bool(self.binder_visible))
            settings.setValue("ui/inspector_visible", bool(self.inspector_visible))
            settings.setValue("ui/typewriter_mode", bool(self.is_typewriter_mode))
            settings.setValue("ui/split_editor_enabled", bool(self.is_split_editor_enabled))
            settings.setValue("ui/editor_zoom_delta", int(self.editor_zoom_delta))
            settings.setValue("writing/session_goal_words", int(self.session_goal_words))
            settings.setValue("writing/auto_version_enabled", bool(self.auto_version_enabled))
            settings.setValue("active_author", str(self._active_author or ""))
            settings.setValue("writing/deadline_iso", str(self.deadline_iso or ""))
            settings.setValue("writing/days_per_week", int(self.writing_days_per_week))
            sanitized_recent = self.sanitize_recent_projects(
                self.recent_projects, max_items=self.MAX_RECENT_PROJECTS
            )
            self.recent_projects = sanitized_recent
            settings.setValue("projects/recent", sanitized_recent)
            if PYQT_AVAILABLE and hasattr(self, "saveGeometry"):
                settings.setValue("ui/geometry", self.saveGeometry())
                settings.setValue("ui/maximized", bool(self.isMaximized()))
            if hasattr(settings, "sync"):
                settings.sync()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Shell Layout Construction
    # ------------------------------------------------------------------

    def _init_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # 1. Left Activity Rail (56px vertical icon+caption strip)
        self.activity_rail = self._build_activity_rail()
        root_layout.addWidget(self.activity_rail)

        # 2. Primary Horizontal Splitter: [Collapsible Binder Sidebar] | [Breadcrumb + Grouped Tabs]
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        root_layout.addWidget(self.main_splitter, 1)

        # 2a. Collapsible Binder Sidebar (~230px default)
        self.binder_panel = self._build_binder_panel()
        self.main_splitter.addWidget(self.binder_panel)

        # 2b. Central Workspace Container (Document Breadcrumb + Grouped Sub-Tabs)
        self.workspace_container = QWidget()
        workspace_layout = QVBoxLayout(self.workspace_container)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(0)

        self.breadcrumb_bar = self._build_breadcrumb_bar()
        workspace_layout.addWidget(self.breadcrumb_bar)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        tab_bar = self.tabs.tabBar() if hasattr(self.tabs, "tabBar") else None
        if tab_bar is not None:
            if hasattr(tab_bar, "setExpanding"):
                tab_bar.setExpanding(False)
            if hasattr(tab_bar, "setElideMode") and hasattr(Qt, "TextElideMode"):
                tab_bar.setElideMode(Qt.TextElideMode.ElideRight)

        # Write Workspace Tabs
        self.editor_tab = OverleafMarkdownEditor()
        self.editor_tab.text_changed.connect(self._on_editor_text_changed)
        self.editor_tab.request_citation_picker.connect(self.show_citation_picker)
        self.editor_tab.send_to_latex.connect(self._transfer_to_latex)
        self.tabs.addTab(self.editor_tab, "Markdown")

        self.latex_editor_tab = OverleafLaTeXEditor()
        self.latex_editor_tab.text_changed.connect(self._on_latex_text_changed)
        self.latex_editor_tab.request_citation_picker.connect(self.show_citation_picker)
        self.latex_editor_tab.send_to_markdown.connect(self._transfer_to_markdown)
        self.tabs.addTab(self.latex_editor_tab, "LaTeX")

        self.docx_tab = DocxEditorTab()
        self.docx_tab.import_to_binder_requested.connect(self._import_docx_to_binder)
        if hasattr(self.docx_tab, "document_edited"):
            self.docx_tab.document_edited.connect(self._on_docx_document_edited)
        self.tabs.addTab(self.docx_tab, "Word (DOCX)")

        if ScriveningsEditor is not None:
            self.scrivenings_tab = ScriveningsEditor()
        else:
            self.scrivenings_tab = _FallbackScriveningsWidget()
        if hasattr(self.scrivenings_tab, "content_modified"):
            self.scrivenings_tab.content_modified.connect(self._on_scrivenings_modified)
        self.tabs.addTab(self.scrivenings_tab, "Scrivenings")

        # Plan Workspace Tabs
        self.corkboard = CorkboardView()
        self.corkboard.open_document_requested.connect(self._open_document_by_id)
        self.corkboard.synopsis_changed.connect(self._on_corkboard_synopsis_changed)
        self.tabs.addTab(self.corkboard, "Corkboard")

        self.outliner = OutlinerView()
        self.outliner.open_document_requested.connect(self._open_document_by_id)
        self.outliner.item_changed.connect(self._on_outliner_item_changed)
        self.tabs.addTab(self.outliner, "Outliner")

        self.plottr_tab = PlottrTimelineTab()
        if hasattr(self.plottr_tab, "open_binder_item_requested"):
            self.plottr_tab.open_binder_item_requested.connect(self._open_document_by_id)
        if hasattr(self.plottr_tab, "create_linked_scene_requested"):
            self.plottr_tab.create_linked_scene_requested.connect(self._on_plottr_create_linked_scene)
        self.tabs.addTab(self.plottr_tab, "Timeline")

        self.chars_tab = CharacterDossierTab()
        self.tabs.addTab(self.chars_tab, "Characters")

        # Cite Workspace Tab
        self.ref_tab = ReferenceLibraryTab(self.ref_manager)
        self.ref_tab.insert_citation_to_editor.connect(self._insert_citation_text)
        self.tabs.addTab(self.ref_tab, "References")

        # Data Workspace Tab
        self.data_studio_tab = DataStudioWidget()
        self.data_studio_tab.insert_markdown_requested.connect(self._insert_data_to_markdown_editor)
        self.data_studio_tab.insert_latex_requested.connect(self._insert_data_to_latex_editor)
        if hasattr(self.data_studio_tab, "insert_docx_requested"):
            self.data_studio_tab.insert_docx_requested.connect(self._insert_data_to_docx_editor)
        if hasattr(self.data_studio_tab, "data_modified"):
            self.data_studio_tab.data_modified.connect(self._mark_modified)
        self.tabs.addTab(self.data_studio_tab, "Data Studio")

        # Review / Diff Workspace Tab
        self.diff_tab = ManuscriptDiffViewer()
        self.tabs.addTab(self.diff_tab, "Diff Viewer")

        self._workspace_tabs: Dict[str, List[Any]] = {
            "write": [self.editor_tab, self.latex_editor_tab, self.docx_tab, self.scrivenings_tab],
            "plan": [self.corkboard, self.outliner, self.plottr_tab, self.chars_tab],
            "cite": [self.ref_tab],
            "data": [self.data_studio_tab],
            "review": [self.diff_tab],
        }
        self._workspace_last_tab: Dict[str, Any] = {
            "write": self.editor_tab,
            "plan": self.corkboard,
            "cite": self.ref_tab,
            "data": self.data_studio_tab,
            "review": self.diff_tab,
        }
        self._tab_to_workspace: Dict[int, str] = {}
        for ws_key, widgets in self._workspace_tabs.items():
            for w in widgets:
                self._tab_to_workspace[id(w)] = ws_key

        self.tabs.currentChanged.connect(self._on_tab_changed)

        # Dual Split Editor: Side-by-side synchronized read/edit secondary pane (hidden by default)
        self.editor_split_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.editor_split_splitter.addWidget(self.tabs)
        self.split_editor_pane = DualSplitEditorPane(
            on_text_changed=self._on_split_editor_text_changed,
            on_doc_selected=self._on_split_doc_selected,
            on_save_clicked=self._save_split_editor_pane,
            on_close_clicked=lambda: self.toggle_split_editor(False),
            parent=self,
        )
        self.split_editor_pane.setVisible(False)
        self.editor_split_splitter.addWidget(self.split_editor_pane)
        if hasattr(self.editor_split_splitter, "setStretchFactor"):
            self.editor_split_splitter.setStretchFactor(0, 1)
            self.editor_split_splitter.setStretchFactor(1, 1)

        workspace_layout.addWidget(self.editor_split_splitter, 1)
        self.main_splitter.addWidget(self.workspace_container)
        self.main_splitter.setSizes([230, 1114])
        if hasattr(self.main_splitter, "setStretchFactor"):
            self.main_splitter.setStretchFactor(0, 0)
            self.main_splitter.setStretchFactor(1, 1)

        # 3. Right Docks: Inspector, Context Engine, Assistant, Figures & Tables Shelf
        self.inspector = InspectorPanel(self)
        self.inspector.document_modified.connect(self._on_snapshot_restored)
        self.inspector.compare_snapshot_requested.connect(self._compare_snapshot_with_current)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.inspector)

        self.context_dock = LocalContextDock(self)
        if hasattr(self.context_dock, "entity_clicked"):
            self.context_dock.entity_clicked.connect(self._on_context_entity_clicked)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.context_dock)

        self.assistant_dock = AntigravityDock(self)
        if hasattr(self.assistant_dock, "review_requested"):
            self.assistant_dock.review_requested.connect(self._request_ai_review)
        if hasattr(self.assistant_dock, "set_project_provider"):
            self.assistant_dock.set_project_provider(self._get_ai_project_context)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.assistant_dock)

        self.asset_shelf = FigureTableAssetShelfDock(self)
        self.asset_shelf.insert_latex_requested.connect(self._insert_data_to_latex_editor)
        self.asset_shelf.insert_markdown_requested.connect(self._insert_data_to_markdown_editor)
        self.asset_shelf.insert_docx_requested.connect(self._insert_data_to_docx_editor)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.asset_shelf)

        self.data_studio_tab.pin_to_shelf_requested.connect(self.asset_shelf.add_asset)

        # Tabify right dock widgets and collapse them by default on fresh startup
        self.tabifyDockWidget(self.inspector, self.context_dock)
        self.tabifyDockWidget(self.context_dock, self.assistant_dock)
        self.tabifyDockWidget(self.assistant_dock, self.asset_shelf)
        self.inspector.raise_()
        self.set_inspector_visible(False)

        # Default workspace: Write (Markdown, LaTeX, Word)
        self.set_workspace("write", target_widget=self.editor_tab)

        # Background timers:
        # - save_debounce_timer (800ms single-shot): coalesces rapid typing into atomic doc writes
        # - _save_status_timer: resets transient "Saved" chip back to steady-state status
        # - nlp_timer: defers context entity extraction until typing pauses
        # - recovery_timer (25s): writes crash-recovery WAL snapshots
        # - auto_version_timer (5m + on-save): captures SHA-256 deduplicated rolling snapshots
        self.save_debounce_timer = QTimer(self)
        self.save_debounce_timer.setSingleShot(True)
        self.save_debounce_timer.timeout.connect(self._flush_pending_doc_write)

        self._save_status_timer = QTimer(self)
        self._save_status_timer.setSingleShot(True)
        self._save_status_timer.timeout.connect(self._restore_ready_status)

        self.nlp_timer = QTimer(self)
        self.nlp_timer.setSingleShot(True)
        self.nlp_timer.timeout.connect(self._trigger_nlp_analysis)

        self.recovery_timer = QTimer(self)
        self.recovery_timer.timeout.connect(self._on_auto_save_timer)
        self.recovery_timer.start(25000)

        # Rolling 5-minute automatic content-deduplicated file versioning timer
        self.auto_version_timer = QTimer(self)
        self.auto_version_timer.timeout.connect(
            lambda: self._capture_auto_version(reason="Auto-version (interval)")
        )
        if self.auto_version_enabled:
            self.auto_version_timer.start(self.auto_version_interval_ms)

        # Focused Top Toolbar & Status Bar
        self._create_toolbar()
        self._create_statusbar()

    def _build_activity_rail(self) -> QFrame:
        rail = QFrame()
        rail.setObjectName("ActivityRail")
        rail.setFixedWidth(60)

        layout = QVBoxLayout(rail)
        layout.setContentsMargins(0, 8, 0, 10)
        layout.setSpacing(2)

        self.activity_buttons: Dict[str, QToolButton] = {}
        for key, label, glyph, tooltip in self.WORKSPACES:
            btn = QToolButton(rail)
            btn.setObjectName("ActivityButton")
            btn.setCheckable(True)
            btn.setText(f"{glyph}\n{label}")
            btn.setToolTip(tooltip)
            btn.setFixedHeight(50)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(lambda _checked=False, ws=key: self.set_workspace(ws))
            layout.addWidget(btn)
            self.activity_buttons[key] = btn

        layout.addStretch(1)

        # Bottom Utility Controls (clean monochrome symbols)
        self.btn_rail_binder = QToolButton(rail)
        self.btn_rail_binder.setObjectName("ActivityUtilButton")
        self.btn_rail_binder.setCheckable(True)
        self.btn_rail_binder.setChecked(True)
        self.btn_rail_binder.setText("◧")
        self.btn_rail_binder.setToolTip("Toggle Project Binder (Ctrl+B)")
        self.btn_rail_binder.setFixedHeight(36)
        self.btn_rail_binder.clicked.connect(self.toggle_binder)
        layout.addWidget(self.btn_rail_binder)

        self.btn_rail_inspector = QToolButton(rail)
        self.btn_rail_inspector.setObjectName("ActivityUtilButton")
        self.btn_rail_inspector.setCheckable(True)
        self.btn_rail_inspector.setChecked(False)
        self.btn_rail_inspector.setText("◨")
        self.btn_rail_inspector.setToolTip("Toggle Right Inspector & Docks (Ctrl+Shift+I)")
        self.btn_rail_inspector.setFixedHeight(36)
        self.btn_rail_inspector.clicked.connect(self.toggle_inspector)
        layout.addWidget(self.btn_rail_inspector)

        self.btn_rail_theme = QToolButton(rail)
        self.btn_rail_theme.setObjectName("ActivityUtilButton")
        self.btn_rail_theme.setText("◐")
        self.btn_rail_theme.setToolTip("Switch Theme — Warm Paper / Midnight Slate (Ctrl+Shift+T; Book Sepia in View → Appearance)")
        self.btn_rail_theme.setFixedHeight(36)
        self.btn_rail_theme.clicked.connect(self.toggle_theme)
        layout.addWidget(self.btn_rail_theme)

        self.btn_rail_minimal = QToolButton(rail)
        self.btn_rail_minimal.setObjectName("ActivityUtilButton")
        self.btn_rail_minimal.setCheckable(True)
        self.btn_rail_minimal.setChecked(self.minimalist_mode)
        self.btn_rail_minimal.setText("◌")
        self.btn_rail_minimal.setToolTip("Toggle Minimalist / Full Studio Chrome (Ctrl+Shift+M)")
        self.btn_rail_minimal.setFixedHeight(36)
        self.btn_rail_minimal.clicked.connect(self.toggle_minimalist_mode)
        layout.addWidget(self.btn_rail_minimal)

        self.btn_rail_focus = QToolButton(rail)
        self.btn_rail_focus.setObjectName("ActivityUtilButton")
        self.btn_rail_focus.setCheckable(True)
        self.btn_rail_focus.setText("⛶")
        self.btn_rail_focus.setToolTip("Distraction-Free Focus Mode (F11)")
        self.btn_rail_focus.setFixedHeight(36)
        self.btn_rail_focus.clicked.connect(self.toggle_focus_mode)
        layout.addWidget(self.btn_rail_focus)

        return rail

    def _build_binder_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("BinderContainer")
        panel.setMinimumWidth(200)

        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Binder Header: Project Title + Quick Action Toolbar
        self.binder_header = QFrame(panel)
        self.binder_header.setObjectName("BinderHeader")
        hdr_layout = QVBoxLayout(self.binder_header)
        hdr_layout.setContentsMargins(10, 10, 10, 8)
        hdr_layout.setSpacing(6)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(4)
        self.binder_title_lbl = QLabel("PROJECT BINDER")
        self.binder_title_lbl.setStyleSheet("font-size: 10px; font-weight: 700; letter-spacing: 0.8px;")
        title_row.addWidget(self.binder_title_lbl)
        title_row.addStretch(1)

        self.btn_binder_compact_menu = QToolButton(self.binder_header)
        self.btn_binder_compact_menu.setText("+ ▾")
        self.btn_binder_compact_menu.setToolTip("Binder Actions — New Doc, Folder, Rename, Trash & Collections")
        if hasattr(self.btn_binder_compact_menu, "setPopupMode"):
            self.btn_binder_compact_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        binder_compact_menu = QMenu("Binder", self.btn_binder_compact_menu)
        act_b_doc = QAction("New Document", self)
        act_b_doc.triggered.connect(lambda: self.binder.prompt_add_document())
        binder_compact_menu.addAction(act_b_doc)
        act_b_folder = QAction("New Folder", self)
        act_b_folder.triggered.connect(lambda: self.binder.prompt_add_folder())
        binder_compact_menu.addAction(act_b_folder)
        act_b_ren = QAction("Rename Selected", self)
        act_b_ren.triggered.connect(lambda: self.binder.prompt_rename_selected())
        binder_compact_menu.addAction(act_b_ren)
        act_b_del = QAction("Move to Trash", self)
        act_b_del.triggered.connect(lambda: self.binder.prompt_delete_selected())
        binder_compact_menu.addAction(act_b_del)
        binder_compact_menu.addSeparator()
        for col_label, col_rule in BinderTreeWidget.BUILTIN_COLLECTIONS:
            act_bc = QAction(f"Collection: {col_label}", self)
            act_bc.triggered.connect(lambda _c=False, r=col_rule: self.select_binder_collection(r))
            binder_compact_menu.addAction(act_bc)
        self.btn_binder_compact_menu.setMenu(binder_compact_menu)
        title_row.addWidget(self.btn_binder_compact_menu)
        hdr_layout.addLayout(title_row)

        self.binder_actions_wrap = QWidget(self.binder_header)
        btn_row = QHBoxLayout(self.binder_actions_wrap)
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(3)

        self.btn_binder_add_doc = QPushButton("+ Doc")
        self.btn_binder_add_doc.setProperty("variant", "subtle")
        self.btn_binder_add_doc.setToolTip("New Document in Binder")
        btn_row.addWidget(self.btn_binder_add_doc)

        self.btn_binder_add_folder = QPushButton("+ Folder")
        self.btn_binder_add_folder.setProperty("variant", "subtle")
        self.btn_binder_add_folder.setToolTip("New Folder in Binder")
        btn_row.addWidget(self.btn_binder_add_folder)

        self.btn_binder_rename = QPushButton("Rename")
        self.btn_binder_rename.setProperty("variant", "subtle")
        self.btn_binder_rename.setToolTip("Rename Selected Item")
        btn_row.addWidget(self.btn_binder_rename)

        self.btn_binder_delete = QPushButton("Trash")
        self.btn_binder_delete.setProperty("variant", "subtle")
        self.btn_binder_delete.setToolTip("Move Selected Item to Trash")
        btn_row.addWidget(self.btn_binder_delete)

        btn_row.addStretch(1)
        hdr_layout.addWidget(self.binder_actions_wrap)
        layout.addWidget(self.binder_header)

        # Inline Binder Search Filter
        search_wrap = QWidget(panel)
        search_layout = QHBoxLayout(search_wrap)
        search_layout.setContentsMargins(8, 8, 8, 4)
        search_layout.setSpacing(0)

        self.binder_search = QLineEdit()
        self.binder_search.setPlaceholderText("Filter binder...")
        if hasattr(self.binder_search, "setClearButtonEnabled"):
            self.binder_search.setClearButtonEnabled(True)
        self.binder_search.textChanged.connect(self._on_binder_filter_changed)
        search_layout.addWidget(self.binder_search)
        layout.addWidget(search_wrap)

        # Binder Smart & Static Collections Selector
        self.binder_collection_wrap = QWidget(panel)
        col_layout = QHBoxLayout(self.binder_collection_wrap)
        col_layout.setContentsMargins(8, 2, 8, 6)
        col_layout.setSpacing(4)
        self.binder_collection_combo = QComboBox()
        self.binder_collection_combo.setToolTip("Filter Binder by Smart or Static Collection")
        self.binder_collection_combo.currentIndexChanged.connect(self._on_binder_collection_changed)
        col_layout.addWidget(self.binder_collection_combo, 1)
        layout.addWidget(self.binder_collection_wrap)

        # Binder Tree
        self.binder = BinderTreeWidget()
        if hasattr(self.binder, "setHeaderHidden"):
            self.binder.setHeaderHidden(True)
        self.binder.item_selected.connect(self._on_binder_item_selected)
        self.binder.folder_selected.connect(self._on_binder_folder_selected)
        if hasattr(self.binder, "project_changed"):
            self.binder.project_changed.connect(self._on_binder_structure_changed)

        self.btn_binder_add_doc.clicked.connect(lambda: self.binder.prompt_add_document())
        self.btn_binder_add_folder.clicked.connect(lambda: self.binder.prompt_add_folder())
        self.btn_binder_rename.clicked.connect(lambda: self.binder.prompt_rename_selected())
        self.btn_binder_delete.clicked.connect(lambda: self.binder.prompt_delete_selected())

        layout.addWidget(self.binder, 1)
        return panel

    def _build_breadcrumb_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("DocBreadcrumb")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(14, 6, 12, 6)
        layout.setSpacing(10)

        self.breadcrumb_path_lbl = QLabel("My Manuscript")
        self.breadcrumb_path_lbl.setStyleSheet("font-size: 12px; font-weight: 500;")
        layout.addWidget(self.breadcrumb_path_lbl)

        layout.addStretch(1)

        self.breadcrumb_mode_pill = QLabel("Markdown")
        self.breadcrumb_mode_pill.setObjectName("BreadcrumbModePill")
        layout.addWidget(self.breadcrumb_mode_pill)

        # Minimalist Chrome progressive-disclosure action cluster
        self.btn_cmd_palette = QPushButton("⌘ Commands  Ctrl+K")
        self.btn_cmd_palette.setProperty("variant", "subtle")
        self.btn_cmd_palette.setToolTip("Open Universal Command Palette — access every feature & chapter (Ctrl+K)")
        self.btn_cmd_palette.clicked.connect(self.show_command_palette)
        layout.addWidget(self.btn_cmd_palette)

        self.btn_minimal_save = QPushButton("Save")
        self.btn_minimal_save.setProperty("variant", "subtle")
        self.btn_minimal_save.setToolTip("Save project (Ctrl+S)")
        self.btn_minimal_save.clicked.connect(lambda: self.save_project())
        layout.addWidget(self.btn_minimal_save)

        self.btn_minimal_export = QToolButton(bar)
        self.btn_minimal_export.setText("Export ▾")
        self.btn_minimal_export.setToolTip("Export or Compile Manuscript (Ctrl+Shift+E)")
        if hasattr(self.btn_minimal_export, "setPopupMode"):
            self.btn_minimal_export.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        min_export_menu = QMenu("Export", self.btn_minimal_export)
        act_me_compile = QAction("Compile & Dual-Engine Export...", self)
        act_me_compile.triggered.connect(self.show_compile_dialog)
        min_export_menu.addAction(act_me_compile)
        min_export_menu.addSeparator()
        act_me_docx = QAction("Word Document (.docx)...", self)
        act_me_docx.triggered.connect(self._export_docx)
        min_export_menu.addAction(act_me_docx)
        act_me_ol = QAction("Overleaf Package (.zip)...", self)
        act_me_ol.triggered.connect(self._export_overleaf_zip)
        min_export_menu.addAction(act_me_ol)
        act_me_tex = QAction("LaTeX Document (.tex)...", self)
        act_me_tex.triggered.connect(self._export_latex)
        min_export_menu.addAction(act_me_tex)
        act_me_md = QAction("Markdown Document (.md)...", self)
        act_me_md.triggered.connect(self._export_markdown)
        min_export_menu.addAction(act_me_md)
        min_export_menu.addSeparator()
        act_me_vault = QAction("Encrypted Vault (.mwvault)...", self)
        act_me_vault.triggered.connect(self._export_encrypted_vault)
        min_export_menu.addAction(act_me_vault)
        self.btn_minimal_export.setMenu(min_export_menu)
        layout.addWidget(self.btn_minimal_export)

        self.btn_minimal_more = QToolButton(bar)
        self.btn_minimal_more.setText("⋯")
        self.btn_minimal_more.setToolTip("More Studio Actions & Chrome Density")
        if hasattr(self.btn_minimal_more, "setPopupMode"):
            self.btn_minimal_more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more_menu = QMenu("Actions", self.btn_minimal_more)
        act_mm_sec = QAction("+ New Section", self)
        act_mm_sec.triggered.connect(self._prompt_add_document)
        more_menu.addAction(act_mm_sec)
        act_mm_find = QAction("Find & Replace (Ctrl+H)", self)
        act_mm_find.triggered.connect(lambda: self.open_find_in_active_editor(show_replace=True))
        more_menu.addAction(act_mm_find)
        act_mm_snap = QAction("Take Snapshot (Ctrl+Shift+S)", self)
        act_mm_snap.triggered.connect(self._take_quick_snapshot)
        more_menu.addAction(act_mm_snap)
        act_mm_cite = QAction("Insert Citation (Ctrl+Shift+C)", self)
        act_mm_cite.triggered.connect(self.show_citation_picker)
        more_menu.addAction(act_mm_cite)
        act_mm_split = QAction("Toggle Split Editor (Ctrl+\\)", self)
        act_mm_split.triggered.connect(lambda: self.toggle_split_editor(not self.is_split_editor_enabled))
        more_menu.addAction(act_mm_split)
        act_mm_folder = QAction("Open Project Folder", self)
        act_mm_folder.triggered.connect(self.open_project_folder)
        more_menu.addAction(act_mm_folder)
        more_menu.addSeparator()
        act_mm_full = QAction("Switch to Full Studio Toolbar (Ctrl+Shift+M)", self)
        act_mm_full.triggered.connect(self.toggle_minimalist_mode)
        more_menu.addAction(act_mm_full)
        self.btn_minimal_more.setMenu(more_menu)
        layout.addWidget(self.btn_minimal_more)

        self.btn_open_folder = QPushButton("Open Folder")
        self.btn_open_folder.setProperty("variant", "subtle")
        self.btn_open_folder.setToolTip("Reveal project directory in system file explorer")
        self.btn_open_folder.clicked.connect(self.open_project_folder)
        layout.addWidget(self.btn_open_folder)

        return bar

    def _create_toolbar(self):
        self.main_toolbar = self.addToolBar("Quick Actions")
        self.main_toolbar.setMovable(False)

        act_save = QAction("Save", self)
        act_save.setToolTip("Save all manuscripts, datasets, references, and plots (Ctrl+S)")
        act_save.triggered.connect(lambda: self.save_project())
        self.main_toolbar.addAction(act_save)

        act_add_doc = QAction("+ Section", self)
        act_add_doc.setToolTip("Add new draft document to Binder")
        act_add_doc.triggered.connect(self._prompt_add_document)
        self.main_toolbar.addAction(act_add_doc)

        act_find = QAction("Find", self)
        act_find.setToolTip("Find in active editor (Ctrl+F)")
        act_find.triggered.connect(lambda: self.open_find_in_active_editor(show_replace=False))
        self.main_toolbar.addAction(act_find)

        self.main_toolbar.addSeparator()

        act_snap = QAction("Snapshot", self)
        act_snap.setToolTip("Capture immutable manuscript snapshot (Ctrl+Shift+S)")
        act_snap.triggered.connect(self._take_quick_snapshot)
        self.main_toolbar.addAction(act_snap)

        act_cite = QAction("Cite", self)
        act_cite.setToolTip("Insert BibTeX reference citation (Ctrl+Shift+C)")
        act_cite.triggered.connect(self.show_citation_picker)
        self.main_toolbar.addAction(act_cite)

        self.act_tb_split = QAction("Split", self)
        self.act_tb_split.setCheckable(True)
        self.act_tb_split.setChecked(self.is_split_editor_enabled)
        self.act_tb_split.setToolTip("Toggle side-by-side Split Editor (Ctrl+\\)")
        self.act_tb_split.triggered.connect(lambda checked=False: self.toggle_split_editor(checked))
        self.main_toolbar.addAction(self.act_tb_split)

        self.main_toolbar.addSeparator()

        # Compact Export Dropdown Menu
        self.btn_export_menu = QToolButton(self)
        self.btn_export_menu.setText("Export ▾")
        self.btn_export_menu.setToolTip("Export manuscript or encrypted vault")
        if hasattr(self.btn_export_menu, "setPopupMode"):
            self.btn_export_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)

        export_menu = QMenu("Export", self)
        act_exp_docx = QAction("Word Document (.docx)...", self)
        act_exp_docx.triggered.connect(self._export_docx)
        export_menu.addAction(act_exp_docx)

        act_exp_ol = QAction("Overleaf Package (.zip)...", self)
        act_exp_ol.triggered.connect(self._export_overleaf_zip)
        export_menu.addAction(act_exp_ol)

        act_exp_ol_docx = QAction("Compile Overleaf → Word (.docx)...", self)
        act_exp_ol_docx.triggered.connect(self._export_overleaf_to_docx)
        export_menu.addAction(act_exp_ol_docx)

        act_exp_tex = QAction("LaTeX Document (.tex)...", self)
        act_exp_tex.triggered.connect(self._export_latex)
        export_menu.addAction(act_exp_tex)

        act_exp_md = QAction("Markdown Document (.md)...", self)
        act_exp_md.triggered.connect(self._export_markdown)
        export_menu.addAction(act_exp_md)

        export_menu.addSeparator()

        act_exp_vault = QAction("Encrypted Vault (.mwvault)...", self)
        act_exp_vault.triggered.connect(self._export_encrypted_vault)
        export_menu.addAction(act_exp_vault)

        self.btn_export_menu.setMenu(export_menu)
        self.main_toolbar.addWidget(self.btn_export_menu)

    @staticmethod
    def _zoom_button_stylesheet(t: Dict[str, str]) -> str:
        return (
            f"QPushButton {{ background: transparent; border: none; color: {t['text_muted']}; "
            f"font-weight: 600; font-size: 11px; padding: 1px 6px; border-radius: 4px; }}"
            f"QPushButton:hover {{ background: {t['hover_bg']}; color: {t['text']}; }}"
        )

    def _create_statusbar(self):
        sb = self.statusBar()
        t = get_theme_tokens(self.is_dark_theme, mode=self.theme_mode)

        self.status_lbl = QLabel("● Ready")
        self.status_lbl.setStyleSheet(f"color: {t['success']}; font-weight: 600; padding: 0 10px;")

        self.stats_chip = QLabel("0 words · 0 chars")
        self.stats_chip.setStyleSheet(f"color: {t['text_muted']}; padding: 0 10px;")

        self.goal_chip = QLabel(f"Goal: +0 / {self.session_goal_words:,}")
        self.goal_chip.setStyleSheet(f"color: {t['text_muted']}; font-weight: 500; padding: 0 10px;")

        self.pace_chip = QLabel("Pace: 0 w/day · 0d streak")
        self.pace_chip.setStyleSheet(f"color: {t['text_muted']}; font-weight: 500; padding: 0 10px;")

        self.vault_chip = QLabel("Offline Vault")
        self.vault_chip.setToolTip("100% Air-Gapped Offline Vault — zero cloud telemetry")
        self.vault_chip.setStyleSheet(f"color: {t['text_muted']}; font-weight: 500; padding: 0 10px;")

        # Always-visible Microsoft-Word-style zoom controls (Zoom Out / Reset % / Zoom In)
        zoom_btn_css = self._zoom_button_stylesheet(t)
        self.btn_zoom_out = QPushButton("−")
        self.btn_zoom_out.setToolTip("Zoom Out (Ctrl+-)")
        self.btn_zoom_out.setStyleSheet(zoom_btn_css)
        self.btn_zoom_out.clicked.connect(self.zoom_out)

        self.btn_zoom_reset = QPushButton("100%")
        self.btn_zoom_reset.setToolTip("Reset Editor Zoom to 100% (Ctrl+0)")
        self.btn_zoom_reset.setStyleSheet(zoom_btn_css)
        self.btn_zoom_reset.clicked.connect(self.zoom_reset)

        self.btn_zoom_in = QPushButton("+")
        self.btn_zoom_in.setToolTip("Zoom In (Ctrl+=)")
        self.btn_zoom_in.setStyleSheet(zoom_btn_css)
        self.btn_zoom_in.clicked.connect(self.zoom_in)

        sb.addWidget(self.status_lbl)
        sb.addWidget(self.stats_chip)
        sb.addWidget(self.goal_chip)
        sb.addWidget(self.pace_chip)
        sb.addPermanentWidget(self.btn_zoom_out)
        sb.addPermanentWidget(self.btn_zoom_reset)
        sb.addPermanentWidget(self.btn_zoom_in)
        sb.addPermanentWidget(self.vault_chip)
        self._update_zoom_indicator()

    # ------------------------------------------------------------------
    # Workspace Switching, Panel Visibility & Breadcrumb Sync
    # ------------------------------------------------------------------

    def set_workspace(self, workspace_key: str, target_widget: Any = None) -> None:
        """Switch active workspace, showing only its grouped sub-tabs and updating the rail."""
        if not hasattr(self, "_workspace_tabs") or workspace_key not in self._workspace_tabs:
            return

        allowed = self._workspace_tabs[workspace_key]
        allowed_ids = {id(w) for w in allowed}

        if target_widget is not None and id(target_widget) in allowed_ids:
            dest = target_widget
        else:
            curr = self.tabs.currentWidget() if hasattr(self.tabs, "currentWidget") else None
            if curr is not None and id(curr) in allowed_ids:
                dest = curr
            else:
                last = self._workspace_last_tab.get(workspace_key)
                dest = last if (last is not None and id(last) in allowed_ids) else allowed[0]

        prev_widget = self.tabs.currentWidget() if hasattr(self.tabs, "currentWidget") else None
        self._switching_workspace = True
        try:
            # Show destination workspace tabs BEFORE hiding previous ones to prevent Qt index drift
            if hasattr(self.tabs, "count") and hasattr(self.tabs, "setTabVisible"):
                for idx in range(self.tabs.count()):
                    if id(self.tabs.widget(idx)) in allowed_ids:
                        self.tabs.setTabVisible(idx, True)

            if hasattr(self.tabs, "setCurrentWidget"):
                self.tabs.setCurrentWidget(dest)

            if hasattr(self.tabs, "count") and hasattr(self.tabs, "setTabVisible"):
                for idx in range(self.tabs.count()):
                    if id(self.tabs.widget(idx)) not in allowed_ids:
                        self.tabs.setTabVisible(idx, False)

            self.current_workspace = workspace_key
            self._workspace_last_tab[workspace_key] = dest

            if hasattr(self, "activity_buttons"):
                for key, btn in self.activity_buttons.items():
                    btn.setChecked(key == workspace_key)
        finally:
            self._switching_workspace = False

        if workspace_key == "plan" and self.project and not self._planning_folder_id:
            self._populate_planning_views()
        if dest is not prev_widget:
            self._sync_view_on_tab_activated(dest)
        self._update_breadcrumb()

    def _on_tab_changed(self, index: int) -> None:
        if self._switching_workspace or index < 0:
            return
        if not hasattr(self, "tabs") or not hasattr(self.tabs, "widget"):
            return
        widget = self.tabs.widget(index)
        if widget is None:
            return

        ws_key = getattr(self, "_tab_to_workspace", {}).get(id(widget))
        if ws_key and ws_key != self.current_workspace:
            self.set_workspace(ws_key, target_widget=widget)
            return

        if ws_key:
            self._workspace_last_tab[ws_key] = widget
        self._sync_view_on_tab_activated(widget)
        self._update_breadcrumb()

    def _sync_view_on_tab_activated(self, dest: Any) -> None:
        """Ensure Markdown, LaTeX, Word, Scrivenings, and their Viewers stay 100% synced on tab switch."""
        if not self.project:
            return
        scriv = getattr(self, "scrivenings_tab", None)
        if (
            scriv is not None
            and dest is not scriv
            and getattr(scriv, "_is_dirty", False)
            and hasattr(scriv, "save_changes")
        ):
            scriv.save_changes()
            if self.active_doc_id and self.active_doc_id in self.project.items:
                fresh = self.project.get_text(self.active_doc_id)
                self._doc_editor_modes[self.active_doc_id] = (
                    "latex" if self._is_latex_document(fresh) else "markdown"
                )
                self.sync_all_document_views(
                    source="disk",
                    text=fresh,
                    doc_id=self.active_doc_id,
                    sync_scrivenings=False,
                    force=True,
                )

        if dest is getattr(self, "docx_tab", None):
            self._sync_active_doc_to_docx()
        elif dest is scriv:
            self._flush_pending_doc_write()
            target_folder = self._get_folder_for_document(self.active_doc_id)
            if (
                target_folder
                and target_folder != self._scrivenings_folder_id
            ) or (
                self.active_doc_id
                and self.active_doc_id not in getattr(scriv, "loaded_item_ids", [])
            ):
                self._refresh_scrivenings(folder_id=target_folder)
            else:
                self._refresh_scrivenings()
            if self.active_doc_id and self.active_doc_id in self.project.items:
                live_md = self._document_to_markdown(self._get_active_document_text(self.active_doc_id))
                if hasattr(scriv, "update_scene_content"):
                    scriv.update_scene_content(self.active_doc_id, live_md)
        elif dest in (getattr(self, "editor_tab", None), getattr(self, "latex_editor_tab", None)):
            self._refresh_active_editor_from_disk_if_synced(dest)

    def _get_default_manuscript_folder_id(self) -> Optional[str]:
        """Return the root Manuscript/Paper Draft/Draft folder ID, or the first non-trash folder."""
        if not self.project or not getattr(self.project, "items", None):
            return None

        preferred = ("manuscript", "paper draft", "draft")
        first_folder_id: Optional[str] = None

        # Prefer root-level folders in Binder order first
        search_order = list(getattr(self.project, "root_item_ids", [])) + [
            iid for iid in self.project.items if iid not in getattr(self.project, "root_item_ids", [])
        ]
        for iid in search_order:
            item = self.project.items.get(iid)
            if not item or item.type != "folder":
                continue
            if first_folder_id is None:
                first_folder_id = iid
            if (item.title or "").strip().lower() in preferred:
                return iid

        return first_folder_id

    def _populate_planning_views(
        self,
        folder_id: Optional[str] = None,
        force: bool = False,
    ) -> Optional[str]:
        """Populate Corkboard and Outliner with the target (or default Manuscript) folder."""
        if not self.project:
            return None
        target_folder = folder_id or self._get_default_manuscript_folder_id()
        if not target_folder:
            return None
        if not force and self._planning_folder_id == target_folder:
            return target_folder

        corkboard = getattr(self, "corkboard", None)
        if corkboard is not None and hasattr(corkboard, "set_folder"):
            corkboard.set_folder(self.project, target_folder)

        outliner = getattr(self, "outliner", None)
        if outliner is not None and hasattr(outliner, "populate"):
            outliner.populate(self.project, target_folder)

        self._planning_folder_id = target_folder
        return target_folder

    @staticmethod
    def _is_latex_document(text: str) -> bool:
        s = (text or "").strip()
        return s.startswith("\\documentclass") or ("\\begin{document}" in s and "\\end{document}" in s)

    @classmethod
    def _document_to_markdown(cls, raw_text: str, *, envelope_out: Optional[Dict[str, Any]] = None) -> str:
        if not raw_text:
            return ""
        if cls._is_latex_document(raw_text):
            try:
                parsed = ManuscriptExporter.import_latex(raw_text)
                if isinstance(envelope_out, dict) and isinstance(parsed.get("envelope"), dict):
                    envelope_out.clear()
                    envelope_out.update(parsed["envelope"])
                return parsed.get("content", raw_text)
            except Exception:
                return raw_text
        return raw_text

    def _document_to_latex(
        self,
        raw_text: str,
        title: Optional[str] = None,
        doc_id: Optional[str] = None,
    ) -> str:
        if not raw_text:
            return ""
        if self._is_latex_document(raw_text):
            envelopes = getattr(self, "_doc_latex_envelopes", None)
            target_id = doc_id or getattr(self, "active_doc_id", None)
            if isinstance(envelopes, dict) and target_id:
                env = ManuscriptExporter.extract_latex_envelope(raw_text)
                if env:
                    envelopes[target_id] = env
            return raw_text
        proj = getattr(self, "project", None)
        doc_title = (
            title
            or (proj.title if proj else "Manuscript")
            or "Manuscript"
        ).strip()
        doc_author = (
            self.get_active_author()
            if hasattr(self, "get_active_author")
            else (proj.author if proj else "Author")
        )
        envelopes = getattr(self, "_doc_latex_envelopes", None)
        target_id = doc_id or getattr(self, "active_doc_id", None)
        cached_env = envelopes.get(target_id) if (isinstance(envelopes, dict) and target_id) else None
        return ManuscriptExporter.export_latex(
            content=raw_text,
            title=doc_title,
            author=doc_author or "Author",
            ref_manager=getattr(self, "ref_manager", None),
            latex_envelope=cached_env,
        )

    def _get_folder_for_document(self, doc_id: Optional[str]) -> Optional[str]:
        """Return the Binder folder containing `doc_id`, or the default Manuscript folder."""
        if self.project and doc_id and doc_id in self.project.items:
            item = self.project.items[doc_id]
            parent_id = getattr(item, "parent_id", None)
            if parent_id and parent_id in self.project.items:
                parent = self.project.items[parent_id]
                if parent.type == "folder":
                    if not (hasattr(self.project, "is_in_trash") and self.project.is_in_trash(parent_id)):
                        return parent_id
        return self._get_default_manuscript_folder_id()

    def sync_all_document_views(
        self,
        source: str,
        text: str,
        doc_id: Optional[str] = None,
        *,
        sync_scrivenings: bool = True,
        force: bool = False,
    ) -> None:
        """
        Unified 5-Way Real-Time Document Synchronization Hub.
        Keeps Markdown Editor + Viewer, LaTeX Editor + Viewer, Word (DOCX) Editor + Viewer,
        Scrivener (Scrivenings) Editor + Viewer, and Dual Split Viewer continuously aligned
        for the active document with strict re-entrancy protection.
        """
        if self._syncing_document_views:
            return
        target_id = doc_id or self.active_doc_id
        if not target_id:
            return
        if self.project and target_id not in self.project.items:
            return

        sig = hashlib.sha256(f"{target_id}|{source}|{text}".encode("utf-8", errors="replace")).hexdigest()
        if not force and self._doc_sync_hashes.get(target_id) == sig:
            return

        doc_title = (
            self.project.items[target_id].title
            if (self.project and target_id in self.project.items)
            else "Active Document"
        )
        extracted_env: Dict[str, Any] = {}
        md_text = self._document_to_markdown(text, envelope_out=extracted_env)
        if extracted_env:
            self._doc_latex_envelopes[target_id] = extracted_env
        tex_text = self._document_to_latex(text, title=doc_title, doc_id=target_id)

        self._syncing_document_views = True
        try:
            # 1. Markdown Editor + Live Preview Viewer (preserve Undo stack on cross-view sync)
            editor_tab = getattr(self, "editor_tab", None)
            if source != "markdown" and editor_tab is not None and hasattr(editor_tab, "set_text"):
                try:
                    editor_tab.set_text(md_text, preserve_undo=(source != "disk"))
                except TypeError:
                    editor_tab.set_text(md_text)

            # 2. LaTeX Editor + Live Preview Viewer
            latex_tab = getattr(self, "latex_editor_tab", None)
            if source != "latex" and latex_tab is not None and hasattr(latex_tab, "set_text"):
                try:
                    latex_tab.set_text(tex_text, preserve_undo=(source != "disk"))
                except TypeError:
                    latex_tab.set_text(tex_text)

            # 3. Word (DOCX) Editor + Paginated Paper Viewer (preserve external standalone .docx files)
            docx_tab = getattr(self, "docx_tab", None)
            if (
                source != "docx"
                and docx_tab is not None
                and not getattr(docx_tab, "current_filepath", None)
            ):
                if hasattr(docx_tab, "set_document_text"):
                    try:
                        docx_tab.set_document_text(md_text, title=doc_title, binder_item_id=target_id)
                    except TypeError:
                        docx_tab.set_document_text(md_text, title=doc_title)
                elif hasattr(docx_tab, "load_markdown_content"):
                    try:
                        docx_tab.load_markdown_content(md_text, title=doc_title, binder_item_id=target_id)
                    except TypeError:
                        docx_tab.load_markdown_content(md_text, title=doc_title)

            # 4. Scrivener (Scrivenings) Composite Editor + Live Viewer
            scriv = getattr(self, "scrivenings_tab", None)
            if sync_scrivenings and source != "scrivenings" and scriv is not None:
                updated_in_place = False
                if hasattr(scriv, "update_scene_content"):
                    updated_in_place = bool(scriv.update_scene_content(target_id, md_text))
                if not updated_in_place and self.project and force:
                    target_folder = self._get_folder_for_document(target_id)
                    self._refresh_scrivenings(folder_id=target_folder)
                    if hasattr(scriv, "update_scene_content"):
                        scriv.update_scene_content(target_id, md_text)

            # 5. Dual Split Viewer / Secondary Pane
            if source != "split" and self.is_split_editor_enabled:
                split_text = tex_text if self._get_doc_editor_mode(target_id) == "latex" else md_text
                self._sync_primary_to_split(split_text)

            self._doc_sync_hashes[target_id] = sig
        finally:
            self._syncing_document_views = False

    def _refresh_scrivenings(self, folder_id: Optional[str] = None) -> None:
        """Load the active/default manuscript folder into the Scrivenings composite editor."""
        scriv = getattr(self, "scrivenings_tab", None)
        if scriv is None or not self.project:
            return
        target = folder_id or self._scrivenings_folder_id or self._get_default_manuscript_folder_id()
        self._scrivenings_folder_id = target
        if hasattr(scriv, "load_folder"):
            scriv.load_folder(self.project, folder_id=target)
        elif hasattr(scriv, "set_project"):
            scriv.set_project(self.project, folder_id=target)

    def _on_scrivenings_modified(self) -> None:
        if self._syncing_document_views:
            return
        scriv = getattr(self, "scrivenings_tab", None)
        if self.project and self.active_doc_id and scriv is not None and hasattr(scriv, "get_scene_content"):
            scene_txt = scriv.get_scene_content(self.active_doc_id)
            if scene_txt is not None:
                self._doc_editor_modes[self.active_doc_id] = "markdown"
                if self._docx_dirty_doc_id == self.active_doc_id:
                    self._docx_dirty_doc_id = None
                self._docx_latest_text.pop(self.active_doc_id, None)
                self._pending_save_doc_id = self.active_doc_id
                self._pending_save_text = scene_txt
                if hasattr(self, "save_debounce_timer") and self.save_debounce_timer is not None:
                    self.save_debounce_timer.start(800)
                self.sync_all_document_views(
                    source="scrivenings",
                    text=scene_txt,
                    doc_id=self.active_doc_id,
                    sync_scrivenings=False,
                )
                words = len(scene_txt.split()) if scene_txt else 0
                chars = len(scene_txt)
                if hasattr(self, "stats_chip") and self.stats_chip is not None:
                    self.stats_chip.setText(f"{words:,} words · {chars:,} chars")
        self._mark_modified()
        self.update_session_goal_chip()

    def _sync_active_doc_to_docx(self) -> None:
        """Auto-sync the active Binder document into Word (DOCX) Studio when no external file is open."""
        docx_tab = getattr(self, "docx_tab", None)
        if docx_tab is None or not self.project or not self.active_doc_id:
            return
        if self.active_doc_id not in self.project.items:
            return
        # Respect an externally opened .docx file so we never clobber user work
        if getattr(docx_tab, "current_filepath", None):
            return

        item = self.project.items[self.active_doc_id]
        text = self._document_to_markdown(self._get_active_document_text(self.active_doc_id))

        if hasattr(docx_tab, "set_document_text"):
            try:
                docx_tab.set_document_text(text, title=item.title, binder_item_id=self.active_doc_id)
            except TypeError:
                docx_tab.set_document_text(text, title=item.title)
        elif hasattr(docx_tab, "load_markdown_content"):
            try:
                docx_tab.load_markdown_content(text, title=item.title, binder_item_id=self.active_doc_id)
            except TypeError:
                docx_tab.load_markdown_content(text, title=item.title)

    def _on_docx_document_edited(self, item_id: str, text: str) -> None:
        """Receive live edits from Word (DOCX) Studio and sync across Binder, Markdown, LaTeX, Scrivenings & Viewers."""
        if self._syncing_document_views:
            return
        if not self.project or not item_id or item_id not in self.project.items:
            return
        self._doc_editor_modes[item_id] = "markdown"
        self._docx_dirty_doc_id = item_id
        self._docx_latest_text[item_id] = text
        self._pending_save_doc_id = item_id
        self._pending_save_text = text
        if hasattr(self, "save_debounce_timer") and self.save_debounce_timer is not None:
            self.save_debounce_timer.start(800)
        self.sync_all_document_views(source="docx", text=text, doc_id=item_id)
        self._mark_modified()

        words = len(text.split()) if text else 0
        chars = len(text)
        if hasattr(self, "stats_chip") and self.stats_chip is not None:
            self.stats_chip.setText(f"{words:,} words · {chars:,} chars")
        self.update_session_goal_chip()

    def _refresh_active_editor_from_disk_if_synced(self, target_widget: Any) -> None:
        """Refresh Markdown or LaTeX editor + its Viewer cleanly when switching tabs."""
        if not self.project or not self.active_doc_id or self.active_doc_id not in self.project.items:
            return
        if self._pending_save_doc_id == self.active_doc_id:
            self._flush_pending_doc_write()

        canonical = self._get_active_document_text(self.active_doc_id)
        doc_title = self.project.items[self.active_doc_id].title
        self._syncing_document_views = True
        try:
            if target_widget is getattr(self, "editor_tab", None):
                desired_md = self._document_to_markdown(canonical)
                if self.editor_tab.get_text() != desired_md:
                    self.editor_tab.set_text(desired_md)
            elif target_widget is getattr(self, "latex_editor_tab", None):
                desired_tex = self._document_to_latex(canonical, title=doc_title)
                if self.latex_editor_tab.get_text() != desired_tex:
                    self.latex_editor_tab.set_text(desired_tex)
            self._docx_dirty_doc_id = None
            self._docx_latest_text.pop(self.active_doc_id, None)
        finally:
            self._syncing_document_views = False

    def _on_plottr_create_linked_scene(self, title: str, synopsis: str = "") -> Optional[str]:
        """Create a Binder document from a Plottr card, refresh views, and bind back to Plottr."""
        if not self.project:
            return None
        clean_title = (title or "").strip() or "New Scene"
        folder_id = self._get_default_manuscript_folder_id()
        doc = self.project.add_item(
            clean_title,
            item_type="text",
            parent_id=folder_id,
            synopsis=(synopsis or "").strip(),
        )
        starter = f"# {clean_title}\n\n"
        if synopsis and synopsis.strip():
            starter += f"> {synopsis.strip()}\n\n"
        self.project.save_text(doc.id, starter, author=self.get_active_author())
        self.project.save()

        self.binder.load_project(self.project)
        self._populate_planning_views(folder_id=folder_id, force=True)
        self._refresh_scrivenings(folder_id=folder_id)

        plottr = getattr(self, "plottr_tab", None)
        if plottr is not None and hasattr(plottr, "bind_last_card_to_item"):
            plottr.bind_last_card_to_item(doc.id)

        self.update_session_goal_chip()
        self._update_breadcrumb()
        self._refresh_assistant_project_index()
        return doc.id

    def _on_context_entity_clicked(self, entity_type: str, name: str) -> Optional[str]:
        """Cross-link clicked Entity Tracker item into Character & World Bible dossier."""
        if not self.project or not (name or "").strip():
            return None
        chars_tab = getattr(self, "chars_tab", None)
        focused_id: Optional[str] = None
        if chars_tab is not None and hasattr(chars_tab, "focus_or_create_entity"):
            focused_id = chars_tab.focus_or_create_entity(name.strip(), item_type=entity_type or "character")
        self.binder.load_project(self.project)
        if hasattr(self, "_workspace_tabs"):
            self.set_workspace("plan", target_widget=chars_tab)
        elif chars_tab is not None:
            self.tabs.setCurrentWidget(chars_tab)
        self._update_breadcrumb()
        self._refresh_assistant_project_index()
        return focused_id

    def _right_docks(self) -> List[Any]:
        docks = []
        for attr in ("inspector", "context_dock", "assistant_dock", "asset_shelf"):
            dock = getattr(self, attr, None)
            if dock is not None:
                docks.append(dock)
        return docks

    def set_binder_visible(self, visible: bool) -> None:
        self.binder_visible = bool(visible)
        if hasattr(self, "binder_panel") and self.binder_panel is not None:
            self.binder_panel.setVisible(self.binder_visible)
            if self.binder_visible and hasattr(self, "main_splitter"):
                sizes = self.main_splitter.sizes() if hasattr(self.main_splitter, "sizes") else []
                if sizes and sizes[0] < 40:
                    total = sum(sizes) or 1344
                    self.main_splitter.setSizes([230, max(400, total - 230)])
        elif hasattr(self, "binder") and hasattr(self.binder, "setVisible"):
            self.binder.setVisible(self.binder_visible)

        if hasattr(self, "btn_rail_binder") and self.btn_rail_binder is not None:
            self.btn_rail_binder.setChecked(self.binder_visible)
        if hasattr(self, "act_toggle_binder") and self.act_toggle_binder is not None:
            self.act_toggle_binder.setChecked(self.binder_visible)

    def toggle_binder(self) -> None:
        self.set_binder_visible(not self.binder_visible)
        self._save_preferences()

    def set_inspector_visible(self, visible: bool) -> None:
        self.inspector_visible = bool(visible)
        if hasattr(self, "inspector") and self.inspector is not None and hasattr(self.inspector, "setVisible"):
            self.inspector.setVisible(self.inspector_visible)
        if hasattr(self, "context_dock") and self.context_dock is not None and hasattr(self.context_dock, "setVisible"):
            self.context_dock.setVisible(self.inspector_visible)
        if hasattr(self, "assistant_dock") and self.assistant_dock is not None and hasattr(self.assistant_dock, "setVisible"):
            self.assistant_dock.setVisible(self.inspector_visible)
        if hasattr(self, "asset_shelf") and self.asset_shelf is not None and hasattr(self.asset_shelf, "setVisible"):
            self.asset_shelf.setVisible(self.inspector_visible)
        if self.inspector_visible and hasattr(self, "inspector") and hasattr(self.inspector, "raise_"):
            self.inspector.raise_()
        if hasattr(self, "btn_rail_inspector") and self.btn_rail_inspector is not None:
            self.btn_rail_inspector.setChecked(self.inspector_visible)
        if hasattr(self, "act_toggle_inspector") and self.act_toggle_inspector is not None:
            self.act_toggle_inspector.setChecked(self.inspector_visible)

    def toggle_inspector(self) -> None:
        self.set_inspector_visible(not self.inspector_visible)
        self._save_preferences()

    def _show_specific_dock(self, dock: Any) -> None:
        if dock is None:
            return
        if not self.inspector_visible:
            self.set_inspector_visible(True)
        if hasattr(dock, "setVisible"):
            dock.setVisible(True)
        if hasattr(dock, "raise_"):
            dock.raise_()
        self._save_preferences()

    def _on_binder_filter_changed(self, query: str) -> None:
        if hasattr(self, "binder") and hasattr(self.binder, "filter_items"):
            self.binder.filter_items(query)

    def _on_binder_structure_changed(self) -> None:
        self._update_breadcrumb()
        self.refresh_binder_collections()
        self._refresh_split_editor_docs()
        if self.project:
            self.setWindowTitle(f"Multi-Writer — {self.project.title}")
        self._refresh_assistant_project_index()

    # ------------------------------------------------------------------
    # v1.3.0 Parity Features: Dual Split Editor, Smart Collections,
    # Knowledge Graph, Chronology, Word Frequency, Review Comments,
    # Readability Linter, Deadline Scheduler & Rolling Auto-Versioning
    # ------------------------------------------------------------------

    def toggle_split_editor(
        self,
        enabled: Optional[bool] = None,
        doc_id: Optional[str] = None,
        *,
        persist: bool = True,
    ) -> bool:
        """Toggle side-by-side Dual Split Editor pane cleanly (headless & Qt6 safe)."""
        target_state = (not self.is_split_editor_enabled) if enabled is None else bool(enabled)
        self.is_split_editor_enabled = target_state
        pane = getattr(self, "split_editor_pane", None)
        if pane is not None:
            pane.setVisible(self.is_split_editor_enabled)
            if self.is_split_editor_enabled:
                self._refresh_split_editor_docs(selected_id=doc_id)
                self._load_split_editor_content()
                splitter = getattr(self, "editor_split_splitter", None)
                if splitter is not None and hasattr(splitter, "setSizes"):
                    splitter.setSizes([600, 500])
        if hasattr(self, "act_split_editor") and self.act_split_editor is not None:
            self.act_split_editor.setChecked(self.is_split_editor_enabled)
        if hasattr(self, "act_tb_split") and self.act_tb_split is not None:
            self.act_tb_split.setChecked(self.is_split_editor_enabled)
        if persist:
            self._save_preferences()
        return self.is_split_editor_enabled

    def _refresh_split_editor_docs(self, selected_id: Optional[str] = None) -> None:
        pane = getattr(self, "split_editor_pane", None)
        if pane is None:
            return
        pane.populate_documents(self.project, selected_id=selected_id or self.split_doc_id)

    def _load_split_editor_content(self) -> None:
        pane = getattr(self, "split_editor_pane", None)
        if pane is None or not self.project:
            return
        sel = pane.selected_doc_id()
        self.split_doc_id = sel
        self._split_syncing = True
        try:
            if sel == DualSplitEditorPane.SYNC_ACTIVE_SENTINEL or sel == self.active_doc_id:
                pane.set_text(self._get_active_document_text(self.active_doc_id))
            elif sel in self.project.items:
                pane.set_text(self.project.get_text(sel) or "")
            else:
                pane.set_text("")
        finally:
            self._split_syncing = False

    def set_split_editor_document(self, doc_id: Optional[str]) -> bool:
        """Select a Binder document (or None for active-doc sync) in the Dual Split pane."""
        pane = getattr(self, "split_editor_pane", None)
        if pane is None:
            return False
        target = doc_id or DualSplitEditorPane.SYNC_ACTIVE_SENTINEL
        self._refresh_split_editor_docs(selected_id=target)
        idx = pane.cb_doc.findData(target)
        if idx < 0:
            return False
        pane.cb_doc.setCurrentIndex(idx)
        self._load_split_editor_content()
        return True

    def _on_split_doc_selected(self, doc_id: str) -> None:
        self.split_doc_id = doc_id
        self._load_split_editor_content()

    def _sync_primary_to_split(self, text: str) -> None:
        if not self.is_split_editor_enabled or self._split_syncing:
            return
        pane = getattr(self, "split_editor_pane", None)
        if pane is None:
            return
        sel = pane.selected_doc_id()
        if sel == DualSplitEditorPane.SYNC_ACTIVE_SENTINEL or sel == self.active_doc_id:
            self._split_syncing = True
            try:
                pane.set_text(text)
            finally:
                self._split_syncing = False

    def _on_split_editor_text_changed(self) -> None:
        if self._split_syncing or self._syncing_document_views or not self.project:
            return
        pane = getattr(self, "split_editor_pane", None)
        if pane is None:
            return
        new_text = pane.get_text()
        sel = pane.selected_doc_id()
        self._split_syncing = True
        try:
            if sel == DualSplitEditorPane.SYNC_ACTIVE_SENTINEL or sel == self.active_doc_id:
                if self.active_doc_id:
                    self._doc_editor_modes[self.active_doc_id] = (
                        "latex" if self._is_latex_document(new_text) else "markdown"
                    )
                    self.sync_all_document_views(source="split", text=new_text, doc_id=self.active_doc_id)
                    self._pending_save_doc_id = self.active_doc_id
                    self._pending_save_text = new_text
                    if hasattr(self, "save_debounce_timer") and self.save_debounce_timer is not None:
                        self.save_debounce_timer.start(800)
                    self._mark_modified()
            elif sel in self.project.items:
                self.project.save_text(sel, new_text, author=self.get_active_author())
                scriv = getattr(self, "scrivenings_tab", None)
                if scriv is not None and hasattr(scriv, "update_scene_content"):
                    scriv.update_scene_content(sel, self._document_to_markdown(new_text))
                self._mark_modified()
        finally:
            self._split_syncing = False

    def _save_split_editor_pane(self) -> bool:
        pane = getattr(self, "split_editor_pane", None)
        if pane is None or not self.project:
            return False
        sel = pane.selected_doc_id()
        text = pane.get_text()
        if sel == DualSplitEditorPane.SYNC_ACTIVE_SENTINEL or sel == self.active_doc_id:
            if self.active_doc_id:
                self.project.save_text(self.active_doc_id, text, author=self.get_active_author())
                self.save_project()
                return True
            return False
        if sel in self.project.items:
            self.project.save_text(sel, text, author=self.get_active_author())
            self.project.save()
            self.update_session_goal_chip()
            return True
        return False

    def get_split_editor_text(self) -> str:
        pane = getattr(self, "split_editor_pane", None)
        return pane.get_text() if pane is not None else ""

    def set_split_editor_text(self, text: str) -> None:
        pane = getattr(self, "split_editor_pane", None)
        if pane is not None:
            pane.editor.setPlainText(str(text or ""))

    def refresh_binder_collections(self) -> Dict[str, Dict[str, Any]]:
        """Populate Binder Smart/Static Collections combo box from `BinderTreeWidget.list_collections()`."""
        combo = getattr(self, "binder_collection_combo", None)
        binder = getattr(self, "binder", None)
        if binder is None or not hasattr(binder, "list_collections"):
            return {}
        collections = binder.list_collections()
        if combo is None:
            return collections
        prev_rule = combo.currentData() if combo.count() > 0 else "all"
        combo.blockSignals(True)
        try:
            combo.clear()
            for name, meta in collections.items():
                rule = meta.get("rule") if meta.get("type") == "smart" else f"collection:{name}"
                prefix = "🗂 " if meta.get("builtin") else "★ "
                combo.addItem(f"{prefix}{name}", rule)
            idx = combo.findData(prev_rule)
            combo.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            combo.blockSignals(False)
        return collections

    def _on_binder_collection_changed(self, *_args) -> None:
        combo = getattr(self, "binder_collection_combo", None)
        binder = getattr(self, "binder", None)
        if combo is None or binder is None or not hasattr(binder, "filter_by_collection"):
            return
        rule = combo.currentData()
        if rule:
            binder.filter_by_collection(str(rule))

    def select_binder_collection(self, rule_or_name: str) -> List[str]:
        """Select a Binder Smart/Static Collection by rule or name and return matching item IDs."""
        binder = getattr(self, "binder", None)
        if binder is None or not hasattr(binder, "filter_by_collection"):
            return []
        combo = getattr(self, "binder_collection_combo", None)
        if combo is not None:
            idx = combo.findData(rule_or_name)
            if idx < 0:
                idx = combo.findData(f"collection:{rule_or_name}")
            if idx >= 0:
                combo.blockSignals(True)
                try:
                    combo.setCurrentIndex(idx)
                finally:
                    combo.blockSignals(False)
        return binder.filter_by_collection(rule_or_name)

    def get_knowledge_graph_engine(self) -> Optional[KnowledgeGraphEngine]:
        if not self.project:
            return None
        return KnowledgeGraphEngine(self.project, ref_manager=self.ref_manager)

    def show_knowledge_graph_dialog(
        self,
        mode: str = "graph",
        *,
        exec_dialog: bool = True,
    ) -> Optional[KnowledgeGraphDialog]:
        if not self.project:
            return None
        self._flush_pending_doc_write()
        dlg = KnowledgeGraphDialog(
            self.project,
            ref_manager=self.ref_manager,
            initial_mode=mode,
            dark=self.is_dark_theme,
            parent=self,
        )
        if exec_dialog:
            dlg.exec()
        return dlg

    def get_chronology_engine(self) -> Optional[ChronologyEngine]:
        if not self.project:
            return None
        return ChronologyEngine(self.project)

    def show_chronology_dialog(self, *, exec_dialog: bool = True) -> Optional[ChronologyTimelineDialog]:
        if not self.project:
            return None
        dlg = ChronologyTimelineDialog(self.project, dark=self.is_dark_theme, parent=self)
        if exec_dialog:
            dlg.exec()
        return dlg

    def analyze_word_frequencies(self, top_n: int = 30) -> Dict[str, Any]:
        if not self.project:
            return {}
        self._flush_pending_doc_write()
        return WordFrequencyAnalyzer.analyze_project_frequencies(self.project, top_n=top_n)

    def show_word_frequency_dialog(self, *, exec_dialog: bool = True) -> Optional[WordFrequencyDialog]:
        if not self.project:
            return None
        self._flush_pending_doc_write()
        dlg = WordFrequencyDialog(self.project, dark=self.is_dark_theme, parent=self)
        if exec_dialog:
            dlg.exec()
        return dlg

    def get_review_manager(self) -> Optional[ReviewManager]:
        if not self.project:
            return None
        return ReviewManager(self.project.root_dir)

    def show_review_comments_dialog(
        self,
        doc_id: Optional[str] = None,
        *,
        exec_dialog: bool = True,
    ) -> Optional[ReviewCommentsDialog]:
        if not self.project:
            return None
        target_doc = doc_id if doc_id is not None else self.active_doc_id
        dlg = ReviewCommentsDialog(
            self.project,
            doc_id=target_doc,
            dark=self.is_dark_theme,
            default_author=self.get_active_author(),
            parent=self,
        )
        if exec_dialog:
            dlg.exec()
        return dlg

    def run_readability_lint(
        self,
        text: Optional[str] = None,
        spelling_standard: Optional[str] = None,
    ) -> Dict[str, Any]:
        target_text = self._get_active_document_text() if text is None else str(text)
        linter = ReadabilityStyleLinter(
            project_root=self.project.root_dir if self.project else None
        )
        return linter.analyze_text(target_text, spelling_standard=spelling_standard)

    def show_readability_linter_dialog(
        self,
        text: Optional[str] = None,
        *,
        exec_dialog: bool = True,
    ) -> Optional[ReadabilityLinterDialog]:
        target_text = self._get_active_document_text() if text is None else str(text)
        dlg = ReadabilityLinterDialog(self.project, text=target_text, dark=self.is_dark_theme, parent=self)
        if exec_dialog:
            dlg.exec()
        return dlg

    def update_deadline_pace_chip(self, plan: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Update status-bar daily writing pace & streak chip from WritingLogTracker."""
        tracker = self.writing_log_tracker
        if tracker is None and self.project is not None:
            tracker = WritingLogTracker(self.project.root_dir)
            self.writing_log_tracker = tracker

        avg_pace = tracker.get_average_daily_pace(active_days_only=True) if tracker else 0.0
        streak = tracker.get_streak() if tracker else 0
        quota_str = ""
        if isinstance(plan, dict) and plan.get("words_per_writing_day") is not None:
            quota_str = f" • {int(plan['words_per_writing_day']):,}/d quota"
        elif self.deadline_iso and self.project and tracker:
            try:
                plan = self.calculate_deadline_plan()
                if plan:
                    quota_str = f" • {int(plan['words_per_writing_day']):,}/d quota"
            except Exception:
                plan = None

        chip = getattr(self, "pace_chip", None)
        if chip is not None:
            chip.setText(f"Pace: {avg_pace:,.0f} w/day · {streak}d streak{quota_str}")
            if hasattr(chip, "setStyleSheet"):
                t = get_theme_tokens(self.is_dark_theme, mode=self.theme_mode)
                color = t["success"] if (isinstance(plan, dict) and plan.get("on_track")) else t["text_muted"]
                chip.setStyleSheet(f"color: {color}; font-weight: 500; padding: 0 10px;")

        return {
            "average_daily_pace": avg_pace,
            "streak_days": streak,
            "plan": plan,
        }

    def calculate_deadline_plan(
        self,
        target_words: Optional[int] = None,
        deadline_iso: Optional[str] = None,
        writing_days_per_week: Optional[int] = None,
        today_iso: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not self.project:
            return {}
        if self.writing_log_tracker is None:
            self.writing_log_tracker = WritingLogTracker(self.project.root_dir)
        cur_w = self._compute_live_manuscript_words()
        tgt_w = int(target_words) if target_words is not None else max(
            1000, int(getattr(self.project, "target_word_count", 50000) or 50000)
        )
        eff_deadline = (deadline_iso or self.deadline_iso or (date.today() + timedelta(days=30)).isoformat()).strip()
        eff_wdpw = int(writing_days_per_week) if writing_days_per_week is not None else int(self.writing_days_per_week)
        return self.writing_log_tracker.calculate_deadline_plan(
            current_words=cur_w,
            target_words=tgt_w,
            deadline_iso=eff_deadline,
            writing_days_per_week=eff_wdpw,
            today_iso=today_iso,
        )

    def _on_deadline_updated(self, deadline_iso: str, wdpw: int, plan: Dict[str, Any]) -> None:
        self.deadline_iso = str(deadline_iso or "")
        self.writing_days_per_week = max(1, min(7, int(wdpw)))
        self.update_deadline_pace_chip(plan=plan)
        self._save_preferences()

    def show_deadline_scheduler_dialog(self, *, exec_dialog: bool = True) -> Optional[DeadlineSchedulerDialog]:
        if not self.project:
            return None
        if self.writing_log_tracker is None:
            self.writing_log_tracker = WritingLogTracker(self.project.root_dir)
        dlg = DeadlineSchedulerDialog(
            self.project,
            tracker=self.writing_log_tracker,
            deadline_iso=self.deadline_iso,
            writing_days_per_week=self.writing_days_per_week,
            on_updated=self._on_deadline_updated,
            dark=self.is_dark_theme,
            parent=self,
        )
        if exec_dialog:
            dlg.exec()
        return dlg

    def get_active_author(self) -> str:
        """Returns the active author/reviewer name (QSettings override -> project.author -> 'Author')."""
        # Attribution precedence: persisted user preference -> project metadata -> generic fallback
        explicit = (getattr(self, "_active_author", "") or "").strip()
        if explicit:
            return explicit
        proj_author = (getattr(self.project, "author", "") or "").strip() if self.project else ""
        if proj_author:
            return proj_author
        return "Author"

    def set_active_author(self, name: str, *, persist: bool = True) -> str:
        """Sets the active author/reviewer name for edits, snapshots, comments & track changes."""
        self._active_author = str(name or "").strip()
        if persist:
            self._save_preferences()
        return self.get_active_author()

    def prompt_active_author(self) -> Optional[str]:
        """Prompt the user to set the active co-author / supervisor / reviewer attribution name."""
        name, ok = QInputDialog.getText(
            self,
            "Set Active Author / Reviewer Name",
            "Author / Reviewer name recorded on edits, snapshots, comments, and tracked changes:",
            text=self.get_active_author(),
        )
        if ok:
            return self.set_active_author(name)
        return None

    def set_auto_version_enabled(self, enabled: bool, *, persist: bool = True) -> bool:
        """Enable or disable automatic 5-minute + on-save rolling content-deduplicated snapshots."""
        self.auto_version_enabled = bool(enabled)
        if hasattr(self, "act_auto_version") and self.act_auto_version is not None:
            self.act_auto_version.setChecked(self.auto_version_enabled)
        tmr = getattr(self, "auto_version_timer", None)
        if tmr is not None:
            if self.auto_version_enabled:
                tmr.start(self.auto_version_interval_ms)
            else:
                tmr.stop()
        if persist:
            self._save_preferences()
        return self.auto_version_enabled

    def _capture_auto_version(self, reason: str = "Auto-version (interval)") -> Optional[str]:
        """
        Captures a SHA-256 content-deduplicated rolling snapshot (last 30 retained via
        `project.take_snapshot`) for the active document when `auto_version_enabled` is True.
        """
        if not self.auto_version_enabled or not self.project or not self.active_doc_id:
            return None
        if self.active_doc_id not in self.project.items:
            return None
        item = self.project.items[self.active_doc_id]
        if getattr(item, "type", "") in ("folder", "trash"):
            return None

        # Ensure latest pending edits are flushed to disk before hashing/snapshotting
        if self._pending_save_doc_id == self.active_doc_id:
            self._flush_pending_doc_write()

        try:
            snap_id = self.project.take_snapshot(
                self.active_doc_id,
                note=reason,
                author=self.get_active_author(),
            )
        except Exception:
            return None

        if self.inspector_visible and hasattr(self, "inspector") and self.inspector is not None:
            if hasattr(self.inspector, "load_item"):
                self.inspector.load_item(self.project, self.active_doc_id)
        return snap_id

    def _build_doc_breadcrumb_segments(self) -> List[str]:
        if not self.project:
            return ["Multi-Writer"]
        segments = [self.project.title or "Manuscript"]
        if self.active_doc_id and self.active_doc_id in self.project.items:
            chain: List[str] = []
            seen = set()
            curr_id: Optional[str] = self.active_doc_id
            while curr_id and curr_id in self.project.items and curr_id not in seen:
                seen.add(curr_id)
                item = self.project.items[curr_id]
                chain.append(item.title)
                curr_id = item.parent_id
            segments.extend(reversed(chain))
        return segments

    def _update_breadcrumb(self) -> None:
        if hasattr(self, "binder_title_lbl") and self.binder_title_lbl is not None and self.project:
            self.binder_title_lbl.setText((self.project.title or "PROJECT BINDER").upper())

        if hasattr(self, "breadcrumb_path_lbl") and self.breadcrumb_path_lbl is not None:
            self.breadcrumb_path_lbl.setText("  ›  ".join(self._build_doc_breadcrumb_segments()))

        if hasattr(self, "breadcrumb_mode_pill") and self.breadcrumb_mode_pill is not None:
            mode_label = "Markdown"
            if hasattr(self, "tabs") and hasattr(self.tabs, "currentIndex") and hasattr(self.tabs, "tabText"):
                idx = self.tabs.currentIndex()
                if idx >= 0:
                    mode_label = self.tabs.tabText(idx) or mode_label
            self.breadcrumb_mode_pill.setText(mode_label)

    def open_project_folder(self) -> None:
        """Open the active project root directory in the OS file explorer."""
        if not self.project or not os.path.isdir(self.project.root_dir):
            return
        if PYQT_AVAILABLE:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.project.root_dir))

    # ------------------------------------------------------------------
    # Menus
    # ------------------------------------------------------------------

    def _create_menus(self):
        mb = self.menuBar()

        # --- &File Menu (Clean, Grouped Submenus) ---
        menu_file = mb.addMenu("&File")

        act_new_novel = QAction("New Novel Project...", self)
        act_new_novel.triggered.connect(lambda: self._prompt_new_project("novel"))
        menu_file.addAction(act_new_novel)

        act_new_acad = QAction("New Academic / Thesis Project...", self)
        act_new_acad.triggered.connect(lambda: self._prompt_new_project("academic"))
        menu_file.addAction(act_new_acad)

        act_open = QAction("Open Project...", self)
        act_open.setShortcut(QKeySequence.StandardKey.Open)
        act_open.triggered.connect(self._prompt_open_project)
        menu_file.addAction(act_open)

        self.recent_projects_menu = menu_file.addMenu("Recent Projects")
        self._rebuild_recent_projects_menu()

        act_open_folder = QAction("Open Project Folder", self)
        act_open_folder.triggered.connect(self.open_project_folder)
        menu_file.addAction(act_open_folder)

        act_save = QAction("Save Project", self)
        act_save.setShortcut(QKeySequence.StandardKey.Save)
        act_save.triggered.connect(lambda: self.save_project())
        menu_file.addAction(act_save)

        self.act_auto_version = QAction("Auto-Version Snapshots (Every 5 min & Save)", self)
        self.act_auto_version.setCheckable(True)
        self.act_auto_version.setChecked(self.auto_version_enabled)
        self.act_auto_version.triggered.connect(lambda checked=False: self.set_auto_version_enabled(checked))
        menu_file.addAction(self.act_auto_version)

        self.act_set_active_author = QAction("Set Active Author / Reviewer Name...", self)
        self.act_set_active_author.triggered.connect(self.prompt_active_author)
        menu_file.addAction(self.act_set_active_author)

        act_compile = QAction("Compile & Dual-Engine Export...", self)
        act_compile.setShortcut(QKeySequence("Ctrl+Shift+E"))
        act_compile.triggered.connect(self.show_compile_dialog)
        menu_file.addAction(act_compile)

        menu_file.addSeparator()

        # Import submenu
        menu_import = menu_file.addMenu("Import")

        act_import_overleaf = QAction("Overleaf Project (.zip)...", self)
        act_import_overleaf.triggered.connect(self._import_overleaf_zip)
        menu_import.addAction(act_import_overleaf)

        act_import_latex = QAction("LaTeX Document (.tex)...", self)
        act_import_latex.triggered.connect(self._import_latex_doc)
        menu_import.addAction(act_import_latex)

        act_import_refs = QAction("Reference Library (Zotero / Mendeley)...", self)
        act_import_refs.triggered.connect(self._import_reference_library)
        menu_import.addAction(act_import_refs)

        act_import_ywriter = QAction("yWriter Project (.yw7, .yw8)...", self)
        act_import_ywriter.triggered.connect(self._import_ywriter_project)
        menu_import.addAction(act_import_ywriter)

        act_open_dataset = QAction("Dataset (Excel, CSV, TSV)...", self)
        act_open_dataset.triggered.connect(self._open_dataset_file)
        menu_import.addAction(act_open_dataset)

        # Export submenu
        menu_export = menu_file.addMenu("Export")

        act_export_docx = QAction("Word Document (.docx)...", self)
        act_export_docx.triggered.connect(self._export_docx)
        menu_export.addAction(act_export_docx)

        act_export_overleaf = QAction("Overleaf Package (.zip)...", self)
        act_export_overleaf.triggered.connect(self._export_overleaf_zip)
        menu_export.addAction(act_export_overleaf)

        act_export_overleaf_docx = QAction("Compile Overleaf (.zip/.tex) to Word (.docx)...", self)
        act_export_overleaf_docx.triggered.connect(self._export_overleaf_to_docx)
        menu_export.addAction(act_export_overleaf_docx)

        act_export_latex = QAction("LaTeX Document (.tex)...", self)
        act_export_latex.triggered.connect(self._export_latex)
        menu_export.addAction(act_export_latex)

        act_export_md = QAction("Markdown Document (.md)...", self)
        act_export_md.triggered.connect(self._export_markdown)
        menu_export.addAction(act_export_md)

        act_export_ywriter = QAction("yWriter Project (.yw7)...", self)
        act_export_ywriter.triggered.connect(self._export_ywriter_project)
        menu_export.addAction(act_export_ywriter)

        # Encrypted Vault & Air-Gap Security submenu
        menu_vault = menu_file.addMenu("Encrypted Vault & Security")

        act_export_vault = QAction("Export to Encrypted Vault (.mwvault)...", self)
        act_export_vault.triggered.connect(self._export_encrypted_vault)
        menu_vault.addAction(act_export_vault)

        act_import_vault = QAction("Open Encrypted Vault (.mwvault)...", self)
        act_import_vault.triggered.connect(self._import_encrypted_vault)
        menu_vault.addAction(act_import_vault)

        menu_vault.addSeparator()

        self.act_strict_airgap = QAction("Strict Air-Gap Lock (Block All External Network)", self)
        self.act_strict_airgap.setCheckable(True)
        self.act_strict_airgap.setChecked(self.strict_airgap_enabled)
        self.act_strict_airgap.triggered.connect(
            lambda checked=False: self.set_strict_airgap_enabled(checked, persist=True)
        )
        menu_vault.addAction(self.act_strict_airgap)

        menu_file.addSeparator()

        act_quit = QAction("Exit", self)
        act_quit.setShortcut(QKeySequence.StandardKey.Quit)
        act_quit.triggered.connect(self.close)
        menu_file.addAction(act_quit)

        # --- &Edit Menu ---
        menu_edit = mb.addMenu("&Edit")

        act_undo = QAction("Undo", self)
        act_undo.setShortcut(QKeySequence("Ctrl+Z"))
        act_undo.triggered.connect(lambda: self._dispatch_edit_action("undo"))
        menu_edit.addAction(act_undo)

        act_redo = QAction("Redo", self)
        act_redo.setShortcut(QKeySequence("Ctrl+Y"))
        act_redo.triggered.connect(lambda: self._dispatch_edit_action("redo"))
        menu_edit.addAction(act_redo)

        menu_edit.addSeparator()

        act_cut = QAction("Cut", self)
        act_cut.setShortcut(QKeySequence("Ctrl+X"))
        act_cut.triggered.connect(lambda: self._dispatch_edit_action("cut"))
        menu_edit.addAction(act_cut)

        act_copy = QAction("Copy", self)
        act_copy.setShortcut(QKeySequence("Ctrl+C"))
        act_copy.triggered.connect(lambda: self._dispatch_edit_action("copy"))
        menu_edit.addAction(act_copy)

        act_paste = QAction("Paste", self)
        act_paste.setShortcut(QKeySequence("Ctrl+V"))
        act_paste.triggered.connect(lambda: self._dispatch_edit_action("paste"))
        menu_edit.addAction(act_paste)

        act_select_all = QAction("Select All", self)
        act_select_all.setShortcut(QKeySequence("Ctrl+A"))
        act_select_all.triggered.connect(lambda: self._dispatch_edit_action("select_all"))
        menu_edit.addAction(act_select_all)

        menu_edit.addSeparator()

        act_find = QAction("Find...", self)
        act_find.setShortcut(QKeySequence("Ctrl+F"))
        act_find.triggered.connect(lambda: self.open_find_in_active_editor(show_replace=False))
        menu_edit.addAction(act_find)

        act_replace = QAction("Find & Replace...", self)
        act_replace.setShortcut(QKeySequence("Ctrl+H"))
        act_replace.triggered.connect(lambda: self.open_find_in_active_editor(show_replace=True))
        menu_edit.addAction(act_replace)

        act_proj_search = QAction("Project-Wide Search & Replace...", self)
        act_proj_search.setShortcut(QKeySequence("Ctrl+Shift+F"))
        act_proj_search.triggered.connect(self.show_project_search)
        menu_edit.addAction(act_proj_search)

        menu_edit.addSeparator()

        act_cite = QAction("Insert Citation...", self)
        act_cite.setShortcut(QKeySequence("Ctrl+Shift+C"))
        act_cite.triggered.connect(self.show_citation_picker)
        menu_edit.addAction(act_cite)

        act_snap = QAction("Take Document Snapshot...", self)
        act_snap.setShortcut(QKeySequence("Ctrl+Shift+S"))
        act_snap.triggered.connect(self._take_quick_snapshot)
        menu_edit.addAction(act_snap)

        # --- &View Menu ---
        menu_view = mb.addMenu("&View")

        self.act_command_palette = QAction("Command Palette...", self)
        self.act_command_palette.setShortcut(QKeySequence("Ctrl+K"))
        self.act_command_palette.triggered.connect(self.show_command_palette)
        menu_view.addAction(self.act_command_palette)

        self.act_minimalist_mode = QAction("Minimalist Chrome", self)
        self.act_minimalist_mode.setCheckable(True)
        self.act_minimalist_mode.setChecked(self.minimalist_mode)
        self.act_minimalist_mode.setShortcut(QKeySequence("Ctrl+Shift+M"))
        self.act_minimalist_mode.triggered.connect(
            lambda checked=False: self.set_minimalist_mode(checked, persist=True)
        )
        menu_view.addAction(self.act_minimalist_mode)

        menu_view.addSeparator()

        for idx, (ws_key, ws_label, _glyph, _tip) in enumerate(self.WORKSPACES, start=1):
            act_ws = QAction(f"Workspace: {ws_label}", self)
            act_ws.setShortcut(QKeySequence(f"Ctrl+{idx}"))
            act_ws.triggered.connect(lambda _c=False, k=ws_key: self.set_workspace(k))
            menu_view.addAction(act_ws)

        menu_view.addSeparator()

        self.act_toggle_binder = QAction("Toggle Project Binder", self)
        self.act_toggle_binder.setCheckable(True)
        self.act_toggle_binder.setChecked(self.binder_visible)
        self.act_toggle_binder.setShortcut(QKeySequence("Ctrl+B"))
        self.act_toggle_binder.triggered.connect(self.toggle_binder)
        menu_view.addAction(self.act_toggle_binder)

        self.act_toggle_inspector = QAction("Toggle Right Side Panel", self)
        self.act_toggle_inspector.setCheckable(True)
        self.act_toggle_inspector.setChecked(self.inspector_visible)
        self.act_toggle_inspector.setShortcut(QKeySequence("Ctrl+Shift+I"))
        self.act_toggle_inspector.triggered.connect(self.toggle_inspector)
        menu_view.addAction(self.act_toggle_inspector)

        self.act_split_editor = QAction("Split Editor Side-by-Side", self)
        self.act_split_editor.setCheckable(True)
        self.act_split_editor.setChecked(self.is_split_editor_enabled)
        self.act_split_editor.setShortcut(QKeySequence("Ctrl+\\"))
        self.act_split_editor.triggered.connect(lambda checked=False: self.toggle_split_editor(checked))
        menu_view.addAction(self.act_split_editor)

        menu_panels = menu_view.addMenu("Panels")
        for panel_label, dock_attr in (
            ("Inspector", "inspector"),
            ("Entity Tracker", "context_dock"),
            ("AI Assistant", "assistant_dock"),
            ("Figures & Tables Shelf", "asset_shelf"),
        ):
            act_panel = QAction(panel_label, self)
            act_panel.triggered.connect(
                lambda _c=False, a=dock_attr: self._show_specific_dock(getattr(self, a, None))
            )
            menu_panels.addAction(act_panel)

        menu_view.addSeparator()

        act_zoom_in = QAction("Zoom In", self)
        act_zoom_in.setShortcut(QKeySequence("Ctrl+="))
        act_zoom_in.triggered.connect(self.zoom_in)
        menu_view.addAction(act_zoom_in)

        act_zoom_out = QAction("Zoom Out", self)
        act_zoom_out.setShortcut(QKeySequence("Ctrl+-"))
        act_zoom_out.triggered.connect(self.zoom_out)
        menu_view.addAction(act_zoom_out)

        act_zoom_reset = QAction("Reset Zoom", self)
        act_zoom_reset.setShortcut(QKeySequence("Ctrl+0"))
        act_zoom_reset.triggered.connect(self.zoom_reset)
        menu_view.addAction(act_zoom_reset)

        menu_view.addSeparator()

        act_focus = QAction("Distraction-Free Focus Mode", self)
        act_focus.setShortcut(QKeySequence("F11"))
        act_focus.triggered.connect(self.toggle_focus_mode)
        menu_view.addAction(act_focus)

        self.act_typewriter_mode = QAction("Typewriter Scrolling", self)
        self.act_typewriter_mode.setCheckable(True)
        self.act_typewriter_mode.setChecked(self.is_typewriter_mode)
        self.act_typewriter_mode.setShortcut(QKeySequence("Ctrl+Shift+Y"))
        self.act_typewriter_mode.triggered.connect(self.toggle_typewriter_mode)
        menu_view.addAction(self.act_typewriter_mode)

        menu_appearance = menu_view.addMenu("Appearance")
        self._theme_actions = {}
        for mode_key in THEME_MODES:
            act_mode = QAction(THEME_LABELS[mode_key], self)
            act_mode.setCheckable(True)
            act_mode.setChecked(self.theme_mode == mode_key)
            act_mode.triggered.connect(lambda _c=False, m=mode_key: self.set_theme_mode(m))
            menu_appearance.addAction(act_mode)
            self._theme_actions[mode_key] = act_mode

        act_toggle_theme = QAction("Toggle Dark / Light Theme", self)
        act_toggle_theme.setShortcut(QKeySequence("Ctrl+Shift+T"))
        act_toggle_theme.triggered.connect(self.toggle_theme)
        menu_view.addAction(act_toggle_theme)

        # --- &Plan Menu (v1.3.0 Narrative & Visual Structuring Suite) ---
        menu_plan = mb.addMenu("&Plan")

        act_plan_kg = QAction("Knowledge Graph & Visual Canvas...", self)
        act_plan_kg.triggered.connect(lambda: self.show_knowledge_graph_dialog(mode="graph"))
        menu_plan.addAction(act_plan_kg)

        act_plan_canvas = QAction("Visual Canvas Board...", self)
        act_plan_canvas.triggered.connect(lambda: self.show_knowledge_graph_dialog(mode="canvas"))
        menu_plan.addAction(act_plan_canvas)

        act_plan_chrono = QAction("Aeon Chronology Timeline & Paradox Checker...", self)
        act_plan_chrono.triggered.connect(lambda: self.show_chronology_dialog())
        menu_plan.addAction(act_plan_chrono)

        act_plan_snow = QAction("Snowflake Structuring Wizard...", self)
        act_plan_snow.triggered.connect(self.show_snowflake_wizard)
        menu_plan.addAction(act_plan_snow)

        menu_plan.addSeparator()

        menu_collections = menu_plan.addMenu("Binder Smart Collections")
        for col_label, col_rule in BinderTreeWidget.BUILTIN_COLLECTIONS:
            act_col = QAction(col_label, self)
            act_col.triggered.connect(lambda _c=False, r=col_rule: self.select_binder_collection(r))
            menu_collections.addAction(act_col)

        # --- &Review Menu (v1.3.0 Editorial & Readability Suite) ---
        menu_review = mb.addMenu("&Review")

        act_rev_comments = QAction("Margin Comments & Track Changes...", self)
        act_rev_comments.triggered.connect(lambda: self.show_review_comments_dialog())
        menu_review.addAction(act_rev_comments)

        act_rev_readability = QAction("Hemingway / Vale Readability & Style Linter...", self)
        act_rev_readability.triggered.connect(lambda: self.show_readability_linter_dialog())
        menu_review.addAction(act_rev_readability)

        act_rev_freq = QAction("Manuskript Word-Frequency Heatmap...", self)
        act_rev_freq.triggered.connect(lambda: self.show_word_frequency_dialog())
        menu_review.addAction(act_rev_freq)

        act_rev_grammar = QAction("Offline Grammar Check", self)
        act_rev_grammar.triggered.connect(self._check_grammar)
        menu_review.addAction(act_rev_grammar)

        # --- &Tools Menu ---
        menu_tools = mb.addMenu("&Tools")

        act_grammar = QAction("Offline Grammar Check", self)
        act_grammar.triggered.connect(self._check_grammar)
        menu_tools.addAction(act_grammar)

        act_readability = QAction("Hemingway / Vale Readability & Style Linter...", self)
        act_readability.triggered.connect(lambda: self.show_readability_linter_dialog())
        menu_tools.addAction(act_readability)

        act_word_freq = QAction("Manuskript Word-Frequency Heatmap...", self)
        act_word_freq.triggered.connect(lambda: self.show_word_frequency_dialog())
        menu_tools.addAction(act_word_freq)

        act_comments = QAction("Margin Comments & Track Changes...", self)
        act_comments.triggered.connect(lambda: self.show_review_comments_dialog())
        menu_tools.addAction(act_comments)

        act_kg = QAction("Knowledge Graph & Visual Canvas...", self)
        act_kg.triggered.connect(lambda: self.show_knowledge_graph_dialog(mode="graph"))
        menu_tools.addAction(act_kg)

        act_chrono = QAction("Aeon Chronology Timeline & Paradox Checker...", self)
        act_chrono.triggered.connect(lambda: self.show_chronology_dialog())
        menu_tools.addAction(act_chrono)

        menu_tools.addSeparator()

        act_ai_review = QAction("Offline AI Manuscript Review...", self)
        act_ai_review.triggered.connect(self._request_ai_review)
        menu_tools.addAction(act_ai_review)

        act_snowflake = QAction("Snowflake Structuring Wizard...", self)
        act_snowflake.triggered.connect(self.show_snowflake_wizard)
        menu_tools.addAction(act_snowflake)

        menu_tools.addSeparator()

        act_word_count = QAction("Word Count & Target Progress...", self)
        act_word_count.triggered.connect(self.show_word_count_dialog)
        menu_tools.addAction(act_word_count)

        act_session_goal = QAction("Set Session Word Goal...", self)
        act_session_goal.triggered.connect(self.prompt_session_word_goal)
        menu_tools.addAction(act_session_goal)

        act_deadline = QAction("Deadline Word-Goal Scheduler...", self)
        act_deadline.triggered.connect(lambda: self.show_deadline_scheduler_dialog())
        menu_tools.addAction(act_deadline)

    def _rebuild_recent_projects_menu(self) -> None:
        menu = getattr(self, "recent_projects_menu", None)
        if menu is None:
            return
        menu.clear()
        self.recent_projects = self.sanitize_recent_projects(
            self.recent_projects, max_items=self.MAX_RECENT_PROJECTS
        )
        if not self.recent_projects:
            empty_act = QAction("(No recent projects)", self)
            empty_act.setEnabled(False)
            menu.addAction(empty_act)
            return

        for proj_dir in self.recent_projects:
            label = f"{os.path.basename(proj_dir) or proj_dir} — {proj_dir}"
            act = QAction(label, self)
            act.triggered.connect(lambda _c=False, p=proj_dir: self.open_project(p))
            menu.addAction(act)

    # ------------------------------------------------------------------
    # Editor Actions: Edit Dispatch, Find/Replace, Zoom, Word Count
    # ------------------------------------------------------------------

    def _dispatch_edit_action(self, action_name: str) -> None:
        """Dispatch undo/redo/cut/copy/paste/select_all to focused widget or active editor tab."""
        qt_name = "selectAll" if action_name == "select_all" else action_name
        if PYQT_AVAILABLE:
            focused = QApplication.focusWidget()
            if focused is not None and hasattr(focused, qt_name):
                getattr(focused, qt_name)()
                return

        current = self.tabs.currentWidget() if hasattr(self, "tabs") and hasattr(self.tabs, "currentWidget") else None
        if current is not None:
            if hasattr(current, action_name):
                getattr(current, action_name)()
                return
            inner = getattr(current, "editor", None)
            if inner is not None and hasattr(inner, qt_name):
                getattr(inner, qt_name)()

    def open_find_in_active_editor(self, show_replace: bool = False) -> None:
        """Open the inline Find & Replace bar inside the active editor tab."""
        current = self.tabs.currentWidget() if hasattr(self, "tabs") and hasattr(self.tabs, "currentWidget") else None
        candidates = [current, getattr(self, "editor_tab", None), getattr(self, "latex_editor_tab", None), getattr(self, "docx_tab", None)]
        for widget in candidates:
            if widget is None:
                continue
            if hasattr(widget, "open_find"):
                widget.open_find(show_replace=show_replace)
                return
            bar = getattr(widget, "find_bar", None)
            if bar is not None and hasattr(bar, "open_find"):
                bar.open_find(show_replace=show_replace)
                return

    def _editor_tabs(self) -> List[Any]:
        return [
            getattr(self, name, None)
            for name in ("editor_tab", "latex_editor_tab", "docx_tab")
            if getattr(self, name, None) is not None
        ]

    def _update_zoom_indicator(self) -> None:
        """Refresh the bottom-right status bar zoom percentage button."""
        btn = getattr(self, "btn_zoom_reset", None)
        if btn is not None and hasattr(btn, "setText"):
            pct = max(60, 100 + int(self.editor_zoom_delta) * 10)
            btn.setText(f"{pct}%")

    def _apply_zoom_delta(self, delta: int) -> None:
        steps = abs(delta)
        method = "zoom_in" if delta > 0 else "zoom_out"
        for ed in self._editor_tabs():
            if hasattr(ed, method):
                for _ in range(steps):
                    getattr(ed, method)()
        self._update_zoom_indicator()

    def zoom_in(self) -> None:
        if self.editor_zoom_delta < 14:
            self.editor_zoom_delta += 1
            for ed in self._editor_tabs():
                if hasattr(ed, "zoom_in"):
                    ed.zoom_in()
            self._update_zoom_indicator()
            self._save_preferences()

    def zoom_out(self) -> None:
        if self.editor_zoom_delta > -4:
            self.editor_zoom_delta -= 1
            for ed in self._editor_tabs():
                if hasattr(ed, "zoom_out"):
                    ed.zoom_out()
            self._update_zoom_indicator()
            self._save_preferences()

    def zoom_reset(self) -> None:
        self.editor_zoom_delta = 0
        for ed in self._editor_tabs():
            if hasattr(ed, "zoom_reset"):
                ed.zoom_reset()
        self._update_zoom_indicator()
        self._save_preferences()

    def show_word_count_dialog(self) -> None:
        if not self.project:
            return
        self._flush_pending_doc_write()
        active_text = self._get_active_document_text(self.active_doc_id) if self.active_doc_id else ""
        active_words = len(active_text.split()) if active_text else 0
        active_chars = len(active_text)
        total_words = self.project.get_manuscript_total_words()
        target = max(0, int(getattr(self.project, "target_word_count", 0) or 0))
        pct = (100.0 * total_words / target) if target > 0 else 0.0

        summary = (
            f"Project: {self.project.title}\n\n"
            f"Current Document: {active_words:,} words ({active_chars:,} chars)\n"
            f"Total Manuscript: {total_words:,} words\n"
            f"Target Word Count: {target:,} words ({pct:.1f}%)\n"
            f"Session Goal: +{max(0, total_words - self.session_start_words):,} / {self.session_goal_words:,} words"
        )
        QMessageBox.information(self, "Word Count & Target Progress", summary)

    # ------------------------------------------------------------------
    # Wave 2 Authoring Tools: Search, Compile, Typewriter, Snowflake, Goal
    # ------------------------------------------------------------------

    def show_project_search(self) -> Optional[ProjectSearchDialog]:
        """Launch Project-Wide Search & Replace dialog wired to editor jump & reload."""
        if not self.project:
            return None
        self._flush_pending_doc_write()
        dlg = ProjectSearchDialog(self.project, self)
        dlg.apply_theme(self.is_dark_theme)
        dlg.jump_to_item.connect(self._jump_to_search_hit)
        dlg.project_modified.connect(self._on_project_search_replaced)
        dlg.exec()
        return dlg

    def _jump_to_search_hit(self, item_id: str, line_no: int) -> None:
        self._open_document_by_id(item_id)
        if line_no <= 1:
            return
        active_tab = (
            self.latex_editor_tab
            if self._get_doc_editor_mode(item_id) == "latex"
            else self.editor_tab
        )
        inner_ed = getattr(active_tab, "editor", None)
        if inner_ed is not None and hasattr(inner_ed, "document") and hasattr(inner_ed, "setTextCursor"):
            try:
                block = inner_ed.document().findBlockByLineNumber(max(0, line_no - 1))
                if block.isValid():
                    cursor = inner_ed.textCursor()
                    cursor.setPosition(block.position())
                    inner_ed.setTextCursor(cursor)
                    if hasattr(inner_ed, "centerCursor"):
                        inner_ed.centerCursor()
            except Exception:
                pass

    def _on_project_search_replaced(self) -> None:
        if not self.project:
            return
        if self.active_doc_id and self.active_doc_id in self.project.items:
            fresh = self.project.get_text(self.active_doc_id)
            self._doc_editor_modes[self.active_doc_id] = (
                "latex" if self._is_latex_document(fresh) else "markdown"
            )
            self.sync_all_document_views(source="disk", text=fresh, doc_id=self.active_doc_id, force=True)
            self._docx_dirty_doc_id = None
            self._docx_latest_text.pop(self.active_doc_id, None)
        self.binder.load_project(self.project)
        self._populate_planning_views(force=True)
        self._refresh_scrivenings()
        self.update_session_goal_chip()

    def show_compile_dialog(self) -> Optional[CompileDialog]:
        """Launch multi-format Compile & Dual-Engine Parity Export dialog."""
        if not self.project:
            return None
        self._flush_pending_doc_write()
        if self.active_doc_id:
            self.project.save_text(
                self.active_doc_id,
                self._get_active_document_text(self.active_doc_id),
                author=self.get_active_author(),
            )
        dlg = CompileDialog(self.project, ref_manager=self.ref_manager, parent=self)
        dlg.apply_theme(self.is_dark_theme)
        dlg.exec()
        return dlg

    def set_typewriter_mode(self, enabled: bool, persist: bool = True) -> None:
        """Enable or disable Typewriter Scrolling on Markdown and LaTeX editors."""
        self.is_typewriter_mode = bool(enabled)
        for attr in ("editor_tab", "latex_editor_tab"):
            ed = getattr(self, attr, None)
            if ed is not None and hasattr(ed, "set_typewriter_mode"):
                ed.set_typewriter_mode(self.is_typewriter_mode)
        if hasattr(self, "act_typewriter_mode") and self.act_typewriter_mode is not None:
            self.act_typewriter_mode.setChecked(self.is_typewriter_mode)
        if persist:
            self._save_preferences()

    def toggle_typewriter_mode(self) -> None:
        self.set_typewriter_mode(not self.is_typewriter_mode)

    def apply_snowflake_wizard(self, wizard: SnowflakeWizard) -> None:
        """Sync a SnowflakeWizard blueprint into the active project and refresh all panels."""
        if not self.project or wizard is None:
            return
        wizard.sync_to_project_binder(self.project)
        self.binder.load_project(self.project)
        self._populate_planning_views(force=True)
        if hasattr(self, "chars_tab") and hasattr(self.chars_tab, "load_project"):
            self.chars_tab.load_project(self.project)
        self._refresh_scrivenings()
        self.update_session_goal_chip()
        self._update_breadcrumb()
        self._refresh_assistant_project_index()

    def show_snowflake_wizard(self) -> Optional[SnowflakeWizardDialog]:
        """Launch the Snowflake Structuring Wizard modal dialog."""
        if not self.project:
            return None
        dlg = SnowflakeWizardDialog(self.project, on_synced=self.apply_snowflake_wizard, parent=self)
        dlg.exec()
        return dlg

    def set_session_word_goal(self, goal: int) -> None:
        """Update session writing word goal, refresh status chip, and persist preference."""
        self.session_goal_words = max(50, int(goal))
        self.update_session_goal_chip()
        self._save_preferences()

    def prompt_session_word_goal(self) -> None:
        """Prompt user to customize the current session word-count target."""
        val, ok = QInputDialog.getInt(
            self,
            "Session Word Goal",
            "Target new words for this writing session:",
            int(self.session_goal_words),
            50,
            100000,
            50,
        )
        if ok:
            self.set_session_word_goal(val)

    def _compute_live_manuscript_words(self) -> int:
        """Compute total manuscript word count including any pending unsaved buffer edit."""
        if not self.project:
            return 0
        total = self.project.get_manuscript_total_words()
        if (
            self._pending_save_doc_id
            and self._pending_save_text is not None
            and self._pending_save_doc_id in self.project.items
            and self.project.items[self._pending_save_doc_id].type == "text"
        ):
            disk_words = len((self.project.get_text(self._pending_save_doc_id) or "").split())
            live_words = len(self._pending_save_text.split())
            total = max(0, total - disk_words + live_words)
        return total

    def update_session_goal_chip(self, current_total_words: Optional[int] = None) -> int:
        """Update the status-bar session writing goal chip and return session net words."""
        total = (
            int(current_total_words)
            if current_total_words is not None
            else self._compute_live_manuscript_words()
        )
        delta = max(0, total - int(self.session_start_words))
        goal = max(1, int(self.session_goal_words))
        if hasattr(self, "goal_chip") and self.goal_chip is not None:
            self.goal_chip.setText(f"Goal: +{delta:,} / {goal:,}")
            if hasattr(self.goal_chip, "setStyleSheet"):
                t = get_theme_tokens(self.is_dark_theme, mode=self.theme_mode)
                color = t["success"] if delta >= goal else t["text_muted"]
                self.goal_chip.setStyleSheet(f"color: {color}; font-weight: 500; padding: 0 10px;")
        return delta

    # ------------------------------------------------------------------
    # Project Lifecycle
    # ------------------------------------------------------------------

    def _prompt_add_document(self):
        if not self.project:
            return
        if hasattr(self, "binder") and hasattr(self.binder, "prompt_add_document"):
            self.binder.prompt_add_document()
            return
        title, ok = QInputDialog.getText(self, "New Document", "Document Title:")
        if ok and title.strip():
            folder_id = None
            for i_id, item in self.project.items.items():
                if item.type == "folder":
                    folder_id = i_id
                    break
            doc = self.project.add_item(title.strip(), item_type="text", parent_id=folder_id)
            self.project.save_text(doc.id, f"# {title.strip()}\n\nBegin writing here...\n", author=self.get_active_author())
            self.project.save()
            self.binder.load_project(self.project)
            self._open_document_by_id(doc.id)

    def create_new_project(
        self,
        directory: str,
        title: str = "My Manuscript",
        template: str = "novel",
        _fallback_attempted: bool = False,
    ) -> bool:
        safe_dir = os.path.abspath(os.path.join(get_default_user_projects_dir(), "My_Manuscript"))
        raw_dir = str(directory).strip() if directory is not None else ""
        redirected_to_safe = False

        if not raw_dir:
            resolved_dir = safe_dir
            redirected_to_safe = True
        else:
            resolved_dir = os.path.abspath(os.path.expanduser(raw_dir))
            if _is_program_files_path(raw_dir) or _is_program_files_path(resolved_dir):
                resolved_dir = safe_dir
                redirected_to_safe = True

        if redirected_to_safe and os.path.exists(os.path.join(safe_dir, "project.json")):
            return bool(self.open_project(safe_dir))

        prev_project = self.project
        try:
            candidate = MultiWriterProject(resolved_dir)
            candidate.initialize_new(title=title, template=template)
            self.project = candidate
        except (PermissionError, OSError) as err:
            self.project = prev_project
            QMessageBox.critical(
                self,
                "Permission Denied",
                f"Cannot create manuscript in:\n{resolved_dir}\n\n"
                f"Access is denied or insufficient write permissions ({err}).\n\n"
                f"Please choose a folder inside your user Documents or Desktop directory.",
            )
            if not _fallback_attempted and (
                not self.project or not os.path.exists(getattr(self.project, "meta_file", ""))
            ):
                norm_safe = os.path.normcase(os.path.abspath(safe_dir))
                norm_resolved = os.path.normcase(os.path.abspath(resolved_dir))
                if norm_safe != norm_resolved:
                    if os.path.exists(os.path.join(safe_dir, "project.json")):
                        return bool(self.open_project(safe_dir))
                    return bool(
                        self.create_new_project(
                            safe_dir,
                            title=title,
                            template=template,
                            _fallback_attempted=True,
                        )
                    )
            return False

        self._doc_editor_modes.clear()
        self._doc_latex_envelopes.clear()
        self._pending_save_doc_id = None
        self._pending_save_text = None
        self._planning_folder_id = None
        self._scrivenings_folder_id = None
        self._docx_dirty_doc_id = None
        self._docx_latest_text.clear()
        self.active_doc_id = None
        if hasattr(self, "binder_search") and self.binder_search is not None:
            self.binder_search.setText("")

        self.ref_manager = ReferenceManager(self.project.references_file)
        self.ref_tab.manager = self.ref_manager
        if hasattr(self.ref_tab, "_refresh_table"):
            self.ref_tab._refresh_table()
        self.editor_tab.set_references({})
        self.latex_editor_tab.set_references({})
        self.plottr_tab.set_project(self.project)
        self.chars_tab.load_project(self.project)
        self.binder.load_project(self.project)
        self.data_studio_tab.set_project(self.project)
        self.asset_shelf.load_project(self.project)
        if hasattr(self, "diff_tab") and hasattr(self.diff_tab, "set_project"):
            self.diff_tab.set_project(self.project)
        self._populate_planning_views(force=True)
        self._refresh_scrivenings()

        for item_id, item in self.project.items.items():
            if item.type == "text":
                self._open_document_by_id(item_id)
                break

        self.session_start_words = self.project.get_manuscript_total_words()
        self.writing_log_tracker = WritingLogTracker(self.project.root_dir)
        self.refresh_binder_collections()
        self._refresh_split_editor_docs()
        if self.is_split_editor_enabled:
            self._load_split_editor_content()
        self.update_session_goal_chip(self.session_start_words)
        self.update_deadline_pace_chip()
        self.setWindowTitle(f"Multi-Writer — {self.project.title}")
        self._update_breadcrumb()
        self.add_recent_project(self.project.root_dir)
        self._refresh_assistant_project_index()
        self.project._dirty = False
        return True

    def open_project(self, directory: str) -> bool:
        prev_project = self.project
        from ..core.project import ProjectLockError

        try:
            candidate = MultiWriterProject(directory)
            try:
                candidate.load(acquire_lock=True)
            except ProjectLockError as lock_err:
                QMessageBox.warning(
                    self,
                    "Project Locked by Another Session",
                    f"{lock_err}\n\nOpening in read-safe takeover mode only if you confirm; refusing silent overwrite.",
                )
                self.project = prev_project
                return False
            if prev_project is not None and prev_project is not candidate and hasattr(prev_project, "release_lock"):
                prev_project.release_lock()
            self.project = candidate
        except (PermissionError, OSError) as err:
            self.project = prev_project
            QMessageBox.critical(
                self,
                "Cannot Open Project",
                f"Cannot open project in:\n{directory}\n\n"
                f"Access is denied or insufficient read permissions: {err}",
            )
            return False

        self._doc_editor_modes.clear()
        self._doc_latex_envelopes.clear()
        self._pending_save_doc_id = None
        self._pending_save_text = None
        self._planning_folder_id = None
        self._scrivenings_folder_id = None
        self._docx_dirty_doc_id = None
        self._docx_latest_text.clear()
        self.active_doc_id = None
        if hasattr(self, "binder_search") and self.binder_search is not None:
            self.binder_search.setText("")

        self.ref_manager = ReferenceManager(self.project.references_file)
        self.ref_manager.load()
        self.ref_tab.manager = self.ref_manager
        if hasattr(self.ref_tab, "_refresh_table"):
            self.ref_tab._refresh_table()
        self.plottr_tab.set_project(self.project)
        self.chars_tab.load_project(self.project)
        self.binder.load_project(self.project)
        refs_dict = {
            k: f"{v.authors_display} ({v.year}) {v.title}"
            for k, v in self.ref_manager.references.items()
        }
        self.editor_tab.set_references(refs_dict)
        self.latex_editor_tab.set_references(refs_dict)
        if hasattr(self, "scrivenings_tab") and hasattr(self.scrivenings_tab, "set_references"):
            self.scrivenings_tab.set_references(refs_dict)
        self.data_studio_tab.set_project(self.project)
        self.asset_shelf.load_project(self.project)
        if hasattr(self, "diff_tab") and hasattr(self.diff_tab, "set_project"):
            self.diff_tab.set_project(self.project)
        self._populate_planning_views(force=True)
        self._refresh_scrivenings()

        for item_id, item in self.project.items.items():
            if item.type == "text":
                self._open_document_by_id(item_id)
                break

        self.session_start_words = self.project.get_manuscript_total_words()
        self.writing_log_tracker = WritingLogTracker(self.project.root_dir)
        self.refresh_binder_collections()
        self._refresh_split_editor_docs()
        if self.is_split_editor_enabled:
            self._load_split_editor_content()
        self.update_session_goal_chip(self.session_start_words)
        self.update_deadline_pace_chip()
        self.setWindowTitle(f"Multi-Writer — {self.project.title}")
        self._update_breadcrumb()
        self.add_recent_project(self.project.root_dir)
        self._refresh_assistant_project_index()
        self._check_recovery()
        self.project._dirty = False
        return True

    def _get_doc_editor_mode(self, doc_id: Optional[str]) -> str:
        """Return tracked editor mode ('latex' or 'markdown') for a document ID."""
        if doc_id and doc_id in self._doc_editor_modes:
            return self._doc_editor_modes[doc_id]
        return "markdown"

    def _get_active_document_text(self, doc_id: Optional[str] = None) -> str:
        """Read text from the editor owning doc_id regardless of which tab is currently visible."""
        target_id = doc_id or self.active_doc_id
        if target_id and target_id == self._docx_dirty_doc_id and target_id in self._docx_latest_text:
            return self._docx_latest_text[target_id]
        if self._get_doc_editor_mode(target_id) == "latex":
            return self.latex_editor_tab.get_text()
        return self.editor_tab.get_text()

    def _flush_pending_doc_write(self):
        """Persist any debounced document edit to disk."""
        if hasattr(self, "save_debounce_timer") and self.save_debounce_timer:
            self.save_debounce_timer.stop()
        if self.project and self._pending_save_doc_id and self._pending_save_text is not None:
            self.project.save_text(
                self._pending_save_doc_id,
                self._pending_save_text,
                author=self.get_active_author(),
            )
            self._pending_save_doc_id = None
            self._pending_save_text = None
            if hasattr(self, "inspector") and self.inspector and hasattr(self.inspector, "update_progress"):
                self.inspector.update_progress()
            self.update_session_goal_chip()
            self._refresh_assistant_project_index()

    def _restore_ready_status(self) -> None:
        if not hasattr(self, "status_lbl") or self.status_lbl is None:
            return
        if self.project and getattr(self.project, "_dirty", False):
            return
        t = get_theme_tokens(self.is_dark_theme, mode=self.theme_mode)
        self.status_lbl.setText("● Ready")
        if hasattr(self.status_lbl, "setStyleSheet"):
            self.status_lbl.setStyleSheet(f"color: {t['success']}; font-weight: 600; padding: 0 10px;")

    def save_project(self, show_dialog: bool = False):
        if not self.project:
            return
        scriv = getattr(self, "scrivenings_tab", None)
        scriv_saved = False
        if scriv is not None and hasattr(scriv, "save_changes"):
            curr_w = self.tabs.currentWidget() if hasattr(self.tabs, "currentWidget") else None
            if curr_w is scriv or getattr(scriv, "_is_dirty", False):
                scriv.save_changes()
                scriv_saved = True
        self._flush_pending_doc_write()
        if scriv_saved and self.active_doc_id and self.active_doc_id in self.project.items:
            fresh_text = self.project.get_text(self.active_doc_id)
            self._doc_editor_modes[self.active_doc_id] = (
                "latex" if self._is_latex_document(fresh_text) else "markdown"
            )
            self.sync_all_document_views(
                source="disk",
                text=fresh_text,
                doc_id=self.active_doc_id,
                sync_scrivenings=False,
                force=True,
            )
            self._docx_dirty_doc_id = None
            self._docx_latest_text.pop(self.active_doc_id, None)
        elif self.active_doc_id:
            active_text = self._get_active_document_text(self.active_doc_id)
            self.project.save_text(self.active_doc_id, active_text, author=self.get_active_author())
        # Capture content-deduplicated rolling auto-version snapshot after flushing active doc
        self._capture_auto_version(reason="Auto-version (save)")
        if hasattr(self, "plottr_tab") and hasattr(self.plottr_tab, "save_to_project"):
            self.plottr_tab.save_to_project()
        if hasattr(self, "data_studio_tab") and hasattr(self.data_studio_tab, "save_to_project"):
            self.data_studio_tab.save_to_project()
        self.project.save()
        self.ref_manager.save()
        if self.writing_log_tracker is None:
            self.writing_log_tracker = WritingLogTracker(self.project.root_dir)
        try:
            self.writing_log_tracker.record_daily_words(self.project.get_manuscript_total_words())
        except Exception:
            pass
        CrashRecoveryJournal(self.project.root_dir).clear_all(committed=True)
        self.setWindowTitle(f"Multi-Writer — {self.project.title}")
        self.update_session_goal_chip()
        self.update_deadline_pace_chip()
        self._refresh_assistant_project_index()

        # Non-blocking status confirmation (zero modal popup on Ctrl+S!)
        self.last_save_message = "Saved — manuscripts, datasets, references, and plots."
        timestamp = time.strftime("%H:%M:%S")
        if hasattr(self, "status_lbl") and self.status_lbl is not None:
            t = get_theme_tokens(self.is_dark_theme, mode=self.theme_mode)
            self.status_lbl.setText(
                f"✓ Saved {timestamp} — Manuscripts, datasets, references & plots"
            )
            if hasattr(self.status_lbl, "setStyleSheet"):
                self.status_lbl.setStyleSheet(f"color: {t['success']}; font-weight: 600; padding: 0 10px;")
        if hasattr(self, "_save_status_timer") and self._save_status_timer is not None:
            self._save_status_timer.start(4000)

        if show_dialog:
            QMessageBox.information(
                self,
                "Project Saved",
                "All manuscripts, datasets, references, and plots saved successfully!",
            )

    def _open_document_by_id(self, item_id: str):
        if not self.project or item_id not in self.project.items:
            return
        scriv = getattr(self, "scrivenings_tab", None)
        if scriv is not None and getattr(scriv, "_is_dirty", False) and hasattr(scriv, "save_changes"):
            scriv.save_changes()
        self._flush_pending_doc_write()
        if self.active_doc_id and self.active_doc_id != item_id:
            prev_text = self._get_active_document_text(self.active_doc_id)
            self.project.save_text(self.active_doc_id, prev_text, author=self.get_active_author())

        self.active_doc_id = item_id
        text = self.project.get_text(item_id)
        is_latex = self._is_latex_document(text)
        self._doc_editor_modes[item_id] = "latex" if is_latex else "markdown"

        # Synchronize ALL 5 document surfaces (Markdown, LaTeX, Word, Scrivenings, and Viewers)
        self.sync_all_document_views(source="disk", text=text, doc_id=item_id, force=True)

        target_tab = self.latex_editor_tab if is_latex else self.editor_tab
        if hasattr(self, "_workspace_tabs"):
            self.set_workspace("write", target_widget=target_tab)
        else:
            self.tabs.setCurrentWidget(target_tab)

        self.inspector.load_item(self.project, item_id)
        self.context_dock.analyze_text(text)
        if hasattr(self.editor_tab, "set_project_root"):
            try:
                self.editor_tab.set_project_root(self.project.root_dir, doc_id=item_id)
            except Exception:
                pass
        if hasattr(self, "diff_tab") and hasattr(self.diff_tab, "set_active_document"):
            self.diff_tab.set_active_document(item_id)

        words = len(text.split()) if text else 0
        chars = len(text)
        if hasattr(self, "stats_chip") and self.stats_chip is not None:
            self.stats_chip.setText(f"{words:,} words · {chars:,} chars")

        self.update_session_goal_chip()
        self._update_breadcrumb()
        self._refresh_assistant_project_index()

    def _on_binder_item_selected(self, item_id: str):
        self._open_document_by_id(item_id)

    def _on_binder_folder_selected(self, folder_id: str):
        if not self.project:
            return
        self._populate_planning_views(folder_id=folder_id, force=True)
        self._refresh_scrivenings(folder_id=folder_id)
        if hasattr(self, "_workspace_tabs"):
            self.set_workspace("plan", target_widget=self.corkboard)
        else:
            self.tabs.setCurrentWidget(self.corkboard)

    def _on_corkboard_synopsis_changed(self, item_id: str, new_synopsis: str):
        if self.project and self.active_doc_id == item_id:
            self.inspector.load_item(self.project, item_id)

    def _on_outliner_item_changed(self, item_id: str, field: str, new_val: str):
        if not self.project or item_id not in self.project.items:
            return
        item = self.project.items[item_id]
        if self.active_doc_id == item_id:
            self.inspector.load_item(self.project, item.id)
        if field == "title":
            self.binder.load_project(self.project)
            self._update_breadcrumb()

    def _on_editor_text_changed(self):
        if self._syncing_document_views:
            return
        if self.project and self.active_doc_id:
            txt = self.editor_tab.get_text()
            self._doc_editor_modes[self.active_doc_id] = "markdown"
            if self._docx_dirty_doc_id == self.active_doc_id:
                self._docx_dirty_doc_id = None
            self._docx_latest_text.pop(self.active_doc_id, None)
            self._pending_save_doc_id = self.active_doc_id
            self._pending_save_text = txt
            self.save_debounce_timer.start(800)
            self.nlp_timer.start(1500)
            self.sync_all_document_views(source="markdown", text=txt, doc_id=self.active_doc_id)
            self._mark_modified()

            words = len(txt.split()) if txt else 0
            chars = len(txt)
            if hasattr(self, "stats_chip") and self.stats_chip is not None:
                self.stats_chip.setText(f"{words:,} words · {chars:,} chars")
            self.update_session_goal_chip()

    def _mark_modified(self):
        if self.project:
            self.project._dirty = True
            title = self.project.title or "Manuscript"
            self.setWindowTitle(f"Multi-Writer — {title}*")
            if hasattr(self, "_save_status_timer") and self._save_status_timer is not None:
                self._save_status_timer.stop()
            if hasattr(self, "status_lbl") and self.status_lbl is not None:
                t = get_theme_tokens(self.is_dark_theme, mode=self.theme_mode)
                self.status_lbl.setText("● Modified")
                if hasattr(self.status_lbl, "setStyleSheet"):
                    self.status_lbl.setStyleSheet(f"color: {t['warning']}; font-weight: 600; padding: 0 10px;")

    def _trigger_nlp_analysis(self):
        if self.active_doc_id and self.project:
            self.context_dock.analyze_text(self._get_active_document_text(self.active_doc_id))

    def _on_snapshot_restored(self, item_id: str):
        if item_id == self.active_doc_id and self.project:
            restored = self.project.get_text(item_id)
            self._doc_editor_modes[item_id] = "latex" if self._is_latex_document(restored) else "markdown"
            self.sync_all_document_views(source="disk", text=restored, doc_id=item_id, force=True)

    def _compare_snapshot_with_current(self, item_id: str, snap_text: str, current_text: str):
        self.diff_tab.set_diff(
            snap_text,
            current_text,
            original_title="Snapshot Version",
            revised_title="Current Draft",
        )
        if hasattr(self, "_workspace_tabs"):
            self.set_workspace("review", target_widget=self.diff_tab)
        else:
            self.tabs.setCurrentWidget(self.diff_tab)

    def show_citation_picker(self):
        diag = CitationPickerDialog(self.ref_manager, self)
        diag.citation_selected.connect(self._insert_citation_text)
        diag.exec()

    def _insert_citation_text(self, citation_str: str):
        if self.tabs.currentWidget() == self.latex_editor_tab:
            raw = re.sub(r"^\[(.*)\]$", r"\1", citation_str.strip())
            keys = [k.strip().lstrip("@") for k in re.split(r"[;,]", raw) if k.strip().lstrip("@")]
            if not keys:
                clean_key = re.sub(r"^[\[@]*(.*?)[\]]*$", r"\1", citation_str.strip())
                keys = [clean_key] if clean_key else []
            latex_text = self.latex_editor_tab.get_text() or ""
            uses_biblatex = (
                "biblatex" in latex_text.lower()
                or "\\parencite" in latex_text
                or "\\textcite" in latex_text
            )
            if uses_biblatex:
                if len(keys) > 1:
                    cite_cmd = "\\parencites" + "".join(f"{{{k}}}" for k in keys)
                else:
                    cite_cmd = f"\\parencite{{{keys[0]}}}" if keys else "\\parencite{}"
            else:
                cite_cmd = f"\\cite{{{', '.join(keys)}}}"
            self.latex_editor_tab.insert_text_at_cursor(cite_cmd)
            self._on_latex_text_changed()
            self.set_workspace("write", target_widget=self.latex_editor_tab)
        else:
            self.editor_tab.insert_text_at_cursor(citation_str)
            self._on_editor_text_changed()
            self.set_workspace("write", target_widget=self.editor_tab)

    def _on_latex_text_changed(self):
        if self._syncing_document_views:
            return
        if self.project and self.active_doc_id:
            txt = self.latex_editor_tab.get_text()
            self._doc_editor_modes[self.active_doc_id] = "latex"
            if self._docx_dirty_doc_id == self.active_doc_id:
                self._docx_dirty_doc_id = None
            self._docx_latest_text.pop(self.active_doc_id, None)
            self._pending_save_doc_id = self.active_doc_id
            self._pending_save_text = txt
            self.save_debounce_timer.start(800)
            self.sync_all_document_views(source="latex", text=txt, doc_id=self.active_doc_id)
            self._mark_modified()

            words = len(txt.split()) if txt else 0
            chars = len(txt)
            if hasattr(self, "stats_chip") and self.stats_chip is not None:
                self.stats_chip.setText(f"{words:,} words · {chars:,} chars")
            self.update_session_goal_chip()

    def _transfer_to_latex(self, md_text: str):
        """Converts Markdown manuscript into Overleaf LaTeX and syncs all editors & viewers."""
        title = self.project.title if self.project else "Manuscript"
        author = self.project.author if self.project else "Author"
        tex_content = ManuscriptExporter.export_latex(
            content=md_text,
            title=title,
            author=author,
            ref_manager=self.ref_manager,
        )
        if self.active_doc_id:
            self._doc_editor_modes[self.active_doc_id] = "latex"
        self.latex_editor_tab.set_text(tex_content)
        if self.active_doc_id:
            self.sync_all_document_views(source="latex", text=tex_content, doc_id=self.active_doc_id, force=True)
        self.set_workspace("write", target_widget=self.latex_editor_tab)
        if hasattr(self, "status_lbl") and self.status_lbl is not None:
            t = get_theme_tokens(self.is_dark_theme, mode=self.theme_mode)
            self.status_lbl.setText("● Synced to Overleaf LaTeX")
            if hasattr(self.status_lbl, "setStyleSheet"):
                self.status_lbl.setStyleSheet(f"color: {t['accent_hover']}; font-weight: 600; padding: 0 10px;")

    def _transfer_to_markdown(self, latex_text: str):
        """Converts Overleaf LaTeX manuscript into Markdown and syncs all editors & viewers."""
        parsed = ManuscriptExporter.import_latex(latex_text)
        md_content = parsed.get("content", "")
        if self.active_doc_id:
            self._doc_editor_modes[self.active_doc_id] = "markdown"
        self.editor_tab.set_text(md_content)
        if self.active_doc_id:
            self.sync_all_document_views(source="markdown", text=md_content, doc_id=self.active_doc_id, force=True)
        self.set_workspace("write", target_widget=self.editor_tab)
        if hasattr(self, "status_lbl") and self.status_lbl is not None:
            t = get_theme_tokens(self.is_dark_theme, mode=self.theme_mode)
            self.status_lbl.setText("● Synced to Markdown")
            if hasattr(self.status_lbl, "setStyleSheet"):
                self.status_lbl.setStyleSheet(f"color: {t['accent_hover']}; font-weight: 600; padding: 0 10px;")

    def _insert_data_to_markdown_editor(self, text: str):
        if hasattr(self, "editor_tab") and self.editor_tab:
            self.editor_tab.insert_text_at_cursor(text)
            self._on_editor_text_changed()
            self.set_workspace("write", target_widget=self.editor_tab)

    def _insert_data_to_latex_editor(self, text: str):
        if hasattr(self, "latex_editor_tab") and self.latex_editor_tab:
            self.latex_editor_tab.insert_text_at_cursor(text)
            self._on_latex_text_changed()
            self.set_workspace("write", target_widget=self.latex_editor_tab)

    def _insert_data_to_docx_editor(self, text: str):
        if hasattr(self, "docx_tab") and self.docx_tab:
            if hasattr(self.docx_tab, "editor") and hasattr(self.docx_tab.editor, "textCursor"):
                self.docx_tab.editor.textCursor().insertText(text)
            elif hasattr(self.docx_tab, "insert_text_at_cursor"):
                self.docx_tab.insert_text_at_cursor(text)
            if self.active_doc_id:
                self._on_docx_document_edited(self.active_doc_id, self.docx_tab.get_text())
            self.set_workspace("write", target_widget=self.docx_tab)

    def _open_dataset_file(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Spreadsheet / Dataset",
            "",
            "Spreadsheets & Data (*.csv *.tsv *.xlsx *.xls *.txt);;All Files (*)",
        )
        if file_path:
            self.data_studio_tab.load_file(file_path)
            self.set_workspace("data", target_widget=self.data_studio_tab)

    def _import_ywriter_project(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Import yWriter Project",
            "",
            "yWriter Projects (*.yw7 *.yw8);;XML Files (*.xml);;All Files (*)",
        )
        if not file_path:
            return
        target_dir = QFileDialog.getExistingDirectory(self, "Select Directory for Imported Project")
        if not target_dir:
            return
        try:
            proj = YWriterIO.import_from_xml(file_path, target_dir)
            self.open_project(target_dir)
            QMessageBox.information(
                self, "yWriter Import", f"Successfully imported '{proj.title}' from yWriter!"
            )
        except Exception as e:
            QMessageBox.critical(self, "Import Error", f"Failed to import yWriter project: {str(e)}")

    def _export_ywriter_project(self):
        if not self.project:
            QMessageBox.warning(self, "yWriter Export", "No active manuscript project loaded to export.")
            return
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export to yWriter 7/8",
            f"{self.project.title.lower().replace(' ', '_')}.yw7",
            "yWriter 7 Project (*.yw7);;yWriter 8 Project (*.yw8)",
        )
        if not file_path:
            return
        try:
            version = "yw8" if file_path.endswith(".yw8") else "yw7"
            YWriterIO.export_to_file(self.project, file_path, version=version)
            QMessageBox.information(
                self, "yWriter Export", f"Successfully exported project to {os.path.basename(file_path)}!"
            )
        except Exception as e:
            QMessageBox.critical(self, "Export Error", f"Failed to export yWriter project: {str(e)}")

    def _import_docx_to_binder(self, title: str, text: str):
        if not self.project:
            return
        folder_id = None
        for i_id, item in self.project.items.items():
            if item.title in ["Manuscript", "Paper Draft", "Draft"]:
                folder_id = i_id
                break
        doc = self.project.add_item(title, item_type="text", parent_id=folder_id)
        self.project.save_text(doc.id, text, author=self.get_active_author())
        self.project.save()
        self.binder.load_project(self.project)
        self._open_document_by_id(doc.id)

    def _take_quick_snapshot(self):
        if not self.project or not self.active_doc_id:
            return
        self._flush_pending_doc_write()
        note, ok = QInputDialog.getText(self, "Document Snapshot", "Version Note:")
        if ok:
            self.project.take_snapshot(
                self.active_doc_id,
                note=note,
                author=self.get_active_author(),
            )
            self.inspector.load_item(self.project, self.active_doc_id)

    def _check_grammar(self):
        text = self._get_active_document_text()
        report = self.grammar_checker.generate_manuscript_report(text)
        issues = self.grammar_checker.check(text)
        if not issues:
            QMessageBox.information(
                self,
                "Manuscript Quality Report",
                "✅ Clean draft!\nClarity Score: 100/100\nNo grammatical, stylistic, or wordiness issues detected.",
            )
            return

        cat_str = ", ".join(f"{k}: {v}" for k, v in report.get("category_breakdown", {}).items())
        msg_lines = [
            f"📊 Manuscript Clarity Score: {report['clarity_score']}/100",
            f"Breakdown: {cat_str}\n",
            f"Top Suggestions ({len(issues)} total):",
        ]
        for i, issue in enumerate(issues[:8], 1):
            sug = f" ➔ '{', '.join(issue.replacements)}'" if issue.replacements else ""
            msg_lines.append(f"{i}. [{issue.category}] {issue.message}{sug}")

        QMessageBox.information(self, "ProWritingAid / Grammarly Style Report", "\n".join(msg_lines))

    def _get_ai_project_context(self) -> Dict[str, Any]:
        """Collect live cross-module project state for full-project Offline AI access."""
        if not self.project:
            return {}

        plottr_tab = getattr(self, "plottr_tab", None)
        plottr_data = getattr(plottr_tab, "data", None) if plottr_tab is not None else None

        data_studio_state: Optional[Dict[str, Any]] = None
        ds_tab = getattr(self, "data_studio_tab", None)
        if ds_tab is not None and hasattr(ds_tab, "get_workspace_state"):
            try:
                state = ds_tab.get_workspace_state()
                if isinstance(state, dict) and (
                    state.get("dataset") or (state.get("last_math_report") or "").strip()
                ):
                    data_studio_state = state
            except Exception:
                data_studio_state = None

        asset_shelf_assets: Optional[List[Any]] = None
        shelf = getattr(self, "asset_shelf", None)
        raw_assets = getattr(shelf, "assets", None) if shelf is not None else None
        if isinstance(raw_assets, list):
            asset_shelf_assets = list(raw_assets)
        elif isinstance(raw_assets, dict):
            asset_shelf_assets = list(raw_assets.values())

        return {
            "project": self.project,
            "active_doc_id": self.active_doc_id,
            "ref_manager": self.ref_manager,
            "data_studio_state": data_studio_state,
            "plottr_data": plottr_data,
            "asset_shelf_assets": asset_shelf_assets,
        }

    def _refresh_assistant_project_index(self) -> None:
        dock = getattr(self, "assistant_dock", None)
        if dock is not None and hasattr(dock, "refresh_project_index"):
            try:
                dock.refresh_project_index()
            except Exception:
                pass

    def _request_ai_review(self):
        self._flush_pending_doc_write()
        self._show_specific_dock(getattr(self, "assistant_dock", None))
        if hasattr(self, "assistant_dock") and self.assistant_dock is not None:
            self._refresh_assistant_project_index()
            active_text = self._get_active_document_text()
            if hasattr(self.assistant_dock, "run_review"):
                self.assistant_dock.run_review(active_text)
            else:
                self.assistant_dock.request_review(active_text)

    def _prompt_new_project(self, template: str):
        path = QFileDialog.getExistingDirectory(
            self, f"Select Directory for New {template.capitalize()} Project"
        )
        if path:
            title, ok = QInputDialog.getText(self, "Project Title", "Manuscript Title:", text="New Manuscript")
            if ok and title:
                self.create_new_project(path, title=title, template=template)

    def _prompt_open_project(self):
        path = QFileDialog.getExistingDirectory(self, "Open Multi-Writer Project Directory")
        if path:
            self.open_project(path)

    def _import_overleaf_zip(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Overleaf Project Archive", "", "ZIP Archives (*.zip);;All Files (*)"
        )
        if path:
            try:
                res = ManuscriptExporter.import_overleaf_package(path, ref_manager=self.ref_manager)
                if self.project:
                    self.project.title = res["title"]
                    if res.get("author"):
                        self.project.author = res["author"]
                    if self.active_doc_id and self.active_doc_id in self.project.items:
                        doc_item = self.project.items[self.active_doc_id]
                        doc_item.title = res["title"]
                        self.project.save_text(self.active_doc_id, res["content"], author=self.get_active_author())
                    self.binder.load_project(self.project)
                self.editor_tab.set_text(res["content"])
                if self.active_doc_id:
                    self._doc_editor_modes[self.active_doc_id] = "markdown"
                    self.sync_all_document_views(source="markdown", text=res["content"], doc_id=self.active_doc_id, force=True)
                self.ref_tab._refresh_table()
                self._mark_modified()
                self._update_breadcrumb()
                QMessageBox.information(
                    self,
                    "Overleaf Import Complete",
                    f"Successfully loaded '{res['title']}' from Overleaf!\n"
                    f"Imported {res['references_imported']} references into project library.",
                )
            except Exception as e:
                QMessageBox.critical(self, "Import Failed", f"Could not load Overleaf package:\n{e}")

    def _import_latex_doc(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import LaTeX Document", "", "LaTeX Files (*.tex);;All Files (*)"
        )
        if path:
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    raw_latex = f.read()
                res = ManuscriptExporter.import_latex(raw_latex)
                if self.project:
                    self.project.title = res["title"]
                    if res.get("author"):
                        self.project.author = res["author"]
                    if self.active_doc_id and self.active_doc_id in self.project.items:
                        doc_item = self.project.items[self.active_doc_id]
                        doc_item.title = res["title"]
                        self.project.save_text(self.active_doc_id, res["content"], author=self.get_active_author())
                    self.binder.load_project(self.project)
                self.editor_tab.set_text(res["content"])
                if self.active_doc_id:
                    self._doc_editor_modes[self.active_doc_id] = "markdown"
                    self.sync_all_document_views(source="markdown", text=res["content"], doc_id=self.active_doc_id, force=True)
                self._mark_modified()
                self._update_breadcrumb()
                QMessageBox.information(
                    self,
                    "LaTeX Import Complete",
                    f"Successfully loaded manuscript from:\n{path}",
                )
            except Exception as e:
                QMessageBox.critical(self, "Import Failed", f"Could not parse LaTeX file:\n{e}")

    def _import_reference_library(self):
        self.ref_tab._import_library()

    def _export_overleaf_zip(self):
        if not self.project:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Overleaf Project Package", f"{self.project.title}_overleaf.zip", "ZIP Archives (*.zip)"
        )
        if path:
            is_latex = (
                self.tabs.currentWidget() == self.latex_editor_tab
                or self._get_doc_editor_mode(self.active_doc_id) == "latex"
            )
            text = self.latex_editor_tab.get_text() if is_latex else self.editor_tab.get_text()
            ManuscriptExporter.export_overleaf_package(
                text, path, title=self.project.title, author=self.project.author, ref_manager=self.ref_manager
            )
            QMessageBox.information(
                self, "Overleaf Package Exported", f"Ready-to-upload Overleaf package created at:\n{path}"
            )

    def _compile_latex_source_to_docx(self, latex_text: str, output_docx: str) -> str:
        """Compiles LaTeX source to native OpenXML .docx using multiwriter.compiler.compile_overleaf_docx."""
        from multiwriter.compiler import compile_overleaf_docx

        with tempfile.TemporaryDirectory(prefix="multiwriter_gui_docx_") as tmp_dir:
            tex_path = os.path.join(tmp_dir, "main.tex")
            with open(tex_path, "w", encoding="utf-8") as fh:
                fh.write(latex_text)
            bib_path = None
            if self.ref_manager and self.ref_manager.references:
                bib_path = os.path.join(tmp_dir, "references.bib")
                try:
                    self.ref_manager.export_bibtex(bib_path)
                except Exception:
                    bib_path = None
            compile_overleaf_docx(
                source_path=tex_path,
                output_docx=output_docx,
                extra_bib=bib_path,
                title_override=self.project.title if self.project else None,
            )
        return output_docx

    def _export_overleaf_to_docx(self):
        """Compiles an Overleaf .zip archive or .tex file directly into native OpenXML .docx."""
        from multiwriter.compiler import compile_overleaf_docx

        source_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Overleaf Archive (.zip) or LaTeX Source (.tex)",
            "",
            "Overleaf / LaTeX (*.zip *.tex);;All Files (*)",
        )
        if not source_path:
            return
        default_out = os.path.splitext(os.path.basename(source_path))[0] + ".docx"
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Save Compiled Word Document", default_out, "Word Documents (*.docx)"
        )
        if not out_path:
            return
        try:
            compile_overleaf_docx(source_path=source_path, output_docx=out_path)
            QMessageBox.information(
                self, "Overleaf → DOCX Complete", f"Successfully compiled OpenXML Word document:\n{out_path}"
            )
        except Exception as e:
            QMessageBox.critical(self, "Compilation Error", f"Failed to compile Overleaf source to DOCX:\n{e}")

    def _export_docx(self):
        if not self.project:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Word Document", f"{self.project.title}.docx", "Word Documents (*.docx)"
        )
        if path:
            is_latex = (
                self.tabs.currentWidget() == self.latex_editor_tab
                or self._get_doc_editor_mode(self.active_doc_id) == "latex"
            )
            if is_latex:
                latex_text = self.latex_editor_tab.get_text()
                try:
                    saved_path = self._compile_latex_source_to_docx(latex_text, path)
                except Exception:
                    md_fallback = ManuscriptExporter.import_latex(latex_text).get("content", "")
                    saved_path = ManuscriptExporter.export_docx(
                        md_fallback, path, title=self.project.title, author=self.project.author
                    )
            else:
                text = self.editor_tab.get_text()
                saved_path = ManuscriptExporter.export_docx(
                    text, path, title=self.project.title, author=self.project.author
                )
            QMessageBox.information(self, "Exported", f"Successfully exported to:\n{saved_path}")

    def _export_latex(self):
        if not self.project:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Overleaf LaTeX Document", f"{self.project.title}.tex", "LaTeX Files (*.tex)"
        )
        if path:
            is_latex = (
                self.tabs.currentWidget() == self.latex_editor_tab
                or self._get_doc_editor_mode(self.active_doc_id) == "latex"
            )
            if is_latex:
                text = self.latex_editor_tab.get_text()
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
                if self.ref_manager and self.ref_manager.references:
                    target_bib = os.path.join(os.path.dirname(path), "references.bib")
                    try:
                        self.ref_manager.export_bibtex(target_bib)
                    except Exception:
                        pass
            else:
                text = self.editor_tab.get_text()
                ManuscriptExporter.export_latex(
                    text, path, title=self.project.title, author=self.project.author, ref_manager=self.ref_manager
                )
            QMessageBox.information(self, "Exported", f"Successfully exported to:\n{path}")

    def _export_markdown(self):
        if not self.project:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Markdown Document", f"{self.project.title}.md", "Markdown (*.md)"
        )
        if path:
            is_latex = (
                self.tabs.currentWidget() == self.latex_editor_tab
                or self._get_doc_editor_mode(self.active_doc_id) == "latex"
            )
            text = (
                ManuscriptExporter.import_latex(self.latex_editor_tab.get_text())["content"]
                if is_latex
                else self.editor_tab.get_text()
            )
            ManuscriptExporter.export_markdown(text, path)
            QMessageBox.information(self, "Exported", f"Successfully exported to:\n{path}")

    # ------------------------------------------------------------------
    # Focus Mode & Full Theme Propagation
    # ------------------------------------------------------------------

    def toggle_focus_mode(self):
        self.is_focus_mode = not self.is_focus_mode
        if self.is_focus_mode:
            self._pre_focus_binder_visible = self.binder_visible
            self._pre_focus_inspector_visible = self.inspector_visible
            if hasattr(self, "activity_rail") and self.activity_rail is not None:
                self.activity_rail.setVisible(False)
            if hasattr(self, "breadcrumb_bar") and self.breadcrumb_bar is not None:
                self.breadcrumb_bar.setVisible(False)
            if hasattr(self, "main_toolbar") and self.main_toolbar is not None:
                self.main_toolbar.setVisible(False)
            self.set_binder_visible(False)
            self.set_inspector_visible(False)
            self.showFullScreen()
        else:
            if hasattr(self, "activity_rail") and self.activity_rail is not None:
                self.activity_rail.setVisible(True)
            if hasattr(self, "breadcrumb_bar") and self.breadcrumb_bar is not None:
                self.breadcrumb_bar.setVisible(True)
            if hasattr(self, "main_toolbar") and self.main_toolbar is not None:
                self.main_toolbar.setVisible(not self.minimalist_mode)
            self.set_binder_visible(self._pre_focus_binder_visible)
            self.set_inspector_visible(self._pre_focus_inspector_visible)
            self.showNormal()

        if hasattr(self, "btn_rail_focus") and self.btn_rail_focus is not None:
            self.btn_rail_focus.setChecked(self.is_focus_mode)

    def set_minimalist_mode(self, enabled: bool, *, persist: bool = True) -> bool:
        """Toggle Minimalist Chrome (progressive disclosure) without removing any capability."""
        self.minimalist_mode = bool(enabled)
        is_min = self.minimalist_mode

        if hasattr(self, "main_toolbar") and self.main_toolbar is not None:
            self.main_toolbar.setVisible((not is_min) and (not self.is_focus_mode))
        if hasattr(self, "binder_actions_wrap") and self.binder_actions_wrap is not None:
            self.binder_actions_wrap.setVisible(not is_min)
        if hasattr(self, "binder_collection_wrap") and self.binder_collection_wrap is not None:
            self.binder_collection_wrap.setVisible(not is_min)
        if hasattr(self, "btn_binder_compact_menu") and self.btn_binder_compact_menu is not None:
            self.btn_binder_compact_menu.setVisible(is_min)

        if hasattr(self, "breadcrumb_mode_pill") and self.breadcrumb_mode_pill is not None:
            self.breadcrumb_mode_pill.setVisible(not is_min)
        if hasattr(self, "btn_open_folder") and self.btn_open_folder is not None:
            self.btn_open_folder.setVisible(not is_min)
        if hasattr(self, "btn_minimal_save") and self.btn_minimal_save is not None:
            self.btn_minimal_save.setVisible(is_min)
        if hasattr(self, "btn_minimal_export") and self.btn_minimal_export is not None:
            self.btn_minimal_export.setVisible(is_min)
        if hasattr(self, "btn_minimal_more") and self.btn_minimal_more is not None:
            self.btn_minimal_more.setVisible(is_min)

        for chip_attr in ("goal_chip", "pace_chip", "vault_chip"):
            chip = getattr(self, chip_attr, None)
            if chip is not None and hasattr(chip, "setVisible"):
                chip.setVisible(not is_min)

        if hasattr(self, "btn_rail_minimal") and self.btn_rail_minimal is not None:
            self.btn_rail_minimal.setChecked(is_min)
        if hasattr(self, "act_minimalist_mode") and self.act_minimalist_mode is not None:
            self.act_minimalist_mode.setChecked(is_min)

        if persist:
            self._save_preferences()
        return self.minimalist_mode

    def toggle_minimalist_mode(self) -> bool:
        return self.set_minimalist_mode(not self.minimalist_mode, persist=True)

    def set_strict_airgap_enabled(self, enabled: bool, *, persist: bool = True) -> bool:
        """Toggle the process-wide Strict Air-Gap Lock blocking external HTTPS reference fetches."""
        from ..core.security import StrictAirGapPolicy

        self.strict_airgap_enabled = StrictAirGapPolicy.set_enabled(bool(enabled))
        if hasattr(self, "act_strict_airgap") and self.act_strict_airgap is not None:
            self.act_strict_airgap.setChecked(self.strict_airgap_enabled)
        if hasattr(self, "vault_chip") and self.vault_chip is not None:
            self.vault_chip.setText("Offline Vault (Air-Gap Locked)" if self.strict_airgap_enabled else "Offline Vault (Online Refs Unlocked)")
        if persist:
            self._save_preferences()
        return self.strict_airgap_enabled

    def toggle_strict_airgap(self) -> bool:
        return self.set_strict_airgap_enabled(not self.strict_airgap_enabled, persist=True)

    def build_command_palette_entries(self) -> List[Dict[str, Any]]:
        """Return the complete searchable registry of Multi-Writer workspaces, tools, exports & documents."""
        entries: List[Dict[str, Any]] = [
            # Workspaces & Editors (all 5-way synced)
            {"id": "ws:markdown", "category": "Write", "label": "Markdown Editor & Live Viewer", "shortcut": "Ctrl+1", "keywords": "md write draft editor preview", "callback": lambda: self.set_workspace("write", self.editor_tab)},
            {"id": "ws:latex", "category": "Write", "label": "LaTeX / Overleaf Editor & Viewer", "shortcut": "", "keywords": "tex overleaf equation pdf biblatex", "callback": lambda: self.set_workspace("write", self.latex_editor_tab)},
            {"id": "ws:docx", "category": "Write", "label": "Microsoft Word (.docx) WYSIWYG Editor", "shortcut": "", "keywords": "word docx office print paper", "callback": lambda: self.set_workspace("write", self.docx_tab)},
            {"id": "ws:scrivenings", "category": "Write", "label": "Scrivenings Composite Scene Editor & Viewer", "shortcut": "", "keywords": "scrivener composite scenes chapter", "callback": lambda: self.set_workspace("write", self.scrivenings_tab)},
            {"id": "ws:corkboard", "category": "Plan", "label": "Scrivener Corkboard Index Cards", "shortcut": "Ctrl+2", "keywords": "cards synopsis index scenes", "callback": lambda: self.set_workspace("plan", self.corkboard)},
            {"id": "ws:outliner", "category": "Plan", "label": "Outliner Table View", "shortcut": "", "keywords": "outline table status words", "callback": lambda: self.set_workspace("plan", self.outliner)},
            {"id": "ws:timeline", "category": "Plan", "label": "Plottr Visual Timeline Matrix", "shortcut": "", "keywords": "plottr beats plotlines tracks", "callback": lambda: self.set_workspace("plan", self.plottr_tab)},
            {"id": "ws:characters", "category": "Plan", "label": "Character & World-Building Bible", "shortcut": "", "keywords": "characters world locations dossier", "callback": lambda: self.set_workspace("plan", self.chars_tab)},
            {"id": "ws:references", "category": "Cite", "label": "Zotero / Mendeley / BibTeX Reference Library", "shortcut": "Ctrl+3", "keywords": "cite bibtex doi pmid zotero mendeley", "callback": lambda: self.set_workspace("cite", self.ref_tab)},
            {"id": "ws:datastudio", "category": "Data", "label": "Data Studio — Spreadsheets, Statistics & Tableau Plots", "shortcut": "Ctrl+4", "keywords": "csv excel calc tableau plotly stats knime", "callback": lambda: self.set_workspace("data", self.data_studio_tab)},
            {"id": "ws:diff", "category": "Review", "label": "Visual Diff & Version History Viewer", "shortcut": "Ctrl+5", "keywords": "diff compare snapshot history", "callback": lambda: self.set_workspace("review", self.diff_tab)},
            # Progressive-Disclosure Chrome & Layout
            {"id": "view:minimalist", "category": "View", "label": "Toggle Minimalist / Full Studio Chrome", "shortcut": "Ctrl+Shift+M", "keywords": "minimal clean toolbar dense chrome", "callback": self.toggle_minimalist_mode},
            {"id": "view:focus", "category": "View", "label": "Distraction-Free Focus Mode", "shortcut": "F11", "keywords": "zen fullscreen distraction free", "callback": self.toggle_focus_mode},
            {"id": "view:binder", "category": "View", "label": "Toggle Project Binder Sidebar", "shortcut": "Ctrl+B", "keywords": "sidebar files tree binder", "callback": self.toggle_binder},
            {"id": "view:inspector", "category": "View", "label": "Toggle Right Side Panels (Inspector, AI, Context, Assets)", "shortcut": "Ctrl+Shift+I", "keywords": "inspector dock assistant ai entities shelf", "callback": self.toggle_inspector},
            {"id": "view:split", "category": "View", "label": "Toggle Side-by-Side Split Editor", "shortcut": "Ctrl+\\", "keywords": "split dual side by side", "callback": lambda: self.toggle_split_editor(not self.is_split_editor_enabled)},
            {"id": "view:typewriter", "category": "View", "label": "Toggle Typewriter Scrolling", "shortcut": "Ctrl+Shift+Y", "keywords": "typewriter center scroll", "callback": self.toggle_typewriter_mode},
            {"id": "theme:light", "category": "Appearance", "label": "Theme: Warm Paper (Light)", "shortcut": "", "keywords": "light paper day theme color", "callback": lambda: self.set_theme_mode("light")},
            {"id": "theme:dark", "category": "Appearance", "label": "Theme: Midnight Slate (Dark)", "shortcut": "", "keywords": "dark night slate theme color", "callback": lambda: self.set_theme_mode("dark")},
            {"id": "theme:sepia", "category": "Appearance", "label": "Theme: Book Sepia (Warm)", "shortcut": "", "keywords": "sepia warm parchment book theme", "callback": lambda: self.set_theme_mode("sepia")},
            # Tools, AI & Editorial Suites
            {"id": "tool:ai", "category": "AI", "label": "Open Offline Air-Gapped AI Assistant", "shortcut": "", "keywords": "ollama smollm2 gemma3 ai review assistant skills", "callback": lambda: self._show_specific_dock(getattr(self, "assistant_dock", None))},
            {"id": "tool:kg", "category": "Tools", "label": "Knowledge Graph & Bidirectional Backlinks", "shortcut": "", "keywords": "obsidian wikilinks graph nodes", "callback": lambda: self.show_knowledge_graph_dialog(mode="graph")},
            {"id": "tool:canvas", "category": "Tools", "label": "Infinite Visual Canvas Board", "shortcut": "", "keywords": "canvas board pins arrows diagram", "callback": lambda: self.show_knowledge_graph_dialog(mode="canvas")},
            {"id": "tool:chronology", "category": "Tools", "label": "Aeon Chronology Timeline & Paradox Checker", "shortcut": "", "keywords": "aeon timeline calendar ages paradox", "callback": self.show_chronology_dialog},
            {"id": "tool:snowflake", "category": "Tools", "label": "Manuskript Snowflake Structuring Wizard", "shortcut": "", "keywords": "snowflake plot outline steps", "callback": self.show_snowflake_wizard},
            {"id": "tool:readability", "category": "Review", "label": "Hemingway / Vale Readability & Style Linter", "shortcut": "", "keywords": "hemingway vale readability passive style", "callback": self.show_readability_linter_dialog},
            {"id": "tool:comments", "category": "Review", "label": "Margin Comments & Track Changes", "shortcut": "", "keywords": "comments review track changes author", "callback": self.show_review_comments_dialog},
            {"id": "tool:wordfreq", "category": "Review", "label": "Word-Frequency Heatmap", "shortcut": "", "keywords": "frequency repetition heatmap words", "callback": self.show_word_frequency_dialog},
            {"id": "tool:grammar", "category": "Review", "label": "Offline Grammar Check", "shortcut": "", "keywords": "grammar spelling check", "callback": self._check_grammar},
            {"id": "tool:search", "category": "Edit", "label": "Project-Wide Search & Replace", "shortcut": "Ctrl+Shift+F", "keywords": "find search replace project", "callback": self.show_project_search},
            {"id": "tool:cite", "category": "Edit", "label": "Insert Citation Picker", "shortcut": "Ctrl+Shift+C", "keywords": "cite reference parencite textcite", "callback": self.show_citation_picker},
            {"id": "tool:snapshot", "category": "File", "label": "Take Immutable Document Snapshot", "shortcut": "Ctrl+Shift+S", "keywords": "snapshot version backup", "callback": self._take_quick_snapshot},
            {"id": "tool:wordcount", "category": "Tools", "label": "Word Count & Deadline Pace Scheduler", "shortcut": "", "keywords": "goal target deadline words", "callback": self.show_deadline_scheduler_dialog},
            # File & Export
            {"id": "file:save", "category": "File", "label": "Save Project", "shortcut": "Ctrl+S", "keywords": "save disk persist", "callback": lambda: self.save_project()},
            {"id": "file:newdoc", "category": "File", "label": "Add New Section to Binder", "shortcut": "", "keywords": "new chapter scene document", "callback": self._prompt_add_document},
            {"id": "file:compile", "category": "Export", "label": "Compile & Dual-Engine Export (PDF + Word + EPUB + Slides)", "shortcut": "Ctrl+Shift+E", "keywords": "compile export pdf docx epub reveal beamer overleaf", "callback": self.show_compile_dialog},
            {"id": "file:folder", "category": "File", "label": "Open Project Folder in File Explorer", "shortcut": "", "keywords": "explorer finder folder directory", "callback": self.open_project_folder},
            {"id": "security:airgap", "category": "Security", "label": "Toggle Strict Air-Gap Lock (Block External Network)", "shortcut": "", "keywords": "airgap offline privacy network security lock", "callback": self.toggle_strict_airgap},
        ]

        # Append every Binder document so Ctrl+K doubles as Quick Switcher
        if self.project and getattr(self.project, "items", None):
            for iid, item in self.project.items.items():
                kind = getattr(item, "type", getattr(item, "item_type", ""))
                if kind == "text":
                    title = str(getattr(item, "title", iid))
                    entries.append({
                        "id": f"doc:{iid}",
                        "category": "Document",
                        "label": f"Jump to: {title}",
                        "shortcut": "",
                        "keywords": f"open chapter scene binder {title}",
                        "callback": lambda doc_id=iid: self._open_document_by_id(doc_id),
                    })
        return entries

    def show_command_palette(self, *, execute_dialog: bool = True) -> CommandPaletteDialog:
        """Open the Universal Command Palette (Ctrl+K)."""
        dlg = CommandPaletteDialog(
            commands=self.build_command_palette_entries(),
            dark=self.is_dark_theme,
            mode=self.theme_mode,
            parent=self,
        )
        self._last_command_palette = dlg
        if execute_dialog and PYQT_AVAILABLE and hasattr(dlg, "exec"):
            dlg.exec()
        return dlg

    def set_theme_mode(self, mode: str, *, persist: bool = True) -> str:
        """Apply a named editorial theme (`'dark'`, `'light'`, or `'sepia'`) and persist."""
        canonical = normalize_theme_mode(mode=mode)
        self.apply_theme(dark=(canonical == "dark"), mode=canonical)
        if persist:
            self._save_preferences()
        return canonical

    def toggle_theme(self):
        next_mode = "light" if self.theme_mode == "dark" else "dark"
        self.set_theme_mode(next_mode, persist=True)

    def apply_theme(self, dark: bool = True, mode: Optional[str] = None):
        self.theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self.is_dark_theme = (self.theme_mode == "dark")
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(get_theme_stylesheet(self.theme_mode))

        for m_key, act in getattr(self, "_theme_actions", {}).items():
            if act is not None and hasattr(act, "setChecked"):
                act.setChecked(m_key == self.theme_mode)

        t = get_theme_tokens(self.is_dark_theme, mode=self.theme_mode)
        if hasattr(self, "status_lbl") and self.status_lbl is not None and hasattr(self.status_lbl, "setStyleSheet"):
            is_dirty = bool(self.project and getattr(self.project, "_dirty", False))
            color = t["warning"] if is_dirty else t["success"]
            self.status_lbl.setStyleSheet(f"color: {color}; font-weight: 600; padding: 0 10px;")
        if hasattr(self, "stats_chip") and self.stats_chip is not None and hasattr(self.stats_chip, "setStyleSheet"):
            self.stats_chip.setStyleSheet(f"color: {t['text_muted']}; padding: 0 10px;")
        if hasattr(self, "goal_chip") and self.goal_chip is not None:
            self.update_session_goal_chip()
        if hasattr(self, "pace_chip") and self.pace_chip is not None:
            self.update_deadline_pace_chip()
        if hasattr(self, "vault_chip") and self.vault_chip is not None and hasattr(self.vault_chip, "setStyleSheet"):
            self.vault_chip.setStyleSheet(f"color: {t['text_muted']}; font-weight: 500; padding: 0 10px;")

        zoom_css = self._zoom_button_stylesheet(t)
        for z_attr in ("btn_zoom_out", "btn_zoom_reset", "btn_zoom_in"):
            z_btn = getattr(self, z_attr, None)
            if z_btn is not None and hasattr(z_btn, "setStyleSheet"):
                z_btn.setStyleSheet(zoom_css)

        if hasattr(self, "binder_title_lbl") and self.binder_title_lbl is not None and hasattr(self.binder_title_lbl, "setStyleSheet"):
            self.binder_title_lbl.setStyleSheet(
                f"color: {t['text_muted']}; font-size: 10px; font-weight: 700; letter-spacing: 0.8px;"
            )
        if hasattr(self, "breadcrumb_path_lbl") and self.breadcrumb_path_lbl is not None and hasattr(self.breadcrumb_path_lbl, "setStyleSheet"):
            self.breadcrumb_path_lbl.setStyleSheet(
                f"color: {t['text_muted']}; font-size: 12px; font-weight: 500;"
            )
        if hasattr(self, "binder_collection_combo") and self.binder_collection_combo is not None:
            self.binder_collection_combo.setStyleSheet(
                f"background-color: {t['input_bg']}; color: {t['text']}; border: 1px solid {t['border']}; border-radius: 5px; padding: 3px 8px;"
            )
        compact_tb_css = (
            f"QToolButton {{ background: transparent; color: {t['text_muted']}; border: 1px solid transparent; "
            f"border-radius: 5px; padding: 2px 7px; font-size: 12px; font-weight: 500; }}"
            f"QToolButton:hover {{ background: {t['hover_bg']}; color: {t['text']}; border-color: {t['border']}; }}"
            f"QToolButton::menu-indicator {{ image: none; }}"
        )
        for tb_attr in ("btn_binder_compact_menu", "btn_minimal_export", "btn_minimal_more"):
            tb = getattr(self, tb_attr, None)
            if tb is not None and hasattr(tb, "setStyleSheet"):
                tb.setStyleSheet(compact_tb_css)

        # Propagate theme to every tab, editor, binder, and dock panel
        theme_targets = (
            "editor_tab",
            "latex_editor_tab",
            "docx_tab",
            "scrivenings_tab",
            "split_editor_pane",
            "corkboard",
            "outliner",
            "plottr_tab",
            "ref_tab",
            "diff_tab",
            "chars_tab",
            "data_studio_tab",
            "inspector",
            "context_dock",
            "assistant_dock",
            "asset_shelf",
            "binder",
        )
        for attr in theme_targets:
            widget = getattr(self, attr, None)
            if widget is not None and hasattr(widget, "apply_theme"):
                try:
                    widget.apply_theme(self.is_dark_theme, mode=self.theme_mode)
                except TypeError:
                    widget.apply_theme(self.is_dark_theme)

    # ------------------------------------------------------------------
    # Auto-Save Recovery, Encrypted Vault & Clean Shutdown
    # ------------------------------------------------------------------

    def _on_auto_save_timer(self):
        if self.project and self.active_doc_id:
            journal = CrashRecoveryJournal(self.project.root_dir)
            active_item = self.project.items.get(self.active_doc_id)
            title = active_item.title if active_item else "Document"
            current_text = self._get_active_document_text(self.active_doc_id)
            journal.record_dirty_draft(self.active_doc_id, title, current_text)

    def _check_recovery(self):
        if not self.project:
            return
        journal = CrashRecoveryJournal(self.project.root_dir)
        if journal.has_pending_recovery():
            drafts = journal.get_recoverable_drafts()
            msg = (
                f"Multi-Writer detected {len(drafts)} unsaved document(s) from a previous session.\n"
                f"Would you like to recover your unsaved drafts?"
            )
            resp = QMessageBox.question(
                self,
                "Crash Recovery Available",
                msg,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if resp == QMessageBox.StandardButton.Yes:
                for doc_id, data in drafts.items():
                    if doc_id in self.project.items:
                        self.project.save_text(doc_id, data["content"], author=self.get_active_author())
                journal.clear_all(committed=True)
                if self.active_doc_id in drafts:
                    recovered_text = drafts[self.active_doc_id]["content"]
                    if self._get_doc_editor_mode(self.active_doc_id) == "latex":
                        self.latex_editor_tab.set_text(recovered_text)
                    else:
                        self.editor_tab.set_text(recovered_text)
                QMessageBox.information(self, "Recovered", "Drafts successfully restored!")
            else:
                journal.clear_all(committed=True)

    def _export_encrypted_vault(self):
        if not self.project:
            return
        password, ok = QInputDialog.getText(
            self, "Encrypt Project Vault", "Enter Vault Password (AES-256):", QLineEdit.EchoMode.Password
        )
        if not ok or not password:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Encrypted Vault", f"{self.project.title}.mwvault", "Multi-Writer Vault (*.mwvault)"
        )
        if path:
            try:
                self.save_project()
                VaultEncryption.export_project_to_vault(self.project.root_dir, password, path)
                QMessageBox.information(
                    self, "Vault Created", f"Project successfully encrypted and saved to:\n{path}"
                )
            except Exception as e:
                QMessageBox.critical(self, "Vault Error", f"Failed to encrypt vault:\n{e}")

    def _import_encrypted_vault(self):
        vault_path, _ = QFileDialog.getOpenFileName(
            self, "Open Encrypted Vault", "", "Multi-Writer Vault (*.mwvault)"
        )
        if not vault_path:
            return
        password, ok = QInputDialog.getText(
            self, "Decrypt Project Vault", "Enter Vault Password:", QLineEdit.EchoMode.Password
        )
        if not ok or not password:
            return
        dest_dir = QFileDialog.getExistingDirectory(self, "Select Directory to Restore Project Into")
        if not dest_dir:
            return
        try:
            VaultEncryption.import_vault_to_project(vault_path, password, dest_dir)
            self.open_project(dest_dir)
            QMessageBox.information(self, "Vault Decrypted", "Project successfully decrypted and opened!")
        except SecurityError as se:
            QMessageBox.critical(self, "Access Denied", str(se))
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to open vault:\n{e}")

    def closeEvent(self, event):
        # Stop all timers first so no deferred callback fires while the project/runtime tears down
        for timer_attr in (
            "recovery_timer",
            "save_debounce_timer",
            "_save_status_timer",
            "nlp_timer",
            "auto_version_timer",
        ):
            tmr = getattr(self, timer_attr, None)
            if tmr is not None and hasattr(tmr, "stop"):
                tmr.stop()
        if self.project:
            self._flush_pending_doc_write()
            has_unsaved = getattr(self.project, "_dirty", False) or getattr(
                getattr(self, "data_studio_tab", None), "_is_dirty", False
            )
            if has_unsaved:
                reply = QMessageBox.question(
                    self,
                    "Unsaved Changes",
                    "You have unsaved changes in your manuscript or dataset. Do you want to save before closing?",
                    QMessageBox.StandardButton.Save
                    | QMessageBox.StandardButton.Discard
                    | QMessageBox.StandardButton.Cancel,
                )
                if reply == QMessageBox.StandardButton.Save:
                    self.save_project()
                elif reply == QMessageBox.StandardButton.Cancel:
                    event.ignore()
                    return
            journal = CrashRecoveryJournal(self.project.root_dir)
            journal.clear_all(committed=True)
            if hasattr(self.project, "release_lock"):
                self.project.release_lock()
        self._save_preferences()
        if hasattr(self, "assistant_dock") and hasattr(self.assistant_dock, "shutdown_runtime"):
            self.assistant_dock.shutdown_runtime()
        super().closeEvent(event)


MainWindow = MultiWriterApp
