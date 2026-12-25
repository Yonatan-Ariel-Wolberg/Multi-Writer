"""
Comprehensive Multi-Scale Vector & Print Presets Verification Suite
(Business Card 85x55 mm -> ISO A0 Conference Poster 841x1189 mm).

Covers:
1. All 7 PhysicalMediumPreset specifications, aliases, dimensions, bleed, and optical floors.
2. scale_svg_for_medium() physical mm dimensions, viewBox preservation,
   preserveAspectRatio="xMidYMid meet", shape-rendering="geometricPrecision",
   optional 3 mm bleed expansion + crop guides, idempotency, and XXE rejection.
3. audit_svg_optical_legibility() catching undersized 4 pt business-card labels,
   10 pt A0 poster labels, hairline strokes, CSS/transform downscaling, and passing
   optically compliant artwork.
4. Pure-stdlib read_image_dimensions() (PNG IHDR, JPEG SOF0 & SOF2, GIF, BMP)
   and check_effective_raster_dpi() PASS/WARN/FAIL preflight.
5. PublicationPlotterEngine + apply_medium_preset_rcparams() 1-parameter targeting
   from business_card through iso_a0_poster with guaranteed Type-42 PDF, SVG
   passing optical audit, and 600-DPI PNG pHYs verification.
6. Upgrade of notebook_kernel.py and quarto_slides.py: ZERO remaining dpi=150
   print defaults, vector SVG preference, and 600-DPI PNG fallback verification.
7. Strict AST & commercial hygiene across all 5 owned files.
"""

from __future__ import annotations

import ast
import base64
import importlib.util
import io
import os
import pathlib
import re
import struct
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zlib

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.data_studio.notebook_kernel import (
    PersistentPythonKernel,
    render_outputs_to_html,
)
from multi_writer.data_studio.publication_plotter import (
    MATPLOTLIB_AVAILABLE,
    PanelSpec,
    PublicationPlotConfig,
    PublicationPlotterEngine,
)
from multi_writer.data_studio.vector_scale_presets import (
    PHYSICAL_MEDIUM_PRESETS,
    PhysicalMediumPreset,
    apply_medium_preset_rcparams,
    audit_svg_optical_legibility,
    check_effective_raster_dpi,
    get_medium_preset,
    list_medium_presets,
    read_image_dimensions,
    scale_svg_for_medium,
)
from multi_writer.export.quarto_slides import execute_code_chunks


def _make_minimal_png_bytes(width: int, height: int) -> bytes:
    """Build a valid minimal PNG binary payload with exact IHDR dimensions (pure stdlib)."""
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ihdr_crc = zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF
    ihdr = struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + struct.pack(">I", ihdr_crc)
    # 1x1 tiny zlib stream is enough for header parser tests; use minimal valid IEND
    idat_data = zlib.compress(b"\x00")
    idat_crc = zlib.crc32(b"IDAT" + idat_data) & 0xFFFFFFFF
    idat = struct.pack(">I", len(idat_data)) + b"IDAT" + idat_data + struct.pack(">I", idat_crc)
    iend_crc = zlib.crc32(b"IEND") & 0xFFFFFFFF
    iend = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", iend_crc)
    return sig + ihdr + idat + iend


def _make_minimal_jpeg_bytes(width: int, height: int, sof_marker: int = 0xC0) -> bytes:
    """Build a valid minimal JPEG header containing APP0 + SOF0/SOF2 frame dimensions."""
    app0_body = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    app0 = b"\xff\xe0" + struct.pack(">H", len(app0_body) + 2) + app0_body
    # SOF segment: precision(1) + height(2) + width(2) + components(1) + comp_spec(3)
    sof_body = struct.pack(">BHHBBBB", 8, height, width, 1, 1, 0x11, 0)
    sof = bytes([0xFF, sof_marker]) + struct.pack(">H", len(sof_body) + 2) + sof_body
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


def _make_minimal_gif_bytes(width: int, height: int) -> bytes:
    return b"GIF89a" + struct.pack("<HHBBB", width, height, 0, 0, 0) + b"\x3b"


