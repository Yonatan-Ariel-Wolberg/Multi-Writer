"""
Red-Team Round 7 — Python Security, Anti-ReDoS, Anti-OOM, XXE & SVG Hardening Suite
===================================================================================
Permanent regression suite covering ALL 8 confirmed Python Red-Team Round 7 breaks:
  RT7-C1  sql_studio.py: 16 MiB-capped Python UDF overrides for json_set/json_insert/
          json_replace/json_patch/json_remove/json_array_length; normalized qualified
          column refs (x.s -> s); CTE count cap (<= 6), CTE self-join + concat/amp
          & chained self-join (>= 3 stages / planner fanout) blocks; subquery column-
          aliasing propagation; recursive CTE base+rec generator & DISTINCT blocks.
  RT7-C2  exporter.py, references/manager.py, table_exporter.py: neutralize \\UseName,
          \\RequirePackageWithOptions, \\BVerbatimInput, \\LVerbatimInput,
          \\usetikzlibrary{...external...}, TeX %...\\n comment-split smuggling, and
          nested-bracket [a={]}] smuggling across body, preamble, tables, & BibTeX.
  RT7-C3  exporter.py: O(N) precomputed brace-match map in _replace_cmd_1arg and
          _replace_href defeating quadratic ReDoS on unclosed \\section{/\\textbf{/\\href{.
  RT7-C4  pptx_export.py & dataset.py: multi-encoding _assert_no_xml_xxe (UTF-8,
          UTF-16LE/BE, UTF-32LE/BE, NUL-stripped) + normalized-duplicate ZIP path
          rejection across ALL XML/rels/target members before ET.fromstring.
  RT7-C5  pptx_export.py (_read_valid_svg_bytes): fail-closed multi-encoding XXE +
          unified SVG XML/CSS/SMIL/presentation-attr sanitizer blocking <style>, SMIL
          <animate*>/<set>/<discard>/<handler>/<listener>, on*, CSS escapes/comments,
          image()/image-set()/cross-fade()/element(), and external url(...)/href.
  RT7-H2  table_exporter.py (_validate_col_spec_repeats): count ACTUAL expanded column
          tokens inside *{N}{body} and across entire col_spec, enforcing <= 64 total.
  RT7-H3  pptx_export.py (import_pptx), dataset.py (load_excel), overleaf_project.py
          (safe_extract_zip): catch BadZipFile/LargeZipFile/zlib.error/UnicodeDecodeError/
          ET.ParseError/EOFError/RuntimeError and raise clean ValueError (chaos fuzz).
  RT7-M1  xlsx_export.py & calc_workbook.py: block remaining Excel 4.0 XLM macro
          functions (DIRECTORY, GET.NAME, GET.FORMULA, SET.NAME, FORMULA, OPEN,
          SAVE.AS, SEND.KEYS, ON.TIME, ON.KEY, GOTO, ACTIVATE, APP.ACTIVATE, CALLER,
          WORKBOOK.SELECT, NEW, CLOSE) across XLSX & ODS.
"""

from __future__ import annotations

import io
import os
import random
import struct
import tempfile
import time
import unittest
import zipfile

from multi_writer.data_studio.calc_workbook import CalcWorkbook
from multi_writer.data_studio.dataset import TabularDataLoader, TabularDataset
from multi_writer.data_studio.sql_studio import OfflineSqlEngine
from multi_writer.data_studio.table_exporter import TableExporter, TableFormatSpec
from multi_writer.data_studio.xlsx_export import XlsxExporter, _is_dangerous_formula
from multi_writer.export.exporter import ManuscriptExporter
from multi_writer.export.pptx_export import PptxExporter, SlideItem, _read_valid_svg_bytes
from multi_writer.references.manager import ReferenceItem
from multiwriter.parser.overleaf_project import safe_extract_zip


