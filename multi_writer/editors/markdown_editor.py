"""
Multi-Writer — VellumMark: Split-Pane Live Markdown & CriticMarkup Editor
==============================================================================
Module:       multi_writer.editors.markdown_editor
Layer:        Editors — VellumMark (`.md`/`.txt`)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (hashlib, json, os, re); optional LGPLv3 `PySide6`
              via `qt_compat`; `live_preview`, `spellcheck`

Purpose:
    Implements VellumMark's split-pane Markdown authoring tab
    (`OverleafMarkdownEditor`) with live rendered preview, Orthograph inline
    spellcheck and readability overlays, slash-command & autocomplete helpers,
    focus/typewriter modes, review comments, and MirrorLink synchronization.

Security & Rootless Invariants:
    - Strictly offline air-gap preview: guards `QWebEngineView` behind
      `can_use_webengine()` with `QTextBrowser` fallback, disabling remote
      URLs, popups, and plugins; debounces preview and analytics timers cleanly.

Key Exports:
    - `expand_slash_command`, `get_slash_command_candidates`,
      `compute_focus_span`, `build_environment_snippet`,
      `discover_project_images`, `get_completion_candidates`,
      `OverleafMarkdownEditor`
"""

import hashlib
import json
import os
import re
from typing import Optional, Dict, List, Tuple, Any

from ..core.logging_utils import get_logger, log_suppressed
from ..core.template_library import FigureTemplateGallery, TableTemplateGallery
from ..core.typography_symbols import (
    FONT_SIZE_LABELS,
    FONT_SIZE_SCALE_PT,
    SIL_OFL_FONT_CATALOG,
    CodeBlockDialog,
    SymbolEntry,
    SymbolPickerDialog,
    format_font_size_label,
    format_symbol_for_editor,
    get_font_families,
    parse_custom_font_size,
)
from ..ui.theme import get_theme_tokens, normalize_theme_mode
from ..utils.syntax_highlighter import (
    CODE_BLOCK_FONT_SIZE_PT,
    format_markdown_code_block,
    format_markdown_inline_code,
)

_logger = get_logger("editors.markdown_editor")
from ..ui.qt_compat import (
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    QT_BINDING,
    WEBENGINE_AVAILABLE,
    QtWidgets,
    QtCore,
    QtGui,
    QtWebEngineWidgets,
    QtWebEngineCore,
    Signal,
    pyqtSignal,
    can_use_webengine,
)

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None and QtGui is not None:
    QWidget = QtWidgets.QWidget
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QPlainTextEdit = QtWidgets.QPlainTextEdit
    QTextEdit = QtWidgets.QTextEdit
    QPushButton = QtWidgets.QPushButton
    QSplitter = QtWidgets.QSplitter
    QLabel = QtWidgets.QLabel
    QComboBox = QtWidgets.QComboBox
    QTextBrowser = QtWidgets.QTextBrowser
    QMenu = QtWidgets.QMenu
    QToolBar = QtWidgets.QToolBar
    QFileDialog = QtWidgets.QFileDialog
    QInputDialog = QtWidgets.QInputDialog
    QScrollArea = QtWidgets.QScrollArea
    QFrame = QtWidgets.QFrame
    QSizePolicy = QtWidgets.QSizePolicy
    QCompleter = QtWidgets.QCompleter
    Qt = QtCore.Qt
    QTimer = QtCore.QTimer
    QUrl = QtCore.QUrl
    QStringListModel = QtCore.QStringListModel
    QFont = QtGui.QFont
    QTextCursor = QtGui.QTextCursor
    QTextCharFormat = QtGui.QTextCharFormat
    QColor = QtGui.QColor
    QKeySequence = QtGui.QKeySequence
    QShortcut = QtGui.QShortcut

if not PYQT_AVAILABLE:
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

    class _DummyDocument:
        def setDocumentMargin(self, *a, **k):
            pass

    class _DummyPage:
        def runJavaScript(self, *a, **k):
            pass

        def setBackgroundColor(self, *a, **k):
            pass

    class _DummyRect:
        def top(self): return 0
        def setWidth(self, *a): pass

    class _DummyViewport:
        def height(self): return 400
        def setStyleSheet(self, *a): pass

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._signals = {}
            self._signals_blocked = False
            self._text = str(args[0]) if (args and isinstance(args[0], str)) else ""
            self._font = QFont("Consolas", 11)
            self._visible = True
            self._stylesheet = ""
            self._center_on_scroll = False
            self._viewport = _DummyViewport()
            self._checked = False
            self._checkable = False
            self._extra_selections = []
            self._items = []
            self._current_index = 0
            self._editable = False
            self._custom_text = ""

        def __getattr__(self, name):
            if name.endswith("Changed") or name in (
                "clicked", "toggled", "timeout", "activated",
                "request_citation_picker", "send_to_latex", "text_changed",
                "comment_added", "request_add_comment", "template_gallery_requested",
            ):
                if name not in self._signals:
                    self._signals[name] = _BoundSignal()
                return self._signals[name]
            return lambda *a, **k: self

        def setContentsMargins(self, *a, **k): pass
        def setSpacing(self, *a, **k): pass
        def addWidget(self, *a, **k): pass
        def insertWidget(self, *a, **k): pass
        def addLayout(self, *a, **k): pass
        def addStretch(self, *a, **k): pass
        def setStyleSheet(self, s): self._stylesheet = str(s)
        def styleSheet(self): return self._stylesheet
        def setObjectName(self, *a, **k): pass
        def setToolTip(self, *a, **k): pass
        def setCheckable(self, b): self._checkable = bool(b)
        def setChecked(self, b): self._checked = bool(b)
        def isChecked(self): return self._checked
        def addItems(self, items): self._items.extend(str(it) for it in items)
        def addItem(self, text, *a, **k): self._items.append(str(text))
        def clear(self):
            self._items.clear()
            self._current_index = 0
            self._custom_text = ""
        def count(self): return len(self._items)
        def itemText(self, idx):
            return self._items[idx] if 0 <= idx < len(self._items) else ""
        def findText(self, text):
            t_s = str(text)
            for idx, it in enumerate(self._items):
                if it == t_s:
                    return idx
            return -1
        def setEditable(self, b): self._editable = bool(b)
        def isEditable(self): return bool(self._editable)
        def setCurrentIndex(self, idx):
            self._current_index = int(idx)
            self._custom_text = ""
            if not self._signals_blocked and "currentTextChanged" in self._signals:
                self._signals["currentTextChanged"].emit(self.currentText())
        def setCurrentText(self, t):
            t_s = str(t)
            found = self.findText(t_s)
            if found >= 0:
                self._current_index = found
                self._custom_text = ""
            else:
                self._custom_text = t_s
            if not self._signals_blocked and "currentTextChanged" in self._signals:
                self._signals["currentTextChanged"].emit(t_s)
        def currentText(self):
            if self._custom_text:
                return self._custom_text
            if 0 <= self._current_index < len(self._items):
                return self._items[self._current_index]
            return ""
        def setExtraSelections(self, sels): self._extra_selections = list(sels)
        def extraSelections(self): return list(self._extra_selections)
        def setSizes(self, *a, **k): pass
        def setFont(self, f): self._font = f
        def font(self): return self._font
        def setPlaceholderText(self, *a, **k): pass
        def blockSignals(self, b): self._signals_blocked = bool(b)

        def setPlainText(self, t):
            self._text = str(t)
            if not self._signals_blocked and "textChanged" in self._signals:
                self._signals["textChanged"].emit()

        def toPlainText(self): return self._text
        def setHtml(self, *a, **k): pass
        def setOpenExternalLinks(self, *a, **k): pass
        def setText(self, t): self._text = str(t)
        def text(self): return self._text
        def click(self):
            if "clicked" in self._signals:
                self._signals["clicked"].emit(self._checked)
        def setVisible(self, v): self._visible = bool(v)
        def isVisible(self): return self._visible
        def hasFocus(self): return False
        def setWidget(self, *a, **k): pass
        def setWidgetResizable(self, *a, **k): pass
        def setFrameShape(self, *a, **k): pass
        def setFrameShadow(self, *a, **k): pass
        def setVerticalScrollBarPolicy(self, *a, **k): pass
        def setHorizontalScrollBarPolicy(self, *a, **k): pass
        def setFixedHeight(self, *a, **k): pass
        def setMaximumHeight(self, *a, **k): pass
        def setMinimumHeight(self, *a, **k): pass
        def setMinimumWidth(self, *a, **k): pass
        def setFixedWidth(self, *a, **k): pass
        def setSizePolicy(self, *a, **k): pass
        def setCenterOnScroll(self, b): self._center_on_scroll = bool(b)
        def centerOnScroll(self): return self._center_on_scroll
        def viewport(self): return self._viewport
        def cursorRect(self, *a, **k): return _DummyRect()
        def undo(self): pass
        def redo(self): pass
        def cut(self): pass
        def copy(self): pass
        def paste(self): pass
        def selectAll(self): pass
        def document(self): return _DummyDocument()
        def page(self): return _DummyPage()

        def verticalScrollBar(self):
            class _VBar:
                def value(self): return 0
                def setValue(self, *a): pass
            return _VBar()

        def textCursor(self):
            owner = self

            class _Cursor:
                def hasSelection(self): return False
                def selectedText(self): return ""
                def position(self): return len(owner._text)
                def selectionEnd(self): return len(owner._text)
                def insertText(self, t):
                    owner._text += str(t)
                    if not owner._signals_blocked and "textChanged" in owner._signals:
                        owner._signals["textChanged"].emit()
                def movePosition(self, *a, **k): pass
            return _Cursor()

        def setTextCursor(self, *a): pass

    QWidget = _DummyWidget
    QVBoxLayout = _DummyWidget
    QHBoxLayout = _DummyWidget
    QPlainTextEdit = _DummyWidget

    class QTextEdit(_DummyWidget):
        class ExtraSelection:
            def __init__(self):
                self.cursor = None
                self.format = QTextCharFormat()

    class QInputDialog:
        @staticmethod
        def getText(*a, **k):
            return ("", False)

    QPushButton = _DummyWidget
    QSplitter = _DummyWidget
    QLabel = _DummyWidget
    QComboBox = _DummyWidget
    QTextBrowser = _DummyWidget
    QMenu = _DummyWidget
    QToolBar = _DummyWidget
    QFileDialog = _DummyWidget
    QScrollArea = _DummyWidget
    QCompleter = _DummyWidget
    QStringListModel = _DummyWidget
    QKeySequence = _DummyWidget
    QShortcut = _DummyWidget

    class QFrame(_DummyWidget):
        class Shape:
            NoFrame = 0
            VLine = 5

        class Shadow:
            Sunken = 0x0030

    class QSizePolicy:
        class Policy:
            Fixed = 0
            Minimum = 1
            Preferred = 5
            Expanding = 7
            Ignored = 13

    class _DummyQt:
        class Orientation:
            Horizontal = 0
            Vertical = 1

        class ScrollBarPolicy:
            ScrollBarAsNeeded = 0
            ScrollBarAlwaysOff = 1
            ScrollBarAlwaysOn = 2

        class CaseSensitivity:
            CaseInsensitive = 0
            CaseSensitive = 1

        class ShortcutContext:
            WidgetWithChildrenShortcut = 3

    Qt = _DummyQt

    class _DummyFont:
        def __init__(self, family="Consolas", size=11, *a, **k):
            self._family = family
            self._size = size

        class StyleHint:
            Monospace = 0

        def setStyleHint(self, *a): pass
        def setPointSize(self, pt): self._size = float(pt)
        def setPointSizeF(self, pt): self._size = float(pt)
        def pointSize(self): return int(round(self._size))
        def pointSizeF(self): return float(self._size)
        def family(self): return self._family

    QFont = _DummyFont

    class QColor:
        def __init__(self, *a, **k): pass
        def setAlpha(self, *a): pass

    class QTextCharFormat:
        def __init__(self, *a, **k): pass
        def setForeground(self, *a): pass
        def setBackground(self, *a): pass
        def setToolTip(self, *a): pass

    class _DummyCursor:
        class MoveOperation:
            Left = 0
            Start = 1

        class MoveMode:
            MoveAnchor = 0
            KeepAnchor = 1

    QTextCursor = _DummyCursor

    class _DummyTimer:
        def __init__(self, *args, **kwargs):
            self.timeout = _BoundSignal()
        def setSingleShot(self, *a): pass
        def setInterval(self, *a): pass
        def start(self, *a): pass
        def stop(self): pass

    QTimer = _DummyTimer

    class QUrl:
        def __init__(self, *a): pass

    def pyqtSignal(*args, **kwargs):
        return _SignalDescriptor()

