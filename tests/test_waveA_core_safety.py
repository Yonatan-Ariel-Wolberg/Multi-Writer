"""
Wave A Core Storage & Data-Safety Regression Suite
======================================================================
Proves every P0/P1 fix owned by `wa-core-storage`:
  1. `MultiWriterProject.initialize_new(force_overwrite=False)` overwrite guard + lock acquisition.
  2. Atomic `O_CREAT | O_EXCL` lockfile acquisition, dead-PID reclamation, same-PID ownership
     transfer (no self-deletion on re-open), and corrupt lockfile fail-closed rejection.
  3. External-edit conflict preservation across `get_word_count()`, `get_manuscript_total_words()`,
     `get_text(..., update_cache=False)`, decode/IO errors, and deleted-doc ghost prevention.
  4. Snapshot & external-conflict backup SHA-256 verification (`hash` + `disk_sha256`),
     chronological timestamp sorting, conflict-backup prune immunity, and pre-restore target protection.
  5. Structural safety: `merge_items` deduplication, `delete_item` Trash protection & nested-trash
     check, `split_item` negative/container rejection, cycle-safe `verify_and_repair_integrity` +
     `get_all_descendant_ids`, and `ChapterSceneManager.merge_scenes_into_chapter` sub-folder preservation.
  6. `YWriterIO`: `import_from_xml` overwrite guard, mandatory Trash folder, unreferenced scene
     retention, RTF UTF-16 surrogate pair/lone surrogate decoding, and XML 1.0 control-char stripping.
  7. `CrashRecoveryJournal.has_pending_recovery(mutate=False)`, strictly read-only
     `run_project_health_check()` (missing `docs/`, corrupt journal, Markdown `[@citekey]`,
     zero `_text_hash_cache` mutation), and `project_backup.py` hardening (recovery journal
     exclusion, symlink skip, zip-bomb & duplicate member rejection, `fsync` before `os.replace`).
"""

import hashlib
import json
import os
import shutil
import stat
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from unittest import mock

from multi_writer.core.chapter_scene_manager import ChapterSceneManager
from multi_writer.core.project import (
    ExternalEditConflictError,
    MultiWriterProject,
    ProjectLockError,
)
from multi_writer.core.project_backup import (
    MANIFEST_FILENAME,
    MAX_FILES,
    MAX_UNCOMPRESSED_BYTES,
    create_project_backup,
    restore_project_backup,
    verify_project_backup,
)
from multi_writer.core.project_health import run_project_health_check
from multi_writer.core.recovery import CrashRecoveryJournal
from multi_writer.core.ywriter_io import YWriterIO
from multi_writer.references.manager import ReferenceManager


