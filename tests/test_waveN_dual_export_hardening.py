r"""
Multi-Writer — Wave N Dual-Engine & Multi-Format Export Security / Hardening Tests
==================================================================================
Regression suite certifying all Wave N CRIT and HIGH fixes across:
  - multiwriter.parser.latex_ast (billion-laughs O(N^2)/hang, L2732 loop, depth caps, verbatim comments, bookmarks)
  - multiwriter.parser.overleaf_project (symlink overwrite, circular & diamond \input blowup)
  - multiwriter.compiler (XML illegal chars, stem="../" path traversal)
  - multiwriter.docx_engine.{builder,omml_converter,table_formatter,svg_vector,page_layout,styles}
  - multiwriter.auditor.pdf_docx_parity (0% vocab/numeric hard fail, corrupt/encrypted guards)
  - multi_writer.export.epub_fountain (XML 1.0 control chars, asset_base_dir LFI/symlink/magic, SVG XSS)
  - multi_writer.export.{docx_export,odt_export,pptx_export} (ZIP-bomb guards, atomic verify-before-overwrite, XML control chars, base_dir=None LFI)
  - multi_writer.export.pdfa_preflight (corrupt PDF false-PASS, encrypted PDF crash, non-finite cover specs)
  - multi_writer.export.{mermaid_renderer,quarto_slides} (path traversal, iterative DFS >1000 nodes, LaTeX/Typst injection, cyclic project)
"""

from __future__ import annotations

import io
import os
import struct
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
import zipfile
import zlib
from unittest import mock

import docx
from pypdf import PdfWriter

from multiwriter.parser.latex_ast import (
    _strip_line_comments,
    _strip_xml_illegal_chars,
    expand_user_macros,
    parse_latex_document,
    parse_latex_table_block_rich,
    parse_latex_to_runs,
    sanitize_bookmark_name,
)
from multiwriter.parser.overleaf_project import expand_tex_inputs, safe_extract_zip
from multiwriter.compiler import compile_overleaf_docx, dual_compile_and_certify
from multiwriter.docx_engine.omml_converter import latex_to_omml_xml
from multiwriter.docx_engine.page_layout import apply_layout_margins_and_size
from multiwriter.docx_engine.styles import add_bookmarks_to_paragraph
from multiwriter.docx_engine.svg_vector import (
    _sanitize_svg_xml_bytes,
    embed_svg_blip_in_docx_run,
    rasterize_svg_to_png,
)
from multiwriter.docx_engine.table_formatter import format_docx_table
from multiwriter.auditor.pdf_docx_parity import audit_pdf_docx_parity

from multi_writer.export.epub_fountain import Epub3Exporter
from multi_writer.export.docx_export import DocxEngine
from multi_writer.export.odt_export import OdtExporter
from multi_writer.export.pptx_export import PptxExporter, SlideItem
from multi_writer.export.pdfa_preflight import (
    calculate_paperback_cover_specs,
    convert_to_pdfa2b,
    run_pdf_visual_preflight,
)
from multi_writer.export.mermaid_renderer import MermaidRenderer
from multi_writer.export.quarto_slides import SlideDeckExporter, TypstExporter


def _make_tiny_png(width: int = 16, height: int = 16) -> bytes:
    raw = bytearray()
    for _ in range(height):
        raw.append(0)
        raw.extend(b"\x20\x60\xb0" * width)

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw))) + _chunk(b"IEND", b"")


