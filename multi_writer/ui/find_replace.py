"""
Multi-Writer — Inline Editor Find & Replace Bar
======================================================================
Module:       multi_writer.ui.find_replace
Layer:        Desktop UI
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (re); multi_writer.ui.theme; optional PySide6 via qt_compat

Purpose:
    Implements a compact VS Code-style inline Find & Replace widget attachable
    to any `QPlainTextEdit`, `QTextEdit`, or headless editor stub, supporting
    match counting, wrap-around search, case sensitivity, and atomic Replace All.

Key Invariants & Design Notes:
    - Hidden by default (`setVisible(False)`) until summoned via `Ctrl+F`/`Ctrl+H`
      and dismissible via `Esc` through a lightweight Qt `eventFilter`.
    - Uses `multi_writer.ui.qt_compat` (PySide6-first LGPLv3) with headless
      widget stubs so search/replace logic is 100% unit-testable offscreen.
"""

import re
from typing import Any, List, Optional, Tuple

from .theme import get_theme_tokens

from .qt_compat import (
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    QtWidgets,
    QtCore,
    QtGui,
)

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None and QtGui is not None:
    QFrame = QtWidgets.QFrame
    QWidget = QtWidgets.QWidget
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QLineEdit = QtWidgets.QLineEdit
    QPushButton = QtWidgets.QPushButton
    QLabel = QtWidgets.QLabel
    QPlainTextEdit = QtWidgets.QPlainTextEdit
    QTextEdit = QtWidgets.QTextEdit
    Qt = QtCore.Qt
    QEvent = QtCore.QEvent
    QTextCursor = QtGui.QTextCursor
    QTextDocument = QtGui.QTextDocument
