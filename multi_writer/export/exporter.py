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
import posixpath
import re
import shutil
import tempfile
import zipfile
import subprocess
from typing import Optional, List, Dict, Any, Tuple, FrozenSet
from ..core.logging_utils import get_logger, log_suppressed
from .docx_export import DocxEngine
from .mermaid_renderer import MermaidRenderer
from ..utils.syntax_highlighter import (
    build_latex_lstset_preamble,
    escape_latex_inline_code,
    latex_listings_options,
    normalize_language,
)

_logger = get_logger("export.exporter")


class ManuscriptExporter:
    ALLOWED_QUARTO_FORMATS = frozenset({"pdf", "docx", "html", "epub", "odt", "rtf"})
    MAX_ZIP_MEMBER_BYTES = 50 * 1024 * 1024  # 50 MB per member
    MAX_ZIP_TOTAL_BYTES = 250 * 1024 * 1024  # 250 MB total
    MAX_ZIP_MEMBERS = 10000

    # Protected LaTeX commands whose brace arguments are identifiers, paths, keys, or URLs
    _PROTECTED_LATEX_CMD_NAMES = frozenset({
        "label", "ref", "eqref", "cref", "Cref", "autoref", "pageref", "nameref",
        "url", "input", "include", "bibliography", "bibliographystyle",
        "addbibresource", "begin", "end",
    })

    @staticmethod
    def _find_matching_brace(text: str, open_idx: int) -> int:
        """Finds matching '}' for '{' at open_idx respecting nested braces and backslash escapes."""
        if open_idx < 0 or open_idx >= len(text) or text[open_idx] != "{":
            return -1
        depth = 0
        i = open_idx
        n = len(text)
        while i < n:
            ch = text[i]
            if ch == "\\":
                i += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i
            i += 1
        return -1

    @classmethod
    def _extract_cmd_1arg(cls, text: str, cmd: str) -> Optional[str]:
        """Extracts balanced brace content of the first \\<cmd>{...} occurrence."""
        pat = re.compile(rf"\\{re.escape(cmd)}\s*\{{")
        m = pat.search(text)
        if not m:
            return None
        open_idx = m.end() - 1
        close_idx = cls._find_matching_brace(text, open_idx)
        if close_idx == -1:
            return None
        return text[open_idx + 1 : close_idx]

    @classmethod
    def _replace_cmd_1arg(cls, text: str, cmds: Tuple[str, ...], repl_fn, allow_star: bool = False) -> str:
        """Replaces \\<cmd>*?{balanced} occurrences across text respecting nested braces."""
        star_part = r"\*?" if allow_star else ""
        cmd_alt = "|".join(re.escape(c) for c in cmds)
        pat = re.compile(rf"\\({cmd_alt}){star_part}\s*\{{")
        out: List[str] = []
        pos = 0
        n = len(text)
        while pos < n:
            m = pat.search(text, pos)
            if not m:
                out.append(text[pos:])
                break
            open_idx = m.end() - 1
            close_idx = cls._find_matching_brace(text, open_idx)
            if close_idx == -1:
                out.append(text[pos : m.end()])
                pos = m.end()
                continue
            out.append(text[pos : m.start()])
            inner = text[open_idx + 1 : close_idx]
            out.append(repl_fn(m.group(1), inner))
            pos = close_idx + 1
        return "".join(out)

    @classmethod
    def _replace_href(cls, text: str) -> str:
        """Converts \\href{url}{label} to Markdown [label](url) respecting nested braces."""
        pat = re.compile(r"\\href\s*\{")
        out: List[str] = []
        pos = 0
        n = len(text)
        while pos < n:
            m = pat.search(text, pos)
            if not m:
                out.append(text[pos:])
                break
            open1 = m.end() - 1
            close1 = cls._find_matching_brace(text, open1)
            if close1 == -1:
                out.append(text[pos : m.end()])
                pos = m.end()
                continue
            j = close1 + 1
            while j < n and text[j] in " \t\n":
                j += 1
            if j >= n or text[j] != "{":
                out.append(text[pos : close1 + 1])
                pos = close1 + 1
                continue
            close2 = cls._find_matching_brace(text, j)
            if close2 == -1:
                out.append(text[pos : j + 1])
                pos = j + 1
                continue
            out.append(text[pos : m.start()])
            url = text[open1 + 1 : close1]
            label = text[j + 1 : close2]
            out.append(f"[{label}]({url})")
            pos = close2 + 1
        return "".join(out)

    @staticmethod
    def _unescape_latex_inline_code(code: str) -> str:
        """Inverse of escape_latex_inline_code for lossless \\texttt{...} -> `...` round-tripping."""
        if not code:
            return ""
        token_map = {
            r"\textbackslash{}": "\\",
            r"\textbackslash ": "\\",
            r"\textasciicircum{}": "^",
            r"\textasciitilde{}": "~",
            r"\_": "_",
            r"\%": "%",
            r"\#": "#",
            r"\&": "&",
            r"\$": "$",
            r"\{": "{",
            r"\}": "}",
        }
        pat = re.compile(
            r"\\textbackslash\{\}|\\textbackslash |\\textasciicircum\{\}|\\textasciitilde\{\}|\\[_%#&${}]"
        )
        return pat.sub(lambda m: token_map.get(m.group(0), m.group(0)), code)

    @staticmethod
    def _split_latex_table_row(row: str) -> List[str]:
        """Splits a LaTeX table row strictly on unescaped '&' (even preceding backslashes)."""
        cells: List[str] = []
        buf: List[str] = []
        i = 0
        n = len(row)
        while i < n:
            if row[i] == "&":
                bs = 0
                k = i - 1
                while k >= 0 and row[k] == "\\":
                    bs += 1
                    k -= 1
                if bs % 2 == 0:
                    cells.append("".join(buf).strip())
                    buf = []
                    i += 1
                    continue
            buf.append(row[i])
            i += 1
        cells.append("".join(buf).strip())
        # Unescape \& -> & inside Markdown pipe cells so re-exporting escapes cleanly without duplication
        return [re.sub(r"(?<!\\)\\&", "&", c) for c in cells]

    @classmethod
    def _escape_latex_prose(cls, text: str) -> str:
        """
        Escapes bare %, &, #, _ in prose/headings/captions outside protected math, code,
        placeholders, already-escaped tokens, and identifier/path/URL LaTeX commands.
        """
        if not text:
            return text

        protected: List[str] = []

        def _stash(val: str) -> str:
            idx = len(protected)
            protected.append(val)
            return f"\uE000MWESC{idx}\uE001"

        work = text

        # 1. Protect \verb*?<delim>...<delim>
        work = re.sub(r"\\verb\*?([^a-zA-Z\s]).*?\1", lambda m: _stash(m.group(0)), work)

        # 2. Protect \includegraphics[opts]{path}
        work = re.sub(
            r"\\includegraphics(?:\[[^\]]*\])?\s*\{[^}]*\}",
            lambda m: _stash(m.group(0)),
            work,
        )

        # 3. Protect citation commands (including underscores in citekeys!)
        work = re.sub(
            r"\\(?:paren|text|auto)?cites?\*?(?:\s*\([^)]*\)){0,2}(?:(?:\s*\[[^\]]*\]){0,2}\s*\{[^}]*\})+",
            lambda m: _stash(m.group(0)),
            work,
        )

        # 4. Protect \href{URL} prefix (keep URL raw; allow display-text second arg to be escaped)
        work = re.sub(r"\\href\s*\{[^}]*\}", lambda m: _stash(m.group(0)), work)

        # 5. Protect identifier/path/env commands (\label, \ref, \url, \input, \begin, \end, etc.)
        id_cmds = "|".join(sorted(cls._PROTECTED_LATEX_CMD_NAMES))
        work = re.sub(
            rf"\\(?:{id_cmds})\*?\s*\{{[^}}]*\}}",
            lambda m: _stash(m.group(0)),
            work,
        )

        # 6. Escape bare %, &, #, _ when preceded by an EVEN number of backslashes (never double-escape)
        def _esc_special(m: re.Match) -> str:
            bs = m.group(1)
            ch = m.group(2)
            if len(bs) % 2 == 1:
                return m.group(0)
            return f"{bs}\\{ch}"

        work = re.sub(r"(\\*)(%|&|#|_)", _esc_special, work)

        # Restore stashed commands (in reverse in case any nested)
        for idx in range(len(protected) - 1, -1, -1):
            work = work.replace(f"\uE000MWESC{idx}\uE001", protected[idx])
        return work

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
        bib_lines_raw = re.findall(
            r'^[ \t]*\\(?:bibliographystyle|bibliography|printbibliography|addbibresource)(?:\[[^\]]*\])?(?:\{[^}]*\})?[ \t]*$',
            raw_body,
            flags=re.MULTILINE,
        )
        # Deduplicate identical bibliography directives preserving order
        seen_bib = set()
        bib_lines: List[str] = []
        for bl in bib_lines_raw:
            norm_bl = bl.strip()
            if norm_bl and norm_bl not in seen_bib:
                seen_bib.add(norm_bl)
                bib_lines.append(norm_bl)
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
                     latex_envelope: Optional[Dict[str, Any]] = None,
                     asset_dir: Optional[str] = None,
                     render_mermaid: bool = True,
                     mermaid_theme: str = "light",
                     mermaid_prefix: str = "mermaid_fig") -> str:
        """
        Generates clean Overleaf-compatible LaTeX document.
        Converts Markdown headings, pipe tables (booktabs), figures with {#label opts},
        bold/italics, lists, Portrait <-> Landscape section breaks (`<!-- section:landscape -->`
        / `<!-- section:portrait -->` -> `\\begin{landscape}`/`\\end{landscape}` with
        `\\usepackage{pdflscape}`), and citations ([@key] -> \\cite{key}; [pre @k1, post; @k2]
        -> \\parencites[pre][post]{k1}{k2}). When `render_mermaid=True` and an asset directory
        (`asset_dir` or `output_path` parent directory) is available, renders ```mermaid```
        blocks into `.svg` (+ 600-DPI `.png` companion) figures with `\\includegraphics`.
        Preserves language-tagged fenced code blocks as syntax-highlighted
        \\begin{lstlisting}[language=...] with xcolor/listings preamble, untagged fences as
        \\begin{verbatim}...\\end{verbatim}, properly escapes inline code in \\texttt{...},
        preserves LaTeX math environments, and reattaches an optional `latex_envelope`
        for lossless LaTeX <-> Markdown <-> Word round-tripping.
        """
        envelope = dict(latex_envelope or {})
        uses_chapters = bool(envelope.get("uses_chapters", False))

        normalized_input = content.replace("\r\n", "\n")

        # 0. When asset_dir or output_path is provided and render_mermaid=True, convert
        #    ```mermaid ... ``` fences into rendered .svg (+ 600-DPI .png companion) LaTeX figures.
        target_mermaid_dir: Optional[str] = None
        mermaid_rel_dir = ""
        if render_mermaid and "```mermaid" in normalized_input:
            if asset_dir:
                target_mermaid_dir = os.path.abspath(asset_dir)
                if output_path:
                    out_parent = os.path.dirname(os.path.abspath(output_path))
                    try:
                        rel_cand = os.path.relpath(target_mermaid_dir, out_parent).replace("\\", "/")
                        if not rel_cand.startswith("..") and not os.path.isabs(rel_cand):
                            mermaid_rel_dir = "" if rel_cand == "." else rel_cand
                    except ValueError as exc:
                        log_suppressed(_logger, "Could not compute relative Mermaid asset path", exc)
            elif output_path:
                target_mermaid_dir = os.path.dirname(os.path.abspath(output_path))

        if target_mermaid_dir:
            normalized_input, _mermaid_assets = MermaidRenderer.extract_and_replace_mermaid_blocks(
                normalized_input,
                asset_dir=target_mermaid_dir,
                prefix=mermaid_prefix,
                fmt="latex",
                theme=mermaid_theme,
                emit_png_companion=True,
                rel_dir=mermaid_rel_dir,
            )

        # 1. Protect fenced code blocks FIRST (before math or inline Markdown regexes!)
        # Use Unicode PUA sentinels (\uE000...\uE001) so placeholders contain ZERO %, _, *, &, #
        # and can never be corrupted by LaTeX escaping or Markdown regexes.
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
            return f"\n\uE000MWCODEEXP{idx}\uE001\n"

        content_safe = re.sub(
            r'^[ \t]*```([^\n]*)\n(.*?)^[ \t]*```[ \t]*$',
            save_fenced_code,
            normalized_input,
            flags=re.MULTILINE | re.DOTALL,
        )

        # 1b. Protect raw preserved LaTeX float/table environments (e.g. complex array/\input tables or subfigures)
        raw_latex_placeholders: List[str] = []

        def save_raw_latex(match):
            idx = len(raw_latex_placeholders)
            raw_latex_placeholders.append(match.group(0))
            return f"\n\uE000MWRAWLATEX{idx}\uE001\n"

        content_safe = re.sub(
            r'\\begin\{(table\*?|figure\*?|longtable|sidewaystable)\}(?:\[[^\]]*\])?.*?\\end\{\1\}',
            save_raw_latex,
            content_safe,
            flags=re.DOTALL,
        )

        # 1c. Protect mid-document Portrait <-> Landscape & Per-Section Page Numbering markers
        content_safe = re.sub(
            r'<!--\s*section\s*:\s*landscape\s*-->',
            "\n\uE000MWSECLANDSCAPE\uE001\n",
            content_safe,
            flags=re.IGNORECASE,
        )
        content_safe = re.sub(
            r'<!--\s*section\s*:\s*portrait\s*-->',
            "\n\uE000MWSECPORTRAIT\uE001\n",
            content_safe,
            flags=re.IGNORECASE,
        )

        pagenum_placeholders: List[Dict[str, Any]] = []

        def _save_titlepage_marker(_m: re.Match) -> str:
            idx = len(pagenum_placeholders)
            pagenum_placeholders.append({"kind": "titlepage"})
            return f"\n\uE000MWSECPGNUM{idx}\uE001\n"

        def _save_pagenum_marker(m: re.Match) -> str:
            idx = len(pagenum_placeholders)
            raw_fmt = m.group(1).strip()
            if raw_fmt in ("roman", "Roman", "alph", "Alph"):
                norm_fmt = raw_fmt
            elif raw_fmt.lower() in ("none", "gobble"):
                norm_fmt = "none"
            else:
                norm_fmt = "arabic"
            start_v = int(m.group(2)) if m.group(2) else None
            pagenum_placeholders.append({"kind": "page_number", "fmt": norm_fmt, "start": start_v})
            return f"\n\uE000MWSECPGNUM{idx}\uE001\n"

        content_safe = re.sub(
            r'<!--\s*section\s*:\s*titlepage-unnumbered\s*-->',
            _save_titlepage_marker,
            content_safe,
            flags=re.IGNORECASE,
        )
        content_safe = re.sub(
            r'<!--\s*[Ss][Ee][Cc][Tt][Ii][Oo][Nn]\s*:\s*[Pp][Aa][Gg][Ee]-[Nn][Uu][Mm][Bb][Ee][Rr]\s+'
            r'(roman|Roman|arabic|Arabic|alph|Alph|none|None|gobble|Gobble)'
            r'(?:\s+[Ss][Tt][Aa][Rr][Tt]\s*=\s*(\d+))?\s*-->',
            _save_pagenum_marker,
            content_safe,
        )

        # 2. Protect inline `code` BEFORE math and Markdown bold/italic regexes so $ / * / _ stay intact
        inline_code_placeholders: List[str] = []

        def save_inline_code(match):
            idx = len(inline_code_placeholders)
            inline_code_placeholders.append(match.group(1))
            return f"\uE000MWINLCODEEXP{idx}\uE001"

        content_safe = re.sub(r'`([^`\n]+)`', save_inline_code, content_safe)

        # 3. Protect math blocks from markdown alterations
        math_placeholders: List[str] = []

        def save_math(match):
            idx = len(math_placeholders)
            math_placeholders.append(match.group(0))
            return f"\uE000MWMATHEXP{idx}\uE001"

        # Protect environments, $$, \[, \(, $
        env_pat = r'\\begin\{(equation\*?|align\*?|aligned\*?|gather\*?|gathered\*?|multline\*?|matrix|pmatrix|bmatrix|vmatrix|Bmatrix|Vmatrix|cases|split)\}.*?\\end\{\1\}'
        content_safe = re.sub(env_pat, save_math, content_safe, flags=re.DOTALL)
        content_safe = re.sub(r'\$\$.*?\$\$', save_math, content_safe, flags=re.DOTALL)
        content_safe = re.sub(r'\\\[.*?\\\]', save_math, content_safe, flags=re.DOTALL)
        content_safe = re.sub(r'\\\(.*?\\\)', save_math, content_safe, flags=re.DOTALL)
        content_safe = re.sub(r'(?<![\\\$])\$[^\$\n]+?(?<!\\)\$(?!\$)', save_math, content_safe)

        # 4. Protect lossless table metadata comments (<!-- mw-table: {...} -->)
        table_meta_placeholders: List[Dict[str, Any]] = []

        def _save_table_meta(match):
            idx = len(table_meta_placeholders)
            raw_json = match.group(1).strip()
            try:
                parsed_meta = json.loads(raw_json)
                if not isinstance(parsed_meta, dict):
                    parsed_meta = {}
            except Exception as exc:
                log_suppressed(_logger, "Invalid mw-table JSON metadata comment; ignoring metadata", exc)
                parsed_meta = {}
            table_meta_placeholders.append(parsed_meta)
            return f"\uE000MWTABMETA{idx}\uE001"

        content_safe = re.sub(
            r'<!--\s*mw-table:\s*(\{.*?\})\s*-->',
            _save_table_meta,
            content_safe,
            flags=re.DOTALL,
        )

        # 5. Per-line / per-cell inline Markdown -> LaTeX helper.
        # Runs AFTER block-level parsing (so '* First item\n* Second item' bullet lists are NEVER
        # misparsed as *italic* across lines!), and escapes bare %, &, #, _ outside protected spans.
        inline_protected_blocks: List[str] = []

        def _stash_inline_block(tex_frag: str) -> str:
            idx = len(inline_protected_blocks)
            inline_protected_blocks.append(tex_frag)
            return f"\uE000MWINLBLK{idx}\uE001"

        def _convert_rich_citations(match):
            inner = match.group(1).strip()
            # Plain [@key] or [@key1; @key2] handled by simple converter for 100% backward compatibility
            if re.fullmatch(r'@[a-zA-Z0-9_\-]+(?:\s*[;,]\s*@?[a-zA-Z0-9_\-]+)*', inner):
                keys = [k.strip().lstrip('@') for k in re.split(r'[;,]', inner) if k.strip()]
                return _stash_inline_block(f"\\cite{{{', '.join(keys)}}}")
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
                    return _stash_inline_block(f"\\parencite[{pre}][{post}]{{{key}}}")
                if post:
                    return _stash_inline_block(f"\\parencite[{post}]{{{key}}}")
                if pre:
                    return _stash_inline_block(f"\\parencite[{pre}][]{{{key}}}")
                return _stash_inline_block(f"\\cite{{{key}}}")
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
            return _stash_inline_block("\\parencites" + "".join(parts))

        def md_img_to_latex(match):
            alt = match.group(1).strip()
            path = match.group(2).strip()
            attrs = (match.group(3) or "").strip()
            cap = cls._escape_latex_prose(alt) if alt else "Figure"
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
            return _stash_inline_block(
                f"\n\\begin{{figure}}[htbp]\n"
                f"  \\centering\n"
                f"  \\includegraphics[{img_opts}]{{{path}}}\n"
                f"  \\caption{{{cap}}}\n"
                f"  \\label{{{clean_lbl}}}\n"
                f"\\end{{figure}}\n"
            )

        def _convert_inline_md(fragment: str) -> str:
            if not fragment:
                return ""
            s = re.sub(r'\[([^\[\]]*@[a-zA-Z0-9_\-]+[^\[\]]*)\]', _convert_rich_citations, fragment)
            s = re.sub(r'!\[([^\]]*)\]\(([^)]+)\)(?:\{([^}]+)\})?', md_img_to_latex, s)
            # Hyperlinks: keep URL raw, escape bare TeX specials inside link label
            s = re.sub(
                r'(?<!\!)\[([^\]]+)\]\(([^)]+)\)',
                lambda m: _stash_inline_block(f"\\href{{{m.group(2)}}}{{{cls._escape_latex_prose(m.group(1))}}}"),
                s,
            )
            # Bold & italic strictly within the current line/cell (never spanning across bullet-list lines)
            s = re.sub(r'\*\*(.+?)\*\*', r'\\textbf{\1}', s)
            s = re.sub(r'(?<!\*)\*(?!\s)([^*\n]+?)(?<!\s)\*(?!\*)', r'\\textit{\1}', s)
            # Escape bare %, &, #, _ outside protected commands/math/code
            s = cls._escape_latex_prose(s)
            return s

        # Build body lines BEFORE assembling the preamble so \usepackage{listings}/\usepackage{xcolor}
        # and \usepackage{pdflscape} are emitted only when actually used.
        body_lines: List[str] = []
        has_code_blocks = bool(code_placeholders)
        uses_landscape = False
        uses_diagbox = False
        in_landscape = False
        in_code = False
        in_code_env = "verbatim"
        in_itemize = False
        in_enumerate = False
        pending_table_meta: Optional[Dict[str, Any]] = None

        raw_lines = content_safe.split("\n")
        line_idx = 0
        while line_idx < len(raw_lines):
            line = raw_lines[line_idx]
            stripped = line.strip()
            line_idx += 1

            if stripped == "\uE000MWSECLANDSCAPE\uE001":
                if in_itemize:
                    body_lines.append("\\end{itemize}")
                    in_itemize = False
                if in_enumerate:
                    body_lines.append("\\end{enumerate}")
                    in_enumerate = False
                if not in_landscape:
                    body_lines.append("\\begin{landscape}")
                    in_landscape = True
                    uses_landscape = True
                continue

            if stripped == "\uE000MWSECPORTRAIT\uE001":
                if in_itemize:
                    body_lines.append("\\end{itemize}")
                    in_itemize = False
                if in_enumerate:
                    body_lines.append("\\end{enumerate}")
                    in_enumerate = False
                if in_landscape:
                    body_lines.append("\\end{landscape}")
                    in_landscape = False
                continue

            m_pgnum = re.fullmatch(r'\uE000MWSECPGNUM(\d+)\uE001', stripped)
            if m_pgnum:
                if in_itemize:
                    body_lines.append("\\end{itemize}")
                    in_itemize = False
                if in_enumerate:
                    body_lines.append("\\end{enumerate}")
                    in_enumerate = False
                pg_spec = pagenum_placeholders[int(m_pgnum.group(1))]
                if pg_spec["kind"] == "titlepage":
                    body_lines.append("\\thispagestyle{empty}")
                else:
                    fmt = pg_spec["fmt"]
                    latex_fmt = "gobble" if fmt == "none" else fmt
                    body_lines.append(f"\\pagenumbering{{{latex_fmt}}}")
                    if pg_spec.get("start") is not None:
                        body_lines.append(f"\\setcounter{{page}}{{{max(1, int(pg_spec['start']))}}}")
                continue

            m_tmeta = re.fullmatch(r'\uE000MWTABMETA(\d+)\uE001', stripped)
            if m_tmeta:
                pending_table_meta = table_meta_placeholders[int(m_tmeta.group(1))]
                continue

            m_raw = re.fullmatch(r'\uE000MWRAWLATEX(\d+)\uE001', stripped)
            if m_raw:
                if in_itemize:
                    body_lines.append("\\end{itemize}")
                    in_itemize = False
                if in_enumerate:
                    body_lines.append("\\end{enumerate}")
                    in_enumerate = False
                body_lines.append(raw_latex_placeholders[int(m_raw.group(1))])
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
                    inner_row = row_s.strip()
                    if inner_row.startswith("|"):
                        inner_row = inner_row[1:]
                    if inner_row.endswith("|"):
                        inner_row = inner_row[:-1]
                    cells_out: List[str] = []
                    buf: List[str] = []
                    b_depth = 0
                    c_depth = 0
                    i_pos = 0
                    n_len = len(inner_row)
                    while i_pos < n_len:
                        ch = inner_row[i_pos]
                        if ch == "\\" and i_pos + 1 < n_len and inner_row[i_pos + 1] == "|":
                            buf.append("|")
                            i_pos += 2
                            continue
                        if ch == "[":
                            b_depth += 1
                            buf.append(ch)
                        elif ch == "]" and b_depth > 0:
                            b_depth -= 1
                            buf.append(ch)
                        elif ch == "{":
                            c_depth += 1
                            buf.append(ch)
                        elif ch == "}" and c_depth > 0:
                            c_depth -= 1
                            buf.append(ch)
                        elif ch == "|" and b_depth == 0 and c_depth == 0:
                            cells_out.append("".join(buf).strip())
                            buf = []
                        else:
                            buf.append(ch)
                        i_pos += 1
                    cells_out.append("".join(buf).strip())
                    return cells_out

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

                def _convert_table_cell(raw_cell: str) -> str:
                    nonlocal uses_diagbox
                    m_diag = re.fullmatch(
                        r"\[\[\s*diag\s*:\s*([^|\]]+)\|\s*([^\]]+)\s*\]\]",
                        raw_cell.strip(),
                        flags=re.IGNORECASE,
                    )
                    if m_diag:
                        uses_diagbox = True
                        return f"\\diagbox{{{_convert_inline_md(m_diag.group(1).strip())}}}{{{_convert_inline_md(m_diag.group(2).strip())}}}"
                    if "\\diagbox" in raw_cell:
                        uses_diagbox = True
                        return raw_cell.strip()
                    return _convert_inline_md(raw_cell)

                def _pad_row(cells: List[str]) -> str:
                    padded = list(cells) + [""] * max(0, ncols - len(cells))
                    converted = [_convert_table_cell(c) for c in padded[:ncols]]
                    return " & ".join(converted) + " \\\\"

                tab_outer = "table*" if meta.get("starred") else "table"
                tab_inner = str(meta.get("env") or "tabular").strip()
                tab_width = str(meta.get("width") or "").strip()
                if tab_inner not in ("tabular", "tabularx", "tabulary", "tabular*"):
                    tab_inner = "tabular"

                body_lines.append(f"\\begin{{{tab_outer}}}[htbp]")
                body_lines.append("  \\centering")
                if meta.get("caption"):
                    body_lines.append(f"  \\caption{{{cls._escape_latex_prose(str(meta['caption']))}}}")
                if meta.get("label"):
                    body_lines.append(f"  \\label{{{meta['label']}}}")
                if tab_inner in ("tabularx", "tabulary", "tabular*") and tab_width:
                    body_lines.append(f"  \\begin{{{tab_inner}}}{{{tab_width}}}{{{col_spec}}}")
                else:
                    body_lines.append(f"  \\begin{{{tab_inner}}}{{{col_spec}}}")
                body_lines.append("    \\toprule")
                body_lines.append(f"    {_pad_row(header_cells)}")
                body_lines.append("    \\midrule")
                for dr in data_rows:
                    body_lines.append(f"    {_pad_row(dr)}")
                body_lines.append("    \\bottomrule")
                body_lines.append(f"  \\end{{{tab_inner}}}")
                body_lines.append(f"\\end{{{tab_outer}}}")
                continue

            m_code = re.fullmatch(r'\uE000MWCODEEXP(\d+)\uE001', stripped)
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

            # Parse unordered bullet lists ('- ' or '* ') BEFORE inline italic conversion!
            if stripped.startswith("- ") or stripped.startswith("* "):
                if not in_itemize:
                    if in_enumerate:
                        body_lines.append("\\end{enumerate}")
                        in_enumerate = False
                    body_lines.append("\\begin{itemize}")
                    in_itemize = True
                body_lines.append(f"  \\item {_convert_inline_md(stripped[2:])}")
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
                body_lines.append(f"  \\item {_convert_inline_md(item_text)}")
                continue
            elif in_enumerate and stripped:
                body_lines.append("\\end{enumerate}")
                in_enumerate = False

            if uses_chapters:
                if stripped.startswith("##### "):
                    body_lines.append(f"\\paragraph{{{_convert_inline_md(stripped[6:])}}}")
                elif stripped.startswith("#### "):
                    body_lines.append(f"\\subsubsection{{{_convert_inline_md(stripped[5:])}}}")
                elif stripped.startswith("### "):
                    body_lines.append(f"\\subsection{{{_convert_inline_md(stripped[4:])}}}")
                elif stripped.startswith("## "):
                    body_lines.append(f"\\section{{{_convert_inline_md(stripped[3:])}}}")
                elif stripped.startswith("# "):
                    body_lines.append(f"\\chapter{{{_convert_inline_md(stripped[2:])}}}")
                elif stripped.startswith("> "):
                    body_lines.append(f"\\begin{{quote}}\n{_convert_inline_md(stripped[2:])}\n\\end{{quote}}")
                elif stripped.startswith("%") and envelope:
                    body_lines.append(stripped)
                else:
                    body_lines.append(_convert_inline_md(stripped))
            else:
                if stripped.startswith("#### "):
                    body_lines.append(f"\\paragraph{{{_convert_inline_md(stripped[5:])}}}")
                elif stripped.startswith("### "):
                    body_lines.append(f"\\subsubsection{{{_convert_inline_md(stripped[4:])}}}")
                elif stripped.startswith("## "):
                    body_lines.append(f"\\subsection{{{_convert_inline_md(stripped[3:])}}}")
                elif stripped.startswith("# "):
                    body_lines.append(f"\\section{{{_convert_inline_md(stripped[2:])}}}")
                elif stripped.startswith("> "):
                    body_lines.append(f"\\begin{{quote}}\n{_convert_inline_md(stripped[2:])}\n\\end{{quote}}")
                elif stripped.startswith("%") and envelope:
                    body_lines.append(stripped)
                else:
                    body_lines.append(_convert_inline_md(stripped))

        if in_itemize:
            body_lines.append("\\end{itemize}")
        if in_enumerate:
            body_lines.append("\\end{enumerate}")
        if in_code:
            body_lines.append(f"\\end{{{in_code_env}}}")
        if in_landscape:
            body_lines.append("\\end{landscape}")
            in_landscape = False

        preserved_preamble = str(envelope.get("preamble") or "").strip()
        if preserved_preamble:
            tex_lines = [preserved_preamble]
            if uses_landscape and "\\usepackage{pdflscape}" not in preserved_preamble and "\\usepackage{lscape}" not in preserved_preamble:
                tex_lines.append("\\usepackage{pdflscape}")
            if uses_diagbox and "\\usepackage{diagbox}" not in preserved_preamble:
                tex_lines.append("\\usepackage{diagbox}")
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
            if uses_landscape:
                tex_lines.append("\\usepackage{pdflscape}")
            if uses_diagbox:
                tex_lines.append("\\usepackage{diagbox}")
            if has_code_blocks:
                tex_lines.append("\\usepackage{listings}")
                tex_lines.append("\\usepackage{xcolor}")
                tex_lines.append(build_latex_lstset_preamble())
            tex_lines.extend([
                f"\\title{{{cls._escape_latex_prose(title)}}}",
                f"\\author{{{cls._escape_latex_prose(author)}}}",
                "\\date{\\today}",
                "\\begin{document}",
                "\\maketitle",
                "",
            ])
        tex_lines.extend(body_lines)

        # Bibliography support (deduplicated against body so \printbibliography never multiplies!)
        body_joined = "\n".join(body_lines)
        for idx, frag in enumerate(inline_protected_blocks):
            body_joined = body_joined.replace(f"\uE000MWINLBLK{idx}\uE001", frag)
        has_citations = bool(re.search(r'\\(?:paren|text|auto)?cites?\b', body_joined))
        preserved_bib = str(envelope.get("bib_block") or "").strip()
        if preserved_bib:
            dedup_bib = [
                bl.strip()
                for bl in preserved_bib.splitlines()
                if bl.strip() and bl.strip() not in body_joined
            ]
            if dedup_bib:
                tex_lines.append("")
                tex_lines.extend(dedup_bib)
        elif has_citations or ref_manager is not None:
            if "\\bibliography{" not in body_joined and "\\printbibliography" not in body_joined:
                bib_basename = os.path.splitext(os.path.basename(bib_filename))[0]
                tex_lines.append("")
                tex_lines.append("\\bibliographystyle{plain}")
                tex_lines.append(f"\\bibliography{{{bib_basename}}}")

        tex_lines.append("")
        tex_lines.append("\\end{document}")

        raw_tex = "\n".join(tex_lines)

        # Restore protected inline blocks (citations, figures, hrefs)
        for idx in range(len(inline_protected_blocks) - 1, -1, -1):
            raw_tex = raw_tex.replace(f"\uE000MWINLBLK{idx}\uE001", inline_protected_blocks[idx])

        # Restore preserved inline code with single-pass LaTeX escaping (avoids double-escaping braces/backslashes)
        for i, code_span in enumerate(inline_code_placeholders):
            escaped_code = escape_latex_inline_code(code_span)
            raw_tex = raw_tex.replace(f"\uE000MWINLCODEEXP{i}\uE001", f"\\texttt{{{escaped_code}}}")

        # Restore preserved math blocks
        for i, math_code in enumerate(math_placeholders):
            # Normalize $$...$$ to \[...\] in LaTeX export for cleanest Overleaf rendering
            normalized_math = math_code
            if normalized_math.startswith("$$") and normalized_math.endswith("$$"):
                inner = normalized_math[2:-2].strip()
                normalized_math = f"\\[\n{inner}\n\\]"
            raw_tex = raw_tex.replace(f"\uE000MWMATHEXP{i}\uE001", normalized_math)

        # Restore any raw LaTeX blocks that appeared inline
        for i, raw_blk in enumerate(raw_latex_placeholders):
            raw_tex = raw_tex.replace(f"\uE000MWRAWLATEX{i}\uE001", raw_blk)

        if output_path:
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(raw_tex)

            # Export companion .bib if ref_manager provided
            if ref_manager is not None:
                out_dir = os.path.dirname(output_path)
                target_bib = os.path.join(out_dir, bib_filename)
                try:
                    ref_manager.export_bibtex(target_bib)
                except Exception as exc:
                    log_suppressed(_logger, f"Could not export companion BibTeX to {target_bib}", exc)

        return raw_tex

    @classmethod
    def export_latex_with_mermaid_assets(
        cls,
        content: str,
        output_dir: str,
        *,
        tex_filename: str = "manuscript.tex",
        title: str = "Manuscript",
        author: str = "Author",
        ref_manager=None,
        bib_filename: str = "references.bib",
        latex_envelope: Optional[Dict[str, Any]] = None,
        mermaid_theme: str = "light",
        mermaid_prefix: str = "mermaid_fig",
    ) -> Dict[str, Any]:
        """
        Export Markdown to Overleaf-ready LaTeX inside `output_dir`, rendering every
        ```` ```mermaid ... ``` ```` diagram to vector `.svg` + 600-DPI `.png` companion
        assets and returning the generated `.tex` path, TeX source, and asset lists.
        """
        os.makedirs(output_dir, exist_ok=True)
        processed_md, assets = MermaidRenderer.extract_and_replace_mermaid_blocks(
            content,
            asset_dir=output_dir,
            prefix=mermaid_prefix,
            fmt="latex",
            theme=mermaid_theme,
            emit_png_companion=True,
            rel_dir="",
        )
        tex_path = os.path.join(output_dir, tex_filename)
        tex_content = cls.export_latex(
            processed_md,
            output_path=tex_path,
            title=title,
            author=author,
            ref_manager=ref_manager,
            bib_filename=bib_filename,
            latex_envelope=latex_envelope,
            render_mermaid=False,  # already rendered above so assets are not double-generated
        )
        return {
            "tex_path": tex_path,
            "tex_content": tex_content,
            "assets": assets,
            "svg_assets": [p for p in assets if p.lower().endswith(".svg")],
            "png_assets": [p for p in assets if p.lower().endswith(".png")],
        }

    @classmethod
    def export_overleaf_package(cls, content: str, output_zip_path: str,
                                title: str = "Manuscript", author: str = "Author",
                                ref_manager=None) -> str:
        """
        Creates a complete Overleaf-ready project .zip package containing main.tex,
        references.bib, and any rendered Mermaid `.svg`/600-DPI `.png` figures.
        Uploadable directly into Overleaf via 'Upload Project'.
        If `content` is already a complete LaTeX document (contains \\documentclass and
        \\begin{document}), writes it directly without double-wrapping.
        """
        bundled_figures: List[Tuple[str, bytes]] = []
        # Pass complete standalone LaTeX sources through verbatim to avoid double \documentclass wrapping
        if r"\documentclass" in content and r"\begin{document}" in content:
            tex_content = content
        elif "```mermaid" in content:
            with tempfile.TemporaryDirectory(prefix="mw_overleaf_mmd_") as tmp_fig_dir:
                fig_dir = os.path.join(tmp_fig_dir, "figures")
                processed_md, assets = MermaidRenderer.extract_and_replace_mermaid_blocks(
                    content,
                    asset_dir=fig_dir,
                    prefix="mermaid_fig",
                    fmt="latex",
                    emit_png_companion=True,
                    rel_dir="figures",
                )
                for apath in assets:
                    if os.path.isfile(apath):
                        with open(apath, "rb") as fh:
                            bundled_figures.append((f"figures/{os.path.basename(apath)}", fh.read()))
                tex_content = cls.export_latex(
                    processed_md,
                    None,
                    title=title,
                    author=author,
                    ref_manager=ref_manager,
                    bib_filename="references.bib",
                    render_mermaid=False,
                )
        else:
            tex_content = cls.export_latex(content, None, title=title, author=author,
                                           ref_manager=ref_manager, bib_filename="references.bib")

        with zipfile.ZipFile(output_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("main.tex", tex_content)

            for arc_name, raw_bytes in bundled_figures:
                zf.writestr(arc_name, raw_bytes)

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
        Preserves all LaTeX code listings, equations, tables (tabular/tabularx/tabulary/tabular*/raw),
        figures/subfigures, sections, citations, and formatting without silent deletion.
        """
        # Title and author extraction (respecting nested braces)
        raw_title = cls._extract_cmd_1arg(latex_content, "title")
        title = raw_title.strip() if raw_title is not None else "Imported Manuscript"

        raw_author = cls._extract_cmd_1arg(latex_content, "author")
        author = raw_author.strip() if raw_author is not None else ""

        # Extract lossless envelope (preamble, chapter hierarchy, bibliography block)
        envelope = cls.extract_latex_envelope(latex_content)
        uses_chapters = bool(envelope.get("uses_chapters", False))

        # Extract document body
        m_doc = re.search(r'\\begin\{document\}(.*?)\\end\{document\}', latex_content, flags=re.DOTALL)
        body = m_doc.group(1) if m_doc else latex_content

        # Strip maketitle
        body = re.sub(r'\\maketitle\s*', '', body)

        # STEP 1: Protect fenced/verbatim/lstlisting/minted blocks and \verb|...| FIRST
        # BEFORE math, citations, figures, tables, sections, or formatting regexes run!
        code_blocks: List[str] = []
        inl_code_blocks: List[str] = []
        raw_blocks: List[str] = []

        def _stash_code(md_fence: str) -> str:
            idx = len(code_blocks)
            code_blocks.append(md_fence)
            return f"\n\uE000MWLATEXCODE{idx}\uE001\n"

        def _stash_inl_code(md_code: str) -> str:
            idx = len(inl_code_blocks)
            inl_code_blocks.append(md_code)
            return f"\uE000MWLATEXINL{idx}\uE001"

        def _stash_raw(raw_tex: str) -> str:
            idx = len(raw_blocks)
            raw_blocks.append(raw_tex)
            return f"\n\uE000MWLATEXRAW{idx}\uE001\n"

        def _lst_to_md(m):
            opts = m.group(1) or ""
            code_body = m.group(2).strip("\n")
            lm = re.search(r"language\s*=\s*\{?([^},\]]+)\}?", opts, re.IGNORECASE)
            lang = normalize_language(lm.group(1)) if lm else ""
            fence_tag = "" if lang in ("", "plain") else lang
            return _stash_code(f"```{fence_tag}\n{code_body}\n```")

        body = re.sub(
            r'\\begin\{lstlisting\}(?:\[([^\]]*)\])?(.*?)\\end\{lstlisting\}',
            _lst_to_md,
            body,
            flags=re.DOTALL,
        )
        body = re.sub(
            r'\\begin\{minted\}(?:\[[^\]]*\])?\{([^}]+)\}(.*?)\\end\{minted\}',
            lambda m: _stash_code(
                f"```{'' if normalize_language(m.group(1)) == 'plain' else normalize_language(m.group(1))}\n"
                f"{m.group(2).strip(chr(10))}\n```"
            ),
            body,
            flags=re.DOTALL,
        )
        body = re.sub(
            r'\\begin\{(verbatim\*?|Verbatim)\}(?:\[[^\]]*\])?(.*?)\\end\{\1\}',
            lambda m: _stash_code(f"```\n{m.group(2).strip(chr(10))}\n```"),
            body,
            flags=re.DOTALL,
        )

        # Protect inline \verb|...| BEFORE math/formatting regexes
        def _verb_to_md(m):
            val = m.group(2)
            return _stash_inl_code(f"`` {val} ``" if "`" in val else f"`{val}`")

        body = re.sub(r'\\verb\*?([^a-zA-Z\s])(.*?)\1', _verb_to_md, body)

        # STEP 2: Protect math equations from markdown conversion
        math_blocks: List[str] = []

        def save_latex_math(match):
            idx = len(math_blocks)
            math_blocks.append(match.group(0))
            return f"\uE000MWLATEXMATH{idx}\uE001"

        env_pat = r'\\begin\{(equation\*?|align\*?|aligned\*?|gather\*?|gathered\*?|multline\*?|matrix|pmatrix|bmatrix|vmatrix|Bmatrix|Vmatrix|cases|split)\}.*?\\end\{\1\}'
        body = re.sub(env_pat, save_latex_math, body, flags=re.DOTALL)
        body = re.sub(r'\$\$.*?\$\$', save_latex_math, body, flags=re.DOTALL)
        body = re.sub(r'\\\[.*?\\\]', save_latex_math, body, flags=re.DOTALL)
        body = re.sub(r'\\\(.*?\\\)', save_latex_math, body, flags=re.DOTALL)
        body = re.sub(r'(?<![\\\$])\$[^\$\n]+?(?<!\\)\$(?!\$)', save_latex_math, body)

        # Abstract
        body = re.sub(r'\\begin\{abstract\}(.*?)\\end\{abstract\}', r'> **Abstract:** \1\n\n', body, flags=re.DOTALL)

        # Landscape section breaks & Per-Section Page Numbering directives:
        # map \begin{landscape}/\end{landscape}, \thispagestyle{empty}, \frontmatter/\mainmatter/\backmatter,
        # and \pagenumbering{...} (+ optional \setcounter{page}{N}) to lossless Markdown comments!
        body = re.sub(r'\\begin\{landscape\}', '\n\n\uE000MWLATEXLANDSCAPE\uE001\n\n', body)
        body = re.sub(r'\\end\{landscape\}', '\n\n\uE000MWLATEXPORTRAIT\uE001\n\n', body)

        latex_pagenum_tokens: List[str] = []

        def _stash_pg_md(marker: str) -> str:
            idx = len(latex_pagenum_tokens)
            latex_pagenum_tokens.append(marker)
            return f"\n\n\uE000MWLATEXPGNUM{idx}\uE001\n\n"

        # 1. \pagenumbering{...} optionally followed by \setcounter{page}{N}
        def _pagenum_tex_to_md(m: re.Match) -> str:
            raw_fmt = m.group(1).strip()
            if raw_fmt in ("roman", "Roman", "alph", "Alph"):
                norm_fmt = raw_fmt
            elif raw_fmt.lower() in ("gobble", "none"):
                norm_fmt = "none"
            else:
                norm_fmt = "arabic"
            start_s = m.group(2)
            if start_s is not None:
                return _stash_pg_md(f"<!-- section:page-number {norm_fmt} start={max(1, int(start_s))} -->")
            if norm_fmt == "none":
                return _stash_pg_md("<!-- section:page-number none -->")
            return _stash_pg_md(f"<!-- section:page-number {norm_fmt} start=1 -->")

        body = re.sub(
            r'\\pagenumbering\s*\{\s*(roman|Roman|arabic|Arabic|alph|Alph|gobble|none)\s*\}'
            r'(?:\s*\\setcounter\s*\{\s*page\s*\}\s*\{\s*(\d+)\s*\})?',
            _pagenum_tex_to_md,
            body,
        )
        # 2. \frontmatter / \mainmatter / \backmatter (with optional immediately following \setcounter{page}{N})
        body = re.sub(
            r'\\frontmatter(?![a-zA-Z])(?:\s*\\setcounter\s*\{\s*page\s*\}\s*\{\s*(\d+)\s*\})?',
            lambda m: _stash_pg_md(
                f"<!-- section:page-number roman start={max(1, int(m.group(1))) if m.group(1) else 1} -->"
            ),
            body,
        )
        body = re.sub(
            r'\\mainmatter(?![a-zA-Z])(?:\s*\\setcounter\s*\{\s*page\s*\}\s*\{\s*(\d+)\s*\})?',
            lambda m: _stash_pg_md(
                f"<!-- section:page-number arabic start={max(1, int(m.group(1))) if m.group(1) else 1} -->"
            ),
            body,
        )
        body = re.sub(
            r'\\backmatter(?![a-zA-Z])',
            lambda _m: _stash_pg_md("<!-- section:page-number arabic -->"),
            body,
        )
        # 3. \thispagestyle{empty}
        body = re.sub(
            r'\\thispagestyle\s*\{\s*empty\s*\}',
            lambda _m: _stash_pg_md("<!-- section:titlepage-unnumbered -->"),
            body,
        )
        # 4. Any remaining standalone \setcounter{page}{N}
        body = re.sub(
            r'\\setcounter\s*\{\s*page\s*\}\s*\{\s*(\d+)\s*\}',
            lambda m: _stash_pg_md(f"<!-- section:page-number arabic start={max(1, int(m.group(1)))} -->"),
            body,
        )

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

        # Figures: handle figure and figure*; preserve multi-image / subfigure floats verbatim (never drop!)
        def fig_to_markdown(m):
            fig_env = m.group(1)
            fig_text = m.group(2)
            imgs = list(re.finditer(r'\\includegraphics(?:\[([^\]]*)\])?\{([^}]+)\}', fig_text))
            has_subfig = bool(re.search(r'\\begin\{subfigure\}|\\subfloat|\\subcaption|\\begin\{minipage\}', fig_text))
            if fig_env == "figure*" or has_subfig or len(imgs) != 1:
                return _stash_raw(m.group(0))
            m_img = imgs[0]
            raw_cap = cls._extract_cmd_1arg(fig_text, "caption")
            raw_lbl = cls._extract_cmd_1arg(fig_text, "label")
            opts = m_img.group(1).strip() if m_img.group(1) else ""
            fn = m_img.group(2).strip()
            cap = raw_cap.strip() if raw_cap is not None else ""
            lbl = raw_lbl.strip() if raw_lbl is not None else ""
            attr_parts = []
            if lbl:
                attr_parts.append(f"#{lbl}")
            if opts:
                attr_parts.append(opts)
            attr_str = f"{{{ ' '.join(attr_parts) }}}" if attr_parts else ""
            return f"\n![{cap}]({fn}){attr_str}\n"

        body = re.sub(r'\\begin\{(figure\*?)\}(?:\[[^\]]*\])?(.*?)\\end\{\1\}', fig_to_markdown, body, flags=re.DOTALL)
        body = re.sub(r'\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}', r'![](\1)', body)

        # Tables: parse tabular, tabularx, tabulary, tabular* (handling balanced braces and escaped \&).
        # NEVER silently return "" for array, \input{...}, or complex tables — preserve raw TeX verbatim!
        def _parse_inner_tabular(tab_block: str) -> Optional[Tuple[str, str, str, str]]:
            """Returns (env_name, width_arg, col_spec, inner_body) or None if unparseable."""
            m_start = re.search(r'\\begin\{(tabularx|tabulary|tabular\*|tabular)\}', tab_block)
            if not m_start:
                return None
            env_name = m_start.group(1)
            end_tag = f"\\end{{{env_name}}}"
            end_idx = tab_block.find(end_tag, m_start.end())
            if end_idx == -1:
                return None
            # Abort conversion (preserve raw TeX) if nested tabular or multiple tabulars exist inside the float
            cursor = m_start.end()
            n_b = len(tab_block)

            def _skip_ws(idx: int) -> int:
                while idx < n_b and tab_block[idx] in " \t\n\r":
                    idx += 1
                return idx

            def _skip_opt_bracket(idx: int) -> int:
                idx = _skip_ws(idx)
                if idx < n_b and tab_block[idx] == "[":
                    close_b = tab_block.find("]", idx + 1)
                    if close_b != -1:
                        return close_b + 1
                return idx

            cursor = _skip_opt_bracket(cursor)
            width_arg = ""
            if env_name in ("tabularx", "tabulary", "tabular*"):
                cursor = _skip_ws(cursor)
                if cursor >= n_b or tab_block[cursor] != "{":
                    return None
                close_w = cls._find_matching_brace(tab_block, cursor)
                if close_w == -1:
                    return None
                width_arg = tab_block[cursor + 1 : close_w].strip()
                cursor = close_w + 1
                cursor = _skip_opt_bracket(cursor)

            cursor = _skip_ws(cursor)
            if cursor >= n_b or tab_block[cursor] != "{":
                return None
            close_c = cls._find_matching_brace(tab_block, cursor)
            if close_c == -1 or close_c >= end_idx:
                return None
            col_spec = tab_block[cursor + 1 : close_c].strip()
            inner_body = tab_block[close_c + 1 : end_idx]

            # If inner body contains nested tabular, array, \input, or spanning macros, preserve raw TeX
            if re.search(r'\\begin\{(?:tabular|array)|\\(?:input|include|multicolumn|multirow)\b', inner_body):
                return None
            return env_name, width_arg, col_spec, inner_body

        def _tabular_body_to_md(env_name: str, width_arg: str, col_spec: str, inner_body: str,
                                caption: Optional[str], label: Optional[str], starred: bool) -> Optional[str]:
            # Strip rule directives cleanly (including \cmidrule(...){...} and \cline{...})
            cleaned = re.sub(r'\\(?:toprule|midrule|bottomrule|hline)\b(?:\[[^\]]*\])?\s*', '', inner_body)
            cleaned = re.sub(r'\\(?:cmidrule(?:\([^)]*\))?|cline)\{[^}]*\}\s*', '', cleaned)
            # Split rows on LaTeX row break '\\' (with optional vertical spacing like '\\[4pt]')
            raw_rows = [r.strip() for r in re.split(r'\\\\(?:\s*\[[^\]]*\])?', cleaned) if r.strip()]
            if not raw_rows:
                return None
            parsed_rows = [cls._split_latex_table_row(r) for r in raw_rows]
            max_c = max(len(r) for r in parsed_rows)
            if max_c == 0:
                return None
            for r in parsed_rows:
                while len(r) < max_c:
                    r.append("")

            meta: Dict[str, Any] = {}
            if caption:
                meta["caption"] = caption.strip()
            if label:
                meta["label"] = label.strip()
            if col_spec:
                meta["cols"] = col_spec
            if env_name != "tabular":
                meta["env"] = env_name
            if width_arg:
                meta["width"] = width_arg
            if starred:
                meta["starred"] = True

            res: List[str] = []
            if meta:
                res.append(f"<!-- mw-table: {json.dumps(meta, ensure_ascii=False)} -->")
            res.append("| " + " | ".join(parsed_rows[0]) + " |")
            res.append("| " + " | ".join(["---"] * max_c) + " |")
            for r in parsed_rows[1:]:
                res.append("| " + " | ".join(r) + " |")
            return "\n" + "\n".join(res) + "\n"

        def table_to_markdown(m):
            outer_env = m.group(1)
            tab_block = m.group(2)
            # Preserve tables referencing external \input / \include files or array verbatim
            if re.search(r'\\(?:input|include)\s*\{|\\begin\{array\}', tab_block):
                return _stash_raw(m.group(0))
            parsed_tab = _parse_inner_tabular(tab_block)
            if parsed_tab is None:
                return _stash_raw(m.group(0))
            env_name, width_arg, col_spec, inner_body = parsed_tab
            raw_cap = cls._extract_cmd_1arg(tab_block, "caption")
            raw_lbl = cls._extract_cmd_1arg(tab_block, "label")
            md_tbl = _tabular_body_to_md(
                env_name, width_arg, col_spec, inner_body,
                caption=raw_cap, label=raw_lbl, starred=(outer_env == "table*"),
            )
            if md_tbl is None:
                return _stash_raw(m.group(0))
            return md_tbl

        body = re.sub(r'\\begin\{(table\*?)\}(?:\[[^\]]*\])?(.*?)\\end\{\1\}', table_to_markdown, body, flags=re.DOTALL)
        # Preserve standalone array / longtable / sidewaystable blocks verbatim (never drop!)
        body = re.sub(
            r'\\begin\{(longtable|sidewaystable)\}(?:\[[^\]]*\])?.*?\\end\{\1\}',
            lambda m: _stash_raw(m.group(0)),
            body,
            flags=re.DOTALL,
        )

        # Handle standalone tabularx/tabulary/tabular*/tabular outside \begin{table}
        def _standalone_tab_to_md(m):
            parsed_tab = _parse_inner_tabular(m.group(0))
            if parsed_tab is None:
                return _stash_raw(m.group(0))
            env_name, width_arg, col_spec, inner_body = parsed_tab
            md_tbl = _tabular_body_to_md(
                env_name, width_arg, col_spec, inner_body,
                caption=None, label=None, starred=False,
            )
            return md_tbl if md_tbl is not None else _stash_raw(m.group(0))

        body = re.sub(
            r'\\begin\{(tabularx|tabulary|tabular\*|tabular)\}.*?\\end\{\1\}',
            _standalone_tab_to_md,
            body,
            flags=re.DOTALL,
        )

        # Sections & chapters (respecting nested braces and preserving hierarchy when \chapter is present)
        if uses_chapters:
            body = cls._replace_cmd_1arg(body, ("paragraph",), lambda _, x: f"##### {x}", allow_star=True)
            body = cls._replace_cmd_1arg(body, ("subsubsection",), lambda _, x: f"#### {x}", allow_star=True)
            body = cls._replace_cmd_1arg(body, ("subsection",), lambda _, x: f"### {x}", allow_star=True)
            body = cls._replace_cmd_1arg(body, ("section",), lambda _, x: f"## {x}", allow_star=True)
            body = cls._replace_cmd_1arg(body, ("chapter",), lambda _, x: f"# {x}", allow_star=True)
        else:
            body = cls._replace_cmd_1arg(body, ("chapter", "section"), lambda _, x: f"# {x}", allow_star=True)
            body = cls._replace_cmd_1arg(body, ("subsection",), lambda _, x: f"## {x}", allow_star=True)
            body = cls._replace_cmd_1arg(body, ("subsubsection",), lambda _, x: f"### {x}", allow_star=True)
            body = cls._replace_cmd_1arg(body, ("paragraph",), lambda _, x: f"#### {x}", allow_star=True)

        # Text formatting (balanced braces; unescape \texttt{...} and protect as inline code FIRST)
        def _texttt_to_md(_, inner: str) -> str:
            unesc = cls._unescape_latex_inline_code(inner)
            return _stash_inl_code(f"`` {unesc} ``" if "`" in unesc else f"`{unesc}`")

        body = cls._replace_cmd_1arg(body, ("texttt",), _texttt_to_md)
        body = cls._replace_cmd_1arg(body, ("textbf",), lambda _, x: f"**{x}**")
        body = cls._replace_cmd_1arg(body, ("textit", "emph"), lambda _, x: f"*{x}*")
        body = cls._replace_href(body)

        # Quotes
        body = re.sub(r'\\begin\{quote\}(.*?)\\end\{quote\}', r'> \1', body, flags=re.DOTALL)

        # Lists: preserve numbered enumerate items as '1. ', '2. ', ... and itemize as '- '
        def _enum_to_md(m):
            inner = m.group(1)
            counter = [0]

            def _num_item(_im):
                counter[0] += 1
                return f"{counter[0]}. "

            return re.sub(r'\\item(?:\[[^\]]*\])?\s+', _num_item, inner)

        body = re.sub(r'\\begin\{enumerate\}(?:\[[^\]]*\])?(.*?)\\end\{enumerate\}', _enum_to_md, body, flags=re.DOTALL)
        body = re.sub(r'\\item(?:\[[^\]]*\])?\s+', r'- ', body)
        body = re.sub(r'\\begin\{(?:itemize|enumerate)\}(?:\[[^\]]*\])?\s*', '', body)
        body = re.sub(r'\\end\{(?:itemize|enumerate)\}\s*', '', body)

        # Clean bibliography commands (already captured cleanly in envelope["bib_block"],
        # preventing \printbibliography / \bibliography duplication across round-trips!)
        body = re.sub(r'\\bibliographystyle\{[^}]+\}', '', body)
        body = re.sub(r'\\bibliography\{[^}]+\}', '', body)
        body = re.sub(r'\\printbibliography(?:\[[^\]]*\])?', '', body)
        body = re.sub(r'\\addbibresource(?:\[[^\]]*\])?\{[^}]+\}', '', body)

        # Clean common LaTeX commands
        body = re.sub(r'\\date\{[^}]+\}', '', body)
        body = re.sub(r'\\clearpage|\\newpage|\\noindent', '', body)

        # Restore protected blocks in strict reverse order of extraction:
        # raw_blocks first (may contain stashed math/inline-code sentinels), then inline code, math, fenced code, and section breaks
        for i, rb in enumerate(raw_blocks):
            body = body.replace(f"\uE000MWLATEXRAW{i}\uE001", rb)
        for i, inl in enumerate(inl_code_blocks):
            body = body.replace(f"\uE000MWLATEXINL{i}\uE001", inl)
        for i, eq in enumerate(math_blocks):
            body = body.replace(f"\uE000MWLATEXMATH{i}\uE001", eq)
        for i, cb in enumerate(code_blocks):
            body = body.replace(f"\uE000MWLATEXCODE{i}\uE001", cb)
        body = body.replace("\uE000MWLATEXLANDSCAPE\uE001", "<!-- section:landscape -->")
        body = body.replace("\uE000MWLATEXPORTRAIT\uE001", "<!-- section:portrait -->")
        for i, pg_md in enumerate(latex_pagenum_tokens):
            body = body.replace(f"\uE000MWLATEXPGNUM{i}\uE001", pg_md)

        # Normalize extra blank lines
        body = re.sub(r'\n{3,}', '\n\n', body).strip()

        return {
            "title": title,
            "author": author,
            "content": body,
            "envelope": envelope,
        }

    @classmethod
    def _read_zip_member_streaming(
        cls,
        zf: zipfile.ZipFile,
        info: zipfile.ZipInfo,
        max_member_bytes: int,
        remaining_total_bytes: int,
        *,
        keep_bytes: bool = True,
    ) -> Tuple[bytes, int]:
        """
        Stream-decompresses a ZIP member in 64 KiB chunks enforcing hard per-member and
        aggregate decompressed byte caps so spoofed ZIP file_size headers cannot cause zip-bomb OOM.
        """
        if info.file_size > max_member_bytes:
            raise ValueError(f"Archive member exceeds size limit: {info.filename}")
        if info.file_size > remaining_total_bytes:
            raise ValueError("Archive uncompressed size exceeds safety limit.")
        chunks: List[bytes] = []
        read_total = 0
        limit = min(max_member_bytes, remaining_total_bytes)
        with zf.open(info, "r") as stream:
            while True:
                to_read = min(65536, max(1, (limit - read_total) + 1))
                buf = stream.read(to_read)
                if not buf:
                    break
                read_total += len(buf)
                if read_total > max_member_bytes:
                    raise ValueError(f"Archive member exceeded streaming size limit: {info.filename}")
                if read_total > remaining_total_bytes:
                    raise ValueError("Archive streaming uncompressed size exceeds safety limit.")
                if keep_bytes:
                    chunks.append(buf)
        return (b"".join(chunks) if keep_bytes else b""), read_total

    @staticmethod
    def _normalize_zip_member_path(raw_name: str) -> str:
        """Normalizes a ZIP member path using POSIX rules and rejects Zip-Slip traversal or absolute paths."""
        cleaned = raw_name.replace("\\", "/")
        if cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
            raise ValueError(f"Unsafe absolute archive path: {raw_name!r}")
        parts = [p for p in cleaned.split("/") if p not in ("", ".")]
        if any(p == ".." for p in parts):
            raise ValueError(f"Unsafe Zip-Slip path traversal in archive: {raw_name!r}")
        return "/".join(parts)

    @classmethod
    def import_overleaf_package(cls, zip_path: str, ref_manager=None) -> Dict[str, Any]:
        """
        Imports an Overleaf project archive (.zip).
        Enforces streaming zip-bomb byte caps and Zip-Slip containment, resolves
        \\input{...} / \\include{...} relative to the .tex project root (including
        subdirectories), parses the manuscript, and loads companion .bib references.
        """
        if not os.path.isfile(zip_path):
            raise FileNotFoundError(f"Project zip not found: {zip_path}")

        tex_files: Dict[str, str] = {}
        bib_files: Dict[str, str] = {}

        # Enforce member-count, symlink, Zip-Slip, and streaming byte-cap decompression ceilings
        total_bytes = 0
        with zipfile.ZipFile(zip_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > cls.MAX_ZIP_MEMBERS:
                raise ValueError(f"Archive contains too many entries ({len(infos)} > {cls.MAX_ZIP_MEMBERS}).")
            for info in infos:
                raw_name = info.filename
                if raw_name.startswith("__MACOSX") or raw_name.endswith("/"):
                    continue
                # Reject POSIX symlink entries inside ZIP archives
                unix_mode = (info.external_attr >> 16) & 0o170000
                if unix_mode == 0o120000:
                    raise ValueError(f"Symlink member forbidden in Overleaf archive: {raw_name!r}")
                norm_name = cls._normalize_zip_member_path(raw_name)
                if not norm_name:
                    continue

                lower = norm_name.lower()
                need_content = lower.endswith(".tex") or lower.endswith(".bib")
                remaining = cls.MAX_ZIP_TOTAL_BYTES - total_bytes
                raw_bytes, actual_len = cls._read_zip_member_streaming(
                    zf,
                    info,
                    cls.MAX_ZIP_MEMBER_BYTES,
                    remaining,
                    keep_bytes=need_content,
                )
                total_bytes += actual_len

                if lower.endswith(".tex"):
                    tex_files[norm_name] = raw_bytes.decode("utf-8", errors="replace")
                elif lower.endswith(".bib"):
                    bib_files[norm_name] = raw_bytes.decode("utf-8", errors="replace")

        if not tex_files:
            raise ValueError("No .tex files found inside Overleaf zip archive.")

        # Determine main .tex file (ignore .texmf internals; prefer root or subdir main.tex with \begin{document})
        user_tex_files = {
            k: v for k, v in tex_files.items() if not k.startswith(".texmf/") and "/.texmf/" not in k
        } or tex_files
        chosen_tex = None
        if "main.tex" in user_tex_files:
            chosen_tex = "main.tex"
        else:
            for name, content in user_tex_files.items():
                if posixpath.basename(name).lower() == "main.tex" and r"\begin{document}" in content:
                    chosen_tex = name
                    break
            if not chosen_tex:
                for name, content in user_tex_files.items():
                    if r"\begin{document}" in content:
                        chosen_tex = name
                        break
            if not chosen_tex:
                chosen_tex = next(iter(user_tex_files.keys()))

        project_root = posixpath.dirname(chosen_tex)

        def _resolve_contained(base_dir: str, rel_raw: str) -> Optional[str]:
            rel = rel_raw.strip().replace("\\", "/")
            if not rel or rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
                return None
            joined = posixpath.join(base_dir, rel) if base_dir else rel
            normalized = posixpath.normpath(joined)
            if normalized in (".", "..") or normalized.startswith("../") or normalized.startswith("/"):
                return None
            # Enforce strict containment inside project_root when main.tex lives in a subdirectory
            if project_root and not (normalized == project_root or normalized.startswith(project_root + "/")):
                return None
            return normalized

        def _is_traversal_attempt(rel_raw: str) -> bool:
            rel = rel_raw.strip().replace("\\", "/")
            if not rel:
                return False
            if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
                return True
            if _resolve_contained(project_root, rel) is None:
                return True
            return False

        # Recursively expand \input{...} and \include{...} relative to project_root (and current file dir)
        # with Zip-Slip containment and cycle protection (depth <= 10 + ancestor set)
        def _expand_zip_inputs(
            tex_str: str,
            current_file: str,
            depth: int = 0,
            ancestors: FrozenSet[str] = frozenset(),
        ) -> str:
            if depth > 10:
                return tex_str
            cur_dir = posixpath.dirname(current_file)
            out_lines: List[str] = []
            for ln in tex_str.splitlines(keepends=True):
                # Do not expand commented-out \input / \include directives
                if ln.lstrip().startswith("%"):
                    out_lines.append(ln)
                    continue

                def _sub(match):
                    rel = match.group(2).strip()
                    if _is_traversal_attempt(rel):
                        return ""
                    # Standard TeX resolves relative to project root first, then current file directory
                    search_bases = [project_root] if cur_dir == project_root else [project_root, cur_dir]
                    for base in search_bases:
                        for cand_rel in (rel, f"{rel}.tex"):
                            resolved = _resolve_contained(base, cand_rel)
                            if resolved and resolved in user_tex_files:
                                if resolved in ancestors:
                                    return ""
                                return (
                                    "\n"
                                    + _expand_zip_inputs(
                                        user_tex_files[resolved],
                                        resolved,
                                        depth + 1,
                                        ancestors | {resolved},
                                    )
                                    + "\n"
                                )
                    # Preserve non-traversal unresolved \input{...} instead of silently deleting it
                    return match.group(0)

                out_lines.append(re.sub(r"\\(input|include)\s*\{([^}]+)\}", _sub, ln))
            return "".join(out_lines)

        expanded_tex = _expand_zip_inputs(
            user_tex_files[chosen_tex],
            chosen_tex,
            depth=0,
            ancestors=frozenset({chosen_tex}),
        )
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
            except Exception as exc:
                log_suppressed(_logger, f"Quarto export failed for {output_path}", exc)
                return False
