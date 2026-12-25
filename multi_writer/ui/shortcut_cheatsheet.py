"""
Multi-Writer — Studio Shell: 3-Tab ScribeMind AI Help, Cookbook & Shortcuts (F1)
==============================================================================
Module:       multi_writer.ui.shortcut_cheatsheet
Layer:        Desktop UI — AI-Powered Help Assistant, Prompt Cookbook & Shortcuts
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`re`, `typing`); `multi_writer.core.logging_utils`,
              `multi_writer.ui.{headless_qt,qt_compat,theme}`; lazy
              `multi_writer.ai.skills`, `i18n` & `accessibility`

Purpose:
    Provides an instant 3-tab `ShortcutCheatSheetDialog` (`F1` / `Ctrl+?`)
    without requiring any edits to `main_window.py`:
      - Tab 1: Ask ScribeMind Help — offline Suite A (App Mastery) help assistant
        with 6 Quick-Help chips, routed skills, step-by-step guidance, and
        recommended module/shortcut hints.
      - Tab 2: Prompt Cookbook (Suites A–K, 33 curated prompts) & Dynamic
        Prompt Constructor (Goal x Scope x Tone x Output + constraints).
      - Tab 3: Searchable Keyboard Shortcut Cheat-Sheet (all 7 categories,
        50+ live studio shortcuts).

Security & Rootless Invariants:
    - Strictly offline, MIT, zero network calls, LGPLv3 `PySide6`-first with
      clean headless stubs and explicit error logging everywhere (zero
      silent exception swallowing).

Key Exports:
    - `SHORTCUT_CATEGORIES`, `SHORTCUT_CATALOG`, `filter_shortcuts`,
      `QUICK_HELP_CHIPS`, `PROMPT_COOKBOOK_CATALOG`, `PROMPT_BUILDER_GOALS`,
      `PROMPT_BUILDER_SCOPES`, `PROMPT_BUILDER_TONES`,
      `PROMPT_BUILDER_OUTPUTS`, `filter_prompt_cookbook`,
      `build_dynamic_prompt`, `run_localmuse_help_query`,
      `ShortcutCheatSheetDialog`
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from .headless_qt import (
    QT_AVAILABLE,
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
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
            self._current_row: int = -1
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

        def currentRow(self) -> int:
            return self._current_row

        def selectRow(self, row: int) -> None:
            if 0 <= int(row) < self._rows:
                self._current_row = int(row)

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
    # 2. Navigation & Focus (15)
    _entry("Navigation & Focus", "Ctrl+K", "Universal Command Palette", "Fuzzy-search every command, studio tab, heading & Binder document", "palette command search jump"),
    _entry("Navigation & Focus", "F1 / Ctrl+?", "ScribeMind AI Help & Shortcuts", "Open the 3-tab ScribeMind Help, Prompt Cookbook & Shortcuts modal", "help shortcuts keybindings localmuse cookbook"),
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
    _entry("Code, Math & Symbols", "Ctrl+Alt+S", "Insert Special Symbol", "Open the 14-category, 509-symbol Greek, math & Hebrew picker", "symbol greek unicode math hebrew"),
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
    _entry("Export, Print & Security", "Ctrl+Shift+P", "Privacy & Secret Pre-Flight Scan", "Scan manuscripts for PHI, SA IDs, personal paths & API tokens", "privacy phi popia secret redaction scan"),
    _entry("Export, Print & Security", "Ctrl+Shift+L", "Switch UI Language / RTL", "Switch live between EN, ES, FR, DE, AR (RTL) & HE (RTL) locales", "i18n language locale rtl arabic hebrew"),
)


# ---------------------------------------------------------------------------
# Tab 1: Ask ScribeMind Help (Suite A App Mastery + Offline Knowledge Router)
# ---------------------------------------------------------------------------

QUICK_HELP_CHIPS: Tuple[Dict[str, str], ...] = (
    {
        "id": "equations_lof_lot",
        "label": "Insert equation & LOF/LOT",
        "question": "How do I insert equations, booktabs tables, and LOF/LOT short captions?",
    },
    {
        "id": "hebrew_ktav_rashi",
        "label": "Use Cursive Hebrew Ktav / Rashi",
        "question": "How do I write with Cursive Hebrew Ktav (Gveret Levin), Solitreo, or Noto Rashi Hebrew?",
    },
    {
        "id": "export_docx_pdf",
        "label": "Export Word / PDF / Overleaf",
        "question": "How do I export my manuscript to Word (.docx), PDF, Overleaf LaTeX, or Slides?",
    },
    {
        "id": "ciphergate_popia",
        "label": "Password-lock & POPIA Scan",
        "question": "How do I password-lock my project with KeystoneLock and run a SentinelScan POPIA privacy check?",
    },
    {
        "id": "local_ai_setup",
        "label": "Set up Local AI (q8_0)",
        "question": "How do I configure local offline AI with mistral.rs or Ollama Turbo-Eco q8_0 on 16 GB RAM?",
    },
    {
        "id": "troubleshoot_errors",
        "label": "Troubleshoot & Recovery",
        "question": "How do I troubleshoot LaTeX compile logs, import mojibake, or crash recovery?",
    },
)


_HELP_TOPICS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "hebrew_fonts",
        "title": "Cursive Hebrew Ktav (Gveret Levin), Solitreo & Noto Rashi Hebrew",
        "keywords": ("hebrew", "ktav", "gveret", "levin", "solitreo", "rashi", "niqqud", "rtl", "font", "symbol", "509"),
        "preferred_skills": ("template_and_style_selector", "workspace_onboarding_coach"),
        "steps": (
            "1. Open the Font Picker in VellumMark, CodexPage, or TeXAtelier and choose `Gveret Levin` (Ashkenazi Cursive *Ktav Yad*), `Solitreo` (Sephardic Cursive), or `Noto Rashi Hebrew` — all 3 are bundled offline under SIL OFL 1.1.",
            "2. For mixed-script paragraphs, use `<span class=\"ktav-hebrew\" dir=\"rtl\">...</span>`, `<span class=\"solitreo-hebrew\" dir=\"rtl\">...</span>`, or `<span class=\"rashi-hebrew\" dir=\"rtl\">...</span>` in Markdown/Word, or `\\ktav{}`, `\\solitreo{}`, `\\rashi{}` in TeXAtelier.",
            "3. Press `Ctrl+Alt+S` to open the unified 14-category, 509-symbol picker (including all 32 Hebrew letters with final Sofit forms and full Niqqud vowel marks).",
            "4. Press `Ctrl+Shift+L` anytime to toggle full RTL UI mirroring for Hebrew (`he`) or Arabic (`ar`).",
        ),
        "modules": (
            {"module": "VellumMark / CodexPage Font Picker", "workspace": "Write", "shortcut": "Ctrl+1"},
            {"module": "Unified Symbol Picker (509 Symbols)", "workspace": "Write", "shortcut": "Ctrl+Alt+S"},
            {"module": "Live RTL Locale Switcher", "workspace": "Window", "shortcut": "Ctrl+Shift+L"},
        ),
    },
    {
        "id": "equations_tables_lof",
        "title": "Equations, Complex Tables & LOF/LOT Short Captions",
        "keywords": ("equation", "math", "formula", "omml", "lof", "lot", "caption", "table", "booktabs", "landscape", "pagenum", "diagram", "smartart"),
        "preferred_skills": ("cross_editor_format_troubleshooter", "workspace_onboarding_coach", "equation_notation_and_symbol_auditor"),
        "steps": (
            "1. Press `Ctrl+Alt+M` to insert a display equation (`$$...$$` in VellumMark/CodexPage or `\\begin{equation}...\\end{equation}` in TeXAtelier) — exported natively to OMML in Word and AMS math in LaTeX.",
            "2. Press `Ctrl+Alt+T` for the Visual Complex Table Builder (colspan/rowspan, `\\diagbox`, booktabs `\\toprule`/`\\midrule`/`\\bottomrule`).",
            "3. For concise List of Figures/Tables entries, enter a Short Heading + Full Detailed Caption in Data Studio / Insert Image (`\\caption[Short]{Full}` in LaTeX, `<!-- lof: Short -->` in Markdown, native Word `TC` fields in `.docx`).",
            "4. Use `/landscape`, `/portrait`, or `Ctrl+Alt+P` for per-section Roman/Arabic page numbering and wide landscape tables.",
        ),
        "modules": (
            {"module": "TeXAtelier & VellumMark", "workspace": "Write", "shortcut": "Ctrl+1"},
            {"module": "Complex Table Builder", "workspace": "Data / Write", "shortcut": "Ctrl+Alt+T"},
            {"module": "Smart Diagrams & Schematica", "workspace": "Write", "shortcut": "Ctrl+Alt+D"},
        ),
    },
    {
        "id": "export_compile",
        "title": "Dual-Engine Export: Word (.docx), PDF, Overleaf & Slides (.pptx)",
        "keywords": ("export", "word", "docx", "odt", "pdf", "overleaf", "latex", "compile", "slides", "pptx", "beamer", "epub", "print", "pdfa"),
        "preferred_skills": ("template_and_style_selector", "cross_editor_format_troubleshooter", "folio_docx_and_print_layout_auditor"),
        "steps": (
            "1. Press `Ctrl+Shift+E` to open Dual-Engine Compile & Export for native Word (`.docx`), LibreOffice (`.odt`), LaTeX PDF / Overleaf `.zip`, EPUB3, or PowerPoint (`.pptx`).",
            "2. Press `Ctrl+Shift+N` to pick from 35+ BlueprintShelf journal, thesis, novel, screenplay, and RFC templates that stay synced across VellumMark, CodexPage, and TeXAtelier.",
            "3. Before submission or printing, press `Ctrl+Alt+F` for PDF/A-2b archival preflight and cover spine checks, and `Ctrl+Shift+P` for SentinelScan privacy screening.",
        ),
        "modules": (
            {"module": "Dual-Engine Export & Compiler", "workspace": "Export", "shortcut": "Ctrl+Shift+E"},
            {"module": "Template Library (BlueprintShelf)", "workspace": "File", "shortcut": "Ctrl+Shift+N"},
            {"module": "PDF/A-2b & Print Preflight", "workspace": "Export", "shortcut": "Ctrl+Alt+F"},
        ),
    },
    {
        "id": "security_popia_vault",
        "title": "KeystoneLock Encrypted Vault & SentinelScan POPIA Privacy Audit",
        "keywords": ("password", "lock", "vault", "ciphergate", "encrypt", "aes", "privacy", "popia", "phi", "secret", "shieldscan", "phishing", "redact"),
        "preferred_skills": ("project_health_safety_advisor", "privacy_phi_popia_deid_reviewer"),
        "steps": (
            "1. Press `Ctrl+Alt+V` to open KeystoneLock and lock/unlock your portable `.mwvault` project archive with AES-256-GCM + PBKDF2-SHA256 (zero plaintext passwords stored).",
            "2. Press `Ctrl+Shift+P` to run SentinelScan Pre-Flight Privacy & Secret Scanning offline for South African IDs (Luhn-verified), patient/sample identifiers, personal `/home/` paths, and leaked API keys.",
            "3. All scanning and vault cryptography run 100% locally with zero outbound network requests.",
        ),
        "modules": (
            {"module": "KeystoneLock Encrypted Vault", "workspace": "Security", "shortcut": "Ctrl+Alt+V"},
            {"module": "SentinelScan Privacy Pre-Flight", "workspace": "Security", "shortcut": "Ctrl+Shift+P"},
            {"module": "ScribeMind Suite I Privacy Reviewer", "workspace": "Inspector -> AI", "shortcut": "Ctrl+Shift+I"},
        ),
    },
    {
        "id": "local_ai_runtime",
        "title": "ScribeMind 65-Skill Offline AI (mistral.rs / Ollama Turbo-Eco q8_0)",
        "keywords": ("ai", "localmuse", "ollama", "mistral", "mistral.rs", "llm", "q8_0", "ram", "16gb", "smollm", "phi4", "offline", "skill", "router", "criticmarkup"),
        "preferred_skills": ("offline_runtime_and_ram_tuner", "workspace_onboarding_coach"),
        "steps": (
            "1. Press `Ctrl+Shift+I` and open the ScribeMind AI dock — the 65-Skill Auto-Router (Suites A–K) works immediately in Zero-LLM offline mode (0 MB extra RAM) using deterministic pre-checks.",
            "2. For generative rewrites on 8–16 GB laptops, enable Turbo-Eco `q8_0` KV-cache with loopback-only `mistral.rs` or `Ollama` (`smollm2:1.7b` or `phi4-mini`, `num_ctx=4096`).",
            "3. Click `Apply CriticMarkup` on any suggestion to insert reversible `{--old--}{++new++}` tracked edits with 1-click Undo.",
            "4. Open Tab 2 (`Prompt Cookbook & Builder`) in this dialog for 33 curated Suites A–K prompts and the live Dynamic Prompt Constructor.",
        ),
        "modules": (
            {"module": "ScribeMind 65-Skill AI Dock", "workspace": "Inspector -> AI", "shortcut": "Ctrl+Shift+I"},
            {"module": "Prompt Cookbook & Builder", "workspace": "Help -> Tab 2", "shortcut": "F1"},
            {"module": "Command Palette (AI Actions)", "workspace": "Global", "shortcut": "Ctrl+K"},
        ),
    },
    {
        "id": "troubleshoot_import_recovery",
        "title": "Troubleshooting LaTeX Logs, Import Mojibake & Crash Recovery",
        "keywords": ("troubleshoot", "error", "crash", "recover", "recovery", "broken", "mojibake", "import", "migrate", "scrivener", "git", "diff", "conflict", "carekit", "doctor", "log"),
        "preferred_skills": ("cross_editor_format_troubleshooter", "import_migration_repair_advisor", "project_health_safety_advisor"),
        "steps": (
            "1. For LaTeX compile failures or Overfull `\\hbox` warnings, run ScribeMind's `Cross-Editor Format Troubleshooter` or `TeXAtelier LaTeX Log Troubleshooter` against your `.log` snippet.",
            "2. For garbled UTF-8 mojibake or leftover `.docx`/`.rtf`/`.scriv` markup after importing, run `Import & Migration Repair Advisor` (Suite A).",
            "3. Press `Ctrl+5` (DeltaTrace) to compare rolling SHA-256 snapshots or resolve 3-way merge markers cleanly, and `Ctrl+Shift+S` to snapshot before big edits.",
            "4. Press `Ctrl+K` and search `HealthBeacon Doctor` to verify local toolchains, WAL database integrity, and disk permissions offline.",
        ),
        "modules": (
            {"module": "DeltaTrace Snapshots & Merge", "workspace": "Review", "shortcut": "Ctrl+5"},
            {"module": "Local Git Panel", "workspace": "Review", "shortcut": "Ctrl+Alt+G"},
            {"module": "Command Palette -> HealthBeacon Doctor", "workspace": "Global", "shortcut": "Ctrl+K"},
        ),
    },
    {
        "id": "data_sql_notebooks",
        "title": "Data Studio: CellMatrix, StrataSQL SQL, KernelPad Notebooks & Plots",
        "keywords": ("data", "sql", "sqlite", "spreadsheet", "gridcalc", "formula", "pivot", "chart", "plot", "vectorplot", "notebook", "labbench", "python", "knime", "dataloom", "etl", "csv", "xlsx"),
        "preferred_skills": ("workspace_onboarding_coach", "sql_calc_notebook_copilot"),
        "steps": (
            "1. Press `Ctrl+4` to open Data Studio for CellMatrix spreadsheets (`XLOOKUP`/`SUMIFS`/pivots), read-only StrataSQL SQLite (`Ctrl+Enter`), and publication ChromaPlot charts.",
            "2. In KernelPad Notebook Studio, press `Shift+Enter` to run a cell, `Ctrl+Shift+Enter` to run all cells, and `F9` to toggle interactive `bdb` debugger breakpoints.",
            "3. Push verified tables and vector SVGs straight into VellumMark, TeXAtelier, or CodexPage via the Asset Shelf (`Tabularium`).",
        ),
        "modules": (
            {"module": "Data Studio (CellMatrix / SQL / Plots)", "workspace": "Data", "shortcut": "Ctrl+4"},
            {"module": "Execute Offline SQL Query", "workspace": "Data", "shortcut": "Ctrl+Enter"},
            {"module": "Run Notebook Cell", "workspace": "Data -> KernelPad", "shortcut": "Shift+Enter"},
        ),
    },
    {
        "id": "citations_planning_review",
        "title": "BiblioDesk References, BookSpine Planning & Orthograph Review",
        "keywords": ("cite", "citation", "bibtex", "zotero", "mendeley", "csl", "reference", "binder", "corkboard", "plottr", "arcboard", "snowflake", "fractalplan", "grammar", "style", "readability"),
        "preferred_skills": ("workspace_onboarding_coach", "latex_biblatex_auditor"),
        "steps": (
            "1. Press `Ctrl+3` to manage offline `.bib`/`.ris`/CSL-JSON libraries in BiblioDesk (including Mendeley cleaner & deduplication), and press `Ctrl+Shift+C` inside any editor to insert `[@key]` or `\\parencite{key}`.",
            "2. Press `Ctrl+2` for Plan Studio (BookSpine Corkboard, ThreadLine timeline, SeedOutline 10-step wizard) and `Ctrl+B` to toggle the Project Binder.",
            "3. Press `F7` for offline Grammar & Dialect checks, `Ctrl+Alt+R` for CadenceMeter Readability, and `Ctrl+Alt+A` for Terminology & Acronym parity.",
        ),
        "modules": (
            {"module": "BiblioDesk Reference Library", "workspace": "Cite", "shortcut": "Ctrl+3"},
            {"module": "Plan Studio (Corkboard / ThreadLine)", "workspace": "Plan", "shortcut": "Ctrl+2"},
            {"module": "Grammar & Readability Audits", "workspace": "Review", "shortcut": "F7 / Ctrl+Alt+R"},
        ),
    },
)


def _get_suite_a_skills_offline() -> List[Dict[str, str]]:
    """Fetch Suite A skills lazily from `SkillRegistry` with safe static fallback."""
    try:
        from ..ai.skills import SkillRegistry

        skills = SkillRegistry.list_skills_by_suite("A")
        return [
            {
                "skill_id": s.skill_id,
                "name": s.name,
                "suite": s.suite,
                "description": s.description,
            }
            for s in skills
        ]
    except Exception as exc:
        log_suppressed(_logger, "Falling back to static Suite A help skill metadata", exc)
        return [
            {
                "skill_id": "workspace_onboarding_coach",
                "name": "Workspace Onboarding Coach",
                "suite": "A",
                "description": "Guides projects across VellumMark, CodexPage, TeXAtelier, BookSpine, CellMatrix, BiblioDesk & ScribeMind.",
            },
            {
                "skill_id": "cross_editor_format_troubleshooter",
                "name": "Cross-Editor Format & Multi-Writer Troubleshooter",
                "suite": "A",
                "description": "Diagnoses TeXAtelier LaTeX logs, CodexPage OOXML/PDF parity & cross-module markers.",
            },
            {
                "skill_id": "offline_runtime_and_ram_tuner",
                "name": "Offline Runtime & RAM Tuner",
                "suite": "A",
                "description": "Optimises 16 GB RAM mistral.rs / Ollama Turbo-Eco q8_0 settings and Zero-LLM mode.",
            },
        ]


def run_localmuse_help_query(
    question: str,
    *,
    active_context: str = "",
) -> Dict[str, Any]:
    """
    Offline Suite A (App Mastery) help query router backed by `SkillRegistry`.
    Always returns structured routed skills, concrete step-by-step instructions,
    and recommended module/shortcut hints with linear O(N) runtime.
    """
    clean_q = str(question or "").strip()
    bounded_q = clean_q[:2000]
    low_q = bounded_q.lower()
    tokens = [tok for tok in re.findall(r"[a-z0-9_+#.-]{2,}", low_q)][:80]

    # 1. Score curated help topics deterministically
    best_topic = _HELP_TOPICS[0]
    best_score = -1
    for topic in _HELP_TOPICS:
        score = 0
        for kw in topic["keywords"]:
            if kw in low_q:
                score += 4 if " " in kw else 3
        for tok in tokens:
            if tok in topic["title"].lower():
                score += 1
        if score > best_score:
            best_score = score
            best_topic = topic

    if not clean_q or best_score <= 0:
        best_topic = {
            "id": "getting_started",
            "title": "Multi-Writer Studio Overview & Quick Mastery",
            "preferred_skills": ("workspace_onboarding_coach", "template_and_style_selector", "offline_runtime_and_ram_tuner"),
            "steps": (
                "1. Switch workspaces cleanly via the left rail or shortcuts: `Ctrl+1` Write (VellumMark / TeXAtelier / CodexPage), `Ctrl+2` Plan, `Ctrl+3` BiblioDesk, `Ctrl+4` Data Studio, `Ctrl+5` DeltaTrace.",
                "2. Press `Ctrl+K` anytime to fuzzy-jump to any command, template, heading, or module — even in Minimalist Chrome or Focus Presets.",
                "3. Press `Ctrl+Shift+I` to open the ScribeMind 65-Skill Auto-Router (Suites A–K, 100% offline with 1-click CriticMarkup Apply & Undo).",
                "4. Explore Tab 2 (`Prompt Cookbook & Builder`) for 33 ready-to-run prompts across Suites A–K, or Tab 3 (`Keyboard Shortcuts`) for all 50+ shortcuts.",
            ),
            "modules": (
                {"module": "Universal Command Palette", "workspace": "Global", "shortcut": "Ctrl+K"},
                {"module": "Write Workspace (VellumMark / Typeset / Folio)", "workspace": "Write", "shortcut": "Ctrl+1"},
                {"module": "ScribeMind 65-Skill AI Dock", "workspace": "Inspector -> AI", "shortcut": "Ctrl+Shift+I"},
            ),
        }

    # 2. Route real skills via SkillRegistry, prioritizing Suite A App Mastery
    routed_skills: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    suite_a_map = {s["skill_id"]: s for s in _get_suite_a_skills_offline()}

    try:
        from ..ai.skills import SkillRegistry

        raw_routed = SkillRegistry.route_relevant_skills(
            bounded_q or "workspace onboarding getting started",
            str(active_context or "")[:4000],
            top_k=5,
        )
        # Ensure at least one Suite A skill leads or joins the top-3
        for pref_id in best_topic.get("preferred_skills", ()):
            if pref_id in suite_a_map and pref_id not in seen_ids:
                meta = suite_a_map[pref_id]
                routed_skills.append(
                    {
                        "skill_id": meta["skill_id"],
                        "name": meta["name"],
                        "suite": "A",
                        "description": meta["description"],
                        "score": 10.0,
                    }
                )
                seen_ids.add(pref_id)
                break
        for row in raw_routed:
            sk = row.get("skill")
            sid = str(row.get("skill_id") or (sk.skill_id if sk is not None else ""))
            if not sid or sid in seen_ids:
                continue
            routed_skills.append(
                {
                    "skill_id": sid,
                    "name": str(row.get("name") or (sk.name if sk is not None else sid)),
                    "suite": str(row.get("suite") or (sk.suite if sk is not None else "A")),
                    "description": str(sk.description if sk is not None else row.get("reason", "")),
                    "score": float(row.get("score", 1.0)),
                }
            )
            seen_ids.add(sid)
            if len(routed_skills) >= 3:
                break
    except Exception as exc:
        log_suppressed(_logger, "SkillRegistry.route_relevant_skills fallback in help query", exc)

    for pref_id in best_topic.get("preferred_skills", ()):
        if len(routed_skills) >= 3:
            break
        if pref_id in suite_a_map and pref_id not in seen_ids:
            meta = suite_a_map[pref_id]
            routed_skills.append(
                {
                    "skill_id": meta["skill_id"],
                    "name": meta["name"],
                    "suite": "A",
                    "description": meta["description"],
                    "score": 5.0,
                }
            )
            seen_ids.add(pref_id)

    if not routed_skills:
        first_a = next(iter(suite_a_map.values()))
        routed_skills.append(
            {
                "skill_id": first_a["skill_id"],
                "name": first_a["name"],
                "suite": "A",
                "description": first_a["description"],
                "score": 1.0,
            }
        )

    # 3. Also surface matching keyboard shortcuts for instant muscle memory
    shortcut_hits = filter_shortcuts(bounded_q) if bounded_q else []
    shortcuts_out: List[str] = []
    for mod in best_topic["modules"]:
        sc = str(mod.get("shortcut", "")).strip()
        if sc and sc not in shortcuts_out:
            shortcuts_out.append(sc)
    for hit in shortcut_hits[:3]:
        label = f"{hit['shortcut']} — {hit['action']}"
        if label not in shortcuts_out:
            shortcuts_out.append(label)

    skill_line = " · ".join(f"[Suite {s['suite']}] {s['name']}" for s in routed_skills[:3])
    module_lines = "\n".join(
        f"  • {m['module']} ({m['workspace']}) — Shortcut: {m['shortcut']}"
        for m in best_topic["modules"]
    )
    steps_block = "\n".join(best_topic["steps"])
    formatted_text = (
        f"{best_topic['title']}\n"
        f"Routed ScribeMind Skills: {skill_line}\n\n"
        f"Step-by-Step Guidance:\n{steps_block}\n\n"
        f"Recommended Modules & Shortcuts:\n{module_lines}"
    )

    return {
        "ok": True,
        "question": clean_q,
        "topic_id": best_topic["id"],
        "topic_title": best_topic["title"],
        "routed_skills": routed_skills[:3],
        "steps": list(best_topic["steps"]),
        "recommended_modules": [dict(m) for m in best_topic["modules"]],
        "shortcuts": shortcuts_out,
        "formatted_text": formatted_text,
    }


# ---------------------------------------------------------------------------
# Tab 2: 1-Click Prompt Cookbook (Suites A–K, 33 Curated Prompts) & Builder
# ---------------------------------------------------------------------------

COOKBOOK_SUITES: Tuple[Tuple[str, str], ...] = (
    ("A", "Suite A — App Mastery & Runtime"),
    ("B", "Suite B — Architecture & Coherence"),
    ("C", "Suite C — Academic Prose & Humanizer"),
    ("D", "Suite D — Math, Stats & Empirical"),
    ("E", "Suite E — Data, SQL & Visualisation"),
    ("F", "Suite F — Literature & Citations"),
    ("G", "Suite G — LaTeX, OOXML & Print QA"),
    ("H", "Suite H — Peer Review & Viva"),
    ("I", "Suite I — Privacy, POPIA & Merge"),
    ("J", "Suite J — Fiction & Screenplay Craft"),
    ("K", "Suite K — Domain-Specialist Coaches"),
)


def _cb(
    pid: str,
    suite: str,
    slash: str,
    title: str,
    prompt: str,
    recommended_skill: str,
    tags: str,
) -> Dict[str, str]:
    suite_map = dict(COOKBOOK_SUITES)
    return {
        "id": pid,
        "suite": suite,
        "suite_title": suite_map.get(suite, f"Suite {suite}"),
        "slash": slash,
        "title": title,
        "prompt": prompt,
        "recommended_skill": recommended_skill,
        "tags": tags,
    }


PROMPT_COOKBOOK_CATALOG: Tuple[Dict[str, str], ...] = (
    # Suite A (3)
    _cb("cb_a1", "A", "/onboard", "Workspace Quick-Start Plan", "Recommend the optimal Multi-Writer editor (VellumMark, CodexPage, or TeXAtelier), companion modules, and 3 quick wins for this draft.", "workspace_onboarding_coach", "setup workspace start"),
    _cb("cb_a2", "A", "/troubleshoot", "Cross-Editor & Import Repair", "Diagnose formatting glitches, residual .docx/.rtf/.scriv markup, mojibake encoding issues, or section-break balance errors in this manuscript.", "cross_editor_format_troubleshooter", "error repair import"),
    _cb("cb_a3", "A", "/tune-ram", "16 GB Turbo-Eco Local AI Tuning", "Profile my project token count and recommend optimal 16 GB RAM mistral.rs / Ollama q8_0 KV-cache model and num_ctx settings.", "offline_runtime_and_ram_tuner", "ram ollama mistral q8_0"),
    # Suite B (3)
    _cb("cb_b1", "B", "/spine", "RQ & Hypothesis Spine Audit", "Trace every research question (RQ1-RQn), hypothesis (H1-Hn), and objective across chapters to catch gaps or numbering drift.", "research_question_hypothesis_spine", "rq hypothesis thesis"),
    _cb("cb_b2", "B", "/acronyms", "Acronym & Nomenclature Parity", "Check first-use acronym definitions, used-before-defined abbreviations, unnecessary re-expansions, and preferred-term drift.", "acronym_and_nomenclature_auditor", "acronym glossary terms"),
    _cb("cb_b3", "B", "/altitude", "Section Altitude & Non-Redundancy", "Flag Results-in-Methods leaks, verbatim cross-chapter repetition, and prose triple-recitation of tables.", "section_altitude_and_redundancy_guard", "redundancy methods results"),
    # Suite C (3)
    _cb("cb_c1", "C", "/humanize", "De-AI Humanize & Cut Clichés", "De-AI humanize this draft: remove stock AI clichés, 'not X, but Y' crutches, em-dash clutter, and robotic uniform sentence cadence.", "anti_slop_de_ai_humanizer", "de-ai slop humanize"),
    _cb("cb_c2", "C", "/trim-bloat", "Conciseness & Sentence-Wall Cut", "Target sentences over 35 words, nominalisations, and wordy filler ('in order to', 'due to the fact that') with CriticMarkup rewrites.", "conciseness_bloat_trimmer", "concise trim wordy"),
    _cb("cb_c3", "C", "/british-rigour", "Academic Rigour & en-GB Style", "Audit passive-voice chains, hedging qualifiers, British/South African spelling consistency, and CadenceMeter cognitive load.", "academic_rigor_style", "academic british passive"),
    # Suite D (3)
    _cb("cb_d1", "D", "/stats-audit", "Statistical Rigour & p-Value Check", "Hunt exact p=0 errors, missing 95% confidence intervals or effect sizes, multiple-testing traps, and causal overreach.", "statistical_rigour_and_fallacy_hunter", "stats p-value ci fallacy"),
    _cb("cb_d2", "D", "/equations", "Equation Notation & Domain Guards", "Audit LaTeX display equations for division/log singularities, upright math operators, unreferenced labels, and symbol collisions.", "equation_notation_and_symbol_auditor", "math equation symbols"),
    _cb("cb_d3", "D", "/results-narrate", "Zero-Fabrication Results Narrator", "Draft crisp academic Results prose strictly grounded in the verified numbers present in this table/excerpt with zero invented figures.", "results_table_narrator", "results table zero-fabrication"),
    # Suite E (3)
    _cb("cb_e1", "E", "/sql-query", "StrataSQL SQLite Read-Only Helper", "Write a clean read-only SQLite SELECT / CTE query with explicit GROUP BY aggregation and safe formatting for StrataSQL.", "sql_calc_notebook_copilot", "sql sqlite cte query"),
    _cb("cb_e2", "E", "/gridcalc", "CellMatrix Formula & Error Audit", "Audit spreadsheet formulas for #REF!/#DIV/0! traps, unguarded divisions, and upgrade legacy VLOOKUP formulas to XLOOKUP/IFERROR.", "gridcalc_formula_and_budget_copilot", "spreadsheet xlookup formula"),
    _cb("cb_e3", "E", "/vectorplot", "ChromaPlot & SmartArt Design Check", "Audit chart/diagram design for colourblind-safe Okabe-Ito/Viridis contrast, crisp vector purity, and clean Mermaid/SmartArt hierarchy.", "vectorplot_and_flowsketch_designer", "plot chart svg mermaid"),
    # Suite F (3)
    _cb("cb_f1", "F", "/biblatex", "BibLaTeX & Label/Ref Parity Audit", "Check BiblioDesk \\parencite/\\textcite keys, undefined references, \\label/\\ref parity, and bibliography completeness.", "latex_biblatex_auditor", "bibtex citevault parencite"),
    _cb("cb_f2", "F", "/lit-synthesis", "Literature Gap & Thematic Synthesis", "Identify 'Author (Year)' laundry-list paragraphs and suggest thematic synthesis pivots plus citation recency gaps.", "literature_gap_and_synthesis_mapper", "literature review synthesis"),
    _cb("cb_f3", "F", "/flashcards", "RecallCards Spaced-Repetition Cards", "Extract concise atomic Q/A and cloze flashcards from verified definitions, key formulas, and claims in this section.", "memodeck_study_card_generator", "flashcards study memodeck"),
    # Suite G (3)
    _cb("cb_g1", "G", "/latex-log", "TeXAtelier LaTeX Log Fixer", "Diagnose fatal LaTeX errors, Overfull \\hbox warnings, undefined control sequences, and missing packages from this compile log.", "typeset_latex_log_troubleshooter", "latex log overfull hbox"),
    _cb("cb_g2", "G", "/booktabs", "Tabularium Booktabs Table Upgrade", "Upgrade legacy \\hline and vertical-rule tables into clean booktabs (\\toprule/\\midrule/\\bottomrule) without \\resizebox shrinking.", "booktabs_and_table_clarity_refiner", "booktabs table latex"),
    _cb("cb_g3", "G", "/docx-layout", "CodexPage DOCX & Print Layout", "Audit Heading 1-4 hierarchy, wide portrait tables needing landscape breaks, page numbering directives, and pagination hygiene.", "folio_docx_and_print_layout_auditor", "docx word layout print"),
    # Suite H (3)
    _cb("cb_h1", "H", "/reviewer2", "Hostile Reviewer #2 Stress-Test", "Act as a rigorous external Reviewer #2: list the 5 toughest methodological, statistical, and validity objections to this draft.", "peer_reviewer_viva_interrogator", "peer review critique"),
    _cb("cb_h2", "H", "/viva-coach", "Viva Voce Defence & Pacing Coach", "Generate concise oral defence answers, estimate 130 wpm talk timing, and identify high-risk backup slides needed.", "viva_voce_oral_defence_coach", "viva defence oral"),
    _cb("cb_h3", "H", "/rebuttal", "Point-by-Point Rebuttal Table", "Organise supervisor/reviewer comments and CriticMarkup notes into a polite point-by-point response and Schedule of Corrections.", "reviewer_rebuttal_drafter", "rebuttal corrections response"),
    # Suite I (3)
    _cb("cb_i1", "I", "/popia-scan", "SentinelScan POPIA & PHI Privacy Audit", "Scan this draft for South African IDs, patient/sample identifiers, personal workstation paths, and leaked secrets before sharing.", "privacy_phi_popia_deid_reviewer", "popia privacy phi redact"),
    _cb("cb_i2", "I", "/ethics-ai", "Ethics, Consent & AI Policy Check", "Verify ethics clearance references, informed consent statements, transparent AI disclosure, and catch unedited AI preambles.", "ethics_consent_and_ai_governance_auditor", "ethics consent governance"),
    _cb("cb_i3", "I", "/merge-plan", "DeltaTrace 3-Way Merge Mediator", "Summarise unresolved merge conflict blocks and CriticMarkup edits into a clean, lossless resolution plan.", "three_way_merge_and_review_mediator", "merge conflict diff"),
    # Suite J (3)
    _cb("cb_j1", "J", "/show-tell", "Show Don't Tell & Sensory Craft", "Spot distancing filter words ('felt/saw/noticed that'), abstract emotion telling, and weak dialogue adverbs; suggest vivid rewrites.", "show_dont_tell_and_sensory_immersion", "fiction sensory show tell"),
    _cb("cb_j2", "J", "/screenplay", "CueSheet Fountain Audit", "Audit Fountain screenplay sluglines (INT./EXT. - DAY/NIGHT), >4-line action walls, camera-directing cues, and dialogue rhythm.", "scenescript_screenplay_formatter_coach", "screenplay fountain slugline"),
    _cb("cb_j3", "J", "/plot-pov", "POV Discipline & Plot-Hole Check", "Catch intra-scene POV head-hopping, dangling Chekhov setups, PersonaIndex character contradictions, and sagging scene tension.", "pov_and_psychic_distance_guard", "pov plot holes pacing"),
    # Suite K (3)
    _cb("cb_k1", "K", "/rfc-adr", "Architecture RFC / ADR & SOP Audit", "Audit this technical RFC, ADR, or SOP for prerequisites, unambiguous RFC 2119 MUST/SHOULD language, error codes, and trade-offs.", "technical_docs_sop_and_rfc_auditor", "rfc adr sop api"),
    _cb("cb_k2", "K", "/grant-aims", "Grant Proposal & Specific Aims", "Evaluate Specific Aims hooks, Significance/Innovation/Approach alignment, budget justification coherence, and risk mitigation.", "grant_proposal_and_specific_aims_coach", "grant aims funding budget"),
    _cb("cb_k3", "K", "/career-cv", "CV, Cover Letter & Policy Brief", "Sharpen passive CV bullets into quantified action impact, improve scannability, or distil actionable policy recommendations.", "career_cv_and_executive_comms_coach", "cv resume policy brief"),
)


PROMPT_BUILDER_GOALS: Tuple[str, ...] = (
    "Audit & flag issues",
    "Tighten & humanize prose",
    "Verify numbers, stats & equations",
    "Troubleshoot format / compile errors",
    "Prepare peer review / viva defence",
    "Improve narrative / screenplay craft",
    "Scan privacy, POPIA & governance",
)

PROMPT_BUILDER_SCOPES: Tuple[str, ...] = (
    "Active selection / paragraph",
    "Current chapter / editor tab",
    "Entire manuscript & binder",
    "Tables, equations & figures",
    "Citations & BibTeX library",
)

PROMPT_BUILDER_TONES: Tuple[str, ...] = (
    "Rigorous British academic (en-GB)",
    "Crisp plain English",
    "Hostile Reviewer #2 / Examiner",
    "Technical RFC / SOP precision",
    "Evocative fiction / screenplay",
    "Concise executive brief",
)

PROMPT_BUILDER_OUTPUTS: Tuple[str, ...] = (
    "Tracked CriticMarkup ({--old--}{++new++})",
    "Numbered action checklist",
    "Severity-grouped audit findings",
    "Ready-to-paste replacement text",
    "Markdown comparison table",
)


def filter_prompt_cookbook(
    query: str = "",
    *,
    suite: str = "ALL",
    catalog: Optional[Sequence[Dict[str, str]]] = None,
) -> List[Dict[str, str]]:
    """Filter the 33-prompt Suites A–K Cookbook by suite code and multi-token search."""
    source = PROMPT_COOKBOOK_CATALOG if catalog is None else catalog
    norm_suite = str(suite or "ALL").strip().upper()
    if norm_suite in ("", "ALL", "ALL SUITES"):
        norm_suite = "ALL"

    tokens = [tok for tok in str(query or "").strip().lower().split() if tok]
    matched: List[Dict[str, str]] = []
    for item in source:
        if norm_suite != "ALL" and str(item.get("suite", "")).upper() != norm_suite:
            continue
        if not tokens:
            matched.append(dict(item))
            continue
        hay = " ".join(
            (
                str(item.get("suite", "")),
                str(item.get("suite_title", "")),
                str(item.get("slash", "")),
                str(item.get("title", "")),
                str(item.get("prompt", "")),
                str(item.get("tags", "")),
                str(item.get("recommended_skill", "")),
            )
        ).lower()
        if all(tok in hay for tok in tokens):
            matched.append(dict(item))
    return matched


def build_dynamic_prompt(
    goal: str,
    scope: str,
    tone: str,
    output_format: str,
    constraint: str = "",
) -> str:
    """Construct a structured, high-signal ScribeMind prompt from Goal x Scope x Tone x Output."""
    g = str(goal or PROMPT_BUILDER_GOALS[0]).strip()
    s = str(scope or PROMPT_BUILDER_SCOPES[0]).strip()
    t = str(tone or PROMPT_BUILDER_TONES[0]).strip()
    o = str(output_format or PROMPT_BUILDER_OUTPUTS[0]).strip()
    c = str(constraint or "").strip()

    parts = [
        f"{g} across {s}.",
        f"Tone & standard: {t}.",
        f"Output format: {o}.",
        "Strict rule: ground every observation in the provided text with zero fabricated numbers or citations.",
    ]
    if c:
        parts.append(f"Additional constraint: {c}.")
    return " ".join(parts)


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
    """
    3-Tab ScribeMind AI Help, 33-Prompt Cookbook & Keyboard Shortcut Cheat-Sheet (F1 / Ctrl+?).
    100% backwards-compatible with existing `ShortcutCheatSheetDialog` callers and tests.
    """

    def __init__(
        self,
        *,
        catalog: Optional[Sequence[Dict[str, str]]] = None,
        initial_query: str = "",
        initial_tab: Optional[int] = None,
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
        self.filtered_cookbook_entries: List[Dict[str, str]] = list(PROMPT_COOKBOOK_CATALOG)
        self.group_header_rows: List[int] = []
        self.last_help_result: Optional[Dict[str, Any]] = None
        self.last_copied_prompt: str = ""
        self.quick_help_buttons: List[QPushButton] = []

        self.setObjectName("ShortcutCheatSheetDialog")
        self.setWindowTitle("ScribeMind AI Help, Prompt Cookbook & Shortcuts — Multi-Writer (F1 / Ctrl+?)")
        self.resize(880, 640)

        self._init_ui()
        self.apply_theme(dark=self._is_dark_theme, mode=self._theme_mode)

        # Seed Tab 1 (Help), Tab 2 (Cookbook + Builder), Tab 3 (Shortcuts)
        self.ask_localmuse_help("")
        self.filter_cookbook("", suite="ALL")
        self.update_constructed_prompt()

        if initial_query:
            self.search_input.setText(str(initial_query))
            if initial_tab is None:
                self.tabs.setCurrentIndex(2)
        else:
            self.filter_shortcuts("")
            if initial_tab is not None and 0 <= int(initial_tab) <= 2:
                self.tabs.setCurrentIndex(int(initial_tab))
            else:
                self.tabs.setCurrentIndex(0)

        if self._locale and self._locale != "en":
            self.retranslate_ui(self._locale)
        self._apply_accessibility()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header
        header_row = QHBoxLayout()
        header_row.setSpacing(8)
        self.lbl_title = QLabel("ScribeMind Help, Prompt Cookbook & Shortcuts", self)
        self.lbl_title.setObjectName("ShortcutSheetTitle")
        self.lbl_count = QLabel("", self)
        self.lbl_count.setObjectName("ShortcutCountLabel")
        header_row.addWidget(self.lbl_title, 1)
        header_row.addWidget(self.lbl_count)
        root.addLayout(header_row)

        # 3-Tab Container
        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("HelpModalTabs")

        self.tab_help = self._build_help_tab()
        self.tab_cookbook = self._build_cookbook_tab()
        self.tab_shortcuts = self._build_shortcuts_tab()

        self.tabs.addTab(self.tab_help, "Ask ScribeMind Help")
        self.tabs.addTab(self.tab_cookbook, "Prompt Cookbook & Builder (33)")
        self.tabs.addTab(self.tab_shortcuts, "Keyboard Shortcuts")
        root.addWidget(self.tabs, 1)

        # Shared Footer
        footer_row = QHBoxLayout()
        self.lbl_tip = QLabel(
            "Tip: Press Ctrl+K anytime to fuzzy-search every command and studio tab, or F1 / Ctrl+? for this 3-tab guide.",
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

    def _build_help_tab(self) -> QWidget:
        pane = QWidget(self)
        pane.setObjectName("LocalMuseHelpTab")
        lay = QVBoxLayout(pane)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        self.lbl_help_badge = QLabel(
            "Powered by ScribeMind Suite A (App Mastery) + 65-Skill Auto-Router · 100% Offline",
            pane,
        )
        self.lbl_help_badge.setObjectName("LocalMuseHelpBadge")
        lay.addWidget(self.lbl_help_badge)

        ask_row = QHBoxLayout()
        ask_row.setSpacing(8)
        self.help_input = QLineEdit(pane)
        self.help_input.setObjectName("LocalMuseHelpInput")
        self.help_input.setPlaceholderText(
            "How do I...? (e.g. insert equation, use Gveret Levin Ktav Hebrew, export DOCX/PDF, tune 16 GB Ollama)"
        )
        if hasattr(self.help_input, "setClearButtonEnabled"):
            self.help_input.setClearButtonEnabled(True)
        self.help_input.returnPressed.connect(lambda: self.ask_localmuse_help(self.help_input.text()))
        ask_row.addWidget(self.help_input, 1)

        self.btn_ask_help = QPushButton("Ask ScribeMind", pane)
        self.btn_ask_help.setObjectName("LocalMuseAskHelpBtn")
        self.btn_ask_help.setProperty("variant", "primary")
        self.btn_ask_help.clicked.connect(lambda _checked=False: self.ask_localmuse_help(self.help_input.text()))
        ask_row.addWidget(self.btn_ask_help)
        lay.addLayout(ask_row)

        # 6 Quick-Help Chips (2 rows of 3)
        self.quick_help_buttons = []
        chip_row_1 = QHBoxLayout()
        chip_row_1.setSpacing(6)
        chip_row_2 = QHBoxLayout()
        chip_row_2.setSpacing(6)
        for idx, chip in enumerate(QUICK_HELP_CHIPS):
            btn = QPushButton(chip["label"], pane)
            btn.setObjectName(f"HelpQuickChip_{chip['id']}")
            btn.setProperty("help_question", chip["question"])
            q_text = chip["question"]
            btn.clicked.connect(lambda _checked=False, q=q_text: self._on_quick_help_clicked(q))
            self.quick_help_buttons.append(btn)
            if idx < 3:
                chip_row_1.addWidget(btn)
            else:
                chip_row_2.addWidget(btn)
        lay.addLayout(chip_row_1)
        lay.addLayout(chip_row_2)

        self.help_skills_label = QLabel("", pane)
        self.help_skills_label.setObjectName("LocalMuseHelpSkillsLabel")
        lay.addWidget(self.help_skills_label)

        self.help_output = QPlainTextEdit(pane)
        self.help_output.setObjectName("LocalMuseHelpOutput")
        self.help_output.setReadOnly(True)
        lay.addWidget(self.help_output, 1)

        self.help_modules_label = QLabel("", pane)
        self.help_modules_label.setObjectName("LocalMuseHelpModulesLabel")
        lay.addWidget(self.help_modules_label)

        return pane

    def _build_cookbook_tab(self) -> QWidget:
        pane = QWidget(self)
        pane.setObjectName("PromptCookbookTab")
        lay = QVBoxLayout(pane)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        # Cookbook Filter Row
        cb_filter_row = QHBoxLayout()
        cb_filter_row.setSpacing(8)
        self.cookbook_search_input = QLineEdit(pane)
        self.cookbook_search_input.setObjectName("CookbookSearchInput")
        self.cookbook_search_input.setPlaceholderText(
            "Search 33 curated prompts across Suites A–K (e.g. /humanize, stats, booktabs, POPIA, screenplay)..."
        )
        if hasattr(self.cookbook_search_input, "setClearButtonEnabled"):
            self.cookbook_search_input.setClearButtonEnabled(True)
        self.cookbook_search_input.textChanged.connect(self._on_cookbook_filter_changed)
        cb_filter_row.addWidget(self.cookbook_search_input, 1)

        self.cookbook_suite_combo = QComboBox(pane)
        self.cookbook_suite_combo.setObjectName("CookbookSuiteCombo")
        self.cookbook_suite_combo.addItem("All Suites A–K (33)", "ALL")
        for code, title in COOKBOOK_SUITES:
            self.cookbook_suite_combo.addItem(title, code)
        self.cookbook_suite_combo.currentIndexChanged.connect(self._on_cookbook_filter_changed)
        cb_filter_row.addWidget(self.cookbook_suite_combo)

        self.lbl_cookbook_count = QLabel("33 / 33 prompts", pane)
        self.lbl_cookbook_count.setObjectName("CookbookCountLabel")
        cb_filter_row.addWidget(self.lbl_cookbook_count)
        lay.addLayout(cb_filter_row)

        # Cookbook Table
        self.cookbook_table = _QTableWidget(pane)
        self.cookbook_table.setObjectName("PromptCookbookTable")
        self.cookbook_table.setColumnCount(3)
        self.cookbook_table.setHorizontalHeaderLabels(["Suite", "Prompt (/slash)", "Curated Prompt"])
        self.cookbook_table.setAlternatingRowColors(True)
        if _QAbstractItemView is not None:
            edit_trig = getattr(_QAbstractItemView, "EditTrigger", None)
            no_edit = getattr(edit_trig, "NoEditTriggers", None)
            if no_edit is not None:
                self.cookbook_table.setEditTriggers(no_edit)
            sel_beh = getattr(_QAbstractItemView, "SelectionBehavior", None)
            sel_rows = getattr(sel_beh, "SelectRows", None)
            if sel_rows is not None:
                self.cookbook_table.setSelectionBehavior(sel_rows)
        vh = self.cookbook_table.verticalHeader()
        if vh is not None and hasattr(vh, "setVisible"):
            vh.setVisible(False)
        hh = self.cookbook_table.horizontalHeader()
        if hh is not None:
            if hasattr(hh, "setStretchLastSection"):
                hh.setStretchLastSection(True)
            if _QHeaderView is not None and hasattr(hh, "setSectionResizeMode"):
                rm = getattr(_QHeaderView, "ResizeMode", None)
                resize_contents = getattr(rm, "ResizeToContents", None)
                if resize_contents is not None:
                    hh.setSectionResizeMode(0, resize_contents)
                    hh.setSectionResizeMode(1, resize_contents)
        lay.addWidget(self.cookbook_table, 1)

        cb_actions = QHBoxLayout()
        cb_actions.setSpacing(8)
        self.btn_copy_cookbook = QPushButton("Copy Selected Cookbook Prompt", pane)
        self.btn_copy_cookbook.setObjectName("CopyCookbookPromptBtn")
        self.btn_copy_cookbook.clicked.connect(lambda _checked=False: self.copy_selected_cookbook_prompt())
        cb_actions.addWidget(self.btn_copy_cookbook)
        self.lbl_builder_status = QLabel("Dynamic Prompt Constructor — Goal × Scope × Tone × Output", pane)
        self.lbl_builder_status.setObjectName("BuilderStatusLabel")
        cb_actions.addWidget(self.lbl_builder_status, 1)
        lay.addLayout(cb_actions)

        # Dynamic Prompt Constructor Frame
        builder_frame = QFrame(pane)
        builder_frame.setObjectName("DynamicPromptBuilderFrame")
        bf_lay = QVBoxLayout(builder_frame)
        bf_lay.setContentsMargins(8, 8, 8, 8)
        bf_lay.setSpacing(6)

        row_1 = QHBoxLayout()
        row_1.setSpacing(6)
        self.builder_goal_combo = QComboBox(builder_frame)
        self.builder_goal_combo.setObjectName("BuilderGoalCombo")
        for g in PROMPT_BUILDER_GOALS:
            self.builder_goal_combo.addItem(g, g)
        self.builder_goal_combo.currentIndexChanged.connect(lambda *_a: self.update_constructed_prompt())
        row_1.addWidget(self.builder_goal_combo, 1)

        self.builder_scope_combo = QComboBox(builder_frame)
        self.builder_scope_combo.setObjectName("BuilderScopeCombo")
        for s in PROMPT_BUILDER_SCOPES:
            self.builder_scope_combo.addItem(s, s)
        self.builder_scope_combo.currentIndexChanged.connect(lambda *_a: self.update_constructed_prompt())
        row_1.addWidget(self.builder_scope_combo, 1)
        bf_lay.addLayout(row_1)

        row_2 = QHBoxLayout()
        row_2.setSpacing(6)
        self.builder_tone_combo = QComboBox(builder_frame)
        self.builder_tone_combo.setObjectName("BuilderToneCombo")
        for t in PROMPT_BUILDER_TONES:
            self.builder_tone_combo.addItem(t, t)
        self.builder_tone_combo.currentIndexChanged.connect(lambda *_a: self.update_constructed_prompt())
        row_2.addWidget(self.builder_tone_combo, 1)

        self.builder_output_combo = QComboBox(builder_frame)
        self.builder_output_combo.setObjectName("BuilderOutputCombo")
        for o in PROMPT_BUILDER_OUTPUTS:
            self.builder_output_combo.addItem(o, o)
        self.builder_output_combo.currentIndexChanged.connect(lambda *_a: self.update_constructed_prompt())
        row_2.addWidget(self.builder_output_combo, 1)
        bf_lay.addLayout(row_2)

        row_3 = QHBoxLayout()
        row_3.setSpacing(6)
        self.builder_constraint_input = QLineEdit(builder_frame)
        self.builder_constraint_input.setObjectName("BuilderConstraintInput")
        self.builder_constraint_input.setPlaceholderText(
            "Optional focus or constraint (e.g. keep <= 250 words, preserve all LaTeX labels)..."
        )
        self.builder_constraint_input.textChanged.connect(lambda *_a: self.update_constructed_prompt())
        row_3.addWidget(self.builder_constraint_input, 1)

        self.btn_copy_constructed = QPushButton("Copy Constructed Prompt", builder_frame)
        self.btn_copy_constructed.setObjectName("CopyConstructedPromptBtn")
        self.btn_copy_constructed.setProperty("variant", "primary")
        self.btn_copy_constructed.clicked.connect(lambda _checked=False: self.copy_constructed_prompt())
        row_3.addWidget(self.btn_copy_constructed)
        bf_lay.addLayout(row_3)

        self.builder_preview = QPlainTextEdit(builder_frame)
        self.builder_preview.setObjectName("BuilderPromptPreview")
        self.builder_preview.setReadOnly(True)
        self.builder_preview.setMaximumHeight(88)
        bf_lay.addWidget(self.builder_preview)

        lay.addWidget(builder_frame)
        return pane

    def _build_shortcuts_tab(self) -> QWidget:
        pane = QWidget(self)
        pane.setObjectName("KeyboardShortcutsTab")
        lay = QVBoxLayout(pane)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)

        self.search_input = QLineEdit(pane)
        self.search_input.setObjectName("ShortcutSearchInput")
        self.search_input.setPlaceholderText("Search shortcuts by action, key (e.g. Ctrl+K, F11, SQL, Git)...")
        if hasattr(self.search_input, "setClearButtonEnabled"):
            self.search_input.setClearButtonEnabled(True)
        self.search_input.setToolTip("Type any keyword or keystroke to filter shortcuts live")
        self.search_input.textChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self.search_input, 1)

        self.category_combo = QComboBox(pane)
        self.category_combo.setObjectName("ShortcutCategoryCombo")
        self.category_combo.setToolTip("Filter shortcuts by workflow category")
        self.category_combo.addItem("All Categories", "")
        for cat in SHORTCUT_CATEGORIES:
            self.category_combo.addItem(cat, cat)
        self.category_combo.currentIndexChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self.category_combo)
        lay.addLayout(filter_row)

        self.table = _QTableWidget(pane)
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
        lay.addWidget(self.table, 1)
        return pane

    def _on_quick_help_clicked(self, question: str) -> None:
        self.help_input.setText(str(question))
        self.ask_localmuse_help(question)

    def ask_localmuse_help(self, question: str = "") -> Dict[str, Any]:
        """Run offline Suite A ScribeMind Help query and update Tab 1 widgets."""
        result = run_localmuse_help_query(question)
        self.last_help_result = result
        skills_summary = " · ".join(
            f"[Suite {s['suite']}] {s['name']}" for s in result.get("routed_skills", [])
        )
        self.help_skills_label.setText(f"Routed Skills: {skills_summary}")
        self.help_output.setPlainText(result.get("formatted_text", ""))
        mod_hints = " | ".join(
            f"{m['module']} ({m['shortcut']})" for m in result.get("recommended_modules", [])
        )
        self.help_modules_label.setText(f"Quick Jump Hints: {mod_hints}")
        return result

    def _on_cookbook_filter_changed(self, *_args: Any) -> None:
        query = self.cookbook_search_input.text()
        suite = str(self.cookbook_suite_combo.currentData() or "ALL")
        self.filter_cookbook(query, suite=suite)

    def filter_cookbook(self, query: str = "", *, suite: Optional[str] = None) -> List[Dict[str, str]]:
        """Filter the 33-prompt Suites A–K Cookbook and rebuild the cookbook table."""
        active_suite = suite if suite is not None else str(self.cookbook_suite_combo.currentData() or "ALL")
        matched = filter_prompt_cookbook(query, suite=active_suite)
        self.filtered_cookbook_entries = matched

        self.cookbook_table.clearContents()
        self.cookbook_table.setRowCount(len(matched))
        for idx, item in enumerate(matched):
            self.cookbook_table.setItem(idx, 0, _QTableWidgetItem(f"Suite {item['suite']}"))
            self.cookbook_table.setItem(idx, 1, _QTableWidgetItem(f"{item['title']} ({item['slash']})"))
            self.cookbook_table.setItem(idx, 2, _QTableWidgetItem(item["prompt"]))
        self.lbl_cookbook_count.setText(f"{len(matched)} / {len(PROMPT_COOKBOOK_CATALOG)} prompts")
        return list(matched)

    def update_constructed_prompt(self) -> str:
        """Rebuild the live Dynamic Prompt Constructor preview from current selectors."""
        prompt_text = build_dynamic_prompt(
            goal=str(self.builder_goal_combo.currentText() or PROMPT_BUILDER_GOALS[0]),
            scope=str(self.builder_scope_combo.currentText() or PROMPT_BUILDER_SCOPES[0]),
            tone=str(self.builder_tone_combo.currentText() or PROMPT_BUILDER_TONES[0]),
            output_format=str(self.builder_output_combo.currentText() or PROMPT_BUILDER_OUTPUTS[0]),
            constraint=self.builder_constraint_input.text(),
        )
        self.builder_preview.setPlainText(prompt_text)
        return prompt_text

    def _copy_text_to_clipboard(self, text: str) -> bool:
        self.last_copied_prompt = str(text)
        if QT_AVAILABLE and QApplication is not None:
            try:
                cb = QApplication.clipboard()
                if cb is not None:
                    cb.setText(self.last_copied_prompt)
                    return True
            except Exception as exc:
                log_suppressed(_logger, "Clipboard copy fallback in ShortcutCheatSheetDialog", exc)
        return False

    def copy_constructed_prompt(self) -> str:
        """Copy the live constructed prompt to clipboard and report status."""
        text = self.builder_preview.toPlainText() or self.update_constructed_prompt()
        self._copy_text_to_clipboard(text)
        self.lbl_builder_status.setText("Copied constructed prompt to clipboard (ready to paste in ScribeMind).")
        return text

    def copy_selected_cookbook_prompt(self, row_index: Optional[int] = None) -> str:
        """Copy the currently selected (or first) filtered Cookbook prompt to clipboard."""
        if not self.filtered_cookbook_entries:
            return ""
        idx = row_index if row_index is not None else (
            self.cookbook_table.currentRow() if hasattr(self.cookbook_table, "currentRow") else 0
        )
        if idx < 0 or idx >= len(self.filtered_cookbook_entries):
            idx = 0
        chosen = self.filtered_cookbook_entries[idx]
        text = chosen["prompt"]
        self._copy_text_to_clipboard(text)
        self.lbl_builder_status.setText(f"Copied Cookbook prompt '{chosen['title']}' ({chosen['slash']}).")
        return text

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
            self.lbl_count.setText(f"{total} shortcuts · {len(SHORTCUT_CATEGORIES)} categories · 33 prompts")
        else:
            self.lbl_count.setText(f"{shown} of {total} shortcuts")
        return list(matched)

    def _populate_grouped_table(self, entries: Sequence[Dict[str, str]]) -> None:
        self.table.clearContents()
        if hasattr(self.table, "clearSpans"):
            self.table.clearSpans()
        self.group_header_rows = []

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
            f"QLabel#ShortcutCountLabel, QLabel#ShortcutTipLabel, QLabel#CookbookCountLabel, "
            f"QLabel#BuilderStatusLabel, QLabel#LocalMuseHelpModulesLabel {{ font-size: 11px; color: {t['text_muted']}; }}\n"
            f"QLabel#LocalMuseHelpBadge {{ font-size: 11px; font-weight: 600; color: {focus_ring}; }}\n"
            f"QLabel#LocalMuseHelpSkillsLabel {{ font-size: 11px; font-weight: 600; color: {t['text']}; }}\n"
            f"QLineEdit, QComboBox {{ "
            f"background-color: {t['input_bg']}; color: {t['text']}; border: 1px solid {t['border']}; "
            f"border-radius: 6px; padding: 6px 10px; }}\n"
            f"QLineEdit:focus, QComboBox:focus {{ border: 2px solid {focus_ring}; }}\n"
            f"QPlainTextEdit#LocalMuseHelpOutput, QPlainTextEdit#BuilderPromptPreview {{ "
            f"background-color: {t['editor_bg']}; color: {t['text']}; border: 1px solid {t['border']}; "
            f"border-radius: 6px; padding: 6px; }}\n"
            f"QFrame#DynamicPromptBuilderFrame {{ background-color: {t['surface_alt']}; "
            f"border: 1px solid {t['border']}; border-radius: 8px; }}\n"
            f"QTableWidget#ShortcutCheatSheetTable, QTableWidget#PromptCookbookTable {{ "
            f"background-color: {t['editor_bg']}; alternate-background-color: {t['surface_alt']}; "
            f"color: {t['text']}; border: 1px solid {t['border']}; border-radius: 6px; "
            f"gridline-color: {t['divider']}; }}\n"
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
    "QUICK_HELP_CHIPS",
    "COOKBOOK_SUITES",
    "PROMPT_COOKBOOK_CATALOG",
    "PROMPT_BUILDER_GOALS",
    "PROMPT_BUILDER_SCOPES",
    "PROMPT_BUILDER_TONES",
    "PROMPT_BUILDER_OUTPUTS",
    "filter_shortcuts",
    "filter_prompt_cookbook",
    "build_dynamic_prompt",
    "run_localmuse_help_query",
    "ShortcutCheatSheetDialog",
]
