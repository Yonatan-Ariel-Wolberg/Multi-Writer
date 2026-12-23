"""
Wave 4 Tests — Multi-Turn Offline AI Copilot, Live Outline Navigator, Project Health Check & Release Polish.

Verifies:
1. Multi-turn Offline AI history formatting, bounded turn retention, 1-click
   "Insert to Editor" signal wiring into `MultiWriterApp` (with 5-way sync),
   and "Clear History" reset.
2. Live intra-document Markdown & LaTeX heading extraction (`extract_document_headings`)
   ignoring fenced code blocks, `%` comments, and `verbatim` environments,
   plus `DocumentOutlinePanel` 3-theme styling, jump signal, and Command Palette
   heading indexing.
3. Read-only `run_project_health_check()` & `format_health_report_markdown()` across
   healthy projects, missing backing files, orphaned `.txt` files, unresolved
   `[[Wikilinks]]`, and missing BibTeX keys, plus `MultiWriterApp.show_project_health_check()`.
4. Clean rootless `tex_bundle` removal across `installer/setup.iss`, `uninstall.ps1`,
   `docs/uninstall.ps1`, `uninstall.sh`, `docs/uninstall.sh`, `CHANGELOG.md`, and
   `build-release.yml` lockfile verification gate.
"""

import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.qt_test_helpers import cleanup_mainwindow, ensure_qapplication


def _read(rel_path: str) -> str:
    return (REPO_ROOT / rel_path).read_text(encoding="utf-8")


class TestWave4MultiTurnAICopilot(unittest.TestCase):
    """Tests multi-turn Offline AI conversation memory and 1-click Insert-to-Editor."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_format_chat_history_bounds_turns_and_chars(self):
        from multi_writer.ai.offline_ai import OfflineAIEngine

        history = [
            {"role": "user", "content": f"Question {i}: " + ("word " * 60)}
            for i in range(10)
        ]
        formatted = OfflineAIEngine._format_chat_history(history, max_turns=3, max_chars=900)
        self.assertTrue(len(formatted) <= 950)
        self.assertIn("Question 9", formatted)
        self.assertNotIn("Question 0", formatted)

    def test_assistant_dock_history_and_insert_to_active_editor_sync(self):
        from multi_writer.ui.main_window import MultiWriterApp

        with tempfile.TemporaryDirectory(prefix="mw_w4_ai_") as tmp_dir:
            win = MultiWriterApp(project_path=tmp_dir)
            try:
                dock = win.assistant_dock
                dock._pending_user_prompt = "Tighten the opening paragraph."
                dock._on_finished(
                    "**🟢 Offline AI (smollm2:1.7b • Air-Gapped • 2 CPU cores • Eco CPU-Only • Entire Project)**\n\n"
                    "Tightened opening prose with stronger active verbs.\n\n"
                    "---\n**Grounded Sources (BM25 RAG):** `Chapter 1`"
                )
                self.assertEqual(dock.last_assistant_response, "Tightened opening prose with stronger active verbs.")
                self.assertEqual(len(dock.conversation_history), 2)
                self.assertTrue(dock.btn_insert_ai.isEnabled())

                # Trigger 1-click Insert to Editor and verify text lands in active editor
                dock._on_insert_ai_clicked()
                self.assertIn("Tightened opening prose with stronger active verbs.", win.editor_tab.get_text())

                # Clear history resets state cleanly
                dock.clear_conversation_history()
                self.assertEqual(dock.conversation_history, [])
                self.assertEqual(dock.last_assistant_response, "")
                self.assertFalse(dock.btn_insert_ai.isEnabled())
            finally:
                cleanup_mainwindow(win)


class TestWave4DocumentOutlineNavigator(unittest.TestCase):
    """Tests Markdown & LaTeX heading extraction, Outline Panel theming, and Command Palette integration."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_extract_document_headings_markdown_and_latex_ignores_code_and_comments(self):
        from multi_writer.ui.document_outline import extract_document_headings

        sample = (
            "# Chapter 1: Introduction\n"
            "Regular body text.\n"
            "```python\n"
            "# Not a heading inside fenced code\n"
            "```\n"
            "## 1.1 Background\n"
            "% \\section{Commented Out Heading}\n"
            "\\begin{verbatim}\n"
            "\\chapter{Inside Verbatim}\n"
            "\\end{verbatim}\n"
            "\\chapter{Experimental \\textbf{Results}}\n"
            "\\section*[Short]{Statistical Calibration}\n"
            "\\subsection{Recall vs Precision}\n"
        )
        headings = extract_document_headings(sample)
        titles = [h["title"] for h in headings]
        self.assertEqual(
            titles,
            [
                "Chapter 1: Introduction",
                "1.1 Background",
                "Experimental Results",
                "Statistical Calibration",
                "Recall vs Precision",
            ],
        )
        self.assertEqual([h["line_no"] for h in headings], [1, 6, 11, 12, 13])
        self.assertEqual(headings[0]["kind"], "markdown")
        self.assertEqual(headings[2]["kind"], "latex")

    def test_outline_panel_live_sync_three_themes_and_command_palette_index(self):
        from multi_writer.ui.main_window import MultiWriterApp

        with tempfile.TemporaryDirectory(prefix="mw_w4_outline_") as tmp_dir:
            win = MultiWriterApp(project_path=tmp_dir)
            try:
                sample_tex = "\\chapter{Methods}\nIntro text.\n\\section{Consensus Merging}\nDetails.\n"
                win.sync_all_document_views(source="disk", text=sample_tex, doc_id=win.active_doc_id, force=True)
                headings = win.document_outline.headings()
                self.assertEqual([h["title"] for h in headings], ["Methods", "Consensus Merging"])

                # Verify 3-theme parity on outline panel
                for mode in ("light", "dark", "sepia"):
                    win.set_theme_mode(mode, persist=False)
                    self.assertEqual(win.document_outline._theme_mode, mode)

                # Verify headings appear in Command Palette
                entries = win.build_command_palette_entries()
                outline_labels = [e["label"] for e in entries if e["category"] == "Outline"]
                self.assertTrue(any("Consensus Merging" in lbl for lbl in outline_labels))
            finally:
                cleanup_mainwindow(win)


