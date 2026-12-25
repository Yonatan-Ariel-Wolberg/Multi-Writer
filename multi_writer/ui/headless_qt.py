"""
Multi-Writer — Studio Shell: PySide6-First Qt Widget Facade & Headless Stubs
==============================================================================
Module:       multi_writer.ui.headless_qt
Layer:        Desktop UI — Qt6 / Headless Abstraction Layer
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: `multi_writer.ui.qt_compat` (LGPLv3 `PySide6` preferred; stdlib fallback)

Purpose:
    Centralizes Qt widget imports (via `multi_writer.ui.qt_compat`) and their
    lightweight headless stub counterparts so `main_window.py`, dialogs, and
    mixins stay modular and 100% testable in both desktop GUI and headless CI
    environments.

Security & Rootless Invariants:
    - Zero direct strong-copyleft Qt imports; degrades cleanly with zero X11 /
      Wayland display server dependencies.

Key Exports:
    - Normalized Qt6 widget/dialog/layout classes & headless stubs
"""

import importlib
from typing import Any, Dict, List, Optional, Tuple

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
    QT_BINDING,
    WEBENGINE_AVAILABLE,
    can_use_webengine,
)


def _load_qt_svg_symbols() -> Tuple[bool, Any, Any]:
    """Opportunistically load QtSvg (QSvgWidget, QSvgRenderer) for the active Qt binding."""
    if not QT_AVAILABLE or QT_BINDING not in ("PySide6", "PyQt6"):
        return False, None, None
    svg_widget = None
    svg_renderer = None
    try:
        mod_svg = importlib.import_module(f"{QT_BINDING}.QtSvg")
        svg_renderer = getattr(mod_svg, "QSvgRenderer", None)
        svg_widget = getattr(mod_svg, "QSvgWidget", None)
    except ImportError:
        mod_svg = None
    try:
        mod_svg_w = importlib.import_module(f"{QT_BINDING}.QtSvgWidgets")
        svg_widget = getattr(mod_svg_w, "QSvgWidget", svg_widget)
    except ImportError:
        mod_svg_w = None
    available = bool(svg_widget is not None or svg_renderer is not None)
    return available, svg_widget, svg_renderer


