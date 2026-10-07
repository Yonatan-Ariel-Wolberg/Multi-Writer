"""
DOCX Import, Export, and Parsing Engine for Multi-Writer.
Supports reading DOCX documents into Markdown and exporting styled Word files with citations.
"""

import os
import re
from typing import List, Dict, Any, Optional


class DocxEngine:
    @staticmethod
    def is_available() -> bool:
        try:
            import docx
            return True
        except ImportError:
            return False

    @classmethod
    def import_docx(cls, filepath: str) -> str:
        """Reads a .docx file and returns formatted Markdown text."""
        if not cls.is_available():
            raise RuntimeError("python-docx is required for DOCX import. Install via 'pip install python-docx'.")

        import docx
        doc = docx.Document(filepath)
        md_lines = []

        for p in doc.paragraphs:
            text = p.text.strip()
            if not text:
                md_lines.append("")
                continue

            style_name = p.style.name.lower()
            if "heading 1" in style_name:
                md_lines.append(f"# {text}\n")
            elif "heading 2" in style_name:
                md_lines.append(f"## {text}\n")
            elif "heading 3" in style_name:
                md_lines.append(f"### {text}\n")
            elif "title" in style_name:
                md_lines.append(f"# {text}\n")
            elif "list bullet" in style_name:
                md_lines.append(f"- {text}")
            elif "list number" in style_name:
                md_lines.append(f"1. {text}")
            else:
                md_lines.append(f"{text}\n")

        # Process tables if present
        for table in doc.tables:
            table_md = []
            for i, row in enumerate(table.rows):
                row_cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                table_md.append("| " + " | ".join(row_cells) + " |")
                if i == 0:
                    table_md.append("| " + " | ".join(["---"] * len(row_cells)) + " |")
            if table_md:
                md_lines.append("\n" + "\n".join(table_md) + "\n")

        return "\n".join(md_lines)

    @classmethod
    def export_docx(cls, markdown_text: str, output_path: str, title: str = "Manuscript",
                    author: str = "Author", bibliography: Optional[str] = None) -> str:
        """Exports Markdown text to a professional DOCX document (or companion RTF if python-docx is absent). Returns saved path."""
        if cls.is_available():
            cls._export_via_docx(markdown_text, output_path, title, author, bibliography)
            return output_path
        else:
            return cls._export_via_rtf(markdown_text, output_path, title, author, bibliography)

    @classmethod
    def _export_via_docx(cls, markdown_text: str, output_path: str, title: str,
                         author: str, bibliography: Optional[str]):
        import docx
        from docx.shared import Pt, Inches, RGBColor
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        doc = docx.Document()

        # Document margins
        for section in doc.sections:
            section.top_margin = Inches(1.0)
            section.bottom_margin = Inches(1.0)
            section.left_margin = Inches(1.0)
            section.right_margin = Inches(1.0)

        # Title
        p_title = doc.add_paragraph()
        run_title = p_title.add_run(title)
        run_title.font.name = "Georgia"
        run_title.font.size = Pt(24)
        run_title.bold = True
        p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER

        # Author
        p_author = doc.add_paragraph()
        run_auth = p_author.add_run(author)
        run_auth.font.name = "Georgia"
        run_auth.font.size = Pt(13)
        run_auth.italic = True
        p_author.alignment = WD_ALIGN_PARAGRAPH.CENTER
        doc.add_paragraph()  # Spacing

        # Parse Markdown paragraphs
        lines = markdown_text.split("\n")
        in_code_block = False
        code_lines = []

        for line in lines:
            stripped = line.strip()

            # Code block toggle
            if stripped.startswith("```"):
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

            if not stripped:
                continue

            # Headings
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
                # Blockquote
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Inches(0.5)
                cls._add_styled_runs(p, stripped[2:])
                for r in p.runs:
                    r.italic = True
            elif stripped.startswith("- ") or stripped.startswith("* "):
                p = doc.add_paragraph(style="List Bullet")
                cls._add_styled_runs(p, stripped[2:])
            elif re.match(r'^\d+\.\s', stripped):
                p = doc.add_paragraph(style="List Number")
                cls._add_styled_runs(p, re.sub(r'^\d+\.\s', '', stripped))
            else:
                p = doc.add_paragraph()
                p.paragraph_format.line_spacing = 1.15
                cls._add_styled_runs(p, stripped)

        # Bibliography section if provided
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
        """Parses inline bold, italic, and code tokens into native Word runs."""
        from docx.shared import Pt, RGBColor

        token_pattern = r'(\*\*[^*]+?\*\*|\*[^*]+?\*|`[^`]+?`)'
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
    def _rtf_escape(cls, text: str) -> str:
        """Escapes control characters for RTF."""
        return text.replace('\\', '\\\\').replace('{', '\\{').replace('}', '\\}')

    @classmethod
    def _export_via_rtf(cls, markdown_text: str, output_path: str, title: str,
                        author: str, bibliography: Optional[str]) -> str:
        """Fallback RTF export if python-docx is not installed, opened directly by Word."""
        if output_path.lower().endswith(".docx"):
            rtf_path = output_path[:-5] + ".rtf"
        elif output_path.lower().endswith(".rtf"):
            rtf_path = output_path
        else:
            rtf_path = output_path + ".rtf"

        header_rtf = "{\\rtf1\\ansi\\deff0\n{\\fonttbl{\\f0\\fnil\\fcharset0 Georgia;}}\n"
        content = header_rtf
        esc_title = cls._rtf_escape(title)
        esc_author = cls._rtf_escape(author)
        content += f"\\fs36 \\b {esc_title}\\b0 \\par\n"
        content += f"\\fs24 \\i {esc_author}\\i0 \\par\\par\n"

        for line in markdown_text.split("\n"):
            line = line.strip()
            if not line:
                content += "\\par\n"
            elif line.startswith("# "):
                content += f"\\fs32 \\b {cls._rtf_escape(line[2:])}\\b0 \\par\n"
            elif line.startswith("## "):
                content += f"\\fs28 \\b {cls._rtf_escape(line[3:])}\\b0 \\par\n"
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
