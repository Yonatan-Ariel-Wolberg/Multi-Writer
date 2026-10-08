"""
Unit Tests for Figures & Tables Asset Shelf Sidebar Dock.
Verifies persistent asset registry, pinning from Data Studio,
and 1-click code generation for LaTeX, Markdown, and Word.
Designed with headless-safe mock harnesses to run cleanly across
Windows, macOS, and Linux CI runners without WindowServer/X11 dependencies.
"""

import os
import shutil
import tempfile
import unittest

from multi_writer.core.project import MultiWriterProject
from multi_writer.data_studio.asset_shelf import ShelfAsset, ShelfAssetManager, FigureTableAssetShelfDock
from multi_writer.data_studio.data_viewer_widget import DataStudioWidget
from multi_writer.data_studio.dataset import TabularDataset


class MockSignal:
    def __init__(self):
        self._slots = []

    def connect(self, slot):
        self._slots.append(slot)

    def emit(self, *args, **kwargs):
        for slot in list(self._slots):
            slot(*args, **kwargs)


class MockShelfDock:
    """Headless harness testing FigureTableAssetShelfDock logic and signals."""
    def __init__(self):
        self.project_path = None
        self.assets = []
        self.insert_latex_requested = MockSignal()
        self.insert_markdown_requested = MockSignal()
        self.insert_docx_requested = MockSignal()

    def load_project(self, project):
        FigureTableAssetShelfDock.load_project(self, project)

    def add_asset(self, asset):
        FigureTableAssetShelfDock.add_asset(self, asset)

    def remove_asset(self, asset_id):
        FigureTableAssetShelfDock.remove_asset(self, asset_id)

    def _refresh_cards(self):
        pass

    def _insert_to_latex(self, asset):
        FigureTableAssetShelfDock._insert_to_latex(self, asset)

    def _insert_to_markdown(self, asset):
        FigureTableAssetShelfDock._insert_to_markdown(self, asset)

    def _insert_to_docx(self, asset):
        FigureTableAssetShelfDock._insert_to_docx(self, asset)


class MockDataStudioWidget:
    """Headless harness testing DataStudioWidget pinning logic and signals."""
    def __init__(self):
        self.dataset = None
        self.project = None
        self.project_path = None
        self._last_rendered_svg = ""
        self.pin_to_shelf_requested = MockSignal()

        class _MockControl:
            def text(self): return "Benchmarking Results"
            def currentText(self): return "Bar Chart"

        self.txt_title = _MockControl()
        self.cb_chart_type = _MockControl()

    def set_project(self, project):
        self.project = project
        self.project_path = getattr(project, "root_dir", None)

    def load_dataset(self, dataset):
        self.dataset = dataset

    def _on_pin_table_to_shelf(self):
        DataStudioWidget._on_pin_table_to_shelf(self)

    def _on_pin_plot_to_shelf(self):
        DataStudioWidget._on_pin_plot_to_shelf(self)

    def isVisible(self):
        return False