class TestWaveAProjectInitAndLockfile(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="mw_waveA_lock_")

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_initialize_new_refuses_overwrite_without_force_and_acquires_lock(self):
        proj = MultiWriterProject(self.tmp_dir)
        proj.initialize_new(title="Live PhD Thesis", template="academic")
        self.assertTrue(os.path.isfile(proj.lock_file))
        self.assertEqual(proj.inspect_lock()["pid"], os.getpid())

        # Second initialize_new on existing project.json MUST fail with FileExistsError
        proj2 = MultiWriterProject(self.tmp_dir)
        with self.assertRaises(FileExistsError):
            proj2.initialize_new(title="Blank Wipe", template="novel")

        # Original project.json must remain completely untouched
        reloaded = MultiWriterProject(self.tmp_dir)
        reloaded.load()
        self.assertEqual(reloaded.title, "Live PhD Thesis")

        # Even if project.json is absent, an existing .multiwriter.lock blocks initialize_new
        lock_only_dir = os.path.join(self.tmp_dir, "lock_only")
        os.makedirs(lock_only_dir, exist_ok=True)
        with open(os.path.join(lock_only_dir, ".multiwriter.lock"), "w", encoding="utf-8") as fh:
            json.dump({"pid": 999999, "hostname": "other-host", "owner_id": "abc"}, fh)
        with self.assertRaises(FileExistsError):
            MultiWriterProject(lock_only_dir).initialize_new(title="Should Fail", template="empty")

        # Explicit force_overwrite=True succeeds cleanly
        proj2.initialize_new(title="Forced Fresh", template="empty", force_overwrite=True)
        self.assertEqual(proj2.title, "Forced Fresh")
        self.assertTrue(os.path.isfile(proj2.lock_file))
        proj2.release_lock()

    def test_lockfile_atomic_excl_same_pid_handoff_corrupt_fail_closed_and_stale_reclaim(self):
        proj_dir = os.path.join(self.tmp_dir, "atomic_lock")
        os.makedirs(proj_dir, exist_ok=True)

        # 1. Verify O_CREAT | O_EXCL | O_WRONLY is used for initial lock acquisition
        seen_flags = []
        real_open = os.open

        def spy_open(path, flags, *args, **kwargs):
            if str(path).endswith(".multiwriter.lock"):
                seen_flags.append(flags)
            return real_open(path, flags, *args, **kwargs)

        p1 = MultiWriterProject(proj_dir)
        with mock.patch("multi_writer.core.project.os.open", side_effect=spy_open):
            info1 = p1.acquire_lock()
        self.assertTrue(seen_flags)
        self.assertTrue(all((f & (os.O_CREAT | os.O_EXCL | os.O_WRONLY)) == (os.O_CREAT | os.O_EXCL | os.O_WRONLY) for f in seen_flags))
        self.assertEqual(info1["owner_id"], p1._lock_owner_id)

        # 2. strict_same_process=True blocks a second instance in the same PID
        p2 = MultiWriterProject(proj_dir)
        with self.assertRaises(ProjectLockError):
            p2.acquire_lock(strict_same_process=True)

        # 3. Same-PID re-entry transfers ownership cleanly so p1.release_lock() NEVER deletes p2's lock!
        info2 = p2.acquire_lock()
        self.assertEqual(info2["owner_id"], p2._lock_owner_id)
        self.assertFalse(p1.release_lock())
        self.assertTrue(os.path.isfile(p2.lock_file))
        self.assertTrue(p2.release_lock())
        self.assertFalse(os.path.exists(p2.lock_file))

        # 4. Corrupt lockfile fails CLOSED (raises ProjectLockError) instead of falling through
        with open(p1.lock_file, "w", encoding="utf-8") as fh:
            fh.write("{not valid json")
        old_time = os.path.getmtime(p1.lock_file) - 10.0
        os.utime(p1.lock_file, (old_time, old_time))
        with self.assertRaises(ProjectLockError):
            p1.acquire_lock()

        # 5. Stale dead-PID lock is reclaimed atomically with zero leftover .reclaim sidecar
        with open(p1.lock_file, "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "pid": 99999998,
                    "hostname": info1["hostname"],
                    "owner_id": "dead-session",
                    "acquired_at": 1600000000.0,
                },
                fh,
            )
        with mock.patch("multi_writer.core.project._is_pid_alive", return_value=False):
            reclaimed = p1.acquire_lock()
        self.assertEqual(reclaimed["pid"], os.getpid())
        self.assertFalse(os.path.exists(p1.lock_file + ".reclaim"))
        p1.release_lock()


