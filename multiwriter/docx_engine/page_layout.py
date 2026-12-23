"""
Multi-Writer — Folio Canvas: OpenXML Page Layout, Margins & Section Breaks
==============================================================================
Module:       multiwriter.docx_engine.page_layout
Layer:        Dual-Engine Compiler — Folio Canvas Geometry & Sections
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: `python-docx` (`Document`, `shared`, `enum`, `oxml`)

Purpose:
    Configures ISO/IEC 29500 `.docx` page geometry, A4/Letter/LaTeX-derived
    margins, title-page header suppression (`w:titlePg`), dynamic `PAGE` /
    `NUMPAGES` footers, and Portrait <-> Landscape section transitions.

Security & Rootless Invariants:
    - Unlinks headers/footers (`is_linked_to_previous = False`) on new
      sections to isolate running chrome and injects `<w:updateFields w:val="true"/>`
      in `word/settings.xml` for automatic field refresh on open.

Key Exports:
    - `enable_update_fields_on_open`, `apply_layout_margins_and_size`,
      `setup_page_geometry`, `setup_section_header_footer`,
      `start_landscape_section`, `end_landscape_section`
"""

import math
from typing import Any, Dict, Optional

from docx import Document
from docx.shared import Inches, Mm, Pt, RGBColor
from docx.enum.section import WD_SECTION, WD_ORIENTATION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn

from multiwriter.parser.latex_ast import _strip_xml_illegal_chars


_PAPER_SIZES_MM: Dict[str, tuple] = {
    "a3paper": (297.0, 420.0),
    "a4paper": (210.0, 297.0),
    "a5paper": (148.0, 210.0),
    "b5paper": (176.0, 250.0),
    "letterpaper": (215.9, 279.4),
    "legalpaper": (215.9, 355.6),
    "executivepaper": (184.15, 266.7),
}

_CT_SETTINGS_AFTER_UPDATE_FIELDS = frozenset({
    qn("w:compat"),
    qn("w:docVars"),
    qn("w:rsids"),
    qn("m:mathPr"),
    qn("w:attachedSchema"),
    qn("w:themeFontLang"),
    qn("w:clrSchemeMapping"),
    qn("w:doNotIncludeSubdocsInStats"),
    qn("w:doNotAutoCompressPictures"),
    qn("w:decimalSymbol"),
    qn("w:listSeparator"),
})


def enable_update_fields_on_open(doc: Document) -> None:
    """Set `<w:updateFields w:val="true"/>` in `word/settings.xml` in valid CT_Settings XSD order."""
    settings_el = doc.settings.element
    existing = settings_el.find(qn("w:updateFields"))
    if existing is not None:
        existing.set(qn("w:val"), "true")
        return
    uf = parse_xml(f'<w:updateFields {nsdecls("w")} w:val="true"/>')
    insert_at = len(settings_el)
    for idx, child in enumerate(settings_el):
        if child.tag in _CT_SETTINGS_AFTER_UPDATE_FIELDS or child.tag.endswith("}mathPr"):
            insert_at = idx
            break
    settings_el.insert(insert_at, uf)


def _safe_finite_float(val: Any, default: float) -> float:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(f):
        return default
    return f


def _clamp_mm(val: Any, lo: float = 5.0, hi: float = 80.0, default: float = 25.4) -> float:
    f = _safe_finite_float(val, default)
    return max(lo, min(hi, f))


def _clamp_page_dim_mm(val: Any, default: float, lo: float = 50.0, hi: float = 1189.0) -> float:
    f = _safe_finite_float(val, default)
    if f <= 0:
        return default
    return max(lo, min(hi, f))


