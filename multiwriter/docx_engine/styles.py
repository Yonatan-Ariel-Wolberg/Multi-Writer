"""
Multi-Writer — OpenXML Style System, Bookmarks & Hyperlinks
======================================================================
Module:       multiwriter.docx_engine.styles
Layer:        Dual-Engine Compiler
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (re); python-docx; multiwriter.parser.latex_ast

Purpose:
    Registers semantic ISO/IEC 29500 paragraph styles (`Normal`, `Heading 1-4`,
    `Title`, `Subtitle`, `Caption`, `TableNote`, `Bibliography`, `TOCEntry`,
    `CodeBlock`, `CalloutQuote`, `EquationText`), native Word bookmarks, and
    clickable internal/external `<w:hyperlink>` runs.

Key Invariants & Design Notes:
    - Enforces uniform body typography (`Normal` Calibri 11pt) and segregates
      table footnotes/captions into dedicated styles to satisfy the #38 body
      font-consistency audit gate.
    - Injects explicit `<w:outlineLvl>` and `keep_with_next` on Heading 1-4 for
      Word Navigation Pane hierarchy and restricts external hyperlinks to safe
      schemes (`http`, `https`, `ftp`, `mailto`).
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from docx import Document
from docx.shared import Pt, RGBColor, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.style import WD_STYLE_TYPE
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

from multiwriter.parser.latex_ast import sanitize_bookmark_name


_SAFE_URL_SCHEME_RE = re.compile(r"^(?:https?|ftp|mailto):", re.IGNORECASE)


def _get_or_add_style(doc: Document, name: str, base_name: str = "Normal"):
    try:
        return doc.styles[name]
    except KeyError:
        st = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        st.base_style = doc.styles[base_name]
        return st


def _get_or_add_char_style(doc: Document, name: str):
    try:
        return doc.styles[name]
    except KeyError:
        return doc.styles.add_style(name, WD_STYLE_TYPE.CHARACTER)


def _enforce_mono_10pt_rpr(style_el, *, shading_fill: Optional[str] = None) -> None:
    """Guarantee explicit 10 pt monospace (<w:sz w:val='20'/> and <w:szCs w:val='20'/>) on a style."""
    rPr = style_el.get_or_add_rPr()
    for tag_local in ("rFonts", "sz", "szCs"):
        existing = rPr.find(qn(f"w:{tag_local}"))
        if existing is not None:
            rPr.remove(existing)
    rFonts = OxmlElement("w:rFonts")
    for attr in ("ascii", "hAnsi", "cs", "eastAsia"):
        rFonts.set(qn(f"w:{attr}"), "Consolas")
    rPr.insert(0, rFonts)
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), "20")
    rPr.append(sz)
    szCs = OxmlElement("w:szCs")
    szCs.set(qn("w:val"), "20")
    rPr.append(szCs)
    if shading_fill:
        existing_shd = rPr.find(qn("w:shd"))
        if existing_shd is not None:
            rPr.remove(existing_shd)
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:fill"), shading_fill)
        rPr.append(shd)


def setup_document_styles(doc: Document) -> None:
    """Register and tune native OpenXML styles with outline levels and widow control."""
    styles = doc.styles

    # Normal body style — strict single uniform body font family & size (Calibri 11pt)
    normal = styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11.0)
    normal.font.color.rgb = RGBColor(31, 41, 55)  # Slate 800
    normal.paragraph_format.line_spacing = 1.35
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.widow_control = True

    # Heading palettes with explicit w:outlineLvl and w:keepNext
    heading_specs = [
        ("Heading 1", 18.0, RGBColor(30, 58, 138), Pt(14), Pt(6), 0),   # Navy
        ("Heading 2", 14.0, RGBColor(30, 58, 138), Pt(12), Pt(4), 1),
        ("Heading 3", 12.0, RGBColor(51, 65, 85),  Pt(8),  Pt(3), 2),   # Slate 700
        ("Heading 4", 11.0, RGBColor(71, 85, 105), Pt(6),  Pt(2), 3),   # Slate 600
    ]

    for name, size_pt, color, sp_before, sp_after, outline_lvl in heading_specs:
        h_style = _get_or_add_style(doc, name)
        h_style.font.name = "Calibri"
        h_style.font.size = Pt(size_pt)
        h_style.font.bold = True
        h_style.font.color.rgb = color
        h_style.paragraph_format.space_before = sp_before
        h_style.paragraph_format.space_after = sp_after
        h_style.paragraph_format.keep_with_next = True
        h_style.paragraph_format.widow_control = True

        pPr = h_style._element.get_or_add_pPr()
        if pPr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}outlineLvl") is None:
            pPr.append(parse_xml(f'<w:outlineLvl {nsdecls("w")} w:val="{outline_lvl}"/>'))

    # Title / Subtitle (for titlepage — semantic style separate from body prose)
    title_st = _get_or_add_style(doc, "Title")
    title_st.font.name = "Calibri"
    title_st.font.size = Pt(16.0)
    title_st.font.bold = True
    title_st.font.color.rgb = RGBColor(15, 23, 42)
    title_st.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_st.paragraph_format.space_before = Pt(12)
    title_st.paragraph_format.space_after = Pt(12)

    sub_st = _get_or_add_style(doc, "Subtitle")
    sub_st.font.name = "Calibri"
    sub_st.font.size = Pt(11.5)
    sub_st.font.color.rgb = RGBColor(31, 41, 55)
    sub_st.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub_st.paragraph_format.space_before = Pt(4)
    sub_st.paragraph_format.space_after = Pt(6)

    # Caption style
    cap_style = _get_or_add_style(doc, "Caption")
    cap_style.font.name = "Calibri"
    cap_style.font.size = Pt(9.5)
    cap_style.font.italic = False
    cap_style.font.color.rgb = RGBColor(71, 85, 105)
    cap_style.paragraph_format.space_before = Pt(4)
    cap_style.paragraph_format.space_after = Pt(8)
    cap_style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap_style.paragraph_format.widow_control = True

    # TableNote style (footnotes beneath tables — avoids Normal font-size drift)
    tn_style = _get_or_add_style(doc, "TableNote")
    tn_style.font.name = "Calibri"
    tn_style.font.size = Pt(8.5)
    tn_style.font.color.rgb = RGBColor(71, 85, 105)
    tn_style.paragraph_format.line_spacing = 1.15
    tn_style.paragraph_format.space_before = Pt(2)
    tn_style.paragraph_format.space_after = Pt(4)
    tn_style.paragraph_format.widow_control = True

    # Bibliography style (hanging indent, 10pt)
    bib_style = _get_or_add_style(doc, "Bibliography")
    bib_style.font.name = "Calibri"
    bib_style.font.size = Pt(10.0)
    bib_style.font.color.rgb = RGBColor(31, 41, 55)
    bib_style.paragraph_format.left_indent = Inches(0.4)
    bib_style.paragraph_format.first_line_indent = Inches(-0.4)
    bib_style.paragraph_format.line_spacing = 1.15
    bib_style.paragraph_format.space_after = Pt(4)
    bib_style.paragraph_format.widow_control = True

    # TOC / LOF / LOT entry style
    toc_style = _get_or_add_style(doc, "TOCEntry")
    toc_style.font.name = "Calibri"
    toc_style.font.size = Pt(10.0)
    toc_style.font.color.rgb = RGBColor(31, 41, 55)
    toc_style.paragraph_format.line_spacing = 1.15
    toc_style.paragraph_format.space_after = Pt(2)

    # CodeBlock style — strict 10 pt monospace (w:sz w:val="20", w:szCs w:val="20"), 1.15 spacing, preserved indentation
    code_style = _get_or_add_style(doc, "CodeBlock")
    code_style.font.name = "Consolas"
    code_style.font.size = Pt(10.0)
    code_style.font.color.rgb = RGBColor(15, 23, 42)
    code_style.paragraph_format.line_spacing = 1.15
    code_style.paragraph_format.space_before = Pt(2)
    code_style.paragraph_format.space_after = Pt(2)
    code_style.paragraph_format.left_indent = Inches(0.0)
    code_style.paragraph_format.first_line_indent = Inches(0.0)
    code_style.paragraph_format.widow_control = True
    _enforce_mono_10pt_rpr(code_style._element)

    # CodeInline character style — strict 10 pt monospace (w:sz w:val="20", w:szCs w:val="20") with subtle shading
    code_inline_style = _get_or_add_char_style(doc, "CodeInline")
    code_inline_style.font.name = "Consolas"
    code_inline_style.font.size = Pt(10.0)
    code_inline_style.font.color.rgb = RGBColor(30, 41, 59)
    _enforce_mono_10pt_rpr(code_inline_style._element, shading_fill="F1F5F9")

    # CalloutQuote style (for tcolorbox content)
    call_style = _get_or_add_style(doc, "CalloutQuote")
    call_style.font.name = "Calibri"
    call_style.font.size = Pt(10.5)
    call_style.font.color.rgb = RGBColor(31, 41, 55)
    call_style.paragraph_format.line_spacing = 1.25
    call_style.paragraph_format.space_before = Pt(2)
    call_style.paragraph_format.space_after = Pt(4)

    # EquationText style (for equation labels / display math containers)
    eq_style = _get_or_add_style(doc, "EquationText")
    eq_style.font.name = "Calibri"
    eq_style.font.size = Pt(10.5)
    eq_style.font.color.rgb = RGBColor(15, 23, 42)
    eq_style.paragraph_format.space_before = Pt(2)
    eq_style.paragraph_format.space_after = Pt(2)


def add_bookmarks_to_paragraph(
    paragraph,
    labels: Optional[List[str]],
    bookmark_state: Optional[Dict[str, Any]] = None,
) -> List[str]:
    """Wrap `paragraph` with native `<w:bookmarkStart>` / `<w:bookmarkEnd>` for each LaTeX label."""
    if not labels:
        return []
    if bookmark_state is None:
        bookmark_state = {"next_id": 1, "seen": set()}
    seen = bookmark_state.setdefault("seen", set())

    added: List[str] = []
    p_el = paragraph._p
    # OpenXML requires <w:bookmarkStart> to appear AFTER <w:pPr> (first child of <w:p>)
    pPr = p_el.find(qn("w:pPr"))
    insert_idx = (list(p_el).index(pPr) + 1) if pPr is not None else 0

    for lbl in labels:
        raw_lbl = (lbl or "").strip()
        if not raw_lbl:
            continue
        bm_name = sanitize_bookmark_name(raw_lbl)
        if bm_name in seen:
            continue
        seen.add(bm_name)
        bm_id = str(bookmark_state.get("next_id", 1))
        bookmark_state["next_id"] = int(bm_id) + 1

        bm_start = OxmlElement("w:bookmarkStart")
        bm_start.set(qn("w:id"), bm_id)
        bm_start.set(qn("w:name"), bm_name)

        bm_end = OxmlElement("w:bookmarkEnd")
        bm_end.set(qn("w:id"), bm_id)

        p_el.insert(insert_idx, bm_start)
        insert_idx += 1
        p_el.append(bm_end)
        added.append(bm_name)

    return added


def _build_hyperlink_run_xml(
    text: str,
    cr: Dict[str, Any],
    font_name: str,
    font_size_pt: float,
    mono_size_pt: float,
    link_color_hex: str,
    underline_link: bool = False,
    inherit_heading: bool = False,
    force_bold: bool = False,
):
    r_el = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")

    is_mono = bool(cr.get("mono"))
    eff_font = "Consolas" if is_mono else font_name
    eff_sz_pt = mono_size_pt if is_mono else font_size_pt

    if not inherit_heading or is_mono:
        rFonts = OxmlElement("w:rFonts")
        rFonts.set(qn("w:ascii"), eff_font)
        rFonts.set(qn("w:hAnsi"), eff_font)
        rFonts.set(qn("w:cs"), eff_font)
        rPr.append(rFonts)

    if force_bold or cr.get("bold"):
        rPr.append(OxmlElement("w:b"))
    if cr.get("italic"):
        rPr.append(OxmlElement("w:i"))
    if underline_link or cr.get("underline"):
        u = OxmlElement("w:u")
        u.set(qn("w:val"), "single")
        rPr.append(u)
    if cr.get("sub"):
        va = OxmlElement("w:vertAlign")
        va.set(qn("w:val"), "subscript")
        rPr.append(va)
    elif cr.get("sup"):
        va = OxmlElement("w:vertAlign")
        va.set(qn("w:val"), "superscript")
        rPr.append(va)

    if not inherit_heading:
        col = OxmlElement("w:color")
        col.set(qn("w:val"), link_color_hex)
        rPr.append(col)
        sz_val = str(int(round(eff_sz_pt * 2)))
        sz = OxmlElement("w:sz")
        sz.set(qn("w:val"), sz_val)
        rPr.append(sz)
        szCs = OxmlElement("w:szCs")
        szCs.set(qn("w:val"), sz_val)
        rPr.append(szCs)

    r_el.append(rPr)
    t_el = OxmlElement("w:t")
    # Preserve leading/trailing spaces in OOXML runs so adjacent styled tokens do not collapse
    if text and (text[0].isspace() or text[-1].isspace()):
        t_el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t_el.text = text
    r_el.append(t_el)
    return r_el


def append_styled_run_or_hyperlink(
    paragraph,
    cr: Dict[str, Any],
    font_name: str = "Calibri",
    font_size_pt: float = 11.0,
    mono_size_pt: float = 10.0,
    color_rgb: Tuple[int, int, int] = (31, 41, 55),
    inherit_heading: bool = False,
    force_bold: bool = False,
) -> None:
    """Append a native Word run, internal `<w:hyperlink w:anchor>`, or external `<w:hyperlink r:id>`."""
    t = cr.get("text", "")
    if not t:
        return

    anchor = cr.get("anchor")
    url = cr.get("url")

    if anchor:
        hl = OxmlElement("w:hyperlink")
        hl.set(qn("w:anchor"), anchor)
        hl.set(qn("w:history"), "1")
        link_hex = f"{color_rgb[0]:02X}{color_rgb[1]:02X}{color_rgb[2]:02X}"
        if color_rgb == (31, 41, 55):
            link_hex = "1E3A8A"
        hl.append(
            _build_hyperlink_run_xml(
                t,
                cr,
                font_name=font_name,
                font_size_pt=font_size_pt,
                mono_size_pt=mono_size_pt,
                link_color_hex=link_hex,
                underline_link=False,
                inherit_heading=inherit_heading,
                force_bold=force_bold,
            )
        )
        paragraph._p.append(hl)
        return

    if url and _SAFE_URL_SCHEME_RE.match(url.strip()):
        r_id = paragraph.part.relate_to(url.strip(), RT.HYPERLINK, is_external=True)
        hl = OxmlElement("w:hyperlink")
        hl.set(qn("r:id"), r_id)
        hl.set(qn("w:history"), "1")
        link_hex = "FFFFFF" if color_rgb == (255, 255, 255) else "1D4ED8"
        hl.append(
            _build_hyperlink_run_xml(
                t,
                cr,
                font_name=font_name,
                font_size_pt=font_size_pt,
                mono_size_pt=mono_size_pt,
                link_color_hex=link_hex,
                underline_link=True,
                inherit_heading=inherit_heading,
                force_bold=force_bold,
            )
        )
        paragraph._p.append(hl)
        return

    r = paragraph.add_run(t)
    if force_bold or cr.get("bold"):
        r.bold = True
    if cr.get("italic"):
        r.italic = True
    if cr.get("underline"):
        r.underline = True
    if cr.get("sub"):
        r.font.subscript = True
    if cr.get("sup"):
        r.font.superscript = True
    if cr.get("mono"):
        r.font.name = "Consolas"
        if not inherit_heading:
            r.font.size = Pt(mono_size_pt)
            r.font.color.rgb = RGBColor(255, 255, 255) if color_rgb == (255, 255, 255) else RGBColor(15, 47, 87)
    elif not inherit_heading:
        r.font.name = font_name
        r.font.size = Pt(font_size_pt)
        r.font.color.rgb = RGBColor(*color_rgb)
