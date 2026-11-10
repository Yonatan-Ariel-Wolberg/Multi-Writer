"""
Distraction-Free Typewriter Fullscreen Mode for Multi-Writer.
Features:
- Typewriter vertical auto-scrolling (keeps active typing line fixed at vertical middle)
- Sprint timer & Pomodoro word sprint countdown (15, 25, 45 mins)
- Real-time typing velocity tracking (Words Per Minute)
- Daily session goal progress bar
- Aesthetic themes: Dark Obsidian, Sepia Paper, Minimal Light, Cyberpunk Dark
"""

import time
from typing import Optional, Dict, Any, Callable

try:
    from PyQt6.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QTextEdit, QLabel,
        QPushButton, QProgressBar, QComboBox, QDialog
    )
    from PyQt6.QtCore import Qt, QTimer, pyqtSignal
    from PyQt6.QtGui import QFont, QTextCursor
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False
    class _Dummy:
        def __init__(self, *a, **k): pass
        def __getattr__(self, name): return lambda *a, **k: self
    QWidget = _Dummy
    QVBoxLayout = _Dummy
    QHBoxLayout = _Dummy
    QTextEdit = _Dummy
    QLabel = _Dummy
    QPushButton = _Dummy
    QProgressBar = _Dummy
    QComboBox = _Dummy
    QDialog = _Dummy
    Qt = _Dummy
    QTimer = _Dummy
    def pyqtSignal(*a, **k): return lambda *a, **k: None


class TypewriterSprintTracker:
    """Tracks word sprint progress, velocity (WPM), and session goals."""
    def __init__(self, target_minutes: int = 25, goal_words: int = 500):
        self.target_seconds = target_minutes * 60
        self.goal_words = goal_words
        self.start_time: Optional[float] = None
        self.start_word_count: int = 0
        self.current_word_count: int = 0
        self.is_running: bool = False

    def start_sprint(self, initial_words: int):
        self.start_time = time.time()
        self.start_word_count = initial_words
        self.current_word_count = initial_words
        self.is_running = True

    def update_words(self, current_words: int):
        self.current_word_count = current_words

    def get_words_written(self) -> int:
        return max(0, self.current_word_count - self.start_word_count)

    def get_elapsed_seconds(self) -> float:
        if not self.start_time:
            return 0.0
        return max(0.0, time.time() - self.start_time)

    def get_remaining_seconds(self) -> float:
        elapsed = self.get_elapsed_seconds()
        return max(0.0, self.target_seconds - elapsed)

    def get_wpm(self) -> float:
        elapsed_min = self.get_elapsed_seconds() / 60.0
        if elapsed_min <= 0.05:
            return 0.0
        return round(self.get_words_written() / elapsed_min, 1)

    def get_progress_percent(self) -> float:
        if self.goal_words <= 0:
            return 100.0
        return min(100.0, round((self.get_words_written() / self.goal_words) * 100.0, 1))


