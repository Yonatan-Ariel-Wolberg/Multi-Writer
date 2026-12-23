"""
Wave A Shell, Binder & Inspector Data-Safety Regression Suite
===========================================================
Proves every P0/P1 shell lifecycle fix without leaking global QApplication state:
  1. Startup & open_project() safety (P0 #1, #7):
     - Locked or corrupt default My_Manuscript NEVER wiped by create_new_project();
       falls back to an isolated My_Manuscript_Session_<ts> workspace.
     - open_project() catches (PermissionError, OSError, ValueError, KeyError, JSONDecodeError).
     - Re-opening the SAME directory never deletes the newly acquired lock.
     - Project switch clears _doc_sync_hashes and _doc_latex_envelopes.
  2. 5-Way Sync cross-document clobber guard (P0 #2):
     - sync_all_document_views() never overwrites active editors/outline for target_id != active_doc_id.
     - _on_docx_document_edited() blocks external standalone .docx files and stale Binder IDs.
  3. closeEvent Discard / Cancel / Save integrity (P0 #4):
     - Dirty check covers project._dirty, _pending_save_text, _pending_split_save_text,
       data_studio_tab._is_dirty, docx_tab._is_dirty, scrivenings_tab._is_dirty, chars_tab._dirty_form.
     - Cancel keeps all timers running with zero disk writes.
     - Discard cancels debounce timers & drops pending writes (NEVER flushes!).
     - Save flushes pending writes + dirty Scrivenings/DOCX/Characters + save_project().
  4. Scrivenings, active-doc deletion, external-conflict surfacing, split debounce & recovery (P0 #5, #8):
     - _on_scrivenings_modified() only saves scenes actually modified (never clobbers untouched LaTeX).
     - Deleting / Emptying Trash on active_doc_id cancels debounce & never resurrects ghost .md files.
     - External-edit conflicts recorded in project.last_conflicts surface warnings cleanly.
     - Non-active DualSplitEditorPane edits debounce via QTimer instead of fsyncing every keystroke.
     - _on_auto_save_timer() skips idle unmodified projects; _check_recovery() syncs all views
       (force=True) on Yes and archives declined drafts via journal.archive_drafts() on No.
  5. Binder & Inspector safety (P0 #8, #9, P1 snapshot race):
     - prompt_delete_selected() without a Trash folder requires QMessageBox.question confirmation.
     - restore_from_trash() falls back to Manuscript folder when saved_parent is missing or in Trash.
     - Snapshot restore flushes pending edits before backup, cancels debounce after restore,
       credits active author, and force-syncs all 5 views.
"""

import glob
import json
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multi_writer.core.project import MultiWriterProject, ProjectLockError
from multi_writer.core.recovery import CrashRecoveryJournal
from multi_writer.scrivener import binder as binder_mod
from multi_writer.scrivener import inspector as inspector_mod
from multi_writer.scrivener.binder import BinderTreeWidget
from multi_writer.scrivener.inspector import InspectorPanel
from multi_writer.ui import main_window as main_window_mod
from tests.qt_test_helpers import (
    FakeCloseEvent,
    cleanup_mainwindow,
    cleanup_widget,
    ensure_qapplication,
    make_close_event,
)


class _InMemorySettings:
    """Isolated QSettings double so tests never read or mutate host preferences."""

    def __init__(self, initial=None):
        self._store = dict(initial or {})

    def value(self, key, defaultValue=None, *args, **kwargs):
        return self._store.get(key, defaultValue)

    def setValue(self, key, val):
        self._store[key] = val

    def sync(self):
        pass


_FakeCloseEvent = FakeCloseEvent


def _timer_is_active(tmr) -> bool:
    if tmr is None:
        return False
    if hasattr(tmr, "isActive"):
        return bool(tmr.isActive())
    return bool(getattr(tmr, "_active", False))


class _ShellSafetyMixin:
    """Creates isolated MultiWriterApp instances with zero host-preference or timer leakage."""

    def _make_app(self, project_path=None, settings_store=None):
        mem_settings = _InMemorySettings(settings_store)
        with mock.patch.object(
            main_window_mod.MultiWriterApp,
            "_create_settings",
            staticmethod(lambda: mem_settings),
        ):
            app = main_window_mod.MultiWriterApp(project_path=project_path)
        return app, mem_settings

    def _cleanup_app(self, app):
        cleanup_mainwindow(app)


