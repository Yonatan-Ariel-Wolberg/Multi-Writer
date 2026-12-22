"""
Right Dock Panels: Local Context Entity Tracker & Antigravity Assistant.
"""

import threading
from typing import Optional
from PyQt6.QtWidgets import (QDockWidget, QWidget, QVBoxLayout, QHBoxLayout, 
                             QLabel, QListWidget, QPushButton, QTextBrowser, 
                             QInputDialog, QMessageBox, QLineEdit)
from PyQt6.QtCore import Qt, QThread, pyqtSignal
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

    def __init__(self, parent=None):
        super().__init__("Local Entity Tracker", parent)
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.LeftDockWidgetArea)

        self.tracker = LocalEntityTracker()
        self._worker = None
        self._retired_workers = []
        self._generation = 0

        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(8, 8, 8, 8)

        layout.addWidget(QLabel("<b>Characters in Scene:</b>"))
        self.list_chars = QListWidget()
        layout.addWidget(self.list_chars)

        layout.addWidget(QLabel("<b>Locations & Places:</b>"))
        self.list_locs = QListWidget()
        layout.addWidget(self.list_locs)

        layout.addWidget(QLabel("<b>Organizations:</b>"))
        self.list_orgs = QListWidget()
        layout.addWidget(self.list_orgs)

        self.setWidget(widget)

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

        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(8, 8, 8, 8)

        tb = QHBoxLayout()
        self.btn_analyze = QPushButton("Review Draft")
        self.btn_set_key = QPushButton("Set API Key")
        tb.addWidget(self.btn_analyze)
        tb.addWidget(self.btn_set_key)
        layout.addLayout(tb)

        self.chat_display = QTextBrowser()
        self.chat_display.setPlaceholderText("Agent feedback, pacing critiques, and structural reviews appear here...")
        layout.addWidget(self.chat_display)

        self.setWidget(widget)

        self.btn_analyze.clicked.connect(self._on_analyze_clicked)
        self.btn_set_key.clicked.connect(self._set_key)
        self.worker = None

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
