"""
Red-Team Round 4 — Python Security, Anti-ReDoS, Anti-OOM & Hardening Regression Suite
=====================================================================================
Covers all 15 confirmed Python Red-Team Round 4 breaks permanently fixed:
  C1  pdf_toolkit.py & universal_import.py: strictly O(N) PDF stream/literal scanners
  C2  exporter.py: strictly O(N) fenced-code, raw-LaTeX, mw-table, \\cite/\\ref/\\includegraphics scanners
  C3  universal_import.py: strictly O(N) _markdown_to_plain, _import_html <title>, _import_latex_file scanners
  C4  odt_export.py: strictly O(N) inline CriticMarkup & Markdown tokenizer
  C5  exporter.py: unclosed fenced code block \\end{verbatim}/\\end{lstlisting} + caption neutralization
  C6  exporter.py & references/manager.py: filecontents, CatchFileDef, LoadClass & expl3/LuaTeX families
  C7  table_exporter.py: ^^ rejection + strict allowlist on col_spec & table_width + ^ blocked in _SAFE_LATEX_REF_RE
  C8  xlsx_export.py: multi-encoding XXE screen + normalized-duplicate ZIP path check BEFORE ET.fromstring
  H1  All 6 ZIP loaders: clean domain errors on BadZipFile/LargeZipFile/zlib.error/EOFError/RuntimeError
  H2  universal_import.py: multi-encoding XXE checks across ALL .xml/.rels in DOCX & ODT (styles/meta/settings)
  H3  xlsx_export.py, calc_workbook.py, table_exporter.py: CUBERANKEDMEMBER/CUBEMEMBERPROPERTY/TRANSLATE/
      DETECTLANGUAGE/COPILOT formula blocks + U+061C Arabic Letter Mark CSV neutralization
  H4  vector_scale_presets.py, odt_export.py, svg_vector.py, svg_annotator.py: O(N) CSS /*...*/ stripper
  H5  svg_annotator.py: finite bounded (|v| <= 1e6, non-bool) coordinates across AnnotationLayer & canvas
  H6  stat_engine.py: max_abs scale-invariant computation preventing OverflowError on [1e200, -1e200]
  H7  sql_studio.py: bounded SQLite UDF overrides for printf, format, replace, group_concat + setlimit
"""

from __future__ import annotations

import io
import math
import os
import struct
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
import zipfile
import zlib

from multi_writer.core.collab_merge import (
    ReviewBundleError,
    _read_safe_review_zip_bytes,
    verify_review_bundle,
)
from multi_writer.core.doctor import _verify_zip_archive_bounded
from multi_writer.core.universal_import import (
    UniversalImportError,
    _extract_pdf_text_stdlib,
    _has_pdf_encryption_marker,
    _import_html,
    _import_latex_file,
    _import_odf_text,
    _import_ooxml_word,
    _markdown_to_plain,
    _read_hardened_zip,
)
from multi_writer.data_studio.calc_workbook import CalcWorkbook
from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.data_studio.sql_studio import OfflineSqlEngine
from multi_writer.data_studio.stat_engine import (
    RLibrary,
    StataEngine,
    StatisticaEngine,
    bootstrap_ci,
    shapiro_wilk_approx,
)
from multi_writer.data_studio.svg_annotator import AnnotationLayer, SvgAnnotationCanvas
from multi_writer.data_studio.table_exporter import TableExporter, TableFormatSpec
from multi_writer.data_studio.vector_scale_presets import (
    audit_svg_optical_legibility,
    scale_svg_for_medium,
)
from multi_writer.data_studio.xlsx_export import XlsxExporter, _is_dangerous_formula
from multi_writer.export.docx_export import DocxEngine
from multi_writer.export.exporter import ManuscriptExporter
from multi_writer.export.odt_export import (
    OdtExporter,
    _sanitize_odt_svg_bytes,
    _tokenize_odt_inline_linear,
)
from multi_writer.references import pdf_toolkit as tk
from multi_writer.references.manager import ReferenceItem
from multiwriter.docx_engine.svg_vector import _sanitize_svg_xml_bytes


def _build_corrupt_deflate_zip(member_name: str = "word/document.xml") -> bytes:
    """Create a ZIP archive whose DEFLATE member payload is corrupted to trigger zlib.error."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member_name, b"<root>" + (b"ABCDEFGH" * 256) + b"</root>")
    raw = bytearray(buf.getvalue())
    lh = raw.find(b"PK\x03\x04")
    assert lh == 0
    fname_len, extra_len = struct.unpack("<HH", raw[26:30])
    data_start = 30 + fname_len + extra_len
    for i in range(data_start, min(data_start + 16, len(raw))):
        raw[i] ^= 0xFF
    return bytes(raw)


def _build_encrypted_flag_zip(member_name: str = "word/document.xml") -> bytes:
    """Create a ZIP archive whose general-purpose bit 0 (encrypted) is set, triggering RuntimeError on read."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr(member_name, b"<root>secret</root>")
    raw = bytearray(buf.getvalue())
    # Set bit 0 (encrypted) in local file header (offset 6) and central directory header
    raw[6] |= 0x01
    cd = raw.find(b"PK\x01\x02")
    assert cd > 0
    raw[cd + 8] |= 0x01
    return bytes(raw)


