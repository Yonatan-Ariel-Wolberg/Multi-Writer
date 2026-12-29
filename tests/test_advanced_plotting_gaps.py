"""Tests for advanced plotting engines (3D, Geo, Datashader/Hexbin, Force Network, Polar, Circos, Ternary, Broken Axis, Interactive HTML5)."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock
import xml.etree.ElementTree as ET

from multi_writer.data_studio.advanced_visuals import (
    ADVANCED_CHART_KINDS,
    is_advanced_chart_spec,
    render_advanced_chart,
    render_interactive_html,
)
from multiwriter.cli import main as cli_main


@contextlib.contextmanager
def _unprivileged_cli_ctx():
    """On elevated Windows CI runners (runneradmin), simulate an unprivileged Windows
    user strictly for in-process functional subcommand tests without weakening production
    `enforce_rootless_unprivileged()`.
    """
    if os.name == "nt":
        from multi_writer.core import doctor as _doctor_mod

        if _doctor_mod._is_windows_admin_default():
            with mock.patch.object(_doctor_mod, "_is_windows_admin_default", return_value=False):
                yield
            return
    yield


class TestAdvancedPlottingGaps(unittest.TestCase):
    def test_all_advanced_chart_families_render_svg_pdf_png(self) -> None:
        # 50,000-point big-data cloud for datashader density test
        xs_big = [((i * 7919) % 1000) / 100.0 for i in range(50_000)]
        ys_big = [((i * 6271) % 1000) / 100.0 for i in range(50_000)]
        specs = [
            {"kind": "scatter3d", "title": "3D PCA", "x": [1, 2, 3, 4, 5], "y": [2, 1, 4, 3, 5], "z": [0.2, 0.5, 0.8, 0.4, 0.95], "z_label": "PC3"},
            {"kind": "surface3d", "title": "Surface", "z": [[0.1, 0.4, 0.2], [0.3, 0.9, 0.5], [0.2, 0.6, 0.3]]},
            {"kind": "wireframe3d", "title": "Wireframe", "z": [[0, 1, 0], [1, 2, 1], [0, 1, 0]]},
            {"kind": "mesh3d", "title": "Mesh3D", "z": [[0.2, 0.5, 0.1], [0.4, 0.8, 0.6], [0.1, 0.3, 0.2]]},
            {"kind": "choropleth", "title": "Global Cohort Coverage", "projection": "robinson", "values": {"ZAF": 95, "KEN": 72, "NGA": 68, "EU": 88, "NA": 82}, "points": [{"lon": 28.04, "lat": -26.20, "label": "Wits"}]},
            {"kind": "geo_map", "title": "Africa Globe", "projection": "orthographic", "values": {"AF": 85, "ZAF": 98}},
            {"kind": "geo_scatter", "title": "Mercator Sites", "projection": "mercator", "points": [{"lon": 28.04, "lat": -26.20, "label": "JHB"}, {"lon": -0.12, "lat": 51.50, "label": "LDN"}]},
            {"kind": "datashader", "title": "50k Probe Density", "x": xs_big, "y": ys_big, "grid_w": 90, "grid_h": 60},
            {"kind": "hexbin", "title": "Hexbin Density", "x": xs_big[:5000], "y": ys_big[:5000], "gridsize": 14},
            {"kind": "network", "title": "Gene Co-Occurrence", "nodes": [{"id": "SHANK3"}, {"id": "NRXN1"}, {"id": "CHD8"}, {"id": "MECP2"}, {"id": "SCN1A"}], "edges": [{"source": "SHANK3", "target": "NRXN1", "weight": 2.0}, {"source": "SHANK3", "target": "CHD8"}, {"source": "MECP2", "target": "SCN1A"}]},
            {"kind": "polar", "title": "Polar Rose", "mode": "rose", "theta": [0, 45, 90, 135, 180, 225, 270, 315], "r": [3, 5, 8, 4, 6, 2, 7, 5]},
            {"kind": "circos", "title": "GRCh38 CNV Circos", "track": [{"chr": "chr1", "pos": 120, "value": 0.8}, {"chr": "chr22", "pos": 20, "value": -0.9}], "links": [{"chr1": "chr1", "pos1": 120, "chr2": "chr22", "pos2": 20}]},
            {"kind": "ternary", "title": "Ancestry Simplex", "a_label": "AFR", "b_label": "EUR", "c_label": "SAS", "points": [{"a": 0.85, "b": 0.10, "c": 0.05, "group": "DDD-Africa"}, {"a": 0.05, "b": 0.90, "c": 0.05, "group": "DDD-UK"}]},
            {"kind": "bar", "title": "Broken Y FP Probes", "categories": ["CatBoost", "C150", "Union"], "values": [2624, 3419, 7382161], "broken_y": [10000, 7000000], "y_label": "FP Probes"},
        ]

        with tempfile.TemporaryDirectory(prefix="mw_adv_plot_") as tmp:
            for idx, sp in enumerate(specs):
                self.assertTrue(is_advanced_chart_spec(sp), f"spec #{idx} not detected as advanced")
                svg_p = os.path.join(tmp, f"fig_{idx}.svg")
                pdf_p = os.path.join(tmp, f"fig_{idx}.pdf")
                png_p = os.path.join(tmp, f"fig_{idx}.png")
                svg = render_advanced_chart(sp, svg_path=svg_p, pdf_path=pdf_p, png_path=png_p, dpi=150)
                self.assertIn("<svg", svg)
                ET.fromstring(svg.encode("utf-8"))
                with open(pdf_p, "rb") as pf:
                    self.assertEqual(pf.read(5), b"%PDF-")
                with open(png_p, "rb") as nf:
                    self.assertEqual(nf.read(8), b"\x89PNG\r\n\x1a\n")

    def test_interactive_html5_zero_cdn_xss_safe_and_cli_spec_html(self) -> None:
        spec = {
            "kind": "scatter3d",
            "title": "</script><script>alert(1)</script>",
            "x": [1.0, 2.0, 3.0],
            "y": [2.0, 3.0, 1.0],
            "z": [3.0, 1.0, 2.0],
            "frames": [
                {"kind": "polar", "label": "T0", "theta": [0, 90, 180, 270], "r": [1, 2, 3, 2]},
                {"kind": "polar", "label": "T1", "theta": [0, 90, 180, 270], "r": [2, 3, 2, 4]},
            ],
        }
        svg = render_advanced_chart(spec)
        html_doc = render_interactive_html(spec, svg, frame_svgs=[("T0", svg), ("T1", svg)])
        self.assertIn("<!DOCTYPE html>", html_doc)
        self.assertIn("mw3dCanvas", html_doc)
        self.assertIn("frameSlider", html_doc)
        self.assertNotIn("<script>alert(1)</script>", html_doc)
        self.assertNotIn("<script src=", html_doc)
        self.assertNotIn("https://", html_doc)

        # CLI end-to-end check with --spec --svg --pdf --png --html
        with tempfile.TemporaryDirectory(prefix="mw_adv_cli_") as tmp:
            sp_path = os.path.join(tmp, "circos.json")
            with open(sp_path, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "kind": "circos",
                        "title": "CLI Circos Test",
                        "track": [{"chr": "chr1", "pos": 100, "value": 0.9}],
                        "links": [{"chr1": "chr1", "pos1": 100, "chr2": "chr7", "pos2": 50}],
                    },
                    fh,
                )
            out_svg = os.path.join(tmp, "c.svg")
            out_pdf = os.path.join(tmp, "c.pdf")
            out_png = os.path.join(tmp, "c.png")
            out_html = os.path.join(tmp, "c.html")
            out_tex = os.path.join(tmp, "c.tex")
            buf = io.StringIO()
            with _unprivileged_cli_ctx(), redirect_stdout(buf):
                rc = cli_main([
                    "chart",
                    "--spec", sp_path,
                    "--svg", out_svg,
                    "--pdf", out_pdf,
                    "--png", out_png, "--dpi", "150",
                    "--html", out_html,
                    "--pgfplots", out_tex,
                    "--json",
                ])
            self.assertEqual(rc, 0, f"CLI failed: {buf.getvalue()}")
            for p in (out_svg, out_pdf, out_png, out_html, out_tex):
                self.assertTrue(os.path.isfile(p) and os.path.getsize(p) > 100, f"missing/empty {p}")
        self.assertGreaterEqual(len(ADVANCED_CHART_KINDS), 16)

    def test_universal_cross_chart_pipeline_scales_overlays_encodings_inset_and_a11y(self) -> None:
        spec_uni = {
            "kind": "line",
            "title": "Universal Pipeline Validation ($\\Delta$ MCC)",
            "subtitle": "Symlog, confidence bands, OLS trendline, repelled annotations, inset zoom",
            "footnote": "Source: Verified benchmark ledger.",
            "alt": "Multi-layer scientific line plot with inset magnifier",
            "transparent": True,
            "x_scale": "linear",
            "y_scale": "symlog",
            "linthresh": 0.5,
            "x_tick_format": "si",
            "y_tick_format": "sci",
            "legend_position": "top",
            "series": [
                {"name": "Pangenome", "x": [1000, 2000, 3000, 4000, 5000], "y": [-1.2, 0.0, 1.5, 4.2, 12.0], "yerr_low": [0.2, 0.1, 0.3, 0.4, 1.0], "yerr_high": [0.3, 0.2, 0.5, 0.6, 1.5], "linestyle": "dashed", "marker": "diamond"},
                {"name": "Linear", "x": [1000, 2000, 3000, 4000, 5000], "y": [-1.5, -0.2, 0.9, 2.8, 7.5], "linestyle": "dotted", "marker": "triangle"},
            ],
            "confidence_bands": [{"x": [1000, 2000, 3000, 4000, 5000], "y_low": [-1.5, -0.3, 1.0, 3.5, 10.0], "y_high": [-0.9, 0.3, 2.0, 5.0, 14.0]}],
            "shaded_regions": [{"axis": "y", "min": 1.0, "max": 10.0, "label": "Target Zone"}],
            "reference_lines": [{"axis": "y", "value": 0.0, "label": "Baseline"}, {"axis": "diag", "slope": 0.002, "intercept": -1.0, "label": "Ref"}],
            "trendline": True,
            "n_badges": [{"x": 1000, "y": -1.2, "n": 90}, {"x": 5000, "y": 12.0, "n": 505}],
            "annotations": [
                {"x": 3000, "y": 1.5, "text": "Inflection A"},
                {"x": 3050, "y": 1.6, "text": "Inflection B (repelled)"},
            ],
            "inset_zoom": {"x_range": [2000, 4000], "y_range": [0.0, 5.0], "box": [0.55, 0.08, 0.40, 0.38], "title": "Zoom"},
        }
        self.assertTrue(is_advanced_chart_spec(spec_uni))
        svg1 = render_advanced_chart(spec_uni)
        self.assertIn('role="img"', svg1)
        self.assertIn('<title id="mw-title">', svg1)
        self.assertIn('<desc id="mw-desc">', svg1)
        self.assertIn("Target Zone", svg1)
        self.assertIn("n=90", svg1)
        self.assertIn("Zoom", svg1)

        # Datetime + Logit + Percent + Hatched bars + Violin with universal overlays
        spec_dt = {
            "kind": "line",
            "title": "Longitudinal Diagnostic Yield",
            "x_scale": "datetime",
            "y_scale": "logit",
            "y_tick_format": "percent",
            "series": [{"name": "Yield", "x": ["2025-01-15", "2025-06-15", "2026-01-15"], "y": [0.18, 0.42, 0.78]}],
        }
        svg_dt = render_advanced_chart(spec_dt)
        self.assertIn("2025-", svg_dt)
        self.assertIn("50%", svg_dt)

        spec_hatch = {
            "kind": "bar",
            "title": "Print-Safe Hatched Bars",
            "categories": ["DEL", "DUP", "Biallelic"],
            "values": [0.88, 0.74, 0.91],
            "hatches": ["/", "\\", "x"],
            "y_tick_format": "percent",
            "n_badges": ["n=90", "n=40", "n=505"],
        }
        svg_h = render_advanced_chart(spec_hatch)
        self.assertIn('role="img"', svg_h)

        spec_v = {
            "kind": "violin",
            "title": "Violin + Overlays",
            "groups": [{"label": "A", "values": [0.6, 0.7, 0.75, 0.8]}, {"label": "B", "values": [0.82, 0.88, 0.91, 0.95]}],
            "shaded_regions": [{"axis": "y", "min": 0.85, "max": 1.0, "label": "Clinical Target"}],
            "significance_brackets": [{"x1": 0, "x2": 1, "y": 0.97, "label": "p < 0.001 ***"}],
            "n_badges": ["n=59", "n=59"],
        }
        svg_v = render_advanced_chart(spec_v)
        self.assertIn("Clinical Target", svg_v)
        self.assertIn("n=59", svg_v)

        spec_scorecard = {
            "kind": "multipanel",
            "cols": 2,
            "panels": [
                {
                    "kind": "heatmap",
                    "title": "Scorecard Blocks",
                    "row_labels": ["R1", "R2", "R3", "R4"],
                    "col_labels": ["Rec", "Prec"],
                    "row_separators": [1.5],
                    "row_groups": [
                        {"start": 0, "end": 1, "color": "#0B3C5D"},
                        {"start": 2, "end": 3, "color": "#0F766E"},
                    ],
                    "matrix": [[0.9, 0.8], [0.85, 0.78], [0.95, 0.91], [0.92, 0.89]],
                },
                {
                    "kind": "horizontal_bar",
                    "title": "PR-AUC + AU-ROC Diamonds",
                    "xlim": [0.0, 1.5],
                    "categories": ["E8a", "E8c", "E8g", "E8i"],
                    "values": [0.78, 0.86, 0.81, 0.90],
                    "overlay_markers": {
                        "values": [0.92, 0.96, 0.94, 0.985],
                        "color": "#0F172A",
                        "marker": "D",
                        "size": 5.5,
                    },
                    "value_labels": ["PR 0.78 / ROC 0.92", "PR 0.86 / ROC 0.96", "PR 0.81 / ROC 0.94", "PR 0.90 / ROC 0.985"],
                },
            ],
        }
        svg_sc = render_advanced_chart(spec_scorecard)
        self.assertIn("Scorecard Blocks", svg_sc)
        self.assertIn("PR 0.90 / ROC 0.985", svg_sc)


if __name__ == "__main__":
    unittest.main()
