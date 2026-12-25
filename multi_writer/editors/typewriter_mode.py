"""
Multi-Writer — VellumMark & CadenceMeter: Distraction-Free Typewriter & Sprint Mode
==============================================================================
Module:       multi_writer.editors.typewriter_mode
Layer:        Editors — VellumMark / CadenceMeter Focus & Sprint Mode
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (time); optional LGPLv3 `PySide6` via `qt_compat`

Purpose:
    Implements Multi-Writer's fullscreen distraction-free typewriter editor
    (`TypewriterEditorWidget`), center-locked scrolling
    (`center_cursor_in_viewport`), Pomodoro word-sprint velocity tracking
    (`TypewriterSprintTracker`), and four curated reading themes.

Security & Rootless Invariants:
    - Uses LGPLv3 `PySide6`-first `qt_compat` with full headless stubs and
      blocks `textChanged` around programmatic loads so word-sprint telemetry
      stays exact.

Key Exports:
    - `center_cursor_in_viewport`, `TypewriterSprintTracker`,
      `TypewriterEditorWidget`
"""

import time
from typing import Optional, Dict, Any, Callable

from ..ui.qt_compat import (
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    QtWidgets,
    QtCore,
    QtGui,
    Signal,
    pyqtSignal,
)

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None and QtGui is not None:
    QWidget = QtWidgets.QWidget
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QTextEdit = QtWidgets.QTextEdit
    QLabel = QtWidgets.QLabel
    QPushButton = QtWidgets.QPushButton
    QProgressBar = QtWidgets.QProgressBar
    QComboBox = QtWidgets.QComboBox
    QDialog = QtWidgets.QDialog
    Qt = QtCore.Qt
    QTimer = QtCore.QTimer
    QFont = QtGui.QFont
    QTextCursor = QtGui.QTextCursor
else:

    class _BoundSignal:
        def __init__(self):
            self._cbs = []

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

    class _SignalDescriptor:
        def __init__(self):
            self._attr = None
            self._direct = _BoundSignal()

        def __set_name__(self, owner, name):
            self._attr = f"__sig_{name}"

        def __get__(self, instance, owner=None):
            if instance is None:
                return self
            sig = instance.__dict__.get(self._attr)
            if sig is None:
                sig = _BoundSignal()
                instance.__dict__[self._attr] = sig
            return sig

        def connect(self, cb):
            self._direct.connect(cb)

        def disconnect(self, cb=None):
            self._direct.disconnect(cb)

        def emit(self, *a, **k):
            self._direct.emit(*a, **k)

    def pyqtSignal(*a, **k):
        return _SignalDescriptor()

    class QFont:
        def __init__(self, family="Georgia", size=15, *a, **k):
            self._family = family
            self._size = int(size)

        def setPointSize(self, pt):
            self._size = int(pt)

        def pointSize(self):
            return self._size

    class QTextCursor:
        class MoveOperation:
            Start = 1
            End = 11

        class MoveMode:
            MoveAnchor = 0
            KeepAnchor = 1

    class _DummyRect:
        def top(self) -> int:
            return 0

    class _DummyViewport:
        def height(self) -> int:
            return 400

    class _DummyScrollBar:
        def __init__(self):
            self._val = 0

        def value(self) -> int:
            return self._val

        def setValue(self, v: int) -> None:
            self._val = int(v)

    class _DummyWidget:
        def __init__(self, *a, **k):
            self._signals: Dict[str, _BoundSignal] = {}
            self._text = ""
            self._stylesheet = ""
            self._value = 0
            self._font = QFont("Georgia", 15)
            self._vbar = _DummyScrollBar()
            self._viewport = _DummyViewport()
            self._items = []
            self._signals_blocked = False

        def __getattr__(self, name):
            if name.endswith("Changed") or name in ("clicked", "timeout"):
                if name not in self._signals:
                    self._signals[name] = _BoundSignal()
                return self._signals[name]
            return lambda *a, **k: self

        def setContentsMargins(self, *a, **k): pass
        def addWidget(self, *a, **k): pass
        def addLayout(self, *a, **k): pass
        def setStyleSheet(self, s): self._stylesheet = str(s)
        def styleSheet(self): return self._stylesheet
        def setText(self, t): self._text = str(t)
        def text(self): return self._text
        def blockSignals(self, b): self._signals_blocked = bool(b)

        def setPlainText(self, t):
            self._text = str(t)
            if not self._signals_blocked and "textChanged" in self._signals:
                self._signals["textChanged"].emit()

        def toPlainText(self):
            return self._text

        def setFont(self, f): self._font = f
        def font(self): return self._font
        def setRange(self, *a, **k): pass
        def setValue(self, v): self._value = int(v)
        def value(self): return self._value
        def setMaximumHeight(self, *a, **k): pass
        def setTextVisible(self, *a, **k): pass
        def addItems(self, items): self._items.extend(items)
        def verticalScrollBar(self): return self._vbar
        def viewport(self): return self._viewport
        def textCursor(self): return QTextCursor()
        def cursorRect(self, *a, **k): return _DummyRect()

    QWidget = _DummyWidget
    QVBoxLayout = _DummyWidget
    QHBoxLayout = _DummyWidget
    QTextEdit = _DummyWidget
    QLabel = _DummyWidget
    QPushButton = _DummyWidget
    QProgressBar = _DummyWidget
    QComboBox = _DummyWidget
    QDialog = _DummyWidget

    class Qt:
        class Orientation:
            Horizontal = 0
            Vertical = 1

    class QTimer:
        def __init__(self, *a, **k):
            self.timeout = _BoundSignal()
            self._running = False

        def setInterval(self, *a, **k): pass
        def setSingleShot(self, *a, **k): pass
        def start(self, *a, **k): self._running = True
        def stop(self): self._running = False


