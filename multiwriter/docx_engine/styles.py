"""
OpenXML Style System & Outline Hierarchy (ISO/IEC 29500).
Registers Heading 1-4 with w:outlineLvl, w:keepNext, and professional typography.
"""

from docx import Document
from docx.shared import Pt, RGBColor, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn


def setup_document_styles(doc: Document) -> None:
    """Register and tune native OpenXML styles with outline levels and widow control."""
    styles = doc.styles

    # Normal body style
    normal = styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11.0)
    normal.font.color.rgb = RGBColor(31, 41, 55)  # Slate 800
    normal.paragraph_format.line_spacing = 1.35
    normal.paragraph_format.space_after = Pt(6)

    # Heading palettes
    heading_specs = [
        ("Heading 1", 20.0, RGBColor(30, 58, 138), Pt(14), Pt(6), 0),   # Dark Blue
        ("Heading 2", 15.0, RGBColor(30, 58, 138), Pt(12), Pt(4), 1),
        ("Heading 3", 12.5, RGBColor(51, 65, 85),  Pt(8),  Pt(3), 2),   # Slate 700
        ("Heading 4", 11.0, RGBColor(71, 85, 105), Pt(6),  Pt(2), 3),   # Slate 600
    ]

    for name, size_pt, color, sp_before, sp_after, outline_lvl in heading_specs:
        try:
            h_style = styles[name]
        except KeyError:
            h_style = styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
            h_style.base_style = styles["Normal"]

        h_style.font.name = "Calibri"
        h_style.font.size = Pt(size_pt)
        h_style.font.bold = True
        h_style.font.color.rgb = color
        h_style.paragraph_format.space_before = sp_before
        h_style.paragraph_format.space_after = sp_after
        h_style.paragraph_format.keep_with_next = True

        # Inject w:outlineLvl for Word Navigation Pane (Ctrl+F)
        pPr = h_style._element.get_or_add_pPr()
        outline_elem = parse_xml(f'<w:outlineLvl {nsdecls("w")} w:val="{outline_lvl}"/>')
        pPr.append(outline_elem)

    # Caption style
    try:
        cap_style = styles["Caption"]
    except KeyError:
        cap_style = styles.add_style("Caption", WD_STYLE_TYPE.PARAGRAPH)
        cap_style.base_style = styles["Normal"]

    cap_style.font.name = "Calibri"
    cap_style.font.size = Pt(9.5)
    cap_style.font.italic = False
    cap_style.font.color.rgb = RGBColor(71, 85, 105)
    cap_style.paragraph_format.space_before = Pt(4)
    cap_style.paragraph_format.space_after = Pt(8)
    cap_style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
