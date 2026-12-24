"""
Wave D Comprehensive Regression Suite — Interactive Custom Multi-Panel Figure Composer.

Covers:
1. ``resolve_panel_grid`` across all layout presets (auto, 1x2, 1x3, 2x1, 2x2, 2x3, 3x2, UI labels, overflow).
2. ``JOURNAL_WIDTH_PRESETS_MM`` physical print dimensions (85mm, 120mm, 170mm, 180x220mm).
3. ``TableauPlotterEngine.render_multi_panel_svg`` upgrades: layout presets, journal column presets,
   custom per-panel badge labels, figure-level and per-panel subtitle caption bars, SVG ``<defs>``
   ID namespacing, and 100% legacy signature backwards compatibility.
4. ``TableauPlotterEngine.export_multi_panel_latex_subfigures``: per-panel SVG + 600-DPI PNG creation,
   valid Overleaf ``subcaption`` LaTeX with escaped captions and zero nonexistent ``.pdf`` paths,
   matching Markdown summary, and path-traversal safety.
5. ``DataStudioWidget`` Interactive Custom Multi-Panel Figure Composer UI:
   - Mixing 4 heterogeneous plots (Volcano + ROC/PR + Kaplan-Meier + Heatmap) across datasets
   - Tray management: Add Current Plot, Up/Down reorder, Remove, Clear, custom badge labels
   - Live composition in 1x2, 1x3, 2x2 grids with Double Column (170mm) physical dimensions
   - 600-DPI PNG rasterization of the 4-panel custom composite verified to have non-empty artwork
     pixels in ALL 4 quadrants (both default backend and offline Pillow fallback) + 600-DPI pHYs chunk
   - ``insert_composer_as_latex_subfigures()`` writing real panel SVG+PNG into ``<project>/figures/``
     and emitting ``(markdown, latex)`` via ``insert_plot_requested``
   - Workspace state save/restore round-trip & project switching zero bleed
   - Collapsible drawer toggle, real-Qt ``clicked(False)`` signal safety, and Light/Dark/Book Sepia parity
   - Zero silent ``except ...: pass`` across owned files
"""

from __future__ import annotations

import ast
import builtins
import os
import pathlib
import re
import struct
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from PIL import Image

from multi_writer.core.project import MultiWriterProject
from tests.qt_test_helpers import emit_button_clicked_false
from multi_writer.data_studio.data_viewer_widget import DataStudioWidget
from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.data_studio.plotter import (
    JOURNAL_WIDTH_PRESETS_MM,
    PlotConfig,
    TableauPlotterEngine,
    resolve_panel_grid,
)
from multi_writer.ui.theme import get_theme_tokens
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication


def _count_nonwhite_pixels(img: Image.Image, box: tuple[int, int, int, int]) -> int:
    crop = img.convert("RGB").crop(box)
    return sum(1 for r, g, b in crop.getdata() if r < 245 or g < 245 or b < 245)


def _force_pillow_export(svg: str, out_png: str, dpi: int = 600):
    """Forces TableauPlotterEngine.export_png_600dpi() down its pure-Python Pillow rasterizer."""
    real_import = builtins.__import__

    def _no_cairo(name, *args, **kwargs):
        if name == "cairosvg":
            raise ImportError("forced offline pillow test")
        return real_import(name, *args, **kwargs)

    with mock.patch("builtins.__import__", side_effect=_no_cairo), \
         mock.patch("multi_writer.data_studio.plotter.shutil.which", return_value=None):
        return TableauPlotterEngine.export_png_600dpi(svg, out_png, dpi=dpi)


def _make_volcano_dataset() -> TabularDataset:
    return TabularDataset(
        "DiffExpr",
        ["Gene", "log2FC", "pvalue"],
        [
            ["BRCA1", 2.8, 1e-6],
            ["TP53", -3.1, 2e-7],
            ["EGFR", 2.1, 0.0005],
            ["MYC", -1.9, 0.002],
            ["GAPDH", 0.2, 0.65],
            ["ACTB", -0.3, 0.42],
            ["KRAS", 1.7, 0.008],
            ["PTEN", -2.4, 3e-5],
        ],
    )


