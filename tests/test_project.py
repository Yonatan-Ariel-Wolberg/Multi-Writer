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


if __name__ == "__main__":
    unittest.main()
