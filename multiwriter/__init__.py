"""
Multi-Writer — Dual-Engine Academic Compiler Package Root
======================================================================
Module:       multiwriter
Layer:        Dual-Engine Compiler
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (importlib, typing); lazy-loads parser/docx/auditor

Purpose:
    Public package facade for the Dual-Engine Academic Authoring & Formatting
    Framework enforcing structural and typographic parity between Overleaf LaTeX
    PDFs and native ISO/IEC 29500 Microsoft Word OpenXML (.docx) manuscripts.

Key Invariants & Design Notes:
    - Uses PEP 562 module `__getattr__` lazy exports (`_LAZY_EXPORTS`) so
      importing `multiwriter` avoids pulling heavy `lxml`/`python-docx`/`pypdf`
      dependencies until a caller accesses `DocxBuilder` or an auditor.
    - Caches resolved symbols in `globals()` on first access for O(1) lookups.
"""

import importlib
from typing import Any, List

__version__ = "1.4.0"
__author__ = "Yonatan Ariel Wolberg"

# PEP 562 lazy export table: defers heavy python-docx/lxml/pypdf imports on cold startup
_LAZY_EXPORTS = {
    "DocxBuilder": ("multiwriter.docx_engine.builder", "DocxBuilder"),
    "parse_latex_document": ("multiwriter.parser.latex_ast", "parse_latex_document"),
    "audit_openxml_compliance": ("multiwriter.auditor.openxml_compliance", "audit_openxml_compliance"),
    "audit_pdf_docx_parity": ("multiwriter.auditor.pdf_docx_parity", "audit_pdf_docx_parity"),
}

__all__ = list(_LAZY_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    if name in _LAZY_EXPORTS:
        mod_path, attr = _LAZY_EXPORTS[name]
        module = importlib.import_module(mod_path)
        val = getattr(module, attr)
        # Memoize on module globals so subsequent attribute accesses bypass __getattr__
        globals()[name] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> List[str]:
    return sorted(set(list(globals().keys()) + __all__))
