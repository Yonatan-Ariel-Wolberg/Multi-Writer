"""
Multi-Writer — Unified Dual-Engine LaTeX PDF & Word DOCX Compiler Facade
======================================================================
Module:       multi_writer.export.dual_engine
Layer:        Exporters
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: multiwriter.compiler, multiwriter.auditor.openxml_compliance

Purpose:
    Provides the single canonical internal entry point for `multi_writer` UI
    modules (`main_window.py`, `compile_dialog.py`) to invoke the dual-engine
    LaTeX AST / OOXML / OMML compiler and compliance auditor without scattering
    cross-package `multiwriter` imports across UI controllers.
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
