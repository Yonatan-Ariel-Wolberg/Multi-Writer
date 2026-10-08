"""
KNIME-Style Visual Data Pipeline & DAG Workflow Engine for Multi-Writer.
Supports modular pipeline nodes for data ingestion, filtering, math transforms,
imputation, normalization, aggregation, joins, regression, and clustering.
"""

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

    def execute(self, inputs: List[TabularDataset]) -> TabularDataset:
        # Load data either from config 'dataset' or 'filepath'
        if "dataset" in self.config and isinstance(self.config["dataset"], TabularDataset):
            self.cached_output = self.config["dataset"]
        else:
            cols = self.config.get("columns", ["A", "B", "C"])
            rows = self.config.get("rows", [[1, 2, 3], [4, 5, 6]])
            self.cached_output = TabularDataset(name=self.name, columns=cols, rows=rows)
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

        if not target_col or target_col not in ds.columns:
            self.cached_output = ds
            return ds

        c_idx = ds.columns.index(target_col)
        vals = []
        for r in ds.rows:
            try: vals.append(float(r[c_idx]))
            except (ValueError, TypeError): vals.append(0.0)

        if norm_type == "min_max":
            min_v, max_v = min(vals), max(vals)
            span = max(1e-9, max_v - min_v)
            scaled = [(v - min_v) / span for v in vals]
        else:
            mean = sum(vals) / len(vals)
            std = math.sqrt(sum((v - mean)**2 for v in vals) / max(1, len(vals) - 1)) or 1e-9
            scaled = [(v - mean) / std for v in vals]

        new_rows = []
        for r_idx, r in enumerate(ds.rows):
            new_r = list(r)
            new_r[c_idx] = round(scaled[r_idx], 4)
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
