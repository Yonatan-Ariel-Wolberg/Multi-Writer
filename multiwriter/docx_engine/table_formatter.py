r"""
Multi-Writer — Tabularium & CodexPage: Booktabs OpenXML Table Formatter
==============================================================================
Module:       multiwriter.docx_engine.table_formatter
Layer:        Dual-Engine Compiler — Tabularium OOXML Tables
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`re`); `python-docx`,
              `multiwriter.docx_engine.styles`, `multiwriter.parser.latex_ast`

Purpose:
    Renders parsed LaTeX tables (`tabular`, `longtable`, `xltabular`,
    `threeparttable`) into ISO/IEC 29500 `.docx` Booktabs tables with
    multi-row/multi-column merges, proportional widths, numeric alignment,
    panel banners, and dedicated `TableNote` footnotes.

Security & Rootless Invariants:
    - Emits `<w:cantSplit/>` on every row and `<w:tblHeader/>` across all
      header rows (including grouped `\multirow` headers) and isolates notes
      in `TableNote` style so `audit_openxml_compliance()` passes cleanly.

Key Exports:
    - `append_seq_caption_prefix`, `format_docx_table`
"""

import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

from multiwriter.docx_engine.styles import add_bookmarks_to_paragraph, append_styled_run_or_hyperlink
from multiwriter.parser.latex_ast import _strip_xml_illegal_chars, parse_latex_to_runs, clean_plain_text

_CT_TBLPR_ORDER = [
    qn("w:tblStyle"),
    qn("w:tblpPr"),
    qn("w:tblOverlap"),
    qn("w:bidiVisual"),
    qn("w:tblStyleRowBandSize"),
    qn("w:tblStyleColBandSize"),
    qn("w:tblW"),
    qn("w:jc"),
    qn("w:tblCellSpacing"),
    qn("w:tblInd"),
    qn("w:tblBorders"),
    qn("w:shd"),
    qn("w:tblLayout"),
    qn("w:tblCellMar"),
    qn("w:tblLook"),
    qn("w:tblCaption"),
    qn("w:tblDescription"),
]
_CT_TBLPR_RANK = {tag: idx for idx, tag in enumerate(_CT_TBLPR_ORDER)}


def _insert_tblpr_child(tblPr, el) -> None:
    """Insert/replace a child element inside `<w:tblPr>` in canonical ISO/IEC 29500 CT_TblPr order."""
    existing = tblPr.find(el.tag)
    if existing is not None:
        tblPr.remove(existing)
    target_rank = _CT_TBLPR_RANK.get(el.tag, len(_CT_TBLPR_ORDER))
    for idx, child in enumerate(tblPr):
        if _CT_TBLPR_RANK.get(child.tag, len(_CT_TBLPR_ORDER)) > target_rank:
            tblPr.insert(idx, el)
            return
    tblPr.append(el)


def _safe_pos_int(val: Any, default: int = 1) -> int:
    try:
        return max(1, int(val))
    except (TypeError, ValueError):
        return default


def _add_para_with_style(doc: Document, style_name: str):
    try:
        return doc.add_paragraph(style=style_name)
    except KeyError:
        return doc.add_paragraph()

try:
    from multi_writer.core.logging_utils import get_logger, log_suppressed
    _logger = get_logger("multiwriter.docx_engine.table_formatter")
except Exception:
    _logger = logging.getLogger("multiwriter.docx_engine.table_formatter")

    def log_suppressed(logger, context, exc, *, level=logging.DEBUG):
        logger.log(level, "%s (%s: %s)", context, type(exc).__name__, exc)


