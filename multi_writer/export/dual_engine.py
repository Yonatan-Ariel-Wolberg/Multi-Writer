"""
Multi-Writer — Typeset Studio & Folio Canvas: Dual-Engine Compiler Facade
==============================================================================
Module:       multi_writer.export.dual_engine
Layer:        Exporters — Typeset Studio <-> Folio Canvas Bridge
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: `multiwriter.compiler`, `multiwriter.auditor.openxml_compliance`

Purpose:
    Exposes the single canonical entry point for `multi_writer` UI controllers
    to invoke the dual-engine LaTeX PDF <-> native ISO/IEC 29500 `.docx`
    compiler, TeX engine discovery, and OpenXML compliance auditor.

Security & Rootless Invariants:
    - Pure facade keeping cross-package `multiwriter` coupling centralized;
      inherits full hardened `-no-shell-escape` and Zip-Bomb guards from
      `multiwriter.compiler`.

Key Exports:
    - `audit_openxml_compliance`, `compile_overleaf_docx`,
      `discover_tex_engines`, `dual_compile_and_certify`
"""

from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
from multiwriter.compiler import (
    compile_overleaf_docx,
    discover_tex_engines,
    dual_compile_and_certify,
)

__all__ = [
    "audit_openxml_compliance",
    "compile_overleaf_docx",
    "discover_tex_engines",
    "dual_compile_and_certify",
]
