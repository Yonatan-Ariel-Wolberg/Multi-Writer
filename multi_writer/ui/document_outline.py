r"""
Multi-Writer — InkFlow & Typeset Studio: Live Document Outline Navigator
==============================================================================
Module:       multi_writer.ui.document_outline
Layer:        Desktop UI — Intra-Document Outline Panel
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`re`); `multi_writer.ui.{headless_qt,theme}`

Purpose:
    Extracts structured intra-document headings (`extract_document_headings`)
    from Markdown (`#`..`######`, ignoring code fences) and LaTeX (`\part`..
    `\subsubsection`, ignoring comments/verbatim) into a 3-theme
    `DocumentOutlinePanel` for instant line-level navigation.

Security & Rootless Invariants:
    - Pure-Python linear scan, offline, LGPLv3 `PySide6`-first via
      `headless_qt` stubs.

Key Exports:
    - `extract_document_headings`, `DocumentOutlinePanel`
"""

import re
from typing import Any, Dict, List, Optional

from ..core.logging_utils import get_logger, log_suppressed
from .headless_qt import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    Qt,
    QVBoxLayout,
    pyqtSignal,
)
from .theme import get_theme_tokens, normalize_theme_mode

_logger = get_logger("ui.document_outline")

_MD_HEADING_RE = re.compile(r"^\s*(#{1,6})\s+(.+?)\s*#*\s*$")
_MD_FENCE_RE = re.compile(r"^\s*(?:```|~~~)")
_TEX_HEADING_RE = re.compile(
    r"\\(part|chapter|section|subsection|subsubsection|paragraph)\*?\s*(?:\[[^\]]*\])?\s*\{"
)
_TEX_VERBATIM_BEGIN_RE = re.compile(r"\\begin\{(?:verbatim|lstlisting|minted|comment)\*?\}")
_TEX_VERBATIM_END_RE = re.compile(r"\\end\{(?:verbatim|lstlisting|minted|comment)\*?\}")

_TEX_LEVEL_MAP: Dict[str, int] = {
    "part": 1,
    "chapter": 1,
    "section": 2,
    "subsection": 3,
    "subsubsection": 4,
    "paragraph": 5,
}


def _extract_braced_title(line: str, open_brace_idx: int) -> str:
    """Extract balanced `{...}` content starting at `open_brace_idx` cleanly."""
    depth = 0
    chars: List[str] = []
    for idx in range(open_brace_idx, len(line)):
        ch = line[idx]
        if ch == "{":
            if depth > 0:
                chars.append(ch)
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                break
            chars.append(ch)
        elif depth > 0:
            chars.append(ch)
    raw = "".join(chars).strip()
    # Strip lightweight inline formatting commands like \textbf{...} or \emph{...}
    cleaned = re.sub(r"\\(?:textbf|textit|emph|texttt|textsc|mathrm)\{([^{}]*)\}", r"\1", raw)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _strip_tex_comment(line: str) -> str:
    """Strip unescaped `%` LaTeX comments from a line."""
    for idx, ch in enumerate(line):
        if ch == "%":
            # Count preceding consecutive backslashes
            bs = 0
            j = idx - 1
            while j >= 0 and line[j] == "\\":
                bs += 1
                j -= 1
            if bs % 2 == 0:
                return line[:idx]
    return line


def extract_document_headings(text: str) -> List[Dict[str, Any]]:
    """
    Parse Markdown and LaTeX structural headings with exact 1-based line numbers.

    Returns a list of dicts:
        {"line_no": int, "level": int, "title": str, "kind": "markdown" | "latex"}
    """
    if not text:
        return []

    headings: List[Dict[str, Any]] = []
    in_md_fence = False
    in_tex_verbatim = False

    for line_no, raw_line in enumerate(str(text).splitlines(), start=1):
        if _MD_FENCE_RE.match(raw_line):
            in_md_fence = not in_md_fence
            continue
        if in_md_fence:
            continue

        if _TEX_VERBATIM_BEGIN_RE.search(raw_line):
            in_tex_verbatim = True
            continue
        if in_tex_verbatim:
            if _TEX_VERBATIM_END_RE.search(raw_line):
                in_tex_verbatim = False
            continue

        m_md = _MD_HEADING_RE.match(raw_line)
        if m_md:
            level = len(m_md.group(1))
            title = m_md.group(2).strip()
            if title:
                headings.append({
                    "line_no": line_no,
                    "level": level,
                    "title": title,
                    "kind": "markdown",
                })
            continue

        no_comment = _strip_tex_comment(raw_line)
        m_tex = _TEX_HEADING_RE.search(no_comment)
        if m_tex:
            cmd = m_tex.group(1)
            brace_idx = m_tex.end() - 1
            title = _extract_braced_title(no_comment, brace_idx)
            if title:
                headings.append({
                    "line_no": line_no,
                    "level": _TEX_LEVEL_MAP.get(cmd, 2),
                    "title": title,
                    "kind": "latex",
                })

    return headings