def append_seq_caption_prefix(
    paragraph,
    seq_name: str,
    num_str: str,
    *,
    font_name: str = "Calibri",
    font_size_pt: float = 9.5,
    color_rgb: Tuple[int, int, int] = (30, 58, 138),
    suffix: str = ": ",
) -> None:
    """Append a bold caption prefix with a real ISO/IEC 29500 Word `SEQ` field code.

    Emits e.g. `Figure ` + `[prefix.]` + `{ SEQ Figure \\* ARABIC }` (with cached display
    value) + `: ` so Microsoft Word's auto-updating `TOC \\h \\z \\c "Figure"` and
    `TOC \\h \\z \\c "Table"` fields populate LOF/LOT cleanly on open instead of wiping them.
    """
    seq_clean = _strip_xml_illegal_chars(seq_name or "Figure").strip() or "Figure"
    num_clean = _strip_xml_illegal_chars(num_str or "").strip()

    def _add_styled_caption_run(text: str) -> None:
        safe_txt = _strip_xml_illegal_chars(text)
        r = paragraph.add_run(safe_txt)
        r.bold = True
        r.font.name = font_name
        r.font.size = Pt(font_size_pt)
        r.font.color.rgb = RGBColor(*color_rgb)
        for t_el in r._r.findall(qn("w:t")):
            if safe_txt and (safe_txt[0].isspace() or safe_txt[-1].isspace()):
                t_el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")

    def _append_fld_char(fld_type: str) -> None:
        r_el = OxmlElement("w:r")
        fc = OxmlElement("w:fldChar")
        fc.set(qn("w:fldCharType"), fld_type)
        r_el.append(fc)
        paragraph._p.append(r_el)

    def _append_instr(instr: str) -> None:
        r_el = OxmlElement("w:r")
        it = OxmlElement("w:instrText")
        it.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        it.text = f" {_strip_xml_illegal_chars(instr)} "
        r_el.append(it)
        paragraph._p.append(r_el)

    _add_styled_caption_run(f"{seq_clean} ")
    has_ch_prefix = "." in num_clean
    if has_ch_prefix:
        ch_prefix, seq_val = num_clean.rsplit(".", 1)
        _add_styled_caption_run(f"{ch_prefix}.")
    else:
        seq_val = num_clean or "1"

    seq_tok = f'"{seq_clean.replace(chr(34), "")}"' if any(ch.isspace() for ch in seq_clean) else seq_clean
    # Pin chapter-scoped sequence counters via `\r <n>` so Microsoft Word's
    # `<w:updateFields w:val="true"/>` never drifts Figure 3.1 -> Figure 3.3 on open.
    seq_reset = f" \\r {seq_val}" if (has_ch_prefix and seq_val.isdigit()) else ""
    _append_fld_char("begin")
    _append_instr(f"SEQ {seq_tok} \\* ARABIC{seq_reset}")
    _append_fld_char("separate")
    _add_styled_caption_run(seq_val)
    _append_fld_char("end")

    if suffix:
        _add_styled_caption_run(suffix)


def _normalize_cell_tuple(c: Any) -> Tuple[str, int, int]:
    if isinstance(c, tuple):
        if len(c) >= 3:
            return (_strip_xml_illegal_chars(c[0]), _safe_pos_int(c[1], 1), _safe_pos_int(c[2], 1))
        if len(c) == 2:
            return (_strip_xml_illegal_chars(c[0]), _safe_pos_int(c[1], 1), 1)
        if len(c) == 1:
            return (_strip_xml_illegal_chars(c[0]), 1, 1)
        return ("", 1, 1)
    return (_strip_xml_illegal_chars(c), 1, 1)


def _normalize_row_entry(row: Any) -> Tuple[str, List[Tuple[str, int, int]]]:
    """Normalize a simple or rich row into `(kind, [(text, colspan, rowspan), ...])`."""
    if isinstance(row, dict):
        if row.get("is_panel"):
            return "panel", [(_strip_xml_illegal_chars(row.get("text", "")), _safe_pos_int(row.get("span", 1), 1), 1)]
        if row.get("is_highlighted"):
            cells = row.get("cells", [])
            norm = [_normalize_cell_tuple(c) for c in cells]
            return "highlighted", norm
    if isinstance(row, list):
        norm = [_normalize_cell_tuple(c) for c in row]
        return "normal", norm
    return "normal", [(_strip_xml_illegal_chars(row), 1, 1)]


def _compute_row_width(kind: str, cells: List[Tuple[str, int, int]]) -> int:
    if kind == "panel":
        return cells[0][1] if cells else 1
    return sum(c[1] for c in cells)


