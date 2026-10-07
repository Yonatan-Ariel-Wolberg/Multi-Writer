"""
Multi-Writer Data Studio.
Offline Excel/TSV/CSV dataset viewer, editor integration, and Tableau-style visual analytics.
"""

from .dataset import TabularDataset, TabularDataLoader, ColumnMetadata
from .table_exporter import TableExporter
from .plotter import TableauPlotterEngine, PlotConfig

__all__ = [
    "TabularDataset",
    "TabularDataLoader",
    "ColumnMetadata",
    "TableExporter",
    "TableauPlotterEngine",
    "PlotConfig",
]
