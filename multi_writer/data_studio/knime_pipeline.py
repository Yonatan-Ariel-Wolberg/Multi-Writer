"""
Multi-Writer — NodeStream: Visual DAG Data Cleaning & ETL Pipeline Engine
==============================================================================
Module:       multi_writer.data_studio.knime_pipeline
Layer:        Data Studio — NodeStream ETL Engine
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only

Purpose:
    Implements NodeStream's modular Directed Acyclic Graph (DAG) workflow engine
    (`KnimePipeline`, `PipelineNode`) with reproducible data-prep and modeling
    nodes: CSV ingestion, row/column filtering, formulas, normalization,
    group-by aggregation, joins, pivots, imputation, deduplication, regex
    extraction, and OLS linear regression.

Security & Rootless Invariants:
    - Strictly offline pure-stdlib engine; validates acyclicity via Kahn's
      topological sort (`ValueError` on cycles) before executing any node.
    - Enforces lockstep finite numeric filtering in regression/imputation and
      preserves outer-join keys cleanly without mutating source tables.

Key Exports:
    - `KnimePipeline`, `PipelineNode`, `CSVReaderNode`, `ColumnFilterNode`,
      `ComputeColumnNode`, `DuplicateRemoverNode`, `GroupByAggregatorNode`,
      `JoinerNode`, `LinearRegressionNode`, `MathFormulaNode`,
      `MergeColumnsNode`, `MissingValueHandlerNode`, `NormalizerNode`,
      `PivotWideNode`, `RegexExtractNode`, `RowFilterNode`
"""

import ast
import copy
import csv
import math
import operator
import os
import re
from typing import List, Dict, Any, Optional, Sequence, Set, Tuple
from ..core.logging_utils import get_logger, log_suppressed
from .dataset import TabularDataset

_logger = get_logger("data_studio.knime_pipeline")


# ==============================================================================
# Safe AST Row Expression Evaluator (Zero eval() / Zero exec())
# ==============================================================================

_BRACKET_COL_RE = re.compile(r"\[([^\[\]]+)\]")
_SAFE_ETL_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}
_SAFE_ETL_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
}
_SAFE_ETL_CMP_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}


def _safe_coalesce(*args: Any) -> Any:
    for v in args:
        if v is not None and v != "":
            if isinstance(v, float) and math.isnan(v):
                continue
            return v
    return None


def _safe_num_call(fn, x: Any) -> float:
    if isinstance(x, bool) or x is None:
        raise ValueError(f"Non-numeric argument {x!r} in ETL expression")
    try:
        val = float(x)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"Cannot convert {x!r} to float in ETL expression") from exc
    if not math.isfinite(val):
        raise ValueError("Non-finite input to mathematical function")
    res = float(fn(val))
    if not math.isfinite(res):
        raise ValueError("Non-finite mathematical result")
    return res


def _safe_etl_int(x: Any) -> int:
    if isinstance(x, bool) or x is None:
        raise ValueError(f"Cannot convert {x!r} to int in ETL expression")
    try:
        fv = float(x)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"Cannot convert {x!r} to int in ETL expression") from exc
    if not math.isfinite(fv):
        raise ValueError(f"Non-finite value {x!r} cannot be converted to int")
    return int(fv)


def _safe_etl_float(x: Any) -> float:
    if isinstance(x, bool) or x is None:
        raise ValueError(f"Cannot convert {x!r} to float in ETL expression")
    try:
        fv = float(x)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"Cannot convert {x!r} to float in ETL expression") from exc
    if not math.isfinite(fv):
        raise ValueError(f"Non-finite value {x!r} disallowed in ETL expression")
    return fv


def _safe_etl_round(x: Any, n: Any = 0) -> Any:
    return round(_safe_etl_float(x), _safe_etl_int(n))


_SAFE_ETL_FUNCS: Dict[str, Any] = {
    "abs": abs,
    "round": _safe_etl_round,
    "min": min,
    "max": max,
    "len": lambda x: len(x) if x is not None else 0,
    "lower": lambda x: str(x or "").lower(),
    "upper": lambda x: str(x or "").upper(),
    "strip": lambda x: str(x or "").strip(),
    "coalesce": _safe_coalesce,
    "sqrt": lambda x: _safe_num_call(math.sqrt, x),
    "log": lambda x: _safe_num_call(math.log, x),
    "log10": lambda x: _safe_num_call(math.log10, x),
    "int": _safe_etl_int,
    "float": _safe_etl_float,
    "str": lambda x: "" if x is None else str(x),
    "startswith": lambda s, p: str(s or "").startswith(str(p)),
    "endswith": lambda s, p: str(s or "").endswith(str(p)),
    "contains": lambda s, sub: str(sub) in str(s or ""),
}


