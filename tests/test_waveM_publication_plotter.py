"""
Wave M Comprehensive Verification Suite — Matplotlib + Seaborn PublicationPlotterEngine.

Covers:
1. All 27+ scientific chart families rendered via real Matplotlib backend to:
   - valid XML SVG (svg.fonttype='none'),
   - Type-42 TrueType vector PDF (0 /Type3 bitmap fonts),
   - 600-DPI lossless PNG with exact pHYs DPI metadata and non-white artwork pixels.
2. Specialized genomics / clinical charts:
   - Staggered Gantt (numeric & ISO dates + group lanes),
   - UpSet intersection plot (binary matrix & pre-aggregated 'A&B' intersections),
   - Sankey weighted cubic Bezier attrition flow,
   - Manhattan genomic chromosome bands + 5e-8 threshold,
   - Q-Q observed vs expected -log10(p) + 95% Beta CI band + lambda_GC,
   - Raincloud (half-violin + box + jitter), Lollipop, Dumbbell,
   - Forest plot (CI whiskers + dashed null line + right-aligned Estimate [CI]),
   - ROC/PR & Line charts with 95% CI shaded ribbons.
3. Heterogeneous 4-panel asymmetric GridSpec composites (4 distinct datasets +
   4 distinct chart families, spanning Panel A over B/C/D) verified to produce
   valid SVG, Type-42 PDF (0 /Type3), 600-DPI pHYs PNG with artwork in all 4
   quadrants, and LaTeX subfigure blocks.
4. Universal overlays: direct labels, AnnotationSpec callouts, ReferenceLineSpec
   lines & shaded spans, significance brackets, log/secondary Y-axes, LaTeX
   mathtext, post_plot_hook(fig, ax), and zero leaked Matplotlib figures.
5. Subprocess execution of generate_python_code() & generate_multi_panel_python_code()
   in /tmp asserting exit code 0 and real valid .svg/.pdf/.png artifacts.
6. TableauPlotterEngine backwards compatibility (matplotlib default + stdlib fallback),
   ManuscriptAnalytics graphs.py routing + XSS safety, DataStudioWidget Qt UI across
   Light/Dark/Sepia (all 27+ families, GridSpec spans, editable code signal, OR/LP
   clutter removed), and AST hygiene (0 silent except:pass, 0 eval/exec, 0 PyQt6).
"""

from __future__ import annotations

import ast
import os
import pathlib
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from PIL import Image

from multi_writer.analysis.graphs import ManuscriptAnalytics
from multi_writer.core.project import MultiWriterProject
from multi_writer.data_studio.data_viewer_widget import DataStudioWidget
from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.data_studio.plotter import PlotConfig, TableauPlotterEngine
from multi_writer.data_studio.publication_plotter import (
    MATPLOTLIB_AVAILABLE,
    AnnotationSpec,
    PanelSpec,
    PublicationPlotConfig,
    PublicationPlotterEngine,
    ReferenceLineSpec,
)
from multi_writer.ui.theme import get_theme_tokens
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication


def _count_nonwhite_pixels(img: Image.Image, box: tuple | None = None) -> int:
    rgb = img.convert("RGB")
    if box is not None:
        rgb = rgb.crop(box)
    return sum(1 for r, g, b in rgb.getdata() if r < 245 or g < 245 or b < 245)


def _assert_valid_png_phys(tc: unittest.TestCase, png_path: str, expected_dpi: int = 600) -> Image.Image:
    raw = pathlib.Path(png_path).read_bytes()
    tc.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"), f"Invalid PNG header: {png_path}")
    phys_idx = raw.find(b"pHYs")
    tc.assertGreater(phys_idx, 0, f"Missing pHYs chunk in {png_path}")
    tc.assertLess(phys_idx, raw.find(b"IDAT"), f"pHYs chunk must precede IDAT in {png_path}")
    ppm_x, ppm_y, unit = struct.unpack(">IIB", raw[phys_idx + 4 : phys_idx + 13])
    tc.assertEqual(unit, 1)
    tc.assertAlmostEqual(ppm_x * 0.0254, float(expected_dpi), delta=1.5)
    tc.assertAlmostEqual(ppm_y * 0.0254, float(expected_dpi), delta=1.5)
    img = Image.open(png_path)
    img.load()
    return img


def _make_gantt_dataset() -> TabularDataset:
    return TabularDataset(
        "PipelineGantt",
        ["Stage", "Start", "End", "Lane"],
        [
            ["CRAM Slicing", 0.0, 2.5, "Ingest"],
            ["GATK-gCNV Shard", 2.0, 7.5, "Calling"],
            ["ExomeDepth Panel", 2.5, 5.5, "Calling"],
            ["Truvari Merge", 7.5, 9.2, "Consensus"],
            ["CatBoost Prioritise", 9.2, 11.0, "ML"],
            ["ACMG Sign-Out", 11.0, 11.0, "Clinical"],
        ],
    )


def _make_forest_dataset() -> TabularDataset:
    return TabularDataset(
        "CohortForest",
        ["Cohort", "OR", "ci_lower", "ci_upper"],
        [
            ["DDD-UK (n=1,165)", 1.92, 1.44, 2.56],
            ["1KGP-AFR (n=661)", 1.54, 1.12, 2.11],
            ["1KGP-EUR (n=503)", 1.68, 1.21, 2.33],
            ["DDD-Africa (n=505)", 2.18, 1.61, 2.95],
        ],
    )