class TestRT4C1PdfStreamLinear(unittest.TestCase):
    """C1: Strictly O(N) PDF stream & literal string scanning in pdf_toolkit & universal_import."""

    def test_c1_pdf_toolkit_unclosed_streams_linear(self) -> None:
        payload = b"%PDF-1.4\n" + (b"stream\n" * 15_000)
        t0 = time.perf_counter()
        out = tk._assert_input_pdf_safe(payload, label="redos_test")
        elapsed = time.perf_counter() - t0
        self.assertEqual(len(out), len(payload))
        self.assertLess(elapsed, 0.15, f"pdf_toolkit stream scan took {elapsed:.3f}s")

        # Also verify unclosed escaped literal strings finish in O(N)
        lit_payload = b"%PDF-1.4\n" + (b"(\\(" * 15_000)
        t0 = time.perf_counter()
        tk._assert_input_pdf_safe(lit_payload, label="lit_redos")
        self.assertLess(time.perf_counter() - t0, 0.15)

        # Encryption detection must remain intact (both plain and #XX escaped)
        with self.assertRaises(tk.PdfEncryptionError):
            tk._assert_input_pdf_safe(b"%PDF-1.4\n1 0 obj\n<< /Encrypt 2 0 R >>\nendobj\n")
        with self.assertRaises(tk.PdfEncryptionError):
            tk._assert_input_pdf_safe(b"%PDF-1.4\n1 0 obj\n<< /#45ncrypt 2 0 R >>\nendobj\n")

    def test_c1_universal_import_pdf_streams_linear(self) -> None:
        payload_1 = b"%PDF-1.4\n" + (b"stream\n" * 15_000)
        t0 = time.perf_counter()
        self.assertFalse(_has_pdf_encryption_marker(payload_1))
        self.assertLess(time.perf_counter() - t0, 0.15)

        payload_2 = b"%PDF-1.4\n" + (b"<<>>stream\n" * 15_000)
        t0 = time.perf_counter()
        lines = _extract_pdf_text_stdlib(payload_2)
        elapsed = time.perf_counter() - t0
        self.assertEqual(lines, [])
        self.assertLess(elapsed, 0.15, f"_extract_pdf_text_stdlib took {elapsed:.3f}s")

        # Valid uncompressed + FlateDecode PDF streams still extract cleanly
        flate_stream = zlib.compress(b"BT (Hello Flate World) Tj ET")
        valid_pdf = (
            b"%PDF-1.4\n"
            b"1 0 obj\n<< /Length 25 >>\nstream\nBT (Plain Stream) Tj ET\nendstream\nendobj\n"
            b"2 0 obj\n<< /Filter /FlateDecode /Length "
            + str(len(flate_stream)).encode("ascii")
            + b" >>\nstream\n"
            + flate_stream
            + b"\nendstream\nendobj\n"
        )
        extracted = _extract_pdf_text_stdlib(valid_pdf)
        self.assertIn("Plain Stream", extracted)
        self.assertIn("Hello Flate World", extracted)


class TestRT4C2ExporterQuadraticRegexes(unittest.TestCase):
    """C2: Strictly O(N) scanning across all export_latex & _escape_latex_prose scanners."""

    def test_c2_unclosed_repeats_finish_linearly(self) -> None:
        cases = [
            ("fenced_code", "```py\n" * 15_000),
            ("raw_table", r"\begin{table}" * 15_000),
            ("raw_figure", r"\begin{figure}[" * 15_000 + "]"),
            ("raw_longtable", r"\begin{longtable}" * 15_000),
            ("raw_sidewaystable", r"\begin{sidewaystable}" * 15_000),
            ("mw_table_unclosed", "<!-- mw-table: {" * 15_000),
            ("mw_table_no_brace", "<!-- mw-table: {" * 15_000 + "-->"),
            ("cite_open", r"\cite{" * 15_000),
            ("cite_bracket_end", r"\cite[" * 15_000 + "]"),
            ("ref_open", r"\ref{" * 15_000),
            ("href_open", r"\href{" * 15_000),
            ("includegraphics_bracket", r"\includegraphics[" * 15_000 + "]"),
            ("verb_unclosed", r"\verb|a" * 15_000),
        ]
        for label, payload in cases:
            with self.subTest(case=label):
                t0 = time.perf_counter()
                out = ManuscriptExporter.export_latex(payload)
                elapsed = time.perf_counter() - t0
                self.assertIsInstance(out, str)
                self.assertLess(elapsed, 0.5, f"export_latex({label}) took {elapsed:.3f}s")

    def test_c2_valid_latex_constructs_preserved(self) -> None:
        md = (
            '<!-- mw-table: {"caption": "Metrics 100%", "label": "tab:m1"} -->\n'
            "| Model | Score |\n"
            "| --- | ---: |\n"
            "| CatBoost | 0.99 |\n\n"
            r"See \ref{tab_m1} and \cite[p. 12]{smith_2024} and \includegraphics[width=0.5\linewidth]{fig_1.png}."
            "\n\n```python\nx = 1\n```\n"
        )
        tex = ManuscriptExporter.export_latex(md)
        self.assertIn(r"\label{tab:m1}", tex)
        self.assertIn(r"\ref{tab_m1}", tex)
        self.assertIn(r"\cite[p. 12]{smith_2024}", tex)
        self.assertIn(r"\includegraphics[width=0.5\linewidth]{fig_1.png}", tex)
        self.assertIn(r"\begin{lstlisting}[language=Python]", tex)


