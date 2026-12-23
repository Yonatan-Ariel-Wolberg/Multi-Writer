"""
Multi-Writer — Interactive Searchable Keyboard Shortcut Cheat-Sheet (F1 / Ctrl+?)
======================================================================
Module:       multi_writer.ui.shortcut_cheatsheet
Layer:        Desktop UI
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (typing); multi_writer.core.logging_utils;
              multi_writer.ui.{headless_qt, qt_compat, theme};
              lazy multi_writer.core.i18n & multi_writer.ui.accessibility

Purpose:
    Provides an instant, searchable `ShortcutCheatSheetDialog` (`F1` / `Ctrl+?`)
    documenting Multi-Writer's real keyboard shortcuts (`SHORTCUT_CATALOG`,
    >= 45 entries across 7 structured workflow categories):
      1. File & Project
      2. Navigation & Focus
      3. Writing & Formatting
      4. Code, Math & Symbols
      5. Data, SQL & Notebooks
      6. Collaboration, Git & Review
      7. Export, Print & Security

Key Invariants & Design Notes:
    - 100% offline, MIT, zero external network dependencies, zero GPL imports.
    - Dual-mode compatible with real PySide6 `QTableWidget` and clean headless
      table stubs for offscreen/CI unit testing.
    - Full 3-theme parity (`light`, `dark`, `sepia`) and live 6-locale
      compatibility via `retranslate_widget_tree`.
    - Zero silent `except ...: pass` handlers anywhere in this module.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from .headless_qt import (
    QT_AVAILABLE,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    Qt,
    _BaseHeadlessWidget,
)
from .qt_compat import QtWidgets
from .theme import get_theme_tokens, normalize_theme_mode

_logger = get_logger("ui.shortcut_cheatsheet")

if QT_AVAILABLE and QtWidgets is not None:
    _QTableWidget = QtWidgets.QTableWidget
    _QTableWidgetItem = QtWidgets.QTableWidgetItem
    _QHeaderView = getattr(QtWidgets, "QHeaderView", None)
    _QAbstractItemView = getattr(QtWidgets, "QAbstractItemView", None)
else:
    class _HeadlessTableItem:
        """Minimal headless stand-in for `QTableWidgetItem`."""

        def __init__(self, text: str = "") -> None:
            self._text = str(text)
            self._flags: int = 0
            self._data: Dict[Any, Any] = {}

        def text(self) -> str:
            return self._text

        def setText(self, text: str) -> None:
            self._text = str(text)

        def setFlags(self, flags: Any) -> None:
            self._flags = int(flags) if isinstance(flags, int) else 0

        def flags(self) -> int:
            return self._flags

        def setData(self, role: Any, val: Any) -> None:
            self._data[role] = val

        def data(self, role: Any) -> Any:
            return self._data.get(role)

    class _HeadlessHeader:
        def setStretchLastSection(self, *_a: Any) -> None:
            self._stretch = True

        def setVisible(self, *_a: Any) -> None:
            self._visible = False

        def setSectionResizeMode(self, *_a: Any) -> None:
            self._resize_mode = _a

    class _HeadlessTableWidget(_BaseHeadlessWidget):
        """Minimal headless stand-in for `QTableWidget` used when Qt is absent."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self._rows: int = 0
            self._cols: int = 0
            self._headers: List[str] = []
            self._cells: Dict[Tuple[int, int], _HeadlessTableItem] = {}
            self._spans: List[Tuple[int, int, int, int]] = []
            self._v_header = _HeadlessHeader()
            self._h_header = _HeadlessHeader()

        def setColumnCount(self, cols: int) -> None:
            self._cols = int(cols)

        def columnCount(self) -> int:
            return self._cols

        def setRowCount(self, rows: int) -> None:
            self._rows = int(rows)

        def rowCount(self) -> int:
            return self._rows

        def setHorizontalHeaderLabels(self, labels: Sequence[str]) -> None:
            self._headers = [str(lbl) for lbl in labels]

        def setItem(self, row: int, col: int, item: _HeadlessTableItem) -> None:
            self._cells[(int(row), int(col))] = item

        def item(self, row: int, col: int) -> Optional[_HeadlessTableItem]:
            return self._cells.get((int(row), int(col)))

        def clearContents(self) -> None:
            self._cells.clear()
            self._spans.clear()

        def clearSpans(self) -> None:
            self._spans.clear()

        def setSpan(self, row: int, col: int, row_span: int, col_span: int) -> None:
            self._spans.append((int(row), int(col), int(row_span), int(col_span)))

        def setAlternatingRowColors(self, val: bool) -> None:
            self._alternating = bool(val)

        def setEditTriggers(self, *_a: Any) -> None:
            self._edit_triggers = _a

        def setSelectionBehavior(self, *_a: Any) -> None:
            self._selection_behavior = _a

        def setShowGrid(self, val: bool) -> None:
            self._show_grid = bool(val)

        def verticalHeader(self) -> _HeadlessHeader:
            return self._v_header

        def horizontalHeader(self) -> _HeadlessHeader:
            return self._h_header

    _QTableWidget = _HeadlessTableWidget
    _QTableWidgetItem = _HeadlessTableItem
    _QHeaderView = None
    _QAbstractItemView = None