def format_docx_table(
    doc: Document,
    caption: Optional[str],
    rows: List[Any],
    is_landscape: bool = False,
    bib_db: Optional[Dict[str, Dict[str, str]]] = None,
    cited_keys: Optional[List[str]] = None,
    label_map: Optional[Dict[str, str]] = None,
    nameref_map: Optional[Dict[str, str]] = None,
    footnotes: Optional[List[str]] = None,
    tab_num: Optional[str] = None,
    raw_caption: Optional[str] = None,
    labels: Optional[List[str]] = None,
    bookmark_state: Optional[Dict[str, Any]] = None,
    header_row_count: Optional[int] = None,
) -> None:
    """Format and append a fully styled native OpenXML table to the document."""
    if not rows:
        return

    norm_rows = [_normalize_row_entry(r) for r in rows]
    non_panel_widths = [_compute_row_width(k, c) for k, c in norm_rows if k != "panel"]
    if non_panel_widths:
        target_cols = max(non_panel_widths)
    else:
        target_cols = max((_compute_row_width(k, c) for k, c in norm_rows), default=1)
    target_cols = max(1, target_cols)

    bookmarks_placed = False

    # Caption paragraph (with keep_with_next so table never detaches from caption)
    cap_source = raw_caption if raw_caption is not None else caption
    if cap_source:
        cap_source = _strip_xml_illegal_chars(cap_source)
        p_cap = _add_para_with_style(doc, "Caption")
        p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_cap.paragraph_format.space_before = Pt(8)
        p_cap.paragraph_format.space_after = Pt(4)
        p_cap.paragraph_format.keep_with_next = True
        p_cap.paragraph_format.widow_control = True

        if tab_num:
            append_seq_caption_prefix(
                p_cap,
                "Table",
                tab_num,
                font_name="Calibri",
                font_size_pt=9.5,
                color_rgb=(0, 0, 0),
                suffix=": ",
            )

        runs_cap = parse_latex_to_runs(
            cap_source,
            bib_db=bib_db,
            cited_keys=cited_keys,
            label_map=label_map,
            nameref_map=nameref_map,
        )
        for cr in runs_cap:
            append_styled_run_or_hyperlink(
                p_cap,
                cr,
                font_name="Calibri",
                font_size_pt=9.5,
                mono_size_pt=9.0,
                color_rgb=(0, 0, 0),
            )
        if labels:
            add_bookmarks_to_paragraph(p_cap, labels, bookmark_state)
            bookmarks_placed = True

    # Build expanded logical grid resolving horizontal (\multicolumn) and vertical (\multirow)
    # spans ahead of python-docx cell creation while preventing overlapping span collisions
    num_rows = len(norm_rows)
    grid: List[List[Optional[Dict[str, Any]]]] = [[None] * target_cols for _ in range(num_rows)]

    def _truncate_vertical_spans_before(cut_row: int) -> None:
        """Terminate any active vertical rowspan extending into `cut_row` cleanly before a panel banner."""
        for rr in range(cut_row):
            for cc in range(target_cols):
                slot = grid[rr][cc]
                if not slot or slot.get("skip"):
                    continue
                old_rspan = int(slot.get("rowspan", 1))
                if rr + old_rspan > cut_row:
                    new_rspan = max(1, cut_row - rr)
                    slot["rowspan"] = new_rspan
                    cspan_s = int(slot.get("colspan", 1))
                    for dr in range(new_rspan, old_rspan):
                        for dc in range(cspan_s):
                            if rr + dr < num_rows and cc + dc < target_cols:
                                if grid[rr + dr][cc + dc] and grid[rr + dr][cc + dc].get("skip"):
                                    grid[rr + dr][cc + dc] = None

    for r_idx, (kind, cells) in enumerate(norm_rows):
        if kind == "panel":
            _truncate_vertical_spans_before(r_idx)
            txt = cells[0][0] if cells else ""
            grid[r_idx][0] = {"text": txt, "colspan": target_cols, "rowspan": 1, "kind": "panel"}
            for c_skip in range(1, target_cols):
                grid[r_idx][c_skip] = {"skip": True}
            continue

        c_cursor = 0
        for txt, cspan, rspan in cells:
            # Consume empty LaTeX '&' follower cell(s) beneath an active vertical \multirow span
            # so trailing cells NEVER shift right and the rightmost column is NEVER dropped!
            if (
                c_cursor < target_cols
                and grid[r_idx][c_cursor] is not None
                and grid[r_idx][c_cursor].get("skip")
                and (not txt.strip() or (rspan == 1 and not clean_plain_text(txt).strip()))
            ):
                remaining = cspan
                while (
                    remaining > 0
                    and c_cursor < target_cols
                    and grid[r_idx][c_cursor] is not None
                    and grid[r_idx][c_cursor].get("skip")
                ):
                    c_cursor += 1
                    remaining -= 1
                if remaining == 0:
                    continue
                cspan = remaining

            while c_cursor < target_cols and grid[r_idx][c_cursor] is not None:
                c_cursor += 1
            if c_cursor >= target_cols:
                break

            # Clip horizontal colspan at the first occupied slot in `r_idx` (e.g., active \multirow)
            max_free_cspan = 0
            while (
                c_cursor + max_free_cspan < target_cols
                and max_free_cspan < cspan
                and grid[r_idx][c_cursor + max_free_cspan] is None
            ):
                max_free_cspan += 1
            eff_cspan = max(1, max_free_cspan)

            # Clip vertical rowspan at the first occupied slot in subsequent rows
            max_free_rspan = 1
            while r_idx + max_free_rspan < num_rows and max_free_rspan < rspan:
                if any(
                    grid[r_idx + max_free_rspan][c_cursor + dc] is not None
                    for dc in range(eff_cspan)
                ):
                    break
                max_free_rspan += 1
            eff_rspan = max(1, max_free_rspan)

            grid[r_idx][c_cursor] = {
                "text": txt,
                "colspan": eff_cspan,
                "rowspan": eff_rspan,
                "kind": kind,
            }
            for dr in range(eff_rspan):
                for dc in range(eff_cspan):
                    if dr == 0 and dc == 0:
                        continue
                    if r_idx + dr < num_rows and c_cursor + dc < target_cols:
                        grid[r_idx + dr][c_cursor + dc] = {"skip": True, "origin": (r_idx, c_cursor)}
            c_cursor += eff_cspan

        for c_fill in range(target_cols):
            if grid[r_idx][c_fill] is None:
                grid[r_idx][c_fill] = {"text": "", "colspan": 1, "rowspan": 1, "kind": kind}

    # Detect multi-row grouped headers (\multirow rowspan > 1, booktabs \multicolumn + \cmidrule,
    # or explicit header_row_count passed from parse_latex_table_block_rich; supports explicit 0)
    explicit_hdr: Optional[int] = None
    if header_row_count is not None:
        try:
            explicit_hdr = max(0, min(num_rows, int(header_row_count)))
        except (TypeError, ValueError):
            explicit_hdr = None

    if explicit_hdr == 0:
        eff_header_rows = 0
    else:
        eff_header_rows = explicit_hdr if explicit_hdr is not None else 1
        if num_rows > 1 and explicit_hdr is None:
            row0_max_rspan = max(
                (
                    int(cell.get("rowspan", 1))
                    for cell in grid[0]
                    if cell and not cell.get("skip")
                ),
                default=1,
            )
            if 1 < row0_max_rspan < num_rows and row0_max_rspan <= 3:
                eff_header_rows = max(eff_header_rows, row0_max_rspan)
            # Also detect 2-row grouped booktabs headers (\multicolumn in row 0 + non-numeric subheaders in row 1)
            if eff_header_rows == 1 and num_rows >= 3 and norm_rows[1][0] == "normal":
                row0_has_mcol = any(
                    cell and not cell.get("skip") and int(cell.get("colspan", 1)) > 1
                    for cell in grid[0]
                )
                if row0_has_mcol:
                    row1_vals = [
                        clean_plain_text(cell.get("text", ""), bib_db, None, label_map, nameref_map).strip()
                        for cell in grid[1]
                        if cell and not cell.get("skip")
                    ]
                    non_empty_r1 = [v for v in row1_vals if v]
                    if non_empty_r1 and not any(re.match(r"^[-+−±]?\d+(?:[.,]\d+)?%?$", v) for v in non_empty_r1):
                        eff_header_rows = 2
    header_row_count = eff_header_rows

    tbl = doc.add_table(rows=num_rows, cols=target_cols)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER

    # Authentic LaTeX Booktabs border schema (1.5pt #000000 top/bottom, zero vertical or body insideH lines)
    borders = parse_xml(
        r"""
        <w:tblBorders %s>
            <w:top w:val="single" w:sz="12" w:space="0" w:color="000000"/>
            <w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>
            <w:bottom w:val="single" w:sz="12" w:space="0" w:color="000000"/>
            <w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>
            <w:insideH w:val="none" w:sz="0" w:space="0" w:color="auto"/>
            <w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>
        </w:tblBorders>
    """
        % nsdecls("w")
    )
    _insert_tblpr_child(tbl._tbl.tblPr, borders)

    # Compact academic Booktabs cell padding in canonical CT_TblPr order (before tblLook)
    pad_lr = "65" if target_cols >= 8 else "90"
    tbl_mar = parse_xml(
        r"""
        <w:tblCellMar %s>
            <w:top w:w="40" w:type="dxa"/>
            <w:bottom w:w="40" w:type="dxa"/>
            <w:left w:w="%s" w:type="dxa"/>
            <w:right w:w="%s" w:type="dxa"/>
        </w:tblCellMar>
    """
        % (nsdecls("w"), pad_lr, pad_lr)
    )
    _insert_tblpr_child(tbl._tbl.tblPr, tbl_mar)

    # Proportional column widths honoring active section geometry when available
    avail_width_in = 9.4 if is_landscape else 6.4
    try:
        if doc.sections:
            sec_cur = doc.sections[-1]
            if sec_cur.page_width and sec_cur.left_margin is not None and sec_cur.right_margin is not None:
                sec_avail = (sec_cur.page_width - sec_cur.left_margin - sec_cur.right_margin) / 914400.0
                if sec_avail >= 1.5:
                    avail_width_in = sec_avail
    except Exception as exc:
        log_suppressed(_logger, "Failed reading section geometry width for table; using fallback", exc)
    col_max_lens = []
    for c_idx in range(target_cols):
        max_l = 4
        for r_idx in range(num_rows):
            cell_info = grid[r_idx][c_idx]
            if cell_info and not cell_info.get("skip") and cell_info.get("colspan", 1) == 1:
                plain = clean_plain_text(cell_info.get("text", ""), bib_db, None, label_map, nameref_map)
                max_l = max(max_l, min(len(plain), 60))
        col_max_lens.append(max_l)

    total_len = max(sum(col_max_lens), 1)
    min_col_w = 0.45 if target_cols >= 8 else 0.55
    col_widths_in = [max(min_col_w, (cl / float(total_len)) * avail_width_in) for cl in col_max_lens]
    scale_w = avail_width_in / float(max(sum(col_widths_in), 0.1))
    col_widths_in = [w * scale_w for w in col_widths_in]

    # Sync both low-level <w:gridCol w:w="twips"> (1 in = 1440 twips) and python-docx column widths
    grid_cols = tbl._tbl.tblGrid.findall(qn("w:gridCol"))
    for i, w_in in enumerate(col_widths_in):
        if i < len(grid_cols):
            grid_cols[i].set(qn("w:w"), str(int(w_in * 1440)))
        tbl.columns[i].width = Inches(w_in)

    # Numeric & short-token column alignment heuristic
    num_re = re.compile(r"^[-+−±<>≤≥]?[0-9,]+(\.[0-9]+)?(%|x|×|bp|kb|mb|gb|s|m|h|e[-+]?[0-9]+)?$", re.IGNORECASE)
    col_is_num: List[bool] = []
    col_is_short: List[bool] = []
    for c_idx in range(target_cols):
        num_hits = 0
        val_count = 0
        max_char_len = 0
        for r_idx in range(header_row_count, num_rows):
            info = grid[r_idx][c_idx]
            if not info or info.get("skip") or info.get("colspan", 1) > 1:
                continue
            val = clean_plain_text(info.get("text", ""), bib_db, None, label_map, nameref_map).strip()
            if val and val not in ("—", "-", "–", "n/a", "N/A"):
                val_count += 1
                max_char_len = max(max_char_len, len(val))
                if num_re.match(val) or re.match(r"^\d[\d,\.\s/%×x\-–±\(\)\[\]]+$", val):
                    num_hits += 1
        col_is_num.append(val_count > 0 and (num_hits / float(val_count)) >= 0.55)
        col_is_short.append(max_char_len <= 9)

    if target_cols >= 10:
        body_pt = 7.5
        mono_pt = 7.0
    elif target_cols >= 7:
        body_pt = 8.0
        mono_pt = 7.5
    else:
        body_pt = 8.5
        mono_pt = 8.0

    # Populate & merge cells
    for r_idx in range(num_rows):
        is_header = r_idx < header_row_count
        row_kind = norm_rows[r_idx][0]
        trPr = tbl.rows[r_idx]._tr.get_or_add_trPr()

        # Anti-row split on every row
        trPr.append(parse_xml(r'<w:cantSplit %s/>' % nsdecls("w")))
        if is_header:
            trPr.append(parse_xml(r'<w:tblHeader %s/>' % nsdecls("w")))

        # Authentic LaTeX Booktabs: white headers & data rows, highlight ONLY \rowcolor{processfill} (#E8F5E9)
        if row_kind == "highlighted":
            shd_col = "E8F5E9"
        else:
            shd_col = "FFFFFF"

        for c_idx in range(target_cols):
            info = grid[r_idx][c_idx]
            if not info or info.get("skip"):
                continue

            cspan = info.get("colspan", 1)
            rspan = info.get("rowspan", 1)
            cell = tbl.rows[r_idx].cells[c_idx]

            if cspan > 1 or rspan > 1:
                end_r = min(num_rows - 1, r_idx + rspan - 1)
                end_c = min(target_cols - 1, c_idx + cspan - 1)
                try:
                    cell.merge(tbl.rows[end_r].cells[end_c])
                except Exception as merge_exc:
                    log_suppressed(_logger, f"DOCX table cell merge ({r_idx},{c_idx})->({end_r},{end_c}) skipped", merge_exc)

            span_w = sum(col_widths_in[c_idx : min(target_cols, c_idx + cspan)])
            cell.width = Inches(span_w)

            tcPr = cell._tc.get_or_add_tcPr()
            if shd_col != "FFFFFF":
                tcPr.append(parse_xml(r'<w:shd %s w:val="clear" w:fill="%s"/>' % (nsdecls("w"), shd_col)))
            if is_header and r_idx == header_row_count - 1:
                tcPr.append(
                    parse_xml(
                        r'<w:tcBorders %s><w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/></w:tcBorders>'
                        % nsdecls("w")
                    )
                )
            elif row_kind == "panel":
                tcPr.append(
                    parse_xml(
                        r'<w:tcBorders %s><w:top w:val="single" w:sz="6" w:space="0" w:color="000000"/><w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/></w:tcBorders>'
                        % nsdecls("w")
                    )
                )
            tcPr.append(parse_xml(r'<w:vAlign %s w:val="center"/>' % nsdecls("w")))

            cell_p = cell.paragraphs[0]
            cell_p.paragraph_format.space_before = Pt(1.5)
            cell_p.paragraph_format.space_after = Pt(1.5)
            cell_p.paragraph_format.line_spacing = 1.05

            if row_kind == "panel":
                cell_p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            elif is_header:
                cell_p.alignment = (
                    WD_ALIGN_PARAGRAPH.CENTER
                    if (cspan > 1 or col_is_num[c_idx] or col_is_short[c_idx])
                    else WD_ALIGN_PARAGRAPH.LEFT
                )
            elif col_is_num[c_idx] and cspan == 1:
                cell_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            elif col_is_short[c_idx] and cspan == 1:
                cell_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            else:
                cell_p.alignment = WD_ALIGN_PARAGRAPH.LEFT

            rgb_tuple = (0, 0, 0)

            runs = parse_latex_to_runs(
                info.get("text", ""),
                bib_db=bib_db,
                cited_keys=cited_keys,
                label_map=label_map,
                nameref_map=nameref_map,
            )
            for cr in runs:
                append_styled_run_or_hyperlink(
                    cell_p,
                    cr,
                    font_name="Calibri",
                    font_size_pt=body_pt,
                    mono_size_pt=mono_pt,
                    color_rgb=rgb_tuple,
                    force_bold=(is_header or row_kind == "panel"),
                )

            if not bookmarks_placed and labels and r_idx == 0 and c_idx == 0:
                add_bookmarks_to_paragraph(cell_p, labels, bookmark_state)
                bookmarks_placed = True

    # Render post-tabular footnotes using dedicated TableNote style (zero #38 body font drift!)
    if footnotes:
        for fn in footnotes:
            fn_s = _strip_xml_illegal_chars(fn or "").strip()
            if not fn_s:
                continue
            p_fn = _add_para_with_style(doc, "TableNote")
            p_fn.paragraph_format.space_before = Pt(2)
            p_fn.paragraph_format.space_after = Pt(3)
            p_fn.paragraph_format.widow_control = True
            for cr in parse_latex_to_runs(
                fn_s,
                bib_db=bib_db,
                cited_keys=cited_keys,
                label_map=label_map,
                nameref_map=nameref_map,
            ):
                append_styled_run_or_hyperlink(
                    p_fn,
                    cr,
                    font_name="Calibri",
                    font_size_pt=8.5,
                    mono_size_pt=8.0,
                    color_rgb=(71, 85, 105),
                )
    else:
        p_after = _add_para_with_style(doc, "TableNote")
        p_after.paragraph_format.space_before = Pt(0)
        p_after.paragraph_format.space_after = Pt(4)
