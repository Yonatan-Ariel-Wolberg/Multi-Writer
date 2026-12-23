"""
Multi-Writer — Typeset Studio & Folio Canvas: Dual-Engine Compiler Package Root
==============================================================================
Module:       multiwriter
Layer:        Dual-Engine Compiler — Typeset Studio <-> Folio Canvas
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`importlib`, `typing`); lazy-loads parser,
              `docx_engine`, and `auditor`

Purpose:
    Public package facade for Multi-Writer's Dual-Engine Academic Authoring &
    Formatting Framework enforcing structural and typographic parity between
    Typeset Studio LaTeX PDFs (`.tex`/`.zip`) and Folio Canvas ISO/IEC 29500
    `.docx` manuscripts.

Security & Rootless Invariants:
    - PEP 562 `__getattr__` lazy exports defer heavy `lxml`/`python-docx`/
      `pypdf` imports until requested and cache resolved symbols in `globals()`.

Key Exports:
    - Lazy re-exports of compiler, `DocxBuilder`, and compliance/parity auditors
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
