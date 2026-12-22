"""
Multi-Writer — DOCX Editor Compatibility Re-Export Shim
======================================================================
Module:       multi_writer.editors.docx_viewer
Layer:        Editors
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: multi_writer.editors.docx_editor

Purpose:
    Preserves backwards-compatible import paths for legacy callers referencing
    `multi_writer.editors.docx_viewer` by re-exporting `DocxEditorTab` and
    `WordPreviewRenderer` from `multi_writer.editors.docx_editor`.

Key Invariants & Design Notes:
    - Pure re-export shim with zero runtime logic or side effects.
"""

from .docx_editor import DocxEditorTab, WordPreviewRenderer

__all__ = ["DocxEditorTab", "WordPreviewRenderer"]
