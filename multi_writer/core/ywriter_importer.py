"""
Multi-Writer — yWriter 7 & 8 Compatibility Re-Export Shim
======================================================================
Module:       multi_writer.core.ywriter_importer
Layer:        Core
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib only (delegates to multi_writer.core.ywriter_io)

Purpose:
    Preserves legacy import paths (`multi_writer.core.ywriter_importer`) for
    callers and test suites migrating to the consolidated `ywriter_io` engine.
    Re-exports `YWriterIO`, `YWriterImporter`, and `YWriterExporter` without
    duplicating XML parsing or serialization logic.

Key Invariants & Design Notes:
    - Pure re-export facade with explicit `__all__`; introduces zero runtime
      state, side effects, or additional dependencies.
    - All XXE/DOCTYPE protections and atomic write guarantees live in
      `multi_writer.core.ywriter_io`.
"""

# Maintain backwards-compatible public symbol surface for legacy imports
from .ywriter_io import YWriterIO, YWriterImporter, YWriterExporter

__all__ = ["YWriterIO", "YWriterImporter", "YWriterExporter"]
