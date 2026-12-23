"""
Multi-Writer — PressForge & Typeset Studio: Multi-Format Manuscript Compiler UI
==============================================================================
Module:       multi_writer.ui.compile_dialog
Layer:        Desktop UI — PressForge / Typeset Studio / Folio Canvas Compiler
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`os`, `re`); `multi_writer.{core,export,editors}`;
              optional LGPLv3 `PySide6` via `qt_compat`

Purpose:
    Assembles selected QuillBinder chapters in exact Binder order and compiles
    them to Folio Canvas `.docx`, Typeset Studio `.tex`/`.zip`, Dual-Engine
    Parity PDF + `.docx`, PressForge `.epub`, SceneScript `.fountain` PDF,
    SlideCraft Beamer/HTML5, Typst `.typ`, InkFlow `.md`, or offline HTML.

Security & Rootless Invariants:
    - Keeps `{python}`/`{r}` code-chunk execution strictly opt-in
      (`allow_execute=False`) for air-gap safety and uses LGPLv3 `PySide6`-
      first `qt_compat` with full offscreen headless stubs.

Key Exports:
    - `get_manuscript_compile_items`, `assemble_manuscript`,
      `compile_project`, `CompileDialog`
"""

import os
import re
import shutil
import tempfile
import threading
import zipfile
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from ..core.project import MultiWriterProject, BinderItem
from ..core.recovery import atomic_write
from ..export.exporter import ManuscriptExporter
from ..export.epub_fountain import Epub3Exporter, FountainParser, FountainExporter
from ..export.quarto_slides import execute_code_chunks, SlideDeckExporter, TypstExporter
from ..editors.live_preview import PreviewRenderer
from .theme import get_theme_tokens, normalize_theme_mode
from multi_writer.ui.qt_compat import (
    QtWidgets,
    QtCore,
    QtGui,
    Signal,
    pyqtSignal,
    Slot,
    pyqtSlot,
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    WEBENGINE_AVAILABLE,
    can_use_webengine,
)

_logger = get_logger("ui.compile_dialog")

if QT_AVAILABLE:
    QDialog = QtWidgets.QDialog
    QWidget = QtWidgets.QWidget
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QLabel = QtWidgets.QLabel
    QListWidget = QtWidgets.QListWidget
    QListWidgetItem = QtWidgets.QListWidgetItem
    QComboBox = QtWidgets.QComboBox
    QLineEdit = QtWidgets.QLineEdit
    QPushButton = QtWidgets.QPushButton
    QPlainTextEdit = QtWidgets.QPlainTextEdit
    QFileDialog = QtWidgets.QFileDialog
    QCheckBox = QtWidgets.QCheckBox
    QProgressBar = getattr(QtWidgets, "QProgressBar", QtWidgets.QWidget)
    QThread = getattr(QtCore, "QThread", object)
    Qt = QtCore.Qt
