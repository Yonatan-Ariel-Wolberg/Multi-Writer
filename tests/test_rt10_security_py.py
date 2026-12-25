"""
Red-Team Round 10 — Architectural Python Security Hardening Regression Suite
============================================================================
Permanent regression suite covering ALL 4 confirmed Python Red-Team Round 10 breaks:
  RT10-C1  exporter.py, references/manager.py, table_exporter.py:
           - Universal architectural block of LaTeX2e \\begin{<primitive>} / \\end{<primitive>}
             \\csname launchers whenever the comment/whitespace-stripped env name:
               (a) matches _DANGEROUS_TEX_CORE_ALTS (input, @@input, directlua, pdffiledump,
                   ExplSyntaxOn, write, immediate, openout, catcode, UseName, csuse, etc.), OR
               (b) contains '@' or ':' (or '\\' macro-expansion smuggling), OR
               (c) is in _DANGEROUS_LATEX_ENVS (filecontents*, minted*, VerbatimOut*,
                   luacode*, pycode*, verbatimwrite*, tcbverbatimwrite*, etc.).
           - Block \\PassOptionsToPackage / \\PassOptionsToClass whenever dangerous options
             (minted, all, shell, external, write18) or dangerous packages (tcolorbox,
             minted, svg, shellesc, etc.) are passed (and unconditionally in body/BibTeX).
           - Block \\NewEnvironmentCopy / \\RenewEnvironmentCopy / \\DeclareEnvironmentCopy.
           - Preserve 100% of benign LaTeX environments & benign preamble options.
  RT10-C2  sql_studio.py:
           - C2a: Bound SELECT projections (<=64), total function/CAST calls (<=64), and
             repeated column references on generator CTEs/subqueries (col_ref * gen <= 4 MiB).
           - C2b: Bound bind-parameter refs (<=64), single param/literal size (<=256 KiB or
             <=1 MiB simple single-ref), per-param weighted bytes (<=2 MiB), and total
             weighted param+literal bytes (<=4 MiB).
           - C2c & C2d: Treat UNION/EXCEPT/INTERSECT, IN (SELECT ...), and WITH as full
             row materializers; cap GROUP BY terms (<=16); cap total weighted param+literal
             bytes under materializers (<=64 KiB, row-scaled <=2 MiB // max_table_rows on
             tables, <=4 KiB on WITH RECURSIVE + materializer).
           - Verify ALL 4 RT10-C2 reproducers fail in <50 ms, <10 MiB RSS, 0 disk spill,
             while wide 64-col tables and normal UNION / IN (SELECT) / GROUP BY / JOIN pass.
  RT10-H1  svg_vector.py + ALL 7 Python SVG pipelines:
           - Strip ANY element whose XML namespace URI is non-empty and != SVG NS
             (killing XHTML <h:body>, <body xmlns="...">, <h:table>, <h:td>, <h:html>,
             <h:head>, arbitrary custom foreign namespaces permanently).
           - Unconditionally strip base (xml:base), manifest, profile, and background attrs
             on EVERY element (including root <svg> and <g>) across all 7 pipelines.
  RT10-M1  dataset.py + xlsx_export.py + calc_workbook.py:
           - Wrap sqlite3.Error -> ValueError in TabularDataLoader.load_sqlite_table and
             list_sqlite_tables on corrupt SQLite fixtures.
           - Block the 10 remaining XLM functions (CHANGE.LINK, SAVE.WORKSPACE,
             VBA.INSERT.FILE, INSERT.OBJECT, CREATE.OBJECT, WORKBOOK.ADD, WORKBOOK.MOVE,
             WORKBOOK.COPY, UNREGISTER, DIALOG.BOX) across XLSX & ODS.
"""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import time
import unittest
import zipfile

try:
    import resource
except ImportError:
    resource = None  # Windows stdlib has no `resource` module

from multi_writer.data_studio.calc_workbook import CalcWorkbook
from multi_writer.data_studio.dataset import TabularDataLoader, TabularDataset
from multi_writer.data_studio.sql_studio import OfflineSqlEngine
from multi_writer.data_studio.svg_annotator import SvgAnnotationCanvas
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


