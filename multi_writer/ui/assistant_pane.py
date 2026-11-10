"""
Right Dock Panels: Local Context Entity Tracker & Antigravity Assistant.
"""

from typing import Optional
from PyQt6.QtWidgets import (QDockWidget, QWidget, QVBoxLayout, QHBoxLayout, 
                             QLabel, QListWidget, QPushButton, QTextBrowser, 
                             QInputDialog, QMessageBox, QLineEdit)
from PyQt6.QtCore import Qt, QSettings, QThread, pyqtSignal
from ..analysis.nlp_context import LocalEntityTracker


class EntityAnalysisWorker(QThread):
    finished = pyqtSignal(dict)

    def __init__(self, tracker: LocalEntityTracker, text: str):
        super().__init__()
        self.tracker = tracker
        self.text = text

    def run(self):
        try:
            res = self.tracker.analyze(self.text)
            self.finished.emit(res)
        except Exception:
            self.finished.emit({"characters": [], "locations": [], "organizations": []})


class LocalContextDock(QDockWidget):
    """Local offline entity tracker identifying characters, places, and organizations."""

    def __init__(self, parent=None):
        super().__init__("Local Entity Tracker", parent)
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.LeftDockWidgetArea)

        self.tracker = LocalEntityTracker()
        self._worker = None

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
        if not text.strip():
            self._update_ui({"characters": [], "locations": [], "organizations": []})
            return

        if self._worker and self._worker.isRunning():
            self._worker.terminate()
            self._worker.wait(50)

        self._worker = EntityAnalysisWorker(self.tracker, text)
        self._worker.finished.connect(self._update_ui)
        self._worker.start()

    def _update_ui(self, entities: dict):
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

    def run(self):
        try:
            import os
            import asyncio
            os.environ["GEMINI_API_KEY"] = self.api_key

            # Try google-antigravity SDK first
            try:
                from google.antigravity import Agent, LocalAgentConfig
                async def run_agent():
                    config = LocalAgentConfig(system_instructions=self.prompt)
                    async with Agent(config) as agent:
                        response = await agent.chat(self.text)
                        return await response.text()

                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                res = loop.run_until_complete(run_agent())
                self.finished.emit(res)
                return
            except ImportError:
                pass

            # Fallback google.genai if installed
            from google import genai
            client = genai.Client(api_key=self.api_key)
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=f"{self.prompt}\n\nDraft:\n{self.text}"
            )
            self.finished.emit(response.text)
        except Exception as e:
            self.error.emit(str(e))


class AntigravityDock(QDockWidget):
    """Optional Cloud Assistant for structural manuscript review (stores user key locally)."""

    def __init__(self, parent=None):
        super().__init__("Antigravity AI Agent", parent)
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.LeftDockWidgetArea)

        self.settings = QSettings("UnifiedWriterApp", "AntigravitySettings")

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

        self.btn_set_key.clicked.connect(self._set_key)
        self.worker = None

    def _set_key(self):
        curr = self.settings.value("api_key", "")
        key, ok = QInputDialog.getText(
            self, "Google Antigravity Key",
            "Enter your Google Gemini API Key:\n(Stored locally in your user profile for optional AI reviews)",
            QLineEdit.EchoMode.Password, curr
        )
        if ok:
            self.settings.setValue("api_key", key.strip())
            QMessageBox.information(self, "Saved", "API Key stored locally.")

    def request_review(self, text: str):
        if not text.strip():
            return
        api_key = self.settings.value("api_key", "")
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