else:
    class _HeadlessWidget:
        def __init__(self, *a, **k):
            self._title = ""
            self._stylesheet = ""
            self._props: Dict[str, Any] = {}
            self._tooltip = ""
            self._enabled = True
            self._visible = True
            self._signals_blocked = False

        def setWindowTitle(self, t: str):
            self._title = str(t)

        def resize(self, *a):
            pass

        def setProperty(self, name: str, val: Any):
            self._props[name] = val

        def setStyleSheet(self, ss: str):
            self._stylesheet = str(ss)

        def styleSheet(self) -> str:
            return self._stylesheet

        def setToolTip(self, tip: str):
            self._tooltip = str(tip)

        def toolTip(self) -> str:
            return self._tooltip

        def setEnabled(self, val: bool):
            self._enabled = bool(val)

        def isEnabled(self) -> bool:
            return self._enabled

        def setVisible(self, val: bool):
            self._visible = bool(val)

        def isVisible(self) -> bool:
            return self._visible

        def isHidden(self) -> bool:
            return not self._visible

        def blockSignals(self, val: bool) -> bool:
            prev = self._signals_blocked
            self._signals_blocked = bool(val)
            return prev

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

        def close(self):
            pass

        def exec(self):
            return 0

    class QDialog(_HeadlessWidget):
        def closeEvent(self, event):
            pass

    class QWidget(_HeadlessWidget):
        pass

    class QVBoxLayout(_HeadlessWidget):
        pass

    class QHBoxLayout(_HeadlessWidget):
        pass

    class QProgressBar(_HeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._min = 0
            self._max = 100
            self._val = 0

        def setRange(self, lo: int, hi: int):
            self._min = int(lo)
            self._max = int(hi)

        def setValue(self, val: int):
            self._val = int(val)

        def setTextVisible(self, *a):
            pass

    class QThread:
        def __init__(self, *a, **k):
            self._interrupted = False
            self._running = False

        def requestInterruption(self):
            self._interrupted = True

        def isInterruptionRequested(self) -> bool:
            return self._interrupted

        def isRunning(self) -> bool:
            return self._running

        def wait(self, msecs: int = 0) -> bool:
            return True

        def start(self):
            self.run()

    class QLabel(_HeadlessWidget):
        def __init__(self, text: str = "", *a, **k):
            super().__init__(*a, **k)
            self._text = str(text)

        def setText(self, text: str):
            self._text = str(text)

        def text(self) -> str:
            return self._text

    class QListWidgetItem:
        def __init__(self, text: str = ""):
            self._text = str(text)
            self._data: Dict[Any, Any] = {}
            self._flags = 0
            self._check_state = Qt.CheckState.Unchecked

        def text(self) -> str:
            return self._text

        def setData(self, role: Any, val: Any):
            self._data[role] = val

        def data(self, role: Any) -> Any:
            return self._data.get(role)

        def flags(self) -> int:
            return self._flags

        def setFlags(self, f: int):
            self._flags = int(f)

        def setCheckState(self, state: Any):
            self._check_state = state

        def checkState(self) -> Any:
            return self._check_state

    class QListWidget(_HeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._items: List[QListWidgetItem] = []

        def clear(self):
            self._items.clear()

        def addItem(self, item: Any):
            if isinstance(item, str):
                item = QListWidgetItem(item)
            self._items.append(item)

        def count(self) -> int:
            return len(self._items)

        def item(self, row: int) -> Optional[QListWidgetItem]:
            if 0 <= row < len(self._items):
                return self._items[row]
            return None

    class QComboBox(_HeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._entries: List[Tuple[str, Any]] = []
            self._idx = -1
            self.currentIndexChanged = Signal()

        def clear(self):
            self._entries.clear()
            self._idx = -1

        def addItem(self, label: str, userData: Any = None):
            self._entries.append((str(label), userData))
            if self._idx == -1:
                self._idx = 0

        def count(self) -> int:
            return len(self._entries)

        def currentIndex(self) -> int:
            return self._idx

        def setCurrentIndex(self, idx: int):
            if 0 <= idx < len(self._entries):
                self._idx = idx
                if not self._signals_blocked:
                    self.currentIndexChanged.emit(idx)

        def currentData(self) -> Any:
            if 0 <= self._idx < len(self._entries):
                return self._entries[self._idx][1]
            return None

        def currentText(self) -> str:
            if 0 <= self._idx < len(self._entries):
                return self._entries[self._idx][0]
            return ""

        def itemData(self, idx: int) -> Any:
            if 0 <= idx < len(self._entries):
                return self._entries[idx][1]
            return None

        def itemText(self, idx: int) -> str:
            if 0 <= idx < len(self._entries):
                return self._entries[idx][0]
            return ""

        def findData(self, val: Any) -> int:
            for i, (_lbl, d) in enumerate(self._entries):
                if d == val:
                    return i
            return -1

    class QLineEdit(_HeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._text = ""

        def setText(self, text: str):
            self._text = str(text)

        def text(self) -> str:
            return self._text

        def setPlaceholderText(self, *a):
            pass

    class QPushButton(_HeadlessWidget):
        def __init__(self, text: str = "", *a, **k):
            super().__init__(*a, **k)
            self._text = str(text)
            self.clicked = Signal()

        def setText(self, text: str):
            self._text = str(text)

        def text(self) -> str:
            return self._text

        def click(self):
            if self._enabled:
                self.clicked.emit(False)

    class QCheckBox(_HeadlessWidget):
        def __init__(self, text: str = "", *a, **k):
            super().__init__(*a, **k)
            self._text = str(text)
            self._checked = False
            self.toggled = Signal()
            self.stateChanged = Signal()

        def text(self) -> str:
            return self._text

        def isChecked(self) -> bool:
            return self._checked

        def setChecked(self, val: bool):
            new_val = bool(val)
            changed = new_val != self._checked
            self._checked = new_val
            if changed:
                self.toggled.emit(self._checked)
                self.stateChanged.emit(2 if self._checked else 0)

    class QPlainTextEdit(_HeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._text = ""

        def setReadOnly(self, *a):
            pass

        def setPlainText(self, text: str):
            self._text = str(text)

        def toPlainText(self) -> str:
            return self._text

        def setMaximumHeight(self, *a):
            pass

    class QFileDialog:
        @staticmethod
        def getSaveFileName(*a, **k):
            return ("", "")

        @staticmethod
        def getExistingDirectory(*a, **k):
            return ""

    class Qt:
        class ItemDataRole:
            UserRole = 256

        class ItemFlag:
            ItemIsUserCheckable = 16
            ItemIsEnabled = 32
            ItemIsSelectable = 1

        class CheckState:
            Unchecked = 0
            Checked = 2


# ==============================================================================
# Pure-Python Manuscript Assembly & Multi-Format Compiler
# ==============================================================================

COMPILE_FORMATS: List[Tuple[str, str, str]] = [
    ("Word Document (.docx)", "docx", ".docx"),
    ("LibreOffice OpenDocument (.odt)", "odt", ".odt"),
    ("Overleaf LaTeX Package (.zip)", "overleaf_zip", ".zip"),
    ("Dual-Engine Parity (Overleaf .zip + Audited .docx)", "dual_parity", ""),
    ("LaTeX Source (.tex)", "latex", ".tex"),
    ("PowerPoint Slides (.pptx)", "pptx", ".pptx"),
    ("Excel Workbook (.xlsx)", "xlsx", ".xlsx"),
    ("Jupyter Notebook (.ipynb)", "ipynb", ".ipynb"),
    ("EPUB 3 Book (.epub)", "epub", ".epub"),
    ("Fountain Screenplay PDF (.pdf)", "fountain_pdf", ".pdf"),
    ("LaTeX Beamer Slides (.tex)", "beamer", ".tex"),
    ("Reveal.js Offline HTML Slides (.html)", "reveal_html", ".html"),
    ("Typst Document (.typ)", "typst", ".typ"),
    ("Markdown Manuscript (.md)", "markdown", ".md"),
    ("Standalone HTML (.html)", "html", ".html"),
]

_FORMAT_ALIASES = {
    "docx": "docx",
    "word": "docx",
    "odt": "odt",
    "opendocument": "odt",
    "libreoffice": "odt",
    "latex": "latex",
    "tex": "latex",
    "overleaf_zip": "overleaf_zip",
    "overleaf": "overleaf_zip",
    "zip": "overleaf_zip",
    "pptx": "pptx",
    "powerpoint": "pptx",
    "slides": "pptx",
    "slides_pptx": "pptx",
    "xlsx": "xlsx",
    "excel": "xlsx",
    "workbook": "xlsx",
    "spreadsheet": "xlsx",
    "ipynb": "ipynb",
    "jupyter": "ipynb",
    "notebook": "ipynb",
    "epub": "epub",
    "epub3": "epub",
    "epub_3": "epub",
    "fountain_pdf": "fountain_pdf",
    "fountain": "fountain_pdf",
    "screenplay": "fountain_pdf",
    "screenplay_pdf": "fountain_pdf",
    "beamer": "beamer",
    "beamer_slides": "beamer",
    "latex_beamer": "beamer",
    "reveal_html": "reveal_html",
    "reveal": "reveal_html",
    "revealjs": "reveal_html",
    "reveal_slides": "reveal_html",
    "typst": "typst",
    "typ": "typst",
    "markdown": "markdown",
    "md": "markdown",
    "html": "html",
    "dual_parity": "dual_parity",
    "dual": "dual_parity",
}


def get_manuscript_compile_items(project: MultiWriterProject) -> List[BinderItem]:
    """Return all non-trash manuscript 'text' items in exact Binder DFS order."""
    if not project or not getattr(project, "items", None):
        return []

    trash_id = project.get_trash_folder_id() if hasattr(project, "get_trash_folder_id") else None
    result: List[BinderItem] = []
    visited = set()

    def _walk(item_id: str) -> None:
        if item_id in visited or item_id not in project.items:
            return
        item = project.items[item_id]
        if item.type == "trash" or (trash_id and item_id == trash_id):
            visited.add(item_id)
            return
        if trash_id and hasattr(project, "is_descendant") and project.is_descendant(trash_id, item_id):
            visited.add(item_id)
            return
        visited.add(item_id)
        if item.type == "text":
            result.append(item)
        for child_id in getattr(item, "children", []):
            _walk(child_id)

    for root_id in getattr(project, "root_item_ids", []):
        _walk(root_id)
    for item_id in list(project.items.keys()):
        if item_id not in visited:
            _walk(item_id)

    return result


def assemble_manuscript(
    project: MultiWriterProject,
    selected_item_ids: Sequence[str],
    *,
    separator: str = "\n\n",
) -> str:
    """Assemble selected Binder items into one continuous manuscript string."""
    if not project or not selected_item_ids:
        return ""

    chunks: List[str] = []
    for item_id in selected_item_ids:
        if item_id not in project.items:
            continue
        raw = project.get_text(item_id) or ""
        cleaned = raw.strip()
        if cleaned:
            chunks.append(cleaned)
    return separator.join(chunks)


def _safe_audit_openxml(docx_path: str) -> Dict[str, Any]:
    """Run ISO/IEC 29500 OpenXML compliance audit if available."""
    try:
        from ..export.dual_engine import audit_openxml_compliance
        return audit_openxml_compliance(docx_path)
    except Exception as exc:
        return {"passed": False, "error": str(exc), "findings": [str(exc)]}


def _is_valid_docx_archive(docx_path: str) -> bool:
    """Verify `docx_path` is a non-empty valid ZIP containing `word/document.xml`."""
    if not docx_path or not os.path.isfile(docx_path) or os.path.getsize(docx_path) < 100:
        return False
    try:
        with zipfile.ZipFile(docx_path, "r") as zf:
            return "word/document.xml" in zf.namelist()
    except Exception as exc:
        log_suppressed(_logger, f"Invalid DOCX archive at {docx_path!r}", exc)
        return False


def _looks_like_latex(text: str) -> bool:
    """Return True if `text` is a standalone LaTeX document or LaTeX chapter/section fragment."""
    if not text:
        return False
    if r"\documentclass" in text and r"\begin{document}" in text:
        return True
    has_latex_struct = bool(re.search(r"\\(?:chapter|section|subsection|documentclass|usepackage)\*?(?:\[[^\]]*\])?\{", text))
    has_md_headings = bool(re.search(r"^#{1,6}\s+", text, re.MULTILINE))
    return has_latex_struct and not has_md_headings


def _to_markdown_if_latex(text: str) -> str:
    """Convert LaTeX content to Markdown via `ManuscriptExporter.import_latex()` so raw TeX never leaks."""
    if not text or not _looks_like_latex(text):
        return text
    return ManuscriptExporter.import_latex(text).get("content", text)


def _assemble_latex_chunks(chunks: List[str], title: str, author: str) -> str:
    """Safely assemble 1+ LaTeX items into a single valid LaTeX document with zero double `\\documentclass`."""
    non_empty = [c.strip() for c in chunks if c and c.strip()]
    if not non_empty:
        return ""
    if len(non_empty) == 1 and r"\documentclass" in non_empty[0] and r"\begin{document}" in non_empty[0]:
        return non_empty[0]

    # Identify first full LaTeX preamble (if any), and extract bodies from all items cleanly
    preamble = ""
    bodies: List[str] = []
    bib_tail_lines: List[str] = []
    bib_re = re.compile(
        r"^[ \t]*\\(?:bibliographystyle|bibliography|printbibliography)(?:\[[^\]]*\])?(?:\{[^}]*\})?[ \t]*$",
        re.MULTILINE,
    )

    for chunk in non_empty:
        m_doc = re.search(r"\\begin\{document\}(.*?)\\end\{document\}", chunk, flags=re.DOTALL)
        if m_doc:
            if not preamble:
                preamble = chunk[: m_doc.start()].rstrip()
            body_part = m_doc.group(1)
            # Strip duplicate \maketitle on subsequent items
            if bodies:
                body_part = re.sub(r"\\maketitle\b\s*", "", body_part)
            for bm in bib_re.finditer(body_part):
                bl = bm.group(0).strip()
                if bl and bl not in bib_tail_lines:
                    bib_tail_lines.append(bl)
            body_part = bib_re.sub("", body_part).strip()
            if body_part:
                bodies.append(body_part)
        else:
            body_part = chunk
            for bm in bib_re.finditer(body_part):
                bl = bm.group(0).strip()
                if bl and bl not in bib_tail_lines:
                    bib_tail_lines.append(bl)
            body_part = bib_re.sub("", body_part).strip()
            if body_part:
                bodies.append(body_part)

    joined_body = "\n\n".join(bodies)
    if not preamble:
        doc_cls = "report" if re.search(r"\\chapter\*?(?:\[[^\]]*\])?\{", joined_body) else "article"
        safe_title = (title or "Manuscript").replace("{", "").replace("}", "")
        safe_author = (author or "Author").replace("{", "").replace("}", "")
        preamble = "\n".join([
            f"\\documentclass[11pt,a4paper]{{{doc_cls}}}",
            "\\usepackage[utf8]{inputenc}",
            "\\usepackage{amsmath,amssymb}",
            "\\usepackage{graphicx}",
            "\\usepackage{booktabs}",
            "\\usepackage{hyperref}",
            f"\\title{{{safe_title}}}",
            f"\\author{{{safe_author}}}",
        ])

    tail = ("\n\n" + "\n".join(bib_tail_lines)) if bib_tail_lines else ""
    return f"{preamble}\n\\begin{{document}}\n\n{joined_body}{tail}\n\n\\end{{document}}\n"


_LATEX_STAGE_ALLOWED_EXTS = frozenset({
    ".tex", ".bib", ".cls", ".sty", ".bst", ".def", ".cfg", ".ist",
    ".png", ".jpg", ".jpeg", ".pdf", ".svg", ".eps", ".tif", ".tiff", ".bmp",
})
_LATEX_STAGE_SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "node_modules",
    "exports", "snapshots", "backups", ".multiwriter_cache",
})


def _is_within_project_root(candidate: str, root_dir: str) -> bool:
    try:
        real_root = os.path.realpath(os.path.abspath(root_dir))
        real_cand = os.path.realpath(os.path.abspath(candidate))
        return os.path.commonpath([real_root, real_cand]) == real_root
    except (ValueError, OSError):
        return False


def _stage_latex_project_assets(project_root: Optional[str], stage_dir: str) -> int:
    """Copy project-contained LaTeX assets (`figures/`, `\\input{}` subfiles, `.bib`, `.cls`, `.sty`)
    into `stage_dir` while strictly enforcing `os.path.realpath` containment inside `project_root`.
    """
    if not project_root or not os.path.isdir(project_root):
        return 0
    real_root = os.path.realpath(os.path.abspath(project_root))
    real_stage = os.path.realpath(os.path.abspath(stage_dir))
    copied = 0

    for dirpath, dirnames, filenames in os.walk(real_root, followlinks=False):
        # Prune skipped/internal dirs and any symlink directories escaping real_root
        pruned: List[str] = []
        for d in sorted(dirnames):
            if d.startswith(".") or d in _LATEX_STAGE_SKIP_DIRS:
                continue
            cand_dir = os.path.join(dirpath, d)
            if os.path.islink(cand_dir) or not _is_within_project_root(cand_dir, real_root):
                _logger.warning("Skipped unsafe/symlink directory during LaTeX asset staging: %r", cand_dir)
                continue
            if os.path.realpath(cand_dir) == real_stage:
                continue
            pruned.append(d)
        dirnames[:] = pruned

        for fn in sorted(filenames):
            if fn.startswith("."):
                continue
            ext = os.path.splitext(fn)[1].lower()
            if ext not in _LATEX_STAGE_ALLOWED_EXTS:
                continue
            src_path = os.path.join(dirpath, fn)
            if os.path.islink(src_path) or not _is_within_project_root(src_path, real_root):
                _logger.warning("Blocked symlink or out-of-root asset during LaTeX staging: %r", src_path)
                continue
            rel_path = os.path.relpath(src_path, real_root)
            if rel_path == "main.tex":
                continue
            dest_path = os.path.join(real_stage, rel_path)
            if not _is_within_project_root(dest_path, real_stage):
                continue
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            try:
                shutil.copy2(src_path, dest_path)
                copied += 1
            except OSError as exc:
                log_suppressed(_logger, f"Failed staging project asset {rel_path!r}", exc)
    return copied


def _resolve_markdown_citations_and_bibliography(
    md_text: str,
    ref_manager: Any,
    style: str = "apa",
) -> Tuple[str, Optional[str]]:
    """Resolve Markdown `[@citekey]` / `[@k1; @k2]` citations using `ref_manager` and build a formatted bibliography."""
    if ref_manager is None or not getattr(ref_manager, "references", None):
        return md_text, None

    # Protect fenced code blocks and inline code spans before substituting citations
    stashed: List[str] = []

    def _stash(m: re.Match) -> str:
        idx = len(stashed)
        stashed.append(m.group(0))
        return f"\uE000MWCITEPROT{idx}\uE001"

    work = re.sub(r"```.*?```", _stash, md_text, flags=re.DOTALL)
    work = re.sub(r"`[^`\n]+`", _stash, work)

    cited_keys: List[str] = []
    cite_pat = re.compile(r"\[([^\[\]\n]*@[A-Za-z0-9_\-:]+[^\[\]\n]*)\]")

    def _replace_cite(m: re.Match) -> str:
        inner = m.group(1)
        keys = re.findall(r"@([A-Za-z0-9_\-:]+)", inner)
        if not keys:
            return m.group(0)
        resolved_parts: List[str] = []
        any_found = False
        for k in keys:
            ref = ref_manager.get(k) if hasattr(ref_manager, "get") else ref_manager.references.get(k)
            if ref is not None:
                any_found = True
                if k not in cited_keys:
                    cited_keys.append(k)
                formatted = (
                    ref_manager.format_citation(k, style=style)
                    if hasattr(ref_manager, "format_citation")
                    else f"({ref.authors_display}, {ref.year})"
                )
                resolved_parts.append(formatted)
            else:
                resolved_parts.append(f"[@{k}]")
        if not any_found:
            return m.group(0)
        if len(resolved_parts) == 1:
            return resolved_parts[0]
        if all(p.startswith("(") and p.endswith(")") for p in resolved_parts):
            return "(" + "; ".join(p[1:-1] for p in resolved_parts) + ")"
        return " ".join(resolved_parts)

    resolved_md = cite_pat.sub(_replace_cite, work)
    for idx in range(len(stashed) - 1, -1, -1):
        resolved_md = resolved_md.replace(f"\uE000MWCITEPROT{idx}\uE001", stashed[idx])

    bib_str: Optional[str] = None
    if cited_keys:
        if hasattr(ref_manager, "generate_bibliography"):
            bib_str = ref_manager.generate_bibliography(cited_keys, style=style)
        else:
            bib_lines = []
            for k in cited_keys:
                v = ref_manager.references.get(k)
                if v is not None:
                    bib_lines.append(f"{v.authors_display} ({v.year}). {v.title}.")
            bib_str = "\n".join(bib_lines) if bib_lines else None
    return resolved_md, bib_str


def _extract_markdown_tables_for_xlsx(md_text: str) -> Dict[str, Dict[str, Any]]:
    """Parse Markdown pipe tables from `md_text` into Excel sheet specs."""
    sheets: Dict[str, Dict[str, Any]] = {}
    lines = (md_text or "").replace("\r\n", "\n").splitlines()
    idx = 0
    table_num = 0
    while idx < len(lines):
        line = lines[idx].strip()
        if line.startswith("|") and line.endswith("|") and line.count("|") >= 2:
            block: List[str] = []
            while idx < len(lines):
                cur = lines[idx].strip()
                if cur.startswith("|") and cur.endswith("|"):
                    block.append(cur)
                    idx += 1
                else:
                    break
            if len(block) >= 2:
                headers = [c.strip() for c in block[0].strip("|").split("|")]
                rows: List[List[Any]] = []
                for row_line in block[1:]:
                    if re.match(r"^\|\s*[:\-]+\s*(\|\s*[:\-]+\s*)+\|?$", row_line):
                        continue
                    raw_cells = [c.strip() for c in row_line.strip("|").split("|")]
                    coerced: List[Any] = []
                    for cell in raw_cells:
                        cleaned = cell.replace(",", "")
                        try:
                            val: Any = int(cleaned) if re.fullmatch(r"-?\d+", cleaned) else float(cleaned)
                        except ValueError:
                            val = cell
                        coerced.append(val)
                    while len(coerced) < len(headers):
                        coerced.append("")
                    rows.append(coerced[: len(headers)])
                if headers and rows:
                    table_num += 1
                    sheets[f"Table_{table_num}"] = {"columns": headers, "rows": rows}
            continue
        idx += 1
    return sheets


def compile_project(
    project: MultiWriterProject,
    selected_item_ids: Sequence[str],
    fmt: str,
    output_path: str,
    ref_manager: Any = None,
    *,
    execute_quarto_chunks: bool = False,
    quarto_work_dir: Optional[str] = None,
    epub_style: str = "classic",
    epub_drop_caps: bool = True,
    slide_theme: str = "dark",
    typst_compile_pdf: bool = False,
    data_studio: Any = None,
) -> Dict[str, Any]:
    """
    Compile selected Binder items into one of:
      'docx', 'latex', 'overleaf_zip', 'pptx', 'xlsx', 'ipynb', 'epub',
      'fountain_pdf', 'beamer', 'reveal_html', 'typst', 'markdown', 'html',
      or 'dual_parity'.
    Quarto `{python}`/`{r}` chunk execution is strictly OPT-IN (`execute_quarto_chunks=False`
    by default) and delegates to `execute_code_chunks(..., allow_execute=...)`.
    Returns a structured status & audit report dictionary.
    """
    fmt_key = _FORMAT_ALIASES.get((fmt or "").strip().lower())
    if not fmt_key:
        raise ValueError(f"Unsupported compile format: {fmt!r}")
    if not output_path or not str(output_path).strip():
        raise ValueError("Output path must not be empty.")

    valid_ids = [iid for iid in selected_item_ids if project and iid in project.items]
    raw_chunks = [((project.get_text(iid) or "").strip()) for iid in valid_ids]
    raw_chunks = [c for c in raw_chunks if c]
    title = (getattr(project, "title", None) or "Manuscript") if project else "Manuscript"
    author = (getattr(project, "author", None) or "Author") if project else "Author"
    project_root = getattr(project, "root_dir", None) if project else None

    is_latex_doc = bool(raw_chunks) and (
        any(r"\documentclass" in c and r"\begin{document}" in c for c in raw_chunks)
        or all(_looks_like_latex(c) for c in raw_chunks)
    )
    if is_latex_doc:
        assembled = _assemble_latex_chunks(raw_chunks, title=title, author=author)
    else:
        assembled = assemble_manuscript(project, valid_ids)

    abs_out = os.path.abspath(os.path.expanduser(str(output_path)))
    parent_dir = os.path.dirname(abs_out)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)

    # Opt-in Quarto {python}/{r} executable code-chunk pre-pass (STRICTLY allow_execute=False by default!)
    # For `epub`, execute chunks per chapter ONCE inside the epub branch to prevent double execution!
    allow_exec = bool(execute_quarto_chunks)
    chunk_work = quarto_work_dir or (os.path.join(parent_dir or os.getcwd(), "_quarto_chunks") if allow_exec else None)
    if fmt_key != "epub":
        chunk_res = execute_code_chunks(assembled, allow_execute=allow_exec, work_dir=chunk_work)
        if allow_exec and chunk_res.executed:
            assembled = chunk_res.markdown
        quarto_meta: Dict[str, Any] = {
            "quarto_chunks_executed": bool(chunk_res.executed),
            "quarto_chunks_blocked": bool(chunk_res.blocked),
            "quarto_chunk_count": len(chunk_res.chunks),
            "quarto_figures": list(chunk_res.figures),
        }
    else:
        quarto_meta = {
            "quarto_chunks_executed": False,
            "quarto_chunks_blocked": False,
            "quarto_chunk_count": 0,
            "quarto_figures": [],
        }

    word_count = len(assembled.split()) if assembled else 0

    refs_dict = None
    if ref_manager is not None and getattr(ref_manager, "references", None):
        refs_dict = {
            k: f"{v.authors_display} ({v.year}) {v.title}"
            for k, v in ref_manager.references.items()
        }

    if fmt_key == "markdown":
        content_md = _to_markdown_if_latex(assembled)
        ManuscriptExporter.export_markdown(content_md, abs_out)
        return {
            **quarto_meta,
            "format": "markdown",
            "output_path": abs_out,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(abs_out),
            "summary": f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) to Markdown: {abs_out}",
        }

    if fmt_key == "html":
        content_md = _to_markdown_if_latex(assembled)
        rendered_html = PreviewRenderer.render(
            content_md,
            title=title,
            references=refs_dict,
            dark_mode=False,
        )
        atomic_write(abs_out, rendered_html)
        return {
            **quarto_meta,
            "format": "html",
            "output_path": abs_out,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(abs_out),
            "summary": f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) to HTML: {abs_out}",
        }

    if fmt_key == "epub":
        chapters_payload: List[Dict[str, str]] = []
        any_exec = False
        any_blocked = False
        total_chunks = 0
        all_figs: List[str] = []
        for iid in valid_ids:
            item = project.items[iid]
            raw_ch = (project.get_text(iid) or "").strip()
            if not raw_ch:
                continue
            # Convert LaTeX chapters cleanly to Markdown before Quarto/EPUB so raw \documentclass never leaks
            ch_md = _to_markdown_if_latex(raw_ch)
            # Execute Quarto chunks strictly ONCE per chapter
            ch_chunk = execute_code_chunks(ch_md, allow_execute=allow_exec, work_dir=chunk_work)
            if ch_chunk.executed:
                any_exec = True
                ch_md = ch_chunk.markdown
            if ch_chunk.blocked:
                any_blocked = True
            total_chunks += len(ch_chunk.chunks)
            all_figs.extend(ch_chunk.figures)
            chapters_payload.append({"title": item.title, "content": ch_md})

        quarto_meta = {
            "quarto_chunks_executed": any_exec,
            "quarto_chunks_blocked": any_blocked,
            "quarto_chunk_count": total_chunks,
            "quarto_figures": all_figs,
        }
        epub_fallback_md = _to_markdown_if_latex(assembled)
        epub_path = Epub3Exporter.export_epub(
            chapters_payload or epub_fallback_md,
            abs_out,
            title=title,
            author=author,
            style=epub_style,
            drop_caps=epub_drop_caps,
        )
        return {
            **quarto_meta,
            "format": "epub",
            "output_path": epub_path,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(epub_path),
            "summary": f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) to EPUB 3 Book: {epub_path}",
        }

    if fmt_key == "fountain_pdf":
        fountain_src = _to_markdown_if_latex(assembled)
        fountain_doc = FountainParser.parse(fountain_src)
        if not fountain_doc.title_page.get("title"):
            fountain_doc.title_page["title"] = title
        if not (fountain_doc.title_page.get("author") or fountain_doc.title_page.get("authors")):
            fountain_doc.title_page["author"] = author
        pdf_out = FountainExporter.export_screenplay_pdf(
            fountain_doc,
            abs_out,
            include_title_page=True,
        )
        est_pages = FountainExporter.estimate_page_count(fountain_doc, include_title_page=True)
        return {
            **quarto_meta,
            "format": "fountain_pdf",
            "output_path": pdf_out,
            "estimated_pages": est_pages,
            "elements_count": len(fountain_doc.elements),
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(pdf_out),
            "summary": (
                f"Compiled {len(valid_ids)} section(s) ({word_count:,} words, ~{est_pages} pages) "
                f"to Fountain Screenplay PDF: {pdf_out}"
            ),
        }

    if fmt_key == "odt":
        from ..export.odt_export import OdtExporter

        content_md = _to_markdown_if_latex(assembled)
        md_resolved, bib_text = _resolve_markdown_citations_and_bibliography(content_md, ref_manager)
        odt_out = OdtExporter.export_odt(
            md_resolved,
            abs_out,
            title=title,
            author=author,
            base_dir=project_root,
            bibliography=bib_text,
        )
        return {
            **quarto_meta,
            "format": "odt",
            "output_path": odt_out,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(odt_out) and zipfile.is_zipfile(odt_out),
            "summary": (
                f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) "
                f"to LibreOffice OpenDocument (.odt): {odt_out}"
            ),
        }

    if fmt_key == "pptx":
        from ..export.pptx_export import PptxExporter

        theme_norm = str(slide_theme or "").strip().lower()
        pptx_theme_map = {
            "academic_light": "academic_light",
            "midnight_dark": "midnight_dark",
            "editorial_sepia": "editorial_sepia",
            "light": "academic_light",
            "dark": "midnight_dark",
            "sepia": "editorial_sepia",
        }
        pptx_theme = pptx_theme_map.get(theme_norm, "academic_light")
        slides_md = _to_markdown_if_latex(assembled)
        exporter = PptxExporter()
        pptx_out = exporter.export_markdown_to_pptx(
            slides_md,
            abs_out,
            title=title,
            author=author,
            theme=pptx_theme,
            base_dir=project_root,
        )
        return {
            **quarto_meta,
            "format": "pptx",
            "slide_theme": pptx_theme,
            "output_path": pptx_out,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(pptx_out) and zipfile.is_zipfile(pptx_out),
            "summary": (
                f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) "
                f"to PowerPoint Slides (theme={pptx_theme}): {pptx_out}"
            ),
        }

    if fmt_key == "xlsx":
        from ..data_studio.xlsx_export import XlsxExporter

        wb = None
        ds_map = None
        if data_studio is not None:
            wb = getattr(data_studio, "workbook", None) or getattr(data_studio, "calc_workbook", None)
            raw_ds = getattr(data_studio, "_loaded_datasets", None)
            if not isinstance(raw_ds, dict):
                raw_ds = getattr(data_studio, "datasets", None)
            if isinstance(raw_ds, dict) and raw_ds and all(
                isinstance(getattr(v, "columns", None), list) and isinstance(getattr(v, "rows", None), list)
                for v in raw_ds.values()
            ):
                ds_map = raw_ds
            else:
                single_ds = getattr(data_studio, "dataset", None)
                if (
                    single_ds is not None
                    and isinstance(getattr(single_ds, "columns", None), list)
                    and isinstance(getattr(single_ds, "rows", None), list)
                ):
                    ds_map = {"Active_Dataset": single_ds}

        wb_sheets = getattr(wb, "sheets", None) if wb is not None else None

        def _sheet_has_data(sh: Any) -> bool:
            grid = getattr(sh, "_grid", None)
            if isinstance(grid, dict) and bool(grid):
                return True
            cells = getattr(sh, "cells", None)
            return isinstance(cells, dict) and bool(cells)

        wb_has_cells = bool(
            isinstance(wb_sheets, dict)
            and any(_sheet_has_data(sh) for sh in wb_sheets.values())
        )
        if wb_has_cells:
            xlsx_out = XlsxExporter.export_workbook_to_xlsx(wb, abs_out)
            sheet_count = len(wb_sheets)
        elif ds_map:
            xlsx_out = XlsxExporter.export_datasets_to_xlsx(ds_map, abs_out)
            sheet_count = len(ds_map)
        else:
            summary_rows: List[List[Any]] = []
            for iid in valid_ids:
                item = project.items[iid]
                sec_txt = (project.get_text(iid) or "").strip()
                summary_rows.append([item.title, len(sec_txt.split()), len(sec_txt)])
            if not summary_rows:
                summary_rows = [[title, word_count, len(assembled)]]
            total_idx = len(summary_rows)
            summary_rows.append([
                "Total",
                sum(r[1] for r in summary_rows),
                sum(r[2] for r in summary_rows),
            ])
            sheets_payload: Dict[str, Dict[str, Any]] = {
                "Manuscript_Summary": {
                    "columns": ["Section", "Words", "Characters"],
                    "rows": summary_rows,
                    "formulas": {
                        (total_idx, 1): f"=SUM(B2:B{total_idx + 1})",
                        (total_idx, 2): f"=SUM(C2:C{total_idx + 1})",
                    },
                }
            }
            extracted_tables = _extract_markdown_tables_for_xlsx(_to_markdown_if_latex(assembled))
            sheets_payload.update(extracted_tables)
            xlsx_out = XlsxExporter.export_sheets_to_xlsx(sheets_payload, abs_out, freeze_header=True)
            sheet_count = len(sheets_payload)

        return {
            **quarto_meta,
            "format": "xlsx",
            "output_path": xlsx_out,
            "sheets_exported": sheet_count,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(xlsx_out) and zipfile.is_zipfile(xlsx_out),
            "summary": (
                f"Compiled {len(valid_ids)} section(s) into Excel Workbook ({sheet_count} sheet(s)): {xlsx_out}"
            ),
        }

    if fmt_key == "ipynb":
        from ..data_studio.notebook_kernel import NotebookDocument

        nb_md = _to_markdown_if_latex(assembled)
        nb_doc = NotebookDocument.from_markdown(nb_md)
        ipynb_out = nb_doc.save_ipynb(abs_out)
        cells_count = len(getattr(nb_doc, "cells", []) or [])
        return {
            **quarto_meta,
            "format": "ipynb",
            "output_path": ipynb_out,
            "cells_count": cells_count,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(ipynb_out) and os.path.getsize(ipynb_out) > 0,
            "summary": (
                f"Compiled {len(valid_ids)} section(s) ({word_count:,} words, {cells_count} cell(s)) "
                f"to Jupyter Notebook (.ipynb): {ipynb_out}"
            ),
        }

    if fmt_key == "beamer":
        beamer_theme = slide_theme if slide_theme and slide_theme.lower() not in ("dark", "light") else "Madrid"
        slides_md = _to_markdown_if_latex(assembled)
        SlideDeckExporter.export_beamer(
            slides_md,
            output_path=abs_out,
            title=title,
            author=author,
            theme=beamer_theme,
        )
        return {
            **quarto_meta,
            "format": "beamer",
            "slide_theme": beamer_theme,
            "output_path": abs_out,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(abs_out),
            "summary": (
                f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) "
                f"to LaTeX Beamer Slides (theme={beamer_theme}): {abs_out}"
            ),
        }

    if fmt_key == "reveal_html":
        reveal_theme = "light" if str(slide_theme or "").lower() == "light" else "dark"
        slides_md = _to_markdown_if_latex(assembled)
        SlideDeckExporter.export_reveal_html(
            slides_md,
            output_path=abs_out,
            title=title,
            author=author,
            theme=reveal_theme,
        )
        return {
            **quarto_meta,
            "format": "reveal_html",
            "slide_theme": reveal_theme,
            "output_path": abs_out,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(abs_out),
            "summary": (
                f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) "
                f"to Reveal.js Offline HTML Slides (theme={reveal_theme}): {abs_out}"
            ),
        }

    if fmt_key == "typst":
        content_md = _to_markdown_if_latex(assembled)
        bib_rel: Optional[str] = None
        if ref_manager is not None and getattr(ref_manager, "references", None):
            try:
                bib_target = os.path.join(os.path.dirname(abs_out), "references.bib")
                ref_manager.export_bibtex(bib_target)
                bib_rel = "references.bib"
            except Exception as exc:
                log_suppressed(_logger, "Failed exporting companion references.bib for Typst compile", exc)
                bib_rel = None
        typ_res = TypstExporter.export_typst(
            content_md,
            output_path=abs_out,
            title=title,
            author=author,
            bibliography=bib_rel,
            compile_pdf=typst_compile_pdf,
        )
        pdf_note = ""
        typ_rc = typ_res.get("returncode")
        typ_err = typ_res.get("error")
        if typst_compile_pdf:
            if typ_res.get("compiled"):
                pdf_note = f"\n  • Typst PDF: {typ_res.get('pdf_path')}"
            else:
                pdf_note = "\n  • Typst PDF: Not compiled (local `typst` CLI unavailable or returned error)"
        typ_file_ok = os.path.isfile(abs_out) and os.path.getsize(abs_out) > 0
        typ_compile_failed = bool(typst_compile_pdf and (typ_err or (typ_rc is not None and typ_rc != 0)))
        typ_passed = bool(typ_file_ok and not typ_compile_failed)
        return {
            **quarto_meta,
            "format": "typst",
            "output_path": abs_out,
            "typ_path": typ_res.get("typ_path"),
            "pdf_path": typ_res.get("pdf_path"),
            "compiled_pdf": bool(typ_res.get("compiled", False)),
            "typst_compile_pdf": bool(typst_compile_pdf),
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": typ_passed,
            "summary": f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) to Typst: {abs_out}{pdf_note}",
        }

    if fmt_key == "latex":
        if is_latex_doc:
            atomic_write(abs_out, assembled)
            if ref_manager is not None and getattr(ref_manager, "references", None):
                try:
                    ref_manager.export_bibtex(os.path.join(os.path.dirname(abs_out), "references.bib"))
                except Exception as exc:
                    log_suppressed(_logger, "Failed exporting companion references.bib alongside LaTeX compile", exc)
        else:
            tex_str = ManuscriptExporter.export_latex(
                assembled, None, title=title, author=author, ref_manager=ref_manager
            )
            atomic_write(abs_out, tex_str)
            if ref_manager is not None and getattr(ref_manager, "references", None):
                try:
                    ref_manager.export_bibtex(os.path.join(os.path.dirname(abs_out), "references.bib"))
                except Exception as exc:
                    log_suppressed(_logger, "Failed exporting companion references.bib alongside LaTeX compile", exc)
        return {
            **quarto_meta,
            "format": "latex",
            "output_path": abs_out,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(abs_out) and os.path.getsize(abs_out) > 0,
            "summary": f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) to LaTeX: {abs_out}",
        }

    if fmt_key == "overleaf_zip":
        ManuscriptExporter.export_overleaf_package(
            assembled, abs_out, title=title, author=author, ref_manager=ref_manager
        )
        return {
            **quarto_meta,
            "format": "overleaf_zip",
            "output_path": abs_out,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(abs_out),
            "summary": f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) to Overleaf ZIP: {abs_out}",
        }

    if fmt_key == "docx":
        degraded_fallback = False
        fallback_reason = ""
        staged_assets_count = 0
        latex_compile_res: Optional[Dict[str, Any]] = None
        if is_latex_doc:
            try:
                from ..export.dual_engine import compile_overleaf_docx

                with tempfile.TemporaryDirectory(prefix="mw_compile_docx_") as tmp_dir:
                    staged_assets_count = _stage_latex_project_assets(project_root, tmp_dir)
                    tex_p = os.path.join(tmp_dir, "main.tex")
                    with open(tex_p, "w", encoding="utf-8") as fh:
                        fh.write(assembled)
                    bib_p = None
                    if ref_manager is not None and getattr(ref_manager, "references", None):
                        bib_p = os.path.join(tmp_dir, "references.bib")
                        try:
                            ref_manager.export_bibtex(bib_p)
                        except Exception as exc:
                            log_suppressed(_logger, "Failed exporting temporary BibTeX for LaTeX->DOCX compile", exc)
                            bib_p = None
                    latex_compile_res = compile_overleaf_docx(tex_p, abs_out, extra_bib=bib_p, title_override=title)
            except Exception as exc:
                degraded_fallback = True
                fallback_reason = str(exc)
                log_suppressed(
                    _logger,
                    "compile_overleaf_docx failed; falling back to lossy import_latex -> export_docx",
                    exc,
                )
                md_fallback = ManuscriptExporter.import_latex(assembled).get("content", assembled)
                md_resolved, bib_text = _resolve_markdown_citations_and_bibliography(md_fallback, ref_manager)
                ManuscriptExporter.export_docx(
                    md_resolved, abs_out, title=title, author=author, bibliography=bib_text
                )
        else:
            md_resolved, bib_text = _resolve_markdown_citations_and_bibliography(assembled, ref_manager)
            ManuscriptExporter.export_docx(
                md_resolved, abs_out, title=title, author=author, bibliography=bib_text
            )

        docx_valid = _is_valid_docx_archive(abs_out)
        openxml_audit = _safe_audit_openxml(abs_out) if docx_valid else {"passed": False}
        ooxml_passed = bool(openxml_audit.get("passed", False))
        # For full LaTeX->DOCX builds (non-degraded), require strict OpenXML compliance + valid archive
        docx_passed = bool(
            docx_valid
            and (
                (not is_latex_doc)
                or degraded_fallback
                or (ooxml_passed and bool((latex_compile_res or {}).get("passed", True)))
            )
        )

        warnings: List[str] = []
        if degraded_fallback:
            warn_msg = (
                "WARNING (DEGRADED FALLBACK): Full LaTeX->DOCX compiler (compile_overleaf_docx) failed "
                f"({fallback_reason}). Export fell back to lossy import_latex -> export_docx; "
                "verify equations, cross-references, and complex LaTeX environments."
            )
            warnings.append(warn_msg)
            summary_str = (
                f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) to Word (.docx): {abs_out}\n"
                f"⚠ {warn_msg}\n"
                f"OpenXML Compliance: {'DEGRADED (fallback structural check PASS)' if ooxml_passed else 'DEGRADED / CHECK FINDINGS'}"
            )
        else:
            summary_str = (
                f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) to Word (.docx): {abs_out}\n"
                f"OpenXML Compliance: {'PASS' if ooxml_passed else 'CHECK FINDINGS'}"
            )
        return {
            **quarto_meta,
            "format": "docx",
            "output_path": abs_out,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "staged_assets": staged_assets_count,
            "openxml_audit": openxml_audit,
            "openxml_passed": ooxml_passed,
            "degraded_fallback": degraded_fallback,
            "fallback_reason": fallback_reason,
            "warnings": warnings,
            "passed": docx_passed,
            "summary": summary_str,
        }

    # --- Dual-Engine Parity Export (Overleaf .zip + Native OpenXML .docx + Audit) ---
    ext = os.path.splitext(abs_out)[1].lower()
    if ext in (".zip", ".docx", ".pdf", ".tex"):
        out_dir = os.path.dirname(abs_out) or os.getcwd()
        stem = os.path.splitext(os.path.basename(abs_out))[0] or "manuscript"
    else:
        out_dir = abs_out
        stem = re.sub(r"[^A-Za-z0-9_\-]+", "_", title).strip("_") or "manuscript"

    os.makedirs(out_dir, exist_ok=True)
    zip_path = os.path.join(out_dir, f"{stem}_overleaf.zip")
    docx_path = os.path.join(out_dir, f"{stem}.docx")

    ManuscriptExporter.export_overleaf_package(
        assembled, zip_path, title=title, author=author, ref_manager=ref_manager
    )
    # Also pack project-contained LaTeX assets (figures/, \input{} subfiles, .cls/.sty) into Overleaf ZIP
    if is_latex_doc and project_root and os.path.isdir(project_root) and os.path.isfile(zip_path):
        with tempfile.TemporaryDirectory(prefix="mw_dual_stage_") as asset_stage:
            if _stage_latex_project_assets(project_root, asset_stage) > 0:
                try:
                    with zipfile.ZipFile(zip_path, "a", compression=zipfile.ZIP_DEFLATED) as zf_app:
                        existing = set(zf_app.namelist())
                        for dp, _, fns in os.walk(asset_stage):
                            for fn in sorted(fns):
                                full_a = os.path.join(dp, fn)
                                arc_rel = os.path.relpath(full_a, asset_stage).replace("\\", "/")
                                if arc_rel not in existing:
                                    zf_app.write(full_a, arc_rel)
                                    existing.add(arc_rel)
                except Exception as exc:
                    log_suppressed(_logger, "Failed appending project assets into Overleaf dual_parity ZIP", exc)

    dual_report: Dict[str, Any] = {}
    openxml_audit: Dict[str, Any] = {}
    pdf_path: Optional[str] = None
    used_dual_engine = False

    try:
        from ..export.dual_engine import dual_compile_and_certify

        dual_report = dual_compile_and_certify(zip_path, out_dir, stem=stem)
        openxml_audit = dual_report.get("openxml_audit", {})
        if dual_report.get("pdf_compile", {}).get("passed"):
            pdf_path = dual_report["pdf_compile"].get("pdf_path")
        used_dual_engine = True
    except Exception as exc:
        log_suppressed(_logger, "dual_compile_and_certify failed; falling back to export_docx", exc)
        dual_report = {"fallback_reason": str(exc), "certified": False}

    degraded_dual = False
    if not os.path.isfile(docx_path):
        degraded_dual = True
        md_fallback = _to_markdown_if_latex(assembled)
        md_resolved, bib_text = _resolve_markdown_citations_and_bibliography(md_fallback, ref_manager)
        ManuscriptExporter.export_docx(md_resolved, docx_path, title=title, author=author, bibliography=bib_text)
        openxml_audit = _safe_audit_openxml(docx_path)
    elif not openxml_audit:
        openxml_audit = _safe_audit_openxml(docx_path)

    ooxml_passed = bool(openxml_audit.get("passed", False))
    pdf_passed = bool(dual_report.get("pdf_compile", {}).get("passed", False))
    parity_passed = bool(dual_report.get("parity_audit", {}).get("passed", False))
    certified = bool(dual_report.get("certified", False))
    dual_passed = bool(
        os.path.isfile(zip_path)
        and _is_valid_docx_archive(docx_path)
        and used_dual_engine
        and not degraded_dual
        and ooxml_passed
        and pdf_passed
        and parity_passed
        and certified
    )

    findings = openxml_audit.get("findings") or openxml_audit.get("violations") or []
    summary_lines = [
        f"Dual-Engine Parity Export {'CERTIFIED' if dual_passed else 'NOT CERTIFIED'} ({len(valid_ids)} section(s), {word_count:,} words):",
        f"  • Overleaf Package: {zip_path}",
        f"  • Native Word (.docx): {docx_path}",
    ]
    if pdf_path and os.path.isfile(pdf_path):
        summary_lines.append(f"  • Overleaf PDF: {pdf_path}")
    else:
        summary_lines.append("  • Overleaf PDF: FAILED / Unavailable (Overleaf .zip ready)")
    if degraded_dual or not used_dual_engine:
        reason = dual_report.get("fallback_reason", "dual_engine unavailable")
        summary_lines.append(
            f"  • ⚠ WARNING (DEGRADED FALLBACK): Dual-engine certification fell back to lossy Markdown→DOCX ({reason})."
        )
    elif not certified:
        cert_reason = dual_report.get("certification_reason") or "Parity certification failed."
        summary_lines.append(f"  • ⚠ CERTIFICATION BLOCKED: {cert_reason}")
    summary_lines.append(
        f"  • ISO/IEC 29500 OpenXML Audit: {'PASS' if ooxml_passed else f'ISSUES ({len(findings)})'}"
    )

    return {
        **quarto_meta,
        "format": "dual_parity",
        "output_path": out_dir,
        "overleaf_zip": zip_path,
        "docx_path": docx_path,
        "pdf_path": pdf_path,
        "used_dual_engine": used_dual_engine,
        "degraded_fallback": bool(degraded_dual or not used_dual_engine),
        "certified": certified,
        "pdf_passed": pdf_passed,
        "openxml_passed": ooxml_passed,
        "parity_passed": parity_passed,
        "openxml_audit": openxml_audit,
        "dual_report": dual_report,
        "items_compiled": len(valid_ids),
        "words": word_count,
        "passed": dual_passed,
        "summary": "\n".join(summary_lines),
    }


