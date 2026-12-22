"""
Right Dock Panels: Local Context Entity Tracker & Air-Gapped Offline AI Assistant.
Runs strictly locally by default using thermal-safe Eco-Mode Ollama (trusted US/EU models)
or pure-Python heuristic review with zero outbound internet access. Optional Cloud Gemini API
is strictly disabled by default and requires explicit user opt-in and per-request consent.
"""

import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    from PyQt6.QtWidgets import (
        QDockWidget,
        QWidget,
        QVBoxLayout,
        QHBoxLayout,
        QLabel,
        QListWidget,
        QPushButton,
        QTextBrowser,
        QInputDialog,
        QMessageBox,
        QLineEdit,
        QComboBox,
        QSpinBox,
        QCheckBox,
        QFrame,
    )
    from PyQt6.QtCore import Qt, QThread, pyqtSignal
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False

    class _DummyBoundSignal:
        def __init__(self):
            self._cbs: List[Callable[..., Any]] = []

        def connect(self, cb):
            self._cbs.append(cb)

        def disconnect(self, cb=None):
            if cb is None:
                self._cbs.clear()
            elif cb in self._cbs:
                self._cbs.remove(cb)

        def emit(self, *a, **k):
            for cb in list(self._cbs):
                cb(*a, **k)

    class _DummySignal:
        """Descriptor providing isolated per-instance signals matching PyQt6 pyqtSignal."""

        def __init__(self):
            self._attr_name = f"_sig_{id(self)}"
            self._fallback = _DummyBoundSignal()

        def __set_name__(self, owner, name):
            self._attr_name = f"_sig_{name}_{id(self)}"

        def __get__(self, instance, owner=None):
            if instance is None:
                return self
            sig = instance.__dict__.get(self._attr_name)
            if sig is None:
                sig = _DummyBoundSignal()
                instance.__dict__[self._attr_name] = sig
            return sig

        def connect(self, cb):
            self._fallback.connect(cb)

        def disconnect(self, cb=None):
            self._fallback.disconnect(cb)

        def emit(self, *a, **k):
            self._fallback.emit(*a, **k)

    def pyqtSignal(*args, **kwargs):
        return _DummySignal()

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._text = str(args[0]) if args and isinstance(args[0], str) else ""
            self._window_title = self._text
            self._stylesheet = ""
            self._tooltip = ""
            self._placeholder = ""
            self._object_name = ""
            self._props: Dict[str, Any] = {}
            self._items: List[Any] = []
            self._current_row = -1
            self._enabled = True
            self._visible = True
            self._signals_blocked = False
            self.clicked = _DummySignal()
            self.itemClicked = _DummySignal()
            self.itemDoubleClicked = _DummySignal()
            self.returnPressed = _DummySignal()
            self.textChanged = _DummySignal()

        def windowTitle(self) -> str:
            return self._window_title

        def setWindowTitle(self, title: str):
            self._window_title = str(title)

        def setObjectName(self, name: str):
            self._object_name = str(name)

        def objectName(self) -> str:
            return self._object_name

        def setProperty(self, name: str, val: Any):
            self._props[name] = val

        def property(self, name: str) -> Any:
            return self._props.get(name)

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

        def addStretch(self, *a):
            pass

        def setStyleSheet(self, css="", *a):
            self._stylesheet = str(css)

        def styleSheet(self) -> str:
            return self._stylesheet

        def setPlaceholderText(self, text=""):
            self._placeholder = str(text)

        def placeholderText(self) -> str:
            return self._placeholder

        def setWordWrap(self, *a):
            pass

        def setToolTip(self, tip=""):
            self._tooltip = str(tip)

        def toolTip(self) -> str:
            return self._tooltip

        def setText(self, txt):
            self._text = str(txt)
            if not self._signals_blocked:
                self.textChanged.emit(self._text)

        def setMarkdown(self, txt):
            self._text = str(txt)

        def text(self) -> str:
            return self._text

        def setEnabled(self, val):
            self._enabled = bool(val)

        def isEnabled(self) -> bool:
            return self._enabled

        def setVisible(self, val):
            self._visible = bool(val)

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

        def setFocus(self):
            pass

        def blockSignals(self, val: bool) -> bool:
            prev = self._signals_blocked
            self._signals_blocked = bool(val)
            return prev

        def setEchoMode(self, *a):
            pass

        def clear(self):
            self._items.clear()
            self._current_row = -1
            self._text = ""

        def addItems(self, items):
            for it in items:
                self._items.append(QListWidgetItem(str(it)))

        def addItem(self, item):
            self._items.append(item if isinstance(item, QListWidgetItem) else QListWidgetItem(str(item)))

        def count(self) -> int:
            return len(self._items)

        def item(self, row):
            return self._items[row] if 0 <= row < len(self._items) else None

        def setCurrentRow(self, row):
            if 0 <= row < len(self._items):
                self._current_row = row

        def currentItem(self):
            return self._items[self._current_row] if 0 <= self._current_row < len(self._items) else None

        def click(self):
            if self._enabled:
                self.clicked.emit(False)

    class QListWidgetItem:
        def __init__(self, text=""):
            self._text = str(text)

        def text(self) -> str:
            return self._text

    class QDockWidget(_DummyWidget):
        pass

    class QWidget(_DummyWidget):
        pass

    class QFrame(_DummyWidget):
        class Shape:
            NoFrame = 0
            HLine = 4
            StyledPanel = 6

        def setFrameShape(self, *a):
            pass

    class QVBoxLayout(_DummyWidget):
        pass

    class QHBoxLayout(_DummyWidget):
        pass

    class QLabel(_DummyWidget):
        pass

    class QListWidget(_DummyWidget):
        pass

    class QPushButton(_DummyWidget):
        pass

    class QTextBrowser(_DummyWidget):
        def toPlainText(self) -> str:
            return self._text

        def toMarkdown(self) -> str:
            return self._text

    class QLineEdit(_DummyWidget):
        class EchoMode:
            Password = 2
            Normal = 0

    class QComboBox(_DummyWidget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._combo_items: List[Tuple[str, Any]] = []
            self._current_index: int = -1
            self.currentIndexChanged = _DummySignal()
            self.currentTextChanged = _DummySignal()

        def clear(self):
            self._combo_items.clear()
            self._current_index = -1

        def addItem(self, text: str, userData: Any = None):
            self._combo_items.append((str(text), userData))
            if self._current_index == -1:
                self._current_index = 0

        def addItems(self, items):
            for it in items:
                self.addItem(str(it), None)

        def count(self) -> int:
            return len(self._combo_items)

        def currentIndex(self) -> int:
            return self._current_index

        def setCurrentIndex(self, idx: int):
            if 0 <= idx < len(self._combo_items):
                changed = idx != self._current_index
                self._current_index = idx
                if changed and not self._signals_blocked:
                    self.currentIndexChanged.emit(idx)
                    self.currentTextChanged.emit(self._combo_items[idx][0])

        def currentText(self) -> str:
            if 0 <= self._current_index < len(self._combo_items):
                return self._combo_items[self._current_index][0]
            return ""

        def currentData(self) -> Any:
            if 0 <= self._current_index < len(self._combo_items):
                return self._combo_items[self._current_index][1]
            return None

        def itemText(self, idx: int) -> str:
            if 0 <= idx < len(self._combo_items):
                return self._combo_items[idx][0]
            return ""

        def itemData(self, idx: int) -> Any:
            if 0 <= idx < len(self._combo_items):
                return self._combo_items[idx][1]
            return None

        def findData(self, data: Any) -> int:
            for idx, (_lbl, val) in enumerate(self._combo_items):
                if val == data:
                    return idx
            return -1

        def findText(self, text: str) -> int:
            target = str(text)
            for idx, (lbl, _val) in enumerate(self._combo_items):
                if lbl == target:
                    return idx
            return -1

    class QSpinBox(_DummyWidget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._min = 0
            self._max = 99
            self._value = 0
            self._suffix = ""
            self.valueChanged = _DummySignal()

        def setRange(self, lo: int, hi: int):
            self._min = int(lo)
            self._max = int(hi)
            self._value = max(self._min, min(self._max, self._value))

        def setMinimum(self, lo: int):
            self._min = int(lo)
            self._value = max(self._min, self._value)

        def setMaximum(self, hi: int):
            self._max = int(hi)
            self._value = min(self._max, self._value)

        def minimum(self) -> int:
            return self._min

        def maximum(self) -> int:
            return self._max

        def setValue(self, val: int):
            clamped = max(self._min, min(self._max, int(val)))
            changed = clamped != self._value
            self._value = clamped
            if changed and not self._signals_blocked:
                self.valueChanged.emit(self._value)

        def value(self) -> int:
            return self._value

        def setSuffix(self, suffix: str):
            self._suffix = str(suffix)

        def suffix(self) -> str:
            return self._suffix

    class QCheckBox(_DummyWidget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._checked = False
            self.toggled = _DummySignal()
            self.stateChanged = _DummySignal()

        def isChecked(self) -> bool:
            return self._checked

        def setChecked(self, val: bool):
            new_val = bool(val)
            changed = new_val != self._checked
            self._checked = new_val
            if changed and not self._signals_blocked:
                self.toggled.emit(self._checked)
                self.stateChanged.emit(2 if self._checked else 0)

        def click(self):
            if self._enabled:
                self.setChecked(not self._checked)
                self.clicked.emit(self._checked)

    class QInputDialog:
        @staticmethod
        def getText(*a, **k):
            return ("", False)

    class QMessageBox:
        class StandardButton:
            Yes = 1
            No = 2

        @staticmethod
        def information(*a, **k):
            pass

        @staticmethod
        def warning(*a, **k):
            pass

        @staticmethod
        def question(*a, **k):
            return 2

    class QThread:
        def __init__(self, *a, **k):
            self._interrupted = False
            self._running = False

        def requestInterruption(self):
            self._interrupted = True

        def isInterruptionRequested(self) -> bool:
            return self._interrupted

        def isRunning(self) -> bool:
            return self._running

        def wait(self, msecs: int = 0) -> bool:
            return True

        def start(self):
            pass

    class Qt:
        class DockWidgetArea:
            RightDockWidgetArea = 2
            LeftDockWidgetArea = 1

from ..ai.offline_ai import (
    SAFE_OFFLINE_MODELS,
    LocalAIConfig,
    OfflineAIEngine,
    ManagedOllamaRuntime,
    build_full_project_context,
)

from ..analysis.nlp_context import LocalEntityTracker


DEFAULT_LOCAL_MODEL = "gemma3:1b"

# Whole-project & chapter-level editorial presets
PROMPT_PRESETS: List[Tuple[str, str]] = [
    (
        "Whole-Project Consistency & Continuity Audit",
        "Audit the entire project for plot, character, timeline, terminology, and argument continuity "
        "across all chapters, Character Bible dossiers, and Plottr timeline beats.",
    ),
    (
        "Cross-Chapter Structure & Argument Flow",
        "Evaluate the macro structure, chapter ordering, narrative/argument progression, transitions, "
        "and pacing balance across the entire manuscript.",
    ),
    (
        "Check Citations, Figures & Data Alignment",
        "Cross-check prose claims against the Reference Library, Data Studio tables/analyses, and "
        "Figures & Tables Asset Shelf to flag missing citations, unreferenced figures, or data mismatches.",
    ),
    (
        "Polish Active Chapter in Project Context",
        "Review the active chapter for clarity, pacing, voice, and thematic coherence while keeping "
        "it aligned with the surrounding chapters, Character Bible, and project goals.",
    ),
    (
        "Summarize Entire Project",
        "Provide a structured executive summary of the entire project covering core thesis/premise, "
        "chapter progression, key entities, references, datasets, and visual assets.",
    ),
    (
        "Clarity, Flow & Structure",
        "Review this draft for clarity, logical flow, narrative pacing, paragraph transitions, and structural coherence.",
    ),
    (
        "Academic Rigor & Precision",
        "Critique this draft for academic rigour, precision of claims, methodological clarity, and objective tone.",
    ),
    (
        "Concise Grammar & Style Polish",
        "Identify wordiness, passive-voice chains, awkward phrasing, grammatical slips, and opportunities to tighten prose.",
    ),
    (
        "Summarize Chapter",
        "Summarize this chapter concisely, highlighting main ideas, key turning points, and open questions.",
    ),
    (
        "Custom Instruction",
        "Provide concise, actionable editorial feedback based on the author's custom instruction.",
    ),
]
_PROMPT_PRESET_MAP: Dict[str, str] = {label: instr for label, instr in PROMPT_PRESETS}


class EntityAnalysisWorker(QThread):
    finished = pyqtSignal(int, dict)

    def __init__(self, tracker: LocalEntityTracker, text: str, generation: int = 0):
        super().__init__()
        self.tracker = tracker
        self.text = text
        self.generation = generation
        self._cancel_event = threading.Event()

    def cancel(self):
        """Cooperatively request cancellation without unsafe thread termination."""
        self._cancel_event.set()
        self.requestInterruption()

    def run(self):
        if self.isInterruptionRequested() or self._cancel_event.is_set():
            return
        try:
            res = self.tracker.analyze(self.text)
            if not (self.isInterruptionRequested() or self._cancel_event.is_set()):
                self.finished.emit(self.generation, res)
        except Exception:
            if not (self.isInterruptionRequested() or self._cancel_event.is_set()):
                self.finished.emit(self.generation, {"characters": [], "locations": [], "organizations": []})


class LocalContextDock(QDockWidget):
    """Local offline entity tracker identifying characters, places, and organizations."""

    entity_clicked = pyqtSignal(str, str)  # (entity_type, name)

    def __init__(self, parent=None):
        super().__init__("Local Entity Tracker", parent)
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.LeftDockWidgetArea)

        self.tracker = LocalEntityTracker()
        self._worker = None
        self._retired_workers: List[Any] = []
        self._generation = 0
        self._is_dark_theme: bool = True
        self._last_selected_entity: Optional[Tuple[str, str]] = None

        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.lbl_hint = QLabel("Double-click any entity to open or create its dossier in the Character Bible.")
        self.lbl_hint.setWordWrap(True)
        layout.addWidget(self.lbl_hint)

        self.btn_open_entity = QPushButton("📖 Open / Create in Bible")
        self.btn_open_entity.setToolTip("Open or create the selected entity in the Character & World-Building Bible")
        self.btn_open_entity.clicked.connect(self._on_open_selected_entity)
        layout.addWidget(self.btn_open_entity)

        self.lbl_chars = QLabel("<b>Characters in Scene:</b>")
        layout.addWidget(self.lbl_chars)
        self.list_chars = QListWidget()
        self.list_chars.itemClicked.connect(lambda it: self._remember_selection("character", it))
        self.list_chars.itemDoubleClicked.connect(lambda it: self._emit_entity_clicked("character", it))
        layout.addWidget(self.list_chars)

        self.lbl_locs = QLabel("<b>Locations & Places:</b>")
        layout.addWidget(self.lbl_locs)
        self.list_locs = QListWidget()
        self.list_locs.itemClicked.connect(lambda it: self._remember_selection("location", it))
        self.list_locs.itemDoubleClicked.connect(lambda it: self._emit_entity_clicked("location", it))
        layout.addWidget(self.list_locs)

        self.lbl_orgs = QLabel("<b>Organizations:</b>")
        layout.addWidget(self.lbl_orgs)
        self.list_orgs = QListWidget()
        self.list_orgs.itemClicked.connect(lambda it: self._remember_selection("organization", it))
        self.list_orgs.itemDoubleClicked.connect(lambda it: self._emit_entity_clicked("organization", it))
        layout.addWidget(self.list_orgs)

        self.setWidget(widget)
        self.apply_theme(self._is_dark_theme)

    def _remember_selection(self, entity_type: str, item) -> None:
        name = item.text().strip() if hasattr(item, "text") else str(item or "").strip()
        if name:
            self._last_selected_entity = (entity_type, name)

    def _emit_entity_clicked(self, entity_type: str, item) -> None:
        name = item.text().strip() if hasattr(item, "text") else str(item or "").strip()
        if name:
            self._last_selected_entity = (entity_type, name)
            self.entity_clicked.emit(entity_type, name)

    def _on_open_selected_entity(self, *_args) -> None:
        if self._last_selected_entity:
            self.entity_clicked.emit(*self._last_selected_entity)
            return
        for entity_type, lst in (
            ("character", self.list_chars),
            ("location", self.list_locs),
            ("organization", self.list_orgs),
        ):
            curr = lst.currentItem() if hasattr(lst, "currentItem") else None
            if curr is not None:
                self._emit_entity_clicked(entity_type, curr)
                return

    def apply_theme(self, dark: bool) -> None:
        """Applies cohesive Dark or Light styling to the entity tracker lists and labels."""
        self._is_dark_theme = bool(dark)
        if self._is_dark_theme:
            header_style = "color: #e2e8f0;"
            hint_style = "color: #94a3b8; font-size: 11px;"
            list_style = (
                "QListWidget { background-color: #0f172a; color: #f8fafc; "
                "border: 1px solid #334155; border-radius: 4px; padding: 2px; }"
            )
        else:
            header_style = "color: #0f172a;"
            hint_style = "color: #64748b; font-size: 11px;"
            list_style = (
                "QListWidget { background-color: #ffffff; color: #0f172a; "
                "border: 1px solid #cbd5e1; border-radius: 4px; padding: 2px; }"
            )
        self.lbl_hint.setStyleSheet(hint_style)
        for lbl in (self.lbl_chars, self.lbl_locs, self.lbl_orgs):
            lbl.setStyleSheet(header_style)
        for lst in (self.list_chars, self.list_locs, self.list_orgs):
            lst.setStyleSheet(list_style)

    def analyze_text(self, text: str):
        self._generation += 1
        current_gen = self._generation

        if self._worker and self._worker.isRunning():
            prev = self._worker
            prev.cancel()
            self._retired_workers.append(prev)
            prev.finished.connect(lambda *_args, w=prev: self._cleanup_worker(w))

        if not text.strip():
            self._update_ui(current_gen, {"characters": [], "locations": [], "organizations": []})
            return

        worker = EntityAnalysisWorker(self.tracker, text, generation=current_gen)
        worker.finished.connect(self._update_ui)
        self._worker = worker
        worker.start()

    def _cleanup_worker(self, worker):
        if worker in self._retired_workers:
            self._retired_workers.remove(worker)

    def _update_ui(self, generation: int, entities: dict):
        if generation != self._generation:
            return
        self.list_chars.clear()
        self.list_chars.addItems(entities.get("characters", []))

        self.list_locs.clear()
        self.list_locs.addItems(entities.get("locations", []))

        self.list_orgs.clear()
        self.list_orgs.addItems(entities.get("organizations", []))


class LocalOfflineReviewWorker(QThread):
    """
    Runs 100% air-gapped offline AI review (local Ollama on 127.0.0.1 or pure-Python heuristic)
    off the GUI thread with strict cooperative cancellation.
    """

    finished = pyqtSignal(str)
    error = pyqtSignal(str)
    status_update = pyqtSignal(str)

    def __init__(
        self,
        config: LocalAIConfig,
        text: str,
        prompt: str,
        runtime: Optional[ManagedOllamaRuntime] = None,
        auto_start_bundled: bool = True,
        project_snapshot: Optional[Dict[str, Any]] = None,
        scope: str = "entire_project",
    ):
        super().__init__()
        self.config = config
        self.text = text or ""
        self.prompt = prompt or "Provide concise editorial feedback on clarity, structure, and flow."
        self.runtime = runtime
        self.auto_start_bundled = bool(auto_start_bundled)
        self.project_snapshot = project_snapshot or {}
        self.scope = scope or "entire_project"
        self._cancel_event = threading.Event()

    def cancel(self):
        """Cooperatively request cancellation without unsafe thread shutdown."""
        self._cancel_event.set()
        self.requestInterruption()

    def _is_cancelled(self) -> bool:
        return bool(self.isInterruptionRequested() or self._cancel_event.is_set())

    def start(self):
        if PYQT_AVAILABLE:
            super().start()
        else:
            self.run()

    def run(self):
        if self._is_cancelled():
            return
        try:
            # Auto-start bundled managed Ollama on 127.0.0.1 ONLY when bundled & standing by
            if self.auto_start_bundled and self.runtime is not None:
                try:
                    if not self.runtime.is_daemon_running():
                        if self.runtime.find_ollama_binary() and self.runtime.has_bundled_model(self.config.model):
                            self.status_update.emit(f"Starting air-gapped Ollama ({self.config.model})...")
                            self.runtime.start_managed_daemon()
                except Exception:
                    pass

            if self._is_cancelled():
                return

            engine = OfflineAIEngine(self.config)
            project = self.project_snapshot.get("project")
            use_project_wide = (
                project is not None
                and hasattr(engine, "ask_project")
                and (self.scope == "entire_project" or bool(self.project_snapshot.get("active_doc_id")))
            )

            if use_project_wide:
                res = engine.ask_project(
                    project,
                    self.prompt,
                    active_doc_id=self.project_snapshot.get("active_doc_id"),
                    ref_manager=self.project_snapshot.get("ref_manager"),
                    data_studio_state=self.project_snapshot.get("data_studio_state"),
                    plottr_data=self.project_snapshot.get("plottr_data"),
                    asset_shelf_assets=self.project_snapshot.get("asset_shelf_assets"),
                    scope=self.scope,
                )
            else:
                res = engine.review_manuscript(self.text, self.prompt)

            if self._is_cancelled():
                return

            feedback = ""
            if res is not None and isinstance(getattr(res, "data", None), dict):
                feedback = str(res.data.get("feedback", "")).strip()
            if not feedback:
                feedback = getattr(res, "error_message", None) or "No feedback returned."

            source = getattr(res, "source", "heuristic_engine")
            scope_label = "Entire Project" if use_project_wide and self.scope == "entire_project" else "Active Draft"
            if source == "ollama":
                model_used = res.data.get("model", self.config.model)
                threads = res.data.get("threads", self.config.max_threads)
                eco_tag = "Eco CPU-Only" if res.data.get("eco_mode", self.config.cpu_eco_mode) else "GPU-Assisted"
                header = (
                    f"**🟢 Offline AI ({model_used} • Air-Gapped • {threads} CPU cores • {eco_tag} • {scope_label})**\n\n"
                )
            else:
                header = f"**🔵 Offline Heuristic Mode (0% extra RAM • No internet • {scope_label})**\n\n"

            self.finished.emit(header + feedback)
        except Exception as exc:
            if not self._is_cancelled():
                self.error.emit(str(exc))


class OllamaActionWorker(QThread):
    """Runs managed Ollama daemon start or explicit one-time model pull off the GUI thread."""

    finished = pyqtSignal(bool, str)
    progress = pyqtSignal(str)

    def __init__(self, runtime: ManagedOllamaRuntime, action: str, model_name: str = DEFAULT_LOCAL_MODEL):
        super().__init__()
        self.runtime = runtime
        self.action = action
        self.model_name = model_name
        self._cancel_event = threading.Event()

    def cancel(self):
        self._cancel_event.set()
        self.requestInterruption()

    def _is_cancelled(self) -> bool:
        return bool(self.isInterruptionRequested() or self._cancel_event.is_set())

    def start(self):
        if PYQT_AVAILABLE:
            super().start()
        else:
            self.run()

    def run(self):
        if self._is_cancelled():
            return
        try:
            if self.action == "start":
                ok, msg = self.runtime.start_managed_daemon()
            elif self.action == "pull":
                def _on_prog(line: str):
                    if not self._is_cancelled():
                        self.progress.emit(str(line))

                ok, msg = self.runtime.pull_model_once(self.model_name, progress_callback=_on_prog)
            else:
                ok, msg = False, f"Unknown offline runtime action: {self.action}"

            if not self._is_cancelled():
                self.finished.emit(bool(ok), str(msg))
        except Exception as exc:
            if not self._is_cancelled():
                self.finished.emit(False, str(exc))


class AntigravityReviewWorker(QThread):
    """Optional Cloud Gemini worker (only invoked when user explicitly opts in and confirms HTTPS)."""

    finished = pyqtSignal(str)
    error = pyqtSignal(str)

    def __init__(self, prompt: str, text: str, api_key: str):
        super().__init__()
        self.prompt = prompt
        self.text = text
        self.api_key = api_key
        self._cancel_event = threading.Event()

    def cancel(self):
        self._cancel_event.set()
        self.requestInterruption()

    def run(self):
        if self.isInterruptionRequested() or self._cancel_event.is_set():
            return
        try:
            # Pass API key directly to the SDK client — never mutate process environment variables
            from google import genai
            client = genai.Client(api_key=self.api_key)
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=f"{self.prompt}\n\nDraft:\n{self.text}",
            )
            if not (self.isInterruptionRequested() or self._cancel_event.is_set()):
                self.finished.emit(response.text)
        except Exception as e:
            if not (self.isInterruptionRequested() or self._cancel_event.is_set()):
                self.error.emit(str(e))


class AntigravityDock(QDockWidget):
    """
    Air-Gapped Offline AI Assistant dock (keeps class name AntigravityDock for backward compatibility).
    Defaults to 100% local thermal-safe Eco-Mode Ollama (trusted US/EU models) with full-project
    context access and zero-RAM pure-Python heuristic fallback. Optional Cloud Gemini API stays
    strictly disabled unless explicitly enabled by the user.
    """

    review_requested = pyqtSignal()
    _KEYRING_SERVICE = "Multi-Writer"
    _KEYRING_ACCOUNT = "gemini_api_key"
    _DEFAULT_REVIEW_BTN_TEXT = "✨ Review Active Draft (Offline)"

    def __init__(self, parent=None):
        super().__init__("Offline AI Assistant (Air-Gapped)", parent)
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.LeftDockWidgetArea)

        self._session_api_key: str = ""
        self._is_dark_theme: bool = True
        self._project_provider: Optional[Callable[[], Dict[str, Any]]] = None
        self._last_project_summary: Dict[str, Any] = {}
        self._status_kind: str = "heuristic"  # "ready", "standby", "heuristic"
        self.ollama_runtime = ManagedOllamaRuntime(endpoint="http://127.0.0.1:11434")
        self.worker: Optional[QThread] = None
        self._action_worker: Optional[OllamaActionWorker] = None
        self._retired_workers: List[Any] = []

        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # 1. Live Air-Gapped Status & Project Index Badges
        self.lbl_ai_status = QLabel("🔵 Offline Heuristic Mode (0% extra RAM — No internet)")
        self.lbl_ai_status.setWordWrap(True)
        layout.addWidget(self.lbl_ai_status)

        self.lbl_project_index = QLabel("📚 Project Context: Active draft only")
        self.lbl_project_index.setWordWrap(True)
        layout.addWidget(self.lbl_project_index)

        # 2. Context Scope Selector (Default: Entire Project!)
        scope_row = QHBoxLayout()
        scope_row.setSpacing(6)
        self.lbl_scope = QLabel("Scope:")
        scope_row.addWidget(self.lbl_scope)
        self.cb_scope = QComboBox()
        self.cb_scope.addItem(
            "Entire Project (All Chapters, Bible, Timeline, Refs & Data)",
            "entire_project",
        )
        self.cb_scope.addItem("Active Chapter Only", "active_chapter")
        self.cb_scope.setToolTip(
            "Choose whether the offline AI reasons across your entire project or only the active chapter"
        )
        scope_row.addWidget(self.cb_scope, 1)
        layout.addLayout(scope_row)

        # 3. Trusted Local Model Selector
        model_row = QHBoxLayout()
        model_row.setSpacing(6)
        self.lbl_model = QLabel("Model:")
        model_row.addWidget(self.lbl_model)
        self.cb_model = QComboBox()
        self.cb_model.setToolTip("Select a trusted, lightweight local model for air-gapped inference")
        self._populate_models()
        self.cb_model.currentIndexChanged.connect(self._on_model_or_thermal_changed)
        model_row.addWidget(self.cb_model, 1)
        layout.addLayout(model_row)

        # 4. Hardware Thermal Safety Controls (CPU thread cap + Eco CPU-Only GPU=0)
        thermal_row = QHBoxLayout()
        thermal_row.setSpacing(6)
        self.lbl_threads = QLabel("CPU Cap:")
        thermal_row.addWidget(self.lbl_threads)

        self.spin_threads = QSpinBox()
        self.spin_threads.setRange(1, 4)
        self.spin_threads.setValue(2)
        self.spin_threads.setSuffix(" cores")
        self.spin_threads.setToolTip("Limit CPU cores used by offline AI to keep laptop cool and quiet")
        self.spin_threads.valueChanged.connect(self._on_model_or_thermal_changed)
        thermal_row.addWidget(self.spin_threads)

        self.chk_eco_cpu = QCheckBox("Eco CPU-Only (Cool & Low RAM)")
        self.chk_eco_cpu.setChecked(True)
        self.chk_eco_cpu.setToolTip("Disable GPU offloading (num_gpu=0) to prevent laptop heat & VRAM pressure")
        thermal_row.addWidget(self.chk_eco_cpu, 1)
        layout.addLayout(thermal_row)

        # 5. Preset Prompt Selector + Free-Form Question Input
        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        self.lbl_preset = QLabel("Focus:")
        preset_row.addWidget(self.lbl_preset)
        self.cb_prompt_preset = QComboBox()
        for preset_label, _instr in PROMPT_PRESETS:
            self.cb_prompt_preset.addItem(preset_label, preset_label)
        self.cb_prompt_preset.currentIndexChanged.connect(self._on_preset_changed)
        preset_row.addWidget(self.cb_prompt_preset, 1)
        layout.addLayout(preset_row)

        self.txt_prompt = QLineEdit()
        self.txt_prompt.setPlaceholderText("Ask anything about your project (chapters, bible, timeline, refs, data)...")
        self.txt_prompt.returnPressed.connect(self._on_analyze_clicked)
        layout.addWidget(self.txt_prompt)

        # 6. Primary Offline Controls
        self.btn_analyze = QPushButton(self._DEFAULT_REVIEW_BTN_TEXT)
        self.btn_analyze.setProperty("variant", "primary")
        self.btn_analyze.setToolTip("Run 100% air-gapped offline AI review (zero outbound internet)")
        self.btn_analyze.clicked.connect(self._on_analyze_clicked)
        layout.addWidget(self.btn_analyze)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(4)
        self.btn_start_ai = QPushButton("🚀 Start Offline AI")
        self.btn_start_ai.setToolTip("Start the local loopback-only Ollama daemon (127.0.0.1)")
        self.btn_start_ai.clicked.connect(self._on_start_offline_ai)
        ctrl_row.addWidget(self.btn_start_ai)

        self.btn_cool_down = QPushButton("🧊 Unload & Cool Down")
        self.btn_cool_down.setToolTip("Immediately unload active model from RAM and stop managed Ollama")
        self.btn_cool_down.clicked.connect(self._on_cool_down_clicked)
        ctrl_row.addWidget(self.btn_cool_down)
        layout.addLayout(ctrl_row)

        self.btn_setup_model = QPushButton("📥 One-Time Model Setup")
        self.btn_setup_model.setToolTip(
            "Explicit opt-in: download the selected open-source model once to user-space storage, "
            "then stay 100% offline forever"
        )
        self.btn_setup_model.clicked.connect(self._on_setup_model_clicked)
        layout.addWidget(self.btn_setup_model)

        # 7. Optional Cloud Gemini API (Strictly Disabled & Hidden by Default!)
        self.chk_allow_cloud = QCheckBox("Enable Optional Cloud Gemini API (Requires Internet)")
        self.chk_allow_cloud.setChecked(False)
        self.chk_allow_cloud.setToolTip(
            "Disabled by default. Check only if you explicitly want to send drafts to Google Gemini Cloud."
        )
        self.chk_allow_cloud.toggled.connect(self._on_cloud_toggled)
        layout.addWidget(self.chk_allow_cloud)

        self.cloud_container = QWidget()
        cloud_layout = QVBoxLayout(self.cloud_container)
        cloud_layout.setContentsMargins(0, 0, 0, 0)
        cloud_layout.setSpacing(4)

        self.btn_set_key = QPushButton("Set API Key")
        self.btn_set_key.clicked.connect(self._set_key)
        self.btn_set_key.setVisible(False)
        cloud_layout.addWidget(self.btn_set_key)

        self.lbl_cloud_warn = QLabel(
            "Optional Cloud mode transmits your selected draft over HTTPS only after confirmation."
        )
        self.lbl_cloud_warn.setWordWrap(True)
        cloud_layout.addWidget(self.lbl_cloud_warn)

        self.cloud_container.setVisible(False)
        layout.addWidget(self.cloud_container)

        self.lbl_hint = QLabel(
            "100% air-gapped by default: runs on loopback 127.0.0.1 with Eco CPU caps, "
            "or falls back to zero-RAM heuristic review."
        )
        self.lbl_hint.setWordWrap(True)
        layout.addWidget(self.lbl_hint)

        # 8. Output Panel
        self.chat_display = QTextBrowser()
        self.chat_display.setPlaceholderText(
            "Offline AI whole-project reviews, continuity audits, and editorial feedback appear here..."
        )
        layout.addWidget(self.chat_display, 1)

        self.setWidget(widget)
        self.refresh_status()
        self.apply_theme(self._is_dark_theme)

    # ------------------------------------------------------------------
    # Model Catalog, Config & Status Refresh
    # ------------------------------------------------------------------

    def _populate_models(self, installed_models: Optional[List[str]] = None) -> None:
        prev_model = self.selected_model() if self.cb_model.count() > 0 else DEFAULT_LOCAL_MODEL
        self.cb_model.blockSignals(True)
        try:
            self.cb_model.clear()
            seen = set()
            for entry in SAFE_OFFLINE_MODELS:
                name = str(entry.get("name", "")).strip()
                label = str(entry.get("label", name))
                if not name or name in seen:
                    continue
                seen.add(name)
                self.cb_model.addItem(label, name)

            for raw_model in installed_models or []:
                m_name = str(raw_model or "").strip()
                if not m_name or m_name == "heuristic-v1" or m_name in seen:
                    continue
                seen.add(m_name)
                self.cb_model.addItem(f"{m_name} (Locally Installed)", m_name)

            idx = self.cb_model.findData(prev_model)
            if idx < 0:
                idx = self.cb_model.findData(DEFAULT_LOCAL_MODEL)
            self.cb_model.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self.cb_model.blockSignals(False)

    def selected_model(self) -> str:
        val = self.cb_model.currentData() if hasattr(self, "cb_model") else None
        if isinstance(val, str) and val.strip():
            return val.strip()
        if SAFE_OFFLINE_MODELS:
            return str(SAFE_OFFLINE_MODELS[0].get("name", DEFAULT_LOCAL_MODEL))
        return DEFAULT_LOCAL_MODEL

    def selected_scope(self) -> str:
        val = self.cb_scope.currentData() if hasattr(self, "cb_scope") else None
        if val in ("entire_project", "active_chapter"):
            return str(val)
        return "entire_project"

    def build_config(self) -> LocalAIConfig:
        return LocalAIConfig(
            backend="ollama",
            endpoint="http://127.0.0.1:11434",
            model=self.selected_model(),
            max_threads=int(self.spin_threads.value()),
            num_ctx=2048,
            num_predict=512,
            cpu_eco_mode=bool(self.chk_eco_cpu.isChecked()),
            keep_alive="2m",
            allow_remote=False,
        )

    def refresh_status(self) -> Dict[str, Any]:
        """Probes loopback Ollama and local bundle state without making outbound network calls."""
        selected = self.selected_model()
        threads = int(self.spin_threads.value())
        daemon_running = False
        installed_models: List[str] = []
        active_model = selected

        try:
            daemon_running = bool(self.ollama_runtime.is_daemon_running())
        except Exception:
            daemon_running = False

        if daemon_running:
            try:
                status = OfflineAIEngine(self.build_config()).check_local_model_status()
                if status.get("available"):
                    installed_models = [
                        str(m) for m in status.get("installed_models", []) if m and m != "heuristic-v1"
                    ]
                    if installed_models:
                        self._populate_models(installed_models)
                    active_model = str(status.get("active_model") or selected)
            except Exception:
                pass
            self._status_kind = "ready"
            self.lbl_ai_status.setText(
                f"🟢 Offline AI Ready ({active_model} • Air-Gapped • {threads} CPU cores)"
            )
            state_name = "ready"
        else:
            has_bin = False
            has_model = False
            try:
                has_bin = bool(self.ollama_runtime.find_ollama_binary())
                has_model = bool(self.ollama_runtime.has_bundled_model(selected))
            except Exception:
                pass

            if has_bin and has_model:
                self._status_kind = "standby"
                self.lbl_ai_status.setText(
                    f"🟡 Offline AI Bundled & Standing By ({selected} • 0% idle RAM)"
                )
                state_name = "standby"
            else:
                self._status_kind = "heuristic"
                self.lbl_ai_status.setText(
                    "🔵 Offline Heuristic Mode (0% extra RAM — No internet)"
                )
                state_name = "heuristic"

        self._style_status_label()
        return {
            "state": state_name,
            "daemon_running": daemon_running,
            "model": active_model,
            "threads": threads,
            "installed_models": installed_models,
        }

    def _on_model_or_thermal_changed(self, *_args) -> None:
        self.ollama_runtime.active_model = self.selected_model()
        self.refresh_status()

    def _on_preset_changed(self, *_args) -> None:
        if self.cb_prompt_preset.currentText() == "Custom Instruction":
            self.txt_prompt.setFocus()

    def _on_cloud_toggled(self, checked: bool) -> None:
        show_cloud = bool(checked)
        self.cloud_container.setVisible(show_cloud)
        self.btn_set_key.setVisible(show_cloud)

    # ------------------------------------------------------------------
    # Full Project-Wide Context Wiring
    # ------------------------------------------------------------------

    def set_project_provider(self, provider_fn: Optional[Callable[[], Dict[str, Any]]]) -> None:
        """Registers a callback returning live project modules for whole-project Offline AI access."""
        self._project_provider = provider_fn
        self.refresh_project_index()

    def _collect_project_snapshot(self) -> Dict[str, Any]:
        if not callable(self._project_provider):
            return {}
        try:
            snap = self._project_provider()
            return snap if isinstance(snap, dict) else {}
        except Exception:
            return {}

    def refresh_project_index(self) -> Dict[str, Any]:
        """Updates the live Project Context badge across Binder, Bible, Timeline, Refs, Data & Figures."""
        snap = self._collect_project_snapshot()
        project = snap.get("project")
        if project is None:
            self._last_project_summary = {}
            self.lbl_project_index.setText("📚 Project Context: Active draft only")
            return {}

        summary: Dict[str, Any] = {}
        if callable(build_full_project_context):
            try:
                ctx = build_full_project_context(
                    project,
                    active_doc_id=snap.get("active_doc_id"),
                    ref_manager=snap.get("ref_manager"),
                    data_studio_state=snap.get("data_studio_state"),
                    plottr_data=snap.get("plottr_data"),
                    asset_shelf_assets=snap.get("asset_shelf_assets"),
                    query="",
                    max_chars=512,
                )
                if isinstance(ctx, dict) and isinstance(ctx.get("summary"), dict):
                    summary = dict(ctx["summary"])
            except Exception:
                summary = {}

        if not summary:
            # Lightweight fallback summary if builder is unavailable
            items = getattr(project, "items", {}) or {}
            chapters = sum(1 for it in items.values() if getattr(it, "type", "") == "text")
            bible = sum(
                1 for it in items.values()
                if getattr(it, "type", "") in ("character", "location", "organization")
            )
            refs_mgr = snap.get("ref_manager")
            refs = len(getattr(refs_mgr, "references", {}) or {})
            ds_state = snap.get("data_studio_state")
            datasets = 1 if isinstance(ds_state, dict) and ds_state.get("dataset") else 0
            assets = snap.get("asset_shelf_assets") or []
            figs = len(assets) if isinstance(assets, list) else 0
            summary = {
                "chapters": chapters,
                "characters_world": bible,
                "references": refs,
                "datasets": datasets,
                "figures_tables": figs,
            }

        self._last_project_summary = summary
        chapters = int(summary.get("chapters", 0) or 0)
        bible = int(summary.get("characters_world", 0) or 0)
        refs = int(summary.get("references", 0) or 0)
        datasets = int(summary.get("datasets", 0) or 0)
        figs = int(summary.get("figures_tables", 0) or 0)
        plottr = int(summary.get("plottr_cards", 0) or 0)

        ch_lbl = "chapter" if chapters == 1 else "chapters"
        ref_lbl = "ref" if refs == 1 else "refs"
        ds_lbl = "dataset" if datasets == 1 else "datasets"
        fig_lbl = "figure" if figs == 1 else "figures"

        parts = [
            f"{chapters} {ch_lbl}",
            f"{bible} bible",
            f"{refs} {ref_lbl}",
            f"{datasets} {ds_lbl}",
            f"{figs} {fig_lbl}",
        ]
        if plottr > 0:
            card_lbl = "card" if plottr == 1 else "cards"
            parts.insert(2, f"{plottr} timeline {card_lbl}")

        self.lbl_project_index.setText("📚 Project Context: " + " • ".join(parts))
        return summary

    # ------------------------------------------------------------------
    # Theme Styling (Dark & Light Parity)
    # ------------------------------------------------------------------

    def _style_status_label(self) -> None:
        if self._is_dark_theme:
            palette = {
                "ready": ("#064e3b", "#a7f3d0", "#10b981"),
                "standby": ("#451a03", "#fde68a", "#f59e0b"),
                "heuristic": ("#172554", "#bfdbfe", "#3b82f6"),
            }
        else:
            palette = {
                "ready": ("#ecfdf5", "#065f46", "#10b981"),
                "standby": ("#fffbeb", "#92400e", "#f59e0b"),
                "heuristic": ("#eff6ff", "#1e40af", "#3b82f6"),
            }
        bg, fg, border = palette.get(self._status_kind, palette["heuristic"])
        self.lbl_ai_status.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {border}; "
            "border-radius: 6px; padding: 5px 8px; font-size: 11px; font-weight: 600;"
        )

    def apply_theme(self, dark: bool) -> None:
        """Applies cohesive Dark or Light styling to every control in the Offline AI dock."""
        self._is_dark_theme = bool(dark)
        self._style_status_label()

        if self._is_dark_theme:
            index_style = (
                "background-color: #1e293b; color: #cbd5e1; border: 1px solid #334155; "
                "border-radius: 5px; padding: 4px 7px; font-size: 11px;"
            )
            label_style = "color: #cbd5e1; font-size: 11px; font-weight: 600;"
            hint_style = "color: #94a3b8; font-size: 11px;"
            warn_style = "color: #fbbf24; font-size: 11px;"
            input_style = (
                "background-color: #0f172a; color: #f8fafc; "
                "border: 1px solid #334155; border-radius: 5px; padding: 4px 6px;"
            )
            check_style = "color: #e2e8f0; font-size: 11px;"
            browser_style = (
                "QTextBrowser { background-color: #0f172a; color: #e2e8f0; "
                "border: 1px solid #334155; border-radius: 6px; padding: 6px; }"
            )
        else:
            index_style = (
                "background-color: #f1f5f9; color: #334155; border: 1px solid #cbd5e1; "
                "border-radius: 5px; padding: 4px 7px; font-size: 11px;"
            )
            label_style = "color: #334155; font-size: 11px; font-weight: 600;"
            hint_style = "color: #64748b; font-size: 11px;"
            warn_style = "color: #b45309; font-size: 11px;"
            input_style = (
                "background-color: #ffffff; color: #0f172a; "
                "border: 1px solid #cbd5e1; border-radius: 5px; padding: 4px 6px;"
            )
            check_style = "color: #0f172a; font-size: 11px;"
            browser_style = (
                "QTextBrowser { background-color: #ffffff; color: #0f172a; "
                "border: 1px solid #cbd5e1; border-radius: 6px; padding: 6px; }"
            )

        self.lbl_project_index.setStyleSheet(index_style)
        for lbl in (self.lbl_scope, self.lbl_model, self.lbl_threads, self.lbl_preset):
            lbl.setStyleSheet(label_style)
        self.lbl_hint.setStyleSheet(hint_style)
        self.lbl_cloud_warn.setStyleSheet(warn_style)
        for ctrl in (self.cb_scope, self.cb_model, self.cb_prompt_preset, self.spin_threads, self.txt_prompt):
            ctrl.setStyleSheet(input_style)
        self.chk_eco_cpu.setStyleSheet(check_style)
        self.chk_allow_cloud.setStyleSheet(check_style)
        self.chat_display.setStyleSheet(browser_style)

    # ------------------------------------------------------------------
    # Primary Offline Runtime Controls
    # ------------------------------------------------------------------

    def _on_analyze_clicked(self, *_args):
        """Trigger draft/project review via connected slot or parent window."""
        self.review_requested.emit()

    def _on_start_offline_ai(self, *_args):
        self.ollama_runtime.active_model = self.selected_model()
        if self._action_worker and self._action_worker.isRunning():
            return
        self.btn_start_ai.setEnabled(False)
        self.btn_start_ai.setText("⏳ Starting...")
        self.chat_display.setMarkdown(
            f"Starting air-gapped local Ollama on `127.0.0.1:11434` (`{self.selected_model()}`)..."
        )
        worker = OllamaActionWorker(self.ollama_runtime, action="start", model_name=self.selected_model())
        worker.finished.connect(self._on_action_finished)
        self._action_worker = worker
        worker.start()

    def _on_cool_down_clicked(self, *_args):
        self.unload_and_cool_down()

    def unload_and_cool_down(self) -> bool:
        """Immediately cancels active inference, unloads model from RAM, and stops managed Ollama."""
        self._cancel_active_workers()
        model_name = self.selected_model()
        unloaded = False
        stopped = False
        try:
            unloaded = bool(self.ollama_runtime.unload_model(model_name))
        except Exception:
            pass
        try:
            stopped = bool(self.ollama_runtime.stop_managed_daemon())
        except Exception:
            pass
        self.btn_analyze.setText(self._DEFAULT_REVIEW_BTN_TEXT)
        self.btn_analyze.setEnabled(True)
        self.refresh_status()
        self.chat_display.setMarkdown(
            f"**🧊 Cooled Down:** Unloaded `{model_name}` from memory and stopped managed local Ollama "
            "(0% idle RAM & CPU)."
        )
        return bool(unloaded or stopped)

    def _on_setup_model_clicked(self, *_args):
        model_name = self.selected_model()
        meta = next((m for m in SAFE_OFFLINE_MODELS if m.get("name") == model_name), None)
        origin_hint = f" — {meta['origin']} ({meta.get('license', 'Open Weights')})" if meta and meta.get("origin") else ""
        size_hint = f" (~{meta['disk_mb']} MB disk, ~{meta['ram_mb']} MB RAM)" if meta else ""
        models_dir = ""
        try:
            models_dir = self.ollama_runtime.find_models_dir()
        except Exception:
            pass

        confirm = QMessageBox.question(
            self,
            "One-Time Offline Model Setup",
            f"Download trusted open-source model '{model_name}'{origin_hint}{size_hint} ONCE into user-space storage?\n\n"
            f"Storage location: {models_dir or 'User application data directory'}\n\n"
            "After this one-time setup completes, Multi-Writer stays 100% air-gapped and offline forever "
            "with zero outbound internet access.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        if self._action_worker and self._action_worker.isRunning():
            return
        self.btn_setup_model.setEnabled(False)
        self.btn_setup_model.setText("⏳ Downloading Once...")
        self.chat_display.setMarkdown(f"Downloading `{model_name}` once into user-space offline storage...")
        worker = OllamaActionWorker(self.ollama_runtime, action="pull", model_name=model_name)
        worker.progress.connect(lambda line: self.chat_display.setText(f"One-Time Setup ({model_name}):\n{line}"))
        worker.finished.connect(self._on_action_finished)
        self._action_worker = worker
        worker.start()

    def _on_action_finished(self, ok: bool, message: str):
        self.btn_start_ai.setText("🚀 Start Offline AI")
        self.btn_start_ai.setEnabled(True)
        self.btn_setup_model.setText("📥 One-Time Model Setup")
        self.btn_setup_model.setEnabled(True)
        self.refresh_status()
        prefix = "**✅ Offline AI Ready:** " if ok else "**ℹ️ Offline AI Notice:** "
        self.chat_display.setMarkdown(prefix + str(message))

    # ------------------------------------------------------------------
    # Optional Cloud Gemini Keyring Helpers (Phase-0 Security Parity)
    # ------------------------------------------------------------------

    def _get_stored_api_key(self) -> str:
        if self._session_api_key:
            return self._session_api_key
        try:
            import keyring
            val = keyring.get_password(self._KEYRING_SERVICE, self._KEYRING_ACCOUNT)
            if val:
                return val
        except Exception:
            pass
        return ""

    def _store_api_key(self, key: str) -> bool:
        self._session_api_key = key
        try:
            import keyring
            if key:
                keyring.set_password(self._KEYRING_SERVICE, self._KEYRING_ACCOUNT, key)
            else:
                keyring.delete_password(self._KEYRING_SERVICE, self._KEYRING_ACCOUNT)
            return True
        except Exception:
            return False

    def _load_api_key(self) -> str:
        return self._get_stored_api_key()

    def _save_api_key(self, key: str) -> bool:
        return self._store_api_key(key)

    def _set_key(self, *_args):
        curr = self._get_stored_api_key()
        key, ok = QInputDialog.getText(
            self,
            "Google Antigravity Key",
            "Enter your Google Gemini API Key:\n"
            "(Stored in OS keychain when 'keyring' is installed, otherwise kept in memory for this session only)",
            QLineEdit.EchoMode.Password,
            curr,
        )
        if ok:
            persisted = self._store_api_key(key.strip())
            if persisted:
                QMessageBox.information(self, "Saved", "API Key stored securely in your OS keychain.")
            else:
                QMessageBox.information(
                    self,
                    "Saved (Session Only)",
                    "API Key kept in memory for this session (install 'keyring' for OS keychain storage).",
                )

    # ------------------------------------------------------------------
    # Review Execution (Offline Air-Gapped Default + Optional Cloud)
    # ------------------------------------------------------------------

    def resolve_prompt(self, prompt: Optional[str] = None) -> str:
        if prompt and str(prompt).strip():
            return str(prompt).strip()
        custom = self.txt_prompt.text().strip() if hasattr(self, "txt_prompt") else ""
        if custom:
            return custom
        preset_label = self.cb_prompt_preset.currentText() if hasattr(self, "cb_prompt_preset") else ""
        return _PROMPT_PRESET_MAP.get(
            preset_label,
            "Provide concise editorial feedback on clarity, structure, and flow.",
        )

    def _cancel_active_workers(self) -> None:
        for attr in ("worker", "_action_worker"):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    w.cancel()
                except Exception:
                    pass
                try:
                    if w.isRunning():
                        self._retired_workers.append(w)
                except Exception:
                    pass
        for w in list(self._retired_workers):
            try:
                w.cancel()
            except Exception:
                pass

    def run_review(self, text: str = "", prompt: Optional[str] = None) -> None:
        """
        Executes a review of the active draft or entire project.
        Unless optional Cloud Gemini is explicitly enabled AND an API key is stored,
        ALWAYS runs 100% locally via LocalOfflineReviewWorker (zero internet calls).
        """
        effective_prompt = self.resolve_prompt(prompt)
        project_snapshot = self._collect_project_snapshot()
        scope = self.selected_scope()
        has_project = project_snapshot.get("project") is not None

        if not (text or "").strip() and not (has_project and scope == "entire_project"):
            self.chat_display.setMarkdown(
                "No draft text to review yet. Write a paragraph or open a project chapter, then click **Review Active Draft (Offline)**."
            )
            return

        # Optional Cloud Gemini branch (STRICTLY opt-in: checkbox checked AND key set AND user confirms!)
        cloud_enabled = bool(self.chk_allow_cloud.isChecked())
        api_key = self._get_stored_api_key() if cloud_enabled else ""
        if cloud_enabled and api_key:
            confirm = QMessageBox.question(
                self,
                "External Cloud Transmission",
                "Optional Cloud Gemini transmits your selected manuscript draft externally to Google Gemini "
                "Cloud servers over HTTPS.\n\nProceed with transmitting this draft?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if confirm != QMessageBox.StandardButton.Yes:
                return

            if self.worker and self.worker.isRunning():
                self.worker.cancel()

            self.btn_analyze.setText("⏳ Cloud analyzing...")
            self.btn_analyze.setEnabled(False)
            self.worker = AntigravityReviewWorker(effective_prompt, text, api_key)
            self.worker.finished.connect(self._on_finished)
            self.worker.error.connect(self._on_error)
            self.worker.start()
            return

        # Default 100% Air-Gapped Offline Branch (Eco-Mode Local Ollama + Pure-Python Heuristic)
        if self.worker and self.worker.isRunning():
            prev = self.worker
            prev.cancel()
            self._retired_workers.append(prev)

        config = self.build_config()
        self.ollama_runtime.active_model = config.model
        self.btn_analyze.setText("⏳ Analyzing Offline...")
        self.btn_analyze.setEnabled(False)

        worker = LocalOfflineReviewWorker(
            config=config,
            text=text,
            prompt=effective_prompt,
            runtime=self.ollama_runtime,
            auto_start_bundled=True,
            project_snapshot=project_snapshot,
            scope=scope,
        )
        worker.status_update.connect(lambda msg: self.chat_display.setMarkdown(f"*{msg}*"))
        worker.finished.connect(self._on_finished)
        worker.error.connect(self._on_error)
        self.worker = worker
        worker.start()

    def request_review(self, text: str, prompt: Optional[str] = None) -> None:
        """Backward-compatible entry point delegating to Offline-by-default run_review()."""
        self.run_review(text, prompt=prompt)

    def _on_finished(self, result: str):
        self.chat_display.setMarkdown(result)
        self.btn_analyze.setText(self._DEFAULT_REVIEW_BTN_TEXT)
        self.btn_analyze.setEnabled(True)
        self.refresh_status()

    def _on_error(self, err: str):
        self.chat_display.setText(f"AI Assistant Error: {err}")
        self.btn_analyze.setText(self._DEFAULT_REVIEW_BTN_TEXT)
        self.btn_analyze.setEnabled(True)

    def shutdown_runtime(self) -> None:
        """Cooperatively cancels all active workers and stops any managed local Ollama process."""
        self._cancel_active_workers()
        if PYQT_AVAILABLE:
            for w in [self.worker, self._action_worker, *self._retired_workers]:
                if w is not None and hasattr(w, "isRunning") and hasattr(w, "wait"):
                    try:
                        if w.isRunning():
                            w.wait(300)
                    except Exception:
                        pass
        self._retired_workers.clear()
        try:
            self.ollama_runtime.stop_managed_daemon()
        except Exception:
            pass
