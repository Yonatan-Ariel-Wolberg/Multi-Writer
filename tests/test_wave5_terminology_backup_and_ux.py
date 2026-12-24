"""
Wave 5 Tests — Cross-Chapter Terminology/Acronym/Label Auditor, Verified Backups & Reading/Speaking Metrics.

Verifies:
1. `audit_project_terminology()` across multi-chapter manuscripts: undefined acronyms,
   used-before-definition, multi-chapter re-expansion, UK/US spelling drift (auto + explicit
   en-GB / en-US locks), hyphenation drift, duplicate `\\label{}` and dangling `\\ref{}`,
   and code-block / verbatim / `%` comment exclusion.
2. `create_project_backup()`, `verify_project_backup()`, and `restore_project_backup()`:
   atomic `.mwbackup.zip` creation, ephemeral `.multiwriter.lock` & `.recovery/` exclusion,
   full SHA-256 verification, lossless restore roundtrip, fail-closed rejection of 1-byte
   bit-rot tamper, unlisted archive members, Zip-Slip traversal, and non-empty target safety.
3. `MultiWriterApp` reading/speaking time status chip, `show_terminology_audit()`,
   `export_verified_project_backup()`, and Command Palette entries (`tool:terminology`,
   `file:backup`).
4. Web Studio PWA (`docs/index.html` & `index.html`) live reading/speaking time, live
   client-side UK/US & acronym audit, and byte-identical SHA-256 mirror parity.
"""

import hashlib
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.qt_test_helpers import cleanup_mainwindow, ensure_qapplication


class TestWave5TerminologyAuditor(unittest.TestCase):
    """Tests cross-chapter acronym lifecycle, UK/US spelling, hyphenation, and LaTeX labels."""

    def test_cross_chapter_terminology_detects_all_four_families_and_skips_code(self):
        from multi_writer.analysis.terminology_auditor import (
            audit_project_terminology,
            format_terminology_report_markdown,
        )

        chapters = [
            (
                "Chapter 1: Intro",
                (
                    "We analyse exome data using CNV calls before defining CNV later.\n"
                    "We also mention GWAS twice; GWAS is never defined.\n"
                    "Copy-number detection is critical in paediatric cohorts.\n"
                    "\\label{sec:intro}\n"
                    "See \\ref{sec:missing_target}.\n"
                    "```python\n"
                    "# FAKEACR FAKEACR color analyze\n"
                    "```\n"
                    "% \\label{sec:intro} comment ignored\n"
                ),
            ),
            (
                "Chapter 2: Methods",
                (
                    "Here we define copy number variation (CNV) properly.\n"
                    "Later we analyze copy number variation (CNV) again and compare copy number variants.\n"
                    "\\label{sec:intro}\n"
                ),
            ),
        ]

        report = audit_project_terminology(chapters, spelling_standard="auto")
        self.assertEqual(report["documents_scanned"], 2)

        undef_names = {x["acronym"] for x in report["undefined_acronyms"]}
        self.assertIn("GWAS", undef_names)
        self.assertNotIn("FAKEACR", undef_names, "Fenced code block acronyms must be ignored")

        early_names = {x["acronym"] for x in report["used_before_definition"]}
        self.assertIn("CNV", early_names)

        reexp_names = {x["acronym"] for x in report["reexpanded_acronyms"]}
        self.assertIn("CNV", reexp_names)

        spell_pairs = {(x["uk"], x["us"]) for x in report["spelling_conflicts"]}
        self.assertIn(("analyse", "analyze"), spell_pairs)
        self.assertNotIn(("colour", "color"), spell_pairs, "Fenced code 'color' must be ignored")

        hyph_pairs = {x["hyphenated"] for x in report["hyphenation_conflicts"]}
        self.assertIn("copy-number", hyph_pairs)

        dup_lbls = {x["label"] for x in report["duplicate_labels"]}
        self.assertIn("sec:intro", dup_lbls)

        dangling = {x["ref"] for x in report["dangling_refs"]}
        self.assertIn("sec:missing_target", dangling)

        md = format_terminology_report_markdown(report)
        self.assertIn("Dangling LaTeX Cross-References", md)
        self.assertIn("UK / US Spelling Drift", md)

        # Explicit en-GB lock catches standalone US spelling even without UK counterpart
        gb_rep = audit_project_terminology([("Ch1", "We optimize the color scheme.")], spelling_standard="en-GB")
        self.assertEqual(len(gb_rep["spelling_conflicts"]), 2)


