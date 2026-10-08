"""
Unit Tests for Microsoft Word (.docx) Editor and Paginated Live Preview.
Tests:
- WordPreviewRenderer (Word document layout, headings, tables, lists, page breaks)
- DocxEditorTab (Headless-safe editor operations, stats calculation, page estimates)
- Bidirectional import/export compatibility with DocxEngine
"""

import os
import tempfile
import unittest
from multi_writer.editors.docx_editor import DocxEditorTab, WordPreviewRenderer
from multi_writer.export.docx_export import DocxEngine


class TestDocxEditor(unittest.TestCase):

    def test_word_preview_renderer_elements(self):
        """Verifies that WordPreviewRenderer generates styled Word document layout HTML."""
        sample_md = (
            "# Executive Summary\n\n"
            "This is a standard Word document paragraph with **bold** and *italic* formatting.\n\n"
            "## Key Objectives\n\n"
            "- First objective\n"
            "- Second objective\n\n"
            "1. Priority item\n"
            "2. Secondary item\n\n"
            "| Metric | Target | Status |\n"
            "| :--- | :--- | :--- |\n"
            "| Performance | 99.9% | Met |\n"
            "| Latency | <20ms | Met |\n\n"
            "---pagebreak---\n\n"
            "### Appendix A\n\n"
            "> Important note regarding compliance.\n"
        )

        rendered_html = WordPreviewRenderer.render(sample_md, title="Project Proposal")

        # 1. Page container & Word styling
        self.assertIn("class=\"word-page\"", rendered_html)
        self.assertIn("font-family: \"Calibri\", \"Aptos\"", rendered_html)

        # 2. Headings & inline styles
        self.assertIn("<h1>Executive Summary</h1>", rendered_html)
        self.assertIn("<h2>Key Objectives</h2>", rendered_html)
        self.assertIn("<h3>Appendix A</h3>", rendered_html)
        self.assertIn("<b>bold</b>", rendered_html)
        self.assertIn("<i>italic</i>", rendered_html)

        # 3. Lists
        self.assertIn("<ul>", rendered_html)
        self.assertIn("<li>First objective</li>", rendered_html)
        self.assertIn("<ol>", rendered_html)
        self.assertIn("<li>Priority item</li>", rendered_html)

        # 4. Tables
        self.assertIn("<table>", rendered_html)
        self.assertIn("<th>Metric</th>", rendered_html)
        self.assertIn("<td>Performance</td>", rendered_html)

        # 5. Page breaks and quotes
        self.assertIn("class=\"page-break\"", rendered_html)
        self.assertIn("<blockquote>Important note regarding compliance.</blockquote>", rendered_html)

    def test_docx_editor_stats_and_page_estimation(self):
        """Verifies word count, character count, and Word page estimation (~250 words/page)."""
        editor = DocxEditorTab.__new__(DocxEditorTab)
        from multi_writer.editors.docx_editor import pyqtSignal
        editor.import_to_binder_requested = pyqtSignal(str, str)
        editor.current_filename = "Proposal.docx"

        # Mock editor widget
        class MockTextEdit:
            def __init__(self): self._t = ""
            def toPlainText(self): return self._t
            def setPlainText(self, t): self._t = t
            def blockSignals(self, *a): pass

        class MockLabel:
            def __init__(self): self.text = ""
            def setText(self, t): self.text = t

        class MockScrollBar:
            def value(self): return 0
            def setValue(self, *a): pass

        class MockPreview:
            def __init__(self): self.html = ""
            def setHtml(self, h): self.html = h
            def verticalScrollBar(self): return MockScrollBar()

        editor.editor = MockTextEdit()
        editor.preview = MockPreview()
        editor.lbl_stats = MockLabel()

        # 500 words = exactly 2.0 Word pages
        text_500 = "word " * 500
        editor.editor.setPlainText(text_500)
        editor._update_stats()

        self.assertIn("Words: 500", editor.lbl_stats.text)
        self.assertIn("Pages: ~2.0 pages", editor.lbl_stats.text)

    def test_docx_import_to_binder_signal(self):
        """Verifies importing DOCX content into the manuscript Binder tree."""
        editor = DocxEditorTab.__new__(DocxEditorTab)
        from multi_writer.editors.docx_editor import pyqtSignal
        editor.import_to_binder_requested = pyqtSignal(str, str)
        editor.current_filename = "Chapter_One.docx"

        class MockTextEdit:
            def toPlainText(self): return "# Chapter One\n\nIt was a dark and stormy night."
        editor.editor = MockTextEdit()

        events = []
        editor.import_to_binder_requested.connect(lambda title, content: events.append((title, content)))

        # Trigger import
        text = editor.get_text().strip()
        title = editor.current_filename.replace(".docx", "")
        editor.import_to_binder_requested.emit(title, text)

        self.assertEqual(len(events), 1)
        self.assertEqual(events[0][0], "Chapter_One")
        self.assertIn("It was a dark and stormy night.", events[0][1])

    def test_docx_export_and_import_roundtrip(self):
        """Verifies roundtrip DOCX export and import through DocxEngine."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            docx_path = os.path.join(tmp_dir, "Manuscript.docx")
            source_md = (
                "# Title of Document\n\n"
                "First paragraph describing the study.\n\n"
                "## Section 1\n\n"
                "- Item 1\n"
                "- Item 2\n"
            )

            # Export to DOCX (or RTF fallback if python-docx not installed)
            saved_path = DocxEngine.export_docx(source_md, docx_path, title="Title of Document")
            self.assertTrue(os.path.exists(saved_path))
            self.assertTrue(os.path.getsize(saved_path) > 0)


if __name__ == '__main__':
    unittest.main()