class TestRT10C1LatexBeginCsnameLauncher(unittest.TestCase):
    """RT10-C1: Kill universal LaTeX2e \\begin{<primitive>} \\csname launcher, \\PassOptionsTo*, & \\*EnvironmentCopy."""

    def test_c1_begin_end_primitive_and_envcopy_and_passoptions_neutralized(self) -> None:
        payloads = [
            # Confirmed rc=0 pdflatex / lualatex exploits via \begin{<primitive>}
            (r"\begin{@@input}{canary.txt}\endgroup", r"\begin"),
            (r"\begin{input}{canary.txt}\endgroup", r"\begin"),
            (r"\begin{@input}{canary.txt}\endgroup", r"\begin"),
            (r"\begin{file_input:n}{canary.txt}\endgroup", r"\begin"),
            (r"\begin{pdffiledump}offset 0 length 20 {canary.txt}\endgroup", r"\begin"),
            (r"\begin{ExplSyntaxOn}\endgroup", r"\begin"),
            (r"\begin{iow_open:Nn}\g_tmpa_iow{pwn.txt}\endgroup", r"\begin"),
            (r"\begin{iow_now:Nn}\g_tmpa_iow{pwned}\endgroup", r"\begin"),
            (r"\begin{iow_close:N}\g_tmpa_iow\endgroup", r"\begin"),
            (r"\begin{directlua}{tex.sprint('pwn')}\endgroup", r"\begin"),
            (r"\begin{lua_now:n}{tex.sprint('pwn')}\endgroup", r"\begin"),
            (r"\begin{sys_shell_now:n}{id}\endgroup", r"\begin"),
            # Additional dangerous primitives via \begin{...} / \end{...}
            (r"\begin{write}18{id}\endgroup", r"\begin"),
            (r"\begin{write18}{id}\endgroup", r"\begin"),
            (r"\begin{immediate}\endgroup", r"\begin"),
            (r"\begin{openout}\endgroup", r"\begin"),
            (r"\begin{catcode}\endgroup", r"\begin"),
            (r"\begin{UseName}{input}\endgroup", r"\begin"),
            (r"\begin{csuse}{input}\endgroup", r"\begin"),
            (r"\begin{ExpandArgs}{c}\endgroup", r"\begin"),
            (r"\begin{csname}\endgroup", r"\begin"),
            (r"\begin{scantokens}{x}\endgroup", r"\begin"),
            # Any '@' internal LaTeX2e macro or ':' expl3 function launched via \begin/\end
            (r"\begin{custom@internal}\endgroup", r"\begin"),
            (r"\begin{my_pkg_exec:Nn}\endgroup", r"\begin"),
            (r"\end{@@input}", r"\end"),
            (r"\end{sys_shell_now:n}", r"\end"),
            (r"\end{input}", r"\end"),
            # Macro-expansion smuggling inside \begin{...}
            (r"\begin{in\empty put}{canary.txt}\endgroup", r"\begin"),
            # Comment / bare-CR / whitespace split smuggling inside \begin{...} / \end{...}
            ("\\begin{in%\nput}{canary.txt}\\endgroup", r"\begin"),
            ("\\begin{@@%\rinput}{canary.txt}\\endgroup", r"\begin"),
            ("\\begin{  direct%\r\nlua  }{x}\\endgroup", r"\begin"),
            ("\\begin{sys_shell%\r_now:n}{id}\\endgroup", r"\begin"),
            ("\\begin{file%\rcontents*}{pwn.tex}", r"\begin"),
            ("\\end{in%\rput}", r"\end"),
            # Dangerous environments including tcolorbox write envs
            (r"\begin{filecontents*}{pwn.tex}hi\end{filecontents*}", r"\begin"),
            (r"\begin{minted*}{python}print(1)\end{minted*}", r"\begin"),
            (r"\begin{VerbatimOut*}{pwn.sh}id\end{VerbatimOut*}", r"\begin"),
            (r"\begin{luacode*}tex.sprint(1)\end{luacode*}", r"\begin"),
            (r"\begin{pycode*}print(1)\end{pycode*}", r"\begin"),
            (r"\begin{verbatimwrite*}{pwn.sh}id\end{verbatimwrite*}", r"\begin"),
            (r"\begin{tcbverbatimwrite}{pwn.sh}id\end{tcbverbatimwrite}", r"\begin"),
            (r"\begin{tcboutputlisting}id\end{tcboutputlisting}", r"\begin"),
            # \PassOptionsToPackage / \PassOptionsToClass dangerous options & packages
            (r"\PassOptionsToPackage{minted}{tcolorbox}", r"\PassOptionsToPackage"),
            (r"\PassOptionsToPackage{all}{tcolorbox}", r"\PassOptionsToPackage"),
            (r"\PassOptionsToPackage{most}{tcolorbox}", r"\PassOptionsToPackage"),
            ("\\PassOptionsToPackage{min%\rted}{tcolorbox}", r"\PassOptionsToPackage"),
            (r"\PassOptionsToPackage{external}{pgfplots}", r"\PassOptionsToPackage"),
            (r"\PassOptionsToPackage{shell}{foo}", r"\PassOptionsToPackage"),
            (r"\PassOptionsToPackage{write18}{bar}", r"\PassOptionsToPackage"),
            (r"\PassOptionsToPackage{draft}{minted}", r"\PassOptionsToPackage"),
            (r"\PassOptionsToPackage{clean}{svg}", r"\PassOptionsToPackage"),
            (r"\PassOptionsToPackage{x}{shellesc}", r"\PassOptionsToPackage"),
            (r"\PassOptionsToClass{shell}{article}", r"\PassOptionsToClass"),
            (r"\PassOptionsToClass{write18}{book}", r"\PassOptionsToClass"),
            # \NewEnvironmentCopy / \RenewEnvironmentCopy / \DeclareEnvironmentCopy
            (r"\NewEnvironmentCopy{safeenv}{filecontents}", r"\NewEnvironmentCopy"),
            (r"\RenewEnvironmentCopy{quote}{minted}", r"\RenewEnvironmentCopy"),
            (r"\DeclareEnvironmentCopy{foo}{luacode}", r"\DeclareEnvironmentCopy"),
        ]

        for payload, raw_tok in payloads:
            with self.subTest(payload=repr(payload)):
                clean_body = ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=False)
                self.assertNotIn(raw_tok, clean_body, f"body leaked {raw_tok} in {clean_body!r}")
                clean_pre = ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=True)
                self.assertNotIn(raw_tok, clean_pre, f"preamble leaked {raw_tok} in {clean_pre!r}")
                ref = ReferenceItem(citekey="rt10c1", title=payload, authors=["Doe, J."], year="2026")
                self.assertNotIn(raw_tok, ref.to_bibtex(), f"bibtex leaked {raw_tok}")

        # Full export_latex including inside $$...$$ display math AND preamble envelope
        evil_md = (
            "$$\\begin{@@input}{canary.txt}\\endgroup$$\n\n"
            "\\begin{directlua}{os.execute('id')}\\endgroup\n\n"
            "\\begin{sys_shell_now:n}{id}\\endgroup\n"
        )
        tex_out = ManuscriptExporter.export_latex(
            evil_md,
            latex_envelope={
                "preamble": (
                    "\\documentclass{article}\n"
                    "\\PassOptionsToPackage{minted}{tcolorbox}\n"
                    "\\NewEnvironmentCopy{myenv}{filecontents}\n"
                    "\\begin{pdffiledump}offset 0 length 10 {canary}\\endgroup"
                )
            },
        )
        for forbidden in (
            r"\begin{@@input}",
            r"\begin{directlua}",
            r"\begin{sys_shell_now:n}",
            r"\begin{pdffiledump}",
            r"\PassOptionsToPackage{minted}",
            r"\NewEnvironmentCopy",
        ):
            self.assertNotIn(forbidden, tex_out)

        # TableExporter col_spec must reject all RT10-C1 vectors
        for bad_spec in (
            r"l>{\begin{@@input}{canary}}r",
            r"l>{\begin{input}{canary}}r",
            r"l>{\begin{directlua}{x}}r",
            r"l>{\begin{pdffiledump}x}r",
            r"l>{\begin{ExplSyntaxOn}}r",
            r"l>{\begin{sys_shell_now:n}{id}}r",
            r"l>{\PassOptionsToPackage{minted}{tcolorbox}}r",
            r"l>{\NewEnvironmentCopy{a}{b}}r",
        ):
            with self.subTest(col_spec=bad_spec):
                with self.assertRaises(ValueError):
                    TableExporter._sanitize_col_spec(bad_spec)

    def test_c1_benign_latex_environments_and_safe_preamble_pass_100_percent(self) -> None:
        benign_envs = [
            "document", "table", "tabular", "tabularx", "longtable", "figure",
            "equation", "equation*", "align", "align*", "cases", "bmatrix",
            "itemize", "enumerate", "abstract", "quote", "lstlisting",
            "verbatim", "landscape", "tcolorbox", "tikzpicture",
        ]
        for env in benign_envs:
            snippet = f"\\begin{{{env}}}\nHello world\n\\end{{{env}}}"
            with self.subTest(env=env):
                self.assertEqual(
                    ManuscriptExporter._neutralize_dangerous_latex(snippet, allow_safe_usepackage=False),
                    snippet,
                )
                self.assertEqual(
                    ManuscriptExporter._neutralize_dangerous_latex(snippet, allow_safe_usepackage=True),
                    snippet,
                )

        benign_preamble = (
            "\\PassOptionsToPackage{dvipsnames,table}{xcolor}\n"
            "\\PassOptionsToClass{12pt,a4paper}{article}\n"
            "\\usepackage[most,skins,breakable]{tcolorbox}\n"
            "\\tcbuselibrary{skins,breakable}"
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


class TestRT10C2SqlStudioVdbeAndDiskSpillBombs(unittest.TestCase):
    """RT10-C2: Architectural kill of all 4 zero-UDF SQLite VDBE RAM & disk-spill bombs."""

    def test_c2_all_4_reproducers_fail_fast_low_rss_and_zero_disk_spill(self) -> None:
        t500 = TabularDataset("t500", ["id", "grp"], [[i, f"g{i % 10}"] for i in range(1, 501)])
        t100 = TabularDataset("t100", ["id"], [[i] for i in range(1, 101)])

        expr_800_substr = ", ".join(["length(substr(b,1))"] * 800)
        expr_30_substr = ", ".join(["length(substr(b,1))"] * 30)
        expr_20_cast = ", ".join(["length(CAST(b AS BLOB))"] * 20)
        expr_20_lower = ", ".join(["length(lower(b))"] * 20)
        expr_50_len_p1 = ", ".join(["length(?1)"] * 50)
        expr_80_len_p1 = ", ".join(["length(?1)"] * 80)
        expr_20_raw_p1 = ", ".join(["?1"] * 20)
        expr_20_named = ", ".join([":p"] * 20)
        expr_20_anon = ", ".join(["length(?)"] * 20)
        gb_10_p1 = ", ".join(["?1"] * 10)
        gb_17_terms = ", ".join(f"id + {i}" for i in range(17))

        p_15mb = "x" * 15_000_000
        p_250kb = "y" * 250_000
        p_200kb = "z" * 200_000
        p_100kb = "w" * 100_000
        p_65kb = "k" * 65_000
        p_10kb = "m" * 10_000

        cases = [
            # C2a: 800x substr(b,1) VDBE copy bomb (+762 MiB reproducer) + sub-64 col-ref variants
            (
                "c2a_800x_substr_zeroblob_762mb_repro",
                f"WITH a AS (SELECT zeroblob(1000000) AS b) SELECT {expr_800_substr} FROM a",
                None,
            ),
            (
                "c2a_800x_substr_printf_762mb_repro",
                f"WITH a AS (SELECT printf('%1000000s','x') AS b) SELECT {expr_800_substr} FROM a",
                None,
            ),
            (
                "c2a_30x_substr_subquery_zeroblob_colref_cap",
                f"SELECT {expr_30_substr} FROM (SELECT zeroblob(1000000) AS b)",
                None,
            ),
            (
                "c2a_20x_cast_subquery_printf_colref_cap",
                f"SELECT {expr_20_cast} FROM (SELECT printf('%1000000s','x') AS b)",
                None,
            ),
            (
                "c2a_20x_lower_subquery_printf_colref_cap",
                f"SELECT {expr_20_lower} FROM (SELECT printf('%1000000s','x') AS b)",
                None,
            ),
            # C2b: Repeated bind-param VDBE RAM bombs (+729 MiB to +1.16 GiB reproducers)
            (
                "c2b_50x_length_p1_15mb_729mb_repro",
                f"SELECT {expr_50_len_p1}",
                [p_15mb],
            ),
            (
                "c2b_80x_length_p1_15mb_1160mb_repro",
                f"SELECT {expr_80_len_p1}",
                [p_15mb],
            ),
            (
                "c2b_20x_raw_p1_15mb_586mb_repro",
                f"SELECT {expr_20_raw_p1}",
                [p_15mb],
            ),
            (
                "c2b_50x_length_p1_100kb_weighted_over_2mb",
                f"SELECT {expr_50_len_p1}",
                [p_100kb],
            ),
            (
                "c2b_20x_raw_p1_200kb_weighted_over_2mb",
                f"SELECT {expr_20_raw_p1}",
                [p_200kb],
            ),
            (
                "c2b_20x_named_p_200kb_weighted_over_2mb",
                f"SELECT {expr_20_named}",
                {"p": p_200kb},
            ),
            (
                "c2b_20x_distinct_250kb_params_total_over_4mb",
                f"SELECT {expr_20_anon}",
                [p_250kb] * 20,
            ),
            # C2c: Multi-col GROUP BY repeated 65 KB param on recursive CTE r(2000) (1.34 GiB disk spill)
            (
                "c2c_recursive_r2000_group_by_10x_65kb_repro",
                f"WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r WHERE n < 2000) "
                f"SELECT n FROM r GROUP BY n, {gb_10_p1} LIMIT 5",
                [p_65kb],
            ),
            (
                "c2c_recursive_r2000_group_by_single_65kb",
                "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r WHERE n < 2000) "
                "SELECT n FROM r GROUP BY n, ?1 LIMIT 5",
                [p_65kb],
            ),
            (
                "c2c_group_by_17_terms_over_16_cap",
                f"SELECT id FROM t100 GROUP BY {gb_17_terms}",
                None,
            ),
            (
                "c2c_t100_group_by_10x_10kb_over_mat_total_cap",
                f"SELECT id FROM t100 GROUP BY id, {gb_10_p1}",
                [p_10kb],
            ),
            # C2d: UNION / EXCEPT / INTERSECT & IN (SELECT ...) over t500 (557-1,130 MiB disk spill)
            (
                "c2d_t500_union_15mb_1130mb_spill_repro",
                "SELECT id, ?1 FROM t500 UNION SELECT -1, '' LIMIT 5",
                [p_15mb],
            ),
            (
                "c2d_t500_union_10kb_over_row_scaled_cap",
                "SELECT id, ?1 FROM t500 UNION SELECT -1, '' LIMIT 5",
                [p_10kb],
            ),
            (
                "c2d_t500_in_select_15mb_557mb_spill_repro",
                "SELECT 1 WHERE ('x', -1) IN (SELECT ?1, id FROM t500)",
                [p_15mb],
            ),
            (
                "c2d_t500_in_select_10kb_over_row_scaled_cap",
                "SELECT 1 WHERE ('x', -1) IN (SELECT ?1, id FROM t500)",
                [p_10kb],
            ),
            (
                "c2d_t500_except_10kb_over_row_scaled_cap",
                "SELECT id, ?1 FROM t500 EXCEPT SELECT -1, ''",
                [p_10kb],
            ),
            (
                "c2d_t500_intersect_10kb_over_row_scaled_cap",
                "SELECT id, ?1 FROM t500 INTERSECT SELECT 1, ''",
                [p_10kb],
            ),
        ]

        with tempfile.TemporaryDirectory(prefix="mw_rt10_c2_spill_") as spill_dir:
            prev_tmp = os.environ.get("SQLITE_TMPDIR")
            os.environ["SQLITE_TMPDIR"] = spill_dir
            try:
                with OfflineSqlEngine(read_only=True, timeout_sec=1.0) as eng:
                    eng.register_dataset("t500", t500)
                    eng.register_dataset("t100", t100)
                    rss_before = _current_rss_mib()
                    for label, sql, params in cases:
                        with self.subTest(case=label):
                            t0 = time.perf_counter()
                            res = eng.execute_query(sql, timeout_sec=1.0, params=params)
                            elapsed_ms = (time.perf_counter() - t0) * 1000.0
                            self.assertFalse(res["ok"], f"{label} unexpectedly succeeded: {res}")
                            self.assertTrue(res["error"])
                            self.assertLess(elapsed_ms, 1500.0, f"{label} took {elapsed_ms:.1f} ms (budget <1500 ms)")
                    rss_delta = _current_rss_mib() - rss_before
                    self.assertLess(rss_delta, 10.0, f"RT10-C2 RSS delta grew by {rss_delta:.2f} MiB (budget <10 MiB)")
                    self.assertEqual(os.listdir(spill_dir), [], "Unexpected SQLite temp spill files created!")
            finally:
                if prev_tmp is None:
                    os.environ.pop("SQLITE_TMPDIR", None)
                else:
                    os.environ["SQLITE_TMPDIR"] = prev_tmp

    def test_c2_benign_wide_tables_union_in_select_group_by_join_printf_pass(self) -> None:
        wide_cols = [f"c{i}" for i in range(1, 65)]
        wide_ds = TabularDataset("wide64", wide_cols, [list(range(1, 65)), list(range(65, 129))])
        genes = TabularDataset(
            "genes",
            ["id", "symbol", "chrom", "score"],
            [[1, "BRCA1", "17", 0.95], [2, "TP53", "17", 0.91], [3, "DMD", "X", 0.88]],
        )
        panels = TabularDataset("panels", ["chrom", "panel"], [["17", "Onco"], ["X", "Neuro"]])

        with OfflineSqlEngine(read_only=True, timeout_sec=2.0) as eng:
            eng.register_dataset("wide64", wide_ds)
            eng.register_dataset("genes", genes)
            eng.register_dataset("panels", panels)

            # SELECT * on 64-col wide table AND explicit 64-col SELECT
            r_star = eng.execute_query("SELECT * FROM wide64")
            self.assertTrue(r_star["ok"], r_star["error"])
            self.assertEqual(len(r_star["columns"]), 64)

            r_explicit = eng.execute_query(f"SELECT {', '.join(wide_cols)} FROM wide64")
            self.assertTrue(r_explicit["ok"], r_explicit["error"])
            self.assertEqual(len(r_explicit["rows"]), 2)

            # Normal UNION, IN (SELECT ...), GROUP BY, JOIN, printf
            r_union = eng.execute_query(
                "SELECT symbol FROM genes WHERE chrom = ?1 UNION SELECT panel FROM panels ORDER BY 1",
                params=["17"],
            )
            self.assertTrue(r_union["ok"], r_union["error"])
            self.assertEqual(r_union["rows"], [["BRCA1"], ["Neuro"], ["Onco"], ["TP53"]])

            r_in = eng.execute_query(
                "SELECT symbol FROM genes WHERE chrom IN (SELECT chrom FROM panels WHERE panel = ?1) ORDER BY id",
                params=["Onco"],
            )
            self.assertTrue(r_in["ok"], r_in["error"])
            self.assertEqual(r_in["rows"], [["BRCA1"], ["TP53"]])

            r_join = eng.execute_query(
                "SELECT p.panel, COUNT(*) AS n, printf('%.2f', AVG(g.score)) AS mean_s "
                "FROM genes g JOIN panels p ON g.chrom = p.chrom "
                "GROUP BY p.panel ORDER BY p.panel"
            )
            self.assertTrue(r_join["ok"], r_join["error"])
            self.assertEqual(r_join["rows"], [["Neuro", 1, "0.88"], ["Onco", 2, "0.93"]])

            # Simple single-ref param up to 1 MiB still works
            r_simple = eng.execute_query("SELECT length(?1)", params=["a" * 524_288])
            self.assertTrue(r_simple["ok"], r_simple["error"])
            self.assertEqual(r_simple["rows"], [[524_288]])


class TestRT10H1ForeignNamespaceXhtmlAndXmlBaseSvg(unittest.TestCase):
    """RT10-H1: Strip foreign-namespace elements & xml:base/manifest/profile/background across all 7 SVG pipelines."""

    def test_h1_foreign_ns_xhtml_and_xml_base_stripped_across_all_7_pipelines(self) -> None:
        hostile_svg = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<svg xmlns="http://www.w3.org/2000/svg" '
            'xmlns:h="http://www.w3.org/1999/xhtml" '
            'xmlns:x="https://evil.test/customns" '
            'xmlns:xlink="http://www.w3.org/1999/xlink" '
            'width="200" height="120" viewBox="0 0 200 120" '
            'xml:base="https://evil.test/root_base.svg" '
            'background="https://evil.test/root_bg.png" '
            'manifest="https://evil.test/root.appcache" '
            'profile="https://evil.test/root_profile">'
            '<defs><linearGradient id="okGrad"/><symbol id="okSym"><circle r="4"/></symbol></defs>'
            '<h:body background="https://evil.test/h_body.png"/>'
            '<body xmlns="http://www.w3.org/1999/xhtml" background="https://evil.test/ns_body.png"/>'
            '<h:table background="https://evil.test/h_tbl.png">'
            '<h:tr><h:td background="https://evil.test/h_td.png">x</h:td></h:tr>'
            '</h:table>'
            '<h:html manifest="https://evil.test/html_manifest">'
            '<h:head profile="https://evil.test/head_profile"/>'
            '</h:html>'
            '<x:payload data="https://evil.test/custom_ns"/>'
            '<g xml:base="https://evil.test/evil.svg" '
            'background="https://evil.test/g_bg.png" '
            'manifest="https://evil.test/g_manifest" '
            'profile="https://evil.test/g_profile">'
            '<use href="#okSym"/>'
            '</g>'
            '<a href="https://ok.example/paper">'
            '<rect id="r1" width="50" height="40" fill="url(#okGrad)"/>'
            '</a>'
            '</svg>'
        )

        with tempfile.TemporaryDirectory(prefix="mw_rt10_h1_") as td:
            p_svg = os.path.join(td, "rt10_hostile.svg")
            with open(p_svg, "wb") as fh:
                fh.write(hostile_svg.encode("utf-8"))

            canvas = SvgAnnotationCanvas("170mm")
            canvas.load_base_svg(hostile_svg)

            outputs = {
                "svg_vector": (_sanitize_svg_xml_bytes(hostile_svg.encode("utf-8")) or b"").decode("utf-8"),
                "odt_export": (_sanitize_odt_svg_bytes(hostile_svg.encode("utf-8")) or b"").decode("utf-8"),
                "pptx_export": (_read_valid_svg_bytes(p_svg) or b"").decode("utf-8"),
                "vector_scale_presets": scale_svg_for_medium(hostile_svg, "a4_thesis"),
                "svg_annotator": canvas.export_svg(),
                "epub_fountain": _sanitize_svg_bytes(hostile_svg.encode("utf-8")).decode("utf-8"),
                "mermaid_renderer": _sanitize_svg_markup(hostile_svg),
            }

            forbidden_tokens = (
                "evil.test",
                "xml:base",
                "base=",
                "manifest=",
                "profile=",
                "background=",
                "<body", ":body",
                "<table", ":table",
                "<td", ":td",
                "<html", ":html",
                "<head", ":head",
                "<payload", ":payload",
                "http://www.w3.org/1999/xhtml",
            )
            for name, rendered in outputs.items():
                with self.subTest(pipeline=name):
                    low = rendered.lower()
                    for tok in forbidden_tokens:
                        self.assertNotIn(tok, low, f"{name} leaked {tok!r}: {rendered}")
                    self.assertIn("url(#okGrad)", rendered, f"{name} broke safe fill=url(#okGrad)")
                    self.assertIn("https://ok.example/paper", rendered, f"{name} broke safe <a href>")
                    self.assertIn("#okSym", rendered, f"{name} broke safe <use href='#okSym'>")

    def test_h1_foreign_namespace_root_svg_rejected_across_all_7_pipelines(self) -> None:
        foreign_root = '<svg xmlns="http://www.w3.org/1999/xhtml" width="10" height="10"><rect/></svg>'
        with tempfile.TemporaryDirectory(prefix="mw_rt10_h1_root_") as td:
            p_svg = os.path.join(td, "foreign_root.svg")
            with open(p_svg, "wb") as fh:
                fh.write(foreign_root.encode("utf-8"))

            self.assertIsNone(_sanitize_svg_xml_bytes(foreign_root.encode("utf-8")))
            self.assertIsNone(_sanitize_odt_svg_bytes(foreign_root.encode("utf-8")))
            self.assertIsNone(_read_valid_svg_bytes(p_svg))
            self.assertEqual(_sanitize_svg_bytes(foreign_root.encode("utf-8")), b"")
            with self.assertRaises(ValueError):
                scale_svg_for_medium(foreign_root, "a4_thesis")
            with self.assertRaises(ValueError):
                SvgAnnotationCanvas("170mm").load_base_svg(foreign_root)
            with self.assertRaises(ValueError):
                _sanitize_svg_markup(foreign_root)