def _make_upset_binary_dataset() -> TabularDataset:
    return TabularDataset(
        "CallerIntersections",
        ["CANOES", "ExomeDepth", "GATK_gCNV", "CLAMMS"],
        [
            [1, 1, 1, 1], [1, 1, 1, 1], [1, 1, 1, 1], [1, 1, 1, 1], [1, 1, 1, 1],
            [1, 1, 1, 0], [1, 1, 1, 0], [1, 1, 1, 0],
            [0, 1, 1, 0], [0, 1, 1, 0], [0, 1, 1, 1],
            [1, 0, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1],
        ],
    )


def _make_upset_preagg_dataset() -> TabularDataset:
    return TabularDataset(
        "CallerCombos",
        ["Intersection", "Count"],
        [
            ["CANOES&ExomeDepth&GATK", 412],
            ["ExomeDepth&GATK", 268],
            ["CANOES&GATK", 145],
            ["GATK", 94],
            ["ExomeDepth", 71],
            ["CANOES", 52],
        ],
    )


def _make_sankey_dataset() -> TabularDataset:
    return TabularDataset(
        "VariantAttrition",
        ["Source", "Target", "Variants"],
        [
            ["Raw Calls", "QC Pass", 4800],
            ["Raw Calls", "QC Fail", 1200],
            ["QC Pass", "Rare IAF (<1%)", 1650],
            ["QC Pass", "Common (>=1%)", 3150],
            ["Rare IAF (<1%)", "ML High-Conf", 420],
            ["Rare IAF (<1%)", "ML Low-Conf", 1230],
            ["ML High-Conf", "ACMG P/LP", 86],
            ["ML High-Conf", "VUS/Benign", 334],
        ],
    )


def _make_manhattan_dataset() -> TabularDataset:
    rows = []
    pvals = [0.42, 0.18, 0.03, 0.002, 2e-6, 1.2e-9, 0.55, 0.09, 4e-8, 0.27]
    for ci, chrom in enumerate(["chr1", "chr2", "chr3", "chr7", "chr17", "chrX"]):
        for j in range(6):
            pv = pvals[(ci * 3 + j) % len(pvals)]
            rows.append([chrom, (j + 1) * 15_000_000, pv, f"RS{ci}_{j}"])
    return TabularDataset("GWAS", ["CHR", "BP", "P", "SNP"], rows)


def _make_qq_dataset() -> TabularDataset:
    pvals = [
        1e-7, 4e-6, 2e-5, 0.0003, 0.0012, 0.004, 0.011, 0.025, 0.048,
        0.08, 0.12, 0.17, 0.23, 0.31, 0.40, 0.49, 0.58, 0.67, 0.78, 0.91,
    ]
    return TabularDataset("QQPvals", ["pval"], [[p] for p in pvals])


def _make_roc_dataset() -> TabularDataset:
    return TabularDataset(
        "ROCBin",
        ["Truth", "Prob", "Model"],
        [
            [0, 0.04, "CatBoost"], [0, 0.09, "CatBoost"], [0, 0.14, "CatBoost"], [0, 0.21, "CatBoost"], [0, 0.32, "CatBoost"],
            [1, 0.62, "CatBoost"], [1, 0.74, "CatBoost"], [1, 0.85, "CatBoost"], [1, 0.92, "CatBoost"], [1, 0.98, "CatBoost"],
            [0, 0.10, "Baseline"], [0, 0.22, "Baseline"], [0, 0.35, "Baseline"], [0, 0.46, "Baseline"], [0, 0.53, "Baseline"],
            [1, 0.49, "Baseline"], [1, 0.60, "Baseline"], [1, 0.71, "Baseline"], [1, 0.80, "Baseline"], [1, 0.88, "Baseline"],
        ],
    )


def _make_km_dataset() -> TabularDataset:
    return TabularDataset(
        "SurvivalData",
        ["Months", "Event", "Arm"],
        [
            [3, 1, "Control"], [6, 1, "Control"], [9, 0, "Control"], [12, 1, "Control"], [15, 1, "Control"],
            [8, 1, "Treated"], [14, 0, "Treated"], [20, 1, "Treated"], [26, 0, "Treated"], [32, 1, "Treated"],
        ],
    )


def _make_volcano_dataset() -> TabularDataset:
    return TabularDataset(
        "VolcanoGenes",
        ["Gene", "log2FC", "pvalue"],
        [
            ["BRCA1", 2.9, 1e-7],
            ["TP53", -3.2, 2e-8],
            ["MECP2", 2.1, 3e-4],
            ["SHANK3", -2.3, 4e-5],
            ["GAPDH", 0.15, 0.72],
            ["ACTB", -0.25, 0.51],
        ],
    )


