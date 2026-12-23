"""
Multi-Writer — Pure-Python Multi-Sheet Spreadsheet Workbook Engine
======================================================================
Module:       multi_writer.data_studio.calc_workbook
Layer:        Data Studio
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib; optional openpyxl for native .xlsx export

Purpose:
    Implements an offline LibreOffice Calc and Excel compatible multi-sheet
    workbook engine (``CalcWorkbook``, ``CalcSheet``, ``CalcCell``) with
    topological DAG formula recalculation, 40+ spreadsheet functions, pivot
    tables, Goal Seek root-finding, conditional formatting, and ODS/XLSX/CSV/TSV
    export interoperable with ``TabularDataset``.

Key Invariants & Design Notes:
    - Zero ``eval()``/``exec()``: compound arithmetic expressions are reduced
      through ``safe_eval_arithmetic`` after inline function/cell substitution,
      with explicit ``**`` rejection to block exponentiation CPU/memory DoS.
    - ``evaluate_all`` builds a cross-sheet formula dependency graph and runs
      Kahn's topological sort in O(V + E); cyclic or downstream-of-cycle cells
      are deterministically marked ``#CYCLE!`` without infinite recursion.
    - Range-aligned functions (``SUMIF``, ``XLOOKUP``, ``MATCH``, ``SUMPRODUCT``,
      ``CORREL``) pass ``preserve_none=True`` so sparse cells never shift index
      pairing across parallel ranges.
    - ``ROUNDUP``/``ROUNDDOWN`` use ``decimal.Decimal`` with ``ROUND_UP`` /
      ``ROUND_DOWN`` to match Excel's round-away-from/toward-zero semantics on
      negative numbers without binary floating-point drift.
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
from decimal import Decimal, ROUND_UP, ROUND_DOWN
from typing import List, Dict, Any, Optional, Tuple, Union, Callable, Set

from ..core.logging_utils import get_logger, log_suppressed
from .dataset import TabularDataset, safe_eval_arithmetic

_logger = get_logger("data_studio.calc_workbook")
_EXCEL_ERROR_CODES = frozenset({
    "#CYCLE!", "#ERROR!", "#DIV/0!", "#NUM!", "#VALUE!", "#REF!", "#NAME?", "#N/A",
})
_MAX_POWER_EXPONENT = 1000.0
_MAX_POWER_LOG10 = 308.0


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

    def set_cell(self, row: int, col: int, value: Any, formula: Optional[str] = None) -> CalcCell:
        """Sets cell value or formula at (row, col) (0-indexed)."""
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
        col = col_to_index(m.group(1))
        row = int(m.group(2)) - 1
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
        """Sorts sheet rows by column index."""
        matrix = self.to_matrix()
        if not matrix:
            return
        header = matrix[0] if has_header else None
        data = matrix[1:] if has_header else matrix

        def sort_key(row):
            val = row[col_idx] if col_idx < len(row) else None
            if val is None:
                return (1, "")
            try:
                return (0, float(val))
            except (ValueError, TypeError):
                return (0, str(val).lower())

        data.sort(key=sort_key, reverse=not ascending)
        sorted_matrix = ([header] if header else []) + data

        # Repopulate
        self._grid.clear()
        for r_idx, row in enumerate(sorted_matrix):
            for c_idx, val in enumerate(row):
                if val is not None:
                    self.set_cell(r_idx, c_idx, val)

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
        Detects circular references cleanly and marks cyclic cells as '#CYCLE!'.
        """
        formula_cells: Dict[Tuple[str, int, int], CalcCell] = {}
        for s_name, sheet in self.sheets.items():
            for (r, c), cell in sheet._grid.items():
                if cell.formula:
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
            s_name, _, _ = node_key
            cell = formula_cells[node_key]
            cell.value = self.evaluate_formula(cell.formula, self.sheets[s_name])

        # Any remaining formula cells are in or downstream of a cycle
        for node_key in formula_keys:
            if node_key not in evaluated_set:
                formula_cells[node_key].value = "#CYCLE!"

        for sheet in self.sheets.values():
            sheet.apply_conditional_formatting()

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
                tgt_sheet = self.sheets.get(m.group(1), current_sheet) if m.group(1) else current_sheet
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
                        out.append(f"({float(v)})")
                    except (ValueError, TypeError):
                        out.append("(0.0)")
                i = m.end()
                continue
            out.append(ch)
            i += 1
        return "".join(out), None

    def evaluate_formula(self, formula_str: str, current_sheet: Optional[CalcSheet] = None) -> Any:
        """Parses and computes formula expressions safely via a bounded AST evaluator."""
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
            tgt_sheet = self.sheets.get(cell_match.group(1), current_sheet) if cell_match.group(1) else current_sheet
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
                        num_str = f"({float(val)})"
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
            except (ValueError, ZeroDivisionError, OverflowError, SyntaxError):
                return "#ERROR!"

        # 5. Numeric literal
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

        target_sheet = self.sheets.get(m.group(1), sheet) if m.group(1) else sheet
        start_col = col_to_index(m.group(2))
        start_row = int(m.group(3)) - 1
        end_col = col_to_index(m.group(4))
        end_row = int(m.group(5)) - 1

        r1, r2 = min(start_row, end_row), max(start_row, end_row)
        c1, c2 = min(start_col, end_col), max(start_col, end_col)

        vals = []
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                cell_val = target_sheet.get_value(r, c)
                # Keep None slots when requested so parallel-range functions
                # (SUMIF, XLOOKUP, MATCH, SUMPRODUCT, CORREL) stay index-aligned.
                if preserve_none or cell_val is not None:
                    vals.append(cell_val)
        return vals

    def _call_function(self, fn: str, args: List[str], sheet: CalcSheet) -> Any:
        """Executes one of 40+ spreadsheet functions with Excel error-code trapping."""
        try:
            return self._call_function_inner(fn, args, sheet)
        except ZeroDivisionError as exc:
            log_suppressed(_logger, f"CalcWorkbook {fn}() division by zero", exc)
            return "#DIV/0!"
        except OverflowError as exc:
            log_suppressed(_logger, f"CalcWorkbook {fn}() numeric overflow", exc)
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
                try:
                    num_vals.append(float(v))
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
                    try:
                        float(v)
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

        if fn == "COUNTIF":
            range_vals = self._resolve_range(args[0], sheet)
            crit = self.evaluate_formula(args[1], sheet)
            cnt = 0
            for v in range_vals:
                if self._matches_criteria(v, crit):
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

        # 3. Lookups
        if fn == "VLOOKUP":
            lookup_val = self.evaluate_formula(args[0], sheet)
            table_range = args[1]
            col_offset = int(self.evaluate_formula(args[2], sheet)) - 1
            m = self._RANGE_REF_FULL_RE.match(table_range.strip())
            if not m: return None
            tgt_sheet = self.sheets.get(m.group(1), sheet) if m.group(1) else sheet
            c1 = col_to_index(m.group(2))
            r1 = int(m.group(3)) - 1
            c2 = col_to_index(m.group(4))
            r2 = int(m.group(5)) - 1
            for r in range(min(r1, r2), max(r1, r2) + 1):
                first_val = tgt_sheet.get_value(r, c1)
                if first_val is not None and str(first_val).strip().lower() == str(lookup_val).strip().lower():
                    return tgt_sheet.get_value(r, c1 + col_offset)
            return None

        if fn == "XLOOKUP":
            lookup_val = self.evaluate_formula(args[0], sheet)
            lookup_arr = self._resolve_range(args[1], sheet, preserve_none=True)
            return_arr = self._resolve_range(args[2], sheet, preserve_none=True)
            default_val = self.evaluate_formula(args[3], sheet) if len(args) > 3 else None
            for idx, val in enumerate(lookup_arr):
                if val is not None and str(val).strip().lower() == str(lookup_val).strip().lower():
                    return return_arr[idx] if idx < len(return_arr) else None
            return default_val

        if fn == "INDEX":
            range_str = args[0]
            row_num = int(self.evaluate_formula(args[1], sheet))
            col_num = int(self.evaluate_formula(args[2], sheet)) if len(args) > 2 else 1
            m = self._RANGE_REF_FULL_RE.match(range_str.strip())
            if not m: return None
            tgt_sheet = self.sheets.get(m.group(1), sheet) if m.group(1) else sheet
            c_start = col_to_index(m.group(2))
            r_start = int(m.group(3)) - 1
            return tgt_sheet.get_value(r_start + row_num - 1, c_start + col_num - 1)

        if fn == "MATCH":
            lookup_val = self.evaluate_formula(args[0], sheet)
            arr = self._resolve_range(args[1], sheet, preserve_none=True)
            for idx, v in enumerate(arr):
                if v is not None and str(v).strip().lower() == str(lookup_val).strip().lower():
                    return idx + 1
            return None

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
            n = int(self.evaluate_formula(args[1], sheet)) if len(args) > 1 else 1
            return txt[:n]
        if fn == "RIGHT":
            txt = str(self.evaluate_formula(args[0], sheet))
            n = int(self.evaluate_formula(args[1], sheet)) if len(args) > 1 else 1
            return txt[-n:] if n > 0 else ""
        if fn == "MID":
            txt = str(self.evaluate_formula(args[0], sheet))
            start = int(self.evaluate_formula(args[1], sheet)) - 1
            length = int(self.evaluate_formula(args[2], sheet))
            return txt[start:start + length]

        # 5. Numeric & Financial
        if fn == "ROUND":
            val = float(self.evaluate_formula(args[0], sheet))
            digits = int(self.evaluate_formula(args[1], sheet)) if len(args) > 1 else 0
            return round(val, digits)
        if fn == "ROUNDUP":
            val = float(self.evaluate_formula(args[0], sheet))
            digits = int(float(self.evaluate_formula(args[1], sheet))) if len(args) > 1 else 0
            # Use Decimal ROUND_UP (away from zero) rather than math.ceil so negative
            # numbers follow Excel semantics (e.g. ROUNDUP(-3.1, 0) == -4) without float drift.
            d_val = Decimal(str(val))
            if digits >= 0:
                quant = Decimal("1") if digits == 0 else Decimal(10) ** (-digits)
                return float(d_val.quantize(quant, rounding=ROUND_UP))
            scale = Decimal(10) ** (-digits)
            return float((d_val / scale).quantize(Decimal("1"), rounding=ROUND_UP) * scale)
        if fn == "ROUNDDOWN":
            val = float(self.evaluate_formula(args[0], sheet))
            digits = int(float(self.evaluate_formula(args[1], sheet))) if len(args) > 1 else 0
            # Use Decimal ROUND_DOWN (toward zero) rather than math.floor so negative
            # numbers truncate toward zero (e.g. ROUNDDOWN(-3.9, 0) == -3).
            d_val = Decimal(str(val))
            if digits >= 0:
                quant = Decimal("1") if digits == 0 else Decimal(10) ** (-digits)
                return float(d_val.quantize(quant, rounding=ROUND_DOWN))
            scale = Decimal(10) ** (-digits)
            return float((d_val / scale).quantize(Decimal("1"), rounding=ROUND_DOWN) * scale)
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
            cfs = [float(c) for c in cf_vals]
            rate = 0.1
            for _ in range(50):
                npv = sum(cf / ((1 + rate) ** t) for t, cf in enumerate(cfs))
                d_npv = sum(-t * cf / ((1 + rate) ** (t + 1)) for t, cf in enumerate(cfs))
                if abs(d_npv) < 1e-12: break
                new_rate = rate - npv / d_npv
                if abs(new_rate - rate) < 1e-6:
                    return new_rate
                rate = new_rate
            return rate

        # 6. Date & Time Functions
        import datetime
        if fn == "TODAY":
            return datetime.date.today().strftime("%Y-%m-%d")
        if fn == "NOW":
            return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if fn == "DATE":
            y = int(float(self.evaluate_formula(args[0], sheet)))
            m = int(float(self.evaluate_formula(args[1], sheet)))
            d = int(float(self.evaluate_formula(args[2], sheet)))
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
            start = int(float(self.evaluate_formula(args[1], sheet))) - 1
            num_chars = int(float(self.evaluate_formula(args[2], sheet)))
            new_s = str(self.evaluate_formula(args[3], sheet))
            return text[:start] + new_s + text[start + num_chars:]

        if fn == "PROPER":
            text = str(self.evaluate_formula(args[0], sheet))
            return text.title()

        if fn == "CHOOSE":
            idx = int(float(self.evaluate_formula(args[0], sheet)))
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
        """Evaluates comparison expressions like 'A1>10', 'B2=\"Complete\"'."""
        ops = [(">=", lambda a, b: a >= b),
               ("<=", lambda a, b: a <= b),
               ("!=", lambda a, b: a != b),
               ("<>", lambda a, b: a != b),
               (">",  lambda a, b: a > b),
               ("<",  lambda a, b: a < b),
               ("=",  lambda a, b: a == b)]
        for sym, func in ops:
            if sym in expr:
                left_s, right_s = expr.split(sym, 1)
                left_v = self.evaluate_formula(left_s, sheet)
                right_v = self.evaluate_formula(right_s, sheet)
                try:
                    return func(float(left_v), float(right_v))
                except (ValueError, TypeError):
                    return func(str(left_v).strip().lower(), str(right_v).strip().lower())
        res = self.evaluate_formula(expr, sheet)
        return bool(res)

    def _matches_criteria(self, val: Any, crit: Any) -> bool:
        crit_str = str(crit).strip()
        m = re.match(r'^(>=|<=|!=|<>|>|<|=)?(.*)$', crit_str)
        if not m:
            return str(val) == crit_str
        op, target = m.groups()
        target = target.strip()
        op = op or "="
        try:
            v_num = float(val)
            t_num = float(target)
            if op == ">=": return v_num >= t_num
            if op == "<=": return v_num <= t_num
            if op in ("!=", "<>"): return v_num != t_num
            if op == ">": return v_num > t_num
            if op == "<": return v_num < t_num
            return v_num == t_num
        except (ValueError, TypeError):
            v_str = str(val).strip().lower()
            t_str = target.lower()
            if op in ("!=", "<>"): return v_str != t_str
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
    def export_csv(self, filepath: str, sheet_name: Optional[str] = None):
        """Exports sheet as CSV."""
        sheet = self.get_sheet(sheet_name)
        matrix = sheet.to_matrix()
        with open(filepath, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            for row in matrix:
                writer.writerow(row)

    def export_tsv(self, filepath: str, sheet_name: Optional[str] = None):
        """Exports sheet as TSV."""
        sheet = self.get_sheet(sheet_name)
        matrix = sheet.to_matrix()
        with open(filepath, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, delimiter="\t")
            for row in matrix:
                writer.writerow(row)

    def export_ods(self, filepath: str) -> str:
        """
        Exports workbook to pure-Python OpenDocument Spreadsheet (.ods) for LibreOffice Calc.
        """
        if not filepath.lower().endswith(".ods"):
            filepath += ".ods"

        sheets_xml = []
        for s_name, sheet in self.sheets.items():
            matrix = sheet.to_matrix()
            rows_xml = []
            for row in matrix:
                cells_xml = []
                for val in row:
                    if val is None:
                        cells_xml.append('<table:table-cell/>')
                    else:
                        val_str = str(val)
                        try:
                            num = float(val)
                            cells_xml.append(f'<table:table-cell office:value-type="float" office:value="{num}"><text:p>{html.escape(val_str)}</text:p></table:table-cell>')
                        except (ValueError, TypeError):
                            cells_xml.append(f'<table:table-cell office:value-type="string"><text:p>{html.escape(val_str)}</text:p></table:table-cell>')
                rows_xml.append(f'<table:table-row>{"".join(cells_xml)}</table:table-row>')
            sheets_xml.append(f'<table:table table:name="{html.escape(s_name)}">{"".join(rows_xml)}</table:table>')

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