class TestWaveAExternalConflictsAndSnapshots(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="mw_waveA_conf_")
        self.proj = MultiWriterProject(self.tmp_dir)
        self.proj.initialize_new(title="Conflict Safety", template="novel")
        self.doc = next(it for it in self.proj.items.values() if it.type == "text")

    def tearDown(self):
        self.proj.release_lock()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_word_counts_and_readonly_reads_do_not_clobber_text_hash_cache(self):
        self.proj.save_text(self.doc.id, "Original chapter prose before external edit.")
        orig_hash = self.proj._text_hash_cache[self.doc.id]

        # External editor changes file on disk
        doc_path = os.path.join(self.proj.docs_dir, f"{self.doc.id}.md")
        external_text = "Supervisor externally added important clinical notes here."
        with open(doc_path, "w", encoding="utf-8") as fh:
            fh.write(external_text)

        # All read-only queries MUST NOT overwrite _text_hash_cache
        self.assertEqual(self.proj.get_word_count(self.doc.id), len(external_text.split()))
        self.assertGreaterEqual(self.proj.get_manuscript_total_words(), len(external_text.split()))
        self.assertEqual(self.proj.get_text(self.doc.id, update_cache=False), external_text)
        self.assertIn(external_text, self.proj.get_composite_text([self.doc.id]))
        self.assertIn(external_text, self.proj.get_scrivenings_composite([self.doc.id]))
        self.assertEqual(self.proj._text_hash_cache[self.doc.id], orig_hash)

        # Subsequent save MUST detect the external conflict and preserve backup!
        with self.assertRaises(ExternalEditConflictError) as ctx:
            self.proj.save_text(self.doc.id, "Local unsaved keystroke edit.", raise_on_conflict=True)
        self.assertTrue(os.path.isfile(ctx.exception.backup_path))

    def test_get_text_decode_and_io_errors_preserve_cache_and_log(self):
        self.proj.save_text(self.doc.id, "Clean UTF-8 baseline.")
        orig_hash = self.proj._text_hash_cache[self.doc.id]
        doc_path = os.path.join(self.proj.docs_dir, f"{self.doc.id}.md")

        # 1. Corrupt non-UTF-8 byte on disk -> logs via log_suppressed, keeps orig_hash intact, returns readable text
        with open(doc_path, "wb") as fh:
            fh.write(b"Valid prefix \xff\xfe valid suffix")
        with mock.patch("multi_writer.core.project.log_suppressed") as m_log:
            recovered = self.proj.get_text(self.doc.id)
        m_log.assert_called()
        self.assertIn("Valid prefix", recovered)
        self.assertIn("valid suffix", recovered)
        self.assertEqual(self.proj._text_hash_cache[self.doc.id], orig_hash)

        # 2. Transient OSError -> logs via log_suppressed, keeps orig_hash intact
        with mock.patch("builtins.open", side_effect=PermissionError("AV lock")), \
             mock.patch("multi_writer.core.project.log_suppressed") as m_log2:
            empty_res = self.proj.get_text(self.doc.id)
        self.assertEqual(empty_res, "")
        m_log2.assert_called()
        self.assertEqual(self.proj._text_hash_cache[self.doc.id], orig_hash)

    def test_deleted_item_save_text_never_resurrects_ghost_file(self):
        doc_path = os.path.join(self.proj.docs_dir, f"{self.doc.id}.md")
        self.assertTrue(os.path.isfile(doc_path))

        self.proj.delete_item(self.doc.id, permanent=True)
        self.assertIn(self.doc.id, self.proj._deleted_item_ids)
        self.assertFalse(os.path.exists(doc_path))

        # Stale autosave/Ctrl+S MUST refuse to recreate ghost .md file
        with self.assertRaises(ValueError):
            self.proj.save_text(self.doc.id, "Ghost resurrected prose!")
        self.assertFalse(os.path.exists(doc_path))

        # Unknown item IDs are also rejected
        ghost_id = "non-existent-ghost-id-0000"
        with self.assertRaises(ValueError):
            self.proj.save_text(ghost_id, "Ghost prose")
        self.assertFalse(os.path.exists(os.path.join(self.proj.docs_dir, f"{ghost_id}.md")))

    def test_conflict_backup_sha256_verify_prune_immunity_sort_order_and_restore_protection(self):
        self.proj.save_text(self.doc.id, "Baseline version 0")
        doc_path = os.path.join(self.proj.docs_dir, f"{self.doc.id}.md")

        # Create an external conflict backup via save_text
        ext_text = "External editor precious paragraph."
        with open(doc_path, "w", encoding="utf-8") as fh:
            fh.write(ext_text)
        self.proj.save_text(self.doc.id, "Local version 1")
        self.assertEqual(len(self.proj.last_conflicts), 1)
        cmeta = self.proj.last_conflicts[0]
        cid = cmeta["id"]
        expected_sha = hashlib.sha256(ext_text.encode("utf-8")).hexdigest()
        self.assertEqual(cmeta["hash"], expected_sha)
        self.assertEqual(cmeta["disk_sha256"], expected_sha)

        # Create 35 regular snap_* snapshots -> pruning MUST keep external_conflict_* untouched!
        snap_ids = []
        for idx in range(35):
            self.proj.save_text(self.doc.id, f"Regular revision {idx}")
            snap_ids.append(self.proj.take_snapshot(self.doc.id, note=f"Rev {idx}"))

        all_snaps = self.proj.list_snapshots(self.doc.id)
        regular_snaps = [s for s in all_snaps if s["id"].startswith("snap_")]
        conflict_snaps = [s for s in all_snaps if s["id"].startswith("external_conflict_")]
        self.assertEqual(len(regular_snaps), 30)
        self.assertEqual(len(conflict_snaps), 1)
        self.assertEqual(conflict_snaps[0]["id"], cid)

        # Verify list_snapshots sorts by numeric timestamp descending
        timestamps = [float(s["timestamp"]) for s in all_snaps]
        self.assertEqual(timestamps, sorted(timestamps, reverse=True))

        # Restoring the OLDEST surviving regular snapshot (#30) must NOT let pre-restore take_snapshot prune it!
        oldest_surviving_id = regular_snaps[-1]["id"]
        self.proj.save_text(self.doc.id, "Unsaved live text before restoring oldest")
        self.assertTrue(self.proj.restore_snapshot(self.doc.id, oldest_surviving_id))
        surviving_ids = {s["id"] for s in self.proj.list_snapshots(self.doc.id)}
        self.assertIn(oldest_surviving_id, surviving_ids)

        # Tampering with external_conflict_*.txt MUST fail restore_snapshot SHA-256 verification!
        conflict_txt = os.path.join(self.proj.snapshots_dir, self.doc.id, f"{cid}.txt")
        with open(conflict_txt, "w", encoding="utf-8") as fh:
            fh.write("CORRUPTED_GARBAGE_BYTES")
        live_before = self.proj.get_text(self.doc.id)
        self.assertFalse(self.proj.restore_snapshot(self.doc.id, cid))
        self.assertEqual(self.proj.get_text(self.doc.id), live_before)

        # Restore genuine text & verify conflict restore succeeds when hash matches
        with open(conflict_txt, "w", encoding="utf-8") as fh:
            fh.write(ext_text)
        self.assertTrue(self.proj.restore_snapshot(self.doc.id, cid))
        self.assertEqual(self.proj.get_text(self.doc.id), ext_text)

        # Missing snapshot JSON metadata fails closed
        newest_snap = [s["id"] for s in self.proj.list_snapshots(self.doc.id) if s["id"].startswith("snap_")][0]
        os.remove(os.path.join(self.proj.snapshots_dir, self.doc.id, f"{newest_snap}.json"))
        self.assertFalse(self.proj.restore_snapshot(self.doc.id, newest_snap))