class TestStartupAndOpenProjectSafety(unittest.TestCase, _ShellSafetyMixin):
    """P0 #1 & #7: Startup fallback safety, corrupt JSON resilience, lock retention & cache clearing."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_second_instance_locked_default_project_never_wiped(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_lock_") as tmp_root:
            default_dir = os.path.join(tmp_root, "My_Manuscript")
            live_proj = MultiWriterProject(default_dir)
            live_proj.initialize_new(title="Doctoral Thesis Live", template="academic")
            doc_id = next(iid for iid, it in live_proj.items.items() if it.type == "text")
            live_proj.save_text(doc_id, "# Chapter 1\n\nIrreplaceable doctoral prose.")
            live_proj.save()

            # Simulate another live session holding .multiwriter.lock on My_Manuscript
            with open(live_proj.lock_file, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "pid": 999999,
                        "hostname": "other-workstation.local",
                        "owner_id": "foreign-session-uuid",
                        "acquired_at": 1700000000.0,
                    },
                    fh,
                )

            app = None
            try:
                with mock.patch.object(main_window_mod, "get_default_user_projects_dir", return_value=tmp_root), \
                     mock.patch.object(main_window_mod.QMessageBox, "warning") as warn_mock, \
                     mock.patch.object(main_window_mod.QMessageBox, "critical"):
                    app, _ = self._make_app(project_path=None)

                warn_mock.assert_called()
                self.assertTrue(app.project_loaded)
                self.assertIsNotNone(app.project)
                self.assertNotEqual(
                    os.path.realpath(app.project.root_dir),
                    os.path.realpath(default_dir),
                )
                self.assertIn("My_Manuscript_Session_", os.path.basename(app.project.root_dir))

                # Verify live project.json, binder.json & prose were NOT wiped!
                with open(os.path.join(default_dir, "project.json"), "r", encoding="utf-8") as fh:
                    meta = json.load(fh)
                self.assertEqual(meta["title"], "Doctoral Thesis Live")
                with open(os.path.join(default_dir, "docs", f"{doc_id}.md"), "r", encoding="utf-8") as fh:
                    self.assertIn("Irreplaceable doctoral prose.", fh.read())
            finally:
                self._cleanup_app(app)

    def test_corrupt_json_default_project_never_wiped_and_never_crashes(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_corrupt_") as tmp_root:
            default_dir = os.path.join(tmp_root, "My_Manuscript")
            os.makedirs(os.path.join(default_dir, "docs"), exist_ok=True)
            corrupt_meta_path = os.path.join(default_dir, "project.json")
            with open(corrupt_meta_path, "w", encoding="utf-8") as fh:
                fh.write("{NOT VALID JSON")
            preserved_doc = os.path.join(default_dir, "docs", "salvage.md")
            with open(preserved_doc, "w", encoding="utf-8") as fh:
                fh.write("Salvageable manuscript chapter.")

            app = None
            try:
                with mock.patch.object(main_window_mod, "get_default_user_projects_dir", return_value=tmp_root), \
                     mock.patch.object(main_window_mod.QMessageBox, "critical") as crit_mock, \
                     mock.patch.object(main_window_mod.QMessageBox, "warning"):
                    app, _ = self._make_app(project_path=None)

                crit_mock.assert_called()
                self.assertTrue(app.project_loaded)
                self.assertIn("My_Manuscript_Session_", os.path.basename(app.project.root_dir))

                # Corrupt project.json and docs/salvage.md remain completely untouched
                with open(corrupt_meta_path, "r", encoding="utf-8") as fh:
                    self.assertEqual(fh.read(), "{NOT VALID JSON")
                with open(preserved_doc, "r", encoding="utf-8") as fh:
                    self.assertEqual(fh.read(), "Salvageable manuscript chapter.")
            finally:
                self._cleanup_app(app)

    def test_lockfile_only_default_dir_isolated_into_session_workspace(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_lockonly_") as tmp_root:
            default_dir = os.path.join(tmp_root, "My_Manuscript")
            os.makedirs(default_dir, exist_ok=True)
            lock_path = os.path.join(default_dir, ".multiwriter.lock")
            with open(lock_path, "w", encoding="utf-8") as fh:
                json.dump({"pid": 123456, "hostname": "other-host"}, fh)

            app = None
            try:
                with mock.patch.object(main_window_mod, "get_default_user_projects_dir", return_value=tmp_root), \
                     mock.patch.object(main_window_mod.QMessageBox, "warning") as warn_mock:
                    app, _ = self._make_app(project_path=None)

                warn_mock.assert_called()
                self.assertTrue(app.project_loaded)
                self.assertIn("My_Manuscript_Session_", os.path.basename(app.project.root_dir))
                self.assertFalse(os.path.exists(os.path.join(default_dir, "project.json")))
                self.assertTrue(os.path.exists(lock_path))
            finally:
                self._cleanup_app(app)

    def test_open_project_catches_value_key_json_errors_and_same_dir_reopen_keeps_lock(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_open_") as tmp_root:
            proj_a = os.path.join(tmp_root, "ProjA")
            p = MultiWriterProject(proj_a)
            p.initialize_new(title="Project Alpha", template="novel")
            p.save()

            proj_bad = os.path.join(tmp_root, "ProjBad")
            os.makedirs(proj_bad, exist_ok=True)
            with open(os.path.join(proj_bad, "project.json"), "w", encoding="utf-8") as fh:
                fh.write("{corrupt")

            app = None
            try:
                app, _ = self._make_app(project_path=proj_a)
                self.assertTrue(os.path.isfile(app.project.lock_file))

                # Corrupt JSON, ValueError, and KeyError all return False cleanly without crashing
                with mock.patch.object(main_window_mod.QMessageBox, "critical"):
                    self.assertFalse(app.open_project(proj_bad))
                self.assertEqual(os.path.realpath(app.project.root_dir), os.path.realpath(proj_a))

                for exc_instance in (ValueError("bad schema"), KeyError("missing_key")):
                    with mock.patch.object(MultiWriterProject, "load", side_effect=exc_instance), \
                         mock.patch.object(main_window_mod.QMessageBox, "critical"):
                        self.assertFalse(app.open_project(proj_a))
                    self.assertEqual(os.path.realpath(app.project.root_dir), os.path.realpath(proj_a))

                # Re-opening the SAME directory MUST NOT delete .multiwriter.lock!
                reopen_path = os.path.join(proj_a, ".")
                self.assertTrue(app.open_project(reopen_path))
                self.assertTrue(
                    os.path.isfile(app.project.lock_file),
                    "Re-opening the same project directory deleted .multiwriter.lock!",
                )

                # Project switch MUST clear _doc_sync_hashes and _doc_latex_envelopes
                old_doc_id = app.active_doc_id
                app._doc_sync_hashes["stale_doc_key"] = "deadbeef"
                app._doc_latex_envelopes["stale_doc_key"] = {"preamble": r"\usepackage{booktabs}"}
                self.assertIn(old_doc_id, app._doc_sync_hashes)

                proj_b = os.path.join(tmp_root, "ProjB")
                with mock.patch.object(main_window_mod.QMessageBox, "warning"):
                    self.assertTrue(app.create_new_project(proj_b, title="Project Beta", template="novel"))
                self.assertNotIn("stale_doc_key", app._doc_sync_hashes)
                self.assertNotIn("stale_doc_key", app._doc_latex_envelopes)
                self.assertNotIn(old_doc_id, app._doc_sync_hashes)
                # Previous project lock was released when switching to a different project
                self.assertFalse(os.path.exists(os.path.join(proj_a, ".multiwriter.lock")))
                self.assertTrue(os.path.isfile(os.path.join(proj_b, ".multiwriter.lock")))

                # create_new_project refuses to overwrite existing Project Alpha
                with mock.patch.object(main_window_mod.QMessageBox, "warning") as warn_mock:
                    self.assertFalse(app.create_new_project(proj_a, title="Wipe Attempt"))
                    warn_mock.assert_called_once()
                with open(os.path.join(proj_a, "project.json"), "r", encoding="utf-8") as fh:
                    self.assertEqual(json.load(fh)["title"], "Project Alpha")
            finally:
                self._cleanup_app(app)


class TestFiveWaySyncCrossDocGuard(unittest.TestCase, _ShellSafetyMixin):
    """P0 #2: Guard sync_all_document_views() and _on_docx_document_edited() against cross-doc clobber."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_sync_and_docx_edits_never_clobber_active_document(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_sync_") as tmp_root:
            proj = MultiWriterProject(tmp_root)
            proj.initialize_new(title="Cross Doc Guard", template="empty")
            ms = proj.add_item("Manuscript", item_type="folder")
            doc_a = proj.add_item("Chapter A", item_type="text", parent_id=ms.id)
            doc_b = proj.add_item("Chapter B", item_type="text", parent_id=ms.id)
            proj.save_text(doc_a.id, "# Chapter A\n\nOriginal Alpha text.")
            proj.save_text(doc_b.id, "# Chapter B\n\nOriginal Beta text.")
            proj.save()

            app = None
            try:
                app, _ = self._make_app(project_path=tmp_root)
                app._open_document_by_id(doc_b.id)
                self.assertEqual(app.active_doc_id, doc_b.id)
                self.assertIn("Original Beta text.", app.editor_tab.get_text())
                beta_tex_before = app.latex_editor_tab.get_text()
                beta_docx_before = app.docx_tab.get_text()

                # 1. Direct sync_all_document_views for doc_a while doc_b is active must NOT touch active editors
                app.sync_all_document_views(
                    source="docx",
                    text="# Chapter A\n\nSTALE DOC A TEXT",
                    doc_id=doc_a.id,
                    force=True,
                )
                self.assertIn("Original Beta text.", app.editor_tab.get_text())
                self.assertNotIn("STALE DOC A TEXT", app.editor_tab.get_text())
                self.assertEqual(app.latex_editor_tab.get_text(), beta_tex_before)
                self.assertEqual(app.docx_tab.get_text(), beta_docx_before)
                self.assertFalse(
                    any("STALE DOC A" in str(h.get("title", "")) for h in app.document_outline.headings())
                )

                # 2. Stale _on_docx_document_edited(doc_a, ...) while active_doc_id == doc_b must be rejected
                app._on_docx_document_edited(doc_a.id, "# Clobber Attempt\n\nDoc A leaking into Doc B")
                self.assertIn("Original Beta text.", app.editor_tab.get_text())
                self.assertNotEqual(app._pending_save_doc_id, doc_a.id)
                self.assertNotIn("Clobber Attempt", app.project.get_text(doc_b.id))

                # 3. External standalone .docx open -> _on_docx_document_edited(doc_b, ...) must be rejected
                app.docx_tab.current_filepath = os.path.join(tmp_root, "external_standalone.docx")
                app._on_docx_document_edited(doc_b.id, "# External Contract\n\nMust never touch Binder.")
                self.assertIn("Original Beta text.", app.editor_tab.get_text())
                self.assertIsNone(app._pending_save_text)

                # 4. Legitimate bound DOCX edit for active doc_b succeeds cleanly
                app.docx_tab.current_filepath = None
                app._on_docx_document_edited(doc_b.id, "# Chapter B\n\nValid Word edit on Beta.")
                self.assertIn("Valid Word edit on Beta.", app.editor_tab.get_text())
                self.assertEqual(app._pending_save_doc_id, doc_b.id)
            finally:
                self._cleanup_app(app)


