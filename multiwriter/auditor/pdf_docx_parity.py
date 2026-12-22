"""
Multi-Writer — Multi-Modal PDF <-> DOCX Parity Auditor
======================================================================
Module:       multiwriter.auditor.pdf_docx_parity
Layer:        Dual-Engine Compiler
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (os, re, zipfile, xml.etree.ElementTree); pypdf

Purpose:
    Cross-audits a compiled Overleaf LaTeX PDF against its paired native Word
    `.docx` to certify structural, textual, numerical, and typographic parity
    across word counts, figure/table numbers, equations, and raw LaTeX leakage.

Key Invariants & Design Notes:
    - Enforces hard failure gates on word-count ratio drift outside `[0.80, 1.20]`,
      missing numbered figures or tables, leaked raw LaTeX commands, and
      unresolved `??` / `[fig:...]` cross-reference markers.
    - Separately tracks DOCX prose vs DOCX table numeric precision against the
      PDF so vector figure-axis labels rasterized into PNGs do not mask real drift.
"""

import os
import re
import zipfile
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Set


W_URI = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_URI = "http://schemas.openxmlformats.org/officeDocument/2006/math"
NS = {"w": W_URI, "m": M_URI}
W = f"{{{W_URI}}}"


def _normalize_text(txt: str) -> str:
    """Normalize ligatures, hyphen linebreaks, and punctuation for fair PDF vs DOCX matching."""
    s = txt or ""
    s = re.sub(r"([A-Za-z])-\s*\n\s*([a-z])", r"\1\2", s)
    for old, new in (
        ("ﬁ", "fi"), ("ﬂ", "fl"), ("ﬀ", "ff"), ("ﬃ", "ffi"), ("ﬄ", "ffl"),
        ("\u00a0", " "), ("–", "-"), ("—", "-"), ("−", "-"),
        ("‘", "'"), ("’", "'"), ("“", '"'), ("”", '"'),
    ):
        s = s.replace(old, new)
    return s


def _paragraph_text(p: ET.Element) -> str:
    parts = []
    for el in p.iter():
        if el.tag in (f"{W}t", f"{{{M_URI}}}t") and el.text:
            parts.append(el.text)
    return "".join(parts).strip()


def _extract_docx_full(docx_path: str) -> Dict[str, Any]:
    """Extract all DOCX text (separating prose vs tables + OMML), headings, tables, media."""
    with zipfile.ZipFile(docx_path, "r") as zf:
        namelist = zf.namelist()
        root = ET.fromstring(zf.read("word/document.xml"))
        media_count = sum(1 for n in namelist if n.startswith("word/media/"))

    all_para_texts: List[str] = []
    prose_texts: List[str] = []
    table_texts: List[str] = []
    headings: List[str] = []
    omml_count = len(root.findall(".//m:oMath", NS))
    tables_count = len(root.findall(".//w:tbl", NS))

    # Track object IDs of paragraphs nested inside <w:tbl> to separate prose vs table metrics
    table_para_ids: Set[int] = set()
    for tbl in root.findall(".//w:tbl", NS):
        for tp in tbl.findall(".//w:p", NS):
            table_para_ids.add(id(tp))

    for p in root.findall(".//w:p", NS):
        ptxt = _paragraph_text(p)
        if not ptxt:
            continue
        all_para_texts.append(ptxt)
        if id(p) in table_para_ids:
            table_texts.append(ptxt)
        else:
            prose_texts.append(ptxt)
        pPr = p.find("w:pPr", NS)
        if pPr is not None:
            pStyle = pPr.find("w:pStyle", NS)
            if pStyle is not None:
                sval = pStyle.get(W + "val", "")
                if "heading" in sval.lower():
                    headings.append(ptxt)

    # Extract physical page size & margins from first section <w:sectPr>
    docx_geometry: Dict[str, Any] = {}
    sect_pr = root.find(".//w:sectPr", NS)
    if sect_pr is not None:
        pg_sz = sect_pr.find("w:pgSz", NS)
        if pg_sz is not None:
            try:
                w_in = round(int(pg_sz.get(W + "w", "0")) / 1440.0, 4)
                h_in = round(int(pg_sz.get(W + "h", "0")) / 1440.0, 4)
                docx_geometry["page_width_in"] = w_in
                docx_geometry["page_height_in"] = h_in
                docx_geometry["page_width_mm"] = round(w_in * 25.4, 2)
                docx_geometry["page_height_mm"] = round(h_in * 25.4, 2)
            except ValueError:
                pass
        pg_mar = sect_pr.find("w:pgMar", NS)
        if pg_mar is not None:
            margins_in: Dict[str, float] = {}
            for side in ("top", "bottom", "left", "right"):
                raw_v = pg_mar.get(W + side)
                if raw_v is not None:
                    try:
                        margins_in[side] = round(int(raw_v) / 1440.0, 4)
                    except ValueError:
                        pass
            if margins_in:
                docx_geometry["margins_in"] = margins_in

    return {
        "text": "\n".join(all_para_texts),
        "prose_text": "\n".join(prose_texts),
        "table_text": "\n".join(table_texts),
        "headings": headings,
        "tables": tables_count,
        "media": media_count,
        "omml_blocks": omml_count,
        "geometry": docx_geometry,
    }