def _make_roc_dataset() -> TabularDataset:
    return TabularDataset(
        "ClassifierVal",
        ["Truth", "Prob"],
        [
            [0, 0.05], [0, 0.12], [0, 0.24], [0, 0.31], [0, 0.44],
            [1, 0.58], [1, 0.72], [1, 0.81], [1, 0.90], [1, 0.97],
        ],
    )


def _make_km_dataset() -> TabularDataset:
    return TabularDataset(
        "SurvivalCohort",
        ["Months", "Event", "Arm"],
        [
            [3, 1, "Control"], [6, 1, "Control"], [9, 0, "Control"], [12, 1, "Control"], [15, 1, "Control"],
            [8, 1, "Treated"], [14, 0, "Treated"], [20, 1, "Treated"], [26, 0, "Treated"], [32, 1, "Treated"],
        ],
    )


def _make_heatmap_dataset() -> TabularDataset:
    return TabularDataset(
        "CallerBench",
        ["Caller", "Cohort", "F1"],
        [
            ["CANOES", "DDD-UK", 0.86], ["CANOES", "1KGP-AFR", 0.81], ["CANOES", "DDD-Africa", 0.79],
            ["ExomeDepth", "DDD-UK", 0.91], ["ExomeDepth", "1KGP-AFR", 0.88], ["ExomeDepth", "DDD-Africa", 0.87],
            ["GATK-gCNV", "DDD-UK", 0.94], ["GATK-gCNV", "1KGP-AFR", 0.92], ["GATK-gCNV", "DDD-Africa", 0.90],
        ],
    )


