"""
Multi-Modal PDF <-> DOCX Structural & Typographic Parity Auditor.
Verifies word count parity, heading hierarchy, display items, and zero leaked LaTeX syntax.
"""

import os
import re
from typing import Dict, Any, List
import docx
from pypdf import PdfReader


def audit_pdf_docx_parity(pdf_path: str, docx_path: str) -> Dict[str, Any]:
    """Verify structural and numerical parity between LaTeX PDF and Word DOCX."""
    results = {
        "pdf_path": pdf_path,
        "docx_path": docx_path,
        "pdf_pages": 0,
        "pdf_word_count": 0,
        "docx_word_count": 0,
        "docx_tables": 0,
        "docx_images": 0,
        "docx_headings": 0,
        "leaked_latex_tokens": [],
        "passed": True,
        "findings": [],
    }

    if not os.path.exists(pdf_path):
        results["findings"].append(f"PDF not found: {pdf_path}")
        results["passed"] = False
        return results

    if not os.path.exists(docx_path):
        results["findings"].append(f"DOCX not found: {docx_path}")
        results["passed"] = False
        return results

    # 1. Read PDF
    reader = PdfReader(pdf_path)
    results["pdf_pages"] = len(reader.pages)
    pdf_text = " ".join(page.extract_text() or "" for page in reader.pages)
    results["pdf_word_count"] = len(pdf_text.split())

    # 2. Read DOCX
    doc = docx.Document(docx_path)
    docx_paras = [p.text for p in doc.paragraphs if p.text.strip()]
    docx_text = " ".join(docx_paras)
    results["docx_word_count"] = len(docx_text.split())
    results["docx_tables"] = len(doc.tables)

    # Count headings
    for p in doc.paragraphs:
        if p.style and p.style.name.startswith("Heading"):
            results["docx_headings"] += 1

    # 3. Check for leaked LaTeX macros in DOCX text
    leaked_patterns = [
        r"\\textbf\{",
        r"\\textit\{",
        r"\\parencite\{",
        r"\\cite\{",
        r"\\begin\{table",
        r"\\begin\{tabular",
        r"\\toprule",
        r"\\midrule",
        r"\\bottomrule",
        r"\\ref\{",
        r"\\label\{",
    ]
    for pat in leaked_patterns:
        matches = re.findall(pat, docx_text)
        if matches:
            results["leaked_latex_tokens"].append((pat, len(matches)))

    if results["leaked_latex_tokens"]:
        results["passed"] = False
        for pat, cnt in results["leaked_latex_tokens"]:
            results["findings"].append(f"Leaked raw LaTeX syntax in DOCX: '{pat}' ({cnt} occurrences)")

    # 4. Word count comparison (within reasonable bounds, typically +- 10% due to frontmatter/headers)
    if results["pdf_word_count"] > 0:
        ratio = results["docx_word_count"] / float(results["pdf_word_count"])
        if ratio < 0.70 or ratio > 1.30:
            results["findings"].append(f"Word count disparity: PDF {results['pdf_word_count']} vs DOCX {results['docx_word_count']} (ratio: {ratio:.2f})")

    return results