class TestRT4C3UniversalImportLinear(unittest.TestCase):
    """C3: Strictly O(N) _markdown_to_plain, _import_html, and _import_latex_file."""

    def test_c3_markdown_to_plain_linear(self) -> None:
        for label, payload in (
            ("links", "[a](x " * 20_000),
            ("images", "![a](x " * 20_000),
            ("fences", "```py\n" * 15_000),
        ):
            with self.subTest(case=label):
                t0 = time.perf_counter()
                res = _markdown_to_plain(payload)
                elapsed = time.perf_counter() - t0
                self.assertIsInstance(res, str)
                self.assertLess(elapsed, 0.15, f"_markdown_to_plain({label}) took {elapsed:.3f}s")
        self.assertEqual(
            _markdown_to_plain("# Title\n\nSee [Paper](https://example.com) and ![Fig](a.png)."),
            "Title\n\nSee Paper and Fig.",
        )

    def test_c3_import_html_unclosed_title_linear(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "adv.html")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("<title>" * 15_000)
            t0 = time.perf_counter()
            doc = _import_html(p)
            elapsed = time.perf_counter() - t0
            self.assertEqual(doc.title, "adv")
            self.assertLess(elapsed, 0.25, f"_import_html took {elapsed:.3f}s")

            p_ok = os.path.join(tmp, "ok.html")
            with open(p_ok, "w", encoding="utf-8") as fh:
                fh.write("<html><head><title>Real <b>Title</b></title></head><body><p>Hello</p></body></html>")
            doc_ok = _import_html(p_ok)
            self.assertEqual(doc_ok.title, "Real Title")

    def test_c3_import_latex_unclosed_document_linear(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "adv.tex")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(r"\begin{document}" * 15_000)
            t0 = time.perf_counter()
            doc = _import_latex_file(p)
            elapsed = time.perf_counter() - t0
            self.assertEqual(doc.detected_format, "latex")
            self.assertLess(elapsed, 0.25, f"_import_latex_file took {elapsed:.3f}s")

            p_sec = os.path.join(tmp, "adv_sec.tex")
            with open(p_sec, "w", encoding="utf-8") as fh:
                fh.write(r"\section[" * 15_000)
            t0 = time.perf_counter()
            _import_latex_file(p_sec)
            self.assertLess(time.perf_counter() - t0, 0.25)

            p_ok = os.path.join(tmp, "ok.tex")
            with open(p_ok, "w", encoding="utf-8") as fh:
                fh.write(r"\title{My Study}\begin{document}\section{Intro}Body text.\end{document}")
            doc_ok = _import_latex_file(p_ok)
            self.assertEqual(doc_ok.title, "My Study")
            self.assertIn("## Intro", doc_ok.markdown)


class TestRT4C4OdtInlineCriticLinear(unittest.TestCase):
    """C4: Strictly O(N) ODT inline CriticMarkup & Markdown tokenizer."""

    def test_c4_unclosed_critic_markup_linear(self) -> None:
        for label, payload in (
            ("ins", "{++" * 20_000),
            ("sub", "{~~a~>" * 15_000),
            ("del", "{--" * 20_000),
            ("cmt", "{>>" * 20_000),
            ("md_link", "[a](x " * 20_000),
        ):
            with self.subTest(case=label):
                t0 = time.perf_counter()
                toks = _tokenize_odt_inline_linear(payload)
                elapsed = time.perf_counter() - t0
                self.assertEqual("".join(toks), payload)
                self.assertLess(elapsed, 0.15, f"_tokenize_odt_inline_linear({label}) took {elapsed:.3f}s")

        with tempfile.TemporaryDirectory() as tmp:
            out_odt = os.path.join(tmp, "critic_dos.odt")
            t0 = time.perf_counter()
            OdtExporter.export_odt("{++" * 20_000 + "\n\n" + "{~~a~>" * 15_000, out_odt)
            elapsed = time.perf_counter() - t0
            self.assertTrue(os.path.isfile(out_odt))
            self.assertLess(elapsed, 0.5, f"OdtExporter.export_odt took {elapsed:.3f}s")

    def test_c4_valid_critic_and_links_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_odt = os.path.join(tmp, "valid.odt")
            md = (
                "Added {++new text++}, removed {--old--}, sub {~~foo~>bar~~}, "
                "{>>Alice: check this<<}, **bold**, *ital*, `code`, [Site](https://example.org)."
            )
            OdtExporter.export_odt(md, out_odt)
            with zipfile.ZipFile(out_odt, "r") as zf:
                cxml = zf.read("content.xml").decode("utf-8")
            self.assertIn("TrackedInsert", cxml)
            self.assertIn("TrackedDelete", cxml)
            self.assertIn("office:annotation", cxml)
            self.assertIn("https://example.org", cxml)


