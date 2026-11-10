"""
Professional Academic Table Formatter (OpenXML ISO/IEC 29500).
Enforces w:tblHeader (repeat across pages), w:cantSplit (anti-row split),
proportional column widths, and rich in-table equation/code formatting.
"""

import re
from typing import List, Dict, Any, Optional
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn

from multiwriter.parser.latex_ast import parse_latex_to_runs, clean_plain_text


def format_docx_table(
    doc: Document,
    caption: str,
    rows: List[List[str]],
    is_landscape: bool = False,
    bib_db: Optional[Dict[str, Dict[str, str]]] = None,
    cited_keys: Optional[List[str]] = None,
    label_map: Optional[Dict[str, str]] = None,
) -> None:
    """Format and append a fully styled OpenXML table to the document."""
    if not rows:
        return

    # Caption paragraph (with keep_with_next to keep table with caption)
    if caption:
        p_cap = doc.add_paragraph()
        p_cap.style = "Caption"
        p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_cap.paragraph_format.space_before = Pt(8)
        p_cap.paragraph_format.space_after = Pt(4)
        p_cap.paragraph_format.keep_with_next = True
        runs_cap = parse_latex_to_runs(caption, bib_db, cited_keys, label_map)
        for cr in runs_cap:
            r = p_cap.add_run(cr.get("text", ""))
            if cr.get("bold"):
                r.bold = True
            if cr.get("italic"):
                r.italic = True
            if cr.get("sub"):
                r.font.subscript = True
            if cr.get("sup"):
                r.font.superscript = True
            r.font.name = "Calibri"
            r.font.size = Pt(9.5)
            r.font.color.rgb = RGBColor(71, 85, 105)

    target_cols = max(len(r) for r in rows)
    normalized_rows = [r + [""] * (target_cols - len(r)) for r in rows]

    tbl = doc.add_table(rows=len(normalized_rows), cols=target_cols)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER

    # Booktabs executive border schema
    borders = parse_xml(r"""
        <w:tblBorders %s>
            <w:top w:val="single" w:sz="12" w:space="0" w:color="1E3A8A"/>
            <w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>
            <w:bottom w:val="single" w:sz="12" w:space="0" w:color="1E3A8A"/>
            <w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>
            <w:insideH w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>
            <w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>
        </w:tblBorders>
    """ % nsdecls("w"))
    tbl._tbl.tblPr.append(borders)

    # Cell padding
    tbl_mar = parse_xml(r"""
        <w:tblCellMar %s>
            <w:top w:w="100" w:type="dxa"/>
            <w:bottom w:w="100" w:type="dxa"/>
            <w:left w:w="140" w:type="dxa"/>
            <w:right w:w="140" w:type="dxa"/>
        </w:tblCellMar>
    """ % nsdecls("w"))
    tbl._tbl.tblPr.append(tbl_mar)

    avail_width_in = 9.2 if is_landscape else 6.5
    col_max_lens = [
        max(len(clean_plain_text(str(r[i]), bib_db, cited_keys, label_map)) if i < len(r) else 0 for r in normalized_rows)
        for i in range(target_cols)
    ]
    total_len = max(sum(col_max_lens), 1)
    col_widths_in = []
    for cl in col_max_lens:
        w = max(cl, 4) / float(max(total_len, 4 * target_cols)) * avail_width_in
        col_widths_in.append(max(w, 0.5))
    scale_w = avail_width_in / float(max(sum(col_widths_in), 0.1))
    col_widths_in = [w * scale_w for w in col_widths_in]

    grid_cols = tbl._tbl.tblGrid.findall(qn("w:gridCol"))
    for i, w_in in enumerate(col_widths_in):
        if i < len(grid_cols):
            grid_cols[i].set(qn("w:w"), str(int(w_in * 1440)))
        tbl.columns[i].width = Inches(w_in)

    # Alignment detection
    num_re = re.compile(r"^[-+]?[0-9,]+(\.[0-9]+)?(%|x|bp|kb|mb|e[-+]?[0-9]+)?$", re.IGNORECASE)
    col_is_num = []
    col_is_short = []
    for c_idx in range(target_cols):
        num_hits = 0
        val_count = 0
        max_char_len = 0
        for r_idx in range(1, len(normalized_rows)):
            val = clean_plain_text(normalized_rows[r_idx][c_idx], bib_db, cited_keys, label_map).strip()
            if val and val not in ["—", "-"]:
                val_count += 1
                max_char_len = max(max_char_len, len(val))
                if num_re.match(val) or "<" in val or ">" in val:
                    num_hits += 1
        col_is_num.append(val_count > 0 and (num_hits / float(val_count)) >= 0.55)
        col_is_short.append(max_char_len <= 8)

    for r_idx, row in enumerate(normalized_rows):
        is_header = (r_idx == 0)
        trPr = tbl.rows[r_idx]._tr.get_or_add_trPr()

        # Anti-row-split
        trPr.append(parse_xml(r'<w:cantSplit %s/>' % nsdecls("w")))
        # Repeating header on subsequent pages
        if is_header:
            trPr.append(parse_xml(r'<w:tblHeader %s/>' % nsdecls("w")))

        shd_col = "1E3A8A" if is_header else ("F8FAFC" if r_idx % 2 == 1 else "FFFFFF")

        for c_idx, cell_txt in enumerate(row):
            cell = tbl.rows[r_idx].cells[c_idx]
            cell.width = Inches(col_widths_in[c_idx])

            if shd_col != "FFFFFF":
                cell_shd = parse_xml(r'<w:shd %s w:fill="%s"/>' % (nsdecls("w"), shd_col))
                cell._tc.get_or_add_tcPr().append(cell_shd)

            vAlign = parse_xml(r'<w:vAlign %s w:val="center"/>' % nsdecls("w"))
            cell._tc.get_or_add_tcPr().append(vAlign)

            cell_p = cell.paragraphs[0]
            cell_p.paragraph_format.space_before = Pt(1)
            cell_p.paragraph_format.space_after = Pt(1)

            if is_header:
                cell_p.alignment = WD_ALIGN_PARAGRAPH.CENTER if (col_is_num[c_idx] or col_is_short[c_idx]) else WD_ALIGN_PARAGRAPH.LEFT
            elif col_is_num[c_idx]:
                cell_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            elif col_is_short[c_idx]:
                cell_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            else:
                cell_p.alignment = WD_ALIGN_PARAGRAPH.LEFT

            runs = parse_latex_to_runs(cell_txt, bib_db, cited_keys, label_map)
            for cr in runs:
                t = cr.get("text", "")
                if not t:
                    continue
                r = cell_p.add_run(t)
                if is_header or cr.get("bold"):
                    r.bold = True
                if cr.get("italic"):
                    r.italic = True
                if cr.get("sub"):
                    r.font.subscript = True
                if cr.get("sup"):
                    r.font.superscript = True
                if cr.get("mono"):
                    r.font.name = "Consolas"
                    r.font.size = Pt(8.0 if is_landscape else 8.5)
                else:
                    r.font.name = "Calibri"
                    r.font.size = Pt(8.5 if is_landscape else 9.0)

                if is_header:
                    r.font.color.rgb = RGBColor(255, 255, 255)
                else:
                    r.font.color.rgb = RGBColor(31, 41, 55)

    p_after = doc.add_paragraph()
    p_after.paragraph_format.space_before = Pt(0)
    p_after.paragraph_format.space_after = Pt(6)
