r"""
Multi-Writer — TabulaPress: Visual Complex Table Builder Dialog & Model
==============================================================================
Module:       multi_writer.ui.table_builder_dialog
Layer:        Desktop UI — TabulaPress Visual Table Designer
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib; optional LGPLv3 `PySide6` via `headless_qt`,
              optional `python-docx`

Purpose:
    Provides TabulaPress's offline visual designer (`ComplexTableBuilderDialog`)
    and pure-Python model (`ComplexTableModel`, `TableCellSpec`) supporting
    multi-column/multi-row merges (`\multicolumn`/`\multirow`/OOXML `gridSpan`
    & `vMerge`), diagonal headers (`\diagbox` / `<w:tl2br/>`), grouped super-
    headers, panel banners, footnotes, live 3-theme HTML preview, and 1-click
    export to LaTeX Booktabs, Markdown, HTML, and ISO/IEC 29500 `.docx`.

Security & Rootless Invariants:
    - Pure-Python model works headlessly; HTML previews escape cell text cleanly
      and emitted `.docx` tables pass `audit_openxml_compliance()`.

Key Exports:
    - `TableCellSpec`, `ComplexTableModel`, `ComplexTableBuilderDialog`
"""

from __future__ import annotations

import html
import os
import re
import zipfile
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from xml.sax.saxutils import escape as _xml_escape

from ..core.logging_utils import get_logger, log_suppressed
from .headless_qt import (
    QT_AVAILABLE,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
    Qt,
    _BaseHeadlessWidget,
    _DummySignal,
)
from .qt_compat import QtWidgets, Signal
from .theme import get_theme_tokens, normalize_theme_mode

_logger = get_logger("ui.table_builder_dialog")


# Real Qt QTableWidget or clean headless fallback (zero direct PyQt imports)
if QT_AVAILABLE and QtWidgets is not None:
    QTableWidget = QtWidgets.QTableWidget
    QTableWidgetItem = QtWidgets.QTableWidgetItem
else:
    class _HeadlessSelectionRange:
        def __init__(self, top: int, left: int, bottom: int, right: int) -> None:
            self._top = int(top)
            self._left = int(left)
            self._bottom = int(bottom)
            self._right = int(right)

        def topRow(self) -> int:
            return self._top

        def leftColumn(self) -> int:
            return self._left

        def bottomRow(self) -> int:
            return self._bottom

        def rightColumn(self) -> int:
            return self._right

    class QTableWidgetItem:
        """Minimal headless stand-in for `QTableWidgetItem`."""

        def __init__(self, text: str = "") -> None:
            self._text = str(text)
            self._tooltip = ""

        def text(self) -> str:
            return self._text

        def setText(self, text: str) -> None:
            self._text = str(text)

        def setToolTip(self, tip: str) -> None:
            self._tooltip = str(tip)

        def toolTip(self) -> str:
            return self._tooltip

    class QTableWidget(_BaseHeadlessWidget):
        """Minimal headless stand-in for `QTableWidget` supporting spans & selection."""

        def __init__(self, rows: int = 0, cols: int = 0, parent: Any = None) -> None:
            super().__init__(parent)
            self._row_count = int(rows)
            self._col_count = int(cols)
            self._headers: List[str] = []
            self._cells: Dict[Tuple[int, int], QTableWidgetItem] = {}
            self._spans: Dict[Tuple[int, int], Tuple[int, int]] = {}
            self._current_row = 0
            self._current_col = 0
            self._selected_ranges: List[_HeadlessSelectionRange] = []
            self._signals_blocked = False
            self.cellChanged = _DummySignal()

        def blockSignals(self, block: bool) -> bool:
            prev = self._signals_blocked
            self._signals_blocked = bool(block)
            return prev

        def setRowCount(self, rows: int) -> None:
            self._row_count = max(0, int(rows))

        def rowCount(self) -> int:
            return self._row_count

        def setColumnCount(self, cols: int) -> None:
            self._col_count = max(0, int(cols))

        def columnCount(self) -> int:
            return self._col_count

        def setHorizontalHeaderLabels(self, labels: Sequence[str]) -> None:
            self._headers = [str(lbl) for lbl in labels]

        def horizontalHeaderLabels(self) -> List[str]:
            return list(self._headers)

        def setItem(self, row: int, col: int, item: QTableWidgetItem) -> None:
            self._cells[(int(row), int(col))] = item
            if not self._signals_blocked:
                self.cellChanged.emit(int(row), int(col))

        def item(self, row: int, col: int) -> Optional[QTableWidgetItem]:
            return self._cells.get((int(row), int(col)))

        def clearContents(self) -> None:
            self._cells.clear()

        def clearSpans(self) -> None:
            self._spans.clear()

        def setSpan(self, row: int, col: int, rowspan: int, colspan: int) -> None:
            self._spans[(int(row), int(col))] = (max(1, int(rowspan)), max(1, int(colspan)))

        def rowSpan(self, row: int, col: int) -> int:
            return self._spans.get((int(row), int(col)), (1, 1))[0]

        def columnSpan(self, row: int, col: int) -> int:
            return self._spans.get((int(row), int(col)), (1, 1))[1]

        def setCurrentCell(self, row: int, col: int) -> None:
            self._current_row = int(row)
            self._current_col = int(col)
            self._selected_ranges = [_HeadlessSelectionRange(row, col, row, col)]

        def currentRow(self) -> int:
            return self._current_row

        def currentColumn(self) -> int:
            return self._current_col

        def selectedRanges(self) -> List[_HeadlessSelectionRange]:
            return list(self._selected_ranges)

        def setRangeSelected(self, rng: Any, selected: bool) -> None:
            if selected:
                self._selected_ranges = [rng]
            else:
                self._selected_ranges = []

        def setAlternatingRowColors(self, *_args: Any) -> None:
            return None


def _escape_latex_cell_text(text: str) -> str:
    """Escape LaTeX special characters inside table cell text cleanly."""
    s = str(text or "")
    # Preserve simple inline math ($...$) while escaping prose segments
    parts = re.split(r"(\$[^$]+\$)", s)
    out: List[str] = []
    replacements = (
        ("\\", r"\textbackslash{}"),
        ("&", r"\&"),
        ("%", r"\%"),
        ("#", r"\#"),
        ("_", r"\_"),
        ("{", r"\{"),
        ("}", r"\}"),
        ("~", r"\textasciitilde{}"),
        ("^", r"\textasciicircum{}"),
    )
    for part in parts:
        if len(part) >= 2 and part.startswith("$") and part.endswith("$"):
            out.append(part)
        else:
            esc = part
            for src, dst in replacements:
                esc = esc.replace(src, dst)
            out.append(esc)
    return "".join(out)


@dataclass
class TableCellSpec:
    """Pure-Python representation of a single table grid cell."""

    text: str = ""
    colspan: int = 1
    rowspan: int = 1
    is_diag: bool = False
    diag_row: str = ""
    diag_col: str = ""
    align: str = "l"
    bold: bool = False

    def display_text(self) -> str:
        if self.is_diag:
            r_lbl = self.diag_row or "Row"
            c_lbl = self.diag_col or "Col"
            return f"{c_lbl} / {r_lbl}"
        return self.text