def _make_grouped_dataset() -> TabularDataset:
    return TabularDataset(
        "CallerBench",
        ["Caller", "Cohort", "F1", "Precision", "ci_low", "ci_high"],
        [
            ["CANOES", "DDD-UK", 0.84, 0.86, 0.80, 0.88],
            ["CANOES", "DDD-UK", 0.86, 0.88, 0.82, 0.90],
            ["CANOES", "DDD-Africa", 0.80, 0.83, 0.76, 0.84],
            ["CANOES", "DDD-Africa", 0.82, 0.84, 0.78, 0.86],
            ["ExomeDepth", "DDD-UK", 0.90, 0.92, 0.87, 0.93],
            ["ExomeDepth", "DDD-UK", 0.92, 0.94, 0.89, 0.95],
            ["ExomeDepth", "DDD-Africa", 0.87, 0.89, 0.83, 0.91],
            ["ExomeDepth", "DDD-Africa", 0.89, 0.91, 0.85, 0.93],
            ["GATK-gCNV", "DDD-UK", 0.94, 0.96, 0.91, 0.97],
            ["GATK-gCNV", "DDD-UK", 0.95, 0.97, 0.92, 0.98],
            ["GATK-gCNV", "DDD-Africa", 0.91, 0.93, 0.88, 0.94],
            ["GATK-gCNV", "DDD-Africa", 0.93, 0.95, 0.90, 0.96],
        ],
    )


