"""
Multi-Writer — CellMatrix & NodeStream: Core Tabular Dataset Model & Safe I/O
==============================================================================
Module:       multi_writer.data_studio.dataset
Layer:        Data Studio — CellMatrix / NodeStream / StrataSQL Core Model
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (csv, zipfile, xml.etree, sqlite3, ast);
              optional `pyarrow` or `duckdb` for `.parquet` loading

Purpose:
    Defines the canonical in-memory `TabularDataset`, `ColumnMetadata`, bounded
    arithmetic evaluator `safe_eval_arithmetic`, and zero-dependency
    `TabularDataLoader` for `.csv`, `.tsv`, `.xlsx`, read-only SQLite, and
    optional `.parquet` files shared across all Data Studio engines.

Security & Rootless Invariants:
    - Zero dynamic code evaluation: `safe_eval_arithmetic` parses finite
      arithmetic ASTs while blocking `**` DoS, deep trees, and bool literals.
    - `.xlsx` reading enforces Zip-Slip and Zip-Bomb (50 MiB / 200x) guards;
      SQLite loads strictly via `?mode=ro` URI and `sqlite_master` validation.

Key Exports:
    - `safe_eval_arithmetic`, `ColumnMetadata`, `TabularDataset`,
      `TabularDataLoader`
"""

import os
import ast
import csv
import io
import json
import math
import operator
import posixpath
import re
import html
import struct
import zipfile
import zlib
import xml.etree.ElementTree as ET
from typing import List, Dict, Any, Optional, Tuple, Callable
from dataclasses import dataclass
from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write, atomic_write_bytes

_logger = get_logger("data_studio.dataset")
MAX_RANGE_CELLS = 50_000
_MAX_EXCEL_ROWS = 1_048_576
_MAX_EXCEL_COLS = 16_384
_MAX_EXCEL_DENSE_CELLS = 5_000_000
_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_XML_XXE_RE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_XML_XXE_TEXT_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


def _assert_no_xml_xxe(xml_bytes: bytes, member_name: str = "XML") -> None:
    """Fail-closed guard blocking XML <!DOCTYPE / <!ENTITY (XXE & Billion-Laughs) across UTF-8/16/32 + NUL-stripped bytes."""
    if not xml_bytes:
        return
    if _XML_XXE_RE.search(xml_bytes):
        raise ValueError(
            f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in XLSX member {member_name!r}."
        )
    if b"\x00" in xml_bytes and _XML_XXE_RE.search(xml_bytes.replace(b"\x00", b"")):
        raise ValueError(
            f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in XLSX member {member_name!r}."
        )
    for enc in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
        if _XML_XXE_TEXT_RE.search(xml_bytes.decode(enc, errors="replace")):
            raise ValueError(
                f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in XLSX member {member_name!r}."
            )
        if enc.startswith("utf-16") and len(xml_bytes) > 1:
            if _XML_XXE_TEXT_RE.search(xml_bytes[1:].decode(enc, errors="replace")):
                raise ValueError(
                    f"Forbidden XML DTD/ENTITY declaration (XXE/Billion-Laughs) blocked in XLSX member {member_name!r}."
                )
_STRICT_NUMERIC_STR_RE = re.compile(
    r"^[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$"
)


class _DatasetRangeLimitError(Exception):
    """Raised when a dataset formula range exceeds MAX_RANGE_CELLS."""


# Whitelisted arithmetic AST operators only: ast.Pow (**) is deliberately omitted
# to prevent CPU/memory exhaustion attacks such as 9**9**9.
_SAFE_ARITH_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_SAFE_ARITH_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_CALC_FIELD_FUNCTIONS = frozenset({
    "IF",
    "ABS",
    "ROUND",
    "LOG",
    "LOG10",
    "SQRT",
    "MIN",
    "MAX",
    "LEN",
    "UPPER",
    "LOWER",
    "COALESCE",
})
_CALC_FIELD_MAX_DEPTH = 64
_CALC_FIELD_MAX_EXP = 1000.0
_CALC_FIELD_MAX_LOG10 = 308.0
_INFER_SAMPLE_MAX = 2000
_NULL_SENTINELS = frozenset((None, "", "NA", "NaN", "null"))
_BOOL_STRS = frozenset(("true", "false", "yes", "no"))
_DATE_RE = re.compile(
    r"^(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2}-\d{1,2}-\d{4}|\d{4}/\d{1,2}/\d{1,2})$"
)
_FORMULA_FUNC_RE = re.compile(r"^(SUM|AVERAGE|MEAN|MIN|MAX|COUNT)\(([A-Za-z0-9:$]+)\)$", re.IGNORECASE)
_CELL_COORD_RE = re.compile(r"^\$?([A-Za-z]+)\$?([0-9]+)$")
_CELL_COORD_ANY_RE = re.compile(r"\$?[A-Za-z]+\$?[0-9]+")


def safe_eval_arithmetic(expr: str, max_depth: int = 64) -> float:
    """
    Safely evaluates a pure numeric arithmetic expression using ast.parse(mode='eval').
    Strictly permits numeric literals, +, -, *, /, unary +, unary -, and parentheses.
    Explicitly blocks exponentiation (** / ast.Pow), names, calls, attributes, and deep ASTs.
    """
    if not isinstance(expr, str):
        raise ValueError("Expression must be a string")
    expr_s = expr.strip()
    if not expr_s or len(expr_s) > 4096:
        raise ValueError("Expression is empty or exceeds maximum length")
    # Reject '**' and cap nesting depth BEFORE ast.parse so deeply nested
    # expressions cannot trigger CPython parser recursion failures.
    if "**" in expr_s:
        raise ValueError("Exponentiation operator '**' is disallowed")

    # Guard parenthesis nesting before invoking Python's parser
    paren_depth = 0
    for ch in expr_s:
        if ch == "(":
            paren_depth += 1
            if paren_depth > max_depth:
                raise ValueError("Expression exceeds maximum parenthesis depth")
        elif ch == ")":
            paren_depth -= 1
            if paren_depth < 0:
                raise ValueError("Unbalanced parentheses in expression")
    if paren_depth != 0:
        raise ValueError("Unbalanced parentheses in expression")

    tree = ast.parse(expr_s, mode="eval")

    def _eval_node(node: ast.AST, depth: int) -> float:
        if depth > max_depth:
            raise ValueError("Arithmetic expression exceeds maximum AST depth")
        if isinstance(node, ast.Expression):
            return _eval_node(node.body, depth + 1)
        if isinstance(node, ast.Constant):
            # Explicitly reject bool because bool subclasses int in Python.
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise ValueError(f"Unsupported literal type: {type(node.value).__name__}")
            val = float(node.value)
            if not math.isfinite(val):
                raise ValueError("Non-finite numeric literal")
            return val
        if isinstance(node, ast.UnaryOp):
            op_fn = _SAFE_ARITH_UNARY_OPS.get(type(node.op))
            if op_fn is None:
                raise ValueError(f"Unsupported unary operator: {type(node.op).__name__}")
            return op_fn(_eval_node(node.operand, depth + 1))
        if isinstance(node, ast.BinOp):
            op_fn = _SAFE_ARITH_BIN_OPS.get(type(node.op))
            if op_fn is None:
                raise ValueError(f"Unsupported binary operator: {type(node.op).__name__}")
            left = _eval_node(node.left, depth + 1)
            right = _eval_node(node.right, depth + 1)
            if isinstance(node.op, ast.Div) and right == 0.0:
                raise ZeroDivisionError("Division by zero in formula")
            res = op_fn(left, right)
            if not math.isfinite(res):
                raise OverflowError("Arithmetic result overflowed")
            return res
        raise ValueError(f"Disallowed AST node: {type(node).__name__}")

    return _eval_node(tree, 0)


@dataclass
class ColumnMetadata:
    name: str
    data_type: str  # 'numeric', 'text', 'date', 'boolean'
    total_count: int
    null_count: int
    unique_count: int
    min_val: Optional[float] = None
    max_val: Optional[float] = None
    mean: Optional[float] = None
    median: Optional[float] = None
    std_dev: Optional[float] = None

    def summary_string(self) -> str:
        if self.data_type == "numeric":
            mn = f"{self.min_val:.2f}" if self.min_val is not None else "-"
            mx = f"{self.max_val:.2f}" if self.max_val is not None else "-"
            avg = f"{self.mean:.2f}" if self.mean is not None else "-"
            med = f"{self.median:.2f}" if self.median is not None else "-"
            return f"Numeric (n={self.total_count}, null={self.null_count}) | Min: {mn}, Max: {mx}, Mean: {avg}, Median: {med}"
        else:
            return f"{self.data_type.capitalize()} (n={self.total_count}, null={self.null_count}, unique={self.unique_count})"


