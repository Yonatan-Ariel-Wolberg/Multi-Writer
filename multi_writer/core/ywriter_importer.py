"""
Multi-Writer — PersonaIndex: `.yw7`/`.yw8` Compatibility Re-Export Shim
==============================================================================
Module:       multi_writer.core.ywriter_importer
Layer:        Core — PersonaIndex (`.yw7`/`.yw8` Compatibility Shim)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only; delegates to `multi_writer.core.ywriter_io`

Purpose:
    Preserves legacy import paths (`multi_writer.core.ywriter_importer`) for
    callers migrating to `multi_writer.core.ywriter_io`, re-exporting
    `YWriterIO`, `YWriterImporter`, and `YWriterExporter`.

Security & Rootless Invariants:
    - Pure re-export shim with zero runtime state or side effects; inherits
      full XXE/DOCTYPE rejection and atomic write guards from `ywriter_io`.

Key Exports:
    - `YWriterIO`, `YWriterImporter`, `YWriterExporter`
"""

# Maintain backwards-compatible public symbol surface for legacy imports
from .ywriter_io import YWriterIO, YWriterImporter, YWriterExporter

__all__ = ["YWriterIO", "YWriterImporter", "YWriterExporter"]
