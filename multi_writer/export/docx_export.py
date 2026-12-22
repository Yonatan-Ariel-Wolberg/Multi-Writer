"""
DOCX & ODT Import, Export, and Parsing Engine for Multi-Writer.
Supports Microsoft Word (.docx), LibreOffice Writer (.odt), and Rich Text (.rtf)
with pure-Python air-gapped fallbacks, Table of Contents generation, readability
scoring, Track Changes review mode, running headers/footers, and bookmarks.
"""

import os
import re
import io
import zipfile
import datetime
import html
import xml.etree.ElementTree as ET
from typing import List, Dict, Any, Optional, Tuple


class DocxEngine:
    @staticmethod
    def is_available() -> bool:
        """Returns True if third-party python-docx is installed."""
        try:
            import docx
            return True
        except ImportError:
            return False

    # -------------------------------------------------------------------------
    # 1. Document Import (.docx & .odt)
    # -------------------------------------------------------------------------
    @classmethod
    def import_docx(cls, filepath: str) -> str:
        """Reads a .docx file and returns formatted Markdown text."""
        if cls.is_available():
            try:
                import docx
                from docx.text.paragraph import Paragraph
                from docx.table import Table
                doc = docx.Document(filepath)
                md_lines = []
                w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
                for child in doc.element.body:
                    if child.tag == f"{w_ns}p":
                        p = Paragraph(child, doc)
                        text = p.text.strip()
                        if not text:
                            md_lines.append("")
                            continue

                        style_name = (p.style.name or "").lower() if p.style else ""
                        if "heading 1" in style_name or "title" in style_name:
                            md_lines.append(f"# {text}\n")
                        elif "heading 2" in style_name:
                            md_lines.append(f"## {text}\n")
                        elif "heading 3" in style_name:
                            md_lines.append(f"### {text}\n")
                        elif "list bullet" in style_name:
                            md_lines.append(f"- {text}")
                        elif "list number" in style_name:
                            md_lines.append(f"1. {text}")
                        else:
                            md_lines.append(f"{text}\n")
                    elif child.tag == f"{w_ns}tbl":
                        table = Table(child, doc)
                        table_md = []
                        for i, row in enumerate(table.rows):
                            row_cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                            table_md.append("| " + " | ".join(row_cells) + " |")
                            if i == 0:
                                table_md.append("| " + " | ".join(["---"] * len(row_cells)) + " |")
                        if table_md:
                            md_lines.append("\n" + "\n".join(table_md) + "\n")

                return "\n".join(md_lines)
            except Exception:
                pass

        # Pure-Python XML parsing fallback
        return cls._import_via_xml(filepath)

    @classmethod
    def _import_via_xml(cls, filepath: str) -> str:
        """Extracts text, headings, and tables from .docx via standard zipfile & XML without duplicating table cells."""
        if not os.path.exists(filepath):
            raise FileNotFoundError(f"DOCX file not found: {filepath}")

        with zipfile.ZipFile(filepath, "r") as z:
            if "word/document.xml" not in z.namelist():
                raise ValueError("Invalid DOCX format: word/document.xml missing")
            info = z.getinfo("word/document.xml")
            if info.file_size > 50 * 1024 * 1024:
                raise ValueError("DOCX document.xml exceeds safe size limit.")
            xml_bytes = z.read("word/document.xml")

        root = ET.fromstring(xml_bytes)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        w_ns = f"{{{ns['w']}}}"

        body = root.find("w:body", ns)
        if body is None:
            body = root

        md_lines = []
        # Iterate direct children of <w:body> so <w:p> inside <w:tbl> are NOT duplicated as loose body paragraphs
        for child in body:
            if child.tag == f"{w_ns}p":
                p = child
                p_style = p.find(".//w:pStyle", ns)
                style_val = p_style.get(f"{w_ns}val", "").lower() if p_style is not None else ""
                is_heading = (
                    "heading1" in style_val
                    or "heading2" in style_val
                    or "heading3" in style_val
                    or "title" in style_val
                )

                runs = []
                for r in p.findall(".//w:r", ns):
                    t_elem = r.find("w:t", ns)
                    if t_elem is not None and t_elem.text:
                        t_text = t_elem.text
                        if not is_heading:
                            is_bold = r.find("w:rPr/w:b", ns) is not None or r.find("w:b", ns) is not None
                            is_italic = r.find("w:rPr/w:i", ns) is not None or r.find("w:i", ns) is not None
                            if is_bold and is_italic:
                                t_text = f"***{t_text}***"
                            elif is_bold:
                                t_text = f"**{t_text}**"
                            elif is_italic:
                                t_text = f"*{t_text}*"
                        runs.append(t_text)

                p_text = "".join(runs).strip()
                if not p_text:
                    continue

                if "heading1" in style_val or "title" in style_val:
                    md_lines.append(f"# {p_text}\n")
                elif "heading2" in style_val:
                    md_lines.append(f"## {p_text}\n")
                elif "heading3" in style_val:
                    md_lines.append(f"### {p_text}\n")
                else:
                    md_lines.append(f"{p_text}\n")
            elif child.tag == f"{w_ns}tbl":
                table_md = []
                rows = child.findall("./w:tr", ns)
                for i, tr in enumerate(rows):
                    cells = []
                    for tc in tr.findall("./w:tc", ns):
                        c_texts = [t.text for t in tc.findall(".//w:t", ns) if t.text]
                        cells.append(" ".join(c_texts).strip())
                    if cells:
                        table_md.append("| " + " | ".join(cells) + " |")
                        if i == 0:
                            table_md.append("| " + " | ".join(["---"] * len(cells)) + " |")
                if table_md:
                    md_lines.append("\n" + "\n".join(table_md) + "\n")

        return "\n".join(md_lines)

    @classmethod
    def import_odt(cls, filepath: str) -> str:
        """Reads a LibreOffice Writer (.odt) file and returns formatted Markdown text."""
        if not os.path.exists(filepath):
            raise FileNotFoundError(f"ODT file not found: {filepath}")

        with zipfile.ZipFile(filepath, "r") as z:
            if "content.xml" not in z.namelist():
                raise ValueError("Invalid ODT format: content.xml missing")
            if z.getinfo("content.xml").file_size > 50 * 1024 * 1024:
                raise ValueError("ODT content.xml exceeds safe size limit.")
            xml_bytes = z.read("content.xml")

        root = ET.fromstring(xml_bytes)
        ns = {
            "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
            "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
            "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
        }

        body_text = root.find(".//office:body/office:text", ns)
        children = list(body_text) if body_text is not None else list(root.iter())

        md_lines = []
        for elem in children:
            tag = elem.tag
            if tag == f"{{{ns['text']}}}h":
                level = elem.get(f"{{{ns['text']}}}outline-level", "1")
                prefix = "#" * max(1, min(6, int(level)))
                txt = "".join(elem.itertext()).strip()
                if txt:
                    md_lines.append(f"{prefix} {txt}\n")
            elif tag == f"{{{ns['text']}}}p":
                txt = "".join(elem.itertext()).strip()
                if txt:
                    md_lines.append(f"{txt}\n")
            elif tag == f"{{{ns['text']}}}list":
                for li in elem.findall(f".//{{{ns['text']}}}list-item"):
                    txt = "".join(li.itertext()).strip()
                    if txt:
                        md_lines.append(f"- {txt}")
                md_lines.append("")
            elif tag == f"{{{ns['table']}}}table":
                rows = elem.findall(f".//{{{ns['table']}}}table-row")
                for i, row in enumerate(rows):
                    cells = []
                    for cell in row.findall(f".//{{{ns['table']}}}table-cell"):
                        c_txt = "".join(cell.itertext()).strip()
                        cells.append(c_txt)
                    if cells:
                        md_lines.append("| " + " | ".join(cells) + " |")
                        if i == 0:
                            md_lines.append("| " + " | ".join(["---"] * len(cells)) + " |")
                md_lines.append("")

        return "\n".join(md_lines)

    # -------------------------------------------------------------------------
    # 2. Document Export (.docx, .odt, .rtf)
    # -------------------------------------------------------------------------
    @classmethod
    def export_docx(cls, markdown_text: str, output_path: str, title: str = "Manuscript",
                    author: str = "Author", bibliography: Optional[str] = None) -> str:
        """Exports Markdown text to a professional Microsoft Word .docx document."""
        if cls.is_available():
            try:
                cls._export_via_docx(markdown_text, output_path, title, author, bibliography)
                return output_path
            except Exception:
                pass
        # Pure-Python OOXML .docx generator fallback
        return cls._export_via_pure_docx(markdown_text, output_path, title, author, bibliography)

    @classmethod
    def _export_via_docx(cls, markdown_text: str, output_path: str, title: str,
                         author: str, bibliography: Optional[str]):
        import docx
        from docx.shared import Pt, Inches, RGBColor
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        doc = docx.Document()
        for section in doc.sections:
            section.top_margin = Inches(1.0)
            section.bottom_margin = Inches(1.0)
            section.left_margin = Inches(1.0)
            section.right_margin = Inches(1.0)

        # Title & Author
        p_title = doc.add_paragraph()
        run_title = p_title.add_run(title)
        run_title.font.name = "Georgia"
        run_title.font.size = Pt(24)
        run_title.bold = True
        p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER

        p_author = doc.add_paragraph()
        run_auth = p_author.add_run(author)
        run_auth.font.name = "Georgia"
        run_auth.font.size = Pt(13)
        run_auth.italic = True
        p_author.alignment = WD_ALIGN_PARAGRAPH.CENTER
        doc.add_paragraph()

        # Parse Markdown
        lines = markdown_text.split("\n")
        in_code_block = False
        code_lines = []
        in_table = False
        table_lines = []

        def _flush_table():
            nonlocal in_table, table_lines
            if not table_lines:
                in_table = False
                return
            parsed_rows = []
            for raw_row in table_lines:
                cells = [c.strip() for c in raw_row.strip()[1:-1].split("|")]
                if all(re.match(r'^:?-+:?$', c) for c in cells):
                    continue
                parsed_rows.append(cells)
            if parsed_rows:
                ncols = max(len(r) for r in parsed_rows)
                if ncols > 0:
                    tbl = doc.add_table(rows=len(parsed_rows), cols=ncols)
                    try:
                        tbl.style = "Table Grid"
                    except Exception:
                        pass
                    for r_idx, row_cells in enumerate(parsed_rows):
                        for c_idx in range(ncols):
                            val = row_cells[c_idx] if c_idx < len(row_cells) else ""
                            cell_p = tbl.cell(r_idx, c_idx).paragraphs[0]
                            cls._add_styled_runs(cell_p, val)
                            if r_idx == 0:
                                for run in cell_p.runs:
                                    run.bold = True
            table_lines = []
            in_table = False

        for line in lines:
            stripped = line.strip()
            if stripped.startswith("```"):
                if in_table:
                    _flush_table()
                if in_code_block:
                    in_code_block = False
                    p_code = doc.add_paragraph()
                    run = p_code.add_run("\n".join(code_lines))
                    run.font.name = "Consolas"
                    run.font.size = Pt(9.5)
                    run.font.color.rgb = RGBColor(40, 40, 40)
                    code_lines = []
                else:
                    in_code_block = True
                    code_lines = []
                continue

            if in_code_block:
                code_lines.append(line)
                continue

            # Markdown pipe table accumulation
            if stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2:
                in_table = True
                table_lines.append(stripped)
                continue
            elif in_table:
                _flush_table()

            if not stripped:
                continue

            if stripped.startswith("### "):
                p = doc.add_heading(level=3)
                r = p.add_run(stripped[4:])
                r.font.name = "Georgia"
            elif stripped.startswith("## "):
                p = doc.add_heading(level=2)
                r = p.add_run(stripped[3:])
                r.font.name = "Georgia"
            elif stripped.startswith("# "):
                p = doc.add_heading(level=1)
                r = p.add_run(stripped[2:])
                r.font.name = "Georgia"
            elif stripped.startswith("> "):
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Inches(0.5)
                cls._add_styled_runs(p, stripped[2:])
                for r in p.runs:
                    r.italic = True
            elif stripped.startswith("- ") or stripped.startswith("* "):
                p = doc.add_paragraph(style="List Bullet")
                cls._add_styled_runs(p, stripped[2:])
            elif re.match(r"^\d+\.\s", stripped):
                p = doc.add_paragraph(style="List Number")
                cls._add_styled_runs(p, re.sub(r"^\d+\.\s", "", stripped))
            elif stripped in ("---pagebreak---", "<!-- pagebreak -->", "***pagebreak***"):
                doc.add_page_break()
            else:
                p = doc.add_paragraph()
                p.paragraph_format.line_spacing = 1.15
                cls._add_styled_runs(p, stripped)

        if in_table:
            _flush_table()

        if bibliography:
            doc.add_page_break()
            p_ref_head = doc.add_heading(level=1)
            p_ref_head.add_run("References")
            for ref_line in bibliography.split("\n"):
                if ref_line.strip():
                    p_ref = doc.add_paragraph()
                    p_ref.paragraph_format.left_indent = Inches(0.5)
                    p_ref.paragraph_format.first_line_indent = Inches(-0.5)
                    cls._add_styled_runs(p_ref, ref_line.strip())

        doc.save(output_path)

    @classmethod
    def _add_styled_runs(cls, paragraph, text: str):
        from docx.shared import Pt, RGBColor
        token_pattern = r"(\*\*[^*]+?\*\*|\*[^*]+?\*|`[^`]+?`)"
        tokens = re.split(token_pattern, text)
        for token in tokens:
            if not token:
                continue
            if token.startswith("**") and token.endswith("**") and len(token) > 4:
                r = paragraph.add_run(token[2:-2])
                r.font.name = "Georgia"
                r.font.size = Pt(11)
                r.bold = True
            elif token.startswith("*") and token.endswith("*") and len(token) > 2:
                r = paragraph.add_run(token[1:-1])
                r.font.name = "Georgia"
                r.font.size = Pt(11)
                r.italic = True
            elif token.startswith("`") and token.endswith("`") and len(token) > 2:
                r = paragraph.add_run(token[1:-1])
                r.font.name = "Consolas"
                r.font.size = Pt(10)
                r.font.color.rgb = RGBColor(40, 40, 40)
            else:
                r = paragraph.add_run(token)
                r.font.name = "Georgia"
                r.font.size = Pt(11)

    @classmethod
    def _export_via_pure_docx(cls, markdown_text: str, output_path: str, title: str,
                              author: str, bibliography: Optional[str]) -> str:
        """Pure-Python OOXML generator creating valid .docx binary zip without dependencies."""
        if not output_path.lower().endswith(".docx"):
            output_path += ".docx"

        body_elements = []

        def add_p(text, style=None, align=None, bold=False, italic=False, size_pt=11, font="Georgia"):
            p_pr = []
            if style:
                p_pr.append(f'<w:pStyle w:val="{html.escape(style)}"/>')
            if align:
                p_pr.append(f'<w:jc w:val="{align}"/>')
            p_pr_xml = f"<w:pPr>{''.join(p_pr)}</w:pPr>" if p_pr else ""

            r_pr = [f'<w:rFonts w:ascii="{font}" w:hAnsi="{font}"/>', f'<w:sz w:val="{int(size_pt*2)}"/>']
            if bold: r_pr.append('<w:b/>')
            if italic: r_pr.append('<w:i/>')
            r_pr_xml = f"<w:rPr>{''.join(r_pr)}</w:rPr>"

            t_xml = f'<w:t xml:space="preserve">{html.escape(text)}</w:t>'
            body_elements.append(f"<w:p>{p_pr_xml}<w:r>{r_pr_xml}{t_xml}</w:r></w:p>")

        # Title & Author
        add_p(title, align="center", bold=True, size_pt=24)
        add_p(author, align="center", italic=True, size_pt=13)
        add_p("")

        # Parse Markdown
        lines = markdown_text.split("\n")
        in_table = False
        table_rows = []

        for line in lines:
            stripped = line.strip()

            # Table handling
            if stripped.startswith("|") and stripped.endswith("|"):
                if not in_table:
                    in_table = True
                    table_rows = []
                table_rows.append(stripped)
                continue
            elif in_table:
                in_table = False
                body_elements.append(cls._build_ooxml_table(table_rows))
                table_rows = []

            if not stripped:
                continue

            if stripped in ("---pagebreak---", "<!-- pagebreak -->", "***pagebreak***"):
                body_elements.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
            elif stripped.startswith("### "):
                add_p(stripped[4:], style="Heading3", bold=True, size_pt=13)
            elif stripped.startswith("## "):
                add_p(stripped[3:], style="Heading2", bold=True, size_pt=16)
            elif stripped.startswith("# "):
                add_p(stripped[2:], style="Heading1", bold=True, size_pt=20)
            elif stripped.startswith("> "):
                add_p(stripped[2:], italic=True, size_pt=11)
            elif stripped.startswith("- ") or stripped.startswith("* "):
                add_p("• " + stripped[2:], size_pt=11)
            elif re.match(r"^\d+\.\s", stripped):
                add_p(stripped, size_pt=11)
            else:
                add_p(stripped, size_pt=11)

        if in_table and table_rows:
            body_elements.append(cls._build_ooxml_table(table_rows))

        if bibliography:
            body_elements.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
            add_p("References", style="Heading1", bold=True, size_pt=20)
            for ref_line in bibliography.split("\n"):
                if ref_line.strip():
                    add_p(ref_line.strip(), size_pt=10)

        # Standard 1-inch margins
        sect_pr = (
            '<w:sectPr>'
            '<w:pgSz w:w="12240" w:h="15840"/>'
            '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/>'
            '</w:sectPr>'
        )

        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
            '<w:body>\n'
            + "\n".join(body_elements) + "\n"
            + sect_pr + "\n"
            '</w:body>\n</w:document>'
        )

        content_types_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
            '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
            '  <Default Extension="xml" ContentType="application/xml"/>\n'
            '  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>\n'
            '</Types>'
        )

        rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
            '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>\n'
            '</Relationships>'
        )

        with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", content_types_xml)
            z.writestr("_rels/.rels", rels_xml)
            z.writestr("word/document.xml", doc_xml)

        return output_path

    @classmethod
    def _build_ooxml_table(cls, rows: List[str]) -> str:
        """Converts markdown table lines into native WordprocessingML table."""
        tbl_parts = [
            '<w:tbl>',
            '<w:tblPr><w:tblBorders>'
            '<w:top w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
            '<w:left w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
            '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
            '<w:right w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
            '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
            '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
            '</w:tblBorders></w:tblPr>'
        ]

        is_header = True
        for r in rows:
            cells = [c.strip() for c in r.split("|")[1:-1]]
            if all(set(c).issubset({"-", ":", " "}) for c in cells):
                continue
            tbl_parts.append('<w:tr>')
            for cell_txt in cells:
                bold_tag = "<w:b/>" if is_header else ""
                bg_color = '<w:shd w:fill="F8FAFC"/>' if is_header else ""
                tbl_parts.append(
                    '<w:tc><w:tcPr>' + bg_color + '</w:tcPr>'
                    '<w:p><w:r><w:rPr>' + bold_tag + '<w:sz w:val="20"/></w:rPr>'
                    f'<w:t>{html.escape(cell_txt)}</w:t></w:r></w:p></w:tc>'
                )
            tbl_parts.append('</w:tr>')
            is_header = False

        tbl_parts.append('</w:tbl>')
        return "\n".join(tbl_parts)

    @classmethod
    def export_odt(cls, markdown_text: str, output_path: str, title: str = "Manuscript",
                   author: str = "Author", bibliography: Optional[str] = None) -> str:
        """Exports Markdown text to a valid LibreOffice Writer (.odt) file via pure Python zip/XML."""
        if not output_path.lower().endswith(".odt"):
            output_path += ".odt"

        body_elements = []
        body_elements.append(f'<text:h text:outline-level="1">{html.escape(title)}</text:h>')
        body_elements.append(f'<text:p><text:span text:style-name="Italic">{html.escape(author)}</text:span></text:p>')

        lines = markdown_text.split("\n")
        in_table = False
        table_rows = []

        for line in lines:
            stripped = line.strip()
            if stripped.startswith("|") and stripped.endswith("|"):
                if not in_table:
                    in_table = True
                    table_rows = []
                table_rows.append(stripped)
                continue
            elif in_table:
                in_table = False
                body_elements.append(cls._build_odt_table(table_rows))
                table_rows = []

            if not stripped:
                continue

            if stripped.startswith("### "):
                body_elements.append(f'<text:h text:outline-level="3">{html.escape(stripped[4:])}</text:h>')
            elif stripped.startswith("## "):
                body_elements.append(f'<text:h text:outline-level="2">{html.escape(stripped[3:])}</text:h>')
            elif stripped.startswith("# "):
                body_elements.append(f'<text:h text:outline-level="1">{html.escape(stripped[2:])}</text:h>')
            elif stripped.startswith("> "):
                body_elements.append(f'<text:p><text:span text:style-name="Italic">{html.escape(stripped[2:])}</text:span></text:p>')
            elif stripped.startswith("- ") or stripped.startswith("* "):
                body_elements.append(f'<text:list><text:list-item><text:p>{html.escape(stripped[2:])}</text:p></text:list-item></text:list>')
            elif re.match(r"^\d+\.\s", stripped):
                body_elements.append(f'<text:p>{html.escape(stripped)}</text:p>')
            else:
                body_elements.append(f'<text:p>{html.escape(stripped)}</text:p>')

        if in_table and table_rows:
            body_elements.append(cls._build_odt_table(table_rows))

        if bibliography:
            body_elements.append('<text:h text:outline-level="1">References</text:h>')
            for ref_line in bibliography.split("\n"):
                if ref_line.strip():
                    body_elements.append(f'<text:p>{html.escape(ref_line.strip())}</text:p>')

        content_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
            'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
            'office:version="1.2">\n'
            '  <office:body>\n'
            '    <office:text>\n'
            + "\n".join(body_elements) + "\n"
            '    </office:text>\n'
            '  </office:body>\n'
            '</office:document-content>'
        )

        manifest_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">\n'
            '  <manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/>\n'
            '  <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>\n'
            '</manifest:manifest>'
        )

        with zipfile.ZipFile(output_path, "w") as z:
            # mimetype must be first and uncompressed
            z.writestr("mimetype", "application/vnd.oasis.opendocument.text", compress_type=zipfile.ZIP_STORED)
            z.writestr("META-INF/manifest.xml", manifest_xml, compress_type=zipfile.ZIP_DEFLATED)
            z.writestr("content.xml", content_xml, compress_type=zipfile.ZIP_DEFLATED)

        return output_path

    @classmethod
    def _build_odt_table(cls, rows: List[str]) -> str:
        out = ['<table:table table:name="Table1">']
        for r in rows:
            cells = [c.strip() for c in r.split("|")[1:-1]]
            if all(set(c).issubset({"-", ":", " "}) for c in cells):
                continue
            out.append('<table:table-row>')
            for c in cells:
                out.append(f'<table:table-cell><text:p>{html.escape(c)}</text:p></table:table-cell>')
            out.append('</table:table-row>')
        out.append('</table:table>')
        return "\n".join(out)

    @classmethod
    def export_rtf(cls, markdown_text: str, output_path: str, title: str = "Manuscript",
                   author: str = "Author", bibliography: Optional[str] = None) -> str:
        """Enhanced RTF export with running headers, footers, tables, and colors."""
        if output_path.lower().endswith(".docx"):
            rtf_path = output_path[:-5] + ".rtf"
        elif output_path.lower().endswith(".rtf"):
            rtf_path = output_path
        else:
            rtf_path = output_path + ".rtf"

        header_rtf = (
            "{\\rtf1\\ansi\\deff0\n"
            "{\\fonttbl{\\f0\\fnil\\fcharset0 Georgia;}{\\f1\\fnil\\fcharset0 Consolas;}}\n"
            "{\\colortbl ;\\red30\\green58\\blue138;\\red71\\green85\\blue105;}\n"
        )
        content = header_rtf
        esc_title = cls._rtf_escape(title)
        esc_author = cls._rtf_escape(author)

        # Header and Footer
        content += "{\\header \\qr \\fs18 " + esc_title + " \\par}\n"
        content += "{\\footer \\qc \\fs18 Page {\\field{\\*\\fldinst PAGE}} of {\\field{\\*\\fldinst NUMPAGES}} \\par}\n"

        content += f"\\qc \\fs36 \\b {esc_title}\\b0 \\par\n"
        content += f"\\qc \\fs24 \\i {esc_author}\\i0 \\par\\par \\ql\n"

        for line in markdown_text.split("\n"):
            line = line.strip()
            if not line:
                content += "\\par\n"
            elif line.startswith("# "):
                content += f"\\fs32 \\b \\cf1 {cls._rtf_escape(line[2:])}\\cf0\\b0 \\par\n"
            elif line.startswith("## "):
                content += f"\\fs28 \\b \\cf1 {cls._rtf_escape(line[3:])}\\cf0\\b0 \\par\n"
            elif line.startswith("### "):
                content += f"\\fs24 \\b {cls._rtf_escape(line[4:])}\\b0 \\par\n"
            elif line in ("---pagebreak---", "<!-- pagebreak -->", "***pagebreak***"):
                content += "\\page\n"
            else:
                content += f"\\fs22 {cls._rtf_escape(line)}\\par\n"

        if bibliography:
            content += "\\page \\fs28 \\b References\\b0 \\par\n"
            for ref in bibliography.split("\n"):
                if ref.strip():
                    content += f"\\fs20 {cls._rtf_escape(ref)}\\par\n"

        content += "}"
        with open(rtf_path, "w", encoding="utf-8") as f:
            f.write(content)
        return rtf_path

    @classmethod
    def _rtf_escape(cls, text: str) -> str:
        return text.replace('\\', '\\\\').replace('{', '\\{').replace('}', '\\}')

    # -------------------------------------------------------------------------
    # 3. Document Utilities: TOC, Readability, Track Changes, Find/Replace
    # -------------------------------------------------------------------------
    @classmethod
    def generate_toc(cls, markdown_text: str, max_depth: int = 3, dot_leader: bool = True) -> str:
        """
        Generates a hierarchical Table of Contents with dot leaders and estimated page numbers.
        """
        lines = markdown_text.split("\n")
        toc_entries = []
        word_accumulator = 0

        for line in lines:
            s = line.strip()
            words_in_line = len(s.split())
            word_accumulator += words_in_line

            if s.startswith("#") and " " in s:
                prefix = s.split(" ", 1)[0]
                level = len(prefix)
                if 1 <= level <= max_depth:
                    heading_text = s[level:].strip()
                    est_page = max(1, int(word_accumulator / 250) + 1)
                    toc_entries.append((level, heading_text, est_page))

        if not toc_entries:
            return "**Table of Contents**\n\n*(No headings found)*\n"

        out = ["## Table of Contents\n"]
        for level, title, page in toc_entries:
            indent = "  " * (level - 1)
            if dot_leader:
                dots = "." * max(4, 45 - len(indent) - len(title) - len(str(page)))
                out.append(f"{indent}- **{title}** {dots} {page}")
            else:
                out.append(f"{indent}- [{title}](#{title.lower().replace(' ', '-')}) (p. {page})")

        return "\n".join(out) + "\n"

    @classmethod
    def calculate_readability(cls, text: str) -> Dict[str, Any]:
        """
        Computes comprehensive readability metrics:
        - Flesch Reading Ease
        - Flesch-Kincaid Grade Level
        - Gunning Fog Index
        - Reading & speaking time estimates
        - Word, syllable, sentence, and character statistics
        """
        clean_txt = re.sub(r"[#*`|~^<>]", "", text)
        words = re.findall(r"\b[A-Za-z0-9'-]+\b", clean_txt)
        num_words = len(words)
        num_chars_with_spaces = len(text)
        num_chars_without_spaces = len(text.replace(" ", "").replace("\n", "").replace("\t", ""))

        # Sentence counting
        sentences = [s for s in re.split(r"[.!?]+", clean_txt) if s.strip()]
        num_sentences = max(1, len(sentences))

        if num_words == 0:
            return {
                "words": 0, "sentences": 0, "characters": num_chars_with_spaces,
                "characters_no_spaces": num_chars_without_spaces,
                "avg_words_per_sentence": 0.0,
                "flesch_reading_ease": 100.0, "flesch_kincaid_grade": 0.0, "gunning_fog": 0.0,
                "coleman_liau": 0.0, "automated_readability_index": 0.0, "smog_index": 0.0,
                "reading_time_min": 0.0, "speaking_time_min": 0.0, "syllables": 0, "complex_words": 0
            }

        # Syllable counter
        def count_syllables(word: str) -> int:
            w = word.lower()
            w = re.sub(r"[^a-z]", "", w)
            if not w: return 1
            if len(w) <= 3: return 1
            w = re.sub(r"(?:[^laeiouy]|ed|es|e)$", "", w)
            w = re.sub(r"^y", "", w)
            syls = len(re.findall(r"[aeiouy]{1,2}", w))
            return max(1, syls)

        total_syllables = sum(count_syllables(w) for w in words)
        complex_words = sum(1 for w in words if count_syllables(w) >= 3)

        # Flesch Reading Ease: 206.835 - 1.015 * (words/sentence) - 84.6 * (syllables/word)
        asl = num_words / num_sentences
        asw = total_syllables / num_words
        reading_ease = round(206.835 - (1.015 * asl) - (84.6 * asw), 1)
        reading_ease = max(0.0, min(100.0, reading_ease))

        # Flesch-Kincaid Grade Level: 0.39 * (words/sentence) + 11.8 * (syllables/word) - 15.59
        fk_grade = round((0.39 * asl) + (11.8 * asw) - 15.59, 1)
        fk_grade = max(0.0, fk_grade)

        # Gunning Fog Index: 0.4 * ((words/sentence) + 100 * (complex_words / words))
        pct_complex = (complex_words / num_words) * 100.0
        gunning_fog = round(0.4 * (asl + pct_complex), 1)

        # Coleman-Liau Index: 0.0588 * L - 0.296 * S - 15.8 (L = letters/100 words, S = sentences/100 words)
        l_val = (num_chars_without_spaces / num_words) * 100.0
        s_val = (num_sentences / num_words) * 100.0
        coleman_liau = round((0.0588 * l_val) - (0.296 * s_val) - 15.8, 1)
        coleman_liau = max(0.0, coleman_liau)

        # Automated Readability Index (ARI): 4.71 * (chars/words) + 0.5 * (words/sentences) - 21.43
        ari = round(4.71 * (num_chars_without_spaces / num_words) + 0.5 * asl - 21.43, 1)
        ari = max(0.0, ari)

        # SMOG Index: 1.0430 * sqrt(complex_words * (30 / sentences)) + 3.1291
        import math
        smog_val = round(1.0430 * math.sqrt(complex_words * (30.0 / num_sentences)) + 3.1291, 1) if num_sentences >= 3 and complex_words > 0 else fk_grade

        # Reading & speaking time (200 wpm reading, 130 wpm speaking)
        reading_time_min = round(num_words / 200.0, 1)
        speaking_time_min = round(num_words / 130.0, 1)

        return {
            "words": num_words,
            "sentences": num_sentences,
            "characters": num_chars_with_spaces,
            "characters_no_spaces": num_chars_without_spaces,
            "syllables": total_syllables,
            "complex_words": complex_words,
            "avg_words_per_sentence": round(asl, 1),
            "flesch_reading_ease": reading_ease,
            "flesch_kincaid_grade": fk_grade,
            "gunning_fog": gunning_fog,
            "coleman_liau": coleman_liau,
            "automated_readability_index": ari,
            "smog_index": smog_val,
            "reading_time_min": reading_time_min,
            "speaking_time_min": speaking_time_min,
        }

    @classmethod
    def apply_track_changes(cls, text: str, mode: str = "show") -> str:
        """
        Processes Track Changes markup:
        - Insertions: {++inserted text++}
        - Deletions: {--deleted text--}
        - Comments: [^comment: reviewer note] or <!-- comment: note -->

        Modes:
        - 'show': Retains markup with formatting tags
        - 'accept_all': Accepts all insertions, removes deleted text, strips comments
        - 'reject_all': Removes insertions, restores deleted text, strips comments
        """
        if mode == "accept_all":
            # Keep text in {++...++}, remove {--...--}
            res = re.sub(r"\{\+\+(.*?)\+\+\}", r"\1", text)
            res = re.sub(r"\{--(.*?)--\}", "", res)
            res = re.sub(r"\[\^comment:[^\]]+\]", "", res)
            res = re.sub(r"<!--\s*comment:[^>]+-->", "", res)
            return res
        elif mode == "reject_all":
            # Discard {++...++}, restore text in {--...--}
            res = re.sub(r"\{\+\+(.*?)\+\+\}", "", text)
            res = re.sub(r"\{--(.*?)--\}", r"\1", res)
            res = re.sub(r"\[\^comment:[^\]]+\]", "", res)
            res = re.sub(r"<!--\s*comment:[^>]+-->", "", res)
            return res
        else:
            return text

    @classmethod
    def find_and_replace(cls, text: str, search_str: str, replace_str: str,
                         match_case: bool = False, whole_word: bool = False,
                         is_regex: bool = False) -> Tuple[str, int]:
        """
        Executes Find & Replace across document content.
        Returns (modified_text, occurrence_count).
        """
        if not search_str:
            return text, 0

        pattern = search_str if is_regex else re.escape(search_str)
        if whole_word:
            pattern = rf"\b{pattern}\b"

        flags = 0 if match_case else re.IGNORECASE
        count = len(re.findall(pattern, text, flags=flags))
        modified = re.sub(pattern, replace_str, text, flags=flags)
        return modified, count

    @classmethod
    def extract_bookmarks_and_references(cls, text: str) -> Dict[str, List[str]]:
        """
        Extracts document bookmarks (e.g., {#sec-intro}) and references (e.g., [See Intro](#sec-intro)).
        """
        bookmarks = re.findall(r"\{#([a-zA-Z0-9_-]+)\}", text)
        ref_matches = re.findall(r"\[([^\]]+)\]\(#([a-zA-Z0-9_-]+)\)", text)
        references = [f"{lbl} -> #{target}" for lbl, target in ref_matches]
        return {
            "bookmarks": list(set(bookmarks)),
            "references": references,
        }

    @classmethod
    def render_headers_footers(cls, template: str, page_num: int = 1,
                               total_pages: int = 1, title: str = "Manuscript",
                               author: str = "Author") -> str:
        """
        Replaces dynamic tokens in headers and footers:
        {PAGE}, {NUMPAGES}, {TITLE}, {AUTHOR}, {DATE}
        """
        today_str = datetime.date.today().strftime("%B %d, %Y")
        res = template.replace("{PAGE}", str(page_num))
        res = res.replace("{NUMPAGES}", str(total_pages))
        res = res.replace("{TITLE}", title)
        res = res.replace("{AUTHOR}", author)
        res = res.replace("{DATE}", today_str)
        return res

    # -------------------------------------------------------------------------
    # Footnotes & Endnotes Management
    # -------------------------------------------------------------------------
    @classmethod
    def extract_footnotes_and_endnotes(cls, text: str) -> Tuple[str, Dict[str, str], Dict[str, str]]:
        """
        Extracts footnotes ([^1]: note text) and endnotes ([^endnote-1]: note text).
        Returns (cleaned_body_text, footnotes_dict, endnotes_dict).
        """
        footnotes: Dict[str, str] = {}
        endnotes: Dict[str, str] = {}

        # Match multiline or single-line note definitions: [^label]: text
        note_def_pattern = re.compile(r"^\[\^([a-zA-Z0-9_\-]+)\]:\s*(.*)$", re.MULTILINE)
        cleaned_lines = []
        for line in text.splitlines():
            m = note_def_pattern.match(line)
            if m:
                label = m.group(1).strip()
                content = m.group(2).strip()
                if label.lower().startswith("end") or "endnote" in label.lower():
                    endnotes[label] = content
                else:
                    footnotes[label] = content
            else:
                cleaned_lines.append(line)

        cleaned_body = "\n".join(cleaned_lines)
        return cleaned_body, footnotes, endnotes

    # -------------------------------------------------------------------------
    # Mail Merge & Templating Engine (LibreOffice & Word Parity)
    # -------------------------------------------------------------------------
    @classmethod
    def mail_merge(cls, template_text: str, data_records: List[Dict[str, Any]]) -> List[str]:
        """
        Performs mail merge on template_text across multiple records.
        Supports <<Field>>, {{Field}}, and {Field} placeholder tokens.
        Also supports conditional logic: {{#if Field}}...{{/if}}.
        """
        merged_documents: List[str] = []

        for record in data_records:
            doc = template_text

            # 1. Process conditionals: {{#if Field}}content{{/if}}
            cond_pattern = re.compile(r"\{\{#if\s+([a-zA-Z0-9_]+)\}\}(.*?)\{\{/if\}\}", re.DOTALL)
            def replace_cond(match):
                var = match.group(1)
                body = match.group(2)
                val = record.get(var)
                if val and str(val).strip() and str(val).lower() not in ("false", "0", "no"):
                    return body
                return ""
            doc = cond_pattern.sub(replace_cond, doc)

            # 2. Process field tokens
            for key, val in record.items():
                val_str = str(val) if val is not None else ""
                # Replace <<Key>>
                doc = doc.replace(f"<<{key}>>", val_str)
                # Replace {{Key}}
                doc = doc.replace(f"{{{{{key}}}}}", val_str)
                # Replace {Key} if standalone
                doc = re.sub(rf"\{{{key}\}}", val_str, doc)

            merged_documents.append(doc)

        return merged_documents

    @classmethod
    def mail_merge_to_files(
        cls,
        template_text: str,
        data_records: List[Dict[str, Any]],
        output_dir: str,
        filename_pattern: str = "merged_{i}.docx",
        format_type: str = "docx"
    ) -> List[str]:
        """
        Executes mail merge and exports each merged document to disk as .docx or .odt.
        """
        os.makedirs(output_dir, exist_ok=True)
        out_real = os.path.realpath(output_dir)
        merged_texts = cls.mail_merge(template_text, data_records)
        created_files = []

        for idx, (m_text, rec) in enumerate(zip(merged_texts, data_records), 1):
            # Sanitize interpolated record values so path separators / traversal cannot escape output_dir
            safe_rec = {
                k: re.sub(r'[^a-zA-Z0-9._\- ]', '_', str(v))
                for k, v in rec.items()
            }
            raw_fname = filename_pattern.format(i=idx, **safe_rec)
            # Strip any directory components and disallow '.' / '..' / leading dots
            fname = os.path.basename(raw_fname.replace("\\", "/")).strip()
            fname = re.sub(r'[^a-zA-Z0-9._\- ]', '_', fname).lstrip(".")
            if not fname or fname in (".", ".."):
                ext = "odt" if format_type.lower() == "odt" else "docx"
                fname = f"merged_{idx}.{ext}"
            fpath = os.path.realpath(os.path.join(out_real, fname))
            if not (fpath == out_real or fpath.startswith(out_real + os.sep)):
                raise ValueError(f"Unsafe mail merge filename outside output directory: {raw_fname!r}")
            if format_type.lower() == "odt":
                cls.export_odt(m_text, fpath)
            else:
                cls.export_docx(m_text, fpath)
            created_files.append(fpath)

        return created_files