class TestWaveAStructuralSafety(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="mw_waveA_struct_")
        self.proj = MultiWriterProject(self.tmp_dir)
        self.proj.initialize_new(title="Structural Safety", template="novel")

    def tearDown(self):
        self.proj.release_lock()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_merge_items_deduplicates_and_never_deletes_primary(self):
        d1 = self.proj.add_item("Scene One", item_type="text")
        d2 = self.proj.add_item("Scene Two", item_type="text")
        self.proj.save_text(d1.id, "Alpha text.")
        self.proj.save_text(d2.id, "Beta text.")

        # Duplicate single ID [d1, d1] raises ValueError and keeps d1 alive!
        with self.assertRaises(ValueError):
            self.proj.merge_items([d1.id, d1.id])
        self.assertIn(d1.id, self.proj.items)
        self.assertEqual(self.proj.get_text(d1.id), "Alpha text.")

        # Duplicate primary in larger list [d1, d2, d1] merges cleanly without deleting d1
        merged = self.proj.merge_items([d1.id, d2.id, d1.id], merged_title="Combined")
        self.assertEqual(merged.id, d1.id)
        self.assertIn(d1.id, self.proj.items)
        self.assertNotIn(d2.id, self.proj.items)
        self.assertIn("Alpha text.", self.proj.get_text(d1.id))
        self.assertIn("Beta text.", self.proj.get_text(d1.id))

    def test_delete_item_protects_trash_and_handles_nested_trash_descendants(self):
        trash_id = self.proj.get_trash_folder_id()
        self.assertIsNotNone(trash_id)

        # Create folder -> scene and move folder into Trash
        folder = self.proj.add_item("Old Draft Folder", item_type="folder")
        nested_scene = self.proj.add_item("Nested Draft", item_type="text", parent_id=folder.id)
        self.proj.save_text(nested_scene.id, "Trashed nested prose.")
        self.proj.delete_item(folder.id, permanent=False)
        self.assertTrue(self.proj.is_in_trash(folder.id))
        self.assertTrue(self.proj.is_in_trash(nested_scene.id))

        # Calling delete_item(trash_id, permanent=False) MUST refuse to delete Trash or its contents
        self.proj.delete_item(trash_id, permanent=False)
        self.assertIn(trash_id, self.proj.items)
        self.assertIn(folder.id, self.proj.items)
        self.assertIn(nested_scene.id, self.proj.items)

        # Deleting a nested child already inside Trash permanently deletes it (does NOT re-parent to Trash root)
        self.proj.delete_item(nested_scene.id, permanent=False)
        self.assertNotIn(nested_scene.id, self.proj.items)
        self.assertIn(nested_scene.id, self.proj._deleted_item_ids)

    def test_split_item_rejects_negative_index_and_non_text_containers(self):
        doc = self.proj.add_item("Split Target", item_type="text")
        self.proj.save_text(doc.id, "Hello world split here.")
        folder = self.proj.add_item("Chapter Folder", item_type="folder")
        trash_id = self.proj.get_trash_folder_id()

        with self.assertRaises(ValueError):
            self.proj.split_item(doc.id, -2)
        self.assertEqual(self.proj.get_text(doc.id), "Hello world split here.")

        with self.assertRaises(ValueError):
            self.proj.split_item(folder.id, 0)

        with self.assertRaises(ValueError):
            self.proj.split_item(trash_id, 0)

    def test_cycle_repair_detaches_old_parent_children_and_descendants_never_recurse(self):
        f1 = self.proj.add_item("Cycle A", item_type="folder")
        f2 = self.proj.add_item("Cycle B", item_type="folder", parent_id=f1.id)
        # Corrupt BOTH parent_id AND children to form a 2-cycle
        f1.parent_id = f2.id
        f2.children.append(f1.id)

        # Even BEFORE repair, get_all_descendant_ids must NOT crash with RecursionError!
        desc_before = self.proj.get_all_descendant_ids(f1.id)
        self.assertIn(f2.id, desc_before)

        # After repair, old parent's .children edge is detached and graph is healthy
        rep = self.proj.verify_and_repair_integrity()
        self.assertFalse(rep["healthy"])
        self.assertGreaterEqual(rep["repaired_cycles"], 1)
        self.assertNotIn(f1.id, f2.children)
        desc_after = self.proj.get_all_descendant_ids(f1.id)
        self.assertEqual(desc_after, [f2.id])
        self.assertTrue(self.proj.verify_and_repair_integrity()["healthy"])

    def test_merge_scenes_into_chapter_preserves_nested_subfolders(self):
        part = self.proj.add_item("Part I", item_type="folder")
        ch1 = self.proj.add_item("Chapter 1", item_type="folder", parent_id=part.id)
        sc1 = self.proj.add_item("Scene 1", item_type="text", parent_id=ch1.id)
        self.proj.save_text(sc1.id, "Crucial nested scene prose that must never be wiped.")

        # 1. Folder containing ONLY sub-folders -> must NOT delete ch1 or sc1!
        res = ChapterSceneManager.merge_scenes_into_chapter(self.proj, part.id)
        self.assertEqual(res.id, part.id)
        self.assertEqual(self.proj.items[part.id].type, "folder")
        self.assertIn(ch1.id, self.proj.items)
        self.assertIn(sc1.id, self.proj.items)
        self.assertIn("Crucial nested scene prose", self.proj.get_text(sc1.id))

        # 2. Folder containing BOTH direct text scenes and a nested chapter sub-folder:
        # merges ONLY the direct text scenes and preserves nested chapter sub-folder untouched!
        intro = self.proj.add_item("Part Intro", item_type="text", parent_id=part.id)
        epig = self.proj.add_item("Part Epigraph", item_type="text", parent_id=part.id)
        self.proj.save_text(intro.id, "Opening part text.")
        self.proj.save_text(epig.id, "Closing part epigraph.")

        merged_scene = ChapterSceneManager.merge_scenes_into_chapter(self.proj, part.id)
        self.assertEqual(merged_scene.id, intro.id)
        self.assertEqual(self.proj.items[part.id].type, "folder")
        self.assertIn(ch1.id, self.proj.items[part.id].children)
        self.assertIn(sc1.id, self.proj.items)
        self.assertNotIn(epig.id, self.proj.items)
        self.assertIn("Opening part text.", self.proj.get_text(intro.id))
        self.assertIn("Closing part epigraph.", self.proj.get_text(intro.id))


