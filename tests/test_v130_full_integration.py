"""
Comprehensive Multi-Writer v1.3.0 Full Shell & Parity Integration Test Suite.

Validates:
  1. LGPLv3 PySide6-first `qt_compat` migration across `assistant_pane.py`, `main_window.py`,
     and `compile_dialog.py` (zero direct `PyQt6` imports, `PYQT_AVAILABLE` preserved,
     offscreen `QWebEngineView` strictly blocked via `can_use_webengine()`, and mocked
     PySide6-only reload verification with `PyQt6` absent).
  2. `AntigravityDock` pure Apache-2.0 defaults (`smollm2:1.7b`, `smollm2:360m`,
     `granite3.1-dense:2b`), Offline Ollama Skill Picker (all 7 built-in skills + custom
     `<project>/ai_skills/*.md` CRUD), and `run_selected_skill()`.
  3. `MainWindow` / `MultiWriterApp` v1.3.0 parity features:
     - Dual Split Editor (`toggle_split_editor`, primary <-> split live sync & secondary doc edit)
     - Knowledge Graph & Visual Canvas (`KnowledgeGraphEngine` / `KnowledgeGraphDialog`)
     - Aeon Chronology Timeline & Paradox Checker (`ChronologyEngine` / `ChronologyTimelineDialog`)
     - Manuskript Word-Frequency Heatmap (`WordFrequencyAnalyzer` / `WordFrequencyDialog`)
     - Margin Comments & Track Changes (`ReviewManager` / `ReviewCommentsDialog`)
     - Hemingway / Vale Readability & Style Linter (`ReadabilityStyleLinter` / `ReadabilityLinterDialog`)
     - Deadline Word-Goal Scheduler (`WritingLogTracker` + status bar daily pace chip)
     - Binder Smart Collections selector (`BinderTreeWidget` collections filter)
     - Automatic Rolling Autosave File Versioning (5-min timer + on-save SHA-256 deduplicated
       snapshots, opt-out toggle preserving manual `Ctrl+Shift+S`)
     - Clean startup & shutdown (`_dirty = False`, zero blocking startup popups)
  4. `CompileDialog` multi-format publishing targets (EPUB 3, Fountain Screenplay PDF,
     LaTeX Beamer, Reveal.js Offline HTML, Typst, LaTeX, DOCX, Dual-Engine Parity) and
     strictly opt-in Quarto `{python}/{r}` chunk execution (default `False`).
"""

import ast
import importlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
import urllib.error
import zipfile
from unittest import mock

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multi_writer.ai.offline_ai import (
    DEFAULT_OFFLINE_MODEL,
    ManagedOllamaRuntime,
    SAFE_OFFLINE_MODELS,
)
from multi_writer.core.project import MultiWriterProject
from multi_writer.references.manager import ReferenceItem, ReferenceManager
from multi_writer.ui import assistant_pane as assistant_pane_mod
from multi_writer.ui import compile_dialog as compile_dialog_mod
from multi_writer.ui import main_window as main_window_mod
from multi_writer.ui import qt_compat as qt_compat_mod


_QT_APP = None


def _ensure_qt_app_if_available():
    global _QT_APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if main_window_mod.QT_AVAILABLE:
        app = main_window_mod.QApplication.instance()
        if app is None:
            app = main_window_mod.QApplication([])
        _QT_APP = app
        return app
    return None


class _InMemorySettings:
    """Isolated per-test QSettings stub preventing host user-preference bleed."""

    def __init__(self, initial=None):
        self._store = dict(initial or {})

    def value(self, key, defaultValue=None, *args, **kwargs):
        return self._store.get(key, defaultValue)

    def setValue(self, key, val):
        self._store[key] = val

    def sync(self):
        pass


def _make_mock_http_response(payload_dict, status=200):
    raw_bytes = json.dumps(payload_dict).encode("utf-8")

    class _FakeResponse:
        def __init__(self):
            self.status = status
            self._buf = io.BytesIO(raw_bytes)

        def read(self):
            return self._buf.read()

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    return _FakeResponse()


class _MainWindowTestMixin:
    def _make_isolated_app(self, proj_dir, settings_store=None):
        mem_settings = _InMemorySettings(settings_store)
        with mock.patch.object(
            main_window_mod.MultiWriterApp,
            "_create_settings",
            staticmethod(lambda: mem_settings),
        ):
            app = main_window_mod.MultiWriterApp(project_path=proj_dir)
        return app, mem_settings

    def _cleanup_app(self, app):
        for timer_attr in (
            "recovery_timer",
            "save_debounce_timer",
            "_save_status_timer",
            "nlp_timer",
            "auto_version_timer",
        ):
            tmr = getattr(app, timer_attr, None)
            if tmr is not None and hasattr(tmr, "stop"):
                tmr.stop()
        if getattr(app, "project", None) is not None:
            app.project._dirty = False
        ds_tab = getattr(app, "data_studio_tab", None)
        if ds_tab is not None and hasattr(ds_tab, "_is_dirty"):
            ds_tab._is_dirty = False
        if main_window_mod.QT_AVAILABLE and hasattr(app, "deleteLater"):
            app.close()
            app.deleteLater()


