"""
Multi-Writer — ISO/IEC 29500 OpenXML Compliance Auditor
======================================================================
Module:       multiwriter.auditor.openxml_compliance
Layer:        Dual-Engine Compiler
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (collections, os, zipfile, xml.etree.ElementTree)

Purpose:
    Inspects the raw `word/document.xml` and `word/styles.xml` members inside a
    generated `.docx` package to certify native OpenXML structural hygiene:
    zero floating frames (`w:framePr`), repeating data-table headers, anti-split
    table rows, heading `keepNext`, outline hierarchy, and body font consistency.

Key Invariants & Design Notes:
    - Separates real data tables from 1-row borderless layout containers
      (equations, callouts, code blocks) so equation tables never trigger false
      missing-`<w:tblHeader/>` failures.
    - Resolves full `<w:basedOn>` style inheritance chains when evaluating the
      #38 body font-family and font-size consistency gate.
"""

import collections
import os
import zipfile
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple


W_URI = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_URI = "http://schemas.openxmlformats.org/officeDocument/2006/math"
NS = {"w": W_URI, "m": M_URI}
W = f"{{{W_URI}}}"
M = f"{{{M_URI}}}"

MONOSPACE_FONTS = {
    "consolas", "courier new", "courier", "dejavu sans mono", "liberation mono",
    "fira mono", "fira code", "menlo", "monaco", "inconsolata", "source code pro",
}
MATH_FONTS = {"cambria math", "stix", "stix two math", "latin modern math", "symbol"}
NON_BODY_STYLE_KEYWORDS = (
    "heading", "title", "subtitle", "caption", "code", "verbatim", "macro",
    "footnote", "endnote", "header", "footer", "toc", "bibliography", "quote",
    "equation", "formula", "table", "callout",
)


def _ooxml_bool(el: Optional[ET.Element]) -> Optional[bool]:
    """Decode ISO/IEC 29500 ST_OnOff toggle element (`None` if absent, `False` for 0/false/off)."""
    if el is None:
        return None
    val = el.get(W + "val")
    if val is None:
        return True
    return val.strip().lower() not in ("0", "false", "off")


def _extract_rpr_font_size(rPr: Optional[ET.Element]) -> Tuple[Optional[str], Optional[float], bool]:
    if rPr is None:
        return None, None, False
    ff = None
    rf = rPr.find("w:rFonts", NS)
    if rf is not None:
        ff = rf.get(W + "ascii") or rf.get(W + "hAnsi") or rf.get(W + "cs")
    sz_pt = None
    sz = rPr.find("w:sz", NS)
    if sz is not None:
        raw_sz = sz.get(W + "val")
        if raw_sz:
            try:
                sz_pt = round(float(raw_sz) / 2.0, 2)
            except ValueError:
                sz_pt = None
    va = rPr.find("w:vertAlign", NS)
    is_va = va is not None and va.get(W + "val", "") in ("superscript", "subscript")
    return ff, sz_pt, is_va


def _parse_styles(styles_root: Optional[ET.Element]):
    keepnext_styles = set()
    style_rpr: Dict[str, Dict[str, Any]] = {}
    default_font = None
    default_size = None

    if styles_root is not None:
        doc_def_rpr = styles_root.find(".//w:docDefaults/w:rPrDefault/w:rPr", NS)
        if doc_def_rpr is not None:
            default_font, default_size, _ = _extract_rpr_font_size(doc_def_rpr)

        for st in styles_root.findall(".//w:style", NS):
            sid = st.get(W + "styleId")
            if not sid:
                continue
            pPr = st.find("w:pPr", NS)
            if pPr is not None and _ooxml_bool(pPr.find("w:keepNext", NS)) is True:
                keepnext_styles.add(sid)
            based = st.find("w:basedOn", NS)
            ff, sz, _ = _extract_rpr_font_size(st.find("w:rPr", NS))
            style_rpr[sid] = {
                "font": ff,
                "size": sz,
                "basedOn": based.get(W + "val") if based is not None else None,
            }

    def resolve(sid: Optional[str]) -> Tuple[str, float]:
        # Walk <w:basedOn> inheritance chain with cycle guard before falling back to Normal/docDefaults
        ff, sz = None, None
        cur = sid
        seen = set()
        while cur and cur not in seen and cur in style_rpr:
            seen.add(cur)
            info = style_rpr[cur]
            if ff is None and info["font"]:
                ff = info["font"]
            if sz is None and info["size"] is not None:
                sz = info["size"]
            cur = info["basedOn"]
        if ff is None and "Normal" in style_rpr:
            ff = style_rpr["Normal"]["font"]
        if sz is None and "Normal" in style_rpr:
            sz = style_rpr["Normal"]["size"]
        return (ff or default_font or "Calibri"), (sz if sz is not None else (default_size or 11.0))

    return keepnext_styles, resolve


def _iter_non_math_runs(elem: ET.Element):
    for child in elem:
        if child.tag in (M + "oMath", M + "oMathPara", W + "del", W + "pPr", W + "rPr"):
            continue
        if child.tag == W + "r":
            yield child
        else:
            yield from _iter_non_math_runs(child)