class ComplexTableModel:
    """
    Pure-Python data model & multi-format exporter for complex academic tables.

    Supports arbitrary rectangular cell merges (`colspan`/`rowspan`), diagonal
    split headers (`\\diagbox`), grouped super-headers (`\\cmidrule`), highlighted
    rows, full-width panel banners, and structured `\\threeparttable` footnotes.
    """

    def __init__(
        self,
        rows: int = 4,
        cols: int = 4,
        caption: str = "Comparative Cohort Summary",
        label: str = "tab:summary",
        header_rows: int = 1,
    ) -> None:
        self.rows = max(1, int(rows))
        self.cols = max(1, int(cols))
        self.caption = str(caption or "")
        self.label = str(label or "")
        self.header_rows = max(1, min(int(header_rows), self.rows))
        self.footnotes: List[str] = []
        self.highlighted_rows: Set[int] = set()
        self.panel_rows: Set[int] = set()
        # Maps super-header row index -> list of (1-based start_col, 1-based end_col) cmidrule spans
        self.cmidrules: Dict[int, List[Tuple[int, int]]] = {}
        self._grid: List[List[TableCellSpec]] = [
            [TableCellSpec() for _ in range(self.cols)]
            for _ in range(self.rows)
        ]
        self._populate_defaults()

    def _populate_defaults(self) -> None:
        """Populate starter academic headers when created with default >=2x2 size."""
        default_headers = ["Method", "Precision", "Recall", "F1-Score"]
        for c in range(self.cols):
            lbl = default_headers[c] if c < len(default_headers) else f"Metric {c}"
            self._grid[0][c].text = lbl
            self._grid[0][c].bold = True
            self._grid[0][c].align = "l" if c == 0 else "c"
        if self.rows >= 2:
            sample_rows = [
                ["Baseline", "0.84", "0.79", "0.81"],
                ["Ensemble", "0.93", "0.91", "0.92"],
                ["CatBoost ML", "0.96", "0.94", "0.95"],
            ]
            for r in range(1, self.rows):
                src = sample_rows[r - 1] if (r - 1) < len(sample_rows) else None
                for c in range(self.cols):
                    if src is not None and c < len(src):
                        self._grid[r][c].text = src[c]
                    else:
                        self._grid[r][c].text = f"R{r}C{c + 1}"
                    self._grid[r][c].align = "l" if c == 0 else "c"

    def _check_bounds(self, row: int, col: int) -> None:
        if not (0 <= row < self.rows and 0 <= col < self.cols):
            raise IndexError(f"Cell ({row}, {col}) out of bounds for {self.rows}x{self.cols} table")

    def get_cell(self, row: int, col: int) -> TableCellSpec:
        self._check_bounds(row, col)
        return self._grid[row][col]

    def set_cell_text(self, row: int, col: int, text: str) -> None:
        owner_r, owner_c = self.owner_of(row, col)
        cell = self._grid[owner_r][owner_c]
        raw = str(text or "")
        m_diag = re.fullmatch(
            r"\[\[\s*diag\s*:\s*([^|\]]+)\|\s*([^\]]+)\s*\]\]",
            raw.strip(),
            flags=re.IGNORECASE,
        )
        if not m_diag:
            m_diag = re.fullmatch(
                r"\\diagbox(?:\[[^\]]*\])?\s*\{([^{}]*)\}\s*\{([^{}]*)\}",
                raw.strip(),
            )
        if m_diag:
            cell.is_diag = True
            cell.diag_row = m_diag.group(1).strip()
            cell.diag_col = m_diag.group(2).strip()
            cell.text = cell.display_text()
        else:
            if cell.is_diag and "/" in raw:
                parts = [p.strip() for p in raw.split("/", 1)]
                cell.diag_col = parts[0]
                cell.diag_row = parts[1]
                cell.text = cell.display_text()
            else:
                cell.text = raw

    def owner_of(self, row: int, col: int) -> Tuple[int, int]:
        """Return the top-left anchor `(r, c)` owning cell `(row, col)`."""
        self._check_bounds(row, col)
        for r in range(0, row + 1):
            for c in range(0, col + 1):
                cell = self._grid[r][c]
                if (
                    r <= row < r + cell.rowspan
                    and c <= col < c + cell.colspan
                ):
                    return (r, c)
        return (row, col)

    def is_covered(self, row: int, col: int) -> bool:
        """True if `(row, col)` is covered by another cell's `colspan`/`rowspan`."""
        return self.owner_of(row, col) != (row, col)

    def merge_cells(self, top: int, left: int, bottom: int, right: int) -> Tuple[int, int]:
        """Merge rectangular region `[top..bottom] x [left..right]` into a single cell."""
        r0, r1 = min(int(top), int(bottom)), max(int(top), int(bottom))
        c0, c1 = min(int(left), int(right)), max(int(left), int(right))
        self._check_bounds(r0, c0)
        self._check_bounds(r1, c1)
        if r0 == r1 and c0 == c1:
            return (1, 1)

        # Unmerge any existing spans intersecting the target rectangle
        for r in range(self.rows):
            for c in range(self.cols):
                cell = self._grid[r][c]
                if cell.colspan > 1 or cell.rowspan > 1:
                    r_end = r + cell.rowspan - 1
                    c_end = c + cell.colspan - 1
                    if not (r_end < r0 or r > r1 or c_end < c0 or c > c1):
                        cell.colspan = 1
                        cell.rowspan = 1

        anchor = self._grid[r0][c0]
        if not anchor.text.strip() and not anchor.is_diag:
            for r in range(r0, r1 + 1):
                for c in range(c0, c1 + 1):
                    if (r, c) != (r0, c0) and self._grid[r][c].text.strip():
                        anchor.text = self._grid[r][c].text.strip()
                        break
                if anchor.text.strip():
                    break

        for r in range(r0, r1 + 1):
            for c in range(c0, c1 + 1):
                if (r, c) != (r0, c0):
                    self._grid[r][c].text = ""
                    self._grid[r][c].is_diag = False
                    self._grid[r][c].diag_row = ""
                    self._grid[r][c].diag_col = ""
                    self._grid[r][c].colspan = 1
                    self._grid[r][c].rowspan = 1

        anchor.rowspan = r1 - r0 + 1
        anchor.colspan = c1 - c0 + 1
        if anchor.colspan > 1:
            anchor.align = "c"
        return (anchor.rowspan, anchor.colspan)

    def split_cell(self, row: int, col: int) -> bool:
        """Split the merged cell owning `(row, col)` back into 1x1 cells."""
        ar, ac = self.owner_of(row, col)
        cell = self._grid[ar][ac]
        changed = cell.colspan > 1 or cell.rowspan > 1
        cell.colspan = 1
        cell.rowspan = 1
        return changed

    def toggle_diagonal_header(
        self,
        row: int = 0,
        col: int = 0,
        diag_row: Optional[str] = None,
        diag_col: Optional[str] = None,
    ) -> bool:
        """
        Toggle `\\diagbox{Row}{Col}` diagonal split header on cell `(row, col)`.
        If `diag_row` or `diag_col` is provided, forces diagonal mode ON with those labels.
        Returns the resulting `is_diag` state.
        """
        ar, ac = self.owner_of(row, col)
        cell = self._grid[ar][ac]
        if diag_row is not None or diag_col is not None:
            cell.is_diag = True
            cell.diag_row = str(diag_row if diag_row is not None else (cell.diag_row or "Row")).strip()
            cell.diag_col = str(diag_col if diag_col is not None else (cell.diag_col or "Metric")).strip()
            cell.text = cell.display_text()
            return True

        cell.is_diag = not cell.is_diag
        if cell.is_diag:
            if not cell.diag_row and not cell.diag_col:
                raw = cell.text.strip()
                if "/" in raw:
                    p_col, p_row = [p.strip() for p in raw.split("/", 1)]
                    cell.diag_col = p_col or "Metric"
                    cell.diag_row = p_row or "Method"
                elif raw:
                    cell.diag_row = raw
                    cell.diag_col = "Metric"
                else:
                    cell.diag_row = "Method"
                    cell.diag_col = "Metric"
            cell.text = cell.display_text()
        else:
            if cell.diag_row:
                cell.text = cell.diag_row
            cell.diag_row = ""
            cell.diag_col = ""
        return cell.is_diag

    def _shift_row_metadata(self, insert_at: int, delta: int = 1) -> None:
        self.highlighted_rows = {
            (r + delta if r >= insert_at else r) for r in self.highlighted_rows
        }
        self.panel_rows = {
            (r + delta if r >= insert_at else r) for r in self.panel_rows
        }
        new_cmid: Dict[int, List[Tuple[int, int]]] = {}
        for r, spans in self.cmidrules.items():
            new_cmid[r + delta if r >= insert_at else r] = spans
        self.cmidrules = new_cmid

    def add_grouped_super_header(
        self,
        groups: Optional[Sequence[Tuple[int, int, str]]] = None,
    ) -> int:
        """
        Insert a grouped super-header row at row 0 with `\\cmidrule(lr){c1-c2}` spans.

        `groups`: sequence of `(start_col_0based, end_col_0based_inclusive, label)`.
        When omitted, creates a sensible default super-header spanning columns `1..cols-1`
        (or `0..cols-1` for a 1-column table).
        Returns the new `header_rows` count.
        """
        new_row = [TableCellSpec(text="", align="c", bold=True) for _ in range(self.cols)]
        self._grid.insert(0, new_row)
        self.rows += 1
        self._shift_row_metadata(0, delta=1)
        self.header_rows = min(self.rows, self.header_rows + 1)

        if groups is None:
            if self.cols >= 4:
                mid = 1 + (self.cols - 1) // 2
                groups = [
                    (1, max(1, mid), "Validation Metrics"),
                    (min(self.cols - 1, mid + 1), self.cols - 1, "Summary"),
                ]
            elif self.cols >= 2:
                groups = [(1, self.cols - 1, "Performance Metrics")]
            else:
                groups = [(0, 0, "Group")]

        cmid_list: List[Tuple[int, int]] = []
        for g_start, g_end, g_label in groups:
            c0 = max(0, min(self.cols - 1, int(g_start)))
            c1 = max(c0, min(self.cols - 1, int(g_end)))
            self._grid[0][c0].text = str(g_label or "").strip()
            self._grid[0][c0].bold = True
            self._grid[0][c0].align = "c"
            if c1 > c0:
                self.merge_cells(0, c0, 0, c1)
            cmid_list.append((c0 + 1, c1 + 1))

        self.cmidrules[0] = cmid_list
        return self.header_rows

    def toggle_highlight_row(self, row: int) -> bool:
        """Toggle visual highlight shading on `row`."""
        self._check_bounds(row, 0)
        if row in self.highlighted_rows:
            self.highlighted_rows.remove(row)
            return False
        self.highlighted_rows.add(row)
        return True

    def add_panel_banner(
        self,
        text: str = "Panel A: Subgroup Analysis",
        row_idx: Optional[int] = None,
    ) -> int:
        """Insert a full-width merged Panel Banner row and return its index."""
        idx = self.header_rows if row_idx is None else max(0, min(self.rows, int(row_idx)))
        new_row = [TableCellSpec(text="", align="l", bold=True) for _ in range(self.cols)]
        new_row[0].text = str(text or "Panel").strip()
        self._grid.insert(idx, new_row)
        self.rows += 1
        self._shift_row_metadata(idx, delta=1)
        if idx < self.header_rows:
            self.header_rows += 1
        if self.cols > 1:
            self.merge_cells(idx, 0, idx, self.cols - 1)
            self._grid[idx][0].align = "l"
        self.panel_rows.add(idx)
        return idx

    def add_row(self, at_index: Optional[int] = None) -> int:
        idx = self.rows if at_index is None else max(0, min(self.rows, int(at_index)))
        new_row = [
            TableCellSpec(text="", align=("l" if c == 0 else "c"))
            for c in range(self.cols)
        ]
        self._grid.insert(idx, new_row)
        self.rows += 1
        self._shift_row_metadata(idx, delta=1)
        return idx

    def remove_row(self, row: int) -> bool:
        if self.rows <= 1:
            return False
        self._check_bounds(row, 0)
        # Clamp any spans crossing or anchored at `row`
        for r in range(self.rows):
            for c in range(self.cols):
                cell = self._grid[r][c]
                if r < row < r + cell.rowspan:
                    cell.rowspan = max(1, cell.rowspan - 1)
        self._grid.pop(row)
        self.rows -= 1
        self.highlighted_rows = {
            (r - 1 if r > row else r) for r in self.highlighted_rows if r != row
        }
        self.panel_rows = {
            (r - 1 if r > row else r) for r in self.panel_rows if r != row
        }
        new_cmid: Dict[int, List[Tuple[int, int]]] = {}
        for r, spans in self.cmidrules.items():
            if r == row:
                continue
            new_cmid[r - 1 if r > row else r] = spans
        self.cmidrules = new_cmid
        if row < self.header_rows:
            self.header_rows = max(1, min(self.rows, self.header_rows - 1))
        else:
            self.header_rows = min(self.rows, self.header_rows)
        return True

    def add_column(self, at_index: Optional[int] = None) -> int:
        idx = self.cols if at_index is None else max(0, min(self.cols, int(at_index)))
        for r in range(self.rows):
            is_hdr = r < self.header_rows
            self._grid[r].insert(
                idx,
                TableCellSpec(
                    text=(f"Col {idx + 1}" if is_hdr and r == self.header_rows - 1 else ""),
                    align="c",
                    bold=is_hdr,
                ),
            )
            if r in self.panel_rows:
                self._grid[r][0].colspan = self.cols + 1
        self.cols += 1
        return idx

    def remove_column(self, col: int) -> bool:
        if self.cols <= 1:
            return False
        self._check_bounds(0, col)
        for r in range(self.rows):
            for c in range(self.cols):
                cell = self._grid[r][c]
                if c < col < c + cell.colspan:
                    cell.colspan = max(1, cell.colspan - 1)
            self._grid[r].pop(col)
        self.cols -= 1
        # Update cmidrule bounds
        for r in list(self.cmidrules.keys()):
            updated: List[Tuple[int, int]] = []
            for s1, e1 in self.cmidrules[r]:
                ns = min(self.cols, s1)
                ne = min(self.cols, e1)
                if ns <= ne:
                    updated.append((ns, ne))
            self.cmidrules[r] = updated
        return True

    def set_footnotes(self, notes: Sequence[str]) -> None:
        self.footnotes = [str(n).strip() for n in notes if str(n).strip()]

    def add_footnote(self, note: str) -> None:
        clean = str(note or "").strip()
        if clean:
            self.footnotes.append(clean)

    # ------------------------------------------------------------------
    # Multi-Format Exporters (LaTeX Booktabs, Markdown, HTML+SVG, DOCX)
    # ------------------------------------------------------------------
    def _col_spec(self) -> str:
        specs: List[str] = []
        for c in range(self.cols):
            specs.append("l" if c == 0 else "c")
        return "".join(specs)

    def to_latex(self) -> str:
        """Export publication-grade LaTeX Booktabs table (`\\multicolumn`/`\\multirow`/`\\diagbox`/`\\threeparttable`)."""
        uses_multirow = any(
            self._grid[r][c].rowspan > 1
            for r in range(self.rows)
            for c in range(self.cols)
        )
        uses_diagbox = any(
            self._grid[r][c].is_diag
            for r in range(self.rows)
            for c in range(self.cols)
        )
        uses_color = bool(self.highlighted_rows or self.panel_rows)
        uses_tpt = bool(self.footnotes)

        pkgs = ["booktabs"]
        if uses_multirow:
            pkgs.append("multirow")
        if uses_diagbox:
            pkgs.append("diagbox")
        if uses_tpt:
            pkgs.append("threeparttable")
        if uses_color:
            pkgs.append("xcolor")

        lines: List[str] = [
            f"% Requires: {', '.join(pkgs)}",
            "\\begin{table}[htbp]",
            "  \\centering",
        ]
        if uses_tpt:
            lines.append("  \\begin{threeparttable}")
        if self.caption:
            lines.append(f"  \\caption{{{_escape_latex_cell_text(self.caption)}}}")
        if self.label:
            lines.append(f"  \\label{{{self.label}}}")

        indent = "    " if uses_tpt else "  "
        lines.append(f"{indent}\\begin{{tabular}}{{{self._col_spec()}}}")
        lines.append(f"{indent}  \\toprule")

        for r in range(self.rows):
            row_parts: List[str] = []
            c = 0
            while c < self.cols:
                owner_r, owner_c = self.owner_of(r, c)
                if (owner_r, owner_c) == (r, c):
                    cell = self._grid[r][c]
                    if cell.is_diag:
                        d_r = _escape_latex_cell_text(cell.diag_row or "Row")
                        d_c = _escape_latex_cell_text(cell.diag_col or "Col")
                        inner = f"\\diagbox{{{d_r}}}{{{d_c}}}"
                    else:
                        inner = _escape_latex_cell_text(cell.text)
                        if r in self.panel_rows:
                            inner = f"\\textbf{{\\textit{{{inner}}}}}"
                        elif (cell.bold or r < self.header_rows) and inner:
                            inner = f"\\textbf{{{inner}}}"

                    if cell.rowspan > 1 and cell.colspan > 1:
                        frag = f"\\multicolumn{{{cell.colspan}}}{{{cell.align}}}{{\\multirow{{{cell.rowspan}}}{{*}}{{{inner}}}}}"
                    elif cell.rowspan > 1:
                        frag = f"\\multirow{{{cell.rowspan}}}{{*}}{{{inner}}}"
                    elif cell.colspan > 1:
                        align_c = "l" if r in self.panel_rows else (cell.align or "c")
                        frag = f"\\multicolumn{{{cell.colspan}}}{{{align_c}}}{{{inner}}}"
                    else:
                        frag = inner
                    row_parts.append(frag)
                    c += cell.colspan
                else:
                    # Covered by an earlier row's rowspan: emit placeholder for its horizontal span
                    anchor = self._grid[owner_r][owner_c]
                    if c == owner_c:
                        if anchor.colspan > 1:
                            row_parts.append(f"\\multicolumn{{{anchor.colspan}}}{{c}}{{}}")
                        else:
                            row_parts.append("")
                        c += anchor.colspan
                    else:
                        c += 1

            prefix = ""
            if r in self.panel_rows:
                prefix = "\\rowcolor{gray!12} "
            elif r in self.highlighted_rows:
                prefix = "\\rowcolor{blue!8} "

            lines.append(f"{indent}  {prefix}" + " & ".join(row_parts) + " \\\\")

            if r in self.cmidrules and self.cmidrules[r]:
                cmids = " ".join(f"\\cmidrule(lr){{{s}-{e}}}" for s, e in self.cmidrules[r])
                lines.append(f"{indent}  {cmids}")
            if r == self.header_rows - 1 and r < self.rows - 1:
                lines.append(f"{indent}  \\midrule")

        lines.append(f"{indent}  \\bottomrule")
        lines.append(f"{indent}\\end{{tabular}}")

        if uses_tpt:
            lines.append("    \\begin{tablenotes}")
            lines.append("      \\footnotesize")
            for note in self.footnotes:
                lines.append(f"      \\item {_escape_latex_cell_text(note)}")
            lines.append("    \\end{tablenotes}")
            lines.append("  \\end{threeparttable}")

        lines.append("\\end{table}")
        return "\n".join(lines)

    def to_markdown(self) -> str:
        """Export GFM Markdown pipe table using `[[diag:Row|Col]]` diagonal tokens."""
        lines: List[str] = []
        if self.caption:
            lines.append(f"<!-- table:caption={self.caption} -->")

        def _md_cell(r: int, c: int) -> str:
            owner_r, owner_c = self.owner_of(r, c)
            if (owner_r, owner_c) != (r, c):
                return ""
            cell = self._grid[r][c]
            if cell.is_diag:
                r_lbl = (cell.diag_row or "Row").replace("|", "/").replace("]", "")
                c_lbl = (cell.diag_col or "Col").replace("|", "/").replace("]", "")
                return f"[[diag:{r_lbl}|{c_lbl}]]"
            txt = cell.text.replace("|", r"\|").replace("\n", " ").strip()
            if r in self.panel_rows and txt:
                return f"***{txt}***"
            if r in self.highlighted_rows and txt:
                return f"**{txt}**"
            return txt

        # Build header row (collapse multiple header rows if super-headers exist)
        hdr_row_idx = self.header_rows - 1
        hdr_cells: List[str] = []
        for c in range(self.cols):
            parts: List[str] = []
            for hr in range(self.header_rows):
                val = _md_cell(hr, c)
                if val:
                    parts.append(val)
            hdr_cells.append(" — ".join(parts) if len(parts) > 1 else (parts[0] if parts else f"Col {c + 1}"))

        lines.append("| " + " | ".join(hdr_cells) + " |")
        sep = [":---" if c == 0 else ":---:" for c in range(self.cols)]
        lines.append("| " + " | ".join(sep) + " |")

        for r in range(hdr_row_idx + 1, self.rows):
            row_cells = [_md_cell(r, c) for c in range(self.cols)]
            lines.append("| " + " | ".join(row_cells) + " |")

        if self.footnotes:
            lines.append("")
            for note in self.footnotes:
                lines.append(f"*{note}*")

        return "\n".join(lines)

    def to_html(self, theme_name: str = "light") -> str:
        """
        Export standalone themed HTML5 table with native `colspan`/`rowspan` and
        crisp inline SVG diagonal split lines for `\\diagbox` corner headers.
        """
        mode = normalize_theme_mode(theme_name)
        tok = get_theme_tokens(mode=mode)
        bg = tok["editor_bg"]
        fg = tok["text"]
        muted = tok["text_muted"]
        border = tok["border"]
        header_bg = tok["surface_alt"]
        highlight_bg = tok["accent_subtle"]
        panel_bg = tok["surface"]

        parts: List[str] = [
            f'<div class="mw-complex-table-wrap" data-theme="{mode}" '
            f'style="background:{bg};color:{fg};padding:12px;border-radius:6px;'
            f'font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;font-size:13px;">',
            f'<table class="mw-complex-table" style="border-collapse:collapse;width:100%;'
            f'border-top:2px solid {fg};border-bottom:2px solid {fg};">',
        ]
        if self.caption:
            parts.append(
                f'<caption style="caption-side:top;text-align:left;font-weight:600;'
                f'margin-bottom:8px;color:{fg};">{html.escape(self.caption)}</caption>'
            )

        def _render_row(r: int, is_header: bool) -> str:
            tag = "th" if is_header else "td"
            row_bg = ""
            if r in self.panel_rows:
                row_bg = f"background:{panel_bg};font-style:italic;font-weight:600;"
            elif r in self.highlighted_rows:
                row_bg = f"background:{highlight_bg};"
            elif is_header:
                row_bg = f"background:{header_bg};font-weight:600;"

            tr_border = ""
            if r == self.header_rows - 1:
                tr_border = f"border-bottom:1.5px solid {fg};"
            elif r in self.cmidrules:
                tr_border = f"border-bottom:1px solid {border};"
            else:
                tr_border = f"border-bottom:1px solid {border};"

            cells_html: List[str] = []
            for c in range(self.cols):
                if self.is_covered(r, c):
                    continue
                cell = self._grid[r][c]
                attrs: List[str] = []
                if cell.colspan > 1:
                    attrs.append(f'colspan="{cell.colspan}"')
                if cell.rowspan > 1:
                    attrs.append(f'rowspan="{cell.rowspan}"')
                align_map = {"l": "left", "c": "center", "r": "right"}
                t_align = align_map.get(cell.align, "left")

                if cell.is_diag:
                    d_r = html.escape(cell.diag_row or "Row")
                    d_c = html.escape(cell.diag_col or "Col")
                    svg = (
                        '<svg class="mw-diag-svg" viewBox="0 0 100 100" preserveAspectRatio="none" '
                        'style="position:absolute;top:0;left:0;width:100%;height:100%;pointer-events:none;">'
                        f'<line x1="0" y1="0" x2="100" y2="100" stroke="{muted}" stroke-width="1.5" />'
                        "</svg>"
                    )
                    inner = (
                        f"{svg}"
                        f'<div style="text-align:right;font-size:11px;position:relative;z-index:1;">{d_c}</div>'
                        f'<div style="text-align:left;font-size:11px;position:relative;z-index:1;">{d_r}</div>'
                    )
                    cell_style = (
                        f"position:relative;padding:6px 10px;min-width:100px;{row_bg}{tr_border}"
                    )
                else:
                    inner = html.escape(cell.text)
                    cell_style = f"padding:6px 10px;text-align:{t_align};{row_bg}{tr_border}"

                attr_s = (" " + " ".join(attrs)) if attrs else ""
                cells_html.append(f'<{tag}{attr_s} style="{cell_style}">{inner}</{tag}>')

            return f"<tr>{''.join(cells_html)}</tr>"

        parts.append("<thead>")
        for r in range(self.header_rows):
            parts.append(_render_row(r, is_header=True))
        parts.append("</thead>")

        parts.append("<tbody>")
        for r in range(self.header_rows, self.rows):
            parts.append(_render_row(r, is_header=False))
        parts.append("</tbody>")
        parts.append("</table>")

        if self.footnotes:
            parts.append(
                f'<div class="mw-table-footnotes" style="margin-top:8px;font-size:11px;color:{muted};">'
            )
            for note in self.footnotes:
                parts.append(f'<div style="margin:2px 0;">{html.escape(note)}</div>')
            parts.append("</div>")

        parts.append("</div>")
        return "\n".join(parts)

    def export_docx(self, output_path: str) -> str:
        """
        Export an ISO/IEC 29500 compliant `.docx` containing native OOXML
        `<w:gridSpan>`, `<w:vMerge>`, `<w:tl2br/>`, `<w:tblHeader/>`,
        `<w:cantSplit/>`, booktabs rules, highlight/panel shading, caption,
        and table footnotes. Passes `audit_openxml_compliance()`.
        """
        out_abs = os.path.abspath(output_path)
        os.makedirs(os.path.dirname(out_abs) or ".", exist_ok=True)

        w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        total_w_dxa = 9360  # 6.5 in printable width
        col_w_dxa = max(600, total_w_dxa // max(1, self.cols))

        body_parts: List[str] = []

        # Caption paragraph in Caption style (exempt from Normal font-drift gate)
        if self.caption:
            cap_esc = _xml_escape(self.caption)
            body_parts.append(
                "<w:p>"
                '<w:pPr><w:pStyle w:val="Caption"/><w:keepNext/><w:widowControl/>'
                '<w:spacing w:before="120" w:after="80"/></w:pPr>'
                '<w:r><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>'
                '<w:b/><w:sz w:val="20"/><w:szCs w:val="20"/></w:rPr>'
                f'<w:t xml:space="preserve">{cap_esc}</w:t></w:r>'
                "</w:p>"
            )

        # Build native OOXML <w:tbl>
        grid_cols = "".join(f'<w:gridCol w:w="{col_w_dxa}"/>' for _ in range(self.cols))
        tbl_parts: List[str] = [
            "<w:tbl>",
            "<w:tblPr>"
            '<w:tblW w:w="9360" w:type="dxa"/>'
            '<w:tblLayout w:type="fixed"/>'
            "<w:tblBorders>"
            '<w:top w:val="single" w:sz="12" w:space="0" w:color="1E293B"/>'
            '<w:bottom w:val="single" w:sz="12" w:space="0" w:color="1E293B"/>'
            '<w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
            '<w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
            '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
            '<w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
            "</w:tblBorders>"
            "<w:tblCellMar>"
            '<w:top w:w="70" w:type="dxa"/><w:bottom w:w="70" w:type="dxa"/>'
            '<w:left w:w="100" w:type="dxa"/><w:right w:w="100" w:type="dxa"/>'
            "</w:tblCellMar>"
            "</w:tblPr>",
            f"<w:tblGrid>{grid_cols}</w:tblGrid>",
        ]

        align_xml_map = {"l": "left", "c": "center", "r": "right"}
        for r in range(self.rows):
            is_hdr = r < self.header_rows
            is_panel = r in self.panel_rows
            is_hl = r in self.highlighted_rows

            tr_pr_inner = "<w:cantSplit/>"
            if is_hdr:
                tr_pr_inner += "<w:tblHeader/>"

            row_cells_xml: List[str] = []
            c = 0
            while c < self.cols:
                owner_r, owner_c = self.owner_of(r, c)
                anchor = self._grid[owner_r][owner_c]

                # Horizontally covered by a cell on the SAME row -> skip (gridSpan handles it)
                if owner_r == r and owner_c != c:
                    c += 1
                    continue

                # Vertically covered by an anchor cell in an earlier row -> emit vMerge continuation at owner_c
                if owner_r < r:
                    if c != owner_c:
                        c += 1
                        continue
                    span_w = col_w_dxa * anchor.colspan
                    tc_pr = [f'<w:tcW w:w="{span_w}" w:type="dxa"/>']
                    if anchor.colspan > 1:
                        tc_pr.append(f'<w:gridSpan w:val="{anchor.colspan}"/>')
                    tc_pr.append("<w:vMerge/>")
                    if is_hl:
                        tc_pr.append('<w:shd w:val="clear" w:color="auto" w:fill="E8EEF5"/>')
                    row_cells_xml.append(
                        f"<w:tc><w:tcPr>{''.join(tc_pr)}</w:tcPr>"
                        "<w:p><w:pPr><w:widowControl/></w:pPr></w:p></w:tc>"
                    )
                    c += anchor.colspan
                    continue

                # Anchor cell at (r, c)
                span_w = col_w_dxa * anchor.colspan
                tc_pr = [f'<w:tcW w:w="{span_w}" w:type="dxa"/>']
                if anchor.colspan > 1:
                    tc_pr.append(f'<w:gridSpan w:val="{anchor.colspan}"/>')
                if anchor.rowspan > 1:
                    tc_pr.append('<w:vMerge w:val="restart"/>')

                # Cell borders (header bottom midrule + optional tl2br diagonal border)
                border_elems: List[str] = []
                if r == self.header_rows - 1:
                    border_elems.append('<w:bottom w:val="single" w:sz="8" w:space="0" w:color="1E293B"/>')
                if anchor.is_diag:
                    border_elems.append('<w:tl2br w:val="single" w:sz="4" w:space="0" w:color="64748B"/>')
                if border_elems:
                    tc_pr.append(f"<w:tcBorders>{''.join(border_elems)}</w:tcBorders>")

                # Shading
                if is_panel:
                    tc_pr.append('<w:shd w:val="clear" w:color="auto" w:fill="EEF2F7"/>')
                elif is_hl:
                    tc_pr.append('<w:shd w:val="clear" w:color="auto" w:fill="E8EEF5"/>')
                elif is_hdr:
                    tc_pr.append('<w:shd w:val="clear" w:color="auto" w:fill="F1F5F9"/>')

                jc = align_xml_map.get(anchor.align, "left")
                bold_tag = "<w:b/>" if (is_hdr or is_panel or anchor.bold) else ""
                ital_tag = "<w:i/>" if is_panel else ""
                run_rpr = (
                    '<w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>'
                    f'{bold_tag}{ital_tag}<w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr>'
                )

                if anchor.is_diag:
                    d_col = _xml_escape(anchor.diag_col or "Col")
                    d_row = _xml_escape(anchor.diag_row or "Row")
                    cell_paras = (
                        '<w:p><w:pPr><w:jc w:val="right"/><w:widowControl/>'
                        '<w:spacing w:before="0" w:after="20"/></w:pPr>'
                        f'<w:r>{run_rpr}<w:t xml:space="preserve">{d_col}</w:t></w:r></w:p>'
                        '<w:p><w:pPr><w:jc w:val="left"/><w:widowControl/>'
                        '<w:spacing w:before="0" w:after="0"/></w:pPr>'
                        f'<w:r>{run_rpr}<w:t xml:space="preserve">{d_row}</w:t></w:r></w:p>'
                    )
                else:
                    txt_esc = _xml_escape(anchor.text)
                    cell_paras = (
                        f'<w:p><w:pPr><w:jc w:val="{jc}"/><w:widowControl/>'
                        '<w:spacing w:before="20" w:after="20"/></w:pPr>'
                        f'<w:r>{run_rpr}<w:t xml:space="preserve">{txt_esc}</w:t></w:r></w:p>'
                    )

                row_cells_xml.append(f"<w:tc><w:tcPr>{''.join(tc_pr)}</w:tcPr>{cell_paras}</w:tc>")
                c += anchor.colspan

            tbl_parts.append(f"<w:tr><w:trPr>{tr_pr_inner}</w:trPr>{''.join(row_cells_xml)}</w:tr>")

        tbl_parts.append("</w:tbl>")
        body_parts.append("".join(tbl_parts))

        # Footnotes in TableNote style
        for note in self.footnotes:
            note_esc = _xml_escape(note)
            body_parts.append(
                "<w:p>"
                '<w:pPr><w:pStyle w:val="TableNote"/><w:widowControl/>'
                '<w:spacing w:before="40" w:after="20"/></w:pPr>'
                '<w:r><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>'
                '<w:i/><w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr>'
                f'<w:t xml:space="preserve">{note_esc}</w:t></w:r>'
                "</w:p>"
            )

        document_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document xmlns:w="{w_ns}">'
            "<w:body>"
            + "".join(body_parts)
            + "<w:sectPr>"
            '<w:pgSz w:w="12240" w:h="15840"/>'
            '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
            'w:header="720" w:footer="720" w:gutter="0"/>'
            "</w:sectPr>"
            "</w:body></w:document>"
        )

        styles_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:styles xmlns:w="{w_ns}">'
            '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
            '<w:name w:val="Normal"/>'
            '<w:pPr><w:widowControl/></w:pPr>'
            '<w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>'
            '<w:sz w:val="22"/><w:szCs w:val="22"/></w:rPr>'
            "</w:style>"
            '<w:style w:type="paragraph" w:styleId="Caption">'
            '<w:name w:val="Caption"/>'
            '<w:basedOn w:val="Normal"/>'
            '<w:pPr><w:keepNext/><w:widowControl/></w:pPr>'
            '<w:rPr><w:b/><w:sz w:val="20"/><w:szCs w:val="20"/></w:rPr>'
            "</w:style>"
            '<w:style w:type="paragraph" w:styleId="TableNote">'
            '<w:name w:val="TableNote"/>'
            '<w:basedOn w:val="Normal"/>'
            '<w:pPr><w:widowControl/></w:pPr>'
            '<w:rPr><w:i/><w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr>'
            "</w:style>"
            "</w:styles>"
        )

        content_types_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/word/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
            "</Types>"
        )
        root_rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/>'
            "</Relationships>"
        )
        doc_rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
            "</Relationships>"
        )

        with zipfile.ZipFile(out_abs, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))
            zf.writestr("_rels/.rels", root_rels_xml.encode("utf-8"))
            zf.writestr("word/document.xml", document_xml.encode("utf-8"))
            zf.writestr("word/styles.xml", styles_xml.encode("utf-8"))
            zf.writestr("word/_rels/document.xml.rels", doc_rels_xml.encode("utf-8"))

        return out_abs


