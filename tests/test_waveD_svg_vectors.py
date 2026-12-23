"""
Wave D Comprehensive Regression Suite — Native OOXML SVG Vector Support
(`<asvg:svgBlip>` + 600-DPI PNG fallback in `.docx`) & `-no-shell-escape`
LaTeX SVG Staging (`prepare_svg_assets_for_latex` + `compile_overleaf_pdf`).

Verifies:
  1. `rasterize_svg_to_png()` cascade (`cairosvg` -> `rsvg-convert` -> `inkscape`
     -> `TableauPlotterEngine.export_png_600dpi()` pure-Python Pillow fallback).
  2. `convert_svg_to_pdf()` cascade (`rsvg-convert -f pdf` -> `cairosvg.svg2pdf`
     -> `inkscape --export-type=pdf`, returning `False` cleanly when none installed).
  3. `embed_svg_blip_in_docx_run()` via BOTH `compile_overleaf_docx()` (`builder.py`)
     and `ManuscriptExporter.export_docx()` / `DocxEngine.export_docx()` (`docx_export.py`):
       - `word/media/*.svg` exists in `.docx` ZIP (`zipfile.testzip() is None`)
       - `[Content_Types].xml` declares `image/svg+xml`
       - `word/document.xml` contains `<asvg:svgBlip>` with valid `r:embed` pointing
         to the `.svg` target in `word/_rels/document.xml.rels`
       - paired PNG fallback is a valid non-empty PNG readable by Pillow
       - `audit_openxml_compliance()` returns `passed: True`
       - sibling `.svg` beside `.png` is upgraded automatically while non-SVG assets
         remain untouched
  4. `prepare_svg_assets_for_latex()` + real `compile_overleaf_pdf()` (`-no-shell-escape`,
     RC=0) + `dual_compile_and_certify()`, including strict `../` and symlink LFI blocking.
  5. AST zero silent `except ...: pass` audit across all owned files.
"""

import ast
import io
import os
import pathlib
import struct
import sys
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from unittest import mock

from PIL import Image
from pypdf import PdfReader

from multi_writer.data_studio.plotter import (
    TableauPlotterEngine,
    _ensure_png_dpi_chunk,
)

from multi_writer.export.docx_export import DocxEngine
from multi_writer.export.exporter import ManuscriptExporter
from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
from multiwriter.compiler import (
    compile_overleaf_docx,
    compile_overleaf_pdf,
    discover_tex_engines,
    dual_compile_and_certify,
)
from multiwriter.docx_engine.builder import DocxBuilder
from multiwriter.docx_engine.svg_vector import (
    ASVG_NS,
    A_NS,
    R_NS,
    SVG_CONTENT_TYPE,
    SVG_EXT_URI,
    convert_svg_to_pdf,
    embed_svg_blip_in_docx_run,
    prepare_svg_assets_for_latex,
    rasterize_svg_to_png,
)


_SAMPLE_CHART_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="400" height="240" viewBox="0 0 400 240">
  <rect x="0" y="0" width="400" height="240" fill="#FFFFFF"/>
  <rect x="40" y="130" width="60" height="80" fill="#0072B2"/>
  <rect x="140" y="80" width="60" height="130" fill="#009E73"/>
  <rect x="240" y="40" width="60" height="170" fill="#D55E00"/>
  <line x1="30" y1="210" x2="360" y2="210" stroke="#1F2937" stroke-width="2"/>
  <line x1="30" y1="20" x2="30" y2="210" stroke="#1F2937" stroke-width="2"/>
  <text x="195" y="25" font-size="14" text-anchor="middle" fill="#1F2937">Vector Chart</text>
</svg>
"""

_SECOND_CHART_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200">
  <rect x="0" y="0" width="320" height="200" fill="#F8FAFC"/>
  <circle cx="100" cy="100" r="45" fill="#CC79A7"/>
  <circle cx="210" cy="100" r="35" fill="#E69F00"/>
</svg>
"""

_MINIMAL_VALID_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
    b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
    b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 120] >>\nendobj\n"
    b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n0000000058 00000 n \n0000000115 00000 n \n"
    b"trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n188\n%%EOF\n"
)


