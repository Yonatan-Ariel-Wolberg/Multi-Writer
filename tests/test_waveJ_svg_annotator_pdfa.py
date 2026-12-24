"""
Wave J Comprehensive Verification Suite — Embedded Offline SVG Figure Annotator
& Archival PDF/A-2b / Print-Shop Cover / Rendered-PDF Visual Preflight.

Covers:
1. SvgAnnotationCanvas + AnnotationLayer pure-Python MIT vector engine:
   - Loading real PublicationPlotterEngine Matplotlib SVG & MermaidRenderer SVG
     as locked/toggleable base layers + XSS/script scrubbing.
   - Blank journal presets (85mm, 120mm, 170mm, 180x220mm).
   - All vector primitives: straight & curved quadratic/cubic Bezier arrows with
     SVG arrowhead markers, smooth cubic Bezier paths, XML-escaped text (with
     XSS payload verified escaped!) + pill background, panel badges (A-D) with
     white backing box, rect, ellipse, calibrated scale bar, and ALL 7 built-in
     MIT scientific stencils (dna_helix, chromosome, cell, pipeline_node,
     database, cohort_icon, microscope).
   - Layer CRUD, lock guards, visibility toggling, z-order (bring_forward /
     send_backward), group_layers / ungroup_layer, snap_to_grid(step_px),
     8-mode align_layers (left/center/right/top/middle/bottom/distribute_h/v).
   - Valid XML SVG export (ET.fromstring), 600-DPI pHYs PNG export, graceful
     PDF export, Inkscape detection & handoff command builder, JSON round-trip.
2. Archival PDF/A-2b conversion (convert_to_pdfa2b):
   - Real /usr/bin/gs PDF/A-2b output verified non-empty, valid %PDF-, pdfaid
     XMP metadata, safe PostScript title escaping, atomic write.
   - Graceful ok=False guidance when Ghostscript is absent.
3. Paperback Print-Shop Cover Calculator (calculate_paperback_cover_specs):
   - Exact KDP / IngramSpark math across white, cream, color, standard_color
     stocks + spine_text_allowed (< 79 vs >= 79 pages) guard.
4. Read-only Rendered-PDF Visual Preflight (run_pdf_visual_preflight):
   - Passes clean 12pt PDF & real Matplotlib Type-42 PDF (verifying CTM*Tm
     matrix scaling prevents false positives).
   - Cleanly detects synthetic blank page, tiny 4pt font, /Type3 bitmap font,
     low-DPI raster image, and inconsistent page dimensions.
5. SvgAnnotatorWidget Qt6/Headless UI across Light, Dark, and Book Sepia
   themes + figure_exported Signal + AST hygiene (0 silent except:pass,
   0 eval/exec, 0 direct PyQt imports).
"""

from __future__ import annotations

import ast
import os
import pathlib
import struct
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
)

from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.data_studio.publication_plotter import (
    PublicationPlotConfig,
    PublicationPlotterEngine,
)
from multi_writer.data_studio.svg_annotator import (
    ALIGN_MODES,
    JOURNAL_CANVAS_PRESETS,
    SCIENTIFIC_STENCILS,
    AnnotationLayer,
    SvgAnnotationCanvas,
    SvgAnnotatorWidget,
    build_inkscape_handoff_cmd,
    detect_inkscape,
    list_scientific_stencils,
)
from multi_writer.export.mermaid_renderer import MermaidRenderer
from multi_writer.export.pdfa_preflight import (
    PAPER_STOCK_CALIPER_IN,
    calculate_paperback_cover_specs,
    convert_to_pdfa2b,
    detect_ghostscript,
    run_pdf_visual_preflight,
)
from multi_writer.ui.theme import get_theme_tokens
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication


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


def _count_nonwhite_pixels(img: Image.Image) -> int:
    rgb = img.convert("RGB")
    return sum(1 for r, g, b in rgb.getdata() if r < 245 or g < 245 or b < 245)