class TabularDataset:
    """In-memory representation of a tabular dataset with analytical operations."""

    def __init__(self, name: str, columns: List[str], rows: List[List[Any]]):
        self.name = name
        self.columns = list(columns)
        self.rows = [list(r) for r in rows]
        self.col_types: Dict[str, str] = {}
        self._stats_cache: Dict[str, ColumnMetadata] = {}
        self._undo_stack: List[Tuple[List[str], List[List[Any]]]] = []
        self._redo_stack: List[Tuple[List[str], List[List[Any]]]] = []
        self._max_history: int = 50
        self._infer_column_types()

    def _push_undo_state(self) -> None:
        """Captures a deep snapshot of current schema and rows for undo/redo."""
        snap = (list(self.columns), [list(r) for r in self.rows])
        self._undo_stack.append(snap)
        # Cap history at _max_history snapshots and invalidate redo branch on new edits.
        if len(self._undo_stack) > self._max_history:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def can_undo(self) -> bool:
        return len(self._undo_stack) > 0

    def can_redo(self) -> bool:
        return len(self._redo_stack) > 0

    def undo(self) -> bool:
        """Restores the previous dataset state from the undo stack."""
        if not self._undo_stack:
            return False
        self._redo_stack.append((list(self.columns), [list(r) for r in self.rows]))
        cols, rows = self._undo_stack.pop()
        self.columns = cols
        self.rows = rows
        self._infer_column_types()
        return True

    def redo(self) -> bool:
        """Re-applies an undone dataset state from the redo stack."""
        if not self._redo_stack:
            return False
        self._undo_stack.append((list(self.columns), [list(r) for r in self.rows]))
        cols, rows = self._redo_stack.pop()
        self.columns = cols
        self.rows = rows
        self._infer_column_types()
        return True

    _VALID_COL_TYPES = ("numeric", "text", "date", "boolean")

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def col_count(self) -> int:
        return len(self.columns)

    def to_dict(self) -> Dict[str, Any]:
        """Serializes the dataset to a JSON-safe dictionary preserving schema, rows, and column types."""
        def _safe_val(v: Any) -> Any:
            if v is None or isinstance(v, (bool, int, str)):
                return v
            if isinstance(v, float):
                # Map NaN/Inf to None for strict RFC 8259 JSON compatibility.
                return v if math.isfinite(v) else None
            return str(v)

        return {
            "name": str(self.name) if self.name is not None else "Dataset",
            "columns": [str(c) for c in self.columns],
            "rows": [
                [_safe_val(v) for v in (r if isinstance(r, (list, tuple)) else [r])]
                for r in self.rows
            ],
            "col_types": dict(self.col_types),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TabularDataset":
        """Deserializes a TabularDataset from a dictionary, handling missing/malformed fields safely."""
        if not isinstance(data, dict):
            return cls("Dataset", [], [])

        raw_name = data.get("name")
        if isinstance(raw_name, str) and raw_name.strip():
            name = raw_name
        elif raw_name is not None and str(raw_name).strip():
            name = str(raw_name)
        else:
            name = "Dataset"

        raw_cols = data.get("columns")
        columns: List[str] = (
            [str(c) for c in raw_cols] if isinstance(raw_cols, (list, tuple)) else []
        )

        raw_rows = data.get("rows")
        clean_rows: List[List[Any]] = []
        if isinstance(raw_rows, (list, tuple)):
            num_cols = len(columns)
            for r in raw_rows:
                if isinstance(r, (list, tuple)):
                    row_vals = list(r)
                    if num_cols > 0:
                        if len(row_vals) < num_cols:
                            row_vals.extend([""] * (num_cols - len(row_vals)))
                        elif len(row_vals) > num_cols:
                            row_vals = row_vals[:num_cols]
                    clean_rows.append(row_vals)
                elif isinstance(r, dict) and num_cols > 0:
                    clean_rows.append([r.get(c, "") for c in columns])

        ds = cls(name, columns, clean_rows)

        raw_types = data.get("col_types")
        if isinstance(raw_types, dict):
            for col, ctype in raw_types.items():
                if col in ds.columns and isinstance(ctype, str) and ctype in cls._VALID_COL_TYPES:
                    ds.col_types[col] = ctype
            ds._stats_cache.clear()

        return ds

    def _infer_column_types(self):
        """Infers data types for each column based on up to 2,000 evenly-spaced non-empty values."""
        self.col_types.clear()
        self._stats_cache.clear()
        rows = self.rows
        n_rows = len(rows)
        null_sentinels = _NULL_SENTINELS
        bool_strs = _BOOL_STRS
        date_match = _DATE_RE.match
        max_sample = _INFER_SAMPLE_MAX

        # Use strided sampling capped at _INFER_SAMPLE_MAX (2,000 rows) so type
        # inference stays O(1)-bounded on 100k+ row tables instead of scanning every row.
        if n_rows <= max_sample:
            sample_indices = range(n_rows)
            strided = False
        else:
            step = max(1, n_rows // max_sample)
            sample_indices = range(0, n_rows, step)
            strided = True

        for idx, col in enumerate(self.columns):
            sample_vals: List[Any] = []
            for ri in sample_indices:
                r = rows[ri]
                if idx < len(r):
                    v = r[idx]
                    if v not in null_sentinels:
                        sample_vals.append(v)
                        if len(sample_vals) >= max_sample:
                            break

            # Fallback for very sparse columns when strided scan finds few non-null entries
            if strided and len(sample_vals) < 64:
                sample_vals = []
                for r in rows:
                    if idx < len(r):
                        v = r[idx]
                        if v not in null_sentinels:
                            sample_vals.append(v)
                            if len(sample_vals) >= max_sample:
                                break

            if not sample_vals:
                self.col_types[col] = "text"
                continue

            num_numeric = 0
            num_bool = 0
            num_date = 0
            for v in sample_vals:
                # Check bool BEFORE (int, float) because Python's bool subclasses int;
                # reversing the order would misclassify boolean columns as numeric.
                if isinstance(v, bool):
                    num_bool += 1
                elif isinstance(v, (int, float)):
                    if math.isfinite(float(v)):
                        num_numeric += 1
                elif isinstance(v, str):
                    clean = v.strip()
                    if not clean:
                        continue
                    if clean.lower() in bool_strs:
                        num_bool += 1
                    elif self._is_numeric_str(clean):
                        num_numeric += 1
                    elif clean[0].isdigit() and date_match(clean):
                        num_date += 1

            # 70% majority threshold tolerates occasional dirty/sentinel entries
            # without collapsing an otherwise numeric, boolean, or date column to text.
            total = len(sample_vals)
            if num_numeric / total >= 0.7:
                self.col_types[col] = "numeric"
            elif num_bool / total >= 0.7:
                self.col_types[col] = "boolean"
            elif num_date / total >= 0.7:
                self.col_types[col] = "date"
            else:
                self.col_types[col] = "text"

    @staticmethod
    def _is_numeric_str(s: str) -> bool:
        clean = s.strip()
        if not clean or not _STRICT_NUMERIC_STR_RE.match(clean):
            return False
        try:
            fv = float(clean if "," not in clean else clean.replace(",", ""))
            return math.isfinite(fv)
        except ValueError:
            return False

    @staticmethod
    def _is_date_str(s: str) -> bool:
        # Check standard date patterns: YYYY-MM-DD, MM/DD/YYYY, etc.
        return bool(s and s[0].isdigit() and _DATE_RE.match(s))

    def get_column_values(self, col_name: str) -> List[Any]:
        if col_name not in self.columns:
            return []
        idx = self.columns.index(col_name)
        return [r[idx] if idx < len(r) else None for r in self.rows]

    def get_numeric_values(self, col_name: str) -> List[float]:
        raw_vals = self.get_column_values(col_name)
        nums = []
        for v in raw_vals:
            if v is None or isinstance(v, bool):
                continue
            if isinstance(v, (int, float)):
                fv = float(v)
                if math.isfinite(fv):
                    nums.append(fv)
            elif isinstance(v, str):
                try:
                    fv = float(v.replace(",", "").strip())
                    if math.isfinite(fv):
                        nums.append(fv)
                except ValueError as exc:
                    log_suppressed(_logger, f"Skipping non-numeric value in column '{col_name}'", exc)
        return nums

    def get_stats(self, col_name: str, ddof: int = 1) -> ColumnMetadata:
        eff_ddof = max(0, int(ddof))
        cache_key: Any = col_name if eff_ddof == 1 else (col_name, eff_ddof)
        if cache_key in self._stats_cache:
            return self._stats_cache[cache_key]

        vals = self.get_column_values(col_name)
        col_type = self.col_types.get(col_name, "text")
        null_count = 0
        unique_keys = set()
        for v in vals:
            is_missing = False
            if v is None:
                is_missing = True
            elif isinstance(v, float) and math.isnan(v):
                is_missing = True
            elif isinstance(v, str) and v.strip().lower() in ("", "na", "nan", "null", "none"):
                is_missing = True
            if is_missing:
                null_count += 1
            if v is not None:
                if isinstance(v, float) and math.isnan(v):
                    continue
                try:
                    hash(v)
                    unique_keys.add(v)
                except TypeError:
                    unique_keys.add(("__unhashable__", repr(v)))
        unique_count = len(unique_keys)
        total_count = len(vals)

        if col_type == "numeric":
            nums = self.get_numeric_values(col_name)
            if nums:
                min_v = min(nums)
                max_v = max(nums)
                mean_v = sum(nums) / len(nums)
                sorted_nums = sorted(nums)
                n = len(sorted_nums)
                median_v = (sorted_nums[n // 2] if n % 2 == 1 else (sorted_nums[n // 2 - 1] + sorted_nums[n // 2]) / 2.0)
                if n > eff_ddof:
                    variance = sum((x - mean_v) ** 2 for x in nums) / (n - eff_ddof)
                else:
                    variance = 0.0
                std_dev = math.sqrt(variance)
            else:
                min_v = max_v = mean_v = median_v = std_dev = None
            meta = ColumnMetadata(
                name=col_name,
                data_type="numeric",
                total_count=total_count,
                null_count=null_count,
                unique_count=unique_count,
                min_val=min_v,
                max_val=max_v,
                mean=mean_v,
                median=median_v,
                std_dev=std_dev
            )
        else:
            meta = ColumnMetadata(
                name=col_name,
                data_type=col_type,
                total_count=total_count,
                null_count=null_count,
                unique_count=unique_count
            )

        self._stats_cache[cache_key] = meta
        return meta

    def sort_by(self, col_name: str, ascending: bool = True) -> 'TabularDataset':
        if col_name not in self.columns:
            return self
        idx = self.columns.index(col_name)
        is_num = self.col_types.get(col_name) == "numeric"

        # Partition missing/unparseable rows separately so nulls always sink to
        # the bottom regardless of sort direction and never cause mixed-type TypeErrors.
        non_null_rows = []
        null_rows = []
        for row in self.rows:
            if idx >= len(row) or row[idx] is None or row[idx] == "":
                null_rows.append(row)
                continue
            v = row[idx]
            if is_num:
                if isinstance(v, bool):
                    null_rows.append(row)
                    continue
                try:
                    fv = float(str(v).replace(",", ""))
                    if math.isfinite(fv):
                        non_null_rows.append((fv, row))
                    else:
                        null_rows.append(row)
                except ValueError:
                    null_rows.append(row)
            else:
                non_null_rows.append((str(v).lower(), row))

        non_null_rows.sort(key=lambda item: item[0], reverse=not ascending)
        sorted_rows = [item[1] for item in non_null_rows] + null_rows
        return TabularDataset(self.name, self.columns, sorted_rows)

    def filter_rows(self, predicate: Callable[[Dict[str, Any]], bool]) -> 'TabularDataset':
        filtered = []
        for r in self.rows:
            row_dict = {col: (r[i] if i < len(r) else None) for i, col in enumerate(self.columns)}
            if predicate(row_dict):
                filtered.append(r)
        return TabularDataset(f"{self.name} (Filtered)", self.columns, filtered)

    def aggregate(self, group_by_col: str, measure_col: str, agg_func: str = "sum") -> Dict[str, float]:
        """Tableau-style aggregation grouping measure by dimension."""
        if group_by_col not in self.columns:
            return {}

        grp_idx = self.columns.index(group_by_col)
        m_idx = self.columns.index(measure_col) if measure_col in self.columns else -1

        groups: Dict[str, List[float]] = {}
        for r in self.rows:
            g_val = str(r[grp_idx]) if grp_idx < len(r) and r[grp_idx] is not None else "(Blank)"
            if g_val not in groups:
                groups[g_val] = []
            
            if agg_func == "count":
                groups[g_val].append(1.0)
            elif m_idx >= 0 and m_idx < len(r):
                raw = r[m_idx]
                if not isinstance(raw, bool):
                    try:
                        val = float(str(raw).replace(",", "").strip())
                        if math.isfinite(val):
                            groups[g_val].append(val)
                    except (ValueError, TypeError) as exc:
                        log_suppressed(_logger, f"Skipping non-numeric aggregate value in '{measure_col}'", exc)

        result = {}
        for k, vals in groups.items():
            if not vals:
                result[k] = 0.0
                continue
            if agg_func == "sum":
                result[k] = sum(vals)
            elif agg_func == "mean":
                result[k] = sum(vals) / len(vals)
            elif agg_func == "median":
                s = sorted(vals)
                n = len(s)
                result[k] = s[n // 2] if n % 2 == 1 else (s[n // 2 - 1] + s[n // 2]) / 2.0
            elif agg_func == "min":
                result[k] = min(vals)
            elif agg_func == "max":
                result[k] = max(vals)
            elif agg_func == "count":
                result[k] = float(len(vals))
            else:
                result[k] = sum(vals)
        return result

    def cross_tabulate(self, row_dim: str, col_dim: str, measure_col: Optional[str] = None, agg_func: str = "count") -> Tuple[List[str], List[str], List[List[float]]]:
        """Produces a 2D cross-tabulation matrix for Tableau Heatmaps and pivot tables."""
        if row_dim not in self.columns or col_dim not in self.columns:
            return [], [], []

        r_idx = self.columns.index(row_dim)
        c_idx = self.columns.index(col_dim)
        m_idx = self.columns.index(measure_col) if measure_col and measure_col in self.columns else -1

        row_headers = sorted(list(set(
            str(r[r_idx]) if r_idx < len(r) and r[r_idx] is not None else "(Blank)"
            for r in self.rows
        )))
        col_headers = sorted(list(set(
            str(r[c_idx]) if c_idx < len(r) and r[c_idx] is not None else "(Blank)"
            for r in self.rows
        )))

        cell_buckets: Dict[Tuple[str, str], List[float]] = {}
        for r in self.rows:
            rh = str(r[r_idx]) if r_idx < len(r) and r[r_idx] is not None else "(Blank)"
            ch = str(r[c_idx]) if c_idx < len(r) and r[c_idx] is not None else "(Blank)"
            key = (rh, ch)
            if key not in cell_buckets:
                cell_buckets[key] = []
            if agg_func == "count" or m_idx == -1:
                cell_buckets[key].append(1.0)
            elif m_idx < len(r):
                raw_m = r[m_idx]
                if not isinstance(raw_m, bool):
                    try:
                        fv = float(str(raw_m).replace(",", "").strip())
                        if math.isfinite(fv):
                            cell_buckets[key].append(fv)
                    except (ValueError, TypeError) as exc:
                        log_suppressed(_logger, f"Skipping non-numeric cross_tabulate value in '{measure_col}'", exc)

        matrix: List[List[float]] = []
        for rh in row_headers:
            row_vals = []
            for ch in col_headers:
                vals = cell_buckets.get((rh, ch), [])
                if not vals:
                    row_vals.append(0.0)
                elif agg_func == "mean":
                    row_vals.append(sum(vals) / len(vals))
                elif agg_func == "sum":
                    row_vals.append(sum(vals))
                elif agg_func == "min":
                    row_vals.append(min(vals))
                elif agg_func == "max":
                    row_vals.append(max(vals))
                else:
                    row_vals.append(float(len(vals)))
            matrix.append(row_vals)

        return row_headers, col_headers, matrix

    def head(self, n: int = 10) -> 'TabularDataset':
        return TabularDataset(f"{self.name} (Top {n})", self.columns, self.rows[:n])

    def set_cell(self, row_idx: int, col_idx: int, value: Any):
        """Sets a cell's value and invalidates cached column stats."""
        if 0 <= row_idx < len(self.rows) and 0 <= col_idx < len(self.columns):
            self._push_undo_state()
            row = self.rows[row_idx]
            if len(row) <= col_idx:
                row.extend([""] * (col_idx - len(row) + 1))
            row[col_idx] = value
            self._stats_cache.clear()

    def add_row(self, row_values: Optional[List[Any]] = None, at_index: Optional[int] = None):
        """Appends or inserts a new row in the dataset."""
        self._push_undo_state()
        if row_values is None:
            new_r = ["" for _ in range(len(self.columns))]
        else:
            new_r = list(row_values)
            while len(new_r) < len(self.columns):
                new_r.append("")
            new_r = new_r[:len(self.columns)]

        if at_index is not None and 0 <= at_index <= len(self.rows):
            self.rows.insert(at_index, new_r)
        else:
            self.rows.append(new_r)
        self._stats_cache.clear()

    def delete_row(self, row_idx: int) -> bool:
        """Deletes a row by index."""
        if 0 <= row_idx < len(self.rows):
            self._push_undo_state()
            self.rows.pop(row_idx)
            self._stats_cache.clear()
            return True
        return False

    def add_column(self, col_name: str, default_value: Any = "", col_type: str = "text"):
        """Adds a new column to the dataset."""
        self._push_undo_state()
        name = col_name.strip() or f"Col_{len(self.columns)+1}"
        if name in self.columns:
            name = f"{name}_{len(self.columns)+1}"
        self.columns.append(name)
        self.col_types[name] = col_type
        for r in self.rows:
            r.append(default_value)
        self._stats_cache.clear()

    def delete_column(self, col_name: str) -> bool:
        """Removes a column from the dataset."""
        if col_name in self.columns and len(self.columns) > 1:
            self._push_undo_state()
            idx = self.columns.index(col_name)
            self.columns.pop(idx)
            self.col_types.pop(col_name, None)
            for r in self.rows:
                if idx < len(r):
                    r.pop(idx)
            self._stats_cache.clear()
            return True
        return False

    def rename_column(self, old_name: str, new_name: str) -> bool:
        """Renames an existing column."""
        if old_name in self.columns and new_name.strip() and new_name not in self.columns:
            self._push_undo_state()
            idx = self.columns.index(old_name)
            self.columns[idx] = new_name.strip()
            if old_name in self.col_types:
                self.col_types[new_name.strip()] = self.col_types.pop(old_name)
            self._stats_cache.clear()
            return True
        return False

    # ------------------------------------------------------------------
    # Clean-Room Data Wrangling: Join, Pivot, Melt, GroupBy, Calc, Impute
    # ------------------------------------------------------------------
    @staticmethod
    def _is_missing_value(v: Any) -> bool:
        if v is None or v == "":
            return True
        if isinstance(v, float) and not math.isfinite(v):
            return True
        if isinstance(v, str) and v.strip().lower() in ("na", "nan", "null", "none"):
            return True
        return False

    @staticmethod
    def _to_float_or_none(v: Any) -> Optional[float]:
        if v is None or isinstance(v, bool):
            return None
        if isinstance(v, (int, float)):
            fv = float(v)
            return fv if math.isfinite(fv) else None
        if isinstance(v, str):
            s = v.replace(",", "").strip()
            if not s:
                return None
            try:
                fv = float(s)
                return fv if math.isfinite(fv) else None
            except ValueError:
                return None
        return None

    @staticmethod
    def _aggregate_list(vals: List[float], func: str) -> Optional[float]:
        if not vals:
            return 0.0 if func == "count" else None
        fn = (func or "mean").lower()
        if fn == "sum":
            return sum(vals)
        if fn in ("mean", "avg", "average"):
            return sum(vals) / len(vals)
        if fn == "median":
            s = sorted(vals)
            n = len(s)
            return s[n // 2] if n % 2 == 1 else 0.5 * (s[n // 2 - 1] + s[n // 2])
        if fn == "min":
            return min(vals)
        if fn == "max":
            return max(vals)
        if fn == "count":
            return float(len(vals))
        if fn in ("std", "stdev", "sd"):
            if len(vals) < 2:
                return 0.0
            m = sum(vals) / len(vals)
            return math.sqrt(sum((x - m) ** 2 for x in vals) / (len(vals) - 1))
        if fn == "first":
            return vals[0]
        return sum(vals) / len(vals)

    def join(
        self,
        other: "TabularDataset",
        on: Any,
        how: str = "inner",
        suffixes: Tuple[str, str] = ("", "_right"),
    ) -> "TabularDataset":
        """Relational join (inner, left, right, full/outer) on a shared key or (left_key, right_key)."""
        if isinstance(on, (tuple, list)) and len(on) == 2:
            left_key, right_key = str(on[0]), str(on[1])
        else:
            left_key = right_key = str(on)

        if left_key not in self.columns:
            raise KeyError(f"Join key {left_key!r} not found in left dataset.")
        if right_key not in other.columns:
            raise KeyError(f"Join key {right_key!r} not found in right dataset.")

        mode = (how or "inner").strip().lower()
        if mode == "outer":
            mode = "full"
        if mode not in ("inner", "left", "right", "full"):
            raise ValueError(f"Unsupported join type: {how!r}")

        lk_idx = self.columns.index(left_key)
        rk_idx = other.columns.index(right_key)

        right_keep_indices = [i for i in range(len(other.columns)) if i != rk_idx]
        left_cols_out = list(self.columns)
        right_cols_out: List[str] = []
        for idx in right_keep_indices:
            cname = other.columns[idx]
            if cname in left_cols_out:
                right_cols_out.append(f"{cname}{suffixes[1]}")
            else:
                right_cols_out.append(cname)
        out_cols = left_cols_out + right_cols_out

        # Index right rows preserving order
        right_index: Dict[str, List[List[Any]]] = {}
        right_keys_order: List[str] = []
        for r in other.rows:
            k = "" if rk_idx >= len(r) or r[rk_idx] is None else str(r[rk_idx]).strip()
            if k not in right_index:
                right_index[k] = []
                right_keys_order.append(k)
            right_index[k].append(r)

        matched_r_keys = set()
        out_rows: List[List[Any]] = []
        n_left = len(self.columns)

        for lr in self.rows:
            l_padded = list(lr) + [None] * max(0, n_left - len(lr))
            lk = "" if lk_idx >= len(l_padded) or l_padded[lk_idx] is None else str(l_padded[lk_idx]).strip()
            if lk in right_index:
                matched_r_keys.add(lk)
                for rr in right_index[lk]:
                    r_part = [rr[i] if i < len(rr) else None for i in right_keep_indices]
                    out_rows.append(l_padded[:n_left] + r_part)
            elif mode in ("left", "full"):
                out_rows.append(l_padded[:n_left] + [None] * len(right_keep_indices))

        if mode in ("right", "full"):
            for rk in right_keys_order:
                if rk in matched_r_keys:
                    continue
                for rr in right_index[rk]:
                    empty_left: List[Any] = [None] * n_left
                    # Preserve the right-side join key in the unified key column
                    # instead of leaving the key cell None on unmatched right rows.
                    empty_left[lk_idx] = rr[rk_idx] if rk_idx < len(rr) else None
                    r_part = [rr[i] if i < len(rr) else None for i in right_keep_indices]
                    out_rows.append(empty_left + r_part)

        return TabularDataset(f"{self.name}_{mode}_join_{other.name}", out_cols, out_rows)

    def pivot(
        self,
        index: str,
        columns: str,
        values: str,
        agg: str = "mean",
        fill_value: Any = None,
    ) -> "TabularDataset":
        """Pivots long-format rows into a wide table indexed by ``index`` with columns from ``columns``."""
        for req in (index, columns, values):
            if req not in self.columns:
                raise KeyError(f"Pivot column {req!r} not found in dataset.")

        idx_i = self.columns.index(index)
        col_i = self.columns.index(columns)
        val_i = self.columns.index(values)

        row_keys: List[str] = []
        col_keys: List[str] = []
        buckets: Dict[Tuple[str, str], List[float]] = {}
        raw_buckets: Dict[Tuple[str, str], List[Any]] = {}

        for r in self.rows:
            rk = str(r[idx_i]) if idx_i < len(r) and r[idx_i] is not None else ""
            ck = str(r[col_i]) if col_i < len(r) and r[col_i] is not None else ""
            if rk not in row_keys:
                row_keys.append(rk)
            if ck not in col_keys:
                col_keys.append(ck)
            raw_v = r[val_i] if val_i < len(r) else None
            raw_buckets.setdefault((rk, ck), []).append(raw_v)
            fv = self._to_float_or_none(raw_v)
            if fv is not None:
                buckets.setdefault((rk, ck), []).append(fv)

        out_cols = [index] + col_keys
        out_rows: List[List[Any]] = []
        for rk in row_keys:
            row_vals: List[Any] = [rk]
            for ck in col_keys:
                if agg.lower() == "count":
                    cnt = sum(1 for v in raw_buckets.get((rk, ck), []) if not self._is_missing_value(v))
                    row_vals.append(float(cnt) if cnt > 0 else (fill_value if fill_value is not None else 0.0))
                else:
                    nums = buckets.get((rk, ck), [])
                    if nums:
                        row_vals.append(self._aggregate_list(nums, agg))
                    elif agg.lower() == "first" and raw_buckets.get((rk, ck)):
                        row_vals.append(raw_buckets[(rk, ck)][0])
                    else:
                        row_vals.append(fill_value)
            out_rows.append(row_vals)

        return TabularDataset(f"{self.name}_pivot", out_cols, out_rows)

    def melt(
        self,
        id_vars: List[str],
        value_vars: Optional[List[str]] = None,
        var_name: str = "variable",
        value_name: str = "value",
    ) -> "TabularDataset":
        """Unpivots wide columns into tidy long format."""
        id_list = [id_vars] if isinstance(id_vars, str) else list(id_vars)
        for c in id_list:
            if c not in self.columns:
                raise KeyError(f"id_vars column {c!r} not found in dataset.")

        if value_vars is None:
            val_list = [c for c in self.columns if c not in id_list]
        else:
            val_list = [value_vars] if isinstance(value_vars, str) else list(value_vars)
            for c in val_list:
                if c not in self.columns:
                    raise KeyError(f"value_vars column {c!r} not found in dataset.")

        id_indices = [self.columns.index(c) for c in id_list]
        val_indices = [(c, self.columns.index(c)) for c in val_list]

        out_cols = id_list + [var_name, value_name]
        out_rows: List[List[Any]] = []
        for r in self.rows:
            id_vals = [r[i] if i < len(r) else None for i in id_indices]
            for cname, v_idx in val_indices:
                v = r[v_idx] if v_idx < len(r) else None
                out_rows.append(id_vals + [cname, v])

        return TabularDataset(f"{self.name}_melted", out_cols, out_rows)

    def group_by_agg(
        self,
        group_col: Any,
        agg_specs: Dict[str, Any],
    ) -> "TabularDataset":
        """Groups rows by one or more columns and computes multi-column aggregations."""
        grp_cols = [group_col] if isinstance(group_col, str) else list(group_col)
        for c in grp_cols:
            if c not in self.columns:
                raise KeyError(f"Group column {c!r} not found in dataset.")

        flat_specs: List[Tuple[str, str, str]] = []  # (col, func, out_name)
        for col, spec in agg_specs.items():
            if col not in self.columns:
                raise KeyError(f"Aggregation target column {col!r} not found in dataset.")
            funcs = [spec] if isinstance(spec, str) else list(spec)
            for fn in funcs:
                flat_specs.append((col, fn.lower(), f"{col}_{fn.lower()}"))

        grp_indices = [self.columns.index(c) for c in grp_cols]
        groups: Dict[Tuple[Any, ...], List[List[Any]]] = {}
        key_order: List[Tuple[Any, ...]] = []
        for r in self.rows:
            key = tuple(r[i] if i < len(r) else None for i in grp_indices)
            if key not in groups:
                groups[key] = []
                key_order.append(key)
            groups[key].append(r)

        out_cols = list(grp_cols) + [out_name for _, _, out_name in flat_specs]
        out_rows: List[List[Any]] = []
        for key in key_order:
            g_rows = groups[key]
            row_out = list(key)
            for col, fn, _ in flat_specs:
                ci = self.columns.index(col)
                if fn == "count":
                    cnt = sum(1 for r in g_rows if ci < len(r) and not self._is_missing_value(r[ci]))
                    row_out.append(float(cnt))
                else:
                    nums = [
                        fv for r in g_rows
                        if ci < len(r)
                        for fv in (self._to_float_or_none(r[ci]),)
                        if fv is not None
                    ]
                    row_out.append(self._aggregate_list(nums, fn))
            out_rows.append(row_out)

        return TabularDataset(f"{self.name}_grouped", out_cols, out_rows)

    def add_calculated_column(
        self,
        name: str,
        expr: str,
        *,
        inplace: bool = True,
    ) -> "TabularDataset":
        """
        Computes a new numeric column row-by-row from ``expr`` referencing column names
        (e.g. ``"(Sales - Cost) / Sales"`` or ``"[Unit Price] * Qty"``) strictly via
        ``safe_eval_arithmetic`` — ZERO ``eval()`` or ``exec()``!
        """
        col_name = (name or "").strip()
        if not col_name:
            raise ValueError("Calculated column name cannot be empty.")
        if not isinstance(expr, str) or not expr.strip():
            raise ValueError("Calculated column expression cannot be empty.")

        # Sort column names longest-first so shorter prefixes never shadow longer names
        col_pairs = sorted(
            [(c, i) for i, c in enumerate(self.columns)],
            key=lambda t: len(t[0]),
            reverse=True,
        )
        # Precompile safe substitution patterns
        patterns = [
            (
                re.compile(r"\[" + re.escape(c) + r"\]|(?<![A-Za-z0-9_])" + re.escape(c) + r"(?![A-Za-z0-9_])"),
                i,
            )
            for c, i in col_pairs
        ]

        computed_vals: List[Optional[float]] = []
        for r in self.rows:
            row_expr = expr
            missing_hit = False
            for pat, ci in patterns:
                if pat.search(row_expr):
                    raw_v = r[ci] if ci < len(r) else None
                    fv = self._to_float_or_none(raw_v)
                    if fv is None:
                        missing_hit = True
                        break
                    # Parenthesize substituted numeric values to preserve unary/binary precedence.
                    row_expr = pat.sub(f"({fv})", row_expr)
            if missing_hit:
                computed_vals.append(None)
                continue
            try:
                computed_vals.append(float(safe_eval_arithmetic(row_expr)))
            except (ValueError, ZeroDivisionError, OverflowError, SyntaxError):
                computed_vals.append(None)

        target = self if inplace else TabularDataset(self.name, list(self.columns), [list(r) for r in self.rows])
        if inplace:
            target._push_undo_state()
        if col_name in target.columns:
            c_idx = target.columns.index(col_name)
            for r, val in zip(target.rows, computed_vals):
                while len(r) <= c_idx:
                    r.append(None)
                r[c_idx] = val
        else:
            target.columns.append(col_name)
            for r, val in zip(target.rows, computed_vals):
                r.append(val)
        target._infer_column_types()
        return target

    @staticmethod
    def _rewrite_bracket_column_refs(
        formula: str,
        columns: List[str],
    ) -> Tuple[str, Dict[str, int]]:
        """
        Replaces ``[Column Name]`` references outside string literals with safe
        synthetic AST identifiers, rejecting unknown bracketed names while leaving
        subscript attempts (e.g. ``x[0]``) intact for AST rejection.
        """
        col_to_idx = {c: i for i, c in enumerate(columns)}
        placeholder_map: Dict[str, int] = {}
        out: List[str] = []
        n = len(formula)
        i = 0
        in_quote: Optional[str] = None
        last_nonspace: str = ""

        while i < n:
            ch = formula[i]
            if in_quote is not None:
                out.append(ch)
                if ch == "\\" and i + 1 < n:
                    i += 1
                    out.append(formula[i])
                elif ch == in_quote:
                    in_quote = None
                i += 1
                continue

            if ch in ("'", '"'):
                in_quote = ch
                out.append(ch)
                last_nonspace = ch
                i += 1
                continue

            if ch == "[":
                # If preceded by an identifier or closing delimiter, treat as Python subscript
                # so the strict AST validator rejects it cleanly with ValueError.
                if last_nonspace and (last_nonspace.isalnum() or last_nonspace in ("_", ")", "]")):
                    out.append(ch)
                    last_nonspace = ch
                    i += 1
                    continue
                close_idx = formula.find("]", i + 1)
                if close_idx == -1:
                    raise ValueError("Unclosed '[' in column reference.")
                col_ref = formula[i + 1 : close_idx]
                if col_ref not in col_to_idx:
                    raise ValueError(f"Unknown column reference: [{col_ref}]")
                c_idx = col_to_idx[col_ref]
                placeholder = f"_mwcol_{c_idx}"
                placeholder_map[placeholder] = c_idx
                out.append(placeholder)
                last_nonspace = "0"
                i = close_idx + 1
                continue

            out.append(ch)
            if not ch.isspace():
                last_nonspace = ch
            i += 1

        return "".join(out), placeholder_map

    def add_calculated_field(
        self,
        name: str,
        formula: str,
        *,
        inplace: bool = True,
    ) -> "TabularDataset":
        """
        Evaluates a safe Tableau-style calculated field row-by-row using a strict
        Python ``ast.parse(mode='eval')`` whitelist evaluator (ZERO ``eval()``,
        ZERO ``exec()``, ZERO attribute/dunder/import/lambda access).

        Supports:
            - ``[Column Name]`` bracketed references and bare column identifiers
            - Arithmetic: ``+``, ``-``, ``*``, ``/``, ``//``, ``%``, ``**`` (bounded)
            - Comparisons: ``==``, ``!=``, ``<``, ``<=``, ``>``, ``>=``
            - Boolean logic: ``and``, ``or``, ``not``
            - Pure functions: ``IF``, ``ABS``, ``ROUND``, ``LOG``, ``LOG10``,
              ``SQRT``, ``MIN``, ``MAX``, ``LEN``, ``UPPER``, ``LOWER``, ``COALESCE``
        """
        col_name = (name or "").strip()
        if not col_name:
            raise ValueError("Calculated field name cannot be empty.")
        if not isinstance(formula, str) or not formula.strip():
            raise ValueError("Calculated field formula cannot be empty.")

        raw_formula = formula.strip()
        if raw_formula.startswith("=") and not raw_formula.startswith("=="):
            raw_formula = raw_formula[1:].strip()
        if not raw_formula or len(raw_formula) > 4096:
            raise ValueError("Calculated field formula is empty or exceeds maximum length.")

        rewritten, placeholder_map = self._rewrite_bracket_column_refs(raw_formula, self.columns)
        bare_col_map: Dict[str, int] = {c: i for i, c in enumerate(self.columns)}
        all_col_map: Dict[str, int] = dict(bare_col_map)
        all_col_map.update(placeholder_map)

        # Pre-check parenthesis depth before parsing
        paren_depth = 0
        for ch in rewritten:
            if ch == "(":
                paren_depth += 1
                if paren_depth > _CALC_FIELD_MAX_DEPTH:
                    raise ValueError("Calculated field formula exceeds maximum parenthesis depth.")
            elif ch == ")":
                paren_depth -= 1
                if paren_depth < 0:
                    raise ValueError("Unbalanced parentheses in calculated field formula.")
        if paren_depth != 0:
            raise ValueError("Unbalanced parentheses in calculated field formula.")

        try:
            tree = ast.parse(rewritten, mode="eval")
        except SyntaxError as exc:
            raise ValueError(f"Invalid calculated field syntax: {exc}") from exc

        # Strict static AST whitelist validation BEFORE inspecting any rows
        def _validate_ast(node: ast.AST, depth: int) -> None:
            if depth > _CALC_FIELD_MAX_DEPTH:
                raise ValueError("Calculated field formula exceeds maximum AST depth.")
            if isinstance(node, ast.Expression):
                _validate_ast(node.body, depth + 1)
                return
            if isinstance(node, ast.Constant):
                if isinstance(node.value, (bool, int, str)) or node.value is None:
                    return
                if isinstance(node.value, float):
                    if not math.isfinite(node.value):
                        raise ValueError("Non-finite numeric literal is disallowed.")
                    return
                raise ValueError(f"Unsupported literal type: {type(node.value).__name__}")
            if isinstance(node, ast.Name):
                if not isinstance(node.ctx, ast.Load):
                    raise ValueError("Assignments are disallowed in calculated fields.")
                if "__" in node.id:
                    raise ValueError(f"Disallowed dunder identifier: {node.id!r}")
                if node.id not in all_col_map:
                    raise ValueError(f"Unknown or disallowed identifier: {node.id!r}")
                return
            if isinstance(node, ast.UnaryOp):
                if not isinstance(node.op, (ast.UAdd, ast.USub, ast.Not)):
                    raise ValueError(f"Unsupported unary operator: {type(node.op).__name__}")
                _validate_ast(node.operand, depth + 1)
                return
            if isinstance(node, ast.BinOp):
                if not isinstance(
                    node.op,
                    (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow),
                ):
                    raise ValueError(f"Unsupported binary operator: {type(node.op).__name__}")
                _validate_ast(node.left, depth + 1)
                _validate_ast(node.right, depth + 1)
                return
            if isinstance(node, ast.BoolOp):
                if not isinstance(node.op, (ast.And, ast.Or)):
                    raise ValueError(f"Unsupported boolean operator: {type(node.op).__name__}")
                for v in node.values:
                    _validate_ast(v, depth + 1)
                return
            if isinstance(node, ast.Compare):
                _validate_ast(node.left, depth + 1)
                for op in node.ops:
                    if not isinstance(op, (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
                        raise ValueError(f"Unsupported comparison operator: {type(op).__name__}")
                for comp in node.comparators:
                    _validate_ast(comp, depth + 1)
                return
            if isinstance(node, ast.Call):
                if not isinstance(node.func, ast.Name):
                    raise ValueError("Attribute or dynamic function calls are disallowed.")
                if "__" in node.func.id:
                    raise ValueError(f"Disallowed function name: {node.func.id!r}")
                fn_upper = node.func.id.upper()
                if fn_upper not in _CALC_FIELD_FUNCTIONS:
                    raise ValueError(f"Disallowed function call: {node.func.id!r}")
                if node.keywords:
                    raise ValueError("Keyword arguments are disallowed in calculated fields.")
                for arg in node.args:
                    if isinstance(arg, ast.Starred):
                        raise ValueError("Starred arguments are disallowed in calculated fields.")
                    _validate_ast(arg, depth + 1)
                argc = len(node.args)
                if fn_upper == "IF" and argc != 3:
                    raise ValueError("IF() requires exactly 3 arguments: IF(cond, true_val, false_val).")
                if fn_upper in ("ABS", "LOG10", "SQRT", "LEN", "UPPER", "LOWER") and argc != 1:
                    raise ValueError(f"{fn_upper}() requires exactly 1 argument.")
                if fn_upper in ("ROUND", "LOG") and argc not in (1, 2):
                    raise ValueError(f"{fn_upper}() requires 1 or 2 arguments.")
                if fn_upper in ("MIN", "MAX", "COALESCE") and argc < 1:
                    raise ValueError(f"{fn_upper}() requires at least 1 argument.")
                return
            raise ValueError(f"Disallowed construct in calculated field: {type(node).__name__}")

        _validate_ast(tree, 0)

        def _num_val(v: Any) -> float:
            if v is None or isinstance(v, bool):
                raise TypeError("Numeric operation received missing or boolean value")
            fv = float(v)
            if not math.isfinite(fv):
                raise OverflowError("Non-finite numeric value")
            return fv

        def _safe_pow(base_v: Any, exp_v: Any) -> float:
            b = _num_val(base_v)
            e = _num_val(exp_v)
            if abs(e) > _CALC_FIELD_MAX_EXP:
                raise OverflowError("Exponent exceeds safe limit")
            if b == 0.0 and e < 0.0:
                raise ZeroDivisionError("Zero raised to negative power")
            if b < 0.0 and not e.is_integer():
                raise ValueError("Negative base with fractional exponent")
            abs_b = abs(b)
            if abs_b > 1.0 and e > 0.0 and (e * math.log10(abs_b)) > _CALC_FIELD_MAX_LOG10:
                raise OverflowError("Exponentiation overflow")
            if 0.0 < abs_b < 1.0 and e < 0.0 and (abs(e) * abs(math.log10(abs_b))) > _CALC_FIELD_MAX_LOG10:
                raise OverflowError("Exponentiation overflow")
            res = math.pow(abs_b, e)
            if b < 0.0 and int(e) % 2 != 0:
                res = -res
            if not math.isfinite(res):
                raise OverflowError("Exponentiation overflow")
            return res

        def _compare_pair(op: ast.cmpop, left: Any, right: Any) -> bool:
            if isinstance(op, ast.Eq):
                return left == right
            if isinstance(op, ast.NotEq):
                return left != right
            if left is None or right is None:
                return False
            if isinstance(left, (int, float)) and not isinstance(left, bool) and isinstance(right, (int, float)) and not isinstance(right, bool):
                a_cmp: Any = float(left)
                b_cmp: Any = float(right)
            else:
                a_cmp = str(left)
                b_cmp = str(right)
            if isinstance(op, ast.Lt):
                return a_cmp < b_cmp
            if isinstance(op, ast.LtE):
                return a_cmp <= b_cmp
            if isinstance(op, ast.Gt):
                return a_cmp > b_cmp
            if isinstance(op, ast.GtE):
                return a_cmp >= b_cmp
            return False

        def _eval_node(node: ast.AST, env: Dict[str, Any]) -> Any:
            if isinstance(node, ast.Expression):
                return _eval_node(node.body, env)
            if isinstance(node, ast.Constant):
                return node.value
            if isinstance(node, ast.Name):
                return env[node.id]
            if isinstance(node, ast.UnaryOp):
                val = _eval_node(node.operand, env)
                if isinstance(node.op, ast.Not):
                    return not bool(val)
                fv = _num_val(val)
                return fv if isinstance(node.op, ast.UAdd) else -fv
            if isinstance(node, ast.BoolOp):
                if isinstance(node.op, ast.And):
                    res: Any = True
                    for v_node in node.values:
                        res = _eval_node(v_node, env)
                        if not res:
                            return False
                    return bool(res)
                res = False
                for v_node in node.values:
                    res = _eval_node(v_node, env)
                    if res:
                        return True
                return False
            if isinstance(node, ast.Compare):
                left = _eval_node(node.left, env)
                for op, comp_node in zip(node.ops, node.comparators):
                    right = _eval_node(comp_node, env)
                    if not _compare_pair(op, left, right):
                        return False
                    left = right
                return True
            if isinstance(node, ast.BinOp):
                left = _eval_node(node.left, env)
                right = _eval_node(node.right, env)
                if isinstance(node.op, ast.Add) and isinstance(left, str) and isinstance(right, str):
                    return left + right
                if isinstance(node.op, ast.Pow):
                    return _safe_pow(left, right)
                a = _num_val(left)
                b = _num_val(right)
                if isinstance(node.op, ast.Add):
                    res_num = a + b
                elif isinstance(node.op, ast.Sub):
                    res_num = a - b
                elif isinstance(node.op, ast.Mult):
                    res_num = a * b
                elif isinstance(node.op, ast.Div):
                    if b == 0.0:
                        raise ZeroDivisionError("Division by zero")
                    res_num = a / b
                elif isinstance(node.op, ast.FloorDiv):
                    if b == 0.0:
                        raise ZeroDivisionError("Floor division by zero")
                    res_num = a // b
                elif isinstance(node.op, ast.Mod):
                    if b == 0.0:
                        raise ZeroDivisionError("Modulo by zero")
                    res_num = a % b
                else:
                    raise ValueError(f"Unsupported binary operator: {type(node.op).__name__}")
                if not math.isfinite(res_num):
                    raise OverflowError("Arithmetic overflow")
                return res_num
            if isinstance(node, ast.Call):
                if not isinstance(node.func, ast.Name):
                    raise ValueError("Attribute or dynamic function calls are disallowed.")
                fn = node.func.id.upper()
                if fn == "IF":
                    cond = _eval_node(node.args[0], env)
                    return _eval_node(node.args[1], env) if bool(cond) else _eval_node(node.args[2], env)
                args_vals = [_eval_node(a_node, env) for a_node in node.args]
                if fn == "COALESCE":
                    for av in args_vals:
                        if av is not None and av != "":
                            return av
                    return None
                if fn == "LEN":
                    return 0 if args_vals[0] is None else len(str(args_vals[0]))
                if fn == "UPPER":
                    return "" if args_vals[0] is None else str(args_vals[0]).upper()
                if fn == "LOWER":
                    return "" if args_vals[0] is None else str(args_vals[0]).lower()
                if fn == "ABS":
                    return abs(_num_val(args_vals[0]))
                if fn == "ROUND":
                    v = _num_val(args_vals[0])
                    if len(args_vals) == 1:
                        return round(v)
                    return round(v, int(_num_val(args_vals[1])))
                if fn == "LOG":
                    v = _num_val(args_vals[0])
                    if v <= 0.0:
                        raise ValueError("LOG domain error: x must be > 0")
                    if len(args_vals) == 1:
                        return math.log(v)
                    base = _num_val(args_vals[1])
                    if base <= 0.0 or base == 1.0:
                        raise ValueError("LOG base domain error")
                    return math.log(v, base)
                if fn == "LOG10":
                    v = _num_val(args_vals[0])
                    if v <= 0.0:
                        raise ValueError("LOG10 domain error: x must be > 0")
                    return math.log10(v)
                if fn == "SQRT":
                    v = _num_val(args_vals[0])
                    if v < 0.0:
                        raise ValueError("SQRT domain error: x must be >= 0")
                    return math.sqrt(v)
                if fn in ("MIN", "MAX"):
                    present = [v for v in args_vals if v is not None]
                    if not present:
                        return None
                    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in present):
                        nums = [float(v) for v in present]
                        return min(nums) if fn == "MIN" else max(nums)
                    strs = [str(v) for v in present]
                    return min(strs) if fn == "MIN" else max(strs)
            raise ValueError(f"Unsupported AST node during evaluation: {type(node).__name__}")

        # Precompute column binding metadata for fast per-row evaluation
        referenced_keys = [
            (key, c_idx, self.col_types.get(self.columns[c_idx], "text"))
            for key, c_idx in all_col_map.items()
        ]

        computed_vals: List[Any] = []
        for row in self.rows:
            row_env: Dict[str, Any] = {}
            for key, ci, ctype in referenced_keys:
                raw_v = row[ci] if ci < len(row) else None
                if self._is_missing_value(raw_v):
                    row_env[key] = None
                elif isinstance(raw_v, bool):
                    row_env[key] = raw_v
                elif ctype == "numeric":
                    fv = self._to_float_or_none(raw_v)
                    row_env[key] = fv if fv is not None else raw_v
                else:
                    row_env[key] = raw_v
            try:
                computed_vals.append(_eval_node(tree, row_env))
            except (ValueError, TypeError, ZeroDivisionError, OverflowError) as exc:
                log_suppressed(_logger, f"Calculated field '{col_name}' row evaluation produced null", exc)
                computed_vals.append(None)

        target = self if inplace else TabularDataset(self.name, list(self.columns), [list(r) for r in self.rows])
        if inplace:
            target._push_undo_state()
        if col_name in target.columns:
            c_idx = target.columns.index(col_name)
            for r, val in zip(target.rows, computed_vals):
                while len(r) <= c_idx:
                    r.append(None)
                r[c_idx] = val
        else:
            target.columns.append(col_name)
            for r, val in zip(target.rows, computed_vals):
                r.append(val)
        target._infer_column_types()
        return target

    def build_pivot_table(
        self,
        index_col: str,
        values_col: str,
        columns_col: Optional[str] = None,
        agg: str = "sum",
        include_totals: bool = True,
    ) -> "TabularDataset":
        """
        Builds a Pivot Table ``TabularDataset`` grouped by ``index_col`` (and
        optionally pivoted across ``columns_col``), aggregating ``values_col``
        using ``sum``, ``mean``, ``count``, ``min``, ``max``, or ``median``,
        with optional row/column Grand Totals.
        """
        if index_col not in self.columns:
            raise KeyError(f"Pivot index column {index_col!r} not found in dataset.")
        if values_col not in self.columns:
            raise KeyError(f"Pivot values column {values_col!r} not found in dataset.")
        has_col_dim = bool(columns_col and str(columns_col).strip() and str(columns_col).strip() != "(None)")
        if has_col_dim and columns_col not in self.columns:
            raise KeyError(f"Pivot columns dimension {columns_col!r} not found in dataset.")

        agg_norm = (agg or "sum").strip().lower()
        if agg_norm in ("avg", "average"):
            agg_norm = "mean"
        if agg_norm not in ("sum", "mean", "count", "min", "max", "median"):
            raise ValueError(
                f"Unsupported pivot aggregation {agg!r}; expected one of sum, mean, count, min, max, median."
            )

        idx_i = self.columns.index(index_col)
        val_i = self.columns.index(values_col)
        col_i = self.columns.index(columns_col) if has_col_dim else -1

        def _agg_bucket(raw_vals: List[Any], num_vals: List[float]) -> Optional[float]:
            if agg_norm == "count":
                return float(sum(1 for v in raw_vals if not self._is_missing_value(v)))
            if not num_vals:
                return 0.0 if agg_norm == "sum" else None
            return self._aggregate_list(num_vals, agg_norm)

        row_keys_set = set()
        col_keys_set = set()
        raw_buckets: Dict[Tuple[str, str], List[Any]] = {}
        num_buckets: Dict[Tuple[str, str], List[float]] = {}
        row_raw_all: Dict[str, List[Any]] = {}
        row_num_all: Dict[str, List[float]] = {}
        col_raw_all: Dict[str, List[Any]] = {}
        col_num_all: Dict[str, List[float]] = {}
        grand_raw_all: List[Any] = []
        grand_num_all: List[float] = []

        single_col_label = f"{values_col}_{agg_norm}"

        for r in self.rows:
            rk_raw = r[idx_i] if idx_i < len(r) else None
            rk = "(Blank)" if self._is_missing_value(rk_raw) else str(rk_raw)
            row_keys_set.add(rk)

            if has_col_dim:
                ck_raw = r[col_i] if col_i < len(r) else None
                ck = "(Blank)" if self._is_missing_value(ck_raw) else str(ck_raw)
            else:
                ck = single_col_label
            col_keys_set.add(ck)

            v_raw = r[val_i] if val_i < len(r) else None
            v_num = self._to_float_or_none(v_raw)

            raw_buckets.setdefault((rk, ck), []).append(v_raw)
            row_raw_all.setdefault(rk, []).append(v_raw)
            col_raw_all.setdefault(ck, []).append(v_raw)
            grand_raw_all.append(v_raw)
            if v_num is not None:
                num_buckets.setdefault((rk, ck), []).append(v_num)
                row_num_all.setdefault(rk, []).append(v_num)
                col_num_all.setdefault(ck, []).append(v_num)
                grand_num_all.append(v_num)

        sorted_rows = sorted(row_keys_set)
        sorted_cols = sorted(col_keys_set) if has_col_dim else [single_col_label]

        out_cols = [index_col] + sorted_cols
        if has_col_dim and include_totals:
            out_cols.append("Grand Total")

        out_rows: List[List[Any]] = []
        for rk in sorted_rows:
            row_out: List[Any] = [rk]
            for ck in sorted_cols:
                row_out.append(_agg_bucket(raw_buckets.get((rk, ck), []), num_buckets.get((rk, ck), [])))
            if has_col_dim and include_totals:
                row_out.append(_agg_bucket(row_raw_all.get(rk, []), row_num_all.get(rk, [])))
            out_rows.append(row_out)

        if include_totals and sorted_rows:
            total_row: List[Any] = ["Grand Total"]
            for ck in sorted_cols:
                total_row.append(_agg_bucket(col_raw_all.get(ck, []), col_num_all.get(ck, [])))
            if has_col_dim:
                total_row.append(_agg_bucket(grand_raw_all, grand_num_all))
            out_rows.append(total_row)

        return TabularDataset(f"{self.name}_pivot", out_cols, out_rows)

    def impute_missing(
        self,
        col: str,
        strategy: str = "mean",
        constant: Any = 0.0,
        *,
        inplace: bool = True,
    ) -> "TabularDataset":
        """
        Imputes missing values (None, '', 'NA', 'NaN', 'null') in ``col`` using
        ``strategy`` in ``{"mean", "median", "mode", "constant"}``.
        """
        if col not in self.columns:
            raise KeyError(f"Column {col!r} not found in dataset.")

        strat = (strategy or "mean").strip().lower()
        if strat not in ("mean", "median", "mode", "constant"):
            raise ValueError(f"Unsupported imputation strategy: {strategy!r}")

        ci = self.columns.index(col)
        fill_val: Any = constant
        if strat in ("mean", "median"):
            nums = self.get_numeric_values(col)
            if not nums:
                fill_val = 0.0
            elif strat == "mean":
                fill_val = sum(nums) / len(nums)
            else:
                s = sorted(nums)
                n = len(s)
                fill_val = s[n // 2] if n % 2 == 1 else 0.5 * (s[n // 2 - 1] + s[n // 2])
        elif strat == "mode":
            freq: Dict[Any, int] = {}
            for r in self.rows:
                if ci < len(r) and not self._is_missing_value(r[ci]):
                    v = r[ci]
                    freq[v] = freq.get(v, 0) + 1
            fill_val = max(freq.items(), key=lambda kv: kv[1])[0] if freq else ""

        target = self if inplace else TabularDataset(self.name, list(self.columns), [list(r) for r in self.rows])
        if inplace:
            target._push_undo_state()
        for r in target.rows:
            while len(r) <= ci:
                r.append(None)
            if target._is_missing_value(r[ci]):
                r[ci] = fill_val
        target._infer_column_types()
        return target

    def evaluate_cell_formula(self, formula: str) -> Any:
        """Evaluates spreadsheet formulas like =SUM(A1:A5) or =AVERAGE(B1:B10) safely via AST."""
        if not str(formula).startswith("="):
            return formula

        f = str(formula)[1:].strip()
        # Handle functions: SUM, AVERAGE, MEAN, MIN, MAX, COUNT
        m = _FORMULA_FUNC_RE.match(f)
        if m:
            func_name = m.group(1).upper()
            range_str = m.group(2)
            try:
                vals = self._get_cell_range_values(range_str)
            except _DatasetRangeLimitError:
                return "#RANGE!"
            nums = []
            for v in vals:
                if isinstance(v, bool) or v is None:
                    continue
                if isinstance(v, (int, float)):
                    fv = float(v)
                    if math.isfinite(fv):
                        nums.append(fv)
                elif isinstance(v, str) and TabularDataset._is_numeric_str(v):
                    fv = float(v.replace(",", "").strip())
                    if math.isfinite(fv):
                        nums.append(fv)
            if not nums:
                return 0.0 if func_name in ("SUM", "COUNT") else "N/A"
            if func_name == "SUM":
                return sum(nums)
            elif func_name in ("AVERAGE", "MEAN"):
                return sum(nums) / len(nums)
            elif func_name == "MIN":
                return min(nums)
            elif func_name == "MAX":
                return max(nums)
            elif func_name == "COUNT":
                return float(len(nums))

        # Handle arithmetic formulas e.g. =A1 + B1 using bounded AST evaluator (blocks ** DoS)
        try:
            def repl_ref(match):
                coord = match.group(0)
                val = self._get_cell_by_coord(coord)
                if isinstance(val, bool) or val is None:
                    return "(0.0)"
                try:
                    return f"({float(val)})"
                except (ValueError, TypeError):
                    return "(0.0)"
            arith_expr = _CELL_COORD_ANY_RE.sub(repl_ref, f)
            return safe_eval_arithmetic(arith_expr)
        except (ValueError, ZeroDivisionError, OverflowError, SyntaxError):
            return "#ERROR!"

    def _get_cell_by_coord(self, coord: str) -> Any:
        m = _CELL_COORD_RE.match(coord.strip())
        if not m:
            return None
        col_letters = m.group(1).upper()
        row_num = int(m.group(2)) - 1
        col_idx = TabularDataLoader._col_letters_to_index(col_letters)
        if 0 <= row_num < len(self.rows) and 0 <= col_idx < len(self.columns):
            return self.rows[row_num][col_idx]
        return None

    def _get_cell_range_values(self, range_str: str) -> List[Any]:
        if ":" in range_str:
            start_c, end_c = range_str.split(":", 1)
            m1 = _CELL_COORD_RE.match(start_c.strip())
            m2 = _CELL_COORD_RE.match(end_c.strip())
            if m1 and m2:
                c1 = TabularDataLoader._col_letters_to_index(m1.group(1).upper())
                r1 = int(m1.group(2)) - 1
                c2 = TabularDataLoader._col_letters_to_index(m2.group(1).upper())
                r2 = int(m2.group(2)) - 1
                r_start, r_end = min(r1, r2), max(r1, r2)
                c_start, c_end = min(c1, c2), max(c1, c2)
                if not self.rows or not self.columns:
                    return []
                # Intersect requested range against populated table bounds first so
                # sparse/oversized ranges like =SUM(A1:ZZ99999) never hang.
                r_lo = max(0, r_start)
                r_hi = min(len(self.rows) - 1, r_end)
                c_lo = max(0, c_start)
                c_hi = min(len(self.columns) - 1, c_end)
                if r_lo > r_hi or c_lo > c_hi:
                    return []
                if (r_hi - r_lo + 1) * (c_hi - c_lo + 1) > MAX_RANGE_CELLS:
                    raise _DatasetRangeLimitError(
                        f"Range {range_str!r} exceeds MAX_RANGE_CELLS ({MAX_RANGE_CELLS})"
                    )
                vals = []
                for r in range(r_lo, r_hi + 1):
                    row = self.rows[r]
                    row_len = len(row)
                    for c in range(c_lo, min(c_hi + 1, row_len)):
                        vals.append(row[c])
                return vals
        else:
            val = self._get_cell_by_coord(range_str.strip())
            return [val] if val is not None else []
        return []


class TabularDataLoader:
    """Universal reader for CSV, TSV, and Excel spreadsheets with zero external dependencies."""

    _OLE2_MAGIC = b"\xd0\xcf\x11\xe0"

    @classmethod
    def _is_ole2_legacy_xls(cls, file_path: str) -> bool:
        """Detects legacy OLE2 Compound Document binary `.xls` magic header."""
        try:
            with open(file_path, "rb") as fh:
                return fh.read(4) == cls._OLE2_MAGIC
        except OSError as exc:
            log_suppressed(_logger, f"Could not inspect file magic header for {file_path}", exc)
            return False

    @classmethod
    def load_file(cls, file_path: str, sheet_name: Optional[str] = None) -> TabularDataset:
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"File not found: {file_path}")

        ext = os.path.splitext(file_path)[1].lower()
        base_name = os.path.basename(file_path)

        if cls._is_ole2_legacy_xls(file_path) or ext == ".xls":
            raise ValueError("Legacy binary .xls format is not supported; please save as .xlsx or .csv.")

        if ext in (".xlsx", ".xlsm", ".xltx"):
            return cls.load_excel(file_path, sheet_name=sheet_name)
        elif ext in (".parquet", ".pq"):
            return cls.load_parquet(file_path)
        elif ext in (".json", ".jsonl"):
            return cls.load_json_file(file_path, name=base_name)
        elif ext in (".tsv", ".tab"):
            return cls.load_csv_file(file_path, delimiter="\t", name=base_name)
        elif ext in (".csv", ".txt"):
            return cls.load_csv_file(file_path, delimiter=None, name=base_name)
        else:
            # Fallback attempt auto-detect delimiter
            return cls.load_csv_file(file_path, delimiter=None, name=base_name)

    @classmethod
    def load_json_file(cls, file_path: str, name: Optional[str] = None) -> TabularDataset:
        """Loads a tabular JSON (array of objects or dict of column lists) or JSONL file."""
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"File not found: {file_path}")
        name = name or os.path.basename(file_path)
        with open(file_path, "r", encoding="utf-8-sig", errors="replace") as fh:
            raw = fh.read().strip()
        if not raw:
            return TabularDataset(name, [], [])
        if os.path.splitext(file_path)[1].lower() == ".jsonl":
            records = [json.loads(line) for line in raw.splitlines() if line.strip()]
        else:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                if "columns" in parsed and "rows" in parsed:
                    return TabularDataset.from_dict(parsed)
                if all(isinstance(v, list) for v in parsed.values()):
                    cols = [str(k) for k in parsed.keys()]
                    max_len = max((len(v) for v in parsed.values()), default=0)
                    rows = [
                        [parsed[c][i] if i < len(parsed[c]) else "" for c in cols]
                        for i in range(max_len)
                    ]
                    return TabularDataset(name, cols, rows)
                records = [parsed]
            elif isinstance(parsed, list):
                records = parsed
            else:
                raise ValueError(f"Unsupported JSON tabular root type: {type(parsed).__name__}")
        cols_seen: Dict[str, None] = {}
        for rec in records:
            if isinstance(rec, dict):
                for k in rec.keys():
                    cols_seen.setdefault(str(k), None)
        cols = list(cols_seen.keys())
        rows = [[rec.get(c, "") if isinstance(rec, dict) else "" for c in cols] for rec in records]
        return TabularDataset(name, cols, rows)

    @staticmethod
    def _strip_quoted_header_text(line: str) -> str:
        """Removes content inside double-quoted CSV segments so delimiter sniffing ignores quoted text."""
        out: List[str] = []
        in_q = False
        for ch in line:
            if ch == '"':
                in_q = not in_q
            elif not in_q:
                out.append(ch)
        return "".join(out)

    @classmethod
    def load_csv_string(cls, content: str, delimiter: Optional[str] = None, name: str = "Dataset") -> TabularDataset:
        if content.startswith("\ufeff"):
            content = content[1:]
        if "\x00" in content:
            content = content.replace("\x00", "")
        if not content.strip():
            return TabularDataset(name, [], [])

        if delimiter is None:
            # Auto-detect comma vs tab vs semicolon ignoring delimiters inside quotes.
            first_line = cls._strip_quoted_header_text(content.strip().split("\n")[0])
            if "\t" in first_line:
                delimiter = "\t"
            elif ";" in first_line and first_line.count(";") > first_line.count(","):
                delimiter = ";"
            else:
                delimiter = ","

        try:
            if csv.field_size_limit() < 10 * 1024 * 1024:
                csv.field_size_limit(10 * 1024 * 1024)
        except (OverflowError, ValueError) as exc:
            log_suppressed(_logger, "Could not expand csv.field_size_limit", exc)

        reader = csv.reader(io.StringIO(content), delimiter=delimiter)
        rows = list(reader)
        if not rows:
            return TabularDataset(name, [], [])

        columns = [c.strip() for c in rows[0]]
        # Handle duplicates in column headers
        seen_cols = {}
        unique_cols = []
        for c in columns:
            col_name = c if c else "Column"
            if col_name in seen_cols:
                seen_cols[col_name] += 1
                unique_cols.append(f"{col_name}_{seen_cols[col_name]}")
            else:
                seen_cols[col_name] = 1
                unique_cols.append(col_name)

        n_cols = len(unique_cols)
        data_rows: List[List[Any]] = []
        for r in rows[1:]:
            if len(r) < n_cols:
                data_rows.append(list(r) + [""] * (n_cols - len(r)))
            elif len(r) > n_cols:
                data_rows.append(list(r[:n_cols]))
            else:
                data_rows.append(list(r))
        return TabularDataset(name, unique_cols, data_rows)

    @classmethod
    def load_csv_file(cls, path: str, delimiter: Optional[str] = None, name: Optional[str] = None) -> TabularDataset:
        if not os.path.isfile(path):
            raise FileNotFoundError(f"File not found: {path}")

        name = name or os.path.basename(path)
        # Try strict UTF-8 (with BOM stripping) first, fallback to latin-1
        try:
            with open(path, "r", encoding="utf-8-sig", errors="strict") as f:
                content = f.read()
        except UnicodeDecodeError:
            with open(path, "r", encoding="latin-1", errors="replace") as f:
                content = f.read()

        return cls.load_csv_string(content, delimiter=delimiter, name=name)

    _MAX_ZIP_FILES = 4_000
    _MAX_ZIP_MEMBER_BYTES = 50 * 1024 * 1024  # 50 MiB per XML member
    _MAX_ZIP_TOTAL_BYTES = 150 * 1024 * 1024  # 150 MiB cumulative across archive
    _MAX_ZIP_RATIO = 200.0

    @classmethod
    def _validate_zip_member_path(cls, member: str, required_prefix: Optional[str] = None) -> str:
        """Validates a zip member path against path traversal ('..', absolute paths, backslashes)."""
        if not member or "\x00" in member or "\\" in member:
            raise ValueError(f"Unsafe zip member path: {member!r}")
        raw_parts = member.split("/")
        if ".." in raw_parts:
            raise ValueError(f"Path traversal detected in zip member: {member!r}")
        norm = posixpath.normpath(member.lstrip("/"))
        if norm.startswith("..") or norm.startswith("/") or ".." in norm.split("/"):
            raise ValueError(f"Normalized zip path escapes archive root: {member!r}")
        if required_prefix and not norm.startswith(required_prefix):
            raise ValueError(f"Zip member {norm!r} outside expected prefix {required_prefix!r}")
        return norm

    @classmethod
    def _safe_read_zip_member(
        cls,
        z: zipfile.ZipFile,
        member: str,
        max_bytes: Optional[int] = None,
        budget: Optional[List[int]] = None,
        *,
        force_xxe_check: bool = False,
    ) -> bytes:
        """Safely reads a single zip archive member with path-traversal, Zip-Bomb, and multi-encoding XML XXE guards."""
        limit = max_bytes or cls._MAX_ZIP_MEMBER_BYTES
        norm = cls._validate_zip_member_path(member)
        try:
            try:
                info = z.getinfo(member)
            except KeyError:
                info = z.getinfo(norm)
        except KeyError as exc:
            raise ValueError(f"Missing XLSX archive member {norm!r}: {exc}") from exc
        if info.file_size > limit:
            raise ValueError(f"Zip member {norm!r} exceeds size limit ({info.file_size} > {limit} bytes)")
        if info.compress_size > 0 and info.file_size > 256 * 1024:
            if (info.file_size / float(info.compress_size)) > cls._MAX_ZIP_RATIO:
                raise ValueError(f"Zip Bomb detected in member {norm!r} (extreme compression ratio)")
        chunks: List[bytes] = []
        read_total = 0
        try:
            with z.open(info, "r") as stream:
                while True:
                    buf = stream.read(65536)
                    if not buf:
                        break
                    read_total += len(buf)
                    if read_total > limit:
                        raise ValueError(f"Zip member {norm!r} expanded beyond {limit} bytes")
                    if budget is not None:
                        budget[0] += len(buf)
                        if budget[0] > cls._MAX_ZIP_TOTAL_BYTES:
                            raise ValueError(
                                f"XLSX archive cumulative decompressed size exceeds limit ({cls._MAX_ZIP_TOTAL_BYTES} bytes)"
                            )
                    if read_total > 256 * 1024 and info.compress_size > 0:
                        if (read_total / float(info.compress_size)) > cls._MAX_ZIP_RATIO:
                            raise ValueError(f"Zip Bomb detected during streaming read of member {norm!r}")
                    chunks.append(buf)
        except ValueError:
            raise
        except (
            zipfile.BadZipFile,
            zipfile.LargeZipFile,
            zlib.error,
            UnicodeDecodeError,
            EOFError,
            RuntimeError,
            NotImplementedError,
            struct.error,
            OSError,
        ) as exc:
            raise ValueError(f"Corrupt or unreadable XLSX archive member {norm!r}: {exc}") from exc
        data = b"".join(chunks)
        if force_xxe_check or norm.lower().endswith((".xml", ".rels")):
            _assert_no_xml_xxe(data, norm)
        return data

    @classmethod
    def _validate_and_screen_xlsx_archive(
        cls,
        z: zipfile.ZipFile,
        budget: List[int],
    ) -> Dict[str, bytes]:
        """Validate paths, symlinks, normalized-duplicate ZIP entries, and XXE-screen ALL XML/rels members."""
        try:
            infos = z.infolist()
        except (
            zipfile.BadZipFile,
            zipfile.LargeZipFile,
            zlib.error,
            UnicodeDecodeError,
            EOFError,
            RuntimeError,
            NotImplementedError,
            struct.error,
            OSError,
        ) as exc:
            raise ValueError(f"Corrupt XLSX archive directory: {exc}") from exc
        if len(infos) > cls._MAX_ZIP_FILES:
            raise ValueError(f"XLSX archive contains too many entries ({len(infos)} > {cls._MAX_ZIP_FILES}).")
        seen_norm_paths: set = set()
        xml_cache: Dict[str, bytes] = {}
        for info in infos:
            raw_name = info.filename
            if "\x00" in raw_name:
                raise ValueError(f"Unsafe NUL byte in XLSX archive member: {raw_name!r}")
            if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                raise ValueError(f"Unsafe symlink entry in XLSX archive: {raw_name!r}")
            norm_slashes = raw_name.replace("\\", "/")
            if norm_slashes.startswith("/") or re.match(r"^[A-Za-z]:", norm_slashes):
                raise ValueError(f"Unsafe absolute path in XLSX archive: {raw_name!r}")
            if ".." in norm_slashes.split("/"):
                raise ValueError(f"Path traversal detected in XLSX archive member: {raw_name!r}")
            if info.is_dir():
                continue
            dup_key = posixpath.normpath(norm_slashes).lstrip("/").lower()
            if dup_key in seen_norm_paths:
                raise ValueError(f"Duplicate ZIP archive member blocked in XLSX: {raw_name!r}")
            seen_norm_paths.add(dup_key)
            cls._validate_zip_member_path(raw_name)
            if raw_name.lower().endswith((".xml", ".rels")):
                xml_cache[raw_name] = cls._safe_read_zip_member(
                    z, raw_name, budget=budget, force_xxe_check=True
                )
        return xml_cache

    @classmethod
    def get_sheet_names(cls, excel_path: str) -> List[str]:
        """Lists sheet names in an Excel .xlsx workbook without dependencies."""
        if not os.path.isfile(excel_path):
            return []

        try:
            with zipfile.ZipFile(excel_path, 'r') as z:
                if 'xl/workbook.xml' not in z.namelist():
                    return []
                wb_xml = cls._safe_read_zip_member(z, 'xl/workbook.xml', force_xxe_check=True)
                root = ET.fromstring(wb_xml)
                ns = {'main': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
                sheets = root.findall('.//main:sheet', ns) or root.findall('.//{*}sheet')
                names = [s.attrib.get('name', f"Sheet{i+1}") for i, s in enumerate(sheets)]
                return names if names else ["Sheet1"]
        except Exception as exc:
            log_suppressed(_logger, f"Failed listing Excel sheet names for {excel_path!r}", exc)
            return ["Sheet1"]

    @classmethod
    def load_excel(cls, excel_path: str, sheet_name: Optional[str] = None) -> TabularDataset:
        """
        Pure Python Excel (.xlsx) OpenXML parser.
        Extracts shared strings, cell values, and column headers with zero third-party dependencies.
        """
        if not os.path.isfile(excel_path):
            raise FileNotFoundError(f"Excel file not found: {excel_path}")

        file_name = os.path.basename(excel_path)
        budget = [0]
        try:
            zf_ctx = zipfile.ZipFile(excel_path, 'r')
        except (
            zipfile.BadZipFile,
            zipfile.LargeZipFile,
            zlib.error,
            UnicodeDecodeError,
            EOFError,
            RuntimeError,
            NotImplementedError,
            struct.error,
            OSError,
        ) as exc:
            raise ValueError(f"Corrupt or unreadable Excel archive {file_name!r}: {exc}") from exc

        try:
            with zf_ctx as z:
                xml_cache = cls._validate_and_screen_xlsx_archive(z, budget)
                namelist = set(z.namelist())

                def _parse_xml(member: str) -> ET.Element:
                    raw_bytes = (
                        xml_cache[member]
                        if member in xml_cache
                        else cls._safe_read_zip_member(z, member, budget=budget, force_xxe_check=True)
                    )
                    _assert_no_xml_xxe(raw_bytes, member)
                    try:
                        return ET.fromstring(raw_bytes)
                    except ET.ParseError as exc:
                        raise ValueError(f"Malformed XML in Excel member {member!r}: {exc}") from exc

                # Resolve available sheet names from validated workbook.xml
                wb_root: Optional[ET.Element] = None
                sheet_names: List[str] = []
                if 'xl/workbook.xml' in namelist:
                    wb_root = _parse_xml('xl/workbook.xml')
                    sheet_names = [
                        s.attrib.get('name', f"Sheet{i+1}")
                        for i, s in enumerate(wb_root.findall('.//{*}sheet'))
                    ]
                target_sheet = (
                    sheet_name
                    if sheet_name and sheet_name in sheet_names
                    else (sheet_names[0] if sheet_names else "Sheet1")
                )

                # 1. Parse Shared Strings table (wildcard {*} handles Transitional & Strict OOXML namespaces)
                shared_strings: List[str] = []
                if 'xl/sharedStrings.xml' in namelist:
                    ss_root = _parse_xml('xl/sharedStrings.xml')
                    for si in ss_root.findall('.//{*}si'):
                        text_parts = [t.text or "" for t in si.findall('.//{*}t')]
                        shared_strings.append("".join(text_parts))

                # 2. Map sheet name to XML file (validating xl/_rels/workbook.xml.rels against traversal & non-XML XXE)
                sheet_file = 'xl/worksheets/sheet1.xml'
                if wb_root is not None and 'xl/_rels/workbook.xml.rels' in namelist:
                    rel_root = _parse_xml('xl/_rels/workbook.xml.rels')
                    rel_map: Dict[str, str] = {}
                    for r in rel_root.findall('.//{*}Relationship'):
                        if 'Id' in r.attrib and 'Target' in r.attrib:
                            rel_map[r.attrib['Id']] = r.attrib['Target']
                            t_mode = (r.attrib.get('TargetMode') or '').strip().lower()
                            t_val = r.attrib['Target']
                            if t_mode != 'external' and '\\' not in t_val and '\x00' not in t_val and '..' not in t_val.split('/'):
                                cand_t = t_val.lstrip('/') if t_val.lstrip('/').startswith('xl/') else posixpath.join('xl', t_val.lstrip('/'))
                                try:
                                    norm_t = cls._validate_zip_member_path(cand_t, required_prefix='xl/')
                                except ValueError:
                                    norm_t = ''
                                if norm_t and norm_t in namelist and norm_t not in xml_cache:
                                    xml_cache[norm_t] = cls._safe_read_zip_member(
                                        z, norm_t, budget=budget, force_xxe_check=True
                                    )
                    for s in wb_root.findall('.//{*}sheet'):
                        if s.attrib.get('name') == target_sheet:
                            r_id = s.attrib.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
                            if r_id and r_id in rel_map:
                                target = rel_map[r_id]
                                if "\\" in target or "\x00" in target or ".." in target.split("/"):
                                    raise ValueError(f"Unsafe worksheet relationship target: {target!r}")
                                candidate = target.lstrip("/") if target.lstrip("/").startswith("xl/") else posixpath.join("xl", target.lstrip("/"))
                                sheet_file = cls._validate_zip_member_path(candidate, required_prefix="xl/")
                            break

                if sheet_file not in namelist:
                    for n in z.namelist():
                        if n.startswith('xl/worksheets/sheet') and n.endswith('.xml'):
                            sheet_file = cls._validate_zip_member_path(n, required_prefix="xl/")
                            break

                # 3. Parse Worksheet data
                ws_root = _parse_xml(sheet_file)
                raw_rows: List[Dict[int, Any]] = []
                max_col_idx = 0

                for row_el in ws_root.findall('.//{*}row'):
                    col_dict: Dict[int, Any] = {}
                    for cell in row_el.findall('.//{*}c'):
                        ref = cell.attrib.get('r', '')
                        col_letters = "".join(filter(str.isalpha, ref))
                        col_num = cls._col_letters_to_index(col_letters) if col_letters else len(col_dict)
                        if col_num >= _MAX_EXCEL_COLS:
                            raise ValueError(
                                f"Excel column index {col_num + 1} exceeds OOXML limit ({_MAX_EXCEL_COLS})"
                            )
                        if col_num > max_col_idx:
                            max_col_idx = col_num

                        cell_type = cell.attrib.get('t', 'n')
                        val_el = cell.find('.//{*}v')
                        raw_val = val_el.text if (val_el is not None and val_el.text is not None) else ""

                        if cell_type == 's':  # Shared string
                            try:
                                s_idx = int(raw_val)
                                final_val = shared_strings[s_idx] if 0 <= s_idx < len(shared_strings) else ""
                            except (ValueError, IndexError):
                                final_val = raw_val
                        elif cell_type == 'b':  # Boolean
                            final_val = (raw_val == '1')
                        elif cell_type == 'inlineStr':
                            t_nodes = cell.findall('.//{*}t')
                            final_val = "".join(t.text or "" for t in t_nodes)
                        else:  # Number or raw text
                            try:
                                if '.' in raw_val or 'e' in raw_val.lower():
                                    fv = float(raw_val)
                                    final_val = fv if math.isfinite(fv) else raw_val
                                elif raw_val:
                                    final_val = int(raw_val)
                                else:
                                    final_val = ""
                            except ValueError:
                                final_val = raw_val

                        col_dict[col_num] = final_val

                    if col_dict:
                        if len(raw_rows) >= _MAX_EXCEL_ROWS:
                            raise ValueError(f"Excel row count exceeds OOXML limit ({_MAX_EXCEL_ROWS})")
                        raw_rows.append(col_dict)
        except ValueError:
            raise
        except (
            zipfile.BadZipFile,
            zipfile.LargeZipFile,
            zlib.error,
            UnicodeDecodeError,
            ET.ParseError,
            EOFError,
            RuntimeError,
            NotImplementedError,
            struct.error,
            OSError,
            KeyError,
        ) as exc:
            raise ValueError(f"Corrupt or unreadable Excel archive {file_name!r}: {exc}") from exc

        if not raw_rows:
            return TabularDataset(f"{file_name} ({target_sheet})", [], [])

        # Guard dense grid materialization against sparse-coordinate OOM bombs (e.g. ZZZZ1)
        total_cols = max_col_idx + 1
        if total_cols * len(raw_rows) > _MAX_EXCEL_DENSE_CELLS:
            raise ValueError(
                f"Excel worksheet dimensions ({len(raw_rows)}x{total_cols}) exceed safe cell budget "
                f"({_MAX_EXCEL_DENSE_CELLS})"
            )
        grid = []
        for r_dict in raw_rows:
            row_arr = [r_dict.get(c, "") for c in range(total_cols)]
            grid.append(row_arr)

        headers = [str(grid[0][c]).strip() or f"Col_{c+1}" for c in range(total_cols)]
        data = grid[1:]
        return TabularDataset(f"{file_name} ({target_sheet})", headers, data)

    @staticmethod
    def _col_letters_to_index(letters: str) -> int:
        idx = 0
        for char in letters.upper():
            idx = idx * 26 + (ord(char) - ord('A') + 1)
        return max(0, idx - 1)

    @staticmethod
    def _col_index_to_letters(idx: int) -> str:
        res = ""
        idx += 1
        while idx > 0:
            idx, rem = divmod(idx - 1, 26)
            res = chr(65 + rem) + res
        return res

    @classmethod
    def save_csv(cls, dataset: TabularDataset, file_path: str, delimiter: str = ","):
        """Atomically saves dataset to CSV or TSV file."""
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=delimiter, lineterminator="\n")
        writer.writerow(dataset.columns)
        for r in dataset.rows:
            writer.writerow(r)
        atomic_write(file_path, buf.getvalue(), encoding="utf-8")

    @classmethod
    def save_tsv(cls, dataset: TabularDataset, file_path: str):
        """Atomically saves dataset to TSV file."""
        cls.save_csv(dataset, file_path, delimiter="\t")

    @classmethod
    def save_excel(cls, dataset: TabularDataset, file_path: str, sheet_name: str = "Sheet1"):
        """
        Pure Python OpenXML Excel (.xlsx) generator with zero external dependencies.
        Builds the archive in memory and atomically commits bytes to disk.
        """
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            # [Content_Types].xml
            ct_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
                '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
                '  <Default Extension="xml" ContentType="application/xml"/>\n'
                '  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>\n'
                '  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>\n'
                '  <Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>\n'
                '</Types>'
            )
            z.writestr('[Content_Types].xml', ct_xml)

            # _rels/.rels
            rels_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
                '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>\n'
                '</Relationships>'
            )
            z.writestr('_rels/.rels', rels_xml)

            # xl/workbook.xml
            safe_sheet = _XML_CTRL_RE.sub("", str(sheet_name or "Sheet1"))
            safe_sheet = re.sub(r"[\[\]\*\?:/\\]", "_", safe_sheet).strip().strip("'")[:31].strip("'")
            if not safe_sheet or safe_sheet.lower() == "history":
                safe_sheet = "Sheet1" if not safe_sheet else "History_1"
            wb_xml = (
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                f'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
                f'  <sheets>\n'
                f'    <sheet name="{html.escape(safe_sheet, quote=True)}" sheetId="1" r:id="rId1"/>\n'
                f'  </sheets>\n'
                f'</workbook>'
            )
            z.writestr('xl/workbook.xml', wb_xml)

            # xl/_rels/workbook.xml.rels
            wb_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
                '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>\n'
                '  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>\n'
                '</Relationships>'
            )
            z.writestr('xl/_rels/workbook.xml.rels', wb_rels)

            # Shared strings & Worksheet data
            shared_strings = []
            string_index = {}

            def get_str_id(s):
                clean_s = _XML_CTRL_RE.sub("", str(s))
                if clean_s not in string_index:
                    string_index[clean_s] = len(shared_strings)
                    shared_strings.append(clean_s)
                return string_index[clean_s]

            sheet_rows = []
            # Header row
            h_cells = []
            for c_i, col in enumerate(dataset.columns):
                c_ref = f"{cls._col_index_to_letters(c_i)}1"
                s_id = get_str_id(str(col))
                h_cells.append(f'<c r="{c_ref}" t="s"><v>{s_id}</v></c>')
            sheet_rows.append(f'<row r="1">{"".join(h_cells)}</row>')

            # Data rows
            for r_i, r in enumerate(dataset.rows):
                row_num = r_i + 2
                cells = []
                for c_i, val in enumerate(r):
                    if val is None or val == "":
                        continue
                    c_ref = f"{cls._col_index_to_letters(c_i)}{row_num}"
                    # Check bool BEFORE (int, float): Python's bool subclasses int, and
                    # ECMA-376 SpreadsheetML requires booleans as t="b" with 1/0 (not <v>True</v>).
                    if isinstance(val, bool):
                        cells.append(f'<c r="{c_ref}" t="b"><v>{1 if val else 0}</v></c>')
                    elif isinstance(val, (int, float)) and math.isfinite(float(val)):
                        cells.append(f'<c r="{c_ref}"><v>{val}</v></c>')
                    elif isinstance(val, str) and TabularDataset._is_numeric_str(val):
                        cells.append(f'<c r="{c_ref}"><v>{val.replace(",", "").strip()}</v></c>')
                    else:
                        s_id = get_str_id(str(val))
                        cells.append(f'<c r="{c_ref}" t="s"><v>{s_id}</v></c>')
                sheet_rows.append(f'<row r="{row_num}">{"".join(cells)}</row>')

            ws_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">\n'
                f'  <sheetData>{"".join(sheet_rows)}</sheetData>\n'
                '</worksheet>'
            )
            z.writestr('xl/worksheets/sheet1.xml', ws_xml)

            # xl/sharedStrings.xml
            si_nodes = [f'<si><t>{html.escape(s)}</t></si>' for s in shared_strings]
            ss_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="{len(shared_strings)}" uniqueCount="{len(shared_strings)}">\n'
                f'  {"".join(si_nodes)}\n'
                '</sst>'
            )
            z.writestr('xl/sharedStrings.xml', ss_xml)

        # Commit the completed in-memory ZIP buffer atomically so partial writes never corrupt .xlsx files.
        atomic_write_bytes(file_path, buf.getvalue())

    @classmethod
    def save_file(cls, dataset: TabularDataset, file_path: str):
        """Dispatches save based on file extension."""
        ext = os.path.splitext(file_path)[1].lower()
        if ext in (".xlsx", ".xlsm"):
            cls.save_excel(dataset, file_path)
        elif ext in (".tsv", ".tab"):
            cls.save_tsv(dataset, file_path)
        else:
            cls.save_csv(dataset, file_path)

    @staticmethod
    def _connect_sqlite_ro(db_path: str):
        """Opens a SQLite database strictly in read-only URI mode (never read-write)."""
        import pathlib
        import sqlite3

        if not db_path or not os.path.isfile(db_path):
            raise FileNotFoundError(f"SQLite database not found: {db_path}")
        uri = pathlib.Path(os.path.abspath(db_path)).as_uri()
        try:
            return sqlite3.connect(uri + "?mode=ro", uri=True)
        except sqlite3.Error:
            # Fallback to immutable=1 when reading databases on read-only mounts
            # where SQLite cannot create/lock -wal or -shm sidecar files.
            try:
                return sqlite3.connect(uri + "?mode=ro&immutable=1", uri=True)
            except sqlite3.Error as exc:
                raise ValueError(f"Invalid SQLite database: {exc}") from exc

    @classmethod
    def list_sqlite_tables(cls, db_path: str) -> List[str]:
        """Lists user tables and views in a SQLite database in strict read-only mode."""
        import sqlite3

        conn = cls._connect_sqlite_ro(db_path)
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
            return [str(row[0]) for row in cur.fetchall()]
        except sqlite3.Error as exc:
            raise ValueError(f"Invalid SQLite database: {exc}") from exc
        finally:
            conn.close()

    @classmethod
    def load_sqlite_table(
        cls,
        db_path: str,
        table_name: str,
        limit: Optional[int] = None,
    ) -> TabularDataset:
        """
        Loads a table/view from a SQLite database in strict read-only URI mode (``mode=ro``).
        Validates ``table_name`` against ``sqlite_master`` to eliminate SQL injection.
        """
        import sqlite3

        conn = cls._connect_sqlite_ro(db_path)
        try:
            cur = conn.cursor()
            # Parameterize table lookup against sqlite_master before quoting the
            # verified name, since SQLite cannot bind table identifiers via '?'.
            cur.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
                (table_name,),
            )
            row = cur.fetchone()
            if row is None:
                raise ValueError(f"Table or view {table_name!r} not found in {db_path}")
            validated = str(row[0])
            quoted = '"' + validated.replace('"', '""') + '"'
            sql = f"SELECT * FROM {quoted}"
            if limit is not None:
                if isinstance(limit, bool) or not isinstance(limit, (int, float)) or not math.isfinite(float(limit)):
                    raise ValueError(f"SQLite row limit must be a finite integer, got {limit!r}")
                lim_int = int(limit)
                if lim_int > 0:
                    cur.execute(sql + " LIMIT ?", (lim_int,))
                else:
                    cur.execute(sql)
            else:
                cur.execute(sql)
            cols = [desc[0] for desc in (cur.description or [])]
            rows = [list(r) for r in cur.fetchall()]
            return TabularDataset(
                name=f"{os.path.basename(db_path)}:{validated}",
                columns=cols,
                rows=rows,
            )
        except sqlite3.Error as exc:
            raise ValueError(f"Invalid SQLite database: {exc}") from exc
        finally:
            conn.close()

    @classmethod
    def load_parquet(cls, path: str) -> TabularDataset:
        """
        Optional Parquet loader using ``pyarrow`` or ``duckdb`` when installed.
        Raises a clear ``ImportError`` when neither backend is present.
        """
        if not path or not os.path.isfile(path):
            raise FileNotFoundError(f"Parquet file not found: {path}")
        base_name = os.path.basename(path)

        try:
            import pyarrow.parquet as pq  # type: ignore

            table = pq.read_table(path)
            cols = list(table.column_names)
            pydict = table.to_pydict()
            n_rows = table.num_rows
            rows = [[pydict[c][i] for c in cols] for i in range(n_rows)]
            return TabularDataset(name=base_name, columns=cols, rows=rows)
        except ImportError as exc:
            log_suppressed(_logger, "Optional pyarrow backend unavailable for Parquet import", exc)

        try:
            import duckdb  # type: ignore

            con = duckdb.connect(database=":memory:")
            try:
                rel = con.execute("SELECT * FROM read_parquet(?)", [path])
                cols = [d[0] for d in (rel.description or [])]
                rows = [list(r) for r in rel.fetchall()]
                return TabularDataset(name=base_name, columns=cols, rows=rows)
            finally:
                con.close()
        except ImportError as exc:
            log_suppressed(_logger, "Optional duckdb backend unavailable for Parquet import", exc)

        raise ImportError("Reading Parquet files requires optional dependency 'pyarrow' or 'duckdb'.")
