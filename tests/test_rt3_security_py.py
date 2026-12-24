"""
Red-Team Round 3 — Python Security, Anti-DoS & Hardening Regression Suite
=========================================================================
Covers all 10 confirmed Python Red-Team Round 3 breaks permanently fixed:
  #2  pdf_toolkit.py: PNG predictor OOM/type checks, XRef pre-decode cap checks,
      extract_pdf_text_pages & _parse_pdf_document /Pages DAG/cycle/count caps
  #4  universal_import.py & exporter.py: O(N) BibTeX scanner, linear math & MD link scanners
  #5  exporter.py & references/manager.py: expanded TeX/Lua/expl3 primitives,
      unconditional ^^ caret/hex neutralization, md_img_to_latex bracket stripping
  #6  table_exporter.py, calc_workbook.py & xlsx_export.py: invisible/bidi/C1 CSV
      prefixes, \\Z newline bypass fix, CELL/CUBE*/PY/IMAGE/STOCKHISTORY blocks
  #7  vector_scale_presets.py, odt_export.py, svg_vector.py & svg_annotator.py:
      element-scoped href allowlist (http(s) on <a> ONLY), CSS image-set() block,
      SvgAnnotationCanvas dimension caps & audit_svg_optical_legibility 1e308 FAIL
  #9  universal_import.py, docx_export.py & odt_export.py: structured ZIP stream
      corruption / encryption errors (MW-E009 / ValueError)
  #10 stat_engine.py & math_prog.py: PMT/NPV/IRR overflow & denom==0 guards,
      pchisq/pf/PCA scale-safe overflow guards, hypot norm/QR, Simpson/RK4 span guard
  #11 sql_studio.py: dict param key+value NUL/surrogate/int64 validation,
      cur.execute exception handling, memory-capped zeroblob/randomblob
  #12 ai/skills.py: reject ASCII control chars (<32 or 127) BEFORE .strip()
  #14 latex_ast.py & exporter.py: O(N) precomputed brace map for 50k nested braces,
      PUA sentinel stripping + per-call random nonce preventing block forgery
"""

from __future__ import annotations

import ast
import io
import math
import os
import pathlib
import struct
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
import zipfile
import zlib
from unittest import mock