SHORTCUT_CATEGORIES: Tuple[str, ...] = (
    "File & Project",
    "Navigation & Focus",
    "Writing & Formatting",
    "Code, Math & Symbols",
    "Data, SQL & Notebooks",
    "Collaboration, Git & Review",
    "Export, Print & Security",
)


def _entry(
    category: str,
    shortcut: str,
    action: str,
    description: str,
    keywords: str = "",
) -> Dict[str, str]:
    return {
        "category": category,
        "shortcut": shortcut,
        "action": action,
        "description": description,
        "keywords": keywords,
    }


SHORTCUT_CATALOG: Tuple[Dict[str, str], ...] = (
    # 1. File & Project (8)
    _entry("File & Project", "Ctrl+N", "New Project", "Create a new manuscript project directory", "new create start"),
    _entry("File & Project", "Ctrl+Shift+N", "Template Library", "Open the 35+ cross-editor Document, Table & Figure Template Gallery", "template gallery thesis journal"),
    _entry("File & Project", "Ctrl+O", "Open Project", "Open an existing Multi-Writer project folder", "open load folder"),
    _entry("File & Project", "Ctrl+S", "Save Project", "Non-blocking atomic save of manuscripts, datasets, references & plots", "save persist disk"),
    _entry("File & Project", "Ctrl+Shift+S", "Take Document Snapshot", "Capture an immutable version snapshot of the active document", "snapshot version backup"),
    _entry("File & Project", "Ctrl+Shift+W", "Quick-Start Welcome Hub", "Open the Welcome Hub for focus presets, starter templates & recent projects", "welcome hub startup preset"),
    _entry("File & Project", "Ctrl+Alt+N", "New Binder Section", "Add a new document section to the active Project Binder", "binder section chapter add"),
    _entry("File & Project", "Ctrl+Q", "Quit Multi-Writer", "Gracefully shut down kernels, flush saves & exit Multi-Writer", "quit exit close"),
    # 2. Navigation & Focus (13)
    _entry("Navigation & Focus", "Ctrl+K", "Universal Command Palette", "Fuzzy-search every command, studio tab, heading & Binder document", "palette command search jump"),
    _entry("Navigation & Focus", "F1 / Ctrl+?", "Keyboard Shortcut Cheat-Sheet", "Open this searchable reference of Multi-Writer keyboard shortcuts", "help shortcuts keybindings"),
    _entry("Navigation & Focus", "Ctrl+1", "Write Workspace", "Focus the Write studio (Markdown, LaTeX, Word DOCX, Scrivenings)", "workspace write markdown latex"),
    _entry("Navigation & Focus", "Ctrl+2", "Plan Workspace", "Focus the Plan studio (Corkboard, Outliner, Timeline, Characters)", "workspace plan corkboard outline"),
    _entry("Navigation & Focus", "Ctrl+3", "References Workspace", "Focus the Zotero / Mendeley / BibTeX Reference Library", "workspace cite references bibtex"),
    _entry("Navigation & Focus", "Ctrl+4", "Data Studio Workspace", "Focus Data Studio spreadsheets, statistics, ETL & plots", "workspace data spreadsheets"),
    _entry("Navigation & Focus", "Ctrl+5", "Diff Viewer Workspace", "Focus Visual Diff & Version History comparison", "workspace review diff compare"),
    _entry("Navigation & Focus", "Ctrl+B", "Toggle Project Binder", "Show or hide the left Project Binder sidebar", "binder sidebar toggle"),
    _entry("Navigation & Focus", "Ctrl+Shift+I", "Toggle Right Inspector", "Show or hide Inspector, Context, AI Assistant & Asset Shelf docks", "inspector dock right panel"),
    _entry("Navigation & Focus", "Ctrl+\\", "Split Editor Side-by-Side", "Open or close the synchronized Dual Split Editor pane", "split dual side-by-side"),
    _entry("Navigation & Focus", "F11", "Distraction-Free Focus Mode", "Toggle fullscreen distraction-free writing mode", "focus zen fullscreen"),
    _entry("Navigation & Focus", "Ctrl+Shift+M", "Toggle Minimalist Chrome", "Switch between Minimalist Chrome and Full Studio Toolbar", "minimalist chrome toolbar"),
    _entry("Navigation & Focus", "Ctrl+Shift+Y", "Typewriter Scrolling", "Keep the active writing line centered vertically in the editor", "typewriter center scroll"),
    _entry("Navigation & Focus", "Ctrl+Shift+T", "Toggle Dark / Light Theme", "Switch between Warm Paper Light and Midnight Slate Dark themes", "theme dark light sepia appearance"),
    _entry("Navigation & Focus", "Ctrl+= / Ctrl+- / Ctrl+0", "Editor Zoom In / Out / Reset", "Adjust editor typography magnification or reset to 100%", "zoom font size magnification"),
    # 3. Writing & Formatting (9)
    _entry("Writing & Formatting", "Ctrl+Z", "Undo", "Undo the last text edit in the active editor", "undo revert edit"),
    _entry("Writing & Formatting", "Ctrl+Y", "Redo", "Redo the previously undone text edit", "redo repeat edit"),
    _entry("Writing & Formatting", "Ctrl+X / Ctrl+C / Ctrl+V", "Cut / Copy / Paste", "Standard clipboard operations in the active editor", "clipboard cut copy paste"),
    _entry("Writing & Formatting", "Ctrl+A", "Select All", "Select the full text of the active editor document", "select all text"),
    _entry("Writing & Formatting", "Ctrl+F", "Inline Find", "Open the non-blocking inline Find bar inside the active editor", "find search inline"),
    _entry("Writing & Formatting", "Ctrl+H", "Inline Find & Replace", "Open inline Find & Replace with case-sensitivity & LaTeX-safe replacement", "replace find substitute"),
    _entry("Writing & Formatting", "Ctrl+Shift+F", "Project-Wide Search & Replace", "Search and replace across all documents in the Project Binder", "project search global find"),
    _entry("Writing & Formatting", "Ctrl+Alt+B / Ctrl+I / Ctrl+U", "Bold / Italic / Underline", "Apply rich formatting in Markdown, LaTeX, or Word (DOCX) editors", "format bold italic underline"),
    _entry("Writing & Formatting", "Ctrl+Shift+C", "Insert Citation Picker", "Search BibTeX library and insert [@key] or \\parencite{key}", "citation cite bibtex reference"),
    # 4. Code, Math & Symbols (6)
    _entry("Code, Math & Symbols", "Ctrl+`", "Inline Code", "Wrap selected text in inline monospace code formatting", "inline code backtick monospace"),
    _entry("Code, Math & Symbols", "Ctrl+Shift+`", "Fenced Code Block", "Insert a syntax-labeled fenced code block in Markdown or LaTeX", "code block snippet listing"),
    _entry("Code, Math & Symbols", "Ctrl+Alt+M", "Display Math Equation", "Insert a display math block ($$...$$ or equation environment)", "math equation latex formula"),
    _entry("Code, Math & Symbols", "Ctrl+Alt+S", "Insert Special Symbol", "Open the Greek, mathematical, and typographic symbol picker", "symbol greek unicode math"),
    _entry("Code, Math & Symbols", "Ctrl+Alt+P", "Insert Page Numbering Break", "Insert Roman, Arabic, or unnumbered section page break directive", "page numbering roman arabic frontmatter"),
    _entry("Code, Math & Symbols", "Ctrl+Alt+D", "Insert Smart Diagram (SVG)", "Generate a pure-MIT vector Smart Diagram (chevron, cycle, venn, matrix)", "smart diagram svg figure vector"),
    # 5. Data, SQL & Notebooks (6)
    _entry("Data, SQL & Notebooks", "Shift+Enter", "Run Notebook Cell", "Execute the active Python, R, or SQL cell in Notebook Studio", "notebook run execute cell python r"),
    _entry("Data, SQL & Notebooks", "Alt+Enter", "Run Cell & Insert Below", "Execute the active notebook cell and append a new cell below", "notebook insert cell below"),
    _entry("Data, SQL & Notebooks", "Ctrl+Shift+Enter", "Run All Notebook Cells", "Execute every cell in Notebook Studio sequentially top to bottom", "notebook run all cells"),
    _entry("Data, SQL & Notebooks", "Ctrl+Enter", "Execute Offline SQL Query", "Run the active SQLite query in Offline SQL Studio", "sql sqlite query execute database"),
    _entry("Data, SQL & Notebooks", "F9", "Toggle Notebook Breakpoint", "Set or clear a line breakpoint in the interactive bdb Notebook Debugger", "debugger breakpoint step bdb"),
    _entry("Data, SQL & Notebooks", "Ctrl+Alt+T", "Complex Table Builder", "Launch the visual merged-cell booktabs / Markdown table builder", "table builder colspan rowspan booktabs"),
    # 6. Collaboration, Git & Review (6)
    _entry("Collaboration, Git & Review", "Ctrl+Alt+G", "Open Local Git Panel", "Stage, diff, branch, and commit locally without cloud accounts", "git commit branch diff local"),
    _entry("Collaboration, Git & Review", "Ctrl+Alt+L", "Encrypted LAN Peer Sync", "Start or join an offline AES-encrypted local-network peer sync", "lan sync encrypted peer offline"),
    _entry("Collaboration, Git & Review", "Ctrl+Alt+C", "Margin Comments & Track Changes", "Review inline margin annotations and author tracked changes", "comments review track changes margin"),
    _entry("Collaboration, Git & Review", "Ctrl+Alt+R", "Readability & Style Linter", "Run Hemingway / Vale readability and passive-voice audit", "readability style linter passive vale"),
    _entry("Collaboration, Git & Review", "F7", "Offline Grammar Check", "Run the built-in pure-MIT offline grammar and dialect checker", "grammar spell check british american"),
    _entry("Collaboration, Git & Review", "Ctrl+Alt+A", "Terminology & Acronym Audit", "Verify cross-chapter acronym definitions, spelling & label parity", "terminology acronym audit consistency"),
    # 7. Export, Print & Security (6)
    _entry("Export, Print & Security", "Ctrl+Shift+E", "Compile & Dual-Engine Export", "Compile manuscript to PDF, native Word (.docx), EPUB, or Slides", "compile export pdf docx epub slides"),
    _entry("Export, Print & Security", "Ctrl+P", "Print / Print Preview", "Print the compiled manuscript or active document view", "print preview paper"),
    _entry("Export, Print & Security", "Ctrl+Alt+F", "PDF/A-2b & Print Preflight", "Run archival PDF/A-2b conversion, visual preflight & cover spine calc", "pdfa preflight archival print spine"),
    _entry("Export, Print & Security", "Ctrl+Alt+V", "Encrypted Project Vault", "Lock or unlock an AES-256-GCM / PBKDF2 .mwvault portable archive", "vault encrypt decrypt aes256 mwvault"),
    _entry("Export, Print & Security", "Ctrl+Shift+P", "Privacy & Secret Pre-Flight Scan", "Scan manuscripts for PHI, SA IDs, EGA accessions, paths & API tokens", "privacy phi popia secret redaction scan"),
    _entry("Export, Print & Security", "Ctrl+Shift+L", "Switch UI Language / RTL", "Switch live between EN, ES, FR, DE, AR (RTL) & HE (RTL) locales", "i18n language locale rtl arabic hebrew"),
)