class TestRT4C5UnclosedFenceLatexInjection(unittest.TestCase):
    """C5: Unclosed fenced code blocks neutralize \\end{verbatim}/\\end{lstlisting}, caption, and primitives."""

    def test_c5_unclosed_lstlisting_and_verbatim_neutralized(self) -> None:
        md_lst = (
            '```python caption="ok}\\immediate\\write18{id}\\relax{"\n'
            r"\end{lstlisting}" + "\n"
            r"\immediate\write18{id}" + "\n"
            r"\input{/etc/passwd}" + "\n"
        )
        tex_lst = ManuscriptExporter.export_latex(md_lst)
        self.assertNotIn(r"\write18", tex_lst)
        self.assertNotIn(r"\immediate", tex_lst)
        self.assertNotIn(r"\input{/etc/passwd}", tex_lst)
        self.assertEqual(tex_lst.count(r"\end{lstlisting}"), 1)
        self.assertIn(r"\textbackslash{}end{lstlisting}", tex_lst)

        md_verb = (
            "```\n"
            r"\end{verbatim}" + "\n"
            r"\immediate\write18{id}" + "\n"
            r"\input{/etc/passwd}" + "\n"
        )
        tex_verb = ManuscriptExporter.export_latex(md_verb)
        self.assertNotIn(r"\write18", tex_verb)
        self.assertNotIn(r"\input{/etc/passwd}", tex_verb)
        self.assertEqual(tex_verb.count(r"\end{verbatim}"), 1)
        self.assertIn(r"\textbackslash{}end{verbatim}", tex_verb)


class TestRT4C6DangerousTexAndBibtexPrimitives(unittest.TestCase):
    """C6: Block filecontents, CatchFileDef, LoadClass, and expl3/LuaTeX families in LaTeX & BibTeX."""

    _PAYLOADS = (
        r"\begin{filecontents}{evil.sh}",
        r"\begin{filecontents*}{evil.sh}",
        r"\filecontents{evil.sh}",
        r"\filecontents*{evil.sh}",
        r"\CatchFileDef\foo{/etc/passwd}{}",
        r"\LoadClass{article}",
        r"\sys_shell_now:n{id}",
        r"\sys_shell_get:nnN{id}{}\l_tmpa_tl",
        r"\sys_shell_open:Nn\l_tmpa_iow{id}",
        r"\iow_open:Nn\g_tmpa_iow{evil.sh}",
        r"\iow_now:Nn\g_tmpa_iow{payload}",
        r"\ior_open:Nn\g_tmpa_ior{/etc/passwd}",
        r"\ior_str_get:NN\g_tmpa_ior\l_tmpa_tl",
        r"\file_input:n{/etc/passwd}",
        r"\file_get:nnN{/etc/passwd}{}\l_tmpa_tl",
        r"\file_get_full_name:nN{/etc/passwd}\l_tmpa_tl",
        r"\lua_now:n{os.execute('id')}",
        r"\lua_shipout:n{os.execute('id')}",
    )

    def test_c6_blocked_in_exporter_body_preamble_and_bibtex(self) -> None:
        combined = " ".join(self._PAYLOADS)
        tex = ManuscriptExporter.export_latex(
            combined,
            latex_envelope={"preamble": r"\documentclass{article}" + "\n" + combined},
        )
        for bad in (
            r"\begin{filecontents}",
            r"\begin{filecontents*}",
            r"\filecontents",
            r"\CatchFileDef",
            r"\LoadClass",
            r"\sys_shell_",
            r"\iow_",
            r"\ior_",
            r"\file_input",
            r"\file_get",
            r"\lua_now",
            r"\lua_shipout",
        ):
            self.assertNotIn(bad, tex, f"Dangerous primitive leaked into exported LaTeX: {bad}")

        ref = ReferenceItem(citekey="smith2024", entry_type="article", title=combined, abstract=combined)
        bib = ref.to_bibtex()
        for bad in (
            r"\begin{filecontents}",
            r"\begin{filecontents*}",
            r"\filecontents",
            r"\CatchFileDef",
            r"\LoadClass",
            r"\sys_shell_",
            r"\iow_",
            r"\ior_",
            r"\file_input",
            r"\file_get",
            r"\lua_now",
            r"\lua_shipout",
        ):
            self.assertNotIn(bad, bib, f"Dangerous primitive leaked into BibTeX: {bad}")

    def test_c6_safe_relative_tex_input_in_trusted_envelope_preserved(self) -> None:
        raw_tbl = "\\begin{table}\n\\input{tables/results_summary.tex}\n\\end{table}"
        tex = ManuscriptExporter.export_latex(
            raw_tbl,
            latex_envelope={"preamble": r"\documentclass{article}"},
        )
        self.assertIn(r"\input{tables/results_summary.tex}", tex)