def _make_minimal_bmp_bytes(width: int, height: int, top_down: bool = False, core_header: bool = False) -> bytes:
    if core_header:
        dib = struct.pack("<IHHHH", 12, width, height, 1, 24)
    else:
        signed_h = -height if top_down else height
        dib = struct.pack("<IiiHHIIiiII", 40, width, signed_h, 1, 24, 0, 0, 2835, 2835, 0, 0)
    file_size = 14 + len(dib)
    hdr = b"BM" + struct.pack("<IHHI", file_size, 0, 0, 14 + len(dib))
    return hdr + dib


def _read_png_phys_dpi(png_bytes: bytes) -> float:
    """Read embedded horizontal DPI from PNG pHYs chunk."""
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    pos = 8
    n = len(png_bytes)
    while pos + 12 <= n:
        length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        ctype = png_bytes[pos + 4 : pos + 8]
        if ctype == b"pHYs" and length == 9:
            ppm_x, _ppm_y, unit = struct.unpack(">IIB", png_bytes[pos + 8 : pos + 17])
            assert unit == 1
            return ppm_x * 0.0254
        pos += 12 + length
    raise AssertionError("PNG missing pHYs chunk")


class TestPhysicalMediumPresetsCatalog(unittest.TestCase):
    """Verify all 7 target physical medium presets and exact optical/geometric specs."""

    def test_all_seven_presets_exist_with_exact_specs(self):
        expected_ids = (
            "business_card",
            "journal_single_col",
            "journal_double_col",
            "a4_thesis",
            "slide_16x9",
            "iso_a1_poster",
            "iso_a0_poster",
        )
        self.assertEqual(tuple(PHYSICAL_MEDIUM_PRESETS.keys()), expected_ids)
        self.assertEqual(len(list_medium_presets()), 7)

        bc = get_medium_preset("business_card")
        self.assertIsInstance(bc, PhysicalMediumPreset)
        self.assertEqual((bc.width_mm, bc.height_mm, bc.bleed_mm), (85.0, 55.0, 3.0))
        self.assertEqual((bc.width_with_bleed_mm, bc.height_with_bleed_mm), (91.0, 61.0))
        self.assertEqual((bc.min_body_font_pt, bc.min_title_font_pt, bc.min_stroke_pt), (6.5, 8.5, 0.5))
        self.assertEqual((bc.raster_target_dpi, bc.min_effective_dpi), (600, 300))

        j1 = get_medium_preset("journal_single_col")
        self.assertEqual((j1.width_mm, j1.height_mm, j1.bleed_mm), (89.0, 68.0, 0.0))
        self.assertEqual((j1.min_body_font_pt, j1.min_title_font_pt, j1.min_stroke_pt), (7.0, 9.0, 0.5))
        self.assertEqual((j1.raster_target_dpi, j1.min_effective_dpi), (600, 300))

        j2 = get_medium_preset("journal_double_col")
        self.assertEqual((j2.width_mm, j2.height_mm, j2.bleed_mm), (183.0, 120.0, 0.0))
        self.assertEqual((j2.min_body_font_pt, j2.min_title_font_pt, j2.min_stroke_pt), (7.5, 10.0, 0.6))
        self.assertEqual((j2.raster_target_dpi, j2.min_effective_dpi), (600, 300))

        a4 = get_medium_preset("a4_thesis")
        self.assertEqual((a4.width_mm, a4.height_mm, a4.bleed_mm), (160.0, 110.0, 0.0))
        self.assertEqual((a4.full_page_width_mm, a4.full_page_height_mm), (210.0, 297.0))
        self.assertEqual((a4.min_body_font_pt, a4.min_title_font_pt, a4.min_stroke_pt), (8.0, 11.0, 0.75))
        self.assertEqual((a4.raster_target_dpi, a4.min_effective_dpi), (600, 300))

        sl = get_medium_preset("slide_16x9")
        self.assertAlmostEqual(sl.width_mm, 338.67, places=2)
        self.assertAlmostEqual(sl.height_mm, 190.5, places=2)
        self.assertAlmostEqual(sl.width_in, 13.3335, places=2)
        self.assertAlmostEqual(sl.height_in, 7.5, places=2)
        self.assertEqual((sl.bleed_mm, sl.min_body_font_pt, sl.min_title_font_pt, sl.min_stroke_pt), (0.0, 14.0, 24.0, 1.25))
        self.assertEqual((sl.raster_target_dpi, sl.min_effective_dpi), (300, 150))

        a1 = get_medium_preset("iso_a1_poster")
        self.assertEqual((a1.width_mm, a1.height_mm, a1.bleed_mm), (594.0, 841.0, 3.0))
        self.assertEqual((a1.min_body_font_pt, a1.min_title_font_pt, a1.min_stroke_pt), (20.0, 56.0, 1.5))
        self.assertEqual((a1.raster_target_dpi, a1.min_effective_dpi), (300, 150))

        a0 = get_medium_preset("iso_a0_poster")
        self.assertEqual((a0.width_mm, a0.height_mm, a0.bleed_mm), (841.0, 1189.0, 3.0))
        self.assertEqual((a0.width_with_bleed_mm, a0.height_with_bleed_mm), (847.0, 1195.0))
        self.assertEqual((a0.min_body_font_pt, a0.min_title_font_pt, a0.min_stroke_pt), (24.0, 72.0, 2.0))
        self.assertEqual((a0.raster_target_dpi, a0.min_effective_dpi), (300, 150))
        self.assertAlmostEqual(a0.viewing_distance_m, 1.5, places=2)

        # Common aliases resolve cleanly and unknown IDs raise ValueError
        self.assertEqual(get_medium_preset("a0_poster").medium_id, "iso_a0_poster")
        self.assertEqual(get_medium_preset("card").medium_id, "business_card")
        self.assertEqual(get_medium_preset("beamer_16x9").medium_id, "slide_16x9")
        with self.assertRaises(ValueError):
            get_medium_preset("nonexistent_medium_xyz")