def _extract_pdf_full(pdf_path: str) -> Dict[str, Any]:
    from pypdf import PdfReader

    reader = PdfReader(pdf_path)
    pages_txt = [(p.extract_text() or "") for p in reader.pages]
    pdf_geometry: Dict[str, Any] = {}
    if reader.pages:
        try:
            mb = reader.pages[0].mediabox
            w_in = round(float(mb.width) / 72.0, 4)
            h_in = round(float(mb.height) / 72.0, 4)
            pdf_geometry = {
                "page_width_in": w_in,
                "page_height_in": h_in,
                "page_width_mm": round(w_in * 25.4, 2),
                "page_height_mm": round(h_in * 25.4, 2),
            }
        except Exception:
            pass
    return {
        "pages": len(reader.pages),
        "text": "\n".join(pages_txt),
        "geometry": pdf_geometry,
    }


def _extract_numeric_tokens(text: str) -> Set[str]:
    """Extract distinctive numerical metrics (decimals >= 2 digits, percentages, comma-integers >= 1,000)."""
    norm = _normalize_text(text)
    tokens: Set[str] = set()
    for m in re.finditer(r"\b\d+\.\d{2,4}%?", norm):
        tokens.add(m.group(0))
    for m in re.finditer(r"\b[1-9]\d{0,2}(?:,\d{3})+\b", norm):
        tokens.add(m.group(0))
    return tokens


def _extract_numbered_items(text: str, prefix: str) -> Set[str]:
    """Extract canonical `Figure X.Y` / `Figure X` / `Table X.Y` / `Table X` identifiers."""
    norm = _normalize_text(text)
    pat = re.compile(rf"\b{prefix}\s+([A-Z]\.\d+|\d{{1,3}}(?:\.\d+)?)\b")
    return {m.group(1) for m in pat.finditer(norm)}