else:

    class _DummySignal:
        def __init__(self):
            self._cbs = []

        def connect(self, cb):
            self._cbs.append(cb)

        def emit(self, *a, **k):
            for cb in list(self._cbs):
                cb(*a, **k)

    class _HeadlessWidget:
        def __init__(self, *args, **kwargs):
            self._visible = True
            self._object_name = ""
            self._stylesheet = ""
            self._props = {}
            self._tooltip = ""
            self._focused = False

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

        def setFocus(self):
            self._focused = True

        def hasFocus(self) -> bool:
            return self._focused

        def setFixedWidth(self, *a):
            pass

        def setMinimumWidth(self, *a):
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

        def installEventFilter(self, *a):
            pass

        def eventFilter(self, obj, event):
            return False

    class QFrame(_HeadlessWidget):
        pass

    class QWidget(_HeadlessWidget):
        pass

    class QVBoxLayout(_HeadlessWidget):
        pass

    class QHBoxLayout(_HeadlessWidget):
        pass

    class QLineEdit(_HeadlessWidget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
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

        def selectAll(self):
            pass

        def setClearButtonEnabled(self, *a):
            pass

    class QPushButton(_HeadlessWidget):
        def __init__(self, text: str = "", *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._text = str(text)
            self._checkable = False
            self._checked = False
            self.clicked = _DummySignal()
            self.toggled = _DummySignal()

        def setText(self, text: str):
            self._text = str(text)

        def text(self) -> str:
            return self._text

        def setCheckable(self, val: bool):
            self._checkable = bool(val)

        def isCheckable(self) -> bool:
            return self._checkable

        def setChecked(self, val: bool):
            new_val = bool(val)
            changed = new_val != self._checked
            self._checked = new_val
            if changed:
                self.toggled.emit(self._checked)

        def isChecked(self) -> bool:
            return self._checked

        def click(self):
            if self._checkable:
                self.setChecked(not self._checked)
            self.clicked.emit(self._checked)

    class QLabel(_HeadlessWidget):
        def __init__(self, text: str = "", *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._text = str(text)

        def setText(self, text: str):
            self._text = str(text)

        def text(self) -> str:
            return self._text

    class QPlainTextEdit(_HeadlessWidget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._text = ""

        def toPlainText(self) -> str:
            return self._text

        def setPlainText(self, text: str):
            self._text = str(text)

    class QTextEdit(QPlainTextEdit):
        pass

    class Qt:
        class Key:
            Key_Return = 13
            Key_Enter = 14
            Key_Escape = 27

        class KeyboardModifier:
            ShiftModifier = 1

    class QEvent:
        class Type:
            KeyPress = 6

    class QTextCursor:
        class MoveOperation:
            Start = 1
            End = 11

        class MoveMode:
            MoveAnchor = 0
            KeepAnchor = 1

    class QTextDocument:
        class FindFlag:
            FindBackward = 1
            FindCaseSensitively = 2


class FindReplaceBar(QFrame):
    """
    VS Code-style compact inline Find & Replace bar attachable to any text editor.
    Hidden by default; supports case-sensitive toggle, match counting, wrap-around
    search (Enter / Shift+Enter), Esc to dismiss, single replace, and atomic Replace All.
    """

    def __init__(self, editor: Any = None, parent: Any = None):
        super().__init__(parent)
        self.setObjectName("FindReplaceBar")
        self.editor: Any = None
        self._is_dark_theme: bool = True
        self._cursor_pos: int = 0
        self._last_match_span: Optional[Tuple[int, int]] = None

        self._init_ui()
        if editor is not None:
            self.attach_editor(editor)

        self.apply_theme(dark=True)
        self.setVisible(False)

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 5, 8, 5)
        root.setSpacing(4)

        # --- Row 1: Find controls ---
        find_row = QHBoxLayout()
        find_row.setContentsMargins(0, 0, 0, 0)
        find_row.setSpacing(4)

        self.btn_toggle_replace = QPushButton("▸")
        self.btn_toggle_replace.setProperty("variant", "subtle")
        self.btn_toggle_replace.setCheckable(True)
        self.btn_toggle_replace.setFixedWidth(24)
        self.btn_toggle_replace.setToolTip("Toggle Replace Controls")
        self.btn_toggle_replace.toggled.connect(self._on_replace_toggled)
        find_row.addWidget(self.btn_toggle_replace)

        self.find_input = QLineEdit()
        self.find_input.setPlaceholderText("Find...")
        self.find_input.setMinimumWidth(180)
        if hasattr(self.find_input, "setClearButtonEnabled"):
            self.find_input.setClearButtonEnabled(True)
        self.find_input.textChanged.connect(self._on_query_changed)
        self.find_input.installEventFilter(self)
        find_row.addWidget(self.find_input, 1)

        self.btn_case = QPushButton("Aa")
        self.btn_case.setProperty("variant", "subtle")
        self.btn_case.setCheckable(True)
        self.btn_case.setFixedWidth(30)
        self.btn_case.setToolTip("Match Case")
        self.btn_case.toggled.connect(self._on_query_changed)
        find_row.addWidget(self.btn_case)

        self.btn_prev = QPushButton("▲")
        self.btn_prev.setProperty("variant", "subtle")
        self.btn_prev.setFixedWidth(28)
        self.btn_prev.setToolTip("Previous Match (Shift+Enter)")
        self.btn_prev.clicked.connect(lambda: self.find_previous())
        find_row.addWidget(self.btn_prev)

        self.btn_next = QPushButton("▼")
        self.btn_next.setProperty("variant", "subtle")
        self.btn_next.setFixedWidth(28)
        self.btn_next.setToolTip("Next Match (Enter)")
        self.btn_next.clicked.connect(lambda: self.find_next())
        find_row.addWidget(self.btn_next)

        self.lbl_matches = QLabel("")
        self.lbl_matches.setObjectName("lbl_matches")
        self.lbl_matches.setMinimumWidth(78)
        find_row.addWidget(self.lbl_matches)

        self.btn_close = QPushButton("✕")
        self.btn_close.setProperty("variant", "subtle")
        self.btn_close.setFixedWidth(26)
        self.btn_close.setToolTip("Close (Esc)")
        self.btn_close.clicked.connect(self.close_bar)
        find_row.addWidget(self.btn_close)

        root.addLayout(find_row)

        # --- Row 2: Toggleable Replace controls ---
        self.replace_row = QWidget(self)
        rep_layout = QHBoxLayout(self.replace_row)
        rep_layout.setContentsMargins(28, 0, 0, 0)
        rep_layout.setSpacing(4)

        self.replace_input = QLineEdit()
        self.replace_input.setPlaceholderText("Replace...")
        self.replace_input.setMinimumWidth(180)
        self.replace_input.installEventFilter(self)
        rep_layout.addWidget(self.replace_input, 1)

        self.btn_replace = QPushButton("Replace")
        self.btn_replace.setProperty("variant", "subtle")
        self.btn_replace.setToolTip("Replace current match (Enter)")
        self.btn_replace.clicked.connect(lambda: self.replace_one())
        rep_layout.addWidget(self.btn_replace)

        self.btn_replace_all = QPushButton("Replace All")
        self.btn_replace_all.setProperty("variant", "primary")
        self.btn_replace_all.setToolTip("Replace all matches in document")
        self.btn_replace_all.clicked.connect(lambda: self.replace_all())
        rep_layout.addWidget(self.btn_replace_all)

        self.replace_row.setVisible(False)
        root.addWidget(self.replace_row)

    # ------------------------------------------------------------------
    # Editor Abstraction Helpers
    # ------------------------------------------------------------------

    def _is_real_qt_text_edit(self) -> bool:
        return bool(
            PYQT_AVAILABLE
            and self.editor is not None
            and isinstance(self.editor, (QPlainTextEdit, QTextEdit))
        )

    def _read_editor_text(self) -> str:
        if self.editor is None:
            return ""
        if hasattr(self.editor, "toPlainText"):
            val = self.editor.toPlainText()
            return val if isinstance(val, str) else ""
        if hasattr(self.editor, "get_text"):
            val = self.editor.get_text()
            return val if isinstance(val, str) else ""
        return ""

    def _write_editor_text(self, text: str) -> None:
        if self.editor is None:
            return
        if hasattr(self.editor, "setPlainText"):
            self.editor.setPlainText(text)
        elif hasattr(self.editor, "set_text"):
            self.editor.set_text(text)

    def _find_all_spans(self, text: str, query: str) -> List[Tuple[int, int]]:
        if not query or not text:
            return []
        flags = 0 if self.btn_case.isChecked() else re.IGNORECASE
        return [(m.start(), m.end()) for m in re.finditer(re.escape(query), text, flags)]

    # ------------------------------------------------------------------
    # Keyboard Handling
    # ------------------------------------------------------------------

    def eventFilter(self, obj: Any, event: Any) -> bool:
        if PYQT_AVAILABLE and event is not None and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            mods = event.modifiers()
            if key == Qt.Key.Key_Escape:
                self.close_bar()
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if obj is self.find_input:
                    if bool(mods & Qt.KeyboardModifier.ShiftModifier):
                        self.find_previous()
                    else:
                        self.find_next()
                    return True
                if obj is self.replace_input:
                    self.replace_one()
                    return True
        return super().eventFilter(obj, event)

    def _on_replace_toggled(self, checked: bool) -> None:
        self.replace_row.setVisible(bool(checked))
        self.btn_toggle_replace.setText("▾" if checked else "▸")

    def _on_query_changed(self, *_args: Any) -> None:
        self._last_match_span = None
        self.count_matches()

    # ------------------------------------------------------------------
    # Public Contract
    # ------------------------------------------------------------------

    def attach_editor(self, editor: Any) -> None:
        """Attach a QPlainTextEdit, QTextEdit, or headless text stub."""
        self.editor = editor
        self._cursor_pos = 0
        self._last_match_span = None
        if self.find_input.text():
            self.count_matches()

    def open_find(self, show_replace: bool = False) -> None:
        """Show the bar, toggle replace controls, focus find input, and pre-fill selection."""
        self.setVisible(True)
        self.btn_toggle_replace.setChecked(bool(show_replace))
        self.replace_row.setVisible(bool(show_replace))
        self.btn_toggle_replace.setText("▾" if show_replace else "▸")

        # Pre-populate from single-line editor selection if present
        if self._is_real_qt_text_edit():
            cursor = self.editor.textCursor()
            if cursor.hasSelection():
                selected = cursor.selectedText()
                if selected and "\u2029" not in selected and "\n" not in selected:
                    self.find_input.setText(selected)

        self.find_input.setFocus()
        self.find_input.selectAll()
        self.count_matches()

    def close_bar(self) -> None:
        """Hide the Find & Replace bar and return keyboard focus to the attached editor."""
        self.setVisible(False)
        if self.editor is not None and hasattr(self.editor, "setFocus"):
            self.editor.setFocus()

    def count_matches(self) -> int:
        """Count literal matches in the attached editor and update #lbl_matches."""
        query = self.find_input.text()
        if not query or self.editor is None:
            self.lbl_matches.setText("")
            return 0

        text = self._read_editor_text()
        count = len(self._find_all_spans(text, query))
        if count == 0:
            self.lbl_matches.setText("No matches")
        elif count == 1:
            self.lbl_matches.setText("1 match")
        else:
            self.lbl_matches.setText(f"{count} matches")
        return count

    def find_next(self) -> bool:
        """Advance to the next match (wrapping around from the start of the document)."""
        query = self.find_input.text()
        if not query or self.editor is None:
            self.count_matches()
            return False

        if self._is_real_qt_text_edit():
            case_sensitive = self.btn_case.isChecked()
            orig_cursor = self.editor.textCursor()
            if case_sensitive:
                found = self.editor.find(query, QTextDocument.FindFlag.FindCaseSensitively)
            else:
                found = self.editor.find(query)

            if not found:
                wrap_cursor = self.editor.textCursor()
                wrap_cursor.movePosition(QTextCursor.MoveOperation.Start)
                self.editor.setTextCursor(wrap_cursor)
                if case_sensitive:
                    found = self.editor.find(query, QTextDocument.FindFlag.FindCaseSensitively)
                else:
                    found = self.editor.find(query)
                if not found:
                    self.editor.setTextCursor(orig_cursor)

            self.count_matches()
            return bool(found)

        # Headless / stub editor fallback
        text = self._read_editor_text()
        spans = self._find_all_spans(text, query)
        if not spans:
            self._last_match_span = None
            self.count_matches()
            return False

        search_from = self._last_match_span[1] if self._last_match_span is not None else self._cursor_pos
        chosen = None
        for span in spans:
            if span[0] >= search_from:
                chosen = span
                break
        if chosen is None:
            chosen = spans[0]

        self._last_match_span = chosen
        self._cursor_pos = chosen[1]
        self.count_matches()
        return True

    def find_previous(self) -> bool:
        """Jump to the previous match (wrapping around from the end of the document)."""
        query = self.find_input.text()
        if not query or self.editor is None:
            self.count_matches()
            return False

        if self._is_real_qt_text_edit():
            flags = QTextDocument.FindFlag.FindBackward
            if self.btn_case.isChecked():
                flags = flags | QTextDocument.FindFlag.FindCaseSensitively

            orig_cursor = self.editor.textCursor()
            found = self.editor.find(query, flags)
            if not found:
                wrap_cursor = self.editor.textCursor()
                wrap_cursor.movePosition(QTextCursor.MoveOperation.End)
                self.editor.setTextCursor(wrap_cursor)
                found = self.editor.find(query, flags)
                if not found:
                    self.editor.setTextCursor(orig_cursor)

            self.count_matches()
            return bool(found)

        # Headless / stub editor fallback
        text = self._read_editor_text()
        spans = self._find_all_spans(text, query)
        if not spans:
            self._last_match_span = None
            self.count_matches()
            return False

        anchor = self._last_match_span[0] if self._last_match_span is not None else self._cursor_pos
        chosen = None
        for span in reversed(spans):
            if span[1] <= anchor:
                chosen = span
                break
        if chosen is None:
            chosen = spans[-1]

        self._last_match_span = chosen
        self._cursor_pos = chosen[1]
        self.count_matches()
        return True

    def replace_one(self) -> bool:
        """Replace the currently selected match (or find the next match and replace it)."""
        query = self.find_input.text()
        replacement = self.replace_input.text()
        if not query or self.editor is None:
            return False

        case_sensitive = self.btn_case.isChecked()

        if self._is_real_qt_text_edit():
            cursor = self.editor.textCursor()
            sel = cursor.selectedText()
            matches_sel = (sel == query) if case_sensitive else (sel.lower() == query.lower())
            if not (cursor.hasSelection() and matches_sel):
                if not self.find_next():
                    return False
                cursor = self.editor.textCursor()

            cursor.insertText(replacement)
            self.editor.setTextCursor(cursor)
            self.find_next()
            self.count_matches()
            return True

        # Headless / stub editor fallback
        text = self._read_editor_text()
        valid_span = False
        if self._last_match_span is not None:
            s, e = self._last_match_span
            if 0 <= s <= e <= len(text):
                segment = text[s:e]
                valid_span = (segment == query) if case_sensitive else (segment.lower() == query.lower())

        if not valid_span:
            if not self.find_next():
                return False

        assert self._last_match_span is not None
        start, end = self._last_match_span
        new_text = text[:start] + replacement + text[end:]
        self._write_editor_text(new_text)
        self._cursor_pos = start + len(replacement)
        self._last_match_span = None
        self.find_next()
        self.count_matches()
        return True

    def replace_all(self) -> int:
        """Replace all occurrences of the query in one atomic edit; returns replacement count."""
        query = self.find_input.text()
        replacement = self.replace_input.text()
        if not query or self.editor is None:
            return 0

        text = self._read_editor_text()
        flags = 0 if self.btn_case.isChecked() else re.IGNORECASE
        # Use lambda to avoid backslash escape interpretation (critical for LaTeX strings!)
        new_text, count = re.subn(re.escape(query), lambda _m: replacement, text, flags=flags)
        if count == 0:
            self.count_matches()
            return 0

        if self._is_real_qt_text_edit():
            cursor = self.editor.textCursor()
            cursor.beginEditBlock()
            cursor.movePosition(QTextCursor.MoveOperation.Start)
            cursor.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
            cursor.insertText(new_text)
            cursor.endEditBlock()
            self.editor.setTextCursor(cursor)
        else:
            self._write_editor_text(new_text)

        self._last_match_span = None
        self._cursor_pos = 0
        self.count_matches()
        return count

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        """Synchronize Find & Replace bar styling with the active Dark, Light, or Sepia theme."""
        self._is_dark_theme = bool(dark)
        t = get_theme_tokens(self._is_dark_theme, mode=mode)
        self.setStyleSheet(
            f"QFrame#FindReplaceBar {{"
            f"  background-color: {t['surface_alt']};"
            f"  border: 1px solid {t['border']};"
            f"  border-radius: 6px;"
            f"}}"
        )
        self.lbl_matches.setStyleSheet(
            f"color: {t['text_muted']}; font-size: 12px; padding: 0px 6px;"
        )