def filter_shortcuts(
    query: str = "",
    *,
    category: Optional[str] = None,
    catalog: Optional[Sequence[Dict[str, str]]] = None,
) -> List[Dict[str, str]]:
    """Filter keyboard shortcuts by case-insensitive multi-token query and optional category."""
    source = SHORTCUT_CATALOG if catalog is None else catalog
    cat_filter = str(category or "").strip()
    if cat_filter.lower() in ("", "all", "all categories"):
        cat_filter = ""

    tokens = [tok for tok in str(query or "").strip().lower().split() if tok]
    matched: List[Dict[str, str]] = []
    for item in source:
        if cat_filter and item.get("category", "") != cat_filter:
            continue
        if not tokens:
            matched.append(dict(item))
            continue
        haystack = " ".join(
            (
                str(item.get("category", "")),
                str(item.get("shortcut", "")),
                str(item.get("action", "")),
                str(item.get("description", "")),
                str(item.get("keywords", "")),
            )
        ).lower()
        if all(tok in haystack for tok in tokens):
            matched.append(dict(item))
    return matched


class ShortcutCheatSheetDialog(QDialog):
    """Searchable Keyboard Shortcut Cheat-Sheet dialog (F1 / Ctrl+?) with grouped table view."""

    def __init__(
        self,
        *,
        catalog: Optional[Sequence[Dict[str, str]]] = None,
        initial_query: str = "",
        dark: bool = False,
        mode: Optional[str] = None,
        locale: Optional[str] = None,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self._catalog: Tuple[Dict[str, str], ...] = tuple(
            dict(e) for e in (SHORTCUT_CATALOG if catalog is None else catalog)
        )
        self._theme_mode: str = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme: bool = self._theme_mode == "dark"
        self._locale: str = str(locale or "en").strip().lower() or "en"
        self.filtered_entries: List[Dict[str, str]] = list(self._catalog)
        self.group_header_rows: List[int] = []

        self.setObjectName("ShortcutCheatSheetDialog")
        self.setWindowTitle("Keyboard Shortcut Cheat-Sheet — Multi-Writer (F1 / Ctrl+?)")
        self.resize(780, 560)

        self._init_ui()
        self.apply_theme(dark=self._is_dark_theme, mode=self._theme_mode)
        if initial_query:
            self.search_input.setText(str(initial_query))
        else:
            self.filter_shortcuts("")
        if self._locale and self._locale != "en":
            self.retranslate_ui(self._locale)
        self._apply_accessibility()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        header_row = QHBoxLayout()
        header_row.setSpacing(8)
        self.lbl_title = QLabel("Keyboard Shortcuts", self)
        self.lbl_title.setObjectName("ShortcutSheetTitle")
        self.lbl_count = QLabel("", self)
        self.lbl_count.setObjectName("ShortcutCountLabel")
        header_row.addWidget(self.lbl_title, 1)
        header_row.addWidget(self.lbl_count)
        root.addLayout(header_row)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)

        self.search_input = QLineEdit(self)
        self.search_input.setObjectName("ShortcutSearchInput")
        self.search_input.setPlaceholderText("Search shortcuts by action, key (e.g. Ctrl+K, F11, SQL, Git)...")
        if hasattr(self.search_input, "setClearButtonEnabled"):
            self.search_input.setClearButtonEnabled(True)
        self.search_input.setToolTip("Type any keyword or keystroke to filter shortcuts live")
        self.search_input.textChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self.search_input, 1)

        self.category_combo = QComboBox(self)
        self.category_combo.setObjectName("ShortcutCategoryCombo")
        self.category_combo.setToolTip("Filter shortcuts by workflow category")
        self.category_combo.addItem("All Categories", "")
        for cat in SHORTCUT_CATEGORIES:
            self.category_combo.addItem(cat, cat)
        self.category_combo.currentIndexChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self.category_combo)
        root.addLayout(filter_row)

        self.table = _QTableWidget(self)
        self.table.setObjectName("ShortcutCheatSheetTable")
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(["Shortcut", "Action", "Description"])
        self.table.setAlternatingRowColors(True)
        if _QAbstractItemView is not None:
            edit_trig = getattr(_QAbstractItemView, "EditTrigger", None)
            no_edit = getattr(edit_trig, "NoEditTriggers", None)
            if no_edit is not None:
                self.table.setEditTriggers(no_edit)
            sel_beh = getattr(_QAbstractItemView, "SelectionBehavior", None)
            sel_rows = getattr(sel_beh, "SelectRows", None)
            if sel_rows is not None:
                self.table.setSelectionBehavior(sel_rows)
        vh = self.table.verticalHeader()
        if vh is not None and hasattr(vh, "setVisible"):
            vh.setVisible(False)
        hh = self.table.horizontalHeader()
        if hh is not None:
            if hasattr(hh, "setStretchLastSection"):
                hh.setStretchLastSection(True)
            if _QHeaderView is not None and hasattr(hh, "setSectionResizeMode"):
                rm = getattr(_QHeaderView, "ResizeMode", None)
                resize_contents = getattr(rm, "ResizeToContents", None)
                if resize_contents is not None:
                    hh.setSectionResizeMode(0, resize_contents)
                    hh.setSectionResizeMode(1, resize_contents)
        root.addWidget(self.table, 1)

        footer_row = QHBoxLayout()
        self.lbl_tip = QLabel(
            "Tip: Press Ctrl+K anytime to fuzzy-search every command and studio tab even in compact Focus Presets.",
            self,
        )
        self.lbl_tip.setObjectName("ShortcutTipLabel")
        footer_row.addWidget(self.lbl_tip, 1)

        self.btn_close = QPushButton("Close", self)
        self.btn_close.setObjectName("ShortcutCloseBtn")
        self.btn_close.setProperty("variant", "primary")
        self.btn_close.clicked.connect(lambda _checked=False: self.accept())
        footer_row.addWidget(self.btn_close)
        root.addLayout(footer_row)

    def _on_filter_changed(self, *_args: Any) -> None:
        query = self.search_input.text()
        cat = str(self.category_combo.currentData() or "")
        self.filter_shortcuts(query, category=cat)

    def filter_shortcuts(self, query: str = "", *, category: Optional[str] = None) -> List[Dict[str, str]]:
        """Filter the shortcut catalog and rebuild the grouped table view instantaneously."""
        active_cat = category if category is not None else str(self.category_combo.currentData() or "")
        matched = filter_shortcuts(query, category=active_cat, catalog=self._catalog)
        self.filtered_entries = matched
        self._populate_grouped_table(matched)

        total = len(self._catalog)
        shown = len(matched)
        if shown == total:
            self.lbl_count.setText(f"{total} shortcuts · {len(SHORTCUT_CATEGORIES)} categories")
        else:
            self.lbl_count.setText(f"{shown} of {total} shortcuts")
        return list(matched)

    def _populate_grouped_table(self, entries: Sequence[Dict[str, str]]) -> None:
        self.table.clearContents()
        if hasattr(self.table, "clearSpans"):
            self.table.clearSpans()
        self.group_header_rows = []

        # Preserve canonical category ordering
        ordered_groups: List[Tuple[str, List[Dict[str, str]]]] = []
        by_cat: Dict[str, List[Dict[str, str]]] = {}
        for item in entries:
            by_cat.setdefault(item.get("category", "General"), []).append(item)

        seen_cats = set()
        for cat in SHORTCUT_CATEGORIES:
            if cat in by_cat:
                ordered_groups.append((cat, by_cat[cat]))
                seen_cats.add(cat)
        for cat, items in by_cat.items():
            if cat not in seen_cats:
                ordered_groups.append((cat, items))

        total_rows = sum(1 + len(items) for _cat, items in ordered_groups)
        self.table.setRowCount(total_rows)

        row_idx = 0
        for cat, items in ordered_groups:
            header_item = _QTableWidgetItem(f"{cat} ({len(items)})")
            header_item.setData(Qt.ItemDataRole.UserRole, f"group:{cat}")
            self.table.setItem(row_idx, 0, header_item)
            self.table.setItem(row_idx, 1, _QTableWidgetItem(""))
            self.table.setItem(row_idx, 2, _QTableWidgetItem(""))
            if hasattr(self.table, "setSpan"):
                self.table.setSpan(row_idx, 0, 1, 3)
            self.group_header_rows.append(row_idx)
            row_idx += 1

            for item in items:
                sc_item = _QTableWidgetItem(item.get("shortcut", ""))
                act_item = _QTableWidgetItem(item.get("action", ""))
                desc_item = _QTableWidgetItem(item.get("description", ""))
                self.table.setItem(row_idx, 0, sc_item)
                self.table.setItem(row_idx, 1, act_item)
                self.table.setItem(row_idx, 2, desc_item)
                row_idx += 1

    def apply_theme(self, dark: Optional[bool] = None, mode: Optional[str] = None) -> str:
        """Apply Light (Warm Paper), Dark (Midnight Slate), or Book Sepia stylesheet."""
        resolved_dark = self._is_dark_theme if dark is None else bool(dark)
        self._theme_mode = normalize_theme_mode(mode=mode, dark=resolved_dark)
        self._is_dark_theme = self._theme_mode == "dark"
        t = get_theme_tokens(dark=self._is_dark_theme, mode=self._theme_mode)
        focus_ring = t["accent_hover"] if self._is_dark_theme else t["accent"]

        self.setStyleSheet(
            f"QDialog#ShortcutCheatSheetDialog {{ background-color: {t['surface']}; color: {t['text']}; }}\n"
            f"QLabel#ShortcutSheetTitle {{ font-size: 16px; font-weight: 700; color: {t['text']}; }}\n"
            f"QLabel#ShortcutCountLabel, QLabel#ShortcutTipLabel {{ font-size: 11px; color: {t['text_muted']}; }}\n"
            f"QLineEdit#ShortcutSearchInput, QComboBox#ShortcutCategoryCombo {{ "
            f"background-color: {t['input_bg']}; color: {t['text']}; border: 1px solid {t['border']}; "
            f"border-radius: 6px; padding: 6px 10px; }}\n"
            f"QLineEdit#ShortcutSearchInput:focus, QComboBox#ShortcutCategoryCombo:focus {{ "
            f"border: 2px solid {focus_ring}; }}\n"
            f"QTableWidget#ShortcutCheatSheetTable {{ background-color: {t['editor_bg']}; "
            f"alternate-background-color: {t['surface_alt']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 6px; gridline-color: {t['divider']}; }}\n"
        )
        return self._theme_mode

    def retranslate_ui(self, locale: Optional[str] = None) -> Dict[str, Any]:
        """Retranslate dialog controls cleanly via `multi_writer.core.i18n.retranslate_widget_tree`."""
        try:
            from ..core.i18n import get_locale, retranslate_widget_tree

            target = str(locale or get_locale() or "en").strip().lower()
            self._locale = target
            return retranslate_widget_tree(self, target)
        except Exception as exc:
            log_suppressed(_logger, "Failed retranslating ShortcutCheatSheetDialog", exc)
            return {"locale": self._locale, "total_updated": 0}

    def _apply_accessibility(self) -> None:
        try:
            from .accessibility import apply_accessibility_metadata

            apply_accessibility_metadata(self)
        except Exception as exc:
            log_suppressed(_logger, "Failed applying accessibility metadata to ShortcutCheatSheetDialog", exc)


__all__ = [
    "SHORTCUT_CATEGORIES",
    "SHORTCUT_CATALOG",
    "filter_shortcuts",
    "ShortcutCheatSheetDialog",
]
