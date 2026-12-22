r"""
Multi-Writer — Pure-Python Offline LaTeX Math HTML Renderer
======================================================================
Module:       multi_writer.editors.latex_math
Layer:        Editors
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (re, html, typing)

Purpose:
    Extracts LaTeX display/inline math environments (`equation`, `align`,
    `cases`, matrices, `$$...$$`, `\[...\]`, `$...$`, `\(...\)`) and renders
    them into styled HTML fragments plus syntax diagnostics without external JS.

Key Invariants & Design Notes:
    - HTML-escapes all untrusted TeX input UP FRONT inside `_convert_tex_math`
      (tracking `_already_escaped` across recursive calls) so malicious HTML
      tags inside `$...$` or `$$...$$` cannot inject XSS into preview panes.
    - Assigns deterministic sequential equation numbers `(1)`, `(2)`, ... across
      numbered `\begin{equation}` environments in document order.
"""

import re
import html
from typing import Tuple, List, Dict, Optional, Any


class LaTeXMathRenderer:
    """
    Pure-Python LaTeX math to HTML converter.
    Works 100% offline without requiring Node.js, MathJax CDN, or external binaries.
    Renders cleanly in Qt QTextBrowser (rich text) and modern web browsers.
    """

    GREEK_LETTERS = {
        r'\alpha': '&alpha;', r'\beta': '&beta;', r'\gamma': '&gamma;', r'\delta': '&delta;',
        r'\epsilon': '&epsilon;', r'\varepsilon': '&epsilon;', r'\zeta': '&zeta;', r'\eta': '&eta;',
        r'\theta': '&theta;', r'\vartheta': '&theta;', r'\iota': '&iota;', r'\kappa': '&kappa;',
        r'\lambda': '&lambda;', r'\mu': '&mu;', r'\nu': '&nu;', r'\xi': '&xi;',
        r'\pi': '&pi;', r'\varpi': '&pi;', r'\rho': '&rho;', r'\varrho': '&rho;',
        r'\sigma': '&sigma;', r'\varsigma': '&sigma;', r'\tau': '&tau;', r'\upsilon': '&upsilon;',
        r'\phi': '&phi;', r'\varphi': '&phi;', r'\chi': '&chi;', r'\psi': '&psi;',
        r'\omega': '&omega;',
        r'\Gamma': '&Gamma;', r'\Delta': '&Delta;', r'\Theta': '&Theta;', r'\Lambda': '&Lambda;',
        r'\Xi': '&Xi;', r'\Pi': '&Pi;', r'\Sigma': '&Sigma;', r'\Upsilon': '&Upsilon;',
        r'\Phi': '&Phi;', r'\Psi': '&Psi;', r'\Omega': '&Omega;'
    }

    MATH_SYMBOLS = {
        r'\pm': '&plusmn;', r'\mp': '&#8723;', r'\times': '&times;', r'\div': '&divide;',
        r'\cdot': '&middot;', r'\ast': '&lowast;', r'\star': '&#8902;', r'\circ': '&#9702;',
        r'\leq': '&le;', r'\le': '&le;', r'\geq': '&ge;', r'\ge': '&ge;',
        r'\neq': '&ne;', r'\ne': '&ne;', r'\approx': '&asymp;', r'\equiv': '&equiv;',
        r'\sim': '&#8764;', r'\propto': '&prop;', r'\cong': '&#8773;',
        r'\infty': '&infin;', r'\partial': '&part;', r'\nabla': '&nabla;', r'\hbar': '&#8463;',
        r'\forall': '&forall;', r'\exists': '&exist;', r'\nexists': '&#8708;',
        r'\in': '&isin;', r'\notin': '&notin;', r'\ni': '&ni;',
        r'\subset': '&sub;', r'\supset': '&sup;', r'\subseteq': '&sube;', r'\supseteq': '&supe;',
        r'\cup': '&cup;', r'\cap': '&cap;', r'\emptyset': '&empty;',
        r'\to': '&rarr;', r'\rightarrow': '&rarr;', r'\leftarrow': '&larr;',
        r'\Rightarrow': '&rArr;', r'\Leftarrow': '&lArr;', r'\iff': '&hArr;', r'\Leftrightarrow': '&hArr;',
        r'\mapsto': '&#8614;',
        r'\int': '&int;', r'\iint': '&#8748;', r'\iiint': '&#8749;', r'\oint': '&#8750;',
        r'\sum': '&sum;', r'\prod': '&prod;',
        r'\dots': '&hellip;', r'\ldots': '&hellip;', r'\cdots': '&#8943;',
        r'\vdots': '&#8942;', r'\ddots': '&#8945;',
        r'\angle': '&ang;', r'\perp': '&perp;',
        r'\quad': '&emsp;', r'\qquad': '&emsp;&emsp;', r'\,': '&thinsp;', r'\;': '&ensp;', r'\!': ''
    }

    MATH_FUNCS = [
        'sin', 'cos', 'tan', 'cot', 'sec', 'csc',
        'arcsin', 'arccos', 'arctan',
        'sinh', 'cosh', 'tanh',
        'ln', 'log', 'exp', 'det', 'dim', 'ker',
        'lim', 'max', 'min', 'sup', 'inf', 'deg', 'gcd'
    ]

    @classmethod
    def extract_math_blocks(cls, text: str) -> Tuple[str, List[Dict]]:
        """
        Extracts all LaTeX math blocks and inline formulas, replacing them with markers.
        Recognizes:
          - Environments: equation, equation*, align, align*, gather, gather*, multline, matrix, pmatrix, bmatrix, vmatrix, Bmatrix, Vmatrix, cases, aligned, split
          - TeX Display: $$...$$, \\[...\\]
          - TeX Inline: $...$, \\(...\\)
        """
        text = text.replace('\r\n', '\n')
        math_entries = []
        eq_counter = [0]

        # 1. LaTeX Environments: \begin{env} ... \end{env}
        env_pattern = r'\\begin\{(equation\*?|align\*?|aligned\*?|gather\*?|gathered\*?|multline\*?|matrix|pmatrix|bmatrix|vmatrix|Bmatrix|Vmatrix|cases|split)\}(.*?)\\end\{\1\}'
        def save_env(match):
            idx = len(math_entries)
            env_name = match.group(1)
            raw_code = match.group(2).strip()
            entry = {
                "type": "env",
                "env": env_name,
                "code": raw_code,
                "full_tex": match.group(0),
                "is_display": True
            }
            if env_name == "equation":
                eq_counter[0] += 1
                entry["eq_number"] = eq_counter[0]
            math_entries.append(entry)
            return f"\n\n<!--MW_MATH_BLOCK_{idx}-->\n\n"

        text = re.sub(env_pattern, save_env, text, flags=re.DOTALL)

        # 2. Display TeX: $$ ... $$
        def save_double_dollar(match):
            idx = len(math_entries)
            raw_code = match.group(1).strip()
            math_entries.append({
                "type": "display",
                "env": "display",
                "code": raw_code,
                "full_tex": f"$${raw_code}$$",
                "is_display": True
            })
            return f"\n\n<!--MW_MATH_BLOCK_{idx}-->\n\n"

        text = re.sub(r'\$\$(.*?)\$\$', save_double_dollar, text, flags=re.DOTALL)

        # 3. Display TeX: \[ ... \]
        def save_bracket_display(match):
            idx = len(math_entries)
            raw_code = match.group(1).strip()
            math_entries.append({
                "type": "display",
                "env": "display",
                "code": raw_code,
                "full_tex": f"\\[{raw_code}\\]",
                "is_display": True
            })
            return f"\n\n<!--MW_MATH_BLOCK_{idx}-->\n\n"

        text = re.sub(r'\\\[(.*?)\\\]', save_bracket_display, text, flags=re.DOTALL)

        # 4. Inline TeX: \( ... \)
        def save_paren_inline(match):
            idx = len(math_entries)
            raw_code = match.group(1).strip()
            math_entries.append({
                "type": "inline",
                "env": "inline",
                "code": raw_code,
                "full_tex": f"\\({raw_code}\\)",
                "is_display": False
            })
            return f"<!--MW_MATH_INLINE_{idx}-->"

        text = re.sub(r'\\\((.*?)\\\)', save_paren_inline, text, flags=re.DOTALL)

        # 5. Inline TeX: $ ... $ (not preceded or followed by $)
        def save_dollar_inline(match):
            idx = len(math_entries)
            raw_code = match.group(1).strip()
            math_entries.append({
                "type": "inline",
                "env": "inline",
                "code": raw_code,
                "full_tex": f"${raw_code}$",
                "is_display": False
            })
            return f"<!--MW_MATH_INLINE_{idx}-->"

        text = re.sub(r'(?<![\\\$])\$([^\$\n]+?)(?<!\\)\$(?!\$)', save_dollar_inline, text)

        return text, math_entries

    @classmethod
    def render_to_html(cls, entry: Dict, eq_number: Optional[int] = None) -> str:
        """
        Converts a math entry into styled HTML that looks like rendered math,
        with KaTeX class names for progressive enhancement.
        """
        code = entry["code"]
        is_display = entry["is_display"]
        env = entry.get("env", "")
        escaped_tex = html.escape(entry["full_tex"], quote=True)

        if env.startswith("align") or env in ("gathered", "split"):
            inner_html = cls._render_align_env(code)
        elif env == "cases":
            inner_html = cls._render_cases_env(code)
        elif env in ("matrix", "pmatrix", "bmatrix", "vmatrix", "Bmatrix", "Vmatrix"):
            inner_html = cls._render_matrix_env(code, env)
        else:
            inner_html = cls._convert_tex_math(code)

        if is_display:
            number_badge = ""
            if env in ("equation",):
                num = eq_number if eq_number is not None else entry.get("eq_number", 1)
                number_badge = f'<span class="eq-number" style="float: right; color: #64748b; font-size: 0.9em; font-family: serif;">({num})</span>'
            return (
                f'<div class="katex-display-math math-display-wrapper" data-tex="{escaped_tex}" '
                f'style="text-align: center; margin: 1.2em 0; padding: 12px; '
                f'background: rgba(148, 163, 184, 0.08); border-radius: 6px; overflow-x: auto; '
                f'font-family: \'Cambria Math\', \'Latin Modern Math\', Georgia, serif; font-size: 1.18em;">'
                f'{number_badge}'
                f'<span class="math-content" style="display: inline-block; vertical-align: middle;">{inner_html}</span>'
                f'</div>'
            )
        else:
            return (
                f'<span class="katex-inline-math math-inline-wrapper" data-tex="{escaped_tex}" '
                f'style="font-family: \'Cambria Math\', \'Latin Modern Math\', Georgia, serif; '
                f'font-size: 1.05em; padding: 0 2px;">'
                f'{inner_html}'
                f'</span>'
            )

    @classmethod
    def _render_align_env(cls, code: str) -> str:
        """Renders an align environment into an HTML alignment table."""
        rows = [r.strip() for r in code.split(r'\\') if r.strip()]
        html_rows = []
        for row in rows:
            cols = [c.strip() for c in row.split('&')]
            tds = []
            for i, col in enumerate(cols):
                align = "right" if i % 2 == 0 else "left"
                rendered = cls._convert_tex_math(col)
                tds.append(f'<td align="{align}" style="padding: 2px 6px; border: none;">{rendered}</td>')
            html_rows.append(f'<tr>{"".join(tds)}</tr>')

        return f'<table style="margin: 0 auto; border-collapse: collapse; border: none;">{"".join(html_rows)}</table>'

    @classmethod
    def _render_cases_env(cls, code: str) -> str:
        """Renders cases environment (piecewise equations)."""
        rows = [r.strip() for r in code.split(r'\\') if r.strip()]
        html_rows = []
        for row in rows:
            cols = [c.strip() for c in row.split('&')]
            tds = []
            for i, col in enumerate(cols):
                rendered = cls._convert_tex_math(col)
                pad = "padding: 2px 10px;" if i > 0 else "padding: 2px 4px;"
                tds.append(f'<td align="left" style="{pad} border: none;">{rendered}</td>')
            html_rows.append(f'<tr>{"".join(tds)}</tr>')

        table = f'<table style="display: inline-table; vertical-align: middle; border-collapse: collapse; border: none; text-align: left;">{"".join(html_rows)}</table>'
        return f'<span style="font-size: 1.6em; vertical-align: middle; margin-right: 4px;">&#123;</span>{table}'

    @classmethod
    def _render_matrix_env(cls, code: str, env: str) -> str:
        """Renders matrix, pmatrix, bmatrix, vmatrix, Bmatrix, Vmatrix as an HTML table with delimiters."""
        rows = [r.strip() for r in code.split(r'\\') if r.strip()]
        html_rows = []
        for row in rows:
            cols = [c.strip() for c in row.split('&')]
            tds = []
            for col in cols:
                rendered = cls._convert_tex_math(col)
                tds.append(f'<td align="center" style="padding: 4px 8px; border: none;">{rendered}</td>')
            html_rows.append(f'<tr>{"".join(tds)}</tr>')

        table = f'<table style="display: inline-table; vertical-align: middle; border-collapse: collapse; border: none;">{"".join(html_rows)}</table>'
        if env == "pmatrix":
            return f'<span style="font-size: 1.4em; vertical-align: middle;">(</span>{table}<span style="font-size: 1.4em; vertical-align: middle;">)</span>'
        elif env == "bmatrix":
            return f'<span style="font-size: 1.4em; vertical-align: middle;">[</span>{table}<span style="font-size: 1.4em; vertical-align: middle;">]</span>'
        elif env == "vmatrix":
            return f'<span style="font-size: 1.4em; vertical-align: middle; padding: 0 2px;">|</span>{table}<span style="font-size: 1.4em; vertical-align: middle; padding: 0 2px;">|</span>'
        elif env == "Bmatrix":
            return f'<span style="font-size: 1.4em; vertical-align: middle;">&#123;</span>{table}<span style="font-size: 1.4em; vertical-align: middle;">&#125;</span>'
        elif env == "Vmatrix":
            return f'<span style="font-size: 1.4em; vertical-align: middle; padding: 0 2px;">&#8214;</span>{table}<span style="font-size: 1.4em; vertical-align: middle; padding: 0 2px;">&#8214;</span>'
        return table

    @classmethod
    def _convert_tex_math(cls, tex: str, is_root: bool = True, _already_escaped: bool = False) -> str:
        """Core recursive converter for LaTeX math syntax into HTML."""
        s = tex.strip()
        if not s:
            return ""

        # Escape all untrusted HTML characters up front before emitting any HTML tags
        # (`_already_escaped=True` prevents double-escaping on recursive fraction/root calls)
        if not _already_escaped:
            s = html.escape(s, quote=True)

        # 1. Clean delimiters and sizing commands
        s = re.sub(r'\\left\s*([(\[{|])', r'\1', s)
        s = re.sub(r'\\right\s*([)\]}|])', r'\1', s)
        s = re.sub(r'\\(?:displaystyle|textstyle|scriptstyle)', '', s)

        # 2. Text / font commands (content is already HTML-escaped above)
        def replace_text_cmd(match):
            content = match.group(2)
            cmd = match.group(1)
            if cmd in ("text", "mathrm", "operatorname"):
                return f'<span style="font-style: normal; font-family: serif;">{content}</span>'
            elif cmd == "mathbf":
                return f'<b style="font-family: serif;">{content}</b>'
            elif cmd == "mathit":
                return f'<i style="font-family: serif;">{content}</i>'
            elif cmd == "mathbb":
                bb_map = {'R': '&#8477;', 'N': '&#8469;', 'Z': '&#8484;', 'C': '&#8450;', 'Q': '&#8474;', 'P': '&#8473;'}
                return bb_map.get(content, f'<b>{content}</b>')
            return content

        s = re.sub(r'\\(text|mathrm|mathbf|mathit|mathbb|operatorname)\{([^}]+)\}', replace_text_cmd, s)

        # 3. Handle Fractions: \frac{num}{den} and \dfrac{num}{den}
        s = cls._parse_fractions(s)

        # 3b. Handle Binomials: \binom{n}{k}
        s = cls._parse_binomials(s)

        # 4. Handle Roots: \sqrt[n]{x} and \sqrt{x}
        s = cls._parse_roots(s)

        # 5. Functions: \sin, \cos, \ln, etc.
        for fn in cls.MATH_FUNCS:
            s = re.sub(rf'\\{fn}\b', f'<span style="font-style: normal; font-family: serif;">{fn}</span>', s)

        # 6. Greek letters
        for g_tex, g_entity in cls.GREEK_LETTERS.items():
            pattern = re.escape(g_tex) + r'(?![a-zA-Z])'
            s = re.sub(pattern, g_entity, s)

        # 7. Math symbols & operators
        for sym_tex, sym_entity in cls.MATH_SYMBOLS.items():
            pattern = re.escape(sym_tex) + r'(?![a-zA-Z])'
            s = re.sub(pattern, sym_entity, s)

        # 8. Accents: \hat{x}, \bar{x}, \vec{x}, \dot{x}, \ddot{x}
        accent_map = {
            'hat': '&#770;',
            'bar': '&#773;',
            'vec': '&#8407;',
            'dot': '&#775;',
            'ddot': '&#776;'
        }
        for acc_cmd, acc_code in accent_map.items():
            pattern = rf'\\{acc_cmd}\{{([^{{}}]+)\}}'
            s = re.sub(pattern, rf'\1{acc_code}', s)

        # 9. Superscripts: ^{content} or ^char
        s = cls._parse_superscripts(s)

        # 10. Subscripts: _{content} or _char
        s = cls._parse_subscripts(s)

        # 11. Italicize single-letter variables only at root level
        if is_root:
            s = cls._italicize_variables(s)
            while "<i><i>" in s:
                s = s.replace("<i><i>", "<i>")
            while "</i></i>" in s:
                s = s.replace("</i></i>", "</i>")

        # 12. Preserve escaped literal braces \{ \} and cleanup grouping braces
        s = s.replace(r"\{", "&#123;").replace(r"\}", "&#125;")
        s = s.replace("{", "").replace("}", "")

        return s

    @classmethod
    def _parse_fractions(cls, s: str) -> str:
        """Parses nested and sequential \\frac{num}{den} into HTML fractions."""
        pattern = r'\\(?:frac|dfrac)'
        while True:
            m = re.search(pattern, s)
            if not m:
                break
            start = m.start()
            # find first brace
            b1_open = s.find('{', start)
            if b1_open == -1:
                break
            num, b1_close = cls._extract_brace_content(s, b1_open)
            if b1_close >= len(s) or s[b1_close] != '{':
                # find next { skipping whitespace
                next_brace = s.find('{', b1_close)
                if next_brace == -1 or next_brace - b1_close > 2:
                    break
                b2_open = next_brace
            else:
                b2_open = b1_close

            den, b2_close = cls._extract_brace_content(s, b2_open)

            rendered_num = cls._convert_tex_math(num, is_root=False, _already_escaped=True)
            rendered_den = cls._convert_tex_math(den, is_root=False, _already_escaped=True)

            frac_html = (
                f'<table class="mw-frac" style="display: inline-table; vertical-align: middle; '
                f'text-align: center; border-collapse: collapse; margin: 0 4px; '
                f'font-family: inherit;" border="0" cellpadding="0" cellspacing="0">'
                f'<tr><td align="center" style="border-bottom: 1px solid currentColor; padding: 0 3px; font-size: 88%;">{rendered_num}</td></tr>'
                f'<tr><td align="center" style="padding: 0 3px; font-size: 88%;">{rendered_den}</td></tr>'
                f'</table>'
            )

            s = s[:start] + frac_html + s[b2_close:]

        return s

    @classmethod
    def _parse_binomials(cls, s: str) -> str:
        """Parses \\binom{n}{k} into HTML binomial coefficient notation."""
        while r'\binom' in s:
            m = re.search(r'\\binom\{', s)
            if not m:
                break
            start = m.start()
            b1_open = m.end() - 1
            n_val, b1_close = cls._extract_brace_content(s, b1_open)
            b2_open = s.find('{', b1_close) if (b1_close >= len(s) or s[b1_close] != '{') else b1_close
            if b2_open == -1 or b2_open - b1_close > 2:
                break
            k_val, b2_close = cls._extract_brace_content(s, b2_open)
            ren_n = cls._convert_tex_math(n_val, is_root=False, _already_escaped=True)
            ren_k = cls._convert_tex_math(k_val, is_root=False, _already_escaped=True)
            binom_html = (
                f'<table class="mw-binom" style="display: inline-table; vertical-align: middle; '
                f'text-align: center; border-collapse: collapse; margin: 0 3px; border: none;" border="0" cellpadding="0" cellspacing="0">'
                f'<tr><td rowspan="2" style="font-size: 1.4em; padding: 0 1px; border: none; vertical-align: middle;">(</td>'
                f'<td align="center" style="padding: 0 2px; font-size: 88%; border: none;">{ren_n}</td>'
                f'<td rowspan="2" style="font-size: 1.4em; padding: 0 1px; border: none; vertical-align: middle;">)</td></tr>'
                f'<tr><td align="center" style="padding: 0 2px; font-size: 88%; border: none;">{ren_k}</td></tr>'
                f'</table>'
            )
            s = s[:start] + binom_html + s[b2_close:]
        return s

    @classmethod
    def _parse_roots(cls, s: str) -> str:
        """Parses \\sqrt[n]{x} and \\sqrt{x} into HTML roots with overlines."""
        while r'\sqrt' in s:
            m = re.search(r'\\sqrt(?:\[([^\]]+)\])?\{', s)
            if not m:
                break
            start = m.start()
            degree = m.group(1)
            brace_open = m.end() - 1
            content, brace_close = cls._extract_brace_content(s, brace_open)
            rendered_content = cls._convert_tex_math(content, is_root=False, _already_escaped=True)

            deg_html = f'<sup>{cls._convert_tex_math(degree, is_root=False, _already_escaped=True)}</sup>' if degree else ''
            root_html = (
                f'<span class="mw-root" style="display: inline; white-space: nowrap;">'
                f'{deg_html}&radic;<span style="border-top: 1px solid currentColor; padding: 0 2px 0 1px;">{rendered_content}</span>'
                f'</span>'
            )
            s = s[:start] + root_html + s[brace_close:]
        return s

    @classmethod
    def _parse_superscripts(cls, s: str) -> str:
        """Parses ^{content} and ^char into <sup>...</sup>."""
        # Bracketed: ^{...}
        while '^' in s:
            idx = s.find('^{')
            if idx == -1:
                break
            content, close_idx = cls._extract_brace_content(s, idx + 1)
            rendered = cls._convert_tex_math(content, is_root=False, _already_escaped=True)
            s = s[:idx] + f'<sup>{rendered}</sup>' + s[close_idx:]

        # Single char or symbol: ^x
        def rep_single_sup(match):
            char = match.group(1)
            return f'<sup>{char}</sup>'
        s = re.sub(r'\^([a-zA-Z0-9+\-])', rep_single_sup, s)
        return s

    @classmethod
    def _parse_subscripts(cls, s: str) -> str:
        """Parses _{content} and _char into <sub>...</sub>."""
        # Bracketed: _{...}
        while '_' in s:
            idx = s.find('_{')
            if idx == -1:
                break
            content, close_idx = cls._extract_brace_content(s, idx + 1)
            rendered = cls._convert_tex_math(content, is_root=False, _already_escaped=True)
            s = s[:idx] + f'<sub>{rendered}</sub>' + s[close_idx:]

        # Single char: _x
        def rep_single_sub(match):
            char = match.group(1)
            return f'<sub>{char}</sub>'
        s = re.sub(r'_([a-zA-Z0-9+\-])', rep_single_sub, s)
        return s

    @classmethod
    def _extract_brace_content(cls, s: str, open_idx: int) -> Tuple[str, int]:
        """Extracts text within matched curly braces { ... }, accounting for nesting."""
        if open_idx >= len(s) or s[open_idx] != '{':
            return "", open_idx

        depth = 0
        content = []
        i = open_idx
        while i < len(s):
            ch = s[i]
            if ch == '{':
                if depth > 0:
                    content.append(ch)
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    return "".join(content), i + 1
                else:
                    content.append(ch)
            elif ch == '\\' and i + 1 < len(s) and s[i+1] in '{}':
                content.append(s[i:i+2])
                i += 1
            else:
                content.append(ch)
            i += 1

        return "".join(content), len(s)

    @classmethod
    def _italicize_variables(cls, s: str) -> str:
        """Italicizes solitary mathematical variables like x, y, z while leaving HTML tags and entities intact."""
        tokens = re.split(r'(<[^>]+>|&[a-zA-Z0-9#]+;)', s)
        result = []
        for token in tokens:
            if not token:
                continue
            if token.startswith('<') and token.endswith('>'):
                result.append(token)
            elif token.startswith('&') and token.endswith(';'):
                result.append(token)
            else:
                # Replace isolated letters
                styled = re.sub(r'\b([a-zA-Z])\b', r'<i>\1</i>', token)
                result.append(styled)
        return "".join(result)

    @classmethod
    def validate_syntax(cls, text: str) -> List[Dict[str, Any]]:
        """
        Validates LaTeX math formulas, detecting unmatched braces,
        unclosed environments, and mismatched delimiters.
        Returns a list of diagnostic errors with hints.
        """
        diagnostics = []

        # 1. Check for unclosed / mismatched environments
        open_envs = []
        for match in re.finditer(r'\\(begin|end)\{([a-zA-Z*]+)\}', text):
            cmd, name = match.group(1), match.group(2)
            if cmd == "begin":
                open_envs.append((name, match.start()))
            elif cmd == "end":
                if open_envs and open_envs[-1][0] == name:
                    open_envs.pop()
                elif open_envs:
                    expected = open_envs[-1][0]
                    diagnostics.append({
                        "type": "error",
                        "message": f"Mismatched environment: found \\end{{{name}}} but expected \\end{{{expected}}}",
                        "pos": match.start(),
                        "hint": f"Replace with \\end{{{expected}}} or close inner environment first."
                    })
                else:
                    diagnostics.append({
                        "type": "error",
                        "message": f"Stray \\end{{{name}}} without matching \\begin{{{name}}}",
                        "pos": match.start(),
                        "hint": f"Remove \\end{{{name}}} or add matching \\begin{{{name}}}."
                    })

        for name, pos in open_envs:
            diagnostics.append({
                "type": "error",
                "message": f"Unclosed LaTeX environment: \\begin{{{name}}} is missing \\end{{{name}}}",
                "pos": pos,
                "hint": f"Add \\end{{{name}}} to close the environment."
            })

        # 2. Check for unmatched curly braces inside math blocks
        _, entries = cls.extract_math_blocks(text)
        for entry in entries:
            code = entry["code"]
            depth = 0
            for i, ch in enumerate(code):
                if ch == '{' and (i == 0 or code[i-1] != '\\'):
                    depth += 1
                elif ch == '}' and (i == 0 or code[i-1] != '\\'):
                    depth -= 1
                    if depth < 0:
                        diagnostics.append({
                            "type": "error",
                            "message": f"Extraneous closing brace '}}' in {entry['env']}",
                            "pos": i,
                            "hint": "Check parameter grouping in equation."
                        })
                        depth = 0
            if depth > 0:
                diagnostics.append({
                    "type": "error",
                    "message": f"Missing closing brace '}}' in {entry['env']}: {depth} unclosed brace(s)",
                    "pos": len(code),
                    "hint": "Ensure all \\frac{...}{...} and sub/superscript braces are balanced."
                })

        return diagnostics