# ==============================================================================
# Async QThread Worker & Compile / Dual-Engine Export Dialog
# ==============================================================================


class _CompileWorker(QThread):
    """Runs `compile_project()` off the main Qt GUI thread with cooperative cancellation."""

    finished = pyqtSignal(object)
    error = pyqtSignal(str)
    worker_stopped = pyqtSignal()

    def __init__(
        self,
        project: MultiWriterProject,
        selected_item_ids: Sequence[str],
        fmt: str,
        output_path: str,
        ref_manager: Any = None,
        compile_kwargs: Optional[Dict[str, Any]] = None,
    ):
        super().__init__()
        self.project = project
        self.selected_item_ids = list(selected_item_ids)
        self.fmt = fmt
        self.output_path = output_path
        self.ref_manager = ref_manager
        self.compile_kwargs = dict(compile_kwargs or {})
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()
        if hasattr(self, "requestInterruption"):
            self.requestInterruption()

    def _is_cancelled(self) -> bool:
        interrupted = self.isInterruptionRequested() if hasattr(self, "isInterruptionRequested") else False
        return bool(interrupted or self._cancel_event.is_set())

    def run(self) -> None:
        try:
            if self._is_cancelled():
                return
            result = compile_project(
                self.project,
                self.selected_item_ids,
                self.fmt,
                self.output_path,
                ref_manager=self.ref_manager,
                **self.compile_kwargs,
            )
            if not self._is_cancelled():
                self.finished.emit(result)
        except Exception as exc:
            if not self._is_cancelled():
                self.error.emit(str(exc))
        finally:
            self.worker_stopped.emit()