QTSVG_AVAILABLE, _REAL_QSVGWIDGET, _REAL_QSVGRENDERER = _load_qt_svg_symbols()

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
    QProgressBar = getattr(QtWidgets, "QProgressBar", QtWidgets.QWidget)
    QScrollArea = getattr(QtWidgets, "QScrollArea", QtWidgets.QWidget)
    QSvgWidget = _REAL_QSVGWIDGET
    QSvgRenderer = _REAL_QSVGRENDERER
    Qt = QtCore.Qt
    QEvent = getattr(QtCore, "QEvent", None)
    QTimer = QtCore.QTimer
    QStandardPaths = QtCore.QStandardPaths
    QSettings = QtCore.QSettings
    QUrl = QtCore.QUrl
    QAction = getattr(QtGui, "QAction", None) or getattr(QtWidgets, "QAction")
    QKeySequence = QtGui.QKeySequence
    QIcon = QtGui.QIcon
    QDesktopServices = QtGui.QDesktopServices
    _DummySignal = None
    _BaseHeadlessWidget = None
    _HeadlessStubWidget = None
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
            self._event_filters: List[Any] = []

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

        def installEventFilter(self, flt: Any):
            if flt not in self._event_filters:
                self._event_filters.append(flt)

        def removeEventFilter(self, flt: Any):
            if flt in self._event_filters:
                self._event_filters.remove(flt)

        def eventFilter(self, obj: Any, event: Any) -> bool:
            return False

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
            self._menu = None
            self.clicked = _DummySignal()

        def setText(self, text: str):
            self._text = str(text)

        def text(self) -> str:
            return self._text

        def setMenu(self, menu):
            self._menu = menu

        def menu(self):
            return self._menu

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
            self.returnPressed = _DummySignal()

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
            self._pixmap = None
            self._alignment = None

        def setText(self, text: str):
            self._text = str(text)

        def text(self) -> str:
            return self._text

        def setPixmap(self, pixmap: Any):
            self._pixmap = pixmap

        def pixmap(self) -> Any:
            return self._pixmap

        def setAlignment(self, alignment: Any):
            self._alignment = alignment

    class QMainWindow(_BaseHeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._window_title = ""
            self._window_icon = None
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

        def setWindowIcon(self, icon: Any):
            self._window_icon = icon

        def windowIcon(self) -> Any:
            return self._window_icon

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

        def shutdown(self, timeout_ms: int = 2000):
            self._shutdown_called = True
            self._shutdown_timeout_ms = int(timeout_ms)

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
            self.itemActivated = _DummySignal()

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

        def currentRow(self) -> int:
            return self._row

        def setCurrentRow(self, row: int):
            if 0 <= row < len(self._items):
                self._row = int(row)
            elif row < 0:
                self._row = -1

        def currentItem(self) -> Optional[QListWidgetItem]:
            if 0 <= self._row < len(self._items):
                return self._items[self._row]
            return None

    class QProgressBar(_BaseHeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._min = 0
            self._max = 100
            self._val = 0

        def setRange(self, lo: int, hi: int):
            self._min = int(lo)
            self._max = int(hi)

        def setValue(self, val: int):
            self._val = int(val)

        def value(self) -> int:
            return self._val

        def setTextVisible(self, *a):
            pass

    class QScrollArea(_BaseHeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._widget = None
            self._resizable = True

        def setWidgetResizable(self, val: bool):
            self._resizable = bool(val)

        def setWidget(self, w: Any):
            self._widget = w

        def widget(self) -> Any:
            return self._widget

        def setFrameShape(self, *a):
            pass

    class QSvgWidget(_BaseHeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._svg_data: bytes = b""

        def load(self, data: Any):
            if isinstance(data, str):
                self._svg_data = data.encode("utf-8")
            elif isinstance(data, (bytes, bytearray)):
                self._svg_data = bytes(data)
            else:
                self._svg_data = bytes(str(data), "utf-8")

        def svg_data(self) -> bytes:
            return self._svg_data

    class QSvgRenderer:
        def __init__(self, data: Any = None, *a, **k):
            self._svg_data: bytes = b""
            if data is not None:
                self.load(data)

        def load(self, data: Any) -> bool:
            if isinstance(data, str):
                self._svg_data = data.encode("utf-8")
            elif isinstance(data, (bytes, bytearray)):
                self._svg_data = bytes(data)
            else:
                self._svg_data = bytes(str(data), "utf-8")
            return b"<svg" in self._svg_data.lower()

        def isValid(self) -> bool:
            return b"<svg" in self._svg_data.lower()

        def render(self, *a, **k):
            pass

    class QEvent:
        class Type:
            KeyPress = 6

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

        class Key:
            Key_Up = 0x01000013
            Key_Down = 0x01000015
            Key_Return = 0x01000004
            Key_Enter = 0x01000005
            Key_Escape = 0x01000000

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
        _window_icon = None

        @staticmethod
        def instance():
            return None

        @staticmethod
        def focusWidget():
            return None

        @classmethod
        def setWindowIcon(cls, icon: Any):
            cls._window_icon = icon

        @classmethod
        def windowIcon(cls) -> Any:
            return cls._window_icon

    class _HeadlessStubWidget:
        """Feature-complete headless stand-in for editor/panel/dock tabs when Qt is absent."""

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
                "insert_note_to_research",
                "bookmark_activated",
                "comment_added",
                "request_add_comment",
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

        def set_text(self, text: str, *, preserve_undo: bool = False):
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

        def shutdown(self, timeout_ms: int = 2000):
            self._shutdown_called = True
            self._shutdown_timeout_ms = int(timeout_ms)