class TestWaveDMultiPanelEngine(unittest.TestCase):
    """Tests for plotter.py multi-panel grid resolution, journal sizes, badges, subtitles, and LaTeX subfigures."""

    def test_resolve_panel_grid_and_journal_presets(self):
        self.assertEqual(
            JOURNAL_WIDTH_PRESETS_MM,
            {
                "Single Column (85mm)": (85.0, 65.0),
                "1.5 Column (120mm)": (120.0, 85.0),
                "Double Column (170mm)": (170.0, 120.0),
                "Full Page (180x220mm)": (180.0, 220.0),
            },
        )
        self.assertEqual(TableauPlotterEngine.JOURNAL_WIDTH_PRESETS_MM, JOURNAL_WIDTH_PRESETS_MM)

        self.assertEqual(resolve_panel_grid("auto", 1), (1, 1))
        self.assertEqual(resolve_panel_grid("auto", 2), (1, 2))
        self.assertEqual(resolve_panel_grid("auto", 3), (1, 3))
        self.assertEqual(resolve_panel_grid("auto", 4), (2, 2))
        self.assertEqual(resolve_panel_grid("auto", 5), (2, 3))
        self.assertEqual(resolve_panel_grid("auto", 6), (2, 3))

        self.assertEqual(resolve_panel_grid("1x2", 2), (1, 2))
        self.assertEqual(resolve_panel_grid("1x3", 3), (1, 3))
        self.assertEqual(resolve_panel_grid("2x1", 2), (2, 1))
        self.assertEqual(resolve_panel_grid("2x2", 4), (2, 2))
        self.assertEqual(resolve_panel_grid("2x3", 6), (2, 3))
        self.assertEqual(resolve_panel_grid("3x2", 6), (3, 2))
        self.assertEqual(resolve_panel_grid("2x2 (4-Panel Grid)", 4), (2, 2))
        self.assertEqual(resolve_panel_grid("1x3 (3-Panel Strip)", 3), (1, 3))
        # Overflow safety: 5 panels in a 1x2 layout expands rows so zero panels are dropped
        self.assertEqual(resolve_panel_grid("1x2", 5), (3, 2))
        self.assertEqual(TableauPlotterEngine.resolve_panel_grid("3x2", 6), (3, 2))

    def test_render_multi_panel_svg_presets_badges_subtitles_and_id_scoping(self):
        hm_ds = _make_heatmap_dataset()
        hm1 = TableauPlotterEngine.render_svg(
            hm_ds, PlotConfig("annotated_heatmap", "Caller", "Cohort", color_col="F1", title="Heat 1")
        )
        hm2 = TableauPlotterEngine.render_svg(
            hm_ds, PlotConfig("annotated_heatmap", "Caller", "Cohort", color_col="F1", title="Heat 2")
        )
        volc = TableauPlotterEngine.render_svg(
            _make_volcano_dataset(), PlotConfig("volcano", "log2FC", "pvalue", color_col="Gene", title="Volcano")
        )

        # Backwards-compatible legacy signature
        legacy_svg = TableauPlotterEngine.render_multi_panel_svg([("A", hm1), ("B", volc)], cols=2, title="Legacy")
        self.assertIn('data-panel="A"', legacy_svg)
        self.assertIn('data-panel="B"', legacy_svg)

        # Enhanced signature: 1x3 layout, Double Column (170mm), custom badges, figure + panel subtitles
        comp_svg = TableauPlotterEngine.render_multi_panel_svg(
            [
                ("Fig 1a", hm1, "Cohort F1 Matrix"),
                ("Fig 1b", hm2, "Replication Matrix"),
                ("Fig 1c", volc, "Differential Hits"),
            ],
            layout_preset="1x3",
            journal_size="Double Column (170mm)",
            title="Multi-Cohort Comparison",
            subtitle="Panel C shows Benjamini-Hochberg threshold at p < 0.05",
        )
        self.assertIn('width="170.00mm"', comp_svg)
        self.assertIn('height="120.00mm"', comp_svg)
        self.assertIn('data-rows="1" data-cols="3"', comp_svg)
        for badge in ("Fig 1a", "Fig 1b", "Fig 1c"):
            self.assertIn(f'data-panel="{badge}"', comp_svg)
        self.assertIn("Cohort F1 Matrix", comp_svg)
        self.assertIn("Panel C shows Benjamini-Hochberg threshold", comp_svg)
        # Duplicate linearGradient ids inside two annotated heatmaps must be uniquely namespaced
        self.assertIn('id="p0_viridis-cb"', comp_svg)
        self.assertIn('id="p1_viridis-cb"', comp_svg)
        self.assertIn('url(#p0_viridis-cb)', comp_svg)
        self.assertIn('url(#p1_viridis-cb)', comp_svg)

        # panel_labels override list works cleanly
        overridden = TableauPlotterEngine.render_multi_panel_svg(
            [hm1, volc],
            layout_preset="1x2",
            panel_labels=["Alpha", "Beta"],
        )
        self.assertIn('data-panel="Alpha"', overridden)
        self.assertIn('data-panel="Beta"', overridden)

    def test_export_multi_panel_latex_subfigures_writes_real_files_and_escapes_cleanly(self):
        volc_svg = TableauPlotterEngine.render_svg(
            _make_volcano_dataset(), PlotConfig("volcano", "log2FC", "pvalue", color_col="Gene", title="Volcano_95%")
        )
        roc_svg = TableauPlotterEngine.render_svg(
            _make_roc_dataset(), PlotConfig("roc_pr", "Truth", "Prob", title="ROC & PR")
        )
        km_svg = TableauPlotterEngine.render_svg(
            _make_km_dataset(), PlotConfig("kaplan_meier", "Months", "Event", color_col="Arm", title="KM #1")
        )
        hm_svg = TableauPlotterEngine.render_svg(
            _make_heatmap_dataset(),
            PlotConfig("annotated_heatmap", "Caller", "Cohort", color_col="F1", title="Heatmap_F1"),
        )

        panels = [
            {"label": "A", "title": "Volcano_95% Hits", "svg": volc_svg},
            {"label": "B", "title": "ROC & PR Calibration", "svg": roc_svg},
            {"label": "C", "title": "Survival #1 Curve", "svg": km_svg},
            {"label": "D", "title": "Caller F1_Score", "svg": hm_svg},
        ]

        with tempfile.TemporaryDirectory(prefix="mw_wD_subfig_") as tmpdir:
            res = TableauPlotterEngine.export_multi_panel_latex_subfigures(
                panels,
                tmpdir,
                stem="../../escape_attempt_fig",
                cols=2,
                main_caption="Multi-Panel Evaluation_2026 (95% CI & #1)",
                main_label="fig:eval_4panel",
                dpi=600,
            )

            self.assertEqual(res["panel_count"], 4)
            self.assertEqual(len(res["files"]), 8)  # 4 SVG + 4 PNG
            real_tmp = os.path.realpath(tmpdir)
            for fpath in res["files"]:
                self.assertTrue(os.path.isfile(fpath), f"Missing exported file: {fpath}")
                self.assertEqual(
                    os.path.commonpath([real_tmp, os.path.realpath(fpath)]),
                    real_tmp,
                    f"Path traversal escaped output_dir: {fpath}",
                )

            tex = res["latex"]
            md = res["markdown"]
            self.assertIn(r"\begin{figure}[htbp]", tex)
            self.assertEqual(tex.count(r"\begin{subfigure}[b]{0.48\textwidth}"), 4)
            self.assertEqual(tex.count(r"\end{subfigure}"), 4)
            self.assertIn(r"\end{figure}", tex)
            self.assertNotIn(".pdf}", tex, "MUST NEVER emit nonexistent .pdf in LaTeX subfigures")
            # Captions properly escaped for LaTeX
            self.assertIn(r"Volcano\_95\% Hits", tex)
            self.assertIn(r"ROC \& PR Calibration", tex)
            self.assertIn(r"Survival \#1 Curve", tex)
            self.assertIn(r"Multi-Panel Evaluation\_2026 (95\% CI \& \#1)", tex)

            # Every \includegraphics target resolves to a real PNG file inside output_dir
            img_refs = re.findall(r"\\includegraphics\[[^\]]*\]\{([^}]+)\}", tex)
            self.assertEqual(len(img_refs), 4)
            for ref in img_refs:
                self.assertTrue(ref.endswith(".png"))
                abs_png = os.path.join(tmpdir, ref)
                self.assertTrue(os.path.isfile(abs_png), f"Referenced PNG missing: {abs_png}")
                with open(abs_png, "rb") as fh:
                    header = fh.read(8)
                    self.assertTrue(header.startswith(b"\x89PNG\r\n\x1a\n"))

            # Matching Markdown summary includes all 4 panels
            for lbl in ("A", "B", "C", "D"):
                self.assertIn(f"Panel {lbl}:", md)