from multi_writer.ai.skills import _resolve_jailed_project_file
from multi_writer.core.security import SecurityError
from multi_writer.core.universal_import import (
    UniversalImportError,
    _import_bibtex,
    _read_hardened_zip,
)
from multi_writer.data_studio.calc_workbook import CalcWorkbook
from multi_writer.data_studio.math_prog import MatrixEngine, OptimizeEngine
from multi_writer.data_studio.sql_studio import OfflineSqlEngine
from multi_writer.data_studio.stat_engine import (
    ExcelEngine,
    StatDistributions,
    StatisticaEngine,
)
from multi_writer.data_studio.svg_annotator import SvgAnnotationCanvas
from multi_writer.data_studio.table_exporter import TableExporter
from multi_writer.data_studio.vector_scale_presets import (
    audit_svg_optical_legibility,
    scale_svg_for_medium,
)
from multi_writer.data_studio.xlsx_export import XlsxExporter, _is_dangerous_formula
from multi_writer.export.docx_export import DocxEngine
from multi_writer.export.exporter import ManuscriptExporter
from multi_writer.export.odt_export import OdtExporter, _sanitize_odt_svg_bytes
from multi_writer.references import pdf_toolkit as tk
from multi_writer.references.manager import ReferenceItem, ReferenceManager
from multiwriter.docx_engine.svg_vector import _sanitize_svg_xml_bytes
from multiwriter.parser.latex_ast import clean_plain_text

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _build_pdf_from_objects(objects: dict, root_id: int = 1, extra_trailer: bytes = b"") -> bytes:
    """Build a classic PDF with exact xref byte offsets for arbitrary object dicts."""
    buf = bytearray(b"%PDF-1.4\n")
    offsets = {}
    max_id = max(objects.keys())
    for oid in sorted(objects.keys()):
        offsets[oid] = len(buf)
        buf.extend(f"{oid} 0 obj\n".encode("ascii"))
        buf.extend(objects[oid])
        buf.extend(b"\nendobj\n")
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {max_id + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for oid in range(1, max_id + 1):
        if oid in offsets:
            buf.extend(f"{offsets[oid]:010d} 00000 n \n".encode("ascii"))
        else:
            buf.extend(b"0000000000 65535 f \n")
    buf.extend(
        f"trailer\n<< /Size {max_id + 1} /Root {root_id} 0 R ".encode("ascii")
        + extra_trailer
        + f">>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


def _build_corrupt_deflate_zip(member_name: str = "word/document.xml") -> bytes:
    """Create a ZIP archive whose DEFLATE member bytes are corrupted to trigger zlib.error on read."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member_name, b"<root>" + (b"ABCDEFGH" * 256) + b"</root>")
    raw = bytearray(buf.getvalue())
    # Locate the first local file header (PK\x03\x04), skip header + filename + extra to corrupt compressed stream
    lh = raw.find(b"PK\x03\x04")
    assert lh == 0
    fname_len, extra_len = struct.unpack("<HH", raw[26:30])
    data_start = 30 + fname_len + extra_len
    for i in range(data_start, min(data_start + 16, len(raw))):
        raw[i] ^= 0xFF
    return bytes(raw)


class TestRT3Break02PdfToolkit(unittest.TestCase):
    """Break #2: PNG predictor OOM/type checks, XRef pre-decode cap checks, /Pages DAG/cycle guards."""

    def test_02a_png_predictor_empty_data_type_checks_and_column_cap(self) -> None:
        # Empty data with valid columns returns b"" immediately without allocating
        self.assertEqual(tk._decode_png_predictor(b"", 16, 12), b"")
        # Huge columns (10^12) rejected fail-closed (NEVER allocates bytearray(10^12))
        with self.assertRaises(tk.PdfValidationError):
            tk._decode_png_predictor(b"", 10**12, 12)
        with self.assertRaises(tk.PdfValidationError):
            tk._decode_png_predictor(b"\x00\x01\x02", 10**12, 12)
        with self.assertRaises(tk.PdfValidationError):
            tk._decode_png_predictor(b"\x00\x01\x02", 10, 12)

        # Non-int / bool parameters rejected cleanly
        for bad_args in (
            (b"\x00\x01", 1, tk.PdfName("Evil")),
            (b"\x00\x01", True, 12),
            (b"\x00\x01", 1, True),
            (b"\x00\x01", 1, 12, True, 8),
            (b"\x00\x01", 1, 12, 1, False),
            (b"\x00\x01", 1, 12, 1, 7),
        ):
            with self.assertRaises(tk.PdfValidationError):
                tk._decode_png_predictor(*bad_args)

        # _decode_stream_bytes rejects /Predictor /Evil and oversized /Columns as PdfValidationError
        flate_empty = zlib.compress(b"")
        for bad_dp in (
            tk.PdfDict({"Predictor": tk.PdfName("Evil"), "Columns": 4}),
            tk.PdfDict({"Predictor": 12, "Columns": tk.PdfName("Evil")}),
            tk.PdfDict({"Predictor": 12, "Columns": 10**12}),
            tk.PdfDict({"Predictor": 12, "Columns": 4, "Colors": tk.PdfName("Bad")}),
            tk.PdfDict({"Predictor": 12, "Columns": 4, "BitsPerComponent": True}),
        ):
            stm = tk.PdfStream(
                tk.PdfDict({"Filter": tk.PdfName("FlateDecode"), "DecodeParms": bad_dp}),
                flate_empty,
            )
            with self.assertRaises(tk.PdfValidationError):
                tk._decode_stream_bytes(stm)

    def test_02b_xref_stream_caps_validated_before_decode_stream_bytes(self) -> None:
        # /Filter /ASCIIHexDecode + /Index [0 999999999] MUST raise security PdfValidationError
        # (NOT UNSUPPORTED_FILTER) so pypdf fallback can NEVER be triggered.
        xref_obj = (
            b"1 0 obj\n"
            b"<< /Type /XRef /Size 2 /W [1 2 1] /Index [0 999999999] "
            b"/Filter /ASCIIHexDecode /Length 4 >>\n"
            b"stream\n0000\nendstream\n"
            b"endobj\n"
        )
        pdf = b"%PDF-1.5\n" + xref_obj + b"startxref\n9\n%%EOF\n"

        fake_pypdf = mock.MagicMock()
        fake_pypdf.PdfReader.side_effect = AssertionError(
            "pypdf fallback MUST NOT run on XRef /Index cap violation!"
        )
        with mock.patch.object(tk, "PYPDF_AVAILABLE", True), mock.patch.object(tk, "_pypdf_mod", fake_pypdf):
            with self.assertRaises(tk.PdfValidationError) as ctx:
                tk._parse_pdf_document(pdf, label="xref_index_bomb")
            self.assertNotEqual(ctx.exception.code, "UNSUPPORTED_FILTER")
            fake_pypdf.PdfReader.assert_not_called()

    def test_02c_extract_pdf_text_pages_enforces_pages_dag_before_pypdf(self) -> None:
        # Build a /Pages DAG diamond where root /Pages references child 3 0 R twice
        dag_pdf = _build_pdf_from_objects({
            1: b"<< /Type /Catalog /Pages 2 0 R >>",
            2: b"<< /Type /Pages /Kids [3 0 R 3 0 R] /Count 2 >>",
            3: b"<< /Type /Pages /Kids [4 0 R 4 0 R] /Count 2 >>",
            4: b"<< /Type /Page /Parent 3 0 R /MediaBox [0 0 612 792] >>",
        })
        fake_pypdf = mock.MagicMock()
        fake_pypdf.PdfReader.side_effect = AssertionError(
            "pypdf.PdfReader MUST NOT be called before doc.get_pages() validates /Pages tree!"
        )
        with mock.patch.object(tk, "PYPDF_AVAILABLE", True), mock.patch.object(tk, "_pypdf_mod", fake_pypdf):
            with self.assertRaises(tk.PdfValidationError):
                tk.extract_pdf_text_pages(dag_pdf)
            fake_pypdf.PdfReader.assert_not_called()

    def test_02d_parse_pdf_document_pypdf_fallback_blocks_pages_dag_and_cycles(self) -> None:
        # Craft a valid-looking PDF with an ASCIIHexDecode XRef stream (triggering UNSUPPORTED_FILTER)
        # and verify _validate_pypdf_page_tree blocks a DAG reader BEFORE reader.pages is iterated!
        xref_obj = (
            b"1 0 obj\n"
            b"<< /Type /XRef /Size 2 /W [1 1 1] /Index [0 2] /Filter /ASCIIHexDecode /Length 2 >>\n"
            b"stream\n00\nendstream\nendobj\n"
        )
        pdf = b"%PDF-1.5\n" + xref_obj + b"startxref\n9\n%%EOF\n"

        class _FakeRef:
            def __init__(self, idnum: int, target: dict):
                self.idnum = idnum
                self.generation = 0
                self._target = target

            def get_object(self):
                return self._target

        leaf = {"/Type": "/Page"}
        leaf_ref = _FakeRef(4, leaf)
        mid = {"/Type": "/Pages", "/Kids": [leaf_ref, leaf_ref]}
        mid_ref = _FakeRef(3, mid)
        root_pages = {"/Type": "/Pages", "/Kids": [mid_ref, mid_ref]}
        root_pages_ref = _FakeRef(2, root_pages)
        catalog = {"/Type": "/Catalog", "/Pages": root_pages_ref}

        class _ExplodingReader:
            is_encrypted = False
            trailer = {"/Root": _FakeRef(1, catalog)}

            @property
            def pages(self):
                raise AssertionError("reader.pages MUST NOT be accessed on a DAG /Pages tree!")

        fake_pypdf = mock.MagicMock()
        fake_pypdf.PdfReader.return_value = _ExplodingReader()
        with mock.patch.object(tk, "PYPDF_AVAILABLE", True), mock.patch.object(tk, "_pypdf_mod", fake_pypdf):
            with self.assertRaises(tk.PdfValidationError):
                tk._parse_pdf_document(pdf, label="dag_via_pypdf_fallback")


class TestRT3Break04ReDoS(unittest.TestCase):
    """Break #4: O(N) BibTeX importer and linear math/link scanners in exporter.py."""

    def test_04a_import_bibtex_linear_on_hostile_unclosed_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hostile_bib = os.path.join(tmp, "hostile.bib")
            pathlib.Path(hostile_bib).write_text("@article{" * 11000, encoding="utf-8")
            t0 = time.perf_counter()
            doc = _import_bibtex(hostile_bib)
            dt = time.perf_counter() - t0
            self.assertLess(dt, 0.15, f"_import_bibtex took {dt:.3f}s (budget 0.15s)")
            self.assertEqual(doc.metadata["entry_count"], 0)

            # Verify valid BibTeX with nested braces parses accurately
            good_bib = os.path.join(tmp, "good.bib")
            pathlib.Path(good_bib).write_text(
                '@article{smith2024,\n  author = {Smith, Jane},\n  title = {{DNA} Copy Number {Variation}},\n  year = 2024\n}\n',
                encoding="utf-8",
            )
            good_doc = _import_bibtex(good_bib)
            self.assertEqual(good_doc.metadata["entry_count"], 1)
            self.assertEqual(good_doc.metadata["entries"][0]["citekey"], "smith2024")
            self.assertIn("DNA", good_doc.metadata["entries"][0]["title"])

    def test_04b_exporter_linear_on_hostile_dollars_and_links(self) -> None:
        t0 = time.perf_counter()
        out_dollars = ManuscriptExporter.export_latex("$" * 100000, None)
        dt_dollars = time.perf_counter() - t0
        self.assertLess(dt_dollars, 0.25, f"export_latex('$'*100000) took {dt_dollars:.3f}s")
        self.assertIn("\\end{document}", out_dollars)

        t0 = time.perf_counter()
        out_links = ManuscriptExporter.export_latex("[a](http://x " * 8000, None)
        dt_links = time.perf_counter() - t0
        self.assertLess(dt_links, 0.20, f"export_latex('[a](http://x '*8000) took {dt_links:.3f}s")
        self.assertIn("\\end{document}", out_links)

        t0 = time.perf_counter()
        out_imgs = ManuscriptExporter.export_latex("![a](http://x " * 8000, None)
        dt_imgs = time.perf_counter() - t0
        self.assertLess(dt_imgs, 0.20, f"export_latex('![a](http://x '*8000) took {dt_imgs:.3f}s")
        self.assertIn("\\end{document}", out_imgs)

        t0 = time.perf_counter()
        imp = ManuscriptExporter.import_latex("$" * 100000)
        dt_imp = time.perf_counter() - t0
        self.assertLess(dt_imp, 0.25, f"import_latex('$'*100000) took {dt_imp:.3f}s")
        self.assertIsInstance(imp, dict)


class TestRT3Break05LatexBibtexInjection(unittest.TestCase):
    """Break #5: Expanded TeX/Lua/expl3 primitives, unconditional ^^ caret escape, md_img_to_latex brackets."""

    PRIMITIVES = [
        r"\write18{id}",
        r"\write\f{x}",
        r"\immediate\write18{id}",
        r"\openin\f=/etc/passwd",
        r"\openout\f=pwn.tex",
        r"\closein\f",
        r"\closeout\f",
        r"\newwrite\f",
        r"\newread\f",
        r"\input{/etc/passwd}",
        r"\@@input /etc/passwd",
        r"\InputIfFileExists{/etc/passwd}{}{}",
        r"\include{secret}",
        r"\includeonly{secret}",
        r"\lstinputlisting{/etc/passwd}",
        r"\verbatiminput{/etc/passwd}",
        r"\directlua{os.execute('id')}",
        r"\latelua{os.execute('id')}",
        r"\luaexec{os.execute('id')}",
        r"\luacode{os.execute('id')}",
        r"\begin{luacode}os.execute('id')\end{luacode}",
        r"\catcode`\@=11",
        r"\special{ps:evil}",
        r"\readline0 to \x",
        r"\read0 to \x",
        r"\ShellEscape{id}",
        r"\csname write\endcsname",
        r"\expandafter\a\b",
        r"\scantokens{\a}",
        r"\pdfprimitive\a",
        r"\pdffilesize{/etc/passwd}",
        r"\pdffiledump offset 0 length 10 {/etc/passwd}",
        r"\pdfmdfivesum file {/etc/passwd}",
        r"\pdffilemoddate{/etc/passwd}",
        r"\pdfextension{x}",
        r"\pdffeedback{x}",
        r"\sys_shell_now:n{id}",
        r"\sys_shell_get:nnN{id}{}\x",
        r"\iow_open:Nn\g_tmpa_iow{pwn.txt}",
        r"\ior_open:Nn\g_tmpa_ior{/etc/passwd}",
        r"\file_get:nnN{/etc/passwd}{}\x",
        r"\def\x{y}",
        r"\edef\x{y}",
        r"\xdef\x{y}",
        r"\gdef\x{y}",
        r"\let\a\b",
        r"\futurelet\a\b",
        r"\usepackage{shellesc}",
        r"\RequirePackage{luacode}",
    ]

    def test_05a_all_dangerous_tex_primitives_neutralized_in_latex_and_bibtex(self) -> None:
        # Check direct neutralization + export_latex body + BibTeX export
        body_md = "\n".join(self.PRIMITIVES)
        tex = ManuscriptExporter.export_latex(body_md, None)
        doc_body = tex.split("\\begin{document}", 1)[1]

        mgr = ReferenceManager()
        mgr.add(
            ReferenceItem(
                citekey="rt3test",
                entry_type="article",
                title=" ".join(self.PRIMITIVES[:25]),
                abstract=" ".join(self.PRIMITIVES[25:]),
                year="2026",
            )
        )
        with tempfile.TemporaryDirectory() as tmp:
            bib_path = os.path.join(tmp, "rt3.bib")
            mgr.export_bibtex(bib_path)
            bib_text = pathlib.Path(bib_path).read_text(encoding="utf-8")

        active_tokens = [
            r"\write18", r"\write\\", r"\immediate", r"\openin", r"\openout",
            r"\closein", r"\closeout", r"\newwrite", r"\newread", r"\input{",
            r"\@@input", r"\InputIfFileExists", r"\include{", r"\includeonly",
            r"\lstinputlisting", r"\verbatiminput", r"\directlua", r"\latelua",
            r"\luaexec", r"\luacode", r"\begin{luacode}", r"\catcode", r"\special",
            r"\readline", r"\read0", r"\ShellEscape", r"\csname", r"\endcsname",
            r"\expandafter", r"\scantokens", r"\pdfprimitive", r"\pdffilesize",
            r"\pdffiledump", r"\pdfmdfivesum", r"\pdffilemoddate", r"\pdfextension",
            r"\pdffeedback", r"\sys_shell_now:n", r"\sys_shell_get:nnN",
            r"\iow_open:Nn", r"\ior_open:Nn", r"\file_get:nnN",
            r"\def\\", r"\edef", r"\xdef", r"\gdef", r"\let\\", r"\futurelet",
            r"\usepackage{shellesc}", r"\RequirePackage",
        ]
        for tok in active_tokens:
            check_tok = tok.replace("\\\\", "\\")
            self.assertNotIn(check_tok, doc_body, f"Active primitive {check_tok!r} leaked in export_latex body")
            self.assertNotIn(check_tok, bib_text, f"Active primitive {check_tok!r} leaked in BibTeX")

    def test_05b_caret_hex_escapes_neutralized_without_backslash(self) -> None:
        # Payloads contain ZERO backslashes — must still be neutralized unconditionally!
        payload = "^^5cwrite18{id} and ^^5cinput{/etc/passwd} and ^^^^005c"
        tex = ManuscriptExporter.export_latex(payload, None)
        self.assertNotIn("^^", tex)

        mgr = ReferenceManager()
        mgr.add(ReferenceItem(citekey="caret2026", title=payload, year="2026"))
        with tempfile.TemporaryDirectory() as tmp:
            bp = os.path.join(tmp, "caret.bib")
            mgr.export_bibtex(bp)
            bib = pathlib.Path(bp).read_text(encoding="utf-8")
        self.assertNotIn("^^", bib)

    def test_05c_md_img_to_latex_strips_brackets_and_neutralizes_options(self) -> None:
        md = r"![Cap](fig.png){width=0.5\linewidth]{pwn}\immediate\write18{id}[}"
        tex = ManuscriptExporter.export_latex(md, None)
        self.assertNotIn(r"\write18", tex)
        self.assertNotIn(r"\immediate", tex)
        # Ensure the single \includegraphics[...] has balanced single bracket pair with no injected ']'
        inc_line = [ln for ln in tex.splitlines() if r"\includegraphics" in ln][0]
        self.assertEqual(inc_line.count("["), 1, f"Bracket breakout in {inc_line!r}")
        self.assertEqual(inc_line.count("]"), 1, f"Bracket breakout in {inc_line!r}")


class TestRT3Break06SpreadsheetInjection(unittest.TestCase):
    """Break #6: Invisible/bidi/C1 CSV prefixes, \\Z newline bypass, CELL/CUBE*/PY/IMAGE/STOCKHISTORY."""

    def test_06a_csv_neutralizes_trailing_newline_and_unicode_control_prefixes(self) -> None:
        payloads = [
            "+1\n",
            "-1\n",
            "+1\n=CMD|'/C calc'!A0",
            "\u200b=SUM(1,1)",
            "\u200f=CMD|'/C calc'!A0",
            "\u202e+1+1",
            "\u00ad=1+1",
            "\u180e-1+1",
            "\u2060@SUM(1,1)",
            "\x7f=1+1",
            "\x85=1+1",
            "\x9f=1+1",
            "\ufeff=1+1",
        ]
        for p in payloads:
            self.assertTrue(
                TableExporter._neutralize_csv_cell(p).startswith("'"),
                f"TableExporter failed to neutralize {p!r}",
            )
            self.assertTrue(
                CalcWorkbook._neutralize_csv_cell(p).startswith("'"),
                f"CalcWorkbook failed to neutralize {p!r}",
            )
        # Safe signed finite numbers with NO newline remain unquoted
        for safe_num in ("+42", "-3.14", "-1.5e-4", "+0.0"):
            self.assertEqual(TableExporter._neutralize_csv_cell(safe_num), safe_num)
            self.assertEqual(CalcWorkbook._neutralize_csv_cell(safe_num), safe_num)

    def test_06b_dangerous_excel_ods_functions_blocked(self) -> None:
        dangerous_formulas = [
            '=CELL("filename", A1)',
            '=CUBEVALUE("conn", "[Measures].[X]")',
            '=CUBEMEMBER("conn", "[Measures].[X]")',
            '=CUBESET("conn", "[Measures].[X]")',
            '=CUBEKPIMEMBER("conn", "KPI", 1)',
            '=PY("import os; os.system(\'id\')")',
            '=_xlfn.PY("print(1)")',
            '=IMAGE("https://evil.invalid/pixel.png")',
            '=_xlfn.IMAGE("https://evil.invalid/pixel.png")',
            '=STOCKHISTORY("MSFT", "2024-01-01")',
            '=_xlfn.STOCKHISTORY("MSFT", "2024-01-01")',
        ]
        for f in dangerous_formulas:
            self.assertTrue(_is_dangerous_formula(f), f"Failed to flag dangerous formula {f!r}")

        wb = CalcWorkbook(name="RT3Test")
        sh = wb.get_sheet("Sheet1")
        for idx, f in enumerate(dangerous_formulas):
            sh.set_cell(idx, 0, None, formula=f)

        with tempfile.TemporaryDirectory() as tmp:
            xlsx_path = os.path.join(tmp, "rt3.xlsx")
            ods_path = os.path.join(tmp, "rt3.ods")
            XlsxExporter.export_workbook_to_xlsx(wb, xlsx_path)
            wb.export_ods(ods_path)

            with zipfile.ZipFile(xlsx_path, "r") as zf:
                sheet_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertNotIn("<f>", sheet_xml, "Dangerous formula leaked as live <f> in XLSX!")

            with zipfile.ZipFile(ods_path, "r") as zf:
                content_xml = zf.read("content.xml").decode("utf-8")
            self.assertNotIn("table:formula=", content_xml, "Dangerous formula leaked as live table:formula in ODS!")


class TestRT3Break07SvgSsrfImageSetOverflow(unittest.TestCase):
    """Break #7: Element-scoped SVG hrefs, CSS image-set() block, canvas & optical audit overflow."""

    SSRF_AND_IMAGESET_SVG = (
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        'viewBox="0 0 200 100">'
        '<defs><rect id="box" width="10" height="10"/></defs>'
        '<style>'
        '.leak1 { background-image: image-set("https://evil.invalid/a.png" 1x); }'
        '.leak2 { background-image: -webkit-image-set("https://evil.invalid/b.png" 1x); }'
        '.leak3 { background-image: -moz-image-set("https://evil.invalid/c.png" 1x); }'
        '.ok { fill: #112233; }'
        '</style>'
        '<a href="https://example.org/docs"><text x="5" y="15">SafeLink</text></a>'
        '<use href="https://evil.invalid/ssrf.svg#p"/>'
        '<use xlink:href="http://evil.invalid/ssrf2.svg#p"/>'
        '<use href="data:image/png;base64,iVBORw0KGgo="/>'
        '<use href="#box"/>'
        '<image href="https://evil.invalid/pixel.png" width="10" height="10"/>'
        '<image xlink:href="data:image/png;base64,iVBORw0KGgo=" width="10" height="10"/>'
        '<feImage xlink:href="https://evil.invalid/filter.png"/>'
        '<feImage href="#box"/>'
        '<rect x="0" y="0" width="10" height="10" '
        'style="background-image: -webkit-image-set(\'https://evil.invalid/inline.png\' 1x); stroke-width: 1px"/>'
        '</svg>'
    )

    def _verify_svg_policy(self, label: str, xml_str: str) -> None:
        self.assertNotIn("evil.invalid", xml_str.lower(), f"{label} leaked external SSRF/image-set URL")
        self.assertNotIn("image-set", xml_str.lower(), f"{label} leaked CSS image-set()")
        root = ET.fromstring(xml_str.encode("utf-8"))
        found_a_href = False
        found_use_frag = False
        found_img_data = False
        for el in root.iter():
            tag = el.tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower()
            for ak, av in el.attrib.items():
                la = ak.rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower()
                if la == "href":
                    if tag == "a" and av == "https://example.org/docs":
                        found_a_href = True
                    elif tag == "use":
                        self.assertTrue(av.startswith("#"), f"{label} allowed non-fragment <use href={av!r}>")
                        if av == "#box":
                            found_use_frag = True
                    elif tag in ("image", "feimage"):
                        self.assertFalse(
                            av.lower().startswith(("http://", "https://")),
                            f"{label} allowed external URL on <{tag}>: {av!r}",
                        )
                        if av.startswith("data:image/png;base64,"):
                            found_img_data = True
        self.assertTrue(found_a_href, f"{label} unexpectedly stripped valid <a href='https://...'>")
        self.assertTrue(found_use_frag, f"{label} unexpectedly stripped valid <use href='#box'>")
        self.assertTrue(found_img_data, f"{label} unexpectedly stripped valid raster data URI on <image>")

    def test_07a_all_four_svg_modules_enforce_href_scope_and_block_image_set(self) -> None:
        # 1. vector_scale_presets
        scaled = scale_svg_for_medium(self.SSRF_AND_IMAGESET_SVG, "a4_thesis")
        self._verify_svg_policy("vector_scale_presets", scaled)

        # 2. odt_export
        odt_bytes = _sanitize_odt_svg_bytes(self.SSRF_AND_IMAGESET_SVG.encode("utf-8"))
        self.assertIsNotNone(odt_bytes)
        self._verify_svg_policy("odt_export", odt_bytes.decode("utf-8"))

        # 3. svg_vector
        vec_bytes = _sanitize_svg_xml_bytes(self.SSRF_AND_IMAGESET_SVG.encode("utf-8"))
        self.assertIsNotNone(vec_bytes)
        self._verify_svg_policy("svg_vector", vec_bytes.decode("utf-8"))

        # 4. svg_annotator
        canvas = SvgAnnotationCanvas("170mm")
        canvas.load_base_svg(self.SSRF_AND_IMAGESET_SVG, is_path=False)
        out_svg = canvas.export_svg()
        self._verify_svg_policy("svg_annotator", out_svg)

    def test_07b_svg_canvas_dimension_caps_and_optical_audit_overflow(self) -> None:
        for bad_w, bad_h in (
            (1e308, 100.0),
            (100.0, 1e308),
            (float("nan"), 100.0),
            (float("inf"), 100.0),
            (-10.0, 100.0),
            (0.0, 100.0),
            (2e6, 100.0),
            (True, 100.0),
        ):
            with self.assertRaises(ValueError, msg=f"SvgAnnotationCanvas accepted ({bad_w!r}, {bad_h!r})"):
                SvgAnnotationCanvas(width_mm=bad_w, height_mm=bad_h)

        # audit_svg_optical_legibility must emit FAIL on 1e308 dims/viewBox
        for bad_svg in (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1e308mm" height="100mm" viewBox="0 0 100 100"><text font-size="12pt">Hi</text></svg>',
            '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 1e308 1e308"><text font-size="12pt">Hi</text></svg>',
        ):
            rep = audit_svg_optical_legibility(bad_svg, "a4_thesis")
            self.assertEqual(rep.status, "FAIL", f"Expected FAIL on {bad_svg}")
            self.assertFalse(rep.passed)


class TestRT3Break09CorruptZipHandling(unittest.TestCase):
    """Break #9: Corrupt DEFLATE / encrypted ZIP members raise structured UniversalImportError / ValueError."""

    def test_09_corrupt_zip_streams_raise_structured_errors(self) -> None:
        corrupt_docx_bytes = _build_corrupt_deflate_zip("word/document.xml")
        corrupt_odt_bytes = _build_corrupt_deflate_zip("content.xml")

        with tempfile.TemporaryDirectory() as tmp:
            p_zip = os.path.join(tmp, "corrupt.docx")
            pathlib.Path(p_zip).write_bytes(corrupt_docx_bytes)
            with self.assertRaises(UniversalImportError) as ctx:
                _read_hardened_zip(p_zip)
            self.assertEqual(ctx.exception.error_code, "MW-E009")

        with zipfile.ZipFile(io.BytesIO(corrupt_docx_bytes), "r") as zf:
            with self.assertRaises(ValueError):
                DocxEngine._read_zip_member_bounded(zf, "word/document.xml")

        with zipfile.ZipFile(io.BytesIO(corrupt_odt_bytes), "r") as zf:
            with self.assertRaises(ValueError):
                OdtExporter._read_zip_member_streaming(zf, "content.xml")


class TestRT3Break10NumericalOverflow(unittest.TestCase):
    """Break #10: Numerical overflow / ZeroDivision / complex / Inf hardening in stat_engine & math_prog."""

    def test_10a_excel_pmt_npv_irr_guards(self) -> None:
        # PMT rate <= -1.0 (previously complex or ZeroDivisionError)
        with self.assertRaises(ValueError):
            ExcelEngine.PMT(-1.0, 12, 1000.0, end_period=False)
        with self.assertRaises(ValueError):
            ExcelEngine.PMT(-2.0, 0.5, 1000.0)
        # PMT overflow
        with self.assertRaises(ValueError):
            ExcelEngine.PMT(10.0, 1000, 1000.0)
        with self.assertRaises(ValueError):
            ExcelEngine.PMT(0.5, 10, 1e308)

        # NPV overflow and denom==0.0 underflow
        with self.assertRaises(ValueError):
            ExcelEngine.NPV(1e10, [-100.0] + [10.0] * 40)
        with self.assertRaises(ValueError):
            ExcelEngine.NPV(-0.9999999999, [-100.0] + [10.0] * 40)

        # IRR extreme discount factor overflow/underflow
        with self.assertRaises(ValueError):
            ExcelEngine.IRR([-100.0] + [1.0] * 40, guess=1e10)

    def test_10b_distributions_and_pca_overflow_safe(self) -> None:
        # pchisq and pf never raise OverflowError or return NaN even at 1e308
        for q, df in ((1.0, 1e308), (1e308, 1e308), (1e308, 2.0), (1e10, 1e10)):
            p = StatDistributions.pchisq(q, df)
            self.assertTrue(math.isfinite(p) and 0.0 <= p <= 1.0, f"Bad pchisq({q}, {df})={p}")

        for f_v, d1, d2 in ((1.0, 1e308, 1e308), (2.0, 1e308, 5.0), (2.0, 5.0, 1e308), (1e300, 1e300, 1.0)):
            p = StatDistributions.pf(f_v, d1, d2)
            self.assertTrue(math.isfinite(p) and 0.0 <= p <= 1.0, f"Bad pf({f_v}, {d1}, {d2})={p}")

        # Direct _gammainc / _betainc wrap lgamma overflow into ValueError (not OverflowError)
        with self.assertRaises(ValueError):
            StatDistributions._betainc(1e308, 1e308, 0.5)
        with self.assertRaises(ValueError):
            StatDistributions._gammainc(1e308, 1.0)

        # PCA handles large finite values via scale-invariant standardization without OverflowError
        pca_res = StatisticaEngine.pca([[1e200, 1.0], [-1e200, 2.0], [0.0, 3.0]])
        self.assertTrue(all(math.isfinite(ev) for ev in pca_res["eigenvalues"]))
        pca_huge = StatisticaEngine.pca([[1e308, 1.0], [-1e308, 2.0], [0.0, 3.0]])
        self.assertTrue(all(math.isfinite(ev) for ev in pca_huge["eigenvalues"]))

    def test_10c_matrix_hypot_and_simpson_rk4_span_guards(self) -> None:
        nrm = MatrixEngine.norm([1e200, 1e200])
        self.assertTrue(math.isfinite(nrm))
        self.assertAlmostEqual(nrm / 1e200, math.sqrt(2.0), places=10)
        # True overflow (1.5e308 * sqrt(2) > 1.797e308) raises ValueError instead of returning inf
        with self.assertRaises(ValueError):
            MatrixEngine.norm([1.5e308, 1.5e308])

        q, r = MatrixEngine.qr_decomposition([[1e200, 0.0], [0.0, 1e200]])
        self.assertTrue(all(math.isfinite(v) for row in q for v in row))
        self.assertTrue(all(math.isfinite(v) for row in r for v in row))

        with self.assertRaises(ValueError):
            OptimizeEngine.integrate_simpson(lambda x: 1.0, -1e308, 1e308, 10)
        with self.assertRaises(ValueError):
            OptimizeEngine.rk4_ode(lambda t, y: 0.0, 1.0, -1e308, 1e308, 10)


class TestRT3Break11SqlStudioHardening(unittest.TestCase):
    """Break #11: Dict param key/value validation, int64 bounds, and zeroblob/randomblob RAM cap."""

    def test_11_sql_dict_params_int64_and_blob_dos(self) -> None:
        engine = OfflineSqlEngine()
        try:
            # Dict param value & key NUL / lone surrogates / huge int64
            for sql, params in (
                ("SELECT :x", {"x": "a\x00b"}),
                ("SELECT :x", {"x": "\ud800"}),
                ("SELECT :x", {"x\x00y": "ok"}),
                ("SELECT :x", {"\ud800": "ok"}),
                ("SELECT :x", {"x": 1 << 100}),
                ("SELECT ?", [1 << 100]),
                ("SELECT ?", [-(1 << 100)]),
            ):
                res = engine.execute_query(sql, params=params)
                self.assertFalse(res["ok"], f"SQL accepted unsafe params {params!r}")
                self.assertTrue(res["error"])

            # Huge zeroblob / randomblob blocked cleanly without allocating 200 MB RAM
            t0 = time.perf_counter()
            res_zb = engine.execute_query("SELECT zeroblob(200000000)")
            res_rb = engine.execute_query("SELECT randomblob(200000000)")
            dt = time.perf_counter() - t0
            self.assertFalse(res_zb["ok"])
            self.assertFalse(res_rb["ok"])
            self.assertLess(dt, 0.25)

            # Small legitimate calls and valid dict params still work
            ok_zb = engine.execute_query("SELECT length(zeroblob(16)), length(randomblob(16))")
            self.assertTrue(ok_zb["ok"])
            self.assertEqual(ok_zb["rows"], [[16, 16]])
            ok_dict = engine.execute_query("SELECT :val AS v", params={"val": 42})
            self.assertTrue(ok_dict["ok"])
            self.assertEqual(ok_dict["rows"], [[42]])
        finally:
            engine.close()


class TestRT3Break12AiSkillsControlChars(unittest.TestCase):
    """Break #12: _resolve_jailed_project_file rejects ALL ASCII control chars BEFORE .strip()."""

    def test_12_control_chars_rejected_before_strip(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            bad_paths = [
                "notes.md\n",
                "\nnotes.md",
                "notes.md\r",
                "\tnotes.md",
                "notes.md\t",
                "chapters/a\nb.md",
                "chapters/intro.md\x1f",
                "chapters/intro.md\x7f",
                "chapters/intro\x00.md",
            ]
            for rel in bad_paths:
                with self.assertRaises(SecurityError, msg=f"Control char path not blocked: {rel!r}"):
                    _resolve_jailed_project_file(root, rel)

            # Clean path still resolves
            target, norm = _resolve_jailed_project_file(root, "chapters/intro.md")
            self.assertEqual(norm, "chapters/intro.md")
            self.assertTrue(target.endswith(os.path.join("chapters", "intro.md")))


class TestRT3Break14LatexAstAndSentinels(unittest.TestCase):
    """Break #14: O(N) 50k nested braces in latex_ast & PUA sentinel forgery prevention in exporter."""

    def test_14a_clean_plain_text_50k_nested_braces_fast(self) -> None:
        t0 = time.perf_counter()
        out_empty = clean_plain_text("{" * 50000 + "}" * 50000)
        dt1 = time.perf_counter() - t0
        self.assertLess(dt1, 0.50, f"50k empty nested braces took {dt1:.3f}s")
        self.assertEqual(out_empty, "")

        t0 = time.perf_counter()
        out_txt = clean_plain_text("{" * 50000 + "Genomics" + "}" * 50000)
        dt2 = time.perf_counter() - t0
        self.assertLess(dt2, 0.50, f"50k nested braces around text took {dt2:.3f}s")
        self.assertEqual(out_txt, "Genomics")

        t0 = time.perf_counter()
        _ = clean_plain_text(r"\textbf{" * 50000 + "}" * 50000)
        dt3 = time.perf_counter() - t0
        self.assertLess(dt3, 0.50, f"50k nested \\textbf took {dt3:.3f}s")

    def test_14b_export_latex_blocks_pua_sentinel_forgery(self) -> None:
        forged = "[ok](https://example.org) \uE000MWINLBLK0\uE001 \uE000MWMATHEXP0\uE001 $x+1$"
        tex = ManuscriptExporter.export_latex(forged, None)
        self.assertEqual(tex.count("\\href{https://example.org}{ok}"), 1)
        self.assertNotIn("\uE000", tex)
        self.assertNotIn("\uE001", tex)


class TestRT3CodeHygiene(unittest.TestCase):
    """Verify zero unsplit forbidden accession identifiers and zero silent except: pass."""

    OWNED_FILES = [
        "multi_writer/references/pdf_toolkit.py",
        "multi_writer/core/universal_import.py",
        "multi_writer/export/docx_export.py",
        "multi_writer/export/odt_export.py",
        "multi_writer/export/exporter.py",
        "multi_writer/references/manager.py",
        "multiwriter/parser/latex_ast.py",
        "multi_writer/data_studio/table_exporter.py",
        "multi_writer/data_studio/calc_workbook.py",
        "multi_writer/data_studio/xlsx_export.py",
        "multi_writer/data_studio/vector_scale_presets.py",
        "multiwriter/docx_engine/svg_vector.py",
        "multi_writer/data_studio/svg_annotator.py",
        "multi_writer/data_studio/stat_engine.py",
        "multi_writer/data_studio/math_prog.py",
        "multi_writer/data_studio/sql_studio.py",
        "multi_writer/ai/skills.py",
        "tests/test_rt3_security_py.py",
    ]

    def test_zero_forbidden_literals_and_zero_silent_except_pass(self) -> None:
        forbidden = ("EG" + "AF", "EG" + "AN", "D" + "3S")
        for rel in self.OWNED_FILES:
            src = (_REPO_ROOT / rel).read_text(encoding="utf-8")
            for tok in forbidden:
                self.assertNotIn(tok, src, f"Forbidden unsplit identifier {tok!r} in {rel}")
        tree = ast.parse((_REPO_ROOT / "tests/test_rt3_security_py.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                    self.fail(f"Silent except: pass at line {node.lineno} in test_rt3_security_py.py")


if __name__ == "__main__":
    unittest.main()