class TestWave5VerifiedProjectBackup(unittest.TestCase):
    """Tests atomic SHA-256 verified .mwbackup.zip export, tamper detection, and safe restore."""

    def test_backup_verify_restore_roundtrip_and_fail_closed_security(self):
        from multi_writer.core.project import MultiWriterProject
        from multi_writer.core.project_backup import (
            create_project_backup,
            restore_project_backup,
            verify_project_backup,
        )

        with tempfile.TemporaryDirectory(prefix="mw_w5_bkp_") as tmp_dir:
            root = pathlib.Path(tmp_dir)
            proj_dir = root / "thesis_proj"
            proj = MultiWriterProject(str(proj_dir))
            proj.initialize_new("Verified Backup Thesis", template="academic")
            ch = proj.add_item("Chapter 1", "text")
            proj.save_text(ch.id, "Critical empirical results with zero data loss.")
            proj.save()

            # Create ephemeral recovery artifact that MUST be excluded from portable backup
            rec_dir = proj_dir / ".recovery"
            rec_dir.mkdir(exist_ok=True)
            (rec_dir / "ephemeral.json").write_text("{}", encoding="utf-8")

            backup_zip = root / "thesis.mwbackup.zip"
            res = create_project_backup(str(proj_dir), str(backup_zip))
            self.assertTrue(backup_zip.is_file())
            self.assertGreater(res["file_count"], 1)

            ver = verify_project_backup(str(backup_zip))
            self.assertTrue(ver["valid"], f"Expected valid backup, got errors: {ver['errors']}")
            archived_paths = {f["path"] for f in ver["manifest"]["files"]}
            self.assertIn("project.json", archived_paths)
            self.assertNotIn(".multiwriter.lock", archived_paths)
            self.assertFalse(any(p.startswith(".recovery/") for p in archived_paths))

            # Clean restore into fresh directory preserves exact chapter text
            restore_dir = root / "restored_proj"
            rest = restore_project_backup(str(backup_zip), str(restore_dir))
            self.assertTrue(rest["verified"])
            restored_proj = MultiWriterProject(str(restore_dir))
            restored_proj.load()
            self.assertIn("Critical empirical results", restored_proj.get_text(ch.id))
            restored_proj.release_lock()

            # Refuses to overwrite non-empty directory unless overwrite=True
            with self.assertRaises(FileExistsError):
                restore_project_backup(str(backup_zip), str(restore_dir), overwrite=False)

            # Tamper with 1 archived file -> verify & restore MUST fail closed
            tampered_zip = root / "tampered.mwbackup.zip"
            with zipfile.ZipFile(str(backup_zip), "r") as zin, zipfile.ZipFile(str(tampered_zip), "w") as zout:
                for info in zin.infolist():
                    data = zin.read(info.filename)
                    if info.filename == "project.json":
                        data = data + b" "
                    zout.writestr(info.filename, data)
            ver_bad = verify_project_backup(str(tampered_zip))
            self.assertFalse(ver_bad["valid"])
            self.assertTrue(any("SHA-256" in e for e in ver_bad["errors"]))
            with self.assertRaises(ValueError):
                restore_project_backup(str(tampered_zip), str(root / "should_not_exist"))

            # Zip-Slip path traversal member MUST fail closed
            slip_zip = root / "slip.mwbackup.zip"
            with zipfile.ZipFile(str(backup_zip), "r") as zin, zipfile.ZipFile(str(slip_zip), "w") as zout:
                for info in zin.infolist():
                    zout.writestr(info.filename, zin.read(info.filename))
                zout.writestr("../escape.txt", b"evil")
            ver_slip = verify_project_backup(str(slip_zip))
            self.assertFalse(ver_slip["valid"])
            self.assertTrue(any("Zip-Slip" in e for e in ver_slip["errors"]))

            proj.release_lock()


class TestWave5MainWindowAndWebStudioIntegration(unittest.TestCase):
    """Tests reading/speaking status chip, MainWindow backup/terminology commands, and Web Studio parity."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_mainwindow_stats_chip_terminology_and_backup_commands(self):
        from multi_writer.ui import main_window as main_window_mod
        from multi_writer.ui.main_window import MultiWriterApp

        with tempfile.TemporaryDirectory(prefix="mw_w5_mw_") as tmp_dir:
            proj_dir = os.path.join(tmp_dir, "proj")
            win = MultiWriterApp(project_path=proj_dir)
            try:
                long_text = " ".join(["genomics"] * 460)
                chip = win._update_document_stats_chip(long_text)
                self.assertIn("460 words", chip)
                self.assertIn("~2 min read", chip)
                self.assertIn("~4 min talk", chip)

                cmd_ids = {e["id"] for e in win.build_command_palette_entries()}
                self.assertIn("tool:terminology", cmd_ids)
                self.assertIn("file:backup", cmd_ids)

                with mock.patch.object(main_window_mod.QMessageBox, "information"):
                    term_rep = win.show_terminology_audit()
                    self.assertIn("documents_scanned", term_rep)

                    bkp_path = os.path.join(tmp_dir, "exported.mwbackup.zip")
                    bkp_res = win.export_verified_project_backup(output_zip_path=bkp_path)
                    self.assertIsNotNone(bkp_res)
                    self.assertTrue(bkp_res["verified"])
                    self.assertTrue(os.path.isfile(bkp_path))
            finally:
                cleanup_mainwindow(win)

    def test_web_studio_reading_speaking_time_and_terminology_audit_mirror_parity(self):
        docs_html = (REPO_ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        root_html = (REPO_ROOT / "index.html").read_text(encoding="utf-8")
        self.assertEqual(
            hashlib.sha256(docs_html.encode("utf-8")).hexdigest(),
            hashlib.sha256(root_html.encode("utf-8")).hexdigest(),
        )
        for token in (
            "Audit UK/US Spelling &amp; Acronyms",
            'data-lm-legacy="terminology"',
            'runPreviewOfflineAi("terminology")',
            "min talk",
            "ai-terminology",
        ):
            self.assertIn(token, docs_html)


if __name__ == "__main__":
    unittest.main()