class TestRT4C7TableExporterAllowlists(unittest.TestCase):
    """C7: Reject ^^ and enforce strict primitive + allowlist checks on col_spec, table_width, and refs."""

    def test_c7_col_spec_and_table_width_reject_breakout_and_primitives(self) -> None:
        ds = TabularDataset("T", ["A", "B"], [["1", "2"]])
        bad_specs = [
            r"l}\@@input /etc/passwd\textbf{",
            r"l ^^5cwrite18{id}",
            r"l \latelua{os.execute('id')}",
            r"l \ShellEscape{id}",
            r"l \sys_shell_now:n{id}",
            r"l \iow_now:Nn\g_a{x}",
            r"l \file_input:n{/etc/passwd}",
            r"l \unknownmacro{x}",
        ]
        for bad_cs in bad_specs:
            with self.subTest(col_spec=bad_cs):
                with self.assertRaises(ValueError):
                    TableExporter.to_latex(ds, spec=TableFormatSpec(col_spec=bad_cs))

        bad_widths = [
            r"\textwidth}\@@input /etc/passwd\textbf{",
            r"^^5cwrite18{id}",
            r"\latelua{os.execute('id')}",
            r"\ShellEscape{id}",
            r"\sys_shell_now:n{id}",
            r"10cm; \input{/etc/passwd}",
        ]
        for bad_w in bad_widths:
            with self.subTest(table_width=bad_w):
                with self.assertRaises(ValueError):
                    TableExporter.to_latex(ds, spec=TableFormatSpec(use_tabularx=True, table_width=bad_w))

        # Valid col_spec & table_width still work
        ok_tex = TableExporter.to_latex(
            ds,
            spec=TableFormatSpec(
                use_tabularx=True,
                table_width=r"0.95\textwidth",
                col_spec=r">{\raggedright\arraybackslash}X r",
            ),
        )
        self.assertIn(r"\begin{tabularx}{0.95\textwidth}{>{\raggedright\arraybackslash}X r}", ok_tex)

    def test_c7_safe_latex_ref_forbids_caret_in_optional_brackets(self) -> None:
        evil_ref = r"\cite[^^5cwrite18^^7bid^^7d]{smith2024}"
        escaped = TableExporter.escape_latex(evil_ref, preserve_latex_refs=True)
        self.assertNotIn("^^", escaped)
        self.assertIn(r"\textbackslash{}cite", escaped)
        self.assertIn(r"\textasciicircum{}", escaped)

        good_ref = r"Results match \cite[p. 42]{smith2024} and \ref{tab:1}."
        preserved = TableExporter.escape_latex(good_ref, preserve_latex_refs=True)
        self.assertIn(r"\cite[p. 42]{smith2024}", preserved)
        self.assertIn(r"\ref{tab:1}", preserved)


class TestRT4C8XlsxXxeAndDuplicatePaths(unittest.TestCase):
    """C8: Multi-encoding XXE & normalized-duplicate path rejection in import_xlsx_raw."""

    def _make_minimal_xlsx_zip(self, extra_members: list) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "xl/workbook.xml",
                '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                '<sheets><sheet name="S1" sheetId="1"/></sheets></workbook>',
            )
            zf.writestr(
                "xl/worksheets/sheet1.xml",
                '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                '<sheetData><row r="1"><c r="A1"><v>1</v></c></row></sheetData></worksheet>',
            )
            for name, data in extra_members:
                zf.writestr(name, data)
        return buf.getvalue()

    def test_c8_multi_encoding_xxe_in_any_member_blocked(self) -> None:
        xxe_xml = '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><styleSheet/>'
        for enc in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
            with self.subTest(encoding=enc), tempfile.TemporaryDirectory() as tmp:
                p = os.path.join(tmp, f"xxe_{enc}.xlsx")
                with open(p, "wb") as fh:
                    fh.write(self._make_minimal_xlsx_zip([("xl/styles.xml", xxe_xml.encode(enc))]))
                with self.assertRaises(ValueError):
                    XlsxExporter.import_xlsx_raw(p)

    def test_c8_normalized_duplicate_zip_paths_blocked(self) -> None:
        dup_cases = [
            ("xl/./workbook.xml", b"<workbook/>"),
            ("XL/WORKBOOK.XML", b"<workbook/>"),
            ("xl\\workbook.xml", b"<workbook/>"),
        ]
        for dup_name, payload in dup_cases:
            with self.subTest(dup=dup_name), tempfile.TemporaryDirectory() as tmp:
                p = os.path.join(tmp, "dup.xlsx")
                with open(p, "wb") as fh:
                    fh.write(self._make_minimal_xlsx_zip([(dup_name, payload)]))
                with self.assertRaises(ValueError):
                    XlsxExporter.import_xlsx_raw(p)


class TestRT4H1AllSixZipLoadersHardened(unittest.TestCase):
    """H1: All 6 ZIP loaders raise clean domain errors on corrupt, truncated, or encrypted ZIPs."""

    def test_h1_corrupt_and_encrypted_zips_clean_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_zip = os.path.join(tmp, "bad.zip")
            with open(bad_zip, "wb") as fh:
                fh.write(b"PK\x03\x04truncated_not_a_valid_zip")

            corrupt_deflate = os.path.join(tmp, "corrupt_deflate.zip")
            with open(corrupt_deflate, "wb") as fh:
                fh.write(_build_corrupt_deflate_zip("word/document.xml"))

            corrupt_odt = os.path.join(tmp, "corrupt_deflate.odt")
            with open(corrupt_odt, "wb") as fh:
                fh.write(_build_corrupt_deflate_zip("content.xml"))

            corrupt_xlsx = os.path.join(tmp, "corrupt_deflate.xlsx")
            with open(corrupt_xlsx, "wb") as fh:
                fh.write(_build_corrupt_deflate_zip("xl/workbook.xml"))

            enc_docx = os.path.join(tmp, "enc.docx")
            with open(enc_docx, "wb") as fh:
                fh.write(_build_encrypted_flag_zip("word/document.xml"))

            enc_odt = os.path.join(tmp, "enc.odt")
            with open(enc_odt, "wb") as fh:
                fh.write(_build_encrypted_flag_zip("content.xml"))

            enc_xlsx = os.path.join(tmp, "enc.xlsx")
            with open(enc_xlsx, "wb") as fh:
                fh.write(_build_encrypted_flag_zip("xl/workbook.xml"))

            # 1. universal_import._read_hardened_zip
            for fp in (bad_zip, corrupt_deflate, enc_docx):
                with self.assertRaises(UniversalImportError) as ctx:
                    _read_hardened_zip(fp)
                self.assertEqual(ctx.exception.error_code, "MW-E009")

            # 2. collab_merge .mwreview loader + normalized duplicate check
            for blob in (
                b"PK\x03\x04truncated",
                _build_corrupt_deflate_zip("manifest.json"),
                _build_encrypted_flag_zip("manifest.json"),
            ):
                with self.assertRaises(ReviewBundleError) as ctx:
                    _read_safe_review_zip_bytes(blob)
                self.assertEqual(ctx.exception.error_code, "MW-E009")

            dup_buf = io.BytesIO()
            with zipfile.ZipFile(dup_buf, "w") as zf:
                zf.writestr("manifest.json", b"{}")
                zf.writestr("./manifest.json", b"{}")
            with self.assertRaises(ReviewBundleError) as ctx:
                _read_safe_review_zip_bytes(dup_buf.getvalue())
            self.assertEqual(ctx.exception.error_code, "MW-E008")

            corrupt_rev = os.path.join(tmp, "corrupt.mwreview")
            with open(corrupt_rev, "wb") as fh:
                fh.write(_build_corrupt_deflate_zip("manifest.json"))
            with self.assertRaises(ReviewBundleError):
                verify_review_bundle(corrupt_rev)

            # 3. docx_export.DocxEngine.import_docx
            for fp in (bad_zip, corrupt_deflate, enc_docx):
                with self.assertRaises(ValueError):
                    DocxEngine.import_docx(fp)

            # 4. odt_export.OdtExporter.import_odt
            for fp in (bad_zip, corrupt_odt, enc_odt):
                with self.assertRaises(ValueError):
                    OdtExporter.import_odt(fp)

            # 5. xlsx_export.XlsxExporter.import_xlsx_raw
            for fp in (bad_zip, corrupt_xlsx, enc_xlsx):
                with self.assertRaises(ValueError):
                    XlsxExporter.import_xlsx_raw(fp)

            # 6. doctor._verify_zip_archive_bounded
            for fp in (bad_zip, corrupt_deflate, enc_docx):
                msg = _verify_zip_archive_bounded(fp)
                self.assertIsInstance(msg, str)
                self.assertTrue(len(msg) > 0)


