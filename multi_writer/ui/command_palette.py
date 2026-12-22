"""
Multi-Writer — Universal Command Palette Dialog (Ctrl+K)
======================================================================
Module:       multi_writer.ui.command_palette
Layer:        Desktop UI
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: multi_writer.ui.headless_qt, multi_writer.ui.theme

Purpose:
    Provides `CommandPaletteDialog`, the minimalist progressive-disclosure
    fuzzy-search launcher (Ctrl+K) indexing all Multi-Writer workspaces,
    editors, planning/review/AI tools, export workflows, appearance themes,
    security locks, and active Binder documents.
"""

from typing import Any, Dict, List, Optional, Tuple

from .headless_qt import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    Qt,
    QVBoxLayout,
)
from .theme import get_theme_tokens, normalize_theme_mode


class CommandPaletteDialog(QDialog):
    """Minimalist Universal Command Palette (Ctrl+K) for 1-keystroke access to every feature & document."""

    def __init__(
        self,
        commands: List[Dict[str, Any]],
        dark: bool = False,
        mode: Optional[str] = "light",
        parent: Any = None,
    ):
        super().__init__(parent)
        self._all_commands: List[Dict[str, Any]] = list(commands or [])
        self._filtered_commands: List[Dict[str, Any]] = list(self._all_commands)
        self._is_dark_theme: bool = bool(dark)
        self._theme_mode: str = normalize_theme_mode(mode=mode, dark=dark)
        self.last_executed_id: Optional[str] = None

        self.setWindowTitle("Command Palette — Multi-Writer")
        self.resize(580, 440)
        self._init_ui()
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)
        self.filter_commands("")

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 12)
        layout.setSpacing(8)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Type a command, workspace, tool, or chapter name...")
        if hasattr(self.search_input, "setClearButtonEnabled"):
            self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self.filter_commands)
        if hasattr(self.search_input, "returnPressed"):
            self.search_input.returnPressed.connect(self.execute_selected)
        layout.addWidget(self.search_input)

        self.lbl_count = QLabel("")
        layout.addWidget(self.lbl_count)

        self.results_list = QListWidget()
        if hasattr(self.results_list, "itemDoubleClicked"):
            self.results_list.itemDoubleClicked.connect(lambda _item=None: self.execute_selected())
        if hasattr(self.results_list, "itemActivated"):
            self.results_list.itemActivated.connect(lambda _item=None: self.execute_selected())
        layout.addWidget(self.results_list, 1)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 2, 0, 0)
        self.lbl_hint = QLabel("Enter to run · Esc to close · Every feature stays 1 keystroke away")
        btn_row.addWidget(self.lbl_hint, 1)

        self.btn_run = QPushButton("Run")
        self.btn_run.setProperty("variant", "primary")
        self.btn_run.clicked.connect(self.execute_selected)
        btn_row.addWidget(self.btn_run)

        self.btn_close = QPushButton("Close")
        self.btn_close.setProperty("variant", "subtle")
        self.btn_close.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_close)
        layout.addLayout(btn_row)

        if hasattr(self.search_input, "setFocus"):
            self.search_input.setFocus()

    def filter_commands(self, query: str) -> List[Dict[str, Any]]:
        tokens = [tok for tok in str(query or "").strip().lower().split() if tok]
        scored: List[Tuple[int, int, Dict[str, Any]]] = []
        for idx, cmd in enumerate(self._all_commands):
            label = str(cmd.get("label", ""))
            category = str(cmd.get("category", ""))
            shortcut = str(cmd.get("shortcut", ""))
            keywords = str(cmd.get("keywords", ""))
            haystack = f"{label} {category} {shortcut} {keywords}".lower()
            if tokens and not all(tok in haystack for tok in tokens):
                continue
            rank = 0
            if tokens:
                low_label = label.lower()
                if low_label.startswith(tokens[0]):
                    rank = 0
                elif tokens[0] in low_label:
                    rank = 1
                else:
                    rank = 2
            scored.append((rank, idx, cmd))
        scored.sort(key=lambda entry: (entry[0], entry[1]))
        self._filtered_commands = [entry[2] for entry in scored]

        self.results_list.clear()
        for cmd in self._filtered_commands:
            cat = str(cmd.get("category", "Action"))
            lbl = str(cmd.get("label", ""))
            sc = str(cmd.get("shortcut", "") or "").strip()
            display = f"[{cat}]  {lbl}" + (f"   ({sc})" if sc else "")
            item = QListWidgetItem(display)
            if hasattr(item, "setData") and hasattr(Qt, "ItemDataRole"):
                item.setData(Qt.ItemDataRole.UserRole, cmd.get("id"))
            self.results_list.addItem(item)

        if self._filtered_commands and hasattr(self.results_list, "setCurrentRow"):
            self.results_list.setCurrentRow(0)

        total = len(self._all_commands)
        shown = len(self._filtered_commands)
        self.lbl_count.setText(
            f"{shown} of {total} commands" if tokens else f"{total} commands & documents available"
        )
        return list(self._filtered_commands)

    def execute_command(self, cmd_id: str) -> bool:
        for cmd in self._all_commands:
            if cmd.get("id") == cmd_id:
                cb = cmd.get("callback")
                self.last_executed_id = cmd_id
                if hasattr(self, "accept"):
                    self.accept()
                if callable(cb):
                    cb()
                return True
        return False

    def execute_selected(self) -> bool:
        if not self._filtered_commands:
            return False
        row = self.results_list.currentRow() if hasattr(self.results_list, "currentRow") else 0
        if row < 0 or row >= len(self._filtered_commands):
            row = 0
        cmd = self._filtered_commands[row]
        return self.execute_command(str(cmd.get("id", "")))

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        self.setStyleSheet(
            f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
            f"QLineEdit {{ background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 7px; padding: 8px 12px; font-size: 13px; }}"
            f"QLineEdit:focus {{ border-color: {t['accent']}; }}"
            f"QListWidget {{ background-color: {t['editor_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['divider']}; border-radius: 7px; padding: 4px; outline: none; }}"
            f"QListWidget::item {{ padding: 7px 10px; border-radius: 5px; }}"
            f"QListWidget::item:selected {{ background-color: {t['selection_bg']}; color: {t['selection_text']}; }}"
        )
        self.lbl_count.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px; font-weight: 600;")
        self.lbl_hint.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