def _build_mock_pyside6_package():
    """Creates a minimal functional pure-Python PySide6 stub package for PySide6-only tests."""

    class _SigBound:
        def __init__(self):
            self._cbs = []

        def connect(self, cb):
            if callable(cb) and cb not in self._cbs:
                self._cbs.append(cb)

        def disconnect(self, cb=None):
            if cb is None:
                self._cbs.clear()
            elif cb in self._cbs:
                self._cbs.remove(cb)

        def emit(self, *a, **k):
            for cb in list(self._cbs):
                cb(*a, **k)

    class _SigDesc:
        def __init__(self, *a, **k):
            self._attr = f"_ps_sig_{id(self)}"
            self._direct = _SigBound()

        def __set_name__(self, owner, name):
            self._attr = f"_ps_sig_{name}_{id(self)}"

        def __get__(self, inst, owner=None):
            if inst is None:
                return self
            b = inst.__dict__.get(self._attr)
            if b is None:
                b = _SigBound()
                inst.__dict__[self._attr] = b
            return b

        def connect(self, cb):
            self._direct.connect(cb)

        def emit(self, *a, **k):
            self._direct.emit(*a, **k)

    def _Slot(*a, **k):
        if len(a) == 1 and callable(a[0]) and not isinstance(a[0], type) and not k:
            return a[0]
        return lambda fn: fn

    class _Base:
        def __init__(self, *a, **k):
            self._text = str(a[0]) if a and isinstance(a[0], str) else ""
            self._title = self._text
            self._visible = True
            self._enabled = True
            self._stylesheet = ""
            self._tooltip = ""
            self._placeholder = ""
            self._props = {}
            self._blocked = False
            self._items = []
            self._row = -1
            self.clicked = _SigBound()
            self.toggled = _SigBound()
            self.stateChanged = _SigBound()
            self.textChanged = _SigBound()
            self.returnPressed = _SigBound()
            self.itemClicked = _SigBound()
            self.itemDoubleClicked = _SigBound()
            self.valueChanged = _SigBound()
            self.currentIndexChanged = _SigBound()
            self.currentTextChanged = _SigBound()

        def setWindowTitle(self, t):
            self._title = str(t)

        def windowTitle(self):
            return self._title

        def setObjectName(self, n):
            self._object_name = str(n)

        def objectName(self):
            return getattr(self, "_object_name", "")

        def resize(self, *a):
            pass

        def setAllowedAreas(self, *a):
            pass

        def setWidget(self, *a):
            pass

        def setContentsMargins(self, *a):
            pass

        def setSpacing(self, *a):
            pass

        def addWidget(self, *a, **k):
            pass

        def addLayout(self, *a, **k):
            pass

        def addRow(self, *a, **k):
            pass

        def addStretch(self, *a):
            pass

        def setProperty(self, k, v):
            self._props[k] = v

        def setStyleSheet(self, s):
            self._stylesheet = str(s)

        def styleSheet(self):
            return self._stylesheet

        def setToolTip(self, s):
            self._tooltip = str(s)

        def setPlaceholderText(self, s):
            self._placeholder = str(s)

        def setWordWrap(self, *a):
            pass

        def setVisible(self, v):
            self._visible = bool(v)

        def isVisible(self):
            return self._visible

        def isHidden(self):
            return not self._visible

        def setEnabled(self, v):
            self._enabled = bool(v)

        def isEnabled(self):
            return self._enabled

        def blockSignals(self, v):
            prev = self._blocked
            self._blocked = bool(v)
            return prev

        def setText(self, t):
            self._text = str(t)

        def text(self):
            return self._text

        def setPlainText(self, t):
            self._text = str(t)

        def toPlainText(self):
            return self._text

        def setMarkdown(self, t):
            self._text = str(t)

        def setHtml(self, h):
            self._text = str(h)

        def setReadOnly(self, *a):
            pass

        def setOpenExternalLinks(self, *a):
            pass

        def setMinimumHeight(self, *a):
            pass

        def setMaximumHeight(self, *a):
            pass

        def setFocus(self):
            pass

        def close(self):
            self._visible = False

        def accept(self):
            self._visible = False

        def reject(self):
            self._visible = False

        def exec(self):
            return 0

        def clear(self):
            self._items.clear()
            self._row = -1

        def addItem(self, it):
            if isinstance(it, str):
                it = _ListItem(it)
            self._items.append(it)

        def addItems(self, its):
            for it in its:
                self.addItem(it)

        def count(self):
            return len(self._items)

        def item(self, r):
            return self._items[r] if 0 <= r < len(self._items) else None

        def currentItem(self):
            return self._items[self._row] if 0 <= self._row < len(self._items) else None

    class _ListItem:
        def __init__(self, text=""):
            self._text = str(text)
            self._data = {}
            self._flags = 0
            self._check = 0

        def text(self):
            return self._text

        def setData(self, r, v):
            self._data[r] = v

        def data(self, r):
            return self._data.get(r)

        def flags(self):
            return self._flags

        def setFlags(self, f):
            self._flags = f

        def setCheckState(self, s):
            self._check = s

        def checkState(self):
            return self._check

    class _Combo(_Base):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._entries = []
            self._idx = -1

        def clear(self):
            self._entries.clear()
            self._idx = -1

        def addItem(self, lbl, data=None):
            self._entries.append((str(lbl), data))
            if self._idx == -1:
                self._idx = 0

        def count(self):
            return len(self._entries)

        def currentIndex(self):
            return self._idx

        def setCurrentIndex(self, idx):
            if 0 <= idx < len(self._entries):
                self._idx = idx

        def currentData(self):
            return self._entries[self._idx][1] if 0 <= self._idx < len(self._entries) else None

        def currentText(self):
            return self._entries[self._idx][0] if 0 <= self._idx < len(self._entries) else ""

        def itemData(self, idx):
            return self._entries[idx][1] if 0 <= idx < len(self._entries) else None

        def itemText(self, idx):
            return self._entries[idx][0] if 0 <= idx < len(self._entries) else ""

        def findData(self, val):
            for i, (_l, d) in enumerate(self._entries):
                if d == val:
                    return i
            return -1

    class _Spin(_Base):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._val = 0

        def setRange(self, lo, hi):
            self._lo, self._hi = lo, hi

        def setSingleStep(self, s):
            pass

        def setDecimals(self, d):
            pass

        def setSuffix(self, s):
            pass

        def setValue(self, v):
            self._val = v

        def value(self):
            return self._val

    class _Check(_Base):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._checked = False

        def isChecked(self):
            return self._checked

        def setChecked(self, v):
            self._checked = bool(v)

    class _Thread:
        def __init__(self, *a, **k):
            self._interrupted = False

        def requestInterruption(self):
            self._interrupted = True

        def isInterruptionRequested(self):
            return self._interrupted

        def isRunning(self):
            return False

        def wait(self, ms=0):
            return True

        def start(self):
            if hasattr(self, "run"):
                self.run()

    class _Qt:
        class DockWidgetArea:
            RightDockWidgetArea = 2
            LeftDockWidgetArea = 1

        class Orientation:
            Horizontal = 1
            Vertical = 2

        class ItemDataRole:
            UserRole = 256

        class ItemFlag:
            ItemIsUserCheckable = 16
            ItemIsEnabled = 32
            ItemIsSelectable = 1

        class CheckState:
            Unchecked = 0
            Checked = 2

        class TextElideMode:
            ElideRight = 1

    class _MsgBox:
        class StandardButton:
            Yes = 1
            No = 2
            Save = 4
            Discard = 8
            Cancel = 16

        @staticmethod
        def information(*a, **k):
            pass

        @staticmethod
        def warning(*a, **k):
            pass

        @staticmethod
        def critical(*a, **k):
            pass

        @staticmethod
        def question(*a, **k):
            return 2

    class _LineEdit(_Base):
        class EchoMode:
            Normal = 0
            Password = 2

    class _FileDialog:
        @staticmethod
        def getSaveFileName(*a, **k):
            return ("", "")

        @staticmethod
        def getOpenFileName(*a, **k):
            return ("", "")

        @staticmethod
        def getExistingDirectory(*a, **k):
            return ""

    class _InputDialog:
        @staticmethod
        def getText(*a, **k):
            return ("", False)

        @staticmethod
        def getInt(*a, **k):
            return (1000, False)

    webengine_ctor = mock.MagicMock(side_effect=AssertionError("QWebEngineView MUST NOT be instantiated offscreen!"))

    pyside6 = types.ModuleType("PySide6")
    widgets = types.ModuleType("PySide6.QtWidgets")
    core = types.ModuleType("PySide6.QtCore")
    gui = types.ModuleType("PySide6.QtGui")
    web_widgets = types.ModuleType("PySide6.QtWebEngineWidgets")
    web_core = types.ModuleType("PySide6.QtWebEngineCore")

    for name, cls in {
        "QDockWidget": _Base,
        "QWidget": _Base,
        "QFrame": _Base,
        "QDialog": _Base,
        "QMainWindow": _Base,
        "QVBoxLayout": _Base,
        "QHBoxLayout": _Base,
        "QFormLayout": _Base,
        "QSplitter": _Base,
        "QTabWidget": _Base,
        "QMenuBar": _Base,
        "QMenu": _Base,
        "QToolBar": _Base,
        "QToolButton": _Base,
        "QStatusBar": _Base,
        "QSizePolicy": types.SimpleNamespace(Policy=types.SimpleNamespace(Fixed=0, Preferred=5, Expanding=7)),
        "QLabel": _Base,
        "QListWidget": _Base,
        "QListWidgetItem": _ListItem,
        "QTreeWidget": _Base,
        "QTreeWidgetItem": _ListItem,
        "QTableWidget": _Base,
        "QTableWidgetItem": _ListItem,
        "QHeaderView": _Base,
        "QScrollArea": _Base,
        "QAbstractItemView": types.SimpleNamespace(
            DragDropMode=types.SimpleNamespace(InternalMove=1),
            SelectionMode=types.SimpleNamespace(ExtendedSelection=3),
            EditTrigger=types.SimpleNamespace(NoEditTriggers=0),
            SelectionBehavior=types.SimpleNamespace(SelectRows=1),
        ),
        "QPushButton": _Base,
        "QTextBrowser": _Base,
        "QTextEdit": _Base,
        "QPlainTextEdit": _Base,
        "QLineEdit": _LineEdit,
        "QComboBox": _Combo,
        "QSpinBox": _Spin,
        "QDoubleSpinBox": _Spin,
        "QCheckBox": _Check,
        "QCompleter": _Base,
        "QInputDialog": _InputDialog,
        "QMessageBox": _MsgBox,
        "QFileDialog": _FileDialog,
        "QApplication": types.SimpleNamespace(instance=staticmethod(lambda: None), focusWidget=staticmethod(lambda: None)),
    }.items():
        setattr(widgets, name, cls)

    # Dynamic fallback for any additional Qt classes imported by sub-widgets under PySide6-only reload
    widgets.__getattr__ = lambda _name: _Base
    core.Qt = _Qt
    core.QThread = _Thread
    core.Signal = _SigDesc
    core.Slot = _Slot
    core.QTimer = _Base
    core.QStandardPaths = types.SimpleNamespace(writableLocation=staticmethod(lambda *a: ""))
    core.QSettings = _InMemorySettings
    core.QUrl = types.SimpleNamespace(fromLocalFile=staticmethod(lambda p: p))
    core.__getattr__ = lambda _name: _Base

    gui.QAction = _Base
    gui.QKeySequence = types.SimpleNamespace(StandardKey=types.SimpleNamespace(Open=1, Save=2, Quit=3))
    gui.QIcon = _Base
    gui.QDesktopServices = types.SimpleNamespace(openUrl=staticmethod(lambda *a: False))
    gui.__getattr__ = lambda _name: _Base

    web_widgets.QWebEngineView = webengine_ctor
    web_core.QWebEngineSettings = object

    pyside6.QtWidgets = widgets
    pyside6.QtCore = core
    pyside6.QtGui = gui
    pyside6.QtWebEngineWidgets = web_widgets
    pyside6.QtWebEngineCore = web_core

    return {
        "PySide6": pyside6,
        "PySide6.QtWidgets": widgets,
        "PySide6.QtCore": core,
        "PySide6.QtGui": gui,
        "PySide6.QtWebEngineWidgets": web_widgets,
        "PySide6.QtWebEngineCore": web_core,
    }, webengine_ctor