def _assert_docx_has_valid_svg_blip(testcase: unittest.TestCase, docx_path: str, expected_svg_count: int = 1) -> None:
    """Assert every ISO/IEC 29500 + Office `<asvg:svgBlip>` invariant on a generated `.docx`."""
    testcase.assertTrue(os.path.isfile(docx_path), f"Missing DOCX: {docx_path}")

    with zipfile.ZipFile(docx_path, "r") as zf:
        testcase.assertIsNone(zf.testzip(), "DOCX ZIP failed CRC integrity check")
        names = set(zf.namelist())

        svg_members = sorted(n for n in names if n.startswith("word/media/") and n.endswith(".svg"))
        testcase.assertEqual(
            len(svg_members),
            expected_svg_count,
            f"Expected {expected_svg_count} word/media/*.svg member(s), got {svg_members}",
        )

        # Every XML part must be strictly well-formed
        ct_root = ET.fromstring(zf.read("[Content_Types].xml"))
        rels_root = ET.fromstring(zf.read("word/_rels/document.xml.rels"))
        doc_root = ET.fromstring(zf.read("word/document.xml"))

        # Verify [Content_Types].xml declares image/svg+xml (via Default or Override)
        has_svg_ct = False
        for elem in ct_root:
            tag_local = elem.tag.split("}", 1)[-1]
            ctype = elem.attrib.get("ContentType", "")
            if ctype == SVG_CONTENT_TYPE:
                if tag_local == "Default" and elem.attrib.get("Extension", "").lower() == "svg":
                    has_svg_ct = True
                elif tag_local == "Override" and elem.attrib.get("PartName", "").lower().endswith(".svg"):
                    has_svg_ct = True
        testcase.assertTrue(has_svg_ct, "[Content_Types].xml does not declare image/svg+xml")

        # Map relationship IDs -> (Type, Target)
        rel_map = {}
        for rel in rels_root:
            rid = rel.attrib.get("Id")
            if rid:
                rel_map[rid] = (rel.attrib.get("Type", ""), rel.attrib.get("Target", ""))

        # Verify <a:blip> + <a:ext uri="{96DAC541-...}"><asvg:svgBlip r:embed="..."/>
        svg_blips_found = 0
        for blip in doc_root.iter(f"{{{A_NS}}}blip"):
            png_rid = blip.attrib.get(f"{{{R_NS}}}embed")
            svg_blip_el = None
            for ext in blip.findall(f"./{{{A_NS}}}extLst/{{{A_NS}}}ext"):
                if ext.attrib.get("uri") == SVG_EXT_URI:
                    cand = ext.find(f"./{{{ASVG_NS}}}svgBlip")
                    if cand is not None:
                        svg_blip_el = cand
                        break
            if svg_blip_el is None:
                continue

            svg_blips_found += 1
            # 1. Verify PNG fallback referenced by <a:blip r:embed="..."> is a valid non-empty PNG
            testcase.assertIn(png_rid, rel_map, f"Missing PNG fallback relationship {png_rid}")
            png_rtype, png_target = rel_map[png_rid]
            testcase.assertTrue(png_rtype.endswith("/image"))
            png_zip_member = f"word/{png_target.lstrip('/')}" if not png_target.startswith("word/") else png_target
            testcase.assertIn(png_zip_member, names, f"Missing PNG member {png_zip_member}")
            png_bytes = zf.read(png_zip_member)
            testcase.assertGreater(len(png_bytes), 64)
            testcase.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"), "Fallback is not a valid PNG")
            with Image.open(io.BytesIO(png_bytes)) as im:
                testcase.assertGreater(im.size[0], 10)
                testcase.assertGreater(im.size[1], 10)

            # 2. Verify <asvg:svgBlip r:embed="..."> points to an existing .svg member in word/_rels/document.xml.rels
            svg_rid = svg_blip_el.attrib.get(f"{{{R_NS}}}embed")
            testcase.assertIn(svg_rid, rel_map, f"Missing SVG relationship {svg_rid}")
            svg_rtype, svg_target = rel_map[svg_rid]
            testcase.assertTrue(svg_rtype.endswith("/image"))
            testcase.assertTrue(svg_target.lower().endswith(".svg"), f"Expected .svg target, got {svg_target}")
            svg_zip_member = f"word/{svg_target.lstrip('/')}" if not svg_target.startswith("word/") else svg_target
            testcase.assertIn(svg_zip_member, names, f"Missing SVG member {svg_zip_member}")
            svg_raw = zf.read(svg_zip_member)
            testcase.assertGreater(len(svg_raw), 20)
            svg_parsed = ET.fromstring(svg_raw)
            testcase.assertEqual(svg_parsed.tag.split("}", 1)[-1].lower(), "svg")

        testcase.assertEqual(
            svg_blips_found,
            expected_svg_count,
            f"Expected {expected_svg_count} <asvg:svgBlip> element(s), found {svg_blips_found}",
        )

    audit = audit_openxml_compliance(docx_path)
    testcase.assertTrue(audit["passed"], f"audit_openxml_compliance failed: {audit.get('findings')}")


