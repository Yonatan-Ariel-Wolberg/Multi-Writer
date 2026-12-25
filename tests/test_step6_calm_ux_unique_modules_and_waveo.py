"""
Step 6 Regression Suite — Calm Academic Focus Mode, 32 Unique Module Names,
Grouped CLI --help/--help-all & Wave O Empirical Fixes
===========================================================================
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.core.module_registry import (
    MULTI_WRITER_MODULES,
    MULTI_WRITER_MODULE_NAMES,
)
from multi_writer.ui.focus_presets import (
    DEFAULT_FOCUS_PRESET_ID,
    FOCUS_PRESETS,
    normalize_focus_preset_id,
)
from multiwriter.cli import (
    _stage_latex_thesis_source,
    format_cli_help_summary,
    main as cli_main,
)


@contextlib.contextmanager
def _unprivileged_cli_ctx():
    """On elevated Windows CI runners (runneradmin), simulate an unprivileged Windows
    user strictly for in-process functional subcommand tests without weakening production
    `enforce_rootless_unprivileged()`.
    """
    if os.name == "nt":
        from multi_writer.core import doctor as _doctor_mod

        if _doctor_mod._is_windows_admin_default():
            with mock.patch.object(_doctor_mod, "_is_windows_admin_default", return_value=False):
                yield
            return
    yield


HEY_HO_37_MODULE_NAMES = frozenset({
    "MarkWeave",
    "Folio Canvas",
    "Typeset Studio",
    "QuillBinder",
    "SlideCraft",
    "PressForge",
    "SceneScript",
    "FormCast",
    "ArcBoard",
    "FractalPlan",
    "CastBook",
    "ProsePulse",
    "GridCalc",
    "LabBench",
    "QueryForge",
    "DataLoom",
    "StatLens",
    "VectorPlot",
    "FlowSketch",
    "TabulaPress",
    "MetricBoard",
    "CiteVault",
    "PageLens",
    "LexiGuard",
    "LocalMuse",
    "Atlas Explorer",
    "RelaySync",
    "ChronoDiff",
    "CipherGate",
    "SafeLedger",
    "ShieldScan",
    "RigCheck",
    "NexusGraph",
    "MemoDeck",
    "PolyMorph",
    "ProofSeal",
    "TrackBoard",
})

DISALLOWED_COMPETITOR_MODULE_NAMES = frozenset({
    "Plottr",
    "KNIME",
    "Scrivener",
    "Zotero",
    "Mendeley",
    "Overleaf",
    "CareKit",
    "OmniSync",
    "StyleGuard",
    "InkFlow",
})


class TestUniqueModuleNamesAndCalmUx(unittest.TestCase):
    """Guarantees 32 unique Multi-Writer module names with 0% hey-ho overlap & calm defaults."""

    def test_32_unique_module_names_zero_overlap_with_hey_ho(self) -> None:
        self.assertEqual(len(MULTI_WRITER_MODULES), 32)
        self.assertEqual(len(set(MULTI_WRITER_MODULE_NAMES)), 32)
        mw_set = set(MULTI_WRITER_MODULE_NAMES)
        self.assertEqual(mw_set & HEY_HO_37_MODULE_NAMES, set())
        self.assertEqual(mw_set & DISALLOWED_COMPETITOR_MODULE_NAMES, set())

    def test_calm_academic_focus_default_and_aliases(self) -> None:
        self.assertEqual(DEFAULT_FOCUS_PRESET_ID, "academic_focus")
        acad = FOCUS_PRESETS["academic_focus"]
        self.assertEqual(len(acad.visible_tabs), 4)
        self.assertEqual(
            set(acad.visible_tabs),
            {"Markdown", "LaTeX", "Data Studio", "References"},
        )
        zen = FOCUS_PRESETS["zen_writer"]
        self.assertEqual(len(zen.visible_tabs), 1)
        self.assertEqual(normalize_focus_preset_id("academic"), "academic_focus")
        self.assertEqual(normalize_focus_preset_id("zen"), "zen_writer")
        self.assertEqual(normalize_focus_preset_id("fiction-script"), "novel_scrivener")

    def test_web_studio_has_academic_focus_default_and_tools_drawer(self) -> None:
        html = (REPO_ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        for token in (
            'id="focus-preset-academic_focus"',
            'id="focus-preset-zen_writer"',
            'id="btn-mw-tools-drawer"',
            'id="mw-tools-drawer-popover"',
            'let savedPreset = "academic_focus";',
            "VellumMark",
            "TeXAtelier",
            "CodexPage",
            "BiblioDesk",
            "ScribeMind",
        ):
            self.assertIn(token, html, f"Missing expected Step 6 token in Web Studio: {token!r}")

    def test_main_window_line_count_preserved(self) -> None:
        lines = (REPO_ROOT / "multi_writer" / "ui" / "main_window.py").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 4250)


class TestCalmCliHelpAndWaveOFixes(unittest.TestCase):
    """Tests grouped --help/--help-all, scalar SQL printf, SmartArt/Mermaid --pdf, and thesis --texmf-dir."""

    def test_cli_help_summary_vs_help_all(self) -> None:
        summary = format_cli_help_summary()
        self.assertIn("CORE DAILY COMMANDS", summary)
        for cmd in ("multiwriter thesis", "multiwriter dual", "multiwriter table", "multiwriter chart", "multiwriter audit", "multiwriter doctor"):
            self.assertIn(cmd, summary)
        self.assertIn("--help-all", summary)
        self.assertLessEqual(len(summary.splitlines()), 30)

        buf_short = io.StringIO()
        with redirect_stdout(buf_short):
            rc_short = cli_main(["--help"])
        self.assertEqual(rc_short, 0)
        self.assertIn("CORE DAILY COMMANDS", buf_short.getvalue())

        buf_all = io.StringIO()
        with redirect_stdout(buf_all):
            rc_all = cli_main(["--help-all"])
        self.assertEqual(rc_all, 0)
        full_help = buf_all.getvalue()
        for sub in ("thesis", "smartart", "mermaid", "sql", "vector-scale", "doctor"):
            self.assertIn(sub, full_help)

    def test_sql_allows_bounded_scalar_printf_and_blocks_padding_bombs(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mw_sql_printf_") as td:
            db_path = os.path.join(td, "bench.sqlite")
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE grid (id INT, tp INT, fp INT, recall REAL, prec REAL)")
            conn.execute("INSERT INTO grid VALUES (1, 100, 20, 0.873812, 0.833333)")
            conn.execute("INSERT INTO grid VALUES (2, 0, 0, 0.0, 0.0)")
            conn.commit()
            conn.close()

            buf = io.StringIO()
            with _unprivileged_cli_ctx(), redirect_stdout(buf):
                rc_ok = cli_main([
                    "sql",
                    db_path,
                    "-q",
                    "SELECT id, tp, fp, printf('%.4f', recall) AS r, "
                    "CASE WHEN (tp+fp)=0 THEN 'n/a' ELSE printf('%.4f', prec) END AS p "
                    "FROM grid ORDER BY id",
                    "--json",
                ])
            self.assertEqual(rc_ok, 0)
            data = json.loads(buf.getvalue())
            self.assertTrue(data["ok"])
            self.assertEqual(data["rows"][0][3], "0.8738")
            self.assertEqual(data["rows"][0][4], "0.8333")
            self.assertEqual(data["rows"][1][4], "n/a")

            buf_bad = io.StringIO()
            with _unprivileged_cli_ctx(), redirect_stdout(buf_bad):
                rc_bad = cli_main([
                    "sql",
                    db_path,
                    "-q",
                    "SELECT printf('%10000000s', 'A') || printf('%10000000s', 'A')",
                    "--json",
                ])
            self.assertNotEqual(rc_bad, 0)

    def test_smartart_and_mermaid_emit_zero_type3_vector_pdfs(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mw_vec_pdf_") as td:
            sa_svg = os.path.join(td, "sa.svg")
            sa_pdf = os.path.join(td, "sa.pdf")
            buf1 = io.StringIO()
            with _unprivileged_cli_ctx(), redirect_stdout(buf1):
                rc1 = cli_main([
                    "smartart",
                    "--layout",
                    "chevron_process",
                    "--items",
                    "Ingest",
                    "QC",
                    "Consensus",
                    "Clinical",
                    "-o",
                    sa_svg,
                    "--pdf",
                    sa_pdf,
                    "--json",
                ])
            self.assertEqual(rc1, 0)
            self.assertTrue(os.path.isfile(sa_pdf))
            sa_bytes = pathlib.Path(sa_pdf).read_bytes()
            self.assertTrue(sa_bytes.startswith(b"%PDF-"))
            self.assertNotIn(b"/Subtype /Type3", sa_bytes)

            # Also verify pure-Python zero-Type-3 native vector fallback directly
            from multiwriter.docx_engine.svg_vector import _render_svg_to_native_vector_pdf

            native_pdf = os.path.join(td, "sa_native.pdf")
            self.assertTrue(_render_svg_to_native_vector_pdf(pathlib.Path(sa_svg).read_bytes(), native_pdf))
            nat_bytes = pathlib.Path(native_pdf).read_bytes()
            self.assertTrue(nat_bytes.startswith(b"%PDF-1.4"))
            self.assertNotIn(b"/Subtype /Type3", nat_bytes)

            mm_svg = os.path.join(td, "mm.svg")
            mm_pdf = os.path.join(td, "mm.pdf")
            buf2 = io.StringIO()
            with _unprivileged_cli_ctx(), redirect_stdout(buf2):
                rc2 = cli_main([
                    "mermaid",
                    "--code",
                    "flowchart LR\nA[CRAM] --> B[CNV]\nB --> C[ACMG]",
                    "-o",
                    mm_svg,
                    "--pdf",
                    mm_pdf,
                    "--json",
                ])
            self.assertEqual(rc2, 0)
            self.assertTrue(os.path.isfile(mm_pdf))
            mm_bytes = pathlib.Path(mm_pdf).read_bytes()
            self.assertTrue(mm_bytes.startswith(b"%PDF-"))
            self.assertNotIn(b"/Subtype /Type3", mm_bytes)

    def test_thesis_staging_supports_texmf_dir_images_overlay_and_multifile_tex(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mw_stage_texmf_") as td:
            src_dir = os.path.join(td, "src_thesis")
            os.makedirs(os.path.join(src_dir, "chapters"))
            main_tex = os.path.join(src_dir, "main.tex")
            pathlib.Path(main_tex).write_text(
                "\\documentclass{report}\n\\begin{document}\n\\input{chapters/ch1}\n\\end{document}\n",
                encoding="utf-8",
            )
            pathlib.Path(os.path.join(src_dir, "chapters", "ch1.tex")).write_text(
                "\\chapter{Intro}\nHello.\n", encoding="utf-8"
            )
            figs_dir = os.path.join(td, "figs")
            os.makedirs(figs_dir)
            pathlib.Path(os.path.join(figs_dir, "wits-logo.png")).write_bytes(b"\x89PNG\r\n\x1a\n")
            texmf_dir = os.path.join(td, "local_texmf")
            os.makedirs(texmf_dir)
            pathlib.Path(os.path.join(texmf_dir, "custom.sty")).write_text("% sty\n", encoding="utf-8")

            stage_dir = os.path.join(td, "stage")
            os.makedirs(stage_dir)
            staged = _stage_latex_thesis_source(
                main_tex,
                "latex_file",
                stage_dir,
                figures_dir=figs_dir,
                texmf_dir=texmf_dir,
            )
            self.assertTrue(os.path.isdir(staged))
            self.assertTrue(os.path.isfile(os.path.join(staged, "chapters", "ch1.tex")))
            self.assertTrue(os.path.isfile(os.path.join(staged, "images", "wits-logo.png")))
            self.assertTrue(os.path.isfile(os.path.join(staged, ".texmf", "custom.sty")))


if __name__ == "__main__":
    unittest.main()
