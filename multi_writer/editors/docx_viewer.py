"""
DOCX Document Editor and Importer Tab (Compatibility alias).
Re-exports the full-featured DocxEditorTab from multi_writer.editors.docx_editor.
"""

from .docx_editor import DocxEditorTab, WordPreviewRenderer

__all__ = ["DocxEditorTab", "WordPreviewRenderer"]