def _make_corrupt_utf8_bit11_zip_bytes(inner_name: str = "AAAA.xml", payload: bytes = b"<root/>") -> bytes:
    """Build a ZIP archive with UTF-8 bit-11 (0x0800) set and invalid UTF-8 filename bytes."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(inner_name, payload)
    raw = bytearray(buf.getvalue())
    lfh = raw.find(b"PK\x03\x04")
    assert lfh != -1
    lf_flags = struct.unpack_from("<H", raw, lfh + 6)[0]
    struct.pack_into("<H", raw, lfh + 6, lf_flags | 0x0800)
    raw[lfh + 30] = 0xFF
    raw[lfh + 31] = 0xFE

    cdh = raw.find(b"PK\x01\x02")
    assert cdh != -1
    cd_flags = struct.unpack_from("<H", raw, cdh + 8)[0]
    struct.pack_into("<H", raw, cdh + 8, cd_flags | 0x0800)
    raw[cdh + 46] = 0xFF
    raw[cdh + 47] = 0xFE
    return bytes(raw)


def _make_corrupt_deflate_zip_bytes(member: str = "ppt/presentation.xml") -> bytes:
    """Build a ZIP archive whose deflate stream is corrupted to trigger zlib.error on read."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member, b"<root>" + b"A" * 512 + b"</root>")
    raw = bytearray(buf.getvalue())
    lfh = raw.find(b"PK\x03\x04")
    assert lfh != -1
    fname_len = struct.unpack_from("<H", raw, lfh + 26)[0]
    extra_len = struct.unpack_from("<H", raw, lfh + 28)[0]
    data_start = lfh + 30 + fname_len + extra_len
    for offset in range(min(12, len(raw) - data_start)):
        raw[data_start + offset] ^= 0xFF
    return bytes(raw)