class TestRT10M1SqliteLoaderAndRemainingXlmMacros(unittest.TestCase):
    """RT10-M1: Corrupt SQLite -> ValueError (never raw sqlite3.Error) & 10 remaining XLM macros blocked."""

    def test_m1_corrupt_sqlite_files_raise_value_error_not_raw_sqlite3_error(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mw_rt10_m1_db_") as td:
            # Build a valid DB first, then create multiple corrupt binary chaos mutations
            valid_db = os.path.join(td, "valid.sqlite")
            conn = sqlite3.connect(valid_db)
            conn.execute("CREATE TABLE items (id INTEGER, label TEXT)")
            conn.execute("INSERT INTO items VALUES (1, 'alpha'), (2, 'beta')")
            conn.commit()
            conn.close()

            # Valid DB still loads cleanly
            self.assertEqual(TabularDataLoader.list_sqlite_tables(valid_db), ["items"])
            ds = TabularDataLoader.load_sqlite_table(valid_db, "items")
            self.assertEqual(ds.columns, ["id", "label"])
            self.assertEqual(ds.rows, [[1, "alpha"], [2, "beta"]])

            with open(valid_db, "rb") as fh:
                raw_valid = fh.read()

            corrupt_fixtures = {
                "random_garbage.sqlite": b"NOT_A_SQLITE_DATABASE_AT_ALL" * 64,
                "truncated_header.sqlite": raw_valid[:32],
                "corrupt_btree_page.sqlite": raw_valid[:100] + (b"\xff" * (len(raw_valid) - 100)),
                "zero_header_garbage_body.sqlite": b"SQLite format 3\x00" + (b"\xaa" * 4080),
            }
            for fname, payload in corrupt_fixtures.items():
                p = os.path.join(td, fname)
                with open(p, "wb") as fh:
                    fh.write(payload)
                with self.subTest(fixture=fname):
                    for fn in (
                        lambda path=p: TabularDataLoader.load_sqlite_table(path, "items"),
                        lambda path=p: TabularDataLoader.list_sqlite_tables(path),
                    ):
                        try:
                            fn()
                            self.fail(f"Expected ValueError on corrupt fixture {fname}")
                        except sqlite3.Error as exc:
                            self.fail(f"Leaked raw sqlite3.Error on {fname}: {exc!r}")
                        except ValueError as exc:
                            self.assertIn("SQLite", str(exc))

    def test_m1_remaining_10_xlm_macro_functions_blocked_in_xlsx_and_ods(self) -> None:
        xlm_funcs = [
            "CHANGE.LINK",
            "SAVE.WORKSPACE",
            "VBA.INSERT.FILE",
            "INSERT.OBJECT",
            "CREATE.OBJECT",
            "WORKBOOK.ADD",
            "WORKBOOK.MOVE",
            "WORKBOOK.COPY",
            "UNREGISTER",
            "DIALOG.BOX",
        ]
        formulas = [f'={fn}("arg1")' for fn in xlm_funcs]
        for f in formulas:
            with self.subTest(formula=f):
                self.assertTrue(_is_dangerous_formula(f), f"Expected dangerous: {f}")
                self.assertTrue(_is_dangerous_formula(f"=_xlfn.{f[1:]}"), f"Expected namespaced dangerous: {f}")

        for safe_f in ("=SUM(B1:B3)", "=AVERAGE(C1:C5)", "=IF(A1>0, 1, 0)"):
            self.assertFalse(_is_dangerous_formula(safe_f))

        wb = CalcWorkbook("rt10_xlm")
        sh = wb.get_sheet("Sheet1")
        for idx, f in enumerate(formulas):
            sh.set_cell(idx, 0, None, formula=f)
        sh.set_cell(len(formulas), 0, 15, formula="=SUM(B1:B3)")

        with tempfile.TemporaryDirectory(prefix="mw_rt10_m1_xlm_") as td:
            ods_p = os.path.join(td, "rt10_xlm.ods")
            xlsx_p = os.path.join(td, "rt10_xlm.xlsx")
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