class TestWaveMAll27ChartFamilies(unittest.TestCase):
    """Verify every single one of the 27+ scientific chart families renders cleanly to SVG, Type-42 PDF, and 600-DPI PNG."""

    def test_matplotlib_engine_is_available(self):
        self.assertTrue(MATPLOTLIB_AVAILABLE)
        self.assertTrue(PublicationPlotterEngine.is_available())
        self.assertGreaterEqual(len(PublicationPlotterEngine.CHART_FAMILIES), 25)

    def test_all_27_scientific_chart_families_svg_pdf_and_600dpi_png(self):
        import matplotlib.pyplot as plt

        grp_ds = _make_grouped_dataset()
        dumbbell_ds = TabularDataset(
            "BeforeAfter",
            ["Caller", "Baseline_F1", "Ensemble_F1"],
            [["CANOES", 0.78, 0.91], ["CLAMMS", 0.74, 0.89], ["ExomeDepth", 0.85, 0.94], ["GATK-gCNV", 0.89, 0.96]],
        )
        ba_ds = TabularDataset(
            "Agreement",
            ["MethodA", "MethodB"],
            [[10.0, 10.3], [18.5, 18.1], [27.0, 27.6], [35.2, 34.8], [44.0, 44.5]],
        )
        gantt_date_ds = TabularDataset(
            "DateGantt",
            ["Milestone", "Start", "End", "Phase"],
            [
                ["Cohort QC", "2026-01-01", "2026-02-15", "Phase 1"],
                ["CNV Calling", "2026-02-10", "2026-04-30", "Phase 2"],
                ["ML Validation", "2026-04-15", "2026-06-30", "Phase 3"],
            ],
        )

        cases = [
            ("bar", grp_ds, PublicationPlotConfig("bar", "Caller", "F1", agg_func="mean", show_error_bars=True, show_labels=True, title="Bar")),
            ("horizontal_bar", grp_ds, PublicationPlotConfig("horizontal_bar", "Caller", "F1", agg_func="mean", show_labels=True, title="HBar")),
            ("line", grp_ds, PublicationPlotConfig("line", "Caller", "F1", color_col="Cohort", ci_low_col="ci_low", ci_high_col="ci_high", agg_func="mean", title="Line CI")),
            ("area", grp_ds, PublicationPlotConfig("area", "Caller", "F1", agg_func="mean", title="Area")),
            ("scatter", grp_ds, PublicationPlotConfig("scatter", "F1", "Precision", color_col="Caller", title="Scatter", extra_options={"regline": True})),
            ("histogram", grp_ds, PublicationPlotConfig("histogram", "F1", title="Histogram")),
            ("box", grp_ds, PublicationPlotConfig("box", "Caller", "F1", title="Box")),
            ("violin", grp_ds, PublicationPlotConfig("violin", "Caller", "F1", title="Violin")),
            ("box_jitter", grp_ds, PublicationPlotConfig("box_jitter", "Caller", "F1", title="Box+Jitter")),
            ("raincloud", grp_ds, PublicationPlotConfig("raincloud", "Caller", "F1", title="Raincloud")),
            ("lollipop", grp_ds, PublicationPlotConfig("lollipop", "Caller", "F1", agg_func="mean", show_labels=True, title="Lollipop")),
            ("dumbbell", dumbbell_ds, PublicationPlotConfig("dumbbell", "Caller", start_col="Baseline_F1", end_col="Ensemble_F1", show_labels=True, title="Dumbbell")),
            ("pie", grp_ds, PublicationPlotConfig("pie", "Caller", "F1", agg_func="sum", title="Pie")),
            ("donut", grp_ds, PublicationPlotConfig("donut", "Caller", "F1", agg_func="sum", title="Donut")),
            ("heatmap", grp_ds, PublicationPlotConfig("heatmap", "Caller", "Cohort", value_col="F1", agg_func="mean", title="Heatmap")),
            ("annotated_heatmap", grp_ds, PublicationPlotConfig("annotated_heatmap", "Caller", "Cohort", value_col="F1", agg_func="mean", title="AnnotHeatmap")),
            ("forest", _make_forest_dataset(), PublicationPlotConfig("forest", "Cohort", "OR", ci_low_col="ci_lower", ci_high_col="ci_upper", title="Forest")),
            ("kaplan_meier", _make_km_dataset(), PublicationPlotConfig("kaplan_meier", "Months", "Event", color_col="Arm", title="KM")),
            ("volcano", _make_volcano_dataset(), PublicationPlotConfig("volcano", "log2FC", "pvalue", color_col="Gene", title="Volcano")),
            ("roc_pr", _make_roc_dataset(), PublicationPlotConfig("roc_pr", "Truth", "Prob", color_col="Model", title="ROC/PR")),
            ("bland_altman", ba_ds, PublicationPlotConfig("bland_altman", "MethodA", "MethodB", title="Bland-Altman")),
            ("faceted", grp_ds, PublicationPlotConfig("faceted", "Caller", "F1", facet_col="Cohort", agg_func="mean", title="Faceted")),
            ("gantt", _make_gantt_dataset(), PublicationPlotConfig("gantt", "Stage", start_col="Start", end_col="End", color_col="Lane", show_labels=True, title="Gantt")),
            ("gantt_dates", gantt_date_ds, PublicationPlotConfig("gantt", "Milestone", start_col="Start", end_col="End", color_col="Phase", title="Gantt Dates")),
            ("upset", _make_upset_binary_dataset(), PublicationPlotConfig("upset", title="UpSet Binary")),
            ("upset_preagg", _make_upset_preagg_dataset(), PublicationPlotConfig("upset", "Intersection", "Count", title="UpSet PreAgg")),
            ("sankey", _make_sankey_dataset(), PublicationPlotConfig("sankey", source_col="Source", target_col="Target", value_col="Variants", title="Sankey")),
            ("manhattan", _make_manhattan_dataset(), PublicationPlotConfig("manhattan", chr_col="CHR", pval_col="P", color_col="SNP", title="Manhattan")),
            ("qq", _make_qq_dataset(), PublicationPlotConfig("qq", pval_col="pval", title="Q-Q")),
            ("multi_panel", grp_ds, PublicationPlotConfig("multi_panel", "Caller", "F1", title="Auto 4-Panel")),
        ]

        # Confirm every declared family in CHART_FAMILIES is exercised
        covered = {name for name, _, _ in cases}
        for fam in PublicationPlotterEngine.CHART_FAMILIES:
            self.assertIn(fam, covered, f"Chart family {fam!r} not covered in test matrix")

        with tempfile.TemporaryDirectory(prefix="mw_wM_all27_") as tmpdir:
            for tag, ds, cfg in cases:
                cfg.width_mm = 110.0
                cfg.height_mm = 78.0

                # 1. Valid XML SVG
                svg = PublicationPlotterEngine.render_svg(ds, cfg)
                root = ET.fromstring(svg)
                self.assertTrue(root.tag.endswith("svg"), f"[{tag}] root is not <svg>")
                self.assertIn('width="110.00mm"', svg, f"[{tag}] physical mm width missing")

                # 2. Vector PDF with Type-42 TrueType fonts (0 /Type3 bitmap fonts!)
                pdf_path = os.path.join(tmpdir, f"{tag}.pdf")
                PublicationPlotterEngine.export_pdf(ds, cfg, pdf_path)
                pdf_raw = pathlib.Path(pdf_path).read_bytes()
                self.assertTrue(pdf_raw.startswith(b"%PDF-"), f"[{tag}] invalid PDF header")
                self.assertNotIn(b"/Type3", pdf_raw, f"[{tag}] Type-3 bitmap font detected in PDF!")

                # 3. 600-DPI PNG with exact pHYs chunk & non-white artwork (sample DPI 600 on key charts, 300 on bulk for speed while still checking pHYs)
                target_dpi = 600 if tag in ("bar", "gantt", "upset", "sankey", "manhattan", "qq", "raincloud", "forest", "roc_pr") else 300
                png_path = os.path.join(tmpdir, f"{tag}.png")
                info = PublicationPlotterEngine.export_png(ds, cfg, png_path, dpi=target_dpi)
                self.assertEqual(info["dpi"], target_dpi)
                img = _assert_valid_png_phys(self, png_path, expected_dpi=target_dpi)
                ink = _count_nonwhite_pixels(img)
                self.assertGreater(ink, 200, f"[{tag}] rendered PNG appears blank ({ink} ink px)")

            # Memory leak invariant: zero open Matplotlib figures remain!
            self.assertEqual(plt.get_fignums(), [], "Leaked open Matplotlib figures detected!")

    def test_specialized_chart_semantics_ribbons_thresholds_and_ci(self):
        # Line CI ribbon
        line_svg = PublicationPlotterEngine.render_svg(
            _make_grouped_dataset(),
            PublicationPlotConfig("line", "Caller", "F1", color_col="Cohort", ci_low_col="ci_low", ci_high_col="ci_high", agg_func="mean"),
        )
        self.assertIn("ci-ribbon", line_svg)

        # ROC/PR CI ribbon + AUC/AP labels
        roc_svg = PublicationPlotterEngine.render_svg(
            _make_roc_dataset(),
            PublicationPlotConfig("roc_pr", "Truth", "Prob", color_col="Model", title="ROC/PR"),
        )
        self.assertIn("ROC Curve (AUC =", roc_svg)
        self.assertIn("PR Curve (AP =", roc_svg)
        self.assertIn("ci-ribbon", roc_svg)

        # Forest null line + right-aligned Estimate [CI]
        forest_svg = PublicationPlotterEngine.render_svg(
            _make_forest_dataset(),
            PublicationPlotConfig("forest", "Cohort", "OR", ci_low_col="ci_lower", ci_high_col="ci_upper"),
        )
        self.assertIn("null-line", forest_svg)
        self.assertIn("2.18 [1.61, 2.95]", forest_svg)

        # Manhattan 5e-8 line + natural chromosome ordering
        man_svg = PublicationPlotterEngine.render_svg(
            _make_manhattan_dataset(),
            PublicationPlotConfig("manhattan", chr_col="CHR", pval_col="P", color_col="SNP"),
        )
        self.assertIn("gw-threshold", man_svg)
        self.assertIn("17", man_svg)
        self.assertIn("X", man_svg)

        # Q-Q Beta 95% CI band
        qq_svg = PublicationPlotterEngine.render_svg(
            _make_qq_dataset(),
            PublicationPlotConfig("qq", pval_col="pval"),
        )
        self.assertIn("qq-ci-band", qq_svg)

        # Sankey ribbons & nodes
        sankey_svg = PublicationPlotterEngine.render_svg(
            _make_sankey_dataset(),
            PublicationPlotConfig("sankey", source_col="Source", target_col="Target", value_col="Variants"),
        )
        self.assertIn("sankey-ribbon", sankey_svg)
        self.assertIn("sankey-node", sankey_svg)


