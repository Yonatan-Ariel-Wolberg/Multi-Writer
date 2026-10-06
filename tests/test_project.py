"""
Unit tests for core MultiWriterProject and Binder management.
"""

import os
import shutil
import tempfile
import unittest
from multi_writer.core.project import MultiWriterProject, BinderItem


class TestProject(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_initialize_novel_template(self):
        project = MultiWriterProject(self.test_dir)
        project.initialize_new(title="Test Novel", template="novel")

        self.assertEqual(project.title, "Test Novel")
        self.assertTrue(len(project.items) > 3)
        self.assertTrue(os.path.exists(project.meta_file))
        self.assertTrue(os.path.exists(project.binder_file))

        # Check for Manuscript folder
        titles = [item.title for item in project.items.values()]
        self.assertIn("Manuscript", titles)
        self.assertIn("Characters", titles)

    def test_initialize_academic_template(self):
        project = MultiWriterProject(self.test_dir)
        project.initialize_new(title="Research Paper", template="academic")

        titles = [item.title for item in project.items.values()]
        self.assertIn("1. Introduction", titles)
        self.assertIn("3. Methodology", titles)

    def test_document_lifecycle(self):
        project = MultiWriterProject(self.test_dir)
        project.initialize_new(title="Blank", template="blank")

        # Add document
        doc = project.add_item("My New Scene", item_type="text")
        project.save_text(doc.id, "It was a dark and stormy night.")

        self.assertEqual(project.get_text(doc.id), "It was a dark and stormy night.")
        self.assertEqual(project.get_word_count(doc.id), 7)

        # Save and Reload
        project.save()
        reloaded = MultiWriterProject(self.test_dir)
        reloaded.load()

        self.assertIn(doc.id, reloaded.items)
        self.assertEqual(reloaded.get_text(doc.id), "It was a dark and stormy night.")

    def test_snapshots(self):
        project = MultiWriterProject(self.test_dir)
        project.initialize_new(title="Snapshot Test", template="blank")

        doc = project.add_item("Scene 1", item_type="text")
        project.save_text(doc.id, "Version 1 content")

        snap_id = project.take_snapshot(doc.id, note="First Draft")
        snaps = project.list_snapshots(doc.id)
        self.assertEqual(len(snaps), 1)
        self.assertEqual(snaps[0]["note"], "First Draft")

        # Modify and restore
        project.save_text(doc.id, "Version 2 modified")
        self.assertEqual(project.get_text(doc.id), "Version 2 modified")

        project.restore_snapshot(doc.id, snap_id)
        self.assertEqual(project.get_text(doc.id), "Version 1 content")

    def test_composite_text_scrivenings(self):
        project = MultiWriterProject(self.test_dir)
        project.initialize_new(title="Composite Test", template="blank")

        d1 = project.add_item("Scene A", item_type="text")
        project.save_text(d1.id, "Paragraph A")
        d2 = project.add_item("Scene B", item_type="text")
        project.save_text(d2.id, "Paragraph B")

        composite = project.get_composite_text([d1.id, d2.id])
        self.assertIn("Paragraph A", composite)
        self.assertIn("Paragraph B", composite)
        self.assertIn("---", composite)

    def test_scrivenings_engine_two_way_roundtrip(self):
        project = MultiWriterProject(self.test_dir)
        project.initialize_new(title="Scrivenings Test", template="blank")

        s1 = project.add_item("Scene 1", item_type="text")
        project.save_text(s1.id, "Initial text for scene one.")
        s2 = project.add_item("Scene 2", item_type="text")
        project.save_text(s2.id, "Initial text for scene two.")

        # 1. Compose composite buffer
        composite = project.get_scrivenings_composite([s1.id, s2.id])
        self.assertIn("<!-- MW_SCENE_START", composite)
        self.assertIn(s1.id, composite)
        self.assertIn(s2.id, composite)

        # 2. Simulate editing both scenes in the composite buffer
        edited_composite = composite.replace(
            "Initial text for scene one.", "Updated text for scene one with new plot revelations."
        ).replace(
            "Initial text for scene two.", "Updated text for scene two with action."
        )

        # 3. Save composite buffer back
        res = project.save_scrivenings_composite(edited_composite)
        self.assertEqual(res["updated_count"], 2)

        # 4. Verify individual documents updated
        self.assertEqual(project.get_text(s1.id), "Updated text for scene one with new plot revelations.")
        self.assertEqual(project.get_text(s2.id), "Updated text for scene two with action.")

    def test_integrity_repair(self):
        project = MultiWriterProject(self.test_dir)
        project.initialize_new(title="Integrity Test", template="blank")

        f1 = project.add_item("Folder 1", item_type="folder")
        f2 = project.add_item("Folder 2", item_type="folder", parent_id=f1.id)

        # Introduce artificial circular reference
        f1.parent_id = f2.id

        # Introduce dangling child reference
        f1.children.append("non_existent_uuid_123")

        # Run integrity repair
        report = project.verify_and_repair_integrity()
        self.assertFalse(report["healthy"])
        self.assertTrue(report["repaired_cycles"] >= 1)
        self.assertTrue(report["repaired_dangling"] >= 1)

        # Re-run: should now be healthy
        clean_report = project.verify_and_repair_integrity()
        self.assertTrue(clean_report["healthy"])

    def test_snapshot_pruning_and_deduplication(self):
        project = MultiWriterProject(self.test_dir)
        project.initialize_new(title="Snapshot Test", template="blank")

        doc = project.add_item("Chapter", item_type="text")
        project.save_text(doc.id, "Constant content")

        snap1 = project.take_snapshot(doc.id, note="First")
        snap2 = project.take_snapshot(doc.id, note="Duplicate")

        # Identical content should reuse snapshot ID
        self.assertEqual(snap1, snap2)

        # Create multiple snapshots with different content
        for i in range(35):
            project.save_text(doc.id, f"Iteration {i}")
            project.take_snapshot(doc.id, note=f"Revision {i}")

        snaps = project.list_snapshots(doc.id)
        # Should be pruned to <= 30
        self.assertTrue(len(snaps) <= 30)

    def test_move_item_cycle_prevention(self):
        project = MultiWriterProject(self.test_dir)
        project.initialize_new(title="Cycle Test", template="blank")

        parent = project.add_item("Parent Folder", item_type="folder")
        child = project.add_item("Child Folder", item_type="folder", parent_id=parent.id)
        grandchild = project.add_item("Grandchild Folder", item_type="folder", parent_id=child.id)

        # 1. Moving an item into itself must be rejected
        with self.assertRaises(ValueError):
            project.move_item(parent.id, parent.id)

        # 2. Moving an ancestor into a descendant must be rejected
        with self.assertRaises(ValueError):
            project.move_item(parent.id, grandchild.id)

        with self.assertRaises(ValueError):
            project.move_item(parent.id, child.id)

        # 3. Moving a sibling or child to a legal parent succeeds
        other_folder = project.add_item("Other Folder", item_type="folder")
        project.move_item(grandchild.id, other_folder.id)
        self.assertEqual(grandchild.parent_id, other_folder.id)
        self.assertIn(grandchild.id, other_folder.children)
        self.assertNotIn(grandchild.id, child.children)
        self.assertTrue(project._dirty)


if __name__ == "__main__":
    unittest.main()

