"""
Multi-Writer — CellMatrix: Pure-Python Multi-Sheet Spreadsheet Workbook Engine
==============================================================================
Module:       multi_writer.data_studio.calc_workbook
Layer:        Data Studio — CellMatrix (`.xlsx`/`.ods`/`.csv`/`.tsv`)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib; optional `openpyxl` for `.xlsx` interop

Purpose:
    Implements CellMatrix's offline multi-sheet sparse workbook engine
    (`CalcWorkbook`, `CalcSheet`, `CalcCell`) with topological DAG formula
    recalculation, 40+ spreadsheet functions, pivot tables, Goal Seek
    root-finding, conditional formatting, and `.ods`/`.xlsx`/`.csv`/`.tsv`
    export interoperable with `TabularDataset`.

Security & Rootless Invariants:
    - Zero dynamic code evaluation: arithmetic expressions parse strictly via
      `safe_eval_arithmetic` with `**` exponentiation DoS blocked.
    - Kahn's topological sort resolves cross-sheet dependencies in `O(V + E)`
      and marks cyclic cells deterministically as `#CYCLE!`.
    - Uses `decimal.Decimal` rounding and `preserve_none=True` range pairing.

Key Exports:
    - `SpillArray`, `col_to_index`, `index_to_col`, `CalcCell`, `CalcSheet`,
      `CalcWorkbook`
"""

import os
import re
import math
import csv
import io
import zipfile
import html
import datetime
import xml.etree.ElementTree as ET
from collections import deque
from decimal import Decimal, InvalidOperation, ROUND_UP, ROUND_DOWN
from typing import List, Dict, Any, Optional, Tuple, Union, Callable, Set

from ..core.logging_utils import get_logger, log_suppressed
from .dataset import TabularDataset, safe_eval_arithmetic

_logger = get_logger("data_studio.calc_workbook")
_EXCEL_ERROR_CODES = frozenset({
    "#CYCLE!", "#ERROR!", "#DIV/0!", "#NUM!", "#VALUE!", "#REF!", "#NAME?", "#N/A",
    "#SPILL!", "#CALC!", "#RANGE!",
})
_MAX_POWER_EXPONENT = 1000.0
_MAX_POWER_LOG10 = 308.0
MAX_RANGE_CELLS = 50_000
MAX_FORMULA_DEPTH = 64
_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class _RangeLimitError(Exception):
    """Raised when a dense range operation exceeds MAX_RANGE_CELLS."""


class _SheetRefError(Exception):
    """Raised when a formula explicitly references a non-existent sheet."""


class SpillArray(list):
    """Dynamic array formula result preserving exact 2D spill geometry."""

    def __init__(self, items: List[Any], rows_2d: List[List[Any]]) -> None:
        super().__init__(items)
        self.rows_2d: List[List[Any]] = [list(r) for r in rows_2d]

    @property
    def shape(self) -> Tuple[int, int]:
        if not self.rows_2d:
            return (0, 0)
        return (len(self.rows_2d), max((len(r) for r in self.rows_2d), default=0))


def col_to_index(col_str: str) -> int:
    """Converts column letter ('A', 'Z', 'AA') to 0-based index."""
    col_str = col_str.upper().strip()
    # Spreadsheet columns use bijective base-26 ('A'=1..'Z'=26, no zero digit),
    # so we accumulate 1-based digits and subtract 1 at the end.
    idx = 0
    for char in col_str:
        if 'A' <= char <= 'Z':
            idx = idx * 26 + (ord(char) - ord('A') + 1)
    return max(0, idx - 1)


def index_to_col(idx: int) -> str:
    """Converts 0-based index to column letter (0 -> 'A', 25 -> 'Z', 26 -> 'AA')."""
    chars = []
    # Bijective base-26 inverse: shift to 1-based and borrow 1 before each divmod.
    idx += 1
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        chars.append(chr(ord('A') + rem))
    return "".join(reversed(chars))


class CalcCell:
    """Represents a single spreadsheet cell with value, formula, and formatting."""
    def __init__(self, value: Any = None, formula: Optional[str] = None):
        self.formula = formula
        self.value = value
        self.bg_color: Optional[str] = None
        self.text_color: Optional[str] = None
        self.bold: bool = False
        self.italic: bool = False
        self.number_format: Optional[str] = None  # e.g., "0.00%", "$#,##0.00"
        self.spill_values: Optional[List[List[Any]]] = None

    def __repr__(self) -> str:
        return f"CalcCell(val={self.value!r}, formula={self.formula!r})"


class CalcSheet:
    """Represents an individual spreadsheet sheet with 2D grid and table properties."""
    def __init__(self, name: str = "Sheet1"):
        self.name: str = name
        self._grid: Dict[Tuple[int, int], CalcCell] = {}  # (row, col) -> CalcCell
        self.max_row: int = 0
        self.max_col: int = 0
        self.freeze_row: int = 0
        self.freeze_col: int = 0
        self.has_auto_filter: bool = False
        self.conditional_rules: List[Dict[str, Any]] = []
        self._cond_formatted_cells: Set[Tuple[int, int]] = set()
        self._spilled_cells: Set[Tuple[int, int]] = set()

    @property
    def cells(self) -> Dict[Tuple[int, int], CalcCell]:
        """Public alias for the sparse cell coordinate mapping."""
        return self._grid

    def set_cell(self, row: int, col: int, value: Any, formula: Optional[str] = None) -> CalcCell:
        """Sets cell value or formula at (row, col) (0-indexed)."""
        if row < 0 or col < 0:
            raise ValueError(f"Cell coordinates must be non-negative: ({row}, {col})")
        cell = self._grid.get((row, col))
        if cell is None:
            cell = CalcCell(value, formula)
            self._grid[(row, col)] = cell
        else:
            cell.value = value
            cell.formula = formula

        if row + 1 > self.max_row:
            self.max_row = row + 1
        if col + 1 > self.max_col:
            self.max_col = col + 1
        return cell

    def get_cell(self, row: int, col: int) -> Optional[CalcCell]:
        return self._grid.get((row, col))

    def get_value(self, row: int, col: int) -> Any:
        cell = self.get_cell(row, col)
        return cell.value if cell else None

    def get_cell_by_ref(self, ref: str) -> Optional[CalcCell]:
        """Gets cell by reference e.g., 'A1', '$A$1', 'B12'."""
        m = re.match(r'^\$?([A-Za-z]+)\$?(\d+)$', ref.strip())
        if not m:
            return None
        col = col_to_index(m.group(1))
        row = int(m.group(2)) - 1
        return self.get_cell(row, col)

    def set_cell_by_ref(self, ref: str, value: Any, formula: Optional[str] = None) -> CalcCell:
        m = re.match(r'^\$?([A-Za-z]+)\$?(\d+)$', ref.strip())
        if not m:
            raise ValueError(f"Invalid cell reference: {ref}")
        row_num = int(m.group(2))
        if row_num < 1:
            raise ValueError(f"Invalid 1-based row in cell reference: {ref}")
        col = col_to_index(m.group(1))
        row = row_num - 1
        return self.set_cell(row, col, value, formula)

    def to_matrix(self) -> List[List[Any]]:
        """Converts sheet grid into a 2D matrix of values."""
        matrix = []
        for r in range(self.max_row):
            row_vals = []
            for c in range(self.max_col):
                row_vals.append(self.get_value(r, c))
            matrix.append(row_vals)
        return matrix

    def to_dataset(self, has_header: bool = True) -> TabularDataset:
        """Converts sheet grid into a TabularDataset."""
        matrix = self.to_matrix()
        if not matrix:
            return TabularDataset(name=self.name, columns=[], rows=[])
        if has_header and len(matrix) >= 1:
            cols = [str(c) if c is not None else f"Col_{i+1}" for i, c in enumerate(matrix[0])]
            rows = matrix[1:]
        else:
            cols = [f"Col_{i+1}" for i in range(self.max_col)]
            rows = matrix
        return TabularDataset(name=self.name, columns=cols, rows=rows)

    def sort_rows(self, col_idx: int, ascending: bool = True, has_header: bool = True):
        """Sorts sheet rows by column index, preserving CalcCell formulas/styles and handling mixed types."""
        if self.max_row == 0 or self.max_col == 0:
            return
        start_row = 1 if has_header else 0
        if start_row >= self.max_row:
            return

        header_cells: Dict[int, CalcCell] = {}
        if has_header:
            for c in range(self.max_col):
                cell = self._grid.get((0, c))
                if cell is not None:
                    header_cells[c] = cell

        row_entries: List[Tuple[Any, Dict[int, CalcCell]]] = []
        for r in range(start_row, self.max_row):
            row_map: Dict[int, CalcCell] = {}
            for c in range(self.max_col):
                cell = self._grid.get((r, c))
                if cell is not None:
                    row_map[c] = cell
            key_cell = row_map.get(col_idx)
            key_val = key_cell.value if key_cell is not None else None
            row_entries.append((key_val, row_map))

        def sort_key(entry: Tuple[Any, Dict[int, CalcCell]]) -> Tuple[int, Any]:
            return CalcWorkbook._excel_sort_key(entry[0])

        row_entries.sort(key=sort_key, reverse=not ascending)

        self._grid.clear()
        if has_header:
            for c, cell in header_cells.items():
                self._grid[(0, c)] = cell
        for offset, (_, row_map) in enumerate(row_entries):
            new_r = start_row + offset
            for c, cell in row_map.items():
                self._grid[(new_r, c)] = cell

    def add_conditional_rule(self, rule_type: str, threshold: Any, color: str):
        """Adds conditional formatting rule, e.g., rule_type='gt', threshold=100, color='#dcfce7'."""
        self.conditional_rules.append({
            "type": rule_type,
            "threshold": threshold,
            "color": color
        })

    def apply_conditional_formatting(self):
        """Evaluates conditional rules and applies background colors (clearing stale highlights)."""
        # Only reset cells previously colored by conditional rules so manual
        # header/user background styles remain untouched across recalculations.
        for coord in self._cond_formatted_cells:
            cell = self._grid.get(coord)
            if cell is not None:
                cell.bg_color = None
        self._cond_formatted_cells.clear()

        for rule in self.conditional_rules:
            rtype = rule["type"]
            thresh = rule["threshold"]
            color = rule["color"]
            for (r, c), cell in self._grid.items():
                if cell.value is None:
                    continue
                try:
                    num_val = float(cell.value)
                    num_thresh = float(thresh)
                    matched = False
                    if rtype == "gt" and num_val > num_thresh:
                        matched = True
                    elif rtype == "lt" and num_val < num_thresh:
                        matched = True
                    elif rtype == "eq" and num_val == num_thresh:
                        matched = True
                    if matched:
                        cell.bg_color = color
                        self._cond_formatted_cells.add((r, c))
                except (ValueError, TypeError):
                    if rtype == "eq" and str(cell.value).strip().lower() == str(thresh).strip().lower():
                        cell.bg_color = color
                        self._cond_formatted_cells.add((r, c))


