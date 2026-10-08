"""
Multi-Writer Data Studio & Advanced Statistical / Mathematical Programming Studio.
Offline Excel/TSV/CSV dataset viewer, editor integration, Tableau-style visual analytics,
and complete R, Excel, Tableau, Stata, and Statistica capabilities with mathematical programming.
"""

from .dataset import TabularDataset, TabularDataLoader, ColumnMetadata
from .table_exporter import TableExporter
from .plotter import TableauPlotterEngine, PlotConfig
from .story_analytics import StoryAnalyticsExtractor
from .asset_shelf import ShelfAsset, ShelfAssetManager, FigureTableAssetShelfDock
from .math_prog import MatrixEngine, SimplexLPSolver, OptimizeEngine
from .stat_engine import RLibrary, StataEngine, StatisticaEngine, ExcelEngine, StatDistributions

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
]