def apply_layout_margins_and_size(
    sec,
    layout: Optional[Dict[str, Any]] = None,
    landscape: bool = False,
) -> None:
    """Apply paper dimensions, orientation, and margins from extracted LaTeX layout to a Word section.

    Validates finite positive dimensions and enforces usable printable area (>= 30% of page
    width and height) so extreme or non-finite margin/dimension inputs never crash or invert pages.
    """
    if not layout:
        if landscape:
            sec.orientation = WD_ORIENTATION.LANDSCAPE
            sec.page_width = Inches(11.69)
            sec.page_height = Inches(8.27)
            sec.top_margin = Inches(0.8)
            sec.bottom_margin = Inches(0.8)
            sec.left_margin = Inches(1.0)
            sec.right_margin = Inches(1.0)
        else:
            sec.orientation = WD_ORIENTATION.PORTRAIT
            sec.page_width = Inches(8.27)    # A4 Width
            sec.page_height = Inches(11.69)  # A4 Height
            sec.top_margin = Inches(1.0)
            sec.bottom_margin = Inches(1.0)
            sec.left_margin = Inches(1.2)    # 3.0 cm binding margin
            sec.right_margin = Inches(1.0)
        return

    # Determine base portrait dimensions in mm (clamped to [50, 1189] mm with A4 fallback on non-finite/<=0)
    if "page_width_mm" in layout and "page_height_mm" in layout:
        base_w_mm = _clamp_page_dim_mm(layout["page_width_mm"], 210.0)
        base_h_mm = _clamp_page_dim_mm(layout["page_height_mm"], 297.0)
    elif "page_width_in" in layout and "page_height_in" in layout:
        w_in = _safe_finite_float(layout["page_width_in"], 210.0 / 25.4)
        h_in = _safe_finite_float(layout["page_height_in"], 297.0 / 25.4)
        base_w_mm = _clamp_page_dim_mm(w_in * 25.4, 210.0)
        base_h_mm = _clamp_page_dim_mm(h_in * 25.4, 297.0)
    else:
        ps_key = str(layout.get("paper_size", "")).strip().lower()
        base_w_mm, base_h_mm = _PAPER_SIZES_MM.get(ps_key, (210.0, 297.0))

    short_mm = min(base_w_mm, base_h_mm)
    long_mm = max(base_w_mm, base_h_mm)

    use_landscape = landscape or (layout.get("orientation") == "landscape" and not layout.get("_force_portrait"))
    if use_landscape:
        sec.orientation = WD_ORIENTATION.LANDSCAPE
        page_w_mm, page_h_mm = long_mm, short_mm
    else:
        sec.orientation = WD_ORIENTATION.PORTRAIT
        page_w_mm, page_h_mm = short_mm, long_mm
    sec.page_width = Mm(page_w_mm)
    sec.page_height = Mm(page_h_mm)

    # Determine margins in mm with finite/non-negative guards
    m_mm = layout.get("margins_mm")
    m_in = layout.get("margins_in")
    if isinstance(m_mm, dict) and all(k in m_mm for k in ("top", "bottom", "left", "right")):
        top_mm = _clamp_mm(m_mm["top"], lo=0.0, default=25.4)
        bot_mm = _clamp_mm(m_mm["bottom"], lo=0.0, default=25.4)
        left_mm = _clamp_mm(m_mm["left"], lo=0.0, default=30.48)
        right_mm = _clamp_mm(m_mm["right"], lo=0.0, default=25.4)
    elif isinstance(m_in, dict) and all(k in m_in for k in ("top", "bottom", "left", "right")):
        top_mm = _clamp_mm(_safe_finite_float(m_in["top"], 1.0) * 25.4, lo=0.0, default=25.4)
        bot_mm = _clamp_mm(_safe_finite_float(m_in["bottom"], 1.0) * 25.4, lo=0.0, default=25.4)
        left_mm = _clamp_mm(_safe_finite_float(m_in["left"], 1.2) * 25.4, lo=0.0, default=30.48)
        right_mm = _clamp_mm(_safe_finite_float(m_in["right"], 1.0) * 25.4, lo=0.0, default=25.4)
    else:
        top_mm, bot_mm, left_mm, right_mm = 25.4, 25.4, 30.48, 25.4

    if landscape and not layout.get("has_explicit_geometry"):
        top_mm, bot_mm, left_mm, right_mm = 20.32, 20.32, 25.4, 25.4

    # Guarantee strictly positive printable area (>= 30% of page width and height)
    max_horiz = page_w_mm * 0.70
    if left_mm + right_mm > max_horiz and (left_mm + right_mm) > 0:
        scale_h = max_horiz / (left_mm + right_mm)
        left_mm *= scale_h
        right_mm *= scale_h
    max_vert = page_h_mm * 0.70
    if top_mm + bot_mm > max_vert and (top_mm + bot_mm) > 0:
        scale_v = max_vert / (top_mm + bot_mm)
        top_mm *= scale_v
        bot_mm *= scale_v

    sec.top_margin = Mm(top_mm)
    sec.bottom_margin = Mm(bot_mm)
    sec.left_margin = Mm(left_mm)
    sec.right_margin = Mm(right_mm)


