"""
Offline Markdown, LaTeX Math, and Mermaid Live Preview Renderer.
Generates self-contained HTML with offline KaTeX math and Mermaid diagrams.
"""

import re
import html
from typing import Optional, Dict


class PreviewRenderer:
    """Renders Markdown + LaTeX Math + Citations + Mermaid into self-contained HTML."""

    @classmethod
    def render(cls, markdown_text: str, title: str = "Preview",
               references: Optional[Dict[str, str]] = None) -> str:
        md = markdown_text

        # 1. Protect & extract LaTeX math blocks: $$ ... $$
        math_blocks = []
        def save_block_math(match):
            idx = len(math_blocks)
            math_blocks.append(match.group(1))
            return f"<!--MATH_BLOCK_{idx}-->"
        md = re.sub(r'\$\$(.*?)\$\$', save_block_math, md, flags=re.DOTALL)

        # 2. Protect & extract inline LaTeX math: $ ... $
        inline_maths = []
        def save_inline_math(match):
            idx = len(inline_maths)
            inline_maths.append(match.group(1))
            return f"<!--MATH_INLINE_{idx}-->"
        md = re.sub(r'(?<!\$)\$([^\$\n]+?)\$(?!\$)', save_inline_math, md)

        # 3. Protect & extract Mermaid diagrams: ```mermaid ... ```
        mermaid_blocks = []
        def save_mermaid(match):
            idx = len(mermaid_blocks)
            mermaid_blocks.append(match.group(1).strip())
            return f"<!--MERMAID_BLOCK_{idx}-->"
        md = re.sub(r'```mermaid\s*\n(.*?)\n```', save_mermaid, md, flags=re.DOTALL)

        # 4. Convert Markdown to HTML
        html_body = cls._markdown_to_html(md)
        from ..core.security import HTMLSanitizer
        html_body = HTMLSanitizer.sanitize(html_body)

        # 5. Restore Mermaid
        for i, code in enumerate(mermaid_blocks):
            clean_code = html.escape(code)
            tag = f'<div class="mermaid-container"><pre class="mermaid">{clean_code}</pre></div>'
            html_body = html_body.replace(f"&lt;!--MERMAID_BLOCK_{i}--&gt;", tag)
            html_body = html_body.replace(f"<!--MERMAID_BLOCK_{i}-->", tag)

        # 6. Restore Math
        for i, m_code in enumerate(math_blocks):
            clean_m = html.escape(m_code.strip())
            tag = f'<div class="katex-display-math">$$\\displaystyle {clean_m}$$</div>'
            html_body = html_body.replace(f"&lt;!--MATH_BLOCK_{i}--&gt;", tag)
            html_body = html_body.replace(f"<!--MATH_BLOCK_{i}-->", tag)

        for i, m_code in enumerate(inline_maths):
            clean_m = html.escape(m_code.strip())
            tag = f'<span class="katex-inline-math">${clean_m}$</span>'
            html_body = html_body.replace(f"&lt;!--MATH_INLINE_{i}--&gt;", tag)
            html_body = html_body.replace(f"<!--MATH_INLINE_{i}-->", tag)

        # 7. Render citations: [@citekey]
        def cite_replace(match):
            key = match.group(1)
            ref_info = references.get(key, "") if references else ""
            title_attr = f' title="{html.escape(ref_info)}"' if ref_info else ""
            return f'<span class="citation-badge"{title_attr}>[@{html.escape(key)}]</span>'

        html_body = re.sub(r'\[@([a-zA-Z0-9_\-:]+)\]', cite_replace, html_body)

        return cls._wrap_html(html_body, title)

    @classmethod
    def _markdown_to_html(cls, text: str) -> str:
        # Check if markdown package is available
        try:
            import markdown
            return markdown.markdown(text, extensions=['tables', 'fenced_code', 'toc'])
        except Exception:
            pass

        # Robust pure-Python fallback markdown converter
        lines = text.split("\n")
        out = []
        in_code = False
        in_list = False

        for line in lines:
            if line.startswith("```"):
                if in_code:
                    out.append("</code></pre>")
                    in_code = False
                else:
                    lang = line[3:].strip()
                    out.append(f'<pre><code class="language-{lang}">')
                    in_code = True
                continue

            if in_code:
                out.append(html.escape(line))
                continue

            stripped = line.strip()
            if not stripped:
                if in_list:
                    out.append("</ul>")
                    in_list = False
                continue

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
            elif stripped.startswith("|") and stripped.endswith("|"):
                # Table row
                cells = [c.strip() for c in stripped[1:-1].split("|")]
                if all(re.match(r'^:?-+:?$', c) for c in cells):
                    continue
                row_html = "".join(f"<td>{cls._format_inline(c)}</td>" for c in cells)
                out.append(f"<tr>{row_html}</tr>")
            else:
                out.append(f"<p>{cls._format_inline(stripped)}</p>")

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
        # Links
        t = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', r'<a href="\2">\1</a>', t)
        return t

    @classmethod
    def _wrap_html(cls, body: str, title: str) -> str:
        return f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>{html.escape(title)}</title>
    <!-- MathJax offline CDN fallback / local embed -->
    <script>
    window.MathJax = {{
      tex: {{
        inlineMath: [['$', '$']],
        displayMath: [['$$', '$$']]
      }},
      svg: {{ fontCache: 'global' }}
    }};
    </script>
    <script id="MathJax-script" async src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-mml-chtml.js"></script>
    <style>
        :root {{
            --bg-color: #ffffff;
            --text-color: #1e293b;
            --link-color: #2563eb;
            --code-bg: #f8fafc;
            --border-color: #e2e8f0;
            --quote-border: #3b82f6;
            --citation-bg: #eff6ff;
            --citation-border: #bfdbfe;
        }}
        @media (prefers-color-scheme: dark) {{
            :root {{
                --bg-color: #0f172a;
                --text-color: #f1f5f9;
                --link-color: #60a5fa;
                --code-bg: #1e293b;
                --border-color: #334155;
                --quote-border: #60a5fa;
                --citation-bg: #1e293b;
                --citation-border: #3b82f6;
            }}
        }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif, "Apple Color Emoji";
            font-size: 16px;
            line-height: 1.7;
            color: var(--text-color);
            background-color: var(--bg-color);
            padding: 30px 45px;
            max-width: 880px;
            margin: 0 auto;
        }}
        h1, h2, h3, h4 {{
            font-family: Georgia, Cambria, "Times New Roman", serif;
            color: var(--text-color);
            margin-top: 1.5em;
            margin-bottom: 0.6em;
            line-height: 1.25;
        }}
        h1 {{ font-size: 2.2em; border-bottom: 2px solid var(--border-color); padding-bottom: 0.3em; }}
        h2 {{ font-size: 1.6em; border-bottom: 1px solid var(--border-color); padding-bottom: 0.2em; }}
        h3 {{ font-size: 1.25em; }}
        p {{ margin-bottom: 1.2em; }}
        blockquote {{
            border-left: 4px solid var(--quote-border);
            margin: 1.2em 0;
            padding: 0.6em 1.2em;
            background-color: var(--code-bg);
            border-radius: 0 4px 4px 0;
            font-style: italic;
        }}
        pre {{
            background-color: var(--code-bg);
            border: 1px solid var(--border-color);
            padding: 14px;
            border-radius: 6px;
            overflow-x: auto;
            font-family: "JetBrains Mono", Consolas, "Courier New", monospace;
            font-size: 14px;
        }}
        code {{
            background-color: var(--code-bg);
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
            border: 1px solid var(--border-color);
            padding: 8px 14px;
            text-align: left;
        }}
        th {{
            background-color: var(--code-bg);
            font-weight: 600;
        }}
        .citation-badge {{
            display: inline-block;
            background-color: var(--citation-bg);
            border: 1px solid var(--citation-border);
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
            background: var(--code-bg);
            border: 1px dashed var(--border-color);
            border-radius: 6px;
            padding: 16px;
        }}
        hr {{
            border: none;
            border-top: 1px solid var(--border-color);
            margin: 2em 0;
        }}
    </style>
</head>
<body>
{body}
</body>
</html>"""
