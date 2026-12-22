r"""
Multi-Writer — Unified Manuscript Exporter & Overleaf Round-Trip Bridge
======================================================================
Module:       multi_writer.export.exporter
Layer:        Exporters
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib (os, re, shutil, tempfile, zipfile, subprocess), DocxEngine, multi_writer.utils.syntax_highlighter

Purpose:
    Provides the top-level manuscript export and import façade across Markdown,
    Overleaf-compatible LaTeX (.tex and .zip archives with BibTeX), Microsoft
    Word (.docx via DocxEngine), and Quarto CLI rendering. Preserves display
    and inline math, citations, figures, tables, and syntax-highlighted code
    listings cleanly across Markdown <-> Overleaf round-trips.

Key Invariants & Design Notes:
    - Protects fenced code blocks, inline code spans, and LaTeX math environments
      with ordered sentinel placeholders before applying Markdown regex transforms
      so $, *, _, and backslashes inside code or equations are never corrupted.
    - Emits stock Overleaf/TeX Live \usepackage{listings} + \usepackage{xcolor}
      preambles lazily only when code blocks exist (\begin{lstlisting} for
      tagged fences, \begin{verbatim} for untagged fences), and restores
      lstlisting/minted/verbatim blocks back to Markdown fences on import.
    - Enforces zip-bomb decompression ceilings (50 MB/member, 250 MB total),
      depth-capped \input/\include expansion, and Quarto --no-execute with a
      strict output-format allowlist to prevent arbitrary code execution.
"""

import json
import os
import re
import shutil
import tempfile
import zipfile
import subprocess
from typing import Optional, List, Dict, Any, Tuple
from .docx_export import DocxEngine
from ..utils.syntax_highlighter import (
    build_latex_lstset_preamble,
    escape_latex_inline_code,
    latex_listings_options,
    normalize_language,
)