class TestSvgScalingAndOpticalLegibilityAudit(unittest.TestCase):
    """Verify physical mm scaling, bleed boxes, preserveAspectRatio, and optical floor checks."""

    def test_scale_svg_for_all_seven_media_and_bleed_idempotency(self):
        base_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
            '<rect x="5" y="5" width="190" height="90" fill="#0072B2" stroke="#111827" stroke-width="2"/>'
            "</svg>"
        )
        for mid, preset in PHYSICAL_MEDIUM_PRESETS.items():
            with self.subTest(medium=mid, include_bleed=False):
                scaled = scale_svg_for_medium(base_svg, mid, include_bleed=False)
                root = ET.fromstring(scaled.encode("utf-8"))
                self.assertEqual(root.attrib.get("width"), f"{preset.width_mm:.2f}mm")
                self.assertEqual(root.attrib.get("height"), f"{preset.height_mm:.2f}mm")
                self.assertEqual(root.attrib.get("preserveAspectRatio"), "xMidYMid meet")
                self.assertEqual(root.attrib.get("shape-rendering"), "geometricPrecision")
                self.assertEqual(root.attrib.get("viewBox"), "0.0000 0.0000 200.0000 100.0000")
                self.assertEqual(root.attrib.get("data-medium"), mid)
                self.assertEqual(root.attrib.get("data-bleed-mm"), "0.00")

            with self.subTest(medium=mid, include_bleed=True):
                scaled_bleed = scale_svg_for_medium(base_svg, mid, include_bleed=True)
                root_b = ET.fromstring(scaled_bleed.encode("utf-8"))
                self.assertEqual(root_b.attrib.get("width"), f"{preset.width_with_bleed_mm:.2f}mm")
                self.assertEqual(root_b.attrib.get("height"), f"{preset.height_with_bleed_mm:.2f}mm")
                self.assertEqual(root_b.attrib.get("preserveAspectRatio"), "xMidYMid meet")
                self.assertEqual(root_b.attrib.get("shape-rendering"), "geometricPrecision")
                if preset.bleed_mm > 0.0:
                    self.assertIn("mw-bleed-crop-guides", scaled_bleed)
                    self.assertIn("mw-crop-mark", scaled_bleed)
                    # Calling scale_svg_for_medium a second time must be idempotent (no double bleed!)
                    rescaled = scale_svg_for_medium(scaled_bleed, mid, include_bleed=True)
                    root_b2 = ET.fromstring(rescaled.encode("utf-8"))
                    self.assertEqual(root_b2.attrib.get("width"), root_b.attrib.get("width"))
                    self.assertEqual(root_b2.attrib.get("height"), root_b.attrib.get("height"))
                    self.assertEqual(root_b2.attrib.get("viewBox"), root_b.attrib.get("viewBox"))
                else:
                    self.assertNotIn("mw-bleed-crop-guides", scaled_bleed)

    def test_scale_svg_rejects_xxe_doctype_and_entity(self):
        xxe_svg = '<!DOCTYPE svg [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><svg xmlns="http://www.w3.org/2000/svg"/>'
        with self.assertRaises(ValueError):
            scale_svg_for_medium(xxe_svg, "business_card")
        with self.assertRaises(ValueError):
            audit_svg_optical_legibility(xxe_svg, "business_card")

    def test_audit_catches_4pt_on_business_card_and_10pt_on_a0_poster(self):
        # 1. Undersized 4 pt label + 0.2 pt hairline on Business Card (floors: 6.5 pt body, 0.5 pt stroke)
        tiny_card_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="85mm" height="55mm" viewBox="0 0 240.94 155.91">'
            '<text id="phone" x="10" y="20" font-size="4pt">Tel: +27 11 000 0000</text>'
            '<line id="hairline" x1="5" y1="30" x2="230" y2="30" stroke="#000000" stroke-width="0.2pt"/>'
            "</svg>"
        )
        rep_card = audit_svg_optical_legibility(tiny_card_svg, "business_card")
        self.assertFalse(rep_card.passed)
        self.assertEqual(rep_card.status, "FAIL")
        self.assertGreaterEqual(len(rep_card.font_violations), 1)
        self.assertAlmostEqual(rep_card.font_violations[0].observed_pt, 4.0, places=2)
        self.assertEqual(rep_card.font_violations[0].required_min_pt, 6.5)
        self.assertGreaterEqual(len(rep_card.stroke_violations), 1)
        self.assertAlmostEqual(rep_card.stroke_violations[0].observed_pt, 0.2, places=2)

        # 2. Undersized 10 pt label + 0.8 pt stroke on ISO A0 Poster (floors: 24 pt body, 72 pt title, 2.0 pt stroke)
        tiny_a0_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="841mm" height="1189mm" viewBox="0 0 2383.94 3370.39">'
            '<text id="poster-title" class="title" x="100" y="150" font-size="36pt">Poster Title Too Small</text>'
            '<text id="caption" x="100" y="300" style="font: 10px \'DejaVu Sans\'">Tiny 10 pt Poster Text</text>'
            '<path id="axis" d="M 100 400 L 2000 400" stroke="#1E293B" stroke-width="0.8"/>'
            "</svg>"
        )
        rep_a0 = audit_svg_optical_legibility(tiny_a0_svg, "iso_a0_poster")
        self.assertFalse(rep_a0.passed)
        self.assertEqual(rep_a0.status, "FAIL")
        kinds = {v.kind for v in rep_a0.font_violations}
        self.assertIn("title_font_size", kinds)
        self.assertIn("font_size", kinds)
        self.assertAlmostEqual(rep_a0.observed_min_font_pt, 10.0, delta=0.05)
        self.assertEqual(len(rep_a0.stroke_violations), 1)
        self.assertAlmostEqual(rep_a0.stroke_violations[0].observed_pt, 0.8, delta=0.05)

        # 3. Downscale trap: 170mm figure with 8pt text shrunk onto 85mm business card -> 4pt effective -> FAIL!
        downscale_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="170mm" height="110mm" viewBox="0 0 481.89 311.81">'
            '<text x="20" y="40" style="font: 8px \'DejaVu Sans\'">Shrunk Label</text>'
            "</svg>"
        )
        rep_shrunk = audit_svg_optical_legibility(downscale_svg, "business_card")
        self.assertFalse(rep_shrunk.passed)
        self.assertAlmostEqual(rep_shrunk.observed_min_font_pt, 4.0, delta=0.05)

        # 4. Compliant A0 Poster scaled with 3 mm bleed MUST PASS (crop guides excluded from hairline audit!)
        good_a0_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2383.94 3370.39">'
            '<text id="main-title" class="title" x="120" y="180" font-size="76pt">ISO A0 Conference Poster</text>'
            '<text id="body-copy" x="120" y="340" font-size="28pt">Readable from 1.5 m distance</text>'
            '<line x1="120" y1="400" x2="2200" y2="400" stroke="#0072B2" stroke-width="2.5pt"/>'
            "</svg>"
        )
        good_a0_bleed = scale_svg_for_medium(good_a0_svg, "iso_a0_poster", include_bleed=True)
        rep_good = audit_svg_optical_legibility(good_a0_bleed, "iso_a0_poster")
        self.assertTrue(rep_good.passed, rep_good.to_dict())
        self.assertEqual(rep_good.status, "PASS")
        self.assertEqual(rep_good.font_violations, [])
        self.assertEqual(rep_good.stroke_violations, [])