from .live_preview import PreviewRenderer
from .typewriter_mode import center_cursor_in_viewport
from .spellcheck import OfflineSpellChecker, SpellCheckHighlighter
from ..analysis.stats import compute_text_statistics
from ..analysis.readability_linter import ReadabilityStyleLinter, HIGHLIGHT_COLORS
from ..core.review_comments import ReviewManager, ReviewComment
from ..core.security import PathSecurity, SecurityError

# Lazy/defensive FindReplaceBar import
try:
    from ..ui.find_replace import FindReplaceBar
except Exception:
    FindReplaceBar = None

# WebEngine classes resolved via PySide6-first qt_compat
QWebEngineView = (
    QtWebEngineWidgets.QWebEngineView
    if (WEBENGINE_AVAILABLE and QtWebEngineWidgets is not None)
    else None
)
QWebEngineSettings = (
    QtWebEngineCore.QWebEngineSettings
    if (WEBENGINE_AVAILABLE and QtWebEngineCore is not None)
    else None
)


# ==============================================================================
# Notion-Style Slash Commands Registry (Pure-Python, Markdown + LaTeX)
# ==============================================================================

SLASH_COMMANDS: Dict[str, Dict[str, str]] = {
    "/table": {
        "label": "Table",
        "description": "Insert a structured 3-column table",
        "markdown": (
            "\n| Column 1 | Column 2 | Column 3 |\n"
            "| :--- | :---: | ---: |\n"
            "| Value A | 0.95 | 120 |\n"
            "| Value B | 0.98 | 85 |\n"
        ),
        "latex": (
            "\n\\begin{table}[htbp]\n"
            "  \\centering\n"
            "  \\caption{Summary of Results}\n"
            "  \\label{tab:results}\n"
            "  \\begin{tabular}{l c r}\n"
            "    \\toprule\n"
            "    Column 1 & Column 2 & Column 3 \\\\\n"
            "    \\midrule\n"
            "    Value A & 0.95 & 120 \\\\\n"
            "    Value B & 0.98 & 85 \\\\\n"
            "    \\bottomrule\n"
            "  \\end{tabular}\n"
            "\\end{table}\n"
        ),
    },
    "/equation": {
        "label": "Equation",
        "description": "Insert a display mathematical equation",
        "markdown": "\n$$\nE = mc^2\n$$\n",
        "latex": (
            "\n\\begin{equation}\n"
            "  E = mc^2\n"
            "  \\label{eq:energy}\n"
            "\\end{equation}\n"
        ),
    },
    "/figure": {
        "label": "Figure",
        "description": "Insert a figure block with caption",
        "markdown": "\n![Figure caption](figures/figure.png)\n",
        "latex": (
            "\n\\begin{figure}[htbp]\n"
            "  \\centering\n"
            "  \\includegraphics[width=0.8\\linewidth]{figures/figure.png}\n"
            "  \\caption{Figure caption}\n"
            "  \\label{fig:example}\n"
            "\\end{figure}\n"
        ),
    },
    "/citation": {
        "label": "Citation",
        "description": "Insert an inline bibliographic citation",
        "markdown": "[@citekey]",
        "latex": "\\cite{citekey}",
    },
    "/mermaid": {
        "label": "Mermaid Diagram",
        "description": "Insert a Mermaid flowchart diagram",
        "markdown": (
            "\n\n```mermaid\n"
            "flowchart TD\n"
            "    A[Input] --> B[Process]\n"
            "    B --> C[Output]\n"
            "```\n\n"
        ),
        "latex": (
            "\n% Mermaid flowchart block (export/render via Multi-Writer)\n"
            "\\begin{figure}[htbp]\n"
            "  \\centering\n"
            "  \\fbox{Diagram placeholder: Input $\\rightarrow$ Process $\\rightarrow$ Output}\n"
            "  \\caption{Workflow diagram}\n"
            "  \\label{fig:workflow}\n"
            "\\end{figure}\n"
        ),
    },
    "/callout": {
        "label": "Callout Box",
        "description": "Insert a highlighted note callout",
        "markdown": "\n> [!NOTE]\n> Key insight or methodological note here.\n",
        "latex": (
            "\n\\begin{tcolorbox}[title=Note]\n"
            "  Key insight or methodological note here.\n"
            "\\end{tcolorbox}\n"
        ),
    },
    "/todo": {
        "label": "TODO Item",
        "description": "Insert a draft TODO marker / checklist item",
        "markdown": "- [ ] TODO: ",
        "latex": "\\todo{TODO: }",
    },
    "/footnote": {
        "label": "Footnote",
        "description": "Insert a numbered footnote",
        "markdown": "[^1]\n\n[^1]: Footnote explanation.",
        "latex": "\\footnote{Footnote explanation.}",
    },
    "/pagebreak": {
        "label": "Page Break",
        "description": "Insert a manual page break",
        "markdown": "\n\\newpage\n",
        "latex": "\n\\clearpage\n",
    },
    "/landscape": {
        "label": "Landscape Section Break",
        "description": "Start a landscape-oriented page section (Word, LaTeX, Preview)",
        "markdown": "\n\n<!-- section:landscape -->\n\n",
        "latex": "\n\n\\begin{landscape}\n\n",
    },
    "/portrait": {
        "label": "Portrait Section Break",
        "description": "Return to portrait page orientation (Word, LaTeX, Preview)",
        "markdown": "\n\n<!-- section:portrait -->\n\n",
        "latex": "\n\n\\end{landscape}\n\n",
    },
}


def expand_slash_command(cmd: str, *, mode: str = "markdown") -> Optional[str]:
    """
    Expand a registered Notion-style slash command (e.g. `/table`, `/equation`, `/figure`,
    `/citation`, `/mermaid`, `/callout`, `/todo`, `/footnote`, `/pagebreak`, `/landscape`,
    `/portrait`) into its Markdown or LaTeX snippet. Returns `None` if unknown.
    """
    if not cmd:
        return None
    norm = str(cmd).strip().lower()
    if not norm.startswith("/"):
        norm = "/" + norm
    entry = SLASH_COMMANDS.get(norm)
    if entry is None:
        return None
    target_mode = "latex" if str(mode or "").strip().lower() == "latex" else "markdown"
    return entry.get(target_mode)


def get_slash_command_candidates(text_before_cursor: str) -> Tuple[str, List[str]]:
    """
    Detect an active `/command` trigger at the start of a line or after whitespace
    (never inside URLs like `https://...` or relative paths like `figures/img`).
    Returns `(matched_prefix_with_slash, sorted_matching_commands)`.
    """
    if not text_before_cursor:
        return ("", [])
    m = re.search(r"(?:^|[\s\n])(/([a-zA-Z]*))$", text_before_cursor)
    if not m:
        return ("", [])
    token = m.group(1).lower()
    matches = sorted(k for k in SLASH_COMMANDS.keys() if k.startswith(token))
    return (m.group(1), matches)


# ==============================================================================
# Sentence / Paragraph Focus Dimming Helper (Pure-Python, Testable)
# ==============================================================================

_FOCUS_VALID_MODES = ("off", "sentence", "paragraph")
_FOCUS_ABBREV_RE = re.compile(
    r"\b(?:Dr|Mr|Mrs|Ms|Prof|Sr|Jr|St|vs|etc|Fig|Figs|Eq|Eqs|No|Vol|Ch|Sec|Ref|Refs|cf|al|e\.g|i\.e)\.",
    re.IGNORECASE,
)