class ComplexTableBuilderDialog(QDialog):
    """
    Interactive Visual Complex Table Builder dialog.

    Integrates cleanly with `SuiteTabsMixin.open_complex_table_builder` via
    `table_inserted` signal, `apply_theme(theme_name)`, `get_latex()`,
    `get_markdown()`, `get_html()`, and `export_docx(output_path)`.
    """

    table_inserted = Signal(str)
    table_exported = Signal(str)

    def __init__(
        self,
        parent: Any = None,
        theme_name: str = "light",
        model: Optional[ComplexTableModel] = None,
    ) -> None:
        super().__init__(parent)
        self.model: ComplexTableModel = model if model is not None else ComplexTableModel()
        self._theme_name: str = normalize_theme_mode(theme_name)
        self._syncing_grid: bool = False

        if hasattr(self, "setWindowTitle"):
            self.setWindowTitle("Complex Table Builder — Multi-Writer")
        if hasattr(self, "resize"):
            self.resize(1040, 680)

        self._build_ui()
        self._sync_grid_from_model()
        self.refresh_preview()
        self.apply_theme(self._theme_name)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        # 1. Metadata row (Caption, Label, Dimensions)
        meta_row = QHBoxLayout()
        meta_row.addWidget(QLabel("Caption:"))
        self.caption_edit = QLineEdit(self.model.caption)
        meta_row.addWidget(self.caption_edit, 2)

        meta_row.addWidget(QLabel("Label:"))
        self.label_edit = QLineEdit(self.model.label)
        meta_row.addWidget(self.label_edit, 1)

        self.btn_add_row = QPushButton("+ Row")
        self.btn_del_row = QPushButton("- Row")
        self.btn_add_col = QPushButton("+ Col")
        self.btn_del_col = QPushButton("- Col")
        for btn in (self.btn_add_row, self.btn_del_row, self.btn_add_col, self.btn_del_col):
            meta_row.addWidget(btn)
        root.addLayout(meta_row)

        # 2. Structural actions toolbar
        tool_row = QHBoxLayout()
        self.btn_merge = QPushButton("Merge Cells")
        self.btn_split = QPushButton("Split Cell")
        self.btn_diagbox = QPushButton("Diagonal Header (\\diagbox)")
        self.btn_super_header = QPushButton("Add Super-Header (\\cmidrule)")
        self.btn_highlight_row = QPushButton("Highlight Row")
        self.btn_panel_banner = QPushButton("Add Panel Banner")
        for btn in (
            self.btn_merge,
            self.btn_split,
            self.btn_diagbox,
            self.btn_super_header,
            self.btn_highlight_row,
            self.btn_panel_banner,
        ):
            tool_row.addWidget(btn)
        root.addLayout(tool_row)

        # 3. Main splitter: left = editable grid + footnotes, right = live previews
        splitter = QSplitter()
        left_pane = QWidget()
        left_layout = QVBoxLayout(left_pane)

        self.table_widget = QTableWidget(self.model.rows, self.model.cols, left_pane)
        self.table_widget.setAlternatingRowColors(True)
        left_layout.addWidget(self.table_widget, 3)

        left_layout.addWidget(QLabel("Table Footnotes (one per line, \\threeparttable):"))
        self.footnotes_edit = QPlainTextEdit()
        if hasattr(self.footnotes_edit, "setPlaceholderText"):
            self.footnotes_edit.setPlaceholderText("e.g., * p < 0.01 after Bonferroni correction.")
        if self.model.footnotes:
            self.footnotes_edit.setPlainText("\n".join(self.model.footnotes))
        left_layout.addWidget(self.footnotes_edit, 1)
        splitter.addWidget(left_pane)

        right_tabs = QTabWidget()
        self.preview_tabs = right_tabs
        self.html_preview = QTextBrowser()
        self.latex_preview = QPlainTextEdit()
        self.markdown_preview = QPlainTextEdit()
        for ed in (self.latex_preview, self.markdown_preview):
            if hasattr(ed, "setReadOnly"):
                ed.setReadOnly(True)
        right_tabs.addTab(self.html_preview, "Live HTML Preview")
        right_tabs.addTab(self.latex_preview, "LaTeX Booktabs")
        right_tabs.addTab(self.markdown_preview, "Markdown")
        splitter.addWidget(right_tabs)
        root.addWidget(splitter, 1)

        # 4. Bottom 1-click export & insert bar
        action_row = QHBoxLayout()
        self.btn_insert_latex = QPushButton("Insert LaTeX Booktabs")
        self.btn_insert_markdown = QPushButton("Insert Markdown")
        self.btn_export_html = QPushButton("Export HTML…")
        self.btn_export_docx = QPushButton("Export Word (.docx)…")
        self.btn_close = QPushButton("Close")
        for btn in (
            self.btn_insert_latex,
            self.btn_insert_markdown,
            self.btn_export_html,
            self.btn_export_docx,
            self.btn_close,
        ):
            action_row.addWidget(btn)
        root.addLayout(action_row)

        # Wire signals safely across Qt and headless environments
        self._connect_signals()

    def _connect_signals(self) -> None:
        bindings = [
            (self.caption_edit, "textChanged", self._on_meta_changed),
            (self.label_edit, "textChanged", self._on_meta_changed),
            (self.footnotes_edit, "textChanged", self._on_footnotes_changed),
            (self.table_widget, "cellChanged", self._on_cell_changed),
            (self.btn_add_row, "clicked", lambda *_a: self.add_row()),
            (self.btn_del_row, "clicked", lambda *_a: self.remove_selected_row()),
            (self.btn_add_col, "clicked", lambda *_a: self.add_column()),
            (self.btn_del_col, "clicked", lambda *_a: self.remove_selected_column()),
            (self.btn_merge, "clicked", lambda *_a: self.merge_selected_cells()),
            (self.btn_split, "clicked", lambda *_a: self.split_selected_cell()),
            (self.btn_diagbox, "clicked", lambda *_a: self._on_toggle_diagbox_clicked()),
            (self.btn_super_header, "clicked", lambda *_a: self._on_add_super_header_clicked()),
            (self.btn_highlight_row, "clicked", lambda *_a: self.toggle_highlight_selected_row()),
            (self.btn_panel_banner, "clicked", lambda *_a: self._on_add_panel_banner_clicked()),
            (self.btn_insert_latex, "clicked", lambda *_a: self.insert_latex()),
            (self.btn_insert_markdown, "clicked", lambda *_a: self.insert_markdown()),
            (self.btn_export_html, "clicked", lambda *_a: self._on_export_html_clicked()),
            (self.btn_export_docx, "clicked", lambda *_a: self._on_export_docx_clicked()),
            (self.btn_close, "clicked", lambda *_a: self.close()),
        ]
        for obj, sig_name, handler in bindings:
            sig = getattr(obj, sig_name, None)
            if sig is not None and hasattr(sig, "connect"):
                try:
                    sig.connect(handler)
                except Exception as exc:
                    log_suppressed(_logger, f"Failed connecting {sig_name} in ComplexTableBuilderDialog", exc)

    # ------------------------------------------------------------------
    # Grid <-> Model Synchronisation
    # ------------------------------------------------------------------
    def _sync_grid_from_model(self) -> None:
        self._syncing_grid = True
        try:
            self.table_widget.blockSignals(True)
            if hasattr(self.table_widget, "clearSpans"):
                self.table_widget.clearSpans()
            self.table_widget.setRowCount(self.model.rows)
            self.table_widget.setColumnCount(self.model.cols)
            self.table_widget.setHorizontalHeaderLabels([f"C{c + 1}" for c in range(self.model.cols)])

            for r in range(self.model.rows):
                for c in range(self.model.cols):
                    if self.model.is_covered(r, c):
                        self.table_widget.setItem(r, c, QTableWidgetItem(""))
                        continue
                    cell = self.model.get_cell(r, c)
                    label = (
                        f"[[diag:{cell.diag_row or 'Row'}|{cell.diag_col or 'Col'}]]"
                        if cell.is_diag
                        else cell.text
                    )
                    item = QTableWidgetItem(label)
                    if cell.is_diag and hasattr(item, "setToolTip"):
                        item.setToolTip(f"Diagonal header: \\diagbox{{{cell.diag_row}}}{{{cell.diag_col}}}")
                    self.table_widget.setItem(r, c, item)
                    if (cell.rowspan > 1 or cell.colspan > 1) and hasattr(self.table_widget, "setSpan"):
                        self.table_widget.setSpan(r, c, cell.rowspan, cell.colspan)
        finally:
            self.table_widget.blockSignals(False)
            self._syncing_grid = False

    def _on_cell_changed(self, row: int, col: int) -> None:
        if self._syncing_grid:
            return
        if not (0 <= row < self.model.rows and 0 <= col < self.model.cols):
            return
        item = self.table_widget.item(row, col)
        txt = item.text() if item is not None else ""
        self.model.set_cell_text(row, col, txt)
        self.refresh_preview()

    def _on_meta_changed(self, *_args: Any) -> None:
        self.model.caption = self.caption_edit.text().strip()
        self.model.label = self.label_edit.text().strip()
        self.refresh_preview()

    def _on_footnotes_changed(self, *_args: Any) -> None:
        raw = self.footnotes_edit.toPlainText()
        self.model.set_footnotes([ln for ln in raw.splitlines() if ln.strip()])
        self.refresh_preview()

    def _selected_bounds(self) -> Tuple[int, int, int, int]:
        ranges = self.table_widget.selectedRanges() if hasattr(self.table_widget, "selectedRanges") else []
        if ranges:
            top = min(rg.topRow() for rg in ranges)
            left = min(rg.leftColumn() for rg in ranges)
            bottom = max(rg.bottomRow() for rg in ranges)
            right = max(rg.rightColumn() for rg in ranges)
            return (top, left, bottom, right)
        cr = max(0, min(self.model.rows - 1, int(self.table_widget.currentRow())))
        cc = max(0, min(self.model.cols - 1, int(self.table_widget.currentColumn())))
        return (cr, cc, cr, cc)

    # ------------------------------------------------------------------
    # Interactive & Programmatic Table Operations
    # ------------------------------------------------------------------
    def add_row(self) -> int:
        idx = self.model.add_row()
        self._sync_grid_from_model()
        self.refresh_preview()
        return idx

    def remove_selected_row(self) -> bool:
        r = max(0, min(self.model.rows - 1, int(self.table_widget.currentRow())))
        ok = self.model.remove_row(r)
        if ok:
            self._sync_grid_from_model()
            self.refresh_preview()
        return ok

    def add_column(self) -> int:
        idx = self.model.add_column()
        self._sync_grid_from_model()
        self.refresh_preview()
        return idx

    def remove_selected_column(self) -> bool:
        c = max(0, min(self.model.cols - 1, int(self.table_widget.currentColumn())))
        ok = self.model.remove_column(c)
        if ok:
            self._sync_grid_from_model()
            self.refresh_preview()
        return ok

    def merge_selected_cells(
        self,
        bounds: Optional[Tuple[int, int, int, int]] = None,
    ) -> Tuple[int, int]:
        top, left, bottom, right = bounds if bounds is not None else self._selected_bounds()
        res = self.model.merge_cells(top, left, bottom, right)
        self._sync_grid_from_model()
        self.refresh_preview()
        return res

    def split_selected_cell(self, row: Optional[int] = None, col: Optional[int] = None) -> bool:
        if row is None or col is None:
            top, left, _, _ = self._selected_bounds()
            row, col = top, left
        ok = self.model.split_cell(row, col)
        self._sync_grid_from_model()
        self.refresh_preview()
        return ok

    def toggle_diagonal_header(
        self,
        row: Optional[int] = None,
        col: Optional[int] = None,
        diag_row: Optional[str] = None,
        diag_col: Optional[str] = None,
    ) -> bool:
        if row is None or col is None:
            top, left, _, _ = self._selected_bounds()
            row, col = top, left
        state = self.model.toggle_diagonal_header(row, col, diag_row=diag_row, diag_col=diag_col)
        self._sync_grid_from_model()
        self.refresh_preview()
        return state

    def _on_toggle_diagbox_clicked(self) -> None:
        self.toggle_diagonal_header()

    def add_grouped_super_header(
        self,
        groups: Optional[Sequence[Tuple[int, int, str]]] = None,
    ) -> int:
        res = self.model.add_grouped_super_header(groups=groups)
        self._sync_grid_from_model()
        self.refresh_preview()
        return res

    def _on_add_super_header_clicked(self) -> None:
        self.add_grouped_super_header()

    def toggle_highlight_selected_row(self, row: Optional[int] = None) -> bool:
        if row is None:
            row, _, _, _ = self._selected_bounds()
        state = self.model.toggle_highlight_row(row)
        self.refresh_preview()
        return state

    def add_panel_banner(
        self,
        text: str = "Panel A: Subgroup Analysis",
        row_idx: Optional[int] = None,
    ) -> int:
        idx = self.model.add_panel_banner(text=text, row_idx=row_idx)
        self._sync_grid_from_model()
        self.refresh_preview()
        return idx

    def _on_add_panel_banner_clicked(self) -> None:
        text = "Panel A: Subgroup Analysis"
        if QT_AVAILABLE and hasattr(QInputDialog, "getText"):
            try:
                val, ok = QInputDialog.getText(self, "Add Panel Banner", "Panel title:", text=text)
                if not ok:
                    return
                if val.strip():
                    text = val.strip()
            except Exception as exc:
                log_suppressed(_logger, "Panel banner QInputDialog fallback used", exc)
        self.add_panel_banner(text=text)

    def set_footnotes(self, notes: Sequence[str]) -> None:
        self.model.set_footnotes(notes)
        self.footnotes_edit.setPlainText("\n".join(self.model.footnotes))
        self.refresh_preview()

    # ------------------------------------------------------------------
    # Export / Preview / Theme API
    # ------------------------------------------------------------------
    def get_latex(self) -> str:
        return self.model.to_latex()

    to_latex = get_latex

    def get_markdown(self) -> str:
        return self.model.to_markdown()

    to_markdown = get_markdown

    def get_html(self) -> str:
        return self.model.to_html(theme_name=self._theme_name)

    to_html = get_html

    def export_docx(self, output_path: str) -> str:
        out_path = self.model.export_docx(output_path)
        self.table_exported.emit(out_path)
        return out_path

    def export_html(self, output_path: str) -> str:
        out_abs = os.path.abspath(output_path)
        os.makedirs(os.path.dirname(out_abs) or ".", exist_ok=True)
        html_doc = (
            "<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
            f"<title>{html.escape(self.model.caption or 'Table')}</title></head>"
            f"<body>{self.get_html()}</body></html>"
        )
        with open(out_abs, "w", encoding="utf-8") as fh:
            fh.write(html_doc)
        self.table_exported.emit(out_abs)
        return out_abs

    def insert_latex(self) -> str:
        snippet = self.get_latex()
        self.table_inserted.emit(snippet)
        return snippet

    def insert_markdown(self) -> str:
        snippet = self.get_markdown()
        self.table_inserted.emit(snippet)
        return snippet

    def _on_export_html_clicked(self) -> None:
        if not QT_AVAILABLE or not hasattr(QFileDialog, "getSaveFileName"):
            return
        try:
            path, _ = QFileDialog.getSaveFileName(self, "Export Table as HTML", "table.html", "HTML Files (*.html)")
            if path:
                self.export_html(path)
        except Exception as exc:
            log_suppressed(_logger, "HTML table export dialog failed", exc)

    def _on_export_docx_clicked(self) -> None:
        if not QT_AVAILABLE or not hasattr(QFileDialog, "getSaveFileName"):
            return
        try:
            path, _ = QFileDialog.getSaveFileName(self, "Export Table as Word (.docx)", "table.docx", "Word Documents (*.docx)")
            if path:
                self.export_docx(path)
        except Exception as exc:
            log_suppressed(_logger, "DOCX table export dialog failed", exc)
            if hasattr(QMessageBox, "warning"):
                QMessageBox.warning(self, "Export Failed", f"Could not export Word table: {exc}")

    def refresh_preview(self) -> None:
        html_out = self.get_html()
        latex_out = self.get_latex()
        md_out = self.get_markdown()
        if hasattr(self.html_preview, "setHtml"):
            self.html_preview.setHtml(html_out)
        if hasattr(self.latex_preview, "setPlainText"):
            self.latex_preview.setPlainText(latex_out)
        if hasattr(self.markdown_preview, "setPlainText"):
            self.markdown_preview.setPlainText(md_out)

    def apply_theme(self, theme_name: str = "light") -> str:
        """Apply Light, Dark, or Book Sepia editorial palette to the dialog and preview."""
        self._theme_name = normalize_theme_mode(theme_name)
        tok = get_theme_tokens(mode=self._theme_name)
        qss = (
            f"QDialog {{ background: {tok['bg']}; color: {tok['text']}; }}"
            f"QLabel {{ color: {tok['text']}; }}"
            f"QLineEdit, QPlainTextEdit, QTextBrowser, QTableWidget {{"
            f"  background: {tok['editor_bg']}; color: {tok['text']};"
            f"  border: 1px solid {tok['border']}; border-radius: 4px;"
            f"}}"
            f"QPushButton {{"
            f"  background: {tok['surface_alt']}; color: {tok['text']};"
            f"  border: 1px solid {tok['border']}; border-radius: 4px; padding: 5px 10px;"
            f"}}"
            f"QPushButton:hover {{ background: {tok['hover_bg']}; border-color: {tok['accent']}; }}"
            f"QHeaderView::section {{ background: {tok['surface']}; color: {tok['text']};"
            f"  border: 1px solid {tok['border']}; padding: 4px; }}"
        )
        if hasattr(self, "setStyleSheet"):
            self.setStyleSheet(qss)
        self.refresh_preview()
        return self._theme_name


__all__ = [
    "TableCellSpec",
    "ComplexTableModel",
    "ComplexTableBuilderDialog",
]
