"""
Right Dock Panels: Local Context Entity Tracker & Antigravity Assistant.
"""

import threading
from typing import Optional
try:
    from PyQt6.QtWidgets import (QDockWidget, QWidget, QVBoxLayout, QHBoxLayout,
                                 QLabel, QListWidget, QPushButton, QTextBrowser,
                                 QInputDialog, QMessageBox, QLineEdit)
    from PyQt6.QtCore import Qt, QThread, pyqtSignal
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False

    class _DummySignal:
        def __init__(self): self._cbs = []
        def connect(self, cb): self._cbs.append(cb)
        def emit(self, *a, **k):
            for cb in list(self._cbs): cb(*a, **k)

    def pyqtSignal(*args, **kwargs):
        return _DummySignal()

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._text = str(args[0]) if args and isinstance(args[0], str) else ""
            self._stylesheet = ""
            self._items = []
            self._current_row = -1
            self._enabled = True
            self.clicked = _DummySignal()
            self.itemClicked = _DummySignal()
            self.itemDoubleClicked = _DummySignal()
        def setAllowedAreas(self, *a): pass
        def setWidget(self, *a): pass
        def setContentsMargins(self, *a): pass
        def setSpacing(self, *a): pass
        def addWidget(self, *a): pass
        def addLayout(self, *a): pass
        def addStretch(self, *a): pass
        def setStyleSheet(self, css="", *a): self._stylesheet = str(css)
        def styleSheet(self): return self._stylesheet
        def setPlaceholderText(self, *a): pass
        def setWordWrap(self, *a): pass
        def setToolTip(self, *a): pass
        def setText(self, txt): self._text = str(txt)
        def setMarkdown(self, txt): self._text = str(txt)
        def text(self): return self._text
        def setEnabled(self, val): self._enabled = bool(val)
        def isEnabled(self): return self._enabled
        def clear(self):
            self._items.clear()
            self._current_row = -1
        def addItems(self, items):
            for it in items:
                self._items.append(QListWidgetItem(str(it)))
        def addItem(self, item):
            self._items.append(item if isinstance(item, QListWidgetItem) else QListWidgetItem(str(item)))
        def count(self): return len(self._items)
        def item(self, row):
            return self._items[row] if 0 <= row < len(self._items) else None
        def setCurrentRow(self, row):
            if 0 <= row < len(self._items):
                self._current_row = row
        def currentItem(self):
            return self._items[self._current_row] if 0 <= self._current_row < len(self._items) else None

    class QListWidgetItem:
        def __init__(self, text=""):
            self._text = str(text)
        def text(self): return self._text

    class QDockWidget(_DummyWidget): pass
    class QWidget(_DummyWidget): pass
    class QVBoxLayout(_DummyWidget): pass
    class QHBoxLayout(_DummyWidget): pass
    class QLabel(_DummyWidget): pass
    class QListWidget(_DummyWidget): pass
    class QPushButton(_DummyWidget): pass
    class QTextBrowser(_DummyWidget): pass
    class QLineEdit(_DummyWidget):
        class EchoMode:
            Password = 2
            Normal = 0
    class QInputDialog:
        @staticmethod
        def getText(*a, **k): return ("", False)
    class QMessageBox:
        class StandardButton:
            Yes = 1
            No = 2
        @staticmethod
        def information(*a, **k): pass
        @staticmethod
        def warning(*a, **k): pass
        @staticmethod
        def question(*a, **k): return 2
    class QThread:
        def __init__(self, *a, **k):
            self._interrupted = False
            self._running = False
        def requestInterruption(self): self._interrupted = True
        def isInterruptionRequested(self): return self._interrupted
        def isRunning(self): return self._running
        def start(self): pass
    class Qt:
        class DockWidgetArea:
            RightDockWidgetArea = 2
            LeftDockWidgetArea = 1

from ..analysis.nlp_context import LocalEntityTracker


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
        self._retired_workers = []
        self._generation = 0
        self._is_dark_theme: bool = True
        self._last_selected_entity: Optional[tuple] = None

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

    def _on_open_selected_entity(self) -> None:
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


class AntigravityReviewWorker(QThread):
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
            # Pass API key directly to the SDK client — never leak into process os.environ
            from google import genai
            client = genai.Client(api_key=self.api_key)
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=f"{self.prompt}\n\nDraft:\n{self.text}"
            )
            if not (self.isInterruptionRequested() or self._cancel_event.is_set()):
                self.finished.emit(response.text)
        except Exception as e:
            if not (self.isInterruptionRequested() or self._cancel_event.is_set()):
                self.error.emit(str(e))