def audit_pdf_docx_parity(
    pdf_path: str,
    docx_path: str,
    pdf_engine_used: Optional[str] = None,
    layout_geometry: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Verify structural, textual, numerical, and typographic parity between PDF and DOCX."""
    results: Dict[str, Any] = {
        "pdf_path": pdf_path,
        "docx_path": docx_path,
        "pdf_engine_used": pdf_engine_used,
        "layout_geometry": dict(layout_geometry) if layout_geometry else {},
        "pdf_pages": 0,
        "pdf_word_count": 0,
        "docx_word_count": 0,
        "word_count_ratio": 0.0,
        "docx_tables": 0,
        "docx_images": 0,
        "docx_headings": 0,
        "docx_omml_blocks": 0,
        "pdf_figures_referenced": 0,
        "docx_figures_matched": 0,
        "missing_figures": [],
        "pdf_tables_referenced": 0,
        "docx_tables_matched": 0,
        "missing_tables": [],
        "numeric_tokens_pdf": 0,
        "numeric_tokens_matched": 0,
        "numeric_parity_pct": 0.0,
        "docx_prose_numeric_tokens": 0,
        "docx_prose_numeric_matched_in_pdf": 0,
        "prose_numeric_precision_pct": 0.0,
        "docx_table_numeric_tokens": 0,
        "docx_table_numeric_matched_in_pdf": 0,
        "table_numeric_precision_pct": 0.0,
        "pdf_numeric_matched_in_prose": 0,
        "pdf_numeric_matched_in_tables": 0,
        "numeric_audit_note": "",
        "missing_numeric_sample": [],
        "word_vocab_recall_pct": 0.0,
        "leaked_latex_tokens": [],
        "unresolved_markers": [],
        "passed": True,
        "findings": [],
    }

    if not os.path.exists(pdf_path):
        results["findings"].append(f"CRITICAL: PDF not found: {pdf_path}")
        results["passed"] = False
        return results

    if not os.path.exists(docx_path):
        results["findings"].append(f"CRITICAL: DOCX not found: {docx_path}")
        results["passed"] = False
        return results

    pdf_data = _extract_pdf_full(pdf_path)
    docx_data = _extract_docx_full(docx_path)

    if pdf_data.get("geometry"):
        results["layout_geometry"]["pdf"] = pdf_data["geometry"]
    if docx_data.get("geometry"):
        results["layout_geometry"]["docx"] = docx_data["geometry"]

    pdf_norm = _normalize_text(pdf_data["text"])
    docx_norm = _normalize_text(docx_data["text"])
    docx_prose_norm = _normalize_text(docx_data["prose_text"])
    docx_table_norm = _normalize_text(docx_data["table_text"])

    pdf_words = re.findall(r"\b[A-Za-z0-9]+(?:['-][A-Za-z0-9]+)*\b", pdf_norm)
    docx_words = re.findall(r"\b[A-Za-z0-9]+(?:['-][A-Za-z0-9]+)*\b", docx_norm)

    results["pdf_pages"] = pdf_data["pages"]
    results["pdf_word_count"] = len(pdf_words)
    results["docx_word_count"] = len(docx_words)
    results["docx_tables"] = docx_data["tables"]
    results["docx_images"] = docx_data["media"]
    results["docx_headings"] = len(docx_data["headings"])
    results["docx_omml_blocks"] = docx_data["omml_blocks"]

    # 1. Strict word count ratio gate [0.80, 1.20] & vocabulary recall
    ratio = len(docx_words) / float(max(1, len(pdf_words)))
    results["word_count_ratio"] = round(ratio, 4)
    if ratio < 0.80 or ratio > 1.20:
        results["passed"] = False
        results["findings"].append(
            f"CRITICAL: Word count disparity outside [0.80, 1.20]: PDF {len(pdf_words):,} vs DOCX {len(docx_words):,} (ratio: {ratio:.3f})"
        )

    pdf_alpha = {w.lower() for w in pdf_words if len(w) >= 4 and w.isalpha()}
    docx_alpha = {w.lower() for w in docx_words if len(w) >= 4 and w.isalpha()}
    if pdf_alpha:
        vocab_recall = 100.0 * len(pdf_alpha & docx_alpha) / len(pdf_alpha)
        results["word_vocab_recall_pct"] = round(vocab_recall, 2)

    # 2. Strict Figure & Table identifier parity gates
    pdf_figs = _extract_numbered_items(pdf_norm, "Figure")
    docx_figs = _extract_numbered_items(docx_norm, "Figure")
    missing_figs = sorted(pdf_figs - docx_figs)
    results["pdf_figures_referenced"] = len(pdf_figs)
    results["docx_figures_matched"] = len(pdf_figs & docx_figs)
    results["missing_figures"] = missing_figs
    if missing_figs:
        results["passed"] = False
        results["findings"].append(
            f"CRITICAL: Figures in PDF missing from DOCX ({len(missing_figs)}): {missing_figs[:10]}"
        )

    pdf_tabs = _extract_numbered_items(pdf_norm, "Table")
    docx_tabs = _extract_numbered_items(docx_norm, "Table")
    missing_tabs = sorted(pdf_tabs - docx_tabs)
    results["pdf_tables_referenced"] = len(pdf_tabs)
    results["docx_tables_matched"] = len(pdf_tabs & docx_tabs)
    results["missing_tables"] = missing_tabs
    if missing_tabs:
        results["passed"] = False
        results["findings"].append(
            f"CRITICAL: Tables in PDF missing from DOCX ({len(missing_tabs)}): {missing_tabs[:10]}"
        )

    # 3. Numerical token parity clearly distinguishing DOCX prose vs DOCX tables vs PDF (which includes vector figure axes)
    pdf_nums = _extract_numeric_tokens(pdf_norm)
    docx_prose_nums = _extract_numeric_tokens(docx_prose_norm)
    docx_table_nums = _extract_numeric_tokens(docx_table_norm)
    docx_nums = docx_prose_nums | docx_table_nums

    matched_nums = pdf_nums & docx_nums
    missing_nums = sorted(pdf_nums - docx_nums)
    prose_matched_pdf = docx_prose_nums & pdf_nums
    table_matched_pdf = docx_table_nums & pdf_nums

    results["numeric_tokens_pdf"] = len(pdf_nums)
    results["numeric_tokens_matched"] = len(matched_nums)
    results["numeric_parity_pct"] = round(100.0 * len(matched_nums) / max(1, len(pdf_nums)), 2) if pdf_nums else 100.0
    results["docx_prose_numeric_tokens"] = len(docx_prose_nums)
    results["docx_prose_numeric_matched_in_pdf"] = len(prose_matched_pdf)
    results["prose_numeric_precision_pct"] = (
        round(100.0 * len(prose_matched_pdf) / len(docx_prose_nums), 2) if docx_prose_nums else 100.0
    )
    results["docx_table_numeric_tokens"] = len(docx_table_nums)
    results["docx_table_numeric_matched_in_pdf"] = len(table_matched_pdf)
    results["table_numeric_precision_pct"] = (
        round(100.0 * len(table_matched_pdf) / len(docx_table_nums), 2) if docx_table_nums else 100.0
    )
    results["pdf_numeric_matched_in_prose"] = len(pdf_nums & docx_prose_nums)
    results["pdf_numeric_matched_in_tables"] = len(pdf_nums & docx_table_nums)
    results["missing_numeric_sample"] = missing_nums[:20]
    results["numeric_audit_note"] = (
        f"PDF unique numeric tokens={len(pdf_nums)} (matched in DOCX prose={results['pdf_numeric_matched_in_prose']}, "
        f"tables={results['pdf_numeric_matched_in_tables']}, overall recall={results['numeric_parity_pct']:.2f}%; "
        f"DOCX prose precision vs PDF={results['prose_numeric_precision_pct']:.2f}%, "
        f"table precision vs PDF={results['table_numeric_precision_pct']:.2f}%; "
        "unmatched PDF-only tokens typically originate from vector figure axis labels embedded as PNG in DOCX)."
    )

    # 4. Strict raw LaTeX leakage gate
    leaked_patterns = [
        r"\\textbf\{",
        r"\\textit\{",
        r"\\emph\{",
        r"\\parencites?\{",
        r"\\textcites?\{",
        r"\\cites?\{",
        r"\\cite[pt]\*?\{",
        r"\\citeal[pt]\{",
        r"\\cite(?:author|year|yearpar)\{",
        r"\\begin\{table",
        r"\\begin\{tabular",
        r"\\begin\{xltabular",
        r"\\begin\{figure",
        r"\\begin\{align",
        r"\\begin\{equation",
        r"\\begin\{[pbvBV]?matrix",
        r"\\begin\{tikzpicture",
        r"\\begin\{pgfpicture",
        r"\\begin\{forest",
        r"\\begin\{circuitikz",
        r"\\draw\s*[\[\(]",
        r"\\node\s*[\[\(]",
        r"\\toprule",
        r"\\midrule",
        r"\\bottomrule",
        r"\\multicolumn\{",
        r"\\multirow\{",
        r"\\caption\{",
        r"\\ref\{",
        r"\\eqref\{",
        r"\\[cC]ref\{",
        r"\\autoref\{",
        r"\\nameref\{",
        r"\\href\{",
        r"\\label\{",
        r"\\section\{",
        r"\\subsection\{",
        r"\\chapter\{",
    ]
    for pat in leaked_patterns:
        matches = re.findall(pat, docx_data["text"])
        if matches:
            results["leaked_latex_tokens"].append((pat, len(matches)))

    if results["leaked_latex_tokens"]:
        results["passed"] = False
        for pat, cnt in results["leaked_latex_tokens"]:
            results["findings"].append(f"CRITICAL: Leaked raw LaTeX syntax in DOCX: '{pat}' ({cnt} occurrences)")

    # 5. Strict unresolved citation/cross-reference marker gate
    unresolved_bracket = re.findall(r"\[(?:ch|sec|subsec|fig|tab|eq|app|lst):[A-Za-z0-9_:\-]+\]", docx_data["text"])
    unresolved_qmark = re.findall(r"\b(?:Figure|Table|Section|Chapter|Appendix|Equation)\s+\?\?", docx_data["text"])
    unresolved = sorted(set(unresolved_bracket + unresolved_qmark))
    if unresolved:
        results["unresolved_markers"] = unresolved[:20]
        results["passed"] = False
        results["findings"].append(
            f"CRITICAL: {len(unresolved)} unresolved cross-reference markers in DOCX: {results['unresolved_markers'][:5]}"
        )

    return results
