"""
Main Application Window for Multi-Writer.
Harmonizes Overleaf, Scrivener, Markdown, DOCX, Zotero, Mendeley, Plottr, and Data Studio
inside a cohesive, VS Code / Scrivener-grade studio shell.
"""

import os
import re
import sys
import time
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

try:
    from PyQt6.QtWidgets import (
        QMainWindow,
        QWidget,
        QFrame,
        QHBoxLayout,
        QVBoxLayout,
        QSplitter,
        QTabWidget,
        QMenuBar,
        QMenu,
        QFileDialog,
        QMessageBox,
        QInputDialog,
        QApplication,
        QLineEdit,
        QLabel,
        QToolBar,
        QToolButton,
        QPushButton,
        QStatusBar,
        QSizePolicy,
        QDialog,
        QPlainTextEdit,
        QSpinBox,
        QFormLayout,
    )
    from PyQt6.QtCore import Qt, QTimer, QStandardPaths, QSettings, QUrl
    from PyQt6.QtGui import QAction, QKeySequence, QIcon, QDesktopServices
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False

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

        def exec(self):
            return 0

    class QPlainTextEdit(_BaseHeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._text = ""

        def setPlainText(self, t: str):
            self._text = str(t)

        def toPlainText(self) -> str:
            return self._text

        def setPlaceholderText(self, *a):
            pass

        def setMaximumHeight(self, *a):
            pass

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
from ..references.manager import ReferenceManager
from ..plottr.timeline import PlotTimelineData
from ..analysis.graphs import ManuscriptAnalytics
from ..analysis.grammar import OfflineGrammarChecker
from ..export.exporter import ManuscriptExporter
from ..core.security import VaultEncryption, SecurityError
from ..core.recovery import CrashRecoveryJournal
from ..core.snowflake_wizard import SnowflakeWizard
from ..scrivener.binder import BinderTreeWidget
from .theme import LIGHT_THEME, DARK_THEME, get_theme_tokens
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

        def apply_theme(self, dark: bool):
            self.last_theme_dark = bool(dark)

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
        self._is_dirty = False
        self.last_theme_dark: Optional[bool] = None

    def set_project(self, project: Any, folder_id: Optional[str] = None):
        self._project = project
        self._folder_id = folder_id

    def load_folder(self, project: Any, folder_id: Optional[str] = None):
        self._project = project
        self._folder_id = folder_id

    def save_changes(self):
        self._is_dirty = False

    def apply_theme(self, dark: bool):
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
        self.is_dark_theme: bool = True
        self.is_focus_mode: bool = False
        self.is_typewriter_mode: bool = False
        self.binder_visible: bool = True
        self.inspector_visible: bool = False
        self.current_workspace: str = "write"
        self.editor_zoom_delta: int = 0
        self.session_start_words: int = 0
        self.session_goal_words: int = 1000
        self.recent_projects: List[str] = []
        self.last_save_message: str = ""
        self._switching_workspace: bool = False
        self._pre_focus_binder_visible: bool = True
        self._pre_focus_inspector_visible: bool = False
        self._planning_folder_id: Optional[str] = None
        self._scrivenings_folder_id: Optional[str] = None
        self._docx_dirty_doc_id: Optional[str] = None
        self._docx_latest_text: Dict[str, str] = {}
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
        self.apply_theme(dark=self.is_dark_theme)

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
            self.is_dark_theme = _coerce_bool(settings.value("ui/is_dark_theme", True), default=True)
            saved_binder = _coerce_bool(settings.value("ui/binder_visible", True), default=True)
            saved_inspector = _coerce_bool(settings.value("ui/inspector_visible", False), default=False)
            saved_typewriter = _coerce_bool(settings.value("ui/typewriter_mode", False), default=False)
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
            self.set_typewriter_mode(saved_typewriter, persist=False)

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
            settings.setValue("ui/is_dark_theme", bool(self.is_dark_theme))
            settings.setValue("ui/binder_visible", bool(self.binder_visible))
            settings.setValue("ui/inspector_visible", bool(self.inspector_visible))
            settings.setValue("ui/typewriter_mode", bool(self.is_typewriter_mode))
            settings.setValue("ui/editor_zoom_delta", int(self.editor_zoom_delta))
            settings.setValue("writing/session_goal_words", int(self.session_goal_words))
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

        workspace_layout.addWidget(self.tabs, 1)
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

        # Timers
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

        # Focused Top Toolbar & Status Bar
        self._create_toolbar()
        self._create_statusbar()

    def _build_activity_rail(self) -> QFrame:
        rail = QFrame()
        rail.setObjectName("ActivityRail")
        rail.setFixedWidth(56)

        layout = QVBoxLayout(rail)
        layout.setContentsMargins(0, 6, 0, 8)
        layout.setSpacing(2)

        self.activity_buttons: Dict[str, QToolButton] = {}
        for key, label, glyph, tooltip in self.WORKSPACES:
            btn = QToolButton(rail)
            btn.setObjectName("ActivityButton")
            btn.setCheckable(True)
            btn.setText(f"{glyph}\n{label}")
            btn.setToolTip(tooltip)
            btn.setFixedHeight(48)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(lambda _checked=False, ws=key: self.set_workspace(ws))
            layout.addWidget(btn)
            self.activity_buttons[key] = btn

        layout.addStretch(1)

        # Bottom Utility Controls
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
        self.btn_rail_theme.setText("🌓")
        self.btn_rail_theme.setToolTip("Toggle Dark / Light Theme (Ctrl+Shift+T)")
        self.btn_rail_theme.setFixedHeight(36)
        self.btn_rail_theme.clicked.connect(self.toggle_theme)
        layout.addWidget(self.btn_rail_theme)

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
        panel.setMinimumWidth(190)

        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Binder Header: Project Title + Quick Action Toolbar
        self.binder_header = QFrame(panel)
        self.binder_header.setObjectName("BinderHeader")
        hdr_layout = QVBoxLayout(self.binder_header)
        hdr_layout.setContentsMargins(8, 8, 8, 6)
        hdr_layout.setSpacing(5)

        self.binder_title_lbl = QLabel("PROJECT BINDER")
        self.binder_title_lbl.setStyleSheet("font-size: 11px; font-weight: 700; letter-spacing: 0.5px;")
        hdr_layout.addWidget(self.binder_title_lbl)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(2)

        self.btn_binder_add_doc = QPushButton("+Doc")
        self.btn_binder_add_doc.setProperty("variant", "subtle")
        self.btn_binder_add_doc.setToolTip("New Document in Binder")
        btn_row.addWidget(self.btn_binder_add_doc)

        self.btn_binder_add_folder = QPushButton("+Folder")
        self.btn_binder_add_folder.setProperty("variant", "subtle")
        self.btn_binder_add_folder.setToolTip("New Folder in Binder")
        btn_row.addWidget(self.btn_binder_add_folder)

        self.btn_binder_rename = QPushButton("Rename")
        self.btn_binder_rename.setProperty("variant", "subtle")
        self.btn_binder_rename.setToolTip("Rename Selected Item")
        btn_row.addWidget(self.btn_binder_rename)

        self.btn_binder_delete = QPushButton("Delete")
        self.btn_binder_delete.setProperty("variant", "subtle")
        self.btn_binder_delete.setToolTip("Move Selected Item to Trash")
        btn_row.addWidget(self.btn_binder_delete)

        btn_row.addStretch(1)
        hdr_layout.addLayout(btn_row)
        layout.addWidget(self.binder_header)

        # Inline Binder Search Filter
        search_wrap = QWidget(panel)
        search_layout = QHBoxLayout(search_wrap)
        search_layout.setContentsMargins(6, 6, 6, 4)
        search_layout.setSpacing(0)

        self.binder_search = QLineEdit()
        self.binder_search.setPlaceholderText("🔍 Filter binder...")
        if hasattr(self.binder_search, "setClearButtonEnabled"):
            self.binder_search.setClearButtonEnabled(True)
        self.binder_search.textChanged.connect(self._on_binder_filter_changed)
        search_layout.addWidget(self.binder_search)
        layout.addWidget(search_wrap)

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
        layout.setContentsMargins(12, 5, 10, 5)
        layout.setSpacing(8)

        self.breadcrumb_path_lbl = QLabel("My Manuscript")
        self.breadcrumb_path_lbl.setStyleSheet("font-size: 12px; font-weight: 500;")
        layout.addWidget(self.breadcrumb_path_lbl)

        layout.addStretch(1)

        self.breadcrumb_mode_pill = QLabel("Markdown")
        self.breadcrumb_mode_pill.setObjectName("BreadcrumbModePill")
        layout.addWidget(self.breadcrumb_mode_pill)

        self.btn_open_folder = QPushButton("📂 Open Folder")
        self.btn_open_folder.setProperty("variant", "subtle")
        self.btn_open_folder.setToolTip("Reveal project directory in system file explorer")
        self.btn_open_folder.clicked.connect(self.open_project_folder)
        layout.addWidget(self.btn_open_folder)

        return bar

    def _create_toolbar(self):
        self.main_toolbar = self.addToolBar("Quick Actions")
        self.main_toolbar.setMovable(False)

        act_save = QAction("💾 Save", self)
        act_save.setToolTip("Save all manuscripts, datasets, references, and plots (Ctrl+S)")
        act_save.triggered.connect(lambda: self.save_project())
        self.main_toolbar.addAction(act_save)

        act_add_doc = QAction("➕ Section", self)
        act_add_doc.setToolTip("Add new draft document to Binder")
        act_add_doc.triggered.connect(self._prompt_add_document)
        self.main_toolbar.addAction(act_add_doc)

        act_find = QAction("🔎 Find", self)
        act_find.setToolTip("Find in active editor (Ctrl+F)")
        act_find.triggered.connect(lambda: self.open_find_in_active_editor(show_replace=False))
        self.main_toolbar.addAction(act_find)

        self.main_toolbar.addSeparator()

        act_snap = QAction("📷 Snapshot", self)
        act_snap.setToolTip("Capture immutable manuscript snapshot (Ctrl+Shift+S)")
        act_snap.triggered.connect(self._take_quick_snapshot)
        self.main_toolbar.addAction(act_snap)

        act_cite = QAction("📚 Citation", self)
        act_cite.setToolTip("Insert BibTeX reference citation (Ctrl+Shift+C)")
        act_cite.triggered.connect(self.show_citation_picker)
        self.main_toolbar.addAction(act_cite)

        self.main_toolbar.addSeparator()

        # Compact Export Dropdown Menu
        self.btn_export_menu = QToolButton(self)
        self.btn_export_menu.setText("📤 Export ▾")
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

        act_exp_vault = QAction("🔐 Encrypted Vault (.mwvault)...", self)
        act_exp_vault.triggered.connect(self._export_encrypted_vault)
        export_menu.addAction(act_exp_vault)

        self.btn_export_menu.setMenu(export_menu)
        self.main_toolbar.addWidget(self.btn_export_menu)

    def _create_statusbar(self):
        sb = self.statusBar()
        t = get_theme_tokens(self.is_dark_theme)

        self.status_lbl = QLabel("● Ready")
        self.status_lbl.setStyleSheet(f"color: {t['success']}; font-weight: 600; padding: 0 10px;")

        self.stats_chip = QLabel("0 words • 0 chars")
        self.stats_chip.setStyleSheet(f"color: {t['text_muted']}; padding: 0 10px;")

        self.goal_chip = QLabel(f"🎯 +0 / {self.session_goal_words:,} session")
        self.goal_chip.setStyleSheet(f"color: {t['text_muted']}; font-weight: 500; padding: 0 10px;")

        self.vault_chip = QLabel("🛡️ 100% Offline Vault")
        self.vault_chip.setStyleSheet(f"color: {t['accent_hover']}; font-weight: 500; padding: 0 10px;")

        sb.addWidget(self.status_lbl)
        sb.addWidget(self.stats_chip)
        sb.addWidget(self.goal_chip)
        sb.addPermanentWidget(self.vault_chip)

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
        if dest is getattr(self, "docx_tab", None):
            self._sync_active_doc_to_docx()
        elif dest is getattr(self, "scrivenings_tab", None):
            self._flush_pending_doc_write()
            self._refresh_scrivenings()
        elif dest in (getattr(self, "editor_tab", None), getattr(self, "latex_editor_tab", None)):
            self._refresh_active_editor_from_disk_if_synced(dest)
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
        if widget is getattr(self, "docx_tab", None):
            self._sync_active_doc_to_docx()
        elif widget is getattr(self, "scrivenings_tab", None):
            self._flush_pending_doc_write()
            self._refresh_scrivenings()
        elif widget in (getattr(self, "editor_tab", None), getattr(self, "latex_editor_tab", None)):
            self._refresh_active_editor_from_disk_if_synced(widget)
        self._update_breadcrumb()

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
        text = self._get_active_document_text(self.active_doc_id)
        if self._get_doc_editor_mode(self.active_doc_id) == "latex" and text.strip():
            try:
                text = ManuscriptExporter.import_latex(text).get("content", text)
            except Exception:
                pass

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
        """Receive live edits from Word (DOCX) Studio and persist back to the bound Binder item."""
        if not self.project or not item_id or item_id not in self.project.items:
            return
        self._docx_dirty_doc_id = item_id
        self._docx_latest_text[item_id] = text
        self._pending_save_doc_id = item_id
        self._pending_save_text = text
        if hasattr(self, "save_debounce_timer") and self.save_debounce_timer is not None:
            self.save_debounce_timer.start(800)
        self._mark_modified()

        words = len(text.split()) if text else 0
        chars = len(text)
        if hasattr(self, "stats_chip") and self.stats_chip is not None:
            self.stats_chip.setText(f"{words:,} words • {chars:,} chars")
        self.update_session_goal_chip()

    def _refresh_active_editor_from_disk_if_synced(self, target_widget: Any) -> None:
        """Refresh Markdown/LaTeX editor when returning from Word or Scrivenings after edits."""
        if not self.project or not self.active_doc_id:
            return
        scriv = getattr(self, "scrivenings_tab", None)
        scriv_synced = False
        if scriv is not None and getattr(scriv, "_is_dirty", False) and hasattr(scriv, "save_changes"):
            scriv.save_changes()
            scriv_synced = True
        if self._pending_save_doc_id == self.active_doc_id:
            self._flush_pending_doc_write()
        if scriv_synced or self._docx_dirty_doc_id == self.active_doc_id:
            fresh_text = self.project.get_text(self.active_doc_id)
            if target_widget is getattr(self, "editor_tab", None):
                self.editor_tab.set_text(fresh_text)
            elif target_widget is getattr(self, "latex_editor_tab", None):
                self.latex_editor_tab.set_text(fresh_text)
            self._docx_dirty_doc_id = None
            self._docx_latest_text.pop(self.active_doc_id, None)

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
        self.project.save_text(doc.id, starter)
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
        if self.project:
            self.setWindowTitle(f"Multi-Writer — {self.project.title}")
        self._refresh_assistant_project_index()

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
            self.breadcrumb_path_lbl.setText("  ▸  ".join(self._build_doc_breadcrumb_segments()))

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

        # Encrypted Vault submenu
        menu_vault = menu_file.addMenu("Encrypted Vault")

        act_export_vault = QAction("Export to Encrypted Vault (.mwvault)...", self)
        act_export_vault.triggered.connect(self._export_encrypted_vault)
        menu_vault.addAction(act_export_vault)

        act_import_vault = QAction("Open Encrypted Vault (.mwvault)...", self)
        act_import_vault.triggered.connect(self._import_encrypted_vault)
        menu_vault.addAction(act_import_vault)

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

        act_toggle_theme = QAction("Toggle Dark / Light Theme", self)
        act_toggle_theme.setShortcut(QKeySequence("Ctrl+Shift+T"))
        act_toggle_theme.triggered.connect(self.toggle_theme)
        menu_view.addAction(act_toggle_theme)

        # --- &Tools Menu ---
        menu_tools = mb.addMenu("&Tools")

        act_grammar = QAction("Offline Grammar Check", self)
        act_grammar.triggered.connect(self._check_grammar)
        menu_tools.addAction(act_grammar)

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

    def _apply_zoom_delta(self, delta: int) -> None:
        steps = abs(delta)
        method = "zoom_in" if delta > 0 else "zoom_out"
        for ed in self._editor_tabs():
            if hasattr(ed, method):
                for _ in range(steps):
                    getattr(ed, method)()

    def zoom_in(self) -> None:
        if self.editor_zoom_delta < 14:
            self.editor_zoom_delta += 1
            for ed in self._editor_tabs():
                if hasattr(ed, "zoom_in"):
                    ed.zoom_in()
            self._save_preferences()

    def zoom_out(self) -> None:
        if self.editor_zoom_delta > -4:
            self.editor_zoom_delta -= 1
            for ed in self._editor_tabs():
                if hasattr(ed, "zoom_out"):
                    ed.zoom_out()
            self._save_preferences()

    def zoom_reset(self) -> None:
        self.editor_zoom_delta = 0
        for ed in self._editor_tabs():
            if hasattr(ed, "zoom_reset"):
                ed.zoom_reset()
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
            if self._get_doc_editor_mode(self.active_doc_id) == "latex":
                self.latex_editor_tab.set_text(fresh)
            else:
                self.editor_tab.set_text(fresh)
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
            self.project.save_text(self.active_doc_id, self._get_active_document_text(self.active_doc_id))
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
            self.goal_chip.setText(f"🎯 +{delta:,} / {goal:,} session")
            if hasattr(self.goal_chip, "setStyleSheet"):
                t = get_theme_tokens(self.is_dark_theme)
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
            self.project.save_text(doc.id, f"# {title.strip()}\n\nBegin writing here...\n")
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
        self.update_session_goal_chip(self.session_start_words)
        self.setWindowTitle(f"Multi-Writer — {self.project.title}")
        self._update_breadcrumb()
        self.add_recent_project(self.project.root_dir)
        self._refresh_assistant_project_index()
        return True

    def open_project(self, directory: str) -> bool:
        prev_project = self.project
        try:
            candidate = MultiWriterProject(directory)
            candidate.load()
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
        self.update_session_goal_chip(self.session_start_words)
        self.setWindowTitle(f"Multi-Writer — {self.project.title}")
        self._update_breadcrumb()
        self.add_recent_project(self.project.root_dir)
        self._refresh_assistant_project_index()
        self._check_recovery()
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
            self.project.save_text(self._pending_save_doc_id, self._pending_save_text)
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
        t = get_theme_tokens(self.is_dark_theme)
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
            if self._get_doc_editor_mode(self.active_doc_id) == "latex":
                self.latex_editor_tab.set_text(fresh_text)
            else:
                self.editor_tab.set_text(fresh_text)
            self._docx_dirty_doc_id = None
            self._docx_latest_text.pop(self.active_doc_id, None)
        elif self.active_doc_id:
            active_text = self._get_active_document_text(self.active_doc_id)
            self.project.save_text(self.active_doc_id, active_text)
        if hasattr(self, "plottr_tab") and hasattr(self.plottr_tab, "save_to_project"):
            self.plottr_tab.save_to_project()
        if hasattr(self, "data_studio_tab") and hasattr(self.data_studio_tab, "save_to_project"):
            self.data_studio_tab.save_to_project()
        self.project.save()
        self.ref_manager.save()
        CrashRecoveryJournal(self.project.root_dir).clear_all(committed=True)
        self.setWindowTitle(f"Multi-Writer — {self.project.title}")
        self.update_session_goal_chip()
        self._refresh_assistant_project_index()

        # Non-blocking status confirmation (zero modal popup on Ctrl+S!)
        self.last_save_message = "Saved — manuscripts, datasets, references, and plots."
        timestamp = time.strftime("%H:%M:%S")
        if hasattr(self, "status_lbl") and self.status_lbl is not None:
            t = get_theme_tokens(self.is_dark_theme)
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
        self._flush_pending_doc_write()
        if self.active_doc_id and self.active_doc_id != item_id:
            prev_text = self._get_active_document_text(self.active_doc_id)
            self.project.save_text(self.active_doc_id, prev_text)

        self.active_doc_id = item_id
        text = self.project.get_text(item_id)
        if text.strip().startswith("\\documentclass") or "\\begin{document}" in text:
            self._doc_editor_modes[item_id] = "latex"
            self.latex_editor_tab.set_text(text)
            if hasattr(self, "_workspace_tabs"):
                self.set_workspace("write", target_widget=self.latex_editor_tab)
            else:
                self.tabs.setCurrentWidget(self.latex_editor_tab)
        else:
            self._doc_editor_modes[item_id] = "markdown"
            self.editor_tab.set_text(text)
            if hasattr(self, "_workspace_tabs"):
                self.set_workspace("write", target_widget=self.editor_tab)
            else:
                self.tabs.setCurrentWidget(self.editor_tab)

        self.inspector.load_item(self.project, item_id)
        self.context_dock.analyze_text(text)
        if hasattr(self, "diff_tab") and hasattr(self.diff_tab, "set_active_document"):
            self.diff_tab.set_active_document(item_id)

        words = len(text.split()) if text else 0
        chars = len(text)
        if hasattr(self, "stats_chip") and self.stats_chip is not None:
            self.stats_chip.setText(f"{words:,} words • {chars:,} chars")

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
            self._mark_modified()

            words = len(txt.split()) if txt else 0
            chars = len(txt)
            if hasattr(self, "stats_chip") and self.stats_chip is not None:
                self.stats_chip.setText(f"{words:,} words • {chars:,} chars")
            self.update_session_goal_chip()

    def _mark_modified(self):
        if self.project:
            self.project._dirty = True
            title = self.project.title or "Manuscript"
            self.setWindowTitle(f"Multi-Writer — {title}*")
            if hasattr(self, "_save_status_timer") and self._save_status_timer is not None:
                self._save_status_timer.stop()
            if hasattr(self, "status_lbl") and self.status_lbl is not None:
                t = get_theme_tokens(self.is_dark_theme)
                self.status_lbl.setText("● Modified")
                if hasattr(self.status_lbl, "setStyleSheet"):
                    self.status_lbl.setStyleSheet(f"color: {t['warning']}; font-weight: 600; padding: 0 10px;")

    def _trigger_nlp_analysis(self):
        if self.active_doc_id and self.project:
            self.context_dock.analyze_text(self._get_active_document_text(self.active_doc_id))

    def _on_snapshot_restored(self, item_id: str):
        if item_id == self.active_doc_id and self.project:
            restored = self.project.get_text(item_id)
            if self._get_doc_editor_mode(item_id) == "latex":
                self.latex_editor_tab.set_text(restored)
            else:
                self.editor_tab.set_text(restored)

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
            self.set_workspace("write", target_widget=self.latex_editor_tab)
        else:
            self.editor_tab.insert_text_at_cursor(citation_str)
            self.set_workspace("write", target_widget=self.editor_tab)

    def _on_latex_text_changed(self):
        if self.project and self.active_doc_id:
            txt = self.latex_editor_tab.get_text()
            self._doc_editor_modes[self.active_doc_id] = "latex"
            if self._docx_dirty_doc_id == self.active_doc_id:
                self._docx_dirty_doc_id = None
            self._docx_latest_text.pop(self.active_doc_id, None)
            self._pending_save_doc_id = self.active_doc_id
            self._pending_save_text = txt
            self.save_debounce_timer.start(800)
            self._mark_modified()

            words = len(txt.split()) if txt else 0
            chars = len(txt)
            if hasattr(self, "stats_chip") and self.stats_chip is not None:
                self.stats_chip.setText(f"{words:,} words • {chars:,} chars")
            self.update_session_goal_chip()

    def _transfer_to_latex(self, md_text: str):
        """Converts Markdown manuscript into Overleaf LaTeX and opens LaTeX Editor tab."""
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
        self.set_workspace("write", target_widget=self.latex_editor_tab)
        if hasattr(self, "status_lbl") and self.status_lbl is not None:
            self.status_lbl.setText("● Converted to Overleaf LaTeX")
            if hasattr(self.status_lbl, "setStyleSheet"):
                self.status_lbl.setStyleSheet("color: #38bdf8; font-weight: 600; padding: 0 10px;")

    def _transfer_to_markdown(self, latex_text: str):
        """Converts Overleaf LaTeX manuscript into Markdown and opens Markdown Editor tab."""
        parsed = ManuscriptExporter.import_latex(latex_text)
        md_content = parsed.get("content", "")
        if self.active_doc_id:
            self._doc_editor_modes[self.active_doc_id] = "markdown"
        self.editor_tab.set_text(md_content)
        self.set_workspace("write", target_widget=self.editor_tab)
        if hasattr(self, "status_lbl") and self.status_lbl is not None:
            self.status_lbl.setText("● Converted to Markdown")
            if hasattr(self.status_lbl, "setStyleSheet"):
                self.status_lbl.setStyleSheet("color: #38bdf8; font-weight: 600; padding: 0 10px;")

    def _insert_data_to_markdown_editor(self, text: str):
        if hasattr(self, "editor_tab") and self.editor_tab:
            self.editor_tab.insert_text_at_cursor(text)
            self.set_workspace("write", target_widget=self.editor_tab)

    def _insert_data_to_latex_editor(self, text: str):
        if hasattr(self, "latex_editor_tab") and self.latex_editor_tab:
            self.latex_editor_tab.insert_text_at_cursor(text)
            self.set_workspace("write", target_widget=self.latex_editor_tab)

    def _insert_data_to_docx_editor(self, text: str):
        if hasattr(self, "docx_tab") and self.docx_tab:
            if hasattr(self.docx_tab, "editor") and hasattr(self.docx_tab.editor, "textCursor"):
                self.docx_tab.editor.textCursor().insertText(text)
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
        self.project.save_text(doc.id, text)
        self.project.save()
        self.binder.load_project(self.project)
        self._open_document_by_id(doc.id)

    def _take_quick_snapshot(self):
        if not self.project or not self.active_doc_id:
            return
        self._flush_pending_doc_write()
        note, ok = QInputDialog.getText(self, "Document Snapshot", "Version Note:")
        if ok:
            self.project.take_snapshot(self.active_doc_id, note=note)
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
                        self.project.save_text(self.active_doc_id, res["content"])
                    self.binder.load_project(self.project)
                self.editor_tab.set_text(res["content"])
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
                        self.project.save_text(self.active_doc_id, res["content"])
                    self.binder.load_project(self.project)
                self.editor_tab.set_text(res["content"])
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
                self.main_toolbar.setVisible(True)
            self.set_binder_visible(self._pre_focus_binder_visible)
            self.set_inspector_visible(self._pre_focus_inspector_visible)
            self.showNormal()

        if hasattr(self, "btn_rail_focus") and self.btn_rail_focus is not None:
            self.btn_rail_focus.setChecked(self.is_focus_mode)

    def toggle_theme(self):
        self.apply_theme(not self.is_dark_theme)
        self._save_preferences()

    def apply_theme(self, dark: bool):
        self.is_dark_theme = bool(dark)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(DARK_THEME if self.is_dark_theme else LIGHT_THEME)

        t = get_theme_tokens(self.is_dark_theme)
        if hasattr(self, "status_lbl") and self.status_lbl is not None and hasattr(self.status_lbl, "setStyleSheet"):
            is_dirty = bool(self.project and getattr(self.project, "_dirty", False))
            color = t["warning"] if is_dirty else t["success"]
            self.status_lbl.setStyleSheet(f"color: {color}; font-weight: 600; padding: 0 10px;")
        if hasattr(self, "stats_chip") and self.stats_chip is not None and hasattr(self.stats_chip, "setStyleSheet"):
            self.stats_chip.setStyleSheet(f"color: {t['text_muted']}; padding: 0 10px;")
        if hasattr(self, "goal_chip") and self.goal_chip is not None:
            self.update_session_goal_chip()
        if hasattr(self, "vault_chip") and self.vault_chip is not None and hasattr(self.vault_chip, "setStyleSheet"):
            self.vault_chip.setStyleSheet(f"color: {t['accent_hover']}; font-weight: 500; padding: 0 10px;")

        # Propagate theme to every tab, editor, binder, and dock panel
        theme_targets = (
            "editor_tab",
            "latex_editor_tab",
            "docx_tab",
            "scrivenings_tab",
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
                        self.project.save_text(doc_id, data["content"])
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
        self._save_preferences()
        if hasattr(self, "assistant_dock") and hasattr(self.assistant_dock, "shutdown_runtime"):
            self.assistant_dock.shutdown_runtime()
        super().closeEvent(event)