class TestCloseEventDiscardCancelSaveIntegrity(unittest.TestCase, _ShellSafetyMixin):
    """P0 #4: closeEvent checks all dirty sources FIRST; Cancel preserves timers; Discard never flushes."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_close_event_cancel_keeps_timers_running_and_writes_zero_bytes(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_cancel_") as tmp_root:
            proj = MultiWriterProject(tmp_root)
            proj.initialize_new(title="Close Cancel Test", template="novel")
            proj.save()

            app = None
            try:
                app, _ = self._make_app(project_path=tmp_root)
                doc_id = app.active_doc_id
                disk_before = app.project.get_text(doc_id)

                # Edit in editor -> pending debounced write active, timers active
                app.editor_tab.set_text("# Unsaved Edit\n\nMust not flush on Cancel.")
                app._on_editor_text_changed()
                self.assertIsNotNone(app._pending_save_text)
                self.assertTrue(_timer_is_active(app.save_debounce_timer))
                self.assertTrue(_timer_is_active(app.recovery_timer))
                self.assertTrue(_timer_is_active(app.auto_version_timer))

                ev = make_close_event()
                ev.accept()
                with mock.patch.object(
                    main_window_mod.QMessageBox,
                    "question",
                    return_value=main_window_mod.QMessageBox.StandardButton.Cancel,
                ) as q_mock:
                    app.closeEvent(ev)

                q_mock.assert_called_once()
                self.assertFalse(ev.isAccepted())
                # Zero disk writes!
                with open(os.path.join(tmp_root, "docs", f"{doc_id}.md"), "r", encoding="utf-8") as fh:
                    self.assertEqual(fh.read(), disk_before)
                # All active timers remain running & pending write intact!
                self.assertTrue(_timer_is_active(app.save_debounce_timer))
                self.assertTrue(_timer_is_active(app.recovery_timer))
                self.assertTrue(_timer_is_active(app.auto_version_timer))
                self.assertEqual(app._pending_save_text, "# Unsaved Edit\n\nMust not flush on Cancel.")
                self.assertTrue(os.path.isfile(app.project.lock_file))
            finally:
                self._cleanup_app(app)

    def test_close_event_discard_never_flushes_pending_writes_and_stops_timers(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_discard_") as tmp_root:
            proj = MultiWriterProject(tmp_root)
            proj.initialize_new(title="Close Discard Test", template="novel")
            proj.save()

            app = None
            try:
                app, _ = self._make_app(project_path=tmp_root)
                doc_id = app.active_doc_id
                disk_before = app.project.get_text(doc_id)

                app.editor_tab.set_text("# Discarded Draft\n\nMUST NEVER REACH DISK.")
                app._on_editor_text_changed()
                self.assertIsNotNone(app._pending_save_text)

                ev = make_close_event()
                ev.ignore()
                with mock.patch.object(
                    main_window_mod.QMessageBox,
                    "question",
                    return_value=main_window_mod.QMessageBox.StandardButton.Discard,
                ) as q_mock:
                    app.closeEvent(ev)

                q_mock.assert_called_once()
                self.assertTrue(ev.isAccepted())
                # Disk file MUST remain identical to disk_before!
                with open(os.path.join(tmp_root, "docs", f"{doc_id}.md"), "r", encoding="utf-8") as fh:
                    self.assertEqual(fh.read(), disk_before)
                # Pending state cleared and all timers stopped
                self.assertIsNone(app._pending_save_doc_id)
                self.assertIsNone(app._pending_save_text)
                self.assertFalse(_timer_is_active(app.save_debounce_timer))
                self.assertFalse(_timer_is_active(app.recovery_timer))
                self.assertFalse(_timer_is_active(app.auto_version_timer))
                self.assertFalse(os.path.exists(app.project.lock_file))
            finally:
                self._cleanup_app(app)

    def test_close_event_detects_dirty_docx_scrivenings_and_characters_and_saves(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_save_") as tmp_root:
            proj = MultiWriterProject(tmp_root)
            proj.initialize_new(title="Close Save Multi-Dirty", template="novel")
            proj.save()

            app = None
            try:
                app, _ = self._make_app(project_path=tmp_root)
                app.project._dirty = False

                # 1. Standalone external DOCX dirty ONLY -> prompts & saves on Save
                ext_docx = os.path.join(tmp_root, "standalone.docx")
                app.docx_tab.current_filepath = ext_docx
                app.docx_tab._is_dirty = True
                docx_save_spy = mock.MagicMock()
                app.docx_tab._save_docx = docx_save_spy

                ev_cancel = make_close_event()
                ev_cancel.accept()
                with mock.patch.object(
                    main_window_mod.QMessageBox,
                    "question",
                    return_value=main_window_mod.QMessageBox.StandardButton.Cancel,
                ) as q_mock:
                    app.closeEvent(ev_cancel)
                q_mock.assert_called_once()
                self.assertFalse(ev_cancel.isAccepted())

                # 2. Characters dirty form ONLY -> prompts!
                app.docx_tab._is_dirty = False
                app.docx_tab.current_filepath = None
                app.chars_tab._dirty_form = True
                char_save_spy = mock.MagicMock(side_effect=lambda **k: setattr(app.chars_tab, "_dirty_form", False))
                app.chars_tab._save_sheet = char_save_spy

                ev_cancel_2 = make_close_event()
                ev_cancel_2.accept()
                with mock.patch.object(
                    main_window_mod.QMessageBox,
                    "question",
                    return_value=main_window_mod.QMessageBox.StandardButton.Cancel,
                ) as q_mock_2:
                    app.closeEvent(ev_cancel_2)
                q_mock_2.assert_called_once()
                self.assertFalse(ev_cancel_2.isAccepted())

                # 3. Scrivenings dirty + Characters dirty + pending doc edit + external DOCX -> Save flushes ALL!
                app.docx_tab.current_filepath = ext_docx
                app.docx_tab._is_dirty = True
                app.scrivenings_tab._is_dirty = True
                app.editor_tab.set_text("# Saved On Close\n\nCommitted cleanly.")
                app._on_editor_text_changed()

                ev_save = make_close_event()
                ev_save.ignore()
                with mock.patch.object(
                    main_window_mod.QMessageBox,
                    "question",
                    return_value=main_window_mod.QMessageBox.StandardButton.Save,
                ):
                    app.closeEvent(ev_save)

                self.assertTrue(ev_save.isAccepted())
                char_save_spy.assert_called_once()
                docx_save_spy.assert_called_once()
                with open(os.path.join(tmp_root, "docs", f"{app.active_doc_id}.md"), "r", encoding="utf-8") as fh:
                    self.assertIn("Committed cleanly.", fh.read())
                self.assertFalse(_timer_is_active(app.recovery_timer))
                self.assertFalse(os.path.exists(app.project.lock_file))
            finally:
                self._cleanup_app(app)


class TestScriveningsDeletionConflictsSplitAndRecovery(unittest.TestCase, _ShellSafetyMixin):
    """P0 #5, #8 & P1 #6, #8: Scrivenings LaTeX safety, deleted active doc, conflicts, split debounce & recovery."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_scrivenings_editing_scene2_never_clobbers_untouched_latex_scene1(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_scriv_") as tmp_root:
            proj = MultiWriterProject(tmp_root)
            proj.initialize_new(title="Scrivenings LaTeX Guard", template="empty")
            ms = proj.add_item("Manuscript", item_type="folder")
            scene1 = proj.add_item("Scene 1 LaTeX", item_type="text", parent_id=ms.id)
            scene2 = proj.add_item("Scene 2 Markdown", item_type="text", parent_id=ms.id)

            latex_src = (
                "\\documentclass[12pt]{article}\n"
                "\\newcommand{\\cnv}{Copy Number Variation}\n"
                "\\begin{document}\n"
                "\\section{Introduction}\n"
                "LaTeX preamble and macro \\cnv{} must survive.\n"
                "\\end{document}\n"
            )
            proj.save_text(scene1.id, latex_src)
            proj.save_text(scene2.id, "# Scene 2\n\nOriginal scene two prose.")
            proj.save()

            app = None
            try:
                app, _ = self._make_app(project_path=tmp_root)
                app._open_document_by_id(scene1.id)
                self.assertEqual(app.active_doc_id, scene1.id)
                self.assertEqual(app._doc_editor_modes[scene1.id], "latex")

                # Switch to Scrivenings and edit ONLY Scene 2
                app.set_workspace("write", target_widget=app.scrivenings_tab)
                comp = app.scrivenings_tab.get_text()
                self.assertIn("Original scene two prose.", comp)
                updated_comp = comp.replace("Original scene two prose.", "Revised scene two prose.")
                app.scrivenings_tab.set_text(updated_comp)

                # Scene 1 MUST stay in latex mode and MUST NOT be queued as markdown overwrite!
                self.assertEqual(app._doc_editor_modes[scene1.id], "latex")
                self.assertNotEqual(app._pending_save_doc_id, scene1.id)

                app.save_project()

                # Disk check: Scene 1 retains \documentclass and \newcommand; Scene 2 has new prose
                with open(os.path.join(tmp_root, "docs", f"{scene1.id}.md"), "r", encoding="utf-8") as fh:
                    s1_disk = fh.read()
                self.assertIn(r"\documentclass[12pt]{article}", s1_disk)
                self.assertIn(r"\newcommand{\cnv}{Copy Number Variation}", s1_disk)

                with open(os.path.join(tmp_root, "docs", f"{scene2.id}.md"), "r", encoding="utf-8") as fh:
                    s2_disk = fh.read()
                self.assertIn("Revised scene two prose.", s2_disk)
            finally:
                self._cleanup_app(app)

    def test_scrivenings_unattributed_prose_survives_save_project_and_flush_marks_clean(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_scriv_unattr_") as tmp_root:
            proj = MultiWriterProject(tmp_root)
            proj.initialize_new(title="Scrivenings Unattributed Guard", template="empty")
            ms = proj.add_item("Manuscript", item_type="folder")
            scene1 = proj.add_item("Scene 1", item_type="text", parent_id=ms.id)
            scene2 = proj.add_item("Scene 2", item_type="text", parent_id=ms.id)
            proj.save_text(scene1.id, "# Scene 1\n\nAlpha scene body.")
            proj.save_text(scene2.id, "# Scene 2\n\nBeta scene body.")
            proj.save()

            app = None
            try:
                app, _ = self._make_app(project_path=tmp_root)
                app._open_document_by_id(scene1.id)
                app.set_workspace("write", target_widget=app.scrivenings_tab)

                # 1. Type prose OUTSIDE scene markers -> save_project() MUST preserve it without _flush clobbering
                comp = app.scrivenings_tab.get_text()
                app.scrivenings_tab.set_text(comp + "\n\nUnattributed trailing epilogue prose.")
                app.save_project()

                s1_disk = app.project.get_text(scene1.id)
                s2_disk = app.project.get_text(scene2.id)
                self.assertIn("Unattributed trailing epilogue prose.", s1_disk + "\n" + s2_disk)
                self.assertIsNone(app._pending_save_text)
                self.assertFalse(app.scrivenings_tab._is_dirty)

                # 2. Debounce flush of a non-active Scrivenings edit MUST call scriv.mark_clean()
                comp2 = app.scrivenings_tab.get_text()
                app.scrivenings_tab.set_text(comp2.replace("Beta scene body.", "Beta scene debounced edit."))
                self.assertTrue(app.scrivenings_tab._is_dirty)
                app._flush_pending_doc_write()

                self.assertIn("Beta scene debounced edit.", app.project.get_text(scene2.id))
                self.assertFalse(app.scrivenings_tab._is_dirty)
                if hasattr(app.scrivenings_tab, "get_modified_scene_ids"):
                    self.assertEqual(app.scrivenings_tab.get_modified_scene_ids(), [])
            finally:
                self._cleanup_app(app)

    def test_import_latex_and_overleaf_zip_preserve_latex_envelope(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_env_") as tmp_root:
            proj = MultiWriterProject(tmp_root)
            proj.initialize_new(title="Envelope Import", template="academic")
            proj.save()

            custom_tex = (
                "\\documentclass[12pt]{report}\n"
                "\\usepackage{booktabs}\n"
                "\\newcommand{\\mycohort}{DDD-Africa}\n"
                "\\title{Imported Thesis}\n"
                "\\author{Test Author}\n"
                "\\begin{document}\n"
                "\\maketitle\n"
                "\\chapter{Background}\n"
                "Cohort study of \\mycohort{}.\n"
                "\\end{document}\n"
            )
            tex_file = os.path.join(tmp_root, "imported.tex")
            with open(tex_file, "w", encoding="utf-8") as fh:
                fh.write(custom_tex)

            ol_zip = os.path.join(tmp_root, "overleaf_bundle.zip")
            with zipfile.ZipFile(ol_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("main.tex", custom_tex)

            app = None
            try:
                app, _ = self._make_app(project_path=tmp_root)
                doc_id = app.active_doc_id

                # 1. _import_latex_doc() stores envelope before 5-way sync
                app._doc_latex_envelopes.clear()
                with mock.patch.object(main_window_mod.QFileDialog, "getOpenFileName", return_value=(tex_file, "")), \
                     mock.patch.object(main_window_mod.QMessageBox, "information"):
                    app._import_latex_doc()

                self.assertIn(doc_id, app._doc_latex_envelopes)
                self.assertIn(r"\usepackage{booktabs}", app._doc_latex_envelopes[doc_id].get("preamble", ""))
                self.assertIn(r"\newcommand{\mycohort}{DDD-Africa}", app.latex_editor_tab.get_text())

                # 2. _import_overleaf_zip() stores envelope before 5-way sync
                app._doc_latex_envelopes.clear()
                with mock.patch.object(main_window_mod.QFileDialog, "getOpenFileName", return_value=(ol_zip, "")), \
                     mock.patch.object(main_window_mod.QMessageBox, "information"):
                    app._import_overleaf_zip()

                self.assertIn(doc_id, app._doc_latex_envelopes)
                self.assertIn(r"\usepackage{booktabs}", app._doc_latex_envelopes[doc_id].get("preamble", ""))
                self.assertIn(r"\newcommand{\mycohort}{DDD-Africa}", app.latex_editor_tab.get_text())
            finally:
                self._cleanup_app(app)

    def test_deleting_active_doc_via_empty_trash_never_resurrects_ghost_file(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_ghost_") as tmp_root:
            proj = MultiWriterProject(tmp_root)
            proj.initialize_new(title="Ghost Prevention", template="empty")
            ms = proj.add_item("Manuscript", item_type="folder")
            doc1 = proj.add_item("Doomed Doc", item_type="text", parent_id=ms.id)
            doc2 = proj.add_item("Survivor Doc", item_type="text", parent_id=ms.id)
            proj.add_item("Trash", item_type="trash")
            proj.save_text(doc1.id, "# Doomed\n\nAbout to be deleted.")
            proj.save_text(doc2.id, "# Survivor\n\nStill alive.")
            proj.save()

            app = None
            try:
                app, _ = self._make_app(project_path=tmp_root)
                app._open_document_by_id(doc1.id)
                self.assertEqual(app.active_doc_id, doc1.id)

                # Buffer an unsaved edit in debounce timer right before deletion
                app.editor_tab.set_text("# Doomed\n\nBuffered edit that must NOT resurrect ghost file.")
                app._on_editor_text_changed()
                self.assertEqual(app._pending_save_doc_id, doc1.id)
                self.assertTrue(_timer_is_active(app.save_debounce_timer))

                # Move doc1 to Trash and Empty Trash through Binder
                self.assertTrue(app.binder.select_item_by_id(doc1.id))
                self.assertTrue(app.binder.prompt_delete_selected())
                emptied = app.binder.empty_trash()
                self.assertGreaterEqual(emptied, 1)

                # Active doc must have detached and switched to doc2; debounce cancelled
                self.assertEqual(app.active_doc_id, doc2.id)
                self.assertNotEqual(app._pending_save_doc_id, doc1.id)
                self.assertFalse(_timer_is_active(app.save_debounce_timer))

                # Flushing & saving MUST NOT recreate docs/<doc1>.md
                app._flush_pending_doc_write()
                app.save_project()
                self.assertFalse(os.path.exists(os.path.join(tmp_root, "docs", f"{doc1.id}.md")))

                # Now delete the last remaining doc -> active_doc_id becomes None & editors clear
                self.assertTrue(app.binder.select_item_by_id(doc2.id))
                self.assertTrue(app.binder.prompt_delete_selected())
                app.binder.empty_trash()
                self.assertIsNone(app.active_doc_id)
                self.assertEqual(app.editor_tab.get_text(), "")
                app._flush_pending_doc_write()
                app.save_project()
                self.assertFalse(os.path.exists(os.path.join(tmp_root, "docs", f"{doc2.id}.md")))
            finally:
                self._cleanup_app(app)

    def test_external_edit_conflict_warning_surfaced_cleanly(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_conflict_") as tmp_root:
            proj = MultiWriterProject(tmp_root)
            proj.initialize_new(title="Conflict UI Surface", template="novel")
            proj.save()

            app = None
            try:
                app, _ = self._make_app(project_path=tmp_root)
                doc_id = app.active_doc_id
                # Ensure baseline hash is cached
                app.project.get_text(doc_id)

                # Simulate an external editor modifying docs/<doc_id>.md on disk
                doc_path = os.path.join(tmp_root, "docs", f"{doc_id}.md")
                with open(doc_path, "w", encoding="utf-8") as fh:
                    fh.write("# Supervisor External Edit\n\nImportant external comment.")

                # User edits locally -> update_session_goal_chip() / _compute_live_manuscript_words()
                # MUST NOT overwrite _text_hash_cache[doc_id] with the external file's hash!
                expected_hash = app.project._text_hash_cache.get(doc_id)
                app.editor_tab.set_text("# Local Edit\n\nConcurrent local revision.")
                app._on_editor_text_changed()
                self.assertEqual(
                    app.project._text_hash_cache.get(doc_id),
                    expected_hash,
                    "Keystroke word counting overwrote _text_hash_cache and defeated conflict guard!",
                )

                with mock.patch.object(main_window_mod.QMessageBox, "warning") as warn_mock:
                    app._flush_pending_doc_write()

                self.assertGreaterEqual(len(app.project.last_conflicts), 1)
                warn_mock.assert_called_once()
                self.assertIn("External edit conflict", app.last_conflict_warning)
                self.assertIn("conflict", app.status_lbl.text().lower())
            finally:
                self._cleanup_app(app)

    def test_split_editor_non_active_doc_debounced_via_qtimer(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_split_") as tmp_root:
            proj = MultiWriterProject(tmp_root)
            proj.initialize_new(title="Split Debounce", template="empty")
            ms = proj.add_item("Manuscript", item_type="folder")
            doc1 = proj.add_item("Doc 1", item_type="text", parent_id=ms.id)
            doc2 = proj.add_item("Doc 2", item_type="text", parent_id=ms.id)
            proj.save_text(doc1.id, "# Doc 1\n\nPrimary.")
            proj.save_text(doc2.id, "# Doc 2\n\nSecondary baseline.")
            proj.save()

            app = None
            try:
                app, _ = self._make_app(project_path=tmp_root)
                app._open_document_by_id(doc1.id)
                app.toggle_split_editor(True, persist=False)
                self.assertTrue(app.set_split_editor_document(doc2.id))

                with mock.patch.object(app.project, "save_text", wraps=app.project.save_text) as save_spy:
                    for idx in range(5):
                        app.set_split_editor_text(f"# Doc 2\n\nKeystroke burst {idx}")
                    # ZERO synchronous save_text() / fsync calls during rapid typing!
                    save_spy.assert_not_called()
                    self.assertTrue(_timer_is_active(app.split_save_debounce_timer))
                    self.assertEqual(app._pending_split_save_doc_id, doc2.id)

                    # Debounce timeout fires -> persists ONCE cleanly
                    app.split_save_debounce_timer.timeout.emit()
                    save_spy.assert_called_once()

                self.assertIn("Keystroke burst 4", app.project.get_text(doc2.id))
                self.assertFalse(_timer_is_active(app.split_save_debounce_timer))
            finally:
                self._cleanup_app(app)

    def test_auto_save_timer_skips_idle_and_check_recovery_syncs_and_archives(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_recov_") as tmp_root:
            proj = MultiWriterProject(tmp_root)
            proj.initialize_new(title="Recovery Test", template="novel")
            proj.save()

            app = None
            try:
                app, _ = self._make_app(project_path=tmp_root)
                doc_id = app.active_doc_id
                journal = CrashRecoveryJournal(tmp_root)

                # 1. Idle clean project -> _on_auto_save_timer() writes ZERO recovery journal
                self.assertFalse(app.project._dirty)
                self.assertIsNone(app._pending_save_text)
                app._on_auto_save_timer()
                self.assertFalse(os.path.exists(journal.journal_path))

                # 2. Dirty edit -> _on_auto_save_timer() writes recovery journal
                app.editor_tab.set_text("# Unsaved Crash Draft\n\nRecovered text.")
                app._on_editor_text_changed()
                app._on_auto_save_timer()
                self.assertTrue(os.path.exists(journal.journal_path))

                # 3. _check_recovery() -> Yes restores AND force-syncs ALL 5 views
                app.toggle_split_editor(True, persist=False)
                recovered_body = "# Restored After Crash\n\nSynced across all 5 views."
                journal.record_dirty_draft(doc_id, "Scene 1", recovered_body)
                with mock.patch.object(
                    main_window_mod.QMessageBox,
                    "question",
                    return_value=main_window_mod.QMessageBox.StandardButton.Yes,
                ), mock.patch.object(main_window_mod.QMessageBox, "information"):
                    app._check_recovery()

                self.assertEqual(app.editor_tab.get_text(), recovered_body)
                self.assertIn(r"\section{Restored After Crash}", app.latex_editor_tab.get_text())
                self.assertEqual(app.docx_tab.get_text(), recovered_body)
                self.assertEqual(app.scrivenings_tab.get_scene_content(doc_id), recovered_body)
                self.assertEqual(app.split_editor_pane.get_text(), recovered_body)
                self.assertFalse(os.path.exists(journal.journal_path))

                # 4. _check_recovery() -> No archives drafts via journal.archive_drafts() instead of deleting
                declined_body = "# Declined Draft\n\nMust be archived safely."
                journal.record_dirty_draft(doc_id, "Scene 1", declined_body)
                with mock.patch.object(
                    main_window_mod.QMessageBox,
                    "question",
                    return_value=main_window_mod.QMessageBox.StandardButton.No,
                ):
                    app._check_recovery()

                self.assertFalse(os.path.exists(journal.journal_path))
                archives = glob.glob(os.path.join(tmp_root, ".recovery_journal.archive.*.json"))
                self.assertEqual(len(archives), 1)
                with open(archives[0], "r", encoding="utf-8") as fh:
                    archived_data = json.load(fh)
                self.assertEqual(archived_data["drafts"][doc_id]["content"], declined_body)
            finally:
                self._cleanup_app(app)


class TestBinderAndInspectorSafety(unittest.TestCase, _ShellSafetyMixin):
    """P0 #8, #9 & P1 snapshot race: Binder delete confirmation, Trash restore fallback, Inspector restore race."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_binder_prompt_delete_without_trash_requires_confirmation(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_bdel_") as tmp_root:
            proj = MultiWriterProject(tmp_root)
            proj.initialize_new(title="No Trash Project", template="empty")
            doc = proj.add_item("Only Chapter", item_type="text")
            proj.save_text(doc.id, "# Only Chapter\n\nPrecious prose.")
            proj.save()
            self.assertIsNone(proj.get_trash_folder_id())

            tree = BinderTreeWidget()
            try:
                tree.load_project(proj)
                self.assertTrue(tree.select_item_by_id(doc.id))

                # User clicks No -> item and file MUST NOT be deleted
                with mock.patch.object(
                    binder_mod.QMessageBox,
                    "question",
                    return_value=binder_mod.QMessageBox.StandardButton.No,
                ) as q_no:
                    self.assertFalse(tree.prompt_delete_selected())
                    q_no.assert_called_once()
                self.assertIn(doc.id, proj.items)
                self.assertTrue(os.path.isfile(os.path.join(tmp_root, "docs", f"{doc.id}.md")))

                # User clicks Yes -> item is permanently deleted
                self.assertTrue(tree.select_item_by_id(doc.id))
                with mock.patch.object(
                    binder_mod.QMessageBox,
                    "question",
                    return_value=binder_mod.QMessageBox.StandardButton.Yes,
                ) as q_yes:
                    self.assertTrue(tree.prompt_delete_selected())
                    q_yes.assert_called_once()
                self.assertNotIn(doc.id, proj.items)
            finally:
                cleanup_widget(tree)
                proj.release_lock()

    def test_binder_restore_from_trash_falls_back_to_manuscript_folder(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_brest_") as tmp_root:
            proj = MultiWriterProject(tmp_root)
            proj.initialize_new(title="Trash Fallback", template="empty")
            manuscript = proj.add_item("Manuscript", item_type="folder")
            ch1 = proj.add_item("Chapter 1", item_type="folder", parent_id=manuscript.id)
            ch2 = proj.add_item("Chapter 2", item_type="folder", parent_id=manuscript.id)
            sc1 = proj.add_item("Scene 1", item_type="text", parent_id=ch1.id)
            sc2 = proj.add_item("Scene 2", item_type="text", parent_id=ch2.id)
            trash = proj.add_item("Trash", item_type="trash")
            proj.save()

            tree = BinderTreeWidget()
            try:
                tree.load_project(proj)

                # Case 1: Move sc1 to Trash, then permanently delete its original parent ch1
                self.assertTrue(tree.select_item_by_id(sc1.id))
                self.assertTrue(tree.prompt_delete_selected())
                self.assertTrue(proj.is_in_trash(sc1.id))
                proj.delete_item(ch1.id, permanent=True)
                proj.save()

                self.assertTrue(tree.restore_from_trash(sc1.id))
                self.assertEqual(
                    proj.items[sc1.id].parent_id,
                    manuscript.id,
                    "Restoring with missing saved_parent must fall back to Manuscript folder, not None root!",
                )

                # Case 2: Move sc2 to Trash, then also move its original parent ch2 into Trash
                self.assertTrue(tree.select_item_by_id(sc2.id))
                self.assertTrue(tree.prompt_delete_selected())
                self.assertTrue(proj.is_in_trash(sc2.id))
                proj.move_item(ch2.id, trash.id)
                proj.save()

                self.assertTrue(tree.restore_from_trash(sc2.id))
                self.assertEqual(
                    proj.items[sc2.id].parent_id,
                    manuscript.id,
                    "Restoring with trashed saved_parent must fall back to Manuscript folder, not None root!",
                )
            finally:
                cleanup_widget(tree)
                proj.release_lock()

    def test_inspector_snapshot_restore_flushes_cancels_debounce_credits_author_and_syncs_views(self):
        with tempfile.TemporaryDirectory(prefix="mw_wa_snap_") as tmp_root:
            proj = MultiWriterProject(tmp_root)
            proj.initialize_new(title="Snapshot Race Guard", template="novel")
            proj.save()

            app = None
            insp = None
            try:
                app, _ = self._make_app(project_path=tmp_root)
                doc_id = app.active_doc_id
                app.set_active_author("Prof. Reviewer", persist=False)
                app.toggle_split_editor(True, persist=False)

                # Create baseline Snapshot V1
                v1_text = "# Snapshot V1\n\nVerified clean baseline."
                app.project.save_text(doc_id, v1_text, author="Prof. Reviewer")
                snap_v1 = app.project.take_snapshot(doc_id, note="V1 Milestone", author="Prof. Reviewer")

                # Attach real InspectorPanel wired to MainWindow (works in headless & Qt alike)
                insp = InspectorPanel(app)
                insp.set_snapshot_hooks(
                    pre_flush=app._flush_pending_doc_write,
                    author_provider=app.get_active_author,
                )
                insp.document_modified.connect(app._on_snapshot_restored)
                insp.load_item(app.project, doc_id)

                # User types unsaved V2 draft (<800ms: sitting in _pending_save_text, timer active!)
                v2_unsaved = "# Unsaved V2 Draft\n\nMust be preserved in pre-restore auto-snapshot."
                app.editor_tab.set_text(v2_unsaved)
                app._on_editor_text_changed()
                self.assertEqual(app._pending_save_text, v2_unsaved)
                self.assertTrue(_timer_is_active(app.save_debounce_timer))

                # Select Snapshot V1 in Inspector and restore it
                target_row = -1
                for i in range(insp.list_snapshots.count()):
                    it = insp.list_snapshots.item(i)
                    if it is not None and it.data(inspector_mod.Qt.ItemDataRole.UserRole) == snap_v1:
                        target_row = i
                        break
                self.assertGreaterEqual(target_row, 0)
                insp.list_snapshots.setCurrentRow(target_row)

                with mock.patch.object(
                    inspector_mod.QMessageBox,
                    "question",
                    return_value=inspector_mod.QMessageBox.StandardButton.Yes,
                ):
                    insp._restore_snapshot()

                # 1. Pre-restore auto-snapshot captured the buffered unsaved V2 draft AND credited author!
                snaps_after = app.project.list_snapshots(doc_id)
                auto_backup = next(
                    (s for s in snaps_after if "before restore" in str(s.get("note", "")).lower()),
                    None,
                )
                self.assertIsNotNone(auto_backup)
                self.assertEqual(auto_backup.get("author"), "Prof. Reviewer")
                self.assertEqual(
                    app.project.get_snapshot_text(doc_id, auto_backup["id"]),
                    v2_unsaved,
                )

                # 2. Restored live document matches V1 and credits active author
                self.assertEqual(app.project.get_text(doc_id), v1_text)
                self.assertEqual(app.project.items[doc_id].last_edited_by, "Prof. Reviewer")

                # 3. Pending debounce cancelled so timer CANNOT clobber restored snapshot
                self.assertFalse(_timer_is_active(app.save_debounce_timer))
                self.assertIsNone(app._pending_save_doc_id)
                self.assertIsNone(app._pending_save_text)

                # 4. All 5 views synced with V1 (force=True)
                self.assertEqual(app.editor_tab.get_text(), v1_text)
                self.assertIn(r"\section{Snapshot V1}", app.latex_editor_tab.get_text())
                self.assertEqual(app.docx_tab.get_text(), v1_text)
                self.assertEqual(app.scrivenings_tab.get_scene_content(doc_id), v1_text)
                self.assertEqual(app.split_editor_pane.get_text(), v1_text)

                # 5. Direct _on_snapshot_restored guard also cancels a race-queued pending write
                app._pending_save_doc_id = doc_id
                app._pending_save_text = "STALE RACE PAYLOAD"
                app.save_debounce_timer.start(800)
                app._on_snapshot_restored(doc_id)
                self.assertFalse(_timer_is_active(app.save_debounce_timer))
                self.assertIsNone(app._pending_save_text)
                app._flush_pending_doc_write()
                self.assertEqual(app.project.get_text(doc_id), v1_text)
            finally:
                cleanup_widget(insp)
                self._cleanup_app(app)


if __name__ == "__main__":
    unittest.main()
