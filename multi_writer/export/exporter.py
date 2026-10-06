"""
Unified Exporter for Multi-Writer.
Compiles manuscripts into PDF, DOCX, LaTeX, HTML, and Markdown.
"""

import os
import subprocess
from typing import Optional, List
from .docx_export import DocxEngine


class ManuscriptExporter:
    @staticmethod
    def export_markdown(content: str, output_path: str):
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(content)

    @staticmethod
    def export_latex(content: str, output_path: str, title: str = "Manuscript",
                     author: str = "Author"):
        """Generates clean Overleaf-compatible LaTeX document."""
        tex_lines = [
            "\\documentclass[11pt,a4paper]{article}",
            "\\usepackage[utf8]{inputenc}",
            "\\usepackage{amsmath,amsfonts,amssymb}",
            "\\usepackage{graphicx}",
            "\\usepackage{hyperref}",
            "\\usepackage{booktabs}",
            "\\usepackage{cite}",
            f"\\title{{{title}}}",
            f"\\author{{{author}}}",
            "\\date{\\today}",
            "\\begin{document}",
            "\\maketitle",
            ""
        ]

        # Convert basic markdown elements to LaTeX
        in_code = False
        for line in content.split("\n"):
            stripped = line.strip()
            if stripped.startswith("```"):
                if in_code:
                    tex_lines.append("\\end{verbatim}")
                    in_code = False
                else:
                    tex_lines.append("\\begin{verbatim}")
                    in_code = True
                continue

            if in_code:
                tex_lines.append(line)
                continue

            if stripped.startswith("### "):
                tex_lines.append(f"\\subsubsection{{{stripped[4:]}}}")
            elif stripped.startswith("## "):
                tex_lines.append(f"\\subsection{{{stripped[3:]}}}")
            elif stripped.startswith("# "):
                tex_lines.append(f"\\section{{{stripped[2:]}}}")
            elif stripped.startswith("- "):
                tex_lines.append(f"\\item {stripped[2:]}")
            else:
                tex_lines.append(stripped + "\n")

        tex_lines.append("\\end{document}")

        with open(output_path, "w", encoding="utf-8") as f:
            f.write("\n".join(tex_lines))

    @classmethod
    def export_docx(cls, content: str, output_path: str, title: str = "Manuscript",
                    author: str = "Author", bibliography: Optional[str] = None):
        DocxEngine.export_docx(content, output_path, title, author, bibliography)

    @classmethod
    def export_quarto(cls, content: str, output_path: str) -> bool:
        """Invokes Quarto CLI if installed on the host system."""
        ext = output_path.split(".")[-1]
        temp_qmd = output_path + ".temp.qmd"
        with open(temp_qmd, "w", encoding="utf-8") as f:
            f.write(content)

        try:
            subprocess.run(["quarto", "render", temp_qmd, "--to", ext, "--output", os.path.basename(output_path)],
                           check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if os.path.exists(temp_qmd):
                os.remove(temp_qmd)
            return True
        except Exception:
            if os.path.exists(temp_qmd):
                os.remove(temp_qmd)
            return False
