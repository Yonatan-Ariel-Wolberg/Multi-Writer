"""
Page Setup, Margins, Sections, and Dynamic Page Numbering (OpenXML ISO/IEC 29500).
Ensures landscape/portrait section transitions unlink headers & footers from previous
sections (`is_linked_to_previous = False`) so earlier sections are never mutated.
"""

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.section import WD_SECTION, WD_ORIENTATION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn


def enable_update_fields_on_open(doc: Document) -> None:
    """Set `<w:updateFields w:val="true"/>` in `word/settings.xml` so Word refreshes TOC/fields."""
    settings_el = doc.settings.element
    if settings_el.find(qn("w:updateFields")) is None:
        settings_el.append(parse_xml(f'<w:updateFields {nsdecls("w")} w:val="true"/>'))


def setup_page_geometry(doc: Document, title: str = "") -> None:
    """Configure default portrait A4 page margins, running header, and footer."""
    sec = doc.sections[0]
    sec.orientation = WD_ORIENTATION.PORTRAIT
    sec.page_width = Inches(8.27)    # A4 Width
    sec.page_height = Inches(11.69)  # A4 Height
    sec.top_margin = Inches(1.0)
    sec.bottom_margin = Inches(1.0)
    sec.left_margin = Inches(1.2)    # 3.0 cm binding margin
    sec.right_margin = Inches(1.0)

    # Title page unlinking
    if sec._sectPr.find(qn("w:titlePg")) is None:
        sec._sectPr.append(parse_xml(f'<w:titlePg {nsdecls("w")}/>'))
    setup_section_header_footer(sec, title)


def _clear_paragraph_content(p) -> None:
    """Remove all runs/fields inside a paragraph while preserving its `<w:pPr>`."""
    p_el = p._p
    for child in list(p_el):
        if child.tag != qn("w:pPr"):
            p_el.remove(child)


def setup_section_header_footer(sec, title: str = "") -> None:
    """Setup running header and dynamic 'Page X of Y' footer."""
    # Header
    hdr = sec.header
    hdr_p = hdr.paragraphs[0]
    hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _clear_paragraph_content(hdr_p)
    r_hdr = hdr_p.add_run(title)
    r_hdr.font.name = "Calibri"
    r_hdr.font.size = Pt(8.5)
    r_hdr.font.color.rgb = RGBColor(148, 163, 184)

    # Footer
    ftr = sec.footer
    ftr_p = ftr.paragraphs[0]
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _clear_paragraph_content(ftr_p)

    r1 = ftr_p.add_run("Page ")
    r1.font.name = "Calibri"
    r1.font.size = Pt(9.0)
    r1.font.color.rgb = RGBColor(100, 116, 139)

    fld1 = parse_xml(r'<w:fldSimple %s w:instr="PAGE"><w:r><w:t></w:t></w:r></w:fldSimple>' % nsdecls("w"))
    ftr_p._p.append(fld1)

    r2 = ftr_p.add_run(" of ")
    r2.font.name = "Calibri"
    r2.font.size = Pt(9.0)
    r2.font.color.rgb = RGBColor(100, 116, 139)

    fld2 = parse_xml(r'<w:fldSimple %s w:instr="NUMPAGES"><w:r><w:t></w:t></w:r></w:fldSimple>' % nsdecls("w"))
    ftr_p._p.append(fld2)


def _unlink_section_headers_footers(sec) -> None:
    """Unlink headers & footers from the previous section before customizing them."""
    sec.different_first_page_header_footer = False
    sec.header.is_linked_to_previous = False
    sec.footer.is_linked_to_previous = False
    sec.first_page_header.is_linked_to_previous = False
    sec.first_page_footer.is_linked_to_previous = False


def start_landscape_section(doc: Document, title: str = ""):
    """Add a new landscape section for wide tables (11.69 x 8.27 in) with unlinked headers/footers."""
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    sec.orientation = WD_ORIENTATION.LANDSCAPE
    sec.page_width = Inches(11.69)
    sec.page_height = Inches(8.27)
    sec.top_margin = Inches(0.8)
    sec.bottom_margin = Inches(0.8)
    sec.left_margin = Inches(1.0)
    sec.right_margin = Inches(1.0)
    _unlink_section_headers_footers(sec)
    setup_section_header_footer(sec, title)
    return sec


def end_landscape_section(doc: Document, title: str = ""):
    """Return to default portrait orientation with unlinked headers/footers."""
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    sec.orientation = WD_ORIENTATION.PORTRAIT
    sec.page_width = Inches(8.27)
    sec.page_height = Inches(11.69)
    sec.top_margin = Inches(1.0)
    sec.bottom_margin = Inches(1.0)
    sec.left_margin = Inches(1.2)
    sec.right_margin = Inches(1.0)
    _unlink_section_headers_footers(sec)
    setup_section_header_footer(sec, title)
    return sec