def compute_focus_span(text: str, cursor_pos: int, mode: str) -> Optional[Tuple[int, int]]:
    """
    Compute the `(start, end)` character span of the active sentence or paragraph
    surrounding `cursor_pos`. Returns `None` when `mode == "off"` or `text` is empty.
    """
    norm_mode = str(mode or "off").strip().lower()
    if norm_mode == "off" or not text:
        return None
    if norm_mode not in _FOCUS_VALID_MODES:
        raise ValueError(f"Invalid focus dimming mode {mode!r}; expected one of {_FOCUS_VALID_MODES}")

    n = len(text)
    pos = max(0, min(int(cursor_pos), n))

    if norm_mode == "paragraph":
        # Find paragraph boundaries delimited by blank lines (\r?\n[ \t]*\r?\n)
        breaks = [(m.start(), m.end()) for m in re.finditer(r"\r?\n[ \t]*\r?\n", text)]
        start = 0
        end = n
        for b_start, b_end in breaks:
            if b_end <= pos:
                start = b_end
            elif b_start >= pos:
                end = b_start
                break
            else:
                # Cursor sits directly inside blank separator; anchor to preceding paragraph if non-empty
                end = b_start
                break
        return (start, max(start, end))

    # Sentence mode: protect common abbreviations & decimal points before locating terminators
    chars = list(text)
    for m in _FOCUS_ABBREV_RE.finditer(text):
        for i in range(m.start(), m.end()):
            if chars[i] == ".":
                chars[i] = "_"
    for m in re.finditer(r"\d\.\d", text):
        chars[m.start() + 1] = "_"
    safe = "".join(chars)

    boundaries: List[Tuple[int, int]] = []
    cur = 0
    for m in re.finditer(r"[.!?]+(?=\s|$)|\n[ \t]*\n", safe):
        seg_end = m.end() if safe[m.start()] in ".!?" else m.start()
        if seg_end >= cur:
            boundaries.append((cur, seg_end))
        cur = m.end()
    if cur <= n:
        boundaries.append((cur, n))

    for s_start, s_end in boundaries:
        # Trim leading whitespace so highlight/focus snaps cleanly onto sentence text
        while s_start < s_end and text[s_start].isspace():
            s_start += 1
        if s_start <= pos <= s_end:
            return (s_start, s_end)

    # Fallback: nearest sentence span containing or preceding cursor
    for s_start, s_end in reversed(boundaries):
        if s_start <= pos:
            while s_start < s_end and text[s_start].isspace():
                s_start += 1
            return (s_start, s_end)
    return (0, n)


# ==============================================================================
# Inline Citation, Cross-Reference, LaTeX Environment/Image & Slash Autocomplete
# ==============================================================================

LATEX_ENVIRONMENTS: Tuple[str, ...] = (
    "abstract", "alertblock", "algorithm", "algorithmic", "align", "align*",
    "axis", "bmatrix", "block", "cases", "center", "comment", "corollary",
    "definition", "description", "document", "enumerate", "equation",
    "equation*", "exampleblock", "figure", "figure*", "flalign", "frame",
    "framed", "gather", "gather*", "itemize", "lemma", "longtable",
    "lstlisting", "matrix", "minipage", "multicols", "multline", "pmatrix",
    "proof", "proposition", "quote", "remark", "subfigure", "subequations",
    "table", "table*", "tabular", "tabularx", "tcolorbox", "theorem",
    "tikzpicture", "verbatim", "vmatrix", "wrapfigure",
)

LATEX_COMMON_COMMANDS: Tuple[str, ...] = (
    "abstract", "addbibresource", "added", "alpha", "appendix", "approx",
    "author", "autocite", "autocites", "autoref", "begin", "beta",
    "bibliography", "bibliographystyle", "bm", "bottomrule", "caption",
    "centering", "chapter", "cite", "citep", "cites", "citet", "clearpage",
    "Cref", "cref", "date", "deleted", "delta", "Delta", "documentclass",
    "emph", "end", "epsilon", "eqref", "footnote", "frac", "gamma", "Gamma",
    "geq", "hline", "href", "include", "includegraphics", "infty", "input",
    "int", "item", "label", "lambda", "Lambda", "left", "leq", "lim",
    "maketitle", "mathbb", "mathbf", "mathcal", "mathrm", "midrule", "mu",
    "neq", "newpage", "omega", "Omega", "pageref", "paragraph", "parencite",
    "parencites", "partial", "phi", "Phi", "pi", "pm", "printbibliography",
    "psi", "Psi", "ref", "renewcommand", "right", "section", "section*",
    "sigma", "Sigma", "SI", "sqrt", "subfile", "subsection", "subsection*",
    "subsubsection", "sum", "tableofcontents", "tau", "text", "textbf",
    "textcite", "textcites", "textit", "texttt", "theta", "Theta", "times",
    "title", "todo", "toprule", "underline", "url", "usepackage", "vec",
)

_IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".pdf", ".svg", ".eps", ".webp"})


def build_environment_snippet(env_name: str) -> str:
    """Build auto-closing snippet inserted after `\\begin{` for `env_name`."""
    clean = str(env_name or "").strip()
    return f"{clean}}}\n  \n\\end{{{clean}}}"


def discover_project_images(project_dir: Optional[str]) -> List[str]:
    """
    Safely discover project image paths inside `project_dir` (checking `assets/`,
    `figures/`, `images/`, and root `project_dir`) using symlink-safe containment.
    Returns sorted POSIX relative paths.
    """
    if not project_dir or not os.path.isdir(project_dir):
        return []
    real_base = os.path.realpath(project_dir)
    found: List[str] = []
    seen = set()

    search_roots = [
        real_base,
        os.path.join(real_base, "assets"),
        os.path.join(real_base, "figures"),
        os.path.join(real_base, "images"),
    ]
    for root_dir in search_roots:
        if not os.path.isdir(root_dir):
            continue
        try:
            PathSecurity.safe_join(real_base, os.path.relpath(root_dir, real_base))
        except (SecurityError, ValueError):
            continue
        for dirpath, dirnames, filenames in os.walk(root_dir):
            # Prune hidden/build directories
            dirnames[:] = sorted(
                d for d in dirnames
                if not d.startswith(".") and d not in ("__pycache__", "node_modules", "build")
            )
            for fname in sorted(filenames):
                ext = os.path.splitext(fname)[1].lower()
                if ext not in _IMAGE_EXTENSIONS:
                    continue
                full = os.path.join(dirpath, fname)
                try:
                    rel = os.path.relpath(full, real_base)
                    PathSecurity.safe_join(real_base, rel)
                except (SecurityError, ValueError):
                    continue
                posix_rel = rel.replace("\\", "/")
                if posix_rel not in seen:
                    seen.add(posix_rel)
                    found.append(posix_rel)
    found.sort(key=lambda s: (s.lower(), s))
    return found


# Linear-time non-backtracking trigger regexes (zero nested quantifiers -> immune to ReDoS)
_MD_CITE_TRIGGER_RE = re.compile(
    r"\[@([^\]\n]*)$"
)
_PLURAL_CITE_TRIGGER_RE = re.compile(
    r"\\(parencites|textcites|autocites|cites)\*?"
    r"(?:\s*\([^)\n]*\)){0,2}"
    r"(?:\s*\[[^\]\n]*\]){0,2}\s*\{([^{}\n]*)$",
    re.IGNORECASE,
)
_SINGLE_CITE_TRIGGER_RE = re.compile(
    r"\\(parencite|textcite|autocite|citep|citet|cite)\*?"
    r"(?:\s*\[[^\]\n]*\]){0,2}\s*\{([^{}\n]*)$",
    re.IGNORECASE,
)
_REF_TRIGGER_RE = re.compile(
    r"\\(eqref|autoref|pageref|cref|Cref|ref)\{([^{}\n]*)$"
)
_VALID_KEY_PREFIX_RE = re.compile(r"^[a-zA-Z0-9_:\-\.]*$")
_BEGIN_ENV_TRIGGER_RE = re.compile(r"\\begin\{([a-zA-Z0-9*_\-]*)$")
_INCLUDEGRAPHICS_TRIGGER_RE = re.compile(
    r"\\includegraphics\*?(?:\s*\[[^\]]*\])?\s*\{([^{}\n]*)$"
)
_LATEX_CMD_TRIGGER_RE = re.compile(r"(?<!\\)\\([a-zA-Z]{2,})$")


def _extract_trailing_key_prefix(group_body: str, *, sep: str = ",") -> Optional[str]:
    """Extract the trailing citation/label prefix in O(N) time with zero regex backtracking."""
    if sep == ";":
        # Markdown multi-citations: [@key1; @pre or [@pre
        parts = re.split(r"[;,]\s*@", group_body)
        tail = parts[-1]
    else:
        tail = group_body.rsplit(",", 1)[-1].lstrip()
    if _VALID_KEY_PREFIX_RE.fullmatch(tail):
        return tail
    return None


