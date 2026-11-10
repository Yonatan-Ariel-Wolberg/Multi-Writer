"""
Unit tests for the 4 critical remediation fixes:
1. Scrivener Edit Persistence (Corkboard synopsis & Outliner item changed)
2. True Air-Gap Purge & Offline Mermaid bundling (Zero CDN, local JS bundle)
3. Scroll Preservation in Live Preview updates
4. Read-Only SQLite connections with mode=ro URI to prevent locks
"""

import os
import sqlite3
import tempfile
import unittest
from multi_writer.core.project import MultiWriterProject
from multi_writer.references.manager import ReferenceManager
from multi_writer.editors.live_preview import PreviewRenderer


class TestRemediationFixes(unittest.TestCase):

    def test_scrivener_corkboard_and_outliner_edit_persistence(self):
        """Verifies that edits in Corkboard and Outliner update BinderItem attributes and persist."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            project = MultiWriterProject(tmp_dir)
            project.initialize_new(title="Persistence Test", template="academic")

            # Create test document
            doc_item = project.add_item("Chapter 1", item_type="document")
            doc_id = doc_item.id
            doc = project.items[doc_id]
            self.assertEqual(doc.title, "Chapter 1")
            self.assertEqual(doc.synopsis, "")

            # Test Outliner direct edits and persistence
            class MockSignal:
                def __init__(self): self._slots = []
                def connect(self, slot): self._slots.append(slot)
                def emit(self, *args, **kwargs):
                    for slot in self._slots: slot(*args, **kwargs)

            class MockOutliner:
                def __init__(self, p, d_id):
                    self.project = p
                    self.item_id_map = [d_id]
                    self.item_changed = MockSignal()
                def _on_item_changed(self, table_item):
                    from multi_writer.scrivener.outliner import OutlinerView
                    OutlinerView._on_item_changed(self, table_item)

            outliner = MockOutliner(project, doc_id)

            # Simulate editing Title (col 0)
            class MockTableItem:
                def __init__(self, row, col, text):
                    self._row = row
                    self._col = col
                    self._text = text
                def row(self): return self._row
                def column(self): return self._col
                def text(self): return self._text

            events = []
            outliner.item_changed.connect(lambda i_id, f, val: events.append((i_id, f, val)))

            outliner._on_item_changed(MockTableItem(0, 0, "Renamed Chapter 1"))
            self.assertEqual(doc.title, "Renamed Chapter 1")
            self.assertIn((doc_id, "title", "Renamed Chapter 1"), events)

            outliner._on_item_changed(MockTableItem(0, 1, "A thrilling opening"))
            self.assertEqual(doc.synopsis, "A thrilling opening")
            self.assertIn((doc_id, "synopsis", "A thrilling opening"), events)

            outliner._on_item_changed(MockTableItem(0, 2, "Revised"))
            self.assertEqual(doc.status, "Revised")
            self.assertIn((doc_id, "status", "Revised"), events)

            outliner._on_item_changed(MockTableItem(0, 3, "Plot Point"))
            self.assertEqual(doc.label, "Plot Point")
            self.assertIn((doc_id, "label", "Plot Point"), events)

            # Reload project from disk and verify persistence
            reloaded = MultiWriterProject(tmp_dir)
            reloaded.load()
            rel_doc = reloaded.items[doc_id]
            self.assertEqual(rel_doc.title, "Renamed Chapter 1")
            self.assertEqual(rel_doc.synopsis, "A thrilling opening")
            self.assertEqual(rel_doc.status, "Revised")
            self.assertEqual(rel_doc.label, "Plot Point")

            # Test Corkboard direct synopsis edits and persistence
            class MockCorkboard:
                def __init__(self, p):
                    self.project = p
                    self.synopsis_changed = MockSignal()
                    class _MockTimer:
                        def start(self, *a): pass
                    self.save_timer = _MockTimer()
                def _on_card_synopsis_changed(self, item_id, new_text):
                    from multi_writer.scrivener.corkboard import CorkboardView
                    CorkboardView._on_card_synopsis_changed(self, item_id, new_text)
                def _save_project(self):
                    from multi_writer.scrivener.corkboard import CorkboardView
                    CorkboardView._save_project(self)

            corkboard = MockCorkboard(reloaded)
            corkboard._on_card_synopsis_changed(doc_id, "Updated synopsis via index card")
            corkboard._save_project()

            # Verify persisted to disk
            reloaded2 = MultiWriterProject(tmp_dir)
            reloaded2.load()
            self.assertEqual(reloaded2.items[doc_id].synopsis, "Updated synopsis via index card")

    def test_airgap_purge_and_offline_mermaid_bundling(self):
        """Verifies zero external CDN references and local bundling of offline mermaid.min.js."""
        md = (
            "# Systems Architecture\n\n"
            "```mermaid\n"
            "graph TD\n"
            "    A[Input] --> B[Processing]\n"
            "    B --> C[Output]\n"
            "```\n"
        )
        rendered_html = PreviewRenderer.render(md, title="Architecture Diagram")

        # 1. No external CDN or web scripts
        self.assertNotIn("cdn.jsdelivr.net", rendered_html)
        self.assertNotIn("cdn.cloudflare.com", rendered_html)
        self.assertNotIn("cdnjs.cloudflare.com", rendered_html)
        self.assertNotIn('src="http', rendered_html)
        self.assertNotIn('href="http', rendered_html)
        self.assertNotIn('src="//', rendered_html)

        # 2. Local Mermaid JS is inlined
        self.assertIn("Offline Standalone Mermaid.js Engine for Multi-Writer", rendered_html)
        self.assertIn("window.mermaid = mermaid", rendered_html)
        self.assertIn('<pre class="mermaid">', rendered_html)

    def test_sqlite_readonly_uri_mode(self):
        """Verifies that ReferenceManager opens databases using mode=ro URI to prevent write lock collisions."""
        with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as f:
            db_path = f.name

        try:
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE test_data (id INT, val TEXT)")
            conn.execute("INSERT INTO test_data VALUES (1, 'initial')")
            conn.commit()
            conn.close()

            # Open via ReferenceManager's read-only connector
            ro_conn = ReferenceManager._connect_sqlite_ro(db_path)
            cur = ro_conn.cursor()
            cur.execute("SELECT val FROM test_data WHERE id=1")
            self.assertEqual(cur.fetchone()[0], 'initial')

            # Attempting to write must fail with OperationalError: attempt to write a readonly database
            with self.assertRaises(sqlite3.OperationalError):
                ro_conn.execute("INSERT INTO test_data VALUES (2, 'fail')")

            ro_conn.close()
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)

    def test_scroll_preservation_contract(self):
        """Verifies scroll preservation contract in markdown and latex live preview updates."""
        # 1. Verify JavaScript snippet in markdown_editor preserves scrollY
        import inspect
        from multi_writer.editors.markdown_editor import MarkdownEditor
        source = inspect.getsource(MarkdownEditor._update_preview)
        self.assertIn("window.scrollY", source)
        self.assertIn("window.scrollTo(0, scrollY)", source)
        self.assertIn("vbar.value()", source)
        self.assertIn("vbar.setValue(old_scroll)", source)

        # 2. Verify scrollbar value save/restore simulation
        class MockScrollBar:
            def __init__(self, val=150): self._val = val
            def value(self): return self._val
            def setValue(self, v): self._val = v

        bar = MockScrollBar(240)
        old_scroll = bar.value()
        # Simulate render / layout resetting scroll to 0
        bar.setValue(0)
        self.assertEqual(bar.value(), 0)
        # Restore
        bar.setValue(old_scroll)
        self.assertEqual(bar.value(), 240)

    def test_default_user_projects_dir_guaranteed_writable(self):
        """Verifies get_default_user_projects_dir returns a valid, writable path outside Program Files."""
        from multi_writer.core.project import get_default_user_projects_dir

        projects_dir = get_default_user_projects_dir()
        self.assertTrue(os.path.isdir(projects_dir), f"Directory {projects_dir} does not exist")
        # Ensure it is NOT inside Program Files on Windows
        self.assertNotIn("Program Files", os.path.abspath(projects_dir))
        
        # Test write permission
        test_file = os.path.join(projects_dir, ".mw_perm_test")
        try:
            with open(test_file, "w", encoding="utf-8") as f:
                f.write("test")
            self.assertTrue(os.path.isfile(test_file))
        finally:
            if os.path.exists(test_file):
                os.remove(test_file)

    def test_main_window_permission_error_fallback(self):
        """Verifies that PermissionError during project creation is handled with safe fallback."""
        from multi_writer.core.project import MultiWriterProject, get_default_user_projects_dir

        with tempfile.TemporaryDirectory() as tmp_dir:
            # Try creating a project in a simulated forbidden path
            forbidden_path = os.path.join(tmp_dir, "Forbidden", "Sub")
            
            # Make MultiWriterProject.initialize_new raise PermissionError for forbidden_path
            original_init = MultiWriterProject.initialize_new
            def mocked_init(p_self, *args, **kwargs):
                if "Forbidden" in p_self.root_dir:
                    raise PermissionError("[WinError 5] Access is denied: 'C:\\Program Files\\Multi-Writer\\My_Manuscript'")
                return original_init(p_self, *args, **kwargs)

            try:
                MultiWriterProject.initialize_new = mocked_init
                # Should not raise an unhandled exception, but fall back safely
                project = MultiWriterProject.create_with_fallback(forbidden_path, title="Test Protected")
                self.assertIsNotNone(project)
                self.assertNotIn("Forbidden", project.root_dir)
                self.assertTrue(os.path.exists(project.meta_file))
            finally:
                MultiWriterProject.initialize_new = original_init


if __name__ == '__main__':
    unittest.main()