class TestPySide6QtCompatAndOffscreenSafety(unittest.TestCase):
    """Validates LGPLv3 PySide6-first qt_compat migration, Phase-0 AST invariants & offscreen safety."""

    def test_zero_direct_pyqt6_imports_and_phase0_ast_invariants_in_owned_ui_files(self):
        ui_files = (
            os.path.join(REPO_ROOT, "multi_writer", "ui", "assistant_pane.py"),
            os.path.join(REPO_ROOT, "multi_writer", "ui", "main_window.py"),
            os.path.join(REPO_ROOT, "multi_writer", "ui", "compile_dialog.py"),
        )
        for fpath in ui_files:
            with open(fpath, "r", encoding="utf-8") as fh:
                src = fh.read()
            tree = ast.parse(src, filename=fpath)
            imports = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imports.extend(a.name for a in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imports.append(node.module)
            for mod_name in imports:
                self.assertFalse(
                    mod_name == "PyQt6" or mod_name.startswith("PyQt6."),
                    f"Direct PyQt6 import found in {os.path.basename(fpath)}: {mod_name}",
                )
            self.assertIn("multi_writer.ui.qt_compat", imports, f"{fpath} must import qt_compat")
            self.assertIn("PYQT_AVAILABLE", src)
            self.assertNotIn(".terminate()", src)
            self.assertNotIn('os.environ["GEMINI_API_KEY"]', src)

        # Specific Phase-0 checks
        with open(ui_files[0], "r", encoding="utf-8") as fh:
            ap_src = fh.read()
        self.assertIn("_KEYRING_SERVICE", ap_src)
        self.assertIn("requestInterruption", ap_src)

        with open(ui_files[1], "r", encoding="utf-8") as fh:
            mw_src = fh.read()
        self.assertIn("asset_shelf.setVisible", mw_src)
        self.assertIn("can_use_webengine()", mw_src)

    def test_mocked_pyside6_only_mode_with_pyqt6_absent_and_offscreen_webengine_guard(self):
        fake_pyside6, webengine_ctor = _build_mock_pyside6_package()
        real_import = importlib.import_module

        def _pyside6_only_import(name, package=None):
            if name == "PyQt6" or name.startswith("PyQt6."):
                raise ImportError(f"Blocked GPLv3 PyQt6: {name}")
            if name in fake_pyside6:
                return fake_pyside6[name]
            return real_import(name, package)

        with tempfile.TemporaryDirectory(prefix="mw_ps6_only_") as td:
            proj = MultiWriterProject(td)
            proj.initialize_new(title="PySide6 Only Study", template="empty")
            ms = proj.add_item("Manuscript", item_type="folder")
            ch1 = proj.add_item("Chapter 1", item_type="text", parent_id=ms.id)
            proj.save_text(ch1.id, "# Chapter 1\n\nLinking [[Chapter 1]] in PySide6 mode.")
            proj.save()

            orig_modules = {k: sys.modules.get(k) for k in fake_pyside6}
            try:
                sys.modules.update(fake_pyside6)
                with mock.patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
                    with mock.patch("importlib.import_module", side_effect=_pyside6_only_import):
                        importlib.reload(qt_compat_mod)
                        self.assertEqual(qt_compat_mod.QT_BINDING, "PySide6")
                        self.assertEqual(qt_compat_mod.QT_LICENSE, "LGPLv3")
                        self.assertTrue(qt_compat_mod.QT_AVAILABLE)
                        self.assertTrue(qt_compat_mod.PYQT_AVAILABLE)
                        self.assertTrue(qt_compat_mod.WEBENGINE_AVAILABLE)
                        self.assertFalse(qt_compat_mod.can_use_webengine())

                        importlib.reload(assistant_pane_mod)
                        importlib.reload(compile_dialog_mod)
                        importlib.reload(main_window_mod)

                        # Instantiate Assistant Dock under PySide6-only mode
                        with mock.patch.object(ManagedOllamaRuntime, "is_daemon_running", return_value=False), \
                             mock.patch.object(ManagedOllamaRuntime, "find_ollama_binary", return_value=None):
                            dock = assistant_pane_mod.AntigravityDock()
                        self.assertEqual(dock.selected_model(), "smollm2:1.7b")
                        self.assertEqual(len(dock.get_available_skills(td)), 65)

                        # Instantiate CompileDialog under PySide6-only mode
                        cdlg = compile_dialog_mod.CompileDialog(proj)
                        self.assertFalse(cdlg.is_quarto_execute_enabled())
                        self.assertIn("epub", cdlg.get_available_formats())
                        self.assertIn("typst", cdlg.get_available_formats())

                        # Instantiate HTML viewer dialogs under offscreen -> ZERO QWebEngineView calls!
                        kg_dlg = main_window_mod.KnowledgeGraphDialog(proj, dark=True)
                        ch_dlg = main_window_mod.ChronologyTimelineDialog(proj, dark=True)
                        wf_dlg = main_window_mod.WordFrequencyDialog(proj, dark=True)
                        self.assertFalse(kg_dlg._uses_webengine)
                        self.assertFalse(ch_dlg._uses_webengine)
                        self.assertFalse(wf_dlg._uses_webengine)
                        webengine_ctor.assert_not_called()
            finally:
                for k, orig in orig_modules.items():
                    if orig is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = orig
                importlib.reload(qt_compat_mod)
                importlib.reload(assistant_pane_mod)
                importlib.reload(compile_dialog_mod)
                importlib.reload(main_window_mod)


class TestOfflineOllamaSkillPickerAndCustomCRUD(unittest.TestCase):
    """Validates AntigravityDock Apache-2.0 defaults, Skill Picker, run_selected_skill & custom CRUD."""

    def setUp(self):
        _ensure_qt_app_if_available()
        self.temp_dir = tempfile.mkdtemp(prefix="mw_skill_ui_")
        self.project = MultiWriterProject(self.temp_dir)
        self.project.initialize_new(title="Skill Picker Thesis", template="empty")
        ms = self.project.add_item("Manuscript", item_type="folder")
        self.ch1 = self.project.add_item("Chapter 1: Methods", item_type="text", parent_id=ms.id)
        self.project.save_text(
            self.ch1.id,
            "# Chapter 1: Methods\n\n"
            "The exome cohort was analyzed carefully using QZXY filters and \\parencite{missing2026}.\n"
            "\\begin{tabular}{|l|r|}\\hline A & B \\\\\\end{tabular}\n",
        )
        self.project.save()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_pure_apache2_models_skill_picker_execution_and_custom_skill_crud(self):
        with mock.patch.object(ManagedOllamaRuntime, "is_daemon_running", return_value=False), \
             mock.patch.object(ManagedOllamaRuntime, "find_ollama_binary", return_value=None):
            dock = assistant_pane_mod.AntigravityDock()

        # 1. Pure Apache-2.0 model default & combo catalog
        self.assertEqual(assistant_pane_mod.DEFAULT_LOCAL_MODEL, DEFAULT_OFFLINE_MODEL)
        self.assertEqual(dock.selected_model(), "smollm2:1.7b")
        combo_models = [dock.cb_model.itemData(i) for i in range(dock.cb_model.count())]
        self.assertEqual(combo_models, [m["name"] for m in SAFE_OFFLINE_MODELS])
        self.assertEqual(combo_models, ["smollm2:1.7b", "smollm2:360m", "granite3.1-dense:2b"])

        # 2. Wire project provider & verify all 65 built-in skills loaded in picker
        dock.set_project_provider(lambda: {"project": self.project, "active_doc_id": self.ch1.id})
        avail = dock.get_available_skills()
        self.assertEqual(len(avail), 65)
        self.assertEqual(dock.cb_skill.count(), 65)
        self.assertFalse(dock.btn_delete_custom_skill.isEnabled())

        # 3. Run built-in skill offline (zero internet)
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            res_tex = dock.run_selected_skill("latex_biblatex_auditor")
        self.assertIsNotNone(res_tex)
        self.assertTrue(res_tex.success)
        self.assertEqual(res_tex.data["skill_id"], "latex_biblatex_auditor")
        self.assertIn("missing2026", res_tex.data["metrics"]["undefined_citations"])
        self.assertIn("Offline Skill", dock.chat_display.toPlainText())

        # 4. Run built-in skill against mocked loopback Ollama
        def fake_urlopen(req, timeout=None):
            body = json.loads(req.data.decode("utf-8"))
            self.assertEqual(body["model"], "smollm2:1.7b")
            return _make_mock_http_response({"response": "- Define QZXY on first use.\n- Switch analyzed -> analysed."})

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res_llm = dock.run_selected_skill("academic_rigor_style", user_question="Check acronyms & UK spelling.")
        self.assertTrue(res_llm.success)
        self.assertEqual(res_llm.source, "ollama")
        self.assertIn("Define QZXY", dock.chat_display.toPlainText())

        # 5. Custom skill CRUD via dock helper & CustomSkillDialog
        saved_path = dock.create_custom_skill(
            skill_id="popia_privacy_check",
            name="POPIA Privacy Gate",
            description="Audits clinical text for PHI leakage.",
            system_prompt="Flag any patient identifiers or personal paths.",
            scope="entire_project",
            modules=("overview", "prose"),
            temperature=0.1,
            max_predict=300,
        )
        self.assertTrue(os.path.isfile(saved_path))
        self.assertEqual(len(dock.get_available_skills()), 66)
        self.assertEqual(dock.selected_skill_id(), "popia_privacy_check")
        self.assertTrue(dock.btn_delete_custom_skill.isEnabled())

        # Run the custom skill
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            res_custom = dock.run_selected_skill("popia_privacy_check")
        self.assertTrue(res_custom.success)
        self.assertFalse(res_custom.data["builtin"])

        # Dialog creation + save
        dlg = dock.open_custom_skill_dialog(exec_dialog=False)
        self.assertIsNotNone(dlg)
        dlg.txt_name.setText("Methods Checklist")
        dlg.txt_skill_id.setText("methods_checklist")
        dlg.txt_description.setText("Verify reproducible methods.")
        dlg.txt_system_prompt.setPlainText("Check sample sizes and statistical tests.")
        dlg_saved = dlg.save_skill()
        self.assertIsNotNone(dlg_saved)
        self.assertTrue(os.path.isfile(dlg_saved))

        dock.refresh_skills()
        self.assertEqual(len(dock.get_available_skills()), 67)

        # Built-in cannot be deleted; custom skills CAN be deleted
        self.assertFalse(dock.remove_custom_skill("academic_rigor_style"))
        self.assertTrue(dock.remove_custom_skill("popia_privacy_check"))
        self.assertTrue(dock.remove_custom_skill("methods_checklist"))
        self.assertEqual(len(dock.get_available_skills()), 65)

        # Theme toggles cleanly with new Skill Picker controls
        dock.apply_theme(True)
        dock.apply_theme(False)


class TestMainWindowV130ParityAndAutoVersioning(unittest.TestCase, _MainWindowTestMixin):
    """Tests Dual Split Editor, all 7 v1.3.0 features, and Rolling Autosave File Versioning."""

    def setUp(self):
        _ensure_qt_app_if_available()

    def test_dual_split_editor_and_all_seven_v130_features_plus_clean_lifecycle(self):
        with tempfile.TemporaryDirectory(prefix="mw_v130_shell_") as td:
            proj = MultiWriterProject(td)
            proj.initialize_new(title="v1.3.0 Parity Manuscript", template="empty")
            proj.author = "Dr. Elena Rostova"
            ms = proj.add_item("Manuscript", item_type="folder")
            ch1 = proj.add_item("Chapter 1: Discovery", item_type="text", parent_id=ms.id)
            ch1.status = "First Draft"
            ch2 = proj.add_item("Chapter 2: Analysis", item_type="text", parent_id=ms.id)
            ch2.status = "Final"
            note = proj.add_item("Archive Tower", item_type="location", parent_id=ms.id)
            proj.save_text(
                ch1.id,
                "# Chapter 1: Discovery\n\n"
                "Elena visited [[Archive Tower]] and analyzed data carefully with QZXY metrics. "
                "The sample was processed quickly. Repetition repetition repetition signal signal signal.",
            )
            proj.save_text(
                ch2.id,
                "# Chapter 2: Analysis\n\nArchive Tower appears here as an unlinked mention. Signal signal signal.",
            )
            proj.save_text(note.id, "High-altitude genomic observatory.")
            proj.save()

            with mock.patch.object(main_window_mod.QMessageBox, "question") as mock_q, \
                 mock.patch.object(main_window_mod.QMessageBox, "information") as mock_info:
                app, _settings = self._make_isolated_app(td)
                try:
                    # Clean startup: _dirty == False, zero blocking popups
                    self.assertFalse(app.project._dirty)
                    mock_q.assert_not_called()
                    mock_info.assert_not_called()

                    # Verify menu wiring (View Split Editor, File Auto-Version, Plan, Review, Tools)
                    menu_titles = [m.title() for m in app.menuBar()._menus] if hasattr(app.menuBar(), "_menus") else []
                    if menu_titles:
                        self.assertIn("&Plan", menu_titles)
                        self.assertIn("&Review", menu_titles)
                        self.assertIn("&Tools", menu_titles)
                    self.assertIsNotNone(app.act_split_editor)
                    self.assertIsNotNone(app.act_auto_version)

                    # 1. Dual Split Editor (synchronized active edit + secondary Binder doc edit)
                    self.assertFalse(app.is_split_editor_enabled)
                    self.assertTrue(app.split_editor_pane.isHidden())
                    self.assertTrue(app.toggle_split_editor(True))
                    self.assertFalse(app.split_editor_pane.isHidden())
                    self.assertIn("Archive Tower", app.get_split_editor_text())

                    # Editing in split pane syncs back to active primary editor
                    app.set_split_editor_text("# Synced Split Edit\n\nUpdated from split pane.")
                    self.assertIn("Updated from split pane.", app.editor_tab.get_text())

                    # Switching split pane to Chapter 2 edits Chapter 2 independently
                    self.assertTrue(app.set_split_editor_document(ch2.id))
                    self.assertIn("unlinked mention", app.get_split_editor_text())
                    app.set_split_editor_text("# Chapter 2: Analysis\n\nArchive Tower edited side-by-side.")
                    self.assertTrue(app._save_split_editor_pane())
                    self.assertIn("edited side-by-side", app.project.get_text(ch2.id))
                    self.assertIn("Updated from split pane.", app.editor_tab.get_text())
                    self.assertFalse(app.toggle_split_editor(False))
                    self.assertTrue(app.split_editor_pane.isHidden())

                    # Restore ch1 text cleanly through editor & flush pending buffer
                    restored_ch1 = (
                        "# Chapter 1: Discovery\n\n"
                        "Elena visited [[Archive Tower]] and analyzed data carefully with QZXY metrics. "
                        "The sample was processed quickly. Signal signal signal."
                    )
                    app.editor_tab.set_text(restored_ch1)
                    app._on_editor_text_changed()
                    app._flush_pending_doc_write()

                    # 2. Knowledge Graph & Visual Canvas
                    kg_dlg = app.show_knowledge_graph_dialog(mode="graph", exec_dialog=False)
                    self.assertIsNotNone(kg_dlg)
                    self.assertIn("<svg", kg_dlg.last_html)
                    insights = kg_dlg.get_node_insights(note.id)
                    self.assertGreaterEqual(len(insights["backlinks"]), 1)
                    self.assertGreaterEqual(len(insights["unlinked_mentions"]), 1)
                    canvas_path = kg_dlg.populate_and_save_canvas()
                    self.assertTrue(os.path.isfile(canvas_path))
                    kg_dlg.apply_theme(False)
                    kg_dlg.apply_theme(True)

                    # 3. Aeon Chronology Timeline & Paradox Checker
                    ch_dlg = app.show_chronology_dialog(exec_dialog=False)
                    self.assertIsNotNone(ch_dlg)
                    ch_dlg.engine.set_character_birth("Elena", birth_date="1995-05-10")
                    ch_dlg.add_timeline_event(
                        "Impossible Early Scene",
                        "1990-01-01",
                        participants=["Elena"],
                        locations=["Johannesburg"],
                    )
                    paradoxes = ch_dlg.check_paradoxes()
                    self.assertTrue(any(p["type"] == "pre_birth" for p in paradoxes))
                    self.assertIn("Paradoxes Detected", ch_dlg.last_html)
                    ch_dlg.apply_theme(False)
                    ch_dlg.apply_theme(True)

                    # 4. Manuskript Word-Frequency Heatmap
                    wf_dlg = app.show_word_frequency_dialog(exec_dialog=False)
                    self.assertIsNotNone(wf_dlg)
                    self.assertGreater(wf_dlg.last_analysis["total_words"], 10)
                    self.assertIn("Word Repetition Heatmap", wf_dlg.last_html)
                    wf_dlg.apply_theme(False)
                    wf_dlg.apply_theme(True)

                    # 5. Margin Comments & Track Changes
                    rev_dlg = app.show_review_comments_dialog(doc_id=ch1.id, exec_dialog=False)
                    self.assertIsNotNone(rev_dlg)
                    cmt = rev_dlg.add_comment("Verify QZXY threshold.", quote="QZXY metrics", line_no=3)
                    self.assertEqual(rev_dlg.list_comments.count(), 1)
                    rev_dlg.resolve_comment(cmt.id, resolved=True)
                    chg = rev_dlg.record_track_change("ins", "added cohort details", line_no=4)
                    rev_dlg.accept_change(chg.id)
                    self.assertIn(r"\added{added cohort details}", rev_dlg.manager.export_latex_annotations(ch1.id))
                    self.assertIn("w:comments", rev_dlg.manager.export_ooxml_comments_xml(ch1.id))
                    rev_dlg.apply_theme(False)
                    rev_dlg.apply_theme(True)

                    # 6. Hemingway / Vale Readability & Style Linter
                    read_dlg = app.show_readability_linter_dialog(exec_dialog=False)
                    self.assertIsNotNone(read_dlg)
                    cats = read_dlg.last_report["category_counts"]
                    self.assertGreaterEqual(cats.get("spelling_mismatch", 0), 1)
                    self.assertGreaterEqual(cats.get("undefined_acronym", 0), 1)
                    self.assertGreaterEqual(cats.get("passive_voice", 0), 1)
                    read_dlg.apply_theme(False)
                    read_dlg.apply_theme(True)

                    # 7. Deadline Word-Goal Scheduler + Status Bar Daily Pace
                    dl_dlg = app.show_deadline_scheduler_dialog(exec_dialog=False)
                    self.assertIsNotNone(dl_dlg)
                    dl_dlg.spin_target.setValue(10000)
                    dl_dlg.txt_deadline.setText("2027-06-01")
                    dl_dlg.log_today_words(total_words=500, date_str="2026-12-22")
                    plan = dl_dlg.compute_plan(today_iso="2026-12-22")
                    self.assertGreater(plan["remaining_words"], 0)
                    self.assertGreater(plan["words_per_writing_day"], 0)
                    self.assertIn("Pace:", app.pace_chip.text())
                    dl_dlg.apply_theme(False)
                    dl_dlg.apply_theme(True)

                    # 8. Binder Smart Collections Selector
                    cols = app.refresh_binder_collections()
                    self.assertIn("All Documents", cols)
                    self.assertIn("First Draft", cols)
                    draft_ids = app.select_binder_collection("status:First Draft")
                    self.assertEqual(draft_ids, [ch1.id])
                    final_ids = app.select_binder_collection("status:Final")
                    self.assertEqual(final_ids, [ch2.id])
                    all_ids = app.select_binder_collection("all")
                    self.assertIn(ch1.id, all_ids)
                    self.assertIn(ch2.id, all_ids)

                    # Clean theme toggle across full MainWindow including new split pane & chips
                    app.apply_theme(False)
                    app.apply_theme(True)

                    # Clean close when _dirty == False triggers zero unsaved-changes prompt
                    app.project._dirty = False
                    app.closeEvent(types.SimpleNamespace(ignore=lambda: None))
                    mock_q.assert_not_called()
                finally:
                    self._cleanup_app(app)

    def test_automatic_rolling_autosave_file_versioning(self):
        """Addendum #103 + #105: Rolling SHA-256 deduplicated snapshots, opt-out toggle & author attribution."""
        with tempfile.TemporaryDirectory(prefix="mw_autover_") as td:
            proj = MultiWriterProject(td)
            proj.initialize_new(title="Rolling Versions Study", template="empty")
            proj.author = "Yonatan Ariel Wolberg"
            ms = proj.add_item("Manuscript", item_type="folder")
            ch1 = proj.add_item("Chapter 1", item_type="text", parent_id=ms.id)
            proj.save_text(ch1.id, "Version zero baseline prose.")
            proj.save()

            app, settings = self._make_isolated_app(td)
            try:
                self.assertEqual(app.auto_version_interval_ms, 300000)
                self.assertTrue(app.auto_version_enabled)
                self.assertIsNotNone(getattr(app, "auto_version_timer", None))
                self.assertIsNotNone(getattr(app, "act_set_active_author", None))
                self.assertEqual(app.active_doc_id, ch1.id)
                self.assertEqual(app.get_active_author(), "Yonatan Ariel Wolberg")
                self.assertEqual(len(app.project.list_snapshots(ch1.id)), 0)

                # (a) Saving after a text edit creates a deduplicated "Auto-version" snapshot with active author
                app.editor_tab.set_text("Version one revised manuscript paragraph.")
                app._on_editor_text_changed()
                app.save_project()

                snaps_after_first = app.project.list_snapshots(ch1.id)
                self.assertEqual(len(snaps_after_first), 1)
                self.assertIn("Auto-version", snaps_after_first[0]["note"])
                self.assertEqual(snaps_after_first[0]["author"], "Yonatan Ariel Wolberg")
                self.assertEqual(app.project.items[ch1.id].last_edited_by, "Yonatan Ariel Wolberg")

                # (b) Saving again WITHOUT changes creates ZERO duplicate snapshots
                app.save_project()
                app._capture_auto_version(reason="Auto-version (interval)")
                snaps_after_noop = app.project.list_snapshots(ch1.id)
                self.assertEqual(len(snaps_after_noop), 1)
                self.assertEqual(snaps_after_noop[0]["id"], snaps_after_first[0]["id"])

                # Switch active author (e.g. co-author / supervisor) -> persisted & credited on edits/snapshots/reviews
                app.set_active_author("Prof. Scott Hazelhurst")
                self.assertEqual(app.get_active_author(), "Prof. Scott Hazelhurst")
                self.assertEqual(settings.value("active_author"), "Prof. Scott Hazelhurst")

                # Interval auto-version AFTER an edit creates snapshot #2 credited to new active author
                app.editor_tab.set_text("Version two expanded after supervisor review.")
                app._on_editor_text_changed()
                app._capture_auto_version(reason="Auto-version (interval)")
                snaps_after_interval = app.project.list_snapshots(ch1.id)
                self.assertEqual(len(snaps_after_interval), 2)
                self.assertIn("Auto-version", snaps_after_interval[0]["note"])
                self.assertEqual(snaps_after_interval[0]["author"], "Prof. Scott Hazelhurst")
                self.assertEqual(app.project.items[ch1.id].last_edited_by, "Prof. Scott Hazelhurst")

                # New review comment & track change inherit active author automatically
                rev_dlg = app.show_review_comments_dialog(doc_id=ch1.id, exec_dialog=False)
                sup_cmt = rev_dlg.add_comment("Tighten equation notation.")
                sup_chg = rev_dlg.record_track_change("ins", "verified cohort count")
                self.assertEqual(sup_cmt.author, "Prof. Scott Hazelhurst")
                self.assertEqual(sup_chg.author, "Prof. Scott Hazelhurst")

                # (c) Disabling auto_version_enabled suppresses automatic snapshots on save & timer
                app.set_auto_version_enabled(False)
                self.assertFalse(app.auto_version_enabled)
                app.set_active_author("Prof. Zan'e Lombard")
                app.editor_tab.set_text("Version three edited while auto-version disabled.")
                app._on_editor_text_changed()
                app.save_project()
                app._capture_auto_version(reason="Auto-version (interval)")
                self.assertEqual(len(app.project.list_snapshots(ch1.id)), 2)
                self.assertEqual(app.project.items[ch1.id].last_edited_by, "Prof. Zan'e Lombard")

                # Manual Ctrl+Shift+S (_take_quick_snapshot) STILL works and credits active author!
                with mock.patch.object(
                    main_window_mod.QInputDialog,
                    "getText",
                    return_value=("Manual Milestone", True),
                ):
                    app._take_quick_snapshot()
                snaps_after_manual = app.project.list_snapshots(ch1.id)
                self.assertEqual(len(snaps_after_manual), 3)
                self.assertEqual(snaps_after_manual[0]["note"], "Manual Milestone")
                self.assertEqual(snaps_after_manual[0]["author"], "Prof. Zan'e Lombard")
            finally:
                self._cleanup_app(app)


class TestCompileDialogV130FormatsAndOptInQuarto(unittest.TestCase):
    """Validates all new v1.3.0 CompileDialog export targets & opt-in Quarto default=False."""

    def setUp(self):
        _ensure_qt_app_if_available()
        self.temp_dir = tempfile.mkdtemp(prefix="mw_compile_v130_")
        self.project = MultiWriterProject(self.temp_dir)
        self.project.initialize_new(title="Multi-Format Showcase", template="empty")
        self.project.author = "Yonatan Ariel Wolberg"
        ms = self.project.add_item("Manuscript", item_type="folder")
        self.ch1 = self.project.add_item("Chapter 1: Opening", item_type="text", parent_id=ms.id)
        self.ch2 = self.project.add_item("Chapter 2: Screenplay & Slides", item_type="text", parent_id=ms.id)

        self.project.save_text(
            self.ch1.id,
            "# Opening\n\n"
            "## Background\n\n"
            "An academic manuscript citing [@smith2025] with a table:\n\n"
            "| Metric | Score |\n"
            "| --- | --- |\n"
            "| Recall | 0.96 |\n\n"
            "<!-- notes: Highlight the 96% ensemble recall. -->\n",
        )
        self.project.save_text(
            self.ch2.id,
            "## Key Takeaways\n\n"
            "- 100% air-gapped local publishing\n"
            "- Pure Apache-2.0 small language models\n",
        )
        self.project.save()

        self.refs = ReferenceManager()
        self.refs.references["smith2025"] = ReferenceItem(
            citekey="smith2025",
            title="Multi-Caller Exome CNV Study",
            authors=["Jane Smith"],
            year="2025",
            journal="Bioinformatics",
        )

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_all_new_publish_formats_via_compile_dialog(self):
        dlg = compile_dialog_mod.CompileDialog(self.project, ref_manager=self.refs)
        dlg.apply_theme(True)
        dlg.apply_theme(False)

        # Opt-in Quarto chunk checkbox strictly False by default!
        self.assertFalse(dlg.chk_execute_quarto.isChecked())
        self.assertFalse(dlg.is_quarto_execute_enabled())

        avail = dlg.get_available_formats()
        for fmt in ("docx", "overleaf_zip", "dual_parity", "latex", "epub", "fountain_pdf", "beamer", "reveal_html", "typst", "markdown", "html"):
            self.assertIn(fmt, avail)

        out_dir = os.path.join(self.temp_dir, "out")
        os.makedirs(out_dir, exist_ok=True)

        # 1. EPUB 3 Book (.epub)
        epub_out = os.path.join(out_dir, "book.epub")
        dlg.set_selected_format("epub")
        dlg.txt_output.setText(epub_out)
        res_epub = dlg.run_compile()
        self.assertIsNotNone(res_epub)
        self.assertTrue(res_epub["passed"])
        with zipfile.ZipFile(epub_out, "r") as zf:
            names = zf.namelist()
            self.assertEqual(names[0], "mimetype")
            self.assertEqual(zf.getinfo("mimetype").compress_type, zipfile.ZIP_STORED)
            self.assertEqual(zf.read("mimetype"), b"application/epub+zip")
            self.assertIn("OEBPS/content.opf", names)
            self.assertIn("OEBPS/nav.xhtml", names)

        # 2. Fountain Screenplay PDF (.pdf)
        script_doc = self.project.add_item("Pilot Script", item_type="text")
        self.project.save_text(
            script_doc.id,
            "Title: THE ARCHIVE\nAuthor: Y. A. Wolberg\n\n"
            "INT. GENOMICS LAB - NIGHT\n\n"
            "Monitors glow softly.\n\n"
            "ELENA\n(whispering)\nThe ensemble converged.\n\n"
            "FADE OUT.\n",
        )
        pdf_out = os.path.join(out_dir, "pilot.pdf")
        res_fountain = compile_dialog_mod.compile_project(
            self.project, [script_doc.id], "fountain_pdf", pdf_out
        )
        self.assertTrue(res_fountain["passed"])
        with open(pdf_out, "rb") as fh:
            pdf_bytes = fh.read()
        self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4"))
        self.assertIn(b"/Courier", pdf_bytes)
        self.assertIn(b"THE ARCHIVE", pdf_bytes)

        # 3. LaTeX Beamer Slides (.tex)
        beamer_out = os.path.join(out_dir, "deck_beamer.tex")
        dlg.set_selected_format("beamer")
        dlg.txt_output.setText(beamer_out)
        res_beamer = dlg.run_compile()
        self.assertTrue(res_beamer["passed"])
        with open(beamer_out, "r", encoding="utf-8") as fh:
            beamer_tex = fh.read()
        self.assertIn("{beamer}", beamer_tex)
        self.assertIn("\\begin{frame}", beamer_tex)
        self.assertIn("Key Takeaways", beamer_tex)

        # 4. Reveal.js Offline HTML Slides (.html)
        reveal_out = os.path.join(out_dir, "deck_reveal.html")
        dlg.set_selected_format("reveal_html")
        dlg.txt_output.setText(reveal_out)
        res_reveal = dlg.run_compile()
        self.assertTrue(res_reveal["passed"])
        with open(reveal_out, "r", encoding="utf-8") as fh:
            reveal_html = fh.read()
        self.assertIn('class="slide', reveal_html)
        self.assertIn("Highlight the 96% ensemble recall.", reveal_html)
        self.assertNotIn("cdn.jsdelivr", reveal_html.lower())
        self.assertNotIn("unpkg.com", reveal_html.lower())

        # 5. Typst (.typ)
        typ_out = os.path.join(out_dir, "paper.typ")
        dlg.set_selected_format("typst")
        dlg.txt_output.setText(typ_out)
        res_typ = dlg.run_compile()
        self.assertTrue(res_typ["passed"])
        with open(typ_out, "r", encoding="utf-8") as fh:
            typ_src = fh.read()
        self.assertIn("#set document(", typ_src)
        self.assertIn("  table(", typ_src)
        self.assertNotIn("#table(", typ_src)
        self.assertIn("@smith2025", typ_src)
        self.assertIn('#bibliography("references.bib")', typ_src)

    def test_quarto_code_chunks_blocked_by_default_and_run_only_when_opted_in(self):
        marker_file = os.path.join(self.temp_dir, "quarto_ran_marker.txt")
        q_doc = self.project.add_item("Quarto Analysis", item_type="text")
        self.project.save_text(
            q_doc.id,
            "# Computation\n\n"
            "```{python}\n"
            f"with open({marker_file!r}, 'w', encoding='utf-8') as f:\n"
            "    f.write('executed')\n"
            "print('QUARTO_COMPUTED_' + str(21 * 2))\n"
            "```\n",
        )
        self.project.save()

        # Default compile (execute_quarto_chunks=False): MUST NOT execute code chunk!
        out_blocked = os.path.join(self.temp_dir, "blocked.md")
        res_blocked = compile_dialog_mod.compile_project(
            self.project, [q_doc.id], "markdown", out_blocked
        )
        self.assertTrue(res_blocked["passed"])
        self.assertFalse(res_blocked["quarto_chunks_executed"])
        self.assertTrue(res_blocked["quarto_chunks_blocked"])
        self.assertFalse(os.path.exists(marker_file))
        with open(out_blocked, "r", encoding="utf-8") as fh:
            self.assertNotIn("QUARTO_COMPUTED_42", fh.read())

        # CompileDialog opt-in checkbox unchecked by default -> blocked; checked -> executes!
        dlg = compile_dialog_mod.CompileDialog(self.project)
        self.assertFalse(dlg.is_quarto_execute_enabled())
        dlg._set_all_checked(False)
        for i in range(dlg.chapter_list.count()):
            li = dlg.chapter_list.item(i)
            if li.data(compile_dialog_mod.Qt.ItemDataRole.UserRole) == q_doc.id:
                li.setCheckState(compile_dialog_mod.Qt.CheckState.Checked)

        out_opted = os.path.join(self.temp_dir, "opted_in.md")
        dlg.set_selected_format("markdown")
        dlg.txt_output.setText(out_opted)
        dlg.set_quarto_execute_enabled(True)
        res_opted = dlg.run_compile()
        self.assertIsNotNone(res_opted)
        self.assertTrue(res_opted["passed"])
        self.assertTrue(res_opted["quarto_chunks_executed"])
        self.assertFalse(res_opted["quarto_chunks_blocked"])
        self.assertTrue(os.path.exists(marker_file))
        with open(out_opted, "r", encoding="utf-8") as fh:
            self.assertIn("QUARTO_COMPUTED_42", fh.read())


if __name__ == "__main__":
    unittest.main()