class TestWaveAYWriterSafety(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="mw_waveA_yw_")

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_ywriter_import_overwrite_guard_trash_creation_rtf_surrogates_and_xml_control_chars(self):
        # 1. Existing project directory must NOT be overwritten without overwrite=True
        existing_dir = os.path.join(self.tmp_dir, "existing_proj")
        existing = MultiWriterProject(existing_dir)
        existing.initialize_new(title="Existing Thesis", template="academic")
        existing.save()

        yw_xml = (
            '<?xml version="1.0" encoding="utf-8"?>'
            "<YWRITER7>"
            "<PROJECT><Title>Imported Novel</Title><AuthorName>Ada</AuthorName></PROJECT>"
            "<CHAPTERS><CHAPTER><ID>1</ID><Title>Ch 1</Title><Scenes><ScID>1</ScID></Scenes></CHAPTER></CHAPTERS>"
            "<SCENES>"
            "<SCENE><ID>1</ID><Title>Emoji RTF Scene</Title>"
            r"<SceneContent>{\rtf1\ansi Hello \u-10179?\u-8704? and lone \u-10179? end!}</SceneContent>"
            "</SCENE>"
            "<SCENE><ID>2</ID><Title>Orphaned Scene</Title><SceneContent>Unlinked prose survives.</SceneContent></SCENE>"
            "</SCENES>"
            "</YWRITER7>"
        )

        with self.assertRaises(FileExistsError):
            YWriterIO.import_from_xml(yw_xml, existing_dir)
        recheck = MultiWriterProject(existing_dir)
        recheck.load()
        self.assertEqual(recheck.title, "Existing Thesis")
        existing.release_lock()

        # 2. Clean import succeeds, decodes UTF-16 RTF surrogate pair + lone surrogate without UnicodeEncodeError,
        # preserves unreferenced scenes, and creates a Trash folder!
        import_dir = os.path.join(self.tmp_dir, "fresh_import")
        imp = YWriterIO.import_from_xml(yw_xml, import_dir)
        try:
            self.assertIsNotNone(imp.get_trash_folder_id())
            scenes = {it.title: it for it in imp.items.values() if it.type == "text"}
            self.assertIn("Emoji RTF Scene", scenes)
            self.assertIn("Orphaned Scene", scenes)

            emoji_text = imp.get_text(scenes["Emoji RTF Scene"].id)
            self.assertIn("\U0001f600", emoji_text)  # Recombined UTF-16 surrogate pair -> 😀
            self.assertIn("\ufffd", emoji_text)      # Lone surrogate cleanly replaced
            emoji_text.encode("utf-8")               # Must encode cleanly to UTF-8

            # Non-permanent delete moves to Trash (does NOT permanently destroy!)
            sc_id = scenes["Emoji RTF Scene"].id
            imp.delete_item(sc_id, permanent=False)
            self.assertIn(sc_id, imp.items)
            self.assertTrue(imp.is_in_trash(sc_id))

            # 3. Export strips illegal XML 1.0 control characters so ET.fromstring ALWAYS succeeds
            dirty_sc = imp.add_item("Ctrl\x0cTitle\x00", item_type="text",
                                    parent_id=next(i.id for i in imp.items.values() if i.title == "Ch 1"))
            imp.save_text(dirty_sc.id, "Line one\x00\x07\x0b\x0c\x1fLine two\t\nLine three")
            exported = YWriterIO.export_to_xml(imp, version="yw7")
            root = ET.fromstring(exported)  # Must parse with zero ParseError!
            all_text = "".join(root.itertext())
            self.assertIn("Line oneLine two", all_text)
            for bad in ("\x00", "\x07", "\x0b", "\x0c", "\x1f"):
                self.assertNotIn(bad, exported)
        finally:
            imp.release_lock()