class TestWaveDSvgVectors(unittest.TestCase):
    def test_rasterize_svg_to_png_offline_600dpi_and_cascade(self):
        with tempfile.TemporaryDirectory() as td:
            svg_p = os.path.join(td, "chart.svg")
            png_p = os.path.join(td, "chart_600dpi.png")
            with open(svg_p, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE_CHART_SVG)

            # Offline fallback path (empty PATH disables CLI converters -> Pillow/TableauPlotterEngine)
            with mock.patch.dict(os.environ, {"PATH": ""}, clear=False):
                ok = rasterize_svg_to_png(svg_p, png_p, dpi=600)
            self.assertTrue(ok)
            self.assertTrue(os.path.isfile(png_p))
            with open(png_p, "rb") as fh:
                self.assertTrue(fh.read(8) == b"\x89PNG\r\n\x1a\n")
            with Image.open(png_p) as im:
                self.assertGreater(im.size[0], 100)
                self.assertGreater(im.size[1], 100)
                # Verify rendered chart contains non-white chart pixels (not blank!)
                extrema = im.convert("RGB").getextrema()
                self.assertTrue(any(lo < 240 for lo, _ in extrema), "Rasterized SVG PNG appears blank white")

            # Invalid/missing SVG returns False cleanly
            self.assertFalse(rasterize_svg_to_png(os.path.join(td, "missing.svg"), os.path.join(td, "x.png")))

            # Verify cairosvg -> rsvg-convert -> inkscape cascade ordering
            png_bytes_buf = io.BytesIO()
            Image.new("RGB", (120, 80), (0, 114, 178)).save(png_bytes_buf, format="PNG", dpi=(600, 600))
            valid_png_bytes = png_bytes_buf.getvalue()

            fake_cairo = mock.MagicMock()
            fake_cairo.svg2png.return_value = valid_png_bytes
            png_cairo = os.path.join(td, "via_cairo.png")
            with mock.patch.dict(sys.modules, {"cairosvg": fake_cairo}):
                self.assertTrue(rasterize_svg_to_png(svg_p, png_cairo, dpi=600))
            self.assertTrue(os.path.isfile(png_cairo))
            fake_cairo.svg2png.assert_called_once()

            png_ink = os.path.join(td, "via_inkscape.png")

            def _fake_inkscape_run(cmd, **kwargs):
                for arg in cmd:
                    if arg.startswith("--export-filename="):
                        with open(arg.split("=", 1)[1], "wb") as ofh:
                            ofh.write(valid_png_bytes)
                return mock.MagicMock(returncode=0, stdout=b"", stderr=b"")

            with mock.patch.dict(sys.modules, {"cairosvg": None}):
                with mock.patch(
                    "multiwriter.docx_engine.svg_vector._which_tool",
                    side_effect=lambda n: "/usr/bin/inkscape" if n == "inkscape" else None,
                ):
                    with mock.patch("multiwriter.docx_engine.svg_vector.subprocess.run", side_effect=_fake_inkscape_run) as m_ink:
                        self.assertTrue(rasterize_svg_to_png(svg_p, png_ink, dpi=600))
                        self.assertEqual(m_ink.call_args[0][0][:2], ["/usr/bin/inkscape", "--export-type=png"])

    def test_embed_svg_blip_in_docx_run_direct_multi_image_and_pdf_sibling(self):
        from docx import Document

        with tempfile.TemporaryDirectory() as td:
            svg1 = os.path.join(td, "vec1.svg")
            svg2 = os.path.join(td, "vec2.svg")
            png1 = os.path.join(td, "vec1.png")
            png2 = os.path.join(td, "vec2.png")
            with open(svg1, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE_CHART_SVG)
            with open(svg2, "w", encoding="utf-8") as fh:
                fh.write(_SECOND_CHART_SVG)
            Image.new("RGB", (240, 144), (0, 114, 178)).save(png1, format="PNG", dpi=(600, 600))
            Image.new("RGB", (240, 150), (204, 121, 167)).save(png2, format="PNG", dpi=(600, 600))

            doc = Document()
            p = doc.add_paragraph(style="Caption")
            self.assertTrue(embed_svg_blip_in_docx_run(p.add_run(), svg1, png1, 5.0))
            self.assertTrue(embed_svg_blip_in_docx_run(p.add_run(), svg2, png2, 4.5))
            # Invalid SVG path returns False gracefully
            self.assertFalse(embed_svg_blip_in_docx_run(p.add_run(), os.path.join(td, "nope.svg"), png1, 4.0))

            direct_docx = os.path.join(td, "direct_runs.docx")
            doc.save(direct_docx)
            _assert_docx_has_valid_svg_blip(self, direct_docx, expected_svg_count=2)
            with zipfile.ZipFile(direct_docx, "r") as zf:
                self.assertIn("word/media/image_vec_1.svg", zf.namelist())
                self.assertIn("word/media/image_vec_2.svg", zf.namelist())

            # Sibling .svg beside a .pdf figure inside compile_overleaf_docx()
            pdf_proj = os.path.join(td, "pdf_sib_proj")
            figs = os.path.join(pdf_proj, "figures")
            os.makedirs(figs, exist_ok=True)
            with open(os.path.join(figs, "fig_vec.pdf"), "wb") as fh:
                fh.write(_MINIMAL_VALID_PDF)
            with open(os.path.join(figs, "fig_vec.svg"), "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE_CHART_SVG)
            tex_p = os.path.join(pdf_proj, "main.tex")
            with open(tex_p, "w", encoding="utf-8") as fh:
                fh.write(
                    r"\documentclass{article}\usepackage{graphicx}\begin{document}"
                    r"\begin{figure}\centering\includegraphics{figures/fig_vec.pdf}"
                    r"\caption{PDF figure with sibling SVG.}\end{figure}\end{document}"
                )
            pdf_sib_docx = os.path.join(td, "pdf_sib.docx")
            res = compile_overleaf_docx(tex_p, pdf_sib_docx)
            self.assertTrue(res["passed"])
            _assert_docx_has_valid_svg_blip(self, pdf_sib_docx, expected_svg_count=1)

    def test_convert_svg_to_pdf_cascade_and_clean_false_when_unavailable(self):
        with tempfile.TemporaryDirectory() as td:
            svg_p = os.path.join(td, "chart.svg")
            pdf_p = os.path.join(td, "chart.pdf")
            with open(svg_p, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE_CHART_SVG)

            # With empty PATH and no cairosvg, returns False cleanly without leaving corrupt output
            with mock.patch.dict(os.environ, {"PATH": ""}, clear=False):
                with mock.patch.dict(sys.modules, {"cairosvg": None}):
                    ok = convert_svg_to_pdf(svg_p, pdf_p)
            self.assertFalse(ok)
            self.assertFalse(os.path.exists(pdf_p))

            # Mocked cairosvg.svg2pdf stage produces a true vector PDF
            fake_cairo = mock.MagicMock()
            fake_cairo.svg2pdf.return_value = _MINIMAL_VALID_PDF
            with mock.patch.dict(os.environ, {"PATH": ""}, clear=False):
                with mock.patch.dict(sys.modules, {"cairosvg": fake_cairo}):
                    ok_cairo = convert_svg_to_pdf(svg_p, pdf_p)
            self.assertTrue(ok_cairo)
            self.assertTrue(os.path.isfile(pdf_p))
            with open(pdf_p, "rb") as fh:
                self.assertTrue(fh.read(5) == b"%PDF-")

            # Mocked rsvg-convert CLI stage takes priority over cairosvg
            pdf_rsvg = os.path.join(td, "chart_rsvg.pdf")

            def _fake_rsvg_run(cmd, **kwargs):
                out_idx = cmd.index("-o") + 1
                with open(cmd[out_idx], "wb") as ofh:
                    ofh.write(_MINIMAL_VALID_PDF)
                return mock.MagicMock(returncode=0, stdout=b"", stderr=b"")

            with mock.patch("multiwriter.docx_engine.svg_vector._which_tool", side_effect=lambda n: "/usr/bin/rsvg-convert" if n == "rsvg-convert" else None):
                with mock.patch("multiwriter.docx_engine.svg_vector.subprocess.run", side_effect=_fake_rsvg_run) as m_run:
                    self.assertTrue(convert_svg_to_pdf(svg_p, pdf_rsvg))
                    called_cmd = m_run.call_args[0][0]
                    self.assertEqual(called_cmd[:3], ["/usr/bin/rsvg-convert", "-f", "pdf"])

    def test_compile_overleaf_docx_embeds_native_svg_blip_direct_and_sibling(self):
        with tempfile.TemporaryDirectory() as td:
            fig_dir = os.path.join(td, "figures")
            os.makedirs(fig_dir, exist_ok=True)
            svg1 = os.path.join(fig_dir, "direct_chart.svg")
            svg2 = os.path.join(fig_dir, "paired_chart.svg")
            png2 = os.path.join(fig_dir, "paired_chart.png")
            png_only = os.path.join(fig_dir, "plain_raster.png")
            with open(svg1, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE_CHART_SVG)
            with open(svg2, "w", encoding="utf-8") as fh:
                fh.write(_SECOND_CHART_SVG)
            Image.new("RGB", (320, 200), (0, 114, 178)).save(png2, format="PNG", dpi=(600, 600))
            Image.new("RGB", (240, 160), (15, 118, 110)).save(png_only, format="PNG", dpi=(300, 300))

            tex_path = os.path.join(td, "main.tex")
            with open(tex_path, "w", encoding="utf-8") as fh:
                fh.write(
                    r"""\documentclass[11pt,a4paper]{article}
\usepackage{graphicx}
\title{Native SVG Vector Test}
\author{Multi-Writer Suite}
\begin{document}
\maketitle
\section{Vector Figures}
This document embeds a direct SVG figure, a PNG paired with a sibling SVG, and a raster-only PNG.

\begin{figure}[htbp]
  \centering
  \includegraphics[width=0.8\linewidth]{figures/direct_chart.svg}
  \caption{Direct SVG figure embedded as native OOXML vector.}
  \label{fig:direct}
\end{figure}

\begin{figure}[htbp]
  \centering
  \includegraphics[width=0.8\linewidth]{figures/paired_chart.png}
  \caption{Paired PNG figure automatically upgraded via sibling SVG.}
  \label{fig:paired}
\end{figure}

\begin{figure}[htbp]
  \centering
  \includegraphics[width=0.7\linewidth]{figures/plain_raster.png}
  \caption{Plain raster-only figure preserved without SVG.}
  \label{fig:raster}
\end{figure}
\end{document}
"""
                )

            out_docx = os.path.join(td, "output.docx")
            res = compile_overleaf_docx(tex_path, out_docx)
            self.assertTrue(res["passed"])
            # 2 SVG figures (direct + sibling-upgraded), while plain_raster.png stays raster-only!
            _assert_docx_has_valid_svg_blip(self, out_docx, expected_svg_count=2)

            # Verify plain_raster.png still exists cleanly as a 3rd raster media part
            with zipfile.ZipFile(out_docx, "r") as zf:
                png_members = [n for n in zf.namelist() if n.startswith("word/media/") and n.endswith(".png")]
                self.assertEqual(len(png_members), 3)

    def test_builder_resolve_figure_path_svg_lfi_containment(self):
        with tempfile.TemporaryDirectory() as outer:
            proj = os.path.join(outer, "project")
            figs = os.path.join(proj, "figures")
            os.makedirs(figs, exist_ok=True)

            inside_svg = os.path.join(figs, "ok.svg")
            outside_svg = os.path.join(outer, "secret.svg")
            with open(inside_svg, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE_CHART_SVG)
            with open(outside_svg, "w", encoding="utf-8") as fh:
                fh.write(_SECOND_CHART_SVG)

            symlink_escape = os.path.join(figs, "escape_link.svg")
            try:
                os.symlink(outside_svg, symlink_escape)
                has_symlink = True
            except (OSError, NotImplementedError):
                has_symlink = False

            builder = DocxBuilder(project_root=proj)
            try:
                self.assertEqual(
                    os.path.realpath(builder.resolve_figure_path("figures/ok.svg")),
                    os.path.realpath(inside_svg),
                )
                # Extension-less fallback finds .svg when no .pdf/.png exists
                self.assertEqual(
                    os.path.realpath(builder.resolve_figure_path("figures/ok")),
                    os.path.realpath(inside_svg),
                )
                # LFI escapes strictly blocked
                self.assertIsNone(builder.resolve_figure_path("../secret.svg"))
                self.assertIsNone(builder.resolve_figure_path(outside_svg))
                if has_symlink:
                    self.assertIsNone(builder.resolve_figure_path("figures/escape_link.svg"))
            finally:
                builder.cleanup()

    def test_manuscript_exporter_docx_embeds_native_svg_blip_and_blocks_lfi(self):
        with tempfile.TemporaryDirectory() as outer:
            proj = os.path.join(outer, "proj")
            figs = os.path.join(proj, "figures")
            os.makedirs(figs, exist_ok=True)

            svg_direct = os.path.join(figs, "plot_direct.svg")
            svg_sib = os.path.join(figs, "plot_paired.svg")
            png_sib = os.path.join(figs, "plot_paired.png")
            outside_svg = os.path.join(outer, "escape.svg")
            with open(svg_direct, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE_CHART_SVG)
            with open(svg_sib, "w", encoding="utf-8") as fh:
                fh.write(_SECOND_CHART_SVG)
            with open(outside_svg, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE_CHART_SVG)
            Image.new("RGB", (300, 180), (0, 158, 115)).save(png_sib, format="PNG", dpi=(600, 600))

            md = (
                "# Empirical Vector Results\n\n"
                "Below are two publication-grade vector figures.\n\n"
                "![Direct Vector Plot](figures/plot_direct.svg)\n\n"
                "![Paired Vector Plot](figures/plot_paired.png)\n\n"
                "![Blocked Escape](../escape.svg)\n\n"
                f"![Blocked Absolute]({outside_svg})\n\n"
                "Concluding paragraph with consistent Georgia body prose.\n"
            )

            out_docx = os.path.join(proj, "manuscript.docx")
            saved = ManuscriptExporter.export_docx(
                md,
                out_docx,
                title="Vector Manuscript",
                author="Researcher",
            )
            self.assertEqual(saved, out_docx)
            # Exactly 2 contained SVG figures embedded; both LFI attempts blocked!
            _assert_docx_has_valid_svg_blip(self, out_docx, expected_svg_count=2)

            # Also verify pure-Python OOXML path (triggered by comments/track changes) embeds native <asvg:svgBlip>
            out_pure = os.path.join(proj, "reviewed_manuscript.docx")
            DocxEngine.export_docx(
                md,
                out_pure,
                title="Reviewed Vector Manuscript",
                author="Researcher",
                comments=[{"anchor": "Concluding paragraph", "text": "Great vector quality."}],
            )
            _assert_docx_has_valid_svg_blip(self, out_pure, expected_svg_count=2)

    def test_prepare_svg_assets_for_latex_blocks_lfi_and_compiles_real_pdflatex_no_shell_escape(self):
        with tempfile.TemporaryDirectory() as outer:
            proj = os.path.join(outer, "latex_proj")
            figs = os.path.join(proj, "figures")
            os.makedirs(figs, exist_ok=True)

            chart_svg = os.path.join(figs, "chart.svg")
            outside_svg = os.path.join(outer, "escape.svg")
            with open(chart_svg, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE_CHART_SVG)
            with open(outside_svg, "w", encoding="utf-8") as fh:
                fh.write(_SECOND_CHART_SVG)

            symlink_escape = os.path.join(figs, "symlink_escape.svg")
            try:
                os.symlink(outside_svg, symlink_escape)
                has_symlink = True
            except (OSError, NotImplementedError):
                has_symlink = False

            # 1. Unit-test prepare_svg_assets_for_latex() LFI containment directly on an isolated staging copy
            stage_lfi = os.path.join(outer, "stage_lfi")
            os.makedirs(os.path.join(stage_lfi, "figures"), exist_ok=True)
            with open(os.path.join(stage_lfi, "figures", "chart.svg"), "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE_CHART_SVG)
            if has_symlink:
                os.symlink(outside_svg, os.path.join(stage_lfi, "figures", "symlink_escape.svg"))
            lfi_tex = os.path.join(stage_lfi, "lfi.tex")
            with open(lfi_tex, "w", encoding="utf-8") as fh:
                fh.write(
                    r"\includegraphics[width=0.8\linewidth]{figures/chart.svg}" "\n"
                    r"\includegraphics{../escape.svg}" "\n"
                    f"\\includegraphics{{{outside_svg}}}\n"
                    r"\includegraphics{figures/symlink_escape.svg}" "\n"
                    r"% \includegraphics{figures/commented.svg}" "\n"
                )

            converted = prepare_svg_assets_for_latex(stage_lfi)
            self.assertIn("figures/chart.svg", converted)
            self.assertTrue(converted["figures/chart.svg"].endswith((".pdf", ".png")))
            self.assertNotIn("../escape.svg", converted)
            self.assertNotIn(outside_svg, converted)
            self.assertNotIn("figures/symlink_escape.svg", converted)
            # Zero converted artifacts written outside stage_lfi!
            self.assertFalse(os.path.exists(os.path.join(outer, "escape.pdf")))
            self.assertFalse(os.path.exists(os.path.join(outer, "escape.png")))
            rewritten_src = pathlib.Path(lfi_tex).read_text(encoding="utf-8")
            self.assertIn(converted["figures/chart.svg"], rewritten_src)
            self.assertIn(r"\includegraphics{../escape.svg}", rewritten_src)

            # 2. Verify vector PDF branch when convert_svg_to_pdf succeeds
            stage_vec = os.path.join(outer, "stage_vec")
            os.makedirs(os.path.join(stage_vec, "figures"), exist_ok=True)
            with open(os.path.join(stage_vec, "figures", "chart.svg"), "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE_CHART_SVG)
            vec_tex = os.path.join(stage_vec, "main.tex")
            with open(vec_tex, "w", encoding="utf-8") as fh:
                fh.write(r"\includegraphics[width=0.8\linewidth]{figures/chart.svg}")

            def _fake_svg2pdf(_svg, out_pdf):
                with open(out_pdf, "wb") as ofh:
                    ofh.write(_MINIMAL_VALID_PDF)
                return True

            with mock.patch("multiwriter.docx_engine.svg_vector.convert_svg_to_pdf", side_effect=_fake_svg2pdf):
                vec_map = prepare_svg_assets_for_latex(stage_vec)
            self.assertEqual(vec_map.get("figures/chart.svg"), "figures/chart.pdf")
            self.assertIn("figures/chart.pdf", pathlib.Path(vec_tex).read_text(encoding="utf-8"))

            # 3. Live end-to-end compile_overleaf_pdf() + dual_compile_and_certify() with real pdflatex -no-shell-escape!
            main_tex = os.path.join(proj, "main.tex")
            original_tex = (
                r"""\documentclass[11pt,a4paper]{article}
\usepackage{graphicx}
\title{End-to-End SVG LaTeX Compilation}
\author{Multi-Writer Test}
\begin{document}
\maketitle
\section{Introduction}
This manuscript includes a native SVG figure compiled without shell-escape,
verifying full dual PDF and Word vector parity across Figure~\ref{fig:chart}.

\begin{figure}[htbp]
  \centering
  \includegraphics[width=0.8\linewidth]{figures/chart.svg}
  \caption{Empirical chart included directly as an SVG source asset.}
  \label{fig:chart}
\end{figure}

Figure~\ref{fig:chart} renders cleanly in both PDF and Microsoft Word.
\end{document}
"""
            )
            with open(main_tex, "w", encoding="utf-8") as fh:
                fh.write(original_tex)

            engines = discover_tex_engines()
            has_latex_backend = bool(
                engines.get("pdflatex") or engines.get("xelatex") or engines.get("lualatex")
            )
            has_tectonic = bool(engines.get("tectonic"))

            out_pdf = os.path.join(outer, "compiled_svg.pdf")
            dual_out = os.path.join(outer, "dual_out")

            if has_latex_backend:
                pdf_res = compile_overleaf_pdf(main_tex, out_pdf, pdf_engine="latex")
                self.assertTrue(pdf_res["passed"], f"compile_overleaf_pdf failed: {pdf_res}")
                self.assertEqual(pdf_res["returncode"], 0)
                self.assertEqual(pdf_res["latex_errors"], 0)
                self.assertIn("-no-shell-escape", " ".join(pdf_res.get("command") or []))
                self.assertIn("figures/chart.svg", pdf_res.get("svg_assets_converted") or {})
                self.assertTrue(os.path.isfile(out_pdf))
                reader = PdfReader(out_pdf)
                self.assertGreaterEqual(len(reader.pages), 1)

                # Original source directory must stay 100% unmutated!
                self.assertEqual(pathlib.Path(main_tex).read_text(encoding="utf-8"), original_tex)
                self.assertFalse(os.path.exists(os.path.join(figs, "chart.png")))
                self.assertFalse(os.path.exists(os.path.join(figs, "chart.pdf")))

                # Dual compile & certify produces BOTH certified PDF + native <asvg:svgBlip> DOCX!
                dual_res = dual_compile_and_certify(main_tex, dual_out, stem="svg_paper", pdf_engine="latex")
                self.assertTrue(dual_res["certified"], f"dual_compile_and_certify failed: {dual_res['certification_reason']}")
                _assert_docx_has_valid_svg_blip(self, os.path.join(dual_out, "svg_paper.docx"), expected_svg_count=1)
            elif has_tectonic:
                pdf_res = compile_overleaf_pdf(main_tex, out_pdf, pdf_engine="tectonic")
                self.assertTrue(pdf_res["passed"], f"tectonic compile_overleaf_pdf failed: {pdf_res}")
                self.assertEqual(pdf_res["returncode"], 0)
                self.assertIn("figures/chart.svg", pdf_res.get("svg_assets_converted") or {})
                self.assertTrue(os.path.isfile(out_pdf))
                self.assertGreaterEqual(len(PdfReader(out_pdf).pages), 1)
                self.assertEqual(pathlib.Path(main_tex).read_text(encoding="utf-8"), original_tex)
                dual_res = dual_compile_and_certify(main_tex, dual_out, stem="svg_paper", pdf_engine="tectonic")
                self.assertTrue(dual_res["pdf_compile"]["passed"])
                _assert_docx_has_valid_svg_blip(self, os.path.join(dual_out, "svg_paper.docx"), expected_svg_count=1)
            else:
                # Bare CI runner with ZERO runnable TeX engine: must NOT report orphan latexmk or exit 127!
                self.assertIsNone(engines.get("latexmk"))
                self.assertFalse(engines["has_native_tex"])
                pdf_res = compile_overleaf_pdf(main_tex, out_pdf, pdf_engine="auto")
                self.assertTrue(pdf_res["passed"], f"Bare-PATH fallback compile_overleaf_pdf failed: {pdf_res}")
                self.assertEqual(pdf_res["returncode"], 0)
                expected_fb = "docx-exact" if engines.get("has_libreoffice") else "builtin"
                self.assertEqual(pdf_res["engine"], expected_fb)
                self.assertTrue(os.path.isfile(out_pdf))
                self.assertGreaterEqual(len(PdfReader(out_pdf).pages), 1)

                # Explicit pdf_engine="latex" reports clean missing-engine error rather than returncode 127
                explicit_latex = compile_overleaf_pdf(main_tex, os.path.join(outer, "no_tex.pdf"), pdf_engine="latex")
                self.assertFalse(explicit_latex["passed"])
                self.assertNotEqual(explicit_latex["returncode"], 127)
                self.assertTrue(explicit_latex.get("error"))

                # Original source directory must stay 100% unmutated!
                self.assertEqual(pathlib.Path(main_tex).read_text(encoding="utf-8"), original_tex)
                self.assertFalse(os.path.exists(os.path.join(figs, "chart.png")))
                self.assertFalse(os.path.exists(os.path.join(figs, "chart.pdf")))

                # Dual compile cleanly produces fallback PDF + native <asvg:svgBlip> DOCX!
                dual_res = dual_compile_and_certify(main_tex, dual_out, stem="svg_paper", pdf_engine="auto")
                self.assertTrue(dual_res["pdf_compile"]["passed"])
                self.assertEqual(dual_res["pdf_engine_used"], expected_fb)
                _assert_docx_has_valid_svg_blip(self, os.path.join(dual_out, "svg_paper.docx"), expected_svg_count=1)

    def test_plotter_export_png_600dpi_guarantees_phys_chunk_across_all_backends(self):
        """Regression (#268/#270): every rasterizer backend (cairosvg, rsvg-convert, inkscape,
        Pillow) emits a valid PNG carrying an exact pHYs DPI metadata chunk even when the
        underlying CLI (e.g. rsvg-convert 2.50.7) omits pHYs.
        """
        # Build a minimal valid PNG strictly WITHOUT a pHYs chunk (simulating rsvg-convert 2.50.7)
        buf = io.BytesIO()
        Image.new("RGB", (120, 80), (0, 114, 178)).save(buf, format="PNG")
        raw_no_phys = buf.getvalue()
        self.assertEqual(raw_no_phys.find(b"pHYs"), -1)

        def _assert_valid_phys(png_path: str, expected_dpi: int) -> None:
            raw = pathlib.Path(png_path).read_bytes()
            self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
            phys_idx = raw.find(b"pHYs")
            self.assertGreater(phys_idx, 0, f"Missing pHYs chunk in {png_path}")
            # Exactly one pHYs chunk and it must precede IDAT
            self.assertEqual(raw.count(b"pHYs"), 1)
            self.assertLess(phys_idx, raw.find(b"IDAT"))
            ppm_x, ppm_y, unit = struct.unpack(">IIB", raw[phys_idx + 4 : phys_idx + 13])
            self.assertEqual(unit, 1)
            expected_ppm = round(expected_dpi / 0.0254)
            self.assertEqual(ppm_x, expected_ppm)
            self.assertEqual(ppm_y, expected_ppm)
            with Image.open(png_path) as im:
                im.verify()
            with Image.open(png_path) as im2:
                dpi_info = im2.info.get("dpi")
                self.assertIsNotNone(dpi_info)
                self.assertAlmostEqual(dpi_info[0], float(expected_dpi), delta=1.5)
                self.assertAlmostEqual(dpi_info[1], float(expected_dpi), delta=1.5)

        with tempfile.TemporaryDirectory() as td:
            # 0. Direct _ensure_png_dpi_chunk helper on PNG missing pHYs and replacing stale 72-DPI pHYs
            direct_png = os.path.join(td, "direct.png")
            pathlib.Path(direct_png).write_bytes(raw_no_phys)
            self.assertTrue(_ensure_png_dpi_chunk(direct_png, 600))
            _assert_valid_phys(direct_png, 600)
            self.assertTrue(_ensure_png_dpi_chunk(direct_png, 300))
            _assert_valid_phys(direct_png, 300)

            # 1. cairosvg returning PNG without pHYs
            fake_cairo = mock.MagicMock()
            fake_cairo.svg2png.return_value = raw_no_phys
            out_cairo = os.path.join(td, "cairo.png")
            with mock.patch.dict(sys.modules, {"cairosvg": fake_cairo}):
                res_c = TableauPlotterEngine.export_png_600dpi(_SAMPLE_CHART_SVG, out_cairo, dpi=600)
            self.assertEqual(res_c["backend"], "cairosvg")
            _assert_valid_phys(out_cairo, 600)

            # 2. rsvg-convert returning PNG without pHYs (exact Linux rsvg-convert 2.50.7 defect)
            out_rsvg = os.path.join(td, "rsvg.png")
            with mock.patch.dict(sys.modules, {"cairosvg": None}), \
                 mock.patch("multi_writer.data_studio.plotter.shutil.which", side_effect=lambda n: "/usr/bin/rsvg-convert" if n == "rsvg-convert" else None), \
                 mock.patch("multi_writer.data_studio.plotter.subprocess.run", return_value=mock.MagicMock(returncode=0, stdout=raw_no_phys, stderr=b"")):
                res_r = TableauPlotterEngine.export_png_600dpi(_SAMPLE_CHART_SVG, out_rsvg, dpi=600)
            self.assertEqual(res_r["backend"], "rsvg-convert")
            _assert_valid_phys(out_rsvg, 600)

            # 3. inkscape writing PNG without pHYs
            out_ink = os.path.join(td, "inkscape.png")

            def _fake_inkscape(cmd, **kwargs):
                for arg in cmd:
                    if arg.startswith("--export-filename="):
                        pathlib.Path(arg.split("=", 1)[1]).write_bytes(raw_no_phys)
                return mock.MagicMock(returncode=0, stdout=b"", stderr=b"")

            with mock.patch.dict(sys.modules, {"cairosvg": None}), \
                 mock.patch("multi_writer.data_studio.plotter.shutil.which", side_effect=lambda n: "/usr/bin/inkscape" if n == "inkscape" else None), \
                 mock.patch("multi_writer.data_studio.plotter.subprocess.run", side_effect=_fake_inkscape):
                res_i = TableauPlotterEngine.export_png_600dpi(_SAMPLE_CHART_SVG, out_ink, dpi=600)
            self.assertEqual(res_i["backend"], "inkscape")
            _assert_valid_phys(out_ink, 600)

            # 4. Pillow pure-Python fallback
            out_pil = os.path.join(td, "pillow.png")
            with mock.patch.dict(sys.modules, {"cairosvg": None}), \
                 mock.patch("multi_writer.data_studio.plotter.shutil.which", return_value=None):
                res_p = TableauPlotterEngine.export_png_600dpi(_SAMPLE_CHART_SVG, out_pil, dpi=600)
            self.assertEqual(res_p["backend"], "pillow")
            _assert_valid_phys(out_pil, 600)

    def test_zero_silent_except_pass_in_svg_vector_owned_files(self):
        repo_root = pathlib.Path(__file__).resolve().parent.parent
        owned_files = [
            repo_root / "multiwriter" / "docx_engine" / "svg_vector.py",
            repo_root / "multiwriter" / "docx_engine" / "builder.py",
            repo_root / "multi_writer" / "export" / "docx_export.py",
            repo_root / "multi_writer" / "data_studio" / "plotter.py",
            repo_root / "multiwriter" / "compiler.py",
            pathlib.Path(__file__).resolve(),
        ]
        violations = []
        for fpath in owned_files:
            tree = ast.parse(fpath.read_text(encoding="utf-8"), filename=str(fpath))
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                        violations.append(f"{fpath.name}:{node.lineno}")
        self.assertEqual(violations, [], f"Silent except: pass found in owned files: {violations}")


if __name__ == "__main__":
    unittest.main()