class AntigravityDock(QDockWidget):
    """Optional Cloud Assistant for structural manuscript review (stores user key securely)."""

    review_requested = pyqtSignal()
    _KEYRING_SERVICE = "Multi-Writer"
    _KEYRING_ACCOUNT = "gemini_api_key"

    def __init__(self, parent=None):
        super().__init__("Antigravity AI Agent", parent)
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.LeftDockWidgetArea)

        self._session_api_key: str = ""
        self._is_dark_theme: bool = True

        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        tb = QHBoxLayout()
        tb.setSpacing(6)
        self.btn_analyze = QPushButton("Review Draft")
        self.btn_set_key = QPushButton("Set API Key")
        tb.addWidget(self.btn_analyze)
        tb.addWidget(self.btn_set_key)
        layout.addLayout(tb)

        self.lbl_hint = QLabel("Optional cloud review — set your Gemini API key to critique pacing & flow.")
        self.lbl_hint.setWordWrap(True)
        layout.addWidget(self.lbl_hint)

        self.chat_display = QTextBrowser()
        self.chat_display.setPlaceholderText("Agent feedback, pacing critiques, and structural reviews appear here...")
        layout.addWidget(self.chat_display)

        self.setWidget(widget)

        self.btn_analyze.clicked.connect(self._on_analyze_clicked)
        self.btn_set_key.clicked.connect(self._set_key)
        self.worker = None
        self.apply_theme(self._is_dark_theme)

    def apply_theme(self, dark: bool) -> None:
        """Applies cohesive Dark or Light styling to the assistant dock."""
        self._is_dark_theme = bool(dark)
        if self._is_dark_theme:
            self.lbl_hint.setStyleSheet("color: #94a3b8; font-size: 11px;")
            self.chat_display.setStyleSheet(
                "QTextBrowser { background-color: #0f172a; color: #e2e8f0; "
                "border: 1px solid #334155; border-radius: 6px; padding: 6px; }"
            )
        else:
            self.lbl_hint.setStyleSheet("color: #64748b; font-size: 11px;")
            self.chat_display.setStyleSheet(
                "QTextBrowser { background-color: #ffffff; color: #0f172a; "
                "border: 1px solid #cbd5e1; border-radius: 6px; padding: 6px; }"
            )

    def _on_analyze_clicked(self):
        """Trigger draft review via connected slot or parent window fallback."""
        self.review_requested.emit()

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

    def _set_key(self):
        curr = self._get_stored_api_key()
        key, ok = QInputDialog.getText(
            self, "Google Antigravity Key",
            "Enter your Google Gemini API Key:\n(Stored in OS keychain when 'keyring' is installed, otherwise kept in memory for this session only)",
            QLineEdit.EchoMode.Password, curr
        )
        if ok:
            persisted = self._store_api_key(key.strip())
            if persisted:
                QMessageBox.information(self, "Saved", "API Key stored securely in your OS keychain.")
            else:
                QMessageBox.information(self, "Saved (Session Only)", "API Key kept in memory for this session (install 'keyring' for OS keychain storage).")

    def request_review(self, text: str):
        if not text.strip():
            return
        api_key = self._get_stored_api_key()
        if not api_key:
            QMessageBox.warning(self, "API Key Required", "Click 'Set API Key' to provide your credentials.")
            return

        confirm = QMessageBox.question(
            self, "External Cloud Transmission",
            "Antigravity AI transmits your selected manuscript draft externally to Google Gemini Cloud servers over HTTPS.\n\n"
            "Proceed with transmitting this draft?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        if self.worker and self.worker.isRunning():
            self.worker.cancel()

        self.btn_analyze.setText("Agent analyzing...")
        self.btn_analyze.setEnabled(False)

        instructions = "You are an elite academic and literary editor. Review this draft for pacing, logical flow, thematic coherence, and stylistic flaws."
        self.worker = AntigravityReviewWorker(instructions, text, api_key)
        self.worker.finished.connect(self._on_finished)
        self.worker.error.connect(self._on_error)
        self.worker.start()

    def _on_finished(self, result: str):
        self.chat_display.setMarkdown(result)
        self.btn_analyze.setText("Review Draft")
        self.btn_analyze.setEnabled(True)

    def _on_error(self, err: str):
        self.chat_display.setText(f"Connection Error: {err}\nPlease verify your API key or network connection.")
        self.btn_analyze.setText("Review Draft")
        self.btn_analyze.setEnabled(True)