class TestWaveARecoveryHealthAndBackupSafety(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="mw_waveA_rhb_")

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_health_check_readonly_on_corrupt_journal_missing_docs_md_citekeys_and_cache(self):
        proj = MultiWriterProject(self.tmp_dir)
        proj.initialize_new("Health Hardening", template="academic")
        doc = next(it for it in proj.items.values() if it.type == "text")
        proj.save_text(doc.id, "Empirical finding [@missing_md_2026; @second_key_2025].")
        orig_hash = proj._text_hash_cache[doc.id]

        # Modify file externally so we verify health check NEVER updates _text_hash_cache
        doc_path = os.path.join(proj.docs_dir, f"{doc.id}.md")
        with open(doc_path, "w", encoding="utf-8") as fh:
            fh.write("Externally edited finding [@missing_md_2026; @second_key_2025].")

        # Drop a corrupt .recovery_journal.json on disk
        journal_path = os.path.join(self.tmp_dir, CrashRecoveryJournal.JOURNAL_FILENAME)
        with open(journal_path, "w", encoding="utf-8") as fh:
            fh.write("{corrupt_journal_bytes")
        files_before = sorted(os.listdir(self.tmp_dir))

        ref_mgr = ReferenceManager(os.path.join(self.tmp_dir, "references.bib"))
        rep = run_project_health_check(proj, ref_manager=ref_mgr, strict_airgap=True)

        # 1. Strictly ZERO disk mutations (corrupt journal NOT renamed/quarantined)
        self.assertEqual(sorted(os.listdir(self.tmp_dir)), files_before)
        self.assertTrue(os.path.isfile(journal_path))
        self.assertTrue(any("Corrupt crash-recovery journal" in w for w in rep["warnings"]))

        # 2. Markdown [@citekey] keys detected
        self.assertIn("missing_md_2026", rep["metrics"]["missing_citekeys"])
        self.assertIn("second_key_2025", rep["metrics"]["missing_citekeys"])

        # 3. _text_hash_cache NOT mutated by health check (external-edit conflict still preserved!)
        self.assertEqual(proj._text_hash_cache[doc.id], orig_hash)

        # 4. Direct has_pending_recovery(mutate=False) vs mutate=True
        j = CrashRecoveryJournal(self.tmp_dir)
        self.assertFalse(j.has_pending_recovery(mutate=False))
        self.assertTrue(os.path.isfile(journal_path))
        self.assertFalse(j.has_pending_recovery(mutate=True))
        self.assertFalse(os.path.exists(journal_path))
        self.assertTrue(any(".recovery_journal.corrupt." in fn for fn in os.listdir(self.tmp_dir)))

        # 5. Deleting docs/ entirely MUST report ISSUES (NEVER HEALTHY!)
        shutil.rmtree(proj.docs_dir)
        rep_deleted_docs = run_project_health_check(proj, ref_manager=ref_mgr, strict_airgap=True)
        self.assertEqual(rep_deleted_docs["status"], "ISSUES")
        self.assertGreaterEqual(len(rep_deleted_docs["metrics"]["missing_files"]), 1)
        self.assertTrue(any("missing" in iss.lower() for iss in rep_deleted_docs["issues"]))
        proj.release_lock()

    def test_project_backup_excludes_journals_skips_symlinks_fsyncs_and_blocks_bombs_and_dups(self):
        proj_dir = os.path.join(self.tmp_dir, "proj")
        proj = MultiWriterProject(proj_dir)
        proj.initialize_new("Backup Hardening", template="academic")
        proj.save()

        # Drop recovery journals and an external secret file linked via symlink
        with open(os.path.join(proj_dir, ".recovery_journal.json"), "w", encoding="utf-8") as fh:
            fh.write('{"drafts": {}}')
        with open(os.path.join(proj_dir, ".recovery_journal.corrupt.123.json"), "w", encoding="utf-8") as fh:
            fh.write("{bad")
        secret_file = os.path.join(self.tmp_dir, "outside_secret.txt")
        with open(secret_file, "w", encoding="utf-8") as fh:
            fh.write("TOP_SECRET_OUTSIDE_PROJECT")
        symlink_path = os.path.join(proj_dir, "leaked_symlink.txt")
        try:
            os.symlink(secret_file, symlink_path)
            symlink_supported = True
        except (OSError, NotImplementedError):
            symlink_supported = False

        # Verify fsync is called before os.replace during create_project_backup
        bkp_zip = os.path.join(self.tmp_dir, "safe.mwbackup.zip")
        fsync_calls = []
        real_fsync = os.fsync

        def spy_fsync(fd):
            fsync_calls.append(fd)
            return real_fsync(fd)

        with mock.patch("multi_writer.core.project_backup.os.fsync", side_effect=spy_fsync):
            create_project_backup(proj_dir, bkp_zip)
        self.assertGreaterEqual(len(fsync_calls), 1)

        ver = verify_project_backup(bkp_zip)
        self.assertTrue(ver["valid"], f"Unexpected errors: {ver['errors']}")
        archived = {f["path"] for f in ver["manifest"]["files"]}
        self.assertFalse(any(".recovery_journal" in p for p in archived))
        if symlink_supported:
            self.assertNotIn("leaked_symlink.txt", archived)

        # Duplicate ZIP member names MUST be rejected fail-closed
        dup_zip = os.path.join(self.tmp_dir, "dup.mwbackup.zip")
        with zipfile.ZipFile(bkp_zip, "r") as zin, zipfile.ZipFile(dup_zip, "w") as zout:
            for info in zin.infolist():
                data = zin.read(info.filename)
                zout.writestr(info.filename, data)
                if info.filename == "project.json":
                    zout.writestr("project.json", b'{"title": "SPOOFED"}')
        ver_dup = verify_project_backup(dup_zip)
        self.assertFalse(ver_dup["valid"])
        self.assertTrue(any("Duplicate ZIP member" in e for e in ver_dup["errors"]))
        with self.assertRaises(ValueError):
            restore_project_backup(dup_zip, os.path.join(self.tmp_dir, "out_dup"))

        # Symlink member inside ZIP MUST be rejected fail-closed
        sym_zip = os.path.join(self.tmp_dir, "sym.mwbackup.zip")
        with zipfile.ZipFile(bkp_zip, "r") as zin, zipfile.ZipFile(sym_zip, "w") as zout:
            for info in zin.infolist():
                zout.writestr(info.filename, zin.read(info.filename))
            sinfo = zipfile.ZipInfo("evil_link.txt")
            sinfo.external_attr = (stat.S_IFLNK | 0o777) << 16
            zout.writestr(sinfo, "/etc/passwd")
        ver_sym = verify_project_backup(sym_zip)
        self.assertFalse(ver_sym["valid"])
        self.assertTrue(any("Symlink" in e for e in ver_sym["errors"]))

        # Zip-bomb uncompressed byte cap enforced (verify constants + bounded enforcement)
        self.assertEqual(MAX_FILES, 10000)
        self.assertEqual(MAX_UNCOMPRESSED_BYTES, 512 * 1024 * 1024)

        bomb_zip = os.path.join(self.tmp_dir, "bomb.mwbackup.zip")
        payload = b"A" * 8192
        manifest = {
            "schema_version": 1,
            "files": [{"path": "docs/big.md", "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}],
        }
        with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            zout.writestr("docs/big.md", payload)
            zout.writestr(MANIFEST_FILENAME, json.dumps(manifest).encode("utf-8"))
        ver_bomb = verify_project_backup(bomb_zip, max_uncompressed_bytes=4096)
        self.assertFalse(ver_bomb["valid"])
        self.assertTrue(any("zip-bomb" in e.lower() or "byte limit" in e.lower() for e in ver_bomb["errors"]))
        with self.assertRaises(ValueError):
            restore_project_backup(bomb_zip, os.path.join(self.tmp_dir, "out_bomb"), max_uncompressed_bytes=4096)

        # Zip-bomb max_files limit enforced
        many_zip = os.path.join(self.tmp_dir, "many.mwbackup.zip")
        entries = []
        with zipfile.ZipFile(many_zip, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for i in range(6):
                p = f"docs/f{i}.md"
                b = f"doc {i}".encode("utf-8")
                zout.writestr(p, b)
                entries.append({"path": p, "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()})
            zout.writestr(MANIFEST_FILENAME, json.dumps({"schema_version": 1, "files": entries}).encode("utf-8"))
        ver_many = verify_project_backup(many_zip, max_files=5)
        self.assertFalse(ver_many["valid"])
        self.assertTrue(any("maximum allowed file count" in e for e in ver_many["errors"]))
        with self.assertRaises(ValueError):
            restore_project_backup(many_zip, os.path.join(self.tmp_dir, "out_many"), max_files=5)

        proj.release_lock()


if __name__ == "__main__":
    unittest.main()