class TestAssetShelf(unittest.TestCase):

    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="mw_shelf_test_")
        self.project = MultiWriterProject(self.test_dir)
        self.project.initialize_new(title="Research Paper", template="academic")

    def tearDown(self):
        if os.path.exists(self.test_dir):
            shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_shelf_asset_serialization(self):
        """Tests that ShelfAsset serializes to dict and deserializes cleanly."""
        asset = ShelfAsset(
            id="plot_001",
            title="Model Convergence Benchmark",
            caption="Training Loss vs Epochs",
            label="fig:convergence",
            asset_type="figure_svg",
            file_path="figures/convergence.svg",
            content="<svg></svg>"
        )

        d = asset.to_dict()
        self.assertEqual(d["id"], "plot_001")
        self.assertEqual(d["title"], "Model Convergence Benchmark")
        self.assertEqual(d["label"], "fig:convergence")

        restored = ShelfAsset.from_dict(d)
        self.assertEqual(restored.id, asset.id)
        self.assertEqual(restored.file_path, asset.file_path)
        self.assertEqual(restored.caption, asset.caption)

    def test_asset_shelf_persistence(self):
        """Verifies saving and loading assets to project figures/assets_shelf.json."""
        asset1 = ShelfAsset(
            id="plot_1",
            title="Figure 1",
            caption="Cap 1",
            label="fig:1",
            asset_type="figure_svg",
            file_path="figures/fig1.svg",
            content=""
        )
        asset2 = ShelfAsset(
            id="tab_1",
            title="Table 1",
            caption="Cap 2",
            label="tab:1",
            asset_type="table_latex",
            file_path="",
            content="\\begin{tabular}{cc} A & B \\end{tabular}"
        )

        ShelfAssetManager.save_assets(self.test_dir, [asset1, asset2])
        loaded = ShelfAssetManager.load_assets(self.test_dir)

        self.assertEqual(len(loaded), 2)
        self.assertEqual(loaded[0].id, "plot_1")
        self.assertEqual(loaded[1].id, "tab_1")

    def test_dock_widget_asset_operations(self):
        """Verifies FigureTableAssetShelfDock adding, removing, and inserting code."""
        dock = MockShelfDock()
        dock.load_project(self.project)

        asset = ShelfAsset(
            id="pacing_arc",
            title="Dramatic Tension Arc",
            caption="Narrative pacing across 12 scenes",
            label="fig:pacing_arc",
            asset_type="figure_svg",
            file_path="figures/pacing.svg",
            content="<svg></svg>"
        )
        dock.add_asset(asset)
        self.assertEqual(len(dock.assets), 1)

        # Verify LaTeX insertion code
        received_latex = []
        dock.insert_latex_requested.connect(lambda s: received_latex.append(s))
        dock._insert_to_latex(asset)
        self.assertTrue(len(received_latex) > 0)
        self.assertIn("\\begin{figure}", received_latex[0])
        self.assertIn("figures/pacing.svg", received_latex[0])
        self.assertIn("\\label{fig:pacing_arc}", received_latex[0])

        # Verify Markdown insertion code
        received_md = []
        dock.insert_markdown_requested.connect(lambda s: received_md.append(s))
        dock._insert_to_markdown(asset)
        self.assertTrue(len(received_md) > 0)
        self.assertIn("![Narrative pacing across 12 scenes](figures/pacing.svg)", received_md[0])

        # Verify Word insertion code
        received_docx = []
        dock.insert_docx_requested.connect(lambda s: received_docx.append(s))
        dock._insert_to_docx(asset)
        self.assertTrue(len(received_docx) > 0)
        self.assertIn("[FIGURE: Dramatic Tension Arc (figures/pacing.svg)]", received_docx[0])

        # Remove asset
        dock.remove_asset("pacing_arc")
        self.assertEqual(len(dock.assets), 0)

    def test_datastudio_pinning_to_shelf(self):
        """Verifies that DataStudioWidget can pin tables and plots directly to shelf."""
        ds_widget = MockDataStudioWidget()
        ds_widget.set_project(self.project)

        sample_ds = TabularDataset(
            name="Benchmarking Results",
            columns=["Model", "Accuracy", "Latency"],
            rows=[["Transformer-XL", 94.2, 12.5], ["Mamba", 93.8, 4.1]]
        )
        ds_widget.load_dataset(sample_ds)

        dock = MockShelfDock()
        dock.load_project(self.project)

        # Wire signal
        ds_widget.pin_to_shelf_requested.connect(dock.add_asset)

        # Pin table
        ds_widget._on_pin_table_to_shelf()
        self.assertEqual(len(dock.assets), 1)
        self.assertIn("Benchmarking Results", dock.assets[0].title)
        self.assertTrue(dock.assets[0].asset_type.startswith("table"))

        # Pin plot
        ds_widget._last_rendered_svg = "<svg>Plot</svg>"
        ds_widget._on_pin_plot_to_shelf()
        self.assertEqual(len(dock.assets), 2)
        self.assertTrue(dock.assets[0].asset_type.startswith("figure"))


if __name__ == "__main__":
    unittest.main()
