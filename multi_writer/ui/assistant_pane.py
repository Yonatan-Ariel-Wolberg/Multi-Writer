"""
Multi-Writer — ScribeMind & PersonaIndex: Context Tracker & Offline AI Dock
==============================================================================
Module:       multi_writer.ui.assistant_pane
Layer:        Desktop UI — ScribeMind / PersonaIndex Assistant Dock
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`threading`); `multi_writer.{ai,analysis}`;
              optional LGPLv3 `PySide6` via `qt_compat`

Purpose:
    Implements the right-hand `LocalContextDock` (PersonaIndex live entity
    extraction) and `AntigravityDock` (ScribeMind air-gapped offline AI dock
    with 16 GB RAM Turbo-Eco `mistral.rs`/Ollama/Zero-LLM backends, 65 auto-
    routed skills, custom `<project>/ai_skills/*.md` editor, and strictly
    opt-in remote mode).

Security & Rootless Invariants:
    - Defaults strictly to local MIT/Apache-2.0 models (`smollm2:1.7b`) bound
      to `127.0.0.1` with zero outbound traffic unless explicitly opted in.
    - Keeps optional API credentials in OS keyring or ephemeral memory only;
      sanitizes assistant HTML/Markdown and cancels `QThread` workers cleanly.

Key Exports:
    - `escape_assistant_html`, `sanitize_assistant_markdown`,
      `EntityAnalysisWorker`, `LocalContextDock`, `LocalOfflineReviewWorker`,
      `OllamaActionWorker`, `OfflineSkillWorker`, `CustomSkillDialog`,
      `AntigravityReviewWorker`, `AntigravityDock`
"""

import html as _html
import os
import re as _re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from multi_writer.ui.theme import get_theme_tokens, normalize_theme_mode
from multi_writer.ui.qt_compat import (
    QtWidgets,
    QtCore,
    QtGui,
    Signal,
    pyqtSignal,
    Slot,
    pyqtSlot,
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    WEBENGINE_AVAILABLE,
    can_use_webengine,
)

_logger = get_logger("ui.assistant_pane")

_DANGEROUS_MD_LINK_RE = _re.compile(
    r"(\[[^\]]*\]\(\s*)(?:javascript|vbscript|data)\s*:[^)]*(\))",
    _re.IGNORECASE,
)


def escape_assistant_html(text: str) -> str:
    """Escape raw HTML characters so untrusted user/model text cannot inject HTML into QTextBrowser."""
    return _html.escape(str(text or ""), quote=True)


def sanitize_assistant_markdown(markdown_text: str) -> str:
    """Escape raw HTML tags and neutralize dangerous link schemes before QTextBrowser.setMarkdown()."""
    raw = str(markdown_text or "")
    # Escape all angle brackets so raw HTML tags (<script>, <img src=...>, <a href=...>) never render as DOM nodes
    escaped = raw.replace("<", "&lt;").replace(">", "&gt;")
    # Also block dangerous Markdown link schemes (javascript:, vbscript:, data:)
    escaped = _DANGEROUS_MD_LINK_RE.sub(r"\1#blocked\2", escaped)
    return escaped

if QT_AVAILABLE:
    QDockWidget = QtWidgets.QDockWidget
    QWidget = QtWidgets.QWidget
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QFormLayout = QtWidgets.QFormLayout
    QLabel = QtWidgets.QLabel
    QListWidget = QtWidgets.QListWidget
    QPushButton = QtWidgets.QPushButton
    QTextBrowser = QtWidgets.QTextBrowser
    QPlainTextEdit = QtWidgets.QPlainTextEdit
    QInputDialog = QtWidgets.QInputDialog
    QMessageBox = QtWidgets.QMessageBox
    QDialog = QtWidgets.QDialog
    QLineEdit = QtWidgets.QLineEdit
    QComboBox = QtWidgets.QComboBox
    QSpinBox = QtWidgets.QSpinBox
    QDoubleSpinBox = QtWidgets.QDoubleSpinBox
    QCheckBox = QtWidgets.QCheckBox
    QFrame = QtWidgets.QFrame
    QScrollArea = getattr(QtWidgets, "QScrollArea", QtWidgets.QWidget)
    Qt = QtCore.Qt
    QThread = QtCore.QThread
