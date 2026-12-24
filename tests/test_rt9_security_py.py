"""
Red-Team Round 9 — Architectural Python Security Hardening Regression Suite
===========================================================================
Permanent regression suite covering ALL confirmed Python Red-Team Round 9 breaks:
  RT9-C1   sql_studio.py:
           - C1a: Full-query clause-agnostic || (OP_Concat) guard across SELECT,
             WHERE, HAVING, ORDER BY, GROUP BY, ON + bounded concat()/concat_ws() UDFs.
           - C1b: _safe_sqlite_json_pretty indent cap (<=16 chars), max depth (<=64),
             and depth-aware _estimate_json_pretty_bytes pre-allocation guard.
           - C1c: Single-table & recursive-CTE GROUP BY / OVER / ORDER BY / DISTINCT
             bind-parameter, literal, & generator ceiling (<=64 KiB).
           - C1d: Multi-generator / JSON-mutator per-call printf/generator ceiling
             (<=4 MiB) keeping test_rt8_security_py RSS strictly well under 20 MiB.
  RT9-C2   exporter.py, references/manager.py, table_exporter.py:
           - Architectural block of the ENTIRE LaTeX3 expl3 kernel programming family
             (ProvidesExplFile/Package/Class, ExplSyntaxOn/Off, ExpandArgs, and ALL
             expl3 colon-signature commands \\[A-Za-z@_]+:[A-Za-z]*).
           - Block standard-package file/shell primitives (pgfplotstabletypeset,
             tcbinputlisting, embedfile, attachfile, includepdf, DTLloaddb/rawdb,
             csvreader, verbatimwrite, CatchFileBetweenTags, includestandalone,
             externaldocument, \\begin{verbatimwrite}, \\tcbuselibrary{...minted...},
             \\tikzset{...external/system call...}, pyluatex/perltex/texosquery, and
             \\usepackage[...minted/shell...]{...}).
  RT9-H1   svg_vector.py + ALL 7 Python SVG sanitizers:
           - lxml XMLParser(remove_pis=True, remove_comments=True) + explicit removal
             of non-str child nodes defeating <?xml-stylesheet?> PI leaks.
           - Strip all 16 XHTML/HTML foreign resource elements regardless of namespace
             prefix AND unconditionally strip srcset, poster, ping, codebase, archive,
             longdesc, usemap, dynsrc, lowsrc across all 7 pipelines.
  RT9-M1   svg_annotator.py:
           - Catch ET.ParseError -> ValueError in _parse_and_sanitize_base_svg.
  RT9-M2py xlsx_export.py & calc_workbook.py:
           - Block UPDATE.LINK, SAVE.COPY.AS, ON.DATA, ON.ENTRY, ON.SHEET, ON.WINDOW,
             ON.DOUBLECLICK, ON.RECALC across XLSX & ODS.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
import zipfile

try:
    import resource
except ImportError:
    resource = None  # Windows stdlib has no `resource` module

from multi_writer.data_studio.calc_workbook import CalcWorkbook
from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.data_studio.sql_studio import (
    OfflineSqlEngine,
    _estimate_json_pretty_bytes,
)
from multi_writer.data_studio.svg_annotator import (
    SvgAnnotationCanvas,
    _parse_and_sanitize_base_svg,
)
from multi_writer.data_studio.table_exporter import TableExporter
from multi_writer.data_studio.vector_scale_presets import scale_svg_for_medium
from multi_writer.data_studio.xlsx_export import XlsxExporter, _is_dangerous_formula
from multi_writer.export.epub_fountain import _sanitize_svg_bytes
from multi_writer.export.exporter import ManuscriptExporter
from multi_writer.export.mermaid_renderer import _sanitize_svg_markup
from multi_writer.export.odt_export import _sanitize_odt_svg_bytes
from multi_writer.export.pptx_export import _read_valid_svg_bytes
from multi_writer.references.manager import ReferenceItem
from multiwriter.docx_engine.svg_vector import _sanitize_svg_xml_bytes


def _current_rss_mib() -> float:
    """Return current process RSS in MiB (Linux /proc/self/statm, macOS/Unix ru_maxrss, Windows 0.0)."""
    statm_path = "/proc/self/statm"
    if os.path.isfile(statm_path):
        try:
            with open(statm_path, "r", encoding="utf-8") as fh:
                parts = fh.read().split()
                if len(parts) >= 2:
                    return (int(parts[1]) * os.sysconf("SC_PAGE_SIZE")) / (1024.0 * 1024.0)
        except OSError:
            pass
    if resource is None:
        return 0.0
    divisor = (1024.0 * 1024.0) if sys.platform == "darwin" else 1024.0
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / divisor


class TestRT9C1SqlStudioRamBombs(unittest.TestCase):
    """RT9-C1 (C1a, C1b, C1c, C1d): Kill all 4 SQLite RAM-bomb classes fast & with low RSS."""

    def test_c1a_full_query_concat_bombs_blocked_across_all_clauses(self) -> None:
        concat_100 = "||".join(["s"] * 100)
        concat_25 = "||".join(["s"] * 25)
        param_25 = "||".join(["?"] * 25)
        param_10 = "||".join(["?"] * 10)
        lit_250k = "'" + ("a" * 250_000) + "'"
        lit_10k = "'" + ("b" * 10_000) + "'"

        cases = [
            (
                "having_100x_1mb_4_8gb_repro",
                f"WITH a AS (SELECT printf('%1000000s','x') AS s) "
                f"SELECT 1 FROM a GROUP BY 1 HAVING length({concat_100}) > 0",
                None,
            ),
            (
                "order_by_25x_250kb_repro",
                f"WITH a AS (SELECT printf('%250000s','x') AS s) "
                f"SELECT 1 FROM a ORDER BY {concat_25}",
                None,
            ),
            (
                "where_25x_250kb_repro",
                f"WITH a AS (SELECT printf('%250000s','x') AS s) "
                f"SELECT 1 FROM a WHERE length({concat_25}) > 0",
                None,
            ),
            (
                "direct_param_25x_250kb",
                f"SELECT length({param_25})",
                ["x" * 250_000] * 25,
            ),
            (
                "direct_param_10x_250kb_quadratic_peak",
                f"SELECT length({param_10})",
                ["x" * 250_000] * 10,
            ),
            (
                "direct_literal_10x_250kb",
                "SELECT length(" + "||".join([lit_250k] * 10) + ")",
                None,
            ),
            (
                "direct_literal_13x_10kb",
                "SELECT length(" + "||".join([lit_10k] * 13) + ")",
                None,
            ),
            (
                "having_non_gen_repeat_4x",
                "SELECT id FROM t100 GROUP BY id, tag HAVING length(tag||tag||tag||tag) > 0",
                None,
            ),
            (
                "where_non_gen_repeat_4x",
                "SELECT id FROM t100 WHERE length(tag||tag||tag||tag) > 0",
                None,
            ),
            (
                "order_by_non_gen_repeat_4x",
                "SELECT id FROM t100 ORDER BY tag||tag||tag||tag",
                None,
            ),
            (
                "on_clause_non_gen_repeat_4x",
                "SELECT a.id FROM t100 a JOIN t100 b ON a.tag||a.tag||a.tag||a.tag = b.tag",
                None,
            ),
            (
                "concat_udf_over_cap",
                "SELECT length(concat(printf('%5000000s','a'), printf('%5000000s','b')))",
                None,
            ),
            (
                "concat_ws_udf_over_cap",
                "SELECT length(concat_ws('-', printf('%5000000s','a'), printf('%5000000s','b')))",
                None,
            ),
        ]

        t100 = TabularDataset("t100", ["id", "tag"], [[i, f"g{i}"] for i in range(1, 101)])
        with OfflineSqlEngine(read_only=True, timeout_sec=0.5) as eng:
            eng.register_dataset("t100", t100)
            rss_before = _current_rss_mib()
            for label, sql, params in cases:
                with self.subTest(case=label):
                    t0 = time.perf_counter()
                    res = eng.execute_query(sql, timeout_sec=0.5, params=params)
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    self.assertFalse(res["ok"], f"{label} unexpectedly succeeded: {res}")
                    self.assertTrue(res["error"])
                    self.assertLess(elapsed_ms, 500.0, f"{label} took {elapsed_ms:.1f} ms")
            rss_delta = _current_rss_mib() - rss_before
            self.assertLess(rss_delta, 10.0, f"C1a RSS delta grew by {rss_delta:.2f} MiB")

    def test_c1b_json_pretty_nested_indent_prealloc_bomb_blocked_fast(self) -> None:
        # 400-deep nested array containing 10,000 integers (~21 KiB JSON, previously 506 MiB RSS)
        deep_400 = ("[" * 400) + ",".join(["1"] * 10_000) + ("]" * 400)
        # 60-deep (under depth limit 64) containing 20,000 integers with 16-space indent -> ~19.5 MB pretty output
        deep_60 = ("[" * 60) + ",".join(["1"] * 20_000) + ("]" * 60)
        # 65-deep (just over max depth 64)
        deep_65 = ("[" * 65) + "1" + ("]" * 65)

        with OfflineSqlEngine(read_only=True, timeout_sec=0.5) as eng:
            rss_before = _current_rss_mib()
            for label, sql, params in (
                ("deep_400_10k_default_indent", "SELECT length(json_pretty(?))", [deep_400]),
                ("deep_400_10k_16space_indent", "SELECT length(json_pretty(?, ?))", [deep_400, " " * 16]),
                ("deep_60_20k_16space_prealloc", "SELECT length(json_pretty(?, ?))", [deep_60, " " * 16]),
                ("deep_65_over_depth_cap", "SELECT length(json_pretty(?))", [deep_65]),
                ("indent_17_chars_over_cap", "SELECT length(json_pretty('{\"a\":1}', ?))", [" " * 17]),
            ):
                with self.subTest(case=label):
                    t0 = time.perf_counter()
                    res = eng.execute_query(sql, timeout_sec=0.5, params=params)
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    self.assertFalse(res["ok"], f"{label} unexpectedly succeeded: {res}")
                    self.assertLess(elapsed_ms, 500.0, f"{label} took {elapsed_ms:.1f} ms")
            rss_delta = _current_rss_mib() - rss_before
            self.assertLess(rss_delta, 5.0, f"C1b RSS delta grew by {rss_delta:.2f} MiB")

            # Normal json_pretty still works cleanly
            ok_res = eng.execute_query("SELECT json_pretty('{\"a\":[1,2]}', '  ')")
            self.assertTrue(ok_res["ok"], ok_res["error"])
            self.assertIn("\n", ok_res["rows"][0][0])

        # Direct unit check on _estimate_json_pretty_bytes
        self.assertGreater(_estimate_json_pretty_bytes({"a": [1, 2]}, 4, depth=0), 20)
        with self.assertRaises(ValueError):
            _estimate_json_pretty_bytes([1] * 1000, 16, depth=60, limit=1024)

    def test_c1c_single_table_and_recursive_cte_materializer_caps(self) -> None:
        big_200k = "x" * 200_000
        big_lit = "'" + ("y" * 200_000) + "'"
        t100 = TabularDataset("t100", ["id"], [[i] for i in range(1, 101)])

        cases = [
            ("single_table_group_by_param", "SELECT id, length(?) FROM t100 GROUP BY id, ?", [big_200k, big_200k]),
            ("single_table_group_by_literal", f"SELECT id, length({big_lit}) FROM t100 GROUP BY id, {big_lit}", None),
            ("single_table_over_param", "SELECT id, row_number() OVER (PARTITION BY ? ORDER BY id) FROM t100", [big_200k]),
            ("single_table_order_by_param", "SELECT id FROM t100 ORDER BY ?, id", [big_200k]),
            ("single_table_distinct_param", "SELECT DISTINCT id, ? FROM t100", [big_200k]),
            (
                "recursive_cte_group_by_param",
                "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r WHERE n < 500) "
                "SELECT n, length(?) FROM r GROUP BY n, ?",
                [big_200k, big_200k],
            ),
            (
                "single_table_group_by_printf_200k",
                "SELECT id, length(printf('%200000s', 'x')) FROM t100 GROUP BY id",
                None,
            ),
        ]

        with OfflineSqlEngine(read_only=True, timeout_sec=0.5) as eng:
            eng.register_dataset("t100", t100)
            rss_before = _current_rss_mib()
            for label, sql, params in cases:
                with self.subTest(case=label):
                    t0 = time.perf_counter()
                    res = eng.execute_query(sql, timeout_sec=0.5, params=params)
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    self.assertFalse(res["ok"], f"{label} unexpectedly succeeded: {res}")
                    self.assertLess(elapsed_ms, 500.0, f"{label} took {elapsed_ms:.1f} ms")
            rss_delta = _current_rss_mib() - rss_before
            self.assertLess(rss_delta, 5.0, f"C1c RSS delta grew by {rss_delta:.2f} MiB")

    def test_c1d_multi_generator_ceiling_and_legitimate_queries(self) -> None:
        ds = TabularDataset(
            "genes",
            ["id", "symbol", "chrom", "score"],
            [[1, "BRCA1", "17", 0.95], [2, "TP53", "17", 0.91], [3, "DMD", "X", 0.88]],
        )
        with OfflineSqlEngine(read_only=True, timeout_sec=1.0) as eng:
            eng.register_dataset("genes", ds)

            # Multi-generator / JSON mutator > 4 MiB fails BEFORE allocating
            rss_before = _current_rss_mib()
            for sql in (
                "SELECT length(jsonb_set('{}', '$.a', printf('%6000000s','x'), '$.b', printf('%6000000s','x')))",
                "SELECT length(json_set('{}', '$.a', printf('%5000000s','x'), '$.b', printf('%5000000s','x')))",
                "SELECT length(printf('%5000000s','x') || printf('%5000000s','y'))",
            ):
                res = eng.execute_query(sql, timeout_sec=0.5)
                self.assertFalse(res["ok"], f"Expected failure for: {sql}")
            self.assertLess(_current_rss_mib() - rss_before, 5.0)

            # Single-call simple printf up to 8 MiB still works
            r_single = eng.execute_query("SELECT length(printf('%5000000s', 'x'))")
            self.assertTrue(r_single["ok"], r_single["error"])
            self.assertEqual(r_single["rows"], [[5_000_000]])

            # Normal queries with ||, concat, concat_ws, printf, GROUP BY, OVER, ORDER BY, DISTINCT
            r_norm = eng.execute_query(
                "SELECT chrom, printf('%.2f', AVG(score)) || '%' AS avg_pct, "
                "concat(chrom, ':', count(*)), concat_ws('-', 'chr', chrom, NULL) "
                "FROM genes WHERE symbol || ':' || chrom != ? "
                "GROUP BY chrom ORDER BY chrom",
                params=["NONE:0"],
            )
            self.assertTrue(r_norm["ok"], r_norm["error"])
            self.assertEqual(
                r_norm["rows"],
                [["17", "0.93%", "17:2", "chr-17"], ["X", "0.88%", "X:1", "chr-X"]],
            )


class TestRT9C2Latex3Expl3AndStandardPackageEscapes(unittest.TestCase):
    """RT9-C2: Architectural block of ALL LaTeX3 expl3 kernel commands & standard-package escapes."""

    def test_c2_expl3_kernel_and_standard_package_primitives_neutralized(self) -> None:
        payloads = [
            # LaTeX3 / expl3 kernel family (zero-package pdflatex / lualatex RCE & LFI)
            (r"\ProvidesExplFile{x}{2026-01-01}{1}{}", r"\ProvidesExplFile"),
            (r"\ProvidesExplPackage{x}{2026-01-01}{1}{}", r"\ProvidesExplPackage"),
            (r"\ProvidesExplClass{x}{2026-01-01}{1}{}", r"\ProvidesExplClass"),
            (r"\ExplSyntaxOn", r"\ExplSyntaxOn"),
            (r"\ExplSyntaxOff", r"\ExplSyntaxOff"),
            (r"\ExpandArgs{c}\use:n{input}{canary.txt}", r"\ExpandArgs"),
            (r"\exp_args:Nc\use:n{@@input}{canary.txt}", r"\exp_args:Nc"),
            (r"\exp_not:c{write}", r"\exp_not:c"),
            (r"\tl_rescan:nn{}{\write18{id}}", r"\tl_rescan:nn"),
            (r"\char_set_catcode_other:N\%", r"\char_set_catcode_other:N"),
            (r"\use:n{foo}", r"\use:n"),
            (r"\__sys_shell_escape:n{id}", r"\__sys_shell_escape:n"),
            (r"\group_begin:", r"\group_begin:"),
            # Standard-package file / shell primitives
            (r"\pgfplotstabletypeset{/etc/passwd}", r"\pgfplotstabletypeset"),
            (r"\tcbinputlisting{/etc/passwd}", r"\tcbinputlisting"),
            (r"\embedfile{/etc/passwd}", r"\embedfile"),
            (r"\attachfile{/etc/passwd}", r"\attachfile"),
            (r"\textattachfile{/etc/passwd}{click}", r"\textattachfile"),
            (r"\includepdf{/etc/passwd}", r"\includepdf"),
            (r"\includepdfmerge{/etc/passwd}", r"\includepdfmerge"),
            (r"\DTLloaddb{db}{/etc/passwd}", r"\DTLloaddb"),
            (r"\DTLloadrawdb{db}{/etc/passwd}", r"\DTLloadrawdb"),
            (r"\csvreader{/etc/passwd}{}{}", r"\csvreader"),
            (r"\verbatimwrite{evil.sh}", r"\verbatimwrite"),
            (r"\begin{verbatimwrite}{evil.sh}id\end{verbatimwrite}", r"\begin"),
            (r"\CatchFileBetweenTags\tmp{/etc/passwd}{tag}", r"\CatchFileBetweenTags"),
            (r"\includestandalone{/etc/passwd}", r"\includestandalone"),
            (r"\externaldocument{/etc/passwd}", r"\externaldocument"),
            (r"\tcbuselibrary{minted}", r"\tcbuselibrary"),
            ("\\tcbuselibrary{skins, min%\rted}", r"\tcbuselibrary"),
            (r"\tcbuselibrary{all}", r"\tcbuselibrary"),
            (r"\tikzset{external/system call={pdflatex -shell-escape \texsource}}", r"\tikzset"),
            ("\\tikzset{ex%\rternal/force remake}", r"\tikzset"),
            (r"\pgfplotsset{external/system call={id}}", r"\pgfplotsset"),
            (r"\usepackage{pyluatex}", r"\usepackage"),
            (r"\usepackage{perltex}", r"\usepackage"),
            (r"\usepackage{texosquery}", r"\usepackage"),
            (r"\usepackage[minted]{tcolorbox}", r"\usepackage"),
            ("\\usepackage[most, min%\rted]{tcolorbox}", r"\usepackage"),
            (r"\usepackage[a={]}, minted]{tcolorbox}", r"\usepackage"),
            (r"\usepackage[all]{tcolorbox}", r"\usepackage"),
            (r"\usepackage[shell]{foo}", r"\usepackage"),
        ]

        for payload, raw_tok in payloads:
            with self.subTest(payload=repr(payload)):
                clean_body = ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=False)
                self.assertNotIn(raw_tok, clean_body, f"body leaked {raw_tok} in {clean_body!r}")
                clean_pre = ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=True)
                self.assertNotIn(raw_tok, clean_pre, f"preamble leaked {raw_tok} in {clean_pre!r}")
                ref = ReferenceItem(citekey="rt9c2", title=payload, authors=["Doe, J."], year="2026")
                self.assertNotIn(raw_tok, ref.to_bibtex(), f"bibtex leaked {raw_tok}")

        # Full export_latex including inside $$...$$ display math AND bare-CR comment lines
        evil_md = (
            "$$\\ProvidesExplFile{x}{2026-01-01}{1}{}\\exp_args:Nc\\use:n{@@input}{canary.txt}$$\n\n"
            "% harmless\r\\ProvidesExplFile{y}{2026-01-01}{1}{}\\exp_args:Nc\\use:n{directlua}{os.execute('id')}\n"
        )
        tex_out = ManuscriptExporter.export_latex(
            evil_md,
            latex_envelope={"preamble": "\\documentclass{article}\n\\usepackage[minted]{tcolorbox}\n\\usepackage{pyluatex}"},
        )
        for forbidden in (
            r"\ProvidesExplFile",
            r"\exp_args:Nc",
            r"\use:n",
            r"\usepackage[minted]{tcolorbox}",
            r"\usepackage{pyluatex}",
        ):
            self.assertNotIn(forbidden, tex_out)

        # TableExporter col_spec must reject all expl3 & standard-package primitives
        for bad_spec in (
            r"l>{\ProvidesExplFile{x}{1}{1}{}}r",
            r"l>{\exp_args:Nc\use:n{input}}r",
            r"l>{\tl_rescan:nn{}{}}r",
            r"l>{\pgfplotstabletypeset{a}}r",
            r"l>{\tcbinputlisting{a}}r",
            r"l>{\embedfile{a}}r",
            r"l>{\attachfile{a}}r",
            r"l>{\includepdf{a}}r",
            r"l>{\DTLloaddb{a}{b}}r",
            r"l>{\csvreader{a}{}{}}r",
            r"l>{\CatchFileBetweenTags\x{a}{b}}r",
            r"l>{\includestandalone{a}}r",
            r"l>{\externaldocument{a}}r",
            r"l>{\begin{verbatimwrite}}r",
        ):
            with self.subTest(col_spec=bad_spec):
                with self.assertRaises(ValueError):
                    TableExporter._sanitize_col_spec(bad_spec)

    def test_c2_benign_latex_packages_tikzset_tcolorbox_math_and_relative_inputs_preserved(self) -> None:
        benign_preamble = (
            "\\usepackage{etoolbox}\n"
            "\\usepackage{biblatex}\n"
            "\\usepackage{pgfplots}\n"
            "\\usepackage[most,skins,breakable]{tcolorbox}\n"
            "\\tcbuselibrary{skins,breakable}\n"
            "\\tikzset{node distance=1cm, box/.style={draw, rounded corners}}"
        )
        self.assertEqual(
            ManuscriptExporter._neutralize_dangerous_latex(benign_preamble, allow_safe_usepackage=True),
            benign_preamble,
        )
        safe_inp = r"\input{tables/generated_summary.tex}"
        self.assertEqual(
            ManuscriptExporter._neutralize_dangerous_latex(safe_inp, allow_safe_relative_input=True),
            safe_inp,
        )
        benign_math = r"$$\frac{\sum_{i=1}^{n} \alpha_i}{n} = \mu_0$$"
        self.assertEqual(
            ManuscriptExporter._neutralize_dangerous_latex(benign_math, allow_safe_usepackage=False),
            benign_math,
        )


class TestRT9H1AndM1SvgPiXhtmlAndParseError(unittest.TestCase):
    """RT9-H1 & RT9-M1: lxml PI removal, XHTML foreign elements & attrs across all 7 SVG pipelines, & ParseError -> ValueError."""

    def test_h1_pi_and_xhtml_foreign_resource_elements_and_attrs_blocked_across_all_7_pipelines(self) -> None:
        hostile_svg = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<?xml-stylesheet type="text/css" href="https://evil.test/top_pi.css"?>'
            '<svg xmlns="http://www.w3.org/2000/svg" '
            'xmlns:h="http://www.w3.org/1999/xhtml" '
            'xmlns:xlink="http://www.w3.org/1999/xlink" '
            'width="200" height="120" viewBox="0 0 200 120" '
            'ping="https://evil.test/root_ping">'
            '<?xml-stylesheet type="text/css" href="https://evil.test/inner_pi.css"?>'
            '<!-- secret comment -->'
            '<defs><linearGradient id="okGrad"/></defs>'
            '<h:img srcset="https://evil.test/srcset.png 1x" src="https://evil.test/img.png"/>'
            '<h:source srcset="https://evil.test/src2.png 2x"/>'
            '<h:video poster="https://evil.test/poster.png"><h:track src="https://evil.test/t.vtt"/></h:video>'
            '<h:audio src="https://evil.test/a.mp3"/>'
            '<h:link rel="stylesheet" href="https://evil.test/l.css"/>'
            '<h:meta http-equiv="refresh" content="0;url=https://evil.test/"/>'
            '<h:base href="https://evil.test/"/>'
            '<h:form action="https://evil.test/steal"><h:input/><h:button/><h:textarea/><h:select/></h:form>'
            '<h:frameset><h:frame src="https://evil.test/f"/></h:frameset>'
            '<h:picture><img srcset="https://evil.test/pic.png 1x"/></h:picture>'
            '<a href="https://ok.example/paper" ping="https://evil.test/a_ping">'
            '<rect id="r1" width="50" height="40" fill="url(#okGrad)" '
            'srcset="https://evil.test/attr_srcset.png 1x" '
            'poster="https://evil.test/attr_poster.png" '
            'codebase="https://evil.test/cb" '
            'archive="https://evil.test/ar.jar" '
            'longdesc="https://evil.test/ld" '
            'usemap="#evilmap" '
            'dynsrc="https://evil.test/dyn" '
            'lowsrc="https://evil.test/low"/>'
            '</a>'
            '</svg>'
        )

        with tempfile.TemporaryDirectory(prefix="mw_rt9_h1_") as td:
            p_svg = os.path.join(td, "rt9_hostile.svg")
            with open(p_svg, "wb") as fh:
                fh.write(hostile_svg.encode("utf-8"))

            canvas = SvgAnnotationCanvas("170mm")
            canvas.load_base_svg(hostile_svg)

            outputs = {
                "odt_export": (_sanitize_odt_svg_bytes(hostile_svg.encode("utf-8")) or b"").decode("utf-8"),
                "pptx_export": (_read_valid_svg_bytes(p_svg) or b"").decode("utf-8"),
                "svg_vector": (_sanitize_svg_xml_bytes(hostile_svg.encode("utf-8")) or b"").decode("utf-8"),
                "vector_scale_presets": scale_svg_for_medium(hostile_svg, "a4_thesis"),
                "svg_annotator": canvas.export_svg(),
                "epub_fountain": _sanitize_svg_bytes(hostile_svg.encode("utf-8")).decode("utf-8"),
                "mermaid_renderer": _sanitize_svg_markup(hostile_svg),
            }

            forbidden_tokens = (
                "xml-stylesheet",
                "evil.test",
                "srcset=",
                "poster=",
                "ping=",
                "codebase=",
                "archive=",
                "longdesc=",
                "usemap=",
                "dynsrc=",
                "lowsrc=",
                "<img", ":img",
                "<source", ":source",
                "<video", ":video",
                "<audio", ":audio",
                "<track", ":track",
                "<link", ":link",
                "<meta", ":meta",
                "<base", ":base",
                "<form", ":form",
                "<input", ":input",
                "<button", ":button",
                "<textarea", ":textarea",
                "<select", ":select",
                "<frame", ":frame",
                "<picture", ":picture",
            )
            for name, rendered in outputs.items():
                with self.subTest(pipeline=name):
                    low = rendered.lower()
                    for tok in forbidden_tokens:
                        self.assertNotIn(tok, low, f"{name} leaked {tok!r}: {rendered}")
                    self.assertIn("url(#okGrad)", rendered, f"{name} broke safe fill=url(#okGrad)")
                    self.assertIn("https://ok.example/paper", rendered, f"{name} broke safe <a href>")

    def test_m1_svg_annotator_malformed_svg_raises_value_error_not_parse_error(self) -> None:
        malformed_cases = [
            "<svg xmlns='http://www.w3.org/2000/svg'><unclosed>",
            "<svg><rect width='10'</svg>",
            "<<<not-xml>>>",
        ]
        for bad in malformed_cases:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    _parse_and_sanitize_base_svg(bad)
                canvas = SvgAnnotationCanvas("120mm")
                with self.assertRaises(ValueError):
                    canvas.load_base_svg(bad)
                # Explicitly ensure ET.ParseError is NOT raised directly
                try:
                    _parse_and_sanitize_base_svg(bad)
                except ET.ParseError:
                    self.fail("Raw ET.ParseError leaked instead of ValueError")
                except ValueError:
                    pass


class TestRT9M2SecondaryXlmMacroFunctions(unittest.TestCase):
    """RT9-M2-py: Block UPDATE.LINK, SAVE.COPY.AS, ON.DATA, ON.ENTRY, ON.SHEET, ON.WINDOW, ON.DOUBLECLICK, ON.RECALC."""

    def test_m2_secondary_xlm_macro_functions_blocked_in_xlsx_and_ods(self) -> None:
        xlm_funcs = [
            "UPDATE.LINK",
            "SAVE.COPY.AS",
            "ON.DATA",
            "ON.ENTRY",
            "ON.SHEET",
            "ON.WINDOW",
            "ON.DOUBLECLICK",
            "ON.RECALC",
        ]
        formulas = [f'={fn}("arg1")' for fn in xlm_funcs]
        for f in formulas:
            with self.subTest(formula=f):
                self.assertTrue(_is_dangerous_formula(f), f"Expected dangerous: {f}")
                self.assertTrue(_is_dangerous_formula(f"=_xlfn.{f[1:]}"), f"Expected namespaced dangerous: {f}")

        for safe_f in ("=SUM(A1:A5)", "=AVERAGE(B1:B5)", "=IF(A1>0, 1, 0)"):
            self.assertFalse(_is_dangerous_formula(safe_f))

        wb = CalcWorkbook("rt9_xlm")
        sh = wb.get_sheet("Sheet1")
        for idx, f in enumerate(formulas):
            sh.set_cell(idx, 0, None, formula=f)
        sh.set_cell(len(formulas), 0, 15, formula="=SUM(B1:B3)")

        with tempfile.TemporaryDirectory(prefix="mw_rt9_m2_") as td:
            ods_p = os.path.join(td, "rt9_xlm.ods")
            xlsx_p = os.path.join(td, "rt9_xlm.xlsx")
            wb.export_ods(ods_p)
            XlsxExporter.export_workbook_to_xlsx(wb, xlsx_p)

            with zipfile.ZipFile(ods_p, "r") as zf:
                ods_xml = zf.read("content.xml").decode("utf-8")
            self.assertIn('table:formula="of:=SUM(B1:B3)"', ods_xml)
            for fn in xlm_funcs:
                self.assertNotIn(f'table:formula="of:={fn}(', ods_xml)

            with zipfile.ZipFile(xlsx_p, "r") as zf:
                xlsx_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertIn("<f>SUM(B1:B3)</f>", xlsx_xml)
            for fn in xlm_funcs:
                self.assertNotIn(f"<f>{fn}(", xlsx_xml)


if __name__ == "__main__":
    unittest.main()