class TestEffectiveRasterDpiPreflight(unittest.TestCase):
    """Verify pure-stdlib PNG/JPEG/GIF/BMP header parsing and effective-DPI PASS/WARN/FAIL."""

    def test_pure_stdlib_header_dimension_reader_all_four_formats(self):
        self.assertEqual(read_image_dimensions(_make_minimal_png_bytes(2048, 1280)), (2048, 1280, "PNG"))
        self.assertEqual(read_image_dimensions(_make_minimal_jpeg_bytes(4000, 3000, 0xC0)), (4000, 3000, "JPEG"))
        self.assertEqual(read_image_dimensions(_make_minimal_jpeg_bytes(1920, 1080, 0xC2)), (1920, 1080, "JPEG"))
        self.assertEqual(read_image_dimensions(_make_minimal_gif_bytes(640, 480)), (640, 480, "GIF"))
        self.assertEqual(read_image_dimensions(_make_minimal_bmp_bytes(1024, 768, top_down=False)), (1024, 768, "BMP"))
        self.assertEqual(read_image_dimensions(_make_minimal_bmp_bytes(800, 600, top_down=True)), (800, 600, "BMP"))
        self.assertEqual(read_image_dimensions(_make_minimal_bmp_bytes(320, 240, core_header=True)), (320, 240, "BMP"))

        with self.assertRaises(ValueError):
            read_image_dimensions(b"NOT_AN_IMAGE_HEADER_BYTES")

    def test_effective_dpi_pass_warn_fail_business_card_and_iso_a0(self):
        # 1. High-res PNG on business card (85x55 mm -> 2010x1300 px = ~600 DPI -> PASS)
        hi_card_png = _make_minimal_png_bytes(2010, 1300)
        r_pass_card = check_effective_raster_dpi(hi_card_png, 85.0, 55.0, "business_card")
        self.assertEqual(r_pass_card.status, "PASS")
        self.assertTrue(r_pass_card.passed)
        self.assertTrue(r_pass_card.is_optimal)
        self.assertEqual(r_pass_card.image_format, "PNG")
        self.assertGreaterEqual(r_pass_card.effective_dpi, 600.0)

        # 2. Borderline PNG on business card (~350 DPI: meets 300 floor, below 600 optimal -> WARN)
        mid_card_png = _make_minimal_png_bytes(1180, 765)
        r_warn_card = check_effective_raster_dpi(mid_card_png, 85.0, 55.0, "business_card")
        self.assertEqual(r_warn_card.status, "WARN")
        self.assertTrue(r_warn_card.passed)
        self.assertFalse(r_warn_card.is_optimal)
        self.assertGreaterEqual(r_warn_card.effective_dpi, 300.0)
        self.assertLess(r_warn_card.effective_dpi, 600.0)

        # 3. Blurry PNG on business card (<300 DPI -> FAIL)
        low_card_png = _make_minimal_png_bytes(500, 320)
        r_fail_card = check_effective_raster_dpi(low_card_png, 85.0, 55.0, "business_card")
        self.assertEqual(r_fail_card.status, "FAIL")
        self.assertFalse(r_fail_card.passed)
        self.assertLess(r_fail_card.effective_dpi, 300.0)

        # 4. Blurry 300x200 px PNG placed at ISO A0 width (841x1189 mm -> ~4.3 DPI < 150 -> FAIL!)
        blurry_a0_png = _make_minimal_png_bytes(300, 200)
        r_fail_a0 = check_effective_raster_dpi(blurry_a0_png, 841.0, 1189.0, "iso_a0_poster")
        self.assertEqual(r_fail_a0.status, "FAIL")
        self.assertFalse(r_fail_a0.passed)
        self.assertLess(r_fail_a0.effective_dpi, 15.0)
        self.assertIn("blurry", r_fail_a0.message.lower())

        # 5. High-res 10000x14100 PNG on ISO A0 (841x1189 mm -> ~301 DPI -> PASS!)
        hi_a0_png = _make_minimal_png_bytes(10000, 14100)
        r_pass_a0 = check_effective_raster_dpi(hi_a0_png, 841.0, 1189.0, "iso_a0_poster")
        self.assertEqual(r_pass_a0.status, "PASS")
        self.assertTrue(r_pass_a0.passed)
        self.assertGreaterEqual(r_pass_a0.effective_dpi, 300.0)

        # 6. Tuple dims + non-finite input guard
        r_tuple = check_effective_raster_dpi((5000, 7070), 841.0, 1189.0, "iso_a0_poster")
        self.assertEqual(r_tuple.status, "WARN")
        self.assertTrue(r_tuple.passed)
        with self.assertRaises(ValueError):
            check_effective_raster_dpi((300, 200), float("nan"), 100.0, "business_card")


