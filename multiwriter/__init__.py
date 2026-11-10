"""
Multi-Writer: Dual-Engine Academic Authoring & Formatting Framework.
Enforces 100% typographic and structural parity between LaTeX PDF (Overleaf)
and Native Microsoft Word OpenXML (.docx, ISO/IEC 29500).
"""

__version__ = "0.1.0"
__author__ = "Yonatan Ariel Wolberg"

from multiwriter.docx_engine.builder import DocxBuilder
from multiwriter.parser.latex_ast import parse_latex_document
from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
from multiwriter.auditor.pdf_docx_parity import audit_pdf_docx_parity

__all__ = [
    "DocxBuilder",
    "parse_latex_document",
    "audit_openxml_compliance",
    "audit_pdf_docx_parity",
]