class CalcWorkbook:
    """
    Multi-sheet spreadsheet workbook supporting formula calculation,
    ODS/XLSX export, and interoperability with Multi-Writer TabularDataset.
    """
    def __init__(self, name: str = "Workbook"):
        self.name: str = name
        self.sheets: Dict[str, CalcSheet] = {}
        self.active_sheet_name: str = "Sheet1"
        self._eval_depth: int = 0
        self.add_sheet("Sheet1")

    def add_sheet(self, sheet_name: str) -> CalcSheet:
        if sheet_name not in self.sheets:
            sheet = CalcSheet(sheet_name)
            self.sheets[sheet_name] = sheet
            return sheet
        return self.sheets[sheet_name]

    def get_sheet(self, sheet_name: Optional[str] = None) -> CalcSheet:
        name = sheet_name or self.active_sheet_name
        if name not in self.sheets:
            return self.add_sheet(name)
        return self.sheets[name]

    # -------------------------------------------------------------------------
    # 1. Formula Calculation Engine (DAG topological evaluation + 40+ functions)
    # -------------------------------------------------------------------------
    _CELL_REF_FULL_RE = re.compile(r'^(?:([A-Za-z0-9_]+)!)?\$?([A-Za-z]+)\$?(\d+)$')
    _RANGE_REF_FULL_RE = re.compile(r'^(?:([A-Za-z0-9_]+)!)?\$?([A-Za-z]+)\$?(\d+):\$?([A-Za-z]+)\$?(\d+)$')
    _RANGE_IN_EXPR_RE = re.compile(r'(?:([A-Za-z0-9_]+)!)?\$?([A-Za-z]+)\$?(\d+):\$?([A-Za-z]+)\$?(\d+)')
    # Negative lookbehind/lookahead prevents matching function calls like LOG10(
    # or identifier suffixes as standalone cell references.
    _CELL_IN_EXPR_RE = re.compile(r'(?<![A-Za-z0-9_])(?:([A-Za-z0-9_]+)!)?\$?([A-Za-z]+)\$?(\d+)(?!\s*\()')
    _FUNC_START_RE = re.compile(r'([A-Za-z][A-Za-z0-9_.]*)\(')

    @staticmethod
    def _strip_quoted_strings(text: str) -> str:
        """Replaces quoted string contents with spaces so regexes ignore string literals."""
        # Preserve string length using spaces so character offsets stay aligned
        # while hiding cell-like tokens or operators inside quoted literals.
        out = []
        in_quote: Optional[str] = None
        for ch in text:
            if in_quote is not None:
                if ch == in_quote:
                    in_quote = None
                out.append(" ")
            elif ch in ('"', "'"):
                in_quote = ch
                out.append(" ")
            else:
                out.append(ch)
        return "".join(out)

    @staticmethod
    def _is_single_quoted_literal(s: str) -> bool:
        if len(s) < 2 or s[0] not in ('"', "'") or s[-1] != s[0]:
            return False
        quote = s[0]
        for idx in range(1, len(s) - 1):
            if s[idx] == quote:
                return False
        return True

    @staticmethod
    def _match_single_top_level_call(s: str) -> Optional[Tuple[str, str]]:
        """Matches FUNC(args) ONLY if the opening '(' matches the final character ')'."""
        m = re.match(r'^([A-Za-z][A-Za-z0-9_.]*)\(', s)
        if not m:
            return None
        depth = 0
        in_quote: Optional[str] = None
        for idx in range(m.end() - 1, len(s)):
            ch = s[idx]
            if in_quote is not None:
                if ch == in_quote:
                    in_quote = None
            elif ch in ('"', "'"):
                in_quote = ch
            elif ch == '(':
                depth += 1
            elif ch == ')':
                depth -= 1
                if depth == 0:
                    # Only treat as a single top-level call if the matching ')' closes
                    # the entire expression; compound forms like SUM(A1:A2)+SUM(B1:B2)
                    # return None so step 4 evaluates both calls and the arithmetic.
                    if idx == len(s) - 1:
                        return m.group(1).upper(), s[m.end():idx]
                    return None
        return None

    def _extract_dependencies(
        self,
        formula_str: str,
        default_sheet_name: str,
        formula_keys: Set[Tuple[str, int, int]],
    ) -> Set[Tuple[str, int, int]]:
        """Extracts formula-cell dependencies (including ranges and $A$1 refs) for DAG sorting."""
        cleaned = self._strip_quoted_strings(formula_str)
        deps: Set[Tuple[str, int, int]] = set()

        def _consume_range(m: re.Match) -> str:
            tgt_sheet = m.group(1) or default_sheet_name
            c1 = col_to_index(m.group(2))
            r1 = int(m.group(3)) - 1
            c2 = col_to_index(m.group(4))
            r2 = int(m.group(5)) - 1
            r_lo, r_hi = min(r1, r2), max(r1, r2)
            c_lo, c_hi = min(c1, c2), max(c1, c2)
            # Small ranges probe formula_keys directly; huge ranges iterate existing
            # formula_keys instead to avoid O(rows * cols) blowup on sparse sheets.
            if (r_hi - r_lo + 1) * (c_hi - c_lo + 1) <= 10000:
                for r in range(r_lo, r_hi + 1):
                    for c in range(c_lo, c_hi + 1):
                        key = (tgt_sheet, r, c)
                        if key in formula_keys:
                            deps.add(key)
            else:
                for key in formula_keys:
                    if key[0] == tgt_sheet and r_lo <= key[1] <= r_hi and c_lo <= key[2] <= c_hi:
                        deps.add(key)
            # Blank out consumed range text so endpoints are not re-matched as single cells.
            return " " * (m.end() - m.start())

        cleaned = self._RANGE_IN_EXPR_RE.sub(_consume_range, cleaned)

        for m in self._CELL_IN_EXPR_RE.finditer(cleaned):
            tgt_sheet = m.group(1) or default_sheet_name
            col_i = col_to_index(m.group(2))
            row_i = int(m.group(3)) - 1
            key = (tgt_sheet, row_i, col_i)
            if key in formula_keys:
                deps.add(key)

        return deps

    def evaluate_all(self):
        """
        Evaluates all formulas across all sheets in topological dependency order.
        Detects circular references cleanly, marks cyclic cells as '#CYCLE!',
        and spills dynamic array results (UNIQUE/SORT/FILTER/XLOOKUP) safely.
        """
        # Clear previously spilled values that are not user-authored formulas
        for sheet in self.sheets.values():
            for coord in list(sheet._spilled_cells):
                existing = sheet._grid.get(coord)
                if existing is not None and not existing.formula:
                    del sheet._grid[coord]
            sheet._spilled_cells.clear()

        formula_cells: Dict[Tuple[str, int, int], CalcCell] = {}
        for s_name, sheet in self.sheets.items():
            for (r, c), cell in sheet._grid.items():
                if cell.formula:
                    cell.spill_values = None
                    formula_cells[(s_name, r, c)] = cell

        formula_keys = set(formula_cells.keys())
        dependents: Dict[Tuple[str, int, int], List[Tuple[str, int, int]]] = {k: [] for k in formula_keys}
        in_degree: Dict[Tuple[str, int, int], int] = {k: 0 for k in formula_keys}

        for node_key, cell in formula_cells.items():
            deps = self._extract_dependencies(cell.formula, node_key[0], formula_keys)
            in_degree[node_key] = len(deps)
            for dep in deps:
                dependents[dep].append(node_key)

        # Kahn's BFS topological sort guarantees dependencies evaluate before
        # dependents across sheets without recursion-depth limits; any node whose
        # in-degree never hits 0 is part of or downstream of a reference cycle.
        queue: deque = deque(k for k, deg in in_degree.items() if deg == 0)
        eval_order: List[Tuple[str, int, int]] = []
        while queue:
            curr = queue.popleft()
            eval_order.append(curr)
            for nxt in dependents[curr]:
                in_degree[nxt] -= 1
                if in_degree[nxt] == 0:
                    queue.append(nxt)

        evaluated_set = set(eval_order)
        for node_key in eval_order:
            s_name, r_idx, c_idx = node_key
            sheet = self.sheets[s_name]
            cell = formula_cells[node_key]
            raw_val = self.evaluate_formula(cell.formula, sheet)
            if isinstance(raw_val, SpillArray):
                self._apply_spill_array(sheet, r_idx, c_idx, cell, raw_val.rows_2d)
            elif isinstance(raw_val, list):
                rows_2d = self._normalize_to_2d(raw_val)
                self._apply_spill_array(sheet, r_idx, c_idx, cell, rows_2d)
            else:
                cell.value = raw_val

        # Any remaining formula cells are in or downstream of a cycle
        for node_key in formula_keys:
            if node_key not in evaluated_set:
                formula_cells[node_key].value = "#CYCLE!"

        for sheet in self.sheets.values():
            sheet.apply_conditional_formatting()

    @staticmethod
    def _normalize_to_2d(arr: List[Any]) -> List[List[Any]]:
        """Normalizes a 1D or 2D list into a rectangular 2D row-major matrix."""
        if not arr:
            return []
        if all(isinstance(row, list) for row in arr):
            return [list(row) for row in arr]
        return [[v] for v in arr]

    @staticmethod
    def _apply_spill_array(
        sheet: CalcSheet,
        anchor_row: int,
        anchor_col: int,
        anchor_cell: CalcCell,
        rows_2d: List[List[Any]],
    ) -> None:
        """Spills a 2D dynamic array into adjacent cells or marks '#SPILL!' on collision."""
        if not rows_2d or not rows_2d[0]:
            anchor_cell.value = "#CALC!"
            anchor_cell.spill_values = None
            return

        # Verify no occupied non-spill cell blocks the spill rectangle
        for dr, row_vals in enumerate(rows_2d):
            for dc, _val in enumerate(row_vals):
                if dr == 0 and dc == 0:
                    continue
                coord = (anchor_row + dr, anchor_col + dc)
                existing = sheet._grid.get(coord)
                if (
                    existing is not None
                    and coord not in sheet._spilled_cells
                    and (existing.formula is not None or existing.value is not None)
                ):
                    anchor_cell.value = "#SPILL!"
                    anchor_cell.spill_values = None
                    return

        anchor_cell.value = rows_2d[0][0]
        anchor_cell.spill_values = [list(r) for r in rows_2d]
        for dr, row_vals in enumerate(rows_2d):
            for dc, val in enumerate(row_vals):
                if dr == 0 and dc == 0:
                    continue
                target_r = anchor_row + dr
                target_c = anchor_col + dc
                sheet.set_cell(target_r, target_c, val, formula=None)
                sheet._spilled_cells.add((target_r, target_c))

    def _find_next_inline_call(self, expr: str) -> Optional[Tuple[int, int, str, str]]:
        """Finds the first balanced FUNC(args) call outside quoted strings."""
        in_quote: Optional[str] = None
        i = 0
        n = len(expr)
        while i < n:
            ch = expr[i]
            if in_quote is not None:
                if ch == in_quote:
                    in_quote = None
                i += 1
                continue
            if ch in ('"', "'"):
                in_quote = ch
                i += 1
                continue
            if ch.isalpha():
                if i == 0 or not (expr[i - 1].isalnum() or expr[i - 1] in ("_", ".")):
                    m = self._FUNC_START_RE.match(expr, i)
                    if m:
                        fn_name = m.group(1).upper()
                        depth = 0
                        q_inner: Optional[str] = None
                        for j in range(m.end() - 1, n):
                            cj = expr[j]
                            if q_inner is not None:
                                if cj == q_inner:
                                    q_inner = None
                            elif cj in ('"', "'"):
                                q_inner = cj
                            elif cj == '(':
                                depth += 1
                            elif cj == ')':
                                depth -= 1
                                if depth == 0:
                                    return i, j + 1, fn_name, expr[m.end():j]
                        return None
            i += 1
        return None

    def _resolve_target_sheet(self, sheet_name: Optional[str], current_sheet: CalcSheet) -> CalcSheet:
        """Resolves an optional explicit sheet reference, raising _SheetRefError if missing."""
        if not sheet_name:
            return current_sheet
        if sheet_name not in self.sheets:
            raise _SheetRefError(f"Unknown sheet: {sheet_name}")
        return self.sheets[sheet_name]

    @staticmethod
    def _to_finite_int(val: Any) -> int:
        """Converts a numeric spreadsheet argument to int, rejecting booleans and non-finite floats."""
        if isinstance(val, bool) or val is None:
            raise ValueError("Expected finite numeric integer")
        if isinstance(val, int):
            return val
        fv = float(val)
        if not math.isfinite(fv):
            raise OverflowError("Non-finite float cannot be converted to int")
        return int(fv)

    def _replace_cell_refs_in_expr(self, expr: str, current_sheet: CalcSheet) -> Tuple[str, Optional[str]]:
        """Replaces cell references outside quotes with numeric parenthesized values."""
        out: List[str] = []
        in_quote: Optional[str] = None
        i = 0
        n = len(expr)
        while i < n:
            ch = expr[i]
            if in_quote is not None:
                out.append(ch)
                if ch == in_quote:
                    in_quote = None
                i += 1
                continue
            if ch in ('"', "'"):
                in_quote = ch
                out.append(ch)
                i += 1
                continue
            m = self._CELL_IN_EXPR_RE.match(expr, i)
            if m and (i == 0 or not (expr[i - 1].isalnum() or expr[i - 1] == "_")):
                try:
                    tgt_sheet = self._resolve_target_sheet(m.group(1), current_sheet)
                except _SheetRefError:
                    return "", "#REF!"
                c_i = col_to_index(m.group(2))
                r_i = int(m.group(3)) - 1
                v = tgt_sheet.get_value(r_i, c_i)
                # Propagate upstream error/cycle markers instead of coercing them to 0.0.
                if isinstance(v, str) and v in _EXCEL_ERROR_CODES:
                    return "", v
                # Exclude bool explicitly because Python's bool subclasses int;
                # wrap numeric literals in parens so unary minus on negative cells stays valid.
                if v is None or isinstance(v, bool):
                    out.append("(0.0)")
                else:
                    try:
                        fv = float(v)
                        if not math.isfinite(fv):
                            return "", "#NUM!"
                        out.append(f"({fv})")
                    except (ValueError, TypeError):
                        out.append("(0.0)")
                i = m.end()
                continue
            out.append(ch)
            i += 1
        return "".join(out), None

    def evaluate_formula(self, formula_str: str, current_sheet: Optional[CalcSheet] = None) -> Any:
        """Parses and computes formula expressions safely via a bounded AST evaluator."""
        depth = getattr(self, "_eval_depth", 0) + 1
        if depth > MAX_FORMULA_DEPTH:
            return "#ERROR!"
        self._eval_depth = depth
        try:
            return self._evaluate_formula_inner(formula_str, current_sheet)
        except _RangeLimitError:
            return "#RANGE!"
        except _SheetRefError:
            return "#REF!"
        except RecursionError:
            return "#ERROR!"
        finally:
            self._eval_depth = max(0, getattr(self, "_eval_depth", 1) - 1)

    def _evaluate_formula_inner(self, formula_str: str, current_sheet: Optional[CalcSheet] = None) -> Any:
        """Inner formula evaluator invoked under bounded recursion depth tracking."""
        current_sheet = current_sheet or self.get_sheet()
        s = formula_str.strip()
        if s.startswith("="):
            s = s[1:].strip()
        if s.startswith("@"):
            s = s[1:].strip()

        if not s:
            return ""

        # 1. Single quoted string literal (e.g., "High", "-", "2026-10-08")
        if self._is_single_quoted_literal(s):
            return s[1:-1]

        # 2. Single top-level function call: FUNC_NAME(args...)
        top_call = self._match_single_top_level_call(s)
        if top_call is not None:
            fn_name, args_str = top_call
            if fn_name.startswith("@"):
                fn_name = fn_name[1:]
            args = self._split_arguments(args_str)
            return self._call_function(fn_name, args, current_sheet)

        # 3. Single cell reference (supports $A$1, $A1, A$1, Sheet2!A1)
        cell_match = self._CELL_REF_FULL_RE.match(s)
        if cell_match:
            tgt_sheet = self._resolve_target_sheet(cell_match.group(1), current_sheet)
            c_idx = col_to_index(cell_match.group(2))
            r_idx = int(cell_match.group(3)) - 1
            return tgt_sheet.get_value(r_idx, c_idx)

        # 4. Compound / arithmetic expressions (inline function calls + cell refs + +, -, *, /)
        unquoted = self._strip_quoted_strings(s)
        # Reject exponentiation up front to block CPU/memory DoS formulas like =9**9**9.
        if "**" in unquoted:
            return "#ERROR!"

        has_inline_fn = self._find_next_inline_call(s) is not None
        has_arith_op = any(op in unquoted for op in ("+", "-", "*", "/"))
        if has_inline_fn or has_arith_op or s.startswith("("):
            expr = s
            # Iteratively reduce inline function calls with a hard cap (64) to prevent
            # runaway expansion on pathological nested formulas.
            for _ in range(64):
                call_info = self._find_next_inline_call(expr)
                if call_info is None:
                    break
                start_i, end_i, fn_name, args_str = call_info
                val = self._call_function(fn_name, self._split_arguments(args_str), current_sheet)
                if isinstance(val, str) and val in _EXCEL_ERROR_CODES:
                    return val
                if val is None or isinstance(val, bool):
                    num_str = "(0.0)"
                else:
                    try:
                        fv = float(val)
                        if not math.isfinite(fv):
                            return "#NUM!"
                        num_str = f"({fv})"
                    except (ValueError, TypeError):
                        return "#ERROR!"
                expr = expr[:start_i] + num_str + expr[end_i:]
            else:
                return "#ERROR!"

            expr, err = self._replace_cell_refs_in_expr(expr, current_sheet)
            if err is not None:
                return err

            try:
                return safe_eval_arithmetic(expr)
            except ZeroDivisionError:
                return "#DIV/0!"
            except (ValueError, OverflowError, SyntaxError):
                return "#ERROR!"

        # 5. Boolean & Numeric literals
        s_upper = s.upper()
        if s_upper == "TRUE":
            return True
        if s_upper == "FALSE":
            return False
        try:
            if "." in s:
                return float(s)
            return int(s)
        except ValueError:
            return s.strip('"\'')

    def _split_arguments(self, args_str: str) -> List[str]:
        """Splits function arguments respecting nested parentheses and quotes."""
        args = []
        cur = []
        paren_depth = 0
        in_quote = False

        for ch in args_str:
            if ch == '"':
                in_quote = not in_quote
                cur.append(ch)
            elif ch == '(' and not in_quote:
                paren_depth += 1
                cur.append(ch)
            elif ch == ')' and not in_quote:
                paren_depth -= 1
                cur.append(ch)
            elif ch == ',' and paren_depth == 0 and not in_quote:
                args.append("".join(cur).strip())
                cur = []
            else:
                cur.append(ch)
        if cur:
            args.append("".join(cur).strip())
        return args

    def _resolve_range(self, range_str: str, sheet: CalcSheet, preserve_none: bool = False) -> List[Any]:
        """Resolves range reference e.g., 'A1:B5' or '$A$1:$B$5' into list of cell values."""
        m = self._RANGE_REF_FULL_RE.match(range_str.strip())
        if not m:
            # Single cell or literal
            val = self.evaluate_formula(range_str, sheet)
            if preserve_none:
                return [val]
            return [val] if val is not None else []

        target_sheet = self._resolve_target_sheet(m.group(1), sheet)
        start_col = col_to_index(m.group(2))
        start_row = int(m.group(3)) - 1
        end_col = col_to_index(m.group(4))
        end_row = int(m.group(5)) - 1

        r1, r2 = min(start_row, end_row), max(start_row, end_row)
        c1, c2 = min(start_col, end_col), max(start_col, end_col)
        area = (r2 - r1 + 1) * (c2 - c1 + 1)

        if not preserve_none:
            # Sparse intersection against populated cell coordinates prevents O(rows * cols)
            # hangs on huge ranges like =SUM(A1:ZZ99999).
            if area <= len(target_sheet._grid) and area <= MAX_RANGE_CELLS:
                vals = []
                for r in range(r1, r2 + 1):
                    for c in range(c1, c2 + 1):
                        cell_val = target_sheet.get_value(r, c)
                        if cell_val is not None:
                            vals.append(cell_val)
                return vals
            matched = sorted(
                (r, c) for (r, c) in target_sheet._grid.keys()
                if r1 <= r <= r2 and c1 <= c <= c2
            )
            if len(matched) > MAX_RANGE_CELLS:
                raise _RangeLimitError(
                    f"Range {range_str!r} contains {len(matched)} populated cells (limit {MAX_RANGE_CELLS})"
                )
            vals = []
            for (r, c) in matched:
                cell_val = target_sheet.get_value(r, c)
                if cell_val is not None:
                    vals.append(cell_val)
            return vals

        # preserve_none=True requires dense positional alignment; cap area strictly.
        if area > MAX_RANGE_CELLS:
            raise _RangeLimitError(
                f"Dense range {range_str!r} requires {area} cells (limit {MAX_RANGE_CELLS})"
            )
        vals = []
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                vals.append(target_sheet.get_value(r, c))
        return vals

    def _resolve_range_2d(self, range_str: str, sheet: CalcSheet) -> List[List[Any]]:
        """Resolves a range reference ('A1:C5') or nested dynamic array formula into a 2D matrix."""
        cleaned = range_str.strip()
        m = self._RANGE_REF_FULL_RE.match(cleaned)
        if m:
            target_sheet = self._resolve_target_sheet(m.group(1), sheet)
            start_col = col_to_index(m.group(2))
            start_row = int(m.group(3)) - 1
            end_col = col_to_index(m.group(4))
            end_row = int(m.group(5)) - 1
            r1, r2 = min(start_row, end_row), max(start_row, end_row)
            c1, c2 = min(start_col, end_col), max(start_col, end_col)
            area = (r2 - r1 + 1) * (c2 - c1 + 1)
            if area > MAX_RANGE_CELLS:
                raise _RangeLimitError(
                    f"2D range {range_str!r} requires {area} cells (limit {MAX_RANGE_CELLS})"
                )
            matrix: List[List[Any]] = []
            for r in range(r1, r2 + 1):
                matrix.append([target_sheet.get_value(r, c) for c in range(c1, c2 + 1)])
            return matrix

        evaluated = self.evaluate_formula(cleaned, sheet)
        if isinstance(evaluated, SpillArray):
            return [list(r) for r in evaluated.rows_2d]
        if isinstance(evaluated, list):
            return self._normalize_to_2d(evaluated)
        return [[evaluated]]

    @staticmethod
    def _wrap_array_result(rows_2d: List[List[Any]]) -> SpillArray:
        """Wraps a 2D result into a SpillArray whose list view is 1D for vectors and 2D for tables."""
        if not rows_2d:
            return SpillArray([], [])
        n_rows = len(rows_2d)
        n_cols = len(rows_2d[0])
        if n_cols == 1:
            return SpillArray([row[0] for row in rows_2d], rows_2d)
        if n_rows == 1:
            return SpillArray(list(rows_2d[0]), rows_2d)
        return SpillArray([list(row) for row in rows_2d], rows_2d)

    _NUM_LITERAL_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")

    @classmethod
    def _try_parse_finite_float(cls, val: Any) -> Optional[float]:
        """Parses finite numeric values without raising on ordinary text."""
        if isinstance(val, bool) or val is None:
            return None
        if isinstance(val, (int, float)):
            fv = float(val)
            return fv if math.isfinite(fv) else None
        if isinstance(val, str):
            s = val.strip()
            if not s or not cls._NUM_LITERAL_RE.match(s):
                return None
            try:
                fv = float(s)
                return fv if math.isfinite(fv) else None
            except ValueError as exc:
                log_suppressed(_logger, f"Float parse failed for numeric-like token {s!r}", exc)
                return None
        return None

    @classmethod
    def _excel_sort_key(cls, val: Any) -> Tuple[int, Any]:
        """Excel-compatible sort key: numbers < text < booleans < errors < blanks."""
        if val is None or (isinstance(val, str) and val == ""):
            return (4, "")
        if isinstance(val, bool):
            return (2, 1 if val else 0)
        if isinstance(val, str) and val in _EXCEL_ERROR_CODES:
            return (3, val)
        num = cls._try_parse_finite_float(val)
        if num is not None:
            return (0, num)
        return (1, str(val).lower())

    @staticmethod
    def _values_equal(a: Any, b: Any) -> bool:
        """Excel-style equality (numeric match or case-insensitive trimmed text match)."""
        if a is None and b is None:
            return True
        if a is None or b is None:
            return (a is None and b == "") or (b is None and a == "")
        if isinstance(a, bool) or isinstance(b, bool):
            return bool(a) is bool(b) if (isinstance(a, bool) and isinstance(b, bool)) else False
        try:
            return float(a) == float(b)
        except (ValueError, TypeError):
            return str(a).strip().lower() == str(b).strip().lower()

    MAX_WILDCARD_PATTERN_LEN = 1_024

    class _LinearWildcardMatcher:
        """
        Strictly O(N * M) iterative two-pointer Excel wildcard matcher supporting
        ``*``, ``?``, and ``~*`` / ``~?`` / ``~~`` escapes with zero regex backtracking.
        """

        __slots__ = ("_tokens",)

        def __init__(self, pattern: str) -> None:
            raw = "" if pattern is None else str(pattern)
            if len(raw) > CalcWorkbook.MAX_WILDCARD_PATTERN_LEN:
                raise ValueError(
                    f"Wildcard pattern length ({len(raw)}) exceeds safety cap ({CalcWorkbook.MAX_WILDCARD_PATTERN_LEN})."
                )
            # Token kind: 0 = literal char (lowercased), 1 = '?', 2 = '*' (collapsed)
            tokens: List[Tuple[int, str]] = []
            i = 0
            n = len(raw)
            while i < n:
                ch = raw[i]
                if ch == "~" and i + 1 < n and raw[i + 1] in ("*", "?", "~"):
                    tokens.append((0, raw[i + 1].lower()))
                    i += 2
                elif ch == "*":
                    if not tokens or tokens[-1][0] != 2:
                        tokens.append((2, "*"))
                    i += 1
                elif ch == "?":
                    tokens.append((1, "?"))
                    i += 1
                else:
                    tokens.append((0, ch.lower()))
                    i += 1
            self._tokens = tokens

        def match(self, text: str) -> bool:
            s = ("" if text is None else str(text)).lower()
            tokens = self._tokens
            sn = len(s)
            pn = len(tokens)
            si = 0
            pi = 0
            star_pi = -1
            star_si = 0
            while si < sn:
                if pi < pn:
                    kind, ch = tokens[pi]
                    if kind == 2:
                        star_pi = pi
                        star_si = si
                        pi += 1
                        continue
                    if kind == 1 or ch == s[si]:
                        si += 1
                        pi += 1
                        continue
                if star_pi != -1:
                    star_si += 1
                    si = star_si
                    pi = star_pi + 1
                else:
                    return False
            while pi < pn and tokens[pi][0] == 2:
                pi += 1
            return pi == pn

        fullmatch = match
        __call__ = match

    @classmethod
    def _wildcard_to_regex(cls, pattern: str) -> "_LinearWildcardMatcher":
        """Returns a strictly O(N * M) non-backtracking Excel wildcard matcher (no regex ReDoS)."""
        return cls._LinearWildcardMatcher(pattern)

    @classmethod
    def _has_wildcard(cls, text: str) -> bool:
        i = 0
        n = len(text)
        while i < n:
            if text[i] == "~" and i + 1 < n and text[i + 1] in ("*", "?", "~"):
                return True
            if text[i] in ("*", "?"):
                return True
            i += 1
        return False

    def _split_top_level_op(self, expr: str, op_char: str) -> List[str]:
        """Splits an expression on top-level operator `op_char` outside quotes and parentheses."""
        parts: List[str] = []
        cur: List[str] = []
        depth = 0
        in_quote: Optional[str] = None
        for ch in expr:
            if in_quote is not None:
                cur.append(ch)
                if ch == in_quote:
                    in_quote = None
            elif ch in ('"', "'"):
                in_quote = ch
                cur.append(ch)
            elif ch == "(":
                depth += 1
                cur.append(ch)
            elif ch == ")":
                depth = max(0, depth - 1)
                cur.append(ch)
            elif ch == op_char and depth == 0:
                parts.append("".join(cur).strip())
                cur = []
            else:
                cur.append(ch)
        if cur:
            parts.append("".join(cur).strip())
        return parts

    def _find_top_level_comparison(self, expr: str) -> Optional[Tuple[str, str, str]]:
        """Splits a comparison expression at depth 0 outside quotes into (lhs, op, rhs)."""
        ops = (">=", "<=", "<>", "!=", ">", "<", "=")
        depth = 0
        in_quote: Optional[str] = None
        i = 0
        n = len(expr)
        while i < n:
            ch = expr[i]
            if in_quote is not None:
                if ch == in_quote:
                    in_quote = None
                i += 1
                continue
            if ch in ('"', "'"):
                in_quote = ch
                i += 1
                continue
            if ch == "(":
                depth += 1
                i += 1
                continue
            if ch == ")":
                depth = max(0, depth - 1)
                i += 1
                continue
            if depth == 0:
                for op in ops:
                    if expr.startswith(op, i):
                        return expr[:i].strip(), op, expr[i + len(op):].strip()
            i += 1
        return None

    def _eval_array_condition(self, expr: str, sheet: CalcSheet) -> List[bool]:
        """
        Safely evaluates Excel FILTER include expressions (no eval()) including:
        - Range comparisons: B1:B10>10, A1:A10="Bio", A1:A10<>"foo", B1:B10>=D1
        - Compound AND/OR masks: (A1:A10="North")*(B1:B10>10), (A1:A10="A")+(A1:A10="B")
        - Direct boolean / numeric ranges: D1:D10
        """
        s = expr.strip()
        while s.startswith("(") and s.endswith(")"):
            # Strip outer balanced parentheses only if they enclose the whole expression
            depth = 0
            in_q: Optional[str] = None
            encloses = True
            for idx, ch in enumerate(s):
                if in_q is not None:
                    if ch == in_q:
                        in_q = None
                elif ch in ('"', "'"):
                    in_q = ch
                elif ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0 and idx < len(s) - 1:
                        encloses = False
                        break
            if encloses:
                s = s[1:-1].strip()
            else:
                break

        # Compound OR via '+'
        or_parts = self._split_top_level_op(s, "+")
        if len(or_parts) > 1:
            masks = [self._eval_array_condition(p, sheet) for p in or_parts]
            length = max((len(m) for m in masks), default=0)
            return [any((m[i] if i < len(m) else False) for m in masks) for i in range(length)]

        # Compound AND via '*'
        and_parts = self._split_top_level_op(s, "*")
        if len(and_parts) > 1:
            masks = [self._eval_array_condition(p, sheet) for p in and_parts]
            length = min((len(m) for m in masks), default=0)
            return [all(m[i] for m in masks) for i in range(length)]

        cmp_parts = self._find_top_level_comparison(s)
        if cmp_parts is not None:
            lhs_s, op, rhs_s = cmp_parts
            lhs_is_range = self._RANGE_REF_FULL_RE.match(lhs_s) is not None
            rhs_is_range = self._RANGE_REF_FULL_RE.match(rhs_s) is not None
            lhs_vals = self._resolve_range(lhs_s, sheet, preserve_none=True) if lhs_is_range else [self.evaluate_formula(lhs_s, sheet)]
            rhs_vals = self._resolve_range(rhs_s, sheet, preserve_none=True) if rhs_is_range else [self.evaluate_formula(rhs_s, sheet)]
            n = max(len(lhs_vals), len(rhs_vals))
            out_mask: List[bool] = []
            for i in range(n):
                lv = lhs_vals[i] if i < len(lhs_vals) else lhs_vals[0]
                rv = rhs_vals[i] if i < len(rhs_vals) else rhs_vals[0]
                crit_str = f"{op}{rv}" if rv is not None else op
                out_mask.append(self._matches_criteria(lv, crit_str))
            return out_mask

        raw_vals = self._resolve_range(s, sheet, preserve_none=True)
        mask: List[bool] = []
        for v in raw_vals:
            if isinstance(v, bool):
                mask.append(v)
            elif v is None or v == "":
                mask.append(False)
            elif isinstance(v, str):
                u = v.strip().upper()
                if u == "TRUE":
                    mask.append(True)
                elif u == "FALSE":
                    mask.append(False)
                else:
                    try:
                        mask.append(float(u) != 0.0)
                    except ValueError:
                        mask.append(False)
            else:
                try:
                    mask.append(float(v) != 0.0)
                except (ValueError, TypeError):
                    mask.append(bool(v))
        return mask

    def _call_function(self, fn: str, args: List[str], sheet: CalcSheet) -> Any:
        """Executes one of 40+ spreadsheet functions with Excel error-code trapping."""
        try:
            return self._call_function_inner(fn, args, sheet)
        except _RangeLimitError as exc:
            log_suppressed(_logger, f"CalcWorkbook {fn}() range limit exceeded", exc)
            return "#RANGE!"
        except _SheetRefError as exc:
            log_suppressed(_logger, f"CalcWorkbook {fn}() invalid sheet reference", exc)
            return "#REF!"
        except ZeroDivisionError as exc:
            log_suppressed(_logger, f"CalcWorkbook {fn}() division by zero", exc)
            return "#DIV/0!"
        except (OverflowError, InvalidOperation) as exc:
            log_suppressed(_logger, f"CalcWorkbook {fn}() numeric overflow/invalid op", exc)
            return "#NUM!"
        except ValueError as exc:
            log_suppressed(_logger, f"CalcWorkbook {fn}() domain/value error", exc)
            msg = str(exc).lower()
            if any(k in msg for k in ("domain", "range", "negative", "positive", "overflow", "finite", "exponent")):
                return "#NUM!"
            return "#VALUE!"
        except (TypeError, IndexError) as exc:
            log_suppressed(_logger, f"CalcWorkbook {fn}() argument/type error", exc)
            return "#VALUE!"

    def _call_function_inner(self, fn: str, args: List[str], sheet: CalcSheet) -> Any:
        """Inner dispatcher for 40+ spreadsheet functions."""
        # 1. Math & Aggregation
        if fn in ("SUM", "AVERAGE", "MIN", "MAX", "MEDIAN", "STDEV", "VAR"):
            flat_vals = []
            for a in args:
                if ":" in a:
                    flat_vals.extend(self._resolve_range(a, sheet))
                else:
                    v = self.evaluate_formula(a, sheet)
                    if isinstance(v, list):
                        flat_vals.extend(v)
                    elif v is not None:
                        flat_vals.append(v)
            num_vals = []
            for v in flat_vals:
                if isinstance(v, bool):
                    continue
                try:
                    fv = float(v)
                    if math.isfinite(fv):
                        num_vals.append(fv)
                except (ValueError, TypeError) as exc:
                    log_suppressed(_logger, f"Ignoring non-numeric value in {fn}()", exc)

            if not num_vals:
                return 0.0

            if fn == "SUM": return sum(num_vals)
            if fn == "AVERAGE": return sum(num_vals) / len(num_vals)
            if fn == "MIN": return min(num_vals)
            if fn == "MAX": return max(num_vals)
            if fn == "MEDIAN":
                s = sorted(num_vals)
                n = len(s)
                return s[n // 2] if n % 2 == 1 else (s[n // 2 - 1] + s[n // 2]) / 2.0
            if fn in ("STDEV", "VAR"):
                if len(num_vals) < 2: return 0.0
                mean = sum(num_vals) / len(num_vals)
                variance = sum((x - mean) ** 2 for x in num_vals) / (len(num_vals) - 1)
                return math.sqrt(variance) if fn == "STDEV" else variance

        if fn == "COUNT":
            cnt = 0
            for a in args:
                vals = self._resolve_range(a, sheet) if ":" in a else [self.evaluate_formula(a, sheet)]
                for v in vals:
                    if isinstance(v, bool):
                        continue
                    try:
                        fv = float(v)
                        if math.isfinite(fv):
                            cnt += 1
                    except (ValueError, TypeError) as exc:
                        log_suppressed(_logger, "Ignoring non-numeric value in COUNT()", exc)
            return cnt

        if fn == "COUNTA":
            cnt = 0
            for a in args:
                vals = self._resolve_range(a, sheet) if ":" in a else [self.evaluate_formula(a, sheet)]
                cnt += len([v for v in vals if v is not None and str(v).strip() != ""])
            return cnt

        # 2. Conditionals & Logic
        if fn == "IF":
            cond_res = self._eval_condition(args[0], sheet)
            if cond_res:
                return self.evaluate_formula(args[1], sheet) if len(args) > 1 else True
            else:
                return self.evaluate_formula(args[2], sheet) if len(args) > 2 else False

        if fn == "AND":
            return all(bool(self._eval_condition(a, sheet)) for a in args)

        if fn == "OR":
            return any(bool(self._eval_condition(a, sheet)) for a in args)

        if fn == "NOT":
            return not bool(self._eval_condition(args[0], sheet))

        if fn == "IFERROR":
            if len(args) < 2:
                return "#VALUE!"
            try:
                primary = self.evaluate_formula(args[0], sheet)
            except Exception as exc:
                log_suppressed(_logger, "CalcWorkbook IFERROR trapped primary exception", exc)
                return self.evaluate_formula(args[1], sheet)
            if isinstance(primary, str) and primary in _EXCEL_ERROR_CODES:
                return self.evaluate_formula(args[1], sheet)
            return primary

        if fn == "COUNTIF":
            range_vals = self._resolve_range(args[0], sheet, preserve_none=True)
            crit = self.evaluate_formula(args[1], sheet)
            cnt = 0
            for v in range_vals:
                if v is not None and self._matches_criteria(v, crit):
                    cnt += 1
            return cnt

        if fn == "COUNTIFS":
            if len(args) < 2 or len(args) % 2 != 0:
                return "#VALUE!"
            pairs = [
                (
                    self._resolve_range(args[i], sheet, preserve_none=True),
                    self.evaluate_formula(args[i + 1], sheet),
                )
                for i in range(0, len(args), 2)
            ]
            row_len = len(pairs[0][0])
            if any(len(r_vals) != row_len for r_vals, _ in pairs):
                return "#VALUE!"
            cnt = 0
            for idx in range(row_len):
                if all(self._matches_criteria(r_vals[idx], crit) for r_vals, crit in pairs):
                    cnt += 1
            return cnt

        if fn == "SUMIF":
            range_vals = self._resolve_range(args[0], sheet, preserve_none=True)
            crit = self.evaluate_formula(args[1], sheet)
            sum_vals = self._resolve_range(args[2], sheet, preserve_none=True) if len(args) > 2 else range_vals
            total = 0.0
            for idx, v in enumerate(range_vals):
                if v is not None and self._matches_criteria(v, crit):
                    target_v = sum_vals[idx] if idx < len(sum_vals) else None
                    if target_v is not None and not isinstance(target_v, bool):
                        try:
                            total += float(target_v)
                        except (ValueError, TypeError) as exc:
                            log_suppressed(_logger, "Ignoring non-numeric target in SUMIF()", exc)
            return total

        if fn in ("SUMIFS", "AVERAGEIFS"):
            if len(args) < 3 or (len(args) - 1) % 2 != 0:
                return "#VALUE!"
            target_vals = self._resolve_range(args[0], sheet, preserve_none=True)
            pairs = [
                (
                    self._resolve_range(args[i], sheet, preserve_none=True),
                    self.evaluate_formula(args[i + 1], sheet),
                )
                for i in range(1, len(args), 2)
            ]
            row_len = len(target_vals)
            if any(len(r_vals) != row_len for r_vals, _ in pairs):
                return "#VALUE!"
            matched_nums: List[float] = []
            for idx in range(row_len):
                if all(self._matches_criteria(r_vals[idx], crit) for r_vals, crit in pairs):
                    tv = target_vals[idx]
                    if tv is not None and not isinstance(tv, bool):
                        try:
                            matched_nums.append(float(tv))
                        except (ValueError, TypeError) as exc:
                            log_suppressed(_logger, f"Ignoring non-numeric target in {fn}()", exc)
            if fn == "SUMIFS":
                return sum(matched_nums)
            if not matched_nums:
                return "#DIV/0!"
            return sum(matched_nums) / len(matched_nums)

        # 3. Lookups & Dynamic Arrays
        if fn == "VLOOKUP":
            lookup_val = self.evaluate_formula(args[0], sheet)
            table_range = args[1]
            col_num_1based = self._to_finite_int(self.evaluate_formula(args[2], sheet))
            if col_num_1based < 1:
                return "#VALUE!"
            col_offset = col_num_1based - 1
            m = self._RANGE_REF_FULL_RE.match(table_range.strip())
            if not m:
                return None
            tgt_sheet = self._resolve_target_sheet(m.group(1), sheet)
            c1 = col_to_index(m.group(2))
            r1 = int(m.group(3)) - 1
            c2 = col_to_index(m.group(4))
            r2 = int(m.group(5)) - 1
            c_lo, c_hi = min(c1, c2), max(c1, c2)
            r_lo, r_hi = min(r1, r2), max(r1, r2)
            if c_lo + col_offset > c_hi:
                return "#REF!"
            # Intersect against populated keys in the lookup column to avoid dense scans.
            row_span = r_hi - r_lo + 1
            if row_span <= len(tgt_sheet._grid) and row_span <= MAX_RANGE_CELLS:
                candidate_rows = range(r_lo, r_hi + 1)
            else:
                candidate_rows = sorted(
                    r for (r, c) in tgt_sheet._grid.keys()
                    if c == c_lo and r_lo <= r <= r_hi
                )
                if len(candidate_rows) > MAX_RANGE_CELLS:
                    raise _RangeLimitError("VLOOKUP lookup column exceeds MAX_RANGE_CELLS")
            for r in candidate_rows:
                first_val = tgt_sheet.get_value(r, c_lo)
                if first_val is not None and self._values_equal(first_val, lookup_val):
                    return tgt_sheet.get_value(r, c_lo + col_offset)
            return None

        if fn == "XLOOKUP":
            if len(args) < 3:
                return "#VALUE!"
            lookup_val = self.evaluate_formula(args[0], sheet)
            lookup_2d = self._resolve_range_2d(args[1], sheet)
            return_2d = self._resolve_range_2d(args[2], sheet)
            has_default = len(args) > 3 and args[3].strip() != ""
            default_val = self.evaluate_formula(args[3], sheet) if has_default else "#N/A"
            match_mode = self._to_finite_int(self.evaluate_formula(args[4], sheet)) if len(args) > 4 and args[4].strip() != "" else 0
            search_mode = self._to_finite_int(self.evaluate_formula(args[5], sheet)) if len(args) > 5 and args[5].strip() != "" else 1

            # Determine orientation: horizontal (1 row x N cols) vs vertical (N rows x 1 col)
            horizontal = len(lookup_2d) == 1 and len(lookup_2d[0]) > 1
            lookup_vec = list(lookup_2d[0]) if horizontal else [row[0] for row in lookup_2d]
            if horizontal:
                return_slices = [[row[c] for row in return_2d] for c in range(len(return_2d[0]))] if return_2d else []
            else:
                return_slices = [list(row) for row in return_2d]

            indices = list(range(len(lookup_vec)))
            if search_mode == -1:
                indices.reverse()

            matched_idx: Optional[int] = None
            if match_mode == 0:
                for idx in indices:
                    if self._values_equal(lookup_vec[idx], lookup_val):
                        matched_idx = idx
                        break
            elif match_mode == 2:
                pat = self._wildcard_to_regex(str(lookup_val or ""))
                for idx in indices:
                    v = lookup_vec[idx]
                    if v is not None and pat.match(str(v)):
                        matched_idx = idx
                        break
            elif match_mode in (-1, 1):
                # Exact match first, otherwise next smaller (-1) or next larger (1)
                for idx in indices:
                    if self._values_equal(lookup_vec[idx], lookup_val):
                        matched_idx = idx
                        break
                if matched_idx is None:
                    best_key = None
                    target_key = self._excel_sort_key(lookup_val)
                    for idx in indices:
                        v = lookup_vec[idx]
                        if v is None:
                            continue
                        vk = self._excel_sort_key(v)
                        if vk[0] != target_key[0]:
                            continue
                        if match_mode == -1 and vk[1] <= target_key[1]:
                            if best_key is None or vk[1] > best_key:
                                best_key = vk[1]
                                matched_idx = idx
                        elif match_mode == 1 and vk[1] >= target_key[1]:
                            if best_key is None or vk[1] < best_key:
                                best_key = vk[1]
                                matched_idx = idx
            else:
                return "#VALUE!"

            if matched_idx is None or matched_idx >= len(return_slices):
                return default_val
            ret_slice = return_slices[matched_idx]
            if len(ret_slice) == 1:
                return ret_slice[0]
            return self._wrap_array_result([ret_slice] if not horizontal else [[v] for v in ret_slice])

        if fn == "INDEX":
            if len(args) < 2:
                return "#VALUE!"
            mat = self._resolve_range_2d(args[0], sheet)
            if not mat:
                return "#REF!"
            row_num = self._to_finite_int(self.evaluate_formula(args[1], sheet))
            col_num = self._to_finite_int(self.evaluate_formula(args[2], sheet)) if len(args) > 2 and args[2].strip() != "" else 1
            n_rows = len(mat)
            n_cols = len(mat[0])
            # Single-row vector convenience: INDEX(A1:E1, 3) selects column 3
            if len(args) == 2 and n_rows == 1 and n_cols > 1 and 1 <= row_num <= n_cols:
                return mat[0][row_num - 1]
            if row_num < 0 or col_num < 0 or row_num > n_rows or col_num > n_cols:
                return "#REF!"
            if row_num == 0 and col_num == 0:
                return self._wrap_array_result(mat)
            if row_num == 0:
                return self._wrap_array_result([[row[col_num - 1]] for row in mat])
            if col_num == 0:
                return self._wrap_array_result([list(mat[row_num - 1])])
            return mat[row_num - 1][col_num - 1]

        if fn == "MATCH":
            if len(args) < 2:
                return "#VALUE!"
            lookup_val = self.evaluate_formula(args[0], sheet)
            arr = self._resolve_range(args[1], sheet, preserve_none=True)
            match_type = self._to_finite_int(self.evaluate_formula(args[2], sheet)) if len(args) > 2 and args[2].strip() != "" else 0
            if match_type == 0:
                use_wc = isinstance(lookup_val, str) and self._has_wildcard(lookup_val)
                pat = self._wildcard_to_regex(lookup_val) if use_wc else None
                for idx, v in enumerate(arr):
                    if v is None:
                        continue
                    if pat is not None:
                        if pat.match(str(v)):
                            return idx + 1
                    elif self._values_equal(v, lookup_val):
                        return idx + 1
                return "#N/A"
            target_key = self._excel_sort_key(lookup_val)
            best_idx: Optional[int] = None
            if match_type == 1:
                # Largest value <= lookup_val (ascending order)
                for idx, v in enumerate(arr):
                    if v is None:
                        continue
                    vk = self._excel_sort_key(v)
                    if vk[0] == target_key[0] and vk[1] <= target_key[1]:
                        best_idx = idx + 1
                    elif vk[0] == target_key[0] and vk[1] > target_key[1]:
                        break
                return best_idx if best_idx is not None else "#N/A"
            if match_type == -1:
                # Smallest value >= lookup_val (descending order)
                for idx, v in enumerate(arr):
                    if v is None:
                        continue
                    vk = self._excel_sort_key(v)
                    if vk[0] == target_key[0] and vk[1] >= target_key[1]:
                        best_idx = idx + 1
                    elif vk[0] == target_key[0] and vk[1] < target_key[1]:
                        break
                return best_idx if best_idx is not None else "#N/A"
            return "#VALUE!"

        if fn == "UNIQUE":
            if not args:
                return "#VALUE!"
            mat = self._resolve_range_2d(args[0], sheet)
            by_col = bool(self.evaluate_formula(args[1], sheet)) if len(args) > 1 and args[1].strip() != "" else False
            exactly_once = bool(self.evaluate_formula(args[2], sheet)) if len(args) > 2 and args[2].strip() != "" else False
            if not mat or not mat[0]:
                return "#CALC!"

            def _row_key(seq: List[Any]) -> Tuple[Any, ...]:
                norm = []
                for item in seq:
                    if isinstance(item, str):
                        norm.append(("s", item.strip().lower()))
                    elif isinstance(item, bool):
                        norm.append(("b", item))
                    elif item is None:
                        norm.append(("n", None))
                    else:
                        try:
                            norm.append(("f", float(item)))
                        except (ValueError, TypeError):
                            norm.append(("s", str(item).strip().lower()))
                return tuple(norm)

            if by_col:
                n_cols = len(mat[0])
                cols = [[row[c] for row in mat] for c in range(n_cols)]
                keys = [_row_key(col) for col in cols]
                counts: Dict[Tuple[Any, ...], int] = {}
                for k in keys:
                    counts[k] = counts.get(k, 0) + 1
                seen: Set[Tuple[Any, ...]] = set()
                kept_cols: List[List[Any]] = []
                for col, k in zip(cols, keys):
                    if exactly_once and counts[k] != 1:
                        continue
                    if k not in seen:
                        seen.add(k)
                        kept_cols.append(col)
                if not kept_cols:
                    return "#CALC!"
                out_2d = [[kept_cols[c][r] for c in range(len(kept_cols))] for r in range(len(mat))]
                return self._wrap_array_result(out_2d)

            keys = [_row_key(row) for row in mat]
            counts = {}
            for k in keys:
                counts[k] = counts.get(k, 0) + 1
            seen = set()
            kept_rows: List[List[Any]] = []
            for row, k in zip(mat, keys):
                if exactly_once and counts[k] != 1:
                    continue
                if k not in seen:
                    seen.add(k)
                    kept_rows.append(list(row))
            if not kept_rows:
                return "#CALC!"
            return self._wrap_array_result(kept_rows)

        if fn == "SORT":
            if not args:
                return "#VALUE!"
            mat = self._resolve_range_2d(args[0], sheet)
            if not mat or not mat[0]:
                return "#CALC!"
            sort_index = self._to_finite_int(self.evaluate_formula(args[1], sheet)) if len(args) > 1 and args[1].strip() != "" else 1
            sort_order = self._to_finite_int(self.evaluate_formula(args[2], sheet)) if len(args) > 2 and args[2].strip() != "" else 1
            by_col = bool(self.evaluate_formula(args[3], sheet)) if len(args) > 3 and args[3].strip() != "" else False
            if sort_order not in (1, -1):
                return "#VALUE!"
            reverse = sort_order == -1

            if by_col:
                if sort_index < 1 or sort_index > len(mat):
                    return "#VALUE!"
                n_cols = len(mat[0])
                col_indices = list(range(n_cols))
                if reverse:
                    non_blank = [c for c in col_indices if mat[sort_index - 1][c] not in (None, "")]
                    blanks = [c for c in col_indices if mat[sort_index - 1][c] in (None, "")]
                    non_blank.sort(key=lambda c: self._excel_sort_key(mat[sort_index - 1][c]), reverse=True)
                    ordered = non_blank + blanks
                else:
                    ordered = sorted(col_indices, key=lambda c: self._excel_sort_key(mat[sort_index - 1][c]))
                out_2d = [[row[c] for c in ordered] for row in mat]
                return self._wrap_array_result(out_2d)

            if sort_index < 1 or sort_index > len(mat[0]):
                return "#VALUE!"
            idx0 = sort_index - 1
            if reverse:
                non_blank_rows = [list(r) for r in mat if r[idx0] not in (None, "")]
                blank_rows = [list(r) for r in mat if r[idx0] in (None, "")]
                non_blank_rows.sort(key=lambda r: self._excel_sort_key(r[idx0]), reverse=True)
                sorted_rows = non_blank_rows + blank_rows
            else:
                sorted_rows = sorted((list(r) for r in mat), key=lambda r: self._excel_sort_key(r[idx0]))
            return self._wrap_array_result(sorted_rows)

        if fn == "FILTER":
            if len(args) < 2:
                return "#VALUE!"
            mat = self._resolve_range_2d(args[0], sheet)
            if not mat or not mat[0]:
                return self.evaluate_formula(args[2], sheet) if len(args) > 2 else "#CALC!"
            mask = self._eval_array_condition(args[1], sheet)
            horizontal = len(mat) == 1 and len(mat[0]) > 1 and len(mask) == len(mat[0])
            if horizontal:
                kept_cols = [c for c, flag in enumerate(mask) if flag]
                if not kept_cols:
                    return self.evaluate_formula(args[2], sheet) if len(args) > 2 else "#CALC!"
                return self._wrap_array_result([[mat[0][c] for c in kept_cols]])

            if len(mask) != len(mat):
                return "#VALUE!"
            kept_rows = [list(row) for row, flag in zip(mat, mask) if flag]
            if not kept_rows:
                return self.evaluate_formula(args[2], sheet) if len(args) > 2 else "#CALC!"
            return self._wrap_array_result(kept_rows)

        # 4. Text Functions
        if fn == "CONCATENATE":
            parts = [str(self.evaluate_formula(a, sheet)) for a in args]
            return "".join(parts)
        if fn == "UPPER": return str(self.evaluate_formula(args[0], sheet)).upper()
        if fn == "LOWER": return str(self.evaluate_formula(args[0], sheet)).lower()
        if fn == "LEN": return len(str(self.evaluate_formula(args[0], sheet)))
        if fn == "TRIM": return str(self.evaluate_formula(args[0], sheet)).strip()
        if fn == "LEFT":
            txt = str(self.evaluate_formula(args[0], sheet))
            n = self._to_finite_int(self.evaluate_formula(args[1], sheet)) if len(args) > 1 else 1
            if n < 0:
                return "#VALUE!"
            return txt[:n]
        if fn == "RIGHT":
            txt = str(self.evaluate_formula(args[0], sheet))
            n = self._to_finite_int(self.evaluate_formula(args[1], sheet)) if len(args) > 1 else 1
            if n < 0:
                return "#VALUE!"
            return txt[-n:] if n > 0 else ""
        if fn == "MID":
            txt = str(self.evaluate_formula(args[0], sheet))
            start = self._to_finite_int(self.evaluate_formula(args[1], sheet)) - 1
            length = self._to_finite_int(self.evaluate_formula(args[2], sheet))
            if start < 0 or length < 0:
                return "#VALUE!"
            return txt[start:start + length]

        # 5. Numeric & Financial
        if fn == "ROUND":
            val = float(self.evaluate_formula(args[0], sheet))
            if not math.isfinite(val):
                return "#NUM!"
            digits = self._to_finite_int(self.evaluate_formula(args[1], sheet)) if len(args) > 1 else 0
            digits = max(-300, min(300, digits))
            return round(val, digits)
        if fn == "ROUNDUP":
            val = float(self.evaluate_formula(args[0], sheet))
            if not math.isfinite(val):
                return "#NUM!"
            digits = self._to_finite_int(self.evaluate_formula(args[1], sheet)) if len(args) > 1 else 0
            digits = max(-300, min(300, digits))
            # Use Decimal ROUND_UP (away from zero) rather than math.ceil so negative
            # numbers follow Excel semantics (e.g. ROUNDUP(-3.1, 0) == -4) without float drift.
            d_val = Decimal(str(val))
            if digits >= 0:
                quant = Decimal("1") if digits == 0 else Decimal(10) ** (-digits)
                res = float(d_val.quantize(quant, rounding=ROUND_UP))
            else:
                scale = Decimal(10) ** (-digits)
                res = float((d_val / scale).quantize(Decimal("1"), rounding=ROUND_UP) * scale)
            return res if math.isfinite(res) else "#NUM!"
        if fn == "ROUNDDOWN":
            val = float(self.evaluate_formula(args[0], sheet))
            if not math.isfinite(val):
                return "#NUM!"
            digits = self._to_finite_int(self.evaluate_formula(args[1], sheet)) if len(args) > 1 else 0
            digits = max(-300, min(300, digits))
            # Use Decimal ROUND_DOWN (toward zero) rather than math.floor so negative
            # numbers truncate toward zero (e.g. ROUNDDOWN(-3.9, 0) == -3).
            d_val = Decimal(str(val))
            if digits >= 0:
                quant = Decimal("1") if digits == 0 else Decimal(10) ** (-digits)
                res = float(d_val.quantize(quant, rounding=ROUND_DOWN))
            else:
                scale = Decimal(10) ** (-digits)
                res = float((d_val / scale).quantize(Decimal("1"), rounding=ROUND_DOWN) * scale)
            return res if math.isfinite(res) else "#NUM!"
        if fn == "ABS": return abs(float(self.evaluate_formula(args[0], sheet)))
        if fn == "SQRT":
            val = float(self.evaluate_formula(args[0], sheet))
            if val < 0.0:
                return "#NUM!"
            return math.sqrt(val)
        if fn == "POWER":
            base = float(self.evaluate_formula(args[0], sheet))
            exp = float(self.evaluate_formula(args[1], sheet))
            if not (math.isfinite(base) and math.isfinite(exp)):
                return "#NUM!"
            # Enforce exponent DoS & IEEE-754 overflow cap matching safe_eval_arithmetic.
            if abs(exp) > _MAX_POWER_EXPONENT:
                return "#NUM!"
            if base == 0.0:
                if exp < 0.0:
                    return "#DIV/0!"
                if exp == 0.0:
                    return "#NUM!"
                return 0.0
            if base < 0.0 and not exp.is_integer():
                return "#NUM!"
            abs_base = abs(base)
            if abs_base > 1.0 and exp > 0.0 and (exp * math.log10(abs_base)) > _MAX_POWER_LOG10:
                return "#NUM!"
            if 0.0 < abs_base < 1.0 and exp < 0.0 and (abs(exp) * abs(math.log10(abs_base))) > _MAX_POWER_LOG10:
                return "#NUM!"
            res = math.pow(abs_base, exp)
            if base < 0.0 and int(exp) % 2 != 0:
                res = -res
            return res if math.isfinite(res) else "#NUM!"
        if fn == "EXP":
            val = float(self.evaluate_formula(args[0], sheet))
            if not math.isfinite(val) or val > 709.0:
                return "#NUM!"
            return math.exp(val)
        if fn == "LN":
            val = float(self.evaluate_formula(args[0], sheet))
            if val <= 0.0:
                return "#NUM!"
            return math.log(val)
        if fn == "LOG10":
            val = float(self.evaluate_formula(args[0], sheet))
            if val <= 0.0:
                return "#NUM!"
            return math.log10(val)
        if fn == "MOD":
            n = float(self.evaluate_formula(args[0], sheet))
            d = float(self.evaluate_formula(args[1], sheet))
            if d == 0.0:
                return "#DIV/0!"
            return n % d

        if fn == "PMT":
            rate = float(self.evaluate_formula(args[0], sheet))
            nper = float(self.evaluate_formula(args[1], sheet))
            pv = float(self.evaluate_formula(args[2], sheet))
            if nper == 0.0:
                return "#DIV/0!" if rate == 0.0 else "#NUM!"
            if nper < 0.0 or rate <= -1.0 or abs(nper) > _MAX_POWER_EXPONENT:
                return "#NUM!"
            if rate == 0.0:
                return -pv / nper
            factor = (1.0 + rate) ** nper
            if not math.isfinite(factor) or factor == 1.0:
                return "#NUM!"
            return -(pv * rate * factor) / (factor - 1.0)

        if fn == "NPV":
            rate = float(self.evaluate_formula(args[0], sheet))
            if rate == -1.0:
                return "#DIV/0!"
            if rate < -1.0:
                return "#NUM!"
            cf_vals = []
            for a in args[1:]:
                if ":" in a: cf_vals.extend(self._resolve_range(a, sheet))
                else: cf_vals.append(self.evaluate_formula(a, sheet))
            npv = 0.0
            for t, cf in enumerate(cf_vals, 1):
                try:
                    npv += float(cf) / ((1 + rate) ** t)
                except (ValueError, TypeError) as exc:
                    log_suppressed(_logger, "Ignoring non-numeric cashflow in NPV()", exc)
            return npv

        if fn == "IRR":
            cf_vals = []
            for a in args:
                if ":" in a: cf_vals.extend(self._resolve_range(a, sheet))
                else: cf_vals.append(self.evaluate_formula(a, sheet))
            cfs = []
            for c in cf_vals:
                if isinstance(c, bool):
                    continue
                fv = float(c)
                if math.isfinite(fv):
                    cfs.append(fv)
            if len(cfs) < 2 or not (any(c > 0 for c in cfs) and any(c < 0 for c in cfs)):
                return "#NUM!"
            rate = 0.1
            for _ in range(100):
                if rate <= -1.0 or not math.isfinite(rate):
                    return "#NUM!"
                npv = sum(cf / ((1 + rate) ** t) for t, cf in enumerate(cfs))
                d_npv = sum(-t * cf / ((1 + rate) ** (t + 1)) for t, cf in enumerate(cfs))
                if not math.isfinite(npv) or not math.isfinite(d_npv) or abs(d_npv) < 1e-12:
                    break
                new_rate = rate - npv / d_npv
                if not math.isfinite(new_rate) or new_rate <= -1.0:
                    return "#NUM!"
                if abs(new_rate - rate) < 1e-6:
                    return new_rate
                rate = new_rate
            # Verify convergence on final rate
            final_npv = sum(cf / ((1 + rate) ** t) for t, cf in enumerate(cfs))
            return rate if math.isfinite(final_npv) and abs(final_npv) < 1e-3 else "#NUM!"

        # 6. Date & Time Functions
        if fn == "TODAY":
            return datetime.date.today().strftime("%Y-%m-%d")
        if fn == "NOW":
            return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if fn == "DATE":
            y = self._to_finite_int(self.evaluate_formula(args[0], sheet))
            m = self._to_finite_int(self.evaluate_formula(args[1], sheet))
            d = self._to_finite_int(self.evaluate_formula(args[2], sheet))
            return datetime.date(y, m, d).strftime("%Y-%m-%d")
        if fn in ("YEAR", "MONTH", "DAY"):
            d_val = str(self.evaluate_formula(args[0], sheet)).strip()
            try:
                dt = datetime.datetime.fromisoformat(d_val)
                if fn == "YEAR": return dt.year
                if fn == "MONTH": return dt.month
                if fn == "DAY": return dt.day
            except Exception:
                return 0
        if fn == "DATEDIF":
            d1_val = str(self.evaluate_formula(args[0], sheet)).strip()
            d2_val = str(self.evaluate_formula(args[1], sheet)).strip()
            unit = str(self.evaluate_formula(args[2], sheet)).strip().upper() if len(args) > 2 else "D"
            try:
                dt1 = datetime.date.fromisoformat(d1_val[:10])
                dt2 = datetime.date.fromisoformat(d2_val[:10])
                diff_days = (dt2 - dt1).days
                if unit == "D":
                    return diff_days
                if dt2 < dt1:
                    return 0
                if unit == "Y":
                    # Count completed anniversary years rather than dividing days by 365.
                    years = dt2.year - dt1.year
                    if (dt2.month, dt2.day) < (dt1.month, dt1.day):
                        years -= 1
                    return max(0, years)
                if unit == "M":
                    # Count completed calendar months using day-of-month boundary check.
                    months = (dt2.year - dt1.year) * 12 + (dt2.month - dt1.month)
                    if dt2.day < dt1.day:
                        months -= 1
                    return max(0, months)
            except Exception:
                return 0

        # 7. Additional Math & Statistics
        if fn == "SUMPRODUCT":
            r1 = self._resolve_range(args[0], sheet, preserve_none=True) if ":" in args[0] else [self.evaluate_formula(args[0], sheet)]
            r2 = self._resolve_range(args[1], sheet, preserve_none=True) if ":" in args[1] else [self.evaluate_formula(args[1], sheet)]
            total = 0.0
            for v1, v2 in zip(r1, r2):
                if v1 is None or v2 is None or isinstance(v1, bool) or isinstance(v2, bool):
                    continue
                try:
                    total += float(v1) * float(v2)
                except (ValueError, TypeError) as exc:
                    log_suppressed(_logger, "Ignoring non-numeric pair in SUMPRODUCT()", exc)
            return total

        if fn == "CORREL":
            # preserve_none=True keeps (x_i, y_i) observations paired by cell slot before
            # dropping any incomplete, boolean, or non-finite pair.
            raw1 = self._resolve_range(args[0], sheet, preserve_none=True) if ":" in args[0] else [self.evaluate_formula(args[0], sheet)]
            raw2 = self._resolve_range(args[1], sheet, preserve_none=True) if ":" in args[1] else [self.evaluate_formula(args[1], sheet)]
            pairs = []
            for v1, v2 in zip(raw1, raw2):
                if v1 is None or v2 is None or isinstance(v1, bool) or isinstance(v2, bool):
                    continue
                try:
                    f1 = float(v1)
                    f2 = float(v2)
                except (ValueError, TypeError):
                    continue
                if math.isfinite(f1) and math.isfinite(f2):
                    pairs.append((f1, f2))
            n = len(pairs)
            if n < 2:
                return 0.0
            mean1 = sum(p[0] for p in pairs) / n
            mean2 = sum(p[1] for p in pairs) / n
            num = sum((p[0] - mean1) * (p[1] - mean2) for p in pairs)
            den = math.sqrt(
                sum((p[0] - mean1) ** 2 for p in pairs) * sum((p[1] - mean2) ** 2 for p in pairs)
            )
            return round(num / den, 6) if den != 0 else 0.0

        if fn == "CEILING":
            v = float(self.evaluate_formula(args[0], sheet))
            sig = float(self.evaluate_formula(args[1], sheet)) if len(args) > 1 else 1.0
            if sig == 0.0:
                return "#DIV/0!"
            return math.ceil(v / sig) * sig

        if fn == "FLOOR":
            v = float(self.evaluate_formula(args[0], sheet))
            sig = float(self.evaluate_formula(args[1], sheet)) if len(args) > 1 else 1.0
            if sig == 0.0:
                return "#DIV/0!"
            return math.floor(v / sig) * sig

        # 8. Additional Text & Logic
        if fn == "SUBSTITUTE":
            text = str(self.evaluate_formula(args[0], sheet))
            old_s = str(self.evaluate_formula(args[1], sheet))
            new_s = str(self.evaluate_formula(args[2], sheet))
            return text.replace(old_s, new_s)

        if fn == "REPLACE":
            text = str(self.evaluate_formula(args[0], sheet))
            start = self._to_finite_int(self.evaluate_formula(args[1], sheet)) - 1
            num_chars = self._to_finite_int(self.evaluate_formula(args[2], sheet))
            if start < 0 or num_chars < 0:
                return "#VALUE!"
            new_s = str(self.evaluate_formula(args[3], sheet))
            return text[:start] + new_s + text[start + num_chars:]

        if fn == "PROPER":
            text = str(self.evaluate_formula(args[0], sheet))
            return text.title()

        if fn == "CHOOSE":
            idx = self._to_finite_int(self.evaluate_formula(args[0], sheet))
            if 1 <= idx < len(args):
                return self.evaluate_formula(args[idx], sheet)
            return None

        if fn == "IFS":
            # IFS(cond1, val1, cond2, val2, ...)
            for i in range(0, len(args) - 1, 2):
                cond = self._eval_condition(args[i], sheet)
                if cond:
                    return self.evaluate_formula(args[i + 1], sheet)
            return None

        if fn == "SWITCH":
            # SWITCH(expression, val1, res1, val2, res2, ..., default)
            target = self.evaluate_formula(args[0], sheet)
            pairs_end = len(args) - 1 if len(args) % 2 == 0 else len(args)
            for i in range(1, pairs_end, 2):
                val_match = self.evaluate_formula(args[i], sheet)
                if str(target).strip() == str(val_match).strip():
                    return self.evaluate_formula(args[i + 1], sheet)
            if len(args) % 2 == 0:
                return self.evaluate_formula(args[-1], sheet)
            return None

        return None

    def _eval_condition(self, expr: str, sheet: CalcSheet) -> bool:
        """Evaluates comparison expressions like 'A1>10', 'B2=\"Complete\"' respecting quotes/parens."""
        op_funcs = {
            ">=": lambda a, b: a >= b,
            "<=": lambda a, b: a <= b,
            "!=": lambda a, b: a != b,
            "<>": lambda a, b: a != b,
            ">":  lambda a, b: a > b,
            "<":  lambda a, b: a < b,
            "=":  lambda a, b: a == b,
        }
        parsed = self._find_top_level_comparison(expr.strip())
        if parsed is not None:
            left_s, sym, right_s = parsed
            func = op_funcs[sym]
            left_v = self.evaluate_formula(left_s, sheet)
            right_v = self.evaluate_formula(right_s, sheet)
            if not isinstance(left_v, bool) and not isinstance(right_v, bool):
                try:
                    lf, rf = float(left_v), float(right_v)
                    if math.isfinite(lf) and math.isfinite(rf):
                        return func(lf, rf)
                except (ValueError, TypeError) as exc:
                    log_suppressed(_logger, "Non-numeric comparison fallback to string in _eval_condition", exc)
            return func(str(left_v).strip().lower(), str(right_v).strip().lower())
        res = self.evaluate_formula(expr, sheet)
        return bool(res)

    def _matches_criteria(self, val: Any, crit: Any) -> bool:
        """
        Matches a cell value against an Excel criteria string or scalar:
        supports numeric operators ('>10', '<=5', '>=0', '<>0', '=5'),
        string equality/inequality ('<>foo'), blank checks ('""', '<>'),
        and Excel wildcards ('*bio*', '?at', escaped '~*', '~?').
        """
        if crit is None:
            return val is None or val == ""
        if isinstance(crit, bool):
            return isinstance(val, bool) and val is crit

        crit_str = str(crit).strip()
        m = re.match(r"^(>=|<=|!=|<>|>|<|=)?(.*)$", crit_str, re.DOTALL)
        if not m:
            return self._values_equal(val, crit)
        op, target = m.groups()
        target = target.strip()
        op = op or "="

        # Blank-cell criteria handling
        if val is None or (isinstance(val, str) and val == ""):
            if op == "=":
                return target == ""
            if op in ("!=", "<>"):
                return target != ""
            return False

        # Wildcard matching for '=' or '<>'/'!=' on text targets
        if op in ("=", "!=", "<>") and self._has_wildcard(target):
            pat = self._wildcard_to_regex(target)
            matched = bool(pat.match(str(val)))
            return (not matched) if op in ("!=", "<>") else matched

        # Numeric comparison when both value and target parse cleanly as numbers
        if not isinstance(val, bool) and target != "":
            v_num = self._try_parse_finite_float(val)
            t_num = self._try_parse_finite_float(target)
            if v_num is not None and t_num is not None:
                if op == ">=":
                    return v_num >= t_num
                if op == "<=":
                    return v_num <= t_num
                if op in ("!=", "<>"):
                    return v_num != t_num
                if op == ">":
                    return v_num > t_num
                if op == "<":
                    return v_num < t_num
                return v_num == t_num

        # Lexicographical / case-insensitive string comparison
        v_str = str(val).strip().lower()
        t_str = target.lower()
        if op in ("!=", "<>"):
            return v_str != t_str
        if op == ">":
            return v_str > t_str
        if op == "<":
            return v_str < t_str
        if op == ">=":
            return v_str >= t_str
        if op == "<=":
            return v_str <= t_str
        return v_str == t_str

    # -------------------------------------------------------------------------
    # 2. Dataset Interoperability
    # -------------------------------------------------------------------------
    def to_dataset(self, sheet_name: Optional[str] = None) -> TabularDataset:
        """Converts sheet to TabularDataset with header row."""
        sheet = self.get_sheet(sheet_name)
        matrix = sheet.to_matrix()
        if not matrix:
            return TabularDataset(name=sheet.name, columns=[], rows=[])
        cols = [str(c) if c is not None else f"Col_{i+1}" for i, c in enumerate(matrix[0])]
        rows = matrix[1:] if len(matrix) > 1 else []
        return TabularDataset(name=sheet.name, columns=cols, rows=rows)

    @classmethod
    def from_dataset(cls, dataset: TabularDataset, workbook_name: str = "Workbook") -> "CalcWorkbook":
        """Builds a CalcWorkbook from a TabularDataset."""
        wb = cls(name=workbook_name)
        sheet = wb.get_sheet("Sheet1")
        sheet.name = dataset.name or "Data"
        wb.sheets[sheet.name] = sheet
        if "Sheet1" != sheet.name and "Sheet1" in wb.sheets:
            del wb.sheets["Sheet1"]
            wb.active_sheet_name = sheet.name

        for c_idx, col_name in enumerate(dataset.columns):
            sheet.set_cell(0, c_idx, col_name)
            cell = sheet.get_cell(0, c_idx)
            if cell:
                cell.bold = True
                cell.bg_color = "#f1f5f9"

        for r_idx, row in enumerate(dataset.rows, 1):
            for c_idx, val in enumerate(row):
                sheet.set_cell(r_idx, c_idx, val)

        return wb

    # -------------------------------------------------------------------------
    # 3. Export Formats: ODS (LibreOffice Calc), XLSX, CSV, TSV
    # -------------------------------------------------------------------------
    _SAFE_SIGNED_CSV_NUM_RE = re.compile(
        r"^[+-](?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\Z"
    )
    _CSV_LEADING_WS_CTRL_RE = re.compile(
        r"^[\s\x00-\x1f\x7f-\x9f\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]+"
    )

    _CSV_FORMULA_TRIGGERS = (
        "=", "+", "-", "@",
        "\uff1d", "\uff0b", "\uff0d", "\uff20",
        "\ufe66", "\ufe62", "\ufe63", "\ufe6b", "\u2212",
    )

    @classmethod
    def _neutralize_csv_cell(cls, val: Any) -> Any:
        if not isinstance(val, str) or not val:
            return val
        if cls._SAFE_SIGNED_CSV_NUM_RE.match(val):
            try:
                if math.isfinite(float(val)):
                    return val
            except (ValueError, OverflowError) as exc:
                log_suppressed(_logger, f"Signed numeric CSV probe fell back to neutralization for {val!r}", exc)
        stripped = cls._CSV_LEADING_WS_CTRL_RE.sub("", val)
        if (
            val[0] in cls._CSV_FORMULA_TRIGGERS
            or val[0] in ("\t", "\r", "\n")
            or stripped.startswith(cls._CSV_FORMULA_TRIGGERS)
        ):
            return "'" + val
        return val

    def export_csv(
        self,
        filepath: str,
        sheet_name: Optional[str] = None,
        *,
        sanitize_formulas: bool = True,
    ):
        """Exports sheet as CSV with formula-injection neutralization enabled by default."""
        sheet = self.get_sheet(sheet_name)
        matrix = sheet.to_matrix()
        with open(filepath, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            for row in matrix:
                if sanitize_formulas:
                    writer.writerow([self._neutralize_csv_cell(v) for v in row])
                else:
                    writer.writerow(row)

    def export_tsv(
        self,
        filepath: str,
        sheet_name: Optional[str] = None,
        *,
        sanitize_formulas: bool = True,
    ):
        """Exports sheet as TSV with formula-injection neutralization enabled by default."""
        sheet = self.get_sheet(sheet_name)
        matrix = sheet.to_matrix()
        with open(filepath, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, delimiter="\t")
            for row in matrix:
                if sanitize_formulas:
                    writer.writerow([self._neutralize_csv_cell(v) for v in row])
                else:
                    writer.writerow(row)

    def export_ods(self, filepath: str, allow_dangerous_formulas: bool = False) -> str:
        """
        Exports workbook to pure-Python OpenDocument Spreadsheet (.ods) for LibreOffice Calc.

        Dangerous DDE / exfiltration / external-link formulas (``|``, ``file://``, ``http://``,
        ``https://``, ``ftp://``, ``#$``, ``CMD``, ``WEBSERVICE``, ``HYPERLINK``, ``IMPORTXML``,
        ``INFO``, ``CELL``, ``CUBEVALUE``, ``CUBEMEMBER``, ``CUBESET``, ``CUBESETCOUNT``,
        ``CUBEKPIMEMBER``, ``CUBERANKEDMEMBER``, ``CUBEMEMBERPROPERTY``, ``FIELDVALUE``,
        ``ENCODEURL``, ``TRANSLATE``, ``DETECTLANGUAGE``, ``COPILOT``,
        ``PY``, ``IMAGE``, ``STOCKHISTORY``, ``REGISTER``, ``REGISTER.ID``, ``SQL.REQUEST``,
        ``EUROCONVERT``, ``RTD``, ``CALL``, ``DDE``, Excel 4.0 XLM macro functions
        (``EVALUATE``, ``FILE.DELETE``, ``SEND.MAIL``, ``DIRECTORY``, ``GET.WORKBOOK``,
        ``GET.NAME``, ``GET.FORMULA``, ``SET.NAME``, ``DEFINE.NAME``, ``DELETE.NAME``,
        ``FORMULA``, ``FORMULA.ARRAY``, ``FORMULA.REPLACE``, ``FREADLN``, ``FPOS``, ``FSIZE``,
        ``OPEN``, ``SAVE.AS``, ``SAVE.COPY.AS``, ``UPDATE.LINK``, ``SEND.KEYS``, ``ON.TIME``,
        ``ON.KEY``, ``ON.DATA``, ``ON.ENTRY``, ``ON.SHEET``, ``ON.WINDOW``, ``ON.DOUBLECLICK``,
        ``ON.RECALC``, ``GOTO``, ``ACTIVATE``, ``APP.ACTIVATE``, ``CALLER``, ``WORKBOOK.SELECT``,
        ``WORKBOOK.INSERT``, ``WORKBOOK.ACTIVATE``, ``WORKBOOK.ADD``, ``WORKBOOK.MOVE``,
        ``WORKBOOK.COPY``, ``CHANGE.LINK``, ``SAVE.WORKSPACE``, ``VBA.INSERT.FILE``,
        ``INSERT.OBJECT``, ``CREATE.OBJECT``, ``UNREGISTER``, ``DIALOG.BOX``, ``LINKS``,
        ``NAMES``, ``DOCUMENTS``, ``WINDOWS``, ``STEP``, ``RESUME``, ``RETURN``, ``NEW``,
        ``CLOSE``, etc., including arbitrary dotted namespaces)
        are downgraded to neutralized literal strings unless ``allow_dangerous_formulas=True``.
        """
        if not filepath.lower().endswith(".ods"):
            filepath += ".ods"

        from .xlsx_export import _DANGEROUS_FORMULA_FUNC_RE, _is_dangerous_formula

        allowed_sheets = {str(k).strip().lower() for k in self.sheets.keys()}
        _ods_ext_uri_re = re.compile(r"(?:file://|https?://|ftp://|://|#\$)", re.IGNORECASE)

        sheets_xml = []
        for s_name, sheet in self.sheets.items():
            clean_sheet_name = _XML_CTRL_RE.sub("", str(s_name))
            rows_xml = []
            for r_idx in range(sheet.max_row):
                cells_xml = []
                for c_idx in range(sheet.max_col):
                    cell = sheet.get_cell(r_idx, c_idx)
                    val = cell.value if cell is not None else None
                    formula_attr = ""
                    if cell is not None and cell.formula:
                        clean_f = _XML_CTRL_RE.sub("", str(cell.formula).strip())
                        if not clean_f.startswith("="):
                            clean_f = "=" + clean_f
                        if not allow_dangerous_formulas and (
                            _ods_ext_uri_re.search(clean_f)
                            or _DANGEROUS_FORMULA_FUNC_RE.search(clean_f)
                            or _is_dangerous_formula(clean_f, allowed_sheet_names=allowed_sheets)
                        ):
                            val = "'" + clean_f
                        else:
                            formula_attr = f' table:formula="of:{html.escape(clean_f, quote=True)}"'
                    if val is None and not formula_attr:
                        cells_xml.append('<table:table-cell/>')
                    elif val is None:
                        cells_xml.append(f'<table:table-cell{formula_attr}/>')
                    else:
                        val_str = _XML_CTRL_RE.sub("", str(val))
                        is_num = False
                        num = 0.0
                        if not isinstance(val, bool):
                            try:
                                num = float(val)
                                is_num = math.isfinite(num)
                            except (ValueError, TypeError):
                                is_num = False
                        if is_num:
                            cells_xml.append(
                                f'<table:table-cell{formula_attr} office:value-type="float" office:value="{num}">'
                                f'<text:p>{html.escape(val_str)}</text:p></table:table-cell>'
                            )
                        else:
                            cells_xml.append(
                                f'<table:table-cell{formula_attr} office:value-type="string">'
                                f'<text:p>{html.escape(val_str)}</text:p></table:table-cell>'
                            )
                rows_xml.append(f'<table:table-row>{"".join(cells_xml)}</table:table-row>')
            sheets_xml.append(f'<table:table table:name="{html.escape(clean_sheet_name, quote=True)}">{"".join(rows_xml)}</table:table>')

        content_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
            'office:version="1.2">\n'
            '  <office:body>\n'
            '    <office:spreadsheet>\n'
            + "\n".join(sheets_xml) + "\n"
            '    </office:spreadsheet>\n'
            '  </office:body>\n'
            '</office:document-content>'
        )

        manifest_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">\n'
            '  <manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.spreadsheet"/>\n'
            '  <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>\n'
            '</manifest:manifest>'
        )

        with zipfile.ZipFile(filepath, "w") as z:
            # ODF 1.2 mandates 'mimetype' as the first uncompressed entry (ZIP_STORED)
            # so magic-byte sniffers and LibreOffice recognize the archive immediately.
            z.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet", compress_type=zipfile.ZIP_STORED)
            z.writestr("META-INF/manifest.xml", manifest_xml, compress_type=zipfile.ZIP_DEFLATED)
            z.writestr("content.xml", content_xml, compress_type=zipfile.ZIP_DEFLATED)

        return filepath

    def export_xlsx(self, filepath: str) -> str:
        """
        Exports workbook to native Microsoft Excel (``.xlsx``) using Multi-Writer's
        pure-Python MIT OOXML exporter (zero ``openpyxl`` dependency), preserving
        every sheet, live ``<f>`` formula, cached ``<v>`` value, freeze panes,
        column widths, and conditional formatting rules.
        """
        from .xlsx_export import XlsxExporter

        return XlsxExporter.export_workbook_to_xlsx(self, filepath)

    @classmethod
    def import_xlsx(cls, filepath: str, workbook_name: Optional[str] = None) -> "CalcWorkbook":
        """
        Imports a multi-sheet ``.xlsx`` workbook into a ``CalcWorkbook``,
        preserving every sheet, cell value, live formula string, and freeze pane.
        """
        from .xlsx_export import XlsxExporter

        raw_sheets = XlsxExporter.import_xlsx_raw(filepath)
        wb_name = workbook_name or os.path.splitext(os.path.basename(filepath))[0] or "Workbook"
        wb = cls(name=wb_name)
        if not raw_sheets:
            return wb

        wb.sheets.clear()
        first_name: Optional[str] = None
        for s_name, entry in raw_sheets.items():
            sheet = wb.add_sheet(s_name)
            if first_name is None:
                first_name = s_name
            sheet.freeze_row = int(entry.get("freeze_row", 0) or 0)
            sheet.freeze_col = int(entry.get("freeze_col", 0) or 0)
            cells = entry.get("cells") or {}
            formulas = entry.get("formulas") or {}
            all_coords = set(cells.keys()) | set(formulas.keys())
            for (r, c) in sorted(all_coords):
                val = cells.get((r, c))
                form = formulas.get((r, c))
                sheet.set_cell(r, c, val, formula=form)

        wb.active_sheet_name = first_name or "Sheet1"
        return wb

    # -------------------------------------------------------------------------
    # Pivot Table Engine (LibreOffice Calc & Excel Parity)
    # -------------------------------------------------------------------------
    def build_pivot_table(
        self,
        source_sheet_name: str,
        index_col: str,
        values_col: str,
        columns_col: Optional[str] = None,
        agg: str = "sum",
        pivot_sheet_name: Optional[str] = None,
        include_totals: bool = True,
    ) -> CalcSheet:
        """
        Builds a Pivot Table ``CalcSheet`` from ``source_sheet_name`` using
        ``TabularDataset.build_pivot_table`` across all 6 aggregations
        (``sum``, ``mean``, ``count``, ``min``, ``max``, ``median``).
        """
        if source_sheet_name not in self.sheets:
            raise KeyError(f"Source sheet not found: {source_sheet_name}")

        ds = self.sheets[source_sheet_name].to_dataset()
        pivot_ds = ds.build_pivot_table(
            index_col=index_col,
            values_col=values_col,
            columns_col=columns_col,
            agg=agg,
            include_totals=include_totals,
        )

        p_name = pivot_sheet_name or f"Pivot_{source_sheet_name}"
        pivot_sheet = self.add_sheet(p_name)
        pivot_sheet._grid.clear()
        pivot_sheet.max_row = 0
        pivot_sheet.max_col = 0
        pivot_sheet.freeze_row = 1

        for c_idx, col_name in enumerate(pivot_ds.columns):
            cell = pivot_sheet.set_cell(0, c_idx, col_name)
            cell.bold = True
            cell.bg_color = "#1e293b"

        for r_idx, row in enumerate(pivot_ds.rows, start=1):
            is_total_row = include_totals and r_idx == len(pivot_ds.rows)
            for c_idx, val in enumerate(row):
                cell = pivot_sheet.set_cell(r_idx, c_idx, val)
                if is_total_row:
                    cell.bold = True

        return pivot_sheet

    def create_pivot_table(
        self,
        source_sheet_name: str,
        row_field: str,
        value_field: str,
        col_field: Optional[str] = None,
        agg_func: str = "SUM",
        pivot_sheet_name: Optional[str] = None
    ) -> CalcSheet:
        """
        Generates a multi-dimensional Pivot Table summarizing raw spreadsheet data.
        Creates a new CalcSheet with row categories, column slices, and Grand Totals.
        """
        if source_sheet_name not in self.sheets:
            raise KeyError(f"Source sheet not found: {source_sheet_name}")

        src = self.sheets[source_sheet_name]
        ds = src.to_dataset()

        if row_field not in ds.columns:
            raise ValueError(f"Row field '{row_field}' not in sheet columns: {ds.columns}")
        if value_field not in ds.columns:
            raise ValueError(f"Value field '{value_field}' not in sheet columns: {ds.columns}")
        if col_field and col_field not in ds.columns:
            raise ValueError(f"Column field '{col_field}' not in sheet columns: {ds.columns}")

        r_idx = ds.columns.index(row_field)
        v_idx = ds.columns.index(value_field)
        c_idx = ds.columns.index(col_field) if col_field else None

        # Aggregate data into multi-key map: {row_key: {col_key: [numbers]}}
        pivot_data: Dict[Any, Dict[Any, List[float]]] = {}
        all_col_keys: Set[Any] = set()

        for row in ds.rows:
            if r_idx >= len(row) or v_idx >= len(row):
                continue
            r_key = row[r_idx]
            c_key = row[c_idx] if c_idx is not None and c_idx < len(row) else "Total"
            all_col_keys.add(c_key)

            try:
                num = float(row[v_idx])
            except (ValueError, TypeError):
                num = 0.0

            pivot_data.setdefault(r_key, {}).setdefault(c_key, []).append(num)

        sorted_rows = sorted(pivot_data.keys(), key=lambda k: str(k))
        sorted_cols = sorted(list(all_col_keys), key=lambda k: str(k))

        p_name = pivot_sheet_name or f"Pivot_{source_sheet_name}"
        pivot_sheet = self.add_sheet(p_name)

        # Setup header row
        headers = [row_field] + [str(c) for c in sorted_cols]
        if col_field:
            headers.append("Grand Total")

        for col_i, h in enumerate(headers):
            cell = pivot_sheet.set_cell(0, col_i, h)
            cell.bold = True
            cell.bg_color = "#1e293b"

        def aggregate(vals: List[float]) -> float:
            if not vals: return 0.0
            af = agg_func.upper()
            if af == "SUM": return sum(vals)
            if af in ("AVERAGE", "MEAN"): return sum(vals) / len(vals)
            if af == "MEDIAN":
                s_vals = sorted(vals)
                n_vals = len(s_vals)
                return s_vals[n_vals // 2] if n_vals % 2 == 1 else 0.5 * (s_vals[n_vals // 2 - 1] + s_vals[n_vals // 2])
            if af == "COUNT": return len(vals)
            if af == "MAX": return max(vals)
            if af == "MIN": return min(vals)
            return sum(vals)

        col_totals: Dict[Any, List[float]] = {c: [] for c in sorted_cols}

        # Populate data rows
        for cur_r, r_key in enumerate(sorted_rows, 1):
            pivot_sheet.set_cell(cur_r, 0, str(r_key))
            row_all_vals: List[float] = []

            for cur_c, c_key in enumerate(sorted_cols, 1):
                vals = pivot_data[r_key].get(c_key, [])
                agg_val = aggregate(vals)
                pivot_sheet.set_cell(cur_r, cur_c, round(agg_val, 2))
                row_all_vals.extend(vals)
                col_totals[c_key].extend(vals)

            if col_field:
                pivot_sheet.set_cell(cur_r, len(sorted_cols) + 1, round(aggregate(row_all_vals), 2))

        # Grand Total summary row
        total_row_idx = len(sorted_rows) + 1
        gt_cell = pivot_sheet.set_cell(total_row_idx, 0, "Grand Total")
        gt_cell.bold = True

        all_grand_vals: List[float] = []
        for cur_c, c_key in enumerate(sorted_cols, 1):
            c_vals = col_totals[c_key]
            val = round(aggregate(c_vals), 2)
            c_cell = pivot_sheet.set_cell(total_row_idx, cur_c, val)
            c_cell.bold = True
            all_grand_vals.extend(c_vals)

        if col_field:
            final_cell = pivot_sheet.set_cell(total_row_idx, len(sorted_cols) + 1, round(aggregate(all_grand_vals), 2))
            final_cell.bold = True

        return pivot_sheet

    # -------------------------------------------------------------------------
    # Goal Seek Solver (LibreOffice Calc & Excel Parity)
    # -------------------------------------------------------------------------
    def goal_seek(
        self,
        sheet_name: str,
        target_cell_ref: str,
        target_value: float,
        changing_cell_ref: str,
        max_iterations: int = 100,
        tolerance: float = 1e-4
    ) -> float:
        """
        Pure-Python Goal Seek Solver (Secant / Bisection method).
        Iteratively adjusts changing_cell_ref until formula in target_cell_ref equals target_value.
        Returns the solved changing cell value.
        """
        if sheet_name not in self.sheets:
            raise KeyError(f"Sheet '{sheet_name}' not found")
        sheet = self.sheets[sheet_name]

        def evaluate_at(val: float) -> float:
            sheet.set_cell_by_ref(changing_cell_ref, val)
            self.evaluate_all()
            res = sheet.get_cell_by_ref(target_cell_ref)
            computed = res.value if res else 0.0
            try:
                return float(computed)
            except (ValueError, TypeError):
                return 0.0

        # Secant method initialization
        x0 = 0.0
        x1 = 1.0

        orig_cell = sheet.get_cell_by_ref(changing_cell_ref)
        if orig_cell and isinstance(orig_cell.value, (int, float)):
            x0 = float(orig_cell.value)
            x1 = x0 + 1.0 if x0 != 0 else 1.0

        f0 = evaluate_at(x0) - target_value
        if abs(f0) <= tolerance:
            return x0

        f1 = evaluate_at(x1) - target_value
        if abs(f1) <= tolerance:
            return x1

        for _ in range(max_iterations):
            # Guard against flat/constant objectives where secant slope collapses to 0.
            if abs(f1 - f0) < 1e-12:
                break
            x2 = x1 - f1 * (x1 - x0) / (f1 - f0)
            f2 = evaluate_at(x2) - target_value
            if abs(f2) <= tolerance:
                solved = round(x2, 6)
                sheet.set_cell_by_ref(changing_cell_ref, solved)
                self.evaluate_all()
                return solved
            x0, f0 = x1, f1
            x1, f1 = x2, f2

        solved = round(x1, 6)
        sheet.set_cell_by_ref(changing_cell_ref, solved)
        self.evaluate_all()
        return solved