def safe_eval_row_expression(
    expression: str,
    row_values: Dict[str, Any],
    *,
    max_depth: int = 64,
) -> Any:
    """
    Safely evaluate a computed-column formula for one row using `ast.parse(mode='eval')`.

    Supports bare column identifiers (`price * qty`) and bracketed column names
    (`[Unit Price] * [Qty]`), arithmetic (`+ - * / // %`), comparisons, boolean
    logic (`and`/`or`/`not`), conditional ternary (`a if cond else b`), and
    whitelisted pure scalar functions (`abs`, `round`, `min`, `max`, `len`,
    `lower`, `upper`, `strip`, `coalesce`, `sqrt`, `log`, `log10`, `int`,
    `float`, `str`, `startswith`, `endswith`, `contains`).

    Strictly blocks `eval()`, `exec()`, exponentiation (`**`), attribute access,
    subscripting, lambdas, comprehensions, and dunder names.
    """
    if not isinstance(expression, str) or not expression.strip():
        raise ValueError("Expression must be a non-empty string")
    if len(expression) > 4096:
        raise ValueError("Expression exceeds maximum allowed length")
    if "**" in expression:
        raise ValueError("Exponentiation operator '**' is disallowed in ETL expressions")

    # Map [Column Name] references to safe synthetic identifiers before AST parsing
    col_env: Dict[str, Any] = dict(row_values)
    placeholder_idx = [0]

    def _replace_bracket(match: re.Match) -> str:
        col_name = match.group(1).strip()
        ident = f"__mw_col_{placeholder_idx[0]}__"
        placeholder_idx[0] += 1
        col_env[ident] = row_values.get(col_name)
        return ident

    normalized_expr = _BRACKET_COL_RE.sub(_replace_bracket, expression.strip())
    tree = ast.parse(normalized_expr, mode="eval")

    def _eval_node(node: ast.AST, depth: int) -> Any:
        if depth > max_depth:
            raise ValueError("Expression exceeds maximum AST depth")
        if isinstance(node, ast.Expression):
            return _eval_node(node.body, depth + 1)
        if isinstance(node, ast.Constant):
            val = node.value
            if isinstance(val, float) and not math.isfinite(val):
                raise ValueError("Non-finite float literal disallowed")
            return val
        if isinstance(node, ast.Name):
            ident = node.id
            if ident.startswith("__") and not ident.startswith("__mw_col_"):
                raise ValueError(f"Access to dunder identifier {ident!r} is disallowed")
            if ident in col_env:
                return col_env[ident]
            raise NameError(f"Unknown column or symbol: {ident!r}")
        if isinstance(node, ast.Tuple):
            return tuple(_eval_node(elt, depth + 1) for elt in node.elts)
        if isinstance(node, ast.List):
            return [_eval_node(elt, depth + 1) for elt in node.elts]
        if isinstance(node, ast.UnaryOp):
            op_fn = _SAFE_ETL_UNARY_OPS.get(type(node.op))
            if op_fn is None:
                raise ValueError(f"Disallowed unary operator: {type(node.op).__name__}")
            return op_fn(_eval_node(node.operand, depth + 1))
        if isinstance(node, ast.BinOp):
            op_fn = _SAFE_ETL_BIN_OPS.get(type(node.op))
            if op_fn is None:
                raise ValueError(f"Disallowed binary operator: {type(node.op).__name__}")
            left = _eval_node(node.left, depth + 1)
            right = _eval_node(node.right, depth + 1)
            if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
                raise ZeroDivisionError("Division by zero in ETL compute_column expression")
            res = op_fn(left, right)
            if isinstance(res, float) and not math.isfinite(res):
                raise OverflowError("Non-finite arithmetic overflow")
            return res
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                val: Any = True
                for sub in node.values:
                    val = _eval_node(sub, depth + 1)
                    if not val:
                        return val
                return val
            if isinstance(node.op, ast.Or):
                val = False
                for sub in node.values:
                    val = _eval_node(sub, depth + 1)
                    if val:
                        return val
                return val
            raise ValueError(f"Disallowed boolean operator: {type(node.op).__name__}")
        if isinstance(node, ast.Compare):
            left = _eval_node(node.left, depth + 1)
            for op, comp in zip(node.ops, node.comparators):
                cmp_fn = _SAFE_ETL_CMP_OPS.get(type(op))
                if cmp_fn is None:
                    raise ValueError(f"Disallowed comparison operator: {type(op).__name__}")
                right = _eval_node(comp, depth + 1)
                if not cmp_fn(left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            cond = _eval_node(node.test, depth + 1)
            return _eval_node(node.body if cond else node.orelse, depth + 1)
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.keywords:
                raise ValueError("Only whitelisted simple scalar functions are allowed")
            fn_name = node.func.id.lower()
            fn = _SAFE_ETL_FUNCS.get(fn_name)
            if fn is None:
                raise ValueError(f"Disallowed function call: {node.func.id!r}")
            eval_args = [_eval_node(a, depth + 1) for a in node.args]
            return fn(*eval_args)
        raise ValueError(f"Disallowed AST node in ETL expression: {type(node).__name__}")

    return _eval_node(tree, 0)


class PipelineNode:
    """Base class for all KNIME DAG workflow nodes."""
    def __init__(self, node_id: str, name: str, node_type: str, config: Optional[Dict[str, Any]] = None):
        self.node_id: str = node_id
        self.name: str = name
        self.node_type: str = node_type
        self.config: Dict[str, Any] = config or {}
        self.input_node_ids: List[str] = []
        self.status: str = "IDLE"  # 'IDLE', 'CONFIGURED', 'EXECUTED', 'ERROR'
        self.error_message: Optional[str] = None
        self.cached_output: Optional[TabularDataset] = None

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        raise NotImplementedError("Subclasses must implement execute()")


class CSVReaderNode(PipelineNode):
    def __init__(self, node_id: str, name: str = "CSV Reader", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "CSVReader", config)

    @staticmethod
    def _coerce_cell(val: str) -> Any:
        s = val.strip()
        if s == "":
            return ""
        try:
            if "." not in s and "e" not in s.lower():
                return int(s)
            fv = float(s)
            # Keep literal strings like 'nan'/'inf' as text rather than polluting
            # numeric downstream nodes with non-finite IEEE-754 floats.
            return fv if math.isfinite(fv) else s
        except ValueError:
            return s

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        # Load data from in-memory 'dataset', disk 'filepath', or explicit 'columns'/'rows'
        if "dataset" in self.config and isinstance(self.config["dataset"], TabularDataset):
            self.cached_output = self.config["dataset"]
        elif "filepath" in self.config and self.config["filepath"]:
            filepath = str(self.config["filepath"])
            if not os.path.isfile(filepath):
                raise FileNotFoundError(f"CSVReaderNode file not found: {filepath}")
            delimiter = self.config.get("delimiter")
            # Prefer strict UTF-8 and fall back to latin-1 for legacy Excel/Windows CSVs.
            try:
                with open(filepath, "r", encoding="utf-8", errors="strict", newline="") as f:
                    content = f.read()
            except UnicodeDecodeError:
                with open(filepath, "r", encoding="latin-1", errors="replace", newline="") as f:
                    content = f.read()
            if not content.strip():
                self.cached_output = TabularDataset(name=os.path.basename(filepath), columns=[], rows=[])
            else:
                if delimiter is None:
                    first_line = content.splitlines()[0]
                    if "\t" in first_line:
                        delimiter = "\t"
                    elif ";" in first_line and first_line.count(";") > first_line.count(","):
                        delimiter = ";"
                    else:
                        delimiter = ","
                rows_raw = list(csv.reader(content.splitlines(), delimiter=delimiter))
                headers = [h.strip() or f"Col_{i+1}" for i, h in enumerate(rows_raw[0])]
                parsed_rows = [[self._coerce_cell(cell) for cell in r] for r in rows_raw[1:]]
                self.cached_output = TabularDataset(
                    name=os.path.basename(filepath),
                    columns=headers,
                    rows=parsed_rows,
                )
        elif "columns" in self.config or "rows" in self.config:
            cols = self.config.get("columns", [])
            rows = self.config.get("rows", [])
            self.cached_output = TabularDataset(name=self.name, columns=cols, rows=rows)
        else:
            raise ValueError("CSVReaderNode requires 'dataset', 'filepath', or 'columns'/'rows' in config")
        self.status = "EXECUTED"
        return self.cached_output


class RowFilterNode(PipelineNode):
    def __init__(self, node_id: str, name: str = "Row Filter", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "RowFilter", config)

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        if not inputs:
            raise ValueError("RowFilterNode requires at least 1 input dataset")
        ds = inputs[0]
        col = self.config.get("column")
        op = self.config.get("operator", "==")  # '==', '!=', '>', '<', '>=', '<='
        val = self.config.get("value")

        if not col or col not in ds.columns:
            self.cached_output = ds
            self.status = "EXECUTED"
            return ds

        c_idx = ds.columns.index(col)
        op_low = str(op or "==").strip().lower()
        filtered_rows = []
        for r in ds.rows:
            if c_idx >= len(r):
                continue
            cell = r[c_idx]
            match = False
            if op_low == "is_null":
                match = cell is None or (isinstance(cell, float) and math.isnan(cell)) or str(cell).strip() in ("", "None", "NaN", "null")
            elif op_low == "not_null":
                match = not (cell is None or (isinstance(cell, float) and math.isnan(cell)) or str(cell).strip() in ("", "None", "NaN", "null"))
            elif op_low == "contains":
                match = str(val or "") in str(cell if cell is not None else "")
            elif op_low == "startswith":
                match = str(cell if cell is not None else "").startswith(str(val or ""))
            elif op_low == "endswith":
                match = str(cell if cell is not None else "").endswith(str(val or ""))
            elif op_low == "in":
                allowed = set(val) if isinstance(val, (list, tuple, set, frozenset)) else {val}
                match = cell in allowed or str(cell) in {str(x) for x in allowed}
            else:
                try:
                    num_c, num_v = float(cell), float(val)
                    if op_low == ">": match = num_c > num_v
                    elif op_low == "<": match = num_c < num_v
                    elif op_low == ">=": match = num_c >= num_v
                    elif op_low == "<=": match = num_c <= num_v
                    elif op_low in ("==", "="): match = num_c == num_v
                    elif op_low == "!=": match = num_c != num_v
                except (ValueError, TypeError):
                    if op_low in ("==", "="): match = str(cell) == str(val)
                    elif op_low == "!=": match = str(cell) != str(val)
                    elif op_low == ">": match = str(cell) > str(val)
                    elif op_low == "<": match = str(cell) < str(val)
                    elif op_low == ">=": match = str(cell) >= str(val)
                    elif op_low == "<=": match = str(cell) <= str(val)
            if match:
                filtered_rows.append(r)

        self.cached_output = TabularDataset(name=f"{ds.name}_filtered", columns=ds.columns, rows=filtered_rows)
        self.status = "EXECUTED"
        return self.cached_output


class ColumnFilterNode(PipelineNode):
    def __init__(self, node_id: str, name: str = "Column Filter", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "ColumnFilter", config)

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        ds = inputs[0]
        inc_cols = self.config.get("include_columns", ds.columns)
        valid_indices = [ds.columns.index(c) for c in inc_cols if c in ds.columns]
        new_cols = [ds.columns[i] for i in valid_indices]
        new_rows = [[r[i] for i in valid_indices if i < len(r)] for r in ds.rows]

        self.cached_output = TabularDataset(name=ds.name, columns=new_cols, rows=new_rows)
        self.status = "EXECUTED"
        return self.cached_output


class MathFormulaNode(PipelineNode):
    def __init__(self, node_id: str, name: str = "Math Formula", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "MathFormula", config)

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        ds = inputs[0]
        new_col = self.config.get("new_column_name", "Computed")
        fn = self.config.get("formula", lambda r, cols: 0.0)  # callable(row, cols)

        new_cols = list(ds.columns) + [new_col]
        new_rows = []
        for r in ds.rows:
            try:
                res = fn(r, ds.columns)
            except Exception:
                res = 0.0
            new_rows.append(list(r) + [res])

        self.cached_output = TabularDataset(name=ds.name, columns=new_cols, rows=new_rows)
        self.status = "EXECUTED"
        return self.cached_output


class NormalizerNode(PipelineNode):
    def __init__(self, node_id: str, name: str = "Normalizer", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "Normalizer", config)

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        ds = inputs[0]
        target_col = self.config.get("column")
        norm_type = self.config.get("type", "min_max")  # 'min_max' or 'z_score'

        if not target_col or target_col not in ds.columns or not ds.rows:
            self.cached_output = ds
            self.status = "EXECUTED"
            return ds

        c_idx = ds.columns.index(target_col)
        # Track (row_index, value) pairs so scaling maps back to the exact original
        # rows even when some rows contain missing, boolean, or non-numeric entries.
        numeric_entries: List[Tuple[int, float]] = []
        for r_idx, r in enumerate(ds.rows):
            if c_idx < len(r) and r[c_idx] is not None and not isinstance(r[c_idx], bool):
                try:
                    fv = float(r[c_idx])
                    if math.isfinite(fv):
                        numeric_entries.append((r_idx, fv))
                except (ValueError, TypeError) as exc:
                    log_suppressed(_logger, f"Skipping non-numeric cell during NormalizerNode on '{target_col}'", exc)

        if not numeric_entries:
            self.cached_output = ds
            self.status = "EXECUTED"
            return ds

        # Guard against zero span/std on constant columns with 1e-9 epsilon.
        vals = [v for _, v in numeric_entries]
        if norm_type == "min_max":
            min_v, max_v = min(vals), max(vals)
            span = max(1e-9, max_v - min_v)
            scaled_map = {r_idx: (v - min_v) / span for r_idx, v in numeric_entries}
        else:
            mean = sum(vals) / len(vals)
            std = math.sqrt(sum((v - mean) ** 2 for v in vals) / max(1, len(vals) - 1)) or 1e-9
            scaled_map = {r_idx: (v - mean) / std for r_idx, v in numeric_entries}

        new_rows = []
        for r_idx, r in enumerate(ds.rows):
            new_r = list(r)
            if r_idx in scaled_map:
                new_r[c_idx] = round(scaled_map[r_idx], 4)
            new_rows.append(new_r)

        self.cached_output = TabularDataset(name=ds.name, columns=ds.columns, rows=new_rows)
        self.status = "EXECUTED"
        return self.cached_output


class GroupByAggregatorNode(PipelineNode):
    def __init__(self, node_id: str, name: str = "GroupBy Aggregator", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "GroupBy", config)

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        ds = inputs[0]
        group_col = self.config.get("group_by")
        agg_col = self.config.get("aggregate_column")
        agg_fn = self.config.get("function", "sum")  # 'sum', 'mean', 'count'

        g_idx = ds.columns.index(group_col)
        a_idx = ds.columns.index(agg_col)

        groups: Dict[Any, List[float]] = {}
        for r in ds.rows:
            key = r[g_idx]
            try: num = float(r[a_idx])
            except (ValueError, TypeError): num = 0.0
            groups.setdefault(key, []).append(num)

        out_rows = []
        for k, v_list in groups.items():
            if agg_fn == "sum": res = sum(v_list)
            elif agg_fn == "mean": res = sum(v_list) / len(v_list)
            else: res = len(v_list)
            out_rows.append([k, round(res, 2)])

        out_cols = [group_col, f"{agg_fn}_{agg_col}"]
        self.cached_output = TabularDataset(name=f"{ds.name}_grouped", columns=out_cols, rows=out_rows)
        self.status = "EXECUTED"
        return self.cached_output


class KnimePipeline:
    """
    Manages and executes a DAG / Power-Query visual ETL workflow of pipeline nodes,
    with standalone Python/Pandas and SQL recipe code generation.
    """
    def __init__(self, name: str = "KNIME Workflow"):
        self.name: str = name
        self.nodes: Dict[str, PipelineNode] = {}
        self.connections: List[Tuple[str, str]] = []  # (source_id, target_id)
        self._step_seq: int = 0
        self._last_node_id: Optional[str] = None

    def add_node(self, node: PipelineNode):
        self.nodes[node.node_id] = node
        self._last_node_id = node.node_id

    def connect(self, source_id: str, target_id: str):
        if source_id not in self.nodes or target_id not in self.nodes:
            raise ValueError(f"Invalid node IDs: {source_id} -> {target_id}")
        self.connections.append((source_id, target_id))
        self.nodes[target_id].input_node_ids.append(source_id)

    def _next_step_id(self, prefix: str) -> str:
        self._step_seq += 1
        cand = f"{prefix}_{self._step_seq}"
        while cand in self.nodes:
            self._step_seq += 1
            cand = f"{prefix}_{self._step_seq}"
        return cand

    def _chain_node(self, node: PipelineNode) -> "KnimePipeline":
        prev_id = self._last_node_id
        self.add_node(node)
        if prev_id is not None:
            self.connect(prev_id, node.node_id)
        return self

    def set_source(self, dataset: TabularDataset, *, name: str = "Source Table") -> "KnimePipeline":
        """Attach an initial source `TabularDataset` to a Power-Query ETL pipeline."""
        nid = self._next_step_id("source")
        self.add_node(CSVReaderNode(nid, name=name, config={"dataset": dataset}))
        return self

    # ---- Fluent Power-Query Visual ETL Transform Builders (all 10 transforms) ----

    def filter_rows(
        self,
        column: str,
        operator: str = "==",
        value: Any = None,
        *,
        name: str = "Filter Rows",
    ) -> "KnimePipeline":
        return self._chain_node(
            RowFilterNode(
                self._next_step_id("filter"),
                name=name,
                config={"column": column, "operator": operator, "value": value},
            )
        )

    def deduplicate(
        self,
        subset_columns: Optional[List[str]] = None,
        keep: str = "first",
        *,
        name: str = "Deduplicate",
    ) -> "KnimePipeline":
        cfg: Dict[str, Any] = {"keep": keep}
        if subset_columns is not None:
            cfg["subset_columns"] = list(subset_columns)
        return self._chain_node(DuplicateRemoverNode(self._next_step_id("dedup"), name=name, config=cfg))

    def split_column(
        self,
        column: str,
        delimiter: str = ",",
        new_columns: Optional[List[str]] = None,
        max_split: int = -1,
        drop_original: bool = False,
        *,
        name: str = "Split Column",
    ) -> "KnimePipeline":
        return self._chain_node(
            SplitColumnNode(
                self._next_step_id("split"),
                name=name,
                config={
                    "column": column,
                    "delimiter": delimiter,
                    "new_columns": list(new_columns) if new_columns is not None else None,
                    "max_split": int(max_split),
                    "drop_original": bool(drop_original),
                },
            )
        )

    def merge_columns(
        self,
        columns: Sequence[str],
        new_column: str,
        separator: str = " ",
        drop_originals: bool = False,
        *,
        name: str = "Merge Columns",
    ) -> "KnimePipeline":
        return self._chain_node(
            MergeColumnsNode(
                self._next_step_id("merge"),
                name=name,
                config={
                    "columns": list(columns),
                    "new_column": new_column,
                    "separator": separator,
                    "drop_originals": bool(drop_originals),
                },
            )
        )

    def unpivot_melt(
        self,
        id_vars: Sequence[str],
        value_vars: Optional[Sequence[str]] = None,
        var_name: str = "variable",
        value_name: str = "value",
        *,
        name: str = "Unpivot / Melt",
    ) -> "KnimePipeline":
        return self._chain_node(
            UnpivotMeltNode(
                self._next_step_id("unpivot"),
                name=name,
                config={
                    "id_vars": list(id_vars),
                    "value_vars": list(value_vars) if value_vars is not None else None,
                    "var_name": var_name,
                    "value_name": value_name,
                },
            )
        )

    def pivot_wide(
        self,
        index_col: str,
        columns_col: str,
        values_col: str,
        aggfunc: str = "first",
        *,
        name: str = "Pivot Wide",
    ) -> "KnimePipeline":
        return self._chain_node(
            PivotWideNode(
                self._next_step_id("pivot"),
                name=name,
                config={
                    "index_col": index_col,
                    "columns_col": columns_col,
                    "values_col": values_col,
                    "aggfunc": aggfunc,
                },
            )
        )

    def join_tables(
        self,
        right_dataset: TabularDataset,
        left_key: str,
        right_key: Optional[str] = None,
        join_type: str = "inner",
        *,
        name: str = "Join Tables",
    ) -> "KnimePipeline":
        prev_left = self._last_node_id
        right_nid = self._next_step_id("right_src")
        right_node = CSVReaderNode(
            right_nid,
            name=getattr(right_dataset, "name", "RightTable") or "RightTable",
            config={"dataset": right_dataset},
        )
        self.nodes[right_nid] = right_node
        join_nid = self._next_step_id("join")
        join_node = JoinerNode(
            join_nid,
            name=name,
            config={
                "left_key": left_key,
                "right_key": right_key or left_key,
                "join_type": join_type,
                "right_table_name": getattr(right_dataset, "name", "right_table") or "right_table",
            },
        )
        self.nodes[join_nid] = join_node
        if prev_left is not None:
            self.connect(prev_left, join_nid)
        self.connect(right_nid, join_nid)
        self._last_node_id = join_nid
        return self

    def regex_extract(
        self,
        column: str,
        pattern: str,
        new_column: str,
        group: int = 1,
        default: str = "",
        *,
        name: str = "Regex Extract",
    ) -> "KnimePipeline":
        return self._chain_node(
            RegexExtractNode(
                self._next_step_id("regex"),
                name=name,
                config={
                    "column": column,
                    "pattern": pattern,
                    "new_column": new_column,
                    "group": int(group),
                    "default": default,
                },
            )
        )

    def type_cast(
        self,
        column: str,
        target_type: str = "float",
        default: Any = None,
        *,
        name: str = "Type Cast",
    ) -> "KnimePipeline":
        return self._chain_node(
            TypeCastNode(
                self._next_step_id("cast"),
                name=name,
                config={
                    "column": column,
                    "target_type": target_type,
                    "default": default,
                },
            )
        )

    def compute_column(
        self,
        new_column: str,
        expression: str,
        *,
        name: str = "Compute Column",
    ) -> "KnimePipeline":
        return self._chain_node(
            ComputeColumnNode(
                self._next_step_id("compute"),
                name=name,
                config={"new_column": new_column, "expression": expression},
            )
        )

    def _topological_order(self) -> List[str]:
        """Compute Kahn's topological execution order, raising `ValueError` on any cycle."""
        in_degree = {nid: 0 for nid in self.nodes}
        for _, tgt in self.connections:
            in_degree[tgt] += 1

        queue = [nid for nid, deg in in_degree.items() if deg == 0]
        order: List[str] = []
        while queue:
            curr = queue.pop(0)
            order.append(curr)
            for src, tgt in self.connections:
                if src == curr:
                    in_degree[tgt] -= 1
                    if in_degree[tgt] == 0:
                        queue.append(tgt)

        if len(order) != len(self.nodes):
            raise ValueError("Cycle detected in DAG pipeline")
        return order

    def run(self, source_dataset: Optional[TabularDataset] = None) -> TabularDataset:
        """Execute pipeline (optionally injecting `source_dataset`) and return terminal dataset."""
        if source_dataset is not None:
            order = self._topological_order()
            if not order:
                return source_dataset
            first_node = self.nodes[order[0]]
            if isinstance(first_node, CSVReaderNode):
                first_node.config["dataset"] = source_dataset
            else:
                src_id = self._next_step_id("source")
                src_node = CSVReaderNode(src_id, name=source_dataset.name or "Source", config={"dataset": source_dataset})
                self.nodes[src_id] = src_node
                self.connections.insert(0, (src_id, first_node.node_id))
                first_node.input_node_ids.insert(0, src_id)
        outputs = self.execute()
        if not outputs:
            return TabularDataset(name=self.name, columns=[], rows=[])
        if self._last_node_id and self._last_node_id in outputs:
            return outputs[self._last_node_id]
        order = self._topological_order()
        return outputs[order[-1]]

    def execute(self) -> Dict[str, TabularDataset]:
        """
        Executes DAG in topological order, returning outputs for all nodes.
        """
        order = self._topological_order()

        outputs: Dict[str, TabularDataset] = {}
        for nid in order:
            node = self.nodes[nid]
            inputs = [outputs[src] for src in node.input_node_ids if src in outputs]
            try:
                out = node.execute(inputs)
                outputs[nid] = out
            except Exception as e:
                node.status = "ERROR"
                node.error_message = str(e)
                raise e

        return outputs

    def export_python_recipe(self) -> str:
        """Generate a clean, standalone, reproducible Python/Pandas script for this ETL pipeline."""
        order = self._topological_order()
        var_map: Dict[str, str] = {}
        lines: List[str] = [
            "#!/usr/bin/env python3",
            f'"""Auto-generated reproducible Python/Pandas ETL recipe for: {self.name}"""',
            "",
            "import re",
            "import pandas as pd",
            "",
            "",
            "def run_etl_pipeline(source_df: pd.DataFrame, extra_tables: dict = None) -> pd.DataFrame:",
            "    extra_tables = extra_tables or {}",
            "    df = source_df.copy()",
        ]

        for idx, nid in enumerate(order, start=1):
            node = self.nodes[nid]
            var_name = f"df_{idx}"
            var_map[nid] = var_name
            in_vars = [var_map[src] for src in node.input_node_ids if src in var_map]
            in_df = in_vars[0] if in_vars else "df"
            cfg = node.config
            ntype = node.node_type

            lines.append(f"    # Step {idx}: {node.name} ({ntype})")
            if ntype == "CSVReader":
                fp = cfg.get("filepath")
                if fp:
                    lines.append(f"    {var_name} = pd.read_csv({fp!r})")
                elif idx == 1:
                    lines.append(f"    {var_name} = df.copy()")
                else:
                    tname = getattr(cfg.get("dataset"), "name", None) or node.name
                    lines.append(f"    {var_name} = extra_tables.get({tname!r}, pd.DataFrame()).copy()")
            elif ntype == "RowFilter":
                col = cfg.get("column", "")
                op = str(cfg.get("operator", "==")).strip().lower()
                val = cfg.get("value")
                if op == "is_null":
                    lines.append(f"    {var_name} = {in_df}[{in_df}[{col!r}].isna()].copy()")
                elif op == "not_null":
                    lines.append(f"    {var_name} = {in_df}[{in_df}[{col!r}].notna()].copy()")
                elif op == "contains":
                    lines.append(f"    {var_name} = {in_df}[{in_df}[{col!r}].astype(str).str.contains({str(val or '')!r}, regex=False, na=False)].copy()")
                elif op == "startswith":
                    lines.append(f"    {var_name} = {in_df}[{in_df}[{col!r}].astype(str).str.startswith({str(val or '')!r}, na=False)].copy()")
                elif op == "endswith":
                    lines.append(f"    {var_name} = {in_df}[{in_df}[{col!r}].astype(str).str.endswith({str(val or '')!r}, na=False)].copy()")
                elif op == "in":
                    lines.append(f"    {var_name} = {in_df}[{in_df}[{col!r}].isin({list(val) if isinstance(val, (list, tuple, set)) else [val]!r})].copy()")
                else:
                    py_op = "==" if op in ("==", "=") else op
                    if py_op not in ("==", "!=", ">", "<", ">=", "<="):
                        py_op = "=="
                    lines.append(f"    {var_name} = {in_df}[{in_df}[{col!r}] {py_op} {val!r}].copy()")
            elif ntype == "ColumnFilter":
                inc = cfg.get("include_columns", [])
                lines.append(f"    {var_name} = {in_df}[{list(inc)!r}].copy()")
            elif ntype == "DuplicateRemover":
                sub = cfg.get("subset_columns")
                keep = cfg.get("keep", "first")
                if sub:
                    lines.append(f"    {var_name} = {in_df}.drop_duplicates(subset={list(sub)!r}, keep={keep!r}).copy()")
                else:
                    lines.append(f"    {var_name} = {in_df}.drop_duplicates(keep={keep!r}).copy()")
            elif ntype == "SplitColumn":
                col = cfg.get("column", "")
                delim = cfg.get("delimiter", ",")
                new_cols = cfg.get("new_columns")
                max_sp = int(cfg.get("max_split", -1))
                drop_orig = bool(cfg.get("drop_original", False))
                lines.append(f"    {var_name} = {in_df}.copy()")
                n_arg = f", n={max_sp}" if max_sp > 0 else ""
                lines.append(f"    _split_{idx} = {var_name}[{col!r}].astype(str).str.split({delim!r}{n_arg}, expand=True)")
                if new_cols:
                    lines.append(f"    for _i, _cname in enumerate({list(new_cols)!r}):")
                    lines.append(f"        {var_name}[_cname] = _split_{idx}[_i] if _i in _split_{idx}.columns else ''")
                else:
                    lines.append(f"    for _i in range(_split_{idx}.shape[1]):")
                    lines.append(f"        {var_name}[f'{col}_{{_i + 1}}'] = _split_{idx}[_i]")
                if drop_orig:
                    lines.append(f"    {var_name} = {var_name}.drop(columns=[{col!r}])")
            elif ntype == "MergeColumns":
                cols = list(cfg.get("columns") or [])
                new_col = cfg.get("new_column", "merged")
                sep = cfg.get("separator", " ")
                drop_orig = bool(cfg.get("drop_originals", False))
                lines.append(f"    {var_name} = {in_df}.copy()")
                lines.append(f"    {var_name}[{new_col!r}] = {var_name}[{cols!r}].fillna('').astype(str).agg({sep!r}.join, axis=1)")
                if drop_orig and cols:
                    lines.append(f"    {var_name} = {var_name}.drop(columns={cols!r})")
            elif ntype == "UnpivotMelt":
                id_vars = list(cfg.get("id_vars") or [])
                val_vars = cfg.get("value_vars")
                var_n = cfg.get("var_name", "variable")
                val_n = cfg.get("value_name", "value")
                vv_arg = f", value_vars={list(val_vars)!r}" if val_vars is not None else ""
                lines.append(
                    f"    {var_name} = pd.melt({in_df}, id_vars={id_vars!r}{vv_arg}, "
                    f"var_name={var_n!r}, value_name={val_n!r})"
                )
            elif ntype == "PivotWide":
                idx_c = cfg.get("index_col", "")
                col_c = cfg.get("columns_col", "")
                val_c = cfg.get("values_col", "")
                agg = cfg.get("aggfunc", "first")
                lines.append(
                    f"    {var_name} = {in_df}.pivot_table(index={idx_c!r}, columns={col_c!r}, "
                    f"values={val_c!r}, aggfunc={agg!r}).reset_index()"
                )
            elif ntype == "Joiner":
                right_df = in_vars[1] if len(in_vars) >= 2 else "extra_tables.get('right', pd.DataFrame())"
                lk = cfg.get("left_key", "")
                rk = cfg.get("right_key", lk)
                jtype = str(cfg.get("join_type", "inner")).lower()
                if jtype == "full":
                    jtype = "outer"
                lines.append(
                    f"    {var_name} = pd.merge({in_df}, {right_df}, left_on={lk!r}, right_on={rk!r}, "
                    f"how={jtype!r}, suffixes=('', '_right'))"
                )
            elif ntype == "RegexExtract":
                col = cfg.get("column", "")
                pat = cfg.get("pattern", "")
                new_col = cfg.get("new_column", "extracted")
                default = cfg.get("default", "")
                lines.append(f"    {var_name} = {in_df}.copy()")
                lines.append(
                    f"    {var_name}[{new_col!r}] = {var_name}[{col!r}].astype(str).str.extract({pat!r}, expand=False).fillna({default!r})"
                )
            elif ntype == "TypeCast":
                col = cfg.get("column", "")
                ttype = str(cfg.get("target_type", "str")).lower()
                lines.append(f"    {var_name} = {in_df}.copy()")
                if ttype in ("int", "integer"):
                    lines.append(f"    {var_name}[{col!r}] = pd.to_numeric({var_name}[{col!r}], errors='coerce').fillna(0).astype(int)")
                elif ttype in ("float", "numeric", "double"):
                    lines.append(f"    {var_name}[{col!r}] = pd.to_numeric({var_name}[{col!r}], errors='coerce').astype(float)")
                elif ttype in ("bool", "boolean"):
                    lines.append(f"    {var_name}[{col!r}] = {var_name}[{col!r}].astype(str).str.strip().str.lower().isin(['true', '1', 'yes'])")
                else:
                    lines.append(f"    {var_name}[{col!r}] = {var_name}[{col!r}].astype(str)")
            elif ntype == "ComputeColumn":
                new_col = cfg.get("new_column", "computed")
                expr = str(cfg.get("expression", ""))
                # Translate [Col] to backtick pandas query/eval column reference
                pd_expr = _BRACKET_COL_RE.sub(lambda m: f"`{m.group(1).strip()}`", expr)
                lines.append(f"    {var_name} = {in_df}.copy()")
                lines.append(f"    {var_name}[{new_col!r}] = {var_name}.eval({pd_expr!r})")
            elif ntype == "GroupBy":
                gcol = cfg.get("group_by", "")
                acol = cfg.get("aggregate_column", "")
                afn = cfg.get("function", "sum")
                lines.append(f"    {var_name} = {in_df}.groupby({gcol!r}, as_index=False)[{acol!r}].agg({afn!r})")
            else:
                lines.append(f"    {var_name} = {in_df}.copy()")

        last_var = var_map.get(order[-1], "df") if order else "df"
        lines.append(f"    return {last_var}")
        lines.append("")
        return "\n".join(lines)

    def export_sql_recipe(self, table_name: str = "source_data") -> str:
        """Generate a clean, standalone CTE-chained SQL script for this ETL pipeline."""
        def _q_ident(ident: str) -> str:
            safe = str(ident or "col").replace('"', '""')
            return f'"{safe}"'

        def _q_lit(val: Any) -> str:
            if val is None:
                return "NULL"
            if isinstance(val, bool):
                return "TRUE" if val else "FALSE"
            if isinstance(val, (int, float)):
                return str(val)
            return "'" + str(val).replace("'", "''") + "'"

        order = self._topological_order()
        cte_map: Dict[str, str] = {}
        ctes: List[str] = []
        base_tbl = _q_ident(table_name)

        for idx, nid in enumerate(order, start=1):
            node = self.nodes[nid]
            cte_name = f"step_{idx}"
            cte_map[nid] = cte_name
            in_ctes = [cte_map[src] for src in node.input_node_ids if src in cte_map]
            src_tbl = in_ctes[0] if in_ctes else base_tbl
            cfg = node.config
            ntype = node.node_type

            if ntype == "CSVReader":
                if idx == 1:
                    sql_body = f"SELECT * FROM {base_tbl}"
                else:
                    other_name = getattr(cfg.get("dataset"), "name", None) or node.name or f"right_table_{idx}"
                    sql_body = f"SELECT * FROM {_q_ident(other_name)}"
            elif ntype == "RowFilter":
                col_q = _q_ident(cfg.get("column", ""))
                op = str(cfg.get("operator", "==")).strip().lower()
                val = cfg.get("value")
                if op == "is_null":
                    cond = f"{col_q} IS NULL"
                elif op == "not_null":
                    cond = f"{col_q} IS NOT NULL"
                elif op == "contains":
                    cond = f"CAST({col_q} AS TEXT) LIKE {_q_lit('%' + str(val or '') + '%')}"
                elif op == "startswith":
                    cond = f"CAST({col_q} AS TEXT) LIKE {_q_lit(str(val or '') + '%')}"
                elif op == "endswith":
                    cond = f"CAST({col_q} AS TEXT) LIKE {_q_lit('%' + str(val or ''))}"
                elif op == "in":
                    vals = list(val) if isinstance(val, (list, tuple, set)) else [val]
                    cond = f"{col_q} IN ({', '.join(_q_lit(v) for v in vals)})"
                else:
                    sql_op = "=" if op in ("==", "=") else ("<>" if op == "!=" else op)
                    if sql_op not in ("=", "<>", ">", "<", ">=", "<="):
                        sql_op = "="
                    cond = f"{col_q} {sql_op} {_q_lit(val)}"
                sql_body = f"SELECT * FROM {src_tbl} WHERE {cond}"
            elif ntype == "ColumnFilter":
                inc = cfg.get("include_columns") or []
                proj = ", ".join(_q_ident(c) for c in inc) if inc else "*"
                sql_body = f"SELECT {proj} FROM {src_tbl}"
            elif ntype == "DuplicateRemover":
                sub = cfg.get("subset_columns")
                if sub:
                    part_cols = ", ".join(_q_ident(c) for c in sub)
                    sql_body = (
                        f"SELECT * FROM ("
                        f"SELECT *, ROW_NUMBER() OVER (PARTITION BY {part_cols} ORDER BY 1) AS _mw_rn "
                        f"FROM {src_tbl}) AS _dedup WHERE _mw_rn = 1"
                    )
                else:
                    sql_body = f"SELECT DISTINCT * FROM {src_tbl}"
            elif ntype == "SplitColumn":
                col_q = _q_ident(cfg.get("column", ""))
                delim = str(cfg.get("delimiter", ","))
                new_cols = cfg.get("new_columns") or [f"{cfg.get('column', 'col')}_1", f"{cfg.get('column', 'col')}_2"]
                c1 = _q_ident(new_cols[0])
                c2 = _q_ident(new_cols[1]) if len(new_cols) > 1 else _q_ident(f"{cfg.get('column', 'col')}_2")
                sql_body = (
                    f"SELECT *, "
                    f"SUBSTR({col_q}, 1, CASE WHEN INSTR({col_q}, {_q_lit(delim)}) > 0 "
                    f"THEN INSTR({col_q}, {_q_lit(delim)}) - 1 ELSE LENGTH({col_q}) END) AS {c1}, "
                    f"CASE WHEN INSTR({col_q}, {_q_lit(delim)}) > 0 "
                    f"THEN SUBSTR({col_q}, INSTR({col_q}, {_q_lit(delim)}) + {len(delim)}) ELSE '' END AS {c2} "
                    f"FROM {src_tbl}"
                )
            elif ntype == "MergeColumns":
                cols = list(cfg.get("columns") or [])
                sep = str(cfg.get("separator", " "))
                new_col = _q_ident(cfg.get("new_column", "merged"))
                if cols:
                    expr = f" || {_q_lit(sep)} || ".join(f"COALESCE(CAST({_q_ident(c)} AS TEXT), '')" for c in cols)
                else:
                    expr = "''"
                sql_body = f"SELECT *, ({expr}) AS {new_col} FROM {src_tbl}"
            elif ntype == "UnpivotMelt":
                id_vars = list(cfg.get("id_vars") or [])
                val_vars = list(cfg.get("value_vars") or [])
                var_n = _q_ident(cfg.get("var_name", "variable"))
                val_n = _q_ident(cfg.get("value_name", "value"))
                id_proj = ", ".join(_q_ident(c) for c in id_vars)
                prefix = f"{id_proj}, " if id_proj else ""
                if val_vars:
                    unions = [
                        f"SELECT {prefix}{_q_lit(vv)} AS {var_n}, {_q_ident(vv)} AS {val_n} FROM {src_tbl}"
                        for vv in val_vars
                    ]
                    sql_body = " UNION ALL ".join(unions)
                else:
                    sql_body = f"SELECT * FROM {src_tbl} /* unpivot_melt */"
            elif ntype == "PivotWide":
                idx_q = _q_ident(cfg.get("index_col", ""))
                col_q = _q_ident(cfg.get("columns_col", ""))
                val_q = _q_ident(cfg.get("values_col", ""))
                agg = str(cfg.get("aggfunc", "first")).upper()
                sql_agg = {"FIRST": "MAX", "MEAN": "AVG", "SUM": "SUM", "COUNT": "COUNT", "MIN": "MIN", "MAX": "MAX"}.get(agg, "MAX")
                sql_body = (
                    f"SELECT {idx_q}, {col_q}, {sql_agg}({val_q}) AS pivoted_value "
                    f"FROM {src_tbl} GROUP BY {idx_q}, {col_q}"
                )
            elif ntype == "Joiner":
                right_tbl = in_ctes[1] if len(in_ctes) >= 2 else _q_ident(cfg.get("right_table_name", "right_table"))
                lk = _q_ident(cfg.get("left_key", ""))
                rk = _q_ident(cfg.get("right_key", cfg.get("left_key", "")))
                jtype = str(cfg.get("join_type", "inner")).lower()
                join_kw = {
                    "inner": "INNER JOIN",
                    "left": "LEFT JOIN",
                    "right": "RIGHT JOIN",
                    "full": "FULL OUTER JOIN",
                    "outer": "FULL OUTER JOIN",
                }.get(jtype, "INNER JOIN")
                sql_body = f"SELECT l.*, r.* FROM {src_tbl} AS l {join_kw} {right_tbl} AS r ON l.{lk} = r.{rk}"
            elif ntype == "RegexExtract":
                col_q = _q_ident(cfg.get("column", ""))
                pat = str(cfg.get("pattern", ""))
                new_q = _q_ident(cfg.get("new_column", "extracted"))
                sql_body = f"SELECT *, REGEXP_EXTRACT(CAST({col_q} AS TEXT), {_q_lit(pat)}) AS {new_q} FROM {src_tbl}"
            elif ntype == "TypeCast":
                col_q = _q_ident(cfg.get("column", ""))
                ttype = str(cfg.get("target_type", "str")).lower()
                sql_type = {
                    "int": "INTEGER",
                    "integer": "INTEGER",
                    "float": "DOUBLE PRECISION",
                    "numeric": "DOUBLE PRECISION",
                    "bool": "BOOLEAN",
                    "boolean": "BOOLEAN",
                }.get(ttype, "TEXT")
                sql_body = f"SELECT *, CAST({col_q} AS {sql_type}) AS {col_q} FROM {src_tbl}"
            elif ntype == "ComputeColumn":
                new_q = _q_ident(cfg.get("new_column", "computed"))
                expr = str(cfg.get("expression", "0"))
                sql_expr = _BRACKET_COL_RE.sub(lambda m: _q_ident(m.group(1).strip()), expr)
                sql_body = f"SELECT *, ({sql_expr}) AS {new_q} FROM {src_tbl}"
            elif ntype == "GroupBy":
                g_q = _q_ident(cfg.get("group_by", ""))
                a_q = _q_ident(cfg.get("aggregate_column", ""))
                afn = str(cfg.get("function", "sum")).upper()
                sql_afn = {"SUM": "SUM", "MEAN": "AVG", "COUNT": "COUNT"}.get(afn, "SUM")
                sql_body = f"SELECT {g_q}, {sql_afn}({a_q}) AS {_q_ident(cfg.get('function', 'sum') + '_' + str(cfg.get('aggregate_column', '')))} FROM {src_tbl} GROUP BY {g_q}"
            else:
                sql_body = f"SELECT * FROM {src_tbl}"

            ctes.append(f"{cte_name} AS (\n    -- {node.name} ({ntype})\n    {sql_body}\n)")

        if not ctes:
            return f"-- Empty ETL pipeline: {self.name}\nSELECT * FROM {base_tbl};\n"

        final_cte = cte_map[order[-1]]
        return (
            f"-- Auto-generated SQL ETL recipe for: {self.name}\n"
            f"WITH\n" + ",\n".join(ctes) + f"\nSELECT * FROM {final_cte};\n"
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serializes KNIME workflow DAG to portable JSON dict."""
        nodes_data = {}
        for nid, n in self.nodes.items():
            nodes_data[nid] = {
                "name": n.name,
                "type": n.node_type,
                "config": {
                    k: v
                    for k, v in n.config.items()
                    if not callable(v) and not isinstance(v, TabularDataset)
                },
                "status": n.status,
            }
        return {
            "name": self.name,
            "nodes": nodes_data,
            "connections": self.connections
        }


# ==============================================================================
# Additional Production-Grade KNIME Pipeline Nodes
# ==============================================================================

class JoinerNode(PipelineNode):
    """Joins two input tables on specified key columns (Inner, Left, Right, Full Outer)."""
    def __init__(self, node_id: str, name: str = "Joiner", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "Joiner", config)

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        if len(inputs) < 2:
            raise ValueError("JoinerNode requires 2 input datasets")
        left_ds, right_ds = inputs[0], inputs[1]

        left_key = self.config.get("left_key", left_ds.columns[0] if left_ds.columns else None)
        right_key = self.config.get("right_key", right_ds.columns[0] if right_ds.columns else None)
        join_type = self.config.get("join_type", "inner").lower()

        lk_idx = left_ds.columns.index(left_key)
        rk_idx = right_ds.columns.index(right_key)

        # Right columns excluding duplicate key column
        right_cols_to_add = [c for i, c in enumerate(right_ds.columns) if i != rk_idx]
        out_cols = list(left_ds.columns) + [f"right_{c}" if c in left_ds.columns else c for c in right_cols_to_add]

        # Index right rows by key
        right_map: Dict[Any, List[List[Any]]] = {}
        for r in right_ds.rows:
            if rk_idx < len(r):
                k = str(r[rk_idx]).strip()
                right_map.setdefault(k, []).append(r)

        matched_right_keys: Set[str] = set()
        out_rows = []

        for l_row in left_ds.rows:
            if lk_idx >= len(l_row):
                continue
            l_key = str(l_row[lk_idx]).strip()
            if l_key in right_map:
                matched_right_keys.add(l_key)
                for r_match in right_map[l_key]:
                    r_part = [r_match[i] for i in range(len(right_ds.columns)) if i != rk_idx]
                    out_rows.append(list(l_row) + r_part)
            elif join_type in ("left", "full", "outer"):
                empty_r = [None] * len(right_cols_to_add)
                out_rows.append(list(l_row) + empty_r)

        if join_type in ("right", "full", "outer"):
            for r_key, r_rows in right_map.items():
                if r_key not in matched_right_keys:
                    for r_unmatched in r_rows:
                        empty_l = [None] * len(left_ds.columns)
                        # Copy the unmatched right key into the unified key slot so
                        # right/full outer joins preserve key values instead of emitting None.
                        empty_l[lk_idx] = r_unmatched[rk_idx]
                        r_part = [r_unmatched[i] for i in range(len(right_ds.columns)) if i != rk_idx]
                        out_rows.append(empty_l + r_part)

        self.cached_output = TabularDataset(name=f"{left_ds.name}_joined", columns=out_cols, rows=out_rows)
        self.status = "EXECUTED"
        return self.cached_output


class MissingValueHandlerNode(PipelineNode):
    """Handles missing or None values via dropping or imputation (Mean, Median, Constant)."""
    def __init__(self, node_id: str, name: str = "Missing Value Handler", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "MissingValueHandler", config)

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        ds = inputs[0]
        strategy = self.config.get("strategy", "drop").lower()  # 'drop', 'mean', 'median', 'constant'
        fill_val = self.config.get("fill_value", 0)

        def _is_missing(val: Any) -> bool:
            if val is None:
                return True
            if isinstance(val, float) and math.isnan(val):
                return True
            return isinstance(val, str) and val.strip() in ("", "None", "NaN", "null")

        if strategy == "drop":
            cleaned = [r for r in ds.rows if not any(_is_missing(c) for c in r)]
            self.cached_output = TabularDataset(name=ds.name, columns=ds.columns, rows=cleaned)
        elif strategy in ("mean", "median"):
            # Compute column statistics strictly for numeric columns (skip text/non-numeric columns
            # so categorical fields are never overwritten with numeric means/medians, and exclude bools).
            col_fill: Dict[int, float] = {}
            for c_i, col_name in enumerate(ds.columns):
                if ds.col_types.get(col_name) != "numeric":
                    continue
                nums: List[float] = []
                for r in ds.rows:
                    if c_i < len(r) and not _is_missing(r[c_i]) and not isinstance(r[c_i], bool):
                        try:
                            fv = float(r[c_i])
                            if math.isfinite(fv):
                                nums.append(fv)
                        except (ValueError, TypeError) as exc:
                            log_suppressed(_logger, f"Skipping non-numeric value during MissingValueHandlerNode on '{col_name}'", exc)
                if nums:
                    if strategy == "mean":
                        col_fill[c_i] = round(sum(nums) / len(nums), 4)
                    else:
                        s_nums = sorted(nums)
                        n_s = len(s_nums)
                        med = s_nums[n_s // 2] if n_s % 2 == 1 else (s_nums[n_s // 2 - 1] + s_nums[n_s // 2]) / 2.0
                        col_fill[c_i] = round(med, 4)

            imputed = []
            for r in ds.rows:
                new_r = []
                for c_i in range(len(ds.columns)):
                    val = r[c_i] if c_i < len(r) else None
                    if _is_missing(val) and c_i in col_fill:
                        new_r.append(col_fill[c_i])
                    else:
                        new_r.append(val)
                imputed.append(new_r)
            self.cached_output = TabularDataset(name=ds.name, columns=ds.columns, rows=imputed)
        else:
            # Constant fill
            filled = []
            for r in ds.rows:
                filled.append([fill_val if _is_missing(c) else c for c in r])
            self.cached_output = TabularDataset(name=ds.name, columns=ds.columns, rows=filled)

        self.status = "EXECUTED"
        return self.cached_output


class DuplicateRemoverNode(PipelineNode):
    """Deduplicates rows based on entire row or subset of key columns (`keep='first'|'last'`)."""
    def __init__(self, node_id: str, name: str = "Duplicate Remover", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "DuplicateRemover", config)

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        ds = inputs[0]
        subset_cols = self.config.get("subset_columns", ds.columns)
        keep = str(self.config.get("keep", "first")).strip().lower()
        sub_indices = [ds.columns.index(c) for c in subset_cols if c in ds.columns]

        if keep == "last":
            seen: Set[Tuple[Any, ...]] = set()
            rev_deduped = []
            for r in reversed(ds.rows):
                key = tuple(r[i] if i < len(r) else None for i in sub_indices)
                if key not in seen:
                    seen.add(key)
                    rev_deduped.append(r)
            deduped = list(reversed(rev_deduped))
        else:
            seen = set()
            deduped = []
            for r in ds.rows:
                key = tuple(r[i] if i < len(r) else None for i in sub_indices)
                if key not in seen:
                    seen.add(key)
                    deduped.append(r)

        self.cached_output = TabularDataset(name=ds.name, columns=ds.columns, rows=deduped)
        self.status = "EXECUTED"
        return self.cached_output


class StringManipulatorNode(PipelineNode):
    """Performs regex substitution, case conversion, and trimming on string columns."""
    def __init__(self, node_id: str, name: str = "String Manipulator", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "StringManipulator", config)

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        ds = inputs[0]
        target_col = self.config.get("column")
        operation = self.config.get("operation", "upper").lower()  # 'upper', 'lower', 'title', 'trim', 'replace'
        search_pat = self.config.get("search_pattern", "")
        replace_pat = self.config.get("replace_pattern", "")

        if not target_col or target_col not in ds.columns:
            self.cached_output = ds
            return ds

        c_idx = ds.columns.index(target_col)
        new_rows = []
        for r in ds.rows:
            new_r = list(r)
            if c_idx < len(new_r):
                val_str = str(new_r[c_idx])
                if operation == "upper": new_r[c_idx] = val_str.upper()
                elif operation == "lower": new_r[c_idx] = val_str.lower()
                elif operation == "title": new_r[c_idx] = val_str.title()
                elif operation == "trim": new_r[c_idx] = val_str.strip()
                elif operation == "replace":
                    import re
                    new_r[c_idx] = re.sub(search_pat, replace_pat, val_str)
            new_rows.append(new_r)

        self.cached_output = TabularDataset(name=ds.name, columns=ds.columns, rows=new_rows)
        self.status = "EXECUTED"
        return self.cached_output


class LinearRegressionNode(PipelineNode):
    """Fits Ordinary Least Squares (OLS) regression and outputs predictions with R-squared."""
    def __init__(self, node_id: str, name: str = "Linear Regression", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "LinearRegression", config)
        self.r_squared: float = 0.0
        self.intercept: float = 0.0
        self.coefficients: List[float] = []

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        ds = inputs[0]
        x_col = self.config.get("feature_column")
        y_col = self.config.get("target_column")

        if not x_col or not y_col or x_col not in ds.columns or y_col not in ds.columns:
            self.cached_output = ds
            return ds

        x_idx = ds.columns.index(x_col)
        y_idx = ds.columns.index(y_col)

        # Validate and collect (x, y) pairs in lockstep: dropping a bad y MUST also
        # drop its paired x (and vice versa) so OLS vectors stay strictly aligned.
        xs, ys = [], []
        for r in ds.rows:
            if x_idx >= len(r) or y_idx >= len(r):
                continue
            rx, ry = r[x_idx], r[y_idx]
            if rx is None or ry is None or isinstance(rx, bool) or isinstance(ry, bool):
                continue
            try:
                xv = float(rx)
                yv = float(ry)
            except (ValueError, TypeError):
                continue
            if math.isfinite(xv) and math.isfinite(yv):
                xs.append(xv)
                ys.append(yv)

        n = len(xs)
        if n < 2:
            self.cached_output = ds
            return ds

        mean_x, mean_y = sum(xs) / n, sum(ys) / n
        ss_xx = sum((x - mean_x)**2 for x in xs)
        ss_xy = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
        ss_yy = sum((y - mean_y)**2 for y in ys)

        slope = ss_xy / ss_xx if ss_xx != 0 else 0.0
        intercept = mean_y - slope * mean_x
        self.intercept = round(intercept, 4)
        self.coefficients = [round(slope, 4)]
        self.r_squared = round((ss_xy**2) / (ss_xx * ss_yy), 4) if (ss_xx * ss_yy) != 0 else 0.0

        pred_col_name = f"Pred_{y_col}"
        out_cols = list(ds.columns) + [pred_col_name]
        out_rows = []
        for r in ds.rows:
            try:
                val_x = float(r[x_idx])
                pred = round(intercept + slope * val_x, 4)
            except (ValueError, TypeError):
                pred = 0.0
            out_rows.append(list(r) + [pred])

        self.cached_output = TabularDataset(name=f"{ds.name}_predicted", columns=out_cols, rows=out_rows)
        self.status = "EXECUTED"
        return self.cached_output


# ==============================================================================
# Wave K: Power-Query-Style Visual No-Code ETL Transform Nodes
# ==============================================================================


class SplitColumnNode(PipelineNode):
    """Splits a string column on a delimiter into multiple new columns."""

    def __init__(self, node_id: str, name: str = "Split Column", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "SplitColumn", config)

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        if not inputs:
            raise ValueError("SplitColumnNode requires 1 input dataset")
        ds = inputs[0]
        col = self.config.get("column")
        delim = str(self.config.get("delimiter", ","))
        new_cols_cfg = self.config.get("new_columns")
        max_split = int(self.config.get("max_split", -1))
        drop_original = bool(self.config.get("drop_original", False))

        if not col or col not in ds.columns:
            self.cached_output = ds
            self.status = "EXECUTED"
            return ds

        c_idx = ds.columns.index(col)
        split_parts: List[List[str]] = []
        max_found = 0
        for r in ds.rows:
            raw = "" if (c_idx >= len(r) or r[c_idx] is None) else str(r[c_idx])
            parts = raw.split(delim, max_split) if max_split >= 0 else raw.split(delim)
            parts = [p.strip() for p in parts]
            max_found = max(max_found, len(parts))
            split_parts.append(parts)

        if new_cols_cfg:
            new_cols = [str(c) for c in new_cols_cfg]
        else:
            new_cols = [f"{col}_{i + 1}" for i in range(max(1, max_found))]

        keep_indices = [i for i in range(len(ds.columns)) if not (drop_original and i == c_idx)]
        out_cols = [ds.columns[i] for i in keep_indices] + new_cols
        out_rows = []
        for r, parts in zip(ds.rows, split_parts):
            base = [r[i] if i < len(r) else None for i in keep_indices]
            extra = [parts[j] if j < len(parts) else "" for j in range(len(new_cols))]
            out_rows.append(base + extra)

        self.cached_output = TabularDataset(name=ds.name, columns=out_cols, rows=out_rows)
        self.status = "EXECUTED"
        return self.cached_output


class MergeColumnsNode(PipelineNode):
    """Concatenates multiple columns with a separator into a new column."""

    def __init__(self, node_id: str, name: str = "Merge Columns", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "MergeColumns", config)

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        if not inputs:
            raise ValueError("MergeColumnsNode requires 1 input dataset")
        ds = inputs[0]
        cols = [c for c in (self.config.get("columns") or []) if c in ds.columns]
        new_col = str(self.config.get("new_column") or "Merged")
        sep = str(self.config.get("separator", " "))
        drop_originals = bool(self.config.get("drop_originals", False))

        col_indices = [ds.columns.index(c) for c in cols]
        drop_set = set(col_indices) if drop_originals else set()
        keep_indices = [i for i in range(len(ds.columns)) if i not in drop_set]
        out_cols = [ds.columns[i] for i in keep_indices] + [new_col]

        out_rows = []
        for r in ds.rows:
            base = [r[i] if i < len(r) else None for i in keep_indices]
            vals = ["" if (i >= len(r) or r[i] is None) else str(r[i]) for i in col_indices]
            out_rows.append(base + [sep.join(vals)])

        self.cached_output = TabularDataset(name=ds.name, columns=out_cols, rows=out_rows)
        self.status = "EXECUTED"
        return self.cached_output


class UnpivotMeltNode(PipelineNode):
    """Unpivots (melts) wide columns into long `(id_vars..., var_name, value_name)` rows."""

    def __init__(self, node_id: str, name: str = "Unpivot / Melt", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "UnpivotMelt", config)

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        if not inputs:
            raise ValueError("UnpivotMeltNode requires 1 input dataset")
        ds = inputs[0]
        id_vars = [c for c in (self.config.get("id_vars") or []) if c in ds.columns]
        val_vars_cfg = self.config.get("value_vars")
        if val_vars_cfg is not None:
            val_vars = [c for c in val_vars_cfg if c in ds.columns]
        else:
            id_set = set(id_vars)
            val_vars = [c for c in ds.columns if c not in id_set]
        var_name = str(self.config.get("var_name", "variable"))
        value_name = str(self.config.get("value_name", "value"))

        id_indices = [ds.columns.index(c) for c in id_vars]
        val_indices = [(c, ds.columns.index(c)) for c in val_vars]

        out_cols = list(id_vars) + [var_name, value_name]
        out_rows = []
        for r in ds.rows:
            id_vals = [r[i] if i < len(r) else None for i in id_indices]
            for v_col, v_idx in val_indices:
                cell = r[v_idx] if v_idx < len(r) else None
                out_rows.append(id_vals + [v_col, cell])

        self.cached_output = TabularDataset(name=f"{ds.name}_melted", columns=out_cols, rows=out_rows)
        self.status = "EXECUTED"
        return self.cached_output


class PivotWideNode(PipelineNode):
    """Pivots long rows into a wide matrix grouped by `index_col` across `columns_col`."""

    def __init__(self, node_id: str, name: str = "Pivot Wide", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "PivotWide", config)

    @staticmethod
    def _agg_values(vals: List[Any], aggfunc: str) -> Any:
        if not vals:
            return None
        fn = str(aggfunc or "first").strip().lower()
        if fn == "first":
            return vals[0]
        if fn == "count":
            return len(vals)
        nums: List[float] = []
        for v in vals:
            if v is None or isinstance(v, bool):
                continue
            try:
                fv = float(v)
                if math.isfinite(fv):
                    nums.append(fv)
            except (ValueError, TypeError) as exc:
                log_suppressed(_logger, "Skipping non-numeric value in PivotWideNode aggregation", exc)
        if not nums:
            return vals[0]
        if fn == "sum":
            return round(sum(nums), 6)
        if fn in ("mean", "avg"):
            return round(sum(nums) / len(nums), 6)
        if fn == "min":
            return min(nums)
        if fn == "max":
            return max(nums)
        return vals[0]

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        if not inputs:
            raise ValueError("PivotWideNode requires 1 input dataset")
        ds = inputs[0]
        idx_col = self.config.get("index_col")
        col_col = self.config.get("columns_col")
        val_col = self.config.get("values_col")
        aggfunc = str(self.config.get("aggfunc", "first")).strip().lower()

        if idx_col not in ds.columns or col_col not in ds.columns or val_col not in ds.columns:
            self.cached_output = ds
            self.status = "EXECUTED"
            return ds

        i_idx = ds.columns.index(idx_col)
        c_idx = ds.columns.index(col_col)
        v_idx = ds.columns.index(val_col)

        row_order: List[Any] = []
        col_order: List[str] = []
        buckets: Dict[Tuple[Any, str], List[Any]] = {}

        for r in ds.rows:
            r_key = r[i_idx] if i_idx < len(r) else None
            c_key = "" if (c_idx >= len(r) or r[c_idx] is None) else str(r[c_idx])
            val = r[v_idx] if v_idx < len(r) else None
            if r_key not in row_order:
                row_order.append(r_key)
            if c_key not in col_order:
                col_order.append(c_key)
            buckets.setdefault((r_key, c_key), []).append(val)

        out_cols = [str(idx_col)] + col_order
        out_rows = []
        for rk in row_order:
            row = [rk]
            for ck in col_order:
                row.append(self._agg_values(buckets.get((rk, ck), []), aggfunc))
            out_rows.append(row)

        self.cached_output = TabularDataset(name=f"{ds.name}_pivoted", columns=out_cols, rows=out_rows)
        self.status = "EXECUTED"
        return self.cached_output


class RegexExtractNode(PipelineNode):
    """Extracts a regex capture group from a string column into a new column."""

    def __init__(self, node_id: str, name: str = "Regex Extract", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "RegexExtract", config)

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        if not inputs:
            raise ValueError("RegexExtractNode requires 1 input dataset")
        ds = inputs[0]
        col = self.config.get("column")
        pattern = str(self.config.get("pattern", ""))
        new_col = str(self.config.get("new_column") or f"{col}_extract")
        group_idx = int(self.config.get("group", 1))
        default_val = self.config.get("default", "")

        if not col or col not in ds.columns or not pattern:
            self.cached_output = ds
            self.status = "EXECUTED"
            return ds

        compiled = re.compile(pattern)
        c_idx = ds.columns.index(col)
        out_cols = list(ds.columns) + [new_col]
        out_rows = []
        for r in ds.rows:
            raw = "" if (c_idx >= len(r) or r[c_idx] is None) else str(r[c_idx])
            m = compiled.search(raw)
            if m is None:
                extracted = default_val
            else:
                try:
                    extracted = m.group(group_idx) if group_idx <= (m.lastindex or 0) else m.group(0)
                except IndexError:
                    extracted = m.group(0)
            out_rows.append(list(r) + [extracted])

        self.cached_output = TabularDataset(name=ds.name, columns=out_cols, rows=out_rows)
        self.status = "EXECUTED"
        return self.cached_output


class TypeCastNode(PipelineNode):
    """Casts values in a column to `int`, `float`, `str`, or `bool` safely."""

    def __init__(self, node_id: str, name: str = "Type Cast", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "TypeCast", config)

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        if not inputs:
            raise ValueError("TypeCastNode requires 1 input dataset")
        ds = inputs[0]
        col = self.config.get("column")
        target = str(self.config.get("target_type", "str")).strip().lower()
        default_val = self.config.get("default")

        if not col or col not in ds.columns:
            self.cached_output = ds
            self.status = "EXECUTED"
            return ds

        c_idx = ds.columns.index(col)
        out_rows = []
        for r in ds.rows:
            new_r = list(r)
            if c_idx < len(new_r):
                raw = new_r[c_idx]
                casted: Any = default_val
                if target in ("int", "integer"):
                    if isinstance(raw, bool) or raw is None:
                        casted = default_val
                    else:
                        try:
                            fv = float(str(raw).replace(",", "").strip())
                            casted = int(fv) if math.isfinite(fv) else default_val
                        except (ValueError, TypeError, OverflowError) as exc:
                            log_suppressed(_logger, f"TypeCastNode int conversion failed for {raw!r}", exc)
                            casted = default_val
                elif target in ("float", "numeric", "double"):
                    if isinstance(raw, bool) or raw is None:
                        casted = default_val
                    else:
                        try:
                            fv = float(str(raw).replace(",", "").strip())
                            casted = fv if math.isfinite(fv) else default_val
                        except (ValueError, TypeError, OverflowError) as exc:
                            log_suppressed(_logger, f"TypeCastNode float conversion failed for {raw!r}", exc)
                            casted = default_val
                elif target in ("bool", "boolean"):
                    if isinstance(raw, bool):
                        casted = raw
                    else:
                        s = str(raw or "").strip().lower()
                        if s in ("true", "1", "yes", "y", "t"):
                            casted = True
                        elif s in ("false", "0", "no", "n", "f", ""):
                            casted = False
                        else:
                            casted = bool(default_val)
                else:
                    casted = "" if raw is None else str(raw)
                new_r[c_idx] = casted
            out_rows.append(new_r)

        self.cached_output = TabularDataset(name=ds.name, columns=ds.columns, rows=out_rows)
        self.status = "EXECUTED"
        return self.cached_output


class ComputeColumnNode(PipelineNode):
    """Computes a new column using a strict safe AST formula evaluator (NO eval/exec)."""

    def __init__(self, node_id: str, name: str = "Compute Column", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "ComputeColumn", config)

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        if not inputs:
            raise ValueError("ComputeColumnNode requires 1 input dataset")
        ds = inputs[0]
        new_col = str(self.config.get("new_column") or "Computed")
        expr = str(self.config.get("expression") or "")
        if not expr.strip():
            raise ValueError("ComputeColumnNode requires a non-empty 'expression' string")

        out_cols = list(ds.columns) + [new_col]
        out_rows = []
        for r in ds.rows:
            row_map = {c: (r[i] if i < len(r) else None) for i, c in enumerate(ds.columns)}
            val = safe_eval_row_expression(expr, row_map)
            out_rows.append(list(r) + [val])

        self.cached_output = TabularDataset(name=ds.name, columns=out_cols, rows=out_rows)
        self.status = "EXECUTED"
        return self.cached_output


VisualETLPipeline = KnimePipeline

__all__ = [
    "CSVReaderNode",
    "ColumnFilterNode",
    "ComputeColumnNode",
    "DuplicateRemoverNode",
    "GroupByAggregatorNode",
    "JoinerNode",
    "KnimePipeline",
    "LinearRegressionNode",
    "MathFormulaNode",
    "MergeColumnsNode",
    "MissingValueHandlerNode",
    "NormalizerNode",
    "PipelineNode",
    "PivotWideNode",
    "RegexExtractNode",
    "RowFilterNode",
    "SplitColumnNode",
    "StringManipulatorNode",
    "TypeCastNode",
    "UnpivotMeltNode",
    "VisualETLPipeline",
    "safe_eval_row_expression",
]

