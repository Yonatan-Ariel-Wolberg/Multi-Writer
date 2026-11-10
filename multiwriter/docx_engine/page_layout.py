"""
Page Setup, Margins, Sections, and Dynamic Page Numbering (OpenXML ISO/IEC 29500).
"""

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.section import WD_SECTION, WD_ORIENTATION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls


def setup_page_geometry(doc: Document, title: str = "") -> None:
    """Configure default portrait A4 page margins, running header, and footer."""
    sec = doc.sections[0]
    sec.orientation = WD_ORIENTATION.PORTRAIT
    sec.page_width = Inches(8.27)   # A4 Width
    sec.page_height = Inches(11.69) # A4 Height
    sec.top_margin = Inches(1.0)
    sec.bottom_margin = Inches(1.0)
    sec.left_margin = Inches(1.2)   # 3.0 cm binding margin
    sec.right_margin = Inches(1.0)

    # Title page unlinking
    sec._sectPr.append(parse_xml(f'<w:titlePg {nsdecls("w")}/>'))
    setup_section_header_footer(sec, title)


def setup_section_header_footer(sec, title: str = "") -> None:
    """Setup running header and dynamic 'Page X of Y' footer."""
    # Header
    hdr = sec.header
    hdr_p = hdr.paragraphs[0]
    hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    hdr_p.text = ""
    r_hdr = hdr_p.add_run(title)
    r_hdr.font.name = "Calibri"
    r_hdr.font.size = Pt(8.5)
    r_hdr.font.color.rgb = RGBColor(148, 163, 184)

    # Footer
    ftr = sec.footer
    ftr_p = ftr.paragraphs[0]
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    ftr_p.text = ""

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


def start_landscape_section(doc: Document, title: str = ""):
    """Add a new landscape section for wide tables (11.69 x 8.27 in)."""
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    sec.orientation = WD_ORIENTATION.LANDSCAPE
    sec.page_width = Inches(11.69)
    sec.page_height = Inches(8.27)
    sec.top_margin = Inches(0.8)
    sec.bottom_margin = Inches(0.8)
    sec.left_margin = Inches(1.0)
    sec.right_margin = Inches(1.0)
    setup_section_header_footer(sec, title)
    return sec


def end_landscape_section(doc: Document, title: str = ""):
    """Return to default portrait orientation."""
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    sec.orientation = WD_ORIENTATION.PORTRAIT
    sec.page_width = Inches(8.27)
    sec.page_height = Inches(11.69)
    sec.top_margin = Inches(1.0)
    sec.bottom_margin = Inches(1.0)
    sec.left_margin = Inches(1.2)
    sec.right_margin = Inches(1.0)
    setup_section_header_footer(sec, title)
    return sec
