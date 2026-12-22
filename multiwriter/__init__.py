"""
Multi-Writer: Dual-Engine Academic Authoring & Formatting Framework.
Enforces 100% typographic and structural parity between LaTeX PDF (Overleaf)
and Native Microsoft Word OpenXML (.docx, ISO/IEC 29500).
"""

import importlib
from typing import Any, List

__version__ = "0.1.0"
__author__ = "Yonatan Ariel Wolberg"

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
        globals()[name] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> List[str]:
    return sorted(set(list(globals().keys()) + __all__))