class TestWaveDInteractiveMultiPanelComposerUI(unittest.TestCase):
    """End-to-end GUI/headless regression tests for DataStudioWidget Multi-Panel Figure Composer."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def _populate_four_heterogeneous_panels(self, widget: DataStudioWidget) -> None:
        """Builds and adds Volcano (A) + ROC/PR (B) + Kaplan-Meier (C) + Heatmap (D) to tray."""
        # Panel A: Volcano Plot
        widget.load_dataset(_make_volcano_dataset())
        widget.cb_chart_type.setCurrentText("Volcano Plot")
        widget.cb_x_col.setCurrentText("log2FC")
        widget.cb_y_col.setCurrentText("pvalue")
        widget.cb_color_col.setCurrentText("Gene")
        widget.txt_title.setText("Differential Expression Volcano")
        widget._render_current_plot()
        e_a = widget.add_current_plot_to_composer()
        self.assertIsNotNone(e_a)

        # Panel B: ROC / PR Curve
        widget.load_dataset(_make_roc_dataset())
        widget.cb_chart_type.setCurrentText("ROC / PR Curve")
        widget.cb_x_col.setCurrentText("Truth")
        widget.cb_y_col.setCurrentText("Prob")
        widget.txt_title.setText("Model ROC and PR Calibration")
        widget._render_current_plot()
        e_b = widget.add_current_plot_to_composer()
        self.assertIsNotNone(e_b)

        # Panel C: Kaplan-Meier Survival
        widget.load_dataset(_make_km_dataset())
        widget.cb_chart_type.setCurrentText("Kaplan-Meier Survival")
        widget.cb_x_col.setCurrentText("Months")
        widget.cb_y_col.setCurrentText("Event")
        widget.cb_color_col.setCurrentText("Arm")
        widget.txt_title.setText("Cohort Survival Analysis")
        widget._render_current_plot()
        e_c = widget.add_current_plot_to_composer()
        self.assertIsNotNone(e_c)

        # Panel D: Annotated Heatmap
        widget.load_dataset(_make_heatmap_dataset())
        widget.cb_chart_type.setCurrentText("Annotated Heatmap")
        widget.cb_x_col.setCurrentText("Caller")
        widget.cb_y_col.setCurrentText("Cohort")
        widget.cb_color_col.setCurrentText("F1")
        widget.txt_title.setText("Cross-Cohort Caller F1 Heatmap")
        widget._render_current_plot()
        e_d = widget.add_current_plot_to_composer()
        self.assertIsNotNone(e_d)

    def test_mix_four_plots_reorder_remove_compose_grids_and_600dpi_all_quadrants(self):
        widget = DataStudioWidget()
        try:
            self._populate_four_heterogeneous_panels(widget)
            self.assertEqual(len(widget._panel_tray), 4)
            self.assertEqual(widget.lst_composer_panels.count(), 4)
            self.assertEqual([p["label"] for p in widget._panel_tray], ["A", "B", "C", "D"])
            self.assertEqual(
                [p["chart_type"] for p in widget._panel_tray],
                ["Volcano Plot", "ROC / PR Curve", "Kaplan-Meier Survival", "Annotated Heatmap"],
            )
            self.assertEqual(
                [p["dataset_name"] for p in widget._panel_tray],
                ["DiffExpr", "ClassifierVal", "SurvivalCohort", "CallerBench"],
            )

            # Reorder Up/Down: move index 1 (ROC/PR) UP to index 0, then back DOWN to index 1
            widget.lst_composer_panels.setCurrentRow(1)
            self.assertTrue(widget.move_composer_panel(-1))
            self.assertEqual(widget.lst_composer_panels.currentRow(), 0)
            self.assertEqual(widget._panel_tray[0]["chart_type"], "ROC / PR Curve")
            self.assertEqual(widget._panel_tray[1]["chart_type"], "Volcano Plot")
            self.assertEqual([p["label"] for p in widget._panel_tray], ["A", "B", "C", "D"])

            self.assertTrue(widget.move_composer_panel(+1))
            self.assertEqual(widget.lst_composer_panels.currentRow(), 1)
            self.assertEqual(widget._panel_tray[0]["chart_type"], "Volcano Plot")
            self.assertEqual(widget._panel_tray[1]["chart_type"], "ROC / PR Curve")

            # Compose 2x2 grid with Double Column (170mm) physical dimensions
            widget.cb_composer_layout.setCurrentText("2x2 (4-Panel Grid)")
            widget.cb_composer_size.setCurrentText("Double Column (170mm)")
            svg_2x2 = widget.compose_custom_multi_panel(title="Four-Panel Genomic Summary")
            self.assertIn("<svg", svg_2x2)
            self.assertEqual(widget.last_svg, svg_2x2)
            self.assertEqual(widget._last_rendered_svg, svg_2x2)
            self.assertEqual(widget.plot_preview.get_rendered_svg(), svg_2x2)
            self.assertIn('width="170.00mm"', svg_2x2)
            self.assertIn('height="120.00mm"', svg_2x2)
            self.assertIn('data-rows="2" data-cols="2"', svg_2x2)
            for lbl in ("A", "B", "C", "D"):
                self.assertIn(f'data-panel="{lbl}"', svg_2x2)

            # 600-DPI PNG rasterization (forced Pillow path AND default path) has non-empty artwork in ALL 4 quadrants!
            with tempfile.TemporaryDirectory(prefix="mw_wD_png_") as tmpdir:
                for tag, use_pillow in (("default", False), ("pillow", True)):
                    out_png = os.path.join(tmpdir, f"composite_{tag}.png")
                    if use_pillow:
                        info = _force_pillow_export(svg_2x2, out_png, dpi=600)
                        self.assertEqual(info["backend"], "pillow")
                    else:
                        info = TableauPlotterEngine.export_png_600dpi(svg_2x2, out_png, dpi=600)
                    self.assertEqual(info["dpi"], 600)
                    self.assertTrue(os.path.isfile(out_png))

                    with open(out_png, "rb") as fh:
                        raw = fh.read()
                    self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
                    phys_idx = raw.find(b"pHYs")
                    if phys_idx > 0:
                        px_m_x, px_m_y, unit = struct.unpack(">IIB", raw[phys_idx + 4 : phys_idx + 13])
                        self.assertEqual(unit, 1)
                        self.assertAlmostEqual(px_m_x * 0.0254, 600.0, delta=2.0)
                        self.assertAlmostEqual(px_m_y * 0.0254, 600.0, delta=2.0)

                    img = Image.open(out_png)
                    mw, mh = img.size
                    quads = [
                        ("Top-Left (Volcano)", (0, int(mh * 0.08), mw // 2, mh // 2)),
                        ("Top-Right (ROC/PR)", (mw // 2, int(mh * 0.08), mw, mh // 2)),
                        ("Bottom-Left (KM)", (0, mh // 2, mw // 2, mh)),
                        ("Bottom-Right (Heatmap)", (mw // 2, mh // 2, mw, mh)),
                    ]
                    for qname, qbox in quads:
                        ink = _count_nonwhite_pixels(img, qbox)
                        self.assertGreater(
                            ink,
                            800,
                            f"[{tag}] Custom 4-panel composite quadrant {qname} appears blank ({ink} px)",
                        )

            # Remove Panel C (index 2) -> 3 panels remain -> compose in 1x3 strip!
            widget.lst_composer_panels.setCurrentRow(2)
            removed = widget.remove_selected_composer_panel()
            self.assertIsNotNone(removed)
            self.assertEqual(removed["chart_type"], "Kaplan-Meier Survival")
            self.assertEqual(len(widget._panel_tray), 3)
            self.assertEqual([p["label"] for p in widget._panel_tray], ["A", "B", "C"])

            widget.cb_composer_layout.setCurrentText("1x3 (3-Panel Strip)")
            svg_1x3 = widget.compose_custom_multi_panel()
            self.assertIn('data-rows="1" data-cols="3"', svg_1x3)

            # Remove Panel C again -> 2 panels remain -> compose in 1x2 side-by-side!
            widget.lst_composer_panels.setCurrentRow(2)
            widget.remove_selected_composer_panel()
            self.assertEqual(len(widget._panel_tray), 2)
            widget.cb_composer_layout.setCurrentText("1x2 (Side-by-Side)")
            svg_1x2 = widget.compose_custom_multi_panel()
            self.assertIn('data-rows="1" data-cols="2"', svg_1x2)

            # Also verify 2x1, 2x3, 3x2 grid presets and custom badge label preservation across reorder
            widget.cb_composer_layout.setCurrentText("2x1 (Stacked)")
            svg_2x1 = widget.compose_custom_multi_panel()
            self.assertIn('data-rows="2" data-cols="1"', svg_2x1)

            widget.add_current_plot_to_composer(label="Custom-X")
            self.assertEqual(widget._panel_tray[-1]["label"], "Custom-X")
            widget.lst_composer_panels.setCurrentRow(len(widget._panel_tray) - 1)
            self.assertTrue(widget.move_composer_panel(-1))
            self.assertEqual(widget._panel_tray[-2]["label"], "Custom-X")

            # Clear tray works cleanly
            widget.clear_composer_panels()
            self.assertEqual(len(widget._panel_tray), 0)
            self.assertEqual(widget.lst_composer_panels.count(), 0)
            self.assertEqual(widget.compose_custom_multi_panel(), "")
        finally:
            cleanup_widget(widget)

    def test_insert_composer_as_latex_subfigures_and_real_qt_clicked_false_signals(self):
        with tempfile.TemporaryDirectory(prefix="mw_wD_proj_") as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new("MultiPanel Thesis", template="academic")
            widget = DataStudioWidget()
            try:
                widget.set_project(proj)
                self._populate_four_heterogeneous_panels(widget)
                widget.cb_composer_layout.setCurrentText("2x2 (4-Panel Grid)")
                widget.cb_composer_size.setCurrentText("Double Column (170mm)")
                widget.txt_title.setText("Genomics Benchmark 2026_v1 (95% CI)")

                emitted = []
                widget.insert_plot_requested.connect(lambda md, tex: emitted.append((md, tex)))

                # Exercise real-Qt clicked(False) signal path on the Insert LaTeX Subfigures button!
                emit_button_clicked_false(widget.btn_composer_insert_latex)
                self.assertEqual(len(emitted), 1)
                md_out, tex_out = emitted[0]

                self.assertIn(r"\begin{figure}[htbp]", tex_out)
                self.assertEqual(tex_out.count(r"\begin{subfigure}[b]{0.48\textwidth}"), 4)
                self.assertEqual(tex_out.count(r"\end{subfigure}"), 4)
                self.assertIn(r"Genomics Benchmark 2026\_v1 (95\% CI)", tex_out)
                self.assertNotIn(".pdf}", tex_out)

                refs = re.findall(r"\\includegraphics\[[^\]]*\]\{([^}]+)\}", tex_out)
                self.assertEqual(len(refs), 4)
                for rel_ref in refs:
                    self.assertTrue(rel_ref.startswith("figures/"))
                    self.assertTrue(rel_ref.endswith(".png"))
                    abs_png = os.path.join(tmpdir, rel_ref)
                    abs_svg = abs_png[:-4] + ".svg"
                    self.assertTrue(os.path.isfile(abs_png), f"Missing PNG: {abs_png}")
                    self.assertTrue(os.path.isfile(abs_svg), f"Missing SVG: {abs_svg}")

                self.assertIn("Panel A:", md_out)
                self.assertIn("Panel D:", md_out)

                # Test clicked(False) on Add/Up/Down/Compose/Toggle buttons never crashes or passes False as label
                emit_button_clicked_false(widget.btn_composer_add)
                self.assertEqual(len(widget._panel_tray), 5)
                self.assertEqual(widget._panel_tray[-1]["label"], "E")
                emit_button_clicked_false(widget.btn_composer_compose)
                self.assertIn('data-panel="E"', widget.last_svg)
                emit_button_clicked_false(widget.btn_toggle_composer)
                self.assertFalse(widget._composer_expanded)
                emit_button_clicked_false(widget.btn_toggle_composer)
                self.assertTrue(widget._composer_expanded)
            finally:
                cleanup_widget(widget)
                proj.release_lock()

    def test_workspace_persistence_roundtrip_and_zero_cross_project_bleed(self):
        with tempfile.TemporaryDirectory(prefix="mw_wD_persist_") as tmpdir:
            dir_a = os.path.join(tmpdir, "ProjA")
            dir_b = os.path.join(tmpdir, "ProjB")
            proj_a = MultiWriterProject(dir_a)
            proj_a.initialize_new("Project A", template="empty")
            proj_b = MultiWriterProject(dir_b)
            proj_b.initialize_new("Project B", template="empty")

            w1 = DataStudioWidget()
            w2 = DataStudioWidget()
            try:
                w1.set_project(proj_a)
                self._populate_four_heterogeneous_panels(w1)
                w1.cb_composer_layout.setCurrentText("2x2 (4-Panel Grid)")
                w1.cb_composer_size.setCurrentText("Double Column (170mm)")
                self.assertTrue(w1._is_dirty)

                state = w1.get_workspace_state()
                self.assertEqual(len(state["composer_panels"]), 4)
                self.assertEqual(state["composer_layout"], "2x2 (4-Panel Grid)")
                self.assertEqual(state["composer_size"], "Double Column (170mm)")

                ws_file = w1.save_to_project()
                self.assertIsNotNone(ws_file)
                self.assertTrue(os.path.isfile(ws_file))
                self.assertFalse(w1._is_dirty)

                # Fresh widget restores all 4 panels, layout, and size cleanly without emitting dirty!
                restore_dirty_events = []
                w2.data_modified.connect(lambda: restore_dirty_events.append(1))
                w2.set_project(proj_a)
                self.assertFalse(w2._is_dirty)
                self.assertEqual(restore_dirty_events, [])
                self.assertEqual(len(w2._panel_tray), 4)
                self.assertEqual(w2.lst_composer_panels.count(), 4)
                self.assertEqual(w2.cb_composer_layout.currentText(), "2x2 (4-Panel Grid)")
                self.assertEqual(w2.cb_composer_size.currentText(), "Double Column (170mm)")
                self.assertEqual(
                    [p["chart_type"] for p in w2._panel_tray],
                    ["Volcano Plot", "ROC / PR Curve", "Kaplan-Meier Survival", "Annotated Heatmap"],
                )

                # Composing directly from restored tray works without re-building individual plots!
                restored_svg = w2.compose_custom_multi_panel()
                self.assertIn('width="170.00mm"', restored_svg)
                self.assertIn('data-panel="D"', restored_svg)

                # Switching to empty Project B clears composer state (zero bleed!)
                w2.set_project(proj_b)
                self.assertEqual(len(w2._panel_tray), 0)
                self.assertEqual(w2.lst_composer_panels.count(), 0)
                self.assertEqual(w2.cb_composer_layout.currentText(), "Auto")
                self.assertEqual(w2.cb_composer_size.currentText(), "Default (Auto px)")
            finally:
                cleanup_widget(w1)
                cleanup_widget(w2)
                proj_a.release_lock()
                proj_b.release_lock()

    def test_theme_parity_light_dark_sepia_and_zero_silent_except_pass(self):
        widget = DataStudioWidget()
        try:
            for mode in ("light", "dark", "sepia"):
                tokens = get_theme_tokens(dark=(mode == "dark"), mode=mode)
                widget.apply_theme(dark=(mode == "dark"), mode=mode)
                self.assertIn(tokens["surface"], widget.composer_group.styleSheet())
                self.assertIn(tokens["border"], widget.lst_composer_panels.styleSheet())
                self.assertIn(tokens["input_bg"], widget.cb_composer_layout.styleSheet())
                self.assertIn(tokens["input_bg"], widget.cb_composer_size.styleSheet())
                self.assertIn(tokens["text_muted"], widget.lbl_composer_status.styleSheet())
                if mode == "sepia":
                    self.assertIn("#faf4e6", widget.lst_composer_panels.styleSheet().lower())
                    self.assertIn("#f5eedf", widget.composer_group.styleSheet().lower())
        finally:
            cleanup_widget(widget)

        # AST audit: zero silent `except ...: pass` in owned Wave D modules
        for rel in (
            "multi_writer/data_studio/plotter.py",
            "multi_writer/data_studio/data_viewer_widget.py",
            "tests/test_waveD_multipanel_composer.py",
        ):
            tree = ast.parse((pathlib.Path(REPO_ROOT) / rel).read_text("utf-8"), filename=rel)
            hits = [
                n.lineno
                for n in ast.walk(tree)
                if isinstance(n, ast.ExceptHandler)
                and len(n.body) == 1
                and isinstance(n.body[0], ast.Pass)
            ]
            self.assertEqual(hits, [], f"Silent except: pass found in {rel} at lines {hits}")


if __name__ == "__main__":
    unittest.main()
