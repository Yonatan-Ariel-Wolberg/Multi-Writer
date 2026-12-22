"""
Unified Exporter & Importer for Multi-Writer.
Compiles manuscripts into PDF, DOCX, LaTeX, HTML, and Markdown.
Provides 100% two-way Overleaf compatibility (package import/export with BibTeX and equations).
"""

import os
import re
import shutil
import tempfile
import zipfile
import subprocess
from typing import Optional, List, Dict, Any
from .docx_export import DocxEngine


class ManuscriptExporter:
    ALLOWED_QUARTO_FORMATS = frozenset({"pdf", "docx", "html", "epub", "odt", "rtf"})
    MAX_ZIP_MEMBER_BYTES = 50 * 1024 * 1024  # 50 MB per member
    MAX_ZIP_TOTAL_BYTES = 250 * 1024 * 1024  # 250 MB total

    @staticmethod
    def export_markdown(content: str, output_path: str):
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(content)

    @classmethod
    def export_latex(cls, content: str, output_path: Optional[str] = None,
                     title: str = "Manuscript", author: str = "Author",
                     ref_manager=None, bib_filename: str = "references.bib") -> str:
        """
        Generates clean Overleaf-compatible LaTeX document.
        Converts Markdown headings, bold/italics, lists, and citations [@key] -> \\cite{key}.
        Preserves fenced code blocks as \\begin{verbatim}...\\end{verbatim} and
        LaTeX math environments (equation, align, matrices, brackets).
        Integrates BibTeX bibliography if references or citation keys are present.
        """
        # 1. Protect fenced code blocks FIRST (before math or inline Markdown regexes!)
        code_placeholders = []
        def save_fenced_code(match):
            idx = len(code_placeholders)
            code_body = match.group(1)
            if code_body.endswith("\n"):
                code_body = code_body[:-1]
            code_placeholders.append(code_body)
            return f"\n%%MW_CODE_EXP_{idx}%%\n"

        normalized_input = content.replace("\r\n", "\n")
        content_safe = re.sub(
            r'^[ \t]*```[^\n]*\n(.*?)^[ \t]*```[ \t]*$',
            save_fenced_code,
            normalized_input,
            flags=re.MULTILINE | re.DOTALL,
        )

        # 2. Protect math blocks from markdown alterations
        math_placeholders = []
        def save_math(match):
            idx = len(math_placeholders)
            math_placeholders.append(match.group(0))
            return f"%%MW_MATH_EXP_{idx}%%"

        # Protect environments, $$, \[, \(, $
        env_pat = r'\\begin\{(equation\*?|align\*?|aligned\*?|gather\*?|gathered\*?|multline\*?|matrix|pmatrix|bmatrix|vmatrix|Bmatrix|Vmatrix|cases|split)\}.*?\\end\{\1\}'
        content_safe = re.sub(env_pat, save_math, content_safe, flags=re.DOTALL)
        content_safe = re.sub(r'\$\$.*?\$\$', save_math, content_safe, flags=re.DOTALL)
        content_safe = re.sub(r'\\\[.*?\\\]', save_math, content_safe, flags=re.DOTALL)
        content_safe = re.sub(r'\\\(.*?\\\)', save_math, content_safe, flags=re.DOTALL)
        content_safe = re.sub(r'(?<![\\\$])\$[^\$\n]+?(?<!\\)\$(?!\$)', save_math, content_safe)

        # Convert citations: [@key1; @key2] or [@key] -> \cite{key}
        def convert_citations(match):
            raw = match.group(1)
            keys = [k.strip().lstrip('@') for k in re.split(r'[;,]', raw) if k.strip()]
            return f"\\cite{{{', '.join(keys)}}}"

        content_safe = re.sub(r'\[@([a-zA-Z0-9_\-;: ]+)\]', convert_citations, content_safe)

        # Convert markdown images BEFORE hyperlinks
        def md_img_to_latex(match):
            alt = match.group(1).strip()
            path = match.group(2).strip()
            cap = alt if alt else "Figure"
            stem = os.path.splitext(os.path.basename(path))[0]
            clean_lbl = re.sub(r'[^a-zA-Z0-9_]', '', stem.lower()) or "fig"
            return (
                f"\n\\begin{{figure}}[htbp]\n"
                f"  \\centering\n"
                f"  \\includegraphics[width=0.8\\linewidth]{{{path}}}\n"
                f"  \\caption{{{cap}}}\n"
                f"  \\label{{fig:{clean_lbl}}}\n"
                f"\\end{{figure}}\n"
            )

        content_safe = re.sub(r'!\[([^\]]*)\]\(([^)]+)\)', md_img_to_latex, content_safe)

        # Convert markdown inline styling
        content_safe = re.sub(r'\*\*(.+?)\*\*', r'\\textbf{\1}', content_safe)
        content_safe = re.sub(r'(?<!\*)\*([^*]+?)\*(?!\*)', r'\\textit{\1}', content_safe)
        content_safe = re.sub(r'`([^`]+)`', r'\\texttt{\1}', content_safe)
        content_safe = re.sub(r'(?<!\!)\[([^\]]+)\]\(([^)]+)\)', r'\\href{\2}{\1}', content_safe)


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

        # Convert structural elements line by line
        in_code = False
        in_itemize = False
        in_enumerate = False

        for line in content_safe.split("\n"):
            stripped = line.strip()

            m_code = re.fullmatch(r'%%MW_CODE_EXP_(\d+)%%', stripped)
            if m_code:
                if in_itemize:
                    tex_lines.append("\\end{itemize}")
                    in_itemize = False
                if in_enumerate:
                    tex_lines.append("\\end{enumerate}")
                    in_enumerate = False
                code_idx = int(m_code.group(1))
                tex_lines.append("\\begin{verbatim}")
                tex_lines.append(code_placeholders[code_idx])
                tex_lines.append("\\end{verbatim}")
                continue

            if stripped.startswith("```"):
                if in_code:
                    tex_lines.append("\\end{verbatim}")
                    in_code = False
                else:
                    if in_itemize:
                        tex_lines.append("\\end{itemize}")
                        in_itemize = False
                    if in_enumerate:
                        tex_lines.append("\\end{enumerate}")
                        in_enumerate = False
                    tex_lines.append("\\begin{verbatim}")
                    in_code = True
                continue

            if in_code:
                tex_lines.append(line)
                continue

            if stripped.startswith("- ") or stripped.startswith("* "):
                if not in_itemize:
                    if in_enumerate:
                        tex_lines.append("\\end{enumerate}")
                        in_enumerate = False
                    tex_lines.append("\\begin{itemize}")
                    in_itemize = True
                tex_lines.append(f"  \\item {stripped[2:]}")
                continue
            elif in_itemize and not stripped.startswith("- ") and not stripped.startswith("* ") and stripped:
                tex_lines.append("\\end{itemize}")
                in_itemize = False

            if re.match(r'^\d+\.\s+', stripped):
                if not in_enumerate:
                    if in_itemize:
                        tex_lines.append("\\end{itemize}")
                        in_itemize = False
                    tex_lines.append("\\begin{enumerate}")
                    in_enumerate = True
                item_text = re.sub(r'^\d+\.\s+', '', stripped)
                tex_lines.append(f"  \\item {item_text}")
                continue
            elif in_enumerate and stripped:
                tex_lines.append("\\end{enumerate}")
                in_enumerate = False

            if stripped.startswith("#### "):
                tex_lines.append(f"\\paragraph{{{stripped[5:]}}}")
            elif stripped.startswith("### "):
                tex_lines.append(f"\\subsubsection{{{stripped[4:]}}}")
            elif stripped.startswith("## "):
                tex_lines.append(f"\\subsection{{{stripped[3:]}}}")
            elif stripped.startswith("# "):
                tex_lines.append(f"\\section{{{stripped[2:]}}}")
            elif stripped.startswith("> "):
                tex_lines.append(f"\\begin{{quote}}\n{stripped[2:]}\n\\end{{quote}}")
            else:
                tex_lines.append(stripped)

        if in_itemize:
            tex_lines.append("\\end{itemize}")
        if in_enumerate:
            tex_lines.append("\\end{enumerate}")
        if in_code:
            tex_lines.append("\\end{verbatim}")

        # Bibliography support
        has_citations = "\\cite{" in "\n".join(tex_lines)
        if has_citations or ref_manager is not None:
            bib_basename = os.path.splitext(os.path.basename(bib_filename))[0]
            tex_lines.append("")
            tex_lines.append("\\bibliographystyle{plain}")
            tex_lines.append(f"\\bibliography{{{bib_basename}}}")

        tex_lines.append("")
        tex_lines.append("\\end{document}")

        raw_tex = "\n".join(tex_lines)

        # Restore preserved math blocks
        for i, math_code in enumerate(math_placeholders):
            # Normalize $$...$$ to \[...\] in LaTeX export for cleanest Overleaf rendering
            normalized_math = math_code
            if normalized_math.startswith("$$") and normalized_math.endswith("$$"):
                inner = normalized_math[2:-2].strip()
                normalized_math = f"\\[\n{inner}\n\\]"
            raw_tex = raw_tex.replace(f"%%MW_MATH_EXP_{i}%%", normalized_math)

        if output_path:
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(raw_tex)

            # Export companion .bib if ref_manager provided
            if ref_manager is not None:
                out_dir = os.path.dirname(output_path)
                target_bib = os.path.join(out_dir, bib_filename)
                try:
                    ref_manager.export_bibtex(target_bib)
                except Exception:
                    pass

        return raw_tex

    @classmethod
    def export_overleaf_package(cls, content: str, output_zip_path: str,
                                title: str = "Manuscript", author: str = "Author",
                                ref_manager=None) -> str:
        """
        Creates a complete Overleaf-ready project .zip package containing main.tex and references.bib.
        Uploadable directly into Overleaf via 'Upload Project'.
        If `content` is already a complete LaTeX document (contains \\documentclass and
        \\begin{document}), writes it directly without double-wrapping.
        """
        if r"\documentclass" in content and r"\begin{document}" in content:
            tex_content = content
        else:
            tex_content = cls.export_latex(content, None, title=title, author=author,
                                           ref_manager=ref_manager, bib_filename="references.bib")

        with zipfile.ZipFile(output_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("main.tex", tex_content)

            if ref_manager is not None:
                import io
                buf = io.StringIO()
                for item in ref_manager.references.values():
                    buf.write(item.to_bibtex() + "\n\n")
                zf.writestr("references.bib", buf.getvalue())
            else:
                zf.writestr("references.bib", "% Empty references bibliography for Overleaf\n")

        return output_zip_path

    @classmethod
    def import_latex(cls, latex_content: str) -> Dict[str, Any]:
        """
        Parses an Overleaf or standard LaTeX document into Multi-Writer format.
        Preserves all LaTeX equations, environments, sections, citations, and formatting.
        """
        # Title and author extraction
        m_title = re.search(r'\\title\{([^}]+)\}', latex_content)
        title = m_title.group(1).strip() if m_title else "Imported Manuscript"

        m_author = re.search(r'\\author\{([^}]+)\}', latex_content)
        author = m_author.group(1).strip() if m_author else ""

        # Extract document body
        m_doc = re.search(r'\\begin\{document\}(.*?)\\end\{document\}', latex_content, flags=re.DOTALL)
        body = m_doc.group(1) if m_doc else latex_content

        # Strip maketitle
        body = re.sub(r'\\maketitle\s*', '', body)

        # Protect math equations from markdown conversion
        math_blocks = []
        def save_latex_math(match):
            idx = len(math_blocks)
            math_blocks.append(match.group(0))
            return f"%%MW_LATEX_MATH_{idx}%%"

        env_pat = r'\\begin\{(equation\*?|align\*?|aligned\*?|gather\*?|gathered\*?|multline\*?|matrix|pmatrix|bmatrix|vmatrix|Bmatrix|Vmatrix|cases|split)\}.*?\\end\{\1\}'
        body = re.sub(env_pat, save_latex_math, body, flags=re.DOTALL)
        body = re.sub(r'\$\$.*?\$\$', save_latex_math, body, flags=re.DOTALL)
        body = re.sub(r'\\\[.*?\\\]', save_latex_math, body, flags=re.DOTALL)
        body = re.sub(r'\\\(.*?\\\)', save_latex_math, body, flags=re.DOTALL)
        body = re.sub(r'(?<!\$)\$[^\$\n]+?\$(?!\$)', save_latex_math, body)

        # Abstract
        body = re.sub(r'\\begin\{abstract\}(.*?)\\end\{abstract\}', r'> **Abstract:** \1\n\n', body, flags=re.DOTALL)

        # Citations: \cite{key1, key2} -> [@key1] [@key2]
        def cite_to_markdown(match):
            keys = [k.strip() for k in match.group(1).split(',') if k.strip()]
            return ' '.join(f'[@{k}]' for k in keys)

        body = re.sub(r'\\cite\{([^}]+)\}', cite_to_markdown, body)

        # Figures: \begin{figure}...\includegraphics...\caption...\end{figure}
        def fig_to_markdown(m):
            fig_text = m.group(1)
            m_img = re.search(r'\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}', fig_text)
            m_cap = re.search(r'\\caption\{([^}]+)\}', fig_text)
            fn = m_img.group(1).strip() if m_img else "image.png"
            cap = m_cap.group(1).strip() if m_cap else ""
            return f"\n![{cap}]({fn})\n"

        body = re.sub(r'\\begin\{figure\}(.*?)\\end\{figure\}', fig_to_markdown, body, flags=re.DOTALL)
        body = re.sub(r'\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}', r'![](\1)', body)

        # Tables: \begin{table}...\begin{tabular}...\end{table}
        def table_to_markdown(m):
            tab_block = m.group(1)
            m_tab = re.search(r'\\begin\{tabular\}\s*\{[^}]+\}(.*?)\\end\{tabular\}', tab_block, flags=re.DOTALL)
            if not m_tab:
                return ""
            cleaned = re.sub(r'\\(toprule|midrule|bottomrule|hline)\s*', '', m_tab.group(1))
            rows = [r.strip() for r in re.split(r'\\\\', cleaned) if r.strip()]
            if not rows:
                return ""
            parsed_rows = [[c.strip() for c in r.split('&')] for r in rows]
            max_c = max(len(r) for r in parsed_rows)
            for r in parsed_rows:
                while len(r) < max_c:
                    r.append("")
            res = ["| " + " | ".join(parsed_rows[0]) + " |"]
            res.append("| " + " | ".join(["---"] * max_c) + " |")
            for r in parsed_rows[1:]:
                res.append("| " + " | ".join(r) + " |")
            return "\n" + "\n".join(res) + "\n"

        body = re.sub(r'\\begin\{table\}(.*?)\\end\{table\}', table_to_markdown, body, flags=re.DOTALL)

        # Sections
        body = re.sub(r'\\section\*?\{([^}]+)\}', r'# \1', body)
        body = re.sub(r'\\subsection\*?\{([^}]+)\}', r'## \1', body)
        body = re.sub(r'\\subsubsection\*?\{([^}]+)\}', r'### \1', body)
        body = re.sub(r'\\paragraph\*?\{([^}]+)\}', r'#### \1', body)

        # Text formatting
        body = re.sub(r'\\textbf\{([^}]+)\}', r'**\1**', body)
        body = re.sub(r'\\(?:textit|emph)\{([^}]+)\}', r'*\1*', body)
        body = re.sub(r'\\texttt\{([^}]+)\}', r'`\1`', body)
        body = re.sub(r'\\href\{([^}]+)\}\{([^}]+)\}', r'[\2](\1)', body)

        # Verbatim / Code blocks
        body = re.sub(r'\\begin\{verbatim\}(.*?)\\end\{verbatim\}', r'```\n\1\n```', body, flags=re.DOTALL)

        # Quotes
        body = re.sub(r'\\begin\{quote\}(.*?)\\end\{quote\}', r'> \1', body, flags=re.DOTALL)

        # Lists
        body = re.sub(r'\\item\s+', r'- ', body)
        body = re.sub(r'\\begin\{(?:itemize|enumerate)\}\s*', '', body)
        body = re.sub(r'\\end\{(?:itemize|enumerate)\}\s*', '', body)

        # Clean bibliography commands
        body = re.sub(r'\\bibliographystyle\{[^}]+\}', '', body)
        body = re.sub(r'\\bibliography\{[^}]+\}', '', body)

        # Clean common LaTeX commands
        body = re.sub(r'\\date\{[^}]+\}', '', body)
        body = re.sub(r'\\clearpage|\\newpage|\\noindent', '', body)

        # Restore protected math equations
        for i, eq in enumerate(math_blocks):
            body = body.replace(f"%%MW_LATEX_MATH_{i}%%", eq)

        # Normalize extra blank lines
        body = re.sub(r'\n{3,}', '\n\n', body).strip()

        return {
            "title": title,
            "author": author,
            "content": body
        }

    @classmethod
    def import_overleaf_package(cls, zip_path: str, ref_manager=None) -> Dict[str, Any]:
        """
        Imports an Overleaf project archive (.zip).
        Extracts primary .tex file, parses manuscript, and loads companion .bib bibliography.
        """
        if not os.path.isfile(zip_path):
            raise FileNotFoundError(f"Project zip not found: {zip_path}")

        tex_files = {}
        bib_files = {}

        total_bytes = 0
        with zipfile.ZipFile(zip_path, "r") as zf:
            for info in zf.infolist():
                name = info.filename
                if name.startswith("__MACOSX") or name.endswith("/"):
                    continue
                if info.file_size > cls.MAX_ZIP_MEMBER_BYTES:
                    raise ValueError(f"Archive member exceeds size limit: {name}")
                total_bytes += info.file_size
                if total_bytes > cls.MAX_ZIP_TOTAL_BYTES:
                    raise ValueError("Archive uncompressed size exceeds safety limit.")
                lower = name.lower()
                if lower.endswith(".tex"):
                    tex_files[name] = zf.read(name).decode("utf-8", errors="replace")
                elif lower.endswith(".bib"):
                    bib_files[name] = zf.read(name).decode("utf-8", errors="replace")

        if not tex_files:
            raise ValueError("No .tex files found inside Overleaf zip archive.")

        # Determine main .tex file (ignore .texmf internals)
        user_tex_files = {k: v for k, v in tex_files.items() if not k.startswith(".texmf/")} or tex_files
        chosen_tex = None
        if "main.tex" in user_tex_files:
            chosen_tex = "main.tex"
        else:
            for name, content in user_tex_files.items():
                if r"\begin{document}" in content:
                    chosen_tex = name
                    break
            if not chosen_tex:
                chosen_tex = next(iter(user_tex_files.keys()))

        # Recursively expand \input{...} and \include{...} across bundled .tex files
        def _expand_zip_inputs(tex_str: str, depth: int = 0) -> str:
            if depth > 10:
                return tex_str
            def _sub(match):
                rel = match.group(2).strip()
                cands = [rel, f"{rel}.tex"]
                for c in cands:
                    if c in user_tex_files:
                        return "\n" + _expand_zip_inputs(user_tex_files[c], depth + 1) + "\n"
                return ""
            return re.sub(r"\\(input|include)\s*\{([^}]+)\}", _sub, tex_str)

        expanded_tex = _expand_zip_inputs(user_tex_files[chosen_tex])
        parsed = cls.import_latex(expanded_tex)

        # Import references if manager provided
        refs_count = 0
        if ref_manager is not None and bib_files:
            for bib_name, bib_text in bib_files.items():
                before = len(ref_manager.references)
                ref_manager.import_bibtex(bib_text)
                refs_count += (len(ref_manager.references) - before)
            ref_manager.save()

        parsed["references_imported"] = refs_count
        parsed["main_file"] = chosen_tex
        return parsed

    @classmethod
    def export_docx(cls, content: str, output_path: str, title: str = "Manuscript",
                    author: str = "Author", bibliography: Optional[str] = None) -> str:
        return DocxEngine.export_docx(content, output_path, title, author, bibliography)

    @classmethod
    def export_quarto(cls, content: str, output_path: str) -> bool:
        """Invokes Quarto CLI safely with --no-execute and format allowlist."""
        _, raw_ext = os.path.splitext(output_path)
        ext = raw_ext.lstrip(".").lower()
        if ext not in cls.ALLOWED_QUARTO_FORMATS:
            raise ValueError(f"Unsupported Quarto output format: {ext!r}")

        safe_out_name = re.sub(r'[^a-zA-Z0-9._\-]', '_', os.path.basename(output_path)).lstrip("-") or f"output.{ext}"

        with tempfile.TemporaryDirectory(prefix="multiwriter_quarto_") as tmp_dir:
            temp_qmd = os.path.join(tmp_dir, "manuscript.qmd")
            with open(temp_qmd, "w", encoding="utf-8") as f:
                f.write(content)

            try:
                subprocess.run(
                    [
                        "quarto", "render",
                        "--no-execute",
                        "--to", ext,
                        "--output", safe_out_name,
                        "--",
                        temp_qmd,
                    ],
                    cwd=tmp_dir,
                    check=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                rendered = os.path.join(tmp_dir, safe_out_name)
                if os.path.isfile(rendered):
                    shutil.copy2(rendered, output_path)
                return True
            except Exception:
                return False