def _is_layout_container_table(tbl: ET.Element, rows: List[ET.Element]) -> bool:
    """Distinguish borderless 1-row layout containers (equations/callouts/code) from real data tables.

    Real data tables are bordered (`w:tblBorders` has visible borders) or multi-row tables.
    Borderless 1-row containers (e.g. OMML equation row with all `w:tblBorders="none"`, or
    1x1 callout/code box without table borders) are classified as layout containers.
    """
    if not rows:
        return True

    tblPr = tbl.find("w:tblPr", NS)
    tblBorders = tblPr.find("w:tblBorders", NS) if tblPr is not None else None

    has_visible_tbl_borders = False
    explicitly_borderless = False
    if tblBorders is not None:
        border_elems = list(tblBorders)
        if border_elems:
            visible = [
                b for b in border_elems
                if (b.get(W + "val") or "").strip().lower() not in ("", "none", "nil")
            ]
            has_visible_tbl_borders = len(visible) > 0
            explicitly_borderless = not has_visible_tbl_borders

    if len(rows) == 1:
        if explicitly_borderless:
            return True
        if not has_visible_tbl_borders:
            cells = rows[0].findall("./w:tc", NS)
            if len(cells) == 1:
                return True
            if tbl.find(".//m:oMath", NS) is not None:
                return True
        return False

    # Multi-row tables are always real data tables unless explicitly borderless pure-OMML arrays
    if explicitly_borderless and all(r.find(".//m:oMath", NS) is not None for r in rows):
        return True
    return False