def _make_zip_bomb_bytes(member_name: str, raw_size_bytes: int = 8 * 1024 * 1024) -> bytes:
    """Build a small compressed ZIP whose single entry decompresses to `raw_size_bytes` with >100x ratio."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr(member_name, b"A" * raw_size_bytes)
    return buf.getvalue()


def _make_minimal_pdf_with_text(pdf_path: str, text: str) -> None:
    """Create a valid 1-page PDF containing `text` via pure-Python PDF-1.4 writer."""
    esc = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT\n/F1 12 Tf\n72 720 Td\n({esc}) Tj\nET\n".encode("latin-1", errors="replace")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for idx, body in enumerate(objs, 1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii") + body + b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    with open(pdf_path, "wb") as fh:
        fh.write(out)


def _assert_all_zip_xml_valid(tc: unittest.TestCase, zip_path: str) -> None:
    with zipfile.ZipFile(zip_path, "r") as zf:
        tc.assertIsNone(zf.testzip())
        for name in zf.namelist():
            if name.lower().endswith((".xml", ".rels", ".xhtml", ".opf", ".ncx", ".svg")):
                ET.fromstring(zf.read(name))


class TestWaveNLatexAstAndOverleafProject(unittest.TestCase):
    """Tests latex_ast.py and overleaf_project.py DoS, loop, and symlink fixes."""

    def test_billion_laughs_macro_bomb_bounded_under_half_second(self):
        preamble = "\n".join([
            r"\newcommand{\ma}{XXXXXXXXXX}",
            r"\newcommand{\mb}{\ma\ma\ma\ma\ma\ma\ma\ma\ma\ma}",
            r"\newcommand{\mc}{\mb\mb\mb\mb\mb\mb\mb\mb\mb\mb}",
            r"\newcommand{\md}{\mc\mc\mc\mc\mc\mc\mc\mc\mc\mc}",
            r"\newcommand{\me}{\md\md\md\md\md\md\md\md\md\md}",
            r"\newcommand{\mf}{\me\me\me\me\me\me\me\me\me\me}",
            r"\newcommand{\mg}{\mf\mf\mf\mf\mf\mf\mf\mf\mf\mf}",
        ])
        t0 = time.monotonic()
        out = expand_user_macros(r"Result: \mg", preamble, max_output_chars=50_000)
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 0.5, f"Billion-laughs macro bomb took {elapsed:.3f}s")
        self.assertLessEqual(len(out), 50_000)

    def test_parameterized_macro_bomb_bounded(self):
        preamble = "\n".join([
            r"\newcommand{\dup}[1]{#1#1#1#1}",
            r"\newcommand{\quadr}[1]{\dup{\dup{#1}}}",
        ])
        body = r"\quadr{\quadr{\quadr{\quadr{AAAAAAAAAA}}}}"
        t0 = time.monotonic()
        out = expand_user_macros(body, preamble, max_output_chars=10_000)
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 0.5)
        self.assertLessEqual(len(out), 10_000)

    def test_unclosed_table_alignment_bracket_no_infinite_loop(self):
        hostile_tbl = r"\begin{tabular}[t{ll} A & B \\ \end{tabular}"
        t0 = time.monotonic()
        parsed = parse_latex_table_block_rich(hostile_tbl)
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 2.0)
        self.assertIsNotNone(parsed)

    def test_deep_nesting_inline_and_doc_ast_no_recursion_error(self):
        deep_inline = r"\textbf{" * 250 + "leaf" + "}" * 250
        runs = parse_latex_to_runs(deep_inline)
        self.assertTrue(any("leaf" in str(r.get("text", "")) for r in runs))

        deep_doc = r"\begin{quote}" * 120 + "Nested prose." + r"\end{quote}" * 120
        nodes = parse_latex_document(deep_doc)
        self.assertIsInstance(nodes, list)

    def test_verbatim_and_url_percent_preserved_and_non_ascii_bookmarks_unique(self):
        src = (
            "Hello % strip this comment\n"
            r"\url{https://example.org/a%20b}" + "\n"
            r"\begin{verbatim}" + "\n100% literal\n" + r"\end{verbatim}" + "\n"
        )
        stripped = _strip_line_comments(src)
        self.assertNotIn("strip this comment", stripped)
        self.assertIn("a%20b", stripped)
        self.assertIn("100% literal", stripped)

        bm_a = sanitize_bookmark_name("sec:α")
        bm_b = sanitize_bookmark_name("sec:β")
        self.assertNotEqual(bm_a, bm_b)
        self.assertTrue(bm_a.isascii() and bm_b.isascii())

    def test_safe_extract_zip_blocks_destination_symlink_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            victim = os.path.join(td, "victim.txt")
            with open(victim, "w", encoding="utf-8") as fh:
                fh.write("SACRED_ORIGINAL")

            dest_dir = os.path.join(td, "extract")
            os.makedirs(dest_dir, exist_ok=True)
            os.symlink(victim, os.path.join(dest_dir, "main.tex"))

            zpath = os.path.join(td, "evil.zip")
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("main.tex", "OVERWRITTEN")

            with self.assertRaises(ValueError):
                safe_extract_zip(zpath, dest_dir)

            with open(victim, "r", encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "SACRED_ORIGINAL")

    def test_expand_tex_inputs_blocks_circular_and_diamond_dag_blowup(self):
        with tempfile.TemporaryDirectory() as td:
            # Circular A -> B -> A
            with open(os.path.join(td, "a.tex"), "w", encoding="utf-8") as fh:
                fh.write("Astart \\input{b} Aend")
            with open(os.path.join(td, "b.tex"), "w", encoding="utf-8") as fh:
                fh.write("Bstart \\input{a} Bend")

            t0 = time.monotonic()
            cyc_out = expand_tex_inputs(r"\input{a}", td, td)
            self.assertLess(time.monotonic() - t0, 0.5)
            self.assertIn("Astart", cyc_out)
            self.assertIn("Bstart", cyc_out)

            # Diamond DAG: d0 includes d1 x4, d1 includes d2 x4, ..., d8 includes leaf (4^8 = 65536 calls)
            with open(os.path.join(td, "d8.tex"), "w", encoding="utf-8") as fh:
                fh.write("LEAF_CONTENT_" * 20)
            for lvl in range(7, -1, -1):
                with open(os.path.join(td, f"d{lvl}.tex"), "w", encoding="utf-8") as fh:
                    fh.write(" ".join([f"\\input{{d{lvl + 1}}}"] * 4))

            t1 = time.monotonic()
            dag_out = expand_tex_inputs(r"\input{d0}", td, td)
            elapsed = time.monotonic() - t1
            self.assertLess(elapsed, 10.0)
            self.assertLessEqual(len(dag_out), 10_000_000 + 10_000)


class TestWaveNDualEngineAndDocxEngine(unittest.TestCase):
    """Tests compiler.py, docx_engine/*, and pdf_docx_parity.py hardening."""

    def test_compile_overleaf_docx_strips_xml_illegal_control_chars_and_surrogates(self):
        ctrl_payload = "".join(chr(c) for c in range(0x00, 0x20) if c not in (0x09, 0x0A, 0x0D))
        bad_chars = ctrl_payload + "\ufffe\uffff\ud800"
        tex = (
            "\\documentclass{article}\n"
            f"\\title{{Study{bad_chars}Title}}\n"
            f"\\author{{Dr{bad_chars}Author}}\n"
            "\\begin{document}\n"
            "\\maketitle\n"
            f"\\section{{Intro{bad_chars}Section}}\n"
            f"Body text with control bytes {bad_chars} and math $x{bad_chars}+1$.\n"
            "\\end{document}\n"
        )
        with tempfile.TemporaryDirectory() as td:
            src_tex = os.path.join(td, "main.tex")
            out_docx = os.path.join(td, "out.docx")
            with open(src_tex, "wb") as fh:
                fh.write(tex.encode("utf-8", errors="surrogatepass"))
            # Read/write via python string directly on sanitized path using compile_overleaf_docx
            with open(src_tex, "w", encoding="utf-8", errors="ignore") as fh:
                fh.write(tex.replace("\ud800", ""))
            # Ensure helper itself strips lone surrogates too
            self.assertEqual(_strip_xml_illegal_chars("ok\x00\x0b\x0c\ufffe\ud800end"), "okend")

            res = compile_overleaf_docx(src_tex, out_docx)
            self.assertTrue(res.get("passed"), f"compile_overleaf_docx failed: {res}")
            self.assertTrue(os.path.isfile(out_docx))
            _assert_all_zip_xml_valid(self, out_docx)

    def test_dual_compile_blocks_stem_path_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            proj = os.path.join(td, "proj")
            out_dir = os.path.join(td, "out")
            os.makedirs(proj, exist_ok=True)
            os.makedirs(out_dir, exist_ok=True)
            tex_file = os.path.join(proj, "main.tex")
            with open(tex_file, "w", encoding="utf-8") as fh:
                fh.write("\\documentclass{article}\n\\begin{document}\nHello.\n\\end{document}\n")

            for bad_stem in ("../escaped", "sub/file", "..\\escaped", ".hidden", ""):
                with self.assertRaises(ValueError, msg=f"Should reject stem={bad_stem!r}"):
                    dual_compile_and_certify(tex_file, out_dir, stem=bad_stem, pdf_engine="builtin")
            self.assertFalse(os.path.exists(os.path.join(td, "escaped.docx")))
            self.assertFalse(os.path.exists(os.path.join(td, "escaped.pdf")))

    def test_omml_converter_deep_nesting_and_unclosed_left_no_dos(self):
        deep_math = r"\frac{1}{" * 200 + "x" + "}" * 200
        t0 = time.monotonic()
        omml_deep = latex_to_omml_xml(deep_math)
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertIn("oMath", omml_deep)

        unclosed_left = r"\left( " * 1500 + "x"
        t1 = time.monotonic()
        omml_left = latex_to_omml_xml(unclosed_left)
        elapsed = time.monotonic() - t1
        self.assertLess(elapsed, 0.5, f"Unclosed \\left( DoS took {elapsed:.3f}s")
        self.assertIn("oMath", omml_left)

    def test_table_formatter_preserves_vmerge_and_shd_val_clear(self):
        doc = docx.Document()
        # Table with multirow span followed by a panel banner row
        rows = [
            [("Group", 1, 1), ("Metric", 1, 1), ("Value", 1, 1)],
            [("Cohort A", 1, 2), ("Recall", 1, 1), ("0.95", 1, 1)],
            [("", 1, 1), ("Precision", 1, 1), ("0.93", 1, 1)],
            {"is_panel": True, "text": "Panel B: Validation", "span": 3},
            {"is_highlighted": True, "cells": [("Cohort B", 1, 1), ("F1", 1, 1), ("0.94", 1, 1)]},
        ]
        format_docx_table(doc, "Multirow table", rows, header_row_count=1)
        self.assertEqual(len(doc.tables), 1)
        tbl_xml = doc.tables[0]._tbl.xml
        self.assertIn("vMerge", tbl_xml)
        # Every <w:shd> element MUST carry w:val="clear" (or valid pattern)
        root = ET.fromstring(tbl_xml)
        w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        shds = list(root.iter(f"{w_ns}shd"))
        self.assertGreater(len(shds), 0)
        for shd in shds:
            self.assertEqual(shd.get(f"{w_ns}val"), "clear")

    def test_svg_vector_strips_xss_dtd_lfi_and_guards_non_finite_geometry(self):
        # 1. DTD / ENTITY XXE rejected outright
        xxe_svg = b'<!DOCTYPE svg [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><svg xmlns="http://www.w3.org/2000/svg">&xxe;</svg>'
        self.assertIsNone(_sanitize_svg_xml_bytes(xxe_svg))

        # 2. <script>, onload, external file:// href stripped
        xss_svg = (
            b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            b'viewBox="0 0 100 100" onload="alert(1)">'
            b'<script>evil()</script>'
            b'<image xlink:href="file:///etc/passwd" width="50" height="50"/>'
            b'<rect x="5" y="5" width="40" height="40" onclick="hack()" fill="#0072B2"/>'
            b'</svg>'
        )
        sanitized = _sanitize_svg_xml_bytes(xss_svg)
        self.assertIsNotNone(sanitized)
        san_str = sanitized.decode("utf-8").lower()
        self.assertNotIn("<script", san_str)
        self.assertNotIn("onload", san_str)
        self.assertNotIn("onclick", san_str)
        self.assertNotIn("/etc/passwd", san_str)

        # 3. Non-finite viewBox ("0 0 inf 100") & non-finite DPI blocked cleanly without crash
        with tempfile.TemporaryDirectory() as td:
            inf_svg = os.path.join(td, "inf.svg")
            out_png = os.path.join(td, "out.png")
            with open(inf_svg, "w", encoding="utf-8") as fh:
                fh.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 inf 100"><rect width="10" height="10"/></svg>')
            ok = rasterize_svg_to_png(inf_svg, out_png, dpi=float("inf"))  # type: ignore[arg-type]
            self.assertFalse(ok)

            doc = docx.Document()
            p = doc.add_paragraph()
            valid_png = os.path.join(td, "ok.png")
            with open(valid_png, "wb") as fh:
                fh.write(_make_tiny_png())
            self.assertFalse(embed_svg_blip_in_docx_run(p.add_run(), inf_svg, valid_png, width_inches=float("nan")))

    def test_page_layout_non_finite_and_extreme_margins_clamped_safely(self):
        doc = docx.Document()
        sec = doc.sections[0]
        apply_layout_margins_and_size(
            sec,
            {
                "page_width_mm": float("nan"),
                "page_height_mm": float("-inf"),
                "margin_left_mm": 500.0,
                "margin_right_mm": 500.0,
                "margin_top_mm": -20.0,
                "margin_bottom_mm": float("inf"),
            },
        )
        self.assertGreater(sec.page_width, sec.left_margin + sec.right_margin)
        self.assertGreater(sec.page_height, sec.top_margin + sec.bottom_margin)
        self.assertGreaterEqual(sec.left_margin, 0)
        self.assertGreaterEqual(sec.top_margin, 0)

    def test_styles_unique_bookmark_ids_and_non_ascii_names(self):
        doc = docx.Document()
        p1 = doc.add_paragraph("First")
        p2 = doc.add_paragraph("Second")
        p3 = doc.add_paragraph("Third")
        n1 = add_bookmarks_to_paragraph(p1, ["sec:é"])
        n2 = add_bookmarks_to_paragraph(p2, ["sec:ñ"])
        n3 = add_bookmarks_to_paragraph(p3, ["sec:α"])
        self.assertEqual(len(n1), 1)
        self.assertEqual(len(n2), 1)
        self.assertEqual(len(n3), 1)
        self.assertEqual(len({n1[0], n2[0], n3[0]}), 3)

        w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        ids = [el.get(f"{w_ns}id") for el in doc.element.body.iter(f"{w_ns}bookmarkStart")]
        self.assertEqual(len(ids), 3)
        self.assertEqual(len(set(ids)), 3, f"Duplicate bookmark w:id detected: {ids}")

    def test_pdf_docx_parity_zero_vocab_and_zero_numeric_never_pass(self):
        with tempfile.TemporaryDirectory() as td:
            # Case A: 0% vocab AND 0% numeric overlap
            pdf_path = os.path.join(td, "source.pdf")
            docx_path = os.path.join(td, "mismatched.docx")
            _make_minimal_pdf_with_text(
                pdf_path,
                "Genomic copy number variation benchmark reports sensitivity 94.25% and specificity 99.12% across 5,927 samples.",
            )
            doc = docx.Document()
            doc.add_paragraph(
                "Completely unrelated culinary recipe baking chocolate souffles yielding 12.34% moisture and 78.90% rise over 1,234 trials."
            )
            doc.save(docx_path)

            report = audit_pdf_docx_parity(pdf_path, docx_path, pdf_engine_used="pdflatex")
            self.assertFalse(report.get("passed"), f"0% vocab/numeric parity must NEVER return passed=True: {report}")
            self.assertEqual(report.get("word_vocab_recall_pct"), 0.0)
            self.assertEqual(report.get("numeric_parity_pct"), 0.0)

            # Case B: 100% matching prose words but 0% numeric parity (silently corrupted numbers!)
            docx_bad_nums = os.path.join(td, "bad_nums.docx")
            doc2 = docx.Document()
            doc2.add_paragraph(
                "Genomic copy number variation benchmark reports sensitivity 11.11% and specificity 22.22% across 1,001 samples."
            )
            doc2.save(docx_bad_nums)
            report2 = audit_pdf_docx_parity(pdf_path, docx_bad_nums, pdf_engine_used="pdflatex")
            self.assertFalse(report2.get("passed"), f"0% numeric parity must NEVER return passed=True: {report2}")
            self.assertEqual(report2.get("numeric_parity_pct"), 0.0)


class TestWaveNEpubAndMultiFormatExporters(unittest.TestCase):
    """Tests epub_fountain, docx_export, odt_export, pptx_export, pdfa_preflight, mermaid_renderer, quarto_slides."""

    def test_epub3_control_chars_valid_xml_and_lfi_blocked(self):
        ctrl_all = "".join(chr(c) for c in range(0x00, 0x20) if c not in (0x09, 0x0A, 0x0D))
        bad = ctrl_all + "\x7f\ufffe\uffff\ud800"

        with tempfile.TemporaryDirectory() as outer:
            safe_dir = os.path.join(outer, "book")
            os.makedirs(safe_dir, exist_ok=True)
            secret_png = os.path.join(outer, "secret.png")
            with open(secret_png, "wb") as fh:
                fh.write(_make_tiny_png())
            escape_link = os.path.join(safe_dir, "escape.png")
            os.symlink(secret_png, escape_link)
            fake_txt_as_png = os.path.join(safe_dir, "fake.png")
            with open(fake_txt_as_png, "w", encoding="utf-8") as fh:
                fh.write("ROOT_SECRET_DATA")
            evil_svg = os.path.join(safe_dir, "evil.svg")
            with open(evil_svg, "w", encoding="utf-8") as fh:
                fh.write(
                    '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)">'
                    '<script>evil()</script><rect width="20" height="20" fill="#0072B2"/></svg>'
                )

            md_ch = (
                f"Paragraph with controls {bad} and `code{bad}`.\n\n"
                f"![AbsEscape]({secret_png})\n\n"
                "![SymlinkEscape](escape.png)\n\n"
                "![FakeMagic](fake.png)\n\n"
                "![SanitizedSvg](evil.svg)\n"
            )
            out_epub = os.path.join(safe_dir, "hardened.epub")
            Epub3Exporter.export_epub(
                [{"title": f"Ch1{bad}", "content": md_ch}],
                out_epub,
                title=f"Book{bad}",
                subtitle=f"Sub{bad}",
                author=f"Auth{bad}",
                description=f"Desc{bad}",
                scene_break=f"***{bad}",
                asset_base_dir=safe_dir,
            )
            _assert_all_zip_xml_valid(self, out_epub)
            with zipfile.ZipFile(out_epub, "r") as zf:
                img_members = [n for n in zf.namelist() if n.startswith("OEBPS/images/")]
                # Only evil.svg should be packaged (abs escape, symlink escape, fake magic ALL blocked!)
                self.assertEqual(len(img_members), 1, f"Unexpected packaged images: {img_members}")
                self.assertTrue(img_members[0].endswith(".svg"))
                svg_content = zf.read(img_members[0]).decode("utf-8").lower()
                self.assertNotIn("<script", svg_content)
                self.assertNotIn("onload", svg_content)

            # Also verify asset_base_dir=None fails closed on local images
            out_epub_none = os.path.join(safe_dir, "no_base.epub")
            Epub3Exporter.export_epub(
                [{"title": "NoBase", "content": f"![Abs]({secret_png})\n\n![Rel](evil.svg)"}],
                out_epub_none,
                asset_base_dir=None,
            )
            _assert_all_zip_xml_valid(self, out_epub_none)
            with zipfile.ZipFile(out_epub_none, "r") as zf:
                self.assertEqual([n for n in zf.namelist() if n.startswith("OEBPS/images/")], [])

    def test_zip_bomb_blocked_across_docx_odt_and_pptx_importers(self):
        with tempfile.TemporaryDirectory() as td:
            docx_bomb = os.path.join(td, "bomb.docx")
            with open(docx_bomb, "wb") as fh:
                fh.write(_make_zip_bomb_bytes("word/document.xml"))
            with self.assertRaises(ValueError):
                DocxEngine.import_docx(docx_bomb)

            odt_bomb = os.path.join(td, "bomb.odt")
            with open(odt_bomb, "wb") as fh:
                fh.write(_make_zip_bomb_bytes("content.xml"))
            with self.assertRaises(ValueError):
                OdtExporter.import_odt(odt_bomb)

            pptx_bomb = os.path.join(td, "bomb.pptx")
            with open(pptx_bomb, "wb") as fh:
                fh.write(_make_zip_bomb_bytes("ppt/slides/slide1.xml"))
            with self.assertRaises(ValueError):
                PptxExporter.import_pptx(pptx_bomb)

    def test_atomic_verify_before_overwrite_preserves_existing_file_on_crash(self):
        with tempfile.TemporaryDirectory() as td:
            # 1. Pure OOXML DOCX path
            docx_p = os.path.join(td, "existing.docx")
            with open(docx_p, "wb") as fh:
                fh.write(b"ORIGINAL_DOCX_BYTES")
            with mock.patch.object(DocxEngine, "_verify_docx_bytes", side_effect=ValueError("simulated corrupt XML")):
                with self.assertRaises(ValueError):
                    DocxEngine._export_via_pure_docx("# Hi", docx_p, "Title", "Author", None)
            with open(docx_p, "rb") as fh:
                self.assertEqual(fh.read(), b"ORIGINAL_DOCX_BYTES")

            # 2. python-docx DOCX path
            with mock.patch.object(DocxEngine, "_verify_docx_bytes", side_effect=ValueError("simulated corrupt XML")):
                with self.assertRaises(ValueError):
                    DocxEngine._export_via_docx("# Hi", docx_p, "Title", "Author", None)
            with open(docx_p, "rb") as fh:
                self.assertEqual(fh.read(), b"ORIGINAL_DOCX_BYTES")

            # 3. ODT path
            odt_p = os.path.join(td, "existing.odt")
            with open(odt_p, "wb") as fh:
                fh.write(b"ORIGINAL_ODT_BYTES")
            with mock.patch.object(OdtExporter, "_build_styles_xml", return_value="<broken><xml"):
                with self.assertRaises((ET.ParseError, ValueError)):
                    OdtExporter.export_odt("# Hi", odt_p, title="Title")
            with open(odt_p, "rb") as fh:
                self.assertEqual(fh.read(), b"ORIGINAL_ODT_BYTES")

            # 4. PPTX path
            pptx_p = os.path.join(td, "existing.pptx")
            with open(pptx_p, "wb") as fh:
                fh.write(b"ORIGINAL_PPTX_BYTES")
            with mock.patch.object(PptxExporter, "_compile_single_slide", return_value=("<broken><xml", "<Relationships/>")):
                with self.assertRaises(ET.ParseError):
                    PptxExporter.export_pptx([SlideItem(title="Crash")], pptx_p)
            with open(pptx_p, "rb") as fh:
                self.assertEqual(fh.read(), b"ORIGINAL_PPTX_BYTES")

    def test_xml_illegal_chars_and_base_dir_none_lfi_blocked_in_docx_odt_pptx(self):
        bad = "\x00\x01\x07\x0b\x0c\x1b\ufffe\ud800"
        with tempfile.TemporaryDirectory() as outer:
            secret_png = os.path.join(outer, "secret.png")
            with open(secret_png, "wb") as fh:
                fh.write(_make_tiny_png())
            work = os.path.join(outer, "work")
            os.makedirs(work, exist_ok=True)

            # DOCX (both paths) with control chars + absolute LFI when base_dir=None
            md_lfi = f"# Title{bad}\n\nBody{bad}\n\n![Secret]({secret_png})\n"
            docx_py = os.path.join(work, "py.docx")
            DocxEngine.export_docx(md_lfi, docx_py, title=f"T{bad}", author=f"A{bad}", base_dir=None)
            _assert_all_zip_xml_valid(self, docx_py)
            with zipfile.ZipFile(docx_py, "r") as zf:
                self.assertEqual([n for n in zf.namelist() if n.startswith("word/media/")], [])

            docx_pure = os.path.join(work, "pure.docx")
            DocxEngine.export_docx(
                md_lfi + "\nNote[^1]\n\n[^1]: Footnote" + bad,
                docx_pure,
                title=f"T{bad}",
                author=f"A{bad}",
                header_text=f"Hdr{bad}",
                footer_text=f"Ftr{bad}",
                base_dir=None,
            )
            _assert_all_zip_xml_valid(self, docx_pure)
            with zipfile.ZipFile(docx_pure, "r") as zf:
                self.assertEqual([n for n in zf.namelist() if n.startswith("word/media/")], [])

            # ODT with control chars + base_dir=None LFI blocked
            odt_p = os.path.join(work, "out.odt")
            OdtExporter.export_odt(md_lfi, odt_p, title=f"T{bad}", author=f"A{bad}", base_dir=None)
            _assert_all_zip_xml_valid(self, odt_p)
            with zipfile.ZipFile(odt_p, "r") as zf:
                self.assertEqual([n for n in zf.namelist() if n.startswith("Pictures/")], [])

            # PPTX with control chars + base_dir=None LFI blocked (both export and HTML preview)
            pptx_p = os.path.join(work, "out.pptx")
            s_lfi = SlideItem(title=f"S{bad}", body_markdown=f"- Item{bad}", speaker_notes=f"Note{bad}", image_path=secret_png)
            PptxExporter.export_pptx([s_lfi], pptx_p, title=f"D{bad}", author=f"A{bad}", base_dir=None)
            _assert_all_zip_xml_valid(self, pptx_p)
            with zipfile.ZipFile(pptx_p, "r") as zf:
                self.assertEqual([n for n in zf.namelist() if n.startswith("ppt/media/")], [])
            prev_html = PptxExporter.render_slide_preview_html(s_lfi, base_dir=None)
            self.assertNotIn("data:image/png;base64,", prev_html)

    def test_pdfa_preflight_corrupt_pdf_no_false_pass_and_encrypted_pdf_no_crash(self):
        with tempfile.TemporaryDirectory() as td:
            # 1. Corrupt fake PDF MUST return ok=False (never false-PASS!)
            corrupt_pdf = os.path.join(td, "corrupt.pdf")
            out_pdfa = os.path.join(td, "out_pdfa.pdf")
            with open(corrupt_pdf, "wb") as fh:
                fh.write(b"%PDF-1.4\nTHIS_IS_CORRUPT_GARBAGE_NOT_A_REAL_PDF\n%%EOF\n")
            res = convert_to_pdfa2b(corrupt_pdf, out_pdfa)
            self.assertFalse(res.get("ok"), f"Corrupt PDF produced false-PASS: {res}")
            self.assertFalse(os.path.exists(out_pdfa))

            # 2. Encrypted PDF MUST return structured FAIL without crashing
            enc_pdf = os.path.join(td, "encrypted.pdf")
            writer = PdfWriter()
            writer.add_blank_page(width=612, height=792)
            writer.encrypt("secret123")
            with open(enc_pdf, "wb") as fh:
                writer.write(fh)
            preflight = run_pdf_visual_preflight(enc_pdf)
            self.assertFalse(preflight.get("passed"))
            findings = preflight.get("findings", [])
            self.assertTrue(
                any(
                    (f.get("code") if isinstance(f, dict) else getattr(f, "code", "")) == "PDF_ENCRYPTED"
                    for f in findings
                ),
                f"Expected PDF_ENCRYPTED finding in {findings}",
            )

            # 3. Non-finite / bool cover spec inputs rejected cleanly
            with self.assertRaises(ValueError):
                calculate_paperback_cover_specs(True)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                calculate_paperback_cover_specs(200, bleed_in=float("nan"))

    def test_mermaid_traversal_latex_injection_deep_chain_and_extreme_pie(self):
        with tempfile.TemporaryDirectory() as outer:
            assets = os.path.join(outer, "assets")
            os.makedirs(assets, exist_ok=True)
            md = (
                "```mermaid\n"
                'pie title Evil} \\immediate\\write18{id} {\n'
                '  "Alpha" : 1e308\n'
                '  "Beta" : 1e308\n'
                "```\n"
            )
            out_tex, gen = MermaidRenderer.extract_and_replace_mermaid_blocks(
                md,
                assets,
                prefix="../../escaped",
                fmt="latex",
                prefer_mmdc=False,
            )
            self.assertGreaterEqual(len(gen), 1)
            real_assets = os.path.realpath(assets)
            for p in gen:
                self.assertEqual(os.path.commonpath([real_assets, os.path.realpath(p)]), real_assets)
            self.assertNotIn(r"\immediate\write18", out_tex)
            self.assertIn(r"\textbackslash{}immediate", out_tex)

            # 1,200-node linear chain succeeds via iterative DFS (no RecursionError)
            chain_lines = ["flowchart TD"] + [f"  N{i} --> N{i + 1}" for i in range(1100)]
            svg_big = MermaidRenderer.render_svg("\n".join(chain_lines), prefer_mmdc=False)
            ET.fromstring(svg_big)

    def test_quarto_slides_blocks_beamer_and_typst_injection_and_cyclic_project(self):
        # 1. Beamer theme / aspect_ratio injection blocked
        with self.assertRaises(ValueError):
            SlideDeckExporter.export_beamer("## Slide", theme=r"Madrid}\immediate\write18{id}{")
        with self.assertRaises(ValueError):
            SlideDeckExporter.export_beamer("## Slide", aspect_ratio=r"169]\immediate\write18{id}[")

        # 2. Beamer prose/math/code/image injection neutralized
        evil_md = (
            "## Injection Slide\n\n"
            r"Prose \immediate\write18{id} and $x + \write18{id}$." + "\n\n"
            r"![Cap](fig.png}\immediate\write18{id}{)" + "\n\n"
            "```python\n"
            r"\end{lstlisting}\immediate\write18{id}\begin{lstlisting}" + "\n"
            "```\n"
        )
        tex = SlideDeckExporter.export_beamer(evil_md)
        # Code block breakout MUST be neutralized so \immediate\write18 stays inside verbatim lstlisting
        self.assertNotIn(r"\end{lstlisting}\immediate", tex)
        self.assertIn(r"\end {lstlisting}", tex)
        # Strip lstlisting verbatim blocks and verify ZERO raw \immediate\write18 or \write18 remains in active TeX
        import re as _re
        active_tex = _re.sub(r"\\begin\{lstlisting\}.*?\\end\{lstlisting\}", "", tex, flags=_re.DOTALL)
        self.assertNotIn(r"\immediate\write18", active_tex)
        self.assertNotIn(r"\write18{id}", active_tex)
        self.assertNotIn(r"\includegraphics[width=0.75\linewidth,height=0.58\textheight,keepaspectratio]{fig.png}", active_tex)

        # 3. Typst injection escaped & unclosed fence closed
        evil_typ_md = (
            "# Title\n\n"
            'Leak: #read("/etc/passwd") and #eval("1+1") and // comment\n\n'
            "```python\n"
            "x = 1\n"
        )
        typ = TypstExporter.convert_markdown_to_typst(evil_typ_md)
        self.assertIn(r'\#read("/etc/passwd")', typ)
        self.assertIn(r'\#eval("1+1")', typ)
        self.assertTrue(typ.rstrip().endswith("```"))

        # 4. Cyclic project graph terminates cleanly
        class _Item:
            def __init__(self, iid, children):
                self.id = iid
                self.type = "text"
                self.children = children
                self.is_unused = False

        class _CyclicProj:
            title = "Cycle"
            author = "Tester"
            root_item_ids = ["a"]
            items = {"a": _Item("a", ["b"]), "b": _Item("b", ["a"])}

            def get_text(self, iid):
                return f"Content of {iid}"

        res = TypstExporter.export_project(_CyclicProj())
        self.assertIn("Content of a", res["typst"])
        self.assertIn("Content of b", res["typst"])


if __name__ == "__main__":
    unittest.main()