class TestPublicationPlotterMediumPresetIntegration(unittest.TestCase):
    """Verify 1-parameter medium_preset wiring in PublicationPlotterEngine across Business Card -> ISO A0."""

    def test_apply_medium_preset_rcparams_guarantees_type42_and_floors(self):
        for mid, preset in PHYSICAL_MEDIUM_PRESETS.items():
            rc = apply_medium_preset_rcparams(mid)
            self.assertEqual(rc["pdf.fonttype"], 42)
            self.assertEqual(rc["ps.fonttype"], 42)
            self.assertEqual(rc["svg.fonttype"], "none")
            self.assertGreaterEqual(rc["font.size"], preset.min_body_font_pt)
            self.assertGreaterEqual(rc["axes.titlesize"], preset.min_title_font_pt)
            self.assertGreaterEqual(rc["axes.linewidth"], preset.min_stroke_pt)
            self.assertAlmostEqual(rc["figure.figsize"][0], preset.width_in, places=3)
            self.assertAlmostEqual(rc["figure.figsize"][1], preset.height_in, places=3)

    def test_plotter_targets_business_card_to_iso_a0_svg_type42_pdf_and_600dpi_png(self):
        if not MATPLOTLIB_AVAILABLE:
            self.skipTest("Matplotlib unavailable")
        import matplotlib.pyplot as plt

        ds = TabularDataset(
            "CohortF1",
            ["Caller", "F1"],
            [["CANOES", 0.85], ["ExomeDepth", 0.91], ["GATK-gCNV", 0.95]],
        )

        for mid in ("business_card", "journal_single_col", "a4_thesis", "slide_16x9", "iso_a0_poster"):
            preset = get_medium_preset(mid)
            cfg = PublicationPlotConfig(
                chart_type="bar",
                x_col="Caller",
                y_col="F1",
                agg_func="mean",
                title=f"Caller F1 ({mid})",
                medium_preset=mid,
            )

            # 1. Pure vector SVG at exact physical mm size passing optical legibility audit!
            svg = PublicationPlotterEngine.render_svg(ds, cfg)
            root = ET.fromstring(svg.encode("utf-8"))
            self.assertEqual(root.attrib.get("width"), f"{preset.width_mm:.2f}mm")
            self.assertEqual(root.attrib.get("height"), f"{preset.height_mm:.2f}mm")
            self.assertEqual(root.attrib.get("preserveAspectRatio"), "xMidYMid meet")
            self.assertEqual(root.attrib.get("shape-rendering"), "geometricPrecision")
            audit = audit_svg_optical_legibility(svg, mid)
            self.assertTrue(audit.passed, f"[{mid}] optical audit failed: {audit.to_dict()}")

            # 2. Type-42 TrueType PDF (zero /Type3 bitmap fonts!)
            pdf_bytes = PublicationPlotterEngine.render_pdf_bytes(ds, cfg)
            self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
            self.assertNotIn(b"/Type3", pdf_bytes)

            # 3. 600-DPI PNG on print/slide media (with safe OOM guard on huge A0)
            if mid in ("business_card", "journal_single_col", "a4_thesis"):
                png_bytes = PublicationPlotterEngine.render_png_bytes(ds, cfg, dpi=600)
                self.assertAlmostEqual(_read_png_phys_dpi(png_bytes), 600.0, delta=2.0)

        # Bleed export on Business Card -> 91.00 x 61.00 mm + optical audit still passes!
        svg_bc_bleed = PublicationPlotterEngine.render_svg(
            ds,
            PublicationPlotConfig("bar", "Caller", "F1", title="Card Bleed"),
            medium_preset="business_card",
            include_bleed=True,
        )
        root_b = ET.fromstring(svg_bc_bleed.encode("utf-8"))
        self.assertEqual(root_b.attrib.get("width"), "91.00mm")
        self.assertEqual(root_b.attrib.get("height"), "61.00mm")
        self.assertTrue(audit_svg_optical_legibility(svg_bc_bleed, "business_card").passed)

        # Multi-panel ISO A0 composite using 1 parameter medium_preset="iso_a0_poster"
        panels = [
            PanelSpec(ds, PublicationPlotConfig("bar", "Caller", "F1", title="Panel A"), label="A"),
            PanelSpec(ds, PublicationPlotConfig("horizontal_bar", "Caller", "F1", title="Panel B"), label="B"),
        ]
        a0_mp_svg = PublicationPlotterEngine.render_multi_panel(
            panels,
            layout="1x2",
            suptitle="ISO A0 Multi-Panel Composite",
            medium_preset="iso_a0_poster",
        )
        root_mp = ET.fromstring(a0_mp_svg.encode("utf-8"))
        self.assertEqual(root_mp.attrib.get("width"), "841.00mm")
        self.assertEqual(root_mp.attrib.get("height"), "1189.00mm")
        self.assertTrue(audit_svg_optical_legibility(a0_mp_svg, "iso_a0_poster").passed)

        # Zero leaked Matplotlib figures
        self.assertEqual(plt.get_fignums(), [])


