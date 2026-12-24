"""
Red-Team Round 11 — Final Python Security Hardening Regression Suite
====================================================================
Permanent regression suite covering ALL 5 confirmed Python Red-Team Round 11 breaks:
  RT11-C1  exporter.py, references/manager.py, table_exporter.py:
           - Neutralize \\newhelp, \\luafunction, \\luabytecode, \\luabytecodecall,
             \\luadef, and \\luaescapestring (both direct and via \\begin{...}/\\end{...})
             across LaTeX body/preamble/math, BibTeX, and table col_spec.
  RT11-H1  exporter.py, references/manager.py, table_exporter.py:
           - Neutralize all 18 pdfTeX raw PDF object/action/JS injection primitives:
             \\pdfannot, \\pdfcatalog, \\pdfstartlink, \\pdfendlink, \\pdfnames,
             \\pdfliteral, \\pdftrailer, \\pdfximage, \\pdfrefximage, \\pdfxform,
             \\pdfrefxform, \\pdfinfo, \\pdfpageattr, \\pdfpagesattr, \\pdfpageresources,
             \\pdfoutline, \\pdfdest, \\pdfthread.
  RT11-H2  exporter.py, references/manager.py, table_exporter.py:
           - Apply dangerous-option/target checks to \\documentclass[...]{...} (blocking
             minted, all, shell, external, write18 while preserving benign
             \\documentclass[12pt,a4paper]{report}), \\pgfkeys{...}, \\pgfqkeys{...}{...},
             and \\tcbset{...} (blocking external, system call, shell, listing file,
             minted), AND block tcblisting / tcblisting* in dangerous LaTeX envs.
  RT11-C2  sql_studio.py:
           - Broaden _SQL_BIND_PARAM_RE to match ALL SQLite positional & named bind
             parameters (:1, @1, $1, :é, $a::b, $a(1), :1a, ?, ?N) without false-positiving
             on quoted column identifiers.
           - Enforce hard len(params) <= 64 cap on both sequence and dict params AND
             unconditional sum(param_bytes) <= 4 MiB (and <= 64 KiB under materializers
             or table queries) even when regex match count == 0.
  RT11-C3  sql_studio.py:
           - Include non-ALL UNION (not only UNION ALL) in the recursive-CTE materializer
             gate (with or without explicit RECURSIVE keyword).
           - Tighten literal + param cap to <= 256 B under WITH RECURSIVE + UNION /
             GROUP BY / DISTINCT and cap progress-handler VM ticks (<= 5_000 ticks at
             interval 200 -> < 50 ms, < 2 MiB RAM, 0 disk spill) while keeping legitimate
             small recursive CTEs (counters n<50, hierarchical tree paths) 100% passing.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest

try:
    import resource
except ImportError:
    resource = None  # Windows stdlib has no `resource` module

from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.data_studio.sql_studio import (
    OfflineSqlEngine,
    _MAX_SQLITE_RECURSIVE_VM_TICKS,
    _SQL_BIND_PARAM_RE,
)
from multi_writer.data_studio.table_exporter import TableExporter
from multi_writer.export.exporter import ManuscriptExporter
from multi_writer.references.manager import ReferenceItem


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


class TestRT11C1NewhelpAndLuaTeXPrimitives(unittest.TestCase):
    """RT11-C1: Kill \\newhelp and LuaTeX bytecode/function primitives across exporter, BibTeX, and tables."""

    def test_c1_newhelp_and_luatex_primitives_neutralized_everywhere(self) -> None:
        payloads = [
            # Confirmed pdflatex -no-shell-escape LFI & file-write via \newhelp
            (r"\newhelp\myh{pdffiledump}", r"\newhelp"),
            (r"\newhelp\myh{@@input}", r"\newhelp"),
            (r"\newhelp\myi{immediate}", r"\newhelp"),
            (r"\begin{newhelp}\myh{@@input}\endgroup", r"\begin"),
            ("\\begin{new%\nhelp}\\myh{@@input}\\endgroup", r"\begin"),
            ("\\begin{new%\rhelp}\\myh{@@input}\\endgroup", r"\begin"),
            # LuaTeX bytecode / function execution primitives
            (r"\luafunction1", r"\luafunction"),
            (r"\luabytecode1{os.execute('id')}", r"\luabytecode"),
            (r"\luabytecodecall1", r"\luabytecodecall"),
            (r"\luadef\pwn1", r"\luadef"),
            (r"\luaescapestring{test}", r"\luaescapestring"),
            (r"\begin{luafunction}1\endgroup", r"\begin"),
            (r"\begin{luabytecode}1\endgroup", r"\begin"),
            (r"\begin{luabytecodecall}1\endgroup", r"\begin"),
            (r"\begin{luadef}\pwn1\endgroup", r"\begin"),
            (r"\begin{luaescapestring}{x}\endgroup", r"\begin"),
            ("\\begin{lua%\nfunction}1\\endgroup", r"\begin"),
            ("\\begin{lua%\rbytecodecall}1\\endgroup", r"\begin"),
        ]

        for payload, raw_tok in payloads:
            with self.subTest(payload=repr(payload)):
                clean_body = ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=False)
                self.assertNotIn(raw_tok, clean_body, f"body leaked {raw_tok} in {clean_body!r}")
                clean_pre = ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=True)
                self.assertNotIn(raw_tok, clean_pre, f"preamble leaked {raw_tok} in {clean_pre!r}")
                ref = ReferenceItem(citekey="rt11c1", title=payload, authors=["Doe, J."], year="2026")
                self.assertNotIn(raw_tok, ref.to_bibtex(), f"bibtex leaked {raw_tok}")

        tex_out = ManuscriptExporter.export_latex(
            "$$\\newhelp\\myh{@@input}$$\n\n\\luabytecodecall1\n\n\\luafunction1\n",
            latex_envelope={
                "preamble": (
                    "\\documentclass[12pt,a4paper]{report}\n"
                    "\\newhelp\\myi{immediate}\n"
                    "\\luadef\\pwn1\n"
                    "\\luaescapestring{abc}"
                )
            },
        )
        for forbidden in (
            r"\newhelp",
            r"\luafunction",
            r"\luabytecodecall",
            r"\luadef",
            r"\luaescapestring",
        ):
            self.assertNotIn(forbidden, tex_out)
        self.assertIn(r"\documentclass[12pt,a4paper]{report}", tex_out)

        for bad_spec in (
            r"l>{\newhelp\myh{@@input}}r",
            r"l>{\luafunction1}r",
            r"l>{\luabytecode1}r",
            r"l>{\luabytecodecall1}r",
            r"l>{\luadef\a1}r",
            r"l>{\luaescapestring{x}}r",
            r"l>{\begin{newhelp}}r",
        ):
            with self.subTest(col_spec=bad_spec):
                with self.assertRaises(ValueError):
                    TableExporter._sanitize_col_spec(bad_spec)


class TestRT11H1PdfTexRawPdfInjection(unittest.TestCase):
    """RT11-H1: Neutralize pdfTeX raw PDF JavaScript / OpenAction / annotation injection primitives."""

    def test_h1_all_18_pdftex_primitives_neutralized_everywhere(self) -> None:
        primitives = [
            "pdfannot",
            "pdfcatalog",
            "pdfstartlink",
            "pdfendlink",
            "pdfnames",
            "pdfliteral",
            "pdftrailer",
            "pdfximage",
            "pdfrefximage",
            "pdfxform",
            "pdfrefxform",
            "pdfinfo",
            "pdfpageattr",
            "pdfpagesattr",
            "pdfpageresources",
            "pdfoutline",
            "pdfdest",
            "pdfthread",
        ]
        for prim in primitives:
            payload = f"\\{prim}{{/OpenAction << /S /JavaScript /JS (app.alert(1)) >>}}"
            raw_tok = f"\\{prim}"
            with self.subTest(primitive=prim):
                self.assertNotIn(
                    raw_tok,
                    ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=False),
                )
                self.assertNotIn(
                    raw_tok,
                    ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=True),
                )
                ref = ReferenceItem(citekey="rt11h1", title=payload, authors=["Doe, J."], year="2026")
                self.assertNotIn(raw_tok, ref.to_bibtex())
                with self.assertRaises(ValueError):
                    TableExporter._sanitize_col_spec(f"l>{{\\{prim}{{x}}}}r")

        # Also verify \begin{<pdf*>} launcher and comment-split bypasses
        launcher_payloads = [
            (r"\begin{pdfcatalog}{/OpenAction << /S /JavaScript /JS (1) >>}\endgroup", r"\begin"),
            (r"\begin{pdfannot}{/Subtype /Link}\endgroup", r"\begin"),
            ("\\begin{pdf%\ncatalog}{x}\\endgroup", r"\begin"),
            ("\\begin{pdf%\rliteral}{x}\\endgroup", r"\begin"),
        ]
        for payload, raw_tok in launcher_payloads:
            with self.subTest(payload=repr(payload)):
                self.assertNotIn(
                    raw_tok,
                    ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=True),
                )
                ref = ReferenceItem(citekey="rt11h1b", title=payload, authors=["Doe, J."], year="2026")
                self.assertNotIn(raw_tok, ref.to_bibtex())


class TestRT11H2ClassOptionKeySetterAndTcblisting(unittest.TestCase):
    """RT11-H2: Block global \\documentclass options, key-setter smuggling, and tcblisting* envs."""

    def test_h2_dangerous_documentclass_key_setters_and_tcblisting_neutralized(self) -> None:
        payloads = [
            # Global \documentclass option & target smuggling
            (r"\documentclass[minted]{article}", r"\documentclass"),
            (r"\documentclass[12pt,all]{report}", r"\documentclass"),
            (r"\documentclass[a4paper,shell]{article}", r"\documentclass"),
            (r"\documentclass[shell-escape]{article}", r"\documentclass"),
            (r"\documentclass[external]{article}", r"\documentclass"),
            (r"\documentclass[write18]{article}", r"\documentclass"),
            (r"\documentclass[{all}]{article}", r"\documentclass"),
            ("\\documentclass[min%\nted]{article}", r"\documentclass"),
            ("\\documentclass[{]},ex%\rternal]{report}", r"\documentclass"),
            (r"\documentclass{minted}", r"\documentclass"),
            (r"\documentclass{../../evil}", r"\documentclass"),
            # \pgfkeys key-setter smuggling
            (r"\pgfkeys{/tikz/external/system call={id}}", r"\pgfkeys"),
            (r"\pgfkeys{/tikz/external/mode=list and make}", r"\pgfkeys"),
            (r"\pgfkeys{/tcb/listing file=pwn.sh}", r"\pgfkeys"),
            (r"\pgfkeys{/tcb/minted language=python}", r"\pgfkeys"),
            (r"\pgfkeys{/tikz/shell escape}", r"\pgfkeys"),
            ("\\pgfkeys{/tikz/sys%\ntem call={id}}", r"\pgfkeys"),
            # \pgfqkeys two-argument key-setter smuggling
            (r"\pgfqkeys{/tikz}{external/mode=list and make}", r"\pgfqkeys"),
            (r"\pgfqkeys{/tikz/external}{mode=list and make}", r"\pgfqkeys"),
            (r"\pgfqkeys{/tikz}{system call={id}}", r"\pgfqkeys"),
            (r"\pgfqkeys{/tcb}{listing file=pwn.sh}", r"\pgfqkeys"),
            (r"\pgfqkeys{/tcb}{minted options={escapeinside=||}}", r"\pgfqkeys"),
            (r"\pgfqkeys{/tcb}{shell}", r"\pgfqkeys"),
            ("\\pgfqkeys{/tcb}{lis%\rting file=pwn.sh}", r"\pgfqkeys"),
            # \tcbset key-setter smuggling
            (r"\tcbset{listing file=pwn.sh}", r"\tcbset"),
            (r"\tcbset{minted language=python}", r"\tcbset"),
            (r"\tcbset{external}", r"\tcbset"),
            (r"\tcbset{system call={id}}", r"\tcbset"),
            (r"\tcbset{shell escape}", r"\tcbset"),
            ("\\tcbset{min%\nted language=python}", r"\tcbset"),
            # tcblisting / tcblisting* environments + comment splits
            (r"\begin{tcblisting}{listing file=pwn.sh}id\end{tcblisting}", r"\begin"),
            (r"\begin{tcblisting*}{listing file=pwn.sh}id\end{tcblisting*}", r"\begin"),
            ("\\begin{tcb%\nlisting}{x}id\\end{tcblisting}", r"\begin"),
            ("\\begin{tcb%\rlisting*}{x}id\\end{tcblisting*}", r"\begin"),
            (r"\end{tcblisting}", r"\end"),
            (r"\end{tcblisting*}", r"\end"),
            # \begin{<key-setter>} launchers
            (r"\begin{pgfkeys}{/tikz/external}\endgroup", r"\begin"),
            (r"\begin{pgfqkeys}{/tikz}{external}\endgroup", r"\begin"),
            (r"\begin{tcbset}{listing file=pwn.sh}\endgroup", r"\begin"),
        ]

        for payload, raw_tok in payloads:
            with self.subTest(payload=repr(payload)):
                clean_body = ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=False)
                self.assertNotIn(raw_tok, clean_body, f"body leaked {raw_tok} in {clean_body!r}")
                clean_pre = ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=True)
                self.assertNotIn(raw_tok, clean_pre, f"preamble leaked {raw_tok} in {clean_pre!r}")
                ref = ReferenceItem(citekey="rt11h2", title=payload, authors=["Doe, J."], year="2026")
                self.assertNotIn(raw_tok, ref.to_bibtex(), f"bibtex leaked {raw_tok}")

        for bad_spec in (
            r"l>{\documentclass[minted]{article}}r",
            r"l>{\pgfkeys{/tikz/external}}r",
            r"l>{\pgfqkeys{/tikz}{system call={id}}}r",
            r"l>{\tcbset{listing file=pwn.sh}}r",
            r"l>{\begin{tcblisting}{x}}r",
            r"l>{\begin{tcblisting*}{x}}r",
        ):
            with self.subTest(col_spec=bad_spec):
                with self.assertRaises(ValueError):
                    TableExporter._sanitize_col_spec(bad_spec)

    def test_h2_benign_documentclass_and_key_setters_preserved_100_percent(self) -> None:
        benign_snippets = [
            r"\documentclass[12pt,a4paper]{report}",
            r"\documentclass[11pt,twoside,final]{article}",
            r"\documentclass{book}",
            r"\pgfkeys{/my/style/.style={color=blue}}",
            r"\pgfqkeys{/my}{width=5cm, height=3cm}",
            r"\tcbset{colback=blue!5, colframe=blue!75!black, breakable}",
        ]
        for snippet in benign_snippets:
            with self.subTest(snippet=snippet):
                self.assertEqual(
                    ManuscriptExporter._neutralize_dangerous_latex(snippet, allow_safe_usepackage=True),
                    snippet,
                )
                self.assertEqual(
                    ManuscriptExporter._neutralize_dangerous_latex(snippet, allow_safe_usepackage=False),
                    snippet,
                )
                ref = ReferenceItem(citekey="rt11h2ok", title=snippet, authors=["Doe, J."], year="2026")
                self.assertIn(snippet, ref.to_bibtex())


class TestRT11C2SqlBindParamBlindspotAndUnconditionalCaps(unittest.TestCase):
    """RT11-C2: Broaden _SQL_BIND_PARAM_RE (:1, @1, $1, :é, $a::b), hard len(params)<=64, unconditional byte caps."""

    def test_c2_bind_param_regex_matches_all_sqlite_syntaxes(self) -> None:
        sql = "SELECT ?, ?12, :1, @1, $1, :é, $a::b, $arr(idx), :1a, :1::2"
        found = [m.group(0) for m in _SQL_BIND_PARAM_RE.finditer(sql)]
        self.assertEqual(
            found,
            ["?", "?12", ":1", "@1", "$1", ":é", "$a::b", "$arr(idx)", ":1a", ":1::2"],
        )

    def test_c2_all_reproducers_fail_fast_low_rss_and_zero_spill(self) -> None:
        t500 = TabularDataset("t500", ["id", "grp"], [[i, f"g{i % 10}"] for i in range(1, 501)])

        p_200kb = "x" * 200_000
        p_100kb = "y" * 100_000
        p_70kb = "z" * 70_000
        p_10kb = "k" * 10_000
        p_4kb = "m" * 4_096

        sql_200_colon = "SELECT " + ", ".join(f":{i}" for i in range(1, 201))
        sql_200_len_sum = "SELECT " + " + ".join(f"length(:{i})" for i in range(1, 201))
        sql_64_colon = "SELECT " + ", ".join(f":{i}" for i in range(1, 65))
        sql_64_at = "SELECT " + ", ".join(f"@{i}" for i in range(1, 65))
        sql_64_dollar = "SELECT " + ", ".join(f"${i}" for i in range(1, 65))
        sql_64_unicode = "SELECT " + ", ".join(f":é{i}" for i in range(1, 65))
        sql_64_tcl = "SELECT " + ", ".join(f"$a::{i}" for i in range(1, 65))
        sql_30_same_colon1 = "SELECT " + ", ".join([":1"] * 30)

        cols_60 = ", ".join(f":{i}" for i in range(1, 61))
        blanks_60 = ", ".join(["''"] * 60)
        xs_60 = ", ".join(["'x'"] * 60)

        cases = [
            # 200x :1..:200 (list & dict, both multi-projection and single-projection sum)
            ("200x_colon_list", sql_200_colon, [p_4kb] * 200),
            ("200x_colon_dict", sql_200_colon, {str(i): p_4kb for i in range(1, 201)}),
            ("200x_len_sum_dict", sql_200_len_sum, {str(i): p_4kb for i in range(1, 201)}),
            # 64x :1..:64 / @1..@64 / $1..$64 / :é1..:é64 / $a::1..$a::64 exceeding 4 MiB
            ("64x_colon_list_12mb", sql_64_colon, [p_200kb] * 64),
            ("64x_colon_dict_12mb", sql_64_colon, {str(i): p_200kb for i in range(1, 65)}),
            ("64x_colon_list_4_48mb", sql_64_colon, [p_70kb] * 64),
            ("64x_at_list_12mb", sql_64_at, [p_200kb] * 64),
            ("64x_dollar_list_12mb", sql_64_dollar, [p_200kb] * 64),
            ("64x_unicode_dict_12mb", sql_64_unicode, {f"é{i}": p_200kb for i in range(1, 65)}),
            ("64x_tcl_dict_12mb", sql_64_tcl, {f"a::{i}": p_200kb for i in range(1, 65)}),
            # Repeated single named param in sequence mode (30 * 100 KB = 3 MiB > 2 MiB per-param cap)
            ("30x_repeated_colon1_list", sql_30_same_colon1, [p_100kb]),
            # Unconditional caps with 0 bind-param regex matches in SQL
            ("zero_match_len_65_list", "SELECT 1", [1] * 65),
            ("zero_match_len_65_dict", "SELECT 1", {f"k{i}": 1 for i in range(65)}),
            ("zero_match_sum_6mb_list", "SELECT 1", [p_200kb] * 30),
            ("zero_match_sum_6mb_dict", "SELECT 1", {f"k{i}": p_200kb for i in range(30)}),
            ("zero_match_table_100kb_list", "SELECT id FROM t500 LIMIT 5", [p_10kb] * 10),
            ("zero_match_table_100kb_dict", "SELECT id FROM t500 LIMIT 5", {f"k{i}": p_10kb for i in range(10)}),
            # 60x :1..:60 on t500 UNION / IN (SELECT ...)
            (
                "60x_t500_union_list",
                f"SELECT id, {cols_60} FROM t500 UNION SELECT -1, {blanks_60} LIMIT 5",
                [p_4kb] * 60,
            ),
            (
                "60x_t500_union_dict",
                f"SELECT id, {cols_60} FROM t500 UNION SELECT -1, {blanks_60} LIMIT 5",
                {str(i): p_4kb for i in range(1, 61)},
            ),
            (
                "60x_t500_in_select_list",
                f"SELECT 1 WHERE ({xs_60}, -1) IN (SELECT {cols_60}, id FROM t500)",
                [p_4kb] * 60,
            ),
            (
                "60x_t500_in_select_dict",
                f"SELECT 1 WHERE ({xs_60}, -1) IN (SELECT {cols_60}, id FROM t500)",
                {str(i): p_4kb for i in range(1, 61)},
            ),
        ]

        with tempfile.TemporaryDirectory(prefix="mw_rt11_c2_spill_") as spill_dir:
            prev_tmp = os.environ.get("SQLITE_TMPDIR")
            os.environ["SQLITE_TMPDIR"] = spill_dir
            try:
                with OfflineSqlEngine(read_only=True, timeout_sec=1.0) as eng:
                    eng.register_dataset("t500", t500)
                    rss_before = _current_rss_mib()
                    for label, sql, params in cases:
                        with self.subTest(case=label):
                            t0 = time.perf_counter()
                            res = eng.execute_query(sql, timeout_sec=1.0, params=params)
                            elapsed_ms = (time.perf_counter() - t0) * 1000.0
                            self.assertFalse(res["ok"], f"{label} unexpectedly succeeded: {res}")
                            self.assertTrue(res["error"])
                            self.assertLess(elapsed_ms, 500.0, f"{label} took {elapsed_ms:.1f} ms (budget <500 ms)")
                    rss_delta = _current_rss_mib() - rss_before
                    self.assertLess(rss_delta, 10.0, f"RT11-C2 RSS grew by {rss_delta:.2f} MiB (budget <10 MiB)")
                    self.assertEqual(os.listdir(spill_dir), [], "Unexpected SQLite temp spill files created!")
            finally:
                if prev_tmp is None:
                    os.environ.pop("SQLITE_TMPDIR", None)
                else:
                    os.environ["SQLITE_TMPDIR"] = prev_tmp

    def test_c2_legitimate_named_unicode_and_quoted_ident_queries_pass(self) -> None:
        ds = TabularDataset("loci", ["chr1:100-200", "gene"], [["DEL", "BRCA1"], ["DUP", "TP53"]])
        with OfflineSqlEngine(read_only=True, timeout_sec=1.0) as eng:
            eng.register_dataset("loci", ds)
            r1 = eng.execute_query("SELECT :1, @1, $1", params=["a", "b", "c"])
            self.assertTrue(r1["ok"], r1["error"])
            self.assertEqual(r1["rows"], [["a", "b", "c"]])

            r2 = eng.execute_query("SELECT :é, $a::b", params={"é": "ok1", "a::b": "ok2"})
            self.assertTrue(r2["ok"], r2["error"])
            self.assertEqual(r2["rows"], [["ok1", "ok2"]])

            r3 = eng.execute_query('SELECT "chr1:100-200", gene FROM loci WHERE gene = :1', params={"1": "BRCA1"})
            self.assertTrue(r3["ok"], r3["error"])
            self.assertEqual(r3["rows"], [["DEL", "BRCA1"]])


class TestRT11C3RecursiveCteUnionAndVmTickCap(unittest.TestCase):
    """RT11-C3: Kill zero-UDF WITH RECURSIVE ... UNION / GROUP BY disk-spill bombs via 256 B cap & VM tick cap."""

    def test_c3_vm_tick_cap_within_spec(self) -> None:
        self.assertLessEqual(_MAX_SQLITE_RECURSIVE_VM_TICKS, 5_000)

    def test_c3_all_recursive_disk_spill_reproducers_fail_fast_zero_spill(self) -> None:
        gb_15 = ", ".join(f":{i}" for i in range(1, 16))
        cases = [
            # RT11-C2/C3 reproducer: WITH RECURSIVE r(20000) GROUP BY n, :1..:15 (4 KB, 32 B, and 16 B)
            (
                "rec_r20000_groupby_15x_4kb",
                f"WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r WHERE n < 20000) "
                f"SELECT n FROM r GROUP BY n, {gb_15} LIMIT 5",
                ["a" * 4_096] * 15,
            ),
            (
                "rec_r20000_groupby_15x_4kb_dict",
                f"WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r WHERE n < 20000) "
                f"SELECT n FROM r GROUP BY n, {gb_15} LIMIT 5",
                {str(i): "a" * 4_096 for i in range(1, 16)},
            ),
            (
                "rec_r20000_groupby_15x_32b_over_256b",
                f"WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r WHERE n < 20000) "
                f"SELECT n FROM r GROUP BY n, {gb_15} LIMIT 5",
                ["a" * 32] * 15,
            ),
            (
                "rec_r20000_groupby_15x_16b_vm_tick_cap",
                f"WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r WHERE n < 20000) "
                f"SELECT n FROM r GROUP BY n, {gb_15} LIMIT 5",
                ["a" * 16] * 15,
            ),
            # RT11-C3 reproducer: WITH RECURSIVE ... UNION (distinct) with 64 KB, 4 KB, 512 B, and 256 B ?1
            (
                "rec_union_distinct_64kb_param",
                "WITH RECURSIVE r(n, s) AS (SELECT 1, ?1 UNION SELECT n+1, s FROM r WHERE n < 50000) "
                "SELECT count(*) FROM r",
                ["a" * 65_536],
            ),
            (
                "rec_union_distinct_4kb_param",
                "WITH RECURSIVE r(n, s) AS (SELECT 1, ?1 UNION SELECT n+1, s FROM r WHERE n < 50000) "
                "SELECT count(*) FROM r",
                ["a" * 4_096],
            ),
            (
                "rec_union_distinct_512b_param",
                "WITH RECURSIVE r(n, s) AS (SELECT 1, ?1 UNION SELECT n+1, s FROM r WHERE n < 50000) "
                "SELECT count(*) FROM r",
                ["a" * 512],
            ),
            (
                "rec_union_distinct_256b_vm_tick_cap",
                "WITH RECURSIVE r(n, s) AS (SELECT 1, ?1 UNION SELECT n+1, s FROM r WHERE n < 100000) "
                "SELECT count(*) FROM r",
                ["a" * 256],
            ),
            # Inline string literal & omitted-RECURSIVE-keyword variants
            (
                "rec_union_distinct_inline_1kb_lit",
                f"WITH RECURSIVE r(n, s) AS (SELECT 1, '{'a' * 1024}' UNION SELECT n+1, s FROM r WHERE n < 50000) "
                "SELECT count(*) FROM r",
                None,
            ),
            (
                "self_ref_without_recursive_kw_union_4kb",
                "WITH r(n, s) AS (SELECT 1, ?1 UNION SELECT n+1, s FROM r WHERE n < 50000) "
                "SELECT count(*) FROM r",
                ["a" * 4_096],
            ),
            (
                "self_ref_without_recursive_kw_union_256b_tick_cap",
                "WITH r(n, s) AS (SELECT 1, ?1 UNION SELECT n+1, s FROM r WHERE n < 100000) "
                "SELECT count(*) FROM r",
                ["a" * 256],
            ),
        ]

        with tempfile.TemporaryDirectory(prefix="mw_rt11_c3_spill_") as spill_dir:
            prev_tmp = os.environ.get("SQLITE_TMPDIR")
            os.environ["SQLITE_TMPDIR"] = spill_dir
            try:
                with OfflineSqlEngine(read_only=True, timeout_sec=1.0) as eng:
                    rss_before = _current_rss_mib()
                    for label, sql, params in cases:
                        with self.subTest(case=label):
                            t0 = time.perf_counter()
                            res = eng.execute_query(sql, timeout_sec=1.0, params=params)
                            elapsed_ms = (time.perf_counter() - t0) * 1000.0
                            self.assertFalse(res["ok"], f"{label} unexpectedly succeeded: {res}")
                            self.assertTrue(res["error"])
                            self.assertLess(elapsed_ms, 500.0, f"{label} took {elapsed_ms:.1f} ms (budget <500 ms)")
                    rss_delta = _current_rss_mib() - rss_before
                    self.assertLess(rss_delta, 10.0, f"RT11-C3 RSS grew by {rss_delta:.2f} MiB (budget <10 MiB)")
                    self.assertEqual(os.listdir(spill_dir), [], "Unexpected SQLite temp spill files created!")
            finally:
                if prev_tmp is None:
                    os.environ.pop("SQLITE_TMPDIR", None)
                else:
                    os.environ["SQLITE_TMPDIR"] = prev_tmp

    def test_c3_legitimate_small_recursive_ctes_pass_100_percent(self) -> None:
        nodes = TabularDataset(
            "nodes",
            ["id", "parent_id", "name"],
            [
                [1, None, "root"],
                [2, 1, "chr17"],
                [3, 2, "BRCA1"],
                [4, 2, "TP53"],
            ],
        )
        with OfflineSqlEngine(read_only=True, timeout_sec=1.0) as eng:
            eng.register_dataset("nodes", nodes)

            # Small counter n < 50 with UNION ALL
            r_cnt = eng.execute_query(
                "WITH RECURSIVE cnt(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM cnt WHERE n < 50) "
                "SELECT COUNT(*), MIN(n), MAX(n) FROM cnt"
            )
            self.assertTrue(r_cnt["ok"], r_cnt["error"])
            self.assertEqual(r_cnt["rows"], [[50, 1, 50]])

            # Small counter n < 50 with UNION (distinct) and small label param
            r_union = eng.execute_query(
                "WITH RECURSIVE cnt(n, lbl) AS (SELECT 1, ?1 UNION SELECT n + 1, ?1 FROM cnt WHERE n < 50) "
                "SELECT COUNT(*), MAX(n) FROM cnt",
                params=["step"],
            )
            self.assertTrue(r_union["ok"], r_union["error"])
            self.assertEqual(r_union["rows"], [[50, 50]])

            # Hierarchical tree path traversal
            r_tree = eng.execute_query(
                "WITH RECURSIVE tree(id, path) AS ("
                "  SELECT id, name FROM nodes WHERE parent_id IS NULL "
                "  UNION ALL "
                "  SELECT n.id, t.path || '/' || n.name FROM nodes n JOIN tree t ON n.parent_id = t.id"
                ") SELECT path FROM tree ORDER BY id"
            )
            self.assertTrue(r_tree["ok"], r_tree["error"])
            self.assertEqual(
                r_tree["rows"],
                [["root"], ["root/chr17"], ["root/chr17/BRCA1"], ["root/chr17/TP53"]],
            )


if __name__ == "__main__":
    unittest.main()