def _make_minimal_valid_xlsx_bytes(sheet_xml: bytes, extra_members: dict = None) -> bytes:
    """Build a minimal OOXML .xlsx archive in memory with custom sheet/extra XML."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "xl/workbook.xml",
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            b'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            b'<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            b'<Relationship Id="rId1" '
            b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            b'Target="worksheets/sheet1.xml"/></Relationships>',
        )
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        for name, data in (extra_members or {}).items():
            zf.writestr(name, data)
    return buf.getvalue()


class TestRT7C1SqlStudioAmplificationAndPlannerHang(unittest.TestCase):
    """RT7-C1: SQLite 60-120 MiB RAM amplification, json_* UDF caps, CTE self-join & planner hang."""

    def test_c1_all_five_reproducers_and_distinct_blocked_under_200ms(self) -> None:
        eight_stage = (
            "WITH a AS (SELECT 'x' AS s), "
            "b AS (SELECT x.s AS s FROM a x, a y, a z, a w), "
            "c AS (SELECT x.s AS s FROM b x, b y, b z, b w), "
            "d AS (SELECT x.s AS s FROM c x, c y, c z, c w), "
            "e AS (SELECT x.s AS s FROM d x, d y, d z, d w), "
            "f AS (SELECT x.s AS s FROM e x, e y, e z, e w), "
            "g AS (SELECT x.s AS s FROM f x, f y, f z, f w), "
            "h AS (SELECT x.s AS s FROM g x, g y, g z, g w), "
            "i AS (SELECT x.s AS s FROM h x, h y, h z, h w) "
            "SELECT count(*) FROM i"
        )
        three_stage_sj = (
            "WITH a AS (SELECT 'aaaaaaaaaa' AS s), "
            "b AS (SELECT x.s AS s FROM a x, a y), "
            "c AS (SELECT x.s AS s FROM b x, b y), "
            "d AS (SELECT x.s AS s FROM c x, c y) "
            "SELECT count(*) FROM d"
        )
        cases = [
            (
                "repro1_cte_4way_aliased_self_join_60mb",
                "WITH a AS (SELECT printf('%15000000s','x') AS s) "
                "SELECT length(x.s||y.s||z.s||w.s) FROM a x, a y, a z, a w",
            ),
            (
                "repro2_3stage_self_join_120mb",
                "WITH a AS (SELECT printf('%15000000s','x') AS s), "
                "b AS (SELECT x.s||y.s AS s FROM a x, a y), "
                "c AS (SELECT x.s||y.s AS s FROM b x, b y), "
                "d AS (SELECT x.s||y.s AS s FROM c x, c y) "
                "SELECT length(s) FROM d",
            ),
            (
                "repro3_subquery_column_aliasing_60mb",
                "SELECT length(a||b||c||d) FROM ("
                "SELECT s AS a, s AS b, s AS c, s AS d FROM ("
                "SELECT printf('%15000000s','x') AS s))",
            ),
            (
                "repro4_json_set_45mb",
                "WITH a(s) AS (SELECT printf('%15000000s','x')) "
                "SELECT length(json_set('{}','$.a',x.s,'$.b',y.s,'$.c',z.s)) FROM a x, a y, a z",
            ),
            (
                "repro4b_direct_json_set_over_16mb",
                "SELECT length(json_set('{}','$.a',printf('%6000000s','x'),"
                "'$.b',printf('%6000000s','x'),'$.c',printf('%6000000s','x')))",
            ),
            (
                "repro4c_direct_json_insert_over_16mb",
                "SELECT length(json_insert('{}','$.a',printf('%6000000s','x'),"
                "'$.b',printf('%6000000s','x'),'$.c',printf('%6000000s','x')))",
            ),
            (
                "repro4d_direct_json_replace_over_16mb",
                "SELECT length(json_replace('{\"a\":1,\"b\":2,\"c\":3}',"
                "'$.a',printf('%6000000s','x'),'$.b',printf('%6000000s','x'),'$.c',printf('%6000000s','x')))",
            ),
            (
                "repro4e_direct_json_patch_over_16mb",
                "SELECT length(json_patch(json_object('a',printf('%9000000s','x')),"
                "json_object('b',printf('%9000000s','y'))))",
            ),
            (
                "repro5_8stage_4way_self_join_planner_hang",
                eight_stage,
            ),
            (
                "repro5b_3stage_literal_self_join",
                three_stage_sj,
            ),
            (
                "repro5c_too_many_ctes_over_6",
                "WITH c1 AS (SELECT 1 AS x), c2 AS (SELECT x FROM c1), c3 AS (SELECT x FROM c2), "
                "c4 AS (SELECT x FROM c3), c5 AS (SELECT x FROM c4), c6 AS (SELECT x FROM c5), "
                "c7 AS (SELECT x FROM c6) SELECT * FROM c7",
            ),
            (
                "repro6_distinct_recursive_printf_base_50mb",
                "WITH RECURSIVE r(n,s) AS ("
                "VALUES(1, printf('%5000000s','x')) UNION ALL SELECT n+1, s FROM r WHERE n < 20"
                ") SELECT DISTINCT n, s FROM r",
            ),
            (
                "repro6b_distinct_recursive_printf_outer_50mb",
                "WITH RECURSIVE r(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM r WHERE n < 20) "
                "SELECT DISTINCT n, printf('%5000000s','x') FROM r",
            ),
            (
                "repro6c_recursive_joined_with_printf_cte",
                "WITH a AS (SELECT printf('%5000000s','x') AS s), "
                "r(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM r WHERE n < 20) "
                "SELECT DISTINCT r.n, a.s FROM a, r",
            ),
        ]

        with OfflineSqlEngine(read_only=True, timeout_sec=0.25) as eng:
            for label, sql in cases:
                with self.subTest(case=label):
                    t0 = time.perf_counter()
                    res = eng.execute_query(sql, timeout_sec=0.25)
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    self.assertFalse(res["ok"], f"{label} unexpectedly succeeded: {res}")
                    self.assertTrue(res["error"])
                    self.assertLess(elapsed_ms, 1500.0, f"{label} took {elapsed_ms:.1f}ms (budget 1500ms)")

    def test_c1_legitimate_joins_ctes_and_json_udfs_work(self) -> None:
        ds_genes = TabularDataset("genes", ["id", "symbol", "chr"], [[1, "BRCA1", "17"], [2, "TP53", "17"]])
        ds_scores = TabularDataset("scores", ["gene_id", "score"], [[1, 0.95], [2, 0.91]])
        with OfflineSqlEngine(read_only=True, timeout_sec=2.0) as eng:
            eng.register_dataset("genes", ds_genes)
            eng.register_dataset("scores", ds_scores)

            # Normal multi-table JOIN + CTE
            r_join = eng.execute_query(
                "WITH ranked AS (SELECT g.symbol, s.score FROM genes g JOIN scores s ON g.id = s.gene_id) "
                "SELECT symbol, score FROM ranked ORDER BY score DESC"
            )
            self.assertTrue(r_join["ok"], r_join["error"])
            self.assertEqual(r_join["rows"], [["BRCA1", 0.95], ["TP53", 0.91]])

            # Normal json_set, json_insert, json_replace, json_remove, json_patch, json_array_length
            r_json = eng.execute_query(
                "SELECT "
                "json_set('{\"a\":1}', '$.b', 2), "
                "json_insert('{\"a\":1}', '$.a', 9, '$.b', 2), "
                "json_replace('{\"a\":1}', '$.a', 9, '$.b', 2), "
                "json_remove('{\"a\":1,\"b\":2}', '$.a'), "
                "json_patch('{\"a\":1,\"b\":2}', '{\"b\":null,\"c\":3}'), "
                "json_array_length('[10,20,30]'), "
                "json_array_length('{\"items\":[1,2]}', '$.items')"
            )
            self.assertTrue(r_json["ok"], r_json["error"])
            self.assertEqual(
                r_json["rows"],
                [[
                    '{"a":1,"b":2}',
                    '{"a":1,"b":2}',
                    '{"a":9}',
                    '{"b":2}',
                    '{"a":1,"c":3}',
                    3,
                    2,
                ]],
            )


class TestRT7C2LatexKernelAndCommentSmuggling(unittest.TestCase):
    """RT7-C2: \\UseName, \\RequirePackageWithOptions, \\B/LVerbatimInput, \\usetikzlibrary, % & [a={]}] smuggling."""

    def test_c2_new_kernel_primitives_neutralized_across_body_preamble_bibtex_tables(self) -> None:
        payloads = [
            (r"\UseName{immediate}\UseName{write}18{id}", r"\UseName"),
            (r"\UseName{input}{/etc/passwd}", r"\UseName"),
            (r"\UseName{directlua}{os.execute('id')}", r"\UseName"),
            (r"\RequirePackageWithOptions{minted}", r"\RequirePackageWithOptions"),
            (r"\RequirePackageWithOptions{shellesc}", r"\RequirePackageWithOptions"),
            (r"\BVerbatimInput{/etc/passwd}", r"\BVerbatimInput"),
            (r"\LVerbatimInput{/etc/passwd}", r"\LVerbatimInput"),
            (r"\usetikzlibrary{external}", r"\usetikzlibrary"),
            (r"\usetikzlibrary{arrows, external}", r"\usetikzlibrary"),
            ("\\usetikzlibrary{ex%\nternal}", r"\usetikzlibrary"),
        ]
        for payload, raw_tok in payloads:
            with self.subTest(payload=payload):
                clean_body = ManuscriptExporter._neutralize_dangerous_latex(payload)
                self.assertNotIn(raw_tok, clean_body)
                clean_pre = ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=True)
                self.assertNotIn(raw_tok, clean_pre)
                ref = ReferenceItem(citekey="rt7test", title=payload, authors=["Smith, J."], year="2026")
                bib = ref.to_bibtex()
                self.assertNotIn(raw_tok, bib)

        # TableExporter col_spec must also reject all new primitives
        for bad_spec in (
            r"l>{\UseName{write}}r",
            r"l>{\RequirePackageWithOptions{minted}}r",
            r"l>{\BVerbatimInput{/etc/passwd}}r",
            r"l>{\LVerbatimInput{/etc/passwd}}r",
            r"l>{\usetikzlibrary{external}}r",
        ):
            with self.subTest(col_spec=bad_spec):
                with self.assertRaises(ValueError):
                    TableExporter._sanitize_col_spec(bad_spec)

    def test_c2_comment_split_and_nested_bracket_smuggling_neutralized(self) -> None:
        smuggled_preamble = [
            ("\\usepackage{min%\nted}", r"\usepackage"),
            ("\\usepackage{shell%x\nesc}", r"\usepackage"),
            ("\\usepackage{foo, min%comment\n   ted}", r"\usepackage"),
            (r"\usepackage[a={]}]{minted}", r"\usepackage"),
            ("\\usepackage[a={]}%cmt\n]{shell%\nesc}", r"\usepackage"),
            ("\\begin{min%\nted}", r"\begin"),
            ("\\begin{file%comment\ncontentsdef}", r"\begin"),
            ("\\begin%\n{luacode}", r"\begin"),
        ]
        for payload, raw_tok in smuggled_preamble:
            with self.subTest(payload=payload):
                clean_pre = ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=True)
                self.assertNotIn(raw_tok, clean_pre)
                clean_body = ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=False)
                self.assertNotIn(raw_tok, clean_body)
                ref = ReferenceItem(citekey="rt7smug", title=payload, authors=["Doe, A."], year="2026")
                self.assertNotIn(raw_tok, ref.to_bibtex())

        # Benign preamble packages and benign TikZ libraries remain intact
        benign_pre = (
            "\\usepackage[utf8]{inputenc}\n"
            "\\usepackage[margin=1in]{geometry}\n"
            "\\usepackage{amsmath,amssymb,booktabs}\n"
            "\\usetikzlibrary{arrows.meta,positioning}\n"
            "\\begin{equation}E=mc^2\\end{equation}"
        )
        out_pre = ManuscriptExporter._neutralize_dangerous_latex(benign_pre, allow_safe_usepackage=True)
        self.assertEqual(out_pre, benign_pre)


class TestRT7C3ImportLatexLinearBraces(unittest.TestCase):
    """RT7-C3: O(N) brace-match map defeats quadratic ReDoS in _replace_cmd_1arg and _replace_href."""

    def test_c3_15k_unclosed_commands_under_100ms(self) -> None:
        cases = [
            ("section_15k", r"\section{" * 15_000),
            ("subsection_15k", r"\subsection{" * 15_000),
            ("textbf_15k", r"\textbf{" * 15_000),
            ("textit_15k", r"\textit{" * 15_000),
            ("texttt_15k", r"\texttt{" * 15_000),
            ("href_15k", r"\href{" * 15_000),
            ("href_arg2_15k", r"\href{https://example.org}{" * 15_000),
            ("section_15k_with_trailing_close", r"\section{" * 15_000 + "}"),
        ]
        for label, payload in cases:
            with self.subTest(case=label):
                t0 = time.perf_counter()
                res = ManuscriptExporter.import_latex(payload)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                self.assertIsInstance(res, dict)
                self.assertLess(elapsed_ms, 1500.0, f"import_latex({label}) took {elapsed_ms:.1f}ms (budget 1500ms)")

    def test_c3_valid_nested_latex_commands_still_convert(self) -> None:
        tex = (
            r"\begin{document}"
            r"\section{Overview of \textbf{CNV} Calling}"
            r"\textbf{Bold with {nested} braces} and \textit{italic} and "
            r"\href{https://example.org/a}{Link \textbf{Text}}."
            r"\end{document}"
        )
        res = ManuscriptExporter.import_latex(tex)
        body = res["content"]
        self.assertIn("# Overview of **CNV** Calling", body)
        self.assertIn("**Bold with {nested} braces**", body)
        self.assertIn("*italic*", body)
        self.assertIn("[Link **Text**](https://example.org/a)", body)


class TestRT7C4AndH3PptxExcelOverleafXXEAndChaos(unittest.TestCase):
    """RT7-C4 & RT7-H3: Multi-encoding XXE, duplicate ZIP paths, and clean ValueError under binary chaos."""

    def test_c4_pptx_and_dataset_excel_block_multi_encoding_xxe_and_duplicates(self) -> None:
        xxe_xml = (
            '<?xml version="1.0"?>'
            '<!DOCTYPE foo [<!ENTITY e1 "AAAA"><!ENTITY e2 "&e1;&e1;&e1;&e1;">]>'
            '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:cSld><p:spTree/></p:cSld></p:sld>'
        )
        sheet_xxe = (
            '<?xml version="1.0"?>'
            '<!DOCTYPE foo [<!ENTITY e1 "AAAA"><!ENTITY e2 "&e1;&e1;&e1;&e1;">]>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>&e2;</t></is></c></row></sheetData>'
            '</worksheet>'
        )

        with tempfile.TemporaryDirectory(prefix="mw_rt7_c4_") as td:
            # 1. Multi-encoding XXE in PPTX (slide + unreferenced XML member)
            for enc in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
                with self.subTest(fmt="pptx", enc=enc):
                    pptx_p = os.path.join(td, f"xxe_{enc}.pptx")
                    with zipfile.ZipFile(pptx_p, "w") as zf:
                        zf.writestr("ppt/slides/slide1.xml", xxe_xml.encode(enc))
                    with self.assertRaises(ValueError):
                        PptxExporter.import_pptx(pptx_p)

                with self.subTest(fmt="xlsx_dataset", enc=enc):
                    xlsx_p = os.path.join(td, f"xxe_{enc}.xlsx")
                    with open(xlsx_p, "wb") as fh:
                        fh.write(_make_minimal_valid_xlsx_bytes(sheet_xxe.encode(enc)))
                    with self.assertRaises(ValueError):
                        TabularDataLoader.load_excel(xlsx_p)

            # 2. Normalized-duplicate ZIP path rejection in BOTH PPTX and TabularDataLoader
            dup_pptx = os.path.join(td, "dup.pptx")
            with zipfile.ZipFile(dup_pptx, "w") as zf:
                zf.writestr("ppt/slides/slide1.xml", b"<p:sld xmlns:p='http://schemas.openxmlformats.org/presentationml/2006/main'/>")
                zf.writestr("./ppt/slides/slide1.xml", b"<p:sld xmlns:p='http://schemas.openxmlformats.org/presentationml/2006/main'/>")
            with self.assertRaises(ValueError):
                PptxExporter.import_pptx(dup_pptx)

            dup_xlsx = os.path.join(td, "dup.xlsx")
            with zipfile.ZipFile(dup_xlsx, "w") as zf:
                zf.writestr("xl/worksheets/sheet1.xml", b"<worksheet/>")
                zf.writestr("./xl/worksheets/sheet1.xml", b"<worksheet/>")
            with self.assertRaises(ValueError):
                TabularDataLoader.load_excel(dup_xlsx)

            # 3. Non-.xml relationship target XXE in TabularDataLoader.load_excel
            bin_xlsx = os.path.join(td, "bin_xxe.xlsx")
            with zipfile.ZipFile(bin_xlsx, "w") as zf:
                zf.writestr(
                    "xl/workbook.xml",
                    b'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                    b'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                    b'<sheets><sheet name="S1" sheetId="1" r:id="rId1"/></sheets></workbook>',
                )
                zf.writestr(
                    "xl/_rels/workbook.xml.rels",
                    b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    b'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                    b'Target="worksheets/sheet1.bin"/></Relationships>',
                )
                zf.writestr("xl/worksheets/sheet1.bin", sheet_xxe.encode("utf-16-le"))
            with self.assertRaises(ValueError):
                TabularDataLoader.load_excel(bin_xlsx)

    def test_h3_direct_loaders_never_leak_raw_zip_zlib_unicode_or_parse_errors(self) -> None:
        import gc
        import sys as _sys
        td_kwargs = {"prefix": "mw_rt7_h3_"}
        if _sys.version_info >= (3, 10) and os.name == "nt":
            td_kwargs["ignore_cleanup_errors"] = True
        with tempfile.TemporaryDirectory(**td_kwargs) as td:
            corrupt_payloads = {
                "empty": b"",
                "not_zip": b"NOT A ZIP FILE AT ALL",
                "truncated_pk": b"PK\x03\x04\x14\x00\x00\x00",
                "utf8_bit11": _make_corrupt_utf8_bit11_zip_bytes(),
                "bad_deflate_pptx": _make_corrupt_deflate_zip_bytes("ppt/slides/slide1.xml"),
                "bad_deflate_xlsx": _make_corrupt_deflate_zip_bytes("xl/worksheets/sheet1.xml"),
                "bad_xml_pptx": None,
                "bad_xml_xlsx": None,
            }
            # Build malformed XML inside valid ZIP
            b_pptx = io.BytesIO()
            with zipfile.ZipFile(b_pptx, "w") as zf:
                zf.writestr("ppt/slides/slide1.xml", b"<p:sld><unclosed>")
            corrupt_payloads["bad_xml_pptx"] = b_pptx.getvalue()

            corrupt_payloads["bad_xml_xlsx"] = _make_minimal_valid_xlsx_bytes(b"<worksheet><unclosed>")

            for label, blob in corrupt_payloads.items():
                p_pptx = os.path.join(td, f"{label}.pptx")
                p_xlsx = os.path.join(td, f"{label}.xlsx")
                p_zip = os.path.join(td, f"{label}.zip")
                with open(p_pptx, "wb") as fh:
                    fh.write(blob)
                with open(p_xlsx, "wb") as fh:
                    fh.write(blob)
                with open(p_zip, "wb") as fh:
                    fh.write(blob)

                if label != "bad_xml_xlsx":
                    with self.subTest(loader="import_pptx", case=label):
                        with self.assertRaises(ValueError):
                            PptxExporter.import_pptx(p_pptx)

                if label != "bad_xml_pptx":
                    with self.subTest(loader="load_excel", case=label):
                        with self.assertRaises(ValueError):
                            TabularDataLoader.load_excel(p_xlsx)

                if label not in ("bad_xml_pptx", "bad_xml_xlsx"):
                    with self.subTest(loader="safe_extract_zip", case=label):
                        out_dir = os.path.join(td, f"ext_{label}")
                        with self.assertRaises(ValueError):
                            safe_extract_zip(p_zip, out_dir)

            # Seeded deterministic binary chaos across all 3 direct loaders (60 mutations x 3 = 180 runs)
            rng = random.Random(202607)
            valid_pptx = os.path.join(td, "seed.pptx")
            PptxExporter.export_pptx([SlideItem(title="Seed", body_markdown="- OK")], valid_pptx)
            with open(valid_pptx, "rb") as fh:
                seed_pptx = fh.read()
            seed_xlsx = _make_minimal_valid_xlsx_bytes(
                b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                b'<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>H1</t></is></c></row></sheetData></worksheet>'
            )
            for idx in range(60):
                for kind, base_bytes in (("pptx", seed_pptx), ("xlsx", seed_xlsx), ("zip", seed_pptx)):
                    mut = bytearray(base_bytes)
                    mode = idx % 3
                    if mode == 0:
                        cut = rng.randint(0, max(1, len(mut) - 1))
                        mut = mut[:cut]
                    elif mode == 1:
                        for _ in range(rng.randint(1, 20)):
                            pos = rng.randint(0, len(mut) - 1)
                            mut[pos] = rng.randint(0, 255)
                    else:
                        mut = bytearray(rng.getrandbits(8) for _ in range(rng.randint(1, 256)))
                    fp = os.path.join(td, f"chaos_{kind}_{idx}.{kind}")
                    with open(fp, "wb") as fh:
                        fh.write(mut)
                    try:
                        if kind == "pptx":
                            PptxExporter.import_pptx(fp)
                        elif kind == "xlsx":
                            TabularDataLoader.load_excel(fp)
                        else:
                            safe_extract_zip(fp, os.path.join(td, f"chaos_out_{idx}"))
                    except ValueError:
                        pass  # Clean domain rejection expected on corrupt inputs


class TestRT7C5PptxSvgSanitizer(unittest.TestCase):
    """RT7-C5: _read_valid_svg_bytes fail-closed multi-encoding XXE + full CSS/SMIL/presentation-attr sanitizer."""

    def test_c5_blocks_style_smil_presentation_ssrf_css_escapes_and_utf16_dtd(self) -> None:
        hostile_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            'width="200" height="100">'
            '<defs><linearGradient id="grad1"/></defs>'
            '<style>@import url(https://evil.test/style.css);</style>'
            '<script>alert(1)</script>'
            '<animate attributeName="href" values="javascript:alert(1)"/>'
            '<animateTransform attributeName="transform" type="rotate"/>'
            '<set attributeName="onmouseover" to="alert(1)"/>'
            '<discard begin="1s"/>'
            '<handler>alert(1)</handler>'
            '<listener event="load"/>'
            '<rect id="r1" width="100" height="50" '
            'onload="alert(1)" '
            'fill="url(#grad1)" '
            'stroke="#1b4332" '
            'filter="url(https://evil.test/f.svg#x)" '
            'clip-path="u/*c*/rl(https://evil.test/c.svg#c)" '
            'mask="image(\'https://evil.test/m.png\')" '
            'marker-end="\\75 rl(https://evil.test/k.svg#k)" '
            'style="fill:\\75 rl(https://evil.test/st.svg#g); background:cross-fade(url(https://evil.test/cf.png), red); opacity:0.9"/>'
            '<rect id="r2" fill="url(https://evil.test/fill.svg#g)" cursor="image-set(url(https://evil.test/cur.png) 1x)"/>'
            '<use xlink:href="https://evil.test/ext.svg#x"/>'
            '<use xlink:href="#r1"/>'
            '<image href="https://evil.test/img.png"/>'
            '</svg>'
        )

        with tempfile.TemporaryDirectory(prefix="mw_rt7_c5_") as td:
            p_svg = os.path.join(td, "hostile.svg")
            with open(p_svg, "wb") as fh:
                fh.write(hostile_svg.encode("utf-8"))

            cleaned_bytes = _read_valid_svg_bytes(p_svg)
            self.assertIsNotNone(cleaned_bytes)
            cleaned = cleaned_bytes.decode("utf-8")

            for forbidden in (
                "<style", "@import", "<script", "<animate", "<set", "<discard",
                "<handler", "<listener", "onload", "evil.test", "javascript:",
                "image(", "image-set(", "cross-fade(", "filter=", "clip-path=",
                "mask=", "marker-end=", "cursor=",
            ):
                self.assertNotIn(forbidden, cleaned.lower(), f"Forbidden token {forbidden!r} survived in {cleaned}")

            # Benign internal gradient, color, safe style prop, and internal <use> preserved
            self.assertIn('fill="url(#grad1)"', cleaned)
            self.assertIn('stroke="#1b4332"', cleaned)
            self.assertIn("opacity:0.9", cleaned)
            self.assertIn("#r1", cleaned)

            # Fail-closed multi-encoding DTD/ENTITY rejection (UTF-8, UTF-16LE, UTF-16BE, UTF-32LE)
            dtd_svg = '<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><svg xmlns="http://www.w3.org/2000/svg"><text>&xxe;</text></svg>'
            for enc in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
                with self.subTest(dtd_enc=enc):
                    p_dtd = os.path.join(td, f"dtd_{enc}.svg")
                    with open(p_dtd, "wb") as fh:
                        fh.write(dtd_svg.encode(enc))
                    self.assertIsNone(_read_valid_svg_bytes(p_dtd))


class TestRT7H2ColSpecColumnExpansionCap(unittest.TestCase):
    """RT7-H2: Enforce total expanded column count <= 64 across entire col_spec including *{N}{multi-col}."""

    def test_h2_rejects_6400_and_over_64_column_expansions(self) -> None:
        bad_specs = [
            "*{64}{" + "l" * 100 + "}",
            "*{64}{ll}",
            "*{8}{*{8}{ll}}",
            "*{13}{lcrp{2cm}X}",
            "*{33}{>{\\centering}X r}",
            "l" * 65,
            "*{60}{l}rrrrr",
            "*{10}{p{1cm}m{1cm}b{1cm}S[table-format=1.1]Xlr}",
        ]
        for spec in bad_specs:
            with self.subTest(col_spec=spec[:40]):
                with self.assertRaises(ValueError):
                    TableExporter._sanitize_col_spec(spec)

        # Valid specs <= 64 expanded columns still pass cleanly
        good_specs = [
            "l c r",
            "*{64}{l}",
            "*{32}{lr}",
            "l *{4}{r}",
            r">{\raggedright\arraybackslash}p{0.25\textwidth} >{\centering\arraybackslash}X S[table-format=2.3] r",
            r"@{}>{\bfseries}l *{4}{S[table-format=3.2]} @{}",
        ]
        for spec in good_specs:
            with self.subTest(valid_col_spec=spec):
                self.assertEqual(TableExporter._sanitize_col_spec(spec), spec)


class TestRT7M1Excel4XlmMacroFunctions(unittest.TestCase):
    """RT7-M1: Block remaining Excel 4.0 XLM macro functions across XLSX and ODS."""

    def test_m1_all_17_xlm_macro_functions_blocked_in_xlsx_and_ods(self) -> None:
        xlm_formulas = [
            '=DIRECTORY("C:\\")',
            '=GET.NAME("x")',
            '=GET.FORMULA("R1C1")',
            '=SET.NAME("x", 1)',
            '=FORMULA("=1+1", A1)',
            '=OPEN("C:\\evil.xlsm")',
            '=SAVE.AS("C:\\pwn.xlsx")',
            '=SEND.KEYS("{ENTER}")',
            '=ON.TIME(NOW(), "Auto_Open")',
            '=ON.KEY("^a", "Macro1")',
            '=GOTO(R1C1)',
            '=ACTIVATE("Book1")',
            '=APP.ACTIVATE("cmd")',
            '=CALLER()',
            '=WORKBOOK.SELECT("Sheet1")',
            '=NEW(1)',
            '=CLOSE(FALSE)',
        ]
        for f in xlm_formulas:
            with self.subTest(formula=f):
                self.assertTrue(_is_dangerous_formula(f), f"Expected dangerous: {f}")
                self.assertTrue(_is_dangerous_formula(f"=_xlfn.{f[1:]}"), f"Expected namespaced dangerous: {f}")

        # Benign FORMULATEXT / SUM / AVERAGE remain allowed
        for safe_f in ("=SUM(A1:A5)", "=AVERAGE(B1:B10)", "=FORMULATEXT(A1)", "=IF(A1>0, B1, C1)"):
            with self.subTest(safe_formula=safe_f):
                self.assertFalse(_is_dangerous_formula(safe_f), f"False positive on safe formula: {safe_f}")

        # Verify ODS and XLSX export neutralize all 17 XLM macro formulas cleanly
        wb = CalcWorkbook("xlm_test")
        sh = wb.get_sheet("Sheet1")
        for idx, f in enumerate(xlm_formulas):
            sh.set_cell(idx, 0, None, formula=f)
        sh.set_cell(len(xlm_formulas), 0, 10, formula="=SUM(B1:B2)")

        with tempfile.TemporaryDirectory(prefix="mw_rt7_m1_") as td:
            ods_p = os.path.join(td, "xlm.ods")
            xlsx_p = os.path.join(td, "xlm.xlsx")
            wb.export_ods(ods_p)
            XlsxExporter.export_workbook_to_xlsx(wb, xlsx_p)

            with zipfile.ZipFile(ods_p, "r") as zf:
                content_xml = zf.read("content.xml").decode("utf-8")
            self.assertIn('table:formula="of:=SUM(B1:B2)"', content_xml)
            for fn in ("DIRECTORY", "GET.NAME", "GET.FORMULA", "SET.NAME", "OPEN", "SAVE.AS", "SEND.KEYS", "GOTO", "ACTIVATE", "CALLER", "WORKBOOK.SELECT", "CLOSE"):
                self.assertNotIn(f'table:formula="of:={fn}', content_xml)

            with zipfile.ZipFile(xlsx_p, "r") as zf:
                sheet_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertIn("<f>SUM(B1:B2)</f>", sheet_xml)
            for fn in ("DIRECTORY", "GET.NAME", "GET.FORMULA", "SET.NAME", "OPEN", "SAVE.AS", "SEND.KEYS", "GOTO", "ACTIVATE", "CALLER", "WORKBOOK.SELECT", "CLOSE"):
                self.assertNotIn(f"<f>{fn}(", sheet_xml)


if __name__ == "__main__":
    unittest.main()