def get_completion_candidates(
    text_before_cursor: str,
    references: Optional[Dict[str, str]],
    full_text: str = "",
    *,
    project_dir: Optional[str] = None,
    enable_slash: bool = True,
) -> Tuple[str, str, List[str]]:
    """
    Detect an active inline citation, cross-reference, LaTeX environment, project image,
    LaTeX command, or Notion-style slash trigger immediately before the cursor and return
    `(trigger, prefix, sorted_matches)`.

    Supported triggers:
    - Markdown / Pandoc citations: `[@` (including multi-citations `[@key1; @pre`)
    - Natbib & BibLaTeX singular: `\\cite{`, `\\citep{`, `\\citet{`, `\\parencite{`,
      `\\textcite{`, `\\autocite{` (with optional `[pre][post]` args & comma-separated keys)
    - BibLaTeX plural multi-cite: `\\cites{`, `\\parencites{`, `\\textcites{`, `\\autocites{`
    - Cross-references: `\\ref{`, `\\eqref{`, `\\autoref{`, `\\cref{`, `\\Cref{`, `\\pageref{`
    - LaTeX environments: `\\begin{` (auto-closing `\\end{...}` on apply)
    - Project graphics paths: `\\includegraphics{` (scanning `assets/` & `figures/` in `project_dir`)
    - Notion-style slash commands: `/` (at start of line or after whitespace)
    - Common LaTeX commands: `\\cmd` (2+ letters)
    """
    before = (text_before_cursor or "")[-512:]
    if not before:
        return ("", "", [])

    def _filter_sorted(items, prefix: str, *, contains: bool = False) -> List[str]:
        p_low = prefix.lower()
        seen = set()
        out: List[str] = []
        for raw in items:
            key = str(raw).strip()
            if not key or key in seen:
                continue
            k_low = key.lower()
            matched = (p_low in k_low) if (contains and p_low) else k_low.startswith(p_low)
            if matched:
                seen.add(key)
                out.append(key)
        out.sort(key=lambda s: (0 if s.lower().startswith(p_low) else 1, s.lower(), s))
        return out

    ref_keys = list(references.keys()) if isinstance(references, dict) else (list(references) if references else [])

    # 1. Markdown Pandoc citation trigger: [@...
    m_md = _MD_CITE_TRIGGER_RE.search(before)
    if m_md:
        prefix = _extract_trailing_key_prefix(m_md.group(1), sep=";")
        if prefix is not None:
            return ("[@", prefix, _filter_sorted(ref_keys, prefix))

    # 2. BibLaTeX plural multi-cite commands (\parencites, \textcites, \autocites, \cites)
    #    Handles multiple preceding {key1}[pre]{key2} groups linearly via bounded scan
    m_pl = _PLURAL_CITE_TRIGGER_RE.search(before)
    if not m_pl and "\\" in before and "{" in before:
        last_brace = before.rfind("{")
        if last_brace != -1 and "}" not in before[last_brace:]:
            tail_body = before[last_brace + 1 :]
            if "\n" not in tail_body:
                head_before = before[:last_brace]
                m_pl_cmd = re.search(
                    r"\\(parencites|textcites|autocites|cites)\*?(?:[^{}\n]*\{[^{}\n]*\})*[^\\{}\n]*$",
                    head_before,
                    re.IGNORECASE,
                )
                if m_pl_cmd:
                    prefix = _extract_trailing_key_prefix(tail_body, sep=",")
                    if prefix is not None:
                        return (f"\\{m_pl_cmd.group(1).lower()}{{", prefix, _filter_sorted(ref_keys, prefix))
    if m_pl:
        cmd = m_pl.group(1).lower()
        prefix = _extract_trailing_key_prefix(m_pl.group(2), sep=",")
        if prefix is not None:
            return (f"\\{cmd}{{", prefix, _filter_sorted(ref_keys, prefix))

    # 3. Standard / Natbib / BibLaTeX singular cite commands (\cite, \citep, \citet, \parencite, \textcite, \autocite)
    m_sg = _SINGLE_CITE_TRIGGER_RE.search(before)
    if m_sg:
        cmd = m_sg.group(1).lower()
        prefix = _extract_trailing_key_prefix(m_sg.group(2), sep=",")
        if prefix is not None:
            return (f"\\{cmd}{{", prefix, _filter_sorted(ref_keys, prefix))

    # 4. Cross-reference triggers (\ref{, \eqref{, \autoref{, \cref{, \Cref{, \pageref{)
    m_ref = _REF_TRIGGER_RE.search(before)
    if m_ref:
        cmd = m_ref.group(1)
        prefix = _extract_trailing_key_prefix(m_ref.group(2), sep=",")
        if prefix is not None:
            uncommented = re.sub(r"(?<!\\)%[^\n]*", "", full_text or "")
            labels = re.findall(r"\\label\{([^}]+)\}", uncommented)
            return (f"\\{cmd}{{", prefix, _filter_sorted(labels, prefix))

    # 5. LaTeX \begin{...} environment trigger
    m_env = _BEGIN_ENV_TRIGGER_RE.search(before)
    if m_env:
        prefix = m_env.group(1)
        return ("\\begin{", prefix, _filter_sorted(LATEX_ENVIRONMENTS, prefix))

    # 6. LaTeX \includegraphics{...} project image paths
    m_img = _INCLUDEGRAPHICS_TRIGGER_RE.search(before)
    if m_img:
        prefix = m_img.group(1)
        imgs = discover_project_images(project_dir)
        return ("\\includegraphics{", prefix, _filter_sorted(imgs, prefix, contains=True))

    # 7. Notion-style Slash / Commands
    if enable_slash:
        slash_prefix, slash_matches = get_slash_command_candidates(before)
        if slash_prefix and slash_matches:
            return ("/", slash_prefix, slash_matches)

    # 8. Common LaTeX commands (\sec -> section, etc.)
    m_cmd = _LATEX_CMD_TRIGGER_RE.search(before)
    if m_cmd:
        prefix = m_cmd.group(1)
        cmd_matches = _filter_sorted(LATEX_COMMON_COMMANDS, prefix)
        if cmd_matches:
            return ("\\", prefix, cmd_matches)

    return ("", "", [])


def _resolve_find_replace_bar():
    global FindReplaceBar
    if FindReplaceBar is None:
        try:
            from ..ui.find_replace import FindReplaceBar as _FRB
            FindReplaceBar = _FRB
        except Exception:
            return None
    return FindReplaceBar