class DocumentOutlinePanel(QFrame):
    """Compact 3-theme-aware intra-document heading navigator embedded under the Binder."""

    heading_selected = pyqtSignal(int)  # 1-based line number

    def __init__(self, parent: Any = None):
        super().__init__(parent)
        self.setObjectName("DocumentOutlinePanel")
        self._headings: List[Dict[str, Any]] = []
        self._is_dark_theme: bool = False
        self._theme_mode: str = "light"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.header = QFrame(self)
        hdr = QHBoxLayout(self.header)
        hdr.setContentsMargins(10, 6, 10, 4)
        hdr.setSpacing(6)
        self.lbl_title = QLabel("DOCUMENT OUTLINE")
        hdr.addWidget(self.lbl_title, 1)
        self.lbl_count = QLabel("0")
        hdr.addWidget(self.lbl_count)
        layout.addWidget(self.header)

        self.list_headings = QListWidget()
        self.list_headings.setMaximumHeight(180)
        self.list_headings.itemClicked.connect(self._on_item_activated)
        self.list_headings.itemDoubleClicked.connect(self._on_item_activated)
        layout.addWidget(self.list_headings)

        self.apply_theme(False, mode="light")

    def headings(self) -> List[Dict[str, Any]]:
        return list(self._headings)

    def set_document_text(self, text: str) -> List[Dict[str, Any]]:
        """Re-parse active document headings and refresh the outline navigator list."""
        self._headings = extract_document_headings(text)
        self.list_headings.clear()
        for entry in self._headings:
            indent = "  " * max(0, int(entry["level"]) - 1)
            prefix = "§ " if entry["kind"] == "latex" else ""
            item = QListWidgetItem(f"{indent}{prefix}{entry['title']}  (L{entry['line_no']})")
            if hasattr(item, "setData") and hasattr(Qt, "ItemDataRole"):
                item.setData(Qt.ItemDataRole.UserRole, int(entry["line_no"]))
            self.list_headings.addItem(item)
        self.lbl_count.setText(str(len(self._headings)))
        return list(self._headings)

    def _on_item_activated(self, item: Any) -> None:
        if item is None:
            return
        line_no = None
        if hasattr(item, "data") and hasattr(Qt, "ItemDataRole"):
            line_no = item.data(Qt.ItemDataRole.UserRole)
        if line_no is not None:
            try:
                self.heading_selected.emit(int(line_no))
            except (TypeError, ValueError) as exc:
                log_suppressed(_logger, f"Invalid outline heading line number {line_no!r}", exc)

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        self.setStyleSheet(
            f"QFrame#DocumentOutlinePanel {{ background-color: {t['surface']}; border-top: 1px solid {t['divider']}; }}"
        )
        self.lbl_title.setStyleSheet(
            f"color: {t['text_muted']}; font-size: 10px; font-weight: 700; letter-spacing: 0.8px;"
        )
        self.lbl_count.setStyleSheet(
            f"color: {t['text_muted']}; font-size: 10px; font-weight: 600;"
        )
        self.list_headings.setStyleSheet(
            f"QListWidget {{ background-color: {t['surface']}; color: {t['text']}; border: none; "
            f"padding: 2px 6px 6px 6px; font-size: 12px; outline: none; }}"
            f"QListWidget::item {{ padding: 3px 6px; border-radius: 4px; }}"
            f"QListWidget::item:selected {{ background-color: {t['selection_bg']}; color: {t['selection_text']}; }}"
        )