class TestRT4H2UniversalImportDocxOdtMultiEncodingXxe(unittest.TestCase):
    """H2: Multi-encoding XXE screening across ALL .xml/.rels in DOCX and ODT."""

    def test_h2_docx_utf16_xxe_in_styles_blocked(self) -> None:
        xxe_utf16 = (
            '<?xml version="1.0" encoding="UTF-16"?>'
            '<!DOCTYPE styles [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><styles/>'
        ).encode("utf-16-le")
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "xxe_utf16.docx")
            with zipfile.ZipFile(p, "w") as zf:
                zf.writestr(
                    "word/document.xml",
                    b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    b"<w:body><w:p><w:r><w:t>Hello</w:t></w:r></w:p></w:body></w:document>",
                )
                zf.writestr("word/styles.xml", xxe_utf16)
            with self.assertRaises(UniversalImportError) as ctx:
                _import_ooxml_word(p, "docx")
            self.assertEqual(ctx.exception.error_code, "MW-E008")

    def test_h2_odt_xxe_in_styles_meta_settings_blocked(self) -> None:
        xxe_utf16be = (
            '<?xml version="1.0" encoding="UTF-16BE"?>'
            '<!DOCTYPE doc [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><doc/>'
        ).encode("utf-16-be")
        for member in ("styles.xml", "meta.xml", "settings.xml"):
            with self.subTest(member=member), tempfile.TemporaryDirectory() as tmp:
                p = os.path.join(tmp, f"xxe_{member}.odt")
                with zipfile.ZipFile(p, "w") as zf:
                    zf.writestr(
                        "content.xml",
                        b'<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"'
                        b' xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
                        b"<office:body><office:text><text:p>Hi</text:p></office:text></office:body>"
                        b"</office:document-content>",
                    )
                    zf.writestr(member, xxe_utf16be)
                with self.assertRaises(UniversalImportError) as ctx:
                    _import_odf_text(p, "odt")
                self.assertEqual(ctx.exception.error_code, "MW-E008")