class CompileDialog(QDialog):
    """Interactive Manuscript Compiler & Dual-Engine Parity Export Dialog."""

    EPUB_STYLE_OPTIONS: List[Tuple[str, str]] = [
        ("Classic Literary", "classic"),
        ("Modern Editorial", "modern"),
        ("Minimal Swiss", "minimal"),
        ("Academic Monograph", "academic"),
    ]
    REVEAL_THEME_OPTIONS: List[Tuple[str, str]] = [
        ("Dark Slate", "dark"),
        ("Clean Light", "light"),
    ]
    BEAMER_THEME_OPTIONS: List[Tuple[str, str]] = [
        ("Madrid (Default)", "Madrid"),
        ("Boadilla", "Boadilla"),
        ("Berlin", "Berlin"),
        ("Copenhagen", "Copenhagen"),
        ("Metropolis", "metropolis"),
    ]
    PPTX_THEME_OPTIONS: List[Tuple[str, str]] = [
        ("Academic Light", "academic_light"),
        ("Midnight Dark", "midnight_dark"),
        ("Editorial Sepia", "editorial_sepia"),
    ]

    def __init__(
        self,
        project: Optional[MultiWriterProject] = None,
        ref_manager: Any = None,
        dark: bool = True,
        mode: Optional[str] = None,
        parent: Any = None,
        data_studio: Any = None,
    ):
        super().__init__(parent)
        self.project: Optional[MultiWriterProject] = project
        self.ref_manager: Any = ref_manager
        self.data_studio: Any = data_studio
        self.last_result: Optional[Dict[str, Any]] = None
        self._theme_mode: str = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme: bool = (self._theme_mode == "dark")
        self._last_suggested_output: str = ""
        self._user_custom_output: bool = False
        self._compile_worker: Optional[_CompileWorker] = None
        self._retired_workers: List[Any] = []

        self.setWindowTitle("Compile & Dual-Engine Export")
        self.resize(700, 620)
        self._init_ui()
        self._populate_chapters()
        self._suggest_default_output(force=True)
        self._update_format_options_visibility()
        self.apply_theme(dark=self._is_dark_theme, mode=self._theme_mode)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)

        # Header & Select All / None
        hdr = QHBoxLayout()
        self.lbl_chapters = QLabel("<b>Manuscript Sections (Binder Order):</b>")
        hdr.addWidget(self.lbl_chapters)
        hdr.addStretch(1)

        self.btn_select_all = QPushButton("Select All")
        self.btn_select_all.setProperty("variant", "subtle")
        self.btn_select_all.clicked.connect(lambda _c=False: self._set_all_checked(True))
        hdr.addWidget(self.btn_select_all)

        self.btn_select_none = QPushButton("Select None")
        self.btn_select_none.setProperty("variant", "subtle")
        self.btn_select_none.clicked.connect(lambda _c=False: self._set_all_checked(False))
        hdr.addWidget(self.btn_select_none)

        layout.addLayout(hdr)

        self.chapter_list = QListWidget()
        layout.addWidget(self.chapter_list, 1)

        # Format selector
        fmt_row = QHBoxLayout()
        fmt_row.setSpacing(8)
        fmt_row.addWidget(QLabel("Export Format:"))
        self.cb_format = QComboBox()
        for label, key, _ext in COMPILE_FORMATS:
            self.cb_format.addItem(label, key)
        self.cb_format.currentIndexChanged.connect(self._on_format_changed)
        fmt_row.addWidget(self.cb_format, 1)
        layout.addLayout(fmt_row)

        # Format-specific compiler options (Typst PDF, EPUB style/drop caps, Slide theme)
        self.typst_opts_widget = QWidget()
        typst_row = QHBoxLayout(self.typst_opts_widget)
        typst_row.setContentsMargins(0, 0, 0, 0)
        typst_row.setSpacing(8)
        self.chk_typst_compile_pdf = QCheckBox("Compile Typst source to PDF (requires local typst CLI)")
        self.chk_typst_compile_pdf.setChecked(False)
        typst_row.addWidget(self.chk_typst_compile_pdf)
        layout.addWidget(self.typst_opts_widget)

        self.epub_opts_widget = QWidget()
        epub_row = QHBoxLayout(self.epub_opts_widget)
        epub_row.setContentsMargins(0, 0, 0, 0)
        epub_row.setSpacing(8)
        self.lbl_epub_style = QLabel("EPUB Style:")
        epub_row.addWidget(self.lbl_epub_style)
        self.cb_epub_style = QComboBox()
        for lbl, val in self.EPUB_STYLE_OPTIONS:
            self.cb_epub_style.addItem(lbl, val)
        epub_row.addWidget(self.cb_epub_style, 1)
        self.chk_epub_drop_caps = QCheckBox("Drop Caps")
        self.chk_epub_drop_caps.setChecked(True)
        epub_row.addWidget(self.chk_epub_drop_caps)
        layout.addWidget(self.epub_opts_widget)

        self.slide_opts_widget = QWidget()
        slide_row = QHBoxLayout(self.slide_opts_widget)
        slide_row.setContentsMargins(0, 0, 0, 0)
        slide_row.setSpacing(8)
        self.lbl_slide_theme = QLabel("Slide Theme:")
        slide_row.addWidget(self.lbl_slide_theme)
        self.cb_slide_theme = QComboBox()
        for lbl, val in self.REVEAL_THEME_OPTIONS:
            self.cb_slide_theme.addItem(lbl, val)
        slide_row.addWidget(self.cb_slide_theme, 1)
        layout.addWidget(self.slide_opts_widget)

        # Output path picker
        out_row = QHBoxLayout()
        out_row.setSpacing(6)
        out_row.addWidget(QLabel("Output Path:"))
        self.txt_output = QLineEdit()
        self.txt_output.setPlaceholderText("Choose destination file or directory...")
        out_row.addWidget(self.txt_output, 1)

        self.btn_browse = QPushButton("Browse...")
        self.btn_browse.clicked.connect(lambda _c=False: self._browse_output())
        out_row.addWidget(self.btn_browse)
        layout.addLayout(out_row)

        # Strictly Opt-In Quarto {python}/{r} Code-Chunk Execution Toggle (Default: False!)
        self.chk_execute_quarto = QCheckBox("Execute Quarto {python}/{r} code chunks before compile")
        self.chk_execute_quarto.setChecked(False)
        self.chk_execute_quarto.setToolTip(
            "Disabled by default for air-gapped safety. Check ONLY to run fenced {python}/{r} "
            "Quarto code chunks locally before exporting."
        )
        layout.addWidget(self.chk_execute_quarto)

        # Indeterminate progress indicator (visible only during async compile)
        self.progress_bar = QProgressBar()
        if hasattr(self.progress_bar, "setRange"):
            self.progress_bar.setRange(0, 0)
        if hasattr(self.progress_bar, "setTextVisible"):
            self.progress_bar.setTextVisible(False)
        if hasattr(self.progress_bar, "setVisible"):
            self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        # Live status & OpenXML audit summary
        self.lbl_status_hdr = QLabel("<b>Compile & Compliance Report:</b>")
        layout.addWidget(self.lbl_status_hdr)

        self.txt_status = QPlainTextEdit()
        self.txt_status.setReadOnly(True)
        self.txt_status.setMaximumHeight(140)
        self.txt_status.setPlainText("Ready to compile selected manuscript chapters.")
        layout.addWidget(self.txt_status)

        # Action row
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        self.btn_cancel_compile = QPushButton("Cancel Compile")
        self.btn_cancel_compile.setVisible(False)
        self.btn_cancel_compile.clicked.connect(lambda _c=False: self.cancel_compile())
        btn_row.addWidget(self.btn_cancel_compile)

        self.btn_compile = QPushButton("Compile Manuscript")
        self.btn_compile.setProperty("variant", "primary")
        self.btn_compile.clicked.connect(lambda _c=False: self.run_compile(blocking=False))
        btn_row.addWidget(self.btn_compile)

        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(lambda _c=False: self.close())
        btn_row.addWidget(self.btn_close)

        layout.addLayout(btn_row)

    def _on_format_changed(self, *_args) -> None:
        self._suggest_default_output(force=False)
        self._update_format_options_visibility()

    def _update_format_options_visibility(self) -> None:
        fmt_key = self.get_selected_format()
        if hasattr(self, "typst_opts_widget"):
            self.typst_opts_widget.setVisible(fmt_key == "typst")
        if hasattr(self, "epub_opts_widget"):
            self.epub_opts_widget.setVisible(fmt_key == "epub")
        if hasattr(self, "slide_opts_widget"):
            is_slides = fmt_key in ("beamer", "reveal_html", "pptx")
            self.slide_opts_widget.setVisible(is_slides)
            if is_slides and hasattr(self, "cb_slide_theme"):
                if fmt_key == "pptx":
                    desired_opts = self.PPTX_THEME_OPTIONS
                elif fmt_key == "beamer":
                    desired_opts = self.BEAMER_THEME_OPTIONS
                else:
                    desired_opts = self.REVEAL_THEME_OPTIONS
                existing_vals = [self.cb_slide_theme.itemData(i) for i in range(self.cb_slide_theme.count())]
                target_vals = [val for _lbl, val in desired_opts]
                if existing_vals != target_vals:
                    self.cb_slide_theme.blockSignals(True)
                    try:
                        self.cb_slide_theme.clear()
                        for lbl, val in desired_opts:
                            self.cb_slide_theme.addItem(lbl, val)
                    finally:
                        self.cb_slide_theme.blockSignals(False)

    def _populate_chapters(self) -> None:
        self.chapter_list.clear()
        if not self.project:
            return
        for item in get_manuscript_compile_items(self.project):
            words = len((self.project.get_text(item.id) or "").split())
            suffix = " [unused]" if item.is_unused else ""
            li = QListWidgetItem(f"{item.title} ({words:,} words){suffix}")
            li.setData(Qt.ItemDataRole.UserRole, item.id)
            li.setFlags(li.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            li.setCheckState(
                Qt.CheckState.Unchecked if item.is_unused else Qt.CheckState.Checked
            )
            self.chapter_list.addItem(li)

    def _set_all_checked(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.chapter_list.count()):
            li = self.chapter_list.item(i)
            if li is not None:
                li.setCheckState(state)

    def _suggest_default_output(self, force: bool = False) -> None:
        if not self.project:
            return
        current_text = self.txt_output.text().strip()
        # Preserve any user-browsed or manually entered output path when switching formats
        if not force and current_text and (
            self._user_custom_output
            or (self._last_suggested_output and current_text != self._last_suggested_output)
        ):
            return
        safe_title = re.sub(r"[^A-Za-z0-9_\-]+", "_", self.project.title or "manuscript").strip("_") or "manuscript"
        fmt_key = self.get_selected_format()
        ext_map = {key: ext for _lbl, key, ext in COMPILE_FORMATS}
        ext = ext_map.get(fmt_key, ".docx")
        base_dir = os.path.join(self.project.root_dir, "exports")
        if fmt_key == "dual_parity":
            suggested = os.path.join(base_dir, f"{safe_title}_dual_parity")
        else:
            suggested = os.path.join(base_dir, f"{safe_title}{ext}")
        self._last_suggested_output = suggested
        self._user_custom_output = False
        self.txt_output.setText(suggested)

    def _browse_output(self) -> None:
        fmt_key = self.get_selected_format()
        if fmt_key == "dual_parity":
            chosen = QFileDialog.getExistingDirectory(self, "Select Output Directory for Dual-Engine Export")
            if chosen:
                self._user_custom_output = True
                self.txt_output.setText(chosen)
            return
        filters = {
            "docx": "Word Documents (*.docx)",
            "odt": "LibreOffice OpenDocument Text (*.odt)",
            "overleaf_zip": "ZIP Archives (*.zip)",
            "latex": "LaTeX Files (*.tex)",
            "pptx": "PowerPoint Presentations (*.pptx)",
            "xlsx": "Excel Workbooks (*.xlsx)",
            "ipynb": "Jupyter Notebooks (*.ipynb)",
            "epub": "EPUB 3 Books (*.epub)",
            "fountain_pdf": "Fountain Screenplay PDF (*.pdf)",
            "beamer": "LaTeX Beamer Slides (*.tex)",
            "reveal_html": "Reveal.js Offline HTML Slides (*.html)",
            "typst": "Typst Documents (*.typ)",
            "markdown": "Markdown Files (*.md)",
            "html": "HTML Files (*.html)",
        }
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save Compiled Manuscript", self.txt_output.text(), filters.get(fmt_key, "All Files (*)")
        )
        if chosen:
            self._user_custom_output = True
            self.txt_output.setText(chosen)

    def get_available_formats(self) -> List[str]:
        return [key for _lbl, key, _ext in COMPILE_FORMATS]

    def is_quarto_execute_enabled(self) -> bool:
        return bool(self.chk_execute_quarto.isChecked())

    def set_quarto_execute_enabled(self, enabled: bool) -> None:
        self.chk_execute_quarto.setChecked(bool(enabled))

    def is_typst_compile_pdf_enabled(self) -> bool:
        return bool(self.chk_typst_compile_pdf.isChecked())

    def set_typst_compile_pdf_enabled(self, enabled: bool) -> None:
        self.chk_typst_compile_pdf.setChecked(bool(enabled))

    def get_epub_style(self) -> str:
        val = self.cb_epub_style.currentData() if hasattr(self, "cb_epub_style") else None
        return str(val) if val else "classic"

    def set_epub_style(self, style: str) -> None:
        if hasattr(self, "cb_epub_style"):
            idx = self.cb_epub_style.findData(str(style).strip().lower())
            if idx >= 0:
                self.cb_epub_style.setCurrentIndex(idx)

    def is_epub_drop_caps_enabled(self) -> bool:
        return bool(self.chk_epub_drop_caps.isChecked()) if hasattr(self, "chk_epub_drop_caps") else True

    def set_epub_drop_caps_enabled(self, enabled: bool) -> None:
        if hasattr(self, "chk_epub_drop_caps"):
            self.chk_epub_drop_caps.setChecked(bool(enabled))

    def get_slide_theme(self) -> str:
        val = self.cb_slide_theme.currentData() if hasattr(self, "cb_slide_theme") else None
        if val:
            return str(val)
        return "Madrid" if self.get_selected_format() == "beamer" else "dark"

    def set_slide_theme(self, theme: str) -> None:
        if hasattr(self, "cb_slide_theme"):
            idx = self.cb_slide_theme.findData(str(theme).strip())
            if idx < 0:
                idx = self.cb_slide_theme.findData(str(theme).strip().lower())
            if idx >= 0:
                self.cb_slide_theme.setCurrentIndex(idx)

    def get_selected_item_ids(self) -> List[str]:
        selected: List[str] = []
        for i in range(self.chapter_list.count()):
            li = self.chapter_list.item(i)
            if li is not None and li.checkState() == Qt.CheckState.Checked:
                item_id = li.data(Qt.ItemDataRole.UserRole)
                if item_id:
                    selected.append(str(item_id))
        return selected

    def get_selected_format(self) -> str:
        val = self.cb_format.currentData()
        return str(val) if val else "docx"

    def set_selected_format(self, fmt_key: str) -> None:
        idx = self.cb_format.findData(fmt_key)
        if idx >= 0:
            self.cb_format.setCurrentIndex(idx)
            self._update_format_options_visibility()

    def _collect_compile_kwargs(self) -> Dict[str, Any]:
        return {
            "execute_quarto_chunks": self.is_quarto_execute_enabled(),
            "epub_style": self.get_epub_style(),
            "epub_drop_caps": self.is_epub_drop_caps_enabled(),
            "slide_theme": self.get_slide_theme(),
            "typst_compile_pdf": self.is_typst_compile_pdf_enabled(),
            "data_studio": self.data_studio,
        }

    def _set_compiling_ui_state(self, compiling: bool) -> None:
        self.btn_compile.setEnabled(not compiling)
        if hasattr(self.btn_compile, "setText"):
            self.btn_compile.setText("Compiling..." if compiling else "Compile Manuscript")
        self.cb_format.setEnabled(not compiling)
        self.btn_browse.setEnabled(not compiling)
        self.progress_bar.setVisible(compiling)
        self.btn_cancel_compile.setVisible(compiling)
        self.btn_cancel_compile.setEnabled(compiling)

    def _cleanup_retired_worker(self, worker: Any) -> None:
        if worker is None:
            return
        try:
            if hasattr(worker, "isRunning") and worker.isRunning() and hasattr(worker, "wait"):
                worker.wait(500)
            if hasattr(worker, "isRunning") and worker.isRunning():
                # Keep live QThread reference retained until OS thread actually exits (zero SIGABRT)
                if worker not in self._retired_workers:
                    self._retired_workers.append(worker)
                if worker is self._compile_worker:
                    self._compile_worker = None
                return
        except Exception as exc:
            log_suppressed(_logger, "Failed waiting for _CompileWorker exit during cleanup", exc)
            return
        if worker in self._retired_workers:
            self._retired_workers.remove(worker)
        if worker is self._compile_worker:
            self._compile_worker = None

    def _on_worker_finished(self, worker: Any, result: Dict[str, Any]) -> None:
        is_current = (worker is self._compile_worker)
        self._cleanup_retired_worker(worker)
        if not is_current:
            return
        self.last_result = result
        self._set_compiling_ui_state(False)
        self.txt_status.setPlainText(result.get("summary", "Compilation succeeded."))

    def _on_worker_error(self, worker: Any, err_msg: str) -> None:
        is_current = (worker is self._compile_worker)
        self._cleanup_retired_worker(worker)
        if not is_current:
            return
        self._set_compiling_ui_state(False)
        self.txt_status.setPlainText(f"Compilation failed:\n{err_msg}")

    def cancel_compile(self) -> bool:
        """Cooperatively cancel an in-flight async compile worker."""
        worker = self._compile_worker
        if worker is None:
            return False
        try:
            worker.cancel()
        except Exception as exc:
            log_suppressed(_logger, "Failed cancelling active _CompileWorker", exc)
        if worker not in self._retired_workers:
            self._retired_workers.append(worker)
        self._compile_worker = None
        self._set_compiling_ui_state(False)
        self.txt_status.setPlainText("Compilation cancelled by user.")
        return True

    def shutdown(self, timeout_ms: int = 2000) -> None:
        """Gracefully cancel and wait for any active compile worker thread."""
        candidates = []
        if self._compile_worker is not None:
            candidates.append(self._compile_worker)
            self._compile_worker = None
        candidates.extend(self._retired_workers)
        still_running: List[Any] = []
        for w in candidates:
            if w is None:
                continue
            try:
                w.cancel()
            except Exception as exc:
                log_suppressed(_logger, "Failed requesting cancellation on _CompileWorker during shutdown", exc)
            try:
                if hasattr(w, "isRunning") and w.isRunning() and hasattr(w, "wait"):
                    w.wait(int(timeout_ms))
                if hasattr(w, "isRunning") and w.isRunning():
                    still_running.append(w)
            except Exception as exc:
                log_suppressed(_logger, "Failed waiting on _CompileWorker during shutdown", exc)
        self._retired_workers = still_running

    def closeEvent(self, event) -> None:
        self.shutdown(timeout_ms=2000)
        if hasattr(super(), "closeEvent") and (
            not PYQT_AVAILABLE
            or (QtGui is not None and hasattr(QtGui, "QCloseEvent") and isinstance(event, QtGui.QCloseEvent))
        ):
            super().closeEvent(event)
        if hasattr(event, "accept"):
            event.accept()

    def run_compile(self, *, blocking: Optional[bool] = None) -> Optional[Dict[str, Any]]:
        """
        Run compilation for checked chapters and display live status / OpenXML report.
        Uses `_CompileWorker` (async `QThread`) when `PYQT_AVAILABLE` and either
        `blocking=False` (GUI button click) or the dialog is visibly open (`isVisible()`).
        Uses the synchronous path in headless mode or when `blocking=True` (or when called
        programmatically on a hidden dialog in unit tests).
        """
        if self._compile_worker is not None and hasattr(self._compile_worker, "isRunning") and self._compile_worker.isRunning():
            return None
        if not self.project:
            self.txt_status.setPlainText("No project loaded.")
            return None
        selected = self.get_selected_item_ids()
        if not selected:
            self.txt_status.setPlainText("Select at least one manuscript section to compile.")
            return None
        out_path = self.txt_output.text().strip()
        if not out_path:
            self.txt_status.setPlainText("Choose a valid output path first.")
            return None

        fmt_key = self.get_selected_format()
        kwargs = self._collect_compile_kwargs()

        use_async = False
        if blocking is False and PYQT_AVAILABLE:
            use_async = True
        elif blocking is None and PYQT_AVAILABLE and hasattr(self, "isVisible") and bool(self.isVisible()):
            use_async = True

        if use_async:
            self._set_compiling_ui_state(True)
            self.txt_status.setPlainText("Compiling...")
            worker = _CompileWorker(
                self.project,
                selected,
                fmt_key,
                out_path,
                ref_manager=self.ref_manager,
                compile_kwargs=kwargs,
            )
            worker.finished.connect(lambda res, _w=worker: self._on_worker_finished(_w, res))
            worker.error.connect(lambda err, _w=worker: self._on_worker_error(_w, err))
            worker.worker_stopped.connect(lambda _w=worker: self._cleanup_retired_worker(_w))
            self._compile_worker = worker
            worker.start()
            return None

        self.txt_status.setPlainText("Compiling...")
        try:
            result = compile_project(
                self.project,
                selected,
                fmt_key,
                out_path,
                ref_manager=self.ref_manager,
                **kwargs,
            )
            self.last_result = result
            self.txt_status.setPlainText(result.get("summary", "Compilation succeeded."))
            return result
        except Exception as exc:
            log_suppressed(_logger, f"CompileDialog failed compiling format '{fmt_key}'", exc)
            self.txt_status.setPlainText(f"Compilation failed:\n{exc}")
            return None

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        self.setStyleSheet(
            f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
            f"QLabel {{ color: {t['text']}; background: transparent; }}"
            f"QListWidget, QLineEdit, QComboBox {{ background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; }}"
            f"QCheckBox {{ color: {t['text']}; font-size: 12px; }}"
        )
        self.txt_status.setStyleSheet(
            f"background-color: {t['input_bg']}; color: {t['text']}; border: 1px solid {t['border']};"
        )
        for chk_attr in ("chk_execute_quarto", "chk_typst_compile_pdf", "chk_epub_drop_caps"):
            chk = getattr(self, chk_attr, None)
            if chk is not None and hasattr(chk, "setStyleSheet"):
                chk.setStyleSheet(f"color: {t['text']}; font-size: 12px;")