def _make_sample_pdf(
    pdf_path: str,
    *,
    font_size_pt: float = 12.0,
    text: str = "Clean Publication Page",
    include_blank_page: bool = False,
    use_type3_font: bool = False,
    second_page_size: tuple | None = None,
    embed_image_spec: tuple | None = None,
) -> str:
    """Build a synthetic valid PDF using pypdf for deterministic preflight testing."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=595.28, height=841.89)

    if use_type3_font:
        font_dict = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type3"),
            NameObject("/Name"): NameObject("/T3F1"),
        })
    else:
        font_dict = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })

    resources = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font_dict)})
    })

    ops = [f"BT /F1 {font_size_pt:g} Tf 72 720 Td ({text}) Tj ET".encode("latin-1")]

    if embed_image_spec is not None:
        px_w, px_h, disp_w_pt, disp_h_pt = embed_image_spec
        img_stream = DecodedStreamObject()
        img_stream[NameObject("/Type")] = NameObject("/XObject")
        img_stream[NameObject("/Subtype")] = NameObject("/Image")
        img_stream[NameObject("/Width")] = NumberObject(int(px_w))
        img_stream[NameObject("/Height")] = NumberObject(int(px_h))
        img_stream[NameObject("/ColorSpace")] = NameObject("/DeviceRGB")
        img_stream[NameObject("/BitsPerComponent")] = NumberObject(8)
        img_stream.set_data(b"\x20\x60\xa0" * (int(px_w) * int(px_h)))
        resources[NameObject("/XObject")] = DictionaryObject({
            NameObject("/Im1"): writer._add_object(img_stream)
        })
        ops.append(f"q {disp_w_pt:g} 0 0 {disp_h_pt:g} 72 400 cm /Im1 Do Q".encode("latin-1"))

    page[NameObject("/Resources")] = resources
    stream = DecodedStreamObject()
    stream.set_data(b"\n".join(ops))
    page[NameObject("/Contents")] = writer._add_object(stream)

    if include_blank_page:
        writer.add_blank_page(width=595.28, height=841.89)

    if second_page_size is not None:
        p2 = writer.add_blank_page(width=second_page_size[0], height=second_page_size[1])
        p2[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font_dict)})
        })
        s2 = DecodedStreamObject()
        s2.set_data(b"BT /F1 11 Tf 72 700 Td (Second Page Different Size) Tj ET")
        p2[NameObject("/Contents")] = writer._add_object(s2)

    with open(pdf_path, "wb") as fh:
        writer.write(fh)
    return pdf_path


def _make_matplotlib_bar_svg() -> str:
    ds = TabularDataset(
        "CallerBench",
        ["Caller", "F1"],
        [["CANOES", 0.85], ["ExomeDepth", 0.91], ["GATK-gCNV", 0.95]],
    )
    cfg = PublicationPlotConfig(
        chart_type="bar",
        x_col="Caller",
        y_col="F1",
        agg_func="mean",
        title="CNV Caller F1 Benchmark",
        width_mm=120.0,
        height_mm=80.0,
    )
    return PublicationPlotterEngine.render_svg(ds, cfg)


class TestWaveJSvgAnnotationCanvas(unittest.TestCase):
    """Comprehensive tests for SvgAnnotationCanvas, all primitives, 7 MIT stencils, and exports."""

    def test_journal_canvas_presets_and_invalid_preset_rejection(self):
        for preset, (expected_w, expected_h) in JOURNAL_CANVAS_PRESETS.items():
            canvas = SvgAnnotationCanvas(preset=preset)
            self.assertAlmostEqual(canvas.width_mm, expected_w, places=2)
            self.assertAlmostEqual(canvas.height_mm, expected_h, places=2)
            svg = canvas.export_svg()
            ET.fromstring(svg.encode("utf-8"))
            self.assertIn(f'width="{expected_w:.2f}mm"', svg)
            self.assertIn(f'height="{expected_h:.2f}mm"', svg)

        with self.assertRaises(ValueError):
            SvgAnnotationCanvas(preset="999mm")

    def test_load_matplotlib_and_mermaid_svg_plus_all_primitives_7_stencils_xss_and_600dpi_png(self):
        mpl_svg = _make_matplotlib_bar_svg()
        canvas = SvgAnnotationCanvas()
        base_info = canvas.load_base_svg(mpl_svg, name="Matplotlib Bar Plot", locked=True)
        self.assertTrue(canvas.has_base_svg)
        self.assertTrue(canvas.base_locked)
        self.assertTrue(canvas.base_visible)
        self.assertAlmostEqual(base_info["width_mm"], 120.0, delta=1.0)

        # Add straight arrow + curved quadratic arrow + curved cubic arrow
        arr_straight = canvas.add_arrow(40, 40, 140, 90, stroke="#D55E00", stroke_width=2.2)
        arr_quad = canvas.add_arrow(50, 120, 180, 120, control_points=[(115, 70)], stroke="#0072B2")
        arr_cubic = canvas.add_arrow(60, 160, 210, 150, control_points=[(100, 110), (170, 200)], stroke="#009E73")
        self.assertEqual(arr_straight.kind, "arrow")
        self.assertEqual(len(arr_quad.control_points), 1)
        self.assertEqual(len(arr_cubic.control_points), 2)

        # Add smooth cubic Bezier curve
        bez = canvas.add_bezier([(30, 190), (110, 140), (200, 185), (270, 130)], stroke="#CC79A7", stroke_width=2.4)
        self.assertEqual(bez.kind, "bezier")

        # Add text with XSS payload — MUST be XML-escaped and safe!
        xss_payload = '<script>alert("xss")</script> & <img src=x onerror=alert(1)>'
        txt = canvas.add_text(35, 30, xss_payload, font_size=11.0, font_weight="bold", color="#0f172a", pill_bg="#fef9c3")
        self.assertEqual(txt.kind, "text")

        # Add journal panel badges A/B/C/D
        for idx, letter in enumerate(("A", "B", "C", "D")):
            canvas.add_panel_badge(letter, x=8 + idx * 32, y=8, backing_box=(idx % 2 == 0))

        # Add highlight rect, ellipse, and calibrated scale bar
        canvas.add_rect(120, 60, 90, 50, stroke="#0072B2", dasharray="5,3", fill="#0072B2", fill_opacity=0.14)
        canvas.add_ellipse(220, 65, 70, 45, stroke="#D55E00", dasharray="4,2", fill="#D55E00", fill_opacity=0.15)
        canvas.add_scale_bar(260, 195, width=90, label="50 kb", tick_count=5)

        # Add ALL 7 built-in MIT scientific stencils!
        expected_stencils = (
            "dna_helix",
            "chromosome",
            "cell",
            "pipeline_node",
            "database",
            "cohort_icon",
            "microscope",
        )
        self.assertEqual(tuple(list_scientific_stencils()), expected_stencils)
        for idx, st_name in enumerate(expected_stencils):
            self.assertEqual(SCIENTIFIC_STENCILS[st_name]["license"], "MIT")
            canvas.add_stencil(st_name, x=15 + (idx % 4) * 70, y=95 + (idx // 4) * 70, width=54, height=54)

        with tempfile.TemporaryDirectory(prefix="mw_wJ_svg_") as tmpdir:
            out_svg = os.path.join(tmpdir, "annotated_figure.svg")
            svg_str = canvas.export_svg(output_path=out_svg)

            # Strictly valid XML verified via ET.fromstring
            root = ET.fromstring(svg_str.encode("utf-8"))
            self.assertTrue(root.tag.endswith("svg"))
            self.assertTrue(os.path.isfile(out_svg))
            self.assertEqual(pathlib.Path(out_svg).read_text(encoding="utf-8"), svg_str)

            # Verify XSS payload escaped cleanly (no raw <script> tag!)
            self.assertNotIn("<script>", svg_str.lower())
            self.assertIn("&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;", svg_str)

            # Verify arrow markers, Bezier curves, panel badges, scale bar, and ALL 7 stencils
            self.assertIn("<marker ", svg_str)
            self.assertIn("marker-end=\"url(#mw-arrow-", svg_str)
            self.assertIn(" Q ", svg_str)
            self.assertIn(" C ", svg_str)
            self.assertIn('data-panel="A"', svg_str)
            self.assertIn('data-panel="D"', svg_str)
            self.assertIn("50 kb", svg_str)
            self.assertIn('id="mw-base-svg-layer"', svg_str)
            for st_name in expected_stencils:
                self.assertIn(f'data-stencil="{st_name}"', svg_str)

            # Toggle base visibility off -> base layer omitted cleanly
            canvas.toggle_base_visibility()
            self.assertFalse(canvas.base_visible)
            svg_no_base = canvas.export_svg()
            ET.fromstring(svg_no_base.encode("utf-8"))
            self.assertNotIn('id="mw-base-svg-layer"', svg_no_base)
            canvas.toggle_base_visibility()
            self.assertTrue(canvas.base_visible)

            # Export 600-DPI PNG with guaranteed pHYs chunk and visible artwork!
            out_png = os.path.join(tmpdir, "annotated_600dpi.png")
            saved_png = canvas.export_png_600dpi(out_png, dpi=600)
            self.assertEqual(saved_png, os.path.abspath(out_png))
            img = _assert_valid_png_phys(self, saved_png, expected_dpi=600)
            self.assertGreater(_count_nonwhite_pixels(img), 1000)

            # Export PDF returns a clean bool (never throws if converters unavailable)
            out_pdf = os.path.join(tmpdir, "annotated.pdf")
            pdf_ok = canvas.export_pdf(out_pdf)
            self.assertIsInstance(pdf_ok, bool)
            if pdf_ok:
                self.assertTrue(pathlib.Path(out_pdf).read_bytes().startswith(b"%PDF-"))

            # Inkscape handoff command builder & detection
            cmd = build_inkscape_handoff_cmd(out_svg, inkscape_bin="/usr/bin/inkscape")
            self.assertEqual(cmd, ["/usr/bin/inkscape", os.path.abspath(out_svg)])
            det = detect_inkscape()
            self.assertTrue(det is None or isinstance(det, str))

        # Verify MermaidRenderer SVG also loads cleanly as a base layer + scrubs scripts
        mermaid_svg = MermaidRenderer.render_svg("flowchart LR\n  A[CRAM] --> B[CNV Calls]", prefer_mmdc=False)
        m_canvas = SvgAnnotationCanvas()
        m_canvas.load_base_svg(mermaid_svg, name="Mermaid Pipeline")
        m_canvas.add_panel_badge("A", 6, 6)
        ET.fromstring(m_canvas.export_svg().encode("utf-8"))

        # Verify untrusted base SVG with embedded <script> and onload is scrubbed
        hostile_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" onload="alert(1)">'
            '<script>evil()</script><rect x="5" y="5" width="40" height="40" onclick="hack()" fill="#0072B2"/>'
            "</svg>"
        )
        safe_canvas = SvgAnnotationCanvas()
        safe_canvas.load_base_svg(hostile_svg)
        exported_safe = safe_canvas.export_svg()
        ET.fromstring(exported_safe.encode("utf-8"))
        self.assertNotIn("<script", exported_safe.lower())
        self.assertNotIn("onload=", exported_safe.lower())
        self.assertNotIn("onclick=", exported_safe.lower())

    def test_layer_crud_zorder_group_ungroup_snap_align_and_json_roundtrip(self):
        canvas = SvgAnnotationCanvas(preset="170mm")
        r1 = canvas.add_rect(13.4, 27.8, 42.3, 21.7, name="Box 1")
        r2 = canvas.add_rect(112.6, 54.2, 40.0, 20.0, name="Box 2")
        r3 = canvas.add_rect(237.1, 88.9, 40.0, 20.0, name="Box 3")

        # Edit, move, resize
        canvas.edit_layer(r1.layer_id, stroke="#DC2626", stroke_width=3.0)
        self.assertEqual(canvas.get_layer(r1.layer_id).stroke, "#DC2626")
        canvas.move_layer(r1.layer_id, 6.6, 2.2)
        self.assertAlmostEqual(r1.x, 20.0, places=3)
        self.assertAlmostEqual(r1.y, 30.0, places=3)
        canvas.resize_layer(r1.layer_id, 50.0, 30.0)
        self.assertAlmostEqual(r1.width, 50.0, places=3)
        self.assertAlmostEqual(r1.height, 30.0, places=3)

        # Z-order manipulation
        self.assertEqual([l.layer_id for l in canvas.list_layers()], [r1.layer_id, r2.layer_id, r3.layer_id])
        z_new = canvas.bring_forward(r1.layer_id)
        self.assertEqual(z_new, 1)
        self.assertEqual([l.layer_id for l in canvas.list_layers()], [r2.layer_id, r1.layer_id, r3.layer_id])
        z_back = canvas.send_backward(r1.layer_id)
        self.assertEqual(z_back, 0)
        self.assertEqual([l.layer_id for l in canvas.list_layers()], [r1.layer_id, r2.layer_id, r3.layer_id])

        # Snap to grid (step_px=10)
        snapped_count = canvas.snap_to_grid(step_px=10.0)
        self.assertEqual(snapped_count, 3)
        for lyr in (r1, r2, r3):
            self.assertAlmostEqual(lyr.x % 10.0, 0.0, places=5)
            self.assertAlmostEqual(lyr.y % 10.0, 0.0, places=5)

        # Align layers across ALL 8 modes
        self.assertEqual(len(ALIGN_MODES), 8)
        canvas.align_layers("left")
        self.assertEqual(len({round(l.x, 4) for l in (r1, r2, r3)}), 1)

        # Reposition for horizontal & vertical distribution tests
        r1.x, r1.y, r1.width, r1.height = 10.0, 10.0, 40.0, 20.0
        r2.x, r2.y, r2.width, r2.height = 35.0, 40.0, 40.0, 20.0
        r3.x, r3.y, r3.width, r3.height = 210.0, 130.0, 40.0, 20.0

        canvas.align_layers("distribute_h")
        # Span: [10..250] = 240, total widths = 120 -> gap = 60 -> starts at 10, 110, 210
        self.assertAlmostEqual(r1.x, 10.0, places=4)
        self.assertAlmostEqual(r2.x, 110.0, places=4)
        self.assertAlmostEqual(r3.x, 210.0, places=4)

        canvas.align_layers("distribute_v")
        # Span: [10..150] = 140, total heights = 60 -> gap = 40 -> tops at 10, 70, 130
        self.assertAlmostEqual(r1.y, 10.0, places=4)
        self.assertAlmostEqual(r2.y, 70.0, places=4)
        self.assertAlmostEqual(r3.y, 130.0, places=4)

        for mode in ("center", "right", "top", "middle", "bottom"):
            canvas.align_layers(mode)
        with self.assertRaises(ValueError):
            canvas.align_layers("diagonal_invalid")

        # Group & Ungroup (plus group translation propagation)
        grp = canvas.group_layers([r1.layer_id, r2.layer_id], name="Highlight Pair")
        self.assertEqual(grp.kind, "group")
        self.assertEqual(len(grp.children), 2)
        self.assertEqual(len(canvas.list_layers()), 2)  # grp + r3
        old_child_x = grp.children[0].x
        canvas.move_layer(grp.layer_id, 15.0, 25.0)
        self.assertAlmostEqual(grp.children[0].x, old_child_x + 15.0, places=4)
        svg_grouped = canvas.export_svg()
        ET.fromstring(svg_grouped.encode("utf-8"))
        self.assertIn('data-layer-kind="group"', svg_grouped)

        restored = canvas.ungroup_layer(grp.layer_id)
        self.assertEqual(len(restored), 2)
        self.assertEqual(len(canvas.list_layers()), 3)

        # JSON serialization round-trip
        roundtripped = SvgAnnotationCanvas.from_json(canvas.to_json())
        self.assertEqual(len(roundtripped.list_layers()), 3)
        ET.fromstring(roundtripped.export_svg().encode("utf-8"))

        # Visibility toggle & deletion
        self.assertFalse(canvas.toggle_visibility(r3.layer_id))
        self.assertTrue(canvas.delete_layer(r3.layer_id))
        self.assertEqual(len(canvas.list_layers()), 2)


class TestWaveJPdfaCoverAndVisualPreflight(unittest.TestCase):
    """Tests for Ghostscript PDF/A-2b conversion, KDP cover math, and pypdf visual preflight."""

    def test_convert_to_pdfa2b_real_ghostscript_and_absent_gs_graceful_guidance(self):
        gs_bin = detect_ghostscript()

        with tempfile.TemporaryDirectory(prefix="mw_wJ_pdfa_") as tmpdir:
            in_pdf = _make_sample_pdf(os.path.join(tmpdir, "sample.pdf"), font_size_pt=12.0)
            out_pdf = os.path.join(tmpdir, "sample_pdfa2b.pdf")

            if gs_bin is not None:
                res = convert_to_pdfa2b(
                    in_pdf,
                    out_pdf,
                    title="PhD Thesis: Archival Draft 2026",
                    timeout_sec=60,
                )
                self.assertTrue(res["ok"], f"PDF/A-2b conversion failed: {res}")
                self.assertEqual(res["pdfa_part"], "2b")
                self.assertEqual(res["output_pdf"], os.path.abspath(out_pdf))
                self.assertGreater(res["size_bytes"], 500)
                self.assertTrue(os.path.isfile(out_pdf))

                raw = pathlib.Path(out_pdf).read_bytes()
                self.assertTrue(raw.startswith(b"%PDF-"))
                self.assertIn(b"pdfaid", raw, "Expected PDF/A XMP pdfaid metadata in Ghostscript output")
                reader = PdfReader(out_pdf)
                self.assertEqual(len(reader.pages), 1)
                self.assertEqual(reader.metadata.get("/Title"), "PhD Thesis: Archival Draft 2026")

                # Verify special PostScript characters in title are safely neutralized without failure
                out_special = os.path.join(tmpdir, "sample_special_title_pdfa2b.pdf")
                res_sp = convert_to_pdfa2b(in_pdf, out_special, title="Thesis (Draft) \\ v2", timeout_sec=60)
                self.assertTrue(res_sp["ok"])
                self.assertEqual(PdfReader(out_special).metadata.get("/Title"), "Thesis [Draft] / v2")

                # Verify Ghostscript PDF/A-2b output itself passes visual preflight + zero temp files remain
                rep_pdfa = run_pdf_visual_preflight(out_pdf, min_font_pt=6.5, min_image_dpi=300)
                self.assertEqual(rep_pdfa["status"], "PASS", f"PDF/A-2b preflight unexpected findings: {rep_pdfa['findings']}")
                leftovers = [f for f in os.listdir(tmpdir) if f.startswith(".mw_")]
                self.assertEqual(leftovers, [], f"Leftover temp files found: {leftovers}")

            # Graceful degradation when Ghostscript is absent
            with mock.patch("multi_writer.export.pdfa_preflight.detect_ghostscript", return_value=None):
                missing_res = convert_to_pdfa2b(in_pdf, os.path.join(tmpdir, "no_gs.pdf"))
            self.assertFalse(missing_res["ok"])
            self.assertEqual(missing_res["size_bytes"], 0)
            self.assertIn("Ghostscript", missing_res["error"])

            # Invalid input PDF handled cleanly
            bad_res = convert_to_pdfa2b(os.path.join(tmpdir, "does_not_exist.pdf"), os.path.join(tmpdir, "bad.pdf"))
            self.assertFalse(bad_res["ok"])

    def test_calculate_paperback_cover_specs_exact_kdp_ingramspark_math_and_spine_guard(self):
        # Verify exact caliper table
        self.assertAlmostEqual(PAPER_STOCK_CALIPER_IN["white"], 0.002252, places=6)
        self.assertAlmostEqual(PAPER_STOCK_CALIPER_IN["cream"], 0.0025, places=6)
        self.assertAlmostEqual(PAPER_STOCK_CALIPER_IN["color"], 0.002347, places=6)
        self.assertAlmostEqual(PAPER_STOCK_CALIPER_IN["standard_color"], 0.002252, places=6)

        # 300-page 6x9 white paperback
        spec_white = calculate_paperback_cover_specs(300, paper_stock="white", trim_in=(6.0, 9.0), bleed_in=0.125, safe_margin_in=0.25)
        expected_spine_white = 300 * 0.002252  # 0.6756 in
        self.assertAlmostEqual(spec_white["spine_width_in"], expected_spine_white, places=6)
        self.assertAlmostEqual(spec_white["spine_width_mm"], expected_spine_white * 25.4, places=4)
        self.assertAlmostEqual(spec_white["full_cover_width_in"], 12.0 + expected_spine_white + 0.25, places=6)
        self.assertAlmostEqual(spec_white["full_cover_height_in"], 9.25, places=6)
        self.assertAlmostEqual(spec_white["trim_box_in"]["width"], 12.0 + expected_spine_white, places=6)
        self.assertAlmostEqual(spec_white["bleed_box_in"]["width"], spec_white["full_cover_width_in"], places=6)
        self.assertAlmostEqual(spec_white["safe_zone_in"]["front_cover"]["width"], 5.5, places=6)
        self.assertTrue(spec_white["spine_text_allowed"])

        # Cream & Color & Standard Color stocks
        spec_cream = calculate_paperback_cover_specs(200, paper_stock="cream")
        self.assertAlmostEqual(spec_cream["spine_width_in"], 200 * 0.0025, places=6)
        self.assertTrue(spec_cream["spine_text_allowed"])

        spec_color = calculate_paperback_cover_specs(150, paper_stock="color")
        self.assertAlmostEqual(spec_color["spine_width_in"], 150 * 0.002347, places=6)

        spec_std_col = calculate_paperback_cover_specs(150, paper_stock="standard_color")
        self.assertAlmostEqual(spec_std_col["spine_width_in"], 150 * 0.002252, places=6)

        # Spine text guard: < 79 prohibited, >= 79 allowed
        spec_78 = calculate_paperback_cover_specs(78, paper_stock="white")
        self.assertFalse(spec_78["spine_text_allowed"])
        self.assertTrue(any("79" in w for w in spec_78["warnings"]))

        spec_79 = calculate_paperback_cover_specs(79, paper_stock="white")
        self.assertTrue(spec_79["spine_text_allowed"])

        # Validation errors
        with self.assertRaises(ValueError):
            calculate_paperback_cover_specs(0)
        with self.assertRaises(ValueError):
            calculate_paperback_cover_specs(100, paper_stock="newsprint_invalid")

    def test_run_pdf_visual_preflight_clean_vs_blank_tiny_font_type3_and_low_dpi(self):
        with tempfile.TemporaryDirectory(prefix="mw_wJ_preflight_") as tmpdir:
            # 1. Clean 12pt PDF passes completely
            clean_pdf = _make_sample_pdf(os.path.join(tmpdir, "clean.pdf"), font_size_pt=12.0)
            rep_clean = run_pdf_visual_preflight(clean_pdf, min_font_pt=6.5, min_image_dpi=300)
            self.assertEqual(rep_clean["status"], "PASS")
            self.assertTrue(rep_clean["ok"])
            self.assertEqual(rep_clean["page_count"], 1)
            self.assertTrue(rep_clean["dimensions_consistent"])
            self.assertEqual(rep_clean["type3_fonts"], [])
            self.assertEqual(rep_clean["tiny_fonts"], [])
            self.assertEqual(rep_clean["blank_pages"], [])
            self.assertEqual(rep_clean["findings"], [])

            # 2. Clean real Matplotlib Type-42 PDF also passes (CTM*Tm scaling verified!)
            ds = TabularDataset("PreflightMpl", ["Group", "Val"], [["A", 1.2], ["B", 2.4]])
            cfg = PublicationPlotConfig("bar", "Group", "Val", title="Clean Vector Plot", width_mm=110.0, height_mm=75.0)
            mpl_pdf = os.path.join(tmpdir, "mpl_clean.pdf")
            PublicationPlotterEngine.export_pdf(ds, cfg, mpl_pdf)
            rep_mpl = run_pdf_visual_preflight(mpl_pdf, min_font_pt=6.5, min_image_dpi=300)
            self.assertEqual(rep_mpl["type3_fonts"], [])
            self.assertEqual(rep_mpl["blank_pages"], [])
            self.assertEqual(rep_mpl["tiny_fonts"], [], f"False-positive tiny fonts on Matplotlib PDF: {rep_mpl['tiny_fonts']}")
            self.assertEqual(rep_mpl["status"], "PASS")

            # 3. Synthetic PDF with BOTH a tiny 4pt font AND a blank page
            defective_pdf = _make_sample_pdf(
                os.path.join(tmpdir, "tiny_and_blank.pdf"),
                font_size_pt=4.0,
                text="Microscopic 4pt Footnote",
                include_blank_page=True,
            )
            rep_def = run_pdf_visual_preflight(defective_pdf, min_font_pt=6.5, min_image_dpi=300)
            self.assertEqual(rep_def["status"], "FAIL")
            self.assertFalse(rep_def["ok"])
            self.assertEqual(rep_def["page_count"], 2)
            self.assertEqual(rep_def["blank_pages"], [2])
            self.assertEqual(len(rep_def["tiny_fonts"]), 1)
            self.assertAlmostEqual(rep_def["tiny_fonts"][0]["effective_pt"], 4.0, delta=0.1)
            codes = {f["code"] for f in rep_def["findings"]}
            self.assertIn("TINY_FONT_SIZE", codes)
            self.assertIn("BLANK_PAGE", codes)

            # 4. Synthetic Type-3 bitmap font PDF -> FAIL
            t3_pdf = _make_sample_pdf(os.path.join(tmpdir, "type3.pdf"), font_size_pt=12.0, use_type3_font=True)
            rep_t3 = run_pdf_visual_preflight(t3_pdf)
            self.assertEqual(rep_t3["status"], "FAIL")
            self.assertEqual(len(rep_t3["type3_fonts"]), 1)
            self.assertIn("TYPE3_BITMAP_FONT", {f["code"] for f in rep_t3["findings"]})

            # 5. Low-DPI raster image (100x100 px stretched over 144x144 pt = 2x2 in -> 50 DPI)
            low_dpi_pdf = _make_sample_pdf(
                os.path.join(tmpdir, "low_dpi.pdf"),
                font_size_pt=11.0,
                embed_image_spec=(100, 100, 144.0, 144.0),
            )
            rep_dpi = run_pdf_visual_preflight(low_dpi_pdf, min_image_dpi=300)
            self.assertEqual(rep_dpi["status"], "FAIL")
            self.assertEqual(len(rep_dpi["low_dpi_images"]), 1)
            self.assertAlmostEqual(rep_dpi["low_dpi_images"][0]["effective_dpi"], 50.0, delta=0.5)

            # 6. Mixed page dimensions (A4 + Letter) -> WARN
            mixed_pdf = _make_sample_pdf(
                os.path.join(tmpdir, "mixed_sizes.pdf"),
                font_size_pt=11.0,
                second_page_size=(612.0, 792.0),
            )
            rep_mix = run_pdf_visual_preflight(mixed_pdf)
            self.assertFalse(rep_mix["dimensions_consistent"])
            self.assertEqual(rep_mix["status"], "WARN")
            self.assertIn("INCONSISTENT_PAGE_SIZES", {f["code"] for f in rep_mix["findings"]})

            # 7. High-DPI raster image (600x600 px at 72x72 pt = 600 DPI) passes cleanly
            hi_dpi_pdf = _make_sample_pdf(
                os.path.join(tmpdir, "hi_dpi.pdf"),
                font_size_pt=11.0,
                embed_image_spec=(600, 600, 72.0, 72.0),
            )
            rep_hi = run_pdf_visual_preflight(hi_dpi_pdf, min_image_dpi=300)
            self.assertEqual(rep_hi["low_dpi_images"], [])
            self.assertEqual(len(rep_hi["images"]), 1)
            self.assertAlmostEqual(rep_hi["images"][0]["effective_dpi"], 600.0, delta=1.0)
            self.assertEqual(rep_hi["status"], "PASS")

            # 8. CTM-minified font (10pt scaled by 0.5 CTM -> 5.0pt < 6.5pt) caught cleanly
            ctm_pdf = os.path.join(tmpdir, "ctm_tiny.pdf")
            w = PdfWriter()
            p = w.add_blank_page(width=595.28, height=841.89)
            fobj = DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            })
            p[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): w._add_object(fobj)})
            })
            st = DecodedStreamObject()
            st.set_data(b"q 0.5 0 0 0.5 0 0 cm BT /F1 10 Tf 144 1200 Td (Shrunk Resizebox Table) Tj ET Q")
            p[NameObject("/Contents")] = w._add_object(st)
            with open(ctm_pdf, "wb") as fh:
                w.write(fh)
            rep_ctm = run_pdf_visual_preflight(ctm_pdf, min_font_pt=6.5)
            self.assertEqual(rep_ctm["status"], "FAIL")
            self.assertEqual(len(rep_ctm["tiny_fonts"]), 1)
            self.assertAlmostEqual(rep_ctm["tiny_fonts"][0]["effective_pt"], 5.0, delta=0.1)


class TestWaveJSvgAnnotatorWidgetAndASTHygiene(unittest.TestCase):
    """Qt6/Headless SvgAnnotatorWidget UI verification across 3 themes + strict AST hygiene."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_svg_annotator_widget_workflow_signals_and_3_themes(self):
        widget = SvgAnnotatorWidget()
        try:
            # Load real Matplotlib SVG (testing load_svg alias used by SuiteTabsMixin)
            mpl_svg = _make_matplotlib_bar_svg()
            widget.load_svg(mpl_svg, name="Benchmark Base")
            self.assertTrue(widget.canvas.has_base_svg)

            # Add primitives & stencil via widget API
            lyr_arr = widget.add_primitive("arrow")
            lyr_txt = widget.add_primitive("text")
            widget.cb_stencil.setCurrentText("dna_helix")
            lyr_st = widget.add_primitive("stencil")
            self.assertEqual(lyr_st.stencil_name, "dna_helix")
            self.assertEqual(len(widget.canvas.list_layers()), 3)
            self.assertEqual(widget.layer_tree.topLevelItemCount(), 4)  # 3 layers + base_svg row

            # Edit selected layer via property inspector
            widget.spin_x.setValue(45.0)
            widget.spin_y.setValue(55.0)
            widget.spin_w.setValue(72.0)
            widget.spin_h.setValue(72.0)
            widget.txt_label.setText("Updated Label")
            updated = widget.apply_inspector_properties()
            self.assertIsNotNone(updated)
            self.assertAlmostEqual(updated.x, 45.0, places=2)
            self.assertEqual(updated.text, "Updated Label")

            # Live preview holds strictly valid XML SVG
            ET.fromstring(widget.last_svg.encode("utf-8"))
            self.assertIn('data-stencil="dna_helix"', widget.last_svg)

            # Export SVG, 600-DPI PNG, and Insert into Manuscript signal emission
            emitted = []
            widget.figure_exported.connect(lambda payload: emitted.append(payload))

            with tempfile.TemporaryDirectory(prefix="mw_wJ_ui_") as tmpdir:
                svg_out = os.path.join(tmpdir, "ui_export.svg")
                png_out = os.path.join(tmpdir, "ui_export_600dpi.png")

                widget.export_svg_to_file(svg_out)
                widget.export_png_to_file(png_out, dpi=600)
                inserted_path = widget.insert_into_manuscript(os.path.join(tmpdir, "inserted.svg"))

                self.assertTrue(os.path.isfile(svg_out))
                _assert_valid_png_phys(self, png_out, expected_dpi=600)
                self.assertTrue(os.path.isfile(inserted_path))
                self.assertEqual(len(emitted), 3)
                self.assertEqual(emitted[0], os.path.abspath(svg_out))
                self.assertEqual(emitted[1], os.path.abspath(png_out))
                self.assertEqual(emitted[2], os.path.abspath(inserted_path))
                ET.fromstring(pathlib.Path(inserted_path).read_text(encoding="utf-8").encode("utf-8"))

            # Verify 3-theme parity: Light, Dark, and Book Sepia
            for mode in ("light", "dark", "sepia"):
                tokens = get_theme_tokens(dark=(mode == "dark"), mode=mode)
                widget.apply_theme(mode)
                self.assertEqual(widget._theme_mode, mode)
                self.assertIn(tokens["bg"], widget.styleSheet())
                self.assertIn(tokens["surface"], widget.grp_layers.styleSheet())
                self.assertIn(tokens["input_bg"], widget.txt_label.styleSheet())
                self.assertIn(tokens["editor_bg"], widget.layer_tree.styleSheet())
                self.assertIn(tokens["accent"], widget.btn_insert_manuscript.styleSheet())
                if mode == "sepia":
                    self.assertIn("#fbf6ea", widget.txt_label.styleSheet().lower())
                    self.assertIn("#faf4e6", widget.layer_tree.styleSheet().lower())
                    self.assertIn("#f5eedf", widget.grp_inspector.styleSheet().lower())
            _ = (lyr_arr, lyr_txt)
        finally:
            cleanup_widget(widget)

    def test_ast_hygiene_zero_silent_except_pass_eval_exec_or_direct_pyqt(self):
        owned = (
            "multi_writer/data_studio/svg_annotator.py",
            "multi_writer/export/pdfa_preflight.py",
            "tests/test_waveJ_svg_annotator_pdfa.py",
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
            self.assertEqual(silent, [], f"Silent except: pass in {rel} at lines {silent}")
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, ("eval", "exec"), f"Forbidden {node.func.id}() in {rel}:{node.lineno}")
                if isinstance(node, ast.Import):
                    for al in node.names:
                        self.assertFalse(
                            al.name.startswith("PyQt"),
                            f"Direct PyQt import in {rel}:{node.lineno}",
                        )
                if isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    self.assertFalse(
                        mod.startswith("PyQt"),
                        f"Direct PyQt import in {rel}:{node.lineno}",
                    )


if __name__ == "__main__":
    unittest.main()