class TestWave4ProjectHealthAndReleasePolish(unittest.TestCase):
    """Tests read-only Project Health Check, tex_bundle uninstaller hygiene, CHANGELOG, and CI lock gate."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_project_health_check_detects_healthy_warnings_and_missing_files(self):
        from multi_writer.core.project import MultiWriterProject
        from multi_writer.core.project_health import format_health_report_markdown, run_project_health_check
        from multi_writer.references.manager import ReferenceManager

        with tempfile.TemporaryDirectory(prefix="mw_w4_health_") as tmp_dir:
            proj = MultiWriterProject(tmp_dir)
            proj.initialize_new("Health Audit Demo", template="academic")
            ref_mgr = ReferenceManager(os.path.join(tmp_dir, "references.bib"))

            # 1. Clean fresh project -> HEALTHY
            rep_clean = run_project_health_check(proj, ref_manager=ref_mgr, strict_airgap=True)
            self.assertEqual(rep_clean["status"], "HEALTHY")
            md = format_health_report_markdown(rep_clean)
            self.assertIn("HEALTHY", md)

            # 2. Introduce unresolved wikilink + missing citation + orphaned .md -> WARNINGS
            ch = proj.add_item("Results Chapter", "text")
            proj.save_text(ch.id, "See [[Missing Note]] and \\parencite{nonexistent2026}.")
            (pathlib.Path(proj.docs_dir) / "orphan_stray.md").write_text("stray", encoding="utf-8")

            rep_warn = run_project_health_check(proj, ref_manager=ref_mgr, strict_airgap=True)
            self.assertEqual(rep_warn["status"], "WARNINGS")
            self.assertIn("orphan_stray.md", rep_warn["metrics"]["orphaned_files"])
            self.assertIn("nonexistent2026", rep_warn["metrics"]["missing_citekeys"])
            self.assertTrue(len(rep_warn["metrics"]["unresolved_wikilinks"]) >= 1)

            # 3. Delete backing file -> ISSUES
            (pathlib.Path(proj.docs_dir) / f"{ch.id}.md").unlink()
            rep_err = run_project_health_check(proj, ref_manager=ref_mgr, strict_airgap=True)
            self.assertEqual(rep_err["status"], "ISSUES")
            self.assertTrue(len(rep_err["metrics"]["missing_files"]) >= 1)
            proj.release_lock()

    def test_mainwindow_health_command_and_tex_bundle_uninstaller_and_release_gate(self):
        from multi_writer.ui import main_window as main_window_mod
        from multi_writer.ui.main_window import MultiWriterApp

        with tempfile.TemporaryDirectory(prefix="mw_w4_mwhealth_") as tmp_dir:
            win = MultiWriterApp(project_path=tmp_dir)
            try:
                cmd_ids = {e["id"] for e in win.build_command_palette_entries()}
                self.assertIn("tool:health", cmd_ids)
                with mock.patch.object(main_window_mod.QMessageBox, "information"):
                    rep = win.show_project_health_check()
                self.assertIn(rep["status"], ("HEALTHY", "WARNINGS", "ISSUES"))
            finally:
                cleanup_mainwindow(win)

        # Verify clean tex_bundle deletion in all installers/uninstallers
        for rel in (
            "installer/setup.iss",
            "uninstall.ps1",
            "docs/uninstall.ps1",
            "uninstall.sh",
            "docs/uninstall.sh",
        ):
            self.assertIn("tex_bundle", _read(rel), f"{rel} must clean up rootless tex_bundle on uninstall")

        self.assertTrue((REPO_ROOT / "CHANGELOG.md").is_file())
        self.assertIn("python scripts/verify_lockfile.py", _read(".github/workflows/build-release.yml"))
        self.assertIn("tests/test_wave4_productivity_and_release.py", _read(".github/workflows/ci.yml"))


if __name__ == "__main__":
    unittest.main()
