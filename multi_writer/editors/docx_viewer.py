"""
Multi-Writer — Folio Canvas: Editor Compatibility Re-Export Shim
==============================================================================
Module:       multi_writer.editors.docx_viewer
Layer:        Editors — Folio Canvas Compatibility Shim
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: `multi_writer.editors.docx_editor`

Purpose:
    Preserves backwards-compatible import paths for callers referencing
    `multi_writer.editors.docx_viewer` by re-exporting `DocxEditorTab` and
    `WordPreviewRenderer` from `multi_writer.editors.docx_editor`.

Security & Rootless Invariants:
    - Pure re-export shim introducing zero runtime state or side effects.

Key Exports:
    - `DocxEditorTab`, `WordPreviewRenderer`
"""

from .docx_editor import DocxEditorTab, WordPreviewRenderer

__all__ = ["DocxEditorTab", "WordPreviewRenderer"]