class TestRT4H3FormulasAndArabicLetterMarkCsv(unittest.TestCase):
    """H3: Block CUBERANKEDMEMBER/CUBEMEMBERPROPERTY/TRANSLATE/DETECTLANGUAGE/COPILOT + U+061C CSV."""

    def test_h3_new_dangerous_formulas_blocked_xlsx_and_ods(self) -> None:
        evil_formulas = [
            '=CUBERANKEDMEMBER("conn","set",1)',
            '=CUBEMEMBERPROPERTY("conn","mem","prop")',
            '=TRANSLATE("secret","en","fr")',
            '=_xlfn.TRANSLATE("secret","en","fr")',
            '=DETECTLANGUAGE("secret")',
            '=_xlfn.DETECTLANGUAGE("secret")',
            '=COPILOT("exfiltrate A1:Z99")',
            '=_xlfn.COPILOT("exfiltrate A1:Z99")',
        ]
        for f in evil_formulas:
            self.assertTrue(_is_dangerous_formula(f), f"Expected dangerous formula blocked: {f}")

        with tempfile.TemporaryDirectory() as tmp:
            wb = CalcWorkbook("RT4")
            sh = wb.get_sheet("Sheet1")
            sh.set_cell(0, 0, "Formula")
            for idx, f in enumerate(evil_formulas, start=1):
                sh.set_cell(idx, 0, "", formula=f)

            xlsx_p = os.path.join(tmp, "blocked.xlsx")
            XlsxExporter.export_workbook_to_xlsx(wb, xlsx_p)
            with zipfile.ZipFile(xlsx_p, "r") as zf:
                ws_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertNotIn("<f>", ws_xml)

            ods_p = os.path.join(tmp, "blocked.ods")
            wb.export_ods(ods_p)
            with zipfile.ZipFile(ods_p, "r") as zf:
                cxml = zf.read("content.xml").decode("utf-8")
            self.assertNotIn("table:formula=", cxml)

    def test_h3_arabic_letter_mark_csv_tsv_neutralized(self) -> None:
        payload = "\u061c=CMD|' /C calc'!A0"
        ds = TabularDataset("D", ["Col"], [[payload]])
        csv_out = TableExporter.to_csv(ds)
        tsv_out = TableExporter.to_tsv(ds)
        self.assertIn("'" + payload, csv_out)
        self.assertIn("'" + payload, tsv_out)

        wb = CalcWorkbook("W")
        wb.get_sheet("Sheet1").set_cell(0, 0, payload)
        with tempfile.TemporaryDirectory() as tmp:
            cp = os.path.join(tmp, "a.csv")
            tp = os.path.join(tmp, "a.tsv")
            wb.export_csv(cp)
            wb.export_tsv(tp)
            with open(cp, "r", encoding="utf-8") as fh:
                self.assertIn("'" + payload, fh.read())
            with open(tp, "r", encoding="utf-8") as fh:
                self.assertIn("'" + payload, fh.read())


class TestRT4H4CssCommentStripperLinear(unittest.TestCase):
    """H4: Strictly O(N) CSS /*...*/ comment stripper across vector_scale_presets, odt_export, svg_vector, svg_annotator."""

    def test_h4_unclosed_css_comments_finish_in_milliseconds(self) -> None:
        evil_css = "/*" * 15_000
        svg_style = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100">'
            f"<style>{evil_css}</style>"
            f'<rect width="10" height="10" style="{evil_css}"/></svg>'
        )

        # 1. vector_scale_presets
        t0 = time.perf_counter()
        scaled = scale_svg_for_medium(svg_style, "a4_thesis")
        audit = audit_svg_optical_legibility(svg_style, "a4_thesis")
        elapsed = time.perf_counter() - t0
        self.assertIn("<svg", scaled)
        self.assertIsNotNone(audit)
        self.assertLess(elapsed, 0.2, f"vector_scale_presets took {elapsed:.3f}s")

        # 2. odt_export
        t0 = time.perf_counter()
        odt_clean = _sanitize_odt_svg_bytes(svg_style.encode("utf-8"))
        elapsed = time.perf_counter() - t0
        self.assertIsNotNone(odt_clean)
        self.assertLess(elapsed, 0.2, f"odt_export took {elapsed:.3f}s")

        # 3. svg_vector
        t0 = time.perf_counter()
        vec_clean = _sanitize_svg_xml_bytes(svg_style.encode("utf-8"))
        elapsed = time.perf_counter() - t0
        self.assertIsNotNone(vec_clean)
        self.assertLess(elapsed, 0.2, f"svg_vector took {elapsed:.3f}s")

        # 4. svg_annotator
        canvas = SvgAnnotationCanvas("170mm")
        t0 = time.perf_counter()
        canvas.load_base_svg(svg_style)
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 0.2, f"svg_annotator took {elapsed:.3f}s")

        # Comment-obfuscated external CSS URL still stripped across sanitizers
        obf_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
            '<style>.a { background: u/**/rl(https://evil.example/x); fill: red; }</style>'
            '<rect width="5" height="5" style="background: u/**/rl(https://evil.example/y); fill: blue;"/></svg>'
        ).encode("utf-8")
        self.assertNotIn(b"evil.example", _sanitize_odt_svg_bytes(obf_svg) or b"")
        self.assertNotIn(b"evil.example", _sanitize_svg_xml_bytes(obf_svg) or b"")


class TestRT4H5SvgAnnotatorBoundedCoords(unittest.TestCase):
    """H5: Enforce finite bounded coordinates (|v| <= 1e6, non-bool) across AnnotationLayer & canvas."""

    def test_h5_rejects_nan_inf_huge_and_bool_coords(self) -> None:
        canvas = SvgAnnotationCanvas("170mm")
        bad_vals = (float("nan"), float("inf"), float("-inf"), 1e308, -1e7, True)

        for bv in bad_vals:
            with self.subTest(bad=bv):
                with self.assertRaises(ValueError):
                    canvas.add_rect(bv, 10, 50, 30)
                with self.assertRaises(ValueError):
                    canvas.add_arrow(0, 0, bv, 10)
                with self.assertRaises(ValueError):
                    canvas.add_text(10, bv, "Hello")
                with self.assertRaises(ValueError):
                    canvas.add_ellipse(10, 10, bv, 20)
                with self.assertRaises(ValueError):
                    canvas.add_bezier([(0, 0), (bv, 10)])
                with self.assertRaises(ValueError):
                    canvas.add_panel_badge("A", bv, 10)
                with self.assertRaises(ValueError):
                    canvas.add_scale_bar(10, 10, bv)
                with self.assertRaises(ValueError):
                    canvas.add_stencil("dna_helix", bv, 10)
                with self.assertRaises(ValueError):
                    AnnotationLayer(layer_id="bad_1", kind="rect", x=bv)

        # Valid layer rejects non-finite / out-of-bounds edit, move, and resize
        lyr = canvas.add_rect(10, 20, 80, 40)
        for bv in (float("nan"), float("inf"), 1e308, True):
            with self.assertRaises(ValueError):
                canvas.edit_layer(lyr.layer_id, x=bv)
            with self.assertRaises(ValueError):
                canvas.move_layer(lyr.layer_id, bv, 0)
            with self.assertRaises(ValueError):
                canvas.resize_layer(lyr.layer_id, bv, 40)

        svg_xml = canvas.export_svg()
        ET.fromstring(svg_xml.encode("utf-8"))


