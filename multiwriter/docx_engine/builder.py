"""
Native Word Document Builder (DocxBuilder).
Encapsulates all ISO/IEC 29500 OpenXML logic for academic thesis and paper generation.
"""

import os
import re
from typing import List, Dict, Tuple, Any, Optional
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from multiwriter.docx_engine.styles import setup_document_styles
from multiwriter.docx_engine.page_layout import (
    setup_page_geometry,
    start_landscape_section,
    end_landscape_section,
)
from multiwriter.docx_engine.table_formatter import format_docx_table
from multiwriter.parser.latex_ast import parse_latex_to_runs, clean_plain_text


class DocxBuilder:
    """Master OpenXML Document Builder for academic dissertations and papers."""

    def __init__(self, title: str = "Academic Dissertation"):
        self.title = title
        self.doc = Document()
        self.is_landscape = False
        self.images: List[str] = []
        self._init_layout()

    def _init_layout(self) -> None:
        setup_document_styles(self.doc)
        setup_page_geometry(self.doc, self.title)

    def add_page_break(self) -> None:
        self.doc.add_page_break()

    def start_landscape(self) -> None:
        if not self.is_landscape:
            start_landscape_section(self.doc, self.title)
            self.is_landscape = True

    def end_landscape(self) -> None:
        if self.is_landscape:
            end_landscape_section(self.doc, self.title)
            self.is_landscape = False

    def add_heading(
        self,
        text: str,
        level: int = 1,
        bib_db: Optional[Dict[str, Dict[str, str]]] = None,
        cited_keys: Optional[List[str]] = None,
        label_map: Optional[Dict[str, str]] = None,
    ) -> None:
        """Add a native Heading 1 through 4 with w:outlineLvl and w:keepNext."""
        plain = clean_plain_text(text, bib_db, cited_keys, label_map)
        lvl_bounded = max(1, min(level, 4))
        style_name = f"Heading {lvl_bounded}"

        p = self.doc.add_paragraph(style=style_name)
        p.paragraph_format.keep_with_next = True

        runs = parse_latex_to_runs(text, bib_db, cited_keys, label_map)
        for cr in runs:
            t = cr.get("text", "")
            if not t:
                continue
            r = p.add_run(t)
            if cr.get("italic"):
                r.italic = True
            if cr.get("sub"):
                r.font.subscript = True
            if cr.get("sup"):
                r.font.superscript = True

    def add_paragraph(
        self,
        text: str,
        style: str = "Normal",
        bullet: bool = False,
        numbered: bool = False,
        ilvl: int = 0,
        bib_db: Optional[Dict[str, Dict[str, str]]] = None,
        cited_keys: Optional[List[str]] = None,
        label_map: Optional[Dict[str, str]] = None,
    ) -> None:
        """Add body paragraph with widow/orphan control and list formatting."""
        if not text:
            return

        p = self.doc.add_paragraph(style=style)
        pPr = p._p.get_or_add_pPr()

        # Enforce widow control
        pPr.append(parse_xml(f'<w:widowControl {nsdecls("w")}/>'))

        if bullet:
            p.paragraph_format.left_indent = Inches(0.25 * (ilvl + 1))
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(2)
            r_b = p.add_run("•  ")
            r_b.font.color.rgb = RGBColor(30, 58, 138)
        elif numbered:
            p.paragraph_format.left_indent = Inches(0.25 * (ilvl + 1))
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(2)

        runs = parse_latex_to_runs(text, bib_db, cited_keys, label_map)
        for cr in runs:
            t = cr.get("text", "")
            if not t:
                continue
            r = p.add_run(t)
            if cr.get("bold"):
                r.bold = True
            if cr.get("italic"):
                r.italic = True
            if cr.get("mono"):
                r.font.name = "Consolas"
                r.font.size = Pt(9.5)
                r.font.color.rgb = RGBColor(15, 23, 42)
            else:
                r.font.name = "Calibri"
                r.font.size = Pt(11.0)
                r.font.color.rgb = RGBColor(31, 41, 55)
            if cr.get("sub"):
                r.font.subscript = True
            if cr.get("sup"):
                r.font.superscript = True

    def add_table(
        self,
        caption: str,
        rows: List[List[str]],
        bib_db: Optional[Dict[str, Dict[str, str]]] = None,
        cited_keys: Optional[List[str]] = None,
        label_map: Optional[Dict[str, str]] = None,
    ) -> None:
        """Add a table, automatically rotating to landscape if columns >= 6."""
        if not rows:
            return
        target_cols = max(len(r) for r in rows)
        is_wide = (target_cols >= 6)

        if is_wide and not self.is_landscape:
            self.start_landscape()
            format_docx_table(self.doc, caption, rows, is_landscape=True, bib_db=bib_db, cited_keys=cited_keys, label_map=label_map)
            self.end_landscape()
        else:
            format_docx_table(self.doc, caption, rows, is_landscape=self.is_landscape, bib_db=bib_db, cited_keys=cited_keys, label_map=label_map)

    def add_code_block(self, code_text: str) -> None:
        """Add a syntax-styled code block."""
        lines = code_text.splitlines()
        tbl = self.doc.add_table(rows=1, cols=1)
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        cell = tbl.rows[0].cells[0]
        cell.width = Inches(8.8 if self.is_landscape else 6.2)

        # Style box
        shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="F1F5F9"/>')
        cell._tc.get_or_add_tcPr().append(shd)
        border = parse_xml(f'<w:tcBorders {nsdecls("w")}><w:left w:val="single" w:sz="24" w:color="0284C7"/><w:top w:val="none"/><w:right w:val="none"/><w:bottom w:val="none"/></w:tcBorders>')
        cell._tc.get_or_add_tcPr().append(border)

        p = cell.paragraphs[0]
        p.paragraph_format.space_before = Pt(2)
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.line_spacing = 1.15
        for idx, line in enumerate(lines):
            r = p.add_run(line + ("\n" if idx < len(lines) - 1 else ""))
            r.font.name = "Consolas"
            r.font.size = Pt(8.5)
            r.font.color.rgb = RGBColor(15, 23, 42)

    def add_image(self, img_path: str, caption: Optional[str] = None) -> None:
        """Add an image with center alignment and caption."""
        if not os.path.exists(img_path):
            if caption:
                self.add_paragraph(f"[Figure: {caption}]", style="Caption")
            return

        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(8)
        p.paragraph_format.space_after = Pt(4)
        p.paragraph_format.keep_with_next = True

        max_w = Inches(8.5 if self.is_landscape else 6.2)
        p.add_run().add_picture(img_path, width=max_w)
        self.images.append(img_path)

        if caption:
            p_cap = self.doc.add_paragraph(caption, style="Caption")
            p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_cap.paragraph_format.space_after = Pt(8)

    def save(self, out_path: str) -> None:
        """Save the document to file."""
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        self.doc.save(out_path)