def center_cursor_in_viewport(editor: Any) -> bool:
    """
    Centers the editor's active typing line vertically inside its viewport.
    Safe across real PyQt6 QPlainTextEdit/QTextEdit AND headless stubs.
    Returns True if scroll adjustment ran without error, False otherwise.
    """
    if editor is None:
        return False
    try:
        scrollbar = editor.verticalScrollBar() if hasattr(editor, "verticalScrollBar") else None
        viewport = editor.viewport() if hasattr(editor, "viewport") else None
        if scrollbar is None or viewport is None:
            return False
        if not (hasattr(scrollbar, "value") and hasattr(scrollbar, "setValue")):
            return False
        if not hasattr(viewport, "height"):
            return False

        rect = None
        if hasattr(editor, "cursorRect"):
            try:
                cursor = editor.textCursor() if hasattr(editor, "textCursor") else None
                rect = editor.cursorRect(cursor) if cursor is not None else editor.cursorRect()
            except TypeError:
                rect = editor.cursorRect()
        if rect is None or not hasattr(rect, "top"):
            return False

        viewport_h = int(viewport.height())
        if viewport_h <= 0:
            return False
        # Shift scroll offset so the cursor's top edge sits at vertical viewport midpoint
        target_scroll = int(scrollbar.value()) + int(rect.top()) - (viewport_h // 2)
        scrollbar.setValue(max(0, target_scroll))
        return True
    except Exception:
        return False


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
            "accent": "#6366f1",
        },
        "Sepia Paper": {
            "bg": "#f4ede4",
            "editor_bg": "#fdfbf7",
            "text": "#433422",
            "accent": "#b45309",
        },
        "Minimal Light": {
            "bg": "#f8fafc",
            "editor_bg": "#ffffff",
            "text": "#1e293b",
            "accent": "#2563eb",
        },
        "Cyberpunk Dark": {
            "bg": "#05050a",
            "editor_bg": "#0c0d14",
            "text": "#00ffcc",
            "accent": "#ff007f",
        },
    }

    def __init__(self, initial_text: str = "", parent=None):
        super().__init__(parent)
        self.sprint_tracker = TypewriterSprintTracker(target_minutes=25, goal_words=500)
        self.current_theme = "Dark Obsidian"
        self._is_dark_theme: bool = True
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
        self.editor.blockSignals(True)
        self.editor.setPlainText(initial_text)
        self.editor.blockSignals(False)
        self.editor.cursorPositionChanged.connect(self._on_cursor_moved)
        self.editor.textChanged.connect(self._on_text_changed)
        layout.addWidget(self.editor)

        # Sprint Timer
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._on_tick)

        self._apply_theme(self.current_theme)

    def apply_theme(self, dark: bool) -> None:
        self._is_dark_theme = bool(dark)
        self._apply_theme("Dark Obsidian" if self._is_dark_theme else "Minimal Light")

    def _apply_theme(self, theme_name: str):
        self.current_theme = theme_name if theme_name in self.THEMES else "Dark Obsidian"
        theme = self.THEMES[self.current_theme]
        self.setStyleSheet(f"background-color: {theme['bg']}; color: {theme['text']};")
        if hasattr(self, "lbl_sprint"):
            self.lbl_sprint.setStyleSheet(
                f"font-size: 13px; font-weight: 600; color: {theme['accent']}; background: transparent;"
            )
        if hasattr(self, "editor"):
            border_rgba = "rgba(255, 255, 255, 0.08)" if self.current_theme in ("Dark Obsidian", "Cyberpunk Dark") else "rgba(15, 23, 42, 0.12)"
            self.editor.setStyleSheet(f"""
                QTextEdit {{
                    background-color: {theme['editor_bg']};
                    color: {theme['text']};
                    border: 1px solid {border_rgba};
                    border-radius: 8px;
                    padding: 30px;
                    line-height: 1.8;
                }}
            """)

    def set_text(self, text: str) -> None:
        self.editor.blockSignals(True)
        self.editor.setPlainText(text)
        self.editor.blockSignals(False)

    def get_text(self) -> str:
        return self.editor.toPlainText()

    def _on_cursor_moved(self):
        """Typewriter Scrolling: Centers current line in the vertical viewport."""
        if not hasattr(self, "editor"):
            return
        center_cursor_in_viewport(self.editor)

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
