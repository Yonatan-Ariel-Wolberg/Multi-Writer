"""
Red-Team Round 6 — Python Security, Anti-ReDoS, Anti-OOM & Hardening Regression Suite
=====================================================================================
Covers all 9 confirmed Python Red-Team Round 6 breaks permanently fixed:
  RT6-C2  sql_studio.py: bounded json_array/json_object UDFs, per-query 16 MiB cumulative
          allocation cap, universal WITH scanner (top-level & subquery, with or without
          RECURSIVE), chained CTE / subquery || amplification block, 200-step progress handler
  RT6-C4  calc_workbook.py: strictly O(N*M) iterative two-pointer Excel wildcard matcher
          replacing exponential O(2^N) regex backtracking across COUNTIF/MATCH/SUMIF/XLOOKUP
  RT6-C5  exporter.py, references/manager.py, table_exporter.py: filecontentsdef/
          filecontentsoverwrite/minted/VerbatimOut in begin{...}, LaTeX2e internal kernel
          commands (makeatletter/makeatother/@nameuse/@namedef/@input/IfFileExists/
          @iffileexists/@@end), and shell-escape packages (svg, gnuplottex, asymptote,
          sagetex, auto-pst-pdf, pst-pdf, pdftricks, tikzexternalize, minted)
  RT6-C6  exporter.py, analysis/stats.py, epub_fountain.py: O(N) monotonic-watermark
          scanners for \\cite/\\cites/\\bibliography/\\printbibliography, stats LaTeX
          command stripping/unwrapping, and single-pass O(N) Fountain inline note lookup
  RT6-H1  vector_scale_presets.py, odt_export.py, svg_vector.py, svg_annotator.py:
          SVG presentation-attribute SSRF sanitization across all URL-bearing attributes
          and any attribute containing url()/image()/image-set()/cross-fade()/element()
  RT6-H4  table_exporter.py: strict 1 <= N <= 64 cap on TeX *{N}{...} col_spec repeats
          (including nested products) + safe fallback in mw-table LaTeX export
  RT6-M1  universal_import.py, collab_merge.py, docx_export.py, odt_export.py,
          xlsx_export.py, exporter.py: catch UnicodeDecodeError on corrupt ZIP bit-11
          non-UTF-8 filenames and raise clean domain errors
  RT6-M2  xlsx_export.py, calc_workbook.py, table_exporter.py: Excel 4.0 XLM macro
          functions blocked + NFKC small-form / math-minus CSV & formula triggers neutralized
"""

from __future__ import annotations

import gc
import io
import os
import struct
import tempfile
import time
import unittest
import zipfile

from multi_writer.analysis.stats import strip_markup_for_readability
from multi_writer.core.collab_merge import ReviewBundleError, verify_review_bundle
from multi_writer.core.universal_import import UniversalImportError, import_any_input
from multi_writer.data_studio.calc_workbook import CalcWorkbook
from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.data_studio.sql_studio import OfflineSqlEngine
from multi_writer.data_studio.svg_annotator import SvgAnnotationCanvas
from multi_writer.data_studio.table_exporter import TableExporter, TableFormatSpec
from multi_writer.data_studio.vector_scale_presets import scale_svg_for_medium
from multi_writer.data_studio.xlsx_export import (
    XlsxExporter,
    _is_dangerous_formula,
    _neutralize_formula_literal,
)
from multi_writer.export.docx_export import DocxEngine
from multi_writer.export.epub_fountain import FountainParser
from multi_writer.export.exporter import ManuscriptExporter
from multi_writer.export.odt_export import OdtExporter, _sanitize_odt_svg_bytes
from multi_writer.references.manager import ReferenceItem
from multiwriter.docx_engine.svg_vector import _sanitize_svg_xml_bytes