def audit_openxml_compliance(docx_path: str, size_tolerance_pt: float = 0.5) -> Dict[str, Any]:
    """Audit a .docx document against strict ISO/IEC 29500 native formatting pillars + #38 font consistency."""
    if not os.path.exists(docx_path):
        return {"error": f"File not found: {docx_path}", "passed": False}

    results: Dict[str, Any] = {
        "docx_path": docx_path,
        "total_paragraphs": 0,
        "total_tables": 0,
        "data_tables": 0,
        "layout_tables": 0,
        "tables_with_header_repeat": 0,
        "data_tables_with_header_repeat": 0,
        "total_rows": 0,
        "rows_with_cantsplit": 0,
        "data_rows_total": 0,
        "data_rows_with_cantsplit": 0,
        "headings_total": 0,
        "headings_with_keepnext": 0,
        "paragraphs_with_widow_control": 0,
        "floating_frames_detected": 0,
        "outline_levels_detected": 0,
        "omml_math_blocks": 0,
        "media_assets": 0,
        "has_running_header": False,
        "has_running_footer": False,
        "has_page_field": False,
        "body_font_consistent": True,
        "dominant_body_font": None,
        "dominant_body_size_pt": None,
        "body_font_families": {},
        "body_font_sizes_pt": {},
        "passed": True,
        "findings": [],
    }

    with zipfile.ZipFile(docx_path, "r") as z:
        namelist = z.namelist()
        if "word/document.xml" not in namelist:
            results["error"] = "Invalid DOCX: missing word/document.xml"
            results["passed"] = False
            return results

        results["has_running_header"] = any(n.startswith("word/header") for n in namelist)
        results["has_running_footer"] = any(n.startswith("word/footer") for n in namelist)
        results["media_assets"] = sum(1 for n in namelist if n.startswith("word/media/"))
        for n in namelist:
            if n.startswith("word/footer") and b"PAGE" in z.read(n):
                results["has_page_field"] = True

        root = ET.fromstring(z.read("word/document.xml"))
        styles_root = ET.fromstring(z.read("word/styles.xml")) if "word/styles.xml" in namelist else None

    keepnext_styles, resolve_style = _parse_styles(styles_root)

    # 1. Inspect tables (distinguishing real data tables from 1-row borderless layout containers)
    tables = root.findall(".//w:tbl", NS)
    results["total_tables"] = len(tables)
    for tbl in tables:
        rows = tbl.findall("./w:tr", NS) or tbl.findall(".//w:tr", NS)
        if not rows:
            continue
        is_layout = _is_layout_container_table(tbl, rows)
        if is_layout:
            results["layout_tables"] += 1
        else:
            results["data_tables"] += 1

        header_trPr = rows[0].find("w:trPr", NS)
        has_tbl_hdr = header_trPr is not None and (_ooxml_bool(header_trPr.find("w:tblHeader", NS)) is True)
        if has_tbl_hdr:
            results["tables_with_header_repeat"] += 1
            if not is_layout:
                results["data_tables_with_header_repeat"] += 1

        for r in rows:
            results["total_rows"] += 1
            r_trPr = r.find("w:trPr", NS)
            has_cs = r_trPr is not None and (_ooxml_bool(r_trPr.find("w:cantSplit", NS)) is True)
            if has_cs:
                results["rows_with_cantsplit"] += 1
            if not is_layout:
                results["data_rows_total"] += 1
                if has_cs:
                    results["data_rows_with_cantsplit"] += 1

    # 2. Inspect OMML math
    results["omml_math_blocks"] = len(root.findall(".//m:oMath", NS))

    # 3. Inspect all paragraphs & headings
    paragraphs = root.findall(".//w:p", NS)
    results["total_paragraphs"] = len(paragraphs)
    for p in paragraphs:
        pPr = p.find("w:pPr", NS)
        if pPr is None:
            continue
        if pPr.find("w:framePr", NS) is not None:
            results["floating_frames_detected"] += 1
        if _ooxml_bool(pPr.find("w:widowControl", NS)) is True:
            results["paragraphs_with_widow_control"] += 1
        pStyle = pPr.find("w:pStyle", NS)
        if pStyle is not None:
            sval = pStyle.attrib.get(W + "val", "")
            if "heading" in sval.lower():
                results["headings_total"] += 1
                p_kn = _ooxml_bool(pPr.find("w:keepNext", NS))
                has_kn = p_kn if p_kn is not None else (sval in keepnext_styles)
                if has_kn:
                    results["headings_with_keepnext"] += 1

    # 4. Outline levels in styles.xml
    if styles_root is not None:
        for st in styles_root.findall(".//w:style", NS):
            pPr = st.find("w:pPr", NS)
            if pPr is not None and pPr.find("w:outlineLvl", NS) is not None:
                results["outline_levels_detected"] += 1

    # 5. Body prose <w:rPr> font-family & font-size consistency (#38 gate)
    body = root.find("w:body", NS)
    font_chars: collections.Counter = collections.Counter()
    size_chars: collections.Counter = collections.Counter()
    if body is not None:
        for p in body.findall("./w:p", NS):
            pPr = p.find("w:pPr", NS)
            p_style = ""
            if pPr is not None:
                ps = pPr.find("w:pStyle", NS)
                if ps is not None:
                    p_style = ps.get(W + "val", "")
                if pPr.find("w:outlineLvl", NS) is not None:
                    continue
            if any(kw in p_style.lower() for kw in NON_BODY_STYLE_KEYWORDS):
                continue
            base_ff, base_sz = resolve_style(p_style or "Normal")
            for run in _iter_non_math_runs(p):
                txt = "".join(t.text or "" for t in run.findall("w:t", NS)).strip()
                if not txt:
                    continue
                r_ff, r_sz, is_va = _extract_rpr_font_size(run.find("w:rPr", NS))
                eff_ff = r_ff or base_ff
                eff_sz = r_sz if r_sz is not None else base_sz
                if eff_ff.lower() in MONOSPACE_FONTS or eff_ff.lower() in MATH_FONTS:
                    continue
                font_chars[eff_ff] += len(txt)
                if not is_va and eff_sz is not None:
                    size_chars[eff_sz] += len(txt)

    if font_chars:
        tot_f = sum(font_chars.values())
        dom_f = font_chars.most_common(1)[0][0]
        results["dominant_body_font"] = dom_f
        results["body_font_families"] = {k: round(100.0 * v / tot_f, 2) for k, v in font_chars.most_common()}
    if size_chars:
        tot_s = sum(size_chars.values())
        dom_s = size_chars.most_common(1)[0][0]
        results["dominant_body_size_pt"] = dom_s
        results["body_font_sizes_pt"] = {f"{k:g}pt": round(100.0 * v / tot_s, 2) for k, v in size_chars.most_common()}
        if any(abs(sz - dom_s) >= size_tolerance_pt for sz in size_chars):
            results["body_font_consistent"] = False
            results["findings"].append(f"CRITICAL: Body font-size drift detected: {results['body_font_sizes_pt']}")
    if len(font_chars) > 1:
        results["body_font_consistent"] = False
        results["findings"].append(f"CRITICAL: Mixed body font families detected: {results['body_font_families']}")

    # Strict hard failure gates
    if results["floating_frames_detected"] > 0:
        results["passed"] = False
        results["findings"].append(
            f"CRITICAL: Detected {results['floating_frames_detected']} floating text frames (w:framePr)."
        )

    if not results["body_font_consistent"]:
        results["passed"] = False

    if results["headings_total"] > 0 and results["headings_with_keepnext"] < results["headings_total"]:
        missing_kn = results["headings_total"] - results["headings_with_keepnext"]
        results["passed"] = False
        results["findings"].append(
            f"CRITICAL: {missing_kn}/{results['headings_total']} headings missing <w:keepNext/>."
        )

    if results["data_tables"] > 0 and results["data_tables_with_header_repeat"] < results["data_tables"]:
        missing_hdr = results["data_tables"] - results["data_tables_with_header_repeat"]
        results["passed"] = False
        results["findings"].append(
            f"CRITICAL: {missing_hdr}/{results['data_tables']} data tables missing repeating header row (<w:tblHeader/>)."
        )

    if results["data_rows_total"] > 0 and results["data_rows_with_cantsplit"] < results["data_rows_total"]:
        missing_cs = results["data_rows_total"] - results["data_rows_with_cantsplit"]
        results["passed"] = False
        results["findings"].append(
            f"CRITICAL: {missing_cs}/{results['data_rows_total']} data table rows missing anti-split (<w:cantSplit/>)."
        )

    return results
