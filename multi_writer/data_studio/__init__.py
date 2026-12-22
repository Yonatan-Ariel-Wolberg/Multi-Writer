"""
Multi-Writer — Data Studio Package Root & Lazy Public API
======================================================================
Module:       multi_writer.data_studio
Layer:        Data Studio
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (submodules loaded lazily via PEP 562)

Purpose:
    Public entry point for the offline Data Studio and statistical/mathematical
    programming subsystem (Excel/TSV/CSV dataset viewer, editor integration,
    Tableau-style visual analytics, multi-sheet Calc workbooks, reactive
    dashboards, KNIME-style DAG pipelines, and R/Stata/Statistica/Excel engines).
    Eagerly exposes only the lightweight tabular core while deferring heavy
    analytical, visualization, and Qt GUI modules until first attribute access.

Key Invariants & Design Notes:
    - PEP 562 module-level ``__getattr__`` / ``__dir__`` cache each resolved
      symbol into ``globals()`` on first access, keeping cold imports free of
      Qt, Plotly, SciPy, or NumPy overhead.
    - ``__all__`` stays synchronized with ``_LAZY_EXPORTS`` plus the three
      eagerly imported ``dataset`` primitives so wildcard imports and IDE
      completion remain accurate.

Deprecation & Production Analytics Notice:
    The pure-Python analytical, spreadsheet, and visual-pipeline modules in this package
    (``calc_workbook``, ``knime_pipeline``, ``dashboard_engine``, ``plotly_engine``,
    ``math_prog``, and ``stat_engine``) are retained for lightweight offline use and
    backward compatibility with existing APIs. For large-scale, reproducible, or
    publication-critical production analytics, prefer industry-standard open-source
    tooling such as DuckDB / Polars (tabular SQL & Arrow), SciPy / statsmodels
    (statistics & optimization), Matplotlib / Vega-Lite (publication vector plots),
    and Quarto / Jupyter (reproducible literate notebooks).
"""

import importlib
from typing import Dict, List, Tuple

# Keep lightweight pure-Python tabular core eagerly imported (zero plotly/scipy/numpy/Qt overhead)
from .dataset import TabularDataset, TabularDataLoader, ColumnMetadata

# PEP 562 lazy-loaded heavy analytical, visualization, and GUI exports:
# mapping public symbol -> (relative submodule, attribute) keeps package startup
# fast and avoids pulling in Qt or numerical submodules when only dataset I/O is needed.
_LAZY_EXPORTS: Dict[str, Tuple[str, str]] = {
    "TableExporter": (".table_exporter", "TableExporter"),
    "TableauPlotterEngine": (".plotter", "TableauPlotterEngine"),
    "PlotConfig": (".plotter", "PlotConfig"),
    "StoryAnalyticsExtractor": (".story_analytics", "StoryAnalyticsExtractor"),
    "ShelfAsset": (".asset_shelf", "ShelfAsset"),
    "ShelfAssetManager": (".asset_shelf", "ShelfAssetManager"),
    "FigureTableAssetShelfDock": (".asset_shelf", "FigureTableAssetShelfDock"),
    "MatrixEngine": (".math_prog", "MatrixEngine"),
    "SimplexLPSolver": (".math_prog", "SimplexLPSolver"),
    "OptimizeEngine": (".math_prog", "OptimizeEngine"),
    "RLibrary": (".stat_engine", "RLibrary"),
    "StataEngine": (".stat_engine", "StataEngine"),
    "StatisticaEngine": (".stat_engine", "StatisticaEngine"),
    "ExcelEngine": (".stat_engine", "ExcelEngine"),
    "StatDistributions": (".stat_engine", "StatDistributions"),
    "CalcWorkbook": (".calc_workbook", "CalcWorkbook"),
    "CalcSheet": (".calc_workbook", "CalcSheet"),
    "CalcCell": (".calc_workbook", "CalcCell"),
    "ReactiveDashboard": (".dashboard_engine", "ReactiveDashboard"),
    "KpiCard": (".dashboard_engine", "KpiCard"),
    "ControlSlice": (".dashboard_engine", "ControlSlice"),
    "PlotlyEngine": (".plotly_engine", "PlotlyEngine"),
    "KnimePipeline": (".knime_pipeline", "KnimePipeline"),
    "PipelineNode": (".knime_pipeline", "PipelineNode"),
    "CSVReaderNode": (".knime_pipeline", "CSVReaderNode"),
    "RowFilterNode": (".knime_pipeline", "RowFilterNode"),
    "ColumnFilterNode": (".knime_pipeline", "ColumnFilterNode"),
    "MathFormulaNode": (".knime_pipeline", "MathFormulaNode"),
    "NormalizerNode": (".knime_pipeline", "NormalizerNode"),
    "GroupByAggregatorNode": (".knime_pipeline", "GroupByAggregatorNode"),
    "JoinerNode": (".knime_pipeline", "JoinerNode"),
    "MissingValueHandlerNode": (".knime_pipeline", "MissingValueHandlerNode"),
    "DuplicateRemoverNode": (".knime_pipeline", "DuplicateRemoverNode"),
    "StringManipulatorNode": (".knime_pipeline", "StringManipulatorNode"),
    "LinearRegressionNode": (".knime_pipeline", "LinearRegressionNode"),
}

__all__ = [
    "TabularDataset",
    "TabularDataLoader",
    "ColumnMetadata",
    "TableExporter",
    "TableauPlotterEngine",
    "PlotConfig",
    "StoryAnalyticsExtractor",
    "ShelfAsset",
    "ShelfAssetManager",
    "FigureTableAssetShelfDock",
    "MatrixEngine",
    "SimplexLPSolver",
    "OptimizeEngine",
    "RLibrary",
    "StataEngine",
    "StatisticaEngine",
    "ExcelEngine",
    "StatDistributions",
    "CalcWorkbook",
    "CalcSheet",
    "CalcCell",
    "ReactiveDashboard",
    "KpiCard",
    "ControlSlice",
    "PlotlyEngine",
    "KnimePipeline",
    "PipelineNode",
    "CSVReaderNode",
    "RowFilterNode",
    "ColumnFilterNode",
    "MathFormulaNode",
    "NormalizerNode",
    "GroupByAggregatorNode",
    "JoinerNode",
    "MissingValueHandlerNode",
    "DuplicateRemoverNode",
    "StringManipulatorNode",
    "LinearRegressionNode",
]


def __getattr__(name: str):
    spec = _LAZY_EXPORTS.get(name)
    if spec is not None:
        mod_rel, attr_name = spec
        mod = importlib.import_module(mod_rel, __name__)
        val = getattr(mod, attr_name)
        # Cache into module globals so subsequent attribute accesses bypass __getattr__.
        globals()[name] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> List[str]:
    # Union globals with __all__ so introspection/autocomplete sees lazy symbols pre-import.
    return sorted(set(globals().keys()) | set(__all__))