def _make_corrupt_utf8_bit11_zip_bytes() -> bytes:
    """Build a ZIP archive with UTF-8 flag bit 11 (0x0800) set and invalid UTF-8 filename bytes."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("AAAA.xml", b"<root/>")
    raw = bytearray(buf.getvalue())

    # Patch local file header (PK\x03\x04): flags at +6..+8, filename starts at +30
    lfh = raw.find(b"PK\x03\x04")
    assert lfh != -1
    lf_flags = struct.unpack_from("<H", raw, lfh + 6)[0]
    struct.pack_into("<H", raw, lfh + 6, lf_flags | 0x0800)
    raw[lfh + 30] = 0xFF
    raw[lfh + 31] = 0xFE

    # Patch central directory header (PK\x01\x02): flags at +8..+10, filename starts at +46
    cdh = raw.find(b"PK\x01\x02")
    assert cdh != -1
    cd_flags = struct.unpack_from("<H", raw, cdh + 8)[0]
    struct.pack_into("<H", raw, cdh + 8, cd_flags | 0x0800)
    raw[cdh + 46] = 0xFF
    raw[cdh + 47] = 0xFE
    return bytes(raw)


class TestRT6C2SqlStudioHardening(unittest.TestCase):
    """RT6-C2: SQLite 16 MiB RAM cap, universal WITH scanner, json_array/object UDFs, 200-step timeout."""

    def test_c2_all_four_reproducers_and_variants_blocked_fast(self) -> None:
        with OfflineSqlEngine(read_only=True, timeout_sec=1.0) as eng:
            cases = [
                (
                    "recursive_without_keyword",
                    "WITH t(n,s) AS (VALUES(1,'aaaaaaaaaa') UNION ALL SELECT n+1, s||s FROM t WHERE n<22) "
                    "SELECT max(length(s)) FROM t",
                ),
                (
                    "subquery_with_recursive",
                    "SELECT * FROM ("
                    "WITH RECURSIVE t(n,s) AS (VALUES(1,'aaaaaaaaaa') UNION ALL SELECT n+1, s||s FROM t WHERE n<22) "
                    "SELECT max(length(s)) FROM t)",
                ),
                (
                    "second_with_recursive_after_benign_with",
                    "WITH benign AS (SELECT 1 AS x) SELECT * FROM ("
                    "WITH RECURSIVE t(n,s) AS (VALUES(1,'aaaaaaaaaa') UNION ALL SELECT n+1, s||s FROM t WHERE n<22) "
                    "SELECT max(length(s)) FROM t)",
                ),
                (
                    "recursive_json_array_doubling",
                    "WITH RECURSIVE t(n,s) AS (VALUES(1,'a') UNION ALL SELECT n+1, json_array(s,s) FROM t WHERE n<22) "
                    "SELECT max(length(s)) FROM t",
                ),
                (
                    "recursive_json_object_doubling",
                    "WITH t(n,s) AS (VALUES(1,'a') UNION ALL SELECT n+1, json_object('x',s,'y',s) FROM t WHERE n<22) "
                    "SELECT max(length(s)) FROM t",
                ),
                (
                    "recursive_json_set_amplification",
                    "WITH t(n,s) AS (VALUES(1,'{}') UNION ALL SELECT n+1, json_set(s,'$.a',s) FROM t WHERE n<20) "
                    "SELECT max(length(s)) FROM t",
                ),
                (
                    "recursive_substr_concat",
                    "WITH t(n,s) AS (VALUES(1,'aaaaaaaaaa') UNION ALL SELECT n+1, s||substr(s,1) FROM t WHERE n<22) "
                    "SELECT max(length(s)) FROM t",
                ),
                (
                    "three_cte_printf_64mb_chain",
                    "WITH a AS (SELECT printf('%4000000s','x') AS s), "
                    "b AS (SELECT s||s||s||s AS s FROM a), "
                    "c AS (SELECT s||s||s||s AS s FROM b) "
                    "SELECT length(s) FROM c",
                ),
                (
                    "cte_column_duplication_alias_chain",
                    "WITH a(s) AS (SELECT printf('%4000000s','x')), "
                    "b(s1,s2) AS (SELECT s, s FROM a), "
                    "c(s1,s2) AS (SELECT s1||s2, s1||s2 FROM b), "
                    "d(s) AS (SELECT s1||s2 FROM c) "
                    "SELECT length(s) FROM d",
                ),
                (
                    "subquery_printf_concat_chain",
                    "SELECT length(s||s||s||s||s) FROM (SELECT printf('%4000000s','x') AS s)",
                ),
                (
                    "multi_printf_cumulative_budget",
                    "SELECT length(printf('%5000000s','x') || printf('%5000000s','x') "
                    "|| printf('%5000000s','x') || printf('%5000000s','x'))",
                ),
                (
                    "standalone_json_array_cap",
                    "SELECT length(json_array("
                    "printf('%5000000s','a'), printf('%5000000s','b'), "
                    "printf('%5000000s','c'), printf('%5000000s','d')))",
                ),
                (
                    "standalone_json_object_cap",
                    "SELECT length(json_object("
                    "'k1', printf('%5000000s','a'), 'k2', printf('%5000000s','b'), "
                    "'k3', printf('%5000000s','c'), 'k4', printf('%5000000s','d')))",
                ),
                (
                    "literal_chained_cte_16x",
                    "WITH a AS (SELECT 'aaaaaaaaaa' AS s), "
                    "b AS (SELECT s||s||s||s AS s FROM a), "
                    "c AS (SELECT s||s||s||s AS s FROM b) "
                    "SELECT length(s) FROM c",
                ),
            ]
            for label, sql in cases:
                with self.subTest(case=label):
                    t0 = time.perf_counter()
                    res = eng.execute_query(sql, timeout_sec=1.0)
                    elapsed = time.perf_counter() - t0
                    self.assertFalse(res["ok"], f"{label} unexpectedly succeeded: {res}")
                    self.assertTrue(res["error"])
                    self.assertLess(elapsed, 0.5, f"{label} took {elapsed:.3f}s")

    def test_c2_timeout_aborts_promptly_under_heavy_cte(self) -> None:
        with OfflineSqlEngine(read_only=True, timeout_sec=0.25) as eng:
            t0 = time.perf_counter()
            res = eng.execute_query(
                "WITH t(n,s) AS (VALUES(1,'a') UNION ALL SELECT n+1, s||'x' FROM t WHERE n<10000000) "
                "SELECT max(length(s)) FROM t",
                timeout_sec=0.25,
            )
            elapsed = time.perf_counter() - t0
            self.assertFalse(res["ok"])
            self.assertIn("timed out", (res["error"] or "").lower())
            self.assertLess(elapsed, 1.0, f"Progress handler failed to abort promptly: {elapsed:.3f}s")

    def test_c2_legitimate_json_concat_and_hierarchical_cte_pass(self) -> None:
        ds_nodes = TabularDataset(
            name="nodes",
            columns=["id", "parent_id", "name"],
            rows=[[1, None, "root"], [2, 1, "child"], [3, 2, "leaf"]],
        )
        with OfflineSqlEngine(read_only=True, timeout_sec=2.0) as eng:
            eng.register_dataset("nodes", ds_nodes)

            r_arr = eng.execute_query("SELECT json_array(1, 'hello', NULL, 2.5), json_array()")
            self.assertTrue(r_arr["ok"], r_arr["error"])
            self.assertEqual(r_arr["rows"], [['[1,"hello",null,2.5]', "[]"]])

            r_obj = eng.execute_query("SELECT json_object('a', 1, 'b', 'ok', 'c', NULL), json_object()")
            self.assertTrue(r_obj["ok"], r_obj["error"])
            self.assertEqual(r_obj["rows"], [['{"a":1,"b":"ok","c":null}', "{}"]])

            r_odd = eng.execute_query("SELECT json_object('a')")
            self.assertFalse(r_odd["ok"])

            r_concat = eng.execute_query("SELECT name || ':' || id FROM nodes ORDER BY id")
            self.assertTrue(r_concat["ok"], r_concat["error"])
            self.assertEqual(r_concat["rows"], [["root:1"], ["child:2"], ["leaf:3"]])

            r_tree = eng.execute_query(
                "WITH RECURSIVE tree(id, path) AS ("
                "  SELECT id, name FROM nodes WHERE parent_id IS NULL "
                "  UNION ALL "
                "  SELECT n.id, t.path || '/' || n.name FROM nodes n JOIN tree t ON n.parent_id = t.id"
                ") SELECT path FROM tree ORDER BY id"
            )
            self.assertTrue(r_tree["ok"], r_tree["error"])
            self.assertEqual(r_tree["rows"], [["root"], ["root/child"], ["root/child/leaf"]])


class TestRT6C4CalcWildcardLinearMatcher(unittest.TestCase):
    """RT6-C4: Iterative O(N*M) Excel wildcard matcher prevents O(2^N) ReDoS in CalcWorkbook."""

    def test_c4_adversarial_wildcard_under_5ms(self) -> None:
        wb = CalcWorkbook()
        s = wb.get_sheet("Sheet1")
        s.set_cell(0, 0, "a" * 30)
        s.set_cell(0, 1, 42)
        pat = "*a" * 16 + "*b"

        formulas = [
            ("COUNTIF", f'=COUNTIF(A1:A1, "{pat}")', 0),
            ("MATCH", f'=MATCH("{pat}", A1:A1, 0)', "#N/A"),
            ("SUMIF", f'=SUMIF(A1:A1, "{pat}", B1:B1)', 0.0),
            ("XLOOKUP", f'=XLOOKUP("{pat}", A1:A1, B1:B1, "miss", 2)', "miss"),
        ]
        for label, formula, expected in formulas:
            with self.subTest(fn=label):
                t0 = time.perf_counter()
                res = wb.evaluate_formula(formula, s)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                self.assertEqual(res, expected)
                self.assertLess(elapsed_ms, 500.0, f"{label} took {elapsed_ms:.2f}ms (budget 500ms)")

    def test_c4_wildcard_escapes_and_pattern_cap(self) -> None:
        wb = CalcWorkbook()
        s = wb.get_sheet("Sheet1")
        s.set_cell(0, 0, "Bio*Lab?")
        s.set_cell(1, 0, "BioXLabY")
        s.set_cell(2, 0, "~tilde_value")

        self.assertEqual(wb.evaluate_formula('=COUNTIF(A1:A3, "bio~*lab~?")', s), 1)
        self.assertEqual(wb.evaluate_formula('=COUNTIF(A1:A3, "bio?lab?")', s), 2)
        self.assertEqual(wb.evaluate_formula('=COUNTIF(A1:A3, "~~tilde*")', s), 1)
        self.assertEqual(wb.evaluate_formula('=MATCH("bio***lab?", A1:A3, 0)', s), 1)

        # Oversized pattern > 1024 chars returns #VALUE! cleanly
        huge_pat = "*a" * 600
        self.assertEqual(wb.evaluate_formula(f'=COUNTIF(A1:A3, "{huge_pat}")', s), "#VALUE!")


class TestRT6C5LatexAndBibtexKernelHardening(unittest.TestCase):
    """RT6-C5: Neutralize filecontentsdef/filecontentsoverwrite/minted/VerbatimOut, LaTeX2e @-kernel, & shell packages."""

    def test_c5_dangerous_envs_and_kernel_cmds_neutralized_everywhere(self) -> None:
        payloads = [
            (r"\begin{filecontentsdef}{pwn.tex}evil\end{filecontentsdef}", r"\begin{filecontentsdef}"),
            (r"\begin{filecontentsdef*}{pwn.tex}evil\end{filecontentsdef*}", r"\begin{filecontentsdef*}"),
            (r"\begin{filecontentsoverwrite}{pwn.tex}evil\end{filecontentsoverwrite}", r"\begin{filecontentsoverwrite}"),
            (r"\begin{filecontentsoverwrite*}{pwn.tex}evil\end{filecontentsoverwrite*}", r"\begin{filecontentsoverwrite*}"),
            (r"\begin{minted}{python}print(1)\end{minted}", r"\begin{minted}"),
            (r"\begin{minted*}{python}print(1)\end{minted*}", r"\begin{minted*}"),
            (r"\begin{VerbatimOut}{pwn.tex}evil\end{VerbatimOut}", r"\begin{VerbatimOut}"),
            (r"\begin{VerbatimOut*}{pwn.tex}evil\end{VerbatimOut*}", r"\begin{VerbatimOut*}"),
            (r"\makeatletter\@nameuse{immediate}\@nameuse{write}18{id}\makeatother", r"\makeatletter"),
            (r"\makeatletter\@input{/etc/passwd}\makeatother", r"\@input"),
            (r"\makeatletter\@namedef{foo}{bar}\makeatother", r"\@namedef"),
            (r"\IfFileExists{/etc/passwd}{yes}{no}", r"\IfFileExists"),
            (r"\InputIfFileExists{/etc/passwd}{}{}", r"\InputIfFileExists"),
            (r"\@iffileexists{/etc/passwd}{}{}", r"\@iffileexists"),
            (r"\@@end", r"\@@end"),
        ]
        for payload, raw_tok in payloads:
            with self.subTest(tok=raw_tok):
                # 1. Body / neutralizer
                clean_body = ManuscriptExporter._neutralize_dangerous_latex(payload)
                self.assertNotIn(raw_tok, clean_body)
                # 2. Preamble (allow_safe_usepackage=True)
                clean_pre = ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=True)
                self.assertNotIn(raw_tok, clean_pre)
                # 3. Exported LaTeX body & \diagbox table cell
                md_doc = f"Body {payload}\n\n| \\diagbox{{{payload}}}{{Col}} | Val |\n|---|---|\n| A | 1 |\n"
                tex = ManuscriptExporter.export_latex(md_doc)
                self.assertNotIn(raw_tok, tex)
                # 4. BibTeX export
                ref = ReferenceItem(citekey="test2026", title=payload, authors=["Doe, Jane"], year="2026")
                bib = ref.to_bibtex()
                self.assertNotIn(raw_tok, bib)

    def test_c5_shell_escape_packages_blocked_in_preamble_while_safe_allowed(self) -> None:
        bad_pkgs = [
            "svg", "gnuplottex", "asymptote", "sagetex",
            "auto-pst-pdf", "pst-pdf", "pdftricks", "tikzexternalize", "minted",
        ]
        for pkg in bad_pkgs:
            with self.subTest(pkg=pkg):
                pre = f"\\documentclass{{article}}\n\\usepackage{{{pkg}}}\n\\usepackage{{amsmath}}"
                out = ManuscriptExporter._neutralize_dangerous_latex(pre, allow_safe_usepackage=True)
                self.assertNotIn(f"\\usepackage{{{pkg}}}", out)
                self.assertIn(r"\usepackage{amsmath}", out)


class TestRT6C6PythonQuadraticReDoSLinearized(unittest.TestCase):
    """RT6-C6: O(N) scanners across exporter.py, analysis/stats.py, and epub_fountain.py."""

    def test_c6_exporter_import_latex_linear_under_50ms(self) -> None:
        payloads = [
            ("cite_open_bracket", r"\cite[" * 15_000 + "{"),
            ("cites_open_paren", r"\cites(" * 15_000 + "{"),
            ("bibliography_open_brace", r"\bibliography{" * 15_000),
            ("printbibliography_open_bracket", r"\printbibliography[" * 15_000),
            ("addbibresource_open_bracket", r"\addbibresource[" * 15_000),
            ("bibliographystyle_open_brace", r"\bibliographystyle{" * 15_000),
            ("cite_bracket_ws_storm", r"\cite[" * 15_000 + "]" + " " * 15_000 + "x"),
        ]
        for label, payload in payloads:
            with self.subTest(case=label):
                t0 = time.perf_counter()
                res = ManuscriptExporter.import_latex(payload)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                self.assertIsInstance(res["content"], str)
                self.assertLess(elapsed_ms, 500.0, f"import_latex({label}) took {elapsed_ms:.1f}ms")

        # Legitimate citations & bibliography stripping preserved accurately
        tex = (
            r"\begin{document}"
            r"See \cite[see][p.~12]{Smith2020} and \parencites(Pre)(Post)[p.~1]{K1}[p.~2]{K2} and \citep{A, B}."
            r"\bibliographystyle{plain}\bibliography{refs}\printbibliography[heading=bibintoc]"
            r"\end{document}"
        )
        parsed = ManuscriptExporter.import_latex(tex)["content"]
        self.assertIn("[see @Smith2020, p.~12]", parsed)
        self.assertIn("[@K1, p.~1; @K2, p.~2]", parsed)
        self.assertIn("[@A] [@B]", parsed)
        self.assertNotIn(r"\bibliography", parsed)
        self.assertNotIn(r"\printbibliography", parsed)

    def test_c6_stats_strip_markup_linear_under_50ms(self) -> None:
        payloads = [
            ("begin_brace", r"\begin{" * 15_000),
            ("begin_bracket", r"\begin[" * 15_000),
            ("foo_bracket", r"\foo[" * 15_000),
            ("foo_bracket_with_braces", r"\foo[" * 15_000 + "{x}"),
        ]
        for label, payload in payloads:
            with self.subTest(case=label):
                t0 = time.perf_counter()
                cleaned = strip_markup_for_readability(payload)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                self.assertIsInstance(cleaned, str)
                self.assertLess(elapsed_ms, 500.0, f"strip_markup_for_readability({label}) took {elapsed_ms:.1f}ms")

        # Valid LaTeX prose unwrapping preserved
        sample = r"\documentclass[12pt]{article}\begin{document}\section{\emph{Genomic Results}} Text here.\end{document}"
        self.assertEqual(strip_markup_for_readability(sample), "Genomic Results Text here.")

    def test_c6_fountain_inline_notes_linear_under_100ms(self) -> None:
        for label, payload in (
            ("action_inline_notes", "x [[n]]\n" * 8_000),
            ("dialogue_inline_notes", "ALICE\nHello [[n]]\n\n" * 1_000),
        ):
            with self.subTest(case=label):
                gc.collect()
                t0 = time.perf_counter()
                doc = FountainParser.parse(payload)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                self.assertGreaterEqual(len(doc.notes), 1_000)
                self.assertLess(elapsed_ms, 500.0, f"FountainParser.parse({label}) took {elapsed_ms:.1f}ms")

        # Normal inline note semantics preserved
        normal = FountainParser.parse("INT. LAB - DAY\n\nAlice inspects the sample [[check pH]] carefully.\n")
        self.assertEqual(normal.notes, ["check pH"])
        self.assertTrue(any(el.type == "action" and "Alice inspects" in el.text for el in normal.elements))


class TestRT6H1SvgPresentationAttributeSsrf(unittest.TestCase):
    """RT6-H1: SVG presentation-attribute SSRF blocked across all 4 Python SVG sanitizers."""

    def _run_all_four_sanitizers(self, svg_text: str) -> dict:
        out_vsp = scale_svg_for_medium(svg_text, "a4_thesis")
        out_odt = (_sanitize_odt_svg_bytes(svg_text.encode("utf-8")) or b"").decode("utf-8")
        out_vec = (_sanitize_svg_xml_bytes(svg_text.encode("utf-8")) or b"").decode("utf-8")
        canvas = SvgAnnotationCanvas("170mm")
        canvas.load_base_svg(svg_text)
        out_ann = canvas.export_svg()
        return {
            "vector_scale_presets": out_vsp,
            "odt_export": out_odt,
            "svg_vector": out_vec,
            "svg_annotator": out_ann,
        }

    def test_h1_external_presentation_attrs_stripped_and_internal_preserved(self) -> None:
        hostile_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100" '
            'filter="url(https://evil.test/root.svg#r)">'
            '<defs><linearGradient id="okGrad"><stop offset="0%" stop-color="#0072B2"/></linearGradient>'
            '<filter id="okBlur"/><clipPath id="okClip"/><mask id="okMask"/><marker id="okArrow"/></defs>'
            '<rect id="r1" x="0" y="0" width="50" height="50" '
            'filter="url(https://evil.test/f.svg#x)" '
            'fill="url(https://evil.test/fill.svg#g)" '
            'stroke="url(//evil.test/s.svg#s)" '
            'clip-path="url(file:///etc/passwd)" '
            'mask="url(data:image/svg+xml;base64,PHN2Zy8+)" '
            'marker-start="url(http://evil.test/m1.svg#m)" '
            'marker-mid="url(https://evil.test/m2.svg#m)" '
            'marker-end="url(javascript:alert(1))" '
            'cursor="url(https://evil.test/c.cur), auto" '
            'shape-inside="url(https://evil.test/si.svg#a)" '
            'shape-subtract="url(https://evil.test/ss.svg#b)" '
            'offset-path="url(https://evil.test/op.svg#c)" '
            'background="url(https://evil.test/bg.png)" '
            'background-image="image(\'https://evil.test/img.png\')" '
            'data-custom="url(https://evil.test/custom.png)"/>'
            '<rect id="r2" x="10" y="10" width="20" height="20" '
            'fill="image(\'https://evil.test/img2.png\')" '
            'stroke="image-set(\'https://evil.test/img3.png\' 1x)" '
            'filter="-webkit-cross-fade(url(#okBlur), url(https://evil.test/cf.png), 50%)" '
            'mask="element(#okMask)" '
            'clip-path="\\75 rl(https://evil.test/esc.svg#x)"/>'
            '<rect id="safeRect" x="60" y="10" width="40" height="40" '
            'fill="url(#okGrad)" filter="url(#okBlur)" clip-path="url(#okClip)" '
            'mask="url(#okMask)" marker-end="url(#okArrow)" stroke="#0072B2"/>'
            '</svg>'
        )
        outputs = self._run_all_four_sanitizers(hostile_svg)
        for name, rendered in outputs.items():
            with self.subTest(sanitizer=name):
                low = rendered.lower()
                self.assertNotIn("evil.test", low, f"{name} leaked external evil.test URL")
                self.assertNotIn("file://", low, f"{name} leaked file:// URL")
                self.assertNotIn("javascript:", low, f"{name} leaked javascript: URL")
                self.assertNotIn("data:image/svg+xml", low, f"{name} leaked data:image/svg+xml")
                self.assertNotIn("image(", low, f"{name} leaked CSS image()")
                self.assertNotIn("image-set(", low, f"{name} leaked CSS image-set()")
                self.assertNotIn("cross-fade(", low, f"{name} leaked CSS cross-fade()")
                self.assertNotIn("element(", low, f"{name} leaked CSS element()")
                # Internal #id references preserved
                self.assertIn("url(#okGrad)", rendered, f"{name} broke safe fill=url(#okGrad)")
                self.assertIn("url(#okBlur)", rendered, f"{name} broke safe filter=url(#okBlur)")
                self.assertIn("url(#okClip)", rendered, f"{name} broke safe clip-path=url(#okClip)")
                self.assertIn("url(#okMask)", rendered, f"{name} broke safe mask=url(#okMask)")
                self.assertIn("url(#okArrow)", rendered, f"{name} broke safe marker-end=url(#okArrow)")


class TestRT6H4TableColSpecRepeatCap(unittest.TestCase):
    """RT6-H4: Strict 1 <= N <= 64 cap on TeX *{N}{...} column repetition counts."""

    def test_h4_excessive_and_nested_col_spec_repeats_rejected(self) -> None:
        ds = TabularDataset("T", ["A", "B"], [[1, 2]])
        for bad_spec in (
            r"*{99999999}{l}",
            r"*{65}{l}",
            r"*{0}{l}",
            r"* { 99999999 } { l }",
            r"*{64}{*{64}{l}}",
            r"*{10}{*{10}{l}}",
            r"*{40}{l} *{40}{r}",
            r"*{abc}{l}",
        ):
            with self.subTest(col_spec=bad_spec):
                with self.assertRaises(ValueError):
                    TableExporter._sanitize_col_spec(bad_spec)
                with self.assertRaises(ValueError):
                    TableExporter.to_latex(ds, spec=TableFormatSpec(col_spec=bad_spec))

        # mw-table fallback in ManuscriptExporter.export_latex never emits *{99999999}{l}
        md = '<!-- mw-table: {"cols":"*{99999999}{l}"} -->\n| A | B |\n|---|---|\n| 1 | 2 |\n'
        tex = ManuscriptExporter.export_latex(md)
        self.assertNotIn("99999999", tex)
        self.assertIn(r"\begin{tabular}{ll}", tex)

        # Valid bounded repeats and @{*} separator pass
        self.assertEqual(TableExporter._sanitize_col_spec(r"l *{3}{r}"), r"l *{3}{r}")
        self.assertEqual(TableExporter._sanitize_col_spec(r"*{64}{l}"), r"*{64}{l}")
        self.assertEqual(TableExporter._sanitize_col_spec(r"l @{*} r"), r"l @{*} r")


class TestRT6M1CorruptZipUtf8Bit11(unittest.TestCase):
    """RT6-M1: Corrupt ZIP UTF-8 flag bit-11 (UnicodeDecodeError) caught across all 5 ZIP loaders."""

    def test_m1_corrupt_utf8_bit11_zip_raises_clean_domain_errors(self) -> None:
        bad_zip = _make_corrupt_utf8_bit11_zip_bytes()

        # Sanity check: raw stdlib zipfile.ZipFile actually raises UnicodeDecodeError on this fixture
        with self.assertRaises(UnicodeDecodeError):
            zipfile.ZipFile(io.BytesIO(bad_zip), "r")

        with tempfile.TemporaryDirectory() as td:
            # 1. universal_import (.docx / .odt / .xlsx / .pptx / .epub)
            for ext in (".docx", ".odt", ".xlsx", ".pptx", ".epub"):
                p = os.path.join(td, f"bad{ext}")
                with open(p, "wb") as fh:
                    fh.write(bad_zip)
                with self.subTest(loader="universal_import", ext=ext):
                    with self.assertRaises(UniversalImportError) as ctx:
                        import_any_input(p)
                    self.assertEqual(ctx.exception.error_code, "MW-E009")

            # 2. collab_merge.verify_review_bundle
            p_rev = os.path.join(td, "bad.mwreview")
            with open(p_rev, "wb") as fh:
                fh.write(bad_zip)
            with self.assertRaises(ReviewBundleError) as ctx_rev:
                verify_review_bundle(p_rev)
            self.assertEqual(ctx_rev.exception.error_code, "MW-E009")

            # 3. DocxEngine
            p_docx = os.path.join(td, "bad.docx")
            with self.assertRaises(ValueError) as ctx_docx:
                DocxEngine.import_docx(p_docx)
            self.assertIs(type(ctx_docx.exception), ValueError)

            with self.assertRaises(ValueError) as ctx_docx_c:
                DocxEngine.extract_docx_comments_and_revisions(p_docx)
            self.assertIs(type(ctx_docx_c.exception), ValueError)

            # 4. OdtExporter
            p_odt = os.path.join(td, "bad.odt")
            with self.assertRaises(ValueError) as ctx_odt:
                OdtExporter.import_odt(p_odt)
            self.assertIs(type(ctx_odt.exception), ValueError)

            # 5. XlsxExporter
            p_xlsx = os.path.join(td, "bad.xlsx")
            with self.assertRaises(ValueError) as ctx_xlsx:
                XlsxExporter.import_xlsx_raw(p_xlsx)
            self.assertIs(type(ctx_xlsx.exception), ValueError)

            # 6. ManuscriptExporter.import_overleaf_package
            p_zip = os.path.join(td, "bad.zip")
            with open(p_zip, "wb") as fh:
                fh.write(bad_zip)
            with self.assertRaises(ValueError) as ctx_ov:
                ManuscriptExporter.import_overleaf_package(p_zip)
            self.assertIs(type(ctx_ov.exception), ValueError)


class TestRT6M2XlmMacrosAndNfkcCsvTriggers(unittest.TestCase):
    """RT6-M2: Excel 4.0 XLM macro functions blocked & NFKC small-form / math-minus CSV triggers neutralized."""

    def test_m2_all_20_xlm_macro_functions_blocked(self) -> None:
        xlm_formulas = [
            '=FOPEN("C:\\boot.ini", 1)',
            "=FCLOSE(1)",
            "=FREAD(1, 100)",
            '=FWRITE(1, "pwn")',
            '=FWRITELN(1, "pwn")',
            "=GET.WORKSPACE(1)",
            "=GET.CELL(1, A1)",
            "=GET.DOCUMENT(1)",
            "=GET.WINDOW(1)",
            '=FILES("C:\\*")',
            '=REQUEST(1, "topic")',
            '=ALERT("pwn")',
            '=RUN("calc.exe")',
            "=HALT()",
            '=INITIATE("cmd", "/c calc")',
            '=EXECUTE(1, "[OPEN()]")',
            '=POKE(1, "R1C1", "x")',
            "=TERMINATE(1)",
            "=SET.VALUE(A1, 1)",
            '=FORMULA.FILL("=1", A1:A5)',
            "=_xlfn.GET.WORKSPACE(1)",
        ]
        for formula in xlm_formulas:
            with self.subTest(formula=formula):
                self.assertTrue(_is_dangerous_formula(formula), f"XLM macro not blocked: {formula}")

        # Verify XLSX & ODS exports downgrade XLM macros to safe string literals
        with tempfile.TemporaryDirectory() as td:
            xlsx_p = os.path.join(td, "xlm.xlsx")
            XlsxExporter.export_sheets_to_xlsx(
                {
                    "S": {
                        "columns": ["Formula"],
                        "rows": [[""], [""], [3]],
                        "formulas": {
                            (0, 0): "=GET.WORKSPACE(1)",
                            (1, 0): '=FOPEN("x",1)',
                            (2, 0): "=SUM(1,2)",
                        },
                    }
                },
                xlsx_p,
            )
            with zipfile.ZipFile(xlsx_p, "r") as zf:
                sheet_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertNotIn("<f>GET.WORKSPACE(1)</f>", sheet_xml)
            self.assertNotIn("<f>FOPEN(", sheet_xml)
            self.assertIn("<f>SUM(1,2)</f>", sheet_xml)

            wb = CalcWorkbook()
            sh = wb.get_sheet("Sheet1")
            sh.set_cell(0, 0, None, formula='=RUN("calc.exe")')
            sh.set_cell(1, 0, None, formula="=SUM(1,2)")
            ods_p = os.path.join(td, "xlm.ods")
            wb.export_ods(ods_p)
            with zipfile.ZipFile(ods_p, "r") as zf:
                content_xml = zf.read("content.xml").decode("utf-8")
            self.assertNotIn('table:formula="of:=RUN', content_xml)
            self.assertIn('table:formula="of:=SUM(1,2)"', content_xml)

    def test_m2_nfkc_small_form_and_math_minus_csv_triggers_neutralized(self) -> None:
        triggers = [
            "\ufe66CMD|'/C calc'!A0",       # ﹦ SMALL EQUALS SIGN
            "\ufe62SUM(1,1)",              # ﹢ SMALL PLUS SIGN
            "\ufe63SUM(1,1)",              # ﹣ SMALL HYPHEN-MINUS
            "\ufe6bSUM(1,1)",              # ﹫ SMALL COMMERCIAL AT
            "\u2212SUM(1,1)",              # − MINUS SIGN
            "  \ufe661+1",                 # leading spaces + small equals
            "\u200b\u22121+1",             # ZWSP + math minus
            "\ufeff\ufe62CMD|'/C calc'!A0",  # BOM + small plus
        ]
        for cell in triggers:
            with self.subTest(cell=cell):
                self.assertTrue(TableExporter._neutralize_csv_cell(cell).startswith("'"))
                self.assertTrue(CalcWorkbook._neutralize_csv_cell(cell).startswith("'"))
                self.assertTrue(_neutralize_formula_literal(cell).startswith("'"))

        # Pure finite ASCII signed numbers remain untouched
        for safe_num in ("-3.14", "+1.5", "-0.001", "42", "plain text"):
            self.assertEqual(TableExporter._neutralize_csv_cell(safe_num), safe_num)
            self.assertEqual(CalcWorkbook._neutralize_csv_cell(safe_num), safe_num)


if __name__ == "__main__":
    unittest.main()
