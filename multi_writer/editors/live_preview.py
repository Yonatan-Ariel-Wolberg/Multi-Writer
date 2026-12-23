"""
Multi-Writer — Offline Markdown, LaTeX Math & Mermaid Live Preview
======================================================================
Module:       multi_writer.editors.live_preview
Layer:        Editors
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (os, re, html); optional markdown; multi_writer.core.security; latex_math

Purpose:
    Renders Markdown manuscripts with embedded LaTeX equations, `[@citekey]`
    citation badges, and Mermaid diagrams into self-contained, zero-network
    HTML suitable for Qt `QWebEngineView` or `QTextBrowser` preview panes.

Key Invariants & Design Notes:
    - Protects Mermaid, fenced code, and math blocks with plain alphanumeric
      sentinel tokens BEFORE running `HTMLSanitizer.sanitize`, closing XSS
      vectors inside math/diagram payloads without corrupting equations.
    - Inlines the local `multi_writer/ui/assets/mermaid.min.js` script directly
      into the HTML document so previews remain 100% air-gap offline.
"""

import os
import re
import html
from typing import Optional, Dict

from ..core.logging_utils import get_logger, log_suppressed
from ..export.mermaid_renderer import MermaidRenderer

_logger = get_logger("editors.live_preview")


class PreviewRenderer:
    """Renders Markdown + LaTeX Math + Citations + Mermaid into self-contained HTML."""

    @classmethod
    def render(cls, markdown_text: str, title: str = "Preview",
               references: Optional[Dict[str, str]] = None,
               dark_mode: Optional[bool] = None,
               theme_mode: Optional[str] = None) -> str:
        md = (markdown_text or "").replace("\r\n", "\n")

        # Determine active palette for server-side offline Mermaid SVG rendering
        if str(theme_mode or "").strip().lower() == "sepia":
            mermaid_theme = "sepia"
        elif dark_mode is True:
            mermaid_theme = "dark"
        else:
            mermaid_theme = "light"

        # 1. Protect & extract Mermaid diagrams first: ```mermaid ... ```
        mermaid_blocks = []
        def save_mermaid(match):
            idx = len(mermaid_blocks)
            mermaid_blocks.append(match.group(1).strip())
            return f"\n\nMWPLACEHOLDERMERMAID{idx}TOKEN\n\n"
        md = re.sub(r'```mermaid[ \t]*\n(.*?)\n[ \t]*```', save_mermaid, md, flags=re.DOTALL)

        # 2. Protect non-mermaid fenced code blocks before math & section-break extraction
        code_blocks = []
        def save_code_block(match):
            idx = len(code_blocks)
            lang = match.group(1).strip()
            code_body = match.group(2)
            code_blocks.append((lang, code_body))
            return f"\n\nMWPLACEHOLDERCODE{idx}TOKEN\n\n"
        md = re.sub(r'```([^\n]*)\n(.*?)\n```', save_code_block, md, flags=re.DOTALL)

        # 2b. Protect mid-document Portrait <-> Landscape section break markers before HTMLSanitizer
        section_breaks = []
        def save_section_break(match):
            idx = len(section_breaks)
            section_breaks.append(match.group(1).strip().lower())
            return f"\n\nMWPLACEHOLDERSECBREAK{idx}TOKEN\n\n"
        md = re.sub(
            r'<!--\s*section\s*:\s*(landscape|portrait)\s*-->',
            save_section_break,
            md,
            flags=re.IGNORECASE,
        )

        # 3. Protect & extract LaTeX math (environments, display math, inline math)
        from .latex_math import LaTeXMathRenderer
        md, math_entries = LaTeXMathRenderer.extract_math_blocks(md)

        # Replace HTML comment markers with plain alphanumeric tokens so strict HTMLSanitizer never strips them
        for i, entry in enumerate(math_entries):
            if entry["is_display"]:
                md = md.replace(f"<!--MW_MATH_BLOCK_{i}-->", f"MWPLACEHOLDERMATHBLOCK{i}TOKEN")
            else:
                md = md.replace(f"<!--MW_MATH_INLINE_{i}-->", f"MWPLACEHOLDERMATHINLINE{i}TOKEN")

        # 4. Convert Markdown to HTML and sanitize
        html_body = cls._markdown_to_html(md)
        from ..core.security import HTMLSanitizer
        html_body = HTMLSanitizer.sanitize(html_body)

        # 5. Restore fenced code blocks (strictly HTML-escaped)
        for i, (lang, code_body) in enumerate(code_blocks):
            clean_lang = re.sub(r'[^a-zA-Z0-9_\-+]', '', lang)
            cls_attr = f' class="language-{clean_lang}"' if clean_lang else ''
            tag = f'<pre><code{cls_attr}>{html.escape(code_body)}</code></pre>'
            tok = f"MWPLACEHOLDERCODE{i}TOKEN"
            html_body = html_body.replace(f"<p>{tok}</p>", tag)
            html_body = html_body.replace(tok, tag)

        # 6. Restore Mermaid pre-rendered server-side into true inline vector <svg>
        #    (inert <template> preserves escaped source compatibility with mermaid.min.js)
        for i, code in enumerate(mermaid_blocks):
            clean_code = html.escape(code)
            try:
                svg_markup = MermaidRenderer.render_svg(code, theme=mermaid_theme)
                tag = (
                    '<div class="mermaid-container">'
                    f'<div class="mermaid-rendered">{svg_markup}</div>'
                    f'<template class="mermaid-source" hidden="hidden"><pre class="mermaid">{clean_code}</pre></template>'
                    '</div>'
                )
            except Exception as exc:
                log_suppressed(_logger, "Server-side Mermaid SVG rendering failed; falling back to JS stub", exc)
                tag = f'<div class="mermaid-container"><pre class="mermaid">{clean_code}</pre></div>'
            tok = f"MWPLACEHOLDERMERMAID{i}TOKEN"
            html_body = html_body.replace(f"<p>{tok}</p>", tag)
            html_body = html_body.replace(tok, tag)

        # 6b. Restore Portrait <-> Landscape section break visual divider badges
        for i, orientation in enumerate(section_breaks):
            if orientation == "landscape":
                label = "── Section Break: Landscape Page ──"
                cls_mod = "section-break-landscape"
            else:
                label = "── Section Break: Portrait Page ──"
                cls_mod = "section-break-portrait"
            tag = (
                f'<div class="section-break-badge {cls_mod}" '
                f'data-section-orientation="{html.escape(orientation, quote=True)}">'
                f'{html.escape(label)}</div>'
            )
            tok = f"MWPLACEHOLDERSECBREAK{i}TOKEN"
            html_body = html_body.replace(f"<p>{tok}</p>", tag)
            html_body = html_body.replace(tok, tag)

        # 7. Restore LaTeX Math (LaTeXMathRenderer HTML-escapes all untrusted TeX text before emitting HTML)
        for i, entry in enumerate(math_entries):
            rendered_tag = LaTeXMathRenderer.render_to_html(entry)
            tok = f"MWPLACEHOLDERMATHBLOCK{i}TOKEN" if entry["is_display"] else f"MWPLACEHOLDERMATHINLINE{i}TOKEN"
            if entry["is_display"]:
                html_body = html_body.replace(f"<p>{tok}</p>", rendered_tag)
            html_body = html_body.replace(tok, rendered_tag)

        # 8. Render citations: [@citekey] outside <svg>/<template>/<pre>/<code> blocks
        def cite_replace(match):
            key = match.group(1)
            ref_info = references.get(key, "") if references else ""
            title_attr = f' title="{html.escape(ref_info, quote=True)}"' if ref_info else ""
            return f'<span class="citation-badge"{title_attr}>[@{html.escape(key)}]</span>'

        # Split on <svg>/<template>/<pre>/<code> spans so diagram text and code snippets are never altered
        segments = re.split(
            r'(<svg\b[^>]*>.*?</svg>|<template\b[^>]*>.*?</template>|<pre\b[^>]*>.*?</pre>|<code\b[^>]*>.*?</code>)',
            html_body,
            flags=re.DOTALL | re.IGNORECASE,
        )
        for idx in range(0, len(segments), 2):
            segments[idx] = re.sub(r'\[@([a-zA-Z0-9_\-:]+)\]', cite_replace, segments[idx])
        html_body = "".join(segments)

        return cls._wrap_html(html_body, title, dark_mode=dark_mode, theme_mode=theme_mode)

    @classmethod
    def render_html(cls, markdown_text: str, title: str = "Preview",
                    references: Optional[Dict[str, str]] = None,
                    dark_mode: Optional[bool] = None,
                    theme_mode: Optional[str] = None, **kwargs) -> str:
        """Alias for render() supporting explicit render_html calls."""
        return cls.render(
            markdown_text=markdown_text,
            title=title,
            references=references,
            dark_mode=dark_mode,
            theme_mode=theme_mode,
        )


    @classmethod
    def _markdown_to_html(cls, text: str) -> str:
        # Check if markdown package is available
        try:
            import markdown
            return markdown.markdown(text, extensions=['tables', 'fenced_code', 'toc'])
        except Exception as exc:
            log_suppressed(_logger, "Optional python-markdown unavailable; using pure-Python fallback", exc)

        # Robust pure-Python fallback markdown converter
        lines = text.split("\n")
        out = []
        in_code = False
        in_list = False
        in_table = False
        table_has_header = False

        def close_table():
            nonlocal in_table, table_has_header
            if in_table:
                out.append("</tbody></table>")
                in_table = False
                table_has_header = False

        for line in lines:
            if line.startswith("```"):
                close_table()
                if in_code:
                    out.append("</code></pre>")
                    in_code = False
                else:
                    lang = re.sub(r'[^a-zA-Z0-9_\-+]', '', line[3:].strip())
                    cls_attr = f' class="language-{lang}"' if lang else ''
                    out.append(f'<pre><code{cls_attr}>')
                    in_code = True
                continue

            if in_code:
                out.append(html.escape(line))
                continue

            stripped = line.strip()
            if not stripped:
                close_table()
                if in_list:
                    out.append("</ul>")
                    in_list = False
                continue

            if stripped.startswith("|") and stripped.endswith("|"):
                if in_list:
                    out.append("</ul>")
                    in_list = False
                cells = [c.strip() for c in stripped[1:-1].split("|")]
                if all(re.match(r'^:?-+:?$', c) for c in cells):
                    continue
                if not in_table:
                    in_table = True
                    table_has_header = True
                    row_html = "".join(f"<th>{cls._format_inline(c)}</th>" for c in cells)
                    out.append(f"<table><thead><tr>{row_html}</tr></thead><tbody>")
                else:
                    row_html = "".join(f"<td>{cls._format_inline(c)}</td>" for c in cells)
                    out.append(f"<tr>{row_html}</tr>")
                continue
            else:
                close_table()

            if stripped.startswith("- ") or stripped.startswith("* "):
                if not in_list:
                    out.append("<ul>")
                    in_list = True
                item = cls._format_inline(stripped[2:])
                out.append(f"<li>{item}</li>")
                continue
            elif in_list:
                out.append("</ul>")
                in_list = False

            if stripped.startswith("### "):
                out.append(f"<h3>{cls._format_inline(stripped[4:])}</h3>")
            elif stripped.startswith("## "):
                out.append(f"<h2>{cls._format_inline(stripped[3:])}</h2>")
            elif stripped.startswith("# "):
                out.append(f"<h1>{cls._format_inline(stripped[2:])}</h1>")
            elif stripped.startswith("> "):
                out.append(f"<blockquote>{cls._format_inline(stripped[2:])}</blockquote>")
            else:
                out.append(f"<p>{cls._format_inline(stripped)}</p>")

        close_table()
        if in_list:
            out.append("</ul>")
        if in_code:
            out.append("</code></pre>")

        return "\n".join(out)

    @staticmethod
    def _format_inline(text: str) -> str:
        t = html.escape(text)
        # Bold
        t = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', t)
        # Italic
        t = re.sub(r'\*(.+?)\*', r'<em>\1</em>', t)
        # Strikethrough
        t = re.sub(r'~~(.+?)~~', r'<del>\1</del>', t)
        # Inline code
        t = re.sub(r'`([^`]+)`', r'<code>\1</code>', t)
        # Images before links
        t = re.sub(r'!\[([^\]]*)\]\(([^)]+)\)', r'<img src="\2" alt="\1" />', t)
        # Links
        t = re.sub(r'(?<!\!)\[([^\]]+)\]\(([^)]+)\)', r'<a href="\2">\1</a>', t)
        return t

    @classmethod
    def _wrap_html(cls, body: str, title: str, dark_mode: Optional[bool] = None,
                   theme_mode: Optional[str] = None) -> str:
        mermaid_script = ""
        assets_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "ui", "assets")
        mermaid_path = os.path.join(assets_dir, "mermaid.min.js")
        if os.path.isfile(mermaid_path):
            try:
                with open(mermaid_path, "r", encoding="utf-8") as f:
                    mermaid_script = f"<script>\n{f.read()}\n</script>"
            except Exception as exc:
                log_suppressed(_logger, f"Could not read bundled offline mermaid.min.js at {mermaid_path}", exc)

        if str(theme_mode or "").strip().lower() == "sepia":
            bg_color = "#faf4e6"
            text_color = "#2f251b"
            link_color = "#994c24"
            code_bg = "#efe6d4"
            border_color = "#d4c6ab"
            quote_border = "#994c24"
            citation_bg = "#eddcc7"
            citation_border = "#c9a882"
            root_css = f"""        :root {{
            color-scheme: light;
            --bg-color: {bg_color};
            --text-color: {text_color};
            --link-color: {link_color};
            --code-bg: {code_bg};
            --border-color: {border_color};
            --quote-border: {quote_border};
            --citation-bg: {citation_bg};
            --citation-border: {citation_border};
        }}"""
        elif dark_mode is True:
            bg_color = "#0f172a"
            text_color = "#e2e8f0"
            link_color = "#6ca0f4"
            code_bg = "#1e293b"
            border_color = "#334155"
            quote_border = "#4e88e8"
            citation_bg = "#1e2e49"
            citation_border = "#3b73d1"
            root_css = f"""        :root {{
            color-scheme: dark;
            --bg-color: {bg_color};
            --text-color: {text_color};
            --link-color: {link_color};
            --code-bg: {code_bg};
            --border-color: {border_color};
            --quote-border: {quote_border};
            --citation-bg: {citation_bg};
            --citation-border: {citation_border};
        }}"""
        elif dark_mode is False:
            bg_color = "#ffffff"
            text_color = "#1e293b"
            link_color = "#2b64a8"
            code_bg = "#f5f4f0"
            border_color = "#dad6cc"
            quote_border = "#2b64a8"
            citation_bg = "#e3edf8"
            citation_border = "#bdd4ef"
            root_css = f"""        :root {{
            color-scheme: light;
            --bg-color: {bg_color};
            --text-color: {text_color};
            --link-color: {link_color};
            --code-bg: {code_bg};
            --border-color: {border_color};
            --quote-border: {quote_border};
            --citation-bg: {citation_bg};
            --citation-border: {citation_border};
        }}"""
        else:
            bg_color = "#ffffff"
            text_color = "#1e293b"
            link_color = "#2b64a8"
            code_bg = "#f5f4f0"
            border_color = "#dad6cc"
            quote_border = "#2b64a8"
            citation_bg = "#e3edf8"
            citation_border = "#bdd4ef"
            root_css = """        :root {
            --bg-color: #ffffff;
            --text-color: #1e293b;
            --link-color: #2b64a8;
            --code-bg: #f5f4f0;
            --border-color: #dad6cc;
            --quote-border: #2b64a8;
            --citation-bg: #e3edf8;
            --citation-border: #bdd4ef;
        }
        @media (prefers-color-scheme: dark) {
            :root {
                --bg-color: #0f172a;
                --text-color: #e2e8f0;
                --link-color: #6ca0f4;
                --code-bg: #1e293b;
                --border-color: #334155;
                --quote-border: #4e88e8;
                --citation-bg: #1e2e49;
                --citation-border: #3b73d1;
            }
        }"""

        return f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>{html.escape(title)}</title>
    <!-- 100% Offline Pure Math Typography & Vector Mermaid (No external network calls) -->
    <style>
{root_css}
        html {{
            background-color: {bg_color};
            background-color: var(--bg-color);
        }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Inter", Roboto, "Helvetica Neue", Arial, sans-serif;
            font-size: 16px;
            line-height: 1.75;
            color: {text_color};
            color: var(--text-color);
            background-color: {bg_color};
            background-color: var(--bg-color);
            padding: 32px 44px;
            max-width: 740px;
            margin: 0 auto;
            -webkit-font-smoothing: antialiased;
        }}
        a {{
            color: {link_color};
            color: var(--link-color);
        }}
        h1, h2, h3, h4 {{
            font-family: Georgia, Cambria, "Times New Roman", serif;
            color: {text_color};
            color: var(--text-color);
            margin-top: 1.5em;
            margin-bottom: 0.6em;
            line-height: 1.25;
        }}
        h1 {{ font-size: 2.2em; border-bottom: 2px solid {border_color}; border-bottom: 2px solid var(--border-color); padding-bottom: 0.3em; }}
        h2 {{ font-size: 1.6em; border-bottom: 1px solid {border_color}; border-bottom: 1px solid var(--border-color); padding-bottom: 0.2em; }}
        h3 {{ font-size: 1.25em; }}
        p {{ margin-bottom: 1.2em; }}
        blockquote {{
            border-left: 4px solid {quote_border};
            border-left: 4px solid var(--quote-border);
            margin: 1.2em 0;
            padding: 0.6em 1.2em;
            background-color: {code_bg};
            background-color: var(--code-bg);
            border-radius: 0 4px 4px 0;
            font-style: italic;
        }}
        pre {{
            background-color: {code_bg};
            background-color: var(--code-bg);
            color: {text_color};
            color: var(--text-color);
            border: 1px solid {border_color};
            border: 1px solid var(--border-color);
            padding: 14px;
            border-radius: 6px;
            overflow-x: auto;
            font-family: "JetBrains Mono", Consolas, "Courier New", monospace;
            font-size: 14px;
        }}
        code {{
            background-color: {code_bg};
            background-color: var(--code-bg);
            color: {text_color};
            color: var(--text-color);
            padding: 2px 6px;
            border-radius: 4px;
            font-family: "JetBrains Mono", Consolas, monospace;
            font-size: 0.9em;
        }}
        table {{
            border-collapse: collapse;
            width: 100%;
            margin: 1.5em 0;
        }}
        th, td {{
            border: 1px solid {border_color};
            border: 1px solid var(--border-color);
            padding: 8px 14px;
            text-align: left;
        }}
        th {{
            background-color: {code_bg};
            background-color: var(--code-bg);
            font-weight: 600;
        }}
        .citation-badge {{
            display: inline-block;
            background-color: {citation_bg};
            background-color: var(--citation-bg);
            border: 1px solid {citation_border};
            border: 1px solid var(--citation-border);
            color: {link_color};
            color: var(--link-color);
            border-radius: 4px;
            padding: 1px 6px;
            font-size: 0.88em;
            font-weight: 500;
            cursor: pointer;
            margin: 0 2px;
        }}
        .katex-display-math {{
            text-align: center;
            margin: 1.4em 0;
            padding: 10px;
            overflow-x: auto;
            font-size: 1.15em;
        }}
        .mermaid-container {{
            text-align: center;
            margin: 1.5em 0;
            background: {code_bg};
            background: var(--code-bg);
            border: 1px dashed {border_color};
            border: 1px dashed var(--border-color);
            border-radius: 6px;
            padding: 16px;
            overflow-x: auto;
        }}
        .mermaid-rendered svg {{
            max-width: 100%;
            height: auto;
            display: block;
            margin: 0 auto;
        }}
        .mermaid-source, template.mermaid-source {{
            display: none !important;
        }}
        .section-break-badge {{
            text-align: center;
            margin: 1.6em 0;
            padding: 6px 14px;
            font-size: 0.82em;
            font-weight: 600;
            letter-spacing: 0.06em;
            color: {link_color};
            color: var(--link-color);
            background-color: {code_bg};
            background-color: var(--code-bg);
            border: 1px dashed {border_color};
            border: 1px dashed var(--border-color);
            border-radius: 999px;
        }}
        hr {{
            border: none;
            border-top: 1px solid {border_color};
            border-top: 1px solid var(--border-color);
            margin: 2em 0;
        }}
    </style>
    {mermaid_script}
</head>
<body>
{body}
</body>
</html>"""