def setup_page_geometry(
    doc: Document,
    title: str = "",
    layout: Optional[Dict[str, Any]] = None,
) -> None:
    """Configure page size, margins, running header, and footer (syncing LaTeX preamble layout if supplied)."""
    sec = doc.sections[0]
    is_land = bool(layout and layout.get("orientation") == "landscape")
    apply_layout_margins_and_size(sec, layout=layout, landscape=is_land)

    # Suppress running header/footer on the cover/title page in canonical CT_SectPr schema order
    sec.different_first_page_header_footer = True
    setup_section_header_footer(sec, title)


def _clear_paragraph_content(p) -> None:
    """Remove all runs/fields inside a paragraph while preserving its `<w:pPr>`."""
    p_el = p._p
    for child in list(p_el):
        if child.tag != qn("w:pPr"):
            p_el.remove(child)


def setup_section_header_footer(sec, title: str = "") -> None:
    """Setup running header and dynamic 'Page X of Y' footer."""
    safe_title = _strip_xml_illegal_chars(title)

    # Header
    hdr = sec.header
    hdr_p = hdr.paragraphs[0] if hdr.paragraphs else hdr.add_paragraph()
    hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _clear_paragraph_content(hdr_p)
    r_hdr = hdr_p.add_run(safe_title)
    r_hdr.font.name = "Calibri"
    r_hdr.font.size = Pt(8.5)
    r_hdr.font.color.rgb = RGBColor(148, 163, 184)

    # Footer
    ftr = sec.footer
    ftr_p = ftr.paragraphs[0] if ftr.paragraphs else ftr.add_paragraph()
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _clear_paragraph_content(ftr_p)

    r1 = ftr_p.add_run("Page ")
    r1.font.name = "Calibri"
    r1.font.size = Pt(9.0)
    r1.font.color.rgb = RGBColor(100, 116, 139)

    fld_rpr = (
        '<w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>'
        '<w:color w:val="64748B"/><w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr>'
    )
    fld1 = parse_xml(
        r'<w:fldSimple %s w:instr="PAGE"><w:r>%s<w:t></w:t></w:r></w:fldSimple>'
        % (nsdecls("w"), fld_rpr)
    )
    ftr_p._p.append(fld1)

    r2 = ftr_p.add_run(" of ")
    r2.font.name = "Calibri"
    r2.font.size = Pt(9.0)
    r2.font.color.rgb = RGBColor(100, 116, 139)

    fld2 = parse_xml(
        r'<w:fldSimple %s w:instr="NUMPAGES"><w:r>%s<w:t></w:t></w:r></w:fldSimple>'
        % (nsdecls("w"), fld_rpr)
    )
    ftr_p._p.append(fld2)


def _unlink_section_headers_footers(sec) -> None:
    """Unlink headers & footers from the previous section before customizing them."""
    # Must unlink all header/footer stories BEFORE writing runs, otherwise Word
    # propagates edits backward into the preceding portrait/landscape section
    sec.different_first_page_header_footer = False
    sec.header.is_linked_to_previous = False
    sec.footer.is_linked_to_previous = False
    sec.first_page_header.is_linked_to_previous = False
    sec.first_page_footer.is_linked_to_previous = False
    sec.even_page_header.is_linked_to_previous = False
    sec.even_page_footer.is_linked_to_previous = False


def start_landscape_section(
    doc: Document,
    title: str = "",
    layout: Optional[Dict[str, Any]] = None,
):
    """Add a new landscape section for wide tables/figures with unlinked headers/footers."""
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    apply_layout_margins_and_size(sec, layout=layout, landscape=True)
    _unlink_section_headers_footers(sec)
    setup_section_header_footer(sec, title)
    return sec


def end_landscape_section(
    doc: Document,
    title: str = "",
    layout: Optional[Dict[str, Any]] = None,
):
    """Return to portrait orientation matching the document layout with unlinked headers/footers."""
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    portrait_layout = dict(layout, _force_portrait=True) if layout else None
    apply_layout_margins_and_size(sec, layout=portrait_layout, landscape=False)
    _unlink_section_headers_footers(sec)
    setup_section_header_footer(sec, title)
    return sec
