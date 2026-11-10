"""
OpenXML ISO/IEC 29500 Compliance & Native Formatting Auditor.
Inspects the underlying XML package of a .docx file to verify strict compliance.
"""

import os
import zipfile
import xml.etree.ElementTree as ET
from typing import Dict, Any, List


NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


def audit_openxml_compliance(docx_path: str) -> Dict[str, Any]:
    """Audit a .docx document against the 7 OpenXML native formatting pillars."""
    if not os.path.exists(docx_path):
        return {"error": f"File not found: {docx_path}", "passed": False}

    results = {
        "docx_path": docx_path,
        "total_paragraphs": 0,
        "total_tables": 0,
        "tables_with_header_repeat": 0,
        "rows_with_cantsplit": 0,
        "headings_with_keepnext": 0,
        "paragraphs_with_widow_control": 0,
        "floating_frames_detected": 0,
        "outline_levels_detected": 0,
        "passed": True,
        "findings": [],
    }

    with zipfile.ZipFile(docx_path, "r") as z:
        if "word/document.xml" not in z.namelist():
            results["error"] = "Invalid DOCX: missing word/document.xml"
            results["passed"] = False
            return results

        doc_xml = z.read("word/document.xml")
        root = ET.fromstring(doc_xml)

        styles_root = None
        if "word/styles.xml" in z.namelist():
            styles_xml = z.read("word/styles.xml")
            styles_root = ET.fromstring(styles_xml)

    # 1. Inspect tables
    tables = root.findall(".//w:tbl", NS)
    results["total_tables"] = len(tables)

    for tbl_idx, tbl in enumerate(tables):
        rows = tbl.findall(".//w:tr", NS)
        if not rows:
            continue

        # Header row check
        header_trPr = rows[0].find(".//w:trPr", NS)
        has_tbl_header = header_trPr is not None and header_trPr.find(".//w:tblHeader", NS) is not None
        if has_tbl_header:
            results["tables_with_header_repeat"] += 1

        # CantSplit check on rows
        for r in rows:
            r_trPr = r.find(".//w:trPr", NS)
            if r_trPr is not None and r_trPr.find(".//w:cantSplit", NS) is not None:
                results["rows_with_cantsplit"] += 1

    # 2. Inspect paragraphs
    paragraphs = root.findall(".//w:p", NS)
    results["total_paragraphs"] = len(paragraphs)

    for p in paragraphs:
        pPr = p.find(".//w:pPr", NS)
        if pPr is None:
            continue

        # Floating frame detection
        if pPr.find(".//w:framePr", NS) is not None:
            results["floating_frames_detected"] += 1

        # Widow control check
        if pPr.find(".//w:widowControl", NS) is not None:
            results["paragraphs_with_widow_control"] += 1

        # Heading keepNext check
        pStyle = pPr.find(".//w:pStyle", NS)
        if pStyle is not None:
            style_val = pStyle.attrib.get(f"{{{NS['w']}}}val", "")
            if "Heading" in style_val:
                if pPr.find(".//w:keepNext", NS) is not None:
                    results["headings_with_keepnext"] += 1

    # 3. Check outline levels in styles.xml
    if styles_root is not None:
        styles = styles_root.findall(".//w:style", NS)
        for s in styles:
            pPr = s.find(".//w:pPr", NS)
            if pPr is not None and pPr.find(".//w:outlineLvl", NS) is not None:
                results["outline_levels_detected"] += 1

    # Evaluation
    if results["floating_frames_detected"] > 0:
        results["passed"] = False
        results["findings"].append(f"CRITICAL: Detected {results['floating_frames_detected']} floating text frames (w:framePr).")

    if results["total_tables"] > 0 and results["tables_with_header_repeat"] == 0:
        results["findings"].append("WARNING: No tables have repeating header rows (<w:tblHeader/>).")

    return results