class TestZeroDpi150UpgradesAndHygiene(unittest.TestCase):
    """Verify ZERO dpi=150 print defaults, live SVG+600DPI notebook/quarto capture, and AST hygiene."""

    OWNED_FILES = (
        "multi_writer/data_studio/vector_scale_presets.py",
        "multi_writer/data_studio/notebook_kernel.py",
        "multi_writer/export/quarto_slides.py",
        "multi_writer/data_studio/publication_plotter.py",
        "tests/test_vector_scale_presets.py",
    )

    def test_zero_remaining_dpi_150_defaults_in_notebook_quarto_and_plotter(self):
        for rel in (
            "multi_writer/data_studio/notebook_kernel.py",
            "multi_writer/export/quarto_slides.py",
            "multi_writer/data_studio/publication_plotter.py",
            "multi_writer/data_studio/vector_scale_presets.py",
        ):
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIsNone(
                re.search(r"\bdpi\s*=\s*150\b", src),
                f"Legacy dpi=150 default still present in {rel}",
            )

    def test_notebook_kernel_emits_svg_preferred_and_600dpi_png_fallback(self):
        if importlib.util.find_spec("matplotlib") is None:
            self.skipTest("Matplotlib unavailable")
        kernel = PersistentPythonKernel()
        try:
            res = kernel.execute(
                "import matplotlib.pyplot as plt\n"
                "fig, ax = plt.subplots(figsize=(3.5, 2.2))\n"
                "ax.plot([1, 2, 3], [0.82, 0.91, 0.96])\n"
                "ax.set_title('Vector Kernel Figure')\n",
                timeout_sec=60.0,
            )
            self.assertTrue(res["ok"], res.get("error"))
            disp = [o for o in res["outputs"] if o["output_type"] == "display_data"]
            self.assertEqual(len(disp), 1)
            data = disp[0]["data"]
            meta = disp[0]["metadata"]

            # Vector SVG present and preferred
            self.assertIn("image/svg+xml", data)
            self.assertIn("<svg", data["image/svg+xml"].lower())
            self.assertIn("Vector Kernel Figure", data["image/svg+xml"])
            self.assertEqual(meta.get("preferred_format"), "image/svg+xml")
            self.assertEqual(meta.get("pdf_fonttype"), 42)
            self.assertEqual(meta.get("svg_fonttype"), "none")
            self.assertEqual(meta.get("png_dpi"), 600)

            # PNG fallback is crisp 600 DPI
            png_bytes = base64.b64decode(data["image/png"])
            self.assertAlmostEqual(_read_png_phys_dpi(png_bytes), 600.0, delta=2.0)

            # render_outputs_to_html prefers vector SVG when both SVG and PNG exist
            html_out = render_outputs_to_html(disp)
            self.assertIn("data:image/svg+xml;base64,", html_out)
            self.assertNotIn("data:image/png;base64,", html_out)
        finally:
            kernel.stop()

    def test_quarto_code_chunks_emit_vector_svg_default_and_600dpi_png_when_requested(self):
        if importlib.util.find_spec("matplotlib") is None:
            self.skipTest("Matplotlib unavailable")
        with tempfile.TemporaryDirectory(prefix="mw_quarto_vec_") as td:
            md_svg = (
                "```{python}\n"
                "import matplotlib.pyplot as plt\n"
                "fig, ax = plt.subplots(figsize=(3.2, 2.0))\n"
                "ax.bar(['A', 'B'], [3, 5])\n"
                "```\n"
            )
            res_svg = execute_code_chunks(md_svg, allow_execute=True, work_dir=td, timeout=60)
            self.assertTrue(res_svg.executed)
            self.assertEqual(len(res_svg.figures), 1)
            self.assertTrue(res_svg.figures[0].endswith(".svg"), f"Expected vector SVG default, got {res_svg.figures}")
            svg_txt = pathlib.Path(res_svg.figures[0]).read_text(encoding="utf-8")
            ET.fromstring(svg_txt.encode("utf-8"))

            md_png = (
                "```{python}\n"
                "#| fig-format: png\n"
                "import matplotlib.pyplot as plt\n"
                "fig, ax = plt.subplots(figsize=(3.0, 2.0))\n"
                "ax.plot([0, 1], [1, 2])\n"
                "```\n"
            )
            td2 = os.path.join(td, "png_run")
            res_png = execute_code_chunks(md_png, allow_execute=True, work_dir=td2, timeout=60)
            self.assertTrue(res_png.executed)
            self.assertEqual(len(res_png.figures), 1)
            self.assertTrue(res_png.figures[0].endswith(".png"))
            png_bytes = pathlib.Path(res_png.figures[0]).read_bytes()
            self.assertAlmostEqual(_read_png_phys_dpi(png_bytes), 600.0, delta=2.0)

    def test_ast_and_commercial_hygiene_across_all_owned_files(self):
        forbidden_phi = ("EG" + "AF", "EG" + "AN", "D3" + "S")
        for rel in self.OWNED_FILES:
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            for tok in forbidden_phi:
                self.assertNotIn(tok, src, f"Forbidden PHI accession token {tok} found in {rel}")
            tree = ast.parse(src, filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                        self.fail(f"Silent except: pass in {rel}:{node.lineno}")
                if isinstance(node, ast.Import):
                    for al in node.names:
                        self.assertFalse(
                            al.name.startswith(("PyQt5", "PyQt6")),
                            f"Forbidden PyQt import in {rel}:{node.lineno}",
                        )
                if isinstance(node, ast.ImportFrom) and node.module:
                    self.assertFalse(
                        node.module.startswith(("PyQt5", "PyQt6")),
                        f"Forbidden PyQt import in {rel}:{node.lineno}",
                    )
                if not rel.startswith("tests/") and isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(
                        node.func.id,
                        ("eval", "exec"),
                        f"Forbidden {node.func.id}() in {rel}:{node.lineno}",
                    )


if __name__ == "__main__":
    unittest.main()