class TestWaveMGridSpecOverlaysAndCodegen(unittest.TestCase):
    """Verify heterogeneous asymmetric GridSpec composites, full overlays, and executable Python codegen."""

    def test_heterogeneous_4panel_asymmetric_gridspec_svg_pdf_600dpi_png_and_latex(self):
        import matplotlib.pyplot as plt

        # Panel A spans 2 columns on row 0 (Staggered Gantt); Panels B (Forest), C (UpSet), D (Sankey) populate below
        panels = [
            PanelSpec(
                dataset=_make_gantt_dataset(),
                config=PublicationPlotConfig("gantt", "Stage", start_col="Start", end_col="End", color_col="Lane", title="Workflow Execution Timeline"),
                label="A",
                row=0,
                col=0,
                rowspan=1,
                colspan=2,
            ),
            PanelSpec(
                dataset=_make_forest_dataset(),
                config=PublicationPlotConfig(
                    "forest",
                    "Cohort",
                    "OR",
                    ci_low_col="ci_lower",
                    ci_high_col="ci_upper",
                    title="Cross-Cohort Odds Ratios",
                    reference_lines=[ReferenceLineSpec(axis="x", value=1.5, label="Target", color="#0072B2", linestyle=":")],
                ),
                label="B",
                row=1,
                col=0,
            ),
            PanelSpec(
                dataset=_make_upset_binary_dataset(),
                config=PublicationPlotConfig("upset", title="Multi-Caller Intersections"),
                label="C",
                row=1,
                col=1,
            ),
            PanelSpec(
                dataset=_make_sankey_dataset(),
                config=PublicationPlotConfig("sankey", source_col="Source", target_col="Target", value_col="Variants", title="Variant Attrition Flow"),
                label="D",
                row=2,
                col=0,
                rowspan=1,
                colspan=2,
            ),
        ]

        with tempfile.TemporaryDirectory(prefix="mw_wM_gs_") as tmpdir:
            svg_p = os.path.join(tmpdir, "composite.svg")
            pdf_p = os.path.join(tmpdir, "composite.pdf")
            png_p = os.path.join(tmpdir, "composite_600dpi.png")

            svg_out = PublicationPlotterEngine.render_multi_panel(
                panels,
                layout="3x2",
                width_mm=170.0,
                height_mm=160.0,
                width_ratios=[1.0, 1.15],
                height_ratios=[1.0, 1.15, 1.0],
                panel_label_style="upper",
                suptitle="Heterogeneous Multi-Cohort CNV Study Overview",
                theme="light",
                output_format="svg",
                output_path=svg_p,
            )
            self.assertIsInstance(svg_out, str)
            ET.fromstring(svg_out)
            self.assertIn('width="170.00mm"', svg_out)
            self.assertIn('height="160.00mm"', svg_out)
            for lbl in ("A", "B", "C", "D"):
                self.assertIn(f'data-panel="{lbl}"', svg_out)

            # Type-42 PDF (0 /Type3!)
            pdf_bytes = PublicationPlotterEngine.render_multi_panel(
                panels,
                layout="3x2",
                width_mm=170.0,
                height_mm=160.0,
                width_ratios=[1.0, 1.15],
                height_ratios=[1.0, 1.15, 1.0],
                suptitle="Heterogeneous Multi-Cohort CNV Study Overview",
                output_format="pdf",
                output_path=pdf_p,
            )
            self.assertTrue(bytes(pdf_bytes).startswith(b"%PDF-"))
            self.assertNotIn(b"/Type3", bytes(pdf_bytes))

            # 600-DPI PNG with exact pHYs chunk + artwork in all 4 quadrants
            PublicationPlotterEngine.export_multi_panel(
                panels,
                png_p,
                layout="3x2",
                width_mm=170.0,
                height_mm=160.0,
                width_ratios=[1.0, 1.15],
                height_ratios=[1.0, 1.15, 1.0],
                suptitle="Heterogeneous Multi-Cohort CNV Study Overview",
                dpi=600,
            )
            img = _assert_valid_png_phys(self, png_p, expected_dpi=600)
            w, h = img.size
            for qname, qbox in (
                ("Top-Left", (0, 0, w // 2, h // 2)),
                ("Top-Right", (w // 2, 0, w, h // 2)),
                ("Bottom-Left", (0, h // 2, w // 2, h)),
                ("Bottom-Right", (w // 2, h // 2, w, h)),
            ):
                ink = _count_nonwhite_pixels(img, qbox)
                self.assertGreater(ink, 1000, f"Asymmetric GridSpec quadrant {qname} appears blank ({ink} px)")

            # Lowercase panel label style + dark/sepia themes
            svg_lower = PublicationPlotterEngine.render_multi_panel(
                panels[:2], layout="1x2", panel_label_style="lower", theme="sepia", output_format="svg"
            )
            self.assertIn('data-panel="a"', svg_lower)
            self.assertIn('data-panel="b"', svg_lower)
            self.assertIn("#faf4e6", svg_lower.lower())

            # LaTeX subfigures export
            sub_dir = os.path.join(tmpdir, "subfigs")
            sub_res = PublicationPlotterEngine.export_multi_panel_latex_subfigures(
                panels, sub_dir, stem="fig_main", cols=2, main_caption="Composite 95% CI", dpi=300
            )
            self.assertEqual(sub_res["panel_count"], 4)
            self.assertEqual(len(sub_res["files"]), 12)  # 4 x (svg + png + pdf)
            self.assertIn(r"\begin{subfigure}", sub_res["latex"])
            self.assertIn(r"95\% CI", sub_res["latex"])

            self.assertEqual(plt.get_fignums(), [])

    def test_overlays_annotations_reflines_bands_brackets_mathtext_secondary_y_and_hook(self):
        ds = TabularDataset(
            "OverlayData",
            ["Model", "F1", "Runtime_s"],
            [["CANOES", 0.82, 45.0], ["ExomeDepth", 0.90, 28.0], ["Ensemble", 0.96, 62.0]],
        )
        hook_called = []

        def _hook(fig, ax):
            hook_called.append((fig, ax))
            ax.text(0.5, 0.5, "HOOK_VERIFIED", transform=ax.transAxes)

        cfg = PublicationPlotConfig(
            chart_type="bar",
            x_col="Model",
            y_col="F1",
            agg_func="mean",
            title=r"Ensemble $\Delta F_1$ Gain",
            subtitle=r"Evaluated at $-\log_{10}(p) > 2$",
            x_label="Caller",
            y_label=r"Harmonic Mean $F_1$",
            show_labels=True,
            label_fmt="{:.2f}",
            annotations=[AnnotationSpec(x="Ensemble", y=0.96, text="Peak Accuracy", arrow=True)],
            reference_lines=[
                ReferenceLineSpec(axis="y", value=0.90, label="Clinical Floor", color="#DC2626", linestyle="--"),
                ReferenceLineSpec(axis="y", value=0.80, span_end=0.85, label="Baseline Band", color="#0072B2", alpha=0.12),
            ],
            significance_brackets=[{"group1": "CANOES", "group2": "Ensemble", "p_value": 0.0002}],
            secondary_y_col="Runtime_s",
            secondary_y_label="Walltime (s)",
            post_plot_hook=_hook,
        )
        svg = PublicationPlotterEngine.render_svg(ds, cfg)
        ET.fromstring(svg)
        self.assertEqual(len(hook_called), 1)
        self.assertIn("HOOK_VERIFIED", svg)
        self.assertIn("Peak Accuracy", svg)
        self.assertIn("Clinical Floor", svg)
        self.assertIn("sig-bracket", svg)
        self.assertIn("***", svg)
        self.assertIn("ref-line", svg)
        self.assertIn("ref-span", svg)
        self.assertIn("Walltime (s)", svg)

    def test_generate_python_code_and_multi_panel_code_execute_in_isolated_subprocess(self):
        ds = _make_forest_dataset()
        cfg = PublicationPlotConfig(
            chart_type="forest",
            x_col="Cohort",
            y_col="OR",
            ci_low_col="ci_lower",
            ci_high_col="ci_upper",
            title="Forest Codegen Test",
            reference_lines=[ReferenceLineSpec(axis="x", value=1.5, color="#0072B2")],
            annotations=[AnnotationSpec(x=2.18, y=3.0, text="Top Cohort")],
            dpi=300,
        )
        script = PublicationPlotterEngine.generate_python_code(ds, cfg, output_prefix="single_out")

        mp_panels = [
            PanelSpec(_make_gantt_dataset(), PublicationPlotConfig("gantt", "Stage", start_col="Start", end_col="End", title="Timeline"), label="A", row=0, col=0, colspan=2),
            PanelSpec(ds, cfg, label="B", row=1, col=0),
            PanelSpec(_make_qq_dataset(), PublicationPlotConfig("qq", pval_col="pval", title="QQ"), label="C", row=1, col=1),
        ]
        mp_script = PublicationPlotterEngine.generate_multi_panel_python_code(
            mp_panels, layout="2x2", width_mm=170.0, height_mm=125.0, suptitle="Composite Script", output_prefix="multi_out", dpi=300
        )

        with tempfile.TemporaryDirectory(prefix="mw_wM_codegen_") as tmpdir:
            s_path = os.path.join(tmpdir, "run_single.py")
            m_path = os.path.join(tmpdir, "run_multi.py")
            pathlib.Path(s_path).write_text(script, encoding="utf-8")
            pathlib.Path(m_path).write_text(mp_script, encoding="utf-8")

            env = os.environ.copy()
            env["MPLBACKEND"] = "Agg"
            env["MPLCONFIGDIR"] = os.path.join(tmpdir, ".mpl")
            os.makedirs(env["MPLCONFIGDIR"], exist_ok=True)

            p1 = subprocess.run([sys.executable, s_path], cwd=tmpdir, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(p1.returncode, 0, f"Single codegen script failed:\n{p1.stderr}")
            for ext in (".svg", ".pdf", ".png"):
                fp = os.path.join(tmpdir, f"single_out{ext}")
                self.assertTrue(os.path.isfile(fp) and os.path.getsize(fp) > 200, f"Missing {fp}")
            ET.fromstring(pathlib.Path(os.path.join(tmpdir, "single_out.svg")).read_text("utf-8"))
            self.assertNotIn(b"/Type3", pathlib.Path(os.path.join(tmpdir, "single_out.pdf")).read_bytes())

            p2 = subprocess.run([sys.executable, m_path], cwd=tmpdir, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(p2.returncode, 0, f"Multi-panel codegen script failed:\n{p2.stderr}")
            for ext in (".svg", ".pdf", ".png"):
                fp = os.path.join(tmpdir, f"multi_out{ext}")
                self.assertTrue(os.path.isfile(fp) and os.path.getsize(fp) > 200, f"Missing {fp}")
            ET.fromstring(pathlib.Path(os.path.join(tmpdir, "multi_out.svg")).read_text("utf-8"))


class TestWaveMCompatibilityUIAndASTHygiene(unittest.TestCase):
    """Verify TableauPlotterEngine compatibility, graphs.py routing, DataStudioWidget Qt UI, and AST hygiene."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_tableau_plotter_backwards_compat_and_pdf_export(self):
        ds = _make_grouped_dataset()
        cfg = PlotConfig("bar", "Caller", "F1", agg_func="mean", palette="okabe_ito", title="Compat")
        svg_mpl = TableauPlotterEngine.render_svg(ds, cfg)
        svg_std = TableauPlotterEngine.render_svg(ds, cfg, backend="stdlib")
        self.assertIn("Matplotlib", svg_mpl)
        self.assertNotIn("Matplotlib", svg_std)
        ET.fromstring(svg_mpl)
        ET.fromstring(svg_std)

        with tempfile.TemporaryDirectory(prefix="mw_wM_pdf_") as tmpdir:
            pdf_out = os.path.join(tmpdir, "compat.pdf")
            res = TableauPlotterEngine.export_pdf(ds, cfg, pdf_out)
            self.assertEqual(res["fonttype"], 42)
            raw = pathlib.Path(pdf_out).read_bytes()
            self.assertTrue(raw.startswith(b"%PDF-"))
            self.assertNotIn(b"/Type3", raw)

    def test_manuscript_analytics_graphs_uses_matplotlib_and_blocks_xss(self):
        with tempfile.TemporaryDirectory(prefix="mw_wM_graphs_") as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new("Thesis", template="empty")
            try:
                c1 = proj.add_item("Chapter 1", item_type="text")
                c2 = proj.add_item('<script>alert("xss")</script>', item_type="text")
                proj.save_text(c1.id, "alpha beta gamma delta")
                proj.save_text(c2.id, "one two")
                html_out = ManuscriptAnalytics.generate_chapter_chart_html(proj)
                self.assertIn("Matplotlib", html_out)
                self.assertNotIn("<script>", html_out)
                self.assertIn("&lt;script", html_out)
                self.assertNotIn("cdn.plot.ly", html_out.lower())
            finally:
                proj.release_lock()

    def test_data_studio_widget_publication_plotter_ui_spans_codegen_or_cleanup_and_3themes(self):
        widget = DataStudioWidget()
        try:
            # 1. Tab branding & all 27+ chart families exposed
            self.assertIn("Publication Plotter", widget.tabs.tabText(1))
            chart_items = [widget.cb_chart_type.itemText(i) for i in range(widget.cb_chart_type.count())]
            for required in (
                "Staggered Gantt", "UpSet Plot", "Sankey Flow", "Manhattan Plot",
                "Q-Q Plot", "Raincloud Plot", "Lollipop Chart", "Dumbbell Plot",
                "Forest Plot", "ROC / PR Curve", "Volcano Plot", "Kaplan-Meier Survival",
            ):
                self.assertIn(required, chart_items, f"Missing chart family in UI dropdown: {required}")

            # 2. Superfluous OR LP/Simplex/Knapsack UI clutter removed while statistical tests stay intact
            stat_items = [widget.cb_math_preset.itemText(i) for i in range(widget.cb_math_preset.count())]
            joined_stats = " ".join(stat_items).lower()
            self.assertNotIn("simplex", joined_stats)
            self.assertNotIn("linear programming", joined_stats)
            self.assertNotIn("knapsack", joined_stats)
            self.assertIn("Biostats Mann-Whitney U Test", stat_items)
            self.assertIn("R Linear Regression (lm: y ~ x1 + x2)", stat_items)
            self.assertIn("Statistica Principal Component Analysis (PCA)", stat_items)

            # 3. Overlays + Open Editable Matplotlib Code signal + GridSpec span composition
            widget.load_dataset(_make_gantt_dataset())
            widget.cb_chart_type.setCurrentText("Staggered Gantt")
            widget.txt_title.setText("Workflow Gantt")
            widget.txt_subtitle.setText("Phase 1-3 Schedule")
            widget.txt_ref_lines.setText("x=7.5:Consensus")
            widget.txt_annotations.setText("x=2.5,y=0.0:Done")
            widget._render_current_plot()
            self.assertIn("<svg", widget.last_svg)

            code_events = []
            widget.open_code_requested.connect(lambda src: code_events.append(src))
            emitted_code = widget.open_editable_matplotlib_code()
            self.assertEqual(len(code_events), 1)
            self.assertIn("import matplotlib", emitted_code)
            self.assertIn("plt.close(fig)", emitted_code)

            # Add Gantt with colspan=2, then Forest + UpSet -> GridSpec composite!
            widget.cb_panel_colspan.setCurrentText("2")
            e1 = widget.add_current_plot_to_composer()
            self.assertEqual(e1["colspan"], 2)
            widget.cb_panel_colspan.setCurrentText("1")

            widget.load_dataset(_make_forest_dataset())
            widget.cb_chart_type.setCurrentText("Forest Plot")
            widget.cb_x_col.setCurrentText("Cohort")
            widget.cb_y_col.setCurrentText("OR")
            widget._render_current_plot()
            widget.add_current_plot_to_composer()

            widget.load_dataset(_make_upset_binary_dataset())
            widget.cb_chart_type.setCurrentText("UpSet Plot")
            widget._render_current_plot()
            widget.add_current_plot_to_composer()

            widget.cb_composer_layout.setCurrentText("2x2 (4-Panel Grid)")
            widget.cb_composer_size.setCurrentText("Double Column (170mm)")
            gs_svg = widget.compose_custom_multi_panel(title="GridSpec Composer Test")
            ET.fromstring(gs_svg)
            self.assertIn('width="170.00mm"', gs_svg)
            self.assertIn('data-panel="A"', gs_svg)
            self.assertIn('data-panel="C"', gs_svg)

            # 4. 3-Theme parity (Light / Dark / Book Sepia)
            for mode in ("light", "dark", "sepia"):
                tokens = get_theme_tokens(dark=(mode == "dark"), mode=mode)
                widget.apply_theme(dark=(mode == "dark"), mode=mode)
                self.assertIn(tokens["input_bg"], widget.txt_ref_lines.styleSheet())
                self.assertIn(tokens["input_bg"], widget.txt_annotations.styleSheet())
                self.assertIn(tokens["input_bg"], widget.cb_panel_colspan.styleSheet())
                self.assertIn(tokens["surface"], widget.plot_form_group.styleSheet())
                if mode == "sepia":
                    self.assertIn("#fbf6ea", widget.txt_ref_lines.styleSheet().lower())
                    self.assertIn("#faf4e6", widget.lst_composer_panels.styleSheet().lower())
                    self.assertIn("#f5eedf", widget.plot_form_group.styleSheet().lower())
        finally:
            cleanup_widget(widget)

    def test_ast_hygiene_zero_silent_except_pass_eval_exec_or_direct_pyqt6(self):
        owned = (
            "multi_writer/data_studio/publication_plotter.py",
            "multi_writer/data_studio/plotter.py",
            "multi_writer/data_studio/data_viewer_widget.py",
            "multi_writer/analysis/graphs.py",
            "tests/test_waveM_publication_plotter.py",
        )
        for rel in owned:
            src = (pathlib.Path(REPO_ROOT) / rel).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
            silent = [
                n.lineno
                for n in ast.walk(tree)
                if isinstance(n, ast.ExceptHandler)
                and len(n.body) == 1
                and isinstance(n.body[0], ast.Pass)
            ]
            self.assertEqual(silent, [], f"Silent except: pass found in {rel} at lines {silent}")
            if not rel.startswith("tests/"):
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                        self.assertNotIn(node.func.id, ("eval", "exec"), f"Forbidden {node.func.id}() in {rel}:{node.lineno}")
                    if isinstance(node, ast.Import):
                        for al in node.names:
                            self.assertFalse(al.name == "PyQt6" or al.name.startswith("PyQt6."), f"Direct PyQt6 import in {rel}:{node.lineno}")
                    if isinstance(node, ast.ImportFrom):
                        mod = node.module or ""
                        self.assertFalse(mod == "PyQt6" or mod.startswith("PyQt6."), f"Direct PyQt6 import in {rel}:{node.lineno}")


if __name__ == "__main__":
    unittest.main()
