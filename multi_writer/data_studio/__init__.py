"""
Multi-Writer Data Studio.
Offline Excel/TSV/CSV dataset viewer, editor integration, and Tableau-style visual analytics.
"""

from .dataset import TabularDataset, TabularDataLoader, ColumnMetadata
from .table_exporter import TableExporter
from .plotter import TableauPlotterEngine, PlotConfig
from .story_analytics import StoryAnalyticsExtractor
from .asset_shelf import ShelfAsset, ShelfAssetManager, FigureTableAssetShelfDock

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
]