class TypewriterEditorWidget(QWidget):
    """
    Distraction-Free Typewriter Editor with center-locked vertical scrolling.
    """
    exit_requested = pyqtSignal()
    text_changed = pyqtSignal(str)

    THEMES = {
        "Dark Obsidian": {
            "bg": "#090d16",
            "editor_bg": "#0f172a",
            "text": "#e2e8f0",
            "accent": "#6366f1"
        },
        "Sepia Paper": {
            "bg": "#f4ede4",
            "editor_bg": "#fdfbf7",
            "text": "#433422",
            "accent": "#b45309"
        },
        "Minimal Light": {
            "bg": "#f8fafc",
            "editor_bg": "#ffffff",
            "text": "#1e293b",
            "accent": "#2563eb"
        },
        "Cyberpunk Dark": {
            "bg": "#05050a",
            "editor_bg": "#0c0d14",
            "text": "#00ffcc",
            "accent": "#ff007f"
        }
    }

    def __init__(self, initial_text: str = "", parent=None):
        super().__init__(parent)
        self.sprint_tracker = TypewriterSprintTracker(target_minutes=25, goal_words=500)
        self.current_theme = "Dark Obsidian"

        if PYQT_AVAILABLE:
            self._init_ui(initial_text)

    def _init_ui(self, initial_text: str):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 24, 40, 24)

        # Header Control Bar
        header = QHBoxLayout()
        self.lbl_sprint = QLabel("Sprint: 25:00 | Words: 0 | Velocity: 0.0 WPM")
        self.lbl_sprint.setStyleSheet("font-size: 13px; font-weight: 600; color: #818cf8;")
        header.addWidget(self.lbl_sprint)

        self.cb_theme = QComboBox()
        self.cb_theme.addItems(list(self.THEMES.keys()))
        self.cb_theme.currentTextChanged.connect(self._apply_theme)
        header.addWidget(self.cb_theme)

        btn_sprint_toggle = QPushButton("▶ Start 25m Sprint")
        btn_sprint_toggle.clicked.connect(self._toggle_sprint)
        header.addWidget(btn_sprint_toggle)

        btn_exit = QPushButton("✕ Exit Fullscreen")
        btn_exit.clicked.connect(lambda: self.exit_requested.emit())
        header.addWidget(btn_exit)
        layout.addLayout(header)

        # Progress bar
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setMaximumHeight(6)
        self.progress_bar.setTextVisible(False)
        layout.addWidget(self.progress_bar)

        # Typewriter Text Canvas
        self.editor = QTextEdit()
        self.editor.setFont(QFont("Georgia", 15))
        self.editor.setPlainText(initial_text)
        self.editor.cursorPositionChanged.connect(self._on_cursor_moved)
        self.editor.textChanged.connect(self._on_text_changed)
        layout.addWidget(self.editor)

        # Sprint Timer
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._on_tick)

        self._apply_theme(self.current_theme)

    def _apply_theme(self, theme_name: str):
        theme = self.THEMES.get(theme_name, self.THEMES["Dark Obsidian"])
        self.setStyleSheet(f"background-color: {theme['bg']}; color: {theme['text']};")
        if hasattr(self, 'editor'):
            self.editor.setStyleSheet(f"""
                QTextEdit {{
                    background-color: {theme['editor_bg']};
                    color: {theme['text']};
                    border: 1px solid rgba(255, 255, 255, 0.08);
                    border-radius: 8px;
                    padding: 30px;
                    line-height: 1.8;
                }}
            """)

    def _on_cursor_moved(self):
        """Typewriter Scrolling: Centers current line in the vertical viewport."""
        if not hasattr(self, 'editor'):
            return
        cursor = self.editor.textCursor()
        rect = self.editor.cursorRect(cursor)
        scrollbar = self.editor.verticalScrollBar()
        viewport_h = self.editor.viewport().height()
        target_scroll = scrollbar.value() + rect.top() - (viewport_h // 2)
        scrollbar.setValue(max(0, target_scroll))

    def _on_text_changed(self):
        txt = self.editor.toPlainText()
        words = len(txt.split()) if txt else 0
        self.sprint_tracker.update_words(words)
        self.text_changed.emit(txt)
        self._update_display()

    def _toggle_sprint(self):
        txt = self.editor.toPlainText()
        words = len(txt.split()) if txt else 0
        self.sprint_tracker.start_sprint(words)
        self.timer.start()

    def _on_tick(self):
        rem = self.sprint_tracker.get_remaining_seconds()
        self._update_display()
        if rem <= 0:
            self.timer.stop()

    def _update_display(self):
        rem = int(self.sprint_tracker.get_remaining_seconds())
        mins, secs = divmod(rem, 60)
        w_written = self.sprint_tracker.get_words_written()
        wpm = self.sprint_tracker.get_wpm()
        pct = int(self.sprint_tracker.get_progress_percent())
        self.lbl_sprint.setText(f"Sprint: {mins:02d}:{secs:02d} | Words: +{w_written} | Velocity: {wpm} WPM")
        self.progress_bar.setValue(pct)