else:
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
            self.clicked = Signal()
            self.itemClicked = Signal()
            self.itemDoubleClicked = Signal()
            self.returnPressed = Signal()
            self.textChanged = Signal()

        def windowTitle(self) -> str:
            return self._window_title

        def setWindowTitle(self, title: str):
            self._window_title = str(title)

        def resize(self, *a):
            pass

        def close(self):
            self._visible = False

        def accept(self):
            self._visible = False

        def reject(self):
            self._visible = False

        def exec(self) -> int:
            return 0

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

        def addRow(self, *a, **k):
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

        def setPlainText(self, txt):
            self._text = str(txt)

        def toPlainText(self) -> str:
            return self._text

        def setMarkdown(self, txt):
            self._text = str(txt)

        def text(self) -> str:
            return self._text

        def setMaximumHeight(self, *a):
            pass

        def setMinimumHeight(self, *a):
            pass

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

    class QDialog(_DummyWidget):
        pass

    class QFrame(_DummyWidget):
        class Shape:
            NoFrame = 0
            HLine = 4
            StyledPanel = 6

        def setFrameShape(self, *a):
            pass

    class QScrollArea(_DummyWidget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._inner_widget = None

        def setWidgetResizable(self, *a):
            pass

        def setFrameShape(self, *a):
            pass

        def setHorizontalScrollBarPolicy(self, *a):
            pass

        def setWidget(self, w):
            self._inner_widget = w

        def widget(self):
            return self._inner_widget

    class QVBoxLayout(_DummyWidget):
        pass

    class QHBoxLayout(_DummyWidget):
        pass

    class QFormLayout(_DummyWidget):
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

    class QPlainTextEdit(_DummyWidget):
        pass

    class QLineEdit(_DummyWidget):
        class EchoMode:
            Password = 2
            Normal = 0

    class QComboBox(_DummyWidget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._combo_items: List[Tuple[str, Any]] = []
            self._current_index: int = -1
            self.currentIndexChanged = Signal()
            self.currentTextChanged = Signal()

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
            self.valueChanged = Signal()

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

    class QDoubleSpinBox(_DummyWidget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._min = 0.0
            self._max = 2.0
            self._step = 0.05
            self._decimals = 2
            self._value = 0.25
            self.valueChanged = Signal()

        def setRange(self, lo: float, hi: float):
            self._min = float(lo)
            self._max = float(hi)
            self._value = max(self._min, min(self._max, self._value))

        def setSingleStep(self, step: float):
            self._step = float(step)

        def setDecimals(self, dec: int):
            self._decimals = int(dec)

        def setValue(self, val: float):
            clamped = max(self._min, min(self._max, float(val)))
            changed = clamped != self._value
            self._value = clamped
            if changed and not self._signals_blocked:
                self.valueChanged.emit(self._value)

        def value(self) -> float:
            return self._value

    class QCheckBox(_DummyWidget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._checked = False
            self.toggled = Signal()
            self.stateChanged = Signal()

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

        class ScrollBarPolicy:
            ScrollBarAlwaysOff = 1
            ScrollBarAsNeeded = 0

from ..ai.offline_ai import (
    DEFAULT_OFFLINE_MODEL,
    OFFLINE_MODEL_TIERS,
    SAFE_OFFLINE_MODELS,
    LocalAIConfig,
    OfflineAIEngine,
    ManagedOllamaRuntime,
    analyze_full_manuscript_mapreduce,
    audit_ai_response_numbers,
    build_full_project_context,
    build_tracked_change_patch,
    check_ram_budget_for_tier,
    collect_troubleshooting_context,
    detect_system_memory_gb,
    recommend_safe_model_tier,
)
from ..ai.skills import (
    OfflineAISkill,
    VALID_SKILL_MODULES,
    VALID_SKILL_SCOPES,
    list_skills,
    get_skill,
    save_custom_skill,
    delete_custom_skill,
)

from ..analysis.nlp_context import LocalEntityTracker


DEFAULT_LOCAL_MODEL = DEFAULT_OFFLINE_MODEL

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
    worker_stopped = pyqtSignal()

    def __init__(self, tracker: LocalEntityTracker, text: str, generation: int = 0):
        super().__init__()
        self.tracker = tracker
        self.text = text
        self.generation = generation
        self._cancel_event = threading.Event()

    def cancel(self):
        """Cooperatively request cancellation without unsafe thread termination."""
        # Cooperative stop only: set both Python event and Qt interruption flag so worker exits cleanly
        self._cancel_event.set()
        self.requestInterruption()

    def run(self):
        try:
            if self.isInterruptionRequested() or self._cancel_event.is_set():
                return
            try:
                res = self.tracker.analyze(self.text)
                if not (self.isInterruptionRequested() or self._cancel_event.is_set()):
                    self.finished.emit(self.generation, res)
            except Exception as exc:
                log_suppressed(_logger, "EntityAnalysisWorker analysis failed", exc)
                if not (self.isInterruptionRequested() or self._cancel_event.is_set()):
                    self.finished.emit(self.generation, {"characters": [], "locations": [], "organizations": []})
        finally:
            self.worker_stopped.emit()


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

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        """Applies cohesive Dark, Light, or Sepia styling to the entity tracker lists and labels."""
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        header_style = f"color: {t['text']}; font-weight: 600;"
        hint_style = f"color: {t['text_muted']}; font-size: 11px;"
        list_style = (
            f"QListWidget {{ background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; padding: 3px; }}"
        )
        self.lbl_hint.setStyleSheet(hint_style)
        for lbl in (self.lbl_chars, self.lbl_locs, self.lbl_orgs):
            lbl.setStyleSheet(header_style)
        for lst in (self.list_chars, self.list_locs, self.list_orgs):
            lst.setStyleSheet(list_style)

    def _on_worker_stopped(self) -> None:
        """GUI-thread bound slot invoked when an EntityAnalysisWorker finishes."""
        self._prune_retired_workers()
        cur = self._worker
        if cur is not None and hasattr(cur, "isRunning") and not cur.isRunning():
            self._cleanup_worker(cur)

    def _retire_worker(self, prev: Any) -> None:
        if prev is None:
            return
        try:
            prev.cancel()
        except Exception as exc:
            log_suppressed(_logger, "Failed cancelling previous EntityAnalysisWorker", exc)
        if prev not in self._retired_workers:
            self._retired_workers.append(prev)
        if hasattr(prev, "worker_stopped"):
            prev.worker_stopped.connect(self._on_worker_stopped)
        self._prune_retired_workers()

    def _prune_retired_workers(self) -> None:
        for w in list(self._retired_workers):
            try:
                if hasattr(w, "isRunning") and not w.isRunning():
                    self._retired_workers.remove(w)
            except Exception as exc:
                log_suppressed(_logger, "Failed checking EntityAnalysisWorker running state", exc)

    def analyze_text(self, text: str):
        self._generation += 1
        current_gen = self._generation

        if self._worker and self._worker.isRunning():
            self._retire_worker(self._worker)

        if not text.strip():
            self._update_ui(current_gen, {"characters": [], "locations": [], "organizations": []})
            return

        worker = EntityAnalysisWorker(self.tracker, text, generation=current_gen)
        worker.finished.connect(self._update_ui)
        worker.worker_stopped.connect(self._on_worker_stopped)
        self._worker = worker
        worker.start()

    def _cleanup_worker(self, worker):
        if worker is None:
            return
        if QT_AVAILABLE and hasattr(QThread, "currentThread") and QThread.currentThread() is worker:
            return
        try:
            if hasattr(worker, "isRunning") and worker.isRunning() and hasattr(worker, "wait"):
                worker.wait(500)
            if hasattr(worker, "isRunning") and worker.isRunning():
                if worker not in self._retired_workers:
                    self._retired_workers.append(worker)
                return
        except Exception as exc:
            log_suppressed(_logger, "Failed waiting for EntityAnalysisWorker exit during cleanup", exc)
            return
        if worker in self._retired_workers:
            self._retired_workers.remove(worker)

    def shutdown(self, timeout_ms: int = 2000) -> None:
        """Gracefully cancel and wait for any running EntityAnalysisWorker QThreads."""
        self._generation += 1
        candidates: List[Any] = []
        if self._worker is not None:
            candidates.append(self._worker)
            self._worker = None
        candidates.extend(self._retired_workers)
        still_running: List[Any] = []
        for w in candidates:
            if w is None:
                continue
            try:
                w.cancel()
            except Exception as exc:
                log_suppressed(_logger, "Failed cancelling EntityAnalysisWorker during shutdown", exc)
            try:
                if hasattr(w, "isRunning") and w.isRunning() and hasattr(w, "wait"):
                    w.wait(int(timeout_ms))
                if hasattr(w, "isRunning") and w.isRunning():
                    still_running.append(w)
            except Exception as exc:
                log_suppressed(_logger, "Failed waiting on EntityAnalysisWorker during shutdown", exc)
        self._retired_workers = still_running

    def closeEvent(self, event: Any) -> None:
        """Stop any running entity-analysis worker threads cleanly when the dock closes."""
        try:
            self.shutdown(timeout_ms=1500)
        except Exception as exc:
            log_suppressed(_logger, "LocalContextDock.shutdown failed in closeEvent", exc)
        super_close = getattr(super(), "closeEvent", None)
        if callable(super_close) and event is not None:
            super_close(event)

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
    off the GUI thread with live token streaming and strict cooperative cancellation.
    """

    finished = pyqtSignal(str)
    error = pyqtSignal(str)
    status_update = pyqtSignal(str)
    token_received = pyqtSignal(str)
    worker_stopped = pyqtSignal()

    def __init__(
        self,
        config: LocalAIConfig,
        text: str,
        prompt: str,
        runtime: Optional[ManagedOllamaRuntime] = None,
        auto_start_bundled: bool = True,
        project_snapshot: Optional[Dict[str, Any]] = None,
        scope: str = "entire_project",
        chat_history: Optional[List[Dict[str, str]]] = None,
    ):
        super().__init__()
        self.config = config
        self.text = text or ""
        self.prompt = prompt or "Provide concise editorial feedback on clarity, structure, and flow."
        self.runtime = runtime
        self.auto_start_bundled = bool(auto_start_bundled)
        self.project_snapshot = project_snapshot or {}
        self.scope = scope or "entire_project"
        self.chat_history = list(chat_history or [])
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
        try:
            if self._is_cancelled():
                return
            # Auto-start bundled managed Ollama on 127.0.0.1 ONLY when bundled & standing by
            if self.auto_start_bundled and self.runtime is not None:
                try:
                    if not self.runtime.is_daemon_running():
                        if self.runtime.find_ollama_binary() and self.runtime.has_bundled_model(self.config.model):
                            self.status_update.emit(f"Starting air-gapped Ollama ({self.config.model})...")
                            self.runtime.start_managed_daemon()
                except Exception as exc:
                    log_suppressed(_logger, "Auto-start bundled Ollama skipped", exc)

            if self._is_cancelled():
                return

            engine = OfflineAIEngine(self.config)
            project = self.project_snapshot.get("project")
            use_project_wide = (
                project is not None
                and hasattr(engine, "ask_project")
                and (self.scope == "entire_project" or bool(self.project_snapshot.get("active_doc_id")))
            )

            def _emit_token(delta: str) -> None:
                if delta and not self._is_cancelled():
                    self.token_received.emit(str(delta))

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
                    on_token=_emit_token,
                    cancel_event=self._cancel_event,
                    chat_history=self.chat_history,
                )
            else:
                res = engine.review_manuscript(
                    self.text,
                    self.prompt,
                    on_token=_emit_token,
                    cancel_event=self._cancel_event,
                    chat_history=self.chat_history,
                )

            if self._is_cancelled():
                return

            if res is not None and (
                getattr(res, "source", "") == "cancelled"
                or (isinstance(getattr(res, "data", None), dict) and res.data.get("cancelled"))
            ):
                return

            feedback = ""
            rag_sources: List[Dict[str, Any]] = []
            if res is not None and isinstance(getattr(res, "data", None), dict):
                feedback = str(res.data.get("feedback", "")).strip()
                rag_sources = list(res.data.get("rag_sources") or [])
            if not feedback:
                feedback = getattr(res, "error_message", None) or "No feedback returned."

            source = getattr(res, "source", "heuristic_engine")
            scope_label = "Entire Project" if use_project_wide and self.scope == "entire_project" else "Active Draft"
            if source == "ollama":
                model_used = res.data.get("model", self.config.model)
                threads = res.data.get("threads", self.config.max_threads)
                eco_tag = "Eco CPU-Only" if res.data.get("eco_mode", self.config.cpu_eco_mode) else "GPU-Assisted"
                is_external = bool(
                    self.runtime is not None
                    and getattr(self.runtime, "is_external_daemon", False)
                )
                if is_external:
                    header = (
                        f"**🟢 External Local Ollama (unmanaged) ({model_used} • {scope_label})**\n\n"
                    )
                else:
                    header = (
                        f"**🟢 Offline AI ({model_used} • Air-Gapped • {threads} CPU cores • {eco_tag} • {scope_label})**\n\n"
                    )
            else:
                header = f"**🔵 Offline Heuristic Mode (0% extra RAM • No internet • {scope_label})**\n\n"

            sources_footer = ""
            if rag_sources:
                cited = ", ".join(
                    f"`{src.get('title', 'Untitled')}`"
                    + (f" (BM25 {src['score']:.2f})" if src.get("type") != "active" and src.get("score", 0) > 0 else "")
                    for src in rag_sources[:5]
                )
                sources_footer = f"\n\n---\n**Grounded Sources (BM25 RAG):** {cited}"

            self.finished.emit(header + feedback + sources_footer)
        except Exception as exc:
            if not self._is_cancelled():
                self.error.emit(str(exc))
        finally:
            self.worker_stopped.emit()


class OllamaActionWorker(QThread):
    """Runs managed Ollama daemon start or explicit one-time model pull off the GUI thread."""

    finished = pyqtSignal(bool, str)
    progress = pyqtSignal(str)
    worker_stopped = pyqtSignal()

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
        try:
            if self._is_cancelled():
                return
            if self.action == "start":
                ok, msg = self.runtime.start_managed_daemon()
            elif self.action == "pull":
                def _on_prog(line: str):
                    if not self._is_cancelled():
                        self.progress.emit(str(line))

                ok, msg = self.runtime.pull_model_once(
                    self.model_name,
                    progress_callback=_on_prog,
                    allow_remote=True,
                )
            else:
                ok, msg = False, f"Unknown offline runtime action: {self.action}"

            if not self._is_cancelled():
                self.finished.emit(bool(ok), str(msg))
        except Exception as exc:
            if not self._is_cancelled():
                self.finished.emit(False, str(exc))
        finally:
            self.worker_stopped.emit()


class OfflineSkillWorker(QThread):
    """
    Runs a built-in or custom per-project Offline AI Skill off the GUI thread with
    live token streaming and strict cooperative cancellation (zero unsafe thread termination).
    """

    finished = pyqtSignal(object)
    error = pyqtSignal(str)
    status_update = pyqtSignal(str)
    token_received = pyqtSignal(str)
    worker_stopped = pyqtSignal()

    def __init__(
        self,
        config: LocalAIConfig,
        skill_id: str,
        project_snapshot: Dict[str, Any],
        user_question: str = "",
        runtime: Optional[ManagedOllamaRuntime] = None,
        auto_start_bundled: bool = True,
    ):
        super().__init__()
        self.config = config
        self.skill_id = str(skill_id or "").strip()
        self.project_snapshot = dict(project_snapshot or {})
        self.user_question = str(user_question or "")
        self.runtime = runtime
        self.auto_start_bundled = bool(auto_start_bundled)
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
        try:
            if self._is_cancelled():
                return
            if self.auto_start_bundled and self.runtime is not None:
                try:
                    if not self.runtime.is_daemon_running():
                        if self.runtime.find_ollama_binary() and self.runtime.has_bundled_model(self.config.model):
                            self.status_update.emit(f"Starting air-gapped Ollama ({self.config.model})...")
                            self.runtime.start_managed_daemon()
                except Exception as exc:
                    log_suppressed(_logger, "Auto-start bundled Ollama for skill skipped", exc)

            if self._is_cancelled():
                return

            def _emit_token(delta: str) -> None:
                if delta and not self._is_cancelled():
                    self.token_received.emit(str(delta))

            engine = OfflineAIEngine(self.config)
            res = engine.run_skill(
                self.skill_id,
                self.project_snapshot.get("project"),
                active_doc_id=self.project_snapshot.get("active_doc_id"),
                user_question=self.user_question,
                ref_manager=self.project_snapshot.get("ref_manager"),
                data_studio_state=self.project_snapshot.get("data_studio_state"),
                plottr_data=self.project_snapshot.get("plottr_data"),
                asset_shelf_assets=self.project_snapshot.get("asset_shelf_assets"),
                on_token=_emit_token,
                cancel_event=self._cancel_event,
            )
            if not self._is_cancelled() and not (
                res is not None
                and (
                    getattr(res, "source", "") == "cancelled"
                    or (isinstance(getattr(res, "data", None), dict) and res.data.get("cancelled"))
                )
            ):
                self.finished.emit(res)
        except Exception as exc:
            if not self._is_cancelled():
                self.error.emit(str(exc))
        finally:
            self.worker_stopped.emit()


class CustomSkillDialog(QDialog):
    """Modal dialog for creating, saving, and deleting custom per-project `<project>/ai_skills/*.md`."""

    def __init__(
        self,
        project_root: Optional[str],
        existing_skill: Optional[OfflineAISkill] = None,
        dark: bool = True,
        mode: Optional[str] = None,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.project_root = project_root
        self.existing_skill = existing_skill
        self.saved_path: Optional[str] = None
        self.saved_skill_id: Optional[str] = None
        self.deleted_skill_id: Optional[str] = None
        self._theme_mode: str = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme: bool = (self._theme_mode == "dark")

        self.setWindowTitle("Custom Offline AI Skill (<project>/ai_skills/*.md)")
        self.resize(560, 480)
        self._init_ui()
        if existing_skill is not None:
            self._load_skill(existing_skill)
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        form = QFormLayout()
        self.txt_name = QLineEdit()
        self.txt_name.setPlaceholderText("e.g. Clinical POPIA & De-Identification Gate")
        form.addRow("Skill Name:", self.txt_name)

        self.txt_skill_id = QLineEdit()
        self.txt_skill_id.setPlaceholderText("e.g. clinical_popia_gate (auto-generated if blank)")
        form.addRow("Skill ID:", self.txt_skill_id)

        self.txt_description = QLineEdit()
        self.txt_description.setPlaceholderText("Short summary of what this offline skill audits or rewrites...")
        form.addRow("Description:", self.txt_description)

        self.cb_scope = QComboBox()
        for scope_val in sorted(VALID_SKILL_SCOPES):
            label = "Entire Project" if scope_val == "entire_project" else "Active Chapter"
            self.cb_scope.addItem(label, scope_val)
        idx_entire = self.cb_scope.findData("entire_project")
        if idx_entire >= 0:
            self.cb_scope.setCurrentIndex(idx_entire)
        form.addRow("Context Scope:", self.cb_scope)

        self.spin_temperature = QDoubleSpinBox()
        self.spin_temperature.setRange(0.0, 2.0)
        self.spin_temperature.setSingleStep(0.05)
        self.spin_temperature.setDecimals(2)
        self.spin_temperature.setValue(0.25)
        form.addRow("Temperature:", self.spin_temperature)

        self.spin_max_predict = QSpinBox()
        self.spin_max_predict.setRange(64, 2048)
        self.spin_max_predict.setValue(420)
        form.addRow("Max Tokens:", self.spin_max_predict)
        layout.addLayout(form)

        self.lbl_modules = QLabel("<b>Context Modules to Include:</b>")
        layout.addWidget(self.lbl_modules)

        mod_row = QHBoxLayout()
        mod_row.setSpacing(6)
        self.module_checkboxes: Dict[str, QCheckBox] = {}
        for mod in ("overview", "prose", "bible", "plottr", "refs", "data", "assets"):
            chk = QCheckBox(mod)
            chk.setChecked(mod in ("overview", "prose"))
            self.module_checkboxes[mod] = chk
            mod_row.addWidget(chk)
        layout.addLayout(mod_row)

        self.lbl_prompt = QLabel("<b>System Instructions (Compact for 360M–2B Local Models):</b>")
        layout.addWidget(self.lbl_prompt)

        self.txt_system_prompt = QPlainTextEdit()
        self.txt_system_prompt.setPlaceholderText(
            "Write concise, grounded instructions for your offline Apache-2.0 model..."
        )
        self.txt_system_prompt.setMinimumHeight(120)
        layout.addWidget(self.txt_system_prompt, 1)

        self.lbl_feedback = QLabel("")
        self.lbl_feedback.setWordWrap(True)
        layout.addWidget(self.lbl_feedback)

        btn_row = QHBoxLayout()
        self.btn_delete = QPushButton("Delete Custom Skill")
        self.btn_delete.clicked.connect(lambda: self.delete_skill())
        self.btn_delete.setVisible(bool(self.existing_skill and not self.existing_skill.builtin))
        btn_row.addWidget(self.btn_delete)
        btn_row.addStretch(1)

        self.btn_save = QPushButton("Save Custom Skill")
        self.btn_save.setProperty("variant", "primary")
        self.btn_save.clicked.connect(lambda: self.save_skill())
        btn_row.addWidget(self.btn_save)

        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.close)
        btn_row.addWidget(self.btn_close)
        layout.addLayout(btn_row)

    def _load_skill(self, skill: OfflineAISkill) -> None:
        self.txt_name.setText(skill.name)
        self.txt_skill_id.setText(skill.skill_id)
        self.txt_description.setText(skill.description)
        idx = self.cb_scope.findData(skill.scope)
        if idx >= 0:
            self.cb_scope.setCurrentIndex(idx)
        self.spin_temperature.setValue(float(skill.temperature))
        self.spin_max_predict.setValue(int(skill.max_predict))
        for mod, chk in self.module_checkboxes.items():
            chk.setChecked(mod in skill.modules)
        self.txt_system_prompt.setPlainText(skill.system_prompt)

    def build_skill(self) -> OfflineAISkill:
        name = self.txt_name.text().strip() or "Custom Skill"
        skill_id = self.txt_skill_id.text().strip() or name
        desc = self.txt_description.text().strip() or "Custom per-project offline AI skill."
        scope = str(self.cb_scope.currentData() or "entire_project")
        selected_mods = tuple(
            mod for mod, chk in self.module_checkboxes.items()
            if chk.isChecked() and mod in VALID_SKILL_MODULES
        ) or ("overview", "prose")
        prompt_body = self.txt_system_prompt.toPlainText().strip() or (
            f"Run the '{name}' editorial audit concisely without fabricating facts."
        )
        return OfflineAISkill(
            skill_id=skill_id,
            name=name,
            description=desc,
            system_prompt=prompt_body,
            scope=scope,
            modules=selected_mods,
            temperature=float(self.spin_temperature.value()),
            max_predict=int(self.spin_max_predict.value()),
            builtin=False,
        )

    def save_skill(self) -> Optional[str]:
        if not self.project_root:
            self.lbl_feedback.setText("Open or create a project first to store custom skills in ai_skills/.")
            return None
        try:
            skill = self.build_skill()
            saved_path = save_custom_skill(self.project_root, skill)
            self.saved_path = saved_path
            # Derive persisted sanitized ID from filename stem
            import os as _os
            self.saved_skill_id = _os.path.splitext(_os.path.basename(saved_path))[0]
            self.lbl_feedback.setText(f"Saved custom skill '{self.saved_skill_id}' to {saved_path}")
            self.accept()
            return saved_path
        except Exception as exc:
            self.lbl_feedback.setText(f"Could not save custom skill: {exc}")
            return None

    def delete_skill(self, skill_id: Optional[str] = None) -> bool:
        if not self.project_root:
            return False
        target_id = (
            skill_id
            or (self.existing_skill.skill_id if self.existing_skill is not None else "")
            or self.txt_skill_id.text().strip()
        )
        if not target_id:
            return False
        ok = delete_custom_skill(self.project_root, target_id)
        if ok:
            self.deleted_skill_id = target_id
            self.lbl_feedback.setText(f"Deleted custom skill '{target_id}'.")
            self.accept()
        else:
            self.lbl_feedback.setText(f"Skill '{target_id}' could not be deleted (built-in or missing).")
        return ok

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        self.setStyleSheet(
            f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
            f"QLabel {{ color: {t['text']}; background: transparent; }}"
            f"QCheckBox {{ color: {t['text']}; font-size: 11px; }}"
        )
        input_css = (
            f"background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; padding: 4px 6px;"
        )
        lbl_css = f"color: {t['text_muted']}; font-size: 11px;"
        for w in (
            self.txt_name,
            self.txt_skill_id,
            self.txt_description,
            self.cb_scope,
            self.spin_temperature,
            self.spin_max_predict,
            self.txt_system_prompt,
        ):
            w.setStyleSheet(input_css)
        for lbl in (self.lbl_modules, self.lbl_prompt, self.lbl_feedback):
            lbl.setStyleSheet(lbl_css)


class AntigravityReviewWorker(QThread):
    """Optional Cloud Gemini worker (only invoked when user explicitly opts in and confirms HTTPS)."""

    finished = pyqtSignal(str)
    error = pyqtSignal(str)
    worker_stopped = pyqtSignal()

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
        try:
            if self.isInterruptionRequested() or self._cancel_event.is_set():
                return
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
        finally:
            self.worker_stopped.emit()


class AntigravityDock(QDockWidget):
    """
    Air-Gapped Offline AI Assistant dock (keeps class name AntigravityDock for backward compatibility).
    Defaults to 100% local thermal-safe Eco-Mode Ollama (trusted US/EU models) with full-project
    context access and zero-RAM pure-Python heuristic fallback. Optional Cloud Gemini API stays
    strictly disabled unless explicitly enabled by the user.
    """

    review_requested = pyqtSignal()
    insert_response_requested = pyqtSignal(str)
    apply_tracked_change_requested = Signal(str)
    _KEYRING_SERVICE = "Multi-Writer"
    _KEYRING_ACCOUNT = "gemini_api_key"
    _DEFAULT_REVIEW_BTN_TEXT = "✨ Review Active Draft (Offline)"

    def __init__(self, parent=None):
        super().__init__("Offline AI Assistant (Air-Gapped)", parent)
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.LeftDockWidgetArea)

        # Keep API key strictly in-memory / OS keyring and bind local Ollama strictly to loopback
        self._session_api_key: str = ""
        self._is_dark_theme: bool = True
        self._project_provider: Optional[Callable[[], Dict[str, Any]]] = None
        self._diagnostics_provider: Optional[Callable[[], Dict[str, Any]]] = None
        self._active_project_key: Optional[str] = None
        self._last_project_summary: Dict[str, Any] = {}
        self._status_kind: str = "heuristic"  # "ready", "standby", "heuristic"
        self._skills_cache: List[OfflineAISkill] = []
        self.last_skill_result: Optional[Any] = None
        self.last_mapreduce_result: Optional[Dict[str, Any]] = None
        self.last_number_audit: Optional[Dict[str, Any]] = None
        self._last_source_text: str = ""
        self._system_ram_gb: float = detect_system_memory_gb()
        self._active_tier_id: str = "eco"
        self._tier_budgets: Dict[str, Dict[str, Any]] = {}
        self.ollama_runtime = ManagedOllamaRuntime(endpoint="http://127.0.0.1:11434")
        self.worker: Optional[QThread] = None
        self._action_worker: Optional[OllamaActionWorker] = None
        # Hold references to cancelled workers until finished so Qt never destroys an active QThread
        self._retired_workers: List[Any] = []
        self._stream_dirty: bool = False
        self._last_stream_flush_ts: float = 0.0
        self._stream_flush_interval_ms: int = 50
        self._stream_flush_timer: Any = None
        if QT_AVAILABLE and QtCore is not None and hasattr(QtCore, "QTimer"):
            tmr = QtCore.QTimer(self)
            if (
                hasattr(tmr, "setSingleShot")
                and hasattr(tmr, "setInterval")
                and hasattr(tmr, "timeout")
                and hasattr(tmr.timeout, "connect")
                and hasattr(tmr, "start")
                and hasattr(tmr, "stop")
                and hasattr(tmr, "isActive")
            ):
                tmr.setSingleShot(True)
                tmr.setInterval(self._stream_flush_interval_ms)
                tmr.timeout.connect(self._flush_stream_buffer)
                self._stream_flush_timer = tmr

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

        # Collapsible, scrollable controls drawer so chat_display keeps generous vertical space on 768p-900p screens
        self.btn_toggle_controls = QPushButton("▾ Controls, Skills & Runtime")
        self.btn_toggle_controls.setProperty("variant", "subtle")
        self.btn_toggle_controls.clicked.connect(lambda _checked=False: self.toggle_controls_section())
        layout.addWidget(self.btn_toggle_controls)

        self.controls_scroll = QScrollArea()
        if hasattr(self.controls_scroll, "setWidgetResizable"):
            self.controls_scroll.setWidgetResizable(True)
        if hasattr(self.controls_scroll, "setFrameShape") and hasattr(QFrame, "Shape"):
            self.controls_scroll.setFrameShape(QFrame.Shape.NoFrame)
        if hasattr(self.controls_scroll, "setHorizontalScrollBarPolicy") and hasattr(Qt, "ScrollBarPolicy"):
            self.controls_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        if hasattr(self.controls_scroll, "setMaximumHeight"):
            self.controls_scroll.setMaximumHeight(230)

        self._controls_container = QWidget()
        ctrl_vbox = QVBoxLayout(self._controls_container)
        ctrl_vbox.setContentsMargins(0, 0, 2, 0)
        ctrl_vbox.setSpacing(5)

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
        ctrl_vbox.addLayout(scope_row)

        # 3. Trusted Local Model Selector + Hardware-Aware RAM-Capped Tier Selector
        tier_row = QHBoxLayout()
        tier_row.setSpacing(6)
        self.lbl_tier = QLabel("Tier:")
        tier_row.addWidget(self.lbl_tier)
        self.cb_model_tier = QComboBox()
        self.cb_model_tier.setToolTip(
            "Hardware-aware RAM-capped US/EU model tiers (workstation_32gb is hard-locked below 24 GB RAM)"
        )
        self.cb_model_tier.currentIndexChanged.connect(self._on_tier_combo_changed)
        tier_row.addWidget(self.cb_model_tier, 1)
        ctrl_vbox.addLayout(tier_row)

        self.lbl_ram_budget = QLabel("")
        self.lbl_ram_budget.setWordWrap(True)
        ctrl_vbox.addWidget(self.lbl_ram_budget)
        self.refresh_ram_tiers(self._system_ram_gb)

        model_row = QHBoxLayout()
        model_row.setSpacing(6)
        self.lbl_model = QLabel("Model:")
        model_row.addWidget(self.lbl_model)
        self.cb_model = QComboBox()
        self.cb_model.setToolTip("Select a trusted, lightweight local model for air-gapped inference")
        self._populate_models()
        self.cb_model.currentIndexChanged.connect(self._on_model_or_thermal_changed)
        model_row.addWidget(self.cb_model, 1)
        ctrl_vbox.addLayout(model_row)

        # 4. Hardware Thermal Safety Controls (compact labels prevent horizontal overflow at 280-300px dock width)
        thermal_row = QHBoxLayout()
        thermal_row.setSpacing(6)
        self.lbl_threads = QLabel("CPU:")
        thermal_row.addWidget(self.lbl_threads)

        self.spin_threads = QSpinBox()
        self.spin_threads.setRange(1, 4)
        self.spin_threads.setValue(2)
        self.spin_threads.setSuffix("c")
        self.spin_threads.setToolTip("Limit CPU cores used by offline AI to keep laptop cool and quiet")
        self.spin_threads.valueChanged.connect(self._on_model_or_thermal_changed)
        thermal_row.addWidget(self.spin_threads)

        self.chk_eco_cpu = QCheckBox("Eco CPU-Only")
        self.chk_eco_cpu.setChecked(True)
        self.chk_eco_cpu.setToolTip("Disable GPU offloading (num_gpu=0) to prevent laptop heat & VRAM pressure")
        thermal_row.addWidget(self.chk_eco_cpu, 1)
        ctrl_vbox.addLayout(thermal_row)

        # 4b. Modular Offline AI Skill Picker (7 Built-In + Custom <project>/ai_skills/*.md)
        skill_row = QHBoxLayout()
        skill_row.setSpacing(6)
        self.lbl_skill = QLabel("Skill:")
        skill_row.addWidget(self.lbl_skill)
        self.cb_skill = QComboBox()
        self.cb_skill.setToolTip(
            "Select a 1B-optimized Offline AI Skill (7 built-in + custom <project>/ai_skills/*.md)"
        )
        self.cb_skill.currentIndexChanged.connect(self._on_skill_selection_changed)
        skill_row.addWidget(self.cb_skill, 1)
        ctrl_vbox.addLayout(skill_row)

        skill_btn_row = QHBoxLayout()
        skill_btn_row.setSpacing(4)
        self.btn_run_skill = QPushButton("⚡ Run Skill")
        self.btn_run_skill.setProperty("variant", "primary")
        self.btn_run_skill.setToolTip(
            "Run deterministic Python pre-check + targeted air-gapped Ollama synthesis for the selected skill"
        )
        self.btn_run_skill.clicked.connect(self._on_run_skill_clicked)
        skill_btn_row.addWidget(self.btn_run_skill, 1)

        self.btn_add_custom_skill = QPushButton("+ New Custom Skill")
        self.btn_add_custom_skill.setToolTip("Open visual editor to create a custom Markdown skill in <project>/ai_skills/")
        self.btn_add_custom_skill.clicked.connect(self._on_add_custom_skill_clicked)
        skill_btn_row.addWidget(self.btn_add_custom_skill)

        self.btn_delete_custom_skill = QPushButton("🗑")
        self.btn_delete_custom_skill.setToolTip("Delete selected custom skill (built-in skills are protected)")
        self.btn_delete_custom_skill.setEnabled(False)
        self.btn_delete_custom_skill.clicked.connect(self._on_delete_custom_skill_clicked)
        skill_btn_row.addWidget(self.btn_delete_custom_skill)
        ctrl_vbox.addLayout(skill_btn_row)

        # 4c. Whole-Manuscript Map-Reduce & Active Diagnostics Troubleshooter
        adv_row = QHBoxLayout()
        adv_row.setSpacing(4)
        self.btn_mapreduce = QPushButton("🗺 Whole-Manuscript Map-Reduce Analysis")
        self.btn_mapreduce.setToolTip(
            "Sequentially map & synthesize 100% of manuscript chapters in bounded cool chunks with zero truncation"
        )
        self.btn_mapreduce.clicked.connect(lambda _checked=False: self._on_mapreduce_clicked())
        adv_row.addWidget(self.btn_mapreduce, 1)
        ctrl_vbox.addLayout(adv_row)

        diag_row = QHBoxLayout()
        diag_row.setSpacing(4)
        self.btn_troubleshoot = QPushButton("🩺 Troubleshoot Active Diagnostics")
        self.btn_troubleshoot.setToolTip(
            "Collect LaTeX .log, DOCX/PDF parity, Mermaid/SQL/Calc/Notebook errors & Project Health into a grounded fix brief"
        )
        self.btn_troubleshoot.clicked.connect(lambda _checked=False: self._on_troubleshoot_clicked())
        diag_row.addWidget(self.btn_troubleshoot, 1)
        ctrl_vbox.addLayout(diag_row)

        # 5. Preset Prompt Selector
        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        self.lbl_preset = QLabel("Focus:")
        preset_row.addWidget(self.lbl_preset)
        self.cb_prompt_preset = QComboBox()
        for preset_label, _instr in PROMPT_PRESETS:
            self.cb_prompt_preset.addItem(preset_label, preset_label)
        self.cb_prompt_preset.currentIndexChanged.connect(self._on_preset_changed)
        preset_row.addWidget(self.cb_prompt_preset, 1)
        ctrl_vbox.addLayout(preset_row)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(4)
        self.btn_start_ai = QPushButton("🚀 Start AI")
        self.btn_start_ai.setToolTip("Start the local loopback-only Ollama daemon (127.0.0.1)")
        self.btn_start_ai.clicked.connect(self._on_start_offline_ai)
        ctrl_row.addWidget(self.btn_start_ai)

        self.btn_cool_down = QPushButton("🧊 Cool Down")
        self.btn_cool_down.setToolTip("Immediately unload active model from RAM and stop managed Ollama")
        self.btn_cool_down.clicked.connect(self._on_cool_down_clicked)
        ctrl_row.addWidget(self.btn_cool_down)
        ctrl_vbox.addLayout(ctrl_row)

        self.btn_setup_model = QPushButton("📥 One-Time Model Setup")
        self.btn_setup_model.setToolTip(
            "Explicit opt-in: download the selected open-source model once to user-space storage, "
            "then stay 100% offline forever"
        )
        self.btn_setup_model.clicked.connect(self._on_setup_model_clicked)
        ctrl_vbox.addWidget(self.btn_setup_model)

        # 7. Optional Cloud Gemini API (Strictly Disabled & Hidden by Default!)
        self.chk_allow_cloud = QCheckBox("Optional Cloud Gemini API (Internet)")
        self.chk_allow_cloud.setChecked(False)
        self.chk_allow_cloud.setToolTip(
            "Disabled by default. Check only if you explicitly want to send drafts to Google Gemini Cloud."
        )
        self.chk_allow_cloud.toggled.connect(self._on_cloud_toggled)
        ctrl_vbox.addWidget(self.chk_allow_cloud)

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
        ctrl_vbox.addWidget(self.cloud_container)

        self.lbl_hint = QLabel(
            "100% air-gapped by default: runs on loopback 127.0.0.1 with Eco CPU caps, "
            "or falls back to zero-RAM heuristic review."
        )
        self.lbl_hint.setWordWrap(True)
        ctrl_vbox.addWidget(self.lbl_hint)

        self.controls_scroll.setWidget(self._controls_container)
        self._controls_expanded: bool = True
        layout.addWidget(self.controls_scroll)

        # Always-visible Prompt Input & Primary Offline Controls
        self.txt_prompt = QLineEdit()
        self.txt_prompt.setPlaceholderText("Ask anything about your project (chapters, bible, timeline, refs, data)...")
        self.txt_prompt.returnPressed.connect(self._on_analyze_clicked)
        layout.addWidget(self.txt_prompt)

        primary_row = QHBoxLayout()
        primary_row.setSpacing(4)
        self.btn_analyze = QPushButton(self._DEFAULT_REVIEW_BTN_TEXT)
        self.btn_analyze.setProperty("variant", "primary")
        self.btn_analyze.setToolTip("Run 100% air-gapped offline AI review (zero outbound internet)")
        self.btn_analyze.clicked.connect(self._on_analyze_clicked)
        primary_row.addWidget(self.btn_analyze, 1)

        self.btn_stop_ai = QPushButton("⏹ Stop")
        self.btn_stop_ai.setToolTip("Cooperatively stop active offline AI token generation immediately")
        self.btn_stop_ai.setEnabled(False)
        self.btn_stop_ai.clicked.connect(self._on_stop_ai_clicked)
        primary_row.addWidget(self.btn_stop_ai)
        layout.addLayout(primary_row)
        self._stream_buffer: List[str] = []
        self._stream_header: str = ""

        # 8. Number-Hallucination Warning Banner + Output Panel + Multi-Turn Actions
        self.lbl_hallucination_warning = QLabel("")
        self.lbl_hallucination_warning.setWordWrap(True)
        self.lbl_hallucination_warning.setVisible(False)
        layout.addWidget(self.lbl_hallucination_warning)

        self.chat_display = QTextBrowser()
        if hasattr(self.chat_display, "setOpenExternalLinks"):
            self.chat_display.setOpenExternalLinks(False)
        if hasattr(self.chat_display, "setOpenLinks"):
            self.chat_display.setOpenLinks(False)
        self.chat_display.setMinimumHeight(180)
        self.chat_display.setPlaceholderText(
            "Offline AI whole-project reviews, continuity audits, and editorial feedback appear here..."
        )
        layout.addWidget(self.chat_display, 1)

        self.conversation_history: List[Dict[str, str]] = []
        self.last_assistant_response: str = ""
        self._pending_user_prompt: str = ""

        chat_footer = QHBoxLayout()
        chat_footer.setSpacing(4)
        self.btn_insert_ai = QPushButton("📋 Insert to Editor")
        self.btn_insert_ai.setToolTip("Insert the latest AI response cleanly at the cursor in the active editor")
        self.btn_insert_ai.setEnabled(False)
        self.btn_insert_ai.clicked.connect(self._on_insert_ai_clicked)
        chat_footer.addWidget(self.btn_insert_ai, 1)

        self.btn_apply_tracked_change = QPushButton("✏️ Apply as Tracked Change")
        self.btn_apply_tracked_change.setToolTip(
            "Format the AI suggestion as CriticMarkup {--old--}{++new++} so you can Accept/Reject safely"
        )
        self.btn_apply_tracked_change.setEnabled(False)
        self.btn_apply_tracked_change.clicked.connect(lambda _checked=False: self._on_apply_tracked_change_clicked())
        chat_footer.addWidget(self.btn_apply_tracked_change, 1)

        self.btn_clear_chat = QPushButton("🧹 Clear History")
        self.btn_clear_chat.setToolTip("Clear multi-turn conversation history and output pane")
        self.btn_clear_chat.clicked.connect(self.clear_conversation_history)
        chat_footer.addWidget(self.btn_clear_chat)
        layout.addLayout(chat_footer)

        self.setWidget(widget)
        self.refresh_skills()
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

    def refresh_ram_tiers(self, total_ram_gb: Optional[float] = None) -> Dict[str, Any]:
        """Refreshes Hardware-Aware Model Tier selector and locks tiers exceeding RAM safety ceiling."""
        if total_ram_gb is not None:
            self._system_ram_gb = float(total_ram_gb)
        rec = recommend_safe_model_tier(total_ram_gb=self._system_ram_gb)
        self._tier_budgets = dict(rec["all_tiers"])

        self.cb_model_tier.blockSignals(True)
        try:
            self.cb_model_tier.clear()
            for tid, meta in OFFLINE_MODEL_TIERS.items():
                b = self._tier_budgets[tid]
                if b["allowed"]:
                    lbl = f"{meta['label']} ({b['headroom_gb']:.1f} GB free)"
                else:
                    lbl = f"🔒 {meta['label']} [Locked on {self._system_ram_gb:.0f} GB RAM]"
                self.cb_model_tier.addItem(lbl, tid)
                if not b["allowed"] and QT_AVAILABLE and hasattr(self.cb_model_tier, "model"):
                    try:
                        q_model = self.cb_model_tier.model()
                        if q_model is not None and hasattr(q_model, "item"):
                            q_item = q_model.item(self.cb_model_tier.count() - 1)
                            if q_item is not None and hasattr(q_item, "setEnabled"):
                                q_item.setEnabled(False)
                    except Exception as exc:
                        log_suppressed(_logger, f"Could not disable locked tier item '{tid}' in QComboBox", exc)

            # Keep current tier if still allowed; otherwise fall back to safe eco default
            if not self._tier_budgets.get(self._active_tier_id, {}).get("allowed", False):
                self._active_tier_id = "eco"
            idx = self.cb_model_tier.findData(self._active_tier_id)
            self.cb_model_tier.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self.cb_model_tier.blockSignals(False)

        self._update_ram_budget_label()
        return rec

    def _update_ram_budget_label(self, override_msg: Optional[str] = None) -> None:
        if override_msg:
            self.lbl_ram_budget.setText(override_msg)
            return
        b = self._tier_budgets.get(self._active_tier_id) or check_ram_budget_for_tier(
            self._active_tier_id, total_ram_gb=self._system_ram_gb
        )
        lock_note = ""
        ws = self._tier_budgets.get("workstation_32gb")
        if ws and not ws.get("allowed"):
            lock_note = " • 32 GB tier locked"
        self.lbl_ram_budget.setText(
            f"🧠 RAM: {b['total_ram_gb']:.1f} GB • Tier `{b['tier_id']}` (~{b['model_ram_gb']:.1f} GB, "
            f"~{b['headroom_gb']:.1f} GB free){lock_note}"
        )

    def selected_tier_id(self) -> str:
        return self._active_tier_id

    def is_tier_locked(self, tier_id: str) -> bool:
        b = self._tier_budgets.get(tier_id) or check_ram_budget_for_tier(
            tier_id, total_ram_gb=self._system_ram_gb
        )
        return not bool(b.get("allowed", False))

    def select_model_tier(self, tier_id: str, *, total_ram_gb: Optional[float] = None) -> bool:
        """Selects a hardware-aware model tier; refuses and keeps safe tier if RAM guard blocks it."""
        if total_ram_gb is not None:
            self.refresh_ram_tiers(total_ram_gb=total_ram_gb)
        key = str(tier_id or "eco").strip().lower()
        if key not in OFFLINE_MODEL_TIERS:
            return False
        budget = check_ram_budget_for_tier(key, total_ram_gb=self._system_ram_gb)
        if not budget["allowed"]:
            # Revert combo back to previous safe tier and show clear RAM ceiling warning
            idx_prev = self.cb_model_tier.findData(self._active_tier_id)
            if idx_prev >= 0:
                self.cb_model_tier.blockSignals(True)
                self.cb_model_tier.setCurrentIndex(idx_prev)
                self.cb_model_tier.blockSignals(False)
            self._update_ram_budget_label(f"🔒 Blocked `{key}`: {budget['reason']}")
            return False

        self._active_tier_id = key
        idx = self.cb_model_tier.findData(key)
        if idx >= 0 and self.cb_model_tier.currentIndex() != idx:
            self.cb_model_tier.blockSignals(True)
            self.cb_model_tier.setCurrentIndex(idx)
            self.cb_model_tier.blockSignals(False)
        self._update_ram_budget_label()
        return True

    def _on_tier_combo_changed(self, *_args) -> None:
        tid = self.cb_model_tier.currentData() if hasattr(self, "cb_model_tier") else "eco"
        if isinstance(tid, str) and tid:
            self.select_model_tier(tid)

    def build_config(self) -> LocalAIConfig:
        if self._active_tier_id != "eco":
            budget = check_ram_budget_for_tier(self._active_tier_id, total_ram_gb=self._system_ram_gb)
            if budget["allowed"]:
                cfg = LocalAIConfig.from_tier(
                    self._active_tier_id,
                    total_ram_gb=self._system_ram_gb,
                    max_threads=int(self.spin_threads.value()),
                )
                cfg.cpu_eco_mode = bool(self.chk_eco_cpu.isChecked())
                return cfg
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

        is_managed_daemon = False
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
            except Exception as exc:
                log_suppressed(_logger, "Failed checking local Ollama model status", exc)
            self._status_kind = "ready"
            is_managed_daemon = bool(
                hasattr(self.ollama_runtime, "is_managed_running")
                and self.ollama_runtime.is_managed_running()
            )
            if is_managed_daemon:
                self.lbl_ai_status.setText(
                    f"🟢 Offline AI Ready ({active_model} • Air-Gapped • {threads} CPU cores)"
                )
            else:
                self.lbl_ai_status.setText(
                    f"🟢 External Local Ollama (unmanaged) ({active_model})"
                )
            state_name = "ready"
        else:
            has_bin = False
            has_model = False
            try:
                has_bin = bool(self.ollama_runtime.find_ollama_binary())
                has_model = bool(self.ollama_runtime.has_bundled_model(selected))
            except Exception as exc:
                log_suppressed(_logger, "Failed probing local Ollama bundle availability", exc)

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
            "managed_daemon": is_managed_daemon,
            "external_daemon": bool(daemon_running and not is_managed_daemon),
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

    def toggle_controls_section(self, expanded: Optional[bool] = None) -> bool:
        """Expand or collapse the scrollable AI controls drawer to maximize chat space."""
        self._controls_expanded = (not self._controls_expanded) if expanded is None else bool(expanded)
        if hasattr(self, "controls_scroll"):
            self.controls_scroll.setVisible(self._controls_expanded)
        if hasattr(self, "btn_toggle_controls"):
            self.btn_toggle_controls.setText(
                "▾ Controls, Skills & Runtime" if self._controls_expanded else "▸ Controls, Skills & Runtime"
            )
        return self._controls_expanded

    # ------------------------------------------------------------------
    # Modular Offline AI Skill Picker & Custom Skill CRUD
    # ------------------------------------------------------------------

    def _resolve_project_root(self, project_root: Optional[str] = None) -> Optional[str]:
        if project_root:
            return str(project_root)
        snap = self._collect_project_snapshot()
        proj = snap.get("project")
        return getattr(proj, "root_dir", None) if proj is not None else None

    def get_available_skills(self, project_root: Optional[str] = None) -> List[OfflineAISkill]:
        """Returns all 7 built-in skills plus custom per-project `<project>/ai_skills/*.md` skills."""
        root = self._resolve_project_root(project_root)
        skills = list_skills(root)
        self._skills_cache = list(skills)
        return skills

    def refresh_skills(
        self,
        project_root: Optional[str] = None,
        select_skill_id: Optional[str] = None,
    ) -> List[OfflineAISkill]:
        """Repopulates the Skill Picker dropdown from built-in and custom project skills."""
        prev_id = select_skill_id or (self.selected_skill_id() if hasattr(self, "cb_skill") and self.cb_skill.count() > 0 else "")
        skills = self.get_available_skills(project_root=project_root)
        if not hasattr(self, "cb_skill"):
            return skills
        self.cb_skill.blockSignals(True)
        try:
            self.cb_skill.clear()
            for sk in skills:
                label = sk.name if sk.builtin else f"★ {sk.name} (Custom)"
                self.cb_skill.addItem(label, sk.skill_id)
            target_idx = self.cb_skill.findData(prev_id) if prev_id else 0
            self.cb_skill.setCurrentIndex(target_idx if target_idx >= 0 else 0)
        finally:
            self.cb_skill.blockSignals(False)
        self._on_skill_selection_changed()
        return skills

    def selected_skill_id(self) -> str:
        val = self.cb_skill.currentData() if hasattr(self, "cb_skill") else None
        if isinstance(val, str) and val.strip():
            return val.strip()
        if self._skills_cache:
            return self._skills_cache[0].skill_id
        return "academic_rigor_style"

    def select_skill(self, skill_id: str) -> bool:
        if not hasattr(self, "cb_skill"):
            return False
        idx = self.cb_skill.findData(skill_id)
        if idx < 0:
            self.refresh_skills()
            idx = self.cb_skill.findData(skill_id)
        if idx >= 0:
            self.cb_skill.setCurrentIndex(idx)
            self._on_skill_selection_changed()
            return True
        return False

    def _on_skill_selection_changed(self, *_args) -> None:
        sid = self.selected_skill_id()
        sk = next((s for s in self._skills_cache if s.skill_id == sid), None)
        if sk is not None and hasattr(self, "cb_skill"):
            self.cb_skill.setToolTip(f"{sk.name}: {sk.description}")
        if hasattr(self, "btn_delete_custom_skill"):
            self.btn_delete_custom_skill.setEnabled(bool(sk is not None and not sk.builtin))

    def create_custom_skill(
        self,
        skill_id: str,
        name: str,
        description: str,
        system_prompt: str,
        *,
        scope: str = "entire_project",
        modules: Tuple[str, ...] = ("overview", "prose"),
        temperature: float = 0.25,
        max_predict: int = 420,
        project_root: Optional[str] = None,
    ) -> str:
        """Creates/saves a custom skill to `<project>/ai_skills/<id>.md` and refreshes the picker."""
        root = self._resolve_project_root(project_root)
        if not root:
            raise ValueError("No project loaded; cannot save custom skill without project_root.")
        skill = OfflineAISkill(
            skill_id=skill_id,
            name=name,
            description=description,
            system_prompt=system_prompt,
            scope=scope,
            modules=tuple(modules),
            temperature=float(temperature),
            max_predict=int(max_predict),
            builtin=False,
        )
        saved_path = save_custom_skill(root, skill)
        import os as _os
        persisted_id = _os.path.splitext(_os.path.basename(saved_path))[0]
        self.refresh_skills(project_root=root, select_skill_id=persisted_id)
        return saved_path

    def remove_custom_skill(
        self,
        skill_id: Optional[str] = None,
        project_root: Optional[str] = None,
    ) -> bool:
        """Deletes a custom per-project skill file and refreshes the Skill Picker."""
        root = self._resolve_project_root(project_root)
        target_id = skill_id or self.selected_skill_id()
        if not root or not target_id:
            return False
        deleted = delete_custom_skill(root, target_id)
        if deleted:
            self.refresh_skills(project_root=root)
        return deleted

    def open_custom_skill_dialog(self, *, exec_dialog: bool = True) -> Optional[CustomSkillDialog]:
        """Opens the Custom Skill CRUD dialog and refreshes the Skill Picker on save/delete."""
        root = self._resolve_project_root()
        if not root:
            QMessageBox.warning(
                self,
                "No Project Open",
                "Open or create a project first to add custom skills in <project>/ai_skills/.",
            )
            return None
        dlg = CustomSkillDialog(
            project_root=root,
            dark=self._is_dark_theme,
            mode=getattr(self, "_theme_mode", None),
            parent=self,
        )
        dlg.apply_theme(self._is_dark_theme, mode=getattr(self, "_theme_mode", None))
        if exec_dialog:
            dlg.exec()
        if dlg.saved_skill_id:
            self.refresh_skills(project_root=root, select_skill_id=dlg.saved_skill_id)
        elif dlg.deleted_skill_id:
            self.refresh_skills(project_root=root)
        return dlg

    def _on_add_custom_skill_clicked(self, *_args) -> None:
        self.open_custom_skill_dialog(exec_dialog=True)

    def _on_delete_custom_skill_clicked(self, *_args) -> None:
        sid = self.selected_skill_id()
        sk = next((s for s in self._skills_cache if s.skill_id == sid), None)
        if sk is None or sk.builtin:
            return
        confirm = QMessageBox.question(
            self,
            "Delete Custom Skill",
            f"Delete custom skill '{sk.name}' ({sid}.md) from this project?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm == QMessageBox.StandardButton.Yes:
            if self.remove_custom_skill(sid):
                self._set_chat_markdown(f"**🗑 Deleted Custom Skill:** `{sid}`")

    def _format_skill_result_markdown(self, res: Any) -> str:
        if res is None:
            return "No skill result returned."
        data = getattr(res, "data", None) if isinstance(getattr(res, "data", None), dict) else {}
        feedback = str(data.get("feedback", "")).strip() or getattr(res, "error_message", None) or "No skill output."
        source = getattr(res, "source", "heuristic_engine")
        skill_name = data.get("skill_name") or data.get("skill_id") or self.selected_skill_id()
        if source == "cancelled" or data.get("cancelled"):
            return f"**⏹ Offline Skill Cancelled: {skill_name}**\n\n{feedback}"
        if source == "ollama":
            model_used = data.get("model", self.selected_model())
            threads = data.get("threads", int(self.spin_threads.value()))
            if getattr(self.ollama_runtime, "is_external_daemon", False):
                header = f"**🟢 Offline Skill: {skill_name} (External Local Ollama (unmanaged) • {model_used})**\n\n"
            else:
                header = f"**🟢 Offline Skill: {skill_name} ({model_used} • Air-Gapped • {threads} CPU cores)**\n\n"
        else:
            header = f"**🔵 Offline Skill Pre-Check: {skill_name} (0% extra RAM • No internet)**\n\n"
        return header + feedback

    def _on_skill_finished(self, res: Any) -> None:
        self._stop_stream_timer()
        self.last_skill_result = res
        self._stream_buffer.clear()
        self._stream_dirty = False
        rendered_md = self._format_skill_result_markdown(res)
        clean_body = self._strip_status_chrome(rendered_md)
        self.last_assistant_response = clean_body
        if hasattr(self, "btn_insert_ai"):
            self.btn_insert_ai.setEnabled(bool(clean_body))
        if hasattr(self, "btn_apply_tracked_change"):
            self.btn_apply_tracked_change.setEnabled(bool(clean_body))
        if self._last_source_text:
            self.audit_response_numbers(clean_body, self._last_source_text)
        self._set_chat_markdown(rendered_md)
        if hasattr(self, "btn_run_skill"):
            self.btn_run_skill.setText("⚡ Run Skill")
            self.btn_run_skill.setEnabled(True)
        if hasattr(self, "btn_stop_ai"):
            self.btn_stop_ai.setEnabled(False)
        self.refresh_status()

    def _on_skill_error(self, err: str) -> None:
        self._stop_stream_timer()
        self._stream_buffer.clear()
        self._stream_dirty = False
        self._set_chat_plain(f"Offline Skill Error: {err}")
        if hasattr(self, "btn_run_skill"):
            self.btn_run_skill.setText("⚡ Run Skill")
            self.btn_run_skill.setEnabled(True)
        if hasattr(self, "btn_stop_ai"):
            self.btn_stop_ai.setEnabled(False)

    def _on_run_skill_clicked(self, *_args) -> None:
        self.run_selected_skill(async_exec=bool(PYQT_AVAILABLE))

    def run_selected_skill(
        self,
        skill_id: Optional[str] = None,
        user_question: Optional[str] = None,
        *,
        project: Any = None,
        active_doc_id: Optional[str] = None,
        ref_manager: Any = None,
        data_studio_state: Any = None,
        plottr_data: Any = None,
        asset_shelf_assets: Any = None,
        async_exec: bool = False,
    ) -> Optional[Any]:
        """
        Runs the selected (or explicit `skill_id`) Offline AI Skill against the active project
        via `OfflineAIEngine.run_skill(...)`. Executes synchronously by default for deterministic
        headless/unit-test use, or on an `OfflineSkillWorker` QThread when `async_exec=True`.
        """
        target_skill = str(skill_id or self.selected_skill_id()).strip()
        snap = self._collect_project_snapshot()
        eff_project = project if project is not None else snap.get("project")
        eff_active_doc = active_doc_id if active_doc_id is not None else snap.get("active_doc_id")
        eff_ref_mgr = ref_manager if ref_manager is not None else snap.get("ref_manager")
        eff_ds_state = data_studio_state if data_studio_state is not None else snap.get("data_studio_state")
        eff_plottr = plottr_data if plottr_data is not None else snap.get("plottr_data")
        eff_assets = asset_shelf_assets if asset_shelf_assets is not None else snap.get("asset_shelf_assets")

        if eff_project is None:
            msg = "No active project loaded. Open a project to run Offline AI Skills."
            self._set_chat_markdown(msg)
            return None

        question = (
            str(user_question).strip()
            if user_question is not None
            else (self.txt_prompt.text().strip() if hasattr(self, "txt_prompt") else "")
        )
        config = self.build_config()
        self.ollama_runtime.active_model = config.model

        if async_exec and PYQT_AVAILABLE:
            if self.worker and self.worker.isRunning():
                self._retire_worker(self.worker)
            if hasattr(self, "btn_run_skill"):
                self.btn_run_skill.setText("⏳ Running Skill...")
                self.btn_run_skill.setEnabled(False)
            if hasattr(self, "btn_stop_ai"):
                self.btn_stop_ai.setEnabled(True)
            self._stream_buffer = []
            self._stream_header = f"**🟢 Streaming Offline Skill: {target_skill} (`{config.model}`)**\n\n"
            worker = OfflineSkillWorker(
                config=config,
                skill_id=target_skill,
                project_snapshot={
                    "project": eff_project,
                    "active_doc_id": eff_active_doc,
                    "ref_manager": eff_ref_mgr,
                    "data_studio_state": eff_ds_state,
                    "plottr_data": eff_plottr,
                    "asset_shelf_assets": eff_assets,
                },
                user_question=question,
                runtime=self.ollama_runtime,
                auto_start_bundled=True,
            )
            worker.status_update.connect(lambda msg: self._set_chat_markdown(f"*{msg}*"))
            worker.token_received.connect(self._on_stream_token)
            worker.finished.connect(lambda res, _w=worker: self._handle_skill_finished(_w, res))
            worker.error.connect(lambda err, _w=worker: self._handle_skill_error(_w, err))
            worker.worker_stopped.connect(self._on_ai_worker_stopped)
            self.worker = worker
            worker.start()
            return worker

        engine = OfflineAIEngine(config)
        res = engine.run_skill(
            target_skill,
            eff_project,
            active_doc_id=eff_active_doc,
            user_question=question,
            ref_manager=eff_ref_mgr,
            data_studio_state=eff_ds_state,
            plottr_data=eff_plottr,
            asset_shelf_assets=eff_assets,
        )
        self._on_skill_finished(res)
        return res

    # ------------------------------------------------------------------
    # Full Project-Wide Context Wiring
    # ------------------------------------------------------------------

    def _sync_project_switch_history(self, project: Any) -> None:
        """Clears multi-turn conversation history automatically when switching projects."""
        root = getattr(project, "root_dir", None) if project is not None else None
        if root:
            new_key: Optional[str] = os.path.realpath(str(root))
        elif project is not None:
            new_key = f"mem:{id(project)}"
        else:
            new_key = None

        if self._active_project_key is not None and new_key != self._active_project_key:
            self.conversation_history.clear()
            self.last_assistant_response = ""
            self._pending_user_prompt = ""
            if hasattr(self, "btn_insert_ai"):
                self.btn_insert_ai.setEnabled(False)
        self._active_project_key = new_key

    def set_diagnostics_provider(self, provider_fn: Optional[Callable[[], Dict[str, Any]]]) -> None:
        """Registers a callback supplying live cross-editor diagnostics (LaTeX log, DOCX/PDF/SQL/Calc/Mermaid)."""
        self._diagnostics_provider = provider_fn

    def _collect_source_text_from_snapshot(self, snap: Dict[str, Any]) -> str:
        """Extracts current manuscript prose & table summary from snapshot for Number-Hallucination auditing."""
        parts: List[str] = []
        proj = snap.get("project")
        active_id = snap.get("active_doc_id")
        if proj is not None and hasattr(proj, "get_text"):
            if active_id:
                try:
                    t = proj.get_text(active_id) or ""
                    if t:
                        parts.append(t)
                except Exception as exc:
                    log_suppressed(_logger, "Could not read active doc text for number guard", exc)
            else:
                for iid, item in (getattr(proj, "items", {}) or {}).items():
                    if getattr(item, "type", "") == "text":
                        try:
                            t = proj.get_text(iid) or ""
                            if t:
                                parts.append(t)
                        except Exception as exc:
                            log_suppressed(_logger, f"Could not read chapter {iid} for number guard", exc)
        ds = snap.get("data_studio_state")
        if isinstance(ds, dict):
            if ds.get("last_math_report"):
                parts.append(str(ds["last_math_report"]))
            raw_ds = ds.get("dataset")
            if isinstance(raw_ds, dict):
                for row in (raw_ds.get("rows") or [])[:200]:
                    parts.append(" ".join(str(x) for x in row))
        return "\n".join(parts)

    def audit_response_numbers(self, ai_text: str, source_text: str) -> Dict[str, Any]:
        """Runs Number-Hallucination Guard and updates the warning banner cleanly."""
        audit = audit_ai_response_numbers(ai_text, source_text)
        self.last_number_audit = audit
        if hasattr(self, "lbl_hallucination_warning"):
            if audit["has_hallucinated_numbers"]:
                self.lbl_hallucination_warning.setText(f"⚠️ {audit['warning_message']}")
                self.lbl_hallucination_warning.setVisible(True)
            else:
                self.lbl_hallucination_warning.setText("")
                self.lbl_hallucination_warning.setVisible(False)
        return audit

    def run_whole_manuscript_mapreduce(
        self,
        objective: Optional[str] = None,
        *,
        documents: Any = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Dict[str, Any]:
        """Runs Hierarchical Map-Reduce Whole-Manuscript Analysis across 100% of chapters."""
        snap = self._collect_project_snapshot()
        target_docs = documents if documents is not None else snap.get("project")
        clean_obj = str(objective or "").strip() or self.resolve_prompt()
        if target_docs is None:
            msg = "No project or chapters loaded for Whole-Manuscript Map-Reduce Analysis."
            self._set_chat_markdown(msg)
            return {"success": False, "cancelled": False, "report": msg, "total_chapters": 0, "chapters_processed": 0}

        config = self.build_config()
        engine = OfflineAIEngine(config)
        res = analyze_full_manuscript_mapreduce(
            target_docs,
            clean_obj,
            cancel_event=cancel_event,
            engine=engine,
        )
        self.last_mapreduce_result = res
        report_md = str(res.get("report", "") or "")
        self.last_assistant_response = report_md
        self._set_chat_markdown(report_md)
        if hasattr(self, "btn_insert_ai"):
            self.btn_insert_ai.setEnabled(bool(report_md))
        if hasattr(self, "btn_apply_tracked_change"):
            self.btn_apply_tracked_change.setEnabled(bool(report_md))

        src_text = self._collect_source_text_from_snapshot(snap)
        if not src_text and isinstance(documents, (list, tuple)):
            src_text = "\n".join(
                str(d.get("text", "")) if isinstance(d, dict) else (str(d[1]) if isinstance(d, (list, tuple)) and len(d) >= 2 else str(d))
                for d in documents
            )
        self._last_source_text = src_text
        if src_text and report_md:
            self.audit_response_numbers(report_md, src_text)
        return res

    def _on_mapreduce_clicked(self) -> None:
        self.run_whole_manuscript_mapreduce()

    def run_troubleshoot_diagnostics(
        self,
        *,
        latex_log: str = "",
        docx_audit: Optional[Dict[str, Any]] = None,
        pdf_parity: Optional[Dict[str, Any]] = None,
        mermaid_errors: Optional[List[str]] = None,
        sql_errors: Optional[List[str]] = None,
        calc_errors: Optional[List[str]] = None,
        notebook_errors: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Collects active cross-editor diagnostics and runs the Cross-Editor Troubleshooter skill."""
        snap = self._collect_project_snapshot()
        provided: Dict[str, Any] = {}
        if callable(self._diagnostics_provider):
            try:
                raw_diag = self._diagnostics_provider()
                if isinstance(raw_diag, dict):
                    provided = raw_diag
            except Exception as exc:
                log_suppressed(_logger, "Diagnostics provider callback failed", exc)

        diag = collect_troubleshooting_context(
            latex_log=latex_log or str(provided.get("latex_log", "") or ""),
            docx_audit=docx_audit if docx_audit is not None else provided.get("docx_audit"),
            pdf_parity=pdf_parity if pdf_parity is not None else provided.get("pdf_parity"),
            mermaid_errors=mermaid_errors if mermaid_errors is not None else provided.get("mermaid_errors"),
            sql_errors=sql_errors if sql_errors is not None else provided.get("sql_errors"),
            calc_errors=calc_errors if calc_errors is not None else provided.get("calc_errors"),
            notebook_errors=notebook_errors if notebook_errors is not None else provided.get("notebook_errors"),
            health_report=provided.get("health_report"),
            project=snap.get("project"),
            ref_manager=snap.get("ref_manager"),
        )
        proj = snap.get("project")
        if proj is not None:
            engine = OfflineAIEngine(self.build_config())
            res = engine.run_skill(
                "cross_editor_format_troubleshooter",
                proj,
                active_doc_id=snap.get("active_doc_id"),
                user_question=diag["prompt"],
                ref_manager=snap.get("ref_manager"),
                data_studio_state=snap.get("data_studio_state"),
                plottr_data=snap.get("plottr_data"),
                asset_shelf_assets=snap.get("asset_shelf_assets"),
                diagnostics=diag,
            )
            self._on_skill_finished(res)
            return {"diagnostics": diag, "skill_result": res}

        self.last_assistant_response = diag["prompt"]
        self._set_chat_markdown(diag["prompt"])
        if hasattr(self, "btn_insert_ai"):
            self.btn_insert_ai.setEnabled(bool(diag["prompt"]))
        if hasattr(self, "btn_apply_tracked_change"):
            self.btn_apply_tracked_change.setEnabled(bool(diag["prompt"]))
        return {"diagnostics": diag, "skill_result": None}

    def _on_troubleshoot_clicked(self) -> None:
        self.run_troubleshoot_diagnostics()

    def apply_as_tracked_change(
        self,
        original_text: Optional[str] = None,
        suggested_text: Optional[str] = None,
    ) -> str:
        """Builds a CriticMarkup `{--old--}{++new++}` patch and emits `apply_tracked_change_requested`."""
        orig = self._last_source_text if original_text is None else str(original_text)
        sugg = self.last_assistant_response if suggested_text is None else str(suggested_text)
        patch = build_tracked_change_patch(orig, sugg)
        if patch:
            self.apply_tracked_change_requested.emit(patch)
        return patch

    def _on_apply_tracked_change_clicked(self) -> None:
        self.apply_as_tracked_change()

    def set_project_provider(self, provider_fn: Optional[Callable[[], Dict[str, Any]]]) -> None:
        """Registers a callback returning live project modules for whole-project Offline AI access."""
        self._project_provider = provider_fn
        self.refresh_project_index()
        self.refresh_skills()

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
        self._sync_project_switch_history(project)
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
        theme_mode = getattr(self, "_theme_mode", "dark" if self._is_dark_theme else "light")
        t = get_theme_tokens(self._is_dark_theme, mode=theme_mode)
        if self._is_dark_theme:
            palette = {
                "ready": ("#122b23", "#8de4c1", t["success"]),
                "standby": ("#2e2313", "#f0c97a", t["warning"]),
                "heuristic": (t["accent_subtle"], t["selection_text"], t["accent"]),
            }
        elif theme_mode == "sepia":
            palette = {
                "ready": ("#e4efe5", "#20593c", t["success"]),
                "standby": ("#f2e5cb", "#7d4d0e", t["warning"]),
                "heuristic": (t["accent_subtle"], t["selection_text"], t["accent"]),
            }
        else:
            palette = {
                "ready": ("#e8f5ee", "#186444", t["success"]),
                "standby": ("#fbf1df", "#8a560f", t["warning"]),
                "heuristic": (t["accent_subtle"], t["selection_text"], t["accent"]),
            }
        bg, fg, border = palette.get(self._status_kind, palette["heuristic"])
        self.lbl_ai_status.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {border}; "
            "border-radius: 6px; padding: 5px 9px; font-size: 11px; font-weight: 600;"
        )

    def apply_theme(self, dark: Any = True, mode: Optional[str] = None) -> None:
        """Applies cohesive Dark, Light, or Sepia styling to every control in the Offline AI dock."""
        if isinstance(dark, str):
            raw_m = dark.strip().lower()
            resolved_mode = "sepia" if "sepia" in raw_m else ("dark" if "dark" in raw_m else "light")
            self._theme_mode = normalize_theme_mode(mode=resolved_mode)
        else:
            self._theme_mode = normalize_theme_mode(mode=mode, dark=bool(dark))
        self._is_dark_theme = (self._theme_mode == "dark")
        self._style_status_label()
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)

        index_style = (
            f"background-color: {t['surface_alt']}; color: {t['text_muted']}; border: 1px solid {t['border']}; "
            f"border-radius: 5px; padding: 5px 8px; font-size: 11px;"
        )
        label_style = f"color: {t['text_muted']}; font-size: 11px; font-weight: 600;"
        hint_style = f"color: {t['text_muted']}; font-size: 11px;"
        warn_style = f"color: {t['warning']}; font-size: 11px;"
        halluc_bg = "#3b1d1d" if self._is_dark_theme else ("#f6e3d3" if self._theme_mode == "sepia" else "#fef2f2")
        halluc_fg = "#fecaca" if self._is_dark_theme else "#991b1b"
        halluc_style = (
            f"background-color: {halluc_bg}; color: {halluc_fg}; border: 1px solid {t['warning']}; "
            "border-radius: 5px; padding: 5px 8px; font-size: 11px; font-weight: 600;"
        )
        input_style = (
            f"background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; padding: 4px 7px;"
        )
        check_style = f"color: {t['text']}; font-size: 11px;"
        browser_style = (
            f"QTextBrowser {{ background-color: {t['editor_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 6px; padding: 8px 10px; }}"
        )
        subtle_btn_style = (
            f"QPushButton {{ background-color: {t['surface_alt']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; padding: 4px 8px; font-size: 11px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {t['hover_bg']}; border-color: {t['accent']}; }}"
        )

        self.setStyleSheet(
            f"QDockWidget, QWidget {{ background-color: {t['bg']}; color: {t['text']}; }}"
        )
        self.lbl_project_index.setStyleSheet(index_style)
        if hasattr(self, "lbl_ram_budget"):
            self.lbl_ram_budget.setStyleSheet(index_style)
        if hasattr(self, "lbl_hallucination_warning"):
            self.lbl_hallucination_warning.setStyleSheet(halluc_style)
        for lbl in (self.lbl_scope, self.lbl_tier, self.lbl_model, self.lbl_threads, self.lbl_skill, self.lbl_preset):
            lbl.setStyleSheet(label_style)
        self.lbl_hint.setStyleSheet(hint_style)
        self.lbl_cloud_warn.setStyleSheet(warn_style)
        for ctrl in (
            self.cb_scope,
            self.cb_model_tier,
            self.cb_model,
            self.cb_skill,
            self.cb_prompt_preset,
            self.spin_threads,
            self.txt_prompt,
        ):
            ctrl.setStyleSheet(input_style)
        for btn in (self.btn_mapreduce, self.btn_troubleshoot, self.btn_apply_tracked_change):
            btn.setStyleSheet(subtle_btn_style)
        self.chk_eco_cpu.setStyleSheet(check_style)
        self.chk_allow_cloud.setStyleSheet(check_style)
        self.chat_display.setStyleSheet(browser_style)
        if hasattr(self, "controls_scroll"):
            self.controls_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        if hasattr(self, "btn_toggle_controls"):
            self.btn_toggle_controls.setStyleSheet(
                f"QPushButton {{ text-align: left; color: {t['text_muted']}; font-size: 11px; "
                f"font-weight: 600; padding: 3px 6px; border-radius: 4px; background: {t['surface_alt']}; }}"
                f"QPushButton:hover {{ color: {t['text']}; background: {t['hover_bg']}; }}"
            )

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
        self._set_chat_markdown(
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
        except Exception as exc:
            log_suppressed(_logger, f"Failed unloading local Ollama model '{model_name}'", exc)
        try:
            stopped = bool(self.ollama_runtime.stop_managed_daemon())
        except Exception as exc:
            log_suppressed(_logger, "Failed stopping managed Ollama daemon during cool-down", exc)
        self.btn_analyze.setText(self._DEFAULT_REVIEW_BTN_TEXT)
        self.btn_analyze.setEnabled(True)
        self.refresh_status()
        self._set_chat_markdown(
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
        except Exception as exc:
            log_suppressed(_logger, "Failed locating local Ollama models directory", exc)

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
        self._set_chat_markdown(f"Downloading `{model_name}` once into user-space offline storage...")
        worker = OllamaActionWorker(self.ollama_runtime, action="pull", model_name=model_name)
        worker.progress.connect(lambda line: self._set_chat_plain(f"One-Time Setup ({model_name}):\n{line}"))
        worker.finished.connect(self._on_action_finished)
        self._action_worker = worker
        worker.start()

    def _on_action_finished(self, ok: bool, message: str):
        self.btn_start_ai.setText("🚀 Start AI")
        self.btn_start_ai.setEnabled(True)
        self.btn_setup_model.setText("📥 One-Time Model Setup")
        self.btn_setup_model.setEnabled(True)
        self.refresh_status()
        prefix = "**✅ Offline AI Ready:** " if ok else "**ℹ️ Offline AI Notice:** "
        self._set_chat_markdown(prefix + str(message))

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
        except Exception as exc:
            log_suppressed(_logger, "OS keyring read unavailable for Gemini API key", exc)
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

    def _on_ai_worker_stopped(self) -> None:
        """GUI-thread bound slot pruning stopped AI worker QThreads without self-wait."""
        self._prune_retired_workers()

    def _cleanup_retired_worker(self, worker: Any) -> None:
        if worker is None:
            return
        if QT_AVAILABLE and hasattr(QThread, "currentThread") and QThread.currentThread() is worker:
            return
        try:
            if hasattr(worker, "isRunning") and worker.isRunning() and hasattr(worker, "wait"):
                worker.wait(500)
            if hasattr(worker, "isRunning") and worker.isRunning():
                if worker not in self._retired_workers:
                    self._retired_workers.append(worker)
                return
        except Exception as exc:
            log_suppressed(_logger, "Failed waiting for retired AI worker exit during cleanup", exc)
            return
        if worker in self._retired_workers:
            self._retired_workers.remove(worker)

    def _prune_retired_workers(self) -> None:
        for w in list(self._retired_workers):
            try:
                if hasattr(w, "isRunning") and not w.isRunning():
                    self._retired_workers.remove(w)
            except Exception as exc:
                log_suppressed(_logger, "Failed polling retired AI worker state", exc)

    def _retire_worker(self, prev: Any) -> None:
        """Cooperatively cancel and safely retain a running QThread until it completes."""
        if prev is None:
            return
        try:
            prev.cancel()
        except Exception as exc:
            log_suppressed(_logger, "Failed cancelling previous AI worker", exc)
        if prev not in self._retired_workers:
            self._retired_workers.append(prev)
        sig = getattr(prev, "worker_stopped", None)
        if sig is not None and hasattr(sig, "connect"):
            try:
                sig.connect(self._on_ai_worker_stopped)
            except Exception as exc:
                log_suppressed(_logger, "Failed binding cleanup to worker.worker_stopped", exc)
        self._prune_retired_workers()

    def _handle_worker_finished(self, worker: Any, result: str) -> None:
        self._cleanup_retired_worker(worker)
        if worker is not self.worker:
            return
        self._on_finished(result)

    def _handle_worker_error(self, worker: Any, err: str) -> None:
        self._cleanup_retired_worker(worker)
        if worker is not self.worker:
            return
        self._on_error(err)

    def _handle_skill_finished(self, worker: Any, res: Any) -> None:
        self._cleanup_retired_worker(worker)
        if worker is not self.worker:
            return
        self._on_skill_finished(res)

    def _handle_skill_error(self, worker: Any, err: str) -> None:
        self._cleanup_retired_worker(worker)
        if worker is not self.worker:
            return
        self._on_skill_error(err)

    def _cancel_active_workers(self) -> None:
        for attr in ("worker", "_action_worker"):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    if hasattr(w, "isRunning") and w.isRunning():
                        self._retire_worker(w)
                    else:
                        w.cancel()
                except Exception as exc:
                    log_suppressed(_logger, f"Failed cancelling {attr}", exc)
        for w in list(self._retired_workers):
            try:
                w.cancel()
            except Exception as exc:
                log_suppressed(_logger, "Failed cancelling retired AI worker", exc)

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
        self._last_source_text = text if (text or "").strip() else self._collect_source_text_from_snapshot(project_snapshot)

        if not (text or "").strip() and not (has_project and scope == "entire_project"):
            self._set_chat_markdown(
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
                self._retire_worker(self.worker)

            self.btn_analyze.setText("⏳ Cloud analyzing...")
            self.btn_analyze.setEnabled(False)
            if hasattr(self, "btn_stop_ai"):
                self.btn_stop_ai.setEnabled(True)
            worker = AntigravityReviewWorker(effective_prompt, text, api_key)
            worker.finished.connect(lambda res, _w=worker: self._handle_worker_finished(_w, res))
            worker.error.connect(lambda err, _w=worker: self._handle_worker_error(_w, err))
            worker.worker_stopped.connect(self._on_ai_worker_stopped)
            self.worker = worker
            worker.start()
            return

        # Default 100% Air-Gapped Offline Branch (Eco-Mode Local Ollama + Pure-Python Heuristic)
        if self.worker and self.worker.isRunning():
            self._retire_worker(self.worker)

        config = self.build_config()
        self.ollama_runtime.active_model = config.model
        self.btn_analyze.setText("⏳ Analyzing Offline...")
        self.btn_analyze.setEnabled(False)
        if hasattr(self, "btn_stop_ai"):
            self.btn_stop_ai.setEnabled(True)
        self._stream_buffer = []
        self._stream_header = f"**🟢 Streaming Offline AI (`{config.model}` • Air-Gapped)**\n\n"
        self._pending_user_prompt = effective_prompt

        worker = LocalOfflineReviewWorker(
            config=config,
            text=text,
            prompt=effective_prompt,
            runtime=self.ollama_runtime,
            auto_start_bundled=True,
            project_snapshot=project_snapshot,
            scope=scope,
            chat_history=list(self.conversation_history),
        )
        worker.status_update.connect(lambda msg: self._set_chat_markdown(f"*{msg}*"))
        worker.token_received.connect(self._on_stream_token)
        worker.finished.connect(lambda res, _w=worker: self._handle_worker_finished(_w, res))
        worker.error.connect(lambda err, _w=worker: self._handle_worker_error(_w, err))
        worker.worker_stopped.connect(self._on_ai_worker_stopped)
        self.worker = worker
        worker.start()

    def _set_chat_markdown(self, markdown_text: str) -> None:
        """Render Markdown in chat_display after escaping raw user/model HTML tags."""
        self.chat_display.setMarkdown(sanitize_assistant_markdown(markdown_text))

    def _set_chat_plain(self, text: str) -> None:
        """Render untrusted status/error text strictly as escaped plain text (never rich HTML)."""
        safe = str(text or "")
        if hasattr(self.chat_display, "setPlainText"):
            self.chat_display.setPlainText(safe)
        else:
            self.chat_display.setText(escape_assistant_html(safe))

    def _stop_stream_timer(self) -> None:
        tmr = getattr(self, "_stream_flush_timer", None)
        if tmr is not None and hasattr(tmr, "isActive") and tmr.isActive():
            tmr.stop()

    def _flush_stream_buffer(self) -> None:
        """Flushes accumulated streamed tokens to chat_display in one Markdown pass."""
        self._stop_stream_timer()
        if not getattr(self, "_stream_dirty", False):
            return
        self._stream_dirty = False
        self._last_stream_flush_ts = time.monotonic()
        if self._stream_buffer:
            self._set_chat_markdown(self._stream_header + "".join(self._stream_buffer))

    def _on_stream_token(self, delta: str) -> None:
        """
        Batches streamed offline AI tokens onto a ~50 ms QTimer/time-gated throttle so
        1,000 streamed tokens do not reparse full Markdown 1,000 times (O(N^2) UI freeze),
        while keeping first-token latency instant and synchronous tests compatible.
        """
        if not delta:
            return
        self._stream_buffer.append(str(delta))
        self._stream_dirty = True
        now = time.monotonic()
        interval_sec = float(getattr(self, "_stream_flush_interval_ms", 50)) / 1000.0
        if len(self._stream_buffer) <= 3 or (now - self._last_stream_flush_ts) >= interval_sec:
            self._flush_stream_buffer()
        else:
            tmr = getattr(self, "_stream_flush_timer", None)
            if tmr is not None and hasattr(tmr, "isActive") and not tmr.isActive():
                tmr.start(int(getattr(self, "_stream_flush_interval_ms", 50)))

    def _on_stop_ai_clicked(self, *_args) -> None:
        """Cooperatively halt active offline generation while preserving streamed output."""
        self._stop_stream_timer()
        self._cancel_active_workers()
        partial = "".join(self._stream_buffer).strip()
        if partial:
            self._set_chat_markdown(self._stream_header + partial + "\n\n*(Generation stopped by author.)*")
        else:
            self._set_chat_markdown("*(Offline AI generation stopped by author.)*")
        self._stream_buffer.clear()
        self._stream_dirty = False
        self.btn_analyze.setText(self._DEFAULT_REVIEW_BTN_TEXT)
        self.btn_analyze.setEnabled(True)
        if hasattr(self, "btn_run_skill"):
            self.btn_run_skill.setText("⚡ Run Skill")
            self.btn_run_skill.setEnabled(True)
        if hasattr(self, "btn_stop_ai"):
            self.btn_stop_ai.setEnabled(False)

    def request_review(self, text: str, prompt: Optional[str] = None) -> None:
        """Backward-compatible entry point delegating to Offline-by-default run_review()."""
        self.run_review(text, prompt=prompt)

    @staticmethod
    def _strip_status_chrome(markdown_text: str) -> str:
        """Strip top status banner and bottom BM25 source footer for clean insertion into prose."""
        body = str(markdown_text or "").strip()
        if body.startswith("**🟢") or body.startswith("**🔵"):
            parts = body.split("\n\n", 1)
            body = parts[1].strip() if len(parts) == 2 else body
        marker = "\n\n---\n**Grounded Sources (BM25 RAG):**"
        if marker in body:
            body = body.split(marker, 1)[0].strip()
        return body

    def _on_insert_ai_clicked(self, *_args) -> None:
        clean = (self.last_assistant_response or "").strip()
        if clean:
            self.insert_response_requested.emit(clean)

    def clear_conversation_history(self, *_args) -> None:
        """Reset multi-turn conversation history and clear the assistant display."""
        self._stop_stream_timer()
        self.conversation_history.clear()
        self.last_assistant_response = ""
        self._pending_user_prompt = ""
        self._stream_buffer.clear()
        self._stream_dirty = False
        self._set_chat_markdown("")
        if hasattr(self, "btn_insert_ai"):
            self.btn_insert_ai.setEnabled(False)
        if hasattr(self, "btn_apply_tracked_change"):
            self.btn_apply_tracked_change.setEnabled(False)
        if hasattr(self, "lbl_hallucination_warning"):
            self.lbl_hallucination_warning.setText("")
            self.lbl_hallucination_warning.setVisible(False)

    def _on_finished(self, result: str):
        self._stop_stream_timer()
        self._stream_buffer.clear()
        self._stream_dirty = False
        clean_body = self._strip_status_chrome(result)
        self.last_assistant_response = clean_body
        if self._pending_user_prompt:
            self.conversation_history.append({"role": "user", "content": self._pending_user_prompt})
        if clean_body:
            self.conversation_history.append({"role": "assistant", "content": clean_body})
        if len(self.conversation_history) > 12:
            self.conversation_history = self.conversation_history[-12:]
        self._pending_user_prompt = ""
        if hasattr(self, "btn_insert_ai"):
            self.btn_insert_ai.setEnabled(bool(clean_body))
        if hasattr(self, "btn_apply_tracked_change"):
            self.btn_apply_tracked_change.setEnabled(bool(clean_body))
        if self._last_source_text and clean_body:
            self.audit_response_numbers(clean_body, self._last_source_text)
        self._set_chat_markdown(result)
        self.btn_analyze.setText(self._DEFAULT_REVIEW_BTN_TEXT)
        self.btn_analyze.setEnabled(True)
        if hasattr(self, "btn_stop_ai"):
            self.btn_stop_ai.setEnabled(False)
        self.refresh_status()

    def _on_error(self, err: str):
        self._stop_stream_timer()
        self._stream_buffer.clear()
        self._stream_dirty = False
        self._set_chat_plain(f"AI Assistant Error: {err}")
        self.btn_analyze.setText(self._DEFAULT_REVIEW_BTN_TEXT)
        self.btn_analyze.setEnabled(True)
        if hasattr(self, "btn_stop_ai"):
            self.btn_stop_ai.setEnabled(False)

    def shutdown(self, timeout_ms: int = 2000) -> None:
        """Cooperatively cancels and waits for all active/retired QThreads, then stops managed Ollama."""
        self._stop_stream_timer()
        self._cancel_active_workers()
        candidates = [self.worker, self._action_worker, *list(self._retired_workers)]
        still_running: List[Any] = []
        for w in candidates:
            if w is None:
                continue
            try:
                if hasattr(w, "isRunning") and w.isRunning() and hasattr(w, "wait"):
                    w.wait(int(timeout_ms))
                if hasattr(w, "isRunning") and w.isRunning():
                    still_running.append(w)
            except Exception as exc:
                log_suppressed(_logger, "Failed waiting on AI worker QThread during shutdown", exc)
        self._retired_workers = still_running
        self.worker = None
        self._action_worker = None
        try:
            self.ollama_runtime.stop_managed_daemon()
        except Exception as exc:
            log_suppressed(_logger, "Failed stopping managed local Ollama daemon during shutdown", exc)

    def shutdown_runtime(self) -> None:
        """Backward-compatible alias delegating to `shutdown()`."""
        self.shutdown(timeout_ms=2000)

    def closeEvent(self, event: Any) -> None:
        """Stop active/retired AI worker QThreads and managed daemon cleanly when the dock closes."""
        try:
            self.shutdown(timeout_ms=1500)
        except Exception as exc:
            log_suppressed(_logger, "AntigravityDock.shutdown failed in closeEvent", exc)
        super_close = getattr(super(), "closeEvent", None)
        if callable(super_close) and event is not None:
            super_close(event)


# Public alias for Wave H consumers expecting AssistantPane
AssistantPane = AntigravityDock