class OverleafMarkdownEditor(QWidget):
    text_changed = pyqtSignal()
    request_citation_picker = pyqtSignal()
    send_to_latex = pyqtSignal(str)
    comment_added = pyqtSignal(object)
    request_add_comment = pyqtSignal(str, int)
    template_gallery_requested = pyqtSignal()

    DEFAULT_FONT_SIZE = 11
    MIN_FONT_SIZE = 8
    MAX_FONT_SIZE = 72

    def __init__(self, parent=None):
        super().__init__(parent)
        self.references_dict: Dict[str, str] = {}
        self.view_mode = "split"  # 'split', 'editor', 'preview'
        self._is_dark_theme: bool = True
        self._font_family: str = "JetBrains Mono"
        self._font_size: float = float(self.DEFAULT_FONT_SIZE)
        self._last_rendered_hash = None
        self._web_page_loaded = False
        self._typewriter_mode: bool = False
        self._completion_context: Tuple[str, str, List[str]] = ("", "", [])
        self._completer = None
        self._completer_model = None
        self._project_root: Optional[str] = None
        self._active_doc_id: str = "active_document"
        self._focus_dimming_mode: str = "off"
        self._active_focus_span: Optional[Tuple[int, int]] = None
        self._readability_overlay_enabled: bool = False
        self._last_readability_report: Optional[Dict[str, Any]] = None
        self._spellcheck_enabled: bool = False
        self._linter = ReadabilityStyleLinter()
        self._spellchecker = OfflineSpellChecker(load_system_dict=True)
        self._review_manager: Optional[ReviewManager] = None
        self._local_comments: List[ReviewComment] = []

        self._main_layout = QVBoxLayout(self)
        self._main_layout.setContentsMargins(0, 0, 0, 0)
        self._main_layout.setSpacing(0)

        # Compact, horizontally scrollable single-row toolbar (zero min-width bloat)
        self.toolbar_scroll = QScrollArea()
        self.toolbar_scroll.setObjectName("MarkdownToolbarScroll")
        self.toolbar_scroll.setWidgetResizable(True)
        self.toolbar_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.toolbar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.toolbar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.toolbar_scroll.setFixedHeight(36)
        self.toolbar_scroll.setMinimumWidth(0)

        self.toolbar_container = QWidget()
        self.toolbar_container.setObjectName("MarkdownToolbar")
        self.toolbar = QHBoxLayout(self.toolbar_container)
        self.toolbar.setContentsMargins(6, 2, 6, 2)
        self.toolbar.setSpacing(4)

        # SIL OFL 1.1 Commercial-Safe Font Picker & Full 8-72 pt (plus custom) Size ComboBox
        self.cb_font = QComboBox()
        self.cb_font.setObjectName("MarkdownFontCombo")
        self.cb_font.setToolTip("Select SIL OFL 1.1 / Apache-2.0 Commercial-Safe Font Family")
        self.cb_font.addItems(get_font_families(include_aliases=True))
        self.cb_font.setCurrentText(self._font_family)
        self.cb_font.currentTextChanged.connect(self.set_font_family)

        self.cb_font_size = QComboBox()
        self.cb_font_size.setObjectName("MarkdownFontSizeCombo")
        self.cb_font_size.setToolTip("Font Size (8–72 pt, editable for custom sizes)")
        self.cb_font_size.setEditable(True)
        self.cb_font_size.addItems(list(FONT_SIZE_LABELS))
        self.cb_font_size.setCurrentText(format_font_size_label(self._font_size))
        self.cb_font_size.currentTextChanged.connect(self._on_font_size_changed)

        # Formatting actions
        btn_bold = QPushButton("𝐁")
        btn_bold.setToolTip("Bold (**text**)")
        btn_bold.setFixedWidth(28)
        btn_bold.clicked.connect(lambda: self._wrap_selection("**", "**"))

        btn_italic = QPushButton("𝐼")
        btn_italic.setToolTip("Italic (*text*)")
        btn_italic.setFixedWidth(28)
        btn_italic.clicked.connect(lambda: self._wrap_selection("*", "*"))

        self.btn_inline_code = QPushButton("` Inline Code")
        self.btn_inline_code.setObjectName("MarkdownInlineCodeBtn")
        self.btn_inline_code.setToolTip("Insert or wrap selection as Inline Code (`code`)")
        self.btn_inline_code.clicked.connect(lambda _checked=False: self.insert_inline_code())

        self.btn_code_block = QPushButton("💻 Code Block")
        self.btn_code_block.setObjectName("MarkdownCodeBlockBtn")
        self.btn_code_block.setToolTip("Insert Fenced 10 pt Monospace Code Block (40+ Languages)")
        self.btn_code_block.clicked.connect(lambda _checked=False: self.insert_code_block())

        self.btn_symbol_picker = QPushButton("Ω Symbols")
        self.btn_symbol_picker.setObjectName("MarkdownSymbolPickerBtn")
        self.btn_symbol_picker.setToolTip("Open Unified 360+ 12-Category Symbol Picker")
        self.btn_symbol_picker.clicked.connect(lambda _checked=False: self.open_symbol_picker(show_modal=True))

        btn_math = QPushButton("∑ Math")
        btn_math.setToolTip("Insert LaTeX Math ($...$)")
        btn_math.clicked.connect(self._insert_math)

        btn_cite = QPushButton("📎 @Cite")
        btn_cite.setToolTip("Insert Citation (Ctrl+Shift+C)")
        btn_cite.clicked.connect(self.request_citation_picker.emit)

        btn_image = QPushButton("🖼️ Image")
        btn_image.setToolTip("Insert Markdown Image (![alt](path))")
        btn_image.clicked.connect(self._insert_image)

        btn_diagram = QPushButton("📊 Mermaid")
        btn_diagram.setToolTip("Insert Mermaid Diagram")
        btn_diagram.clicked.connect(self._insert_mermaid)

        btn_table = QPushButton("▦ Table")
        btn_table.setToolTip("Insert Markdown Table")
        btn_table.clicked.connect(lambda _checked=False: self._insert_table())

        self.btn_templates = QPushButton("📑 Templates")
        self.btn_templates.setToolTip("Open Cross-Editor Template Library (Journals, Manuals, CV, Letters, Tables & Figures)")
        self.btn_templates.clicked.connect(lambda _checked=False: self.template_gallery_requested.emit())

        btn_find = QPushButton("🔍 Find")
        btn_find.setToolTip("Find & Replace (Ctrl+F / Ctrl+H)")
        btn_find.clicked.connect(lambda _checked=False: self.open_find(False))

        self.cb_focus = QComboBox()
        self.cb_focus.setToolTip("Focus Dimming (Off / Sentence / Paragraph)")
        self.cb_focus.addItems(["Focus: Off", "Focus: Sentence", "Focus: Paragraph"])
        self.cb_focus.currentTextChanged.connect(self._on_focus_combo_changed)

        self.btn_readability = QPushButton("📊 Readability")
        self.btn_readability.setCheckable(True)
        self.btn_readability.setToolTip("Toggle Hemingway / Style Readability Overlay")
        self.btn_readability.toggled.connect(self.set_readability_overlay)

        self.btn_spellcheck = QPushButton("✓ Spell")
        self.btn_spellcheck.setCheckable(True)
        self.btn_spellcheck.setToolTip("Toggle Live Inline Spellcheck")
        self.btn_spellcheck.toggled.connect(self.set_spellcheck_enabled)

        self.btn_comment = QPushButton("💬 Comment")
        self.btn_comment.setToolTip("Add Margin Comment at Current Line / Selection")
        self.btn_comment.clicked.connect(self._prompt_add_comment)

        btn_send_latex = QPushButton("🔬 To LaTeX")
        btn_send_latex.setToolTip("Convert this Markdown document to LaTeX and open in LaTeX Editor")
        btn_send_latex.clicked.connect(self._emit_send_to_latex)

        self.cb_view = QComboBox()
        self.cb_view.addItems(["Split View (Overleaf)", "Editor Only", "Preview Only"])
        self.cb_view.currentTextChanged.connect(self._on_view_mode_changed)

        self.toolbar.addWidget(self.cb_font)
        self.toolbar.addWidget(self.cb_font_size)
        self.toolbar.addWidget(self._make_divider())
        self.toolbar.addWidget(btn_bold)
        self.toolbar.addWidget(btn_italic)
        self.toolbar.addWidget(self.btn_inline_code)
        self.toolbar.addWidget(self.btn_code_block)
        self.toolbar.addWidget(self._make_divider())
        self.toolbar.addWidget(self.btn_symbol_picker)
        self.toolbar.addWidget(btn_math)
        self.toolbar.addWidget(btn_cite)
        self.toolbar.addWidget(btn_image)
        self.toolbar.addWidget(btn_diagram)
        self.toolbar.addWidget(btn_table)
        self.toolbar.addWidget(self.btn_templates)
        self.toolbar.addWidget(self._make_divider())
        self.toolbar.addWidget(self.cb_focus)
        self.toolbar.addWidget(self.btn_readability)
        self.toolbar.addWidget(self.btn_spellcheck)
        self.toolbar.addWidget(self.btn_comment)
        self.toolbar.addWidget(self._make_divider())
        self.toolbar.addWidget(btn_find)
        self.toolbar.addWidget(btn_send_latex)
        self.toolbar.addStretch()
        self.toolbar.addWidget(self.cb_view)

        self.toolbar_scroll.setWidget(self.toolbar_container)
        self._main_layout.addWidget(self.toolbar_scroll)

        # Editor
        self.editor = QPlainTextEdit()
        self._apply_editor_font()
        try:
            self.editor.document().setDocumentMargin(12)
        except Exception as exc:
            log_suppressed(_logger, "Could not set Markdown editor document margin", exc)
        self.editor.setPlaceholderText("Write your manuscript, LaTeX math, or type / for slash commands...")
        self.editor.textChanged.connect(self._on_text_modified)
        self.editor.cursorPositionChanged.connect(self._on_cursor_moved)

        # Live Inline Spellcheck Highlighter (off until toggled)
        self._spell_highlighter = SpellCheckHighlighter(
            self.editor.document(),
            spellchecker=self._spellchecker,
            enabled=False,
        )

        # Inline Citation & Cross-Reference Completer (Ctrl+Space + typing trigger)
        self._init_completer()

        # Inline Find & Replace Bar (attached to self.editor)
        self.find_bar = None
        frb_cls = _resolve_find_replace_bar()
        if frb_cls is not None:
            try:
                self.find_bar = frb_cls(editor=self.editor, parent=self)
                self._main_layout.addWidget(self.find_bar)
            except Exception:
                self.find_bar = None

        # Splitter (Editor on left, Live Preview on right)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.editor)

        # Offscreen WebEngine guard: only instantiate Chromium QWebEngineView on a real GUI
        # display; under QT_QPA_PLATFORM=offscreen or missing Addons, use QTextBrowser safely.
        use_webengine = can_use_webengine() and QWebEngineView is not None
        if use_webengine:
            try:
                self.preview_view = QWebEngineView()
            except Exception:
                self.preview_view = QTextBrowser()
                self.preview_view.setOpenExternalLinks(True)
            else:
                try:
                    # Lock down embedded WebEngine against remote fetches, popups, and plugins
                    if QWebEngineSettings is not None:
                        settings = self.preview_view.settings()
                        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
                        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
                        settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, False)
                except Exception as exc:
                    log_suppressed(_logger, "Could not configure WebEngine sandbox attributes", exc)
        else:
            self.preview_view = QTextBrowser()
            self.preview_view.setOpenExternalLinks(True)

        self.splitter.addWidget(self.preview_view)
        self.splitter.setSizes([550, 550])
        self._main_layout.addWidget(self.splitter)

        # Status Bar / Metrics Bar
        self.stats_bar_widget = QWidget()
        self.stats_bar_widget.setObjectName("MarkdownStatsBar")
        self.stats_bar = QHBoxLayout(self.stats_bar_widget)
        self.stats_bar.setContentsMargins(8, 3, 8, 3)
        self.lbl_stats = QLabel("Words: 0 | Chars: 0 | Reading: 0.0 min | Grade: 0.0")
        self.stats_bar.addWidget(self.lbl_stats)
        self.stats_bar.addStretch()
        self._main_layout.addWidget(self.stats_bar_widget)

        # Coalesce rapid keystrokes: 250ms HTML preview vs 500ms heavier readability/stats pass
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.timeout.connect(self._update_preview)

        # Debounced heavy readability stats timer (500ms)
        self.stats_timer = QTimer(self)
        self.stats_timer.setSingleShot(True)
        self.stats_timer.timeout.connect(self._update_full_stats)

        self.apply_theme(self._is_dark_theme)

    @staticmethod
    def _make_divider() -> QFrame:
        div = QFrame()
        div.setFrameShape(QFrame.Shape.VLine)
        div.setFixedWidth(1)
        div.setFixedHeight(18)
        return div

    def _apply_editor_font(self) -> None:
        fam = getattr(self, "_font_family", "JetBrains Mono") or "Consolas"
        pt = float(getattr(self, "_font_size", self.DEFAULT_FONT_SIZE))
        font = QFont(fam, int(round(pt)))
        if hasattr(font, "setPointSizeF"):
            font.setPointSizeF(pt)
        self.editor.setFont(font)

    def set_font_family(self, family: str) -> str:
        """Select a commercial-safe SIL OFL 1.1 / system font family for the Markdown editor."""
        clean = str(family or "").strip() or "JetBrains Mono"
        self._font_family = clean
        if hasattr(self, "cb_font") and self.cb_font is not None:
            self.cb_font.blockSignals(True)
            self.cb_font.setCurrentText(clean)
            self.cb_font.blockSignals(False)
        self._apply_editor_font()
        return self._font_family

    def get_font_family(self) -> str:
        return getattr(self, "_font_family", "JetBrains Mono")

    def set_font_size(self, size: Any) -> float:
        """Apply a standard (8-72 pt) or custom point size to the Markdown editor."""
        pt = parse_custom_font_size(size, min_pt=4.0, max_pt=200.0)
        self._font_size = pt
        if hasattr(self, "cb_font_size") and self.cb_font_size is not None:
            self.cb_font_size.blockSignals(True)
            self.cb_font_size.setCurrentText(format_font_size_label(pt))
            self.cb_font_size.blockSignals(False)
        self._apply_editor_font()
        return self._font_size

    def get_font_size(self) -> float:
        return float(getattr(self, "_font_size", self.DEFAULT_FONT_SIZE))

    def _on_font_size_changed(self, size_text: str) -> None:
        try:
            self.set_font_size(size_text)
        except ValueError as exc:
            log_suppressed(_logger, f"Ignored invalid Markdown font size {size_text!r}", exc)

    def insert_inline_code(self, code: Optional[str] = None) -> str:
        """Wrap selection or insert placeholder/text as Markdown inline code (`` `code` ``)."""
        cursor = self.editor.textCursor()
        if code is not None:
            snippet = format_markdown_inline_code(code)
            cursor.insertText(snippet)
            self.editor.setTextCursor(cursor)
            return snippet
        if cursor.hasSelection():
            selected = cursor.selectedText()
            snippet = format_markdown_inline_code(selected)
        else:
            snippet = format_markdown_inline_code("code")
        cursor.insertText(snippet)
        self.editor.setTextCursor(cursor)
        return snippet

    def open_code_block_dialog(
        self,
        *,
        default_language: str = "python",
        initial_code: str = "",
    ) -> CodeBlockDialog:
        """Instantiate a searchable 40-language CodeBlockDialog configured for Markdown."""
        return CodeBlockDialog(
            self,
            mode="markdown",
            default_language=default_language,
            initial_code=initial_code,
        )

    def insert_code_block(
        self,
        language: Optional[str] = None,
        code: Optional[str] = None,
    ) -> str:
        """Insert a fenced 10 pt monospace Markdown code block (opens searchable 40-lang picker when `language` is None)."""
        chosen_lang = language
        chosen_code = code
        if chosen_lang is None:
            dlg = self.open_code_block_dialog(initial_code=chosen_code or "")
            if PYQT_AVAILABLE and hasattr(self, "isVisible") and self.isVisible():
                accepted_val = getattr(getattr(QtWidgets, "QDialog", None), "DialogCode", None)
                acc = accepted_val.Accepted if accepted_val is not None else 1
                if dlg.exec() != acc:
                    return ""
                chosen_lang = dlg.get_language()
                chosen_code = dlg.get_code()
            else:
                chosen_lang = dlg.get_language()
                chosen_code = chosen_code if chosen_code is not None else (dlg.get_code() or "# code")
        block = format_markdown_code_block(chosen_code if chosen_code is not None else "# code", chosen_lang)
        self.insert_text_at_cursor(f"\n{block}\n")
        return block

    def open_symbol_picker(self, *, show_modal: bool = False) -> SymbolPickerDialog:
        """Open the unified 360+ 12-Category Symbol Picker wired to insert Unicode glyphs into Markdown."""
        dlg = SymbolPickerDialog(self, mode="markdown")
        dlg.entry_selected.connect(self.insert_symbol)
        if show_modal and PYQT_AVAILABLE and hasattr(dlg, "exec"):
            dlg.exec()
        return dlg

    def insert_symbol(self, entry: Any) -> str:
        """Insert a `SymbolEntry` (or raw symbol string) as a Unicode glyph into the Markdown editor."""
        rendered = format_symbol_for_editor(entry, mode="markdown")
        if rendered:
            self.insert_text_at_cursor(rendered)
        return rendered

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        """Applies cohesive Dark, Light, or Sepia editorial theme across toolbar, editor, find bar, stats bar, and preview."""
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)

        bar_bg = t["surface"]
        bar_border = t["divider"]
        btn_hover = t["hover_bg"]
        btn_border = t["border"]
        text_fg = t["text"]
        muted_fg = t["text_muted"]
        editor_bg = t["editor_bg"]
        preview_bg = "#faf4e6" if self._theme_mode == "sepia" else ("#0f172a" if self._is_dark_theme else "#ffffff")
        scroll_handle = t["scroll_handle"]

        self.toolbar_scroll.setStyleSheet(
            f"QScrollArea#MarkdownToolbarScroll {{ background-color: {bar_bg}; border: none; border-bottom: 1px solid {bar_border}; }}"
            f"QScrollArea#MarkdownToolbarScroll QScrollBar:horizontal {{ height: 4px; background: transparent; }}"
            f"QScrollArea#MarkdownToolbarScroll QScrollBar::handle:horizontal {{ background: {scroll_handle}; border-radius: 2px; }}"
        )
        if hasattr(self.toolbar_scroll, "viewport"):
            try:
                self.toolbar_scroll.viewport().setStyleSheet(f"background-color: {bar_bg};")
            except Exception as exc:
                log_suppressed(_logger, "Could not theme Markdown toolbar viewport", exc)
        self.toolbar_container.setStyleSheet(
            f"QWidget#MarkdownToolbar {{ background-color: {bar_bg}; color: {text_fg}; }}"
            f"QWidget#MarkdownToolbar QPushButton {{ background-color: transparent; color: {muted_fg}; "
            f"border: 1px solid transparent; border-radius: 5px; padding: 3px 8px; font-size: 11px; font-weight: 500; max-height: 24px; }}"
            f"QWidget#MarkdownToolbar QPushButton:hover {{ background-color: {btn_hover}; color: {text_fg}; border-color: {btn_border}; }}"
            f"QWidget#MarkdownToolbar QPushButton:checked {{ background-color: {t['accent_subtle']}; color: {t['selection_text']}; border-color: {btn_border}; }}"
            f"QWidget#MarkdownToolbar QComboBox {{ background-color: {t['input_bg']}; color: {text_fg}; "
            f"border: 1px solid {btn_border}; border-radius: 5px; padding: 2px 8px; font-size: 11px; max-height: 24px; }}"
            f"QWidget#MarkdownToolbar QFrame {{ background-color: {bar_border}; border: none; }}"
        )
        self.editor.setStyleSheet(
            f"QPlainTextEdit {{ background-color: {editor_bg}; color: {text_fg}; "
            f"border: none; padding: 20px 28px; selection-background-color: {t['selection_bg']}; selection-color: {t['selection_text']}; }}"
        )
        self.stats_bar_widget.setStyleSheet(
            f"QWidget#MarkdownStatsBar {{ background-color: {bar_bg}; border-top: 1px solid {bar_border}; }}"
        )
        self.lbl_stats.setStyleSheet(f"color: {muted_fg}; font-size: 11px; background: transparent;")

        if self.find_bar is not None and hasattr(self.find_bar, "apply_theme"):
            try:
                self.find_bar.apply_theme(self._is_dark_theme, mode=self._theme_mode)
            except TypeError:
                self.find_bar.apply_theme(self._is_dark_theme)
            except Exception as exc:
                log_suppressed(_logger, "Could not theme Markdown find bar", exc)

        if QWebEngineView is not None and isinstance(self.preview_view, QWebEngineView):
            try:
                self.preview_view.page().setBackgroundColor(QColor(preview_bg))
            except Exception as exc:
                log_suppressed(_logger, "Could not set WebEngine preview background color", exc)
        else:
            self.preview_view.setStyleSheet(
                f"QTextBrowser {{ background-color: {preview_bg}; color: {text_fg}; border: none; }}"
            )

        # Force full HTML re-render with updated theme palette
        self._last_rendered_hash = None
        self._web_page_loaded = False
        self._update_preview()
        self._refresh_editor_decorations()

    def open_find(self, show_replace: bool = False) -> None:
        """Opens the inline Find & Replace bar attached to the Markdown editor."""
        if self.find_bar is None:
            frb_cls = _resolve_find_replace_bar()
            if frb_cls is not None:
                try:
                    self.find_bar = frb_cls(editor=self.editor, parent=self)
                    self._main_layout.insertWidget(1, self.find_bar)
                    if hasattr(self.find_bar, "apply_theme"):
                        self.find_bar.apply_theme(self._is_dark_theme)
                except Exception:
                    self.find_bar = None
        if self.find_bar is not None and hasattr(self.find_bar, "open_find"):
            self.find_bar.open_find(show_replace=show_replace)

    def zoom_in(self, step: int = 1) -> int:
        self._font_size = float(min(self.MAX_FONT_SIZE, int(round(self._font_size)) + max(1, int(step))))
        self._apply_editor_font()
        return int(round(self._font_size))

    def zoom_out(self, step: int = 1) -> int:
        self._font_size = float(max(self.MIN_FONT_SIZE, int(round(self._font_size)) - max(1, int(step))))
        self._apply_editor_font()
        return int(round(self._font_size))

    def zoom_reset(self) -> int:
        self._font_size = float(self.DEFAULT_FONT_SIZE)
        self._apply_editor_font()
        return int(round(self._font_size))

    def undo(self) -> None:
        if hasattr(self.editor, "undo"):
            self.editor.undo()

    def redo(self) -> None:
        if hasattr(self.editor, "redo"):
            self.editor.redo()

    def cut(self) -> None:
        if hasattr(self.editor, "cut"):
            self.editor.cut()

    def copy(self) -> None:
        if hasattr(self.editor, "copy"):
            self.editor.copy()

    def paste(self) -> None:
        if hasattr(self.editor, "paste"):
            self.editor.paste()

    def select_all(self) -> None:
        if hasattr(self.editor, "selectAll"):
            self.editor.selectAll()

    def set_references(self, refs: Dict[str, str]):
        self.references_dict = refs
        self._update_preview()

    def set_text(self, text: str, *, preserve_undo: bool = False):
        new_text = text if text is not None else ""
        if self.editor.toPlainText() == new_text:
            return
        self.editor.blockSignals(True)
        replaced_via_cursor = False
        if preserve_undo and hasattr(self.editor, "textCursor"):
            try:
                cursor = self.editor.textCursor()
                if hasattr(cursor, "beginEditBlock") and hasattr(cursor, "select") and QTextCursor is not None:
                    cursor.beginEditBlock()
                    cursor.select(QTextCursor.SelectionType.Document)
                    cursor.insertText(new_text)
                    cursor.endEditBlock()
                    replaced_via_cursor = True
            except Exception:
                replaced_via_cursor = False
        if not replaced_via_cursor:
            self.editor.setPlainText(new_text)
        self.editor.blockSignals(False)
        self._web_page_loaded = False
        self._update_preview()
        self._update_full_stats()
        self._refresh_editor_decorations()

    def set_project_root(self, project_root: Optional[str], doc_id: Optional[str] = None) -> None:
        """Bind editor spellcheck dictionary, style_rules.json, and review_comments.json to `project_root`."""
        self._project_root = os.path.abspath(project_root) if project_root else None
        if doc_id is not None:
            self._active_doc_id = str(doc_id)
        self._linter = ReadabilityStyleLinter(project_root=self._project_root)
        self._spellchecker = OfflineSpellChecker(project_root=self._project_root, load_system_dict=True)
        if hasattr(self, "_spell_highlighter") and self._spell_highlighter is not None:
            self._spell_highlighter.set_spellchecker(self._spellchecker)
        self._review_manager = ReviewManager(self._project_root) if self._project_root else None
        self._refresh_editor_decorations()

    def set_active_doc_id(self, doc_id: str) -> None:
        """Set active document identifier used when recording margin comments."""
        if doc_id:
            self._active_doc_id = str(doc_id)

    def set_focus_dimming(self, mode: str) -> str:
        """Set Sentence / Paragraph Focus Dimming mode (`'off'`, `'sentence'`, or `'paragraph'`)."""
        norm = str(mode or "off").strip().lower()
        if norm not in _FOCUS_VALID_MODES:
            raise ValueError(f"Invalid focus dimming mode {mode!r}; expected one of {_FOCUS_VALID_MODES}")
        self._focus_dimming_mode = norm
        if hasattr(self, "cb_focus") and self.cb_focus is not None:
            idx_map = {"off": 0, "sentence": 1, "paragraph": 2}
            try:
                self.cb_focus.blockSignals(True)
                self.cb_focus.setCurrentIndex(idx_map[norm])
                self.cb_focus.blockSignals(False)
            except Exception as exc:
                log_suppressed(_logger, "Could not update focus dimming selector", exc)
        self._refresh_editor_decorations()
        return self._focus_dimming_mode

    def get_focus_dimming(self) -> str:
        return self._focus_dimming_mode

    def _on_focus_combo_changed(self, text: str) -> None:
        low = (text or "").lower()
        if "sentence" in low:
            self.set_focus_dimming("sentence")
        elif "paragraph" in low:
            self.set_focus_dimming("paragraph")
        else:
            self.set_focus_dimming("off")

    def set_readability_overlay(self, enabled: bool) -> bool:
        """Enable or disable Hemingway / ProWritingAid color-coded readability highlights."""
        self._readability_overlay_enabled = bool(enabled)
        if hasattr(self, "btn_readability") and self.btn_readability is not None:
            try:
                self.btn_readability.blockSignals(True)
                self.btn_readability.setChecked(self._readability_overlay_enabled)
                self.btn_readability.blockSignals(False)
            except Exception as exc:
                log_suppressed(_logger, "Could not sync readability button state", exc)
        self._refresh_editor_decorations()
        return self._readability_overlay_enabled

    def is_readability_overlay_enabled(self) -> bool:
        return bool(self._readability_overlay_enabled)

    def get_readability_report(
        self,
        *,
        spelling_standard: Optional[str] = None,
        custom_rules: Optional[Dict[str, Any]] = None,
        full_project_text: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Run `ReadabilityStyleLinter` on the current Markdown text and return full report."""
        report = self._linter.analyze_text(
            self.editor.toPlainText(),
            spelling_standard=spelling_standard,
            custom_rules=custom_rules,
            full_project_text=full_project_text,
        )
        self._last_readability_report = report
        return report

    def set_spellcheck_enabled(self, enabled: bool) -> bool:
        """Toggle live inline spellcheck highlighting on the Markdown editor."""
        self._spellcheck_enabled = bool(enabled)
        if hasattr(self, "btn_spellcheck") and self.btn_spellcheck is not None:
            try:
                self.btn_spellcheck.blockSignals(True)
                self.btn_spellcheck.setChecked(self._spellcheck_enabled)
                self.btn_spellcheck.blockSignals(False)
            except Exception as exc:
                log_suppressed(_logger, "Could not sync spellcheck button state", exc)
        if hasattr(self, "_spell_highlighter") and self._spell_highlighter is not None:
            self._spell_highlighter.set_enabled(self._spellcheck_enabled)
        return self._spellcheck_enabled

    def is_spellcheck_enabled(self) -> bool:
        return bool(self._spellcheck_enabled)

    def get_spellcheck_issues(self) -> List[Dict[str, Any]]:
        """Return live spellcheck findings for the current document text."""
        return self._spellchecker.check_text(self.editor.toPlainText())

    def apply_slash_command(self, cmd: str) -> bool:
        """Expand a Notion-style slash command (e.g., `/table`, `/callout`) at the cursor."""
        snippet = expand_slash_command(cmd, mode="markdown")
        if snippet is None:
            return False
        self.insert_text_at_cursor(snippet)
        return True

    def add_margin_comment(
        self,
        text: str,
        author: str = "Author",
        *,
        doc_id: Optional[str] = None,
        quote: Optional[str] = None,
        line_no: Optional[int] = None,
    ) -> ReviewComment:
        """
        Add a margin comment anchored to the active selection / line.
        Persists automatically via `ReviewManager` when `project_root` is bound.
        """
        full_text = self.editor.toPlainText()
        target_doc = str(doc_id or self._active_doc_id or "active_document")
        resolved_quote = quote
        resolved_line = line_no
        try:
            cursor = self.editor.textCursor()
            if resolved_quote is None and hasattr(cursor, "hasSelection") and cursor.hasSelection():
                resolved_quote = cursor.selectedText().replace("\u2029", "\n")
            if resolved_line is None:
                pos = cursor.position() if hasattr(cursor, "position") else len(full_text)
                resolved_line = full_text[:pos].count("\n") + 1
        except Exception:
            if resolved_quote is None:
                resolved_quote = ""
            if resolved_line is None:
                resolved_line = 1

        resolved_quote = str(resolved_quote or "")
        resolved_line = max(1, int(resolved_line or 1))

        if self._review_manager is not None:
            comment = self._review_manager.add_comment(
                doc_id=target_doc,
                author=author,
                text=text,
                quote=resolved_quote,
                line_no=resolved_line,
            )
        else:
            comment = ReviewComment(
                id=f"cmt_{len(self._local_comments) + 1:04d}",
                doc_id=target_doc,
                author=author,
                text=text,
                quote=resolved_quote,
                line_no=resolved_line,
            )
            self._local_comments.append(comment)

        self.comment_added.emit(comment)
        self.request_add_comment.emit(resolved_quote, resolved_line)
        return comment

    def get_margin_comments(self, doc_id: Optional[str] = None) -> List[ReviewComment]:
        target_doc = doc_id if doc_id is not None else self._active_doc_id
        if self._review_manager is not None:
            return self._review_manager.list_comments(doc_id=target_doc)
        return [c for c in self._local_comments if c.doc_id == target_doc]

    def _prompt_add_comment(self) -> None:
        full_text = self.editor.toPlainText()
        quote = ""
        line_no = 1
        try:
            cursor = self.editor.textCursor()
            if hasattr(cursor, "hasSelection") and cursor.hasSelection():
                quote = cursor.selectedText().replace("\u2029", "\n")
            pos = cursor.position() if hasattr(cursor, "position") else len(full_text)
            line_no = full_text[:pos].count("\n") + 1
        except Exception as exc:
            log_suppressed(_logger, "Could not read cursor selection for margin comment", exc)
        self.request_add_comment.emit(quote, line_no)
        if not PYQT_AVAILABLE:
            return
        try:
            note, ok = QInputDialog.getText(
                self,
                "Add Margin Comment",
                f"Comment for line {line_no}:",
            )
            if ok and note.strip():
                self.add_margin_comment(note.strip(), quote=quote, line_no=line_no)
        except Exception as exc:
            log_suppressed(_logger, "Margin comment prompt failed", exc)

    def _refresh_editor_decorations(self) -> None:
        """Apply unified Focus Dimming + Hemingway Readability ExtraSelections safely."""
        text = self.editor.toPlainText()
        try:
            cursor = self.editor.textCursor()
            pos = cursor.position() if hasattr(cursor, "position") else len(text)
        except Exception:
            pos = len(text)

        self._active_focus_span = compute_focus_span(text, pos, self._focus_dimming_mode)

        report = None
        if self._readability_overlay_enabled:
            report = self.get_readability_report()

        if not PYQT_AVAILABLE or not hasattr(self.editor, "setExtraSelections"):
            return

        selections = []
        try:
            # 1. Focus Dimming outside active sentence/paragraph
            if self._active_focus_span is not None and text:
                f_start, f_end = self._active_focus_span
                dim_color = QColor("#475569" if self._is_dark_theme else "#94a3b8")
                dim_fmt = QTextCharFormat()
                dim_fmt.setForeground(dim_color)

                if f_start > 0:
                    sel_before = QTextEdit.ExtraSelection()
                    c_before = self.editor.textCursor()
                    c_before.setPosition(0)
                    c_before.setPosition(f_start, QTextCursor.MoveMode.KeepAnchor)
                    sel_before.cursor = c_before
                    sel_before.format = dim_fmt
                    selections.append(sel_before)

                if f_end < len(text):
                    sel_after = QTextEdit.ExtraSelection()
                    c_after = self.editor.textCursor()
                    c_after.setPosition(f_end)
                    c_after.setPosition(len(text), QTextCursor.MoveMode.KeepAnchor)
                    sel_after.cursor = c_after
                    sel_after.format = dim_fmt
                    selections.append(sel_after)

            # 2. Hemingway Readability Color-Coded Highlights
            if report is not None:
                for h in report.get("highlights", []):
                    h_start = max(0, min(int(h["start"]), len(text)))
                    h_end = max(h_start, min(int(h["end"]), len(text)))
                    if h_end <= h_start:
                        continue
                    sel = QTextEdit.ExtraSelection()
                    c_hl = self.editor.textCursor()
                    c_hl.setPosition(h_start)
                    c_hl.setPosition(h_end, QTextCursor.MoveMode.KeepAnchor)
                    fmt = QTextCharFormat()
                    bg = QColor(h.get("color", HIGHLIGHT_COLORS.get(h["category"], "#f59e0b")))
                    bg.setAlpha(60 if self._is_dark_theme else 75)
                    fmt.setBackground(bg)
                    fmt.setToolTip(h.get("suggestion", ""))
                    sel.cursor = c_hl
                    sel.format = fmt
                    selections.append(sel)

            self.editor.setExtraSelections(selections)
        except Exception as exc:
            log_suppressed(_logger, "Could not apply Markdown editor decorations", exc)

    def get_text(self) -> str:
        return self.editor.toPlainText()

    def insert_text_at_cursor(self, text: str):
        cursor = self.editor.textCursor()
        cursor.insertText(text)
        self.editor.setTextCursor(cursor)

    def _init_completer(self) -> None:
        if not PYQT_AVAILABLE:
            return
        try:
            self._completer_model = QStringListModel([], self)
            self._completer = QCompleter(self._completer_model, self)
            self._completer.setWidget(self.editor)
            self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            if hasattr(QCompleter, "CompletionMode"):
                self._completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
            self._completer.activated.connect(self.apply_completion)
            self.sc_autocomplete = QShortcut(QKeySequence("Ctrl+Space"), self)
            if hasattr(Qt, "ShortcutContext"):
                self.sc_autocomplete.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self.sc_autocomplete.activated.connect(self.trigger_autocomplete)
        except Exception:
            self._completer = None
            self._completer_model = None

    def set_typewriter_mode(self, enabled: bool) -> None:
        """Enable or disable center-locked typewriter scrolling on the Markdown editor."""
        self._typewriter_mode = bool(enabled)
        if hasattr(self.editor, "setCenterOnScroll"):
            try:
                self.editor.setCenterOnScroll(self._typewriter_mode)
            except Exception as exc:
                log_suppressed(_logger, "Could not set Markdown typewriter center-on-scroll", exc)
        if self._typewriter_mode:
            self._on_typewriter_cursor_moved()

    def is_typewriter_mode(self) -> bool:
        return bool(self._typewriter_mode)

    def _on_typewriter_cursor_moved(self) -> None:
        if self._typewriter_mode:
            center_cursor_in_viewport(self.editor)

    def _on_cursor_moved(self) -> None:
        self._on_typewriter_cursor_moved()
        if self._focus_dimming_mode != "off":
            self._refresh_editor_decorations()

    def trigger_autocomplete(self) -> List[str]:
        """Compute citation, cross-ref, slash-command, or LaTeX completions at cursor and show popup."""
        full_text = self.editor.toPlainText()
        try:
            cursor = self.editor.textCursor()
            pos = cursor.position() if hasattr(cursor, "position") else len(full_text)
        except Exception:
            pos = len(full_text)
        before = full_text[:pos]
        trigger, prefix, matches = get_completion_candidates(
            before,
            self.references_dict,
            full_text,
            project_dir=self._project_root,
            enable_slash=True,
        )
        self._completion_context = (trigger, prefix, matches)

        if self._completer is not None and self._completer_model is not None:
            try:
                if not matches:
                    popup = self._completer.popup()
                    if popup is not None:
                        popup.hide()
                else:
                    self._completer_model.setStringList(matches)
                    self._completer.setCompletionPrefix("")
                    rect = self.editor.cursorRect()
                    rect.setWidth(240)
                    self._completer.complete(rect)
            except Exception as exc:
                log_suppressed(_logger, "Could not display Markdown autocomplete popup", exc)
        return matches

    def apply_completion(self, candidate: str) -> bool:
        """Insert selected citation, cross-reference, slash-command, or LaTeX completion cleanly."""
        if not candidate:
            return False
        trigger, prefix, _ = self._completion_context

        # Notion-style slash command expansion
        if trigger == "/" or candidate.startswith("/"):
            snippet = expand_slash_command(candidate, mode="markdown")
            if snippet is None:
                return False
            if PYQT_AVAILABLE:
                try:
                    cursor = self.editor.textCursor()
                    if prefix:
                        cursor.movePosition(
                            QTextCursor.MoveOperation.Left,
                            QTextCursor.MoveMode.KeepAnchor,
                            len(prefix),
                        )
                    cursor.insertText(snippet)
                    self.editor.setTextCursor(cursor)
                    self._completion_context = ("", "", [])
                    return True
                except Exception:
                    return False
            full_text = self.editor.toPlainText()
            base = full_text[:-len(prefix)] if (prefix and full_text.endswith(prefix)) else full_text
            self.set_text(f"{base}{snippet}")
            self._completion_context = ("", "", [])
            return True

        if PYQT_AVAILABLE:
            try:
                cursor = self.editor.textCursor()
                if prefix:
                    cursor.movePosition(
                        QTextCursor.MoveOperation.Left,
                        QTextCursor.MoveMode.KeepAnchor,
                        len(prefix),
                    )
                full_text = self.editor.toPlainText()
                end_pos = cursor.selectionEnd() if hasattr(cursor, "selectionEnd") else cursor.position()
                next_ch = full_text[end_pos:end_pos + 1] if 0 <= end_pos < len(full_text) else ""
                if trigger == "\\begin{":
                    insertion = build_environment_snippet(candidate)
                elif trigger == "\\":
                    insertion = candidate
                else:
                    suffix = ""
                    if trigger == "[@" and next_ch not in ("]", ";"):
                        suffix = "]"
                    elif trigger.startswith("\\") and next_ch not in ("}", ","):
                        suffix = "}"
                    insertion = f"{candidate}{suffix}"
                cursor.insertText(insertion)
                self.editor.setTextCursor(cursor)
                self._completion_context = ("", "", [])
                return True
            except Exception:
                return False

        # Headless text update fallback
        full_text = self.editor.toPlainText()
        if prefix and full_text.endswith(prefix):
            base = full_text[:-len(prefix)]
        else:
            base = full_text
        if trigger == "\\begin{":
            insertion = build_environment_snippet(candidate)
        elif trigger == "\\":
            insertion = candidate
        else:
            suffix = "]" if trigger == "[@" else ("}" if trigger.startswith("\\") else "")
            insertion = f"{candidate}{suffix}"
        self.set_text(f"{base}{insertion}")
        self._completion_context = ("", "", [])
        return True

    def _on_text_modified(self):
        self.preview_timer.start(250)
        self.stats_timer.start(500)
        # Fast non-blocking word & char count immediately
        txt = self.editor.toPlainText()
        words = len(txt.split()) if txt else 0
        chars = len(txt)
        self.lbl_stats.setText(f"Words: {words:,} | Chars: {chars:,} | Updating metrics...")
        if PYQT_AVAILABLE and hasattr(self.editor, "hasFocus") and self.editor.hasFocus():
            self.trigger_autocomplete()
        if self._focus_dimming_mode != "off" or self._readability_overlay_enabled:
            self._refresh_editor_decorations()
        self.text_changed.emit()

    def _update_full_stats(self):
        stats = compute_text_statistics(self.editor.toPlainText())
        txt = (
            f"Words: {stats['words']:,} | Chars: {stats['characters']:,} | "
            f"Reading: {stats['reading_time_min']} min | Grade: {stats['flesch_kincaid_grade']} | Fog: {stats['gunning_fog']}"
        )
        self.lbl_stats.setText(txt)

    def _update_stats(self):
        self._update_full_stats()

    def _update_preview(self):
        md = self.editor.toPlainText()
        theme_mode = getattr(self, "_theme_mode", "dark" if self._is_dark_theme else "light")
        refs_sig = hashlib.sha256(
            json.dumps(sorted((str(k), str(v)) for k, v in (self.references_dict or {}).items())).encode(
                "utf-8", errors="surrogatepass"
            )
        ).hexdigest()[:16]
        content_hash = hashlib.sha256(
            f"{md}|{refs_sig}|{self._is_dark_theme}|{theme_mode}".encode("utf-8", errors="surrogatepass")
        ).hexdigest()
        if content_hash == getattr(self, "_last_rendered_hash", None):
            return
        self._last_rendered_hash = content_hash

        html_content = PreviewRenderer.render(
            md,
            title="Manuscript Preview",
            references=self.references_dict,
            dark_mode=self._is_dark_theme,
            theme_mode=theme_mode,
        )

        if QWebEngineView is not None and isinstance(self.preview_view, QWebEngineView):
            if not getattr(self, "_web_page_loaded", False):
                self.preview_view.setHtml(html_content)
                self._web_page_loaded = True
            else:
                m = re.search(r"<body>(.*?)</body>", html_content, flags=re.DOTALL)
                body_content = m.group(1) if m else html_content
                js_patch = f"""
                (function() {{
                    var scrollY = window.scrollY || document.documentElement.scrollTop || 0;
                    document.body.innerHTML = {json.dumps(body_content)};
                    window.scrollTo(0, scrollY);
                    if (window.mermaid && typeof window.mermaid.run === 'function') {{
                        window.mermaid.run();
                    }}
                }})();
                """
                self.preview_view.page().runJavaScript(js_patch)
        else:
            vbar = self.preview_view.verticalScrollBar()
            old_scroll = vbar.value()
            self.preview_view.setHtml(html_content)
            vbar.setValue(old_scroll)

    def _on_view_mode_changed(self, mode_str: str):
        if "Split" in mode_str:
            self.editor.setVisible(True)
            self.preview_view.setVisible(True)
            self.splitter.setSizes([500, 500])
        elif "Editor" in mode_str:
            self.editor.setVisible(True)
            self.preview_view.setVisible(False)
        elif "Preview" in mode_str:
            self.editor.setVisible(False)
            self.preview_view.setVisible(True)

    def _wrap_selection(self, prefix: str, suffix: str):
        cursor = self.editor.textCursor()
        if cursor.hasSelection():
            selected = cursor.selectedText()
            cursor.insertText(f"{prefix}{selected}{suffix}")
        else:
            cursor.insertText(f"{prefix}text{suffix}")
        self.editor.setTextCursor(cursor)

    def _insert_math(self):
        cursor = self.editor.textCursor()
        if cursor.hasSelection():
            selected = cursor.selectedText()
            cursor.insertText(f"${selected}$")
        else:
            cursor.insertText("\n$$\\lim_{n \\to \\infty} \\sum_{i=1}^n \\frac{1}{i} = \\ln(n) + \\gamma$$\n")
        self.editor.setTextCursor(cursor)

    def _insert_mermaid(self):
        diag = (
            "\n\n```mermaid\n"
            "flowchart TD\n"
            "    A[Hypothesis] --> B(Experiment)\n"
            "    B --> C{Statistically Significant?}\n"
            "    C -- Yes --> D[Publish Findings]\n"
            "    C -- No --> E[Refine Hypothesis]\n"
            "```\n\n"
        )
        self.insert_text_at_cursor(diag)

    def insert_landscape_break(self) -> str:
        """Insert a landscape section-break marker on clean blank-line boundaries."""
        snippet = expand_slash_command("/landscape", mode="markdown") or "\n\n<!-- section:landscape -->\n\n"
        self.insert_text_at_cursor(snippet)
        return snippet

    def insert_portrait_break(self) -> str:
        """Insert a portrait section-break marker on clean blank-line boundaries."""
        snippet = expand_slash_command("/portrait", mode="markdown") or "\n\n<!-- section:portrait -->\n\n"
        self.insert_text_at_cursor(snippet)
        return snippet

    def _insert_table(self):
        tbl = (
            "\n| Variable | Definition | Value |\n"
            "| --- | --- | --- |\n"
            "| $\\alpha$ | Significance Threshold | 0.05 |\n"
            "| $\\beta$ | Power Factor | 0.80 |\n\n"
        )
        self.insert_text_at_cursor(tbl)

    def insert_table_template(self, template_id: str) -> str:
        """Insert a publication Markdown Table template from TableTemplateGallery at the cursor."""
        snippet = TableTemplateGallery.get_template(str(template_id or ""), fmt="markdown")
        if not snippet:
            return ""
        self.insert_text_at_cursor(f"\n{snippet}\n")
        return snippet

    def insert_figure_template(self, template_id: str) -> str:
        """Insert a publication Markdown Figure template from FigureTemplateGallery at the cursor."""
        snippet = FigureTemplateGallery.get_template(str(template_id or ""), fmt="markdown")
        if not snippet:
            return ""
        self.insert_text_at_cursor(f"\n{snippet}\n")
        return snippet

    def _insert_image(self):
        try:
            path, _ = QFileDialog.getOpenFileName(
                self, "Select Image File", "",
                "Images (*.png *.jpg *.jpeg *.svg *.gif *.bmp *.pdf);;All Files (*)"
            )
            if path:
                filename = os.path.basename(path)
                stem = os.path.splitext(filename)[0].replace("_", " ").title()
                self.insert_text_at_cursor(f"\n![{stem}]({filename})\n")
            else:
                self.insert_text_at_cursor("\n![Figure description](image.png)\n")
        except Exception:
            self.insert_text_at_cursor("\n![Figure description](image.png)\n")

    def _emit_send_to_latex(self):
        text = self.get_text()
        if text.strip():
            self.send_to_latex.emit(text)

    def load_latex(self, latex_text: str):
        """Converts incoming LaTeX manuscript to Markdown and loads it into the editor."""
        from ..export.exporter import ManuscriptExporter
        parsed = ManuscriptExporter.import_latex(latex_text)
        self.set_text(parsed.get("content", ""))


MarkdownEditorTab = OverleafMarkdownEditor
MarkdownEditor = OverleafMarkdownEditor