class ManuscriptExporter:
    ALLOWED_QUARTO_FORMATS = frozenset({"pdf", "docx", "html", "epub", "odt", "rtf"})
    MAX_ZIP_MEMBER_BYTES = 50 * 1024 * 1024  # 50 MB per member
    MAX_ZIP_TOTAL_BYTES = 250 * 1024 * 1024  # 250 MB total

    @staticmethod
    def export_markdown(content: str, output_path: str):
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(content)

    @staticmethod
    def extract_latex_envelope(latex_content: str) -> Dict[str, Any]:
        """Extract lossless LaTeX preamble, chapter-mode flag, and bibliography tail."""
        src = (latex_content or "").replace("\r\n", "\n")
        m_doc = re.search(r'\\begin\{document\}(.*?)\\end\{document\}', src, flags=re.DOTALL)
        if not m_doc:
            return {}
        preamble = src[:m_doc.start()].rstrip()
        raw_body = m_doc.group(1)
        has_maketitle = bool(re.search(r'\\maketitle\b', raw_body))
        uses_chapters = bool(re.search(r'\\chapter\*?\{', raw_body))
        bib_lines = re.findall(
            r'^[ \t]*\\(?:bibliographystyle|bibliography|printbibliography|addbibresource)(?:\[[^\]]*\])?(?:\{[^}]*\})?[ \t]*$',
            raw_body,
            flags=re.MULTILINE,
        )
        return {
            "preamble": preamble,
            "has_maketitle": has_maketitle,
            "uses_chapters": uses_chapters,
            "bib_block": "\n".join(bib_lines).strip(),
        }

    @classmethod
    def export_latex(cls, content: str, output_path: Optional[str] = None,
                     title: str = "Manuscript", author: str = "Author",
                     ref_manager=None, bib_filename: str = "references.bib",
                     latex_envelope: Optional[Dict[str, Any]] = None) -> str:
        """
        Generates clean Overleaf-compatible LaTeX document.
        Converts Markdown headings, pipe tables (booktabs), figures with {#label opts},
        bold/italics, lists, and citations ([@key] -> \\cite{key}; [pre @k1, post; @k2]
        -> \\parencites[pre][post]{k1}{k2}). Preserves language-tagged fenced code blocks
        as syntax-highlighted \\begin{lstlisting}[language=...] with xcolor/listings
        preamble, untagged fences as \\begin{verbatim}...\\end{verbatim}, properly escapes
        inline code in \\texttt{...}, preserves LaTeX math environments, and reattaches
        an optional `latex_envelope` (original preamble, chapter hierarchy, bibliography)
        for lossless LaTeX <-> Markdown <-> Word round-tripping.
        """
        envelope = dict(latex_envelope or {})
        uses_chapters = bool(envelope.get("uses_chapters", False))

        # 1. Protect fenced code blocks FIRST (before math or inline Markdown regexes!)
        # Ordered placeholder shielding (fenced code -> inline code -> math) prevents
        # Markdown bold/italic/citation/image regexes from corrupting literal syntax.
        code_placeholders: List[Tuple[str, str, str]] = []

        def _parse_fence_info(info: str) -> Tuple[str, str]:
            info_s = (info or "").strip()
            if not info_s:
                return "", ""
            caption = ""
            m_cap = re.search(r'(?:caption|title)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', info_s)
            if m_cap:
                caption = (m_cap.group(1) if m_cap.group(1) is not None else m_cap.group(2)).strip()
                info_s = (info_s[: m_cap.start()] + " " + info_s[m_cap.end() :]).strip()
            return info_s, caption

        def save_fenced_code(match):
            idx = len(code_placeholders)
            raw_lang, caption = _parse_fence_info(match.group(1))
            code_body = match.group(2)
            if code_body.endswith("\n"):
                code_body = code_body[:-1]
            code_placeholders.append((raw_lang, caption, code_body))
            return f"\n%%MW_CODE_EXP_{idx}%%\n"

        normalized_input = content.replace("\r\n", "\n")
        content_safe = re.sub(
            r'^[ \t]*```([^\n]*)\n(.*?)^[ \t]*```[ \t]*$',
            save_fenced_code,
            normalized_input,
            flags=re.MULTILINE | re.DOTALL,
        )

        # 2. Protect inline `code` BEFORE math and Markdown bold/italic regexes so $ / * / _ stay intact
        inline_code_placeholders: List[str] = []

        def save_inline_code(match):
            idx = len(inline_code_placeholders)
            inline_code_placeholders.append(match.group(1))
            return f"%%MW_INLCODE_EXP_{idx}%%"

        content_safe = re.sub(r'`([^`\n]+)`', save_inline_code, content_safe)

        # 3. Protect math blocks from markdown alterations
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

        # 4. Protect lossless table metadata comments (<!-- mw-table: {...} -->)
        table_meta_placeholders: List[Dict[str, str]] = []

        def _save_table_meta(match):
            idx = len(table_meta_placeholders)
            raw_json = match.group(1).strip()
            try:
                parsed_meta = json.loads(raw_json)
                if not isinstance(parsed_meta, dict):
                    parsed_meta = {}
            except Exception:
                parsed_meta = {}
            table_meta_placeholders.append(parsed_meta)
            return f"%%MW_TABMETA_{idx}%%"

        content_safe = re.sub(
            r'<!--\s*mw-table:\s*(\{.*?\})\s*-->',
            _save_table_meta,
            content_safe,
            flags=re.DOTALL,
        )

        # 5. Convert rich Pandoc/BibLaTeX citations with optional pre/post notes first,
        # then plain [@key1; @key2] -> \cite{key1, key2}
        def _convert_rich_citations(match):
            inner = match.group(1).strip()
            # Plain [@key] or [@key1; @key2] handled by simple converter for 100% backward compatibility
            if re.fullmatch(r'@[a-zA-Z0-9_\-]+(?:\s*[;,]\s*@?[a-zA-Z0-9_\-]+)*', inner):
                keys = [k.strip().lstrip('@') for k in re.split(r'[;,]', inner) if k.strip()]
                return f"\\cite{{{', '.join(keys)}}}"
            segments = [s.strip() for s in inner.split(';') if s.strip()]
            parsed_segs: List[Tuple[str, str, str]] = []
            for seg in segments:
                m_seg = re.match(r'^(.*?)@([a-zA-Z0-9_\-]+)(?:\s*,\s*(.*))?$', seg)
                if not m_seg:
                    return match.group(0)
                pre = m_seg.group(1).strip()
                key = m_seg.group(2).strip()
                post = (m_seg.group(3) or "").strip()
                parsed_segs.append((pre, key, post))
            if not parsed_segs:
                return match.group(0)
            if len(parsed_segs) == 1:
                pre, key, post = parsed_segs[0]
                if pre and post:
                    return f"\\parencite[{pre}][{post}]{{{key}}}"
                if post:
                    return f"\\parencite[{post}]{{{key}}}"
                if pre:
                    return f"\\parencite[{pre}][]{{{key}}}"
                return f"\\cite{{{key}}}"
            parts = []
            for pre, key, post in parsed_segs:
                if pre and post:
                    parts.append(f"[{pre}][{post}]{{{key}}}")
                elif post:
                    parts.append(f"[{post}]{{{key}}}")
                elif pre:
                    parts.append(f"[{pre}][]{{{key}}}")
                else:
                    parts.append(f"{{{key}}}")
            return "\\parencites" + "".join(parts)

        content_safe = re.sub(r'\[([^\[\]]*@[a-zA-Z0-9_\-]+[^\[\]]*)\]', _convert_rich_citations, content_safe)

        # Convert markdown images BEFORE hyperlinks (preserving optional {#fig:label width=...} attributes)
        def md_img_to_latex(match):
            alt = match.group(1).strip()
            path = match.group(2).strip()
            attrs = (match.group(3) or "").strip()
            cap = alt if alt else "Figure"
            stem = os.path.splitext(os.path.basename(path))[0]
            clean_lbl = f"fig:{re.sub(r'[^a-zA-Z0-9_]', '', stem.lower()) or 'fig'}"
            img_opts = "width=0.8\\linewidth"
            if attrs:
                m_id = re.search(r'#([a-zA-Z0-9_:\-]+)', attrs)
                if m_id:
                    clean_lbl = m_id.group(1)
                    attrs = (attrs[:m_id.start()] + " " + attrs[m_id.end():]).strip()
                if attrs:
                    img_opts = attrs
            return (
                f"\n\\begin{{figure}}[htbp]\n"
                f"  \\centering\n"
                f"  \\includegraphics[{img_opts}]{{{path}}}\n"
                f"  \\caption{{{cap}}}\n"
                f"  \\label{{{clean_lbl}}}\n"
                f"\\end{{figure}}\n"
            )

        content_safe = re.sub(r'!\[([^\]]*)\]\(([^)]+)\)(?:\{([^}]+)\})?', md_img_to_latex, content_safe)

        # Convert markdown inline styling
        content_safe = re.sub(r'\*\*(.+?)\*\*', r'\\textbf{\1}', content_safe)
        content_safe = re.sub(r'(?<!\*)\*([^*]+?)\*(?!\*)', r'\\textit{\1}', content_safe)
        content_safe = re.sub(r'(?<!\!)\[([^\]]+)\]\(([^)]+)\)', r'\\href{\2}{\1}', content_safe)

        # Build body lines BEFORE assembling the preamble so \usepackage{listings}/\usepackage{xcolor}
        # and the \lstset theme block are emitted only when at least one code fence is present.
        body_lines: List[str] = []
        has_code_blocks = bool(code_placeholders)
        in_code = False
        in_code_env = "verbatim"
        in_itemize = False
        in_enumerate = False
        pending_table_meta: Optional[Dict[str, str]] = None

        raw_lines = content_safe.split("\n")
        line_idx = 0
        while line_idx < len(raw_lines):
            line = raw_lines[line_idx]
            stripped = line.strip()
            line_idx += 1

            m_tmeta = re.fullmatch(r'%%MW_TABMETA_(\d+)%%', stripped)
            if m_tmeta:
                pending_table_meta = table_meta_placeholders[int(m_tmeta.group(1))]
                continue

            # Detect Markdown pipe tables (header row + separator row + optional data rows)
            if (
                not in_code
                and stripped.startswith("|")
                and stripped.endswith("|")
                and line_idx < len(raw_lines)
                and re.fullmatch(r'\|[\s:\-|]+\|', raw_lines[line_idx].strip())
                and "-" in raw_lines[line_idx]
            ):
                if in_itemize:
                    body_lines.append("\\end{itemize}")
                    in_itemize = False
                if in_enumerate:
                    body_lines.append("\\end{enumerate}")
                    in_enumerate = False

                def _split_md_row(row_s: str) -> List[str]:
                    return [c.strip() for c in row_s.strip().strip("|").split("|")]

                header_cells = _split_md_row(stripped)
                sep_cells = _split_md_row(raw_lines[line_idx].strip())
                line_idx += 1  # consume separator line
                data_rows: List[List[str]] = []
                while line_idx < len(raw_lines):
                    nxt = raw_lines[line_idx].strip()
                    if nxt.startswith("|") and nxt.endswith("|") and len(nxt) > 2:
                        data_rows.append(_split_md_row(nxt))
                        line_idx += 1
                    else:
                        break

                ncols = max(len(header_cells), max((len(r) for r in data_rows), default=0), 1)
                meta = pending_table_meta or {}
                pending_table_meta = None
                col_spec = str(meta.get("cols") or "").strip()
                if not col_spec:
                    inferred = []
                    for ci in range(ncols):
                        sc = sep_cells[ci] if ci < len(sep_cells) else "---"
                        if sc.startswith(":") and sc.endswith(":"):
                            inferred.append("c")
                        elif sc.endswith(":"):
                            inferred.append("r")
                        else:
                            inferred.append("l")
                    col_spec = "".join(inferred)

                def _pad_row(cells: List[str]) -> str:
                    padded = list(cells) + [""] * max(0, ncols - len(cells))
                    return " & ".join(padded[:ncols]) + " \\\\"

                body_lines.append("\\begin{table}[htbp]")
                body_lines.append("  \\centering")
                if meta.get("caption"):
                    body_lines.append(f"  \\caption{{{meta['caption']}}}")
                if meta.get("label"):
                    body_lines.append(f"  \\label{{{meta['label']}}}")
                body_lines.append(f"  \\begin{{tabular}}{{{col_spec}}}")
                body_lines.append("    \\toprule")
                body_lines.append(f"    {_pad_row(header_cells)}")
                body_lines.append("    \\midrule")
                for dr in data_rows:
                    body_lines.append(f"    {_pad_row(dr)}")
                body_lines.append("    \\bottomrule")
                body_lines.append("  \\end{tabular}")
                body_lines.append("\\end{table}")
                continue

            m_code = re.fullmatch(r'%%MW_CODE_EXP_(\d+)%%', stripped)
            if m_code:
                if in_itemize:
                    body_lines.append("\\end{itemize}")
                    in_itemize = False
                if in_enumerate:
                    body_lines.append("\\end{enumerate}")
                    in_enumerate = False
                code_idx = int(m_code.group(1))
                raw_lang, caption, code_body = code_placeholders[code_idx]
                if raw_lang:
                    opts = latex_listings_options(raw_lang, caption=caption)
                    begin_lst = f"\\begin{{lstlisting}}[{opts}]" if opts else "\\begin{lstlisting}"
                    body_lines.append(begin_lst)
                    body_lines.append(code_body)
                    body_lines.append("\\end{lstlisting}")
                else:
                    body_lines.append("\\begin{verbatim}")
                    body_lines.append(code_body)
                    body_lines.append("\\end{verbatim}")
                continue

            if stripped.startswith("```"):
                has_code_blocks = True
                if in_code:
                    body_lines.append(f"\\end{{{in_code_env}}}")
                    in_code = False
                    in_code_env = "verbatim"
                else:
                    if in_itemize:
                        body_lines.append("\\end{itemize}")
                        in_itemize = False
                    if in_enumerate:
                        body_lines.append("\\end{enumerate}")
                        in_enumerate = False
                    raw_lang, caption = _parse_fence_info(stripped[3:])
                    if raw_lang:
                        opts = latex_listings_options(raw_lang, caption=caption)
                        begin_lst = f"\\begin{{lstlisting}}[{opts}]" if opts else "\\begin{lstlisting}"
                        body_lines.append(begin_lst)
                        in_code_env = "lstlisting"
                    else:
                        body_lines.append("\\begin{verbatim}")
                        in_code_env = "verbatim"
                    in_code = True
                continue

            if in_code:
                body_lines.append(line)
                continue

            if stripped.startswith("- ") or stripped.startswith("* "):
                if not in_itemize:
                    if in_enumerate:
                        body_lines.append("\\end{enumerate}")
                        in_enumerate = False
                    body_lines.append("\\begin{itemize}")
                    in_itemize = True
                body_lines.append(f"  \\item {stripped[2:]}")
                continue
            elif in_itemize and not stripped.startswith("- ") and not stripped.startswith("* ") and stripped:
                body_lines.append("\\end{itemize}")
                in_itemize = False

            if re.match(r'^\d+\.\s+', stripped):
                if not in_enumerate:
                    if in_itemize:
                        body_lines.append("\\end{itemize}")
                        in_itemize = False
                    body_lines.append("\\begin{enumerate}")
                    in_enumerate = True
                item_text = re.sub(r'^\d+\.\s+', '', stripped)
                body_lines.append(f"  \\item {item_text}")
                continue
            elif in_enumerate and stripped:
                body_lines.append("\\end{enumerate}")
                in_enumerate = False

            if uses_chapters:
                if stripped.startswith("##### "):
                    body_lines.append(f"\\paragraph{{{stripped[6:]}}}")
                elif stripped.startswith("#### "):
                    body_lines.append(f"\\subsubsection{{{stripped[5:]}}}")
                elif stripped.startswith("### "):
                    body_lines.append(f"\\subsection{{{stripped[4:]}}}")
                elif stripped.startswith("## "):
                    body_lines.append(f"\\section{{{stripped[3:]}}}")
                elif stripped.startswith("# "):
                    body_lines.append(f"\\chapter{{{stripped[2:]}}}")
                elif stripped.startswith("> "):
                    body_lines.append(f"\\begin{{quote}}\n{stripped[2:]}\n\\end{{quote}}")
                else:
                    body_lines.append(stripped)
            else:
                if stripped.startswith("#### "):
                    body_lines.append(f"\\paragraph{{{stripped[5:]}}}")
                elif stripped.startswith("### "):
                    body_lines.append(f"\\subsubsection{{{stripped[4:]}}}")
                elif stripped.startswith("## "):
                    body_lines.append(f"\\subsection{{{stripped[3:]}}}")
                elif stripped.startswith("# "):
                    body_lines.append(f"\\section{{{stripped[2:]}}}")
                elif stripped.startswith("> "):
                    body_lines.append(f"\\begin{{quote}}\n{stripped[2:]}\n\\end{{quote}}")
                else:
                    body_lines.append(stripped)

        if in_itemize:
            body_lines.append("\\end{itemize}")
        if in_enumerate:
            body_lines.append("\\end{enumerate}")
        if in_code:
            body_lines.append(f"\\end{{{in_code_env}}}")

        preserved_preamble = str(envelope.get("preamble") or "").strip()
        if preserved_preamble:
            tex_lines = [preserved_preamble]
            if has_code_blocks and "\\usepackage{listings}" not in preserved_preamble:
                tex_lines.append("\\usepackage{listings}")
                if "\\usepackage{xcolor}" not in preserved_preamble:
                    tex_lines.append("\\usepackage{xcolor}")
                tex_lines.append(build_latex_lstset_preamble())
            tex_lines.append("\\begin{document}")
            if envelope.get("has_maketitle", False):
                tex_lines.append("\\maketitle")
            tex_lines.append("")
        else:
            tex_lines = [
                "\\documentclass[11pt,a4paper]{article}",
                "\\usepackage[utf8]{inputenc}",
                "\\usepackage{amsmath,amsfonts,amssymb}",
                "\\usepackage{graphicx}",
                "\\usepackage{hyperref}",
                "\\usepackage{booktabs}",
                "\\usepackage{cite}",
            ]
            if has_code_blocks:
                tex_lines.append("\\usepackage{listings}")
                tex_lines.append("\\usepackage{xcolor}")
                tex_lines.append(build_latex_lstset_preamble())
            tex_lines.extend([
                f"\\title{{{title}}}",
                f"\\author{{{author}}}",
                "\\date{\\today}",
                "\\begin{document}",
                "\\maketitle",
                "",
            ])
        tex_lines.extend(body_lines)

        # Bibliography support
        body_joined = "\n".join(body_lines)
        has_citations = bool(re.search(r'\\(?:paren|text|auto)?cites?\b', body_joined))
        preserved_bib = str(envelope.get("bib_block") or "").strip()
        if preserved_bib:
            tex_lines.append("")
            tex_lines.append(preserved_bib)
        elif has_citations or ref_manager is not None:
            bib_basename = os.path.splitext(os.path.basename(bib_filename))[0]
            tex_lines.append("")
            tex_lines.append("\\bibliographystyle{plain}")
            tex_lines.append(f"\\bibliography{{{bib_basename}}}")

        tex_lines.append("")
        tex_lines.append("\\end{document}")

        raw_tex = "\n".join(tex_lines)

        # Restore preserved inline code with single-pass LaTeX escaping (avoids double-escaping braces/backslashes)
        for i, code_span in enumerate(inline_code_placeholders):
            escaped_code = escape_latex_inline_code(code_span)
            raw_tex = raw_tex.replace(f"%%MW_INLCODE_EXP_{i}%%", f"\\texttt{{{escaped_code}}}")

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
        # Pass complete standalone LaTeX sources through verbatim to avoid double \documentclass wrapping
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

        # Extract lossless envelope (preamble, chapter hierarchy, bibliography block)
        envelope = cls.extract_latex_envelope(latex_content)
        uses_chapters = bool(envelope.get("uses_chapters", False))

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

        # Citations: \cite, Natbib \citep/\citet, and BibLaTeX \parencite(s)/\textcite(s)/\autocite(s)
        # Preserve optional [pre][post] arguments via Pandoc citation syntax while keeping plain keys as [@key]
        def _format_cite_segment(pre: str, keys_raw: str, post: str) -> List[str]:
            keys = [k.strip() for k in keys_raw.split(',') if k.strip()]
            out = []
            for idx_k, k in enumerate(keys):
                if idx_k == 0 and (pre or post):
                    seg = ""
                    if pre:
                        seg += f"{pre} "
                    seg += f"@{k}"
                    if post:
                        seg += f", {post}"
                    out.append(seg)
                else:
                    out.append(f"@{k}")
            return out

        def _plural_cite_to_md(match):
            groups = match.group(1)
            segs: List[str] = []
            has_notes = False
            for gm in re.finditer(r'(?:\[([^\]]*)\])?(?:\[([^\]]*)\])?\s*\{([^}]+)\}', groups):
                opt1, opt2, keys_raw = gm.group(1), gm.group(2), gm.group(3)
                if opt1 is not None and opt2 is not None:
                    pre, post = opt1.strip(), opt2.strip()
                elif opt1 is not None:
                    pre, post = "", opt1.strip()
                else:
                    pre, post = "", ""
                if pre or post:
                    has_notes = True
                segs.extend(_format_cite_segment(pre, keys_raw, post))
            if not segs:
                return ""
            if has_notes:
                return "[" + "; ".join(segs) + "]"
            return ' '.join(f'[{s}]' for s in segs)

        body = re.sub(
            r'\\(?:parencites|textcites|autocites|cites)\*?(?:\s*\([^)]*\)){0,2}((?:(?:\s*\[[^\]]*\]){0,2}\s*\{[^}]+\})+)',
            _plural_cite_to_md,
            body,
            flags=re.IGNORECASE,
        )

        def cite_to_markdown(match):
            opt1, opt2, keys_raw = match.group(1), match.group(2), match.group(3)
            if opt1 is not None and opt2 is not None:
                pre, post = opt1.strip(), opt2.strip()
            elif opt1 is not None:
                pre, post = "", opt1.strip()
            else:
                pre, post = "", ""
            segs = _format_cite_segment(pre, keys_raw, post)
            if not segs:
                return ""
            if pre or post:
                return "[" + "; ".join(segs) + "]"
            return ' '.join(f'[{s}]' for s in segs)

        body = re.sub(
            r'\\(?:parencite|textcite|autocite|citep|citet|cite)\*?(?:\s*\[([^\]]*)\])?(?:\s*\[([^\]]*)\])?\s*\{([^}]+)\}',
            cite_to_markdown,
            body,
            flags=re.IGNORECASE,
        )

        # Figures: \begin{figure}...\includegraphics[opts]{fn}...\caption{cap}...\label{lbl}...\end{figure}
        def fig_to_markdown(m):
            fig_text = m.group(1)
            m_img = re.search(r'\\includegraphics(?:\[([^\]]*)\])?\{([^}]+)\}', fig_text)
            m_cap = re.search(r'\\caption\{([^}]+)\}', fig_text)
            m_lbl = re.search(r'\\label\{([^}]+)\}', fig_text)
            opts = m_img.group(1).strip() if (m_img and m_img.group(1)) else ""
            fn = m_img.group(2).strip() if m_img else "image.png"
            cap = m_cap.group(1).strip() if m_cap else ""
            lbl = m_lbl.group(1).strip() if m_lbl else ""
            attr_parts = []
            if lbl:
                attr_parts.append(f"#{lbl}")
            if opts:
                attr_parts.append(opts)
            attr_str = f"{{{ ' '.join(attr_parts) }}}" if attr_parts else ""
            return f"\n![{cap}]({fn}){attr_str}\n"

        body = re.sub(r'\\begin\{figure\}(?:\[[^\]]*\])?(.*?)\\end\{figure\}', fig_to_markdown, body, flags=re.DOTALL)
        body = re.sub(r'\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}', r'![](\1)', body)

        # Tables: \begin{table}...\caption{...}...\label{...}...\begin{tabular}{cols}...\end{table}
        def table_to_markdown(m):
            tab_block = m.group(1)
            m_tab = re.search(r'\\begin\{tabular\}\s*\{([^}]+)\}(.*?)\\end\{tabular\}', tab_block, flags=re.DOTALL)
            if not m_tab:
                return ""
            col_spec = m_tab.group(1).strip()
            m_cap = re.search(r'\\caption\{([^}]+)\}', tab_block)
            m_lbl = re.search(r'\\label\{([^}]+)\}', tab_block)
            cleaned = re.sub(r'\\(toprule|midrule|bottomrule|hline)\s*', '', m_tab.group(2))
            rows = [r.strip() for r in re.split(r'\\\\', cleaned) if r.strip()]
            if not rows:
                return ""
            parsed_rows = [[c.strip() for c in r.split('&')] for r in rows]
            max_c = max(len(r) for r in parsed_rows)
            for r in parsed_rows:
                while len(r) < max_c:
                    r.append("")
            meta: Dict[str, str] = {}
            if m_cap:
                meta["caption"] = m_cap.group(1).strip()
            if m_lbl:
                meta["label"] = m_lbl.group(1).strip()
            if col_spec:
                meta["cols"] = col_spec
            res: List[str] = []
            if meta:
                res.append(f"<!-- mw-table: {json.dumps(meta, ensure_ascii=False)} -->")
            res.append("| " + " | ".join(parsed_rows[0]) + " |")
            res.append("| " + " | ".join(["---"] * max_c) + " |")
            for r in parsed_rows[1:]:
                res.append("| " + " | ".join(r) + " |")
            return "\n" + "\n".join(res) + "\n"

        body = re.sub(r'\\begin\{table\}(?:\[[^\]]*\])?(.*?)\\end\{table\}', table_to_markdown, body, flags=re.DOTALL)

        # Sections & chapters (preserve hierarchy when \chapter is present)
        if uses_chapters:
            body = re.sub(r'\\paragraph\*?\{([^}]+)\}', r'##### \1', body)
            body = re.sub(r'\\subsubsection\*?\{([^}]+)\}', r'#### \1', body)
            body = re.sub(r'\\subsection\*?\{([^}]+)\}', r'### \1', body)
            body = re.sub(r'\\section\*?\{([^}]+)\}', r'## \1', body)
            body = re.sub(r'\\chapter\*?\{([^}]+)\}', r'# \1', body)
        else:
            body = re.sub(r'\\chapter\*?\{([^}]+)\}', r'# \1', body)
            body = re.sub(r'\\section\*?\{([^}]+)\}', r'# \1', body)
            body = re.sub(r'\\subsection\*?\{([^}]+)\}', r'## \1', body)
            body = re.sub(r'\\subsubsection\*?\{([^}]+)\}', r'### \1', body)
            body = re.sub(r'\\paragraph\*?\{([^}]+)\}', r'#### \1', body)

        # Text formatting
        body = re.sub(r'\\textbf\{([^}]+)\}', r'**\1**', body)
        body = re.sub(r'\\(?:textit|emph)\{([^}]+)\}', r'*\1*', body)
        body = re.sub(r'\\texttt\{([^}]+)\}', r'`\1`', body)
        body = re.sub(r'\\href\{([^}]+)\}\{([^}]+)\}', r'[\2](\1)', body)

        # Map lstlisting, minted, and verbatim blocks back to language-normalized Markdown code fences
        def _lst_to_md(m):
            opts = m.group(1) or ""
            code_body = m.group(2).strip("\n")
            lm = re.search(r"language\s*=\s*\{?([^},\]]+)\}?", opts, re.IGNORECASE)
            lang = normalize_language(lm.group(1)) if lm else ""
            fence_tag = "" if lang in ("", "plain") else lang
            return f"```{fence_tag}\n{code_body}\n```"

        body = re.sub(
            r'\\begin\{lstlisting\}(?:\[([^\]]*)\])?(.*?)\\end\{lstlisting\}',
            _lst_to_md,
            body,
            flags=re.DOTALL,
        )
        body = re.sub(
            r'\\begin\{minted\}(?:\[[^\]]*\])?\{([^}]+)\}(.*?)\\end\{minted\}',
            lambda m: f"```{normalize_language(m.group(1))}\n{m.group(2).strip(chr(10))}\n```",
            body,
            flags=re.DOTALL,
        )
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
            "content": body,
            "envelope": envelope,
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

        # Enforce per-member (50 MB) and aggregate (250 MB) uncompressed ceilings against zip bombs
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

        # Recursively expand \input{...} and \include{...} across bundled .tex files (depth<=10 blocks cyclic includes)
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

        # Hardened subprocess invocation: --no-execute blocks untrusted chunk execution,
        # ALLOWED_QUARTO_FORMATS constrains --to, and '--' stops leading-dash filename flag injection.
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