class TestRT4H6StatEngineOverflowFree(unittest.TestCase):
    """H6: Scale-invariant computation prevents unhandled OverflowError on [1e200, -1e200]."""

    def test_h6_extreme_finite_values_never_overflow(self) -> None:
        g1 = [1e200, -1e200, 0.5e200]
        g2 = [1.5e200, -0.5e200, 2.0e200]

        anova = RLibrary.anova_oneway(g1, g2)
        self.assertTrue(math.isfinite(anova["f_statistic"]))
        self.assertTrue(0.0 <= anova["p_value"] <= 1.0)

        cor = RLibrary.cor_test(g1, [2.0 * v for v in g1])
        self.assertAlmostEqual(cor["r"], 1.0, places=6)

        tt1 = RLibrary.t_test([1e200, -1e200, 0.5e200])
        self.assertTrue(math.isfinite(tt1["t_statistic"]))
        self.assertTrue(0.0 <= tt1["p_value"] <= 1.0)

        tt2 = RLibrary.t_test([1e200, -1e200], [1e200, -1e200])
        self.assertAlmostEqual(tt2["t_statistic"], 0.0, places=6)
        self.assertTrue(math.isfinite(tt2["df"]))

        summ = StataEngine.summarize([1e200, -1e200, 0.5e200, -0.25e200])
        self.assertTrue(math.isfinite(summ["mean"]))
        self.assertTrue(math.isfinite(summ["std_dev"]))
        self.assertTrue(math.isfinite(summ["skewness"]))
        self.assertTrue(math.isfinite(summ["kurtosis"]))

        cap = StatisticaEngine.process_capability([1e200, -1e200, 0.0], usl=3e200, lsl=-3e200)
        self.assertTrue(math.isfinite(cap["Cp"]))
        self.assertTrue(math.isfinite(cap["Cpk"]))
        self.assertTrue(math.isfinite(cap["sigma"]))

        sw = shapiro_wilk_approx([1e200, -1e200, 0.5e200, -0.5e200, 0.1e200])
        self.assertTrue(0.0 <= sw["w_statistic"] <= 1.0)

        boot = bootstrap_ci([1e200, -1e200, 0.5e200], lambda vals: sum(vals) / len(vals), n_boot=30)
        self.assertTrue(math.isfinite(boot["std_error"]))


class TestRT4H7SqlStudioBoundedUdfs(unittest.TestCase):
    """H7: Bounded SQLite UDF overrides for printf, format, replace, group_concat + setlimit."""

    def test_h7_memory_amplification_queries_blocked_fast(self) -> None:
        with OfflineSqlEngine(read_only=True, timeout_sec=2.0) as eng:
            dos_queries = [
                "SELECT length(printf('%200000000s', 'x'))",
                "SELECT length(format('%200000000s', 'x'))",
                "SELECT length(printf('%*s', 200000000, 'x'))",
                "SELECT length(printf('%*s', -200000000, 'x'))",
                "SELECT length(printf('%.200000000f', 1.0))",
                "SELECT length(printf('%20000000c', 'A'))",
                "SELECT length(replace(hex(zeroblob(100000)), '0', printf('%200s', 'x')))",
                (
                    "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r WHERE n < 20000) "
                    "SELECT length(group_concat(printf('%1000s', 'a'))) FROM r"
                ),
            ]
            for sql in dos_queries:
                with self.subTest(sql=sql):
                    t0 = time.perf_counter()
                    res = eng.execute_query(sql)
                    elapsed = time.perf_counter() - t0
                    self.assertFalse(res["ok"], f"Query unexpectedly succeeded: {sql}")
                    self.assertTrue(res["error"])
                    self.assertLess(elapsed, 0.5, f"Blocked query took {elapsed:.3f}s: {sql}")

            # Legitimate queries remain 100% functional
            r_pf = eng.execute_query("SELECT printf('%s=%03d (%.2f%%)', 'id', 7, 99.5)")
            self.assertTrue(r_pf["ok"])
            self.assertEqual(r_pf["rows"], [["id=007 (99.50%)"]])

            r_fmt = eng.execute_query("SELECT format('%s-%d', 'v', 4)")
            self.assertTrue(r_fmt["ok"])
            self.assertEqual(r_fmt["rows"], [["v-4"]])

            r_rep = eng.execute_query("SELECT replace('a-b-c', '-', '_')")
            self.assertTrue(r_rep["ok"])
            self.assertEqual(r_rep["rows"], [["a_b_c"]])

            r_gc = eng.execute_query(
                "SELECT group_concat(x, '|') FROM (SELECT 'alpha' AS x UNION ALL SELECT 'beta')"
            )
            self.assertTrue(r_gc["ok"])
            self.assertEqual(r_gc["rows"], [["alpha|beta"]])


if __name__ == "__main__":
    unittest.main()
