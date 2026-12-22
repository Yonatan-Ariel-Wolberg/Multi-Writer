"""
Multi-Writer — KNIME-Style Visual DAG Data Pipeline Engine
======================================================================
Module:       multi_writer.data_studio.knime_pipeline
Layer:        Data Studio
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only

Purpose:
    Implements a modular, node-based Directed Acyclic Graph (DAG) workflow
    engine (``KnimePipeline``, ``PipelineNode``) with 11 production data-prep
    and modeling nodes: CSV ingestion, row/column filtering, math formulas,
    normalization, group-by aggregation, relational joins, missing-value
    imputation, deduplication, string transforms, and OLS linear regression.

Key Invariants & Design Notes:
    - ``KnimePipeline.execute`` validates acyclicity via Kahn's topological sort
      and raises ``ValueError`` on cycles before executing downstream nodes.
    - ``LinearRegressionNode`` filters ``(x, y)`` observations in lockstep so
      missing, boolean, or non-finite values in either column never misalign
      feature-target pairs during OLS fitting.
    - ``JoinerNode`` explicitly populates the unified key column on unmatched
      right/full-outer rows so outer-join keys are preserved rather than nulled.
    - ``MissingValueHandlerNode`` restricts mean/median imputation strictly to
      numeric columns (via ``ds.col_types``) and excludes ``bool``/non-finite
      entries so text columns are never overwritten with numeric fill values.
"""

import os
import csv
import math
import copy
from typing import List, Dict, Any, Optional, Set, Tuple
from .dataset import TabularDataset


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
        filtered_rows = []
        for r in ds.rows:
            if c_idx >= len(r):
                continue
            cell = r[c_idx]
            match = False
            try:
                num_c, num_v = float(cell), float(val)
                if op == ">": match = num_c > num_v
                elif op == "<": match = num_c < num_v
                elif op == ">=": match = num_c >= num_v
                elif op == "<=": match = num_c <= num_v
                elif op in ("==", "="): match = num_c == num_v
                elif op == "!=": match = num_c != num_v
            except (ValueError, TypeError):
                if op in ("==", "="): match = str(cell) == str(val)
                elif op == "!=": match = str(cell) != str(val)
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
                except (ValueError, TypeError):
                    pass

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
    Manages and executes a DAG data science workflow of pipeline nodes.
    """
    def __init__(self, name: str = "KNIME Workflow"):
        self.name: str = name
        self.nodes: Dict[str, PipelineNode] = {}
        self.connections: List[Tuple[str, str]] = []  # (source_id, target_id)

    def add_node(self, node: PipelineNode):
        self.nodes[node.node_id] = node

    def connect(self, source_id: str, target_id: str):
        if source_id not in self.nodes or target_id not in self.nodes:
            raise ValueError(f"Invalid node IDs: {source_id} -> {target_id}")
        self.connections.append((source_id, target_id))
        self.nodes[target_id].input_node_ids.append(source_id)

    def execute(self) -> Dict[str, TabularDataset]:
        """
        Executes DAG in topological order, returning outputs for all nodes.
        """
        # Topological Sort
        in_degree = {nid: 0 for nid in self.nodes}
        for _, tgt in self.connections:
            in_degree[tgt] += 1

        queue = [nid for nid, deg in in_degree.items() if deg == 0]
        order = []
        while queue:
            curr = queue.pop(0)
            order.append(curr)
            for src, tgt in self.connections:
                if src == curr:
                    in_degree[tgt] -= 1
                    if in_degree[tgt] == 0:
                        queue.append(tgt)

        # Any node inside or blocked by a cycle retains in_degree > 0 after Kahn's BFS.
        if len(order) != len(self.nodes):
            raise ValueError("Cycle detected in DAG pipeline")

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

    def to_dict(self) -> Dict[str, Any]:
        """Serializes KNIME workflow DAG to portable JSON dict."""
        nodes_data = {}
        for nid, n in self.nodes.items():
            nodes_data[nid] = {
                "name": n.name,
                "type": n.node_type,
                "config": {k: v for k, v in n.config.items() if not callable(v)},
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
                        except (ValueError, TypeError):
                            pass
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
    """Deduplicates rows based on entire row or subset of key columns."""
    def __init__(self, node_id: str, name: str = "Duplicate Remover", config: Optional[Dict[str, Any]] = None):
        super().__init__(node_id, name, "DuplicateRemover", config)

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        ds = inputs[0]
        subset_cols = self.config.get("subset_columns", ds.columns)
        sub_indices = [ds.columns.index(c) for c in subset_cols if c in ds.columns]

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

